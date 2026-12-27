#!/usr/bin/env python3
"""Security regression tests for the local puter-proxy.

All tests use loopback servers, fake tokens, and temporary directories. They
never contact Puter, read real token files, or write to the home directory.
"""

from __future__ import annotations

import http.client
import http.server
import json
import os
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

FAKE_PUTER_TOKEN = "fake-puter-token-for-proxy-tests-1234567890"
FAKE_PROXY_TOKEN = "fake-local-proxy-token-for-tests-abcdef"


def free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def request_json(
    port: int,
    method: str,
    path: str,
    *,
    body: object | None = None,
    headers: dict[str, str] | None = None,
    host: str | None = None,
    timeout: float = 5,
) -> tuple[int, dict[str, str], object]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        merged = dict(headers or {})
        payload = None
        if body is not None:
            payload = json.dumps(body).encode("utf-8")
            merged.setdefault("Content-Type", "application/json")
        if host is not None:
            conn.putrequest(method, path, skip_host=True)
            conn.putheader("Host", host)
            for key, value in merged.items():
                conn.putheader(key, value)
            if payload is not None:
                conn.putheader("Content-Length", str(len(payload)))
            conn.endheaders(payload)
        else:
            conn.request(method, path, body=payload, headers=merged)
        response = conn.getresponse()
        raw = response.read()
        response_headers = {key.lower(): value for key, value in response.getheaders()}
        try:
            parsed = json.loads(raw.decode("utf-8")) if raw else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            parsed = raw.decode("utf-8", errors="replace")
        return response.status, response_headers, parsed
    finally:
        conn.close()


def request_chunked(
    port: int,
    path: str,
    chunks: list[bytes],
    headers: dict[str, str],
    timeout: float = 5,
) -> tuple[int, dict[str, str], object]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.putrequest("POST", path)
        for key, value in headers.items():
            conn.putheader(key, value)
        conn.putheader("Transfer-Encoding", "chunked")
        conn.endheaders()
        for chunk in chunks:
            try:
                conn.send(f"{len(chunk):x}\r\n".encode("ascii") + chunk + b"\r\n")
            except (BrokenPipeError, ConnectionResetError):
                break
        try:
            conn.send(b"0\r\n\r\n")
        except (BrokenPipeError, ConnectionResetError):
            pass
        response = conn.getresponse()
        raw = response.read()
        response_headers = {key.lower(): value for key, value in response.getheaders()}
        try:
            parsed = json.loads(raw.decode("utf-8")) if raw else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            parsed = raw.decode("utf-8", errors="replace")
        return response.status, response_headers, parsed
    finally:
        conn.close()


