import Foundation

/// Read Kilosort vectors in their original row order. Only selected units
/// retain positions and sample indices, and only for the requested outputs.
struct CompanionSorting {
    final class Unit {
        let id: Int
        let quality: String
        var samples: [Int] = []
        var positions: [CGPoint] = []

        init(id: Int, quality: String) {
            self.id = id
            self.quality = quality
        }
    }

    let channels: [WaveformChannel]
    let units: [Unit]
    private let shanks: [Int]
    private let boundaries: [Double]

    init(source: URL, positions: Bool, frames: Int?, goodOnly: Bool, singleShank: Bool) throws {
        func file(_ name: String) -> URL { source.appendingPathComponent("\(name).npy") }
        let channelMap = try RFNPYFile(file("channel_map"), integerVector: true)
        let ids = try channelMap.values(in: 0..<channelMap.count).integerValues()
        guard !ids.isEmpty, ids.allSatisfy({ $0 >= 0 }), Set(ids).count == ids.count else {
            throw RFMappingError.invalidData("The channel map must contain unique, zero-based raw channel indices.")
        }
        let xy = try RFNPYFile(file("channel_positions"))
        guard xy.shape == [ids.count, 2] else {
            throw RFMappingError.invalidData("channel_positions.npy must contain one x/y pair per channel.")
        }
        let points = try xy.positions(in: ids.indices)
        let assignments: [Int]
        if FileManager.default.fileExists(atPath: file("channel_shanks").path) {
            let array = try RFNPYFile(file("channel_shanks"))
            guard array.count == ids.count, array.shape.count == 1 || (array.shape.count == 2 && array.shape.contains(1)) else {
                throw RFMappingError.invalidData("channel_shanks.npy must contain one ID per mapped channel.")
            }
            let values = try array.values(in: ids.indices)
            if values.kind == "f" {
                assignments = try values.doubleValues().map {
                    guard let id = Int(exactly: $0), id >= 0 else {
                        throw RFMappingError.invalidData("Shank IDs must be nonnegative integers.")
                    }
                    return id
                }
            } else {
                assignments = try values.integerValues()
            }
        } else {
            guard singleShank else {
                throw RFMappingError.invalidData("channel_shanks.npy is missing. Confirm single-shank geometry if applicable.")
            }
            assignments = Array(repeating: 0, count: ids.count)
        }
        channels = ids.indices.map { index in
            WaveformChannel(channelIndex: index, channelID: ids[index], rawChannelIndex: ids[index],
                            xMicrometers: points[index].x, yMicrometers: points[index].y, shankID: assignments[index])
        }
        var centers: [(id: Int, x: Double)] = []
        if positions {
            for (shank, indices) in Dictionary(grouping: ids.indices, by: { assignments[$0] }) {
                centers.append((shank, Self.median(indices.map { points[$0].x })))
            }
            centers.sort { $0.x < $1.x }
            guard Set(centers.map(\.x)).count == centers.count else {
                throw RFMappingError.invalidData("Shanks must have distinct x centers to assign spike positions.")
            }
        }
        shanks = centers.map(\.id)
        boundaries = zip(centers, centers.dropFirst()).map { ($0.x + $1.x) / 2 }

        let labels = try Self.quality(in: source)
        let clusters = try RFNPYFile(file("spike_clusters"), integerVector: true)
        let times = try frames == nil ? nil : RFNPYFile(file("spike_times"), integerVector: true)
        let locations = try positions ? RFNPYFile(file("spike_positions")) : nil
        if let times, times.count != clusters.count {
            throw RFMappingError.invalidData("Spike samples and cluster assignments have different lengths.")
        }
        if let locations, locations.shape != [clusters.count, 2] {
            throw RFMappingError.invalidData("spike_positions.npy must contain one x/y pair per spike.")
        }
        var grouped: [Int: Unit] = [:]
        for start in stride(from: 0, to: clusters.count, by: RFNPYFile.chunkSize) {
            let range = start..<min(clusters.count, start + RFNPYFile.chunkSize)
            let block = try clusters.values(in: range).integerValues()
            let samples = try times?.values(in: range).integerValues()
            let coordinates = try locations?.positions(in: range, allowNonfinite: true)
            if let samples, let frames, samples.contains(where: { $0 < 0 || $0 >= frames }) {
                throw RFMappingError.invalidData("Spike times must be sample indices in the selected recording.")
            }
            for (i, id) in block.enumerated() {
                if goodOnly && labels[id] != "good" { continue }
                if grouped[id] == nil {
                    let label = labels[id] ?? ""
                    grouped[id] = Unit(id: id, quality: label.isEmpty ? "unlabeled" : label)
                }
                if let coordinates {
                    let point = coordinates[i]
                    guard point.x.isFinite, point.y.isFinite else {
                        throw RFMappingError.invalidData("Spike positions contain nonfinite coordinates.")
                    }
                    grouped[id]?.positions.append(point)
                }
                if let samples { grouped[id]?.samples.append(samples[i]) }
            }
        }
        try clusters.verify()
        try times?.verify()
        try locations?.verify()
        guard !grouped.isEmpty else {
            throw RFMappingError.invalidData("No matching clusters. Check cluster labels or select all units.")
        }
        units = grouped.values.sorted { $0.id < $1.id }
    }

    func position(for unit: Unit) -> CGPoint {
        // The midpoint belongs to the left shank. Equal counts use the lower
        // shank ID even if physical shanks are numbered from right to left.
        let groups = Dictionary(grouping: unit.positions) { point in
            shanks[boundaries.firstIndex(where: { point.x <= $0 }) ?? boundaries.count]
        }
        let best = groups.max { lhs, rhs in
            lhs.value.count == rhs.value.count ? lhs.key > rhs.key : lhs.value.count < rhs.value.count
        }!.value
        return CGPoint(x: Self.median(best.map { Double($0.x) }), y: Self.median(best.map { Double($0.y) }))
    }

    private static func median(_ values: [Double]) -> Double {
        let sorted = values.sorted()
        return (sorted[(sorted.count - 1) / 2] + sorted[sorted.count / 2]) / 2
    }

    private static func quality(in folder: URL) throws -> [Int: String] {
        for (name, column) in [("cluster_group.tsv", "group"), ("cluster_KSLabel.tsv", "KSLabel")] {
            let url = folder.appendingPathComponent(name)
            guard FileManager.default.fileExists(atPath: url.path) else { continue }
            let text = try String(contentsOf: url, encoding: .utf8).trimmingCharacters(in: CharacterSet(charactersIn: "\u{FEFF}"))
            let lines = text.split(whereSeparator: \.isNewline)
            let header = lines.first?.split(separator: "\t", omittingEmptySubsequences: false) ?? []
            let invalid = RFMappingError.invalidData("Invalid cluster labels in \(name).")
            guard let idIndex = header.firstIndex(of: "cluster_id"),
                  let quality = header.firstIndex(of: Substring(column)) ?? header.firstIndex(of: "KSLabel") else { throw invalid }
            var result: [Int: String] = [:]
            for line in lines.dropFirst() {
                let cells = line.split(separator: "\t", omittingEmptySubsequences: false)
                guard cells.count > max(idIndex, quality), let id = Int(cells[idIndex]) else { throw invalid }
                result[id] = cells[quality].trimmingCharacters(in: .whitespaces)
            }
            return result
        }
        return [:]
    }
}
