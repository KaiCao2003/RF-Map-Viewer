import SwiftUI

let singletonYReferenceColumns = 30
let singletonYReferenceRows = 7

struct SpatialGridDimensions: Equatable {
    let cellWidth: CGFloat
    let cellHeight: CGFloat
    let gridWidth: CGFloat
    let gridHeight: CGFloat
}

/// Fits a spatial grid while preserving the legacy 30-column by 7-row visual
/// proportion for data that scientifically contains only one y row.
func spatialGridDimensions(
    availableWidth: CGFloat,
    availableHeight: CGFloat,
    columns: Int,
    rows: Int,
    minimumCellWidth: CGFloat = 0
) -> SpatialGridDimensions {
    let columns = max(1, columns)
    let rows = max(1, rows)
    let width = max(0, availableWidth)
    let height = max(0, availableHeight)
    if rows == 1 {
        let aspect = CGFloat(singletonYReferenceColumns) / CGFloat(singletonYReferenceRows)
        var gridWidth = min(width, height * aspect)
        let cellWidth = max(minimumCellWidth, gridWidth / CGFloat(columns))
        gridWidth = cellWidth * CGFloat(columns)
        let gridHeight = gridWidth / aspect
        return SpatialGridDimensions(
            cellWidth: cellWidth,
            cellHeight: gridHeight,
            gridWidth: gridWidth,
            gridHeight: gridHeight
        )
    }

    let cell = max(
        minimumCellWidth,
        min(width / CGFloat(columns), height / CGFloat(rows))
    )
    return SpatialGridDimensions(
        cellWidth: cell,
        cellHeight: cell,
        gridWidth: cell * CGFloat(columns),
        gridHeight: cell * CGFloat(rows)
    )
}

/// Returns the visual radial width assigned to one scientific y row.
func polarRingSpan(rowCount: Int) -> CGFloat {
    CGFloat(rowCount == 1 ? singletonYReferenceRows : 1)
}

struct HeatmapLayout {
    let x0: CGFloat
    let y0: CGFloat
    let cellWidth: CGFloat
    let cellHeight: CGFloat
    let gridWidth: CGFloat
    let gridHeight: CGFloat
    let xGroups: [AxisGroup]
    let yGroups: [AxisGroup]

    func fillRect(column: Int, row: Int) -> CGRect {
        plotCellFillRect(in: CGRect(x: x0, y: y0, width: gridWidth, height: gridHeight),
                         column: column, row: row, width: cellWidth, height: cellHeight)
    }

    func cellRef(at point: CGPoint) -> CellRef? {
        guard x0 <= point.x, point.x < x0 + gridWidth, y0 <= point.y, point.y < y0 + gridHeight else {
            return nil
        }
        let groupIndex = Int((point.x - x0) / cellWidth)
        let displayY = Int((point.y - y0) / cellHeight)
        guard xGroups.indices.contains(groupIndex), yGroups.indices.contains(displayY) else {
            return nil
        }
        let yGroup = yGroups[displayY]
        let xGroup = xGroups[groupIndex]
        return CellRef(yStart: yGroup.start, yEnd: yGroup.end, xStart: xGroup.start, xEnd: xGroup.end)
    }

    func rect(for cellRef: CellRef) -> CGRect? {
        guard let groupIndex = xGroups.firstIndex(where: { $0.start <= cellRef.xStart && cellRef.xStart <= $0.end }),
              let displayY = yGroups.firstIndex(where: { $0.start <= cellRef.yStart && cellRef.yStart <= $0.end }) else {
            return nil
        }
        return CGRect(
            x: x0 + CGFloat(groupIndex) * cellWidth,
            y: y0 + CGFloat(displayY) * cellHeight,
            width: cellWidth,
            height: cellHeight
        )
    }
}

