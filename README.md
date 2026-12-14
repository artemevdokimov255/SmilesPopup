# SMILES Popup

<img src="docs/cover.png" width="480" alt="SmilesPopup: select a SMILES, press Ctrl+Alt+S, see the structure">

Select a SMILES string, press **Ctrl+Alt+S** on Windows or **Control+Option+S** on macOS,
and the structure pops up next to the mouse cursor.

Everything runs locally with RDKit. No structure leaves your machine.

<p>
<img src="docs/popup_single.png" width="420" alt="Popup for one SMILES">
<img src="docs/popup_grid.png" width="380" alt="Popup for several SMILES">
</p>

## Windows

### Install

**Easiest:** download `SmilesPopup-windows-x64.zip` from the
[Releases page](https://github.com/artemevdokimov255/SmilesPopup/releases/latest),
unzip it somewhere permanent (e.g. `C:\Tools\SmilesPopup`) and run `SmilesPopup.exe`.
No Python needed. Windows may warn about an unsigned app the first time
("More info" → "Run anyway").

### Build from source

1. Clone or download this repository to somewhere permanent.
2. Double-click **build.bat**. It creates a private Python environment, installs RDKit,
   shows a test popup (close it with Esc), and builds `dist\SmilesPopup\SmilesPopup.exe`.
   Needs Python 3.10+ (python.org) and internet access for pip.
3. Run `dist\SmilesPopup\SmilesPopup.exe`. A blue hexagon appears in the tray.
   Tray menu → **Start with Windows** keeps it running.
   If a rebuild fails, quit SmilesPopup and delete the `dist` and `build` folders first.

### Use

- **Select text and press Ctrl+Alt+S.** It finds the SMILES even with labels, quotes, commas or
  sentence punctuation around it. A SMILES wrapped over two lines (PDFs, emails) is rejoined.
- **No selection?** It uses whatever text is already on the clipboard.
- **Several SMILES selected** (e.g. a column of Excel cells) → a numbered grid (up to 12).
- **Invalid SMILES** → RDKit's actual complaint (valence, unclosed ring, …).
- Your clipboard is restored after the hotkey grabs the selection.

Popup: **Copy image** (pastes into PowerPoint/Word/email), **Copy SMILES** (canonical),
**Copy molfile** (paste into ChemDraw). 📌 keeps a popup open so you can compare several;
otherwise it closes on Esc or when you click elsewhere. Drag it by the title bar.

### Tray options

- **Show properties**: formula, MW, cLogP, TPSA, HBD/HBA, heavy atoms.
- **Pop up when a SMILES is copied**: clipboard-watch mode (off by default).
- **Edit settings file**: `%APPDATA%\SmilesPopup\settings.json`. Set `"hotkey"` (e.g. `"ctrl+shift+m"`,
  `"win+alt+s"`, `"ctrl+alt+f9"`) and `"image_scale"` (e.g. 1.3 for bigger drawings).
  Restart the app after changing the hotkey.

### Limits

- Programs running as Administrator don't accept the simulated Ctrl+C from a normal app. There it
  falls back to the clipboard: press Ctrl+C yourself, then Ctrl+Alt+S.
- In a terminal window, Ctrl+C with nothing selected is "interrupt". Select the text first.
- Problems are logged to `%APPDATA%\SmilesPopup\log.txt`.

### Run from source instead of the exe

`.venv\Scripts\pythonw.exe smiles_popup.py` (after build.bat has created `.venv`).
`smiles_popup.py --demo "CCO"` shows one popup for testing; `python tests/test_core.py` runs the
SMILES-extraction tests.

### How it grabs the selection

On the hotkey it waits for you to release the keys, sends Ctrl+C (then Ctrl+Insert if that didn't
work) to the active window, reads the text, and puts your previous clipboard contents back. It
taps an unassigned key while Alt is held so that releasing Alt doesn't open the app's menu or the
Office ribbon key-tips. Pure Win32 via `ctypes`; dependencies are RDKit, Pillow and pystray.

## macOS

### Install on macOS

The repository includes the build script. Run `./build-macos.sh` from the repository
folder to create `dist/macos/SmilesPopup.dmg`. See **Build from source on macOS** below
for the Python requirement.

1. In Finder, open `dist/macos`, double-click `SmilesPopup.dmg`, and drag **SmilesPopup**
   onto **Applications**.
2. Eject the disk image, then open **SmilesPopup** from Applications. Look for the hexagon
   in the menu bar.
3. Select a SMILES and press **Control+Option+S**. If SmilesPopup asks to enable
   selection capture, click **Open Accessibility Settings** and turn on SmilesPopup.
   If it is missing from the list, click **+** and select `SmilesPopup.app` from
   Applications. Return to your document and press the shortcut again. If it doesn't respond, choose **Relaunch SmilesPopup** from the menu bar menu.

The built app includes Python and RDKit. Once you have the disk image, installation
and use require only Finder and System Settings.

### Use on macOS

- To request Accessibility access later, choose **Enable Selection Capture…** in the menu.
- You can also copy a SMILES with **Command+C** and choose **Show Structure from Clipboard**
  from the menu without granting Accessibility access.
- The app first reads the selection through Accessibility. If the active app does not
  expose its selection, SmilesPopup tries Command+C and restores the previous pasteboard
  when it can. If capture fails, the shortcut shows an error. To use something you copied
  manually, choose **Show Structure from Clipboard**.
- The menu includes clipboard watching, molecular properties, and **Start at Login**.
  **Edit Settings…** opens `~/Library/Application Support/SmilesPopup/settings.json`.
  Restart after changing the shortcut. Use combinations such as `ctrl+option+s` or
  `cmd+shift+f9`. Letter and number shortcuts use physical ANSI key positions.

### Build from source on macOS

On macOS 13 or later, run `./build-macos.sh` with Python 3.13 available as
`python3`, or set `PYTHON` to its path. The script creates
`dist/macos/SmilesPopup.dmg` and `dist/macos/SmilesPopup.app`. The local build is
ad hoc signed and targets the architecture of the build Python.

To try a popup directly after building, run
`.venv-macos/bin/python smiles_popup_macos.py --demo "CCO"`.

### Uninstall on macOS

Click the hexagon in the menu bar, choose **Uninstall SmilesPopup…**, and confirm
**Move to Trash**. SmilesPopup removes any Start at Login registration, moves its
app bundle to the Trash, and quits.

You can also choose **Quit SmilesPopup** and move the app to the Trash in Finder.
To remove saved settings and logs, move `~/Library/Application Support/SmilesPopup`
to the Trash. To revoke permission, remove SmilesPopup from
**System Settings → Privacy & Security → Accessibility**.

## License

MIT. Structure drawing by [RDKit](https://www.rdkit.org) (BSD).
