import XCTest
@testable import PrismMacOS

@MainActor
final class EmptyChatFirstMessageTests: XCTestCase {
    func testOpeningEmptyChatsKeepsWorkspaceAndTabsButDoesNotCreateGatewaySessions() async {
        let suiteName = "PrismEmptyChatOpen-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }

        let calls = EmptyChatRPCCalls()
        let model = PrismAppModel(
            service: Self.makeLocalService(calls: calls),
            preferences: preferences
        )
        model.newChatRepeatInterval = 0
        let startupDraftID = model.selectedSessionID

        XCTAssertEqual(model.selectedSession?.id, startupDraftID)
        XCTAssertTrue(model.selectedSession?.messages.isEmpty ?? false)
        XCTAssertEqual(model.openChatTabIDs, [startupDraftID])
        XCTAssertTrue(PrismSidebarSessionRows.visibleSessions(model.sessions).isEmpty)

        model.newChatInNewTab()
        // The startup draft is still empty, so the same guard that disables the
        // button ignores ⌘T: no second identical draft appears.
        XCTAssertEqual(model.selectedSessionID, startupDraftID)
        XCTAssertEqual(model.openChatTabIDs, [startupDraftID])

        model.sendText = "draft for the second chat"
        model.newChatInNewTab()
        let newTabDraftID = model.selectedSessionID
        XCTAssertNotEqual(newTabDraftID, startupDraftID)
        XCTAssertTrue(model.selectedSession?.messages.isEmpty ?? false)
        XCTAssertEqual(model.openChatTabIDs, [startupDraftID, newTabDraftID])
        XCTAssertTrue(PrismSidebarSessionRows.visibleSessions(model.sessions).isEmpty)

        model.selectChatTab(number: 1)
        XCTAssertEqual(model.selectedSessionID, startupDraftID)
        model.selectChatTab(number: 2)
        XCTAssertEqual(model.selectedSessionID, newTabDraftID)

        model.sendText = "draft for the third chat"
        model.addSession()
        let sidebarButtonDraftID = model.selectedSessionID
        XCTAssertNotEqual(sidebarButtonDraftID, newTabDraftID)
        XCTAssertTrue(model.selectedSession?.messages.isEmpty ?? false)
        XCTAssertFalse(model.isCreatingSession)
        XCTAssertTrue(PrismSidebarSessionRows.visibleSessions(model.sessions).isEmpty)
        XCTAssertEqual(model.openChatTabIDs.last, sidebarButtonDraftID)
        let callsBeforeReturn = await calls.methods()
        XCTAssertTrue(callsBeforeReturn.isEmpty)
    }

    func testLaunchRefreshLoadsSavedChatsWithoutPromotingTheInitialDraft() async {
        let suiteName = "PrismEmptyChatLaunchRefresh-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }

        let calls = EmptyChatRPCCalls()
        let model = PrismAppModel(
            service: Self.makeLocalService(calls: calls, savedSessionID: "stored-launch-chat"),
            preferences: preferences
        )
        let draftID = model.selectedSessionID

        await PrismCoreStartupCoordinator.refreshSessionsOnLaunchIfNeeded(model: model, arguments: [])

        XCTAssertTrue(model.sessions.contains { $0.id == draftID })
        XCTAssertEqual(
            PrismSidebarSessionRows.visibleSessions(model.sessions).compactMap(\.storedID),
            ["stored-launch-chat"]
        )
        let methods = await calls.methods()
        XCTAssertTrue(methods.contains("session.list"))
        XCTAssertFalse(methods.contains("session.create"))
    }

