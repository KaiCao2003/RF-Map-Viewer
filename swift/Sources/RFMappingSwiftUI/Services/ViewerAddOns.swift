import AppKit
import CryptoKit
import SwiftUI
import UniformTypeIdentifiers

func addOnError(_ message: String) -> RFMappingError { .invalidData(message) }

struct ViewerAddOn: Codable, Identifiable, Equatable {
    let id: String
    let name: String
    let description: String
    let version: String
    let asset: String
    let sha256: String

    var api_version: Int? = nil
    var contributes: [String]? = nil
    var source_url: String? = nil
    var download_url: String? = nil
    var install_message: String? = nil
    var symbol: String? = nil
    var tint: String? = nil
    var shortcut: String? = nil
    var output_enabled: Bool? = nil

    var capabilities: [String] { contributes ?? ["command"] }
    var shortcutKey: Character? {
        guard compatible, capabilities.contains("command"), (api_version ?? 0) >= 4,
              let shortcut, shortcut.hasPrefix("Primary+"),
              let key = shortcut.last, "BDGIJKLU".contains(key),
              shortcut == "Primary+" + String(key) else { return nil }
        return Character(key.lowercased())
    }

    static func shortcuts(for commands: [ViewerAddOn]) -> [String: Character] {
        let keys = Dictionary(grouping: commands, by: \.shortcutKey)
        var shortcuts: [String: Character] = [:]
        for (key, matches) in keys where matches.count == 1 {
            shortcuts[matches[0].id] = key
        }
        return shortcuts
    }
    var isOutputProvider: Bool { compatible && output_enabled != false && capabilities.contains("output_workspace") }
    var origin: String {
        guard let source_url, !AddOnRepository.officialURLs.contains(where: { $0.absoluteString == source_url }) else { return "" }
        return source_url
    }
    var installationWarning: String? {
        if let install_message, !install_message.isEmpty { return install_message }
        guard id == "file_labels", origin.isEmpty else { return nil }
        return "Back up your RF file before saving labels. Saving changes the file itself. Removing the add-on leaves those changes in place. Without a backup, you’ll need to run the analysis again to recover the original."
    }
    var requiresUpdate: Bool {
        version == "1.0.0" && (id == "window_sync" || id == "advanced_output")
    }
    var minimumRuntime: String {
        switch api_version ?? 0 {
        case 7...: return "1.12.8"
        case 2...: return "1.12.7"
        default: return AddOnRepository.minimumRuntime
        }
    }
    var compatible: Bool {
        let api = api_version ?? 0
        if requiresUpdate { return false }
        if api == 0 { return capabilities == ["command"] }
        return (1...7).contains(api) && !capabilities.isEmpty
            && Set(capabilities).isSubset(of: ["command", "workspace", "file_labels", "output_workspace"])
            && (!capabilities.contains("workspace") || api >= 3)
            && (!capabilities.contains("output_workspace") || api >= 6)
    }

