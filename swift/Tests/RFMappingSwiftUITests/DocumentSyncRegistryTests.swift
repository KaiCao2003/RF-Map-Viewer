import Foundation
import XCTest
@testable import RFMappingSwiftUI

@MainActor
final class DocumentSyncRegistryTests: XCTestCase {
    private let suite = "DocumentSyncRegistryTests." + UUID().uuidString
    private var testPreferences: UserDefaults { UserDefaults(suiteName: suite)! }
    override func tearDown() { UserDefaults.standard.removePersistentDomain(forName: suite); super.tearDown() }

    private func syntheticRecording(_ ids: [Int]) throws -> Data {
        let payload = currentRFSchemaPayload([
            "unitPool": ids, "xPositions": [0], "yPositions": [0], "timeBinEdges": [0.0, 0.1],
            "unitsSpikeCounts": ids.map { _ in [[[1]]] }, "unitsSpikeCountsSize": [ids.count, 1, 1, 1],
        ], occupancyTimeSec: 0.1, occupancyTimeSecSize: [1, 1])
        return try JSONSerialization.data(withJSONObject: payload)
    }

    private func store(_ ids: [Int], name: String, preferences: UserDefaults? = nil) throws -> RFMappingStore {
        let data = try RFMappingData(
            data: syntheticRecording(ids),
            url: URL(fileURLWithPath: "/tmp/\(name).json")
        )
        return RFMappingStore(initialData: data, loadDefault: false, discoverJSONChoices: false,
                              discoverCompanions: false, unitQualityFilterEnabled: false, preferences: preferences ?? testPreferences)
    }


    func testDisabledControlsRemainLocalAndNewlyEnabledControlsAdoptTheActiveDocument() throws {
        let suite = UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let registry = DocumentSyncRegistry(preferences: defaults)
        let first = try store([1, 3], name: "regular_settings-a", preferences: defaults)
        let second = try store([2, 3], name: "regular_settings-b", preferences: defaults)
        let a = UUID(), b = UUID()
        registry.register(first, id: a)
        registry.register(second, id: b)
        first.palette = .inferno
        second.palette = .gray
        var settings = registry.settings
        settings.fields.subtract([.palette, .unit, .overlayVisibility])
        registry.save(settings, from: first)
        registry.toggleAll(from: a)
        XCTAssertEqual(second.palette, .gray)
        XCTAssertEqual(second.navigationUnitIDs, [2, 3])
        first.selectUnitID(3)
        registry.synchronizedStateDidChange(first.viewerSyncState, from: a)
        XCTAssertEqual(second.selectedUnitID, 2)
        first.saveDisplayDefaults()
        XCTAssertEqual(second.palette, .gray)
        settings.fields.formUnion([.palette, .unit])
        registry.save(settings, from: first)
        XCTAssertEqual(second.palette, .inferno)
        XCTAssertEqual(second.selectedUnitID, 3)
        XCTAssertEqual(DocumentSyncRegistry(preferences: defaults).settings, settings)
    }

    func testSyncedLayersFollowStimulusWithoutOverwritingUnidentifiedViews() throws {
        let suite = UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let registry = DocumentSyncRegistry(preferences: defaults)
        let square = try store([7], name: "regular_overlay")
        let bar = try store([7], name: "bar_overlay")
        let custom = try store([7], name: "custom")
        let ids = [UUID(), UUID(), UUID()]
        for (id, store) in zip(ids, [square, bar, custom]) { registry.register(store, id: id) }
        square.overlayLayers = [.excitatory1D]
        registry.toggleAll(from: ids[0])
        XCTAssertEqual(square.overlayLayers, [.excitatory2D, .inhibitory2D])
        XCTAssertEqual(bar.overlayLayers, [.excitatory1D, .inhibitory1D])
        XCTAssertEqual(custom.overlayLayers, [.excitatory1D])
        bar.setOverlayLayer(.excitatory1D, enabled: false)
        registry.synchronizedStateDidChange(bar.viewerSyncState, from: ids[1])
        XCTAssertEqual(registry.settings.barLayers, [.inhibitory1D])
        XCTAssertEqual(square.overlayLayers, [.excitatory2D, .inhibitory2D])
        XCTAssertEqual(custom.overlayLayers, [.excitatory1D])
    }

