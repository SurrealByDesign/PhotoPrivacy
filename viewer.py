"""Views over a single immutable source snapshot and a separate outgoing draft."""
from collections import Counter
import tkinter as tk
from tkinter import ttk

from appearance import icon, palette, scale, paint_classic
from photo_info import binary_summary, changes, description, NO_TAGS, privacy
from ui_common import Preview, tooltip
from ui_text import fit_label, fit_text


def button(parent, text, command, side="left", style="Small.TButton"):
    control = ttk.Button(parent, text=text, command=command, style=style)
    control.pack(side=side, padx=2)
    return control


def label(parent, text, style="Panel.TLabel", **kwargs):
    return ttk.Label(parent, text=text, style=style, **kwargs)


def clipped(parent, text, style="Panel.TLabel"):
    w = label(parent, "", style, width=1)
    w.bind("<Configure>", lambda e: w.configure(text=fit_text(w, text[:400].replace("\n"," "), e.width-6)))
    tooltip(w, text[:800])
    return w


def photo_panel(parent, jobs):
    panel = Preview(parent, jobs, editor=True)
    panel.header.pack_forget()
    return panel


def table_area(parent, columns, tree=False):
    frame = ttk.Frame(parent)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(0, weight=1)
    names = [name for name, width in columns]
    view = ttk.Treeview(frame, columns=names[1:] if tree else names,
                        show="tree headings" if tree else "headings", height=3)
    for index, (name, width) in enumerate(columns):
        key = "#0" if tree and index == 0 else name
        view.heading(key, text=name, anchor="w")
        view.column(key, width=round(width*scale(parent)), minwidth=round(82*scale(parent)))
    y = ttk.Scrollbar(frame, orient="vertical", command=view.yview)
    x = ttk.Scrollbar(frame, orient="horizontal", command=view.xview)
    view.configure(yscrollcommand=y.set, xscrollcommand=x.set)
    y.grid(row=0, column=1, sticky="ns")
    x.grid(row=1, column=0, sticky="ew")
    view.grid(row=0, column=0, sticky="nsew")
    return view


def details(parent):
    box = ttk.Frame(parent)
    box.pack(side="bottom", fill="x", pady=4)
    text = tk.Text(box, wrap="char", height=3, width=1, state="disabled", relief="flat",
                   padx=8, pady=5, font=("Segoe UI", 10))
    scroll = ttk.Scrollbar(box, command=text.yview)
    text.configure(yscrollcommand=scroll.set, background=palette(parent).panel, foreground=palette(parent).text)
    scroll.pack(side="right", fill="y")
    text.pack(fill="x")
    return text


def show_text(widget, text):
    widget.configure(state="normal")
    widget.delete("1.0", "end")
    widget.insert("1.0", text)
    widget.configure(state="disabled")


