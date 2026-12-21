"""Cross-workspace privacy tests with real Tk controls and independent pixel expectations."""
import os
from pathlib import Path
import tempfile
import threading
import tkinter as tk
import unittest
from dataclasses import replace
from unittest.mock import patch

from PIL import Image, ImageDraw
import photos
from editing import Rectangle, Brush, Stamp, BlurRect, BlurBrush
from app import App
from tests.gui_session import until

BOX = (30, 15, 300, 65)


def directory_card(text="Ada 555-0127"):
    im = Image.new("RGB", (384, 215), "white")
    draw = ImageDraw.Draw(im)
    draw.text((50, 30), text, fill="red")
    draw.text((30, 95), "Example Lane 31", fill="navy")
    draw.text((35, 153), "Desk B-16", fill="green")
    return im


class CompositionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.src = self.dir/"card.png"
        self.other = self.dir/"other.png"
        self.dest = self.dir/"outputs"
        self.dest.mkdir()
        self.raw = directory_card()
        self.raw.save(self.src, compress_level=0)
        self.masked = self.raw.copy()
        self.masked.paste("black",BOX)
        self.unrelated = Image.new("RGB",(221,143),"blue")
        self.unrelated.save(self.other)
        self.root = tk.Tk()
        self.app = App(self.root,settings_path=self.dir/"prefs.json")
        self.addCleanup(self.app.close)
        self.q,self.e,self.r,self.b=self.app.workspaces
        self.p=self.r.preview
        self.errors=[]
        self.root.report_callback_exception=lambda *a:self.errors.append(str(a[1]))
        self.root.update()

    def tearDown(self):
        self.assertEqual(self.errors,[])

    def wait(self,condition):
        until(self.root,condition)
        self.root.update()

    def tab(self,tab):
        self.app.tabs.select(tab)
        self.root.update()
        self.wait(lambda:not (self.q.busy or self.e.busy or self.r.busy or self.r.loading))

    def opened(self, path=None):
        self.tab(self.q)
        self.q.open_paths([path or self.src])
        self.wait(lambda:not self.q.busy)

    def draw(self, apply=True, box=BOX, tool="rectangle"):
        self.tab(self.r)
        self.r.tool_buttons[tool].invoke()
        self.root.update()
        for event,pos in zip(("<ButtonPress-1>","<B1-Motion>","<ButtonRelease-1>"),
                             (box[:2],box[2:],box[2:])):
            x,y=map(round,self.p.to_screen(*pos))
            self.p.canvas.event_generate(event,x=x,y=y)
        self.root.update()
        self.assertEqual(self.p.drafts[self.p.path],box)
        if apply:
            self.p.apply_current()
            self.root.update()

    def begin(self,apply=True):
        self.opened()
        self.q.redact.invoke()
        self.wait(lambda:self.p.image is not None)
        self.draw(apply)

    def same(self,actual,expected):
        with Image.open(actual) if isinstance(actual,Path) else actual.copy() as result:
            self.assertEqual(result.size,expected.size)
            self.assertTrue(result.convert("RGB").tobytes()==expected.tobytes(),"Export or preview differs from the intended pixels")

    def quick(self):
        self.tab(self.q)
        self.q.save.invoke()
        self.wait(lambda:not self.q.busy)
        self.assertIn(self.q.path,self.q.receipts,self.q.status.get())
        return self.q.receipts[self.q.path][0]

    def batch(self,files):
        self.tab(self.b)
        if not self.b.items:
            self.b.add_paths(files)
            self.wait(lambda:not self.b.scanning)
            self.b.set_destination(self.dest)
            self.wait(lambda:not self.b.scanning)
        self.b.start()
        self.wait(lambda:not self.b.running)
        return {i.path:i for i in self.b.items}

    def test_reviewer_u1_and_untouched_control(self):
        self.opened()
        self.same(self.quick(),self.raw)
        self.q.redact.invoke()
        self.wait(lambda:self.p.image is not None)
        self.draw()
        self.same(self.quick(),self.masked)
        self.same(self.q.preview.image,self.masked)

    def test_metadata_existing_tab_caption(self):
        self.opened()
        self.q.view.invoke()
        self.wait(lambda:not self.e.busy)
        self.e.to_redact.invoke()
        self.wait(lambda:self.p.image is not None)
        self.draw()
        self.tab(self.e)
        self.e.show_view("Edit metadata")
        self.e.fields["Description"]="Only the caption"
        self.e.refresh()
        self.e.save.invoke()
        self.wait(lambda:not self.e.busy)
        image,fields=photos.open_copy(self.e.receipt.destination)
        self.assertEqual(fields,{"Description":"Only the caption"})
        self.same(image,self.masked)
        self.same(self.e.photo.image,self.masked)
        self.same(self.e.preview.image,self.masked)

    def test_batch_does_not_skip_prior_unmasked_result(self):
        files=[self.src,self.other]
        prior=self.batch(files)[self.src].output
        self.begin()
        items=self.batch(files)
        self.assertNotEqual(items[self.src].output,prior)
        self.same(items[self.src].output,self.masked)
        self.same(items[self.other].output,self.unrelated)
        self.same(prior,self.raw)

    def test_pending_never_writes_and_cancel_preserves_applied(self):
        self.begin()
        self.draw(False,(22,88,275,126))
        self.tab(self.q)
        self.root.focus_force()
        self.root.event_generate("<Control-s>")
        self.wait(lambda:not self.q.busy)
        self.assertFalse(list(self.dir.glob("photo-*")))
        self.assertIn(self.src,self.p.drafts)
        self.tab(self.r)
        self.p.cancel_current()
        self.same(self.quick(),self.masked)

    def test_batch_pending_only_stops_one_item(self):
        self.begin(False)
        items=self.batch([self.src,self.other])
        self.assertTrue(items[self.src].failed)
        self.assertIsNone(items[self.src].output)
        self.same(items[self.other].output,self.unrelated)

    def test_undo_redo_reset_and_reopen(self):
        self.begin()
        self.r.undo.invoke()
        self.same(self.quick(),self.raw)
        self.tab(self.r)
        self.r.redo.invoke()
        self.opened()
        self.same(self.quick(),self.masked)
        self.tab(self.r)
        for answer in ("cancel","discard"):
            with patch("clean_workspace.unsaved_choice",return_value=answer) as decision:
                self.r.reset_image.invoke()
                decision.assert_called_once()
            self.same(self.quick(),self.masked if answer=="cancel" else self.raw)
            self.tab(self.r)
        self.assertFalse(self.p.can_redo)

    def test_switch_source_and_crop_rotation(self):
        self.begin()
        self.draw(box=(10,5,360,190),tool="crop")
        self.r.rotate_right.invoke()
        expected=self.masked.crop((10,5,360,190)).transpose(Image.Transpose.ROTATE_270)
        self.r.open_paths([self.other],append=True)
        self.wait(lambda:not self.r.loading and self.p.path==self.other)
        self.tab(self.q)
        self.q.open_paths([self.other,self.src])
        self.wait(lambda:not self.q.busy)
        self.same(self.quick(),self.unrelated)
        self.q.select(1)
        self.wait(lambda:not self.q.busy)
        self.same(self.quick(),expected)

    def test_replacement_equal_time_rejected_in_batch(self):
        self.begin()
        self.wait(lambda:self.r.collection.pending is None)
        st=self.src.stat()
        directory_card("Someone else").save(self.src,compress_level=0)
        os.utime(self.src,ns=(st.st_atime_ns,st.st_mtime_ns))
        self.assertEqual(self.src.stat().st_size,st.st_size)
        item=self.batch([self.src])[self.src]
        self.assertTrue(item.failed)
        self.assertIsNone(item.output)
        self.tab(self.q)
        self.q.save.invoke()
        self.wait(lambda:not self.q.busy)
        self.assertFalse(list(self.dir.glob("photo-*")))

    def test_clipboard_transfer(self):
        with patch("PIL.ImageGrab.grabclipboard",return_value=self.raw.copy()):
            self.root.focus_force()
            self.root.event_generate("<Control-v>")
            self.wait(lambda:self.q.snapshot is not None)
        self.q.folder=self.dest
        self.q.redact.invoke()
        self.wait(lambda:self.p.image is not None)
        self.draw()
        self.same(self.quick(),self.masked)

    def test_edit_arriving_during_verification_prevents_publication(self):
        self.opened()
        self.q.redact.invoke()
        self.wait(lambda:self.p.image is not None)
        self.tab(self.q)
        entered,release=threading.Event(),threading.Event()
        real=photos.verify
        def held(*args,**kw):
            result=real(*args,**kw)
            entered.set()
            assert release.wait(20)
            return result
        with patch("photos.verify",held):
            try:
                self.q.save.invoke()
                self.wait(entered.is_set)
                self.app.tabs.select(self.r)
                self.root.update()
                self.p.commit(Rectangle(BOX,"black"))
            finally:
                release.set()
            self.wait(lambda:not self.q.busy)
        self.assertFalse(self.q.receipts)
        self.assertFalse(list(self.dir.glob("photo-*")))
        self.same(self.quick(),self.masked)

    def test_edited_jpeg_cannot_reuse_original_encoding(self):
        path=photos.save_copy(self.raw,{},self.dir,output_format="JPG")
        self.opened(path)
        self.q.redact.invoke()
        self.wait(lambda:self.p.image is not None)
        self.draw()
        self.app.tabs.select(self.q)
        self.wait(lambda:not self.q.busy)
        self.q.view.invoke()
        self.wait(lambda:self.e.path==path and not self.e.busy)
        self.e.show_view("Edit metadata")
        self.assertFalse(self.e.output.allow_reuse)
        self.e.output.options=replace(self.e.output.options,output_format="JPEG",preserve_jpeg=True)
        self.e.fields["Description"]="Protected"
        with patch("photos._rewrite_jpeg",side_effect=AssertionError("Reused original scan")):
            self.e.save.invoke()
            self.wait(lambda:not self.e.busy)
        self.assertIsNotNone(self.e.receipt,self.e.status.get())
        im,fields=photos.open_copy(self.e.receipt.destination)
        self.assertEqual(fields["Description"],"Protected")
        self.assertEqual(self.e.receipt.mode,"JPEG lossy")
        self.assertLess(max(x[1] for x in im.crop((46,29,272,54)).getextrema()),5)

    def test_brush_stamp_and_both_blurs(self):
        self.begin()
        for op in (Brush(((24,95),(250,95)),20,"black"),
                   Stamp((220,169),30,30,"circle","black"),
                   BlurRect((15,146,150,190),8),BlurBrush(((280,50),(320,80)),20,8)):
            self.tab(self.r)
            self.p.commit(op)
            expect=self.p.image.copy()
            self.same(self.quick(),expect)
            self.same(self.q.preview.image,expect)

    def test_inactive_saved_source_and_flattened_derivative(self):
        self.begin()
        self.r.folder=self.dest
        self.r.save.invoke()
        self.wait(lambda:not self.r.busy)
        flat=self.r.receipts[self.src].destination
        self.r.open_paths([self.other])
        self.wait(lambda:self.p.path==self.other and not self.r.loading)
        self.same(self.quick(),self.masked)
        self.opened(flat)
        self.q.redact.invoke()
        self.wait(lambda:self.p.path==flat and self.p.image is not None)
        self.assertFalse(self.p.can_undo)
        self.same(self.p.image,self.masked)
        self.opened()
        self.q.redact.invoke()
        self.wait(lambda:self.p.path==self.src and self.p.image is not None)
        self.same(self.p.image,self.masked)
        self.assertTrue(self.p.can_undo)

    def test_no_stale_receipt_when_save_finishes_before_callback(self):
        self.opened()
        self.q.redact.invoke()
        self.wait(lambda:self.p.image is not None)
        self.tab(self.q)
        delayed=[]
        real=self.app.jobs.run
        def submit(fn,ok,fail):
            if fn.__name__=="write":
                return real(fn,lambda value:delayed.append(lambda:ok(value)),fail)
            return real(fn,ok,fail)
        with patch.object(self.app.jobs,"run",submit):
            self.q.save.invoke()
            self.wait(lambda:len(delayed)==1)
            self.app.tabs.select(self.r)
            self.root.update()
            self.p.commit(Rectangle(BOX,"black"))
            delayed.pop()()
            self.wait(lambda:not self.q.busy)
        self.assertFalse(self.q.receipts)
        self.same(self.quick(),self.masked)

    def test_same_file_link_and_independent_copy(self):
        link=self.dir/"alias.png"
        os.link(self.src,link)
        duplicate=self.dir/"distinct.png"
        duplicate.write_bytes(self.src.read_bytes())
        self.begin()
        self.opened(link)
        self.same(self.quick(),self.masked)
        self.opened(duplicate)
        self.same(self.quick(),self.raw)

    def test_pending_metadata_guard_and_original_reset(self):
        self.begin(False)
        self.tab(self.q)
        self.q.view.invoke()
        self.wait(lambda:not self.e.busy and self.e.path==self.src)
        self.e.show_view("Edit metadata")
        self.assertIn("pending",self.e.note.get().lower())
        self.assertTrue(self.e.save.instate(["disabled"]))
        self.e.save_edit()
        self.assertFalse(list(self.dir.glob("photo-*")))
        self.tab(self.r)
        self.p.apply_current()
        self.tab(self.e)
        self.same(self.e.preview.image,self.masked)
        self.assertTrue(self.e.save.instate(["!disabled"]))

    def test_paired_synthetic_jpegs_and_png(self):
        outputs=[]
        for i,content in enumerate(("Robyn 555-0199","Morgan 555-0178")):
            src=self.dir/f"twin-{i}.png"
            directory_card(content).save(src)
            self.opened(src)
            self.q.redact.invoke()
            self.wait(lambda:self.p.path==src and self.p.image is not None)
            self.draw()
            got=[]
            for fmt in ("JPG","JPEG","PNG"):
                self.q.fmt.set(fmt)
                output=self.quick()
                self.assertEqual(output.suffix.lower(),"."+fmt.lower())
                got.append(output.read_bytes())
            self.same(output,self.masked)
            outputs.append(got)
        self.assertTrue(outputs[0]==outputs[1])
# SPDX-License-Identifier: MPL-2.0
