"""Nonmodal starting point for RF documents and application utilities."""

from __future__ import annotations

import sys
import sysconfig
from pathlib import Path
from tkinter import font as tkfont
from typing import Callable, Sequence

from PIL import Image, ImageDraw, ImageTk

from rfmapping_viewer.companions import probe_name_for_rf
from rfmapping_viewer.constants import APP_DISPLAY_VERSION, _RECORDING_SESSION_RE
from rfmapping_viewer.tk_support import scroll_canvas_precise, tk, ttk


def welcome_size(window: tk.Misc) -> tuple[int, int]:
    return (680, 392) if window.tk.call("tk", "windowingsystem") == "aqua" else (480, 632)


def _recording_location(path: Path, *, summarize_session: bool) -> str:
    if summarize_session:
        session = next((p for p in path.parents if _RECORDING_SESSION_RE.fullmatch(p.name)), None)
        if session:
            date = session.name.split("_")[0]
            animal = session.parent.parent if session.parent.name == date else session.parent
            return "  ·  ".join(part for part in (animal.name, session.name, probe_name_for_rf(path)) if part)
    parent = path.parent
    home = Path.home()
    return str(Path("~") / parent.relative_to(home)) if parent.is_relative_to(home) else str(parent)


def _rounded_rectangle(canvas, x1, y1, x2, y2, radius, *, fill):
    width, height = int(x2 - x1), int(y2 - y1)
    if width < 2 or height < 2:
        return
    key = (width, height, radius, fill)
    if not hasattr(canvas, "_rounded_images"):
        canvas._rounded_images = {}
    if key not in canvas._rounded_images:
        # Tk's polygon corners are aliased on macOS; supersample the surface.
        bitmap = Image.new("RGB", (width * 4, height * 4), canvas.cget("background"))
        ImageDraw.Draw(bitmap).rounded_rectangle((0, 0, width * 4 - 1, height * 4 - 1),
                                                radius=radius * 4, fill=fill)
        canvas._rounded_images[key] = ImageTk.PhotoImage(
            bitmap.resize((width, height), Image.Resampling.LANCZOS), master=canvas)
    canvas.create_image(x1, y1, anchor="nw", image=canvas._rounded_images[key])


class WelcomeButton(ttk.Button):
    def __init__(self, master, *, command):
        root = master._root()
        style = ttk.Style(root)
        name = "WelcomeOpen"
        element = name + ".border"
        if element not in style.element_names():
            # Skin only the bezel; ttk retains button semantics and bindings.
            width = 360
            images = []
            for pressed, focused in ((False, False), (True, False), (False, True)):
                color = "#dedede" if pressed else "#ececec"
                bitmap = Image.new("RGB", (width * 4, 144), "white")
                draw = ImageDraw.Draw(bitmap)
                draw.rounded_rectangle((0, 0, width * 4 - 1, 143), radius=72,
                                       fill=color, outline="#7ca8e8" if focused else color, width=6)
                images.append(ImageTk.PhotoImage(bitmap.resize((width, 36), Image.Resampling.LANCZOS), master=root))
            setattr(root, "_" + name + "_images", images)
            style.element_create(element, "image", images[0], ("pressed", images[1]),
                                 ("focus", images[2]), sticky="nswe")
            layout = {"sticky": "nswe", "children": [("Button.label", {"sticky": "nswe"})]}
            style.layout(name + ".TButton", [(element, layout)])
            family = root.tk.call("font", "actual", "TkDefaultFont", "-family")
            style.configure(name + ".TButton", font=(family, -13), foreground="#242424", anchor="center")
            style.map(name + ".TButton", foreground=[("pressed", "#242424")])
        super().__init__(master, text="Open…", command=command,
                         style=name + ".TButton", takefocus=True)
        self.bind("<Return>", lambda event: self.invoke())


