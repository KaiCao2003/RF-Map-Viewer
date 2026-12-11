"""Canvas drawing and lookup geometry for the timeline and its bin-map previews."""
from __future__ import annotations

import math

from rfmapping_viewer.constants import (
    POLAR_RADIUS_MODES, SINGLETON_Y_REFERENCE_COLUMNS, SINGLETON_Y_REFERENCE_ROWS, VALUE_MODE_COUNT,
)
from rfmapping_viewer.display import (
    format_ms, format_response_value, matrix_atlas_ppm_data, palette_color, polar_matrix_atlas_ppm_data,
    polar_ring_span, timeline_chart_points, timeline_position_fraction, timeline_response_high,
)
from rfmapping_viewer.plot_viewmodel import TimelineChartViewModel
from rfmapping_viewer.tk_support import tk


def draw_response_chart(canvas: tk.Canvas, width: float, chart: TimelineChartViewModel, *, value_mode: str,
                        selection_caption: str, selected_bounds: tuple[float, float] | None,
                        target_width_ms: float, base_bin_ms: float) -> tuple[float, float, float, float]:
    display_bins = len(chart.bounds_ms)
    axis_start_ms, axis_end_ms = chart.bounds_ms[0][0], chart.bounds_ms[-1][1]
    time_totals = chart.all_positions
    selected_values = ([0.0 if v is None else v for v in chart.selected_values]
                       if chart.selected_values is not None else None)
    time_group_centers_ms = chart.centers_ms
    timing_warning = " Negative bins may include previous-stimulus responses." if axis_start_ms < 0.0 else ""
    canvas.create_text(20, 22, anchor="w", text=f"Timeline and {display_bins} bin maps", font=("TkDefaultFont", 15, "bold"), fill="#111827")
    canvas.create_text(
        20,
        44,
        anchor="w",
        text=(
            f"Timeline selection {selection_caption}; "
            f"target width {format_ms(target_width_ms)} ms; "
            "maps show actual time intervals; "
            f"{value_mode}."
            f"{timing_warning}"
        ),
        fill="#667085",
    )

    chart_x, chart_y = 64, 78
    chart_w = max(320, width - 140)
    chart_h = 62
    blue_high = timeline_response_high(time_totals)
    red_high = (
        timeline_response_high(selected_values)
        if selected_values is not None
        else None
    )
    zero_x: float | None = None
    if axis_start_ms <= 0.0 <= axis_end_ms and axis_end_ms > axis_start_ms:
        zero_x = chart_x + chart_w * (0.0 - axis_start_ms) / (axis_end_ms - axis_start_ms)
        if axis_start_ms < 0.0:
            canvas.create_rectangle(chart_x, chart_y, zero_x, chart_y + chart_h, fill="#f8fafc", outline="")
    canvas.create_rectangle(chart_x, chart_y, chart_x + chart_w, chart_y + chart_h, outline="#cbd5e1")
    if zero_x is not None:
        canvas.create_line(zero_x, chart_y, zero_x, chart_y + chart_h, fill="#7c3aed", width=1, dash=(4, 3))
        canvas.create_text(zero_x + 4, chart_y + 5, anchor="nw", text="VS 0 ms", fill="#6d28d9", font=("TkDefaultFont", 10, "bold"))

    legend_y = chart_y - 11
    canvas.create_line(chart_x, legend_y, chart_x + 16, legend_y, fill="#2563eb", width=2)
    all_positions_label = (
        "All positions (sum)"
        if value_mode == VALUE_MODE_COUNT
        else "All positions (weighted mean)"
    )
    canvas.create_text(
        chart_x + 21,
        legend_y,
        anchor="w",
        text=all_positions_label,
        fill="#2563eb",
        font=("TkDefaultFont", 10),
    )
    if selected_values is not None:
        canvas.create_line(chart_x + 196, legend_y, chart_x + 212, legend_y, fill="#dc2626", width=2)
        canvas.create_text(chart_x + 217, legend_y, anchor="w", text="Selected cell", fill="#dc2626", font=("TkDefaultFont", 10))
    points = timeline_chart_points(
        time_totals,
        time_group_centers_ms,
        (axis_start_ms, axis_end_ms),
        blue_high,
        (chart_x, chart_y, chart_w, chart_h),
    )
    if len(points) >= 4:
        canvas.create_line(*points, fill="#2563eb", width=2, smooth=False)
    elif len(points) == 2:
        canvas.create_oval(
            points[0] - 2,
            points[1] - 2,
            points[0] + 2,
            points[1] + 2,
            fill="#2563eb",
            outline="",
        )
    if selected_values is not None:
        assert red_high is not None
        selected_points = timeline_chart_points(
            selected_values,
            time_group_centers_ms,
            (axis_start_ms, axis_end_ms),
            red_high,
            (chart_x, chart_y, chart_w, chart_h),
        )
        if len(selected_points) >= 4:
            canvas.create_line(
                *selected_points,
                fill="#dc2626",
                width=1.8,
                smooth=False,
            )
        elif len(selected_points) == 2:
            canvas.create_oval(
                selected_points[0] - 2,
                selected_points[1] - 2,
                selected_points[0] + 2,
                selected_points[1] + 2,
                fill="#dc2626",
                outline="",
            )
    red_axis_x = chart_x - 20
    blue_axis_x = chart_x + chart_w + 20
    axis_font = ("TkDefaultFont", 10)
    if red_high is not None:
        canvas.create_line(red_axis_x, chart_y, red_axis_x, chart_y + chart_h, fill="#dc2626", width=1)
        canvas.create_line(red_axis_x - 4, chart_y, red_axis_x, chart_y, fill="#dc2626")
        canvas.create_line(red_axis_x - 4, chart_y + chart_h, red_axis_x, chart_y + chart_h, fill="#dc2626")
        canvas.create_text(
            red_axis_x - 7,
            chart_y,
            anchor="e",
            text=format_response_value(red_high, value_mode),
            fill="#dc2626",
            font=axis_font,
        )
        canvas.create_text(
            red_axis_x - 7,
            chart_y + chart_h,
            anchor="e",
            text="0",
            fill="#dc2626",
            font=axis_font,
        )
    canvas.create_line(blue_axis_x, chart_y, blue_axis_x, chart_y + chart_h, fill="#2563eb", width=1)
    canvas.create_line(blue_axis_x, chart_y, blue_axis_x + 4, chart_y, fill="#2563eb")
    canvas.create_line(blue_axis_x, chart_y + chart_h, blue_axis_x + 4, chart_y + chart_h, fill="#2563eb")
    canvas.create_text(
        blue_axis_x + 7,
        chart_y,
        anchor="w",
        text=format_response_value(blue_high, value_mode),
        fill="#2563eb",
        font=axis_font,
    )
    canvas.create_text(blue_axis_x + 7, chart_y + chart_h, anchor="w", text="0", fill="#2563eb", font=axis_font)
    if selected_bounds is not None:
        selected_start_ms, selected_end_ms = selected_bounds
        time_span_ms = max(axis_end_ms - axis_start_ms, base_bin_ms)
        range_x0 = chart_x + chart_w * (selected_start_ms - axis_start_ms) / time_span_ms
        range_x1 = chart_x + chart_w * (selected_end_ms - axis_start_ms) / time_span_ms
        canvas.create_rectangle(range_x0, chart_y, range_x1, chart_y + chart_h, outline="#16a34a", width=1)
    max_tick_intervals = 5
    tick_step = max(1, int(math.ceil(display_bins / max_tick_intervals)))
    tick_boundaries = list(range(0, display_bins + 1, tick_step))
    if tick_boundaries[-1] != display_bins:
        tick_boundaries.append(display_bins)
    for boundary in tick_boundaries:
        time_ms = axis_start_ms if boundary == 0 else chart.bounds_ms[boundary - 1][1]
        x = chart_x + chart_w * timeline_position_fraction(
            time_ms,
            axis_start_ms,
            axis_end_ms,
        )
        anchor = "w" if boundary == 0 else ("e" if boundary == display_bins else "center")
        canvas.create_line(x, chart_y + chart_h, x, chart_y + chart_h + 4, fill="#64748b")
        canvas.create_text(
            x,
            chart_y + chart_h + 17,
            anchor=anchor,
            text=format_ms(time_ms),
            fill="#475467",
            font=("TkDefaultFont", 10),
        )
    canvas.create_text(
        chart_x + chart_w / 2,
        chart_y + chart_h + 36,
        anchor="center",
        text="Time from VS onset (ms)",
        fill="#475467",
        font=("TkDefaultFont", 10),
    )

    return chart_x, chart_y, chart_w, chart_h


