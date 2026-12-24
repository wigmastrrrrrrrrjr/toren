"""Immutable SGR styles for the Tessera TUI engine."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True, slots=True)
class Style:
    fg: int | None = None          # 256-colour index, or (r, g, b)
    bg: int | None = None
    bold: bool = False
    dim: bool = False
    italic: bool = False
    underline: bool = False
    reverse: bool = False

    def fg_only(self, color: int | None) -> "Style":
        return Style(color, self.bg, self.bold, self.dim, self.italic, self.underline, self.reverse)

    def dimmed(self) -> "Style":
        return Style(self.fg, self.bg, self.bold, True, self.italic, self.underline, self.reverse)

    def bolded(self) -> "Style":
        return Style(self.fg, self.bg, True, self.dim, self.italic, self.underline, self.reverse)


DEFAULT_STYLE = Style()


def _color_codes(prefix: int, value) -> list[str]:
    if isinstance(value, tuple):
        r, g, b = value
        return [f"{prefix};2;{r};{g};{b}"]
    return [f"{prefix};5;{value}"]


@lru_cache(maxsize=2048)
def sgr(style: Style) -> str:
    """Compile a Style into a reset-prefixed SGR sequence."""
    parts: list[str] = []
    if style.bold:
        parts.append("1")
    if style.dim:
        parts.append("2")
    if style.italic:
        parts.append("3")
    if style.underline:
        parts.append("4")
    if style.reverse:
        parts.append("7")
    if style.fg is not None:
        parts.extend(_color_codes(38, style.fg))
    if style.bg is not None:
        parts.extend(_color_codes(48, style.bg))
    if not parts:
        return "\x1b[0m"
    return "\x1b[0;" + ";".join(parts) + "m"
