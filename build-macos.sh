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

# Ad-hoc signatures are identified by a hash of the code, so every rebuild would
# invalidate the Accessibility grant (the toggle stays on but no longer matches).
# Pin the designated requirement to the bundle identifier so the grant survives.
codesign --force --sign - \
    -r='designated => identifier "org.smilespopup.app"' dist/macos/SmilesPopup.app

dmg_stage="$(mktemp -d "$PWD/dist/macos/.dmg-build.XXXXXX")"
trap 'rm -rf "$dmg_stage"' EXIT
"$venv/bin/dmgbuild" -s dmg-settings.py -D "app=$PWD/dist/macos/SmilesPopup.app" \
    "SmilesPopup" "$dmg_stage/SmilesPopup.dmg"
mv -f "$dmg_stage/SmilesPopup.dmg" dist/macos/SmilesPopup.dmg

echo "Built dist/macos/SmilesPopup.app and dist/macos/SmilesPopup.dmg"