def timeline_mini_layout(
    canvas: tk.Canvas,
    width: float,
    height: float,
    visible_count: int,
    x_count: int,
    y_count: int,
) -> dict[str, float | int]:
    try:
        screen_w = float(canvas.winfo_screenwidth())
        screen_h = float(canvas.winfo_screenheight())
    except tk.TclError:
        screen_w, screen_h = width, height
    try:
        window = canvas.winfo_toplevel()
        window_w = float(window.winfo_width())
        window_h = float(window.winfo_height())
    except tk.TclError:
        window_w, window_h = width, height

    count = max(1, int(visible_count))
    x_count = max(1, int(x_count))
    y_count = max(1, int(y_count))
    gap_x = max(1.0, min(3.0, width * 0.002))
    label_gap = 4.0
    label_height = 12.0
    row_gap = max(10.0, min(16.0, height * 0.014))
    left = 44.0
    right_pad = 44.0
    available_w = max(120.0, width - left - right_pad)
    base_grid_h = min(78.0, max(44.0, min(screen_h * 0.085, window_h * 0.12)))
    density_scale = min(1.0, max(0.35, math.sqrt(50.0 / count)))
    target_grid_h = max(18.0, base_grid_h * density_scale)
    target_aspect = (
        SINGLETON_Y_REFERENCE_COLUMNS / SINGLETON_Y_REFERENCE_ROWS
        if y_count == 1
        else x_count / y_count
    )
    target_grid_w = target_grid_h * target_aspect
    target_grid_w = max(target_grid_w, 2.0 * x_count)
    target_grid_h = target_grid_w / target_aspect
    max_cols_by_width = max(1, int((available_w + gap_x) // max(1.0, target_grid_w + gap_x)))
    max_cols_by_screen = max(1, int((min(screen_w, window_w, width) - left - right_pad + gap_x) // max(1.0, target_grid_w + gap_x)))
    cols = min(count, max(1, min(max_cols_by_width, max_cols_by_screen)))
    slot_w = max(1.0, (available_w - (cols - 1) * gap_x) / cols)
    grid_w = min(target_grid_w, slot_w)
    cell_x = max(2.0, grid_w / x_count)
    grid_w = cell_x * x_count
    grid_h = grid_w / target_aspect
    cell_y = grid_h / y_count
    row_step = grid_h + label_gap + label_height + row_gap
    rows = int(math.ceil(count / cols))
    return {
        "left": left,
        "cols": cols,
        "rows": rows,
        "gap_x": gap_x,
        "label_gap": label_gap,
        "label_height": label_height,
        "row_gap": row_gap,
        "slot_w": slot_w,
        "cell": cell_x,
        "cell_y": cell_y,
        "grid_w": grid_w,
        "grid_h": grid_h,
        "row_step": row_step,
    }


def timeline_atlas_image(canvas: tk.Canvas, frames_by_bin, high, visible_bins, tile_positions,
                         atlas_width, atlas_height, cell_width, cell_height, palette,
                         *, polar, angular_edges, y_groups, radius_mode):
    color_for_value = lambda value, high=high, palette=palette: palette_color(value, 0.0, high, palette)
    if polar:
        if radius_mode == POLAR_RADIUS_MODES[0]:
            ring_rows = sorted(range(len(y_groups)), key=lambda index: y_groups[index][0])
        else:
            ring_rows = list(range(len(y_groups) - 1, -1, -1))
        ring_span = polar_ring_span(len(y_groups))
        polar_tiles = [
            (
                frames_by_bin[bin_idx],
                *tile_positions[bin_idx],
                cell_width,
                angular_edges,
                ring_rows,
                ring_span,
            )
            for bin_idx in visible_bins
        ]
        ppm = polar_matrix_atlas_ppm_data(
            polar_tiles,
            atlas_width,
            atlas_height,
            color_for_value,
        )
    else:
        tiles = [
            (
                frames_by_bin[bin_idx],
                *tile_positions[bin_idx],
                cell_width,
                cell_height,
            )
            for bin_idx in visible_bins
        ]
        ppm = matrix_atlas_ppm_data(
            tiles,
            atlas_width,
            atlas_height,
            color_for_value,
        )
    return tk.PhotoImage(master=canvas, data=ppm, format="PPM")



def tile_at_point(
    timeline_layout, cells,
    event_x: float,
    event_y: float,
    *,
    include_label: bool,
) -> dict[str, object] | None:
    """Find the one timeline mini-map candidate at a canvas coordinate."""
    if not timeline_layout or not cells:
        return None
    mini_left = float(timeline_layout["mini_left"])
    mini_top = float(timeline_layout["mini_top"])
    slot_w = float(timeline_layout["mini_w"])
    gap_x = float(timeline_layout["gap_x"])
    row_step = float(timeline_layout["row_step"])
    cols = max(1, int(timeline_layout["cols"]))
    relative_x = event_x - mini_left
    relative_y = event_y - mini_top
    slot_stride = slot_w + gap_x
    if relative_x < 0.0 or relative_y < 0.0 or slot_stride <= 0.0 or row_step <= 0.0:
        return None
    column = int(relative_x // slot_stride)
    row = int(relative_y // row_step)
    if not (0 <= column < cols and row >= 0):
        return None
    candidate_index = row * cols + column
    if not (0 <= candidate_index < len(cells)):
        return None
    candidate = cells[candidate_index]
    x0 = float(candidate["x0"])
    y0 = float(candidate["y0"])
    grid_w = float(candidate["grid_w"])
    grid_h = float(candidate["grid_h"])
    if include_label:
        bottom = y0 + grid_h + float(candidate.get("label_gap", 4.0)) + float(
            candidate.get("label_height", 12.0)
        )
        inside = x0 <= event_x <= x0 + grid_w and y0 <= event_y <= bottom
    else:
        inside = x0 <= event_x < x0 + grid_w and y0 <= event_y < y0 + grid_h
    return candidate if inside else None
