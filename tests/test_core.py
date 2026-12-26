#!/usr/bin/env python3
"""Tests for the startup loading screen in core.py.

Tests use temporary cache files and in-memory callbacks. They never contact
GitHub or launch the TUI.
"""

from __future__ import annotations

import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import core  # noqa: E402


class VersionTest(unittest.TestCase):
    def test_version_comparison_handles_v_prefix_and_widths(self) -> None:
        self.assertTrue(core.is_newer_version("v1.5.0", "1.4.2"))
        self.assertTrue(core.is_newer_version("1.4.10", "1.4.2"))
        self.assertFalse(core.is_newer_version("1.4.2", "v1.4.2.0"))
        self.assertFalse(core.is_newer_version("1.4.1", "1.4.2"))

    def test_update_result_messages(self) -> None:
        newer = core.update_result("1.4.2", "1.4.3")
        self.assertEqual(newer["status"], "available")
        self.assertIn("Update 1.4.3 available", newer["detail"])
        current = core.update_result("1.4.2", "1.4.2")
        self.assertEqual(current["status"], "current")
        self.assertIn("up to date", current["detail"])


class UpdateCheckTest(unittest.TestCase):
    def test_successful_check_is_cached(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "update-check.json"
            calls: list[tuple[str, float]] = []

            def fetcher(url: str, timeout: float) -> tuple[str, str]:
                calls.append((url, timeout))
                return "v1.4.5", "https://example.invalid/toren.tar.gz"

            first = core.check_for_updates(
                "1.4.2", cache_path=cache, fetcher=fetcher, now=1000.0
            )
            self.assertEqual(first["status"], "available")
            self.assertEqual(first["latest"], "1.4.5")
            self.assertEqual(first["asset_url"], "https://example.invalid/toren.tar.gz")
            self.assertFalse(first["cached"])
            self.assertEqual(len(calls), 1)
            self.assertTrue(cache.is_file())

            second = core.check_for_updates(
                "1.4.2", cache_path=cache, fetcher=fetcher, now=1100.0
            )
            self.assertEqual(second["status"], "available")
            self.assertEqual(second["asset_url"], "https://example.invalid/toren.tar.gz")
            self.assertTrue(second["cached"])
            self.assertEqual(len(calls), 1)

            refreshed = core.check_for_updates(
                "1.4.2", cache_path=cache, fetcher=fetcher, now=999999.0
            )
            self.assertFalse(refreshed["cached"])
            self.assertEqual(len(calls), 2)

    def test_failure_is_not_fatal_and_is_cached_briefly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "update-check.json"
            calls = 0

            def fetcher(url: str, timeout: float) -> tuple[str, str]:
                nonlocal calls
                calls += 1
                raise OSError("offline")

            first = core.check_for_updates(
                "1.4.2", cache_path=cache, fetcher=fetcher, now=1000.0
            )
            self.assertEqual(first["status"], "error")
            self.assertIn("offline", first["error"])
            self.assertEqual(first["detail"], "Update check skipped")

            second = core.check_for_updates(
                "1.4.2", cache_path=cache, fetcher=fetcher, now=1010.0
            )
            self.assertEqual(second["status"], "error")
            self.assertTrue(second["cached"])
            self.assertEqual(calls, 1)

            third = core.check_for_updates(
                "1.4.2", cache_path=cache, fetcher=fetcher, now=2000.0
            )
            self.assertEqual(third["status"], "error")
            self.assertEqual(calls, 2)

    def test_skip_switch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "update-check.json"
            with mock.patch.dict(os.environ, {"TOREN_NO_UPDATE_CHECK": "1"}):
                result = core.check_for_updates(
                    "1.4.2",
                    cache_path=cache,
                    fetcher=lambda url, timeout: ("v9.9.9", ""),
                )
            self.assertEqual(result["status"], "skipped")
            self.assertFalse(cache.exists())


class AutoUpdateTest(unittest.TestCase):
    def test_check_and_update_installs_newer_release(self) -> None:
        calls: list[dict] = []

        def installer(info: dict) -> dict:
            calls.append(dict(info))
            return {"ok": True, "version": info["latest"], "target": "/tmp/fake-bin"}

        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(
            os.environ,
            {"TOREN_NO_AUTO_UPDATE": "", "TOREN_AUTO_UPDATE_ATTEMPTED": ""},
        ):
            result = core.check_and_update(
                "1.4.2",
                installer=installer,
                cache_path=Path(tmp) / "cache.json",
                fetcher=lambda url, timeout: (
                    "v1.4.5",
                    "https://example.invalid/toren.tar.gz",
                ),
            )
        self.assertEqual(result["status"], "updated")
        self.assertTrue(result["installed"])
        self.assertEqual(result["installed_version"], "1.4.5")
        self.assertEqual(result["target"], "/tmp/fake-bin")
        self.assertIn("Updated to 1.4.5", result["detail"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(
            calls[0]["asset_url"], "https://example.invalid/toren.tar.gz"
        )

    def test_auto_update_can_be_disabled(self) -> None:
        installer = mock.Mock()
        with mock.patch.dict(os.environ, {"TOREN_NO_AUTO_UPDATE": "1"}):
            result = core.auto_update_cli(
                "1.4.2",
                {"status": "available", "latest": "1.4.5"},
                installer=installer,
            )
        self.assertEqual(result["status"], "available")
        self.assertFalse(result.get("installed", False))
        installer.assert_not_called()

    def test_auto_update_ignores_current_and_older_versions(self) -> None:
        installer = mock.Mock()
        current = core.auto_update_cli(
            "1.4.2",
            {"status": "current", "latest": "1.4.2"},
            installer=installer,
        )
        older = core.auto_update_cli(
            "1.4.2",
            {"status": "available", "latest": "1.4.1"},
            installer=installer,
        )
        self.assertEqual(current["status"], "current")
        self.assertEqual(older["status"], "available")
        installer.assert_not_called()

    def test_auto_update_failure_is_reported_without_raising(self) -> None:
        def installer(info: dict) -> dict:
            raise RuntimeError("offline")

        result = core.auto_update_cli(
            "1.4.2",
            {"status": "available", "latest": "1.4.5"},
            installer=installer,
        )
        self.assertEqual(result["status"], "update_failed")
        self.assertFalse(result["installed"])
        self.assertEqual(result["error"], "offline")
        self.assertIn("Update 1.4.5 failed; continuing", result["detail"])

    def test_auto_update_loop_guard_suppresses_restart(self) -> None:
        installer = mock.Mock()
        with mock.patch.dict(
            os.environ, {"TOREN_AUTO_UPDATE_ATTEMPTED": "1.4.5"}
        ):
            result = core.auto_update_cli(
                "1.4.2",
                {"status": "available", "latest": "1.4.5"},
                installer=installer,
            )
        self.assertEqual(result["status"], "updated")
        self.assertTrue(result["installed"])
        self.assertTrue(result["restart_suppressed"])
        self.assertIn("Updated to 1.4.5", result["detail"])
        installer.assert_not_called()

    def test_default_auto_installer_uses_asset_url(self) -> None:
        import toren_update

        with mock.patch.object(
            toren_update, "install_release", return_value=Path("/tmp/fake-bin")
        ) as install:
            result = core._default_auto_installer(
                {
                    "latest": "v1.4.5",
                    "asset_url": "https://example.invalid/toren.tar.gz",
                }
            )
        self.assertTrue(result["ok"])
        self.assertEqual(result["version"], "1.4.5")
        self.assertEqual(result["target"], "/tmp/fake-bin")
        install.assert_called_once_with(
            "https://example.invalid/toren.tar.gz", timeout=30
        )

    def test_default_auto_installer_fetches_missing_asset_url(self) -> None:
        import toren_update

        with mock.patch.object(
            toren_update,
            "fetch_release",
            return_value=("v1.4.6", "https://example.invalid/new.tar.gz"),
        ) as fetch, mock.patch.object(
            toren_update, "install_release", return_value=Path("/tmp/fake-bin")
        ) as install:
            result = core._default_auto_installer({"latest": "v1.4.5"})
        self.assertTrue(result["ok"])
        self.assertEqual(result["version"], "1.4.6")
        fetch.assert_called_once_with(timeout=15)
        install.assert_called_once_with(
            "https://example.invalid/new.tar.gz", timeout=30
        )


class StartupTest(unittest.TestCase):
    def test_steps_run_in_required_order(self) -> None:
        events: list[str] = []
        interface = object()

        def check(version: str) -> dict:
            events.append("updates")
            return {"status": "current", "detail": "Toren 1.4.2 is up to date"}

        def load_ui() -> tuple[object, str]:
            events.append("ui")
            return "tui", "Tessera TUI"

        def start_engine() -> tuple[object, str]:
            events.append("engine")
            return ("base", ["model"], [], None), "Main engine ready"

        def start_interface(prepared: object) -> tuple[object, str]:
            events.append("interface")
            self.assertEqual(prepared[0], "base")
            return interface, "Interface ready"

        result = core.run_startup(
            "1.4.2",
            interactive=False,
            check_updates=check,
            load_ui=load_ui,
            start_engine=start_engine,
            start_interface=start_interface,
        )
        self.assertTrue(result.ok)
        self.assertEqual(events, ["updates", "ui", "engine", "interface"])
        self.assertIs(result.interface, interface)
        self.assertTrue(result.screen.closed)
        self.assertEqual(result.screen.states, ["done"] * 5)
        self.assertEqual(
            core.STEP_LABELS,
            (
                "Checking for updates",
                "Launching UI engine",
                "Starting main engine",
                "Starting interface",
                "Done loading",
            ),
        )

    def test_update_failure_still_starts_interface(self) -> None:
        def check(version: str) -> dict:
            raise RuntimeError("boom")

        result = core.run_startup(
            "1.4.2",
            interactive=False,
            check_updates=check,
            load_ui=lambda: (None, "Plain mode"),
            start_engine=lambda: None,
            start_interface=lambda engine: "ready",
        )
        self.assertTrue(result.ok)
        self.assertEqual(result.update["status"], "error")
        self.assertIn("boom", result.update["error"])
        self.assertEqual(result.interface, "ready")

    def test_engine_abort_preserves_output_for_replay(self) -> None:
        def start_engine() -> object:
            raise core.StartupAbort("startup aborted", output="Toren AI requires a free account.\n")

        result = core.run_startup(
            "1.4.2",
            interactive=False,
            check_updates=lambda version: {"status": "current"},
            load_ui=lambda: None,
            start_engine=start_engine,
            start_interface=lambda engine: None,
        )
        self.assertFalse(result.ok)
        self.assertEqual(result.failed_step, 2)
        self.assertIn("Toren AI requires a free account.", result.output)
        self.assertEqual(result.screen.states[2], "failed")
        self.assertTrue(result.screen.closed)

    def test_restart_after_update_exits_before_loading_ui(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            launcher = Path(tmp) / "toren"
            launcher.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
            called: list[str] = []

            def load_ui() -> None:
                called.append("ui")

            result = core.run_startup(
                "1.4.2",
                interactive=False,
                check_updates=lambda version: {
                    "status": "updated",
                    "installed": True,
                    "installed_version": "1.4.5",
                    "latest": "1.4.5",
                    "target": tmp,
                    "detail": "Updated to 1.4.5 (restart to use)",
                },
                load_ui=load_ui,
                restart_after_update=True,
            )
        self.assertTrue(result.ok)
        self.assertEqual(called, [])
        self.assertEqual(result.restart_launcher, str(Path(tmp) / "toren"))
        self.assertEqual(result.restart_version, "1.4.5")
        self.assertTrue(result.screen.closed)
        self.assertEqual(result.screen.states[0], "done")

    def test_interactive_screen_draws_all_steps_and_restores_terminal(self) -> None:
        stream = io.StringIO()
        screen = core.LoadingScreen("1.4.2", stream=stream, interactive=True, delay=0)
        with screen:
            for index in range(len(core.STEP_LABELS)):
                screen.step_start(index)
                screen.step_complete(index)
        output = stream.getvalue()
        for label in core.STEP_LABELS:
            self.assertIn(label, output)
        self.assertIn("\x1b[?1049h", output)
        self.assertIn("\x1b[?1049l", output)
        self.assertTrue(screen.closed)


if __name__ == "__main__":
    unittest.main()