class Inspector(ttk.Frame):
    def __init__(self, tab):
        super().__init__(tab, padding=(12, 6))
        self.tab = tab
        self.pending = None
        self.bind("<Destroy>", self.cancel)
        self.rows = {}
        self.query = tk.StringVar(self)
        self.group = tk.StringVar(self, "All groups")
        self.private = tk.BooleanVar(self)
        self.populated = tk.BooleanVar(self, True)
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Label(bar, text="Search").pack(side="left", padx=(0,6))
        self.search = ttk.Entry(bar, textvariable=self.query, name="tag_search", width=12)
        self.search.pack(side="left", fill="x", expand=True)
        self.search.control_label = "Search metadata"
        self.filter = ttk.Combobox(bar, state="readonly", textvariable=self.group, width=19)
        self.filter.pack(side="left", padx=6)
        for title, var in (("Identifying only", self.private), ("Populated only", self.populated)):
            ttk.Checkbutton(bar, text=title, variable=var).pack(side="left")
        for v in (self.group, self.query, self.private, self.populated):
            v.trace_add("write", self.queue)
        actions = ttk.Frame(self)
        actions.pack(side="bottom", fill="x")
        button(actions, "Expand", lambda: self.expand(True))
        button(actions, "Collapse", lambda: self.expand(False))
        button(actions, "Copy value", self.copy)
        button(actions, "Copy row", lambda: self.copy(True))
        self.remove = button(actions, "Remove selected", self.remove_fields, "right")
        self.remove.state(["disabled"])
        tooltip(self.remove, "Remove the selected supported fields from the proposed copy.")
        self.full = details(self)
        self.bind("<Configure>", self.fit_details)
        self.view = table_area(self, (("Metadata group",180),("Tag",176),("Recorded value",282),
                                      ("Description",189),("Access",112)), True)
        self.view.bind("<<TreeviewSelect>>", self.select)
        self.view.bind("<Double-1>", self.inspect)
        self.view.bind("<Return>", self.inspect)
        self.view.bind("<Control-c>", lambda _: self.copy())
        self.view.bind("<Control-Shift-C>", lambda _: self.copy(True))

    def fit_details(self, event):
        self.full.configure(height=1 if event.height < 300*scale(self) else 3)

    def inspect(self, event):
        selected = self.selection()
        if not selected:
            return
        group, name, value, desc, access, key = selected[0]
        win = tk.Toplevel(self)
        win.title("Recorded value")
        win.transient(self.winfo_toplevel())
        win.geometry(f"{min(self.winfo_width(),840)}x{min(self.winfo_height()+100,540)}")
        label(win, f"{group}  /  {name}   ·   {access}", "Section.TLabel", padding=12).pack(fill="x")
        ttk.Button(win, text="Close", command=win.destroy).pack(side="bottom", pady=5)
        text = details(win)
        text.master.pack_configure(fill="both", expand=True)
        text.configure(height=1)
        text.pack_configure(fill="both", expand=True)
        show_text(text, value)
        win.bind("<Escape>", lambda _: win.destroy())
        text.focus_set()
        return "break"

    def expand(self, state):
        for group in self.view.get_children():
            self.view.item(group, open=state)

    def cancel(self, *_):
        if self.pending:
            self.after_cancel(self.pending)
            self.pending = None

    def queue(self, *_):
        if self.tab.view != "All metadata":
            return
        if self.pending:
            self.after_cancel(self.pending)
        self.pending = self.after(90, self.populate)

    def populate(self):
        if self.pending:
            self.after_cancel(self.pending)
            self.pending = None
        view, snap = self.view, self.tab.snapshot
        view.delete(*view.get_children())
        self.rows.clear()
        self.select()
        if not snap:
            return
        query = self.query.get().casefold().strip()
        selected = self.group.get()
        groups = {}
        view.tag_configure("private", foreground=palette(self).danger)
        view.tag_configure("group", background=palette(self).selected, foreground=palette(self).success)
        iterator = iter(snap.rows)

        def chunk():
            self.pending = None
            for i in range(150):
                row = next(iterator, None)
                if row is None:
                    if not self.rows:
                        show_text(self.full, snap.warning or "No tags match these filters.")
                    return
                group, name, value = row
                family = group.split(":")[0]
                reason = privacy(name, group)
                if (selected not in ("All groups", family) or self.private.get() and not reason
                        or self.populated.get() and not value.strip()):
                    continue
                desc = description(name)
                value = binary_summary(value)
                if query and not any(query in s.casefold() for s in (group, name, desc, value)):
                    continue
                if group not in groups:
                    groups[group] = view.insert("", "end", text=group[:140], open=True, tags=("group",))
                highlight = reason and (self.tab.highlight.get() or self.private.get())
                access = "Editable" if row in snap.links and not snap.blocked else "Read-only"
                item = view.insert(groups[group], "end", text="Personal" if highlight else "",
                                   values=(name[:180], value[:350].replace("\n"," "), desc[:150], access),
                                   tags=("private",) if highlight else ())
                self.rows[item] = group, name, value, desc, access, snap.links.get(row)
            self.pending = self.after(1, chunk)
        chunk()

    def selection(self):
        return [self.rows[s] for s in self.view.selection() if s in self.rows]

    def select(self, *_):
        rows = self.selection()
        enabled = bool(rows) and all(r[4] == "Editable" and r[5] in self.tab.fields for r in rows)
        self.remove.state(["!disabled"] if enabled else ["disabled"])
        if rows:
            group, name, value, desc, access, key = rows[0]
            reason = privacy(name, group) if self.tab.highlight.get() or self.private.get() else ""
            show_text(self.full, f"{group}  /  {name}   ·   {access}   {reason}\n{value}")
        else:
            show_text(self.full, "Select a tag to read its full value.")

    def copy(self, row=False):
        selected = self.selection()
        if selected:
            self.clipboard_clear()
            self.clipboard_append("\n".join("\t".join(r[:5]) if row else r[2] for r in selected))
        return "break"

    def remove_fields(self):
        tab = self.tab
        if tab.busy or tab.form_open or tab.preset_open or tab.snapshot.blocked:
            tab.status.set("Finish the open form or check the source before removing fields.")
            return
        before = tab.fields.copy()
        for row in self.selection():
            tab.fields.pop(row[5], None)
        tab.update_associations(before)
        tab.refresh()
        tab.show_view("Edit metadata")
        tab.review_changes()