class RecentDocumentList(tk.Canvas):
    """A compact, keyboard-accessible list with filename and path typography."""

    _row_height = 48

    def __init__(self, master, *, open_recent):
        self._aqua = master.tk.call("tk", "windowingsystem") == "aqua"
        super().__init__(master, background="systemWindowBackgroundColor" if self._aqua else "#f7f7f7",
                         highlightthickness=0, takefocus=True)
        self.paths: tuple[Path, ...] = ()
        self._icons = {}
        self.selected: int | None = None
        self._open_recent = open_recent
        family = self.tk.call("font", "actual", "TkDefaultFont", "-family")
        self._name_font = tkfont.Font(self, family=family, size=-13, weight="bold" if self._aqua else "normal")
        self._path_font = tkfont.Font(self, family=family, size=-11)
        self.bind("<Configure>", self._draw)
        self.bind("<FocusIn>", self._draw)
        self.bind("<FocusOut>", self._draw)
        self.bind("<Button-1>", self._click)
        self.bind("<Double-1>", self._double_click)
        self.bind("<Return>", self.open_selected)
        self.bind("<Up>", lambda event: self._step(-1))
        self.bind("<Down>", lambda event: self._step(1))
        self.bind("<Home>", lambda event: self.select(0))
        self.bind("<End>", lambda event: self.select(len(self.paths) - 1))
        self._tk9_scrolling = int(str(self.tk.call("package", "present", "Tk")).split(".")[0]) >= 9
        self.bind("<MouseWheel>", self._scroll)
        if self._tk9_scrolling:
            self.bind("<TouchpadScroll>", lambda event: self._scroll(event, precise=True))
        self.bind("<Button-4>", lambda event: self.yview_scroll(-16 if self._tk9_scrolling else -1, "units"))
        self.bind("<Button-5>", lambda event: self.yview_scroll(16 if self._tk9_scrolling else 1, "units"))
        self.configure(yscrollincrement=1 if self._tk9_scrolling else 16)

    @property
    def selected_path(self) -> Path | None:
        return self.paths[self.selected] if self.selected is not None else None

    def refresh(self, paths: Sequence[Path]) -> None:
        previous = self.selected_path
        self.paths = tuple(paths)
        self._locations = tuple(_recording_location(path, summarize_session=self._aqua) for path in self.paths)
        if "nsimage" in self.tk.call("image", "types"):
            # Resolve the file type locally, including for unmounted recordings.
            for suffix in {p.suffix for p in self.paths if p.suffix} - self._icons.keys():
                try:
                    self._icons[suffix] = tk.Image("nsimage", master=self, cnf={
                        "source": suffix[1:], "as": "filetype", "width": 24, "height": 24,
                    })
                except tk.TclError:
                    # Launch Services may not have an icon for custom RF types.
                    self._icons[suffix] = None
        self.selected = None
        self.configure(scrollregion=(0, 0, 0, len(self.paths) * self._row_height))
        self.yview_moveto(0)
        self.select(self.paths.index(previous) if previous in self.paths else 0)

    def select(self, index: int) -> str:
        self.selected = min(max(index, 0), len(self.paths) - 1) if self.paths else None
        if self.selected is not None and self.winfo_ismapped():
            top = self.selected * self._row_height
            bottom = top + self._row_height
            height = self.winfo_height()
            if top < self.canvasy(0):
                self.yview_moveto(top / (len(self.paths) * self._row_height))
            elif bottom > self.canvasy(height):
                self.yview_moveto((bottom - height) / (len(self.paths) * self._row_height))
        self._draw()
        return "break"

    def open_selected(self, _event=None) -> str:
        if self.selected_path is not None:
            self._open_recent(self.selected_path)
        return "break"

    def _step(self, delta: int) -> str:
        return self.select((self.selected or 0) + delta)

    def _click(self, event) -> None:
        self.focus_set()
        index = int(self.canvasy(event.y) // self._row_height)
        if 0 <= index < len(self.paths):
            self.select(index)

    def _double_click(self, event) -> str:
        index = int(self.canvasy(event.y) // self._row_height)
        if 0 <= index < len(self.paths):
            self.select(index)
            self.open_selected()
        return "break"

    def _scroll(self, event, *, precise=False) -> str:
        if precise:
            scroll_canvas_precise(self, event.delta)
            return "break"
        if self._tk9_scrolling:
            delta = -int(event.delta / 120) * 16
        else:
            delta = -event.delta if sys.platform == "darwin" else -int(event.delta / 120)
        self.yview_scroll(delta, "units")
        return "break"

    @staticmethod
    def _abbreviate(text: str, font: tkfont.Font, width: int, *, keep_end=False) -> str:
        if font.measure(text) <= width:
            return text
        # Binary search avoids repeatedly measuring an entire long network path.
        low, high = 0, len(text)
        while low < high:
            count = (low + high + 1) // 2
            candidate = "…" + text[-count:] if keep_end else text[:count] + "…"
            if font.measure(candidate) <= width:
                low = count
            else:
                high = count - 1
        if not low:
            return "…"
        return "…" + text[-low:] if keep_end else text[:low] + "…"

    def _draw(self, _event=None) -> None:
        self.delete("all")
        width = self.winfo_width()
        for index, path in enumerate(self.paths):
            y = index * self._row_height
            name_color = "systemLabelColor" if self._aqua else "#252528"
            path_color = "systemSecondaryLabelColor" if self._aqua else "#74747a"
            if index == self.selected:
                focused = self.focus_get() == self
                if self._aqua:
                    fill = ("systemSelectedTextBackgroundColor" if focused
                            else "systemUnemphasizedSelectedTextBackgroundColor")
                    if focused:
                        name_color = path_color = "systemSelectedTextColor"
                    self.create_polygon(8, y + 1, width - 8, y + 1, width, y + 1, width, y + 9,
                                        width, y + 39, width, y + 47, width - 8, y + 47,
                                        8, y + 47, 0, y + 47, 0, y + 39, 0, y + 9, 0, y + 1,
                                        smooth=True, fill=fill)
                else:
                    _rounded_rectangle(self, 0, y, width, y + 47, 10,
                                       fill="#dce8f8" if focused else "#dedede")
            # The folded document outline keeps rows recognizable without extra copy.
            if (icon := self._icons.get(path.suffix)) is not None:
                self.create_image(12, y + 12, anchor="nw", image=icon)
            else:
                self.create_polygon(14, y + 11, 27, y + 11, 33, y + 17, 33, y + 36,
                                    14, y + 36, fill="white", outline="#a7a7ad", width=1)
                self.create_line(27, y + 11, 27, y + 17, 33, y + 17, fill="#a7a7ad")
                self.create_line(18, y + 24, 29, y + 24, fill="#c2c2c7")
                self.create_line(18, y + 29, 27, y + 29, fill="#c2c2c7")
            available = max(width - 58, 0)
            self.create_text(48, y + 16, anchor="w", fill=name_color, font=self._name_font,
                             text=self._abbreviate(path.name, self._name_font, available))
            self.create_text(48, y + 33, anchor="w", fill=path_color, font=self._path_font,
                             text=self._abbreviate(self._locations[index], self._path_font, available, keep_end=True))


class WelcomeFrame(tk.Frame):
    def __init__(
        self,
        master: tk.Misc,
        *,
        open_document: Callable[[], None],
        open_recent: Callable[[Path], None],
    ) -> None:
        super().__init__(master, background="white")
        family = self.tk.call("font", "actual", "TkDefaultFont", "-family")
        self._aqua = self.tk.call("tk", "windowingsystem") == "aqua"
        self._icon = self._app_icon(94 if self._aqua else 128)
        if self._aqua:
            self._build_macos(family, open_document, open_recent)
            self.bind("<Map>", self._focus_action)
        else:
            self._build_classic(family, open_document, open_recent)
        self.recent_list.configure(yscrollcommand=self._update_scrollbar)
        self.refresh_recent_documents(())

    def _app_icon(self, size):
        filename = "rf-mapping-viewer-icon-1024.png"
        if getattr(sys, "frozen", False):
            resources = Path(sys.executable).parent.parent / "Resources"
            icon_path = resources / ("RFMappingViewer.ico" if sys.platform == "win32" else filename)
        else:
            icon_path = Path(__file__).parent.parent / "assets" / filename
            if not icon_path.is_file():
                icon_path = Path(sysconfig.get_path("data")) / "share" / "rfmapping-viewer" / filename
        if not icon_path.is_file():
            return None
        if "nsimage" in self.tk.call("image", "types"):
            return tk.Image("nsimage", master=self, cnf={
                "source": str(icon_path), "as": "file", "width": size, "height": size,
            })
        with Image.open(icon_path) as icon:
            image = icon.convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
            return ImageTk.PhotoImage(image, master=self)

    def _build_macos(self, family, open_document, open_recent):
        body = "systemTextBackgroundColor"
        sidebar = "systemWindowBackgroundColor"
        label = "systemLabelColor"
        secondary = "systemSecondaryLabelColor"
        self.columnconfigure(2, weight=1)
        self.rowconfigure(0, weight=1)
        identity = tk.Frame(self, background=body, width=290)
        identity.grid(row=0, column=0, sticky="nsew")
        identity.grid_propagate(False)
        identity.columnconfigure(0, weight=1)
        identity.rowconfigure((0, 5), weight=1)
        if self._icon is not None:
            tk.Label(identity, image=self._icon, background=body, borderwidth=0).grid(row=1, column=0)
        tk.Label(identity, text="RF Map Viewer", background=body, foreground=label,
                 font=(family, -26, "bold"), borderwidth=0, padx=0, pady=0).grid(row=2, column=0, pady=(8, 2))
        tk.Label(identity, text=f"Version {APP_DISPLAY_VERSION}", background=body, foreground=secondary,
                 font=(family, -12), borderwidth=0, padx=0, pady=0).grid(row=3, column=0)
        self.open_button = ttk.Button(identity, text="Open RF Map…", command=open_document,
                                      default="active", takefocus=True)
        self.open_button.grid(row=4, column=0, pady=(26, 0), ipadx=12)
        self.open_button.bind("<Return>", self._open_with_return)

        tk.Frame(self, background="systemSeparatorColor", width=1).grid(row=0, column=1, sticky="ns")
        recent = tk.Frame(self, background=sidebar)
        recent.grid(row=0, column=2, sticky="nsew")
        recent.columnconfigure(0, weight=1)
        recent.rowconfigure(1, weight=1)
        tk.Label(recent, text="Recent Recordings", background=sidebar, foreground=label,
                 font=(family, -17, "bold"), borderwidth=0, padx=0, pady=0).grid(
                     row=0, column=0, sticky="w", padx=22, pady=(30, 13))
        self._list_body = tk.Frame(recent, background=sidebar)
        self._list_body.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))
        self._list_body.columnconfigure(0, weight=1)
        self._list_body.rowconfigure(0, weight=1)
        self.recent_list = RecentDocumentList(self._list_body, open_recent=open_recent)
        self._scrollbar = ttk.Scrollbar(self._list_body, orient="vertical", command=self.recent_list.yview)

        self._empty = tk.Frame(self._list_body, background=sidebar)
        clock = tk.Canvas(self._empty, width=30, height=30, background=sidebar,
                          highlightthickness=0, takefocus=False)
        clock.create_oval(3, 3, 27, 27, width=2, outline=secondary)
        clock.create_line(15, 8, 15, 15, 20, 18, width=2, fill=secondary, capstyle="round", joinstyle="round")
        clock.pack(pady=(0, 8))
        tk.Label(self._empty, text="No recordings yet", background=sidebar, foreground=label,
                 font=(family, -14, "bold"), borderwidth=0, padx=0, pady=0).pack()
        tk.Label(self._empty, text="Open an .rfmap or .json file to get started.", background=sidebar,
                 foreground=secondary, font=(family, -12), borderwidth=0, padx=0, pady=0).pack(pady=(4, 0))

    def _focus_action(self, _event):
        target = self.recent_list if self.recent_list.paths else self.open_button
        target.focus_set()

    def _open_with_return(self, _event):
        self.open_button.invoke()
        return "break"

    def _build_classic(self, family, open_document, open_recent):
        if self._icon is not None:
            tk.Label(self, image=self._icon, background="white", borderwidth=0).place(relx=0.5, y=62, anchor="n")
        # Pixel sizes avoid Tk's 96-dpi point conversion enlarging the macOS type.
        tk.Label(self, text="RF Map Viewer", background="white", foreground="#202023",
                 font=(family, -18, "bold"), borderwidth=0, padx=0, pady=0).place(
                     relx=0.5, y=190, anchor="n", height=22)
        self.open_button = WelcomeButton(self, command=open_document)
        self.open_button.place(relx=0.5, y=242, anchor="n", width=360, height=36)

        recent = tk.Canvas(self, background="white", highlightthickness=0)
        recent.place(relx=0.5, y=294, anchor="n", width=360, height=278)
        _rounded_rectangle(recent, 0, 0, 360, 278, 16, fill="#f7f7f7")
        self.recent_list = RecentDocumentList(recent, open_recent=open_recent)
        self.recent_list.place(x=8, y=8, width=344, height=262)
        self._scrollbar = ttk.Scrollbar(recent, orient="vertical", command=self.recent_list.yview)

    def refresh_recent_documents(self, paths: Sequence[Path]) -> None:
        if self._aqua:
            if paths:
                self._empty.grid_remove()
                self.recent_list.grid(row=0, column=0, sticky="nsew")
            else:
                if self.focus_get() is self.recent_list:
                    self.open_button.focus_set()
                self.recent_list.grid_remove()
                self._scrollbar.grid_remove()
                self._empty.grid(row=0, column=0, pady=(0, 32))
        self.recent_list.refresh(paths)

    def _update_scrollbar(self, first, last) -> None:
        self._scrollbar.set(first, last)
        fits = float(first) <= 0 and float(last) >= 1
        if self._aqua:
            if fits or not self.recent_list.paths:
                self._scrollbar.grid_remove()
            else:
                self._scrollbar.grid(row=0, column=1, sticky="ns")
        elif fits:
            self._scrollbar.place_forget()
            self.recent_list.place_configure(width=344)
        else:
            self._scrollbar.place(x=338, y=12, height=254)
            self.recent_list.place_configure(width=326)
