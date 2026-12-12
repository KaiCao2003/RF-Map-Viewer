import Observation
import XCTest
@testable import RFMappingSwiftUI

final class FileLabelWriterTests: XCTestCase {
    private func fixture(prefix: String = "") throws -> URL {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        addTeardownBlock { try FileManager.default.removeItem(at: folder) }
        let url = folder.appendingPathComponent("ProbeA.rfmap")
        let payload = currentRFSchemaPayload([
            "unitsSpikeCounts": [[[[3.0]]], [[[2.0]]]], "unitsSpikeCountsSize": [2, 1, 1, 1],
            "unitPool": [17, 42], "xPositions": [0.0], "yPositions": [0.0], "timeBinEdges": [0.0, 0.1],
        ], occupancyTimeSec: 0.1, occupancyTimeSecSize: [1, 1])
        let json = try JSONSerialization.data(withJSONObject: payload)
        let future = #""future":1.234567890123456789e+10,"third":{"rfmapFileLabels":["keep"]},"note":"[\"rfmapFileLabels\"]","#
        let text = Data((" \n{" + prefix + future).utf8) + json.dropFirst() + Data([10])
        try text.write(to: url)
        return url
    }

    func testOnlyTopLevelLabelBytesChangeAndEmptyArraySupersedesLegacy() throws {
        let url = try fixture()
        let original = try Data(contentsOf: url)
        XCTAssertEqual(RFFileLabels.normalized("  review \n α\nreview\n\nSecond \r\n"), ["review", "α", "Second"])
        for labels in [["a \"quote\" in brackets ]", "β"], ["next"], []] {
            let document = try RFMappingData(url: url)
            let source = try XCTUnwrap(document.sourceVersion)
            try source.saveLabels(indexed: false, previous: RFFileLabels.embedded(in: document), labels: labels)
            let updated = try RFMappingData(url: url)
            XCTAssertEqual(try RFFileLabels.embedded(in: updated), labels)
            XCTAssertEqual(RFFileLabels.labels(data: updated, geometry: nil, waveform: nil, legacy: ["old"]), ["Probe A"] + labels)
            XCTAssertFalse(source.unchanged)
        }
        let expected = original.prefix(3) + Data("\"rfmapFileLabels\":[],".utf8) + original.dropFirst(3)
        XCTAssertEqual(try Data(contentsOf: url), expected)
    }

