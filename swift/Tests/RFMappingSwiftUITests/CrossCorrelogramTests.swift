import AppKit
import XCTest
@testable import RFMappingSwiftUI

final class CrossCorrelogramTests: XCTestCase {
    private func fixture(probe: String = "B") throws -> CCGSource {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        let session = root.appendingPathComponent("m20/260922/260922_1", isDirectory: true)
        let sorting = session.appendingPathComponent("kilosort/Probe\(probe)/kilosort_1")
        let data = session.appendingPathComponent("data/probe\(probe)")
        try FileManager.default.createDirectory(at: sorting, withIntermediateDirectories: true)
        addTeardownBlock { try FileManager.default.removeItem(at: root) }
        try FileManager.default.createDirectory(at: data, withIntermediateDirectories: true)
        let ids: [Int32] = (0..<4).flatMap { _ in [368, 302, 11] }
        let times: [Double] = [0.1, 0.2, 0.3, 0.4].flatMap { [$0, $0 + 0.005, $0 + 0.009] }
        try npy(dtype: "<i4", shape: [ids.count, 1], bytes: ids.withUnsafeBytes { Data($0) })
            .write(to: sorting.appendingPathComponent("spike_clusters.npy"))
        try npy(dtype: "<f8", shape: [times.count, 1], bytes: times.withUnsafeBytes { Data($0) })
            .write(to: data.appendingPathComponent("adc_spike_time.npy"))
        return CCGSource(session: session, probe: probe)
    }

    func testOrderedPairsPreserveReferenceUnitAndADCSeconds() throws {
        let source = try fixture()
        XCTAssertEqual(try source.availableUnits(), [11, 302, 368])
        XCTAssertThrowsError(try CCGSource(session: source.session, probe: "A").availableUnits())
        let result = try source.compute(units: [368, 302, 11], binMS: 1, windowMS: 20)
        XCTAssertEqual(result.pairs.map(\.reference), [368, 368, 302])
        XCTAssertEqual(result.pairs.map(\.target), [302, 11, 11])
        for (pair, lag) in zip(result.pairs, [5, 9, 4]) {
            XCTAssertEqual(pair.rates.max(), 1000)
            XCTAssertEqual(pair.rates.firstIndex(of: 1000), pair.rates.count / 2 + lag)
        }
        let reverse = try source.compute(units: [302, 368], binMS: 1, windowMS: 20)
        let rates = try XCTUnwrap(reverse.pairs.first?.rates)
        XCTAssertEqual(rates.firstIndex(of: 1000), rates.count / 2 - 5)
    }

    func testInvalidSelectionAndMismatchedTimestampsFail() throws {
        let source = try fixture(probe: "A")
        for ids in [[11], [302, 302], [368, 302, 11, 0], [11, 0]] {
            XCTAssertThrowsError(try source.compute(units: ids, binMS: 1, windowMS: 50))
        }
        for invalid in [0, -1, .nan, Double.infinity] {
            XCTAssertThrowsError(try source.compute(units: [368, 302], binMS: invalid, windowMS: 50))
            XCTAssertThrowsError(try source.compute(units: [368, 302], binMS: 1, windowMS: invalid))
        }
        try npy(dtype: "<f4", shape: [1], bytes: Data(count: 4))
            .write(to: source.session.appendingPathComponent("data/probeA/adc_spike_time.npy"))
        XCTAssertThrowsError(try source.compute(units: [368, 302], binMS: 1, windowMS: 50))
    }

    @MainActor
    func testModelPreselectsRFUnitAndRetiresStaleExports() async throws {
        let source = try fixture()
        let url = source.session.appendingPathComponent("regular_ProbeB.rfmap")
        let payload = currentRFSchemaPayload([
            "unitsSpikeCounts": [[[[1.0]]]], "unitsSpikeCountsSize": [1, 1, 1, 1],
            "unitPool": [368], "xPositions": [0.0], "yPositions": [0.0], "timeBinEdges": [0.0, 0.1],
        ], occupancyTimeSec: 0.1, occupancyTimeSecSize: [1, 1])
        try JSONSerialization.data(withJSONObject: payload).write(to: url)
        let store = RFMappingStore(initialData: try RFMappingData(url: url), loadDefault: false, discoverJSONChoices: false,
                                   discoverCompanions: false, unitQualityFilterEnabled: false,
                                   preferences: UserDefaults(suiteName: UUID().uuidString)!)
        let model = CrossCorrelogramModel(store: store)
        XCTAssertEqual(model.session, source.session)
        XCTAssertEqual(model.probe, "B")
        await model.run()
        XCTAssertEqual(model.selection, [368, 11, nil])
        model.selection[2] = 302
        model.reload(plot: true)
        await model.run()
        let result = try XCTUnwrap(model.plot)
        XCTAssertEqual(result.pairs.count, 3)
        let png = try CorrelogramFigure(cross: result).export(.png)
        let bitmap = try XCTUnwrap(NSBitmapImageRep(data: png))
        XCTAssertEqual(bitmap.pixelsWide, 1600)
        XCTAssertEqual(bitmap.pixelsHigh, 1920)
        XCTAssertEqual(bitmap.colorAt(x: 0, y: 0)?.alphaComponent, 1)
        model.selection[2] = 368
        XCTAssertNil(model.plot)
        model.reload(plot: true)
        await model.run()
        XCTAssertNotNil(model.error)
        XCTAssertFalse(model.busy)
        model.selection[2] = nil
        model.reload(plot: true)
        await model.run()
        XCTAssertEqual(model.plot?.pairs.count, 1)
        XCTAssertNil(model.error)
        model.binMS = "0.5"
        XCTAssertNil(model.plot)
    }
}
