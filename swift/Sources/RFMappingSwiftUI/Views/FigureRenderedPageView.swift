import SwiftUI

private struct FigurePageStyleKey: EnvironmentKey {
    static let defaultValue = FigurePageStyle.detailed
}

extension EnvironmentValues {
    var figurePageStyle: FigurePageStyle {
        get { self[FigurePageStyleKey.self] }
        set { self[FigurePageStyleKey.self] = newValue }
    }
}

struct FigureRenderedPageView: View {
    let descriptor: FigurePageRenderDescriptor
    let data: RFMappingData
    var editor: FigureExportWorkspace? = nil

    var body: some View {
        VStack(spacing: 10) {
            if descriptor.pageStyle == .detailed {
                HStack(alignment: .firstTextBaseline) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(descriptor.pageName)
                            .font(.system(size: 18, weight: .bold))
                        Text(descriptor.unitLabel)
                            .font(.system(size: 11))
                            .foregroundStyle(.secondary)
                    }
                    Spacer()
                    Text("Page \(descriptor.pageIndex + 1)")
                        .font(.system(size: 10))
                        .foregroundStyle(.secondary)
                }
                .padding(.horizontal, 14)
                .padding(.top, 10)
            }

            GeometryReader { proxy in
                let frames = descriptor.frames.isEmpty ? FigureGrid.automatic(descriptor.plots.count) : descriptor.frames
                let boxes = FigureGrid.panelBoxes(frames, count: descriptor.plots.count, in: proxy.size)
                ZStack(alignment: .topLeading) {
                    if descriptor.plots.isEmpty {
                        FigureExportPlaceholderView(
                            title: "Empty page",
                            message: "Add at least one plot before exporting."
                        )
                    } else {
                        ForEach(Array(descriptor.plots.enumerated()), id: \.element.id) { index, plot in
                            let box = boxes[index]
                            FigureExportPlotView(
                                plot: plot,
                                descriptor: descriptor,
                                data: data
                            )
                            .frame(width: box.width, height: box.height)
                            .clipped()
                            .overlay {
                                if let editor, frames.indices.contains(index) {
                                    FigureFrameHandle(id: plot.id, title: plot.kind.label, frame: frames[index], gridSize: proxy.size, workspace: editor)
                                }
                            }
                            .position(x: box.midX, y: box.midY)
                        }
                    }
                }
            }
            .padding(.horizontal, 10)
            .padding(.bottom, 10)
        }
        .background(Color.white)
        .environment(\.colorScheme, .light)
        .environment(\.figurePageStyle, descriptor.pageStyle)
    }


}

private struct FigureExportPlotView: View {
    let plot: FigurePlotRenderDescriptor
    let descriptor: FigurePageRenderDescriptor
    let data: RFMappingData

    @ViewBuilder
    var body: some View {
        Group {
            if let placeholder = plot.placeholder {
                FigureExportPlaceholderView(title: plot.kind.label, message: placeholder)
            } else if let curve = plot.hdCurve {
                HDCurveExportView(
                    title: plot.kind.label,
                    curve: curve,
                    polar: plot.kind == .hdPolar,
                    snapshot: descriptor.viewerSnapshot,
                    unitID: descriptor.unitID
                )
            } else if let probePayload = plot.probePayload {
                ProbeGeometryExportView(payload: probePayload)
            } else if let waveformPayload = plot.waveformPayload {
                WaveformExportView(
                    payload: waveformPayload,
                    amplitudeLimitMicrovolts: plot.waveformAmplitudeLimitMicrovolts
                        ?? waveformPayload.amplitudeLimitMicrovolts
                )
            } else {
                ExistingRFExportPlotView(
                    data: data,
                    snapshot: descriptor.viewerSnapshot,
                    groups: descriptor.layoutGroups,
                    unitID: descriptor.unitID,
                    kind: plot.kind,
                    rfValueRange: plot.rfValueRange
                )
                // `@State` owns an isolated store. Force a fresh identity when
                // previewing another unit so SwiftUI cannot retain the prior
                // unit's store under the same reusable plot placement ID.
                .id("\(descriptor.unitID):\(plot.kind.rawValue):\(plot.id.uuidString)")
            }
        }
        // Preview and final rendering stay deterministic; interacting with a
        // preview plot must not create state that is absent from the export.
        .allowsHitTesting(false)
    }
}

