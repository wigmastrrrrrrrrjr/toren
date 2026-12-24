"""Tessera TUI — a small dependency-free terminal UI engine.

Layers:
  style.py    immutable SGR styles and colour compilation
  text.py     Unicode cell widths, truncation and wrapping
  screen.py   cell grid, primitives, and the Tessera diff renderer
  input.py    raw terminal key/mouse/paste decoding
  terminal.py terminal lifecycle and application event loop
"""

from .style import Style, sgr, DEFAULT_STYLE
from .text import char_width, text_width, truncate_cells, wrap_text, pad_cells
from .screen import Cell, Screen, TesseraRenderer, Renderer, Rect
from .input import KeyEvent, PasteEvent, MouseEvent, InputParser
from .terminal import Terminal, Application

__all__ = [
    "Style",
    "sgr",
    "DEFAULT_STYLE",
    "char_width",
    "text_width",
    "truncate_cells",
    "wrap_text",
    "pad_cells",
    "Cell",
    "Screen",
    "TesseraRenderer",
    "Renderer",
    "Rect",
    "KeyEvent",
    "PasteEvent",
    "MouseEvent",
    "InputParser",
    "Terminal",
    "Application",
]
