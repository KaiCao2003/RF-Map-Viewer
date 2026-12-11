import Foundation

struct HDProvenanceRow: Identifiable, Equatable {
    let label: String
    let value: String
    var id: String { label }
}

extension HDTuningData {
    func provenance(displayedCurve: ProcessedHDCurve?) -> [HDProvenanceRow] {
        var rows = [HDProvenanceRow(label: "File", value: sourceURL.path)]
        func add(_ name: String, _ text: String?) {
            if let text { rows.append(HDProvenanceRow(label: name, value: text)) }
        }
        func text(_ value: RFMapJSONValue?) -> String? {
            switch value {
            case .string(let s): return s
            case .number(let n): return String(format: "%g", n)
            case .array(let values):
                let items = values.compactMap { text($0) }
                return items.isEmpty ? nil : items.joined(separator: ", ")
            default: return nil
            }
        }
        if occupancyTimeSeconds.isEmpty {
            add("Schema", "Legacy")
            add("Timing / occupancy", "Not recorded")
        } else {
            add("Schema", "2")
            add("Timestamp", text(metadata["timestamp_reference"]) ?? "Not recorded")
            add("Timebase", text(metadata["timebase"]) ?? "Not recorded")
            add("Direction", text(metadata["angle_convention_note"]) ?? "Not recorded")
            add("Tracking", text(metadata["feature_fs_hz"]).map { $0 + " Hz" })
            if case let .object(classification) = metadata["classification"] {
                add("Classification", text(classification["method"]) ?? "Not recorded")
                for (label, key) in [("Rayleigh α", "rayleigh_alpha"), ("Shuffle α", "shuffle_alpha"),
                                     ("Class 3 κ cutoff", "kappa_cutoff"), ("Shuffles", "num_shuffle")] {
                    add(label, text(classification[key]))
                }
            }
            if case let .object(qc) = metadata["ttl_qc"] {
                add("Motive trigger TTLs", text(qc["ttl_pulse_count"]))
                add("Measured rate", text(qc["measured_rate_hz"]).map { $0 + " Hz" })
                add("Median period", text(qc["median_period_s"]).map { $0 + " s" })
                add("Camera input", text(qc["camera_input_channel"]))
                add("TTL threshold", text(qc["camera_ttl_threshold"]))
                if case let .bool(high) = qc["camera_ttl_active_high"] { add("TTL polarity", high ? "Active high" : "Active low") }
                if let matched = text(qc["matched_motive_frame_count"]), let raw = text(qc["motive_frame_count_raw"]) {
                    add("Matched frames", "\(matched) / \(raw)")
                }
                add("Alignment", text(qc["frame_alignment_policy_applied"]))
                add("Dropped frame IDs", text(qc["dropped_motive_frame_ids"]))
                add("Frame mapping", text(qc["frame_timestamp_mapping"]))
            }
        }
        if let curve = displayedCurve {
            let missing = curve.ratesHz.filter { !$0.isFinite }.count
            if missing > 0 { add("Bins without occupancy", String(missing)) }
        }
        return rows
    }
}
