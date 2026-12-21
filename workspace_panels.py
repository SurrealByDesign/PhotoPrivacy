"""Session-only photo thumbnails and the user-facing clean-export review."""

import math
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageTk

from appearance import button_icon, icon, palette
from photos import render_photo
from ui_common import display_scale, tooltip
from ui_text import cell_tips, fit_text, list_keys, readonly_keys, show_information


class PhotoCollection(ttk.Frame):
    """A single background decoder serves the visible part of the batch list."""

    def __init__(self, parent, jobs, activate, remove, collapse):
        super().__init__(parent, style="Panel.TFrame", padding=(9, 8))
        self.jobs = jobs
        self.paths = []
        self.get_plan = self.get_operations = None
        self.images = {}
        self.pending = self.timer = self.label_timer = None
        self.generation = 0
        self.scale = display_scale(self)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        header = ttk.Frame(self, style="Panel.TFrame")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.title = tk.StringVar(self, "Photos")
        ttk.Label(header, textvariable=self.title, style="Section.TLabel").pack(side="left")
        self.collapse = ttk.Button(header, text="Close photos", style="Flat.TButton", command=collapse)
        self.collapse.pack(side="right")
        tooltip(self.collapse, "Collapse the photo panel")
        self.tree = ttk.Treeview(self, columns=("Photo", "Result"), displaycolumns=(), show="tree",
                                 selectmode="extended", style="Collection.Treeview", height=2)
        self.tree.column("#0", width=60, minwidth=40)
        self.tree.control_label = "Photos in this editing session"
        self.tree.grid(row=1, column=0, sticky="nsew")
        self.scroll = ttk.Scrollbar(self, command=self.tree.yview)
        self.scroll.grid(row=1, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=self._scrolled)
        self.tree.bind("<<TreeviewSelect>>", activate)
        list_keys(self.tree)
        self.tree.bind("<Return>", self.inspect)
        self.close_tip = cell_tips(self.tree, self.hint)
        self.tree.bind("<Delete>", lambda _: remove())
        self.tree.bind("<Configure>", lambda _: self.schedule())
        self.bind("<Destroy>", self._destroy)
        self.remove = ttk.Button(self, text="Remove from session", style="Flat.TButton", command=remove)
        self.remove.grid(row=2, column=0, sticky="w", pady=(8, 0))
        tooltip(self.remove, "Remove the selected photos from this session (Delete)")
        self.apply_theme()

    def apply_theme(self):
        c = palette(self)
        self.collapse.configure(image=button_icon(self, "back", c.muted, 15), compound="none")
        self.remove.configure(image=button_icon(self, "remove", c.muted, 15), compound="left")
        ttk.Style(self).configure("Collection.Treeview", rowheight=round(56*self.scale),
                                  background=c.panel, fieldbackground=c.panel, borderwidth=0,
                                  foreground=c.text, indent=0)
        ttk.Style(self).map("Collection.Treeview", background=[("selected", c.selected)],
                            foreground=[("selected", c.text)])

    def _session_status(self, row):
        # Off-selection receipts describe the export, not a live file check.
        status = self.tree.set(row, "Result")
        if status.startswith("Verified · "):
            return "Verified at save · " + status.removeprefix("Verified · ")
        return status

    def hint(self, row, _column):
        return f"{self.paths[int(row)]}\n{self._session_status(row)}"

    def inspect(self, _event):
        rows = self.tree.selection()
        if len(rows) == 1:
            row = rows[0]
            self.close_tip()
            show_information(self.tree, "File details", [
                ("Original photograph", str(self.paths[int(row)])),
                ("Session status", self._session_status(row))])
        return "break"

    def _scrolled(self, first, last):
        self.close_tip()
        self.scroll.set(first, last)
        if float(first) == 0 and float(last) == 1:
            self.scroll.grid_remove()
        else:
            self.scroll.grid()
        self.schedule()

    def set_paths(self, paths, result_for, get_plan, get_operations, selected, sources):
        self.generation += 1
        self.close_tip()
        self.paths = paths.copy()
        self.sources = sources
        self.get_plan, self.get_operations = get_plan, get_operations
        self.images = {p: item for p, item in self.images.items() if p in paths}
        self.tree.delete(*self.tree.get_children())
        self.title.set(f"Photos ({len(paths)})")
        for index, path in enumerate(paths):
            result = result_for(path)
            image = self.images.get(path, (None, ""))[1] or ""
            self.tree.insert("", "end", iid=str(index), values=(path.name, result), image=image)
        if selected is not None:
            row = str(paths.index(selected))
            self.tree.focus(row)
            self.tree.selection_set(row)
            self.tree.see(row)
        self.schedule()

    def set_result(self, path, result):
        row = str(self.paths.index(path))
        if self.tree.set(row, "Result") != result:
            self.close_tip()
        self.tree.set(row, "Result", result)
        self.schedule()

    def schedule(self):
        if not self.paths or not self.winfo_ismapped():
            return
        if self.label_timer is None:
            self.label_timer = self.after_idle(self.fit_labels)
        if self.timer is None and self.pending is None:
            self.timer = self.after(150, self._next)

    def _destroy(self, event):
        if event.widget is self:
            if self.label_timer is not None:
                self.after_cancel(self.label_timer)
                self.label_timer = None
            if self.timer is not None:
                self.after_cancel(self.timer)
                self.timer = None
            if self.pending is not None:
                self.pending.cancel()
            self.generation += 1
            self.paths = []

    def fit_labels(self):
        self.label_timer = None
        if not self.paths or not self.winfo_ismapped():
            return
        first, last = self.tree.yview()
        start = int(first*len(self.paths))
        rows = self.paths[start:max(1, math.ceil(last*len(self.paths)))]
        width = self.tree.column("#0", "width") - round(60*self.scale) - 6
        for i, path in enumerate(rows, start):
            row = str(i)
            title = fit_text(self.tree, path.name, width)
            status = self._session_status(row)
            result = fit_text(self.tree, status, width, middle=False)
            if status.startswith("Verified at save · ") and result != status:
                # Keep sequential numbers visible when two rows only differ by suffix.
                name = status.split(" · ")[1]
                short = name.removeprefix("photo-")
                compact = f"Verified at save · …{short}"
                if name == short or fit_text(self.tree, compact, width) != compact:
                    compact = f"Saved · {name}"
                result = fit_text(self.tree, compact, width)
            text = f"{title}\n{result}"
            if self.tree.item(row, "text") != text:
                self.tree.item(row, text=text)

    def _next(self):
        self.timer = None
        if not self.paths or not self.winfo_ismapped():
            return
        first, last = self.tree.yview()
        rows = self.paths[int(first*len(self.paths)):max(1, math.ceil(last*len(self.paths)))]
        for path in rows:
            ops = self.get_operations(path)
            if path not in self.images or self.images[path][0] != ops:
                break
        else:
            return
        generation = self.generation
        plan = self.get_plan(path) if ops else None
        binding = self.sources[path]
        side = max(24, round(46*self.scale))

        def load():
            image = render_photo(path, binding=binding)
            if plan:
                image = plan.compose(image)
            ratio = min(side/image.width, side/image.height, 1)
            size = max(1, round(image.width*ratio)), max(1, round(image.height*ratio))
            small = image.resize(size, Image.Resampling.LANCZOS, reducing_gap=2)
            tile = Image.new("RGBA", (side+max(4, round(7*self.scale)), side))
            tile.paste(small, ((side-small.width)//2, (side-small.height)//2))
            return tile

        def ready(small):
            self.pending = None
            if generation == self.generation and path in self.paths and ops == self.get_operations(path):
                image = ImageTk.PhotoImage(small, master=self) if small is not None else None
                self.images[path] = ops, image
                self.tree.item(str(self.paths.index(path)), image=image or "")
            self.schedule()

        self.pending = self.jobs.run(load, ready, lambda _error: ready(None))


class ReviewPanel(ttk.Frame):
    def __init__(self, parent, reveal):
        super().__init__(parent, style="Panel.TFrame", padding=(14, 12))
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        ttk.Label(self, text="Privacy review", style="Section.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 8))
        self.summary = tk.Text(self, wrap="word", takefocus=True, height=1, width=1, relief="flat",
                               borderwidth=0, highlightthickness=1, padx=3, cursor="arrow",
                               font=("Segoe UI", 10), state="disabled", exportselection=False)
        self.summary.grid(row=1, column=0, sticky="nsew")
        readonly_keys(self.summary)
        self.summary.control_label = "Privacy review"
        self.summary.bind("<Configure>", self._align)
        self.bar = ttk.Scrollbar(self, command=self.summary.yview)
        self.bar.grid(row=1, column=1, sticky="ns")
        self.summary.configure(yscrollcommand=self._scroll)
        self.details = tk.BooleanVar(self)
        self.expand = ttk.Checkbutton(self, text="Technical details", variable=self.details,
                                      command=self.draw)
        self.expand.grid(row=2, column=0, sticky="w", pady=(7, 0))
        self.reveal = ttk.Button(self, text="Show in folder", command=reveal, style="Small.TButton")
        tooltip(self.reveal, lambda: str(self.receipt.destination) if self.receipt else "")
        self.sections = []
        self.report = None
        self.receipt = None
        self.failure = self.running = False
        self.jpeg = self.synthetic = False
        self.apply_theme()

    def _scroll(self, first, last):
        self.bar.set(first, last)
        if float(first) == 0 and float(last) == 1:
            self.bar.grid_remove()
        else:
            self.bar.grid()

    def apply_theme(self):
        c = palette(self)
        self.summary.configure(background=c.panel, foreground=c.text, selectbackground=c.selected,
                               selectforeground=c.text, highlightbackground=c.panel, highlightcolor=c.accent)
        self.summary.tag_configure("section", foreground=c.muted, font=("Segoe UI Semibold", 9),
                                   spacing1=8, spacing3=3)
        self.summary.tag_configure("title", font=("Segoe UI Semibold", 12), foreground=c.text)
        self.summary.tag_configure("verified", foreground=c.success)
        self.summary.tag_configure("failed", foreground=c.danger)
        self.summary.tag_configure("muted", foreground=c.muted, spacing1=2)
        self.summary.tag_configure("privacy_note", foreground=c.muted, spacing1=6)
        self.summary.tag_configure("row", spacing1=0)
        self.reveal.configure(image=icon(self, "folder", c.muted, 16), compound="left")
        self.draw()

    def _align(self, _event=None):
        self.summary.tag_configure("row", tabs=(max(70, self.summary.winfo_width()-14), "right"))

    def show(self, sections, receipt, *, report, failure, running, jpeg=False, synthetic=False, notice=""):
        self.notice = notice
        self.sections = sections
        self.report = report
        self.receipt, self.failure, self.running = receipt, bool(failure), running
        self.jpeg, self.synthetic = jpeg, synthetic
        self.draw()

    def draw(self):
        if not self.sections:
            return
        summary = self.summary
        scroll = summary.yview()[0]
        c = palette(self)
        verification, geometry, edits, detected = self.sections
        if self.failure:
            label, symbol, tint, tag = "Verification failed", "alert", c.danger, "failed"
            note = verification[1].split("\n", 1)[-1]
        elif self.running:
            label, symbol, tint, tag = "Verifying copy", "clock", c.accent, "title"
            note = "Checking pixels and embedded data…"
        elif self.receipt:
            label = "Verified synthetic copy" if self.synthetic else "Verified clean copy"
            symbol, tint, tag = "check", c.success, "verified"
            note = self.receipt.destination.name + " · checked at save\n"
            note += "JPEG decoding verified." if self.jpeg else "Pixels matched."
            note += " Synthetic fields verified." if self.synthetic else " Metadata removed."
            if (self.receipt.metrics or {}).get("edge_warning"):
                note += "\nJPEG compression changed redaction edges. PNG keeps exact edges."
        else:
            label, symbol, tint, tag = "Pending export", "clock", c.muted, "title"
            note = ("The copy will include synthetic test metadata." if self.synthetic else
                    "The copy will omit source metadata.")
            note += ("\nPreview before JPEG compression." if self.jpeg else
                     "\nSaving checks the PNG and its pixels.")
            if self.notice:
                note = self.notice + "\n" + note
        summary.configure(state="normal")
        summary.delete("1.0", "end")
        summary.image_create("end", image=icon(self, symbol, tint, 17), padx=1)
        summary.insert("end", "  "+label+"\n", ("title", tag))
        summary.insert("end", note+"\n", "muted")
        for title, value in (geometry, edits):
            summary.insert("end", title.upper()+"\n", "section")
            for line in value.splitlines():
                label, gap, right = line.partition("  ")
                summary.insert("end", label+("\t"+right.strip() if gap else "")+"\n", "row")
        removed = self.receipt and self.report and not self.running and not self.failure
        summary.insert("end", ("SOURCE METADATA REMOVED" if removed else "SOURCE METADATA")+"\n", "section")
        if self.report:
            summary.insert("end", "Inspection incomplete. Some data may be unreadable.\n"
                           if self.report.partial else "No match applies only to readable source tags.\n", "muted")
            labels = {"GPS": "GPS location", "Camera / device": "Camera and device",
                      "EXIF": "EXIF", "Descriptive text": "Descriptive text",
                      "Embedded previews / thumbnails": "Thumbnails"}
            names = list(labels) + [n for n in self.report.categories if n not in labels]
            labels.update({"PNG ancillary data": "Extra PNG data", "Trailing data": "Data after image",
                           "Maker notes": "Manufacturer data"})
            for name in names:
                if name in self.report.categories:
                    state = "Removed" if removed else "Detected"
                else:
                    state = "Unconfirmed" if self.report.partial else "No match"
                summary.insert("end", labels.get(name, name)+"\t"+state+"\n", "row")
        else:
            summary.insert("end", detected[1]+"\n", "muted")
        if self.details.get():
            summary.insert("end", "FILE CHECKS\n", "section")
            if self.jpeg:
                summary.insert("end", "JPEG markers, scan and end of file\nDecoded image and dimensions\n", "row")
                metrics = self.receipt.metrics if self.receipt else {}
                if metrics and metrics.get("edge_pixels"):
                    summary.insert("end", f"Redaction edge difference (0–255): mean {metrics['edge_mean_error']:.1f}, "
                                   f"maximum {metrics['edge_max_error']}\n", "row")
            else:
                summary.insert("end", "Exact RGB pixels and dimensions\nPNG chunk order, CRCs and end of file\n", "row")
                if not self.synthetic:
                    summary.insert("end", "Allowed chunks: IHDR, IDAT, IEND\n", "row")
            if self.synthetic:
                summary.insert("end", "Only the generated profile and its synthetic description may be present.\n", "row")
            if self.report and self.report.partial:
                summary.insert("end", "ExifTool reported an incomplete or unusual source block.\n", "row")
        summary.insert("end", "Visible details can still identify a person or location.", "privacy_note")
        summary.configure(state="disabled")
        summary.yview_moveto(scroll)
        if self.receipt and not self.running:
            self.reveal.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        else:
            self.reveal.grid_remove()
# SPDX-License-Identifier: MPL-2.0
