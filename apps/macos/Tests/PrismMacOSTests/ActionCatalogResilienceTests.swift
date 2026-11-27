import XCTest
@testable import PrismMacOS

/// Guards the action-catalog and submission failure paths added for 0.1.4.8:
/// timeouts, stale lists, action refusals, transport retries, mode persistence,
/// reconnect cache invalidation, and the capability list shared with Core.
@MainActor
final class ActionCatalogResilienceTests: XCTestCase {
    private static let universalActions: [[String: Any]] = [
        ["id": "summarize", "title": "Кратко пересказать", "hint": "Сжать текст", "instruction": "Summarize the input"],
        ["id": "explain", "title": "Объяснить", "hint": "Простыми словами", "instruction": "Explain the input"]
    ]

    private static let updatedUniversalActions: [[String: Any]] = [
        ["id": "translate", "title": "Перевести", "hint": "На другой язык", "instruction": "Translate the input"]
    ]

    private static let coderActions: [[String: Any]] = [
        ["id": "review", "title": "Проверить код", "hint": "Найти ошибки", "instruction": "Review the code"]
    ]

    private static let unavailableUsage: [String: Any] = [
        "source": "local_runtime", "scope": "session", "available": false, "model": "",
        "input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0,
        "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "api_calls": 0
    ]

    // MARK: - Fixtures

    private actor AttemptCounter {
        private var value = 0

        func next() -> Int {
            value += 1
            return value
        }

        func count() -> Int {
            value
        }
    }

    private actor ValueRecorder<Value: Sendable> {
        private var values: [Value] = []

        func append(_ value: Value) {
            values.append(value)
        }

        func all() -> [Value] {
            values
        }
    }

    private func makeModel(service: any PrismCoreService, preferences: UserDefaults) -> PrismAppModel {
#if PRISM_PRIVATE_BETA
        return PrismAppModel(
            service: service,
            preferences: preferences,
            distribution: PrismDistributionConfiguration(channel: "public"),
            providerCredentialStore: InMemoryPrismProviderCredentialStore()
        )
#else
        return PrismAppModel(service: service, preferences: preferences)
#endif
    }

    private func isolatedPreferences() -> PrismIsolatedTestPreferences {
        makeIsolatedPrismPreferences()
    }

