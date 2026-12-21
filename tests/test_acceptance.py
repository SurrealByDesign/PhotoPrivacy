import hashlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from tests.fixtures import phone
from tests.gui_session import CAPTION, REVISED
from tests.test_photos import embedded


class FreshSessionTest(unittest.TestCase):
    def test_clean_move_edit_change_remove_with_independent_exiftool_audit(self):
        project = Path(__file__).resolve().parents[1]
        def run(stage, folder):
            subprocess.run([sys.executable, "-B", "-m", "tests.gui_session", stage, str(folder)],
                           cwd=project, check=True, timeout=90)

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = phone(folder)
            original = source.read_bytes()
            Image.new("RGB", (4, 3), "blue").save(folder / "other.png")
            sentinel = folder / "photo-001.png"
            sentinel.write_bytes(b"reserved")
            run("clean", folder)
            self.assertEqual(source.read_bytes(), original)
            self.assertEqual(sentinel.read_bytes(), b"reserved")
            with Image.open(source) as im:
                expected = im.transpose(Image.Transpose.ROTATE_270).tobytes()
            moved = folder / "別の場所"
            moved.mkdir()
            clean = moved / "renamed.png"
            (folder / "photo-002.png").rename(clean)
            source.unlink()
            self.assertEqual(list(moved.iterdir()), [clean])
            clean_hash = hashlib.sha256(clean.read_bytes()).digest()

            run("add", moved)
            first = moved / "photo-edited-001.png"
            first_hash = hashlib.sha256(first.read_bytes()).digest()
            run("revise", moved)
            last = moved / "photo-edited-002.png"
            self.assertEqual(embedded(clean), {})
            self.assertEqual(embedded(first), {"XMP-dc:Description": CAPTION,
                                             "XMP-exif:DateTimeOriginal": "2024:05:06 07:08:09"})
            self.assertEqual(embedded(last), {"XMP-dc:Description": REVISED})
            for path in (clean, first, last):
                with Image.open(path) as im:
                    self.assertEqual(im.size, (41, 73))
                    self.assertEqual(im.tobytes(), expected)
            self.assertEqual(hashlib.sha256(clean.read_bytes()).digest(), clean_hash)
            self.assertEqual(hashlib.sha256(first.read_bytes()).digest(), first_hash)
            self.assertEqual(set(moved.iterdir()), {clean, first, last})
# SPDX-License-Identifier: MPL-2.0
