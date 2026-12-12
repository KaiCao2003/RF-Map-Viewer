import Foundation
import CoreFoundation
import CryptoKit
import zlib

/// Each request inflates just one NPY entry. Only the File Labels writer
/// may produce a new archive, preserving every other member verbatim.
struct IndexedRFArchive: Sendable {
    private struct Entry: Sendable {
        let method: UInt64
        let crc: UInt64
        let compressedSize: Int
        let size: Int
        let offset: Int
        let directoryRange: Range<Int>
        let offsetField: Range<Int>
    }

    private struct Directory: Sendable {
        let start: Int
        let entries: [String: Entry]
        let comment: Data
    }

    private let source: RFArchiveSource
    private let directory: Directory
    private var entries: [String: Entry] { directory.entries }
    var byteCount: Int { source.count }
    var arrayNames: Set<String> { Set(entries.keys) }

    static func isArchive(_ data: Data) -> Bool {
        data.count >= 4 && data.prefix(4) == Data([0x50, 0x4b, 0x03, 0x04])
    }

    init(data: Data) throws {
        let source = RFArchiveSource(data: data)
        self.source = source
        directory = try Self.readDirectory(source)
    }

    init(url: URL) throws {
        let source = try RFArchiveSource(url: url)
        self.source = source
        directory = try Self.readDirectory(source)
        try source.verify()
    }

    func verifySource() throws {
        try source.verify()
    }

    func sourceHash() throws -> String {
        try source.verify()
        var digest = SHA256()
        for offset in stride(from: 0, to: byteCount, by: 1_048_576) {
            try Task.checkCancellation()
            digest.update(data: try source.read(offset: offset, count: min(1_048_576, byteCount - offset)))
        }
        try source.verify()
        return digest.finalize().map { String(format: "%02x", $0) }.joined()
    }

    /// The existing JSON header decoder remains the single schema authority.
    /// Counts are supplied separately, in source order, as units are loaded.
    func headerJSON() throws -> Data {
        let metadata = try array(named: "metadata")
        guard metadata.kind == "u", metadata.itemSize == 1,
              metadata.shape.count == 1 else {
            throw invalid("metadata must be a one-dimensional UTF-8 uint8 array.")
        }
        guard var header = try JSONSerialization.jsonObject(with: metadata.bytes)
                as? [String: Any],
              let version = header["formatVersion"] as? NSNumber,
              CFGetTypeID(version) != CFBooleanGetTypeID(), version == 2 else {
            throw invalid("Unsupported indexed .rfmap formatVersion; expected 2.")
        }
        let units = try array(named: "unitPool")
        guard units.shape.count == 1, units.kind == "i" || units.kind == "u" else {
            throw invalid("unitPool must be a one-dimensional integer array.")
        }
        let unitIDs = try units.integerValues()
        guard Set(unitIDs).count == unitIDs.count else {
            throw invalid("unitPool IDs must be unique.")
        }
        for id in unitIDs where entries["unit_\(id)"] == nil {
            throw invalid("Missing unit array unit_\(id).")
        }
        header["unitPool"] = unitIDs
        for name in ["xPositions", "yPositions", "timeBinEdges"] {
            let vector = try array(named: name)
            guard vector.shape.count == 1 else {
                throw invalid("\(name) must be a one-dimensional numeric array.")
            }
            header[name] = try vector.doubleValues()
        }
        let occupancy = try array(named: "occupancyTimeSec")
        guard occupancy.shape.count == 2 else {
            throw invalid("occupancyTimeSec must be a two-dimensional numeric array.")
        }
        let values = try occupancy.doubleValues()
        header["occupancyTimeSec"] = (0..<occupancy.shape[0]).map { y in
            Array(values[(y * occupancy.shape[1])..<((y + 1) * occupancy.shape[1])])
        }
        if entries["stimulusPresentationCounts"] != nil {
            let presentations = try array(named: "stimulusPresentationCounts")
            guard presentations.shape == occupancy.shape else {
                throw invalid("stimulusPresentationCounts must match the occupancy y-by-x shape.")
            }
            let counts = try presentations.doubleValues()
            header["stimulusPresentationCounts"] = (0..<occupancy.shape[0]).map { y in
                Array(counts[(y * occupancy.shape[1])..<((y + 1) * occupancy.shape[1])])
            }
        }
        header["unitsSpikeCounts"] = [Any]()
        return try JSONSerialization.data(withJSONObject: header)
    }

