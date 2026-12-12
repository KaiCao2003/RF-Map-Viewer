import XCTest
@testable import RFMappingSwiftUI

@MainActor
final class DetectionToolSessionTests: XCTestCase {
    func testPreviewIsScopedToTheActiveSelectionAndDocument() async throws {
        var payload = currentRFSchemaPayload([
            "unitsSpikeCounts": [[[[9.0, 1.0]]], [[[2.0, 3.0]]]],
            "unitsSpikeCountsSize": [2, 1, 1, 2], "unitPool": [13, 72],
            "xPositions": [0], "yPositions": [0], "timeBinEdges": [0, 0.05, 0.15]
        ], occupancyTimeSec: [[1.0]], occupancyTimeSecSize: [1, 1])
        payload["stimulusPresentationCounts"] = [[1]]
        let data = try RFMappingData(data: JSONSerialization.data(withJSONObject: payload),
                                     url: URL(fileURLWithPath: "/tmp/synthetic-detection.rfmap"))
        let store = RFMappingStore(initialData: data, loadDefault: false, discoverJSONChoices: false,
                                   discoverCompanions: false, unitQualityFilterEnabled: false,
                                   preferences: UserDefaults(suiteName: UUID().uuidString)!)
        let session = DetectionToolSession()
        let directory = try session.start(for: store)
        defer { session.close() }
        let input = try Data(contentsOf: directory.appendingPathComponent("selection.json"))
        let selection = try XCTUnwrap(JSONSerialization.jsonObject(with: input) as? [String: Any])
        let revision = try XCTUnwrap((selection["revision"] as? String).flatMap(UUID.init))
        let preview = RFDetectionPreview(revision: revision, unitID: store.selectedUnitID, rangeSeconds: [0, 0.15],
                                         cells: [.init(y: 0, x: 0, overlap: true, center: true)])
        let output = directory.appendingPathComponent("preview.json")
        try JSONEncoder().encode(preview).write(to: output, options: .atomic)
        for _ in 0..<100 where store.detectedRFPreview == nil { try await Task.sleep(nanoseconds: 5_000_000) }
        XCTAssertEqual(store.detectedRFPreview, preview)
        store.selectUnitID(72)
        session.selectionChanged()
        XCTAssertNil(store.detectedRFPreview)
        try JSONEncoder().encode(preview).write(to: output, options: .atomic)
        try await Task.sleep(nanoseconds: 30_000_000)
        XCTAssertNil(store.detectedRFPreview)
        store.setPairedUnitIDs([13, 72, 99])
        store.selectUnitID(99)
        XCTAssertEqual(store.selectedUnitID, 99)
        XCTAssertFalse(store.hasSelectedUnit)
        session.selectionChanged()
        let unavailable = try Data(contentsOf: directory.appendingPathComponent("selection.json"))
        let missing = try XCTUnwrap(JSONSerialization.jsonObject(with: unavailable) as? [String: Any])
        XCTAssertNil(missing["unitID"])
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/bin/sleep")
        process.arguments = ["10"]
        try process.run()
        defer { if process.isRunning { process.terminate() } }
        session.didLaunch(process, for: directory)
        XCTAssertTrue(session.activateIfOpen())
        let newer = try session.start(for: store)
        session.didLaunch(process, for: directory)
        session.close(ifCurrent: directory)
        XCTAssertFalse(session.activateIfOpen())
        XCTAssertTrue(FileManager.default.fileExists(atPath: newer.path))
        session.close()
        XCTAssertFalse(FileManager.default.fileExists(atPath: directory.path))
        XCTAssertFalse(FileManager.default.fileExists(atPath: newer.path))
    }
}
