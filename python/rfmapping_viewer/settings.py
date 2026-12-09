"""Persistent viewer preferences and validation."""

from __future__ import annotations

import json
import math
import os
import re
import sys
import tempfile
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Mapping

from rfmapping_viewer.rf_results import (
    DEFAULT_RF_RESULT_LAYOUT_PATTERN,
    validate_rf_result_layout_pattern,
)

from rfmapping_viewer.constants import (
    DEFAULT_HD_DISPLAY_BINS,
    DEFAULT_HD_SMOOTH_SIGMA,
    DEFAULT_RF_SUM_END_MS,
    DEFAULT_RF_SUM_START_MS,
    DEFAULT_TUNING_CURVE_SESSION,
    HD_BIN_DIVISORS,
    HD_RAW_BIN_COUNT,
    PALETTES,
    PAIR_SYNC_ALL_FIELDS,
    POLAR_RADIUS_MODES,
    SETTINGS_SCHEMA_VERSION,
    TUNING_LAYOUTS,
    TUNING_PLOT_MODES,
    VALUE_MODES,
    VALUE_MODE_RATE,
    VIEWER_TABS,
    WAVEFORM_CHANNEL_MODES,
    WINDOW_SYNC_OPTIONS,
)


RF_RESULT_OVERLAY_MODES = ("None", "2D", "1D", "Both")
RF_RESULT_OVERLAY_POLARITIES = ("excitatory", "inhibitory")
RF_RESULT_OVERLAY_STYLES = ("Individual bins", "Region outlines")
RF_RESULT_OVERLAY_LAYERS = (
    "excitatory_2d", "excitatory_1d", "inhibitory_2d", "inhibitory_1d",
)


def _overlay_layers(value, default=()) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return default
    return tuple(layer for layer in RF_RESULT_OVERLAY_LAYERS if layer in value)


@dataclass(frozen=True)
class SyncOverlayLayers:
    bar: tuple[str, ...] = ("excitatory_1d", "inhibitory_1d")
    square: tuple[str, ...] = ("excitatory_2d", "inhibitory_2d")

    @classmethod
    def from_mapping(cls, value: object) -> SyncOverlayLayers:
        defaults = cls()
        if not isinstance(value, Mapping):
            return defaults
        return cls(_overlay_layers(value.get("bar"), defaults.bar),
                   _overlay_layers(value.get("square"), defaults.square))


def is_hex_color(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value) is not None