    func counts(unitID: Int, shape: [Int]) throws -> [[[Double]]] {
        try Task.checkCancellation()
        try source.verify()
        let unit = try array(named: "unit_\(unitID)")
        guard unit.shape == shape else {
            throw invalid("Unit \(unitID) has shape \(unit.shape); expected \(shape).")
        }
        let values = try unit.doubleValues()
        // uint64 is the indexed format's maximum lossless count range.
        guard values.allSatisfy({ $0 >= 0 && $0 < 18_446_744_073_709_551_616.0
            && $0 == $0.rounded() }) else {
            throw invalid("Unit \(unitID) counts must be non-negative integers representable as uint64.")
        }
        let counts = (0..<shape[0]).map { y in
            (0..<shape[1]).map { x in
                let start = (y * shape[1] + x) * shape[2]
                return Array(values[start..<(start + shape[2])])
            }
        }
        try source.verify()
        return counts
    }

    func array(named name: String) throws -> RFNPYArray {
        guard let entry = entries[name] else { throw invalid("Missing NPZ entry \(name).") }
        let local = try source.read(offset: entry.offset, count: 30)
        guard try local.integer(at: 0, width: 4) == 0x04034b50,
              try local.integer(at: 8, width: 2) == entry.method,
              try local.integer(at: 6, width: 2) & 1 == 0 else {
            throw invalid("Invalid or encrypted ZIP header for \(name).")
        }
        let nameLength = try local.int(at: 26, width: 2)
        let extraLength = try local.int(at: 28, width: 2)
        let start = try checkedSum(entry.offset, 30, nameLength, extraLength)
        let end = try checkedSum(start, entry.compressedSize)
        guard end <= source.count else { throw invalid("Truncated ZIP entry \(name).") }
        let compressed = try source.read(offset: start, count: entry.compressedSize)
        let unpacked: Data
        switch entry.method {
        case 0:
            guard compressed.count == entry.size else { throw invalid("Invalid stored ZIP size.") }
            unpacked = compressed
        case 8:
            unpacked = try Self.inflate(compressed, size: entry.size)
        default:
            throw invalid("Unsupported ZIP compression method \(entry.method).")
        }
        let crc = try unpacked.withUnsafeBytes { (bytes: UnsafeRawBufferPointer) -> UInt64 in
            var checksum = crc32(0, nil, 0)
            for start in stride(from: 0, to: bytes.count, by: 1_048_576) {
                try Task.checkCancellation()
                let length = min(1_048_576, bytes.count - start)
                checksum = crc32(checksum, bytes.baseAddress!.advanced(by: start)
                    .assumingMemoryBound(to: Bytef.self), uInt(length))
            }
            return UInt64(checksum)
        }
        guard crc == entry.crc else { throw invalid("ZIP checksum mismatch for \(name).") }
        return try RFNPYArray(data: unpacked)
    }

    /// Move the new metadata to the end of the local records. This makes every
    /// other offset smaller or equal, so its existing 32/64-bit field always fits.
    func writeReplacingMetadata(_ json: Data, to file: FileHandle) throws {
        guard let old = entries["metadata"] else { throw invalid("Missing metadata.npy.") }
        let ordered = entries.values.sorted { $0.offset < $1.offset }
        guard ordered.first?.offset == 0 else { throw invalid("Unexpected archive prefix.") }
        let directorySize = ordered.map(\.directoryRange.upperBound).max() ?? 0
        let records = try source.read(offset: directory.start, count: directorySize)
        var central = Data()
        var written = 0
        for (index, entry) in ordered.enumerated() {
            let end = index + 1 < ordered.count ? ordered[index + 1].offset : directory.start
            let local = try source.read(offset: entry.offset, count: 30)
            let nameLength = try local.int(at: 26, width: 2)
            let extraLength = try local.int(at: 28, width: 2)
            guard try local.integer(at: 0, width: 4) == 0x04034b50,
                  try checkedSum(entry.offset, 30, nameLength, extraLength, entry.compressedSize) <= end else {
                throw invalid("Overlapping or truncated ZIP members.")
            }
            var record = records.subdata(in: entry.directoryRange)
            let name = try source.read(offset: entry.offset + 30, count: nameLength)
            guard try record.int(at: 28, width: 2) == nameLength,
                  record[46..<(46 + nameLength)] == name else { throw invalid("Inconsistent ZIP member names.") }
            if entry.offset == old.offset {
                guard name == Data("metadata.npy".utf8) else { throw invalid("Expected metadata.npy.") }
                continue
            }
            for i in entry.offsetField.indices {
                record[i] = UInt8(truncatingIfNeeded: written >> (8 * (i - entry.offsetField.lowerBound)))
            }
            central.append(record)
            for offset in stride(from: entry.offset, to: end, by: 1_048_576) {
                let bytes = try source.read(offset: offset, count: min(end - offset, 1_048_576))
                try file.write(contentsOf: bytes)
                written += bytes.count
            }
        }

        let metadata = try Self.metadataMember(json, at: written)
        try file.write(contentsOf: metadata.local)
        central.append(metadata.central)
        written += metadata.local.count
        try file.write(contentsOf: central)
        let footer = Self.directoryFooter(start: written, size: central.count, count: ordered.count, comment: directory.comment)
        try file.write(contentsOf: footer)
        try source.verify()
    }

