#!/usr/bin/env python3
"""Toren startup loading screen.

When the ``toren`` command starts a normal run, it imports this module and
runs :func:`run_startup`. The loading screen is the only UI shown until Toren
is ready, and it performs these steps in order:

1. Checking for updates
2. Launching UI engine
3. Starting main engine
4. Starting interface
5. Done loading

Update checks are cached and never install anything automatically. Standard
library only.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, TextIO

DEFAULT_UPDATE_API = (
    "https://api.github.com/repos/wigmastrrrrrrrrjr/toren/releases/latest"
)
UPDATE_CACHE_TTL = 6 * 60 * 60
UPDATE_ERROR_TTL = 5 * 60
DEFAULT_CHECK_TIMEOUT = 2.5
DEFAULT_STEP_DELAY = 0.08

STEP_LABELS = (
    "Checking for updates",
    "Launching UI engine",
    "Starting main engine",
    "Starting interface",
    "Done loading",
)

LOGO_BITS = (
    "111111111111111",
    "111111111111111",
    "......111......",
    "......111......",
    "......111......",
    "......111......",
    "......111......",
)
SPINNER = "\u280b\u2819\u2839\u2838\u283c\u2834\u2826\u2827\u2807\u280f"

RESET = "\x1b[0m"
BOLD = "\x1b[1m"
DIM = "\x1b[2m"
GRAY = "\x1b[90m"
GREEN = "\x1b[32m"
RED = "\x1b[31m"
ACCENT = "\x1b[38;5;220m"
ACCENT_DIM = "\x1b[38;5;178m"

_ENTER_ALT = "\x1b[?1049h\x1b[?25l\x1b[0m\x1b[2J\x1b[H"
_LEAVE_ALT = "\x1b[0m\x1b[?25h\x1b[?1049l"
_TRUTHY = ("1", "true", "yes", "on")


def normalize_version(value: object) -> str:
    text = str(value or "").strip()
    if text[:1] in ("v", "V"):
        return text[1:]
    return text


def version_key(value: object) -> tuple[int, ...]:
    parts: list[int] = []
    for chunk in normalize_version(value).split("."):
        digits = ""
        for ch in chunk:
            if ch.isdigit():
                digits += ch
            else:
                break
        if not digits:
            break
        parts.append(int(digits))
    return tuple(parts)


def is_newer_version(candidate: object, current: object) -> bool:
    left = list(version_key(candidate))
    right = list(version_key(current))
    width = max(len(left), len(right))
    left.extend([0] * (width - len(left)))
    right.extend([0] * (width - len(right)))
    return tuple(left) > tuple(right)


def resolve_cache_path(path: str | os.PathLike[str] | None = None) -> str:
    if path is not None:
        return os.path.abspath(os.path.expanduser(os.fspath(path)))
    env_path = os.environ.get("TOREN_UPDATE_CACHE")
    if env_path:
        return os.path.abspath(os.path.expanduser(env_path))
    config = os.environ.get("TOREN_CONFIG") or "~/.config/toren/config.json"
    directory = os.path.dirname(os.path.abspath(os.path.expanduser(config))) or "."
    return os.path.join(directory, "update-check.json")


def _read_cache(path: str) -> dict | None:
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _write_cache(path: str, data: dict) -> None:
    tmp = ""
    try:
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, mode=0o700, exist_ok=True)
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)
    except OSError:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def _default_fetcher(api_url: str, timeout: float) -> tuple[str, str]:
    from toren_update import fetch_release

    tag, asset_url = fetch_release(api_url, timeout=timeout)
    return tag, asset_url


def update_result(
    current_version: str, latest: str, *, cached: bool = False
) -> dict:
    current = normalize_version(current_version)
    latest = normalize_version(latest)
    if is_newer_version(latest, current):
        return {
            "status": "available",
            "current": current,
            "latest": latest,
            "detail": f"Update {latest} available (run: toren update)",
            "cached": cached,
        }
    return {
        "status": "current",
        "current": current,
        "latest": latest or current,
        "detail": f"Toren {current} is up to date",
        "cached": cached,
    }


def check_for_updates(
    current_version: str,
    *,
    api_url: str | None = None,
    timeout: float = DEFAULT_CHECK_TIMEOUT,
    cache_path: str | os.PathLike[str] | None = None,
    force: bool = False,
    fetcher: Callable[[str, float], tuple[str, str]] | None = None,
    now: float | None = None,
) -> dict:
    """Check GitHub for the latest release, using a short-lived cache.

    Never raises for network errors and never installs anything. The returned
    dictionary always has a ``status`` (current, available, error, skipped)
    and a short ``detail`` string for the loading screen.
    """
    current = normalize_version(current_version)
    if not force and os.environ.get("TOREN_NO_UPDATE_CHECK", "").strip().lower() in _TRUTHY:
        return {
            "status": "skipped",
            "current": current,
            "latest": "",
            "detail": "Update check skipped",
            "cached": False,
        }

    path = resolve_cache_path(cache_path)
    current_time = time.time() if now is None else float(now)
    cache = _read_cache(path)
    if cache is not None and not force:
        try:
            checked_at = float(cache.get("checked_at") or 0)
        except (TypeError, ValueError):
            checked_at = 0.0
        age = current_time - checked_at
        cached_status = str(cache.get("status") or "")
        if checked_at > 0 and age >= 0:
            if cached_status == "error" and age < UPDATE_ERROR_TTL:
                return {
                    "status": "error",
                    "current": current,
                    "latest": "",
                    "detail": "Update check skipped",
                    "error": str(cache.get("error") or ""),
                    "cached": True,
                }
            if cached_status in ("current", "available") and age < UPDATE_CACHE_TTL:
                latest = normalize_version(cache.get("latest"))
                if latest:
                    return update_result(current, latest, cached=True)

    target = api_url or DEFAULT_UPDATE_API
    fetch = fetcher or _default_fetcher
    try:
        tag, _asset_url = fetch(target, timeout)
        latest = normalize_version(tag)
        if not latest:
            raise ValueError("latest release has no version")
        result = update_result(current, latest)
        _write_cache(
            path,
            {
                "checked_at": current_time,
                "tag": str(tag),
                "latest": latest,
                "status": result["status"],
            },
        )
        return result
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        _write_cache(
            path,
            {
                "checked_at": current_time,
                "status": "error",
                "error": error,
            },
        )
        return {
            "status": "error",
            "current": current,
            "latest": "",
            "detail": "Update check skipped",
            "error": error,
            "cached": False,
        }


class StartupAbort(Exception):
    """Stop startup and optionally show captured output."""

    def __init__(self, message: str = "", *, output: str = "") -> None:
        super().__init__(message)
        self.output = output


@dataclass
class StartupResult:
    screen: "LoadingScreen"
    update: dict = field(default_factory=dict)
    ui: Any = None
    engine: Any = None
    interface: Any = None
    output: str = ""
    error: str = ""
    failed_step: int = -1

    @property
    def ok(self) -> bool:
        return self.failed_step < 0


def _unpack_stage(value: Any, default_detail: str) -> tuple[Any, str]:
    if (
        isinstance(value, tuple)
        and len(value) == 2
        and isinstance(value[1], str)
    ):
        return value[0], value[1]
    return value, default_detail


class LoadingScreen:
    """Small ANSI loading screen for the startup pipeline."""

    def __init__(
        self,
        version: str = "",
        *,
        stream: TextIO | None = None,
        interactive: bool | None = None,
        steps: tuple[str, ...] = STEP_LABELS,
        delay: float = DEFAULT_STEP_DELAY,
    ) -> None:
        self.version = str(version or "")
        self.stream: TextIO = stream if stream is not None else sys.stdout
        if interactive is None:
            interactive = (
                bool(getattr(self.stream, "isatty", lambda: False)())
                and os.environ.get("TERM") != "dumb"
                and os.environ.get("TOREN_PLAIN") != "1"
            )
        self.interactive = bool(interactive)
        self.steps = tuple(steps)
        self.delay = max(0.0, float(delay)) if self.interactive else 0.0
        self.states = ["pending"] * len(self.steps)
        self.details = [""] * len(self.steps)
        self.active_index = -1
        self.spinner_index = 0
        self.entered = False
        self.closed = False
        self._lock = threading.Lock()

    # -- terminal output ------------------------------------------------
    def _write(self, text: str) -> None:
        if not text:
            return
        try:
            self.stream.write(text)
            self.stream.flush()
        except Exception:
            pass

    def _sleep(self, seconds: float | None = None) -> None:
        if not self.interactive:
            return
        pause = self.delay if seconds is None else max(0.0, float(seconds))
        if pause > 0:
            time.sleep(pause)

    def _logo_rows(self) -> list[str]:
        rows = [
            "".join("\u2588" if bit == "1" else " " for bit in bits)
            for bits in LOGO_BITS
        ]
        term_width = shutil.get_terminal_size((80, 24)).columns
        if term_width < max(len(row) for row in rows) + 6:
            return ["\u2588 T \u2588"]
        return rows

    def _symbol(self, index: int) -> str:
        state = self.states[index]
        if state == "done":
            return f"{GREEN}\u2713{RESET}"
        if state == "failed":
            return f"{RED}\u2717{RESET}"
        if state == "running":
            if self.interactive:
                char = SPINNER[self.spinner_index % len(SPINNER)]
            else:
                char = "\u2026"
            return f"{ACCENT}{char}{RESET}"
        return f"{GRAY}\u25cb{RESET}"

    def render_lines(self) -> list[str]:
        logo = self._logo_rows()
        lines: list[str] = []
        for row in logo:
            lines.append(f"  {GRAY}{row}{RESET}")
        title = f"Toren {self.version}".strip()
        lines.append("")
        lines.append(f"  {ACCENT}{BOLD}{title}{RESET}")
        lines.append("")
        width = max((len(label) for label in self.steps), default=0)
        for index, label in enumerate(self.steps):
            state = self.states[index]
            symbol = self._symbol(index)
            detail = self.details[index]
            if state == "running":
                label_text = f"{ACCENT}{label.ljust(width)}{RESET}"
            elif state == "done":
                label_text = f"{label.ljust(width)}"
            elif state == "failed":
                label_text = f"{RED}{label.ljust(width)}{RESET}"
            else:
                label_text = f"{GRAY}{label.ljust(width)}{RESET}"
            line = f"  {symbol}  {label_text}"
            if detail:
                detail_color = GRAY if state == "done" else ACCENT_DIM
                line += f"  {detail_color}{detail}{RESET}"
            lines.append(line)
        return lines

    def _frame(self) -> str:
        lines = self.render_lines()
        try:
            rows = shutil.get_terminal_size((80, 24)).lines
        except OSError:
            rows = 24
        content_rows = len(lines)
        top = max(0, min(6, (rows - content_rows - 1) // 2))
        return "\x1b[H\x1b[2J" + "\n" * max(1, top) + "\n".join(lines) + "\n"

    def render(self) -> None:
        if not self.interactive or self.closed:
            return
        with self._lock:
            self._write(self._frame())

    # -- lifecycle ------------------------------------------------------
    def enter(self) -> None:
        if self.entered or self.closed:
            return
        self.entered = True
        if self.interactive:
            with self._lock:
                self._write(_ENTER_ALT)
            self.render()

    def _set_state(
        self, index: int, state: str, detail: str | None = None
    ) -> None:
        if index < 0 or index >= len(self.states):
            return
        self.states[index] = state
        if detail is not None:
            self.details[index] = str(detail)

    def step_start(self, index: int, detail: str = "") -> None:
        self.active_index = index
        self._set_state(index, "running", detail)
        self.render()

    def step_wait(
        self, index: int, fn: Callable[[], Any], detail: str = ""
    ) -> Any:
        """Run *fn* while the spinner is active for step *index*."""
        self.step_start(index, detail)
        if not self.interactive:
            return fn()
        stop = threading.Event()

        def spin() -> None:
            while not stop.wait(0.08):
                self.spinner_index += 1
                self.render()

        thread = threading.Thread(
            target=spin, name="toren-loading-spinner", daemon=True
        )
        thread.start()
        try:
            return fn()
        finally:
            stop.set()
            thread.join(timeout=0.5)

    def step_complete(self, index: int, detail: str | None = None) -> None:
        self._set_state(index, "done", detail)
        if self.active_index == index:
            self.active_index = -1
        self.render()
        self._sleep()

    def step_fail(self, index: int, detail: str | None = None) -> None:
        self._set_state(index, "failed", detail)
        if self.active_index == index:
            self.active_index = -1
        self.render()

    def finish(self) -> None:
        if self.closed:
            return
        if self.interactive:
            self.render()
            self._sleep(max(self.delay, 0.12))
            with self._lock:
                self._write(_LEAVE_ALT)
        self.closed = True
        self.entered = False

    def abort(self) -> None:
        if self.closed:
            return
        if self.interactive and self.entered:
            with self._lock:
                self._write(_LEAVE_ALT)
        self.closed = True
        self.entered = False

    def __enter__(self) -> "LoadingScreen":
        self.enter()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if not self.closed:
            self.abort()


def run_startup(
    version: str,
    *,
    interactive: bool = True,
    check_updates: Callable[[str], dict] | None = None,
    load_ui: Callable[[], Any] | None = None,
    start_engine: Callable[[], Any] | None = None,
    start_interface: Callable[[Any], Any] | None = None,
    stream: TextIO | None = None,
    delay: float = DEFAULT_STEP_DELAY,
) -> StartupResult:
    """Run the five startup stages in order with the loading screen."""
    screen = LoadingScreen(
        version, stream=stream, interactive=interactive, delay=delay
    )
    result = StartupResult(screen=screen)
    screen.enter()
    try:
        # 1. Check for updates. Failures never block startup.
        screen.step_start(0)
        try:
            if check_updates is None:
                info = check_for_updates(version)
            else:
                info = check_updates(version)
            if not isinstance(info, dict):
                info = {"status": "current", "detail": str(info or "")}
        except Exception as exc:
            info = {
                "status": "error",
                "detail": "Update check skipped",
                "error": f"{type(exc).__name__}: {exc}",
            }
        result.update = info
        detail = str(
            info.get("detail")
            or ("Update check skipped" if info.get("status") == "error" else "")
        )
        screen.step_complete(0, detail)

        # 2. Launch the UI engine.
        try:
            screen.step_start(1)
            if load_ui is None:
                ui, detail = None, "UI engine ready"
            else:
                ui, detail = _unpack_stage(load_ui(), "UI engine ready")
        except Exception as exc:
            screen.step_fail(1, "failed")
            screen.abort()
            result.failed_step = 1
            result.error = f"could not launch UI engine: {exc}"
            return result
        result.ui = ui
        screen.step_complete(1, detail)

        # 3. Start the main engine.
        try:
            screen.step_start(2)
            if start_engine is None:
                engine, detail = None, "Main engine ready"
            else:
                engine, detail = _unpack_stage(
                    start_engine(), "Main engine ready"
                )
        except StartupAbort as exc:
            screen.step_fail(2, "startup aborted")
            screen.abort()
            result.failed_step = 2
            result.error = str(exc) or "main engine failed"
            result.output = exc.output
            return result
        except Exception as exc:
            screen.step_fail(2, "failed")
            screen.abort()
            result.failed_step = 2
            result.error = f"main engine failed: {exc}"
            return result
        result.engine = engine
        screen.step_complete(2, detail)

        # 4. Start the interface.
        try:
            screen.step_start(3)
            if start_interface is None:
                interface, detail = None, "Interface ready"
            else:
                interface, detail = _unpack_stage(
                    start_interface(result.engine), "Interface ready"
                )
        except Exception as exc:
            screen.step_fail(3, "failed")
            screen.abort()
            result.failed_step = 3
            result.error = f"could not start interface: {exc}"
            return result
        result.interface = interface
        screen.step_complete(3, detail)

        # 5. Done loading.
        screen.step_start(4)
        screen.step_complete(4, "")
        screen.finish()
        return result
    finally:
        if not screen.closed:
            screen.abort()
