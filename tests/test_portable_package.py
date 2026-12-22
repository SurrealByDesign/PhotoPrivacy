"""Desktop identity, startup diagnostics, and the exact shipping ZIP."""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch
import zipfile

from PIL import Image

from app import App
from identity import APP_NAME, ICON_PATH, VERSION, acknowledgments_path
from inspector import all_metadata
from portable_start import check_installation

PROJECT = Path(__file__).resolve().parents[1]
RELEASE = PROJECT / "releases" / VERSION
FOLDER = RELEASE / APP_NAME
ZIP = RELEASE / f"{APP_NAME}-Windows-x64-{VERSION}.zip"


def sha(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()


class PortableIdentityTests(unittest.TestCase):
    def test_icon_contains_all_shell_sizes(self):
        with Image.open(ICON_PATH) as image:
            self.assertEqual(image.ico.sizes(), {(size, size) for size in (16, 24, 32, 48, 64, 128, 256)})
            for size in image.ico.sizes():
                pixels = image.ico.getimage(size)
                self.assertEqual(pixels.size, size)
                self.assertEqual(pixels.mode, "RGBA")
                # Lanczos can leave one alpha level in a nominally transparent corner.
                self.assertLessEqual(pixels.getpixel((0, 0))[-1], 2)
                self.assertEqual(pixels.getpixel((size[0] // 2, size[1] // 2))[-1], 255)

    def test_app_identity_and_license_folder_follow_relocation(self):
        with tempfile.TemporaryDirectory(prefix="Portable Å ") as tmp:
            relocated = Path(tmp) / APP_NAME
            with patch.object(sys, "frozen", True, create=True), patch.object(
                    sys, "executable", str(relocated / "PhotoPrivacy.exe")):
                self.assertEqual(acknowledgments_path(), relocated / "LICENSES")
            root = tk.Tk()
            app = App(root, settings_path=Path(tmp) / "prefs.json")
            self.addCleanup(app.close)
            app.show_help()
            app.show_about()
            root.update()
            self.assertEqual(root.title(), APP_NAME)
            self.assertEqual(app.about_window.title(), "About PhotoPrivacy")
            frame, = app.about_window.winfo_children()
            labels = [child.cget("text") for child in frame.winfo_children() if child.winfo_class() == "TLabel"]
            self.assertIn(f"Version {VERSION}", labels)
            self.assertTrue(any("offline" in text for text in labels))

    def test_incomplete_extraction_identifies_component(self):
        with tempfile.TemporaryDirectory() as temp, self.assertRaisesRegex(ValueError, "Application artwork"):
            check_installation(Path(temp), Path(temp))


@unittest.skipUnless(ZIP.is_file(), "Build the Windows release ZIP to exercise its contents.")
class PortableReleaseTests(unittest.TestCase):
    def test_archive_inventory_content_and_checksum(self):
        checksum = ZIP.with_suffix(".sha256").read_text("ascii").strip().split()
        with ZIP.open("rb") as stream:
            self.assertEqual(checksum, [sha(stream), ZIP.name])
        with zipfile.ZipFile(ZIP) as bundle:
            names = bundle.namelist()
            extracted = {path.relative_to(RELEASE).as_posix() for path in FOLDER.rglob("*") if path.is_file()}
            self.assertEqual(set(names), extracted)
            self.assertEqual(len(names), len({name.casefold() for name in names}))
            for name in names:
                self.assertEqual(PurePosixPath(name).parts[0], APP_NAME)
                self.assertNotIn("..", PurePosixPath(name).parts)
                with bundle.open(name) as stored, (RELEASE / name).open("rb") as loose:
                    self.assertEqual(sha(stored), sha(loose), name)
            for prefix in ("tests", ".venv", "screenshots", "checkpoints", "vendor", "tools",
                           "__pycache__", ".git", "demo-launcher", "packaging"):
                self.assertFalse(any(name.startswith(f"{APP_NAME}/{prefix}/") for name in names))
            self.assertFalse(any(name.endswith((".pdb", ".whl", ".pyc")) for name in names))

    def test_frozen_catalogs_identity_and_readonly_data(self):
        installed = FOLDER / "_internal"
        check_installation(installed, FOLDER)
        for name in ("devices.json", "places.sqlite3"):
            with (installed / "catalog" / name).open("rb") as frozen, (PROJECT / "catalog" / name).open("rb") as orig:
                self.assertEqual(sha(frozen), sha(orig))
        self.assertEqual(len(json.loads((installed / "catalog/devices.json").read_text("utf-8"))["devices"]), 198)
        db = sqlite3.connect((installed / "catalog/places.sqlite3").as_uri() + "?mode=ro&immutable=1", uri=True)
        try:
            self.assertEqual(db.execute("SELECT count(*) FROM places").fetchone()[0], 241894)
            self.assertEqual(db.execute("PRAGMA quick_check").fetchone()[0], "ok")
        finally:
            db.close()
        with (FOLDER / "PhotoPrivacy.exe").open("rb") as exe:
            exe.seek(0x3c)
            offset, = struct.unpack("<I", exe.read(4))
            exe.seek(offset)
            self.assertEqual(exe.read(6), b"PE\0\0\x64\x86")  # AMD64
            exe.seek(offset + 24 + 68)
            self.assertEqual(struct.unpack("<H", exe.read(2))[0], 2)  # WINDOWS_GUI
        for name in ("Python.txt", "Microsoft-Runtime.txt", "PhotoPrivacy-MPL-2.0.txt", "Perl-Artistic.txt",
                     "Perl-modules.txt", "GCC-Exception.txt", "GPL-3.0.txt", "LGPL-3.0.txt", "HEIC-decoder.txt", "MinGW-w64.txt", "Brotli.txt"):
            self.assertTrue((FOLDER / "LICENSES" / name).stat().st_size, name)
        # The reader keeps its arithmetic modules and leaves out only the optional GNU MP backend.
        library = installed / "exiftool/exiftool_files/lib"
        self.assertTrue((library / "Math/BigInt/Calc.pm").is_file())
        self.assertFalse([path for path in library.rglob("GMP*")])

    def test_startup_explains_a_truncated_place_database(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Only the place-catalog header is relevant to this preflight fixture.
            replica = Path(tmp)
            for path in ("libheif.dll", "libde265.dll", "native/PhotoPrivacy.ico", "native/win_drop.dll", "native/metadata_reader.exe", "catalog/devices.json",
                         "exiftool/exiftool.exe", "exiftool/exiftool_files/perl.exe",
                         "exiftool/exiftool_files/perl532.dll", "exiftool/exiftool_files/exiftool.pl",
                         "exiftool/exiftool_files/lib/Image/ExifTool.pm"):
                dest = replica / path
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(b"x")
            (replica / "catalog/places.sqlite3").write_bytes(b"SQLite format 3\0" + bytes(100))
            with self.assertRaisesRegex(ValueError, "place catalog is damaged"):
                check_installation(replica, FOLDER)

    def test_bundled_reader_under_non_ansi_install_and_image_names(self):
        with tempfile.TemporaryDirectory(prefix="Portable Unicode ") as directory:
            folder = Path(directory)
            reader = folder / "Desktop 東京" / "_internal" / "exiftool"
            shutil.copytree(FOLDER / "_internal/exiftool", reader)
            host = reader.parent / "native/metadata_reader.exe"
            host.parent.mkdir()
            shutil.copyfile(FOLDER / "_internal/native/metadata_reader.exe", host)
            photo = folder / "簡報 Łódź.png"
            shutil.copyfile(PROJECT / "demo-launcher/employee-directory.png", photo)
            with patch("inspector.READER", host):
                rows, _ = all_metadata(photo, include_binary=False)
            fields = {(group, name): value for group, name, value in rows}
            self.assertTrue(any(name == "Model" and value == "DeskCam Test"
                                for (_, name), value in fields.items()))
            self.assertTrue(any(name == "GPSLatitude" for _, name in fields))

    def test_reader_supports_relocation_and_accepts_only_one_photo(self):
        helper = FOLDER / "_internal/native/metadata_reader.exe"
        with helper.open("rb") as exe:
            exe.seek(0x3c)
            offset, = struct.unpack("<I", exe.read(4))
            exe.seek(offset + 22)
            self.assertFalse(struct.unpack("<H", exe.read(2))[0] & 1)  # Relocations retained.
            exe.seek(offset + 24 + 70)
            self.assertTrue(struct.unpack("<H", exe.read(2))[0] & 0x40)  # DYNAMIC_BASE
        source = PROJECT / "demo-launcher/employee-directory.png"
        before = source.read_bytes()
        for args, data in ((["--write"], str(source)), ([], str(source) + "\n" + str(source)),
                           ([], "relative.png")):
            result = subprocess.run([helper, *args], input=data.encode("utf-8"), capture_output=True,
                                    timeout=8, creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(result.stdout)
        self.assertEqual(source.read_bytes(), before)

    def test_damaged_extraction_displays_a_native_recovery_message(self):
        from tests.frozen_desktop import FrozenDesktop, wait

        def exercise(folder):
            with FrozenDesktop() as desktop:
                pid = desktop.start(folder / "PhotoPrivacy/PhotoPrivacy.exe", folder)
                window = wait(lambda: next((hwnd for hwnd, cls, title in desktop.windows(pid)
                              if cls == "#32770" and title == "PhotoPrivacy · Startup problem"), None),
                              "missing-catalog recovery dialog")
                messages = []

                @desktop.enum_callback
                def read(child, _):
                    messages.append(desktop.label(child))
                    return True

                desktop.user.EnumChildWindows(window, read, 0)
                desktop.user.PostMessageW(window, 0x0010, 0, 0)  # Close the native dialog.
                desktop.wait_for_exit(pid)
                self.assertTrue(any("Place catalog is missing" in msg and "Extract the entire" in msg
                                    for msg in messages), messages)

        with tempfile.TemporaryDirectory(prefix="Portable recovery ") as directory:
            folder = Path(directory)
            with zipfile.ZipFile(ZIP) as bundle:
                for name in bundle.namelist():
                    if name != "PhotoPrivacy/_internal/catalog/places.sqlite3":
                        bundle.extract(name, folder)
            # A thread that already owns Tk windows cannot switch Windows desktops.
            with ThreadPoolExecutor(max_workers=1) as runner:
                runner.submit(exercise, folder).result()
# SPDX-License-Identifier: MPL-2.0
