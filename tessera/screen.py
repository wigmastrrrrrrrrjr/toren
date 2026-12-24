"""Cell grid, drawing primitives, and a diff-based terminal renderer."""

from __future__ import annotations

from dataclasses import dataclass

from .style import DEFAULT_STYLE, Style, sgr
from .text import char_width


@dataclass(frozen=True, slots=True)
class Cell:
    ch: str
    style: Style = DEFAULT_STYLE


BLANK = Cell(" ", DEFAULT_STYLE)


@dataclass(frozen=True, slots=True)
class Rect:
    x: int
    y: int
    w: int
    h: int

    @property
    def right(self) -> int:
        return self.x + self.w

    @property
    def bottom(self) -> int:
        return self.y + self.h

    def inset(self, dx: int, dy: int | None = None) -> "Rect":
        dy = dx if dy is None else dy
        w = max(0, self.w - 2 * dx)
        h = max(0, self.h - 2 * dy)
        return Rect(self.x + dx, self.y + dy, w, h)

    def take_top(self, rows: int) -> tuple["Rect", "Rect"]:
        rows = max(0, min(rows, self.h))
        top = Rect(self.x, self.y, self.w, rows)
        rest = Rect(self.x, self.y + rows, self.w, self.h - rows)
        return top, rest

    def take_bottom(self, rows: int) -> tuple["Rect", "Rect"]:
        rows = max(0, min(rows, self.h))
        rest = Rect(self.x, self.y, self.w, self.h - rows)
        bottom = Rect(self.x, self.y + self.h - rows, self.w, rows)
        return bottom, rest


