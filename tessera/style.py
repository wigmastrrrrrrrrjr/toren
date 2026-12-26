"""Immutable SGR styles, colour parsing and style helpers for Tessera."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from functools import lru_cache


@dataclass(frozen=True, slots=True)
class Style:
    fg: int | None = None          # 256-colour index, string, or (r, g, b) tuple
    bg: int | None = None
    bold: bool = False
    dim: bool = False
    italic: bool = False
    underline: bool = False
    reverse: bool = False
    strike: bool = False

    def fg_only(self, color: int | None) -> "Style":
        return Style(
            color,
            self.bg,
            self.bold,
            self.dim,
            self.italic,
            self.underline,
            self.reverse,
            self.strike,
        )

    def bg_only(self, color: int | None) -> "Style":
        return Style(
            self.fg,
            color,
            self.bold,
            self.dim,
            self.italic,
            self.underline,
            self.reverse,
            self.strike,
        )

    def dimmed(self) -> "Style":
        return Style(
            self.fg,
            self.bg,
            self.bold,
            True,
            self.italic,
            self.underline,
            self.reverse,
            self.strike,
        )

    def bolded(self) -> "Style":
        return Style(
            self.fg,
            self.bg,
            True,
            self.dim,
            self.italic,
            self.underline,
            self.reverse,
            self.strike,
        )

    def with_(
        self,
        *,
        fg: int | None = ...,
        bg: int | None = ...,
        bold: bool | None = None,
        dim: bool | None = None,
        italic: bool | None = None,
        underline: bool | None = None,
        reverse: bool | None = None,
        strike: bool | None = None,
    ) -> "Style":
        """Return a copy with selected fields replaced."""
        changes: dict[str, object] = {}
        if fg is not ...:
            changes["fg"] = fg
        if bg is not ...:
            changes["bg"] = bg
        if bold is not None:
            changes["bold"] = bold
        if dim is not None:
            changes["dim"] = dim
        if italic is not None:
            changes["italic"] = italic
        if underline is not None:
            changes["underline"] = underline
        if reverse is not None:
            changes["reverse"] = reverse
        if strike is not None:
            changes["strike"] = strike
        return replace(self, **changes) if changes else self


DEFAULT_STYLE = Style()

# The common CSS colour keywords plus a few terminal-friendly aliases.
NAMED_COLORS: dict[str, tuple[int, int, int]] = {
    "black": (0, 0, 0),
    "silver": (192, 192, 192),
    "gray": (128, 128, 128),
    "grey": (128, 128, 128),
    "white": (255, 255, 255),
    "maroon": (128, 0, 0),
    "red": (255, 0, 0),
    "purple": (128, 0, 128),
    "fuchsia": (255, 0, 255),
    "magenta": (255, 0, 255),
    "green": (0, 128, 0),
    "lime": (0, 255, 0),
    "olive": (128, 128, 0),
    "yellow": (255, 255, 0),
    "navy": (0, 0, 128),
    "blue": (0, 0, 255),
    "teal": (0, 128, 128),
    "aqua": (0, 255, 255),
    "cyan": (0, 255, 255),
    "orange": (255, 165, 0),
    "gold": (255, 215, 0),
    "amber": (255, 191, 0),
    "coral": (255, 127, 80),
    "salmon": (250, 128, 114),
    "tomato": (255, 99, 71),
    "crimson": (220, 20, 60),
    "pink": (255, 192, 203),
    "hotpink": (255, 105, 180),
    "deeppink": (255, 20, 147),
    "indigo": (75, 0, 130),
    "violet": (238, 130, 238),
    "plum": (221, 160, 221),
    "orchid": (218, 112, 214),
    "lavender": (230, 230, 250),
    "brown": (165, 42, 42),
    "chocolate": (210, 105, 30),
    "sienna": (160, 82, 45),
    "tan": (210, 180, 140),
    "beige": (245, 245, 220),
    "ivory": (255, 255, 240),
    "khaki": (240, 230, 140),
    "skyblue": (135, 206, 235),
    "deepskyblue": (0, 191, 255),
    "dodgerblue": (30, 144, 255),
    "royalblue": (65, 105, 225),
    "steelblue": (70, 130, 180),
    "slateblue": (106, 90, 205),
    "midnightblue": (25, 25, 112),
    "turquoise": (64, 224, 208),
    "seagreen": (46, 139, 87),
    "forestgreen": (34, 139, 34),
    "darkgreen": (0, 100, 0),
    "darkred": (139, 0, 0),
    "darkorange": (255, 140, 0),
    "darkgray": (169, 169, 169),
    "darkgrey": (169, 169, 169),
    "lightgray": (211, 211, 211),
    "lightgrey": (211, 211, 211),
    "lightblue": (173, 216, 230),
    "lightgreen": (144, 238, 144),
    "lightyellow": (255, 255, 224),
    "lightcyan": (224, 255, 255),
    "lightpink": (255, 182, 193),
    "whitesmoke": (245, 245, 245),
    "gainsboro": (220, 220, 220),
    "rebeccapurple": (102, 51, 153),
}

_HEX_RE = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
_FUNC_RE = re.compile(r"^(rgba?|hsla?)\(([^)]*)\)$", re.IGNORECASE)
_INT_RE = re.compile(r"^\d+$")


def _clamp(value: float, lo: int = 0, hi: int = 255) -> int:
    return max(lo, min(hi, int(round(value))))


def _hsl_to_rgb(h: float, s: float, l: float) -> tuple[int, int, int]:
    h = (h % 360) / 360.0
    s = max(0.0, min(1.0, s))
    l = max(0.0, min(1.0, l))
    if s == 0:
        value = _clamp(l * 255)
        return (value, value, value)

    def hue(p: float, q: float, t: float) -> float:
        t = t % 1.0
        if t < 1 / 6:
            return p + (q - p) * 6 * t
        if t < 1 / 2:
            return q
        if t < 2 / 3:
            return p + (q - p) * (2 / 3 - t) * 6
        return p

    q = l * (1 + s) if l < 0.5 else l + s - l * s
    p = 2 * l - q
    return (
        _clamp(hue(p, q, h + 1 / 3) * 255),
        _clamp(hue(p, q, h) * 255),
        _clamp(hue(p, q, h - 1 / 3) * 255),
    )


def parse_color(value: object) -> int | tuple[int, int, int] | None:
    """Parse a CSS/terminal colour into a Tessera colour value.

    Accepts 256-colour ints, ``(r, g, b)`` tuples, hex strings (``#rgb``,
    ``#rrggbb``), ``rgb()`` / ``rgba()`` / ``hsl()`` functional notation,
    named CSS colours, ``ansi:N`` strings and plain integer strings.
    ``transparent``, ``none`` and empty values return ``None``.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 0 <= value <= 255 else None
    if isinstance(value, (tuple, list)):
        if len(value) != 3:
            return None
        try:
            return (
                _clamp(float(value[0])),
                _clamp(float(value[1])),
                _clamp(float(value[2])),
            )
        except (TypeError, ValueError):
            return None
    text = str(value).strip().lower()
    if not text or text in ("transparent", "none", "inherit", "initial", "unset", "currentcolor"):
        return None
    if text in NAMED_COLORS:
        return NAMED_COLORS[text]
    if text.startswith("ansi:"):
        text = text[5:].strip()
    match = _HEX_RE.match(text)
    if match:
        digits = match.group(1)
        if len(digits) in (3, 4):
            digits = "".join(ch * 2 for ch in digits[:3])
        else:
            digits = digits[:6]
        return (int(digits[0:2], 16), int(digits[2:4], 16), int(digits[4:6], 16))
    if _INT_RE.match(text):
        number = int(text)
        return number if 0 <= number <= 255 else None
    match = _FUNC_RE.match(text)
    if match:
        func = match.group(1).lower()
        parts = [part.strip() for part in match.group(2).split(",")]
        if len(parts) == 1 and " " in parts[0]:
            parts = [part for part in parts[0].split() if part]
        if len(parts) < 3:
            return None
        try:
            if func.startswith("rgb"):
                channels = []
                for part in parts[:3]:
                    if part.endswith("%"):
                        channels.append(_clamp(float(part[:-1]) * 2.55))
                    else:
                        channels.append(_clamp(float(part)))
                return (channels[0], channels[1], channels[2])
            hue = float(parts[0].rstrip("deg"))
            sat = float(parts[1].rstrip("%")) / 100.0
            light = float(parts[2].rstrip("%")) / 100.0
            return _hsl_to_rgb(hue, sat, light)
        except ValueError:
            return None
    return None


def color_hex(value: object) -> str:
    """Format a Tessera colour value as a CSS hex colour (or ansi index)."""
    parsed = parse_color(value)
    if parsed is None:
        return "inherit"
    if isinstance(parsed, tuple):
        return "#{:02x}{:02x}{:02x}".format(*parsed)
    return f"ansi:{parsed}"


def _color_codes(prefix: int, value) -> list[str]:
    if isinstance(value, tuple):
        r, g, b = value
        return [f"{prefix};2;{r};{g};{b}"]
    if isinstance(value, str):
        parsed = parse_color(value)
        if parsed is None:
            return []
        return _color_codes(prefix, parsed)
    return [f"{prefix};5;{value}"]


@lru_cache(maxsize=4096)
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
    if style.strike:
        parts.append("9")
    if style.fg is not None:
        parts.extend(_color_codes(38, style.fg))
    if style.bg is not None:
        parts.extend(_color_codes(48, style.bg))
    if not parts:
        return "\x1b[0m"
    return "\x1b[0;" + ";".join(parts) + "m"
