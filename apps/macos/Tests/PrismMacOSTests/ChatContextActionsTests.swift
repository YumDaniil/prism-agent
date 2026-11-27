import Foundation
import XCTest
@testable import PrismMacOS

@MainActor
final class ChatContextActionsTests: XCTestCase {
    private final class Recorder: @unchecked Sendable {
        private let lock = NSLock()
        private var stored: [PrismRPCRequest] = []

        func append(_ request: PrismRPCRequest) {
            lock.lock()
            stored.append(request)
            lock.unlock()
        }

        var requests: [PrismRPCRequest] {
            lock.lock()
            defer { lock.unlock() }
            return stored
        }
    }

    private func makeModel(
        suiteName requestedSuiteName: String? = nil,
        handler: @escaping @Sendable (PrismRPCRequest) async throws -> [String: Any]
    ) -> PrismAppModel {
        let suiteName = requestedSuiteName ?? "PrismChatContext-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        addTeardownBlock { [suiteName] in
            UserDefaults(suiteName: suiteName)?.removePersistentDomain(forName: suiteName)
        }
        return PrismAppModel(
            service: PrismCoreServiceClient(handler: handler),
            preferences: preferences
        )
    }

    func testMakeModelRemovesItsPreferenceDomainDuringTeardown() {
        let suiteName = "PrismChatContextCleanupProbe"
        addTeardownBlock {
            XCTAssertTrue(UserDefaults.standard.persistentDomain(forName: suiteName)?.isEmpty ?? true)
        }
        let preferences = UserDefaults(suiteName: suiteName)!
        preferences.set("present", forKey: "cleanup-probe")
        XCTAssertTrue(preferences.synchronize())
        XCTAssertNotNil(UserDefaults.standard.persistentDomain(forName: suiteName))

        _ = makeModel(suiteName: suiteName) { _ in [:] }
    }

    func testOpenInNewTabKeepsExistingTabsAndSelectsTheRequestedChat() {
        let model = makeModel { _ in [:] }
        let originalTabs = model.openChatTabIDs
        let savedChat = Session(title: "Older chat", mode: .universal)
        model.sessions.append(savedChat)

        model.openSessionInNewTab(id: savedChat.id)

        XCTAssertEqual(model.openChatTabIDs, originalTabs + [savedChat.id])
        XCTAssertEqual(model.selectedSessionID, savedChat.id)
    }

    func testRenameWritesAndReadsBackTheSavedTitle() async throws {
        let recorder = Recorder()
        let model = makeModel { request in
            recorder.append(request)
            if request.method == "session.title" {
                return ["title": request.params["title"] as? String ?? "New title"]
            }
            return [:]
        }
        let savedChat = Session(title: "Old title", mode: .universal, runtimeID: "runtime-1", storedID: "stored-1")
        model.sessions.append(savedChat)

        try await model.renameSession(id: savedChat.id, title: "  New title  ")

        XCTAssertEqual(model.sessions.first(where: { $0.id == savedChat.id })?.title, "New title")
        XCTAssertEqual(recorder.requests.map(\.method), ["session.title", "session.title"])
        XCTAssertEqual(recorder.requests.last?.params["title"] as? String, nil)
    }

    func testRenameUsesStoredSessionRouteWhenChatIsNotLive() async throws {
        let recorder = Recorder()
        let model = makeModel { request in
            recorder.append(request)
            return ["title": request.params["title"] as? String ?? "Stored title", "session_key": "stored-2"]
        }
        let savedChat = Session(title: "Old stored title", mode: .universal, storedID: "stored-2")
        model.sessions.append(savedChat)

        try await model.renameSession(id: savedChat.id, title: "Stored title")

        XCTAssertEqual(model.sessions.first(where: { $0.id == savedChat.id })?.title, "Stored title")
        XCTAssertEqual(recorder.requests.map(\.method), ["prism.session.title", "prism.session.title"])
        XCTAssertEqual(recorder.requests.last?.params["title"] as? String, nil)
    }

    func testDeleteClosesRuntimeThenDeletesAndReadsBackSavedChat() async throws {
        let recorder = Recorder()
        let model = makeModel { request in
            recorder.append(request)
            switch request.method {
            case "session.close": return ["closed": true]
            case "session.delete": return ["deleted": "stored-1"]
            case "session.list": return ["sessions": []]
            default: return [:]
            }
        }
        let savedChat = Session(title: "Remove me", mode: .universal)
        model.sessions.append(savedChat)
        model.openSessionInNewTab(id: savedChat.id)
        if let index = model.sessions.firstIndex(where: { $0.id == savedChat.id }) {
            model.sessions[index].runtimeID = "runtime-1"
            model.sessions[index].storedID = "stored-1"
        }

        try await model.deleteSession(id: savedChat.id)

        XCTAssertFalse(model.sessions.contains { $0.id == savedChat.id })
        XCTAssertFalse(model.openChatTabIDs.contains(savedChat.id))
        XCTAssertEqual(model.selectedSessionID, model.openChatTabIDs.first)
        XCTAssertEqual(recorder.requests.map(\.method), ["session.close", "session.delete", "session.list"])
    }

    func testSessionSearchMatchesTitlesAndModesWithoutCaseSensitivity() {
        let titleSession = Session(title: "Project notes", mode: .universal)
        let modeSession = Session(title: "Other conversation", mode: .coderMini)
        let sessions = [titleSession, modeSession]

        XCTAssertEqual(
            PrismSessionSearch.filter(sessions, query: "PROJECT").map(\.id),
            [titleSession.id]
        )
        XCTAssertEqual(
            PrismSessionSearch.filter(sessions, query: modeSession.mode.title.uppercased()).map(\.id),
            [modeSession.id]
        )
    }

    func testSessionContextMenuOffersOpenRenameAndDeleteActions() {
        XCTAssertEqual(
            PrismChatContextMenuAction.allCases,
            [.openInNewTab, .rename, .delete]
        )
    }
}
