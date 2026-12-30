"""Tests for the MCP (Model Context Protocol) client and management tools."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TEST_SERVER = str(Path(__file__).resolve().parent / "mcp_test_server.py")


def load_toren():
    name = "toren_cli_for_mcp_tests"
    if name in sys.modules:
        return sys.modules[name]
    loader = importlib.machinery.SourceFileLoader(name, str(ROOT / "toren"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    loader.exec_module(module)
    return module


class _IsolatedConfig:
    def __init__(self, toren):
        self.toren = toren
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "config.json")
        self.old_path = toren.CONFIG_PATH

    def __enter__(self):
        self.toren.CONFIG_PATH = self.path
        return self

    def __exit__(self, *exc):
        self.toren.CONFIG_PATH = self.old_path
        self.tmp.cleanup()


class MCPClientTest(unittest.TestCase):
    def setUp(self):
        self.toren = load_toren()
        self.config = _IsolatedConfig(self.toren)
        self.config.__enter__()
        self.toren.mcp_client.close_all()

    def tearDown(self):
        self.toren.mcp_client.close_all()
        self.config.__exit__(None, None, None)

    def test_add_and_list_tools(self):
        srv = self.toren.mcp_client.add_server("test", sys.executable, (TEST_SERVER,))
        self.assertEqual(srv.initialized, True)
        names = [t["name"] for t in srv.tools]
        self.assertIn("add", names)
        self.assertIn("greet", names)
        schemas = self.toren.mcp_client.tool_schemas()
        self.assertTrue(any(s["name"].endswith("__add") for s in schemas))

    def test_call_tool(self):
        self.toren.mcp_client.add_server("test", sys.executable, (TEST_SERVER,))
        result = self.toren.mcp_client.call_tool("test", "add", {"a": 2, "b": 3})
        text = self.toren.toren_mcp.mcp_result_text(result)
        self.assertEqual(text, "5")
        result = self.toren.mcp_client.call_tool("test", "greet", {"name": "world"})
        self.assertEqual(self.toren.toren_mcp.mcp_result_text(result), "hello world")

    def test_remove_server(self):
        self.toren.mcp_client.add_server("test", sys.executable, (TEST_SERVER,))
        self.assertTrue(self.toren.mcp_client.remove_server("test"))
        self.assertFalse(self.toren.mcp_client.remove_server("test"))
        self.assertEqual(len(self.toren.mcp_client.list_servers()), 0)

    def test_handler_for(self):
        self.toren.mcp_client.add_server("test", sys.executable, (TEST_SERVER,))
        self.assertEqual(self.toren.mcp_client.handler_for("mcp_test__add"), ("test", "add"))
        self.assertEqual(self.toren.mcp_client.handler_for("mcp_test__greet"), ("test", "greet"))
        self.assertIsNone(self.toren.mcp_client.handler_for("mcp_test__missing"))

    def test_invalid_server_names_rejected(self):
        for name in ("", "   ", "bad name", "x" * 65, "../evil"):
            with self.assertRaises(self.toren.toren_mcp.MCPError):
                self.toren.mcp_client.add_server(name, sys.executable, (TEST_SERVER,))

    def test_oversized_mcp_message_rejected_without_hanging(self):
        server = self.toren.toren_mcp.MCPServer("huge", sys.executable, ("-c", (
            "import sys;"
            "sys.stdout.write('Content-Length: 999999999\\r\\n\\r\\n');"
            "sys.stdout.flush();"
            "import time; time.sleep(30)"
        )))
        server.start()
        try:
            self.assertFalse(server.initialized)
            self.assertIn("oversized", (server.error or "").lower())
        finally:
            server.close()


class ManagementToolTest(unittest.TestCase):
    def setUp(self):
        self.toren = load_toren()
        self.config = _IsolatedConfig(self.toren)
        self.config.__enter__()
        self.toren.mcp_client.close_all()
        self.seen = []

    def tearDown(self):
        self.toren.mcp_client.close_all()
        self.config.__exit__(None, None, None)

    def _run(self, name, args):
        allow_calls = []

        def allow(n, detail):
            allow_calls.append((n, detail))
            return True

        return self.toren._run_tool_impl(name, args, approval_fn=allow)

    def test_mcp_add_server(self):
        result = self._run("mcp_add_server", {
            "name": "test", "command": sys.executable, "args": [TEST_SERVER],
        })
        self.assertIn("Connected MCP server", result)
        self.assertEqual(len(self.toren.mcp_client.list_servers()), 1)
        srv = self.toren.mcp_client.get_server("test")
        self.assertEqual(len(srv.tools), 2)

    def test_mcp_list_servers(self):
        self.toren.mcp_client.add_server("test", sys.executable, (TEST_SERVER,))
        result = self._run("mcp_list_servers", {})
        self.assertIn("test", result)

    def test_mcp_list_tools(self):
        self.toren.mcp_client.add_server("test", sys.executable, (TEST_SERVER,))
        result = self._run("mcp_list_tools", {})
        self.assertIn("add", result)
        self.assertIn("greet", result)

    def test_mcp_call_tool_via_tool(self):
        self.toren.mcp_client.add_server("test", sys.executable, (TEST_SERVER,))
        result = self._run("mcp_call_tool", {
            "server": "test", "tool": "add", "args": {"a": 10, "b": 20},
        })
        self.assertEqual(result.strip(), "30")

    def test_mcp_tool_dispatch_by_safe_name(self):
        self.toren.mcp_client.add_server("test", sys.executable, (TEST_SERVER,))
        allow_calls = []

        def allow(n, detail):
            allow_calls.append((n, detail))
            return True

        result = self.toren._run_tool_impl("mcp_test__add", {"a": 7, "b": 8}, approval_fn=allow)
        self.assertEqual(result.strip(), "15")
        self.assertTrue(any(n == "mcp_test__add" for n, _ in allow_calls))

    def test_plugin_add_and_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            plug_dir = cwd / ".toren" / "plugins"
            plug_dir.mkdir(parents=True)
            plugin = plug_dir / "demo.py"
            plugin.write_text(
                "def register(api):\n"
                "    api.register_tool('demo_tool', 'a demo tool', {}, "
                "lambda args, ctx: 'demo-ok')\n",
                encoding="utf-8",
            )
            self.toren.STATE["cwd"] = str(cwd)
            result = self._run("plugin_add", {"path": str(plugin)})
            self.assertIn("Approved plugin", result)
            result = self._run("plugin_list", {})
            self.assertIn("demo_tool", result)

    def test_unknown_mcp_tool_rejected(self):
        result = self._run("mcp_test__nonexistent", {})
        self.assertIn("Unknown tool", result)


if __name__ == "__main__":
    unittest.main()
