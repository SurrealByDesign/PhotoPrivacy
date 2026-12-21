@echo off
rem SPDX-License-Identifier: MPL-2.0
setlocal
if exist "%~dp0.venv\Scripts\python.exe" (
  "%~dp0.venv\Scripts\python.exe" -I -B "%~dp0packaging\build_portable.py" %*
) else (
  py -3.12 -I -B "%~dp0packaging\build_portable.py" %*
)
exit /b %errorlevel%
