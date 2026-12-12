import Foundation
import XCTest
@testable import RFMappingSwiftUI

@MainActor
final class RecordingProtectionTests: XCTestCase {
    private func temporaryDirectory() throws -> URL {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        addTeardownBlock { try FileManager.default.removeItem(at: root) }
        return root
    }

    func testCSVProtectsOtherDocumentsProbesAndAliasesAfterReplacement() async throws {
        let root = try temporaryDirectory()
        let probe = root.appendingPathComponent("positions.csv")
        let contents = Data("unit_index,unit_id,x_um,y_um\n0,22,10,120\n".utf8)
        try contents.write(to: probe)
        let alias = root.appendingPathComponent("alias.csv")
        let hardLink = root.appendingPathComponent("copy.csv")
        try FileManager.default.createSymbolicLink(at: alias, withDestinationURL: probe)
        try FileManager.default.linkItem(at: probe, to: hardLink)
        let payload = currentRFSchemaPayload([
            "unitsSpikeCounts": [[[[1.0]]]], "unitsSpikeCountsSize": [1, 1, 1, 1],
            "unitPool": [22], "xPositions": [0.0], "yPositions": [0.0], "timeBinEdges": [0.0, 0.1],
        ], occupancyTimeSec: 0.1, occupancyTimeSecSize: [1, 1])
        let source = root.appendingPathComponent("map.rfmap")
        try JSONSerialization.data(withJSONObject: payload).write(to: source)
        let store = RFMappingStore(initialURL: source, loadDefault: false, discoverJSONChoices: false,
                                   discoverCompanions: false, preferences: UserDefaults(suiteName: UUID().uuidString)!)
        XCTAssertTrue(store.setProbePositionsURL(probe))
        let registry = DocumentSyncRegistry()
        let id = UUID()
        registry.register(store, id: id)
        let document = CSVMatrixDocument(text: "new output")
        try contents.write(to: probe, options: .atomic)
        for target in [source, probe, alias, hardLink] {
            do {
                try await document.write(to: target) { registry.recordingInputs }
                XCTFail("Overwrote \(target.lastPathComponent)")
            } catch { XCTAssertTrue(error.localizedDescription.contains("recording inputs")) }
        }
        XCTAssertEqual(try Data(contentsOf: probe), contents)
        XCTAssertEqual(try Data(contentsOf: hardLink), contents)
        registry.unregister(id: id)
        XCTAssertTrue(registry.recordingInputs.isEmpty)
    }

    func testCSVRechecksPendingOpensBeforePublishingAndRemovesStagingFile() async throws {
        let root = try temporaryDirectory()
        let url = root.appendingPathComponent("new.csv")
        try Data("old".utf8).write(to: url)
        let document = CSVMatrixDocument(text: "new")
        var checks = 0
        do {
            try await document.write(to: url) {
                checks += 1
                return checks == 1 ? [] : [RecordingInput(url)]
            }
            XCTFail("Overwrote an input opened while writing")
        } catch { XCTAssertTrue(error.localizedDescription.contains("recording inputs")) }
        XCTAssertEqual(try String(contentsOf: url, encoding: .utf8), "old")
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: root.path), ["new.csv"])
        try await document.write(to: url) { [] }
        XCTAssertEqual(try String(contentsOf: url, encoding: .utf8), "new")
    }

    func testHistoryImportsOnceDeduplicatesLimitsAndClearsAcrossLaunches() throws {
        let root = try temporaryDirectory()
        let database = root.appendingPathComponent("recent-files.sqlite3")
        let history = RecentDocumentHistory(database: database)
        let files = (1...25).map { root.appendingPathComponent("recording #\($0) ü.rfmap") }
        XCTAssertEqual(try history.update { [files[0], files[1]] }, [files[0], files[1]])
        for file in files { _ = try history.update(adding: file) }
        let reopened = RecentDocumentHistory(database: database)
        let urls = try reopened.update(adding: files[8])
        XCTAssertEqual(urls.count, 20)
        XCTAssertEqual(urls.prefix(2), [files[8], files[24]])
        XCTAssertEqual(Set(urls), Set(files.suffix(20)))
        XCTAssertEqual(try reopened.update(clear: true), [])
        XCTAssertEqual(try history.update { files }, [])
    }
}
