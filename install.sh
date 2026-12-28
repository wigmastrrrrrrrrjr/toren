#!/usr/bin/env bash
# Install or update Toren CLI into a local bin directory (default: ~/.local/bin).
#
# When run from a checkout, installs from that checkout. When piped or run
# outside a checkout, downloads the latest release archive from GitHub.
#
# Runtime layout installed:
#   $BIN_DIR/toren
#   $BIN_DIR/core.py
#   $BIN_DIR/toren_app.py
#   $BIN_DIR/toren_auth.py
#   $BIN_DIR/toren_account.py
#   $BIN_DIR/toren_platform.py
#   $BIN_DIR/toren_telemetry.py
#   $BIN_DIR/toren_update.py
#   $BIN_DIR/puter-proxy
#   $BIN_DIR/tessera/*.py
#   $BIN_DIR/toren_tui/__init__.py
#
# Usage:
#   curl -fsSL https://github.com/wigmastrrrrrrrrjr/toren/releases/latest/download/install.sh | bash
#   ./install.sh
#   ./install.sh --puter-alias
#   TOREN_BIN_DIR=/opt/bin ./install.sh
set -euo pipefail

REPO="wigmastrrrrrrrrjr/toren"
RELEASE_URL="${TOREN_RELEASE_URL:-https://github.com/${REPO}/releases/latest/download/toren.tar.gz}"
RELEASE_PUBLIC_KEY="${TOREN_RELEASE_PUBLIC_KEY:-7c568a969cf5d07e3a6c09a71f1b7eb748aa1ef6d588e30412a17ab29f2512ef}"
BIN_DIR="${TOREN_BIN_DIR:-$HOME/.local/bin}"
WITH_PUTER_ALIAS=0
TMP_DIR=""
SOURCE_DIR=""

cleanup() {
  if [ -n "$TMP_DIR" ] && [ -d "$TMP_DIR" ]; then
    rm -rf "$TMP_DIR"
  fi
}
trap cleanup EXIT

usage() {
  cat <<'EOF'
Install or update Toren CLI into a local bin directory (default: ~/.local/bin).

Usage:
  curl -fsSL https://github.com/wigmastrrrrrrrrjr/toren/releases/latest/download/install.sh | bash
  ./install.sh [--puter-alias]
  TOREN_BIN_DIR=/opt/bin ./install.sh

Options:
  --puter-alias   also link puter -> toren
  -h, --help      show this help
EOF
}

for arg in "$@"; do
  case "$arg" in
    --puter-alias) WITH_PUTER_ALIAS=1 ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "install.sh: unknown option: $arg" >&2
      exit 2
      ;;
  esac
done

download_release_file() {
  url="$1"
  dest="$2"
  label="$3"
  if command -v curl >/dev/null 2>&1; then
    if ! curl -fsSL --retry 2 --connect-timeout 20 --max-filesize 16777216 "$url" -o "$dest"; then
      echo "install.sh: could not download the $label from $url" >&2
      return 1
    fi
  elif command -v wget >/dev/null 2>&1; then
    if ! wget -qO "$dest" "$url"; then
      echo "install.sh: could not download the $label from $url" >&2
      return 1
    fi
  else
    echo "install.sh: curl or wget is required to download the latest release" >&2
    return 1
  fi
}

