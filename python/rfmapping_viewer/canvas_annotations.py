"""Axes, legends and selection marks for the spatial map canvas."""
from __future__ import annotations

from rfmapping_viewer.constants import AxisGroup, CellRef, INNER_BLANK_ROWS, RF_DIFFERENCE_PALETTE
from rfmapping_viewer.display import delay_color, format_pos, palette_color
from rfmapping_viewer.spatial_geometry import polar_cell_points
from rfmapping_viewer.tk_support import tk


def draw_missing_hatch(
    canvas: tk.Canvas,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
) -> None:
    """Overlay clipped diagonal hatching so missing is not read as zero."""

    diagonal = x0 + y0
    diagonal_end = x1 + y1
    while diagonal <= diagonal_end + 1e-9:
        candidates: list[tuple[float, float]] = []
        for x, y in (
            (x0, diagonal - x0),
            (x1, diagonal - x1),
            (diagonal - y0, y0),
            (diagonal - y1, y1),
        ):
            if x0 - 1e-9 <= x <= x1 + 1e-9 and y0 - 1e-9 <= y <= y1 + 1e-9:
                point = (x, y)
                if point not in candidates:
                    candidates.append(point)
        if len(candidates) >= 2:
            canvas.create_line(
                *candidates[0],
                *candidates[-1],
                fill="#a9abb1",
                width=1,
            )
        diagonal += 7.0


