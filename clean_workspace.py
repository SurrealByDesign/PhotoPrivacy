"""The image-first cleaning workspace and verified batch export actions."""

import hashlib
import subprocess
from dataclasses import replace
import tkinter as tk
from pathlib import Path
from threading import Lock
from tkinter import filedialog, ttk

from appearance import button_icon, icon, palette
from cropping import pixel_digest
from editing import BlurRect, Crop, Rectangle
from receipts import artifact_status
from control_labels import update_label
from editor_surface import EditorPreview
from export_settings import ExportSettings
from fields import PhotoError
from photos import SourceBinding, SOURCE_UNAVAILABLE, output_extension, render_photo, save_copy, source_note
from privacy_review import Receipt, file_signature, review_sections, source_report
from ui_common import confirm_discard, display_scale, tooltip, unsaved_choice
from ui_text import fit_text
from workspace_panels import PhotoCollection, ReviewPanel


TOOLS = {
    "rectangle": ("Rectangle", "Drag around the area to cover. Adjust the rectangle, then apply."),
    "brush": ("Brush", "Paint an opaque stroke or click for one dot."),
    "stamp": ("Stamp", "Click to cover a detail with a solid circle or rectangle."),
    "blur": ("Blur", "Cosmetic blur. Use solid coverage for sensitive text and identifying details."),
    "crop": ("Crop", "Drag around the area to keep. Apply the crop or cancel to return."),
}