    func testOverlayAppearanceAndOptionalPanelOptionsFollowOnlySelectedFields() throws {
        let preferences = testPreferences
        let registry = DocumentSyncRegistry(preferences: preferences)
        let square = try store([7], name: "regular_ON", preferences: preferences)
        let bar = try store([7], name: "bar_OFF", preferences: preferences)
        let custom = try store([7], name: "other", preferences: preferences)
        let a = UUID(), b = UUID(), c = UUID()
        registry.register(square, id: a)
        registry.register(bar, id: b)
        registry.register(custom, id: c)
        square.overlayLayers = [.excitatory1D]
        registry.toggleAll(from: a)
        var draft = square.settingsDraft
        draft.display.overlayWidth = 4
        draft.display.overlayInhibitory1DColor = "#E667AB"
        draft.display.autoLoadProbe = false
        draft.display.autoLoadTuning = false
        draft.display.showProbeUnitInfo = false
        square.saveSettings(draft)
        registry.synchronizedStateDidChange(square.viewerSyncState, from: a)
        XCTAssertEqual(bar.overlayLayers, [.excitatory1D, .inhibitory1D])
        XCTAssertEqual(custom.overlayLayers, [.excitatory1D])
        XCTAssertEqual(bar.displayDefaults.overlayWidth, 4)
        XCTAssertEqual(custom.displayDefaults.overlayInhibitory1DColor, "#E667AB")
        XCTAssertFalse(bar.displayDefaults.autoLoadProbe)
        XCTAssertFalse(bar.displayDefaults.autoLoadTuning)
        XCTAssertFalse(bar.displayDefaults.showProbeUnitInfo)
        var settings = registry.settings
        settings.fields.subtract([.panelOptions, .overlayLayers])
        registry.save(settings, from: square)
        draft.display.overlayWidth = 6
        draft.display.autoLoadProbe = true
        square.saveSettings(draft)
        registry.synchronizedStateDidChange(square.viewerSyncState, from: a)
        XCTAssertEqual(bar.displayDefaults.overlayWidth, 4)
        XCTAssertFalse(bar.displayDefaults.autoLoadProbe)
        XCTAssertEqual(bar.settingsDraft.display.overlayLayers, [.excitatory1D, .inhibitory1D])
    }

    func testNamedGroupRemainsUsableForFastSwitchWithoutWindowSync() throws {
        let registry = DocumentSyncRegistry(preferences: testPreferences)
        let first = try store([42, 81], name: "map_ON")
        let second = try store([42], name: "map_OFF")
        let copy = try store([42], name: "map_OFF")
        let a = UUID(), b = UUID(), c = UUID()
        for (id, store) in [(a, first), (b, second), (c, copy)] { registry.register(store, id: id) }
        registry.createGroup(name: "ON and OFF", color: .teal, for: a)
        let number = try XCTUnwrap(registry.groupNumber(for: a))
        registry.assign(b, to: number)
        XCTAssertEqual(registry.counterpart(for: a)?.target, b)
        first.selectUnitID(81)
        XCTAssertNil(registry.counterpart(for: a)?.target)
        first.selectUnitID(42)
        registry.assign(c, to: number)
        XCTAssertNil(registry.counterpart(for: a)?.target)
        registry.leave(c)
        registry.setGroupControlsEnabled(true)
        XCTAssertEqual(second.navigationUnitIDs, [42, 81])
        registry.setGroupControlsEnabled(false)
        XCTAssertEqual(second.navigationUnitIDs, [42])
        XCTAssertEqual(registry.tabs.group(for: a)?.name, "ON and OFF")
        XCTAssertEqual(registry.counterpart(for: a)?.target, b)
    }

