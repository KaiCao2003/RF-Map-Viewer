import Foundation

/// The portable layout stores source-bin indices rather than viewer-specific controls.
struct FigureLayoutGroups: Equatable, Sendable {
    let time: [AxisGroup]
    let x: [AxisGroup]
    let y: [AxisGroup]
}

/// Encode null explicitly, since the Python v1 reader requires every snapshot field.
@propertyWrapper
struct LayoutNullable<Value: Codable>: Codable {
    var wrappedValue: Value?

    init(wrappedValue: Value?) { self.wrappedValue = wrappedValue }

    init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        wrappedValue = container.decodeNil() ? nil : try container.decode(Value.self)
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        if let wrappedValue { try container.encode(wrappedValue) }
        else { try container.encodeNil() }
    }
}

struct FigureLayoutFile: Codable {
    private var format = "rfmapping.figure-layout"
    private var version = 1
    let axes: Axes
    let snapshot: Snapshot
    let pages: [Page]
    let normalizePerUnit: Bool
    let includeDetails: Bool?
    let outputFormat: FigureExportFormat

    struct Axes: Codable, Equatable {
        let timeBinEdges: [Double]
        let xPositions: [Double]
        let yPositions: [Double]

        init(_ data: RFMappingData) {
            timeBinEdges = data.timeBinEdges
            xPositions = data.xPositions
            yPositions = data.yPositions
        }
    }

    struct Page: Codable {
        let name: String
        let plots: [FigureExportPlotKind]
        let frames: [FigureFrame]

        func template() throws -> FigurePageTemplate {
            guard !name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty, frames.count == plots.count else {
                throw RFMappingError.invalidData("Every layout page needs a name and one frame per plot.")
            }
            try FigureGrid.validate(frames)
            var page = FigurePageTemplate(name: name, plots: plots.map { FigurePlotPlacement(kind: $0) })
            page.setFrames(frames)
            return page
        }
    }

    struct Snapshot: Codable {
        let valueMode: ResponseValueMode
        let rfSourceStart: Int
        let rfSourceEnd: Int
        @LayoutNullable private(set) var rfSubtractSourceRange: [Int]?
        let timeGroups: [[Int]]
        let xGroups: [[Int]]
        let yGroups: [[Int]]
        let smoothRadius: Int
        let palette: RFPalette
        let polarRadius: PolarRadiusMode
        let timelinePolar: Bool
        @LayoutNullable private(set) var selectedCell: [Int]?
        @LayoutNullable private(set) var totalDegrees: Double?
        let timelineRangeStart: Int
        let timelineRangeEnd: Int
        let timelineActiveBin: Int
        let hdDisplayBins: Int
        let hdSmoothing: Bool
        let hdSmoothSigma: Double
        let waveformChannelMode: WaveformChannelMode

        @MainActor init(store: RFMappingStore, waveform: WaveformChannelMode) {
            let settings = store.viewerSyncState
            let rf = store.sourceBinsForPlotRange(), timeline = store.displayRangeIndices()
            valueMode = settings.valueMode
            rfSourceStart = rf.start
            rfSourceEnd = rf.end
            let subtract = store.sourceBinsForSubtractRange()
            rfSubtractSourceRange = settings.rfSubtractEnabled ? [subtract.start, subtract.end] : nil
            timeGroups = store.timeGroups().map { [$0.start, $0.end] }
            xGroups = store.xGroups().map { [$0.start, $0.end] }
            yGroups = store.displayYGroups().map { [$0.start, $0.end] }
            smoothRadius = settings.smoothRadius
            palette = settings.palette
            polarRadius = settings.polarRadiusMode
            timelinePolar = settings.spatialPlotFormat == .polar
            selectedCell = settings.selectedCell.map { [$0.yStart, $0.yEnd, $0.xStart, $0.xEnd] }
            totalDegrees = store.data.flatMap { $0.azimuthEdges.isEmpty ? nil : $0.inferTotalDeg() }
            timelineRangeStart = timeline.start
            timelineRangeEnd = timeline.end
            timelineActiveBin = store.binIndex
            hdDisplayBins = settings.tuningBins
            hdSmoothing = settings.tuningSmoothing
            hdSmoothSigma = settings.tuningSigmaInReferenceBins
            waveformChannelMode = waveform
        }

        func calibrated(for data: RFMappingData) -> Self {
            var snapshot = self
            if data.xPositionsArePixels || totalDegrees == nil {
                snapshot.totalDegrees = data.azimuthEdges.isEmpty ? nil : data.inferTotalDeg()
            }
            return snapshot
        }

