"""Immutable figure specifications, export plans, format and plot registries."""

from __future__ import annotations

import math
import os
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from types import MappingProxyType
from typing import Any, TypeAlias

from rfmapping_viewer.figure_layout import validate_frames


DEFAULT_PAGE_SIZE = (1600, 1200)
FIGURE_CANVAS_OFFSET = "rfmapping_canvas_offset"


class FigureExportError(RuntimeError):
    """Base error for figure rendering and export failures."""


class FigureExportValidationError(ValueError):
    """An export model or plot payload is invalid."""


class DestinationExistsError(FileExistsError, FigureExportError):
    """The destination exists and explicit overwrite was not requested."""


class FigureFormat(str, Enum):
    """Supported final figure containers."""

    PDF = "pdf"
    PNG = "png"
    SVG = "svg"

    @classmethod
    def coerce(cls, value: FigureFormat | str) -> FigureFormat:
        if isinstance(value, cls):
            return value
        if not isinstance(value, str):
            raise FigureExportValidationError(
                f"format must be one of: {', '.join(item.value for item in cls)}"
            )
        normalized = value.strip().lower().lstrip(".")
        try:
            return cls(normalized)
        except ValueError as exc:
            raise FigureExportValidationError(
                f"unknown figure format {value!r}; available formats: "
                f"{', '.join(item.value for item in cls)}"
            ) from exc


class PlotKind(str, Enum):
    """Stable identifiers stored by GUI and web export-plan editors."""

    RF_CARTESIAN = "rf.cartesian"
    RF_POLAR = "rf.polar"
    DELAY_CARTESIAN = "delay.cartesian"
    DELAY_POLAR = "delay.polar"
    RGB_CARTESIAN = "rgb.cartesian"
    RGB_POLAR = "rgb.polar"
    TIMELINE_CURRENT = "timeline.current"
    HD_LINE = "hd.line"
    HD_POLAR = "hd.polar"
    PROBE_LAYOUT = "probe"
    WAVEFORM_LOCAL_AVERAGE = "waveform.local_average"

    @classmethod
    def coerce(cls, value: PlotKind | str) -> PlotKind:
        if isinstance(value, cls):
            return value
        if not isinstance(value, str):
            raise FigureExportValidationError("plot kind must be a string")
        try:
            return cls(value.strip())
        except ValueError as exc:
            raise FigureExportValidationError(
                f"unknown plot kind {value!r}; available kinds: "
                f"{', '.join(item.value for item in cls)}"
            ) from exc


@dataclass(frozen=True, slots=True)
class PlotKindDefinition:
    """Display and renderer metadata for one stable plot identifier."""

    kind: PlotKind
    label: str
    renderer_family: str
    is_polar: bool = False


_PLOT_DEFINITIONS = (
    PlotKindDefinition(PlotKind.RF_CARTESIAN, "RF map", "scalar_map"),
    PlotKindDefinition(PlotKind.RF_POLAR, "RF map (polar)", "scalar_map", True),
    PlotKindDefinition(PlotKind.DELAY_CARTESIAN, "Delay map", "scalar_map"),
    PlotKindDefinition(
        PlotKind.DELAY_POLAR, "Delay map (polar)", "scalar_map", True
    ),
    PlotKindDefinition(PlotKind.RGB_CARTESIAN, "RGB map", "rgb_map"),
    PlotKindDefinition(PlotKind.RGB_POLAR, "RGB map (polar)", "rgb_map", True),
    PlotKindDefinition(
        PlotKind.TIMELINE_CURRENT, "Timeline", "timeline"
    ),
    PlotKindDefinition(PlotKind.HD_LINE, "HD tuning curve", "line"),
    PlotKindDefinition(
        PlotKind.HD_POLAR, "HD tuning curve (polar)", "line", True
    ),
    PlotKindDefinition(PlotKind.PROBE_LAYOUT, "Probe layout", "points"),
    PlotKindDefinition(
        PlotKind.WAVEFORM_LOCAL_AVERAGE,
        "Local average waveform",
        "waveform_heatmap",
    ),
)

# Plain string keys let JSON clients look up a plot without serializing a Python enum.
PLOT_KIND_REGISTRY: Mapping[str, PlotKindDefinition] = MappingProxyType(
    {definition.kind.value: definition for definition in _PLOT_DEFINITIONS}
)


def _freeze_json_safe(value: Any, *, label: str) -> Any:
    """Validate and recursively freeze a JSON-compatible value."""

    if isinstance(value, Enum):
        return _freeze_json_safe(value.value, label=label)
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise FigureExportValidationError(f"{label} must contain finite numbers")
        return value
    if isinstance(value, Mapping):
        converted: dict[str, Any] = {}
        for key in sorted(value):
            if not isinstance(key, str):
                raise FigureExportValidationError(f"{label} keys must be strings")
            converted[key] = _freeze_json_safe(value[key], label=f"{label}.{key}")
        return MappingProxyType(converted)
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return tuple(
            _freeze_json_safe(item, label=f"{label}[{index}]")
            for index, item in enumerate(value)
        )
    raise FigureExportValidationError(
        f"{label} contains unsupported value type {type(value).__name__}"
    )


