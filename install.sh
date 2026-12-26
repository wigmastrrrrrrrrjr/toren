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

SCRIPT_PATH="${BASH_SOURCE[0]:-}"
if [ -n "$SCRIPT_PATH" ] && [ -f "$SCRIPT_PATH" ]; then
  SCRIPT_DIR="$(cd "$(dirname "$SCRIPT_PATH")" && pwd)"
else
  SCRIPT_DIR=""
fi

if [ -n "$SCRIPT_DIR" ] && [ -f "$SCRIPT_DIR/toren" ] && [ -f "$SCRIPT_DIR/core.py" ] && [ -f "$SCRIPT_DIR/toren_auth.py" ] && [ -f "$SCRIPT_DIR/toren_update.py" ]; then
  SOURCE_DIR="$SCRIPT_DIR"
else
  TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/toren-install.XXXXXX")"
  ARCHIVE="$TMP_DIR/toren.tar.gz"
  echo "Downloading the latest Toren release..."
  if command -v curl >/dev/null 2>&1; then
    if ! curl -fsSL --retry 2 --connect-timeout 20 "$RELEASE_URL" -o "$ARCHIVE"; then
      echo "install.sh: could not download the latest release from $RELEASE_URL" >&2
      exit 1
    fi
  elif command -v wget >/dev/null 2>&1; then
    if ! wget -qO "$ARCHIVE" "$RELEASE_URL"; then
      echo "install.sh: could not download the latest release from $RELEASE_URL" >&2
      exit 1
    fi
  else
    echo "install.sh: curl or wget is required to download the latest release" >&2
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

for required in toren core.py toren_app.py toren_account.py toren_auth.py toren_platform.py toren_telemetry.py toren_update.py toren_checkpoints.py toren_export.py toren_plugins.py toren_view.py puter-proxy tessera/__init__.py toren_tui/__init__.py; do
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
