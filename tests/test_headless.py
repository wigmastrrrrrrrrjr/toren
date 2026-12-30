"""Tests for the non-interactive --print / --json mode."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def load_toren():
    name = "toren_cli_for_headless_tests"
    if name in sys.modules:
        return sys.modules[name]
    loader = importlib.machinery.SourceFileLoader(name, str(ROOT / "toren"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    loader.exec_module(module)
    return module


class HeadlessTurnTest(unittest.TestCase):
    def setUp(self):
        self.toren = load_toren()
        self.toren.STATE["model"] = "test-model"
        self.toren.STATE["cwd"] = str(ROOT)
        self.toren.STATE["auto_yes"] = False

    def test_plain_print_emits_response(self):
        def fake_stream(base, payload, cancel_event=None):
            yield ("text", "hello ")
            yield ("text", "world")
            yield ("usage", 12)

        out = io.StringIO()
        with mock.patch.object(self.toren, "stream_turn", fake_stream), \
            mock.patch.object(self.toren, "save_session"), \
            redirect_stdout(out):
            code = self.toren._run_headless_turn("http://local", [], "hi", False)
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue(), "hello world\n")

    def test_json_print_emits_single_json_object(self):
        def fake_stream(base, payload, cancel_event=None):
            yield ("text", "done")
            yield ("usage", 9)

        out = io.StringIO()
        with mock.patch.object(self.toren, "stream_turn", fake_stream), \
            mock.patch.object(self.toren, "save_session"), \
            redirect_stdout(out):
            code = self.toren._run_headless_turn("http://local", [], "hi", True)
        self.assertEqual(code, 0)
        data = json.loads(out.getvalue())
        self.assertTrue(data["ok"])
        self.assertEqual(data["response"], "done")
        self.assertEqual(data["model"], "test-model")
        self.assertIsNone(data["error"])

    def test_json_headless_denies_tools_without_yes(self):
        calls = {"n": 0}

        def fake_stream(base, payload, cancel_event=None):
            calls["n"] += 1
            if calls["n"] == 1:
                yield (
                    "call",
                    {
                        "type": "function_call",
                        "id": "fc_1",
                        "call_id": "call_1",
                        "name": "shell",
                        "arguments": json.dumps({"command": "echo unsafe"}),
                    },
                )
            else:
                yield ("text", "finished")

        out = io.StringIO()
        with mock.patch.object(self.toren, "stream_turn", fake_stream), \
            mock.patch.object(self.toren, "save_session"), \
            redirect_stdout(out):
            code = self.toren._run_headless_turn("http://local", [], "run it", True)
        # A denied tool does not fail the turn, but the model gets told it was denied.
        self.assertEqual(code, 0)
        data = json.loads(out.getvalue())
        self.assertEqual(data["response"], "finished")
        names = [event.get("event") for event in data["events"]]
        self.assertIn("approval_denied", names)
        self.assertIn("tool_result", names)

    def test_json_headless_with_yes_runs_tool_approval(self):
        calls = {"n": 0}

        def fake_stream(base, payload, cancel_event=None):
            calls["n"] += 1
            if calls["n"] == 1:
                yield (
                    "call",
                    {
                        "type": "function_call",
                        "id": "fc_1",
                        "call_id": "call_1",
                        "name": "shell",
                        "arguments": json.dumps({"command": "printf ok"}),
                    },
                )
            else:
                yield ("text", "finished")

        self.toren.STATE["auto_yes"] = True
        out = io.StringIO()
        with mock.patch.object(self.toren, "stream_turn", fake_stream), \
            mock.patch.object(self.toren, "save_session"), \
            redirect_stdout(out):
            code = self.toren._run_headless_turn("http://local", [], "run it", True)
        self.assertEqual(code, 0)
        data = json.loads(out.getvalue())
        names = [event.get("event") for event in data["events"]]
        self.assertNotIn("approval_denied", names)
        self.assertIn("tool_result", names)


if __name__ == "__main__":
    unittest.main()