/// PDF readers antialias adjacent paths independently. In row-major order
/// the next opaque bin covers the extra paint at its exact left or top edge.
/// Limit this to fills so hit testing and detector outlines stay on the grid.
func plotCellFillRect(in grid: CGRect, column: Int, row: Int, width: CGFloat, height: CGFloat) -> CGRect {
    let x = grid.minX + CGFloat(column) * width
    let y = grid.minY + CGFloat(row) * height
    return CGRect(x: x, y: y, width: min(width + 1, grid.maxX - x), height: min(height + 1, grid.maxY - y))
}

func makeHeatmapPlot(
    store: RFMappingStore,
    matrix: OptionalMatrix,
    fixedRange: (Double, Double)? = nil,
    smooth: Bool = true
) -> HeatmapPlot {
    let prepared = store.preparePlotMatrix(matrix, smooth: smooth)
    let range = fixedRange ?? finiteMinMax(prepared.0)
    return HeatmapPlot(matrix: prepared.0, xGroups: prepared.1, yGroups: prepared.2, low: range.0, high: range.1)
}

func makeHeatmapLayout(size: CGSize, plot: HeatmapPlot, margins: EdgeInsets = EdgeInsets(top: 56, leading: 78, bottom: 68, trailing: 104)) -> HeatmapLayout {
    let plotWidth = max(10, size.width - margins.leading - margins.trailing)
    let plotHeight = max(10, size.height - margins.top - margins.bottom)
    let rows = max(1, plot.yGroups.count)
    let cols = max(1, plot.xGroups.count)
    let dimensions = spatialGridDimensions(
        availableWidth: plotWidth,
        availableHeight: plotHeight,
        columns: cols,
        rows: rows
    )
    let x0 = margins.leading + (plotWidth - dimensions.gridWidth) / 2.0
    let y0 = margins.top + (plotHeight - dimensions.gridHeight) / 2.0
    return HeatmapLayout(
        x0: x0,
        y0: y0,
        cellWidth: dimensions.cellWidth,
        cellHeight: dimensions.cellHeight,
        gridWidth: dimensions.gridWidth,
        gridHeight: dimensions.gridHeight,
        xGroups: plot.xGroups,
        yGroups: plot.yGroups
    )
}

func drawHeatmap(
    context: inout GraphicsContext,
    store: RFMappingStore,
    plot: HeatmapPlot,
    layout: HeatmapLayout,
    title: String,
    subtitle: String,
    palette: RFMapPalette?,
    valueSuffix: String = "",
    drawLegend: Bool = true,
    drawInteraction: Bool = true,
    resultOnly: Bool = false
) {
    drawTitle(context: &context, title: title, subtitle: subtitle)

    for displayY in plot.matrix.indices {
        for groupIndex in plot.matrix[displayY].indices {
            let rect = layout.fillRect(column: groupIndex, row: displayY)
            let value = plot.matrix[displayY][groupIndex]
            let fill = palette?.color(value, low: plot.low, high: plot.high)
                ?? delayColor(value, low: plot.low, high: plot.high)
            if value == nil && !resultOnly {
                drawMissingHatch(context: &context, path: Path(rect))
            } else {
                context.fill(Path(rect), with: .color(resultOnly ? .white : fill), style: FillStyle(antialiased: false))
            }
        }
    }

    if drawInteraction {
        drawSelectionAndHover(context: &context, store: store, layout: layout)
    }
    drawAxes(context: &context, store: store, layout: layout)
    if drawLegend {
        drawColorbar(
            context: &context,
            x: layout.x0 + layout.gridWidth + 36,
            y: layout.y0,
            height: min(220, layout.gridHeight),
            low: plot.low,
            high: plot.high,
            palette: palette,
            suffix: valueSuffix,
            hasMissing: plot.matrix.contains { $0.contains(nil) }
        )
    }
}

struct RectangularPlotInteractionLayer: View {
    @Bindable var store: RFMappingStore
    let layout: HeatmapLayout
    let size: CGSize

