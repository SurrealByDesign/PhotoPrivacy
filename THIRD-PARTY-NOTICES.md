# Components and credits

[Original application source](LICENSE) is MPL-2.0. Keep all upstream notices in their original form. The repository contains build inputs and notice copies. Setup obtains third-party executables separately.

- [CPython and Microsoft components](licenses/Python.txt), [Tcl](packaging/notices/Tcl.txt), [Tk](licenses/Tk.txt), [Pillow and codecs](licenses/Pillow.txt), [OpenSSL](packaging/notices/OpenSSL.txt), [PyInstaller and exception](licenses/PyInstaller.txt).
- [Perl Artistic License](packaging/notices/Perl-Artistic.txt), [launcher CC0](licenses/CC0.txt), [Brotli](licenses/Brotli.txt) and the [Perl extension’s bundled Brotli notice](licenses/Brotli-Perl.txt) and [package credits](packaging/notices/Third-party.txt).
- [Catalog sources](docs/DATA.md) and [icon grant](native/ICON-LICENSE.txt). Screenshots and fictional examples are separate presentation material. The source license does not grant rights to third-party content.

**GNU libraries.** The Perl runtime and both native helpers use GCC 8.3.0 runtime code under the [runtime exception](licenses/GCC-Exception.txt) to the [GPL](licenses/GPL-3.0.txt), with [MinGW-w64 and winpthreads](packaging/notices/MinGW-w64.txt) code under permissive terms. The packaged reader leaves out the optional GNU MP module.

