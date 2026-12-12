import Foundation
import Darwin
import zlib

struct CompanionGenerator: Sendable {
    struct Recording: Sendable {
        let file: URL
        let channelCount: Int
        let sampleRate: Double
        let gain: Double
    }

    let source: URL
    let destination: URL
    let probe: String
    let positions: Bool
    let goodOnly: Bool
    let singleShank: Bool
    let recording: Recording?

    func generate(progress: (String) -> Void = { _ in }) throws -> [URL] {
        guard ["ProbeA", "ProbeB"].contains(probe), positions || recording != nil else {
            throw RFMappingError.invalidData("Select a probe and at least one output.")
        }
        let kinds = (positions ? ["spike_position"] : []) + (recording != nil ? ["waveform"] : [])
        let targets = kinds.map { destination.appendingPathComponent("\($0)/\(probe)", isDirectory: true) }
        let files = FileManager.default
        if let existing = targets.first(where: { files.fileExists(atPath: $0.path) }) {
            throw RFMappingError.invalidData("\(existing.path) already exists. Choose another output folder.")
        }
        progress("Reading Kilosort files…")
        let raw = try recording.map(APRecording.init)
        let sorting = try CompanionSorting(source: source, positions: positions, frames: raw?.frames,
                                           goodOnly: goodOnly, singleShank: singleShank)
        let channels = sorting.channels
        if let raw, channels.contains(where: { $0.rawChannelIndex >= raw.settings.channelCount }) {
            throw RFMappingError.invalidData("Specify the full channel count, including sync channels.")
        }
        let stage = destination.appendingPathComponent(".rfmap-companions-\(UUID().uuidString)", isDirectory: true)
        try files.createDirectory(at: stage, withIntermediateDirectories: false)
        defer { try? files.removeItem(at: stage) }
        var table = "channel_index,channel_id,raw_channel_index,x_um,y_um,shank_id\n"
        for channel in channels {
            table += "\(channel.channelIndex),\(channel.channelID),\(channel.rawChannelIndex),\(channel.xMicrometers),\(channel.yMicrometers),\(channel.shankID)\n"
        }
        for kind in kinds {
            let folder = stage.appendingPathComponent(kind)
            try files.createDirectory(at: folder, withIntermediateDirectories: false)
            try Data(table.utf8).write(to: folder.appendingPathComponent("channels.csv"))
        }
        let waves = stage.appendingPathComponent("waveform")
        var positionsCSV = "unit_index,unit_id,x_um,y_um\n"
        var summaries = "unit_index,unit_id,quality,total_spike_count,selected_spike_count,time_coverage_percent,best_channel_index,best_channel_id,best_channel_x_um,best_channel_y_um,max_ptp_uv,unit_data_dir\n"
        var rng = WaveformSampleSelection()
        for (index, unit) in sorting.units.enumerated() {
            try Task.checkCancellation()
            progress("Unit \(unit.id) (\(index + 1)/\(sorting.units.count))")
            if positions {
                let xy = sorting.position(for: unit)
                positionsCSV += "\(index),\(unit.id),\(Double(xy.x)),\(Double(xy.y))\n"
                unit.positions = []
            }
            if let raw {
                let result = try raw.writeUnit(unit, channels: channels, directory: waves, rng: &rng)
                let quality = unit.quality.replacingOccurrences(of: "\"", with: "\"\"")
                summaries += "\(index),\(unit.id),\"\(quality)\",\(unit.samples.count),\(result)\n"
                unit.samples = []
            }
        }
        if positions {
            try Data(positionsCSV.utf8).write(to: stage.appendingPathComponent("spike_position/positions.probe"))
        }
        if let raw {
            try Data(summaries.utf8).write(to: waves.appendingPathComponent("units.csv"))
            try raw.writeManifest(to: waves, source: source, probe: probe, goodOnly: goodOnly, count: sorting.units.count)
            guard raw.version.unchanged else { throw RFMappingError.invalidData("The AP recording changed during generation.") }
        }
        try Task.checkCancellation()
        // An exclusive rename also protects folders created during a long run.
        // Roll back only directories published by this request.
        var published: [(staged: URL, target: URL)] = []
        do {
            for (kind, target) in zip(kinds, targets) {
                let staged = stage.appendingPathComponent(kind)
                try files.createDirectory(at: target.deletingLastPathComponent(), withIntermediateDirectories: true)
                guard renamex_np(staged.path, target.path, 0x00000004 /* RENAME_EXCL */) == 0 else {
                    throw POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO)
                }
                published.append((staged, target))
            }
        } catch {
            for item in published.reversed() { try files.moveItem(at: item.target, to: item.staged) }
            throw error
        }
        return targets
    }
}

private struct APRecording {
    let settings: CompanionGenerator.Recording
    let frames: Int
    let version: RecordingFileVersion
    private let input: FileHandle
    private let before: Int
    private let after: Int

    init(_ settings: CompanionGenerator.Recording) throws {
        let input = try FileHandle(forReadingFrom: settings.file)
        guard let version = RecordingFileVersion(url: settings.file, descriptor: input.fileDescriptor),
              let bytes = Int(exactly: try input.seekToEnd()), bytes > 0, settings.channelCount > 0,
              bytes.isMultiple(of: 2), (bytes / 2).isMultiple(of: settings.channelCount) else {
            throw RFMappingError.invalidData("The int16 file size must be a multiple of the full channel count.")
        }
        let frames = bytes / 2 / settings.channelCount
        guard settings.gain.isFinite, settings.gain > 0, settings.sampleRate.isFinite, settings.sampleRate > 0,
              let before = Int(exactly: (settings.sampleRate * 0.0005).rounded(.toNearestOrEven)),
              let after = Int(exactly: (settings.sampleRate * 0.0015).rounded(.toNearestOrEven)),
              before > 0, after > 0, before <= frames, after <= frames - before else {
            throw RFMappingError.invalidData("Enter a positive gain and a sample rate that permits a full 2 ms waveform.")
        }
        self.settings = settings
        self.input = input
        self.version = version
        self.frames = frames
        self.before = before
        self.after = after
    }

