"""Unicode-aware cell width, truncation and wrapping helpers."""

from __future__ import annotations

import re
import unicodedata


def char_width(ch: str) -> int:
    """Terminal cell width of a single character (0, 1 or 2)."""
    if not ch:
        return 0
    if ch == "\t":
        return 4
    if unicodedata.combining(ch):
        return 0
    category = unicodedata.category(ch)
    if category in ("Mn", "Me", "Cf", "Cc"):
        return 0
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return 2
    return 1


def text_width(text: str) -> int:
    return sum(char_width(ch) for ch in text)


def truncate_cells(text: str, width: int, ellipsis: str = "\u2026") -> str:
    """Clip text to at most `width` terminal cells, adding an ellipsis if cut."""
    if width <= 0:
        return ""
    if text_width(text) <= width:
        return text
    keep = width - text_width(ellipsis)
    if keep <= 0:
        return ellipsis[:width]
    used = 0
    out: list[str] = []
    for ch in text:
        w = char_width(ch)
        if used + w > keep:
            break
        out.append(ch)
        used += w
    return "".join(out).rstrip() + ellipsis


def pad_cells(text: str, width: int, align: str = "left") -> str:
    """Pad or truncate text to exactly `width` cells."""
    text = truncate_cells(text, width)
    gap = max(0, width - text_width(text))
    if align == "right":
        return " " * gap + text
    if align == "center":
        left = gap // 2
        return " " * left + text + " " * (gap - left)
    return text + " " * gap


def _greedy(text: str, width: int) -> list[str]:
    """Wrap one logical line into chunks no wider than `width` cells."""
    width = max(1, width)
    if text == "":
        return [""]
    out: list[str] = []
    rest = text
    while rest:
        if text_width(rest) <= width:
            out.append(rest)
            break
        used = 0
        cut = 0
        last_space = -1
        last_space_cut = 0
        for index, ch in enumerate(rest):
            w = char_width(ch)
            if used + w > width:
                break
            used += w
            cut = index + 1
            if ch == " ":
                last_space = index
                last_space_cut = index + 1
        if cut == 0:
            # A wide glyph wider than the available column: place it anyway.
            out.append(rest[0])
            rest = rest[1:]
            continue
        if last_space > 0:
            out.append(rest[:last_space].rstrip())
            rest = rest[last_space_cut:].lstrip(" ")
        else:
            out.append(rest[:cut])
            rest = rest[cut:]
    return out or [""]


def wrap_text(text: str, width: int) -> list[str]:
    """Word-wrap text to terminal-cell width, honoring explicit newlines.

    Indented blocks (2+ leading spaces, e.g. code) keep a hanging indent on
    continuation lines; regular prose wraps cleanly without it.
    """
    width = max(1, width)
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ")
    lines: list[str] = []
    for raw in text.split("\n"):
        if raw == "":
            lines.append("")
            continue
        if text_width(raw) <= width:
            lines.append(raw)
            continue
        match = re.match(r"^( {2,})", raw)
        if match:
            indent = match.group(1)
            body = raw[len(indent):]
            inner = max(1, width - len(indent))
            for chunk in _greedy(body, inner):
                lines.append(indent + chunk)
        else:
            lines.extend(_greedy(raw, width))
    return lines or [""]
