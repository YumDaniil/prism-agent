import AppKit
import SwiftUI
import XCTest
@testable import PrismMacOS

@MainActor
final class NativeUIFeatureIntegrationTests: XCTestCase {
    func testControlPreferenceChangesRenderedNativeControlsAndPersists() throws {
        let suiteName = "NativeUIFeatureIntegrationTests-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suiteName)!
        defaults.removePersistentDomain(forName: suiteName)
        defer { defaults.removePersistentDomain(forName: suiteName) }

        let preferences = PrismControlPreferences(defaults: defaults)
        XCTAssertEqual(preferences.mode, .system)
        let systemAppearance = try renderControls(preferences: preferences)

        preferences.mode = .standard
        let prismAppearance = try renderControls(preferences: preferences)

        XCTAssertNotEqual(systemAppearance, prismAppearance, "Changing the saved mode must change actual Button and Toggle rendering")
        XCTAssertEqual(defaults.string(forKey: PrismControlPreferences.storageKey), PrismControlMode.standard.rawValue)
        XCTAssertEqual(PrismControlPreferences(defaults: defaults).mode, .standard)
    }

    func testSavedControlPreferenceReachesTheMainNativeScreen() throws {
        let (suiteName, defaults) = makeSuite()
        defer { defaults.removePersistentDomain(forName: suiteName) }
        defaults.set(false, forKey: "prism.refreshSessionsOnLaunch")
        defaults.set(PrismControlMode.standard.rawValue, forKey: PrismControlPreferences.storageKey)
        let service = PrismCoreServiceClient { request in
            throw PrismCoreServiceError.invalidResponse("unexpected appearance test RPC: \(request.method)")
        }
        let model = PrismAppModel(service: service, preferences: defaults)

        XCTAssertEqual(model.controlPreferences.mode, .standard)
        XCTAssertTrue(PrismSettingsSectionID.visibleSections(showCoreSettings: false).contains(.appearance))
        let standardAppearance = try renderMainContent(model: model)

        model.controlPreferences.mode = .system
        let systemAppearance = try renderMainContent(model: model)

        XCTAssertNotEqual(standardAppearance, systemAppearance, "The saved control mode must reach ContentView's native controls")
        XCTAssertEqual(defaults.string(forKey: PrismControlPreferences.storageKey), PrismControlMode.system.rawValue)
    }

    func testConcurrentChatRequestsKeepStreamsAnswersAndFailuresIsolated() async throws {
        let (suiteName, defaults) = makeSuite()
        defer { defaults.removePersistentDomain(forName: suiteName) }
        let fixture = NativeUIControlledRequests()
        let model = PrismAppModel(service: makeControlledService(fixture), preferences: defaults)

        let firstChatID = model.selectedSessionID
        model.sendText = "request-a"
        model.submit()
        let firstStarted = await waitForStart("request-a", fixture: fixture)
        XCTAssertTrue(firstStarted)

        model.addSession()
        let secondChatID = model.selectedSessionID
        model.sendText = "request-b"
        XCTAssertTrue(model.canSubmit, "A running request in another chat must not block this chat")
        guard model.canSubmit else {
            await fixture.resolve("request-a", result: PrismCoreResult(answer: "answer-a"))
            _ = await waitForIdle(model, chatID: firstChatID)
            return
        }
        model.submit()
        let secondStarted = await waitForStart("request-b", fixture: fixture)
        XCTAssertTrue(secondStarted)

        model.selectSession(id: firstChatID)
        XCTAssertEqual(model.streamingAnswer, "stream-a")
        XCTAssertTrue(model.isSendingForSelectedSession)
        model.selectSession(id: secondChatID)
        XCTAssertEqual(model.streamingAnswer, "stream-b")
        XCTAssertTrue(model.isSendingForSelectedSession)

        await fixture.resolve("request-a", result: PrismCoreResult(answer: "answer-a"))
        let firstFinished = await waitForIdle(model, chatID: firstChatID)
        XCTAssertTrue(firstFinished)
        model.selectSession(id: secondChatID)
        XCTAssertNil(model.errorText, "The first chat's result must not overwrite the selected chat")

        await fixture.resolve("request-b", result: PrismCoreResult(
            answer: "",
            status: .failed,
            errors: ["provider unavailable"]
        ))
        let secondFinished = await waitForIdle(model, chatID: secondChatID)
        XCTAssertTrue(secondFinished)
        XCTAssertEqual(model.errorText, "provider unavailable")

        model.selectSession(id: firstChatID)
        XCTAssertNil(model.errorText, "A failed response from another chat must not leak into this chat")
        XCTAssertTrue(model.selectedSession?.messages.contains { $0.text == "answer-a" } ?? false)
        model.selectSession(id: secondChatID)
        XCTAssertEqual(model.errorText, "provider unavailable")
    }

