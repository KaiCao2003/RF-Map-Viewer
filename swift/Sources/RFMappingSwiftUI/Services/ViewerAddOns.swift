import AppKit
import CryptoKit
import SwiftUI

private func addOnError(_ message: String) -> RFMappingError { .invalidData(message) }

struct ViewerAddOn: Codable, Identifiable, Equatable {
    let id: String
    let name: String
    let description: String
    let version: String
    let asset: String
    let sha256: String

    var valid: Bool {
        id.range(of: #"^[a-z][a-z0-9_]*$"#, options: .regularExpression) != nil
            && AddOnRepository.isVersion(version)
            && asset == "\(id)-\(version).zip" && !name.isEmpty
            && sha256.range(of: #"^[0-9a-f]{64}$"#, options: .regularExpression) != nil
    }
}

struct AddOnRepository {
    struct Release: Decodable {
        struct Asset: Decodable {
            let name: String
            let size: Int64
            let digest: String?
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
            throw addOnError("GitHub returned HTTP \(code).")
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

    static func catalog() async throws -> (String, [ViewerAddOn]) {
        let release = try await latest(prefix: "addons-v") { release, _ in
            release.assets.contains { $0.name == "addons.json" }
        }
        let payload = try await data(downloads.appendingPathComponent(release.tag_name + "/addons.json"))
        let catalog = try JSONDecoder().decode(Catalog.self, from: payload)
        let items = catalog.addons
        let assets = Set(release.assets.map(\.name))
        guard catalog.schema == 1, items.allSatisfy({ $0.valid && assets.contains($0.asset) }),
              Set(items.map(\.id)).count == items.count else {
            throw addOnError("GitHub returned an incompatible add-on catalog.")
        }
        return (release.tag_name, items)
    }

    static func runtimeAsset() async throws -> (Release, Release.Asset) {
        func archive(_ version: String) -> String { "RF_Map_Viewer-python-\(version)-full-macos-arm64.zip" }
        let release = try await latest(prefix: "python-v", minimumVersion: minimumRuntime) { release, version in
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

private func hashHex(_ digest: SHA256.Digest) -> String {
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

    func install(_ item: ViewerAddOn, zip: Data) throws {
        guard item.valid, hashHex(SHA256.hash(data: zip)) == item.sha256 else {
            throw addOnError("The add-on checksum does not match its GitHub release.")
        }
        let directory = root.appendingPathComponent(item.id)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        try zip.write(to: directory.appendingPathComponent(item.asset), options: .atomic)
        try JSONEncoder().encode(item).write(to: directory.appendingPathComponent("installed.json"), options: .atomic)
    }
}

private func runTool(_ path: String, _ arguments: [String]) throws -> Data {
    let process = Process()
    process.executableURL = URL(fileURLWithPath: path)
    process.arguments = arguments
    let output = Pipe()
    process.standardOutput = output
    process.standardError = output
    try process.run()
    let bytes = output.fileHandleForReading.readDataToEndOfFile()
    process.waitUntilExit()
    guard process.terminationStatus == 0 else {
        throw addOnError("\(URL(fileURLWithPath: path).lastPathComponent) failed. \(String(decoding: bytes, as: UTF8.self))")
    }
    return bytes
}

@MainActor
final class ViewerAddOns: ObservableObject {
    static let shared = ViewerAddOns()
    let files = AddOnFiles()
    @Published private(set) var installed: [String: ViewerAddOn] = [:]
    @Published private(set) var catalog: [ViewerAddOn] = []
    @Published private(set) var busy: String?
    @Published private(set) var message: String?
    private var releaseTag: String?

    init() { installed = files.installed() }

    func refresh() async {
        guard busy == nil else { return }
        busy = "Checking GitHub…"
        defer { busy = nil }
        installed = files.installed()
        do {
            let (tag, items) = try await AddOnRepository.catalog()
            releaseTag = tag
            catalog = items
            message = nil
        } catch { message = error.localizedDescription }
    }

    func install(_ item: ViewerAddOn) async {
        guard busy == nil, let releaseTag else { return }
        busy = "Installing \(item.name)…"
        defer { busy = nil }
        do {
            let url = AddOnRepository.downloads.appendingPathComponent(releaseTag + "/" + item.asset)
            try files.install(item, zip: try await AddOnRepository.data(url))
            installed = files.installed()
            message = nil
        } catch { message = error.localizedDescription }
    }

    func remove(_ item: ViewerAddOn) {
        do {
            try FileManager.default.removeItem(at: files.root.appendingPathComponent(item.id))
            installed = files.installed()
            message = nil
        } catch { message = error.localizedDescription }
    }

    func reloadInstalled() {
        let current = files.installed()
        if current != installed { installed = current }
    }

    private static let bundleID = "org.local.rfmapping.viewer"
    private var runtimeDirectory: URL { files.root.deletingLastPathComponent().appendingPathComponent("Runtime") }

    nonisolated private static func runtimeExecutable(at url: URL) -> URL? {
        guard let bundle = Bundle(url: url), bundle.bundleIdentifier == "org.local.rfmapping.viewer",
              let version = bundle.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String,
              AddOnRepository.isVersion(version),
              version.compare(AddOnRepository.minimumRuntime, options: .numeric) != .orderedAscending,
              let executable = bundle.executableURL, FileManager.default.isExecutableFile(atPath: executable.path) else { return nil }
        return executable
    }

    private func existingRuntime() -> URL? {
        let local = runtimeDirectory.appendingPathComponent("RF Map Viewer.app")
        let existing = NSWorkspace.shared.urlForApplication(withBundleIdentifier: Self.bundleID)
        return [existing, local].compactMap { $0 }.compactMap { Self.runtimeExecutable(at: $0) }.first
    }

    private func prepareRuntime(showProgress: () -> Void) async throws -> URL? {
        if let executable = existingRuntime() { return executable }
        let (release, asset) = try await AddOnRepository.runtimeAsset()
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
            guard let executable = Self.runtimeExecutable(at: app),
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

    func launch(_ item: ViewerAddOn, arguments: [String], showProgress: () -> Void, onExit: @escaping @MainActor () -> Void) async {
        guard busy == nil else { return }
        busy = "Opening \(item.name)…"
        defer { busy = nil }
        do {
            guard let executable = try await prepareRuntime(showProgress: showProgress) else { return }
            let process = Process()
            process.executableURL = executable
            process.arguments = ["--utility", item.id] + arguments
            process.terminationHandler = { _ in Task { @MainActor in onExit() } }
            try process.run()
        } catch {
            NSApp.presentError(error)
        }
    }
}
