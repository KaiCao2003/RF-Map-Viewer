"""Native-grid overlays from read-only saved RF detections."""

from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

from rfmapping_viewer.constants import INNER_BLANK_ROWS
from rfmapping_viewer.rf_results import RFResultSource, SavedRFResult, load_saved_rf_result
from rfmapping_viewer.settings import RF_RESULT_OVERLAY_MODES, RF_RESULT_OVERLAY_POLARITIES


@dataclass(frozen=True)
class RFResultOverlay:
    # Bit 1 is a saved 2-D mask; bit 2 is a saved 1-D mask broadcast by axis.
    flags: np.ndarray | None
    unavailable: tuple[str, ...] = ()

    @property
    def available(self) -> bool:
        return self.flags is not None


class RFResultOverlayCache:
    """Read each saved sidecar once per document until an explicit reload."""

    def __init__(self, source: RFResultSource):
        self.source = source
        self._results: dict[tuple[str, str], SavedRFResult | None] = {}
        self._errors: dict[tuple[str, str], tuple[str, str]] = {}

    def clear(self) -> None:
        self._results.clear()
        self._errors.clear()

    def result(self, dimension: str, rf_type: str) -> SavedRFResult | None:
        """Share the saved result with selectors and the information inspector."""

        if dimension not in ("2d", "1d") or rf_type not in RF_RESULT_OVERLAY_POLARITIES:
            raise ValueError("Choose a supported saved RF dimension and polarity")
        key = (dimension, rf_type)
        if key not in self._results:
            try:
                self._results[key] = load_saved_rf_result(self.source, dimension=dimension, rf_type=rf_type)
            except (OSError, ValueError, TypeError, KeyError) as error:
                self._results[key] = None
                label = "Result file missing" if isinstance(error, FileNotFoundError) else "Cannot read result"
                self._errors[key] = label, str(error)
        return self._results[key]

    def load_failure(self, dimension: str, rf_type: str) -> tuple[str, str] | None:
        self.result(dimension, rf_type)
        return self._errors.get((dimension, rf_type))

    def error(self, dimension: str, rf_type: str) -> str | None:
        failure = self.load_failure(dimension, rf_type)
        return failure[1] if failure else None

    def get(self, unit_id: int, *, mode: str = "Both", rf_type: str = "excitatory") -> RFResultOverlay:
        if mode not in RF_RESULT_OVERLAY_MODES or rf_type not in RF_RESULT_OVERLAY_POLARITIES:
            raise ValueError("Choose a supported saved RF overlay and polarity")
        dimensions = {"None": (), "2D": ("2d",), "1D": ("1d",), "Both": ("2d", "1d")}[mode]
        flags = None
        unavailable = []
        shape = (len(self.source.y_positions), len(self.source.x_positions))
        for dimension in dimensions:
            result = self.result(dimension, rf_type)
            saved = result.for_unit(unit_id) if result is not None else None
            if saved is None:
                unavailable.append(dimension.upper())
                continue
            mask, _center = saved
            if dimension == "1d":
                # The saved collapse axis determines which native coordinate
                # remains; broadcasting only changes its display footprint.
                mask = mask[np.newaxis, :] if result.axis == "x" else mask[:, np.newaxis]
                mask = np.broadcast_to(mask, shape)
            if flags is None:
                flags = np.zeros(shape, dtype=np.uint8)
            flags[mask.astype(bool)] |= 1 if dimension == "2d" else 2
        if flags is not None:
            flags.setflags(write=False)
        return RFResultOverlay(flags, tuple(unavailable))


def load_rf_result_overlay(
    source: RFResultSource, unit_id: int, *, mode: str = "Both", rf_type: str = "excitatory",
) -> RFResultOverlay:
    return RFResultOverlayCache(source).get(unit_id, mode=mode, rf_type=rf_type)


def _boundary_runs(mask: np.ndarray, *, wrap: bool = False):
    """Yield (row edge, first column edge, last column edge) in native bins."""
    padded = np.pad(mask, ((1, 1), (0, 0)), mode="wrap" if wrap else "constant")
    edges = padded[:-1] != padded[1:]
    if wrap:
        edges = edges[:-1]  # The first and last radial lines coincide on a full circle.
    padded_edges = np.pad(edges, ((0, 0), (1, 1)))
    rows, ends = np.nonzero(padded_edges[:, :-1] != padded_edges[:, 1:])
    return zip(rows[::2], ends[::2], ends[1::2])


def _native_group_edges(groups, reverse=False):
    """Map each native edge to its fractional position in the grouped display."""
    ordered = groups[::-1] if reverse else groups
    source_edges = [first for first, _ in ordered] + [ordered[-1][1] + 1]
    display_edges = np.arange(len(ordered) + 1)
    return np.interp(np.arange(source_edges[-1] + 1), source_edges,
                     display_edges[::-1] if reverse else display_edges)


def draw_rf_contours(canvas, layout, flags, colors, *, flip_y, radial_ascending,
                     angular_edges, dash, width, prefix, layer) -> set[int]:
    polar = layout["geometry"] == "polar"
    full_circle = polar and math.isclose(abs(angular_edges[-1] - angular_edges[0]), 360.)
    if polar:
        cx, cy = layout["cx"], layout["cy"]
        rings = [layout["y_groups"][row] for row in layout["ring_rows"]]
        radii = (INNER_BLANK_ROWS + _native_group_edges(rings, not radial_ascending)
                 * layout["ring_span"]) * layout["scale"]
    else:
        x = layout["x0"] + _native_group_edges(layout["x_groups"]) * layout["cell"]
        y = layout["y0"] + _native_group_edges(layout["y_groups"], flip_y) * layout["cell_y"]

    drawn = set()
    for flag, color in colors.items():
        mask = flags == flag
        if not mask.any():
            continue
        options = dict(width=width, dash=dash, tags=(f"{prefix}-overlay", f"{prefix}-{flag}", layer))
        for row, left, right in _boundary_runs(mask):
            if polar:
                r = radii[row]
                box = (cx - r, cy - r, cx + r, cy + r)
                extent = angular_edges[left] - angular_edges[right]
                if math.isclose(abs(extent), 360.):
                    canvas.create_oval(*box, outline=color, **options)
                else:
                    canvas.create_arc(*box, start=90 - angular_edges[left], extent=extent,
                                      style="arc", outline=color, **options)
            else:
                canvas.create_line(x[left], y[row], x[right], y[row], fill=color, **options)
        for column, first, last in _boundary_runs(mask.T, wrap=full_circle):
            if polar:
                angle = math.radians(90 - angular_edges[column])
                dx, dy = math.cos(angle), -math.sin(angle)
                canvas.create_line(cx + radii[first] * dx, cy + radii[first] * dy,
                                   cx + radii[last] * dx, cy + radii[last] * dy, fill=color, **options)
            else:
                canvas.create_line(x[column], y[first], x[column], y[last], fill=color, **options)
        drawn.add(flag)
    return drawn