def viewer_settings_path(
    *,
    platform: str | None = None,
    environ: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    """Return the per-user settings path without requiring a GUI."""

    platform = sys.platform if platform is None else platform
    environ = os.environ if environ is None else environ
    home = Path.home() if home is None else Path(home)
    if platform == "darwin":
        return home / "Library" / "Application Support" / "RF Map Viewer" / "settings.json"
    if platform.startswith("win"):
        appdata = environ.get("APPDATA")
        base = Path(appdata) if appdata else home / "AppData" / "Roaming"
        return base / "RF Map Viewer" / "settings.json"
    xdg_config = environ.get("XDG_CONFIG_HOME")
    base = Path(xdg_config) if xdg_config else home / ".config"
    return base / "rf-map-viewer" / "settings.json"


def normalize_hd_bin_count(value: int) -> int:
    """Clamp a requested display count to the greatest divisor of 180 below it."""

    requested = max(1, min(HD_RAW_BIN_COUNT, int(value)))
    return max(divisor for divisor in HD_BIN_DIVISORS if divisor <= requested)


@dataclass(frozen=True)
class ViewerSettings:
    schema_version: int = SETTINGS_SCHEMA_VERSION
    show_tuning_curve: bool = True
    auto_load_tuning_curve: bool = True
    tuning_curve_session: int = DEFAULT_TUNING_CURVE_SESSION
    show_waveform: bool = True
    show_probe_layout: bool = True
    auto_load_probe_layout: bool = True
    show_probe_unit_info: bool = True
    rf_result_layout_pattern: str = DEFAULT_RF_RESULT_LAYOUT_PATTERN
    rf_sum_start_ms: float = DEFAULT_RF_SUM_START_MS
    rf_sum_end_ms: float = DEFAULT_RF_SUM_END_MS
    rf_subtract: bool = False
    rf_difference_start_ms: float = 80.0
    rf_difference_end_ms: float = 160.0
    rf_subtract_start_ms: float = 0.0
    rf_subtract_end_ms: float = 80.0
    rf_filter_units_with_zero_bins: bool = True
    rf_zero_bin_threshold: int = 1
    rf_time_resolution_ms: float = 1.0
    rf_value_mode: str = VALUE_MODE_RATE
    rf_x_bins: int = 0
    rf_y_bins: int = 0
    rf_smooth_radius: int = 0
    rf_flip_y: bool = False
    rf_palette: str = "Gray"
    rf_polar_radius: str = POLAR_RADIUS_MODES[1]
    rf_polar_layout: bool = False
    rf_rgb_mode: bool = False
    rf_result_overlay_enabled: bool = True
    rf_result_overlay_layers: tuple[str, ...] = ()
    rf_result_overlay_style: str = RF_RESULT_OVERLAY_STYLES[0]
    rf_result_overlay_width: float = 2.0
    rf_result_overlay_2d_color: str = "#34c759"
    rf_result_overlay_1d_color: str = "#ffcc00"
    rf_result_overlay_overlap_color: str = "#ff9500"
    rf_result_overlay_inhibitory_2d_color: str = "#af52de"
    rf_result_overlay_inhibitory_1d_color: str = "#00a1b5"
    rf_result_overlay_inhibitory_overlap_color: str = "#5856d6"
    default_viewer_tab: str = "rf"
    visible_tabs: tuple[str, ...] = tuple(VIEWER_TABS)
    waveform_channel_mode: str = "same_x_column"
    tuning_plot_mode: str = "Auto"
    tuning_layout: str = TUNING_LAYOUTS[0]
    tuning_display_bins: int = DEFAULT_HD_DISPLAY_BINS
    tuning_smoothing: bool = True
    tuning_smooth_sigma: float = DEFAULT_HD_SMOOTH_SIGMA
    tuning_compare_scale: bool = False
    auto_update: bool = True
    open_files_in_tabs: bool = False
    sync_fields: tuple[str, ...] = tuple(sorted(PAIR_SYNC_ALL_FIELDS))
    sync_overlay_layers: SyncOverlayLayers = SyncOverlayLayers()

    def overlay_layers_for(self, stimulus: str | None) -> tuple[str, ...]:
        return self.rf_result_overlay_layers if stimulus is None else getattr(self.sync_overlay_layers, stimulus)

    def with_overlay_layers(self, stimulus: str | None, layers: tuple[str, ...]) -> ViewerSettings:
        if stimulus is None:
            return replace(self, rf_result_overlay_layers=layers)
        return replace(self, sync_overlay_layers=replace(self.sync_overlay_layers, **{stimulus: layers}))

    def for_synced_window(self, current: ViewerSettings) -> ViewerSettings:
        """Keep the receiving document's preferences for unchecked sync controls."""
        return replace(self, **{
            name: getattr(current, name)
            for section in WINDOW_SYNC_OPTIONS.values()
            for field, _, names in section if field not in self.sync_fields
            for name in names
        })

    @classmethod
    def from_mapping(cls, payload: object) -> ViewerSettings:
        defaults = cls()
        if not isinstance(payload, Mapping):
            return defaults
        schema = payload.get("schema_version", SETTINGS_SCHEMA_VERSION)
        if type(schema) is not int or schema != SETTINGS_SCHEMA_VERSION:
            return defaults

        def boolean(name: str) -> bool:
            value = payload.get(name, getattr(defaults, name))
            return value if type(value) is bool else getattr(defaults, name)

        def finite_float(name: str, *, positive: bool = False) -> float:
            value = payload.get(name, getattr(defaults, name))
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return getattr(defaults, name)
            result = float(value)
            if not math.isfinite(result) or (positive and result <= 0.0):
                return getattr(defaults, name)
            return result

        def integer(name: str, low: int, high: int) -> int:
            value = payload.get(name, getattr(defaults, name))
            if type(value) is not int:
                return getattr(defaults, name)
            return max(low, min(high, value))

        def positive_integer(name: str) -> int:
            value = payload.get(name, getattr(defaults, name))
            if type(value) is not int or value <= 0:
                return getattr(defaults, name)
            return value

        def color(name: str) -> str:
            value = payload.get(name, getattr(defaults, name))
            return value.lower() if is_hex_color(value) else getattr(defaults, name)

        start_ms = finite_float("rf_sum_start_ms")
        end_ms = finite_float("rf_sum_end_ms")
        if start_ms >= end_ms:
            start_ms = defaults.rf_sum_start_ms
            end_ms = defaults.rf_sum_end_ms
        difference_ranges: dict[str, float] = {}
        for prefix in ("rf_difference", "rf_subtract"):
            first, last = finite_float(f"{prefix}_start_ms"), finite_float(f"{prefix}_end_ms")
            if first >= last:
                first = getattr(defaults, f"{prefix}_start_ms")
                last = getattr(defaults, f"{prefix}_end_ms")
            difference_ranges.update({f"{prefix}_start_ms": first, f"{prefix}_end_ms": last})

        value_mode = payload.get("rf_value_mode", defaults.rf_value_mode)
        if value_mode not in VALUE_MODES:
            value_mode = defaults.rf_value_mode
        palette = payload.get("rf_palette", defaults.rf_palette)
        if palette not in PALETTES:
            palette = defaults.rf_palette
        polar_radius = payload.get("rf_polar_radius", defaults.rf_polar_radius)
        if polar_radius not in POLAR_RADIUS_MODES:
            polar_radius = defaults.rf_polar_radius
        overlay_style = payload.get("rf_result_overlay_style", defaults.rf_result_overlay_style)
        if overlay_style not in RF_RESULT_OVERLAY_STYLES:
            overlay_style = defaults.rf_result_overlay_style
        requested_layers = payload.get("rf_result_overlay_layers")
        if requested_layers is None:
            # Preserve the former single-polarity preference on upgrade.
            mode = payload.get("rf_result_overlay_mode", "None")
            polarity = payload.get("rf_result_overlay_polarity", "excitatory")
            dimensions = {"2D": ("2d",), "1D": ("1d",), "Both": ("2d", "1d")}.get(mode, ())
            requested_layers = [f"{polarity}_{dimension}" for dimension in dimensions]
        requested_sync = payload.get("sync_fields", defaults.sync_fields)
        sync_fields = (tuple(key for key in defaults.sync_fields if key in requested_sync)
                       if isinstance(requested_sync, (list, tuple)) else defaults.sync_fields)
        viewer_tab = payload.get("default_viewer_tab", defaults.default_viewer_tab)
        if viewer_tab not in VIEWER_TABS:
            viewer_tab = defaults.default_viewer_tab
        requested_tabs = payload.get("visible_tabs", defaults.visible_tabs)
        visible_tabs = (
            tuple(key for key in VIEWER_TABS if key in requested_tabs)
            if isinstance(requested_tabs, (list, tuple))
            else defaults.visible_tabs
        ) or defaults.visible_tabs
        if viewer_tab not in visible_tabs:
            viewer_tab = visible_tabs[0]
        waveform_channel_mode = payload.get(
            "waveform_channel_mode", defaults.waveform_channel_mode
        )
        if waveform_channel_mode not in WAVEFORM_CHANNEL_MODES:
            waveform_channel_mode = defaults.waveform_channel_mode
        tuning_mode = payload.get("tuning_plot_mode", defaults.tuning_plot_mode)
        if tuning_mode not in TUNING_PLOT_MODES:
            tuning_mode = defaults.tuning_plot_mode
        tuning_layout = payload.get("tuning_layout", defaults.tuning_layout)
        if tuning_layout not in TUNING_LAYOUTS:
            tuning_layout = defaults.tuning_layout
        raw_hd_bins = payload.get("tuning_display_bins", defaults.tuning_display_bins)
        if type(raw_hd_bins) is not int:
            raw_hd_bins = defaults.tuning_display_bins
        try:
            result_layout_pattern = validate_rf_result_layout_pattern(
                payload.get("rf_result_layout_pattern", defaults.rf_result_layout_pattern)
            )
        except ValueError:
            result_layout_pattern = defaults.rf_result_layout_pattern

        return cls(
            auto_update=boolean("auto_update"),
            open_files_in_tabs=boolean("open_files_in_tabs"),
            sync_fields=sync_fields,
            show_tuning_curve=boolean("show_tuning_curve"),
            auto_load_tuning_curve=boolean("auto_load_tuning_curve"),
            tuning_curve_session=positive_integer("tuning_curve_session"),
            show_waveform=boolean("show_waveform"),
            show_probe_layout=boolean("show_probe_layout"),
            auto_load_probe_layout=boolean("auto_load_probe_layout"),
            show_probe_unit_info=boolean("show_probe_unit_info"),
            rf_result_layout_pattern=result_layout_pattern,
            rf_sum_start_ms=start_ms,
            rf_sum_end_ms=end_ms,
            rf_subtract=boolean("rf_subtract"),
            **difference_ranges,
            rf_filter_units_with_zero_bins=boolean(
                "rf_filter_units_with_zero_bins"
            ),
            rf_zero_bin_threshold=integer(
                "rf_zero_bin_threshold", 1, 100_000
            ),
            rf_time_resolution_ms=finite_float("rf_time_resolution_ms", positive=True),
            rf_value_mode=value_mode,
            rf_x_bins=integer("rf_x_bins", 0, 100_000),
            rf_y_bins=integer("rf_y_bins", 0, 100_000),
            rf_smooth_radius=integer("rf_smooth_radius", 0, 3),
            rf_flip_y=boolean("rf_flip_y"),
            rf_palette=palette,
            rf_polar_radius=polar_radius,
            rf_polar_layout=boolean("rf_polar_layout"),
            rf_rgb_mode=boolean("rf_rgb_mode"),
            rf_result_overlay_enabled=boolean("rf_result_overlay_enabled"),
            rf_result_overlay_layers=_overlay_layers(requested_layers),
            rf_result_overlay_style=overlay_style,
            sync_overlay_layers=SyncOverlayLayers.from_mapping(payload.get("sync_overlay_layers")),
            rf_result_overlay_width=finite_float("rf_result_overlay_width", positive=True),
            rf_result_overlay_2d_color=color("rf_result_overlay_2d_color"),
            rf_result_overlay_1d_color=color("rf_result_overlay_1d_color"),
            rf_result_overlay_overlap_color=color("rf_result_overlay_overlap_color"),
            rf_result_overlay_inhibitory_2d_color=color("rf_result_overlay_inhibitory_2d_color"),
            rf_result_overlay_inhibitory_1d_color=color("rf_result_overlay_inhibitory_1d_color"),
            rf_result_overlay_inhibitory_overlap_color=color("rf_result_overlay_inhibitory_overlap_color"),
            default_viewer_tab=viewer_tab,
            visible_tabs=visible_tabs,
            waveform_channel_mode=waveform_channel_mode,
            tuning_plot_mode=tuning_mode,
            tuning_layout=tuning_layout,
            tuning_display_bins=normalize_hd_bin_count(raw_hd_bins),
            tuning_smoothing=boolean("tuning_smoothing"),
            tuning_smooth_sigma=finite_float("tuning_smooth_sigma", positive=True),
            tuning_compare_scale=boolean("tuning_compare_scale"),
        )

    def to_mapping(self) -> dict[str, object]:
        return asdict(self)


def load_viewer_settings(path: Path | None = None) -> ViewerSettings:
    settings_path = viewer_settings_path() if path is None else Path(path)
    try:
        payload = json.loads(settings_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return ViewerSettings()
    return ViewerSettings.from_mapping(payload)


def save_viewer_settings(settings: ViewerSettings, path: Path | None = None) -> Path:
    settings_path = viewer_settings_path() if path is None else Path(path)
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=settings_path.parent,
            prefix=f".{settings_path.name}.",
            suffix=".tmp",
            delete=False,
        ) as stream:
            json.dump(settings.to_mapping(), stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
            temporary_path = Path(stream.name)
        os.replace(temporary_path, settings_path)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()
    return settings_path
