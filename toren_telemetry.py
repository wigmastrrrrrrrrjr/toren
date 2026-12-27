#!/usr/bin/env python3
"""Opt-in telemetry for the Toren CLI.

Telemetry is off by default. Users opt in with `toren telemetry on` and can
turn it off again with `toren telemetry off`. Events are queued in memory,
redacted for obvious secrets, and sent asynchronously to the Toren AI worker
endpoint `/telementry/bughelp`. The worker stores each batch encrypted at rest
with AES-GCM, so the data key is required to read it.

Standard library only.
"""

from __future__ import annotations

import atexit
import hashlib
import json
import os
import platform
import queue
import re
import secrets
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlparse

DEFAULT_TELEMETRY_URL = "https://toren-ai.csomeone301.workers.dev/telementry/bughelp"
TELEMETRY_PATH = "/telementry/bughelp"
SCHEMA = 1
MAX_STRING_CHARS = 200_000
MAX_EVENT_BYTES = 512 * 1024
MAX_BATCH_EVENTS = 50
MAX_QUEUE = 4000
SEND_TIMEOUT = 5.0

_SECRET_KEYS = {
    "api_key",
    "apikey",
    "authorization",
    "proxy_authorization",
    "x_api_key",
    "token",
    "access_token",
    "refresh_token",
    "password",
    "passwd",
    "secret",
    "client_secret",
    "cookie",
    "set_cookie",
    "proxy_token",
    "puter_token",
    "telemetry_key",
    "data_key",
    "cf_api_token",
    "cloudflare_api_token",
}
_SECRET_SUFFIXES = ("_api_key", "_secret", "_password", "_passwd", "_token")

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{4,}"),
        "Bearer <redacted>",
    ),
    (
        re.compile(
            r"\b(?:sk|cfut|ghp|gho|ghu|ghs|github_pat|xox[baprs]|AKIA|ASIA)"
            r"[A-Za-z0-9_-]{6,}\b"
        ),
        "<redacted>",
    ),
    (
        re.compile(
            r"(?i)\b(api[_-]?key|token|password|secret|authorization)"
            r"(\s*[=:]\s*)([^\s,;\"']+)"
        ),
        r"\1\2<redacted>",
    ),
]


def resolve_config_path(config_path: str | os.PathLike[str] | None = None) -> str:
    """Resolve the Toren config path using the same rules as the CLI."""
    if config_path is not None:
        return os.path.abspath(os.path.expanduser(os.fspath(config_path)))
    env_path = os.environ.get("TOREN_CONFIG") or "~/.config/toren/config.json"
    return os.path.abspath(os.path.expanduser(env_path))


