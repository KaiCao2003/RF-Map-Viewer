import CoreGraphics
import Foundation
import Observation

struct FigureExportRequest: Codable, Hashable {
    let id: UUID
    var firstPage: OutputPageRecipe? = nil
}

@MainActor
final class FigureExportWindowRegistry {
    static let shared = FigureExportWindowRegistry()
    private var seeds: [UUID: FigureExportSeed] = [:]

    func prepare(from store: RFMappingStore, firstPage: OutputPageRecipe? = nil) -> FigureExportRequest? {
        guard let data = store.data, store.canExport,
              !store.locallyNavigableUnitIDs.isEmpty else { return nil }
        let unitPool = store.locallyNavigableUnitIDs
        let currentUnitID = store.selectedUnitID.flatMap {
            unitPool.contains($0) ? $0 : nil
        } ?? unitPool[0]
        let request = FigureExportRequest(id: UUID(), firstPage: firstPage)
        seeds[request.id] = FigureExportSeed(
            data: data,
            unitPool: unitPool,
            viewerSnapshot: store.viewerSyncState,
            currentUnitID: currentUnitID,
            unitQualityFilter: store.unitQualityFilterSnapshot,
            adnFilter: store.adnFilterSnapshot,
            tuningSessionIndex: store.tuningSessionIndex,
            waveformChannelMode: store.waveformChannelMode,
            discoversMissingCompanions: false,
            companions: store.figureExportCompanions
        )
        return request
    }

    func seed(for request: FigureExportRequest) -> FigureExportSeed? {
        seeds[request.id]
    }

    func release(_ request: FigureExportRequest) {
        seeds[request.id] = nil
    }
}

@MainActor
@Observable
final class FigureExportWorkspace {
    private(set) static var activeExportCount = 0
    let seed: FigureExportSeed
    private(set) var layoutSettings: FigureLayoutFile.Snapshot?
    private(set) var layoutGroups: FigureLayoutGroups?
    private(set) var renderSettings: ViewerSyncState
    private let renderer = FigureExportRenderer()
    @ObservationIgnored private var exportTask: Task<Void, Never>?

    var unitSelection: FigureUnitSelection
    var pages: [FigurePageTemplate]
    var format: FigureExportFormat = .pdf
    var pageStyle = FigurePageStyle.detailed
    var normalizePerUnit = true
    var pageSize: FigurePageSizePreset = .letterLandscape
    var baseName = "rfmapping-figures"
    var destinationDirectory: URL?
    var overwriteExisting = false
    var outputScale: CGFloat = 2
    var selectedPlotID: UUID?
    var selectedPageID: UUID? {
        didSet {
            if oldValue != selectedPageID { selectedPlotID = pages.first { $0.id == selectedPageID }?.plots.first?.id }
        }
    }
    var previewUnitID: Int
    private(set) var customSelectionAnchorIndex: Int?
    var companions = FigureExportCompanions()
    var hdTuningURL: URL?
    private(set) var isExporting = false
    var completedPageCount = 0
    var totalPageCount = 0
    var errorMessage: String?
    var successMessage: String?

    init(seed: FigureExportSeed, firstPage recipe: OutputPageRecipe? = nil) {
        self.seed = seed
        renderSettings = seed.viewerSnapshot
        companions = seed.companions
        hdTuningURL = seed.companions.hdTuning?.sourceURL
        unitSelection = FigureUnitSelection(
            mode: .current,
            customUnitIDs: [seed.currentUnitID]
        )
        let firstPage = recipe?.page(for: seed.viewerSnapshot) ?? FigurePageTemplate(
            name: "Page 1", plots: [FigurePlotPlacement(kind: .currentViewerDefault(from: seed.viewerSnapshot))]
        )
        pageStyle = recipe?.style ?? .detailed
        pages = [firstPage]
        selectedPageID = firstPage.id
        selectedPlotID = firstPage.plots.first?.id
        previewUnitID = seed.currentUnitID
        customSelectionAnchorIndex = seed.unitPool.firstIndex(of: seed.currentUnitID)
        if seed.discoversMissingCompanions {
            if companions.hdTuning == nil { discoverHDTuning() }
            if companions.probeGeometry == nil { discoverProbeGeometry() }
            if companions.waveformArtifact == nil { discoverWaveform() }
        }
        freezeCurrentCompanions()
    }

    var resolvedUnitIDs: [Int] {
        unitSelection.resolve(
            unitPool: seed.unitPool,
            currentUnitID: seed.currentUnitID
        )
    }

    var unitPool: [Int] { seed.unitPool }

    var selectedPageIndex: Int? {
        guard let selectedPageID else { return nil }
        return pages.firstIndex { $0.id == selectedPageID }
    }

