"""Pixel-measured text and keyboard navigation for the desktop's flat lists."""

import tkinter as tk
import unicodedata
from tkinter import ttk

from appearance import palette, scale


def clusters(value):
    """Keep marks, emoji modifiers and joiner sequences with their base when eliding."""
    result = []
    regional = False
    for c in value:
        flag = "\U0001f1e6" <= c <= "\U0001f1ff"
        if result and (
            unicodedata.category(c).startswith("M")
            or c == "\u200d"
            or result[-1].endswith("\u200d")
            or "\U0001f3fb" <= c <= "\U0001f3ff"
            or (regional and flag)
        ):
            result[-1] += c
        else:
            result.append(c)
        regional = flag and not regional
    return result


def elide(text, width, measure, *, middle=True):
    """Fit a one-line display string. Always use the original for copying and processing."""
    text = str(text).replace("\r\n", " ").replace("\n", " ").replace("\r", " ").replace("\t", " ")
    if not text or width <= 0:
        return ""
    if measure(text) <= width:
        return text
    if measure("…") > width:
        return ""
    chars = clusters(text)

    def sample(count):
        end = count // 2 if middle else 0
        return "".join(chars[: count - end]) + "…" + ("".join(chars[-end:]) if end else "")

    low, high = 0, len(chars) - 1
    while low < high:
        n = (low + high + 1) // 2
        if measure(sample(n)) <= width:
            low = n
        else:
            high = n - 1
    return sample(low)


def fit_text(widget, text, width, *, style=None, middle=True):
    style = style or widget.cget("style") or widget.winfo_class()
    font = ttk.Style(widget).lookup(style, "font") or "TkDefaultFont"
    return elide(text, width, lambda v: widget.tk.call("font", "measure", font, v), middle=middle)


