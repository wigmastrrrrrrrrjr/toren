"""Raw terminal input decoding: keys, escape sequences, mouse, bracketed paste."""

from __future__ import annotations

import codecs
import time
from dataclasses import dataclass

ESCAPE_TIMEOUT = 0.045
PASTE_END = "\x1b[201~"


@dataclass(frozen=True, slots=True)
class KeyEvent:
    name: str
    text: str = ""
    ctrl: bool = False
    alt: bool = False
    shift: bool = False


@dataclass(frozen=True, slots=True)
class PasteEvent:
    text: str


@dataclass(frozen=True, slots=True)
class MouseEvent:
    kind: str          # wheel_up, wheel_down, click, release
    x: int = 0
    y: int = 0
    button: int = 0


_CSI_KEYS = {
    "A": "up",
    "B": "down",
    "C": "right",
    "D": "left",
    "H": "home",
    "F": "end",
    "Z": "shift_tab",
}
_TILDE_KEYS = {
    "1": "home",
    "2": "insert",
    "3": "delete",
    "4": "end",
    "5": "pageup",
    "6": "pagedown",
    "7": "home",
    "8": "end",
}
_SS3_KEYS = {
    "A": "up",
    "B": "down",
    "C": "right",
    "D": "left",
    "H": "home",
    "F": "end",
    "P": "f1",
    "Q": "f2",
    "R": "f3",
    "S": "f4",
}


def _mods(params: list[str]) -> tuple[bool, bool, bool]:
    """Return (shift, alt, ctrl) from an xterm modifier parameter."""
    shift = alt = ctrl = False
    if len(params) >= 2:
        try:
            mask = int(params[1]) - 1
        except ValueError:
            mask = 0
        shift = bool(mask & 1)
        alt = bool(mask & 2)
        ctrl = bool(mask & 4)
    return shift, alt, ctrl


class InputParser:
    def __init__(self) -> None:
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self._buffer = ""
        self._paste = False
        self._paste_parts: list[str] = []
        self._last_feed = 0.0

    @property
    def pending_escape(self) -> bool:
        return bool(self._buffer)

    def feed(self, data: bytes):
        self._last_feed = time.monotonic()
        text = self._decoder.decode(data)
        if text:
            self._buffer += text
        return self._parse()

    def flush_if_idle(self, now: float | None = None):
        if not self._buffer or self._paste:
            return []
        now = time.monotonic() if now is None else now
        if now - self._last_feed < ESCAPE_TIMEOUT:
            return []
        if self._buffer.startswith("\x1b"):
            self._buffer = self._buffer[1:]
            events = [KeyEvent("escape")]
            events.extend(self._parse())
            return events
        return self._parse()

    # -- parsing ---------------------------------------------------------
    def _parse_paste(self, events: list) -> None:
        marker = PASTE_END
        index = self._buffer.find(marker)
        if index == -1:
            safe = len(self._buffer)
            for keep in range(min(len(marker) - 1, len(self._buffer)), 0, -1):
                if marker.startswith(self._buffer[-keep:]):
                    safe = len(self._buffer) - keep
                    break
            self._paste_parts.append(self._buffer[:safe])
            self._buffer = self._buffer[safe:]
            return
        self._paste_parts.append(self._buffer[:index])
        raw = "".join(self._paste_parts)
        raw = raw.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
        self._paste_parts = []
        self._paste = False
        self._buffer = self._buffer[index + len(marker):]
        events.append(PasteEvent(raw))

    def _parse(self) -> list:
        events: list = []
        while self._buffer:
            if self._paste:
                self._parse_paste(events)
                if self._paste:
                    break
                continue
            ch = self._buffer[0]
            if ch == "\x1b":
                consumed = self._parse_escape(events)
                if consumed == 0:
                    break
                self._buffer = self._buffer[consumed:]
                continue
            if ch == "\r":
                events.append(KeyEvent("enter"))
                self._buffer = self._buffer[1:]
                continue
            if ch == "\n":
                events.append(KeyEvent("newline"))
                self._buffer = self._buffer[1:]
                continue
            if ch == "\t":
                events.append(KeyEvent("tab"))
                self._buffer = self._buffer[1:]
                continue
            if ch in ("\x7f", "\x08"):
                events.append(KeyEvent("backspace"))
                self._buffer = self._buffer[1:]
                continue
            code = ord(ch)
            if code < 32:
                self._buffer = self._buffer[1:]
                if code == 0:
                    continue
                if 1 <= code <= 26:
                    events.append(KeyEvent(f"ctrl_{chr(96 + code)}", ctrl=True))
                continue
            # Coalesce printable text runs.
            end = 0
            while end < len(self._buffer):
                c = self._buffer[end]
                if c == "\x1b" or ord(c) < 32 or c in ("\x7f", "\x08"):
                    break
                end += 1
            run = self._buffer[:end]
            self._buffer = self._buffer[end:]
            events.append(KeyEvent("text", text=run))
        return events

    def _parse_escape(self, events: list) -> int:
        buf = self._buffer
        if len(buf) == 1:
            return 0
        second = buf[1]
        if second == "[":
            # CSI: find the final byte in the range 0x40..0x7e.
            final_index = -1
            for index in range(2, len(buf)):
                if "\x40" <= buf[index] <= "\x7e":
                    final_index = index
                    break
            if final_index == -1:
                return 0
            seq = buf[2:final_index]
            final = buf[final_index]
            consumed = final_index + 1
            if seq.startswith("<"):
                if final in ("M", "m"):
                    parts = seq[1:].split(";")
                    try:
                        button = int(parts[0])
                        mx = int(parts[1]) - 1
                        my = int(parts[2]) - 1
                    except (ValueError, IndexError):
                        return consumed
                    if final == "M":
                        if button == 64:
                            events.append(MouseEvent("wheel_up", mx, my, button))
                        elif button == 65:
                            events.append(MouseEvent("wheel_down", mx, my, button))
                        else:
                            events.append(MouseEvent("click", mx, my, button))
                    else:
                        events.append(MouseEvent("release", mx, my, button))
                return consumed
            params = seq.split(";") if seq else []
            if final == "~":
                code = params[0] if params else ""
                if code == "200":
                    self._paste = True
                    return consumed
                name = _TILDE_KEYS.get(code)
                if name:
                    shift, alt, ctrl = _mods(params)
                    events.append(KeyEvent(name, ctrl=ctrl, alt=alt, shift=shift))
                return consumed
            name = _CSI_KEYS.get(final)
            if name:
                shift, alt, ctrl = _mods(params)
                events.append(KeyEvent(name, ctrl=ctrl, alt=alt, shift=shift))
            return consumed
        if second == "O":
            if len(buf) < 3:
                return 0
            name = _SS3_KEYS.get(buf[2])
            if name:
                events.append(KeyEvent(name))
            return 3
        if second == "]":
            bell = buf.find("\x07", 2)
            st = buf.find("\x1b\\", 2)
            if bell == -1 and st == -1:
                return 0
            if bell != -1 and (st == -1 or bell < st):
                return bell + 1
            return st + 2
        if second == "\x1b":
            events.append(KeyEvent("escape"))
            return 1
        # Alt + key
        if second == "\r":
            events.append(KeyEvent("newline", alt=True))
            return 2
        if second in ("\x7f", "\x08"):
            events.append(KeyEvent("backspace", alt=True))
            return 2
        if second == "[":
            return 0
        events.append(KeyEvent("text", text=second, alt=True))
        return 2
