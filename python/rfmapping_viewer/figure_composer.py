"""Frozen figure inputs and scientific data supplied to output workspaces."""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Callable, Iterable

from rfmapping_viewer.companions import TuningCurveData, probe_name_for_json
from rfmapping_viewer.constants import (
    APP_EDITION,
    APP_VERSION,
    AxisGroup,
    CellRef,
    DEFAULT_HD_DISPLAY_BINS,
    DEFAULT_HD_SMOOTH_SIGMA,
    DEFAULT_TUNING_CURVE_SESSION,
    INNER_BLANK_ROWS,
    POLAR_RADIUS_MODES,
    VALUE_MODE_RATE,
)
from rfmapping_viewer.display import (
    _nullable_array_list,
    format_ms,
    palette_response_range,
    reduce_matrix_xy,
    rf_map_palette,
    rgb_response_color,
    smooth_matrix,
    subtract_response_matrices,
    value_mode_unit,
)
from rfmapping_viewer.export_inputs import _hash_frozen_file
from rfmapping_viewer.figure_export import PlotKind, PlotSpec, shared_scalar_scale
from rfmapping_viewer.rf_model import RFMappingData
from rfmapping_viewer.settings import normalize_hd_bin_count

if TYPE_CHECKING:
    import tkinter as tk
    from rfmapping_gui import RFMViewer


def _rf_figure_axes(data: RFMappingData) -> tuple[str, str, float | None, bool]:
    axes = data.spatial_axes
    return axes.x_unit, axes.y_unit, axes.span, axes.square_stimulus


@dataclass(frozen=True)
class FigureViewerSnapshot:
    """Immutable viewer settings used by preview and final figure rendering."""

    value_mode: str
    rf_source_start: int
    rf_source_end: int
    time_groups: tuple[AxisGroup, ...]
    x_groups: tuple[AxisGroup, ...]
    y_groups: tuple[AxisGroup, ...]
    smooth_radius: int
    palette: str
    polar_radius: str
    timeline_polar: bool
    selected_cell: CellRef | None
    total_degrees: float | None
    timeline_range_start: int = 0
    timeline_range_end: int = -1
    timeline_active_bin: int = 0
    hd_display_bins: int = DEFAULT_HD_DISPLAY_BINS
    hd_smoothing: bool = True
    hd_smooth_sigma: float = DEFAULT_HD_SMOOTH_SIGMA
    tuning_curve_session: int = DEFAULT_TUNING_CURVE_SESSION
    unit_filter_enabled: bool = False
    zero_bin_threshold: int = 1
    visible_unit_ids: tuple[int, ...] | None = None
    roi_name: str = "ROI"
    only_adn: bool = False
    adn_unit_ids: tuple[int, ...] = ()
    waveform_channel_mode: str = "same_x_column"

    rf_subtract_source_range: AxisGroup | None = None
    include_details: bool = True
    x_unit: str = ""
    y_unit: str = ""
    square_stimulus: bool = False

    @property
    def rf_palette(self) -> str:
        return rf_map_palette(self.palette, self.rf_subtract_source_range is not None)

    @property
    def rf_difference_options(self) -> dict[str, object]:
        if self.rf_subtract_source_range is None:
            return {}
        return {
            "palette": self.rf_palette, "value_unit": f"Δ {value_mode_unit(self.value_mode)}",
            "missing_color": "#e6e8eb", "hatch_missing": True,
        }

    @classmethod
    def capture(cls, viewer: RFMViewer) -> FigureViewerSnapshot:
        source_start, source_end = viewer._source_bins_for_time_controls()
        timeline_range_start, timeline_range_end = viewer._display_range_indices()
        x_unit, y_unit, total_degrees, square_stimulus = _rf_figure_axes(viewer.data)
        return cls(
            value_mode=viewer.value_mode_var.get(),
            rf_source_start=source_start,
            rf_source_end=source_end,
            rf_subtract_source_range=viewer._rf_subtraction_range(),
            time_groups=tuple(viewer._time_groups()),
            x_groups=tuple(viewer._x_groups()),
            y_groups=tuple(viewer._display_y_groups()),
            smooth_radius=viewer._smooth_radius(),
            palette=viewer.palette_var.get(),
            polar_radius=viewer.polar_radius_var.get(),
            timeline_polar=bool(viewer.polar_layout_var.get()),
            selected_cell=viewer.selected_cell,
            total_degrees=total_degrees,
            x_unit=x_unit,
            y_unit=y_unit,
            square_stimulus=square_stimulus,
            timeline_range_start=timeline_range_start,
            timeline_range_end=timeline_range_end,
            timeline_active_bin=max(
                0,
                min(len(viewer._time_groups()) - 1, int(viewer.bin_var.get())),
            ),
            hd_display_bins=normalize_hd_bin_count(
                viewer.tuning_display_bins_var.get()
            ),
            hd_smoothing=bool(viewer.tuning_smoothing_var.get()),
            hd_smooth_sigma=float(viewer.tuning_smooth_sigma_var.get()),
            tuning_curve_session=int(viewer.settings.tuning_curve_session),
            unit_filter_enabled=bool(
                viewer.settings.rf_filter_units_with_zero_bins
            ),
            zero_bin_threshold=int(viewer.settings.rf_zero_bin_threshold),
            visible_unit_ids=tuple(viewer._exportable_unit_ids()),
            roi_name=viewer.roi_name,
            only_adn=bool(viewer.only_adn_var.get()),
            adn_unit_ids=tuple(sorted(viewer.adn_unit_ids)),
            waveform_channel_mode=viewer.waveform_channel_mode_var.get(),
        )


