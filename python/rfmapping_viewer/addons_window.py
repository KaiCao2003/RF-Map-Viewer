"""Browse and manage independently installed RF Map Viewer add-ons."""

import queue
import sys
import threading

from rfmapping_viewer import addons
from rfmapping_viewer.keyboard import bind_action
from rfmapping_viewer.tk_support import messagebox, tk, ttk


def _native_view_class(window):
    if sys.platform == "darwin" and window.tk.call("tk", "windowingsystem") == "aqua":
        from rfmapping_viewer.macos_addons import NativeAddonsView
        return NativeAddonsView
    return None


class AddonsWindow(tk.Toplevel):
    def __init__(self, parent, store, on_change=None, *, open_addon_ids=()):
        super().__init__(parent)
        self.title("Add-ons")
        self.store = store
        self.on_change = on_change
        self.open_addon_ids = open_addon_ids
        self.catalog = {}
        self.tag = ""
        self.busy = self.installing = False
        self._poll_id = None
        self.native_view = None
        self.protocol("WM_DELETE_WINDOW", self.request_close)
        self.bind("<Escape>", lambda _event: self.request_close())
        bind_action(self, "w", self.request_close)
        self.results = queue.SimpleQueue()
        self.status = tk.StringVar(self)

        view_class = _native_view_class(self)
        if view_class:
            self.geometry("640x335")
            self.minsize(465, 175)
            self.update_idletasks()
            self.native_view = view_class(self, self._fetch, self._install, self._remove)
        else:
            self.geometry("610x365")
            self.minsize(420, 285)
            self._build_tk_list()
        self._populate()
        self._fetch()

    def _build_tk_list(self):
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.list = ttk.Treeview(self, columns=("status",), show="tree headings", selectmode="browse")
        self.list.heading("#0", text="Add-on")
        self.list.heading("status", text="Version")
        self.list.column("#0", width=235)
        self.list.column("status", width=170)
        self.list.grid(sticky="nsew", padx=12, pady=10)
        self.list.bind("<<TreeviewSelect>>", lambda _event: self._update_controls())
        self.details = tk.StringVar(self)
        ttk.Label(self, textvariable=self.details, wraplength=500).grid(sticky="w", padx=14)
        ttk.Label(self, textvariable=self.status, wraplength=500).grid(sticky="w", padx=14, pady=6)
        buttons = ttk.Frame(self)
        buttons.grid(sticky="ew", padx=12, pady=(0, 12))
        self.refresh = ttk.Button(buttons, text="Check for updates", command=self._fetch)
        self.refresh.pack(side="left")
        self.install = ttk.Button(buttons, text="Install", command=lambda: self._install(self.list.selection()[0]))
        self.install.pack(side="right")
        self.remove = ttk.Button(buttons, text="Uninstall", command=lambda: self._remove(self.list.selection()[0]))
        self.remove.pack(side="right", padx=6)

    def can_close(self):
        if self.installing:
            messagebox.showinfo("Add-ons", "Wait for the installation to finish.", parent=self)
        return not self.installing

    def request_close(self):
        if self.can_close():
            self.destroy()

    def destroy(self):
        if self._poll_id is not None:
            self.after_cancel(self._poll_id)
            self._poll_id = None
        if self.native_view is not None:
            self.native_view.detach()
            self.native_view = None
        super().destroy()

    def _populate(self):
        self.installed = self.store.installed()
        self.items = self.installed | self.catalog
        if self.native_view is not None:
            self._update_controls()
            return
        selected = self.list.selection()
        self.list.delete(*self.list.get_children())
        for key, item in sorted(self.items.items(), key=lambda pair: pair[1].name):
            current = self.installed.get(key)
            self.list.insert("", "end", iid=key, text=item.name, values=(item.version_label(current),))
        if self.items:
            self.list.selection_set(selected[0] if selected and selected[0] in self.items else self.list.get_children()[0])
        self._update_controls()

    def _update_controls(self):
        if self.native_view is not None:
            self.native_view.update(self.items, self.installed, self.busy, self.status.get())
            return
        selected = self.list.selection()
        key = selected[0] if selected else None
        current, item = self.installed.get(key), self.catalog.get(key)
        self.details.set(self.items[key].description if key else "")
        self.install.configure(text="Update" if current else "Install",
            state="normal" if not self.busy and item and item.compatible
            and (not current or item.update_available(current)) else "disabled")
        self.remove.configure(state="normal" if current and not self.busy else "disabled")
        self.refresh.configure(state="disabled" if self.busy else "normal")

    def _job(self, status, action, done):
        self.busy = True
        self.status.set(status)
        self._update_controls()

        def work():
            try:
                self.results.put((action(), None))
            except Exception as exc:
                self.results.put((None, str(exc)))

        def poll():
            self._poll_id = None
            try:
                result, error = self.results.get_nowait()
            except queue.Empty:
                self._poll_id = self.after(100, poll)
                return
            self.busy = self.installing = False
            if error:
                self.status.set(error)
            else:
                done(result)
            self._populate()

        threading.Thread(target=work, daemon=True).start()
        self._poll_id = self.after(100, poll)

    def _fetch(self):
        if self.busy:
            return

        def received(result):
            self.tag, self.catalog = result
            count = len(self.catalog)
            self.status.set(f"{count} add-on{'s' if count != 1 else ''} · {len(self.store.installed())} installed")
        self._job("Checking GitHub releases…", addons.catalog, received)

    def _install(self, key):
        if self.busy or key not in self.catalog:
            return
        item = self.catalog[key]
        if not item.compatible:
            return
        # The original File Labels package stored edits in the user's profile.
        if key == "file_labels" and item.api_version >= 2:
            action = "Update" if key in self.installed else "Install"
            if not messagebox.askokcancel(
                "File Labels", f"{action} File Labels?",
                detail="Saving labels changes the RF file itself. Older viewers may ignore the labels "
                       "or be unable to open the edited file.\n\nBack up the file before saving. "
                       "Uninstalling File Labels leaves saved edits in place. Without a backup, "
                       "you’ll need to rerun the original analysis to generate a fresh RF file.",
                icon="warning", default="cancel", parent=self,
            ):
                return
        self.installing = True
        url = f"{addons.DOWNLOAD}/{self.tag}/{item.asset}"

        def installed(_result):
            self.status.set(f"{item.name} {item.version} installed.")
            if self.on_change:
                self.on_change()
        self._job(f"Downloading {item.name}…", lambda: self.store.install(item, addons.fetch(url)), installed)

    def _remove(self, key):
        if self.busy or key not in self.installed:
            return
        item = self.installed[key]
        try:
            self.store.remove(item)
        except OSError as exc:
            self.status.set(str(exc))
        else:
            if self.on_change:
                self.on_change()
            status = f"{item.name} removed."
            if key in self.open_addon_ids:
                status += " Its open windows still work until you close them."
            self.status.set(status)
        self._populate()
