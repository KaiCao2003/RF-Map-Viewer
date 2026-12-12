import Foundation
import Observation

@Observable
@MainActor
final class CrossCorrelogramModel {
    var session: URL?
    var probe: String
    var selection: [Int?] = [nil, nil, nil] { didSet { if oldValue != selection { plot = nil } } }
    var binMS = "1" { didSet { if oldValue != binMS { plot = nil } } }
    var windowMS = "50" { didSet { if oldValue != windowMS { plot = nil } } }
    private(set) var units: [Int] = []
    private(set) var plot: CrossCorrelogram?
    private(set) var error: String?
    private(set) var busy = false
    private(set) var revision = 0
    private var plotting = false

    init(store: RFMappingStore?) {
        session = store?.data.flatMap { ADNSelection.dataDirectory(forRFURL: $0.url)?.deletingLastPathComponent() }
        probe = store?.adnProbeName == "ProbeB" ? "B" : "A"
        selection[0] = store?.selectedUnitID
    }

    func reload(plot: Bool) {
        self.plot = nil
        plotting = plot
        error = nil
        revision += 1
    }

    func run() async {
        guard let session else { return }
        let source = CCGSource(session: session, probe: probe)
        let revision = revision
        busy = true
        defer { if revision == self.revision { busy = false } }
        do {
            if plotting {
                let chosen = selection.compactMap { $0 }
                guard selection[0] != nil, selection[1] != nil else {
                    throw RFMappingError.invalidData("Select Unit 1 and Unit 2. Unit 3 is optional.")
                }
                guard let bin = Double(binMS), let window = Double(windowMS) else {
                    throw RFMappingError.invalidData("Enter a bin size and a window size in milliseconds.")
                }
                let result = try await correlogramTask {
                    try source.compute(units: chosen, binMS: bin, windowMS: window)
                }
                if self.revision == revision { plot = result }
            } else {
                units = []
                let available = try await correlogramTask { try source.availableUnits() }
                guard self.revision == revision else { return }
                units = available
                var used = Set<Int>()
                for index in selection.indices {
                    if let id = selection[index], units.contains(id), used.insert(id).inserted { continue }
                    selection[index] = index < 2 ? units.first(where: { !used.contains($0) }) : nil
                    if let id = selection[index] { used.insert(id) }
                }
                if units.count < 2 { error = "This probe has fewer than two sorted units." }
            }
        } catch {
            if !Task.isCancelled, self.revision == revision { self.error = error.localizedDescription }
        }
    }
}
