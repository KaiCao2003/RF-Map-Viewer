"""Render native-grid masks, outlines and centers over the displayed spatial groups."""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Sequence

import numpy as np

from rfmapping_viewer.constants import INNER_BLANK_ROWS
from rfmapping_viewer.spatial_geometry import polar_cell_points
from rfmapping_viewer.tk_support import tk


def _boundary_runs(mask: np.ndarray, *, wrap: bool = False):
    """Yield (row edge, first column edge, last column edge) in native bins."""
    padded = np.pad(mask, ((1, 1), (0, 0)), mode="wrap" if wrap else "constant")
    edges = padded[:-1] != padded[1:]
    if wrap:
        edges = edges[:-1]  # The first and last radial lines coincide on a full circle.
    padded_edges = np.pad(edges, ((0, 0), (1, 1)))
    rows, ends = np.nonzero(padded_edges[:, :-1] != padded_edges[:, 1:])
    return zip(rows[::2], ends[::2], ends[1::2])


def _native_group_edges(groups, reverse=False):
    """Map each native edge to its fractional position in the grouped display."""
    ordered = groups[::-1] if reverse else groups
    source_edges = [first for first, _ in ordered] + [ordered[-1][1] + 1]
    display_edges = np.arange(len(ordered) + 1)
    return np.interp(np.arange(source_edges[-1] + 1), source_edges,
                     display_edges[::-1] if reverse else display_edges)


def draw_rf_contours(canvas, layout, flags, colors, *, flip_y, radial_ascending,
                     angular_edges, dash, width, prefix, layer) -> set[int]:
    polar = layout["geometry"] == "polar"
    full_circle = polar and math.isclose(abs(angular_edges[-1] - angular_edges[0]), 360.)
    if polar:
        cx, cy = layout["cx"], layout["cy"]
        rings = [layout["y_groups"][row] for row in layout["ring_rows"]]
        radii = (INNER_BLANK_ROWS + _native_group_edges(rings, not radial_ascending)
                 * layout["ring_span"]) * layout["scale"]
    else:
        x = layout["x0"] + _native_group_edges(layout["x_groups"]) * layout["cell"]
        y = layout["y0"] + _native_group_edges(layout["y_groups"], flip_y) * layout["cell_y"]

    drawn = set()
    for flag, color in colors.items():
        mask = flags == flag
        if not mask.any():
            continue
        options = dict(width=width, dash=dash, tags=(f"{prefix}-overlay", f"{prefix}-{flag}", layer))
        for row, left, right in _boundary_runs(mask):
            if polar:
                r = radii[row]
                box = (cx - r, cy - r, cx + r, cy + r)
                extent = angular_edges[left] - angular_edges[right]
                if math.isclose(abs(extent), 360.):
                    canvas.create_oval(*box, outline=color, **options)
                else:
                    canvas.create_arc(*box, start=90 - angular_edges[left], extent=extent,
                                      style="arc", outline=color, **options)
            else:
                canvas.create_line(x[left], y[row], x[right], y[row], fill=color, **options)
        for column, first, last in _boundary_runs(mask.T, wrap=full_circle):
            if polar:
                angle = math.radians(90 - angular_edges[column])
                dx, dy = math.cos(angle), -math.sin(angle)
                canvas.create_line(cx + radii[first] * dx, cy + radii[first] * dy,
                                   cx + radii[last] * dx, cy + radii[last] * dy, fill=color, **options)
            else:
                canvas.create_line(x[column], y[first], x[column], y[last], fill=color, **options)
        drawn.add(flag)
    return drawn


