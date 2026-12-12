import AppKit
import SwiftUI

struct PolarMapView: View {
    @Bindable var store: RFMappingStore
    let kind: HeatmapKind
    var forExport = false
    var rfValueRange: FigureScalarRange? = nil

    var body: some View {
        GeometryReader { proxy in
            let size = proxy.size
            let plot = cachedPlot
            let layout = makePolarLayout(size: size, store: store, plot: plot)

            ZStack(alignment: .topLeading) {
                Canvas { context, _ in
                    var context = context
                    drawPolar(
                        context: &context,
                        store: store,
                        plot: plot,
                        layout: layout,
                        kind: kind,
                        drawInteraction: false
                    )
                    if !forExport && kind != .delay {
                        drawRFOverlays(context: &context, grid: NativeOverlayGrid(layout: layout, reversed: store.polarRadiusMode == .displayBottomInner && !store.flipY),
                                       cells: store.savedOverlayCells, preview: store.detectedRFPreview,
                                       settings: store.displayDefaults, resultOnly: kind == .results)
                    }
                }
                if !forExport {
                    PolarInteractionLayer(store: store, layout: layout, size: size)
                }
            }
            .accessibilityRepresentation {
                SpatialPlotAccessibilityRepresentation(
                    store: store,
                    title: accessibilityTitle,
                    matrix: plot.matrix,
                    xGroups: plot.xGroups,
                    yGroups: plot.yGroups,
                    valueDescription: { y, x, value in
                        if kind == .results { return store.savedResultCellDescription(y: plot.yGroups[y], x: plot.xGroups[x]) }
                        if kind == .delay {
                            return value.map { String(format: "%.1f milliseconds", $0) } ?? "no delay"
                        }
                        return "\(store.valueMode.format(value)) \(store.valueMode.unit)"
                    }
                )
            }
        }
        .background(Color.white)
    }

    private var cachedPlot: HeatmapPlot {
        switch kind {
        case .rf:
            store.currentHeatmapPlot().withRange(rfValueRange)
        case .results:
            store.resultsHeatmapPlot()
        case .delay:
            store.delayHeatmapPlot(floor: store.responseFloor)
        }
    }

    private var accessibilityTitle: String {
        kind == .delay ? "Polar delay map" : "Polar RF map"
    }
}

struct PolarLayout {
    let center: CGPoint
    let scale: CGFloat
    let azimuthEdges: [Double]
    var totalDegrees: Double { abs((azimuthEdges.last ?? 0) - (azimuthEdges.first ?? 0)) }

    func theta(at edge: Int) -> Double { (90 - azimuthEdges[edge]) * .pi / 180 }

    var thetaEdges: [Double] {
        guard let last = xGroups.last, last.end + 1 < azimuthEdges.count else { return [] }
        return xGroups.map { theta(at: $0.start) } + [theta(at: last.end + 1)]
    }

    let xGroups: [AxisGroup]
    let yGroups: [AxisGroup]
    let ringRows: [Int]
    let ringSpan: CGFloat
}

struct PolarInteractionLayer: View {
    @Bindable var store: RFMappingStore
    let layout: PolarLayout
    let size: CGSize