    var valid: Bool {
        id.range(of: #"^[a-z][a-z0-9_]*$"#, options: .regularExpression) != nil
            && AddOnRepository.isVersion(version)
            && asset == "\(id)-\(version).zip" && !name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            && (api_version ?? 0) >= 0 && !capabilities.isEmpty && !capabilities.contains("")
            && Set(capabilities).count == capabilities.count
            && sha256.range(of: #"^[0-9a-f]{64}$"#, options: .regularExpression) != nil
    }
}

struct AddOnRepository {
    struct Release: Decodable {
        struct Asset: Decodable {
            let name: String
            let size: Int64
            let digest: String?
            let state: String?
            var uploaded: Bool { state == nil || state == "uploaded" }
        }

        let tag_name: String
        let draft: Bool
        let prerelease: Bool
        let assets: [Asset]
    }

    private struct TagReference: Decodable {
        let ref: String
    }

    struct Catalog: Decodable {
        let schema: Int
        let addons: [ViewerAddOn]
    }

    static let officialSource = URL(string: "https://research.kaicao.me/static/rfmapping/addons-api7.json")!
    static let compatibilitySource = URL(string: "https://research.kaicao.me/static/rfmapping/addon_list.json")!
    static let officialURLs = [officialSource, compatibilitySource]
    static let developerGuide = URL(string: "https://github.com/KaiCao2003/RF-Map-Viewer/blob/5e69b3423d52f7c8a4a0a081af05d49669640c7f/contracts/python-addons.md#build-and-try-your-first-add-on")!
    static let api = URL(string: "https://api.github.com/repos/KaiCao2003/RF-Map-Viewer")!
    static let downloads = URL(string: "https://github.com/KaiCao2003/RF-Map-Viewer/releases/download")!
    static let minimumRuntime = "1.11.19"

    static func isVersion(_ value: String) -> Bool {
        value.range(of: #"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$"#,
                    options: .regularExpression) != nil
    }

    static func data(_ url: URL) async throws -> Data {
        let (data, response) = try await URLSession.shared.data(from: url)
        try check(response)
        return data
    }

    static func check(_ response: URLResponse) throws {
        guard let http = response as? HTTPURLResponse, http.statusCode == 200 else {
            let code = (response as? HTTPURLResponse)?.statusCode ?? 0
            throw URLError(.badServerResponse, userInfo: [NSLocalizedDescriptionKey: "The server returned HTTP \(code)."])
        }
    }

    static func latest(
        prefix: String, minimumVersion: String? = nil,
        fetch: (URL) async throws -> (Data, URLResponse) = { url in
            try await URLSession.shared.data(for: URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData))
        },
        accepting: (Release, String) -> Bool
    ) async throws -> Release {
        let refPrefix = "refs/tags/" + prefix
        let (refsData, refsResponse) = try await fetch(api.appendingPathComponent("git/matching-refs/tags/" + prefix))
        try check(refsResponse)
        let refs = try JSONDecoder().decode([TagReference].self, from: refsData)
        let versions = refs.compactMap { item -> String? in
            guard item.ref.hasPrefix(refPrefix) else { return nil }
            let version = String(item.ref.dropFirst(refPrefix.count))
            guard isVersion(version) else { return nil }
            if let minimumVersion, version.compare(minimumVersion, options: .numeric) == .orderedAscending {
                return nil
            }
            return version
        }.sorted { $0.compare($1, options: .numeric) == .orderedDescending }

        for version in versions {
            let tag = prefix + version
            let (bytes, response) = try await fetch(api.appendingPathComponent("releases/tags/" + tag))
            // A git tag can precede the public release while its builds are running.
            if (response as? HTTPURLResponse)?.statusCode == 404 { continue }
            try check(response)
            let release = try JSONDecoder().decode(Release.self, from: bytes)
            if release.tag_name == tag, !release.draft, !release.prerelease, accepting(release, version) {
                return release
            }
        }
        throw addOnError("No compatible \(prefix.dropLast(2)) release is available on GitHub.")
    }

    static func catalogIndex(in release: Release) -> (name: String, schema: Int)? {
        // During publication a compatibility index may finish uploading before the current one.
        for (name, schema) in [("addons-api7.json", 3), ("addons-v3.json", 3), ("addons-v2.json", 2), ("addons.json", 1)] {
            if let asset = release.assets.first(where: { $0.name == name }) {
                return asset.uploaded ? (name, schema) : nil
            }
        }
        return nil
    }

    static func catalog() async throws -> (String, [ViewerAddOn]) {
        let release = try await latest(prefix: "addons-v") { release, _ in
            catalogIndex(in: release) != nil
        }
        guard let index = catalogIndex(in: release) else { throw addOnError("No published catalog is available.") }
        let assets = Set(release.assets.filter(\.uploaded).map(\.name))
        let url = downloads.appendingPathComponent(release.tag_name + "/" + index.name)
        let payload = try await data(url)
        let catalog = try JSONDecoder().decode(Catalog.self, from: payload)
        let items = catalog.addons.map { entry in
            var item = entry
            item.source_url = ""
            item.download_url = nil
            return item
        }
        guard catalog.schema == index.schema, items.allSatisfy({ $0.valid && assets.contains($0.asset) }),
              Set(items.map(\.id)).count == items.count else {
            throw addOnError("GitHub returned an incompatible add-on catalog.")
        }
        return (release.tag_name, items)
    }

    static func desktopCatalog(
        fetch: (URL) async throws -> Data = data,
        github: () async throws -> (String, [ViewerAddOn]) = catalog
    ) async throws -> (String?, [ViewerAddOn]) {
        do {
            return (nil, try decodeSource(await fetch(officialSource), from: officialSource))
        } catch let error as URLError where error.code != .cancelled {
            try Task.checkCancellation()
        }
        do {
            return try await github()
        } catch let error as URLError where error.code != .cancelled {
            try Task.checkCancellation()
            return (nil, try decodeSource(await fetch(compatibilitySource), from: compatibilitySource))
        }
    }

    static func runtimeAsset(minimumVersion: String = minimumRuntime) async throws -> (Release, Release.Asset) {
        func archive(_ version: String) -> String { "RF_Map_Viewer-python-\(version)-full-macos-arm64.zip" }
        let release = try await latest(prefix: "python-v", minimumVersion: minimumVersion) { release, version in
            release.assets.contains { $0.name == archive(version) }
        }
        let version = String(release.tag_name.dropFirst("python-v".count))
        guard let asset = release.assets.first(where: { $0.name == archive(version) }),
              let digest = asset.digest, digest.hasPrefix("sha256:"), digest.count == 71 else {
            throw addOnError("GitHub has not published a checksum for this runtime.")
        }
        return (release, asset)
    }
}

func hashHex(_ digest: SHA256.Digest) -> String {
    digest.map { String(format: "%02x", $0) }.joined()
}

struct AddOnFiles {
    let root: URL