def draw_axes(
    canvas: tk.Canvas, x_positions, y_positions,
    x0: float,
    y0: float,
    cell_x: float,
    cell_y: float,
    grid_w: float,
    grid_h: float,
    x_groups: list[AxisGroup],
    y_groups: list[AxisGroup],
) -> None:
    axis_color = "#475467"
    canvas.create_rectangle(x0, y0, x0 + grid_w, y0 + grid_h, outline="#1f2937", width=1)
    tick_step = max(1, len(x_groups) // 6)
    for group_idx in range(0, len(x_groups), tick_step):
        start, end = x_groups[group_idx]
        x = x0 + (group_idx + 0.5) * cell_x
        canvas.create_line(x, y0 + grid_h, x, y0 + grid_h + 5, fill=axis_color)
        pos = (x_positions[start] + x_positions[end]) / 2.0
        canvas.create_text(x, y0 + grid_h + 18, text=format_pos(pos), fill=axis_color, font=("TkDefaultFont", 10))
    if (len(x_groups) - 1) not in range(0, len(x_groups), tick_step):
        start, end = x_groups[-1]
        x = x0 + (len(x_groups) - 0.5) * cell_x
        pos = (x_positions[start] + x_positions[end]) / 2.0
        canvas.create_text(x, y0 + grid_h + 18, text=format_pos(pos), fill=axis_color, font=("TkDefaultFont", 10))

    for display_y, (y_start, y_end) in enumerate(y_groups):
        y = y0 + (display_y + 0.5) * cell_y
        canvas.create_line(x0 - 5, y, x0, y, fill=axis_color)
        pos = (y_positions[y_start] + y_positions[y_end]) / 2.0
        label = f"{y_start + 1} / {format_pos(pos)}" if y_start == y_end else f"{y_start + 1}-{y_end + 1} / {format_pos(pos)}"
        canvas.create_text(x0 - 10, y, anchor="e", text=label, fill=axis_color, font=("TkDefaultFont", 10))

    canvas.create_text(x0 + grid_w / 2, y0 + grid_h + 44, text="x position", fill=axis_color)
    canvas.create_text(x0 - 58, y0 + grid_h / 2, text="yIdx / y", angle=90, fill=axis_color)


def draw_colorbar(
    canvas: tk.Canvas,
    x: float,
    y: float,
    height: float,
    low: float,
    high: float,
    palette: str,
    suffix: str,
    *,
    show_missing: bool = True,
) -> None:
    steps = 90
    width = 16
    unit_title = suffix.strip() or "Value"
    canvas.create_text(
        x,
        y - 17,
        anchor="w",
        text=f"Δ {unit_title}" if palette == RF_DIFFERENCE_PALETTE else unit_title,
        fill="#6e6e73",
        font=("TkDefaultFont", 10),
    )
    for i in range(steps):
        t0 = i / steps
        value = high - (high - low) * t0
        fill = delay_color(value, low, high) if palette == "Delay" else palette_color(value, low, high, palette)
        y1 = y + height * i / steps
        y2 = y + height * (i + 1) / steps
        canvas.create_rectangle(x, y1, x + width, y2, outline="", fill=fill)
    canvas.create_rectangle(x, y, x + width, y + height, outline="#475467")
    canvas.create_text(
        x + width + 8,
        y,
        anchor="w",
        text=f"{high:.3g}",
        fill="#475467",
        font=("TkDefaultFont", 10),
    )
    canvas.create_text(
        x + width + 8,
        y + height,
        anchor="w",
        text=f"{low:.3g}",
        fill="#475467",
        font=("TkDefaultFont", 10),
    )

    if palette == RF_DIFFERENCE_PALETTE:
        canvas.create_text(x + width + 8, y + height / 2, anchor="w", text="0",
                           fill="#475467", font=("TkDefaultFont", 10))
    if not show_missing:
        return
    legend_y = y + height + 17
    canvas.create_rectangle(
        x,
        legend_y,
        x + 13,
        legend_y + 13,
        fill="#e6e8eb",
        outline="#c4c6ca",
    )
    draw_missing_hatch(canvas, x, legend_y, x + 13, legend_y + 13)
    if palette == RF_DIFFERENCE_PALETTE:
        missing_label = "No data"
    elif palette == "Delay":
        missing_label = "No detected peak"
    else:
        missing_label = "No occupancy"
    canvas.create_text(
        x + 20,
        legend_y + 6.5,
        anchor="w",
        text=missing_label,
        fill="#6e6e73",
        font=("TkDefaultFont", 10),
    )


def draw_selection(
    canvas: tk.Canvas, selected_cell: CellRef | None,
    x0: float,
    y0: float,
    cell_x: float,
    cell_y: float,
    x_groups: list[AxisGroup],
    y_groups: list[AxisGroup],
) -> None:
    if selected_cell is None:
        return
    y_start, _y_end, x_idx, _x_end = selected_cell
    group_idx = 0
    for idx, (start, end) in enumerate(x_groups):
        if start <= x_idx <= end:
            group_idx = idx
            break
    display_y = None
    for idx, (start, end) in enumerate(y_groups):
        if start <= y_start <= end:
            display_y = idx
            break
    if display_y is None:
        return
    x = x0 + group_idx * cell_x
    y = y0 + display_y * cell_y
    canvas.create_rectangle(
        x + 1,
        y + 1,
        x + cell_x - 1,
        y + cell_y - 1,
        outline="#111827",
        width=2,
    )
    canvas.create_rectangle(
        x + 3,
        y + 3,
        x + cell_x - 3,
        y + cell_y - 3,
        outline="#ffffff",
        width=1,
    )


def draw_polar_selection(
    canvas: tk.Canvas, selected_cell: CellRef | None,
    cx: float,
    cy: float,
    scale: float,
    theta_edges: list[float],
    x_groups: list[AxisGroup],
    y_groups: list[AxisGroup],
    ring_rows: list[int],
    ring_span: float,
) -> None:
    if selected_cell is None:
        return
    y_start, _y_end, x_start, _x_end = selected_cell
    display_row = next(
        (index for index, (start, end) in enumerate(y_groups) if start <= y_start <= end),
        None,
    )
    column = next(
        (index for index, (start, end) in enumerate(x_groups) if start <= x_start <= end),
        None,
    )
    if display_row is None or column is None or display_row not in ring_rows:
        return
    ring_idx = ring_rows.index(display_row)
    points = polar_cell_points(
        cx,
        cy,
        scale,
        INNER_BLANK_ROWS + ring_idx * ring_span,
        INNER_BLANK_ROWS + (ring_idx + 1) * ring_span,
        theta_edges[column],
        theta_edges[column + 1],
    )
    canvas.create_polygon(points, fill="", outline="#ffffff", width=4)
    canvas.create_polygon(points, fill="", outline="#111827", width=2)