private struct ExistingRFExportPlotView: View {
    @State private var store: RFMappingStore
    let kind: FigureExportPlotKind
    let rfValueRange: FigureScalarRange?

    init(
        data: RFMappingData,
        snapshot: ViewerSyncState,
        groups: FigureLayoutGroups?,
        unitID: Int,
        kind: FigureExportPlotKind,
        rfValueRange: FigureScalarRange?
    ) {
        let isolated = RFMappingStore(
            initialData: data,
            loadDefault: false,
            discoverJSONChoices: false,
            discoverCompanions: false,
            unitQualityFilterEnabled: false
        )
        isolated.applyFigureSnapshot(snapshot, groups: groups)
        isolated.selectUnitID(unitID, resetInteraction: false)
        isolated.clearHover()
        if kind == .rgbCartesian { isolated.spatialPlotFormat = .rectangular }
        if kind == .rgbPolar { isolated.spatialPlotFormat = .polar }
        _store = State(initialValue: isolated)
        self.kind = kind
        self.rfValueRange = rfValueRange
    }

    @ViewBuilder
    var body: some View {
        switch kind {
        case .rfCartesian:
            if let rfValueRange {
                SharedRFExportPlotView(
                    store: store,
                    valueRange: rfValueRange,
                    polar: false
                )
            } else {
                HeatmapView(store: store, kind: .rf)
            }
        case .rfPolar:
            if let rfValueRange {
                SharedRFExportPlotView(
                    store: store,
                    valueRange: rfValueRange,
                    polar: true
                )
            } else {
                PolarMapView(store: store, kind: .rf)
            }
        case .delayCartesian:
            HeatmapView(store: store, kind: .delay)
        case .delayPolar:
            PolarMapView(store: store, kind: .delay)
        case .rgbCartesian, .rgbPolar:
            RGBMapView(store: store)
        case .timelineCurrent:
            TimelineExportView(store: store)
        case .hdLine, .hdPolar:
            FigureExportPlaceholderView(
                title: kind.label,
                message: "HD renderer payload was not resolved."
            )
        case .probe:
            FigureExportPlaceholderView(
                title: kind.label,
                message: "Probe renderer payload was not resolved."
            )
        case .waveformLocalAverage:
            FigureExportPlaceholderView(
                title: kind.label,
                message: "Waveform renderer payload was not resolved."
            )
        }
    }
}

private struct SharedRFExportPlotView: View {
    @Bindable var store: RFMappingStore
    let valueRange: FigureScalarRange
    let polar: Bool

    var body: some View {
        GeometryReader { proxy in
            let source = store.currentHeatmapPlot()
            let plot = HeatmapPlot(
                matrix: source.matrix,
                xGroups: source.xGroups,
                yGroups: source.yGroups,
                low: valueRange.vmin,
                high: valueRange.vmax
            )
            Canvas { context, size in
                var context = context
                if polar {
                    drawPolarRF(
                        context: &context,
                        size: size,
                        plot: plot
                    )
                } else {
                    let layout = makeHeatmapLayout(size: size, plot: plot)
                    drawHeatmap(
                        context: &context,
                        store: store,
                        plot: plot,
                        layout: layout,
                        title: "2D RF map - \(store.currentMatrixLabel())",
                        subtitle: unitSubtitle,
                        palette: store.palette,
                        valueSuffix: store.valueMode.suffix,
                        drawInteraction: false
                    )
                }
            }
        }
        .background(Color.white)
    }

    private var unitSubtitle: String {
        guard store.hasSelectedUnit, let selectedUnitID = store.selectedUnitID else {
            return "Unit N/A"
        }
        return "Unit \(String(format: "%03d", store.unitIndex)) / cluster \(selectedUnitID)"
    }