    var body: some View {
        ZStack(alignment: .topLeading) {
            Canvas { context, _ in
                var context = context
                drawSelectionAndHover(context: &context, store: store, layout: layout)
            }
            .allowsHitTesting(false)

            PointerCaptureView(
                onMove: { point in
                    if let cell = layout.cellRef(at: point) {
                        store.setHover(cell, location: point)
                    } else {
                        store.clearHover()
                    }
                },
                onClick: { point, _ in
                    if let cell = layout.cellRef(at: point) {
                        store.selectCell(cell)
                    }
                },
                onLeave: store.clearHover
            )

            if let cell = store.hoverCell, let location = store.hoverLocation {
                PlotTooltip(text: store.tooltipText(cell), location: location, canvasSize: size)
            }
        }
    }
}

let plotInk = Color(red: 0.22, green: 0.26, blue: 0.32)

func drawTitle(context: inout GraphicsContext, title: String, subtitle: String) {
    guard context.environment.figurePageStyle == .detailed else { return }
    let available = max(1, context.clipBoundingRect.width - 32)
    for (line, y, font, color) in [(title, 21.0, Font.system(size: 15, weight: .semibold), Color.black),
                                  (subtitle, 43.0, Font.system(size: 11), plotInk)] {
        let text = context.resolve(Text(line).font(font).foregroundStyle(color))
        let width = text.measure(in: CGSize(width: 10_000, height: 22)).width
        var drawing = context
        drawing.translateBy(x: 16, y: y)
        let scale = min(1, available / max(1, width))
        drawing.scaleBy(x: scale, y: scale)
        drawing.draw(text, at: .zero, anchor: .leading)
    }
}

func drawAxes(context: inout GraphicsContext, store: RFMappingStore, layout: HeatmapLayout) {
    guard let data = store.data else { return }
    let border = Path(CGRect(x: layout.x0, y: layout.y0, width: layout.gridWidth, height: layout.gridHeight))
    context.stroke(border, with: .color(plotInk), lineWidth: 1)

    let presentation = context.environment.figurePageStyle == .presentation
    let axes = data.spatialAxes
    let elevation = presentation && axes.squareStimulus && axes.yUnit == "°"
    let azimuth = presentation && axes.squareStimulus && axes.xUnit == "°"
        && data.xPositions[0] < 0 && abs(data.xPositions[0] + data.xPositions[data.nX - 1]) <= abs(data.xPositions[0]) * 1e-9
    let tickIndices = axisTickIndices(count: layout.xGroups.count, extent: layout.gridWidth, spacing: 42)
    for index in tickIndices {
        let group = layout.xGroups[index]
        let x = layout.x0 + (CGFloat(index) + 0.5) * layout.cellWidth
        var tick = Path()
        tick.move(to: CGPoint(x: x, y: layout.y0 + layout.gridHeight))
        tick.addLine(to: CGPoint(x: x, y: layout.y0 + layout.gridHeight + 5))
        context.stroke(tick, with: .color(plotInk), lineWidth: 1)
        let pos = (data.xPositions[group.start] + data.xPositions[group.end]) / 2.0
        context.draw(
            Text(formatPos(pos)).font(.system(size: 10)).foregroundStyle(plotInk),
            at: CGPoint(x: x, y: layout.y0 + layout.gridHeight + 18),
            anchor: .center
        )
    }

    for displayY in axisTickIndices(count: layout.yGroups.count, extent: layout.gridHeight, spacing: 14) {
        let group = layout.yGroups[displayY]
        let y = layout.y0 + (CGFloat(displayY) + 0.5) * layout.cellHeight
        var tick = Path()
        tick.move(to: CGPoint(x: layout.x0 - 5, y: y))
        tick.addLine(to: CGPoint(x: layout.x0, y: y))
        context.stroke(tick, with: .color(plotInk), lineWidth: 1)
        let pos = (data.yPositions[group.start] + data.yPositions[group.end]) / 2.0
        let label = presentation ? formatPos(elevation ? data.yPositions[data.nY / 2] - pos : pos)
            : group.start == group.end
            ? "\(group.start + 1) / \(formatPos(pos))"
            : "\(group.start + 1)-\(group.end + 1) / \(formatPos(pos))"
        context.draw(
            Text(label).font(.system(size: 9)).foregroundStyle(plotInk),
            at: CGPoint(x: layout.x0 - 10, y: y),
            anchor: .trailing
        )
    }

    let xName = azimuth ? "Azimuth" : "x position"
    let yName = elevation ? "Elevation" : presentation ? "y position" : "yIdx / y"
    let xTitle = axes.xUnit.isEmpty ? xName : "\(xName) (\(axes.xUnit))"
    let yTitle = axes.yUnit.isEmpty ? yName : "\(yName) (\(axes.yUnit))"
    context.drawLayer { layer in
        layer.translateBy(x: layout.x0 - 64, y: layout.y0 + layout.gridHeight / 2)
        layer.rotate(by: .degrees(-90))
        layer.draw(
            Text(yTitle).font(.system(size: 10)).foregroundStyle(plotInk),
            at: .zero,
            anchor: .center
        )
    }

    context.draw(
        Text(xTitle).font(.system(size: 11)).foregroundStyle(plotInk),
        at: CGPoint(x: layout.x0 + layout.gridWidth / 2.0, y: layout.y0 + layout.gridHeight + 44),
        anchor: .center
    )
}

