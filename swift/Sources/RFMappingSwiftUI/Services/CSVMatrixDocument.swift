import AppKit
import UniformTypeIdentifiers

/// Keep the identity observed at load time as well as the path. A recording
/// may have been renamed, replaced, or reached through a hard link since then.
struct RecordingInput: Hashable, Sendable {
    private struct FileID: Hashable, Sendable {
        let device: UInt64
        let inode: UInt64

        init?(_ url: URL) {
            guard let attributes = try? FileManager.default.attributesOfItem(atPath: url.path),
                  let device = attributes[.systemNumber] as? NSNumber,
                  let inode = attributes[.systemFileNumber] as? NSNumber else { return nil }
            self.device = device.uint64Value
            self.inode = inode.uint64Value
        }
    }

    private let path: String
    private let fileID: FileID?

    init(_ url: URL) {
        let resolved = url.standardizedFileURL.resolvingSymlinksInPath()
        path = resolved.path
        fileID = FileID(resolved)
    }

    func matches(_ other: RecordingInput) -> Bool {
        path == other.path || (fileID != nil && fileID == other.fileID)
    }
}

struct CSVMatrixDocument {
    let text: String

    @MainActor
    func write(to destination: URL, protecting inputs: () -> [RecordingInput]) async throws {
        try await RecordingExport.write(Data(text.utf8), to: destination, protecting: inputs)
    }
}

@MainActor
enum RecordingExport {
    static var openInputs: [RecordingInput] {
        DocumentSyncRegistry.shared.recordingInputs + WindowRouter.shared.pendingRecordingInputs
            + CorrelogramWindows.shared.recordingInputs
    }

    /// Stage beside the destination so the final rename is atomic on the
    /// destination volume. Recheck inputs that opened while staging.
    static func write(_ bytes: Data, to destination: URL, protecting inputs: () -> [RecordingInput]) async throws {
        func checkDestination() throws {
            let target = RecordingInput(destination)
            guard !inputs().contains(where: target.matches) else {
                throw RFMappingError.invalidData("Choose an export destination different from the loaded recording inputs.")
            }
        }
        try checkDestination()
        let stage = destination.deletingLastPathComponent().appendingPathComponent(".rf-export-" + UUID().uuidString)
        try await Task.detached(priority: .userInitiated) {
            try bytes.write(to: stage, options: .withoutOverwriting)
        }.value
        defer { try? FileManager.default.removeItem(at: stage) }
        try Task.checkCancellation()
        try checkDestination()
        guard Darwin.rename(stage.path, destination.path) == 0 else {
            throw POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO)
        }
    }
}

extension RFMappingStore {
    @MainActor
    func prepareExport() {
        guard let data, hasSelectedUnit, canExport else { return }
        let document = CSVMatrixDocument(text: exportCSV())
        let originalInputs = recordingInputs
        let panel = NSSavePanel()
        panel.allowedContentTypes = [.commaSeparatedText]
        panel.title = "Export Displayed Data CSV"
        panel.nameFieldStringValue = "unit_\(String(format: "%03d", unitIndex))_cluster_\(data.clusterID(for: unitIndex))_\(valueMode.filenameSlug)_displayed.csv"
        panel.begin { [weak self] response in
            guard response == .OK, let url = panel.url, let self else { return }
            Task { @MainActor in
                let accessing = url.startAccessingSecurityScopedResource()
                defer { if accessing { url.stopAccessingSecurityScopedResource() } }
                do {
                    try await document.write(to: url) {
                        originalInputs + RecordingExport.openInputs
                    }
                } catch { self.errorMessage = error.localizedDescription }
            }
        }
    }
}
