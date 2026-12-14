#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"

if [[ "$(uname -s)" != Darwin ]]; then
    echo "Run this build on macOS." >&2
    exit 1
fi

python_bin="${PYTHON:-python3}"
venv=".venv-macos"
if [[ ! -x "$venv/bin/python" ]]; then
    "$python_bin" -m venv "$venv"
fi
"$venv/bin/python" -m pip install -r requirements-macos.txt
"$venv/bin/python" tests/test_core.py
"$venv/bin/python" -m PyInstaller --noconfirm --windowed \
    --name SmilesPopup --icon "$PWD/icon.ico" --osx-bundle-identifier org.smilespopup.app \
    --distpath dist/macos --workpath build/macos --specpath build \
    --collect-all rdkit smiles_popup_macos.py

echo "Built dist/macos/SmilesPopup.app"
