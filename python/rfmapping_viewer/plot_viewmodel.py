"""View-ready data for RF maps, time windows and the selected spatial cell."""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import cached_property
import math
from pathlib import Path
from typing import TYPE_CHECKING, Sequence

import numpy as np

from rfmapping_viewer.constants import AxisGroup, CellRef
from rfmapping_viewer.display import _nullable_array_list, format_ms, palette_response_range, rf_map_palette, value_mode_unit

if TYPE_CHECKING:
    from rfmapping_viewer.rf_model import RFMappingData


@dataclass(frozen=True)
class RFWindow:
    """Inclusive source bin indices and their measured outer edges in milliseconds."""

    bins: AxisGroup
    bounds_ms: tuple[float, float]

    @classmethod
    def from_bins(cls, bins: AxisGroup, edges_seconds: Sequence[float]) -> RFWindow:
        last = len(edges_seconds) - 2
        first_bin, last_bin = (min(last, max(0, index)) for index in sorted(bins))
        return cls((first_bin, last_bin), (1000 * edges_seconds[first_bin], 1000 * edges_seconds[last_bin + 1]))

    def expression(self, subtract: RFWindow | None) -> str:
        a_start, a_end = self.bounds_ms
        first = f"{format_ms(a_start)} ms – {format_ms(a_end)} ms"
        if subtract is None:
            return first
        b_start, b_end = subtract.bounds_ms
        return f"({first}) − ({format_ms(b_start)} ms – {format_ms(b_end)} ms)"

    def label(self, value_mode: str, subtract: RFWindow | None) -> str:
        if subtract is not None:
            return f"{value_mode}: {self.expression(subtract)}"
        start, end = self.bounds_ms
        return f"{value_mode}: {format_ms(start)} to {format_ms(end)} ms"


@dataclass(frozen=True, eq=False)
class DisplayedRFMap:
    """One unit on the displayed rectangular grid, before any polar row permutation."""

    source_path: Path
    unit_id: int
    unit_index: int
    value_mode: str
    palette: str
    window: RFWindow
    subtract_window: RFWindow | None
    x_groups: tuple[AxisGroup, ...]
    y_groups: tuple[AxisGroup, ...]
    smooth_radius: int
    _values: np.ndarray = field(repr=False)

    @property
    def values(self) -> list[list[float | None]]:
        """Return detached rows. Missing cells are None, and sampled zeros remain zero."""
        return _nullable_array_list(self._values)

    @property
    def unit(self) -> str:
        return value_mode_unit(self.value_mode)

    @property
    def operation(self) -> str:
        return "A - B" if self.subtract_window is not None else "sum"

    @cached_property
    def value_bounds(self) -> tuple[float, float] | None:
        """Actual data extrema before display scaling; None for an entirely missing map."""
        valid = np.isfinite(self._values)
        low = float(self._values.min(where=valid, initial=np.inf))
        if not math.isfinite(low):
            return None
        return low, float(self._values.max(where=valid, initial=-np.inf))

    @property
    def bounds(self) -> tuple[float, float]:
        """Per-unit display limits; constant Gray maps retain the viewer's contrast stretch."""
        return palette_response_range([self.value_bounds] if self.value_bounds is not None else [], self.palette)

    @classmethod
    def project(
        cls, data: RFMappingData, unit_index: int, window: AxisGroup, value_mode: str,
        x_groups: Sequence[AxisGroup], y_groups: Sequence[AxisGroup], smooth_radius: int,
        palette: str, subtract: AxisGroup | None = None,
    ) -> DisplayedRFMap:
        a = RFWindow.from_bins(window, data.time_bin_edges)
        b = RFWindow.from_bins(subtract, data.time_bin_edges) if subtract is not None else None
        frames = data.spatial_group_response_frames(
            unit_index, [a.bins, b.bins] if b else [a.bins], value_mode, y_groups, x_groups,
            smooth_radius=smooth_radius,
        )
        values = frames[0] - frames[1] if b else frames[0]
        values.setflags(write=False)
        return cls(data.path, data.cluster_id(unit_index), unit_index, value_mode, rf_map_palette(palette, b is not None),
                   a, b, tuple(x_groups), tuple(y_groups), smooth_radius, values)