    var configuration: FigureExportConfiguration {
        FigureExportConfiguration(
            format: format,
            pageSize: pageSize,
            baseName: baseName.trimmingCharacters(in: .whitespacesAndNewlines),
            destinationDirectory: destinationDirectory,
            overwriteExisting: overwriteExisting,
            selectedUnitIDs: resolvedUnitIDs,
            pages: pages,
            viewerSnapshot: renderSettings,
            unitQualityFilter: seed.unitQualityFilter,
            adnFilter: seed.adnFilter,
            outputScale: outputScale,
            pageStyle: pageStyle,
            normalizePerUnit: normalizePerUnit,
            layoutGroups: layoutGroups
        )
    }

    var validationIssues: [FigureExportValidationIssue] {
        FigureExportValidation.issues(for: configuration)
    }

    var previewDescriptor: FigurePageRenderDescriptor? {
        guard let pageIndex = selectedPageIndex, seed.unitPool.contains(previewUnitID) else { return nil }
        // A preview always renders just its unit, using that unit’s scale. Shared
        // limits belong to the final export and may require processing every unit.
        var preview = configuration
        preview.selectedUnitIDs = [previewUnitID]
        preview.normalizePerUnit = true
        return renderer.previewDescriptor(
            unitID: previewUnitID,
            pageIndex: pageIndex,
            configuration: preview,
            data: seed.data,
            companions: companions
        )
    }

    func setUnitSelectionMode(_ mode: FigureUnitSelectionMode) {
        unitSelection.mode = mode
        if mode == .custom {
            let anchorIsValid = customSelectionAnchorIndex.map {
                seed.unitPool.indices.contains($0)
            } ?? false
            if !anchorIsValid {
                customSelectionAnchorIndex = seed.unitPool.firstIndex {
                    unitSelection.customUnitIDs.contains($0)
                }
            }
        }
    }

    /// Finder-style unit-row selection. A plain click replaces the selection,
    /// Command-click toggles one unit while preserving the rest, and
    /// Shift-click selects the inclusive range from the last anchor. Holding
    /// Command with Shift adds that range instead of replacing the selection.
    func selectCustomUnit(
        at index: Int,
        modifiers: FigureUnitSelectionModifiers = []
    ) {
        guard unitSelection.mode == .custom,
              seed.unitPool.indices.contains(index) else { return }
        let unitID = seed.unitPool[index]
        if modifiers.contains(.shift) {
            let anchor = customSelectionAnchorIndex.flatMap {
                seed.unitPool.indices.contains($0) ? $0 : nil
            } ?? index
            let bounds = min(anchor, index)...max(anchor, index)
            let rangeIDs = Set(bounds.map { seed.unitPool[$0] })
            if modifiers.contains(.command) {
                unitSelection.customUnitIDs.formUnion(rangeIDs)
            } else {
                unitSelection.customUnitIDs = rangeIDs
            }
            customSelectionAnchorIndex = anchor
        } else if modifiers.contains(.command) {
            if unitSelection.customUnitIDs.contains(unitID) {
                unitSelection.customUnitIDs.remove(unitID)
            } else {
                unitSelection.customUnitIDs.insert(unitID)
            }
            customSelectionAnchorIndex = index
        } else {
            unitSelection.customUnitIDs = [unitID]
            customSelectionAnchorIndex = index
        }
        previewUnitID = unitID
    }

    /// The visible checkbox is an explicit additive toggle, independent of
    /// keyboard modifiers. It also becomes the anchor for the next range.
    func setCustomUnitSelected(_ selected: Bool, at index: Int) {
        guard unitSelection.mode == .custom,
              seed.unitPool.indices.contains(index) else { return }
        let unitID = seed.unitPool[index]
        if selected {
            unitSelection.customUnitIDs.insert(unitID)
        } else {
            unitSelection.customUnitIDs.remove(unitID)
        }
        customSelectionAnchorIndex = index
        previewUnitID = unitID
    }

    func saveLayout(to url: URL) throws {
        try FigureLayoutFile(workspace: self).write(to: url)
    }

    func loadLayout(from url: URL) throws {
        let layout = try FigureLayoutFile.read(from: url)
        try layout.validate(for: seed.data)
        let calibrated = layout.snapshot.calibrated(for: seed.data)
        let (settings, groups) = try calibrated.restored(on: renderSettings, data: seed.data)
        let templates = try layout.pages.map { try $0.template() }
        if settings.waveformChannels != companions.waveformChannelMode {
            var next = companions
            next.waveformChannelMode = settings.waveformChannels
            companions = try renderer.freezeCompanions(next, data: seed.data, unitIDs: seed.unitPool)
        }
        renderSettings = settings
        layoutSettings = calibrated
        layoutGroups = groups
        pages = templates
        selectedPageID = templates.first?.id
        selectedPlotID = templates.first?.plots.first?.id
        normalizePerUnit = layout.normalizePerUnit
        pageStyle = layout.includeDetails == false ? .presentation : .detailed
        format = layout.outputFormat
    }

