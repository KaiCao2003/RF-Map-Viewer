"""Browse and manage independently installed RF Map Viewer add-ons."""

import queue
import sqlite3
import sys
import threading
import webbrowser
from urllib.parse import urlsplit

from rfmapping_viewer import addons
from rfmapping_viewer.keyboard import bind_action
from rfmapping_viewer.tk_support import messagebox, tk, ttk


_INSTALLED = "installed"
# Pin the guide and its relative links to the author kit shipped with this viewer.
_DEVELOPER_GUIDE = (
    f"https://github.com/{addons.REPO}/blob/5e69b3423d52f7c8a4a0a081af05d49669640c7f/"
    "contracts/python-addons.md#build-and-try-your-first-add-on"
)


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
        self.source = ""
        self.sources = store.sources()
        self.busy = self.installing = False
        self._poll_id = None
        self.native_view = None
        self.protocol("WM_DELETE_WINDOW", self.request_close)
        self.bind("<Escape>", lambda _event: self.request_close())
        bind_action(self, "w", self.request_close)
        self.status = tk.StringVar(self)

        view_class = _native_view_class(self)
        if view_class:
            self.geometry("640x335")
            self.minsize(465, 175)
            self.update_idletasks()
            self.native_view = view_class(self, self._fetch, self._install, self._remove)
        else:
            self.geometry("610x365")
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
        self.sources_button = ttk.Menubutton(buttons, text="Sources")
        self.sources_button.pack(side="left", padx=6)
        self.sources_menu = tk.Menu(self.sources_button, tearoff=False, postcommand=self._build_sources_menu)
        self.sources_button.configure(menu=self.sources_menu)
        self.source_choice = tk.StringVar(self)
        self.install = ttk.Button(buttons, text="Install", command=lambda: self._install(self.list.selection()[0]))
        self.install.pack(side="right")
        self.remove = ttk.Button(buttons, text="Uninstall", command=lambda: self._remove(self.list.selection()[0]))
        self.remove.pack(side="right", padx=6)
        self.toggle_output = ttk.Button(buttons, command=lambda: self._toggle_output(self.list.selection()[0]))
        buttons.update_idletasks()
        self.minsize(max(420, buttons.winfo_reqwidth() + 24), 285)

    def source_choices(self):
        return [("", "Official catalog"), (_INSTALLED, "Installed add-ons")] + [(url, url) for url in self.sources]

    def _build_sources_menu(self):
        self.sources_menu.delete(0, "end")
        self.source_choice.set(self.source)
        for key, label in self.source_choices():
            self.sources_menu.add_radiobutton(label=label, value=key, variable=self.source_choice,
                                              command=lambda source=key: self.select_source(source))
        self.sources_menu.add_separator()
        self.sources_menu.add_command(label="Add Source…", command=self.add_source)
        if self.source in self.sources:
            self.sources_menu.add_command(label="Remove This Source", command=self.remove_source)
        self.sources_menu.add_separator()
        self.sources_menu.add_command(label="Add-on Developer Guide", command=self.open_developer_guide)

    def open_developer_guide(self):
        webbrowser.open(_DEVELOPER_GUIDE)

    def add_source(self):
        from tkinter.simpledialog import askstring

        url = askstring("Add Source", "Catalog JSON URL", parent=self)
        if url is None:
            return
        try:
            url = addons.http_url(url.strip())
        except ValueError as error:
            self.status.set(str(error))
            self._update_controls()
            return
        self.select_source(url, subscribe=url not in self.sources)

    def remove_source(self):
        if self.installing or self.source not in self.sources:
            return
        try:
            self.store.remove_source(self.source)
            self.sources = self.store.sources()
        except (OSError, sqlite3.Error) as exc:
            self.status.set(str(exc))
            self._update_controls()
            return
        self.select_source(_INSTALLED)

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
        if self.source == _INSTALLED:
            self.title("Installed Add-ons")
            self.items = self.installed.copy()
        else:
            self.title(f"Add-ons · {urlsplit(self.source).netloc}" if self.source else "Add-ons")
            self.items = {key: item for key, item in self.installed.items()
                          if item.source_url == self.source} | self.catalog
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
            self.native_view.update(self.items, self.installed, self.busy, self.status.get(), installing=self.installing)
            return
        selected = self.list.selection()
        key = selected[0] if selected else None
        current, item = self.installed.get(key), self.catalog.get(key)
        self.details.set(self.items[key].description if key else "")
        self.install.configure(text="Update" if current else "Install",
            state="normal" if not self.busy and item and item.compatible
            and (not current or item.update_available(current)) else "disabled")
        self.remove.configure(state="normal" if current and not self.busy
                              and current.source_url == self.items[key].source_url else "disabled")
        if current and "output_workspace" in current.contributes and current.source_url == self.items[key].source_url:
            self.toggle_output.configure(text="Disable Output" if current.output_enabled else "Enable Output",
                                         state="disabled" if self.busy else "normal")
            self.toggle_output.pack(side="right")
        else:
            self.toggle_output.pack_forget()
        self.refresh.configure(text="Refresh" if self.source == _INSTALLED else "Check for updates",
                               state="disabled" if self.busy else "normal")
        self.sources_button.configure(state="disabled" if self.installing else "normal")

    def _job(self, status, action, done):
        self.busy = True
        self.status.set(status)
        self._update_controls()
        results = queue.SimpleQueue()

        def work():
            try:
                results.put((action(), None))
            except Exception as exc:
                results.put((None, str(exc)))

        def poll():
            self._poll_id = None
            try:
                result, error = results.get_nowait()
            except queue.Empty:
                self._poll_id = self.after(100, poll)
                return
            self.busy = self.installing = False
            if error is not None:
                self.status.set(error)
            else:
                try:
                    done(result)
                except (OSError, sqlite3.Error) as exc:
                    self.status.set(str(exc))
            self._populate()

        threading.Thread(target=work, daemon=True).start()
        self._poll_id = self.after(100, poll)

    def _fetch(self):
        if not self.busy:
            self.select_source(self.source)

    def select_source(self, source, *, subscribe=False):
        if self.installing:
            return
        # A slow catalog must leave other sources and offline installs accessible.
        if self._poll_id is not None:
            self.after_cancel(self._poll_id)
            self._poll_id = None
            self.busy = False
        if source in addons.OFFICIAL_CATALOG_URLS:
            source, subscribe = "", False
        if source == _INSTALLED:
            self.source, self.tag, self.catalog = source, "", {}
            self.status.set(f"{len(self.store.installed())} installed")
            self._populate()
            return
        if source != self.source and not subscribe:
            self.source, self.tag, self.catalog = source, "", {}
            self._populate()

        def load():
            if not source:
                return addons.desktop_catalog()
            return "", addons.catalog_from_url(source)

        def received(result):
            if subscribe:
                self.store.add_source(source)
                self.sources = self.store.sources()
            self.source = source
            self.tag, self.catalog = result
            count = len(self.catalog)
            self.status.set(f"{count} add-on{'s' if count != 1 else ''} · {len(self.store.installed())} installed")
        self._job("Checking add-on source…" if source else "Checking official catalog…", load, received)

    def _install(self, key):
        if self.busy or key not in self.catalog:
            return
        item = self.catalog[key]
        current = self.installed.get(key)
        if not item.compatible or (current and not item.update_available(current)):
            return
        if item.install_message.strip():
            action = "Update" if current else "Install"
            if not messagebox.askokcancel(
                item.name, f"{action} {item.name}?", detail=item.install_message,
                icon="warning", default="cancel", parent=self,
            ):
                return
        self.installing = True
        url = item.download_url or f"{addons.DOWNLOAD}/{self.tag}/{item.asset}"

        def installed(_result):
            self.status.set(f"{item.name} {item.version} installed.")
            if self.on_change:
                self.on_change()
        self._job(f"Downloading {item.name}…", lambda: self.store.install(item, addons.fetch(url)), installed)

    def _toggle_output(self, key):
        item = self.installed.get(key)
        if self.busy or item is None:
            return
        try:
            self.store.set_output_enabled(item, not item.output_enabled)
        except (OSError, ValueError, sqlite3.Error) as exc:
            self.status.set(str(exc))
        else:
            self.status.set(f"{item.name} {'disabled' if item.output_enabled else 'enabled'}.")
        self._populate()

    def _remove(self, key):
        if self.busy or key not in self.installed or key not in self.items:
            return
        item = self.installed[key]
        if item.source_url != self.items[key].source_url:
            return
        try:
            self.store.remove(item)
        except (OSError, ValueError, sqlite3.Error) as exc:
            self.status.set(str(exc))
        else:
            if self.on_change:
                self.on_change()
            status = f"{item.name} removed."
            if key in self.open_addon_ids:
                status += " Its open windows still work until you close them."
            self.status.set(status)
        self._populate()