class Viewer:
    """Presentation mixin for EditTab. Switching sections never closes a draft."""
    def build_viewer(self, scrolling_panel):
        self.snapshot = None
        self.highlight = tk.BooleanVar(self)
        self.view = "Overview"
        self.switcher = ttk.Frame(self, style="Panel.TFrame", padding=(10, 1))
        self.switcher.grid(row=0, column=0, sticky="ew")
        self.views = {name: button(self.switcher, name, lambda n=name: self.show_view(n))
                      for name in ("Overview", "All metadata", "Edit metadata")}
        self.top_actions = ttk.Frame(self.switcher, style="Panel.TFrame")
        self.top_actions.pack(side="right")
        self.summary_page = ttk.Frame(self, padding=(12, 8))
        self.summary_page.columnconfigure(0, weight=11, uniform="split")
        self.summary_page.columnconfigure(1, weight=10, uniform="split")
        self.summary_page.rowconfigure(0, weight=1)
        self.photo = photo_panel(self.summary_page, self.jobs)
        self.photo.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self.photo.message = "Open or drop a JPEG, PNG or HEIC to inspect it locally."
        self.info = scrolling_panel(self.summary_page)
        self.info.grid(row=0, column=1, sticky="nsew")
        self.expanded_groups = {"Camera and device", "Location"}
        self.technical = Inspector(self)
        self.source_actions = ttk.Frame(self, style="Panel.TFrame", padding=(10, 4))
        self.view_open = button(self.source_actions, "Open photo…", self.open_photo, style="Flat.TButton")
        self.sensitive = ttk.Checkbutton(self.source_actions, text="Privacy highlights",
                                         variable=self.highlight, command=self.highlight_changed)
        self.sensitive.pack(side="left", padx=6)
        self.clear_copy = button(self.source_actions, "Clear all metadata", self.clean_source, "right")
        tooltip(self.clear_copy, "Open in Quick Clean with applied visual edits. Save a separate copy without metadata.")
        self.to_redact = button(self.source_actions, "Redact image", lambda: self.transfer("redact"), "right")
        tooltip(self.to_redact, "Open the source pixels in Redact & Clean. Metadata drafts stay here.")
        self.note = tk.StringVar(self)
        self.warning_label = label(self, "", width=1)
        fit_label(self.warning_label, self.note)
        tooltip(self.warning_label, self.note.get)
        self.show_view("Overview")
        self.winfo_toplevel().bind("<<AppearanceChanged>>", self.highlight_changed, add="+")

    def clean_source(self):
        self.transfer("quick")

    def transfer(self, target):
        if self.snapshot and not self.busy:
            self.winfo_toplevel().transfer_photo(target, self.path, self.binding)

    def highlight_changed(self, *_):
        if self.view == "Overview":
            self.draw_info()
        elif self.view == "All metadata":
            self.technical.populate()
        self.view_controls()

    def show_view(self, name):
        self.view = name
        self.technical.cancel()
        if name == "Edit metadata" and self.snapshot and not self.receipt:
            self.update_status()
        for key, w in self.views.items():
            w.configure(style="Selected.Nav.TButton" if key == name else "Small.TButton")
        for w in self.top_actions.winfo_children():
            w.destroy()
        for w in (self.edit_bar, self.body, self.source_actions, self.summary_page, self.technical):
            w.grid_remove()
        if name == "Edit metadata":
            self.edit_bar.grid()
            self.body.grid()
            button(self.top_actions, "Reset", self.reset_fields)
            button(self.top_actions, "Review changes", self.review_changes)
            if self.receipt:
                button(self.top_actions, "Compare", self.compare)
        else:
            self.source_actions.grid(row=1, column=0, sticky="ew")
            page = self.summary_page if name == "Overview" else self.technical
            page.grid(row=2, column=0, sticky="nsew")
            self.highlight_changed()
        self.view_controls()

    def view_controls(self):
        for w in (self.clear_copy, self.to_redact):
            w.state(["!disabled"] if self.snapshot and not self.busy else ["disabled"])
        self.view_open.state(["disabled"] if self.busy else ["!disabled"])
        if self.snapshot:
            snap = self.snapshot
            if snap.blocked:
                self.save.state(["disabled"])
            msg = snap.blocked or snap.warning
            if self.view == "Edit metadata" and not snap.strict and not snap.blocked:
                msg = msg or "Only proposed fields will be written. Other tags are dropped and JPEG output is re-encoded."
            msg = " ".join(filter(None, (msg, snap.omitted)))
            notice = self.visual_notice()
            if notice:
                msg = " · ".join(filter(None, (notice, msg)))
            if self.visual_problem:
                self.save.state(["disabled"])
            self.warning_label.configure(foreground=palette(self).danger if snap.blocked or snap.notices else palette(self).muted)
            self.note.set(msg)
            if msg:
                self.warning_label.grid(row=3, column=0, sticky="ew", padx=12, pady=2)
            else:
                self.warning_label.grid_remove()
        if self.receipt and self.view == "Edit metadata" and len(self.top_actions.winfo_children()) < 3:
            button(self.top_actions, "Compare", self.compare)

    def toggle_group(self, name):
        self.expanded_groups.symmetric_difference_update({name})
        self.draw_info(name)

    def draw_info(self, focus=None):
        body = self.info.inner
        for w in body.winfo_children():
            w.destroy()
        snap = self.snapshot
        if not snap:
            label(body, "Inspect a photo", "Section.TLabel").pack(anchor="w", padx=16, pady=(18,6))
            label(body, "View embedded details before deciding what to share.",
                  "Muted.Panel.TLabel", wraplength=230).pack(anchor="w", padx=16)
            return
        colors = palette(self)
        box = ttk.Frame(body, style="Panel.TFrame", padding=(12,10,4,8))
        box.pack(fill="x")
        clipped(box, snap.path.name, "Section.TLabel").pack(fill="x")
        prefix = "Original · " if self.revision.plan else ""
        label(box, f"{prefix}{snap.format}   ·   {snap.dimensions}", "Muted.Panel.TLabel").pack(anchor="w")
        if not snap.categories and not snap.warning:
            label(box, NO_TAGS, "Muted.Panel.TLabel", wraplength=220).pack(anchor="w", pady=5)
        for name, rows in snap.overview():
            if not rows and not self.highlight.get():
                continue
            opened = name in self.expanded_groups
            ttk.Separator(box).pack(fill="x", pady=(5,0))
            btn = ttk.Button(box, text=name, compound="left", style="Section.Tool.TButton",
                             image=icon(self, "chevron-down" if opened else "chevron-right", size=13),
                             command=lambda n=name: self.toggle_group(n))
            btn.pack(fill="x")
            if focus == name:
                btn.focus_set()
            if not opened:
                continue
            if not rows:
                rows = [("Status", "Could not confirm" if snap.warning else "Not detected", "")]
            grid = ttk.Frame(box, style="Panel.TFrame")
            grid.pack(fill="x", padx=(9,2))
            grid.columnconfigure(0, weight=2, uniform="v")
            grid.columnconfigure(1, weight=3, uniform="v")
            previous_reason = None
            for i, (key, value, tag) in enumerate(rows):
                reason = privacy(tag) if self.highlight.get() else ""
                left = label(grid, key, "Muted.Panel.TLabel", justify="left", anchor="nw")
                left.grid(row=i, column=0, sticky="new", pady=3, padx=(0,5))
                shown = value if len(value) < 260 else value[:240]+"… (see All metadata)"
                if reason:
                    shown = "Personal · " + shown
                    if reason != previous_reason:
                        shown += "\n" + reason
                previous_reason = reason
                right = label(grid, shown, anchor="nw", justify="left",
                              foreground=colors.danger if reason else colors.text)
                right.grid(row=i, column=1, sticky="new", pady=3)
                for w in (left, right):
                    w.bind("<Configure>", lambda e: e.widget.configure(wraplength=max(50, e.width-4)))
        self.info.enable_children()

    def reset_fields(self):
        if not self.snapshot or self.busy:
            return
        from ui_common import confirm_discard
        if not confirm_discard(self, "Reset fields", "Restore the original supported values and close any draft?", "Reset"):
            return
        if self.form_open:
            self.close_form()
        if self.preset_open:
            self.close_presets()
        self.fields = self.original_fields.copy()
        self.place = None
        self.retained.clear()
        self.refresh()

    def clear_section(self, keys):
        if self.busy or self.form_open or self.preset_open:
            return
        before = self.fields.copy()
        for key in keys:
            self.fields.pop(key, None)
        self.update_associations(before)
        self.refresh()

    def compare(self):
        if self.receipt and not self.busy:
            item = self.receipt
            self.winfo_toplevel().compare_photos(self.path, self.binding, item.destination, item.sha256)

    def review_changes(self, confirm=False):
        if self.busy or not self.snapshot:
            return False
        try:
            fields = self.fields_for_save()
        except ValueError as error:
            self.status.set(str(error))
            return False
        return comparison_window(self, self.snapshot, fields, confirm=confirm)


