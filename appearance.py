"""Local appearance preferences, original line icons and the shared ttk theme."""
import json
import os
import tempfile
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import ttk

from PIL import Image, ImageDraw, ImageTk
from identity import ICON_PATH


@dataclass(frozen=True)
class Palette:
    bg: str
    panel: str
    canvas: str
    accent: str
    accent_text: str
    selected: str
    text: str
    muted: str
    border: str
    hover: str
    danger: str
    success: str
    disabled: str


LIGHT = Palette("#F4F6F5", "#FFFFFF", "#202926", "#176B55", "#FFFFFF", "#DCEFE8",
                "#182520", "#566860", "#D8E1DC", "#EAF1ED", "#A52F3F", "#14664D",
                "#647369")
DARK = Palette("#171C1A", "#202824", "#111614", "#46C59B", "#09271C", "#22483A",
               "#EAF1ED", "#A9BBB1", "#3B4A42", "#2C3831", "#FFA6AB", "#72DDB4",
               "#98A79D")
MODES = ("Follow system", "Light", "Dark")


def system_dark():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except (ImportError, OSError):
        return False


def preference_path():
    return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "PhotoPrivacy" / "appearance.json"


def allowed_preferences(values):
    clean = {}
    if isinstance(values, dict):
        if values.get("theme") in MODES:
            clean["theme"] = values["theme"]
        if type(values.get("photos_expanded")) is bool:
            clean["photos_expanded"] = values["photos_expanded"]
    return clean


def read_preferences(path):
    try:
        return allowed_preferences(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, UnicodeError):
        return {}


def write_preferences(path, values):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     prefix="appearance-", suffix=".tmp", delete=False) as f:
        tmp = Path(f.name)
        try:
            json.dump(allowed_preferences(values), f)
        except BaseException:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def palette(widget):
    return getattr(widget._root(), "ui_palette", LIGHT)


def scale(widget):
    return max(1.0, widget.winfo_fpixels("1i") / 96.0)


def tint_titlebar(window):
    """Match Windows 11 caption and caption text colors to this window's theme."""
    if os.name != "nt" or not window.winfo_ismapped():
        return
    import ctypes
    user = ctypes.windll.user32
    user.GetAncestor.argtypes = (ctypes.c_void_p, ctypes.c_uint)
    user.GetAncestor.restype = ctypes.c_void_p
    hwnd = user.GetAncestor(window.winfo_id(), 2)
    set_color = ctypes.windll.dwmapi.DwmSetWindowAttribute
    set_color.argtypes = (ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint)
    p = palette(window)
    for attr, color in ((35,p.panel),(36,p.text)):  # DWMWA_CAPTION_COLOR / TEXT_COLOR
        bgr = ctypes.c_uint(int.from_bytes(bytes.fromhex(color[1:]), "little"))
        set_color(hwnd, attr, ctypes.byref(bgr), ctypes.sizeof(bgr))


