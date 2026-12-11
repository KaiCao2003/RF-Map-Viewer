"""Render Cartesian and polar scalar or RGB maps from prepared plot data."""

from __future__ import annotations

import math

from PIL import ImageDraw

from rfmapping_viewer.spatial_geometry import centered_edges, edges_from_centers
from rfmapping_viewer.figure_models import FigureExportValidationError, PlotKind, PlotSpec
from . import drawing


def draw_cartesian_map(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    spec: PlotSpec,
    *,
    rgb: bool,
    include_details: bool = True,
) -> None:
    matrix = drawing.matrix_payload(spec.data)
    rows, columns = len(matrix), len(matrix[0])
    left, top, right, bottom = box
    show_axes = drawing.boolean_option(spec.options, "show_axes", default=True)
    show_colorbar = drawing.boolean_option(
        spec.options, "show_colorbar", default=not rgb
    )
    if rgb and show_colorbar:
        raise FigureExportValidationError(
            "RGB maps do not have one scalar colorbar"
        )
    hatch_missing = rgb and drawing.boolean_option(spec.options, "hatch_missing", default=False)
    missing_color = drawing.color(
        spec.options.get("missing_color", "#edf0f3"), label="missing_color"
    )
    low = high = 0.0
    palette = "viridis"
    if rgb:
        byte_channels = drawing.boolean_option(spec.options, "rgb_bytes", default=False)
        colors = [
            [missing_color if value is None else drawing.rgb(value, byte_channels=byte_channels) for value in row]
            for row in matrix
        ]
    else:
        scalar = drawing.scalar_matrix(matrix)
        low, high = drawing.bounds(scalar, spec.options)
        palette = str(
            spec.options.get(
                "palette",
                "inferno" if spec.kind is PlotKind.DELAY_CARTESIAN else "viridis",
            )
        )
        colors = [
            [
                missing_color if value is None else drawing.palette_color(value, low, high, palette)
                for value in row
            ]
            for row in scalar
        ]
    axis_left = max(42, round((right - left) * 0.11)) if show_axes else 0
    axis_bottom = max(34, round((bottom - top) * 0.13)) if show_axes else 0
    value_unit = str(spec.options.get("value_unit", ""))
    bar_font_size = 17 if include_details else drawing.presentation_axis_size(right - left - axis_left)
    bar_width = (
        drawing.colorbar_width(draw, low, high, value_unit, font_size=bar_font_size)
        if show_colorbar else 0
    )
    colorbar_space = max(bar_width + 16, round((right - left) * 0.18)) if show_colorbar else 0
    axis_right = 0
    if show_axes:
        x_values = drawing.axis_values(spec, "x", columns)
        y_values = drawing.axis_values(spec, "y", rows)
        if not include_details:
            font = drawing.load_font(bar_font_size)
            y_width = max(draw.textlength(f"{value:.4g}", font=font) for value in y_values)
            axis_left = max(axis_left, math.ceil(y_width) + 8)
            axis_bottom = max(axis_bottom, 2 * bar_font_size + 12)
            if not show_colorbar:
                x_width = max(draw.textlength(f"{value:.4g}", font=font) for value in x_values)
                axis_right = math.ceil(x_width / 2) + 2
    axis_top = 32 if show_axes and not include_details else 8
    available = (
        left + axis_left,
        top + (axis_top if show_axes or show_colorbar else 0),
        right - colorbar_space - axis_right,
        bottom - axis_bottom,
    )
    if available[2] - available[0] < columns or available[3] - available[1] < rows:
        raise FigureExportValidationError(
            "plot panel is too small for map axes and colorbar"
        )
    # Multi-row RF coordinates preserve square cells.  A singleton y axis has
    # no physical height increment, so match the live viewer's legacy 30:7
    # visual footprint instead of exporting an unreadable 120:1 strip.
    if rows == 1:
        target_aspect = drawing.SINGLETON_Y_REFERENCE_COLUMNS / drawing.SINGLETON_Y_REFERENCE_ROWS
        grid_width = min(
            available[2] - available[0],
            (available[3] - available[1]) * target_aspect,
        )
        grid_height = grid_width / target_aspect
        cell_width = grid_width / columns
        cell_height = grid_height
    else:
        cell_width = min(
            (available[2] - available[0]) / columns,
            (available[3] - available[1]) / rows,
        )
        cell_height = cell_width
        grid_width = cell_width * columns
        grid_height = cell_height * rows
    grid_left = (available[0] + available[2] - grid_width) / 2.0
    grid_top = (available[1] + available[3] - grid_height) / 2.0
    for y_index, row in enumerate(colors):
        y0 = round(grid_top + cell_height * y_index)
        y1 = round(grid_top + cell_height * (y_index + 1))
        for x_index, color in enumerate(row):
            x0 = round(grid_left + cell_width * x_index)
            x1 = round(grid_left + cell_width * (x_index + 1))
            draw.rectangle((x0, y0, x1, y1), fill=color)
            if hatch_missing and matrix[y_index][x_index] is None:
                drawing.draw_missing_hatch(draw, (x0, y0, x1, y1))
    draw.rectangle(
        (
            round(grid_left),
            round(grid_top),
            round(grid_left + grid_width),
            round(grid_top + grid_height),
        ),
        outline="#334155",
        width=2,
    )
    grid_box = (
        grid_left,
        grid_top,
        grid_left + grid_width,
        grid_top + grid_height,
    )
    if show_axes:
        drawing.draw_cartesian_axes(
            draw,
            grid_box,
            x_values,
            y_values,
            x_unit=str(spec.options.get("x_unit", "")),
            y_unit=str(spec.options.get("y_unit", "")),
            x_label="x" if include_details else str(spec.options.get("x_label", "Stimulus X")),
            y_label="y" if include_details else str(spec.options.get("y_label", "Stimulus Y")),
            presentation=not include_details,
        )
    if show_colorbar:
        colorbar_left = min(right - bar_width, round(grid_left + grid_width + 16))
        drawing.draw_scalar_colorbar(
            draw,
            (
                colorbar_left,
                round(grid_top),
                colorbar_left + 12,
                round(grid_top + grid_height),
            ),
            low,
            high,
            palette,
            value_unit,
            font_size=None if include_details else drawing.presentation_axis_size(grid_width),
        )


