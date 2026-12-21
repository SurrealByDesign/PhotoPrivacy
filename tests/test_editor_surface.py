import math
import tkinter as tk
import unittest
from pathlib import Path

from PIL import Image

from editor_surface import EditorPreview


class SurfaceTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        self.root.geometry("760x540+10+10")
        self.preview = EditorPreview(self.root, None, lambda: None)
        self.preview.pack(fill="both", expand=True)
        self.root.update()
        lines = bytes([255, 5]*512)*768
        plane = Image.frombytes("L", (1024, 768), lines)
        self.checker = Image.merge("RGB", (plane, plane, plane))
        self.switch("first.png", self.checker)

    def switch(self, name, image):
        self.preview.set_file(Path(name))
        self.preview.loaded(image)
        self.root.update()

    def point(self, event, xy):
        x, y = self.preview.to_screen(*xy)
        sample = round if self.preview.is_area_tool() else math.floor
        self.preview.canvas.event_generate(event, x=sample(x), y=sample(y))
        self.root.update()

    def drag(self, start, end):
        self.point("<ButtonPress-1>", start)
        self.point("<B1-Motion>", end)
        self.point("<ButtonRelease-1>", end)

    def displayed_patch_pixel(self, tag, pixel):
        canvas = self.preview.canvas
        for item in canvas.find_withtag(tag):
            if canvas.type(item) == "image":
                x, y = self.preview.to_screen(*pixel)
                left, top, _, _ = canvas.bbox(item)
                return canvas.tk.call(canvas.itemcget(item, "image"), "get", round(x-left), round(y-top))
        self.fail("Live image preview is missing.")

    def test_cursor_anchor_native_zoom_pan_resize_and_review(self):
        p = self.preview
        canvas = p.canvas
        anchor = (canvas.winfo_width()//2+90, canvas.winfo_height()//2-50)
        before = p.to_image(*anchor)
        canvas.event_generate("<MouseWheel>", delta=240, x=anchor[0], y=anchor[1])
        self.root.update()
        after = p.to_screen(*before)
        for a, b in zip(after, anchor):
            self.assertLessEqual(abs(a-b), 1)
        p.native()
        self.assertEqual(p.view_scale(), (1, 1))
        for button in (2, 1):
            if button == 1:
                canvas.focus_force()
                canvas.event_generate("<KeyPress-space>")
            before = p.to_screen(512, 384)
            canvas.event_generate(f"<ButtonPress-{button}>", x=220, y=210)
            canvas.event_generate(f"<B{button}-Motion>", x=254, y=183)
            canvas.event_generate(f"<ButtonRelease-{button}>", x=254, y=183)
            self.root.update()
            self.assertEqual(p.to_screen(512, 384), (before[0]+34, before[1]-27))
            if button == 1:
                canvas.event_generate("<KeyRelease-space>")
        self.root.geometry("815x580")
        self.root.update()
        self.assertEqual(p.view_scale(), (1, 1))
        self.assertEqual(p.zoom_text.get(), "100%")
        p.set_review(True)
        p.select_tool("stamp")
        self.drag((400, 250), (420, 285))
        self.assertFalse(p.can_undo or p.pending)
        self.assertIs(p.image, self.checker)
        p.fit()
        self.assertLess(p.view_scale()[0], 1)

    def test_adjustable_rectangle_overlap_and_unshared_histories(self):
        p = self.preview
        p.native()
        self.drag((500, 405), (400, 305))
        self.assertEqual(p.drafts[p.path], (400, 305, 500, 405))
        self.assertEqual(p.image.getpixel((450, 355)), self.checker.getpixel((450, 355)))
        self.drag((450, 355), (461, 363))
        self.assertEqual(p.drafts[p.path], (411, 313, 511, 413))
        self.drag((411, 313), (390, 300))
        self.assertEqual(p.drafts[p.path], (390, 300, 511, 413))
        p.apply.invoke()
        self.assertEqual(p.image.getpixel((390, 300)), (0, 0, 0))
        self.assertEqual(p.image.getpixel((389, 300)), self.checker.getpixel((389, 300)))
        p.color.set("#aa3087")
        self.drag((400, 310), (430, 345))
        p.apply.invoke()
        self.assertEqual(p.image.getpixel((416, 324)), (170, 48, 135))
        self.switch("other.png", self.checker)
        self.assertFalse(p.can_undo)
        p.rotate(True)
        self.switch("first.png", self.checker)
        self.assertEqual(p.image.getpixel((416, 324)), (170, 48, 135))
        p.undo()
        self.assertEqual(p.image.getpixel((416, 324)), (0, 0, 0))
        self.switch("other.png", self.checker)
        self.assertEqual(p.image.size, (768, 1024))
        self.assertFalse(p.can_redo)
        self.switch("first.png", self.checker)
        self.assertTrue(p.can_redo)

    def test_blur_rectangle_and_freehand_previews_cancel_and_commit(self):
        p = self.preview
        p.native()
        p.select_tool("blur")
        p.blur_mode.set("Rectangle")
        p.option_changed()
        self.root.update()
        self.drag((445, 300), (555, 395))
        self.assertTrue(p.canvas.find_withtag("selection"))
        self.assertTrue(75 < self.displayed_patch_pixel("selection", (490, 340))[0] < 185)
        self.assertEqual(p.image.getpixel((490, 340)), (255,)*3)
        p.apply.invoke()
        blurred = p.image.getpixel((490, 340))[0]
        self.assertTrue(75 < blurred < 185)
        self.assertEqual(p.image.getpixel((444, 340)), (255,)*3)
        p.blur_mode.set("Brush")
        p.diameter.set(18)
        p.option_changed()
        self.root.update()
        self.point("<ButtonPress-1>", (430, 410))
        self.point("<B1-Motion>", (540, 410))
        self.assertTrue(75 < self.displayed_patch_pixel("stroke", (494, 410))[0] < 185)
        self.assertEqual(p.image.getpixel((494, 410)), (255,)*3)
        p.cancel_current()
        self.assertFalse(p.pending)
        self.assertEqual(len(p.histories[p.path].operations), 1)
        self.drag((430, 410), (540, 410))
        self.assertTrue(75 < p.image.getpixel((494, 410))[0] < 185)
        self.assertEqual(p.image.getpixel((494, 395)), (255,)*3)

    def test_fast_projected_brush_single_pixel_and_stamp_at_boundaries(self):
        p = self.preview
        small = Image.new("RGB", (161, 97), "white")
        self.switch("small.png", small)
        for factor in (1, 1.75, 2):
            p.zoom_to(factor)
            p.select_tool("brush")
            p.diameter.set(1)
            self.root.update()
            self.drag((0.5, 40.5), (160.5, 40.5))
            for x in range(161):
                self.assertEqual(p.image.getpixel((x, 40)), (0, 0, 0))
                self.assertEqual(p.image.getpixel((x, 39)), (255, 255, 255))
            p.undo()
        p.select_tool("stamp")
        p.stamp_shape.set("Rectangle")
        p.stamp_width.set(20)
        p.stamp_height.set(8)
        p.option_changed()
        self.root.update()
        self.drag((160.2, 96.2), (160.2, 96.2))
        self.assertEqual(p.image.getpixel((160, 96)), (0, 0, 0))
        self.assertEqual(p.image.getpixel((150, 92)), (0, 0, 0))
        self.assertEqual(p.image.getpixel((149, 92)), (255, 255, 255))

    def test_settings_wrap_and_remain_reachable_in_narrow_view(self):
        p = self.preview
        self.root.geometry("480x460")
        p.select_tool("stamp")
        p.stamp_shape.set("Rectangle")
        p.color.set("#a027d6")
        p.option_changed()
        self.root.update()
        controls = (p.ink, p.shape_options, p.width_options, p.height_options)
        for frame in controls:
            self.assertTrue(frame.winfo_ismapped())
            self.assertGreaterEqual(frame.winfo_rootx(), p.winfo_rootx())
            self.assertLessEqual(frame.winfo_rootx()+frame.winfo_reqwidth(), p.winfo_rootx()+p.winfo_width())
            self.assertGreaterEqual(frame.winfo_width(), frame.winfo_reqwidth())
        self.assertGreater(p.height_options.winfo_rooty(), p.ink.winfo_rooty())
        self.assertGreater(p.canvas.winfo_height(), 175)

    def test_physical_canvas_pixels_follow_crop_and_stamp_at_different_tk_scaling(self):
        p = self.preview
        self.addCleanup(self.root.tk.call, "tk", "scaling", self.root.tk.call("tk", "scaling"))
        for factor in (1.25, 1.5):
            with self.subTest(display_scale=factor):
                # Tk scaling is physical pixels per typographical point.
                self.root.tk.call("tk", "scaling", 96 * factor / 72)
                self.switch(f"display-{factor}.png", self.checker)
                p.select_tool("crop")
                p.native()
                self.root.update()
                l, t, r, b = p.view_bounds()
                self.assertEqual((r-l, b-t), self.checker.size)
                box = 430, 335, 511, 395
                for event, x, y in (("<ButtonPress-1>", box[2], box[3]),
                                    ("<B1-Motion>", box[0], box[1]), ("<ButtonRelease-1>", box[0], box[1])):
                    p.canvas.event_generate(event, x=l+x, y=t+y)
                p.apply.invoke()
                expected = self.checker.crop(box)
                self.assertEqual((p.image.size, p.image.tobytes()), (expected.size, expected.tobytes()))
                p.select_tool("stamp")
                p.stamp_shape.set("Rectangle")
                p.stamp_width.set(1)
                p.stamp_height.set(1)
                p.color.set("#112233")
                p.option_changed()
                self.root.update()
                left, top, _, _ = p.canvas.bbox("preview_image")
                for event in ("<ButtonPress-1>", "<ButtonRelease-1>"):
                    p.canvas.event_generate(event, x=left+3, y=top+5)
                expected.putpixel((3, 5), (17, 34, 51))
                self.assertEqual(p.image.tobytes(), expected.tobytes())
# SPDX-License-Identifier: MPL-2.0
