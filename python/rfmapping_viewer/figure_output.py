"""Host-side figure preparation for independently installed output workspaces."""
from __future__ import annotations

from collections.abc import Callable, Sequence
from copy import deepcopy
from dataclasses import dataclass, replace
from pathlib import Path
import threading

from rfmapping_viewer.display import value_mode_unit
from rfmapping_viewer.export_inputs import FrozenFileIdentity
from rfmapping_viewer.figure_composer import FigureViewerSnapshot, GUIFigureDataProvider, _figure_provenance_metadata
from rfmapping_viewer.figure_export import (
    ExportPage, ExportPlan, ExportResult, FigureFormat, PillowFigureRenderer, PlotKind,
    export_figures, render_live_preview,
)
from rfmapping_viewer.figure_plot_options import resolve_pages
from rfmapping_viewer.rf_model import RFMappingData


@dataclass(frozen=True)
class PreparedFigurePreview:
    plan: ExportPlan
    provider: GUIFigureDataProvider

    def render(self):
        return render_live_preview(self.plan, self.plan.unit_ids[0], 0, data_provider=self.provider)


@dataclass(frozen=True)
class PreparedFigureExport:
    unit_ids: tuple[int, ...]
    pages: tuple[ExportPage, ...]
    metadata: dict[str, object]
    provider: GUIFigureDataProvider
    _inputs: tuple[FrozenFileIdentity, ...]

    def verify_inputs(self) -> None:
        for source in self._inputs:
            source.verify_path()

    def write(self, format: FigureFormat | str, destination: Path, *, overwrite: bool = False,
              renderer: PillowFigureRenderer | None = None) -> ExportResult:
        self.verify_inputs()
        plan = ExportPlan(format, self.unit_ids, self.pages, destination, metadata=self.metadata)
        return export_figures(plan, data_provider=self.provider, renderer=renderer,
                              overwrite=overwrite, before_publish=self.verify_inputs)


def _inputs(data: RFMappingData) -> tuple[FrozenFileIdentity, ...]:
    hd = (data._hd_tuning_identity,) if data._hd_tuning_identity is not None else ()
    return (data.source_identity, *hd, *data._probe_file_identities, *data._waveform_file_identities)


def _check_cancelled(cancelled: Callable[[], bool] | None) -> None:
    if cancelled is not None and cancelled():
        raise RuntimeError("Figure preparation cancelled")


def _normalized_pages(pages: Sequence[ExportPage], per_unit: bool) -> tuple[ExportPage, ...]:
    return tuple(replace(page, plots=tuple(
        replace(plot, options={**plot.options, "normalize_per_unit": per_unit}) for plot in page.plots
    )) for page in pages)


