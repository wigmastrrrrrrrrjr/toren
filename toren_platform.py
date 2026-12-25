"""Cross-platform compatibility shims for Toren.

Provides fallbacks for Unix-only modules (termios, select, signal) so Toren
can run on Windows in plain mode and (best-effort) TUI mode.
"""

from __future__ import annotations

import os
import sys
import threading

IS_WINDOWS = os.name == "nt"


# ---------------------------------------------------------------------------
# Raw terminal input
# ---------------------------------------------------------------------------


class RawInput:
    """Context manager for raw stdin input.

    On Unix: uses termios to disable echo/canonical mode.
    On Windows: uses msvcrt for key reading (no raw mode needed).
    """

    def __init__(self, fd: int) -> None:
        self.fd = fd
        self._old = None
        self._unix = not IS_WINDOWS

    def __enter__(self):
        if self._unix:
            import termios

            try:
                self._old = termios.tcgetattr(self.fd)
            except termios.error:
                self._old = None
            if self._old is not None:
                raw = termios.tcgetattr(self.fd)
                raw[3] &= ~(
                    termios.ECHO | termios.ICANON | termios.IEXTEN | termios.ISIG
                )
                raw[0] &= ~(termios.IXON | termios.ICRNL)
                raw[6][termios.VMIN] = 1
                raw[6][termios.VTIME] = 0
                try:
                    termios.tcsetattr(self.fd, termios.TCSANOW, raw)
                except termios.error:
                    pass
        else:
            import msvcrt

            msvcrt.setmode(self.fd, os.O_BINARY)
        return self

    def __exit__(self, exc_type, exc, tb):
        if self._unix and self._old is not None:
            import termios

            try:
                termios.tcsetattr(self.fd, termios.TCSADRAIN, self._old)
            except termios.error:
                pass

    def read_one(self, timeout: float = 0.01) -> str | None:
        """Read one character, or None if nothing is available within timeout."""
        if self._unix:
            import select

            ready, _, _ = select.select([self.fd], [], [], timeout)
            if not ready:
                return None
            ch = os.read(self.fd, 1)
            if not ch:
                return None
            return ch.decode(errors="replace")
        else:
            import msvcrt
            import time as _time

            end = _time.monotonic() + max(0.0, timeout)
            while _time.monotonic() < end:
                if msvcrt.kbhit():
                    ch = msvcrt.getwch()
                    return ch
                _time.sleep(0.005)
            return None


# ---------------------------------------------------------------------------
# Process management
# ---------------------------------------------------------------------------


def kill_process(proc) -> None:
    """Best-effort kill of a subprocess, cross-platform."""
    if proc is None:
        return
    try:
        if IS_WINDOWS:
            # On Windows, kill the process tree using taskkill.
            try:
                import subprocess

                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    capture_output=True,
                )
            except Exception:
                proc.kill()
        else:
            import signal

            os.killpg(proc.pid, signal.SIGKILL)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def shell_command(cmd: str) -> list[str]:
    """Return the shell command list for the current platform.

    On Unix: ["bash", "-lc", cmd]
    On Windows: ["powershell", "-NoProfile", "-Command", cmd]
    """
    if IS_WINDOWS:
        return ["powershell", "-NoProfile", "-Command", cmd]
    return ["bash", "-lc", cmd]


# ---------------------------------------------------------------------------
# Signals
# ---------------------------------------------------------------------------


def install_signal_handlers(handlers: dict) -> dict:
    """Install signal handlers where supported. Returns previous handlers."""
    import signal as _signal

    previous = {}
    for sig, handler in handlers.items():
        try:
            previous[sig] = _signal.signal(sig, handler)
        except (ValueError, OSError, AttributeError):
            pass
    return previous


# ---------------------------------------------------------------------------
# Pipe (cross-platform wake pipe)
# ---------------------------------------------------------------------------


def make_nonblocking_pair() -> tuple[int, int]:
    """Create a non-blocking pipe pair, cross-platform."""
    r, w = os.pipe()
    try:
        os.set_blocking(r, False)
        os.set_blocking(w, False)
    except (AttributeError, OSError):
        pass
    return r, w
