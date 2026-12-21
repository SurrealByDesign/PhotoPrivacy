"""Folder discovery, real exports, failure isolation and session retry behavior."""
import errno
import csv
import hashlib
import json
import os
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import batch_engine as batch
from fields import PhotoError
from photos import open_copy, pixels_match, render_photo
from synthetic_profiles import DATE, DEVICE, ExportOptions, ProfileSpec, SYNTHETIC_DESCRIPTION
from tests.fixtures import phone, tags


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class BatchTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.src = self.root / "Synthetic family"
        self.dst = self.root / "Output"
        self.src.mkdir()
        self.dst.mkdir()

    def picture(self, name="sample.PNG", *, folder=None):
        path = (folder or self.src) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with Image.new("RGB", (53, 37), "#4a608b") as image:
            image.save(path)
        return path

    def test_multiple_roots_recursive_names_hardlinks_and_destination_exclusion(self):
        a = self.picture("Nested/東京.JPG")
        sibling = self.root / "Other collection"
        b = self.picture("東京.JPG", folder=sibling)
        self.picture("base.jpeg")
        os.link(a, self.src / "repeated.JPG")
        (self.src / "notes.txt").write_text("unsupported")
        generated = self.src / "Earlier batch"
        generated.mkdir()
        batch.prepare_destination(generated)
        self.picture("photo-000001.png", folder=generated)
        nested_destination = self.src / "Next batch"
        nested_destination.mkdir()
        self.picture("private.png", folder=nested_destination)
        partial = batch.discover([self.src], False, (nested_destination,))
        self.assertEqual(len(partial.items), 2)
        scanned = batch.discover([self.src, sibling, a, b], True, (nested_destination,))
        self.assertEqual((len(scanned.items), scanned.unsupported, scanned.duplicates), (3, 1, 3))
        self.assertEqual(scanned.excluded, 2)
        self.assertEqual(scanned.items[0].relative.parts[0], self.src.name)
        self.assertFalse(any("batch" in str(item.relative).lower() for item in scanned.items))
        self.assertEqual(batch.discover([generated], True).items[0].path.name, "photo-000001.png")
        unique = scanned.items[0]
        without = batch.discover([self.src,sibling],True,(nested_destination,),[unique.identity])
        self.assertEqual(len(without.items), 2)
        with self.assertRaises(PhotoError):
            batch.validate_destination(self.root, [self.src])
        with self.assertRaises(PhotoError):
            batch.validate_destination(self.src, [a])
        self.assertEqual(batch.validate_destination(nested_destination,[self.src]), nested_destination)

    @unittest.skipUnless(os.name == "nt", "Windows junction integration")
    def test_real_junction_loop_and_preserved_output_redirect(self):
        self.picture()
        junction = self.src / "Loop"
        escape = self.dst / "Redirect"
        for link in (junction, escape):
            shell = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                     "New-Item -ItemType Junction -Path $env:PP_TEST_LINK -Target $env:PP_TEST_TARGET | Out-Null"]
            subprocess.run(shell, env={**os.environ,"PP_TEST_LINK":str(link),"PP_TEST_TARGET":str(self.src)},
                           check=True, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            self.addCleanup(link.rmdir)
        found = batch.discover([self.src], True)
        self.assertEqual((len(found.items), found.excluded), (1, 1))
        with self.assertRaises(PhotoError):
            batch.output_folder(self.dst, Path("Redirect") / "Subfolder")
        self.assertFalse((self.src / "Subfolder").exists())

    def test_corrupt_item_collision_structure_retry_and_private_report(self):
        tagged = phone(self.src)
        alpha = self.src / "inside" / "white.PNG"
        alpha.parent.mkdir()
        with Image.new("RGBA", (53, 37), (255, 20, 77, 0)) as transparent:
            transparent.save(alpha)
        corrupt = self.src / "broken.jpeg"
        corrupt.write_bytes(b"damaged fixture")
        original_hashes = {p: digest(p) for p in self.src.rglob("*") if p.is_file()}
        discovery = batch.discover([self.src], True)
        existing = self.dst / self.src.name / "photo-000001.png"
        existing.parent.mkdir()
        existing.write_bytes(b"preserve this collision")
        opt = ExportOptions()
        report = batch.BatchRun(discovery, self.dst, opt, preserve=True).run()
        self.assertEqual((report.verified, report.failed), (3, 1))
        self.assertEqual(existing.read_bytes(), b"preserve this collision")
        self.assertEqual(original_hashes,{p:digest(p) for p in original_hashes})
        for item in discovery.items:
            if item.path == corrupt:
                self.assertTrue(item.status.startswith("Failed"))
                continue
            self.assertRegex(item.output.name,r"^photo-\d{6}\.png$")
            image, fields = open_copy(item.output)
            self.assertEqual(fields, {})
            self.assertTrue(pixels_match(image,render_photo(item.path)))
            if item.path == tagged:
                self.assertEqual(image.size,(41,73))
                data = tags(item.output)
                self.assertFalse(any(key in data for key in ("IFD0:Make","GPS:GPSLatitude",
                                        "IFD1:ThumbnailImage","XMP-dc:Title","File:Comment")))
            if item.path == alpha:
                self.assertEqual(image.getpixel((12,5)), (255,255,255))
                self.assertEqual(item.output.parent,self.dst / self.src.name / "inside")
            image.close()
        restored = self.picture("broken.jpeg")
        self.assertEqual(restored, corrupt)
        retry = batch.BatchRun(discovery,self.dst,opt,preserve=True,only_failed=True).run()
        self.assertEqual((retry.verified, retry.failed, retry.skipped), (1,0,3))
        repeated = batch.BatchRun(discovery,self.dst,opt,preserve=True).run()
        self.assertEqual((repeated.verified,repeated.skipped), (0,4))
        # A deleted output is no longer eligible for the session's skip.
        discovery.items[0].output.unlink()
        repaired = batch.BatchRun(discovery,self.dst,opt,preserve=True).run()
        self.assertEqual((repaired.verified,repaired.skipped), (1,3))
        summary = json.dumps(report.summary())
        self.assertNotIn(str(self.src),summary)
        self.assertNotIn(tagged.name,summary)
        self.assertNotIn("Fixture Author",summary)

    def test_independent_names_metadata_all_formats_and_immutable_sources(self):
        jpeg = self.picture("sample.JPEG")
        png = self.picture("名字.PnG")
        digest_before = [digest(jpeg),digest(png)]
        for fmt in ("PNG","JPG","JPEG","Match original format"):
            for randomize in (False,True):
                for synthetic in (False,True):
                    with self.subTest(fmt=fmt,randomize=randomize,synthetic=synthetic):
                        options = ExportOptions(output_format=fmt,random_names=randomize,synthetic=synthetic,
                                                shared=True,spec=ProfileSpec(frozenset((DEVICE,DATE))))
                        collection = batch.discover([jpeg,png])
                        report = batch.BatchRun(collection,self.dst,options).run()
                        self.assertEqual((report.verified,report.failed), (2,0),[i.status for i in collection.items])
                        self.assertEqual((report.randomized,report.synthetic),(randomize,synthetic))
                        for item in collection.items:
                            self.assertRegex(item.output.stem,r"^[a-f0-9]{12,}$" if randomize else r"^photo-\d{6}$")
                            ext = item.path.suffix.lower() if fmt == "Match original format" else "."+fmt.lower()
                            self.assertEqual(item.output.suffix.lower(),ext)
                            img, fields = open_copy(item.output)
                            self.assertEqual(img.size,(53,37))
                            img.close()
                            self.assertEqual(fields,options.fields_for(0))
                        first = tags(collection.items[0].output)
                        if synthetic:
                            self.assertEqual(first["XMP-dc:Description"],SYNTHETIC_DESCRIPTION)
                            self.assertEqual(first["IFD0:Make"],options.fields_for()["Make"])
                        else:
                            self.assertNotIn("XMP-dc:Description",first)
                            self.assertNotIn("IFD0:Make",first)
        self.assertEqual(digest_before,[digest(jpeg),digest(png)])

    def test_pause_cancel_before_publication_and_retry(self):
        for n in range(8):
            self.picture(f"photo{n}.png")
        found = batch.discover([self.src])
        options = ExportOptions()
        runner = batch.BatchRun(found,self.dst,options)
        entered = threading.Event()
        runner.pause()
        writer = batch.save_copy
        def gate_writer(*args, progress, **kw):
            def stage(label):
                if label == "Verifying":
                    runner.pause()
                    entered.set()
                progress(label)
            return writer(*args,progress=stage,**kw)
        with patch.object(batch,"save_copy",side_effect=gate_writer):
            work = threading.Thread(target=runner.run)
            work.start()
            self.assertFalse(entered.wait(.05))
            runner.pause(False)
            self.assertTrue(entered.wait(5))
            self.assertFalse(list(self.dst.glob("*.png")))
            runner.cancel()
            work.join(5)
            self.assertFalse(work.is_alive())
        self.assertTrue(runner.report.cancelled)
        self.assertEqual((runner.report.verified,runner.report.skipped),(0,8))
        self.assertEqual(list(self.dst.glob(".photoprivacy-*.tmp")),[])
        self.assertEqual(batch.BatchRun(found,self.dst,options).run().verified,8)

    def test_prefilled_directory_uses_one_publication_attempt_per_new_file(self):
        for n in range(1,501):
            (self.dst / f"photo-{n:06}.png").write_bytes(b"keep")
        for n in range(6):
            self.picture(f"input{n}.png")
        found = batch.discover([self.src])
        native_publish = "os.rename" if os.name == "nt" else "os.link"
        with patch(native_publish, wraps=os.rename if os.name == "nt" else os.link) as publish:
            report = batch.BatchRun(found,self.dst,ExportOptions()).run()
        self.assertEqual(report.verified,6)
        self.assertEqual([i.output.name for i in found.items],[f"photo-{n:06}.png" for n in range(501,507)])
        self.assertEqual(publish.call_count,6)
        self.assertTrue(all((self.dst / f"photo-{n:06}.png").read_bytes()==b"keep" for n in range(1,501)))

    def test_delivery_errors_leave_no_unverified_files_and_preserve_existing_marker(self):
        self.picture()
        found = batch.discover([self.src])
        options = ExportOptions()
        marker = self.dst / batch.MARKER
        marker.write_bytes(b"original unrelated file")
        collision = batch.BatchRun(found,self.dst,options).run()
        self.assertEqual(collision.failed,1)
        self.assertEqual(marker.read_bytes(),b"original unrelated file")
        marker.unlink()
        for failure, phrase in ((OSError(errno.ENOSPC,"test drive full"),"full"),
                                (PermissionError("test read only"),"permissions")):
            with self.subTest(failure=failure), patch("photos.os.fsync",side_effect=failure):
                report = batch.BatchRun(found,self.dst,options).run()
                self.assertEqual((report.failed,report.verified), (1,0))
                self.assertIn(phrase,found.items[0].status)
                self.assertFalse(list(self.dst.glob("*.png")))
                self.assertFalse(list(self.dst.glob(".photoprivacy-*.tmp")))

    @unittest.skipUnless(os.name == "nt", "Windows destination permission check")
    def test_windows_read_only_destination_and_retry(self):
        self.picture()
        found = batch.discover([self.src])
        options = ExportOptions()
        flags = {"check":True, "capture_output":True, "text":True, "creationflags":subprocess.CREATE_NO_WINDOW}
        # WD denies creating files only in this isolated temporary destination. The
        # owner retains permission to restore the ACL before the temporary tree closes.
        row = subprocess.run(["whoami","/user","/fo","csv","/nh"], **flags).stdout
        sid = "*" + next(csv.reader(row.splitlines()))[-1]
        subprocess.run(["icacls", str(self.dst), "/deny", sid + ":(WD)"], **flags)
        try:
            report = batch.BatchRun(found,self.dst,options).run()
            self.assertEqual((report.verified,report.failed),(0,1))
            self.assertIn("permissions",found.items[0].status)
            self.assertEqual(list(self.dst.iterdir()),[])
        finally:
            subprocess.run(["icacls",str(self.dst),"/remove:d",sid], **flags)
        restored = batch.BatchRun(found,self.dst,options,only_failed=True).run()
        self.assertEqual((restored.verified,restored.failed),(1,0))


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: MPL-2.0
