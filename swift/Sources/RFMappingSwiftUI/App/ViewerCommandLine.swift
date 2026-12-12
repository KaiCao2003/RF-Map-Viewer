import Foundation
import SwiftUI

struct ViewerLaunchRequest: Equatable {
    var rf: URL?
    var utility: String?
    var probe: URL?
    var channels: URL?
    var tuning: URL?

    func attach(to store: RFMappingStore) -> Bool {
        if let probe, !store.setProbePositionsURL(probe, channels: channels) { return false }
        if let tuning, !store.setHDTuningURL(tuning) { return false }
        return true
    }
}

enum ViewerCommand: Equatable {
    case show(ViewerLaunchRequest)
    case install(URL, String)
    case check(URL)
    case help

    static let usage = """
    RFMappingSwiftUI [RECORDING.rfmap]
    RFMappingSwiftUI --utility ID [--rf RECORDING] [--probe POSITIONS [--channels CHANNELS]] [--tuning CURVES]
    RFMappingSwiftUI --install-addon CATALOG.json ID
    RFMappingSwiftUI --self-test RECORDING
    Companion options apply to the ROI utility.
    """

    static func parse(_ arguments: [String]) throws -> Self {
        var args = arguments[...]
        var request = ViewerLaunchRequest()
        var explicitRF = false
        func value(for key: String) throws -> String {
            guard let text = args.popFirst(), !text.isEmpty, !text.hasPrefix("--") else {
                throw RFMappingError.invalidData("Missing value for \(key).")
            }
            return text
        }
        func path(_ text: String) -> URL {
            URL(fileURLWithPath: (text as NSString).expandingTildeInPath).standardizedFileURL
        }
        while let key = args.popFirst() {
            switch key {
            case "--help", "-h": return .help
            case "--install-addon" where request == ViewerLaunchRequest() && args.count == 2:
                return .install(path(try value(for: key)), try value(for: key))
            case "--self-test" where request == ViewerLaunchRequest() && args.count == 1:
                return .check(path(try value(for: key)))
            case "--utility": request.utility = try value(for: key)
            case "--rf" where request.rf == nil:
                request.rf = path(try value(for: key))
                explicitRF = true
            case "--probe": request.probe = path(try value(for: key))
            case "--channels": request.channels = path(try value(for: key))
            case "--tuning": request.tuning = path(try value(for: key))
            case _ where key.hasPrefix("-psn_"): continue
            case _ where key.hasPrefix("-") && !key.hasPrefix("--"):
                // Launch Services and Xcode pass user-default overrides as -key value.
                if let next = args.first, !next.hasPrefix("-") { args.removeFirst() }
            default:
                guard !key.hasPrefix("-"), request.rf == nil else { throw RFMappingError.invalidData(usage) }
                request.rf = path(key)
            }
        }
        if explicitRF && request.utility == nil {
            throw RFMappingError.invalidData("Use --rf with --utility, or pass a recording path directly.")
        }
        if let rf = request.rf, !RFMappingFileTypes.isRFMappingURL(rf) {
            throw RFMappingError.invalidData("Open a .rfmap or .json RF recording first.")
        }
        if let id = request.utility, ["roi", "file_labels", "detect_rf", "fast_switch", "window_sync"].contains(id), request.rf == nil {
            throw RFMappingError.invalidData("Use --utility \(id) with an RF recording.")
        }
        if request.probe != nil || request.tuning != nil || request.channels != nil {
            guard request.utility == "roi", request.rf != nil else {
                throw RFMappingError.invalidData("ROI companion options require --utility roi --rf RECORDING.")
            }
            if request.channels != nil && request.probe == nil { throw RFMappingError.invalidData("--channels requires --probe.") }
        }
        return .show(request)
    }

    static func checkRecording(_ url: URL) async throws -> String {
        let data = try RFMappingData(url: url)
        // Read and validate every indexed member without retaining the full recording.
        for index in data.unitPool.indices where !data.isUnitCached(index) {
            _ = try await data.loadUnit(at: index)
        }
        return "Validated \(data.nUnits) units, \(data.nY) × \(data.nX) positions and \(data.nBins) time bins."
    }
}

package enum ViewerCommandLine {
    @MainActor
    package static func run() async {
        do {
            switch try ViewerCommand.parse(Array(CommandLine.arguments.dropFirst())) {
            case .help: print(ViewerCommand.usage)
            case .check(let url): print(try await ViewerCommand.checkRecording(url))
            case .install(let catalog, let id):
                let item = try AddOnFiles().installLocal(catalog: catalog, id: id)
                print("Installed \(item.name) \(item.version).")
            case .show(let request):
                if let rf = request.rf, !FileManager.default.fileExists(atPath: rf.path) {
                    throw RFMappingError.invalidData("RF mapping file not found at \(rf.path).")
                }
                if let id = request.utility, !ViewerAddOns.shared.installedCommands.contains(where: { $0.id == id }) {
                    throw addOnError("Install a compatible \(id) command before launching it.")
                }
                WindowRouter.shared.launchRequest = request
                RFMappingSwiftUIApp.main()
            }
        } catch {
            FileHandle.standardError.write(Data((error.localizedDescription + "\n").utf8))
            exit(1)
        }
    }
}
