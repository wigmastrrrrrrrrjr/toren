"""Reusable, dependency-free widgets built on the Tessera layout primitives.

Widgets are intentionally small and composable. A widget has a measured
preferred size, a :class:`~tessera.screen.Rect` bounds, ``draw(screen, theme)``
and optional event handling. Applications can embed them directly or use the
:class:`FocusManager` to route keyboard focus.
"""

from __future__ import annotations

from typing import Any, Callable, Iterable, Sequence

from .layout import Size, align_offset
from .screen import Rect, Screen
from .style import DEFAULT_STYLE, Style
from .text import pad_cells, text_width, truncate_cells, wrap_text
from .theme import Theme, get_theme

BLOCKS = "\u2581\u2582\u2583\u2584\u2585\u2586\u2587\u2588"


def _is_activate(event: Any) -> bool:
    name = getattr(event, "name", None)
    if name in ("enter", "space"):
        return not getattr(event, "ctrl", False) and not getattr(event, "alt", False)
    return False


def _is_click(event: Any) -> bool:
    return getattr(event, "kind", None) == "click"


class Widget:
    """Base widget. Subclasses override ``measure`` and ``draw``."""

    focusable: bool = False

    def __init__(self, *, visible: bool = True) -> None:
        self.visible = visible
        self.focused = False
        self.bounds = Rect(0, 0, 0, 0)
        self.parent: "Widget | None" = None
        self.children: list["Widget"] = []

    def add(self, child: "Widget") -> "Widget":
        child.parent = self
        self.children.append(child)
        return child

    def measure(self, max_width: int, max_height: int | None = None) -> Size:
        return Size(min(0, max_width), 0)

    def layout(self, rect: Rect) -> None:
        self.bounds = rect

    def draw(self, screen: Screen, theme: Theme | None = None) -> None:
        raise NotImplementedError

    def handle_event(self, event: Any) -> bool:
        return False

    def hit(self, x: int, y: int) -> "Widget | None":
        if not self.visible:
            return None
        for child in reversed(self.children):
            found = child.hit(x, y)
            if found is not None:
                return found
        b = self.bounds
        if b.x <= x < b.right and b.y <= y < b.bottom:
            return self
        return None