**HEIC decoder.** [pillow-heif](https://github.com/bigcat88/pillow_heif) 1.9.0 uses the BSD 3-Clause license. [libheif](https://github.com/strukturag/libheif) 1.23.7 and [libde265](https://github.com/strukturag/libde265) 1.1.3 use the [LGPL, version 3 or later](licenses/LGPL-3.0.txt). [The build script](tools/build_heif.py) compiles the unmodified source without any HEVC encoder. The two libraries stay separate files, so you can replace them. Each release provides their source beside the application ZIP. See the [decoder notices](packaging/notices/HEIC-decoder.txt).

**HEVC patents.** HEIC photos use HEVC compression, which is covered by patents in some countries. The software licenses above do not include licenses to those patents, and PhotoPrivacy does not provide any. Companies that redistribute or sell the app should check whether they need one.

**Source for the metadata reader.** Each release provides ExifTool, Perl and module source as a separate download beside the application ZIP. See [the release](https://github.com/SurrealByDesign/PhotoPrivacy/releases/tag/v1.0.0-rc9).

PhotoPrivacy 1.0.0-rc9 includes software and data from other authors. Their own terms apply independently. Keep the extracted application folder intact. The files below are inside its **LICENSES** folder unless otherwise noted. You can also open **Help → About PhotoPrivacy**.

## Local place and device information

Place data © [GeoNames contributors](https://www.geonames.org/), licensed under [Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/). PhotoPrivacy combines and filters records, normalizes names, builds search indexes and adds place labels. Some U.S. labels use the [U.S. Census Bureau 2026 National Places Gazetteer](https://www.census.gov/geographies/reference-files/time-series/geo/gazetteer-files.html). See `GeoNames-and-Census.md`, `GeoNames-source-manifest.json` and `CC-BY-4.0.txt`.

Device presets draw on camera fields read from samples in the [ExifTool Meta Information Repository](https://exiftool.org/sample_images.html) by Phil Harvey and contributors and from photos on [Wikimedia Commons](https://commons.wikimedia.org/), with selected model names from [Google Play supported devices](https://support.google.com/googleplay/answer/1727131). See `Device-sources.md` for credits, source links and matching details. Those photographs are excluded. The practice pictures are synthetic.

## Images and text

This software is based in part on the work of the Independent JPEG Group.
Portions of this software are copyright © 2026 The FreeType Project
(https://freetype.org). All rights reserved.

Pillow 13.0.0 includes the Python Imaging Library. `Pillow.txt` contains the imaging and codec notices, including libjpeg-turbo, FreeType, HarfBuzz, Little CMS, Brotli, libpng, OpenJPEG, TIFF, XZ and zlib-ng. Included credits also cover optional components. PhotoPrivacy uses it for still JPEG and PNG images.

```
The Python Imaging Library (PIL) is

    Copyright © 1997-2011 by Secret Labs AB
    Copyright © 1995-2011 by Fredrik Lundh and contributors

Pillow is the friendly PIL fork. It is

    Copyright © 2010 by Jeffrey 'Alex' Clark and contributors

Like PIL, Pillow is licensed under the open source MIT-CMU License:

By obtaining, using, and/or copying this software and/or its associated
documentation, you agree that you have read, understood, and will comply
with the following terms and conditions:

Permission to use, copy, modify and distribute this software and its
documentation for any purpose and without fee is hereby granted,
provided that the above copyright notice appears in all copies, and that
both that copyright notice and this permission notice appear in supporting
documentation, and that the name of Secret Labs AB or the author not be
used in advertising or publicity pertaining to distribution of the software
without specific, written prior permission.

SECRET LABS AB AND THE AUTHOR DISCLAIMS ALL WARRANTIES WITH REGARD TO THIS
SOFTWARE, INCLUDING ALL IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS.
IN NO EVENT SHALL SECRET LABS AB OR THE AUTHOR BE LIABLE FOR ANY SPECIAL,
INDIRECT OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES WHATSOEVER RESULTING FROM
LOSS OF USE, DATA OR PROFITS, WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE
OR OTHER TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH THE USE OR
PERFORMANCE OF THIS SOFTWARE.
```

## Application components

| Component | Where to find the terms |
| --- | --- |
| CPython 3.12.10, standard library and Windows runtime | `Python.txt` includes Python Software Foundation, historical, Microsoft Distributable Code, bzip2 and libffi terms. `Microsoft-Runtime.txt` lists the conditions for Microsoft's code. |
| Tcl and Tk 8.6.15 | `Tcl.txt`, `Tk.txt` and the notices in the Tk resources |
| OpenSSL 3.0.16 and other native support | `OpenSSL.txt` (Apache 2.0), `Third-party.txt` for Expat, Unicode, libmpdec and zlib. [SQLite](https://www.sqlite.org/copyright.html) is in the public domain. |
| PyInstaller 6.22.3 | `PyInstaller.txt` includes the GPL, bootloader exception and Apache 2.0 hook terms. |

## Reading photo details

[ExifTool 13.68](https://github.com/exiftool/exiftool) © Phil Harvey, under the same terms as Perl. The Windows distribution includes components from [Strawberry Perl 5.32.1.1 x64](https://strawberryperl.com/release-notes/5.32.1.1-64bit.html) and the CC0 Windows launcher by Oliver Betz. See `Perl-Artistic.txt`, `Perl-modules.txt` and `Third-party.txt`, which also lists the differences from the standard package. Standard versions are available from [ExifTool](https://exiftool.org/), [Perl](https://github.com/Perl/perl5/tree/v5.32.1) and [Strawberry Perl](https://strawberryperl.com/releases.html).

The launcher is named `exiftool.exe` in this package. A separate PhotoPrivacy reader uses the Perl interpreter to inspect files. The package includes selected runtime files and modules from the Strawberry distribution.

Keep `_internal/exiftool/exiftool_files/` intact, including `readme_windows.txt`, `LICENSE`, the modules and `Licenses_Strawberry_Perl.zip`. The nested archive includes GNU runtime and exception texts, MinGW-w64, winpthreads and XZ information. Modules and native libraries retain their individual terms.

## Fonts and artwork

Windows supplies Segoe UI. No font files are included. The original PhotoPrivacy mark and outline icons, including those visible in the screenshots, carry the following grant from `Artwork.txt`. It applies only to those designs.

```
Permission is granted, free of charge, to anyone to use, copy, modify,
publish, distribute, sublicense and sell copies of these icon designs,
including in packaged applications, provided this notice accompanies copies
or substantial portions of the designs.

The artwork is provided "as is", without warranty of any kind. The authors
are not liable for any claim, damages or other liability arising from its use.
```
