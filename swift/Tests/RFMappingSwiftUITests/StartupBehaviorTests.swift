import AppKit
import Foundation
import SwiftUI
import XCTest
@testable import RFMappingSwiftUI

@MainActor
final class StartupBehaviorTests: XCTestCase {
    func testHostedWelcomeDoesNotOpenAPicker() async throws {
        _ = NSApplication.shared
        let window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 480, height: 632),
            styleMask: [.titled, .closable, .fullSizeContentView],
            backing: .buffered,
            defer: false
        )
        window.isReleasedWhenClosed = false
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        WindowRouter.shared.registerWelcomeWindow(window)
        defer { window.close() }
        var openCount = 0
        let host = NSHostingView(rootView:
            WelcomeWindowContent {
                WelcomeView(openDocument: { openCount += 1 }, openRecent: { _ in openCount += 1 })
            }
        )
        window.contentView = host
        host.layoutSubtreeIfNeeded()
        window.update()
        try await Task.sleep(for: .milliseconds(250))

        XCTAssertEqual(host.fittingSize.width, 480, accuracy: 0.1)
        XCTAssertEqual(host.fittingSize.height, 632, accuracy: 0.1)
        XCTAssertTrue(window.canBecomeKey)
        XCTAssertEqual(openCount, 0)
        XCTAssertNil(window.attachedSheet)
        XCTAssertNil(NSApplication.shared.modalWindow)
    }

    func testFileReferenceURLCompanionDiscoveryStopsAtFilesystemRoot() throws {
        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString, isDirectory: true)
        defer { try? FileManager.default.removeItem(at: root) }
        let file = root.appendingPathComponent("#Recording/260918_10/data/rfmapping/ProbeA/map.rfmap")
        try FileManager.default.createDirectory(
            at: file.deletingLastPathComponent(), withIntermediateDirectories: true
        )
        try Data().write(to: file)
        let reference = try XCTUnwrap((file as NSURL).fileReferenceURL())
        XCTAssertNil(try WaveformArtifactStore.discover(forRFURL: reference))
        XCTAssertNil(ProbeGeometryDiscovery.discover(forRFURL: reference))
    }

    func testURLLaunchQueuedBeforeWelcomeOpensOnePreparedDocument() async throws {
        let url = try makeRFDocument()
        defer { try? FileManager.default.removeItem(at: url) }
        let router = WindowRouter()
        let delegate = AppDelegate(windowRouter: router)
        let opened = expectation(description: "Queued Finder document is opened")
        var requests: [DocumentWindowRequest] = []

        delegate.application(NSApplication.shared, open: [url])
        router.install { request in
            requests.append(request)
            opened.fulfill()
        }
        await fulfillment(of: [opened], timeout: 2)

        XCTAssertEqual(requests.count, 1)
        let request = try XCTUnwrap(requests.first)
        XCTAssertEqual(router.takePreparedDocument(for: request.id)?.unitPool, [22])
        XCTAssertNil(router.takePreparedDocument(for: request.id))
    }

    func testLaunchOptionsKeepFinderDefaultsOutOfRecordingPaths() throws {
        XCTAssertEqual(try ViewerCommand.parse(["-psn_0_11", "-NSDocumentRevisionsDebugMode", "YES"]), .show(.init()))
        let rf = URL(fileURLWithPath: "/tmp/RF file.rfmap")
        XCTAssertEqual(try ViewerCommand.parse(["-ApplePersistenceIgnoreState", "YES", rf.path]), .show(.init(rf: rf)))
        XCTAssertEqual(try ViewerCommand.parse(["--utility", "acg"]), .show(.init(utility: "acg")))
        XCTAssertEqual(try ViewerCommand.parse(["--self-test", rf.path]), .check(rf))
        let probe = URL(fileURLWithPath: "/tmp/positions.probe")
        let channels = URL(fileURLWithPath: "/tmp/explicit.csv")
        let tuning = URL(fileURLWithPath: "/tmp/hd.json")
        XCTAssertEqual(try ViewerCommand.parse(["--utility", "roi", "--rf", rf.path, "--probe", probe.path,
                                                "--channels", channels.path, "--tuning", tuning.path]),
                       .show(.init(rf: rf, utility: "roi", probe: probe, channels: channels, tuning: tuning)))
        for args in [["--utility", "roi"], ["--rf", rf.path], [rf.path, rf.path], [probe.path], ["--install-addon", "invalid"],
                     ["--utility", "acg", "--probe", probe.path], ["--utility", "roi", rf.path, "--channels", channels.path]] {
            XCTAssertThrowsError(try ViewerCommand.parse(args), "\(args)")
        }
    }

    func testLaunchUtilityIsConsumedOnceByItsRequestedDocument() async throws {
        let command = try makeRFDocument()
        let finder = try makeRFDocument()
        let router = WindowRouter()
        let launch = ViewerLaunchRequest(rf: command, utility: "acg")
        router.launchRequest = launch
        var opened: [DocumentWindowRequest] = []
        router.install { opened.append($0) }
        _ = await external([finder], to: router)
        var accepted: Bool?
        router.openExternal([command]) { accepted = $0 }
        XCTAssertNil(accepted)
        _ = await router.openAtLaunch()
        _ = await router.openAtLaunch()
        XCTAssertEqual(accepted, true)
        XCTAssertEqual(opened.map(\.path), [finder.path, command.path])
        let first = try XCTUnwrap(opened.first)
        let second = try XCTUnwrap(opened.last)
        XCTAssertNil(router.takeLaunchUtility(for: first.id))
        XCTAssertEqual(router.takeLaunchUtility(for: second.id), launch)
        XCTAssertNil(router.takeLaunchUtility(for: second.id))
        let summary = try await ViewerCommand.checkRecording(command)
        XCTAssertTrue(summary.contains("Validated"))
    }

    func testExternalOpensUseSeparatePreparedDocumentWindows() async throws {
        let url = try makeRFDocument()
        defer { try? FileManager.default.removeItem(at: url) }
        let router = WindowRouter()
        var requests: [DocumentWindowRequest] = []
        router.install { requests.append($0) }
        let completed = expectation(description: "All external documents opened")
        router.openExternal([url, url, url]) { succeeded in
            XCTAssertTrue(succeeded)
            completed.fulfill()
        }
        await fulfillment(of: [completed], timeout: 2)

        XCTAssertEqual(requests.count, 3)
        XCTAssertEqual(Set(requests.map(\.id)).count, 3)
        for request in requests {
            XCTAssertEqual(request.path, url.standardizedFileURL.path)
            XCTAssertEqual(router.takePreparedDocument(for: request.id)?.unitPool, [22])
        }
    }

    func testNativeRecentOpenUsesTheDocumentRoute() async throws {
        let url = try makeRFDocument()
        defer { try? FileManager.default.removeItem(at: url) }
        let router = WindowRouter()
        let delegate = AppDelegate(windowRouter: router)
        let opened = expectation(description: "Native recent document is routed")
        router.install { request in
            XCTAssertEqual(request.path, url.standardizedFileURL.path)
            XCTAssertNotNil(router.takePreparedDocument(for: request.id))
            opened.fulfill()
        }

        XCTAssertTrue(delegate.application(NSApplication.shared, openFile: url.path))
        await fulfillment(of: [opened], timeout: 2)
    }

    func testWelcomeStaysVisibleUntilAReadyDocumentAppearsAndCanBeReused() {
        _ = NSApplication.shared
        let welcome = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 480, height: 632),
            styleMask: [.titled, .closable], backing: .buffered, defer: false
        )
        welcome.isReleasedWhenClosed = false
        defer { welcome.close() }
        let router = WindowRouter()
        var isImporting = true
        router.registerWelcomeWindow(welcome, dismissImporter: { isImporting = false })
        welcome.orderFront(nil)
        router.install { _ in }
        XCTAssertTrue(welcome.isVisible)

        router.documentDidAppear()
        XCTAssertFalse(isImporting)
        XCTAssertFalse(welcome.isVisible)
        var openedNewWindow = false
        router.showWelcome { openedNewWindow = true }
        XCTAssertFalse(openedNewWindow, "The ordered-out welcome window must be reused")
        XCTAssertTrue(welcome.isVisible)
        router.showWelcome { XCTFail("The visible welcome window must be reused") }
    }


    private func external(_ urls: [URL], to router: WindowRouter) async -> Bool {
        await withCheckedContinuation { continuation in
            router.openExternal(urls) { continuation.resume(returning: $0) }
        }
    }

    private func syntheticTuningCurve() throws -> URL {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".tc")
        try JSONSerialization.data(withJSONObject: strictHDTuningPayload(unitIDs: [22])).write(to: url)
        return url
    }

    func testTabbedBatchKeepsSelectionOrderBeforeNativeWindowsAppear() async throws {
        let router = WindowRouter(activeStore: { nil })
        let first = try makeRFDocument(), second = try makeRFDocument(), owner = UUID()
        defer { for file in [first, second] { try? FileManager.default.removeItem(at: file) } }
        var opened: [DocumentWindowRequest] = []
        router.install { opened.append($0) }
        let accepted = await router.openDocuments([first, second], beside: owner)
        XCTAssertTrue(accepted)
        XCTAssertEqual(opened.map(\.path), [first.standardizedFileURL.path, second.standardizedFileURL.path])
        XCTAssertEqual(opened.first?.tabOwner, owner)
        XCTAssertEqual(opened.last?.tabOwner, opened.first?.id)
    }

    func testNativeTabsKeepOrderAndSelectionWhenOpenedOutOfOrderAndClosed() throws {
        _ = NSApplication.shared
        let documents = NativeDocumentWindows()
        let first = UUID(), second = UUID(), third = UUID(), independent = UUID()
        var windows: [NSWindow] = []
        var observers: [WindowCloseObserver.Coordinator] = []
        func mount(_ id: UUID, beside parent: UUID? = nil) -> NSWindow {
            let window = NSWindow(
                contentRect: NSRect(x: 50, y: 50, width: 360, height: 220),
                styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false
            )
            window.isReleasedWhenClosed = false
            let observer = WindowCloseObserver.Coordinator(
                onAttach: { documents.attach($0, id: id, beside: parent) },
                onClose: { documents.remove(id) }
            )
            observer.attach(to: window)
            observers.append(observer)
            windows.append(window)
            return window
        }
        defer {
            for observer in observers { observer.detach() }
            for window in windows where window.isVisible || window.tabGroup != nil { window.close() }
        }
        let separateWindow = mount(independent)
        let lastTab = mount(third, beside: second)
        let middleTab = mount(second, beside: first)
        let firstTab = mount(first)
        let group = try XCTUnwrap(firstTab.tabGroup)
        XCTAssertEqual(group.windows, [firstTab, middleTab, lastTab])
        XCTAssertEqual(documents.siblings(of: second), [first, second, third])
        XCTAssertEqual(documents.siblings(of: independent), [independent])
        XCTAssertFalse(separateWindow.tabGroup === group)

        documents.activate(second)
        XCTAssertTrue(group.selectedWindow === middleTab)
        documents.place(third, afterGroup: [first, independent])
        XCTAssertEqual(documents.siblings(of: first), [first, third, second])
        XCTAssertTrue(group.selectedWindow === middleTab)
        documents.place(first, afterGroup: [second])
        XCTAssertEqual(documents.siblings(of: first), [third, second, first])
        XCTAssertTrue(group.selectedWindow === middleTab)
        documents.place(third, afterGroup: [first])
        documents.place(second, afterGroup: [first])
        XCTAssertEqual(documents.siblings(of: first), [first, second, third])
        XCTAssertEqual(documents.siblings(of: independent), [independent])
        XCTAssertTrue(documents.select(.number(9), from: second))
        XCTAssertTrue(group.selectedWindow === lastTab)
        XCTAssertTrue(documents.select(.next, from: third))
        XCTAssertTrue(group.selectedWindow === firstTab)
        XCTAssertTrue(documents.select(.previous, from: first))
        XCTAssertTrue(group.selectedWindow === lastTab)
        XCTAssertFalse(documents.select(.number(4), from: third))
        XCTAssertFalse(documents.select(.next, from: independent))
        documents.move(third, onto: first)
        XCTAssertEqual(documents.siblings(of: second), [third, first, second])
        documents.move(third, onto: second)
        XCTAssertEqual(documents.siblings(of: second), [first, second, third])
        XCTAssertTrue(group.selectedWindow === lastTab)
        documents.move(third, onto: first)
        documents.close(second)
        XCTAssertEqual(documents.siblings(of: first), [third, first])
        documents.activate(third)
        XCTAssertTrue(group.selectedWindow === lastTab)
        XCTAssertEqual(documents.siblings(of: independent), [independent])
    }

    func testFoldingActiveGroupFindsNextVisibleTabAndSelectionExpandsIt() throws {
        let groups = DocumentTabGroups()
        let a = UUID(), b = UUID(), c = UUID(), d = UUID()
        let tabs = [a, b, c, d]
        groups.create(name: "First", color: .red, including: c)
        let first = try XCTUnwrap(groups.group(for: c)?.id)
        groups.assign(d, to: first)
        groups.create(name: "Second", color: .blue, including: a)
        let second = try XCTUnwrap(groups.group(for: a)?.id)
        XCTAssertNil(groups.toggleFold(second, active: c, tabs: tabs))
        XCTAssertEqual(groups.toggleFold(first, active: c, tabs: tabs), b)
        groups.reveal(c)
        XCTAssertFalse(try XCTUnwrap(groups.group(for: d)).folded)
        groups.assign(b, to: second)
        XCTAssertNil(groups.toggleFold(first, active: c, tabs: tabs))
        XCTAssertTrue(try XCTUnwrap(groups.group(for: d)).folded)
    }

    func testAutomaticGroupNamesRespectRenamedGroups() {
        let groups = DocumentTabGroups()
        let first = UUID(), second = UUID()
        groups.create(name: "Group 2", color: .red, including: first)
        groups.createDefault(including: second)
        XCTAssertEqual(groups.group(for: second)?.name, "Group 3")
    }

    func testMixedFinderBatchAttachesCompanionsToFirstRecordingRegardlessOfOrder() async throws {
        let suite = UUID().uuidString
        let preferences = UserDefaults(suiteName: suite)!
        defer { preferences.removePersistentDomain(forName: suite) }
        let first = try makeRFDocument(), second = try makeRFDocument(), tuning = try syntheticTuningCurve()
        let probe = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".probe")
        try Data("unit_index,unit_id,x_um,y_um\n0,22,10,100\n".utf8).write(to: probe)
        defer { for file in [first, second, tuning, probe] { try? FileManager.default.removeItem(at: file) } }
        let router = WindowRouter(activeStore: { nil })
        var opened: [RFMappingStore] = []
        router.install { request in
            guard let data = router.takePreparedDocument(for: request.id) else { return XCTFail("Missing recording") }
            let store = RFMappingStore(initialData: data, loadDefault: false, discoverJSONChoices: false, discoverCompanions: false, preferences: preferences)
            opened.append(store)
            router.documentReady(id: request.id, store: store)
        }
        let accepted = await external([tuning, first, probe, second], to: router)
        XCTAssertTrue(accepted)
        XCTAssertEqual(opened.count, 2)
        XCTAssertEqual(opened.first?.hdTuningURL, tuning.standardizedFileURL)
        XCTAssertEqual(opened.first?.probeGeometry?.units.map(\.unitID), [22])
        XCTAssertNil(opened.last?.hdTuning)
        XCTAssertNil(opened.last?.probeGeometry)
    }

    func testCompanionOnlyOpensAttachToCurrentDocumentOrWaitForFirstRecording() async throws {
        let suite = UUID().uuidString
        let preferences = UserDefaults(suiteName: suite)!
        defer { preferences.removePersistentDomain(forName: suite) }
        let recording = try makeRFDocument(), tuning = try syntheticTuningCurve()
        defer { for file in [recording, tuning] { try? FileManager.default.removeItem(at: file) } }
        var active: RFMappingStore?
        let router = WindowRouter(activeStore: { active })
        var openCount = 0
        router.install { request in
            openCount += 1
            guard let data = router.takePreparedDocument(for: request.id) else { return XCTFail("Missing recording") }
            let store = RFMappingStore(initialData: data, loadDefault: false, discoverJSONChoices: false, discoverCompanions: false, preferences: preferences)
            router.documentReady(id: request.id, store: store)
            active = store
        }
        let queued = await external([tuning], to: router)
        XCTAssertTrue(queued)
        XCTAssertEqual(openCount, 0)
        let opened = await router.openAsync(recording)
        XCTAssertTrue(opened)
        XCTAssertEqual(active?.hdTuningURL, tuning.standardizedFileURL)
        let missing = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".tc")
        let invalid = await external([missing], to: router)
        XCTAssertFalse(invalid)
        XCTAssertEqual(active?.hdTuningURL, tuning.standardizedFileURL)
        XCTAssertNotNil(active?.hdTuning)
        XCTAssertEqual(openCount, 1)
    }

    private func makeRFDocument() throws -> URL {
        let url = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString + ".rfmap")
        let payload = currentRFSchemaPayload([
            "unitsSpikeCounts": [[[[1.0]]]],
            "unitsSpikeCountsSize": [1, 1, 1, 1],
            "unitPool": [22], "xPositions": [0.0], "yPositions": [0.0],
            "timeBinEdges": [0.0, 0.1],
        ], occupancyTimeSec: 0.1, occupancyTimeSecSize: [1, 1])
        try JSONSerialization.data(withJSONObject: payload).write(to: url)
        return url
    }
}