def fit_choices(box, limit=10):
    """Bound the native Tk popdown to the space above or below its field."""
    dpi = scale(box)
    top = box.winfo_rooty()
    below = box.winfo_screenheight() - top - box.winfo_height()
    room = max(top - round(10 * dpi), below - round(48 * dpi))
    line = max(round(24 * dpi), int(box.tk.call("font", "metrics", "TkTextFont", "-linespace")) + 4)
    box.configure(height=max(1, min(limit, (room - 6) // line)))


def fit_label(label, source, *, middle=False):
    """Keep the caller's StringVar intact, even when there is only space for a short label."""
    displayed = tk.StringVar(label)

    def refresh(*_):
        width = label.winfo_width()
        if width > 1:
            current = fit_text(label, source.get(), width - 5, middle=middle)
            if displayed.get() != current:
                displayed.set(current)

    label.configure(width=1, textvariable=displayed)
    token = source.trace_add("write", refresh)
    label.bind("<Configure>", refresh, add="+")
    label.bind("<Destroy>", lambda _: source.trace_remove("write", token), add="+")


def balloon(widget, text, x, top, bottom):
    """Position a hint within the screen without capturing focus or touching the clipboard."""
    p = palette(widget)
    win = tk.Toplevel(widget)
    win.withdraw()
    win.overrideredirect(True)
    win.attributes("-topmost", True)
    width = min(round(480 * scale(widget)), widget.winfo_screenwidth() - 48)
    label = tk.Label(
        win,
        text=text,
        background=p.text,
        foreground=p.panel,
        padx=9,
        pady=6,
        font=("Segoe UI", 9),
        wraplength=width,
        justify="left",
    )
    label.pack()
    limit = widget.winfo_screenheight() - 46
    if label.winfo_reqheight() > limit:
        label.configure(text=text[:250] + "…\nOpen the item to read the full value.")
    w, h = label.winfo_reqwidth(), label.winfo_reqheight()
    x = min(x, widget.winfo_screenwidth() - w - 4)
    y = bottom + 4 if bottom + h + 4 <= limit else top - h - 4
    win.geometry(f"+{max(0, x)}+{max(0, min(y, limit - h))}")
    win.deiconify()
    return win


def list_keys(tree):
    def go(event):
        if event.state & 0x0D:  # Keep native Shift/Ctrl selection gestures.
            return
        rows = tree.get_children()
        if rows:
            row = rows[0 if event.keysym == "Home" else -1]
            tree.focus(row)
            tree.selection_set(row)
            tree.see(row)
        return "break"

    for sequence in ("<Home>", "<End>"):
        tree.bind(sequence, go, add="+")


def readonly_keys(widget):
    """Tab leaves a read-only text area. Standard text navigation and copy remain available."""

    def traverse(event):
        target = widget.tk_focusPrev() if event.state & 1 else widget.tk_focusNext()
        if target is not None:
            target.focus_set()
        return "break"

    def select(_event):
        widget.tag_add("sel", "1.0", "end-1c")
        return "break"

    widget.configure(takefocus=True, exportselection=False)
    widget.bind("<Tab>", traverse)
    widget.bind("<Shift-Tab>", traverse)
    widget.bind("<Control-a>", select)


def show_information(tree, title, sections, *, error=None):
    """A selectable, scrollable view, opened only by the user. No implicit clipboard access."""
    owner = tree.winfo_toplevel()
    win = tk.Toplevel(owner, name="file_details")
    win.withdraw()
    win.title(title)
    win.transient(owner)
    p = palette(tree)
    factor = scale(tree)
    width = min(round(632 * factor), owner.winfo_screenwidth() - 42)
    height = min(round(456 * factor), owner.winfo_screenheight() - round(90 * factor))
    win.minsize(min(width, round(382 * factor)), min(height, round(230 * factor)))
    frame = ttk.Frame(win, style="Panel.TFrame", padding=14)
    frame.pack(fill="both", expand=True)
    frame.rowconfigure(1, weight=1)
    frame.columnconfigure(0, weight=1)
    ttk.Label(frame, text=title, style="Section.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 10))
    body = tk.Text(
        frame,
        name="details",
        width=1,
        height=2,
        relief="flat",
        wrap="word",
        font=("Segoe UI", 10),
        background=p.panel,
        foreground=p.text,
        padx=9,
        pady=6,
        highlightthickness=2,
        highlightbackground=p.border,
        highlightcolor=p.accent,
        selectbackground=p.selected,
        selectforeground=p.text,
    )
    bar = ttk.Scrollbar(frame, command=body.yview)
    body.configure(yscrollcommand=bar.set)
    body.grid(row=1, column=0, sticky="nsew")
    bar.grid(row=1, column=1, sticky="ns")
    body.tag_configure("key", font=("Segoe UI Semibold", 10), foreground=p.muted, spacing3=2)
    body.tag_configure("reason", foreground=p.danger)
    for index, (label, value) in enumerate(sections):
        if index:
            body.insert("end", "\n\n")
        body.insert("end", label + "\n", "key")
        body.insert("end", value, "reason" if error and value == error else ())
    body.mark_set("insert", "1.0")
    body.configure(state="disabled")
    readonly_keys(body)
    body.control_label = "Original photograph and file details"
    actions = ttk.Frame(frame, style="Panel.TFrame")
    actions.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(12, 0))

    def close(_event=None):
        win.destroy()
        if tree.winfo_viewable():
            tree.focus_set()
        return "break"

    if error:

        def copy():
            try:
                owner.clipboard_clear()
                owner.clipboard_append(error)
                copy_button.configure(text="Error copied")
            except tk.TclError:
                copy_button.configure(text="Copy failed · Retry")

        copy_button = ttk.Button(actions, text="Copy error", command=copy)
        copy_button.pack(side="left")
    ttk.Button(actions, text="Close", command=close).pack(side="right")
    win.bind("<Escape>", close)
    win.protocol("WM_DELETE_WINDOW", close)
    win.geometry(f"{width}x{height}")
    win.update_idletasks()
    x = owner.winfo_rootx() + (owner.winfo_width() - width) // 2
    y = owner.winfo_rooty() + (owner.winfo_height() - height) // 2
    win.geometry(f"+{max(0, x)}+{max(0, y)}")
    win.deiconify()
    win.grab_set()
    body.focus_set()
    return win


def cell_tips(tree, content):
    """Dwell on one cell to read its unabridged text, including a folder's full path."""
    active = timer = popup = None

    def clear(_event=None):
        nonlocal active, timer, popup
        if timer is not None:
            tree.after_cancel(timer)
        if popup is not None:
            popup.destroy()
        active = timer = popup = None

    def show():
        nonlocal timer, popup
        timer = None
        row, col = active
        if not tree.winfo_viewable() or not tree.exists(row):
            return
        box = tree.bbox(row, col)
        if not box:
            return
        value = content(row, col)
        if value:
            x, y, _, height = box
            top = tree.winfo_rooty() + y
            popup = balloon(tree, value, tree.winfo_rootx() + x, top, top + height)

    def motion(event):
        nonlocal active, timer
        row = tree.identify_row(event.y)
        column = tree.identify_column(event.x)
        if not row or not column or event.state & 0x100:
            clear()
        elif active != (row, column):
            clear()
            active = row, column
            timer = tree.after(560, show)

    tree.bind("<Motion>", motion, add="+")
    for event in (
        "<Leave>",
        "<ButtonPress>",
        "<KeyPress>",
        "<MouseWheel>",
        "<Unmap>",
        "<Destroy>",
        "<FocusOut>",
        "<Configure>",
        "<<TreeviewSelect>>",
    ):
        tree.bind(event, clear, add="+")
    return clear


class ValueTable(ttk.Treeview):
    """Store exact values separately from width-dependent text for visible rows only."""

    def __init__(self, parent, columns, height, *, name=None, takefocus=True):
        self.fields = tuple(name for name, _ in columns)
        self.display = tuple(f"shown{i}" for i in range(len(columns)))
        super().__init__(
            parent,
            name=name,
            columns=self.fields + self.display,
            displaycolumns=self.display,
            show="headings",
            selectmode="browse",
            height=height,
            takefocus=takefocus,
        )
        self.job = None
        self.last_range = None
        self.full_value = lambda row, index: self.set(row, self.fields[index])
        factor = scale(self)
        for i, (title, width) in enumerate(columns):
            self.heading(self.display[i], text=title, anchor="w")
            self.column(self.display[i], width=round(width * factor), minwidth=round(45 * factor), anchor="w")
        self.bind("<Configure>", self.request_fit, add="+")
        self.bind("<Map>", self.request_fit, add="+")
        self.bind("<ButtonRelease-1>", self.request_fit, add="+")
        self.bind("<Destroy>", self._stop, add="+")
        list_keys(self)
        self.close_tip = cell_tips(self, self.hint)

    def hint(self, row, col):
        index = int(col[1:]) - 1
        if 0 <= index < len(self.fields):
            return self.full_value(row, index)

    def insert(self, parent, index, iid=None, **kw):
        original = tuple(kw["values"])
        kw["values"] = original + original
        item = super().insert(parent, index, iid, **kw)
        self.request_fit()
        return item

    def update_value(self, row, field, text):
        self.set(row, field, text)
        self.request_fit()

    def _stop(self, _event):
        if self.job is not None:
            self.after_cancel(self.job)
            self.job = None

    def request_fit(self, _event=None):
        if self.job is None:
            self.job = self.after_idle(self.fit_rows)

    def scrolled(self, first, last):
        if (first, last) != self.last_range:
            self.last_range = (first, last)
            self.close_tip()
            self.request_fit()

    def fit_rows(self):
        self.job = None
        if not self.winfo_ismapped():
            return
        font = ttk.Style(self).lookup("Treeview", "font") or "TkDefaultFont"
        widths = [self.column(k, "width") - 10 for k in self.display]
        # Reuse measurements within this repaint only. Never keep a cache of former paths.
        fitted = {}

        def measure(value):
            return self.tk.call("font", "measure", font, value)

        stride = max(1, int(ttk.Style(self).lookup("Treeview", "rowheight") or 20))
        height = self.winfo_height()
        visible = []
        for y in (*range(2, height, stride), height - 2):
            row = self.identify_row(y)
            if row and (not visible or row != visible[-1]):
                visible.append(row)
        if not visible:
            return
        # Tk may supply a bounding box for the next row at the bottom boundary.
        # Prepare both neighbors for a one-line scroll as well.
        for row in (self.prev(visible[0]), *visible, self.next(visible[-1])):
            if not row:
                continue
            for i, (field, key) in enumerate(zip(self.fields, self.display)):
                raw = self.set(row, field)
                cache_key = (i, raw)
                if cache_key not in fitted:
                    fitted[cache_key] = elide(
                        raw, widths[i], measure, middle=not (field == "Status" and raw.startswith("Failed"))
                    )
                value = fitted[cache_key]
                if value != self.set(row, key):
                    self.set(row, key, value)
# SPDX-License-Identifier: MPL-2.0