/// Sample the same palette used by the data cells, including the two endpoints
/// and the midpoint, then draw one continuous gradient in the PDF or canvas.
func drawVerticalColorScale(context: inout GraphicsContext, rect: CGRect, color: (Double) -> Color) {
    let gradient = Gradient(colors: (0...100).map { color(Double($0) / 100) })
    context.fill(Path(rect), with: .linearGradient(
        gradient, startPoint: CGPoint(x: rect.midX, y: rect.maxY), endPoint: CGPoint(x: rect.midX, y: rect.minY)
    ))
}

func drawColorbar(
    context: inout GraphicsContext,
    x: CGFloat,
    y: CGFloat,
    height: CGFloat,
    low: Double,
    high: Double,
    palette: RFMapPalette?,
    suffix: String,
    hasMissing: Bool
) {
    let width: CGFloat = 16
    let rect = CGRect(x: x, y: y, width: width, height: height)
    drawVerticalColorScale(context: &context, rect: rect) { fraction in
        let value = low + (high - low) * fraction
        return palette?.color(value, low: low, high: high)
            ?? delayColor(value, low: low, high: high)
    }
    context.stroke(Path(rect), with: .color(plotInk), lineWidth: 1)
    let unit = suffix.trimmingCharacters(in: .whitespaces)
    context.draw(Text(unit).font(.system(size: 10, weight: .medium)).foregroundStyle(plotInk),
                 at: CGPoint(x: x, y: y - 13), anchor: .leading)
    let labelFormat = "%.3g"
    context.draw(
        Text(String(format: labelFormat, high)).font(.system(size: 9)).foregroundStyle(plotInk),
        at: CGPoint(x: x + width + 8, y: y),
        anchor: .leading
    )
    if palette == .difference {
        context.draw(
            Text("0").font(.system(size: 9)).foregroundStyle(plotInk),
            at: CGPoint(x: x + width + 8, y: y + height / 2),
            anchor: .leading
        )
    }
    context.draw(
        Text(String(format: labelFormat, low)).font(.system(size: 9)).foregroundStyle(plotInk),
        at: CGPoint(x: x + width + 8, y: y + height),
        anchor: .leading
    )
    if hasMissing {
        let label = palette == nil ? "No peak" : "No data"
        drawMissingKey(context: &context, x: x, y: y + height + 12, label: label)
    }
}

