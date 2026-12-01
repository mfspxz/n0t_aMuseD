#!/usr/bin/env bash
# Install the standalone binary for the current user (no root needs).
#   ./packaging/install-linux.sh            # installs ~/.local/bin/n0t_aMuseD
#   ./packaging/install-linux.sh /usr/local/bin   # custom prefix (may need sudo)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BIN="${ROOT}/dist/n0t_aMuseD"
DEST_DIR="${1:-${HOME}/.local/bin}"

if [[ ! -f "$BIN" ]]; then
    echo "No binary at $BIN - run ./packaging/build-linux.sh first." >&2
    exit 1
fi

mkdir -p "$DEST_DIR"
install -m 755 "$BIN" "${DEST_DIR}/n0t_aMuseD"

case ":$PATH:" in
    *":${DEST_DIR}:"*) ;;
    *) echo "Note: ${DEST_DIR} is not on your PATH; add it to use 'n0t_aMuseD'." ;;
esac

if ! command -v rclone >/dev/null 2>&1; then
    echo "Optional: install rclone for a mountable folder and Drive snapshots:"
    echo "  Debian/Ubuntu: sudo apt install rclone"
    echo "  Other:         https://rclone.org/install/"
fi

echo
echo "Installed: ${DEST_DIR}/n0t_aMuseD"
echo "Start setup:  n0t_aMuseD wizard"
