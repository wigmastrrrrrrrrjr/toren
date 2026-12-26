"""Tessera TUI: a small dependency-free terminal UI engine.

Layers:
  style.py    immutable SGR styles, colour parsing and compilation
  text.py     Unicode cell widths, truncation and wrapping
  layout.py   constraints, flex sizing and alignment helpers
  screen.py   cell grid, primitives, and the Tessera diff renderer
  theme.py    named colour themes for apps, widgets and HTML documents
  widgets.py  reusable boxes, labels, buttons, lists, tabs and inputs
  input.py    raw terminal key/mouse/paste decoding
  terminal.py terminal lifecycle and application event loop
  css.py      CSS parser, selector matching and computed styles
  html.py     HTML + CSS layout and painting into a cell Document
"""

from .style import Style, sgr, DEFAULT_STYLE, parse_color, color_hex, NAMED_COLORS
from .text import char_width, text_width, truncate_cells, wrap_text, pad_cells
from .layout import Size, Constraints, flex_sizes, split_axis, align_offset, distribute_gaps
from .screen import Cell, Screen, TesseraRenderer, Renderer, Rect
from .theme import Theme, THEMES, get_theme, theme_names, register_theme, resolve_theme_name
from .widgets import (
    Badge,
    Button,
    Divider,
    FocusManager,
    HBox,
    Label,
    ListView,
    ProgressBar,
    Sparkline,
    Tabs,
    TextInput,
    VBox,
    Widget,
)
from .input import KeyEvent, PasteEvent, MouseEvent, InputParser
from .terminal import Terminal, Application
from .css import ComputedStyle, compute_style, parse_stylesheet
from .html import Document, Node, parse_html, render_html, render_html_text, render_html_ansi

__all__ = [
    "Style",
    "sgr",
    "DEFAULT_STYLE",
    "parse_color",
    "color_hex",
    "NAMED_COLORS",
    "char_width",
    "text_width",
    "truncate_cells",
    "wrap_text",
    "pad_cells",
    "Size",
    "Constraints",
    "flex_sizes",
    "split_axis",
    "align_offset",
    "distribute_gaps",
    "Cell",
    "Screen",
    "TesseraRenderer",
    "Renderer",
    "Rect",
    "Theme",
    "THEMES",
    "get_theme",
    "theme_names",
    "register_theme",
    "resolve_theme_name",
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
    "KeyEvent",
    "PasteEvent",
    "MouseEvent",
    "InputParser",
    "Terminal",
    "Application",
    "ComputedStyle",
    "compute_style",
    "parse_stylesheet",
    "Document",
    "Node",
    "parse_html",
    "render_html",
    "render_html_text",
    "render_html_ansi",
]
