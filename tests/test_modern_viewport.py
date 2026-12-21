import tkinter as tk
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tkinter import ttk
from unittest.mock import Mock

from PIL import Image

from appearance import DARK, use_theme
from editor_surface import EditorPreview
from editing import Crop, Rectangle
from ink_picker import choose_ink


def children_of(widget, kind):
    for child in widget.winfo_children():
        if isinstance(child, kind):
            yield child
        yield from children_of(child, kind)


class ModernViewportTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        use_theme(self.root, "Light")
        self.root.geometry("900x580")
        self.p = EditorPreview(self.root, None, lambda: None)
        self.p.pack(fill="both", expand=True)
        self.p.set_file(Path("synthetic.png"))
        self.p.loaded(Image.new("RGB", (320, 220), "white"))
        self.root.update()

    def test_context_actions_and_review_canvas(self):
        p = self.p
        self.assertFalse(p.apply.winfo_ismapped())
        self.assertTrue(p.swatches["#000000"].instate(["selected"]))
        p.swatches["#ffffff"].invoke()
        self.assertTrue(p.swatches["#ffffff"].instate(["selected"]))
        self.assertFalse(p.swatches["#000000"].instate(["selected"]))
        for event, point in (("<ButtonPress-1>", (56, 20)), ("<ButtonRelease-1>", (90, 36))):
            x, y = p.to_screen(*point)
            p.canvas.event_generate(event, x=int(x), y=int(y))
            self.root.update()
        self.assertTrue(p.apply.winfo_viewable())
        p.apply.invoke()
        self.root.update()
        self.assertFalse(p.apply.winfo_ismapped())
        height = p.canvas.winfo_height()
        p.set_review(True)
        self.root.update()
        self.assertGreater(p.canvas.winfo_height(), height)
        self.assertFalse(p.header.winfo_ismapped())
        p.set_review(False)
        self.root.update()
        self.assertTrue(p.header.winfo_ismapped())

    def test_keyboard_diameter_and_cursor_at_200_percent_scaling(self):
        root, p = self.root, self.p
        self.addCleanup(root.tk.call, "tk", "scaling", root.tk.call("tk", "scaling"))
        root.tk.call("tk", "scaling", 192/72)
        use_theme(root, "Dark")
        root.event_generate("<<AppearanceChanged>>")
        p.select_tool("brush")
        p.zoom_to(2)
        root.update()
        self.assertEqual(p.canvas.cget("background"), DARK.canvas)
        slider = next(children_of(p.brush_options, ttk.Scale))
        spin = next(children_of(p.brush_options, ttk.Spinbox))
        first, last = slider.coords(), slider.coords(11)
        for event, point in (("<ButtonPress-1>", first), ("<B1-Motion>", last),
                             ("<ButtonRelease-1>", last)):
            slider.event_generate(event, x=point[0], y=point[1])
        self.assertGreater(p.diameter.get(), 1024)
        slider.set(3)  # Slider steps are powers of two.
        self.assertEqual(spin.get(), "8")
        slider.focus_force()
        slider.event_generate("<KeyPress-Right>")
        root.update()
        self.assertEqual(spin.get(), "9")
        p.diameter.set(16)
        self.assertEqual(slider.get(), 4)
        x, y = p.to_screen(150, 102)
        p.canvas.event_generate("<Motion>", x=int(x), y=int(y))
        root.update()
        outline = p.canvas.find_withtag("cursor_mark")[-1]
        left, top, right, bottom = p.canvas.coords(outline)
        self.assertEqual((right-left, bottom-top), (32, 32))
        p.swatches["#000000"].invoke()
        for event in ("<ButtonPress-1>", "<ButtonRelease-1>"):
            p.canvas.event_generate(event, x=int(x), y=int(y))
        self.assertEqual(p.image.getpixel((150, 102)), (0, 0, 0))
        self.assertEqual(p.image.getpixel((141, 102)), (255, 255, 255))
        self.assertEqual(p.image.size, (320, 220))

    def test_themed_local_color_picker_validates_and_cancels(self):
        p = self.p
        use_theme(self.root, "Dark")
        outcomes = []
        def fill():
            dialog = next(children_of(p, tk.Toplevel))
            try:
                entry = next(children_of(dialog, ttk.Entry))
                save = next(w for w in children_of(dialog, ttk.Button) if w.cget("text") == "Use color")
                entry.delete(0, "end")
                entry.insert(0, "oops")
                outcomes.append(save.instate(["disabled"]))
                entry.delete(0, "end")
                entry.insert(0, "#3FA97C")
                scales = list(children_of(dialog, ttk.Scale))
                outcomes.append(tuple(round(s.get()) for s in scales))
                save.invoke()
            finally:
                if dialog.winfo_exists():
                    dialog.destroy()
        self.root.after(10, fill)
        p.custom.invoke()
        self.assertEqual(outcomes, [True, (63, 169, 124)])
        self.assertEqual(p.color.get(), "#3fa97c")
        self.assertTrue(p.custom.instate(["selected"]))
        self.root.after(10, lambda: next(children_of(p, tk.Toplevel)).destroy())
        self.assertIsNone(choose_ink(p, p.color.get()))

    def test_background_reopen_preserves_crop_draft_and_rejects_changed_source(self):
        p = self.p
        base = p.source
        p.commit(Rectangle((30, 40, 90, 60), "#050709"))
        p.commit(Crop((15, 25, 100, 90)))
        p.start_crop()
        old_history = p.histories[p.path]
        prepare = p.prepare_load(p.path)
        new_source = base.copy()
        with ThreadPoolExecutor(max_workers=1) as pool:
            prepared = pool.submit(prepare, new_source).result()
        self.assertIs(old_history, p.histories[p.path])
        self.assertIsNot(prepared.history, old_history)
        self.assertIs(prepared.source, new_source)
        self.assertFalse(prepared.error)
        p.loaded_prepared(prepared)
        self.assertEqual(p.image.size, base.size)
        self.assertEqual(p.image.getpixel((30, 40)), (5, 7, 9))
        p.cancel_current()
        self.assertEqual(p.image.size, (85, 65))
        p.undo()
        changed = Image.new("RGB", base.size, "#800000")
        prepare = p.prepare_load(p.path)
        with ThreadPoolExecutor(max_workers=1) as pool:
            failed = pool.submit(prepare, changed).result()
        p.loaded_prepared(failed)
        self.assertIn("Source changed", p.message)
        self.assertIsNone(p.image)
        self.assertIs(p.source, changed)
        p.reset_image()
        self.assertIs(p.image, changed)

    def test_late_large_preview_cannot_replace_new_photo_or_edited_pixels(self):
        p = self.p
        p.jobs = Mock()
        p.set_file(Path("large.png"))
        p.loaded(Image.new("RGB", (3000, 3000), "orange"))
        self.root.update()
        self.assertEqual(p.jobs.run.call_count, 1)
        _, first_ready, _ = p.jobs.run.call_args.args
        p.draw()
        p.draw()
        self.assertEqual(p.jobs.run.call_count, 1)
        first_ready(Image.new("RGB", (40, 40), "blue"))
        self.assertEqual(p.jobs.run.call_count, 2)
        _, second_ready, _ = p.jobs.run.call_args.args
        p.set_file(Path("new.png"))
        p.loaded(Image.new("RGB", (100, 100), "white"))
        p.commit(Rectangle((0, 0, 50, 50), "#110022"))
        self.root.update()
        second_ready(Image.new("RGB", (40, 40), "blue"))
        self.assertEqual(p._tile.size, (100, 100))
        self.assertEqual(p._tile.getpixel((5, 5)), (17, 0, 34))
# SPDX-License-Identifier: MPL-2.0
