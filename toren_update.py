#!/usr/bin/env python3
"""Download and install the latest Toren release from GitHub.

Used by `toren update`. Standard library only. The release archive is fetched
over HTTPS, checked for unsafe paths and links, extracted into a temporary
directory, and installed atomically into the target bin directory.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
from pathlib import Path, PurePosixPath
from typing import IO

REPO = "wigmastrrrrrrrrjr/toren"
RELEASES_API = f"https://api.github.com/repos/{REPO}/releases/latest"
ASSET_NAME = "toren.tar.gz"
INSTALL_COMMAND = (
    f"curl -fsSL https://github.com/{REPO}/releases/latest/download/install.sh | bash"
)
MAX_ASSET_BYTES = 16 * 1024 * 1024
MAX_EXTRACT_BYTES = 64 * 1024 * 1024
REQUIRED_FILES = (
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
    "tessera/__init__.py",
    "tessera/css.py",
    "tessera/html.py",
    "tessera/layout.py",
    "tessera/theme.py",
    "tessera/widgets.py",
    "toren_tui/__init__.py",
)
EXECUTABLES = {"toren", "puter-proxy"}


class UpdateError(Exception):
    """Raised when the release cannot be fetched or installed."""


def normalize_version(value: object) -> str:
    text = str(value or "").strip()
    if text[:1] in ("v", "V"):
        return text[1:]
    return text


def default_bin_dir() -> Path:
    """Return the install directory used when --bin-dir is not given.

    Installed copies update in place. A copy run from a git checkout updates
    the default install directory instead of overwriting the checkout.
    """
    here = Path(__file__).resolve().parent
    if (here / ".git").exists():
        return Path.home() / ".local" / "bin"
    return here


def _fetch_release_redirect(timeout: int = 20) -> tuple[str, str]:
    """Resolve the latest release tag from the github.com redirect.

    This avoids the unauthenticated GitHub API rate limit when checking for
    updates.
    """
    request = urllib.request.Request(
        f"https://github.com/{REPO}/releases/latest",
        headers={"User-Agent": "toren-update/1.0"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            final_url = str(response.geturl() or "")
    except urllib.error.HTTPError as exc:
        raise UpdateError(f"could not check GitHub releases (HTTP {exc.code})") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise UpdateError(f"could not check GitHub releases: {exc}") from exc
    marker = "/releases/tag/"
    if marker not in final_url:
        raise UpdateError("GitHub returned an invalid release redirect")
    tag = final_url.split(marker, 1)[1].split("?", 1)[0].strip("/")
    if not tag or "/" in tag:
        raise UpdateError("the latest release has no tag")
    asset_url = f"https://github.com/{REPO}/releases/latest/download/{ASSET_NAME}"
    return tag, asset_url


def fetch_release(api_url: str = RELEASES_API, timeout: int = 20) -> tuple[str, str]:
    """Return the latest release tag and its toren.tar.gz download URL."""
    request = urllib.request.Request(
        api_url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "toren-update/1.0",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read(1024 * 1024)
    except urllib.error.HTTPError as exc:
        if api_url == RELEASES_API and exc.code in (403, 429, 500, 502, 503, 504):
            try:
                return _fetch_release_redirect(timeout=timeout)
            except UpdateError:
                pass
        raise UpdateError(f"could not check GitHub releases (HTTP {exc.code})") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise UpdateError(f"could not check GitHub releases: {exc}") from exc
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UpdateError("GitHub returned an invalid release response") from exc
    if not isinstance(data, dict):
        raise UpdateError("GitHub returned an invalid release response")
    tag = str(data.get("tag_name") or "").strip()
    if not tag:
        raise UpdateError("the latest release has no tag")
    asset_url = ""
    assets = data.get("assets")
    if isinstance(assets, list):
        for asset in assets:
            if not isinstance(asset, dict) or asset.get("name") != ASSET_NAME:
                continue
            url = asset.get("browser_download_url")
            if isinstance(url, str) and url.startswith("https://"):
                asset_url = url
                break
    if not asset_url:
        raise UpdateError(f"the latest release does not include {ASSET_NAME}")
    return tag, asset_url


def download_asset(url: str, timeout: int = 30) -> bytes:
    """Download the release archive, keeping it within a size limit."""
    if not isinstance(url, str) or not url.startswith("https://"):
        raise UpdateError("release downloads must use HTTPS")
    request = urllib.request.Request(
        url, headers={"User-Agent": "toren-update/1.0"}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            chunks: list[bytes] = []
            total = 0
            while True:
                chunk = response.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_ASSET_BYTES:
                    raise UpdateError("the release archive is too large")
                chunks.append(chunk)
    except UpdateError:
        raise
    except urllib.error.HTTPError as exc:
        raise UpdateError(f"could not download the release (HTTP {exc.code})") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise UpdateError(f"could not download the release: {exc}") from exc
    return b"".join(chunks)


def extract_release(data: bytes, dest: Path) -> None:
    """Safely extract a release tar.gz into *dest*."""
    try:
        archive = tarfile.open(fileobj=io.BytesIO(data), mode="r:gz")
    except (tarfile.TarError, OSError) as exc:
        raise UpdateError("the release archive is not a valid tar.gz file") from exc
    with archive:
        members = archive.getmembers()
        if not members:
            raise UpdateError("the release archive is empty")
        total = 0
        for member in members:
            name = member.name
            while name.startswith("./"):
                name = name[2:]
            if not name or name.startswith("/") or "\\" in name:
                raise UpdateError("the release archive contains an unsafe path")
            parts = PurePosixPath(name).parts
            if any(part in ("", ".", "..") for part in parts):
                raise UpdateError("the release archive contains an unsafe path")
            if member.issym() or member.islnk() or member.isdev() or member.isfifo():
                raise UpdateError("the release archive contains an unsupported entry")
            if not (member.isfile() or member.isdir()):
                raise UpdateError("the release archive contains an unsupported entry")
            total += max(0, member.size)
            if total > MAX_EXTRACT_BYTES:
                raise UpdateError("the release archive expands to too much data")
            target = dest.joinpath(*parts)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            source = archive.extractfile(member)
            if source is None:
                raise UpdateError("could not read the release archive")
            with source, open(target, "wb") as handle:
                shutil.copyfileobj(source, handle)


def find_source_root(extracted: Path) -> Path:
    """Locate the directory containing the runtime files in an extracted archive."""
    if (extracted / "toren").is_file():
        return extracted
    nested = extracted / "toren"
    if (nested / "toren").is_file():
        return nested
    raise UpdateError("the release archive does not contain toren")


def verify_source(root: Path) -> None:
    for rel in REQUIRED_FILES:
        if not (root / rel).is_file():
            raise UpdateError(f"the release archive is missing {rel}")
    if not list((root / "tessera").glob("*.py")):
        raise UpdateError("the release archive is missing tessera modules")


def _atomic_install(source: Path, target: Path, mode: int) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", dir=str(target.parent))
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as out, open(source, "rb") as src:
            shutil.copyfileobj(src, out)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp_name, target)
        try:
            os.chmod(target, mode)
        except OSError:
            pass
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def install_tree(root: Path, bin_dir: Path) -> None:
    """Install runtime files from *root* into *bin_dir*."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    files = [
        root / "toren",
        root / "core.py",
        root / "toren_app.py",
        root / "toren_account.py",
        root / "toren_auth.py",
        root / "toren_platform.py",
        root / "toren_telemetry.py",
        root / "toren_update.py",
        root / "toren_checkpoints.py",
        root / "toren_export.py",
        root / "toren_plugins.py",
        root / "toren_view.py",
        root / "puter-proxy",
        root / "toren_tui" / "__init__.py",
    ]
    files.extend(sorted((root / "tessera").glob("*.py")))
    for source in files:
        rel = source.relative_to(root).as_posix()
        mode = 0o755 if rel in EXECUTABLES else 0o644
        _atomic_install(source, bin_dir / rel, mode)


