"""Tessera terminal lifecycle and the application render/event loop.

Cross-platform: works on Unix (raw mode via termios, select) and Windows
(msvcrt-based input via a reader thread).
"""

from __future__ import annotations

import os
import shutil
import signal
import sys
import threading
import time

from .input import ESCAPE_TIMEOUT, InputParser
from .screen import Screen, TesseraRenderer

IS_WINDOWS = os.name == "nt"

if not IS_WINDOWS:
    import select
    import termios


class Terminal:
    """Owns raw mode, the alternate screen, and output writes."""

    def __init__(self) -> None:
        self.fd_in = sys.stdin.fileno()
        self.fd_out = sys.stdout.fileno()
        self._old_termios = None
        self._active = False
        self._unix = not IS_WINDOWS

    def size(self) -> tuple[int, int]:
        try:
            size = os.get_terminal_size(self.fd_out)
            return max(20, size.columns), max(8, size.lines)
        except OSError:
            size = shutil.get_terminal_size((80, 24))
            return max(20, size.columns), max(8, size.lines)

    def write(self, text: str) -> None:
        if not text:
            return
        data = text.encode("utf-8", errors="replace")
        while data:
            try:
                written = os.write(self.fd_out, data)
            except OSError:
                return
            data = data[written:]

    def __enter__(self) -> "Terminal":
        if self._active:
            return self
        if self._unix:
            try:
                self._old_termios = termios.tcgetattr(self.fd_in)
            except termios.error:
                self._old_termios = None
            if self._old_termios is not None:
                raw = termios.tcgetattr(self.fd_in)
                raw[0] &= ~(
                    termios.IXON
                    | termios.ICRNL
                    | termios.BRKINT
                    | termios.INPCK
                    | termios.ISTRIP
                )
                raw[3] &= ~(
                    termios.ECHO
                    | termios.ICANON
                    | termios.IEXTEN
                    | termios.ISIG
                )
                raw[6][termios.VMIN] = 1
                raw[6][termios.VTIME] = 0
                try:
                    termios.tcsetattr(self.fd_in, termios.TCSANOW, raw)
                except termios.error:
                    pass
        # Alternate screen, bracketed paste, SGR mouse wheel, hidden cursor.
        self.write(
            "\x1b[?1049h"
            "\x1b[?2004h"
            "\x1b[?1000h\x1b[?1006h"
            "\x1b[?25l"
            "\x1b[0m\x1b[2J\x1b[H"
        )
        self._active = True
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if not self._active:
            return
        self.write(
            "\x1b[0m"
            "\x1b[?1006l\x1b[?1000l"
            "\x1b[?2004l"
            "\x1b[?25h"
            "\x1b[?1049l"
        )
        if self._unix and self._old_termios is not None:
            try:
                termios.tcsetattr(self.fd_in, termios.TCSADRAIN, self._old_termios)
            except termios.error:
                pass
        self._active = False


