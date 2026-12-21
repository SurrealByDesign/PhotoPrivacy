# Build on Windows x64

Use a clean checkout in a writable folder. Keep the bytes as checked out. The repository disables Git text conversion to protect pinned catalogs, source bytes and Windows scripts. The application runs offline. Only the developer dependency download below needs a connection.

## First setup

Install Windows x64 CPython 3.12.10 with Tk, pip, venv and the Windows py launcher. For the native helpers use the x64 Native Tools Command Prompt for Visual Studio 2022 with C++ build tools, MSVC 14.44.35207 and Windows SDK 10.0.26100.0. Check your toolchain's terms. From that prompt at the repository root run each command, stopping on any error.

```cmd
py -3.12 -V
py -3.12 -B tools\get_inputs.py
py -3.12 -B tools\get_inputs.py --offline
native\build.cmd
Setup-PhotoPrivacy.cmd
.venv\Scripts\python.exe -B tools\build_places.py
Start-PhotoPrivacy.cmd
```

The input tool reads the [wheel lock](packaging/requirements-win-x64.txt) and selects each wheel by SHA-256 using PyPI metadata. It also checks [ExifTool for Windows](https://sourceforge.net/projects/exiftool/files/exiftool-13.68_64.zip/download). For an offline build transfer your own verified `vendor` and `packaging/wheels` folders and start at the offline check. Never change a digest to work around a failure. Check the version and restore the original input in a new checkout.

[Native build notes](native/README.md) describe the two local helpers. Setup installs Pillow and unpacks the separate reader runtime in `.venv`. The geographic build uses the included [snapshot](catalog/places-source/README.md). Expect 241,894 rows. The [public device catalog](catalog/device-sources.md) includes one preset and needs no download. The full RC7 catalog is omitted because redistribution rights for some sources are unclear. No additional catalog is needed to build or run the app.

## Local portable build

Close the app. From the same prompt run the following.

```cmd
Build-Portable.cmd
.packaging-venv\Scripts\python.exe -B packaging\audit_portable.py
certutil.exe -hashfile releases\1.0.0-rc7\PhotoPrivacy-Windows-x64-1.0.0-rc7.zip SHA256
```

The builder creates a separate environment, checks dependency, helper and catalog hashes, freezes a one-folder program and verifies each ZIP member. The build pins timestamps and hash seed. The audit checks resources, paths, inventory and the ExifTool payload. Use `Build-Portable.cmd --release-root rebuild` for a separate output tree. Different compilers or SQLite versions can produce different bytes. Investigate mismatches before using a result.

The output differs from the original RC7 package because of the [catalog change](SOURCE-ACCESS.md). It does not include the separate source and licensing materials. Keep local builds private pending distribution review. [Run the tests](TESTING.md).
