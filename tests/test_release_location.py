"""Exercise location writes, removals and privacy through real app entry points."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch

from PIL import Image

from app import App
from inspector import TOOL, exiftool_path
from photos import inspect_png
from places import get_place
from tests.gui_session import until
from tests.preset_session import open_editor
from tests.privacy_fixture import make_employee_screenshot
from tests.test_launcher_workflow import LauncherDesktop, prepare_driver, run_stage
from tests.test_photos import embedded


def digest(path):
    return hashlib.sha256(path.read_bytes()).digest()


def assert_gps(case, path, lat, lon):
    tags = embedded(path)
    case.assertEqual(tags.pop("File:ExifByteOrder"), "MM")
    case.assertEqual(set(tags), {"GPS:GPSLatitude", "GPS:GPSLatitudeRef", "GPS:GPSLongitude",
                                 "GPS:GPSLongitudeRef", "GPS:GPSVersionID"})
    case.assertEqual(tags["GPS:GPSVersionID"], "2 3 0 0")
    case.assertEqual(tags["GPS:GPSLatitudeRef"], "S" if float(lat) < 0 else "N")
    case.assertEqual(tags["GPS:GPSLongitudeRef"], "W" if float(lon) < 0 else "E")
    case.assertAlmostEqual(float(tags["GPS:GPSLatitude"]), abs(float(lat)), places=7)
    case.assertAlmostEqual(float(tags["GPS:GPSLongitude"]), abs(float(lon)), places=7)
    with path.open("rb") as png:
        fields = inspect_png(png)
    case.assertEqual(set(fields), {"GPS latitude", "GPS longitude"})
    case.assertEqual((float(fields["GPS latitude"]), float(fields["GPS longitude"])), (float(lat), float(lon)))


class ReleaseLocationTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Runs the installed Windows launcher.")
    def test_three_launches_clean_locate_clear_and_independent_readback(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            source = make_employee_screenshot(folder)
            original = digest(source)
            library = prepare_driver(folder, Path(__file__).with_name("release_location.tcl"))
            moved = folder / "moved-clean.png"
            located = folder / "photo-edited-001.png"
            cleared = folder / "photo-edited-002.png"
            lebanon = get_place(4394794)
            self.assertIsNotNone(lebanon)
            options = {"PP_TEST_LAT": lebanon.latitude, "PP_TEST_LON": lebanon.longitude}
            with LauncherDesktop() as desktop:
                run_stage(desktop, folder, library, "clean")
                (folder / "photo-001.png").rename(moved)
                clean_hash = digest(moved)
                run_stage(desktop, folder, library, "located", **options)
                tagged_hash = digest(located)
                run_stage(desktop, folder, library, "cleared", PP_TEST_OPEN_NAME=located.name, **options)
            assert_gps(self, located, lebanon.latitude, lebanon.longitude)
            for path in (moved, cleared):
                self.assertEqual(embedded(path), {})
                with path.open("rb") as stream:
                    self.assertEqual(inspect_png(stream), {})
            with Image.open(moved) as image:
                self.assertEqual(image.size, (1120, 2048))
                pixels = image.tobytes()
            for path in (located, cleared):
                with Image.open(path) as copy:
                    self.assertEqual((copy.size, copy.tobytes()), ((1120, 2048), pixels))
            self.assertEqual((digest(source), digest(moved), digest(located)), (original, clean_hash, tagged_hash))

    def test_real_and_manual_locations_preserve_pixels_and_private_preferences(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            prefs = folder / "settings" / "appearance.json"
            source = folder / "synthetic.png"
            Image.new("RGB", (87, 57), "#38594c").save(source)
            with Image.open(source) as image:
                pixels = image.tobytes()
            original = digest(source)
            root = tk.Tk()
            with patch("sqlite3.connect", side_effect=AssertionError("Place index was opened at startup")):
                app = App(root, settings_path=prefs)
                app.tabs.select(app.clean)
                app.edit.show_view("Edit metadata")
                root.update()
            try:
                tab = open_editor(root, app, source)
                app.set_theme("Dark")
                # Native file choices are supplied by the fixture. All searches and writes are local.
                with patch("socket.getaddrinfo", side_effect=AssertionError("Network lookup")), \
                     patch("socket.socket.connect", side_effect=AssertionError("Network access")):
                    for i, (query, gid) in enumerate((("Paris Texas",4717560), ("Tokyo",1850147),
                            ("São Paulo",3448439), ("Sydney Australia",2147714), ("0","0"),
                            ("90","180"), ("-90","-180")), 1):
                        with self.subTest(query=query):
                            tab.show_presets("Location")
                            panel = tab.presets
                            box = panel.place_box
                            if isinstance(gid, int):
                                place = get_place(gid)
                                root.update()
                                box.focus_force()
                                root.update()
                                box.delete(0, "end")
                                box.insert(0, query)
                                until(root, lambda: box.tree.winfo_ismapped() and box.rows and box.rows[0].id == gid)
                                box.event_generate("<Down>")
                                box.event_generate("<Return>")
                                root.update()
                                lat, lon = place.latitude, place.longitude
                            else:
                                lat, lon = query, gid
                                panel.inputs["GPS latitude"].set(lat)
                                panel.inputs["GPS longitude"].set(lon)
                                self.assertIsNone(panel.place)
                            self.assertEqual((panel.inputs["GPS latitude"].get(),panel.inputs["GPS longitude"].get()), (lat,lon))
                            panel.apply.invoke()
                            tab.save.invoke()
                            until(root, lambda: not tab.busy)
                            output = folder / f"photo-edited-{i:03d}.png"
                            assert_gps(self, output, lat, lon)
                            with Image.open(output) as result:
                                self.assertEqual(result.tobytes(), pixels)
                    from devices import search_devices
                    self.assertTrue(search_devices("Pixel"))
                self.assertEqual(digest(source), original)
            finally:
                app.close()
            self.assertEqual(json.loads(prefs.read_text(encoding="utf-8")), {"theme":"Dark"})
            self.assertEqual(list(prefs.parent.iterdir()), [prefs])

    def test_exiftool_path_is_relocatable(self):
        self.assertTrue(TOOL.is_file())
        with patch("sys.frozen", True, create=True), patch("inspector.__file__", str(Path("X:/Portable App/_internal")/"inspector.py")):
            self.assertEqual(exiftool_path(), Path("X:/Portable App/_internal/exiftool/exiftool.exe"))


if __name__ == "__main__":
    unittest.main()
# SPDX-License-Identifier: MPL-2.0
