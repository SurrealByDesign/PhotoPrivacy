"""PhotoPrivacy desktop application. All session state is held in memory."""

import queue
import os
import sys
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from clean_workspace import CleanTab
from visuals import VisualSession
from quick_workspace import QuickTab
from photo_info import inspect_photo
from photos import SourceBinding
from receipts import artifact_status
from viewer import comparison_window
from control_labels import map_labels
from batch_workspace import BatchTab
from metadata_workspace import EditTab
from fields import PhotoError
from identity import APP_NAME, VERSION, ICON_PATH, acknowledgments_path
from win_drop import install_file_drop

from ui_common import style_window, tooltip
from appearance import (MODES, icon, palette, paint_classic, preference_path, read_preferences,
                        scale, tint_titlebar, use_theme, write_preferences)

HEIC_EXTENSIONS = (
    ("HEIF Image Extension…", "Free", "https://apps.microsoft.com/detail/9pmmsr1cgpwg"),
    ("HEVC Video Extensions…", "May cost a small amount", "https://apps.microsoft.com/detail/9nmzlz57r3t7"))


class Jobs:
    def __init__(self, root):
        self.root = root
        self.pool = ThreadPoolExecutor(max_workers=3)
        self.events = queue.Queue()
        self.timer = root.after(30, self.pump)

    def run(self, task, success, failure):
        def work():
            try:
                result = task()
            except Exception as exc:
                message = str(exc) if isinstance(exc, (PhotoError, OSError)) else "Could not process this file."
                self.events.put((failure, message))
            else:
                self.events.put((success, result))
        return self.pool.submit(work)

    def pump(self):
        try:
            while True:
                callback, value = self.events.get_nowait()
                callback(value)
        except queue.Empty:
            pass
        finally:
            if self.timer is not None:
                self.timer = self.root.after(30, self.pump)

    def close(self):
        self.root.after_cancel(self.timer)
        self.timer = None
        # Finish in-flight verified writes and release queued callbacks on the Tk thread.
        self.pool.shutdown(wait=True, cancel_futures=True)
        while not self.events.empty():
            self.events.get_nowait()


