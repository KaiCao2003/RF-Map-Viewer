"""Draw probe channels, unit positions and the physical scale bar."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from PIL import ImageDraw

from rfmapping_viewer.figure_models import FigureExportValidationError, PlotSpec
from . import drawing


def _point_payload(
    data: Any,
    *,
    allow_empty: bool = False,
) -> list[tuple[float, float, str, str]]:
    source = drawing.mapping_value(data, "points", "sites", "values")
    if source is None:
        source = data
    points: list[tuple[float, float, str, str]] = []
    for index, point in enumerate(drawing.sequence(source, label="probe points")):
        if isinstance(point, Mapping):
            x = drawing.finite_float(point.get("x"), label="probe x")
            y = drawing.finite_float(point.get("y"), label="probe y")
            label = str(point.get("label", point.get("unit_id", "")))
            color = str(point.get("color", "#2563eb"))
        else:
            fields = drawing.sequence(point, label="probe point")
            if len(fields) < 2:
                raise FigureExportValidationError(
                    "probe points need at least x and y coordinates"
                )
            x = drawing.finite_float(fields[0], label="probe x")
            y = drawing.finite_float(fields[1], label="probe y")
            label = str(fields[2]) if len(fields) > 2 else ""
            color = str(fields[3]) if len(fields) > 3 else "#2563eb"
        points.append((x, y, label, color))
    if not points and not allow_empty:
        raise FigureExportValidationError("probe points must not be empty")
    return points


def draw_probe_layout(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    spec: PlotSpec,
    *,
    include_details: bool = True,
) -> None:
    missing_position = (
        isinstance(spec.data, Mapping)
        and spec.data.get("missingPosition") is True
    )
    points = _point_payload(spec.data, allow_empty=missing_position)
    left, top, right, bottom = box
    show_axes = drawing.boolean_option(spec.options, "show_axes", default=True)
    show_scale_bar = drawing.boolean_option(
        spec.options, "show_scale_bar", default=True
    )
    unit = str(spec.options.get("coordinate_unit", "µm"))
    left_margin = max(46, round((right - left) * 0.12)) if show_axes else 12
    bottom_margin = max(38, round((bottom - top) * 0.14)) if show_axes else 12
    plot_box = (
        left + left_margin,
        top + 16,
        right - 20,
        bottom - bottom_margin,
    )
    x_values = [point[0] for point in points] or [-1.0, 1.0]
    y_values = [point[1] for point in points] or [0.0, 1.0]
    x_low, x_high = min(x_values), max(x_values)
    y_low, y_high = min(y_values), max(y_values)
    physical_span = max(x_high - x_low, y_high - y_low, 1.0)
    physical_padding = physical_span * 0.08
    display_x_low, display_x_high = x_low - physical_padding, x_high + physical_padding
    display_y_low, display_y_high = y_low - physical_padding, y_high + physical_padding
    pixels_per_unit = min(
        (plot_box[2] - plot_box[0]) / (display_x_high - display_x_low),
        (plot_box[3] - plot_box[1]) / (display_y_high - display_y_low),
    )
    rendered_width = (display_x_high - display_x_low) * pixels_per_unit
    rendered_height = (display_y_high - display_y_low) * pixels_per_unit
    origin_x = (plot_box[0] + plot_box[2] - rendered_width) / 2.0
    origin_y = (plot_box[1] + plot_box[3] - rendered_height) / 2.0

    def point_x(value: float) -> float:
        return origin_x + (value - display_x_low) * pixels_per_unit

    def point_y(value: float) -> float:
        return origin_y + (display_y_high - value) * pixels_per_unit

    label_font = drawing.load_font(max(11, min(17, round((bottom - top) * 0.035))))
    for x, y, label, color in points:
        pixel_x = round(point_x(x))
        pixel_y = round(point_y(y))
        point_radius = max(4, round(min(right - left, bottom - top) * 0.015))
        draw.ellipse(
            (
                pixel_x - point_radius,
                pixel_y - point_radius,
                pixel_x + point_radius,
                pixel_y + point_radius,
            ),
            fill=color,
            outline="white",
            width=1,
        )
        if include_details and label:
            draw.text(
                (pixel_x + point_radius + 3, pixel_y),
                label,
                fill="#0f172a",
                font=label_font,
                anchor="lm",
            )
    if missing_position:
        annotation_font = drawing.load_font(
            max(18, round((bottom - top) * 0.09)), bold=True
        )
        draw.text(
            ((left + right) / 2.0, (top + bottom) / 2.0),
            "NaN" if include_details else "No position",
            fill="#b42318" if include_details else "#475467",
            font=annotation_font if include_details else label_font,
            stroke_width=3,
            stroke_fill="#ffffff",
            anchor="mm",
        )
    axis_box = (
        round(origin_x),
        round(origin_y),
        round(origin_x + rendered_width),
        round(origin_y + rendered_height),
    )
    if show_axes:
        draw.rectangle(axis_box, outline="#64748b", width=1)
        axis_font = drawing.load_font(max(11, min(17, round((bottom - top) * 0.03))))
        suffix = f" {unit}" if unit else ""
        draw.text(
            (axis_box[0], axis_box[3] + 5),
            f"{display_x_low:.4g}",
            fill="#475467",
            font=axis_font,
            anchor="la",
        )
        draw.text(
            (axis_box[2], axis_box[3] + 5),
            f"{display_x_high:.4g}",
            fill="#475467",
            font=axis_font,
            anchor="ra",
        )
        draw.text(
            ((axis_box[0] + axis_box[2]) / 2.0, bottom),
            f"x ({unit})" if unit else "x",
            fill="#475467",
            font=axis_font,
            anchor="md",
        )
        draw.text(
            (axis_box[0] - 5, axis_box[1]),
            f"{display_y_high:.4g}{suffix}",
            fill="#475467",
            font=axis_font,
            anchor="ra",
        )
        draw.text(
            (axis_box[0] - 5, axis_box[3]),
            f"{display_y_low:.4g}{suffix}",
            fill="#475467",
            font=axis_font,
            anchor="rd",
        )
    if show_scale_bar:
        target = physical_span / 5.0
        magnitude = 10.0 ** math.floor(math.log10(target))
        scale_length = max(
            candidate * magnitude
            for candidate in (1.0, 2.0, 5.0, 10.0)
            if candidate * magnitude <= target
        )
        bar_pixels = max(1, round(scale_length * pixels_per_unit))
        bar_x1 = axis_box[2] - 8
        bar_x0 = bar_x1 - bar_pixels
        bar_y = axis_box[1] + 12
        draw.line((bar_x0, bar_y, bar_x1, bar_y), fill="#0f172a", width=3)
        draw.line((bar_x0, bar_y - 3, bar_x0, bar_y + 3), fill="#0f172a", width=1)
        draw.line((bar_x1, bar_y - 3, bar_x1, bar_y + 3), fill="#0f172a", width=1)
        draw.text(
            ((bar_x0 + bar_x1) / 2.0, bar_y + 4),
            f"{scale_length:g} {unit}".rstrip(),
            fill="#0f172a",
            font=label_font,
            anchor="ma",
        )