    private func drawPolarRF(
        context: inout GraphicsContext,
        size: CGSize,
        plot: HeatmapPlot
    ) {
        let layout = makePolarLayout(size: size, store: store, plot: plot)
        drawTitle(
            context: &context,
            title: "Polar RF map - \(store.currentMatrixLabel())",
            subtitle: "total_deg inferred: \(String(format: "%.0f", layout.totalDegrees)); "
                + "radius: \(store.polarRadiusMode.rawValue)"
        )

        let innerRadius = CGFloat(innerBlankRows) * layout.scale
        let innerCircle = Path(ellipseIn: CGRect(
            x: layout.center.x - innerRadius,
            y: layout.center.y - innerRadius,
            width: innerRadius * 2,
            height: innerRadius * 2
        ))
        context.fill(innerCircle, with: .color(Color.white))
        context.stroke(innerCircle, with: .color(.secondary), lineWidth: 0.5)

        let thetaEdges = layout.thetaEdges
        guard !thetaEdges.isEmpty else { return }
        for (ringIndex, displayRow) in layout.ringRows.enumerated() {
            let rInner = CGFloat(innerBlankRows) + CGFloat(ringIndex) * layout.ringSpan
            let rOuter = rInner + layout.ringSpan
            for column in layout.xGroups.indices {
                let path = polarCellPath(
                    center: layout.center,
                    scale: layout.scale,
                    rInner: Double(rInner),
                    rOuter: Double(rOuter),
                    thetaStart: thetaEdges[column],
                    thetaEnd: thetaEdges[column + 1]
                )
                context.fill(
                    path,
                    with: .color(paletteColor(
                        plot.matrix[displayRow][column],
                        low: plot.low,
                        high: plot.high,
                        palette: store.palette
                    ))
                )
            }
        }

        let outer = (
            CGFloat(innerBlankRows) + CGFloat(layout.yGroups.count) * layout.ringSpan
        ) * layout.scale
        context.stroke(
            Path(ellipseIn: CGRect(
                x: layout.center.x - outer,
                y: layout.center.y - outer,
                width: outer * 2,
                height: outer * 2
            )),
            with: .color(.secondary),
            lineWidth: 1
        )
        context.draw(
            Text("x columns span visual angle")
                .font(.system(size: 11))
                .foregroundStyle(.secondary),
            at: CGPoint(x: layout.center.x, y: layout.center.y - outer - 18),
            anchor: .center
        )
        context.draw(
            Text("RF values: \(store.valueMode.rawValue)")
                .font(.system(size: 11))
                .foregroundStyle(.secondary),
            at: CGPoint(x: layout.center.x, y: layout.center.y + outer + 22),
            anchor: .center
        )
        drawColorbar(
            context: &context,
            x: layout.center.x + outer + 34,
            y: layout.center.y - min(220, outer * 2) / 2,
            height: min(220, outer * 2),
            low: plot.low,
            high: plot.high,
            palette: store.palette,
            suffix: store.valueMode.suffix
        )
    }
}

private struct FigureExportPlaceholderView: View {
    let title: String
    let message: String

    var body: some View {
        VStack(spacing: 8) {
            Image(systemName: "exclamationmark.triangle")
                .font(.system(size: 26))
                .foregroundStyle(.orange)
            Text(title).font(.headline)
            Text(message)
                .font(.caption)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
                .textSelection(.enabled)
        }
        .padding(16)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Color.white)
        .overlay(RoundedRectangle(cornerRadius: 6).stroke(.secondary.opacity(0.45)))
    }
}

private struct HDCurveExportView: View {
    let title: String
    let curve: ProcessedHDCurve
    let polar: Bool
    let snapshot: ViewerSyncState
    let unitID: Int

    var body: some View {
        Canvas { context, size in
            var context = context
            drawTitle(
                context: &context,
                title: title,
                subtitle: "Unit ID \(unitID); \(curve.ratesHz.count) display bins; "
                    + (snapshot.tuningSmoothing ? "smoothing σ \(formatPos(snapshot.tuningSigmaDegrees))°" : "unsmoothed")
            )
            if polar {
                drawPolarCurve(context: &context, size: size)
            } else {
                drawLineCurve(context: &context, size: size)
            }
        }
        .background(Color.white)
    }

