"""Browse and manage independently installed RF Map Viewer utilities."""

import queue
import threading

from rfmapping_viewer import addons
from rfmapping_viewer.tk_support import messagebox, scroll_canvas_precise, tk, ttk


def _draw_icon(canvas, key, color):
    stroke = dict(fill=color, width=2, capstyle="round", joinstyle="round")
    if key == "roi":
        canvas.create_line(5, 10, 14, 5, 23, 11, 20, 21, 9, 23, 5, 10, **stroke)
        for x, y in ((5, 10), (23, 11), (9, 23)):
            canvas.create_oval(x - 2, y - 2, x + 2, y + 2, fill=color, outline="")
    elif key == "ccg":
        for x, y in ((4, 20), (9, 16), (14, 6), (19, 12), (24, 18)):
            canvas.create_line(x, y, x, 23, **stroke)
    elif key == "companions":
        canvas.create_line(2, 16, 8, 16, 11, 8, 15, 23, 19, 5, 21, 16, 26, 16, **stroke)
    else:
        canvas.create_line(4, 9, 14, 4, 24, 9, 24, 20, 14, 25, 4, 20, 4, 9, **stroke)
        canvas.create_line(4, 9, 14, 14, 24, 9, **stroke)
        canvas.create_line(14, 14, 14, 25, **stroke)


class AddonRow(tk.Frame):
    def __init__(self, parent, window, item, current):
        super().__init__(parent, background=window.surface, padx=16, pady=10)
        self.columnconfigure(1, weight=1)
        icon = tk.Canvas(self, width=28, height=28, background=window.surface,
                         borderwidth=0, highlightthickness=0, takefocus=False)
        icon.grid(row=0, column=0, sticky="w", padx=(0, 13))
        _draw_icon(icon, item.id, window.accent)

        text = tk.Frame(self, background=window.surface)
        text.grid(row=0, column=1, sticky="ew", padx=(0, 12))
        text.columnconfigure(0, weight=1)
        common = dict(background=window.surface, anchor="w", justify="left", width=1)
        title = tk.Label(text, text=item.name, foreground=window.ink, font=window.title_font, **common)
        title.grid(row=0, column=0, sticky="ew")
        description = tk.Label(text, text=item.description, foreground=window.secondary, font="TkDefaultFont", **common)
        description.grid(row=1, column=0, sticky="ew")
        update = current is not None and item.version_parts > current.version_parts
        version = f"Version {item.version}"
        if current:
            version = f"Installed {current.version}"
            if update:
                version += f" · {item.version} available"

        def wrap(event):
            for label in (title, description):
                label.configure(wraplength=max(1, event.width - 4))
        text.bind("<Configure>", wrap)

        trailing = tk.Frame(self, background=window.surface)
        trailing.grid(row=0, column=2, sticky="e")
        actions = tk.Frame(trailing, background=window.surface)
        actions.pack(anchor="e")
        self.buttons = {}
        if not current or update:
            self._button(actions, window, "Update" if update else "Install", lambda: window._install(item))
        if current:
            self._button(actions, window, "Remove", lambda: window._remove(current))
        self.version = tk.Label(trailing, text=version, font="TkSmallCaptionFont",
                                background=window.surface, foreground=window.secondary)
        self.version.pack(anchor="e")

    def _button(self, parent, window, label, command):
        button = ttk.Button(parent, text=label, command=command, takefocus=True, style="AddonAction.TButton")
        button.pack(side="left", padx=(4 if self.buttons else 0, 0))
        button.bind("<FocusIn>", lambda _event: window.reveal(self))
        self.buttons[label] = button


