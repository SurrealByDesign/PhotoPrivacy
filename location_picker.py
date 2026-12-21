"""Keyboard and mouse autocomplete backed by an entirely local place index."""

import tkinter as tk
from tkinter import ttk

import places
from appearance import palette, scale
from ui_text import ValueTable


class LocationSearch(ttk.Entry):
    """Keep input focus in the query field while a single anchored list is open."""

    def __init__(self, parent, jobs, choose, *, lookup=None,
                 empty_message="No matching places. Try another spelling or enter coordinates below.",
                 failed_message="Place search is unavailable. You can enter coordinates below."):
        self.text = tk.StringVar(parent)
        super().__init__(parent, name="place_query", textvariable=self.text, width=12)
        self.control_label = "Place search"
        self.jobs = jobs
        self.choose = choose
        self.lookup = lookup
        self.empty_message, self.failed_message = empty_message, failed_message
        self.accepted_text = ""
        self.shown_query = None
        self.rows = []
        self.generation = 0
        self.queued_arrows = 0
        self.timer = self.reposition = None
        self.running = self.waiting = None
        self.alive = True
        self.silent = False
        self.owner = self.winfo_toplevel()
        self.popup = tk.Frame(self.owner, name="place_dropdown", bd=0, highlightthickness=1)
        self.popup.columnconfigure(0, weight=1)
        self.popup.rowconfigure(0, weight=1)
        self.tree = ValueTable(self.popup, (("name", 80), ("area", 80), ("kind", 80)),
                               6, name="place_results", takefocus=False)
        for key, title in zip(self.tree.display, ("Place", "Region / country", "Type")):
            self.tree.heading(key, text=title, anchor="w")
            self.tree.column(key, anchor="w", minwidth=20, width=80)
        self.scroll = ttk.Scrollbar(self.popup, command=self.tree.yview, takefocus=False)
        self.tree.control_label = "Place suggestions"
        self.tree.configure(yscrollcommand=self.scrolled)
        self.notice = ttk.Label(self.popup, style="Muted.Panel.TLabel", padding=(10, 9), wraplength=260)
        self.keys = ttk.Label(self.popup, text="↑ ↓ Browse     Enter Select     Esc Close",
                              style="Muted.Panel.TLabel", padding=(8, 4))
        self.tree.bind("<ButtonRelease-1>", self.click, add="+")
        self.tree.bind("<Return>", self.confirm)
        self.tree.bind("<Escape>", self.escape)
        self.tree.bind("<<TreeviewSelect>>", self.describe_selection)
        for key, delta in (("Down", 1), ("Up", -1)):
            self.bind(f"<{key}>", lambda _, d=delta: self.browse(d))
        self.bind("<Return>", self.confirm)
        self.bind("<Escape>", self.escape)
        self.bind("<Button-1>", self.reopen)
        self.bind("<Tab>", lambda _: self.dismiss(), add="+")
        self.bind("<Unmap>", lambda _: self.dismiss(), add="+")
        self.bind("<Destroy>", self.dispose)
        self.text.trace_add("write", self.typed)
        self.ancestors = set()
        widget = self
        while widget is not None:
            self.ancestors.add(widget)
            if widget is self.owner:
                break
            widget = widget.master
        self.owner_bindings = []
        for event, handler in (("<Configure>", self.geometry_changed),
                               ("<ButtonPress-1>", self.click_outside),
                               ("<FocusIn>", self.focus_changed),
                               ("<<AppearanceChanged>>", self.retheme)):
            self.owner_bindings.append((event, self.owner.bind(event, handler, add="+")))
        self.retheme()

    def retheme(self, _event=None):
        colors = palette(self)
        self.popup.configure(background=colors.panel, highlightbackground=colors.border)

    def set(self, value):
        self.text.set(value)

    def display(self, value):
        """Replace the input only after explicit selection or a coordinate change."""
        self.dismiss()
        self.accepted_text = value
        self.silent = True
        try:
            self.set(value)
        finally:
            self.silent = False
        self.icursor("end")
        if value:
            self.selection_range(0, "end")
        self.xview_moveto(0)

    def dismiss(self):
        self.generation += 1
        self.waiting = None
        self.queued_arrows = 0
        if self.timer is not None:
            self.after_cancel(self.timer)
            self.timer = None
        if self.reposition is not None:
            self.after_cancel(self.reposition)
            self.reposition = None
        self.popup.place_forget()
        self.shown_query = None
        self.rows = []
        self.tree.delete(*self.tree.get_children())

    def typed(self, *_):
        if self.silent:
            return
        self.dismiss()
        value = self.text.get()
        query = value.strip()
        if query and value != self.accepted_text:
            self.timer = self.after(22, self.request, self.generation, query)

    def reopen(self, _event=None):
        if not self.popup.winfo_manager() and self.timer is None and self.get() != self.accepted_text:
            self.typed()

    def request(self, generation, query):
        self.timer = None
        if not self.alive or generation != self.generation or not self.winfo_viewable():
            return
        if self.running is not None:
            # Bound the queue during rapid typing, including a long-running earlier search.
            self.waiting = (generation, query)
            return
        lookup = self.lookup or places.search_places
        self.running = self.jobs.run(lambda: lookup(query),
                                     lambda rows: self.finished(generation, query, rows),
                                     lambda _: self.finished(generation, query, [], failed=True))

    def finished(self, generation, query, rows, failed=False):
        self.running = None
        if not self.alive:
            return
        if self.waiting is not None:
            latest = self.waiting
            self.waiting = None
            self.request(*latest)
            return
        if generation != self.generation or not self.winfo_viewable():
            return
        self.shown_query, self.rows = query, rows
        self.tree.delete(*self.tree.get_children())
        if rows:
            self.notice.grid_remove()
            for index, place in enumerate(rows):
                context = (place.country_code if place.context == place.kind else
                           place.context.removeprefix(place.kind + " · "))
                self.tree.insert("", "end", iid=str(index), values=(place.name, context, place.kind))
            self.tree.grid(row=0, column=0, sticky="nsew")
            self.scroll.grid(row=0, column=1, sticky="ns")
            self.keys.grid(row=1, column=0, columnspan=2, sticky="ew")
        else:
            self.tree.grid_remove()
            self.scroll.grid_remove()
            self.keys.grid_remove()
            text = self.failed_message if failed else self.empty_message
            self.notice.configure(text=text)
            self.notice.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.position()
        if self.rows and self.queued_arrows:
            index = self.queued_arrows - 1 if self.queued_arrows > 0 else len(self.rows) + self.queued_arrows
            self.highlight(index)
        self.queued_arrows = 0

    def geometry_changed(self, event):
        if event.widget in self.ancestors and self.popup.winfo_manager() and self.reposition is None:
            self.reposition = self.after_idle(self.position)

    def scrolled(self, first, last):
        self.scroll.set(first, last)
        self.tree.scrolled(first, last)

    def position(self):
        self.reposition = None
        if not self.winfo_viewable():
            self.dismiss()
            return
        # A clipped/scrolled-away field must not leave a detached menu on the canvas.
        center_y = self.winfo_rooty() + self.winfo_height() // 2
        for widget in self.ancestors:
            if not widget.winfo_rooty() <= center_y < widget.winfo_rooty() + widget.winfo_height():
                self.dismiss()
                return
        factor = scale(self)
        root_width, root_height = self.owner.winfo_width(), self.owner.winfo_height()
        edge = round(6 * factor)
        width = min(max(self.master.winfo_width(), round(464 * factor)), root_width - 2 * edge)
        x = self.winfo_rootx() - self.owner.winfo_rootx()
        x = max(edge, min(x, root_width - width - edge))
        top = self.winfo_rooty() - self.owner.winfo_rooty()
        bottom = top + self.winfo_height()
        below, above = root_height - bottom - edge, top - edge
        if self.rows:
            style = ttk.Style(self)
            row_height = int(style.lookup("Treeview", "rowheight") or round(30 * factor))
            # Query the native heading and text metrics so real Windows DPI controls the fit.
            heading = self.tree.winfo_reqheight() - int(self.tree.cget("height")) * row_height
            footer = self.keys.winfo_reqheight()
            wanted = min(7, len(self.rows)) * row_height + heading + footer + 2
            available = below if below >= min(wanted, 4 * row_height + heading + footer) else max(above, below)
            shown = max(1, min(7, len(self.rows), (available - heading - footer - 2) // row_height))
            self.tree.configure(height=shown)
            height = min(available, shown * row_height + heading + footer + 2)
            if len(self.rows) > shown:
                self.scroll.grid()
            else:
                self.scroll.grid_remove()
            usable = width - (self.scroll.winfo_reqwidth() if len(self.rows) > shown else 0) - 6
            for column, fraction in zip(self.tree.display, (.29, .53, .18)):
                self.tree.column(column, width=max(20, int(usable*fraction)))
            self.tree.request_fit()
        else:
            self.notice.configure(wraplength=max(80, width - 24))
            height = self.notice.winfo_reqheight() + 2
        y = bottom if height <= below else max(edge, top - height)
        self.popup.place(x=x, y=y, width=width, height=max(1, height))
        self.popup.lift()

    def browse(self, delta):
        if not self.rows:
            self.queued_arrows += delta
            if self.timer is None and self.running is None:
                self.request(self.generation, self.get().strip() if self.get() != self.accepted_text else "")
            return "break"
        selected = self.tree.selection()
        index = int(selected[0]) + delta if selected else (0 if delta > 0 else len(self.rows)-1)
        self.highlight(index)
        return "break"

    def highlight(self, index):
        iid = str(max(0, min(len(self.rows)-1, index)))
        self.tree.selection_set(iid)
        self.tree.focus(iid)
        self.tree.see(iid)

    def describe_selection(self, _event=None):
        selected = self.tree.selection()
        if selected and int(selected[0]) < len(self.rows):
            place = self.rows[int(selected[0])]
            self.keys.configure(text=f"{place.latitude}, {place.longitude}     Enter to select")
        else:
            self.keys.configure(text="↑ ↓ Browse     Enter Select     Esc Close")

    def confirm(self, _event=None):
        if self.rows and self.popup.winfo_manager():
            selected = self.tree.selection()
            self.choose(self.rows[int(selected[0]) if selected else 0])
            self.focus_set()
        return "break"

    def click(self, event):
        row = self.tree.identify_row(event.y)
        if row and self.tree.identify_region(event.x, event.y) in ("cell", "tree"):
            self.choose(self.rows[int(row)])
            self.focus_set()
        return "break"

    def escape(self, _event=None):
        pending = self.popup.winfo_manager() or self.timer is not None or self.running is not None
        if pending:
            self.dismiss()
            self.focus_set()
            return "break"

    def outside(self, widget):
        name = str(widget)
        return name != str(self) and name != str(self.popup) and not name.startswith(str(self.popup) + ".")

    def click_outside(self, event):
        if self.outside(event.widget):
            self.dismiss_if_active()

    def focus_changed(self, event):
        # Windows sends FocusIn to ancestors during an entry's first mapping.
        # The actual focus owner identifies whether focus really left the picker.
        if self.outside(event.widget) and self.outside(self.tk.call("focus", "-displayof", self)):
            self.dismiss_if_active()

    def dismiss_if_active(self):
        if self.popup.winfo_manager() or self.timer is not None or self.running is not None:
            self.dismiss()

    def dispose(self, event):
        if event.widget is self:
            self.alive = False
            self.dismiss()
            for sequence, binding in self.owner_bindings:
                self.owner.unbind(sequence, binding)
            self.popup.destroy()
# SPDX-License-Identifier: MPL-2.0
