"""Local, keyboard-accessible RGB picker for opaque redaction ink."""

import re
import tkinter as tk
from tkinter import ttk

from appearance import palette


def choose_ink(parent, initial):
    window = tk.Toplevel(parent)
    window.withdraw()
    window.title("Custom color")
    window.transient(parent.winfo_toplevel())
    window.resizable(False, False)
    sheet = ttk.Frame(window, style="Panel.TFrame", padding=20)
    sheet.pack(fill="both", expand=True)
    sheet.columnconfigure(1, weight=1)
    ttk.Label(sheet, text="Redaction color", style="Section.TLabel").grid(
        row=0, column=0, columnspan=3, sticky="w", pady=(0, 12))
    color = tk.StringVar(window, initial.upper())
    channels = [tk.DoubleVar(window) for _ in range(3)]
    numbers = [tk.StringVar(window) for _ in range(3)]
    result = None
    sample = tk.Frame(sheet, width=42, height=32, highlightthickness=1,
                      highlightbackground=palette(parent).border)
    sample.grid(row=1, column=0, sticky="nsew", padx=(0, 8))
    hex_entry = ttk.Entry(sheet, width=12, textvariable=color)
    ttk.Label(sheet, text="Hex color", style="Panel.TLabel").grid(row=1, column=1, sticky="e", padx=8)
    hex_entry.grid(row=1, column=2, sticky="ew")

    def move(_position):
        rgb = tuple(round(channel.get()) for channel in channels)
        color.set("#%02X%02X%02X" % rgb)

    for i, name in enumerate(("Red", "Green", "Blue")):
        ttk.Label(sheet, text=name, style="Panel.TLabel").grid(row=i+2, column=0, sticky="w", pady=(10, 0))
        slider = ttk.Scale(sheet, from_=0, to=255, variable=channels[i], command=move,
                           length="108p", takefocus=True)
        slider.grid(row=i+2, column=1, sticky="ew", padx=8, pady=(10, 0))
        ttk.Label(sheet, textvariable=numbers[i], style="Panel.TLabel", width=4,
                  anchor="e").grid(row=i+2, column=2, sticky="e", pady=(10, 0))

    error = tk.StringVar(window)
    ttk.Label(sheet, textvariable=error, style="Panel.TLabel").grid(
        row=5, column=0, columnspan=3, sticky="w", pady=(6, 0))
    actions = ttk.Frame(sheet, style="Panel.TFrame")
    actions.grid(row=6, column=0, columnspan=3, sticky="e", pady=(6, 0))

    def accept(_event=None):
        nonlocal result
        if re.fullmatch(r"#?[0-9A-Fa-f]{6}", color.get().strip()):
            result = "#" + color.get().strip().lstrip("#").lower()
            window.destroy()

    ttk.Button(actions, text="Cancel", style="Small.TButton", command=window.destroy).pack(side="left", padx=(0, 6))
    use = ttk.Button(actions, text="Use color", style="Primary.TButton", command=accept)
    use.pack(side="left")

    def sync(*_):
        raw = color.get().strip().lstrip("#")
        valid = bool(re.fullmatch(r"#?[0-9A-Fa-f]{6}", color.get().strip()))
        use.state(["!disabled" if valid else "disabled"])
        error.set("" if valid else "Enter six hexadecimal digits.")
        if valid:
            sample.configure(background="#" + raw)
            for i, channel in enumerate(channels):
                value = int(raw[2*i:2*i+2], 16)
                channel.set(value)
                numbers[i].set(str(value))

    color.trace_add("write", sync)
    sync()
    window.bind("<Return>", accept)
    window.bind("<Escape>", lambda _: window.destroy())
    owner = parent.winfo_toplevel()
    window.update_idletasks()
    x = owner.winfo_rootx() + (owner.winfo_width() - window.winfo_reqwidth()) // 2
    y = owner.winfo_rooty() + (owner.winfo_height() - window.winfo_reqheight()) // 2
    window.geometry(f"+{max(0, x)}+{max(0, y)}")
    window.deiconify()
    window.grab_set()
    hex_entry.focus_set()
    hex_entry.selection_range(0, "end")
    parent.wait_window(window)
    return result
# SPDX-License-Identifier: MPL-2.0
