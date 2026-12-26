#!/usr/bin/env python3
"""Tests for `toren update` and install.sh release handling.

All tests use temporary directories, fake release metadata, and loopback HTTP
servers. They never contact GitHub or modify a real Toren installation.
"""

from __future__ import annotations

import http.server
import io
import json
import os
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import toren_update  # noqa: E402

RUNTIME_FILES = (
    "toren",
    "core.py",
    "toren_app.py",
    "toren_account.py",
    "toren_auth.py",
    "toren_platform.py",
    "toren_telemetry.py",
    "toren_update.py",
    "toren_checkpoints.py",
    "toren_export.py",
    "toren_plugins.py",
    "toren_view.py",
    "puter-proxy",
    "toren_tui/__init__.py",
)
VERSION_RE = r"^toren \d+\.\d+\.\d+\s*$"


def build_archive(entries: dict[str, bytes], prefix: str = "toren/") -> bytes:
    """Create a tar.gz with regular files at *prefix* + name."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, data in entries.items():
            info = tarfile.TarInfo(prefix + name)
            info.size = len(data)
            info.mode = 0o755 if name in ("toren", "puter-proxy") else 0o644
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def runtime_entries() -> dict[str, bytes]:
    entries: dict[str, bytes] = {}
    for rel in RUNTIME_FILES:
        entries[rel] = (ROOT / rel).read_bytes()
    for source in sorted((ROOT / "tessera").glob("*.py")):
        entries["tessera/" + source.name] = source.read_bytes()
    return entries


def run_installed(bin_dir: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(bin_dir / "toren"), *args],
        cwd=str(bin_dir),
        capture_output=True,
        text=True,
        timeout=30,
    )


class ArchiveTest(unittest.TestCase):
    def test_extract_and_find_source(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            toren_update.extract_release(
                build_archive({"toren": b"#!/usr/bin/env python3\n"}),
                dest,
            )
            root = toren_update.find_source_root(dest)
            self.assertEqual(root, dest / "toren")
            self.assertTrue((root / "toren").is_file())

    def test_extract_rejects_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            with self.assertRaises(toren_update.UpdateError):
                toren_update.extract_release(
                    build_archive({"../escape": b"no"}, prefix="toren/"),
                    dest,
                )
            self.assertFalse((dest.parent / "escape").exists())

    def test_extract_rejects_absolute_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            with self.assertRaises(toren_update.UpdateError):
                toren_update.extract_release(
                    build_archive({"evil": b"no"}, prefix="/"),
                    dest,
                )

    def test_extract_rejects_symlink(self) -> None:
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
            info = tarfile.TarInfo("toren/link")
            info.type = tarfile.SYMTYPE
            info.linkname = "/etc/passwd"
            archive.addfile(info)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(toren_update.UpdateError):
                toren_update.extract_release(buffer.getvalue(), Path(tmp))

    def test_verify_source_reports_missing_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaisesRegex(toren_update.UpdateError, "missing toren"):
                toren_update.verify_source(root)


class ReleaseMetadataTest(unittest.TestCase):
    def test_fetch_release(self) -> None:
        payload = {
            "tag_name": "v1.2.3",
            "assets": [
                {"name": "other.zip", "browser_download_url": "https://example.test/other.zip"},
                {
                    "name": "toren.tar.gz",
                    "browser_download_url": "https://example.test/toren.tar.gz",
                },
            ],
        }

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                body = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args) -> None:
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_address[1]}/latest"
            tag, asset = toren_update.fetch_release(url)
            self.assertEqual(tag, "v1.2.3")
            self.assertEqual(asset, "https://example.test/toren.tar.gz")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_fetch_release_falls_back_to_release_redirect(self) -> None:
        error = toren_update.urllib.error.HTTPError(
            toren_update.RELEASES_API, 403, "rate limited", {}, None
        )
        response = mock.MagicMock()
        response.geturl.return_value = (
            "https://github.com/wigmastrrrrrrrrjr/toren/releases/tag/v1.4.4"
        )
        response.__enter__.return_value = response
        with mock.patch.object(
            toren_update.urllib.request, "urlopen", side_effect=[error, response]
        ) as urlopen:
            tag, asset = toren_update.fetch_release(timeout=5)
        self.assertEqual(tag, "v1.4.4")
        self.assertEqual(
            asset,
            "https://github.com/wigmastrrrrrrrrjr/toren/releases/latest/download/toren.tar.gz",
        )
        self.assertEqual(urlopen.call_count, 2)
        second = urlopen.call_args_list[1].args[0]
        self.assertEqual(second.full_url, "https://github.com/wigmastrrrrrrrrjr/toren/releases/latest")
        self.assertEqual(urlopen.call_args_list[1].kwargs.get("timeout"), 5)

    def test_fetch_release_requires_asset(self) -> None:
        payload = {"tag_name": "v1.0.0", "assets": []}
        response = mock.MagicMock()
        response.read.return_value = json.dumps(payload).encode("utf-8")
        response.__enter__.return_value = response
        with mock.patch.object(
            toren_update.urllib.request, "urlopen", return_value=response
        ):
            with self.assertRaisesRegex(toren_update.UpdateError, "does not include"):
                toren_update.fetch_release("https://example.test/latest")

    def test_default_bin_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            here = Path(tmp)
            fake_module = here / "toren_update.py"
            fake_module.write_text("", encoding="utf-8")
            with mock.patch.object(toren_update, "__file__", str(fake_module)):
                self.assertEqual(toren_update.default_bin_dir(), here.resolve())
                (here / ".git").mkdir()
                self.assertEqual(
                    toren_update.default_bin_dir(),
                    (Path.home() / ".local" / "bin").resolve(),
                )


class UpdateTest(unittest.TestCase):
    def test_update_installs_latest_release(self) -> None:
        archive = build_archive(runtime_entries())
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp) / "bin"
            output = io.StringIO()
            with mock.patch.object(
                toren_update,
                "fetch_release",
                return_value=("v9.9.9", "https://example.test/toren.tar.gz"),
            ), mock.patch.object(
                toren_update, "download_asset", return_value=archive
            ):
                rc = toren_update.update_toren("0.1.0", bin_dir=bin_dir, stream=output)
            self.assertEqual(rc, 0)
            text = output.getvalue()
            self.assertIn("Downloading Toren 9.9.9", text)
            self.assertIn(f"Updated Toren to 9.9.9 in {bin_dir}", text)
            self.assertTrue((bin_dir / "toren").is_file())
            self.assertTrue((bin_dir / "toren_update.py").is_file())
            self.assertTrue((bin_dir / "tessera" / "__init__.py").is_file())
            self.assertTrue((bin_dir / "toren_tui" / "__init__.py").is_file())
            self.assertEqual(stat.S_IMODE((bin_dir / "toren").stat().st_mode), 0o755)
            self.assertEqual(stat.S_IMODE((bin_dir / "puter-proxy").stat().st_mode), 0o755)
            self.assertEqual(stat.S_IMODE((bin_dir / "toren_app.py").stat().st_mode), 0o644)
            result = run_installed(bin_dir, "--version")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertRegex(result.stdout, VERSION_RE)

    def test_update_already_latest(self) -> None:
        output = io.StringIO()
        with mock.patch.object(
            toren_update,
            "fetch_release",
            return_value=("v0.1.0", "https://example.test/toren.tar.gz"),
        ), mock.patch.object(toren_update, "download_asset") as download:
            rc = toren_update.update_toren("0.1.0", bin_dir="/tmp/never-used", stream=output)
        self.assertEqual(rc, 0)
        self.assertIn("already the latest release", output.getvalue())
        download.assert_not_called()

    def test_update_force_reinstalls(self) -> None:
        archive = build_archive(runtime_entries())
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp) / "bin"
            output = io.StringIO()
            with mock.patch.object(
                toren_update,
                "fetch_release",
                return_value=("v0.1.0", "https://example.test/toren.tar.gz"),
            ), mock.patch.object(
                toren_update, "download_asset", return_value=archive
            ):
                rc = toren_update.update_toren(
                    "0.1.0", bin_dir=bin_dir, force=True, stream=output
                )
            self.assertEqual(rc, 0)
            self.assertIn("Updated Toren to 0.1.0", output.getvalue())

    def test_update_failure_prints_install_command(self) -> None:
        output = io.StringIO()
        with mock.patch.object(
            toren_update,
            "fetch_release",
            side_effect=toren_update.UpdateError("no network"),
        ):
            rc = toren_update.update_toren("0.1.0", bin_dir="/tmp/never-used", stream=output)
        self.assertEqual(rc, 1)
        text = output.getvalue()
        self.assertIn("Update failed: no network", text)
        self.assertIn(toren_update.INSTALL_COMMAND, text)

    def test_install_release_verifies_runtime_files(self) -> None:
        archive = build_archive({"toren": b"#!/usr/bin/env python3\n"})
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            toren_update, "download_asset", return_value=archive
        ):
            bin_dir = Path(tmp) / "bin"
            with self.assertRaisesRegex(toren_update.UpdateError, "missing core.py"):
                toren_update.install_release(
                    "https://example.test/toren.tar.gz", bin_dir=bin_dir
                )
            self.assertFalse(bin_dir.exists())

    def test_update_rejects_unsafe_archive(self) -> None:
        archive = build_archive({"../escape": b"no"}, prefix="toren/")
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp) / "bin"
            output = io.StringIO()
            with mock.patch.object(
                toren_update,
                "fetch_release",
                return_value=("v9.9.9", "https://example.test/toren.tar.gz"),
            ), mock.patch.object(
                toren_update, "download_asset", return_value=archive
            ):
                rc = toren_update.update_toren("0.1.0", bin_dir=bin_dir, stream=output)
            self.assertEqual(rc, 1)
            self.assertIn("Update failed", output.getvalue())
            self.assertFalse(bin_dir.exists())


class MissingRuntimeFilesTest(unittest.TestCase):
    def test_launcher_without_companion_files_reports_reinstall_steps(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            launcher = Path(tmp) / "toren"
            launcher.write_text(
                (ROOT / "toren").read_text(encoding="utf-8"), encoding="utf-8"
            )
            launcher.chmod(0o755)
            env = os.environ.copy()
            env.pop("PYTHONPATH", None)
            result = subprocess.run(
                [str(launcher), "--version"],
                cwd=tmp,
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn("missing runtime file", result.stderr)
            self.assertIn("toren_platform", result.stderr)
            self.assertIn("Reinstall the full release", result.stderr)
            self.assertIn("install.sh", result.stderr)
            self.assertNotIn("Traceback", result.stderr)


class InstallScriptTest(unittest.TestCase):
    def test_local_install_into_temp_bin(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp) / "bin"
            env = os.environ.copy()
            env["TOREN_BIN_DIR"] = str(bin_dir)
            result = subprocess.run(
                [str(ROOT / "install.sh")],
                cwd=str(ROOT),
                env=env,
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Installed toren ", result.stdout)
            self.assertTrue((bin_dir / "toren_update.py").is_file())
            version = run_installed(bin_dir, "--version")
            self.assertEqual(version.returncode, 0, version.stderr)
            self.assertRegex(version.stdout, VERSION_RE)

    def test_piped_install_downloads_latest_release(self) -> None:
        archive = build_archive(runtime_entries())
        requests: list[str] = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                requests.append(self.path)
                if self.path != "/toren.tar.gz":
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/gzip")
                self.send_header("Content-Length", str(len(archive)))
                self.end_headers()
                self.wfile.write(archive)

            def log_message(self, *args) -> None:
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                bin_dir = Path(tmp) / "bin"
                env = os.environ.copy()
                env["TOREN_BIN_DIR"] = str(bin_dir)
                base = f"http://127.0.0.1:{server.server_address[1]}"
                env["TOREN_RELEASE_URL"] = base + "/toren.tar.gz"
                script = (ROOT / "install.sh").read_text(encoding="utf-8")
                result = subprocess.run(
                    ["bash"],
                    input=script,
                    cwd=tmp,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=60,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("/toren.tar.gz", requests)
                self.assertIn("Downloading the latest Toren release", result.stdout)
                version = run_installed(bin_dir, "--version")
                self.assertEqual(version.returncode, 0, version.stderr)
                self.assertRegex(version.stdout, VERSION_RE)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_piped_install_rejects_unsafe_archive(self) -> None:
        self._assert_piped_install_rejects(
            build_archive({"../escape": b"no"}, prefix="toren/")
        )

    def test_piped_install_rejects_symlink_archive(self) -> None:
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
            info = tarfile.TarInfo("toren/link")
            info.type = tarfile.SYMTYPE
            info.linkname = "/etc/passwd"
            archive.addfile(info)
        self._assert_piped_install_rejects(buffer.getvalue())

    def _assert_piped_install_rejects(self, archive: bytes) -> None:
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.send_response(200)
                self.send_header("Content-Length", str(len(archive)))
                self.end_headers()
                self.wfile.write(archive)

            def log_message(self, *args) -> None:
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                bin_dir = Path(tmp) / "bin"
                env = os.environ.copy()
                env["TOREN_BIN_DIR"] = str(bin_dir)
                env["TOREN_RELEASE_URL"] = (
                    f"http://127.0.0.1:{server.server_address[1]}/toren.tar.gz"
                )
                script = (ROOT / "install.sh").read_text(encoding="utf-8")
                result = subprocess.run(
                    ["bash"],
                    input=script,
                    cwd=tmp,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=60,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("unsafe archive entry", result.stderr)
                self.assertFalse(bin_dir.exists())
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