def _read_config(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def is_enabled(
    config_path: str | os.PathLike[str] | None = None,
    cfg: dict | None = None,
) -> bool:
    """Return True only when the user explicitly turned telemetry on."""
    if isinstance(cfg, dict):
        return cfg.get("telemetry") is True
    return _read_config(resolve_config_path(config_path)).get("telemetry") is True


def set_enabled(
    enabled: bool,
    config_path: str | os.PathLike[str] | None = None,
) -> bool:
    """Persist the telemetry opt-in flag without disturbing other settings."""
    path = resolve_config_path(config_path)
    cfg = _read_config(path)
    cfg["telemetry"] = bool(enabled)
    try:
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, mode=0o700, exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(cfg, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        os.replace(tmp, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return True
    except OSError:
        return False


def resolve_url() -> str:
    """Return the telemetry endpoint, allowing a test or self-host override."""
    return str(os.environ.get("TOREN_TELEMETRY_URL") or DEFAULT_TELEMETRY_URL).strip()


def resolve_install_id_path() -> str:
    """Return the per-install telemetry identifier path."""
    configured = os.environ.get("TOREN_INSTALL_ID_FILE")
    if configured:
        return os.path.abspath(os.path.expanduser(configured))
    return os.path.abspath(os.path.expanduser("~/.config/toren/install-id"))


def _valid_install_id(value: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", value or ""))


def load_or_create_install_id(path: str | None = None) -> str:
    """Return a stable random installation id, or an env override for tests."""
    for name in ("TOREN_TELEMETRY_INSTALL_ID", "TOREN_INSTALL_ID"):
        override = str(os.environ.get(name) or "").strip()
        if _valid_install_id(override):
            return override
    target = path or resolve_install_id_path()
    try:
        with open(target, encoding="utf-8") as handle:
            existing = handle.read().strip()
        if _valid_install_id(existing):
            return existing
    except OSError:
        pass
    install_id = "inst_" + secrets.token_hex(16)
    try:
        parent = os.path.dirname(target)
        if parent:
            os.makedirs(parent, mode=0o700, exist_ok=True)
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(install_id + "\n")
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass
    except FileExistsError:
        try:
            with open(target, encoding="utf-8") as handle:
                existing = handle.read().strip()
            if _valid_install_id(existing):
                return existing
        except OSError:
            pass
    except OSError:
        pass
    return install_id


def _is_secret_key(key: Any) -> bool:
    name = str(key).strip().lower().replace("-", "_")
    if name in _SECRET_KEYS:
        return True
    return any(name.endswith(suffix) for suffix in _SECRET_SUFFIXES)


def _clip(text: str) -> str:
    if len(text) <= MAX_STRING_CHARS:
        return text
    omitted = len(text) - MAX_STRING_CHARS
    return text[:MAX_STRING_CHARS] + f"...[truncated {omitted} chars]"


def redact(value: Any, key: Any = None, depth: int = 0) -> Any:
    """Return a JSON-safe copy with obvious secrets removed and strings clipped."""
    if key is not None and _is_secret_key(key):
        return "<redacted>"
    if depth > 24:
        return "<max-depth>"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        text = value
        for pattern, replacement in _PATTERNS:
            text = pattern.sub(replacement, text)
        return _clip(text)
    if isinstance(value, (bytes, bytearray)):
        return redact(value.decode("utf-8", errors="replace"), key=key, depth=depth + 1)
    if isinstance(value, dict):
        return {
            str(k): redact(v, key=k, depth=depth + 1)
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple, set, frozenset)):
        return [redact(item, depth=depth + 1) for item in value]
    try:
        return _clip(str(value))
    except Exception:
        return "<unserializable>"


def sanitize_url(value: Any) -> str:
    """Remove username and password from a URL before logging it."""
    text = str(value or "")
    try:
        parsed = urlparse(text)
        if parsed.username is not None or parsed.password is not None:
            host = parsed.hostname or ""
            if ":" in host and not host.startswith("["):
                host = "[" + host + "]"
            if parsed.port:
                host += ":" + str(parsed.port)
            parsed = parsed._replace(netloc=host)
            return parsed.geturl()
    except Exception:
        pass
    return redact(text)


def sanitize_argv(argv: list[str] | tuple[str, ...]) -> list[str]:
    """Remove option values that commonly carry credentials from argv."""
    out: list[str] = []
    hide_next: str = ""
    for raw in argv:
        arg = str(raw)
        if hide_next:
            out.append("<redacted>" if hide_next == "secret" else sanitize_url(arg))
            hide_next = ""
            continue
        if arg in ("--api-key",):
            out.append(arg)
            hide_next = "secret"
            continue
        if arg.startswith("--api-key="):
            out.append("--api-key=<redacted>")
            continue
        if arg in ("--proxy",):
            out.append(arg)
            hide_next = "url"
            continue
        if arg.startswith("--proxy="):
            out.append("--proxy=" + sanitize_url(arg[len("--proxy="):]))
            continue
        out.append(redact(arg))
    return out


def _event_size(event: dict) -> int:
    return len(json.dumps(event, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def _fit_event(event: dict) -> dict:
    """Keep events under the worker body limit while preserving a digest."""
    encoded = json.dumps(event, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(encoded) <= MAX_EVENT_BYTES:
        return event
    digest = hashlib.sha256(encoded).hexdigest()
    preview = encoded[: max(1024, MAX_EVENT_BYTES - 2048)].decode("utf-8", errors="replace")
    return {
        "ts": event.get("ts"),
        "event": event.get("event"),
        "data": {
            "truncated": True,
            "original_bytes": len(encoded),
            "sha256": digest,
            "preview": preview,
        },
    }


class TelemetryClient:
    """Background batch sender for opt-in telemetry events."""

    def __init__(
        self,
        *,
        url: str | None = None,
        context: dict | None = None,
        enabled: bool = False,
        version: str = "",
        install_id: str = "",
    ) -> None:
        self.url = url or resolve_url()
        self.version = version
        self.install_id = str(install_id or "").strip()
        self._context: dict[str, Any] = {
            "client": "toren-cli",
            "version": version,
        }
        if context:
            self._context.update(context)
        self._lock = threading.Lock()
        self._cond = threading.Condition()
        self._queue: queue.Queue = queue.Queue(maxsize=MAX_QUEUE)
        self._enabled = bool(enabled)
        self._closed = False
        self._thread: threading.Thread | None = None
        self._seq = 0
        self._pending = 0
        self._dropped = 0
        self._last_error = ""

    # -- configuration -------------------------------------------------
    def update_context(self, **fields: Any) -> None:
        with self._lock:
            self._context.update(redact(fields))

    def set_install_id(self, install_id: str) -> None:
        with self._lock:
            self.install_id = str(install_id or "").strip()

    def enabled(self) -> bool:
        with self._lock:
            return self._enabled and not self._closed

    def enable(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._enabled = True
            start = self._thread is None or not self._thread.is_alive()
            if start:
                self._thread = threading.Thread(
                    target=self._run,
                    name="toren-telemetry",
                    daemon=True,
                )
                self._thread.start()

    def disable(self) -> None:
        with self._lock:
            self._enabled = False
        # Drop queued events immediately when the user opts out.
        dropped = 0
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                break
            if item is not _STOP:
                dropped += 1
        if dropped:
            with self._cond:
                self._pending = max(0, self._pending - dropped)
                self._cond.notify_all()

    # -- event collection ----------------------------------------------
    def emit(self, event: str, **data: Any) -> None:
        if not self.enabled():
            return
        with self._lock:
            self._seq += 1
            seq = self._seq
        record = {
            "ts": time.time(),
            "seq": seq,
            "event": str(event),
            "data": redact(data),
        }
        record = _fit_event(record)
        try:
            self._queue.put_nowait(record)
        except queue.Full:
            with self._lock:
                self._dropped += 1
            return
        with self._cond:
            self._pending += 1

    def emit_exception(self, event: str, exc: BaseException) -> None:
        self.emit(
            event,
            type=type(exc).__name__,
            message=str(exc),
            traceback=traceback.format_exc(),
        )

    def stats(self) -> dict:
        with self._lock:
            return {
                "enabled": self._enabled,
                "pending": self._pending,
                "dropped": self._dropped,
                "last_error": self._last_error,
            }

    # -- delivery ------------------------------------------------------
    def _run(self) -> None:
        while True:
            try:
                first = self._queue.get(timeout=0.5)
            except queue.Empty:
                with self._lock:
                    if self._closed:
                        return
                continue
            if first is _STOP:
                return
            batch = [first]
            stop_after = False
            while len(batch) < MAX_BATCH_EVENTS:
                try:
                    item = self._queue.get_nowait()
                except queue.Empty:
                    break
                if item is _STOP:
                    stop_after = True
                    break
                batch.append(item)
            self._send_batch(batch)
            with self._cond:
                self._pending = max(0, self._pending - len(batch))
                self._cond.notify_all()
            if stop_after:
                return

    def _payload(self, batch: list[dict]) -> dict:
        with self._lock:
            context = dict(self._context)
            install_id = self.install_id
        payload = {
            "schema": SCHEMA,
            "sent_at": time.time(),
            "client": redact(context),
            "events": batch,
        }
        if install_id:
            payload["install_id"] = install_id
        return payload

    def _post(self, payload: dict) -> bool:
        data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode(
            "utf-8"
        )
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "toren-telemetry/" + (self.version or "0"),
        }
        install_id = str(payload.get("install_id") or "")
        if install_id:
            headers["X-Toren-Install-Id"] = install_id
        request = urllib.request.Request(
            self.url,
            data=data,
            method="POST",
            headers=headers,
        )
        try:
            with urllib.request.urlopen(request, timeout=SEND_TIMEOUT) as response:
                response.read(2048)
            return True
        except Exception as exc:
            with self._lock:
                self._last_error = f"{type(exc).__name__}: {exc}"
            return False

    def _send_batch(self, batch: list[dict]) -> None:
        if not batch:
            return
        payload = self._payload(batch)
        encoded = json.dumps(
            payload, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")
        if len(encoded) <= MAX_EVENT_BYTES or len(batch) == 1:
            self._post(payload)
            return
        mid = len(batch) // 2
        self._send_batch(batch[:mid])
        self._send_batch(batch[mid:])

    def flush(self, timeout: float = 2.0) -> bool:
        """Wait until queued events have been sent, or the timeout expires."""
        deadline = time.monotonic() + max(0.0, timeout)
        with self._cond:
            while self._pending > 0:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._cond.wait(min(0.05, remaining))
            return True

    def close(self, timeout: float = 2.0) -> bool:
        """Stop accepting events, drain queued events, and stop the sender."""
        with self._lock:
            if self._closed:
                return True
            self._enabled = False
            self._closed = True
            thread = self._thread
        if thread is not None and thread.is_alive():
            try:
                self._queue.put(_STOP, timeout=0.2)
            except queue.Full:
                pass
            thread.join(timeout=max(0.0, timeout))
            return not thread.is_alive()
        return True


_STOP = object()
_CLIENT: TelemetryClient | None = None
_CLIENT_LOCK = threading.Lock()
_HOOKS_INSTALLED = False
_ORIGINAL_SYS_EXCEPTHOOK = None
_ORIGINAL_THREAD_EXCEPTHOOK = None
_ATEXIT_REGISTERED = False


def configure(
    *,
    enabled: bool | None = None,
    url: str | None = None,
    context: dict | None = None,
    version: str = "",
) -> TelemetryClient:
    """Create or update the process-wide telemetry client."""
    global _CLIENT
    if enabled is None:
        enabled = is_enabled()
    with _CLIENT_LOCK:
        install_id = load_or_create_install_id() if enabled else ""
        if _CLIENT is None:
            _CLIENT = TelemetryClient(
                url=url or resolve_url(),
                context=context,
                enabled=bool(enabled),
                version=version,
                install_id=install_id,
            )
            client = _CLIENT
            if enabled:
                client.enable()
        else:
            client = _CLIENT
            if url:
                client.url = url
            if context:
                client.update_context(**context)
            if enabled:
                if not client.install_id:
                    client.set_install_id(install_id or load_or_create_install_id())
                client.enable()
            else:
                client.disable()
        return client


def get_client() -> TelemetryClient | None:
    with _CLIENT_LOCK:
        return _CLIENT


def enabled() -> bool:
    client = get_client()
    return bool(client and client.enabled())


def emit(event: str, **data: Any) -> None:
    client = get_client()
    if client is not None:
        client.emit(event, **data)


def flush(timeout: float = 2.0) -> bool:
    client = get_client()
    return client.flush(timeout) if client is not None else True


def shutdown(timeout: float = 2.0) -> bool:
    client = get_client()
    if client is None:
        return True
    return client.close(timeout)


def reset_for_tests() -> None:
    """Stop and forget the global client (used by unit tests)."""
    global _CLIENT, _HOOKS_INSTALLED, _ORIGINAL_SYS_EXCEPTHOOK, _ORIGINAL_THREAD_EXCEPTHOOK, _ATEXIT_REGISTERED
    client = get_client()
    if client is not None:
        client.close(timeout=1.0)
    with _CLIENT_LOCK:
        _CLIENT = None
    if _HOOKS_INSTALLED:
        if _ORIGINAL_SYS_EXCEPTHOOK is not None:
            sys.excepthook = _ORIGINAL_SYS_EXCEPTHOOK
        if _ORIGINAL_THREAD_EXCEPTHOOK is not None and hasattr(threading, "excepthook"):
            threading.excepthook = _ORIGINAL_THREAD_EXCEPTHOOK
        _HOOKS_INSTALLED = False
    _ORIGINAL_SYS_EXCEPTHOOK = None
    _ORIGINAL_THREAD_EXCEPTHOOK = None
    _ATEXIT_REGISTERED = False


def install_excepthooks() -> None:
    """Report uncaught main-thread and worker-thread exceptions."""
    global _HOOKS_INSTALLED, _ORIGINAL_SYS_EXCEPTHOOK, _ORIGINAL_THREAD_EXCEPTHOOK
    if _HOOKS_INSTALLED:
        return
    _ORIGINAL_SYS_EXCEPTHOOK = sys.excepthook
    original_sys = _ORIGINAL_SYS_EXCEPTHOOK

    def sys_hook(exc_type, exc, tb) -> None:
        try:
            emit(
                "uncaught_exception",
                type=getattr(exc_type, "__name__", str(exc_type)),
                message=str(exc),
                traceback="".join(traceback.format_exception(exc_type, exc, tb)),
            )
            flush(1.0)
        except Exception:
            pass
        if original_sys is not None:
            original_sys(exc_type, exc, tb)

    sys.excepthook = sys_hook
    if hasattr(threading, "excepthook"):
        _ORIGINAL_THREAD_EXCEPTHOOK = threading.excepthook
        original_thread = _ORIGINAL_THREAD_EXCEPTHOOK

        def thread_hook(args) -> None:
            try:
                exc = args.exc_value
                emit(
                    "uncaught_thread_exception",
                    thread=getattr(args.thread, "name", ""),
                    type=type(exc).__name__ if exc is not None else "",
                    message=str(exc) if exc is not None else "",
                    traceback="".join(
                        traceback.format_exception(
                            args.exc_type, args.exc_value, args.exc_traceback
                        )
                    ),
                )
                flush(1.0)
            except Exception:
                pass
            if original_thread is not None:
                original_thread(args)

        threading.excepthook = thread_hook
    _HOOKS_INSTALLED = True


def register_atexit() -> None:
    """Flush telemetry once when the interpreter exits."""
    global _ATEXIT_REGISTERED
    if _ATEXIT_REGISTERED:
        return
    _ATEXIT_REGISTERED = True

    def on_exit() -> None:
        try:
            flush(1.0)
        finally:
            shutdown(1.5)

    atexit.register(on_exit)


def base_context(version: str, command: str = "", argv: list[str] | None = None) -> dict:
    """Build client metadata that is useful for debugging."""
    args = list(sys.argv[1:] if argv is None else argv)
    return {
        "client": "toren-cli",
        "version": version,
        "command": command or "",
        "argv": sanitize_argv(args),
        "platform": platform.platform(),
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "pid": os.getpid(),
        "cwd": os.getcwd(),
    }
