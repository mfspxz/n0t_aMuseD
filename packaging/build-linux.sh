#!/usr/bin/env bash
# Build dist/n0t_aMuseD (standalone Linux binary, no Python required at runtime).
# Build on the oldest distro you intend to support (glibc is forward-compatible
# only, not backward-compatible).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [[ ! -x .venv/bin/python ]]; then
    echo "No .venv found; run ./install.sh first." >&2
    exit 1
fi

.venv/bin/python -m pip install --quiet "pyinstaller>=6.10"
.venv/bin/python -m PyInstaller packaging/n0t_aMuseD.spec --noconfirm \
    --distpath dist --workpath build

cp LICENSE THIRD_PARTY_LICENSES.md dist/
(cd dist && sha256sum n0t_aMuseD > SHA256SUMS.txt)
echo
echo "Built: $ROOT/dist/n0t_aMuseD"
echo "SHA256: $(cut -d' ' -f1 dist/SHA256SUMS.txt)"
echo "Install for the current user with: ./packaging/install-linux.sh"