# Original glyphs on a shared 24 x 24 grid. No font glyphs or external assets.
def icon(master, name, color=None, size=18):
    root = master._root()
    name = {"folder-open":"open", "chevron-down":"chevron", "chevron-right":"right",
            "pin":"location", "plus":"add"}.get(name, name)
    color = color or palette(master).text
    pixels = max(1, round(size * scale(master)))
    cache = root.__dict__.setdefault("_glyphs", {})
    key = (name, color, pixels)
    if key in cache:
        return cache[key]
    if name in ("brand", "logo"):
        with Image.open(ICON_PATH) as artwork:
            art = artwork.ico.getimage((256, 256))
            cache[key] = ImageTk.PhotoImage(art.resize((pixels, pixels), Image.Resampling.LANCZOS), master=root)
        return cache[key]
    unit = 6
    im = Image.new("RGBA", (24*unit, 24*unit))
    d = ImageDraw.Draw(im)
    def coords(points):
        return [round(p*unit) for p in points]
    def line(*points, width=1.65):
        pts = coords(points)
        w = round(width*unit)
        d.line(pts, fill=color, width=w, joint="curve")
        for x,y in (pts[:2], pts[-2:]):
            d.ellipse((x-w/2,y-w/2,x+w/2,y+w/2), fill=color)
    def box(points, radius=2):
        d.rounded_rectangle(coords(points), radius=round(radius*unit), outline=color, width=round(1.7*unit))
    def circle(x,y,r,fill=False):
        d.ellipse(coords((x-r,y-r,x+r,y+r)), outline=color, fill=color if fill else None, width=round(1.65*unit))
    if name in ("image","photos","photo","clean"):
        if name == "photos":
            line(2,6,2,19,17,19)
        box((4,4,21,17.5),2); circle(9,8.5,1.25,True); line(5.5,15,10,11,13.2,13.5,16.5,9.5,20,13)
    elif name in ("open","folder"):
        line(3,16.5,3,5.5,9,5.5,11,7.5,19,7.5,19,10)
        line(3,18.5,6.2,10.2,21.5,10.2,18.5,18.5,3,18.5)
    elif name in ("add","plus","minus"):
        line(5.5,12,18.5,12)
        if name != "minus": line(12,5.5,12,18.5)
    elif name == "rectangle":
        box((3,5,21,19),1)
    elif name == "brush":
        line(9.2,13,17.4,3.5,20.5,6.3,11.5,15.5,9.2,13)
        line(9,13.5,7,13.2,5.2,15.5,5.3,17.5,2.9,19.5,7.2,20.3,10,18.9,11.4,15.5)
    elif name == "stamp":
        circle(12,6.5,3.6); line(10,10,10,13,5.5,15,5.5,17.5,18.5,17.5,18.5,15,14,13,14,10); line(4.5,21,19.5,21)
    elif name == "blur":
        for x in range(3):
            for y in range(3): circle(5+7*x,5+7*y,1+x*.32,True)
    elif name == "crop":
        line(7,2.5,7,17,21.5,17); line(2.5,7,17,7,17,21.5)
    elif name in ("rotate-left","rotate-right","reset","undo","redo"):
        mirror = name in ("rotate-right","redo")
        def stroke(*pts):
            line(*[24-v if mirror and i%2==0 else v for i,v in enumerate(pts)])
        if name in ("undo","redo"):
            stroke(3.5,10,13,10,16,10.5,18.5,12.5,19.5,15.5,19.5,18)
            stroke(7.7,5.8,3.5,10,7.7,14.2)
        else:
            stroke(4,4,4,9.5,9,9.5); stroke(4.5,9,6.2,6.5,9.4,4.6,13.3,4.3,17,5.7,19.6,8.5,20.3,12,19.6,15.5,17.3,18.4,14,20,10,20,7,18.5)
    elif name in ("review","eye"):
        line(2,12,5,8,8.5,6,12,5.5,15.5,6,19,8,22,12,19,16,15.5,18,12,18.5,8.5,18,5,16,2,12); circle(12,12,3)
    elif name in ("save","download","export"):
        line(12,3,12,14); line(7.5,10,12,14.5,16.5,10); line(4,15,4,20,20,20,20,15)
    elif name in ("check","verified","success"):
        circle(12,12,9); line(7.8,12,10.5,15,16.4,9)
    elif name in ("clock","pending"):
        circle(12,12,9); line(12,6.5,12,12,15.5,14)
    elif name in ("alert","error"):
        line(12,3.3,22,20,2,20,12,3.3); line(12,9,12,13.5); circle(12,16.5,0.8,True)
    elif name == "fit":
        line(3,9,3,4,8,4); line(16,4,21,4,21,9); line(21,15,21,20,16,20); line(8,20,3,20,3,15)
    elif name in ("remove","close"):
        line(6,6,18,18); line(18,6,6,18)
    elif name in ("external","launch"):
        line(13,4,20,4,20,11); line(20,4,10,14); line(9,5,4,5,4,20,19,20,19,15)
    elif name in ("chevron","down"):
        line(6.5,9,12,14.5,17.5,9)
    elif name in ("back","left","right"):
        if name == "right": line(9,5.5,15.5,12,9,18.5)
        else: line(14.5,5.5,8,12,14.5,18.5)
    elif name in ("system","monitor","appearance"):
        box((2.5,3.5,21.5,16),2); line(12,16,12,20); line(7.5,20,16.5,20)
    elif name in ("light","sun"):
        circle(12,12,4)
        for pts in [(12,2,12,4),(12,20,12,22),(2,12,4,12),(20,12,22,12),(5,5,6.5,6.5),(17.5,17.5,19,19),(5,19,6.5,17.5),(17.5,6.5,19,5)]: line(*pts)
    elif name in ("dark","moon"):
        line(18,17,15.4,18.5,12,19.4,8,18.6,5.3,16.5,3.8,13,4.1,9,6,6,8.8,4.3,10.6,3.7,9.2,7.8,9.5,11.3,11.3,14.5,14.6,16.6,18,17)
    elif name == "help":
        circle(12,12,9); line(9.4,9,10.2,7.4,12,7,14.1,7.6,14.8,9.2,14.4,10.7,12,12.4,12,13.8); circle(12,16.8,.8,True)
    elif name in ("metadata","sliders"):
        for y,x in ((6,8),(12,16),(18,11)):
            line(3,y,x-2,y); line(x+2,y,21,y); circle(x,y,2)
    elif name == "lock":
        box((5,10,19,20)); line(8,10,8,7,9,4.5,12,3.5,15,4.5,16,7,16,10); circle(12,15,1,True)
    elif name == "search":
        circle(10,10,6.5); line(15,15,21,21)
    elif name == "location":
        line(12,21,6,13,5,10,5.5,7,8.3,4,12,3,15.7,4,18.5,7,19,10,18,13,12,21); circle(12,10,2.4)
    elif name == "calendar":
        box((3,5,21,21)); line(3,10,21,10); line(8,3,8,7); line(16,3,16,7)
    elif name == "camera":
        line(3,7,7.5,7,9,4.5,15,4.5,16.5,7,21,7,21,19,3,19,3,7); circle(12,12.8,3.3)
    elif name == "text":
        line(3,6,3,4.5,21,4.5,21,6); line(12,5,12,20); line(8.5,20,15.5,20)
    elif name == "tag":
        line(3,4,12,4,21,13,13,21,3,11,3,4); circle(7.5,8,1)
    elif name == "edit":
        line(4,20,9,19,21,7,17,3,5,15,4,20); line(14.5,5.5,18.5,9.5)
    else:
        raise ValueError(f"Unknown PhotoPrivacy icon: {name}")
    photo = ImageTk.PhotoImage(im.resize((pixels,pixels), Image.Resampling.LANCZOS), master=root)
    cache[key] = photo
    return photo