    func addPage() {
        let existingNames = Set(pages.map { $0.name.trimmingCharacters(in: .whitespacesAndNewlines) })
        var pageNumber = pages.count + 1
        while existingNames.contains("Page \(pageNumber)") {
            pageNumber += 1
        }
        let page = FigurePageTemplate(
            name: "Page \(pageNumber)",
            plots: [
                FigurePlotPlacement(
                    kind: FigureExportPlotKind.currentViewerDefault(
                        from: seed.viewerSnapshot
                    )
                )
            ]
        )
        pages.append(page)
        selectedPageID = page.id
    }

    func removeSelectedPage() {
        guard pages.count > 1 else { return }
        guard let index = selectedPageIndex else { return }
        pages.remove(at: index)
        selectedPageID = pages[min(index, pages.count - 1)].id
    }

    func moveSelectedPage(_ offset: Int) {
        guard let index = selectedPageIndex else { return }
        let destination = index + offset
        guard pages.indices.contains(destination) else { return }
        pages.swapAt(index, destination)
    }

    func addPlot(_ kind: FigureExportPlotKind) {
        guard let index = selectedPageIndex, pages[index].plots.count < 9 else { return }
        do {
            let frames = try FigureGrid.adding(to: pages[index].frames)
            let placement = FigurePlotPlacement(kind: kind)
            pages[index].plots.append(placement)
            pages[index].setFrames(frames)
            selectedPlotID = placement.id
        } catch { errorMessage = error.localizedDescription }
    }

    func arrangeSelectedPage() {
        guard let index = selectedPageIndex, pages[index].plots.count <= 9 else { return }
        pages[index].setFrames(FigureGrid.automatic(pages[index].plots.count))
    }

    func placePlot(_ id: UUID, in target: FigureFrame) {
        guard let page = selectedPageIndex, let index = pages[page].plots.firstIndex(where: { $0.id == id }) else { return }
        do {
            let frames = try FigureGrid.placing(target, at: index, in: pages[page].frames)
            pages[page].setFrames(frames)
            selectedPlotID = id
        } catch { errorMessage = error.localizedDescription }
    }


    func removePlot(_ placementID: UUID) {
        guard let pageIndex = selectedPageIndex else { return }
        guard let index = pages[pageIndex].plots.firstIndex(where: { $0.id == placementID }) else { return }
        pages[pageIndex].plots.remove(at: index)
        if selectedPlotID == placementID {
            let plots = pages[pageIndex].plots
            selectedPlotID = plots.isEmpty ? nil : plots[min(index, plots.count - 1)].id
        }
    }

    func movePlot(_ placementID: UUID, offset: Int) {
        guard let pageIndex = selectedPageIndex,
              let plotIndex = pages[pageIndex].plots.firstIndex(where: { $0.id == placementID }) else {
            return
        }
        let destination = plotIndex + offset
        guard pages[pageIndex].plots.indices.contains(destination) else { return }
        let slots = pages[pageIndex].frames
        pages[pageIndex].plots.swapAt(plotIndex, destination)
        if slots.count == pages[pageIndex].plots.count { pages[pageIndex].setFrames(slots) }
    }

    func setHDTuningURL(_ url: URL) {
        do {
            let accessing = url.startAccessingSecurityScopedResource()
            defer { if accessing { url.stopAccessingSecurityScopedResource() } }
            companions.hdTuning = try HDTuningData(url: url)
            companions.hdError = nil
            hdTuningURL = url.standardizedFileURL
            if freezeCurrentCompanions() {
                successMessage = "Loaded HD tuning data from \(url.lastPathComponent)."
            }
        } catch {
            companions.hdTuning = nil
            companions.hdError = error.localizedDescription
            hdTuningURL = url.standardizedFileURL
            errorMessage = "HD tuning data could not be loaded: \(error.localizedDescription)"
            _ = freezeCurrentCompanions()
        }
    }

    func setProbePositionsURL(_ url: URL) {
        let accessing = url.startAccessingSecurityScopedResource()
        defer { if accessing { url.stopAccessingSecurityScopedResource() } }
        let probeName = HDTuningDiscovery.probeName(forRFURL: seed.data.url)
            ?? HDTuningDiscovery.probeName(forRFURL: url)
            ?? "Probe"
        let directory = url.deletingLastPathComponent()
        let adjacentChannels = directory.appendingPathComponent("channels.csv")
        let channelsURL = FileManager.default.fileExists(atPath: adjacentChannels.path)
            ? adjacentChannels
            : nil
        let paths = ProbeGeometryPaths(
            probeName: probeName,
            positionsURL: url.standardizedFileURL,
            channelsURL: channelsURL?.standardizedFileURL
        )
        do {
            companions.probeGeometry = try ProbeGeometryDiscovery.load(
                paths,
                rfUnitIDs: seed.unitPool
            )
            companions.probeError = nil
            if freezeCurrentCompanions() {
                successMessage = "Loaded probe positions from \(url.lastPathComponent)."
            }
        } catch {
            companions.probeGeometry = nil
            companions.probeError = error.localizedDescription
            errorMessage = "Probe positions could not be loaded: \(error.localizedDescription)"
            _ = freezeCurrentCompanions()
        }
    }

