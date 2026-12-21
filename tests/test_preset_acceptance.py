import hashlib
import subprocess
import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path

from PIL import Image

from app import App
from devices import find_device
from places import get_place
from tests.crop_fixture import KEEP, make_screenshot
from tests.fixtures import exiftool
from tests.preset_session import CAPTION, CUSTOM_SOFTWARE, open_editor, select_place, select_result
from tests.test_photos import embedded


class PresetWorkflowTests(unittest.TestCase):
    def test_cropped_file_moves_between_three_independent_sessions(self):
        project = Path(__file__).resolve().parents[1]
        def session(stage, folder):
            subprocess.run([sys.executable, "-B", "-m", "tests.preset_session", stage, str(folder)],
                           cwd=project, timeout=90, check=True)
        def digest(path):
            return hashlib.sha256(path.read_bytes()).digest()

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = make_screenshot(folder)
            source_hash = digest(source)
            with Image.open(source) as im:
                expected = im.convert("RGB").crop(KEEP)
            session("crop", folder)
            moved = folder / "別の場所"
            moved.mkdir()
            clean = moved / "later.png"
            (folder / "photo-001.png").rename(clean)
            clean_hash = digest(clean)
            self.assertEqual({clean}, set(moved.iterdir()))
            session("add", moved)
            first = moved / "photo-edited-001.png"
            first_hash = digest(first)
            session("revise", moved)
            last = moved / "photo-edited-002.png"
            self.assertEqual(embedded(clean), {})
            device = find_device("Google", "Pixel 7 Pro")
            city = get_place(4717560)
            common = {"IFD0:Make": device.make, "IFD0:Model": device.model, "XMP-dc:Description": CAPTION,
                      "File:ExifByteOrder": "MM"}
            self.assertEqual(embedded(first), common | {"IFD0:Software": device.software[0],
                             "GPS:GPSLatitudeRef": "N", "GPS:GPSLongitudeRef": "W",
                             "GPS:GPSLatitude": float(city.latitude), "GPS:GPSLongitude": abs(float(city.longitude)),
                             "GPS:GPSVersionID": "2 3 0 0"})
            self.assertEqual(embedded(last), common | {"XMP-tiff:Software": CUSTOM_SOFTWARE})
            self.assertEqual(exiftool(moved, "-b", "-ThumbnailImage", clean.name, binary=True), b"")
            for path in (clean, first, last):
                with Image.open(path) as im:
                    self.assertEqual(im.size, (768, 320))
                    self.assertEqual(im.tobytes(), expected.tobytes())
            self.assertEqual(digest(source), source_hash)
            self.assertEqual(digest(clean), clean_hash)
            self.assertEqual(digest(first), first_hash)
            self.assertEqual({clean, first, last}, set(moved.iterdir()))

    def test_switching_devices_custom_input_and_manual_coordinates(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "clean.png"
            Image.new("RGB", (10, 10), "blue").save(path)
            root = tk.Tk()
            app = App(root)
            app.tabs.select(app.clean)
            app.edit.show_view("Edit metadata")
            try:
                tab = open_editor(root, app, path)
                tab.preset_button.invoke()
                panel = tab.presets
                pixel = find_device("Google", "Pixel 7 Pro")
                apple = find_device("Apple", "iPhone 13 Pro")
                select_result(panel.device_box, "Pixel 7 Pro", pixel.label)
                panel.software_box.set("Custom firmware 1")
                panel.lens_box.set("User-entered lens")
                select_result(panel.device_box, "iPhone 13 Pro", apple.label)
                self.assertIn("retained", tab.status.get())
                panel.software_box.results()
                self.assertNotIn(pixel.software[0], panel.software_box.cget("values"))
                self.assertIn(apple.software[0], panel.software_box.cget("values"))
                city = get_place(2988507)
                select_place(panel, "Paris", city)
                panel.inputs["GPS latitude"].set("0")
                self.assertIsNone(panel.place)
                self.assertEqual(panel.place_box.get(), "")
                panel.inputs["GPS longitude"].set("-26.25")
                panel.apply.invoke()
                self.assertEqual(tab.retained, {"Software", "Lens model"})
                self.assertEqual(tab.fields["GPS latitude"], "0")
                self.assertEqual(tab.fields["Software"], "Custom firmware 1")
                tab.preset_button.invoke()
                panel.inputs["GPS latitude"].set("91")
                panel.apply.invoke()
                self.assertTrue(tab.preset_open)
                self.assertIn("90", tab.status.get())
                panel.clear_buttons["Location"].invoke()
                panel.clear_buttons["Software"].invoke()
                query = "My custom phone"
                select_result(panel.device_box, query, f'Use “{query}” as custom Model')
                panel.inputs["Make"].set("My brand")
                panel.apply.invoke()
                self.assertEqual(tab.fields, {"Make": "My brand", "Model": query, "Lens model": "User-entered lens"})
                tab.clear.invoke()
                self.assertEqual(tab.fields, {})
            finally:
                app.close()
# SPDX-License-Identifier: MPL-2.0