class GUIFigureDataProvider:
    """Prepare every registered figure without mutating the live viewer."""

    def __init__(
        self,
        data: RFMappingData,
        snapshot: FigureViewerSnapshot,
        *,
        shared_rf_scale: tuple[float, float] | None = None,
        shared_waveform_limit: float | None = None,
        response_cache: dict[
            tuple[object, ...], list[list[float | None]]
        ]
        | None = None,
        response_cache_lock: threading.Lock | None = None,
    ):
        self.data = data
        self.snapshot = snapshot
        self.shared_rf_scale = shared_rf_scale
        self.shared_waveform_limit = shared_waveform_limit
        self._response_cache = response_cache if response_cache is not None else {}
        self._response_cache_lock = (
            response_cache_lock
            if response_cache_lock is not None
            else threading.Lock()
        )
        self._temporal_cache: dict[
            tuple[int, bool],
            tuple[list[list[float | None]], list[list[float | None]]],
        ] = {}
        self._temporal_cache_lock = threading.Lock()
        # Capture companion geometry with the same source-session object used
        # for every other plot.  A non-modal composer must not start reading a
        # different CSV after the parent viewer switches JSON documents.
        self.probe_geometry = data.probe_geometry()
        self.probe_geometry_error = data.probe_geometry_error
        self.hd_tuning = data.hd_tuning(snapshot.tuning_curve_session)
        self.hd_tuning_error = data.hd_tuning_error
        self.waveform_store = data.waveform_store()
        self.waveform_error = data.waveform_error

    def __call__(self, unit_id: int, template: PlotSpec) -> PlotSpec:
        try:
            unit_idx = self.data.rf_map_by_unit_id(unit_id).unit_index
        except KeyError:
            return replace(
                template,
                data={"unavailable": f"Unit {unit_id} is unavailable in this RF dataset."},
            )

        kind = template.kind
        if self.snapshot.total_degrees is None and (
            kind in {PlotKind.RF_POLAR, PlotKind.DELAY_POLAR, PlotKind.RGB_POLAR}
            or (kind is PlotKind.TIMELINE_CURRENT and self.snapshot.timeline_polar)
        ):
            return replace(
                template,
                data={"unavailable": "Polar view needs an angular calibration for X."},
                options={**template.options, "unavailable_label": "No angular calibration"},
            )
        options = dict(template.options)
        options.setdefault("palette", self.snapshot.palette)
        options.setdefault("total_degrees", self.snapshot.total_degrees)
        if kind in {
            PlotKind.RF_POLAR,
            PlotKind.DELAY_POLAR,
            PlotKind.RGB_POLAR,
            PlotKind.TIMELINE_CURRENT,
        }:
            options.setdefault("inner_blank_rows", INNER_BLANK_ROWS)
            options.setdefault("angular_edges_deg", self.data.spatial_axes.grouped_edges(self.snapshot.x_groups))
        if kind in {PlotKind.RF_CARTESIAN, PlotKind.RF_POLAR}:
            payload = self._rf_matrix(unit_idx, polar=kind is PlotKind.RF_POLAR)
            bounds = self.shared_rf_scale
            if options.get("normalize_per_unit", False):
                bounds = palette_response_range(payload, self.snapshot.rf_palette)
                options["vmin"], options["vmax"] = bounds
            if self.snapshot.rf_subtract_source_range is not None:
                options.update(self.snapshot.rf_difference_options)
                if bounds is None:
                    bounds = palette_response_range(payload, self.snapshot.rf_palette)
                options["vmin"], options["vmax"] = bounds
                edges = self.data.time_bin_edges
                a_start, a_end = self.snapshot.rf_source_start, self.snapshot.rf_source_end
                b_start, b_end = self.snapshot.rf_subtract_source_range
                expression = (
                    f"({format_ms(edges[a_start] * 1000)}–{format_ms(edges[a_end + 1] * 1000)} ms) − "
                    f"({format_ms(edges[b_start] * 1000)}–{format_ms(edges[b_end + 1] * 1000)} ms)"
                )
                subtitle = str(options.get("subtitle", "")).strip()
                options["subtitle"] = f"{expression} · {subtitle}" if subtitle else expression
            elif bounds is not None:
                options.setdefault("vmin", bounds[0])
                options.setdefault("vmax", bounds[1])
            options.setdefault("value_unit", value_mode_unit(self.snapshot.value_mode))
            options.setdefault("show_colorbar", True)
        elif kind in {PlotKind.DELAY_CARTESIAN, PlotKind.DELAY_POLAR}:
            options["palette"] = "delay"
            options["vmin"] = self.data.time_bin_edges[0] * 1000.0
            options["vmax"] = self.data.time_bin_edges[-1] * 1000.0
            payload = self._delay_matrix(unit_idx, polar=kind is PlotKind.DELAY_POLAR)
        elif kind in {PlotKind.RGB_CARTESIAN, PlotKind.RGB_POLAR}:
            payload = self._rgb_matrix(unit_idx, polar=kind is PlotKind.RGB_POLAR)
            options.setdefault("rgb_bytes", True)
            options.setdefault("missing_color", "#e6e8eb")
            options.setdefault("hatch_missing", True)
        elif kind is PlotKind.TIMELINE_CURRENT:
            options["polar"] = self.snapshot.timeline_polar
            payload = self._timeline_payload(unit_idx)
        elif kind in {PlotKind.HD_LINE, PlotKind.HD_POLAR}:
            payload = self._hd_payload(unit_id)
        elif kind is PlotKind.PROBE_LAYOUT:
            options.setdefault("coordinate_unit", "µm")
            payload = self._probe_payload(unit_id)
            if self.probe_geometry is not None:
                template = replace(
                    template,
                    title=f"{self.probe_geometry.probe_name} layout",
                )
        elif kind is PlotKind.WAVEFORM_LOCAL_AVERAGE:
            payload = self._waveform_payload(unit_id)
            options["palette"] = "rdbu_r"
            options["value_unit"] = "µV"
            options["show_colorbar"] = True
            if "unavailable" not in payload:
                local_limit = float(payload["amplitude_limit_uv"])
                limit = (
                    self.shared_waveform_limit
                    if self.shared_waveform_limit is not None
                    and not options.get("normalize_per_unit", False)
                    else local_limit
                )
                options["vmin"] = -abs(float(limit))
                options["vmax"] = abs(float(limit))
        else:
            payload = {"unavailable": f"Unsupported figure kind: {kind.value}"}
        if kind in {PlotKind.RF_CARTESIAN, PlotKind.DELAY_CARTESIAN, PlotKind.RGB_CARTESIAN}:
            options.setdefault(
                "x_values",
                [
                    (self.data.x_positions[start] + self.data.x_positions[end]) / 2.0
                    for start, end in self.snapshot.x_groups
                ],
            )
            options.setdefault(
                "y_values",
                [
                    (self.data.y_positions[start] + self.data.y_positions[end]) / 2.0
                    for start, end in self.snapshot.y_groups
                ],
            )
            options.setdefault("x_unit", self.snapshot.x_unit)
            options.setdefault("y_unit", self.snapshot.y_unit)
            options.setdefault("show_axes", True)
        if kind in {PlotKind.DELAY_CARTESIAN, PlotKind.DELAY_POLAR}:
            options.setdefault("value_unit", "ms")
            options.setdefault("show_colorbar", True)
        return replace(template, data=payload, options=options)

    def shared_rf_bounds(
        self,
        unit_ids: Iterable[int],
        cancelled: Callable[[], bool] | None = None,
    ) -> tuple[float, float]:
        matrices = []
        for unit_id in unit_ids:
            if cancelled is not None and cancelled():
                raise RuntimeError("Preview superseded by a newer recipe")
            unit_idx = self.data.rf_map_by_unit_id(int(unit_id)).unit_index
            matrices.append(self._rf_matrix(unit_idx, polar=False))
        bounds = shared_scalar_scale(matrices)
        low, high = float(bounds["vmin"]), float(bounds["vmax"])
        if self.snapshot.rf_subtract_source_range is not None:
            return palette_response_range([[low, high]], self.snapshot.rf_palette)
        # Colored RF plots use a zero baseline on screen as well as in exports.
        if self.snapshot.palette != "Gray":
            low = 0.0
            if high <= 0.0:
                high = 1.0
        return low, high

    def shared_waveform_amplitude_limit(
        self,
        unit_ids: Iterable[int],
        cancelled: Callable[[], bool] | None = None,
    ) -> float | None:
        limit = 0.0
        found = False
        for unit_id in unit_ids:
            if cancelled is not None and cancelled():
                raise RuntimeError("Preview superseded by a newer recipe")
            try:
                payload = self.data.waveform_payload(
                    int(unit_id), self.snapshot.waveform_channel_mode
                )
            except (OSError, ValueError):
                continue
            limit = max(limit, float(payload.amplitude_limit_uv))
            found = True
        return limit if found else None

    def _prepare(
        self,
        matrix: list[list[float | None]],
        *,
        polar: bool,
    ) -> list[list[float | None]]:
        prepared = reduce_matrix_xy(
            matrix,
            list(self.snapshot.y_groups),
            list(self.snapshot.x_groups),
        )
        prepared = smooth_matrix(prepared, self.snapshot.smooth_radius)
        if not polar:
            return prepared
        if self.snapshot.polar_radius == POLAR_RADIUS_MODES[0]:
            ring_rows = sorted(
                range(len(self.snapshot.y_groups)),
                key=lambda index: self.snapshot.y_groups[index][0],
            )
        else:
            ring_rows = list(range(len(prepared) - 1, -1, -1))
        return [prepared[index] for index in ring_rows]

    def _rf_matrix(self, unit_idx: int, *, polar: bool) -> list[list[float | None]]:
        matrix = self._grouped_response_matrix(
            unit_idx,
            self.snapshot.rf_source_start,
            self.snapshot.rf_source_end,
            polar=polar,
        )
        if self.snapshot.rf_subtract_source_range is not None:
            baseline = self._grouped_response_matrix(
                unit_idx, *self.snapshot.rf_subtract_source_range, polar=polar,
            )
            matrix = subtract_response_matrices(matrix, baseline)
        return matrix

    def _polarize_grouped(
        self,
        matrix: list[list[float | None]],
        *,
        polar: bool,
    ) -> list[list[float | None]]:
        if not polar:
            return matrix
        if self.snapshot.polar_radius == POLAR_RADIUS_MODES[0]:
            ring_rows = sorted(
                range(len(self.snapshot.y_groups)),
                key=lambda index: self.snapshot.y_groups[index][0],
            )
        else:
            ring_rows = list(range(len(matrix) - 1, -1, -1))
        return [matrix[index] for index in ring_rows]

    def _grouped_response_matrix(
        self,
        unit_idx: int,
        source_start: int,
        source_end: int,
        *,
        polar: bool,
    ) -> list[list[float | None]]:
        """Pool count/exposure observations before spatial smoothing."""

        normalized = self.data._normalized_time_groups(
            [(source_start, source_end)]
        )[0]
        key = (
            int(unit_idx),
            normalized[0],
            normalized[1],
            self.snapshot.value_mode,
            tuple(self.snapshot.y_groups),
            tuple(self.snapshot.x_groups),
            int(self.snapshot.smooth_radius),
            bool(polar),
            self.snapshot.polar_radius if polar else None,
        )
        with self._response_cache_lock:
            cached = self._response_cache.get(key)
        if cached is not None:
            return cached

        if polar:
            matrix = self._polarize_grouped(
                self._grouped_response_matrix(
                    unit_idx,
                    normalized[0],
                    normalized[1],
                    polar=False,
                ),
                polar=True,
            )
        else:
            frames = self.data.spatial_group_response_frames(
                unit_idx,
                [normalized],
                self.snapshot.value_mode,
                self.snapshot.y_groups,
                self.snapshot.x_groups,
                smooth_radius=self.snapshot.smooth_radius,
            )
            matrix = _nullable_array_list(frames[0])
        with self._response_cache_lock:
            existing = self._response_cache.setdefault(key, matrix)
        return existing

    def _delay_raw(self, unit_idx: int) -> list[list[float | None]]:
        unit = self.data.rf_map(unit_idx).spike_counts
        metrics = self.data.metrics(unit_idx)
        result: list[list[float | None]] = []
        for y_idx in range(self.data.n_y):
            row: list[float | None] = []
            for x_idx in range(self.data.n_x):
                if metrics.total[y_idx][x_idx] <= 0:
                    row.append(None)
                    continue
                hist = unit[y_idx, x_idx]
                grouped = [
                    float(hist[start : end + 1].sum())
                    for start, end in self.snapshot.time_groups
                ]
                if not grouped or max(grouped) <= 0:
                    row.append(None)
                    continue
                peak = max(range(len(grouped)), key=grouped.__getitem__)
                start, end = self.snapshot.time_groups[peak]
                row.append(
                    (
                        self.data.time_bin_edges[start]
                        + self.data.time_bin_edges[end + 1]
                    )
                    * 500.0
                )
            result.append(row)
        return result

    def _delay_matrix(self, unit_idx: int, *, polar: bool) -> list[list[float | None]]:
        delay, _entropy = self._grouped_temporal_matrices(unit_idx, polar=polar)
        return delay

    def _grouped_temporal_matrices(
        self,
        unit_idx: int,
        *,
        polar: bool,
    ) -> tuple[list[list[float | None]], list[list[float | None]]]:
        key = (int(unit_idx), bool(polar))
        with self._temporal_cache_lock:
            cached = self._temporal_cache.get(key)
        if cached is not None:
            return cached
        if polar:
            delay, entropy = self._grouped_temporal_matrices(
                unit_idx,
                polar=False,
            )
            result = (
                self._polarize_grouped(delay, polar=True),
                self._polarize_grouped(entropy, polar=True),
            )
        else:
            delay_values, entropy_values = self.data.spatial_group_temporal_arrays(
                unit_idx,
                self.snapshot.y_groups,
                self.snapshot.x_groups,
                self.snapshot.time_groups,
                smooth_radius=self.snapshot.smooth_radius,
            )
            result = (
                _nullable_array_list(delay_values),
                _nullable_array_list(entropy_values),
            )
        with self._temporal_cache_lock:
            return self._temporal_cache.setdefault(key, result)

    def _rgb_matrix(self, unit_idx: int, *, polar: bool) -> list[list[tuple[int, int, int] | None]]:
        response = self._grouped_response_matrix(
            unit_idx,
            0,
            self.data.n_bins - 1,
            polar=polar,
        )
        delay, entropy = self._grouped_temporal_matrices(unit_idx, polar=polar)
        response_values = [
            float(value)
            for row in response
            for value in row
            if value is not None and math.isfinite(float(value))
        ]
        response_high = max(response_values, default=0.0)
        max_response = max(response_high, 1.0)
        delay_start = self.data.time_bin_edges[0] * 1000.0
        delay_end = self.data.time_bin_edges[-1] * 1000.0
        delay_span = max(delay_end - delay_start, 1.0)
        return [
            [
                rgb_response_color(
                    value, delay[y_idx][x_idx], entropy[y_idx][x_idx],
                    max_response, delay_start, delay_span,
                )
                for x_idx, value in enumerate(row)
            ]
            for y_idx, row in enumerate(response)
        ]

    def _all_positions_timeline(self, unit_idx: int) -> list[float]:
        return self.data.all_positions_timeline_values(
            unit_idx,
            self.snapshot.time_groups,
            self.snapshot.value_mode,
        )

    def _selected_timeline(self, unit_idx: int) -> list[float] | None:
        if self.snapshot.selected_cell is None:
            return None
        y_start, y_end, x_start, x_end = self.snapshot.selected_cell
        values = self.data.spatial_group_response_values(
            unit_idx,
            (y_start, y_end),
            (x_start, x_end),
            self.snapshot.time_groups,
            self.snapshot.value_mode,
        )
        return [float(value) if value is not None else 0.0 for value in values]

    def _timeline_payload(self, unit_idx: int) -> dict[str, object]:
        frame_values = self.data.spatial_group_response_frames(
            unit_idx,
            self.snapshot.time_groups,
            self.snapshot.value_mode,
            self.snapshot.y_groups,
            self.snapshot.x_groups,
            smooth_radius=self.snapshot.smooth_radius,
        )
        if self.snapshot.timeline_polar:
            if self.snapshot.polar_radius == POLAR_RADIUS_MODES[0]:
                ring_rows = sorted(
                    range(len(self.snapshot.y_groups)),
                    key=lambda index: self.snapshot.y_groups[index][0],
                )
            else:
                ring_rows = list(range(len(self.snapshot.y_groups) - 1, -1, -1))
            frame_values = frame_values[:, ring_rows, :]
        frames = _nullable_array_list(frame_values)
        times = [
            (
                self.data.time_bin_edges[start]
                + self.data.time_bin_edges[end + 1]
            )
            * 500.0
            for start, end in self.snapshot.time_groups
        ]
        group_count = len(self.snapshot.time_groups)
        selection_start = max(
            0,
            min(group_count - 1, int(self.snapshot.timeline_range_start)),
        )
        requested_end = self.snapshot.timeline_range_end
        selection_end = (
            group_count - 1
            if requested_end < 0
            else max(selection_start, min(group_count - 1, int(requested_end)))
        )
        time_edges = [
            self.data.time_bin_edges[start] * 1000.0
            for start, _end in self.snapshot.time_groups
        ]
        if self.snapshot.time_groups:
            time_edges.append(
                self.data.time_bin_edges[self.snapshot.time_groups[-1][1] + 1] * 1000.0
            )
        return {
            "times": times,
            "time_edges": time_edges,
            "time_unit": "ms",
            "value_unit": value_mode_unit(self.snapshot.value_mode),
            "totals": self._all_positions_timeline(unit_idx),
            "selected": self._selected_timeline(unit_idx),
            "frames": frames,
            "selection_start_index": selection_start,
            "selection_end_index": selection_end,
            "active_index": max(
                0,
                min(group_count - 1, int(self.snapshot.timeline_active_bin)),
            ),
        }

    def _hd_payload(self, unit_id: int) -> dict[str, object]:
        tuning = self.hd_tuning
        if tuning is None:
            detail = self.hd_tuning_error
            return {
                "unavailable": (
                    f"HD tuning data could not be loaded: {detail}"
                    if detail
                    else "No companion HD tuning JSON was found for this RF dataset."
                )
            }
        if isinstance(tuning, TuningCurveData):
            processed = tuning.processed_for(
                unit_id,
                self.snapshot.hd_display_bins,
                smoothing=self.snapshot.hd_smoothing,
                sigma=self.snapshot.hd_smooth_sigma,
            )
            if processed is None:
                return {"unavailable": f"HD tuning is unavailable for unit {unit_id}."}
            angles, rates = processed
            return {"angles_deg": list(angles), "rates": list(rates)}
        try:
            curve = tuning.processed_curve(
                unit_id,
                display_bins=self.snapshot.hd_display_bins,
                smoothing=self.snapshot.hd_smoothing,
                sigma=self.snapshot.hd_smooth_sigma,
            )
        except KeyError:
            return {"unavailable": f"HD tuning is unavailable for unit {unit_id}."}
        return {
            "angles_deg": curve.angles_deg.tolist(),
            "rates": curve.rates_hz.tolist(),
        }

    def _probe_payload(self, unit_id: int) -> dict[str, object]:
        geometry = self.probe_geometry
        if geometry is None:
            detail = self.probe_geometry_error
            return {
                "unavailable": (
                    f"Probe geometry could not be loaded: {detail}"
                    if detail
                    else "No companion positions.csv was found for this RF dataset."
                )
            }
        selected_unit = next(
            (unit for unit in geometry.units if unit.unit_id == unit_id),
            None,
        )
        if selected_unit is None:
            return {
                "unavailable": (
                    f"Probe position is unavailable for RF unit {unit_id}; "
                    "the selected unit is absent from positions.csv."
                )
            }
        missing_position = (
            selected_unit.x_um is None and selected_unit.y_um is None
        )
        points: list[dict[str, object]] = [
            {
                "x": channel.x_um,
                "y": channel.y_um,
                "label": "",
                "color": "#94a3b8",
            }
            for channel in geometry.channels
        ]
        # A Probe plot belongs to one output page and therefore one unit. Keep
        # physical channels as spatial context, but never leak markers for the
        # other selected/exported units onto this page.
        if not missing_position:
            if selected_unit.x_um is None or selected_unit.y_um is None:
                raise ValueError(
                    f"Probe position for unit {unit_id} is incomplete"
                )
            points.append(
                {
                    "x": selected_unit.x_um,
                    "y": selected_unit.y_um,
                    "label": str(selected_unit.unit_id),
                    "color": "#dc2626",
                }
            )
        if not points and not missing_position:
            return {"unavailable": "Probe geometry contains no channels or units."}
        return {
            "points": points,
            **({"missingPosition": True} if missing_position else {}),
        }

    def _waveform_payload(self, unit_id: int) -> dict[str, object]:
        if self.waveform_store is None:
            detail = self.waveform_error
            return {
                "unavailable": (
                    f"Waveform artifact could not be loaded: {detail}"
                    if detail
                    else "No companion waveform artifact was found for this RF dataset."
                )
            }
        try:
            return self.data.waveform_plot_payload(
                int(unit_id), self.snapshot.waveform_channel_mode
            )
        except (OSError, ValueError) as exc:
            return {"unavailable": str(exc)}