verify_release_signature() {
  archive="$1"
  signature="$2"
  public_key="$3"
  if ! command -v python3 >/dev/null 2>&1; then
    echo "install.sh: python3 is required to verify the release signature" >&2
    return 1
  fi
  size="$(wc -c < "$signature" | tr -d '[:space:]')"
  if [ "$size" -eq 0 ] || [ "$size" -gt 4096 ]; then
    echo "install.sh: release signature has an invalid size" >&2
    return 1
  fi
  python3 - "$archive" "$signature" "$public_key" <<'TOREN_VERIFY_PY'
import base64
import binascii
import hashlib
import sys

P = 2**255 - 19
L = 2**252 + 27742317777372353535851937790883648493
D = -121665 * pow(121666, P - 2, P) % P
I = pow(2, (P - 1) // 4, P)


def xrecover(y):
    xx = (y * y - 1) * pow(D * y * y + 1, P - 2, P)
    x = pow(xx, (P + 3) // 8, P)
    if (x * x - xx) % P != 0:
        x = x * I % P
    if x % 2 != 0:
        x = P - x
    return x


BY = 4 * pow(5, P - 2, P) % P
BX = xrecover(BY)
B = (BX, BY, 1, BX * BY % P)


def add(p, q):
    x1, y1, z1, t1 = p
    x2, y2, z2, t2 = q
    a = (y1 - x1) * (y2 - x2) % P
    b = (y1 + x1) * (y2 + x2) % P
    c = t1 * 2 * D * t2 % P
    d = z1 * 2 * z2 % P
    e = (b - a) % P
    f = (d - c) % P
    g = (d + c) % P
    h = (b + a) % P
    return (e * f % P, g * h % P, f * g % P, e * h % P)


def mul(s, point):
    result = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            result = add(result, point)
        point = add(point, point)
        s >>= 1
    return result


def decompress(data):
    if len(data) != 32:
        return None
    y = int.from_bytes(data, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    if y >= P:
        return None
    x = xrecover(y)
    if x == 0 and sign:
        return None
    if (x & 1) != sign:
        x = P - x
    return (x, y, 1, x * y % P)


def equal(p, q):
    x1, y1, z1, _ = p
    x2, y2, z2, _ = q
    return (x1 * z2 - x2 * z1) % P == 0 and (y1 * z2 - y2 * z1) % P == 0


def verify(public_key, message, signature):
    if len(public_key) != 32 or len(signature) != 64:
        return False
    a_point = decompress(public_key)
    r_point = decompress(signature[:32])
    if a_point is None or r_point is None:
        return False
    s = int.from_bytes(signature[32:], "little")
    if s >= L:
        return False
    challenge = int.from_bytes(
        hashlib.sha512(signature[:32] + public_key + message).digest(), "little"
    ) % L
    return equal(mul(s, B), add(r_point, mul(challenge, a_point)))


def fail(message):
    print("install.sh: " + message, file=sys.stderr)
    raise SystemExit(1)


archive_path, signature_path, public_hex = sys.argv[1:4]
try:
    public_key = bytes.fromhex(public_hex.strip())
except ValueError:
    fail("pinned release signing key is invalid")
if len(public_key) != 32 or not any(public_key):
    fail("pinned release signing key is not configured")
try:
    with open(signature_path, "r", encoding="ascii") as handle:
        text = handle.read()
except (OSError, UnicodeDecodeError):
    fail("release signature is not valid ASCII")
compact = "".join(text.split())
signature = b""
if len(compact) == 128:
    try:
        signature = bytes.fromhex(compact)
    except ValueError:
        signature = b""
if len(signature) != 64:
    try:
        signature = base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError):
        fail("release signature is not valid base64")
if len(signature) != 64:
    fail("release signature has the wrong length")
with open(archive_path, "rb") as handle:
    data = handle.read()
digest = hashlib.sha256(data).hexdigest().encode("ascii")
message = b"toren-release-sha256-v1:" + digest
if not verify(public_key, message, signature):
    fail("release signature verification failed")
TOREN_VERIFY_PY
}

SCRIPT_PATH="${BASH_SOURCE[0]:-}"
if [ -n "$SCRIPT_PATH" ] && [ -f "$SCRIPT_PATH" ]; then
  SCRIPT_DIR="$(cd "$(dirname "$SCRIPT_PATH")" && pwd)"
else
  SCRIPT_DIR=""
fi

if [ -n "$SCRIPT_DIR" ] && [ -f "$SCRIPT_DIR/toren" ] && [ -f "$SCRIPT_DIR/core.py" ] && [ -f "$SCRIPT_DIR/toren_auth.py" ] && [ -f "$SCRIPT_DIR/toren_update.py" ]; then
  SOURCE_DIR="$SCRIPT_DIR"
else
  case "$RELEASE_URL" in
    https://*) ;;
    http://127.0.0.1:*|http://localhost:*|http://\[::1\]:*) ;;
    *)
      echo "install.sh: release downloads must use HTTPS (got $RELEASE_URL)" >&2
      exit 1
      ;;
  esac
  TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/toren-install.XXXXXX")"
  ARCHIVE="$TMP_DIR/toren.tar.gz"
  SIGNATURE="$TMP_DIR/toren.tar.gz.sig"
  echo "Downloading the latest Toren release..."
  download_release_file "$RELEASE_URL" "$ARCHIVE" "latest release" || exit 1
  download_release_file "${RELEASE_URL}.sig" "$SIGNATURE" "release signature" || exit 1
  if ! verify_release_signature "$ARCHIVE" "$SIGNATURE" "$RELEASE_PUBLIC_KEY"; then
    echo "install.sh: refusing to install an unverified release" >&2
    exit 1
  fi
  if ! tar -tzf "$ARCHIVE" > "$TMP_DIR/entries.txt" 2>/dev/null; then
    echo "install.sh: downloaded release is not a valid tar.gz archive" >&2
    exit 1
  fi
  if ! tar -tvzf "$ARCHIVE" > "$TMP_DIR/listing.txt" 2>/dev/null; then
    echo "install.sh: downloaded release is not a valid tar.gz archive" >&2
    exit 1
  fi
  if grep -Eq '(^/|(^|/)\.\.($|/))' "$TMP_DIR/entries.txt" || grep -Eq '^[^d-]' "$TMP_DIR/listing.txt"; then
    echo "install.sh: downloaded release has an unsafe archive entry" >&2
    exit 1
  fi
  tar -xzf "$ARCHIVE" -C "$TMP_DIR"
  if [ -f "$TMP_DIR/toren" ]; then
    SOURCE_DIR="$TMP_DIR"
  elif [ -f "$TMP_DIR/toren/toren" ]; then
    SOURCE_DIR="$TMP_DIR/toren"
  else
    echo "install.sh: release archive does not contain toren" >&2
    exit 2
  fi
fi

for required in toren core.py toren_app.py toren_account.py toren_auth.py toren_platform.py toren_telemetry.py toren_update.py toren_checkpoints.py toren_export.py toren_plugins.py toren_mcp.py toren_view.py puter-proxy tessera/__init__.py toren_tui/__init__.py; do
  if [ ! -f "$SOURCE_DIR/$required" ]; then
    echo "install.sh: missing $required in $SOURCE_DIR" >&2
    exit 1
  fi
done

mkdir -p "$BIN_DIR/tessera" "$BIN_DIR/toren_tui"
install -m 755 "$SOURCE_DIR/toren" "$BIN_DIR/toren"
install -m 755 "$SOURCE_DIR/puter-proxy" "$BIN_DIR/puter-proxy"
install -m 644 "$SOURCE_DIR/core.py" "$BIN_DIR/core.py"
install -m 644 "$SOURCE_DIR/toren_app.py" "$BIN_DIR/toren_app.py"
install -m 644 "$SOURCE_DIR/toren_auth.py" "$BIN_DIR/toren_auth.py"
install -m 644 "$SOURCE_DIR/toren_account.py" "$BIN_DIR/toren_account.py"
install -m 644 "$SOURCE_DIR/toren_platform.py" "$BIN_DIR/toren_platform.py"
install -m 644 "$SOURCE_DIR/toren_telemetry.py" "$BIN_DIR/toren_telemetry.py"
install -m 644 "$SOURCE_DIR/toren_update.py" "$BIN_DIR/toren_update.py"
install -m 644 "$SOURCE_DIR/toren_checkpoints.py" "$BIN_DIR/toren_checkpoints.py"
install -m 644 "$SOURCE_DIR/toren_export.py" "$BIN_DIR/toren_export.py"
install -m 644 "$SOURCE_DIR/toren_plugins.py" "$BIN_DIR/toren_plugins.py"
install -m 644 "$SOURCE_DIR/toren_mcp.py" "$BIN_DIR/toren_mcp.py"
install -m 644 "$SOURCE_DIR/toren_view.py" "$BIN_DIR/toren_view.py"
install -m 644 "$SOURCE_DIR"/tessera/*.py "$BIN_DIR/tessera/"
install -m 644 "$SOURCE_DIR/toren_tui/__init__.py" "$BIN_DIR/toren_tui/__init__.py"

if [ "$WITH_PUTER_ALIAS" = "1" ]; then
  if [ -e "$BIN_DIR/puter" ] && [ ! -L "$BIN_DIR/puter" ]; then
    echo "install.sh: $BIN_DIR/puter already exists and is not a symlink; skipping alias" >&2
  else
    ln -sfn toren "$BIN_DIR/puter"
    echo "Linked   $BIN_DIR/puter -> toren"
  fi
fi

version="$("$BIN_DIR/toren" --version 2>/dev/null || true)"
if [ -n "$version" ]; then
  echo "Installed $version into $BIN_DIR"
else
  echo "Installed Toren into $BIN_DIR"
fi
case ":$PATH:" in
  *":$BIN_DIR:"*) ;;
  *) echo "Note: $BIN_DIR is not on PATH. Add: export PATH=\"$BIN_DIR:\$PATH\"" ;;
esac
echo "Next: run 'toren signup' to create a free Toren AI account, then run: toren"
echo "Update later with: toren update"
