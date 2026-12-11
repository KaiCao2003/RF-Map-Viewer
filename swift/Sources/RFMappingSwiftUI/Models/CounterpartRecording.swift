import Foundation

/// A comparable ON/OFF export identity, keeping probe, recording, geometry and binning.
struct CounterpartRecording {
    enum Condition: String {
        case on = "ON", off = "OFF"
        var opposite: Self { self == .on ? .off : .on }
    }

    let key: [String]
    let condition: Condition
    let probe: String?
    let shank: String?

    private static let root = try! NSRegularExpression(pattern: #"^(rfmapping(?:_cw)?)(?:_(on|off|gray))?$"#, options: .caseInsensitive)
    private static let signal = try! NSRegularExpression(pattern: #"(?<![a-z0-9])(on|off|gray)(?![a-z0-9])"#, options: .caseInsensitive)
    private static let organized = try! NSRegularExpression(pattern: #"^(regular|rotation(?:_30)?|egocentric(?:_30)?|allocentric_pixelbins(?:_30)?|free_moving|bar_\d+(?:\.\d+)?deg)_(\d{6}_\d+)$"#)
    private static let flat = try! NSRegularExpression(pattern: #"^(regular|rotation(?:_30)?|egocentric(?:_30)?|allocentric_pixelbins(?:_30)?)_unitsSpikeCounts_(\d{6}_\d+)(.*)$"#)
    private static let flatBar = try! NSRegularExpression(pattern: #"^_vertical_bar_pooled_bin(\d+(?:\.\d+)?deg)$"#)

    private static func captures(_ pattern: NSRegularExpression, in text: String) -> [String]? {
        guard let match = pattern.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)) else { return nil }
        return (0..<match.numberOfRanges).map { i in
            Range(match.range(at: i), in: text).map { String(text[$0]) } ?? ""
        }
    }

    init?(url: URL, metadata: [String: RFMapJSONValue]) {
        var path: [String] = []
        var signals: Set<String> = []
        var knownRoot = false
        for part in url.deletingLastPathComponent().pathComponents {
            if let match = Self.captures(Self.root, in: part) {
                path.append(match[1].lowercased())
                knownRoot = true
                if !match[2].isEmpty { signals.insert(match[2].uppercased()) }
            } else if ["ON", "OFF", "GRAY"].contains(part.uppercased()) {
                path.append("")
                signals.insert(part.uppercased())
            } else { path.append(part) }
        }
        let stem = url.deletingPathExtension().lastPathComponent
        let range = NSRange(stem.startIndex..., in: stem)
        for match in Self.signal.matches(in: stem, range: range) {
            if let subrange = Range(match.range, in: stem) { signals.insert(stem[subrange].uppercased()) }
        }
        let stripped = Self.signal.stringByReplacingMatches(in: stem, range: range, withTemplate: "")
            .trimmingCharacters(in: CharacterSet(charactersIn: "._ -"))
        if let lum = metadata["lum"], lum != .null {
            switch lum {
            case .number(1): signals.insert("ON")
            case .number(0): signals.insert("OFF")
            default: return nil
            }
        }
        let flat = Self.captures(Self.flat, in: stripped)
        if signals.isEmpty && (knownRoot || flat != nil) { signals.insert("ON") }
        guard signals.count == 1, let raw = signals.first, let condition = Condition(rawValue: raw) else { return nil }
        self.condition = condition
        if let parts = Self.captures(Self.organized, in: stripped), path.last == parts[1] {
            key = Array(path.dropLast()) + [parts[1], parts[2]]
        } else if let flat {
            if flat[3].isEmpty { key = path + [flat[1], flat[2]] }
            else if flat[1] == "regular", ["free_moving", "_free_moving"].contains(flat[3]) { key = path + ["free_moving", flat[2]] }
            else if flat[1] == "regular", let bar = Self.captures(Self.flatBar, in: flat[3]) { key = path + ["bar_" + bar[1], flat[2]] }
            else { key = path + [stripped] }
        } else { key = path + [stripped] }

        func identifier(_ key: String, _ fallback: String, _ prefix: String) -> String? {
            let value = metadata[key] ?? metadata[fallback]
            let string: String
            switch value {
            case .string(let text): string = text.lowercased()
            case .number(let number): string = NSNumber(value: number).stringValue
            default: return nil
            }
            return string.hasPrefix(prefix)
                ? String(string.dropFirst(prefix.count)).trimmingCharacters(in: CharacterSet(charactersIn: " _-")) : string
        }
        probe = identifier("probe", "probeNumber", "probe")
        shank = identifier("shankId", "shankNumber", "shank")
    }
}

struct FastSwitchAction {
    let title: String
    let target: UUID?
    let detail: String
}

extension DocumentSyncRegistry {
    func counterpart(for owner: UUID) -> FastSwitchAction? {
        guard let source = store(for: owner), let data = source.data,
              let identity = CounterpartRecording(url: data.url, metadata: data.metadata) else { return nil }
        let title = "Switch to " + identity.condition.opposite.rawValue
        func unavailable(_ reason: String) -> FastSwitchAction { FastSwitchAction(title: title, target: nil, detail: reason) }
        let peers = tabs.group(for: owner).map { tabs.members(of: $0.id) }
            ?? Set(NativeDocumentWindows.shared.siblings(of: owner).filter { tabs.group(for: $0) == nil })
        let matches = peers.subtracting([owner]).compactMap { id -> (UUID, CounterpartRecording)? in
            guard let candidate = store(for: id)?.data,
                  let other = CounterpartRecording(url: candidate.url, metadata: candidate.metadata),
                  other.key == identity.key else { return nil }
            return (id, other)
        }
        guard !matches.isEmpty else { return unavailable("Open matching ON and OFF maps in the same tab group.") }
        guard matches.count == 1, let (id, other) = matches.first, other.condition != identity.condition else {
            return unavailable("Keep one copy of each ON/OFF map in this group.")
        }
        if let probe = identity.probe, let otherProbe = other.probe, probe != otherProbe { return unavailable("The files identify different probes.") }
        if let shank = identity.shank, let otherShank = other.shank, shank != otherShank { return unavailable("The files identify different shanks.") }
        guard let unit = source.selectedUnitID, source.hasSelectedUnit, source.locallyNavigableUnitIDs.contains(unit) else { return unavailable("Select a visible cluster in the current map.") }
        guard let target = store(for: id), target.locallyNavigableUnitIDs.contains(unit), target.data?.unitIndex(forUnitID: unit) != nil else {
            return unavailable("Cluster \(unit) is unavailable in the \(identity.condition.opposite.rawValue) map.")
        }
        return FastSwitchAction(title: title, target: id, detail: "")
    }

    func switchCounterpart(from id: UUID) {
        guard let result = counterpart(for: id), let target = result.target, let unit = store(for: id)?.selectedUnitID else { return }
        store(for: target)?.selectUnitID(unit)
        NativeDocumentWindows.shared.activate(target)
    }
}
