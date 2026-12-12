import Foundation

struct CCGSource: Equatable, Sendable {
    let session: URL
    let probe: String

    var title: String {
        "\(session.deletingLastPathComponent().deletingLastPathComponent().lastPathComponent) · \(session.lastPathComponent) · Probe\(probe)"
    }

    private func clustersURL() throws -> URL {
        guard let token = session.lastPathComponent.split(separator: "_").last,
              session.lastPathComponent.contains("_"), let index = Int(token) else {
            throw RFMappingError.invalidData("Choose a numbered session folder such as 261201_1.")
        }
        return session.appendingPathComponent("kilosort/Probe\(probe)/kilosort_\(index)/spike_clusters.npy")
    }

    func availableUnits() throws -> [Int] { try RFNPYFile.unitIDs(in: clustersURL()) }

    func compute(units: [Int], binMS: Double, windowMS: Double) throws -> CrossCorrelogram {
        guard (2...3).contains(units.count), Set(units).count == units.count else {
            throw RFMappingError.invalidData("Select two or three distinct units.")
        }
        let seconds = binMS / 1000
        let span = (windowMS / 1000) * 2
        guard seconds.isFinite, seconds > 0, span.isFinite, span > 0 else {
            throw RFMappingError.invalidData("Bin size and window size must be positive and finite.")
        }
        // Match Pynapple's floating-point floor division followed by rounding
        // up to an odd number of bins, including non-integral half windows.
        guard span / seconds < 1_000_000 else { throw RFMappingError.invalidData("Choose a larger bin size.") }
        let bins = Int(((span - span.truncatingRemainder(dividingBy: seconds)) / seconds).rounded()) | 1
        let clusters = try RFNPYFile(clustersURL(), integerVector: true)
        // ADC spike times are already in seconds, in the original Kilosort row order.
        let adc = try RFNPYFile(session.appendingPathComponent("data/probe\(probe)/adc_spike_time.npy"))
        guard adc.count == clusters.count else {
            throw RFMappingError.invalidData("Spike timestamps and cluster assignments have different lengths.")
        }
        var trains = [[Double]](repeating: [], count: units.count)
        for start in stride(from: 0, to: clusters.count, by: RFNPYFile.chunkSize) {
            let range = start..<min(start + RFNPYFile.chunkSize, clusters.count)
            let ids = try clusters.values(in: range).integerValues()
            let times = try adc.values(in: range).doubleValues()
            for i in ids.indices {
                if let index = units.firstIndex(of: ids[i]) {
                    guard times[i].isFinite else { throw RFMappingError.invalidData("Invalid spike timestamp.") }
                    trains[index].append(times[i])
                }
            }
        }
        try clusters.verify()
        try adc.verify()
        for i in trains.indices {
            guard !trains[i].isEmpty else { throw RFMappingError.invalidData("Unit \(units[i]) has no spikes in this session.") }
            trains[i].sort()
        }
        var pairs: [CrossCorrelogram.Pair] = []
        for i in units.indices {
            for j in (i + 1)..<units.count {
                let rates = try conditionalRates(reference: trains[i], target: trains[j], seconds: seconds, bins: bins)
                pairs.append(.init(reference: units[i], target: units[j], rates: rates))
            }
        }
        return CrossCorrelogram(source: self, binMS: binMS, windowMS: windowMS, pairs: pairs,
                                recordingInputs: [RecordingInput(clusters.url), RecordingInput(adc.url)])
    }

    private func conditionalRates(reference: [Double], target: [Double], seconds: Double, bins: Int) throws -> [Double] {
        let radius = Double(bins) / 2 * seconds
        var counts = Array(repeating: 0, count: bins)
        var start = 0
        for (index, time) in reference.enumerated() {
            if index.isMultiple(of: 512) { try Task.checkCancellation() }
            var edge = time - radius
            while start < target.count, target[start] < edge { start += 1 }
            var cursor = start
            for bin in counts.indices {
                // Accumulate edges on the recording clock exactly as in the
                // reference algorithm. A timestamp on a right edge goes next.
                edge += seconds
                let first = cursor
                while cursor < target.count, target[cursor] < edge { cursor += 1 }
                counts[bin] += cursor - first
            }
        }
        let exposure = Double(reference.count) * seconds
        return counts.map { Double($0) / exposure }
    }
}

struct CrossCorrelogram: Sendable {
    struct Pair: Sendable {
        let reference: Int
        let target: Int
        let rates: [Double]
    }

    let source: CCGSource
    let binMS: Double
    let windowMS: Double
    let pairs: [Pair]
    let recordingInputs: [RecordingInput]
}
