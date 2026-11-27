import Foundation
import SQLite3

/// One compact record from Prism's chat-memory database (`prism_chat_memory.db`).
///
/// `text` is already shortened for display: the store never hands the UI more
/// than `PrismChatMemoryStore.entryCharacterLimit` characters per row.
public struct PrismChatMemoryEntry: Identifiable, Equatable, Sendable {
    public let id: Int64
    public let sessionID: String
    public let text: String
    public let createdAt: Date
    public let pinned: Bool

    public init(id: Int64, sessionID: String, text: String, createdAt: Date, pinned: Bool) {
        self.id = id
        self.sessionID = sessionID
        self.text = text
        self.createdAt = createdAt
        self.pinned = pinned
    }
}

/// A read-only view of the chat-memory database for the future memory panel.
///
/// `totalEntries` and `sessionCount` describe the whole database; `entries`
/// is the filtered, newest-first page bounded by the requested limit.
public struct PrismChatMemorySnapshot: Equatable, Sendable {
    public let databaseExists: Bool
    public let totalEntries: Int
    public let sessionCount: Int
    public let databaseSizeBytes: Int64
    public let entries: [PrismChatMemoryEntry]

    public init(
        databaseExists: Bool,
        totalEntries: Int,
        sessionCount: Int,
        databaseSizeBytes: Int64,
        entries: [PrismChatMemoryEntry]
    ) {
        self.databaseExists = databaseExists
        self.totalEntries = totalEntries
        self.sessionCount = sessionCount
        self.databaseSizeBytes = databaseSizeBytes
        self.entries = entries
    }
}

/// SQLite reader and explicit deleter for Prism's chat memory.
///
/// Reads open the database `READONLY` with a short `busy_timeout`, so a running
/// Prism Core that is writing a checkpoint never stalls the UI for long. Writes
/// happen only in `deleteEntry(id:)` and `deleteAll()`, which are explicit user
/// actions; neither creates a database that does not exist.
public struct PrismChatMemoryStore: Sendable {
    public static let databaseFileName = "prism_chat_memory.db"
    /// The UI never receives more than this many characters per entry.
    public static let entryCharacterLimit = 400
    /// Short enough that a concurrent Core write cannot freeze the panel.
    public static let busyTimeoutMilliseconds: Int32 = 250

    public let databaseURL: URL

    /// - Parameter databaseURL: `nil` resolves the runtime home the same way
    ///   `PrismGatewayRuntime.shared` does (including `--core-preview`), so the
    ///   panel reads the database the Core actually writes.
    public init(databaseURL: URL? = nil) {
        self.databaseURL = (databaseURL ?? Self.defaultDatabaseURL()).standardizedFileURL
    }

    /// `<runtime home>/prism_chat_memory.db` for the current process.
    ///
    /// `PrismGatewayRuntime` is `@MainActor`; this helper uses its nonisolated
    /// resolution path to produce the identical runtime home off the main actor.
    public static func defaultDatabaseURL(
        arguments: [String] = ProcessInfo.processInfo.arguments,
        environment: [String: String] = ProcessInfo.processInfo.environment,
        userHomeURL: URL = URL(fileURLWithPath: NSHomeDirectory(), isDirectory: true),
        resourcesURL: URL? = Bundle.main.resourceURL
    ) -> URL {
        let runtimeHome = (try? PrismGatewayRuntime.resolveRuntimeHome(
            resourcesURL: resourcesURL,
            userHomeURL: userHomeURL,
            environment: environment,
            arguments: arguments
        )) ?? PrismGatewayRuntime.appOwnedRuntimeHome(userHomeURL: userHomeURL)
        return runtimeHome.appendingPathComponent(databaseFileName, isDirectory: false)
    }

    // MARK: - Reading

    /// Newest-first page plus database-wide counters.
    ///
    /// A missing file, a missing `entries` table and a corrupt file all produce
    /// an empty snapshot instead of throwing or crashing.
    public func snapshot(limit: Int = 50, query: String = "") -> PrismChatMemorySnapshot {
        guard FileManager.default.fileExists(atPath: databaseURL.path) else {
            return PrismChatMemorySnapshot(
                databaseExists: false,
                totalEntries: 0,
                sessionCount: 0,
                databaseSizeBytes: 0,
                entries: []
            )
        }

        let size = databaseFileSize()

        // A read-only connection can fail on a WAL database whose sidecars are
        // not readable; retrying read-write (never CREATE) still writes nothing.
        if let result = readSnapshot(readOnly: true, limit: limit, query: query, size: size) { return result }
        if let result = readSnapshot(readOnly: false, limit: limit, query: query, size: size) { return result }

        return PrismChatMemorySnapshot(
            databaseExists: true,
            totalEntries: 0,
            sessionCount: 0,
            databaseSizeBytes: size,
            entries: []
        )
    }

