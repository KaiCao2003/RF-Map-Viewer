import Foundation
import Observation

@MainActor
@Observable
final class ROIEditorModel {
    private struct Snapshot {
        var unitIDs: Set<Int>
        var contours: [[CGPoint]] = []
    }

    let geometry: ProbeGeometry
    let classes: [Int: Int]
    private let preference: URL
    private weak var store: RFMappingStore?
    private var history: [Snapshot] = []
    private var saved: Set<Int>
    private var selection: Snapshot
    private(set) var name: String
    private(set) var url: URL
    var hiddenClasses = Set<Int>()
    var depth = 1.0
    var message = ""

    init(geometry: ProbeGeometry, classes: [Int: Int], name: String, url: URL,
         selected: Set<Int>, store: RFMappingStore) {
        self.geometry = geometry
        self.classes = classes
        self.name = name
        self.url = url
        self.saved = selected
        self.selection = Snapshot(unitIDs: selected)
        self.preference = store.roiPreferenceURL
        self.store = store
    }

    static func load(for store: RFMappingStore) async throws -> ROIEditorModel? {
        guard let rf = store.data?.url, let url = store.adnSelectionURL else { return nil }
        let name = store.roiName
        let attached = store.probeGeometry.map {
            ProbeGeometryPaths(probeName: $0.probeName, positionsURL: $0.positionsURL, channelsURL: $0.channelsURL)
        }
        let tuning = store.hdTuning
        let session = store.tuningSessionIndex
        let task = Task.detached(priority: .userInitiated) { () throws -> (ProbeGeometry, [Int: Int], Set<Int>)? in
            guard let paths = attached ?? ProbeGeometryDiscovery.discover(forRFURL: rf) else { return nil }
            // The RF sidebar only needs the exported units. A region can also
            // contain sorted units that have no RF map.
            let geometry = try ProbeGeometryDiscovery.load(paths)
            var curve = tuning
            if curve == nil, let path = HDTuningDiscovery.discover(forRFURL: rf, sessionIndex: session) {
                curve = try HDTuningData(url: path)
            }
            var classes: [Int: Int] = [:]
            if let curve {
                for unit in curve.unitIDs {
                    if let value = try curve.unit(byID: unit).hdClass, (0...3).contains(value) { classes[unit] = value }
                }
            }
            return (geometry, classes, try ADNSelection.load(from: url, probeName: geometry.probeName))
        }
        guard let (geometry, classes, ids) = try await task.value, store.data?.url == rf, store.adnSelectionURL == url else { return nil }
        return ROIEditorModel(geometry: geometry, classes: classes, name: name, url: url, selected: ids, store: store)
    }

    var visible: [ProbeUnitPosition] {
        geometry.positionedUnits.filter { !hiddenClasses.contains(classes[$0.unitID] ?? -1) }
    }
    var selected: Set<Int> { selection.unitIDs }
    var contours: [[CGPoint]] { selection.contours }
    var canUndo: Bool { !history.isEmpty }
    var dirty: Bool { saved != selected }

    func toggle(_ unitID: Int) {
        guard visible.contains(where: { $0.unitID == unitID }) else {
            message = "Enter a visible unit ID from this probe."
            return
        }
        history.append(selection)
        selection.unitIDs.formSymmetricDifference([unitID])
        message = "Updated unit \(unitID)."
    }

    func include(_ vertices: [CGPoint]) {
        guard vertices.count >= 3 else { return }
        let included = visible.compactMap { unit -> Int? in
            guard let p = unit.position, Self.contains(CGPoint(x: p.x, y: p.y), in: vertices) else { return nil }
            return unit.unitID
        }
        history.append(selection)
        selection.unitIDs.formUnion(included)
        selection.contours.append(vertices)
        message = "Loop includes \(included.count) units."
    }

    // Include the boundary within 1e-9 µm, independent of zoom or display size.
    private static func contains(_ point: CGPoint, in vertices: [CGPoint]) -> Bool {
        guard var start = vertices.last else { return false }
        var inside = false
        for end in vertices {
            defer { start = end }
            let dx = end.x - start.x
            let dy = end.y - start.y
            let length = hypot(dx, dy)
            guard length > 0 else { continue }
            let x = point.x - start.x, y = point.y - start.y
            let along = (x * dx + y * dy) / length
            if abs(x * dy - y * dx) <= 1e-9 * length, along >= -1e-9, along <= length + 1e-9 { return true }
            if (start.y > point.y) != (end.y > point.y), point.x < start.x + y * dx / dy { inside.toggle() }
        }
        return inside
    }

    func undo() {
        guard let last = history.popLast() else { return }
        selection = last
        message = "Undid selection change."
    }

    func clear() {
        history.append(selection)
        selection = Snapshot(unitIDs: [])
        message = "Cleared selection."
    }

    func changeName(_ input: String) throws {
        let next = try ADNSelection.normalizedName(input)
        guard next != name else { return }
        let destination = url.deletingLastPathComponent().appendingPathComponent("\(next)_unit.npy")
        let ids = try ADNSelection.load(from: destination, probeName: geometry.probeName)
        try ADNSelection.remember(next, at: preference)
        name = next
        url = destination
        history.removeAll()
        saved = ids
        selection = Snapshot(unitIDs: ids)
        message = ""
        store?.acceptAnnotation(ids, name: name, url: url, probe: geometry.probeName)
    }

    func save() throws {
        let merged = try ADNSelection.saveEdits(original: saved, edited: selected, probeName: geometry.probeName, to: url)
        // Undo snapshots created before a concurrent edit could revert that edit.
        if merged != selected {
            history.removeAll()
            selection.unitIDs = merged
        }
        saved = merged
        store?.acceptAnnotation(merged, name: name, url: url, probe: geometry.probeName)
        message = "Saved \(merged.count) units in \(name)."
    }
}
