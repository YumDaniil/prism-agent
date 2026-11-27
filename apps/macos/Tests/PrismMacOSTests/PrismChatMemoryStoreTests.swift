import XCTest
import SQLite3

@testable import PrismMacOS

final class PrismChatMemoryStoreTests: XCTestCase {
    private var temporaryDirectories: [URL] = []

    override func tearDown() {
        for directory in temporaryDirectories {
            try? FileManager.default.removeItem(at: directory)
        }
        temporaryDirectories.removeAll()
        super.tearDown()
    }

    // MARK: - Snapshot

    func testSnapshotReportsCountsSessionsSizeAndNewestFirst() throws {
        let databaseURL = try makeDatabaseURL()
        try createDatabase(at: databaseURL, entries: [
            SeedEntry(sessionID: "session-a", text: "Первый ход", createdAt: 1_000, pinned: true),
            SeedEntry(sessionID: "session-b", text: "Второй ход", createdAt: 2_000),
            SeedEntry(sessionID: "session-a", text: "Третий ход", createdAt: 3_000)
        ])
        let store = PrismChatMemoryStore(databaseURL: databaseURL)

        let snapshot = store.snapshot()

        XCTAssertTrue(snapshot.databaseExists)
        XCTAssertEqual(snapshot.totalEntries, 3)
        XCTAssertEqual(snapshot.sessionCount, 2)
        XCTAssertEqual(snapshot.entries.map(\.text), ["Третий ход", "Второй ход", "Первый ход"])
        XCTAssertEqual(snapshot.entries.map(\.id), [3, 2, 1])
        XCTAssertEqual(snapshot.entries.first?.sessionID, "session-a")
        XCTAssertEqual(snapshot.entries.first?.createdAt, Date(timeIntervalSince1970: 3_000))
        XCTAssertEqual(snapshot.entries.last?.pinned, true)
        XCTAssertEqual(snapshot.entries.first?.pinned, false)

        let fileSize = try XCTUnwrap(
            try FileManager.default.attributesOfItem(atPath: databaseURL.path)[.size] as? NSNumber
        ).int64Value
        XCTAssertEqual(snapshot.databaseSizeBytes, fileSize)
        XCTAssertGreaterThan(snapshot.databaseSizeBytes, 0)
    }

    func testSnapshotLimitBoundsRowsButNotDatabaseTotals() throws {
        let databaseURL = try makeDatabaseURL()
        try createDatabase(at: databaseURL, entries: [
            SeedEntry(sessionID: "session-a", text: "one", createdAt: 100),
            SeedEntry(sessionID: "session-b", text: "two", createdAt: 200),
            SeedEntry(sessionID: "session-c", text: "three", createdAt: 300)
        ])
        let store = PrismChatMemoryStore(databaseURL: databaseURL)

        let snapshot = store.snapshot(limit: 2)

        XCTAssertEqual(snapshot.entries.map(\.text), ["three", "two"])
        XCTAssertEqual(snapshot.totalEntries, 3)
        XCTAssertEqual(snapshot.sessionCount, 3)
        XCTAssertTrue(store.snapshot(limit: 0).entries.isEmpty)
    }

    // MARK: - Search

    func testSearchFiltersBySubstringCaseInsensitivelyIncludingCyrillic() throws {
        let databaseURL = try makeDatabaseURL()
        try createDatabase(at: databaseURL, entries: [
            SeedEntry(sessionID: "session-a", text: "Пользователь: Привет, мир", createdAt: 100),
            SeedEntry(sessionID: "session-b", text: "Ассистент: Docker Compose запущен", createdAt: 200),
            SeedEntry(sessionID: "session-a", text: "Заметка: сборка завершена", createdAt: 300)
        ])
        let store = PrismChatMemoryStore(databaseURL: databaseURL)

        XCTAssertEqual(store.snapshot(query: "привет").entries.map(\.text), ["Пользователь: Привет, мир"])
        XCTAssertEqual(store.snapshot(query: "ПРИВЕТ").entries.count, 1)
        XCTAssertEqual(store.snapshot(query: "Пользователь").entries.count, 1)
        XCTAssertEqual(store.snapshot(query: "docker").entries.count, 1)
        XCTAssertEqual(store.snapshot(query: "DOCKER").entries.count, 1)
        XCTAssertEqual(store.snapshot(query: "запущен").entries.count, 1)
        XCTAssertTrue(store.snapshot(query: "нет-такой-строки").entries.isEmpty)

        let filtered = store.snapshot(limit: 1, query: "ход")
        XCTAssertTrue(filtered.entries.isEmpty)
        XCTAssertEqual(filtered.totalEntries, 3)
        XCTAssertEqual(filtered.sessionCount, 2)
    }

