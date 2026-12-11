"""The RF acquisition's horizontal coordinates, in clockwise degrees from up."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import math
from pathlib import Path

from rfmapping_viewer.constants import AxisGroup, CellRef, INNER_BLANK_ROWS


def centered_edges(columns: int, span: float) -> tuple[float, ...]:
    return tuple(-span / 2 + span * i / columns for i in range(columns + 1))


def edges_from_centers(values: Sequence[float], singleton_span: float = 360.) -> tuple[float, ...]:
    if len(values) == 1:
        return (values[0] - singleton_span / 2, values[0] + singleton_span / 2)
    centers = tuple(values)
    deltas = [b - a for a, b in zip(centers, centers[1:])]
    if not (all(d > 0 for d in deltas) or all(d < 0 for d in deltas)):
        # Unwrap recordings whose first column is not at the angular seam.
        deltas = [(d + 180) % 360 - 180 if abs(d) > 180 else d for d in deltas]
        if not (all(d > 0 for d in deltas) or all(d < 0 for d in deltas)):
            return ()
        unwrapped = [centers[0]]
        for delta in deltas:
            unwrapped.append(unwrapped[-1] + delta)
        centers = tuple(unwrapped)
    if abs(centers[-1] - centers[0]) >= 360:
        return ()
    first = centers[0] - deltas[0] / 2
    last = centers[-1] + deltas[-1] / 2
    if abs(last - first) > 360:
        # Unequal terminal spacings must not make the end sectors overlap.
        turn = math.copysign(360., last - first)
        first = (centers[0] + centers[-1] - turn) / 2
        last = first + turn
    return (first, *((a + b) / 2 for a, b in zip(centers, centers[1:])), last)


def angular_column(edges: Sequence[float], azimuth: float) -> int | None:
    """Look up a ray in native-order sectors, including descending axes."""
    ascending = edges[-1] > edges[0]
    distance = ((azimuth - edges[0]) if ascending else (edges[0] - azimuth)) % 360
    if distance > abs(edges[-1] - edges[0]) + 1e-9:
        return None
    if ascending:
        index = bisect_right(edges, edges[0] + distance) - 1
    else:
        index = bisect_right(edges, -edges[0] + distance, key=lambda x: -x) - 1
    return min(len(edges) - 2, max(0, index))


@dataclass(frozen=True)
class SpatialAxes:
    x_unit: str
    y_unit: str
    angular_edges: tuple[float, ...]
    square_stimulus: bool
    overlay_stimulus: str | None = None

    @property
    def span(self) -> float | None:
        return abs(self.angular_edges[-1] - self.angular_edges[0]) if self.angular_edges else None

    def grouped_edges(self, groups: Sequence[AxisGroup]) -> tuple[float, ...]:
        if not self.angular_edges or not groups:
            return ()
        return (*(self.angular_edges[start] for start, _ in groups),
                self.angular_edges[groups[-1][1] + 1])


def spatial_axes(path: Path, metadata: Mapping, x_positions: Sequence[float]) -> SpatialAxes:
    stem = path.stem.lower()
    moving_file = stem.startswith(("rotation_", "egocentric_"))
    moving = (metadata.get("isRotation", stem.startswith("rotation_")) is True or
              metadata.get("isBackgroundMoving", stem.startswith("egocentric_")) is True)
    fine = metadata.get("isFineResolution")
    if fine is None and moving_file:
        fine = not stem.startswith(("rotation_30_", "egocentric_30_"))
    known_rf = (moving or stem.startswith(("regular_", "bar_", "allocentric_pixelbins_"))
                or any(name in metadata for name in (
                    "isRotation", "isBackgroundMoving", "isVerticalBar", "isAllocentricPixelBins",
                )))
    is_bar = metadata.get("isVerticalBar", stem.startswith("bar_") or "vertical_bar" in stem)
    geometry = metadata.get("stimulusGeometry")
    if geometry in ("vertical_bar_full_height", "horizontal_bar_full_width", "bar"):
        stimulus_shape = "bar"
    elif geometry == "square":
        stimulus_shape = "square"
    elif is_bar or metadata.get("fullHeightBar") is True:
        stimulus_shape = "bar"
    else:
        stimulus_shape = "square" if known_rf else None
    y_unit = "°" if known_rf else ""
    x_unit = y_unit
    if moving and fine is not False:
        x_unit = "px" if fine is True else ""
    if isinstance(metadata.get("xUnits"), str):
        x_unit = metadata["xUnits"].strip()
    if isinstance(metadata.get("yUnits"), str):
        y_unit = metadata["yUnits"].strip()
    aliases = {"deg": "°", "degrees": "°", "pixels": "px"}
    x_unit, y_unit = aliases.get(x_unit, x_unit), aliases.get(y_unit, y_unit)
    if x_unit in ("", "°"):
        edges = edges_from_centers(x_positions)
    else:
        native_screen = x_unit == "px" and moving and fine is True
        extent = None
        for field in (("screenDeg", "total_deg") if native_screen else ("total_deg",)):
            candidate = metadata.get(field)
            if type(candidate) in (float, int) and 0 < candidate <= 360:
                extent = float(candidate)
                break
        if extent is None and native_screen and moving_file:
            extent = 360.
        if extent is None:
            edges = ()
        elif native_screen:
            # Invert MATLAB's PosX = (stimulus degrees + screenDeg/2) * pixelsPerDegree.
            width = metadata.get("screenWidthPix", max(x_positions) + 1)
            if type(width) in (float, int) and width > 0:
                centers = [x * extent / width - extent / 2 for x in x_positions]
                edges = edges_from_centers(centers, extent / width)
            else:
                edges = ()
        else:
            edges = centered_edges(len(x_positions), extent)
    # Export layout follows the established coordinate convention. Synced overlays
    # also recognize an explicit stimulus geometry in custom-named documents.
    return SpatialAxes(x_unit, y_unit, edges, known_rf and not is_bar, stimulus_shape)


def polar_cell_points(
    cx: float,
    cy: float,
    scale: float,
    r_inner: float,
    r_outer: float,
    theta_start: float,
    theta_end: float,
) -> list[float]:
    n_arc = 16
    points: list[tuple[float, float]] = []
    for i in range(n_arc):
        t = theta_start + (theta_end - theta_start) * i / (n_arc - 1)
        points.append((cx + r_outer * scale * math.cos(t), cy - r_outer * scale * math.sin(t)))
    for i in range(n_arc - 1, -1, -1):
        t = theta_start + (theta_end - theta_start) * i / (n_arc - 1)
        points.append((cx + r_inner * scale * math.cos(t), cy - r_inner * scale * math.sin(t)))
    flat: list[float] = []
    for x, y in points:
        flat.extend((x, y))
    return flat


def rectangular_cell_at(layout: dict, x: float, y: float, x_groups, y_groups) -> CellRef | None:
    x0 = layout["x0"]
    y0 = layout["y0"]
    cell_x = layout["cell"]
    cell_y = layout.get("cell_y", cell_x)
    grid_w = layout["grid_w"]
    grid_h = layout["grid_h"]
    if not (x0 <= x < x0 + grid_w and y0 <= y < y0 + grid_h):
        return None
    group_idx = int((x - x0) // cell_x)
    display_y = int((y - y0) // cell_y)
    if not (0 <= group_idx < len(x_groups) and 0 <= display_y < len(y_groups)):
        return None
    y_start, y_end = y_groups[display_y]
    x_start, x_end = x_groups[group_idx]
    return y_start, y_end, x_start, x_end


def polar_cell_at(
    layout: dict[str, object],
    event_x: float,
    event_y: float,
    x_groups: list[AxisGroup], y_groups: list[AxisGroup],
) -> tuple[int, CellRef] | None:
    cx = layout["cx"]
    cy = layout["cy"]
    scale = layout["scale"]
    edges = layout["angular_edges_deg"]
    if not edges:
        return None
    ring_rows = layout.get("ring_rows")
    if not isinstance(ring_rows, list):
        ring_rows = list(range(len(y_groups) - 1, -1, -1))
    dx = (event_x - cx) / scale
    dy = (cy - event_y) / scale
    radius = math.hypot(dx, dy)
    ring_span = max(float(layout.get("ring_span", 1.0)), 1e-9)
    if not (
        INNER_BLANK_ROWS
        <= radius
        < INNER_BLANK_ROWS + len(y_groups) * ring_span
    ):
        return None
    ring_idx = int(math.floor((radius - INNER_BLANK_ROWS) / ring_span))
    if not (0 <= ring_idx < len(ring_rows)):
        return None
    display_row = int(ring_rows[ring_idx])
    theta_deg = math.degrees(math.atan2(dy, dx))
    col = angular_column(edges, 90 - theta_deg)
    if col is None:
        return None
    y_start, y_end = y_groups[display_row]
    x_start, x_end = x_groups[col]
    return ring_idx, (y_start, y_end, x_start, x_end)
