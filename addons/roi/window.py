"""Probe-space lasso UI for a session's saved ROI unit selection."""

from __future__ import annotations

import json
from tkinter import simpledialog
from collections.abc import Callable, Mapping
from pathlib import Path

from rfmapping_viewer.adn_selection import (
    load_adn_units,
    roi_name,
    unit_ids_in_polygon,
)
from rfmapping_viewer.companions import ProbeGeometry, ProbeUnitPosition
from rfmapping_viewer.tk_support import draw_unit_tooltip, messagebox, scroll_canvas_precise, tk, ttk

from .storage import save_roi_edits


try:
    from .controls import bind_action, heading_font, symbol_options
except ModuleNotFoundError:  # Source checkout; released ZIPs carry controls.py alongside this module.
    from addons._shared.controls import bind_action, heading_font, symbol_options


_STYLE = json.loads(Path(__file__).with_name("roi.json").read_text(encoding="utf-8"))
HD_CLASS_STYLES = {index: (f"Class {index}", color) for index, color in enumerate(_STYLE["classColors"])}
HD_CLASS_STYLES[None] = ("Unknown", _STYLE["unknownColor"])


class ROIAnnotationWindow(tk.Toplevel):
    def __init__(
        self,
        parent: tk.Misc,
        geometry: ProbeGeometry,
        output_path: Path,
        on_saved: Callable[[set[int]], None],
        *,
        hd_classes: Mapping[int, int | None],
        on_roi_changed=None,
    ) -> None:
        selected = load_adn_units(output_path, geometry.probe_name)
        super().__init__(parent)
        self.on_roi_changed = on_roi_changed
        self.roi_name = output_path.stem.removesuffix("_unit")
        self.title(f"Annotate ROI · {self.roi_name} · {geometry.probe_name}")
        self.geometry("1000x800")
        self.minsize(740, 500)
        aqua = self.tk.call("tk", "windowingsystem") == "aqua"
        self.chrome = "systemWindowBackgroundColor" if aqua else ttk.Style(self).lookup("TFrame", "background")
        self.ink = "systemLabelColor" if aqua else "#21242a"
        self.secondary = "systemSecondaryLabelColor" if aqua else "#565d66"
        self.configure(background=self.chrome)
        self.probe_geometry = geometry
        self.output_path = output_path
        self.on_saved = on_saved
        self.hd_classes = hd_classes
        self._saved_ids = selected.copy()
        self.selected_ids = selected
        self._contours: list[list[tuple[float, float]]] = []
        self._history: list[tuple[set[int], list[list[tuple[float, float]]]]] = []
        self._lasso: list[tuple[float, float]] = []
        self._unit_points: list[tuple[float, float, ProbeUnitPosition]] = []
        self._transform: tuple[float, float, float, float] | None = None
        self._zoom = 1.0
        self._plot_height = 1.0
        self._left = 70.0
        self._top = 28.0
        self.selection_var = tk.StringVar(self)
        self.status_var = tk.StringVar(self, value=str(output_path))
        self.zoom_var = tk.StringVar(self, value="Depth: 1×")
        self.class_visible_vars = {
            hd_class: tk.BooleanVar(self, value=True)
            for hd_class in HD_CLASS_STYLES
        }
        self.protocol("WM_DELETE_WINDOW", self.request_close)
        self._build()
        bind_action(self, "s", self.save_button.invoke)
        bind_action(self, "z", self.undo_button.invoke, preserve_editing=True)
        bind_action(self, "w", self.request_close)
        self._update_selection()

    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        toolbar = tk.Frame(self, background=self.chrome, padx=14, pady=8)
        toolbar.grid(row=0, column=0, columnspan=2, sticky="ew")
        if self.on_roi_changed is not None:
            options = symbol_options(self, "pencil")
            ttk.Button(toolbar, text="Choose ROI name…", command=self._change_roi, **options).pack(side="left")
        zoom = tk.Frame(toolbar, background=self.chrome)
        zoom.pack(side="right")
        tk.Label(zoom, textvariable=self.zoom_var, background=self.chrome, foreground=self.secondary,
                 font="TkSmallCaptionFont").pack(side="left", padx=(0, 6))
        for label, symbol, factor in (("Zoom out", "minus.magnifyingglass", 1 / 1.5),
                                      ("Zoom in", "plus.magnifyingglass", 1.5)):
            options = symbol_options(self, symbol)
            ttk.Button(zoom, text=label, command=lambda f=factor: self._set_zoom(self._zoom * f),
                       **options).pack(side="left", padx=(3, 0))

        plot = tk.Frame(self, background="white")
        plot.grid(row=1, column=0, sticky="nsew", padx=(0, 1))
        plot.columnconfigure(0, weight=1)
        plot.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(plot, background="white", highlightthickness=0)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(plot, orient="vertical", command=self.canvas.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.canvas.configure(yscrollcommand=scrollbar.set, yscrollincrement=20)
        self.canvas.bind("<Configure>", self._draw)
        self.canvas.bind("<ButtonPress-1>", self._start_lasso)
        self.canvas.bind("<B1-Motion>", self._extend_lasso)
        self.canvas.bind("<ButtonRelease-1>", self._finish_lasso)
        self.canvas.bind("<Motion>", self._hover)
        self.canvas.bind("<Leave>", lambda _event: self.canvas.delete("hover"))
        self.canvas.bind("<MouseWheel>", self._scroll)
        if self.tk.call("info", "commands", "tk::PreciseScrollDeltas"):
            self.canvas.bind("<TouchpadScroll>", lambda event: self._scroll(event, precise=True))
        self.canvas.bind("<Button-4>", lambda _event: self.canvas.yview_scroll(-3, "units"))
        self.canvas.bind("<Button-5>", lambda _event: self.canvas.yview_scroll(3, "units"))

        inspector = tk.Frame(self, background=self.chrome, padx=16, pady=8)
        inspector.grid(row=1, column=1, sticky="ns")
        inspector.columnconfigure(0, weight=1)
        inspector.rowconfigure(2, weight=1)
        class_filters = tk.Frame(inspector, background=self.chrome)
        class_filters.grid(row=0, column=0, sticky="ew")
        tk.Label(class_filters, text="HD cell class", font=heading_font(self),
                 background=self.chrome, foreground=self.ink).pack(anchor="w", pady=(0, 4))
        for hd_class, (label, color) in HD_CLASS_STYLES.items():
            row = tk.Frame(class_filters, background=self.chrome)
            row.pack(fill="x")
            # Match the scientific class legend to the dots on the opaque white probe plot.
            tk.Label(row, text="●", foreground=color, background="white", padx=3).pack(side="left", padx=(0, 3))
            ttk.Checkbutton(
                row, text=label, variable=self.class_visible_vars[hd_class],
                command=self._on_class_filter_changed,
            ).pack(side="left")
        tk.Label(inspector, textvariable=self.selection_var, background=self.chrome, foreground=self.ink,
                 justify="left", font=heading_font(self)).grid(row=1, column=0, sticky="w", pady=(14, 6))
        self.unit_list = tk.Text(
            inspector, width=23, height=12, wrap="word", state="disabled",
            background="systemTextBackgroundColor" if self.tk.call("tk", "windowingsystem") == "aqua" else "white",
            foreground=self.ink, font="TkDefaultFont", relief="flat", padx=8, pady=6,
        )
        self.unit_list.grid(row=2, column=0, sticky="nsew")
        unit_picker = tk.Frame(inspector, background=self.chrome)
        unit_picker.grid(row=3, column=0, sticky="ew", pady=4)
        tk.Label(unit_picker, text="Toggle unit ID (Enter)", font="TkSmallCaptionFont", foreground=self.secondary,
                 background=self.chrome).pack(anchor="w", pady=(4, 0))
        self.unit_id_entry = ttk.Entry(unit_picker, width=18)
        self.unit_id_entry.pack(fill="x")
        self.unit_id_entry.bind("<Return>", self._toggle_unit_id)
        edits = ttk.Frame(inspector)
        edits.grid(row=4, column=0, sticky="ew", pady=(6, 12))
        self.undo_button = ttk.Button(edits, text="Undo", command=self._undo)
        self.undo_button.pack(side="left")
        ttk.Button(edits, text="Clear selection", command=self._clear).pack(side="right", padx=(4, 0))
        actions = ttk.Frame(inspector)
        actions.grid(row=5, column=0, sticky="e")
        ttk.Button(actions, text="Close", command=self.request_close).pack(side="left")
        self.save_button = ttk.Button(actions, text="Save ROI", command=self._save)
        self.save_button.pack(side="left", padx=(5, 0))
        footer = tk.Frame(self, background=self.chrome, padx=14, pady=5)
        footer.grid(row=2, column=0, columnspan=2, sticky="ew")
        footer.columnconfigure(0, weight=1)
        tk.Label(footer, text="Draw a closed loop to add units. Hover a dot for its position.",
                 foreground=self.secondary, background=self.chrome, font="TkSmallCaptionFont").grid(sticky="w")
        status = tk.Label(footer, textvariable=self.status_var, foreground=self.secondary,
                          background=self.chrome, font="TkSmallCaptionFont", anchor="w", justify="left", width=1)
        status.grid(row=1, column=0, sticky="ew")
        status.bind("<Configure>", lambda event: status.configure(wraplength=max(1, event.width)))

    def _change_roi(self) -> None:
        value = simpledialog.askstring("ROI name", "Name for <name>_unit.npy", initialvalue=self.roi_name, parent=self)
        if value is None:
            return
        try:
            label = roi_name(value)
            if label == self.roi_name:
                return
            path = self.output_path.with_name(f"{label}_unit.npy")
            selected = load_adn_units(path, self.probe_geometry.probe_name)
            if not self.confirm_close():
                return
            self.on_roi_changed(label, path, selected)
        except (OSError, ValueError) as exc:
            messagebox.showerror("ROI name", str(exc), parent=self)
            return
        self.roi_name, self.output_path = label, path
        self._saved_ids = selected.copy()
        self.selected_ids = selected
        self._contours.clear()
        self._history.clear()
        self._lasso.clear()
        self.title(f"Annotate ROI · {label} · {self.probe_geometry.probe_name}")
        self.status_var.set(str(path))
        self._update_selection()
        self._draw()

    def _set_zoom(self, zoom: float) -> None:
        self._zoom = min(8.0, max(1.0, zoom))
        self.zoom_var.set(f"Depth: {self._zoom:g}×")
        self._draw()

    def _on_class_filter_changed(self) -> None:
        self._lasso = []
        self._update_selection()
        self._draw()

    def _visible_unit_ids(self) -> set[int]:
        return {
            unit.unit_id
            for unit in self.probe_geometry.positioned_units
            if self.class_visible_vars[self.hd_classes.get(unit.unit_id)].get()
        }

    def _scroll(self, event: tk.Event, *, precise: bool = False) -> str:
        if precise:
            scroll_canvas_precise(self.canvas, event.delta)
        else:
            delta = int(event.delta)
            steps = int(-delta / 120) if abs(delta) >= 120 else -delta
            self.canvas.yview_scroll(steps, "units")
        self.canvas.delete("hover")
        return "break"

    def _to_canvas(self, x_um: float, y_um: float) -> tuple[float, float]:
        x_min, y_max, x_scale, y_scale = self._transform
        return self._left + (x_um - x_min) * x_scale, self._top + (y_max - y_um) * y_scale

    def _from_event(self, event: tk.Event) -> tuple[float, float]:
        x_min, y_max, x_scale, y_scale = self._transform
        return (
            x_min + (self.canvas.canvasx(event.x) - self._left) / x_scale,
            y_max - (self.canvas.canvasy(event.y) - self._top) / y_scale,
        )

    def _draw(self, _event: tk.Event | None = None) -> None:
        canvas = self.canvas
        canvas.delete("all")
        self._unit_points.clear()
        units = self.probe_geometry.positioned_units
        points = [(channel.x_um, channel.y_um) for channel in self.probe_geometry.channels]
        points.extend((float(unit.x_um), float(unit.y_um)) for unit in units)
        if not points:
            self._transform = None
            canvas.create_text(120, 60, text="No finite unit positions", fill="#1d1d1f")
            return
        xs, ys = zip(*points)
        x_min, x_max = min(xs) - 20.0, max(xs) + 40.0
        y_min, y_max = min(ys) - 20.0, max(ys) + 20.0
        width = max(canvas.winfo_width(), 300)
        self._plot_height = max(canvas.winfo_height() - 70, 200) * self._zoom
        x_scale = (width - self._left - 30) / (x_max - x_min)
        y_scale = self._plot_height / (y_max - y_min)
        self._transform = x_min, y_max, x_scale, y_scale
        bottom = self._top + self._plot_height
        canvas.configure(scrollregion=(0, 0, width, bottom + 42))
        canvas.create_line(self._left, self._top, self._left, bottom, width - 30, bottom, fill="#344054")
        for index in range(6):
            value = y_max - (y_max - y_min) * index / 5
            y = self._top + self._plot_height * index / 5
            canvas.create_line(self._left - 4, y, self._left, y, fill="#344054")
            canvas.create_text(self._left - 8, y, text=f"{value:g}", anchor="e", fill="#1d1d1f")
        canvas.create_text(15, self._top + self._plot_height / 2, text="y (µm) · larger = shallower", angle=90, fill="#1d1d1f")
        canvas.create_text(width / 2, bottom + 28, text="x (µm)", fill="#1d1d1f")
        for index in range(5):
            value = x_min + (x_max - x_min) * index / 4
            x, _ = self._to_canvas(value, y_min)
            canvas.create_line(x, bottom, x, bottom + 4, fill="#344054")
            canvas.create_text(x, bottom + 12, text=f"{value:g}", fill="#1d1d1f")
        for channel in self.probe_geometry.channels:
            x, y = self._to_canvas(channel.x_um, channel.y_um)
            canvas.create_rectangle(x - 2, y - 2, x + 2, y + 2, fill="#e4e7ec", outline="")
        visible_ids = self._visible_unit_ids()
        for unit in units:
            if unit.unit_id not in visible_ids:
                continue
            x, y = self._to_canvas(float(unit.x_um), float(unit.y_um))
            self._unit_points.append((x, y, unit))
            if unit.unit_id in self.selected_ids:
                canvas.create_oval(
                    x - 7, y - 7, x + 7, y + 7, outline=_STYLE["selectionColor"], width=2,
                    tags=("selection-ring",),
                )
            fill = HD_CLASS_STYLES[self.hd_classes.get(unit.unit_id)][1]
            canvas.create_oval(
                x - 4, y - 4, x + 4, y + 4, fill=fill, outline="white",
                tags=("unit-dot", f"unit-{unit.unit_id}"),
            )
            canvas.create_text(x + 9, y, text=str(unit.unit_id), anchor="w", fill="#344054", font=("TkDefaultFont", 9))
        for contour in self._contours:
            self._draw_contour(contour, "contour", closed=True)
        self._draw_contour(self._lasso, "lasso", closed=False)

    def _draw_contour(self, vertices: list[tuple[float, float]], tag: str, *, closed: bool) -> None:
        if len(vertices) < 2:
            return
        points = vertices + vertices[:1] if closed else vertices
        coordinates = [coordinate for point in points for coordinate in self._to_canvas(*point)]
        self.canvas.create_line(*coordinates, fill="#d92d20", width=2, tags=(tag,))

    def _start_lasso(self, event: tk.Event) -> None:
        if self._transform is None:
            return
        self.canvas.delete("hover")
        self._lasso = [self._from_event(event)]

    def _extend_lasso(self, event: tk.Event) -> None:
        if not self._lasso:
            return
        self._lasso.append(self._from_event(event))
        self.canvas.delete("lasso")
        self._draw_contour(self._lasso, "lasso", closed=False)

    def _finish_lasso(self, event: tk.Event) -> None:
        if not self._lasso:
            return
        self._lasso.append(self._from_event(event))
        if len(self._lasso) >= 3:
            included = set(unit_ids_in_polygon(self.probe_geometry, self._lasso))
            included.intersection_update(self._visible_unit_ids())
            self._history.append((self.selected_ids.copy(), self._contours.copy()))
            self.selected_ids.update(included)
            self._contours.append(self._lasso)
            self.status_var.set(f"Loop includes {len(included)} units · unsaved")
        self._lasso = []
        self._update_selection()
        self._draw()

    def _selection_count(self) -> str:
        count = len(self.selected_ids)
        return f"{count} {self.roi_name} unit{'s' if count != 1 else ''}"

    def _update_selection(self) -> None:
        visible_count = len(self._visible_unit_ids())
        total_count = len(self.probe_geometry.positioned_units)
        self.selection_var.set(
            f"{self._selection_count()} · {self.probe_geometry.probe_name}\n"
            f"Showing {visible_count} / {total_count} units"
        )
        self.unit_list.configure(state="normal")
        self.unit_list.delete("1.0", "end")
        self.unit_list.insert("1.0", ", ".join(str(unit_id) for unit_id in sorted(self.selected_ids)))
        self.unit_list.configure(state="disabled")
        self.undo_button.state(["!disabled"] if self._history else ["disabled"])

    def _undo(self) -> None:
        if not self._history:
            return
        self.selected_ids, self._contours = self._history.pop()
        self.status_var.set("Selection changed · unsaved")
        self._update_selection()
        self._draw()

    def _clear(self) -> None:
        self._history.append((self.selected_ids.copy(), self._contours.copy()))
        self.selected_ids.clear()
        self._contours.clear()
        self.status_var.set("Selection cleared · unsaved")
        self._update_selection()
        self._draw()

    def _toggle_unit_id(self, _event=None):
        try:
            unit_id = int(self.unit_id_entry.get())
        except ValueError:
            unit_id = None
        if unit_id not in self._visible_unit_ids():
            self.status_var.set("Enter a visible unit ID from this probe.")
            return "break"
        self._history.append((self.selected_ids.copy(), self._contours.copy()))
        self.selected_ids.symmetric_difference_update({unit_id})
        self.unit_id_entry.selection_range(0, "end")
        self.status_var.set(f"Unit {unit_id} selection updated")
        self._update_selection()
        self._draw()
        return "break"

    def confirm_close(self) -> bool:
        if self.selected_ids == self._saved_ids:
            return True
        save = messagebox.askyesnocancel("ROI annotation", f"Save changes to {self.roi_name} units?", parent=self)
        if save is None:
            return False
        return self._save() if save else True

    def request_close(self):
        if self.confirm_close():
            self.destroy()

    def _save(self) -> bool:
        try:
            saved = save_roi_edits(
                self.output_path, self.probe_geometry.probe_name, self._saved_ids, self.selected_ids,
            )
        except (OSError, ValueError) as error:
            messagebox.showerror("Save ROI", str(error), parent=self)
            return False
        if saved != self.selected_ids:
            # Undo snapshots predate the changes merged from the other editor.
            self._history.clear()
            self.selected_ids = saved
            self._update_selection()
            self._draw()
        self._saved_ids = saved.copy()
        self.on_saved(self.selected_ids.copy())
        self.status_var.set(f"Saved {self._selection_count()} · {self.output_path}")
        return True

    def _hover(self, event: tk.Event) -> None:
        self.canvas.delete("hover")
        if self._lasso or not self._unit_points:
            return
        pointer_x, pointer_y = self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)
        x, y, unit = min(self._unit_points, key=lambda point: (point[0] - pointer_x) ** 2 + (point[1] - pointer_y) ** 2)
        if (x - pointer_x) ** 2 + (y - pointer_y) ** 2 > 64:
            return
        draw_unit_tooltip(self.canvas, event, unit)
