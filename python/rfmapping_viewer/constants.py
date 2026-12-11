"""Stable viewer defaults and display contracts."""

from __future__ import annotations

import os
import re
from pathlib import Path


DEFAULT_JSON_DIR = Path("data")
DEFAULT_JSON = DEFAULT_JSON_DIR / "unitsSpikeCounts_260701_1.json"
RF_DOCUMENT_EXTENSIONS = (".rfmap", ".json")
TUNING_CURVE_EXTENSIONS = (".tc", ".json")
PROBE_POSITION_EXTENSIONS = (".probe", ".csv")
TUNING_CURVE_FILENAMES = tuple(
    f"tuning_curves{extension}" for extension in TUNING_CURVE_EXTENSIONS
)
PROBE_POSITION_FILENAMES = tuple(
    f"positions{extension}" for extension in PROBE_POSITION_EXTENSIONS
)
RF_DOCUMENT_FILETYPES = (
    ("RF mapping files", "*.rfmap *.json"),
    ("RF Map document", "*.rfmap"),
    ("JSON document", "*.json"),
    ("All files", "*.*"),
)
TUNING_CURVE_FILETYPES = (
    ("Tuning curve files", "*.tc *.json"),
    ("Tuning curve document", "*.tc"),
    ("JSON document", "*.json"),
    ("All files", "*.*"),
)
PROBE_POSITION_FILETYPES = (
    ("Probe position files", "*.probe *.csv"),
    ("Probe position document", "*.probe"),
    ("CSV document", "*.csv"),
    ("All files", "*.*"),
)
APP_VERSION = "1.12.10"
APP_EDITION = "Full"
APP_DISPLAY_VERSION = APP_VERSION
SUPPORT_DOCUMENTATION_URL = "https://research.kaicao.me/rfmapping/help"
INNER_BLANK_ROWS = 4
POLAR_PAD_ROWS = 1
SINGLETON_Y_REFERENCE_COLUMNS = 30
SINGLETON_Y_REFERENCE_ROWS = 7
STARTUP_EVENT_WAIT_MS = 350
ASYNC_DOCUMENT_LOAD_BYTES = 8 * 1024 * 1024
RF_COUNT_CACHE_UNIT_LIMIT = 4
DEFAULT_RF_SUM_START_MS = 0.0
DEFAULT_RF_SUM_END_MS = 200.0
SETTINGS_SCHEMA_VERSION = 1
HD_RAW_BIN_COUNT = 180
DEFAULT_HD_DISPLAY_BINS = 30
DEFAULT_HD_SMOOTH_SIGMA = 1.5
DEFAULT_TUNING_CURVE_SESSION = 1
GAUSSIAN_TRUNCATE = 4.0
MACOS_FULLSCREEN_MAX_SIZE = float.fromhex("0x1.fffffep+127")
HD_BIN_DIVISORS = tuple(
    count for count in range(1, HD_RAW_BIN_COUNT + 1) if HD_RAW_BIN_COUNT % count == 0
)
TUNING_PLOT_MODES = ("Auto", "Polar", "Line")
TUNING_LAYOUTS = ("Side by side", "Stacked")
VALUE_MODE_COUNT = "Spike count"
VALUE_MODE_RATE = "Mean firing rate (Hz)"
VALUE_MODES = (VALUE_MODE_COUNT, VALUE_MODE_RATE)
VIEWER_TABS = {
    "rf": "RF",
    "delay": "Delay / RGB",
    "timeline": "Timeline",
    "results": "RF Results",
}
PALETTES = ("Gray", "Viridis", "Inferno")
RF_DIFFERENCE_PALETTE = "Blue-White-Red"
POLAR_RADIUS_MODES = ("MATLAB row 1 inner", "Display bottom inner")
WAVEFORM_CHANNEL_MODE_LABELS = {
    "same_x_column": "Same x column",
    "same_shank": "Same shank",
}
_USE_PATH_CSV_PUBLICATION = os.name == "nt"
WAVEFORM_CHANNEL_MODES = tuple(WAVEFORM_CHANNEL_MODE_LABELS)
WAVEFORM_CHANNEL_MODE_BY_LABEL = {
    label: mode for mode, label in WAVEFORM_CHANNEL_MODE_LABELS.items()
}
AxisGroup = tuple[int, int]
CellRef = tuple[int, int, int, int]
PROBE_CLICK_WIDTH_UM = 160.0
PROBE_CLICK_HEIGHT_UM = 75.0
# Each live control owns the preferences transferred with it when Settings is saved.
WINDOW_SYNC_OPTIONS = {
    "Navigation": (
        ("unit", "Selected unit", ("rf_filter_units_with_zero_bins", "rf_zero_bin_threshold")),
        ("selected_cell", "Selected spatial cell", ()),
        ("selected_tab", "Active view", ()),
    ),
    "RF map": (
        ("rf_overlay", "RF overlay visibility", ("rf_result_overlay_enabled",)),
        ("rf_overlay_layers", "RF overlay layers", (
            "rf_result_overlay_layers", "sync_overlay_layers", "rf_result_overlay_style",
            "rf_result_overlay_width", "rf_result_overlay_2d_color",
            "rf_result_overlay_1d_color", "rf_result_overlay_overlap_color",
            "rf_result_overlay_inhibitory_2d_color", "rf_result_overlay_inhibitory_1d_color",
            "rf_result_overlay_inhibitory_overlap_color",
        )),
        ("rf_range", "RF time windows", (
            "rf_sum_start_ms", "rf_sum_end_ms", "rf_subtract", "rf_difference_start_ms",
            "rf_difference_end_ms", "rf_subtract_start_ms", "rf_subtract_end_ms",
        )),
        ("value_mode", "Metric", ("rf_value_mode",)),
        ("x_bins", "X bins", ("rf_x_bins",)),
        ("y_bins", "Y bins", ("rf_y_bins",)),
        ("smoothing", "Spatial smoothing", ("rf_smooth_radius",)),
        ("palette", "Palette", ("rf_palette",)),
        ("spatial_format", "Rectangular / polar layout", ("rf_polar_layout",)),
        ("polar_radius", "Polar radius", ("rf_polar_radius",)),
        ("flip_y", "Invert Y", ("rf_flip_y",)),
        ("delay_rgb", "Delay / RGB mode", ("rf_rgb_mode",)),
    ),
    "Timeline": (
        ("active_time", "Active time bin", ()),
        ("timeline_selection", "Selected time interval", ()),
        ("time_resolution", "Time bin width", ("rf_time_resolution_ms",)),
        ("timeline_scroll", "Scroll position", ()),
    ),
    "Companion panels": (
        ("tuning_display", "Tuning curve display", (
            "tuning_plot_mode", "tuning_display_bins", "tuning_smoothing", "tuning_smooth_sigma",
            "tuning_compare_scale", "tuning_layout", "tuning_curve_session",
        )),
        ("optional_views", "Panel visibility and options", (
            "show_tuning_curve", "show_waveform", "show_probe_layout", "auto_load_tuning_curve",
            "auto_load_probe_layout", "show_probe_unit_info", "waveform_channel_mode",
        )),
    ),
}
PAIR_SYNC_ALL_FIELDS = frozenset(key for section in WINDOW_SYNC_OPTIONS.values() for key, _, _ in section)
_RECORDING_SESSION_RE = re.compile(r"^\d{6}_\d+$")
