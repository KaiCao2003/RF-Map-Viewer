import Foundation

struct Autocorrelogram: Sendable {
    let unitID: Int
    let binMS: Double
    let windowMS: Double
    let rates: [Double]

    struct Spikes: Sendable {
        let unitID: Int
        let sortedSamples: [Int]
        let sampleRate: Double
        let recordingInputs: [RecordingInput]

        func histogram(binMS: Double, windowMS: Double) throws -> Autocorrelogram {
            guard binMS > 0, binMS.isFinite, windowMS > 0, windowMS.isFinite,
                  !sortedSamples.isEmpty else {
                throw RFMappingError.invalidData("Select a unit with spikes and positive, finite timing values.")
            }
            let seconds = binMS / 1000
            // A whole-bin ratio can round down by one ULP after conversion to seconds.
            let ratio = ((windowMS / 1000) / seconds).nextUp
            guard ratio < 1_000_000 else { throw RFMappingError.invalidData("Choose a larger bin size.") }
            let half = Int(ratio)
            let upper = (0...half).map { (Double($0) + 0.5) * (seconds * sampleRate) }
            var counts = [Int](repeating: 0, count: half + 1)
            for i in sortedSamples.indices {
                if i.isMultiple(of: 1024) { try Task.checkCancellation() }
                var bin = 0
                for j in (i + 1)..<sortedSamples.count {
                    let lag = Double(sortedSamples[j] - sortedSamples[i])
                    if lag >= upper[half] { break }
                    // Ties belong to the larger absolute lag. Search from the previous
                    // bin for dense trains, skipping empty stretches by bisection.
                    if lag >= upper[bin] {
                        var end = half
                        bin += 1
                        while bin < end {
                            let middle = (bin + end) / 2
                            if lag < upper[middle] { end = middle } else { bin = middle + 1 }
                        }
                    }
                    counts[bin] += 1
                }
            }
            // Each distinct pair contributes both directed lags, including at zero.
            counts[0] *= 2
            let exposure = Double(sortedSamples.count) * seconds
            let rates = (-half...half).map { Double(counts[abs($0)]) / exposure }
            return Autocorrelogram(unitID: unitID, binMS: binMS, windowMS: windowMS, rates: rates)
        }
    }
}

struct ACGSource: Hashable, Sendable {
    let session: URL
    let sorting: URL

    var title: String {
        let parent = sorting.deletingLastPathComponent().lastPathComponent
        let prefix = Self.probe(parent) == nil ? "" : parent + "/"
        return "\(session.lastPathComponent) · \(prefix)\(sorting.lastPathComponent)"
    }

    static func descriptors(in folder: URL) -> [URL] {
        let name = folder.lastPathComponent
        let prefixes: [String]
        if name.hasPrefix("Record Node ") {
            prefixes = ["experiment", "recording"]
        } else if name.hasPrefix("experiment"), folder.deletingLastPathComponent().lastPathComponent.hasPrefix("Record Node ") {
            prefixes = ["recording"]
        } else if FileManager.default.fileExists(atPath: folder.appendingPathComponent("structure.oebin").path) {
            prefixes = []
        } else {
            prefixes = ["Record Node ", "experiment", "recording"]
        }
        var folders = [folder]
        for prefix in prefixes {
            folders = folders.flatMap { parent in
                let items = try? FileManager.default.contentsOfDirectory(at: parent, includingPropertiesForKeys: nil)
                return (items ?? []).filter { $0.lastPathComponent.hasPrefix(prefix) }
            }
        }
        return folders.map { $0.appendingPathComponent("structure.oebin") }
            .filter { FileManager.default.fileExists(atPath: $0.path) }
    }

