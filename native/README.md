# Windows file drops

`win_drop.dll` accepts Explorer's `WM_DROPFILES` messages for the application's top-level window. The native handler queues Windows-owned drop handles in memory. Tk polls that queue every 60 ms. Python reads the Unicode paths, releases each handle, and opens the batch. Detaching or destroying the window releases pending handles.

Both helpers import only Windows system libraries. Build them before setup.

## Build both helpers

Use the x64 GCC 8.3.0 in [Strawberry Perl 5.32.1.1](https://strawberryperl.com/release-notes/5.32.1.1-64bit.html). Give its folder as the argument, or omit the argument if `gcc` is already on your path.

```cmd
native\build.cmd C:\strawberry\c\bin
certutil -hashfile native\win_drop.dll SHA256
certutil -hashfile native\metadata_reader.exe SHA256
```

| File | SHA-256 |
| --- | --- |
| `win_drop.dll` | `53ad9dc97f9d5cb1e740182d57047c6a67b5759bfcce3bbf574251919488d733` |
| `metadata_reader.exe` | `54b9fb6d8c9adea856b1ac8120ebae883ab124339e3bb30b7b29ab7c79cb4259` |

The build is repeatable. Both files contain MinGW-w64 startup code and use the GCC runtime exception. See the [notices](../packaging/notices/MinGW-w64.txt).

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
high-entropy ASLR and NX.

The portable release includes the vendor's Perl and ExifTool files with their
notices. It leaves out one optional module, listed in the
[package credits](../packaging/notices/Third-party.txt).
