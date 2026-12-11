"""Draw probe geometry and map pointer gestures between pixels and physical probe coordinates."""

from __future__ import annotations

import math
from dataclasses import dataclass

from rfmapping_viewer.companions import ProbeGeometry, ProbeUnitPosition, SpatialRegion
from rfmapping_viewer.tk_support import draw_unit_tooltip, tk

Point = tuple[float, float]
_MARGIN = 14.0
_SHANK_COLORS = ("#98a2b3", "#7f8ea3", "#667085", "#475467")


@dataclass(frozen=True)
class ProbeProjection:
    x_min: float
    y_min: float
    x_scale: float
    y_scale: float
    bottom: float

    @classmethod
    def fit(cls, points: list[Point], width: int, height: int, viewport_height: int) -> ProbeProjection:
        xs, ys = zip(*points)
        x_min, x_max = min(xs), max(xs)
        y_min, y_max = min(ys), max(ys)
        if x_max == x_min:
            x_min, x_max = x_min - 1, x_max + 1
        if y_max == y_min:
            y_min, y_max = y_min - 1, y_max + 1
        return cls(x_min, y_min, (width - 2 * _MARGIN) / (x_max - x_min),
                   (height - 2 * _MARGIN) / (y_max - y_min), viewport_height - _MARGIN)

    def pixels(self, x_um: float, y_um: float) -> Point:
        return _MARGIN + (x_um - self.x_min) * self.x_scale, self.bottom - (y_um - self.y_min) * self.y_scale

    def microns(self, x: float, y: float) -> Point:
        return self.x_min + (x - _MARGIN) / self.x_scale, self.y_min + (self.bottom - y) / self.y_scale


