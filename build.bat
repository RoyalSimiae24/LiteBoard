@echo off
REM Builds LiteBoard into dist\LiteBoard\LiteBoard.exe
REM Needs Python 3.12 from python.org (tick "Add python.exe to PATH") or:  winget install Python.Python.3.12
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py -3.12) || (set PY=python)
%PY% -m venv .venv || goto :fail
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt pyinstaller || goto :fail
REM pyrnnoise only provides the RNNoise DLL; skip its heavy extra dependencies
pip install --no-deps pyrnnoise==0.4.6 || goto :fail
pyinstaller --noconfirm --clean --onedir --windowed --name LiteBoard --icon assets\icon.ico ^
  --add-data "liteboard\web;web" ^
  --collect-binaries pyrnnoise ^
  --hidden-import pystray._win32 ^
  --exclude-module tkinter --exclude-module matplotlib --exclude-module scipy ^
  run_liteboard.py || goto :fail
echo.
echo Done!  Your app is in  dist\LiteBoard\LiteBoard.exe
pause
exit /b 0
:fail
echo.
echo Build failed - scroll up for the error.
pause
exit /b 1
