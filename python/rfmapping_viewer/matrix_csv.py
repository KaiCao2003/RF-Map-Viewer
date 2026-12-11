"""CSV projection of the displayed RF grid and its source-bin coordinates."""

from __future__ import annotations

from dataclasses import dataclass

from rfmapping_viewer.constants import AxisGroup
from rfmapping_viewer.display import format_ms
from rfmapping_viewer.plot_viewmodel import DisplayedRFMap
from rfmapping_viewer.rf_model import RFMappingData


@dataclass(frozen=True)
class DisplayedMatrixCSV:
    data: RFMappingData
    projection: DisplayedRFMap
    time_resolution_ms: float
    group_range: AxisGroup
    flip_y: bool

    def write(self, writer) -> None:
        data = self.data
        range_start, range_end = self.group_range
        result = self.projection
        matrix = result.values
        range_start_ms, range_end_ms = result.window.bounds_ms
        subtract_start_ms, subtract_end_ms = result.subtract_window.bounds_ms if result.subtract_window else ("", "")
        label = result.window.label(result.value_mode, result.subtract_window)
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
        for display_y, (y_start, y_end) in enumerate(result.y_groups):
            for display_x, (x_start, x_end) in enumerate(result.x_groups):
                occupancy_times = [
                    data.occupancy_time_s[y_idx][x_idx]
                    for y_idx in range(y_start, y_end + 1)
                    for x_idx in range(x_start, x_end + 1)
                ]
                writer.writerow(
                    [
                        result.unit_index,
                        result.unit_id,
                        y_start,
                        y_start + 1,
                        (data.y_positions[y_start] + data.y_positions[y_end]) / 2.0,
                        x_start,
                        x_start + 1,
                        (data.x_positions[x_start] + data.x_positions[x_end]) / 2.0,
                        matrix[display_y][display_x],
                        result.value_mode,
                        result.unit,
                        min(occupancy_times) if occupancy_times else "",
                        max(occupancy_times) if occupancy_times else "",
                        label,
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
                        len(result.x_groups),
                        len(result.y_groups),
                        result.smooth_radius,
                        self.flip_y,
                        result.palette,
                        result.source_path,
                        result.operation,
                        subtract_start_ms,
                        subtract_end_ms,
                    ]
                )