    private func drawLineCurve(context: inout GraphicsContext, size: CGSize) {
        let rect = CGRect(x: 52, y: 66, width: max(10, size.width - 76), height: max(10, size.height - 102))
        context.stroke(Path(rect), with: .color(.secondary.opacity(0.6)), lineWidth: 1)
        let high = max(curve.ratesHz.filter(\.isFinite).max() ?? 0, 1e-12)
        let centered = curve.centeredOnZero()
        drawHDSegments(context: &context, curve: centered, circular: false) { angle, rate in
            CGPoint(x: rect.minX + rect.width * CGFloat((angle + 180) / 360),
                    y: rect.maxY - rect.height * CGFloat(rate / high))
        }
        for (angle, label) in [(-180, "180°"), (-90, "270°"), (0, "0°"), (90, "90°"), (180, "180°")] {
            let x = rect.minX + rect.width * CGFloat(angle + 180) / 360
            context.draw(
                Text(label).font(.system(size: 9)).foregroundStyle(.secondary),
                at: CGPoint(x: x, y: rect.maxY + 16),
                anchor: .center
            )
        }
        context.draw(
            Text(String(format: "%.2f Hz", high)).font(.system(size: 9)).foregroundStyle(.secondary),
            at: CGPoint(x: rect.minX - 6, y: rect.minY),
            anchor: .trailing
        )
    }

    private func drawPolarCurve(context: inout GraphicsContext, size: CGSize) {
        let center = CGPoint(x: size.width / 2, y: size.height / 2 + 18)
        let radius = max(10, min(size.width, size.height) * 0.34)
        let high = max(curve.ratesHz.filter(\.isFinite).max() ?? 0, 1e-12)
        for fraction in [0.25, 0.5, 0.75, 1.0] {
            let r = radius * CGFloat(fraction)
            context.stroke(
                Path(ellipseIn: CGRect(x: center.x - r, y: center.y - r, width: r * 2, height: r * 2)),
                with: .color(.secondary.opacity(0.25)),
                lineWidth: 1
            )
        }
        drawHDSegments(context: &context, curve: curve, circular: true) { angle, rate in
            let vector = hdScreenVector(angleDegrees: angle)
            let r = radius * CGFloat(rate / high)
            return CGPoint(x: center.x + r * CGFloat(vector.x), y: center.y + r * CGFloat(vector.y))
        }
        for angle in [0, 90, 180, 270] {
            let vector = hdScreenVector(angleDegrees: Double(angle))
            context.draw(
                Text("\(angle)°").font(.system(size: 9)).foregroundStyle(.secondary),
                at: CGPoint(
                    x: center.x + (radius + 15) * CGFloat(vector.x),
                    y: center.y + (radius + 15) * CGFloat(vector.y)
                ),
                anchor: .center
            )
        }
    }
}

private struct WaveformExportView: View {
    let payload: WaveformPayload
    let amplitudeLimitMicrovolts: Double

    var body: some View {
        Canvas { context, size in
            var context = context
            drawTitle(
                context: &context,
                title: "Local average waveform",
                subtitle: "Unit ID \(payload.summary.unitID); best + nearest "
                    + "\(max(0, payload.channels.count - 1)); \(payload.mode.label); "
                    + "baseline ≤ \(String(format: "%.3g", payload.baselineEndMilliseconds)) ms; "
                    + "shared ±\(String(format: "%.1f", amplitudeLimitMicrovolts)) µV"
            )
            drawHeatmap(context: &context, size: size)
        }
        .background(Color.white)
    }

