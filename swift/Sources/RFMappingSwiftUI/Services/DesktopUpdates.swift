import AppKit
import SwiftUI

@MainActor
final class DesktopUpdates: ObservableObject {
    static let shared = DesktopUpdates()
    private let bundle = Bundle.main.bundleURL
    private static let preference = "automaticallyUpdateViewer"
    @Published private var checking = false
    var checkLabel: String { checking ? "Checking for Updates…" : "Check for Updates…" }
    private var manualRequested = false
    private var pending: String?
    private var installOnQuit = false
    private var restart = false
    private var offer: NSAlert?

    var available: Bool {
        Bundle.main.bundleIdentifier == "org.local.rfmapping.viewer.swift" && bundle.pathExtension == "app"
    }

    @Published var enabled: Bool {
        didSet {
            UserDefaults.standard.set(enabled, forKey: Self.preference)
            if enabled {
                check()
            } else {
                pending = nil
                installOnQuit = false
                if let window = offer?.window, let parent = window.sheetParent { parent.endSheet(window) }
            }
        }
    }

    private init() {
        enabled = UserDefaults.standard.object(forKey: Self.preference) as? Bool ?? true
    }

    private var helper: URL { bundle.appendingPathComponent("Contents/MacOS/RFMapUpdater") }

    nonisolated private static func run(_ helper: URL, _ args: [String]) throws -> (Int32, String) {
        let process = Process()
        process.executableURL = helper
        process.arguments = args
        let pipe = Pipe()
        process.standardOutput = pipe
        process.standardError = pipe
        try process.run()
        let output = pipe.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        return (process.terminationStatus, String(decoding: output, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines))
    }

    func check(manual: Bool = false) {
        guard available, manual || enabled else { return }
        if let offer { offer.window.makeKeyAndOrderFront(nil); return }
        if checking { manualRequested = manualRequested || manual; return }
        checking = true
        let helper = self.helper
        let arguments = [manual ? "manual" : "check", bundle.path]
        Task {
            let (status, output): (Int32, String)
            do {
                (status, output) = try await Task.detached(priority: .utility) {
                    try Self.run(helper, arguments)
                }.value
            } catch {
                (status, output) = (1, error.localizedDescription)
            }
            checking = false
            let requested = manualRequested
            manualRequested = false
            if requested && !manual && status != 2 && (status != 0 || output.isEmpty) {
                check(manual: true)
                return
            }
            guard manual || requested || enabled else { return }
            if status == 0 && !output.isEmpty {
                showOffer(output, automatic: !manual && !requested)
            } else if manual || requested || status == 2 {
                showMessage(status == 0 ? "RF Map Viewer is up to date." : output)
            }
        }
    }

    private func showMessage(_ message: String) {
        let alert = NSAlert()
        alert.messageText = "Software Update"
        alert.informativeText = message
        alert.runModal()
    }

    private func showOffer(_ version: String, automatic: Bool) {
        installOnQuit = automatic || (pending == version && installOnQuit)
        pending = version
        let alert = NSAlert()
        offer = alert
        alert.messageText = "RF Map Viewer \(version) is ready to install."
        if installOnQuit { alert.informativeText = "The update will install when you quit." }
        alert.addButton(withTitle: "Update Now")
        alert.addButton(withTitle: "Update on Quit")
        alert.addButton(withTitle: "Skip This Version")
        let respond: (NSApplication.ModalResponse) -> Void = { [self] response in
            offer = nil
            guard pending == version else { return }
            switch response {
            case .alertFirstButtonReturn:
                restart = true
                NSApp.terminate(nil)
                restart = false
            case .alertSecondButtonReturn:
                installOnQuit = true
            case .alertThirdButtonReturn:
                pending = nil
                installOnQuit = false
                do {
                    let (status, output) = try Self.run(helper, ["skip", bundle.path, version])
                    if status != 0 { showMessage(output) }
                } catch { NSApp.presentError(error) }
            default:
                break
            }
        }
        if let window = NSApp.keyWindow {
            alert.beginSheetModal(for: window, completionHandler: respond)
        } else {
            respond(alert.runModal())
        }
    }

    private func launch(_ arguments: [String]) {
        let process = Process()
        process.executableURL = helper
        process.arguments = arguments
        do { try process.run() } catch { NSApp.presentError(error) }
    }

    func willTerminate() {
        guard let pending, installOnQuit || restart else { return }
        launch(["install", bundle.path, pending, String(ProcessInfo.processInfo.processIdentifier), restart ? "restart" : "quit"])
    }
}