    func testSearchTreatsLikeWildcardsAsLiteralCharacters() throws {
        let databaseURL = try makeDatabaseURL()
        try createDatabase(at: databaseURL, entries: [
            SeedEntry(sessionID: "session-a", text: "Заметка: snake_case и 100% готово", createdAt: 100),
            SeedEntry(sessionID: "session-b", text: "Обычная запись без символов", createdAt: 200)
        ])
        let store = PrismChatMemoryStore(databaseURL: databaseURL)

        XCTAssertEqual(store.snapshot(query: "100%").entries.count, 1)
        XCTAssertEqual(store.snapshot(query: "snake_case").entries.count, 1)
        XCTAssertTrue(store.snapshot(query: "snakeXcase").entries.isEmpty)
        XCTAssertEqual(store.snapshot(query: "%").entries.count, 1)
    }

    // MARK: - Deletion

    func testDeleteEntryRemovesOnlyThatRowAndNextSnapshotReflectsIt() throws {
        let databaseURL = try makeDatabaseURL()
        try createDatabase(at: databaseURL, entries: [
            SeedEntry(sessionID: "session-a", text: "first", createdAt: 100),
            SeedEntry(sessionID: "session-b", text: "second", createdAt: 200),
            SeedEntry(sessionID: "session-a", text: "third", createdAt: 300)
        ])
        let store = PrismChatMemoryStore(databaseURL: databaseURL)
        let targetID = try XCTUnwrap(store.snapshot().entries.first { $0.text == "second" }?.id)

        XCTAssertTrue(store.deleteEntry(id: targetID))

        let snapshot = store.snapshot()
        XCTAssertEqual(snapshot.totalEntries, 2)
        XCTAssertEqual(snapshot.sessionCount, 1)
        XCTAssertEqual(snapshot.entries.map(\.text), ["third", "first"])
        XCTAssertFalse(snapshot.entries.contains { $0.id == targetID })
        XCTAssertFalse(store.deleteEntry(id: targetID))
        XCTAssertFalse(store.deleteEntry(id: 999_999))
    }

    func testDeleteAllRemovesEveryEntryAndReportsActualCount() throws {
        let databaseURL = try makeDatabaseURL()
        try createDatabase(at: databaseURL, entries: [
            SeedEntry(sessionID: "session-a", text: "one", createdAt: 100, pinned: true),
            SeedEntry(sessionID: "session-b", text: "two", createdAt: 200),
            SeedEntry(sessionID: "session-a", text: "three", createdAt: 300)
        ])
        let store = PrismChatMemoryStore(databaseURL: databaseURL)

        XCTAssertEqual(store.deleteAll(), 3)

        let snapshot = store.snapshot()
        XCTAssertTrue(snapshot.databaseExists)
        XCTAssertEqual(snapshot.totalEntries, 0)
        XCTAssertEqual(snapshot.sessionCount, 0)
        XCTAssertTrue(snapshot.entries.isEmpty)
        XCTAssertEqual(store.deleteAll(), 0)
    }

    func testDeleteAllKeepsFullTextIndexConsistent() throws {
        let databaseURL = try makeDatabaseURL()
        let database = try openDatabase(at: databaseURL, create: true)
        try execute(database, Self.entriesSchema)
        try execute(database, "CREATE VIRTUAL TABLE entries_fts USING fts5(text);")
        try execute(database, """
        CREATE TRIGGER entries_fts_ai AFTER INSERT ON entries BEGIN
            INSERT INTO entries_fts(rowid, text) VALUES (new.id, new.text);
        END;
        CREATE TRIGGER entries_fts_ad AFTER DELETE ON entries BEGIN
            DELETE FROM entries_fts WHERE rowid = old.id;
        END;
        """)
        try insert(SeedEntry(sessionID: "session-a", text: "alpha", createdAt: 100), into: database, index: 0)
        try insert(SeedEntry(sessionID: "session-b", text: "beta", createdAt: 200), into: database, index: 1)
        XCTAssertEqual(try scalar(database, "SELECT COUNT(*) FROM entries_fts"), 2)
        sqlite3_close(database)

        XCTAssertEqual(PrismChatMemoryStore(databaseURL: databaseURL).deleteAll(), 2)

        let verifier = try openDatabase(at: databaseURL, create: false)
        defer { sqlite3_close(verifier) }
        XCTAssertEqual(try scalar(verifier, "SELECT COUNT(*) FROM entries"), 0)
        XCTAssertEqual(try scalar(verifier, "SELECT COUNT(*) FROM entries_fts"), 0)
    }

