import Foundation
import Observation

struct SyncDocumentChoice: Identifiable, Equatable {
    let id: UUID
    let name: String
    let path: String
    let groupNumber: Int?
}

/// The built-in command shares every loaded document. Window Sync scopes sharing to chosen groups.
@MainActor
@Observable
final class DocumentSyncRegistry {
    static let shared = DocumentSyncRegistry()

    private final class DocumentWindow {
        weak var store: RFMappingStore?
        let number: Int

        init(_ store: RFMappingStore, number: Int) {
            self.store = store
            self.number = number
        }
    }

    private enum Scope: Hashable {
        case allWindows
        case group(Int)
    }

    private var windows: [UUID: DocumentWindow] = [:]
    private var membership: [UUID: Scope] = [:]
    @ObservationIgnored private var engines: [Scope: WindowPairingCoordinator] = [:]
    let tabs = DocumentTabGroups()
    private let preferences: UserDefaults
    private(set) var settings: WindowSyncSettings

    init(preferences: UserDefaults = .standard) {
        self.preferences = preferences
        settings = preferences.data(forKey: "rfmapping.windowSync").flatMap {
            try? JSONDecoder().decode(WindowSyncSettings.self, from: $0)
        } ?? WindowSyncSettings()
    }

    func save(_ settings: WindowSyncSettings, from source: RFMappingStore?) {
        self.settings = settings
        persistSettings()
        for (scope, engine) in engines {
            let candidates = windows.filter { membership[$0.key] == scope }
            let sourceID = candidates.first(where: { $0.value.store === source })?.key
                ?? candidates.min(by: { $0.value.number < $1.value.number })?.key
            if let sourceID { engine.applySettings(settings, from: sourceID) }
        }
    }

    private func persistSettings() {
        if let encoded = try? JSONEncoder().encode(settings) {
            preferences.set(encoded, forKey: "rfmapping.windowSync")
        }
    }

    private func makeEngine() -> WindowPairingCoordinator {
        let engine = WindowPairingCoordinator()
        engine.settings = settings
        engine.stimulusLayersChanged = { [weak self] stimulus, layers in
            guard let self else { return }
            self.settings[stimulus] = layers
            self.persistSettings()
            for engine in self.engines.values { engine.refreshStimulusLayers(self.settings) }
        }
        return engine
    }

    private var nextWindowNumber = 1
    var pickerDocument: UUID?
    func requestPicker(for id: UUID) { pickerDocument = id }

    func activateUtility(_ utility: String, for id: UUID) {
        NativeDocumentWindows.shared.activate(id)
        if utility == "window_sync" {
            requestPicker(for: id)
        } else if let result = counterpart(for: id), result.target != nil {
            switchCounterpart(from: id)
        } else {
            store(for: id)?.errorMessage = counterpart(for: id)?.detail ?? "Open corresponding ON and OFF maps together to switch between them."
        }
    }
    private(set) var groupControlsEnabled = false
    var isSyncingAll: Bool { membership.values.contains(.allWindows) }

    func register(_ store: RFMappingStore, id: UUID) {
        if windows[id]?.store === store { return }
        unregister(id: id)
        store.workspaceManaged = true
        windows[id] = DocumentWindow(store, number: nextWindowNumber)
        nextWindowNumber += 1
        observeAnnotationChanges(in: store)
        documentDidLoad(id: id)
    }

    func unregister(id: UUID) {
        disconnect(id)
        tabs.assign(id, to: nil)
        if let store = windows.removeValue(forKey: id)?.store {
            store.workspaceManaged = false
            store.adnSelectionDidChange = nil
        }
    }

    func store(for id: UUID) -> RFMappingStore? { windows[id]?.store }

    var recordingInputs: [RecordingInput] {
        windows.values.flatMap { $0.store?.recordingInputs ?? [] }
    }

    func reloadFileLabels(for source: URL) {
        let canonical = source.standardizedFileURL.resolvingSymlinksInPath()
        for window in windows.values where window.store?.data?.url.resolvingSymlinksInPath() == canonical {
            window.store?.refreshFileLabels()
        }
    }

    func fileLabels(for id: UUID) -> [String] {
        guard let store = windows[id]?.store, let data = store.data else { return [] }
        return RFFileLabels.labels(data: data, geometry: store.probeGeometry, waveform: store.waveformArtifact, legacy: store.legacyFileLabels)
    }