def comparison_window(parent, snap, fields, *, output=None, confirm=False, inspect=None):
    """Compare logical supported values separately from the discarded source tags."""
    win = tk.Toplevel(parent)
    win.transient(parent.winfo_toplevel())
    win.title("Before and after" if output else "Review changes")
    width = min(round(976*scale(win)), win.winfo_screenwidth()-36)
    height = min(round(648*scale(win)), win.winfo_screenheight()-88)
    win.geometry(f"{width}x{height}")
    bar = ttk.Frame(win, padding=(16,12), style="Panel.TFrame")
    bar.pack(fill="x")
    title = "Verified copy  ·  Before and after" if output else "Review the proposed copy"
    label(bar, title, "Section.TLabel", foreground=palette(win).success).pack(anchor="w")
    for title, item in (("Source", snap), ("Saved copy", output)):
        if item:
            size = f"{item.length:,} bytes" if not getattr(item.path, "memory", False) else "Clipboard pixels"
            clipped(bar, f"{title}    {item.path.name}   ·   {item.dimensions}   ·   {size}").pack(fill="x", pady=2)
    wrap = max(280, width-60)
    cats = ", ".join(snap.categories) or ("Unconfirmed" if snap.warning else NO_TAGS)
    label(bar, "Detected in source   ·   "+cats, "Muted.Panel.TLabel", wraplength=wrap).pack(anchor="w", pady=(5,0))
    warning = snap.warning or (output.warning if output else "")
    if warning:
        label(bar, warning[:280], wraplength=wrap, foreground=palette(win).danger).pack(anchor="w")
    if snap.omitted:
        label(bar, snap.omitted, "Muted.Panel.TLabel", wraplength=wrap).pack(anchor="w")
    if not output:
        label(bar, "Only proposed fields are written. Read-only source tags cannot be selectively retained."
              + (" JPEG output will be re-encoded." if not snap.strict else "")
              + (" GPS is saved to at most 10 decimal places." if snap.coordinates else ""),
              wraplength=wrap).pack(anchor="w", pady=(5,0))
    foot = ttk.Frame(win, padding=10)
    foot.pack(side="bottom", fill="x")
    accepted = False
    def accept():
        nonlocal accepted
        accepted = True
        win.destroy()
    if confirm:
        button(foot, "Save this copy", accept, "right", "Primary.TButton")
    if inspect:
        button(foot, "Inspect saved copy", lambda: (win.destroy(), inspect()), "right", "Primary.TButton")
    cancel = button(foot, "Cancel" if confirm else "Close", win.destroy, "right")
    body = ttk.Frame(win, padding=(12,8))
    body.pack(fill="both", expand=True)
    originals = dict(snap.fields)
    # The viewer can display more significant digits than the writer accepts.
    # Show precision loss, including for a selective edit that keeps GPS.
    if not snap.strict:
        for tag, key in (("GPSLatitude", "GPS latitude"), ("GPSLongitude", "GPS longitude")):
            if key in originals and tag in snap.coordinates:
                originals[key] = snap.coordinates[tag]
    rows = list(changes(originals, fields))
    for group, tag, value in snap.excluded:
        rows.append((group.split(":")[0]+" / "+tag, binary_summary(value), "—",
                     "Removed" if output else "Read-only · omitted"))
    counts = Counter(row[-1] for row in rows)
    ttk.Label(body, text="    ·    ".join(f"{k}  {n}" for k,n in counts.items()) or
              "No additional fields to compare.", style="Muted.TLabel").pack(anchor="w", pady=(0,6))
    full = details(body)
    full.configure(height=2)
    view = table_area(body, (("Field",190),("Original value",240),
                             ("Saved value" if output else "Proposed value",240),("Change",145)))
    view.tag_configure("Removed", foreground=palette(win).danger)
    view.tag_configure("Added", foreground=palette(win).success)
    view.tag_configure("Modified", background=palette(win).selected)
    def populate(start=0):
        for i in range(start, min(start+150, len(rows))):
            row = rows[i]
            view.insert("", "end", iid=str(i), values=[x[:200].replace("\n"," ") for x in row], tags=(row[-1],))
        if start+150 < len(rows):
            win.after(5, lambda: populate(start+150))
    populate()
    def display(_):
        if view.selection():
            show_text(full, "\n".join(rows[int(view.selection()[0])]))
    view.bind("<<TreeviewSelect>>", display)
    win.bind("<Escape>", lambda _: win.destroy())
    paint_classic(win)
    cancel.focus_set()
    if not output:
        win.grab_set()
        win.wait_window()
    return accepted
# SPDX-License-Identifier: MPL-2.0