    private func readSnapshot(
        readOnly: Bool,
        limit: Int,
        query: String,
        size: Int64
    ) -> PrismChatMemorySnapshot? {
        withConnection(readOnly: readOnly) { database -> PrismChatMemorySnapshot? in
            guard self.tableExists(database, named: "entries") else { return nil }
            let total = self.scalarInt(database, "SELECT COUNT(*) FROM entries") ?? 0
            let sessions = self.scalarInt(database, "SELECT COUNT(DISTINCT session_id) FROM entries") ?? 0
            let unicodeLower = self.registerUnicodeLowerFunction(in: database)
            let entries = self.fetchEntries(
                database,
                limit: limit,
                query: query,
                unicodeLowerAvailable: unicodeLower
            )
            return PrismChatMemorySnapshot(
                databaseExists: true,
                totalEntries: total,
                sessionCount: sessions,
                databaseSizeBytes: size,
                entries: entries
            )
        } ?? nil
    }

    // MARK: - Explicit deletion

    /// Deletes one entry; returns whether a row was actually removed.
    @discardableResult
    public func deleteEntry(id: Int64) -> Bool {
        withConnection(readOnly: false) { database in
            var statement: OpaquePointer?
            guard sqlite3_prepare_v2(database, "DELETE FROM entries WHERE id = ?", -1, &statement, nil) == SQLITE_OK,
                  let statement else {
                return false
            }
            defer { sqlite3_finalize(statement) }
            sqlite3_bind_int64(statement, 1, id)
            guard sqlite3_step(statement) == SQLITE_DONE else { return false }
            return sqlite3_changes(database) > 0
        } ?? false
    }

    /// Deletes every entry; returns the number of removed rows.
    ///
    /// Snapshot counters are intentionally not cached: the next `snapshot()`
    /// re-reads the database.
    @discardableResult
    public func deleteAll() -> Int {
        withConnection(readOnly: false) { database in
            guard self.tableExists(database, named: "entries") else { return 0 }
            guard sqlite3_exec(database, "BEGIN IMMEDIATE", nil, nil, nil) == SQLITE_OK else { return 0 }
            guard sqlite3_exec(database, "DELETE FROM entries", nil, nil, nil) == SQLITE_OK else {
                _ = sqlite3_exec(database, "ROLLBACK", nil, nil, nil)
                return 0
            }
            let deleted = Int(sqlite3_changes(database))
            // The FTS triggers normally remove the index rows; this also covers
            // databases whose triggers were dropped by hand.
            if self.tableExists(database, named: "entries_fts") {
                _ = sqlite3_exec(database, "DELETE FROM entries_fts", nil, nil, nil)
            }
            guard sqlite3_exec(database, "COMMIT", nil, nil, nil) == SQLITE_OK else {
                _ = sqlite3_exec(database, "ROLLBACK", nil, nil, nil)
                return 0
            }
            return deleted
        } ?? 0
    }

    // MARK: - Connection

    private func withConnection<T>(readOnly: Bool, _ body: (OpaquePointer) -> T) -> T? {
        var handle: OpaquePointer?
        let flags: Int32 = readOnly ? SQLITE_OPEN_READONLY : SQLITE_OPEN_READWRITE
        let openResult = sqlite3_open_v2(databaseURL.path, &handle, flags, nil)
        guard openResult == SQLITE_OK, let database = handle else {
            if let handle { sqlite3_close(handle) }
            return nil
        }
        defer { sqlite3_close(database) }

        sqlite3_busy_timeout(database, Self.busyTimeoutMilliseconds)
        _ = sqlite3_exec(
            database,
            "PRAGMA busy_timeout = \(Self.busyTimeoutMilliseconds)",
            nil,
            nil,
            nil
        )
        return body(database)
    }

    private func databaseFileSize() -> Int64 {
        guard let attributes = try? FileManager.default.attributesOfItem(atPath: databaseURL.path),
              let size = attributes[.size] as? NSNumber else {
            return 0
        }
        return size.int64Value
    }

    // MARK: - Queries

    private func tableExists(_ database: OpaquePointer, named name: String) -> Bool {
        var statement: OpaquePointer?
        let sql = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ? LIMIT 1"
        guard sqlite3_prepare_v2(database, sql, -1, &statement, nil) == SQLITE_OK else { return false }
        defer { sqlite3_finalize(statement) }
        sqlite3_bind_text(statement, 1, name, -1, prismChatMemoryTransient)
        return sqlite3_step(statement) == SQLITE_ROW
    }

