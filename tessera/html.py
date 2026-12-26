"""HTML + CSS rendering engine for Tessera terminals (DOM, layout, paint).

The renderer parses HTML with :mod:`html.parser`, applies the CSS cascade
from :mod:`tessera.css`, builds a box tree (block, inline, flex, table) and
paints styled cells into a :class:`Document`. Standard library only.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any, Iterable

from .css import (
    ComputedStyle,
    Rule,
    compute_style,
    length_px,
    parse_declarations,
    parse_stylesheet,
)
from .layout import align_offset, distribute_gaps, flex_sizes
from .screen import Cell, Screen
from .style import DEFAULT_STYLE, Style, color_hex, parse_color
from .text import char_width, pad_cells, text_width, truncate_cells
from .theme import Theme, get_theme

VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link",
    "meta", "param", "source", "track", "wbr",
}
_RAW_TEXT_TAGS = {"script", "style"}
_HIDDEN_TAGS = {
    "head", "style", "script", "title", "meta", "link", "base", "template",
    "noscript", "param", "source", "track", "colgroup", "col",
}


# ---------------------------------------------------------------------------
# DOM
# ---------------------------------------------------------------------------


@dataclass
class Node:
    tag: str
    attrs: dict[str, str] = field(default_factory=dict)
    children: list["Node | str"] = field(default_factory=list)
    parent: "Node | None" = None

    def append(self, child: "Node | str") -> None:
        if isinstance(child, Node):
            child.parent = self
        self.children.append(child)

    def text_content(self) -> str:
        parts: list[str] = []
        for child in self.children:
            if isinstance(child, str):
                parts.append(child)
            else:
                parts.append(child.text_content())
        return "".join(parts)

    def iter_nodes(self) -> Iterable["Node"]:
        yield self
        for child in self.children:
            if isinstance(child, Node):
                yield from child.iter_nodes()


class _DOMBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("#document")
        self.stack: list[Node] = [self.root]

    def _make(self, tag: str, attrs: list[tuple[str, str | None]]) -> Node:
        clean: dict[str, str] = {}
        for key, value in attrs:
            name = str(key or "").lower()
            if name and name not in clean:
                clean[name] = "" if value is None else str(value)
        return Node(tag, clean)

    def handle_starttag(self, tag: str, attrs) -> None:  # type: ignore[override]
        tag = tag.lower()
        top = self.stack[-1]
        if tag in ("p", "div", "section", "ul", "ol", "table", "h1", "h2",
                   "h3", "h4", "h5", "h6", "pre", "blockquote") and top.tag == "p":
            self.stack.pop()
        if tag == "li" and self.stack[-1].tag == "li":
            self.stack.pop()
        if tag in ("td", "th") and self.stack[-1].tag in ("td", "th"):
            self.stack.pop()
        if tag == "tr" and self.stack[-1].tag == "tr":
            self.stack.pop()
        node = self._make(tag, attrs)
        self.stack[-1].append(node)
        if tag not in VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs) -> None:  # type: ignore[override]
        tag = tag.lower()
        node = self._make(tag, attrs)
        self.stack[-1].append(node)

    def handle_endtag(self, tag: str) -> None:  # type: ignore[override]
        tag = tag.lower()
        if tag in VOID_TAGS:
            return
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                return

    def handle_data(self, data: str) -> None:  # type: ignore[override]
        if data:
            self.stack[-1].append(data)


def parse_html(source: str) -> Node:
    builder = _DOMBuilder()
    try:
        builder.feed(source or "")
        builder.close()
    except Exception:
        pass
    return builder.root


def _normalise_document(root: Node) -> tuple[Node, Node]:
    """Ensure the tree always has an ``<html>`` and ``<body>`` element."""
    html_node = next(
        (
            child
            for child in root.children
            if isinstance(child, Node) and child.tag == "html"
        ),
        None,
    )
    if html_node is None:
        html_node = Node("html")
        head = Node("head")
        body = Node("body")
        for child in list(root.children):
            if isinstance(child, Node) and child.tag in ("head", "style", "title", "meta", "link"):
                head.append(child)
            else:
                body.append(child)
        root.children.clear()
        html_node.append(head)
        html_node.append(body)
        root.append(html_node)
        return html_node, body
    body = next(
        (
            child
            for child in html_node.children
            if isinstance(child, Node) and child.tag == "body"
        ),
        None,
    )
    if body is None:
        body = Node("body")
        remaining: list[Node | str] = []
        head = next(
            (
                child
                for child in html_node.children
                if isinstance(child, Node) and child.tag == "head"
            ),
            None,
        )
        if head is None:
            head = Node("head")
            remaining.append(head)
        for child in html_node.children:
            if child is head:
                remaining.append(child)
            elif isinstance(child, Node) and child.tag in ("style", "title", "meta", "link"):
                head.append(child)
            else:
                if isinstance(child, Node):
                    child.parent = None
                body.append(child)
        html_node.children = remaining
        html_node.append(body)
    return html_node, body


def _find_title(html_node: Node) -> str:
    for node in html_node.iter_nodes():
        if node.tag == "title":
            return " ".join(node.text_content().split())[:200]
    return ""


def _collect_css(
    html_node: Node, base_dir: str | None, extra_css: str = ""
) -> tuple[str, list[Rule]]:
    chunks: list[str] = []
    for node in html_node.iter_nodes():
        if node.tag == "style":
            media = str(node.attrs.get("media") or "").lower()
            if "print" in media:
                continue
            chunks.append(node.text_content())
    if base_dir:
        for node in html_node.iter_nodes():
            if node.tag != "link":
                continue
            rel = str(node.attrs.get("rel") or "").lower()
            href = str(node.attrs.get("href") or "").strip()
            if "stylesheet" not in rel.split() or not href:
                continue
            if re.match(r"^[a-zA-Z][\w+.-]*:", href) or href.startswith("//"):
                continue
            path = href.split("?", 1)[0].split("#", 1)[0]
            candidate = os.path.normpath(os.path.join(base_dir, path))
            try:
                with open(candidate, encoding="utf-8", errors="replace") as handle:
                    chunks.append(handle.read(512 * 1024))
            except OSError:
                continue
    if extra_css:
        chunks.append(extra_css)
    css = "\n".join(chunks)
    rules, _order = parse_stylesheet(css, start_order=1, origin=1)
    return css, rules


@dataclass
class Document:
    """A rendered grid of styled cells plus document metadata."""

    width: int
    height: int
    cells: list[list[Cell]]
    title: str = ""
    links: list[str] = field(default_factory=list)
    source_name: str = ""
    theme: str = "amber"

    def line_text(self, y: int) -> str:
        if y < 0 or y >= self.height:
            return ""
        return "".join(cell.ch for cell in self.cells[y]).rstrip()

    def to_lines(self) -> list[str]:
        return [self.line_text(y) for y in range(self.height)]

    def to_text(self) -> str:
        lines = self.to_lines()
        while lines and not lines[-1].strip():
            lines.pop()
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Box tree
# ---------------------------------------------------------------------------


@dataclass
class InlineSeg:
    text: str = ""
    style: Style = DEFAULT_STYLE
    break_line: bool = False
    mode: str = "normal"


@dataclass
class Box:
    kind: str = "block"  # block | flex | inline | table
    tag: str = ""
    style: ComputedStyle = field(default_factory=ComputedStyle)
    children: list["Box"] = field(default_factory=list)
    segments: list[InlineSeg] = field(default_factory=list)
    lines: list[list[tuple[str, Style]]] = field(default_factory=list)
    colspan: int = 1
    table_rows: list[list["Box"]] = field(default_factory=list)
    col_widths: list[int] = field(default_factory=list)
    grid_x: list[int] = field(default_factory=list)
    row_tops: list[int] = field(default_factory=list)
    row_heights: list[int] = field(default_factory=list)
    # geometry in terminal cells (border box + content box)
    bx: int = 0
    by: int = 0
    bw: int = 0
    bh: int = 0
    cx: int = 0
    cy: int = 0
    cw: int = 0
    ch: int = 0
    margin_top: int = 0
    margin_bottom: int = 0


def _flow_style(style: ComputedStyle) -> ComputedStyle:
    """Style for a synthetic inline-flow box inside a block element."""
    flow = style.copy()
    flow.display = "inline"
    flow.background = None
    flow.width = flow.height = None
    flow.min_width = flow.max_width = flow.min_height = None
    flow.margin_top = flow.margin_right = flow.margin_bottom = flow.margin_left = 0
    flow.margin_auto_left = flow.margin_auto_right = False
    flow.padding_top = flow.padding_right = flow.padding_bottom = flow.padding_left = 0
    flow.border_top = flow.border_right = flow.border_bottom = flow.border_left = 0
    flow.border_radius = False
    return flow


def _apply_text_transform(text: str, transform: str) -> str:
    if transform == "uppercase":
        return text.upper()
    if transform == "lowercase":
        return text.lower()
    if transform == "capitalize":
        return re.sub(r"(^|\s)(\S)", lambda m: m.group(1) + m.group(2).upper(), text)
    return text


class _TreeBuilder:
    def __init__(
        self, computed: dict[int, ComputedStyle], theme: Theme, viewport: int
    ) -> None:
        self.computed = computed
        self.theme = theme
        self.viewport = viewport
        self.links: list[str] = []

    def style_of(self, node: Node) -> ComputedStyle:
        return self.computed[id(node)]

    def build_root(self, html_node: Node, root_style: ComputedStyle) -> Box:
        root_box = Box(kind="block", tag="#document", style=root_style)
        html_box = self.build_block(html_node)
        root_box.children.append(html_box)
        return root_box

    def build_block(
        self, node: Node, marker_segments: list[InlineSeg] | None = None
    ) -> Box:
        style = self.style_of(node)
        tag = node.tag
        if tag == "table" or style.display == "table":
            box = Box(kind="table", tag=tag, style=style)
            self._build_table(box, node)
            return box
        kind = "flex" if style.display == "flex" else "block"
        box = Box(kind=kind, tag=tag, style=style)
        if tag in ("ul", "ol"):
            self._build_list(box, node)
            return box
        pending: list[Node | str] = []
        marker = list(marker_segments or [])

        def flush() -> None:
            nonlocal pending, marker
            if not pending and not marker:
                return
            segments: list[InlineSeg] = []
            if marker:
                segments.extend(marker)
                marker = []
            for item in pending:
                if isinstance(item, str):
                    segments.extend(self._text_segments(item, style))
                else:
                    segments.extend(self._flatten_inline(item))
            pending = []
            if self._segments_visible(segments):
                box.children.append(
                    Box(
                        kind="inline",
                        tag="#text",
                        style=_flow_style(style),
                        segments=segments,
                    )
                )

        for child in node.children:
            if isinstance(child, str):
                pending.append(child)
                continue
            if child.tag in _HIDDEN_TAGS:
                continue
            child_style = self.style_of(child)
            if child_style.display == "none":
                continue
            if child_style.display in ("inline", "inline-block"):
                pending.append(child)
            else:
                flush()
                box.children.append(self.build_block(child))
        flush()
        return box

    def _build_list(self, box: Box, node: Node) -> None:
        counter = 1
        for child in node.children:
            if isinstance(child, str):
                segs = self._text_segments(child, box.style)
                if self._segments_visible(segs):
                    box.children.append(
                        Box(
                            kind="inline",
                            tag="#text",
                            style=_flow_style(box.style),
                            segments=segs,
                        )
                    )
                continue
            if child.tag in _HIDDEN_TAGS:
                continue
            cstyle = self.style_of(child)
            if cstyle.display == "none":
                continue
            if child.tag == "li":
                marker = self._marker_segments(box.style, counter)
                counter += 1
                box.children.append(self.build_block(child, marker_segments=marker))
            else:
                sub = self.build_block(child)
                if sub.kind == "inline" or sub.segments or sub.children:
                    box.children.append(sub)

    def _marker_segments(self, list_style: ComputedStyle, counter: int) -> list[InlineSeg]:
        kind = (list_style.list_style or "disc").lower()
        if kind == "none":
            return []
        if kind == "circle":
            glyph = "\u25cb"
        elif kind == "square":
            glyph = "\u25aa"
        elif kind in ("decimal",):
            glyph = f"{counter}."
        elif kind == "lower-alpha":
            glyph = chr(ord("a") + (counter - 1) % 26) + "."
        elif kind == "upper-alpha":
            glyph = chr(ord("A") + (counter - 1) % 26) + "."
        else:
            glyph = "\u2022"
        style = list_style.terminal_style()
        return [InlineSeg(text=f"{glyph} ", style=style, mode="normal")]

    def _white_mode(self, style: ComputedStyle) -> str:
        value = style.white_space
        if value in ("pre", "pre-wrap", "nowrap"):
            return value
        return "normal"

    def _text_segments(self, text: str, style: ComputedStyle) -> list[InlineSeg]:
        if not text:
            return []
        text = _apply_text_transform(text, style.text_transform)
        return [
            InlineSeg(
                text=text,
                style=style.terminal_style(),
                mode=self._white_mode(style),
            )
        ]

    def _atomic_text(self, node: Node, style: ComputedStyle) -> str:
        tag = node.tag
        attrs = node.attrs
        if tag == "img":
            alt = str(attrs.get("alt") or "").strip()
            if not alt:
                src = str(attrs.get("src") or "image")
                alt = os.path.basename(src.split("?", 1)[0]) or "image"
            return f"[image: {alt}]"
        if tag == "button":
            label = " ".join(node.text_content().split())
            return f"[ {label or 'button'} ]"
        if tag == "input":
            kind = str(attrs.get("type") or "text").lower()
            if kind in ("checkbox", "radio"):
                checked = "x" if "checked" in attrs else " "
                label = str(attrs.get("value") or attrs.get("name") or kind)
                return f"[{checked}] {label}"
            if kind in ("submit", "button", "reset"):
                return f"[ {attrs.get('value') or kind} ]"
            value = attrs.get("value") or attrs.get("placeholder") or ""
            return f"[{value}]"
        if tag == "select":
            option = next(
                (n for n in node.iter_nodes() if n.tag == "option"),
                None,
            )
            label = " ".join(option.text_content().split()) if option else ""
            return f"[{label} v]"
        if tag == "textarea":
            value = node.text_content() or str(attrs.get("placeholder") or "")
            return f"[{value}]"
        return ""

    def _flatten_inline(self, node: Node) -> list[InlineSeg]:
        style = self.style_of(node)
        if style.display == "none" or node.tag in _HIDDEN_TAGS:
            return []
        tstyle = style.terminal_style()
        if node.tag == "a":
            href = str(node.attrs.get("href") or "").strip()
            if href and not href.lower().startswith("javascript:") and href not in self.links:
                self.links.append(href)
        if node.tag == "br":
            return [InlineSeg(break_line=True, style=tstyle, mode="normal")]
        if node.tag in ("img", "button", "input", "select", "textarea"):
            text = _apply_text_transform(
                self._atomic_text(node, style), style.text_transform
            )
            segments: list[InlineSeg] = []
            if style.padding_left:
                segments.append(
                    InlineSeg(" " * style.padding_left, tstyle, mode="normal")
                )
            segments.append(InlineSeg(text=text, style=tstyle, mode="normal"))
            if style.padding_right:
                segments.append(
                    InlineSeg(" " * style.padding_right, tstyle, mode="normal")
                )
            return segments
        segments = []
        if style.padding_left:
            segments.append(InlineSeg(" " * style.padding_left, tstyle, mode="normal"))
        for child in node.children:
            if isinstance(child, str):
                segments.extend(self._text_segments(child, style))
            else:
                segments.extend(self._flatten_inline(child))
        if style.padding_right:
            segments.append(InlineSeg(" " * style.padding_right, tstyle, mode="normal"))
        return segments

    def _segments_visible(self, segments: list[InlineSeg]) -> bool:
        for seg in segments:
            if seg.break_line:
                return True
            if seg.text.strip():
                return True
        return False

    def _build_table(self, box: Box, table_node: Node) -> None:
        row_nodes: list[Node] = []

        def collect(node: Node) -> None:
            for child in node.children:
                if not isinstance(child, Node):
                    continue
                if child.tag == "tr":
                    row_nodes.append(child)
                elif child.tag in ("thead", "tbody", "tfoot"):
                    for sub in child.children:
                        if isinstance(sub, Node) and sub.tag == "tr":
                            row_nodes.append(sub)

        collect(table_node)
        for tr in row_nodes:
            row: list[Box] = []
            for cell in tr.children:
                if not isinstance(cell, Node) or cell.tag not in ("td", "th"):
                    continue
                cstyle = self.style_of(cell)
                if cstyle.display == "none":
                    continue
                cell_box = self.build_block(cell)
                try:
                    cell_box.colspan = max(
                        1, min(12, int(str(cell.attrs.get("colspan") or "1")))
                    )
                except (TypeError, ValueError):
                    cell_box.colspan = 1
                row.append(cell_box)
            if row:
                box.table_rows.append(row)


# ---------------------------------------------------------------------------
# Inline text wrapping
# ---------------------------------------------------------------------------


def _add_run(runs: list[tuple[str, Style]], text: str, style: Style) -> None:
    if not text:
        return
    if runs and runs[-1][1] == style:
        runs[-1] = (runs[-1][0] + text, style)
    else:
        runs.append((text, style))


def _finish_line(lines: list[list[tuple[str, Style]]], runs: list[tuple[str, Style]]) -> None:
    lines.append(runs)


def wrap_inline(segments: list[InlineSeg], width: int) -> list[list[tuple[str, Style]]]:
    """Wrap styled inline segments into lines of at most *width* cells."""
    width = max(1, int(width))
    lines: list[list[tuple[str, Style]]] = []
    runs: list[tuple[str, Style]] = []
    used = 0
    pending_space = False

    def newline() -> None:
        nonlocal runs, used, pending_space
        _finish_line(lines, runs)
        runs = []
        used = 0
        pending_space = False

    def put_text(text: str, style: Style) -> None:
        nonlocal used, pending_space
        _add_run(runs, text, style)
        used += text_width(text)
        pending_space = False

    def put_wrapped(word: str, style: Style) -> None:
        nonlocal used
        for ch in word:
            w = char_width(ch)
            if used + w > width and runs:
                newline()
            put_text(ch, style)

    for seg in segments:
        if seg.break_line:
            newline()
            continue
        text = seg.text
        if not text:
            continue
        style = seg.style
        mode = seg.mode
        if mode in ("pre", "pre-wrap"):
            # Preserve whitespace and explicit newlines. pre-wrap also wraps.
            for index, raw_line in enumerate(text.split("\n")):
                if index:
                    newline()
                if mode == "pre":
                    # Keep as-is even past the terminal width (clipped on paint).
                    put_text(raw_line, style)
                    continue
                buf = ""
                for ch in raw_line:
                    w = char_width(ch)
                    pending_w = text_width(buf)
                    if used + pending_w + w > width:
                        if buf:
                            put_text(buf, style)
                            buf = ""
                        if runs:
                            newline()
                    buf += ch
                put_text(buf, style)
            continue
        tokens = re.findall(r"\s+|\S+", text)
        for token in tokens:
            if token.isspace():
                if mode == "nowrap":
                    # Collapse but keep interior spaces in nowrap content.
                    if runs:
                        pending_space = True
                else:
                    pending_space = bool(runs)
                continue
            if pending_space and runs:
                if used + 1 <= width:
                    put_text(" ", style)
                else:
                    newline()
            pending_space = False
            if mode == "nowrap":
                put_text(token, style)
            elif used + text_width(token) <= width:
                put_text(token, style)
            else:
                put_wrapped(token, style)

    if runs or not lines:
        _finish_line(lines, runs)
    return lines or [[]]


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------


def _content_max_width(box: Box) -> int:
    """Rough max-content width of a box's border box (excluding margins)."""
    st = box.style
    chrome = st.padding_left + st.padding_right + st.border_left + st.border_right
    if box.kind == "inline":
        best = 0
        used = 0
        for seg in box.segments:
            if seg.break_line:
                best = max(best, used)
                used = 0
            else:
                parts = seg.text.split("\n")
                for index, part in enumerate(parts):
                    if index:
                        best = max(best, used)
                        used = 0
                    used += text_width(part)
        best = max(best, used)
        return best + chrome
    if box.kind == "table":
        ncols = max((sum(c.colspan for c in row) for row in box.table_rows), default=1)
        widths = [2] * max(1, ncols)
        for row in box.table_rows:
            col = 0
            for cell in row:
                span = max(1, cell.colspan)
                span_w = _content_max_width(cell) + cell.style.margin_left + cell.style.margin_right
                each = max(2, (span_w + span - 1) // span)
                for c in range(col, min(col + span, len(widths))):
                    widths[c] = max(widths[c], each)
                col += span
        return sum(widths) + chrome
    best = 0
    for child in box.children:
        st_child = child.style
        best = max(
            best,
            _content_max_width(child)
            + st_child.margin_left
            + st_child.margin_right,
        )
    if st.width:
        parsed = length_px(st.width, 0, viewport=80, default=0) or 0
        if parsed > 0:
            return parsed
    return best + chrome


def _apply_box_constraints(st: ComputedStyle, width: int, avail_w: int) -> int:
    min_w = length_px(st.min_width, avail_w, viewport=avail_w, default=0) if st.min_width else 0
    max_w = length_px(st.max_width, avail_w, viewport=avail_w, default=None) if st.max_width else None
    width = max(0, int(width))
    if min_w:
        width = max(width, min_w)
    if max_w is not None:
        width = min(width, max_w)
    return max(0, width)


def layout_box(
    box: Box,
    x: int,
    y: int,
    avail_w: int,
    *,
    shrink: bool = False,
    forced_outer_width: int | None = None,
    forced_border_height: int | None = None,
) -> int:
    """Lay out *box* with its margin-box origin at ``(x, y)``.

    Returns the margin-box height. Geometry is stored on the box and its
    descendants in absolute terminal cells.
    """
    st = box.style
    avail_w = max(0, int(avail_w))
    ml, mr = st.margin_left, st.margin_right
    mt, mb = st.margin_top, st.margin_bottom

    if forced_outer_width is not None:
        border_w = max(0, int(forced_outer_width) - ml - mr)
        border_x = x + ml
    else:
        if st.width:
            border_w = length_px(st.width, avail_w, viewport=avail_w, default=0) or 0
        elif shrink:
            intrinsic = _content_max_width(box)
            border_w = min(max(0, avail_w - ml - mr), intrinsic)
        else:
            border_w = max(0, avail_w - ml - mr)
        border_w = _apply_box_constraints(st, border_w, avail_w)
        leftover = avail_w - border_w - ml - mr
        if leftover > 0:
            auto_l, auto_r = st.margin_auto_left, st.margin_auto_right
            if auto_l and auto_r:
                ml += leftover // 2
                mr += leftover - leftover // 2
            elif auto_l:
                ml += leftover
            elif auto_r:
                pass  # left aligned, free space stays on the right
        border_x = x + ml

    border_y = y + mt
    pad_l, pad_r = st.padding_left, st.padding_right
    pad_t, pad_b = st.padding_top, st.padding_bottom
    bor_l, bor_r = st.border_left, st.border_right
    bor_t, bor_b = st.border_top, st.border_bottom
    cx = border_x + bor_l + pad_l
    cy = border_y + bor_t + pad_t
    cw = max(0, border_w - bor_l - bor_r - pad_l - pad_r)

    content_h = 0
    if box.kind == "table":
        content_h = _layout_table(box, cx, cy, cw)
    elif box.kind == "flex":
        content_h = _layout_flex(box, cx, cy, cw, st)
    elif box.kind == "inline":
        box.lines = wrap_inline(box.segments, max(1, cw)) if cw > 0 else []
        content_h = len(box.lines)
    else:
        cursor = cy
        for child in box.children:
            if child.style.display == "none":
                continue
            cursor += layout_box(child, cx, cursor, cw)
        content_h = cursor - cy

    natural_border_h = content_h + bor_t + bor_b + pad_t + pad_b
    if forced_border_height is not None:
        border_h = max(0, int(forced_border_height))
        if border_h > natural_border_h:
            content_h = max(content_h, border_h - bor_t - bor_b - pad_t - pad_b)
    elif st.height:
        explicit = length_px(st.height, 0, viewport=24, default=0) or 0
        # A percentage height has no meaningful base in auto-height flow.
        if str(st.height).strip().endswith("%"):
            explicit = 0
        border_h = max(natural_border_h, explicit)
        if explicit > natural_border_h:
            content_h = max(content_h, explicit - bor_t - bor_b - pad_t - pad_b)
    else:
        border_h = natural_border_h

    box.bx, box.by, box.bw, box.bh = border_x, border_y, border_w, border_h
    box.cx, box.cy, box.cw, box.ch = cx, cy, cw, content_h
    box.margin_top, box.margin_bottom = mt, mb
    return mt + border_h + mb


def _layout_flex(box: Box, cx: int, cy: int, cw: int, st: ComputedStyle) -> int:
    children = [child for child in box.children if child.style.display != "none"]
    if not children:
        return 0
    gap = max(0, min(st.gap, max(0, cw)))
    if len(children) > 1 and gap * (len(children) - 1) > cw:
        gap = cw // (len(children) - 1)
    if st.flex_direction == "column":
        cursor = cy
        for index, child in enumerate(children):
            cursor += layout_box(child, cx, cursor, cw)
            if index < len(children) - 1:
                cursor += gap
        return cursor - cy

    # Row flexbox: size items, distribute free space, then align cross-axis.
    count = len(children)
    avail = max(0, cw - gap * (count - 1))
    bases: list[int] = []
    grows: list[float] = []
    shrinks: list[float] = []
    floors: list[int] = []
    for child in children:
        cst = child.style
        margins = cst.margin_left + cst.margin_right
        if cst.width:
            base = (length_px(cst.width, cw, viewport=cw, default=0) or 0) + margins
        elif cst.flex_grow > 0:
            base = margins
        else:
            base = _content_max_width(child) + margins
        base = _apply_box_constraints(cst, max(0, base - margins), cw) + margins
        bases.append(max(margins, base))
        grows.append(max(0.0, cst.flex_grow))
        shrinks.append(max(0.0, cst.flex_shrink))
        floors.append(min(margins + 1, max(margins, base)))
    sizes = flex_sizes(
        avail, bases, grow=grows, shrink=shrinks, gap=0, min_sizes=floors
    )
    total = sum(sizes)
    leading, between = distribute_gaps(max(0, avail - total), count, st.justify)

    # First pass at y=0 to find natural heights.
    x_cursor = cx + leading
    mutable_x = x_cursor
    placed: list[tuple[Box, int, int]] = []
    for index, child in enumerate(children):
        width = sizes[index]
        height = layout_box(
            child, mutable_x, 0, width, forced_outer_width=width
        )
        placed.append((child, mutable_x, height))
        mutable_x += width + gap + between
    row_h = max((height for _child, _x, height in placed), default=0)

    # Second pass at real y with cross-axis alignment (and stretch).
    for index, (child, child_x, height) in enumerate(placed):
        width = sizes[index]
        cst = child.style
        align = cst.align_self or st.align_items
        margins_v = cst.margin_top + cst.margin_bottom
        border_h: int | None = None
        if align == "stretch" and not cst.height:
            target_border = max(1, row_h - margins_v)
            natural_border = max(1, height - margins_v)
            if target_border > natural_border:
                border_h = target_border
        if border_h is not None:
            layout_box(
                child,
                child_x,
                cy,
                width,
                forced_outer_width=width,
                forced_border_height=border_h,
            )
            # Stretch: the border box starts at the row top (margins collapse).
            delta = cy - child.by
            if delta:
                _shift_box(child, 0, delta)
        else:
            offset = align_offset(max(row_h, height), height, align)
            layout_box(
                child,
                child_x,
                cy + offset,
                width,
                forced_outer_width=width,
            )
    return max(row_h, 0)


def _shift_box(box: Box, dx: int, dy: int) -> None:
    box.bx += dx
    box.by += dy
    box.cx += dx
    box.cy += dy
    for child in box.children:
        _shift_box(child, dx, dy)
    for cell in getattr(box, "table_cells", []):
        _shift_box(cell, dx, dy)


def _layout_table(box: Box, cx: int, cy: int, cw: int) -> int:
    rows = box.table_rows
    if not rows:
        return 0
    ncols = max(1, max(sum(max(1, cell.colspan) for cell in row) for row in rows))
    desired = [2] * ncols
    floors = [1] * ncols
    for row in rows:
        col = 0
        for cell in row:
            span = max(1, cell.colspan)
            outer = _content_max_width(cell) + cell.style.margin_left + cell.style.margin_right
            each = max(1, (outer + span - 1) // span)
            for c in range(col, min(ncols, col + span)):
                desired[c] = max(desired[c], min(each, max(4, cw // max(1, ncols))))
                floors[c] = max(floors[c], 1)
            col += span
    if sum(desired) <= cw:
        widths = flex_sizes(
            cw, desired, grow=[float(max(1, d)) for d in desired], gap=0, min_sizes=floors
        )
    else:
        widths = flex_sizes(cw, desired, shrink=[1.0] * ncols, gap=0, min_sizes=floors)
    box.col_widths = widths
    grid_x: list[int] = []
    x = cx
    for width in widths:
        grid_x.append(x)
        x += width
    box.grid_x = grid_x

    cursor = cy
    box.row_tops = []
    box.row_heights = []
    box.table_cells = []  # type: ignore[attr-defined]
    for row in rows:
        box.row_tops.append(cursor)
        placements: list[tuple[Box, int, int, int]] = []
        col = 0
        for cell in row:
            span = max(1, cell.colspan)
            cell_x = grid_x[min(col, ncols - 1)]
            end_col = min(ncols, col + span)
            cell_w = grid_x[end_col - 1] + widths[end_col - 1] - cell_x if end_col > col else widths[-1]
            outer_h = layout_box(cell, cell_x, cursor, cell_w, forced_outer_width=cell_w)
            placements.append((cell, cell_x, cell_w, outer_h))
            col += span
        row_h = max(1, max((outer for _c, _x, _w, outer in placements), default=1))
        for cell, cell_x, cell_w, outer_h in placements:
            if not cell.style.height:
                margins_v = cell.style.margin_top + cell.style.margin_bottom
                natural_border = max(1, outer_h - margins_v)
                target_border = max(1, row_h - margins_v)
                if target_border > natural_border:
                    layout_box(
                        cell,
                        cell_x,
                        cursor,
                        cell_w,
                        forced_outer_width=cell_w,
                        forced_border_height=target_border,
                    )
            box.table_cells.append(cell)  # type: ignore[attr-defined]
        box.row_heights.append(row_h)
        cursor += row_h
    return cursor - cy


# ---------------------------------------------------------------------------
# Painting
# ---------------------------------------------------------------------------


def _border_glyphs(style: ComputedStyle) -> tuple[str, str, str, str, str, str]:
    kind = (style.border_style or "solid").lower()
    if kind == "double":
        return ("\u2554", "\u2557", "\u255a", "\u255d", "\u2550", "\u2551")
    if kind == "dashed":
        return ("\u250c", "\u2510", "\u2514", "\u2518", "\u2504", "\u2506")
    if kind == "dotted":
        return ("\u250c", "\u2510", "\u2514", "\u2518", "\u2508", "\u250a")
    if style.border_radius or kind == "rounded":
        return ("\u256d", "\u256e", "\u2570", "\u256f", "\u2500", "\u2502")
    if kind == "groove":
        return ("\u2554", "\u2557", "\u255a", "\u255d", "\u2550", "\u2551")
    return ("\u250c", "\u2510", "\u2514", "\u2518", "\u2500", "\u2502")


def _paint_border(box: Box, screen: Screen) -> None:
    st = box.style
    if box.bw < 2 or box.bh < 2:
        return
    if not (st.border_top or st.border_right or st.border_bottom or st.border_left):
        return
    tl, tr, bl, br, hz, vt = _border_glyphs(st)
    fg = st.border_color if st.border_color is not None else st.color
    bst = Style(fg=fg, bg=st.background)
    x0, y0, x1, y1 = box.bx, box.by, box.bx + box.bw - 1, box.by + box.bh - 1
    if st.border_top:
        screen.put(x0, y0, tl + hz * max(0, box.bw - 2) + tr, bst, box.bw)
    if st.border_bottom:
        screen.put(x0, y1, bl + hz * max(0, box.bw - 2) + br, bst, box.bw)
    side_start = y0 + (1 if st.border_top else 0)
    side_end = y1 if st.border_bottom else y1 + 1
    if st.border_left:
        for yy in range(side_start, side_end):
            screen.put(x0, yy, vt, bst)
    if st.border_right:
        for yy in range(side_start, side_end):
            screen.put(x1, yy, vt, bst)


def paint_box(box: Box, screen: Screen) -> None:
    st = box.style
    if st.display == "none":
        return
    if box.bw > 0 and box.bh > 0 and st.background is not None:
        screen.fill(
            box.bx,
            box.by,
            box.bw,
            box.bh,
            " ",
            Style(bg=st.background),
        )
    if box.kind == "inline":
        if not st.visibility:
            return
        base = st.terminal_style()
        align = st.text_align
        for row, line in enumerate(box.lines):
            if row >= max(0, box.ch):
                break
            line_width = sum(text_width(text) for text, _style in line)
            offset = align_offset(box.cw, line_width, align)
            x = box.cx + offset
            remaining = max(0, box.cw - offset)
            for text, style in line:
                if remaining <= 0:
                    break
                written = screen.put(x, box.cy + row, text, style, remaining)
                x += written
                remaining -= written
        return
    _paint_border(box, screen)
    if not st.visibility:
        return
    if box.kind == "table":
        for cell in getattr(box, "table_cells", []):
            paint_box(cell, screen)
        return
    for child in box.children:
        paint_box(child, screen)


# ---------------------------------------------------------------------------
# Public rendering entry points
# ---------------------------------------------------------------------------


def _doc_theme_vars(theme: Theme) -> dict[str, str]:
    bg = color_hex(theme.doc_bg) if theme.doc_bg is not None else "transparent"
    return {
        "--toren-accent": color_hex(theme.doc_accent),
        "--toren-fg": color_hex(theme.doc_fg),
        "--toren-muted": color_hex(theme.doc_muted),
        "--toren-bg": bg,
    }


def render_html(
    source: str,
    width: int = 80,
    height: int | None = None,
    *,
    theme: str | Theme = "amber",
    base_dir: str | None = None,
    extra_css: str = "",
    max_height: int = 2000,
    source_name: str = "",
) -> Document:
    """Render an HTML document (with inline/external CSS) to a cell Document.

    ``width`` is in terminal cells. When ``height`` is omitted the document
    grows to fit its content (capped by ``max_height``); pass an explicit
    ``height`` to clip or pad to a fixed viewport.
    """
    theme_obj = theme if isinstance(theme, Theme) else get_theme(theme)
    width = max(1, int(width))
    max_height = max(1, int(max_height))

    root = _normalise_document(parse_html(source or ""))
    html_node, body_node = root
    css, rules = _collect_css(html_node, base_dir, extra_css)

    root_style = ComputedStyle(
        display="block",
        color=theme_obj.doc_fg,
        background=theme_obj.doc_bg,
        custom=_doc_theme_vars(theme_obj),
    )
    computed: dict[int, ComputedStyle] = {}
    html_style = compute_style(html_node, root_style, rules, viewport=width)
    computed[id(html_node)] = html_style

    def walk(node: Node, parent_style: ComputedStyle) -> None:
        for child in node.children:
            if isinstance(child, Node):
                child_style = compute_style(child, parent_style, rules, viewport=width)
                computed[id(child)] = child_style
                walk(child, child_style)

    walk(html_node, html_style)

    builder = _TreeBuilder(computed, theme_obj, width)
    root_box = builder.build_root(html_node, root_style)
    total_h = layout_box(root_box, 0, 0, width)
    if height is None:
        doc_h = max(1, min(max_height, total_h))
    else:
        doc_h = max(1, int(height))

    screen = Screen(width, doc_h)
    paint_box(root_box, screen)
    title = _find_title(html_node)
    return Document(
        width=width,
        height=doc_h,
        cells=[list(row) for row in screen.cells],
        title=title,
        links=list(builder.links),
        source_name=source_name,
        theme=theme_obj.name,
    )


def render_html_text(source: str, width: int = 80, **kwargs: Any) -> str:
    """Convenience wrapper returning plain text (no ANSI styling)."""
    return render_html(source, width=width, **kwargs).to_text()


def render_html_ansi(source: str, width: int = 80, **kwargs: Any) -> str:
    """Render to an ANSI-styled string using Tessera's diff renderer."""
    from .screen import TesseraRenderer

    doc = render_html(source, width=width, **kwargs)
    screen = Screen(doc.width, doc.height)
    screen.cells = [list(row) for row in doc.cells]
    return TesseraRenderer().draw(screen)


__all__ = [
    "Node",
    "Document",
    "parse_html",
    "render_html",
    "render_html_text",
    "render_html_ansi",
    "wrap_inline",
]