    // MARK: - Degraded inputs

    func testMissingDatabaseReturnsEmptySnapshotAndIsNotCreated() throws {
        let databaseURL = try makeDatabaseURL()
        let store = PrismChatMemoryStore(databaseURL: databaseURL)

        let snapshot = store.snapshot()

        XCTAssertFalse(snapshot.databaseExists)
        XCTAssertEqual(snapshot.totalEntries, 0)
        XCTAssertEqual(snapshot.sessionCount, 0)
        XCTAssertEqual(snapshot.databaseSizeBytes, 0)
        XCTAssertTrue(snapshot.entries.isEmpty)
        XCTAssertFalse(store.deleteEntry(id: 1))
        XCTAssertEqual(store.deleteAll(), 0)
        XCTAssertFalse(FileManager.default.fileExists(atPath: databaseURL.path))
    }

    func testCorruptFileReturnsEmptySnapshotWithoutCrashing() throws {
        let databaseURL = try makeDatabaseURL()
        let payload = Data(repeating: 0x41, count: 4_096)
        try payload.write(to: databaseURL)
        let store = PrismChatMemoryStore(databaseURL: databaseURL)

        let snapshot = store.snapshot()

        XCTAssertEqual(snapshot.totalEntries, 0)
        XCTAssertEqual(snapshot.sessionCount, 0)
        XCTAssertTrue(snapshot.entries.isEmpty)
        XCTAssertEqual(snapshot.databaseSizeBytes, Int64(payload.count))
        XCTAssertFalse(store.deleteEntry(id: 1))
        XCTAssertEqual(store.deleteAll(), 0)
    }

    // MARK: - Presentation limits

    func testLongTextIsTruncatedTo400Characters() throws {
        let longText = String(repeating: "ж", count: 900)
        let databaseURL = try makeDatabaseURL()
        try createDatabase(at: databaseURL, entries: [
            SeedEntry(sessionID: "session-a", text: longText, createdAt: 100)
        ])
        let store = PrismChatMemoryStore(databaseURL: databaseURL)

        let entry = try XCTUnwrap(store.snapshot().entries.first)

        XCTAssertEqual(entry.text.count, PrismChatMemoryStore.entryCharacterLimit)
        XCTAssertEqual(entry.text, String(longText.prefix(400)))
    }

    func testDefaultDatabaseURLPointsAtRuntimeChatMemoryDatabase() {
        let store = PrismChatMemoryStore()

        XCTAssertEqual(store.databaseURL.lastPathComponent, "prism_chat_memory.db")
        XCTAssertEqual(store.databaseURL.deletingLastPathComponent().lastPathComponent, "Runtime")
    }

    // MARK: - Fixtures

    private struct SeedEntry {
        let sessionID: String
        var text: String
        var kind: String = "turn"
        var role: String? = "user+assistant"
        let createdAt: Double
        var pinned: Bool = false
    }

    private static let entriesSchema = """
    CREATE TABLE IF NOT EXISTS entries (
        id         INTEGER PRIMARY KEY,
        session_id TEXT NOT NULL,
        kind       TEXT NOT NULL CHECK(kind IN ('turn','checkpoint','note')),
        role       TEXT,
        text       TEXT NOT NULL,
        created_at REAL NOT NULL,
        hash       TEXT NOT NULL UNIQUE,
        pinned     INTEGER NOT NULL DEFAULT 0,
        chars      INTEGER NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_entries_session_created ON entries(session_id, created_at);
    """