func axisTickIndices(count: Int, extent: CGFloat, spacing: CGFloat) -> [Int] {
    guard count > 1 else { return count == 1 ? [0] : [] }
    let intervals = min(count - 1, max(1, Int(extent * CGFloat(count - 1) / CGFloat(count) / spacing)))
    if extent < spacing * 1.5 { return [count / 2] }
    return (0...intervals).map { Int((Double($0 * (count - 1)) / Double(intervals)).rounded()) }
}

func drawSelectionAndHover(context: inout GraphicsContext, store: RFMappingStore, layout: HeatmapLayout) {
    if let selected = store.selectedCell, let rect = layout.rect(for: selected) {
        context.stroke(Path(rect.insetBy(dx: 1, dy: 1)), with: .color(.primary), lineWidth: 2)
        context.stroke(Path(rect.insetBy(dx: 3, dy: 3)), with: .color(.white), lineWidth: 1)
    }
    if let hover = store.hoverCell, let rect = layout.rect(for: hover) {
        context.stroke(Path(rect.insetBy(dx: 1, dy: 1)), with: .color(.orange), lineWidth: 3)
    }
}

struct PlotTooltip: View {
    let text: String
    let location: CGPoint
    let canvasSize: CGSize
    let visibleRect: CGRect?

    init(text: String, location: CGPoint, canvasSize: CGSize, visibleRect: CGRect? = nil) {
        self.text = text
        self.location = location
        self.canvasSize = canvasSize
        self.visibleRect = visibleRect
    }

    var body: some View {
        Text(text)
            .font(.system(size: 11, design: .monospaced))
            .foregroundStyle(.white)
            .padding(8)
            .frame(width: 210, alignment: .leading)
            .background(Color(nsColor: .textColor).opacity(0.92), in: RoundedRectangle(cornerRadius: 6))
            .position(position)
            .allowsHitTesting(false)
    }

    private var position: CGPoint {
        let width: CGFloat = 210
        let lineCount = max(1, text.split(separator: "\n", omittingEmptySubsequences: false).count)
        let height = max(92, CGFloat(lineCount) * 14 + 16)
        let bounds = visibleRect ?? CGRect(origin: .zero, size: canvasSize)
        var x = location.x + width / 2.0 + 16
        var y = location.y + height / 2.0 + 16
        if x + width / 2.0 > bounds.maxX - 8 {
            x = location.x - width / 2.0 - 16
        }
        if y + height / 2.0 > bounds.maxY - 8 {
            y = location.y - height / 2.0 - 16
        }
        x = max(bounds.minX + width / 2.0 + 8, min(bounds.maxX - width / 2.0 - 8, x))
        y = max(bounds.minY + height / 2.0 + 8, min(bounds.maxY - height / 2.0 - 8, y))
        return CGPoint(x: x, y: y)
    }
}

/// Clip to the exact native cell or annular sector. Keeping missing bins
/// opaque avoids confusing absent exposure with valid low values.
func drawMissingHatch(context: inout GraphicsContext, path: Path) {
    let rect = path.boundingRect
    guard rect.width > 0, rect.height > 0 else { return }
    context.fill(path, with: .color(Color(red: 230 / 255, green: 232 / 255, blue: 235 / 255)))
    var clipped = context
    clipped.clip(to: path)
    var lines = Path()
    for offset in stride(from: CGFloat(0), through: rect.width + rect.height, by: 7) {
        lines.move(to: CGPoint(x: rect.minX + offset, y: rect.minY))
        lines.addLine(to: CGPoint(x: rect.minX + offset - rect.height, y: rect.maxY))
    }
    clipped.stroke(lines, with: .color(Color(red: 169 / 255, green: 171 / 255, blue: 177 / 255)), lineWidth: 1)
}

func drawMissingKey(context: inout GraphicsContext, x: CGFloat, y: CGFloat, label: String) {
    drawMissingHatch(context: &context, path: Path(CGRect(x: x, y: y, width: 13, height: 13)))
    context.draw(Text(label).font(.system(size: 9)).foregroundStyle(plotInk),
                 at: CGPoint(x: x + 17, y: y + 6.5), anchor: .leading)
}
