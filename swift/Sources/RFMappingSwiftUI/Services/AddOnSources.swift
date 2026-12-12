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
                                   source_url: officialURLs.contains(source) ? "" : source.absoluteString,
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

    func transaction<T>(_ work: (OpaquePointer) throws -> T) throws -> T {
        try ProfileDatabase(url: database).transaction { db in
            try db.execute("CREATE TABLE IF NOT EXISTS sources (url TEXT PRIMARY KEY)")
            return try work(db.handle)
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
                if !AddOnRepository.officialURLs.contains(url) { result.append(url) }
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