    private func makeDatabaseURL() throws -> URL {
        let base: URL
        if let override = ProcessInfo.processInfo.environment["PRISM_TEST_TEMP_DIR"] {
            base = URL(fileURLWithPath: override, isDirectory: true)
        } else {
            base = URL(fileURLWithPath: NSTemporaryDirectory(), isDirectory: true)
        }
        let directory = base.appendingPathComponent("PrismChatMemory-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        temporaryDirectories.append(directory)
        return directory.appendingPathComponent(PrismChatMemoryStore.databaseFileName, isDirectory: false)
    }

    private func createDatabase(at url: URL, entries: [SeedEntry]) throws {
        let database = try openDatabase(at: url, create: true)
        defer { sqlite3_close(database) }
        try execute(database, Self.entriesSchema)
        for (index, entry) in entries.enumerated() {
            try insert(entry, into: database, index: index)
        }
    }

    private func openDatabase(at url: URL, create: Bool) throws -> OpaquePointer {
        var database: OpaquePointer?
        let flags = create ? SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE : SQLITE_OPEN_READWRITE
        let result = sqlite3_open_v2(url.path, &database, flags, nil)
        guard result == SQLITE_OK, let database else {
            if let database { sqlite3_close(database) }
            throw NSError(
                domain: "PrismChatMemoryStoreTests",
                code: Int(result),
                userInfo: [NSLocalizedDescriptionKey: "SQLite open failed with code \(result)"]
            )
        }
        return database
    }

    private func execute(_ database: OpaquePointer, _ sql: String) throws {
        var errorMessage: UnsafeMutablePointer<CChar>?
        let result = sqlite3_exec(database, sql, nil, nil, &errorMessage)
        guard result == SQLITE_OK else {
            let message = errorMessage.map { String(cString: $0) } ?? "unknown error"
            sqlite3_free(errorMessage)
            throw NSError(
                domain: "PrismChatMemoryStoreTests",
                code: Int(result),
                userInfo: [NSLocalizedDescriptionKey: message]
            )
        }
    }

    private func insert(_ entry: SeedEntry, into database: OpaquePointer, index: Int) throws {
        let sql = """
        INSERT INTO entries (session_id, kind, role, text, created_at, hash, pinned, chars)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """
        var statement: OpaquePointer?
        guard sqlite3_prepare_v2(database, sql, -1, &statement, nil) == SQLITE_OK, let statement else {
            throw NSError(
                domain: "PrismChatMemoryStoreTests",
                code: 2,
                userInfo: [NSLocalizedDescriptionKey: "Could not prepare insert"]
            )
        }
        defer { sqlite3_finalize(statement) }

        sqlite3_bind_text(statement, 1, entry.sessionID, -1, sqliteTransient)
        sqlite3_bind_text(statement, 2, entry.kind, -1, sqliteTransient)
        if let role = entry.role {
            sqlite3_bind_text(statement, 3, role, -1, sqliteTransient)
        } else {
            sqlite3_bind_null(statement, 3)
        }
        sqlite3_bind_text(statement, 4, entry.text, -1, sqliteTransient)
        sqlite3_bind_double(statement, 5, entry.createdAt)
        sqlite3_bind_text(statement, 6, "hash-\(index)-\(UUID().uuidString)", -1, sqliteTransient)
        sqlite3_bind_int(statement, 7, entry.pinned ? 1 : 0)
        sqlite3_bind_int64(statement, 8, Int64(entry.text.count))

        let result = sqlite3_step(statement)
        guard result == SQLITE_DONE else {
            throw NSError(
                domain: "PrismChatMemoryStoreTests",
                code: Int(result),
                userInfo: [NSLocalizedDescriptionKey: String(cString: sqlite3_errmsg(database))]
            )
        }
    }

    private func scalar(_ database: OpaquePointer, _ sql: String) throws -> Int64 {
        var statement: OpaquePointer?
        guard sqlite3_prepare_v2(database, sql, -1, &statement, nil) == SQLITE_OK, let statement else {
            throw NSError(
                domain: "PrismChatMemoryStoreTests",
                code: 3,
                userInfo: [NSLocalizedDescriptionKey: "Could not prepare count query"]
            )
        }
        defer { sqlite3_finalize(statement) }
        guard sqlite3_step(statement) == SQLITE_ROW else {
            throw NSError(
                domain: "PrismChatMemoryStoreTests",
                code: 4,
                userInfo: [NSLocalizedDescriptionKey: "Count query returned no rows"]
            )
        }
        return sqlite3_column_int64(statement, 0)
    }
}

private let sqliteTransient = unsafeBitCast(-1, to: sqlite3_destructor_type.self)