class AddonsWindow(tk.Toplevel):
    def __init__(self, parent, store):
        super().__init__(parent)
        self.title("Add-ons")
        self.geometry("610x305")
        self.minsize(400, 175)
        self.store = store
        self.catalog = {}
        self.tag = ""
        self.busy = self.installing = False
        self.protocol("WM_DELETE_WINDOW", self.request_close)
        self.bind("<Escape>", lambda _event: self.request_close())
        self.results = queue.SimpleQueue()
        self.rows = {}
        self.status = tk.StringVar(self)

        aqua = self.tk.call("tk", "windowingsystem") == "aqua"
        self.surface = "systemTextBackgroundColor" if aqua else "#ffffff"
        self.ink = "systemLabelColor" if aqua else "#21242a"
        self.secondary = "systemSecondaryLabelColor" if aqua else "#565d66"
        self.accent = "systemControlAccentColor" if aqua else "#396892"
        self.title_font = (self.tk.call("font", "actual", "TkDefaultFont", "-family"),
                           self.tk.call("font", "actual", "TkDefaultFont", "-size"), "bold")
        ttk.Style(self).configure("AddonAction.TButton", padding=(5, 2))
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(self, background=self.surface, borderwidth=0, highlightthickness=0, takefocus=False)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.scrollbar.grid(row=0, column=1, sticky="ns")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.list = tk.Frame(self.canvas, background=self.surface)
        item = self.canvas.create_window(0, 0, anchor="nw", window=self.list)

        def resize(event):
            self.canvas.itemconfigure(item, width=event.width)
            self._scroll_range()

        self.canvas.bind("<Configure>", resize)
        self.list.bind("<Configure>", lambda _event: self._scroll_range())
        self.bind("<MouseWheel>", self._scroll)
        if self.tk.call("info", "commands", "tk::PreciseScrollDeltas"):
            self.bind("<TouchpadScroll>", lambda event: scroll_canvas_precise(self.canvas, event.delta))
        if self.tk.call("tk", "windowingsystem") == "x11":
            self.bind("<Button-4>", lambda _event: self.canvas.yview_scroll(-1, "units"))
            self.bind("<Button-5>", lambda _event: self.canvas.yview_scroll(1, "units"))
        self.empty = tk.Label(self.canvas, background=self.surface, foreground=self.secondary, font="TkDefaultFont")
        ttk.Separator(self).grid(row=1, column=0, columnspan=2, sticky="ew")
        footer_color = "systemWindowBackgroundColor" if aqua else "#f2f3f4"
        footer = tk.Frame(self, background=footer_color, padx=12, pady=7)
        footer.grid(row=2, column=0, columnspan=2, sticky="ew")
        footer.columnconfigure(0, weight=1)
        status = tk.Label(footer, textvariable=self.status, anchor="w", justify="left", width=1,
                          font="TkSmallCaptionFont", background=footer_color, foreground=self.secondary)
        status.grid(row=0, column=0, sticky="ew", padx=(3, 8))
        status.bind("<Configure>", lambda event: status.configure(wraplength=max(1, event.width - 4)))
        self.refresh = ttk.Button(footer, text="Check for Updates", command=self._fetch, takefocus=True,
                                  style="AddonAction.TButton")
        self.refresh.grid(row=0, column=1)
        self._populate()
        self._fetch()

    def _scroll_range(self):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        if self.list.winfo_height() > self.canvas.winfo_height():
            self.scrollbar.grid()
        else:
            self.scrollbar.grid_remove()

    def _scroll(self, event):
        if self.canvas.yview() != (0.0, 1.0) and event.delta:
            steps = max(1, abs(event.delta) // 120)
            self.canvas.yview_scroll(-steps if event.delta > 0 else steps, "units")

    def reveal(self, row):
        self.update_idletasks()
        top = self.canvas.canvasy(0)
        bottom = row.winfo_y() + row.winfo_height()
        if row.winfo_y() < top:
            self.canvas.yview_moveto(row.winfo_y() / self.list.winfo_height())
        elif bottom > top + self.canvas.winfo_height():
            self.canvas.yview_moveto((bottom - self.canvas.winfo_height()) / self.list.winfo_height())

    def can_close(self):
        if self.installing:
            messagebox.showinfo("Add-ons", "Wait for the installation to finish.", parent=self)
        return not self.installing

    def request_close(self):
        if self.can_close():
            self.destroy()

    def _populate(self):
        focused = self.focus_get()
        previous = next((key for key, row in self.rows.items() if focused in row.buttons.values()), None)
        for child in self.list.winfo_children():
            child.destroy()
        self.rows.clear()
        installed = self.store.installed()
        items = installed | self.catalog
        if items:
            self.empty.place_forget()
        else:
            self.empty.configure(text="No add-ons available." if self.tag else "Catalog unavailable.")
            self.empty.place(relx=.5, rely=.5, anchor="center")
        for item in sorted(items.values(), key=lambda entry: entry.name.casefold()):
            if self.rows:
                ttk.Separator(self.list).pack(fill="x", padx=(57, 16))
            row = AddonRow(self.list, self, item, installed.get(item.id))
            self.rows[item.id] = row
            row.pack(fill="x")
        if previous in self.rows:
            next(iter(self.rows[previous].buttons.values())).focus_set()
        self._set_busy(False)

    def _set_busy(self, busy):
        self.busy = busy
        state = ["disabled"] if busy else ["!disabled"]
        self.refresh.state(state)
        for row in self.rows.values():
            for button in row.buttons.values():
                button.state(state)

    def _job(self, status, action, done):
        self._set_busy(True)
        if not self.rows:
            self.empty.configure(text=status)
            self.status.set("")
        else:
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
            self.installing = False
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
            count = len(self.catalog)
            self.status.set(f"{count} add-on{'s' if count != 1 else ''} · {len(self.store.installed())} installed")
        self._job("Checking GitHub releases…", addons.catalog, received)

    def _install(self, item):
        self.installing = True
        url = f"{addons.DOWNLOAD}/{self.tag}/{item.asset}"

        def installed(_result):
            self.status.set(f"{item.name} {item.version} installed.")
        self._job(f"Downloading {item.name}…", lambda: self.store.install(item, addons.fetch(url)), installed)

    def _remove(self, item):
        try:
            self.store.remove(item)
        except OSError as exc:
            self.status.set(str(exc))
        else:
            self.status.set(f"{item.name} removed.")
        self._populate()
