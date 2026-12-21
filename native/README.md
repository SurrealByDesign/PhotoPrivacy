# Windows file drops

`win_drop.dll` accepts Explorer's `WM_DROPFILES` messages for the application's top-level window. The native handler queues Windows-owned drop handles in memory. Tk polls that queue every 60 ms. Python reads the Unicode paths, releases each handle, and opens the batch. Detaching or destroying the window releases pending handles.

The RC7 DLL imports only Windows system libraries. Build both helpers locally before setup.

## Rebuild for development

In an x64 Native Tools Command Prompt for Visual Studio 2022, run these commands. The shipped binary used MSVC 14.44.35207 and Windows SDK 10.0.26100.0.

```cmd
cd native
cl /nologo /O1 /MT /W4 /WX /guard:cf /LD /Fo:"%TEMP%\native_drop_temp.obj" /Fe:win_drop.dll win_drop.c /link /Brepro /DYNAMICBASE /NXCOMPAT /IMPLIB:"%TEMP%\PhotoPrivacy_win_drop.lib" user32.lib shell32.lib comctl32.lib
dumpbin /exports /dependents win_drop.dll
certutil -hashfile win_drop.dll SHA256
```

Bundled DLL SHA-256 `af09878c433fb989035a0c232db81534168eecdb0f5b0e039810d54fd6e01a27`.

The native drop regression tests synthesize the same Windows message and handle format used by Explorer.

```cmd
cd ..
.venv\Scripts\python.exe -B -m unittest -v tests.test_windows_drop
```

## Read-only metadata helper

`metadata_reader.exe` hosts the bundled Perl interpreter through its public
`RunPerl` entry point. The only optional argument is `--binary`. Standard input
must contain one absolute UTF-8 photo path. The program constructs its fixed
ExifTool read options internally, suppresses user Perl configuration and
returns UTF-8 JSON on standard output. The application launches it with
redirected pipes and CREATE_NO_WINDOW.

The executable derives the Perl library directory from its own module location.
The source layout uses the pinned project-local ExifTool distribution. The
portable layout uses its sibling `../exiftool/exiftool_files`. It selects the
interpreter by absolute Unicode path and limits DLL lookup to system and
bundled libraries. The process-local UTF-8 manifest applies to older ANSI file
APIs inside the interpreter on Windows 11. The helper supports relocation,
high-entropy ASLR, NX and Control Flow Guard.

To reproduce the RC7 helper, open the same x64 Native Tools prompt
specified above. Build from the project root.

```cmd
native\build-reader.cmd
dumpbin /headers /dependents native\metadata_reader.exe
certutil -hashfile native\metadata_reader.exe SHA256
```

The RC7 wrapper before the SPDX comment had SHA-256
`e87c72a0d3f7350b80a93286677b3eeb972f8811bcd90e2020071a156f2e0029`.
The manifested helper's SHA-256 is
`c4ea7cef27d3719746b183e7e218d13da59d46e9711e92e7e82b61ee0ceff512`.
The vendor's Perl and ExifTool files are distributed unchanged with the
notices in the portable release.