    private static func metadataMember(_ json: Data, at offset: Int) throws -> (local: Data, central: Data) {
        var header = "{'descr': '|u1', 'fortran_order': False, 'shape': (\(json.count),), }"
        header += String(repeating: " ", count: (64 - (11 + header.utf8.count) % 64) % 64) + "\n"
        var array = Data([0x93, 0x4e, 0x55, 0x4d, 0x50, 0x59, 1, 0])
        array.appendLE(UInt16(header.utf8.count))
        array.append(contentsOf: header.utf8)
        array.append(json)
        guard array.count < UInt32.max else { throw invalid("Label metadata is too large.") }
        let checksum = array.withUnsafeBytes { raw in
            UInt32(crc32(0, raw.bindMemory(to: Bytef.self).baseAddress, uInt(raw.count)))
        }
        let name = Data("metadata.npy".utf8)
        let wide = offset >= UInt32.max
        // Store the metadata NPY uncompressed. Scientific members retain their
        // original headers, checksums, compression and byte order.
        var fields = Data()
        fields.appendLE(UInt16(wide ? 45 : 20))
        fields.appendLE(UInt16(0)) // flags
        fields.appendLE(UInt16(0)) // stored
        fields.appendLE(UInt16(0))
        fields.appendLE(UInt16(0x21)) // DOS date, 1980-01-01
        fields.appendLE(checksum)
        fields.appendLE(UInt32(array.count))
        fields.appendLE(UInt32(array.count))
        fields.appendLE(UInt16(name.count))
        var local = Data()
        local.appendLE(UInt32(0x04034b50))
        local.append(fields)
        local.appendLE(UInt16(0))
        local.append(name)
        local.append(array)

        var central = Data()
        central.appendLE(UInt32(0x02014b50))
        central.appendLE(UInt16(45))
        central.append(fields)
        central.appendLE(UInt16(wide ? 12 : 0))
        central.append(Data(count: 10)) // comment length, disk, attributes
        central.appendLE(wide ? UInt32.max : UInt32(offset))
        central.append(name)
        if wide {
            central.appendLE(UInt16(1))
            central.appendLE(UInt16(8))
            central.appendLE(UInt64(offset))
        }
        return (local, central)
    }

    private static func directoryFooter(start: Int, size: Int, count: Int, comment: Data) -> Data {
        var footer = Data()
        if start >= UInt32.max || size >= UInt32.max || count >= UInt16.max {
            footer.appendLE(UInt32(0x06064b50))
            footer.appendLE(UInt64(44))
            footer.appendLE(UInt16(45))
            footer.appendLE(UInt16(45))
            footer.append(Data(count: 8))
            footer.appendLE(UInt64(count))
            footer.appendLE(UInt64(count))
            footer.appendLE(UInt64(size))
            footer.appendLE(UInt64(start))
            footer.appendLE(UInt32(0x07064b50))
            footer.appendLE(UInt32(0))
            footer.appendLE(UInt64(start + size))
            footer.appendLE(UInt32(1))
        }
        footer.appendLE(UInt32(0x06054b50))
        footer.appendLE(UInt32(0))
        footer.appendLE(UInt16(clamping: count))
        footer.appendLE(UInt16(clamping: count))
        footer.appendLE(UInt32(clamping: size))
        footer.appendLE(UInt32(clamping: start))
        footer.appendLE(UInt16(comment.count))
        footer.append(comment)
        return footer
    }

