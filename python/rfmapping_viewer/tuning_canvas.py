"""Canvas renderers for the current head-direction curve."""

import math
from collections.abc import Sequence

from rfmapping_viewer.companions import center_tuning_curve_on_zero, head_direction_unit_vector, tuning_rate_peak

def draw_tuning_line(
    canvas,
    angles_deg: Sequence[float],
    rates: Sequence[float],
    cluster_id: int,
    scale_high: float | None = None,
) -> None:
    width = max(canvas.winfo_width(), 280)
    height = max(canvas.winfo_height(), 220)
    left, right, top, bottom = 54.0, width - 16.0, 18.0, height - 44.0
    plot_width = max(1.0, right - left)
    plot_height = max(1.0, bottom - top)
    current_high = tuning_rate_peak(rates)
    high = max(
        current_high,
        float(scale_high) if scale_high is not None else current_high,
    )
    denominator = high if high > 1e-12 else 1.0
    centered_angles, centered_rates = center_tuning_curve_on_zero(
        angles_deg,
        rates,
    )
    canvas.create_line(left, top, left, bottom, right, bottom, fill="#98a2b3")
    for angle, label in zip(
        (-180, -90, 0, 90, 180),
        ("180", "270", "0", "90", "180"),
    ):
        x = left + plot_width * (angle + 180.0) / 360.0
        canvas.create_line(x, bottom, x, bottom + 4, fill="#98a2b3")
        canvas.create_text(x, bottom + 16, text=label, fill="#667085", font=("TkDefaultFont", 10))
    tick_fractions = (0.0, 0.5, 1.0) if high > 1e-12 else (0.0,)
    for fraction in tick_fractions:
        y = bottom - plot_height * fraction
        if fraction:
            canvas.create_line(left, y, right, y, fill="#eaecf0", dash=(3, 3))
        canvas.create_text(
            left - 7,
            y,
            anchor="e",
            text=f"{high * fraction:.3g}",
            fill="#667085",
            font=("TkDefaultFont", 10),
        )
    segments: list[list[float]] = []
    points: list[float] = []
    for angle, rate in zip(centered_angles, centered_rates):
        if not math.isfinite(float(rate)):
            if points:
                segments.append(points)
                points = []
            continue
        normalized = max(0.0, float(rate)) / denominator
        points.extend(
            (
                left + plot_width * (float(angle) + 180.0) / 360.0,
                bottom - plot_height * normalized,
            )
        )
    if points:
        segments.append(points)
    for points in segments:
        if len(points) >= 4:
            canvas.create_line(*points, fill="#1570ef", width=2, joinstyle="round")
        elif len(points) == 2:
            x, y = points
            canvas.create_oval(
                x - 3,
                y - 3,
                x + 3,
                y + 3,
                fill="#1570ef",
                outline="",
            )
    canvas.create_text(
        (left + right) / 2,
        height - 10,
        text="Head direction (deg)",
        fill="#475467",
        font=("TkDefaultFont", 10),
    )
    canvas.create_text(
        12,
        (top + bottom) / 2,
        text="Hz",
        angle=90,
        fill="#475467",
        font=("TkDefaultFont", 10),
    )

def draw_tuning_polar(
    canvas,
    angles_deg: Sequence[float],
    rates: Sequence[float],
    cluster_id: int,
    scale_high: float | None = None,
) -> None:
    width = max(canvas.winfo_width(), 280)
    height = max(canvas.winfo_height(), 220)
    center_x = width / 2.0
    center_y = height / 2.0 + 8.0
    radius = max(30.0, min(width, height) / 2.0 - 40.0)
    current_high = tuning_rate_peak(rates)
    radial_high = max(
        current_high,
        float(scale_high) if scale_high is not None else current_high,
    )
    denominator = radial_high if radial_high > 1e-12 else 1.0
    canvas.create_oval(
        center_x - radius,
        center_y - radius,
        center_x + radius,
        center_y + radius,
        outline="#c7c9ce",
    )
    for angle, label in ((0, "0°"), (90, "90°"), (180, "180°"), (270, "270°")):
        vector_x, vector_y = head_direction_unit_vector(angle)
        canvas.create_line(
            center_x,
            center_y,
            center_x + vector_x * radius,
            center_y + vector_y * radius,
            fill="#eaecf0",
        )
        canvas.create_text(
            center_x + vector_x * (radius + 15),
            center_y + vector_y * (radius + 15),
            text=label,
            fill="#667085",
            font=("TkDefaultFont", 10),
        )

    # A single labelled radial axis states the scale without implying
    # that decorative rings are measured contours.
    scale_x, scale_y = head_direction_unit_vector(315.0)
    normal_x, normal_y = -scale_y, scale_x
    canvas.create_line(
        center_x,
        center_y,
        center_x + scale_x * radius,
        center_y + scale_y * radius,
        fill="#d2d3d7",
    )
    tick_fractions = (0.0, 0.5, 1.0) if radial_high > 1e-12 else (0.0,)
    for fraction in tick_fractions:
        tick_x = center_x + scale_x * radius * fraction
        tick_y = center_y + scale_y * radius * fraction
        canvas.create_line(
            tick_x - normal_x * 3,
            tick_y - normal_y * 3,
            tick_x + normal_x * 3,
            tick_y + normal_y * 3,
            fill="#8e8e93",
        )
        canvas.create_text(
            tick_x + normal_x * 8,
            tick_y + normal_y * 8,
            anchor="w",
            text=f"{radial_high * fraction:.3g} Hz",
            fill="#6e6e73",
            font=("TkDefaultFont", 10),
        )
    points: list[tuple[float, float] | None] = []
    for angle, rate in zip(angles_deg, rates):
        if not math.isfinite(float(rate)):
            points.append(None)
            continue
        vector_x, vector_y = head_direction_unit_vector(angle)
        scaled = radius * max(0.0, float(rate)) / denominator
        points.append((center_x + vector_x * scaled, center_y + vector_y * scaled))
    finite_points = [point for point in points if point is not None]
    if radial_high <= 1e-12 and finite_points:
        canvas.create_oval(
            center_x - 3,
            center_y - 3,
            center_x + 3,
            center_y + 3,
            fill="#1570ef",
            outline="",
        )
    elif len(finite_points) >= 3 and len(finite_points) == len(points):
        flattened = [coordinate for point in finite_points for coordinate in point]
        canvas.create_line(
            *flattened,
            *finite_points[0],
            fill="#1570ef",
            width=2,
            joinstyle="round",
        )
    elif len(finite_points) <= 2:
        for x, y in finite_points:
            canvas.create_oval(
                x - 3,
                y - 3,
                x + 3,
                y + 3,
                fill="#1570ef",
                outline="",
            )
    else:
        segments: list[list[tuple[float, float]]] = []
        segment: list[tuple[float, float]] = []
        for point in points:
            if point is None:
                if segment:
                    segments.append(segment)
                    segment = []
            else:
                segment.append(point)
        if segment:
            segments.append(segment)
        if points[0] is not None and points[-1] is not None and len(segments) > 1:
            segments[0] = segments[-1] + segments[0]
            segments.pop()
        for segment in segments:
            flattened = [coordinate for point in segment for coordinate in point]
            if len(segment) >= 2:
                canvas.create_line(
                    *flattened,
                    fill="#1570ef",
                    width=2,
                    joinstyle="round",
                )
            else:
                x, y = segment[0]
                canvas.create_oval(
                    x - 3,
                    y - 3,
                    x + 3,
                    y + 3,
                    fill="#1570ef",
                    outline="",
                )
