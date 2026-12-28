#!/usr/bin/env python3
"""Download and install the latest Toren release from GitHub.

Used by `toren update`. Standard library only. The release archive is fetched
over HTTPS, checked for unsafe paths and links, extracted into a temporary
directory, and installed atomically into the target bin directory.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import io
import json
import os
import shutil
import sys
import tarfile
import tempfile
import urllib.error
import urllib.parse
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
MAX_SIGNATURE_BYTES = 4096
SIGNATURE_SUFFIX = ".sig"
RELEASE_SIGNATURE_CONTEXT = b"toren-release-sha256-v1:"
# Pinned Ed25519 public key for release archives. The matching private key is
# kept offline and never belongs in this repository.
RELEASE_PUBLIC_KEY = "7c568a969cf5d07e3a6c09a71f1b7eb748aa1ef6d588e30412a17ab29f2512ef"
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
    "toren_mcp.py",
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


# --- Ed25519 release signature verification (RFC 8032, stdlib only) --------

_ED_P = 2**255 - 19
_ED_L = 2**252 + 27742317777372353535851937790883648493
_ED_D = -121665 * pow(121666, _ED_P - 2, _ED_P) % _ED_P
_ED_I = pow(2, (_ED_P - 1) // 4, _ED_P)


def _ed_xrecover(y: int) -> int:
    xx = (y * y - 1) * pow(_ED_D * y * y + 1, _ED_P - 2, _ED_P)
    x = pow(xx, (_ED_P + 3) // 8, _ED_P)
    if (x * x - xx) % _ED_P != 0:
        x = (x * _ED_I) % _ED_P
    if x % 2 != 0:
        x = _ED_P - x
    return x


_ED_BY = 4 * pow(5, _ED_P - 2, _ED_P) % _ED_P
_ED_BX = _ed_xrecover(_ED_BY)
_ED_B = (_ED_BX % _ED_P, _ED_BY % _ED_P, 1, (_ED_BX * _ED_BY) % _ED_P)


def _ed_add(p: tuple[int, int, int, int], q: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    x1, y1, z1, t1 = p
    x2, y2, z2, t2 = q
    a = (y1 - x1) * (y2 - x2) % _ED_P
    b = (y1 + x1) * (y2 + x2) % _ED_P
    c = t1 * 2 * _ED_D * t2 % _ED_P
    d = z1 * 2 * z2 % _ED_P
    e = (b - a) % _ED_P
    f = (d - c) % _ED_P
    g = (d + c) % _ED_P
    h = (b + a) % _ED_P
    return (e * f % _ED_P, g * h % _ED_P, f * g % _ED_P, e * h % _ED_P)


def _ed_mul(s: int, point: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    result = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            result = _ed_add(result, point)
        point = _ed_add(point, point)
        s >>= 1
    return result


def _ed_compress(point: tuple[int, int, int, int]) -> bytes:
    x, y, z, _ = point
    zinv = pow(z, _ED_P - 2, _ED_P)
    x = x * zinv % _ED_P
    y = y * zinv % _ED_P
    return (y | ((x & 1) << 255)).to_bytes(32, "little")


def _ed_decompress(data: bytes) -> tuple[int, int, int, int] | None:
    if len(data) != 32:
        return None
    y = int.from_bytes(data, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    if y >= _ED_P:
        return None
    x = _ed_xrecover(y)
    if x == 0 and sign:
        return None
    if (x & 1) != sign:
        x = _ED_P - x
    return (x, y, 1, x * y % _ED_P)


def _ed_equal(p: tuple[int, int, int, int], q: tuple[int, int, int, int]) -> bool:
    x1, y1, z1, _ = p
    x2, y2, z2, _ = q
    return (x1 * z2 - x2 * z1) % _ED_P == 0 and (y1 * z2 - y2 * z1) % _ED_P == 0


def ed25519_public_key(seed: bytes) -> bytes:
    if len(seed) != 32:
        raise ValueError("Ed25519 seed must be 32 bytes")
    digest = hashlib.sha512(seed).digest()
    scalar = int.from_bytes(digest[:32], "little")
    scalar &= (1 << 254) - 8
    scalar |= 1 << 254
    return _ed_compress(_ed_mul(scalar, _ED_B))


def ed25519_sign(seed: bytes, message: bytes) -> bytes:
    if len(seed) != 32:
        raise ValueError("Ed25519 seed must be 32 bytes")
    digest = hashlib.sha512(seed).digest()
    scalar = int.from_bytes(digest[:32], "little")
    scalar &= (1 << 254) - 8
    scalar |= 1 << 254
    prefix = digest[32:]
    public = _ed_compress(_ed_mul(scalar, _ED_B))
    nonce = int.from_bytes(hashlib.sha512(prefix + message).digest(), "little") % _ED_L
    r_bytes = _ed_compress(_ed_mul(nonce, _ED_B))
    challenge = int.from_bytes(hashlib.sha512(r_bytes + public + message).digest(), "little") % _ED_L
    s = (nonce + challenge * scalar) % _ED_L
    return r_bytes + s.to_bytes(32, "little")


def ed25519_verify(public_key: bytes, message: bytes, signature: bytes) -> bool:
    if len(public_key) != 32 or len(signature) != 64:
        return False
    a_point = _ed_decompress(public_key)
    r_point = _ed_decompress(signature[:32])
    if a_point is None or r_point is None:
        return False
    s = int.from_bytes(signature[32:], "little")
    if s >= _ED_L:
        return False
    challenge = int.from_bytes(
        hashlib.sha512(signature[:32] + public_key + message).digest(), "little"
    ) % _ED_L
    return _ed_equal(
        _ed_mul(s, _ED_B),
        _ed_add(r_point, _ed_mul(challenge, a_point)),
    )


def release_signature_message(data: bytes) -> bytes:
    digest = hashlib.sha256(data).hexdigest().encode("ascii")
    return RELEASE_SIGNATURE_CONTEXT + digest


def decode_signature(value: str | bytes) -> bytes:
    if isinstance(value, bytes):
        try:
            text = value.decode("ascii")
        except UnicodeDecodeError as exc:
            raise UpdateError("the release signature is not valid ASCII") from exc
    else:
        text = str(value)
    compact = "".join(text.split())
    if len(compact) == 128:
        try:
            signature = bytes.fromhex(compact)
        except ValueError:
            signature = b""
        if len(signature) == 64:
            return signature
    try:
        signature = base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise UpdateError("the release signature is not valid base64") from exc
    if len(signature) != 64:
        raise UpdateError("the release signature has the wrong length")
    return signature


def verify_archive_signature(
    data: bytes,
    signature: str | bytes,
    public_key: str | bytes | None = None,
) -> None:
    key = RELEASE_PUBLIC_KEY if public_key is None else public_key
    if isinstance(key, str):
        try:
            key = bytes.fromhex(key.strip())
        except ValueError as exc:
            raise UpdateError("the pinned release signing key is invalid") from exc
    if not isinstance(key, bytes) or len(key) != 32 or not any(key):
        raise UpdateError("the pinned release signing key is not configured")
    sig = decode_signature(signature)
    if not ed25519_verify(key, release_signature_message(data), sig):
        raise UpdateError("release signature verification failed")


def normalize_version(value: object) -> str:
    text = str(value or "").strip()
    if text[:1] in ("v", "V"):
        return text[1:]
    return text


def _is_loopback_http_url(url: str) -> bool:
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        return False
    return parsed.scheme == "http" and (parsed.hostname or "").lower() in (
        "127.0.0.1",
        "localhost",
        "::1",
    )


def _require_https(url: str, what: str) -> None:
    try:
        scheme = urllib.parse.urlparse(url).scheme.lower()
    except ValueError as exc:
        raise UpdateError(f"{what} URL is invalid") from exc
    if scheme != "https":
        raise UpdateError(f"{what} must use HTTPS")


def signature_url_for(asset_url: str) -> str:
    if not isinstance(asset_url, str) or not asset_url:
        raise UpdateError("the release asset URL is invalid")
    parts = urllib.parse.urlsplit(asset_url)
    return urllib.parse.urlunsplit(
        (parts.scheme, parts.netloc, parts.path + SIGNATURE_SUFFIX, parts.query, parts.fragment)
    )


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
    if not final_url.startswith("https://"):
        raise UpdateError("release metadata must use HTTPS")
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
    if not isinstance(api_url, str) or not api_url:
        raise UpdateError("the release metadata URL is invalid")
    if not _is_loopback_http_url(api_url):
        _require_https(api_url, "release metadata")
    request = urllib.request.Request(
        api_url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "toren-update/1.0",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            final_url = response.geturl()
            if isinstance(final_url, str) and final_url and not _is_loopback_http_url(final_url):
                _require_https(final_url, "release metadata")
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


def _download_bounded(url: str, max_bytes: int, timeout: int, what: str) -> bytes:
    _require_https(url, what)
    request = urllib.request.Request(
        url, headers={"User-Agent": "toren-update/1.0"}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            final_url = response.geturl()
            if isinstance(final_url, str) and final_url:
                _require_https(final_url, what)
            chunks: list[bytes] = []
            total = 0
            while True:
                chunk = response.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise UpdateError(f"the {what} is too large")
                chunks.append(chunk)
    except UpdateError:
        raise
    except urllib.error.HTTPError as exc:
        raise UpdateError(f"could not download the {what} (HTTP {exc.code})") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise UpdateError(f"could not download the {what}: {exc}") from exc
    return b"".join(chunks)


def download_asset(url: str, timeout: int = 30) -> bytes:
    """Download the release archive, keeping it within a size limit."""
    return _download_bounded(url, MAX_ASSET_BYTES, timeout, "release archive")


def download_signature(url: str, timeout: int = 30) -> bytes:
    """Download the detached release signature within a size limit."""
    return _download_bounded(url, MAX_SIGNATURE_BYTES, timeout, "release signature")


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
        root / "toren_mcp.py",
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
    public_key: str | bytes | None = None,
) -> Path:
    """Download, verify, and install a release archive.

    Returns the directory the runtime files were installed into. Raises
    UpdateError when the archive cannot be downloaded, validated, or installed.
    """
    target = Path(bin_dir or default_bin_dir()).expanduser()
    data = download_asset(asset_url, timeout=timeout)
    signature = download_signature(signature_url_for(asset_url), timeout=timeout)
    verify_archive_signature(data, signature, public_key=public_key)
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
