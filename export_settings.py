"""Shared, session-only output settings for the three PhotoPrivacy workspaces."""

from datetime import date
from functools import partial
from pathlib import Path
import tkinter as tk
from tkinter import ttk

from appearance import scale, tint_titlebar
from fields import PhotoError
from location_picker import LocationSearch
from places import get_place
from synthetic_profiles import (COUNTRY, DATE, FORMATS, GROUPS, LOCATION, PLACE, REGION, SCOPES,
                                WORLD, ExportOptions, ProfileSpec, scope_suggestions)
from ui_common import tooltip
from control_labels import update_label


class ExportSettings(ttk.Button):
    """Opens an editable draft. Only Apply replaces the worker-safe options."""

    def __init__(self, parent, jobs, *, mode="clean", on_change=None):
        super().__init__(parent, name="export_settings", style="Small.TButton", command=self.open_dialog)
        self.jobs, self.mode, self.on_change = jobs, mode, on_change
        self.options = ExportOptions()
        self.source = self.dialog = None
        self._label()
        tooltip(self, lambda: "Output settings · " + self.summary)

    @property
    def summary(self):
        options = self.options
        parts = [options.output_format]
        if self.mode != "edit":
            parts += ["Random filenames" if options.random_names else "Sequential filenames",
                      "Synthetic metadata" if options.synthetic else "Remove source metadata"]
        return " · ".join(parts)

    def _label(self):
        name = self.options.output_format
        self.configure(text="Output · " + ("Match" if name == FORMATS[-1] else name))
        update_label(self)

    def set_options(self, options):
        self.options = options
        self._label()
        if self.on_change is not None:
            self.on_change()

    def set_source(self, path):
        self.source = path if getattr(path, "memory", False) else Path(path) if path else None

    def open_dialog(self):
        if self.dialog is not None and self.dialog.winfo_exists():
            self.dialog.lift()
        else:
            self.dialog = _SettingsDialog(self)
        return self.dialog


