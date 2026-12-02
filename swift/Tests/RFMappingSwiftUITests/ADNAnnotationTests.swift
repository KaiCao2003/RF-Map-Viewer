import CoreGraphics
import Foundation
import XCTest
@testable import RFMappingSwiftUI

@MainActor
final class CompanionLoadingTests: XCTestCase {
    func testPreparedDocumentPublishesRFBeforeDeferredCompanions() async throws {
        let store = try companionStore(deferCompanionLoading: true)
        defer { store.cancelPendingLoads() }
        XCTAssertEqual(store.data?.unitPool, [7])
        XCTAssertNil(store.hdTuning)
        XCTAssertNil(store.probeGeometry)
        let deadline = ContinuousClock.now.advanced(by: .seconds(3))
        while (store.hdTuning == nil || store.isLoadingData), ContinuousClock.now < deadline {
            try await Task.sleep(for: .milliseconds(10))
        }
        XCTAssertEqual(store.hdTuning?.unitIDs, [7, 99])
        XCTAssertEqual(store.probeGeometry?.units.map(\.unitID), [7])
        XCTAssertFalse(store.isLoadingData)
        XCTAssertNil(store.loadingStage)
    }

    private func companionStore(deferCompanionLoading: Bool = false) throws -> RFMappingStore {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        let dataRoot = root.appendingPathComponent("261006_1/data")
        let rfDirectory = dataRoot.appendingPathComponent("rfmapping/ProbeA")
        try FileManager.default.createDirectory(at: rfDirectory, withIntermediateDirectories: true)
        addTeardownBlock { try FileManager.default.removeItem(at: root) }
        let rfURL = rfDirectory.appendingPathComponent("regular.rfmap")
        let rf = currentRFSchemaPayload([
            "unitsSpikeCounts": [[[[2.0, 3.0]]]],
            "unitsSpikeCountsSize": [1, 1, 1, 2], "unitPool": [7],
            "xPositions": [0.0], "yPositions": [0.0], "timeBinEdges": [0.0, 0.1, 0.2],
        ], occupancyTimeSec: [0.2], occupancyTimeSecSize: [1, 1])
        try JSONSerialization.data(withJSONObject: rf).write(to: rfURL)
        let positionsURL = dataRoot.appendingPathComponent("spike_position/ProbeA/positions.probe")
        try FileManager.default.createDirectory(at: positionsURL.deletingLastPathComponent(), withIntermediateDirectories: true)
        try "unit_index,unit_id,x_um,y_um\n0,7,0,100\n1,99,20,120\n"
            .write(to: positionsURL, atomically: true, encoding: .utf8)
        let tuningURL = dataRoot.appendingPathComponent("tuning_curves/ProbeA/tuning_curves.tc")
        try FileManager.default.createDirectory(at: tuningURL.deletingLastPathComponent(), withIntermediateDirectories: true)
        var hd = strictHDTuningPayload(unitIDs: [7, 99], zeroOccupancyBin: nil)
        var unitData = try XCTUnwrap(hd["unit_data"] as? [String: [Any]])
        unitData["hd_class"] = [1, 3]
        hd["unit_data"] = unitData
        try JSONSerialization.data(withJSONObject: hd).write(to: tuningURL)
        let suite = "ADNAnnotationCompanionTests.\(UUID().uuidString)"
        let preferences = try XCTUnwrap(UserDefaults(suiteName: suite))
        addTeardownBlock { preferences.removePersistentDomain(forName: suite) }
        return RFMappingStore(
            initialData: try RFMappingData(url: rfURL), loadDefault: false,
            discoverJSONChoices: false, discoverCompanions: deferCompanionLoading,
            deferCompanionLoading: deferCompanionLoading,
            unitQualityFilterEnabled: false, preferences: preferences
        )
    }
}