    init(root: URL = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("RF Map Viewer/addons", isDirectory: true)) {
        self.root = root
    }

    func installed() -> [String: ViewerAddOn] {
        var installed: [String: ViewerAddOn] = [:]
        let directories = (try? FileManager.default.contentsOfDirectory(at: root, includingPropertiesForKeys: nil)) ?? []
        for directory in directories {
            let id = directory.lastPathComponent
            if let data = try? Data(contentsOf: directory.appendingPathComponent("installed.json")),
               let receipt = try? JSONDecoder().decode(ViewerAddOn.self, from: data),
               receipt.valid, receipt.id == id,
               FileManager.default.fileExists(atPath: directory.appendingPathComponent(receipt.asset).path) {
                installed[id] = receipt
            }
        }
        return installed
    }

    static func localCatalog(at url: URL) throws -> [ViewerAddOn] {
        let catalog = try JSONDecoder().decode(AddOnRepository.Catalog.self, from: Data(contentsOf: url))
        guard catalog.schema == 3, catalog.addons.allSatisfy(\.valid),
              Set(catalog.addons.map(\.id)).count == catalog.addons.count else {
            throw addOnError("Expected a schema 3 catalog and versioned ZIPs in the same folder.")
        }
        return catalog.addons.map { entry in
            var item = entry
            item.source_url = url.standardizedFileURL.absoluteString
            item.download_url = nil
            return item
        }
    }

    func installLocal(catalog: URL, id: String) throws -> ViewerAddOn {
        guard let item = try Self.localCatalog(at: catalog).first(where: { $0.id == id }) else {
            throw addOnError("The selected catalog does not contain \(id).")
        }
        let url = catalog.deletingLastPathComponent().appendingPathComponent(item.asset)
        try install(item, zip: Data(contentsOf: url))
        return item
    }

    func install(_ item: ViewerAddOn, zip: Data) throws {
        guard item.valid, item.compatible, hashHex(SHA256.hash(data: zip)) == item.sha256 else {
            throw addOnError("The package is incompatible or its SHA-256 does not match this catalog.")
        }
        try AddOnProfile(root: root).transaction { _ in
            var receipt = item
            receipt.output_enabled = nil
            if let current = installed()[item.id] {
                receipt.output_enabled = current.output_enabled
                guard item.origin == current.origin else { throw addOnError("This add-on is installed from another source.") }
                guard current.version.compare(item.version, options: .numeric) != .orderedDescending,
                      current.version != item.version || current.sha256 == item.sha256 else {
                    throw addOnError("Replacing an installed package requires a newer version.")
                }
            }
            let directory = root.appendingPathComponent(item.id)
            try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
            try zip.write(to: directory.appendingPathComponent(item.asset), options: .atomic)
            try JSONEncoder().encode(receipt).write(to: directory.appendingPathComponent("installed.json"), options: .atomic)
        }
    }

    func setOutputEnabled(_ enabled: Bool, for item: ViewerAddOn) throws {
        try AddOnProfile(root: root).transaction { _ in
            guard installed()[item.id] == item, item.capabilities.contains("output_workspace") else {
                throw addOnError("The output workspace changed. Refresh Add-ons.")
            }
            var receipt = item
            receipt.output_enabled = enabled
            let directory = root.appendingPathComponent(item.id)
            try JSONEncoder().encode(receipt).write(to: directory.appendingPathComponent("installed.json"), options: .atomic)
        }
    }

