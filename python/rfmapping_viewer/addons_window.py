"""Tk add-on catalog and user-directed install/update actions."""

import queue
import threading

from rfmapping_viewer import addons
from rfmapping_viewer.tk_support import messagebox, tk, ttk


class AddonsWindow(tk.Toplevel):
    def __init__(self, parent, store):
        super().__init__(parent)
        self.title("Add-ons")
        self.geometry("610x365")
        self.minsize(420, 285)
        self.store = store
        self.catalog = {}
        self.tag = ""
        self.busy = False
        self.installing = False
        self.protocol("WM_DELETE_WINDOW", self.request_close)
        self.results = queue.SimpleQueue()
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.list = ttk.Treeview(self, columns=("status",), show="tree headings", selectmode="browse")
        self.list.heading("#0", text="Utility")
        self.list.heading("status", text="Version")
        self.list.column("#0", width=235)
        self.list.column("status", width=170)
        self.list.grid(sticky="nsew", padx=12, pady=10)
        self.list.bind("<<TreeviewSelect>>", lambda _event: self._selection())
        self.details = tk.StringVar(self)
        self.status = tk.StringVar(self)
        ttk.Label(self, textvariable=self.details, wraplength=500).grid(sticky="w", padx=14)
        ttk.Label(self, textvariable=self.status, wraplength=500).grid(sticky="w", padx=14, pady=6)
        buttons = ttk.Frame(self)
        buttons.grid(sticky="ew", padx=12, pady=(0, 12))
        self.refresh = ttk.Button(buttons, text="Check for updates", command=self._fetch)
        self.refresh.pack(side="left")
        self.install = ttk.Button(buttons, text="Install", command=self._install)
        self.install.pack(side="right")
        self.remove = ttk.Button(buttons, text="Uninstall", command=self._remove)
        self.remove.pack(side="right", padx=6)
        self._populate()
        self._fetch()

    def can_close(self):
        if self.installing:
            messagebox.showinfo("Add-ons", "Wait for the installation to finish.", parent=self)
        return not self.installing

    def request_close(self):
        if self.can_close():
            self.destroy()

    def _populate(self):
        selected = self.list.selection()
        self.installed = self.store.installed()
        self.items = self.installed | self.catalog
        self.list.delete(*self.list.get_children())
        for key, item in sorted(self.items.items(), key=lambda pair: pair[1].name):
            current = self.installed.get(key)
            status = f"Available {item.version}"
            if current:
                status = f"Installed {current.version}"
                if item.version_parts > current.version_parts:
                    status += f" → {item.version}"
            self.list.insert("", "end", iid=key, text=item.name, values=(status,))
        if self.items:
            self.list.selection_set(selected[0] if selected and selected[0] in self.items else self.list.get_children()[0])
        self._selection()

    def _selection(self):
        selected = self.list.selection()
        key = selected[0] if selected else None
        current, item = self.installed.get(key), self.catalog.get(key)
        self.details.set(self.items[key].description if key else "")
        self.install.configure(text="Update" if current else "Install",
            state="normal" if not self.busy and item and (not current or item.version_parts > current.version_parts) else "disabled")
        self.remove.configure(state="normal" if current and not self.busy else "disabled")
        self.refresh.configure(state="disabled" if self.busy else "normal")

    def _job(self, status, action, done):
        self.busy = True
        self._selection()
        self.status.set(status)

        def work():
            try:
                self.results.put((action(), None))
            except Exception as exc:
                self.results.put((None, str(exc)))

        def poll():
            try:
                result, error = self.results.get_nowait()
            except queue.Empty:
                self.after(100, poll)
                return
            self.busy = self.installing = False
            if error:
                self.status.set(error)
            else:
                done(result)
            self._populate()

        threading.Thread(target=work, daemon=True).start()
        self.after(100, poll)

    def _fetch(self):
        def received(result):
            self.tag, self.catalog = result
            self.status.set("Catalog is up to date.")
        self._job("Checking GitHub releases…", addons.catalog, received)

    def _install(self):
        item = self.catalog[self.list.selection()[0]]
        self.installing = True
        url = f"{addons.DOWNLOAD}/{self.tag}/{item.asset}"
        def installed(_result):
            self.status.set(f"{item.name} {item.version} installed.")
        self._job(f"Downloading {item.name}…", lambda: self.store.install(item, addons.fetch(url)), installed)

    def _remove(self):
        item = self.installed[self.list.selection()[0]]
        try:
            self.store.remove(item)
        except OSError as exc:
            self.status.set(str(exc))
        else:
            self.status.set(f"{item.name} uninstalled.")
        self._populate()