@unittest.skipUnless(shutil.which("node"), "node is required for proxy tests")
class ProxySecurityTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.token_file = os.path.join(self.tmp.name, "token")
        Path(self.token_file).write_text(FAKE_PUTER_TOKEN + "\n", encoding="utf-8")
        os.chmod(self.token_file, 0o600)
        self.upstream_requests: list[dict] = []
        self.upstream_event = threading.Event()
        self.upstream_delay = 0.0
        owner = self

        class UpstreamHandler(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length)
                owner.upstream_requests.append(
                    {
                        "path": self.path,
                        "headers": {k.lower(): v for k, v in self.headers.items()},
                        "body": raw,
                    }
                )
                owner.upstream_event.set()
                if owner.upstream_delay:
                    time.sleep(owner.upstream_delay)
                payload = json.dumps(
                    {
                        "success": True,
                        "result": {
                            "message": {"role": "assistant", "content": "hello"},
                            "usage": {
                                "prompt_tokens": 3,
                                "completion_tokens": 2,
                                "total_tokens": 5,
                            },
                        },
                    }
                ).encode("utf-8")
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def log_message(self, *args) -> None:
                pass

        self.upstream = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), UpstreamHandler
        )
        self.upstream.daemon_threads = True
        self.upstream_thread = threading.Thread(
            target=self.upstream.serve_forever, daemon=True
        )
        self.upstream_thread.start()
        self.addCleanup(self._stop_upstream)
        self.upstream_url = (
            f"http://127.0.0.1:{self.upstream.server_address[1]}/drivers/call"
        )

    def _stop_upstream(self) -> None:
        self.upstream.shutdown()
        self.upstream.server_close()
        self.upstream_thread.join(timeout=2)

    def start_proxy(
        self,
        extra_env: dict[str, str] | None = None,
        *,
        proxy_token: str | None = None,
    ) -> tuple[int, str, subprocess.Popen]:
        port = free_port()
        proxy_token_file = os.path.join(self.tmp.name, f"proxy-token-{port}")
        env = dict(os.environ)
        for name in (
            "PUTER_TOKEN",
            "PUTER_AUTH_TOKEN",
            "PUTER_PROXY_API_KEY",
            "PUTER_PROXY_ALLOWED_ORIGINS",
        ):
            env.pop(name, None)
        env["HOME"] = self.tmp.name
        env["PUTER_PROXY_PORT"] = str(port)
        env["PUTER_TOKEN_FILE"] = self.token_file
        env["PUTER_PROXY_TOKEN_FILE"] = proxy_token_file
        env["PUTER_API_URL"] = self.upstream_url
        env.update(extra_env or {})
        proc = subprocess.Popen(
            ["node", str(ROOT / "puter-proxy")],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )

        def stop() -> None:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
            for stream in (proc.stdout, proc.stderr):
                if stream is not None:
                    stream.close()

        self.addCleanup(stop)
        deadline = time.monotonic() + 5
        ready = False
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                out, err = proc.communicate(timeout=2)
                self.fail(f"puter-proxy exited early: {out} {err}")
            try:
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/health", timeout=1
                ) as response:
                    if response.status == 200:
                        ready = True
                        break
            except Exception:
                time.sleep(0.05)
        self.assertTrue(ready, "puter-proxy did not become ready")
        token = Path(proxy_token_file).read_text(encoding="utf-8").strip()
        self.assertEqual(len(token), 43)
        self.assertNotEqual(token, FAKE_PUTER_TOKEN)
        self.assertEqual(
            stat.S_IMODE(os.stat(proxy_token_file).st_mode) & 0o077, 0
        )
        if proxy_token is not None:
            self.assertEqual(token, proxy_token)
        return port, token, proc

    def chat_body(self, content: str = "hi") -> dict:
        return {
            "model": "deepseek-flash",
            "messages": [{"role": "user", "content": content}],
        }

    def test_requires_local_token_and_rejects_untrusted_origin(self) -> None:
        port, proxy_token, _proc = self.start_proxy()

        status, headers, data = request_json(port, "GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(data["token"], "configured")
        self.assertNotIn("access-control-allow-origin", headers)
        raw_health = json.dumps(data)
        self.assertNotIn(FAKE_PUTER_TOKEN, raw_health)
        self.assertNotIn(proxy_token, raw_health)

        missing = request_json(port, "POST", "/v1/chat/completions", body=self.chat_body())
        self.assertEqual(missing[0], 401)
        self.assertEqual(self.upstream_requests, [])

        wrong = request_json(
            port,
            "POST",
            "/v1/chat/completions",
            body=self.chat_body(),
            headers={"X-Puter-Proxy-Token": "wrong-token"},
        )
        self.assertEqual(wrong[0], 401)
        self.assertEqual(self.upstream_requests, [])

        models = request_json(port, "GET", "/v1/models")
        self.assertEqual(models[0], 401)

        untrusted = request_json(
            port,
            "POST",
            "/v1/chat/completions",
            body=self.chat_body(),
            headers={
                "X-Puter-Proxy-Token": proxy_token,
                "Origin": "https://evil.example",
            },
        )
        self.assertEqual(untrusted[0], 403)
        self.assertNotIn("access-control-allow-origin", untrusted[1])
        self.assertEqual(self.upstream_requests, [])

        allowed = request_json(
            port,
            "POST",
            "/v1/chat/completions",
            body=self.chat_body(),
            headers={"X-Puter-Proxy-Token": proxy_token},
        )
        self.assertEqual(allowed[0], 200, allowed[2])
        self.assertEqual(allowed[2]["choices"][0]["message"]["content"], "hello")
        self.assertEqual(len(self.upstream_requests), 1)
        self.assertIn(
            FAKE_PUTER_TOKEN,
            self.upstream_requests[0]["headers"]["authorization"],
        )

    def test_explicit_origin_allowlist_and_preflight(self) -> None:
        port, proxy_token, _proc = self.start_proxy(
            {"PUTER_PROXY_ALLOWED_ORIGINS": "https://trusted.example"}
        )
        trusted_headers = {
            "X-Puter-Proxy-Token": proxy_token,
            "Origin": "https://trusted.example",
        }

        preflight = request_json(
            port,
            "OPTIONS",
            "/v1/chat/completions",
            headers={
                "Origin": "https://trusted.example",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type, x-puter-proxy-token",
            },
        )
        self.assertEqual(preflight[0], 204)
        self.assertEqual(
            preflight[1].get("access-control-allow-origin"),
            "https://trusted.example",
        )
        self.assertNotEqual(preflight[1].get("access-control-allow-origin"), "*")
        self.assertIn(
            "X-Puter-Proxy-Token",
            preflight[1].get("access-control-allow-headers", ""),
        )

        models = request_json(
            port, "GET", "/v1/models", headers=trusted_headers
        )
        self.assertEqual(models[0], 200)
        self.assertEqual(
            models[1].get("access-control-allow-origin"),
            "https://trusted.example",
        )
        self.assertEqual(models[1].get("vary"), "Origin")

        untrusted_preflight = request_json(
            port,
            "OPTIONS",
            "/v1/chat/completions",
            headers={
                "Origin": "https://evil.example",
                "Access-Control-Request-Method": "POST",
            },
        )
        self.assertEqual(untrusted_preflight[0], 403)
        self.assertNotIn("access-control-allow-origin", untrusted_preflight[1])

        untrusted_post = request_json(
            port,
            "POST",
            "/v1/chat/completions",
            body=self.chat_body(),
            headers={
                "X-Puter-Proxy-Token": proxy_token,
                "Origin": "https://evil.example",
            },
        )
        self.assertEqual(untrusted_post[0], 403)
        self.assertEqual(self.upstream_requests, [])

        trusted_post = request_json(
            port,
            "POST",
            "/v1/chat/completions",
            body=self.chat_body(),
            headers=trusted_headers,
        )
        self.assertEqual(trusted_post[0], 200)
        self.assertEqual(
            trusted_post[1].get("access-control-allow-origin"),
            "https://trusted.example",
        )

    def test_host_header_validation(self) -> None:
        port, _proxy_token, _proc = self.start_proxy()
        bad = request_json(
            port, "GET", "/health", host="evil.example"
        )
        self.assertEqual(bad[0], 403)
        other = request_json(
            port, "GET", "/health", host=f"127.0.0.1:{port + 1}"
        )
        self.assertEqual(other[0], 403)
        good = request_json(
            port, "GET", "/health", host=f"127.0.0.1:{port}"
        )
        self.assertEqual(good[0], 200)

    def test_request_body_limits_return_413(self) -> None:
        port, proxy_token, _proc = self.start_proxy(
            {"PUTER_PROXY_MAX_BODY_BYTES": "1024"}
        )
        headers = {
            "Content-Type": "application/json",
            "X-Puter-Proxy-Token": proxy_token,
        }
        declared = request_json(
            port,
            "POST",
            "/v1/chat/completions",
            body=self.chat_body("x" * 2048),
            headers=headers,
        )
        self.assertEqual(declared[0], 413)
        self.assertIn("too large", json.dumps(declared[2]))
        self.assertEqual(self.upstream_requests, [])

        chunked = request_chunked(
            port,
            "/v1/chat/completions",
            [b'{"model":"deepseek-flash","messages":[{"role":"user","content":"', b"x" * 2048, b'"}]}'],
            headers,
        )
        self.assertEqual(chunked[0], 413)
        self.assertEqual(self.upstream_requests, [])

        malformed = request_json(
            port,
            "POST",
            "/v1/chat/completions",
            body=None,
            headers={**headers, "Content-Type": "application/json"},
        )
        self.assertEqual(malformed[0], 400)

        ok = request_json(
            port,
            "POST",
            "/v1/chat/completions",
            body=self.chat_body("small"),
            headers=headers,
        )
        self.assertEqual(ok[0], 200)

    def test_concurrency_cap_returns_429(self) -> None:
        self.upstream_delay = 0.5
        port, proxy_token, _proc = self.start_proxy(
            {"PUTER_PROXY_MAX_CONCURRENCY": "1"}
        )
        headers = {
            "Content-Type": "application/json",
            "X-Puter-Proxy-Token": proxy_token,
        }
        results: list[tuple[int, dict[str, str], object]] = []
        first = threading.Thread(
            target=lambda: results.append(
                request_json(
                    port,
                    "POST",
                    "/v1/chat/completions",
                    body=self.chat_body("first"),
                    headers=headers,
                    timeout=5,
                )
            )
        )
        first.start()
        self.assertTrue(self.upstream_event.wait(timeout=3))
        second = request_json(
            port,
            "POST",
            "/v1/chat/completions",
            body=self.chat_body("second"),
            headers=headers,
        )
        self.assertEqual(second[0], 429)
        self.assertEqual(second[1].get("retry-after"), "1")
        self.assertEqual(len(self.upstream_requests), 1)
        first.join(timeout=5)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0][0], 200)
        third = request_json(
            port,
            "POST",
            "/v1/chat/completions",
            body=self.chat_body("third"),
            headers=headers,
        )
        self.assertEqual(third[0], 200)
        self.assertEqual(len(self.upstream_requests), 2)

    def test_request_timeout_returns_504_without_retrying(self) -> None:
        self.upstream_delay = 2.5
        port, proxy_token, _proc = self.start_proxy(
            {"PUTER_PROXY_REQUEST_TIMEOUT_MS": "1000"}
        )
        started = time.monotonic()
        status, _headers, data = request_json(
            port,
            "POST",
            "/v1/chat/completions",
            body=self.chat_body("slow"),
            headers={
                "Content-Type": "application/json",
                "X-Puter-Proxy-Token": proxy_token,
            },
            timeout=5,
        )
        elapsed = time.monotonic() - started
        self.assertEqual(status, 504, data)
        self.assertIn("timed out", json.dumps(data))
        self.assertGreaterEqual(elapsed, 0.9)
        self.assertLess(elapsed, 2.4)
        self.assertEqual(len(self.upstream_requests), 1)


