"""Shared native controls and the embedded metadata inspector."""

import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageTk

from appearance import icon, palette, scale
from ui_text import ValueTable, balloon, fit_label, readonly_keys

from inspector import all_metadata

display_scale = scale


def style_window(root):
    root.title("PhotoPrivacy")
    factor = display_scale(root)
    width = min(round(1200 * factor), root.winfo_screenwidth() - 20)
    height = min(round(780 * factor), root.winfo_screenheight() - round(72 * factor))
    root.geometry(f"{width}x{height}")
    # Keep the compact toolbars usable at high DPI while allowing 1280x720 at 200%.
    root.minsize(min(width, max(660, round(640*factor))),
                 min(height, max(435, round(340*factor))))


def confirm_discard(parent, title, message, action):
    """Ask before dropping session edits, with keyboard focus on the safe action."""
    return unsaved_choice(parent, message, title=title, save_label=None, discard_label=action) == "discard"


def unsaved_choice(parent, message, *, save_label="Save a copy", discard_label="Discard changes",
                   title="Unsaved changes"):
    owner = parent.winfo_toplevel()
    window = tk.Toplevel(owner)
    window.withdraw()
    window.title(title)
    window.transient(owner)
    window.resizable(False, False)
    frame = ttk.Frame(window, style="Panel.TFrame", padding=20)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text=message, style="Panel.TLabel", wraplength=round(340*scale(parent)),
              justify="left").pack(anchor="w")
    actions = ttk.Frame(frame, style="Panel.TFrame")
    actions.pack(anchor="e", pady=(18,0))
    accepted = "cancel"
    def choose(result):
        nonlocal accepted
        accepted = result
        window.destroy()
    cancel = ttk.Button(actions, text="Cancel", command=window.destroy)
    cancel.pack(side="left", padx=(0,6))
    ttk.Button(actions, text=discard_label, command=lambda: choose("discard")).pack(side="left")
    if save_label:
        ttk.Button(actions, text=save_label, style="Primary.TButton",
                   command=lambda: choose("save")).pack(side="left", padx=(6, 0))
    window.bind("<Escape>", lambda _: window.destroy())
    window.update_idletasks()
    x = owner.winfo_rootx() + (owner.winfo_width() - window.winfo_reqwidth())//2
    y = owner.winfo_rooty() + (owner.winfo_height() - window.winfo_reqheight())//2
    window.geometry(f"+{max(0,x)}+{max(0,y)}")
    window.deiconify()
    window.grab_set()
    cancel.focus_set()
    parent.wait_window(window)
    return accepted


def tooltip(widget, text):
    """Mouse and keyboard hints without affecting the tool or the document."""
    timer = None
    popup = None
    def hide(_event=None):
        nonlocal timer, popup
        if timer is not None:
            widget.after_cancel(timer)
            timer = None
        if popup is not None:
            popup.destroy()
            popup = None
    def show():
        nonlocal timer, popup
        timer = None
        if not widget.winfo_viewable():
            return
        label = text() if callable(text) else text
        if not label:
            return
        top = widget.winfo_rooty()
        popup = balloon(widget, label, widget.winfo_rootx(), top, top + widget.winfo_height())
    def schedule(_event):
        nonlocal timer
        hide()
        timer = widget.after(650, show)
    widget.bind("<Enter>", schedule, add="+")
    widget.bind("<FocusIn>", schedule, add="+")
    for event in ("<Leave>", "<ButtonPress>", "<KeyPress>", "<FocusOut>", "<Unmap>", "<Destroy>"):
        widget.bind(event, hide, add="+")


def table(parent, columns, height=6):
    frame = ttk.Frame(parent)
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(0, weight=1)
    tree = ValueTable(frame, columns, height)
    scroll = ttk.Scrollbar(frame, command=tree.yview)
    def scrolling(first, last):
        scroll.set(first, last)
        tree.scrolled(first, last)
        overflow = float(first) > 0 or float(last) < 1
        if overflow and not scroll.winfo_manager():
            scroll.grid(row=0, column=1, sticky="ns")
        elif not overflow and scroll.winfo_manager():
            scroll.grid_remove()
    horizontal = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
    def scroll_across(first, last):
        horizontal.set(first, last)
        if float(first) > 0 or float(last) < 1:
            if not horizontal.winfo_manager():
                horizontal.grid(row=1, column=0, sticky="ew")
        elif horizontal.winfo_manager():
            horizontal.grid_remove()
    tree.configure(yscrollcommand=scrolling, xscrollcommand=scroll_across)
    tree.grid(row=0, column=0, sticky="nsew")
    return frame, tree


