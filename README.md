# SMILES Popup

<img src="docs/cover.png" width="480" alt="SmilesPopup: select a SMILES, press Ctrl+Alt+S, see the structure">

Select a SMILES string anywhere in Windows (Excel, Outlook, a PDF, a browser, Teams, an ELN),
press **Ctrl+Alt+S**, and the structure pops up next to the mouse cursor.

Everything runs locally with RDKit. No structure leaves your machine.

<p>
<img src="docs/popup_single.png" width="420" alt="Popup for one SMILES">
<img src="docs/popup_grid.png" width="380" alt="Popup for several SMILES">
</p>

## Install

**Easiest:** download `SmilesPopup-windows-x64.zip` from the
[Releases page](https://github.com/artemevdokimov255/SmilesPopup/releases/latest),
unzip it somewhere permanent (e.g. `C:\Tools\SmilesPopup`) and run `SmilesPopup.exe`.
No Python needed. Windows may warn about an unsigned app the first time
("More info" → "Run anyway").

## Build from source

1. Clone or download this repository to somewhere permanent.
2. Double-click **build.bat**. It creates a private Python environment, installs RDKit,
   shows a test popup (close it with Esc), and builds `dist\SmilesPopup\SmilesPopup.exe`.
   Needs Python 3.10+ (python.org) and internet access for pip.
3. Run `dist\SmilesPopup\SmilesPopup.exe`. A blue hexagon appears in the tray.
   Tray menu → **Start with Windows** keeps it running.
   If a rebuild fails, quit SmilesPopup and delete the `dist` and `build` folders first.

## Use

- **Select text and press Ctrl+Alt+S.** It finds the SMILES even with labels, quotes, commas or
  sentence punctuation around it. A SMILES wrapped over two lines (PDFs, emails) is rejoined.
- **No selection?** It uses whatever text is already on the clipboard.
- **Several SMILES selected** (e.g. a column of Excel cells) → a numbered grid (up to 12).
- **Invalid SMILES** → RDKit's actual complaint (valence, unclosed ring, …).
- Your clipboard is restored after the hotkey grabs the selection.

Popup: **Copy image** (pastes into PowerPoint/Word/email), **Copy SMILES** (canonical),
**Copy molfile** (paste into ChemDraw). 📌 keeps a popup open so you can compare several;
otherwise it closes on Esc or when you click elsewhere. Drag it by the title bar.

## Tray options

- **Show properties**: formula, MW, cLogP, TPSA, HBD/HBA, heavy atoms.
- **Pop up when a SMILES is copied**: clipboard-watch mode (off by default).
- **Edit settings file**: `%APPDATA%\SmilesPopup\settings.json`. Set `"hotkey"` (e.g. `"ctrl+shift+m"`,
  `"win+alt+s"`, `"ctrl+alt+f9"`) and `"image_scale"` (e.g. 1.3 for bigger drawings).
  Restart the app after changing the hotkey.

## Limits

- Programs running as Administrator don't accept the simulated Ctrl+C from a normal app. There it
  falls back to the clipboard: press Ctrl+C yourself, then Ctrl+Alt+S.
- In a terminal window, Ctrl+C with nothing selected is "interrupt". Select the text first.
- Problems are logged to `%APPDATA%\SmilesPopup\log.txt`.

## Run from source instead of the exe

`.venv\Scripts\pythonw.exe smiles_popup.py` (after build.bat has created `.venv`).
`smiles_popup.py --demo "CCO"` shows one popup for testing; `python tests/test_core.py` runs the
SMILES-extraction tests.

## How it grabs the selection

On the hotkey it waits for you to release the keys, sends Ctrl+C (then Ctrl+Insert if that didn't
work) to the active window, reads the text, and puts your previous clipboard contents back. It
taps an unassigned key while Alt is held so that releasing Alt doesn't open the app's menu or the
Office ribbon key-tips. Pure Win32 via `ctypes`; dependencies are RDKit, Pillow and pystray.

## License

MIT. Structure drawing by [RDKit](https://www.rdkit.org) (BSD).
