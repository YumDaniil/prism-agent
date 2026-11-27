import XCTest
@testable import PrismMacOS

final class UsageSessionSelectionTests: XCTestCase {
    @MainActor
    func testSelectingExistingChatAutomaticallyLoadsLocalUsage() async {
        let preferences = makeIsolatedPreferences()
        let requests = UsageSessionSelectionRPCRecorder()
        let service = PrismCoreServiceClient { request in
            await requests.append(request)
            return localUsageResponse(totalTokens: 41)
        }
        let model = PrismAppModel(service: service, preferences: preferences, isUIPreview: true)
        let savedChat = Session(
            title: "Saved chat",
            mode: .universal,
            runtimeID: "runtime-saved-chat",
            storedID: "stored-saved-chat",
            messages: [PrismTranscriptMessage(role: "user", text: "Earlier message")]
        )
        model.sessions.append(savedChat)

        model.selectSession(id: savedChat.id)

        let usageRequest = await requests.waitForRequest(method: "prism.usage.snapshot")
        let usageApplied = await waitForUsageTotal(41, in: model)

        XCTAssertEqual(usageRequest?.params["session_id"] as? String, "stored-saved-chat")
        XCTAssertEqual(usageRequest?.params["runtime_session_id"] as? String, "runtime-saved-chat")
        XCTAssertTrue(usageApplied, "Selecting a saved chat must load its local usage without a manual refresh")
    }

    @MainActor
    func testSavedChatWithoutRuntimeIDResumesBeforeLoadingUsage() async {
        let preferences = makeIsolatedPreferences()
        let requests = UsageSessionSelectionRPCRecorder()
        let resumeGate = UsageSessionSelectionGate()
        let service = PrismCoreServiceClient { request in
            await requests.append(request)
            switch request.method {
            case "session.resume":
                await resumeGate.wait()
                return ["session_id": "runtime-resumed-chat", "session_key": "stored-chat-without-runtime"]
            case "session.history":
                return ["count": 0, "messages": []]
            case "prism.usage.snapshot":
                return localUsageResponse(totalTokens: 73)
            default:
                return [:]
            }
        }
        let model = PrismAppModel(service: service, preferences: preferences, isUIPreview: true)
        let savedChat = Session(
            title: "Saved chat without runtime ID",
            mode: .universal,
            storedID: "stored-chat-without-runtime"
        )
        model.sessions.append(savedChat)

        model.selectSession(id: savedChat.id)

        let resumeRequest = await requests.waitForRequest(method: "session.resume")
        await resumeGate.release()
        let usageRequest = await requests.waitForRequest(method: "prism.usage.snapshot")
        let usageApplied = await waitForUsageTotal(73, in: model)
        let recordedRequests = await requests.allRequests()

        XCTAssertEqual(resumeRequest?.params["session_id"] as? String, "stored-chat-without-runtime")
        XCTAssertEqual(usageRequest?.params["session_id"] as? String, "stored-chat-without-runtime")
        XCTAssertEqual(usageRequest?.params["runtime_session_id"] as? String, "runtime-resumed-chat")
        XCTAssertEqual(model.sessions.first(where: { $0.id == savedChat.id })?.runtimeID, "runtime-resumed-chat")
        XCTAssertTrue(usageApplied, "The resumed saved chat must load its local usage")

        guard let resumeIndex = recordedRequests.firstIndex(where: { $0.method == "session.resume" }),
              let usageIndex = recordedRequests.firstIndex(where: { $0.method == "prism.usage.snapshot" }) else {
            XCTFail("Resuming the saved chat and requesting its usage must both be recorded")
            return
        }
        XCTAssertLessThan(resumeIndex, usageIndex, "The saved session must resume before its usage is requested")
    }

    @MainActor
    func testSelectingAnotherChatDoesNotDropItsUsageRefreshWhileOneIsInFlight() async {
        let preferences = makeIsolatedPreferences()
        let requests = UsageSessionSelectionRPCRecorder()
        let firstResponseGate = UsageSessionSelectionGate()
        let service = PrismCoreServiceClient { request in
            await requests.append(request)
            guard request.method == "prism.usage.snapshot" else { return [:] }
            if request.params["session_id"] as? String == "stored-chat-a" {
                await firstResponseGate.wait()
                return localUsageResponse(totalTokens: 11)
            }
            return localUsageResponse(totalTokens: 22)
        }
        let model = PrismAppModel(service: service, preferences: preferences, isUIPreview: true)
        let firstChatID = model.sessions[0].id
        model.sessions[0] = Session(
            id: firstChatID,
            title: "Chat A",
            mode: .universal,
            runtimeID: "runtime-chat-a",
            storedID: "stored-chat-a",
            messages: [PrismTranscriptMessage(role: "user", text: "A")]
        )
        let secondChat = Session(
            title: "Chat B",
            mode: .universal,
            runtimeID: "runtime-chat-b",
            storedID: "stored-chat-b",
            messages: [PrismTranscriptMessage(role: "user", text: "B")]
        )
        model.sessions.append(secondChat)

        let firstRefresh = Task { await model.refreshUsageSnapshot() }
        let firstRequest = await requests.waitForRequest(method: "prism.usage.snapshot", sessionID: "stored-chat-a")
        guard firstRequest != nil else {
            await firstResponseGate.release()
            await firstRefresh.value
            XCTFail("The first chat usage request did not start")
            return
        }

        model.selectSession(id: secondChat.id)
        await firstResponseGate.release()
        await firstRefresh.value

        let secondRequest = await requests.waitForRequest(method: "prism.usage.snapshot", sessionID: "stored-chat-b")
        let secondUsageApplied = await waitForUsageTotal(22, in: model)

        XCTAssertNotNil(secondRequest, "Selecting chat B must preserve its refresh while chat A is updating")
        XCTAssertTrue(secondUsageApplied, "Chat A's in-flight refresh must not suppress chat B's local usage")
        XCTAssertEqual(model.usageSnapshot.totalTokens, 22, "A late response for chat A must not replace chat B's usage")
    }