    private func drawHeatmap(context: inout GraphicsContext, size: CGSize) {
        let plotRect = CGRect(
            x: 62,
            y: 68,
            width: max(10, size.width - 146),
            height: max(10, size.height - 112)
        )
        guard !payload.valuesMicrovolts.isEmpty,
              !payload.timesMilliseconds.isEmpty else { return }
        let rowHeight = plotRect.height / CGFloat(payload.valuesMicrovolts.count)
        let columnWidth = plotRect.width / CGFloat(payload.timesMilliseconds.count)
        let limit = max(amplitudeLimitMicrovolts, Double.leastNonzeroMagnitude)
        for row in payload.valuesMicrovolts.indices {
            for column in payload.valuesMicrovolts[row].indices {
                let value = payload.valuesMicrovolts[row][column]
                let rect = CGRect(
                    x: plotRect.minX + CGFloat(column) * columnWidth,
                    y: plotRect.minY + CGFloat(row) * rowHeight,
                    width: columnWidth + 0.5,
                    height: rowHeight + 0.5
                )
                context.fill(
                    Path(rect),
                    with: .color(waveformDivergingColor(value / limit))
                )
            }
        }
        context.stroke(Path(plotRect), with: .color(.secondary.opacity(0.65)), lineWidth: 1)
        let bestRect = CGRect(
            x: plotRect.minX,
            y: plotRect.minY + CGFloat(payload.bestChannelRow) * rowHeight,
            width: plotRect.width,
            height: rowHeight
        )
        context.stroke(Path(bestRect), with: .color(.red), lineWidth: 2)
        for row in payload.channels.indices {
            context.draw(
                Text((row == payload.bestChannelRow ? "★ " : "")
                    + "ch \(payload.channels[row].channelID)")
                    .font(.system(size: 8, weight: row == payload.bestChannelRow ? .bold : .regular))
                    .foregroundStyle(row == payload.bestChannelRow ? .red : .secondary),
                at: CGPoint(
                    x: plotRect.minX - 6,
                    y: plotRect.minY + (CGFloat(row) + 0.5) * rowHeight
                ),
                anchor: .trailing
            )
        }
        let timeLow = payload.timeEdgesMilliseconds.first
            ?? payload.timesMilliseconds.first ?? 0
        let timeHigh = payload.timeEdgesMilliseconds.last
            ?? payload.timesMilliseconds.last ?? 0
        let tickValues = [
            payload.timesMilliseconds.first ?? timeLow,
            0.0,
            payload.timesMilliseconds.last ?? timeHigh,
        ].filter { timeLow <= $0 && $0 <= timeHigh }
        for value in tickValues {
            let fraction = (value - timeLow) / max(timeHigh - timeLow, 1e-12)
            context.draw(
                Text(String(format: "%.2f", value))
                    .font(.system(size: 8))
                    .foregroundStyle(.secondary),
                at: CGPoint(
                    x: plotRect.minX + plotRect.width * CGFloat(fraction),
                    y: plotRect.maxY + 13
                ),
                anchor: .center
            )
        }
        context.draw(
            Text("time (ms)").font(.system(size: 9)).foregroundStyle(.secondary),
            at: CGPoint(x: plotRect.midX, y: plotRect.maxY + 29),
            anchor: .center
        )
        let zeroFraction = (0 - timeLow) / max(timeHigh - timeLow, 1e-12)
        if (0.0...1.0).contains(zeroFraction) {
            let x = plotRect.minX + plotRect.width * CGFloat(zeroFraction)
            var zeroPath = Path()
            zeroPath.move(to: CGPoint(x: x, y: plotRect.minY))
            zeroPath.addLine(to: CGPoint(x: x, y: plotRect.maxY))
            context.stroke(zeroPath, with: .color(.black.opacity(0.5)), lineWidth: 0.8)
        }
        let barX = plotRect.maxX + 20
        let barWidth: CGFloat = 13
        let steps = 96
        for step in 0..<steps {
            let fraction = Double(step) / Double(steps - 1)
            let rect = CGRect(
                x: barX,
                y: plotRect.minY + CGFloat(step) * plotRect.height / CGFloat(steps),
                width: barWidth,
                height: plotRect.height / CGFloat(steps) + 0.5
            )
            context.fill(
                Path(rect),
                with: .color(waveformDivergingColor(1 - 2 * fraction))
            )
        }
        context.stroke(
            Path(CGRect(x: barX, y: plotRect.minY, width: barWidth, height: plotRect.height)),
            with: .color(.secondary),
            lineWidth: 1
        )
        context.draw(
            Text("µV").font(.system(size: 8)).foregroundStyle(.secondary),
            at: CGPoint(x: barX, y: plotRect.minY - 7),
            anchor: .bottomLeading
        )
        for (value, y) in [
            (limit, plotRect.minY),
            (0.0, plotRect.midY),
            (-limit, plotRect.maxY),
        ] {
            context.draw(
                Text(String(format: "%.3g", value))
                    .font(.system(size: 8))
                    .foregroundStyle(.secondary),
                at: CGPoint(x: barX + barWidth + 4, y: y),
                anchor: .leading
            )
        }
    }
}