    func testCancellingSelectedChatLeavesOtherRunningAndAllowsNextRequest() async throws {
        let (suiteName, defaults) = makeSuite()
        defer { defaults.removePersistentDomain(forName: suiteName) }
        let fixture = NativeUIControlledRequests()
        let model = PrismAppModel(service: makeControlledService(fixture), preferences: defaults)

        let cancelledChatID = model.selectedSessionID
        model.sendText = "request-cancelled"
        model.submit()
        let cancelledStarted = await waitForStart("request-cancelled", fixture: fixture)
        XCTAssertTrue(cancelledStarted)

        model.addSession()
        let otherChatID = model.selectedSessionID
        model.sendText = "request-survivor"
        model.submit()
        let survivorStarted = await waitForStart("request-survivor", fixture: fixture)
        XCTAssertTrue(survivorStarted)

        guard cancelledStarted, survivorStarted else {
            await fixture.resolve("request-cancelled", result: PrismCoreResult(answer: "cleanup"))
            await fixture.resolve("request-survivor", result: PrismCoreResult(answer: "cleanup"))
            return
        }

        let cancelledIdentity = await fixture.identity(for: "request-cancelled")
        XCTAssertNotNil(cancelledIdentity)
        model.selectSession(id: cancelledChatID)
        XCTAssertTrue(model.canCancelExecution)
        model.cancelCurrentExecution()

        let cancelledFinished = await waitForIdle(model, chatID: cancelledChatID)
        XCTAssertTrue(cancelledFinished)
        XCTAssertEqual(model.answerText, "Пользователя остановил генерацию ответа")
        XCTAssertNil(model.errorText, "A user cancellation is a neutral result, not an error")
        XCTAssertEqual(model.lastCoreResult?.errors, [])
        XCTAssertEqual(model.resultStatus, .cancelled)
        model.sendText = "request-after-cancel"
        XCTAssertTrue(model.canSubmit, "The cancelled chat must accept the next request immediately")

        model.selectSession(id: otherChatID)
        XCTAssertTrue(model.isSendingForSelectedSession, "Cancelling one chat must leave the other request running")
        XCTAssertEqual(model.streamingAnswer, "stream-r")

        let cancellations = await fixture.cancellationSnapshot()
        XCTAssertEqual(cancellations.count, 1)
        XCTAssertEqual(cancellations.first?.0, cancelledIdentity?.runtimeID)
        XCTAssertEqual(cancellations.first?.1, cancelledIdentity?.executionID)

        model.selectSession(id: cancelledChatID)
        model.sendText = "request-after-cancel"
        XCTAssertTrue(model.canSubmit)
        model.submit()
        let nextStarted = await waitForStart("request-after-cancel", fixture: fixture)
        XCTAssertTrue(nextStarted)
        await fixture.resolve("request-after-cancel", result: PrismCoreResult(answer: "answer-after-cancel"))
        let nextFinished = await waitForIdle(model, chatID: cancelledChatID)
        XCTAssertTrue(nextFinished)
        XCTAssertEqual(model.errorText, nil)
        XCTAssertEqual(model.answerText, "answer-after-cancel")
        XCTAssertTrue(model.selectedSession?.messages.contains {
            $0.text == "Пользователя остановил генерацию ответа"
        } ?? false)

        model.selectSession(id: otherChatID)
        await fixture.resolve("request-survivor", result: PrismCoreResult(answer: "answer-survivor"))
        let survivorFinished = await waitForIdle(model, chatID: otherChatID)
        XCTAssertTrue(survivorFinished)
        XCTAssertTrue(model.selectedSession?.messages.contains { $0.text == "answer-survivor" } ?? false)
    }