def button_icon(master, name, color=None, size=18):
    """Supply both states so Windows renders a clear disabled outline."""
    return (icon(master, name, color, size), "disabled",
            icon(master, name, palette(master).disabled, size))


def _check_indicator(root, style, p):
    side = round(18 * scale(root))
    width = side + round(5 * scale(root))
    images = root.__dict__.setdefault("_theme_art", [])
    def make(selected, focus=False, disabled=False):
        im = Image.new("RGBA", (width*4, side*4))
        draw = ImageDraw.Draw(im)
        edge = p.disabled if disabled else p.accent if selected or focus else p.muted
        fill = edge if selected else p.panel
        draw.rounded_rectangle((3,3,side*4-4,side*4-4), radius=side*.8, fill=fill,
                               outline=edge, width=8 if focus else 4)
        if selected:
            draw.line([(side*1.02,side*2.00),(side*1.72,side*2.65),(side*3.02,side*1.30)],
                      fill=p.accent_text, width=max(6,side//2), joint="curve")
        photo = ImageTk.PhotoImage(im.resize((width,side),Image.Resampling.LANCZOS), master=root)
        images.append(photo)
        return photo
    style.element_create("PrivacyCheck.indicator", "image", make(False),
                         ("disabled", "selected", make(True,disabled=True)),
                         ("disabled", make(False,disabled=True)),
                         ("focus", "selected", make(True,True)), ("selected", make(True)),
                         ("focus",make(False,True)), sticky="w")
    style.layout("TCheckbutton", [("Checkbutton.padding", {"sticky":"nsew", "children":[
        ("PrivacyCheck.indicator", {"side":"left"}),
        ("Checkbutton.focus", {"side":"left", "sticky":"w", "children":[
            ("Checkbutton.label", {"sticky":"w"})]})]})])
    style.configure("TCheckbutton", padding=(3,3), space=4)


def _button_style(root, style, name, face, hover, pressed, ink, border, pad, anchor="center"):
    """One nine-slice border per state keeps the fill rounded at every width."""
    p = palette(root)
    factor = scale(root)
    def tile(fill, edge, focus=False):
        store = root.__dict__.setdefault("_button_tiles", {})
        key = (p.panel, fill, edge, focus, round(factor, 2))
        if key not in store:
            # ttk repeats the center region. Opaque, wide tiles keep repainting
            # long buttons cheap on the Windows software renderer.
            width, height = round(156*factor), round(44*factor)
            im = Image.new("RGB", (width*4, height*4), p.panel)
            draw = ImageDraw.Draw(im)
            draw.rounded_rectangle((1,1,width*4-2,height*4-2), radius=round(6*factor*4),
                                   fill=fill, outline=edge, width=max(3,round((2 if focus else 1)*factor*4)))
            if focus and fill == edge:
                # An accent border disappears on an accent-filled primary button.
                inset = round(2*factor*4)
                draw.rounded_rectangle((inset, inset, width*4-1-inset, height*4-1-inset),
                                       radius=round(4*factor*4), outline=p.accent_text, width=round(6*factor))
            store[key] = ImageTk.PhotoImage(im.resize((width,height), Image.Resampling.LANCZOS), master=root)
        return store[key]
    element = name.replace(".", "_") + ".surface"
    disabled_face = p.bg if name in ("Primary.TButton", "Main.TButton", "TButton", "Small.TButton") else p.panel
    disabled_edge = p.border if disabled_face == p.bg else p.panel
    style.element_create(element, "image", tile(face, border),
        ("disabled", tile(disabled_face,disabled_edge)), ("pressed", tile(pressed,p.accent)),
        ("focus", tile(face,p.accent,True)), ("active", tile(hover,p.accent if face == p.accent else p.border)),
        border=round(7*factor), width=round(20*factor), height=round(20*factor), sticky="nsew")
    style.layout(name, [(element, {"sticky":"nsew", "children":[
        ("Button.padding", {"sticky":"nsew","children":[("Button.label", {"sticky":"nsew"})]})]})])
    style.configure(name, width=0, anchor=anchor, padding=tuple(round(v*factor) for v in pad),
                    foreground=ink, background=p.panel, font=("Segoe UI", 10))
    style.map(name, foreground=[("disabled",p.disabled),("pressed",ink),("active",ink)])


def _horizontal_scale(root, style, p):
    """A rounded rail and focusable thumb; ttk still owns all pointer and key behavior."""
    factor = scale(root)
    side = max(20, round(23 * factor))
    resolution = 4
    canvas_size = side * resolution
    center = (canvas_size - 1) / 2
    assets = root.__dict__.setdefault("_scale_assets", [])

    def store(image):
        photo = ImageTk.PhotoImage(image.resize((side, side), Image.Resampling.LANCZOS), master=root)
        assets.append(photo)
        return photo

    rail = Image.new("RGBA", (canvas_size, canvas_size))
    radius = max(2, round(1.5 * factor * resolution))
    ImageDraw.Draw(rail).rounded_rectangle((0, center-radius, canvas_size-1, center+radius),
                                          radius=radius, fill=p.muted)

    def thumb(fill, focus=False):
        image = Image.new("RGBA", (canvas_size, canvas_size))
        draw = ImageDraw.Draw(image)
        def circle(radius, **options):
            r = radius * factor * resolution
            draw.ellipse((center-r, center-r, center+r, center+r), **options)
        if focus:
            circle(10, outline=p.accent, width=round(1.5*factor*resolution))
        circle(7, fill=fill, outline=p.panel, width=round(1.4*factor*resolution))
        return store(image)

    trough, slider = "Privacy.Horizontal.Scale.trough", "Privacy.Horizontal.Scale.slider"
    style.element_create(trough, "image", store(rail), border=(round(5*factor), 0), sticky="ew")
    style.element_create(slider, "image", thumb(p.accent), ("disabled", thumb(p.disabled)),
                         ("focus", thumb(p.accent, focus=True)), ("active", thumb(p.success)))
    style.layout("Horizontal.TScale", [(trough, {"sticky": "we", "children": [
        (slider, {"side": "left", "sticky": ""})]})])
    style.configure("Horizontal.TScale", background=p.panel)


def use_theme(root, mode="Follow system"):
    dark = (mode == "Dark" or (mode == "Follow system" and system_dark()))
    p = DARK if dark else LIGHT
    root.ui_palette = p
    s = ttk.Style(root)
    width_scale = scale(root)
    name = f"PhotoPrivacy-{'dark' if dark else 'light'}-{round(width_scale*96)}"
    fresh = name not in s.theme_names()
    if fresh:
        s.theme_create(name, parent="clam")
    s.theme_use(name)
    if fresh:
        s.configure(".", background=p.bg, foreground=p.text, bordercolor=p.border, lightcolor=p.panel,
                    darkcolor=p.border, focuscolor=p.accent, font=("Segoe UI",10))
        s.configure("TFrame", background=p.bg)
        s.configure("TLabel", background=p.bg, foreground=p.text)
        for style in ("Panel.TFrame","Panel.TLabel","TLabelframe","TLabelframe.Label"):
            s.configure(style, background=p.panel, foreground=p.text)
        s.configure("Muted.TLabel", foreground=p.muted)
        s.configure("Muted.Panel.TLabel", foreground=p.muted, background=p.panel)
        s.configure("Heading.TLabel", font=("Segoe UI Semibold",12))
        s.configure("Hero.TLabel", font=("Segoe UI Semibold",16))
        s.configure("Section.TLabel", background=p.panel, foreground=p.text, font=("Segoe UI Semibold",10))
        s.configure("Wordmark.TLabel", background=p.panel, foreground=p.text, font=("Segoe UI Semibold",15))
        s.configure("TSeparator", background=p.border, lightcolor=p.border, darkcolor=p.border,
                    bordercolor=p.border)
        for n,face,hover,pressed,ink,edge,pad,anchor in (
            ("TButton",p.panel,p.hover,p.selected,p.text,p.border,(12,7),"center"),
            ("Small.TButton",p.panel,p.hover,p.selected,p.text,p.border,(9,5),"center"),
            ("Flat.TButton",p.panel,p.hover,p.selected,p.text,p.panel,(9,6),"center"),
            ("Primary.TButton",p.accent,p.success,p.accent,p.accent_text,p.accent,(13,7),"center"),
            ("Main.TButton",p.accent,p.success,p.accent,p.accent_text,p.accent,(13,7),"center"),
            ("Tool.TButton",p.panel,p.hover,p.selected,p.text,p.panel,(9,8),"w"),
            ("Active.Tool.TButton",p.selected,p.selected,p.hover,p.success,p.accent,(9,8),"w"),
            ("Nav.TButton",p.panel,p.hover,p.selected,p.muted,p.panel,(13,7),"center"),
            ("Selected.Nav.TButton",p.selected,p.selected,p.hover,p.success,p.selected,(13,7),"center")):
            _button_style(root,s,n,face,hover,pressed,ink,edge,pad,anchor)
        s.configure("Primary.TButton", font=("Segoe UI Semibold",10))
        s.configure("Selected.Nav.TButton", font=("Segoe UI Semibold",10))
        s.configure("Active.Tool.TButton", font=("Segoe UI Semibold",10))
        s.configure("TNotebook",borderwidth=0,tabmargins=0)
        s.layout("Workspace.TNotebook", [("Notebook.client", {"sticky":"nsew"})])
        s.layout("Workspace.TNotebook.Tab", [])
        s.configure("Workspace.TNotebook", tabmargins=0,borderwidth=0,padding=0)
        s.configure("Treeview", background=p.panel, fieldbackground=p.panel, foreground=p.text,
                    rowheight=round(30*width_scale), borderwidth=1, relief="flat")
        s.configure("Treeview.Heading", background=p.bg,foreground=p.muted,relief="flat",
                    borderwidth=0, padding=(6,5), font=("Segoe UI Semibold",9))
        s.map("Treeview", background=[("selected",p.selected)],foreground=[("selected",p.text)],
              bordercolor=[("focus",p.accent)], lightcolor=[("focus",p.accent)], darkcolor=[("focus",p.accent)])
        for n in ("TEntry","TSpinbox","TCombobox"):
            s.configure(n,foreground=p.text,background=p.panel,fieldbackground=p.panel,
                        arrowcolor=p.text,bordercolor=p.border,lightcolor=p.border,darkcolor=p.border,
                        insertcolor=p.text, selectbackground=p.selected,selectforeground=p.text,padding=4)
            s.map(n, foreground=[("disabled",p.disabled),("readonly",p.text)],
                  background=[("readonly",p.panel),("active",p.hover)],
                  fieldbackground=[("disabled",p.bg),("readonly",p.panel)],
                  bordercolor=[("focus",p.accent)],lightcolor=[("focus",p.accent)],darkcolor=[("focus",p.accent)])
        s.configure("Appearance.TCombobox", arrowsize=round(13*width_scale), padding=(5,5))
        for option in ("bordercolor","lightcolor","darkcolor"):
            s.map("Appearance.TCombobox", **{option:[("focus",p.accent),("active",p.border),("readonly",p.panel)]})
        for n in ("TCheckbutton","TRadiobutton"):
            s.configure(n,background=p.panel,indicatorbackground=p.panel,indicatorforeground=p.accent,
                        upperbordercolor=p.border,lowerbordercolor=p.border)
            s.map(n,background=[("active",p.hover)],foreground=[("disabled",p.disabled)],
                  indicatorbackground=[("selected",p.accent)],indicatorforeground=[("selected",p.accent_text)])
        _check_indicator(root, s, p)
        for n in ("TScrollbar","TScale","TProgressbar"):
            s.configure(n, background=p.muted if n=="TScrollbar" else p.accent, troughcolor=p.bg,
                        bordercolor=p.border,lightcolor=p.border,darkcolor=p.border,arrowcolor=p.text,
                        gripcount=0, arrowsize=round(11*width_scale),borderwidth=0)
        _horizontal_scale(root, s, p)
    root.configure(background=p.bg)
    for option,color in (("background",p.panel),("foreground",p.text),("selectBackground",p.selected),
                         ("selectForeground",p.text),("highlightColor",p.accent)):
        root.option_add(f"*TCombobox*Listbox.{option}",color)
    paint_classic(root)
    return p


def paint_classic(root):
    """Theme already-created Tk text controls, menus, and combobox popdowns."""
    p = palette(root)
    def visit(parent):
        for child in parent.winfo_children():
            if isinstance(child,tk.Text):
                child.configure(background=p.panel,foreground=p.text,insertbackground=p.text,
                                selectbackground=p.selected,selectforeground=p.text,
                                highlightcolor=p.accent,highlightbackground=p.border)
            elif isinstance(child,tk.Menu):
                child.configure(background=p.panel,foreground=p.text,activebackground=p.selected,
                                activeforeground=p.text,selectcolor=p.accent,relief="flat",borderwidth=1)
            elif isinstance(child,ttk.Combobox):
                pop = str(child)+".popdown.f.l"
                if child.tk.call("winfo","exists",pop):
                    child.tk.call(pop,"configure","-background",p.panel,"-foreground",p.text,
                                  "-selectbackground",p.selected,"-selectforeground",p.text)
            visit(child)
    visit(root)
# SPDX-License-Identifier: MPL-2.0
