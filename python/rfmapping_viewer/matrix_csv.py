"""CSV projection of the displayed RF grid and its source-bin coordinates."""

from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Sequence

from rfmapping_viewer.constants import AxisGroup
from rfmapping_viewer.display import format_ms, value_mode_unit
from rfmapping_viewer.rf_model import RFMappingData


@dataclass(frozen=True)
class DisplayedMatrixCSV:
    data: RFMappingData
    unit_index: int
    matrix: Sequence[Sequence[float | None]]
    x_groups: Sequence[AxisGroup]
    y_groups: Sequence[AxisGroup]
    value_mode: str
    matrix_label: str
    time_resolution_ms: float
    group_range: AxisGroup
    time_range_ms: tuple[float, float]
    subtract_range_ms: tuple[float, float] | None
    x_bins: int
    y_bins: int
    smooth_radius: int
    flip_y: bool
    palette: str

    def write(self, writer) -> None:
        data = self.data
        range_start, range_end = self.group_range
        range_start_ms, range_end_ms = self.time_range_ms
        subtract_start_ms, subtract_end_ms = self.subtract_range_ms or ("", "")
        writer.writerow(
            [
                "unit_index",
                "cluster_id",
                "y_index_0based",
                "y_index_matlab",
                "y_position",
                "x_index_0based",
                "x_index_matlab",
                "x_position",
                "value",
                "value_mode",
                "value_unit",
                "occupancy_time_sec_min",
                "occupancy_time_sec_max",
                "mode",
                "display_y_index_0based",
                "source_y_start_0based",
                "source_y_end_0based",
                "source_y_start_matlab",
                "source_y_end_matlab",
                "y_position_start",
                "y_position_end",
                "display_x_index_0based",
                "source_x_start_0based",
                "source_x_end_0based",
                "source_x_start_matlab",
                "source_x_end_matlab",
                "x_position_start",
                "x_position_end",
                "export_space",
                "time_resolution_ms",
                "rf_range_start_group_0based",
                "rf_range_end_group_0based",
                "rf_range_start_ms",
                "rf_range_end_ms",
                "display_x_bins",
                "display_y_bins",
                "smooth_radius",
                "flip_y",
                "palette",
                "source_json",
                "rf_window_operation",
                "rf_subtract_start_ms",
                "rf_subtract_end_ms",
            ]
        )
        for display_y, (y_start, y_end) in enumerate(self.y_groups):
            for display_x, (x_start, x_end) in enumerate(self.x_groups):
                occupancy_times = [
                    data.occupancy_time_s[y_idx][x_idx]
                    for y_idx in range(y_start, y_end + 1)
                    for x_idx in range(x_start, x_end + 1)
                ]
                writer.writerow(
                    [
                        self.unit_index,
                        data.cluster_id(self.unit_index),
                        y_start,
                        y_start + 1,
                        (data.y_positions[y_start] + data.y_positions[y_end]) / 2.0,
                        x_start,
                        x_start + 1,
                        (data.x_positions[x_start] + data.x_positions[x_end]) / 2.0,
                        self.matrix[display_y][display_x],
                        self.value_mode,
                        value_mode_unit(self.value_mode),
                        min(occupancy_times) if occupancy_times else "",
                        max(occupancy_times) if occupancy_times else "",
                        self.matrix_label,
                        display_y,
                        y_start,
                        y_end,
                        y_start + 1,
                        y_end + 1,
                        data.y_positions[y_start],
                        data.y_positions[y_end],
                        display_x,
                        x_start,
                        x_end,
                        x_start + 1,
                        x_end + 1,
                        data.x_positions[x_start],
                        data.x_positions[x_end],
                        "displayed",
                        format_ms(self.time_resolution_ms),
                        range_start,
                        range_end,
                        range_start_ms,
                        range_end_ms,
                        self.x_bins,
                        self.y_bins,
                        self.smooth_radius,
                        self.flip_y,
                        self.palette,
                        data.path,
                        "A - B" if self.subtract_range_ms is not None else "sum",
                        subtract_start_ms,
                        subtract_end_ms,
                    ]
                )
