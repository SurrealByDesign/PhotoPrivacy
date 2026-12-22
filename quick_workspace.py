"""Quick Clean has no draft editor. Every export starts with the bound source."""
from pathlib import Path
import subprocess
import tkinter as tk
from tkinter import ttk, filedialog

from appearance import scale, palette, icon
from fields import PhotoError
from metadata_workspace import ScrollingPanel
from photo_info import inspect_photo, NO_TAGS, category, binary_summary, description
from photos import SourceBinding, save_copy
from receipts import artifact_status
from synthetic_profiles import FORMATS
from ui_common import tooltip
from ui_text import fit_label
from viewer import button, label, photo_panel, clipped
from visuals import VisualPreview, confirm_preview, STALE


class QuickTab(VisualPreview, ttk.Frame):
    def __init__(self, parent, jobs):
        super().__init__(parent, padding=12)
        self.jobs = jobs
        self.busy = self.checking = False
        self.paths, self.bindings, self.receipts = [], {}, {}
        self.path = self.snapshot = self.folder = self.binding = None
        self.verified_versions = {}
        self.advanced = self.expanded = False
        self.fmt = tk.StringVar(self, "PNG")
        self.quality = tk.StringVar(self, "95")
        self.random = tk.BooleanVar(self)
        self.status = tk.StringVar(self)
        foot = ttk.Label(self, style="Muted.TLabel")
        foot.pack(side="bottom", fill="x", pady=(7,0))
        fit_label(foot, self.status)
        tooltip(foot, self.status.get)
        self.empty = tk.Canvas(self, highlightthickness=0, width=1, height=1)
        self.empty.pack(fill="both", expand=True)
        self.empty.bind("<Configure>", self.draw_empty)
        self.empty.bind("<Button-1>", lambda _: self.choose())
        self.empty.configure(cursor="hand2")
        self.center = ttk.Frame(self.empty, style="Panel.TFrame")
        self.symbol = label(self.center, "")
        self.symbol.pack(pady=(0,10))
        label(self.center, "Drop photos here", "Wordmark.TLabel").pack()
        label(self.center, "JPEG, PNG or HEIC   ·   Drop a folder for Batch Clean",
              "Muted.Panel.TLabel").pack(pady=(5,17))
        self.open_button = ttk.Button(self.center, text="Open photos…", command=self.choose,
                                      style="Primary.TButton", compound="left")
        self.open_button.pack(ipadx=14, ipady=3)
        tooltip(self.open_button, "Choose one or more photos (Ctrl+O). Paste image pixels with Ctrl+V.")
        self.local = label(self.center, "Processed locally on this computer", "Muted.Panel.TLabel", compound="left")
        self.local.pack(pady=(18,0))
        self.empty.create_window(0,0, window=self.center, tags="content")
        self.loaded = ttk.Frame(self)
        bar = ttk.Frame(self.loaded)
        bar.pack(fill="x", pady=(0,8))
        self.open_more = button(bar, "Open photos…", self.choose)
        self.redact = button(bar, "Redact image", lambda: self.transfer("redact"), "right")
        self.view = button(bar, "View metadata", lambda: self.transfer("view"), "right")
        self.picker = ttk.Combobox(bar, state="readonly", width=10)
        self.picker.bind("<<ComboboxSelected>>", lambda _: self.select(self.picker.current()))
        self.picker.control_label = "Selected photo"
        self.area = ttk.Frame(self.loaded)
        self.area.pack(fill="both", expand=True)
        self.area.columnconfigure(0, weight=1)
        self.area.rowconfigure(0, weight=1)
        self.preview = photo_panel(self.area, jobs)
        self.preview.grid(row=0, column=0, sticky="nsew", padx=(0,10))
        self.side = ttk.Frame(self.area, style="Panel.TFrame")
        self.side.grid(row=0, column=1, sticky="nsew")
        self.save = ttk.Button(self.side, text="Save clean copy", command=self.export, style="Primary.TButton",
                               compound="left")
        self.save.pack(side="bottom", fill="x", padx=14, pady=13, ipady=3)
        self.panel = ScrollingPanel(self.side)
        self.panel.pack(fill="both", expand=True)
        self.area.bind("<Configure>", self.resize)
        self.winfo_toplevel().bind("<<AppearanceChanged>>", self.theme, add="+")
        self.theme()

    def resize(self, event):
        unit = scale(self)
        self.area.columnconfigure(1, minsize=int(min(388*unit, max(301*unit, event.width*.32))))

    def theme(self, *_):
        colors = palette(self)
        self.empty.configure(background=colors.panel)
        self.symbol.configure(image=icon(self, "photos", colors.accent, 58))
        self.local.configure(image=icon(self, "check", colors.success, 16))
        for w, symbol in ((self.open_button, "folder"), (self.save, "save")):
            w.configure(image=icon(self, symbol, colors.accent_text, 19))
        self.draw_empty()
        self.draw()

    def draw_empty(self, *_):
        w, h = self.empty.winfo_width(), self.empty.winfo_height()
        self.empty.coords("content", w//2, h//2)
        self.empty.delete("border")
        self.empty.create_rectangle(10, 10, w-11, h-11, dash=(7,5), width=2,
                                    outline=palette(self).border, tags="border")

    def choose(self):
        if self.busy:
            return
        names = filedialog.askopenfilenames(parent=self, title="Open photos",
                                             filetypes=[("JPEG, PNG and HEIC", "*.png *.jpg *.jpeg *.heic *.heif"), ("All files","*.*")])
        if names:
            self.open_paths(names)

    def open_paths(self, names, binding=None):
        if self.busy or not names:
            return
        paths = list(dict.fromkeys(p if getattr(p,"memory", False) else Path(p).resolve() for p in names))
        if len(paths) > 10 or any(isinstance(p, Path) and p.is_dir() for p in paths):
            self.winfo_toplevel().to_batch(paths)
            return
        bindings = {p: binding or SourceBinding() for p in paths}
        self.read(paths[0], paths, bindings)

    def select(self, index):
        if not self.busy and 0 <= index < len(self.paths):
            self.read(self.paths[index], self.paths, self.bindings)

    def read(self, path, paths, bindings):
        self.set_busy(True, f"Reading {path.name}…")
        def ready(result):
            image, snapshot, self.revision, self.visual_problem = result
            if bindings is not self.bindings:
                self.receipts.clear()
                self.verified_versions.clear()
                self.folder = None
            self.path, self.paths, self.bindings = path, paths, bindings
            self.snapshot = snapshot
            self.binding = bindings[path]
            if self.verified_versions.get(path) is not self.revision:
                self.invalidate_visual()
            self.expanded = False
            self.panel.offset = 0
            self.empty.pack_forget()
            self.loaded.pack(fill="both", expand=True)
            if len(paths) > 1:
                self.picker.configure(values=[f"{n+1} of {len(paths)}   ·   {p.name}" for n,p in enumerate(paths)])
                self.picker.pack(side="left", fill="x", expand=True, padx=8)
                self.picker.current(paths.index(path))
            else:
                self.picker.pack_forget()
            self.display_visual(image, self.visual_problem)
            self.sync_visual()
            self.refresh_receipt()
        def failed(msg):
            if self.path and len(self.paths) > 1:
                self.picker.current(self.paths.index(self.path))
            self.set_busy(False, f"Could not open {path.name} · {msg}")
        self.jobs.run(lambda: self.prepare_visual(path, bindings[path],
                      inspect_photo(path, bindings[path], locate=False)), ready, failed)

    def invalidate_visual(self):
        self.receipts.pop(self.path, None)
        self.verified_versions.pop(self.path, None)

    def display_visual(self, image, message):
        self.preview.set_file(self.path, None if message else image, message, binding=self.binding)
        self.save.configure(text="Finish or cancel edit…" if self.revision.pending else "Save clean copy")
        normal = self.snapshot.warning if getattr(self.path,"memory",False) else (
            "Only the selected source is cleaned. Visible details stay in the picture.")
        self.set_busy(self.visual_rendering, message or self.visual_notice() or normal)
        if self.visual_problem and not self.revision.pending:
            self.save.state(["disabled"])
        self.draw()

    def transfer(self, target):
        if self.path and not self.busy:
            self.winfo_toplevel().transfer_photo(target, self.path, self.bindings[self.path])

    def set_busy(self, busy, message):
        self.busy = busy
        self.status.set(message)
        for w in (self.save, self.open_button, self.view, self.redact, self.picker, self.open_more):
            w.state(["disabled"] if busy else ["!disabled"])

    def destination(self):
        return self.folder or getattr(self.path, "parent", None)

    def choose_folder(self):
        if self.busy:
            return
        name = filedialog.askdirectory(parent=self, title="Destination for clean copies")
        if name:
            self.folder = Path(name).resolve()
            self.draw()

    def toggle(self, attr):
        if not self.busy:
            setattr(self, attr, not getattr(self, attr))
            self.draw()
            self.panel.scroll_to("moveto", 0)
            if self.advanced and attr == "advanced":
                self.after_idle(lambda: self.panel.scroll_to("moveto", 1))

    def draw(self):
        snap = self.snapshot
        if not snap:
            return
        parent = self.panel.inner
        for child in parent.winfo_children():
            child.destroy()
        box = ttk.Frame(parent, style="Panel.TFrame", padding=(15,14,6,6))
        box.pack(fill="x")
        colors = palette(self)
        def line(text, style="Panel.TLabel", color=None, pad=(1,2)):
            item = label(box, text, style, justify="left", anchor="w")
            if color:
                item.configure(foreground=color)
            item.pack(fill="x", pady=pad)
            item.bind("<Configure>", lambda e: e.widget.configure(wraplength=max(80,e.width-5)))
            return item
        def divide():
            ttk.Separator(box).pack(fill="x", pady=10)
        def toggle(title, attr):
            arrow = "chevron-down" if getattr(self, attr) else "chevron-right"
            ttk.Button(box, text=title, style="Section.Tool.TButton", command=lambda: self.toggle(attr),
                       image=icon(self, arrow, colors.muted, 14), compound="left").pack(fill="x")
        if self.visual_notice() and not self.visual_rendering:
            line(self.visual_notice(), "Section.TLabel", colors.danger if self.visual_problem else colors.success)
            if self.preview.image is not None:
                w, h = self.preview.image.size
                line(f"Output · {w:,} × {h:,} px", "Muted.Panel.TLabel")
            divide()
        receipt = self.receipts.get(self.path)
        if receipt:
            dest, digest = receipt
            line("Verified at save", "Section.TLabel", colors.success)
            clipped(box, str(dest.parent), "Muted.Panel.TLabel").pack(fill="x")
            clipped(box, dest.name).pack(fill="x")
            line("Source metadata removed from this copy." if not getattr(self.path,"memory",False) else "Copy verified from pasted pixels.", "Muted.Panel.TLabel")
            actions = ttk.Frame(box, style="Panel.TFrame")
            actions.pack(fill="x", pady=(4,0))
            button(actions, "Open verified copy", lambda: self.refresh_receipt("open"))
            button(actions, "Show in folder", lambda: self.refresh_receipt("folder"))
            ttk.Button(box, text="Compare before and after", style="Small.TButton",
                       command=lambda: self.refresh_receipt("compare")).pack(anchor="w", pady=(5,0))
            divide()
        clipped(box, self.path.name, "Section.TLabel").pack(fill="x")
        units = f"{snap.length/1048576:.2f} MiB" if snap.length >= 1048576 else f"{snap.length/1024:.1f} KiB"
        size = f"  ·  {units}" if not getattr(self.path,"memory",False) else ""
        prefix = "Source · " if self.revision.plan else ""
        line(f"{prefix}{snap.format}  ·  {snap.dimensions}{size}", "Muted.Panel.TLabel")
        if snap.omitted:
            line(snap.omitted, "Muted.Panel.TLabel")
        divide()
        toggle("Detected in source", "expanded")
        if snap.warning:
            line(snap.warning[:200], color=colors.danger)
        if not snap.categories and not snap.warning:
            line(NO_TAGS)
        for name in snap.categories:
            line("•   "+name)
            if self.expanded:
                rows = [(description(r[1]),binary_summary(r[2])) for r in snap.rows if category(r) == name]
                for key,value in rows[:4]:
                    clipped(box, f"{key}   {value}", "Muted.Panel.TLabel").pack(fill="x", padx=(14,0))
                if len(rows)>4:
                    line(f"    + {len(rows)-4} more in View metadata", "Muted.Panel.TLabel")
        divide()
        line("Clean copy", "Section.TLabel")
        fmt = self.fmt.get()
        line((fmt if not fmt.startswith("Match") else "Match original · "+snap.match_format+(" (HEIC is not written)" if snap.is_heic else ""))
             + ("   ·   Random name" if self.random.get() else "   ·   Next available name"))
        clipped(box, str(self.destination() or "Choose a destination when saving"), "Muted.Panel.TLabel").pack(fill="x")
        toggle("Advanced options", "advanced")
        if self.advanced:
            choice = ttk.Combobox(box, textvariable=self.fmt, state="readonly", values=(*FORMATS[:3], "Match original"))
            choice.control_label = "Output format"
            choice.pack(fill="x", pady=4)
            choice.bind("<<ComboboxSelected>>", lambda _: self.draw())
            if fmt in ("JPG","JPEG") or fmt.startswith("Match") and snap.match_format == "JPEG":
                line("JPEG quality · lossy")
                ttk.Spinbox(box, from_=1, to=100, textvariable=self.quality, width=6).pack(anchor="w")
            ttk.Checkbutton(box, text="Randomize filename", variable=self.random, command=self.draw).pack(anchor="w", pady=5)
            ttk.Button(box, text="Choose destination…", command=self.choose_folder).pack(anchor="w", pady=3)
        self.panel.enable_children()

    def export(self):
        if self.busy or not self.path or not self.visual_ready():
            return
        if not self.destination():
            self.choose_folder()
        folder = self.destination()
        if not folder:
            return
        path, image, binding = self.path, self.preview.image, self.bindings[self.path]
        fmt, random = self.fmt.get(), self.random.get()
        jpeg = fmt in ("JPEG","JPG") or fmt.startswith("Match") and self.snapshot.match_format == "JPEG"
        quality = self.quality.get() if jpeg else "95"
        if not quality.isdecimal() or len(quality)>3 or not 1 <= int(quality) <= 100:
            self.status.set("Enter a JPEG quality from 1 to 100.")
            return
        if not self.visual_ready():
            return
        revision, session = self.revision, self.visuals
        self.set_busy(True, "Saving and verifying…")
        self.draw()
        def write():
            confirm_preview(path, binding, revision, image)
            metrics = {}
            saved = save_copy(image, {}, folder, source_path=path, source_binding=binding, output_format=fmt,
                              random_names=random, quality=int(quality), verify_report=metrics.update,
                              redaction_mask=revision.mask() if jpeg else None,
                              publication=session.request(path, binding, revision)).resolve()
            if artifact_status(saved, metrics["sha256"]) != "verified":
                raise PhotoError("The published copy is unavailable or changed.")
            return saved, metrics["sha256"]
        def failed(error):
            self.set_busy(False, "Copy not saved · "+error)
            self.sync_visual()
        def done(receipt):
            if self.path != path or self.binding is not binding or self.current_visual() is not revision:
                self.set_busy(False, STALE)
                self.sync_visual()
                return
            self.receipts[path] = receipt
            self.verified_versions[path] = revision
            self.panel.offset = 0
            self.expanded = self.advanced = False
            self.set_busy(False, f"Verified at save   ·   {receipt[0]}")
            self.draw()
        self.jobs.run(write, done, failed)

    def refresh_receipt(self, action=None):
        path = self.path
        receipt = self.receipts.get(path)
        if not receipt or self.busy or self.checking and not action:
            return
        if self.current_visual() is not self.verified_versions.get(path):
            self.invalidate_visual()
            self.sync_visual()
            return
        binding = self.bindings[path]
        dest, digest = receipt
        self.checking = True
        def verify():
            with binding.read(path):
                return artifact_status(dest, digest)
        def checked(state):
            self.checking = False
            if self.path != path or self.receipts.get(path) is not receipt or self.busy:
                return
            if self.current_visual() is not self.verified_versions.get(path):
                self.invalidate_visual()
                self.sync_visual()
                return
            if state != "verified":
                self.invalidate_visual()
                self.status.set("Earlier copy or source changed or unavailable · " + state)
                self.draw()
            elif action == "compare":
                self.winfo_toplevel().compare_photos(path, binding, dest, digest)
            elif action == "open":
                self.winfo_toplevel().open_verified(dest, digest)
            elif action == "folder":
                try:
                    subprocess.Popen(["explorer.exe", "/select,", str(dest)])
                except OSError:
                    self.status.set("Could not show the saved file.")
        self.jobs.run(verify, checked, checked)
# SPDX-License-Identifier: MPL-2.0
