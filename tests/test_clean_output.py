"""Verify the Clean photos settings, current review and all composed edit types."""

import io
from pathlib import Path
import tempfile
import tkinter as tk
import unittest

from PIL import Image, ImageDraw, ImageFilter

from app import App
from editing import BlurBrush, BlurRect, Brush, Crop, Rectangle, Rotate, Stamp
from synthetic_profiles import ExportOptions, ProfileSpec, SYNTHETIC_DESCRIPTION
from tests.gui_session import until
from tests.test_batch_launcher import descriptive, digest
from tests.test_windows_drop import send_drop


class CleanOutputTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.root = tk.Tk()
        self.app = App(self.root, settings_path=self.folder / "prefs.json")
        self.app.tabs.select(self.app.clean)
        self.app.edit.show_view("Edit metadata")
        self.addCleanup(self.app.close)
        self.tab = self.app.clean
        self.tab.folder = self.folder
        self.source = self.folder / "pattern.png"
        pattern = Image.new("RGB", (121, 83))
        pattern.putdata([((x*29+y)%256, (y*17+x)%256, (x+y*3)%256)
                         for y in range(pattern.height) for x in range(pattern.width)])
        pattern.save(self.source)
        self.original = digest(self.source)

    def test_all_filename_and_synthetic_combinations_through_clean_save(self):
        tab = self.tab
        tab.open_paths([self.source])
        until(self.root, lambda: tab.preview.image is not None)
        for random_names, synthetic, fmt in ((False, False, "PNG"), (True, False, "JPEG"),
                                             (False, True, "JPG"), (True, True, "Match original format")):
            with self.subTest(random_names=random_names, synthetic=synthetic, fmt=fmt):
                tab.output.set_options(ExportOptions(output_format=fmt, random_names=random_names,
                        synthetic=synthetic, spec=ProfileSpec(groups=frozenset())))
                tab.save.invoke()
                until(self.root, lambda: not tab.busy)
                output = tab.receipts[self.source].destination
                self.assertRegex(output.stem, r"^[a-f0-9]{12,}$" if random_names else r"^photo-\d+$")
                self.assertEqual(output.suffix.lower(), {"JPEG": ".jpeg", "JPG": ".jpg"}.get(fmt, ".png"))
                self.assertEqual(descriptive(output), {"XMP-dc:Description": SYNTHETIC_DESCRIPTION} if synthetic else {})
        self.assertEqual(digest(self.source), self.original)

    def test_reviewed_jpeg_edits_match_independently_encoded_composition(self):
        tab = self.tab
        tab.open_paths([self.source])
        until(self.root, lambda: tab.preview.image is not None)
        preview = tab.preview
        with Image.open(self.source) as original:
            expected = original.crop((7, 4, 113, 76))
        preview.commit(Crop((7, 4, 113, 76)))
        preview.commit(Rectangle((5, 4, 30, 21), "black"))
        expected.paste("black", (5, 4, 30, 21))
        preview.commit(Brush(((11, 30), (35, 30)), 5, "white"))
        draw = ImageDraw.Draw(expected)
        draw.rectangle((11, 28, 35, 32), fill="white")
        for x in (11, 35):
            draw.ellipse((x-2, 28, x+2, 32), fill="white")
        preview.commit(Stamp((55, 34), 12, 12, "circle", "black"))
        draw.ellipse((49,28,60,39), fill="black")
        preview.commit(BlurRect((62, 45, 86, 61), 2))
        expected.paste(expected.filter(ImageFilter.GaussianBlur(2)).crop((62,45,86,61)), (62,45))
        preview.commit(BlurBrush(((64, 8),), 9, 2))
        blur = expected.filter(ImageFilter.GaussianBlur(2))
        mask = Image.new("L", expected.size)
        ImageDraw.Draw(mask).ellipse((60,4,68,12), fill=255)
        expected.paste(blur, mask=mask)
        preview.commit(Rotate(True))
        expected = expected.transpose(Image.Transpose.ROTATE_270)
        self.assertEqual(expected.tobytes(), preview.image.tobytes())
        tab.output.set_options(ExportOptions(output_format="JPG", quality=89, optimize=True))
        tab.review.invoke()
        until(self.root, lambda: tab.review_digest is not None)
        tab.save.invoke()
        until(self.root, lambda: not tab.busy)
        receipt = tab.receipts[self.source]
        self.assertEqual(receipt.metrics["mode"], "JPEG lossy")
        self.assertGreater(receipt.metrics["edge_pixels"], 0)
        reference = io.BytesIO()
        expected.save(reference, format="JPEG", quality=89, subsampling=0, optimize=True)
        with Image.open(reference) as independent, Image.open(receipt.destination) as actual:
            self.assertEqual(actual.size, (72, 106))
            self.assertEqual(actual.tobytes(), independent.tobytes())
        self.assertEqual(descriptive(receipt.destination), {})
        self.assertEqual(digest(self.source), self.original)
        tab.output.set_options(ExportOptions())
        self.assertIn("Pending export", tab.summary.get("1.0", "end"))

    def test_native_folder_drop_switches_workspace_and_deduplicates_files(self):
        inputs = self.folder / "Folder with spaces"
        inputs.mkdir()
        asset = inputs / "échantillon.PNG"
        self.source.rename(asset)
        send_drop(self.root, (inputs, asset))
        until(self.root, lambda: len(self.app.batch.items) == 1 and not self.app.batch.scanning)
        self.assertEqual(self.app.tabs.select(), str(self.app.batch))
        self.assertEqual(len(self.app.batch.queue.get_children()), 1)
        self.assertEqual(self.tab.paths, [])
# SPDX-License-Identifier: MPL-2.0
