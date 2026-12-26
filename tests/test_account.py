#!/usr/bin/env python3
"""Tests for Toren AI account signup/sign-in, token storage, and CLI gating.

These tests use only loopback HTTP servers, fake credentials, and temporary
files. They never read or write the real Toren account or config files.
"""

from __future__ import annotations

import http.server
import importlib.machinery
import importlib.util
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

import toren_account  # noqa: E402

HOURLY_LIMIT = 10_000_000
MONTHLY_LIMIT = 100_000_000


class _FakeAuthState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.accounts: dict[str, dict] = {}
        self.sessions: dict[str, str] = {}
        self.usage: dict[str, dict] = {}
        self.requests: list[dict] = []
        self.next_id = 0
        self.next_token = 0

    def reset(self) -> None:
        with self.lock:
            self.accounts.clear()
            self.sessions.clear()
            self.usage.clear()
            self.requests.clear()
            self.next_id = 0
            self.next_token = 0

    def account_view(self, email: str) -> dict:
        account = self.accounts[email]
        return {
            "id": account["id"],
            "email": email,
            "created_at": 1700000000000,
        }

    def usage_view(self, email: str) -> dict:
        used = self.usage.setdefault(email, {"hourly": 0, "monthly": 0})
        return {
            "hourly": {
                "limit": HOURLY_LIMIT,
                "used": used["hourly"],
                "remaining": max(0, HOURLY_LIMIT - used["hourly"]),
                "reset": "2026-12-26T17:00:00.000Z",
            },
            "monthly": {
                "limit": MONTHLY_LIMIT,
                "used": used["monthly"],
                "remaining": max(0, MONTHLY_LIMIT - used["monthly"]),
                "reset": "2027-01-01T00:00:00.000Z",
            },
        }


STATE = _FakeAuthState()


class _AuthHandler(http.server.BaseHTTPRequestHandler):
    def _send(self, status: int, data: dict) -> None:
        raw = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or "0")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            data = {}
        return data if isinstance(data, dict) else {}

    def _bearer(self) -> str:
        header = self.headers.get("Authorization") or ""
        if header.lower().startswith("bearer "):
            return header[7:].strip()
        return ""

    def _session_email(self) -> str | None:
        token = self._bearer()
        with STATE.lock:
            return STATE.sessions.get(token)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/v1/models":
            with STATE.lock:
                STATE.requests.append(
                    {
                        "method": "GET",
                        "path": self.path,
                        "authorization": self.headers.get("Authorization") or "",
                    }
                )
            if self._session_email() is None:
                self._send(
                    401,
                    {
                        "error": {
                            "message": "Your Toren AI session is invalid or expired. Run `toren signin` (or POST /auth/signin) to sign in again.",
                            "type": "authentication_error",
                            "code": "invalid_account_token",
                        }
                    },
                )
                return
            self._send(
                200,
                {"data": [{"id": "deepseek/deepseek-v4.1-flash-1214-free"}]},
            )
            return
        if self.path == "/auth/me":
            email = self._session_email()
            if email is None:
                self._send(
                    401,
                    {
                        "error": {
                            "message": "Your Toren AI session is invalid or expired. Run `toren signin` (or POST /auth/signin) to sign in again.",
                            "type": "authentication_error",
                            "code": "invalid_account_token",
                        }
                    },
                )
                return
            with STATE.lock:
                self._send(
                    200,
                    {
                        "ok": True,
                        "account": STATE.account_view(email),
                        "usage": STATE.usage_view(email),
                    },
                )
            return
        self._send(404, {"error": {"message": "Not found", "type": "not_found"}})

    def do_POST(self) -> None:  # noqa: N802
        data = self._body()
        if self.path == "/auth/signup":
            email = str(data.get("email") or "").strip().lower()
            password = str(data.get("password") or "")
            if "@" not in email or "." not in email.rsplit("@", 1)[-1]:
                self._send(400, {"error": {"message": "Enter a valid email address.", "code": "invalid_email"}})
                return
            if len(password) < 8:
                self._send(400, {"error": {"message": "Password must be at least 8 characters.", "code": "weak_password"}})
                return
            with STATE.lock:
                if email in STATE.accounts:
                    self._send(
                        409,
                        {
                            "error": {
                                "message": "An account with this email already exists. Sign in with `toren signin` (or POST /auth/signin).",
                                "code": "email_taken",
                            }
                        },
                    )
                    return
                STATE.next_id += 1
                STATE.next_token += 1
                STATE.accounts[email] = {
                    "id": "acct-%d" % STATE.next_id,
                    "password": password,
                }
                STATE.usage[email] = {"hourly": 0, "monthly": 0}
                token = "fake-account-token-%d" % STATE.next_token
                STATE.sessions[token] = email
                self._send(
                    201,
                    {
                        "ok": True,
                        "token": token,
                        "account": STATE.account_view(email),
                        "usage": STATE.usage_view(email),
                    },
                )
            return
        if self.path == "/auth/signin":
            email = str(data.get("email") or "").strip().lower()
            password = str(data.get("password") or "")
            with STATE.lock:
                account = STATE.accounts.get(email)
                if account is None or account["password"] != password:
                    self._send(
                        401,
                        {
                            "error": {
                                "message": "Invalid email or password.",
                                "code": "invalid_credentials",
                            }
                        },
                    )
                    return
                STATE.next_token += 1
                token = "fake-account-token-%d" % STATE.next_token
                STATE.sessions[token] = email
                self._send(
                    200,
                    {
                        "ok": True,
                        "token": token,
                        "account": STATE.account_view(email),
                        "usage": STATE.usage_view(email),
                    },
                )
            return
        if self.path == "/auth/logout":
            token = self._bearer()
            with STATE.lock:
                existed = STATE.sessions.pop(token, None) is not None
            if not existed:
                self._send(
                    401,
                    {
                        "error": {
                            "message": "Missing account token.",
                            "type": "authentication_error",
                            "code": "account_required",
                        }
                    },
                )
                return
            self._send(200, {"ok": True})
            return
        self._send(404, {"error": {"message": "Not found", "type": "not_found"}})

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return