@unittest.skipUnless(shutil.which("node"), "node is required for proxy tests")
class TorenProxyClientTest(unittest.TestCase):
    def test_cli_creates_and_sends_local_proxy_token(self) -> None:
        recorded: list[dict] = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                recorded.append(
                    {
                        "path": self.path,
                        "headers": {k.lower(): v for k, v in self.headers.items()},
                    }
                )
                payload = json.dumps(
                    {"object": "list", "data": [{"id": "deepseek-flash"}]}
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args) -> None:
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                token_path = os.path.join(tmp, "proxy-token")
                env = dict(os.environ)
                env["PUTER_PROXY_TOKEN_FILE"] = token_path
                env["TOREN_CONFIG"] = os.path.join(tmp, "config.json")
                env["TOREN_SESSIONS_DIR"] = os.path.join(tmp, "sessions")
                env["TOREN_ACCOUNT_FILE"] = os.path.join(tmp, "account.json")
                env["TOREN_PLAIN"] = "1"
                env["TOREN_NO_UPDATE_CHECK"] = "1"
                env["PUTER_PROXY_LOG"] = os.path.join(tmp, "proxy.log")
                for name in (
                    "TOREN_API_KEY",
                    "PUTER_API_KEY",
                    "TOREN_AI_TOKEN",
                    "PUTER_PROXY_API_KEY",
                    "TOREN_PROXY_URL",
                    "PUTER_PROXY_URL",
                ):
                    env.pop(name, None)
                proc = subprocess.run(
                    [
                        sys.executable,
                        str(ROOT / "toren"),
                        "-C",
                        tmp,
                        "--proxy",
                        f"http://127.0.0.1:{server.server_address[1]}",
                    ],
                    cwd=str(ROOT),
                    env=env,
                    input="/exit\n",
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                self.assertTrue(os.path.isfile(token_path))
                self.assertEqual(
                    stat.S_IMODE(os.stat(token_path).st_mode) & 0o077, 0
                )
                token = Path(token_path).read_text(encoding="utf-8").strip()
                self.assertEqual(len(token), 64)
                model_requests = [r for r in recorded if r["path"].endswith("/models")]
                self.assertTrue(model_requests, recorded)
                self.assertEqual(
                    model_requests[0]["headers"].get("x-puter-proxy-token"),
                    token,
                )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
