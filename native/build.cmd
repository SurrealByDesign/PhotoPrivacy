@echo off
rem SPDX-License-Identifier: MPL-2.0
rem Build both helpers with the x64 GCC in Strawberry Perl 5.32.1.1.
rem Optional argument: the folder that contains gcc.exe.
setlocal
if not "%~1"=="" set "PATH=%~f1;%PATH%"
pushd "%~dp0"
set "compile=-std=gnu11 -Os -Wall -Wextra -Werror -D_WIN32_WINNT=0x0A00 -DMINGW_HAS_SECURE_API=1 -static-libgcc -s"
set "harden=-Wl,--dynamicbase,--nxcompat,--high-entropy-va,--no-insert-timestamp"
set "manifest=%TEMP%\PhotoPrivacy_reader_manifest.o"
windres metadata_reader.rc "%manifest%" || goto failed
gcc %compile% metadata_reader.c "%manifest%" -o metadata_reader.exe -pie %harden% -Wl,-e,mainCRTStartup || goto failed
gcc %compile% -Wno-cast-function-type -shared win_drop.c -o win_drop.dll %harden% -luser32 -lshell32 -lcomctl32 || goto failed
del "%manifest%"
popd
exit /b 0
:failed
popd
exit /b 1
