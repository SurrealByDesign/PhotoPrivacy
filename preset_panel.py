"""Offline device and place pickers. Draft choices are committed together on Apply."""

import tkinter as tk
from tkinter import ttk

import devices
from appearance import icon, scale
from fields import PhotoError, validate
from location_picker import LocationSearch
from ui_common import tooltip
from ui_text import fit_choices

OPTIONS = ("Software", "Lens model")
COORDINATES = ("GPS latitude", "GPS longitude")
PANEL_FIELDS = ("Make", "Model", *OPTIONS, *COORDINATES)


class SearchBox(ttk.Combobox):
    """Filtering on post preserves normal Windows combobox typing and keyboard navigation."""

    def __init__(self, parent, search, label=str, choose=None):
        self.text = tk.StringVar(parent)
        super().__init__(parent, textvariable=self.text, width=12, height=12,
                         style="Catalog.TCombobox", postcommand=self.results)
        self.search, self.label, self.choose = search, label, choose
        self.items = {}
        self.accepted_text = ""
        self.bind("<<ComboboxSelected>>", self.select)

    def display(self, value):
        self.accepted_text = value
        self.set(value)

    def results(self):
        query = self.get()
        rows = self.search("" if query == self.accepted_text else query)
        self.items = {self.label(row): row for row in rows}
        self.configure(values=tuple(self.items))
        fit_choices(self, 12)
        # The native list initially has the entry width. Allow long lens and model
        # descriptions to use the adjacent space without changing the editor grid.
        width = self.winfo_width()
        room = max(0, self.winfo_screenwidth() - self.winfo_rootx() - width - 8)
        longest = max((self.tk.call("font", "measure", "TkTextFont", name[:240])
                       for name in self.items), default=0)
        extra = min(room, max(0, longest + round(26*scale(self)) - width))
        ttk.Style(self).configure("Catalog.TCombobox", postoffset=(0, 0, extra, 0))

    def select(self, _event=None):
        value = self.get()
        if value in self.items:
            self.accepted_text = value
            if self.choose:
                self.choose(self.items[value])