    var body: some View {
        ZStack(alignment: .topLeading) {
            Canvas { context, _ in
                if let selected = store.selectedCell,
                   let selectedPath = polarPath(for: selected, layout: layout) {
                    context.stroke(selectedPath, with: .color(.primary), lineWidth: 2)
                }
                if let hover = store.hoverCell,
                   let hoverPath = polarPath(for: hover, layout: layout) {
                    context.stroke(hoverPath, with: .color(.orange), lineWidth: 3)
                }
            }
            .allowsHitTesting(false)

            PointerCaptureView(
                onMove: { point in
                    if let hit = polarCell(at: point, layout: layout) {
                        store.setHover(hit.cell, location: point, extra: "polar ring \(hit.ring + 1)")
                    } else {
                        store.clearHover()
                    }
                },
                onClick: { point, _ in
                    if let hit = polarCell(at: point, layout: layout) {
                        store.selectCell(hit.cell)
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

func makePolarLayout(size: CGSize, store: RFMappingStore, plot: HeatmapPlot) -> PolarLayout {
    let rowCount = max(1, plot.yGroups.count)
    let ringSpan = polarRingSpan(rowCount: rowCount)
    let radiusUnits = CGFloat(innerBlankRows + polarPadRows)
        + CGFloat(rowCount) * ringSpan
    let scale = max(
        0.01,
        min(
            (size.width - 180.0) / (2.0 * radiusUnits),
            (size.height - 130.0) / (2.0 * radiusUnits)
        )
    )
    let center = CGPoint(x: size.width / 2.0, y: size.height / 2.0 + 22.0)
    let ringRows: [Int]
    if store.polarRadiusMode == .matlabRowOneInner {
        ringRows = Array(0..<rowCount).sorted { plot.yGroups[$0].start < plot.yGroups[$1].start }
    } else {
        ringRows = Array((0..<rowCount).reversed())
    }
    return PolarLayout(
        center: center,
        scale: scale,
        azimuthEdges: store.data?.azimuthEdges ?? [],
        xGroups: plot.xGroups,
        yGroups: plot.yGroups,
        ringRows: ringRows,
        ringSpan: ringSpan
    )
}

private func drawPolar(
    context: inout GraphicsContext,
    store: RFMappingStore,
    plot: HeatmapPlot,
    layout: PolarLayout,
    kind: HeatmapKind,
    drawInteraction: Bool = true
) {
    let isDelay = kind == .delay
    let resultOnly = kind == .results
    drawTitle(
        context: &context,
        title: isDelay
            ? "Polar delay map - peak displayed bin center"
            : (resultOnly ? store.resultsPlotTitle : "Polar RF map · \(store.plotWindowLabel)"),
        subtitle: "\(String(format: "%.1f", layout.totalDegrees))° span · \(store.polarRadiusMode.rawValue)"
    )

    let innerRadius = CGFloat(innerBlankRows) * layout.scale
    context.fill(
        Path(ellipseIn: CGRect(x: layout.center.x - innerRadius, y: layout.center.y - innerRadius, width: innerRadius * 2, height: innerRadius * 2)),
        with: .color(Color.white)
    )
    context.stroke(
        Path(ellipseIn: CGRect(x: layout.center.x - innerRadius, y: layout.center.y - innerRadius, width: innerRadius * 2, height: innerRadius * 2)),
        with: .color(plotInk),
        lineWidth: 0.5
    )

    let thetaEdges = layout.thetaEdges
    guard !thetaEdges.isEmpty else {
        context.draw(Text("Angular coordinates unavailable"), at: layout.center)
        return
    }

    for (ringIndex, displayRow) in layout.ringRows.enumerated() {
        let rInner = CGFloat(innerBlankRows) + CGFloat(ringIndex) * layout.ringSpan
        let rOuter = rInner + layout.ringSpan
        for col in layout.xGroups.indices {
            let value = plot.matrix[displayRow][col]
            let fill = isDelay
                ? delayColor(value, low: plot.low, high: plot.high)
                : store.rfMapPalette.color(value, low: plot.low, high: plot.high)
            let path = polarCellPath(
                center: layout.center,
                scale: layout.scale,
                rInner: Double(rInner),
                rOuter: Double(rOuter),
                thetaStart: thetaEdges[col],
                thetaEnd: thetaEdges[col + 1]
            )
            if value == nil && !resultOnly { drawMissingHatch(context: &context, path: path) }
            else { context.fill(path, with: .color(resultOnly ? .white : fill)) }
        }
    }

    if drawInteraction {
        if let selected = store.selectedCell, let selectedPath = polarPath(for: selected, layout: layout) {
            context.stroke(selectedPath, with: .color(.primary), lineWidth: 2)
        }
        if let hover = store.hoverCell, let hoverPath = polarPath(for: hover, layout: layout) {
            context.stroke(hoverPath, with: .color(.orange), lineWidth: 3)
        }
    }

    let outer = (
        CGFloat(innerBlankRows) + CGFloat(layout.yGroups.count) * layout.ringSpan
    ) * layout.scale
    context.stroke(
        Path(ellipseIn: CGRect(x: layout.center.x - outer, y: layout.center.y - outer, width: outer * 2, height: outer * 2)),
        with: .color(plotInk),
        lineWidth: 1
    )
    context.draw(
        Text("x columns span visual angle").font(.system(size: 11)).foregroundStyle(plotInk),
        at: CGPoint(x: layout.center.x, y: layout.center.y - outer - 18),
        anchor: .center
    )
    context.draw(
        Text(isDelay ? "Peak time" : resultOnly ? "Saved detection masks" : store.valueMode.rawValue)
            .font(.system(size: 11))
            .foregroundStyle(plotInk),
        at: CGPoint(x: layout.center.x, y: layout.center.y + outer + 22),
        anchor: .center
    )
    if !resultOnly { drawColorbar(
        context: &context,
        x: layout.center.x + outer + 34,
        y: layout.center.y - min(220, outer * 2) / 2,
        height: min(220, outer * 2),
        low: plot.low,
        high: plot.high,
        palette: isDelay ? nil : store.rfMapPalette,
        suffix: isDelay ? " ms" : store.valueMode.suffix,
        hasMissing: plot.matrix.contains { $0.contains(nil) }
    ) }
}

func polarCellPath(
    center: CGPoint,
    scale: CGFloat,
    rInner: Double,
    rOuter: Double,
    thetaStart: Double,
    thetaEnd: Double,
    arcSegments: Int = 16
) -> Path {
    let nArc = max(2, arcSegments)
    var points: [CGPoint] = []
    for index in 0..<nArc {
        let t = thetaStart + (thetaEnd - thetaStart) * Double(index) / Double(nArc - 1)
        points.append(CGPoint(x: center.x + CGFloat(rOuter * cos(t)) * scale, y: center.y - CGFloat(rOuter * sin(t)) * scale))
    }
    for index in stride(from: nArc - 1, through: 0, by: -1) {
        let t = thetaStart + (thetaEnd - thetaStart) * Double(index) / Double(nArc - 1)
        points.append(CGPoint(x: center.x + CGFloat(rInner * cos(t)) * scale, y: center.y - CGFloat(rInner * sin(t)) * scale))
    }
    var path = Path()
    guard let first = points.first else { return path }
    path.move(to: first)
    for point in points.dropFirst() {
        path.addLine(to: point)
    }
    path.closeSubpath()
    return path
}

/// Keeps broad polar sectors visibly curved without paying the full sampling
/// cost for every narrow sector. In particular, a single 360-degree sector
/// needs more than three samples because its first and last points coincide.
func polarArcSampleCount(thetaStart: Double, thetaEnd: Double) -> Int {
    guard thetaStart.isFinite, thetaEnd.isFinite else { return 16 }
    let maximumStep = Double.pi / 8.0
    let cappedSpan = min(abs(thetaEnd - thetaStart), 4.0 * Double.pi)
    return max(3, min(33, Int(ceil(cappedSpan / maximumStep)) + 1))
}

func polarPath(for cell: CellRef, layout: PolarLayout) -> Path? {
    guard let displayRow = layout.yGroups.firstIndex(where: { $0.start <= cell.yStart && cell.yStart <= $0.end }),
          let ringIndex = layout.ringRows.firstIndex(of: displayRow),
          let col = layout.xGroups.firstIndex(where: { $0.start <= cell.xStart && cell.xStart <= $0.end }) else {
        return nil
    }
    let group = layout.xGroups[col]
    guard group.end + 1 < layout.azimuthEdges.count else { return nil }
    let thetaStart = layout.theta(at: group.start)
    let thetaEnd = layout.theta(at: group.end + 1)
    return polarCellPath(
        center: layout.center,
        scale: layout.scale,
        rInner: Double(
            CGFloat(innerBlankRows) + CGFloat(ringIndex) * layout.ringSpan
        ),
        rOuter: Double(
            CGFloat(innerBlankRows) + CGFloat(ringIndex + 1) * layout.ringSpan
        ),
        thetaStart: thetaStart,
        thetaEnd: thetaEnd
    )
}

func polarCell(at point: CGPoint, layout: PolarLayout) -> (ring: Int, cell: CellRef)? {
    let dx = Double((point.x - layout.center.x) / layout.scale)
    let dy = Double((layout.center.y - point.y) / layout.scale)
    let radius = hypot(dx, dy)
    let ringSpan = max(Double(layout.ringSpan), Double.ulpOfOne)
    let outerRadius = Double(innerBlankRows) + Double(layout.yGroups.count) * ringSpan
    guard radius >= Double(innerBlankRows), radius < outerRadius else {
        return nil
    }
    let ring = Int(floor((radius - Double(innerBlankRows)) / ringSpan))
    guard layout.ringRows.indices.contains(ring) else { return nil }
    let displayRow = layout.ringRows[ring]
    guard let first = layout.azimuthEdges.first, let last = layout.azimuthEdges.last else { return nil }
    let azimuth = 90 - atan2(dy, dx) * 180 / .pi
    let direction = last > first ? 1.0 : -1.0
    let offset = ((azimuth - first) * direction).truncatingRemainder(dividingBy: 360)
    let delta = offset < 0 ? offset + 360 : offset
    guard delta < abs(last - first), let col = layout.xGroups.firstIndex(where: {
        (layout.azimuthEdges[$0.end + 1] - first) * direction > delta
    }) else { return nil }
    let yGroup = layout.yGroups[displayRow]
    let xGroup = layout.xGroups[col]
    return (ring, CellRef(yStart: yGroup.start, yEnd: yGroup.end, xStart: xGroup.start, xEnd: xGroup.end))
}
