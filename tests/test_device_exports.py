"""Compare GUI exports with the observed EXIF groups and strings for four real phones."""

import hashlib
import json
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch

from PIL import Image

import devices
from app import App
from tests.fixtures import exiftool
from tests.gui_session import until
from tests.test_photos import STRUCTURE


MODELS = (("Apple", "iPhone 13 Pro"), ("Google", "Pixel 7 Pro"),
          ("samsung", "SM-S908U"), ("Sony", "J8210"))


def embedded_strings(path):
    # JSONQ retains numeric-looking software versions, leading zeroes, and formatting.
    data = json.loads(exiftool(path.parent, "-j", "-G1:4", "-a", "-U", "-n",
                               "-api", "StructFormat=JSONQ", path.name))[0]
    structural = STRUCTURE | {"File:FileType", "File:FileTypeExtension", "File:MIMEType",
                              "File:ExifByteOrder", "SourceFile"}
    return {tag: value for tag, value in data.items() if tag not in structural
            and tag.partition(":")[0] not in {"System", "ExifTool", "Composite"}}


def choose(root, box, label):
    assert label in box.cget("values"), (label, box.cget("values"))
    box.set(label)
    box.event_generate("<<ComboboxSelected>>")
    root.update()


class DeviceExportTests(unittest.TestCase):
    def test_four_observed_devices_through_gui_and_exiftool(self):
        root = tk.Tk()
        app = App(root)
        app.tabs.select(app.clean)
        app.edit.show_view("Edit metadata")
        self.addCleanup(app.close)
        edit = app.edit
        app.tabs.select(edit)
        root.update()
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder / "blank.png"
            pixels = Image.new("RGB", (23, 17))
            pixels.putdata([((x*17) % 256, y*9, (x+y)*3)
                            for y in range(pixels.height) for x in range(pixels.width)])
            pixels.save(source)
            original_hash = hashlib.sha256(source.read_bytes()).digest()
            for index, (make, model) in enumerate(MODELS, 1):
                with self.subTest(make=make, model=model):
                    device = devices.find_device(make, model)
                    self.assertIsNotNone(device)
                    observation = max(device.observations, key=lambda sample: (
                        sample.tags.get("IFD0:Software") in device.software,
                        sample.tags.get("ExifIFD:LensModel") in device.lenses))
                    observed = observation.tags
                    with patch("app.filedialog.askopenfilename", return_value=str(source)):
                        edit.open_button.invoke()
                    until(root, lambda: not edit.busy)
                    self.assertEqual(edit.fields, {})
                    edit.preset_button.invoke()
                    root.update()
                    panel = edit.presets
                    panel.device_box.set(model)
                    panel.device_box.results()
                    self.assertEqual(edit.fields, {})
                    choose(root, panel.device_box, device.label)
                    self.assertEqual(panel.inputs["Software"].get(), "")
                    self.assertEqual(panel.inputs["Lens model"].get(), "")
                    expected = {tag: observed[tag] for tag in ("IFD0:Make", "IFD0:Model")}
                    for tag, options, box in (("IFD0:Software", device.software, panel.software_box),
                                              ("ExifIFD:LensModel", device.lenses, panel.lens_box)):
                        box.results()
                        if observed.get(tag) in options:
                            choose(root, box, observed[tag])
                            expected[tag] = observed[tag]
                    self.assertEqual(edit.fields, {})
                    panel.apply.invoke()
                    root.update()
                    edit.save.invoke()
                    until(root, lambda: not edit.busy)
                    path = folder / f"photo-edited-{index:03}.png"
                    self.assertTrue(path.is_file(), edit.status.get())
                    actual = embedded_strings(path)
                    self.assertEqual(actual, expected)
                    with Image.open(path) as im:
                        self.assertEqual((im.size, im.tobytes()), (pixels.size, pixels.tobytes()))
                    if __name__ == "__main__":
                        print(json.dumps(actual, ensure_ascii=True))
            self.assertEqual(hashlib.sha256(source.read_bytes()).digest(), original_hash)
            self.assertEqual(embedded_strings(source), {})


if __name__ == "__main__":
    unittest.main()
# SPDX-License-Identifier: MPL-2.0