@dataclass(frozen=True)
class SpatialPlotViewModel:
    """One display selection. The document owns the cached counts and exposures."""

    data: RFMappingData
    unit_index: int | None
    x_groups: list[AxisGroup]
    y_groups: list[AxisGroup]
    smooth_radius: int

    def response_map(self, window: AxisGroup, value_mode: str, subtract: AxisGroup | None = None):
        if self.unit_index is None:
            return [], self.x_groups, self.y_groups
        result = DisplayedRFMap.project(self.data, self.unit_index, window, value_mode,
                                        self.x_groups, self.y_groups, self.smooth_radius, "Gray", subtract)
        return result.values, self.x_groups, self.y_groups

    def temporal_maps(self, time_groups: Sequence[AxisGroup], floor: float):
        if self.unit_index is None:
            return [], [], self.x_groups, self.y_groups
        delay, entropy = self.data.spatial_group_temporal_arrays(
            self.unit_index, self.y_groups, self.x_groups, time_groups,
            smooth_radius=self.smooth_radius, count_floor=max(0.0, float(floor)),
        )
        return _nullable_array_list(delay), _nullable_array_list(entropy), self.x_groups, self.y_groups

    def timeline_frames(self, time_groups: Sequence[AxisGroup], visible_bins: list[int], value_mode: str):
        """Project all visible intervals together with one shared color range."""
        frames = self.data.spatial_group_response_frames(
            self.unit_index, [time_groups[i] for i in visible_bins], value_mode,
            self.y_groups, self.x_groups, smooth_radius=self.smooth_radius,
        )
        finite_values = frames[np.isfinite(frames)]
        high = float(finite_values.max()) if finite_values.size else 0.0
        return {i: _nullable_array_list(frame) for i, frame in zip(visible_bins, frames)}, max(1.0, high)

    def cell_readout(
        self, cell: CellRef, current_range: AxisGroup, subtract: AxisGroup | None,
        time_groups: Sequence[AxisGroup], mode: str, *, showing_temporal_map: bool = False,
    ):
        y_start, _, x_start, _ = cell
        unit = self.unit_index
        x_groups, y_groups = self.x_groups, self.y_groups
        col = next(i for i, (a, b) in enumerate(x_groups) if a <= x_start <= b)
        row = next(i for i, (a, b) in enumerate(y_groups) if a <= y_start <= b)
        yg, xg = y_groups[row], x_groups[col]
        full_range = (0, self.data.n_bins - 1)
        ranges = [current_range, full_range, *([subtract] if subtract is not None else []), *time_groups]
        radius = self.smooth_radius
        if radius:
            # After r smoothing passes only r adjacent displayed bins can
            # influence this pixel. Pool and smooth that same neighbourhood.
            first_row, first_col = max(0, row - radius), max(0, col - radius)
            ys = y_groups[first_row:row + radius + 1]
            xs = x_groups[first_col:col + radius + 1]
            iy, ix = row - first_row, col - first_col
            frames = self.data.spatial_group_response_frames(unit, ranges, mode, ys, xs, smooth_radius=radius)
            values = [float(v) if math.isfinite(v) else None for v in frames[:, iy, ix]]
            # The visible Delay/RGB map and its inspector share one cached projection.
            # Other tabs need only the neighborhood that contributes to this cell.
            if showing_temporal_map:
                ys, xs, iy, ix = y_groups, x_groups, row, col
            delays, entropies = self.data.spatial_group_temporal_arrays(
                unit, ys, xs, time_groups, smooth_radius=radius,
            )
            entropy = float(entropies[iy, ix])
            peak_bin, delay = None, None
            if math.isfinite(delays[iy, ix]):
                delay = float(delays[iy, ix])
                edges = self.data.time_bin_edges
                bounds = [(1000 * edges[start], 1000 * edges[end + 1]) for start, end in time_groups]
                peak_bin = time_group_for_ms(delay, bounds)
        else:
            values = self.data.spatial_group_response_values(unit, yg, xg, ranges, mode)
            metrics = self.data.spatial_group_temporal_metrics(unit, yg, xg, time_groups)
            peak_bin, delay, entropy = metrics.peak_group_index, metrics.delay_ms, metrics.entropy
        response = values[0]
        if subtract is not None:
            baseline = values[2]
            response = response - baseline if response is not None and baseline is not None else None
        return (*yg, *xg), values[-len(time_groups):], response, values[1], (peak_bin, delay, entropy)


