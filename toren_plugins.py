"""Plugin loading for Toren.

Plugins are ordinary Python modules that define a ``register(api)`` function.
They may live in:

* the current working directory's ``.toren/plugins/*.py``
* ``~/.config/toren/plugins/*.py`` (override the root with ``TOREN_PLUGINS_DIR``)

Plugin API:
    api.register_tool(name, description, parameters, handler)
    api.register_command(name, description, handler)
    api.register_theme(theme)
    api.on(event, callback)
    api.log(message)

Tools and commands are merged into Toren at startup. Handlers run in-process
and receive the same (args, context) as built-in tools/commands. Plugins are
powerful local code; only load plugins you trust.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import traceback
from typing import Any, Callable

PLUGIN_TOOL_SCHEMAS: list[dict] = []
PLUGIN_TOOL_HANDLERS: dict[str, Callable] = {}
PLUGIN_COMMANDS: list[tuple[str, str, str, Callable]] = []
PLUGIN_COMMAND_HANDLERS: dict[str, Callable] = {}
PLUGIN_THEMES: list[Any] = []
PLUGIN_EVENT_HANDLERS: dict[str, list[Callable]] = {}
PLUGIN_ERRORS: list[str] = []
PLUGIN_LOADED: list[str] = []


class PluginAPI:
    def __init__(self, plugin_name: str) -> None:
        self.plugin_name = plugin_name

    def register_tool(self, name: str, description: str, parameters: dict | None = None, handler: Callable | None = None) -> None:
        if not name or not callable(handler):
            raise ValueError("register_tool requires a name and callable handler")
        schema = {
            "type": "function",
            "name": str(name),
            "description": str(description or ""),
            "parameters": parameters if isinstance(parameters, dict) else {"type": "object", "properties": {}},
        }
        TOOL = schema
        PLUGIN_TOOL_SCHEMAS.append(TOOL)
        PLUGIN_TOOL_HANDLERS[str(name)] = handler

    def register_command(self, name: str, description: str = "", handler: Callable | None = None) -> None:
        if not name or not callable(handler):
            raise ValueError("register_command requires a name and callable handler")
        command = "/" + str(name).lstrip("/")
        PLUGIN_COMMANDS.append((command, "", str(description or "")))
        PLUGIN_COMMAND_HANDLERS[command] = handler

    def register_theme(self, theme: Any) -> None:
        PLUGIN_THEMES.append(theme)

    def on(self, event: str, callback: Callable) -> None:
        if not callable(callback):
            return
        PLUGIN_EVENT_HANDLERS.setdefault(str(event), []).append(callback)

    def log(self, message: Any) -> None:
        print(f"[plugin {self.plugin_name}] {message}")


def plugin_dirs(cwd: str | None = None) -> list[str]:
    roots: list[str] = []
    configured = os.environ.get("TOREN_PLUGINS_DIR")
    if configured:
        roots.append(os.path.abspath(os.path.expanduser(configured)))
    else:
        roots.append(os.path.abspath(os.path.expanduser("~/.config/toren/plugins")))
    trust_project = str(os.environ.get("TOREN_TRUST_PROJECT_PLUGINS", "")).strip().lower() in ("1", "true", "yes", "on")
    if trust_project:
        if cwd:
            roots.append(os.path.join(os.path.abspath(cwd), ".toren", "plugins"))
        else:
            roots.append(os.path.join(os.getcwd(), ".toren", "plugins"))
    # De-duplicate while preserving order.
    seen = set()
    out = []
    for root in roots:
        if root not in seen:
            seen.add(root)
            out.append(root)
    return out


def discover_plugins(cwd: str | None = None) -> list[str]:
    out: list[str] = []
    for root in plugin_dirs(cwd):
        try:
            names = sorted(os.listdir(root))
        except OSError:
            continue
        for name in names:
            if name.endswith(".py") and not name.startswith("_"):
                out.append(os.path.join(root, name))
    return out


def load_plugins(cwd: str | None = None) -> dict:
    """Load all discovered plugins. Returns a summary dict."""
    global PLUGIN_TOOL_SCHEMAS, PLUGIN_TOOL_HANDLERS, PLUGIN_COMMANDS
    global PLUGIN_COMMAND_HANDLERS, PLUGIN_THEMES, PLUGIN_ERRORS, PLUGIN_LOADED
    # Reset so repeated loads do not duplicate registrations.
    PLUGIN_TOOL_SCHEMAS = []
    PLUGIN_TOOL_HANDLERS = {}
    PLUGIN_COMMANDS = []
    PLUGIN_COMMAND_HANDLERS = {}
    PLUGIN_THEMES = []
    PLUGIN_EVENT_HANDLERS.clear()
    PLUGIN_ERRORS = []
    PLUGIN_LOADED = []
    for path in discover_plugins(cwd):
        name = os.path.splitext(os.path.basename(path))[0]
        try:
            spec = importlib.util.spec_from_file_location(f"toren_plugin_{name}", path)
            if spec is None or spec.loader is None:
                raise RuntimeError("could not create module spec")
            module = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = module
            spec.loader.exec_module(module)
            register = getattr(module, "register", None)
            if not callable(register):
                raise RuntimeError("plugin must define register(api)")
            api = PluginAPI(name)
            register(api)
            PLUGIN_LOADED.append(name)
            # Apply themes registered by plugins.
            try:
                import tessera.theme as _theme_mod

                for theme in PLUGIN_THEMES:
                    _theme_mod.register_theme(theme)
            except Exception:
                pass
        except Exception as exc:
            PLUGIN_ERRORS.append(f"{name}: {type(exc).__name__}: {exc}")
            traceback.print_exc()
    return {
        "loaded": list(PLUGIN_LOADED),
        "errors": list(PLUGIN_ERRORS),
        "tools": [schema["name"] for schema in PLUGIN_TOOL_SCHEMAS],
        "commands": [entry[0] for entry in PLUGIN_COMMANDS],
    }


def all_tool_schemas() -> list[dict]:
    return list(PLUGIN_TOOL_SCHEMAS)


def plugin_tool_handler(name: str) -> Any:
    return PLUGIN_TOOL_HANDLERS.get(name)


def plugin_command_handler(name: str) -> Any:
    return PLUGIN_COMMAND_HANDLERS.get(name)


def plugin_summary() -> list[dict]:
    return [{"name": name, "tools": [], "commands": []} for name in PLUGIN_LOADED]


def emit_event(event: str, *args: Any, **kwargs: Any) -> None:
    for callback in list(PLUGIN_EVENT_HANDLERS.get(event, [])):
        try:
            callback(*args, **kwargs)
        except Exception:
            pass


__all__ = [
    "PluginAPI",
    "PLUGIN_TOOL_SCHEMAS",
    "PLUGIN_TOOL_HANDLERS",
    "PLUGIN_COMMANDS",
    "PLUGIN_COMMAND_HANDLERS",
    "PLUGIN_ERRORS",
    "PLUGIN_LOADED",
    "discover_plugins",
    "load_plugins",
    "all_tool_schemas",
    "plugin_tool_handler",
    "plugin_command_handler",
    "plugin_summary",
    "emit_event",
]