def install_release(
    asset_url: str,
    bin_dir: str | os.PathLike[str] | None = None,
    *,
    timeout: int = 30,
) -> Path:
    """Download, verify, and install a release archive.

    Returns the directory the runtime files were installed into. Raises
    UpdateError when the archive cannot be downloaded, validated, or installed.
    """
    target = Path(bin_dir or default_bin_dir()).expanduser()
    data = download_asset(asset_url, timeout=timeout)
    with tempfile.TemporaryDirectory(prefix="toren-update-") as tmp:
        tmp_path = Path(tmp)
        extract_release(data, tmp_path)
        root = find_source_root(tmp_path)
        verify_source(root)
        try:
            install_tree(root, target)
        except OSError as exc:
            raise UpdateError(f"could not install into {target}: {exc}") from exc
    return target


def update_toren(
    current_version: str,
    bin_dir: str | os.PathLike[str] | None = None,
    *,
    force: bool = False,
    api_url: str = RELEASES_API,
    stream: IO[str] | None = None,
) -> int:
    """Check for, download, and install the latest Toren release.

    Returns 0 when up to date or updated, 1 on failure.
    """
    out = stream or sys.stdout

    def say(text: str = "") -> None:
        print(text, file=out, flush=True)

    target = Path(bin_dir or default_bin_dir()).expanduser()
    say("Checking for the latest Toren release...")
    try:
        tag, asset_url = fetch_release(api_url)
    except UpdateError as exc:
        say(f"Update failed: {exc}")
        say(f"Reinstall with: {INSTALL_COMMAND}")
        return 1

    latest = normalize_version(tag)
    current = normalize_version(current_version)
    if not force and latest and latest == current:
        say(f"Toren {current} is already the latest release.")
        return 0
    if not latest:
        latest = tag
    say(f"Downloading Toren {latest}...")
    try:
        installed_to = install_release(asset_url, bin_dir=target)
    except UpdateError as exc:
        say(f"Update failed: {exc}")
        if "could not download" in str(exc) or "could not install" in str(exc):
            say(f"Reinstall with: {INSTALL_COMMAND}")
        return 1

    say(f"Updated Toren to {latest} in {installed_to}")
    say("Run `toren --version` to confirm.")
    return 0


if __name__ == "__main__":  # pragma: no cover - convenience entry point
    raise SystemExit(update_toren("0"))