class CleanTab(ttk.Frame):
    def __init__(self, parent, jobs):
        super().__init__(parent)
        self.jobs = jobs
        self.paths = []
        self.folder = None
        self.busy = self.loading = False
        self.preview_job = None
        self.decode_lock = Lock()
        self.selection_id = 0
        self.receipts = {}
        self.sources = {}
        self.checks = {}
        self.pending_checks = {}
        self.failed = {}
        self.notes = {}
        self.save_summary = ""
        self.report = self.review_digest = self.review_signature = None
        self.review_request = 0
        self.review_failure = self.review_error = ""
        self.status = tk.StringVar(self, "Open photos or drop them into the window.")
        self.view_status = tk.StringVar(self)
        self.review_text = tk.StringVar(self)
        self.folder_text = tk.StringVar(self, "Select a folder")
        self.count = tk.StringVar(self, "Photos")
        self.scale = display_scale(self)
        self.icon_buttons = {}
        self.photo_panel_open = False
        self._compact = self._narrow = self._short = self._compact_add = None
        self._progress = False
        self._arranging = False
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)
        self._commands()
        self.command_line = ttk.Separator(self)
        self.command_line.grid(row=1, column=0, sticky="ew")
        self.body = ttk.Frame(self, style="Panel.TFrame")
        self.body.grid(row=2, column=0, sticky="nsew")
        self.body.columnconfigure(2, weight=1)
        self.body.rowconfigure(0, weight=1)
        self._tool_rail()
        self.preview = EditorPreview(self.body, jobs, self.changed)
        self.preview.grid(row=0, column=2, sticky="nsew")
        self.collection = PhotoCollection(self.body, jobs, self.preview_selected,
                                          self.remove_photos, self.toggle_collection)
        self.list = self.collection.tree
        self.review_panel = ReviewPanel(self.body, self.reveal_folder)
        self.summary = self.review_panel.summary
        self.panel_separator = ttk.Separator(self.body, orient="vertical")
        self._empty_state()
        self._footer()
        self.bind("<Configure>", self._resize)
        self.winfo_toplevel().bind("<<AppearanceChanged>>", self.apply_theme, add="+")
        self.apply_theme()
        self.show_panels()
        self.controls()

    def button(self, parent, label, symbol, action, hint, style="Flat.TButton"):
        button = ttk.Button(parent, text=label, command=action, style=style, compound="left")
        self.icon_buttons[button] = symbol
        tooltip(button, hint)
        return button

    def _commands(self):
        self.commands = ttk.Frame(self, style="Panel.TFrame", padding=(10, 7))
        self.commands.grid(row=0, column=0, sticky="ew")
        self.edit_commands = ttk.Frame(self.commands, style="Panel.TFrame")
        self.edit_commands.pack(side="left")
        def action(label, symbol, fn, hint, side="left", style="Flat.TButton"):
            parent = self.edit_commands if side == "left" else self.commands
            btn = self.button(parent, label, symbol, fn, hint, style)
            btn.pack(side=side, padx=(2, 2))
            return btn
        def divide():
            ttk.Separator(self.edit_commands, orient="vertical").pack(side="left", fill="y", padx=6, pady=5)
        self.choose = action("Open photos…", "open", self.select_photos, "Open photos in a new editing session (Ctrl+O)")
        self.add = action("Add photos", "add", lambda: self.select_photos(append=True), "Add photos to this editing session")
        divide()
        self.rotate_left = action("Rotate left", "rotate-left", lambda: self.preview.rotate(False),
                                  "Rotate 90° counterclockwise")
        self.rotate_right = action("Rotate right", "rotate-right", lambda: self.preview.rotate(True),
                                   "Rotate 90° clockwise")
        divide()
        self.undo = action("Undo", "undo", lambda: self.preview.undo(), "Undo the last edit (Ctrl+Z)")
        self.redo = action("Redo", "redo", lambda: self.preview.redo(), "Redo (Ctrl+Y or Ctrl+Shift+Z)")
        self.reset_image = action("Reset image", "reset", self.reset_current, "Reset this photo and its editing history")
        self.save = action("Save clean copies", "save", self.save_batch,
                           self.save_hint, "right", "Primary.TButton")
        self.review = action("Review", "review", self.toggle_review,
                             "Review and save just the current photo, including its edits", "right")

    def save_hint(self):
        if self.busy:
            return "Saving and verifying copies…"
        if not self.paths:
            return "Open a photo to create a verified copy (Ctrl+O)."
        pending = self.preview.current_pending if self.preview.reviewing else self.preview.pending
        if pending:
            return "Apply or cancel any pending edits before saving."
        if not self.folder:
            return "Choose Destination first. No files will be written until you click Save."
        if self.preview.reviewing and self.review_digest is None:
            return self.review_error or "Wait for source inspection to finish."
        target = "the reviewed photo" if self.preview.reviewing else "all open photos"
        mode = "with synthetic test metadata" if self.output.options.synthetic else "without source metadata"
        naming = "Random filenames" if self.output.options.random_names else "Neutral sequential filenames"
        return (f"Export and verify {target} {mode} (Ctrl+S).\n"
                f"{self.output.options.output_format} · {naming}\n{self.folder}")

    def _tool_rail(self):
        self.rail = ttk.Frame(self.body, style="Panel.TFrame", padding=(6, 12))
        self.rail.grid(row=0, column=0, sticky="nsew")
        self.rail.columnconfigure(0, weight=1)
        self.rail.rowconfigure(8, weight=1)
        self.rail_label = ttk.Label(self.rail, text="Tools", style="Section.TLabel")
        self.rail_label.grid(row=0, column=0, sticky="w", padx=8, pady=(0, 9))
        self.tool_buttons = {}
        self.tool_rows = {}
        self.tool_dividers = []
        row = 1
        for key, (label, hint) in TOOLS.items():
            if key == "blur" or key == "crop":
                divider = ttk.Separator(self.rail)
                divider.grid(row=row, column=0, sticky="ew", padx=6, pady=6)
                self.tool_dividers.append(divider)
                row += 1
            button = self.button(self.rail, label, key, lambda name=key: self.preview.select_tool(name),
                                 hint, "Tool.TButton")
            button.grid(row=row, column=0, sticky="ew", pady=1)
            self.tool_buttons[key] = button
            self.tool_rows[key] = row
            row += 1
        self.photo_toggle = self.button(self.rail, "Photos", "photos", self.toggle_collection,
                                        "Show or hide this session’s photos")
        self.photo_toggle.configure(textvariable=self.count)
        self.photo_toggle.control_label = "Show or hide session photos"
        self.photo_toggle.grid(row=9, column=0, sticky="ew", pady=(6, 0))
        self.rail_separator = ttk.Separator(self.body, orient="vertical")
        self.rail_separator.grid(row=0, column=1, sticky="ns")

    def _empty_state(self):
        self.empty = tk.Frame(self.body, bd=0, highlightthickness=0)
        self.dropzone = tk.Canvas(self.empty, bd=0, highlightthickness=0, takefocus=False)
        self.dropzone.pack(expand=True, fill="both")
        self.empty_contents = tk.Frame(self.dropzone)
        self.empty_symbol = tk.Label(self.empty_contents, bd=0)
        self.empty_symbol.pack(pady=(0, 14))
        self.empty_title = tk.Label(self.empty_contents, text="Drop photos here", font=("Segoe UI Semibold", 21))
        self.empty_title.pack()
        self.empty_hint = tk.Label(self.empty_contents, text="JPEG, PNG and HEIC   ·   Processed on this device",
                                   font=("Segoe UI", 10))
        self.empty_hint.pack(pady=(7, 16))
        self.empty_open = ttk.Button(self.empty_contents, text="Open photos…", style="Primary.TButton",
                                     command=self.select_photos)
        self.empty_open.pack()
        self.empty_contents.place(relx=.5, rely=.5, anchor="center")
        self.dropzone.bind("<Configure>", self.draw_dropzone)

    def draw_dropzone(self, _event=None):
        canvas = self.dropzone
        w, h = canvas.winfo_width(), canvas.winfo_height()
        canvas.delete("boundary")
        if w < 360*self.scale or h < 240*self.scale:
            return
        zone_w = min(w - 40*self.scale, 610*self.scale)
        zone_h = min(h - 28*self.scale, 285*self.scale)
        if zone_h <= self.empty_contents.winfo_reqheight()+10:
            return
        x, y = (w-zone_w)/2, (h-zone_h)/2
        canvas.create_rectangle(x, y, w-x, h-y, outline=palette(self).border, dash=(4, 4), tags="boundary")
        canvas.tag_lower("boundary")

    def _footer(self):
        self.footer_line = ttk.Separator(self)
        self.footer_line.grid(row=3, column=0, sticky="ew")
        self.footer = ttk.Frame(self, style="Panel.TFrame", padding=(10, 5))
        self.footer.grid(row=4, column=0, sticky="ew")
        self.footer.columnconfigure(2, weight=1)
        self.destination = self.button(self.footer, "Destination…", "folder", self.choose_folder,
            lambda: str(self.folder) if self.folder else "Choose where verified copies will be saved")
        self.destination.grid(row=0, column=0, sticky="w")
        self.folder_label = ttk.Label(self.footer, textvariable=self.folder_text, style="Muted.Panel.TLabel")
        self.folder_label.grid(row=0, column=1, sticky="w", padx=(4, 12))
        tooltip(self.folder_label, lambda: str(self.folder) if self.folder else "Choose an output folder")
        self.feedback = ttk.Frame(self.footer, style="Panel.TFrame")
        self.feedback.grid(row=0, column=2, sticky="ew", padx=(5, 8))
        self.activity = ttk.Progressbar(self.feedback, mode="indeterminate", length=42)
        self.footer_text = tk.StringVar(self)
        self.full_feedback = ""
        self.feedback_label = ttk.Label(self.feedback, textvariable=self.footer_text, style="Panel.TLabel", width=1)
        self.feedback_label.pack(side="left", fill="x", expand=True)
        self.feedback_label.bind("<Configure>", self.fit_feedback)
        self.saved_folder = self.button(self.feedback, "Show in folder", "external", self.reveal_folder,
                                        self.feedback_hint, "Small.TButton")
        tooltip(self.feedback_label, self.feedback_hint)
        self.zoom = ttk.Frame(self.footer, style="Panel.TFrame")
        self.output = ExportSettings(self.footer, self.jobs, mode="clean", on_change=self.export_changed)
        self.output.grid(row=0, column=3, sticky="e", padx=(0, 8))
        self.zoom.grid(row=0, column=4, sticky="e")
        self.zoom_buttons = []
        for label, symbol, fn, hint in (
                ("Zoom out", "minus", lambda: self.preview.zoom_by(1/1.25), "Zoom out"),
                ("Zoom in", "plus", lambda: self.preview.zoom_by(1.25), "Zoom in around the center"),
                ("Fit", "fit", self.preview.fit, "Fit the image to the window (Ctrl+0)")):
            button = self.button(self.zoom, label, symbol, fn, hint)
            button.pack(side="left")
            self.zoom_buttons.append(button)
            if label == "Zoom out":
                ttk.Label(self.zoom, textvariable=self.preview.zoom_text, width=5, anchor="center",
                          style="Panel.TLabel").pack(side="left", padx=1)
        native = ttk.Button(self.zoom, text="100%", style="Flat.TButton", command=self.preview.native)
        native.pack(side="left")
        tooltip(native, "Inspect native image pixels (Ctrl+1)")
        self.zoom_buttons.append(native)

    def feedback_hint(self):
        if self.loading or self.busy or not self.preview.path:
            return self.full_feedback
        text = f"Original photograph\n{self.preview.path}"
        receipt = self.receipts.get(self.preview.path)
        if receipt:
            label = "Earlier export" if self.receipt_notice(self.preview.path) else "Verified at save"
            text += f"\n\n{label}\n{receipt.destination}"
        return text + "\n\n" + self.full_feedback

    def fit_feedback(self, _event=None):
        """Prefer complete dimensions on small windows and keep full details in the tooltip."""
        text = self.full_feedback
        available = self.feedback_label.winfo_width() - 6
        if text and available > 0:
            font = ttk.Style(self).lookup("Panel.TLabel", "font") or "TkDefaultFont"
            def fits(value):
                return self.tk.call("font", "measure", font, value) <= available
            if text.startswith("Verified at save · ") and not fits(" · ".join(text.split(" · ")[:2])):
                text = text.replace("Verified at save · ", "Saved · ", 1)
            if not fits(text) and text == self.view_status.get():
                text = text.rpartition("   ·   ")[2]
                if not fits(text) and self.preview.image:
                    text = f"{self.preview.image.width}×{self.preview.image.height}"
            if not fits(text):
                text = fit_text(self.feedback_label, text, available, middle=False)
        self.footer_text.set(text)

    def _resize(self, event):
        if event.widget is not self or self._arranging:
            return
        self._arranging = True
        try:
            width = event.width / self.scale
            compact = width < 1250
            narrow = width < 845
            short = event.height / self.scale < 500
            # Leave room for Review before the other buttons switch to icon-only mode.
            if self._compact_add != (width < 955):
                self._compact_add = width < 955
                self.add.configure(compound="none" if self._compact_add else "left")
            if (compact, narrow, short) != (self._compact, self._narrow, self._short):
                self._compact, self._narrow, self._short = compact, narrow, short
                for b in (self.rotate_left, self.rotate_right, self.undo, self.redo, self.reset_image):
                    b.configure(compound="none" if compact else "left")
                self.choose.configure(compound="none" if narrow else "left")
                for b in (self.choose, self.add, self.rotate_left, self.rotate_right, self.undo, self.redo,
                          self.reset_image, self.review):
                    b.configure(padding=(round((5 if narrow else 9)*self.scale), round(6*self.scale)))
                self.review.configure(compound="none" if narrow else "left")
                for i, (key, b) in enumerate(self.tool_buttons.items()):
                    b.configure(compound="none" if narrow or short else "left")
                    b.grid_configure(row=i//2+1 if short else self.tool_rows[key], column=i%2 if short else 0)
                self.photo_toggle.configure(compound="none" if narrow or short else "left")
                self.zoom_buttons[2].configure(compound="none" if narrow else "left")
                for button in self.zoom_buttons:
                    button.configure(padding=(round((4 if narrow else 9)*self.scale), round(6*self.scale)))
                self.destination.configure(compound="none" if narrow and self.folder else "left")
                self.saved_folder.configure(compound="none" if width < 1000 else "left")
                self.photo_toggle.grid_configure(columnspan=2 if short else 1)
                self.rail_label.configure(text="Tools")
                if short or narrow:
                    self.rail_label.grid_remove()
                else:
                    self.rail_label.grid()
                for divider in self.tool_dividers:
                    if short:
                        divider.grid_remove()
                    else:
                        divider.grid()
                self.rail.columnconfigure(1, weight=1 if short else 0)
                self.rail.configure(padding=(4, 4) if short else (6, 12))
                if narrow:
                    self.folder_label.grid_remove()
                else:
                    self.folder_label.grid()
                self.show_panels()
            panel_width = min(round(284*self.scale), max(round(196*self.scale), event.width//3))
            self.body.columnconfigure(4, minsize=panel_width if self.preview.reviewing else
                                      (min(panel_width, round(238*self.scale)) if self.photo_panel_open and self.paths else 0))
        finally:
            self._arranging = False

    def show_panels(self):
        reviewing = self.preview.reviewing
        for widget in (self.commands, self.command_line, self.footer, self.footer_line):
            if self.paths:
                widget.grid()
            else:
                widget.grid_remove()
        if reviewing:
            self.edit_commands.pack_forget()
            self.review.pack_forget()
            self.review.pack(side="left", padx=2)
        elif not self.edit_commands.winfo_manager():
            self.review.pack_forget()
            self.edit_commands.pack(side="left", before=self.save)
            self.review.pack(side="right", padx=2)
        for active, widget, column in ((bool(self.paths) and not reviewing, self.rail, 0),
                (bool(self.paths) and not reviewing, self.rail_separator, 1), (bool(self.paths), self.preview, 2),
                (bool(self.paths) and (reviewing or self.photo_panel_open), self.panel_separator, 3),
                (reviewing, self.review_panel, 4), (bool(self.paths) and self.photo_panel_open and not reviewing, self.collection, 4)):
            if active:
                widget.grid(row=0, column=column, sticky="nsew")
            else:
                widget.grid_remove()
        rail_width = 92 if self._short else (48 if self._narrow else 124)
        self.body.columnconfigure(0, minsize=round(rail_width*self.scale)
                                  if self.paths and not reviewing else 0)
        panel_width = min(round(284*self.scale), max(round(196*self.scale), self.winfo_width()//3))
        self.body.columnconfigure(4, minsize=panel_width if reviewing else
                                  (min(panel_width, round(238*self.scale)) if self.photo_panel_open and self.paths else 0))
        if self.paths:
            self.empty.grid_remove()
            self.zoom.grid()
        else:
            self.empty.grid(row=0, column=0, columnspan=5, sticky="nsew")
            self.zoom.grid_remove()
        if self.photo_panel_open:
            self.collection.schedule()

    def toggle_collection(self):
        self.photo_panel_open = not self.photo_panel_open
        root = self.winfo_toplevel()
        if hasattr(root, "set_preference"):
            root.set_preference("photos_expanded", self.photo_panel_open)
        self.show_panels()

    def apply_theme(self, _event=None):
        c = palette(self)
        for btn, name in self.icon_buttons.items():
            color = c.accent_text if btn is self.save else c.text
            btn.configure(image=button_icon(self, name, color, 17))
        self.zoom_buttons[0].configure(compound="none")
        self.zoom_buttons[1].configure(compound="none")
        self.empty.configure(background=c.bg)
        self.dropzone.configure(background=c.panel)
        self.empty_contents.configure(background=c.panel)
        self.empty_symbol.configure(background=c.panel, image=icon(self, "image", c.accent, 52))
        self.empty_title.configure(foreground=c.text, background=c.panel)
        self.empty_hint.configure(foreground=c.muted, background=c.panel)
        self.collection.apply_theme()
        self.review_panel.apply_theme()
        self.draw_dropzone()
        self.controls()

    def controls(self):
        if not hasattr(self, "feedback"):
            return
        p = self.preview
        p.busy = self.busy
        p.controls()
        loaded = p.source is not None and p.image is not None
        editable = loaded and not self.busy and not p.reviewing and not p.expanded.get()
        c = palette(self)
        for name, btn in self.tool_buttons.items():
            active = p.tool == name
            btn.configure(style="Active.Tool.TButton" if active else "Tool.TButton",
                          image=button_icon(self, name, c.accent if active else c.text, 18))
            btn.state(["!disabled"] if editable and not p.editing else ["disabled"])
        actions = [(self.choose, not self.busy), (self.add, not self.busy),
                   (self.output, not self.busy),
                   (self.collection.remove, self.list.selection() and not self.busy),
                   (self.photo_toggle, self.paths and not self.busy),
                   (self.destination, not self.busy),
                   (self.review, loaded and not self.busy and not p.current_pending),
                   (self.rotate_left, editable and not p.current_pending), (self.rotate_right, editable and not p.current_pending),
                   (self.undo, editable and p.can_undo and not p.current_pending), (self.redo, editable and p.can_redo and not p.current_pending),
                   (self.reset_image, p.source is not None and not self.busy and not p.reviewing and (p.can_undo or p.can_redo or p.editing)),
                   (self.save, self.paths and not self.busy and
                    (not p.reviewing or self.review_digest is not None) and
                    not (p.current_pending if p.reviewing else p.pending))]
        actions.extend((btn, loaded and not p.expanded.get()) for btn in self.zoom_buttons)
        for widget, enabled in actions:
            widget.state(["!disabled"] if enabled else ["disabled"])
        kind = "synthetic" if self.output.options.synthetic else "clean"
        count = len(self.paths)
        label = f"Save {count} {kind} copies" if count > 1 else f"Save {kind} copy"
        self.save.configure(text="Choose destination…" if not self.folder else
                            "Save reviewed copy" if p.reviewing else label)
        self.review.configure(text="Back to editing" if p.reviewing else "Review selected" if count > 1 else "Review",
                              image=button_icon(self, "back" if p.reviewing else "review", c.text, 17))
        update_label(self.save)
        update_label(self.review)
        self.view_status.set(f"{p.path.name}   ·   {p.image.width:,} × {p.image.height:,} px"
                             + (f"   ·   {self.notes[p.path]}" if self.notes.get(p.path) else "")
                             if p.path and p.image else "")
        status = self.status.get()
        receipt = self.receipts.get(p.path)
        notice = self.receipt_notice(p.path)
        if self.busy or self.loading or status.startswith(("Finish", "Could not", "Source changed", "Source unavailable")):
            footer = status
        elif p.path and p.image is None:
            footer = p.message
        elif p.path in self.failed:
            footer = self.failed[p.path]
        elif notice:
            footer = notice
        elif receipt:
            footer = self.crop_state(p.path).replace("Verified ·", "Verified at save ·", 1)
            if self.save_summary:
                footer += " · " + self.save_summary
        else:
            footer = self.view_status.get()
        self.full_feedback = footer
        self.fit_feedback()
        if receipt and not notice and not p.reviewing and not self.busy and not self.loading and p.image:
            self.saved_folder.configure(compound="none" if self.winfo_width() < 1000*self.scale else "left")
            self.saved_folder.pack(side="right", padx=(4, 0))
        else:
            self.saved_folder.pack_forget()
        progress = self.busy or self.loading
        if progress != self._progress:
            self._progress = progress
            if progress:
                self.activity.pack(side="left", before=self.feedback_label, padx=(0, 6))
                self.activity.start(20)
            else:
                self.activity.stop()
                self.activity.pack_forget()

    def operations(self, path):
        history = self.preview.histories.get(path)
        return history.operations if history is not None else ()

    def receipt_notice(self, path):
        """One eligibility decision for the footer, review, reveal and collection."""
        saved = self.receipts.get(path)
        if saved is None:
            return ""
        if path in self.failed:
            return "Last export failed"
        if saved.destination.parent != self.folder:
            return "Earlier export · destination changed"
        if ((path == self.preview.path and self.preview.current_pending)
                or path in self.preview.areas or saved.operations != self.operations(path)):
            return "Unsaved edits · earlier export"
        if saved.settings != self.output.options:
            return "Earlier export · settings changed"
        if self.preview.reviewing and path == self.preview.path:
            if self.review_digest is None:
                return "Checking source…"
            if (saved.digest != self.review_digest or saved.source_signature != self.review_signature
                    or saved.size != self.preview.image.size):
                return "Earlier export · source changed"
        return {"verified": "", "changed": "Saved file changed · check before sharing",
                "missing": "Saved file missing or moved", "inaccessible": "Cannot access saved file",
                "source": "Earlier export · source changed",
                "earlier": "Earlier export · select to check", "checking": "Checking saved file…"}[self.checks.get(path, "checking")]

    def refresh_receipt(self, *, reveal=False, background=False):
        path = self.preview.path
        saved = self.receipts.get(path)
        if (not saved or self.busy or self.loading or path in self.failed
                or saved.destination.parent != self.folder or saved.settings != self.output.options
                or saved.operations != self.operations(path) or self.preview.current_pending):
            return
        if background and (path in self.pending_checks or self.checks.get(path) == "source"):
            return
        token = object()
        self.pending_checks[path] = token
        selection = self.selection_id

        def display(state):
            self.checks[path] = state
            result = self.crop_state(path)
            self.set_result(path, result)
            if self.preview.path == path and not self.loading and not self.busy:
                self.status.set(result)
                self.render_review()
                self.controls()

        def check():
            if file_signature(path) != saved.source_signature:
                return "source"
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").digest() != saved.metrics["source_hash"]:
                    return "source"
            return artifact_status(saved.destination, saved.metrics["sha256"])

        def done(state):
            if self.pending_checks.get(path) is not token or self.receipts.get(path) is not saved:
                return
            del self.pending_checks[path]
            if state != self.checks.get(path):
                display(state)
            if (reveal and state == "verified" and selection == self.selection_id and not self.busy
                    and not self.receipt_notice(path)):
                try:
                    subprocess.Popen(["explorer.exe", "/select,", str(saved.destination)])
                except OSError:
                    self.status.set("Could not show the verified file.")
                    self.controls()

        if not background:
            display("checking")
        self.jobs.run(check, done, lambda _: done("inaccessible"))

    def crop_state(self, path):
        if path in self.preview.drafts:
            return "Pending edit"
        ops = self.operations(path)
        saved = self.receipts.get(path)
        if path in self.failed:
            return self.failed[path]
        if saved:
            notice = self.receipt_notice(path)
            if notice:
                return notice
            text = f"Verified · {saved.destination.name}"
            if saved.settings.synthetic:
                text += " · Synthetic metadata"
            if saved.metrics.get("mode") == "JPEG lossy":
                text += " · JPEG (lossy)"
            if saved.metrics.get("edge_warning"):
                text += " · Visible compression at redaction edges"
            return text
        if len(ops) == 1:
            return "1 edit"
        if getattr(path, "memory", False):
            return "Clipboard pixels only · Original file metadata unavailable"
        return f"{len(ops)} edits" if ops else "Ready"

    def changed(self):
        if not hasattr(self, "feedback"):
            return
        path = self.preview.path
        history = self.preview.histories.get(path)
        if history and self.preview.source is not None and path in self.sources:
            self.visuals.record(path, self.sources[path], history.snapshot(), self.preview.current_pending)
        if path in self.paths and self.list.exists(str(self.paths.index(path))):
            self.set_result(path, self.crop_state(path))
        if not self.busy and not self.preview.reviewing:
            self.save_summary = ""
            if self.preview.pending:
                self.status.set("Finish or cancel the current edit before saving.")
            else:
                self.status.set("Mouse wheel to zoom · Middle-drag or Space-drag to pan")
                self.refresh_receipt()
        self.controls()

    def set_result(self, path, result):
        self.collection.set_result(path, result)

    def select_photos(self, *, append=False):
        names = filedialog.askopenfilenames(parent=self, title="Add photos" if append else "Open photos",
            filetypes=[("Photos", "*.jpg *.jpeg *.png *.heic *.heif"), ("All files", "*.*")])
        if names:
            self.open_paths(names, append=append)

    @property
    def visuals(self):
        return self._root().visuals

    def editor_path(self, path):
        # A second name for the same file must select its existing undo branch.
        if path in self.sources or path in self.visuals.parked:
            return path
        if getattr(path, "memory", False):
            for other in (*self.paths, *self.visuals.parked):
                if getattr(other, "memory", False) and other.data == path.data:
                    return other
            return path
        if self.sources or self.visuals.parked:
            try:
                st = path.stat()
            except OSError:
                return path
            if st.st_ino:
                for other, binding in self.sources.items():
                    if binding.identity == (st.st_dev, st.st_ino):
                        return other
                for other, (binding, _, _) in self.visuals.parked.items():
                    if binding.identity == (st.st_dev, st.st_ino):
                        return other
        return path

    def open_paths(self, names, *, append=False):
        if self.busy:
            return
        names = [self.editor_path(p if getattr(p, "memory", False) else Path(p).resolve()) for p in names]
        if len(names) > 1:
            distinct = {}
            for path in names:
                key = path
                if not getattr(path, "memory", False):
                    try:
                        st = path.stat()
                        if st.st_ino:
                            key = (st.st_dev, st.st_ino)
                    except OSError:
                        pass
                distinct.setdefault(key, path)
            names = list(distinct.values())
        discarded = set()
        if not names:
            return
        paths = list(dict.fromkeys((self.paths if append else []) + names))
        def open_new():
            if self.preview.reviewing:
                self.leave_review()
            preference = getattr(self.winfo_toplevel(), "preferences", {}).get("photos_expanded", True)
            if not append or len(self.paths) < 2:
                self.photo_panel_open = len(paths) > 1 and preference
            self.replace_paths(paths, names[0], discarded)
        lost = [p for p in self.paths if p not in paths and
                (self.operations(p) or self.dirty(p))]
        if not lost:
            open_new()
            return
        # Keep the selection and history intact even if the replacement cannot decode.
        def preflight():
            self.busy = True
            self.status.set("Checking replacement photos…")
            self.controls()
            def check_input():
                for candidate in names:
                    try:
                        render_photo(candidate).close()
                        return True
                    except (PhotoError, OSError):
                        continue
                return False
            def ready(ok):
                self.busy = False
                if ok:
                    open_new()
                else:
                    self.status.set("Could not open the new photos. Your edits are still here.")
                    self.controls()
            self.jobs.run(check_input, ready, lambda _: ready(False))
        self.guard_changes(preflight, lost, "Opening new photos will replace unsaved work. Discarding edits can reveal covered details.", discarded=discarded)

    def replace_paths(self, paths, selected, discarded=()):
        for path in self.sources.keys() - set(paths):
            binding = self.sources[path]
            history = self.preview.histories.get(path)
            if path in discarded:
                self.visuals.record(path, binding, None, False)
            elif history and (history.can_undo or path in self.preview.areas):
                # Opening a new collection after saving is not a reset.
                self.visuals.parked[path] = (binding, history.copy_for_reopen(), self.preview.areas.get(path))
        for path in paths:
            if path in self.visuals.parked:
                binding, history, area = self.visuals.parked.pop(path)
                self.sources[path] = binding
                self.preview.histories[path] = history
                if area:
                    self.preview.areas[path] = area
        self.selection_id += 1
        if self.preview_job:
            self.preview_job.cancel()
        self.paths = paths
        self.preview.retain(self.paths)
        self.save_summary = ""
        for mapping in (self.receipts, self.pending_checks, self.failed, self.checks, self.sources, self.notes):
            for path in mapping.keys() - set(paths):
                del mapping[path]
        added = []
        for path in paths:
            if path not in self.sources:
                self.sources[path] = SourceBinding()
                if path != selected:
                    added.append((path, self.sources[path]))
        # Pin even unvisited items. Reads from the thumbnail, the selected
        # preview and Save all share the same write-once binding.
        def pin_inactive():
            for path, binding in added:
                try:
                    binding.pin(path)
                except (PhotoError, OSError):
                    continue  # A later decode or save reports the per-item error.
        if added:
            self.jobs.run(pin_inactive, lambda _: None, lambda _: None)
        self.collection.set_paths(paths, self.crop_state, lambda path: self.preview.histories[path].snapshot(),
                                  self.operations, selected, self.sources)
        self.count.set(f"Photos  {len(self.paths)}")
        if not paths:
            self.loading = self.photo_panel_open = False
            self.preview.set_file(None)
            self.status.set("Open photos or drop them into the window.")
        self.show_panels()
        self.controls()

    def remove_photos(self):
        selection = sorted(map(int, self.list.selection()))
        if self.busy or not selection:
            return
        remove = {self.paths[i] for i in selection}
        paths = [p for p in self.paths if p not in remove]
        selected = paths[min(selection[0], len(paths)-1)] if paths else None
        if self.preview.path in paths:
            selected = self.preview.path
        discarded = set()
        def remove_selected():
            # A saved plan normally stays available for a same-session reopen.
            # If the source was replaced, allow deliberately releasing its pin.
            blocked = {p for p in remove - discarded if self.operations(p) and self.checks.get(p) == "source"}
            if blocked:
                if not confirm_discard(self, "Forget visual edits?",
                        "Forget the edits for the unavailable original? Covered details may be visible if you reopen it.",
                        "Forget edits"):
                    return
                discarded.update(blocked)
            if len(paths) <= 1:
                self.photo_panel_open = False
            self.replace_paths(paths, selected, discarded)
        self.guard_changes(remove_selected, remove, "Remove the selected photos? Discarding edits can reveal covered details.", discarded=discarded)

    def preview_selected(self, _event=None):
        sel = self.list.selection()
        if not sel:
            return
        row = self.list.focus() if self.list.focus() in sel else sel[0]
        path = self.paths[int(row)]
        self.save_summary = ""
        self.review_failure = ""
        if path in self.receipts:
            self.checks[path] = "checking"
            self.set_result(path, self.crop_state(path))
        self.selection_id += 1
        generation = self.selection_id
        if self.preview.reviewing:
            self.leave_review()
        if self.preview_job:
            self.preview_job.cancel()
        self.loading = True
        self.output.set_source(path)
        binding = self.sources[path]
        self.preview.set_file(path, binding=binding)
        prepare = self.preview.prepare_load(path)
        self.status.set(f"Opening {path.name}…")
        self.controls()
        def ready(photo, error=""):
            if generation != self.selection_id:
                return
            self.loading = False
            if photo is None:
                self.preview.loaded(None, error)
            else:
                self.preview.loaded_prepared(photo)
            if photo is not None and photo.image is None:
                error = f"{self.preview.message} Use Reset image to start again from this file."
                self.preview.message = error
                self.preview.draw()
            if error:
                self.pending_checks.pop(path, None)
                self.checks[path] = "source"
                self.set_result(path, error)
            else:
                if self.failed.get(path, "").startswith("Skipped · Source"):
                    # A successful read after restoration unlocks the original edits.
                    self.failed.pop(path)
                self.set_result(path, self.crop_state(path))
            self.status.set(error or self.list.set(row, "Result"))
            if not error:
                self.refresh_receipt()
            self.controls()
        def decode_selected():
            # Rapid batch switching should require at most one source decode at a time.
            with self.decode_lock:
                if generation == self.selection_id:
                    image = render_photo(path, binding=binding)
                    self.notes[path] = source_note(path, binding=binding)
                    return prepare(image)
        self.preview_job = self.jobs.run(decode_selected, ready, lambda msg: ready(None, msg))

    def choose_folder(self):
        folder = filedialog.askdirectory(parent=self, title="Destination for clean copies", mustexist=True)
        if folder:
            self.folder = Path(folder).resolve()
            self.destination.configure(compound="none" if self._narrow else "left")
            label = self.folder.name or self.folder.anchor
            self.folder_text.set(fit_text(self.folder_label, label, round(140*self.scale)))
            self.export_changed()

    def reveal_folder(self):
        self.refresh_receipt(reveal=True)

    def state_key(self):
        return tuple((path, self.operations(path), self.preview.drafts.get(path)) for path in self.paths)

    def dirty(self, path):
        ops = self.operations(path)
        saved = self.receipts.get(path)
        draft = self.preview.areas.get(path)
        if draft and draft.box and not (draft.tool == "crop" and ops and ops[-1] == Crop(draft.box)):
            return True
        history = self.preview.histories.get(path)
        if not history:
            return False
        if saved and saved.operations == ops and self.checks.get(path) not in ("missing", "changed", "inaccessible"):
            return False
        return bool(ops or history.can_redo)

    def guard_changes(self, continuation, paths=None, message="Close PhotoPrivacy with unsaved photo edits?",
                      *, checked=False, discarded=None):
        if self.busy:
            return
        candidates = [p for p in self.paths if paths is None or p in paths]
        protected = {p: self.receipts[p] for p in candidates if p in self.receipts and
                     self.operations(p) and not self.dirty(p)}
        if protected and not checked:
            self.busy = True
            self.status.set("Checking saved copies…")
            self.controls()
            for path in protected:
                self.pending_checks.pop(path, None)
            def check():
                return {p: artifact_status(r.destination, r.metrics["sha256"]) for p, r in protected.items()}
            def ready(results):
                self.busy = False
                self.checks.update(results)
                for path in protected:
                    self.set_result(path, self.crop_state(path))
                self.status.set(self.crop_state(self.preview.path))
                self.render_review()
                self.controls()
                self.guard_changes(continuation, candidates, message, checked=True, discarded=discarded)
            self.jobs.run(check, ready, lambda _: ready(dict.fromkeys(protected, "inaccessible")))
            return
        dirty = [p for p in candidates if self.dirty(p)]
        if not dirty:
            continuation()
            return
        kind = "synthetic metadata" if self.output.options.synthetic else "no source metadata"
        target = "this photo" if len(dirty) == 1 else f"these {len(dirty)} photos"
        choice = unsaved_choice(self, f"{message}\n\nSave {target} with pending selections and "
            f"{kind}. Copies do not include undo history.",
            save_label="Save a copy" if len(dirty) == 1 else f"Save {len(dirty)} copies")
        if choice == "discard":
            if discarded is not None:
                discarded.update(dirty)
            continuation()
        elif choice == "save":
            if not self.folder:
                self.choose_folder()
            if self.folder:
                self.save_batch(dirty, continuation)

    def reset_current(self):
        path = self.preview.path
        def reset():
            if path == self.preview.path:
                self.preview.reset_image()
        if self.dirty(path):
            self.guard_changes(reset, [path], "Reset to the original in every workspace? Covered details will be visible again. This clears undo history.")
        else:
            def confirm_reset():
                if self.dirty(path) or confirm_discard(
                        self, "Reset this image?", "Restore the original in every workspace? Covered details will be visible again. This clears undo history.", "Reset image"):
                    reset()
            self.guard_changes(confirm_reset, [path], "Reset to the original in every workspace? Covered details will be visible again. This clears undo history.")

    def toggle_review(self):
        if self.preview.reviewing:
            self.leave_review()
            return
        if self.preview.image is None or self.preview.current_pending or self.busy:
            return
        self.report = self.review_signature = None
        self.review_error = self.review_failure = ""
        self.preview.set_review(True)
        self.refresh_receipt()
        reviewed_image = self.preview.image
        self.review_digest = None
        self.show_panels()
        self.render_review()
        self.review_request += 1
        number = self.review_request
        path = self.preview.path
        binding = self.sources[path]
        def inspect():
            digest = pixel_digest(reviewed_image)
            with binding.read(path):
                signature = file_signature(path)
                try:
                    report, error = source_report(path), ""
                except (PhotoError, OSError) as exc:
                    report, error = None, str(exc)
                if signature != file_signature(path):
                    raise PhotoError("Source changed during inspection. Reopen the photo.")
            return digest, signature, report, error
        def ready(result):
            if number == self.review_request and self.preview.reviewing:
                self.review_digest, self.review_signature, self.report, self.review_error = result
                if self.review_digest is None:
                    self.review_failure = self.review_error
                    self.status.set(self.review_error)
                if path in self.receipts:
                    self.set_result(path, self.crop_state(path))
                self.render_review()
                self.controls()
        self.jobs.run(inspect, ready, lambda msg: ready((None, None, None, msg)))
        self.status.set("Review the full-resolution output. Zoom and pan to inspect small details.")
        self.controls()

    def render_review(self):
        p = self.preview
        if not p.reviewing or p.image is None:
            return
        ops = self.operations(p.path)
        receipt = self.receipts.get(p.path)
        notice = self.receipt_notice(p.path)
        if notice or self.busy or self.review_failure:
            receipt = None
        options = self.output.options
        try:
            jpeg = output_extension(options.output_format, p.path).lower() in (".jpg", ".jpeg")
        except (PhotoError, OSError):
            jpeg = p.path.suffix.lower() in (".jpg", ".jpeg", ".heic", ".heif")
        sections = review_sections(self.report, p.image.size, ops, receipt, self.review_error, self.review_failure,
                                   jpeg=jpeg, synthetic=options.synthetic)
        self.review_text.set("\n".join(key+"\n"+value for key, value in sections))
        self.review_panel.show(sections, receipt, report=self.report,
                               failure=self.review_failure, running=self.busy, jpeg=jpeg, synthetic=options.synthetic,
                               notice=notice or self.notes.get(p.path, ""))

    def export_changed(self):
        self.save_summary = ""
        self.review_failure = self.review_error if self.preview.reviewing and self.review_digest is None else ""
        self.failed.clear()
        for path in self.paths:
            if path in self.receipts:
                self.checks[path] = "checking" if path == self.preview.path else "earlier"
            self.set_result(path, self.crop_state(path))
        self.status.set("Export settings updated.")
        self.refresh_receipt()
        self.render_review()
        self.controls()

    def leave_review(self):
        self.review_request += 1
        self.preview.set_review(False)
        self.show_panels()
        self.report = self.review_digest = self.review_signature = None
        self.status.set("Mouse wheel to zoom · Middle-drag or Space-drag to pan")
        self.controls()

    def save_batch(self, requested=None, continuation=None):
        p = self.preview
        if self.busy or not self.paths:
            return
        if not self.folder:
            self.choose_folder()
            return
        if requested is None and ((p.current_pending if p.reviewing else p.pending)
                                  or (p.reviewing and self.review_digest is None)):
            return
        self.busy = True
        self.save_summary = ""
        self.controls()
        reviewed = p.reviewing and requested is None
        paths = requested or ([p.path] if reviewed else list(self.paths))
        selection = self.selection_id
        shown_path = p.path
        shown_size = p.image.size if p.image is not None else None
        shown_image = p.image
        reviewed_digest = self.review_digest if reviewed else None
        reviewed_signature = self.review_signature if reviewed else None
        self.review_failure = ""
        folder = self.folder
        plans = p.snapshots()
        sources = {path: self.sources[path] for path in paths}
        frozen_areas = {path for path, area in p.areas.items() if area.box}
        session = self.visuals
        versions = {path: session.current(path, binding.identity) for path, binding in sources.items()}
        if requested:
            # Include pending rectangles/crops in a frozen plan without mutating the
            # editor. A canceled or failed write must leave the draft and undo cursor intact.
            for path in paths:
                draft = p.areas.get(path)
                if not draft:
                    continue
                if path == shown_path:
                    shown_image = None
                if draft.box:
                    plan = p.histories[path].snapshot()
                    operations = plan.operations
                    if draft.tool == "crop":
                        if operations and isinstance(operations[-1], Crop):
                            operations = operations[:-1]
                        op = Crop(draft.box)
                    elif draft.tool == "blur":
                        op = BlurRect(draft.box, draft.strength)
                    else:
                        op = Rectangle(draft.box, draft.color)
                    plans[path] = replace(plan, operations=operations + (op,))
        options = self.output.options
        self.status.set("Saving and verifying the output…")
        self.controls()
        self.render_review()
        for path in paths:
            self.pending_checks.pop(path, None)
            self.set_result(path, "Queued")

        def update(item):
            path, result, receipt = item
            if receipt:
                self.receipts[path] = receipt
                self.checks[path] = "verified"
                self.failed.pop(path, None)
                result = self.crop_state(path)
            else:
                self.failed[path] = result
                if reviewed and self.preview.path == path:
                    self.review_failure = result.removeprefix("Skipped · ")
            self.set_result(path, result)
            self.render_review()

        def work():
            digest_expected = reviewed_digest or (pixel_digest(shown_image) if shown_image is not None else None)
            count = 0
            last = ""
            # A user can start Save all before every background read has run.
            # Freeze all remaining identities before publishing the first file.
            unavailable = set()
            for path, binding in sources.items():
                try:
                    binding.pin(path)
                except (PhotoError, OSError):
                    unavailable.add(path)
            for index, path in enumerate(paths, 1):
                if len(paths) > 1:
                    self.jobs.events.put((self.progress_message, f"Saving and verifying {index} of {len(paths)}…"))
                receipt = None
                try:
                    if path in unavailable:
                        raise PhotoError(SOURCE_UNAVAILABLE)
                    binding = sources[path]
                    image = render_photo(path, binding=binding)
                    signature = file_signature(path)
                    source_hash = binding.digest
                    plan = plans.get(path)
                    revision = versions[path]
                    if revision.digest and revision.digest != source_hash:
                        raise PhotoError("Source changed. Restore the original file to use these edits.")
                    if revision.pending and not (requested and path in frozen_areas):
                        raise PhotoError("Finish or cancel the pending visual edit before saving.")
                    if not revision.pending and (plan.operations if plan else ()) != (
                            revision.plan.operations if revision.plan else ()):
                        raise PhotoError("Visual edits changed. Review this photo again.")
                    if plan:
                        image = plan.compose(image)
                    digest = pixel_digest(image)
                    if (file_signature(path) != signature or
                            (path == shown_path and digest_expected is not None and
                             (image.size != shown_size or digest != digest_expected)) or
                            (reviewed_signature is not None and signature != reviewed_signature)):
                        raise PhotoError("Source changed. Reopen the photo and review it again.")
                    jpeg = output_extension(options.output_format, path).lower() in (".jpg", ".jpeg")
                    mask = plan.redaction_mask() if jpeg and plan and plan.operations else None
                    fields = options.fields_for(index-1)
                    metrics = {"source_hash": source_hash,
                               "operation": "synthetic" if options.synthetic else "clean"}
                    dest = save_copy(image, fields, folder, source_path=path, source_binding=binding, native_exif=True,
                                     redaction_mask=mask, verify_report=metrics.update,
                                     publication=session.publication(path, binding, revision),
                                     **options.file_kwargs())
                    if artifact_status(dest.resolve(), metrics["sha256"]) != "verified":
                        raise PhotoError("The published copy changed or is no longer available.")
                    receipt = Receipt(dest.resolve(), image.size, digest, plan.operations if plan else (),
                                      signature, options, metrics)
                    last = f"Verified · {dest.name}"
                    if options.synthetic:
                        last += " · Synthetic metadata"
                    if jpeg:
                        last += " · JPEG (lossy)"
                        if metrics.get("edge_warning"):
                            last += " · Visible compression at redaction edges"
                    count += 1
                except (PhotoError, OSError) as exc:
                    last = f"Skipped · {exc}"
                self.jobs.events.put((update, (path, last, receipt)))
            return last if len(paths) == 1 else f"{count} of {len(paths)} verified at save · {folder.name}"

        def finish(message):
            self.busy = False
            if selection == self.selection_id:
                self.save_summary = message if len(paths) > 1 else ""
                self.status.set(message)
            else:
                self.status.set(self.crop_state(p.path))
                self.refresh_receipt()
            self.render_review()
            self.controls()
            if continuation:
                blocked = next((path for path in paths if path in self.failed), None)
                if blocked is None:
                    continuation()
                elif self.failed[blocked].startswith("Skipped · Source"):
                    # A guarded Close can originate in another workspace.
                    # Keep the session and reveal the affected photo in Clean.
                    self.master.select(self)
                    if p.path != blocked:
                        row = str(self.paths.index(blocked))
                        self.list.focus(row)
                        self.list.selection_set(row)
                        self.list.see(row)
        def failed(message):
            for path in paths:
                if self.list.set(str(self.paths.index(path)), "Result") == "Queued":
                    update((path, f"Skipped · {message}", None))
            finish(f"Skipped · {message}")
        self.jobs.run(work, finish, failed)

    def progress_message(self, message):
        self.status.set(message)
        self.controls()
# SPDX-License-Identifier: MPL-2.0
