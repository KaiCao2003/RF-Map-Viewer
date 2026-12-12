import Foundation
import Darwin

/// Captured from the open file before decoding. A path or a modification date
/// alone cannot distinguish replacement or an edit with a restored timestamp.
struct RecordingFileVersion: Sendable {
    let url: URL
    private let original: URL
    private let identity: stat

    init?(url: URL, descriptor: Int32) {
        var info = stat()
        guard fstat(descriptor, &info) == 0, info.st_mode & S_IFMT == S_IFREG else { return nil }
        original = url.standardizedFileURL
        self.url = original.resolvingSymlinksInPath()
        identity = info
    }

    private func matches(_ other: stat) -> Bool {
        identity.st_dev == other.st_dev && identity.st_ino == other.st_ino && identity.st_size == other.st_size &&
            identity.st_mtimespec.tv_sec == other.st_mtimespec.tv_sec &&
            identity.st_mtimespec.tv_nsec == other.st_mtimespec.tv_nsec &&
            identity.st_ctimespec.tv_sec == other.st_ctimespec.tv_sec &&
            identity.st_ctimespec.tv_nsec == other.st_ctimespec.tv_nsec
    }

    var unchanged: Bool {
        var current = stat()
        return original.resolvingSymlinksInPath() == url && lstat(url.path, &current) == 0 && matches(current)
    }

}

extension RecordingFileVersion {
    func saveLabels(indexed: Bool, previous: [String]?, labels: [String]) throws {
        let changed = RFMappingError.invalidData("The RF file changed. Reload it before saving labels.")
        guard unchanged else { throw changed }
        guard identity.st_mode & 0o222 != 0 else { throw RFMappingError.invalidData("This RF file is read-only.") }
        // Require write permission on the file as well as on its parent folder.
        let fd = open(url.path, O_RDWR | O_CLOEXEC | O_NOFOLLOW)
        guard fd >= 0 else { throw Self.posixError() }
        defer { close(fd) }
        var current = stat()
        guard fstat(fd, &current) == 0, matches(current) else { throw changed }

        let temp = url.deletingLastPathComponent().appendingPathComponent(".rf-labels-\(UUID().uuidString)")
        let out = open(temp.path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0o600)
        guard out >= 0 else { throw Self.posixError() }
        let output = FileHandle(fileDescriptor: out, closeOnDealloc: false)
        defer {
            try? output.close()
            try? FileManager.default.removeItem(at: temp)
        }

        if indexed {
            let archive = try IndexedRFArchive(url: url)
            let array = try archive.array(named: "metadata")
            guard array.kind == "u", array.itemSize == 1, array.shape.count == 1 else {
                throw RFMappingError.invalidData("Expected a UTF-8 uint8 metadata vector.")
            }
            let edit = try LabelEdit(bytes: array.bytes, previous: previous, labels: labels)
            var json = array.bytes
            json.replaceSubrange(edit.range, with: edit.replacement)
            try archive.writeReplacingMetadata(json, to: output)
            let result = try IndexedRFArchive(url: temp)
            guard result.arrayNames == archive.arrayNames, try result.array(named: "metadata").bytes == json else {
                throw RFMappingError.invalidData("Could not verify the updated archive.")
            }
        } else {
            let bytes = try Data(contentsOf: url, options: .mappedIfSafe)
            let edit = try LabelEdit(bytes: bytes, previous: previous, labels: labels)
            try output.write(contentsOf: bytes[..<edit.range.lowerBound])
            try output.write(contentsOf: edit.replacement)
            try output.write(contentsOf: bytes[edit.range.upperBound...])
        }
        guard fchmod(out, identity.st_mode & 0o777) == 0,
              fcopyfile(fd, out, nil, copyfile_flags_t(COPYFILE_XATTR | COPYFILE_ACL)) == 0 else { throw Self.posixError() }
        try output.synchronize()
        try output.close()

        // Serialize the identity check and publish with Python's File Labels editor.
        try Task.checkCancellation()
        guard flock(fd, LOCK_EX) == 0 else { throw Self.posixError() }
        guard unchanged else { throw changed }
        guard rename(temp.path, url.path) == 0 else { throw Self.posixError() }
    }

    private static func posixError() -> POSIXError {
        POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO)
    }
}

/// Locate exactly one top-level string array without serializing scientific
/// numbers, unknown fields, nested labels, or whitespace back through JSON.
private struct LabelEdit {
    let range: Range<Int>
    let replacement: Data

    init(bytes: Data, previous: [String]?, labels: [String]) throws {
        let invalid = RFMappingError.invalidData("The RF file has invalid, duplicate or changed label metadata.")
        let decoder = JSONDecoder()
        let (opening, existing) = try bytes.withUnsafeBytes { (raw: UnsafeRawBufferPointer) -> (Int, Range<Int>?) in
            var i = bytes.starts(with: [0xef, 0xbb, 0xbf]) ? 3 : 0
            func skipSpaces() {
                while i < raw.count && (raw[i] == 32 || raw[i] == 9 || raw[i] == 10 || raw[i] == 13) { i += 1 }
            }
            skipSpaces()
            guard i < raw.count, raw[i] == 123 else { throw invalid }
            let opening = i + 1
            var depth = 0
            var arrayStart: Int?
            var existing: Range<Int>?
            while i < raw.count {
                let token = raw[i]
                i += 1
                switch token {
                case 34: // Skip all strings, including escaped quotes and brackets.
                    let start = i - 1
                    while i < raw.count, raw[i] != 34 {
                        if raw[i] == 92 { i += 1 }
                        i += 1
                    }
                    guard i < raw.count else { throw invalid }
                    i += 1
                    guard depth == 1 else { continue }
                    let end = i
                    skipSpaces()
                    guard i < raw.count, raw[i] == 58,
                          try decoder.decode(String.self, from: bytes[start..<end]) == "rfmapFileLabels" else { continue }
                    guard existing == nil, arrayStart == nil else { throw invalid }
                    i += 1
                    skipSpaces()
                    guard i < raw.count, raw[i] == 91 else { throw invalid }
                    arrayStart = i
                case 91, 123: depth += 1
                case 93, 125:
                    depth -= 1
                    if depth == 1, let start = arrayStart {
                        guard token == 93, let previous,
                              try decoder.decode([String].self, from: bytes[start..<i]) == previous else { throw invalid }
                        existing = start..<i
                        arrayStart = nil
                    }
                default: break
                }
            }
            guard depth == 0, (existing != nil) == (previous != nil) else { throw invalid }
            return (opening, existing)
        }
        let array = try JSONEncoder().encode(labels)
        if let existing {
            range = existing
            replacement = array
        } else {
            range = opening..<opening
            replacement = Data("\"rfmapFileLabels\":".utf8) + array + Data([44])
        }
    }
}
