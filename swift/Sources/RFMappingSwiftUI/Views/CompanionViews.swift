import AppKit
import SwiftUI
import UniformTypeIdentifiers

struct ProbeSidebarSection: View {
    @Bindable var store: RFMappingStore
    @State private var dragStart: CGPoint?
    @State private var dragCurrent: CGPoint?
    @State private var hoveredUnit: ProbeUnitPosition?
    @State private var hoverLocation: CGPoint?

    var body: some View {
        VStack(alignment: .leading, spacing: 7) {
            HStack {
                Text("Probe").font(.headline)
                Spacer()
                if store.probeGeometry != nil {
                    Button("Choose…", action: chooseProbePositions).controlSize(.small)
                        .help("Replace the attached probe positions")
                }
                Button("Clear") { store.setProbeFilteredUnitIDs(nil) }
                    .controlSize(.small)
                    .disabled(store.probeFilteredUnitIDs == nil)
            }
            if let geometry = store.probeGeometry {
                GeometryReader { proxy in
                    let transform = ProbeDisplayTransform(
                        geometry: geometry,
                        unitIDs: Set(store.localVisibleUnitIDs),
                        size: proxy.size
                    )
                    Canvas { context, _ in
                        drawProbe(
                            context: &context,
                            geometry: geometry,
                            transform: transform
                        )
                        if store.displayDefaults.showProbeUnitInfo, let hoveredUnit, let hoverLocation {
                            drawProbeUnitTooltip(
                                context: &context,
                                unit: hoveredUnit,
                                at: hoverLocation,
                                bounds: CGRect(origin: .zero, size: proxy.size)
                            )
                        }
                    }
                    .contentShape(Rectangle())
                    .gesture(
                        DragGesture(minimumDistance: 3)
                            .onChanged { value in
                                hoveredUnit = nil
                                if dragStart == nil { dragStart = value.startLocation }
                                dragCurrent = value.location
                            }
                            .onEnded { value in
                                applyProbeSelection(
                                    from: value.startLocation,
                                    to: value.location,
                                    geometry: geometry,
                                    transform: transform
                                )
                                dragStart = nil
                                dragCurrent = nil
                            }
                    )
                    .simultaneousGesture(
                        SpatialTapGesture().onEnded { value in
                            selectNearestProbeUnit(
                                at: value.location,
                                geometry: geometry,
                                transform: transform
                            )
                        }
                    )
                    .onContinuousHover { phase in
                        switch phase {
                        case .active(let location):
                            hoverLocation = location
                            hoveredUnit = store.displayDefaults.showProbeUnitInfo && dragStart == nil ? nearestProbeUnit(
                                at: location, geometry: geometry, transform: transform, radius: 8
                            ) : nil
                        case .ended:
                            hoveredUnit = nil
                            hoverLocation = nil
                        }
                    }
                }
                .frame(height: 225)
                .background(.white)
                .overlay(RoundedRectangle(cornerRadius: 5).stroke(.secondary.opacity(0.45)))

                if let error = store.probeGeometryError {
                    staleCompanionNotice(geometry.positionsURL, error: error)
                }
                Text(probeStatus(geometry))
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            } else {
                Text(store.probeGeometryError
                    ?? "No companion positions.probe or positions.csv was discovered.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                Button("Choose Probe Positions…", action: chooseProbePositions)
                    .controlSize(.small)
            }
        }
        .dropDestination(for: URL.self) { urls, _ in
            guard urls.count == 1, let url = urls.first, url.isFileURL, RFMappingFileTypes.isProbeURL(url) else { return false }
            return store.setProbePositionsURL(url)
        }
        .onChange(of: store.data?.url) { _, _ in
            hoveredUnit = nil
            dragStart = nil
            dragCurrent = nil
        }
        .onChange(of: store.localVisibleUnitIDs) { _, _ in hoveredUnit = nil }
        .onChange(of: store.displayDefaults.showProbeUnitInfo) { _, _ in hoveredUnit = nil }
    }

    private func drawProbe(
        context: inout GraphicsContext,
        geometry: ProbeGeometry,
        transform: ProbeDisplayTransform
    ) {
        for channel in geometry.channels {
            let point = transform.point(
                x: channel.xMicrometers,
                y: channel.yMicrometers
            )
            context.fill(
                Path(ellipseIn: CGRect(x: point.x - 1.8, y: point.y - 1.8, width: 3.6, height: 3.6)),
                with: .color(Color(red: 0.58, green: 0.64, blue: 0.72).opacity(0.75))
            )
        }
        let localVisibleIDs = Set(store.localVisibleUnitIDs)
        for unit in geometry.positionedUnits where localVisibleIDs.contains(unit.unitID) {
            guard let position = unit.position else { continue }
            let point = transform.point(x: position.x, y: position.y)
            let selected = unit.unitID == store.selectedUnitID
            let included = store.probeFilteredUnitIDs?.contains(unit.unitID) ?? true
            let radius: CGFloat = selected ? 5.5 : 3.7
            let circle = Path(ellipseIn: CGRect(
                x: point.x - radius,
                y: point.y - radius,
                width: radius * 2,
                height: radius * 2
            ))
            context.fill(
                circle,
                with: .color(
                    (selected ? Color.red : Color.accentColor)
                        .opacity(included ? 0.95 : 0.2)
                )
            )
            if selected { context.stroke(circle, with: .color(.white), lineWidth: 1) }
        }
        if let dragStart, let dragCurrent {
            let rect = normalizedRect(from: dragStart, to: dragCurrent)
            context.fill(Path(rect), with: .color(Color.accentColor.opacity(0.12)))
            context.stroke(Path(rect), with: .color(Color.accentColor), lineWidth: 1)
        }
    }

    private func applyProbeSelection(
        from start: CGPoint,
        to end: CGPoint,
        geometry: ProbeGeometry,
        transform: ProbeDisplayTransform
    ) {
        let rect = normalizedRect(from: start, to: end)
        guard rect.width >= 3 || rect.height >= 3 else { return }
        let localVisibleIDs = Set(store.localVisibleUnitIDs)
        let selected: Set<Int> = Set(geometry.units.compactMap { unit -> Int? in
            guard localVisibleIDs.contains(unit.unitID) else { return nil }
            guard let position = unit.position else { return nil }
            return rect.contains(transform.point(x: position.x, y: position.y))
                ? unit.unitID
                : nil
        })
        store.setProbeFilteredUnitIDs(selected)
    }

    private func selectNearestProbeUnit(
        at location: CGPoint,
        geometry: ProbeGeometry,
        transform: ProbeDisplayTransform
    ) {
        guard let nearest = nearestProbeUnit(
            at: location, geometry: geometry, transform: transform, radius: 14
        ) else { return }
        store.selectUnitID(nearest.unitID)
    }

    private func nearestProbeUnit(
        at location: CGPoint,
        geometry: ProbeGeometry,
        transform: ProbeDisplayTransform,
        radius: CGFloat
    ) -> ProbeUnitPosition? {
        let localVisibleIDs = Set(store.localVisibleUnitIDs)
        let candidates: [(unit: ProbeUnitPosition, point: CGPoint)] = geometry.positionedUnits
            .compactMap { unit -> (unit: ProbeUnitPosition, point: CGPoint)? in
                guard localVisibleIDs.contains(unit.unitID),
                      let position = unit.position else { return nil }
                return (
                    unit: unit,
                    point: transform.point(x: position.x, y: position.y)
                )
            }
        guard let nearest = candidates.min(by: {
            distance($0.point, location) < distance($1.point, location)
        }), distance(nearest.point, location) <= radius else { return nil }
        return nearest.unit
    }

    private func probeStatus(_ geometry: ProbeGeometry) -> String {
        let localVisibleIDs = Set(store.localVisibleUnitIDs)
        let localUnits = geometry.units.filter { localVisibleIDs.contains($0.unitID) }
        let positionedCount = localUnits.filter { $0.position != nil }.count
        let filteredCount = store.probeFilteredUnitIDs.map {
            $0.intersection(localVisibleIDs).count
        }
        var suffix = filteredCount.map { " · \($0) selected" } ?? ""
        if let selectedUnitID = store.selectedUnitID,
           let selected = geometry.units.first(where: { $0.unitID == selectedUnitID }),
           selected.position == nil {
            suffix += " · unit \(selectedUnitID) position is nan,nan"
        }
        return "\(positionedCount)/\(localUnits.count) visible RF units positioned"
            + " · drag to filter, click to select\(suffix)"
    }

    private func chooseProbePositions() {
        let panel = NSOpenPanel()
        panel.title = "Choose probe positions (.probe or CSV)"
        panel.prompt = "Load"
        panel.allowedContentTypes = UTType.rfProbeReadableTypes
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        panel.directoryURL = store.data?.url.deletingLastPathComponent()
        if panel.runModal() == .OK, let url = panel.url {
            store.setProbePositionsURL(url)
        }
    }
}

func drawProbeUnitTooltip(
    context: inout GraphicsContext,
    unit: ProbeUnitPosition,
    at location: CGPoint,
    bounds: CGRect
) {
    guard let position = unit.position else { return }
    let label = Text("Unit ID: \(unit.unitID)\nx: \(String(format: "%.1f", position.x)) µm\ny: \(String(format: "%.1f", position.y)) µm")
        .font(.system(size: 11)).foregroundColor(.black)
    let resolved = context.resolve(label)
    let textSize = resolved.measure(in: CGSize(width: 200, height: 100))
    let size = CGSize(width: textSize.width + 14, height: textSize.height + 10)
    let origin = CGPoint(
        x: max(bounds.minX + 3, min(location.x + 12, bounds.maxX - size.width - 3)),
        y: max(bounds.minY + 3, min(location.y + 12, bounds.maxY - size.height - 3))
    )
    let bubble = Path(roundedRect: CGRect(origin: origin, size: size), cornerRadius: 4)
    context.fill(bubble, with: .color(.white))
    context.stroke(bubble, with: .color(.gray.opacity(0.75)), lineWidth: 0.8)
    context.draw(resolved, at: CGPoint(x: origin.x + 7, y: origin.y + 5), anchor: .topLeading)
}

struct WaveformSidebarSection: View {
    @Bindable var store: RFMappingStore