def _figure_snapshot_metadata(data: RFMappingData, snapshot: FigureViewerSnapshot) -> dict[str, object]:
    visible_unit_ids = (
        tuple(int(unit_id) for unit_id in data.unit_pool)
        if snapshot.visible_unit_ids is None
        else snapshot.visible_unit_ids
    )
    filter_rules = []
    if snapshot.unit_filter_enabled:
        filter_rules.append("hide when zero-bin count is greater than or equal to threshold")
    if snapshot.only_adn:
        filter_rules.append(f"keep only saved {snapshot.roi_name} unit IDs for this probe")
    return {
        "valueMode": snapshot.value_mode,
        "valueUnit": value_mode_unit(snapshot.value_mode),
        "rfSourceBins": [snapshot.rf_source_start, snapshot.rf_source_end],
        "rfWindowOperation": "A - B" if snapshot.rf_subtract_source_range is not None else "sum",
        "rfNegativeDifference": "preserved" if snapshot.rf_subtract_source_range is not None else None,
        "rfPalette": snapshot.rf_palette,
        "rfSubtractSourceBins": (
            list(snapshot.rf_subtract_source_range)
            if snapshot.rf_subtract_source_range is not None else None
        ),
        "rfSubtractTimeRangeMs": (
            [data.time_bin_edges[snapshot.rf_subtract_source_range[0]] * 1000.0,
             data.time_bin_edges[snapshot.rf_subtract_source_range[1] + 1] * 1000.0]
            if snapshot.rf_subtract_source_range is not None else None
        ),
        "rfTimeRangeMs": [
            data.time_bin_edges[snapshot.rf_source_start] * 1000.0,
            data.time_bin_edges[snapshot.rf_source_end + 1] * 1000.0,
        ],
        "timeBinEdgesMs": [edge * 1000.0 for edge in data.time_bin_edges],
        "timeGroups": [list(group) for group in snapshot.time_groups],
        "xPositions": list(data.x_positions),
        "yPositions": list(data.y_positions),
        "xUnits": snapshot.x_unit,
        "yUnits": snapshot.y_unit,
        "xGroups": [list(group) for group in snapshot.x_groups],
        "yGroups": [list(group) for group in snapshot.y_groups],
        "smoothRadius": snapshot.smooth_radius,
        "palette": snapshot.palette,
        "polarRadius": snapshot.polar_radius,
        "timelinePolar": snapshot.timeline_polar,
        "timelineRange": [snapshot.timeline_range_start, snapshot.timeline_range_end],
        "timelineActiveBin": snapshot.timeline_active_bin,
        "tuningCurveSession": snapshot.tuning_curve_session,
        "waveformChannelMode": snapshot.waveform_channel_mode,
        "totalDegrees": snapshot.total_degrees,
        "selectedCell": list(snapshot.selected_cell) if snapshot.selected_cell is not None else None,
        "occupancyTimeSecAvailable": True,
        "occupancyTimeSecSize": [data.n_y, data.n_x],
        "rateNormalization": (
            "presentation_count_time" if snapshot.value_mode == VALUE_MODE_RATE else "none"
        ),
        "stimulusPresentationCountsAvailable": data.presentation_counts is not None,
        "unitFilter": {
            "enabled": snapshot.unit_filter_enabled or snapshot.only_adn,
            "rfZeroBinFilterEnabled": snapshot.unit_filter_enabled,
            "zeroSpikeSpatialBinThreshold": snapshot.zero_bin_threshold,
            "spatialBinCount": data.spatial_bin_count,
            "comparison": "; ".join(filter_rules) or "none",
            "visibleUnitIds": list(visible_unit_ids),
            "excludedUnitIds": [
                int(unit_id)
                for unit_id in data.unit_pool
                if int(unit_id) not in visible_unit_ids
            ],
        },
        "roiFilter": {
            "name": snapshot.roi_name,
            "enabled": snapshot.only_adn,
            "unitIds": list(snapshot.adn_unit_ids),
            "probe": probe_name_for_json(data.path),
        },
    }