func waveformDivergingColor(_ normalized: Double) -> Color {
    let value = max(-1, min(1, normalized.isFinite ? normalized : 0))
    let fraction = (value + 1) / 2
    let stops: [(position: Double, red: Double, green: Double, blue: Double)] = [
        (0, 5, 48, 97),
        (0.25, 67, 147, 195),
        (0.5, 247, 247, 247),
        (0.75, 214, 96, 77),
        (1, 103, 0, 31),
    ]
    for index in 0..<(stops.count - 1) where fraction <= stops[index + 1].position {
        let left = stops[index]
        let right = stops[index + 1]
        let segment = (fraction - left.position) / (right.position - left.position)
        return Color(
            red: (left.red + (right.red - left.red) * segment) / 255,
            green: (left.green + (right.green - left.green) * segment) / 255,
            blue: (left.blue + (right.blue - left.blue) * segment) / 255
        )
    }
    return Color(red: 103.0 / 255.0, green: 0, blue: 31.0 / 255.0)
}

private struct ProbeGeometryExportView: View {
    let payload: ProbePlotPayload

    var body: some View {
        Canvas { context, size in
            var context = context
            drawTitle(
                context: &context,
                title: "\(payload.probeName) layout",
                subtitle: "Unit ID \(payload.unit.unitID); "
                    + "\(payload.channels.count) channels; "
                    + (payload.unit.position == nil
                        ? "missingPosition (nan,nan); channels only"
                        : "current unit only")
            )
            drawGeometry(context: &context, size: size)
        }
        .background(Color.white)
    }

    private func drawGeometry(context: inout GraphicsContext, size: CGSize) {
        let plotRect = CGRect(
            x: 54,
            y: 68,
            width: max(10, size.width - 86),
            height: max(10, size.height - 112)
        )
        let unitPosition = payload.unit.position
        let allX = payload.channels.map(\.xMicrometers)
            + (unitPosition.map { [$0.x] } ?? [])
        let allY = payload.channels.map(\.yMicrometers)
            + (unitPosition.map { [$0.y] } ?? [])
        let xRange = allX.min().flatMap { low in
            allX.max().map { paddedRange(low: low, high: $0) }
        } ?? (-1.0...1.0)
        let yRange = allY.min().flatMap { low in
            allY.max().map { paddedRange(low: low, high: $0) }
        } ?? (-1.0...1.0)

        context.stroke(
            Path(plotRect),
            with: .color(.secondary.opacity(0.55)),
            lineWidth: 1
        )
        drawAxisLabels(
            context: &context,
            plotRect: plotRect,
            xRange: xRange,
            yRange: yRange
        )

        for channel in payload.channels {
            let point = displayPoint(
                x: channel.xMicrometers,
                y: channel.yMicrometers,
                plotRect: plotRect,
                xRange: xRange,
                yRange: yRange
            )
            context.fill(
                Path(ellipseIn: CGRect(
                    x: point.x - 2.25,
                    y: point.y - 2.25,
                    width: 4.5,
                    height: 4.5
                )),
                with: .color(Color(red: 0.58, green: 0.64, blue: 0.72))
            )
        }

        // Channels remain as spatial context; only this page's unit is drawn.
        if let unitPosition {
            let point = displayPoint(
                x: unitPosition.x,
                y: unitPosition.y,
                plotRect: plotRect,
                xRange: xRange,
                yRange: yRange
            )
            let radius: CGFloat = 6
            let circle = Path(ellipseIn: CGRect(
                x: point.x - radius,
                y: point.y - radius,
                width: radius * 2,
                height: radius * 2
            ))
            context.fill(
                circle,
                with: .color(Color(red: 0.86, green: 0.15, blue: 0.15))
            )
            context.stroke(circle, with: .color(.white), lineWidth: 1)
            context.draw(
                Text("\(payload.unit.unitID)")
                    .font(.system(size: 10, weight: .bold))
                    .foregroundStyle(.primary),
                at: CGPoint(x: point.x + radius + 3, y: point.y),
                anchor: .leading
            )
        } else {
            drawMissingPosition(context: &context, plotRect: plotRect)
        }

        drawLegend(
            context: &context,
            plotRect: plotRect,
            hasUnitPosition: unitPosition != nil
        )
    }

    private func paddedRange(low: Double, high: Double) -> ClosedRange<Double> {
        let span = high - low
        let padding = span > 1e-12 ? span * 0.06 : max(abs(low) * 0.06, 1)
        return (low - padding)...(high + padding)
    }