    private static func inflate(_ source: Data, size: Int) throws -> Data {
        var stream = z_stream()
        guard inflateInit2_(&stream, -MAX_WBITS, ZLIB_VERSION,
                            Int32(MemoryLayout<z_stream>.size)) == Z_OK else {
            throw invalid("Could not initialize ZIP decompression.")
        }
        defer { inflateEnd(&stream) }
        // The extra byte distinguishes an exact-size stream from a truncated
        // output buffer without trusting the ZIP header's declared size.
        var output = Data(count: try checkedSum(size, 1))
        try source.withUnsafeBytes { (input: UnsafeRawBufferPointer) in
            try output.withUnsafeMutableBytes { (destination: UnsafeMutableRawBufferPointer) in
                var inputOffset = 0
                var outputOffset = 0
                while true {
                    try Task.checkCancellation()
                    if stream.avail_in == 0 && inputOffset < input.count {
                        let length = min(1_048_576, input.count - inputOffset)
                        stream.next_in = UnsafeMutablePointer(mutating: input.baseAddress!
                            .advanced(by: inputOffset).assumingMemoryBound(to: Bytef.self))
                        stream.avail_in = uInt(length)
                        inputOffset += length
                    }
                    let length = min(1_048_576, destination.count - outputOffset)
                    guard length > 0 else { throw invalid("ZIP entry exceeds its declared size.") }
                    stream.next_out = destination.baseAddress!.advanced(by: outputOffset)
                        .assumingMemoryBound(to: Bytef.self)
                    stream.avail_out = uInt(length)
                    let status = zlib.inflate(&stream, Z_NO_FLUSH)
                    outputOffset += length - Int(stream.avail_out)
                    if status == Z_STREAM_END {
                        guard outputOffset == size,
                              inputOffset - Int(stream.avail_in) == input.count else {
                            throw invalid("ZIP entry size does not match its compressed stream.")
                        }
                        break
                    }
                    guard status == Z_OK,
                          stream.avail_in > 0 || inputOffset < input.count
                            || stream.avail_out == 0 else {
                        throw invalid("Corrupt or truncated ZIP deflate stream.")
                    }
                }
            }
        }
        output.removeLast()
        return output
    }

