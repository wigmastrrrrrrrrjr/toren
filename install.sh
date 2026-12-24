#!/usr/bin/env bash
# Install Toren CLI into a local bin directory (default: ~/.local/bin).
#
# Runtime layout installed:
#   $BIN_DIR/toren
#   $BIN_DIR/toren_app.py
#   $BIN_DIR/toren_auth.py
#   $BIN_DIR/puter-proxy
#   $BIN_DIR/tessera/*.py
#   $BIN_DIR/toren_tui/__init__.py
#
# Usage:
#   ./install.sh                   # install/update runtime files
#   ./install.sh --puter-alias     # also link puter -> toren
#   TOREN_BIN_DIR=/opt/bin ./install.sh
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="${TOREN_BIN_DIR:-$HOME/.local/bin}"
WITH_PUTER_ALIAS=0

for arg in "$@"; do
  case "$arg" in
    --puter-alias) WITH_PUTER_ALIAS=1 ;;
    -h|--help)
      sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *)
      echo "install.sh: unknown option: $arg" >&2
      exit 2
      ;;
  esac
done

for required in toren toren_app.py toren_auth.py puter-proxy tessera/__init__.py toren_tui/__init__.py; do
  if [ ! -f "$REPO_DIR/$required" ]; then
    echo "install.sh: missing $required in $REPO_DIR" >&2
    exit 1
  fi
done

mkdir -p "$BIN_DIR/tessera" "$BIN_DIR/toren_tui"
install -m 755 "$REPO_DIR/toren" "$BIN_DIR/toren"
install -m 755 "$REPO_DIR/puter-proxy" "$BIN_DIR/puter-proxy"
install -m 644 "$REPO_DIR/toren_app.py" "$BIN_DIR/toren_app.py"
install -m 644 "$REPO_DIR/toren_auth.py" "$BIN_DIR/toren_auth.py"
install -m 644 "$REPO_DIR"/tessera/*.py "$BIN_DIR/tessera/"
install -m 644 "$REPO_DIR/toren_tui/__init__.py" "$BIN_DIR/toren_tui/__init__.py"

if [ "$WITH_PUTER_ALIAS" = "1" ]; then
  if [ -e "$BIN_DIR/puter" ] && [ ! -L "$BIN_DIR/puter" ]; then
    echo "install.sh: $BIN_DIR/puter already exists and is not a symlink; skipping alias" >&2
  else
    ln -sfn toren "$BIN_DIR/puter"
    echo "Linked   $BIN_DIR/puter -> toren"
  fi
fi

echo "Installed Toren into $BIN_DIR"
case ":$PATH:" in
  *":$BIN_DIR:"*) ;;
  *) echo "Note: $BIN_DIR is not on PATH. Add: export PATH=\"$BIN_DIR:\$PATH\"" ;;
esac
echo "Next: run 'toren login' to sign in with Puter, then run: toren"