class ProbeCanvas:
    def __init__(self, canvas: tk.Canvas, attach_button):
        self.canvas = canvas
        self.attach_button = attach_button
        self.geometry: ProbeGeometry | None = None
        self._signature = None
        self.projection: ProbeProjection | None = None
        self.hit_points: list[tuple[float, float, ProbeUnitPosition]] = []
        self.units: dict[int, ProbeUnitPosition] = {}
        self.press_pixel: Point | None = None
        self.anchor: Point | None = None
        self.end: Point | None = None
        self.dragging = False

    def invalidate(self):
        self._signature = None

    def reset(self):
        self._signature = None
        self.geometry = None
        self.projection = None
        self.units.clear()
        self.hit_points.clear()
        self.press_pixel = self.anchor = self.end = None
        self.dragging = False

    def _draw_geometry(self, width, height, viewport_height, region, region_ids):
        units = [unit for unit in self.units.values() if unit.x_um is not None and unit.y_um is not None]
        points = [(channel.x_um, channel.y_um) for channel in self.geometry.channels]
        points.extend((unit.x_um, unit.y_um) for unit in units)
        if not points:
            message = "Geometry has no finite positions" if self.units else "Geometry has no visible units"
            self.canvas.create_text(width / 2, height / 2 + 42, text=message, fill="#667085", tags=("probe-static",))
            return
        self.projection = ProbeProjection.fit(points, width, height, viewport_height)
        for channel in self.geometry.channels:
            x, y = self.projection.pixels(channel.x_um, channel.y_um)
            self.canvas.create_rectangle(x - 2, y - 2, x + 2, y + 2,
                                         fill=_SHANK_COLORS[channel.shank_id % len(_SHANK_COLORS)],
                                         outline="", tags=("probe-static",))
        for unit in units:
            x, y = self.projection.pixels(unit.x_um, unit.y_um)
            self.hit_points.append((x, y, unit))
            in_region = unit.unit_id in region_ids
            radius = 4 if in_region else 3
            self.canvas.create_oval(x - radius, y - radius, x + radius, y + radius,
                                    fill="#f79009" if in_region else "#2e90fa",
                                    outline="#ffffff", tags=("probe-static",))
        if region is not None:
            self.canvas.create_rectangle(*self.projection.pixels(region.x_min, region.y_max),
                                         *self.projection.pixels(region.x_max, region.y_min),
                                         outline="#f04438", width=2, dash=(5, 3), tags=("probe-static",))

    def _draw_selection(self, selected_id, region, region_ids, width, height):
        canvas = self.canvas
        canvas.delete("probe-selection")
        selected = self.units.get(selected_id)
        if selected is None or (region is not None and selected_id not in region_ids):
            return
        if self.projection and selected.x_um is not None and selected.y_um is not None:
            x, y = self.projection.pixels(selected.x_um, selected.y_um)
            canvas.create_oval(x - 7, y - 7, x + 7, y + 7, outline="#d92d20", width=2, tags=("probe-selection",))
        elif region is None and selected.x_um is None and selected.y_um is None:
            canvas.create_text(width / 2, height / 2, text="NaN", fill="#b42318", font=("TkDefaultFont", 24, "bold"),
                               tags=("probe-selection",))

    def draw(self, geometry: ProbeGeometry | None, available_ids: frozenset[int], selected_id: int,
             region: SpatialRegion | None, region_ids: frozenset[int]) -> str:
        canvas = self.canvas
        width = max(canvas.winfo_width(), 220)
        viewport_height = max(canvas.winfo_height(), 2)
        height = max(viewport_height, 120 if geometry is None else 200)
        signature = (width, height, viewport_height, available_ids, region, region_ids)
        if self.geometry is not geometry or self._signature != signature:
            canvas.delete("all")
            self.geometry = geometry
            self._signature = signature
            self.projection = None
            self.hit_points.clear()
            self.units = {u.unit_id: u for u in geometry.units if u.unit_id in available_ids} if geometry else {}
            if geometry is None:
                canvas.create_text(width / 2, height / 2 - 18, text="No probe geometry", justify="center",
                                   fill="#1d1d1f", font=("TkDefaultFont", 12, "bold"), tags=("probe-static",))
                canvas.create_window(width / 2, height / 2 + 20, window=self.attach_button, tags=("probe-static",))
            else:
                self._draw_geometry(width, height, viewport_height, region, region_ids)
        if geometry is None:
            return ""
        self._draw_selection(selected_id, region, region_ids, width, height)
        self._draw_drag_preview()
        if region is None:
            return f"{geometry.probe_name} · {len(self.hit_points)}/{len(self.units)} units positioned"
        count = len(region_ids) if self.projection is not None else 0
        return f"{count} unit{'s' if count != 1 else ''} in region" if count else "No units in region"

    def nearest(self, x: float, y: float, radius: float = math.inf) -> ProbeUnitPosition | None:
        if not self.hit_points:
            return None
        px, py, unit = min(self.hit_points, key=lambda point: (point[0] - x) ** 2 + (point[1] - y) ** 2)
        return unit if math.hypot(px - x, py - y) <= radius else None

    def hover(self, event, *, enabled: bool):
        self.canvas.delete("hover")
        if enabled and self.anchor is None:
            unit = self.nearest(event.x, event.y, radius=8)
            if unit is not None:
                draw_unit_tooltip(self.canvas, event, unit)

    def _draw_drag_preview(self):
        if not self.dragging or self.projection is None or self.anchor is None or self.end is None:
            return
        coords = (*self.projection.pixels(*self.anchor), *self.projection.pixels(*self.end))
        tag = "probe-drag-preview"
        if self.canvas.find_withtag(tag):
            self.canvas.coords(tag, *coords)
        else:
            self.canvas.create_rectangle(*coords, outline="#f04438", width=2, dash=(5, 3), tags=(tag,))
        self.canvas.tag_raise(tag)

    def press(self, event):
        self.canvas.delete("hover")
        self.canvas.delete("probe-drag-preview")
        self.press_pixel = (event.x, event.y)
        self.anchor = self.projection.microns(event.x, event.y) if self.projection else None
        self.end = None
        self.dragging = False

    def drag(self, event):
        if self.press_pixel is None:
            return
        # Crossing the threshold commits the gesture even if the pointer returns to the press point.
        self.dragging |= math.hypot(event.x - self.press_pixel[0], event.y - self.press_pixel[1]) >= 4.0
        self.end = self.projection.microns(event.x, event.y) if self.projection else None
        self._draw_drag_preview()

    def release(self, event) -> tuple[bool, SpatialRegion | None]:
        self.drag(event)
        dragged = self.dragging
        region = None
        if dragged and self.anchor is not None and self.end is not None:
            region = SpatialRegion.from_corners(*self.anchor, *self.end)
        self.press_pixel = self.anchor = self.end = None
        self.dragging = False
        self.canvas.delete("probe-drag-preview")
        return dragged, region
