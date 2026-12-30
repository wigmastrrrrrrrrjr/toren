"""MCP (Model Context Protocol) client for Toren.

Connects to MCP servers over stdio using JSON-RPC 2.0 with Content-Length
framing (the same wire format as the Language Server Protocol). Each server's
tools are exposed as Toren tools so the model can call them.

Standard library only. No ``mcp`` Python package is required.

Security:
  - MCP servers run as child processes with the same permissions as Toren.
    Only add servers you trust.
  - Server configuration (command, args, env) is persisted in the Toren config
    file (mode 0600) under the ``mcp_servers`` key.
  - Tool calls go through the normal Toren approval prompt, so the user is
    asked before any MCP tool runs unless ``/yes`` or ``-y`` is active.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
from typing import Any

# JSON-RPC 2.0 error codes
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
SERVER_ERROR_START = -32099

TOREN_MCP_PROTOCOL_VERSION = "2024-11-05"
MAX_MCP_HEADER_BYTES = 64 * 1024
MAX_MCP_MESSAGE_BYTES = 8 * 1024 * 1024
_SERVER_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")


class MCPError(Exception):
    """Raised when an MCP request fails."""

    def __init__(self, code: int, message: str, data: Any = None) -> None:
        self.code = code
        self.message = message
        self.data = data
        super().__init__(f"MCP {code}: {message}")


class _Pending:
    """Holds the result of an in-flight JSON-RPC request."""

    def __init__(self) -> None:
        self.event = threading.Event()
        self.ok = False
        self.result: Any = None
        self.data: Any = None
        self.code: int | None = None
        self.message: str = "unknown error"


class MCPServer:
    """A single MCP server process speaking JSON-RPC 2.0 over stdio."""

    def __init__(
        self,
        name: str,
        command: str,
        args: tuple[str, ...] = (),
        env: dict[str, str] | None = None,
        cwd: str | None = None,
    ) -> None:
        self.name = name
        self.command = command
        self.args = list(args)
        self.env = dict(env or {})
        self.cwd = cwd
        self.proc: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()
        self._pending_lock = threading.Lock()
        self._next_id = 1
        self._pending: dict[int, _Pending] = {}
        self._reader: threading.Thread | None = None
        self._stderr_drain: threading.Thread | None = None
        self.initialized = False
        self.tools: list[dict[str, Any]] = []
        self.error: str | None = None

    # ------------------------------------------------------------------ start

    def start(self) -> None:
        env = dict(os.environ)
        env.update(self.env)
        try:
            self.proc = subprocess.Popen(
                [self.command, *self.args],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=self.cwd,
                env=env,
            )
        except OSError as exc:
            self.error = f"could not start MCP server {self.name!r}: {exc}"
            return
        if self.proc.stdin is None or self.proc.stdout is None:
            self.error = f"MCP server {self.name!r} has no stdio pipes"
            return
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()
        self._stderr_drain = threading.Thread(target=self._drain_stderr, daemon=True)
        self._stderr_drain.start()
        self._initialize()

    def _drain_stderr(self) -> None:
        try:
            assert self.proc is not None and self.proc.stderr is not None
            for line in self.proc.stderr:
                pass  # server logs are intentionally discarded
        except Exception:
            pass

    # ------------------------------------------------------------------ wire

    def _send_raw(self, message: dict[str, Any]) -> None:
        if self.proc is None or self.proc.stdin is None:
            raise MCPError(INTERNAL_ERROR, "MCP server is not running")
        data = json.dumps(message, ensure_ascii=False).encode("utf-8")
        header = f"Content-Length: {len(data)}\r\n\r\n".encode("ascii")
        with self._lock:
            self.proc.stdin.write(header + data)
            self.proc.stdin.flush()

    def _fail_pending(self, message: str) -> None:
        with self._pending_lock:
            pending = list(self._pending.values())
            self._pending.clear()
        for item in pending:
            if not item.event.is_set():
                item.ok = False
                item.code = INTERNAL_ERROR
                item.message = message
                item.event.set()

    def _read_loop(self) -> None:
        assert self.proc is not None and self.proc.stdout is not None
        buf = b""
        try:
            while True:
                chunk = self.proc.stdout.read1(4096) if hasattr(self.proc.stdout, "read1") else self.proc.stdout.read(4096)
                if not chunk:
                    break
                buf += chunk
                while True:
                    sep = buf.find(b"\r\n\r\n")
                    if sep < 0:
                        if len(buf) > MAX_MCP_HEADER_BYTES:
                            self.error = "MCP server sent an oversized header"
                            return
                        break
                    if sep > MAX_MCP_HEADER_BYTES:
                        self.error = "MCP server sent an oversized header"
                        return
                    head = buf[:sep]
                    length = None
                    for line in head.split(b"\r\n"):
                        name, found, value = line.partition(b":")
                        if found and name.strip().lower() == b"content-length":
                            try:
                                length = int(value.strip())
                            except ValueError:
                                length = None
                            break
                    if length is None or length < 0 or length > MAX_MCP_MESSAGE_BYTES:
                        self.error = "MCP server sent an invalid or oversized message"
                        return
                    total = sep + 4 + length
                    if len(buf) < total:
                        break
                    body = buf[sep + 4 : total]
                    buf = buf[total:]
                    try:
                        msg = json.loads(body.decode("utf-8"))
                    except (json.JSONDecodeError, UnicodeDecodeError):
                        continue
                    self._handle_message(msg)
        except (OSError, ValueError) as exc:
            self.error = f"MCP reader failed: {exc}"
        finally:
            self._fail_pending(self.error or "MCP server closed the connection")

    def _handle_message(self, msg: Any) -> None:
        if not isinstance(msg, dict):
            return
        msg_id = msg.get("id")
        if msg_id is not None and isinstance(msg_id, int) and not isinstance(msg_id, bool):
            with self._pending_lock:
                pending = self._pending.pop(msg_id, None)
            if pending is None:
                return
            if "error" in msg:
                err = msg.get("error") or {}
                if not isinstance(err, dict):
                    err = {}
                pending.ok = False
                code = err.get("code", INTERNAL_ERROR)
                pending.code = code if isinstance(code, int) else INTERNAL_ERROR
                pending.message = str(err.get("message", "unknown error"))
                pending.data = err.get("data")
            else:
                pending.ok = True
                pending.result = msg.get("result")
            pending.event.set()

    # -------------------------------------------------------------- request

    def _request(
        self, method: str, params: dict[str, Any] | None = None, timeout: int = 30
    ) -> Any:
        if self.proc is None or self.proc.stdin is None:
            raise MCPError(INTERNAL_ERROR, "MCP server is not running")
        with self._lock:
            rid = self._next_id
            self._next_id += 1
        pending = _Pending()
        with self._pending_lock:
            self._pending[rid] = pending
        try:
            self._send_raw(
                {"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}
            )
        except (OSError, ValueError) as exc:
            with self._pending_lock:
                self._pending.pop(rid, None)
            raise MCPError(INTERNAL_ERROR, f"failed to send MCP request: {exc}") from exc
        try:
            timeout = max(1, min(600, int(timeout)))
        except (TypeError, ValueError):
            timeout = 30
        if not pending.event.wait(timeout):
            with self._pending_lock:
                self._pending.pop(rid, None)
            raise MCPError(-1, f"MCP request timed out: {method}")
        with self._pending_lock:
            self._pending.pop(rid, None)
        if pending.ok:
            return pending.result
        raise MCPError(pending.code or INTERNAL_ERROR, pending.message, pending.data)

    # -------------------------------------------------------------- lifecycle

    def _initialize(self) -> None:
        try:
            result = self._request(
                "initialize",
                {
                    "protocolVersion": TOREN_MCP_PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "toren", "version": "2.1.0"},
                },
                timeout=30,
            )
        except MCPError as exc:
            self.error = str(exc)
            return
        # MCP requires an "initialized" notification after initialize.
        try:
            self._send_raw({"jsonrpc": "2.0", "method": "initialized", "params": {}})
        except Exception:
            pass
        self.initialized = True
        try:
            tools_result = self._request("tools/list", {}, timeout=30)
        except MCPError as exc:
            self.error = f"tools/list failed: {exc}"
            self.tools = []
            return
        if isinstance(tools_result, dict):
            self.tools = tools_result.get("tools") or []
        else:
            self.tools = []
        if not isinstance(self.tools, list):
            self.tools = []

    def call_tool(
        self, tool: str, args: dict[str, Any] | None, timeout: int = 60
    ) -> dict[str, Any]:
        return self._request(
            "tools/call", {"name": tool, "arguments": args or {}}, timeout=timeout
        )

    def close(self) -> None:
        self.initialized = False
        try:
            if self.proc is not None and self.proc.stdin is not None:
                self.proc.stdin.close()
        except Exception:
            pass
        try:
            if self.proc is not None:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    try:
                        self.proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        pass
        except Exception:
            pass
        for stream in (
            getattr(self.proc, "stdout", None),
            getattr(self.proc, "stderr", None),
        ):
            try:
                if stream is not None:
                    stream.close()
            except Exception:
                pass
        for thread in (self._reader, self._stderr_drain):
            try:
                if thread is not None and thread.is_alive():
                    thread.join(timeout=2)
            except Exception:
                pass
        self._fail_pending("MCP server closed")


# ----------------------------------------------------------------- client

_MCP_TOOLS_GEN = 0


def mcp_tools_gen() -> int:
    """Generation counter that changes whenever the MCP tool set changes."""
    return _MCP_TOOLS_GEN


class MCPClient:
    """Registry of MCP servers. Exposes their tools as Toren tool schemas."""

    def __init__(self) -> None:
        self.servers: dict[str, MCPServer] = {}
        self._name_map: dict[str, tuple[str, str]] = {}  # safe name -> (server, tool)

    # ------------------------------------------------------------- server mgmt

    def add_server(
        self,
        name: str,
        command: str,
        args: tuple[str, ...] = (),
        env: dict[str, str] | None = None,
        cwd: str | None = None,
    ) -> MCPServer:
        if not isinstance(name, str) or not name.strip():
            raise MCPError(INVALID_PARAMS, "server name is required")
        name = name.strip()
        if not _SERVER_NAME_RE.match(name):
            raise MCPError(
                INVALID_PARAMS,
                "server name must be 1-64 characters of letters, digits, '.', '_' or '-'",
            )
        if name in self.servers:
            raise MCPError(INVALID_PARAMS, f"MCP server already exists: {name}")
        if not isinstance(command, str) or not command.strip():
            raise MCPError(INVALID_PARAMS, "server command is required")
        clean_args: list[str] = []
        for item in args or ():
            if not isinstance(item, (str, int, float)) or isinstance(item, bool):
                raise MCPError(INVALID_PARAMS, "server args must be strings")
            clean_args.append(str(item))
        clean_env: dict[str, str] = {}
        if env is not None:
            if not isinstance(env, dict):
                raise MCPError(INVALID_PARAMS, "server env must be an object")
            for key, value in env.items():
                key_text = str(key)
                value_text = str(value)
                if not key_text or "=" in key_text or "\x00" in key_text or "\x00" in value_text:
                    raise MCPError(INVALID_PARAMS, "invalid environment variable for MCP server")
                clean_env[key_text] = value_text
        if cwd is not None and not isinstance(cwd, str):
            raise MCPError(INVALID_PARAMS, "server cwd must be a string")
        server = MCPServer(name, command, tuple(clean_args), clean_env, cwd)
        server.start()
        self.servers[name] = server
        self._rebuild_name_map()
        global _MCP_TOOLS_GEN
        _MCP_TOOLS_GEN += 1
        return server

    def remove_server(self, name: str) -> bool:
        server = self.servers.pop(name, None)
        if server is not None:
            server.close()
            self._rebuild_name_map()
            global _MCP_TOOLS_GEN
            _MCP_TOOLS_GEN += 1
            return True
        return False

    def list_servers(self) -> list[dict[str, Any]]:
        return [
            {
                "name": s.name,
                "command": s.command,
                "args": s.args,
                "cwd": s.cwd,
                "tool_count": len(s.tools),
                "initialized": s.initialized,
                "error": s.error,
            }
            for s in self.servers.values()
        ]

    def get_server(self, name: str) -> MCPServer | None:
        return self.servers.get(name)

    # ------------------------------------------------------------- tools

    @staticmethod
    def _safe_name(server: str, tool: str) -> str:
        safe_server = "".join(
            ch if (ch.isalnum() or ch == "_") else "_" for ch in server
        )
        safe_tool = "".join(
            ch if (ch.isalnum() or ch == "_") else "_" for ch in tool
        )
        safe = f"mcp_{safe_server}__{safe_tool}"
        if not safe or safe[0].isdigit():
            safe = "_" + safe
        return safe

    def _unique_tools(self) -> list[tuple[str, str, dict[str, Any], str]]:
        entries: list[tuple[str, str, dict[str, Any], str]] = []
        used: set[str] = set()
        for sname, server in self.servers.items():
            for tool in server.tools:
                if not isinstance(tool, dict):
                    continue
                tname = str(tool.get("name", ""))
                base = self._safe_name(sname, tname)
                safe = base
                suffix = 2
                while safe in used:
                    safe = f"{base}_{suffix}"
                    suffix += 1
                used.add(safe)
                entries.append((sname, tname, tool, safe))
        return entries

    def _rebuild_name_map(self) -> None:
        self._name_map = {}
        for sname, tname, _tool, safe in self._unique_tools():
            self._name_map[safe] = (sname, tname)

    def handler_for(self, safe_name: str) -> tuple[str, str] | None:
        return self._name_map.get(safe_name)

    def tool_schemas(self) -> list[dict[str, Any]]:
        self._rebuild_name_map()
        schemas: list[dict[str, Any]] = []
        for sname, tname, tool, safe in self._unique_tools():
            params = tool.get("inputSchema")
            if not isinstance(params, dict):
                params = {"type": "object", "properties": {}}
            params = dict(params)
            params.setdefault("type", "object")
            schemas.append(
                {
                    "type": "function",
                    "name": safe,
                    "description": str(tool.get("description") or "")
                    or f"MCP tool {tname!r} on server {sname!r}",
                    "parameters": params,
                }
            )
        return schemas

    def call_tool(
        self, server: str, tool: str, args: dict[str, Any] | None, timeout: int = 60
    ) -> dict[str, Any]:
        s = self.servers.get(server)
        if s is None:
            raise MCPError(INVALID_PARAMS, f"unknown MCP server: {server}")
        return s.call_tool(tool, args, timeout=timeout)

    def call_by_safe_name(
        self, safe_name: str, args: dict[str, Any] | None, timeout: int = 60
    ) -> dict[str, Any]:
        mapping = self.handler_for(safe_name)
        if mapping is None:
            raise MCPError(INVALID_PARAMS, f"unknown MCP tool: {safe_name}")
        server, tool = mapping
        return self.call_tool(server, tool, args, timeout=timeout)

    def close_all(self) -> None:
        for server in list(self.servers.values()):
            server.close()
        self.servers.clear()
        self._name_map.clear()
        global _MCP_TOOLS_GEN
        _MCP_TOOLS_GEN += 1


# Single shared client used by toren.
mcp_client = MCPClient()


def mcp_result_text(result: dict[str, Any]) -> str:
    """Extract readable text from an MCP tools/call result."""
    if not isinstance(result, dict):
        return str(result)
    content = result.get("content")
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(item.get("text", ""))
            else:
                parts.append(str(item))
        text = "\n".join(parts)
    else:
        text = str(result)
    if result.get("isError"):
        text = f"[MCP error] {text}"
    return text


__all__ = [
    "MCPError",
    "MCPServer",
    "MCPClient",
    "mcp_client",
    "mcp_result_text",
    "TOREN_MCP_PROTOCOL_VERSION",
]
