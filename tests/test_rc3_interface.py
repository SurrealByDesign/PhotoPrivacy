"""UI regressions found while reviewing the portable Windows application."""

import json
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from tkinter import ttk
from unittest.mock import patch

from PIL import Image, ImageDraw

from app import App
from appearance import DARK, LIGHT
from control_labels import caption
from editing import Rectangle
from fields import CUSTOM_PREFIX
from identity import VERSION
from synthetic_profiles import ExportOptions
from tests.gui_session import until
from ui_text import clusters, elide, fit_text, show_information


class TextTests(unittest.TestCase):
    def test_middle_elision_preserves_unicode_groups_and_suffix(self):
        for group in ("e\u0301", "🖼️", "👨‍👧‍👧", "🇨🇦", "👍🏽"):
            self.assertEqual(clusters(group), [group])
            raw = (group * 22) + ".png"
            result = elide(raw, 11, lambda v: len(clusters(v)))
            self.assertEqual(result, (group * 5) + "…" + group + ".png")
        self.assertEqual(elide("a\r\nb\tc", 30, len), "a b c")
        self.assertEqual(elide("Failed · access denied", 10, len, middle=False), "Failed · …")
        self.assertEqual(elide("abc", 1, lambda s: len(s) * 2), "")
        self.assertEqual(elide("abc", 0, len), "")
        self.assertEqual(elide("unchanged", 9, len), "unchanged")

    def test_primary_text_selection_and_focus_contrast(self):
        def luminance(color):
            def linear(channel):
                n = channel / 255
                return n / 12.92 if n <= 0.04045 else ((n + 0.055) / 1.055) ** 2.4

            return sum(linear(n) * w for n, w in zip(bytes.fromhex(color[1:]), (0.2126, 0.7152, 0.0722)))

        for p in (LIGHT, DARK):
            for ink, ground in (
                (p.text, p.panel),
                (p.muted, p.panel),
                (p.text, p.selected),
                (p.accent_text, p.accent),
                (p.success, p.selected),
                (p.danger, p.panel),
                (p.accent, p.panel),
                (p.disabled, p.bg),
                (p.disabled, p.panel),
            ):
                lo, hi = sorted((luminance(ink), luminance(ground)))
                self.assertGreaterEqual((hi + 0.05) / (lo + 0.05), 4.5, (ink, ground))

    def test_release_strings_agree(self):
        folder = Path(__file__).resolve().parents[1] / "packaging"
        self.assertEqual(
            (folder / "README.txt").read_text(encoding="utf-8").splitlines()[0], f"PhotoPrivacy {VERSION}"
        )
        resource = (folder / "version-resource.txt").read_text(encoding="utf-8")
        for field in ("FileVersion", "ProductVersion"):
            self.assertIn(f"StringStruct('{field}', '{VERSION}')", resource)
        self.assertIn(f'VERSION = "{VERSION}"', (folder / "build_portable.py").read_text(encoding="utf-8"))


class InterfaceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.folder = Path(tmp.name)
        self.addCleanup(tmp.cleanup)
        self.root = tk.Tk()
        self.root.geometry("1200x749")
        self.app = App(self.root, settings_path=self.folder / "preferences.json")
        self.app.tabs.select(self.app.clean)
        self.app.edit.show_view("Edit metadata")
        self.addCleanup(self.app.close)
        self.errors = []
        self.root.report_callback_exception = lambda *args: self.errors.append(str(args[1]))
        self.root.update()

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def key(self, w, sequence):
        w.focus_force()
        self.root.update()
        w.event_generate(sequence)
        self.root.update()

    def descendants(self, w):
        for child in w.winfo_children():
            yield child
            yield from self.descendants(child)

    def test_windows_labels_are_control_names_without_file_or_user_data(self):
        mark = "Fixture secret Ω"
        self.app.batch.destination_name.set(mark)
        edit = self.app.edit
        edit.section = "Additional metadata"
        edit.fields = {CUSTOM_PREFIX + mark: mark}
        edit.draw_sections()
        self.assertEqual(caption(edit.section_actions[0]), "Change named text field")
        self.assertEqual(caption(self.app.batch.destination), "Choose destination")
        self.assertEqual(caption(self.app.clean.tool_buttons["brush"]), "Brush")
        for control in self.descendants(self.root):
            self.assertNotIn(mark, str(caption(control)))

    def test_compact_receipt_keeps_normal_filename_and_distinguishes_paths(self):
        source = self.folder / "Original file.png"
        Image.new("RGB", (160, 88), "gray").save(source)
        destination = self.folder / "Verified copies"
        destination.mkdir()
        self.root.geometry("660x440")
        tab = self.app.clean
        tab.open_paths([source])
        until(self.root, lambda: tab.preview.image is not None)
        with patch("clean_workspace.filedialog.askdirectory", return_value=str(destination)):
            tab.destination.invoke()
        tab.save.invoke()
        until(self.root, lambda: not tab.busy)
        self.assertIn("Verified at save · photo-001.png", tab.full_feedback)
        self.assertIn(tab.footer_text.get(), ("Saved · photo-001.png", "Verified at save · photo-001.png"))
        hint = tab.feedback_hint()
        self.assertIn("Original photograph\n" + str(source), hint)
        self.assertIn("Verified at save\n" + str(destination / "photo-001.png"), hint)

    def test_device_dropdown_limits_popup_size_and_keeps_choices(self):
        edit = self.app.edit
        self.app.tabs.select(edit)
        edit.image = Image.new("RGB", (120, 70))
        edit.show_presets()
        self.root.update()
        field = edit.presets.device_box
        field.insert(0, "Pixel")
        with (
            patch.object(field, "winfo_screenheight", return_value=540),
            patch.object(field, "winfo_rooty", return_value=258),
        ):
            field.results()
        self.assertLess(int(field.cget("height")), 12)
        self.assertGreater(len(field.cget("values")), int(field.cget("height")))
        self.key(field, "<Down>")
        pop = str(field) + ".popdown"
        self.assertTrue(self.root.tk.call("winfo", "ismapped", pop))
        lb = pop + ".f.l"
        for key, index in (("End", len(field.cget("values")) - 1), ("Home", 0)):
            self.root.tk.call("focus", "-force", lb)
            self.root.update()
            self.root.tk.call("event", "generate", lb, f"<Key-{key}>")
            self.root.update()
            self.assertEqual(self.root.tk.call(lb, "curselection"), (index,))
        self.assertGreaterEqual(int(self.root.tk.call("winfo", "rooty", pop)), 0)
        self.root.tk.call("ttk::combobox::Unpost", field)
        self.assertFalse(edit.fields)

    def test_location_disambiguation_fits_and_keeps_source_values(self):
        edit = self.app.edit
        self.app.tabs.select(edit)
        edit.image = Image.new("RGB", (100, 50))
        edit.show_presets("Location")
        picker = edit.presets.place_box
        picker.focus_force()
        self.root.update()
        picker.insert(0, "Springfield")
        until(self.root, lambda: picker.tree.winfo_ismapped() and len(picker.rows) > 7)
        tree = picker.tree
        self.assertTrue(any("…" in tree.set(row, tree.display[1]) for row in tree.get_children()[:8]))
        for row in tree.get_children():
            tree.see(row)
            self.root.update()
            for index, key in enumerate(tree.display):
                full = tree.hint(row, "#" + str(index + 1))
                self.assertEqual(tree.set(row, key), fit_text(tree, full, tree.column(key, "width") - 10))
        self.assertFalse(edit.fields)
        self.key(picker, "<Escape>")
        self.assertFalse(picker.tree.winfo_ismapped())

    def test_copy_error_is_explicit_and_does_not_append_the_path(self):
        error = "Could not decode this photo or its color profile."
        tree = self.app.batch.queue
        source = str(self.folder / "Private · 東京.png")
        with (
            patch.object(self.root, "clipboard_clear") as clear,
            patch.object(self.root, "clipboard_append") as copy,
        ):
            window = show_information(
                tree, "Failed file", [("Original photograph", source), ("Why it failed", error)], error=error
            )
            self.root.update()
            clear.assert_not_called()
            copy.assert_not_called()
            button = next(
                w
                for w in self.descendants(window)
                if isinstance(w, ttk.Button) and w.cget("text") == "Copy error"
            )
            self.key(button, "<Return>")
            clear.assert_called_once_with()
            copy.assert_called_once_with(error)
            self.assertEqual(button.cget("text"), "Error copied")
            self.key(button, "<Escape>")
            self.assertFalse(window.winfo_exists())

    def test_queue_keeps_exact_paths_and_distinct_failures_at_both_widths(self):
        names = []
        for subfolder in ("East 漢字", "West Örebro"):
            path = self.folder / subfolder / ("Sœur météo 東京 – " * 7 + "011.png")
            path.parent.mkdir()
            path.write_bytes(b"test-only broken PNG")
            names.append(path)
        copies = self.folder / "Output"
        copies.mkdir()
        tab = self.app.batch
        self.app.tabs.select(tab)
        tab.add_paths(names)
        until(self.root, lambda: not tab.scanning)
        tab.set_destination(copies)
        until(self.root, lambda: not tab.scanning)
        tab.begin.invoke()
        until(self.root, lambda: tab.last_report is not None)
        self.assertEqual(tab.last_report.failed, 2)
        self.assertNotIn("Örebro", json.dumps(tab.last_report.summary(), ensure_ascii=False))
        t = tab.queue
        for width, theme in ((695, "Light"), (1180, "Dark")):
            with self.subTest(width=width, theme=theme):
                self.root.geometry(f"{width}x555")
                self.app.set_theme(theme)
                tab.show_options = False
                tab.layout_panels()
                self.root.update()
                self.assertTrue(t.winfo_viewable())
                self.assertNotEqual(t.set("0", "Folder"), t.set("1", "Folder"))
                seen = set()
                for _ in range(2):
                    self.key(t, "<F8>")
                    (row,) = t.selection()
                    seen.add(row)
                    expected = tab.items[int(row)]
                    self.assertEqual(t.hint(row, "#1"), str(expected.path))
                    self.assertEqual(t.hint(row, "#2"), str(expected.path.parent))
                    self.assertEqual(t.set(row, "Photograph"), expected.path.name)
                    for field, col in zip(t.fields, t.display):
                        self.assertEqual(
                            t.set(row, col),
                            fit_text(
                                t, t.set(row, field), t.column(col, "width") - 10, middle=field != "Status"
                            ),
                        )
                    self.key(t, "<Return>")
                    win = self.root.nametowidget(".file_details")
                    text = next(w for w in self.descendants(win) if isinstance(w, tk.Text))
                    data = text.get("1.0", "end")
                    self.assertIn(str(expected.path), data)
                    self.assertIn(expected.status.removeprefix("Failed · "), data)
                    self.assertIn("Retry failed files", data)
                    self.key(text, "<Escape>")
                    self.assertEqual(self.root.focus_get(), t)
                self.assertEqual(seen, {"0", "1"})
        self.assertTrue(all(p.read_bytes() == b"test-only broken PNG" for p in names))
        self.assertFalse(list(copies.glob("*.png")))

    def test_metadata_table_never_edits_elided_value(self):
        edit = self.app.edit
        self.app.tabs.select(edit)
        self.root.geometry("970x630")
        value = "Données de démonstration · 東京 · " * 16
        edit.image = Image.new("RGB", (30, 47), "white")
        edit.fields = {"Description": value}
        edit.refresh()
        self.root.update()
        row = "Description"
        tree = edit.list
        self.assertIn("…", tree.set(row, tree.display[-1]))
        self.assertEqual(tree.set(row, "Raw value"), value)
        tree.selection_set(row)
        self.root.update()
        self.assertEqual(edit.detail.get(), value)
        self.key(tree, "<Return>")
        self.assertEqual(edit.value.get("1.0", "end-1c"), value)
        self.key(edit.value, "<Escape>")
        self.assertEqual(edit.fields[row], value)

    def test_collection_readonly_details_and_keyboard_navigation(self):
        photos = []
        for n in (1, 2):
            path = self.folder / ("Example café 東京" * 5 + f" – {n}.png")
            Image.new("RGB", (40, 20), "navy").save(path)
            photos.append(path)
        tab = self.app.clean
        tab.open_paths(photos)
        until(self.root, lambda: len(tab.collection.images) == 2)
        self.key(tab.list, "<End>")
        self.assertEqual(tab.list.selection(), ("1",))
        self.assertIn("…", tab.list.item("1", "text"))
        self.assertEqual(tab.list.set("1", "Photo"), photos[1].name)
        self.key(tab.list, "<Return>")
        win = self.root.nametowidget(".file_details")
        text = next(w for w in self.descendants(win) if isinstance(w, tk.Text))
        self.assertIn(str(photos[1]), text.get("1.0", "end"))
        self.key(text, "<Escape>")
        self.key(tab.list, "<Home>")
        self.assertEqual(tab.list.selection(), ("0",))

    def test_compact_metadata_preview_shows_newly_applied_row(self):
        edit = self.app.edit
        self.app.tabs.select(edit)
        self.root.geometry("660x440")
        self.root.update()
        self.assertTrue(edit.single_pane)
        edit.image = Image.new("RGB", (800, 500), "steelblue")
        edit.preview.set_file(self.folder / "Synthetic.png", edit.image)
        edit.fields = {CUSTOM_PREFIX + f"Field {i}": f"Note {i}" for i in range(12)}
        edit.refresh()
        edit.show_form(None, suggested="Description")
        edit.value.insert("1.0", "Example · 東京")
        edit.apply_field()
        self.root.update()
        self.assertFalse(edit.list.winfo_viewable())
        self.assertFalse(any(edit.preview.canvas.type(i) == "text" for i in edit.preview.canvas.find_all()))
        edit.switch_pane.invoke()
        self.root.update()
        (item,) = edit.list.selection()
        self.assertTrue(edit.list.bbox(item))
        self.assertEqual(edit.detail.get(), "Example · 東京")
        until(self.root, lambda: edit.preview.canvas.find_withtag("preview_image"))
        edit.list.selection_set(edit.list.get_children()[-1])
        edit.switch_pane.invoke()
        self.root.update()
        edit.switch_pane.invoke()
        self.root.update()
        self.assertTrue(edit.list.bbox(edit.list.selection()[0]))

    def test_short_inspector_keeps_sources_separate_and_restores_outgoing_fields(self):
        edit = self.app.edit
        self.app.tabs.select(edit)
        self.root.geometry("660x435")
        self.root.update()
        edit.image = Image.new("RGB", (800, 500), "orange")
        source = "On disk · 東京 · " * 48
        outgoing = "To be written"
        edit.preview.set_file(self.folder / "Fictional.png", edit.image)
        edit.fields = {k: outgoing for k in ("Title", "Description", "Author", "Copyright")}
        edit.refresh()
        edit.list.selection_set("Title")
        edit.switch_pane.invoke()
        self.root.update()
        tags = edit.preview.tags
        with patch("ui_common.all_metadata", return_value=([("XMP", "Title", source)], [])):
            edit.preview.toggle.invoke()
            until(self.root, lambda: tags.get_children())
            self.assertFalse(edit.list.winfo_viewable())
            self.assertTrue(edit.clear.instate(["disabled"]))
            self.assertTrue(edit.remove.instate(["disabled"]))
            self.key(tags, "<Home>")
            _, y, _, h = tags.bbox("0")
            self.assertLessEqual(y + h, tags.winfo_height())
            self.assertIn(source, edit.preview.value.get("1.0", "end"))
            self.assertTrue(edit.preview.value.winfo_viewable())
            self.root.geometry("1200x800")
            self.root.update()
            self.assertTrue(edit.list.winfo_viewable() and tags.winfo_viewable())
            self.root.geometry("660x435")
            self.root.update()
            self.assertTrue(tags.bbox("0"))
            self.assertFalse(edit.list.winfo_viewable())
            edit.summary_button.invoke()
            self.root.update()
            self.assertFalse(edit.preview.expanded.get())
            self.assertTrue(edit.list.bbox("Title"))
            self.assertTrue(edit.clear.instate(["!disabled"]))
            self.assertEqual(edit.detail.get(), outgoing)
            self.assertEqual(len(edit.fields), 4)

    def test_review_distinguishes_clean_and_synthetic_before_export(self):
        path = self.folder / "Review.png"
        Image.new("RGB", (66, 48), "blue").save(path)
        tab = self.app.clean
        tab.open_paths([path])
        until(self.root, lambda: tab.preview.image is not None)
        self.assertIn("Destination", tab.save_hint())
        tab.review.invoke()
        until(self.root, lambda: tab.review_digest is not None)
        self.assertIn("omit source metadata", tab.summary.get("1.0", "end"))
        tab.output.set_options(ExportOptions(synthetic=True))
        self.root.update()
        note = tab.summary.get("1.0", "end")
        self.assertIn("include synthetic test metadata", note)
        self.assertIn("Pending export", note)
        self.assertNotIn("Verified clean copy", note)
        self.key(tab.summary, "<Tab>")
        self.assertEqual(self.root.focus_get(), tab.review_panel.expand)
        self.key(tab.review_panel.expand, "<Shift-Tab>")
        self.assertEqual(self.root.focus_get(), tab.summary)

    def test_resizing_large_marked_photo_settles_to_exact_review_raster(self):
        tab = self.app.clean
        source = Image.new("RGB", (4128, 2176), "#667780")
        pen = ImageDraw.Draw(source)
        for x in range(5, 3400, 13):
            pen.line((x, 0, x + 300, 2176), fill="#eeeeee", width=3)
        path = self.folder / "wide.png"
        source.save(path)
        tab.open_paths([path])
        until(self.root, lambda: tab.preview.image is not None)
        p = tab.preview
        p.commit(Rectangle((300, 220, 1100, 890), "#000000"))
        p.set_review(True)
        self.root.update()
        original = p.image.tobytes()
        p.draw(resizing=True)
        self.assertIsNotNone(p._finish_resize)
        pending = p._tile.tobytes()
        until(self.root, lambda: p._finish_resize is None)
        expected = p.image.resize(p._tile.size, Image.Resampling.LANCZOS, reducing_gap=2)
        self.assertNotEqual(pending, p._tile.tobytes())
        self.assertEqual(p._tile.tobytes(), expected.tobytes())
        self.assertEqual(p.image.tobytes(), original)
        p.draw(resizing=True)
        self.assertIsNotNone(p._finish_resize)
        p.set_file(None)
        self.assertIsNone(p._finish_resize)
        self.assertIsNone(p.image)
# SPDX-License-Identifier: MPL-2.0
