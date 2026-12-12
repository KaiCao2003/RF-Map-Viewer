import AppKit
import Observation
import SQLite3

struct RecentDocumentHistory {
    let database: URL
    private let limit = 20

    func update(adding url: URL? = nil, clear: Bool = false, legacy: () -> [URL] = { [] }) throws -> [URL] {
        let db = try ProfileDatabase(url: database)
        func version() throws -> Int32 {
            var value: Int32 = 0
            try db.execute("PRAGMA user_version") { value = sqlite3_column_int($0, 0) }
            return value
        }
        func insert(_ url: URL) throws {
            try db.execute("INSERT OR REPLACE INTO recent (path_key, path) VALUES (?1, ?1)",
                           binding: url.standardizedFileURL.path)
        }
        if try version() == 0 || clear || url != nil {
            try db.transaction { db in
                if try version() == 0 {
                    try db.execute("CREATE TABLE recent (path_key TEXT UNIQUE, path TEXT NOT NULL)")
                    if !clear {
                        for item in legacy().filter(\.isFileURL).prefix(limit).reversed() { try insert(item) }
                    }
                    try db.execute("PRAGMA user_version = 1")
                }
                if clear {
                    try db.execute("DELETE FROM recent")
                } else if let url {
                    try insert(url)
                    try db.execute("DELETE FROM recent WHERE rowid NOT IN (SELECT rowid FROM recent ORDER BY rowid DESC LIMIT \(limit))")
                }
            }
        }
        var urls: [URL] = []
        try db.execute("SELECT path FROM recent ORDER BY rowid DESC LIMIT \(limit)") { statement in
            urls.append(URL(fileURLWithPath: String(cString: sqlite3_column_text(statement, 0)), isDirectory: false))
        }
        return urls
    }
}

@MainActor
@Observable
final class RecentDocuments {
    static let shared = RecentDocuments()

    private(set) var urls: [URL] = []
    private let history = RecentDocumentHistory(database: FileManager.default
        .urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("RF Map Viewer/recent-files.sqlite3"))

    init() {
        refresh()
    }

    func refresh() {
        updateHistory()
    }

    func record(_ url: URL) {
        NSDocumentController.shared.noteNewRecentDocumentURL(url)
        updateHistory(adding: url)
    }

    func clear() {
        NSDocumentController.shared.clearRecentDocuments(nil)
        updateHistory(clear: true)
    }

    private func updateHistory(adding url: URL? = nil, clear: Bool = false) {
        do {
            urls = try history.update(adding: url, clear: clear) { NSDocumentController.shared.recentDocumentURLs }
        } catch {
            NSLog("RF Map Viewer recent files unavailable: %@", error.localizedDescription)
            urls = NSDocumentController.shared.recentDocumentURLs
        }
    }
}