class VBox(Widget):
    """Stack children vertically, splitting leftover height by weights."""

    def __init__(
        self,
        children: Sequence[Widget] = (),
        *,
        gap: int = 0,
        weights: Sequence[float] | None = None,
    ) -> None:
        super().__init__()
        self.gap = max(0, gap)
        self.weights = list(weights) if weights is not None else None
        for child in children:
            self.add(child)

    def measure(self, max_width: int, max_height: int | None = None) -> Size:
        height = 0
        width = 0
        for index, child in enumerate(self.children):
            if not child.visible:
                continue
            size = child.measure(max_width)
            width = max(width, size.width)
            height += size.height
            if index:
                height += self.gap
        if max_height is not None:
            height = min(height, max_height)
        return Size(min(width, max_width), height)

    def layout(self, rect: Rect) -> None:
        self.bounds = rect
        visible = [child for child in self.children if child.visible]
        count = len(visible)
        if count == 0:
            return
        gaps = self.gap * max(0, count - 1)
        available = max(0, rect.h - gaps)
        weights = self.weights if self.weights is not None else [1.0] * count
        if len(weights) < count:
            weights = list(weights) + [1.0] * (count - len(weights))
        if self.weights is None and gaps <= rect.h:
            # Natural heights when they fit, scaled proportionally otherwise.
            natural = [child.measure(rect.w).height for child in visible]
            total = sum(natural)
            if total <= available:
                heights = natural
                # Hand leftover space to the last child only if it asked for it.
                for index, child in enumerate(visible):
                    if getattr(child, "expand", False):
                        heights[index] += available - total
                        break
            elif total > 0:
                heights = [
                    max(1, int(available * natural[i] / total))
                    if natural[i] > 0
                    else 0
                    for i in range(count)
                ]
            else:
                heights = [available // count] * count
        else:
            from .layout import split_axis

            heights = split_axis(available, weights[:count], gap=0)
        y = rect.y
        for index, child in enumerate(visible):
            h = heights[index]
            child.layout(Rect(rect.x, y, rect.w, h))
            y += h + self.gap

    def handle_event(self, event: Any) -> bool:
        for child in self.children:
            if child.visible and child.handle_event(event):
                return True
        return False


class HBox(Widget):
    """Lay children out horizontally, splitting width by weights or sizes."""

    def __init__(
        self,
        children: Sequence[Widget] = (),
        *,
        gap: int = 0,
        weights: Sequence[float] | None = None,
    ) -> None:
        super().__init__()
        self.gap = max(0, gap)
        self.weights = list(weights) if weights is not None else None
        for child in children:
            self.add(child)

    def measure(self, max_width: int, max_height: int | None = None) -> Size:
        width = 0
        height = 0
        for child in self.children:
            if not child.visible:
                continue
            size = child.measure(max_width)
            width += size.width
            height = max(height, size.height)
        width += self.gap * max(0, len([c for c in self.children if c.visible]) - 1)
        return Size(min(width, max_width), height)

    def layout(self, rect: Rect) -> None:
        self.bounds = rect
        visible = [child for child in self.children if child.visible]
        count = len(visible)
        if count == 0:
            return
        available = max(0, rect.w - self.gap * (count - 1))
        if self.weights is None:
            sizes = [child.measure(rect.w).width for child in visible]
            total = sum(sizes)
            if total > available and total > 0:
                sizes = [max(1, int(available * size / total)) for size in sizes]
            leftover = max(0, available - sum(sizes))
            if leftover:
                for index, child in enumerate(visible):
                    if getattr(child, "expand", False):
                        sizes[index] += leftover
                        break
        else:
            from .layout import flex_sizes

            weights = list(self.weights[:count])
            if len(weights) < count:
                weights += [1.0] * (count - len(weights))
            sizes = flex_sizes(
                available, [0] * count, grow=weights, gap=0
            )
        x = rect.x
        for index, child in enumerate(visible):
            w = sizes[index]
            child.layout(Rect(x, rect.y, w, rect.h))
            x += w + self.gap

    def handle_event(self, event: Any) -> bool:
        for child in self.children:
            if child.visible and child.handle_event(event):
                return True
        return False


class Label(Widget):
    def __init__(
        self,
        text: str = "",
        *,
        align: str = "left",
        wrap: bool = True,
        style: Style | None = None,
        bold: bool = False,
    ) -> None:
        super().__init__()
        self.text = str(text)
        self.align = align
        self.wrap = wrap
        self.style = style
        self.bold = bold

    def measure(self, max_width: int, max_height: int | None = None) -> Size:
        lines = self._lines(max(1, max_width))
        return Size(
            min(max_width, max((text_width(line) for line in lines), default=0)),
            len(lines),
        )

    def _lines(self, width: int) -> list[str]:
        if not self.wrap:
            return [truncate_cells(line, width) for line in self.text.split("\n")]
        out: list[str] = []
        for raw in self.text.split("\n"):
            out.extend(wrap_text(raw, width))
        return out or [""]

    def draw(self, screen: Screen, theme: Theme | None = None) -> None:
        if not self.visible or self.bounds.w <= 0 or self.bounds.h <= 0:
            return
        theme = theme or get_theme("amber")
        base = self.style or Style(fg=theme.text, bold=self.bold)
        lines = self._lines(self.bounds.w)
        for row, line in enumerate(lines[: self.bounds.h]):
            text = pad_cells(line, self.bounds.w, self.align)
            if getattr(self, "fill", None) is not None:
                screen.fill(self.bounds.x, self.bounds.y + row, self.bounds.w, 1, " ", self.fill)
            screen.put(self.bounds.x, self.bounds.y + row, text, base, self.bounds.w)


class Button(Widget):
    focusable = True

    def __init__(
        self,
        label: str,
        on_click: Callable[[], None] | None = None,
        *,
        style: Style | None = None,
        focused_style: Style | None = None,
    ) -> None:
        super().__init__()
        self.label = str(label)
        self.on_click = on_click
        self.style = style
        self.focused_style = focused_style

    def measure(self, max_width: int, max_height: int | None = None) -> Size:
        return Size(min(max_width, text_width(self.label) + 4), 1)

    def activate(self) -> None:
        if self.on_click is not None:
            self.on_click()

    def draw(self, screen: Screen, theme: Theme | None = None) -> None:
        if self.bounds.w <= 0 or self.bounds.h <= 0:
            return
        theme = theme or get_theme("amber")
        text = truncate_cells(f" {self.label} ", max(1, self.bounds.w - 2))
        content = f"\u2039{text}\u203a" if text_width(text) + 2 <= self.bounds.w else text
        if self.focused:
            style = self.focused_style or Style(
                fg=theme.select_bg, bg=theme.accent, bold=True
            )
        else:
            style = self.style or Style(fg=theme.accent, bold=True)
        screen.fill(self.bounds.x, self.bounds.y, self.bounds.w, 1, " ", style)
        screen.put(
            self.bounds.x + align_offset(self.bounds.w, text_width(content), "center"),
            self.bounds.y,
            content,
            style,
            self.bounds.w,
        )

    def handle_event(self, event: Any) -> bool:
        if not self.visible:
            return False
        if _is_activate(event) or (_is_click(event) and self.hit(event.x, event.y) is self):
            self.activate()
            return True
        return False


class Badge(Widget):
    def __init__(self, text: str, style: Style | None = None) -> None:
        super().__init__()
        self.text = str(text)
        self.style = style

    def measure(self, max_width: int, max_height: int | None = None) -> Size:
        return Size(min(max_width, text_width(self.text) + 2), 1)

    def draw(self, screen: Screen, theme: Theme | None = None) -> None:
        if self.bounds.w <= 0 or self.bounds.h <= 0:
            return
        theme = theme or get_theme("amber")
        style = self.style or Style(fg=theme.bright, bg=theme.rule, bold=True)
        inner = truncate_cells(self.text, max(1, self.bounds.w - 2))
        screen.fill(self.bounds.x, self.bounds.y, self.bounds.w, 1, " ", style)
        screen.put(self.bounds.x + 1, self.bounds.y, inner, style, self.bounds.w - 2)


class Divider(Widget):
    def __init__(self, char: str = "\u2500", style: Style | None = None) -> None:
        super().__init__()
        self.char = char
        self.style = style

    def measure(self, max_width: int, max_height: int | None = None) -> Size:
        return Size(min(max_width, 1), 1)

    def draw(self, screen: Screen, theme: Theme | None = None) -> None:
        if self.bounds.w <= 0 or self.bounds.h <= 0:
            return
        theme = theme or get_theme("amber")
        style = self.style or Style(fg=theme.rule)
        screen.put(
            self.bounds.x,
            self.bounds.y,
            self.char * self.bounds.w,
            style,
            self.bounds.w,
        )


class ProgressBar(Widget):
    def __init__(
        self,
        value: float = 0.0,
        maximum: float = 100.0,
        *,
        label: str = "",
        width: int = 24,
        fill: str = "\u2588",
        empty: str = "\u2591",
        style: Style | None = None,
    ) -> None:
        super().__init__()
        self.value = float(value)
        self.maximum = float(maximum) if maximum else 100.0
        self.label = label
        self.width = max(1, int(width))
        self.fill = fill
        self.empty = empty
        self.style = style

    @property
    def ratio(self) -> float:
        if self.maximum <= 0:
            return 0.0
        return max(0.0, min(1.0, self.value / self.maximum))

    def set(self, value: float) -> None:
        self.value = float(value)

    def measure(self, max_width: int, max_height: int | None = None) -> Size:
        return Size(min(max_width, self.width), 1)

    def draw(self, screen: Screen, theme: Theme | None = None) -> None:
        if self.bounds.w <= 0 or self.bounds.h <= 0:
            return
        theme = theme or get_theme("amber")
        width = self.bounds.w
        filled = int(round(width * self.ratio))
        ratio = self.ratio
        if self.style is not None:
            fg_style = self.style
            label_style = self.style
        elif ratio >= 0.9:
            fg_style = Style(fg=theme.error, bold=True)
            label_style = Style(fg=theme.error)
        elif ratio >= 0.75:
            fg_style = Style(fg=theme.warn, bold=True)
            label_style = Style(fg=theme.warn)
        else:
            fg_style = Style(fg=theme.success, bold=True)
            label_style = Style(fg=theme.muted)
        screen.put(
            self.bounds.x,
            self.bounds.y,
            self.fill * filled,
            fg_style,
            width,
        )
        screen.put(
            self.bounds.x + filled,
            self.bounds.y,
            self.empty * (width - filled),
            Style(fg=theme.bar_empty),
            width - filled,
        )
        if self.label and self.bounds.h > 1:
            screen.put(
                self.bounds.x,
                self.bounds.y + 1,
                truncate_cells(self.label, width),
                label_style,
                width,
            )


class Sparkline(Widget):
    """Compact bar chart rendered with eighth-height block glyphs."""

    def __init__(
        self,
        values: Iterable[float] = (),
        *,
        width: int = 24,
        style: Style | None = None,
        color: int | None = None,
    ) -> None:
        super().__init__()
        self.values = [float(v) for v in values]
        self.width = max(1, int(width))
        self.style = style
        self.color = color

    def measure(self, max_width: int, max_height: int | None = None) -> Size:
        return Size(min(max_width, self.width), 1)

    def render_text(self) -> str:
        values = self.values[-self.width :]
        if not values:
            return ""
        lo = min(values)
        hi = max(values)
        span = hi - lo
        out: list[str] = []
        for value in values:
            if span <= 0:
                level = len(BLOCKS) - 1 if hi > 0 else 0
            else:
                level = int(round((value - lo) / span * (len(BLOCKS) - 1)))
            out.append(BLOCKS[max(0, min(len(BLOCKS) - 1, level))])
        return "".join(out)

    def draw(self, screen: Screen, theme: Theme | None = None) -> None:
        if self.bounds.w <= 0 or self.bounds.h <= 0:
            return
        theme = theme or get_theme("amber")
        text = truncate_cells(self.render_text(), self.bounds.w)
        style = self.style or Style(fg=self.color if self.color is not None else theme.accent)
        screen.put(self.bounds.x, self.bounds.y, text, style, self.bounds.w)


class ListView(Widget):
    focusable = True

    def __init__(
        self,
        items: Sequence[str] = (),
        *,
        selected: int = 0,
        on_select: Callable[[int, str], None] | None = None,
        on_activate: Callable[[int, str], None] | None = None,
        empty_text: str = "(empty)",
    ) -> None:
        super().__init__()
        self.items = list(items)
        self.selected = selected
        self.top = 0
        self.on_select = on_select
        self.on_activate = on_activate
        self.empty_text = empty_text

    def set_items(self, items: Sequence[str], selected: int | None = None) -> None:
        self.items = list(items)
        if selected is not None:
            self.selected = selected
        if not self.items:
            self.selected = 0
            self.top = 0
        else:
            self.selected = max(0, min(self.selected, len(self.items) - 1))

    def measure(self, max_width: int, max_height: int | None = None) -> Size:
        height = max(1, len(self.items))
        if max_height is not None:
            height = min(height, max_height)
        width = max(
            [text_width(item) for item in self.items] + [text_width(self.empty_text)]
        )
        return Size(min(max_width, width), height)

    def _select(self, index: int) -> None:
        if not self.items:
            return
        index = max(0, min(index, len(self.items) - 1))
        if index != self.selected:
            self.selected = index
            if self.on_select is not None:
                self.on_select(index, self.items[index])

    def draw(self, screen: Screen, theme: Theme | None = None) -> None:
        if self.bounds.w <= 0 or self.bounds.h <= 0:
            return
        theme = theme or get_theme("amber")
        if not self.items:
            screen.put(
                self.bounds.x,
                self.bounds.y,
                truncate_cells(self.empty_text, self.bounds.w),
                Style(fg=theme.faint),
                self.bounds.w,
            )
            return
        visible = self.bounds.h
        if self.selected < self.top:
            self.top = self.selected
        if self.selected >= self.top + visible:
            self.top = self.selected - visible + 1
        for row in range(visible):
            index = self.top + row
            if index >= len(self.items):
                break
            selected = index == self.selected
            if selected:
                fill_style = Style(bg=theme.select_bg)
                text_style = Style(fg=theme.accent, bg=theme.select_bg, bold=True)
                screen.fill(
                    self.bounds.x, self.bounds.y + row, self.bounds.w, 1, " ", fill_style
                )
            else:
                text_style = Style(fg=theme.text)
            marker = "\u25b8 " if selected else "  "
            screen.put(
                self.bounds.x,
                self.bounds.y + row,
                truncate_cells(marker + self.items[index], self.bounds.w),
                text_style,
                self.bounds.w,
            )

    def handle_event(self, event: Any) -> bool:
        if not self.visible:
            return False
        name = getattr(event, "name", None)
        if name in ("up", "k") and not getattr(event, "ctrl", False):
            self._select(self.selected - 1)
            return True
        if name in ("down", "j") and not getattr(event, "ctrl", False):
            self._select(self.selected + 1)
            return True
        if name == "pageup":
            self._select(self.selected - max(1, self.bounds.h))
            return True
        if name == "pagedown":
            self._select(self.selected + max(1, self.bounds.h))
            return True
        if name == "home":
            self._select(0)
            return True
        if name == "end":
            self._select(len(self.items) - 1)
            return True
        if _is_activate(event) and self.items:
            if self.on_activate is not None:
                self.on_activate(self.selected, self.items[self.selected])
            return True
        if _is_click(event) and self.hit(event.x, event.y) is self:
            row = event.y - self.bounds.y
            index = self.top + row
            if 0 <= index < len(self.items):
                self._select(index)
                if self.on_activate is not None:
                    self.on_activate(index, self.items[index])
                return True
        return False


class Tabs(Widget):
    focusable = True

    def __init__(
        self,
        tabs: Sequence[str] = (),
        *,
        active: int = 0,
        on_change: Callable[[int, str], None] | None = None,
    ) -> None:
        super().__init__()
        self.tabs = list(tabs)
        self.active = active
        self.on_change = on_change

    def measure(self, max_width: int, max_height: int | None = None) -> Size:
        width = sum(text_width(tab) + 4 for tab in self.tabs) + max(0, len(self.tabs) - 1)
        return Size(min(max_width, width), 1 if self.tabs else 0)

    def _set(self, index: int) -> None:
        if not self.tabs:
            return
        index = max(0, min(index, len(self.tabs) - 1))
        if index != self.active:
            self.active = index
            if self.on_change is not None:
                self.on_change(index, self.tabs[index])

    def draw(self, screen: Screen, theme: Theme | None = None) -> None:
        if self.bounds.w <= 0 or self.bounds.h <= 0 or not self.tabs:
            return
        theme = theme or get_theme("amber")
        x = self.bounds.x
        for index, tab in enumerate(self.tabs):
            if x >= self.bounds.right:
                break
            active = index == self.active
            label = truncate_cells(f" {tab} ", max(1, self.bounds.right - x))
            if active:
                style = Style(
                    fg=theme.select_bg if self.focused else theme.accent,
                    bg=theme.accent if self.focused else None,
                    bold=True,
                    underline=not self.focused,
                )
            else:
                style = Style(fg=theme.muted)
            screen.put(x, self.bounds.y, label, style, self.bounds.right - x)
            x += text_width(label) + 1

    def handle_event(self, event: Any) -> bool:
        if not self.visible or not self.tabs:
            return False
        name = getattr(event, "name", None)
        if name in ("left", "h"):
            self._set(self.active - 1)
            return True
        if name in ("right", "l"):
            self._set(self.active + 1)
            return True
        if _is_click(event) and self.hit(event.x, event.y) is self:
            x = self.bounds.x
            for index, tab in enumerate(self.tabs):
                width = text_width(tab) + 4
                if x <= event.x < x + width:
                    self._set(index)
                    return True
                x += width + 1
        return False


class TextInput(Widget):
    """Single-line editable text field."""

    focusable = True

    def __init__(
        self,
        value: str = "",
        *,
        placeholder: str = "",
        on_submit: Callable[[str], None] | None = None,
        on_change: Callable[[str], None] | None = None,
        width: int = 24,
    ) -> None:
        super().__init__()
        self.value = str(value)
        self.cursor = len(self.value)
        self.placeholder = placeholder
        self.on_submit = on_submit
        self.on_change = on_change
        self.width = max(4, int(width))
        self.scroll = 0

    def measure(self, max_width: int, max_height: int | None = None) -> Size:
        return Size(min(max_width, self.width), 1)

    def _changed(self) -> None:
        self.cursor = max(0, min(self.cursor, len(self.value)))
        if self.on_change is not None:
            self.on_change(self.value)

    def draw(self, screen: Screen, theme: Theme | None = None) -> None:
        if self.bounds.w <= 0 or self.bounds.h <= 0:
            return
        theme = theme or get_theme("amber")
        width = self.bounds.w
        if self.cursor < self.scroll:
            self.scroll = self.cursor
        if self.cursor >= self.scroll + max(1, width - 1):
            self.scroll = max(0, self.cursor - width + 2)
        if not self.value and not self.focused:
            screen.put(
                self.bounds.x,
                self.bounds.y,
                truncate_cells(self.placeholder, width),
                Style(fg=theme.faint),
                width,
            )
            return
        visible = self.value[self.scroll : self.scroll + width]
        style = Style(
            fg=theme.input_text if self.focused else theme.text,
            bg=theme.select_bg if self.focused else None,
        )
        if self.focused:
            screen.fill(self.bounds.x, self.bounds.y, width, 1, " ", style)
        screen.put(self.bounds.x, self.bounds.y, visible, style, width)

    def handle_event(self, event: Any) -> bool:
        if not self.visible:
            return False
        if _is_click(event) and self.hit(event.x, event.y) is self:
            self.cursor = min(len(self.value), max(0, event.x - self.bounds.x + self.scroll))
            return True
        name = getattr(event, "name", None)
        if name == "left":
            self.cursor = max(0, self.cursor - 1)
            return True
        if name == "right":
            self.cursor = min(len(self.value), self.cursor + 1)
            return True
        if name in ("home", "ctrl_a"):
            self.cursor = 0
            return True
        if name in ("end", "ctrl_e"):
            self.cursor = len(self.value)
            return True
        if name in ("backspace", "ctrl_h"):
            if self.cursor > 0:
                self.value = self.value[: self.cursor - 1] + self.value[self.cursor :]
                self.cursor -= 1
                self._changed()
            return True
        if name in ("delete", "ctrl_d"):
            if self.cursor < len(self.value):
                self.value = self.value[: self.cursor] + self.value[self.cursor + 1 :]
                self._changed()
            return True
        if name in ("ctrl_u",):
            self.value = self.value[self.cursor :]
            self.cursor = 0
            self._changed()
            return True
        if name in ("ctrl_k",):
            self.value = self.value[: self.cursor]
            self._changed()
            return True
        if _is_activate(event):
            if self.on_submit is not None:
                self.on_submit(self.value)
            return True
        text = getattr(event, "text", "")
        if text and not getattr(event, "ctrl", False) and not getattr(event, "alt", False):
            clean = "".join(ch for ch in text if ch >= " ")
            if clean:
                self.value = (
                    self.value[: self.cursor] + clean + self.value[self.cursor :]
                )
                self.cursor += len(clean)
                self._changed()
                return True
        return False


class FocusManager:
    """Tracks a focused widget and routes keyboard activation."""

    def __init__(self, widgets: Sequence[Widget] = ()) -> None:
        self.widgets: list[Widget] = []
        self.focused: Widget | None = None
        for widget in widgets:
            self.add(widget)

    def add(self, widget: Widget) -> Widget:
        self.widgets.append(widget)
        if widget.focusable and self.focused is None:
            self.focus(widget)
        return widget

    def focus(self, widget: Widget | None) -> None:
        if self.focused is not None:
            self.focused.focused = False
        self.focused = widget
        if widget is not None:
            widget.focused = True

    def focus_next(self, delta: int = 1) -> None:
        focusable = [w for w in self.widgets if w.focusable and w.visible]
        if not focusable:
            self.focus(None)
            return
        if self.focused not in focusable:
            self.focus(focusable[0])
            return
        index = focusable.index(self.focused)
        self.focus(focusable[(index + delta) % len(focusable)])

    def handle_event(self, event: Any) -> bool:
        name = getattr(event, "name", None)
        if name == "tab":
            self.focus_next(-1 if getattr(event, "shift", False) else 1)
            return True
        if name == "shift_tab":
            self.focus_next(-1)
            return True
        if self.focused is not None and self.focused.handle_event(event):
            return True
        for widget in self.widgets:
            if widget is not self.focused and widget.visible and widget.handle_event(event):
                return True
        return False


__all__ = [
    "Widget",
    "VBox",
    "HBox",
    "Label",
    "Button",
    "Badge",
    "Divider",
    "ProgressBar",
    "Sparkline",
    "ListView",
    "Tabs",
    "TextInput",
    "FocusManager",
]
