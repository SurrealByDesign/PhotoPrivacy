@echo off
rem SPDX-License-Identifier: MPL-2.0
setlocal
pushd "%~dp0"
call "%~dp0build-reader.cmd"
if errorlevel 1 (popd & exit /b 1)
cl /nologo /O1 /MT /W4 /WX /guard:cf /LD /Fo:"%TEMP%\native_drop_temp.obj" /Fe:win_drop.dll win_drop.c /link /Brepro /DYNAMICBASE /NXCOMPAT /IMPLIB:"%TEMP%\PhotoPrivacy_win_drop.lib" user32.lib shell32.lib comctl32.lib
set "result=%errorlevel%"
popd
exit /b %result%