    private func waitUntilIdle(_ model: PrismAppModel) async {
        for _ in 0..<300 where model.isSending {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
    }

    // MARK: - (1) A hung catalog request times out and can be repeated

    func testCatalogRequestHasThirtySecondBudgetAndTimesOutHungCore() async {
        XCTAssertEqual(PrismActionCatalogSupport.timeout, 30)

        let service = PrismCoreServiceClient { _ in
            try? await Task.sleep(nanoseconds: 5_000_000_000)
            return ["actions": []]
        }

        let started = Date()
        do {
            _ = try await service.modeActions(mode: .universal, timeout: 0.1)
            XCTFail("A Core that never answers must be cut off by the catalog timeout")
        } catch {
            XCTAssertTrue(error is PrismCoreTimeout)
            XCTAssertLessThan(Date().timeIntervalSince(started), 2)
        }
    }

    func testTimedOutCatalogIsReportedAndRetriedWithoutPermanentLoadingGuard() async {
        let attempts = AttemptCounter()
        let service = PrismCoreServiceClient { request in
            guard request.method == "prism.actions.catalog" else {
                throw PrismCoreServiceError.invalidResponse("unexpected: \(request.method)")
            }
            if await attempts.next() == 1 {
                throw PrismCoreTimeout(seconds: PrismActionCatalogSupport.timeout)
            }
            return ["mode": "universal", "actions": Self.universalActions]
        }
        let model = makeModel(service: service, preferences: isolatedPreferences().defaults)

        await model.loadModeActions(for: .universal)
        XCTAssertEqual(model.modeActionsFailure, .timedOut)
        XCTAssertTrue(model.currentModeActions.isEmpty)
        XCTAssertFalse(model.isLoadingModeActions, "The loading guard must be released after a timeout")

        // No force: a timeout is not cached like `unsupported`, so opening the menu retries.
        await model.loadModeActions(for: .universal)
        XCTAssertNil(model.modeActionsFailure)
        XCTAssertEqual(model.currentModeActions.map(\.id), ["summarize", "explain"])
        let requestCount = await attempts.count()
        XCTAssertEqual(requestCount, 2)
    }

    func testTimedOutFailureHasPlainCopyInEveryLanguage() {
        XCTAssertEqual(
            PrismCompactAttachmentMenuContract.failureTitle(.timedOut, for: .russian),
            "Prism Core не ответил за 30 секунд. Действия не обновились."
        )
        XCTAssertEqual(
            PrismCompactAttachmentMenuContract.failureTitle(.timedOut, for: .english),
            "Prism Core did not answer within 30 seconds. Actions were not refreshed."
        )
        XCTAssertEqual(
            PrismCompactAttachmentMenuContract.failureTitle(.timedOut, for: .chinese),
            "Prism Core 在 30 秒内未响应，操作未刷新。"
        )
        XCTAssertEqual(PrismCompactAttachmentMenuContract.retryTitle(for: .russian), "Повторить")
        XCTAssertEqual(PrismCompactAttachmentMenuContract.retryTitle(for: .chinese), "重试")

        var retryCount = 0
        let menu = PrismCompactAttachmentMenu(
            failure: .timedOut,
            onRetryActions: { retryCount += 1 }
        ) { _ in }
        menu.forwardRetry()
        XCTAssertEqual(retryCount, 1, "The timeout failure must offer a repeat action")
    }

    func testUnsupportedRefusalDoesNotBlockAForcedRetry() async {
        let attempts = AttemptCounter()
        let service = PrismCoreServiceClient { request in
            guard request.method == "prism.actions.catalog" else {
                throw PrismCoreServiceError.invalidResponse("unexpected: \(request.method)")
            }
            if await attempts.next() == 1 {
                throw PrismCoreServiceError.rpc(
                    code: PrismActionCatalogSupport.methodNotFoundCode,
                    message: "Method not found"
                )
            }
            return ["mode": "universal", "actions": Self.universalActions]
        }
        let model = makeModel(service: service, preferences: isolatedPreferences().defaults)

        await model.loadModeActions(for: .universal)
        XCTAssertEqual(model.modeActionsFailure, .unsupported)

        await model.loadModeActions(for: .universal, force: true)

        XCTAssertNil(model.modeActionsFailure, "The retry button must bypass the unsupported cache")
        XCTAssertEqual(model.currentModeActions.map(\.id), ["summarize", "explain"])
    }

    // MARK: - (2) A failed refresh keeps the last successful list

    func testFailedRefreshKeepsLastSuccessfulActionsAndWarns() async {
        let attempts = AttemptCounter()
        let service = PrismCoreServiceClient { request in
            guard request.method == "prism.actions.catalog" else {
                throw PrismCoreServiceError.invalidResponse("unexpected: \(request.method)")
            }
            switch await attempts.next() {
            case 1:
                return ["mode": "universal", "actions": Self.universalActions]
            case 2:
                throw PrismCoreServiceError.transport("offline")
            default:
                return ["mode": "universal", "actions": Self.updatedUniversalActions]
            }
        }
        let model = makeModel(service: service, preferences: isolatedPreferences().defaults)

        await model.loadModeActions(for: .universal)
        XCTAssertEqual(model.currentModeActions.map(\.id), ["summarize", "explain"])

        await model.loadModeActions(for: .universal, force: true)
        XCTAssertEqual(model.modeActionsFailure, .unavailable)
        XCTAssertEqual(
            model.currentModeActions.map(\.id),
            ["summarize", "explain"],
            "A failed refresh must not erase the last list Core returned"
        )
        XCTAssertEqual(
            PrismCompactAttachmentMenuContract.staleActionsTitle(for: .russian),
            "Не удалось обновить действия — показан прошлый список."
        )

        await model.retryModeActions(for: .universal)
        XCTAssertNil(model.modeActionsFailure)
        XCTAssertEqual(model.currentModeActions.map(\.id), ["translate"])
    }

    // MARK: - (3) Core action refusals become actionable Russian copy

    func testActionRefusal4034IsTranslatedAndDropsTheStaleAction() async {
        let executeAttempts = AttemptCounter()
        let executeInputs = ValueRecorder<String>()
        let executeActions = ValueRecorder<String?>()
        let service = PrismCoreServiceClient { request in
            switch request.method {
            case "prism.actions.catalog":
                return ["mode": "universal", "actions": Self.universalActions]
            case "session.create":
                return ["session_id": "runtime-refusal", "stored_session_id": "stored-refusal"]
            case "prism.capabilities.list":
                return ["modes": [["mode_id": "universal", "capabilities": [String]()]]]
            case "prism.execute":
                await executeInputs.append(request.params["input"] as? String ?? "")
                await executeActions.append(request.params["action_id"] as? String)
                if await executeAttempts.next() == 1 {
                    throw PrismCoreServiceError.rpc(
                        code: 4034,
                        message: "action 'summarize' is not available in mode 'universal'"
                    )
                }
                return ["status": "success", "final_answer": "done"]
            case "session.history":
                return ["count": 0, "messages": []]
            case "prism.usage.snapshot":
                return Self.unavailableUsage
            default:
                throw PrismCoreServiceError.invalidResponse("unexpected: \(request.method)")
            }
        }
        let model = makeModel(service: service, preferences: isolatedPreferences().defaults)
        await model.loadModeActions(for: .universal)
        model.select(action: model.currentModeActions[0])
        model.sendText = "Сожми этот текст"

        model.submit()
        await waitUntilIdle(model)

        let message = model.errorText ?? ""
        XCTAssertTrue(message.contains("Выберите действие заново"), message)
        XCTAssertFalse(message.contains("RPC 4034"), "A raw RPC code must never reach the user")
        XCTAssertEqual(model.sendText, "Сожми этот текст", "The failed message stays in the composer")
        XCTAssertTrue(model.canRetry)

        model.retryLastRequest()
        await waitUntilIdle(model)

        let inputs = await executeInputs.all()
        let actions = await executeActions.all()
        XCTAssertEqual(inputs, ["Сожми этот текст", "Сожми этот текст"])
        XCTAssertEqual(actions, ["summarize", nil], "The rejected action is not resent")
        XCTAssertEqual(model.resultStatus, .success)
    }

    func testRejectedAction4002IsTranslatedInsteadOfShowingTheRPCEnvelope() {
        let message = PrismExecutionErrorPresentation.message(
            for: PrismCoreServiceError.rpc(code: 4002, message: "actionId must be a non-empty string"),
            language: .russian
        )

        XCTAssertTrue(message.lowercased().contains("выберите действие заново"), message)
        XCTAssertFalse(message.contains("4002"), "The raw JSON-RPC code is replaced by plain copy")
        XCTAssertTrue(PrismExecutionErrorPresentation.isActionRefusal(
            PrismCoreServiceError.rpc(code: 4002, message: "unknown Prism mode: nope")
        ))
        XCTAssertFalse(PrismExecutionErrorPresentation.isActionRefusal(
            PrismCoreServiceError.rpc(code: 4002, message: "runtime_session_id does not match session_id")
        ))
        XCTAssertEqual(
            PrismExecutionErrorPresentation.message(
                for: PrismCoreServiceError.rpc(code: 4034, message: "stale action"),
                language: .chinese
            ),
            "此操作在当前模式下已不可用。请重新选择操作——列表正在更新。"
        )
    }

    // MARK: - (4) A transport failure keeps the text and offers "Send again"

    func testTransportFailureKeepsTheMessageAndSendsItAgain() async {
        let executeAttempts = AttemptCounter()
        let executeInputs = ValueRecorder<String>()
        let service = PrismCoreServiceClient { request in
            switch request.method {
            case "session.create":
                return ["session_id": "runtime-transport", "stored_session_id": "stored-transport"]
            case "prism.capabilities.list":
                return ["modes": [["mode_id": "universal", "capabilities": [String]()]]]
            case "prism.execute":
                await executeInputs.append(request.params["input"] as? String ?? "")
                if await executeAttempts.next() == 1 {
                    throw PrismCoreServiceError.transport("simulated disconnect")
                }
                return ["status": "success", "final_answer": "Сохранено"]
            case "session.history":
                return ["count": 0, "messages": []]
            case "prism.usage.snapshot":
                return Self.unavailableUsage
            default:
                throw PrismCoreServiceError.invalidResponse("unexpected: \(request.method)")
            }
        }
        let model = makeModel(service: service, preferences: isolatedPreferences().defaults)
        model.sendText = "Не потеряй меня"

        model.submit()
        await waitUntilIdle(model)

        XCTAssertEqual(model.sendText, "Не потеряй меня", "The composer text survives a transport failure")
        XCTAssertTrue(model.canRetry)
        let message = model.errorText ?? ""
        XCTAssertTrue(message.contains("Отправить ещё раз"), message)
        XCTAssertTrue(message.contains("Связь с Prism Core прервалась"), message)

        model.retryLastRequest()
        await waitUntilIdle(model)

        let inputs = await executeInputs.all()
        XCTAssertEqual(inputs, ["Не потеряй меня", "Не потеряй меня"])
        XCTAssertEqual(model.resultStatus, .success)
        XCTAssertEqual(model.answerText, "Сохранено")
    }

    // MARK: - (5) A saved chat restores its mode and therefore its actions

    func testChatModeSurvivesRelaunchAndSelectsMatchingActions() async {
        let preferences = isolatedPreferences()
        let catalogModes = ValueRecorder<String>()
        let service = PrismCoreServiceClient { request in
            switch request.method {
            case "session.list":
                return ["sessions": [[
                    "id": "stored-coder",
                    "title": "Coder chat",
                    "preview": "",
                    "started_at": 0.0,
                    "message_count": 0,
                    "source": "local"
                ]]]
            case "prism.actions.catalog":
                let mode = request.params["mode"] as? String ?? ""
                await catalogModes.append(mode)
                return ["mode": mode, "actions": mode == "coder" ? Self.coderActions : Self.universalActions]
            default:
                throw PrismCoreServiceError.invalidResponse("unexpected: \(request.method)")
            }
        }

        let firstLaunch = makeModel(service: service, preferences: preferences.defaults)
        firstLaunch.sessions[0].storedID = "stored-coder"
        firstLaunch.select(mode: .coderMini)
        XCTAssertEqual(firstLaunch.persistedMode(forStoredID: "stored-coder"), .coderMini)

        let secondLaunch = makeModel(service: service, preferences: preferences.defaults)
        await secondLaunch.refreshSessions()
        guard let restored = secondLaunch.sessions.first(where: { $0.storedID == "stored-coder" }) else {
            XCTFail("The saved chat must be hydrated")
            return
        }
        XCTAssertEqual(restored.mode, .coderMini, "The saved chat keeps the mode it had before the relaunch")

        secondLaunch.selectSession(id: restored.id)
        XCTAssertEqual(secondLaunch.selectedMode, .coderMini)
        await secondLaunch.loadModeActions(for: .coderMini)

        XCTAssertEqual(secondLaunch.currentModeActions.map(\.id), ["review"])
        let modes = await catalogModes.all()
        XCTAssertEqual(modes.last, "coder", "The restored mode requests Coder actions")
    }

    func testAStoredChatWithoutAPersistedModeFallsBackToUniversal() async {
        let preferences = isolatedPreferences()
        let service = PrismCoreServiceClient { request in
            guard request.method == "session.list" else {
                throw PrismCoreServiceError.invalidResponse("unexpected: \(request.method)")
            }
            return ["sessions": [["id": "stored-unknown", "title": "Old chat"]]]
        }
        let model = makeModel(service: service, preferences: preferences.defaults)

        await model.refreshSessions()

        XCTAssertEqual(model.sessions.first(where: { $0.storedID == "stored-unknown" })?.mode, .universal)
    }

    // MARK: - (6) A restarted Core gets a fresh unsupported verdict

    func testUnsupportedCacheIsClearedAfterCoreReconnect() async {
        let attempts = AttemptCounter()
        let service = PrismCoreServiceClient { request in
            switch request.method {
            case "prism.actions.catalog":
                if await attempts.next() == 1 {
                    throw PrismCoreServiceError.rpc(
                        code: PrismActionCatalogSupport.methodNotFoundCode,
                        message: "Method not found"
                    )
                }
                return ["mode": "universal", "actions": Self.universalActions]
            case "prism.capabilities.list":
                return ["modes": [["mode_id": "universal", "capabilities": ["file_read"]]]]
            default:
                throw PrismCoreServiceError.invalidResponse("unexpected: \(request.method)")
            }
        }
        let model = makeModel(service: service, preferences: isolatedPreferences().defaults)

        await model.loadModeActions(for: .universal)
        XCTAssertEqual(model.modeActionsFailure, .unsupported)
        XCTAssertTrue(model.currentModeActions.isEmpty)

        try? await model.connectToCore()

        XCTAssertNil(model.modeActionsFailure, "A new Core process must not inherit the old refusal")
        await model.loadModeActions(for: .universal)
        XCTAssertEqual(model.currentModeActions.map(\.id), ["summarize", "explain"])
        let requestCount = await attempts.count()
        XCTAssertEqual(requestCount, 2)
    }

    // MARK: - (7) The capability list matches Core (no terminal_readonly)

    func testTerminalReadonlyIsNotOfferedOrForwardedInAnyMode() {
        let preferences = isolatedPreferences().defaults
        let model = makeModel(service: PrismCoreServiceClient { _ in [:] }, preferences: preferences)

        for mode in CoreModeID.allCases {
            XCTAssertFalse(
                PrismToolCapabilityOption.options(for: mode).contains { $0.id == "terminal_readonly" },
                "\(mode) must not offer a capability Core removed"
            )
        }
        XCTAssertEqual(
            model.filteredToolCapabilities(
                ["file_read", "terminal_readonly", "web_search"],
                for: .universal
            ),
            ["file_read", "web_search"]
        )
    }
}