    private func displayPoint(
        x: Double,
        y: Double,
        plotRect: CGRect,
        xRange: ClosedRange<Double>,
        yRange: ClosedRange<Double>
    ) -> CGPoint {
        let xFraction = (x - xRange.lowerBound)
            / max(xRange.upperBound - xRange.lowerBound, 1e-12)
        let yFraction = (y - yRange.lowerBound)
            / max(yRange.upperBound - yRange.lowerBound, 1e-12)
        return CGPoint(
            x: plotRect.minX + plotRect.width * CGFloat(xFraction),
            y: plotRect.maxY - plotRect.height * CGFloat(yFraction)
        )
    }

    private func drawAxisLabels(
        context: inout GraphicsContext,
        plotRect: CGRect,
        xRange: ClosedRange<Double>,
        yRange: ClosedRange<Double>
    ) {
        for fraction in [0.0, 0.5, 1.0] {
            let x = plotRect.minX + plotRect.width * CGFloat(fraction)
            let value = xRange.lowerBound
                + (xRange.upperBound - xRange.lowerBound) * fraction
            context.draw(
                Text(String(format: "%.1f", value))
                    .font(.system(size: 8))
                    .foregroundStyle(.secondary),
                at: CGPoint(x: x, y: plotRect.maxY + 13),
                anchor: .center
            )
            let y = plotRect.maxY - plotRect.height * CGFloat(fraction)
            let yValue = yRange.lowerBound
                + (yRange.upperBound - yRange.lowerBound) * fraction
            context.draw(
                Text(String(format: "%.1f", yValue))
                    .font(.system(size: 8))
                    .foregroundStyle(.secondary),
                at: CGPoint(x: plotRect.minX - 6, y: y),
                anchor: .trailing
            )
        }
        context.draw(
            Text("x (µm)").font(.system(size: 9)).foregroundStyle(.secondary),
            at: CGPoint(x: plotRect.midX, y: plotRect.maxY + 29),
            anchor: .center
        )
        context.drawLayer { layer in
            layer.translateBy(x: plotRect.minX - 37, y: plotRect.midY)
            layer.rotate(by: .degrees(-90))
            layer.draw(
                Text("y (µm)").font(.system(size: 9)).foregroundStyle(.secondary),
                at: .zero,
                anchor: .center
            )
        }
    }

    private func drawMissingPosition(
        context: inout GraphicsContext,
        plotRect: CGRect
    ) {
        let text = payload.channels.isEmpty
            ? "missingPosition: unit coordinates are nan,nan; no channel geometry available"
            : "missingPosition: unit coordinates are nan,nan; marker omitted"
        context.draw(
            Text(text)
                .font(.system(size: 9, weight: .semibold))
                .foregroundStyle(.orange),
            at: CGPoint(x: plotRect.midX, y: plotRect.maxY - 14),
            anchor: .center
        )
    }

    private func drawLegend(
        context: inout GraphicsContext,
        plotRect: CGRect,
        hasUnitPosition: Bool
    ) {
        let origin = CGPoint(x: plotRect.maxX - 124, y: plotRect.minY + 10)
        var entries: [(String, Color, CGFloat)] = [
            ("channel", Color(red: 0.58, green: 0.64, blue: 0.72), 2.5)
        ]
        if hasUnitPosition {
            entries.append(("current unit", Color(red: 0.86, green: 0.15, blue: 0.15), 5))
        }
        let boxHeight = CGFloat(entries.count * 16 + 7)
        let box = CGRect(x: origin.x - 8, y: origin.y - 8, width: 128, height: boxHeight)
        context.fill(Path(box), with: .color(.white.opacity(0.84)))
        context.stroke(Path(box), with: .color(.secondary.opacity(0.35)), lineWidth: 1)
        for (index, entry) in entries.enumerated() {
            let y = origin.y + CGFloat(index) * 16
            context.fill(
                Path(ellipseIn: CGRect(
                    x: origin.x - entry.2,
                    y: y - entry.2,
                    width: entry.2 * 2,
                    height: entry.2 * 2
                )),
                with: .color(entry.1)
            )
            context.draw(
                Text(entry.0).font(.system(size: 8)).foregroundStyle(.primary),
                at: CGPoint(x: origin.x + 10, y: y),
                anchor: .leading
            )
        }
    }
}