    func testSavedChatsRemainVisibleAndFirstMessageCommitsTheSameConversation() async {
        let suiteName = "PrismEmptyChatFirstMessage-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }

        let calls = EmptyChatRPCCalls()
        let model = PrismAppModel(
            service: Self.makeLocalService(calls: calls, savedSessionID: "stored-existing"),
            preferences: preferences
        )
        let draftID = model.selectedSessionID

        await model.refreshSessions()

        XCTAssertTrue(model.sessions.contains { $0.id == draftID })
        XCTAssertEqual(
            PrismSidebarSessionRows.visibleSessions(model.sessions).compactMap(\.storedID),
            ["stored-existing"]
        )
        let callsBeforeFirstSend = await calls.methods()
        XCTAssertFalse(callsBeforeFirstSend.contains("session.create"))

        model.sendText = "first message"
        model.submit()
        for _ in 0..<1_000 where model.isSending {
            try? await Task.sleep(nanoseconds: 1_000_000)
        }

        XCTAssertFalse(model.isSending, "the local Gateway fixture should finish the first send")
        XCTAssertEqual(model.selectedSessionID, draftID)
        let committedSession = model.sessions.first { $0.id == draftID }
        XCTAssertEqual(committedSession?.runtimeID, "runtime-first-message")
        XCTAssertEqual(committedSession?.storedID, "stored-first-message")
        XCTAssertEqual(committedSession?.messages.map(\.text), ["first message", "Local fixture reply"])
        XCTAssertTrue(PrismSidebarSessionRows.visibleSessions(model.sessions).contains { $0.id == draftID })

        let methods = await calls.methods()
        XCTAssertEqual(methods.filter { $0 == "session.create" }.count, 1)
        XCTAssertTrue(methods.contains("prism.execute"))
        XCTAssertTrue(methods.contains("session.history"))
    }

    func testRepeatedSelectionWhileSavedChatLoadsStartsOnlyOneResume() async throws {
        let suiteName = "PrismRepeatedChatSelection-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }

        let calls = EmptyChatRPCCalls()
        let service = PrismCoreServiceClient { request in
            await calls.record(request.method)
            switch request.method {
            case "session.list":
                return ["sessions": [["id": "stored-loading-chat", "title": "Saved chat", "message_count": 1]]]
            case "session.resume":
                try? await Task.sleep(nanoseconds: 80_000_000)
                return ["session_id": "runtime-loading-chat", "session_key": "stored-loading-chat", "messages": []]
            case "session.history":
                return ["messages": []]
            default:
                throw PrismCoreServiceError.transport("Unexpected local fixture RPC: \\(request.method)")
            }
        }
        let model = PrismAppModel(service: service, preferences: preferences)
        await model.refreshSessions()
        let savedChat = try XCTUnwrap(model.sessions.first { $0.storedID == "stored-loading-chat" })

        PrismLoadedChatSelection.select(id: savedChat.id, in: model)
        PrismLoadedChatSelection.select(id: savedChat.id, in: model)

        for _ in 0..<1_000 where model.isLoadingSession {
            try? await Task.sleep(nanoseconds: 1_000_000)
        }
        let resumeCount = await calls.methods().filter { $0 == "session.resume" }.count
        XCTAssertEqual(resumeCount, 1)
    }

    private static func makeLocalService(
        calls: EmptyChatRPCCalls,
        savedSessionID: String? = nil
    ) -> PrismCoreServiceClient {
        PrismCoreServiceClient { request in
            await calls.record(request.method)
            switch request.method {
            case "session.list":
                let sessions: [[String: Any]] = savedSessionID.map {
                    [["id": $0, "title": "Saved chat", "message_count": 2]]
                } ?? []
                return ["sessions": sessions]
            case "session.create":
                return ["session_id": "runtime-first-message", "stored_session_id": "stored-first-message"]
            case "prism.capabilities.list":
                return ["modes": [["mode_id": "universal", "capabilities": [String]()]]]
            case "prism.execute":
                return ["status": "success", "final_answer": "Local fixture reply"]
            case "session.history":
                return ["messages": [
                    ["role": "user", "text": "first message"],
                    ["role": "assistant", "text": "Local fixture reply"]
                ]]
            case "prism.usage.snapshot":
                return [
                    "source": "local_runtime",
                    "scope": "session",
                    "available": false,
                    "model": "",
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "reasoning_tokens": 0,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "total_tokens": 0,
                    "api_calls": 0
                ]
            default:
                throw PrismCoreServiceError.transport("Unexpected local fixture RPC: \(request.method)")
            }
        }
    }
}

private actor EmptyChatRPCCalls {
    private var storedMethods: [String] = []

    func record(_ method: String) {
        storedMethods.append(method)
    }

    func methods() -> [String] {
        storedMethods
    }
}
