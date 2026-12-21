"""Exercise the actual Batch Clean queue across themes, retry, and a fresh batch."""
import json
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from app import App
from synthetic_profiles import ExportOptions
from tests.gui_session import until


class BatchWorkspaceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.src, self.out = self.folder/"Example photos", self.folder/"Copies"
        self.out.mkdir()
        (self.src/"Details").mkdir(parents=True)
        for path in (self.src/"pattern.PNG", self.src/"Details"/"pattern.JPEG"):
            with Image.new("RGB",(120,66),"#356357") as im:
                im.save(path)
        self.root = tk.Tk()
        self.app = App(self.root,settings_path=self.folder/"prefs.json")
        self.addCleanup(self.app.close)
        self.tab = self.app.batch
        self.root.geometry("1200x740")
        self.root.update()

    def wait_scan(self):
        until(self.root,lambda: not self.tab.scanning)

    def test_drop_discovery_remove_readd_retry_report_and_full_reset(self):
        tab = self.tab
        self.app.dropped([str(self.src)])
        self.wait_scan()
        self.assertEqual(self.app.tabs.select(),str(tab))
        self.assertEqual(len(tab.items),1)
        tab.recurse_check.invoke()
        self.wait_scan()
        self.assertEqual(len(tab.items),2)
        tab.queue.selection_set("0")
        self.root.update()
        removed = tab.items[0].path
        tab.remove.invoke()
        self.wait_scan()
        self.assertEqual(len(tab.items),1)
        self.app.dropped([str(removed)])
        self.wait_scan()
        self.assertEqual(len(tab.items),2)
        broken = self.src/"broken.jpg"
        broken.write_bytes(b"corrupt")
        tab.add_paths([broken])
        self.wait_scan()
        with patch("batch_workspace.filedialog.askdirectory",return_value=str(self.out)):
            tab.destination.invoke()
        self.wait_scan()
        tab.tree_check.invoke()
        tab.output.set_options(ExportOptions(output_format="JPEG",random_names=True,synthetic=True,shared=True))
        tab.begin.invoke()
        until(self.root,lambda: tab.last_report is not None)
        self.assertEqual((tab.last_report.verified,tab.last_report.failed),(2,1))
        self.assertTrue(tab.retry_button.winfo_ismapped())
        report_file = self.folder/"summary.json"
        with patch("batch_workspace.filedialog.asksaveasfilename",return_value=str(report_file)):
            tab.report_button.invoke()
        data = json.loads(report_file.read_text(encoding="utf-8"))
        self.assertEqual(data["Total files discovered"],3)
        self.assertTrue(data["Synthetic metadata"])
        self.assertNotIn("Example photos",report_file.read_text())
        with Image.new("RGB",(120,66),"#1b7873") as im:
            im.save(broken)
        tab.retry_button.invoke()
        until(self.root,lambda: tab.last_report is not None and not tab.running)
        self.assertEqual((tab.last_report.verified,tab.last_report.skipped),(1,2))
        tab.again.invoke()
        self.root.update()
        self.assertEqual(tab.output.options,ExportOptions())
        self.assertFalse(tab.inputs or tab.items or tab.folder or tab.last_report)
        self.assertFalse(tab.recursive.get() or tab.preserve.get())
        self.assertTrue(tab.skip_done.get())
        self.assertTrue(tab.empty.winfo_ismapped())

    def test_narrow_options_and_theme_icons(self):
        self.app.tabs.select(self.tab)
        self.root.geometry("700x600")
        self.root.update()
        tab = self.tab
        self.assertTrue(tab.compact)
        self.assertTrue(tab.toggle_options.winfo_viewable())
        tab.toggle_options.invoke()
        self.root.update()
        self.assertTrue(tab.output.winfo_viewable())
        tab.tree_check.invoke()
        self.root.update()
        self.assertLessEqual(tab.keep_note.winfo_x()+tab.keep_note.winfo_width(),
                             tab.scroller.inner.winfo_width())
        self.app.set_theme("Dark")
        self.root.update()
        dark = tab.add_folder.cget("image")
        self.app.set_theme("Light")
        self.root.update()
        self.assertNotEqual(dark,tab.add_folder.cget("image"))


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: MPL-2.0