class FigureOutputSession:
    """One captured document and display selection. Preparation runs off the Tk thread."""
    def __init__(self, data: RFMappingData, snapshot: FigureViewerSnapshot):
        # RF counts are shared. Each session owns its chosen companions and waveform input list.
        self.data = data.figure_data_snapshot()
        self.snapshot = snapshot
        self._preview_lock = threading.Lock()
        self._export_lock = threading.Lock()
        self._preview_provider: GUIFigureDataProvider | None = None
        self._export_provider: GUIFigureDataProvider | None = None
        self._provenance_inputs = ()
        self._provenance = {}
        self._scale_key = None
        self._scales = None

    def with_snapshot(self, snapshot: FigureViewerSnapshot) -> FigureOutputSession:
        """Start a new recipe while in-flight work retains its original settings."""
        return FigureOutputSession(self.data, snapshot)

    def prepare_preview(self, unit_id: int, page: ExportPage,
                        cancelled: Callable[[], bool] | None = None) -> PreparedFigurePreview:
        """Prepare only this unit and page, without hashing files or scanning other units."""
        with self._preview_lock:
            _check_cancelled(cancelled)
            if self._preview_provider is None:
                self._preview_provider = GUIFigureDataProvider(self.data, self.snapshot)
            provider = self._preview_provider
        geometry = provider.probe_geometry
        pages = resolve_pages(self.data, self.snapshot, _normalized_pages((page,), True),
                              probe_name=geometry.probe_name if geometry else None)
        metadata = {"preview": {"unitId": unit_id, "scaling": "per unit"}}
        plan = ExportPlan(FigureFormat.PDF, (unit_id,), pages, Path("rfmap-live-preview.pdf"), metadata=metadata)
        return PreparedFigurePreview(plan, provider)

    def prepare_export(self, unit_ids: Sequence[int], pages: Sequence[ExportPage], *,
                       normalize_per_unit: bool = False,
                       cancelled: Callable[[], bool] | None = None) -> PreparedFigureExport:
        """Freeze a batch's scales and source identities for rendering and atomic publication."""
        units = tuple(unit_ids)
        requested = _normalized_pages(pages, normalize_per_unit)
        kinds = {plot.kind for page in requested for plot in page.plots}
        has_rf = not kinds.isdisjoint((PlotKind.RF_CARTESIAN, PlotKind.RF_POLAR))
        has_waveform = PlotKind.WAVEFORM_LOCAL_AVERAGE in kinds
        with self._export_lock:
            _check_cancelled(cancelled)
            for source in _inputs(self.data):
                source.verify_path()
            if self._export_provider is None:
                self._export_provider = GUIFigureDataProvider(self.data, self.snapshot)
            base = self._export_provider
            if has_waveform:
                self.data.capture_waveform_inputs(units)
            inputs = _inputs(self.data)
            for source in inputs:
                source.verify_path()
            if inputs != self._provenance_inputs:
                self._provenance = _figure_provenance_metadata(self.data, self.snapshot, cancelled)
                self._provenance_inputs = inputs
            # Layout edits preserve the scientific scale calculation. Retain only the last selection.
            key = (units, has_rf, has_waveform, normalize_per_unit, inputs)
            if key != self._scale_key:
                self._scales = self._batch_scales(base, units, has_rf, has_waveform, normalize_per_unit, cancelled)
                self._scale_key = key
            rf_bounds, waveform_limit, scale_metadata = self._scales
            geometry = base.probe_geometry
            resolved = resolve_pages(self.data, self.snapshot, requested, rf_bounds, waveform_limit,
                                     geometry.probe_name if geometry else None)
            prepared = PreparedFigureExport(
                units, resolved, deepcopy({**self._provenance, **scale_metadata}),
                base.with_scales(rf_bounds, waveform_limit), inputs,
            )
            _check_cancelled(cancelled)
            prepared.verify_inputs()
            return prepared

    def _batch_scales(self, provider, units, has_rf, has_waveform, per_unit, cancelled):
        unit = value_mode_unit(self.snapshot.value_mode)
        metadata = {
            "normalization": {
                "perUnit": per_unit, "scope": "each unit" if per_unit else "selected units",
                "values": "original physical units; color limits only",
                "rf": ("symmetric about zero at the maximum absolute difference"
                       if self.snapshot.rf_subtract_source_range is not None else "palette range up to maximum response"),
                "waveform": "symmetric amplitude limits",
            }
        }
        if per_unit:
            scales = []
            for unit_id in units:
                _check_cancelled(cancelled)
                item = {"unitId": unit_id}
                if has_rf:
                    low, high = provider.rf_map(unit_id).bounds
                    item["rf"] = {"vmin": low, "vmax": high, "unit": unit}
                if has_waveform:
                    limit = provider.shared_waveform_amplitude_limit((unit_id,), cancelled)
                    if limit is not None:
                        item["waveform"] = {"vmin": -limit, "vmax": limit, "unit": "µV"}
                scales.append(item)
            metadata["perUnitScales"] = scales
            return None, None, metadata
        rf_bounds = provider.shared_rf_bounds(units, cancelled) if has_rf else None
        if rf_bounds is not None:
            metadata["sharedRFScale"] = {"vmin": rf_bounds[0], "vmax": rf_bounds[1], "unit": unit, "unitIds": list(units)}
        limit = provider.shared_waveform_amplitude_limit(units, cancelled) if has_waveform else None
        if limit is not None:
            metadata["sharedWaveformScale"] = {
                "vmin": -limit, "vmax": limit, "unit": "µV", "unitIds": list(units),
                "baselineEndMs": -0.25, "channelMode": self.snapshot.waveform_channel_mode,
            }
        return rf_bounds, limit, metadata
