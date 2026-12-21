@echo off
rem SPDX-License-Identifier: MPL-2.0
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto install
py -3.12 -m venv ".venv"
if errorlevel 1 goto failed
:install
".venv\Scripts\python.exe" -E -s -B "setup_local.py"
if errorlevel 1 goto failed
exit /b 0
:failed
echo Setup requires 64-bit Python 3.12 with Tk, pip, and the Windows py launcher.
pause
exit /b 1