    func testLateHistoryFetchDoesNotClearNewRequestInSameChat() async throws {
        let (suiteName, defaults) = makeSuite()
        defer { defaults.removePersistentDomain(forName: suiteName) }
        let fixture = NativeUIControlledRequests()
        let historyGate = NativeUIHistoryGate()
        await historyGate.blockNextHistoryFetch()
        let model = PrismAppModel(
            service: makeControlledService(fixture, historyGate: historyGate),
            preferences: defaults
        )
        let chatID = model.selectedSessionID

        model.sendText = "request-before-history"
        model.submit()
        let firstStarted = await waitForStart("request-before-history", fixture: fixture)
        XCTAssertTrue(firstStarted)
        guard firstStarted else { return }
        await fixture.resolve("request-before-history", result: PrismCoreResult(answer: "first answer"))
        await historyGate.waitUntilEntered()

        XCTAssertFalse(model.isSendingForSelectedSession, "The first response is complete while history is pending")
        model.sendText = "request-during-history"
        XCTAssertTrue(model.canSubmit)
        model.submit()
        let secondStarted = await waitForStart("request-during-history", fixture: fixture)
        XCTAssertTrue(secondStarted)
        guard secondStarted else {
            await historyGate.release()
            return
        }
        XCTAssertTrue(model.isSendingForSelectedSession)
        XCTAssertTrue(model.canCancelExecution)

        await historyGate.release()
        for _ in 0..<80 {
            await Task.yield()
            try? await Task.sleep(nanoseconds: 5_000_000)
        }

        XCTAssertTrue(model.isSendingForSelectedSession, "The old execution must not clear the new request's sending state")
        XCTAssertTrue(model.canCancelExecution, "The new request must remain cancellable after old history returns")

        await fixture.resolve("request-during-history", result: PrismCoreResult(answer: "second answer"))
        let secondAnswerVisible = await waitForAnswer("second answer", model: model, chatID: chatID)
        XCTAssertTrue(secondAnswerVisible)
    }

    func testDeletingFailedChatClearsItsExecutionBookkeeping() async throws {
        let (suiteName, defaults) = makeSuite()
        defer { defaults.removePersistentDomain(forName: suiteName) }
        let fixture = NativeUIControlledRequests()
        let historyGate = NativeUIHistoryGate()
        await historyGate.blockNextHistoryFetch()
        let model = PrismAppModel(
            service: makeControlledService(fixture, historyGate: historyGate),
            preferences: defaults
        )
        let deletedChatID = model.selectedSessionID

        model.sendText = "request-to-delete"
        model.submit()
        let requestStarted = await waitForStart("request-to-delete", fixture: fixture)
        XCTAssertTrue(requestStarted)
        guard requestStarted else { return }
        await fixture.resolve(
            "request-to-delete",
            result: PrismCoreResult(answer: "", status: .failed, errors: ["provider unavailable"])
        )
        await historyGate.waitUntilEntered()

        let beforeDeletion = await model.executionBookkeepingSnapshot(forChatID: deletedChatID)
        XCTAssertTrue(beforeDeletion.hasRetryableSubmission)
        XCTAssertTrue(beforeDeletion.hasExecutionRevision)
        if case .failed = beforeDeletion.coordinatorState {
        } else {
            XCTFail("The completed failed execution should still have a terminal coordinator record")
        }

        try await model.deleteSession(id: deletedChatID)

        let afterDeletion = await model.executionBookkeepingSnapshot(forChatID: deletedChatID)
        XCTAssertFalse(afterDeletion.hasRetryableSubmission)
        XCTAssertFalse(afterDeletion.hasExecutionRevision)
        XCTAssertEqual(afterDeletion.coordinatorState, .idle)
        XCTAssertFalse(model.sessions.contains { $0.id == deletedChatID })

        await historyGate.release()
    }

