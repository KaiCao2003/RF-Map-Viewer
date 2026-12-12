import AppKit

struct DocumentWindowRequest: Codable, Hashable {
    let id: UUID
    let path: String
    let tabOwner: UUID?

    init(url: URL, tabOwner: UUID? = nil) {
        id = UUID()
        self.tabOwner = tabOwner
        path = url.standardizedFileURL.path
    }
}

@MainActor
final class WindowRouter {
    static let shared = WindowRouter()

    private struct PendingExternalOpen {
        let urls: [URL]
        let completion: (Bool) -> Void
    }

    private let activeStore: @MainActor () -> RFMappingStore?
    private var pendingCompanions: [URL] = []
    private var companionsByRequest: [UUID: [URL]] = [:]
    private var latestUnattachedRequest: UUID?
    private var drainingExternalOpens = false
    var launchRequest: ViewerLaunchRequest?
    private var launchUtility: (id: UUID, request: ViewerLaunchRequest)?
    private var launchReply: ((Bool) -> Void)?

    init(activeStore: @escaping @MainActor () -> RFMappingStore? = {
        NativeDocumentWindows.shared.activeID.flatMap { DocumentSyncRegistry.shared.store(for: $0) }
    }) { self.activeStore = activeStore }

    private var opener: ((DocumentWindowRequest) -> Void)?
    private var pending: [DocumentWindowRequest] = []
    private var pendingExternalOpens: [PendingExternalOpen] = []
    private var preparedDocuments: [UUID: RFMappingData] = [:]
    private var opening: [UUID: [RecordingInput]] = [:]
    private var mounting: [UUID: RecordingInput] = [:]

    var pendingRecordingInputs: [RecordingInput] {
        var queued = pendingExternalOpens.flatMap(\.urls) + pendingCompanions + companionsByRequest.values.flatMap { $0 }
        if let request = launchUtility?.request {
            queued += [request.probe, request.channels, request.tuning].compactMap { $0 }
        }
        return opening.values.flatMap { $0 } + mounting.values + queued.map(RecordingInput.init)
    }
    private weak var welcomeWindow: NSWindow?
    private var dismissWelcomeImporter: (() -> Void)?
    var openWelcomeWindow: (() -> Void)?

    func registerWelcomeWindow(_ window: NSWindow, dismissImporter: @escaping () -> Void = {}) {
        welcomeWindow = window
        dismissWelcomeImporter = dismissImporter
    }

    func isWelcomeWindow(_ window: NSWindow) -> Bool {
        welcomeWindow === window
    }

    func documentDidAppear() {
        dismissWelcomeImporter?()
        welcomeWindow?.orderOut(nil)
    }

    func showWelcome(openNew: () -> Void) {
        if let welcomeWindow {
            welcomeWindow.deminiaturize(nil)
            welcomeWindow.makeKeyAndOrderFront(nil)
        } else {
            openNew()
        }
    }

    func install(_ openDocumentWindow: @escaping (DocumentWindowRequest) -> Void) {
        opener = openDocumentWindow

        let queued = pending
        pending.removeAll()
        queued.forEach { opener?($0) }

        drainExternalOpens()
    }

    @discardableResult
    func openAsync(_ url: URL, beside owner: UUID? = nil) async -> Bool {
        await openDocuments([url], beside: owner)
    }

    /// Commands belong to the requested document even if another file opens
    /// through Finder first. Never repeat a utility on scene restoration.
    func openAtLaunch() async -> String? {
        guard let startup = launchRequest else { return nil }
        launchRequest = nil
        guard let url = startup.rf else { return startup.utility }
        let request = DocumentWindowRequest(url: url)
        if startup.utility != nil { launchUtility = (request.id, startup) }
        opening[request.id] = [RecordingInput(url)]
        let accepted = await prepare(request, url: url, companions: [])
        opening[request.id] = nil
        if !accepted {
            launchUtility = nil
            showWelcome { openWelcomeWindow?() }
        }
        launchReply?(accepted)
        launchReply = nil
        return nil
    }

    func takeLaunchUtility(for id: UUID) -> ViewerLaunchRequest? {
        guard launchUtility?.id == id else { return nil }
        defer { launchUtility = nil }
        return launchUtility?.request
    }

