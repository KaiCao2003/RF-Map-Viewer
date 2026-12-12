import Foundation

enum ADNSelection {
    private struct Row {
        let probe: String
        let unitID: Int
    }

    private static let magic = Data([0x93, 0x4e, 0x55, 0x4d, 0x50, 0x59])
    private static let rowSize = 16 * 4 + 8

    static func dataDirectory(forRFURL sourceURL: URL) -> URL? {
        let components = sourceURL.standardizedFileURL.pathComponents.dropLast()
        guard let session = components.lastIndex(where: {
            $0.range(of: #"^\d{6}_\d+$"#, options: .regularExpression) != nil
        }) else { return nil }
        return URL(fileURLWithPath: NSString.path(withComponents: Array(components[...session])),
                   isDirectory: true).appendingPathComponent("data")
    }

    static func normalizedName(_ input: String) throws -> String {
        let name = input.trimmingCharacters(in: .whitespacesAndNewlines)
        let forbidden = CharacterSet(charactersIn: "<>:\"/\\|?*").union(CharacterSet(charactersIn: Unicode.Scalar(0)!...Unicode.Scalar(31)!))
        guard !name.isEmpty, !name.hasSuffix("."), name.utf8.count <= 200,
              name.rangeOfCharacter(from: forbidden) == nil,
              name.range(of: #"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])\."#,
                         options: [.regularExpression, .caseInsensitive]) == nil else {
            throw RFMappingError.invalidData("Choose a valid filename for the ROI (up to 200 UTF-8 bytes).")
        }
        return name
    }

    static func selectionURL(forRFURL sourceURL: URL, name: String = "ROI") -> URL? {
        guard let name = try? normalizedName(name) else { return nil }
        return dataDirectory(forRFURL: sourceURL)?.appendingPathComponent("\(name)_unit.npy")
    }

    static func existingSelection(for url: URL) -> URL {
        guard !FileManager.default.fileExists(atPath: url.path),
              url.lastPathComponent.lowercased() == "adn_unit.npy" else { return url }
        for filename in ["adn_unit.npy", "adn_neuron.npy"] {
            let legacy = url.deletingLastPathComponent().appendingPathComponent(filename)
            if FileManager.default.fileExists(atPath: legacy.path) { return legacy }
        }
        return url
    }

    static var preferenceURL: URL {
        FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("RF Map Viewer/roi-name.json")
    }

    static func rememberedName(at url: URL) -> String? {
        guard let bytes = try? Data(contentsOf: url),
              let name = try? JSONDecoder().decode(String.self, from: bytes) else { return nil }
        return try? normalizedName(name)
    }

    static func remember(_ input: String, at url: URL) throws {
        let name = try normalizedName(input)
        try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        try JSONEncoder().encode(name).write(to: url, options: .atomic)
    }

    static func defaultName(for sourceURL: URL) -> String {
        guard let adn = selectionURL(forRFURL: sourceURL, name: "adn"),
              FileManager.default.fileExists(atPath: existingSelection(for: adn).path) else { return "ROI" }
        return "adn"
    }

    static func load(from url: URL, probeName: String) throws -> Set<Int> {
        Set(try rows(from: existingSelection(for: url)).filter { $0.probe == probeName }.map(\.unitID))
    }

    static func saveEdits(original: Set<Int>, edited: Set<Int>, probeName: String, to url: URL) throws -> Set<Int> {
        let directory = url.deletingLastPathComponent()
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        // Share Python's sibling lock. The selection itself changes inode on replacement.
        let lock = directory.appendingPathComponent(".\(url.lastPathComponent).lock")
        let fd = open(lock.path, O_CREAT | O_RDWR | O_CLOEXEC | O_NOFOLLOW, 0o666)
        guard fd >= 0 else { throw POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO) }
        defer { close(fd) }
        guard flock(fd, LOCK_EX | LOCK_NB) == 0 else {
            if errno == EWOULDBLOCK { throw RFMappingError.invalidData("Another editor is saving this ROI. Try Save again.") }
            throw POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO)
        }
        let current = try load(from: url, probeName: probeName)
        let merged = current.subtracting(original.subtracting(edited)).union(edited.subtracting(original))
        try save(merged, probeName: probeName, to: url)
        return merged
    }

    static func save(_ unitIDs: Set<Int>, probeName: String, to url: URL) throws {
        guard probeName.unicodeScalars.count <= 16 else {
            throw RFMappingError.invalidData("ROI probe names must fit the U16 field.")
        }
        let preserved = try rows(from: existingSelection(for: url)).filter { $0.probe != probeName }
        let selected = unitIDs.sorted().map { Row(probe: probeName, unitID: $0) }
        let rows = preserved + selected
        var header = "{'descr': [('probe', '<U16'), ('unit_id', '<i8')], 'fortran_order': False, 'shape': (\(rows.count),), }"
        // NPY v1 headers include the ten-byte prefix in their 64-byte alignment.
        header += String(repeating: " ", count: 64 - (10 + header.utf8.count + 1) % 64) + "\n"
        var data = magic
        data.append(contentsOf: [1, 0])
        append(UInt64(header.utf8.count), width: 2, to: &data)
        data.append(contentsOf: header.utf8)
        for row in rows {
            let scalars = Array(row.probe.unicodeScalars)
            for index in 0..<16 {
                append(index < scalars.count ? UInt64(scalars[index].value) : 0, width: 4, to: &data)
            }
            append(UInt64(bitPattern: Int64(row.unitID)), width: 8, to: &data)
        }
        try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        try data.write(to: url, options: .atomic)
    }

    private static func rows(from url: URL) throws -> [Row] {
        guard FileManager.default.fileExists(atPath: url.path) else { return [] }
        let data = try Data(contentsOf: url)
        let invalid = RFMappingError.invalidData(
            "ROI selection must be a one-dimensional NumPy array with probe (U16) and unit_id (int64) fields."
        )
        guard data.count >= 10, data.prefix(6) == magic,
              (1...3).contains(data[6]), data[7] == 0 else { throw invalid }
        let headerStart = data[6] == 1 ? 10 : 12
        guard data.count >= headerStart else { throw invalid }
        let headerLength = Int(integer(in: data, at: 8, width: headerStart - 8))
        guard headerLength <= data.count - headerStart else { throw invalid }
        let body = headerStart + headerLength
        guard let header = String(data: data.subdata(in: headerStart..<body), encoding: .utf8) else {
            throw invalid
        }
        // This codec deliberately handles only the shared ADN schema, not RF arrays.
        let pattern = #"^\s*\{\s*['"]descr['"]\s*:\s*\["#
            + #"\s*\(\s*['"]probe['"]\s*,\s*['"]<U16['"]\s*\)\s*,"#
            + #"\s*\(\s*['"]unit_id['"]\s*,\s*['"]<i8['"]\s*\)\s*\]\s*,"#
            + #"\s*['"]fortran_order['"]\s*:\s*(?:False|True)\s*,"#
            + #"\s*['"]shape['"]\s*:\s*\(\s*(\d+)\s*,\s*\)\s*,?\s*\}\s*$"#
        let expression = try NSRegularExpression(pattern: pattern)
        guard let match = expression.firstMatch(in: header, range: NSRange(header.startIndex..., in: header)),
              let countRange = Range(match.range(at: 1), in: header),
              let count = Int(header[countRange]),
              (data.count - body) % rowSize == 0,
              count == (data.count - body) / rowSize else { throw invalid }
        return try (0..<count).map { index in
            let offset = body + index * rowSize
            var scalars = (0..<16).map { UInt32(integer(in: data, at: offset + $0 * 4, width: 4)) }
            while scalars.last == 0 { scalars.removeLast() }
            var probe = String.UnicodeScalarView()
            for value in scalars {
                guard let scalar = UnicodeScalar(value) else { throw invalid }
                probe.append(scalar)
            }
            let unitID = Int(Int64(bitPattern: integer(in: data, at: offset + 64, width: 8)))
            return Row(probe: String(probe), unitID: unitID)
        }
    }

    private static func integer(in data: Data, at offset: Int, width: Int) -> UInt64 {
        (0..<width).reduce(0) { $0 | UInt64(data[offset + $1]) << ($1 * 8) }
    }

    private static func append(_ value: UInt64, width: Int, to data: inout Data) {
        for byte in 0..<width {
            data.append(UInt8(truncatingIfNeeded: value >> (byte * 8)))
        }
    }
}
