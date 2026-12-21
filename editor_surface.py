"""Tk editing viewport. Gestures and undo operations use oriented, full-resolution pixels."""

import math
import tkinter as tk
from dataclasses import dataclass
from tkinter import ttk

from PIL import Image, ImageDraw, ImageFilter, ImageTk

from appearance import palette
from cropping import image_boundary
from editing import BlurBrush, BlurRect, Brush, Crop, EditHistory, Rectangle, Rotate, Stamp
from fields import PhotoError
from ink_picker import choose_ink
from ui_common import Preview, tooltip


@dataclass
class Area:
    tool: str
    box: tuple | None = None
    color: str = "#000000"
    strength: int = 10
    previous_view: tuple | None = None


@dataclass(frozen=True)
class PreparedPhoto:
    source: Image.Image
    image: Image.Image | None
    history: EditHistory
    error: str = ""


class EditorPreview(Preview):
    def __init__(self, parent, jobs, changed):
        self.changed = changed
        self.histories = {}
        self.areas = {}
        self.views = {}
        self.source = None
        self.tool = "rectangle"
        self.busy = self.reviewing = False
        self._scale = self._center = None
        self._drag = self._stroke = self._pan = None
        self._space = False
        self._tile = self._blurred = self._overlay = None
        self._refresh = None
        self._layout_job = None
        self._draw_job = None
        self._finish_resize = None
        self._render_id = 0
        self._sharp_pending = self._sharp_job = None
        self._last_custom = "#2467a5"
        self._swatch_state = None
        self._context_layout = None
        self._cursor_kind = "crosshair"
        self._cursor_items = None
        super().__init__(parent, jobs)
        self.message = "Open photos or drop them here"
        self.canvas.configure(background=palette(self).canvas, takefocus=True, cursor="crosshair")
        self.header.configure(style="Panel.TFrame", padding=(8, 4))
        self.header.pack_configure(pady=0)
        # Consolidate the source inspector and current tool controls in a single strip.
        self.header_title = next(w for w in self.header.winfo_children() if isinstance(w, ttk.Label))
        self.header_title.pack_forget()
        self.zoom_text = tk.StringVar(self, "Fit")
        self.color = tk.StringVar(self, "#000000")
        self.diameter = tk.IntVar(self, 36)
        self.stamp_width = tk.IntVar(self, 80)
        self.stamp_height = tk.IntVar(self, 60)
        self.stamp_shape = tk.StringVar(self, "Circle")
        self.blur_mode = tk.StringVar(self, "Brush")
        self.strength = tk.IntVar(self, 10)
        self.dimensions = tk.StringVar(self)
        # The workspace toolbar invokes this same crop command.
        self.crop = ttk.Button(self.header, text="Crop", command=self.start_crop)
        self.tools = ttk.Frame(self.header, style="Panel.TFrame")
        self.option_lines = []
        self.visible_options = ()
        self.line_layout = None
        self.tools.bind("<Configure>", lambda _: self.queue_options())
        self.option_widgets()
        self.canvas.bind("<ButtonPress-1>", self.press)
        self.canvas.bind("<Configure>", self.resize_view)
        self.canvas.bind("<B1-Motion>", self.motion)
        self.canvas.bind("<ButtonRelease-1>", self.release)
        self.canvas.bind("<Motion>", self.hover)
        self.canvas.bind("<Leave>", lambda _: self.hide_cursor())
        self.canvas.bind("<Enter>", self.enter_canvas)
        self.canvas.bind("<MouseWheel>", self.wheel)
        self.canvas.bind("<ButtonPress-2>", self.pan_start)
        self.canvas.bind("<B2-Motion>", self.pan_move)
        self.canvas.bind("<ButtonRelease-2>", self.pan_end)
        self.canvas.bind("<KeyPress-space>", self.space_down)
        self.canvas.bind("<KeyRelease-space>", self.space_up)
        self.canvas.bind("<FocusOut>", self.space_up)
        self.canvas.bind("<Return>", lambda _: self.apply_current())
        self.bind("<Destroy>", self.discard_scheduled_draw, add="+")
        self.theme_root = self.winfo_toplevel()
        self.theme_binding = self.theme_root.bind("<<AppearanceChanged>>", self.theme_changed, add="+")
        self.color.trace_add("write", self.refresh_swatches)
        self.controls()

    def option_widgets(self):
        self.ink = ttk.Frame(self.tools, style="Panel.TFrame")
        ttk.Label(self.ink, text="Fill", style="Panel.TLabel").pack(side="left", padx=(0, 6))
        self.swatches = {}
        self.swatch_images = []
        for name, value in (("Black", "#000000"), ("White", "#ffffff"), ("Custom…", None)):
            def select(v=value):
                if v is None:
                    self.choose_color()
                else:
                    self.color.set(v)
                    self.option_changed()
            button = ttk.Button(self.ink, text=name, width=0, compound="left", style="Flat.TButton", command=select)
            button.pack(side="left", padx=(0, 2))
            self.swatches[value] = button
            tooltip(button, f"Use {name.lower()} opaque ink." if value else "Choose a custom opaque redaction color.")
        self.custom = self.swatches[None]
        self.refresh_swatches()
        self.brush_options = self.number("Diameter", self.diameter, 2048, slider=True)
        self.width_options = self.number("Diameter", self.stamp_width, 4096)
        self.height_options = self.number("Height", self.stamp_height, 4096)
        self.strength_options = self.number("Strength", self.strength, 128, slider=True)
        self.shape_options = self.choices("Shape", self.stamp_shape, ("Circle", "Rectangle"))
        self.blur_options = self.choices("Mode", self.blur_mode, ("Brush", "Rectangle"))
        self.hint = ttk.Label(self.tools, textvariable=self.heading, style="Panel.TLabel")
        self.actions = ttk.Frame(self.tools, style="Panel.TFrame")
        self.apply = ttk.Button(self.actions, text="Apply", style="Primary.TButton", command=self.apply_current)
        self.cancel = ttk.Button(self.actions, text="Cancel", style="Small.TButton", command=self.cancel_current)
        self.reset = ttk.Button(self.actions, text="Reset crop", style="Small.TButton", command=self.reset_crop)
        tooltip(self.apply, "Apply the selection (Enter).")
        tooltip(self.cancel, "Discard this draft (Esc).")
        self.area_size = ttk.Label(self.actions, textvariable=self.dimensions, style="Panel.TLabel", width=15)
        self._option_layout = None

    def refresh_swatches(self, *_):
        chosen = self.color.get().lower()
        p = palette(self)
        size = max(14, round(self.winfo_fpixels("12p")))
        signature = chosen, p.panel, p.text, size
        if signature == self._swatch_state:
            return
        self._swatch_state = signature
        if chosen not in ("#000000", "#ffffff"):
            self._last_custom = chosen
        images = []
        for value, button in self.swatches.items():
            shade = value or self._last_custom
            active = (value == chosen) if value else chosen not in ("#000000", "#ffffff")
            image = Image.new("RGBA", (64, 64))
            d = ImageDraw.Draw(image)
            d.ellipse((4, 4, 59, 59), fill=shade, outline="#84948c", width=4)
            rgb = tuple(int(shade[i:i+2], 16) for i in (1, 3, 5))
            luminance = sum(a*b for a, b in zip(rgb, (.2126, .7152, .0722)))
            mark = "#ffffff" if luminance < 143 else "#182520"
            if active:
                d.line((17, 33, 27, 43, 47, 21), fill=mark, width=6, joint="curve")
            elif value is None:
                d.line((21, 32, 43, 32), fill=mark, width=4)
                d.line((32, 21, 32, 43), fill=mark, width=4)
            bitmap = ImageTk.PhotoImage(image.resize((size,size), Image.Resampling.LANCZOS), master=self)
            images.append(bitmap)
            button.configure(image=bitmap)
            button.state(["selected" if active else "!selected"])
        self.swatch_images = images

    def number(self, label, variable, maximum, *, slider=False):
        row = ttk.Frame(self.tools, style="Panel.TFrame")
        caption = ttk.Label(row, text=label, style="Panel.TLabel")
        caption.pack(side="left", padx=(0, 4))
        if variable is self.stamp_width:
            self.stamp_dimension = caption
        if slider:
            # A logarithmic travel gives small privacy marks useful precision while
            # retaining the full stroke diameter available in the numeric field.
            position = tk.DoubleVar(self, math.log2(variable.get()))
            def slide(raw):
                new = min(maximum, max(1, round(2 ** float(raw))))
                if new != self.number_value(variable, maximum):
                    variable.set(new)
                    self.option_changed()
            scale = ttk.Scale(row, from_=0, to=math.log2(maximum), length="54p", variable=position,
                              command=slide, takefocus=True)
            scale.pack(side="left", padx=(0, 5))
            scale.control_label = label + " slider"
            def sync(*_):
                position.set(math.log2(self.number_value(variable, maximum)))
            variable.trace_add("write", sync)
            def step(delta):
                variable.set(max(1, min(maximum, self.number_value(variable, maximum) + delta)))
                self.option_changed()
                return "break"
            scale.bind("<Left>", lambda _: step(-1))
            scale.bind("<Right>", lambda _: step(1))
            tooltip(scale, f"Adjust {label.lower()} in pixels. Use the arrow keys for one-pixel changes.")
        def accept_value(_event=None):
            variable.set(self.number_value(variable, maximum))
            self.option_changed()
        spin = ttk.Spinbox(row, from_=1, to=maximum, width=4, textvariable=variable,
                           command=accept_value)
        spin.pack(side="left")
        spin.control_label = "Stamp size" if variable is self.stamp_width else label
        spin.bind("<Return>", accept_value)
        spin.bind("<FocusOut>", accept_value)
        tooltip(spin, lambda: f"{caption.cget('text')} in full-resolution pixels (1–{maximum}).")
        if label != "Strength":
            ttk.Label(row, text="px", style="Panel.TLabel").pack(side="left", padx=(3, 0))
        return row

    def choices(self, label, variable, values):
        row = ttk.Frame(self.tools, style="Panel.TFrame")
        ttk.Label(row, text=label, style="Panel.TLabel").pack(side="left", padx=(0, 5))
        box = ttk.Combobox(row, state="readonly", textvariable=variable, values=values, width=9)
        box.pack(side="left")
        box.control_label = label
        box.bind("<<ComboboxSelected>>", lambda _: self.option_changed())
        return row

    @staticmethod
    def number_value(variable, limit):
        try:
            return min(limit, max(1, variable.get()))
        except (tk.TclError, ValueError):
            return 1

    def choose_color(self):
        value = choose_ink(self, self._last_custom)
        if value:
            self.color.set(value)
            self.option_changed()

    def option_changed(self):
        self.queue_options()
        area = self.areas.get(self.path)
        if area:
            area.color = self.color.get()
            area.strength = self.number_value(self.strength, 128)
            if area.tool == "blur" and self.blur_mode.get() != "Rectangle":
                self.areas.pop(self.path)
            self.changed()
        self._blurred = None
        self.controls()
        self.draw_selection()
        self.hide_cursor()

    @property
    def drafts(self):
        return {path: area.box for path, area in self.areas.items()}

    @property
    def crops(self):
        return {p: op for p, h in self.histories.items()
                for op in h.operations[-1:] if isinstance(op, Crop)}

    @property
    def editing(self):
        return self.path in self.areas

    @property
    def pending(self):
        return bool(self.areas) or self._stroke is not None

    @property
    def current_pending(self):
        return self.editing or self._stroke is not None

    @property
    def can_undo(self):
        history = self.histories.get(self.path)
        return bool(history and history.can_undo)

    @property
    def can_redo(self):
        history = self.histories.get(self.path)
        return bool(history and history.can_redo)

    def snapshots(self):
        return {p: h.snapshot() for p, h in self.histories.items()}

    def retain(self, paths):
        keep = set(paths)
        for mapping in (self.histories, self.areas, self.views):
            for path in mapping.keys() - keep:
                del mapping[path]

    def queue_options(self):
        if self._layout_job is None:
            self._layout_job = self.after_idle(self.arrange_options)

    def arrange_options(self):
        """Wrap complete label/control pairs without shrinking their text."""
        self._layout_job = None
        lines = []
        width = max(1, self.tools.winfo_width())
        used = 0
        for item in self.visible_options:
            needed = item.winfo_reqwidth() + 8
            if not lines or (used and used + needed > width):
                lines.append([])
                used = 0
            lines[-1].append(item)
            used += needed
        if lines == self.line_layout:
            return
        self.line_layout = lines
        for line in self.option_lines:
            for item in line.pack_slaves():
                item.pack_forget()
            line.pack_forget()
        while len(self.option_lines) < len(lines):
            self.option_lines.append(ttk.Frame(self.tools, style="Panel.TFrame"))
        for index, items in enumerate(lines):
            line = self.option_lines[index]
            line.pack(fill="x", pady=(2 if index else 0, 0))
            for item in items:
                side = "right" if item == self.actions else "left"
                item.pack(in_=line, side=side, padx=(0, 0 if side == "right" else 8))
                item.lift()

    def controls(self):
        enabled = self.image is not None and self.source is not None and not self.busy and not self.reviewing
        self.crop.state(["!disabled"] if enabled and not self.expanded.get() else ["disabled"])
        self.toggle.state(["!disabled"] if self.path and not self.editing and not self.reviewing else ["disabled"])
        visible = enabled and not self.expanded.get()
        context_layout = self.reviewing, visible, self.expanded.get()
        if context_layout != self._context_layout:
            self._context_layout = context_layout
            self.header.pack_forget()
            self.header_title.pack_forget()
            self.tools.pack_forget()
            if not self.reviewing:
                adjacent = self.details if self.expanded.get() else self.canvas
                if adjacent.winfo_manager() == "pack":
                    self.header.pack(fill="x", before=adjacent)
                else:
                    self.header.pack(fill="x")
                if visible:
                    self.tools.pack(side="left", fill="x", expand=True)
                else:
                    self.header_title.pack(side="left")
        shape = self.stamp_shape.get()
        mode = self.blur_mode.get()
        area = self.areas.get(self.path)
        # Keep the canvas stationary until the drag ends, even when a narrow
        # window needs a second row for Apply/Cancel.
        area_tool = self.tool == "crop" or bool(area and (not self._drag or self.actions in self.visible_options))
        layout = visible, self.tool, shape, mode, area_tool
        if layout != self._option_layout:
            self._option_layout = layout
            for widget in self.actions.winfo_children():
                widget.pack_forget()
            rows = []
            if visible:
                if self.tool in ("rectangle", "brush", "stamp"):
                    rows.append(self.ink)
                if self.tool == "brush":
                    rows.append(self.brush_options)
                if self.tool == "stamp":
                    self.stamp_dimension.configure(text="Diameter" if shape == "Circle" else "Width")
                    rows += [self.shape_options, self.width_options]
                    if shape == "Rectangle":
                        rows.append(self.height_options)
                if self.tool == "blur":
                    rows.append(self.blur_options)
                    if mode == "Brush":
                        rows.append(self.brush_options)
                    rows.append(self.strength_options)
                    rows.append(self.hint)
                if self.tool == "crop":
                    rows.append(self.hint)
                if area_tool:
                    rows.append(self.actions)
                    for widget in (self.apply, self.cancel):
                        widget.pack(side="left", padx=(2, 0))
                    if self.tool == "crop":
                        self.reset.pack(side="left", padx=(2, 0))
                        self.area_size.pack(side="left", padx=4)
            self.visible_options = tuple(rows)
            self.queue_options()
        box = area.box if area else None
        self.apply.state(["!disabled"] if enabled and box else ["disabled"])
        self.cancel.state(["!disabled"] if enabled and area else ["disabled"])
        size = f"{box[2]-box[0]} × {box[3]-box[1]} px" if box else ""
        if self.dimensions.get() != size:
            self.dimensions.set(size)
            self.queue_options()
        if self.tool == "crop" and area:
            title = "Drag around the area to keep"
        elif self.tool == "blur" and enabled:
            title = "Blur can leave text readable."
        elif self.expanded.get():
            title = "Source metadata"
        else:
            title = "Output preview"
        if self.heading.get() != title:
            self.heading.set(title)
            self.queue_options()

    def theme_changed(self, _event=None):
        self.canvas.configure(background=palette(self).canvas)
        self.refresh_swatches()
        self.queue_options()
        self.queue_draw()

    def queue_draw(self):
        if self._draw_job is None:
            self._draw_job = self.after_idle(self.draw)

    def resize_view(self, _event=None):
        # Keep the coordinates and masks aligned throughout a live window resize.
        # Defer only the expensive downsampling pass, never a pointer operation.
        if self._draw_job is None:
            self._draw_job = self.after_idle(lambda: self.draw(resizing=True))

    def set_file(self, path, image=None, message="Reading photo…", *, binding=None):
        if self.path:
            self.views[self.path] = (self._scale, self._center)
        self.source = self._stroke = self._drag = self._pan = None
        self._scale, self._center = self.views.get(path, (None, None))
        area = self.areas.get(path)
        if area:
            self.tool = area.tool
            if area.tool == "blur":
                self.blur_mode.set("Rectangle")
            if area.tool != "crop":
                self.color.set(area.color)
                self.strength.set(area.strength)
            self.expanded.set(False)
        elif self.tool == "crop":
            self.tool = "rectangle"
        super().set_file(path, image, message, binding=binding)

    def switch(self):
        if self.editing or self.reviewing:
            self.expanded.set(False)
        super().switch()
        self.controls()
        self.changed()

    def loaded(self, image, message=""):
        if image is not None:
            self.loaded_prepared(self.prepare_load(self.path)(image))
        else:
            self.source = self.image = None
            self.message = message
            self.controls()
            self.draw()

    def prepare_load(self, path):
        """Capture session state on Tk's thread. The returned function only handles pixels."""
        original = self.histories.get(path)
        history = original.copy_for_reopen() if original else EditHistory()
        area = self.areas.get(path)
        before_crop = bool(area and area.tool == "crop")

        def prepare(source):
            try:
                image = history.prepare_source(source, before_crop=before_crop)
                return PreparedPhoto(source, image, history)
            except PhotoError as exc:
                return PreparedPhoto(source, None, history, str(exc))
        return prepare

    def loaded_prepared(self, photo):
        self.source, self.image, self.message = photo.source, photo.image, photo.error
        self.histories[self.path] = photo.history
        self.controls()
        self.draw()

    def show_committed(self):
        self.image = self.source
        history = self.histories.get(self.path)
        if self.source is not None and history:
            try:
                if self.editing and self.tool == "crop" and history.operations and isinstance(history.operations[-1], Crop):
                    self.image = history.before_last_crop(self.source)
                else:
                    self.image = history.compose(self.source)
            except PhotoError as exc:
                self.image = None
                self.message = str(exc)
        self.controls()
        self.draw()

    def set_review(self, enabled):
        self.reviewing = enabled
        self.expanded.set(False)
        self.switch()
        self.set_cursor("hand2" if enabled else "crosshair")

    # Coordinates are pixel edges; the two scale factors include final integer rounding.
    def view_bounds(self):
        if self.image is None:
            return None
        w, h = max(1, self.canvas.winfo_width()), max(1, self.canvas.winfo_height())
        iw, ih = self.image.size
        if self._scale is None:
            # Fit large images on an 8-display-pixel grid for steady fractional
            # selections while resizing. Small images keep their native size.
            aw, ah = max(1, w-12), max(1, h-12)
            if iw > aw or ih > ah:
                if aw >= 64:
                    aw -= aw % 8
                if ah >= 64:
                    ah -= ah % 8
            scale = min(1, aw/iw, ah/ih)
        else:
            scale = self._scale
        dw, dh = max(1, round(iw*scale)), max(1, round(ih*scale))
        if self._scale is None or self._center is None:
            x, y = (w-dw)//2, (h-dh)//2
        else:
            cx, cy = self._center
            x, y = round(w/2-cx*dw/iw), round(h/2-cy*dh/ih)
        return x, y, x+dw, y+dh

    def view_scale(self):
        x, y, right, bottom = self.view_bounds()
        return (right-x)/self.image.width, (bottom-y)/self.image.height

    def to_screen(self, x, y):
        left, top, right, bottom = self.view_bounds()
        return left + x*(right-left)/self.image.width, top + y*(bottom-top)/self.image.height

    def to_image(self, x, y):
        left, top, right, bottom = self.view_bounds()
        return (x-left)*self.image.width/(right-left), (y-top)*self.image.height/(bottom-top)

    def pointer(self, event, *, edge=False):
        if edge:
            left, top, right, bottom = self.view_bounds()
            return (image_boundary(event.x, left, right-left, self.image.width),
                    image_boundary(event.y, top, bottom-top, self.image.height))
        # A click samples the screen pixel under the pointer. This is also the
        # sampling position of the nearest-neighbour tile at magnification.
        x, y = self.to_image(event.x+.5, event.y+.5)
        # Store the real freehand trajectory even if it leaves the photo. The
        # rasterizer clips the footprint, so moving through the gutter cannot
        # paint an unintended stripe along the nearest image edge.
        return math.floor(x), math.floor(y)

    def inside(self, event):
        left, top, right, bottom = self.view_bounds()
        return left <= event.x < right and top <= event.y < bottom

    def draw(self, *, resizing=False):
        if self._finish_resize is not None:
            self.after_cancel(self._finish_resize)
            self._finish_resize = None
        if self._draw_job is not None:
            self.after_cancel(self._draw_job)
            self._draw_job = None
        self._render_id += 1
        self._sharp_pending = None
        self.canvas.delete("all")
        self._cursor_items = None
        self._tile = self._blurred = self._overlay = self.tk_image = None
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        if self.image is None:
            self.canvas.create_text(w/2, h/2, text=self.message, width=max(100, w-32),
                                    fill="#d8e6df", font=("Segoe UI", 11), justify="center")
            self.zoom_text.set("Fit")
            return
        if w < 3 or h < 3:
            return
        if self._center is not None:
            self.set_center(*self._center)
        x, y, right, bottom = self.view_bounds()
        sx, sy = self.view_scale()
        percent = sx * 100
        zoom = f"{percent:.2g}%" if percent < 1 else f"{percent:.0f}%"
        if zoom != self.zoom_text.get():
            self.zoom_text.set(zoom)
        self.tile_left, self.tile_top = max(x, 0), max(y, 0)
        tx, ty = self.tile_left, self.tile_top
        tr, tb = min(w, right), min(h, bottom)
        if tr <= tx or tb <= ty:
            return
        box = (max(0, (tx-x)/sx), max(0, (ty-y)/sy),
               min(self.image.width, (tr-x)/sx), min(self.image.height, (tb-y)/sy))
        target = tr-tx, tb-ty
        method = Image.Resampling.LANCZOS if sx < 1 else Image.Resampling.NEAREST
        # A newly decoded source is immutable: the first paint takes a working
        # copy. Render its expensive fit view on a worker. The immediate
        # nearest-pixel tile keeps pan and gestures aligned while waiting.
        source_area = (box[2]-box[0]) * (box[3]-box[1])
        if resizing and sx < 1 and source_area > 8_000_000:
            method = Image.Resampling.NEAREST
            self._finish_resize = self.after(120, self.draw)
        elif (self.jobs and not self.reviewing and self.image is self.source
                and sx < 1 and source_area > 8_000_000):
            self._sharp_pending = self._render_id, self.image, target, box
            self.sharpen_next()
            method = Image.Resampling.NEAREST
        self.paint_tile(self.image.resize(target, method, box=box, reducing_gap=2))

    def sharpen_next(self):
        if self._sharp_job is not None or not self._sharp_pending:
            return
        render_id, source, size, box = self._sharp_pending
        self._sharp_pending = None
        def ready(tile):
            self._sharp_job = None
            if (tile is not None and self._render_id == render_id and self.image is source
                    and self.winfo_exists() and not self.expanded.get()):
                self.paint_tile(tile)
            self.sharpen_next()
        self._sharp_job = self.jobs.run(
            lambda: source.resize(size, Image.Resampling.LANCZOS, box=box, reducing_gap=2),
            ready, lambda _error: ready(None))

    def paint_tile(self, tile):
        self.canvas.delete("all")
        self._cursor_items = None
        self._tile, self._blurred = tile, None
        tx, ty = self.tile_left, self.tile_top
        tr, tb = tx + tile.width, ty + tile.height
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        self.tk_image = ImageTk.PhotoImage(self._tile, master=self)
        self.canvas.create_image(tx, ty, image=self.tk_image, anchor="nw", tags="preview_image")
        # Hide any part of a live dab extending beyond the image, even while
        # zoomed out. The export rasterizer naturally clips to the image edges.
        for l, t, r, b in ((0, 0, w, ty), (0, tb, w, h), (0, ty, tx, tb), (tr, ty, w, tb)):
            if l < r and t < b:
                self.canvas.create_rectangle(l, t, r, b, fill=self.canvas["background"],
                                             width=0, tags="gutter")
        self.draw_selection()
        if self._stroke:
            self.stroke_preview()

    def fit(self):
        self._scale = self._center = None
        self.draw()

    def native(self):
        if self.image is not None:
            self.zoom_to(1)

    def zoom_by(self, factor, anchor=None):
        if self.image is not None:
            self.zoom_to(self.view_scale()[0]*factor, anchor)

    def zoom_to(self, scale, anchor=None):
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        ax, ay = anchor if anchor else (w/2, h/2)
        ix, iy = self.to_image(ax, ay)
        self._scale = min(32.0, max(min(.025, self.view_scale()[0]), scale))
        sx, sy = self.view_scale()
        self.set_center(ix+(w/2-ax)/sx, iy+(h/2-ay)/sy)
        self.draw()

    def set_center(self, x, y):
        # Keep the image reachable while permitting its edges near the centre
        # and preserving a wheel anchor anywhere inside the visible photo.
        sx, sy = self.view_scale()
        half_w = max(0, self.canvas.winfo_width()/2-1)/sx
        half_h = max(0, self.canvas.winfo_height()/2-1)/sy
        self._center = (min(self.image.width+half_w, max(-half_w, x)),
                        min(self.image.height+half_h, max(-half_h, y)))

    def wheel(self, event):
        if self.image is not None and event.delta:
            self.zoom_by(1.25 ** (event.delta/120), (event.x, event.y))
            self.hover(event)
        return "break"

    def enter_canvas(self, event):
        # After adjusting a spinbox, Space-drag should pan as soon as the
        # pointer returns to the picture.
        focused = self.tk.call("focus")
        if not self.tk.call("grab", "current", self) and (
                not focused or self.tk.call("winfo", "class", focused) == "TSpinbox"):
            self.canvas.focus_set()
        self.hover(event)

    def set_cursor(self, kind):
        if self._cursor_kind != kind:
            self.canvas.configure(cursor=kind)
            self._cursor_kind = kind

    def space_down(self, _event):
        self._space = True
        self.set_cursor("hand2")
        return "break"

    def space_up(self, _event):
        self._space = False
        self.set_cursor("hand2" if self.reviewing else "crosshair")

    def pan_start(self, event):
        if self.image is None:
            return
        self.canvas.focus_set()
        self.hide_cursor()
        self._pan = (event.x, event.y, *self.to_image(self.canvas.winfo_width()/2, self.canvas.winfo_height()/2))
        self._scale = self.view_scale()[0]
        self.set_cursor("fleur")

    def pan_move(self, event):
        if self._pan:
            x, y, cx, cy = self._pan
            sx, sy = self.view_scale()
            self.set_center(cx+(x-event.x)/sx, cy+(y-event.y)/sy)
            self.queue_draw()

    def pan_end(self, event):
        self.pan_move(event)
        self._pan = None
        self.set_cursor("hand2" if self.reviewing or self._space else "crosshair")

    def select_tool(self, name):
        if self.reviewing or self.busy or self.source is None or self.image is None:
            return
        name = name.lower()
        if name not in {"crop", "rectangle", "brush", "stamp", "blur"}:
            raise ValueError("Unknown editor tool")
        if self.editing or self._stroke is not None:
            return
        self.tool = name
        if self.expanded.get():
            self.expanded.set(False)
            self.switch()
        if name == "crop":
            self.start_crop()
        else:
            self.hide_cursor()
            self.controls()
            self.changed()

    def start_crop(self):
        if self.image is None or self.busy or self.reviewing or self.editing:
            return
        self.tool = "crop"
        history = self.histories.get(self.path)
        previous = history.operations[-1] if history and history.operations else None
        box = previous.box if isinstance(previous, Crop) else None
        self.areas[self.path] = Area("crop", box, previous_view=(self._scale, self._center))
        self._scale = self._center = None
        self.show_committed()
        self.changed()

    def reset_crop(self):
        if self.editing and self.tool == "crop" and self.image is not None:
            self.areas[self.path].box = (0, 0, *self.image.size)
            self.draw_selection()
            self.changed()

    def cancel_current(self):
        if self.image is None or self.busy:
            return
        self._stroke = self._drag = None
        area = self.areas.pop(self.path, None)
        if area and area.tool == "crop":
            self.tool = "rectangle"
            self._scale, self._center = area.previous_view
            self.show_committed()
        else:
            self.draw()
            self.controls()
        self.changed()

    def commit(self, op):
        if self.image is None or self.source is None:
            return
        history = self.histories.setdefault(self.path, EditHistory())
        self.image = history.commit(self.source, self.image, op)
        self.draw()
        self.controls()
        self.changed()

    def apply_current(self):
        area = self.areas.get(self.path)
        if not area or not area.box or self.busy or self.reviewing or self.image is None or self.source is None:
            return
        box = area.box
        history = self.histories[self.path]
        if area.tool == "crop":
            full = box == (0, 0, *self.image.size)
            if history.operations and isinstance(history.operations[-1], Crop):
                self.image = history.replace_crop(self.source, None if full else box)
            elif not full:
                self.image = history.commit(self.source, self.image, Crop(box))
            self.tool = "rectangle"
            self._scale = self._center = None
        else:
            op = BlurRect(box, area.strength) if area.tool == "blur" else Rectangle(box, area.color)
            self.image = history.commit(self.source, self.image, op)
        # Consume a draft only once the pinned source accepted the operation.
        del self.areas[self.path]
        self._drag = None
        self.draw()
        self.controls()
        self.changed()

    def undo(self):
        if self.busy or self.reviewing:
            return
        if self.editing or self._stroke:
            self.cancel_current()
        elif self.can_undo and self.image is not None:
            old_size = self.image.size
            self.image = self.histories[self.path].undo(self.source)
            self.finish_history_change(old_size)

    def redo(self):
        if self.can_redo and self.image is not None and not (self.busy or self.reviewing or self.current_pending):
            old_size = self.image.size
            self.image = self.histories[self.path].redo(self.source, self.image)
            self.finish_history_change(old_size)

    def reset_image(self):
        if self.source is None or self.busy or self.reviewing:
            return
        history = self.histories[self.path] = EditHistory()
        history.prepare_source(self.source)
        self.areas.pop(self.path, None)
        self._stroke = self._drag = None
        self.tool = "rectangle"
        self.image = self.source
        self.finish_history_change()

    def finish_history_change(self, old_size=None):
        if self.image.size != old_size:
            self.fit()
        else:
            self.draw()
        self.controls()
        self.changed()

    def rotate(self, clockwise):
        if self.image is not None and not (self.busy or self.reviewing or self.editing or self._stroke):
            self._scale = self._center = None
            self.commit(Rotate(clockwise))

    def is_area_tool(self):
        return self.tool in ("crop", "rectangle") or (self.tool == "blur" and self.blur_mode.get() == "Rectangle")

    def press(self, event):
        self.canvas.focus_set()
        if self.image is None or self.busy or self.expanded.get():
            return
        if self._space or self.reviewing:
            self.pan_start(event)
            return
        if self.is_area_tool():
            if self.tool != "crop" and not self.inside(event):
                return
            self.start_area(event)
        elif self.inside(event):
            self._stroke = [self.pointer(event)]
            self.stroke_preview()
        self.changed()

    def start_area(self, event):
        p = self.pointer(event, edge=True)
        area = self.areas.setdefault(self.path, Area(self.tool, color=self.color.get(),
                                                      strength=self.number_value(self.strength, 128)))
        self._drag = ("draw", p, None)
        if area.box and area.tool != "crop":
            left, top, right, bottom = area.box
            corners = [(left, top), (right, top), (right, bottom), (left, bottom)]
            # Limit handle hit zones on tiny rectangles so their centres remain movable.
            sx, sy = self.view_scale()
            reach = min(7, (right-left)*sx/3, (bottom-top)*sy/3)
            for i, corner in enumerate(corners):
                x, y = self.to_screen(*corner)
                if max(abs(x-event.x), abs(y-event.y)) <= reach:
                    self._drag = ("draw", corners[(i+2) % 4], None)
                    return
            if left <= p[0] < right and top <= p[1] < bottom:
                self._drag = ("move", p, area.box)
                return
        area.box = None
        self.draw_selection()

    def update_area(self, event):
        action, start, old = self._drag
        x, y = self.pointer(event, edge=True)
        if action == "move":
            l, t, r, b = old
            dx = max(-l, min(self.image.width-r, x-start[0]))
            dy = max(-t, min(self.image.height-b, y-start[1]))
            box = l+dx, t+dy, r+dx, b+dy
        else:
            l, r = sorted((start[0], x))
            t, b = sorted((start[1], y))
            box = (l, t, r, b) if r > l and b > t else None
        self.areas[self.path].box = box
        if self.tool == "blur":
            self.queue_overlay()
        else:
            self.draw_selection()

    def motion(self, event):
        if self._pan:
            self.pan_move(event)
        elif self._drag:
            self.update_area(event)
        elif self._stroke is not None:
            p = self.pointer(event)
            if p != self._stroke[-1]:
                if self.tool == "stamp":
                    self._stroke[:] = [p]
                else:
                    self._stroke.append(p)
                if self.tool == "brush":
                    self.draw_segment(self._stroke[-2:])
                else:
                    self.queue_overlay()
            self.hover(event)

    def release(self, event):
        if self._pan:
            self.pan_end(event)
        elif self._drag:
            self.update_area(event)
            self._drag = None
            self.draw_selection()
            self.changed()
        elif self._stroke:
            self.motion(event)
            points, self._stroke = tuple(self._stroke), None
            size = self.number_value(self.diameter, 2048)
            if self.tool == "brush":
                op = Brush(points, size, self.color.get())
            elif self.tool == "blur":
                op = BlurBrush(points, size, self.number_value(self.strength, 128))
            else:
                if not self.inside(event):
                    self.draw()
                    self.changed()
                    return
                width, height, shape = self.dab_dimensions()
                op = Stamp(points[-1], width, height, shape, self.color.get())
            self.commit(op)
            self.hover(event)

    def dab_dimensions(self):
        if self.tool == "stamp":
            width = self.number_value(self.stamp_width, 4096)
            shape = self.stamp_shape.get().lower()
            height = width if shape == "circle" else self.number_value(self.stamp_height, 4096)
            return width, height, shape
        size = self.number_value(self.diameter, 2048)
        return size, size, "circle"

    def dab_bounds(self, point, width, height):
        left, top = point[0]-width//2, point[1]-height//2
        return *self.to_screen(left, top), *self.to_screen(left+width, top+height)

    def hide_cursor(self):
        if self._cursor_items:
            self.canvas.delete("cursor_mark")
            self._cursor_items = None

    def hover(self, event):
        if self.image is None or self._space or self._pan or self.busy or self.reviewing:
            self.hide_cursor()
            return
        if self.is_area_tool():
            self.hide_cursor()
            cursor = "crosshair"
            area = self.areas.get(self.path)
            if area and area.box and area.tool != "crop":
                l, t, r, b = area.box
                x0, y0 = self.to_screen(l, t)
                x1, y1 = self.to_screen(r, b)
                reach = min(7, (x1-x0)/3, (y1-y0)/3)
                if min(abs(event.x-x0), abs(event.x-x1)) <= reach and min(abs(event.y-y0), abs(event.y-y1)) <= reach:
                    cursor = "sizing"
                elif x0 <= event.x < x1 and y0 <= event.y < y1:
                    cursor = "fleur"
            self.set_cursor(cursor)
            return
        if not self.inside(event):
            self.hide_cursor()
            self.set_cursor("arrow")
            return
        self.set_cursor("crosshair")
        width, height, shape = self.dab_dimensions()
        bounds = self.dab_bounds(self.pointer(event), width, height)
        if self._cursor_items and self._cursor_items[0] == shape:
            _, outer, inner = self._cursor_items
            self.canvas.coords(outer, *bounds)
            self.canvas.coords(inner, *bounds)
            if self._stroke:
                self.canvas.tag_raise("cursor_mark")
        else:
            self.hide_cursor()
            draw = self.canvas.create_rectangle if shape == "rectangle" else self.canvas.create_oval
            outer = draw(*bounds, outline="#17211c", width=3, tags="cursor_mark")
            inner = draw(*bounds, outline="white", width=1, tags="cursor_mark")
            self._cursor_items = shape, outer, inner

    def queue_overlay(self):
        if self._refresh is None:
            self._refresh = self.after_idle(self.refresh_overlay)

    def discard_scheduled_draw(self, event):
        if event.widget == self:
            self._render_id += 1
            self._sharp_pending = None
            if self._sharp_job:
                self._sharp_job.cancel()
            for timer in (self._refresh, self._layout_job, self._draw_job, self._finish_resize):
                if timer is not None:
                    self.after_cancel(timer)
            self.theme_root.unbind("<<AppearanceChanged>>", self.theme_binding)
            self._refresh = None
            self._layout_job = None
            self._draw_job = None
            self._finish_resize = None

    def refresh_overlay(self):
        self._refresh = None
        if self._stroke:
            self.stroke_preview()
        elif self.editing:
            self.draw_selection()

    def blurred_tile(self):
        if self._blurred is None:
            radius = self.number_value(self.strength, 128) * min(self.view_scale())
            self._blurred = self._tile.filter(ImageFilter.GaussianBlur(radius))
        return self._blurred

    def draw_selection(self):
        self.canvas.delete("selection")
        self._overlay = None
        area = self.areas.get(self.path)
        self.controls()
        if self._tile is None or not area or not area.box:
            return
        l, t, r, b = area.box
        x0, y0 = self.to_screen(l, t)
        x1, y1 = self.to_screen(r, b)
        if area.tool == "crop":
            left, top, right, bottom = self.view_bounds()
            for box in ((left, top, right, y0), (left, y1, right, bottom),
                        (left, y0, x0, y1), (x1, y0, right, y1)):
                self.canvas.create_rectangle(*box, fill="black", stipple="gray50", width=0, tags="selection")
        elif area.tool == "rectangle":
            self.canvas.create_rectangle(x0, y0, x1, y1, fill=area.color, width=0, tags="selection")
        else:
            tx, ty = self.tile_left, self.tile_top
            left, top = max(0, round(x0-tx)), max(0, round(y0-ty))
            right = min(self._tile.width, round(x1-tx))
            bottom = min(self._tile.height, round(y1-ty))
            if left < right and top < bottom:
                patch = self.blurred_tile().crop((left, top, right, bottom))
                self._overlay = ImageTk.PhotoImage(patch, master=self)
                self.canvas.create_image(tx+left, ty+top, image=self._overlay, anchor="nw", tags="selection")
        self.canvas.create_rectangle(x0, y0, x1, y1, outline="#20332b", width=3, tags="selection")
        self.canvas.create_rectangle(x0, y0, x1, y1, outline="#ffffff", width=1, dash=(5, 3), tags="selection")
        if area.tool != "crop":
            for x, y in ((x0, y0), (x1, y0), (x0, y1), (x1, y1)):
                self.canvas.create_rectangle(x-3, y-3, x+3, y+3, fill="white", outline="#20332b", tags="selection")

    def draw_segment(self, points):
        width, height, _ = self.dab_dimensions()
        if len(points) > 1:
            coords = [coordinate for x, y in points for coordinate in self.to_screen(x+.5, y+.5)]
            self.canvas.create_line(*coords, fill=self.color.get(), width=max(1, width*self.view_scale()[0]),
                                    capstyle="round", joinstyle="round", tags="stroke")
        else:
            bounds = self.dab_bounds(points[0], width, height)
            self.canvas.create_oval(*bounds, fill=self.color.get(), width=0, tags="stroke")
        # Raising every gutter on every event invalidates large untouched
        # areas of the Tk canvas. Only a dab near the photo edge needs clipping.
        iw, ih = self.image.size
        margin = max(width, height)/2 + 1
        if any(not (margin <= x < iw-margin and margin <= y < ih-margin) for x, y in points):
            self.canvas.tag_raise("gutter")

    def stroke_preview(self):
        self.canvas.delete("stroke")
        if self._tile is None or not self._stroke:
            return
        if self.tool == "brush":
            self.draw_segment(self._stroke)
        elif self.tool == "stamp":
            width, height, shape = self.dab_dimensions()
            draw = self.canvas.create_rectangle if shape == "rectangle" else self.canvas.create_oval
            draw(*self.dab_bounds(self._stroke[-1], width, height), fill=self.color.get(), width=0, tags="stroke")
        elif self.tool == "blur":
            width, height, _ = self.dab_dimensions()
            mask = Image.new("L", self._tile.size)
            draw = ImageDraw.Draw(mask)
            points = []
            for p in self._stroke:
                x, y = self.to_screen(p[0]+.5, p[1]+.5)
                points.append((round(x-self.tile_left), round(y-self.tile_top)))
            diameter = max(1, round(width*self.view_scale()[0]))
            if len(points) > 1:
                draw.line(points, fill=255, width=diameter, joint="curve")
            for x, y in points:
                left, top = x-diameter//2, y-diameter//2
                draw.ellipse((left, top, left+diameter-1, top+diameter-1), fill=255)
            self._overlay = ImageTk.PhotoImage(Image.composite(self.blurred_tile(), self._tile, mask), master=self)
            self.canvas.create_image(self.tile_left, self.tile_top, image=self._overlay, anchor="nw", tags="stroke")
        self.canvas.tag_raise("gutter")
        self.canvas.tag_raise("cursor_mark")
# SPDX-License-Identifier: MPL-2.0