@dataclass
class OverlayCanvas:
    canvas: tk.Canvas
    layout: dict
    angular_edges: Sequence[float]
    flip_y: bool
    radial_ascending: bool
    contours: bool

    def draw_flags(self, flags, colors, *, fill, dash, width, prefix, layer) -> set[int]:
        canvas, layout = self.canvas, self.layout
        if self.contours:
            return draw_rf_contours(
                canvas, layout, flags, colors, flip_y=self.flip_y,
                radial_ascending=self.radial_ascending,
                angular_edges=self.angular_edges, dash=dash, width=width, prefix=prefix, layer=layer,
            )
        x_groups, y_groups = layout["x_groups"], layout["y_groups"]
        drawn_flags = set()
        # Subdivide grouped display cells: a saved native bin keeps its mask
        # and only a true native intersection receives the overlap color.
        for display_y, (ys, ye) in enumerate(y_groups):
            for display_x, (xs, xe) in enumerate(x_groups):
                for source_y in range(ys, ye + 1):
                    for source_x in range(xs, xe + 1):
                        flag = int(flags[source_y, source_x])
                        if not flag:
                            continue
                        color = colors[flag]
                        options = dict(fill=color if fill else "", outline=color, width=width, dash=dash,
                                       tags=(f"{prefix}-overlay", f"{prefix}-{flag}", layer, f"rf-source-{source_y}-{source_x}"))
                        fx = (source_x - xs) / (xe - xs + 1)
                        dx = 1 / (xe - xs + 1)
                        if layout["geometry"] == "rectangle":
                            row = ye - source_y if self.flip_y else source_y - ys
                            fy = row / (ye - ys + 1)
                            x = layout["x0"] + (display_x + fx) * layout["cell"]
                            y = layout["y0"] + (display_y + fy) * layout["cell_y"]
                            canvas.create_rectangle(x, y, x + dx * layout["cell"],
                                                    y + layout["cell_y"] / (ye - ys + 1), **options)
                        else:
                            ring = layout["ring_rows"].index(display_y)
                            ascending = self.radial_ascending
                            row = source_y - ys if ascending else ye - source_y
                            inner = INNER_BLANK_ROWS + (ring + row / (ye - ys + 1)) * layout["ring_span"]
                            outer = inner + layout["ring_span"] / (ye - ys + 1)
                            theta0 = math.radians(90 - self.angular_edges[source_x])
                            theta1 = math.radians(90 - self.angular_edges[source_x + 1])
                            points = polar_cell_points(layout["cx"], layout["cy"], layout["scale"], inner, outer, theta0, theta1)
                            canvas.create_polygon(points, **options)
                        drawn_flags.add(flag)
        return drawn_flags

    def bin_center(self, source_y, source_x):
        layout = self.layout
        column, (xs, xe) = next((index, group) for index, group in enumerate(layout["x_groups"])
                                if group[0] <= source_x <= group[1])
        row, (ys, ye) = next((index, group) for index, group in enumerate(layout["y_groups"])
                             if group[0] <= source_y <= group[1])
        x_fraction = (source_x - xs + .5) / (xe - xs + 1)
        if layout["geometry"] == "rectangle":
            offset = ye - source_y if self.flip_y else source_y - ys
            return (layout["x0"] + (column + x_fraction) * layout["cell"],
                    layout["y0"] + (row + (offset + .5) / (ye - ys + 1)) * layout["cell_y"])
        ascending = self.radial_ascending
        offset = source_y - ys if ascending else ye - source_y
        radius = (INNER_BLANK_ROWS + (layout["ring_rows"].index(row) + (offset + .5) / (ye - ys + 1)) * layout["ring_span"]) * layout["scale"]
        edges = self.angular_edges
        theta = math.radians(90 - (edges[source_x] + edges[source_x + 1]) / 2)
        return layout["cx"] + radius * math.cos(theta), layout["cy"] - radius * math.sin(theta)

    def draw_centers(self, center, dimension, axis):
        canvas, layout = self.canvas, self.layout
        if dimension == "2d":
            for source_y, source_x in zip(*center.nonzero()):
                x, y = self.bin_center(source_y, source_x)
                for color, width in (("white", 4), ("#1d1d1f", 2)):
                    canvas.create_line(x - 4, y - 4, x + 4, y + 4, fill=color, width=width, tags="rf-center-2d")
                    canvas.create_line(x - 4, y + 4, x + 4, y - 4, fill=color, width=width, tags="rf-center-2d")
        else:
            for index in center.nonzero()[0]:
                x, y = self.bin_center(0 if axis == "x" else index,
                                              index if axis == "x" else 0)
                # A 1-D center is marked at the axis edge, not repeated as
                # a fictitious point center in every broadcast mask cell.
                if layout["geometry"] == "rectangle":
                    if axis == "x":
                        y = layout["y0"] + layout["grid_h"] + 7
                    else:
                        x = layout["x0"] - 7
                else:
                    radius = math.hypot(x - layout["cx"], y - layout["cy"])
                    theta = math.atan2(layout["cy"] - y, x - layout["cx"])
                    if axis == "x":
                        radius = (INNER_BLANK_ROWS + len(layout["y_groups"]) * layout["ring_span"]) * layout["scale"] + 7
                    else:
                        theta = math.radians(90 - layout["angular_edges_deg"][0])
                    x, y = layout["cx"] + radius * math.cos(theta), layout["cy"] - radius * math.sin(theta)
                canvas.create_polygon(x, y - 4, x - 4, y + 3, x + 4, y + 3,
                                      fill="white", outline="#1d1d1f", width=2, tags="rf-center-1d")