class Preview(ttk.Frame):
    def __init__(self, parent, jobs, *, editor=False):
        super().__init__(parent, style="Panel.TFrame")
        self.jobs = jobs
        self.editor = editor
        self.path = self.image = self.tk_image = self.request = self.binding = None
        self.rows = []
        self.generation = 0
        self.expanded = tk.BooleanVar()
        self.heading = tk.StringVar(value="Photo preview" if editor else "Output preview")
        self.resize_job = self.raster_request = self.raster_key = None
        bar = ttk.Frame(self, style="Panel.TFrame")
        self.header = bar
        bar.pack(fill="x", pady=(0, 5))
        ttk.Label(bar, textvariable=self.heading, style="Section.TLabel").pack(side="left")
        self.toggle = ttk.Checkbutton(bar, text="Show source tags", variable=self.expanded, command=self.switch)
        self.toggle.pack(side="right")
        tooltip(self.toggle, "Inspect metadata in the original file on disk. This does not change the outgoing fields.")
        self.canvas = tk.Canvas(self, background=palette(self).canvas, highlightthickness=0, width=1, height=1)
        self.canvas.control_label = "Photo preview" if editor else "Image editing canvas"
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _: self.draw())
        self.message = "Select a photo to preview it."
        self.details = ttk.Frame(self, style="Panel.TFrame")
        frame, self.tags = table(self.details, [("Group", 85), ("Tag", 82), ("Recorded value", 100), ("Access", 67)], 3)
        self.tags.full_value = self.tag_value
        self.tags.control_label = "Original metadata on disk"
        for key, minimum in zip(self.tags.display, (56, 46, 106, 65)):
            self.tags.column(key, minwidth=round(minimum*scale(self)))
        self.details.rowconfigure(0, weight=1)
        self.details.columnconfigure(0, weight=1)
        frame.grid(row=0, column=0, columnspan=2, sticky="nsew")
        self.tags.bind("<<TreeviewSelect>>", self.select_tag)
        self.value = tk.Text(self.details, width=1, height=3, wrap="char", font=("Segoe UI", 10),
                             relief="flat", padx=6, pady=4, state="disabled")
        self.value.grid(row=1, column=0, sticky="ew", pady=(4, 0))
        bar = ttk.Scrollbar(self.details, command=self.value.yview)
        bar.grid(row=1, column=1, sticky="ns", pady=(4, 0))
        self.value.configure(yscrollcommand=bar.set)
        self.details.bind("<Configure>", self.fit_inspector_value)
        readonly_keys(self.value)
        self.value.control_label = "Selected source tag"
        self.note = tk.StringVar()
        note = ttk.Label(self.details, style="Muted.TLabel")
        note.grid(row=2, column=0, columnspan=2, sticky="ew")
        fit_label(note, self.note)
        tooltip(note, self.note.get)
        self.toggle.state(["disabled"])
        self.bind("<Destroy>", self.cleanup_preview, add="+")
        self.winfo_toplevel().bind("<<AppearanceChanged>>", self.update_colors, add="+")

    def fit_inspector_value(self, event):
        rows = 2 if event.height < round(216 * scale(self)) else 3
        if int(self.value.cget("height")) != rows:
            self.value.configure(height=rows)

    def cleanup_preview(self, event):
        if event.widget is self and self.resize_job:
            self.after_cancel(self.resize_job)
            self.resize_job = None

    def update_colors(self, _event=None):
        p = palette(self)
        self.canvas.configure(background=p.canvas)
        self.value.configure(background=p.panel, foreground=p.text, highlightthickness=1,
                             selectbackground=p.selected, selectforeground=p.text,
                             highlightbackground=p.border, highlightcolor=p.accent)
        if self.editor:
            self.draw()

    def set_file(self, path, image=None, message="Reading photo…", *, binding=None):
        self.generation += 1
        self.binding = binding
        self.path, self.image, self.message = path, image, message
        self.raster_key = self.tk_image = None
        # The new raster can arrive after a hidden preview has been mapped again.
        # Remove the previous file or empty-state text before that first paint.
        self.canvas.delete("all")
        self.toggle.state(["!disabled"] if path else ["disabled"])
        self.switch()

    def draw(self):
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        if self.image is None:
            self.canvas.delete("all")
            self.canvas.create_image(w/2, h/2-24, image=icon(self,"image","#9CB2A7",38))
            self.canvas.create_text(w/2, h/2+17, text=self.message, width=max(120, w-30),
                                    fill="#D3E0D9", font=("Segoe UI", 10), justify="center")
        elif w > 5 and h > 5:
            factor = min(1, max(1,w-12)/self.image.width, max(1,h-12)/self.image.height)
            size = tuple(max(1, round(n*factor)) for n in self.image.size)
            key = (id(self.image), size)
            if self.tk_image is not None:
                self.canvas.coords("preview_image", w//2, h//2)
            if key == self.raster_key:
                return
            self.raster_key = key
            if self.resize_job:
                self.after_cancel(self.resize_job)
            if self.raster_request:
                self.raster_request.cancel()
            image = self.image
            def paint(raster):
                if key != self.raster_key or self.image is not image:
                    return
                self.tk_image = ImageTk.PhotoImage(raster, master=self)
                self.canvas.delete("all")
                self.canvas.create_image(self.canvas.winfo_width()//2, self.canvas.winfo_height()//2,
                                         image=self.tk_image, tags="preview_image")
            def resize():
                self.resize_job = None
                if key != self.raster_key:
                    return
                self.raster_request = self.jobs.run(
                    lambda: image.resize(size, Image.Resampling.LANCZOS,reducing_gap=2),
                    paint, lambda error: self.note.set(error) if key == self.raster_key else None)
            if size == image.size:
                self.resize_job = None
                paint(image)
            else:
                self.resize_job = self.after(25, resize)

    def switch(self):
        self.generation += 1
        if self.request:
            self.request.cancel()
        if self.expanded.get() and self.path:
            self.heading.set("Original file metadata")
            self.canvas.pack_forget()
            self.details.pack(fill="both", expand=True)
            self.tags.delete(*self.tags.get_children())
            self.rows = []
            self.select_tag()
            self.note.set("Reading embedded tags…")
            gen, path, binding = self.generation, self.path, self.binding
            def read_tags():
                if binding is None:
                    return all_metadata(path, include_binary=False)
                with binding.read(path):
                    return all_metadata(path, include_binary=False)
            self.request = self.jobs.run(read_tags,
                lambda data: self.show_tags(data) if gen == self.generation else None,
                lambda error: self.note.set(error) if gen == self.generation else None)
        else:
            self.heading.set("Opened photo" if self.editor else "Output preview")
            self.details.pack_forget()
            self.canvas.pack(fill="both", expand=True)
            self.draw()

    def show_tags(self, result):
        self.rows, notices = result
        editable = {"Title", "Description", "Creator", "Rights", "Subject", "DateTimeOriginal",
                    "GPSLatitude", "GPSLongitude", "Make", "Model", "LensModel", "Software"}
        generation = self.generation
        def insert(start):
            if generation != self.generation:
                return
            end = min(start+160, len(self.rows))
            for i in range(start,end):
                group, name, value = self.rows[i]
                writable = self.editor and ((group.startswith("XMP") and (name in editable or "XMP-pp" in group))
                                            or (group.startswith("EXIF") and name in editable))
                self.tags.insert("", "end", iid=str(i), values=(group,name,value[:160],"Editable" if writable else "Read-only"))
            if end < len(self.rows):
                self.after(1,insert,end)
            else:
                self.note.set(" · ".join(notices) if notices else f"{len(self.rows)} tags in the file on disk")
        insert(0)

    def tag_value(self, row, index):
        if index < 3 and int(row) < len(self.rows):
            return self.rows[int(row)][index]
        return self.tags.set(row, self.tags.fields[index])

    def select_tag(self, _event=None):
        selection = self.tags.selection()
        self.value.configure(state="normal")
        self.value.delete("1.0", "end")
        if selection:
            group, name, value = self.rows[int(selection[0])]
            self.value.insert("1.0", f"{group} · {name}\n{value}")
        self.value.configure(state="disabled")
# SPDX-License-Identifier: MPL-2.0