    func testFastSwitchRecognizesEquivalentExportsAndRejectsConflictingLuminance() throws {
        func identity(_ path: String, _ metadata: [String: RFMapJSONValue] = [:]) -> CounterpartRecording? {
            CounterpartRecording(url: URL(fileURLWithPath: "/tmp/" + path), metadata: metadata)
        }
        let on = try XCTUnwrap(identity("rfmapping/ProbeA/regular_unitsSpikeCounts_260729_2_vertical_bar_pooled_bin3deg.json"))
        let off = try XCTUnwrap(identity("rfmapping_off/ProbeA/bar_3deg/bar_3deg_260729_2.rfmap"))
        XCTAssertEqual(on.key, off.key)
        XCTAssertEqual(on.condition.opposite, off.condition)
        XCTAssertNil(identity("rfmapping_off/regular_ON.rfmap"))
        XCTAssertNil(identity("map_GRAY.rfmap"))
        XCTAssertNil(identity("map_ON.rfmap", ["lum": .number(0)]))
        XCTAssertNotEqual(identity("rfmapping/ProbeB/bar_3deg/bar_3deg_260729_2.rfmap")?.key, off.key)
    }

    func testIndependentGroupsKeepTheirOwnUnionAndDisplaySettings() throws {
        let registry = DocumentSyncRegistry(preferences: testPreferences)
        registry.setGroupControlsEnabled(true)
        let ids = (0..<4).map { _ in UUID() }
        let stores = try [store([9, 13], name: "first"), store([13], name: "second"),
                          store([21, 29], name: "third"), store([29], name: "fourth")]
        for (id, store) in zip(ids, stores) { registry.register(store, id: id) }
        registry.setPartners([ids[1]], for: ids[0])
        registry.setPartners([ids[3]], for: ids[2])
        XCTAssertNotEqual(registry.groupNumber(for: ids[0]), registry.groupNumber(for: ids[2]))
        XCTAssertEqual(stores[1].selectedUnitID, 9)
        XCTAssertFalse(stores[1].hasSelectedUnit)
        XCTAssertEqual(stores[3].navigationUnitIDs, [21, 29])

        let independentFlip = stores[2].flipY
        stores[0].flipY = !independentFlip
        stores[0].selectUnitID(13)
        registry.synchronizedStateDidChange(stores[0].viewerSyncState, from: ids[0])
        XCTAssertEqual(stores[1].selectedUnitID, 13)
        XCTAssertTrue(stores[1].hasSelectedUnit)
        XCTAssertEqual(stores[1].flipY, !independentFlip)
        XCTAssertEqual(stores[2].flipY, independentFlip)
        XCTAssertEqual(stores[3].selectedUnitID, 21)
    }

    func testReassigningAPartnerAndClosingAWindowRestoreLocalNavigation() throws {
        let registry = DocumentSyncRegistry(preferences: testPreferences)
        registry.setGroupControlsEnabled(true)
        let ids = (0..<4).map { _ in UUID() }
        let stores = try (1...4).map { try store([$0], name: "recording-\($0)") }
        for (id, store) in zip(ids, stores) { registry.register(store, id: id) }
        registry.setPartners([ids[1]], for: ids[0])
        registry.setPartners([ids[3]], for: ids[2])
        let originalGroup = registry.groupNumber(for: ids[0])
        registry.setPartners([ids[2]], for: ids[0])

        XCTAssertEqual(registry.groupNumber(for: ids[0]), originalGroup)
        XCTAssertEqual(registry.partners(for: ids[0]), [ids[2]])
        XCTAssertNil(registry.groupNumber(for: ids[1]))
        XCTAssertTrue(registry.partners(for: ids[3]).isEmpty)
        XCTAssertEqual(stores[1].navigationUnitIDs, [2])
        XCTAssertEqual(stores[3].navigationUnitIDs, [4])
        XCTAssertEqual(stores[2].navigationUnitIDs, [1, 3])
        registry.unregister(id: ids[0])
        XCTAssertTrue(registry.partners(for: ids[2]).isEmpty)
        XCTAssertEqual(stores[2].selectedUnitID, 3)
        XCTAssertEqual(stores[2].navigationUnitIDs, [3])
        XCTAssertFalse(registry.candidates(for: ids[2]).contains { $0.id == ids[0] })
    }

