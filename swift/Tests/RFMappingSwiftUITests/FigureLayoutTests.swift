import Foundation
import XCTest
@testable import RFMappingSwiftUI

@MainActor
final class FigureLayoutTests: XCTestCase {
    func testFrameDragSnapsToCellsAndResizeUsesNearestInspectorPreset() {
        let start = FigureFrame(4, 4, 2, 2)
        let size = CGSize(width: 600, height: 300)
        XCTAssertEqual(FigureGrid.draggedFrame(start, translation: CGSize(width: -175, height: -105),
                                               in: size, resizing: false), FigureFrame(2, 2, 2, 2))
        XCTAssertEqual(FigureGrid.draggedFrame(start, translation: CGSize(width: 187, height: 10),
                                               in: size, resizing: true), FigureFrame(2, 4, 4, 2))
        XCTAssertEqual(FigureGrid.draggedFrame(start, translation: CGSize(width: 520, height: 230),
                                               in: size, resizing: true), FigureFrame(0, 0, 6, 6))
    }

    func testMoveAndResizeKeepTheAnchorAndReflowNeighbours() throws {
        let original = [FigureFrame(0, 0, 2, 2), FigureFrame(2, 0, 2, 2), FigureFrame(4, 4, 2, 2)]
        let swapped = try FigureGrid.placing(original[1], at: 0, in: original)
        XCTAssertEqual(swapped, [original[1], original[0], original[2]])
        let six = (0..<6).map { FigureFrame($0 % 3 * 2, $0 / 3 * 2, 2, 2) }
        let resized = try FigureGrid.placing(FigureFrame(0, 0, 4, 4), at: 0, in: six)
        try FigureGrid.validate(resized)
        XCTAssertEqual(resized[2], six[2])
        XCTAssertEqual(resized[5], six[5])
        XCTAssertThrowsError(try FigureGrid.placing(FigureFrame(1, 1, 2, 2), at: 0, in: FigureGrid.automatic(9)))
    }

    func testPythonLayoutRoundTripsThroughWorkspacePreviewAndExport() throws {
        let original = try XCTUnwrap(Bundle.module.url(forResource: "figure-layout-v1", withExtension: "rfmlayout", subdirectory: "Fixtures"))
        let source = try makeSource()
        let live = RFMappingStore(initialData: source, loadDefault: false, discoverJSONChoices: false,
                                  discoverCompanions: false, unitQualityFilterEnabled: false)
        var initial = live.viewerSyncState
        initial.rfSubtractEnabled = false
        initial.selectedCell = nil
        let seed = FigureExportSeed(data: source, viewerSnapshot: initial, currentUnitID: 42,
                                    discoversMissingCompanions: false)
        let studio = FigureExportWorkspace(seed: seed)
        let fresh = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: fresh) }
        try studio.saveLayout(to: fresh)
        let freshObject = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: fresh)) as? [String: Any])
        let freshSettings = try XCTUnwrap(freshObject["snapshot"] as? [String: Any])
        XCTAssertEqual(freshSettings.count, 20)
        XCTAssertTrue(freshSettings["selected_cell"] is NSNull)
        XCTAssertTrue(freshSettings["rf_subtract_source_range"] is NSNull)
        try studio.loadLayout(from: fresh)
        try studio.loadLayout(from: original)
        XCTAssertEqual(studio.resolvedUnitIDs, [42])
        XCTAssertEqual(studio.format, .svg)
        XCTAssertFalse(studio.normalizePerUnit)
        XCTAssertEqual(studio.pages.map(\.name), ["RF and timeline", "Next page"])
        XCTAssertEqual(studio.pages[0].frames, [FigureFrame(4, 0, 2, 4), FigureFrame(0, 2, 4, 4)])
        let preview = try XCTUnwrap(studio.previewDescriptor)
        let exported = FigureExportRenderer().descriptors(configuration: studio.configuration, data: source, companions: studio.companions)
        XCTAssertEqual(preview.frames, exported[0].frames)
        XCTAssertEqual(preview.layoutGroups?.y, [AxisGroup(start: 2, end: 2), AxisGroup(start: 0, end: 1)])
        XCTAssertEqual(preview.viewerSnapshot.rfSubtractEnabled, true)
        XCTAssertEqual(preview.viewerSnapshot.palette, .inferno)

        let url = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: url) }
        try studio.saveLayout(to: url)
        func object(_ url: URL) throws -> NSDictionary {
            try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? NSDictionary)
        }
        XCTAssertEqual(try object(url), try object(original))

        let oldPages = studio.pages, oldSettings = studio.renderSettings
        var malformed = try XCTUnwrap(try object(url).mutableCopy() as? NSMutableDictionary)
        malformed["axes"] = ["x_positions": [99], "y_positions": [0], "time_bin_edges": [0, 1]]
        try JSONSerialization.data(withJSONObject: malformed).write(to: url)
        XCTAssertThrowsError(try studio.loadLayout(from: url))
        XCTAssertEqual(studio.pages, oldPages)
        XCTAssertEqual(studio.renderSettings, oldSettings)

        malformed = try XCTUnwrap(try object(original).mutableCopy() as? NSMutableDictionary)
        malformed["pages"] = [["name": "Bad", "plots": ["rf.polar", "hd.line"], "frames": [[0, 0, 6, 6], [1, 1, 1, 1]]]]
        try JSONSerialization.data(withJSONObject: malformed).write(to: url)
        XCTAssertThrowsError(try studio.loadLayout(from: url))
        XCTAssertEqual(studio.pages, oldPages)
    }

    private func makeSource() throws -> RFMappingData {
        let row = Array(repeating: Array(repeating: 2, count: 6), count: 4)
        let counts = Array(repeating: row, count: 3)
        let presentations = Array(repeating: Array(repeating: 5, count: 4), count: 3)
        let payload = currentRFSchemaPayload([
            "unitsSpikeCounts": [counts], "unitsSpikeCountsSize": [1, 3, 4, 6], "unitPool": [42],
            "xPositions": [-90, 0, 90, 180], "yPositions": [-30, 0, 30],
            "timeBinEdges": [-0.1, -0.05, 0, 0.05, 0.1, 0.15, 0.2],
            "stimulusPresentationCounts": presentations
        ], occupancyTimeSec: presentations, occupancyTimeSecSize: [3, 4])
        return try RFMappingData(data: JSONSerialization.data(withJSONObject: payload),
                                 url: FileManager.default.temporaryDirectory.appendingPathComponent("layout-test.rfmap"))
    }
}
