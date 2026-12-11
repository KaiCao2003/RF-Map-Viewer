import Foundation
import SQLite3

extension AddOnRepository {
    /// Source catalogs use remote locations for transport and canonical names for installed ZIPs.
    private struct PublishedCatalog: Decodable {
        struct Entry: Decodable {
            let id: String
            let name: String
            let description: String
            let version: String
            let sha256: String
            let api_version: Int
            let contributes: [String]
            let asset: String?
            let download_url: String?
            let install_message: String?
            let symbol: String?
            let tint: String?
            let shortcut: String?
        }
        let schema: Int
        let download_base_url: String?
        let addons: [Entry]
    }

    static func sourceURL(_ text: String, relativeTo base: URL? = nil) throws -> URL {
        guard !text.isEmpty, !text.contains(where: \.isWhitespace),
              let url = URL(string: text, relativeTo: base)?.absoluteURL,
              var parts = URLComponents(url: url, resolvingAgainstBaseURL: false),
              ["http", "https"].contains(parts.scheme?.lowercased()), let host = parts.host, !host.isEmpty,
              parts.user == nil, parts.password == nil else {
            throw addOnError("Enter an HTTP or HTTPS catalog URL without embedded credentials.")
        }
        parts.fragment = nil
        guard let url = parts.url else { throw addOnError("Invalid catalog URL.") }
        return url
    }

    static func decodeSource(_ payload: Data, from source: URL) throws -> [ViewerAddOn] {
        let catalog = try JSONDecoder().decode(PublishedCatalog.self, from: payload)
        guard catalog.schema == 3 else { throw addOnError("Expected a schema 3 add-on catalog.") }
        let base: URL
        if let directory = catalog.download_base_url {
            let url = try sourceURL(directory, relativeTo: source)
            var parts = URLComponents(url: url, resolvingAgainstBaseURL: false)!
            if !parts.percentEncodedPath.hasSuffix("/") { parts.percentEncodedPath += "/" }
            parts.query = nil
            base = parts.url!
        } else { base = source }
        var ids = Set<String>()
        return try catalog.addons.map { entry in
            guard let location = entry.download_url ?? entry.asset, entry.api_version >= 1,
                  !entry.contributes.isEmpty, entry.contributes.allSatisfy({ !$0.isEmpty }),
                  Set(entry.contributes).count == entry.contributes.count else {
                throw addOnError("Invalid add-on metadata for \(entry.id).")
            }
            let url = try sourceURL(location, relativeTo: base)
            let item = ViewerAddOn(id: entry.id, name: entry.name, description: entry.description,
                                   version: entry.version, asset: "\(entry.id)-\(entry.version).zip",
                                   sha256: entry.sha256, api_version: entry.api_version,
                                   contributes: entry.contributes,
                                   source_url: source == officialSource ? "" : source.absoluteString,
                                   download_url: url.absoluteString, install_message: entry.install_message,
                                   symbol: entry.symbol, tint: entry.tint, shortcut: entry.shortcut)
            guard item.valid, ids.insert(item.id).inserted else {
                throw addOnError("Duplicate or invalid add-on \(entry.id).")
            }
            return item
        }
    }
}

/// Shares subscriptions and install transaction boundaries with the Python desktop viewer.
struct AddOnProfile {
    let root: URL
    private var database: URL { root.appendingPathComponent("sources.sqlite3") }

    private func connected<T>(_ operation: (OpaquePointer) throws -> T) throws -> T {
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        var handle: OpaquePointer?
        let status = sqlite3_open_v2(database.path, &handle, SQLITE_OPEN_CREATE | SQLITE_OPEN_READWRITE, nil)
        defer { sqlite3_close(handle) }
        guard status == SQLITE_OK, let handle else { throw addOnError("Could not open the add-on profile.") }
        sqlite3_busy_timeout(handle, 5000)
        return try operation(handle)
    }

    private func execute(_ sql: String, in db: OpaquePointer) throws {
        guard sqlite3_exec(db, sql, nil, nil, nil) == SQLITE_OK else {
            throw addOnError(String(cString: sqlite3_errmsg(db)))
        }
    }

    func transaction<T>(_ work: (OpaquePointer) throws -> T) throws -> T {
        try connected { db in
            try execute("BEGIN IMMEDIATE", in: db)
            do {
                try execute("CREATE TABLE IF NOT EXISTS sources (url TEXT PRIMARY KEY)", in: db)
                let value = try work(db)
                try execute("COMMIT", in: db)
                return value
            } catch {
                _ = sqlite3_exec(db, "ROLLBACK", nil, nil, nil)
                throw error
            }
        }
    }

    func sources() throws -> [URL] {
        guard FileManager.default.fileExists(atPath: database.path) else { return [] }
        return try transaction { db in
            var statement: OpaquePointer?
            guard sqlite3_prepare_v2(db, "SELECT url FROM sources ORDER BY rowid", -1, &statement, nil) == SQLITE_OK else {
                throw addOnError(String(cString: sqlite3_errmsg(db)))
            }
            defer { sqlite3_finalize(statement) }
            var result: [URL] = []
            var row = sqlite3_step(statement)
            while row == SQLITE_ROW {
                let url = try AddOnRepository.sourceURL(String(cString: sqlite3_column_text(statement, 0)))
                if url != AddOnRepository.officialSource { result.append(url) }
                row = sqlite3_step(statement)
            }
            guard row == SQLITE_DONE else { throw addOnError(String(cString: sqlite3_errmsg(db))) }
            return result
        }
    }

    func subscription(_ url: URL, add: Bool) throws {
        try transaction { db in
            let sql = add ? "INSERT OR IGNORE INTO sources VALUES (?)" : "DELETE FROM sources WHERE url = ?"
            var statement: OpaquePointer?
            guard sqlite3_prepare_v2(db, sql, -1, &statement, nil) == SQLITE_OK else {
                throw addOnError(String(cString: sqlite3_errmsg(db)))
            }
            defer { sqlite3_finalize(statement) }
            try url.absoluteString.withCString { text in
                guard sqlite3_bind_text(statement, 1, text, -1, nil) == SQLITE_OK,
                      sqlite3_step(statement) == SQLITE_DONE else { throw addOnError(String(cString: sqlite3_errmsg(db))) }
            }
        }
    }
}
