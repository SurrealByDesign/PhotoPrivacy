@echo off
rem SPDX-License-Identifier: MPL-2.0
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" goto setup
if not exist ".venv\exiftool-13.68_64\exiftool.exe" goto setup
start "" ".venv\Scripts\pythonw.exe" -E -s -B "%~dp0app.py"
exit /b 0
:setup
echo Run Setup-PhotoPrivacy.cmd once, then open this launcher again.
pause
exit /b 1
