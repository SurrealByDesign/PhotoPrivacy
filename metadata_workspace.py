"""Edit the metadata of a standalone PNG, JPEG or HEIC."""

import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, ttk

import ui_common
from appearance import button_icon, icon, palette
from camera_tags import summary_rows
from export_settings import ExportSettings
from fields import COMMON, CUSTOM, CUSTOM_PREFIX, SCHEMA, PhotoError, validate
from photos import SourceBinding, save_copy
from photo_info import inspect_photo
from viewer import Viewer
from visuals import VisualPreview, confirm_preview, STALE
from receipts import artifact_status
from synthetic_profiles import ExportOptions
from ui_common import Preview, display_scale, table, tooltip
from ui_text import fit_choices, fit_label, fit_text
from control_labels import update_label


SECTIONS = {
    "General information": COMMON,
    "Date and time": ("Capture date/time",),
    "Camera and device": ("Make", "Model"),
    "Software and lens": ("Software", "Lens model"),
    "Location": ("GPS latitude", "GPS longitude"),
    "Additional metadata": (),
}


@dataclass(frozen=True)
class EditedCopy:
    """Session-only evidence for the last metadata export of this image."""

    source: Path
    destination: Path
    sha256: str
    fields: tuple
    options: ExportOptions
    mode: str
    size: tuple

    def message(self):
        detail = {"JPEG lossy": "JPEG encoding verified",
                  "JPEG original encoding": "Original JPEG encoding preserved"}.get(self.mode, "Pixels matched")
        return f"Verified · {self.destination.name} · Edited copy saved · {detail}"