        func restored(on current: ViewerSyncState, data: RFMappingData) throws -> (ViewerSyncState, FigureLayoutGroups) {
            func range(_ pair: [Int], count: Int) throws -> AxisGroup {
                guard pair.count == 2, pair[0] >= 0, pair[0] <= pair[1], pair[1] < count else {
                    throw RFMappingError.invalidData("A layout bin range is outside its source axis.")
                }
                return AxisGroup(start: pair[0], end: pair[1])
            }
            func groups(_ pairs: [[Int]], count: Int, allowsReverse: Bool = false) throws -> [AxisGroup] {
                let items = try pairs.map { try range($0, count: count) }
                let ordered = items.sorted { $0.start < $1.start }
                guard ordered.first?.start == 0, ordered.last?.end == count - 1,
                      zip(ordered, ordered.dropFirst()).allSatisfy({ $0.end + 1 == $1.start }),
                      items == ordered || (allowsReverse && items == Array(ordered.reversed())) else {
                    throw RFMappingError.invalidData("Layout groups must cover the recorded axis in order without overlap or gaps.")
                }
                return items
            }

            let timed = try groups(timeGroups, count: data.nBins)
            let xs = try groups(xGroups, count: data.nX), ys = try groups(yGroups, count: data.nY, allowsReverse: true)
            let rf = try range([rfSourceStart, rfSourceEnd], count: data.nBins)
            let subtract = try rfSubtractSourceRange.map { try range($0, count: data.nBins) }
            let last = timelineRangeEnd == -1 ? timed.count - 1 : timelineRangeEnd
            _ = try range([timelineRangeStart, last], count: timed.count)
            guard timed.indices.contains(timelineActiveBin), (0...3).contains(smoothRadius),
                  hdDisplayBins > 0, 180 % hdDisplayBins == 0, hdSmoothSigma.isFinite, hdSmoothSigma > 0,
                  totalDegrees.map({ $0.isFinite && $0 > 0 }) ?? true else {
                throw RFMappingError.invalidData("The layout contains an unsupported display setting.")
            }
            guard valueMode != .meanFiringRate || data.supportsMeanFiringRate else {
                throw RFMappingError.invalidData("The layout requires stimulus presentation counts to display Hz.")
            }
            var cell: CellRef?
            if let selectedCell {
                guard selectedCell.count == 4 else { throw RFMappingError.invalidData("A selected cell needs four indices.") }
                let y = try range(Array(selectedCell.prefix(2)), count: data.nY)
                let x = try range(Array(selectedCell.suffix(2)), count: data.nX)
                cell = CellRef(yStart: y.start, yEnd: y.end, xStart: x.start, xEnd: x.end)
            }
            let ms = data.timeBinEdges.map { $0 * 1000 }
            var state = current
            state.valueMode = valueMode
            state.plotRangeStartMS = ms[rf.start]
            state.plotRangeEndMS = ms[rf.end + 1]
            state.rfSubtractEnabled = subtract != nil
            if let subtract {
                state.subtractRangeStartMS = ms[subtract.start]
                state.subtractRangeEndMS = ms[subtract.end + 1]
            }
            state.timeResolutionMS = ms[timed[0].end + 1] - ms[timed[0].start]
            state.rangeStartMS = ms[timed[timelineRangeStart].start]
            state.rangeEndMS = ms[timed[last].end + 1]
            state.activeTimeMS = (ms[timed[timelineActiveBin].start] + ms[timed[timelineActiveBin].end + 1]) / 2
            state.timelineRangeAnchorMS = nil
            state.xBins = xs.count
            state.yBins = ys.count
            state.flipY = ys.count > 1 ? ys[0].start > ys[1].start : current.flipY
            state.smoothRadius = smoothRadius
            state.palette = palette
            state.polarRadiusMode = polarRadius
            state.spatialPlotFormat = timelinePolar ? .polar : .rectangular
            state.selectedCell = cell
            state.tuningBins = hdDisplayBins
            state.tuningSmoothing = hdSmoothing
            state.tuningSigmaDegrees = hdSmoothSigma * 360 / Double(HDTuningData.defaultDisplayBins)
            state.waveformChannels = waveformChannelMode
            return (state, FigureLayoutGroups(time: timed, x: xs, y: ys))
        }
    }

    @MainActor init(workspace: FigureExportWorkspace) {
        let data = workspace.seed.data
        axes = Axes(data)
        if let loaded = workspace.layoutSettings {
            snapshot = loaded
        } else {
            let store = RFMappingStore(initialData: data, loadDefault: false, discoverJSONChoices: false,
                                       discoverCompanions: false, unitQualityFilterEnabled: false)
            store.applyFigureSnapshot(workspace.renderSettings, groups: workspace.layoutGroups)
            snapshot = Snapshot(store: store, waveform: workspace.companions.waveformChannelMode)
        }
        pages = workspace.pages.map { Page(name: $0.name, plots: $0.plots.map(\.kind), frames: $0.frames) }
        normalizePerUnit = workspace.normalizePerUnit
        includeDetails = workspace.pageStyle == .detailed
        outputFormat = workspace.format
    }

    func validate(for data: RFMappingData) throws {
        guard format == "rfmapping.figure-layout", version == 1 else { throw RFMappingError.invalidData("Unsupported Figure Studio layout version.") }
        guard axes == Axes(data) else { throw RFMappingError.invalidData("The layout’s recorded time and spatial axes differ from this RF dataset.") }
        guard !pages.isEmpty else { throw RFMappingError.invalidData("A layout needs at least one page.") }
    }

    func write(to url: URL) throws {
        _ = try pages.map { try $0.template() }
        let encoder = JSONEncoder()
        encoder.keyEncodingStrategy = .convertToSnakeCase
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        try encoder.encode(self).write(to: url, options: .atomic)
    }

    static func read(from url: URL) throws -> Self {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        let data = try Data(contentsOf: url)
        // Required fields are checked by the typed decoder, including nullable fields.
        // V1 rejects additional settings rather than silently ignoring scientific parameters.
        let layout = try decoder.decode(Self.self, from: data)
        guard let raw = try JSONSerialization.jsonObject(with: data) as? [String: Any],
              let settings = raw["snapshot"] as? [String: Any], settings.count == 20 else {
            throw RFMappingError.invalidData("The layout contains incomplete or unsupported rendering settings.")
        }
        return layout
    }
}
