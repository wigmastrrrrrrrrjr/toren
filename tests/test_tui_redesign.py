"""Tests for the modern minimal Toren TUI layout."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import toren_app  # noqa: E402
from tessera import Screen, get_theme, resolve_theme_name  # noqa: E402


def load_toren():
    name = "toren_cli_for_tui_tests"
    if name in sys.modules:
        return sys.modules[name]
    loader = importlib.machinery.SourceFileLoader(name, str(ROOT / "toren"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    loader.exec_module(module)
    return module


def screen_text(screen: Screen) -> str:
    return "\n".join(
        "".join(cell.ch or " " for cell in row).rstrip() for row in screen.cells
    )


class ThemeDefaultTest(unittest.TestCase):
    def test_minimal_is_default_theme(self):
        self.assertEqual(get_theme().name, "minimal")
        self.assertEqual(resolve_theme_name(None), "minimal")
        self.assertEqual(resolve_theme_name("default"), "minimal")
        self.assertEqual(resolve_theme_name("modern"), "minimal")
        self.assertEqual(resolve_theme_name("amber"), "amber")


class TuiLayoutTest(unittest.TestCase):
    def setUp(self):
        self.toren = load_toren()
        self.tmp = tempfile.TemporaryDirectory()
        self.old_config = self.toren.CONFIG_PATH
        self.toren.CONFIG_PATH = os.path.join(self.tmp.name, "config.json")
        self.toren.STATE["cwd"] = "/home/user/projects/aurora"
        self.toren.STATE["model"] = "deepseek/deepseek-v4.1-flash-1214-free"
        self.toren.STATE["session"] = {"id": "sess123", "title": "Refactor parser"}
        self.toren.STATE["context"] = 82
        self.toren.STATE["quota"] = {}
        self.toren.STATE["show_thinking"] = True
        self.toren.STATE["auto_yes"] = False
        self.app = toren_app.TuiApp(
            self.toren, "http://localhost", ["model-a"], []
        )

    def tearDown(self):
        self.toren.CONFIG_PATH = self.old_config
        self.tmp.cleanup()

    def draw(self, cols=100, rows=32):
        screen = Screen(cols, rows)
        self.app.draw(screen)
        return screen, screen_text(screen)

    def test_default_welcome_is_clean_and_compact(self):
        self.assertEqual(self.app.state["theme"], "minimal")
        self.assertEqual(toren_app.ACCENT.fg, get_theme("minimal").accent)
        _screen, text = self.draw()
        self.assertIn("◆ toren", text.splitlines()[0])
        self.assertIn("Refactor parser", text.splitlines()[0])
        self.assertIn("What are we building?", text)
        self.assertIn("enter", text)
        self.assertIn("Ask Toren to do anything", text)
        self.assertNotIn("█", text)

    def test_transcript_uses_quiet_hierarchy_and_richer_tool_cards(self):
        self.app.entries = [
            toren_app.UserEntry("Fix the parser edge case in src/parser.py"),
            toren_app.AssistantEntry("I found the bug and fixed it."),
            toren_app.ToolEntry(
                "shell",
                "pytest -q",
                status="ok",
                result="passed · 12 tests",
                output="line 1\nline 2\nline 3\nline 4\nline 5",
                elapsed=1.2,
            ),
            toren_app.InfoEntry("saved session", "ok"),
        ]
        self.app.version += 1
        self.app._wrap_cache = None
        _screen, text = self.draw()
        self.assertIn("› Fix the parser edge case", text)
        self.assertIn("● toren", text)
        tool_lines = [line for line in text.splitlines() if "✓ shell" in line]
        self.assertTrue(tool_lines)
        self.assertIn("pytest -q", tool_lines[0])
        self.assertLess(tool_lines[0].index("pytest -q"), tool_lines[0].index("1.2s"))
        self.assertIn("2 more lines · click to expand", text)

    def test_header_shows_live_phase_and_context(self):
        self.app.running = True
        self.app.phase = "thinking"
        self.app.status = "thinking: reading parser.py"
        _screen, text = self.draw()
        header = text.splitlines()[0]
        self.assertIn("THINKING", header)
        self.assertIn("reading parser.py", header)
        self.assertIn("ctx 82% left", header)
        self.assertIn("deepseek-v4.1-flash-1214-free", header)

    def test_approval_diff_is_colored_and_panel_is_minimal(self):
        req = toren_app.ApprovalRequest(
            "shell",
            "diff --git a/x b/x\n--- a/x\n+++ b/x\n@@ -1,2 +1,2 @@\n-old\n+new",
        )
        self.app.overlay = {"kind": "approval", "req": req, "selected": 0}
        screen, text = self.draw(90, 28)
        self.assertIn("Approve tool", text)
        self.assertIn("Allow once", text)
        self.assertIn("+new", text)
        old_cells = [
            cell
            for row in screen.cells
            for cell in row
            if cell.ch in ("-", "o", "l", "d", "@")
        ]
        # Locate the actual -old / +new rows and verify semantic colors survive.
        for row in screen.cells:
            line = "".join(c.ch or " " for c in row)
            if "-old" in line:
                idx = line.index("-old")
                self.assertEqual(row[idx].style.fg, toren_app.ERROR.fg)
            if "+new" in line:
                idx = line.index("+new")
                self.assertEqual(row[idx].style.fg, toren_app.SUCCESS.fg)

    def test_session_picker_shows_model_cwd_and_message_count(self):
        session = {
            "id": "20261230-abcd",
            "title": "Parser refactor",
            "updated": self.toren.time.time(),
            "model": "deepseek/deepseek-v4.1-flash-1214-free",
            "cwd": "/home/user/projects/aurora",
            "history": [
                {"type": "message", "role": "user", "content": []},
                {"type": "message", "role": "assistant", "content": []},
                {"type": "function_call", "name": "shell", "arguments": "{}"},
            ],
        }
        with mock.patch.object(self.toren, "list_sessions", return_value=[session]):
            self.app.overlay = {
                "kind": "picker",
                "mode": "sessions",
                "query": "",
                "selected": 0,
                "top": 0,
                "confirm": None,
                "flash": "",
                "delete_mode": False,
            }
            _screen, text = self.draw(100, 28)
        self.assertIn("Sessions", text)
        self.assertIn("Parser refactor", text)
        self.assertIn("aurora", text)
        self.assertIn("2 msgs", text)
        self.assertIn("deepseek-v4.1-flash", text)


if __name__ == "__main__":
    unittest.main()
