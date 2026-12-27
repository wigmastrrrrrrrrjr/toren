#!/usr/bin/env python3
"""Tests for `toren login` and token-file handling.

These tests use only the standard library, fake tokens, temporary files, and
loopback sockets. They never read ~/.config/puter/token or contact Puter.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import toren_auth  # noqa: E402

FAKE_TOKEN = "fake-puter-token-for-tests-1234567890"


def post_json(port: int, path: str, payload: dict, headers: dict | None = None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        body = json.dumps(payload)
        merged = {"Content-Type": "application/json"}
        merged.update(headers or {})
        conn.request("POST", path, body=body, headers=merged)
        response = conn.getresponse()
        raw = response.read()
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            data = {}
        return response.status, data
    finally:
        conn.close()


class TokenHelpersTest(unittest.TestCase):
    def test_clean_token(self) -> None:
        self.assertEqual(toren_auth.clean_token(f"  {FAKE_TOKEN}\n"), FAKE_TOKEN)
        self.assertIsNone(toren_auth.clean_token(""))
        self.assertIsNone(toren_auth.clean_token("has space"))
        self.assertIsNone(toren_auth.clean_token("line\nbreak"))
        self.assertIsNone(toren_auth.clean_token("x" * (toren_auth.MAX_TOKEN_LENGTH + 1)))
        self.assertIsNone(toren_auth.clean_token(123))

    def test_clean_username(self) -> None:
        self.assertEqual(toren_auth.clean_username("  alice\x07   smith "), "alice smith")
        self.assertEqual(toren_auth.clean_username(None), "")
        self.assertEqual(len(toren_auth.clean_username("a" * 200)), 80)

    def test_save_token_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "pute", "token")
            saved = toren_auth.save_puter_token(FAKE_TOKEN, target)
            self.assertEqual(saved, target)
            self.assertEqual(Path(target).read_text(encoding="utf-8"), FAKE_TOKEN + "\n")
            self.assertEqual(stat.S_IMODE(os.stat(target).st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(target)).st_mode), 0o700)
            # Overwrite keeps mode and content clean.
            toren_auth.save_puter_token("second-token", target)
            self.assertEqual(Path(target).read_text(encoding="utf-8"), "second-token\n")
            self.assertEqual(stat.S_IMODE(os.stat(target).st_mode), 0o600)

    def test_save_rejects_bad_token(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "token")
            with self.assertRaises(ValueError):
                toren_auth.save_puter_token("bad token", target)
            self.assertFalse(os.path.exists(target))

    def test_token_path_env(self) -> None:
        old = os.environ.get("PUTER_TOKEN_FILE")
        try:
            os.environ["PUTER_TOKEN_FILE"] = "/tmp/example-toren-token"
            self.assertEqual(
                toren_auth.resolve_token_path(), "/tmp/example-toren-token"
            )
            self.assertEqual(
                toren_auth.resolve_token_path("~/somewhere/token"),
                os.path.abspath(os.path.expanduser("~/somewhere/token")),
            )
        finally:
            if old is None:
                os.environ.pop("PUTER_TOKEN_FILE", None)
            else:
                os.environ["PUTER_TOKEN_FILE"] = old


class LoginPageTest(unittest.TestCase):
    def test_page_contains_puterjs_flow(self) -> None:
        page = toren_auth.render_login_page("<state>", 4567, "/home/x/.config/puter/token")
        self.assertIn("https://js.puter.com/v2/", page)
        self.assertIn("puter.auth.signIn", page)
        self.assertIn("/api/token", page)
        self.assertNotIn("__TOREN_STATE__", page)
        self.assertNotIn("__TOREN_PORT__", page)
        self.assertNotIn("__TOREN_TOKEN_PATH__", page)
        self.assertIn("4567", page)

    def test_page_escapes_state_and_path(self) -> None:
        page = toren_auth.render_login_page('a"b<c>', 1, "/tmp/<x>&")
        self.assertIn('content="a&quot;b&lt;c&gt;"', page)
        self.assertNotIn("<x>&", page)


class LoginServerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.target = os.path.join(self.tmp.name, "token")
        self.state = "test-state-value"
        self.server = toren_auth._LoginServer(0, self.state, self.target)
        self.port = int(self.server.server_address[1])
        self.thread = threading.Thread(
            target=self.server.serve_forever,
            kwargs={"poll_interval": 0.05},
            daemon=True,
        )
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.tmp.cleanup()

    def test_routes_and_host_guard(self) -> None:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            conn.request("GET", "/")
            response = conn.getresponse()
            body = response.read().decode("utf-8")
            self.assertEqual(response.status, 200)
            self.assertIn(self.state, body)
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            self.assertEqual(response.getheader("X-Frame-Options"), "DENY")

            conn.request("GET", "/health")
            response = conn.getresponse()
            self.assertEqual(response.status, 200)
            self.assertEqual(json.loads(response.read())["service"], "toren-login")

            conn.request("GET", "/", headers={"Host": "evil.example"})
            response = conn.getresponse()
            response.read()
            self.assertEqual(response.status, 403)
        finally:
            conn.close()

    def test_token_post_requires_origin_and_state(self) -> None:
        payload = {"state": self.state, "token": FAKE_TOKEN, "username": "tester"}
        status, data = post_json(self.port, "/api/token", payload)
        self.assertEqual(status, 403)
        self.assertFalse(data["ok"])

        status, _ = post_json(
            self.port,
            "/api/token",
            payload,
            {"Origin": "http://evil.example"},
        )
        self.assertEqual(status, 403)

        status, _ = post_json(
            self.port,
            "/api/token",
            {"state": "wrong", "token": FAKE_TOKEN},
            {"Origin": f"http://localhost:{self.port}"},
        )
        self.assertEqual(status, 403)

        status, _ = post_json(
            self.port,
            "/api/token",
            {"state": self.state, "token": "bad token"},
            {"Origin": f"http://localhost:{self.port}"},
        )
        self.assertEqual(status, 400)
        self.assertIsNone(self.server.result["token"])

    def test_token_post_accepts_loopback_origin_once(self) -> None:
        payload = {"state": self.state, "token": FAKE_TOKEN, "username": " tester "}
        headers = {"Origin": f"http://localhost:{self.port}"}
        status, data = post_json(self.port, "/api/token", payload, headers)
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["username"], "tester")
        self.assertTrue(self.server.result["event"].is_set())
        self.assertEqual(self.server.result["token"], FAKE_TOKEN)

        status, _ = post_json(self.port, "/api/token", payload, headers)
        self.assertEqual(status, 409)
        self.assertEqual(self.server.result["token"], FAKE_TOKEN)


class LoginFlowTest(unittest.TestCase):
    def _wait_for_event(self, events: list, name: str, timeout: float = 5.0) -> dict:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for kind, data in list(events):
                if kind == name:
                    return data
            time.sleep(0.02)
        self.fail(f"timed out waiting for login event {name!r}")

    def test_login_flow_saves_token(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "token")
            events: list[tuple[str, dict]] = []
            lock = threading.Lock()

            def notify(kind: str, data: dict) -> None:
                with lock:
                    events.append((kind, dict(data)))

            result: dict = {}

            def run() -> None:
                result["rc"] = toren_auth.login_puter(
                    open_browser=False,
                    timeout=10,
                    token_file=target,
                    notify=notify,
                )

            thread = threading.Thread(target=run, daemon=True)
            thread.start()
            opening = self._wait_for_event(events, "opening")
            url = opening["url"]
            match = re.match(r"http://localhost:(\d+)/$", url)
            self.assertIsNotNone(match)
            port = int(match.group(1))
            self.assertFalse(opening["browser"])

            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
            try:
                conn.request("GET", "/")
                page = conn.getresponse().read().decode("utf-8")
            finally:
                conn.close()
            state_match = re.search(r'name="toren-state" content="([^"]+)"', page)
            self.assertIsNotNone(state_match)
            state = state_match.group(1)

            status, data = post_json(
                port,
                "/api/token",
                {"state": state, "token": FAKE_TOKEN, "username": "tester"},
                {"Origin": url.rstrip("/")},
            )
            self.assertEqual(status, 200)
            self.assertTrue(data["ok"])
            thread.join(timeout=5)
            self.assertFalse(thread.is_alive())
            self.assertEqual(result["rc"], 0)
            self.assertEqual(Path(target).read_text(encoding="utf-8"), FAKE_TOKEN + "\n")
            self.assertEqual(stat.S_IMODE(os.stat(target).st_mode), 0o600)
            kinds = [kind for kind, _ in events]
            self.assertIn("waiting", kinds)
            self.assertIn("success", kinds)
            success = dict(events)["success"]
            self.assertEqual(success["username"], "tester")
            self.assertIn("token", success["path"])

    def test_login_cancel_saves_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "token")
            events: list[tuple[str, dict]] = []
            cancel = threading.Event()
            result: dict = {}

            def notify(kind: str, data: dict) -> None:
                events.append((kind, dict(data)))

            def run() -> None:
                result["rc"] = toren_auth.login_puter(
                    open_browser=False,
                    timeout=10,
                    token_file=target,
                    notify=notify,
                    cancel_event=cancel,
                )

            thread = threading.Thread(target=run, daemon=True)
            thread.start()
            self._wait_for_event(events, "opening")
            cancel.set()
            thread.join(timeout=5)
            self.assertFalse(thread.is_alive())
            self.assertEqual(result["rc"], 130)
            self.assertFalse(os.path.exists(target))
            self.assertIn("cancelled", [kind for kind, _ in events])

    def test_invalid_arguments(self) -> None:
        self.assertEqual(toren_auth.login_puter(port=-1, notify=lambda *a: None), 2)
        self.assertEqual(toren_auth.login_puter(timeout=0, notify=lambda *a: None), 2)

    def test_cli_login_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "token")
            env = dict(os.environ)
            env.pop("PUTER_TOKEN", None)
            env.pop("PUTER_AUTH_TOKEN", None)
            proc = subprocess.Popen(
                [
                    sys.executable,
                    str(ROOT / "toren"),
                    "login",
                    "--no-browser",
                    "--timeout",
                    "15",
                    "--token-file",
                    target,
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                env=env,
            )
            try:
                output_lines: list[str] = []
                url = ""
                deadline = time.monotonic() + 10
                assert proc.stdout is not None
                while time.monotonic() < deadline:
                    line = proc.stdout.readline()
                    if not line:
                        break
                    output_lines.append(line)
                    match = re.search(r"http://localhost:(\d+)/", line)
                    if match:
                        url = match.group(0)
                        break
                self.assertTrue(url, "".join(output_lines))
                port = int(re.search(r":(\d+)/", url).group(1))

                with urllib.request.urlopen(url, timeout=3) as response:
                    page = response.read().decode("utf-8")
                state = re.search(
                    r'name="toren-state" content="([^"]+)"', page
                ).group(1)
                request = urllib.request.Request(
                    f"http://localhost:{port}/api/token",
                    data=json.dumps(
                        {
                            "state": state,
                            "token": FAKE_TOKEN,
                            "username": "cli-tester",
                        }
                    ).encode("utf-8"),
                    headers={
                        "Content-Type": "application/json",
                        "Origin": url.rstrip("/"),
                    },
                    method="POST",
                )
                with urllib.request.urlopen(request, timeout=3) as response:
                    self.assertEqual(response.status, 200)
                rest, _ = proc.communicate(timeout=10)
                output_lines.append(rest)
                output = "".join(output_lines)
                self.assertEqual(proc.returncode, 0, output)
                self.assertIn("Signed in as cli-tester", output)
                self.assertNotIn(FAKE_TOKEN, output)
                self.assertEqual(
                    Path(target).read_text(encoding="utf-8"), FAKE_TOKEN + "\n"
                )
                self.assertEqual(stat.S_IMODE(os.stat(target).st_mode), 0o600)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=5)


@unittest.skipUnless(shutil.which("node"), "node is required for proxy test")
class ProxyTokenFileTest(unittest.TestCase):
    def test_proxy_reads_configured_token_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "token")
            Path(target).write_text(FAKE_TOKEN + "\n", encoding="utf-8")
            os.chmod(target, 0o600)
            sock = socket.socket()
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
            sock.close()
            env = dict(os.environ)
            env.pop("PUTER_TOKEN", None)
            env.pop("PUTER_AUTH_TOKEN", None)
            env.pop("PUTER_PROXY_API_KEY", None)
            env["HOME"] = tmp
            env["PUTER_PROXY_PORT"] = str(port)
            env["PUTER_TOKEN_FILE"] = target
            env["PUTER_PROXY_TOKEN_FILE"] = os.path.join(tmp, "proxy-token")
            proc = subprocess.Popen(
                ["node", str(ROOT / "puter-proxy")],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=env,
            )
            try:
                deadline = time.monotonic() + 5
                body = None
                while time.monotonic() < deadline:
                    try:
                        with urllib.request.urlopen(
                            f"http://127.0.0.1:{port}/health", timeout=1
                        ) as response:
                            body = json.loads(response.read().decode("utf-8"))
                        break
                    except Exception:
                        if proc.poll() is not None:
                            self.fail("puter-proxy exited before becoming ready")
                        time.sleep(0.05)
                self.assertIsNotNone(body)
                self.assertEqual(body["token"], "configured")
                self.assertNotIn(FAKE_TOKEN, json.dumps(body))
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
