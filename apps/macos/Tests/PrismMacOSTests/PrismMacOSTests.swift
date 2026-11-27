import XCTest
@testable import PrismMacOS

struct PrismIsolatedTestPreferences {
    let suiteName: String
    let defaults: UserDefaults
}

extension XCTestCase {
    func makeIsolatedPrismPreferences() -> PrismIsolatedTestPreferences {
        let suiteName = "PrismTests.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suiteName)!
        addTeardownBlock { [suiteName] in
            UserDefaults(suiteName: suiteName)?.removePersistentDomain(forName: suiteName)
        }
        return PrismIsolatedTestPreferences(suiteName: suiteName, defaults: defaults)
    }

    @MainActor
    func makeIsolatedPrismAppModel(service: any PrismCoreService) -> PrismAppModel {
        let preferences = makeIsolatedPrismPreferences().defaults
#if PRISM_PRIVATE_BETA
        return PrismAppModel(
            service: service,
            preferences: preferences,
            distribution: .current,
            providerCredentialStore: InMemoryPrismProviderCredentialStore()
        )
#else
        return PrismAppModel(service: service, preferences: preferences)
#endif
    }
}

private func emptyCapabilityCatalogResponse() -> [String: Any] {
    let modes: [[String: Any]] = CoreModeID.allCases.map { mode in
        ["mode_id": mode.coreModeID, "capabilities": [String]()]
    }
    return ["modes": modes]
}