    private static func readDirectory(_ source: RFArchiveSource) throws -> Directory {
        guard source.count >= 22 else { throw invalid("Truncated ZIP archive.") }
        let tailOffset = max(0, source.count - 65_557)
        let tail = try source.read(offset: tailOffset, count: source.count - tailOffset)
        var end: Int?
        for offset in stride(from: tail.count - 22, through: 0, by: -1) {
            if try tail.integer(at: offset, width: 4) == 0x06054b50,
               try checkedSum(offset, 22, tail.int(at: offset + 20, width: 2)) == tail.count {
                end = offset
                break
            }
        }
        guard let end else { throw invalid("ZIP directory was not found.") }
        guard try tail.int(at: end + 4, width: 2) == 0,
              try tail.int(at: end + 6, width: 2) == 0,
              try tail.int(at: end + 8, width: 2) == tail.int(at: end + 10, width: 2) else {
            throw invalid("Multi-disk ZIP archives are unsupported.")
        }
        var count = try tail.int(at: end + 10, width: 2)
        var size = try tail.int(at: end + 12, width: 4)
        var directoryOffset = try tail.int(at: end + 16, width: 4)
        if count == 0xffff || size == 0xffffffff || directoryOffset == 0xffffffff {
            let locator = try source.read(offset: tailOffset + end - 20, count: 20)
            guard try locator.integer(at: 0, width: 4) == 0x07064b50,
                  try locator.integer(at: 4, width: 4) == 0,
                  try locator.integer(at: 16, width: 4) == 1 else {
                throw invalid("Missing ZIP64 directory locator.")
            }
            let zip64Offset = try locator.int(at: 8, width: 8)
            let zip64 = try source.read(offset: zip64Offset, count: 56)
            guard try zip64.integer(at: 0, width: 4) == 0x06064b50,
                  try zip64.integer(at: 16, width: 4) == 0,
                  try zip64.integer(at: 20, width: 4) == 0,
                  try zip64.integer(at: 24, width: 8)
                    == zip64.integer(at: 32, width: 8) else {
                throw invalid("Invalid ZIP64 directory.")
            }
            count = try zip64.int(at: 32, width: 8)
            size = try zip64.int(at: 40, width: 8)
            directoryOffset = try zip64.int(at: 48, width: 8)
        }
        guard try checkedSum(directoryOffset, size) <= tailOffset + end, count <= size / 46 else {
            throw invalid("Invalid ZIP directory bounds.")
        }
        let data = try source.read(offset: directoryOffset, count: size)
        let directoryEnd = data.count
        var offset = 0
        var result: [String: Entry] = [:]
        for _ in 0..<count {
            try Task.checkCancellation()
            guard try data.integer(at: offset, width: 4) == 0x02014b50,
                  try data.integer(at: offset + 8, width: 2) & 1 == 0 else {
                throw invalid("Invalid or encrypted ZIP directory entry.")
            }
            let nameLength = try data.int(at: offset + 28, width: 2)
            let extraLength = try data.int(at: offset + 30, width: 2)
            let commentLength = try data.int(at: offset + 32, width: 2)
            let nameStart = try checkedSum(offset, 46)
            let extraStart = try checkedSum(nameStart, nameLength)
            let extraEnd = try checkedSum(extraStart, extraLength)
            let next = try checkedSum(extraEnd, commentLength)
            guard next <= directoryEnd,
                  let name = String(data: data.subdata(in: nameStart..<extraStart), encoding: .utf8) else {
                throw invalid("Invalid ZIP entry name or bounds.")
            }
            var unpacked = try data.int(at: offset + 24, width: 4)
            var compressed = try data.int(at: offset + 20, width: 4)
            var local = try data.int(at: offset + 42, width: 4)
            var offsetField = 42..<46
            var disk = try data.int(at: offset + 34, width: 2)
            if [unpacked, compressed, local].contains(0xffffffff) || disk == 0xffff {
                var extra = extraStart
                var found = false
                while extra + 4 <= extraEnd {
                    let tag = try data.int(at: extra, width: 2)
                    let length = try data.int(at: extra + 2, width: 2)
                    let fieldEnd = try checkedSum(extra, 4, length)
                    guard fieldEnd <= extraEnd else { throw invalid("Truncated ZIP extra field.") }
                    if tag == 1 {
                        var cursor = extra + 4
                        func nextValue(_ width: Int) throws -> Int {
                            guard cursor + width <= fieldEnd else { throw invalid("Truncated ZIP64 size.") }
                            defer { cursor += width }
                            return try data.int(at: cursor, width: width)
                        }
                        if unpacked == 0xffffffff { unpacked = try nextValue(8) }
                        if compressed == 0xffffffff { compressed = try nextValue(8) }
                        if local == 0xffffffff {
                            offsetField = (cursor - offset)..<(cursor - offset + 8)
                            local = try nextValue(8)
                        }
                        if disk == 0xffff { disk = try nextValue(4) }
                        found = true
                        break
                    }
                    extra = fieldEnd
                }
                guard found else { throw invalid("Missing ZIP64 entry sizes.") }
            }
            guard disk == 0, local < directoryOffset else { throw invalid("Invalid ZIP entry location.") }
            let key = name.hasSuffix(".npy") ? String(name.dropLast(4)) : name
            guard result[key] == nil else { throw invalid("Duplicate NPZ entry \(key).") }
            result[key] = Entry(
                method: try data.integer(at: offset + 10, width: 2),
                crc: try data.integer(at: offset + 16, width: 4),
                compressedSize: compressed,
                size: unpacked,
                offset: local, directoryRange: offset..<next, offsetField: offsetField
            )
            offset = next
        }
        guard offset == directoryEnd else { throw invalid("Unexpected data in ZIP directory.") }
        return Directory(start: directoryOffset, entries: result, comment: tail.subdata(in: (end + 22)..<tail.count))
    }
}

/// URL-backed archives retain a file identity, not a whole-file memory map.
/// Small directory/member reads keep first-unit startup independent of the
/// total archive size and detect replacement before publishing later units.
private struct RFArchiveSource: Sendable {
    private struct Identity: Equatable, Sendable {
        let size: Int
        let modified: Date
        let inode: UInt64
        let device: UInt64

        init(url: URL) throws {
            let attributes = try FileManager.default.attributesOfItem(atPath: url.path)
            guard let size = (attributes[.size] as? NSNumber)?.intValue,
                  let modified = attributes[.modificationDate] as? Date,
                  let inode = (attributes[.systemFileNumber] as? NSNumber)?.uint64Value,
                  let device = (attributes[.systemNumber] as? NSNumber)?.uint64Value else {
                throw invalid("Could not capture source file identity.")
            }
            self.size = size
            self.modified = modified
            self.inode = inode
            self.device = device
        }
    }

    private let data: Data?
    private let url: URL?
    private let identity: Identity?
    let count: Int

    init(data: Data) {
        self.data = data
        url = nil
        identity = nil
        count = data.count
    }

    init(url: URL) throws {
        let identity = try Identity(url: url)
        data = nil
        self.url = url
        self.identity = identity
        count = identity.size
    }

