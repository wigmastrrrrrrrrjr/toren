#!/usr/bin/env python3
"""Sign a Toren release archive with the offline release signing key.

The detached signature is written next to the archive as ``<archive>.sig``
using the same format that ``toren_update`` verifies. The signing key is a
32-byte Ed25519 seed encoded as 64 hex characters. Keep it offline and never
commit it. The default key path is ``~/.config/toren/release-signing-key.hex``
or ``TOREN_RELEASE_SIGNING_KEY``.

Usage:
    scripts/sign_release.py dist/toren.tar.gz
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import toren_update  # noqa: E402


def load_seed(path: str) -> bytes:
    raw = Path(path).expanduser().read_text(encoding="utf-8").strip()
    if len(raw) == 64:
        try:
            seed = bytes.fromhex(raw)
        except ValueError as exc:
            raise SystemExit("signing key must be a 64-character hex Ed25519 seed") from exc
        if len(seed) == 32:
            return seed
    raise SystemExit("signing key must be a 64-character hex Ed25519 seed")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", help="path to toren.tar.gz")
    parser.add_argument(
        "--key",
        default=os.environ.get("TOREN_RELEASE_SIGNING_KEY")
        or "~/.config/toren/release-signing-key.hex",
        help="path to the Ed25519 seed file",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="signature output path (default: <archive>.sig)",
    )
    parser.add_argument(
        "--allow-unpinned-key",
        action="store_true",
        help="allow signing with a key that does not match the pinned updater key",
    )
    args = parser.parse_args(argv)

    archive = Path(args.archive)
    if not archive.is_file():
        raise SystemExit(f"archive not found: {archive}")
    seed = load_seed(args.key)
    public_hex = toren_update.ed25519_public_key(seed).hex()
    pinned = str(toren_update.RELEASE_PUBLIC_KEY).strip().lower()
    if not args.allow_unpinned_key and public_hex != pinned:
        raise SystemExit(
            "refusing to sign with an unpinned key: "
            f"derived public key {public_hex} does not match pinned key {pinned}"
        )
    data = archive.read_bytes()
    signature = toren_update.ed25519_sign(seed, toren_update.release_signature_message(data))
    output = Path(args.output) if args.output else archive.with_name(archive.name + ".sig")
    output.write_text(base64.b64encode(signature).decode("ascii") + "\n", encoding="ascii")
    print(f"Signed {archive} -> {output}")
    print(f"sha256 {hashlib.sha256(data).hexdigest()}")
    print(f"public key {public_hex}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