    func remove(_ item: ViewerAddOn) throws {
        try AddOnProfile(root: root).transaction { _ in
            guard installed()[item.id] == item else { throw addOnError("The installed package changed. Refresh Add-ons.") }
            let directory = root.appendingPathComponent(item.id)
            try FileManager.default.removeItem(at: directory.appendingPathComponent("installed.json"))
            for url in try FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil)
                where url.lastPathComponent.hasPrefix(item.id + "-") && url.pathExtension == "zip" {
                try FileManager.default.removeItem(at: url)
            }
        }
    }
}

func runTool(_ path: String, _ arguments: [String], maximumBytes: Int? = nil) throws -> Data {
    let process = Process()
    process.executableURL = URL(fileURLWithPath: path)
    process.arguments = arguments
    let output = Pipe()
    process.standardOutput = output
    process.standardError = output
    try process.run()
    var bytes = Data()
    while let chunk = try output.fileHandleForReading.read(upToCount: 16 * 1024), !chunk.isEmpty {
        if let maximumBytes, bytes.count + chunk.count > maximumBytes {
            output.fileHandleForReading.closeFile()
            process.terminate()
            process.waitUntilExit()
            throw addOnError("The add-on manifest exceeds its size limit.")
        }
        bytes.append(chunk)
    }
    process.waitUntilExit()
    guard process.terminationStatus == 0 else {
        throw addOnError("\(URL(fileURLWithPath: path).lastPathComponent) failed. \(String(decoding: bytes, as: UTF8.self))")
    }
    return bytes
}

@MainActor
final class ViewerAddOns: ObservableObject {
    static let shared = ViewerAddOns()
    let files: AddOnFiles
    @Published private(set) var installed: [String: ViewerAddOn] = [:]
    @Published private(set) var catalog: [ViewerAddOn] = []
    @Published private(set) var busy: String?
    @Published private(set) var message: String?
    private var releaseTag: String?
    @Published private(set) var sources: [URL] = []
    @Published private(set) var source: URL = AddOnRepository.officialSource

    var installedCommands: [ViewerAddOn] {
        installed.values.filter { $0.compatible && $0.capabilities.contains("command") }
            .sorted { $0.name.localizedStandardCompare($1.name) == .orderedAscending }
    }

    func isEnabled(_ id: String) -> Bool { installed[id]?.compatible == true }

    init(files: AddOnFiles = AddOnFiles()) {
        self.files = files
        installed = files.installed()
        do { sources = try AddOnProfile(root: files.root).sources() }
        catch { message = error.localizedDescription }
    }

    func refresh() async { await selectSource(source) }

    func selectSource(_ selected: URL, subscribe: Bool = false) async {
        guard busy == nil else { return }
        busy = "Loading add-ons…"
        defer { busy = nil }
        installed = files.installed()
        do {
            let items: [ViewerAddOn]
            var tag: String?
            if selected.isFileURL {
                items = try AddOnFiles.localCatalog(at: selected)
            } else if AddOnRepository.officialURLs.contains(selected) {
                (tag, items) = try await AddOnRepository.desktopCatalog()
            } else {
                items = try AddOnRepository.decodeSource(await AddOnRepository.data(selected), from: selected)
            }
            let official = AddOnRepository.officialURLs.contains(selected)
            if subscribe && !official {
                let profile = AddOnProfile(root: files.root)
                try profile.subscription(selected, add: true)
                sources = try profile.sources()
            }
            source = official ? AddOnRepository.officialSource : selected
            releaseTag = tag
            catalog = items
            message = nil
        } catch { message = error.localizedDescription }
    }

    func removeSource() async {
        guard busy == nil, source != AddOnRepository.officialSource else { return }
        do {
            let profile = AddOnProfile(root: files.root)
            try profile.subscription(source, add: false)
            sources = try profile.sources()
            source = AddOnRepository.officialSource
            catalog = []
            releaseTag = nil
            await refresh()
        } catch { message = error.localizedDescription }
    }

