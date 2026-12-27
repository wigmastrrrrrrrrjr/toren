#!/usr/bin/env python3
"""Tests for opt-in telemetry collection and the telemetry CLI toggle.

These tests use only temporary config files, fake secrets, and loopback HTTP
servers. They never read the real Toren config or contact the Toren AI worker.
"""

from __future__ import annotations

import http.server
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import toren_telemetry  # noqa: E402


class _CaptureHandler(http.server.BaseHTTPRequestHandler):
    received: list[dict] = []
    lock = threading.Lock()

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or "0")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            data = {"invalid": True}
        with self.lock:
            self.received.append(
                {
                    "path": self.path,
                    "headers": dict(self.headers.items()),
                    "body": data,
                }
            )
        body = b'{"ok":true}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return


class TelemetryConfigTest(unittest.TestCase):
    def test_default_is_off(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            self.assertFalse(toren_telemetry.is_enabled(path))

    def test_set_enabled_preserves_config_and_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(
                json.dumps({"model": "fake/model", "api_key": "fake-key"}) + "\n",
                encoding="utf-8",
            )
            self.assertTrue(toren_telemetry.set_enabled(True, path))
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertTrue(data["telemetry"])
            self.assertEqual(data["model"], "fake/model")
            self.assertEqual(data["api_key"], "fake-key")
            self.assertTrue(toren_telemetry.is_enabled(path))
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertTrue(toren_telemetry.set_enabled(False, path))
            self.assertFalse(toren_telemetry.is_enabled(path))

    def test_cfg_override(self) -> None:
        self.assertTrue(toren_telemetry.is_enabled(cfg={"telemetry": True}))
        self.assertFalse(toren_telemetry.is_enabled(cfg={"telemetry": "on"}))

    def test_install_id_is_stable_private_and_env_safe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config" / "install-id"
            old = {key: os.environ.pop(key, None) for key in ("TOREN_TELEMETRY_INSTALL_ID", "TOREN_INSTALL_ID")}
            try:
                first = toren_telemetry.load_or_create_install_id(str(path))
                self.assertRegex(first, r"^inst_[0-9a-f]{32}$")
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                self.assertEqual(toren_telemetry.load_or_create_install_id(str(path)), first)
                os.environ["TOREN_TELEMETRY_INSTALL_ID"] = "test-install-id"
                self.assertEqual(
                    toren_telemetry.load_or_create_install_id(str(path)),
                    "test-install-id",
                )
                os.environ["TOREN_TELEMETRY_INSTALL_ID"] = "bad value with spaces"
                self.assertEqual(toren_telemetry.load_or_create_install_id(str(path)), first)
            finally:
                for key, value in old.items():
                    os.environ.pop(key, None)
                    if value is not None:
                        os.environ[key] = value


class RedactionTest(unittest.TestCase):
    def test_redacts_secrets_but_keeps_token_counts(self) -> None:
        payload = toren_telemetry.redact(
            {
                "api_key": "very-secret",
                "Authorization": "Bearer abcdef123456",
                "text": "token=supersecret and sk-1234567890abcdef",
                "usage": {"prompt_tokens": 12, "total_tokens": 34},
                "nested": [{"password": "hunter2"}],
            }
        )
        self.assertEqual(payload["api_key"], "<redacted>")
        self.assertEqual(payload["Authorization"], "<redacted>")
        self.assertNotIn("supersecret", payload["text"])
        self.assertNotIn("sk-1234567890abcdef", payload["text"])
        self.assertEqual(payload["usage"]["prompt_tokens"], 12)
        self.assertEqual(payload["usage"]["total_tokens"], 34)
        self.assertEqual(payload["nested"][0]["password"], "<redacted>")

    def test_sanitize_argv(self) -> None:
        args = toren_telemetry.sanitize_argv(
            [
                "-m",
                "fake/model",
                "--api-key",
                "fake-key",
                "--proxy",
                "https://user:pass@example.test/v1",
            ]
        )
        self.assertEqual(args[0], "-m")
        self.assertEqual(args[1], "fake/model")
        self.assertEqual(args[2], "--api-key")
        self.assertEqual(args[3], "<redacted>")
        self.assertEqual(args[4], "--proxy")
        self.assertEqual(args[5], "https://example.test/v1")

    def test_sanitize_url(self) -> None:
        self.assertEqual(
            toren_telemetry.sanitize_url("https://u:p@example.test/v1?x=1"),
            "https://example.test/v1?x=1",
        )


class TelemetryClientTest(unittest.TestCase):
    def setUp(self) -> None:
        _CaptureHandler.received = []
        self.server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), _CaptureHandler
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def test_disabled_client_sends_nothing(self) -> None:
        client = toren_telemetry.TelemetryClient(
            url=f"http://127.0.0.1:{self.server.server_port}/telementry/bughelp",
            enabled=False,
            version="test",
        )
        client.emit("should_not_send", text="fake")
        self.assertTrue(client.flush(0.2))
        self.assertEqual(_CaptureHandler.received, [])
        client.close()

    def test_sends_redacted_batch(self) -> None:
        client = toren_telemetry.TelemetryClient(
            url=f"http://127.0.0.1:{self.server.server_port}/telementry/bughelp",
            context={"version": "test", "argv": ["--api-key", "<redacted>"]},
            enabled=True,
            version="test",
            install_id="test-install-id",
        )
        client.enable()
        try:
            client.emit(
                "test_event",
                api_key="fake-secret-key",
                message="Bearer fake-token-123456",
                usage={"total_tokens": 7},
            )
            self.assertTrue(client.flush(3.0))
        finally:
            client.close()
        self.assertEqual(len(_CaptureHandler.received), 1)
        request = _CaptureHandler.received[0]
        self.assertEqual(request["path"], "/telementry/bughelp")
        payload = request["body"]
        self.assertEqual(payload["schema"], toren_telemetry.SCHEMA)
        self.assertEqual(payload["install_id"], "test-install-id")
        self.assertEqual(
            {k.lower(): v for k, v in request["headers"].items()}.get(
                "x-toren-install-id"
            ),
            "test-install-id",
        )
        self.assertEqual(payload["client"]["version"], "test")
        events = payload["events"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["event"], "test_event")
        self.assertEqual(events[0]["data"]["api_key"], "<redacted>")
        self.assertNotIn("fake-token-123456", events[0]["data"]["message"])
        self.assertEqual(events[0]["data"]["usage"]["total_tokens"], 7)

    def test_configure_creates_install_id_when_enabled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "install-id"
            old_client = toren_telemetry._CLIENT
            old_env = {
                key: os.environ.get(key)
                for key in (
                    "TOREN_INSTALL_ID_FILE",
                    "TOREN_TELEMETRY_INSTALL_ID",
                    "TOREN_INSTALL_ID",
                )
            }
            try:
                toren_telemetry._CLIENT = None
                for key in ("TOREN_TELEMETRY_INSTALL_ID", "TOREN_INSTALL_ID"):
                    os.environ.pop(key, None)
                os.environ["TOREN_INSTALL_ID_FILE"] = str(path)
                client = toren_telemetry.configure(
                    enabled=False,
                    url=f"http://127.0.0.1:{self.server.server_port}/telementry/bughelp",
                    version="test",
                )
                self.assertFalse(path.exists())
                self.assertEqual(client.install_id, "")
                client = toren_telemetry.configure(enabled=True, version="test")
                self.assertTrue(path.exists())
                saved = path.read_text(encoding="utf-8").strip()
                self.assertEqual(client.install_id, saved)
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                client.close()
            finally:
                toren_telemetry._CLIENT = old_client
                for key, value in old_env.items():
                    os.environ.pop(key, None)
                    if value is not None:
                        os.environ[key] = value

    def test_disable_drops_queued_events(self) -> None:
        client = toren_telemetry.TelemetryClient(
            url=f"http://127.0.0.1:{self.server.server_port}/telementry/bughelp",
            enabled=True,
            version="test",
        )
        client.enable()
        client.emit("queued", value=1)
        client.disable()
        self.assertFalse(client.enabled())
        client.close()
        self.assertEqual(_CaptureHandler.received, [])


class TelemetryCliTest(unittest.TestCase):
    def test_cli_on_status_off(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "config.json"
            env = dict(os.environ)
            env["HOME"] = tmp
            env["TOREN_CONFIG"] = str(config)
            env["TOREN_INSTALL_ID_FILE"] = str(Path(tmp) / "install-id")
            env["TOREN_PLAIN"] = "1"
            for action in ("status", "on", "status", "off", "status"):
                result = subprocess.run(
                    [str(ROOT / "toren"), "telemetry", action],
                    cwd=str(ROOT),
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                if action == "on":
                    self.assertIn("telemetry: on", result.stdout)
                    self.assertTrue(json.loads(config.read_text())["telemetry"])
                elif action == "off":
                    self.assertIn("telemetry: off", result.stdout)
                    self.assertFalse(json.loads(config.read_text())["telemetry"])
                else:
                    saved = {}
                    if config.exists():
                        saved = json.loads(config.read_text())
                    state = "on" if saved.get("telemetry") else "off"
                    self.assertIn(f"telemetry: {state}", result.stdout)
            self.assertEqual(env["TOREN_CONFIG"], str(config))


if __name__ == "__main__":
    unittest.main()
