"""Full-resolution compositor checks independent of the Tk viewport and PNG encoder."""

import gc
import io
import struct
import unittest
import weakref
import zlib
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFilter

from editing import BlurBrush, BlurRect, Brush, Crop, EditHistory, Rectangle, Rotate, Stamp
from fields import PhotoError
from photos import SIGNATURE, inspect_png
from tests.fixtures import chunk


class CompositionTests(unittest.TestCase):
    def setUp(self):
        self.source = Image.new("RGB", (79, 53))
        self.source.putdata([(x*3, y*4, x ^ y) for y in range(53) for x in range(79)])
        self.raw = self.source.tobytes()
        self.image = self.source
        self.history = EditHistory()

    def commit(self, operation):
        self.image = self.history.commit(self.source, self.image, operation)

    def test_overlaps_edges_history_and_clean_replay(self):
        self.commit(Rectangle((31, 24, -7, -5), "#000000"))
        buf = self.image
        self.commit(Rectangle((10, 12, 200, 55), (255, 255, 255)))
        self.assertIs(self.image, buf)
        self.commit(Stamp((78, 52), 8, 8, "rectangle", "#012345"))
        expected = self.source.copy()
        expected.paste((0, 0, 0), (0, 0, 31, 24))
        expected.paste("white", (10, 12, 79, 53))
        expected.paste((1, 35, 69), (74, 48, 79, 53))
        self.assertEqual(self.image.tobytes(), expected.tobytes())
        self.assertEqual(self.image.mode, "RGB")
        self.assertEqual(self.source.tobytes(), self.raw)
        plan = self.history.snapshot()
        self.assertEqual(plan.compose(self.source.copy()).tobytes(), expected.tobytes())

        previous = self.history.undo(self.source)
        self.assertEqual(previous.getpixel((78, 52)), (255, 255, 255))
        self.assertEqual(self.history.redo(self.source, previous).tobytes(), expected.tobytes())
        self.image = self.history.undo(self.source)
        self.commit(Rotate(False))
        self.assertFalse(self.history.can_redo)
        self.assertEqual(len(plan.operations), 3)
        self.assertEqual(plan.compose(self.source).tobytes(), expected.tobytes())

    def test_mixed_rotation_and_revisable_crop(self):
        self.commit(Rectangle((1, 2, 10, 8), "#aabbcc"))
        before = self.image.copy()
        self.commit(Crop((2, 3, 50, 41)))
        initial = self.image.tobytes()
        self.assertEqual(self.history.before_last_crop(self.source).tobytes(), before.tobytes())
        self.image = self.history.replace_crop(self.source, (1, 2, 7, 10))
        self.assertEqual(self.image.tobytes(), before.crop((1, 2, 7, 10)).tobytes())
        self.assertEqual(self.history.undo(self.source).tobytes(), initial)
        self.image = self.history.redo(self.source, before.crop((2, 3, 50, 41)))
        self.image = self.history.replace_crop(self.source, None)
        self.assertEqual(self.image.tobytes(), before.tobytes())
        self.assertEqual(len(self.history.operations), 1)
        self.assertEqual(self.history.undo(self.source).size, (6, 8))
        self.image = self.history.redo(self.source, before.crop((1, 2, 7, 10)))
        self.commit(Crop((5, 10, 55, 43)))
        self.commit(Rotate(True))
        self.commit(Stamp((12, 11), 3, 5, "rectangle", "white"))
        expected = before.crop((5, 10, 55, 43)).transpose(Image.Transpose.ROTATE_270)
        expected.paste("white", (11, 9, 14, 14))
        self.assertEqual(self.image.size, (33, 50))
        self.assertEqual(self.image.tobytes(), expected.tobytes())
        self.commit(Rotate(False))
        self.assertEqual(self.image.tobytes(), expected.transpose(Image.Transpose.ROTATE_90).tobytes())

    def test_atomic_fast_brush_click_even_diameter_and_circle(self):
        self.commit(Brush([(3, 7), (70, 7), (75, 35)], 4, "#000000"))
        for x in range(3, 71):
            for y in range(5, 9):
                self.assertEqual(self.image.getpixel((x,y)), (0, 0, 0))
        self.assertEqual(self.image.getpixel((40, 9)), self.source.getpixel((40, 9)))
        self.assertEqual(len(self.history.operations), 1)
        self.assertEqual(self.history.undo(self.source).tobytes(), self.raw)
        self.image = self.history.redo(self.source, self.source)
        self.commit(Brush([(40, 40)], 1, "#ff0022"))
        self.assertEqual(self.image.getpixel((40, 40)), (255, 0, 34))
        self.assertEqual(self.image.getpixel((40, 41)), self.source.getpixel((40, 41)))
        self.commit(Stamp((20, 25), 11, 11, "circle", "#000000"))
        self.assertEqual(self.image.getpixel((20, 20)), (0, 0, 0))
        self.assertEqual(self.image.getpixel((15, 20)), self.source.getpixel((15, 20)))
        with self.assertRaises(PhotoError):
            self.commit(Rectangle((10,10,10,20), "white"))
        self.assertEqual(len(self.history.operations), 3)

    def test_blur_uses_only_current_pixels_and_precise_footprint(self):
        image = Image.new("RGB", (170, 150), "#fff")
        draw = ImageDraw.Draw(image)
        for x in range(0, 170, 4):
            draw.line((x, 0, x, 149), "red", width=2)
        for y in range(4, 150, 9):
            draw.line((0, y, 169, y), "blue", width=3)
        a = image.copy()
        b = image.copy()
        a.paste("yellow", (40, 20, 110, 120))
        b.paste("purple", (40, 20, 110, 120))
        concealed = []
        for source in (a, b):
            history = EditHistory()
            result = history.commit(source, source, Rectangle((40, 20, 110, 120), "black"))
            before = result.copy()
            region = (33, 9, 113, 115)
            expected = before.copy()
            expected.paste(before.filter(ImageFilter.GaussianBlur(8)).crop(region), region)
            op = BlurRect(region, 8)
            origin, patch = op.patch(before)
            self.assertEqual((origin, patch.tobytes()), (region[:2], expected.crop(region).tobytes()))
            result = history.commit(source, result, op)
            self.assertEqual(result.tobytes(), expected.tobytes())
            op = BlurBrush(((10, 130), (145, 130)), 9, 4)
            expected_blur = result.filter(ImageFilter.GaussianBlur(4))
            result = history.commit(source, result, op)
            self.assertEqual(result.crop((12,126,145,135)).tobytes(),
                             expected_blur.crop((12,126,145,135)).tobytes())
            self.assertEqual(result.crop((0, 115, 170, 125)).tobytes(),
                             before.crop((0, 115, 170, 125)).tobytes())
            concealed.append(result.tobytes())
        self.assertEqual(*concealed)

    def test_source_change_detection_inactive_histories_and_reset(self):
        self.commit(Rectangle((0, 0, 10, 10), "black"))
        saved_plan = self.history.snapshot()
        changed = self.source.copy()
        changed.putpixel((78, 52), (0, 0, 0))
        with self.assertRaisesRegex(PhotoError, "Source changed"):
            saved_plan.compose(changed)
        with self.assertRaisesRegex(PhotoError, "Source changed"):
            self.history.compose(changed)
        source_ref = weakref.ref(self.source)
        composed_ref = weakref.ref(self.image)
        del self.source, self.image
        gc.collect()
        self.assertIsNone(source_ref())
        self.assertIsNone(composed_ref())
        self.history.reset()
        self.assertFalse(self.history.can_undo or self.history.can_redo)
        self.assertIs(self.history.compose(changed), changed)

    def test_export_audits_each_solid_footprint_and_retained_crop(self):
        for op, point in [(Rectangle((10, 20, 41, 33), "black"), (40, 32)),
                          (Stamp((2, 1), 9, 9, "circle", "white"), (2, 5)),
                          (Brush(((2, 8), (75, 8)), 7, "#202020"), (53, 5)),
                          (Crop((5, 7, 30, 33)), (24, 25))]:
            with self.subTest(operation=op):
                h = EditHistory()
                intended = h.commit(self.source, self.source, op)
                self.assertEqual(h.snapshot().compose(self.source).tobytes(), intended.tobytes())
                apply = type(op).apply
                def corrupted(operation, image):
                    result = apply(operation, image)
                    result.putpixel(point, (253, 127, 218))
                    return result
                with patch.object(type(op), "apply", corrupted), self.assertRaises(PhotoError):
                    h.snapshot().compose(self.source)

    def test_rejects_hidden_stream_in_later_idat_and_surplus_scanlines(self):
        ihdr = chunk(b"IHDR", struct.pack(">IIBBBBB", 3, 2, 8, 2, 0, 0, 0))
        header = SIGNATURE + ihdr
        end = chunk(b"IEND", b"")
        rows = bytes(20)
        good = zlib.compress(rows)
        self.assertEqual(inspect_png(io.BytesIO(header + chunk(b"IDAT", good) + end)), {})
        for data in [chunk(b"IDAT", good) + chunk(b"IDAT", zlib.compress(b"hidden thumbnail")),
                     chunk(b"IDAT", good + b"arbitrary trailing bytes"),
                     chunk(b"IDAT", zlib.compress(rows + bytes(10)))]:
            with self.subTest(data=data), self.assertRaises(PhotoError):
                inspect_png(io.BytesIO(header + data + end))


if __name__ == "__main__":
    unittest.main()
# SPDX-License-Identifier: MPL-2.0