    var body: some View {
        VStack(alignment: .leading, spacing: 7) {
            HStack {
                Text("Local average waveform").font(.headline)
                Spacer()
                Toggle("Show", isOn: Binding(
                    get: { store.showWaveform },
                    set: store.setShowWaveform
                ))
                .labelsHidden()
                .toggleStyle(.switch)
                .controlSize(.mini)
            }
            if store.showWaveform {
                Picker("Channels", selection: Binding(
                    get: { store.waveformChannelMode },
                    set: store.setWaveformChannelMode
                )) {
                    ForEach(WaveformChannelMode.allCases) { mode in
                        Text(mode.label).tag(mode)
                    }
                }
                .controlSize(.small)

                if let payload = store.waveformPayload {
                    WaveformHeatmapCanvas(
                        payload: payload,
                        amplitudeLimitMicrovolts: payload.amplitudeLimitMicrovolts,
                        compact: true
                    )
                    .frame(height: 150)
                    .contentShape(Rectangle())
                    .onTapGesture(count: 2) { store.isWaveformZoomed = true }
                    .help("Double-click to enlarge")
                    if let error = store.waveformReloadError {
                        staleCompanionNotice(payload.sourceDirectory, error: error)
                    }
                    Text(waveformSummary(payload))
                        .font(.caption)
                        .foregroundStyle(.secondary)
                } else {
                    Text(store.waveformError ?? "Waveform unavailable for the selected unit.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    private func waveformSummary(_ payload: WaveformPayload) -> String {
        "\(payload.mode.label) · best + \(max(0, payload.channels.count - 1)) nearest · "
            + "max PTP \(String(format: "%.3g", payload.summary.maxPeakToPeakMicrovolts)) µV\n"
            + "best ch \(payload.summary.bestChannelID) · "
            + "\(payload.summary.selectedSpikeCount)/\(payload.summary.totalSpikeCount) spikes · "
            + "±\(String(format: "%.1f", payload.amplitudeLimitMicrovolts)) µV"
    }
}

struct WaveformZoomOverlay: View {
    @Bindable var store: RFMappingStore

    var body: some View {
        ZStack {
            Rectangle().fill(.ultraThickMaterial)
            VStack(spacing: 12) {
                HStack {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Local average waveform").font(.title2.weight(.semibold))
                        if let payload = store.waveformPayload {
                            Text("Unit ID \(payload.summary.unitID) · \(payload.mode.label)")
                                .foregroundStyle(.secondary)
                        }
                    }
                    Spacer()
                    Button("Done") { store.isWaveformZoomed = false }
                        .keyboardShortcut(.cancelAction)
                }
                if let payload = store.waveformPayload {
                    if let error = store.waveformReloadError {
                        staleCompanionNotice(payload.sourceDirectory, error: error)
                    }
                    WaveformHeatmapCanvas(
                        payload: payload,
                        amplitudeLimitMicrovolts: payload.amplitudeLimitMicrovolts,
                        compact: false
                    )
                    .contentShape(Rectangle())
                    .onTapGesture(count: 2) { store.isWaveformZoomed = false }
                } else {
                    ContentUnavailableView(
                        "Waveform unavailable",
                        systemImage: "waveform.slash",
                        description: Text(store.waveformError ?? "No payload is loaded.")
                    )
                }
                Text("Double-click the waveform or press Esc to return")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            .padding(28)
        }
    }
}

struct WaveformHeatmapCanvas: View {
    let payload: WaveformPayload
    let amplitudeLimitMicrovolts: Double
    let compact: Bool

    var body: some View {
        Canvas { context, size in
            let left: CGFloat = compact ? 48 : 76
            let bottom: CGFloat = compact ? 22 : 42
            let top: CGFloat = compact ? 8 : 22
            let right: CGFloat = compact ? 52 : 76
            let plotRect = CGRect(
                x: left,
                y: top,
                width: max(10, size.width - left - right),
                height: max(10, size.height - top - bottom)
            )
            guard !payload.valuesMicrovolts.isEmpty,
                  !payload.timesMilliseconds.isEmpty else { return }
            let rows = payload.valuesMicrovolts.count
            let columns = payload.timesMilliseconds.count
            let rowHeight = plotRect.height / CGFloat(rows)
            let columnWidth = plotRect.width / CGFloat(columns)
            let limit = max(amplitudeLimitMicrovolts, Double.leastNonzeroMagnitude)
            for row in payload.valuesMicrovolts.indices {
                for column in payload.valuesMicrovolts[row].indices {
                    let rect = CGRect(
                        x: plotRect.minX + CGFloat(column) * columnWidth,
                        y: plotRect.minY + CGFloat(row) * rowHeight,
                        width: columnWidth + 0.5,
                        height: rowHeight + 0.5
                    )
                    context.fill(
                        Path(rect),
                        with: .color(waveformDivergingColor(
                            payload.valuesMicrovolts[row][column] / limit
                        ))
                    )
                }
            }
            context.stroke(Path(plotRect), with: .color(.secondary.opacity(0.6)), lineWidth: 1)
            let bestRect = CGRect(
                x: plotRect.minX,
                y: plotRect.minY + CGFloat(payload.bestChannelRow) * rowHeight,
                width: plotRect.width,
                height: rowHeight
            )
            context.stroke(Path(bestRect), with: .color(.red), lineWidth: compact ? 1.2 : 2)
            for row in payload.channels.indices {
                context.draw(
                    Text((row == payload.bestChannelRow ? "★ " : "")
                        + "ch \(payload.channels[row].channelID)")
                        .font(.system(size: compact ? 7 : 10, weight: row == payload.bestChannelRow ? .bold : .regular))
                        .foregroundStyle(row == payload.bestChannelRow ? .red : .secondary),
                    at: CGPoint(
                        x: plotRect.minX - 5,
                        y: plotRect.minY + (CGFloat(row) + 0.5) * rowHeight
                    ),
                    anchor: .trailing
                )
            }
            let low = payload.timeEdgesMilliseconds.first
                ?? payload.timesMilliseconds.first ?? 0
            let high = payload.timeEdgesMilliseconds.last
                ?? payload.timesMilliseconds.last ?? 0
            let tickValues = [
                payload.timesMilliseconds.first ?? low,
                0.0,
                payload.timesMilliseconds.last ?? high,
            ].filter { low <= $0 && $0 <= high }
            for value in tickValues {
                let fraction = (value - low) / max(high - low, 1e-12)
                context.draw(
                    Text(String(format: compact ? "%.1f" : "%.2f ms", value))
                        .font(.system(size: compact ? 7 : 10))
                        .foregroundStyle(.secondary),
                    at: CGPoint(
                        x: plotRect.minX + plotRect.width * CGFloat(fraction),
                        y: plotRect.maxY + (compact ? 10 : 17)
                    ),
                    anchor: .center
                )
            }
            let zeroFraction = (0 - low) / max(high - low, 1e-12)
            if (0.0...1.0).contains(zeroFraction) {
                let x = plotRect.minX + plotRect.width * CGFloat(zeroFraction)
                var path = Path()
                path.move(to: CGPoint(x: x, y: plotRect.minY))
                path.addLine(to: CGPoint(x: x, y: plotRect.maxY))
                context.stroke(path, with: .color(.black.opacity(0.45)), lineWidth: 0.8)
            }
            let barX = plotRect.maxX + (compact ? 8 : 16)
            let barWidth: CGFloat = compact ? 8 : 13
            let steps = 64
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
                lineWidth: 0.8
            )
            let legendFont: CGFloat = compact ? 6.5 : 9
            context.draw(
                Text("µV").font(.system(size: legendFont)).foregroundStyle(.secondary),
                at: CGPoint(x: barX, y: plotRect.minY - (compact ? 3 : 8)),
                anchor: .bottomLeading
            )
            for (value, y) in [
                (limit, plotRect.minY),
                (0.0, plotRect.midY),
                (-limit, plotRect.maxY),
            ] {
                context.draw(
                    Text(String(format: "%.2g", value))
                        .font(.system(size: legendFont))
                        .foregroundStyle(.secondary),
                    at: CGPoint(x: barX + barWidth + 3, y: y),
                    anchor: .leading
                )
            }
        }
        .background(Color(nsColor: .textBackgroundColor))
        .overlay(RoundedRectangle(cornerRadius: 5).stroke(.secondary.opacity(0.4)))
    }
}

struct HDTuningCompanionView: View {
    @Bindable var store: RFMappingStore
    @State private var showsProvenance = false

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                VStack(alignment: .leading, spacing: 2) {
                    Text("HD tuning").font(.headline)
                    if let id = store.selectedUnitID, let unit = try? store.hdTuning?.unit(byID: id), let hdClass = unit.hdClass {
                        Text("Class \(hdClass)").font(.caption.weight(.semibold))
                    }
                    Text("Exact session \(store.tuningSessionIndex)")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                Spacer()
                if let data = store.hdTuning {
                    Button { showsProvenance.toggle() } label: { Image(systemName: "info.circle") }
                        .help("Tuning curve provenance")
                        .accessibilityLabel("Tuning curve provenance")
                        .popover(isPresented: $showsProvenance) {
                            ScrollView {
                                VStack(alignment: .leading, spacing: 8) {
                                    Text("Tuning curve provenance").font(.headline)
                                    ForEach(data.provenance(displayedCurve: store.selectedHDTuningCurve)) { row in
                                        LabeledContent(row.label, value: row.value)
                                    }
                                }.padding().textSelection(.enabled)
                            }.frame(width: 420, height: 360)
                        }
                }
                Button { store.tuningExpanded = false } label: { Image(systemName: "sidebar.right") }
                    .help("Fold HD tuning curve")
                Button("Choose…", action: chooseHDTuning)
                    .controlSize(.small)
            }
            .padding(10)
            Divider()
            if let curve = store.selectedHDTuningCurve {
                if let error = store.hdTuningError, let source = store.hdTuning?.sourceURL {
                    staleCompanionNotice(source, error: error)
                }
                GeometryReader { _ in
                    Canvas { context, size in
                        drawHDTuning(context: &context, size: size, curve: curve)
                    }
                    .background(Color.white)
                }
                Text(store.hdTuningURL?.path ?? "")
                    .font(.system(size: 8, design: .monospaced))
                    .foregroundStyle(.tertiary)
                    .lineLimit(2)
                    .textSelection(.enabled)
                    .padding([.horizontal, .bottom], 8)
            } else {
                ContentUnavailableView {
                    Label("HD tuning unavailable", systemImage: "chart.xyaxis.line")
                } description: {
                    Text(store.onlyADN && store.selectedUnitID.map({ !store.adnUnitIDs.contains($0) }) == true
                        ? "The selected unit is hidden by Only \(store.roiName)."
                        : store.hdTuningError ?? "The selected RF unit is absent from the tuning curve.")
                } actions: {
                    Button("Choose Tuning Curve…", action: chooseHDTuning)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .background(Color(nsColor: .controlBackgroundColor))
        .dropDestination(for: URL.self) { urls, _ in
            guard urls.count == 1, let url = urls.first, url.isFileURL, RFMappingFileTypes.isTuningCurveURL(url) else { return false }
            return store.setHDTuningURL(url)
        }
    }

    private func drawHDTuning(context: inout GraphicsContext, size: CGSize, curve: ProcessedHDCurve) {
        let settings = store.displayDefaults
        let polar = settings.tuningStyle == .polar || (settings.tuningStyle == .auto && store.spatialPlotFormat == .polar)
        let high = store.tuningScaleHigh(current: curve)
        context.draw(Text("Unit \(store.selectedUnitID ?? 0) · 0–\(String(format: "%.2f", high)) Hz")
            .font(.system(size: 10, weight: .semibold)).foregroundStyle(.black),
            at: CGPoint(x: 12, y: 14), anchor: .leading)
        if polar {
            drawPolarCurve(context: &context, size: size, curve: curve, high: high)
        } else {
            let rect = CGRect(x: 46, y: 38, width: max(10, size.width - 64), height: max(10, size.height - 84))
            context.stroke(Path(rect), with: .color(.gray), lineWidth: 1)
            let centered = curve.centeredOnZero()
            drawHDSegments(context: &context, curve: centered, circular: false) { angle, rate in
                CGPoint(x: rect.minX + rect.width * CGFloat((angle + 180) / 360),
                        y: rect.maxY - rect.height * CGFloat(rate / high))
            }
            for (angle, label) in [(-180, "180°"), (-90, "270°"), (0, "0°"), (90, "90°"), (180, "180°")] {
                context.draw(Text(label).font(.system(size: 9)).foregroundStyle(.black),
                             at: CGPoint(x: rect.minX + rect.width * CGFloat(angle + 180) / 360, y: rect.maxY + 14))
            }
            for fraction in [0.0, 0.5, 1.0] {
                context.draw(Text(String(format: "%g", high * fraction)).font(.system(size: 9)).foregroundStyle(.black),
                             at: CGPoint(x: rect.minX - 5, y: rect.maxY - rect.height * fraction), anchor: .trailing)
            }
        }
    }

    private func drawPolarCurve(context: inout GraphicsContext, size: CGSize, curve: ProcessedHDCurve, high: Double) {
        let center = CGPoint(x: size.width / 2, y: size.height / 2 + 8)
        let radius = max(10, min(size.width - 70, size.height - 90) / 2)
        for fraction in [0.25, 0.5, 0.75, 1.0] {
            let r = radius * fraction
            context.stroke(Path(ellipseIn: CGRect(x: center.x - r, y: center.y - r, width: 2 * r, height: 2 * r)),
                           with: .color(.gray.opacity(0.4)), lineWidth: 1)
        }
        drawHDSegments(context: &context, curve: curve, circular: true) { angle, rate in
            let vector = hdScreenVector(angleDegrees: angle)
            let r = radius * CGFloat(rate / high)
            return CGPoint(x: center.x + r * CGFloat(vector.x), y: center.y + r * CGFloat(vector.y))
        }
        for angle in [0, 90, 180, 270] {
            let vector = hdScreenVector(angleDegrees: Double(angle))
            context.draw(Text("\(angle)°").font(.system(size: 9)).foregroundStyle(.black),
                         at: CGPoint(x: center.x + (radius + 14) * CGFloat(vector.x), y: center.y + (radius + 14) * CGFloat(vector.y)))
        }
    }

    private func chooseHDTuning() {
        let panel = NSOpenPanel()
        panel.title = "Choose tuning curve (.tc or JSON)"
        panel.prompt = "Load"
        panel.allowedContentTypes = UTType.rfTuningCurveReadableTypes
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        panel.directoryURL = store.hdTuningURL?.deletingLastPathComponent()
            ?? store.data?.url.deletingLastPathComponent()
        if panel.runModal() == .OK, let url = panel.url {
            store.setHDTuningURL(url)
        }
    }
}

struct ProbeDisplayTransform {
    let plotRect: CGRect
    let xRange: ClosedRange<Double>
    let yRange: ClosedRange<Double>

    init(geometry: ProbeGeometry, unitIDs: Set<Int>, size: CGSize, axes: Bool = false) {
        plotRect = axes
            ? CGRect(x: 60, y: 20, width: max(10, size.width - 86), height: max(10, size.height - 65))
            : CGRect(x: 12, y: 10, width: max(10, size.width - 24), height: max(10, size.height - 20))
        let xValues = geometry.channels.map(\.xMicrometers)
            + geometry.units.compactMap {
                unitIDs.contains($0.unitID) ? $0.xMicrometers : nil
            }
        let yValues = geometry.channels.map(\.yMicrometers)
            + geometry.units.compactMap {
                unitIDs.contains($0.unitID) ? $0.yMicrometers : nil
            }
        xRange = Self.padded(low: xValues.min() ?? 0, high: xValues.max() ?? 1)
        yRange = Self.padded(low: yValues.min() ?? 0, high: yValues.max() ?? 1)
    }

    func position(at point: CGPoint) -> CGPoint {
        CGPoint(
            x: xRange.lowerBound + Double((point.x - plotRect.minX) / plotRect.width)
                * (xRange.upperBound - xRange.lowerBound),
            y: yRange.lowerBound + Double((plotRect.maxY - point.y) / plotRect.height)
                * (yRange.upperBound - yRange.lowerBound)
        )
    }

    func point(x: Double, y: Double) -> CGPoint {
        let xFraction = (x - xRange.lowerBound) / max(xRange.upperBound - xRange.lowerBound, 1e-12)
        let yFraction = (y - yRange.lowerBound) / max(yRange.upperBound - yRange.lowerBound, 1e-12)
        return CGPoint(
            x: plotRect.minX + plotRect.width * CGFloat(xFraction),
            y: plotRect.maxY - plotRect.height * CGFloat(yFraction)
        )
    }

    private static func padded(low: Double, high: Double) -> ClosedRange<Double> {
        let span = high - low
        let padding = span > 1e-12 ? span * 0.06 : max(abs(low) * 0.06, 1)
        return (low - padding)...(high + padding)
    }
}

private func normalizedRect(from start: CGPoint, to end: CGPoint) -> CGRect {
    CGRect(
        x: min(start.x, end.x),
        y: min(start.y, end.y),
        width: abs(end.x - start.x),
        height: abs(end.y - start.y)
    )
}

private func distance(_ left: CGPoint, _ right: CGPoint) -> CGFloat {
    hypot(left.x - right.x, left.y - right.y)
}

// Missing directions break the outline; a single sampled direction still has a mark.
func drawHDSegments(context: inout GraphicsContext, curve: ProcessedHDCurve, circular: Bool,
                    point: (Double, Double) -> CGPoint) {
    let count = curve.ratesHz.count
    guard count > 0 else { return }
    var path = Path()
    for index in 0..<count where curve.ratesHz[index].isFinite {
        let current = point(curve.anglesDegrees[index], curve.ratesHz[index])
        let previous = (index + count - 1) % count
        let next = (index + 1) % count
        let connectsBack = count > 1 && (index > 0 || circular) && curve.ratesHz[previous].isFinite
        if connectsBack {
            path.move(to: point(curve.anglesDegrees[previous], curve.ratesHz[previous]))
            path.addLine(to: current)
        } else if count == 1 || !(index + 1 < count || circular) || !curve.ratesHz[next].isFinite {
            context.fill(Path(ellipseIn: CGRect(x: current.x - 2, y: current.y - 2, width: 4, height: 4)), with: .color(.blue))
        }
    }
    context.stroke(path, with: .color(.blue), lineWidth: 2)
}


private func staleCompanionNotice(_ url: URL, error: String) -> some View {
    Text("Showing previously loaded data from \(url.path). \(error)")
        .font(.caption).foregroundStyle(.primary).fixedSize(horizontal: false, vertical: true)
        .accessibilityLabel("Reload warning: \(error). Previous data from \(url.path)")
}