    /// All successful files in a tab-opening batch follow the same owner, even before its window mounts.
    @discardableResult
    func openDocuments(_ urls: [URL], beside owner: UUID? = nil, attaching companions: [URL] = []) async -> Bool {
        let batch = UUID()
        opening[batch] = (urls + companions).map(RecordingInput.init)
        defer { opening[batch] = nil }
        let useTabs = owner != nil || UserDefaults.standard.bool(forKey: NativeDocumentWindows.openInTabsKey)
        var anchor = owner ?? (useTabs ? NativeDocumentWindows.shared.activeID : nil)
        var accepted = true
        for (index, url) in urls.enumerated() {
            let request = DocumentWindowRequest(url: url, tabOwner: anchor)
            if await prepare(request, url: url, companions: index == 0 ? companions : []) {
                if useTabs { anchor = request.id }
            } else { accepted = false }
        }
        return accepted
    }

    private func prepare(_ request: DocumentWindowRequest, url: URL, companions: [URL]) async -> Bool {
        do {
            preparedDocuments[request.id] = try await loadDocumentAsync(url)
            mounting[request.id] = preparedDocuments[request.id]?.sourceInput
            latestUnattachedRequest = request.id
            let attachments = pendingCompanions + companions
            if !attachments.isEmpty { companionsByRequest[request.id] = attachments }
            pendingCompanions.removeAll()
            if let opener {
                opener(request)
            } else {
                pending.append(request)
            }
            return true
        } catch {
            showOpenError(error, url: url)
            return false
        }
    }

    func takePreparedDocument(for id: UUID) -> RFMappingData? {
        preparedDocuments.removeValue(forKey: id)
    }

    /// Finder opens can precede the welcome scene's installation of openWindow.
    func openExternal(_ urls: [URL], completion: @escaping (Bool) -> Void) {
        if launchReply == nil, let rf = launchRequest?.rf, urls.count == 1, urls[0].standardizedFileURL == rf {
            // AppKit forwards a bare command-line path as an open event, too.
            launchReply = completion
            return
        }
        guard !urls.isEmpty else {
            completion(true)
            return
        }
        pendingExternalOpens.append(PendingExternalOpen(urls: urls, completion: completion))
        drainExternalOpens()
    }

    private func drainExternalOpens() {
        guard opener != nil, !drainingExternalOpens, !pendingExternalOpens.isEmpty else { return }
        drainingExternalOpens = true
        Task { @MainActor in
            while !pendingExternalOpens.isEmpty {
                let request = pendingExternalOpens.removeFirst()
                request.completion(await processExternal(request.urls))
            }
            drainingExternalOpens = false
        }
    }

    private func processExternal(_ urls: [URL]) async -> Bool {
        let recordings = urls.filter(RFMappingFileTypes.isRFMappingURL)
        let companions = urls.filter { RFMappingFileTypes.companionKind($0) != nil }
        if recordings.isEmpty {
            guard !companions.isEmpty else { return false }
            if let id = latestUnattachedRequest {
                companionsByRequest[id, default: []].append(contentsOf: companions)
            } else if let store = activeStore(), store.hasData {
                return attach(companions, to: store)
            } else {
                pendingCompanions.append(contentsOf: companions)
                showWelcome { openWelcomeWindow?() }
            }
            return true
        }
        return await openDocuments(recordings, attaching: companions)
    }

    func documentReady(id: UUID, store: RFMappingStore) {
        guard store.hasData else { return }
        mounting[id] = nil
        if latestUnattachedRequest == id { latestUnattachedRequest = nil }
        if let companions = companionsByRequest.removeValue(forKey: id) { _ = attach(companions, to: store) }
    }

    func documentClosed(id: UUID) {
        if launchUtility?.id == id { launchUtility = nil }
        mounting[id] = nil
        companionsByRequest[id] = nil
        if latestUnattachedRequest == id { latestUnattachedRequest = nil }
    }

    private func attach(_ urls: [URL], to store: RFMappingStore) -> Bool {
        var succeeded = true
        for url in urls {
            switch RFMappingFileTypes.companionKind(url) {
            case .tuning:
                succeeded = store.setHDTuningURL(url) && succeeded
            case .probe:
                succeeded = store.setProbePositionsURL(url) && succeeded
            case nil: return false
            }
        }
        return succeeded
    }

    func showOpenError(_ error: Error, url: URL) {
        let alert = NSAlert()
        alert.alertStyle = .critical
        alert.messageText = "Could not open \(url.lastPathComponent)"
        alert.informativeText = error.localizedDescription
        alert.addButton(withTitle: "OK")
        alert.runModal()
    }

    private func loadDocumentAsync(_ url: URL) async throws -> RFMappingData {
        let accessing = url.startAccessingSecurityScopedResource()
        defer {
            if accessing { url.stopAccessingSecurityScopedResource() }
        }
        return try await RFMappingData.decodeOffMain(url: url)
    }
}