    func syncNotes(for sourceID: UUID) -> [String] {
        guard let scope = membership[sourceID], let data = windows[sourceID]?.store?.data else { return [] }
        let peers = membership.compactMap { id, memberScope in
            memberScope == scope && id != sourceID ? windows[id]?.store?.data : nil
        }
        var notes: [String] = []
        if settings.fields.contains(.unit), peers.contains(where: { $0.unitPool != data.unitPool }) {
            notes.append("Unit lists differ. Missing units display N/A.")
        }
        if settings.fields.contains(.selectedCell), peers.contains(where: { $0.xPositions != data.xPositions || $0.yPositions != data.yPositions }) {
            notes.append("Spatial coordinates differ. Selection follows the source bin indices.")
        }
        return notes
    }

    func candidates(for sourceID: UUID) -> [SyncDocumentChoice] {
        let loaded = windows.compactMap { id, window -> (id: UUID, number: Int, url: URL)? in
            guard let data = window.store?.data, !data.unitPool.isEmpty else { return nil }
            return (id, window.number, data.url)
        }
        let duplicates = Dictionary(grouping: loaded, by: { $0.url })
        return loaded.filter { $0.id != sourceID }.sorted { $0.number < $1.number }.map { window in
            let fileName = window.url.lastPathComponent
            let name = duplicates[window.url, default: []].count > 1
                ? "\(fileName) · Window \(window.number)" : fileName
            return SyncDocumentChoice(
                id: window.id, name: name, path: window.url.path, groupNumber: groupNumber(for: window.id)
            )
        }
    }

    func documentDidLoad(id: UUID) {
        if groupControlsEnabled { reconcileGroups(from: id); return }
        guard let engine = engines[.allWindows], membership[id] == nil,
              let store = windows[id]?.store, let data = store.data, !data.unitPool.isEmpty else { return }
        attach(store, id: id, to: .allWindows, engine: engine)
    }

    func toggleAll(from sourceID: UUID) {
        guard !groupControlsEnabled else { return }
        if isSyncingAll {
            stopSync(in: .allWindows)
            return
        }
        let partners = candidates(for: sourceID)
        guard !partners.isEmpty, let source = windows[sourceID]?.store,
              let data = source.data, !data.unitPool.isEmpty else { return }
        let engine = makeEngine()
        engines[.allWindows] = engine
        attach(source, id: sourceID, to: .allWindows, engine: engine)
        for partner in partners { documentDidLoad(id: partner.id) }
        engine.setPairingEnabled(true, sourceID: sourceID)
    }

    func setGroupControlsEnabled(_ enabled: Bool) {
        guard enabled != groupControlsEnabled else { return }
        for scope in Array(engines.keys) { stopSync(in: scope) }
        groupControlsEnabled = enabled
        if enabled { reconcileGroups(from: nil) }
    }

    private func stopSync(in scope: Scope) {
        guard let engine = engines[scope] else { return }
        let members = membership.filter { $0.value == scope }.keys
        if let source = members.first { engine.setPairingEnabled(false, sourceID: source) }
        for member in members { detach(member, from: engine) }
        engines[scope] = nil
    }

    func groupNumber(for sourceID: UUID) -> Int? { tabs.membership[sourceID] }

    func partners(for sourceID: UUID) -> Set<UUID> {
        guard let number = groupNumber(for: sourceID) else { return [] }
        return tabs.members(of: number).subtracting([sourceID])
    }

    func setPartners(_ partners: Set<UUID>, for sourceID: UUID) {
        guard groupControlsEnabled, windows[sourceID]?.store != nil else { return }
        let selected = partners.intersection(candidates(for: sourceID).map(\.id))
        if selected.isEmpty { leave(sourceID); return }
        if groupNumber(for: sourceID) == nil { tabs.createDefault(including: sourceID) }
        guard let group = groupNumber(for: sourceID) else { return }
        let previous = self.partners(for: sourceID)
        for id in previous.subtracting(selected) { moveToGroup(id, group: nil) }
        for (id, _) in windows.sorted(by: { $0.value.number < $1.value.number })
            where selected.contains(id) && !previous.contains(id) {
            moveToGroup(id, group: group)
        }
        tabs.reveal(sourceID)
        reconcileGroups(from: sourceID)
    }

