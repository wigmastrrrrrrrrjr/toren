"""Backwards-compatibility shim for the old ``toren_tui`` package name.

The engine is now **Tessera TUI** (``tessera``). New code should import from
``tessera``; this package re-exports the same API and aliases its submodules.
"""

from __future__ import annotations

import importlib
import sys

import tessera as _tessera

for _name in ("style", "text", "screen", "input", "terminal"):
    sys.modules[f"{__name__}.{_name}"] = importlib.import_module(f"tessera.{_name}")

__all__ = list(_tessera.__all__)
globals().update({_name: getattr(_tessera, _name) for _name in __all__})
