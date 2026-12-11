"""Resolve a saved page recipe against frozen RF axes, response windows and color limits."""

from __future__ import annotations

import math
from dataclasses import replace

from rfmapping_viewer.constants import INNER_BLANK_ROWS, POLAR_RADIUS_MODES
from rfmapping_viewer.display import format_ms, value_mode_unit
from rfmapping_viewer.figure_composer import FigureViewerSnapshot
from rfmapping_viewer.figure_export import ExportPage, PLOT_KIND_REGISTRY, PlotKind
from rfmapping_viewer.rf_model import RFMappingData

_RF = {PlotKind.RF_CARTESIAN, PlotKind.RF_POLAR}
_DELAY = {PlotKind.DELAY_CARTESIAN, PlotKind.DELAY_POLAR}
_RGB = {PlotKind.RGB_CARTESIAN, PlotKind.RGB_POLAR}
_POLAR = {PlotKind.RF_POLAR, PlotKind.DELAY_POLAR, PlotKind.RGB_POLAR}
_SPATIAL = _RF | _DELAY | _RGB


def _spatial_axes(data, snapshot, *, polar: bool, detailed: bool):
    xs = [(data.x_positions[first] + data.x_positions[last]) / 2 for first, last in snapshot.x_groups]
    ys = [(data.y_positions[first] + data.y_positions[last]) / 2 for first, last in snapshot.y_groups]
    axes = dict(x_values=xs, y_values=ys, x_unit=snapshot.x_unit, y_unit=snapshot.y_unit, show_axes=True,
                palette=snapshot.palette, total_degrees=snapshot.total_degrees)
    if polar:
        # The payload already uses inner-to-outer row order; labels must follow the same permutation.
        order = (sorted(range(len(ys)), key=lambda i: snapshot.y_groups[i][0])
                 if snapshot.polar_radius == POLAR_RADIUS_MODES[0] else reversed(range(len(ys))))
        axes.update(angular_edges_deg=data.spatial_axes.grouped_edges(snapshot.x_groups),
                    y_values=[ys[i] for i in order], inner_blank_rows=INNER_BLANK_ROWS,
                    ring_order="inner_to_outer", reverse_rings=False, clockwise=True)
    elif not detailed and snapshot.square_stimulus:
        if snapshot.y_unit == "°":
            # Display elevation relative to the middle source row even after grouping or flipping.
            origin = data.y_positions[len(data.y_positions) // 2]
            axes.update(y_label="Elevation", y_values=[origin - y for y in ys])
        if snapshot.x_unit == "°" and data.x_positions[0] < 0 and math.isclose(-data.x_positions[0], data.x_positions[-1]):
            axes["x_label"] = "Azimuth"
    return axes


def _plot_options(kind, data, snapshot, shared_rf_scale, shared_waveform_limit):
    if kind in _RF:
        edges = data.time_bin_edges
        start = format_ms(edges[snapshot.rf_source_start] * 1000)
        end = format_ms(edges[snapshot.rf_source_end + 1] * 1000)
        options = {"subtitle": f"{start}–{end} ms" if snapshot.rf_subtract_source_range is None else ""}
        if shared_rf_scale is not None:
            low, high = shared_rf_scale
            options.update(vmin=low, vmax=high, value_unit=value_mode_unit(snapshot.value_mode), show_colorbar=True)
        # Use the host's RF display policy when recording the export manifest.
        # Older API 6 hosts provide the selected palette via the spatial axes.
        options.update(getattr(snapshot, "rf_difference_options", {}))
        return options
    if kind in _DELAY | _RGB:
        start, end = data.time_bin_edges[0] * 1000, data.time_bin_edges[-1] * 1000
        options = {"subtitle": f"{format_ms(start)}–{format_ms(end)} ms"}
        if kind in _RGB:
            options["show_colorbar"] = False
        else:
            options.update(palette="delay", vmin=start, vmax=end, value_unit="ms", show_colorbar=True)
        return options
    if kind is PlotKind.TIMELINE_CURRENT:
        return dict(angular_edges_deg=data.spatial_axes.grouped_edges(snapshot.x_groups),
                    polar=snapshot.timeline_polar, inner_blank_rows=INNER_BLANK_ROWS,
                    palette=snapshot.palette, total_degrees=snapshot.total_degrees,
                    value_unit=value_mode_unit(snapshot.value_mode), time_unit="ms")
    if kind in {PlotKind.HD_LINE, PlotKind.HD_POLAR}:
        return dict(x_unit="°", y_unit="Hz", show_axes=True)
    if kind is PlotKind.PROBE_LAYOUT:
        return dict(coordinate_unit="µm", show_axes=True, show_scale_bar=True)
    if kind is PlotKind.WAVEFORM_LOCAL_AVERAGE:
        options = dict(palette="rdbu_r", value_unit="µV", show_axes=True, show_colorbar=True)
        if shared_waveform_limit is not None:
            limit = abs(float(shared_waveform_limit))
            options.update(vmin=-limit, vmax=limit)
        return options
    return {}


def resolve_pages(data: RFMappingData, snapshot: FigureViewerSnapshot, raw_pages: tuple[ExportPage, ...],
                  shared_rf_scale: tuple[float, float] | None = None, shared_waveform_limit: float | None = None,
                  probe_name: str | None = None) -> tuple[ExportPage, ...]:
    axes = {}
    pages = []
    for page in raw_pages:
        plots = []
        for plot in page.plots:
            kind = plot.kind
            options = dict(plot.options)
            if kind in _SPATIAL:
                key = (kind in _POLAR, page.include_details)
                if key not in axes:
                    axes[key] = _spatial_axes(data, snapshot, polar=key[0], detailed=key[1])
                options.update(axes[key])
            options.update(_plot_options(kind, data, snapshot, shared_rf_scale, shared_waveform_limit))
            title = plot.title or PLOT_KIND_REGISTRY[kind.value].label
            if kind is PlotKind.PROBE_LAYOUT and probe_name is not None:
                title = f"{probe_name} layout"
            plots.append(replace(plot, title=title, options=options))
        pages.append(replace(page, plots=tuple(plots)))
    return tuple(pages)
