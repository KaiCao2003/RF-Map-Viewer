"""Compose scientific plot panels into an opaque Pillow page for previews or publication."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace

from PIL import Image, ImageChops, ImageDraw, ImageFont

from rfmapping_viewer.figure_layout import frame_pixel_box, page_grid_box
from rfmapping_viewer.figure_models import (
    DEFAULT_PAGE_SIZE,
    ExportPage,
    ExportPlan,
    FIGURE_CANVAS_OFFSET,
    FigureExportValidationError,
    PLOT_KIND_REGISTRY,
    PlotDataProvider,
    PlotKind,
    PlotSpec,
    automatic_grid,
)
from . import drawing, maps, probe, timeline, traces, waveforms


def _unavailable_message(spec: PlotSpec) -> str | None:
    option_message = spec.options.get("unavailable_message")
    if option_message is not None:
        message = str(option_message).strip()
        return message or "This view is unavailable for the selected unit."
    if isinstance(spec.data, Mapping):
        unavailable = spec.data.get("unavailable")
        if isinstance(unavailable, str):
            return unavailable.strip() or "This view is unavailable for the selected unit."
        if unavailable is True or spec.data.get("available") is False:
            message = str(spec.data.get("message", "")).strip()
            return message or "This view is unavailable for the selected unit."
    return None


def _ellipsize_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.ImageFont,
    maximum_width: float,
) -> str:
    if draw.textlength(text, font=font) <= maximum_width:
        return text
    ellipsis = "…"
    if draw.textlength(ellipsis, font=font) > maximum_width:
        return ""
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        candidate = text[:middle].rstrip() + ellipsis
        if draw.textlength(candidate, font=font) <= maximum_width:
            low = middle
        else:
            high = middle - 1
    return text[:low].rstrip() + ellipsis


def _wrapped_subtitle_lines(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.ImageFont,
    maximum_width: float,
) -> tuple[str, ...]:
    """Wrap a subtitle at spaces into at most two measured lines."""

    words = text.split()
    if not words or maximum_width <= 0:
        return ()
    first_words: list[str] = []
    while words:
        candidate = " ".join((*first_words, words[0]))
        if first_words and draw.textlength(candidate, font=font) > maximum_width:
            break
        first_words.append(words.pop(0))
        if draw.textlength(candidate, font=font) > maximum_width:
            break
    first = _ellipsize_text(draw, " ".join(first_words), font, maximum_width)
    if not words:
        return (first,) if first else ()
    second = _ellipsize_text(draw, " ".join(words), font, maximum_width)
    return tuple(line for line in (first, second) if line)


class PillowFigureRenderer:
    """Deterministic off-screen renderer used by preview and export."""

    def __init__(self, page_size: tuple[int, int] = DEFAULT_PAGE_SIZE) -> None:
        if (
            not isinstance(page_size, Sequence)
            or len(page_size) != 2
            or any(isinstance(value, bool) or not isinstance(value, int) for value in page_size)
            or page_size[0] < 320
            or page_size[1] < 240
        ):
            raise FigureExportValidationError(
                "page size must be two integers of at least 320 x 240 pixels"
            )
        self.page_size = int(page_size[0]), int(page_size[1])

    def render_preview(
        self,
        unit_id: int,
        page: ExportPage,
        *,
        data_provider: PlotDataProvider | None = None,
    ) -> Image.Image:
        """Render a live preview with the exact final-export code path."""

        return self.render_page(unit_id, page, data_provider=data_provider)

    def render_page(
        self,
        unit_id: int,
        page: ExportPage,
        *,
        data_provider: PlotDataProvider | None = None,
    ) -> Image.Image:
        if isinstance(unit_id, bool) or not isinstance(unit_id, int):
            raise FigureExportValidationError("unit ID must be an integer")
        if not isinstance(page, ExportPage):
            raise FigureExportValidationError("page must be an ExportPage")

        width, height = self.page_size
        image = Image.new("RGB", self.page_size, "white")
        draw = ImageDraw.Draw(image)
        grid_left, grid_top, grid_right, grid_bottom = page_grid_box(
            self.page_size, include_details=page.include_details
        )
        if page.include_details:
            draw.text(
                (grid_left, height - grid_bottom),
                f"Unit {unit_id} - {page.name}",
                fill="#0f172a",
                font=drawing.load_font(max(18, round(height * 0.026)), bold=True),
                anchor="la",
            )

        rows, columns = automatic_grid(len(page.plots))
        gap = max(10, round(min(width, height) * 0.014))
        for plot_index, template in enumerate(page.plots):
            row, column = divmod(plot_index, columns)
            panel = (
                grid_left + round((grid_right - grid_left) * column / columns) + gap // 2,
                grid_top
                + round((grid_bottom - grid_top) * row / rows)
                + gap // 2,
                grid_left
                + round((grid_right - grid_left) * (column + 1) / columns)
                - gap // 2,
                grid_top
                + round((grid_bottom - grid_top) * (row + 1) / rows)
                - gap // 2,
            )
            if "frame" in template.options:
                panel = frame_pixel_box(
                    template.options["frame"], self.page_size, include_details=page.include_details
                )
            spec = self._resolved_spec(unit_id, template, data_provider)
            try:
                self._draw_plot(draw, panel, spec, include_details=page.include_details)
            except FigureExportValidationError as exc:
                raise FigureExportValidationError(
                    f"cannot render unit {unit_id}, page {page.name!r}, "
                    f"plot {plot_index + 1} ({spec.kind.value}): {exc}"
                ) from exc
        if page.trim_outer_margins:
            with ImageChops.invert(image) as foreground:
                bounds = foreground.getbbox()
            if bounds is not None:
                # Keep all marks and labels in the exported panel. The editor
                # uses the original offset to place it back on the layout grid.
                pad = max(8, round(min(width, height) * 0.01))
                left, top, right, bottom = bounds
                crop = (max(0, left - pad), max(0, top - pad),
                        min(width, right + pad), min(height, bottom + pad))
                panel_image = image.crop(crop)
                panel_image.info[FIGURE_CANVAS_OFFSET] = crop[:2]
                image.close()
                return panel_image
        return image

    @staticmethod
    def _resolved_spec(
        unit_id: int,
        template: PlotSpec,
        data_provider: PlotDataProvider | None,
    ) -> PlotSpec:
        if data_provider is None:
            spec = template
        else:
            resolved = data_provider(unit_id, template)
            spec = resolved if isinstance(resolved, PlotSpec) else replace(template, data=resolved)
        if spec.kind is not template.kind:
            raise FigureExportValidationError(
                f"data provider changed plot kind from {template.kind.value!r} "
                f"to {spec.kind.value!r}"
            )
        if spec.data is None and "unavailable_message" not in spec.options:
            raise FigureExportValidationError(
                f"plot {spec.kind.value!r} has no data and no provider supplied it"
            )
        return spec

    @staticmethod
    def _draw_panel_heading(
        draw: ImageDraw.ImageDraw,
        panel: tuple[int, int, int, int],
        spec: PlotSpec,
    ) -> tuple[int, int, int, int]:
        left, top, right, bottom = panel
        draw.rounded_rectangle(panel, radius=10, fill="white", outline="#e5e7eb", width=1)
        definition = PLOT_KIND_REGISTRY[spec.kind.value]
        title = spec.title.strip() if spec.title and spec.title.strip() else definition.label
        subtitle = str(spec.options.get("subtitle", "")).strip()
        title_line_height = 32
        title_font = drawing.load_font(20, bold=True)
        subtitle_font = drawing.load_font(12)
        subtitle_lines = _wrapped_subtitle_lines(
            draw,
            subtitle,
            subtitle_font,
            max(1, right - left - 24),
        )
        subtitle_line_height = 18
        title_height = title_line_height + subtitle_line_height * len(subtitle_lines)
        draw.text(
            (left + 12, top + title_line_height / 2),
            _ellipsize_text(draw, title, title_font, max(1, right - left - 24)),
            fill="#0f172a",
            font=title_font,
            anchor="lm",
        )
        for line_index, line in enumerate(subtitle_lines):
            draw.text(
                (
                    left + 12,
                    top
                    + title_line_height
                    + subtitle_line_height * (line_index + 0.5),
                ),
                line,
                fill="#64748b",
                font=subtitle_font,
                anchor="lm",
            )
        return (left + 12, top + title_height, right - 12, bottom - 12)

    @staticmethod
    def _draw_plot(
        draw: ImageDraw.ImageDraw,
        panel: tuple[int, int, int, int],
        spec: PlotSpec,
        *,
        include_details: bool = True,
    ) -> None:
        left, top, right, bottom = panel
        if right - left < 40 or bottom - top < 40:
            raise FigureExportValidationError("page has too many plots for its size")
        plot_box = (
            PillowFigureRenderer._draw_panel_heading(draw, panel, spec)
            if include_details else panel
        )
        unavailable = _unavailable_message(spec)
        if unavailable is not None:
            if include_details:
                drawing.draw_unavailable(draw, plot_box, unavailable)
            else:
                draw.text(
                    ((left + right) / 2, (top + bottom) / 2),
                    str(spec.options.get("unavailable_label", "No data")),
                    fill="#475467", font=drawing.load_font(16), anchor="mm",
                )
            return

        if spec.kind in {PlotKind.RF_CARTESIAN, PlotKind.DELAY_CARTESIAN, PlotKind.RGB_CARTESIAN}:
            maps.draw_cartesian_map(
                draw, plot_box, spec, rgb=spec.kind is PlotKind.RGB_CARTESIAN,
                include_details=include_details,
            )
        elif spec.kind in {PlotKind.RF_POLAR, PlotKind.DELAY_POLAR}:
            maps.draw_polar_map(draw, plot_box, spec, rgb=False)
        elif spec.kind is PlotKind.RGB_POLAR:
            maps.draw_polar_map(draw, plot_box, spec, rgb=True)
        elif spec.kind is PlotKind.TIMELINE_CURRENT:
            timeline.draw_timeline(draw, plot_box, spec, include_details=include_details)
        elif spec.kind is PlotKind.HD_LINE:
            traces.draw_line(draw, plot_box, spec, include_details=include_details)
        elif spec.kind is PlotKind.HD_POLAR:
            traces.draw_polar_line(draw, plot_box, spec, include_details=include_details)
        elif spec.kind is PlotKind.PROBE_LAYOUT:
            probe.draw_probe_layout(draw, plot_box, spec, include_details=include_details)
        elif spec.kind is PlotKind.WAVEFORM_LOCAL_AVERAGE:
            waveforms.draw_waveform_heatmap(draw, plot_box, spec, include_details=include_details)
        else:  # Defensive against future Enum additions without renderer wiring.
            raise FigureExportValidationError(
                f"plot kind {spec.kind.value!r} has no renderer"
            )


def render_live_preview(
    plan: ExportPlan,
    unit_id: int,
    page_index: int,
    *,
    data_provider: PlotDataProvider | None = None,
    renderer: PillowFigureRenderer | None = None,
) -> Image.Image:
    """Render one selected plan page without touching the destination."""

    if unit_id not in plan.unit_ids:
        raise FigureExportValidationError(f"unit {unit_id} is not selected in this plan")
    if isinstance(page_index, bool) or not isinstance(page_index, int):
        raise FigureExportValidationError("page index must be an integer")
    if page_index < 0 or page_index >= len(plan.pages):
        raise FigureExportValidationError(
            f"page index {page_index} is outside 0..{len(plan.pages) - 1}"
        )
    active_renderer = renderer or PillowFigureRenderer()
    return active_renderer.render_preview(
        unit_id, plan.pages[page_index], data_provider=data_provider
    )
