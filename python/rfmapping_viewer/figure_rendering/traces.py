"""Draw linear and polar head-direction tuning curves."""

from __future__ import annotations

import math
from typing import Any

from PIL import ImageDraw

from rfmapping_viewer.figure_models import FigureExportValidationError, PlotKind, PlotSpec
from . import drawing


def _xy_payload(data: Any, *, allow_missing: bool = False) -> tuple[list[float], list[float | None]]:
    values = drawing.mapping_value(data, "values", "rates", "y")
    angles = drawing.mapping_value(data, "angles_deg", "angles", "x", "times")
    if values is None:
        values = data
    y_values = [
        drawing.map_float(value) if allow_missing else drawing.finite_float(value, label="line value")
        for value in drawing.sequence(values, label="line values")
    ]
    if not y_values:
        raise FigureExportValidationError("line data must not be empty")
    if angles is None:
        x_values = [360.0 * index / len(y_values) for index in range(len(y_values))]
    else:
        x_values = [
            drawing.finite_float(value, label="line x value")
            for value in drawing.sequence(angles, label="line x values")
        ]
    if len(x_values) != len(y_values):
        raise FigureExportValidationError("line x and y data must have equal lengths")
    return x_values, y_values


def _draw_sampled_line(draw, points, color, *, close=False):
    # Only join neighbouring valid samples, including across the polar seam.
    segment = []
    for point in [*points, points[0] if close else None, None]:
        if point is not None:
            segment.append(point)
        elif segment:
            if len(segment) == 1:
                x, y = segment[0]
                draw.ellipse((x - 4, y - 4, x + 4, y + 4), fill=color)
            else:
                draw.line(segment, fill=color, width=4, joint="curve")
            segment = []


def draw_line(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    spec: PlotSpec,
    *,
    include_details: bool = True,
) -> None:
    x_values, y_values = _xy_payload(spec.data, allow_missing=spec.kind is PlotKind.HD_LINE)
    if spec.kind is PlotKind.HD_LINE:
        # HD and RF both increase clockwise; only wrap the display around zero.
        centered = sorted(
            ((((angle + 180.0) % 360.0) - 180.0, rate) for angle, rate in zip(x_values, y_values)),
            key=lambda sample: sample[0],
        )
        x_values, y_values = zip(*centered)
    left, top, right, bottom = box
    show_axes = drawing.boolean_option(spec.options, "show_axes", default=True)
    span = min(right - left, bottom - top)
    plot_box = (
        left + (max(46, round(span * 0.13)) if show_axes else 8),
        top + (22 if show_axes else 12),
        right - 12,
        bottom - (max(38, round(span * 0.12)) if show_axes else 8),
    )
    x_low, x_high = (
        (-180.0, 180.0)
        if spec.kind is PlotKind.HD_LINE
        else (min(x_values), max(x_values))
    )
    finite = [value for value in y_values if value is not None]
    if not finite:
        drawing.draw_unavailable(draw, box, "No sampled HD directions")
        return
    y_low, y_high = min(finite), max(finite)
    draw.line(
        (plot_box[0], plot_box[3], plot_box[2], plot_box[3]),
        fill="#64748b",
        width=2,
    )
    draw.line(
        (plot_box[0], plot_box[1], plot_box[0], plot_box[3]),
        fill="#64748b",
        width=2,
    )
    points = [
        (
            round(drawing.scale(x, x_low, x_high, plot_box[0], plot_box[2])),
            round(drawing.scale(y, y_low, y_high, plot_box[3], plot_box[1])),
        ) if y is not None else None
        for x, y in zip(x_values, y_values)
    ]
    _draw_sampled_line(draw, points, str(spec.options.get("color", "#2563eb")))
    if show_axes:
        axis_font = drawing.load_font(max(11, min(17, round(span * 0.032))))
        axis_color = "#475467"
        x_unit = str(
            spec.options.get(
                "x_unit",
                "deg" if spec.kind is PlotKind.HD_LINE else "",
            )
        )
        y_unit = str(
            spec.options.get(
                "y_unit",
                "Hz" if spec.kind is PlotKind.HD_LINE else "",
            )
        )
        if include_details:
            x_name, y_name = "x", "y"
        elif spec.kind is PlotKind.HD_LINE:
            x_name, y_name = "Head direction", "Firing rate"
        else:
            x_name, y_name = "Time", "Response"
        for tick_index in range(5):
            fraction = tick_index / 4.0
            x_value = x_low + (x_high - x_low) * fraction
            x_label = x_value % 360.0 if spec.kind is PlotKind.HD_LINE else x_value
            pixel_x = plot_box[0] + (plot_box[2] - plot_box[0]) * fraction
            draw.line(
                (pixel_x, plot_box[3], pixel_x, plot_box[3] + 4),
                fill=axis_color,
                width=1,
            )
            drawing.draw_text_inside(
                draw,
                box,
                (pixel_x, plot_box[3] + 6),
                f"{x_label:.4g}",
                fill=axis_color,
                font=axis_font,
                anchor="ma",
            )
            y_value = y_low + (y_high - y_low) * fraction
            pixel_y = plot_box[3] - (plot_box[3] - plot_box[1]) * fraction
            draw.line(
                (plot_box[0] - 4, pixel_y, plot_box[0], pixel_y),
                fill=axis_color,
                width=1,
            )
            drawing.draw_text_inside(
                draw,
                box,
                (plot_box[0] - 6, pixel_y),
                f"{y_value:.4g}",
                fill=axis_color,
                font=axis_font,
                anchor="rm",
            )
        drawing.draw_text_inside(
            draw,
            box,
            ((plot_box[0] + plot_box[2]) / 2.0, bottom - 2),
            f"{x_name} ({x_unit})" if x_unit else x_name,
            fill=axis_color,
            font=axis_font,
            anchor="md",
        )
        drawing.draw_text_inside(
            draw,
            box,
            (plot_box[0], top + 2),
            f"{y_name} ({y_unit})" if y_unit else y_name,
            fill=axis_color,
            font=axis_font,
            anchor="la",
        )


