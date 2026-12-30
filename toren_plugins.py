"""Plugin loading for Toren.

Plugins are ordinary Python modules that define a ``register(api)`` function.
They may live in:

* the user plugin directory (``~/.config/toren/plugins/*.py``, or the directory
  named by ``TOREN_PLUGINS_DIR``)
* the project-local ``.toren/plugins/*.py`` directory

Plugins are arbitrary Python code and run with the same permissions as Toren.
User-directory plugins are trusted because the user installed them there.
Project-local plugins are NOT loaded automatically: each plugin must be
explicitly approved by the user, and the approval is tied to the resolved
absolute path and SHA-256 digest of the file. If the plugin file changes, the
old approval is invalid and the plugin must be approved again.

Plugin API:
    api.register_tool(name, description, parameters, handler)
    api.register_command(name, description, handler)
    api.register_theme(theme)
    api.on(event, callback)
    api.log(message)

Tools and commands are merged into Toren at startup. Handlers run in-process
and receive the same (args, context) as built-in tools/commands.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sys
import tempfile
import time
import traceback
from typing import Any, Callable

PLUGIN_TOOL_SCHEMAS: list[dict] = []
PLUGIN_TOOL_HANDLERS: dict[str, Callable] = {}
PLUGIN_COMMANDS: list[tuple[str, str, str]] = []
PLUGIN_COMMAND_HANDLERS: dict[str, Callable] = {}
PLUGIN_THEMES: list[Any] = []
PLUGIN_EVENT_HANDLERS: dict[str, list[Callable]] = {}
PLUGIN_ERRORS: list[str] = []
PLUGIN_LOADED: list[str] = []
PLUGIN_LOADED_FILES: dict[str, str] = {}
PLUGIN_PENDING: list[dict] = []

_PLUGIN_TOOLS_GEN = 0


def plugin_tools_gen() -> int:
    """Generation counter that changes whenever the plugin tool set changes."""
    return _PLUGIN_TOOLS_GEN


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
        PLUGIN_TOOL_SCHEMAS.append(schema)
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


def trust_store_path() -> str:
    configured = os.environ.get("TOREN_PLUGIN_TRUST_FILE")
    if configured:
        return os.path.abspath(os.path.expanduser(configured))
    return os.path.abspath(os.path.expanduser("~/.config/toren/plugin-trust.json"))


def _load_trust_store() -> dict:
    path = trust_store_path()
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    plugins = data.get("plugins") if isinstance(data, dict) else None
    if not isinstance(plugins, dict):
        return {}
    out: dict = {}
    for key, value in plugins.items():
        if not isinstance(key, str) or not isinstance(value, dict):
            continue
        digest = str(value.get("sha256") or "").strip().lower()
        if len(digest) != 64:
            continue
        out[key] = {
            "sha256": digest,
            "approved_at": value.get("approved_at") or "",
        }
    return out


def _save_trust_store(plugins: dict) -> bool:
    path = trust_store_path()
    parent = os.path.dirname(path)
    try:
        if parent:
            os.makedirs(parent, mode=0o700, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".plugin-trust.", dir=parent or ".")
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump({"version": 1, "plugins": plugins}, handle, indent=2, sort_keys=True)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, path)
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
        return True
    except OSError:
        return False


def plugin_sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(65536)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def project_plugins_dir(cwd: str | None = None) -> str:
    base = os.path.abspath(cwd or os.getcwd())
    return os.path.join(base, ".toren", "plugins")


def plugin_dirs(cwd: str | None = None) -> list[str]:
    roots: list[str] = []
    configured = os.environ.get("TOREN_PLUGINS_DIR")
    if configured:
        roots.append(os.path.abspath(os.path.expanduser(configured)))
    else:
        roots.append(os.path.abspath(os.path.expanduser("~/.config/toren/plugins")))
    roots.append(project_plugins_dir(cwd))
    seen = set()
    out = []
    for root in roots:
        if root not in seen:
            seen.add(root)
            out.append(root)
    return out


def _path_within(path: str, root: str) -> bool:
    try:
        return os.path.commonpath([os.path.realpath(root), os.path.realpath(path)]) == os.path.realpath(root)
    except ValueError:
        return False


def _is_project_plugin(path: str, cwd: str | None = None) -> bool:
    project_root = project_plugins_dir(cwd)
    candidate = os.path.abspath(path)
    try:
        if os.path.commonpath([os.path.abspath(project_root), candidate]) == os.path.abspath(project_root):
            return True
    except ValueError:
        pass
    return _path_within(candidate, project_root)


def plugin_trust_status(path: str, cwd: str | None = None) -> dict:
    resolved = os.path.realpath(path)
    name = os.path.splitext(os.path.basename(resolved))[0]
    info = {
        "name": name,
        "path": resolved,
        "source": os.path.abspath(path),
        "sha256": "",
        "trusted": False,
        "reason": "",
    }
    try:
        info["sha256"] = plugin_sha256(resolved)
    except OSError as exc:
        info["reason"] = f"cannot read plugin: {exc}"
        return info
    if not _is_project_plugin(path, cwd):
        info["trusted"] = True
        return info
    record = _load_trust_store().get(resolved)
    if record and record.get("sha256") == info["sha256"]:
        info["trusted"] = True
        return info
    if record:
        info["reason"] = "plugin contents changed since approval"
    else:
        info["reason"] = "project-local plugin requires explicit approval"
    return info


def approve_plugin(path: str, cwd: str | None = None) -> dict:
    resolved = os.path.realpath(os.path.abspath(os.path.expanduser(path)))
    if not os.path.isfile(resolved):
        raise FileNotFoundError(f"plugin file not found: {resolved}")
    digest = plugin_sha256(resolved)
    store = _load_trust_store()
    store[resolved] = {"sha256": digest, "approved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if not _save_trust_store(store):
        raise OSError(f"could not write plugin trust store: {trust_store_path()}")
    return {"name": os.path.splitext(os.path.basename(resolved))[0], "path": resolved, "sha256": digest}


def revoke_plugin(path: str) -> bool:
    resolved = os.path.realpath(os.path.abspath(os.path.expanduser(path)))
    store = _load_trust_store()
    removed = False
    for key in list(store):
        if key == resolved or os.path.realpath(key) == resolved:
            del store[key]
            removed = True
    if removed:
        _save_trust_store(store)
    return removed


def discover_plugins(cwd: str | None = None) -> list[str]:
    out: list[str] = []
    for root in plugin_dirs(cwd):
        try:
            names = sorted(os.listdir(root))
        except OSError:
            continue
        for name in names:
            if not name.endswith(".py") or name.startswith("_"):
                continue
            full = os.path.join(root, name)
            if not os.path.isfile(full):
                continue
            # Never follow a plugin symlink outside its plugin directory. A
            # repository could otherwise point .toren/plugins/x.py at another
            # file in the checkout and bypass project-plugin approval.
            if not _path_within(full, root):
                continue
            out.append(full)
    return out


def load_plugins(cwd: str | None = None, approve: Callable[[dict], bool] | None = None) -> dict:
    """Load discovered plugins. Returns a summary dict.

    Plugins in the project-local ``.toren/plugins`` directory are only loaded
    when their resolved path and current SHA-256 digest are present in the
    trust store. An optional *approve* callback can ask interactively; when it
    returns true the current digest is persisted.
    """
    global PLUGIN_TOOL_SCHEMAS, PLUGIN_TOOL_HANDLERS, PLUGIN_COMMANDS
    global PLUGIN_COMMAND_HANDLERS, PLUGIN_THEMES, PLUGIN_ERRORS, PLUGIN_LOADED
    global PLUGIN_LOADED_FILES, PLUGIN_PENDING, _PLUGIN_TOOLS_GEN
    PLUGIN_TOOL_SCHEMAS = []
    PLUGIN_TOOL_HANDLERS = {}
    PLUGIN_COMMANDS = []
    PLUGIN_COMMAND_HANDLERS = {}
    PLUGIN_THEMES = []
    PLUGIN_EVENT_HANDLERS.clear()
    PLUGIN_ERRORS = []
    PLUGIN_LOADED = []
    PLUGIN_LOADED_FILES = {}
    PLUGIN_PENDING = []
    _PLUGIN_TOOLS_GEN += 1
    for path in discover_plugins(cwd):
        name = os.path.splitext(os.path.basename(path))[0]
        if _is_project_plugin(path, cwd):
            status = plugin_trust_status(path, cwd)
            if not status["trusted"]:
                approved = False
                if approve is not None:
                    try:
                        approved = bool(approve(dict(status)))
                    except Exception:
                        approved = False
                if approved:
                    try:
                        approve_plugin(status["path"], cwd)
                        status = plugin_trust_status(path, cwd)
                    except Exception as exc:
                        PLUGIN_ERRORS.append(f"{name}: could not save approval: {exc}")
                        continue
                if not status["trusted"]:
                    PLUGIN_PENDING.append(status)
                    continue
        try:
            digest = plugin_sha256(path)[:10]
            module_name = f"toren_plugin_{name}_{digest}"
            spec = importlib.util.spec_from_file_location(module_name, path)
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
            PLUGIN_LOADED_FILES[name] = os.path.realpath(path)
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
        "pending": [dict(item) for item in PLUGIN_PENDING],
    }


def all_tool_schemas() -> list[dict]:
    return list(PLUGIN_TOOL_SCHEMAS)


def plugin_tool_handler(name: str) -> Any:
    return PLUGIN_TOOL_HANDLERS.get(name)


def plugin_command_handler(name: str) -> Any:
    return PLUGIN_COMMAND_HANDLERS.get(name)


def plugin_summary() -> list[dict]:
    out = []
    for name in PLUGIN_LOADED:
        out.append({"name": name, "path": PLUGIN_LOADED_FILES.get(name, ""), "tools": [], "commands": []})
    return out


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
    "PLUGIN_LOADED_FILES",
    "PLUGIN_PENDING",
    "approve_plugin",
    "revoke_plugin",
    "plugin_trust_status",
    "trust_store_path",
    "plugin_sha256",
    "project_plugins_dir",
    "discover_plugins",
    "load_plugins",
    "all_tool_schemas",
    "plugin_tool_handler",
    "plugin_command_handler",
    "plugin_summary",
    "emit_event",
]