private func unavailableLocalUsageResponse() -> [String: Any] {
    [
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
}

@MainActor
private func stage12SubmittedModel(
    testCase: XCTestCase,
    response: [String: Any]? = nil,
    failure: PrismCoreServiceError? = nil
) async -> PrismAppModel {
    let service = PrismCoreServiceClient { request in
        switch request.method {
        case "prism.capabilities.list":
            return emptyCapabilityCatalogResponse()
        case "prism.usage.snapshot":
            return unavailableLocalUsageResponse()
        case "session.create":
            return ["session_id": "runtime-status", "stored_session_id": "stored-status"]
        case "prism.execute":
            if let failure { throw failure }
            return response ?? ["status": "failed", "final_answer": "", "errors": ["missing fixture"]]
        case "session.history":
            return ["count": 0, "messages": []]
        default:
            XCTFail("Unexpected RPC method: \\(request.method)")
            return [:]
        }
    }
    let model = testCase.makeIsolatedPrismAppModel(service: service)
    model.sendText = "Inspect the Core result"
    model.submit()
    for _ in 0..<200 where model.isSending {
        try? await Task.sleep(nanoseconds: 10_000_000)
    }
    return model
}

@MainActor
final class PrismMacOSTests: XCTestCase {
    func testIsolatedPreferencesCreateUniqueSuites() {
        let first = makeIsolatedPrismPreferences()
        let second = makeIsolatedPrismPreferences()

        XCTAssertNotEqual(first.suiteName, second.suiteName)
        first.defaults.set("first", forKey: "isolation-fixture")
        XCTAssertNil(second.defaults.object(forKey: "isolation-fixture"))
    }

    func testSettingsLoadAndPersistUsingInjectedUserDefaults() {
        let suiteName = "PrismMacOSTests-" + UUID().uuidString
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        preferences.set(AccentPreset.red.rawValue, forKey: "prism.accent")
        preferences.set(AppLanguage.english.rawValue, forKey: "prism.language")
        let service = PrismCoreServiceClient { _ in [:] }

        let model = PrismAppModel(service: service, preferences: preferences)

        XCTAssertEqual(model.accent, .red)
        XCTAssertEqual(model.language, .english)
        model.accent = .violet
        model.language = .russian
        XCTAssertEqual(preferences.string(forKey: "prism.accent"), AccentPreset.violet.rawValue)
        XCTAssertEqual(preferences.string(forKey: "prism.language"), AppLanguage.russian.rawValue)
    }

    func testComposerAndSessionControlsReflectBusyState() {
        let service = PrismCoreServiceClient { _ in [:] }
        let model = makeIsolatedPrismAppModel(service: service)

        XCTAssertFalse(model.canSubmit)
        XCTAssertTrue(model.canStartNewSession)
        model.sendText = "   "
        XCTAssertFalse(model.canSubmit)
        model.sendText = "Hello Prism"
        XCTAssertTrue(model.canSubmit)

        model.isCreatingSession = true
        XCTAssertFalse(model.canSubmit)
        XCTAssertFalse(model.canStartNewSession)
        model.isCreatingSession = false
        model.isSending = true
        XCTAssertFalse(model.canSubmit)
        XCTAssertFalse(model.canStartNewSession)
        model.isSending = false
        model.isLoadingSession = true
        XCTAssertFalse(model.canSubmit)
        XCTAssertFalse(model.canStartNewSession)
    }

    func testGatewayStatusTracksSuccessfulAndFailedRPCReachability() async throws {
        let disconnected = PrismCoreServiceClient(status: PrismServiceStatus(isConnected: false, label: "Checking")) { _ in
            ["sessions": []]
        }
        XCTAssertFalse(disconnected.status.isConnected)
        _ = try await disconnected.listSessions(limit: 1)
        XCTAssertTrue(disconnected.status.isConnected)

        let unavailable = PrismCoreServiceClient(status: PrismServiceStatus(isConnected: true, label: "Connected")) { _ in
            throw PrismCoreServiceError.transport("offline")
        }
        do {
            _ = try await unavailable.listSessions(limit: 1)
            XCTFail("Expected transport failure")
        } catch {
            XCTAssertFalse(unavailable.status.isConnected)
        }
    }

    func testSessionRefreshReconnectsAfterTransportFailure() async {
        let attempts = SessionListRetrySequence()
        let service = PrismCoreServiceClient(status: PrismServiceStatus(isConnected: false, label: "Checking")) { request in
            XCTAssertEqual(request.method, "session.list")
            if await attempts.shouldFail() {
                throw PrismCoreServiceError.transport("offline")
            }
            return ["sessions": []]
        }
        let model = makeIsolatedPrismAppModel(service: service)

        await model.refreshSessions()
        XCTAssertFalse(service.status.isConnected)
        XCTAssertNotNil(model.sessionStateError)

        await model.refreshSessions()
        XCTAssertTrue(service.status.isConnected)
        XCTAssertNil(model.sessionStateError)
    }

    func testAppLanguageSelectsLocalizedCopy() {
        XCTAssertEqual(AppLanguage.russian.localized(russian: "Настройки", english: "Settings"), "Настройки")
        XCTAssertEqual(AppLanguage.english.localized(russian: "Настройки", english: "Settings"), "Settings")
        XCTAssertEqual(PrismExecutionStatus.pendingApproval.displayName(in: .english), "Waiting for approval")
        XCTAssertEqual(AccentPreset.violet.title(in: .english), "Violet")
    }

    func testCoreModesExposeExactlyFiveExecutableIDs() {
        let modes = PrismAppModel.coreModes
        XCTAssertEqual(modes.filter(\.isExecutable).map(\.id), CoreModeID.allCases)
        XCTAssertEqual(Set(modes.filter(\.isExecutable).map(\.id)).count, 5)
        XCTAssertFalse(modes.contains { !$0.isExecutable && $0.id.title == "Coder Max" })
    }

    func testCoderMaxIsDisabledSeparateDestination() {
        let destination = PrismAppModel.developmentDestination
        XCTAssertEqual(destination.title, "Coder Max")
        XCTAssertFalse(destination.isExecutable)
        XCTAssertEqual(destination.note, "In development")
    }

    func testThemeTokenSelectionChangesAccentWithoutChangingBackground() {
        let monochrome = ThemeTokens.forPreset(.monochrome)
        let violet = ThemeTokens.forPreset(.violet)
        XCTAssertNotEqual(monochrome.accent, violet.accent)
        XCTAssertEqual(monochrome.background, violet.background)
    }


    func testLiveServiceReturnsCoreAnswerAndSurfacesRPCError() async throws {
        let service = PrismCoreServiceClient { request in
            XCTAssertEqual(request.method, "prism.execute")
            XCTAssertEqual(request.params["mode_id"] as? String, "universal")
            XCTAssertEqual(request.params["capabilities"] as? [String], [])
            return [
                "status": "success",
                "final_answer": "Core answer",
                "tool_calls": ["file_read:notes.md"],
                "side_effects": ["notes.md"]
            ]
        }

        let result = try await service.submit("Say hello", mode: .universal)
        XCTAssertEqual(result.answer, "Core answer")
        XCTAssertEqual(result.toolCalls, ["file_read:notes.md"])
        XCTAssertEqual(result.sideEffects, ["notes.md"])

        let failing = PrismCoreServiceClient { _ in
            throw PrismCoreServiceError.rpc(code: 5004, message: "provider_error")
        }
        do {
            _ = try await failing.submit("Say hello", mode: .universal)
            XCTFail("Expected RPC error")
        } catch let error as PrismCoreServiceError {
            XCTAssertEqual(error.description, "RPC 5004: provider_error")
        }
    }

    func testCancelExecutionUsesRuntimeSessionAndExpectedExecutionID() async throws {
        let service = PrismCoreServiceClient { request in
            XCTAssertEqual(request.method, "session.interrupt")
            XCTAssertEqual(request.params["session_id"] as? String, "runtime-cancel-live")
            XCTAssertEqual(request.params["expected_prism_execution_id"] as? String, "execution-cancel-live")
            return ["status": "interrupted", "interrupted": true]
        }

        let interrupted = try await service.cancelExecution(
            runtimeSessionID: "runtime-cancel-live",
            executionID: "execution-cancel-live"
        )

        XCTAssertTrue(interrupted)
    }

    func testCreateSessionKeepsGatewayRuntimeAndStoredIDsDistinct() async throws {
        let service = PrismCoreServiceClient { request in
            XCTAssertEqual(request.method, "session.create")
            XCTAssertEqual(request.params["title"] as? String, "New native session")
            return [
                "session_id": "runtime-a1b2c3d4",
                "stored_session_id": "stored-uuid-1234",
                "message_count": 0,
                "messages": []
            ]
        }

        let session = try await service.createSession(title: "New native session")
        XCTAssertEqual(session.runtimeID, "runtime-a1b2c3d4")
        XCTAssertEqual(session.storedID, "stored-uuid-1234")
    }

    func testListSessionsUsesStoredIDsFromGatewayRows() async throws {
        let service = PrismCoreServiceClient { request in
            XCTAssertEqual(request.method, "session.list")
            XCTAssertEqual(request.params["limit"] as? Int, 40)
            XCTAssertEqual(request.params["include_hidden"] as? Bool, false)
            return ["sessions": [[
                "id": "stored-session-40",
                "title": "Research notes",
                "preview": "First verified source",
                "started_at": 1720000000.0,
                "message_count": 3,
                "source": "prism"
            ]]]
        }

        let sessions = try await service.listSessions(limit: 40)
        XCTAssertEqual(sessions.count, 1)
        XCTAssertEqual(sessions[0].storedID, "stored-session-40")
        XCTAssertEqual(sessions[0].title, "Research notes")
        XCTAssertEqual(sessions[0].messageCount, 3)
    }

    func testResumeUsesStoredIDAndReturnsNewRuntimeID() async throws {
        let service = PrismCoreServiceClient { request in
            XCTAssertEqual(request.method, "session.resume")
            XCTAssertEqual(request.params["session_id"] as? String, "stored-original")
            XCTAssertEqual(request.params["defer_history"] as? Bool, false)
            XCTAssertEqual(request.params["omit_messages"] as? Bool, false)
            return [
                "session_id": "runtime-after-resume",
                "session_key": "stored-resolved",
                "messages": []
            ]
        }

        let session = try await service.resumeSession(storedID: "stored-original")
        XCTAssertEqual(session.runtimeID, "runtime-after-resume")
        XCTAssertEqual(session.storedID, "stored-resolved")
    }

    func testSessionHistoryUsesRuntimeIDAndReadsGatewayTextField() async throws {
        let service = PrismCoreServiceClient { request in
            XCTAssertEqual(request.method, "session.history")
            XCTAssertEqual(request.params["session_id"] as? String, "runtime-live-id")
            return ["count": 2, "messages": [
                ["role": "user", "text": "Find primary sources"],
                ["role": "assistant", "text": "I found two sources." ]
            ]]
        }

        let messages = try await service.sessionHistory(runtimeID: "runtime-live-id")
        XCTAssertEqual(messages.map(\.role), ["user", "assistant"])
        XCTAssertEqual(messages.compactMap(\.text), ["Find primary sources", "I found two sources."])
    }

    func testRefreshSessionsLoadsStoredGatewayRowsAndKeepsLocalDraft() async {
        let service = PrismCoreServiceClient { request in
            XCTAssertEqual(request.method, "session.list")
            return ["sessions": [[
                "id": "stored-session-51",
                "title": "Earlier work",
                "preview": "Existing transcript",
                "started_at": 1720000001.0,
                "message_count": 4,
                "source": "prism"
            ]]]
        }
        let model = makeIsolatedPrismAppModel(service: service)
        let draftID = model.selectedSessionID

        await model.refreshSessions()

        XCTAssertTrue(model.sessions.contains { $0.id == draftID && $0.storedID == nil })
        let stored = model.sessions.first { $0.storedID == "stored-session-51" }
        XCTAssertEqual(stored?.title, "Earlier work")
        XCTAssertNil(stored?.runtimeID)
        XCTAssertEqual(stored?.mode, .universal)
    }

    func testSelectStoredSessionResumesAndLoadsTranscriptUsingRuntimeID() async {
        let service = PrismCoreServiceClient { request in
            switch request.method {
        case "prism.capabilities.list":
            return emptyCapabilityCatalogResponse()
        case "prism.usage.snapshot":
            return unavailableLocalUsageResponse()
            case "session.resume":
                XCTAssertEqual(request.params["session_id"] as? String, "stored-session-51")
                return ["session_id": "runtime-resumed-51", "session_key": "stored-session-51", "messages": []]
            case "session.history":
                XCTAssertEqual(request.params["session_id"] as? String, "runtime-resumed-51")
                return ["count": 2, "messages": [
                    ["role": "user", "text": "Earlier question"],
                    ["role": "assistant", "text": "Earlier answer"]
                ]]
            default:
                XCTFail("Unexpected RPC method: \\(request.method)")
                return [:]
            }
        }
        let model = makeIsolatedPrismAppModel(service: service)
        let stored = Session(title: "Earlier work", mode: .universal, storedID: "stored-session-51")
        model.sessions.append(stored)

        model.selectSession(id: stored.id)

        for _ in 0..<200 where model.isLoadingSession {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        let resumed = model.sessions.first { $0.id == stored.id }
        XCTAssertEqual(resumed?.runtimeID, "runtime-resumed-51")
        XCTAssertEqual(resumed?.storedID, "stored-session-51")
        XCTAssertEqual(resumed?.messages.compactMap { $0.text }, ["Earlier question", "Earlier answer"])
        XCTAssertNil(model.sessionStateError)
    }

    func testAllFiveModesRouteThroughNativeModelToExpectedCoreIDs() async {
        for mode in CoreModeID.allCases {
            let capture = ModeRouteCapture()
            let service = PrismCoreServiceClient { request in
                switch request.method {
        case "prism.capabilities.list":
            return emptyCapabilityCatalogResponse()
        case "prism.usage.snapshot":
            return unavailableLocalUsageResponse()
                case "session.create":
                    return ["session_id": "runtime-\(mode.rawValue)", "stored_session_id": "stored-\(mode.rawValue)"]
                case "prism.execute":
                    await capture.record(request.params["mode_id"] as? String)
                    return ["status": "success", "final_answer": "Mode route verified"]
                case "session.history":
                    return ["count": 0, "messages": []]
                default:
                    XCTFail("Unexpected RPC method: \(request.method)")
                    return [:]
                }
            }
            let model = makeIsolatedPrismAppModel(service: service)
            model.select(mode: mode)
            model.sendText = "Verify mode route"
            model.submit()

            for _ in 0..<200 where model.isSending {
                try? await Task.sleep(nanoseconds: 10_000_000)
            }

            XCTAssertFalse(model.isSending)
            XCTAssertNil(model.errorText)
            let routedID = await capture.value()
            XCTAssertEqual(routedID, mode.coreModeID, "Unexpected Gateway mode ID for \(mode.rawValue)")
        }
    }

    func testNativeTurnStreamsOnlyCorrelatedExecutionDeltasBeforeResult() async {
        let suiteName = "PrismMacOSTests.\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }

        let gate = NativeExecutionGate()
        let capture = ExecutionIdentityCapture()
        let service = PrismCoreServiceClient { request in
            switch request.method {
        case "prism.capabilities.list":
            return emptyCapabilityCatalogResponse()
        case "prism.usage.snapshot":
            return unavailableLocalUsageResponse()
            case "session.create":
                return ["session_id": "runtime-stream", "stored_session_id": "stored-stream"]
            case "prism.execute":
                let executionID = request.params["execution_id"] as? String ?? ""
                let runtimeID = request.params["runtime_session_id"] as? String ?? ""
                await capture.record(runtimeID: runtimeID, storedID: request.params["session_id"] as? String, executionID: executionID)
                await request.emit(event: "prism.execution.delta", payload: [
                    "execution_id": "another-execution",
                    "runtime_session_id": runtimeID,
                    "text": "must be ignored"
                ])
                await request.emit(event: "prism.execution.delta", payload: [
                    "execution_id": executionID,
                    "runtime_session_id": runtimeID,
                    "text": "live chunk"
                ])
                await gate.wait()
                return ["status": "success", "final_answer": "Final answer"]
            case "session.history":
                return ["count": 0, "messages": []]
            default:
                XCTFail("Unexpected RPC method: \\(request.method)")
                return [:]
            }
        }
        let model = PrismAppModel(service: service, preferences: preferences)
        model.sendText = "Stream this response"
        model.submit()

        for _ in 0..<200 where model.streamingAnswer.isEmpty {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        XCTAssertEqual(model.streamingAnswer, "live chunk")
        let identity = await capture.snapshot()
        XCTAssertEqual(identity.runtimeID, "runtime-stream")
        XCTAssertEqual(identity.storedID, "stored-stream")
        XCTAssertFalse(identity.executionID.isEmpty)

        await gate.release()
        for _ in 0..<200 where model.isSending {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        XCTAssertFalse(model.isSending)
        XCTAssertEqual(model.answerText, "Final answer")
    }

    func testCancelRunningNativeTurnUsesItsExecutionIdentityAndWaitsForCoreTerminalResult() async {
        let suiteName = "PrismMacOSTests.\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }

        let gate = NativeExecutionGate()
        let identityCapture = ExecutionIdentityCapture()
        let service = PrismCoreServiceClient { request in
            switch request.method {
        case "prism.capabilities.list":
            return emptyCapabilityCatalogResponse()
        case "prism.usage.snapshot":
            return unavailableLocalUsageResponse()
            case "session.create":
                return ["session_id": "runtime-native-cancel", "stored_session_id": "stored-native-cancel"]
            case "prism.execute":
                let runtimeID = request.params["runtime_session_id"] as? String ?? ""
                let storedID = request.params["session_id"] as? String
                let executionID = request.params["execution_id"] as? String ?? ""
                await identityCapture.record(runtimeID: runtimeID, storedID: storedID, executionID: executionID)
                await gate.wait()
                return ["status": "cancelled", "final_answer": "", "errors": ["user_cancelled"]]
            case "session.interrupt":
                let identity = await identityCapture.snapshot()
                XCTAssertEqual(request.params["session_id"] as? String, identity.runtimeID)
                XCTAssertEqual(request.params["expected_prism_execution_id"] as? String, identity.executionID)
                await gate.release()
                return ["status": "interrupted", "interrupted": true]
            case "session.history":
                return ["count": 0, "messages": []]
            default:
                XCTFail("Unexpected RPC method: \\(request.method)")
                return [:]
            }
        }
        let model = PrismAppModel(service: service, preferences: preferences)
        model.sendText = "Cancel this turn"
        model.submit()

        for _ in 0..<200 {
            let identity = await identityCapture.snapshot()
            if !identity.executionID.isEmpty { break }
            try? await Task.sleep(nanoseconds: 10_000_000)
        }

        XCTAssertTrue(model.canCancelExecution)
        model.cancelCurrentExecution()
        for _ in 0..<200 where model.isSending || model.isCancelling {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }

        XCTAssertFalse(model.isSending)
        XCTAssertEqual(model.resultStatus, .cancelled)
        XCTAssertNil(model.errorText)
        XCTAssertEqual(model.answerText, "Пользователя остановил генерацию ответа")
    }

    func testAddingNewChatDuringResponseKeepsItsStreamAndCancellationStaysChatScoped() async {
        let suiteName = "PrismMacOSTests.\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }

        let gate = NativeExecutionGate()
        let identityCapture = ExecutionIdentityCapture()
        let service = PrismCoreServiceClient { request in
            switch request.method {
            case "prism.capabilities.list":
                return emptyCapabilityCatalogResponse()
            case "prism.usage.snapshot":
                return unavailableLocalUsageResponse()
            case "session.create":
                return ["session_id": "runtime-native-switch", "stored_session_id": "stored-native-switch"]
            case "prism.execute":
                let runtimeID = request.params["runtime_session_id"] as? String ?? ""
                let storedID = request.params["session_id"] as? String
                let executionID = request.params["execution_id"] as? String ?? ""
                await identityCapture.record(runtimeID: runtimeID, storedID: storedID, executionID: executionID)
                await gate.wait()
                return ["status": "cancelled", "final_answer": "", "errors": ["user_cancelled"]]
            case "session.interrupt":
                let identity = await identityCapture.snapshot()
                XCTAssertEqual(request.params["session_id"] as? String, identity.runtimeID)
                XCTAssertEqual(request.params["expected_prism_execution_id"] as? String, identity.executionID)
                await gate.release()
                return ["status": "interrupted", "interrupted": true]
            case "session.history":
                return ["count": 0, "messages": []]
            default:
                XCTFail("Unexpected RPC method: \\(request.method)")
                return [:]
            }
        }
        let model = PrismAppModel(service: service, preferences: preferences)
        model.sendText = "Keep this response running"
        model.submit()

        for _ in 0..<200 {
            let identity = await identityCapture.snapshot()
            if !identity.executionID.isEmpty { break }
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        let executingSessionID = model.selectedSessionID
        model.streamingAnswer = "Первая часть ответа"

        model.addSession()
        let newSessionID = model.selectedSessionID
        XCTAssertNotEqual(newSessionID, executingSessionID)
        XCTAssertTrue(model.visibleStreamingAnswer.isEmpty)
        XCTAssertFalse(model.canCancelExecution, "An idle chat must not expose cancellation for another chat's request")

        PrismKeyboardCommand.stopGeneration.perform(on: model)
        try? await Task.sleep(nanoseconds: 10_000_000)
        XCTAssertTrue(model.isSending, "Stopping in the new chat must leave the original request running")

        model.selectSession(id: executingSessionID)
        XCTAssertEqual(model.visibleStreamingAnswer, "Первая часть ответа")
        XCTAssertTrue(model.canCancelExecution)
        PrismKeyboardCommand.stopGeneration.perform(on: model)
        for _ in 0..<200 where model.isSending || model.isCancelling {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        XCTAssertFalse(model.isSending)

        model.selectSession(id: newSessionID)
        XCTAssertFalse(model.isSendingForSelectedSession)
        XCTAssertTrue(model.visibleStreamingAnswer.isEmpty)
    }

    func testNativeTurnCreatesSessionExecutesWithStoredIDAndReadsHistoryWithRuntimeID() async {
        let capture = SessionRoutingCapture()
        let service = PrismCoreServiceClient { request in
            await capture.record(method: request.method, sessionID: request.params["session_id"] as? String)
            switch request.method {
        case "prism.capabilities.list":
            return emptyCapabilityCatalogResponse()
        case "prism.usage.snapshot":
            return unavailableLocalUsageResponse()
            case "session.create":
                let title = request.params["title"] as? String
                XCTAssertTrue(
                    [PrismNewChatTitle.russian, PrismNewChatTitle.english].contains(title),
                    "A new Core session carries the untitled name"
                )
                return ["session_id": "runtime-live-id", "stored_session_id": "stored-session-uuid", "message_count": 0, "messages": []]
            case "prism.execute":
                return [
                    "status": "success",
                    "final_answer": "Core answer",
                    "tool_calls": [],
                    "side_effects": []
                ]
            case "session.history":
                return ["count": 2, "messages": [
                    ["role": "user", "text": "Hello Prism"],
                    ["role": "assistant", "text": "Core answer"]
                ]]
            default:
                XCTFail("Unexpected RPC method: \(request.method)")
                return [:]
            }
        }
        let model = makeIsolatedPrismAppModel(service: service)
        model.sendText = "Hello Prism"
        model.submit()

        for _ in 0..<200 where model.isSending {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        let snapshot = await capture.snapshot()
        XCTAssertEqual(snapshot.methods, ["session.create", "prism.capabilities.list", "prism.execute", "session.history", "prism.usage.snapshot"])
        XCTAssertEqual(snapshot.executeSessionID, "stored-session-uuid")
        XCTAssertEqual(snapshot.historySessionID, "runtime-live-id")
        XCTAssertEqual(model.errorText, nil)
        XCTAssertEqual(model.lastCoreResult?.status, .success)
        XCTAssertEqual(model.lastCoreResult?.answer, "Core answer")
        XCTAssertEqual(model.lastCoreResult?.toolCalls, [])
        XCTAssertEqual(model.lastCoreResult?.sideEffects, [])
        XCTAssertEqual(model.selectedSession?.messages.compactMap(\.text), ["Hello Prism", "Core answer"])
    }

    func testNativeSmokeRunnerUsesAppModelLifecycleAndPreservesExecutionMetadata() async throws {
        let capture = SessionRoutingCapture()
        let prompt = "Reply exactly with NATIVE_MODEL_SMOKE_TEST"
        let service = PrismCoreServiceClient { request in
            await capture.record(method: request.method, sessionID: request.params["session_id"] as? String)
            switch request.method {
        case "prism.capabilities.list":
            return emptyCapabilityCatalogResponse()
        case "prism.usage.snapshot":
            return unavailableLocalUsageResponse()
            case "session.create":
                return ["session_id": "runtime-smoke", "stored_session_id": "stored-smoke"]
            case "prism.execute":
                XCTAssertEqual(request.params["input"] as? String, prompt)
                XCTAssertEqual(request.params["capabilities"] as? [String], [])
                return [
                    "status": "success",
                    "final_answer": "NATIVE_MODEL_SMOKE_TEST",
                    "errors": [],
                    "tool_calls": [],
                    "side_effects": []
                ]
            case "session.history":
                return ["count": 2, "messages": [
                    ["role": "user", "text": prompt],
                    ["role": "assistant", "text": "NATIVE_MODEL_SMOKE_TEST"]
                ]]
            default:
                XCTFail("Unexpected RPC method: \\(request.method)")
                return [:]
            }
        }
        let model = makeIsolatedPrismAppModel(service: service)
        let outcome = try await PrismSmokeRunner.executeThroughNativeModel(
            model,
            prompt: prompt,
            pollIntervalNanoseconds: 1_000_000,
            maxPolls: 200
        )

        var snapshot = await capture.snapshot()
        for _ in 0..<100 where !snapshot.methods.contains("prism.usage.snapshot") {
            try await Task.sleep(nanoseconds: 20_000_000)
            snapshot = await capture.snapshot()
        }
        XCTAssertEqual(snapshot.methods, ["session.create", "prism.capabilities.list", "prism.execute", "session.history", "prism.usage.snapshot"])
        XCTAssertEqual(snapshot.executeSessionID, "stored-smoke")
        XCTAssertEqual(snapshot.historySessionID, "runtime-smoke")
        XCTAssertEqual(outcome.result.status, .success)
        XCTAssertEqual(outcome.displayedStatus, .success)
        XCTAssertEqual(outcome.result.answer, "NATIVE_MODEL_SMOKE_TEST")
        XCTAssertEqual(outcome.result.toolCalls, [])
        XCTAssertEqual(outcome.result.sideEffects, [])
        XCTAssertTrue(outcome.result.toolCallsReported)
        XCTAssertTrue(outcome.result.sideEffectsReported)
        XCTAssertEqual(outcome.storedSessionID, "stored-smoke")
        XCTAssertEqual(outcome.runtimeSessionID, "runtime-smoke")
        XCTAssertNil(outcome.sessionHistoryError)
    }

    func testPartialCoreResultKeepsAnswerAndErrorVisible() async {
        let model = await stage12SubmittedModel(testCase: self, response: [
            "status": "partial",
            "final_answer": "Partial answer",
            "errors": ["one check failed"]
        ])

        XCTAssertFalse(model.isSending)
        XCTAssertEqual(model.resultStatus, .partial)
        XCTAssertEqual(model.answerText, "Partial answer")
        XCTAssertEqual(model.errorText, "one check failed")
    }

    func testNotVerifiedCoreResultIsNotPresentedAsVerifiedSuccess() async {
        let model = await stage12SubmittedModel(testCase: self, response: [
            "status": "not_verified",
            "final_answer": "Unverified answer",
            "errors": []
        ])

        XCTAssertFalse(model.isSending)
        XCTAssertEqual(model.resultStatus, .notVerified)
        XCTAssertEqual(model.answerText, "Unverified answer")
        XCTAssertEqual(model.errorText, "Результат не подтверждён.")
    }

    func testErrorCoreStatusDoesNotPresentItsAnswerAsSuccess() async {
        let model = await stage12SubmittedModel(testCase: self, response: [
            "status": "error",
            "final_answer": "Untrusted answer",
            "errors": ["gateway_error"]
        ])

        XCTAssertFalse(model.isSending)
        XCTAssertEqual(model.resultStatus, .error)
        XCTAssertTrue(model.answerText.isEmpty)
        XCTAssertEqual(model.errorText, "gateway_error")
    }

    func testTimeoutCoreStatusDoesNotPresentItsAnswerAsSuccess() async {
        let model = await stage12SubmittedModel(testCase: self, response: [
            "status": "timeout",
            "final_answer": "Untrusted answer",
            "errors": ["request timed out"]
        ])

        XCTAssertFalse(model.isSending)
        XCTAssertEqual(model.resultStatus, .timeout)
        XCTAssertTrue(model.answerText.isEmpty)
        XCTAssertEqual(model.errorText, "request timed out")
    }

    func testSubmitTransportFailureIsPresentedAsAnError() async {
        let model = await stage12SubmittedModel(testCase: self, failure: .transport("simulated disconnect"))

        XCTAssertFalse(model.isSending)
        XCTAssertEqual(model.resultStatus, .error)
        XCTAssertNil(model.lastCoreResult)
        XCTAssertTrue(model.answerText.isEmpty)
        let message = model.errorText ?? ""
        XCTAssertTrue(message.contains("Связь с Prism Core прервалась"), message)
        XCTAssertTrue(message.contains("Отправить ещё раз"), message)
        XCTAssertEqual(model.sendText, "Inspect the Core result", "The unsent message stays in the composer")
    }

    func testFailedCoreResultIsPresentedAsFailureNotAssistantSuccess() async {
        let service = PrismCoreServiceClient { request in
            switch request.method {
        case "prism.capabilities.list":
            return emptyCapabilityCatalogResponse()
        case "prism.usage.snapshot":
            return unavailableLocalUsageResponse()
            case "session.create":
                return ["session_id": "runtime-failed", "stored_session_id": "stored-failed"]
            case "prism.execute":
                return ["status": "failed", "final_answer": "Provider request failed.", "errors": ["provider_error"]]
            case "session.history":
                return ["count": 0, "messages": []]
            default:
                XCTFail("Unexpected RPC method: \\(request.method)")
                return [:]
            }
        }
        let model = makeIsolatedPrismAppModel(service: service)
        model.sendText = "Run request"
        model.submit()

        for _ in 0..<200 where model.isSending {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        XCTAssertTrue(model.answerText.isEmpty)
        XCTAssertEqual(model.errorText, "provider_error")
    }

    func testRetryResubmitsFailedNativeTurnAsAnExplicitNewRequest() async {
        var executeCount = 0
        let service = PrismCoreServiceClient { request in
            switch request.method {
        case "prism.capabilities.list":
            return emptyCapabilityCatalogResponse()
        case "prism.usage.snapshot":
            return unavailableLocalUsageResponse()
            case "session.create":
                return ["session_id": "runtime-retry", "stored_session_id": "stored-retry"]
            case "prism.execute":
                executeCount += 1
                XCTAssertEqual(request.params["session_id"] as? String, "stored-retry")
                if executeCount == 1 {
                    return ["status": "failed", "final_answer": "", "errors": ["provider_error"]]
                }
                return ["status": "success", "final_answer": "Retry succeeded"]
            case "session.history":
                guard executeCount > 1 else { return ["count": 0, "messages": []] }
                return ["count": 3, "messages": [
                    ["role": "user", "text": "Retry this safely"],
                    ["role": "user", "text": "Retry this safely"],
                    ["role": "assistant", "text": "Retry succeeded"]
                ]]
            default:
                XCTFail("Unexpected RPC method: \\(request.method)")
                return [:]
            }
        }
        let model = makeIsolatedPrismAppModel(service: service)
        model.sendText = "Retry this safely"
        model.submit()

        for _ in 0..<200 where model.isSending {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        XCTAssertTrue(model.canRetry)
        XCTAssertEqual(model.selectedSession?.messages.filter { $0.role == "user" }.count, 1)

        model.retryLastRequest()
        for _ in 0..<200 where model.isSending {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }

        XCTAssertEqual(executeCount, 2)
        XCTAssertEqual(model.resultStatus, .success)
        XCTAssertEqual(model.answerText, "Retry succeeded")
        XCTAssertEqual(model.selectedSession?.messages.filter { $0.role == "user" }.count, 2)
        XCTAssertFalse(model.canRetry)
    }

    func testCancelledCoreResultIsPresentedAsCancelledWithoutSuccessAnswer() async {
        let suiteName = "PrismMacOSTests.\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }

        let service = PrismCoreServiceClient { request in
            switch request.method {
        case "prism.capabilities.list":
            return emptyCapabilityCatalogResponse()
        case "prism.usage.snapshot":
            return unavailableLocalUsageResponse()
            case "session.create":
                return ["session_id": "runtime-cancelled", "stored_session_id": "stored-cancelled"]
            case "prism.execute":
                return ["status": "cancelled", "final_answer": "", "errors": ["provider_cancelled"]]
            case "session.history":
                return ["count": 0, "messages": []]
            default:
                XCTFail("Unexpected RPC method: \(request.method)")
                return [:]
            }
        }
        let model = PrismAppModel(service: service, preferences: preferences)
        model.sendText = "Run request"
        model.submit()

        for _ in 0..<200 where model.isSending {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        XCTAssertEqual(model.resultStatus, .cancelled)
        XCTAssertTrue(model.answerText.isEmpty)
        XCTAssertEqual(model.errorText, "provider_cancelled")
    }

    func testSuccessStatusWithErrorsIsShownAsErrorNotSuccess() async {
        let service = PrismCoreServiceClient { request in
            switch request.method {
        case "prism.capabilities.list":
            return emptyCapabilityCatalogResponse()
        case "prism.usage.snapshot":
            return unavailableLocalUsageResponse()
            case "session.create":
                return ["session_id": "runtime-inconsistent", "stored_session_id": "stored-inconsistent"]
            case "prism.execute":
                return ["status": "success", "final_answer": "Untrusted success", "errors": ["inconsistent Core result"]]
            case "session.history":
                return ["count": 0, "messages": []]
            default:
                XCTFail("Unexpected RPC method: \\(request.method)")
                return [:]
            }
        }
        let model = makeIsolatedPrismAppModel(service: service)
        model.sendText = "Run request"
        model.submit()

        for _ in 0..<200 where model.isSending {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        XCTAssertEqual(model.resultStatus, .error)
        XCTAssertTrue(model.answerText.isEmpty)
        XCTAssertEqual(model.errorText, "inconsistent Core result")
    }

    func testApprovalCardStartsHiddenAndOnlyShowsAfterCoreRequestsApproval() async {
        let service = PrismCoreServiceClient { request in
            switch request.method {
        case "prism.capabilities.list":
            return emptyCapabilityCatalogResponse()
        case "prism.usage.snapshot":
            return unavailableLocalUsageResponse()
            case "session.create":
                return ["session_id": "runtime-approval", "stored_session_id": "stored-approval"]
            case "prism.execute":
                return ["status": "pending_approval", "final_answer": "", "pending_approvals": ["file_write: report.md"]]
            case "session.history":
                return ["count": 0, "messages": []]
            default:
                XCTFail("Unexpected RPC method: \\(request.method)")
                return [:]
            }
        }
        let model = makeIsolatedPrismAppModel(service: service)
        XCTAssertFalse(model.showApproval)

        model.sendText = "Prepare the report"
        model.submit()
        for _ in 0..<200 where model.isSending {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        XCTAssertTrue(model.showApproval)
    }

    func testPendingApprovalWithoutRequestDetailsFailsClosed() async {
        let service = PrismCoreServiceClient { request in
            switch request.method {
        case "prism.capabilities.list":
            return emptyCapabilityCatalogResponse()
        case "prism.usage.snapshot":
            return unavailableLocalUsageResponse()
            case "session.create":
                return ["session_id": "runtime-empty-approval", "stored_session_id": "stored-empty-approval"]
            case "prism.execute":
                return ["status": "pending_approval", "final_answer": "", "pending_approvals": []]
            case "session.history":
                return ["count": 0, "messages": []]
            default:
                XCTFail("Unexpected RPC method: \(request.method)")
                return [:]
            }
        }
        let model = makeIsolatedPrismAppModel(service: service)
        model.sendText = "Prepare the report"
        model.submit()

        for _ in 0..<200 where model.isSending {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        XCTAssertFalse(model.showApproval)
        XCTAssertEqual(model.resultStatus, .error)
        XCTAssertTrue(model.answerText.isEmpty)
        XCTAssertEqual(model.errorText, "Core сообщил об ожидании подтверждения без данных запроса.")
    }

    func testNativeApprovalCardWaitsForAndReturnsTheExplicitUserChoice() async {
        let responseCapture = PrismApprovalResponseCapture()
        let approvalParams: [String: Any] = [
            "session_id": "runtime-native-approval",
            "request_id": "approval-native-1",
            "command": "printf approval-review",
            "description": "Review the requested action",
            "choices": ["once", "deny"],
            "allow_permanent": false,
            "allow_session": false,
            "tool_name": "execute_code"
        ]
        let service = PrismCoreServiceClient { request in
            switch request.method {
        case "prism.capabilities.list":
            return emptyCapabilityCatalogResponse()
        case "prism.usage.snapshot":
            return unavailableLocalUsageResponse()
            case "session.create":
                return ["session_id": "runtime-native-approval", "stored_session_id": "stored-native-approval"]
            case "prism.execute":
                let response = await request.respondToServerRequest(
                    id: "srq-native-approval",
                    method: "approval",
                    params: approvalParams
                )
                await responseCapture.record(response)
                return ["status": "success", "final_answer": "Core completed", "tool_calls": [], "side_effects": []]
            case "session.history":
                return ["messages": []]
            default:
                XCTFail("Unexpected RPC method: \(request.method)")
                return [:]
            }
        }
        let model = makeIsolatedPrismAppModel(service: service)
        model.sendText = "Run the requested action"
        model.submit()

        for _ in 0..<200 where !model.approvalRequests.contains(where: { $0.serverRequestID == "srq-native-approval" }) {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        XCTAssertTrue(model.isSending)
        XCTAssertEqual(model.approvalRequests.first?.command, "printf approval-review")
        XCTAssertEqual(model.approvalRequests.first?.choices, [.once, .deny])
        let beforeChoice = await responseCapture.snapshot()
        XCTAssertNil(beforeChoice)

        model.respondToApproval(serverRequestID: "srq-native-approval", choice: .once)
        for _ in 0..<200 where model.isSending {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }

        let response = await responseCapture.snapshot()
        XCTAssertEqual(response?["choice"] as? String, "once")
        XCTAssertNil(response?["all"])
        XCTAssertEqual(model.resultStatus, .success)
    }

    func testSessionResumeReplaysOpenApprovalAndRespondsWithTheOriginalID() async throws {
        let python = URL(fileURLWithPath: "/usr/bin/python3")
        XCTAssertTrue(FileManager.default.isExecutableFile(atPath: python.path))

        let server = Process()
        let stdout = Pipe()
        let stderr = Pipe()
        server.executableURL = python
        server.arguments = ["-u", "-c", PrismApprovalFixtures.sessionResumeServer]
        server.standardOutput = stdout
        server.standardError = stderr
        try server.run()
        defer {
            if server.isRunning {
                server.terminate()
                server.waitUntilExit()
            }
        }

        let port = try Self.readPortLine(stdout.fileHandleForReading)
        let service = PrismCoreServiceClient(endpoint: URL(string: "ws://127.0.0.1:\(port)/")!)
        let approvalCapture = PrismApprovalCapture()
        let session = try await service.resumeSession(
            storedID: "stored-replayed",
            onApproval: { request in
                await approvalCapture.record(request)
                return PrismApprovalDecision(choice: .deny)
            },
            onApprovalCancelled: { _, _ in }
        )

        server.waitUntilExit()
        XCTAssertEqual(server.terminationStatus, 0)
        XCTAssertEqual(session.runtimeID, "runtime-replayed")
        XCTAssertEqual(session.storedID, "stored-replayed")
        let request = await approvalCapture.snapshot()
        XCTAssertEqual(request?.serverRequestID, "srq-resumed-approval")
        XCTAssertEqual(request?.sessionID, "runtime-replayed")
        XCTAssertEqual(request?.replayed, true)
    }

    func testTransportDisconnectFailsClosedForPendingApproval() async throws {
        let python = URL(fileURLWithPath: "/usr/bin/python3")
        XCTAssertTrue(FileManager.default.isExecutableFile(atPath: python.path))

        let server = Process()
        let stdout = Pipe()
        let stderr = Pipe()
        server.executableURL = python
        server.arguments = ["-u", "-c", PrismApprovalFixtures.disconnectDuringApprovalServer]
        server.standardOutput = stdout
        server.standardError = stderr
        try server.run()
        defer {
            if server.isRunning {
                server.terminate()
                server.waitUntilExit()
            }
        }

        let port = try Self.readPortLine(stdout.fileHandleForReading)
        let service = PrismCoreServiceClient(endpoint: URL(string: "ws://127.0.0.1:\(port)/")!)
        let gate = ApprovalTimeoutGate()
        let cancellationCapture = PrismApprovalCancellationCapture()
        do {
            _ = try await service.execute(
                "Run an action interrupted by transport loss",
                mode: .universal,
                storedSessionID: "stored-disconnect-approval",
                runtimeSessionID: "runtime-disconnect-approval",
                executionID: "execution-disconnect-approval",
                onDelta: { _ in },
                onApproval: { _ in await gate.wait() },
                onApprovalCancelled: { id, reason in
                    await cancellationCapture.record(id: id, reason: reason)
                    await gate.cancel()
                }
            )
            XCTFail("Expected the disconnected execution to fail")
        } catch {
            XCTAssertFalse(service.status.isConnected)
        }

        server.waitUntilExit()
        let serverError = String(data: stderr.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
        XCTAssertEqual(server.terminationStatus, 0, serverError)
        var cancellation = await cancellationCapture.snapshot()
        for _ in 0..<100 where cancellation.id.isEmpty {
            try? await Task.sleep(nanoseconds: 10_000_000)
            cancellation = await cancellationCapture.snapshot()
        }
        XCTAssertEqual(cancellation.id, "srq-disconnect-approval")
        XCTAssertEqual(cancellation.reason, "transport_disconnected")
    }

    func testWebSocketRPCRespondsToApprovalAndDeliversDeltaBeforeFinalResponse() async throws {
        let python = URL(fileURLWithPath: "/usr/bin/python3")
        XCTAssertTrue(FileManager.default.isExecutableFile(atPath: python.path))

        let server = Process()
        let stdout = Pipe()
        let stderr = Pipe()
        server.executableURL = python
        server.arguments = ["-u", "-c", Self.prismExecutionStreamingWebSocketServer]
        server.standardOutput = stdout
        server.standardError = stderr
        try server.run()
        defer {
            if server.isRunning {
                server.terminate()
                server.waitUntilExit()
            }
        }

        let port = try Self.readPortLine(stdout.fileHandleForReading)
        let endpoint = URL(string: "ws://127.0.0.1:\(port)/")!
        let service = PrismCoreServiceClient(endpoint: endpoint)
        let deltas = PrismDeltaCapture()
        let approvalCapture = PrismApprovalCapture()
        let gatewaySession = try await service.createSession(title: "Streaming")
        let result = try await service.execute(
            "Stream without tools",
            mode: .universal,
            storedSessionID: gatewaySession.storedID,
            runtimeSessionID: gatewaySession.runtimeID,
            executionID: "execution-websocket",
            onDelta: { deltas.append($0) },
            onApproval: { request in
                await approvalCapture.record(request)
                return PrismApprovalDecision(choice: .once)
            },
            onApprovalCancelled: { _, _ in }
        )

        server.waitUntilExit()
        XCTAssertEqual(server.terminationStatus, 0)
        XCTAssertEqual(gatewaySession.runtimeID, "runtime-websocket")
        XCTAssertEqual(gatewaySession.storedID, "stored-websocket")
        let approval = await approvalCapture.snapshot()
        XCTAssertEqual(approval?.serverRequestID, "srq-stage12-approval")
        XCTAssertEqual(approval?.requestID, "approval-stage12")
        XCTAssertEqual(approval?.sessionID, "runtime-websocket")
        XCTAssertEqual(approval?.choices, [.once, .deny])
        XCTAssertEqual(approval?.toolName, "execute_code")
        XCTAssertEqual(result.status, .success)
        XCTAssertEqual(result.answer, "WS final")
        XCTAssertEqual(deltas.snapshot(), ["WS chunk"])
    }

    func testMalformedAndUnknownApprovalRequestsFailClosedWithoutPresentation() async throws {
        let approvalCapture = PrismApprovalCapture()
        let validApprovalParams: [String: Any] = [
            "session_id": "runtime-malformed-approval",
            "request_id": "approval-malformed-1",
            "command": "printf safe",
            "description": "Review action",
            "choices": ["once", "deny"]
        ]
        let service = PrismCoreServiceClient { request in
            guard request.method == "prism.execute" else {
                XCTFail("Unexpected RPC method: \\(request.method)")
                return [:]
            }

            var malformedParams = validApprovalParams
            malformedParams["choices"] = ["approve"]
            let malformed = await request.respondToServerRequest(
                id: "srq-malformed",
                method: "approval",
                params: malformedParams
            )
            XCTAssertNil(malformed)

            let unknownMethod = await request.respondToServerRequest(
                id: "srq-unknown-method",
                method: "approval.v2",
                params: validApprovalParams
            )
            XCTAssertNil(unknownMethod)

            var wrongSessionParams = validApprovalParams
            wrongSessionParams["session_id"] = "runtime-other-session"
            let wrongSession = await request.respondToServerRequest(
                id: "srq-unknown-session",
                method: "approval",
                params: wrongSessionParams
            )
            XCTAssertNil(wrongSession)

            return ["status": "success", "final_answer": "Completed"]
        }

        let result = try await service.execute(
            "Run a guarded action",
            mode: .universal,
            storedSessionID: "stored-malformed-approval",
            runtimeSessionID: "runtime-malformed-approval",
            executionID: "execution-malformed-approval",
            onDelta: { _ in },
            onApproval: { approval in
                await approvalCapture.record(approval)
                return PrismApprovalDecision(choice: .once)
            },
            onApprovalCancelled: { _, _ in }
        )

        XCTAssertEqual(result.status, .success)
        let capturedApproval = await approvalCapture.snapshot()
        XCTAssertNil(capturedApproval)
    }

    func testTimedOutApprovalIsCancelledAndResolvesAsDeny() async throws {
        let gate = ApprovalTimeoutGate()
        let responseCapture = PrismApprovalResponseCapture()
        let cancellationCapture = PrismApprovalCancellationCapture()
        let approvalParams: [String: Any] = [
            "session_id": "runtime-timeout-approval",
            "request_id": "approval-timeout-1",
            "command": "printf timeout",
            "description": "Approval that expires",
            "choices": ["once", "deny"]
        ]
        let service = PrismCoreServiceClient { request in
            let pendingApproval = Task {
                let response = await request.respondToServerRequest(
                    id: "srq-timeout-approval",
                    method: "approval",
                    params: approvalParams
                )
                await responseCapture.record(response)
            }
            await request.cancelServerRequest(id: "srq-timeout-approval", reason: "timeout")
            await pendingApproval.value
            return ["status": "success", "final_answer": "Timed-out action denied"]
        }

        let result = try await service.execute(
            "Run a request with an expiring approval",
            mode: .universal,
            storedSessionID: "stored-timeout-approval",
            runtimeSessionID: "runtime-timeout-approval",
            executionID: "execution-timeout-approval",
            onDelta: { _ in },
            onApproval: { _ in await gate.wait() },
            onApprovalCancelled: { id, reason in
                await cancellationCapture.record(id: id, reason: reason)
                await gate.cancel()
            }
        )

        let response = await responseCapture.snapshot()
        let cancellation = await cancellationCapture.snapshot()
        XCTAssertEqual(result.answer, "Timed-out action denied")
        XCTAssertEqual(response?["choice"] as? String, "deny")
        XCTAssertEqual(cancellation.id, "srq-timeout-approval")
        XCTAssertEqual(cancellation.reason, "timeout")
    }

    func testWebSocketRPCSendsTextWithoutWaitingForPong() async throws {
        let python = URL(fileURLWithPath: "/usr/bin/python3")
        XCTAssertTrue(FileManager.default.isExecutableFile(atPath: python.path))

        let server = Process()
        let stdout = Pipe()
        let stderr = Pipe()
        server.executableURL = python
        server.arguments = ["-u", "-c", Self.noPongWebSocketServer]
        server.standardOutput = stdout
        server.standardError = stderr
        try server.run()
        defer {
            if server.isRunning {
                server.terminate()
                server.waitUntilExit()
            }
        }

        let port = try Self.readPortLine(stdout.fileHandleForReading)
        let endpoint = URL(string: "ws://127.0.0.1:\(port)/api/ws")!
        let service = PrismCoreServiceClient(endpoint: endpoint)
        let result = try await service.submit("local-only fixture", mode: .universal)

        XCTAssertEqual(result.answer, "LOCAL_WS_OK")
        XCTAssertEqual(result.status, .success)
        server.waitUntilExit()
        let serverError = String(data: stderr.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
        XCTAssertEqual(server.terminationStatus, 0, serverError)
    }

    func testSmokeReadinessRetriesButSubmitsToLiveCoreAtMostOnce() async throws {
        var readinessChecks = 0
        var submissions = 0

        let result = try await PrismSmokeRunner.executeAfterReadiness(
            readiness: {
                readinessChecks += 1
                return readinessChecks == 3
            },
            submit: {
                submissions += 1
                return PrismCoreResult(answer: "NATIVE_CORE_LIVE_OK")
            }
        )

        XCTAssertEqual(readinessChecks, 3)
        XCTAssertEqual(submissions, 1)
        XCTAssertEqual(result.answer, "NATIVE_CORE_LIVE_OK")
    }

    func testSmokeWaitUntilReadyRetriesWithoutSubmitting() async throws {
        var readinessChecks = 0

        try await PrismSmokeRunner.waitUntilReady(
            readiness: {
                readinessChecks += 1
                return readinessChecks == 3
            },
            pollIntervalNanoseconds: 0,
            maxAttempts: 3
        )

        XCTAssertEqual(readinessChecks, 3)
    }

    func testSmokeSubmissionFailureIsNeverRetried() async throws {
        var submissions = 0

        do {
            _ = try await PrismSmokeRunner.executeAfterReadiness(
                readiness: { true },
                submit: {
                    submissions += 1
                    if submissions == 1 {
                        throw SmokeSubmissionFailure.provider
                    }
                    return PrismCoreResult(answer: "SHOULD_NOT_RETRY")
                }
            )
            XCTFail("A failed live submission must fail the smoke")
        } catch SmokeSubmissionFailure.provider {
            // Expected: the first live submission error is propagated.
        }

        XCTAssertEqual(submissions, 1)
    }

    func testSmokeRuntimeHomeStaysUnderHermesRoot() {
        let hermesRoot = URL(fileURLWithPath: "/fixture/user/.hermes", isDirectory: true)
        let runtimeHome = PrismSmokeRunner.isolatedRuntimeHome(under: hermesRoot, identifier: "unit-test")

        XCTAssertEqual(runtimeHome.deletingLastPathComponent().standardizedFileURL, hermesRoot.standardizedFileURL)
        XCTAssertEqual(runtimeHome.lastPathComponent, "prism-native-smoke-unit-test")
    }

    func testSmokeServerEnvironmentUsesIsolatedHomeAndDropsUnsupportedAuthOverride() {
        let repo = URL(fileURLWithPath: "/fixture/prism", isDirectory: true)
        let home = URL(fileURLWithPath: "/fixture/user/.hermes/prism-native-smoke-unit-test", isDirectory: true)
        let environment = PrismSmokeRunner.serverEnvironment(
            parentEnvironment: ["KEEP_ME": "yes", "HERMES_OAUTH_FILE": "/unused/auth.json"],
            repo: repo,
            home: home,
            loopbackToken: "unit-test-token"
        )

        XCTAssertEqual(environment["KEEP_ME"], "yes")
        XCTAssertEqual(environment["PRISM_HOME"], home.path)
        XCTAssertEqual(environment["HERMES_HOME"], home.path)
        XCTAssertEqual(environment["PYTHONPATH"], repo.path)
        XCTAssertEqual(environment["HERMES_MODEL"], "deepseek/deepseek-v4.1-flash")
        XCTAssertNil(environment["HERMES_OAUTH_FILE"])
    }

    func testModelSelectionRoundTripsItsProviderAndModelIdentity() throws {
        let selection = PrismModelSelection(
            providerID: "openrouter",
            modelID: "vendor/model-7",
            providerName: "OpenRouter"
        )

        let encoded = try JSONEncoder().encode(selection)
        let decoded = try JSONDecoder().decode(PrismModelSelection.self, from: encoded)

        XCTAssertEqual(decoded, selection)
    }

    private static func readPortLine(_ handle: FileHandle) throws -> Int {
        var data = Data()
        while true {
            let byte = handle.readData(ofLength: 1)
            guard !byte.isEmpty else { throw NSError(domain: "LocalWebSocketFixture", code: 1) }
            if byte[0] == 10 { break }
            data.append(byte)
        }
        guard let port = Int(String(decoding: data, as: UTF8.self)) else {
            throw NSError(domain: "LocalWebSocketFixture", code: 2)
        }
        return port
    }

    private static let noPongWebSocketServer = #"""
    import base64, hashlib, json, socket, sys

    def read_exact(conn, count):
        data = b""
        while len(data) < count:
            chunk = conn.recv(count - len(data))
            if not chunk:
                raise EOFError("peer closed")
            data += chunk
        return data

    def read_frame(conn):
        first, second = read_exact(conn, 2)
        opcode = first & 0x0f
        masked = bool(second & 0x80)
        length = second & 0x7f
        if length == 126:
            length = int.from_bytes(read_exact(conn, 2), "big")
        elif length == 127:
            length = int.from_bytes(read_exact(conn, 8), "big")
        mask = read_exact(conn, 4) if masked else b""
        payload = read_exact(conn, length)
        if masked:
            payload = bytes(value ^ mask[index % 4] for index, value in enumerate(payload))
        return opcode, payload

    listener = socket.socket()
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    listener.settimeout(4)
    print(listener.getsockname()[1], flush=True)
    conn, _ = listener.accept()
    conn.settimeout(2)
    headers = b""
    while b"\r\n\r\n" not in headers:
        headers += conn.recv(4096)
    key = next(line.split(b":", 1)[1].strip() for line in headers.split(b"\r\n") if line.lower().startswith(b"sec-websocket-key:"))
    accept = base64.b64encode(hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
    conn.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n")
    try:
        while True:
            opcode, payload = read_frame(conn)
            if opcode == 9:
                # Deliberately withhold pong: RPC must not be gated on this control frame.
                continue
            if opcode != 1:
                sys.exit(10)
            request = json.loads(payload.decode("utf-8"))
            response = json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": {"final_answer": "LOCAL_WS_OK", "status": "success"}}).encode("utf-8")
            if len(response) < 126:
                frame = bytes((0x81, len(response))) + response
            else:
                frame = bytes((0x81, 126)) + len(response).to_bytes(2, "big") + response
            conn.sendall(frame)
            sys.exit(0)
    except (socket.timeout, EOFError):
        sys.exit(11)
    finally:
        conn.close()
        listener.close()
    """#

    private static let prismExecutionStreamingWebSocketServer = #"""
    import base64, hashlib, json, socket, sys

    def read_exact(conn, count):
        data = b""
        while len(data) < count:
            chunk = conn.recv(count - len(data))
            if not chunk:
                raise EOFError("peer closed")
            data += chunk
        return data

    def read_frame(conn):
        first, second = read_exact(conn, 2)
        opcode = first & 0x0f
        masked = bool(second & 0x80)
        length = second & 0x7f
        if length == 126:
            length = int.from_bytes(read_exact(conn, 2), "big")
        elif length == 127:
            length = int.from_bytes(read_exact(conn, 8), "big")
        mask = read_exact(conn, 4) if masked else b""
        payload = read_exact(conn, length)
        if masked:
            payload = bytes(value ^ mask[index % 4] for index, value in enumerate(payload))
        return opcode, payload

    def send_json(conn, value):
        payload = json.dumps(value).encode("utf-8")
        length = len(payload)
        if length < 126:
            frame = bytes((0x81, length)) + payload
        elif length < 65536:
            frame = bytes((0x81, 126)) + length.to_bytes(2, "big") + payload
        else:
            frame = bytes((0x81, 127)) + length.to_bytes(8, "big") + payload
        conn.sendall(frame)

    listener = socket.socket()
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    listener.settimeout(5)
    print(listener.getsockname()[1], flush=True)
    conn, _ = listener.accept()
    conn.settimeout(4)
    headers = b""
    while b"\r\n\r\n" not in headers:
        headers += conn.recv(4096)
    key = next(line.split(b":", 1)[1].strip() for line in headers.split(b"\r\n") if line.lower().startswith(b"sec-websocket-key:"))
    accept = base64.b64encode(hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
    conn.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n")
    try:
        request = None
        while request is None:
            opcode, payload = read_frame(conn)
            if opcode == 9:
                conn.sendall(bytes((0x8a, len(payload))) + payload)
                continue
            if opcode == 8:
                sys.exit(12)
            if opcode != 1:
                sys.exit(10)
            request = json.loads(payload.decode("utf-8"))
        if request.get("method") != "session.create":
            sys.exit(13)
        send_json(conn, {"jsonrpc": "2.0", "id": request["id"], "result": {
            "session_id": "runtime-websocket", "stored_session_id": "stored-websocket"
        }})
        request = None
        while request is None:
            opcode, payload = read_frame(conn)
            if opcode == 9:
                conn.sendall(bytes((0x8a, len(payload))) + payload)
                continue
            if opcode == 8:
                sys.exit(12)
            if opcode != 1:
                sys.exit(10)
            request = json.loads(payload.decode("utf-8"))
        if request.get("method") != "prism.execute":
            sys.exit(14)
        params = request["params"]

        def receive_json_message():
            while True:
                opcode, payload = read_frame(conn)
                if opcode == 9:
                    conn.sendall(bytes((0x8a, len(payload))) + payload)
                    continue
                if opcode == 8:
                    raise EOFError("peer closed")
                if opcode != 1:
                    raise RuntimeError("unexpected frame opcode")
                return json.loads(payload.decode("utf-8"))

        invalid_approvals = [
            ("srq-malformed-stage12", {
                "session_id": params["runtime_session_id"],
                "request_id": "approval-malformed-stage12",
                "command": "printf malformed",
                "description": "Malformed approval choices",
                "choices": ["approve"]
            }),
            ("srq-unknown-session-stage12", {
                "session_id": "runtime-not-this-execution",
                "request_id": "approval-unknown-stage12",
                "command": "printf unknown",
                "description": "Approval for another session",
                "choices": ["once", "deny"]
            })
        ]
        for server_id, invalid_params in invalid_approvals:
            send_json(conn, {"jsonrpc": "2.0", "id": server_id, "method": "approval", "params": invalid_params})
            response = receive_json_message()
            if response.get("id") != server_id:
                sys.exit(18)
            if response.get("error", {}).get("code") != -32601:
                sys.exit(19)

        send_json(conn, {"jsonrpc": "2.0", "id": "srq-stage12-approval", "method": "approval", "params": {
            "session_id": params["runtime_session_id"],
            "request_id": "approval-stage12",
            "command": "printf approval-review",
            "description": "Review this requested action",
            "choices": ["once", "deny"],
            "allow_permanent": False,
            "allow_session": False,
            "tool_name": "execute_code"
        }})
        approval_response = None
        while approval_response is None:
            opcode, payload = read_frame(conn)
            if opcode == 9:
                conn.sendall(bytes((0x8a, len(payload))) + payload)
                continue
            if opcode == 8:
                sys.exit(15)
            if opcode != 1:
                sys.exit(10)
            approval_response = json.loads(payload.decode("utf-8"))
        if approval_response.get("id") != "srq-stage12-approval":
            sys.exit(16)
        if approval_response.get("result", {}).get("choice") != "once":
            sys.exit(17)
        send_json(conn, {"jsonrpc": "2.0", "method": "event", "params": {
            "type": "prism.execution.delta", "session_id": "", "payload": {
                "execution_id": params["execution_id"],
                "runtime_session_id": params["runtime_session_id"],
                "text": "WS chunk"
            }
        }})
        send_json(conn, {"jsonrpc": "2.0", "id": request["id"], "result": {
            "status": "success", "final_answer": "WS final", "errors": [],
            "tool_calls": [], "side_effects": []
        }})
        sys.exit(0)
    except (socket.timeout, EOFError):
        sys.exit(11)
    finally:
        conn.close()
        listener.close()
    """#
}

private enum PrismApprovalFixtures {
    static let disconnectDuringApprovalServer = #"""
    import base64, hashlib, json, socket, sys

    def read_exact(conn, count):
        data = b""
        while len(data) < count:
            chunk = conn.recv(count - len(data))
            if not chunk:
                raise EOFError("peer closed")
            data += chunk
        return data

    def read_frame(conn):
        first, second = read_exact(conn, 2)
        opcode = first & 0x0f
        masked = bool(second & 0x80)
        length = second & 0x7f
        if length == 126:
            length = int.from_bytes(read_exact(conn, 2), "big")
        elif length == 127:
            length = int.from_bytes(read_exact(conn, 8), "big")
        mask = read_exact(conn, 4) if masked else b""
        payload = read_exact(conn, length)
        if masked:
            payload = bytes(value ^ mask[index % 4] for index, value in enumerate(payload))
        return opcode, payload

    def send_json(conn, value):
        payload = json.dumps(value).encode("utf-8")
        length = len(payload)
        if length < 126:
            frame = bytes((0x81, length)) + payload
        elif length < 65536:
            frame = bytes((0x81, 126)) + length.to_bytes(2, "big") + payload
        else:
            frame = bytes((0x81, 127)) + length.to_bytes(8, "big") + payload
        conn.sendall(frame)

    listener = socket.socket()
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    listener.settimeout(5)
    print(listener.getsockname()[1], flush=True)
    conn, _ = listener.accept()
    conn.settimeout(4)
    headers = b""
    while b"\r\n\r\n" not in headers:
        headers += conn.recv(4096)
    key = next(line.split(b":", 1)[1].strip() for line in headers.split(b"\r\n") if line.lower().startswith(b"sec-websocket-key:"))
    accept = base64.b64encode(hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
    conn.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n")
    try:
        request = None
        while request is None:
            opcode, payload = read_frame(conn)
            if opcode == 9:
                conn.sendall(bytes((0x8a, len(payload))) + payload)
                continue
            if opcode != 1:
                sys.exit(10)
            request = json.loads(payload.decode("utf-8"))
        if request.get("method") != "prism.execute":
            sys.exit(11)
        params = request["params"]
        send_json(conn, {"jsonrpc": "2.0", "id": "srq-disconnect-approval", "method": "approval", "params": {
            "session_id": params["runtime_session_id"],
            "request_id": "approval-disconnect-1",
            "command": "printf disconnect",
            "description": "Approval interrupted by disconnect",
            "choices": ["once", "deny"]
        }})
        conn.shutdown(socket.SHUT_RDWR)
        sys.exit(0)
    except (socket.timeout, EOFError):
        sys.exit(12)
    finally:
        conn.close()
        listener.close()
    """#

    static let sessionResumeServer = #"""
    import base64, hashlib, json, socket, sys

    def read_exact(conn, count):
        data = b""
        while len(data) < count:
            chunk = conn.recv(count - len(data))
            if not chunk:
                raise EOFError("peer closed")
            data += chunk
        return data

    def read_frame(conn):
        first, second = read_exact(conn, 2)
        opcode = first & 0x0f
        masked = bool(second & 0x80)
        length = second & 0x7f
        if length == 126:
            length = int.from_bytes(read_exact(conn, 2), "big")
        elif length == 127:
            length = int.from_bytes(read_exact(conn, 8), "big")
        mask = read_exact(conn, 4) if masked else b""
        payload = read_exact(conn, length)
        if masked:
            payload = bytes(value ^ mask[index % 4] for index, value in enumerate(payload))
        return opcode, payload

    def send_json(conn, value):
        payload = json.dumps(value).encode("utf-8")
        length = len(payload)
        if length < 126:
            frame = bytes((0x81, length)) + payload
        elif length < 65536:
            frame = bytes((0x81, 126)) + length.to_bytes(2, "big") + payload
        else:
            frame = bytes((0x81, 127)) + length.to_bytes(8, "big") + payload
        conn.sendall(frame)

    listener = socket.socket()
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    listener.settimeout(5)
    print(listener.getsockname()[1], flush=True)
    conn, _ = listener.accept()
    conn.settimeout(4)
    headers = b""
    while b"\r\n\r\n" not in headers:
        headers += conn.recv(4096)
    key = next(line.split(b":", 1)[1].strip() for line in headers.split(b"\r\n") if line.lower().startswith(b"sec-websocket-key:"))
    accept = base64.b64encode(hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
    conn.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n")
    try:
        request = None
        while request is None:
            opcode, payload = read_frame(conn)
            if opcode == 9:
                conn.sendall(bytes((0x8a, len(payload))) + payload)
                continue
            if opcode == 8:
                sys.exit(12)
            if opcode != 1:
                sys.exit(10)
            request = json.loads(payload.decode("utf-8"))
        if request.get("method") != "session.resume":
            sys.exit(13)
        if request.get("params", {}).get("session_id") != "stored-replayed":
            sys.exit(14)
        send_json(conn, {"jsonrpc": "2.0", "id": request["id"], "result": {
            "session_id": "runtime-replayed",
            "session_key": "stored-replayed",
            "open_requests": [{"id": "srq-resumed-approval", "method": "approval", "params": {
                "session_id": "runtime-replayed",
                "request_id": "approval-resume-1",
                "command": "printf resume-approval",
                "description": "Replayed after reconnect",
                "choices": ["once", "deny"],
                "allow_permanent": False,
                "allow_session": False,
                "tool_name": "execute_code"
            }}]
        }})
        response = None
        while response is None:
            opcode, payload = read_frame(conn)
            if opcode == 9:
                conn.sendall(bytes((0x8a, len(payload))) + payload)
                continue
            if opcode == 8:
                sys.exit(15)
            if opcode != 1:
                sys.exit(10)
            response = json.loads(payload.decode("utf-8"))
        if response.get("id") != "srq-resumed-approval":
            sys.exit(16)
        if response.get("result", {}).get("choice") != "deny":
            sys.exit(17)
        sys.exit(0)
    except (socket.timeout, EOFError):
        sys.exit(11)
    finally:
        conn.close()
        listener.close()
    """#
}

private actor PrismApprovalCapture {
    private var request: PrismApprovalRequest?

    func record(_ request: PrismApprovalRequest) {
        self.request = request
    }

    func snapshot() -> PrismApprovalRequest? {
        request
    }
}

private actor PrismApprovalResponseCapture {
    private var response: [String: Any]?

    func record(_ response: [String: Any]?) {
        self.response = response
    }

    func snapshot() -> [String: Any]? {
        response
    }
}

private actor ApprovalTimeoutGate {
    private var cancelled = false
    private var continuation: CheckedContinuation<PrismApprovalDecision, Never>?

    func wait() async -> PrismApprovalDecision {
        guard !cancelled else { return PrismApprovalDecision(choice: .deny) }
        return await withCheckedContinuation { continuation in
            self.continuation = continuation
        }
    }

    func cancel() {
        cancelled = true
        continuation?.resume(returning: PrismApprovalDecision(choice: .deny))
        continuation = nil
    }
}

private actor PrismApprovalCancellationCapture {
    struct Snapshot {
        let id: String
        let reason: String
    }

    private var value: Snapshot?

    func record(id: String, reason: String) {
        value = Snapshot(id: id, reason: reason)
    }

    func snapshot() -> Snapshot {
        value ?? Snapshot(id: "", reason: "")
    }
}

private actor SessionRoutingCapture {
    struct Snapshot {
        let methods: [String]
        let executeSessionID: String?
        let historySessionID: String?
    }

    private var methods: [String] = []
    private var executeSessionID: String?
    private var historySessionID: String?

    func record(method: String, sessionID: String?) {
        methods.append(method)
        if method == "prism.execute" {
            executeSessionID = sessionID
        } else if method == "session.history" {
            historySessionID = sessionID
        }
    }

    func snapshot() -> Snapshot {
        Snapshot(methods: methods, executeSessionID: executeSessionID, historySessionID: historySessionID)
    }
}

private actor ModeRouteCapture {
    private var modeID: String?

    func record(_ value: String?) {
        modeID = value
    }

    func value() -> String? {
        modeID
    }
}

private actor SessionListRetrySequence {
    private var shouldFailNext = true

    func shouldFail() -> Bool {
        defer { shouldFailNext = false }
        return shouldFailNext
    }
}

private actor NativeExecutionGate {
    private var continuation: CheckedContinuation<Void, Never>?
    private var released = false

    func wait() async {
        guard !released else { return }
        await withCheckedContinuation { continuation in
            self.continuation = continuation
        }
    }

    func release() {
        released = true
        continuation?.resume()
        continuation = nil
    }
}

private actor ExecutionIdentityCapture {
    struct Snapshot {
        let runtimeID: String
        let storedID: String?
        let executionID: String
    }

    private var identity = Snapshot(runtimeID: "", storedID: nil, executionID: "")

    func record(runtimeID: String, storedID: String?, executionID: String) {
        identity = Snapshot(runtimeID: runtimeID, storedID: storedID, executionID: executionID)
    }

    func snapshot() -> Snapshot {
        identity
    }
}

private final class PrismDeltaCapture: @unchecked Sendable {
    private let lock = NSLock()
    private var values: [String] = []

    func append(_ value: String) {
        lock.lock()
        values.append(value)
        lock.unlock()
    }

    func snapshot() -> [String] {
        lock.lock()
        defer { lock.unlock() }
        return values
    }
}

private enum SmokeSubmissionFailure: Error {
    case provider
}
