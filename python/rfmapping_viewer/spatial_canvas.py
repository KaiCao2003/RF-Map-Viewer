"""Draw prepared RF, delay and RGB grids on a Tk canvas."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Sequence

from rfmapping_viewer.canvas_annotations import draw_axes, draw_colorbar, draw_missing_hatch, draw_selection, draw_polar_selection
from rfmapping_viewer.constants import AxisGroup, CellRef, INNER_BLANK_ROWS, POLAR_PAD_ROWS, POLAR_RADIUS_MODES
from rfmapping_viewer.display import (
    PreparedSpatialMatrix, delay_color, hex_color, nonnegative_response_range, palette_color,
    palette_response_range, polar_ring_span, rgb_response_color, spatial_grid_dimensions, value_mode_unit,
)
from rfmapping_viewer.spatial_geometry import SpatialAxes, polar_cell_points
from rfmapping_viewer.tk_support import tk


@dataclass
class SpatialMapCanvas:
    canvas: tk.Canvas
    spatial_axes: SpatialAxes
    x_positions: Sequence[float]
    y_positions: Sequence[float]
    selected_cell: CellRef | None
    value_mode: str
    radius_mode: str
    difference: bool

    def draw_heatmap(
        self,
        key: str,
        matrix: PreparedSpatialMatrix,
        title: str,
        palette: str,
        value_suffix: str,
        fixed_range: tuple[float, float] | None,
        *, result_only: bool, subtitle: Callable[[str], None] | None,
        overlay: Callable[[dict], None] | None,
    ) -> dict | None:
        canvas = self.canvas
        canvas.delete("all")
        w, h = max(canvas.winfo_width(), 200), max(canvas.winfo_height(), 160)
        margin_l, margin_r, margin_t, margin_b = 78, 128, (22 if key == "rf" else 56), 72
        plot_w = max(10, w - margin_l - margin_r)
        plot_h = max(10, h - margin_t - margin_b)
        disp, x_groups, y_groups = matrix, matrix.x_groups, matrix.y_groups
        n_cols = len(x_groups)
        n_rows = len(y_groups)
        cell_x, cell_y, grid_w, grid_h = spatial_grid_dimensions(
            plot_w,
            plot_h,
            n_cols,
            n_rows,
            minimum_cell_width=4.0,
        )
        x0 = margin_l + (plot_w - grid_w) / 2
        y0 = margin_t + (plot_h - grid_h) / 2
        if fixed_range is None:
            low, high = palette_response_range(disp, palette)
        else:
            low, high = fixed_range

        if subtitle is not None:
            summary = title.removeprefix("RF map - ").removeprefix("RF map – ")
            subtitle(summary)
        else:
            canvas.create_text(
                20,
                22,
                anchor="w",
                text=title,
                font=("TkDefaultFont", 13, "bold"),
                fill="#1d1d1f",
            )
        for display_y, row in enumerate(disp):
            y = y0 + display_y * cell_y
            for x_idx, value in enumerate(row):
                x = x0 + x_idx * cell_x
                if result_only:
                    fill = "#ffffff"
                elif palette == "Delay":
                    fill = delay_color(value, low, high)
                else:
                    fill = palette_color(value, low, high, palette)
                canvas.create_rectangle(
                    x,
                    y,
                    x + cell_x,
                    y + cell_y,
                    fill=fill,
                    outline="#ffffff",
                    width=0,
                )
                if (value is None or not math.isfinite(float(value))) and not (
                    key == "rf" and self.difference
                ):
                    draw_missing_hatch(canvas, x, y, x + cell_x, y + cell_y)

        layout = {
            "geometry": "rectangle", "x0": x0, "y0": y0,
            "cell": cell_x, "cell_y": cell_y, "grid_w": grid_w, "grid_h": grid_h,
            "x_groups": x_groups, "y_groups": y_groups,
        }
        draw_axes(canvas, self.x_positions, self.y_positions, x0, y0, cell_x, cell_y, grid_w, grid_h, x_groups, y_groups)
        if overlay is not None:
            overlay(layout)
        draw_selection(
            canvas, self.selected_cell,
            x0,
            y0,
            cell_x,
            cell_y,
            x_groups,
            y_groups,
        )
        if not result_only:
            draw_colorbar(canvas, x0 + grid_w + 36, y0, min(220, grid_h), low, high, palette, value_suffix,
                                difference=self.difference, show_missing=any(value is None or not math.isfinite(float(value)) for row in disp for value in row))
        return layout

    def draw_polar_map(
        self,
        key: str,
        matrix: PreparedSpatialMatrix,
        title: str,
        palette: str,
        value_suffix: str,
        fixed_range: tuple[float, float] | None,
        *, result_only: bool, subtitle: Callable[[str], None] | None,
        overlay: Callable[[dict], None] | None,
    ) -> dict | None:
        canvas = self.canvas
        canvas.delete("all")
        w, h = max(canvas.winfo_width(), 200), max(canvas.winfo_height(), 160)
        disp, x_groups, y_groups = matrix, matrix.x_groups, matrix.y_groups
        low, high = (
            fixed_range
            if fixed_range is not None
            else palette_response_range(disp, palette)
        )
        angular_edges = self.spatial_axes.grouped_edges(x_groups)
        if not angular_edges:
            canvas.create_text(w / 2, h / 2, text="Polar view needs angular coordinates", fill="#475467")
            return
        total_deg = abs(angular_edges[-1] - angular_edges[0])
        n_rows = len(y_groups)
        ring_span = polar_ring_span(n_rows)
        radius_units = INNER_BLANK_ROWS + n_rows * ring_span + POLAR_PAD_ROWS
        reserved_height = 84 if key == "rf" else 130
        scale = min((w - 180) / (2 * radius_units), (h - reserved_height) / (2 * radius_units))
        scale = max(4.0, scale)
        cx = w / 2
        cy = h / 2 + (0 if key == "rf" else 22)

        polar_summary = (
            f"{title.removeprefix('RF map - ')} · polar {total_deg:.0f}° · "
            f"radius {self.radius_mode}"
        )
        if subtitle is not None:
            subtitle(polar_summary)
        else:
            canvas.create_text(
                20,
                22,
                anchor="w",
                text=title,
                font=("TkDefaultFont", 13, "bold"),
                fill="#1d1d1f",
            )
            canvas.create_text(
                20,
                44,
                anchor="w",
                text=(
                    f"Polar layout · total angle {total_deg:.0f}° · "
                    f"radius {self.radius_mode}"
                ),
                fill="#6e6e73",
            )
        canvas.create_oval(
            cx - INNER_BLANK_ROWS * scale,
            cy - INNER_BLANK_ROWS * scale,
            cx + INNER_BLANK_ROWS * scale,
            cy + INNER_BLANK_ROWS * scale,
            fill="#f8fafc",
            outline="#e5e7eb",
        )

        theta_edges = [math.radians(90 - angle) for angle in angular_edges]
        if self.radius_mode == POLAR_RADIUS_MODES[0]:
            ring_rows = sorted(range(n_rows), key=lambda idx: y_groups[idx][0])
        else:
            ring_rows = list(range(n_rows - 1, -1, -1))

        for ring_idx, display_row in enumerate(ring_rows):
            r_inner = INNER_BLANK_ROWS + ring_idx * ring_span
            r_outer = r_inner + ring_span
            for col in range(len(x_groups)):
                value = disp[display_row][col]
                fill = ("#ffffff" if result_only else
                        delay_color(value, low, high) if palette == "Delay" else palette_color(value, low, high, palette))
                points = polar_cell_points(cx, cy, scale, r_inner, r_outer, theta_edges[col], theta_edges[col + 1])
                missing = value is None or not math.isfinite(float(value))
                hatch_missing = missing and not (key == "rf" and self.difference)
                canvas.create_polygon(
                    points,
                    fill=fill,
                    outline="#c4c6ca" if hatch_missing else "",
                    stipple="gray25" if hatch_missing else "",
                )

        layout = {
            "geometry": "polar", "cx": cx, "cy": cy, "scale": scale,
            "angular_edges_deg": angular_edges, "x_groups": x_groups, "y_groups": y_groups,
            "ring_rows": ring_rows, "ring_span": ring_span,
        }
        outer_r = (INNER_BLANK_ROWS + n_rows * ring_span) * scale
        canvas.create_oval(cx - outer_r, cy - outer_r, cx + outer_r, cy + outer_r, outline="#475467")
        if overlay is not None:
            overlay(layout)
        draw_polar_selection(
            canvas, self.selected_cell,
            cx,
            cy,
            scale,
            theta_edges,
            x_groups,
            y_groups,
            ring_rows,
            ring_span,
        )

        canvas.create_text(cx, cy - outer_r - 18, text="x columns span visual angle", fill="#475467")
        canvas.create_text(
            cx,
            cy + outer_r + 22,
            text=("Saved detection" if result_only else
                  self.value_mode if palette != "Delay" else "Delay (ms)"),
            fill="#475467",
        )
        if not result_only:
            draw_colorbar(canvas, w - 124, cy - min(220, 2 * outer_r) / 2,
                                min(220, 2 * outer_r), low, high, palette, value_suffix,
                                difference=self.difference, show_missing=any(value is None or not math.isfinite(float(value)) for row in disp for value in row))
        return layout

    def draw_rgb(
        self, total_disp, delay_disp, entropy_disp, x_groups, y_groups, time_bounds_ms, *, polar: bool,
    ) -> dict | None:
        canvas = self.canvas
        canvas.delete("all")
        w, h = max(canvas.winfo_width(), 200), max(canvas.winfo_height(), 160)
        margin_l, margin_r, margin_t, margin_b = 78, 188, 56, 68
        plot_w = max(10, w - margin_l - margin_r)
        plot_h = max(10, h - margin_t - margin_b)
        n_rows = len(y_groups)
        cell_x, cell_y, grid_w, grid_h = spatial_grid_dimensions(
            plot_w,
            plot_h,
            len(x_groups),
            n_rows,
            minimum_cell_width=4.0,
        )
        x0 = margin_l + (plot_w - grid_w) / 2
        y0 = margin_t + (plot_h - grid_h) / 2
        _response_low, response_high = nonnegative_response_range(total_disp)
        max_total = max(response_high, 1.0)
        min_delay, max_delay = time_bounds_ms
        delay_span = max(max_delay - min_delay, 1.0)

        if polar:
            return self._draw_rgb_polar(
                total_disp,
                delay_disp,
                entropy_disp,
                x_groups,
                y_groups,
                max_total,
                min_delay,
                delay_span,
            )

        canvas.create_text(20, 22, anchor="w", text="RGB composite", font=("TkDefaultFont", 13, "bold"), fill="#1d1d1f")
        canvas.create_text(
            20,
            44,
            anchor="w",
            text=f"R {self.value_mode}; G count-rate-peak delay; B temporal entropy",
            fill="#667085",
        )

        for display_y in range(n_rows):
            y = y0 + display_y * cell_y
            for group_idx, (x_start, x_end) in enumerate(x_groups):
                color = rgb_response_color(
                    total_disp[display_y][group_idx],
                    delay_disp[display_y][group_idx],
                    entropy_disp[display_y][group_idx],
                    max_total, min_delay, delay_span,
                )
                missing = color is None
                fill = "#e6e8eb" if missing else hex_color(color)
                x = x0 + group_idx * cell_x
                canvas.create_rectangle(
                    x,
                    y,
                    x + cell_x,
                    y + cell_y,
                    fill=fill,
                    outline="#ffffff",
                    width=0,
                )
                if missing:
                    draw_missing_hatch(canvas, x, y, x + cell_x, y + cell_y)
        draw_selection(
            canvas, self.selected_cell,
            x0,
            y0,
            cell_x,
            cell_y,
            x_groups,
            y_groups,
        )
        draw_axes(
            canvas, self.x_positions, self.y_positions,
            x0,
            y0,
            cell_x,
            cell_y,
            grid_w,
            grid_h,
            x_groups,
            y_groups,
        )
        legend_x = min(x0 + grid_w + 34, w - 154)
        legend_y = y0
        self._draw_rgb_legend(legend_x, legend_y)
        return {
            "geometry": "rectangle",
            "x0": x0,
            "y0": y0,
            "cell": cell_x,
            "cell_y": cell_y,
            "grid_w": grid_w,
            "grid_h": grid_h,
            "x_groups": x_groups,
            "y_groups": y_groups,
        }

    def _draw_rgb_polar(
        self,
        total_disp: list[list[float | None]],
        delay_disp: list[list[float | None]],
        entropy_disp: list[list[float | None]],
        x_groups: list[AxisGroup],
        y_groups: list[AxisGroup],
        max_total: float,
        min_delay: float,
        delay_span: float,
    ) -> dict | None:
        canvas = self.canvas
        canvas.delete("all")
        w, h = max(canvas.winfo_width(), 200), max(canvas.winfo_height(), 160)
        angular_edges = self.spatial_axes.grouped_edges(x_groups)
        if not angular_edges:
            canvas.create_text(w / 2, h / 2, text="Polar view needs angular coordinates", fill="#475467")
            return
        n_rows = len(y_groups)
        ring_span = polar_ring_span(n_rows)
        radius_units = INNER_BLANK_ROWS + n_rows * ring_span + POLAR_PAD_ROWS
        scale = max(4.0, min((w - 220) / (2 * radius_units), (h - 130) / (2 * radius_units)))
        cx = w / 2
        cy = h / 2 + 22
        canvas.create_text(20, 22, anchor="w", text="RGB composite", font=("TkDefaultFont", 15, "bold"), fill="#111827")
        canvas.create_text(
            20,
            44,
            anchor="w",
            text=(
                f"Polar layout; R {self.value_mode}; G count-rate-peak delay; "
                "B temporal entropy"
            ),
            fill="#667085",
        )
        canvas.create_oval(
            cx - INNER_BLANK_ROWS * scale,
            cy - INNER_BLANK_ROWS * scale,
            cx + INNER_BLANK_ROWS * scale,
            cy + INNER_BLANK_ROWS * scale,
            fill="#f8fafc",
            outline="#e5e7eb",
        )
        theta_edges = [math.radians(90 - angle) for angle in angular_edges]
        if self.radius_mode == POLAR_RADIUS_MODES[0]:
            ring_rows = sorted(range(n_rows), key=lambda index: y_groups[index][0])
        else:
            ring_rows = list(range(n_rows - 1, -1, -1))

        for ring_idx, display_row in enumerate(ring_rows):
            for column in range(len(x_groups)):
                color = rgb_response_color(
                    total_disp[display_row][column],
                    delay_disp[display_row][column],
                    entropy_disp[display_row][column],
                    max_total, min_delay, delay_span,
                )
                missing = color is None
                fill = "#e6e8eb" if missing else hex_color(color)
                points = polar_cell_points(
                    cx,
                    cy,
                    scale,
                    INNER_BLANK_ROWS + ring_idx * ring_span,
                    INNER_BLANK_ROWS + (ring_idx + 1) * ring_span,
                    theta_edges[column],
                    theta_edges[column + 1],
                )
                canvas.create_polygon(
                    points,
                    fill=fill,
                    outline="#c4c6ca" if missing else "",
                    stipple="gray25" if missing else "",
                )

        draw_polar_selection(
            canvas, self.selected_cell,
            cx,
            cy,
            scale,
            theta_edges,
            x_groups,
            y_groups,
            ring_rows,
            ring_span,
        )
        outer_r = (INNER_BLANK_ROWS + n_rows * ring_span) * scale
        canvas.create_oval(cx - outer_r, cy - outer_r, cx + outer_r, cy + outer_r, outline="#475467")
        legend_x = min(cx + outer_r + 26, w - 154)
        legend_y = max(64.0, cy - 40.0)
        self._draw_rgb_legend(legend_x, legend_y)
        return {
            "geometry": "polar",
            "cx": cx,
            "cy": cy,
            "scale": scale,
            "angular_edges_deg": angular_edges,
            "x_groups": x_groups,
            "y_groups": y_groups,
            "ring_rows": ring_rows,
            "ring_span": ring_span,
        }

    def _draw_rgb_legend(self, legend_x, legend_y):
        canvas = self.canvas
        for i, (label, color) in enumerate(
            ((f"R {value_mode_unit(self.value_mode)}", "#dc2626"), ("G delay", "#16a34a"), ("B entropy", "#2563eb"))
        ):
            y = legend_y + i * 26
            canvas.create_rectangle(legend_x, y, legend_x + 16, y + 16, fill=color, outline="")
            canvas.create_text(legend_x + 24, y + 8, anchor="w", text=label, fill="#475467")
        missing_y = legend_y + 82
        canvas.create_rectangle(
            legend_x,
            missing_y,
            legend_x + 16,
            missing_y + 16,
            fill="#e6e8eb",
            outline="#c4c6ca",
        )
        draw_missing_hatch(
            canvas,
            legend_x,
            missing_y,
            legend_x + 16,
            missing_y + 16,
        )
        canvas.create_text(
            legend_x + 24,
            missing_y + 8,
            anchor="w",
            text="No occupancy",
            fill="#6e6e73",
        )