    func testAcknowledgedCancellationFollowedByExecuteErrorStaysNeutralAndAllowsNextRequest() async throws {
        let (suiteName, defaults) = makeSuite()
        defer { defaults.removePersistentDomain(forName: suiteName) }
        let fixture = NativeUIControlledRequests()
        await fixture.doNotResolveExecutionWhenCancelled("request-cancel-then-throws")
        let model = PrismAppModel(service: makeControlledService(fixture), preferences: defaults)
        let chatID = model.selectedSessionID

        model.sendText = "request-cancel-then-throws"
        model.submit()
        let requestStarted = await waitForStart("request-cancel-then-throws", fixture: fixture)
        XCTAssertTrue(requestStarted)
        guard requestStarted else { return }
        model.cancelCurrentExecution()
        for _ in 0..<200 where !model.cancellationAcknowledged {
            try? await Task.sleep(nanoseconds: 5_000_000)
        }
        XCTAssertTrue(model.cancellationAcknowledged, "The fake service must acknowledge cancellation before execute throws")
        await fixture.fail("request-cancel-then-throws", message: "execute failed after cancellation acknowledgement")

        let cancelledRequestFinished = await waitForIdle(model, chatID: chatID)
        XCTAssertTrue(cancelledRequestFinished)
        XCTAssertEqual(model.resultStatus, .cancelled)
        XCTAssertEqual(model.answerText, "Пользователя остановил генерацию ответа")
        XCTAssertNil(model.errorText)
        XCTAssertEqual(model.lastCoreResult?.errors, [])
        XCTAssertTrue(model.selectedSession?.messages.contains {
            $0.text == "Пользователя остановил генерацию ответа"
        } ?? false)

        model.sendText = "request-after-cancel-error"
        XCTAssertTrue(model.canSubmit, "A confirmed cancellation must leave the chat ready for another request")
        model.submit()
        let nextStarted = await waitForStart("request-after-cancel-error", fixture: fixture)
        XCTAssertTrue(nextStarted)
        guard nextStarted else { return }
        await fixture.resolve("request-after-cancel-error", result: PrismCoreResult(answer: "next request succeeded"))
        let nextRequestFinished = await waitForAnswer("next request succeeded", model: model, chatID: chatID)
        XCTAssertTrue(nextRequestFinished)
    }

    func testStopCannotCancelTheOnlyRequestWhenAnotherChatIsSelected() async throws {
        let (suiteName, defaults) = makeSuite()
        defer { defaults.removePersistentDomain(forName: suiteName) }
        let fixture = NativeUIControlledRequests()
        let model = PrismAppModel(service: makeControlledService(fixture), preferences: defaults)

        let requestChatID = model.selectedSessionID
        model.sendText = "request-owned-by-first-chat"
        model.submit()
        let requestStarted = await waitForStart("request-owned-by-first-chat", fixture: fixture)
        XCTAssertTrue(requestStarted)
        guard requestStarted else { return }

        model.addSession()
        let selectedChatID = model.selectedSessionID
        XCTAssertNotEqual(selectedChatID, requestChatID)
        XCTAssertFalse(model.isSendingForSelectedSession)
        XCTAssertFalse(model.canCancelExecution, "Stop must be unavailable when the selected chat has no active request")

        model.cancelCurrentExecution()
        let cancellationCount = await waitForCancellationCount(fixture: fixture)
        XCTAssertEqual(cancellationCount, 0, "Stop in one chat must not interrupt a request owned by another chat")

        if cancellationCount == 0 {
            await fixture.resolve("request-owned-by-first-chat", result: PrismCoreResult(answer: "answer-owned-by-first-chat"))
        }
        let requestFinished = await waitForIdle(model, chatID: requestChatID)
        XCTAssertTrue(requestFinished)
        let cancellations = await fixture.cancellationSnapshot()
        XCTAssertTrue(cancellations.isEmpty)
    }

    private func renderControls(preferences: PrismControlPreferences) throws -> Data {
        let hostingView = NSHostingView(rootView: NativeControlAppearanceFixture(preferences: preferences))
        hostingView.frame = NSRect(x: 0, y: 0, width: 360, height: 180)
        hostingView.layoutSubtreeIfNeeded()
        hostingView.displayIfNeeded()
        let bounds = hostingView.bounds
        let bitmap = try XCTUnwrap(hostingView.bitmapImageRepForCachingDisplay(in: bounds))
        hostingView.cacheDisplay(in: bounds, to: bitmap)
        return try XCTUnwrap(bitmap.representation(using: .png, properties: [:]))
    }

