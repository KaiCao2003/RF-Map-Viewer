import Foundation
import SQLite3

/// Both desktop viewers can update the same profile. Take the write lock
/// before reading an installation receipt or deciding to import history.
final class ProfileDatabase {
    let handle: OpaquePointer

    init(url: URL) throws {
        try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        var db: OpaquePointer?
        guard sqlite3_open_v2(url.path, &db, SQLITE_OPEN_CREATE | SQLITE_OPEN_READWRITE, nil) == SQLITE_OK,
              let db else {
            sqlite3_close(db)
            throw RFMappingError.invalidData("Could not open the viewer profile.")
        }
        handle = db
        sqlite3_busy_timeout(handle, 5000)
    }

    deinit { sqlite3_close(handle) }

    func execute(_ sql: String, binding text: String? = nil, row: (OpaquePointer) -> Void = { _ in }) throws {
        var statement: OpaquePointer?
        guard sqlite3_prepare_v2(handle, sql, -1, &statement, nil) == SQLITE_OK, let statement else { throw error }
        defer { sqlite3_finalize(statement) }
        if let text {
            let transient = unsafeBitCast(-1, to: sqlite3_destructor_type.self)
            guard sqlite3_bind_text(statement, 1, text, -1, transient) == SQLITE_OK else { throw error }
        }
        var status = sqlite3_step(statement)
        while status == SQLITE_ROW {
            row(statement)
            status = sqlite3_step(statement)
        }
        if status != SQLITE_DONE { throw error }
    }

    private var error: RFMappingError { .invalidData(String(cString: sqlite3_errmsg(handle))) }

    func transaction<T>(_ work: (ProfileDatabase) throws -> T) throws -> T {
        try execute("BEGIN IMMEDIATE")
        do {
            let result = try work(self)
            try execute("COMMIT")
            return result
        } catch {
            try? execute("ROLLBACK")
            throw error
        }
    }
}