def _load_toren_module():
    name = "toren_cli_for_account_tests"
    if name in sys.modules:
        return sys.modules[name]
    loader = importlib.machinery.SourceFileLoader(name, str(ROOT / "toren"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    loader.exec_module(module)
    return module


class AccountModuleTest(unittest.TestCase):
    def setUp(self) -> None:
        STATE.reset()
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _AuthHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.root = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def test_default_base_and_detection(self) -> None:
        self.assertEqual(
            toren_account.DEFAULT_AI_BASE,
            "https://toren-ai." + "csome" + "one301.workers.dev",
        )
        self.assertEqual(
            toren_account.resolve_ai_base("https://example.test/v1/"),
            "https://example.test",
        )
        self.assertTrue(
            toren_account.is_toren_ai_base(
                toren_account.DEFAULT_AI_BASE.rstrip("/") + "/v1"
            )
        )
        self.assertFalse(toren_account.is_toren_ai_base("https://example.test/v1"))
        old = os.environ.get("TOREN_AI_URL")
        try:
            os.environ["TOREN_AI_URL"] = self.root
            self.assertTrue(toren_account.is_toren_ai_base(self.root + "/v1"))
        finally:
            if old is None:
                os.environ.pop("TOREN_AI_URL", None)
            else:
                os.environ["TOREN_AI_URL"] = old

    def test_save_load_clear_and_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "toren", "account.json")
            saved = toren_account.save_account(
                "fake-account-token-123", "alice@example.test", self.root, path
            )
            self.assertEqual(saved, path)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            self.assertEqual(
                stat.S_IMODE(os.stat(os.path.dirname(path)).st_mode), 0o700
            )
            data = toren_account.load_account(path)
            self.assertIsNotNone(data)
            assert data is not None
            self.assertEqual(data["email"], "alice@example.test")
            self.assertEqual(data["token"], "fake-account-token-123")
            self.assertEqual(data["base_url"], self.root)
            self.assertEqual(toren_account.get_token(path), "fake-account-token-123")
            self.assertTrue(toren_account.clear_account(path))
            self.assertFalse(os.path.exists(path))
            self.assertFalse(toren_account.clear_account(path))
            with self.assertRaises(ValueError):
                toren_account.save_account("bad token", "alice@example.test", path=path)
            self.assertFalse(os.path.exists(path))

    def test_signup_signin_me_logout_module(self) -> None:
        created = toren_account.signup(
            "alice@example.test", "correct-horse", self.root
        )
        self.assertTrue(created["ok"])
        self.assertEqual(created["account"]["email"], "alice@example.test")
        token = created["token"]
        with self.assertRaises(toren_account.AccountError) as ctx:
            toren_account.signup("alice@example.test", "correct-horse", self.root)
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(ctx.exception.code, "email_taken")
        with self.assertRaises(toren_account.AccountError) as ctx:
            toren_account.signin("alice@example.test", "wrong-password", self.root)
        self.assertEqual(ctx.exception.status, 401)
        signed_in = toren_account.signin(
            "alice@example.test", "correct-horse", self.root
        )
        self.assertNotEqual(signed_in["token"], token)
        info = toren_account.me(signed_in["token"], self.root)
        self.assertEqual(info["account"]["email"], "alice@example.test")
        self.assertEqual(info["usage"]["hourly"]["limit"], HOURLY_LIMIT)
        self.assertEqual(info["usage"]["monthly"]["limit"], MONTHLY_LIMIT)
        self.assertTrue(toren_account.logout(signed_in["token"], self.root)["ok"])
        with self.assertRaises(toren_account.AccountError) as ctx:
            toren_account.me(signed_in["token"], self.root)
        self.assertEqual(ctx.exception.status, 401)

    def test_authenticate_saves_session(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "account.json")
            result = toren_account.authenticate(
                "signup",
                "bob@example.test",
                "correct-horse",
                base_url=self.root,
                path=path,
            )
            self.assertEqual(result["email"], "bob@example.test")
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            saved = toren_account.load_account(path)
            assert saved is not None
            self.assertEqual(saved["token"], result["token"])

    def test_cli_signup_account_and_signout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            account_path = os.path.join(tmp, "account.json")
            config_path = os.path.join(tmp, "config.json")
            env = dict(os.environ)
            env["TOREN_ACCOUNT_FILE"] = account_path
            env["TOREN_CONFIG"] = config_path
            env["TOREN_AI_URL"] = self.root
            env["TOREN_PLAIN"] = "1"
            for key in ("TOREN_API_KEY", "PUTER_API_KEY", "TOREN_AI_TOKEN", "TOREN_PROXY_URL"):
                env.pop(key, None)

            signup = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "toren"),
                    "signup",
                    "--email",
                    "cli@example.test",
                    "--password-stdin",
                ],
                cwd=str(ROOT),
                env=env,
                input="cli-password\n",
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(signup.returncode, 0, signup.stderr)
            self.assertIn("Account created as cli@example.test", signup.stdout)
            self.assertNotIn("cli-password", signup.stdout)
            saved = json.loads(Path(account_path).read_text(encoding="utf-8"))
            token = saved["token"]
            self.assertTrue(token.startswith("fake-account-token-"))
            self.assertNotIn(token, signup.stdout)
            self.assertEqual(stat.S_IMODE(os.stat(account_path).st_mode), 0o600)

            with STATE.lock:
                STATE.usage["cli@example.test"] = {"hourly": 123, "monthly": 456}

            account = subprocess.run(
                [sys.executable, str(ROOT / "toren"), "account", "--json"],
                cwd=str(ROOT),
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(account.returncode, 0, account.stderr)
            self.assertNotIn(token, account.stdout)
            payload = json.loads(account.stdout)
            self.assertTrue(payload["signed_in"])
            self.assertEqual(payload["email"], "cli@example.test")
            self.assertEqual(payload["usage"]["hourly"]["used"], 123)
            self.assertEqual(payload["usage"]["monthly"]["used"], 456)

            signout = subprocess.run(
                [sys.executable, str(ROOT / "toren"), "signout"],
                cwd=str(ROOT),
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(signout.returncode, 0, signout.stderr)
            self.assertIn("signed out of Toren AI", signout.stdout)
            self.assertFalse(os.path.exists(account_path))

    def test_cli_signin_error_and_missing_account(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            account_path = os.path.join(tmp, "account.json")
            env = dict(os.environ)
            env["TOREN_ACCOUNT_FILE"] = account_path
            env["TOREN_CONFIG"] = os.path.join(tmp, "config.json")
            env["TOREN_AI_URL"] = self.root
            env["TOREN_PLAIN"] = "1"

            missing = subprocess.run(
                [sys.executable, str(ROOT / "toren"), "account"],
                cwd=str(ROOT),
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(missing.returncode, 1)
            self.assertIn("not signed in to Toren AI", missing.stdout)

            signup = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "toren"),
                    "signup",
                    "--email",
                    "err@example.test",
                    "--password-stdin",
                ],
                cwd=str(ROOT),
                env=env,
                input="wrong-horse\n",
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(signup.returncode, 0, signup.stderr)
            os.unlink(account_path)

            signin = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "toren"),
                    "signin",
                    "--email",
                    "err@example.test",
                    "--password-stdin",
                ],
                cwd=str(ROOT),
                env=env,
                input="not-the-password\n",
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(signin.returncode, 1)
            self.assertIn("Invalid email or password.", signin.stdout)
            self.assertFalse(os.path.exists(account_path))