    func install(_ item: ViewerAddOn) async {
        guard busy == nil, item.compatible else { return }
        busy = "Installing \(item.name)…"
        defer { busy = nil }
        do {
            guard source == AddOnRepository.officialSource ? item.origin.isEmpty : item.origin == source.absoluteString else {
                throw addOnError("The selected catalog changed. Select the package again.")
            }
            let url: URL
            if source.isFileURL {
                url = source.deletingLastPathComponent().appendingPathComponent(item.asset)
            } else if let location = item.download_url, !location.isEmpty {
                url = try AddOnRepository.sourceURL(location)
            } else if let releaseTag {
                url = AddOnRepository.downloads.appendingPathComponent(releaseTag + "/" + item.asset)
            } else { throw addOnError("Refresh the catalog before installing this add-on.") }
            let archive = url.isFileURL ? try Data(contentsOf: url, options: .mappedIfSafe) : try await AddOnRepository.data(url)
            try files.install(item, zip: archive)
            installed = files.installed()
            message = nil
        } catch { message = error.localizedDescription }
    }

    func setOutputEnabled(_ enabled: Bool, for item: ViewerAddOn) {
        do {
            try files.setOutputEnabled(enabled, for: item)
            installed = files.installed()
            message = nil
        } catch { message = error.localizedDescription }
    }

    func remove(_ item: ViewerAddOn) {
        do {
            try files.remove(item)
            installed = files.installed()
            message = nil
        } catch { message = error.localizedDescription }
    }

    func reloadInstalled() {
        let current = files.installed()
        if current != installed { installed = current }
    }

    private static let bundleID = "org.local.rfmapping.viewer"
    private static let runtimePreference = "RFMappingUtilityRuntimePath"
    private var runtimeDirectory: URL { files.root.deletingLastPathComponent().appendingPathComponent("Runtime") }

    nonisolated static func runtimeExecutable(at url: URL, minimumVersion: String, requiresContext: Bool) -> URL? {
        guard let bundle = Bundle(url: url), bundle.bundleIdentifier == "org.local.rfmapping.viewer",
              let version = bundle.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String,
              AddOnRepository.isVersion(version),
              !requiresContext || (bundle.object(forInfoDictionaryKey: "RFMappingUtilityContextVersion") as? Int ?? 0) >= 1,
              version.compare(minimumVersion, options: .numeric) != .orderedAscending,
              let executable = bundle.executableURL, FileManager.default.isExecutableFile(atPath: executable.path) else { return nil }
        return executable
    }

    private func existingRuntime(minimumVersion: String, requiresContext: Bool) -> URL? {
        let sibling = Bundle.main.bundleURL.deletingLastPathComponent().appendingPathComponent("RF Map Viewer.app")
        let local = runtimeDirectory.appendingPathComponent("RF Map Viewer.app")
        let chosen = UserDefaults.standard.url(forKey: Self.runtimePreference)
        let registered = NSWorkspace.shared.urlsForApplications(withBundleIdentifier: Self.bundleID)
        let candidates = [chosen, sibling, local].compactMap { $0 } + registered
        return candidates.lazy.compactMap {
            Self.runtimeExecutable(at: $0, minimumVersion: minimumVersion, requiresContext: requiresContext)
        }.first
    }

    private func chooseContextRuntime(minimumVersion: String, discoveryError: Error) throws -> URL? {
        let panel = NSOpenPanel()
        panel.title = "Choose a Python RF Map Viewer with native utility support"
        panel.message = "This utility needs a viewer that accepts the native document’s selection. " + discoveryError.localizedDescription
        panel.allowedContentTypes = [.applicationBundle]
        guard panel.runModal() == .OK, let chosen = panel.url else { return nil }
        guard let executable = Self.runtimeExecutable(at: chosen, minimumVersion: minimumVersion, requiresContext: true) else {
            throw addOnError("This app cannot receive a native utility selection. Choose a matching Python RF Map Viewer build.")
        }
        UserDefaults.standard.set(chosen, forKey: Self.runtimePreference)
        return executable
    }