    func verify() throws {
        guard let url, let identity else { return }
        guard (try? Identity(url: url)) == identity else {
            throw invalid("Source file changed after opening. Reopen the RF map to load more units or export.")
        }
    }

    func read(offset: Int, count length: Int) throws -> Data {
        guard offset >= 0, length >= 0, offset <= count, length <= count - offset else {
            throw invalid("Truncated archive data.")
        }
        try Task.checkCancellation()
        if let data { return data.subdata(in: offset..<(offset + length)) }
        guard let url else { throw invalid("Missing archive source.") }
        try verify()
        let file = try FileHandle(forReadingFrom: url)
        defer { try? file.close() }
        try file.seek(toOffset: UInt64(offset))
        var result = Data()
        result.reserveCapacity(length)
        while result.count < length {
            try Task.checkCancellation()
            let block = try file.read(upToCount: min(1_048_576, length - result.count)) ?? Data()
            guard !block.isEmpty else { throw invalid("Truncated archive data.") }
            result.append(block)
        }
        try verify()
        return result
    }
}

/// NPY's axis order is independent of its C/Fortran byte order. Decode the
/// strides explicitly, retaining singleton axes and the full time dimension.
private struct RFNPYHeader: Sendable {
    let shape: [Int]
    let kind: Character
    let itemSize: Int
    let offset: Int
    let count: Int
    let littleEndian: Bool
    let fortranOrder: Bool

    static func bodyOffset(_ data: Data) throws -> Int {
        guard data.count >= 10, data.prefix(6) == Data([0x93, 0x4e, 0x55, 0x4d, 0x50, 0x59]) else {
            throw invalid("Invalid NPY magic bytes.")
        }
        let major = data[6]
        guard (1...3).contains(major), data[7] == 0 else { throw invalid("Unsupported NPY version.") }
        let start = major == 1 ? 10 : 12
        let headerLength = try data.int(at: 8, width: major == 1 ? 2 : 4)
        return try checkedSum(start, headerLength)
    }

    init(data: Data, fileSize: Int, allowEmpty: Bool = false) throws {
        let body = try Self.bodyOffset(data)
        let major = data[6]
        let start = major == 1 ? 10 : 12
        guard body <= data.count,
              let header = String(data: data.subdata(in: start..<body),
                                  encoding: major == 3 ? .utf8 : .isoLatin1) else {
            throw invalid("Truncated NPY header.")
        }
        func field(_ pattern: String) throws -> String {
            let regex = try NSRegularExpression(pattern: pattern)
            let range = NSRange(header.startIndex..<header.endIndex, in: header)
            let matches = regex.matches(in: header, range: range)
            guard matches.count == 1,
                  let match = matches.first,
                  let value = Range(match.range(at: 1), in: header) else {
                throw invalid("Missing or invalid NPY header field.")
            }
            return String(header[value])
        }
        let descriptor = Array(try field("['\"]descr['\"]\\s*:\\s*['\"]([^'\"]+)['\"]"))
        guard descriptor.count >= 3, "<>=|".contains(descriptor[0]),
              "uifbU".contains(descriptor[1]),
              let width = Int(String(descriptor.dropFirst(2))),
              (descriptor[1] == "U" ? width > 0 : [1, 2, 4, 8].contains(width)),
              descriptor[1] != "f" || [4, 8].contains(width),
              descriptor[1] != "b" || width == 1,
              descriptor[0] != "|" || width == 1 else {
            throw invalid("Unsupported NPY dtype; expected real integer or float data.")
        }
        kind = descriptor[1]
        let byteWidth = width.multipliedReportingOverflow(by: descriptor[1] == "U" ? 4 : 1)
        guard !byteWidth.overflow else { throw invalid("NPY dtype size overflows.") }
        itemSize = byteWidth.partialValue
        littleEndian = descriptor[0] != ">"
        fortranOrder = try field("['\"]fortran_order['\"]\\s*:\\s*(True|False)") == "True"
        let dimensions = try field("['\"]shape['\"]\\s*:\\s*\\(([^)]*)\\)")
        let parts = dimensions.split(separator: ",", omittingEmptySubsequences: false)
        var parsed: [Int] = []
        for (index, part) in parts.enumerated() {
            let token = part.trimmingCharacters(in: .whitespacesAndNewlines)
            if token.isEmpty && index == parts.count - 1 { continue }
            guard let value = Int(token), value >= (allowEmpty ? 0 : 1) else { throw invalid("Invalid NPY dimensions.") }
            parsed.append(value)
        }
        shape = parsed
        var count = 1
        for dimension in shape {
            let product = count.multipliedReportingOverflow(by: dimension)
            guard !product.overflow else { throw invalid("NPY dimensions overflow.") }
            count = product.partialValue
        }
        let byteCount = count.multipliedReportingOverflow(by: itemSize)
        guard !byteCount.overflow, byteCount.partialValue == fileSize - body else {
            throw invalid("NPY data size does not match its declared dimensions.")
        }
        offset = body
        self.count = count
    }

}

