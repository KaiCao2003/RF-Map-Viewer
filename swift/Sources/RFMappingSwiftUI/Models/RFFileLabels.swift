import CryptoKit
import Foundation

/// File Labels combines embedded metadata with already-loaded companions.
struct RFFileLabels {
    static func automatic(data: RFMappingData, geometry: ProbeGeometry?, waveform: WaveformArtifactStore?) -> [String] {
        let metadata = data.metadata
        var probe = text(metadata["probe"] ?? metadata["probeNumber"])?
            .firstMatch(of: #/(?i)^(?:probe[ _-]*)?([a-z]|[0-9]+)$/#).map { String($0.1).uppercased() }
        let shankValue = metadata["shankIds"] ?? metadata["shankId"] ?? metadata["shankNumber"]
        var shanks = Set<Int>()
        if case .array(let items) = shankValue {
            shanks = Set(items.compactMap { text($0).flatMap(Int.init) })
        } else if let shank = text(shankValue).flatMap(Int.init) {
            shanks.insert(shank)
        }
        for component in data.url.deletingPathExtension().pathComponents.reversed() {
            if probe == nil, let match = component.firstMatch(of: #/(?i)(?:^|[^a-z0-9])probe[ _-]*([a-z]|[0-9]+)(?![a-z0-9])/#) {
                probe = String(match.1).uppercased()
            }
            if shanks.isEmpty {
                shanks = Set(component.matches(of: #/(?i)(?:^|[^a-z0-9])shank[ _-]*([0-9]+)(?![a-z0-9])/#).compactMap { Int($0.1) })
            }
        }
        if probe == nil, let name = HDTuningDiscovery.probeName(forRFURL: data.url) ?? geometry?.probeName {
            probe = name.replacingOccurrences(of: "Probe", with: "", options: [.anchored, .caseInsensitive])
        }
        if shanks.isEmpty { shanks = Set(geometry?.channels.map(\.shankID) ?? []) }
        if shanks.isEmpty { shanks = Set(waveform?.channels.map(\.shankID) ?? []) }
        var labels = probe.map { ["Probe " + $0] } ?? []
        if !shanks.isEmpty {
            labels.append((shanks.count == 1 ? "Shank " : "Shanks ") + shanks.sorted().map(String.init).joined(separator: ", "))
        }
        return labels
    }

    static func embedded(in data: RFMappingData) throws -> [String]? {
        guard let field = data.metadata["rfmapFileLabels"] else { return nil }
        let invalid = RFMappingError.invalidData("The embedded file labels are not an array of strings.")
        guard case .array(let values) = field else { throw invalid }
        return try values.map {
            guard case .string(let label) = $0 else { throw invalid }
            return label
        }
    }

    static func normalized(_ text: String) -> [String] {
        var seen = Set<String>()
        return text.split(whereSeparator: \.isNewline).compactMap { line in
            let label = line.trimmingCharacters(in: .whitespaces)
            return !label.isEmpty && seen.insert(label).inserted ? label : nil
        }
    }

    static func labels(data: RFMappingData, geometry: ProbeGeometry?, waveform: WaveformArtifactStore?, legacy: [String]) -> [String] {
        var labels = automatic(data: data, geometry: geometry, waveform: waveform)
        let custom = (try? embedded(in: data)) ?? (data.metadata["rfmapFileLabels"] == nil ? legacy : [])
        for label in custom where !labels.contains(label) { labels.append(label) }
        return labels
    }

    /// Pre-embedded labels used the SHA-256 of the canonical document path.
    static func legacyLabels(for source: URL, directory: URL) throws -> [String] {
        let path = source.standardizedFileURL.resolvingSymlinksInPath().path
        let name = hashHex(SHA256.hash(data: Data(path.utf8))) + ".json"
        do {
            let bytes = try Data(contentsOf: directory.appendingPathComponent(name))
            return try JSONDecoder().decode([String].self, from: bytes)
        } catch CocoaError.fileReadNoSuchFile {
            return []
        }
    }

    private static func text(_ item: RFMapJSONValue?) -> String? {
        switch item {
        case .string(let text): return text
        case .number(let n): return Int(exactly: n).map(String.init)
        default: return nil
        }
    }
}