class _SettingsDialog(tk.Toplevel):
    def __init__(self, button):
        from metadata_workspace import ScrollingPanel
        from photos import is_heic_file, output_extension

        owner = button.winfo_toplevel()
        super().__init__(owner, name="output_settings")
        self.withdraw()
        self.title("Output settings")
        self.transient(owner)
        self.button, self.mode, self.jobs = button, button.mode, button.jobs
        initial = button.options
        self.preview = initial.preview
        self.timer = self.layout_timer = None
        self.generation = 0
        self.wide = False
        self.example_key = None
        self.source_extension = None
        if button.source:
            try:
                self.source_extension = output_extension(FORMATS[-1], button.source)
            except (OSError, ValueError):
                pass
        self.source_heic = bool(button.source) and is_heic_file(button.source)
        self.source_jpeg = (self.source_extension or "").lower() in (".jpg", ".jpeg")
        self.format = tk.StringVar(self, initial.output_format)
        self.quality = tk.StringVar(self, str(initial.quality))
        self.slider_value = tk.DoubleVar(self, initial.quality)
        self.optimize = tk.BooleanVar(self, initial.optimize)
        self.preserve_jpeg = tk.BooleanVar(self, initial.preserve_jpeg)
        self.random_names = tk.BooleanVar(self, initial.random_names)
        self.synthetic = tk.BooleanVar(self, initial.synthetic)
        self.shared = tk.BooleanVar(self, initial.shared)
        self.groups = {key: tk.BooleanVar(self, key in initial.spec.groups) for key in GROUPS}
        self.scope = tk.StringVar(self, initial.spec.scope)
        self.place = get_place(initial.spec.place_id) if initial.spec.place_id else None
        self.date_from = tk.StringVar(self, initial.spec.date_from.isoformat())
        self.date_to = tk.StringVar(self, initial.spec.date_to.isoformat())
        self.example = tk.StringVar(self)
        self.message = tk.StringVar(self)

        self.scroll = ScrollingPanel(self)
        self.scroll.pack(fill="both", expand=True)
        self.body = ttk.Frame(self.scroll.inner, style="Panel.TFrame", padding=(20, 14, 7, 12))
        self.body.pack(fill="x")
        self.body.columnconfigure(0, weight=1)
        self.form = ttk.Frame(self.body, style="Panel.TFrame")
        self.form.columnconfigure(0, weight=1)
        self.form.grid(row=0, column=0, sticky="new")
        self.build_format()
        if self.mode != "edit":
            self.build_names()
            self.build_synthetic()
        ttk.Separator(self).pack(fill="x")
        footer = ttk.Frame(self, style="Panel.TFrame", padding=(16, 8))
        footer.pack(fill="x")
        self.apply = ttk.Button(footer, name="apply_settings", text="Apply settings", style="Primary.TButton",
                                command=self.accept)
        self.apply.pack(side="right")
        ttk.Button(footer, text="Cancel", command=self.close, style="Small.TButton").pack(side="right", padx=6)
        ttk.Label(footer, textvariable=self.message, style="Muted.Panel.TLabel", wraplength=230).pack(
            side="left", fill="x", expand=True)

        for variable in (self.format, self.preserve_jpeg, self.random_names, self.synthetic, self.shared,
                         *self.groups.values()):
            variable.trace_add("write", self.changed)
        self.scope.trace_add("write", self.change_scope)
        self.date_from.trace_add("write", self.queue_preview)
        self.date_to.trace_add("write", self.queue_preview)
        self.quality.trace_add("write", self.typed_quality)
        self.scroll.enable_children()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda _: self.close())
        self.changed()
        self.update_idletasks()
        self.size_window()
        self.deiconify()
        self.grab_set()
        self.format_box.focus_set()
        self.update_idletasks()
        tint_titlebar(self)

    @staticmethod
    def label(parent, text, style="Panel.TLabel"):
        return ttk.Label(parent, text=text, style=style)

    def build_format(self):
        top = ttk.Frame(self.form, style="Panel.TFrame")
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(1, weight=1)
        self.label(top, "Output format", "Section.TLabel").grid(row=0, column=0, sticky="w", padx=(0, 14))
        self.format_box = ttk.Combobox(top, name="output_format", state="readonly", values=FORMATS,
                                      textvariable=self.format, width=18)
        self.format_box.grid(row=0, column=1, sticky="ew")
        self.format_box.control_label = "Output format"
        self.keep = ttk.Checkbutton(top, text="Keep existing JPEG encoding", variable=self.preserve_jpeg)
        self.heic_note = self.label(top, "HEIC photos save as JPEG. HEIC files are not written.", "Muted.Panel.TLabel")
        self.jpeg = ttk.Frame(self.form, style="Panel.TFrame")
        self.jpeg.columnconfigure(1, weight=1)
        self.label(self.jpeg, "Quality").grid(row=0, column=0, sticky="w", padx=(0, 10))
        self.quality_scale = ttk.Scale(self.jpeg, name="quality_scale", from_=1, to=100,
                                       variable=self.slider_value, command=self.moved_quality, takefocus=True)
        self.quality_scale.grid(row=0, column=1, sticky="ew", padx=(0, 9))
        self.quality_scale.control_label = "JPEG quality slider"
        self.quality_entry = ttk.Spinbox(self.jpeg, name="quality_entry", from_=1, to=100,
                                         width=4, textvariable=self.quality)
        self.quality_entry.grid(row=0, column=2, sticky="e")
        self.quality_entry.control_label = "JPEG quality"
        ttk.Checkbutton(self.jpeg, text="Optimize JPEG encoding", variable=self.optimize).grid(
            row=1, column=0, columnspan=3, sticky="w", pady=(5, 0))
        self.label(self.jpeg, "JPEG compression is lossy.", "Muted.Panel.TLabel").grid(
            row=2, column=0, columnspan=3, sticky="w")
        self.lossless_note = self.label(self.form, "Existing encoded pixels will be retained.", "Muted.Panel.TLabel")

    def build_names(self):
        block = ttk.Frame(self.form, style="Panel.TFrame")
        block.grid(row=2, column=0, sticky="ew", pady=(12, 0))
        ttk.Separator(block).pack(fill="x", pady=(0, 8))
        ttk.Checkbutton(block, name="random_names", text="Randomize filenames",
                        variable=self.random_names).pack(anchor="w")
        ttk.Label(block, textvariable=self.example, style="Muted.Panel.TLabel",
                  wraplength=round(310*scale(self))).pack(anchor="w", padx=(4, 0), pady=(1, 9))
        ttk.Checkbutton(block, name="synthetic_metadata", text="Randomize metadata (synthetic)",
                        variable=self.synthetic).pack(anchor="w")
        self.clean_note = self.label(block, "All source metadata is removed.", "Muted.Panel.TLabel")
        self.clean_note.pack(anchor="w", padx=(4, 0), pady=(1, 0))

    def build_synthetic(self):
        self.config = ttk.Frame(self.form, style="Panel.TFrame")
        self.config.columnconfigure(0, weight=1)
        self.label(self.config, "Generated fields", "Section.TLabel").grid(row=0, column=0, sticky="w")
        fields = ttk.Frame(self.config, style="Panel.TFrame")
        fields.grid(row=1, column=0, sticky="ew", pady=(3, 5))
        for index, (group, var) in enumerate(self.groups.items()):
            ttk.Checkbutton(fields, text=group, variable=var).grid(row=index, column=0, sticky="w")
        self.geography = ttk.Frame(self.config, style="Panel.TFrame")
        self.geography.columnconfigure(0, weight=1)
        self.label(self.geography, "Geographic scope").grid(row=0, column=0, sticky="w", pady=(4, 2))
        scope = ttk.Combobox(self.geography, state="readonly", textvariable=self.scope, values=SCOPES)
        scope.control_label = "Geographic scope"
        scope.grid(row=1, column=0, sticky="ew")
        self.scope_prompt = self.label(self.geography, "", "Muted.Panel.TLabel")
        self.place_box = LocationSearch(self.geography, self.jobs, self.select_place,
                                         lookup=partial(scope_suggestions, scope=self.scope.get()),
                                         empty_message="No matching places in this scope. Try another spelling.",
                                         failed_message="The offline place catalog could not be searched.")
        if self.place:
            self.place_box.display(self.place.label)
        self.place_box.text.trace_add("write", self.area_typed)
        self.dates = ttk.Frame(self.config, style="Panel.TFrame")
        for col, text, var in ((0, "Start date", self.date_from), (1, "End date", self.date_to)):
            self.dates.columnconfigure(col, weight=1)
            self.label(self.dates, text).grid(row=0, column=col, sticky="w", padx=(0, 5))
            entry = ttk.Entry(self.dates, textvariable=var, width=12)
            entry.control_label = text
            entry.grid(row=1, column=col, sticky="ew", padx=(0, 5))
        self.label(self.dates, "YYYY-MM-DD · both dates included", "Muted.Panel.TLabel").grid(
            row=2, column=0, columnspan=2, sticky="w")
        self.right = ttk.Frame(self.body, style="Panel.TFrame")
        self.right.columnconfigure(0, weight=1)
        self.label(self.right, "Profile assignment", "Section.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Radiobutton(self.right, text="Separate values for each photo", variable=self.shared,
                        value=False).grid(row=1, column=0, sticky="w", pady=(3, 0))
        ttk.Radiobutton(self.right, text="One profile for all photos", variable=self.shared,
                        value=True).grid(row=2, column=0, sticky="w")
        ttk.Separator(self.right).grid(row=3, column=0, sticky="ew", pady=10)
        self.preview_title = self.label(self.right, "", "Section.TLabel")
        self.preview_title.grid(row=4, column=0, sticky="w", pady=(0, 5))
        self.preview_rows = ttk.Frame(self.right, style="Panel.TFrame")
        self.preview_rows.grid(row=5, column=0, sticky="ew")
        self.preview_rows.columnconfigure(1, weight=1)
        self.another = ttk.Button(self.right, text="Generate another preview", style="Small.TButton",
                                  command=lambda: self.queue_preview(force=True))
        self.another.grid(row=6, column=0, sticky="w", pady=(8, 0))
        self.divider = ttk.Separator(self.body, orient="vertical")

    def typed_quality(self, *_):
        try:
            value = int(self.quality.get())
        except ValueError:
            return
        if 1 <= value <= 100:
            self.slider_value.set(value)

    def moved_quality(self, position):
        self.quality.set(str(round(float(position))))

    def jpeg_controls(self):
        fmt = self.format.get()
        jpeg = fmt in ("JPEG", "JPG") or (fmt == FORMATS[-1] and
                                          (self.mode != "edit" or self.source_jpeg))
        if fmt == FORMATS[-1] and (self.source_heic or self.mode == "batch"):
            self.heic_note.grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
        else:
            self.heic_note.grid_remove()
        keep = self.mode == "edit" and self.source_jpeg and not self.source_heic and jpeg and getattr(self.button, "allow_reuse", True)
        if keep:
            self.keep.grid(row=1, column=0, columnspan=2, sticky="w", pady=(7, 0))
        else:
            self.keep.grid_remove()
        self.lossless_note.grid_remove()
        if jpeg and not (keep and self.preserve_jpeg.get()):
            self.jpeg.grid(row=1, column=0, sticky="ew", pady=(9, 0))
        else:
            self.jpeg.grid_remove()
            if keep:
                self.lossless_note.grid(row=1, column=0, sticky="w", pady=(4, 0))

    def change_scope(self, *_):
        self.place = None
        self.place_box.display("")
        self.place_box.lookup = partial(scope_suggestions, scope=self.scope.get())
        self.changed()

    def select_place(self, place):
        self.place = place
        self.place_box.display(place.label)
        self.queue_preview()

    def area_typed(self, *_):
        if self.place_box.silent:
            return
        self.place = None
        self.queue_preview()

    def changed(self, *_):
        self.jpeg_controls()
        if self.mode != "edit":
            self.show_choices()
            self.filename_example()
            self.queue_preview()
        self.schedule_layout()

    def filename_example(self):
        from photos import random_filename
        key = self.format.get(), self.random_names.get()
        if self.example_key == key:
            return
        self.example_key = key
        match = self.format.get() == FORMATS[-1]
        ext = (self.source_extension or ".jpg") if match else "." + self.format.get().lower()
        if self.random_names.get():
            name = random_filename(ext)
        else:
            name = ("photo-000001" if self.mode == "batch" else "photo-001") + ext
        self.example.set("Example  " + name + ("  ·  extension follows input" if match else ""))

    def show_choices(self):
        if not self.synthetic.get():
            self.config.grid_remove()
            self.right.grid_remove()
            self.divider.grid_remove()
            self.body.columnconfigure(2, weight=0)
            self.clean_note.configure(text="All source metadata is removed.")
            return
        self.clean_note.configure(text="Source metadata is removed before generation.")
        self.config.grid(row=3, column=0, sticky="ew", pady=(12, 0))
        self.wide = self.winfo_screenwidth() >= round(670 * scale(self))
        if self.wide:
            self.body.columnconfigure(2, weight=1)
            self.divider.grid(row=0, column=1, sticky="ns", padx=16)
            self.right.grid(row=0, column=2, sticky="new")
        else:
            self.right.grid(row=1, column=0, sticky="ew", pady=(13, 0))
        self.preview_title.configure(text="Shared profile preview" if self.shared.get() else "First photo preview")
        if self.groups[LOCATION].get():
            self.geography.grid(row=2, column=0, sticky="ew", pady=(0, 7))
            if self.scope.get() != WORLD:
                prompt = {COUNTRY: "Find a country", REGION: "Find a state or region", PLACE: "Find a populated place"}
                self.scope_prompt.configure(text=prompt[self.scope.get()])
                self.scope_prompt.grid(row=2, column=0, sticky="w", pady=(5, 1))
                self.place_box.grid(row=3, column=0, sticky="ew")
            else:
                self.scope_prompt.grid_remove()
                self.place_box.grid_remove()
        else:
            self.geography.grid_remove()
        if self.groups[DATE].get():
            self.dates.grid(row=3, column=0, sticky="ew", pady=(3, 0))
        else:
            self.dates.grid_remove()

    def schedule_layout(self):
        if self.layout_timer is None:
            self.layout_timer = self.after_idle(self.size_window)

    def size_window(self):
        if self.layout_timer is not None:
            self.after_cancel(self.layout_timer)
            self.layout_timer = None
        if not self.winfo_exists():
            return
        factor = scale(self)
        expanded = self.mode != "edit" and self.synthetic.get()
        width = round((780 if expanded and self.wide else 440) * factor)
        width = min(width, self.winfo_screenwidth()-20)
        footer_height = self.apply.master.winfo_reqheight()
        self.update_idletasks()
        height = min(self.scroll.inner.winfo_reqheight() + footer_height + 8,
                     self.winfo_screenheight()-round(92*factor))
        owner = self.button.winfo_toplevel()
        x = owner.winfo_rootx() + (owner.winfo_width()-width)//2
        y = owner.winfo_rooty() + (owner.winfo_height()-height)//2
        x = max(0, min(x, self.winfo_screenwidth()-width-5))
        y = max(0, min(y, self.winfo_screenheight()-height-round(70*factor)))
        self.geometry(f"{width}x{height}+{x}+{y}")

    def read_spec(self):
        groups = frozenset(key for key, variable in self.groups.items() if variable.get())
        start, end = self.button.options.spec.date_from, self.button.options.spec.date_to
        if DATE in groups:
            try:
                start = date.fromisoformat(self.date_from.get())
                end = date.fromisoformat(self.date_to.get())
                if start.isoformat() != self.date_from.get() or end.isoformat() != self.date_to.get():
                    raise ValueError()
            except ValueError as exc:
                raise PhotoError("Enter both dates as YYYY-MM-DD.") from exc
        scope = self.scope.get() if LOCATION in groups else WORLD
        if scope != WORLD and self.place is None:
            raise PhotoError("Select a location from the suggestions.")
        return ProfileSpec(groups, scope, self.place.id if scope != WORLD else None, start, end)

    def queue_preview(self, *_, force=False):
        self.generation += 1
        if self.timer:
            self.after_cancel(self.timer)
            self.timer = None
        self.message.set("")
        if not self.synthetic.get():
            self.apply.state(["!disabled"])
            return
        try:
            spec = self.read_spec()
        except PhotoError as exc:
            self.preview = None
            self.apply.state(["disabled"])
            self.draw_preview(None)
            self.message.set(str(exc))
            return
        if self.preview and self.preview.spec == spec and not force:
            self.apply.state(["!disabled"])
            self.draw_preview(self.preview)
            return
        self.preview = None
        self.apply.state(["disabled"])
        self.draw_preview(None)
        self.message.set("Generating preview…")
        generation = self.generation
        def finish(profile, error=""):
            if self.winfo_exists() and self.generation == generation:
                self.preview = profile
                self.message.set(error)
                self.draw_preview(profile)
                if profile:
                    self.apply.state(["!disabled"])
                self.schedule_layout()
        def generate():
            self.timer = None
            self.jobs.run(spec.generate, finish, lambda error: finish(None, error))
        self.timer = self.after(60, generate)

    def draw_preview(self, profile):
        for child in self.preview_rows.winfo_children():
            child.destroy()
        if profile is None:
            return
        for i, (key, value) in enumerate(profile.fields):
            self.label(self.preview_rows, key, "Muted.Panel.TLabel").grid(
                row=i, column=0, sticky="nw", padx=(0, 9), pady=3)
            ttk.Label(self.preview_rows, text=value, style="Panel.TLabel", justify="left",
                      wraplength=round(196*scale(self))).grid(row=i, column=1, sticky="nw", pady=3)
        if profile.place:
            ttk.Label(self.preview_rows, text="Place coordinates · " + profile.place.label,
                      wraplength=round(300*scale(self)), style="Muted.Panel.TLabel").grid(
                row=len(profile.fields), column=0, columnspan=2, sticky="w", pady=(6, 0))

    def accept(self):
        try:
            quality = int(self.quality.get()) if self.jpeg.winfo_manager() else self.button.options.quality
            synthetic = self.mode != "edit" and self.synthetic.get()
            options = ExportOptions(self.format.get(), quality, self.optimize.get(), self.random_names.get(),
                                    synthetic, self.shared.get(), self.preserve_jpeg.get(),
                                    self.read_spec() if synthetic else self.button.options.spec, self.preview)
        except (ValueError, PhotoError) as exc:
            self.message.set(str(exc) if isinstance(exc, PhotoError) else
                             "Enter a whole quality value from 1 to 100.")
            return
        self.button.set_options(options)
        self.close()

    def close(self):
        self.destroy()

    def destroy(self):
        self.generation += 1
        for timer in (self.timer, self.layout_timer):
            if timer:
                self.after_cancel(timer)
        self.button.dialog = None
        super().destroy()
# SPDX-License-Identifier: MPL-2.0