class TorenAiCliGatingTest(unittest.TestCase):
    def setUp(self) -> None:
        STATE.reset()
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _AuthHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.root = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def _env(self, tmp: str) -> dict:
        env = dict(os.environ)
        env["TOREN_ACCOUNT_FILE"] = os.path.join(tmp, "account.json")
        env["TOREN_CONFIG"] = os.path.join(tmp, "config.json")
        env["TOREN_SESSIONS_DIR"] = os.path.join(tmp, "sessions")
        env["TOREN_AI_URL"] = self.root
        env["TOREN_PROXY_URL"] = self.root + "/v1"
        env["TOREN_PLAIN"] = "1"
        for key in ("TOREN_API_KEY", "PUTER_API_KEY", "TOREN_AI_TOKEN"):
            env.pop(key, None)
        return env

    def test_requires_account_before_starting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = self._env(tmp)
            proc = subprocess.run(
                [sys.executable, str(ROOT / "toren"), "-C", tmp],
                cwd=str(ROOT),
                env=env,
                input="/exit\n",
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(proc.returncode, 1)
            self.assertIn("Toren AI requires a free account", proc.stdout)
            self.assertIn("toren signup", proc.stdout)
            self.assertIn("toren signin", proc.stdout)
            self.assertEqual(STATE.requests, [])

    def test_saved_account_token_is_sent_to_models_endpoint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = self._env(tmp)
            created = toren_account.authenticate(
                "signup",
                "gated@example.test",
                "correct-horse",
                base_url=self.root,
                path=env["TOREN_ACCOUNT_FILE"],
            )
            proc = subprocess.run(
                [sys.executable, str(ROOT / "toren"), "-C", tmp, "--proxy", self.root + "/v1"],
                cwd=str(ROOT),
                env=env,
                input="/exit\n",
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            model_requests = [r for r in STATE.requests if r["path"] == "/v1/models"]
            self.assertEqual(len(model_requests), 1)
            self.assertEqual(
                model_requests[0]["authorization"], "Bearer " + created["token"]
            )


class QuotaHeaderTest(unittest.TestCase):
    def test_capture_and_format_hourly_and_monthly(self) -> None:
        mod = _load_toren_module()
        mod.STATE["quota"] = dict(mod.STATE["quota"])
        headers = {
            "x-toren-hourly-limit-tokens": "10000000",
            "x-toren-hourly-used-tokens": "900000",
            "x-toren-hourly-remaining-tokens": "9100000",
            "x-toren-hourly-limit-reset": "2026-12-26T17:00:00.000Z",
            "x-toren-monthly-limit-tokens": "100000000",
            "x-toren-monthly-used-tokens": "5000",
            "x-toren-monthly-remaining-tokens": "99995000",
            "x-toren-monthly-limit-reset": "2027-01-01T00:00:00.000Z",
            "x-toren-limit-tokens": "10000000",
            "x-toren-used-tokens": "900000",
            "x-toren-remaining-tokens": "9100000",
            "x-toren-limit-reset": "2026-12-26T17:00:00.000Z",
        }
        mod._capture_quota(headers)
        quota = mod.STATE["quota"]
        self.assertEqual(quota["hourly"]["used"], 900000)
        self.assertEqual(quota["monthly"]["used"], 5000)
        self.assertEqual(quota["window"], "hourly")
        self.assertEqual(quota["limit"], HOURLY_LIMIT)
        text = mod.quota_context_text(quota)
        self.assertIn("hourly 900,000 / 10,000,000 used", text)
        self.assertIn("monthly 5,000 / 100,000,000 used", text)

        binding = mod.quota_binding(quota)
        assert binding is not None
        self.assertEqual(binding[0], "hourly")


if __name__ == "__main__":
    unittest.main()
