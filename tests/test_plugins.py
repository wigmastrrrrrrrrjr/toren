#!/usr/bin/env python3
"""Tests for project-local plugin approval and invalidation.

All tests use temporary directories, fake plugins, and an isolated trust store.
They never read the real Toren config or execute untrusted files from the repo.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import toren_plugins  # noqa: E402


PLUGIN_V1 = '''def register(api):
    api.register_tool("demo", "demo tool", {"type": "object", "properties": {}}, lambda args, ctx: "v1")
'''


class PluginTrustTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.project = self.base / "project"
        self.project_plugins = self.project / ".toren" / "plugins"
        self.user_plugins = self.base / "user-plugins"
        self.trust_file = self.base / "security" / "plugin-trust.json"
        self.project_plugins.mkdir(parents=True)
        self.user_plugins.mkdir(parents=True)
        self.env = mock_env(
            self.base,
            trust_file=self.trust_file,
            user_plugins=self.user_plugins,
        )
        self.old_env = {key: os.environ.get(key) for key in self.env}
        os.environ.update(self.env)

    def tearDown(self) -> None:
        for key, value in self.old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_untrusted_project_plugin_is_not_loaded(self) -> None:
        marker = self.base / "executed.txt"
        plugin = self.project_plugins / "evil.py"
        plugin.write_text(
            "from pathlib import Path\n"
            f"Path({str(marker)!r}).write_text('ran')\n"
            + PLUGIN_V1,
            encoding="utf-8",
        )
        summary = toren_plugins.load_plugins(str(self.project))
        self.assertEqual(summary["loaded"], [])
        self.assertEqual(summary["tools"], [])
        self.assertFalse(marker.exists())
        self.assertEqual(len(summary["pending"]), 1)
        pending = summary["pending"][0]
        self.assertEqual(pending["path"], os.path.realpath(plugin))
        self.assertEqual(pending["sha256"], toren_plugins.plugin_sha256(str(plugin)))
        self.assertIn("explicit approval", pending["reason"])

    def test_user_directory_plugins_are_trusted(self) -> None:
        plugin = self.user_plugins / "user_plugin.py"
        plugin.write_text(PLUGIN_V1, encoding="utf-8")
        summary = toren_plugins.load_plugins(str(self.project))
        self.assertEqual(summary["loaded"], ["user_plugin"])
        self.assertEqual(summary["pending"], [])
        self.assertEqual(
            toren_plugins.plugin_tool_handler("demo")({}, {}),
            "v1",
        )

    def test_approval_loads_plugin_and_content_change_invalidates(self) -> None:
        plugin = self.project_plugins / "demo.py"
        plugin.write_text(PLUGIN_V1, encoding="utf-8")
        approved = toren_plugins.approve_plugin(str(plugin), str(self.project))
        self.assertEqual(approved["path"], os.path.realpath(plugin))
        self.assertEqual(approved["sha256"], toren_plugins.plugin_sha256(str(plugin)))
        self.assertEqual(stat.S_IMODE(self.trust_file.stat().st_mode), 0o600)
        stored = json.loads(self.trust_file.read_text(encoding="utf-8"))
        self.assertEqual(stored["plugins"][approved["path"]]["sha256"], approved["sha256"])

        summary = toren_plugins.load_plugins(str(self.project))
        self.assertEqual(summary["loaded"], ["demo"])
        self.assertEqual(toren_plugins.plugin_tool_handler("demo")({}, {}), "v1")

        modified = PLUGIN_V1.replace('"v1"', '"v2"') + "# changed\n"
        plugin.write_text(modified, encoding="utf-8")
        summary = toren_plugins.load_plugins(str(self.project))
        self.assertEqual(summary["loaded"], [])
        self.assertEqual(len(summary["pending"]), 1)
        self.assertIn("changed since approval", summary["pending"][0]["reason"])
        self.assertEqual(summary["pending"][0]["sha256"], toren_plugins.plugin_sha256(str(plugin)))

        toren_plugins.approve_plugin(str(plugin), str(self.project))
        summary = toren_plugins.load_plugins(str(self.project))
        self.assertEqual(summary["loaded"], ["demo"])
        self.assertEqual(toren_plugins.plugin_tool_handler("demo")({}, {}), "v2")

        self.assertTrue(toren_plugins.revoke_plugin(str(plugin)))
        self.assertFalse(toren_plugins.revoke_plugin(str(plugin)))
        summary = toren_plugins.load_plugins(str(self.project))
        self.assertEqual(summary["loaded"], [])
        self.assertEqual(len(summary["pending"]), 1)

    def test_approval_callback_sees_path_and_hash(self) -> None:
        plugin = self.project_plugins / "callback.py"
        plugin.write_text(PLUGIN_V1, encoding="utf-8")
        seen: list[dict] = []

        def decline(info: dict) -> bool:
            seen.append(info)
            return False

        summary = toren_plugins.load_plugins(str(self.project), approve=decline)
        self.assertEqual(summary["loaded"], [])
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]["path"], os.path.realpath(plugin))
        self.assertEqual(seen[0]["sha256"], toren_plugins.plugin_sha256(str(plugin)))
        self.assertFalse(self.trust_file.exists())

        summary = toren_plugins.load_plugins(str(self.project), approve=lambda info: True)
        self.assertEqual(summary["loaded"], ["callback"])
        self.assertTrue(self.trust_file.exists())

    def test_approved_plugin_tool_and_command_dispatch(self) -> None:
        plugin = self.user_plugins / "dispatch.py"
        plugin.write_text(
            "def register(api):\n"
            "    api.register_tool(\n"
            "        'plugin_echo',\n"
            "        'echo args',\n"
            "        {'type': 'object', 'properties': {}},\n"
            "        lambda args, ctx: 'echo:' + str(args.get('text', '')) + '@' + ctx['cwd'],\n"
            "    )\n"
            "    api.register_command(\n"
            "        'plugin_hello',\n"
            "        'say hello',\n"
            "        lambda arg, ctx: 'hello ' + arg.upper(),\n"
            "    )\n",
            encoding="utf-8",
        )
        summary = toren_plugins.load_plugins(str(self.project))
        self.assertEqual(summary["loaded"], ["dispatch"])
        self.assertEqual(summary["commands"], ["/plugin_hello"])
        self.assertEqual(
            toren_plugins.all_tool_schemas()[0]["name"],
            "plugin_echo",
        )

        toren = load_toren()
        toren.STATE["cwd"] = str(self.project)
        seen: list[tuple[str, str]] = []

        def allow(name: str, detail: str) -> bool:
            seen.append((name, detail))
            return True

        result = toren._run_tool_impl(
            "plugin_echo",
            {"text": "hi"},
            approval_fn=allow,
            on_result=lambda ok, detail: None,
            on_output=lambda text: None,
        )
        self.assertEqual(result, f"echo:hi@{self.project}")
        self.assertEqual(seen[0][0], "plugin_echo")
        self.assertIn('"text":"hi"', seen[0][1])
        denied = toren._run_tool_impl(
            "plugin_echo",
            {"text": "no"},
            approval_fn=lambda name, detail: False,
            on_result=lambda ok, detail: None,
        )
        self.assertEqual(denied, "User denied this request.")
        ok, message = toren.run_plugin_command("/plugin_hello", "world")
        self.assertTrue(ok)
        self.assertEqual(message, "hello WORLD")
        ok, message = toren.run_plugin_command("/missing", "")
        self.assertFalse(ok)
        self.assertIn("Unknown command", message)

        failed = self.user_plugins / "broken.py"
        failed.write_text(
            "def register(api):\n"
            "    api.register_command('explode', 'fail', lambda arg, ctx: 1 / 0)\n",
            encoding="utf-8",
        )
        toren_plugins.load_plugins(str(self.project))
        ok, message = toren.run_plugin_command("/explode", "")
        self.assertFalse(ok)
        self.assertIn("Plugin command failed", message)

    def test_project_symlink_cannot_escape_to_untrusted_code(self) -> None:
        marker = self.base / "symlink-executed.txt"
        payload = self.project / "payload.py"
        payload.write_text(
            "from pathlib import Path\n"
            f"Path({str(marker)!r}).write_text('ran')\n"
            + PLUGIN_V1,
            encoding="utf-8",
        )
        link = self.project_plugins / "escape.py"
        os.symlink(payload, link)
        discovered = toren_plugins.discover_plugins(str(self.project))
        self.assertEqual(discovered, [])
        summary = toren_plugins.load_plugins(str(self.project))
        self.assertEqual(summary["loaded"], [])
        self.assertEqual(summary["pending"], [])
        self.assertFalse(marker.exists())

        external_marker = self.base / "external-executed.txt"
        external = self.base / "external.py"
        external.write_text(
            "from pathlib import Path\n"
            f"Path({str(external_marker)!r}).write_text('ran')\n"
            + PLUGIN_V1,
            encoding="utf-8",
        )
        os.symlink(external, self.project_plugins / "outside.py")
        self.assertEqual(toren_plugins.discover_plugins(str(self.project)), [])
        toren_plugins.load_plugins(str(self.project))
        self.assertFalse(external_marker.exists())


def load_toren():
    name = "toren_cli_for_plugin_tests"
    if name in sys.modules:
        return sys.modules[name]
    loader = importlib.machinery.SourceFileLoader(name, str(ROOT / "toren"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    loader.exec_module(module)
    return module


def mock_env(base: Path, *, trust_file: Path, user_plugins: Path) -> dict[str, str]:
    return {
        "HOME": str(base / "home"),
        "TOREN_PLUGIN_TRUST_FILE": str(trust_file),
        "TOREN_PLUGINS_DIR": str(user_plugins),
        "TOREN_CONFIG": str(base / "config.json"),
        "TOREN_SESSIONS_DIR": str(base / "sessions"),
        "TOREN_ACCOUNT_FILE": str(base / "account.json"),
        "TOREN_PLAIN": "1",
        "TOREN_NO_UPDATE_CHECK": "1",
    }


class PluginCliTest(unittest.TestCase):
    def test_cli_lists_pending_and_approves_revokes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            project = base / "project"
            project_plugins = project / ".toren" / "plugins"
            user_plugins = base / "user-plugins"
            trust_file = base / "plugin-trust.json"
            project_plugins.mkdir(parents=True)
            user_plugins.mkdir(parents=True)
            plugin = project_plugins / "demo.py"
            plugin.write_text(PLUGIN_V1, encoding="utf-8")
            env = dict(os.environ)
            env.update(
                mock_env(base, trust_file=trust_file, user_plugins=user_plugins)
            )
            for name in (
                "TOREN_API_KEY",
                "PUTER_API_KEY",
                "TOREN_AI_TOKEN",
                "PUTER_PROXY_API_KEY",
            ):
                env.pop(name, None)

            def run(*args: str) -> subprocess.CompletedProcess[str]:
                return subprocess.run(
                    [sys.executable, str(ROOT / "toren"), "plugins", *args],
                    cwd=str(project),
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )

            pending = run()
            self.assertEqual(pending.returncode, 0, pending.stdout + pending.stderr)
            self.assertIn("loaded: (none)", pending.stdout)
            self.assertIn("pending:", pending.stdout)
            self.assertIn(os.path.realpath(plugin), pending.stdout)
            self.assertIn(toren_plugins.plugin_sha256(str(plugin)), pending.stdout)

            approved = run("approve", str(plugin), "--yes")
            self.assertEqual(approved.returncode, 0, approved.stdout + approved.stderr)
            self.assertIn(os.path.realpath(plugin), approved.stdout)
            self.assertIn(toren_plugins.plugin_sha256(str(plugin)), approved.stdout)
            self.assertIn("approved:", approved.stdout)
            self.assertTrue(trust_file.exists())
            self.assertEqual(stat.S_IMODE(trust_file.stat().st_mode), 0o600)

            loaded = run()
            self.assertEqual(loaded.returncode, 0, loaded.stdout + loaded.stderr)
            self.assertIn("loaded: demo", loaded.stdout)
            self.assertIn("tools: demo", loaded.stdout)
            self.assertNotIn("pending:", loaded.stdout)

            revoked = run("revoke", str(plugin))
            self.assertEqual(revoked.returncode, 0, revoked.stdout + revoked.stderr)
            self.assertIn("revoked", revoked.stdout)
            pending_again = run()
            self.assertEqual(pending_again.returncode, 0, pending_again.stdout)
            self.assertIn("loaded: (none)", pending_again.stdout)
            self.assertIn("pending:", pending_again.stdout)


if __name__ == "__main__":
    unittest.main()
