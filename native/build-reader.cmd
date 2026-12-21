@echo off
rem SPDX-License-Identifier: MPL-2.0
setlocal
pushd "%~dp0"
cl /nologo /std:c11 /O1 /MT /W4 /WX /guard:cf /Brepro /Fo:"%TEMP%\PhotoPrivacy_rc1_metadata_reader.obj" /Fe:metadata_reader.exe metadata_reader.c /link /Brepro /DYNAMICBASE /HIGHENTROPYVA /FIXED:NO /NXCOMPAT /guard:cf /MANIFEST:EMBED /MANIFESTINPUT:metadata_reader.manifest
set "result=%errorlevel%"
popd
exit /b %result%
