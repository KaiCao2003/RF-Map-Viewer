"""Draw the selected waveform in the sidebar or its enlarged window."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

from rfmapping_viewer.constants import WAVEFORM_CHANNEL_MODE_LABELS
from rfmapping_viewer.display import waveform_color
from rfmapping_viewer.tk_support import tk

def draw_waveform_message(
    canvas: tk.Canvas,
    heading: str,
    detail: str,
) -> None:
    width = max(canvas.winfo_width(), 220)
    height = max(canvas.winfo_height(), 165)
    canvas.create_text(
        width / 2,
        height / 2 - 14,
        text=heading,
        fill="#667085",
        font=("TkDefaultFont", 11),
    )
    if detail:
        canvas.create_text(
            width / 2,
            height / 2 + 25,
            text=detail,
            fill="#667085",
            font=("TkDefaultFont", 9),
            width=max(180, width - 60),
            justify="center",
        )


def draw_waveform_payload(canvas: tk.Canvas, payload: Mapping, *, mode: str, sidebar: bool) -> str:
    matrix_raw = payload.get("matrix")
    times_raw = payload.get("times_ms", payload.get("time_ms"))
    labels_raw = payload.get("channel_labels")
    if hasattr(matrix_raw, "tolist"):
        matrix_raw = matrix_raw.tolist()
    if hasattr(times_raw, "tolist"):
        times_raw = times_raw.tolist()
    if hasattr(labels_raw, "tolist"):
        labels_raw = labels_raw.tolist()
    if not (
        isinstance(matrix_raw, Sequence)
        and not isinstance(matrix_raw, (str, bytes))
        and isinstance(times_raw, Sequence)
        and not isinstance(times_raw, (str, bytes))
        and isinstance(labels_raw, Sequence)
        and not isinstance(labels_raw, (str, bytes))
    ):
        draw_waveform_message(
            canvas, "N/A", "The waveform payload is incomplete."
        )
        return ""
    try:
        matrix = [
            [float(value) for value in row]
            for row in matrix_raw
        ]
        times = [float(value) for value in times_raw]
        labels = [str(value).split(" · ", 1)[0] for value in labels_raw]
    except (TypeError, ValueError):
        draw_waveform_message(
            canvas, "N/A", "The waveform payload contains invalid values."
        )
        return ""
    if (
        not matrix
        or len(labels) != len(matrix)
        or len(times) < 2
        or any(len(row) != len(times) for row in matrix)
        or not all(math.isfinite(value) for value in times)
        or any(right <= left for left, right in zip(times, times[1:]))
    ):
        draw_waveform_message(
            canvas, "N/A", "The waveform payload has inconsistent dimensions."
        )
        return ""

    amplitude_limit = max(
        (
            abs(value)
            for row in matrix
            for value in row
            if math.isfinite(value)
        ),
        default=0.0,
    )
    configured_limit = payload.get("amplitude_limit_uv")
    if isinstance(configured_limit, (int, float)) and math.isfinite(
        float(configured_limit)
    ):
        amplitude_limit = max(amplitude_limit, abs(float(configured_limit)))
    amplitude_limit = max(amplitude_limit, 1e-9)
    best_row_raw = payload.get(
        "best_channel_row", payload.get("best_row_index", -1)
    )
    best_row = int(best_row_raw) if isinstance(best_row_raw, int) else -1

    width = max(canvas.winfo_width(), 220)
    height = max(canvas.winfo_height(), 165)
    compact = width < 280
    margin_l = 48 if compact else 58
    margin_r = 54 if compact else 68
    margin_t, margin_b = 16, 42
    grid_w = max(70.0, width - margin_l - margin_r)
    grid_h = max(80.0, height - margin_t - margin_b)
    x0, y0 = float(margin_l), float(margin_t)
    cell_w = grid_w / len(times)
    cell_h = grid_h / len(matrix)
    for row_index, row in enumerate(matrix):
        top = y0 + row_index * cell_h
        for sample_index, value in enumerate(row):
            left = x0 + sample_index * cell_w
            canvas.create_rectangle(
                left,
                top,
                left + cell_w + 0.5,
                top + cell_h + 0.5,
                fill=waveform_color(value, amplitude_limit),
                outline="",
            )
        label_color = "#b42318" if row_index == best_row else "#475467"
        canvas.create_text(
            x0 - 12,
            top + cell_h / 2,
            anchor="e",
            text=("★ " if row_index == best_row else "") + labels[row_index],
            fill=label_color,
            font=("TkFixedFont", 8, "bold" if row_index == best_row else "normal"),
        )
        if row_index == best_row:
            canvas.create_rectangle(
                x0,
                top,
                x0 + grid_w,
                top + cell_h,
                outline="#b42318",
                width=2,
            )
    canvas.create_rectangle(
        x0, y0, x0 + grid_w, y0 + grid_h, outline="#344054", width=1
    )

    time_span = times[-1] - times[0]
    if time_span > 0.0 and times[0] <= 0.0 <= times[-1]:
        zero_x = x0 + (
            (0.0 - times[0]) / time_span
        ) * max(0.0, grid_w - cell_w) + cell_w / 2.0
        canvas.create_line(
            zero_x,
            y0,
            zero_x,
            y0 + grid_h,
            fill="#111827",
            dash=(5, 4),
            width=2,
        )
    tick_values = [times[0], 0.0, times[-1]]
    for value in tick_values:
        if not times[0] <= value <= times[-1]:
            continue
        x = x0 + ((value - times[0]) / time_span) * max(
            0.0, grid_w - cell_w
        ) + cell_w / 2.0
        canvas.create_line(
            x, y0 + grid_h, x, y0 + grid_h + 5, fill="#475467"
        )
        canvas.create_text(
            x,
            y0 + grid_h + 19,
            text=f"{value:g}",
            fill="#475467",
            font=("TkDefaultFont", 8),
        )
    canvas.create_text(
        x0 + grid_w / 2,
        y0 + grid_h + 34,
        text="Time from spike (ms)",
        fill="#475467",
        font=("TkDefaultFont", 8),
    )

    colorbar_gap = 10 if compact else 28
    colorbar_width = 11 if compact else 16
    colorbar_label_gap = 5 if compact else 7
    colorbar_x = x0 + grid_w + colorbar_gap
    colorbar_h = min(120.0, grid_h)
    steps = 80
    for index in range(steps):
        value = amplitude_limit * (1.0 - 2.0 * index / max(1, steps - 1))
        top = y0 + colorbar_h * index / steps
        bottom = y0 + colorbar_h * (index + 1) / steps
        canvas.create_rectangle(
            colorbar_x,
            top,
            colorbar_x + colorbar_width,
            bottom,
            fill=waveform_color(value, amplitude_limit),
            outline="",
        )
    canvas.create_rectangle(
        colorbar_x,
        y0,
        colorbar_x + colorbar_width,
        y0 + colorbar_h,
        outline="#475467",
    )
    for value, top in (
        (amplitude_limit, y0),
        (0.0, y0 + colorbar_h / 2),
        (-amplitude_limit, y0 + colorbar_h),
    ):
        canvas.create_text(
            colorbar_x + colorbar_width + colorbar_label_gap,
            top,
            anchor="w",
            text=f"{value:.3g}",
            fill="#475467",
            font=("TkDefaultFont", 7),
        )
    canvas.create_text(
        colorbar_x,
        y0 - 16,
        anchor="w",
        text="µV",
        fill="#475467",
        font=("TkDefaultFont", 8),
    )
    mode_label = WAVEFORM_CHANNEL_MODE_LABELS.get(
        mode, mode
    )
    ptp_label = "PTP" if sidebar else "max PTP"
    max_ptp = payload.get("max_ptp_uv")
    ptp_text = (
        f" · {ptp_label} {float(max_ptp):.3g} µV"
        if isinstance(max_ptp, (int, float))
        and math.isfinite(float(max_ptp))
        else ""
    )
    if sidebar:
        subtitle = f"{len(matrix)} ch{ptp_text}"
    else:
        subtitle = f"{mode_label} · best + {len(matrix) - 1} nearest{ptp_text}"
    return subtitle
