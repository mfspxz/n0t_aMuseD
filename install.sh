#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "=== Installing muse-drive from local repository ==="

# Check if uv is installed
if ! command -v uv >/dev/null 2>&1; then
    echo "Warning: 'uv' is not installed or not in PATH."
    echo "Attempting to install uv automatically..."
    if command -v curl >/dev/null 2>&1; then
        if [ -n "${MUSE_UV_VERSION:-}" ]; then
            echo "+ curl -LsSf https://astral.sh/uv/install.sh | env UV_VERSION=$MUSE_UV_VERSION sh"
            curl -LsSf https://astral.sh/uv/install.sh | env UV_VERSION="$MUSE_UV_VERSION" sh
        else
            echo "+ curl -LsSf https://astral.sh/uv/install.sh | sh"
            curl -LsSf https://astral.sh/uv/install.sh | sh
        fi
        export PATH="${HOME}/.local/bin:${HOME}/.cargo/bin:${PATH}"
    else
        echo "Error: curl is required to install uv automatically." >&2
        echo "Please install uv manually: https://docs.astral.sh/uv/getting-started/installation/" >&2
        exit 1
    fi
fi

# Ensure uv is now available
if ! command -v uv >/dev/null 2>&1; then
    echo "Error: uv was installed but is not found in PATH." >&2
    echo "Please reload your shell or add ~/.local/bin to your PATH, then rerun this script." >&2
    exit 1
fi

export PATH="${HOME}/.local/bin:${HOME}/.cargo/bin:${PATH}"

# On Linux, ensure rclone is available for local FUSE mounting
if [[ "$(uname -s)" == "Linux" ]] && ! command -v rclone >/dev/null 2>&1 && [ ! -f "${HOME}/.local/bin/rclone" ]; then
    echo "Setting up rclone for Linux FUSE mounting..."
    if ! python3 - <<'PY'
import hashlib, io, os, stat, urllib.request, zipfile

headers = {"User-Agent": "curl/7.88.1"}
zip_url = os.environ.get("MUSE_RCLONE_ZIP_URL",
                         "https://downloads.rclone.org/rclone-current-linux-amd64.zip")
sums_url = "https://downloads.rclone.org/SHA256SUMS"
name = zip_url.rsplit("/", 1)[-1]

data = urllib.request.urlopen(urllib.request.Request(zip_url, headers=headers)).read()

sums = urllib.request.urlopen(
    urllib.request.Request(sums_url, headers=headers)).read().decode("utf-8", "replace")
expected = None
for line in sums.splitlines():
    parts = line.split()
    if len(parts) == 2 and parts[1].lstrip("*") == name:
        expected = parts[0].lower()
        break
if expected is None:
    raise SystemExit(f"no {name} entry in {sums_url}")
got = hashlib.sha256(data).hexdigest()
if got != expected:
    raise SystemExit(f"rclone checksum mismatch for {name}: expected {expected}, got {got}")
print(f"rclone checksum OK ({name})")

with zipfile.ZipFile(io.BytesIO(data)) as z:
    member = next((m for m in z.namelist() if m.endswith("/rclone")), None)
    if member is None:
        raise SystemExit(f"{name} does not contain an rclone binary")
    target = os.path.expanduser("~/.local/bin/rclone")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, "wb") as f:
        f.write(z.read(member))
    os.chmod(target, os.stat(target).st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
PY
    then
        echo "Notice: rclone setup failed (download or checksum); install it manually" >&2
        echo "from https://rclone.org/install/ if you want FUSE mounting or backups." >&2
    fi
fi

cd "${SCRIPT_DIR}"

echo "Syncing dependencies into .venv..."
echo "+ uv sync"
uv sync

echo ""
echo "========================================"
echo "  muse-drive installation complete!"
echo "========================================"
echo ""
echo "Next: run the one-shot setup wizard"
echo "  .venv/bin/n0t_aMuseD wizard"
echo "It verifies your Muse sign-in, mounts ~/muse-workspace, and offers an"
echo "optional Google Drive snapshot. Every permission request is explained first."
echo ""