class App:
    def __init__(self, root, *, settings_path=None):
        self.root = root
        self.settings_path = Path(settings_path) if settings_path is not None else preference_path()
        root.preferences = read_preferences(self.settings_path)
        root.set_preference = self.set_preference
        self.mode = tk.StringVar(root, root.preferences.get("theme", "Follow system"))
        style_window(root)
        map_labels(root)
        if sys.platform == "win32":
            root.iconbitmap(default=str(ICON_PATH))
        use_theme(root, self.mode.get())
        self.jobs = Jobs(root)
        self.visuals = root.visuals = VisualSession()
        self.header = ttk.Frame(root, style="Panel.TFrame", padding=(12, 7))
        self.header.pack(fill="x")
        self.logo = ttk.Label(self.header, style="Panel.TLabel")
        self.logo.pack(side="left", padx=(0, 7))
        self.wordmark = ttk.Label(self.header, text="PhotoPrivacy", style="Wordmark.TLabel")
        self.wordmark.pack(side="left")
        self.separator = ttk.Separator(self.header, orient="vertical")
        self.separator.pack(side="left", fill="y", padx=14, pady=4)
        self.nav_buttons = []
        self.titles = ("Quick Clean", "View & Edit", "Redact & Clean", "Batch Clean")
        for index, title in enumerate(self.titles):
            btn = ttk.Button(self.header, text=title, compound="left", style="Nav.TButton",
                             command=lambda i=index: self.tabs.select(i))
            btn.pack(side="left", padx=2)
            tooltip(btn, f"{title} (Alt+{index+1})")
            self.nav_buttons.append(btn)
        self.help_window = None
        self.about_window = None
        self.help_button = ttk.Button(self.header, text="Help", compound="none", style="Flat.TButton", command=self.show_help)
        self.help_button.pack(side="right", padx=(4,0))
        tooltip(self.help_button, "Help and keyboard shortcuts (F1)")
        self.appearance_button = ttk.Combobox(self.header, values=MODES, textvariable=self.mode,
                                              state="readonly", width=12, style="Appearance.TCombobox")
        self.appearance_button.pack(side="right")
        self.appearance_button.control_label = "Appearance"
        self.appearance_button.bind("<<ComboboxSelected>>", lambda _: self.set_theme(self.mode.get()))
        self.appearance_symbol = ttk.Label(self.header, style="Panel.TLabel")
        self.appearance_symbol.pack(side="right", padx=(0,3))
        tooltip(self.appearance_button, "Appearance: follow Windows, light, or dark")
        ttk.Separator(root).pack(fill="x")
        self.tabs = ttk.Notebook(root, style="Workspace.TNotebook", takefocus=False)
        self.tabs.pack(fill="both", expand=True)
        self.clean = CleanTab(self.tabs, self.jobs)
        self.edit = EditTab(self.tabs, self.jobs)
        self.batch = BatchTab(self.tabs, self.jobs)
        self.quick = QuickTab(self.tabs, self.jobs)
        self.workspaces = (self.quick, self.edit, self.clean, self.batch)
        for page, title in zip(self.workspaces, self.titles):
            self.tabs.add(page, text=title)
        root.transfer_photo = self.transfer_photo
        root.open_verified = self.open_verified
        root.compare_photos = self.compare_photos
        root.to_batch = self.to_batch
        root.bind("<Control-v>", self.paste, add="+")
        root.bind("<Control-Shift-O>", self.source_menu)
        self.logo.configure(cursor="hand2")
        self.logo.bind("<Button-1>", self.source_menu)
        tooltip(self.logo, "Open selected source in another workspace (Ctrl+Shift+O)")
        for w in self.nav_buttons:
            w.bind("<Button-3>", self.source_menu)
        self.tabs.bind("<<NotebookTabChanged>>", self.update_navigation)
        for i in range(len(self.nav_buttons)):
            root.bind(f"<Alt-Key-{i+1}>", lambda e, n=i: self.workspace_key(n))
        root.bind("<F8>", self.failure_key)
        root.bind_class("TButton", "<Return>", self.activate_button)
        root.bind_class("TButton", "<KP_Enter>", self.activate_button)
        # On Windows the popdown inherits horizontal scrolling for Home and End.
        # Reuse Tk's list navigation only inside the open list, not its text field.
        if sys.platform == "win32":
            for key in ("Home", "End"):
                binding = root.tk.call("bind", "Listbox", f"<Control-{key}>")
                if binding:
                    root.tk.call("bind", "ComboboxListbox", f"<{key}>", binding + "\nbreak")
        root.bind("<F1>", lambda _: self.show_help())
        self.compact_header = False
        self.text_navigation = False
        self.header.bind("<Configure>", self.resize_header)
        root.bind_all("<Map>", self.tint_window, add="+")
        self.refresh_appearance()
        self.system_timer = root.after(2000, self.check_system)
        self.detach_drop = install_file_drop(root, self.dropped)
        for sequence, action in (
                ("<Control-o>", "open"), ("<Control-s>", "save"),
                ("<Control-z>", "undo"), ("<Control-y>", "redo"),
                ("<Control-Shift-Z>", "redo"), ("<Control-Key-0>", "fit"),
                ("<Control-Key-1>", "native"), ("<Escape>", "cancel")):
            root.bind(sequence, lambda event, cmd=action: self.shortcut(event, cmd), add="+")
        root.protocol("WM_DELETE_WINDOW", self.request_close)
        root.bind("<Activate>", self.recheck_active, add="+")

    def recheck_active(self, event=None):
        if event is None or event.widget is self.root:
            page = self.workspaces[self.tabs.index("current")]
            if page in (self.quick, self.edit):
                page.sync_visual()
            page.refresh_receipt()

    @staticmethod
    def activate_button(event):
        if event.widget.instate(["!disabled"]):
            event.widget.invoke()
        return "break"

    def workspace_key(self, index):
        self.tabs.select(index)
        self.nav_buttons[index].focus_set()
        return "break"

    def failure_key(self, _event):
        if self.tabs.select() == str(self.batch):
            return self.batch.next_error()

    def set_preference(self, key, value):
        self.root.preferences[key] = value
        try:
            write_preferences(self.settings_path, self.root.preferences)
        except OSError:
            # The active session still works in read-only or temporary profiles.
            pass

    def set_theme(self, mode):
        if mode in MODES:
            self.mode.set(mode)
            self.set_preference("theme", mode)
            use_theme(self.root, mode)
            self.refresh_appearance()

    def refresh_appearance(self):
        p = palette(self.root)
        self.logo.configure(image=icon(self.root,"brand",p.accent,32))
        if sys.platform != "win32":
            self.root.iconphoto(True, icon(self.root,"brand",p.accent,48))
        self.help_button.configure(image=icon(self.root,"help",p.muted))
        mode = self.mode.get()
        self.appearance_symbol.configure(
            image=icon(self.root, {"Follow system":"system","Light":"light","Dark":"dark"}[mode],p.muted,16))
        self.appearance_button.selection_clear()
        paint_classic(self.root)
        tint_titlebar(self.root)
        if self.help_window and self.help_window.winfo_exists():
            tint_titlebar(self.help_window)
        if self.about_window and self.about_window.winfo_exists():
            tint_titlebar(self.about_window)
        self.update_navigation()
        self.root.event_generate("<<AppearanceChanged>>")

    @staticmethod
    def tint_window(event):
        if isinstance(event.widget, (tk.Tk, tk.Toplevel)) and not event.widget.overrideredirect():
            tint_titlebar(event.widget)

    def check_system(self):
        from appearance import DARK, system_dark
        if self.quick.winfo_viewable():
            self.quick.refresh_receipt()
        if self.clean.winfo_viewable():
            self.clean.refresh_receipt(background=True)
        if self.mode.get() == "Follow system" and (palette(self.root) == DARK) != system_dark():
            use_theme(self.root, self.mode.get())
            self.refresh_appearance()
        self.system_timer = self.root.after(2000, self.check_system)

    def resize_header(self, event):
        logical_width = event.width / scale(self.root)
        compact = logical_width < 1000
        if compact != self.compact_header:
            self.compact_header = compact
            if compact:
                self.wordmark.pack_forget()
            else:
                self.wordmark.pack(side="left", before=self.separator)
        for btn in self.nav_buttons:
            btn.configure(padding=(round((1 if logical_width < 710 else 5 if logical_width < 880 else 9)*scale(self.root)),round(7*scale(self.root))))
        if self.text_navigation != (logical_width < 880):
            self.text_navigation = logical_width < 880
            self.update_navigation()
        self.appearance_button.configure(width=10 if logical_width < 710 else 12)
        if logical_width < 880:
            self.appearance_symbol.pack_forget()
        elif not self.appearance_symbol.winfo_manager():
            self.appearance_symbol.pack(side="right", padx=(0,3))

    def update_navigation(self, _event=None):
        if _event is not None:
            self.recheck_active()
        selected = self.tabs.index("current")
        p = palette(self.root)
        for i, btn in enumerate(self.nav_buttons):
            active = i == selected
            symbol = "" if self.text_navigation else icon(
                self.root, ("clean","metadata","brush","photos")[i], p.success if active else p.muted,17)
            btn.configure(style="Selected.Nav.TButton" if active else "Nav.TButton", image=symbol)

    def show_help(self):
        if self.help_window and self.help_window.winfo_exists():
            self.help_window.lift()
            return
        win = self.help_window = tk.Toplevel(self.root)
        win.title("PhotoPrivacy help")
        win.transient(self.root)
        frame = ttk.Frame(win, padding=20, style="Panel.TFrame")
        frame.pack(fill="both",expand=True)
        ttk.Label(frame,text="Keyboard shortcuts",style="Section.TLabel").grid(row=0,column=0,columnspan=2,sticky="w",pady=(0,9))
        shortcuts = (("Open / save","Ctrl+O / Ctrl+S"),("Undo / redo","Ctrl+Z / Ctrl+Y"),
                     ("Fit / actual pixels","Ctrl+0 / Ctrl+1"),("Zoom around pointer","Mouse wheel"),
                     ("Pan","Middle-drag or Space-drag"),("Apply / cancel a selection","Enter / Esc"),
                     ("Switch workspaces in order","Alt+1 to Alt+4"),
                     ("Open selected source in…","Ctrl+Shift+O or click logo"),
                     ("Paste image pixels","Ctrl+V"),
                     ("Apply metadata field","Ctrl+Enter"),
                     ("Batch folder / start / cancel","Ctrl+O / Ctrl+S / Esc"),
                     ("Next failure / file details","F8 / Enter on a row"),
                     ("First / last row","Home / End"))
        for row,(label,keys) in enumerate(shortcuts,1):
            ttk.Label(frame,text=label,style="Panel.TLabel").grid(row=row,column=0,sticky="w",padx=(0,18),pady=3)
            ttk.Label(frame,text=keys,style="Muted.Panel.TLabel").grid(row=row,column=1,sticky="w")
        heic = len(shortcuts) + 1
        ttk.Label(frame,text="HEIC photos",style="Section.TLabel").grid(row=heic,column=0,columnspan=2,sticky="w",pady=(16,6))
        ttk.Label(frame,text="Windows opens these with two Microsoft extensions. If they are missing, these buttons "
                  "open their Microsoft Store pages in your browser.",wraplength=round(355*scale(win)),
                  style="Panel.TLabel").grid(row=heic+1,column=0,columnspan=2,sticky="w",pady=(0,6))
        for row,(name,cost,link) in enumerate(HEIC_EXTENSIONS,heic+2):
            ttk.Button(frame,text=name,command=lambda link=link: self.open_link(link)).grid(row=row,column=0,sticky="w",pady=3)
            ttk.Label(frame,text=cost,style="Muted.Panel.TLabel").grid(row=row,column=1,sticky="w")
        footer = heic + 2 + len(HEIC_EXTENSIONS)
        ttk.Label(frame,text="Details visible in the picture can still identify a person or location.",
                  wraplength=round(355*scale(win)),style="Muted.Panel.TLabel").grid(row=footer,column=0,columnspan=2,pady=(14,8),sticky="w")
        ttk.Label(frame,text="Place data © GeoNames contributors · CC BY 4.0",
                  style="Muted.Panel.TLabel").grid(row=footer+1,column=0,columnspan=2,sticky="w")
        ttk.Button(frame, text="About PhotoPrivacy", command=self.show_about).grid(
            row=footer+2, column=0, sticky="w", pady=(8, 0))
        close = ttk.Button(frame,text="Close",command=win.destroy)
        close.grid(row=footer+2,column=1,sticky="e",pady=(8,0))
        win.bind("<Escape>",lambda _: win.destroy())
        close.focus_set()

    def open_link(self, link):
        try:
            os.startfile(link)
        except OSError:
            messagebox.showerror("Help", f"Open this page in your browser\n{link}", parent=self.help_window)

    def show_about(self):
        if self.about_window and self.about_window.winfo_exists():
            self.about_window.lift()
            return
        win = self.about_window = tk.Toplevel(self.root)
        win.title("About PhotoPrivacy")
        win.transient(self.help_window or self.root)
        frame = ttk.Frame(win, style="Panel.TFrame", padding=20)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text=APP_NAME, image=icon(win, "brand", size=40), compound="left",
                  style="Wordmark.TLabel").pack(anchor="w")
        ttk.Label(frame, text=f"Version {VERSION}", style="Muted.Panel.TLabel").pack(anchor="w", pady=(5, 12))
        for paragraph in (
                "PhotoPrivacy cleans and redacts photos and edits embedded metadata on this computer. "
                "It works offline.",
                "Built with Python, Tcl/Tk, Pillow and ExifTool. Place data comes from GeoNames "
                "contributors and the US Census Bureau. Device presets use documented public camera samples."):
            ttk.Label(frame, text=paragraph, wraplength=round(385 * scale(win)), justify="left",
                      style="Panel.TLabel").pack(anchor="w", pady=(0, 12))
        actions = ttk.Frame(frame, style="Panel.TFrame")
        actions.pack(fill="x", pady=(3, 0))
        ttk.Button(actions, text="Open acknowledgments", command=self.open_acknowledgments).pack(side="left")
        close = ttk.Button(actions, text="Close", command=win.destroy)
        close.pack(side="right")
        close.focus_set()
        win.bind("<Escape>", lambda _: win.destroy())

    def open_acknowledgments(self):
        path = acknowledgments_path()
        try:
            if path.is_dir():
                os.startfile(path)
            else:
                os.startfile("notepad.exe", arguments=f'"{path}"')
        except OSError:
            messagebox.showerror("Acknowledgments", f"Open the bundled notices at\n{path}", parent=self.about_window)

    def dropped(self, paths):
        if self.root.grab_current():
            return
        tab = self.workspaces[self.tabs.index("current")]
        if tab is self.batch or any(Path(path).is_dir() for path in paths):
            self.to_batch(paths)
        elif tab is self.clean:
            self.clean.open_paths(paths, append=True)
        elif tab is self.edit and len(paths) == 1:
            self.edit.open_source(Path(paths[0]).resolve())
        else:
            self.tabs.select(self.quick)
            self.quick.open_paths(paths)

    def to_batch(self, paths):
        self.tabs.select(self.batch)
        self.batch.add_paths(paths)

    def paste(self, event):
        tab = self.workspaces[self.tabs.index("current")]
        if (tab is self.batch or tab.busy or self.root.grab_current() or
                event.widget.winfo_class() in ("Text","Entry","TEntry","TSpinbox","TCombobox")):
            return
        from clipboard_photo import paste_photo
        def ready(photo):
            if self.tabs.select() != str(tab) or tab.busy:
                return
            if tab is self.edit:
                tab.open_source(photo)
            else:
                tab.open_paths([photo], **({"append": True} if tab is self.clean else {}))
        self.jobs.run(paste_photo, ready, tab.status.set)
        return "break"

    def source_menu(self, event=None):
        tab = self.workspaces[self.tabs.index("current")]
        if tab is self.clean:
            path = tab.preview.path
            binding = tab.sources.get(path)
        elif tab is self.quick:
            path = tab.path
            binding = tab.bindings.get(path)
        elif tab is self.edit:
            path, binding = tab.path, tab.binding
        else:
            chosen = tab.queue.selection()
            path = tab.items[int(chosen[0])].path if chosen else None
            binding = SourceBinding()
        menu = tk.Menu(self.root, tearoff=False)
        paint_classic(menu.master)
        menu.add_command(label="Same photo · Visual edits follow" if path else "Select a photo first", state="disabled")
        if path and binding:
            for page, key, title in zip(self.workspaces, ("quick","view","redact"), self.titles):
                if tab is not page:
                    menu.add_command(label=title, command=lambda k=key: self.transfer_photo(k,path,binding))
            if tab is self.clean and path in tab.receipts and not tab.receipt_notice(path):
                item = tab.receipts[path]
                menu.add_command(label="Compare saved copy", command=lambda:
                    self.compare_photos(path, binding, item.destination, item.metrics["sha256"]))
        menu.bind("<Unmap>", lambda _: self.root.after_idle(menu.destroy))
        menu.tk_popup(self.logo.winfo_rootx(), self.logo.winfo_rooty()+self.logo.winfo_height())
        return "break"

    def transfer_photo(self, target, path, binding):
        if target == "view":
            self.tabs.select(self.edit)
            if self.edit.path == path and self.edit.binding is binding:
                self.edit.sync_visual()
                self.edit.show_view("Overview")
                return
            if not self.edit.busy:
                self.edit.show_view("Overview")
                self.edit.open_source(path, binding)
        elif target == "redact":
            self.tabs.select(self.clean)
            if not self.clean.busy:
                path = self.clean.editor_path(path)
                existing = self.clean.sources.get(path)
                if self.clean.preview.path == path and self.clean.preview.current_pending:
                    self.clean.status.set("Apply or cancel the pending edit before saving.")
                    return
                if existing and existing.digest != binding.digest:
                    self.clean.status.set("Different source already open. Review its edits before removing it.")
                    return
                if path not in self.visuals.parked:
                    self.clean.sources.setdefault(path, binding)
                self.clean.open_paths([path], append=True)
        else:
            self.tabs.select(self.quick)
            self.quick.open_paths([path], binding)

    def open_verified(self, dest, digest):
        binding = SourceBinding()
        binding.digest = bytes.fromhex(digest)
        self.tabs.select(self.edit)
        self.edit.show_view("Overview")
        self.edit.open_source(dest, binding, role="Verified copy")

    def compare_photos(self, path, binding, dest, digest):
        revision = self.visuals.current(path, binding.identity)
        def read():
            output = SourceBinding()
            output.digest = bytes.fromhex(digest)
            with binding.read(path), output.read(dest):
                if artifact_status(dest, digest) != "verified":
                    raise PhotoError("The saved copy changed or is unavailable.")
                before = inspect_photo(path, binding, locate=False)[1]
                after = inspect_photo(dest, output, locate=False)[1]
                if not after.strict:
                    raise PhotoError("Saved copy structure could not be confirmed.")
                return before, after
        def show(pair):
            if self.visuals.current(path, binding.identity) is not revision:
                messagebox.showwarning("Earlier copy", "Visual edits changed. Review the photo again.", parent=self.root)
                return
            before, after = pair
            comparison_window(self.root, before, after.fields, output=after,
                              inspect=lambda: self.open_verified(dest, digest))
        self.jobs.run(read, show, lambda msg: messagebox.showwarning("Comparison unavailable", msg, parent=self.root))

    def shortcut(self, event, action):
        if self.tabs.select() == str(self.quick):
            if action in ("open","save"):
                (self.quick.choose if action == "open" else self.quick.export)()
                return "break"
            return
        if self.tabs.select() == str(self.edit) and self.edit.view != "Edit metadata":
            if action == "open":
                self.edit.open_photo()
                return "break"
            return
        if self.tabs.select() == str(self.batch):
            commands = {"open": self.batch.choose_folders, "save": self.batch.start, "cancel": self.batch.cancel}
            if action in commands:
                commands[action]()
                return "break"
            return
        clean = self.tabs.select() == str(self.clean)
        tab = self.clean if clean else self.edit
        if tab.busy:
            return
        if action == "open":
            (tab.choose if clean else tab.open_button).invoke()
        elif action == "save":
            tab.save.invoke()
        elif action == "cancel":
            if clean:
                if tab.preview.reviewing:
                    tab.leave_review()
                else:
                    tab.preview.cancel_current()
            elif tab.form_open:
                tab.close_form()
            elif tab.preset_open:
                tab.close_presets()
        elif not clean or event.widget.winfo_class() in ("Entry", "TEntry", "Text", "TCombobox", "TSpinbox"):
            return
        elif action in ("undo", "redo"):
            getattr(tab, action).invoke()
        elif tab.preview.image and not tab.preview.expanded.get():
            getattr(tab.preview, action)()
        return "break"

    def request_close(self):
        if self.root.grab_current():
            return
        if getattr(self, "_closing", False):
            return
        if self.quick.busy or self.clean.busy or self.edit.busy:
            if not getattr(self, "_close_wait", None):
                def retry():
                    self._close_wait = None
                    self.request_close()
                self._close_wait = self.root.after(80, retry)
            return
        # Only discard on final close. Cancel in any workspace leaves the others intact.
        def remaining():
            self.edit.guard_changes(check_batch)

        def check_batch():
            edit_state = self.edit.state_key()
            self.batch.guard_changes(lambda: finish(edit_state))

        def finish(edit_state):
            if self.clean.state_key() == snapshot and self.edit.state_key() == edit_state:
                self.close()
            else:
                self.request_close()

        snapshot = self.clean.state_key()
        self.clean.guard_changes(remaining)

    def close(self):
        self._closing = True
        if getattr(self, "_close_wait", None):
            self.root.after_cancel(self._close_wait)
        self.root.after_cancel(self.system_timer)
        self.detach_drop()
        self.root.withdraw()
        self.batch.shutdown()
        self.jobs.close()
        self.root.destroy()


def main():
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PhotoPrivacy.Desktop")
        # Keep Tk pointer coordinates and the 100% bitmap in physical display pixels.
        # An interpreter with its own DPI manifest already has an awareness context.
        set_dpi = ctypes.windll.user32.SetProcessDpiAwarenessContext
        set_dpi.argtypes = [ctypes.c_void_p]
        set_dpi(-4)  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
    window = tk.Tk()
    App(window)
    window.mainloop()


if __name__ == "__main__":
    main()
# SPDX-License-Identifier: MPL-2.0