def draw_polar_map(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    spec: PlotSpec,
    *,
    rgb: bool,
) -> None:
    matrix = drawing.matrix_payload(spec.data)
    ring_order = str(spec.options.get("ring_order", "inner_to_outer"))
    if ring_order not in {"inner_to_outer", "outer_to_inner"}:
        raise FigureExportValidationError(
            "ring_order must be 'inner_to_outer' or 'outer_to_inner'"
        )
    if "reverse_rings" in spec.options:
        if not isinstance(spec.options["reverse_rings"], bool):
            raise FigureExportValidationError("reverse_rings must be a boolean")
        reverse_rings = spec.options["reverse_rings"]
    else:
        reverse_rings = ring_order == "outer_to_inner"
    if reverse_rings:
        matrix = list(reversed(matrix))
    rows, columns = len(matrix), len(matrix[0])
    show_axes = drawing.boolean_option(spec.options, "show_axes", default=True)
    show_colorbar = drawing.boolean_option(
        spec.options, "show_colorbar", default=not rgb
    )
    if rgb and show_colorbar:
        raise FigureExportValidationError(
            "RGB maps do not have one scalar colorbar"
        )
    hatch_missing = rgb and drawing.boolean_option(spec.options, "hatch_missing", default=False)
    missing_color = drawing.color(
        spec.options.get("missing_color", "#edf0f3"), label="missing_color"
    )
    low = high = 0.0
    palette = "viridis"
    if rgb:
        byte_channels = drawing.boolean_option(spec.options, "rgb_bytes", default=False)
        colors = [
            [missing_color if value is None else drawing.rgb(value, byte_channels=byte_channels) for value in row]
            for row in matrix
        ]
    else:
        scalar = drawing.scalar_matrix(matrix)
        low, high = drawing.bounds(scalar, spec.options)
        palette = str(
            spec.options.get(
                "palette",
                "inferno" if spec.kind is PlotKind.DELAY_POLAR else "viridis",
            )
        )
        colors = [
            [
                missing_color if value is None else drawing.palette_color(value, low, high, palette)
                for value in row
            ]
            for row in scalar
        ]

    left, top, right, bottom = box
    axis_padding = max(30, round(min(right - left, bottom - top) * 0.09)) if show_axes else 0
    value_unit = str(spec.options.get("value_unit", ""))
    bar_width = drawing.colorbar_width(draw, low, high, value_unit) if show_colorbar else 0
    colorbar_space = max(bar_width + 12, round((right - left) * 0.18)) if show_colorbar else 0
    map_bounds = (
        left + axis_padding,
        top + axis_padding,
        right - colorbar_space - axis_padding,
        bottom - axis_padding,
    )
    if map_bounds[2] - map_bounds[0] < 4 or map_bounds[3] - map_bounds[1] < 4:
        raise FigureExportValidationError(
            "plot panel is too small for polar axes and colorbar"
        )
    diameter = max(2, min(map_bounds[2] - map_bounds[0], map_bounds[3] - map_bounds[1]))
    center_x = (map_bounds[0] + map_bounds[2]) / 2.0
    center_y = (map_bounds[1] + map_bounds[3]) / 2.0
    outer_radius = diameter / 2.0
    inner_blank_rows = drawing.finite_float(
        spec.options.get("inner_blank_rows", 0.0), label="inner_blank_rows"
    )
    if inner_blank_rows < 0.0:
        raise FigureExportValidationError("inner_blank_rows must be non-negative")
    ring_span = float(drawing.SINGLETON_Y_REFERENCE_ROWS if rows == 1 else 1)
    radial_units = inner_blank_rows + rows * ring_span
    clockwise = drawing.boolean_option(spec.options, "clockwise", default=True)
    total_degrees = drawing.finite_float(
        spec.options.get("total_degrees", 360.0), label="total_degrees"
    )
    if total_degrees <= 0.0 or total_degrees > 360.0:
        raise FigureExportValidationError("total_degrees must be greater than 0 and at most 360")
    explicit_edges = spec.options.get("angular_edges_deg")
    if explicit_edges is not None:
        edges = tuple(drawing.finite_float(v, label="polar angle edge") for v in explicit_edges)
    elif spec.options.get("x_unit") in {"°", "deg", "degrees"} and (
        any(key in spec.options for key in ("x_values", "x_positions", "x_coordinates"))
        or drawing.mapping_value(spec.data, "x_values", "x_positions", "x_coordinates") is not None
    ):
        edges = edges_from_centers(drawing.axis_values(spec, "x", columns), total_degrees)
    else:
        edges = centered_edges(columns, total_degrees)
    if (len(edges) != columns + 1 or abs(edges[-1] - edges[0]) > 360 + 1e-8
        or not (all(b > a for a, b in zip(edges, edges[1:]))
                or all(b < a for a, b in zip(edges, edges[1:])))):
        raise FigureExportValidationError("polar angle edges must bound each column monotonically within one turn")
    screen_edges = tuple(-90 + (value if clockwise else -value) for value in edges)
    arc_start, arc_end = sorted((screen_edges[0], screen_edges[-1]))
    total_degrees = arc_end - arc_start
    # Draw outer rings first; smaller rings overwrite their interior and leave
    # true annular wedges without requiring masking or numpy.
    for ring_index in reversed(range(rows)):
        radius = (
            outer_radius
            * (inner_blank_rows + (ring_index + 1) * ring_span)
            / radial_units
        )
        ring_box = (
            round(center_x - radius),
            round(center_y - radius),
            round(center_x + radius),
            round(center_y + radius),
        )
        for angle_index, color in enumerate(colors[ring_index]):
            start, end = sorted(screen_edges[angle_index:angle_index + 2])
            draw.pieslice(ring_box, start=start, end=end, fill=color)
            if hatch_missing and matrix[ring_index][angle_index] is None:
                drawing.draw_missing_hatch(draw, ring_box, arc=(start, end))
    if inner_blank_rows > 0.0:
        inner_radius = outer_radius * inner_blank_rows / radial_units
        inner_color = drawing.color(
            spec.options.get("inner_color", "#ffffff"), label="inner_color"
        )
        draw.ellipse(
            (
                round(center_x - inner_radius),
                round(center_y - inner_radius),
                round(center_x + inner_radius),
                round(center_y + inner_radius),
            ),
            fill=inner_color,
            outline="#e2e8f0",
            width=1,
        )
    outline_box = (
        round(center_x - outer_radius),
        round(center_y - outer_radius),
        round(center_x + outer_radius),
        round(center_y + outer_radius),
    )
    if math.isclose(total_degrees, 360.0):
        draw.ellipse(outline_box, outline="#334155", width=2)
    else:
        outline_start, outline_end = arc_start, arc_end
        draw.arc(
            outline_box,
            start=outline_start,
            end=outline_end,
            fill="#334155",
            width=2,
        )
        for angle in (outline_start, outline_end):
            theta = math.radians(angle)
            draw.line(
                (
                    round(center_x),
                    round(center_y),
                    round(center_x + outer_radius * math.cos(theta)),
                    round(center_y + outer_radius * math.sin(theta)),
                ),
                fill="#334155",
                width=2,
            )
    if show_colorbar:
        bar_left = right - max(bar_width, round((right - left) * 0.15))
        bar_height = max(20, round(diameter * 0.72))
        bar_top = round(center_y - bar_height / 2.0)
        drawing.draw_scalar_colorbar(
            draw,
            (bar_left, bar_top, bar_left + 12, bar_top + bar_height),
            low,
            high,
            palette,
            str(spec.options.get("value_unit", "")),
        )
    if show_axes:
        axis_font = drawing.load_font(max(11, min(17, round(diameter * 0.035))))
        axis_color = "#475467"
        x_values = drawing.axis_values(spec, "x", columns)
        y_values = drawing.axis_values(spec, "y", rows)
        if reverse_rings:
            y_values = list(reversed(y_values))
        x_unit = str(spec.options.get("x_unit", ""))
        y_unit = str(spec.options.get("y_unit", ""))
        x_suffix = f" {x_unit}" if x_unit else ""
        y_suffix = f" {y_unit}" if y_unit else ""
        for angle_index in sorted({0, columns // 2, columns - 1}):
            angle = (screen_edges[angle_index] + screen_edges[angle_index + 1]) / 2
            theta = math.radians(angle)
            label_radius = outer_radius + max(10, axis_padding * 0.42)
            drawing.draw_text_inside(
                draw,
                box,
                (
                    center_x + label_radius * math.cos(theta),
                    center_y + label_radius * math.sin(theta),
                ),
                f"{x_values[angle_index]:.4g}{x_suffix}",
                fill=axis_color,
                font=axis_font,
            )
        radial_angle = 0.0
        radial_theta = math.radians(radial_angle)
        for ring_index in sorted({0, rows - 1}):
            radius = (
                outer_radius
                * (inner_blank_rows + (ring_index + 0.5) * ring_span)
                / radial_units
            )
            point_x = center_x + radius * math.cos(radial_theta)
            point_y = center_y + radius * math.sin(radial_theta)
            draw.line(
                (point_x, point_y - 3, point_x, point_y + 3),
                fill=axis_color,
                width=1,
            )
            drawing.draw_text_inside(
                draw,
                box,
                (point_x, point_y - 7),
                f"{y_values[ring_index]:.4g}{y_suffix}",
                fill=axis_color,
                font=axis_font,
                anchor="ms",
            )