    private func renderMainContent(model: PrismAppModel) throws -> Data {
        let hostingView = NSHostingView(rootView: ContentView(model: model))
        hostingView.frame = NSRect(x: 0, y: 0, width: 980, height: 620)
        hostingView.layoutSubtreeIfNeeded()
        hostingView.displayIfNeeded()
        let bounds = hostingView.bounds
        let bitmap = try XCTUnwrap(hostingView.bitmapImageRepForCachingDisplay(in: bounds))
        hostingView.cacheDisplay(in: bounds, to: bitmap)
        return try XCTUnwrap(bitmap.representation(using: .png, properties: [:]))
    }

    private func makeSuite() -> (String, UserDefaults) {
        let suiteName = "NativeUIFeatureIntegrationTests-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suiteName)!
        defaults.removePersistentDomain(forName: suiteName)
        return (suiteName, defaults)
    }

    private func waitForStart(_ request: String, fixture: NativeUIControlledRequests) async -> Bool {
        for _ in 0..<200 {
            if await fixture.hasStarted(request) { return true }
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        return false
    }

    private func waitForCancellationCount(fixture: NativeUIControlledRequests) async -> Int {
        for _ in 0..<30 {
            let cancellations = await fixture.cancellationSnapshot()
            if !cancellations.isEmpty { return cancellations.count }
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        return await fixture.cancellationSnapshot().count
    }

    private func waitForIdle(_ model: PrismAppModel, chatID: UUID) async -> Bool {
        for _ in 0..<200 {
            if model.selectedSessionID == chatID && !model.isSendingForSelectedSession { return true }
            if model.selectedSessionID != chatID {
                model.selectSession(id: chatID)
                if !model.isSendingForSelectedSession { return true }
            }
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        return false
    }

    private func waitForAnswer(_ answer: String, model: PrismAppModel, chatID: UUID) async -> Bool {
        for _ in 0..<200 {
            if model.selectedSessionID != chatID { model.selectSession(id: chatID) }
            if model.answerText == answer && model.resultStatus == .success { return true }
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        return false
    }
}

private struct NativeControlAppearanceFixture: View {
    @ObservedObject var preferences: PrismControlPreferences
    @State private var isEnabled = true

    var body: some View {
        VStack(spacing: 18) {
            Button("Fixture action") {}
                .prismButtonStyle(.plain)
            Toggle("Fixture switch", isOn: $isEnabled)
                .prismToggleStyle()
        }
        .padding(24)
        .frame(width: 360, height: 180)
        .background(Color(nsColor: .windowBackgroundColor))
        .prismControlAppearance(preferences)
    }
}

private func makeControlledService(
    _ fixture: NativeUIControlledRequests,
    historyGate: NativeUIHistoryGate? = nil
) -> PrismCoreServiceClient {
    PrismCoreServiceClient { request in
        switch request.method {
        case "prism.capabilities.list":
            return ["modes": CoreModeID.allCases.map { ["mode_id": $0.coreModeID, "capabilities": [String]()] }]
        case "prism.usage.snapshot":
            return [
                "source": "local_runtime", "scope": "session", "available": false, "model": "",
                "input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0,
                "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "api_calls": 0
            ]
        case "session.create":
            let ordinal = await fixture.nextSessionOrdinal()
            return ["session_id": "runtime-\(ordinal)", "stored_session_id": "stored-\(ordinal)"]
        case "session.close":
            return ["closed": true]
        case "session.delete":
            return ["deleted": request.params["session_id"] as? String ?? ""]
        case "session.list":
            return ["sessions": [[String: Any]]()]
        case "prism.execute":
            guard let text = request.params["input"] as? String,
                  let runtimeID = request.params["runtime_session_id"] as? String,
                  let executionID = request.params["execution_id"] as? String else {
                throw PrismCoreServiceError.invalidResponse("test execution omitted its identity")
            }
            await request.emit(event: "prism.execution.delta", payload: [
                "execution_id": executionID,
                "runtime_session_id": runtimeID,
                "text": "stream-\(text.suffix(1))"
            ])
            await fixture.markStarted(text, runtimeID: runtimeID, executionID: executionID)
            switch await fixture.waitForOutcome(text) {
            case .success(let result):
                return ["status": result.status.rawValue, "final_answer": result.answer, "errors": result.errors]
            case .failure(let message):
                throw PrismCoreServiceError.invalidResponse(message)
            }
        case "session.interrupt":
            let runtimeID = request.params["session_id"] as? String ?? ""
            let executionID = request.params["expected_prism_execution_id"] as? String ?? ""
            let interrupted = await fixture.cancel(runtimeID: runtimeID, executionID: executionID)
            return ["status": interrupted ? "interrupted" : "not_active", "interrupted": interrupted]
        case "session.history":
            await historyGate?.waitForBlockedHistoryFetch()
            return ["count": 0, "messages": []]
        default:
            throw PrismCoreServiceError.invalidResponse("unexpected test RPC: \(request.method)")
        }
    }
}

private enum NativeUIExecutionOutcome: Sendable {
    case success(PrismCoreResult)
    case failure(String)
}

private actor NativeUIControlledRequests {
    private struct Identity {
        let runtimeID: String
        let executionID: String
    }

    private var sessionOrdinal = 0
    private var identitiesByRequest: [String: Identity] = [:]
    private var pendingOutcomes: [String: NativeUIExecutionOutcome] = [:]
    private var resultWaiters: [String: CheckedContinuation<NativeUIExecutionOutcome, Never>] = [:]
    private var cancelledIdentities: [(String, String)] = []
    private var requestsWithoutAutomaticCancellationResult = Set<String>()

    func nextSessionOrdinal() -> Int {
        sessionOrdinal += 1
        return sessionOrdinal
    }

    func markStarted(_ request: String, runtimeID: String, executionID: String) {
        identitiesByRequest[request] = Identity(runtimeID: runtimeID, executionID: executionID)
    }

    func hasStarted(_ request: String) -> Bool {
        identitiesByRequest[request] != nil
    }

    func identity(for request: String) -> (runtimeID: String, executionID: String)? {
        guard let identity = identitiesByRequest[request] else { return nil }
        return (identity.runtimeID, identity.executionID)
    }

    func waitForOutcome(_ request: String) async -> NativeUIExecutionOutcome {
        if let outcome = pendingOutcomes.removeValue(forKey: request) { return outcome }
        return await withCheckedContinuation { resultWaiters[request] = $0 }
    }

    func resolve(_ request: String, result: PrismCoreResult) {
        complete(request, with: .success(result))
    }

    func fail(_ request: String, message: String) {
        complete(request, with: .failure(message))
    }

    func doNotResolveExecutionWhenCancelled(_ request: String) {
        requestsWithoutAutomaticCancellationResult.insert(request)
    }

    private func complete(_ request: String, with outcome: NativeUIExecutionOutcome) {
        if let waiter = resultWaiters.removeValue(forKey: request) {
            waiter.resume(returning: outcome)
        } else {
            pendingOutcomes[request] = outcome
        }
    }

    func cancel(runtimeID: String, executionID: String) -> Bool {
        guard let (request, _) = identitiesByRequest.first(where: {
            $0.value.runtimeID == runtimeID && $0.value.executionID == executionID
        }) else { return false }
        cancelledIdentities.append((runtimeID, executionID))
        if !requestsWithoutAutomaticCancellationResult.contains(request) {
            resolve(request, result: PrismCoreResult(answer: "", status: .cancelled, errors: ["user_cancelled"]))
        }
        return true
    }

    func cancellationSnapshot() -> [(String, String)] {
        cancelledIdentities
    }
}

private actor NativeUIHistoryGate {
    private var shouldBlockNextFetch = false
    private var hasEntered = false
    private var hasReleased = false
    private var entryWaiters: [CheckedContinuation<Void, Never>] = []
    private var releaseWaiters: [CheckedContinuation<Void, Never>] = []

    func blockNextHistoryFetch() {
        shouldBlockNextFetch = true
        hasEntered = false
        hasReleased = false
    }

    func waitForBlockedHistoryFetch() async {
        guard shouldBlockNextFetch else { return }
        shouldBlockNextFetch = false
        hasEntered = true
        let waiters = entryWaiters
        entryWaiters.removeAll()
        waiters.forEach { $0.resume() }
        guard !hasReleased else { return }
        await withCheckedContinuation { releaseWaiters.append($0) }
    }

    func waitUntilEntered() async {
        guard !hasEntered else { return }
        await withCheckedContinuation { entryWaiters.append($0) }
    }

    func release() {
        hasReleased = true
        let waiters = releaseWaiters
        releaseWaiters.removeAll()
        waiters.forEach { $0.resume() }
    }
}