    private static func sessionNumber(_ url: URL) -> Int? {
        let name = url.lastPathComponent
        guard name.range(of: #"^\d{6}_\d+$"#, options: .regularExpression) != nil else { return nil }
        return Int(name.dropFirst(7))
    }

    static func infer(rfURL: URL, probeName: String?) -> ACGSource? {
        guard let probe = probeName?.uppercased().replacingOccurrences(of: "PROBE", with: "")
            .trimmingCharacters(in: CharacterSet(charactersIn: " _-")), ["A", "B"].contains(probe) else { return nil }
        var root = rfURL.deletingLastPathComponent()
        while root.pathComponents.count > 1 {
            if let number = sessionNumber(root) {
                let sorter = root.appendingPathComponent("kilosort/Probe\(probe)/kilosort_\(number)", isDirectory: true)
                guard ["spike_clusters.npy", "spike_times.npy"].allSatisfy({
                    FileManager.default.fileExists(atPath: sorter.appendingPathComponent($0).path)
                }) else { return nil }
                let date = root.appendingPathComponent(String(root.lastPathComponent.prefix(6)), isDirectory: true)
                let choices = [date, root].map { ($0, descriptors(in: $0)) }.filter { !$0.1.isEmpty }
                guard choices.count == 1, choices[0].1.count == 1 else { return nil }
                return ACGSource(session: choices[0].0, sorting: sorter)
            }
            root.deleteLastPathComponent()
        }
        return nil
    }

    private static func probe(_ name: String) -> String? {
        guard let match = name.range(of: #"(?i)(?:^|[. _-])probe[ _-]*([a-z]|[0-9]+)(?=$|[. _-])"#, options: .regularExpression) else { return nil }
        return name[match].uppercased().components(separatedBy: "PROBE").last?
            .trimmingCharacters(in: CharacterSet(charactersIn: " _-"))
    }

    // Phy metadata is Python source. Read only literal assignments, never execute it.
    private func parameters(at url: URL) throws -> (rate: Double?, paths: [String]) {
        guard FileManager.default.fileExists(atPath: url.path) else { return (nil, []) }
        let text = try String(contentsOf: url, encoding: .utf8)
        let ratePattern = try NSRegularExpression(pattern: #"(?m)^sample_rate[ \t]*=[ \t]*([^#\r\n]*)"#)
        let range = NSRange(text.startIndex..., in: text)
        var rate: Double?
        for assignment in ratePattern.matches(in: text, range: range) {
            let value = (text as NSString).substring(with: assignment.range(at: 1)).trimmingCharacters(in: .whitespaces)
            guard let hz = Double(value.replacingOccurrences(of: "_", with: "")), hz.isFinite, hz > 0 else {
                throw RFMappingError.invalidData("params.py sample_rate must be a positive numeric literal.")
            }
            rate = hz
        }
        let pathPattern = try NSRegularExpression(pattern: #"(?m)^dat_path[ \t]*=[ \t]*(\[[^\]]*\]|\([^)]*\)|[rR]?(?:'[^'\n]*'|"[^"\n]*"))[ \t]*(?:#.*)?$"#)
        let quoted = try NSRegularExpression(pattern: #"'([^']*)'|"([^"]*)""#)
        var paths: [String] = []
        if let assignment = pathPattern.matches(in: text, range: range).last {
            paths = quoted.matches(in: text, range: assignment.range(at: 1)).map { match in
                let group = match.range(at: 1).location == NSNotFound ? 2 : 1
                return (text as NSString).substring(with: match.range(at: group)).replacingOccurrences(of: "\\", with: "/")
            }
        }
        return (rate, paths)
    }

    private struct Recording: Decodable {
        struct Stream: Decodable {
            let folderName: String
            let streamName: String?
            let numChannels: Int?
            let sampleRate: Double?
        }
        let continuous: [Stream]
    }

    private func recording(inputs: inout [RecordingInput]) throws -> (rate: Double, length: Int?) {
        var descriptors = Self.descriptors(in: session)
        guard !descriptors.isEmpty else {
            throw RFMappingError.invalidData("Choose an Open Ephys session containing a recording structure.oebin.")
        }
        let params = sorting.appendingPathComponent("params.py")
        inputs.append(RecordingInput(params))
        let (rate, paths) = try parameters(at: params)
        var direct: URL?
        let rawPath = paths.count == 1 ? URL(fileURLWithPath: paths[0], relativeTo: sorting).absoluteURL : nil
        if let raw = rawPath,
           raw.lastPathComponent == "continuous.dat", raw.deletingLastPathComponent().deletingLastPathComponent().lastPathComponent == "continuous" {
            direct = raw
            let origin = raw.deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            descriptors = descriptors.filter { $0.deletingLastPathComponent().pathComponents.suffix(3) == origin.pathComponents.suffix(3) }
            guard let descriptor = descriptors.first, !FileManager.default.fileExists(atPath: raw.path) ||
                RecordingInput(descriptor.deletingLastPathComponent()).matches(RecordingInput(origin)) else {
                throw RFMappingError.invalidData("Kilosort dat_path identifies a different Open Ephys recording.")
            }
        }
        guard descriptors.count == 1, let descriptor = descriptors.first else {
            throw RFMappingError.invalidData("Multiple Open Ephys recordings found. Choose the exact recording folder.")
        }
        let folder = descriptor.deletingLastPathComponent()
        let sortRoot = sorting.deletingLastPathComponent().deletingLastPathComponent()
        if sortRoot.lastPathComponent == "kilosort", sorting.lastPathComponent.hasPrefix("kilosort_"),
           let split = Int(sorting.lastPathComponent.dropFirst("kilosort_".count)) {
            let node = folder.deletingLastPathComponent().deletingLastPathComponent()
            let root = node.lastPathComponent.hasPrefix("Record Node ") ? node.deletingLastPathComponent() : folder
            let owner = sortRoot.deletingLastPathComponent()
            if let raw = [root, root.deletingLastPathComponent()].first(where: { Self.sessionNumber($0) != nil }),
               let number = Self.sessionNumber(owner), raw.lastPathComponent != owner.lastPathComponent || number != split {
                throw RFMappingError.invalidData("This Kilosort split belongs to a different session.")
            }
        } else if paths.count > 1 {
            throw RFMappingError.invalidData("Kilosort lists multiple source files. Choose a single-recording split.")
        }

        inputs.append(RecordingInput(descriptor))
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        let streams = try decoder.decode(Recording.self, from: Data(contentsOf: descriptor)).continuous
        let probe = Self.probe(sorting.deletingLastPathComponent().lastPathComponent) ?? Self.probe(sorting.lastPathComponent)
        var matches: [(Double, URL, Int?)] = []
        for stream in streams {
            let directory = stream.folderName.trimmingCharacters(in: CharacterSet(charactersIn: "/\\"))
            let name = stream.streamName ?? directory
            if (name + " " + directory).range(of: #"(?i)ADC|(?:^|[. _-])LF(?:P)?(?:$|[. _-])"#, options: .regularExpression) != nil { continue }
            if let direct, directory != direct.deletingLastPathComponent().lastPathComponent { continue }
            if let probe, let other = Self.probe(name) ?? Self.probe(directory), probe != other { continue }
            guard let hz = stream.sampleRate, hz.isFinite, hz > 0 else {
                throw RFMappingError.invalidData("The Open Ephys probe sample rate must be positive and finite.")
            }
            matches.append((hz, folder.appendingPathComponent("continuous/\(directory)"), stream.numChannels))
        }
        guard !matches.isEmpty else { throw RFMappingError.invalidData("No matching neural probe stream in this recording.") }
        if let rate { matches = matches.filter { abs($0.0 - rate) <= 1e-8 * max($0.0, rate) } }
        guard let first = matches.first else {
            throw RFMappingError.invalidData("Kilosort sample_rate differs from the Open Ephys neural probe sample rate.")
        }
        if rate == nil, matches.contains(where: { $0.0 != first.0 }) {
            throw RFMappingError.invalidData("Multiple neural sample rates found. Choose a sorter with a matching sample_rate in params.py.")
        }

        // When several equal-rate probes match, only reject samples outside all of them.
        var lengths: [Int] = []
        for (_, directory, channels) in matches {
            let files = ["sample_numbers.npy", "timestamps.npy", "continuous.dat"].map { directory.appendingPathComponent($0) }
            inputs.append(contentsOf: files.map(RecordingInput.init))
            if let samples = files.prefix(2).first(where: { FileManager.default.fileExists(atPath: $0.path) }) {
                lengths.append(try RFNPYFile(samples).count)
            } else if let channels, channels > 0, FileManager.default.fileExists(atPath: files[2].path),
                      let bytes = try files[2].resourceValues(forKeys: [.fileSizeKey]).fileSize {
                lengths.append(bytes / channels / 2)
            }
        }
        return (rate ?? first.0, lengths.count == matches.count ? lengths.max() : nil)
    }

    private var clustersURL: URL { sorting.appendingPathComponent("spike_clusters.npy") }

    func availableUnits() throws -> [Int] {
        try RFNPYFile.unitIDs(in: clustersURL)
    }

    func spikes(unitID: Int) throws -> Autocorrelogram.Spikes {
        let clusters = try RFNPYFile(clustersURL, integerVector: true)
        let samples = try RFNPYFile(sorting.appendingPathComponent("spike_times.npy"), integerVector: true)
        var inputs = [RecordingInput(clusters.url), RecordingInput(samples.url)]
        let (rate, length) = try recording(inputs: &inputs)
        guard clusters.count == samples.count else {
            throw RFMappingError.invalidData("Spike samples and cluster assignments have different lengths.")
        }
        var selected: [Int] = []
        for start in stride(from: 0, to: clusters.count, by: RFNPYFile.chunkSize) {
            let range = start..<min(clusters.count, start + RFNPYFile.chunkSize)
            let ids = try clusters.values(in: range).integerValues()
            let times = try samples.values(in: range).integerValues()
            for i in times.indices {
                guard times[i] >= 0, times[i] < (length ?? Int.max) else {
                    throw RFMappingError.invalidData("Spike samples fall outside the recording. Choose the matching Kilosort folder.")
                }
                if ids[i] == unitID { selected.append(times[i]) }
            }
        }
        try clusters.verify()
        try samples.verify()
        guard !selected.isEmpty else { throw RFMappingError.invalidData("Unit \(unitID) has no spikes in this session.") }
        selected.sort()
        return .init(unitID: unitID, sortedSamples: selected, sampleRate: rate, recordingInputs: inputs)
    }
}
