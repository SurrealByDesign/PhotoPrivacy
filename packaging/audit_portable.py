"""Audit a built release's payload against its ZIP, vendor, and archive inputs."""
import argparse
from collections import defaultdict
import hashlib
import io
import json
import marshal
from pathlib import Path
import sqlite3
from types import CodeType
from zipfile import ZipFile

import pefile
from PyInstaller.archive.readers import CArchiveReader

from build_portable import EXIF_OMITTED, NAME, PROJECT, VERSION, digest


def sha_stream(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def inspect_code(code):
    if isinstance(code, CodeType):
        require(not Path(code.co_filename).is_absolute(), "Absolute build path in compiled module")
        for constant in code.co_consts:
            inspect_code(constant)


def audit(release):
    folder = release / "PhotoPrivacy"
    exe = folder / "PhotoPrivacy.exe"
    internal = folder / "_internal"
    archive = release / f"{NAME}.zip"
    sha = digest(archive)
    checksum, filename = (release / f"{NAME}.sha256").read_text("ascii").split()
    require((checksum, filename) == (sha, archive.name), "ZIP checksum did not match")
    hashes = {}
    files = [p for p in folder.rglob("*") if p.is_file()]
    with ZipFile(archive) as bundle:
        require(set(bundle.namelist()) == {p.relative_to(release).as_posix() for p in files},
                "ZIP and loose release have different inventories")
        for path in files:
            name = path.relative_to(release).as_posix()
            hashes[name] = digest(path)
            with bundle.open(name) as member:
                require(sha_stream(member) == hashes[name], f"ZIP member mismatch: {name}")
            require(path.suffix.lower() not in {".py", ".pdb", ".whl", ".pyc", ".cmd", ".bat", ".ps1"},
                    f"Development file in release: {name}")
            require(not set(path.relative_to(folder).parts) & {"checkpoints", "screenshots", "tests",
                                                               "__pycache__", ".venv", "demo-launcher"},
                    f"Development folder in release: {name}")

    # Look for this workstation's two identifying path prefixes, including in
    # compiled modules. Preserve upstream copyright and attribution metadata.
    markers = {str(path).lower().replace("\\", slash).encode(codec)
               for path in [PROJECT, Path.home()] for slash in ["\\", "/"]
               for codec in ["utf8", "utf-16le"]}
    tail_size = max(map(len, markers)) - 1

    def inspect_bytes(stream, name):
        trailing = b""
        while chunk := stream.read(1024 * 1024):
            data = trailing + chunk.lower()
            require(not any(value in data for value in markers), f"Development path found in {name}")
            trailing = data[-tail_size:]

    for path in files:
        with path.open("rb") as stream:
            inspect_bytes(stream, path.name)
    archive_reader = CArchiveReader(str(exe))
    pyz = archive_reader.open_embedded_archive("PYZ.pyz")
    for required in ("PIL.JpegImagePlugin", "PIL.PngImagePlugin", "PIL.IcoImagePlugin",
                     "PIL.ImageCms", "PIL.ImageTk", "heic_photo", "heif_file", "wic_decoder", "app", "batch_engine", "places"):
        require(required in pyz.toc, f"Missing runtime module {required}")
    for name in archive_reader.toc:
        if archive_reader.toc[name][-1] in ("s", "m", "M"):
            raw = archive_reader.extract(name)
            inspect_bytes(io.BytesIO(raw), name)
            inspect_code(marshal.loads(raw))
    for name in pyz.toc:
        require(name.split(".")[0] not in {"pip", "pytest", "setuptools", "PyInstaller", "tests"},
                f"Build module in release: {name}")
        raw = pyz.extract(name, raw=True)
        if raw:
            inspect_bytes(io.BytesIO(raw), name)
            inspect_code(marshal.loads(raw))
    with ZipFile(internal / "base_library.zip") as library:
        for name in library.namelist():
            raw = library.read(name)
            inspect_bytes(io.BytesIO(raw), name)
            if name.endswith(".pyc"):
                inspect_code(marshal.loads(raw[16:]))

    with ZipFile(PROJECT / "vendor/exiftool-13.68_64.zip") as upstream:
        expected = set()
        for item in upstream.infolist():
            if item.is_dir():
                continue
            relative = Path(*Path(item.filename).parts[1:])
            if relative.name == "exiftool(-k).exe":
                relative = relative.with_name("exiftool.exe")
            if relative.as_posix() in EXIF_OMITTED:
                continue
            expect = "PhotoPrivacy/_internal/exiftool/" + relative.as_posix()
            expected.add(expect)
            with upstream.open(item) as stream:
                require(sha_stream(stream) == hashes.get(expect), f"ExifTool differs from vendor: {relative}")
        require(expected == {n for n in hashes if n.startswith("PhotoPrivacy/_internal/exiftool/")},
                "Extra files in bundled ExifTool")
    for relative in ("catalog/places.sqlite3", "catalog/devices.json", "native/win_drop.dll",
                     "native/PhotoPrivacy.ico", "native/metadata_reader.exe"):
        require(digest(PROJECT / relative) == digest(internal / relative), f"Asset differs: {relative}")
    # Windows decodes HEIC. No codec library is present, by file name, module name or embedded symbol.
    codecs = ("heif", "de265", "x265", "x264", "kvazaar", "aom", "dav1d", "svtav1", "openh264", "avcodec", "ffmpeg")
    names = [n.rsplit("/", 1)[-1].lower() for n in hashes if not n.endswith((".pm", ".pl", ".txt"))]
    found = [n for n in [*names, *map(str.lower, pyz.toc)] if any(codec in n for codec in codecs) and n != "heif_file"]
    require(not found, f"Unexpected codec library: {found}")
    for path in files:
        if path.suffix.lower() in {".dll", ".exe", ".pyd"}:
            data = path.read_bytes().lower()
            require(not any(m in data for m in (b"libde265", b"de265_", b"libheif", b"heif_context", b"avcodec")),
                    f"Codec library code in {path.name}")
    database = (internal / "catalog/places.sqlite3").resolve().as_uri()
    with sqlite3.connect(database + "?immutable=1&mode=ro", uri=True) as db:
        places, = db.execute("SELECT COUNT(*) FROM places").fetchone()
        require(places == 241894, "Geographic inventory mismatch")
    pe = pefile.PE(str(exe))
    require(pe.FILE_HEADER.Machine == 0x8664 and pe.OPTIONAL_HEADER.Subsystem == 2,
            "Executable must be x64 with Windows GUI subsystem")
    manifest, = [item.directory.entries[0].directory.entries[0].data.struct
                 for item in pe.DIRECTORY_ENTRY_RESOURCE.entries if item.id == 24]
    require(b'asInvoker' in pe.get_data(manifest.OffsetToData, manifest.Size), "Elevation manifest mismatch")
    version = {key.decode(): value.decode() for resource in pe.FileInfo[0]
               if resource.Key == b"StringFileInfo" for group in resource.StringTable
               for key, value in group.entries.items()}
    require(version.get("ProductName") == "PhotoPrivacy" and version.get("ProductVersion") == VERSION
            and version.get("FileVersion") == VERSION, "Incorrect executable version or product name")
    require(not version.get("CompanyName"), "Unexpected executable publisher")
    icon_resources, = [item.directory.entries for item in pe.DIRECTORY_ENTRY_RESOURCE.entries if item.id == 3]
    require(len(icon_resources) == 7, "Expected seven Windows shell icon sizes")
    pe.close()
    helper = pefile.PE(str(internal / "native/metadata_reader.exe"))
    require(helper.FILE_HEADER.Machine == 0x8664 and helper.DIRECTORY_ENTRY_BASERELOC
            and helper.OPTIONAL_HEADER.DllCharacteristics & 0x160 == 0x160,
            "Metadata reader is missing its x64 relocation or protection flags")
    require({entry.dll.lower() for entry in helper.DIRECTORY_ENTRY_IMPORT} == {b"kernel32.dll", b"msvcrt.dll"},
            "Unexpected metadata reader import")
    helper_manifest, = [item.directory.entries[0].directory.entries[0].data.struct
                        for item in helper.DIRECTORY_ENTRY_RESOURCE.entries if item.id == 24]
    require(b"UTF-8</activeCodePage>" in helper.get_data(helper_manifest.OffsetToData, helper_manifest.Size),
            "Metadata helper is missing the UTF-8 process manifest")
    helper.close()
    duplicates = defaultdict(list)
    for name, sha256 in hashes.items():
        duplicates[sha256].append(name)
    duplicate_bytes = sum((len(names) - 1) * (release / names[0]).stat().st_size
                          for names in duplicates.values() if len(names) > 1)
    return dict(sha256=sha, zip_bytes=archive.stat().st_size, exe_bytes=exe.stat().st_size,
                extracted_bytes=sum(p.stat().st_size for p in files), files=len(files),
                upstream_exiftool_files=len(expected), geographic_records=places,
                python_archive_modules=len(pyz.toc), duplicate_payload_bytes=duplicate_bytes)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release", nargs="?", type=Path, default=PROJECT / "releases" / VERSION)
    print(json.dumps(audit(parser.parse_args().release.resolve()), indent=2))
# SPDX-License-Identifier: MPL-2.0
