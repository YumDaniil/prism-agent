import XCTest
@testable import PrismMacOS

@MainActor
final class PrismNewChatTests: XCTestCase {
    private func makeDefaults(_ label: String) -> UserDefaults {
        let suite = "\(label)-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suite)!
        defaults.removePersistentDomain(forName: suite)
        addTeardownBlock {
            UserDefaults(suiteName: suite)?.removePersistentDomain(forName: suite)
        }
        return defaults
    }

    private func makeModel(_ label: String) -> PrismAppModel {
        PrismAppModel(
            service: PrismCoreServiceClient { _ in [:] },
            preferences: makeDefaults(label)
        )
    }

    // MARK: - Names

    func testNewChatNamesAreLocalizedAndNeverNumbered() {
        XCTAssertEqual(PrismNewChatTitle.title(for: .russian), "Новый чат")
        XCTAssertEqual(PrismNewChatTitle.title(for: .english), "Untitled session")
        XCTAssertFalse(PrismNewChatTitle.title(for: .russian).contains(where: \.isNumber))
        XCTAssertFalse(PrismNewChatTitle.title(for: .english).contains(where: \.isNumber))
        XCTAssertEqual(PrismNewChatTitle.title(for: .chinese), "未命名会话")
    }

    func testLaunchDraftUsesTheUntitledName() {
        let model = makeModel("PrismNewChatLaunchDraft")
        let title = model.selectedSession?.title ?? ""
        XCTAssertTrue(
            [PrismNewChatTitle.russian, PrismNewChatTitle.english, PrismNewChatTitle.chinese]
                .contains(title)
        )
        XCTAssertFalse(title.contains(where: \.isNumber))
    }

    func testCreatedChatsUseTheUntitledNameInBothLanguages() {
        let russian = makeModel("PrismNewChatNameRU")
        russian.language = .russian
        russian.sendText = "x"
        russian.addSession()
        XCTAssertEqual(russian.selectedSession?.title, "Новый чат")

        russian.sendText = "y"
        russian.newChatRepeatInterval = 0
        russian.addSession()
        XCTAssertEqual(russian.selectedSession?.title, "Новый чат")
        XCTAssertEqual(
            russian.sessions.prefix(2).map(\.title),
            ["Новый чат", "Новый чат"],
            "Two drafts must not be distinguished by a counter"
        )

        let english = makeModel("PrismNewChatNameEN")
        english.language = .english
        english.sendText = "x"
        english.newChatInNewTab()
        XCTAssertEqual(english.selectedSession?.title, "Untitled session")
    }

    func testDeleteReplacementChatAlsoUsesTheUntitledName() async throws {
        let model = makeModel("PrismNewChatDeleteReplacement")
        model.language = .russian
        model.sendText = "hello"
        model.addSession()
        let created = try XCTUnwrap(model.selectedSession)
        model.sendText = "still here"

        try await model.deleteSession(id: created.id)

        XCTAssertEqual(model.selectedSession?.title, "Новый чат")
    }

    // MARK: - Empty chat

    func testEmptyChatCannotCreateAnotherChat() {
        let model = makeModel("PrismNewChatEmpty")
        let initialID = model.selectedSessionID
        let initialCount = model.sessions.count
        XCTAssertTrue(model.isSelectedChatEmpty)
        XCTAssertFalse(model.canCreateNewChat)

        model.addSession()
        model.newChatInCurrentTab()
        model.newChatInNewTab()
        PrismKeyboardCommand.newChat.perform(on: model)
        PrismKeyboardCommand.newChatTab.perform(on: model)

        XCTAssertEqual(model.selectedSessionID, initialID)
        XCTAssertEqual(model.sessions.count, initialCount)
    }

    func testOneTypedCharacterUnlocksCreation() {
        let model = makeModel("PrismNewChatCharacter")
        XCTAssertFalse(model.canCreateNewChat)

        model.sendText = "a"

        XCTAssertFalse(model.isSelectedChatEmpty)
        XCTAssertTrue(model.canCreateNewChat)
        model.newChatInNewTab()
        XCTAssertEqual(model.openChatTabIDs.count, 2)
    }

    func testWhitespaceCountsAsTypedText() {
        let model = makeModel("PrismNewChatWhitespace")
        model.sendText = " "
        XCTAssertFalse(model.isSelectedChatEmpty)
        XCTAssertTrue(model.canCreateNewChat)
    }

    func testMessageInTheCurrentChatUnlocksCreation() {
        let model = makeModel("PrismNewChatMessage")
        model.selectedSession.map { _ in }
        model.sessions[0].messages.append(
            PrismTranscriptMessage(role: "user", text: "already sent", timestamp: 1)
        )
        XCTAssertFalse(model.isSelectedChatEmpty)
        XCTAssertTrue(model.canCreateNewChat)
    }

