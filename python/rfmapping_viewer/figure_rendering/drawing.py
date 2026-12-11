"""Shared Pillow drawing, physical axes, palettes and quantitative scales."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Any

from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFont

from rfmapping_viewer.constants import RF_DIFFERENCE_PALETTE
from rfmapping_viewer.display import palette_color as display_palette_color
from rfmapping_viewer.figure_models import FigureExportValidationError, PlotSpec


SINGLETON_Y_REFERENCE_COLUMNS = 30
SINGLETON_Y_REFERENCE_ROWS = 7


def load_font(size: int, *, bold: bool = False) -> ImageFont.ImageFont:
    candidates = (
        "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",
        "Arial Bold.ttf" if bold else "Arial.ttf",
        # Pillow matches font-directory basenames case-sensitively on Windows.
        "arialbd.ttf" if bold else "arial.ttf",
    )
    for candidate in candidates:
        try:
            return ImageFont.truetype(candidate, size=size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow < 10 compatibility for downstream clients.
        return ImageFont.load_default()


def finite_float(value: Any, *, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise FigureExportValidationError(f"{label} must be numeric") from exc
    if not math.isfinite(number):
        raise FigureExportValidationError(f"{label} must be finite")
    return number


def boolean_option(
    options: Mapping[str, Any], key: str, *, default: bool
) -> bool:
    if key not in options:
        return default
    value = options[key]
    if not isinstance(value, bool):
        raise FigureExportValidationError(f"{key} must be a boolean")
    return value


def color(value: Any, *, label: str) -> tuple[int, int, int]:
    try:
        return ImageColor.getrgb(str(value))
    except ValueError as exc:
        raise FigureExportValidationError(f"{label} is not a valid color") from exc


def sequence(value: Any, *, label: str) -> list[Any]:
    if hasattr(value, "tolist"):
        value = value.tolist()
    if isinstance(value, (str, bytes, bytearray)) or not isinstance(value, Sequence):
        raise FigureExportValidationError(f"{label} must be a sequence")
    return list(value)


def mapping_value(data: Any, *keys: str) -> Any:
    if isinstance(data, Mapping):
        for key in keys:
            if key in data:
                return data[key]
    return None


def matrix_payload(data: Any) -> list[list[Any]]:
    source = mapping_value(data, "matrix", "values", "data")
    if source is None:
        source = data
    rows = sequence(source, label="map data")
    if not rows:
        raise FigureExportValidationError("map data must not be empty")
    matrix = [sequence(row, label="map row") for row in rows]
    width = len(matrix[0])
    if width < 1 or any(len(row) != width for row in matrix):
        raise FigureExportValidationError("map data must be a non-empty rectangle")
    return matrix


def rgb(value: Any, *, byte_channels: bool = False) -> tuple[int, int, int]:
    channels = sequence(value, label="RGB cell")
    if len(channels) not in (3, 4):
        raise FigureExportValidationError("RGB cells must have three or four channels")
    converted = [finite_float(channel, label="RGB channel") for channel in channels[:3]]
    if not byte_channels and max(converted, default=0.0) <= 1.0 and min(converted, default=0.0) >= 0.0:
        converted = [channel * 255.0 for channel in converted]
    if any(channel < 0.0 or channel > 255.0 for channel in converted):
        raise FigureExportValidationError("RGB channels must be in 0..1 or 0..255")
    return tuple(int(round(channel)) for channel in converted)  # type: ignore[return-value]


def map_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise FigureExportValidationError(
            "map values must be numeric, None, or NaN"
        ) from exc
    if math.isnan(number):
        return None
    if not math.isfinite(number):
        raise FigureExportValidationError("infinite map values are not supported")
    return number


def scalar_matrix(matrix: Sequence[Sequence[Any]]) -> list[list[float | None]]:
    return [[map_float(value) for value in row] for row in matrix]


def shared_scalar_scale(
    matrices: Sequence[Any],
    *,
    vmin: float | None = None,
    vmax: float | None = None,
) -> Mapping[str, float]:
    """Return immutable ``vmin``/``vmax`` options shared by scalar maps.

    Callers can merge the result into every related :class:`PlotSpec` to make
    cross-page or cross-unit color comparisons quantitative.
    """

    sources = sequence(matrices, label="shared scalar matrices")
    if not sources:
        raise FigureExportValidationError(
            "shared scalar scale requires at least one matrix"
        )
    values = [
        value
        for source in sources
        for row in scalar_matrix(matrix_payload(source))
        for value in row
        if value is not None
    ]
    low = min(values) if values else 0.0
    high = max(values) if values else 1.0
    if vmin is not None:
        low = finite_float(vmin, label="vmin")
    if vmax is not None:
        high = finite_float(vmax, label="vmax")
    if high < low:
        raise FigureExportValidationError(
            "vmax must be greater than or equal to vmin"
        )
    return MappingProxyType({"vmin": low, "vmax": high})


def shared_symmetric_scale(
    matrices: Sequence[Any],
    *,
    limit: float | None = None,
) -> Mapping[str, float]:
    """Return a zero-centered scale reusable across waveform plots.

    ``matrices`` accepts the same raw matrices or ``{"matrix": ...}``
    payloads as :func:`shared_scalar_scale`.  The returned immutable mapping
    can be merged into every related :class:`PlotSpec` so previews and all
    exported units use one quantitative amplitude scale.
    """

    sources = sequence(matrices, label="shared symmetric matrices")
    if not sources:
        raise FigureExportValidationError(
            "shared symmetric scale requires at least one matrix"
        )
    values = [
        value
        for source in sources
        for row in scalar_matrix(matrix_payload(source))
        for value in row
        if value is not None
    ]
    amplitude = max((abs(value) for value in values), default=0.0)
    if limit is not None:
        amplitude = finite_float(limit, label="symmetric scale limit")
        if amplitude < 0.0:
            raise FigureExportValidationError(
                "symmetric scale limit must be greater than or equal to zero"
            )
    return MappingProxyType({"vmin": -amplitude, "vmax": amplitude})


def palette_color(value: float, low: float, high: float, name: str) -> tuple[int, int, int]:
    if name == RF_DIFFERENCE_PALETTE:
        return ImageColor.getrgb(display_palette_color(value, low, high, name))
    fraction = 0.5 if high <= low else (value - low) / (high - low)
    fraction = max(0.0, min(1.0, fraction))
    name = name.lower()
    if name in {"gray", "grey", "grayscale"}:
        level = int(round(255.0 * fraction))
        return level, level, level
    if name == "inferno":
        stops = (
            (0.0, (0, 0, 4)),
            (0.28, (87, 15, 109)),
            (0.55, (188, 55, 84)),
            (0.78, (249, 142, 8)),
            (1.0, (252, 255, 164)),
        )
    elif name == "delay":
        stops = (
            (0.0, (47, 88, 167)),
            (0.35, (44, 171, 184)),
            (0.68, (246, 204, 89)),
            (1.0, (203, 71, 45)),
        )
    elif name in {"rdbu_r", "rdbu-r"}:
        # Compact approximation of matplotlib's ``RdBu_r``.  Waveform
        # amplitudes are always rendered on symmetric bounds, so zero lands
        # on the neutral midpoint while negative/positive deflections retain
        # the notebook's blue/red convention.
        stops = (
            (0.0, (5, 48, 97)),
            (0.2, (33, 102, 172)),
            (0.4, (146, 197, 222)),
            (0.5, (247, 247, 247)),
            (0.6, (244, 165, 130)),
            (0.8, (178, 24, 43)),
            (1.0, (103, 0, 31)),
        )
    else:  # Compact viridis approximation.
        stops = (
            (0.0, (68, 1, 84)),
            (0.25, (59, 82, 139)),
            (0.5, (33, 145, 140)),
            (0.75, (94, 201, 98)),
            (1.0, (253, 231, 37)),
        )
    for (left_x, left_color), (right_x, right_color) in zip(stops, stops[1:]):
        if fraction <= right_x:
            amount = (fraction - left_x) / (right_x - left_x)
            return tuple(
                int(round(left + (right - left) * amount))
                for left, right in zip(left_color, right_color)
            )  # type: ignore[return-value]
    return stops[-1][1]


def bounds(
    matrix: Sequence[Sequence[float | None]], options: Mapping[str, Any]
) -> tuple[float, float]:
    values = [value for row in matrix for value in row if value is not None]
    low = min(values) if values else 0.0
    high = max(values) if values else 1.0
    if "vmin" in options:
        low = finite_float(options["vmin"], label="vmin")
    if "vmax" in options:
        high = finite_float(options["vmax"], label="vmax")
    if high < low:
        raise FigureExportValidationError("vmax must be greater than or equal to vmin")
    return low, high


def tick_indices(count: int, *, maximum: int = 6) -> tuple[int, ...]:
    if count <= maximum:
        return tuple(range(count))
    return tuple(
        sorted({round(index * (count - 1) / (maximum - 1)) for index in range(maximum)})
    )


def non_overlapping_tick_indices(
    positions: Sequence[float],
    label_widths: Sequence[float],
    *,
    maximum: int = 6,
    padding: float = 8.0,
    required_index: int | None = None,
) -> tuple[int, ...]:
    """Keep evenly distributed endpoint ticks without colliding labels."""

    count = len(positions)
    if count != len(label_widths):
        raise ValueError("tick positions and label widths must have equal length")
    if count <= 1:
        return tuple(range(count))
    for candidate_count in range(min(maximum, count), 1, -1):
        indices = tick_indices(count, maximum=candidate_count)
        if required_index is not None and required_index not in indices:
            continue
        previous_right = -math.inf
        fits = True
        for index in indices:
            left = float(positions[index]) - float(label_widths[index]) / 2.0
            right = float(positions[index]) + float(label_widths[index]) / 2.0
            if left < previous_right + padding:
                fits = False
                break
            previous_right = right
        if fits:
            return indices
    return (required_index if required_index is not None else (count - 1) // 2,)


def axis_values(spec: PlotSpec, axis: str, count: int) -> list[float]:
    keys = (
        f"{axis}_values",
        f"{axis}_positions",
        f"{axis}_coordinates",
    )
    source = mapping_value(spec.data, *keys)
    if source is None:
        source = next((spec.options[key] for key in keys if key in spec.options), None)
    if source is None:
        return [float(index) for index in range(count)]
    values = [
        finite_float(value, label=f"{axis}-axis coordinate")
        for value in sequence(source, label=f"{axis}-axis coordinates")
    ]
    if len(values) != count:
        raise FigureExportValidationError(
            f"{axis}-axis coordinates must contain exactly {count} values"
        )
    return values


def colorbar_width(
    draw: ImageDraw.ImageDraw, low: float, high: float, unit: str, *, font_size: int = 17
) -> int:
    """Width of a 12-pixel bar, its gap, and the widest endpoint label."""
    font = load_font(font_size)
    widths = [draw.textlength(f"{value:.4g} {unit}".rstrip(), font=font) for value in (low, high)]
    return 16 + math.ceil(max(widths))


def draw_scalar_colorbar(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    low: float,
    high: float,
    palette: str,
    unit: str,
    *,
    font_size: int | None = None,
) -> None:
    left, top, right, bottom = box
    steps = max(24, bottom - top)
    for index in range(steps):
        fraction = index / max(steps - 1, 1)
        value = high - (high - low) * fraction
        y0 = round(top + (bottom - top) * index / steps)
        y1 = round(top + (bottom - top) * (index + 1) / steps)
        draw.rectangle((left, y0, right, y1), fill=palette_color(value, low, high, palette))
    draw.rectangle(box, outline="#475467", width=1)
    font_size = font_size or max(11, min(17, round((bottom - top) * 0.055)))
    font = load_font(font_size)
    suffix = f" {unit}" if unit else ""
    draw.text((right + 4, top), f"{high:.4g}{suffix}", fill="#475467", font=font, anchor="la")
    if palette == RF_DIFFERENCE_PALETTE and bottom - top >= 3 * font_size:
        draw.text((right + 4, (top + bottom) / 2), f"0{suffix}", fill="#475467", font=font, anchor="lm")
    draw.text((right + 4, bottom), f"{low:.4g}{suffix}", fill="#475467", font=font, anchor="ld")


def presentation_axis_size(grid_width: float) -> int:
    return max(13, min(26, round(grid_width * 0.022)))


def _spatial_ticks(
    values: Sequence[float], start: float, end: float, *, unit: str,
    presentation: bool, vertical: bool = False,
) -> list[tuple[float, float]]:
    """Place physical ticks at their positions in the equal-width image bins."""
    count = len(values)
    maximum = (3 if vertical else 7) if presentation else 6
    step = values[1] - values[0] if count > 1 else 0.0
    regular = presentation and unit and count >= 4 and step and all(
        math.isclose(b - a, step, rel_tol=1e-6, abs_tol=abs(step) * 1e-6)
        for a, b in zip(values, values[1:])
    )
    if not regular:
        return [
            (start + (index + 0.5) * (end - start) / count, values[index])
            for index in tick_indices(count, maximum=maximum)
        ]

    first_edge, last_edge = values[0] - step / 2, values[-1] + step / 2
    low, high = sorted((first_edge, last_edge))
    if vertical and min(values) < 0 < max(values):
        # For a short vertical axis, show the sampled extremes and level zero.
        ticks = [min(values), 0.0, max(values)]
    else:
        target = (high - low) / (maximum - 1)
        magnitude = 10.0 ** math.floor(math.log10(target))
        steps = [magnitude * multiplier for multiplier in (1, 2, 2.5, 5, 10)]
        if unit in ("°", "deg"):
            steps.extend((15, 30, 45, 60, 90, 120, 180))
        spacing = min(value for value in steps if value >= target * (1 - 1e-9))
        first = math.ceil(low / spacing - 1e-9)
        last = math.floor(high / spacing + 1e-9)
        ticks = [multiple * spacing for multiple in range(first, last + 1)]
    return sorted(
        (start + (value - first_edge) / (last_edge - first_edge) * (end - start), value)
        for value in ticks
    )


def draw_cartesian_axes(
    draw: ImageDraw.ImageDraw,
    grid_box: tuple[float, float, float, float],
    x_values: Sequence[float],
    y_values: Sequence[float],
    *,
    x_unit: str = "",
    y_unit: str = "",
    x_label: str = "x",
    y_label: str = "y",
    presentation: bool = False,
) -> None:
    left, top, right, bottom = grid_box
    size = (
        presentation_axis_size(right - left) if presentation
        else max(11, min(17, round(min(right - left, bottom - top) * 0.045)))
    )
    font = load_font(size)
    color = "#475467"
    x_ticks = _spatial_ticks(
        x_values, left, right, unit=x_unit, presentation=presentation,
    )
    x_widths = [draw.textlength(f"{value:.4g}", font=font) for _, value in x_ticks]
    x_zero = next((i for i, (_, value) in enumerate(x_ticks) if value == 0), None)
    for index in non_overlapping_tick_indices(
        [x for x, _ in x_ticks], x_widths, maximum=len(x_ticks),
        required_index=x_zero if presentation else None,
    ):
        x, value = x_ticks[index]
        draw.line((x, bottom, x, bottom + 4), fill=color, width=1)
        draw.text((x, bottom + 6), f"{value:.4g}", fill=color, font=font, anchor="ma")
    y_ticks = _spatial_ticks(
        y_values, top, bottom, unit=y_unit, presentation=presentation, vertical=True,
    )
    y_zero = next((i for i, (_, value) in enumerate(y_ticks) if value == 0), None)
    for index in non_overlapping_tick_indices(
        [y for y, _ in y_ticks], [size] * len(y_ticks), maximum=len(y_ticks), padding=3,
        required_index=y_zero if presentation else None,
    ):
        y, value = y_ticks[index]
        draw.line((left - 4, y, left, y), fill=color, width=1)
        draw.text((left - 6, y), f"{value:.4g}", fill=color, font=font, anchor="rm")
    x_label += f" ({x_unit})" if x_unit else ""
    y_label += f" ({y_unit})" if y_unit else ""
    draw.text(((left + right) / 2.0, bottom + max(22, size + 9)), x_label, fill=color, font=font, anchor="ma")
    draw.text((left, top - 3), y_label, fill=color, font=font, anchor="ld")


def draw_text_inside(
    draw: ImageDraw.ImageDraw,
    bounds: tuple[int, int, int, int],
    xy: tuple[float, float],
    text: str,
    *,
    fill: str,
    font: ImageFont.ImageFont,
    anchor: str = "mm",
) -> None:
    """Draw text while keeping its measured bounding box inside ``bounds``."""

    text_bounds = draw.textbbox(xy, text, font=font, anchor=anchor)
    shift_x = max(0, bounds[0] - text_bounds[0]) + min(
        0, bounds[2] - text_bounds[2]
    )
    shift_y = max(0, bounds[1] - text_bounds[1]) + min(
        0, bounds[3] - text_bounds[3]
    )
    draw.text(
        (xy[0] + shift_x, xy[1] + shift_y),
        text,
        fill=fill,
        font=font,
        anchor=anchor,
    )


def draw_missing_hatch(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    *,
    arc: tuple[float, float] | None = None,
) -> None:
    left, top, right, bottom = box
    width, height = right - left + 1, bottom - top + 1
    with Image.new("L", (width, height)) as stripes:
        pattern = ImageDraw.Draw(stripes)
        for offset in range(-height, width, 8):
            pattern.line((offset, height, offset + height, 0), fill=255)
        if arc is None:
            draw.bitmap((left, top), stripes, fill="#b8bbc0")
        else:
            with Image.new("L", stripes.size) as sector:
                ImageDraw.Draw(sector).pieslice(
                    (0, 0, width - 1, height - 1), *arc, fill=255,
                )
                with ImageChops.multiply(stripes, sector) as clipped:
                    draw.bitmap((left, top), clipped, fill="#b8bbc0")


def scale(value: float, low: float, high: float, start: float, end: float) -> float:
    if high <= low:
        return (start + end) / 2.0
    return start + (value - low) / (high - low) * (end - start)


def draw_unavailable(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    message: str,
) -> None:
    left, top, right, bottom = box
    font = load_font(max(12, round((bottom - top) * 0.055)))
    # Keep placeholder wrapping deterministic and independent of GUI toolkits.
    font_size = int(getattr(font, "size", 12))
    approximate_characters = max(16, round((right - left) / max(7, font_size * 0.55)))
    words = message.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if current and len(candidate) > approximate_characters:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    if not lines:
        lines = ["This view is unavailable for the selected unit."]
    line_height = max(font_size + 4, round((bottom - top) * 0.08))
    first_y = (top + bottom - line_height * (len(lines) - 1)) / 2.0
    for index, line in enumerate(lines):
        draw.text(
            ((left + right) / 2.0, first_y + index * line_height),
            line,
            fill="#64748b",
            font=font,
            anchor="mm",
        )