    private func scalarInt(_ database: OpaquePointer, _ sql: String) -> Int? {
        var statement: OpaquePointer?
        guard sqlite3_prepare_v2(database, sql, -1, &statement, nil) == SQLITE_OK else { return nil }
        defer { sqlite3_finalize(statement) }
        guard sqlite3_step(statement) == SQLITE_ROW else { return nil }
        return Int(sqlite3_column_int64(statement, 0))
    }

    private func fetchEntries(
        _ database: OpaquePointer,
        limit: Int,
        query: String,
        unicodeLowerAvailable: Bool
    ) -> [PrismChatMemoryEntry] {
        guard limit > 0 else { return [] }
        let trimmedQuery = query.trimmingCharacters(in: .whitespacesAndNewlines)
        let filtersInSQL = !trimmedQuery.isEmpty && unicodeLowerAvailable

        var sql = "SELECT id, session_id, text, created_at, pinned FROM entries"
        if filtersInSQL {
            sql += " WHERE lower(text) LIKE lower(?) ESCAPE '\\'"
        }
        sql += " ORDER BY created_at DESC, id DESC"
        if trimmedQuery.isEmpty || filtersInSQL {
            sql += " LIMIT ?"
        }

        var statement: OpaquePointer?
        guard sqlite3_prepare_v2(database, sql, -1, &statement, nil) == SQLITE_OK, let statement else {
            return []
        }
        defer { sqlite3_finalize(statement) }

        var bindingIndex: Int32 = 1
        if filtersInSQL {
            let pattern = "%\(Self.escapedLikePattern(trimmedQuery))%"
            sqlite3_bind_text(statement, bindingIndex, pattern, -1, prismChatMemoryTransient)
            bindingIndex += 1
        }
        if trimmedQuery.isEmpty || filtersInSQL {
            sqlite3_bind_int(statement, bindingIndex, Int32(clamping: limit))
        }

        var entries: [PrismChatMemoryEntry] = []
        while sqlite3_step(statement) == SQLITE_ROW {
            entries.append(entry(from: statement))
        }

        // Only reachable when the Unicode `lower()` override could not be
        // registered; keeps Cyrillic search correct at the cost of a full scan.
        if !trimmedQuery.isEmpty && !filtersInSQL {
            entries = entries.filter { $0.text.range(of: trimmedQuery, options: [.caseInsensitive]) != nil }
            if entries.count > limit {
                entries.removeLast(entries.count - limit)
            }
        }
        return entries
    }

    private func entry(from statement: OpaquePointer) -> PrismChatMemoryEntry {
        PrismChatMemoryEntry(
            id: sqlite3_column_int64(statement, 0),
            sessionID: stringColumn(statement, index: 1),
            text: Self.truncatedText(stringColumn(statement, index: 2)),
            createdAt: Date(timeIntervalSince1970: sqlite3_column_double(statement, 3)),
            pinned: sqlite3_column_int(statement, 4) != 0
        )
    }

    private func stringColumn(_ statement: OpaquePointer, index: Int32) -> String {
        guard let value = sqlite3_column_text(statement, index) else { return "" }
        return String(cString: value)
    }

    // MARK: - Helpers

    private static func truncatedText(_ text: String) -> String {
        guard text.count > entryCharacterLimit else { return text }
        return String(text.prefix(entryCharacterLimit))
    }

    /// Escapes LIKE wildcards so the user's `%` and `_` are literal characters.
    private static func escapedLikePattern(_ value: String) -> String {
        var escaped = ""
        escaped.reserveCapacity(value.count)
        for character in value {
            if character == "\\" || character == "%" || character == "_" {
                escaped.append("\\")
            }
            escaped.append(character)
        }
        return escaped
    }

    /// SQLite's built-in `lower()` only folds ASCII. Overriding it per
    /// connection makes `lower()` (and therefore LIKE) case-insensitive for
    /// Cyrillic too, without ICU or a custom SQL operator.
    private func registerUnicodeLowerFunction(in database: OpaquePointer) -> Bool {
        sqlite3_create_function_v2(
            database,
            "lower",
            1,
            SQLITE_UTF8 | SQLITE_DETERMINISTIC,
            nil,
            prismChatMemoryUnicodeLower,
            nil,
            nil,
            nil
        ) == SQLITE_OK
    }
}

// MARK: - SQLite glue

private let prismChatMemoryTransient = unsafeBitCast(-1, to: sqlite3_destructor_type.self)

private func prismChatMemoryUnicodeLower(
    _ context: OpaquePointer?,
    _ argumentCount: Int32,
    _ arguments: UnsafeMutablePointer<OpaquePointer?>?
) {
    guard let context,
          argumentCount == 1,
          let arguments,
          let value = sqlite3_value_text(arguments[0]) else {
        sqlite3_result_null(context)
        return
    }
    let lowered = String(cString: value).lowercased()
    sqlite3_result_text(context, lowered, -1, prismChatMemoryTransient)
}
