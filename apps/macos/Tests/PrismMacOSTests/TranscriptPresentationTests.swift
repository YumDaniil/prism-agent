import XCTest
@testable import PrismMacOS

@MainActor
final class TranscriptPresentationTests: XCTestCase {
    func testThinkingIndicatorIsLimitedToPreResponseExecutionState() {
        let suiteName = "PrismThinkingPresentationTests-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }

        let model = PrismAppModel(
            service: PrismCoreServiceClient { _ in [:] },
            preferences: preferences
        )

        XCTAssertFalse(model.showsThinkingIndicator)
        model.isSending = true
        XCTAssertTrue(model.showsThinkingIndicator)
        model.streamingAnswer = "First token"
        XCTAssertFalse(model.showsThinkingIndicator)
        model.streamingAnswer = ""
        model.isCancelling = true
        XCTAssertFalse(model.showsThinkingIndicator)
        model.isCancelling = false
        model.showApproval = true
        XCTAssertFalse(model.showsThinkingIndicator)
        model.showApproval = false
        model.cancellationAcknowledged = true
        XCTAssertFalse(model.showsThinkingIndicator)
        model.cancellationAcknowledged = false
        model.resultStatus = .success
        XCTAssertFalse(model.showsThinkingIndicator)
        model.resultStatus = nil
        model.errorText = "gateway failed"
        XCTAssertFalse(model.showsThinkingIndicator)
    }

    func testOrdinaryTranscriptRolesMapToTheirPresentationKinds() {
        XCTAssertEqual(PrismTranscriptMessage(role: "user", text: "question").presentationKind, .user)
        XCTAssertEqual(PrismTranscriptMessage(role: "assistant", text: "answer").presentationKind, .assistant)
        XCTAssertEqual(PrismTranscriptMessage(role: "system", text: "metadata").presentationKind, .other)
    }

    func testTranscriptContentUsesMarkdownForAssistantReplies() {
        XCTAssertEqual(
            PrismTranscriptPresentation.contentKind(for: .assistant, hasTerminalCommand: false),
            .markdown
        )
    }

    func testTranscriptContentUsesTerminalCardForTerminalCommands() {
        XCTAssertEqual(
            PrismTranscriptPresentation.contentKind(for: .terminalCommand, hasTerminalCommand: true),
            .terminalCommand
        )
    }

    func testTranscriptContentUsesPlainTextForOtherMessages() {
        XCTAssertEqual(
            PrismTranscriptPresentation.contentKind(for: .tool, hasTerminalCommand: false),
            .plainText
        )
    }

    func testUserMessagesArePlacedRightAndAssistantMessagesLeft() {
        XCTAssertEqual(PrismTranscriptPresentation.horizontalPlacement(for: .user), .trailing)
        XCTAssertEqual(PrismTranscriptPresentation.horizontalPlacement(for: .assistant), .leading)
    }

    func testSessionHistoryPreservesTerminalCommandArgumentsForTranscript() async throws {
        let service = PrismCoreServiceClient { request in
            XCTAssertEqual(request.method, "session.history")
            return ["messages": [[
                "role": "tool",
                "name": "prism_terminal",
                "context": "truncated preview",
                "args": ["command": "swift test --package-path apps/macos", "workdir": "apps/macos"]
            ]]]
        }

        let messages = try await service.sessionHistory(runtimeID: "runtime-terminal-session")

        XCTAssertEqual(messages.count, 1)
        XCTAssertEqual(messages[0].terminalCommand, "swift test --package-path apps/macos")
        XCTAssertEqual(messages[0].presentationKind, .terminalCommand)
    }

    func testAssistantResponseTimingSurvivesCanonicalHistoryRefresh() async {
        let suiteName = "PrismResponseTiming-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let historyTimestamp = 1_700_000_000.0
        let service = PrismCoreServiceClient { request in
            switch request.method {
            case "session.create":
                return ["session_id": "runtime-timed", "stored_session_id": "stored-timed"]
            case "prism.capabilities.list":
                return ["modes": [["mode_id": "universal", "capabilities": []]]]
            case "prism.execute":
                return ["status": "success", "final_answer": "Timed answer"]
            case "session.history":
                return ["count": 1, "messages": [[
                    "role": "assistant",
                    "text": "Timed answer",
                    "timestamp": historyTimestamp,
                    "row_id": 18
                ]]]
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
                XCTFail("Unexpected RPC method: \(request.method)")
                return [:]
            }
        }
        let model = PrismAppModel(service: service, preferences: preferences)
        let startedAt = Date().timeIntervalSince1970
        model.sendText = "Question"
        model.submit()

        for _ in 0..<200 where model.isSending {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }

        XCTAssertFalse(model.isSending)
        XCTAssertNil(model.errorText)
        guard let answer = model.selectedSession?.messages.last(where: { $0.role == "assistant" }) else {
            XCTFail("The assistant response was not added to the transcript")
            return
        }
        XCTAssertEqual(answer.text, "Timed answer")
        XCTAssertGreaterThanOrEqual(answer.responseDurationSeconds ?? -1, 0)
        XCTAssertGreaterThanOrEqual(answer.responseCompletedAt ?? 0, startedAt)
        XCTAssertEqual(answer.timestamp, answer.responseCompletedAt)
        XCTAssertNotEqual(answer.timestamp, historyTimestamp)
    }

    func testResponseTimingDurationUsesReadableLocalizedUnits() {
        XCTAssertEqual(PrismResponseTimingPresentation.durationText(5.4, language: .russian), "5,4 с")
        XCTAssertEqual(PrismResponseTimingPresentation.durationText(65.2, language: .english), "1 min 5.2 s")
        XCTAssertEqual(PrismResponseTimingPresentation.durationText(65.2, language: .chinese), "1 分 5.2 秒")
    }

    func testResponseActionsArePermanentAndDoNotDependOnHover() {
        XCTAssertTrue(PrismTranscriptPresentation.shouldShowResponseActions(role: "assistant", streaming: false, hovering: true))
        XCTAssertTrue(PrismTranscriptPresentation.shouldShowResponseActions(role: "assistant", streaming: false, hovering: false))
        XCTAssertFalse(PrismTranscriptPresentation.shouldShowResponseActions(role: "assistant", streaming: true, hovering: true))
        XCTAssertFalse(PrismTranscriptPresentation.shouldShowResponseActions(role: "user", streaming: false, hovering: true))
    }

    func testCommandArgumentOnNonTerminalToolStaysGeneric() async throws {
        let service = PrismCoreServiceClient { _ in
            ["messages": [[
                "role": "tool",
                "name": "custom_tool",
                "args": ["command": "not a terminal command"]
            ]]]
        }

        let messages = try await service.sessionHistory(runtimeID: "runtime-generic-tool-session")

        XCTAssertEqual(messages[0].presentationKind, .tool)
        XCTAssertNil(messages[0].terminalCommand)
    }
}
