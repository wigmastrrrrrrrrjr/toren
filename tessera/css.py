"""CSS parsing, selector matching and the cascade for Tessera's HTML engine.

This module turns CSS stylesheets and inline ``style`` attributes into
:class:`ComputedStyle` objects attached to DOM nodes. It supports type,
class, id, attribute, descendant, child and sibling selectors, specificity,
``!important``, custom properties (``--x`` / ``var()``), common shorthands,
and ``@media`` blocks (screen rules are included, print rules are skipped).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Any

from .style import DEFAULT_STYLE, Style, color_hex, parse_color


# ---------------------------------------------------------------------------
# Small utilities
# ---------------------------------------------------------------------------


def split_top_level(text: str, separator: str = ",", *, maxsplit: int = -1) -> list[str]:
    """Split *text* on *separator* outside quotes, parentheses and brackets."""
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    quote = ""
    escapes = False
    for ch in text:
        if escapes:
            buf.append(ch)
            escapes = False
            continue
        if ch == "\\":
            buf.append(ch)
            escapes = True
            continue
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = ""
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.append(ch)
            continue
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth = max(0, depth - 1)
        if ch == separator and depth == 0:
            if maxsplit >= 0 and len(parts) >= maxsplit:
                buf.append(ch)
                continue
            parts.append("".join(buf))
            buf = []
            continue
        buf.append(ch)
    parts.append("".join(buf))
    return parts


def is_length_value(value: str) -> bool:
    text = value.strip().lower()
    if text in ("auto", "none", "inherit", "initial", "unset"):
        return True
    return bool(
        re.fullmatch(
            r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:px|em|rem|ch|%|vw|vh|vmin)?",
            text,
        )
    )


def length_px(value: object, base: int = 0, *, viewport: int = 80, default: int | None = None) -> int | None:
    """Resolve a CSS length into terminal cells.

    ``1px``, ``1em``, ``1rem`` and ``1ch`` each map to one cell. Percentages
    resolve against *base*; ``vw``/``vh``/``vmin`` resolve against *viewport*.
    """
    if value is None:
        return default
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return max(0, int(round(float(value))))
    text = str(value).strip().lower()
    if not text or text in ("auto", "none", "inherit", "initial", "unset"):
        return default
    match = re.fullmatch(r"([+-]?(?:\d+(?:\.\d+)?|\.\d+))([a-z%]*)", text)
    if not match:
        return default
    number = float(match.group(1))
    unit = match.group(2)
    if unit == "%":
        return max(0, int(round(number * base / 100.0)))
    if unit in ("vw", "vh", "vmin"):
        return max(0, int(round(number * viewport / 100.0)))
    return max(0, int(round(number)))


def _float(value: object, default: float = 0.0) -> float:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------
# Declarations and shorthand expansion
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class Declaration:
    prop: str
    value: str
    important: bool = False


def parse_declarations(text: str) -> list[Declaration]:
    """Parse a CSS declaration block into longhand declarations."""
    cleaned = re.sub(r"/\*.*?\*/", " ", text or "", flags=re.S)
    out: list[Declaration] = []
    for raw in split_top_level(cleaned, ";"):
        piece = raw.strip()
        if not piece or ":" not in piece:
            continue
        prop, _, value = piece.partition(":")
        prop = prop.strip().lower()
        value = value.strip()
        if not prop or not value:
            continue
        important = False
        match = re.search(r"!\s*important\s*$", value, flags=re.I)
        if match:
            important = True
            value = value[: match.start()].strip()
        if not value:
            continue
        if prop.startswith("--"):
            out.append(Declaration(prop, value, important))
            continue
        for expanded_prop, expanded_value in _expand(prop, value):
            out.append(Declaration(expanded_prop, expanded_value, important))
    return out


_BORDER_STYLES = {
    "solid", "dashed", "dotted", "double", "rounded", "groove", "ridge",
    "inset", "outset", "none", "hidden",
}
_BORDER_WIDTH_WORDS = {"thin": "1px", "medium": "1px", "thick": "2px"}


def _expand_box(prefix: str, value: str, *, allow_auto: bool = False) -> list[tuple[str, str]]:
    tokens = value.split()
    if not tokens:
        return []
    if len(tokens) == 1:
        top = right = bottom = left = tokens[0]
    elif len(tokens) == 2:
        top = bottom = tokens[0]
        right = left = tokens[1]
    elif len(tokens) == 3:
        top, right, bottom = tokens
        left = right
    else:
        top, right, bottom, left = tokens[:4]
    sides = (("top", top), ("right", right), ("bottom", bottom), ("left", left))
    result = []
    for side, token in sides:
        if token.lower() == "auto" and not allow_auto:
            token = "0"
        result.append((f"{prefix}-{side}", token))
    return result


def _expand_border_side(side: str, value: str) -> list[tuple[str, str]]:
    tokens = value.split()
    width = None
    style = None
    color_parts: list[str] = []
    for token in tokens:
        lower = token.lower()
        if lower in _BORDER_STYLES:
            style = lower
        elif lower in _BORDER_WIDTH_WORDS:
            width = _BORDER_WIDTH_WORDS[lower]
        elif is_length_value(lower) and not lower.startswith("rgb") and parse_color(token) is None:
            if width is None:
                width = token
            else:
                color_parts.append(token)
        elif lower == "none" or lower == "hidden":
            style = lower
        else:
            color_parts.append(token)
    result: list[tuple[str, str]] = []
    if width is not None:
        result.append((f"border-{side}-width", width))
    if style is not None:
        result.append((f"border-{side}-style", style))
        if style in ("none", "hidden") and width is None:
            result.append((f"border-{side}-width", "0"))
    if color_parts:
        result.append((f"border-{side}-color", " ".join(color_parts)))
    if not result:
        result.append((f"border-{side}-color", value))
    return result


def _expand(prop: str, value: str) -> list[tuple[str, str]]:
    if prop in ("margin", "padding"):
        return _expand_box(prop, value, allow_auto=(prop == "margin"))
    if prop == "border":
        result: list[tuple[str, str]] = []
        for side in ("top", "right", "bottom", "left"):
            result.extend(_expand_border_side(side, value))
        return result
    if prop in ("border-top", "border-right", "border-bottom", "border-left"):
        return _expand_border_side(prop.split("-", 1)[1], value)
    if prop == "border-color":
        tokens = value.split()
        color = tokens[0] if tokens else value
        return [(f"border-{side}-color", color) for side in ("top", "right", "bottom", "left")]
    if prop == "border-width":
        tokens = value.split() or ["1px"]
        while len(tokens) < 4:
            tokens.append(tokens[-1])
        return [(f"border-{side}-width", tokens[i]) for i, side in enumerate(("top", "right", "bottom", "left"))]
    if prop == "border-style":
        style = value.split()[0] if value.split() else "solid"
        return [(f"border-{side}-style", style) for side in ("top", "right", "bottom", "left")]
    if prop == "border-radius":
        return [("border-radius", value)]
    if prop == "background":
        tokens = value.split()
        color = None
        for token in reversed(tokens):
            if parse_color(token) is not None:
                color = token
                break
        if color is not None:
            return [("background-color", color)]
        if value.strip().lower() == "none":
            return [("background-color", "transparent")]
        return [("background-color", value)]
    if prop == "font":
        tokens = value.split()
        result = []
        for token in tokens:
            lower = token.lower()
            if lower in ("bold", "bolder") or (lower.isdigit() and int(lower) >= 600):
                result.append(("font-weight", "bold"))
            elif lower == "italic" or lower == "oblique":
                result.append(("font-style", "italic"))
            elif lower in ("normal", "400", "500"):
                continue
        return result or [("font-weight", "normal")]
    if prop == "flex":
        tokens = value.split()
        if not tokens:
            return []
        if tokens[0] == "none":
            return [("flex-grow", "0"), ("flex-shrink", "0")]
        if tokens[0] == "auto":
            return [("flex-grow", "1"), ("flex-shrink", "1")]
        try:
            grow = str(float(tokens[0]))
        except ValueError:
            return []
        result = [("flex-grow", grow)]
        if len(tokens) > 1:
            try:
                result.append(("flex-shrink", str(float(tokens[1]))))
            except ValueError:
                pass
        return result
    if prop == "gap":
        tokens = value.split()
        return [("gap", tokens[0] if tokens else "0")]
    if prop == "list-style":
        lower = value.strip().lower()
        if "none" in lower.split():
            return [("list-style", "none")]
        for name in ("square", "circle", "disc", "decimal", "lower-alpha", "upper-alpha"):
            if name in lower.split():
                return [("list-style", name)]
        return [("list-style", lower)]
    if prop == "overflow":
        return [("overflow", value.split()[0] if value.split() else "visible")]
    return [(prop, value)]


# ---------------------------------------------------------------------------
# Selector parsing and matching
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class AttrTest:
    name: str
    op: str = ""
    value: str = ""


@dataclass(slots=True)
class Compound:
    tag: str | None = None
    id: str | None = None
    classes: list[str] = field(default_factory=list)
    attrs: list[AttrTest] = field(default_factory=list)
    pseudos: list[tuple[str, str]] = field(default_factory=list)
    not_comp: "Compound | None" = None


@dataclass(slots=True)
class Selector:
    parts: list[Compound]
    combinators: list[str]
    specificity: tuple[int, int, int]
    text: str = ""


_INTERACTIVE_PSEUDOS = {
    "hover", "active", "focus", "focus-visible", "focus-within", "target",
    "checked", "disabled", "visited", "placeholder-shown", "invalid",
    "valid", "required", "optional", "read-only", "read-write",
}


def _parse_attr(content: str) -> AttrTest | None:
    content = content.strip()
    match = re.match(r"^([\w:-]+)\s*(?:([~|^$*]?=)\s*(.*))?$", content, flags=re.S)
    if not match:
        return None
    name = match.group(1).lower()
    op = match.group(2) or ""
    value = (match.group(3) or "").strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        value = value[1:-1]
    return AttrTest(name, op, value)


def _parse_compound(text: str) -> Compound | None:
    text = text.strip()
    if not text:
        return None
    comp = Compound()
    i = 0
    n = len(text)
    if text[0] == "*":
        comp.tag = "*"
        i = 1
    elif text[0].isalpha():
        j = i
        while j < n and (text[j].isalnum() or text[j] in "-_"):
            j += 1
        comp.tag = text[i:j].lower()
        i = j
    while i < n:
        ch = text[i]
        if ch == "#":
            j = i + 1
            while j < n and (text[j].isalnum() or text[j] in "-_"):
                j += 1
            if j == i + 1:
                return None
            comp.id = text[i + 1 : j]
            i = j
        elif ch == ".":
            j = i + 1
            while j < n and (text[j].isalnum() or text[j] in "-_"):
                j += 1
            if j == i + 1:
                return None
            comp.classes.append(text[i + 1 : j])
            i = j
        elif ch == "[":
            depth = 0
            j = i
            quote = ""
            while j < n:
                c = text[j]
                if quote:
                    if c == quote:
                        quote = ""
                elif c in ("'", '"'):
                    quote = c
                elif c == "[":
                    depth += 1
                elif c == "]":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            if j >= n:
                return None
            attr = _parse_attr(text[i + 1 : j])
            if attr is None:
                return None
            comp.attrs.append(attr)
            i = j + 1
        elif ch == ":":
            if i + 1 < n and text[i + 1] == ":":
                # Pseudo-elements (::before/::after) do not render in this engine.
                return None
            j = i + 1
            while j < n and (text[j].isalnum() or text[j] in "-_"):
                j += 1
            name = text[i + 1 : j].lower()
            arg = ""
            if j < n and text[j] == "(":
                depth = 0
                k = j
                while k < n:
                    if text[k] == "(":
                        depth += 1
                    elif text[k] == ")":
                        depth -= 1
                        if depth == 0:
                            break
                    k += 1
                if k >= n:
                    return None
                arg = text[j + 1 : k].strip()
                j = k + 1
            if not name:
                return None
            if name == "not":
                inner = _parse_compound(arg)
                if inner is None:
                    return None
                comp.not_comp = inner
            else:
                comp.pseudos.append((name, arg))
            i = j
        else:
            return None
    return comp


def parse_selector(text: str) -> Selector | None:
    raw = text.strip()
    if not raw:
        return None
    tokens: list[str] = []
    buf: list[str] = []
    depth = 0
    quote = ""
    for ch in raw:
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = ""
            continue
        if ch in ("'", '"') and depth > 0:
            quote = ch
            buf.append(ch)
            continue
        if ch in "([":
            depth += 1
            buf.append(ch)
            continue
        if ch in ")]":
            depth = max(0, depth - 1)
            buf.append(ch)
            continue
        if depth == 0 and ch in ">+~":
            if buf and "".join(buf).strip():
                tokens.append("".join(buf).strip())
            buf = []
            tokens.append(ch)
            continue
        if depth == 0 and ch.isspace():
            if buf and "".join(buf).strip():
                tokens.append("".join(buf).strip())
            buf = []
            continue
        buf.append(ch)
    if buf and "".join(buf).strip():
        tokens.append("".join(buf).strip())
    parts: list[Compound] = []
    combinators: list[str] = []
    pending: str | None = None
    for token in tokens:
        if token in (">", "+", "~"):
            pending = token
            continue
        comp = _parse_compound(token)
        if comp is None:
            return None
        if parts:
            combinators.append(pending or " ")
        parts.append(comp)
        pending = None
    if not parts:
        return None
    return Selector(parts, combinators, _specificity(parts), raw)


def _compound_specificity(comp: Compound) -> tuple[int, int, int]:
    ids = 1 if comp.id else 0
    classes = len(comp.classes) + len(comp.attrs)
    classes += sum(
        1
        for name, _arg in comp.pseudos
        if name not in ("root",)
    )
    if comp.not_comp is not None:
        inner = _compound_specificity(comp.not_comp)
        ids += inner[0]
        classes += inner[1]
        tags = inner[2]
    else:
        tags = 0
    if comp.tag and comp.tag != "*":
        tags += 1
    return (ids, classes, tags)


def _specificity(parts: list[Compound]) -> tuple[int, int, int]:
    ids = classes = tags = 0
    for part in parts:
        a, b, c = _compound_specificity(part)
        ids += a
        classes += b
        tags += c
    return (ids, classes, tags)


def parse_selector_group(text: str) -> list[Selector]:
    selectors: list[Selector] = []
    for piece in split_top_level(text, ","):
        selector = parse_selector(piece)
        if selector is not None:
            selectors.append(selector)
    return selectors


def _element_siblings(node: Any) -> list[Any]:
    parent = getattr(node, "parent", None)
    if parent is None:
        return [node]
    return [child for child in parent.children if not isinstance(child, str)]


def _nth_matches(arg: str, index: int) -> bool:
    """Check a 1-based *index* against an ``an+b`` expression or odd/even."""
    expr = arg.strip().lower().replace(" ", "")
    if expr == "odd":
        return index % 2 == 1
    if expr == "even":
        return index % 2 == 0
    match = re.fullmatch(r"([+-]?\d*)n([+-]\d+)?", expr)
    if match:
        a_text = match.group(1)
        a = 1 if a_text in ("", "+") else (-1 if a_text == "-" else int(a_text))
        b = int(match.group(2) or 0)
        if a == 0:
            return index == b
        diff = index - b
        return diff % a == 0 and diff // a >= 0
    try:
        return index == int(expr)
    except ValueError:
        return False


def _matches_compound(comp: Compound, node: Any) -> bool:
    tag = getattr(node, "tag", "")
    attrs = getattr(node, "attrs", {}) or {}
    if comp.tag and comp.tag != "*" and tag != comp.tag:
        return False
    if comp.id is not None and attrs.get("id") != comp.id:
        return False
    if comp.classes:
        classes = str(attrs.get("class") or "").split()
        if any(name not in classes for name in comp.classes):
            return False
    for test in comp.attrs:
        if test.name not in attrs:
            return False
        actual = str(attrs.get(test.name) or "")
        expected = test.value
        if test.op == "=" and actual != expected:
            return False
        if test.op == "~=" and expected not in actual.split():
            return False
        if test.op == "|=" and not (actual == expected or actual.startswith(expected + "-")):
            return False
        if test.op == "^=" and not (expected and actual.startswith(expected)):
            return False
        if test.op == "$=" and not (expected and actual.endswith(expected)):
            return False
        if test.op == "*=" and not (expected and expected in actual):
            return False
    for name, arg in comp.pseudos:
        if name == "root":
            parent = getattr(node, "parent", None)
            if tag != "html" or (parent is not None and getattr(parent, "tag", "") != "#document"):
                return False
        elif name == "first-child":
            siblings = _element_siblings(node)
            if not siblings or siblings[0] is not node:
                return False
        elif name == "last-child":
            siblings = _element_siblings(node)
            if not siblings or siblings[-1] is not node:
                return False
        elif name == "only-child":
            siblings = _element_siblings(node)
            if len(siblings) != 1:
                return False
        elif name == "empty":
            children = getattr(node, "children", [])
            if any(
                not isinstance(child, str)
                or (isinstance(child, str) and child.strip())
                for child in children
            ):
                return False
        elif name in ("nth-child", "nth-last-child"):
            siblings = _element_siblings(node)
            if node not in siblings:
                return False
            index = siblings.index(node) + 1
            if name == "nth-last-child":
                index = len(siblings) - index + 1
            if not _nth_matches(arg, index):
                return False
        elif name in ("link", "any-link"):
            if not (tag == "a" and attrs.get("href")):
                return False
        elif name in _INTERACTIVE_PSEUDOS:
            return False
        else:
            # Unknown pseudo-classes are ignored (treated as non-matching).
            return False
    if comp.not_comp is not None and _matches_compound(comp.not_comp, node):
        return False
    return True


def _previous_element(node: Any) -> Any | None:
    siblings = _element_siblings(node)
    if node not in siblings:
        return None
    index = siblings.index(node)
    return siblings[index - 1] if index > 0 else None


def matches_selector(selector: Selector, node: Any) -> bool:
    parts = selector.parts
    combinators = selector.combinators

    def match_at(part_index: int, current: Any) -> bool:
        if current is None or getattr(current, "tag", "") == "#document":
            return False
        if not _matches_compound(parts[part_index], current):
            return False
        if part_index == 0:
            return True
        combinator = combinators[part_index - 1]
        if combinator == ">":
            return match_at(part_index - 1, getattr(current, "parent", None))
        if combinator == " ":
            ancestor = getattr(current, "parent", None)
            while ancestor is not None and getattr(ancestor, "tag", "") != "#document":
                if match_at(part_index - 1, ancestor):
                    return True
                ancestor = getattr(ancestor, "parent", None)
            return False
        if combinator == "+":
            return match_at(part_index - 1, _previous_element(current))
        if combinator == "~":
            sibling = _previous_element(current)
            while sibling is not None:
                if match_at(part_index - 1, sibling):
                    return True
                sibling = _previous_element(sibling)
        return False

    return match_at(len(parts) - 1, node)


# ---------------------------------------------------------------------------
# Stylesheet parsing
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class Rule:
    selectors: list[Selector]
    declarations: list[Declaration]
    order: int
    origin: int = 1  # 0 = UA, 1 = author, 2 = inline


def _strip_at_blocks(css: str) -> str:
    """Keep screen/all @media blocks, drop print and unknown at-rules."""
    text = re.sub(r"/\*.*?\*/", " ", css or "", flags=re.S)
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        if text[i] == "@":
            j = i
            while j < n and text[j] not in "{;":
                j += 1
            prelude = text[i:j].strip().lower()
            if j < n and text[j] == ";":
                i = j + 1
                continue
            if j >= n:
                break
            # Find matching closing brace.
            depth = 0
            k = j
            while k < n:
                if text[k] == "{":
                    depth += 1
                elif text[k] == "}":
                    depth -= 1
                    if depth == 0:
                        break
                k += 1
            body = text[j + 1 : k]
            if prelude.startswith("@media") and "print" not in prelude:
                out.append(_strip_at_blocks(body))
            i = k + 1
            continue
        out.append(text[i])
        i += 1
    return "".join(out)


def parse_stylesheet(css: str, *, start_order: int = 0, origin: int = 1) -> tuple[list[Rule], int]:
    """Parse a stylesheet into rules. Returns ``(rules, next_order)``."""
    text = _strip_at_blocks(css or "")
    rules: list[Rule] = []
    order = start_order
    i = 0
    n = len(text)
    while i < n:
        brace = text.find("{", i)
        if brace == -1:
            break
        selector_text = text[i:brace].strip()
        # Find the matching closing brace, tolerating nested blocks.
        depth = 0
        j = brace
        while j < n:
            if text[j] == "{":
                depth += 1
            elif text[j] == "}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        if j >= n:
            break
        body = text[brace + 1 : j]
        if selector_text and not selector_text.startswith("@"):
            selectors = parse_selector_group(selector_text)
            declarations = parse_declarations(body)
            if selectors and declarations:
                rules.append(Rule(selectors, declarations, order, origin))
                order += 1
        i = j + 1
    return rules, order


# ---------------------------------------------------------------------------
# Computed style
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class ComputedStyle:
    display: str = "inline"
    color: Any = None
    background: Any = None
    bold: bool = False
    italic: bool = False
    dim: bool = False
    underline: bool = False
    strike: bool = False
    text_align: str = "left"
    white_space: str = "normal"
    text_transform: str = "none"
    visibility: bool = True
    width: str | None = None
    height: str | None = None
    min_width: str | None = None
    max_width: str | None = None
    min_height: str | None = None
    margin_top: int = 0
    margin_right: int = 0
    margin_bottom: int = 0
    margin_left: int = 0
    margin_auto_left: bool = False
    margin_auto_right: bool = False
    padding_top: int = 0
    padding_right: int = 0
    padding_bottom: int = 0
    padding_left: int = 0
    border_top: int = 0
    border_right: int = 0
    border_bottom: int = 0
    border_left: int = 0
    border_style: str = "solid"
    border_color: Any = None
    border_radius: bool = False
    flex_direction: str = "row"
    flex_grow: float = 0.0
    flex_shrink: float = 1.0
    justify: str = "start"
    align_items: str = "stretch"
    align_self: str | None = None
    gap: int = 0
    overflow: str = "visible"
    list_style: str = "disc"
    custom: dict[str, str] = field(default_factory=dict)

    def copy(self) -> "ComputedStyle":
        return replace(self, custom=dict(self.custom))

    def terminal_style(self) -> Style:
        return Style(
            fg=self.color,
            bg=self.background,
            bold=self.bold,
            dim=self.dim,
            italic=self.italic,
            underline=self.underline,
            strike=self.strike,
        )


_INHERITED = (
    "color", "bold", "italic", "dim", "underline", "strike", "text_align",
    "white_space", "text_transform", "visibility", "list_style",
)


_BLOCK_TAGS = {
    "html", "body", "div", "p", "section", "article", "header", "footer",
    "main", "nav", "aside", "figure", "figcaption", "form", "fieldset",
    "address", "details", "summary", "dl", "dt", "dd", "h1", "h2", "h3",
    "h4", "h5", "h6", "ul", "ol", "li", "pre", "blockquote", "table",
    "thead", "tbody", "tfoot", "tr", "td", "th", "caption", "hr", "center",
    "legend", "dialog", "menu", "dir", "output",
}
_HIDDEN_TAGS = {
    "head", "style", "script", "title", "meta", "link", "base", "template",
    "noscript", "param", "source", "track", "colgroup", "col",
}


def ua_declarations(tag: str, attrs: dict[str, str] | None = None) -> list[Declaration]:
    """Default browser-ish styles for the terminal."""
    attrs = attrs or {}
    decls: list[tuple[str, str]] = []
    if tag in _HIDDEN_TAGS:
        decls.append(("display", "none"))
    elif tag in _BLOCK_TAGS:
        decls.append(("display", "block"))
    elif tag in ("span", "a", "strong", "b", "em", "i", "u", "s", "del", "ins",
                 "code", "kbd", "samp", "small", "big", "mark", "sub", "sup",
                 "abbr", "cite", "q", "time", "var", "label", "font"):
        decls.append(("display", "inline"))
    if tag == "body":
        decls.extend([("margin-top", "1"), ("margin-right", "1"),
                      ("margin-bottom", "1"), ("margin-left", "1")])
    elif tag in ("ul", "ol"):
        decls.extend([
            ("margin-top", "0"), ("margin-bottom", "1"),
            ("padding-left", "2"),
        ])
        if tag == "ol":
            decls.append(("list-style", "decimal"))
        else:
            decls.append(("list-style", "disc"))
    elif tag == "li":
        decls.extend([("margin-top", "0"), ("margin-bottom", "0")])
    elif tag == "p":
        decls.extend([("margin-top", "0"), ("margin-bottom", "1")])
    elif tag in ("div", "section", "article", "header", "footer", "main",
                 "nav", "aside", "form", "fieldset", "figure", "figcaption",
                 "details", "summary", "address"):
        decls.extend([("margin-top", "0"), ("margin-bottom", "0")])
    elif tag == "h1":
        decls.extend([
            ("bold", ""), ("color", "var(--toren-accent)"),
            ("margin-top", "1"), ("margin-bottom", "1"),
            ("underline", ""),
        ])
    elif tag == "h2":
        decls.extend([
            ("bold", ""), ("color", "var(--toren-accent)"),
            ("margin-top", "1"), ("margin-bottom", "0"),
        ])
    elif tag in ("h3", "h4", "h5", "h6"):
        decls.extend([
            ("bold", ""), ("margin-top", "1"), ("margin-bottom", "0"),
        ])
    elif tag == "pre":
        decls.extend([("white-space", "pre"), ("margin-top", "0"),
                      ("margin-bottom", "1")])
    elif tag in ("code", "kbd", "samp", "tt"):
        decls.extend([("color", "var(--toren-accent)")])
    elif tag == "blockquote":
        decls.extend([
            ("margin-top", "0"), ("margin-bottom", "1"),
            ("padding-left", "2"), ("border-left", "1px solid var(--toren-muted)"),
            ("color", "var(--toren-muted)"),
        ])
    elif tag == "a":
        decls.extend([("underline", ""), ("color", "var(--toren-accent)")])
    elif tag in ("strong", "b"):
        decls.append(("bold", ""))
    elif tag in ("em", "i"):
        decls.append(("italic", ""))
    elif tag in ("u", "ins"):
        decls.append(("underline", ""))
    elif tag in ("s", "strike", "del"):
        decls.append(("strike", ""))
    elif tag == "mark":
        decls.extend([("background-color", "#ffff00"), ("color", "#000000")])
    elif tag == "hr":
        decls.extend([
            ("display", "block"), ("border-top", "1px solid var(--toren-muted)"),
            ("margin-top", "1"), ("margin-bottom", "1"),
        ])
    elif tag == "table":
        decls.extend([
            ("display", "table"), ("border-color", "var(--toren-muted)"),
            ("margin-bottom", "1"),
        ])
    elif tag in ("td", "th"):
        decls.extend([("display", "block"), ("padding-top", "0"),
                      ("padding-bottom", "0"), ("padding-left", "1"),
                      ("padding-right", "1")])
        if tag == "th":
            decls.extend([("bold", ""), ("text-align", "center")])
    elif tag == "button":
        decls.extend([("display", "inline-block"), ("bold", ""),
                      ("color", "var(--toren-accent)")])
    elif tag in ("input", "select", "textarea"):
        decls.extend([("display", "inline-block"), ("color", "var(--toren-muted)")])
    elif tag == "img":
        decls.extend([("display", "inline"), ("color", "var(--toren-muted)")])
    if "hidden" in attrs:
        decls.append(("display", "none"))
    result: list[Declaration] = []
    for prop, value in decls:
        if prop in ("bold", "italic", "underline", "strike"):
            result.append(Declaration(prop, "true"))
        else:
            for expanded_prop, expanded_value in _expand(prop, value):
                result.append(Declaration(expanded_prop, expanded_value))
    return result


_VAR_RE = re.compile(r"var\(\s*(--[\w-]+)\s*(?:,\s*([^()]*(?:\([^()]*\)[^()]*)*))?\)")


def resolve_vars(value: str, variables: dict[str, str], depth: int = 0) -> str:
    """Substitute ``var(--name[, fallback])`` references."""
    if "var(" not in value or depth > 12:
        return value

    def repl(match: re.Match[str]) -> str:
        name = match.group(1)
        fallback = match.group(2)
        if name in variables:
            return resolve_vars(variables[name], variables, depth + 1)
        if fallback is not None:
            return resolve_vars(fallback.strip(), variables, depth + 1)
        return ""

    previous = None
    current = value
    for _ in range(8):
        if current == previous:
            break
        previous = current
        current = _VAR_RE.sub(repl, current)
    return current


def _apply_longhand(
    style: ComputedStyle,
    prop: str,
    value: str,
    *,
    viewport: int,
) -> None:
    value = value.strip()
    lower = value.lower()
    if prop == "display":
        if lower == "list-item":
            style.display = "block"
        elif lower in ("table-row", "table-cell", "table-row-group", "inline-table"):
            style.display = "table" if lower == "inline-table" else "block"
        else:
            style.display = lower if lower in (
                "block", "inline", "inline-block", "flex", "none", "table"
            ) else "inline"
    elif prop == "color":
        color = parse_color(value)
        if color is not None or lower == "transparent":
            style.color = color
    elif prop in ("background-color", "background"):
        color = parse_color(value)
        if color is not None or lower == "transparent":
            style.background = color
    elif prop == "font-weight":
        if lower in ("bold", "bolder"):
            style.bold = True
        elif lower in ("normal", "lighter"):
            style.bold = False
        else:
            try:
                style.bold = int(float(lower)) >= 600
            except ValueError:
                pass
    elif prop == "font-style":
        if lower in ("italic", "oblique"):
            style.italic = True
        elif lower == "normal":
            style.italic = False
    elif prop == "text-decoration" or prop == "text-decoration-line":
        if "none" in lower.split():
            style.underline = False
            style.strike = False
        else:
            if "underline" in lower:
                style.underline = True
            if "line-through" in lower:
                style.strike = True
    elif prop == "text-align":
        if lower in ("left", "center", "right"):
            style.text_align = lower
        elif lower in ("justify", "start"):
            style.text_align = "left"
        elif lower == "end":
            style.text_align = "right"
    elif prop == "white-space":
        if lower in ("pre", "pre-wrap", "nowrap", "normal"):
            style.white_space = lower
        elif lower == "pre-line":
            style.white_space = "pre-wrap"
    elif prop == "text-transform":
        if lower in ("uppercase", "lowercase", "capitalize", "none"):
            style.text_transform = lower
    elif prop == "visibility":
        if lower in ("hidden", "collapse"):
            style.visibility = False
        elif lower == "visible":
            style.visibility = True
    elif prop in ("width", "height", "min-width", "max-width", "min-height"):
        if lower not in ("inherit", "initial", "unset"):
            setattr(style, prop.replace("-", "_"), lower)
    elif prop in ("margin-top", "margin-right", "margin-bottom", "margin-left"):
        if lower == "auto":
            side = prop.split("-", 1)[1]
            if side in ("left", "right"):
                setattr(style, f"margin_auto_{side}", True)
            setattr(style, f"margin_{side}", 0)
        else:
            resolved = length_px(value, viewport, viewport=viewport, default=0) or 0
            setattr(style, f"margin_{prop.split('-', 1)[1]}", max(0, resolved))
    elif prop in ("padding-top", "padding-right", "padding-bottom", "padding-left"):
        resolved = length_px(value, viewport, viewport=viewport, default=0) or 0
        setattr(style, f"padding_{prop.split('-', 1)[1]}", max(0, resolved))
    elif prop in ("border-top-width", "border-right-width", "border-bottom-width", "border-left-width"):
        if lower in _BORDER_WIDTH_WORDS:
            width = 1 if lower in ("thin", "medium") else 2
        else:
            width = length_px(value, viewport, viewport=viewport, default=1) or 0
        style_value = getattr(style, "border_style", "solid")
        side = prop.split("-")[1]
        setattr(style, f"border_{side}", max(0, width))
    elif prop == "border-style":
        if lower in _BORDER_STYLES:
            style.border_style = lower
            if lower in ("none", "hidden"):
                style.border_top = style.border_right = style.border_bottom = style.border_left = 0
    elif prop in ("border-top-style", "border-right-style", "border-bottom-style", "border-left-style"):
        if lower in _BORDER_STYLES:
            style.border_style = lower
    elif prop in ("border-color", "border-top-color", "border-right-color",
                  "border-bottom-color", "border-left-color"):
        color = parse_color(value)
        if color is not None or lower == "transparent":
            style.border_color = color
    elif prop == "border-radius":
        style.border_radius = lower not in ("0", "0px", "none")
    elif prop == "flex-direction":
        if lower.startswith("column"):
            style.flex_direction = "column"
        elif lower.startswith("row"):
            style.flex_direction = "row"
    elif prop == "flex-grow":
        style.flex_grow = max(0.0, _float(value, 0.0))
    elif prop == "flex-shrink":
        style.flex_shrink = max(0.0, _float(value, 1.0))
    elif prop == "justify-content":
        mapping = {
            "flex-start": "start", "start": "start", "left": "start",
            "center": "center",
            "flex-end": "end", "end": "end", "right": "end",
            "space-between": "space-between",
            "space-around": "space-around",
            "space-evenly": "space-evenly",
        }
        if lower in mapping:
            style.justify = mapping[lower]
    elif prop in ("align-items", "align-self"):
        mapping = {
            "flex-start": "start", "start": "start", "left": "start",
            "center": "center",
            "flex-end": "end", "end": "end", "right": "end",
            "stretch": "stretch", "baseline": "start",
        }
        if lower in mapping:
            if prop == "align-self":
                style.align_self = mapping[lower]
            else:
                style.align_items = mapping[lower]
    elif prop == "gap":
        style.gap = max(0, length_px(value, viewport, viewport=viewport, default=0) or 0)
    elif prop == "overflow":
        if lower in ("hidden", "clip", "auto", "scroll", "visible"):
            style.overflow = lower
    elif prop == "list-style":
        style.list_style = lower or "disc"


def compute_style(
    node: Any,
    parent_style: ComputedStyle,
    rules: list[Rule],
    *,
    viewport: int = 80,
) -> ComputedStyle:
    """Compute the style for *node* by cascading UA, author and inline rules."""
    tag = getattr(node, "tag", "")
    attrs = getattr(node, "attrs", {}) or {}
    style = ComputedStyle()
    for name in _INHERITED:
        setattr(style, name, getattr(parent_style, name))
    style.custom = dict(parent_style.custom)
    style.color = parent_style.color
    style.background = parent_style.background

    entries: list[tuple[int, int, tuple[int, int, int], int, Declaration]] = []
    order_base = 0
    for decl in ua_declarations(tag, attrs):
        entries.append((1 if decl.important else 0, 0, (0, 0, 0), order_base, decl))
        order_base += 1
    for rule in rules:
        best: tuple[int, int, int] | None = None
        for selector in rule.selectors:
            if matches_selector(selector, node):
                if best is None or selector.specificity > best:
                    best = selector.specificity
        if best is None:
            continue
        for decl in rule.declarations:
            entries.append((1 if decl.important else 0, rule.origin, best, rule.order, decl))
    inline_style = str(attrs.get("style") or "")
    if inline_style.strip():
        for index, decl in enumerate(parse_declarations(inline_style)):
            entries.append(
                (1 if decl.important else 0, 2, (1, 0, 0), 10_000_000 + index, decl)
            )
    entries.sort(key=lambda item: (item[0], item[1], item[2], item[3]))

    # Custom properties resolve first so var() references in the same rule or
    # element can see them regardless of declaration order.
    for _important, _origin, _spec, _order, decl in entries:
        if decl.prop.startswith("--"):
            style.custom[decl.prop] = resolve_vars(decl.value, style.custom)

    for _important, _origin, _spec, _order, decl in entries:
        prop = decl.prop
        if prop.startswith("--"):
            continue
        value = resolve_vars(decl.value, style.custom)
        if not value.strip():
            continue
        # Direct boolean-ish keyword properties emitted by UA defaults.
        if prop in ("bold", "italic", "underline", "strike"):
            setattr(style, prop, value.strip().lower() not in ("false", "0", "none"))
            continue
        _apply_longhand(style, prop, value, viewport=viewport)

    if style.border_color is None and (
        style.border_top or style.border_right or style.border_bottom or style.border_left
    ):
        style.border_color = style.color if style.color is not None else "#888888"
    return style


__all__ = [
    "Declaration",
    "Rule",
    "AttrTest",
    "Compound",
    "Selector",
    "ComputedStyle",
    "parse_declarations",
    "parse_selector",
    "parse_selector_group",
    "parse_stylesheet",
    "matches_selector",
    "compute_style",
    "ua_declarations",
    "resolve_vars",
    "length_px",
    "split_top_level",
]