    func export() {
        guard !isExporting else { return }
        let issues = validationIssues
        guard issues.isEmpty else {
            errorMessage = issues.map(\.message).joined(separator: "\n")
            return
        }
        let exportConfiguration = configuration
        let exportCompanions = companions
        Self.activeExportCount += 1
        isExporting = true
        completedPageCount = 0
        totalPageCount = exportConfiguration.selectedUnitIDs.count * exportConfiguration.pages.count
        errorMessage = nil
        successMessage = nil
        // Yield once so the independent composer window can display its
        // progress state before ImageRenderer begins its main-actor work.
        exportTask = Task { @MainActor in
            defer {
                Self.activeExportCount -= 1
                self.isExporting = false
                self.exportTask = nil
            }
            await Task.yield()
            do {
                let result = try await self.renderer.export(
                    configuration: exportConfiguration,
                    data: self.seed.data,
                    companions: exportCompanions,
                    progress: { progress in
                        self.completedPageCount = progress.completedPages
                        self.totalPageCount = progress.totalPages
                    }
                )
                self.successMessage = "Exported \(result.pageCount) page(s) to \(result.outputURL.path)."
            } catch is CancellationError {
                self.successMessage = "Figure export cancelled. No partial output was published."
            } catch {
                self.errorMessage = error.localizedDescription
            }
        }
    }

    func cancelExport() {
        exportTask?.cancel()
    }

    private func discoverHDTuning() {
        guard let url = HDTuningDiscovery.discover(
            forRFURL: seed.data.url,
            sessionIndex: seed.tuningSessionIndex
        ) else {
            companions.hdError = "No tuning curve was found for exact session \(seed.tuningSessionIndex)."
            return
        }
        hdTuningURL = url
        do {
            companions.hdTuning = try HDTuningData(url: url)
            companions.hdError = nil
        } catch {
            companions.hdError = error.localizedDescription
        }
    }

    private func discoverProbeGeometry() {
        guard let paths = ProbeGeometryDiscovery.discover(forRFURL: seed.data.url) else {
            companions.probeError = nil
            return
        }
        do {
            companions.probeGeometry = try ProbeGeometryDiscovery.load(
                paths,
                rfUnitIDs: seed.unitPool
            )
            companions.probeError = nil
        } catch {
            companions.probeGeometry = nil
            companions.probeError = error.localizedDescription
        }
    }

    private func discoverWaveform() {
        companions.waveformChannelMode = seed.waveformChannelMode
        do {
            companions.waveformArtifact = try WaveformArtifactStore.discover(
                forRFURL: seed.data.url
            )
            companions.waveformError = nil
        } catch {
            companions.waveformArtifact = nil
            companions.waveformError = error.localizedDescription
        }
    }

    /// Establishes the immutable scientific snapshot shared by preview and
    /// final rendering. Failure clears decoded payloads and deliberately keeps
    /// an empty frozen unit scope so export fails closed instead of rendering a
    /// mixture of old and new companion files.
    @discardableResult
    private func freezeCurrentCompanions() -> Bool {
        do {
            companions = try renderer.freezeCompanions(
                companions,
                data: seed.data,
                unitIDs: seed.unitPool
            )
            return true
        } catch {
            var unavailable = FigureExportCompanions()
            unavailable.waveformChannelMode = companions.waveformChannelMode
            unavailable.hdError = companions.hdError
                ?? "HD tuning snapshot is unavailable because companion freezing failed."
            unavailable.probeError = companions.probeError
                ?? "Probe geometry snapshot is unavailable because companion freezing failed."
            unavailable.waveformError = companions.waveformError
                ?? "Waveform snapshot is unavailable because companion freezing failed."
            unavailable.frozenInputs = []
            unavailable.frozenUnitIDs = []
            companions = unavailable
            errorMessage = "Scientific companions could not be frozen for this composer: "
                + error.localizedDescription
            return false
        }
    }

    func clearExportSelection() {
        unitSelection.mode = .custom
        unitSelection.customUnitIDs.removeAll()
        customSelectionAnchorIndex = nil
    }

    func stepPreviewUnit(_ offset: Int) {
        let units = seed.unitPool
        guard !units.isEmpty, let index = units.firstIndex(of: previewUnitID) else { return }
        previewUnitID = units[(index + offset % units.count + units.count) % units.count]
    }
}