    private func prepareRuntime(minimumVersion: String, requiresContext: Bool, showProgress: () -> Void) async throws -> URL? {
        if let executable = existingRuntime(minimumVersion: minimumVersion, requiresContext: requiresContext) { return executable }
        let release: AddOnRepository.Release
        let asset: AddOnRepository.Release.Asset
        do {
            // The public 1.12.7 release predates the native selection and overlay bridge.
            (release, asset) = try await AddOnRepository.runtimeAsset(minimumVersion: requiresContext ? "1.12.8" : minimumVersion)
        } catch {
            guard requiresContext, !Task.isCancelled else { throw error }
            return try chooseContextRuntime(minimumVersion: minimumVersion, discoveryError: error)
        }
        let alert = NSAlert()
        alert.messageText = "Download the utility runtime?"
        let size = ByteCountFormatter.string(fromByteCount: asset.size, countStyle: .file)
        alert.informativeText = "The installed utilities share a Python viewer runtime (\(size)). It stays in Application Support for offline use."
        alert.addButton(withTitle: "Download")
        alert.addButton(withTitle: "Cancel")
        guard alert.runModal() == .alertFirstButtonReturn else { return nil }
        showProgress()
        busy = "Downloading the utility runtime (\(size))…"
        let url = AddOnRepository.downloads.appendingPathComponent(release.tag_name + "/" + asset.name)
        let (archive, response) = try await URLSession.shared.download(from: url)
        defer { try? FileManager.default.removeItem(at: archive) }
        try AddOnRepository.check(response)
        let directory = runtimeDirectory
        let version = String(release.tag_name.dropFirst("python-v".count))
        return try await Task.detached(priority: .utility) {
            let input = try FileHandle(forReadingFrom: archive)
            defer { try? input.close() }
            var hash = SHA256()
            var size: Int64 = 0
            while let chunk = try input.read(upToCount: 1 << 20), !chunk.isEmpty {
                size += Int64(chunk.count)
                hash.update(data: chunk)
            }
            guard size == asset.size, "sha256:" + hashHex(hash.finalize()) == asset.digest else {
                throw addOnError("The runtime checksum does not match the published release.")
            }
            let manager = FileManager.default
            let stage = directory.appendingPathComponent(UUID().uuidString)
            try manager.createDirectory(at: stage, withIntermediateDirectories: true)
            defer { try? manager.removeItem(at: stage) }
            _ = try runTool("/usr/bin/ditto", ["-x", "-k", archive.path, stage.path])
            let app = stage.appendingPathComponent("RF Map Viewer.app")
            _ = try runTool("/usr/bin/codesign", ["--verify", "--deep", "--strict", app.path])
            guard let executable = Self.runtimeExecutable(at: app, minimumVersion: minimumVersion, requiresContext: requiresContext),
                  Bundle(url: app)?.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String == version else {
                throw addOnError("The downloaded runtime has an unexpected version or bundle identifier.")
            }
            let target = directory.appendingPathComponent(app.lastPathComponent)
            if manager.fileExists(atPath: target.path) {
                _ = try manager.replaceItemAt(target, withItemAt: app)
            } else {
                try manager.moveItem(at: app, to: target)
            }
            return target.appendingPathComponent("Contents/MacOS").appendingPathComponent(executable.lastPathComponent)
        }.value
    }

    func launch(_ item: ViewerAddOn, arguments: [String], environment: [String: String] = [:],
                showProgress: () -> Void, onLaunch: (Process) -> Void,
                onExit: @escaping @MainActor () -> Void) async {
        guard busy == nil else { onExit(); return }
        busy = "Opening \(item.name)…"
        defer { busy = nil }
        do {
            guard item.compatible, item.capabilities.contains("command"), files.installed()[item.id] == item else {
                throw addOnError("The installed utility changed. Select it again from Utilities.")
            }
            let minimum = item.minimumRuntime
            let requiresContext = (item.api_version ?? 0) >= 6
                || (item.capabilities.contains("workspace") && environment["RF_MAPPING_UTILITY_UNIT_ID"] != nil)
                || environment["RF_MAPPING_OVERLAY_CHANNEL"] != nil
            guard let executable = try await prepareRuntime(minimumVersion: minimum, requiresContext: requiresContext, showProgress: showProgress) else { onExit(); return }
            // The owning document may have closed during a runtime download.
            if let channel = environment["RF_MAPPING_OVERLAY_CHANNEL"],
               !FileManager.default.fileExists(atPath: channel + "/selection.json") {
                onExit()
                return
            }
            let process = Process()
            process.executableURL = executable
            process.environment = ProcessInfo.processInfo.environment.merging(environment) { _, override in override }
            process.arguments = ["--utility", item.id] + arguments
            process.terminationHandler = { _ in Task { @MainActor in onExit() } }
            try process.run()
            onLaunch(process)
        } catch {
            onExit()
            NSApp.presentError(error)
        }
    }
}
