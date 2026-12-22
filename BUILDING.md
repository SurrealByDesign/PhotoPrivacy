# Build on Windows x64

Use a clean checkout in a writable folder. Keep the bytes as checked out. The repository disables Git text conversion to protect pinned catalogs, source bytes and Windows scripts. The application runs offline. Only the developer dependency download below needs a connection.

## First setup

Install Windows x64 CPython 3.12.10 with Tk, pip, venv and the Windows py launcher. The native helpers use the GCC compiler in [Strawberry Perl 5.32.1.1 x64](https://strawberryperl.com/release-notes/5.32.1.1-64bit.html). Extract its ZIP or portable edition anywhere, and pass its `c\bin` folder to the native build. From a Command Prompt at the repository root run each command, stopping on any error.

```cmd
py -3.12 -V
py -3.12 -B tools\get_inputs.py
py -3.12 -B tools\get_inputs.py --offline
native\build.cmd C:\strawberry\c\bin
py -3.12 -B tools\build_heif.py
Setup-PhotoPrivacy.cmd
.venv\Scripts\python.exe -B tools\build_places.py
Start-PhotoPrivacy.cmd
```

The input tool reads the [wheel lock](packaging/requirements-win-x64.txt) and selects each wheel by SHA-256 using PyPI metadata. It also checks [ExifTool for Windows](https://sourceforge.net/projects/exiftool/files/exiftool-13.68_64.zip/download). For an offline build transfer your own verified `vendor` and `packaging/wheels` folders and start at the offline check. Never change a digest to work around a failure. Check the version and restore the original input in a new checkout.

[Native build notes](native/README.md) describe the two local helpers. [The decoder build](tools/build_heif.py) compiles libde265, libheif and the pillow-heif extension from pinned source, without an encoder, and checks the resulting wheel against its lock entry. It takes several minutes. Setup installs Pillow and the decoder and unpacks the separate reader runtime in `.venv`. The geographic build uses the included [snapshot](catalog/places-source/README.md). Expect 241,894 rows. The [device catalog](catalog/device-sources.md) is included and needs no download or build step.

## Local portable build

The [release page](https://github.com/SurrealByDesign/PhotoPrivacy/releases) has a ready-made ZIP. To build it yourself, close the app and run the following.

```cmd
Build-Portable.cmd
.packaging-venv\Scripts\python.exe -B packaging\audit_portable.py
certutil.exe -hashfile releases\1.0.0-rc9\PhotoPrivacy-Windows-x64-1.0.0-rc9.zip SHA256
```

The builder creates a separate environment, checks dependency, helper and catalog hashes, freezes a one-folder program and verifies each ZIP member. The build pins timestamps and hash seed. The audit checks resources, paths, inventory and the ExifTool payload. Use `Build-Portable.cmd --release-root rebuild` for a separate output tree. Different compilers or SQLite versions can produce different bytes. Investigate mismatches before using a result.

On Windows 11, a build from the release tag with the tools above should match the published SHA-256. On other Windows versions the ZIP can contain additional system runtime files. If you share a package, include the reader and HEIC source archives from the release page, or your own equivalent, and keep the `LICENSES` folder. [Run the tests](TESTING.md).

## Sharing modified versions

You may use, inspect, modify and redistribute the covered source under [MPL-2.0](LICENSE). Keep notices, and make covered source, including your changes to covered files, available when distributing executable versions. Tell recipients how to get that source promptly, at no more than the cost of distribution. Do not restrict their MPL rights. Other files and dependencies retain [their own terms](THIRD-PARTY-NOTICES.md), so the application source alone does not meet every obligation for a binary.
