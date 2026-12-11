@echo off
REM ---------------------------------------------------------------
REM  SmilesPopup - one-click build.
REM  Creates a private Python environment in .venv, installs RDKit etc.,
REM  tests the popup, then builds dist\SmilesPopup\SmilesPopup.exe
REM ---------------------------------------------------------------
setlocal
cd /d "%~dp0"

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
  echo Python 3.10+ was not found. Install it from python.org ^(tick "Add to PATH"^) and run this again.
  pause & exit /b 1
)
%PY% --version

if not exist ".venv\Scripts\python.exe" (
  echo Creating virtual environment...
  %PY% -m venv .venv || (echo venv creation failed & pause & exit /b 1)
)
set "VPY=.venv\Scripts\python.exe"

echo Installing packages (RDKit is ~30 MB)...
"%VPY%" -m pip install --upgrade pip >nul
"%VPY%" -m pip install rdkit pillow pystray pyinstaller || (echo pip install failed & pause & exit /b 1)

echo.
echo Quick test: a popup with tofacitinib should appear. Close it with Esc or the X.
"%VPY%" smiles_popup.py --demo || (echo Demo failed - see the error above & pause & exit /b 1)

echo.
echo Building SmilesPopup.exe ...
".venv\Scripts\pyinstaller.exe" --noconfirm --clean --windowed ^
  --name SmilesPopup --icon icon.ico ^
  --hidden-import pystray._win32 ^
  --collect-all rdkit ^
  smiles_popup.py || (echo Build failed & pause & exit /b 1)

echo.
echo ===============================================================
echo  Done:  %~dp0dist\SmilesPopup\SmilesPopup.exe
echo  Start it, then select a SMILES anywhere and press Ctrl+Alt+S.
echo  Tray menu: "Start with Windows" to keep it running.
echo ===============================================================
pause