    func testChatWithAnInFlightTurnIsNotTreatedAsEmpty() async {
        let service = PrismCoreServiceClient { request in
            switch request.method {
            case "session.create":
                return ["session_id": "runtime-inflight", "stored_session_id": "stored-inflight"]
            case "prism.execute":
                try? await Task.sleep(nanoseconds: 250_000_000)
                return ["status": "success", "final_answer": "ok"]
            case "session.history":
                return ["messages": []]
            default:
                return [:]
            }
        }
        let model = PrismAppModel(
            service: service,
            preferences: makeDefaults("PrismNewChatInFlight")
        )
        model.sendText = "hello"
        model.submit()

        XCTAssertTrue(model.isSendingForSelectedSession)
        XCTAssertFalse(
            model.isSelectedChatEmpty,
            "A sent turn is content even before Core returns history"
        )
        XCTAssertTrue(model.canCreateNewChat)

        for _ in 0..<200 where model.isSending {
            try? await Task.sleep(nanoseconds: 5_000_000)
        }
    }

    func testPolicyTreatsActivityAsContent() {
        XCTAssertTrue(PrismNewChatPolicy.isEmpty(messages: [], draft: ""))
        XCTAssertFalse(PrismNewChatPolicy.isEmpty(messages: [], draft: "", hasActivity: true))
    }

    // MARK: - Repeat interval

    func testRepeatedCreationWithinThreeTenthsIsIgnored() {
        let model = makeModel("PrismNewChatCooldown")
        var now = Date(timeIntervalSince1970: 1_000)
        model.newChatClock = { now }
        model.newChatRepeatInterval = 0.3

        model.sendText = "first"
        model.addSession()
        let firstDraftID = model.selectedSessionID
        XCTAssertTrue(model.selectedSession?.messages.isEmpty ?? false)

        model.sendText = "second"
        now = now.addingTimeInterval(0.1)
        model.addSession()
        XCTAssertEqual(model.selectedSessionID, firstDraftID, "0.1 s is a repeat of the same gesture")

        now = now.addingTimeInterval(0.19)
        model.addSession()
        XCTAssertEqual(model.selectedSessionID, firstDraftID, "0.29 s is still inside the interval")

        now = now.addingTimeInterval(0.02)
        model.addSession()
        XCTAssertNotEqual(model.selectedSessionID, firstDraftID, "0.31 s starts a new gesture")
    }

    func testPolicyBoundaryIsInclusive() {
        let created = Date(timeIntervalSince1970: 10)
        XCTAssertFalse(PrismNewChatPolicy.canCreate(
            isEmpty: false,
            lastCreation: created,
            now: created.addingTimeInterval(0.29)
        ))
        XCTAssertTrue(PrismNewChatPolicy.canCreate(
            isEmpty: false,
            lastCreation: created,
            now: created.addingTimeInterval(0.3)
        ))
        XCTAssertFalse(PrismNewChatPolicy.canCreate(
            isEmpty: true,
            lastCreation: nil,
            now: created
        ))
        XCTAssertTrue(PrismNewChatPolicy.canCreate(
            isEmpty: false,
            lastCreation: nil,
            now: created
        ))
    }

    func testComposerAndTabShortcutsShareTheSameGuard() {
        let model = makeModel("PrismNewChatShortcuts")
        let emptyID = model.selectedSessionID

        PrismKeyboardCommand.newChat.perform(on: model)
        XCTAssertEqual(model.selectedSessionID, emptyID)
        PrismKeyboardCommand.newChatTab.perform(on: model)
        XCTAssertEqual(model.selectedSessionID, emptyID)

        model.sendText = "text"
        PrismKeyboardCommand.newChatTab.perform(on: model)
        XCTAssertNotEqual(model.selectedSessionID, emptyID)
        XCTAssertEqual(model.openChatTabIDs.count, 2)
    }

    // MARK: - Layout

    func testExpandedConversationUsesTwentyFourPointGutters() {
        XCTAssertEqual(PrismChatLayoutMetrics.expandedHorizontalPadding, 24)
        XCTAssertGreaterThan(PrismChatLayoutMetrics.expandedHorizontalPadding, 16)
        XCTAssertEqual(
            PrismChatLayoutMetrics.transcriptHorizontalPadding(for: .expanded, isCompactWindow: false),
            24
        )
        XCTAssertEqual(
            PrismChatLayoutMetrics.transcriptHorizontalPadding(for: .expanded, isCompactWindow: true),
            24
        )
        XCTAssertEqual(
            PrismChatLayoutMetrics.transcriptHorizontalPadding(for: .chat, isCompactWindow: false),
            30
        )
        XCTAssertEqual(
            PrismChatLayoutMetrics.transcriptHorizontalPadding(for: .chat, isCompactWindow: true),
            16
        )
    }
}
