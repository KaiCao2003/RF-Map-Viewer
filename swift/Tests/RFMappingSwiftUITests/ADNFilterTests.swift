import Foundation
import XCTest
@testable import RFMappingSwiftUI

@MainActor
final class ADNFilterTests: XCTestCase {
    private func makeStore(session: URL? = nil, probe: String = "ProbeA") throws -> RFMappingStore {
        let session = session ?? FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString)
            .appendingPathComponent("261006_3")
        let directory = session.appendingPathComponent("data/rfmapping/\(probe)")
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let url = directory.appendingPathComponent("regular.rfmap")
        let payload = currentRFSchemaPayload([
            "unitsSpikeCounts": [
                [[[2.0, 2.0], [0.0, 0.0]]],
                [[[3.0, 3.0], [4.0, 4.0]]],
            ],
            "unitsSpikeCountsSize": [2, 1, 2, 2],
            "unitPool": [8, 7],
            "xPositions": [-1.0, 1.0],
            "yPositions": [0.0],
            "timeBinEdges": [0.0, 0.1, 0.2],
        ], occupancyTimeSec: [0.2, 0.2], occupancyTimeSecSize: [1, 2])
        try JSONSerialization.data(withJSONObject: payload).write(to: url)
        let suite = "ADNFilterTests.\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suite)!
        addTeardownBlock {
            preferences.removePersistentDomain(forName: suite)
            try? FileManager.default.removeItem(at: session.deletingLastPathComponent())
        }
        return RFMappingStore(
            initialData: try RFMappingData(url: url),
            loadDefault: false,
            discoverJSONChoices: false,
            discoverCompanions: false,
            unitQualityFilterEnabled: false,
            preferences: preferences,
            roiPreferenceURL: session.deletingLastPathComponent().appendingPathComponent("roi-name.json")
        )
    }

    func testROIEditorLoadsCompleteProbeAndKeepsPositionedBoundaryUnits() async throws {
        let store = try makeStore()
        let url = try XCTUnwrap(store.adnSelectionURL)
        let file = url.deletingLastPathComponent().appendingPathComponent("units.probe")
        let csv = "unit_index,unit_id,x_um,y_um\n0,7,0,0\n1,8,10,10\n2,44,20,20\n3,55,nan,nan\n"
        try Data(csv.utf8).write(to: file)
        XCTAssertTrue(store.setProbePositionsURL(file))
        XCTAssertEqual(store.probeGeometry?.units.map(\.unitID), [7, 8])
        let loaded = try await ROIEditorModel.load(for: store)
        let editor = try XCTUnwrap(loaded)
        XCTAssertEqual(editor.visible.map(\.unitID), [7, 8, 44])
        editor.include([.zero, CGPoint(x: 20, y: 0), CGPoint(x: 20, y: 20), CGPoint(x: 0, y: 20)])
        XCTAssertEqual(editor.selected, [7, 8, 44])
        XCTAssertTrue(editor.dirty)
        editor.toggle(8)
        try editor.save()
        XCTAssertFalse(editor.dirty)
        XCTAssertEqual(store.adnUnitIDs, [7, 44])
        editor.clear()
        XCTAssertTrue(editor.selected.isEmpty)
        editor.undo()
        XCTAssertEqual(editor.selected, [7, 44])
        XCTAssertEqual(editor.contours.count, 1)
        store.setOnlyADN(true)
        XCTAssertEqual(store.localVisibleUnitIDs, [7])
        try editor.changeName("Visual")
        XCTAssertEqual(store.roiName, "Visual")
        XCTAssertTrue(editor.selected.isEmpty)
        XCTAssertFalse(editor.canUndo)
        XCTAssertEqual(ADNSelection.rememberedName(at: store.roiPreferenceURL), "Visual")
        XCTAssertThrowsError(try editor.changeName("../outside"))
        XCTAssertEqual(try ADNSelection.load(from: url, probeName: "ProbeA"), [7, 44])
    }

    func testROIEditorClassFilterZoomAndMergedUndo() throws {
        let store = try makeStore()
        let url = try XCTUnwrap(store.adnSelectionURL)
        let units = [7, 8, 12].map { ProbeUnitPosition(unitID: $0, xMicrometers: Double($0), yMicrometers: 50) }
        let geometry = ProbeGeometry(probeName: "ProbeA", positionsURL: url, channelsURL: nil, channels: [], units: units)
        let editor = ROIEditorModel(geometry: geometry, classes: [7: 3, 8: 0], name: "ROI",
                                    url: url, selected: [], store: store)
        editor.hiddenClasses = [0, -1]
        editor.toggle(8)
        XCTAssertTrue(editor.selected.isEmpty)
        let vertices = [CGPoint(x: 2, y: 10), CGPoint(x: 14, y: 10), CGPoint(x: 8, y: 80)]
        for depth in [1.0, 2.0, 8.0] {
            let transform = ProbeDisplayTransform(annotation: geometry, size: CGSize(width: 600, height: 460 * depth))
            editor.include(vertices.map { transform.position(at: transform.point(x: $0.x, y: $0.y)) })
            XCTAssertEqual(editor.selected, [7])
        }
        try ADNSelection.save([12], probeName: "ProbeA", to: url)
        try editor.save()
        XCTAssertFalse(editor.canUndo)
        XCTAssertEqual(editor.selected, [7, 12])
        XCTAssertEqual(store.adnUnitIDs, [7, 12])
    }

    func testExternalROISelectionRefreshesFilterOnReturnAndReload() async throws {
        let store = try makeStore()
        let source = try XCTUnwrap(store.data?.url)
        let data = try XCTUnwrap(ADNSelection.dataDirectory(forRFURL: source))
        let preference = data.deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("roi-name.json")
        func externalSave(_ name: String, ids: Set<Int>) throws {
            try JSONEncoder().encode(name).write(to: preference, options: .atomic)
            try ADNSelection.save(ids, probeName: "ProbeA", to: XCTUnwrap(ADNSelection.selectionURL(forRFURL: source, name: name)))
        }
        try externalSave("VPM left", ids: [7])
        store.refreshROI()
        store.setOnlyADN(true)
        XCTAssertEqual(store.adnSelectionURL?.lastPathComponent, "VPM left_unit.npy")
        XCTAssertEqual(store.localVisibleUnitIDs, [7])
        try externalSave("AV", ids: [8])
        store.refreshROI(restorePreference: false)
        XCTAssertEqual(store.roiName, "VPM left")
        XCTAssertEqual(store.localVisibleUnitIDs, [7])
        await store.reloadDocument()
        XCTAssertEqual(store.roiName, "AV")
        XCTAssertEqual(store.localVisibleUnitIDs, [8])
        XCTAssertTrue(store.loadJSON(source))
        XCTAssertEqual(store.roiName, "AV")
    }

    func testADNIntersectsQualityAndFreezesExportSelection() throws {
        let store = try makeStore()
        try store.saveADNSelection([8, 7, 99])
        store.setOnlyADN(true)
        XCTAssertEqual(store.localVisibleUnitIDs, [8, 7])
        store.setRFUnitQualityFilterEnabled(true)
        XCTAssertEqual(store.localVisibleUnitIDs, [7])
        XCTAssertEqual(store.navigationUnitIDs, [7])
        XCTAssertEqual(store.selectedUnitID, 7)
        XCTAssertEqual(store.adnUnitIDs, [8, 7, 99])

        let registry = FigureExportWindowRegistry()
        let request = try XCTUnwrap(registry.prepare(from: store))
        let seed = try XCTUnwrap(registry.seed(for: request))
        XCTAssertEqual(seed.unitPool, [7])
        XCTAssertEqual(seed.unitQualityFilter?.visibleUnitIDs, [7])
        XCTAssertEqual(seed.unitQualityFilter?.excludedUnitIDs, [8])
        XCTAssertEqual(seed.adnFilter, ADNFilterSnapshot(enabled: true, probe: "ProbeA", unitIDs: [7, 8, 99], roiName: "ROI"))
        let workspace = FigureExportWorkspace(seed: seed)
        XCTAssertEqual(workspace.configuration.adnFilter, seed.adnFilter)
        try store.saveADNSelection([8])
        XCTAssertEqual(seed.unitPool, [7])
        XCTAssertEqual(seed.adnFilter?.unitIDs, [7, 8, 99])
        XCTAssertTrue(store.localVisibleUnitIDs.isEmpty)
        XCTAssertNil(registry.prepare(from: store))
    }

    func testMissingSelectionIsEmptyAndSourceChangeResetsADN() throws {
        let store = try makeStore()
        store.setOnlyADN(true)
        XCTAssertTrue(store.onlyADN)
        XCTAssertTrue(store.navigationUnitIDs.isEmpty)
        XCTAssertNil(store.selectedUnitID)
        XCTAssertEqual(store.unitUnavailableReason, .noADNVisibleUnits)
        let replacement = try makeStore()
        XCTAssertTrue(store.loadJSON(try XCTUnwrap(replacement.data?.url)))
        XCTAssertFalse(store.onlyADN)
        XCTAssertTrue(store.adnUnitIDs.isEmpty)
        XCTAssertEqual(store.navigationUnitIDs, [8, 7])
    }

    func testROIHelperReceivesActiveProbeWhenManuallyAttached() throws {
        let store = try makeStore()
        let directory = try XCTUnwrap(store.adnSelectionURL).deletingLastPathComponent().appendingPathComponent("manual")
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let positions = directory.appendingPathComponent("positions.probe")
        try "unit_index,unit_id,x_um,y_um\n0,8,300,300\n1,7,7.5,120\n".write(to: positions, atomically: true, encoding: .utf8)
        store.setProbePositionsURL(positions)
        XCTAssertEqual(store.utilityArguments(for: "roi"), ["--rf", try XCTUnwrap(store.data?.url).path, "--probe", positions.path])
    }

    func testPairedNonADNSelectionStaysUnavailableAndLocalNavigationStaysADN() throws {
        let first = try makeStore()
        let second = try makeStore()
        try first.saveADNSelection([7])
        first.setOnlyADN(true)
        let coordinator = WindowPairingCoordinator()
        let firstID = UUID(), secondID = UUID()
        coordinator.register(first, id: firstID)
        coordinator.register(second, id: secondID)
        coordinator.setPairingEnabled(true, sourceID: firstID)
        second.selectUnitID(8)
        coordinator.synchronizedStateDidChange(second.viewerSyncState, from: secondID)
        XCTAssertEqual(first.selectedUnitID, 8)
        XCTAssertEqual(first.unitIndex, -1)
        XCTAssertEqual(first.unitUnavailableReason, .adnFiltered(unitID: 8))
        XCTAssertEqual(first.navigationUnitIDs, [7])
        XCTAssertTrue(first.onlyADN)
        XCTAssertFalse(second.onlyADN)
        XCTAssertEqual(second.navigationUnitIDs, [7, 8])
        first.normalizeControls()
        XCTAssertEqual(first.selectedUnitID, 8)
        XCTAssertFalse(first.hasSelectedUnit)
    }

    func testSaveUpdatesOnlyMatchingSessionAndProbeWindows() throws {
        let source = try makeStore()
        let session = try XCTUnwrap(source.adnSelectionURL)
            .deletingLastPathComponent().deletingLastPathComponent()
        let same = try makeStore(session: session)
        let otherProbe = try makeStore(session: session, probe: "ProbeB")
        let otherSession = try makeStore()
        let coordinator = WindowPairingCoordinator()
        for store in [source, same, otherProbe, otherSession] {
            coordinator.register(store, id: UUID())
        }
        same.setOnlyADN(true)
        otherSession.setOnlyADN(true)
        try otherProbe.saveADNSelection([8])
        otherProbe.setOnlyADN(true)
        try source.saveADNSelection([7, 99])
        XCTAssertEqual(same.adnUnitIDs, [7, 99])
        XCTAssertEqual(otherProbe.adnUnitIDs, [8])
        XCTAssertEqual(otherSession.adnUnitIDs, [])
        XCTAssertTrue(same.onlyADN)
        XCTAssertEqual(same.navigationUnitIDs, [7])
        XCTAssertEqual(same.selectedUnitID, 7)
        XCTAssertTrue(otherProbe.onlyADN)
        XCTAssertEqual(otherProbe.navigationUnitIDs, [8])
        XCTAssertTrue(otherSession.onlyADN)
        XCTAssertTrue(otherSession.navigationUnitIDs.isEmpty)
        XCTAssertEqual(try ADNSelection.load(
            from: XCTUnwrap(source.adnSelectionURL), probeName: "ProbeB"
        ), [8])
    }

    func testROIPropagationAcrossSyncedAndIndependentWindowsKeepsDifferentNames() throws {
        let source = try makeStore()
        let url = try XCTUnwrap(source.adnSelectionURL)
        let session = url.deletingLastPathComponent().deletingLastPathComponent()
        let other = try makeStore(session: session)
        let independent = try makeStore(session: session)
        let registry = DocumentSyncRegistry(preferences: UserDefaults(suiteName: UUID().uuidString)!)
        let id = UUID(), partner = UUID()
        registry.register(source, id: id)
        registry.register(other, id: partner)
        registry.register(independent, id: UUID())
        registry.setGroupControlsEnabled(true)
        registry.setPartners([partner], for: id)
        XCTAssertNotNil(source.windowSyncScope)
        XCTAssertNil(independent.windowSyncScope)
        let av = try XCTUnwrap(ADNSelection.selectionURL(forRFURL: XCTUnwrap(other.data?.url), name: "AV"))
        other.acceptAnnotation([8], name: "AV", url: av, probe: "ProbeA")
        source.acceptAnnotation([7], name: source.roiName, url: url, probe: "ProbeA")
        XCTAssertEqual(independent.adnUnitIDs, [7])
        XCTAssertEqual(other.roiName, "AV")
        XCTAssertEqual(other.adnUnitIDs, [8])
    }

    func testOnlyADNHidesPairedHDCompanionAndDisablingRestoresCurve() throws {
        let store = try makeStore()
        let hdURL = try XCTUnwrap(store.adnSelectionURL).deletingLastPathComponent()
            .appendingPathComponent("tuning_curves.json")
        try JSONSerialization.data(withJSONObject: strictHDTuningPayload(
            unitIDs: [7, 8], zeroOccupancyBin: nil
        )).write(to: hdURL)
        store.setHDTuningURL(hdURL)
        XCTAssertNotNil(store.selectedHDTuningCurve)
        try store.saveADNSelection([7])
        store.setOnlyADN(true)
        store.setPairedUnitIDs([7, 8])
        store.selectUnitID(8)
        XCTAssertEqual(store.selectedUnitID, 8)
        XCTAssertNil(store.selectedHDTuningCurve)
        store.setOnlyADN(false)
        XCTAssertEqual(store.selectedUnitID, 8)
        XCTAssertNotNil(store.selectedHDTuningCurve)
    }

    func testExportManifestKeepsADNAndQualityFiltersSeparate() async throws {
        let store = try makeStore()
        try store.saveADNSelection([7, 99])
        store.setOnlyADN(true)
        let registry = FigureExportWindowRegistry()
        let request = try XCTUnwrap(registry.prepare(from: store))
        let workspace = FigureExportWorkspace(seed: try XCTUnwrap(registry.seed(for: request)))
        workspace.format = .png
        workspace.outputScale = 1
        workspace.destinationDirectory = try XCTUnwrap(store.adnSelectionURL).deletingLastPathComponent()
        let result = try await FigureExportRenderer().export(
            configuration: workspace.configuration,
            data: try XCTUnwrap(store.data),
            companions: workspace.companions
        )
        let manifest = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(
            contentsOf: result.outputURL.appendingPathComponent("manifest.json")
        )) as? [String: Any])
        let provenance = try XCTUnwrap(manifest["provenance"] as? [String: Any])
        let display = try XCTUnwrap(provenance["display"] as? [String: Any])
        let adn = try XCTUnwrap(display["adnFilter"] as? [String: Any])
        let quality = try XCTUnwrap(display["unitQualityFilter"] as? [String: Any])
        XCTAssertEqual(adn["enabled"] as? Bool, true)
        XCTAssertEqual(adn["probe"] as? String, "ProbeA")
        XCTAssertEqual(adn["roiName"] as? String, "ROI")
        XCTAssertEqual(adn["unitIDs"] as? [Int], [7, 99])
        XCTAssertEqual(quality["visibleUnitIDs"] as? [Int], [8, 7])
        let selection = try XCTUnwrap(provenance["selection"] as? [String: Any])
        XCTAssertEqual(selection["selectedUnitIDs"] as? [Int], [7])
    }
}


private extension RFMappingStore {
    func saveADNSelection(_ ids: Set<Int>) throws {
        try ADNSelection.save(ids, probeName: XCTUnwrap(adnProbeName), to: XCTUnwrap(adnSelectionURL))
        refreshROI()
    }
}