class Application:
    """Base class for full-screen apps driven by the TUI engine.

    Subclasses implement draw(), on_event(), on_idle(), and animated().
    Worker threads may post work by calling wake() after mutating state.
    """

    def __init__(self) -> None:
        self.terminal = Terminal()
        self.parser = InputParser()
        self.renderer = TesseraRenderer()
        self._wake_r: int | None = None
        self._wake_w: int | None = None
        self._wake_event: threading.Event | None = None
        if self.terminal._unix:
            self._wake_r, self._wake_w = os.pipe()
            try:
                os.set_blocking(self._wake_r, False)
                os.set_blocking(self._wake_w, False)
            except (AttributeError, OSError):
                pass
        else:
            self._wake_event = threading.Event()
        self._running = False
        self._dirty = True
        self._resized = False
        self._frame = 0
        self._cursor_visible = False
        # Windows stdin reader thread (select doesn't work with pipes on Windows).
        self._stdin_thread: threading.Thread | None = None
        self._stdin_queue: list[bytes] = []
        self._stdin_lock = threading.Lock()
        self._stdin_stop = threading.Event()

    # -- control ---------------------------------------------------------
    def wake(self) -> None:
        if self._wake_event is not None:
            self._wake_event.set()
            return
        try:
            os.write(self._wake_w, b"\x00")
        except OSError:
            pass

    def invalidate(self) -> None:
        self._dirty = True

    def quit(self) -> None:
        self._running = False
        self.wake()

    @property
    def frame(self) -> int:
        return self._frame

    # -- hooks -----------------------------------------------------------
    def draw(self, screen: Screen) -> tuple[int, int] | None:
        """Paint the frame and return the cursor cell (x, y), or None."""
        raise NotImplementedError

    def on_event(self, event) -> None:
        raise NotImplementedError

    def on_idle(self) -> None:
        pass

    def on_resize(self) -> None:
        pass

    def on_exit(self) -> None:
        pass

    def animated(self) -> bool:
        return False

    # -- internals -------------------------------------------------------
    def _drain_wake(self) -> None:
        if self._wake_event is not None:
            self._wake_event.clear()
            return
        try:
            while os.read(self._wake_r, 1024):
                pass
        except OSError:
            pass

    def _render_frame(self) -> None:
        cols, rows = self.terminal.size()
        screen = Screen(cols, rows)
        cursor = self.draw(screen)
        out = self.renderer.draw(screen)
        extra = ""
        if cursor is None:
            if self._cursor_visible:
                extra = "\x1b[?25l"
                self._cursor_visible = False
        else:
            x = max(0, min(cols - 1, cursor[0]))
            y = max(0, min(rows - 1, cursor[1]))
            if not self._cursor_visible:
                extra += "\x1b[?25h"
                self._cursor_visible = True
            extra += f"\x1b[{y + 1};{x + 1}H"
        self.terminal.write(out + extra)
        self._frame += 1

    def _stdin_reader(self) -> None:
        """Background thread: read stdin and queue raw bytes (Windows only)."""
        import msvcrt

        fd = self.terminal.fd_in
        try:
            msvcrt.setmode(fd, os.O_BINARY)
        except Exception:
            pass
        extended = {
            "H": "\x1b[A",
            "P": "\x1b[B",
            "M": "\x1b[C",
            "K": "\x1b[D",
            "G": "\x1b[H",
            "O": "\x1b[F",
            "R": "\x1b[2~",
            "S": "\x1b[3~",
        }
        while not self._stdin_stop.is_set():
            if msvcrt.kbhit():
                try:
                    ch = msvcrt.getwch()
                    if ch in ("\x00", "\xe0"):
                        ch = extended.get(msvcrt.getwch(), "")
                except Exception:
                    break
                if ch:
                    data = ch.encode("utf-8", errors="replace")
                    with self._stdin_lock:
                        self._stdin_queue.append(data)
                    self.wake()
            else:
                time.sleep(0.005)
        # Signal EOF
        with self._stdin_lock:
            self._stdin_queue.append(b"")
        self.wake()

    def _drain_stdin(self) -> list[bytes]:
        with self._stdin_lock:
            items = list(self._stdin_queue)
            self._stdin_queue.clear()
        return items

    def _install_signals(self):
        previous = {}

        def on_winch(signum, frame):
            self._resized = True
            self.wake()

        def on_term(signum, frame):
            self._running = False
            self.wake()

        for name, handler in (
            ("SIGTERM", on_term),
            ("SIGHUP", on_term),
        ):
            sig = getattr(signal, name, None)
            if sig is None:
                continue
            try:
                previous[sig] = signal.signal(sig, handler)
            except (ValueError, OSError, AttributeError):
                pass
        if not IS_WINDOWS:
            winch = getattr(signal, "SIGWINCH", None)
            if winch is not None:
                try:
                    previous[winch] = signal.signal(winch, on_winch)
                except (ValueError, OSError, AttributeError):
                    pass
        return previous

    def run(self) -> None:
        if not self.terminal._unix:
            self._stdin_stop.clear()
            self._stdin_thread = threading.Thread(
                target=self._stdin_reader, daemon=True
            )
            self._stdin_thread.start()
        try:
            with self.terminal:
                old_signals = self._install_signals()
                self._running = True
                try:
                    while self._running:
                        if self._dirty or self.animated():
                            self._render_frame()
                            self._dirty = False
                        timeout = None
                        if self.parser.pending_escape:
                            timeout = ESCAPE_TIMEOUT
                        elif self.animated():
                            timeout = 0.05
                        if self.terminal._unix:
                            try:
                                ready, _, _ = select.select(
                                    [self.terminal.fd_in, self._wake_r],
                                    [],
                                    [],
                                    timeout,
                                )
                            except InterruptedError:
                                ready = []
                            events = []
                            if self.terminal.fd_in in ready:
                                try:
                                    data = os.read(self.terminal.fd_in, 4096)
                                except OSError:
                                    data = b""
                                if not data:
                                    self._running = False
                                    break
                                events.extend(self.parser.feed(data))
                            if self._wake_r in ready:
                                self._drain_wake()
                        else:
                            # Windows: poll stdin queue and wait on the wake event.
                            stdin_data = self._drain_stdin()
                            events = []
                            for data in stdin_data:
                                if not data:
                                    self._running = False
                                    break
                                events.extend(self.parser.feed(data))
                            if not events and self._running:
                                wait_timeout = 0.05 if timeout is None else timeout
                                if self._wake_event is not None:
                                    self._wake_event.wait(wait_timeout)
                            self._drain_wake()
                        events.extend(self.parser.flush_if_idle())
                        for event in events:
                            self.on_event(event)
                            if not self._running:
                                break
                        if not self._running:
                            break
                        if self._resized:
                            self._resized = False
                            self.renderer.invalidate()
                            self.invalidate()
                            self.on_resize()
                        self.on_idle()
                except KeyboardInterrupt:
                    pass
                finally:
                    for sig, handler in old_signals.items():
                        try:
                            signal.signal(sig, handler)
                        except Exception:
                            pass
                    try:
                        self.on_exit()
                    except Exception:
                        pass
                    for fd in (self._wake_r, self._wake_w):
                        if fd is None:
                            continue
                        try:
                            os.close(fd)
                        except OSError:
                            pass
        finally:
            if not self.terminal._unix:
                self._stdin_stop.set()
                if self._stdin_thread is not None:
                    self._stdin_thread.join(timeout=1.0)