class ScrollingPanel(ttk.Frame):
    """A keyboard-accessible sidebar that scrolls when its contents exceed its height."""

    def __init__(self, parent):
        super().__init__(parent, style="Panel.TFrame")
        self.viewport = ttk.Frame(self, style="Panel.TFrame", width=1, height=1)
        self.gutter = ttk.Frame(self, style="Panel.TFrame", width=round(11*display_scale(self)))
        self.gutter.pack(side="right", fill="y")
        self.scroll = ttk.Scrollbar(self.gutter, command=self.scroll_to)
        self.viewport.pack(side="left", fill="both", expand=True)
        self.inner = ttk.Frame(self.viewport, style="Panel.TFrame")
        self.offset = 0
        self.inner.place(x=0, y=0, relwidth=1)
        self.inner.bind("<Configure>", self.measure)
        self.viewport.bind("<Configure>", self.measure)
        self.wheel_tag = f"MetadataScroll{id(self)}"
        self.bind_class(self.wheel_tag, "<MouseWheel>", self.wheel)
        self.bind_class(self.wheel_tag, "<FocusIn>", self.reveal_focus)
        self.bind("<Destroy>", self.dispose)

    def measure(self, _event=None):
        height = max(1, self.inner.winfo_reqheight())
        available = self.viewport.winfo_height()
        self.offset = min(max(0, self.offset), max(0, height - available))
        if self.inner.winfo_y() != -self.offset:
            self.inner.place_configure(y=-self.offset)
        self.scroll.set(self.offset / height, min(1.0, (self.offset + available) / height))
        overflow = height > available + 1
        if overflow and not self.scroll.winfo_manager():
            self.scroll.place(relwidth=1, relheight=1)
        elif not overflow and self.scroll.winfo_manager():
            self.scroll.place_forget()

    def scroll_to(self, action, amount, units=None):
        height = self.inner.winfo_reqheight()
        if action == "moveto":
            self.offset = round(height * float(amount))
        else:
            step = self.viewport.winfo_height() * .9 if units == "pages" else 18 * display_scale(self)
            self.offset += round(int(amount) * step)
        self.measure()

    def enable_children(self, parent=None):
        parent = parent or self.inner
        tags = parent.bindtags()
        if self.wheel_tag not in tags:
            parent.bindtags((tags[0], self.wheel_tag, *tags[1:]))
        for child in parent.winfo_children():
            self.enable_children(child)

    def wheel(self, event):
        if self.inner.winfo_reqheight() > self.viewport.winfo_height() and event.delta:
            delta = (-1 if event.delta > 0 else 1) * max(1, abs(event.delta)//120)
            self.scroll_to("scroll", 3 * delta, "units")
            return "break"

    def reveal_focus(self, event):
        if self.inner.winfo_reqheight() <= self.viewport.winfo_height():
            return
        top = event.widget.winfo_rooty() - self.inner.winfo_rooty()
        bottom = top + event.widget.winfo_height()
        height = self.viewport.winfo_height()
        if top < self.offset:
            self.offset = top - 5
        elif bottom > self.offset + height:
            self.offset = bottom - height + 5
        self.measure()

    def dispose(self, event):
        if event.widget is self:
            self.unbind_class(self.wheel_tag, "<MouseWheel>")
            self.unbind_class(self.wheel_tag, "<FocusIn>")


class EditTab(VisualPreview, Viewer, ttk.Frame):
    def __init__(self, parent, jobs):
        super().__init__(parent)
        self.jobs = jobs
        self.path = self.image = self.editing = self.place = self.presets = None
        self.binding = None
        self.fields, self.row_keys = {}, {}
        self.original_fields = {}
        self.receipt = None
        self.receipt_state = None
        self.receipt_timer = None
        self.checking = None
        self.failed_action = None
        self.bind("<Destroy>", self.stop_checks, add="+")
        self.retained = set()
        self.busy = self.form_open = self.preset_open = False
        self.single_pane = self.showing_preview = False
        self.pane_layout = None
        self.section = "General information"
        self.section_buttons, self.bodies = {}, {}
        self.section_actions = []
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        self.edit_bar = bar = ttk.Frame(self, padding=(12, 6), style="Panel.TFrame")
        bar.grid(row=1, column=0, sticky="ew")
        self.open_button = ttk.Button(bar, text="Open photo…", style="Flat.TButton", command=self.open_photo)
        self.open_button.pack(side="left")
        tooltip(self.open_button, "Open a JPEG, PNG or HEIC  ·  Ctrl+O")
        self.open_hint = ttk.Label(bar, text="Open a JPEG, PNG or HEIC", style="Muted.Panel.TLabel")
        self.open_hint.pack(side="left", padx=5)
        self.preset_button = ttk.Button(bar, text="Device & location…", style="Flat.TButton", command=self.show_presets)
        tooltip(self.preset_button, "Search the offline device and place catalogs")
        self.save = ttk.Button(bar, text="Save edited copy", style="Primary.TButton", command=self.save_edit)
        self.save.pack(side="right")
        tooltip(self.save, self.save_hint)
        self.output = ExportSettings(bar, self.jobs, mode="edit", on_change=self.update_status)
        self.output.pack(side="right", padx=(3, 7))
        self.switch_pane = ttk.Button(bar, text="Preview", style="Small.TButton", command=self.toggle_pane)

        self.body = ttk.Frame(self)
        self.body.grid(row=2, column=0, sticky="nsew", padx=10, pady=(8, 6))
        self.left = ttk.Frame(self.body, style="Panel.TFrame")
        self.left.columnconfigure(0, weight=1)
        self.left.rowconfigure(0, weight=1)
        self.scroller = ScrollingPanel(self.left)
        self.scroller.grid(row=0, column=0, sticky="nsew")
        self.draft_footer = ttk.Frame(self.left, style="Panel.TFrame", padding=(12, 6))
        self.overview = ttk.Frame(self.scroller.inner, style="Panel.TFrame", padding=(12, 9, 12, 8))
        self.overview.pack(fill="x")
        titlebar = ttk.Frame(self.overview, style="Panel.TFrame")
        titlebar.pack(fill="x", pady=(0, 8))
        ttk.Label(titlebar, text="Export metadata", style="Section.TLabel").pack(side="left")
        self.add = ttk.Button(titlebar, text="Add field", command=self.add_field, style="Small.TButton")
        self.add.pack(side="right")
        for section in SECTIONS:
            ttk.Separator(self.overview).pack(fill="x")
            button = ttk.Button(self.overview, text=section, style="Section.Tool.TButton",
                                command=lambda name=section: self.toggle_section(name))
            button.pack(fill="x", ipady=1)
            self.section_buttons[section] = button
            self.bodies[section] = ttk.Frame(self.overview, style="Panel.TFrame", padding=(5, 0, 1, 6))

        self.form = ttk.Frame(self.scroller.inner, style="Panel.TFrame", padding=14)
        self.build_form()
        self.right = ttk.Frame(self.body, style="Panel.TFrame")
        self.right.columnconfigure(0, weight=1)
        self.right.rowconfigure(0, weight=1)
        self.preview = Preview(self.right, jobs, editor=True)
        self.preview.grid(row=0, column=0, sticky="nsew")
        self.preview.heading.set("Photo on disk")
        self.preview.message = "Open a JPEG, PNG or HEIC."
        self.build_summary()

        foot = ttk.Frame(self, padding=(14, 5), style="Panel.TFrame")
        foot.grid(row=4, column=0, sticky="ew")
        foot.columnconfigure(0, weight=1)
        self.status = tk.StringVar(self, "Inspect locally. Opening a photo leaves it unchanged.")
        self.status_label = ttk.Label(foot, textvariable=self.status, style="Panel.TLabel", width=1)
        self.status_label.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        fit_label(self.status_label, self.status)
        self.progress = ttk.Progressbar(foot, mode="indeterminate", length=60)
        self.filename = tk.StringVar(self)
        self.filename_label = ttk.Label(foot, textvariable=self.filename, style="Muted.Panel.TLabel")
        self.filename_label.grid(row=0, column=2, sticky="e")
        tooltip(self.filename_label, lambda: str(self.path) if self.path else "")
        tooltip(self.status_label, self.status_hint)
        self.winfo_toplevel().bind("<<AppearanceChanged>>", self.retheme, add="+")
        self.body.bind("<Configure>", self.layout)
        self.build_viewer(ScrollingPanel)
        self.refresh()
        self.retheme()

    def save_hint(self):
        if self.busy:
            return "Wait for the current operation to finish."
        if self.image is None:
            return "Open a JPEG, PNG or HEIC first (Ctrl+O)."
        if self.form_open or self.preset_open:
            return "Apply or cancel the current changes before saving."
        return (f"Save one edited {self.output.summary} copy with {len(self.fields)} selected fields "
                f"and a sequential name (Ctrl+S).\n{getattr(self.path, 'parent', 'a folder you choose')}" if self.path else "Save one edited copy.")

    def status_hint(self):
        lines = [self.status.get()]
        if self.path:
            lines.append(f"Edited copies go to {getattr(self.path, 'parent', 'a folder you choose')}")
        if self.receipt:
            lines.append(f"Last export: {self.receipt.destination}")
        return "\n".join(lines)

    def draft_changed(self):
        if self.form_open:
            value = self.value.get("1.0", "end-1c")
            return value != self.fields.get(self.editing, "") or (
                self.kind.get() == CUSTOM and self.custom_name.get() != (self.editing or "").removeprefix(CUSTOM_PREFIX))
        if self.preset_open:
            return any(variable.get() != self.fields.get(key, "") for key, variable in self.presets.inputs.items())
        return False

    def state_key(self):
        """Detect work that arrived during a background save or close request."""
        draft = None
        if self.form_open:
            draft = (self.editing, self.kind.get(), self.custom_name.get(), self.value.get("1.0", "end-1c"))
        elif self.preset_open:
            draft = tuple(variable.get() for variable in self.presets.inputs.values())
        return self.path, tuple(self.fields.items()), draft, self.output.options, self.revision

    def has_unsaved(self):
        if self.image is None:
            return False
        baseline = self.original_fields
        if self.receipt and self.receipt_state == "verified":
            baseline = dict(self.receipt.fields)
        return self.fields != baseline or self.draft_changed()

    def guard_changes(self, continuation, *, checked=False):
        """Continue only after an explicit discard or a successful verified save."""
        if self.busy:
            return
        if self.path and self.revision is not self.current_visual():
            self.invalidate_visual()
        if not self.has_unsaved():
            if not checked and self.receipt and self.fields != self.original_fields:
                # These edits exist only in the exported copy. It may have been
                # moved or replaced even moments after the last periodic check.
                self.refresh_receipt(continuation=continuation)
                return
            continuation()
            return
        message = f"Save the metadata changes to {self.path.name} as a new copy?"
        if self.draft_changed():
            message += " Saving will include the changes in the open form."
        decision = ui_common.unsaved_choice(self, message)
        if decision == "discard":
            continuation()
        elif decision == "save":
            self.save_edit(continuation)

    def fields_for_save(self):
        """Validate a draft without dismissing it until export succeeds."""
        fields = self.fields.copy()
        if self.draft_changed():
            if self.form_open:
                key, value = self.validated_field()
                fields.pop(self.editing, None)
                fields[key] = value
            else:
                from preset_panel import PANEL_FIELDS
                for key in PANEL_FIELDS:
                    fields.pop(key, None)
                fields.update(self.presets.validated_values())
        return fields

    def stop_checks(self, event=None):
        if self.receipt_timer is not None:
            self.after_cancel(self.receipt_timer)
            self.receipt_timer = None
        self.checking = None

    def schedule_check(self):
        self.stop_checks()
        if self.receipt:
            self.receipt_timer = self.after(3000, self.periodic_check)

    def periodic_check(self):
        self.receipt_timer = None
        if self.winfo_viewable():
            self.refresh_receipt(background=True)
        else:
            self.schedule_check()

    def refresh_receipt(self, *, background=False, continuation=None):
        receipt = self.receipt
        if receipt is None or self.busy:
            return
        if continuation is None and self.checking is not None:
            return
        if continuation is None and (self.form_open or self.preset_open):
            self.schedule_check()
            return
        self.stop_checks()
        self.checking = token = object()
        if continuation is not None:
            self.busy = True
            self.controls()
        if not background:
            self.status.set("Checking the last edited copy…")

        def checked(state):
            if self.checking is not token or self.receipt is not receipt:
                return
            if self.current_visual() is not self.revision:
                if continuation is not None:
                    self.finish(STALE)
                self.sync_visual()
                return
            self.receipt_state = state
            self.schedule_check()
            if continuation is not None:
                self.finish("Review your changes before leaving this photo.")
            self.update_status(checked=True)
            if continuation is not None:
                self.guard_changes(continuation, checked=True)

        self.jobs.run(lambda: artifact_status(receipt.destination, receipt.sha256), checked,
                      lambda _: checked("inaccessible"))

    def update_status(self, *, checked=False):
        if self.path is None or self.busy or self.form_open or self.preset_open:
            return
        if self.failed_action and self.failed_action[0] == self.state_key():
            text = self.failed_action[1]
        elif not self.receipt:
            text = "Unsaved metadata changes" if self.has_unsaved() else ("Choose a destination on save." if getattr(self.path, "memory", False) else "Edited copies are saved beside the open photo.")
        elif self.receipt_state != "verified":
            description = {"changed": "changed", "missing": "missing", "inaccessible": "inaccessible"}
            text = f"Earlier copy {description[self.receipt_state]} · {self.receipt.destination.name}"
            if self.has_unsaved():
                text += " · Unsaved metadata changes"
        elif self.has_unsaved() or self.output.options != self.receipt.options:
            text = "Unsaved metadata changes" if self.has_unsaved() else "Output settings changed"
            text += f" · Earlier export: {self.receipt.destination.name}"
        elif not checked:
            self.refresh_receipt()
            text = "Checking the last edited copy…"
        else:
            text = self.receipt.message()
        self.status.set(text)

    def build_form(self):
        self.form.columnconfigure(0, weight=1)
        self.form_title = tk.StringVar(self)
        ttk.Label(self.form, textvariable=self.form_title, style="Section.TLabel").grid(row=0, column=0, sticky="w")
        self.kind = tk.StringVar(self)
        self.combo = ttk.Combobox(self.form, textvariable=self.kind, state="readonly", width=12)
        self.combo.control_label = "Metadata field"
        self.combo.configure(postcommand=lambda: fit_choices(self.combo))
        self.combo.grid(row=1, column=0, sticky="ew", pady=(14, 4))
        self.combo.bind("<<ComboboxSelected>>", lambda _: self.update_hint())
        self.name_box = ttk.Frame(self.form, style="Panel.TFrame")
        ttk.Label(self.name_box, text="Field name", style="Panel.TLabel").pack(anchor="w")
        self.custom_name = ttk.Entry(self.name_box)
        self.custom_name.pack(fill="x", pady=(3, 0))
        self.custom_name.control_label = "Field name"
        self.more = tk.BooleanVar(self)
        self.more_check = ttk.Checkbutton(self.form, text="More fields", variable=self.more, command=self.choices)
        self.more_check.grid(row=3, column=0, sticky="w", pady=(0, 10))
        self.hint = tk.StringVar(self)
        ttk.Label(self.form, textvariable=self.hint, style="Panel.TLabel").grid(row=4, column=0, sticky="w")
        self.value = tk.Text(self.form, height=5, width=1, font=("Segoe UI", 10), wrap="word",
                             undo=True, relief="flat", borderwidth=0, highlightthickness=1, padx=8, pady=7)
        self.value.grid(row=5, column=0, sticky="ew", pady=(4, 10))
        self.value.control_label = "Field value"
        self.value.bind("<Control-Return>", lambda _: self.apply_field() or "break")
        self.value.bind("<Tab>", lambda e: e.widget.tk_focusNext().focus_set() or "break")
        self.value.bind("<Shift-Tab>", lambda e: e.widget.tk_focusPrev().focus_set() or "break")
        self.form_actions = buttons = ttk.Frame(self.draft_footer, style="Panel.TFrame")
        self.cancel = ttk.Button(buttons, text="Cancel", command=self.close_form, style="Flat.TButton")
        self.cancel.pack(side="left", padx=(0, 5))
        self.apply = ttk.Button(buttons, text="Apply field", command=self.apply_field, style="Primary.TButton")
        self.apply.pack(side="left")

    def build_summary(self):
        summary = ttk.Frame(self.right, style="Panel.TFrame", padding=(12, 7, 12, 8))
        summary.grid(row=1, column=0, sticky="ew")
        summary.columnconfigure(0, weight=1)
        header = ttk.Frame(summary, style="Panel.TFrame")
        header.grid(row=0, column=0, sticky="ew")
        self.count = tk.StringVar(self)
        self.summary_open = True
        self.inspector_only = False
        self.summary_button = ttk.Button(header, textvariable=self.count, style="Section.Tool.TButton",
                                         command=self.toggle_summary)
        self.summary_button.pack(side="left")
        self.summary_button.control_label = "Fields to save"
        self.clear = ttk.Button(header, text="Clear all", style="Small.TButton", command=self.clear_fields)
        self.remove = ttk.Button(header, text="Remove", style="Small.TButton", command=self.remove_field)
        self.change = ttk.Button(header, text="Change", style="Small.TButton", command=self.change_field)
        for btn in (self.clear, self.remove, self.change):
            btn.pack(side="right", padx=(3, 0))
        self.table_frame, self.list = table(summary, [("Tag", 172), ("Raw value", 242)], height=3)
        self.list.heading(self.list.display[0], text="Tag to write")
        self.list.control_label = "Outgoing metadata"
        self.list.heading(self.list.display[1], text="Value to save")
        for key in self.list.display:
            self.list.column(key, minwidth=round(92*display_scale(self)))
        self.list.bind("<<TreeviewSelect>>", lambda _: self.controls())
        self.list.bind("<Map>", lambda _: self.list.after_idle(self.reveal_selection), add="+")
        self.list.bind("<Double-1>", lambda _: self.change_field())
        self.list.bind("<Return>", lambda _: self.change_field())
        self.list.bind("<Delete>", lambda _: self.remove_field())
        self.empty_fields = ttk.Label(summary, text="The edited copy will have no metadata fields.", style="Muted.Panel.TLabel")
        self.detail_text = tk.StringVar(self)
        self.detail = ttk.Entry(summary, textvariable=self.detail_text, state="readonly")
        self.detail.control_label = "Selected outgoing value"
        tooltip(self.detail, self.detail_text.get)
        self.review_text = tk.StringVar(self)
        self.review = ttk.Label(summary, textvariable=self.review_text, wraplength=340, style="Panel.TLabel")
        self.preview.expanded.trace_add("write", self.fit_inspector)
        tooltip(self.summary_button, lambda: "Return to the outgoing fields." if self.inspector_only
                else "Show or hide the fields to write to the edited copy.")

    def layout(self, event=None):
        width = max(1, self.body.winfo_width())
        scale = display_scale(self)
        self.fit_inspector()
        self.fit_summary_rows()
        self.single_pane = width < round(720 * scale)
        left_width = min(round(446 * scale), max(round(322 * scale), int(width * .35)))
        mode = (self.single_pane, self.showing_preview if self.single_pane else left_width)
        if self.pane_layout == mode:
            return
        self.pane_layout = mode
        self.open_button.configure(compound="none" if self.single_pane else "left")
        if self.single_pane:
            self.open_hint.pack_forget()
        elif self.image is None:
            self.open_hint.pack(side="left", after=self.open_button, padx=5)
        if self.single_pane:
            self.switch_pane.pack(side="right", before=self.save, padx=4)
            self.switch_pane.configure(text="Edit fields" if self.showing_preview else "Preview")
            update_label(self.switch_pane)
            panel, hidden = (self.right, self.left) if self.showing_preview else (self.left, self.right)
            hidden.place_forget()
            panel.place(x=0, y=0, width=0, relwidth=1, relheight=1)
        else:
            self.switch_pane.pack_forget()
            self.left.place(x=0, y=0, width=left_width, relwidth=0, relheight=1)
            gap = round(8 * scale)
            self.right.place(x=left_width + gap, y=0, width=-(left_width + gap), relwidth=1, relheight=1)

    def toggle_pane(self):
        self.showing_preview = not self.showing_preview
        self.layout()

    def reveal_selection(self):
        # A hidden compact Preview has no rows on screen when a field is applied.
        # Wait for the real height before scrolling to the selected outgoing field.
        selection = self.list.selection()
        if selection and self.list.winfo_viewable():
            self.list.see(selection[0])

    def toggle_summary(self):
        if self.inspector_only:
            self.summary_open = True
            self.preview.toggle.invoke()
            return
        self.summary_open = not self.summary_open
        self.layout_summary()
        self.controls()

    def fit_inspector(self, *_):
        # In short windows both tables cannot show a complete row and its value.
        # Leave the outgoing header available, and restore the user's expansion
        # choice when they close the source tags or make the window taller.
        compact = self.preview.expanded.get() and self.body.winfo_height() < round(470 * display_scale(self))
        if self.inspector_only != compact:
            self.inspector_only = compact
            self.layout_summary()
            self.controls()

    def fit_summary_rows(self):
        if self.row_keys:
            # Reserve the photo, section headers and selected-value entry.
            available = self.body.winfo_height() / display_scale(self) - (266 if self.retained else 228)
            capacity = min(6, max(1, int(available / 30)))
            rows = min(capacity, len(self.row_keys))
            if int(self.list.cget("height")) != rows:
                self.list.configure(height=rows)

    def layout_summary(self):
        opened = self.summary_open and not self.inspector_only
        self.summary_button.configure(image=icon(self, "chevron-down" if opened else "chevron-right", size=12),
                                      compound="left")
        self.table_frame.grid_remove()
        self.empty_fields.grid_remove()
        if opened:
            if self.fields:
                self.fit_summary_rows()
                self.table_frame.grid(row=1, column=0, sticky="ew", pady=(6, 0))
            else:
                self.empty_fields.grid(row=1, column=0, sticky="w", pady=(4, 3))

    def toggle_section(self, name):
        self.section = None if name == self.section else name
        self.draw_sections()

    def edit_key(self, key):
        if self.busy or self.form_open or self.preset_open or self.image is None:
            return
        if key in self.fields:
            self.show_form(key)
        else:
            self.show_form(None, suggested=key)

    def draw_sections(self):
        self.section_actions.clear()
        for name, body in self.bodies.items():
            body.pack_forget()
            for widget in body.winfo_children():
                widget.destroy()
            opened = name == self.section
            button = self.section_buttons[name]
            button.configure(image=icon(self, "chevron-down" if opened else "chevron-right", size=13),
                             compound="left")
            if not opened:
                continue
            body.pack(fill="x", after=button)
            keys = SECTIONS[name]
            if name == "Additional metadata":
                keys = tuple(k for k in self.fields if k.startswith(CUSTOM_PREFIX)) + (CUSTOM,)
            for row, key in enumerate(keys):
                label = key.removeprefix(CUSTOM_PREFIX)
                caption = label if key != CUSTOM else "Named text field"
                control = ttk.Button(body, text=caption, command=lambda k=key: self.edit_key(k), style="Field.Tool.TButton")
                if key.startswith(CUSTOM_PREFIX):
                    control.control_label = "Change named text field"
                    control.configure(text=fit_text(control, caption, round(145*display_scale(self))))
                    tooltip(control, caption)
                control.grid(row=row, column=0, sticky="ew")
                body.columnconfigure(1, weight=1)
                value = " ".join(self.fields[key].splitlines()) if key in self.fields else "Add"
                raw = ttk.Label(body, text=value, width=1, anchor="e",
                                style="Panel.TLabel" if key in self.fields else "Muted.Panel.TLabel", cursor="hand2")
                raw.grid(row=row, column=1, sticky="ew", padx=(6, 5))
                raw.bind("<Button-1>", lambda _, k=key: self.edit_key(k))
                if key in self.fields:
                    tooltip(raw, lambda k=key: self.fields.get(k, ""))
                    raw.bind("<Configure>", lambda e, w=raw, v=value: w.configure(
                        text=fit_text(w, v, e.width-5)))
                self.section_actions.append(control)
            catalog = {"Camera and device": "Find device…", "Software and lens": "Choose software or lens…",
                       "Location": "Find place…"}.get(name)
            if catalog:
                control = ttk.Button(body, text=catalog, style="Small.TButton",
                                     command=lambda section=name: self.show_presets(section))
                control.grid(row=len(keys), column=0, columnspan=2, sticky="w", pady=(4, 1))
                self.section_actions.append(control)
            if any(key in self.fields for key in keys):
                clear = ttk.Button(body, text="Clear group", style="Small.TButton",
                                   command=lambda ks=keys: self.clear_section(ks))
                clear.grid(row=len(keys)+1, column=0, columnspan=2, sticky="w", pady=3)
                self.section_actions.append(clear)
        self.scroller.enable_children()
        self.controls()

    def retheme(self, _event=None):
        colors = palette(self)
        style = ttk.Style(self)
        style.configure("Section.Tool.TButton", background=colors.panel, foreground=colors.text,
                        anchor="w", font=("Segoe UI Semibold", 10), padding=(4, 6))
        style.configure("Field.Tool.TButton", background=colors.panel, foreground=colors.text, anchor="w",
                        padding=(2, 3))
        for button, symbol in ((self.open_button, "folder-open"), (self.preset_button, "camera"),
                               (self.add, "plus"), (self.save, "save")):
            color = colors.accent_text if button is self.save else colors.text
            compact = button is self.open_button and self.single_pane
            button.configure(image=button_icon(self, symbol, color, size=16),
                             compound="none" if compact else "left")
        self.value.configure(background=colors.bg, foreground=colors.text, insertbackground=colors.text,
                             highlightbackground=colors.border, highlightcolor=colors.accent,
                             selectbackground=colors.selected, selectforeground=colors.text)
        self.review.configure(foreground=colors.danger)
        if self.presets is not None:
            self.presets.set_section(self.presets.section)
        self.layout_summary()
        self.draw_sections()

    def controls(self):
        browsing = not self.busy and not self.form_open and not self.preset_open
        ready = self.image is not None and browsing
        selection = self.list.selection()
        showing = self.summary_open and not self.inspector_only
        selected = bool(showing and selection and self.row_keys.get(selection[0]))
        if selection and showing:
            self.detail_text.set(self.list.set(selection[0], "Raw value"))
            self.detail.grid(row=2, column=0, sticky="ew", pady=(3, 0))
        else:
            self.detail.grid_remove()
        for widget, active in ((self.open_button, not self.busy), (self.output, browsing), (self.preset_button, ready),
                               (self.add, ready), (self.change, ready and selected),
                               (self.remove, ready and selected), (self.clear, ready and showing and self.fields),
                               (self.save, ready)):
            widget.state(["!disabled"] if active else ["disabled"])
        for widget in self.section_actions:
            widget.state(["!disabled"] if ready else ["disabled"])
        self.view_controls()
        if self.busy:
            if not self.progress.winfo_manager():
                self.progress.grid(row=0, column=1, padx=6)
                self.progress.start(16)
        elif self.progress.winfo_manager():
            self.progress.stop()
            self.progress.grid_remove()

    def open_photo(self):
        if self.busy:
            return
        name = filedialog.askopenfilename(parent=self, title="Open a photo",
                                         filetypes=[("JPEG, PNG and HEIC photos", "*.png *.jpg *.jpeg *.heic *.heif"), ("All files", "*.*")])
        if not name:
            return
        self.open_source(Path(name).resolve())

    def open_source(self, path, binding=None, *, role="Source"):
        if self.busy:
            return
        binding = binding or SourceBinding()
        old_status = self.status.get()
        self.stop_checks()
        self.busy = True
        self.status.set("Checking photo structure and fields…")
        self.controls()

        def install(result):
            if self.form_open:
                self.close_form()
            if self.preset_open:
                self.close_presets()
            self.stop_checks()
            self.receipt = self.receipt_state = None
            self.failed_action = None
            self.path = path
            self.binding = binding
            self.output.set_source(path)
            self.image, self.snapshot, self.revision, self.visual_problem = result
            self.role = role
            self.output.allow_reuse = self.snapshot.strict and not self.revision.plan and not self.visual_problem
            self.fields = self.snapshot.fields.copy()
            self.technical.filter.configure(values=["All groups", *sorted({r[0].split(":")[0] for r in self.snapshot.rows})])
            self.technical.query.set("")
            self.technical.group.set("All groups")
            self.technical.private.set(False)
            self.info.offset = 0
            pixels = None if self.visual_problem else self.image
            self.photo.set_file(path, pixels, self.visual_problem, binding=binding)
            self.original_fields = self.fields.copy()
            self.open_hint.pack_forget()
            self.preset_button.pack(side="left", after=self.open_button, padx=3)
            self.place = None
            self.retained.clear()
            display_name = fit_text(self.filename_label, path.name, round(165*display_scale(self)))
            self.filename.set(f"{display_name}   ·   {self.image.width:,} × {self.image.height:,} px")
            self.refresh()
            self.preview.set_file(path, pixels, self.visual_problem, binding=binding)
            self.finish(self.snapshot.blocked or (role + "  ·  " + ("Read-only inspection · No file written" if self.view != "Edit metadata" else "Review the outgoing fields before saving.")))
            self.show_view(self.view)
            self.sync_visual()

        def opened(result):
            self.finish(old_status)
            self.schedule_check()
            self.guard_changes(lambda: install(result))

        def failed(message):
            self.action_failed(f"Could not open this source. {message}")
            if not self.single_pane and self.image is None:
                self.open_hint.configure(text="Check the source file")

        self.jobs.run(lambda: self.prepare_visual(path, binding, inspect_photo(path, binding)), opened, failed)

    def invalidate_visual(self):
        self.stop_checks()
        self.receipt = self.receipt_state = self.failed_action = None
        for child in self.top_actions.winfo_children():
            if child.cget("text") == "Compare":
                child.destroy()

    def display_visual(self, image, message):
        if image is not None:
            self.image = image
            display_name = fit_text(self.filename_label, self.path.name, round(165*display_scale(self)))
            self.filename.set(f"{display_name}   ·   {image.width:,} × {image.height:,} px")
        self.output.allow_reuse = self.snapshot.strict and not self.revision.plan and not message
        for panel in (self.photo, self.preview):
            panel.set_file(self.path, image, message, binding=self.binding)
        self.status.set(message or self.visual_notice() or "Original image · Source metadata")
        self.controls()

    def finish(self, message):
        self.busy = False
        self.status.set(message)
        self.controls()

    def action_failed(self, message):
        self.failed_action = self.state_key(), message
        self.finish(message)
        self.schedule_check()

    def refresh(self):
        self.update_status()
        self.list.delete(*self.list.get_children())
        self.row_keys.clear()
        for key, tag, value in summary_rows(self.fields):
            item = key if key is not None and key not in self.row_keys else "@" + tag
            self.row_keys[item] = key
            self.list.insert("", "end", iid=item, values=(tag, value))
        self.count.set(f"Fields to save ({len(self.row_keys)})")
        if self.retained:
            self.review_text.set("Device changed. Review retained " + " and ".join(sorted(self.retained)) + ".")
            self.review.grid(row=3, column=0, sticky="ew", pady=(4, 0))
        else:
            self.review.grid_remove()
        self.layout_summary()
        self.draw_sections()

    def show_presets(self, section="Camera and device"):
        from preset_panel import PresetPanel
        if self.presets is None:
            self.presets = PresetPanel(self.scroller.inner, self.jobs, self.apply_presets, self.close_presets,
                                       self.status.set, actions_parent=self.draft_footer)
        self.preset_open = True
        self.presets.start(self.fields, self.place)
        self.overview.pack_forget()
        self.presets.pack(fill="x")
        self.draft_footer.grid(row=1, column=0, sticky="ew")
        self.presets.actions.pack(side="right")
        self.presets.set_section(section)
        self.scroller.enable_children()
        self.showing_preview = False
        self.layout()
        self.scroller.scroll_to("moveto", 0)
        self.status.set("Apply your choices to include them in the edited copy.")
        self.controls()
        self.presets.focus_section(section)

    def close_presets(self):
        self.preset_open = False
        self.presets.place_box.dismiss()
        self.presets.pack_forget()
        self.presets.actions.pack_forget()
        self.draft_footer.grid_remove()
        self.overview.pack(fill="x")
        self.scroller.scroll_to("moveto", 0)
        self.update_status()
        self.controls()
        self.preset_button.focus_set()

    def apply_presets(self, values, place, confirmed, carried):
        from preset_panel import PANEL_FIELDS
        before = self.fields.copy()
        for key in PANEL_FIELDS:
            self.fields.pop(key, None)
        self.fields.update(values)
        self.update_associations(before, confirmed)
        self.retained.update(carried)
        self.place = place
        self.close_presets()
        self.refresh()

    def update_associations(self, before, confirmed=()):
        device_changed = any(before.get(k) != self.fields.get(k) for k in ("Make", "Model"))
        for k in ("Software", "Lens model"):
            if k not in self.fields or before.get(k) != self.fields[k] or k in confirmed:
                self.retained.discard(k)
            elif device_changed:
                self.retained.add(k)
        if any(before.get(k) != self.fields.get(k) for k in ("GPS latitude", "GPS longitude")):
            self.place = None

    def choices(self):
        options = list(SCHEMA) + [CUSTOM] if self.more.get() else list(COMMON)
        options = [key for key in options if key not in self.fields or key == self.editing]
        if not options:
            self.more.set(True)
            return self.choices()
        self.combo.configure(values=options)
        if self.kind.get() not in options:
            self.kind.set(options[0])
        self.update_hint()

    def update_hint(self):
        kind = self.kind.get()
        if kind == CUSTOM:
            self.name_box.grid(row=2, column=0, sticky="ew", pady=(4, 0))
        else:
            self.name_box.grid_remove()
        hints = {"Keywords": "One keyword per line", "Capture date/time": "YYYY-MM-DD HH:MM:SS",
                 "GPS latitude": "Signed decimal degrees, −90 to 90",
                 "GPS longitude": "Signed decimal degrees, −180 to 180"}
        self.hint.set(hints.get(kind, "Value"))

    def add_field(self):
        self.show_form(None)

    def change_field(self):
        if self.list.selection() and not (self.form_open or self.preset_open or self.busy):
            key = self.row_keys[self.list.selection()[0]]
            if key:
                self.show_form(key)

    def show_form(self, key, *, suggested=None):
        self.editing, self.form_open = key, True
        self.overview.pack_forget()
        self.form.pack(fill="x")
        self.draft_footer.grid(row=1, column=0, sticky="ew")
        self.form_actions.pack(side="right")
        self.showing_preview = False
        self.layout()
        self.scroller.scroll_to("moveto", 0)
        self.form_title.set("Change field" if key else "Add field")
        kind = CUSTOM if key and key.startswith(CUSTOM_PREFIX) else (key or suggested)
        self.more.set(bool(kind and kind not in COMMON))
        self.kind.set(kind or "")
        self.choices()
        self.combo.configure(state="disabled" if key else "readonly")
        self.more_check.state(["disabled"] if key else ["!disabled"])
        self.custom_name.delete(0, "end")
        if kind == CUSTOM and key:
            self.custom_name.insert(0, key[len(CUSTOM_PREFIX):])
        self.value.delete("1.0", "end")
        if key:
            self.value.insert("1.0", self.fields[key])
        self.value.edit_reset()
        self.status.set("Apply the field to include it in the edited copy.")
        self.controls()
        (self.value if key or suggested else self.combo).focus_set()

    def close_form(self):
        self.form_open = False
        self.editing = None
        self.form.pack_forget()
        self.form_actions.pack_forget()
        self.draft_footer.grid_remove()
        self.overview.pack(fill="x")
        self.scroller.scroll_to("moveto", 0)
        self.update_status()
        self.controls()
        self.add.focus_set()

    def validated_field(self):
        key = self.kind.get()
        if key == CUSTOM:
            key = CUSTOM_PREFIX + self.custom_name.get().strip()
        if key in self.fields and key != self.editing:
            raise PhotoError("This field already exists. Choose it in the field list to change it.")
        return key, validate(key, self.value.get("1.0", "end-1c"))

    def apply_field(self):
        try:
            key, value = self.validated_field()
        except PhotoError as exc:
            self.status.set(str(exc))
            return
        before = self.fields.copy()
        if self.editing and key != self.editing:
            del self.fields[self.editing]
        self.fields[key] = value
        self.section = next((name for name, keys in SECTIONS.items() if key in keys), "Additional metadata")
        self.update_associations(before, [key])
        self.close_form()
        self.refresh()
        self.list.selection_set(key)
        self.list.focus(key)
        if self.summary_open and not self.inspector_only and not self.single_pane:
            self.list.see(key)
            self.list.focus_set()

    def remove_field(self):
        if self.list.selection() and not (self.form_open or self.preset_open or self.busy):
            key = self.row_keys[self.list.selection()[0]]
            if key:
                before = self.fields.copy()
                del self.fields[key]
                self.update_associations(before)
                self.refresh()

    def clear_fields(self):
        self.fields.clear()
        self.place = None
        self.retained.clear()
        self.refresh()

    def save_edit(self, continuation=None):
        if not self.image or self.busy or (continuation is None and (self.form_open or self.preset_open)):
            return
        if not self.visual_ready():
            return
        try:
            fields = self.fields_for_save()
        except PhotoError as error:
            self.status.set(str(error))
            return
        if self.snapshot and self.snapshot.blocked:
            self.status.set(self.snapshot.blocked)
            return
        if self.snapshot and not self.snapshot.strict and not self.review_changes(confirm=True):
            return
        if getattr(self.path, "memory", False):
            folder = filedialog.askdirectory(parent=self, title="Save edited copy in")
            if not folder:
                return
            folder = Path(folder)
        else:
            folder = self.path.parent
        if not self.visual_ready():
            return
        session, revision = self.visuals, self.revision
        reuse = not revision.plan and (self.snapshot is None or self.snapshot.strict)
        state = self.state_key()
        image, source, binding = self.image, self.path, self.binding
        options = self.output.options
        metrics = {}
        self.failed_action = None
        self.stop_checks()
        self.busy = True
        self.controls()
        self.status.set("Saving and verifying…")

        def saved(path):
            if self.current_visual() is not revision:
                self.finish(STALE)
                self.sync_visual()
                return
            if self.path != source or self.image is not image:
                self.finish("An earlier image was exported. Current changes are pending.")
                return
            self.receipt = EditedCopy(source, path, metrics["sha256"], tuple(fields.items()),
                                      options, metrics["mode"], image.size)
            self.receipt_state = "verified"
            if self.state_key() != state:
                self.finish("Earlier changes were saved. Review the current fields.")
                self.schedule_check()
                self.update_status()
                return
            if self.form_open:
                if self.draft_changed():
                    self.apply_field()
                else:
                    self.close_form()
            elif self.preset_open:
                if self.draft_changed():
                    self.presets.apply_fields()
                else:
                    self.close_presets()
            self.finish(self.receipt.message())
            self.schedule_check()
            if self.output.options != options or self.has_unsaved():
                self.update_status()
            elif continuation:
                continuation()

        def export():
            # This also covers a reused JPEG scan, even when all that
            # changed on disk was the metadata being edited.
            confirm_preview(source, binding, revision, image)
            path = save_copy(image, fields, folder, edited=True, source_path=source,
                             source_binding=binding, native_exif=True, preserve_jpeg=reuse and options.preserve_jpeg,
                             redaction_mask=revision.mask(), publication=session.request(source, binding, revision),
                             verify_report=metrics.update, **options.file_kwargs())
            destination = path.resolve()
            if artifact_status(destination, metrics["sha256"]) != "verified":
                raise PhotoError("The published copy changed or is no longer available.")
            return destination

        def failed(error):
            if error.startswith(("Source changed", "Source unavailable")):
                error = ("Source changed or unavailable. Restore the original file and retry, "
                         "or open the replacement and review its fields.")
            self.action_failed(f"Edited copy not saved · {error}")
            self.sync_visual()
        self.jobs.run(export, saved, failed)


# SPDX-License-Identifier: MPL-2.0
