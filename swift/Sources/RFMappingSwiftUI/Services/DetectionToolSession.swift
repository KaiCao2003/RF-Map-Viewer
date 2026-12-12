import AppKit

struct RFDetectionPreview: Codable, Equatable {
    struct Cell: Codable, Equatable {
        let y: Int
        let x: Int
        let overlap: Bool
        let center: Bool
    }

    let revision: UUID
    let unitID: Int?
    let rangeSeconds: [Double]
    let cells: [Cell]
}

/// Each editor exchanges only selection and display coordinates with its own
/// document. The packaged analysis code retains ownership of results and Save As.
@MainActor
final class DetectionToolSession {
    private struct Selection: Codable, Equatable {
        let unitID: Int?
        let startMS: Double
        let endMS: Double
        let subtraction: Bool
        var revision = UUID()

        func matches(_ other: Self) -> Bool {
            unitID == other.unitID && startMS == other.startMS && endMS == other.endMS && subtraction == other.subtraction
        }
    }

    private var directory: URL?
    private var watcher: DispatchSourceFileSystemObject?
    private var selection: Selection?
    private weak var store: RFMappingStore?
    private weak var document: RFMappingData?
    private var process: Process?

    // A second menu invocation should bring back this document's editor with
    // its unsaved methods and results intact.
    func activateIfOpen() -> Bool {
        guard let process, process.isRunning, let document, document === store?.data else { return false }
        NSRunningApplication(processIdentifier: process.processIdentifier)?.activate()
        return true
    }

    func didLaunch(_ process: Process, for directory: URL) {
        if directory.path == self.directory?.path { self.process = process }
    }

    func start(for store: RFMappingStore) throws -> URL {
        close()
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent("RFDetection-" + UUID().uuidString)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: false,
                                               attributes: [.posixPermissions: 0o700])
        self.directory = directory
        self.store = store
        document = store.data
        do {
            try writeSelection()
            let descriptor = Darwin.open(directory.path, O_EVTONLY)
            guard descriptor >= 0 else { throw POSIXError(.EIO) }
            let watcher = DispatchSource.makeFileSystemObjectSource(fileDescriptor: descriptor, eventMask: .write, queue: .main)
            watcher.setEventHandler { [weak self] in self?.readPreview() }
            watcher.setCancelHandler { Darwin.close(descriptor) }
            self.watcher = watcher
            watcher.resume()
            return directory
        } catch {
            close()
            throw error
        }
    }

    func selectionChanged() {
        guard directory != nil else { return }
        guard document === store?.data else { close(); return }
        do { try writeSelection() }
        catch { store?.errorMessage = error.localizedDescription; close() }
    }

    private func writeSelection() throws {
        guard let directory, let store else { return }
        let (start, end) = store.plotTimeBoundsMS()
        let next = Selection(unitID: store.hasSelectedUnit ? store.selectedUnitID : nil,
                             startMS: start, endMS: end, subtraction: store.rfSubtractEnabled)
        if selection?.matches(next) == true { return }
        try JSONEncoder().encode(next).write(to: directory.appendingPathComponent("selection.json"), options: .atomic)
        selection = next
        store.detectedRFPreview = nil
    }

    private func readPreview() {
        guard let directory, let store, let data = store.data, data === document,
              let bytes = try? Data(contentsOf: directory.appendingPathComponent("preview.json")),
              let preview = try? JSONDecoder().decode(RFDetectionPreview.self, from: bytes),
              let selection, selection.revision == preview.revision else { return }
        guard let unit = preview.unitID else { store.detectedRFPreview = nil; return }
        guard unit == selection.unitID, store.hasSelectedUnit, unit == store.selectedUnitID,
              !selection.subtraction, !store.rfSubtractEnabled, preview.rangeSeconds.count == 2,
              abs(1000 * preview.rangeSeconds[0] - selection.startMS) < 1e-6,
              abs(1000 * preview.rangeSeconds[1] - selection.endMS) < 1e-6,
              preview.cells.allSatisfy({ (0..<data.nY).contains($0.y) && (0..<data.nX).contains($0.x) }) else { return }
        store.detectedRFPreview = preview
        store.selectedTab = .rf
    }

    func close(ifCurrent expected: URL? = nil) {
        if let expected, expected.path != directory?.path { return }
        watcher?.cancel()
        watcher = nil
        if let directory { try? FileManager.default.removeItem(at: directory) }
        directory = nil
        selection = nil
        process = nil
        store?.detectedRFPreview = nil
        store = nil
        document = nil
    }
}