    func writeUnit(_ unit: CompanionSorting.Unit, channels: [WaveformChannel], directory: URL,
                   rng: inout WaveformSampleSelection) throws -> String {
        let valid = unit.samples.filter { $0 >= before && $0 <= frames - after }
        guard !valid.isEmpty else {
            throw RFMappingError.invalidData("Unit \(unit.id) has no complete waveform inside the recording.")
        }
        let chosen = rng.choose(from: valid)
        let length = before + after
        let rowSize = 2 * settings.channelCount
        var sums = [Double](repeating: 0, count: length * channels.count)
        for sample in chosen {
            try Task.checkCancellation()
            try input.seek(toOffset: UInt64((sample - before) * rowSize))
            guard let bytes = try input.read(upToCount: length * rowSize), bytes.count == length * rowSize else {
                throw RFMappingError.invalidData("Incomplete AP snippet at sample \(sample).")
            }
            bytes.withUnsafeBytes { raw in
                for i in 0..<length {
                    for channel in channels {
                        let offset = i * rowSize + 2 * channel.rawChannelIndex
                        let value = raw.loadUnaligned(fromByteOffset: offset, as: Int16.self)
                        sums[i * channels.count + channel.channelIndex] += Double(Int16(littleEndian: value))
                    }
                }
            }
        }
        let gain = settings.gain / Double(chosen.count)
        var low = [Double](repeating: .infinity, count: channels.count)
        var high = [Double](repeating: -.infinity, count: channels.count)
        let folder = directory.appendingPathComponent("Unit\(unit.id)")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: false)
        var template = "sample_index" + channels.indices.map { String(format: ",chidx_%03d_uv", $0) }.joined() + "\n"
        for i in 0..<length {
            template += String(i)
            for c in channels.indices {
                let value = sums[i * channels.count + c] * gain
                guard value.isFinite else { throw RFMappingError.invalidData("Waveform gain is out of range.") }
                low[c] = min(low[c], value)
                high[c] = max(high[c], value)
                template += String(format: ",%.9g", value)
            }
            template += "\n"
        }
        let amplitudes = channels.indices.map { high[$0] - low[$0] }
        let best = amplitudes.indices.max(by: { amplitudes[$0] < amplitudes[$1] })!
        var ptp = "channel_index,channel_id,ptp_uv\n"
        for i in channels.indices {
            ptp += "\(i),\(channels[i].channelID)," + String(format: "%.9g\n", amplitudes[i])
        }
        try gzip(template, to: folder.appendingPathComponent("template_uv.csv.gz"))
        try gzip(ptp, to: folder.appendingPathComponent("ptp_uv.csv.gz"))
        for (kind, times) in [("all", unit.samples), ("selected", chosen)] {
            var text = "sample_index\n"
            for sample in times { text += "\(sample)\n" }
            try gzip(text, to: folder.appendingPathComponent("spike_samples_\(kind).csv.gz"))
        }
        let coverage = Double(chosen.last! - chosen.first!) * 100 / Double(frames)
        let channel = channels[best]
        return "\(chosen.count),\(coverage),\(best),\(channel.channelID),\(channel.xMicrometers),\(channel.yMicrometers),\(amplitudes[best]),Unit\(unit.id)"
    }

    func writeManifest(to directory: URL, source: URL, probe: String, goodOnly: Bool, count: Int) throws {
        var time = "sample_index,sample_offset,time_ms\n"
        for offset in -before..<after {
            time += "\(offset + before),\(offset),\(Double(offset) * 1000 / settings.sampleRate)\n"
        }
        try Data(time.utf8).write(to: directory.appendingPathComponent("waveform_time.csv"))
        let manifest: [String: Any] = [
            "schema_name": "rfmapping-spikeinterface-waveforms", "schema_version": 4,
            "session": ["probe": probe, "kilosort_dir": source.path, "raw_file": settings.file.path],
            "recording": ["sampling_frequency_hz": settings.sampleRate, "num_frames": frames,
                          "duration_minutes": Double(frames) / settings.sampleRate / 60, "raw_channels": settings.channelCount],
            "units": ["scope": goodOnly ? "good" : "all", "count": count],
            "waveform": ["num_samples": before + after, "nbefore": before, "gain_to_uv": settings.gain,
                         "template_method": "mean_raw_ap_snippets", "pre_ms": 0.5, "post_ms": 1.5,
                         "selection_method": "uniform", "max_spikes_per_unit": WaveformSampleSelection.limit, "seed": 0],
            "files": ["units": "units.csv"]
        ]
        try JSONSerialization.data(withJSONObject: manifest, options: [.prettyPrinted, .sortedKeys])
            .write(to: directory.appendingPathComponent("manifest.json"))
    }

    private func gzip(_ text: String, to url: URL) throws {
        let error = RFMappingError.invalidData("Could not write \(url.lastPathComponent).")
        guard let file = gzopen(url.path, "wb") else { throw error }
        let data = Data(text.utf8)
        let success = data.withUnsafeBytes { raw in
            for start in stride(from: 0, to: raw.count, by: 1_048_576) {
                let length = min(1_048_576, raw.count - start)
                if gzwrite(file, raw.baseAddress?.advanced(by: start), UInt32(length)) != length { return false }
            }
            return true
        }
        guard gzclose(file) == Z_OK, success else { throw error }
    }
}