@dataclass(frozen=True, slots=True)
class PlotSpec:
    """A reusable plot template.

    ``data`` can hold a static payload.  For multi-unit plans, callers normally
    leave it as ``None`` and pass a ``data_provider(unit_id, spec)`` to preview
    and export functions.  A provider may return raw payload data or a complete
    replacement :class:`PlotSpec`.
    """

    kind: PlotKind | str
    data: Any = None
    title: str | None = None
    options: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "kind", PlotKind.coerce(self.kind))
        if self.title is not None and not isinstance(self.title, str):
            raise FigureExportValidationError("plot title must be a string or None")
        if not isinstance(self.options, Mapping):
            raise FigureExportValidationError("plot options must be a mapping")
        options = _freeze_json_safe(self.options, label="plot options")
        subtitle = options.get("subtitle")
        if subtitle is not None and not isinstance(subtitle, str):
            raise FigureExportValidationError(
                "plot subtitle must be a string or None"
            )
        if "frame" in options:
            try:
                validate_frames((options["frame"],))
            except ValueError as exc:
                raise FigureExportValidationError(str(exc)) from exc
        object.__setattr__(self, "options", options)


@dataclass(frozen=True, slots=True)
class ExportPage:
    """One page template, repeated once for every selected unit."""

    name: str
    plots: Sequence[PlotSpec]
    include_details: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.include_details, bool):
            raise FigureExportValidationError("include_details must be a boolean")
        if not isinstance(self.name, str) or not self.name.strip():
            raise FigureExportValidationError("page name must not be empty")
        normalized = tuple(self.plots)
        if not normalized:
            raise FigureExportValidationError(
                f"export page {self.name!r} must contain at least one plot"
            )
        if not all(isinstance(plot, PlotSpec) for plot in normalized):
            raise FigureExportValidationError(
                f"all plots in export page {self.name!r} must be PlotSpec objects"
            )
        if any("frame" in plot.options for plot in normalized):
            if not all("frame" in plot.options for plot in normalized):
                raise FigureExportValidationError("every plot on a custom page must have a frame")
            try:
                validate_frames(tuple(plot.options["frame"] for plot in normalized))
            except ValueError as exc:
                raise FigureExportValidationError(str(exc)) from exc
        object.__setattr__(self, "name", self.name.strip())
        object.__setattr__(self, "plots", normalized)

    @property
    def trim_outer_margins(self) -> bool:
        return not self.include_details and len(self.plots) == 1


@dataclass(frozen=True, slots=True)
class ExportPlan:
    """Validated export choices made by a page-builder UI.

    PDF destinations are files ending in ``.pdf``.  PNG and SVG destinations
    are directories containing one file for every unit/page combination.
    Every selected unit receives every page template, which proves that a unit
    can never be selected without at least one output page.
    """

    format: FigureFormat | str
    unit_ids: Sequence[int]
    pages: Sequence[ExportPage]
    destination: str | os.PathLike[str]
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        figure_format = FigureFormat.coerce(self.format)
        unit_ids = tuple(self.unit_ids)
        pages = tuple(self.pages)
        if not unit_ids:
            raise FigureExportValidationError(
                "an export plan must select at least one unit"
            )
        for unit_id in unit_ids:
            if isinstance(unit_id, bool) or not isinstance(unit_id, int):
                raise FigureExportValidationError("unit IDs must be integers")
        if len(set(unit_ids)) != len(unit_ids):
            raise FigureExportValidationError("unit IDs must not contain duplicates")
        if not pages:
            raise FigureExportValidationError(
                "an export plan must contain at least one page per unit"
            )
        if not all(isinstance(page, ExportPage) for page in pages):
            raise FigureExportValidationError("pages must be ExportPage objects")
        if len({page.name for page in pages}) != len(pages):
            raise FigureExportValidationError("page names must be unique")

        if not isinstance(self.destination, (str, os.PathLike)):
            raise FigureExportValidationError("destination must be a path")
        if isinstance(self.destination, str) and not self.destination.strip():
            raise FigureExportValidationError("destination must not be empty")
        destination = Path(self.destination).expanduser()
        if figure_format is FigureFormat.PDF and destination.suffix.lower() != ".pdf":
            raise FigureExportValidationError(
                "PDF destination must be a file whose name ends in .pdf"
            )
        if not isinstance(self.metadata, Mapping):
            raise FigureExportValidationError("export metadata must be a mapping")
        metadata = _freeze_json_safe(self.metadata, label="export metadata")

        object.__setattr__(self, "format", figure_format)
        object.__setattr__(self, "unit_ids", unit_ids)
        object.__setattr__(self, "pages", pages)
        object.__setattr__(self, "destination", destination)
        object.__setattr__(self, "metadata", metadata)


@dataclass(frozen=True, slots=True)
class GeneratedPage:
    """One concrete unit/page pair generated from an export plan."""

    unit_id: int
    unit_position: int
    page_index: int
    page: ExportPage


@dataclass(frozen=True, slots=True)
class ExportResult:
    """Paths and page count produced by :func:`export_figures`."""

    format: FigureFormat
    destination: Path
    files: tuple[Path, ...]
    page_count: int


PlotDataProvider: TypeAlias = Callable[[int, PlotSpec], Any]


def iter_generated_pages(plan: ExportPlan) -> Iterator[GeneratedPage]:
    """Yield concrete pages in deterministic unit-major/page-major order."""

    for unit_position, unit_id in enumerate(plan.unit_ids):
        for page_index, page in enumerate(plan.pages):
            yield GeneratedPage(unit_id, unit_position, page_index, page)


def automatic_grid(plot_count: int) -> tuple[int, int]:
    """Return a compact ``(rows, columns)`` grid for a plot count."""

    if isinstance(plot_count, bool) or not isinstance(plot_count, int):
        raise FigureExportValidationError("plot count must be an integer")
    if plot_count < 1:
        raise FigureExportValidationError("plot count must be at least one")
    columns = math.ceil(math.sqrt(plot_count))
    rows = math.ceil(plot_count / columns)
    return rows, columns
