"""View-ready data for RF maps, time windows and the selected spatial cell."""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Sequence

import numpy as np

from rfmapping_viewer.constants import AxisGroup, CellRef
from rfmapping_viewer.display import _nullable_array_list, subtract_response_matrices
from rfmapping_viewer.rf_model import RFMappingData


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
        windows = [window] if subtract is None else [window, subtract]
        frames = self.data.spatial_group_response_frames(
            self.unit_index, windows, value_mode, self.y_groups, self.x_groups, smooth_radius=self.smooth_radius,
        )
        if subtract is None:
            values = _nullable_array_list(frames[0])
        else:
            values = subtract_response_matrices(frames[0], frames[1])
        return values, self.x_groups, self.y_groups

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
        time_groups: Sequence[AxisGroup], mode: str,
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
            delay_map, entropy_map = self.data.spatial_group_temporal_arrays(
                unit, y_groups, x_groups, time_groups, smooth_radius=radius,
            )
            delay = float(delay_map[row, col]) if math.isfinite(delay_map[row, col]) else None
            peak_bin = None
            if delay is not None:
                edges = self.data.time_bin_edges
                bounds = [(1000.0 * edges[start], 1000.0 * edges[end + 1]) for start, end in time_groups]
                peak_bin = time_group_for_ms(delay, bounds)
            entropy = float(entropy_map[row, col])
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
    selected_values: list[float] | None

    @classmethod
    def for_unit(cls, data: RFMappingData, unit_index: int, groups: Sequence[AxisGroup],
                 value_mode: str, selected_cell: CellRef | None) -> TimelineChartViewModel:
        edges = data.time_bin_edges
        bounds = [(edges[start] * 1000.0, edges[end + 1] * 1000.0) for start, end in groups]
        totals = data.all_positions_timeline_values(unit_index, groups, value_mode)
        selected = None
        if selected_cell is not None:
            y0, y1, x0, x1 = selected_cell
            samples = data.spatial_group_response_values(unit_index, (y0, y1), (x0, x1), groups, value_mode)
            selected = [float(value) if value is not None else 0.0 for value in samples]
        return cls(bounds, [(start + end) / 2.0 for start, end in bounds], totals, selected)