def source_time_window(edges_seconds: Sequence[float], requested_start: float, requested_end: float) -> AxisGroup:
    """Snap millisecond controls to two edges enclosing at least one source bin."""
    bin_count = len(edges_seconds) - 1
    edges_ms = [edge * 1000.0 for edge in edges_seconds]
    axis_start, axis_end = edges_ms[0], edges_ms[-1]
    requested_start = max(axis_start, min(axis_end, requested_start))
    requested_end = max(axis_start, min(axis_end, requested_end))
    if requested_start > requested_end:
        requested_start, requested_end = requested_end, requested_start

    start_edge = min(
        range(bin_count),
        key=lambda index: abs(edges_ms[index] - requested_start),
    )
    end_edge = min(
        range(1, bin_count + 1),
        key=lambda index: abs(edges_ms[index] - requested_end),
    )
    if end_edge <= start_edge:
        if requested_start >= axis_end:
            start_edge, end_edge = bin_count - 1, bin_count
        elif requested_end <= axis_start:
            start_edge, end_edge = 0, 1
        else:
            end_edge = min(bin_count, start_edge + 1)
    return start_edge, end_edge - 1


def time_group_for_ms(time_ms: float, bounds: Sequence[tuple[float, float]]) -> int:
    for index, (start_ms, end_ms) in enumerate(bounds):
        if start_ms <= time_ms < end_ms or (
            index == len(bounds) - 1 and time_ms == end_ms
        ):
            return index
    return min(
        range(len(bounds)),
        key=lambda index: abs((bounds[index][0] + bounds[index][1]) / 2.0 - time_ms),
    )


@dataclass(frozen=True)
class TimelineSelection:
    active: int
    start: int
    end: int
    anchor: int | None

    @classmethod
    def click(cls, index: int, extend_from: int | None = None) -> TimelineSelection:
        origin = index if extend_from is None else extend_from
        return cls(index, min(origin, index), max(origin, index), index)

    @classmethod
    def full_axis(cls, group_count: int) -> TimelineSelection:
        return cls(0, 0, max(0, group_count - 1), None)


@dataclass(frozen=True)
class TimelineChartViewModel:
    """Time bounds follow the recorded edges, including negative and uneven bins."""

    bounds_ms: list[tuple[float, float]]
    centers_ms: list[float]
    all_positions: list[float]
    selected_values: list[float | None] | None

    @classmethod
    def for_unit(cls, data: RFMappingData, unit_index: int, groups: Sequence[AxisGroup],
                 value_mode: str, selected_cell: CellRef | None) -> TimelineChartViewModel:
        edges = data.time_bin_edges
        bounds = [(edges[start] * 1000.0, edges[end + 1] * 1000.0) for start, end in groups]
        totals = data.all_positions_timeline_values(unit_index, groups, value_mode)
        selected = None
        if selected_cell is not None:
            y0, y1, x0, x1 = selected_cell
            selected = data.spatial_group_response_values(unit_index, (y0, y1), (x0, x1), groups, value_mode)
        return cls(bounds, [(start + end) / 2.0 for start, end in bounds], totals, selected)