def _figure_provenance_metadata(
    data: RFMappingData,
    snapshot: FigureViewerSnapshot,
    cancelled: Callable[[], bool] | None = None,
) -> dict[str, object]:
    source_hash = _hash_frozen_file(data.source_identity, cancelled)
    companions: list[dict[str, object]] = []
    for kind, identities in (
        ("headDirection", (data._hd_tuning_identity,) if data._hd_tuning_identity else ()),
        ("probeGeometry", data._probe_file_identities),
        ("waveform", data._waveform_file_identities),
    ):
        for identity in identities:
            companions.append({"kind": kind, **identity.metadata(_hash_frozen_file(identity, cancelled))})
    return {
        "provenanceVersion": 1,
        "application": {
            "name": "RF Map Viewer",
            "version": APP_VERSION,
            "edition": APP_EDITION,
        },
        "source": data.source_identity.metadata(source_hash),
        "snapshot": _figure_snapshot_metadata(data, snapshot),
        "companions": companions,
        "companionStatus": {
            "headDirection": "available" if data._hd_tuning is not None else (data._hd_tuning_error or "unavailable"),
            "probeGeometry": "available" if data._probe_geometry is not None else (data._probe_geometry_error or "unavailable"),
            "waveform": "available" if data._waveform_store is not None else (data._waveform_error or "unavailable"),
        },
        "renderingContract": {
            "preview": "same-page-renderer",
            "svg": "lossless PNG embedded in SVG; plot primitives are not vector paths",
        },
    }


@dataclass(frozen=True)
class FigureOutputRequest:
    """One document's frozen inputs for an independently installed output workspace."""

    parent: tk.Misc
    application_root: tk.Tk
    data: RFMappingData
    snapshot: FigureViewerSnapshot
    current_unit_id: int | None
    initial_plot_kind: PlotKind

    @classmethod
    def capture(cls, viewer: RFMViewer) -> FigureOutputRequest:
        tab = viewer._active_tab_key()
        polar = bool(viewer.polar_layout_var.get())
        if tab == "delay":
            if viewer.rgb_mode_var.get():
                plot = PlotKind.RGB_POLAR if polar else PlotKind.RGB_CARTESIAN
            else:
                plot = PlotKind.DELAY_POLAR if polar else PlotKind.DELAY_CARTESIAN
        elif tab in {"rf", "results"}:
            plot = PlotKind.RF_POLAR if polar else PlotKind.RF_CARTESIAN
        else:
            plot = PlotKind.TIMELINE_CURRENT
        return cls(viewer, viewer._app_root, viewer.data.figure_data_snapshot(),
                   FigureViewerSnapshot.capture(viewer), viewer._selected_unit_id_value(), plot)
