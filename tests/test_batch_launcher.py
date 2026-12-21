"""Exercise the shipped Windows launcher with mixed files and fresh metadata sessions."""

import hashlib
import os
from pathlib import Path
import tempfile
import unittest

from PIL import Image, ImageOps

from tests.fixtures import phone, tags
from tests.test_launcher_workflow import LauncherDesktop, prepare_driver, run_stage


def digest(path):
    return hashlib.sha256(path.read_bytes()).digest()


def descriptive(path):
    # ExifTool's File, JPEG/JFIF and PNG groups also describe encoding and dimensions.
    return {key: value for key, value in tags(path).items()
            if key.startswith(("GPS:", "IFD0:", "IFD1:", "ExifIFD:", "IPTC:", "XMP-", "Apple:"))
            or key.rsplit(":", 1)[-1] in ("Comment", "ThumbnailImage", "Warning")}


@unittest.skipUnless(os.name == "nt", "Exercises the Windows application launcher.")
class BatchLauncherTests(unittest.TestCase):
    def test_folder_clean_and_reopen_each_format_in_fresh_process(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            inputs, dest = folder / "Field collection", folder / "Published"
            nested = inputs / "Nested"
            nested.mkdir(parents=True)
            dest.mkdir()
            (inputs / "notes.txt").write_text("Unsupported fixture", encoding="utf-8")
            source = phone(folder)
            first = source.rename(inputs / "camera.JPG")
            second = nested / "camera.JPEG"
            # A mirrored source whose displayed dimensions differ from the phone's.
            mirror = Image.Exif()
            mirror[274] = 2
            with Image.open(first) as photo:
                photo.save(second, "JPEG", exif=mirror)
            png = inputs / "Équipe.PNG"
            Image.new("RGBA", (67, 59), (248, 3, 97, 0)).save(png)
            originals = {p: digest(p) for p in (first, second, png)}
            with Image.open(first) as image:
                expected_size = ImageOps.exif_transpose(image).size
            library = prepare_driver(folder, Path(__file__).with_name("batch_launcher.tcl"))
            with LauncherDesktop() as desktop:
                run_stage(desktop, folder, library, "batch")
                copies = {p.suffix.lower(): p for p in dest.glob("photo-*")}
                self.assertEqual(set(copies), {".jpg", ".jpeg", ".png"})
                self.assertEqual(len(list(dest.glob("photo-*"))), 3)
                protected = {p: digest(p) for p in copies.values()}
                for suffix, path in copies.items():
                    with self.subTest(suffix=suffix):
                        self.assertEqual(descriptive(path), {})
                        with Image.open(path) as im:
                            if suffix == ".png":
                                self.assertEqual(im.getextrema(), ((255, 255),)*3)
                            if suffix == ".jpg":
                                self.assertEqual(im.size, expected_size)
                            pixels, size = im.convert("RGB").tobytes(), im.size
                        run_stage(desktop, folder, library, "edit-" + suffix[1:],
                                  PP_TEST_OPEN_NAME=str(path.relative_to(folder)), PP_TEST_EXT=path.suffix)
                        output, = dest.glob("photo-edited-*" + path.suffix)
                        self.assertEqual(descriptive(output), {"XMP-dc:Description": "Essai · 東京"})
                        with Image.open(output) as reread:
                            self.assertEqual((reread.size, reread.convert("RGB").tobytes()), (size, pixels))
                run_stage(desktop, folder, library, "single-jpeg",
                          PP_TEST_OPEN_NAME=str(png.relative_to(folder)))
            with Image.open(folder / "photo-001.jpeg") as image:
                self.assertEqual(image.size, (67, 59))
            self.assertEqual(descriptive(folder / "photo-001.jpeg"), {})
            for path, checksum in {**originals, **protected}.items():
                self.assertEqual(digest(path), checksum)
# SPDX-License-Identifier: MPL-2.0
