#!/usr/bin/env python3
"""Toren AI account signup, sign-in, and local session storage.

Toren AI requires an account so usage is tied to the account. This module
talks to the Toren AI worker's ``/auth`` endpoints and stores the session
token in ``~/.config/toren/account.json`` with mode 0600. It uses only the
Python standard library.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_AI_BASE = "https://toren-ai.csomeone301.workers.dev"
DEFAULT_ACCOUNT_PATH = "~/.config/toren/account.json"
USER_AGENT = "toren-account/1.0"
MAX_TOKEN_LENGTH = 4096


class AccountError(Exception):
    """A user-facing Toren AI account error."""

    def __init__(self, message: str, status: int = 0, code: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


def normalize_base(base: str | None) -> str:
    raw = str(base or "").strip().rstrip("/")
    if raw.endswith("/v1"):
        raw = raw[:-3].rstrip("/")
    return raw


def resolve_ai_base(base_url: str | None = None) -> str:
    """Return the Toren AI worker root URL (without a trailing /v1)."""
    raw = normalize_base(base_url or os.environ.get("TOREN_AI_URL") or DEFAULT_AI_BASE)
    return raw or DEFAULT_AI_BASE


def is_toren_ai_base(base: str) -> bool:
    """Return True when *base* points at the Toren AI worker."""
    candidate = normalize_base(base)
    if not candidate:
        return False
    default = normalize_base(DEFAULT_AI_BASE)
    configured = normalize_base(os.environ.get("TOREN_AI_URL") or DEFAULT_AI_BASE)
    if candidate in (default, configured):
        return True
    try:
        host = (urllib.parse.urlsplit(candidate).hostname or "").lower()
        default_host = (urllib.parse.urlsplit(default).hostname or "").lower()
    except Exception:
        return False
    return bool(host) and host == default_host


def resolve_account_path(path: str | None = None) -> str:
    raw = path or os.environ.get("TOREN_ACCOUNT_FILE") or DEFAULT_ACCOUNT_PATH
    return os.path.abspath(os.path.expanduser(raw))


def display_path(path: str) -> str:
    home = os.path.abspath(os.path.expanduser("~"))
    target = os.path.abspath(path)
    if target == home:
        return "~"
    prefix = home + os.sep
    if target.startswith(prefix):
        return "~" + target[len(home):]
    return target


def clean_token(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    token = value.strip()
    if not token or len(token) > MAX_TOKEN_LENGTH:
        return None
    if any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in token):
        return None
    return token


def save_account(
    token: str,
    email: str,
    base_url: str | None = None,
    path: str | None = None,
) -> str:
    """Atomically save the account session to disk with mode 0600."""
    cleaned = clean_token(token)
    if not cleaned:
        raise ValueError("invalid account token")
    address = str(email or "").strip()
    if not address:
        raise ValueError("missing account email")
    target = resolve_account_path(path)
    parent = os.path.dirname(target) or "."
    os.makedirs(parent, mode=0o700, exist_ok=True)
    try:
        os.chmod(parent, 0o700)
    except OSError:
        pass
    record = {
        "email": address,
        "token": cleaned,
        "base_url": resolve_ai_base(base_url),
        "saved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    fd, tmp = tempfile.mkstemp(prefix=".toren-account-", dir=parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(record, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, target)
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return target


def load_account(path: str | None = None) -> dict | None:
    try:
        with open(resolve_account_path(path), encoding="utf-8") as handle:
            data = json.load(handle)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    if not clean_token(data.get("token")):
        return None
    return data


def get_token(path: str | None = None) -> str:
    account = load_account(path)
    if not account:
        return ""
    return clean_token(account.get("token")) or ""


def clear_account(path: str | None = None) -> bool:
    target = resolve_account_path(path)
    try:
        os.unlink(target)
        return True
    except FileNotFoundError:
        return False
    except OSError:
        return False


def _request(
    method: str,
    endpoint: str,
    base_url: str | None = None,
    payload: dict | None = None,
    token: str | None = None,
    timeout: int = 30,
) -> dict:
    root = resolve_ai_base(base_url)
    url = root + endpoint
    data = None
    headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
            status = getattr(response, "status", 200)
    except urllib.error.HTTPError as exc:
        raw = ""
        try:
            raw = exc.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        message = f"Toren AI request failed ({exc.code})"
        code = ""
        try:
            parsed = json.loads(raw) if raw else {}
            error = parsed.get("error") if isinstance(parsed, dict) else None
            if isinstance(error, dict):
                message = str(error.get("message") or message)
                code = str(error.get("code") or "")
        except Exception:
            if raw.strip():
                message = raw.strip()[:300]
        raise AccountError(message, status=exc.code, code=code) from exc
    except urllib.error.URLError as exc:
        raise AccountError(f"could not reach {root}: {exc.reason}") from exc
    except Exception as exc:
        raise AccountError(f"could not reach {root}: {exc}") from exc
    try:
        parsed = json.loads(raw) if raw else {}
    except json.JSONDecodeError as exc:
        raise AccountError(f"server returned invalid JSON ({status})", status=status) from exc
    if status >= 400 or not isinstance(parsed, dict):
        raise AccountError("unexpected response from server", status=status)
    return parsed


def signup(email: str, password: str, base_url: str | None = None) -> dict:
    return _request(
        "POST",
        "/auth/signup",
        base_url,
        {"email": email, "password": password},
    )


def signin(email: str, password: str, base_url: str | None = None) -> dict:
    return _request(
        "POST",
        "/auth/signin",
        base_url,
        {"email": email, "password": password},
    )


def me(token: str, base_url: str | None = None) -> dict:
    return _request("GET", "/auth/me", base_url, token=token)


def logout(token: str, base_url: str | None = None) -> dict:
    return _request("POST", "/auth/logout", base_url, token=token)


def authenticate(
    mode: str,
    email: str,
    password: str,
    base_url: str | None = None,
    path: str | None = None,
) -> dict:
    """Sign up or sign in, save the session token, and return the result."""
    if mode == "signup":
        result = signup(email, password, base_url)
    elif mode == "signin":
        result = signin(email, password, base_url)
    else:
        raise ValueError("mode must be signup or signin")
    token = clean_token(result.get("token"))
    if not token:
        raise AccountError("server did not return an account token")
    account = result.get("account") if isinstance(result.get("account"), dict) else {}
    saved_email = str(account.get("email") or email or "").strip()
    root = resolve_ai_base(base_url)
    saved = save_account(token, saved_email, root, path)
    return {
        "token": token,
        "email": saved_email,
        "path": saved,
        "base_url": root,
        "account": account,
        "usage": result.get("usage") if isinstance(result.get("usage"), dict) else {},
    }


def format_usage(usage: dict | None) -> str:
    if not isinstance(usage, dict):
        return ""
    parts: list[str] = []
    for key, label in (("hourly", "hourly"), ("monthly", "monthly")):
        entry = usage.get(key)
        if not isinstance(entry, dict):
            continue
        limit = int(entry.get("limit") or 0)
        used = int(entry.get("used") or 0)
        raw_remaining = entry.get("remaining")
        remaining = int(raw_remaining) if raw_remaining is not None else max(0, limit - used)
        reset = str(entry.get("reset") or "")
        line = f"{label}: {used:,} / {limit:,} used ({remaining:,} left)"
        if reset:
            line += f", resets {reset}"
        parts.append(line)
    return " \u00b7 ".join(parts)