    func testEscapedKeysAndInvalidOrRepeatedMetadata() throws {
        let escaped = try fixture(prefix: #""rfmapFile\u004cabels" : ["old"],"#)
        let data = try RFMappingData(url: escaped)
        try XCTUnwrap(data.sourceVersion).saveLabels(indexed: false, previous: ["old"], labels: ["new"])
        XCTAssertEqual(try RFFileLabels.embedded(in: RFMappingData(url: escaped)), ["new"])
        for prefix in [#""rfmapFileLabels":44,"#, #""rfmapFileLabels":["old"],"rfmapFile\u004cabels":["old"],"#] {
            let url = try fixture(prefix: prefix)
            let before = try Data(contentsOf: url)
            let source = try XCTUnwrap(RFMappingData(url: url).sourceVersion)
            XCTAssertThrowsError(try source.saveLabels(indexed: false, previous: ["old"], labels: ["new"]))
            XCTAssertEqual(try Data(contentsOf: url), before)
        }
    }

    func testReadOnlyStaleAndRestoredModificationDatesPreventWrites() throws {
        let url = try fixture()
        let attributes = try FileManager.default.attributesOfItem(atPath: url.path)
        let modified = try XCTUnwrap(attributes[.modificationDate] as? Date)
        let snapshot = try XCTUnwrap(RFMappingData(url: url).sourceVersion)
        let handle = try FileHandle(forWritingTo: url)
        try handle.write(contentsOf: Data([9]))
        try handle.close()
        try FileManager.default.setAttributes([.modificationDate: modified], ofItemAtPath: url.path)
        XCTAssertThrowsError(try snapshot.saveLabels(indexed: false, previous: nil, labels: ["bad"]))
        let original = try Data(contentsOf: url)
        try FileManager.default.setAttributes([.posixPermissions: 0o444], ofItemAtPath: url.path)
        let readOnly = try XCTUnwrap(RFMappingData(url: url).sourceVersion)
        XCTAssertThrowsError(try readOnly.saveLabels(indexed: false, previous: nil, labels: ["bad"]))
        XCTAssertEqual(try Data(contentsOf: url), original)
        let names = try FileManager.default.contentsOfDirectory(atPath: url.deletingLastPathComponent().path)
        XCTAssertEqual(names, [url.lastPathComponent])
    }

    func testTwoWritersWithOneSnapshotCanOnlyPublishOnce() async throws {
        let url = try fixture()
        let source = try XCTUnwrap(RFMappingData(url: url).sourceVersion)
        let successes = await withTaskGroup(of: String?.self) { group in
            for value in ["one", "two"] {
                group.addTask {
                    do { try source.saveLabels(indexed: false, previous: nil, labels: [value]); return value }
                    catch { return nil }
                }
            }
            var completed: [String] = []
            for await value in group { if let value { completed.append(value) } }
            return completed
        }
        XCTAssertEqual(successes.count, 1)
        XCTAssertEqual(try RFFileLabels.embedded(in: RFMappingData(url: url)), successes)
    }

    @MainActor
    func testLabelSaveDuringReloadRechecksTheInstalledDocument() async throws {
        let url = try fixture()
        let viewer = RFMappingStore(initialData: try RFMappingData(url: url), loadDefault: false,
                                    discoverJSONChoices: false, discoverCompanions: false,
                                    unitQualityFilterEnabled: false, preferences: UserDefaults(suiteName: UUID().uuidString)!)
        viewer.selectUnitID(42)
        let draft = try FileLabelDraft(store: viewer)
        withObservationTracking {
            _ = viewer.data
        } onChange: {
            MainActor.assumeIsolated {
                XCTAssertTrue(viewer.isReloading)
                do {
                    try draft.source.saveLabels(indexed: false, previous: draft.previous, labels: ["review"])
                    viewer.refreshFileLabels()
                } catch { XCTFail(error.localizedDescription) }
            }
        }
        await viewer.reloadDocument()
        for _ in 0..<150 {
            if viewer.data?.metadata["rfmapFileLabels"] != nil && !viewer.isReloading { break }
            try await Task.sleep(for: .milliseconds(10))
        }
        XCTAssertEqual(try RFFileLabels.embedded(in: XCTUnwrap(viewer.data)), ["review"])
        XCTAssertEqual(viewer.selectedUnitID, 42)
        XCTAssertFalse(viewer.isLoadingData)
        XCTAssertNil(viewer.errorMessage)
    }

    @MainActor
    func testSavingThroughSymlinkReloadsEveryMatchingDocumentWithItsOwnSelection() async throws {
        let url = try fixture()
        let symlink = url.deletingLastPathComponent().appendingPathComponent("alias.json")
        try FileManager.default.createSymbolicLink(at: symlink, withDestinationURL: url)
        let registry = DocumentSyncRegistry()
        let stores = try [url, symlink].map { file in
            let store = RFMappingStore(initialData: try RFMappingData(url: file), loadDefault: false,
                                       discoverJSONChoices: false, discoverCompanions: false, unitQualityFilterEnabled: false,
                                       preferences: UserDefaults(suiteName: UUID().uuidString)!)
            registry.register(store, id: UUID())
            return store
        }
        stores[1].selectUnitID(42)
        stores[1].legacyFileLabels = ["legacy"]
        let draft = try FileLabelDraft(store: stores[1])
        XCTAssertEqual(draft.saved, ["legacy"])
        XCTAssertNil(draft.previous)
        try draft.source.saveLabels(indexed: draft.indexed, previous: draft.previous, labels: draft.saved)
        registry.reloadFileLabels(for: draft.source.url)
        for _ in 0..<150 {
            if stores.allSatisfy({ $0.data?.metadata["rfmapFileLabels"] != nil && !$0.isReloading }) { break }
            try await Task.sleep(for: .milliseconds(10))
        }
        for store in stores {
            XCTAssertEqual(try RFFileLabels.embedded(in: XCTUnwrap(store.data)), ["legacy"])
        }
        XCTAssertEqual(stores.map(\.selectedUnitID), [17, 42])
        XCTAssertEqual(try FileManager.default.destinationOfSymbolicLink(atPath: symlink.path), url.path)
    }
}