    func testNewWindowsStayIndependentEvenWhenTheyOpenTheSameDocument() throws {
        let registry = DocumentSyncRegistry(preferences: testPreferences)
        registry.setGroupControlsEnabled(true)
        let ids = (0..<3).map { _ in UUID() }
        let stores = try (0..<3).map { _ in try store([7], name: "same-document") }
        // Open SwiftUI windows own their stores; the registry holds weak references.
        defer { withExtendedLifetime(stores) {} }
        registry.register(stores[0], id: ids[0])
        registry.register(stores[1], id: ids[1])
        registry.setPartners([ids[1]], for: ids[0])
        registry.register(stores[2], id: ids[2])
        XCTAssertNil(registry.groupNumber(for: ids[2]))
        let choices = registry.candidates(for: ids[0])
        XCTAssertEqual(choices.map(\.id), [ids[1], ids[2]])
        XCTAssertEqual(Set(choices.map(\.name)).count, 2)
        XCTAssertEqual(Set(choices.map(\.path)).count, 1)
        registry.leave(ids[1])
        XCTAssertTrue(registry.partners(for: ids[0]).isEmpty)
        XCTAssertNotNil(registry.groupNumber(for: ids[0]))
    }

    func testBasicSyncAdoptsNewlyLoadedDocumentsAndStopsBelowTwo() throws {
        let registry = DocumentSyncRegistry(preferences: testPreferences)
        let ids = (0..<3).map { _ in UUID() }
        let first = try store([7, 12], name: "basic-first")
        let second = try store([15], name: "basic-second")
        registry.register(first, id: ids[0])
        registry.toggleAll(from: ids[0])
        XCTAssertFalse(registry.isSyncingAll)
        registry.register(second, id: ids[1])
        first.selectUnitID(12)
        registry.synchronizedStateDidChange(first.viewerSyncState, from: ids[0])
        XCTAssertFalse(registry.groupControlsEnabled)
        XCTAssertFalse(registry.isSyncingAll)
        XCTAssertEqual(second.selectedUnitID, 15)
        registry.toggleAll(from: ids[0])
        XCTAssertTrue(registry.isSyncingAll)
        XCTAssertEqual(second.selectedUnitID, 12)
        XCTAssertFalse(second.hasSelectedUnit)

        let late = RFMappingStore(loadDefault: false, discoverJSONChoices: false,
                                  discoverCompanions: false, unitQualityFilterEnabled: false, preferences: testPreferences)
        registry.register(late, id: ids[2])
        let file = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".rfmap")
        defer { try? FileManager.default.removeItem(at: file) }
        try syntheticRecording([12, 21]).write(to: file)
        XCTAssertTrue(late.loadJSON(file))
        registry.documentDidLoad(id: ids[2])
        XCTAssertEqual(late.selectedUnitID, 12)
        XCTAssertEqual(late.navigationUnitIDs, [7, 12, 15, 21])
        registry.unregister(id: ids[0])
        XCTAssertTrue(registry.isSyncingAll)
        registry.unregister(id: ids[2])
        XCTAssertFalse(registry.isSyncingAll)
        XCTAssertEqual(second.navigationUnitIDs, [15])
    }

    func testChangingSyncModesClearsThePreviousMembership() throws {
        let registry = DocumentSyncRegistry(preferences: testPreferences)
        let ids = (0..<3).map { _ in UUID() }
        let stores = try (1...3).map { try store([$0], name: "mode-\($0)") }
        for (id, store) in zip(ids, stores) { registry.register(store, id: id) }
        registry.toggleAll(from: ids[1])
        XCTAssertEqual(stores[2].selectedUnitID, 2)
        registry.toggleAll(from: ids[0])
        XCTAssertFalse(registry.isSyncingAll)
        registry.toggleAll(from: ids[0])
        XCTAssertTrue(registry.isSyncingAll)
        registry.setGroupControlsEnabled(true)
        XCTAssertFalse(registry.isSyncingAll)
        XCTAssertTrue(registry.partners(for: ids[0]).isEmpty)
        XCTAssertEqual(stores[2].selectedUnitID, 3)
        registry.setPartners([ids[1]], for: ids[0])
        XCTAssertEqual(stores[0].navigationUnitIDs, [1, 2])
        registry.toggleAll(from: ids[0])
        XCTAssertFalse(registry.isSyncingAll)
        registry.setGroupControlsEnabled(false)
        XCTAssertFalse(registry.isSyncingAll)
        XCTAssertEqual(registry.partners(for: ids[0]), [ids[1]])
        XCTAssertEqual(stores[1].navigationUnitIDs, [2])
    }
}