class PresetPanel(ttk.Frame):
    def __init__(self, parent, jobs, commit, cancel, set_status, *, actions_parent=None):
        super().__init__(parent, style="Panel.TFrame", padding=(12, 9, 12, 8))
        self.commit, self.set_status = commit, set_status
        self.place = self.device = None
        self.updating = False
        self.confirmed, self.carried = set(), set()
        self.clear_buttons, self.section_headers, self.groups = {}, {}, {}
        self.inputs = {key: tk.StringVar(self) for key in ("Make", "Model", *COORDINATES)}
        self.section = None
        ttk.Label(self, text="Device & location", style="Section.TLabel").pack(anchor="w", pady=(1, 10))
        for section in ("Camera and device", "Software and lens", "Location"):
            ttk.Separator(self).pack(fill="x")
            header = ttk.Button(self, text=section, style="Section.Tool.TButton",
                                command=lambda name=section: self.set_section(None if self.section == name else name))
            header.pack(fill="x")
            self.section_headers[section] = header
            group = ttk.Frame(self, style="Panel.TFrame", padding=(4, 2, 4, 9))
            group.columnconfigure(0, weight=1)
            self.groups[section] = group

        device = self.groups["Camera and device"]
        software = self.groups["Software and lens"]
        area = self.groups["Location"]
        self.device_box = SearchBox(device, self.device_results, self.device_label, self.pick_device)
        self.software_box = SearchBox(software, lambda q: self.suggestions("software", q),
                                      choose=lambda _: self.confirmed.add("Software"))
        self.lens_box = SearchBox(software, lambda q: self.suggestions("lenses", q),
                                  choose=lambda _: self.confirmed.add("Lens model"))
        self.place_box = LocationSearch(area, jobs, self.pick_place)
        tooltip(self.place_box, lambda: self.place.label if self.place and
                self.place_box.get() == self.place.label and not self.place_box.popup.winfo_manager() else "")
        self.inputs["Software"] = self.software_box.text
        self.inputs["Lens model"] = self.lens_box.text
        self.add_picker(device, 0, "Device", "Find a phone model", self.device_box, self.clear_device)
        self.paired_entries(device, 2, (("Make", "Make"), ("Model", "Model")))
        self.add_picker(software, 0, "Software", "Software", self.software_box,
                        lambda: self.inputs["Software"].set(""))
        self.add_picker(software, 2, "Lens", "Lens model", self.lens_box,
                        lambda: self.inputs["Lens model"].set(""))
        self.add_picker(area, 0, "Location", "Search for a town, region or country", self.place_box, self.clear_location)
        self.place_note = tk.StringVar(self)
        ttk.Label(area, text="Place coordinates", style="Section.TLabel").grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(14, 0))
        ttk.Label(area, textvariable=self.place_note, style="Muted.Panel.TLabel", wraplength=315).grid(
            row=3, column=0, columnspan=2, sticky="w", pady=(2, 0))
        tooltip(self.clear_buttons["Location"], "Clear the selected location and both coordinates.")
        self.paired_entries(area, 4, (("Latitude", "GPS latitude"), ("Longitude", "GPS longitude")))
        self.actions = ttk.Frame(actions_parent or self, style="Panel.TFrame")
        if actions_parent is None:
            self.actions.pack(anchor="e", pady=(8, 0))
        ttk.Button(self.actions, text="Cancel", style="Flat.TButton", command=cancel).pack(side="left", padx=(0, 5))
        self.apply = ttk.Button(self.actions, text="Apply to fields", style="Primary.TButton", command=self.apply_fields)
        self.apply.pack(side="left")
        for key in PANEL_FIELDS:
            self.inputs[key].trace_add("write", lambda *_, k=key: self.changed(k))

    def add_picker(self, group, row, key, label, box, clear):
        ttk.Label(group, text=label, style="Panel.TLabel").grid(
            row=row, column=0, columnspan=2, sticky="w", pady=(5, 3))
        box.grid(row=row+1, column=0, sticky="ew")
        box.control_label = label
        button = ttk.Button(group, name="clear_" + key.lower().replace(" ", "_"),
                            text="Clear", style="Small.TButton", command=clear)
        button.grid(row=row+1, column=1, padx=(5, 0))
        button.control_label = "Clear " + key.lower()
        self.clear_buttons[key] = button

    def paired_entries(self, group, row, pairs):
        frame = ttk.Frame(group, style="Panel.TFrame")
        frame.grid(row=row, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        for i, (label, key) in enumerate(pairs):
            margin = (6, 0) if i else (0, 0)
            frame.columnconfigure(i, weight=1, uniform="field")
            ttk.Label(frame, text=label, style="Panel.TLabel").grid(row=0, column=i, sticky="w", padx=margin)
            entry = ttk.Entry(frame, name=key.lower().replace(" ", "_"), width=6, textvariable=self.inputs[key])
            entry.control_label = label
            entry.grid(row=1, column=i, sticky="ew", padx=margin, pady=(3, 0))

    def set_section(self, section):
        self.section = section
        for name, group in self.groups.items():
            opened = name == section
            header = self.section_headers[name]
            header.configure(image=icon(self, "chevron-down" if opened else "chevron-right", size=13),
                             compound="left")
            if opened and not group.winfo_manager():
                group.pack(fill="x", after=header)
            elif not opened and group.winfo_manager():
                group.pack_forget()
        if section != "Location":
            self.place_box.dismiss()

    def focus_section(self, section):
        box = {"Camera and device": self.device_box, "Software and lens": self.software_box,
               "Location": self.place_box}.get(section)
        if box is not None:
            box.focus_set()

    def start(self, fields, place):
        self.updating = True
        try:
            for key in PANEL_FIELDS:
                self.inputs[key].set(fields.get(key, ""))
            self.software_box.display(fields.get("Software", ""))
            self.lens_box.display(fields.get("Lens model", ""))
            self.device = devices.find_device(fields.get("Make", ""), fields.get("Model", ""))
            self.device_box.display(self.device.label if self.device else "")
            self.place = place
            self.place_box.display(place.label if place else "")
            self.update_place_note()
            self.confirmed.clear()
            self.carried.clear()
        finally:
            self.updating = False

    def suggestions(self, attr, query):
        model = devices.find_device(self.inputs["Make"].get(), self.inputs["Model"].get())
        return [v for v in getattr(model, attr, ()) if query.casefold() in v.casefold()]

    @staticmethod
    def device_results(query):
        rows = list(devices.search_devices(query))
        if query.strip() and all(query != row.label for row in rows):
            rows.append(query)
        return rows

    @staticmethod
    def device_label(row):
        return f'Use “{row}” as custom Model' if isinstance(row, str) else row.label

    def pick_device(self, device):
        self.updating = True
        current = (self.inputs["Make"].get(), self.inputs["Model"].get())
        if isinstance(device, str):
            identity = (current[0], device)
            self.device = None
            self.device_box.display("")
        else:
            identity = (device.make, device.model) if device else ("", "")
            self.device = device
            self.device_box.display(device.label if device else "")
        for key, value in zip(("Make", "Model"), identity):
            self.inputs[key].set(value)
        self.updating = False
        if current != identity:
            self.confirmed.clear()
            self.warn_retained()

    def clear_device(self):
        self.pick_device(None)

    def pick_place(self, place):
        self.updating = True
        self.place = place
        self.place_box.display(place.label if place else "")
        self.inputs["GPS latitude"].set(place.latitude if place else "")
        self.inputs["GPS longitude"].set(place.longitude if place else "")
        self.updating = False
        self.update_place_note()

    def clear_location(self):
        self.pick_place(None)

    def update_place_note(self):
        if self.place:
            self.place_note.set(f"Approximate point for {self.place.name}.")
        elif any(self.inputs[key].get() for key in COORDINATES):
            self.place_note.set("Using the coordinates shown below.")
        else:
            self.place_note.set("Select a place or enter decimal degrees.")

    def changed(self, key):
        if self.updating:
            return
        if key in COORDINATES:
            self.place = None
            self.place_box.display("")
            self.update_place_note()
        elif key in ("Make", "Model"):
            self.device = None
            self.device_box.display("")
            self.confirmed.clear()
            self.warn_retained()
        elif key in OPTIONS:
            self.confirmed.add(key)
            self.carried.discard(key)

    def warn_retained(self):
        # Opening the dropdown after a hardware change should offer the new device's
        # observations, even when the visible value is an unrelated custom string.
        for box in (self.software_box, self.lens_box):
            box.accepted_text = box.get()
        retained = [key for key in OPTIONS if self.inputs[key].get()]
        self.carried = set(retained)
        if retained:
            self.set_status("Device changed. Review retained " + " and ".join(retained) + ".")

    def validated_values(self):
        if self.device_box.get() != self.device_box.accepted_text:
            raise PhotoError("Choose a device from the list, or enter a custom Make and Model below it.")
        if self.place_box.get() != self.place_box.accepted_text:
            raise PhotoError("Choose a location from the list, or enter its coordinates below.")
        return {key: validate(key, variable.get()) for key, variable in self.inputs.items()
                if variable.get() != ""}

    def apply_fields(self):
        try:
            values = self.validated_values()
        except PhotoError as exc:
            self.set_status(str(exc))
            return
        self.commit(values, self.place, self.confirmed.copy(), self.carried - self.confirmed)
# SPDX-License-Identifier: MPL-2.0
