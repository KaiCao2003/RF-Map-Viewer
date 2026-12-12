import Foundation
import Observation

@Observable
@MainActor
final class AutocorrelogramModel {
    struct Document: Equatable {
        let id: ObjectIdentifier
        let url: URL
        let probe: String?
    }

    struct PlotRequest: Equatable {
        let source: ACGSource
        let unitID: Int
        let binMS: Double
        let windowMS: Double
        let revision: Int
    }

    let store: RFMappingStore?
    private(set) var session: URL?
    private(set) var sorting: URL?
    private(set) var sourceRevision = 0
    private(set) var checkedSession = false
    private(set) var checkingSource = false
    private(set) var sourceError: String?
    private(set) var plotError: String?
    private var manual = false
    private var standaloneUnits: [Int] = []
    private var standaloneUnit: Int?
    private var previous: PlotRequest?
    private var spikes: Autocorrelogram.Spikes?
    private var plot: Autocorrelogram?
    var binMS = 1.0
    var windowMS = 50.0

    init(store: RFMappingStore?) { self.store = store }

    var document: Document? {
        guard let store, let data = store.data else { return nil }
        return Document(id: ObjectIdentifier(data), url: data.url, probe: store.adnProbeName)
    }

    var unitIDs: [Int] { store?.locallyNavigableUnitIDs ?? standaloneUnits }

    var selectedUnit: Int? {
        get { store?.selectedUnitID ?? standaloneUnit }
        set {
            guard let newValue, unitIDs.contains(newValue) else { return }
            if let store { store.selectUnitID(newValue) }
            else { standaloneUnit = newValue }
        }
    }

    func stepUnit(_ delta: Int) {
        let ids = unitIDs
        guard !ids.isEmpty else { return }
        let index = selectedUnit.flatMap { ids.firstIndex(of: $0) } ?? (delta > 0 ? -1 : 0)
        selectedUnit = ids[(index + ids.count + delta) % ids.count]
    }

    var request: PlotRequest? {
        guard let session, let sorting, checkedSession, !checkingSource,
              let unit = selectedUnit, unitIDs.contains(unit) else { return nil }
        return PlotRequest(source: ACGSource(session: session, sorting: sorting), unitID: unit,
                           binMS: binMS, windowMS: windowMS, revision: sourceRevision)
    }

    var currentPlot: Autocorrelogram? { previous == request ? plot : nil }
    var recordingInputs: [RecordingInput] { spikes?.recordingInputs ?? [] }

    func documentChanged(from old: Document?, to new: Document?) {
        if old?.url != new?.url { manual = false }
        reset(session: manual ? session : nil, sorting: manual ? sorting : nil)
    }

    func chooseSession(_ url: URL) {
        manual = true
        reset(session: url, sorting: nil)
    }

    func chooseSorting(_ url: URL, for folder: URL) {
        guard session == folder, checkedSession else { return }
        manual = true
        reset(session: folder, sorting: url)
    }

    func retry() { reset(session: session, sorting: sorting) }

    private func reset(session: URL?, sorting: URL?) {
        self.session = session
        self.sorting = sorting
        checkedSession = false
        checkingSource = true
        standaloneUnits = []
        standaloneUnit = nil
        sourceError = nil
        plotError = nil
        previous = nil
        spikes = nil
        plot = nil
        sourceRevision += 1
    }

    /// Returns the validated session only when a new sorter prompt is needed.
    func resolveSource() async -> URL? {
        let revision = sourceRevision
        checkingSource = true
        defer { if revision == sourceRevision { checkingSource = false } }
        do {
            if !manual, let document {
                let inferred = try await correlogramTask {
                    ACGSource.infer(rfURL: document.url, probeName: document.probe)
                }
                guard revision == sourceRevision, self.document == document else { return nil }
                session = inferred?.session
                sorting = inferred?.sorting
                checkedSession = inferred != nil
            } else if let session {
                let valid = try await correlogramTask { !ACGSource.descriptors(in: session).isEmpty }
                guard revision == sourceRevision else { return nil }
                guard valid else {
                    throw RFMappingError.invalidData("Choose an Open Ephys session containing a recording structure.oebin.")
                }
                checkedSession = true
                guard let sorting else { return session }
                if store == nil {
                    let source = ACGSource(session: session, sorting: sorting)
                    let ids = try await correlogramTask { try source.availableUnits() }
                    guard revision == sourceRevision else { return nil }
                    guard let first = ids.first else { throw RFMappingError.invalidData("This Kilosort folder has no sorted units.") }
                    standaloneUnits = ids
                    standaloneUnit = first
                }
            }
        } catch {
            if !Task.isCancelled, revision == sourceRevision { sourceError = error.localizedDescription }
        }
        return nil
    }

    func refresh() async {
        plotError = nil
        guard let request, currentPlot == nil else { return }
        let cached = previous?.source == request.source && previous?.unitID == request.unitID ? spikes : nil
        do {
            let (spikes, plot) = try await correlogramTask {
                let samples = try cached ?? request.source.spikes(unitID: request.unitID)
                return (samples, try samples.histogram(binMS: request.binMS, windowMS: request.windowMS))
            }
            guard self.request == request else { return }
            previous = request
            self.spikes = spikes
            self.plot = plot
        } catch {
            if !Task.isCancelled, self.request == request { plotError = error.localizedDescription }
        }
    }
}

// SwiftUI cancels the view task on unit/source changes and on window close.
// Forward cancellation to the worker reading potentially large files.
func correlogramTask<Value: Sendable>(_ work: @escaping @Sendable () throws -> Value) async throws -> Value {
    let task = Task.detached(priority: .userInitiated, operation: work)
    let value = try await withTaskCancellationHandler { try await task.value } onCancel: { task.cancel() }
    try Task.checkCancellation()
    return value
}
