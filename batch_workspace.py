"""Folder discovery, progress and export receipts for the Batch Clean workspace."""
import json
import os
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from appearance import icon, palette, scale
from batch_engine import BatchRun, Discovery, Outcome, discover, error_text, validate_destination
from export_settings import ExportSettings
from fields import PhotoError
from heic_photo import EXTENSIONS as HEIC_EXTENSIONS
from metadata_workspace import ScrollingPanel
from photos import source_note
from synthetic_profiles import ExportOptions
from receipts import artifact_status
from ui_common import table, tooltip, unsaved_choice
from ui_text import fit_label, fit_text, show_information
from control_labels import update_label


def byte_label(value):
    for suffix in ("B", "KiB", "MiB", "GiB"):
        if value < 1024 or suffix == "GiB":
            return f"{value:,.0f} {suffix}" if suffix == "B" else f"{value:,.1f} {suffix}"
        value /= 1024


def duration(seconds):
    if seconds < 1:
        return f"{seconds:.2f}s"
    seconds = round(seconds)
    if seconds < 60:
        return f"{seconds}s"
    return f"{seconds // 60}m {seconds % 60:02d}s"


class BatchTab(ttk.Frame):
    def __init__(self, parent, jobs):
        super().__init__(parent)
        self.jobs = jobs
        self.inputs, self.items = [], []
        self.discovery = Discovery()
        self.removed = set()
        self.folder = self.run = self.last_report = None
        self.running = self.scanning = self.compact = self.show_options = False
        self.scan_token, self.scan_stop = 0, threading.Event()
        self.receipt_stop = threading.Event()
        self.after_batch = None
        self.report_folder = None
        self.poll = self.row_job = None
        self.recursive = tk.BooleanVar(self)
        self.preserve = tk.BooleanVar(self)
        self.skip_done = tk.BooleanVar(self, True)
        self.status = tk.StringVar(self, "Choose a folder or drop photos here to begin.")
        self.stats = tk.StringVar(self, "0 photos")
        self.destination_name = tk.StringVar(self, "Choose destination…")
        self.output_text = tk.StringVar(self)
        self.current = tk.StringVar(self)
        self.images = []
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self.bar = ttk.Frame(self, padding=(12, 6), style="Panel.TFrame")
        self.bar.grid(row=0, column=0, sticky="ew")
        self.add_folder = self.button(self.bar, "Select folder…", self.choose_folders, "folder")
        self.add_files = self.button(self.bar, "Add files…", self.choose_files, "plus")
        self.toggle_options = self.button(self.bar, "Options", self.toggle_panel, "")
        for button in (self.add_folder, self.add_files):
            button.pack(side="left", padx=(0, 5))
        self.begin = self.button(self.bar, "Start batch", self.start, "", "Primary.TButton")
        self.begin.pack(side="right", padx=(6, 0))
        self.pause_button = self.button(self.bar, "Pause", self.pause_resume)
        self.cancel_button = self.button(self.bar, "Cancel", self.cancel)
        self.body = ttk.Frame(self, padding=(12, 10))
        self.body.grid(row=1, column=0, sticky="nsew")
        self.body.rowconfigure(0, weight=1)
        self.body.columnconfigure(0, weight=1)
        self.queue_pane = ttk.Frame(self.body, padding=(14, 12), style="Panel.TFrame")
        self.queue_pane.grid(row=0, column=0, sticky="nsew")
        self.queue_pane.rowconfigure(2, weight=1)
        self.queue_pane.columnconfigure(0, weight=1)
        queue_header = ttk.Frame(self.queue_pane, style="Panel.TFrame")
        queue_header.grid(row=0, column=0, sticky="ew")
        ttk.Label(queue_header, text="Processing queue", style="Section.TLabel").pack(side="left")
        self.clear = self.button(queue_header, "Clear queue", self.clear_queue, "", "Flat.TButton")
        self.clear.pack(side="right")
        self.remove = self.button(queue_header, "Remove", self.remove_selected, "", "Flat.TButton")
        self.remove.pack(side="right")
        self.details = self.button(queue_header, "File details", self.show_item, "", "Small.TButton")
        self.details.pack(side="right")
        tooltip(self.details, "Select one file, then press Enter or double-click it for the full path and result.")
        tooltip(self.remove, "Remove the selected items from this queue only (Delete).")
        tooltip(self.begin, self.export_scope)
        info = ttk.Frame(self.queue_pane, style="Panel.TFrame")
        info.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(info, textvariable=self.stats, style="Muted.Panel.TLabel").pack(anchor="w")
        self.scope_note = ttk.Label(info, text="Applied visual edits are included. Finish pending edits in Redact & Clean.",
                                    style="Panel.TLabel", justify="left")
        self.scope_note.pack(anchor="w", pady=(2, 0))
        info.bind("<Configure>", lambda event: self.scope_note.configure(wraplength=max(1, event.width - 8)))
        self.table_frame, self.queue = table(self.queue_pane, (("Photograph", 150), ("Folder", 80),
                                                               ("Size", 65), ("Status", 130)))
        self.queue.configure(selectmode="extended")
        self.queue.full_value = self.full_cell
        self.queue.control_label = "Batch processing queue"
        for key, width, minimum, grow in zip(self.queue.display, (152, 135, 78, 228),
                                             (100, 64, 78, 110), (True, True, False, True)):
            self.queue.column(key, stretch=grow, width=round(width*scale(self)),
                              minwidth=round(minimum*scale(self)))
        self.queue.bind("<<TreeviewSelect>>", self.selection_changed)
        self.queue.bind("<Delete>", lambda _: self.remove_selected())
        self.queue.bind("<Double-Button-1>", self.show_item)
        self.queue.bind("<Return>", self.show_item)
        self.empty = ttk.Frame(self.queue_pane, style="Panel.TFrame")
        self.empty.grid(row=2, column=0, sticky="nsew")
        center = ttk.Frame(self.empty, style="Panel.TFrame")
        center.place(relx=.5, rely=.5, anchor="center")
        self.empty_icon = ttk.Label(center, style="Panel.TLabel")
        self.empty_icon.pack(pady=(0, 8))
        ttk.Label(center, text="Drop folders or photos here", style="Section.TLabel").pack()
        ttk.Label(center, text="JPEG, PNG and HEIC  ·  Processed on this computer",
                  style="Muted.Panel.TLabel").pack(pady=(4, 12))
        self.empty_choose = self.button(center, "Select folder…", self.choose_folders, "folder")
        self.empty_choose.pack()

        self.settings_pane = ttk.Frame(self.body, padding=(12, 12), style="Panel.TFrame")
        self.settings_pane.grid(row=0, column=1, sticky="nsew", padx=(10, 0))
        self.scroller = ScrollingPanel(self.settings_pane)
        self.scroller.pack(fill="both", expand=True)
        sidebar = self.scroller.inner
        self.side_heading(sidebar, "Destination")
        self.destination = self.button(sidebar, "Choose destination…", self.choose_destination, "folder")
        self.destination.configure(textvariable=self.destination_name)
        self.destination.control_label = "Choose destination"
        self.destination.pack(anchor="w", pady=(7, 0))
        tooltip(self.destination, lambda: str(self.folder or "Choose a separate output folder"))
        self.divider(sidebar)
        self.side_heading(sidebar, "Queue options")
        self.recurse_check = ttk.Checkbutton(sidebar, text="Include subfolders", variable=self.recursive,
                                             command=self.scan)
        self.tree_check = ttk.Checkbutton(sidebar, text="Preserve source folder structure",
                                          variable=self.preserve, command=self.structure_note)
        self.keep_note = ttk.Label(sidebar, text="Keeps folder names in the destination.",
                                   justify="left", wraplength=186, style="Muted.Panel.TLabel")
        self.skip_check = ttk.Checkbutton(sidebar, text="Skip completed items on retry", variable=self.skip_done)
        tooltip(self.skip_check, "Skip previously completed items when retrying with the same settings in this session.")
        for check in (self.recurse_check, self.tree_check, self.skip_check):
            check.pack(anchor="w", pady=(7, 0))
        self.divider(sidebar)
        self.side_heading(sidebar, "Output")
        self.output = ExportSettings(sidebar, jobs, mode="batch", on_change=self.update_output)
        self.output.pack(anchor="w", pady=(7, 4))
        self.output_note = ttk.Label(sidebar, textvariable=self.output_text, style="Muted.Panel.TLabel",
                                     justify="left", wraplength=220)
        self.output_note.pack(anchor="w")
        self.summary_pane = ttk.Frame(sidebar, style="Panel.TFrame")
        self.summary_title = tk.StringVar(self)
        ttk.Label(self.summary_pane, textvariable=self.summary_title, style="Section.TLabel",
                  wraplength=round(220*scale(self)), justify="left").pack(anchor="w")
        self.metrics = ttk.Frame(self.summary_pane, style="Panel.TFrame")
        self.metrics.pack(fill="x", pady=(8, 0))
        self.metrics.columnconfigure(0, weight=1)
        self.metric_values = {}
        for row, label in enumerate(("Files discovered", "Eligible photos", "Processed", "Verified exports",
                                     "Failed", "Skipped", "Cancelled", "Unsupported files",
                                     "Time", "Average rate", "Input size", "Output size")):
            ttk.Label(self.metrics, text=label, style="Muted.Panel.TLabel").grid(row=row,column=0,sticky="w",pady=1)
            value = self.metric_values[label] = tk.StringVar(self)
            ttk.Label(self.metrics, textvariable=value, style="Panel.TLabel").grid(row=row,column=1,sticky="e")
        self.divider(self.summary_pane)
        self.summary_mode = tk.StringVar(self)
        ttk.Label(self.summary_pane,textvariable=self.summary_mode,justify="left",style="Panel.TLabel",
                  wraplength=round(220*scale(self))).pack(anchor="w",pady=(0,8))
        self.open_output = self.button(self.summary_pane, "Open output folder", self.reveal, "folder", "Small.TButton")
        self.open_output.pack(anchor="w")
        tooltip(self.open_output, lambda: str(self.report_folder or ""))
        self.report_button = self.button(self.summary_pane, "Export summary…", self.save_report, "", "Flat.TButton")
        self.report_button.pack(anchor="w", pady=2)
        self.retry_button = self.button(self.summary_pane, "Retry failed files", lambda: self.start(True))
        self.first_error = self.button(self.summary_pane, "View failures", self.next_error)
        tooltip(self.first_error, "Select the next failed photo (F8). Press Enter to inspect it.")
        self.adjust = self.button(self.summary_pane, "Back to options", self.leave_report, "", "Flat.TButton")
        self.adjust.pack(anchor="w", pady=2)
        self.again = self.button(self.summary_pane, "Start another batch", self.new_batch, "", "Small.TButton")
        self.again.pack(anchor="w", pady=4)
        self.config_widgets = tuple(w for w in sidebar.pack_slaves() if w != self.summary_pane)
        self.scroller.enable_children()
        self.footer = ttk.Frame(self, style="Panel.TFrame", padding=(14, 8))
        self.footer.grid(row=2, column=0, sticky="ew")
        self.footer.columnconfigure(0, weight=1)
        self.progress = ttk.Progressbar(self.footer, mode="determinate")
        self.progress.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.feedback = ttk.Label(self.footer, textvariable=self.status, style="Panel.TLabel", anchor="w")
        self.feedback.grid(row=1, column=0, sticky="ew")
        fit_label(self.feedback, self.status)
        tooltip(self.feedback, self.status.get)
        self.file_progress = ttk.Frame(self.footer, style="Panel.TFrame")
        self.file_progress.grid(row=2, column=0, sticky="ew", pady=(4,0))
        self.stage_bar = ttk.Progressbar(self.file_progress, maximum=5, length=85)
        self.stage_bar.pack(side="left", padx=(0,8))
        self.current_label = ttk.Label(self.file_progress, textvariable=self.current, style="Muted.Panel.TLabel")
        self.current_label.pack(side="left", expand=True, fill="x")
        fit_label(self.current_label, self.current, middle=True)
        tooltip(self.current_label, self.current.get)
        self.bind("<Configure>", self.resize)
        self.winfo_toplevel().bind("<<AppearanceChanged>>", self.retheme, add="+")
        self.update_output()
        self.controls()
        self.retheme()

    def button(self, parent, label, command, glyph="", style="TButton"):
        widget = ttk.Button(parent, text=label, command=command, style=style)
        if glyph:
            self.images.append((widget, glyph))
        return widget

    def retheme(self, _event=None):
        for button, glyph in self.images:
            button.configure(image=icon(self, glyph, palette(self).text, 17), compound="left")
        self.empty_icon.configure(image=icon(self, "folder", palette(self).accent, 38))

    @staticmethod
    def side_heading(parent, title):
        ttk.Label(parent, text=title, style="Section.TLabel").pack(anchor="w")

    @staticmethod
    def divider(parent):
        ttk.Separator(parent).pack(fill="x", pady=12)

    def resize(self, event=None):
        if event and event.widget is not self:
            return
        compact = self.winfo_width() < 815*scale(self)
        self.compact = compact
        self.keep_note.configure(wraplength=round(185*scale(self)))
        self.layout_panels()

    def toggle_panel(self):
        self.show_options = not self.show_options
        self.layout_panels()

    def layout_panels(self):
        if self.compact:
            self.toggle_options.pack(side="left")
            panel = "Summary" if self.last_report else "Options"
            self.toggle_options.configure(text="Queue" if self.show_options else panel)
            update_label(self.toggle_options)
            if self.show_options:
                self.queue_pane.grid_remove()
                self.settings_pane.grid(row=0, column=0, sticky="nsew", padx=0)
            else:
                self.settings_pane.grid_remove()
                self.queue_pane.grid()
            self.body.columnconfigure(1, minsize=0)
        else:
            self.toggle_options.pack_forget()
            self.queue_pane.grid()
            self.body.columnconfigure(1, minsize=round(278*scale(self)))
            self.settings_pane.grid(row=0, column=1, sticky="nsew", padx=(10, 0))

    def update_output(self):
        if hasattr(self, "output"):
            opt = self.output.options
            self.output_text.set(f"{opt.output_format}  ·  " + ("Random names" if opt.random_names else "Sequential names")
                                 + "\n" + ("Add synthetic metadata" if opt.synthetic else "Remove source metadata"))
            self.refresh_rows()

    def export_scope(self):
        folder = str(self.folder) if self.folder else "Choose a separate destination."
        noun = "photo" if len(self.items) == 1 else "photos"
        return (f"Start batch · {len(self.items):,} queued {noun} (Ctrl+S)\n"
                f"{self.output_text.get()}\n{folder}")

    def structure_note(self):
        if self.preserve.get():
            self.keep_note.pack(before=self.skip_check, anchor="w", padx=(20, 0), pady=(3, 0))
        else:
            self.keep_note.pack_forget()
        self.refresh_rows()

    def choose_folders(self):
        if not self.running:
            path = filedialog.askdirectory(parent=self, title="Select an input folder", mustexist=True)
            if path:
                self.add_paths([path])

    def choose_files(self):
        if not self.running:
            paths = filedialog.askopenfilenames(parent=self, title="Add photos",
                        filetypes=(("JPEG, PNG and HEIC photos", "*.jpg *.jpeg *.png *.heic *.heif"), ("All files", "*.*")))
            self.add_paths(paths)

    def add_paths(self, paths):
        if self.running or not paths:
            return
        self.leave_report()
        existing = set(self.inputs)
        for path in paths:
            path = Path(path).absolute()
            if path not in existing:
                self.inputs.append(path)
                existing.add(path)
            if self.removed:
                try:
                    from batch_engine import identity
                    self.removed.discard(identity(path, path.stat()))
                except OSError:
                    pass
        self.scan()

    def choose_destination(self):
        folder = filedialog.askdirectory(parent=self, title="Choose a separate output folder", mustexist=True)
        if folder:
            self.set_destination(folder)

    def set_destination(self, folder):
        if self.running:
            return
        try:
            dest = validate_destination(folder, self.discovery.roots, scanned_roots=True)
        except (PhotoError, OSError) as exc:
            self.status.set(error_text(exc))
            return
        self.folder = dest
        self.destination_name.set(fit_text(self.destination, dest.name or str(dest), round(175*scale(self))))
        self.refresh_rows()
        self.scan()

    def scan(self):
        if self.running:
            return
        self.leave_report()
        self.receipt_stop.set()
        self.scan_token += 1
        token = self.scan_token
        self.scan_stop.set()
        self.scan_stop = threading.Event()
        self.scanning = True
        self.status.set("Looking for photographs…")
        self.controls()
        inputs = tuple(self.inputs)
        excluded = (self.folder,) if self.folder else ()
        recursive, removed, stop = self.recursive.get(), set(self.removed), self.scan_stop
        def success(discovery):
            if token != self.scan_token:
                return
            if self.folder and any(root == self.folder or self.folder in root.parents for root in discovery.roots):
                self.folder = None
                self.destination_name.set("Choose destination…")
                self.scan()
                return
            self.scanning = False
            old = {item.identity: item for item in self.items}
            for new in discovery.items:
                previous = old.get(new.identity)
                if previous and new.path == previous.path:
                    new.receipt, new.artifact = previous.receipt, previous.artifact
                    new.outcome, new.failure, new.note = previous.outcome, previous.failure, previous.note
            self.discovery = discovery
            self.items = discovery.items
            self.populate()
            notes = []
            if discovery.duplicates:
                notes.append(f"{discovery.duplicates:,} duplicate inputs ignored")
            if discovery.inaccessible:
                notes.append(f"{discovery.inaccessible:,} inaccessible entries skipped")
            if discovery.excluded:
                notes.append(f"{discovery.excluded:,} links or output paths excluded")
            if any(item.path.suffix.lower() in HEIC_EXTENSIONS for item in self.items):
                notes.append("HEIC photos: only the main picture is copied, in standard range")
            if self.items:
                prompt = "Ready to process." if self.folder else "Choose a destination folder."
            elif self.inputs:
                prompt = "No supported photos in the queue. Check subfolders or add JPEG, PNG or HEIC files."
            else:
                prompt = "Drop folders or photos here to begin."
            self.status.set(" · ".join([prompt, *notes]))
            self.controls()
        def failure(message):
            if token == self.scan_token:
                self.scanning = False
                self.status.set(message)
                self.controls()
        self.jobs.run(lambda: discover(inputs, recursive, excluded, removed, stop.is_set), success, failure)

    def populate(self):
        if self.row_job:
            self.after_cancel(self.row_job)
            self.row_job = None
        self.queue.close_tip()
        self.queue.delete(*self.queue.get_children())
        self.table_frame.grid_remove()
        self.empty.grid_remove()
        noun = "photo" if len(self.items) == 1 else "photos"
        self.stats.set(f"{len(self.items):,} {noun}  ·  {byte_label(sum(i.size for i in self.items))} input"
                       f"  ·  {self.discovery.unsupported:,} unsupported")
        if not self.items:
            self.empty.grid()
            return
        self.table_frame.grid(row=2, column=0, sticky="nsew")
        def add(start):
            self.row_job = None
            end = min(len(self.items), start+160)
            for n in range(start, end):
                i = self.items[n]
                status = self.row_status(i)
                self.queue.insert("", "end", iid=str(n), values=(i.path.name, str(i.relative) if i.relative.parts else i.path.parent.name or str(i.path.parent),
                                                                  byte_label(i.size), status))
            if end < len(self.items):
                self.row_job = self.after(1, add, end)
        add(0)

    def row_status(self, item):
        revision = self._root().visuals.current(item.path, item.identity)
        if revision.pending and not item.failed:
            return "Pending edit · Finish in Redact & Clean"
        if item.receipt and item.receipt.revision is not revision and not item.failed:
            return "Earlier export · visual edits changed"
        if revision.plan and item.outcome is Outcome.READY:
            return "Ready · Visual edits included"
        if not item.receipt or item.failed or item.outcome is Outcome.CANCELLED:
            return item.status
        if item.artifact in ("missing", "changed", "inaccessible"):
            return item.status
        if not item.receipt.matches(item, self.folder, self.output.options, self.preserve.get()):
            return "Earlier export · different settings"
        detail = " · Visual edits included" if revision.plan else ""
        return f"{item.status} · {item.output.name}{detail}"

    def refresh_rows(self):
        if not self.running:
            for idx, item in enumerate(self.items):
                if self.queue.exists(str(idx)):
                    self.queue.update_value(str(idx), "Status", self.row_status(item))

    def refresh_receipt(self):
        """Check recorded copies off Tk. A new scan or run retires outstanding work."""
        if self.running or self.scanning:
            return
        self.refresh_rows()
        receipts = [(i, item.receipt) for i, item in enumerate(self.items) if item.receipt]
        if not receipts:
            return
        self.receipt_stop.set()
        stop = self.receipt_stop = threading.Event()

        def check():
            results = []
            for index, receipt in receipts:
                if stop.is_set():
                    break
                results.append((index, artifact_status(receipt.destination, receipt.sha256)))
            return results

        def update(results):
            if stop.is_set():
                return
            for index, state in results:
                self.items[index].artifact = state
            self.refresh_rows()

        self.jobs.run(check, update, lambda _: update([(i, "inaccessible") for i, _ in receipts]))

    def selection_changed(self, event=None):
        selected = self.queue.selection()
        self.remove.state(["!disabled"] if selected and not self.running and not self.scanning else ["disabled"])
        can_read = len(selected) == 1 and not (self.running or self.scanning)
        self.details.state(["!disabled"] if can_read else ["disabled"])
        if event and self.last_report and self.status.get().startswith("Enter for file details"):
            self.status.set(self.completed_text)
        if event and can_read and int(selected[0]) < len(self.items):
            item = self.items[int(selected[0])]
            if item.failed:
                self.status.set("Enter for file details  ·  F8 for next failure  ·  "+item.status)
            elif self.last_report:
                self.status.set(self.completed_text)

    def full_cell(self, row, column):
        if int(row) >= len(self.items):
            return ""
        item = self.items[int(row)]
        if column < 2:
            return str(item.path if column == 0 else item.path.parent)
        return self.queue.set(row, self.queue.fields[column])

    def next_error(self, _event=None):
        if self.scanning or self.running or not self.items:
            return "break"
        selection = self.queue.selection()
        start = int(selection[0]) + 1 if selection else 0
        for n in range(len(self.items)):
            i = (n + start) % len(self.items)
            if self.items[i].failed:
                if not self.queue.exists(str(i)):
                    if self.row_job:
                        self.after(40, self.next_error)
                    return "break"
                self.show_options = False
                self.layout_panels()
                self.queue.focus(str(i))
                self.queue.selection_set(str(i))
                self.queue.see(str(i))
                self.queue.focus_set()
                return "break"
        return "break"

    def show_item(self, event=None):
        if self.scanning or self.running:
            return "break"
        if event and event.type == tk.EventType.ButtonPress:
            if self.queue.identify_region(event.x, event.y) != "cell":
                return
            row = self.queue.identify_row(event.y)
        else:
            selection = self.queue.selection()
            row = selection[0] if len(selection)==1 else None
        if not row or int(row) >= len(self.items):
            return "break"
        item = self.items[int(row)]
        sections = [("Original photograph", str(item.path))]
        failed = item.failed
        reason = item.failure if failed else None
        if failed:
            sections.append(("Why it failed", reason))
            if "pending edit" in reason or "Visual edits changed" in reason:
                action = "Review the photo in Redact & Clean. Apply or cancel the pending edit."
            elif any(word in reason.lower() for word in ("drive", "space", "access", "permissions", "folder")):
                action = "Check that the source is available and the destination is writable with enough free space."
            else:
                action = ("Check that this file opens as a supported still JPEG, PNG or HEIC. Restore a complete "
                          "copy at the same path, or remove the file from the queue.")
            retry = ("Choose Retry failed files, or Back to options to change the destination."
                     if self.last_report else "Use Start batch to run the queue with your current settings.")
            if self.last_report and self.compact:
                retry = "Open Summary. " + retry
            sections.append(("Next step", action+" "+retry))
        else:
            sections.append(("Queue status", self.row_status(item)))
            note = item.note or source_note(item.path)
            if note:
                sections.append(("HEIC source", note))
        self.queue.close_tip()
        if failed or not item.receipt:
            show_information(self.queue, "Failed file" if failed else "File details", sections, error=reason)
            return "break"

        receipt = item.receipt
        token = self.scan_token
        run = self.run
        selection = self.queue.selection()

        def checked(state):
            if token != self.scan_token or self.run is not run or self.queue.selection() != selection:
                return
            if not self.winfo_viewable() or self.winfo_toplevel().grab_current():
                return
            item.artifact = state
            self.queue.update_value(row, "Status", self.row_status(item))
            sections[1] = ("Queue status", self.row_status(item))
            sections.append(("Saved output · " + receipt.operation, str(receipt.destination)))
            result = {"verified": "Matched the verified SHA-256 at this check.",
                      "missing": "The earlier output is missing or was moved.",
                      "inaccessible": "The earlier output cannot be checked.",
                      "changed": "The earlier output changed after verification."}[state]
            sections.append(("File check", result))
            show_information(self.queue, "File details", sections)

        self.jobs.run(lambda: artifact_status(receipt.destination, receipt.sha256), checked,
                      lambda _: checked("inaccessible"))
        return "break"

    def remove_selected(self):
        if not self.running and not self.scanning:
            self.removed.update(self.items[int(id)].identity for id in self.queue.selection())
            self.scan()

    def clear_queue(self):
        if self.running:
            return
        self.scan_token += 1
        self.scan_stop.set()
        self.receipt_stop.set()
        self.scanning = False
        self.inputs.clear()
        self.items = []
        self.run = None
        self.removed.clear()
        self.discovery = Discovery()
        self.leave_report()
        self.populate()
        self.current.set("")
        self.status.set("Drop folders or photos here to begin.")
        self.show_options = False
        self.layout_panels()
        self.controls()

    def new_batch(self):
        if self.running:
            return
        self.clear_queue()
        self.folder = None
        self.destination_name.set("Choose destination…")
        self.output.set_options(ExportOptions())
        self.recursive.set(False)
        self.preserve.set(False)
        self.skip_done.set(True)
        self.structure_note()

    def start(self, only_failed=False):
        if self.running or self.scanning or not self.items:
            return
        self.leave_report()
        self.receipt_stop.set()
        try:
            folder = validate_destination(self.folder, self.discovery.roots, scanned_roots=True)
        except (PhotoError, OSError) as exc:
            self.status.set(error_text(exc))
            if not self.folder:
                self.show_options = True
                self.layout_panels()
                self.destination.focus_set()
            return
        self.run = BatchRun(self.discovery, folder, self.output.options, preserve=self.preserve.get(),
                            skip_done=self.skip_done.get(), only_failed=only_failed, visuals=self._root().visuals)
        self.running = True
        self.after_batch = None
        self.show_options = False
        self.layout_panels()
        self.progress.configure(maximum=len(self.items), value=0)
        self.status.set("Preparing to write verified copies…")
        self.controls()
        self.jobs.run(self.run.run, self.finished, self.failed)
        self.refresh_progress()

    def refresh_progress(self):
        self.poll = None
        if not self.running:
            return
        done, active, changes = self.run.snapshot()
        for idx, state in changes:
            row = str(idx)
            item = self.items[idx]
            if self.queue.exists(row):
                self.queue.update_value(row, "Status", self.row_status(item))
        self.progress.configure(value=done)
        elapsed = self.run.active_seconds()
        count = len(self.items)
        state = "Cancelling" if self.run.cancelled else "Paused" if self.run.paused else "Processing"
        eta = f"  ·  About {duration(elapsed*(count-done)/done)} remaining" if done >= 3 and elapsed >= 1 and state == "Processing" else ""
        noun = "photo" if count == 1 else "photos"
        self.status.set(f"{state}  ·  {done:,} of {count:,} {noun}{eta}")
        phases = ("Reading","Decoding","Writing","Verifying","Publishing")
        if active:
            idx, phase = next(iter(active.items()))
            stage = phases.index(phase)+1
            self.stage_bar.configure(value=stage)
            filename = self.items[idx].path.name
            self.current.set(f"File stage {stage} of 5  ·  {phase}  ·  {filename}"
                             + ("  ·  2 files active" if len(active)>1 else ""))
        else:
            self.stage_bar.configure(value=0)
            self.current.set("Waiting for a file…" if done<count else "Processing finished.")
        for idx, phase in active.items():
            if self.queue.exists(str(idx)):
                self.queue.update_value(str(idx), "Status", phase)
        self.poll = self.after(90, self.refresh_progress)

    def pause_resume(self):
        if self.running and not self.run.cancelled:
            self.run.pause(not self.run.paused)
            self.pause_button.configure(text="Resume" if self.run.paused else "Pause")
            update_label(self.pause_button)
            self.status.set("Paused at the next file checkpoint." if self.run.paused else "Processing…")

    def cancel(self):
        if self.running:
            self.run.cancel()
            self.cancel_button.state(["disabled"])
            self.pause_button.state(["disabled"])
            self.status.set("Cancelling at the next file checkpoint…")

    def finish_controls(self):
        if self.poll:
            self.after_cancel(self.poll)
            self.poll = None
        self.running = False
        self.current.set("")
        self.controls()
        self.populate()

    def finished(self, report):
        self.last_report = report
        self.report_folder = self.run.folder if self.run else self.folder
        self.finish_controls()
        self.progress.configure(value=report.processed + report.skipped_only)
        lead = report.headline if report.cancelled or not report.verified else (
            "Last retry" if report.retry else "Last batch")
        self.completed_text = (f"{lead}  ·  {report.verified:,} verified  ·  "
                               f"{report.failed:,} failed  ·  {report.skipped_only:,} skipped")
        if report.cancelled:
            self.completed_text += f"  ·  {report.unfinished:,} cancelled"
        self.status.set(self.completed_text)
        self.summary_title.set(report.headline)
        rate = report.verified / report.elapsed if report.elapsed else 0
        values = {
            "Files discovered": f"{report.discovered+report.unsupported:,}",
            "Eligible photos": f"{report.discovered:,}",
            "Processed": f"{report.processed:,}",
            "Verified exports": f"{report.verified:,}",
            "Failed": f"{report.failed:,}",
            "Skipped": f"{report.skipped_only:,}",
            "Cancelled": f"{report.unfinished:,}",
            "Unsupported files": f"{report.unsupported:,}",
            "Time": duration(report.elapsed),
            "Average rate": f"{rate:,.1f} photos/s",
            "Input size": byte_label(report.input_bytes),
            "Output size": byte_label(report.output_bytes),
        }
        for label, value in values.items():
            self.metric_values[label].set(value)
        name_mode = "random names" if report.randomized else "sequential names"
        mode = "synthetic metadata" if report.synthetic else "clean"
        left = sum(bool(item.note) and item.outcome is Outcome.VERIFIED for item in self.items)
        self.summary_mode.set(f"{report.result}\nSettings · {report.output_format} · {name_mode} · {mode}"
                              + (f"\nHEIC · {left:,} exported without HDR or extra images" if left else ""))
        self.open_output.state(["!disabled"] if report.verified else ["disabled"])
        for w in self.config_widgets:
            w.pack_forget()
        self.keep_note.pack_forget()
        self.summary_pane.pack(fill="x")
        if report.failed:
            self.first_error.pack(before=self.metrics, anchor="w", pady=(6,0))
            self.retry_button.pack(before=self.open_output, anchor="w", pady=4)
        else:
            self.first_error.pack_forget()
            self.retry_button.pack_forget()
        self.show_options = True
        self.layout_panels()
        self.scroller.scroll_to("moveto", 0)
        continuation, self.after_batch = self.after_batch, None
        if continuation and not (report.failed or report.cancelled):
            continuation()

    def failed(self, message):
        self.after_batch = None
        self.finish_controls()
        self.status.set(message)

    def leave_report(self):
        if not self.last_report:
            return
        self.last_report = None
        self.report_folder = None
        self.run = None
        self.status.set("Choose options and start the batch when ready.")
        self.layout_panels()
        self.summary_pane.pack_forget()
        for w in self.config_widgets:
            if isinstance(w, ttk.Separator):
                w.pack(fill="x", pady=12)
            else:
                w.pack(anchor="w", pady=(4, 0))
        self.structure_note()

    def reveal(self):
        if self.report_folder:
            try:
                if self.report_folder.resolve(strict=True) != self.report_folder:
                    self.status.set("The saved destination now points to a different folder.")
                    return
                os.startfile(self.report_folder)
            except OSError as exc:
                self.status.set(error_text(exc))

    def save_report(self):
        if not self.last_report:
            return
        path = filedialog.asksaveasfilename(parent=self, title="Save batch summary", defaultextension=".json",
                    initialfile="batch-summary.json", filetypes=(("JSON summary", "*.json"),))
        if path:
            try:
                with Path(path).open("x", encoding="utf-8") as stream:
                    json.dump(self.last_report.summary(), stream, indent=2, ensure_ascii=False)
                    stream.write("\n")
                self.status.set("Summary saved. It contains counts and settings only.")
            except FileExistsError:
                self.status.set("That name already exists. Choose another summary filename.")
            except OSError as exc:
                self.status.set(error_text(exc))

    def controls(self):
        editable = not self.running
        for w in (self.add_folder, self.add_files, self.destination, self.output,
                  self.recurse_check, self.skip_check, self.tree_check, self.empty_choose):
            w.state(["!disabled"] if editable else ["disabled"])
        self.clear.state(["!disabled"] if self.inputs and editable else ["disabled"])
        self.selection_changed()
        self.begin.state(["!disabled"] if self.items and not self.running and not self.scanning else ["disabled"])
        if self.running:
            self.begin.pack_forget()
            self.cancel_button.pack(side="right", padx=(5, 0))
            self.pause_button.pack(side="right")
            self.pause_button.configure(text="Pause")
            update_label(self.pause_button)
            self.cancel_button.state(["!disabled"])
            self.pause_button.state(["!disabled"])
            self.progress.grid()
            self.file_progress.grid()
        else:
            self.pause_button.pack_forget()
            self.cancel_button.pack_forget()
            self.begin.pack(side="right", padx=(6, 0))
            self.progress.grid_remove()
            self.file_progress.grid_remove()

    def guard_changes(self, continuation):
        if not self.running:
            continuation()
            return
        if self.after_batch:
            return
        answer = unsaved_choice(
            self, "A batch is running. Stopping it keeps finished copies and leaves the remaining photos unsaved.",
            title="Batch in progress", save_label="Finish and close", discard_label="Stop batch and close")
        if answer == "discard":
            self.cancel()
            continuation()
        elif answer == "save":
            if self.running:
                self.after_batch = continuation
                if self.run.paused:
                    self.pause_resume()
            elif self.last_report and not (self.last_report.cancelled or self.last_report.failed):
                continuation()

    def shutdown(self):
        self.receipt_stop.set()
        self.scan_stop.set()
        self.scan_token += 1
        if self.run:
            self.run.cancel()
        for timer in (self.poll, self.row_job):
            if timer:
                self.after_cancel(timer)

# SPDX-License-Identifier: MPL-2.0
