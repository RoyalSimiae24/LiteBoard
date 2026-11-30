@echo off
REM Runs LiteBoard without building an exe (after build.bat has created .venv once)
cd /d "%~dp0"
call .venv\Scripts\activate.bat
start "" pythonw run_liteboard.py