/// Reads long standalone Kilosort vectors in bounded chunks. The same NPY
/// header and numeric decoder are used for RF archive members.
struct RFNPYFile: Sendable {
    static let chunkSize = 262_144
    private let source: RFArchiveSource
    private let header: RFNPYHeader
    var count: Int { header.count }
    var shape: [Int] { header.shape }
    let url: URL

    init(_ url: URL, integerVector: Bool = false) throws {
        self.url = url
        let source = try RFArchiveSource(url: url.resolvingSymlinksInPath())
        let prefix = try source.read(offset: 0, count: min(12, source.count))
        let body = try RFNPYHeader.bodyOffset(prefix)
        guard body <= 1_048_576 else { throw invalid("NPY vector header is too large.") }
        let header = try RFNPYHeader(data: source.read(offset: 0, count: body), fileSize: source.count, allowEmpty: true)
        if integerVector {
            guard "iu".contains(header.kind), header.shape.count == 1 ||
                (header.shape.count == 2 && header.shape.contains(1)) else {
                throw invalid("\(url.lastPathComponent) must be an integer vector.")
            }
        }
        self.source = source
        self.header = header
    }

    func values(in range: Range<Int>) throws -> RFNPYArray {
        guard range.lowerBound >= 0, range.upperBound <= count else { throw invalid("Invalid spike range.") }
        let chunk = try source.read(offset: header.offset + range.lowerBound * header.itemSize,
                                    count: range.count * header.itemSize)
        return RFNPYArray(vectorHeader: header, bytes: chunk)
    }

    func positions(in rows: Range<Int>, allowNonfinite: Bool = false) throws -> [CGPoint] {
        guard shape.count == 2, shape[1] == 2, rows.lowerBound >= 0, rows.upperBound <= shape[0] else {
            throw invalid("\(url.lastPathComponent) must contain x/y coordinate pairs.")
        }
        if header.fortranOrder {
            let x = try values(in: rows).doubleValues(allowNonfinite: allowNonfinite)
            let y = try values(in: (shape[0] + rows.lowerBound)..<(shape[0] + rows.upperBound))
                .doubleValues(allowNonfinite: allowNonfinite)
            return x.indices.map { CGPoint(x: x[$0], y: y[$0]) }
        }
        let xy = try values(in: (2 * rows.lowerBound)..<(2 * rows.upperBound)).doubleValues(allowNonfinite: allowNonfinite)
        return stride(from: 0, to: xy.count, by: 2).map { CGPoint(x: xy[$0], y: xy[$0 + 1]) }
    }

    static func unitIDs(in url: URL) throws -> [Int] {
        let clusters = try RFNPYFile(url, integerVector: true)
        var units = Set<Int>()
        for start in stride(from: 0, to: clusters.count, by: chunkSize) {
            let range = start..<min(clusters.count, start + chunkSize)
            units.formUnion(try clusters.values(in: range).integerValues())
        }
        try clusters.verify()
        return units.sorted()
    }

    func verify() throws { try source.verify() }
}

struct RFNPYArray {
    let shape: [Int]
    let kind: Character
    let itemSize: Int
    let bytes: Data
    private let littleEndian: Bool
    private let fortranOrder: Bool

    init(data: Data) throws {
        let header = try RFNPYHeader(data: data, fileSize: data.count)
        shape = header.shape
        kind = header.kind
        itemSize = header.itemSize
        littleEndian = header.littleEndian
        fortranOrder = header.fortranOrder
        bytes = data.subdata(in: header.offset..<data.count)
    }

    fileprivate init(vectorHeader header: RFNPYHeader, bytes: Data) {
        shape = [bytes.count / header.itemSize]
        kind = header.kind
        itemSize = header.itemSize
        littleEndian = header.littleEndian
        fortranOrder = false
        self.bytes = bytes
    }