def draw_polar_line(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    spec: PlotSpec,
    *,
    include_details: bool = True,
) -> None:
    angles, values = _xy_payload(spec.data, allow_missing=True)
    finite = [value for value in values if value is not None]
    if not finite:
        drawing.draw_unavailable(draw, box, "No sampled HD directions")
        return
    left, top, right, bottom = box
    show_axes = drawing.boolean_option(spec.options, "show_axes", default=True)
    plot_bottom = bottom - 24 if show_axes and not include_details else bottom
    radius = min(right - left, plot_bottom - top) * (0.37 if show_axes else 0.43)
    center_x = (left + right) / 2.0
    center_y = (top + plot_bottom) / 2.0
    maximum = max(max(finite), 0.0)
    minimum = min(min(finite), 0.0)
    clockwise = drawing.boolean_option(spec.options, "clockwise", default=True)
    draw.ellipse(
        (
            round(center_x - radius),
            round(center_y - radius),
            round(center_x + radius),
            round(center_y + radius),
        ),
        outline="#94a3b8",
        width=2,
    )
    if show_axes and not include_details and maximum > minimum:
        half_radius = radius / 2
        draw.ellipse(
            (center_x - half_radius, center_y - half_radius, center_x + half_radius, center_y + half_radius),
            outline="#d5dce3", width=1,
        )
    for angle in (0, 90, 180, 270):
        theta = math.radians((angle if clockwise else -angle) - 90.0)
        draw.line(
            (
                round(center_x),
                round(center_y),
                round(center_x + radius * math.cos(theta)),
                round(center_y + radius * math.sin(theta)),
            ),
            fill="#e2e8f0",
            width=1,
        )
    points: list[tuple[int, int] | None] = []
    for angle, value in zip(angles, values):
        if value is None:
            points.append(None)
            continue
        normalized = 0.0 if maximum <= minimum else (value - minimum) / (maximum - minimum)
        theta_degrees = (angle if clockwise else -angle) - 90.0
        theta = math.radians(theta_degrees)
        points.append(
            (
                round(center_x + radius * normalized * math.cos(theta)),
                round(center_y + radius * normalized * math.sin(theta)),
            )
        )
    _draw_sampled_line(draw, points, str(spec.options.get("color", "#2563eb")), close=len(points) > 1)
    if show_axes:
        axis_font = drawing.load_font(max(11, min(17, round(radius * 0.09))))
        axis_color = "#475467"
        label_radius = radius + max(12, radius * 0.12)
        for cardinal in (0, 90, 180, 270):
            theta = math.radians((cardinal if clockwise else -cardinal) - 90.0)
            drawing.draw_text_inside(
                draw,
                box,
                (
                    center_x + label_radius * math.cos(theta),
                    center_y + label_radius * math.sin(theta),
                ),
                f"{cardinal}°",
                fill=axis_color,
                font=axis_font,
            )
        y_unit = str(spec.options.get("y_unit", "Hz"))
        suffix = f" {y_unit}" if y_unit else ""
        if not include_details:
            drawing.draw_text_inside(
                draw, box, (center_x, center_y + label_radius + axis_font.size / 2 + 7),
                f"Radius {minimum:.4g}–{maximum:.4g}{suffix}",
                fill=axis_color, font=axis_font, anchor="ma",
            )
            return
        drawing.draw_text_inside(
            draw,
            box,
            (center_x + 4, center_y + 4),
            f"{minimum:.4g}{suffix}",
            fill=axis_color,
            font=axis_font,
            anchor="la",
        )
        drawing.draw_text_inside(
            draw,
            box,
            (center_x + radius, center_y - 5),
            f"{maximum:.4g}{suffix}",
            fill=axis_color,
            font=axis_font,
            anchor="rd",
        )
