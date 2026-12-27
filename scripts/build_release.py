#!/usr/bin/env python3
"""Build deterministic release archives for Toren.

Creates ``dist/toren.tar.gz`` and ``dist/toren.zip`` with the runtime files
under a ``toren/`` prefix. Run ``scripts/sign_release.py`` on both archives
with the offline signing key after building.

Usage:
    scripts/build_release.py [--out DIR]
"""

from __future__ import annotations

import argparse
import gzip
import io
import os
import re
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import toren_update  # noqa: E402

EXTRA_FILES = (
    "install.sh",
    "install.ps1",
    "README.md",
    "LICENSE",
)


def runtime_files() -> list[str]:
    files = list(toren_update.REQUIRED_FILES) + list(EXTRA_FILES)
    for source in sorted((ROOT / "tessera").glob("*.py")):
        rel = "tessera/" + source.name
        if rel not in files:
            files.append(rel)
    for source in sorted((ROOT / "toren_tui").glob("*.py")):
        rel = "toren_tui/" + source.name
        if rel not in files:
            files.append(rel)
    return files


def check_pinned_keys() -> None:
    expected = str(toren_update.RELEASE_PUBLIC_KEY).strip().lower()
    install_sh = (ROOT / "install.sh").read_text(encoding="utf-8")
    match = re.search(r'RELEASE_PUBLIC_KEY="\$\{TOREN_RELEASE_PUBLIC_KEY:-([0-9a-fA-F]{64})\}"', install_sh)
    if not match or match.group(1).lower() != expected:
        raise SystemExit("install.sh pinned release key does not match toren_update.py")
    install_ps1 = (ROOT / "install.ps1").read_text(encoding="utf-8")
    match = re.search(r'\$PinnedPublicKey = "([0-9a-fA-F]{64})"', install_ps1)
    if not match or match.group(1).lower() != expected:
        raise SystemExit("install.ps1 pinned release key does not match toren_update.py")


def file_mode(rel: str) -> int:
    if rel in ("toren", "puter-proxy", "install.sh"):
        return 0o755
    return 0o644


def source_mtime() -> int:
    try:
        return max(0, int(os.environ.get("SOURCE_DATE_EPOCH", "0")))
    except ValueError:
        return 0


def build_tar_gz(path: Path, files: list[str]) -> None:
    mtime = source_mtime()
    with open(path, "wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz:
            with tarfile.open(fileobj=gz, mode="w") as archive:
                for rel in files:
                    source = ROOT / rel
                    data = source.read_bytes()
                    info = tarfile.TarInfo("toren/" + rel)
                    info.size = len(data)
                    info.mode = file_mode(rel)
                    info.mtime = mtime
                    info.uid = 0
                    info.gid = 0
                    info.uname = ""
                    info.gname = ""
                    archive.addfile(info, io.BytesIO(data))


def build_zip(path: Path, files: list[str]) -> None:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for rel in files:
            source = ROOT / rel
            info = zipfile.ZipInfo("toren/" + rel, date_time=(2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (file_mode(rel) << 16)
            archive.writestr(info, source.read_bytes())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        default=str(ROOT / "dist"),
        help="output directory (default: dist)",
    )
    args = parser.parse_args(argv)

    try:
        toren_update.verify_source(ROOT)
    except toren_update.UpdateError as exc:
        raise SystemExit(str(exc)) from exc
    check_pinned_keys()
    files = runtime_files()
    missing = [rel for rel in files if not (ROOT / rel).is_file()]
    if missing:
        raise SystemExit("missing release files: " + ", ".join(missing))

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    tar_path = out / "toren.tar.gz"
    zip_path = out / "toren.zip"
    build_tar_gz(tar_path, files)
    build_zip(zip_path, files)
    print(f"Built {tar_path} ({tar_path.stat().st_size} bytes)")
    print(f"Built {zip_path} ({zip_path.stat().st_size} bytes)")
    print("Next: sign both archives with scripts/sign_release.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