    func integerValues() throws -> [Int] {
        guard kind == "i" || kind == "u" else { throw invalid("Expected integer NPY data.") }
        return try decode { raw in
            if kind == "i" {
                let signed = signedValue(raw)
                guard let result = Int(exactly: signed) else { throw invalid("Unit ID exceeds Int range.") }
                return result
            }
            guard let result = Int(exactly: raw) else { throw invalid("Unit ID exceeds Int range.") }
            return result
        }
    }

    func doubleValues(allowBoolean: Bool = false, allowNonfinite: Bool = false) throws -> [Double] {
        guard "uif".contains(kind) || (allowBoolean && kind == "b") else {
            throw invalid("Expected numeric NPY data.")
        }
        return try decode { raw in
            let value: Double
            switch kind {
            case "f":
                value = itemSize == 8 ? Double(bitPattern: raw) : Double(Float(bitPattern: UInt32(raw)))
            case "i":
                let integer = signedValue(raw)
                value = Double(integer)
                guard Int64(exactly: value) == integer else {
                    throw invalid("Integer NPY value cannot be represented losslessly as a viewer count.")
                }
            default:
                value = Double(raw)
                guard UInt64(exactly: value) == raw else {
                    throw invalid("Integer NPY value cannot be represented losslessly as a viewer count.")
                }
            }
            guard value.isFinite || allowNonfinite else { throw invalid("NPY values must be finite.") }
            return value
        }
    }

    func stringValue() throws -> String {
        guard kind == "U", shape.isEmpty else { throw invalid("Expected a Unicode NPY scalar.") }
        var scalars = String.UnicodeScalarView()
        for offset in stride(from: 0, to: bytes.count, by: 4) {
            var value: UInt32 = 0
            for index in 0..<4 {
                value |= UInt32(bytes[offset + index]) << ((littleEndian ? index : 3 - index) * 8)
            }
            if value == 0 { continue }
            guard let scalar = UnicodeScalar(value) else { throw invalid("Invalid NPY Unicode scalar.") }
            scalars.append(scalar)
        }
        let value = String(scalars)
        guard !value.isEmpty else { throw invalid("NPY text must not be empty.") }
        return value
    }

    private func signedValue(_ raw: UInt64) -> Int64 {
        let shift = 64 - itemSize * 8
        return Int64(bitPattern: raw << shift) >> shift
    }

    private func decode<T>(_ convert: (UInt64) throws -> T) throws -> [T] {
        let count = bytes.count / itemSize
        return try bytes.withUnsafeBytes { (buffer: UnsafeRawBufferPointer) in
            var result: [T] = []
            result.reserveCapacity(count)
            for index in 0..<count {
                if index.isMultiple(of: 65_536) { try Task.checkCancellation() }
                var storageIndex = index
                if fortranOrder && shape.count > 1 {
                    var remainder = index
                    var stride = count
                    storageIndex = 0
                    for axis in shape.indices.reversed() {
                        stride /= shape[axis]
                        storageIndex += (remainder % shape[axis]) * stride
                        remainder /= shape[axis]
                    }
                }
                let base = storageIndex * itemSize
                var raw: UInt64 = 0
                for byte in 0..<itemSize {
                    let shift = (littleEndian ? byte : itemSize - 1 - byte) * 8
                    raw |= UInt64(buffer[base + byte]) << shift
                }
                result.append(try convert(raw))
            }
            return result
        }
    }
}

private func invalid(_ message: String) -> RFMappingError {
    RFMappingError.invalidData("Indexed RF map: \(message)")
}

private func checkedSum(_ values: Int...) throws -> Int {
    try values.reduce(0) { partial, value in
        let result = partial.addingReportingOverflow(value)
        guard value >= 0, !result.overflow else { throw invalid("Archive offset overflow.") }
        return result.partialValue
    }
}

private extension Data {
    mutating func appendLE<T: FixedWidthInteger>(_ value: T) {
        var little = value.littleEndian
        Swift.withUnsafeBytes(of: &little) { append(contentsOf: $0) }
    }

    func integer(at offset: Int, width: Int) throws -> UInt64 {
        guard offset >= 0, width <= count, offset <= count - width else {
            throw invalid("Truncated archive header.")
        }
        var result: UInt64 = 0
        for byte in 0..<width { result |= UInt64(self[offset + byte]) << (byte * 8) }
        return result
    }

    func int(at offset: Int, width: Int) throws -> Int {
        guard let value = Int(exactly: try integer(at: offset, width: width)) else {
            throw invalid("Archive size exceeds platform limits.")
        }
        return value
    }
}
