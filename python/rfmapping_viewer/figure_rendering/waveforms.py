"""Render waveform heatmaps with recorded channel geometry and time bounds."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from PIL import ImageDraw

from rfmapping_viewer.figure_models import FigureExportValidationError, PlotSpec
from . import drawing


def _waveform_payload(
    data: Any,
) -> tuple[
    list[list[float | None]],
    list[float],
    list[float],
    list[str],
    int,
]:
    """Validate the normalized local-waveform renderer payload.

    The matrix is channel-major: one row per selected channel and one column
    per waveform time sample.  This is intentionally a small target-local
    contract so both the Tk view and Figure Composer can consume the same
    baseline-corrected data without importing scientific analysis code.
    """

    if not isinstance(data, Mapping):
        raise FigureExportValidationError(
            "waveform data must be a mapping with matrix, times_ms, "
            "channel_labels, and best_channel_row"
        )
    matrix = drawing.scalar_matrix(drawing.matrix_payload(data))
    rows, columns = len(matrix), len(matrix[0])

    times_source = drawing.mapping_value(data, "times_ms", "time_ms")
    if times_source is None:
        raise FigureExportValidationError("waveform times_ms is required")
    times = [
        drawing.finite_float(value, label="waveform time")
        for value in drawing.sequence(times_source, label="waveform times_ms")
    ]
    if len(times) != columns:
        raise FigureExportValidationError(
            f"waveform times_ms must contain exactly {columns} values"
        )
    if any(right <= left for left, right in zip(times, times[1:])):
        raise FigureExportValidationError(
            "waveform times_ms must be strictly increasing"
        )
    time_edges_source = drawing.mapping_value(data, "time_edges_ms")
    if time_edges_source is None:
        time_edges = _waveform_time_boundaries(times)
    else:
        time_edges = [
            drawing.finite_float(value, label="waveform time edge")
            for value in drawing.sequence(
                time_edges_source, label="waveform time_edges_ms"
            )
        ]
        if len(time_edges) != columns + 1:
            raise FigureExportValidationError(
                "waveform time_edges_ms must contain exactly one more value "
                "than times_ms"
            )
        if any(
            right <= left for left, right in zip(time_edges, time_edges[1:])
        ):
            raise FigureExportValidationError(
                "waveform time_edges_ms must be strictly increasing"
            )
        if any(
            center < time_edges[index] or center > time_edges[index + 1]
            for index, center in enumerate(times)
        ):
            raise FigureExportValidationError(
                "each waveform time must fall inside its time_edges_ms interval"
            )

    labels_source = drawing.mapping_value(data, "channel_labels", "channel_ids")
    if labels_source is None:
        raise FigureExportValidationError("waveform channel_labels is required")
    labels = [
        str(value).strip()
        for value in drawing.sequence(labels_source, label="waveform channel_labels")
    ]
    if len(labels) != rows:
        raise FigureExportValidationError(
            f"waveform channel_labels must contain exactly {rows} values"
        )
    if any(not label for label in labels):
        raise FigureExportValidationError(
            "waveform channel_labels must not contain empty labels"
        )

    best_row = drawing.mapping_value(data, "best_channel_row", "best_row_index")
    if isinstance(best_row, bool) or not isinstance(best_row, int):
        raise FigureExportValidationError(
            "waveform best_channel_row must be an integer"
        )
    if best_row < 0 or best_row >= rows:
        raise FigureExportValidationError(
            f"waveform best_channel_row must be inside 0..{rows - 1}"
        )
    return matrix, times, time_edges, labels, best_row


def _waveform_time_boundaries(times: Sequence[float]) -> list[float]:
    if len(times) == 1:
        return [times[0] - 0.5, times[0] + 0.5]
    boundaries = [times[0] - (times[1] - times[0]) / 2.0]
    boundaries.extend(
        (left + right) / 2.0 for left, right in zip(times, times[1:])
    )
    boundaries.append(times[-1] + (times[-1] - times[-2]) / 2.0)
    return boundaries


def draw_waveform_heatmap(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    spec: PlotSpec,
    *,
    include_details: bool = True,
) -> None:
    """Draw a channel-by-time waveform heatmap without square-cell scaling."""

    matrix, times, time_boundaries, channel_labels, best_row = (
        _waveform_payload(spec.data)
    )
    if not include_details:
        channel_labels = [label.partition(" · ")[0] for label in channel_labels]
    rows, columns = len(matrix), len(matrix[0])
    left, top, right, bottom = box
    show_axes = drawing.boolean_option(spec.options, "show_axes", default=True)
    show_colorbar = drawing.boolean_option(spec.options, "show_colorbar", default=True)
    show_zero_time = drawing.boolean_option(
        spec.options, "show_zero_time", default=True
    )
    missing_color = drawing.color(
        spec.options.get("missing_color", "#edf0f3"), label="missing_color"
    )
    palette = str(spec.options.get("palette", "rdbu_r")).strip().lower()
    if palette not in {"rdbu_r", "rdbu-r"}:
        raise FigureExportValidationError(
            "waveform palette must be 'rdbu_r'"
        )

    low, high = drawing.bounds(matrix, spec.options)
    amplitude = max(abs(low), abs(high))
    low, high = -amplitude, amplitude
    colors = [
        [
            missing_color if value is None else drawing.palette_color(value, low, high, palette)
            for value in row
        ]
        for row in matrix
    ]

    panel_width = right - left
    panel_height = bottom - top
    axis_font = drawing.load_font(max(11, min(17, round(panel_height * 0.035))))
    best_axis_font = drawing.load_font(max(11, min(17, round(panel_height * 0.035))), bold=True)
    if show_axes:
        measured_label_width = max(
            (
                draw.textbbox((0, 0), label, font=axis_font)[2]
                for label in channel_labels
            ),
            default=0,
        )
        axis_left = max(
            50,
            min(round(panel_width * 0.34), measured_label_width + 20),
        )
        axis_bottom = max(34, round(panel_height * 0.13))
    else:
        axis_left = axis_bottom = 0
    value_unit = str(spec.options.get("value_unit", "µV"))
    bar_width = drawing.colorbar_width(draw, low, high, value_unit) if show_colorbar else 0
    colorbar_space = max(bar_width + 16, round(panel_width * 0.17)) if show_colorbar else 0
    grid_box = (
        left + axis_left,
        top + (6 if show_axes or show_colorbar else 0),
        right - colorbar_space,
        bottom - axis_bottom,
    )
    grid_width = grid_box[2] - grid_box[0]
    grid_height = grid_box[3] - grid_box[1]
    if grid_width < columns or grid_height < rows:
        raise FigureExportValidationError(
            "plot panel is too small for waveform axes and colorbar"
        )

    # Time samples and channels have different physical dimensions.  Filling
    # the available rectangle (rather than forcing square spatial-map cells)
    # keeps the 5 x 60 artifact legible in narrow multi-panel pages.
    cell_height = grid_height / rows

    def time_x(value: float) -> float:
        return drawing.scale(
            value,
            time_boundaries[0],
            time_boundaries[-1],
            grid_box[0],
            grid_box[2],
        )

    for row_index, row in enumerate(colors):
        y0 = round(grid_box[1] + cell_height * row_index)
        y1 = round(grid_box[1] + cell_height * (row_index + 1))
        for column_index, color in enumerate(row):
            x0 = round(time_x(time_boundaries[column_index]))
            x1 = round(time_x(time_boundaries[column_index + 1]))
            draw.rectangle((x0, y0, x1, y1), fill=color)
        if row_index:
            draw.line(
                (grid_box[0], y0, grid_box[2], y0),
                fill="#ffffff",
                width=1,
            )

    if show_zero_time and time_boundaries[0] <= 0.0 <= time_boundaries[-1]:
        zero_x = time_x(0.0)
        dash = max(3, round(grid_height * 0.025))
        gap = max(2, dash // 2)
        y = grid_box[1]
        while y < grid_box[3]:
            draw.line(
                (zero_x, y, zero_x, min(grid_box[3], y + dash)),
                fill="#111827",
                width=1,
            )
            y += dash + gap

    best_y0 = round(grid_box[1] + cell_height * best_row)
    best_y1 = round(grid_box[1] + cell_height * (best_row + 1))
    draw.rectangle(
        (grid_box[0], best_y0, grid_box[2], best_y1),
        outline="#dc2626",
        width=2,
    )
    draw.rectangle(grid_box, outline="#334155", width=2)

    if show_axes:
        axis_color = "#475467"
        for row_index, label in enumerate(channel_labels):
            center_y = grid_box[1] + cell_height * (row_index + 0.5)
            marker_radius = max(3, min(7, round(cell_height * 0.12)))
            marker_x = grid_box[0] - marker_radius - 3
            draw.ellipse(
                (
                    marker_x - marker_radius,
                    center_y - marker_radius,
                    marker_x + marker_radius,
                    center_y + marker_radius,
                ),
                fill="#dc2626" if row_index == best_row else "#ffffff",
                outline="#b42318" if row_index == best_row else "#667085",
                width=2 if row_index == best_row else 1,
            )
            draw.text(
                (marker_x - marker_radius - 5, center_y),
                label,
                fill="#b42318" if row_index == best_row else axis_color,
                font=best_axis_font if row_index == best_row else axis_font,
                anchor="rm",
            )
        tick_labels = [f"{value:.4g}" for value in times]
        tick_positions = [time_x(value) for value in times]
        tick_widths = [
            draw.textbbox((0, 0), label, font=axis_font)[2]
            for label in tick_labels
        ]
        for index in drawing.non_overlapping_tick_indices(
            tick_positions,
            tick_widths,
            padding=max(6.0, panel_height * 0.012),
        ):
            x = time_x(times[index])
            draw.line(
                (x, grid_box[3], x, grid_box[3] + 4),
                fill=axis_color,
                width=1,
            )
            draw.text(
                (x, grid_box[3] + 6),
                tick_labels[index],
                fill=axis_color,
                font=axis_font,
                anchor="ma",
            )
        draw.text(
            ((grid_box[0] + grid_box[2]) / 2.0, bottom - 2),
            "Time from spike alignment (ms)",
            fill=axis_color,
            font=axis_font,
            anchor="md",
        )
        draw.text(
            (left + 2, grid_box[1]),
            "channel",
            fill=axis_color,
            font=axis_font,
            anchor="la",
        )

    if show_colorbar:
        colorbar_left = min(right - bar_width, round(grid_box[2] + 16))
        drawing.draw_scalar_colorbar(
            draw,
            (
                colorbar_left,
                round(grid_box[1]),
                colorbar_left + 12,
                round(grid_box[3]),
            ),
            low,
            high,
            palette,
            str(spec.options.get("value_unit", "µV")),
        )
