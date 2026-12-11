"""Render RF timeline curves and spatial frames with physical time boundaries."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from PIL import ImageDraw

from rfmapping_viewer.figure_models import FigureExportValidationError, PlotSpec, automatic_grid
from . import drawing, maps, traces


def _timeline_index(
    data: Mapping[str, Any], key: str, *, default: int, count: int
) -> int:
    if key not in data:
        return default
    value = data[key]
    if isinstance(value, bool) or not isinstance(value, int):
        raise FigureExportValidationError(f"timeline {key} must be an integer")
    if value < 0 or value >= count:
        raise FigureExportValidationError(
            f"timeline {key} must be inside 0..{count - 1}"
        )
    return value


def _timeline_boundaries(times: Sequence[float]) -> list[float]:
    if not times:
        raise FigureExportValidationError("timeline times must not be empty")
    if any(right <= left for left, right in zip(times, times[1:])):
        raise FigureExportValidationError(
            "timeline times must be strictly increasing"
        )
    if len(times) == 1:
        return [times[0] - 0.5, times[0] + 0.5]
    boundaries = [times[0] - (times[1] - times[0]) / 2.0]
    boundaries.extend(
        (left + right) / 2.0 for left, right in zip(times, times[1:])
    )
    boundaries.append(times[-1] + (times[-1] - times[-2]) / 2.0)
    return boundaries


def _timeline_edges(
    data: Mapping[str, Any],
    times: Sequence[float],
) -> list[float]:
    source = data.get("time_edges")
    if source is None:
        return _timeline_boundaries(times)
    edges = [
        drawing.finite_float(value, label="timeline time edge")
        for value in drawing.sequence(source, label="timeline time edges")
    ]
    if len(edges) != len(times) + 1:
        raise FigureExportValidationError(
            "timeline time_edges must contain exactly one more value than times"
        )
    if any(right <= left for left, right in zip(edges, edges[1:])):
        raise FigureExportValidationError(
            "timeline time_edges must be strictly increasing"
        )
    if any(
        center < edges[index] or center > edges[index + 1]
        for index, center in enumerate(times)
    ):
        raise FigureExportValidationError(
            "each timeline time must fall inside its time_edges interval"
        )
    return edges


def draw_timeline_curves(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    data: Mapping[str, Any],
    *,
    include_details: bool = True,
) -> None:
    totals_source = data.get("totals")
    totals = [
        drawing.finite_float(value, label="timeline total")
        for value in drawing.sequence(totals_source, label="timeline totals")
    ]
    if not totals:
        raise FigureExportValidationError("timeline totals must not be empty")
    times_source = data.get("times")
    if times_source is None:
        times = [float(index) for index in range(len(totals))]
    else:
        times = [
            drawing.finite_float(value, label="timeline time")
            for value in drawing.sequence(times_source, label="timeline times")
        ]
    if len(times) != len(totals):
        raise FigureExportValidationError(
            "timeline times and totals must have equal lengths"
        )
    time_boundaries = _timeline_edges(data, times)

    selected_source = data.get("selected")
    selected: list[float] | None = None
    if selected_source is not None:
        selected = [
            0.0 if value is None else drawing.finite_float(value, label="selected-cell timeline value")
            for value in drawing.sequence(selected_source, label="selected-cell timeline")
        ]
        if len(selected) != len(times):
            raise FigureExportValidationError(
                "timeline selected curve must have the same length as times"
            )

    selection_start = _timeline_index(
        data, "selection_start_index", default=0, count=len(times)
    )
    selection_end = _timeline_index(
        data,
        "selection_end_index",
        default=len(times) - 1,
        count=len(times),
    )
    if selection_end < selection_start:
        raise FigureExportValidationError(
            "timeline selection_end_index must not precede selection_start_index"
        )
    active_index = (
        _timeline_index(data, "active_index", default=0, count=len(times))
        if "active_index" in data
        else None
    )

    left, top, right, bottom = box
    axis_font = drawing.load_font(max(11, min(17, round((bottom - top) * 0.065))))
    time_unit = str(data.get("time_unit", "ms"))
    value_unit = str(data.get("value_unit", "")) if not include_details else ""
    x_padding = max(24, round((right - left) * 0.06))
    y_padding = max(14, round((bottom - top) * 0.13))
    top_padding = y_padding
    bottom_padding = y_padding
    if not include_details:
        maxima = [max(max(totals), 1.0)]
        if selected is not None:
            maxima.append(max(max(selected), 1.0))
        x_padding = max(x_padding, math.ceil(max(
            draw.textlength(f"{value:.3g} {value_unit}".rstrip(), font=axis_font)
            for value in maxima
        )) + 5)
        top_padding = max(top_padding, 22)
        bottom_padding = max(bottom_padding, 36)
    plot_box = (
        left + x_padding, top + top_padding, right - x_padding, bottom - bottom_padding
    )
    if plot_box[2] <= plot_box[0] or plot_box[3] <= plot_box[1]:
        raise FigureExportValidationError("timeline panel is too small for its curve axes")
    plot_height = plot_box[3] - plot_box[1]
    time_low, time_high = time_boundaries[0], time_boundaries[-1]

    def time_x(value: float) -> float:
        return drawing.scale(value, time_low, time_high, plot_box[0], plot_box[2])

    if include_details and (selection_start != 0 or selection_end != len(times) - 1):
        selection_x0 = time_x(time_boundaries[selection_start])
        selection_x1 = time_x(time_boundaries[selection_end + 1])
        draw.rectangle(
            (selection_x0, plot_box[1], selection_x1, plot_box[3]),
            outline="#16a34a",
            width=2,
        )
    if include_details and active_index is not None:
        active_x0 = time_x(time_boundaries[active_index])
        active_x1 = time_x(time_boundaries[active_index + 1])
        draw.rectangle(
            (active_x0, plot_box[1], active_x1, plot_box[3]),
            outline="#7c3aed",
            width=1,
        )
        active_x = time_x(times[active_index])
        draw.line(
            (active_x, plot_box[1], active_x, plot_box[3]),
            fill="#7c3aed",
            width=1,
        )

    draw.line(
        (plot_box[0], plot_box[3], plot_box[2], plot_box[3]),
        fill="#64748b",
        width=2,
    )
    if time_low <= 0.0 <= time_high:
        zero_x = time_x(0.0)
        draw.line(
            (zero_x, plot_box[1], zero_x, plot_box[3]),
            fill="#94a3b8",
            width=1,
        )
    draw.line(
        (plot_box[2], plot_box[1], plot_box[2], plot_box[3]),
        fill="#2563eb",
        width=2,
    )
    if selected is not None:
        draw.line(
            (plot_box[0], plot_box[1], plot_box[0], plot_box[3]),
            fill="#dc2626",
            width=2,
        )

    legend_font = drawing.load_font(max(11, min(17, round((bottom - top) * 0.08))))
    legend_x = plot_box[0]
    curves: list[tuple[str, list[float], str, float]] = [
        ("all positions", totals, "#2563eb", max(max(totals), 1.0))
    ]
    if selected is not None:
        curves.append(
            ("selected cell", selected, "#dc2626", max(max(selected), 1.0))
        )
    for label, values, color, maximum in curves:
        points = [
            (
                round(time_x(times[index])),
                round(plot_box[3] - plot_height * value / maximum),
            )
            for index, value in enumerate(values)
        ]
        if len(points) == 1:
            x, y = points[0]
            draw.ellipse((x - 3, y - 3, x + 3, y + 3), fill=color)
        else:
            draw.line(points, fill=color, width=3)
        draw.line(
            (legend_x, top + 4, legend_x + 16, top + 4),
            fill=color,
            width=3,
        )
        draw.text(
            (legend_x + 20, top + 4),
            label,
            fill="#334155",
            font=legend_font,
            anchor="lm",
        )
        text_box = draw.textbbox((0, 0), label, font=legend_font)
        legend_x += 28 + text_box[2] - text_box[0]

    for index in drawing.tick_indices(len(time_boundaries), maximum=5):
        tick_x = time_x(time_boundaries[index])
        draw.line(
            (tick_x, plot_box[3], tick_x, plot_box[3] + 4),
            fill="#64748b",
            width=1,
        )
        draw.text(
            (tick_x, plot_box[3] + 5),
            f"{time_boundaries[index]:.4g}"
            + (f" {time_unit}" if include_details and time_unit and index == len(time_boundaries) - 1 else ""),
            fill="#475467",
            font=axis_font,
            anchor="ma",
        )
    if not include_details:
        draw.text(
            ((plot_box[0] + plot_box[2]) / 2.0, bottom),
            f"Time ({time_unit})" if time_unit else "Time",
            fill="#475467", font=axis_font, anchor="md",
        )
    blue_maximum = curves[0][3]
    draw.text(
        (plot_box[2] + 4, plot_box[1]),
        f"{blue_maximum:.3g} {value_unit}".rstrip(),
        fill="#2563eb",
        font=axis_font,
        anchor="la",
    )
    draw.text(
        (plot_box[2] + 4, plot_box[3]),
        "0",
        fill="#2563eb",
        font=axis_font,
        anchor="ld",
    )
    if selected is not None:
        red_maximum = curves[1][3]
        draw.text(
            (plot_box[0] - 4, plot_box[1]),
            f"{red_maximum:.3g} {value_unit}".rstrip(),
            fill="#dc2626",
            font=axis_font,
            anchor="ra",
        )
        draw.text(
            (plot_box[0] - 4, plot_box[3]),
            "0",
            fill="#dc2626",
            font=axis_font,
            anchor="rd",
        )


def draw_timeline(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    spec: PlotSpec,
    *,
    include_details: bool = True,
) -> None:
    frames = drawing.mapping_value(spec.data, "frames")
    totals = drawing.mapping_value(spec.data, "totals")
    if frames is None and totals is None:
        traces.draw_line(draw, box, spec, include_details=include_details)
        return
    if not isinstance(spec.data, Mapping):
        raise FigureExportValidationError(
            "timeline data with curves or frames must be a mapping"
        )

    left, top, right, bottom = box
    if totals is not None:
        curve_bottom = bottom if frames is None else top + round((bottom - top) * 0.42)
        draw_timeline_curves(
            draw, (left, top, right, curve_bottom), spec.data,
            include_details=include_details,
        )
        if frames is None:
            return
        top = curve_bottom + max(6, round((bottom - curve_bottom) * 0.04))

    frame_list = drawing.sequence(frames, label="timeline frames")
    if not frame_list:
        raise FigureExportValidationError("timeline frames must not be empty")
    frame_values = [
        value
        for frame in frame_list
        for row in drawing.scalar_matrix(drawing.matrix_payload(frame))
        for value in row
        if value is not None
    ]
    frame_options = dict(spec.options)
    frame_options.setdefault("vmin", 0.0)
    frame_options.setdefault("vmax", max(max(frame_values, default=0.0), 1.0))
    # A timeline is one categorical atlas, not hundreds of independent plots.
    # Per-frame axes/colorbars are both misleading and prohibitively expensive
    # for real 500-bin sessions.  Draw one shared quantitative legend below.
    frame_options["show_axes"] = False
    frame_options["show_colorbar"] = False
    shared_low, shared_high = drawing.bounds([frame_values], frame_options)
    palette = str(frame_options.get("palette", "viridis"))
    value_unit = str(frame_options.get("value_unit", ""))

    selection_start = _timeline_index(
        spec.data,
        "selection_start_index",
        default=0,
        count=len(frame_list),
    )
    selection_end = _timeline_index(
        spec.data,
        "selection_end_index",
        default=len(frame_list) - 1,
        count=len(frame_list),
    )
    if selection_end < selection_start:
        raise FigureExportValidationError(
            "timeline selection_end_index must not precede selection_start_index"
        )
    active_index = (
        _timeline_index(
            spec.data,
            "active_index",
            default=0,
            count=len(frame_list),
        )
        if "active_index" in spec.data
        else None
    )
    times_source = spec.data.get("times")
    frame_times: list[float] | None = None
    time_edges: list[float] | None = None
    if times_source is not None:
        parsed_times = [
            drawing.finite_float(value, label="timeline time")
            for value in drawing.sequence(times_source, label="timeline times")
        ]
        if len(parsed_times) == len(frame_list):
            frame_times = parsed_times
            time_edges = _timeline_edges(spec.data, frame_times)

    time_unit = str(
        spec.data.get("time_unit", spec.options.get("time_unit", "ms"))
    )
    unit_suffix = f" {time_unit}" if time_unit else ""
    rows, columns = automatic_grid(len(frame_list))
    atlas_bounds = ""
    if include_details:
        if time_edges is not None:
            atlas_bounds = (
                f"[{time_edges[0]:.4g}, {time_edges[-1]:.4g}){unit_suffix}"
            )
        elif frame_times is not None:
            atlas_bounds = (
                f"centers {frame_times[0]:.4g}..{frame_times[-1]:.4g}{unit_suffix}"
            )
        else:
            atlas_bounds = f"indices 0..{len(frame_list) - 1}"
    elif time_edges is not None and (bottom - top) / rows < 40:
        # Dense atlases have no room to date individual thumbnails.
        atlas_bounds = f"{time_edges[0]:.4g} to {time_edges[-1]:.4g}{unit_suffix}"
    if atlas_bounds:
        caption_font = drawing.load_font(max(11, min(17, round((bottom - top) * 0.025))))
        caption_height = max(14, int(getattr(caption_font, "size", 10)) + 4)
        draw.text(
            (left, top),
            atlas_bounds,
            fill="#475467",
            font=caption_font,
            anchor="la",
        )
        top += caption_height

    bar_width = drawing.colorbar_width(draw, shared_low, shared_high, value_unit)
    colorbar_space = max(bar_width + 10, round((right - left) * 0.1))
    grid_right = right - colorbar_space
    if grid_right <= left:
        raise FigureExportValidationError(
            "timeline panel is too small for its shared colorbar"
        )

    nominal_cell_width = (grid_right - left) / columns
    nominal_cell_height = (bottom - top) / rows
    gap = max(1, round(min(nominal_cell_width, nominal_cell_height) * 0.08))
    for index, frame in enumerate(frame_list):
        row, column = divmod(index, columns)
        frame_box = (
            left + round((grid_right - left) * column / columns) + gap,
            top + round((bottom - top) * row / rows) + gap,
            left + round((grid_right - left) * (column + 1) / columns) - gap,
            top + round((bottom - top) * (row + 1) / rows) - gap,
        )
        label_height = (
            max(9, round((frame_box[3] - frame_box[1]) * 0.16))
            if frame_times is not None and frame_box[3] - frame_box[1] >= 36
            else 0
        )
        map_box = (
            frame_box[0],
            frame_box[1],
            frame_box[2],
            frame_box[3] - label_height,
        )
        frame_spec = replace(spec, data=frame, options=frame_options)
        if drawing.boolean_option(spec.options, "polar", default=False):
            maps.draw_polar_map(draw, map_box, frame_spec, rgb=False)
        else:
            maps.draw_cartesian_map(draw, map_box, frame_spec, rgb=False)
        if label_height and frame_times is not None:
            label_font = drawing.load_font(max(7, label_height - 2))
            center_label = f"{frame_times[index]:.3g}{unit_suffix}"
            label = center_label
            if include_details and time_edges is not None:
                bounds_label = (
                    f"[{time_edges[index]:.3g}, "
                    f"{time_edges[index + 1]:.3g}){unit_suffix}"
                )
                bounds_box = draw.textbbox((0, 0), bounds_label, font=label_font)
                if bounds_box[2] - bounds_box[0] <= frame_box[2] - frame_box[0] - 2:
                    label = bounds_label
            draw.text(
                ((frame_box[0] + frame_box[2]) / 2.0, frame_box[3]),
                label,
                fill="#475467",
                font=label_font,
                anchor="mb",
            )
        if include_details and active_index == index:
            draw.rectangle(frame_box, outline="#7c3aed", width=3)
        elif (
            include_details
            and (selection_start != 0 or selection_end != len(frame_list) - 1)
            and selection_start <= index <= selection_end
        ):
            draw.rectangle(frame_box, outline="#16a34a", width=2)

    colorbar_left = min(right - bar_width, right - colorbar_space + max(10, round(colorbar_space * 0.18)))
    drawing.draw_scalar_colorbar(
        draw,
        (
            colorbar_left,
            top + 4,
            colorbar_left + 12,
            bottom - 4,
        ),
        shared_low,
        shared_high,
        palette,
        value_unit,
    )