class Screen:
    def __init__(self, cols: int, rows: int) -> None:
        self.cols = max(1, cols)
        self.rows = max(1, rows)
        self.cells: list[list[Cell]] = [
            [BLANK] * self.cols for _ in range(self.rows)
        ]

    # -- low-level cell writing ------------------------------------------
    def _erase_overlap(self, x: int, y: int) -> None:
        row = self.cells[y]
        cell = row[x]
        if cell.ch == "":
            if x > 0:
                row[x - 1] = BLANK
            row[x] = BLANK
        elif cell.ch != " " and char_width(cell.ch) == 2:
            if x + 1 < self.cols and row[x + 1].ch == "":
                row[x + 1] = BLANK
            row[x] = BLANK

    def put(
        self,
        x: int,
        y: int,
        text: str,
        style: Style = DEFAULT_STYLE,
        max_width: int | None = None,
    ) -> int:
        """Draw text at (x, y), clipped to max_width cells; return cells used."""
        if y < 0 or y >= self.rows or x >= self.cols:
            return 0
        remaining = self.cols - x if max_width is None else min(max_width, self.cols - x)
        if remaining <= 0:
            return 0
        row = self.cells[y]
        cursor = x
        used = 0
        for ch in text:
            if ch == "\n":
                continue
            if ch == "\t":
                spaces = 4 - (cursor % 4)
                for _ in range(spaces):
                    if remaining <= 0:
                        break
                    if cursor >= 0:
                        self._erase_overlap(cursor, y)
                        row[cursor] = Cell(" ", style)
                    cursor += 1
                    used += 1
                    remaining -= 1
                continue
            if ch == "\r":
                continue
            w = char_width(ch)
            if w == 0:
                if cursor - 1 >= 0 and cursor - 1 < self.cols:
                    prev = row[cursor - 1]
                    if prev.ch != "":
                        row[cursor - 1] = Cell(prev.ch + ch, prev.style)
                continue
            if w > remaining:
                break
            if cursor < 0:
                if cursor + w > 0:
                    row[0] = Cell(" ", style)
                    used += cursor + w
                    remaining -= cursor + w
                cursor += w
                continue
            self._erase_overlap(cursor, y)
            if w == 2:
                self._erase_overlap(cursor + 1, y)
            row[cursor] = Cell(ch, style)
            if w == 2 and cursor + 1 < self.cols:
                row[cursor + 1] = Cell("", style)
            cursor += w
            used += w
            remaining -= w
        return used

    def put_spans(
        self,
        x: int,
        y: int,
        spans,
        max_width: int | None = None,
    ) -> int:
        remaining = self.cols - x if max_width is None else min(max_width, self.cols - x)
        if remaining <= 0 or y < 0 or y >= self.rows:
            return 0
        total = 0
        for text, style in spans:
            if remaining <= 0:
                break
            written = self.put(x + total, y, text, style, remaining)
            total += written
            remaining -= written
        return total

    def fill(
        self,
        x: int,
        y: int,
        w: int,
        h: int,
        ch: str = " ",
        style: Style = DEFAULT_STYLE,
    ) -> None:
        for yy in range(max(0, y), min(self.rows, y + h)):
            for xx in range(max(0, x), min(self.cols, x + w)):
                self.cells[yy][xx] = Cell(ch, style)

    def hline(self, x: int, y: int, w: int, style: Style = DEFAULT_STYLE, ch: str = "\u2500") -> None:
        self.put(x, y, ch * max(0, w), style, w)

    def vline(self, x: int, y: int, h: int, style: Style = DEFAULT_STYLE, ch: str = "\u2502") -> None:
        for yy in range(max(0, y), min(self.rows, y + h)):
            self.put(x, yy, ch, style)

    def box(
        self,
        x: int,
        y: int,
        w: int,
        h: int,
        style: Style = DEFAULT_STYLE,
        title: str = "",
        title_style: Style | None = None,
        interior_style: Style | None = None,
    ) -> None:
        if w < 2 or h < 2:
            return
        if interior_style is not None:
            self.fill(x + 1, y + 1, w - 2, h - 2, " ", interior_style)
        self.put(x, y, "\u250c" + "\u2500" * (w - 2) + "\u2510", style, w)
        self.put(x, y + h - 1, "\u2514" + "\u2500" * (w - 2) + "\u2518", style, w)
        self.vline(x, y + 1, h - 2, style)
        self.vline(x + w - 1, y + 1, h - 2, style)
        if title and w >= 8:
            label = f" {title} "
            tstyle = title_style or style
            self.put(x + 2, y, label, tstyle, w - 4)

    def dim_all(self) -> None:
        for y, row in enumerate(self.cells):
            for x, cell in enumerate(row):
                row[x] = Cell(cell.ch, cell.style.dimmed())


class TesseraRenderer:
    """Tessera's diff renderer: turn successive Screen grids into minimal ANSI updates."""

    def __init__(self) -> None:
        self.prev: Screen | None = None

    def invalidate(self) -> None:
        self.prev = None

    def draw(self, screen: Screen) -> str:
        out: list[str] = []
        prev = self.prev
        if prev is None or prev.cols != screen.cols or prev.rows != screen.rows:
            out.append("\x1b[0m\x1b[2J")
            prev = Screen(screen.cols, screen.rows)
        current_style = DEFAULT_STYLE
        for y in range(screen.rows):
            srow = screen.cells[y]
            prow = prev.cells[y]
            first = -1
            last = -1
            for x in range(screen.cols):
                if srow[x] != prow[x]:
                    if first == -1:
                        first = x
                    last = x
            if first == -1:
                continue
            out.append(f"\x1b[{y + 1};{first + 1}H")
            x = first
            while x <= last:
                cell = srow[x]
                if cell.ch == "":
                    # Continuation of a wide glyph; the lead cell advanced us.
                    x += 1
                    continue
                if cell.style != current_style:
                    out.append(sgr(cell.style))
                    current_style = cell.style
                out.append(cell.ch)
                x += 1
        if current_style != DEFAULT_STYLE:
            out.append("\x1b[0m")
        self.prev = screen
        return "".join(out)


# Backwards-compatible alias for the original generic name.
Renderer = TesseraRenderer