    @MainActor
    func testAttachmentNamesSurviveReopeningSavedChat() async {
        let preferences = makeIsolatedPreferences()
        let requests = UsageSessionSelectionRPCRecorder()
        let history = [
            ["role": "user", "text": "Review the attached report", "timestamp": 1000.0, "row_id": 101] as [String: Any],
            ["role": "assistant", "text": "Done", "timestamp": 1001.0, "row_id": 102] as [String: Any]
        ]
        let service = PrismCoreServiceClient { request in
            await requests.append(request)
            switch request.method {
            case "prism.capabilities.list":
                return ["modes": [["mode_id": "universal", "capabilities": []]]]
            case "prism.execute":
                return ["status": "success", "final_answer": "Done"]
            case "session.history":
                return ["count": history.count, "messages": history]
            case "prism.usage.snapshot":
                return localUsageResponse(totalTokens: 12)
            default:
                XCTFail("Unexpected Gateway method: \\(request.method)")
                return [:]
            }
        }

        let firstModel = PrismAppModel(service: service, preferences: preferences, isUIPreview: true)
        firstModel.sessions[0].runtimeID = "runtime-attachment-session"
        firstModel.sessions[0].storedID = "stored-attachment-session"
        firstModel.sendText = "Review the attached report"
        let payload = ComposerAttachmentPayload(
            filename: "report.pdf",
            mimeType: "application/pdf",
            dataBase64: "c2FtcGxl"
        )
        ComposerAttachmentExecutionContext.$payloads.withValue([payload]) {
            firstModel.submit()
        }

        let originalMessage = await waitForTranscriptMessage(rowID: 101, in: firstModel, sessionID: firstModel.sessions[0].id)
        XCTAssertEqual(originalMessage?.attachmentNames, ["report.pdf"])

        let reopenedModel = PrismAppModel(service: service, preferences: preferences, isUIPreview: true)
        let reopenedSession = Session(
            title: "Saved attachment chat",
            mode: .universal,
            runtimeID: "runtime-attachment-session",
            storedID: "stored-attachment-session"
        )
        reopenedModel.sessions.append(reopenedSession)
        reopenedModel.selectSession(id: reopenedSession.id)

        let restoredMessage = await waitForTranscriptMessage(rowID: 101, in: reopenedModel, sessionID: reopenedSession.id)
        XCTAssertEqual(restoredMessage?.attachmentNames, ["report.pdf"])
    }

    @MainActor
    private func waitForTranscriptMessage(
        rowID: Int,
        in model: PrismAppModel,
        sessionID: UUID,
        attempts: Int = 100
    ) async -> PrismTranscriptMessage? {
        for _ in 0..<attempts {
            if let message = model.sessions.first(where: { $0.id == sessionID })?.messages.first(where: { $0.rowID == rowID }) {
                return message
            }
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        return model.sessions.first(where: { $0.id == sessionID })?.messages.first(where: { $0.rowID == rowID })
    }

    private func makeIsolatedPreferences() -> UserDefaults {
        let suiteName = "PrismUsageSessionSelectionTests-\(UUID().uuidString)"
        addTeardownBlock {
            guard let preferences = UserDefaults(suiteName: suiteName) else {
                XCTFail("The isolated UserDefaults suite must remain available for cleanup")
                return
            }
            preferences.removePersistentDomain(forName: suiteName)
            XCTAssertTrue(preferences.persistentDomain(forName: suiteName)?.isEmpty ?? true)
        }
        return UserDefaults(suiteName: suiteName)!
    }
}

private actor UsageSessionSelectionRPCRecorder {
    private var requests: [PrismRPCRequest] = []

    func append(_ request: PrismRPCRequest) {
        requests.append(request)
    }

    func allRequests() -> [PrismRPCRequest] {
        requests
    }

    func waitForRequest(
        method: String,
        sessionID: String? = nil,
        attempts: Int = 100
    ) async -> PrismRPCRequest? {
        for _ in 0..<attempts {
            if let request = matchingRequest(method: method, sessionID: sessionID) {
                return request
            }
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        return matchingRequest(method: method, sessionID: sessionID)
    }

    private func matchingRequest(method: String, sessionID: String?) -> PrismRPCRequest? {
        requests.first { request in
            request.method == method
                && (sessionID == nil || request.params["session_id"] as? String == sessionID)
        }
    }
}

private actor UsageSessionSelectionGate {
    private var isReleased = false

    func wait() async {
        while !isReleased && !Task.isCancelled {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
    }

    func release() {
        isReleased = true
    }
}

private func localUsageResponse(totalTokens: Int) -> [String: Any] {
    [
        "source": "local_runtime",
        "scope": "session",
        "available": true,
        "model": "gpt-6-luna",
        "input_tokens": totalTokens,
        "output_tokens": 0,
        "reasoning_tokens": 0,
        "prompt_tokens": totalTokens,
        "completion_tokens": 0,
        "total_tokens": totalTokens,
        "api_calls": 1
    ]
}

@MainActor
private func waitForUsageTotal(_ totalTokens: Int, in model: PrismAppModel) async -> Bool {
    for _ in 0..<100 {
        if model.usageSnapshot.totalTokens == totalTokens {
            return true
        }
        try? await Task.sleep(nanoseconds: 10_000_000)
    }
    return model.usageSnapshot.totalTokens == totalTokens
}
