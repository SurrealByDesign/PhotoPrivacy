import hashlib
import io
import struct
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from app import App
from tests.crop_fixture import IDENTITY, KEEP, SIZE, TRAILER, drag, make_screenshot, select_fixture_rectangle
from tests.fixtures import exiftool, tags
from tests.gui_session import until
from tests.test_photos import embedded


class CropTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        self.root = tk.Tk()
        self.app = App(self.root)
        self.app.tabs.select(self.app.clean)
        self.app.edit.show_view("Edit metadata")
        self.addCleanup(self.app.close)
        self.root.update()
        self.tab = self.app.clean
        self.preview = self.tab.preview

    def select(self, *sources):
        with patch("app.filedialog.askopenfilenames", return_value=[str(s) for s in sources]):
            self.tab.choose.invoke()
        until(self.root, lambda: self.preview.path == sources[0] and self.preview.source is not None)
        with patch("app.filedialog.askdirectory", return_value=str(self.folder)):
            self.tab.destination.invoke()

    def switch(self, row, source):
        self.tab.list.selection_set(str(row))
        until(self.root, lambda: self.preview.path == source and self.preview.source is not None)

    def save(self):
        self.assertFalse(self.tab.save.instate(["disabled"]))
        self.tab.save.invoke()
        until(self.root, lambda: not self.tab.busy)

    def test_scaled_screenshot_batch_resize_cancel_reset_and_exact_pixels(self):
        source = make_screenshot(self.folder)
        original_hash = hashlib.sha256(source.read_bytes()).hexdigest()
        self.assertTrue(source.read_bytes().endswith(TRAILER))
        self.assertEqual(tags(source)["IFD0:Artist"], IDENTITY)
        thumbnail = exiftool(self.folder, "-b", "-ThumbnailImage", source.name, binary=True)
        with Image.open(io.BytesIO(thumbnail)) as thumb:
            self.assertEqual(thumb.size, (384, 192))
        with Image.open(source) as image:
            expected = image.convert("RGB").crop(KEEP)
            expected_thumb = io.BytesIO()
            image.convert("RGB").resize((384, 192), Image.Resampling.LANCZOS).save(
                expected_thumb, format="JPEG", quality=95)
            self.assertEqual(thumbnail, expected_thumb.getvalue())
        other = self.folder / "uncropped.png"
        other_image = Image.new("RGB", (27, 11), "#741a2b")
        other_image.save(other)
        self.select(source, other)
        select_fixture_rectangle(self.root, self.tab)
        self.assertTrue(self.preview.canvas.find_withtag("selection"))
        self.assertTrue(self.tab.save.instate(["disabled"]))
        self.root.geometry("1060x740")
        self.root.update()
        self.assertEqual(self.preview.drafts[source], KEEP)
        self.switch(1, other)
        self.assertTrue(self.tab.save.instate(["disabled"]))
        self.assertFalse(self.preview.editing)
        self.switch(0, source)
        self.assertTrue(self.preview.editing)
        self.preview.apply.invoke()
        self.root.update()
        self.assertEqual(self.preview.image.size, expected.size)
        self.assertEqual(self.preview.image.tobytes(), expected.tobytes())

        # An empty click, then a reset, belong to the current uncommitted edit.
        self.preview.crop.invoke()
        self.root.update()
        bounds = self.preview.canvas.bbox("preview_image")
        center = ((bounds[0]+bounds[2])//2, (bounds[1]+bounds[3])//2)
        drag(self.preview.canvas, center, center)
        self.assertTrue(self.preview.apply.instate(["disabled"]))
        self.preview.reset.invoke()
        self.assertEqual(self.preview.drafts[source], (0, 0, *SIZE))
        self.preview.cancel.invoke()
        self.assertEqual(self.preview.image.tobytes(), expected.tobytes())
        self.switch(1, other)
        self.switch(0, source)
        self.assertEqual(self.preview.image.tobytes(), expected.tobytes())
        self.save()
        output = self.folder / "photo-001.png"
        self.assertEqual(self.tab.list.set("0", "Result"), f"Verified · {output.name}")
        self.assertEqual(embedded(output), {})
        self.assertEqual(exiftool(self.folder, "-b", "-ThumbnailImage", output.name, binary=True), b"")
        with Image.open(output) as actual:
            self.assertEqual(actual.size, (KEEP[2]-KEEP[0], KEEP[3]-KEEP[1]))
            w, h = actual.size
            for edge in ((0, 0, w, 1), (0, h-1, w, h), (0, 0, 1, h), (w-1, 0, w, h)):
                self.assertEqual(actual.crop(edge).tobytes(), expected.crop(edge).tobytes())
            self.assertEqual(actual.tobytes(), expected.tobytes())
        # Traverse the actual bytes separately from the app's verification code.
        raw = output.read_bytes()
        offset = 8
        chunk_names = []
        while offset < len(raw):
            length, name = struct.unpack_from(">I4s", raw, offset)
            chunk_names.append(name)
            offset += 12 + length
            if name == b"IEND":
                break
        self.assertEqual(offset, len(raw))
        self.assertEqual(chunk_names[0], b"IHDR")
        self.assertEqual(chunk_names[-1], b"IEND")
        self.assertEqual(set(chunk_names[1:-1]), {b"IDAT"})
        with Image.open(self.folder / "photo-002.png") as second:
            self.assertEqual((second.size, second.tobytes()), (other_image.size, other_image.tobytes()))
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), original_hash)

        # Applying Reset makes the full image the intended output on subsequent saves.
        self.preview.crop.invoke()
        self.preview.reset.invoke()
        self.preview.apply.invoke()
        self.assertEqual(self.preview.image.size, SIZE)
        self.assertNotIn(source, self.preview.crops)

    def test_mirrored_and_rotated_pixels_padding_and_clamping(self):
        img = Image.new("RGB", (32, 18))
        img.putdata([(x*7, y*13, (x+y)*4) for y in range(img.height) for x in range(img.width)])
        transforms = {2: Image.Transpose.FLIP_LEFT_RIGHT, 6: Image.Transpose.ROTATE_270,
                      7: Image.Transpose.TRANSVERSE}
        sources = []
        for orientation in transforms:
            exif = Image.Exif()
            exif[274] = orientation
            path = self.folder / f"orientation-{orientation}.png"
            img.save(path, exif=exif)
            sources.append(path)
        self.select(*sources)
        expected = []
        for index, (orientation, transform) in enumerate(transforms.items()):
            self.switch(index, sources[index])
            self.preview.crop.invoke()
            self.root.update()
            x0, y0, x1, y1 = self.preview.canvas.bbox("preview_image")
            oriented = img.transpose(transform)
            self.assertEqual((x1-x0, y1-y0), oriented.size)
            drag(self.preview.canvas, (x0-7, y0+3), (x1-4, y1+8))
            self.preview.apply.invoke()
            expected.append(oriented.crop((0, 3, oriented.width-4, oriented.height)))
        self.save()
        for index, pixels in enumerate(expected, 1):
            with Image.open(self.folder / f"photo-{index:03}.png") as actual:
                self.assertEqual(actual.size, pixels.size)
                self.assertEqual(actual.tobytes(), pixels.tobytes())

    def test_cropped_batch_rejects_changed_reviewed_pixels(self):
        source = self.folder / "changed.png"
        Image.new("RGB", (32, 20), "red").save(source)
        self.select(source)
        self.preview.crop.invoke()
        self.root.update()
        x0, y0, _, _ = self.preview.canvas.bbox("preview_image")
        drag(self.preview.canvas, (x0+1, y0+3), (x0+21, y0+17))
        self.preview.apply.invoke()
        Image.new("RGB", (32, 20), "blue").save(source)
        self.save()
        self.assertIn("Source changed", self.tab.list.set("0", "Result"))
        self.assertEqual(set(self.folder.iterdir()), {source})
# SPDX-License-Identifier: MPL-2.0