    func createGroup(name: String, color: TabGroupColor, for id: UUID) {
        let peers = partners(for: id)
        tabs.create(name: name, color: color, including: id)
        NativeDocumentWindows.shared.place(id, afterGroup: peers)
        reconcileGroups(from: id)
    }

    func assign(_ id: UUID, to group: Int?) {
        moveToGroup(id, group: group)
        reconcileGroups(from: id)
    }

    private func moveToGroup(_ id: UUID, group: Int?) {
        guard groupNumber(for: id) != group else { return }
        let peers = group.map(tabs.members(of:)) ?? partners(for: id)
        tabs.assign(id, to: group)
        let native = NativeDocumentWindows.shared
        native.place(id, afterGroup: peers)
        if native.activeID == id { tabs.reveal(id) }
    }

    func move(_ id: UUID, onto target: UUID) {
        tabs.assign(id, to: groupNumber(for: target))
        NativeDocumentWindows.shared.move(id, onto: target)
        reconcileGroups(from: id)
    }

    func leave(_ sourceID: UUID) { assign(sourceID, to: nil) }

    private func reconcileGroups(from source: UUID?) {
        guard groupControlsEnabled else { return }
        let ready = windows.filter { $0.value.store?.data?.unitPool.isEmpty == false }
        let byGroup = Dictionary(grouping: ready.keys, by: { tabs.membership[$0] })
        var desired: [UUID: Scope] = [:]
        for (key, ids) in byGroup where ids.count >= 2 {
            guard let key else { continue }
            for id in ids { desired[id] = .group(key) }
        }
        for (id, scope) in membership where desired[id] != scope {
            if let engine = engines[scope] { detach(id, from: engine) }
        }
        let scopes = Set(desired.values)
        for scope in Array(engines.keys) where !scopes.contains(scope) { stopSync(in: scope) }
        for scope in scopes {
            let engine = engines[scope] ?? makeEngine()
            engines[scope] = engine
            let ids = ready.keys.filter { desired[$0] == scope }.sorted { ready[$0]!.number < ready[$1]!.number }
            for id in ids where membership[id] == nil {
                if let store = ready[id]?.store { attach(store, id: id, to: scope, engine: engine) }
            }
            if !engine.isPairingEnabled, let first = ids.first {
                let owner = source.flatMap { ids.contains($0) ? $0 : nil } ?? first
                engine.setPairingEnabled(true, sourceID: owner)
            }
        }
    }

    private func disconnect(_ sourceID: UUID) {
        guard let scope = membership[sourceID], let engine = engines[scope] else { return }
        detach(sourceID, from: engine)
        let remaining = membership.filter { $0.value == scope }.keys
        if remaining.count < 2 {
            for id in remaining { detach(id, from: engine) }
            engines[scope] = nil
        }
    }

    func synchronizedStateDidChange(_ state: ViewerSyncState, from sourceID: UUID) {
        guard let scope = membership[sourceID] else { return }
        engines[scope]?.synchronizedStateDidChange(state, from: sourceID)
    }

    private func attach(_ store: RFMappingStore, id: UUID, to scope: Scope, engine: WindowPairingCoordinator) {
        membership[id] = scope
        store.windowSyncScope = engine.scopeID
        store.sharesUnitSelection = settings.fields.contains(.unit)
        engine.register(store, id: id)
        observeAnnotationChanges(in: store)
    }

    private func detach(_ id: UUID, from engine: WindowPairingCoordinator) {
        membership[id] = nil
        engine.unregister(id: id)
        if let store = windows[id]?.store {
            store.finishWindowSync()
            store.setPairedUnitIDs(nil)
            observeAnnotationChanges(in: store)
        }
    }

    // Annotation files are shared by path and probe independently of view synchronization.
    private func observeAnnotationChanges(in source: RFMappingStore) {
        source.adnSelectionDidChange = { [weak self, weak source] in
            guard let self, let source, let url = source.adnSelectionURL,
                  let probe = source.adnProbeName else { return }
            for window in self.windows.values {
                guard let store = window.store, store !== source, store.adnSelectionURL == url,
                      store.adnProbeName == probe else { continue }
                store.applyADNSelection(source.adnUnitIDs)
            }
        }
    }
}
