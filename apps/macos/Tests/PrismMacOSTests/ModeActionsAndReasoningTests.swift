import XCTest
@testable import PrismMacOS

/// Records every RPC the native client sends so a test can assert the exact wire payload.
private actor ModeActionRequestLog {
    private var requests: [PrismRPCRequest] = []

    func append(_ request: PrismRPCRequest) {
        requests.append(request)
    }

    func all() -> [PrismRPCRequest] {
        requests
    }

    func first(method: String) -> PrismRPCRequest? {
        requests.first { $0.method == method }
    }
}

@MainActor
final class ModeActionsAndReasoningTests: XCTestCase {
    private static let universalActions: [[String: Any]] = [
        ["id": "summarize", "title": "Кратко пересказать", "hint": "Сжать текст", "instruction": "Summarize the input"],
        ["id": "explain", "title": "Объяснить", "hint": "Простыми словами", "instruction": "Explain the input"]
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

    private func makeModel(
        log: ModeActionRequestLog,
        actionsByMode: [String: [[String: Any]]]? = nil,
        catalogError: PrismCoreServiceError? = nil,
        catalogEnvelope: [String: Any]? = nil,
        serviceError: PrismCoreServiceError? = nil
    ) -> PrismAppModel {
        let catalog: [String: [[String: Any]]] = actionsByMode ?? [
            "universal": Self.universalActions,
            "coder": Self.coderActions
        ]
        let usage = Self.unavailableUsage
        let service = PrismCoreServiceClient { request in
            await log.append(request)
            switch request.method {
            case "prism.actions.catalog":
                if let serviceError { throw serviceError }
                if let catalogError { throw catalogError }
                if let catalogEnvelope { return catalogEnvelope }
                let mode = request.params["mode"] as? String ?? "universal"
                return ["mode": mode, "actions": catalog[mode] ?? []]
            case "prism.model.catalog":
                return [
                    "provider": "fixture-provider",
                    "model": "model-a",
                    "providers": [[
                        "slug": "fixture-provider",
                        "name": "Fixture provider",
                        "models": ["model-a", "model-b"],
                        "authenticated": true,
                        "is_current": true
                    ]]
                ]
            case "session.create":
                return ["session_id": "runtime-actions", "stored_session_id": "stored-actions"]
            case "prism.capabilities.list":
                return ["modes": CoreModeID.allCases.map { ["mode_id": $0.coreModeID, "capabilities": [String]()] }]
            case "prism.execute":
                return ["status": "success", "final_answer": "done"]
            case "session.history":
                return ["count": 0, "messages": []]
            case "prism.usage.snapshot":
                return usage
            default:
                throw PrismCoreServiceError.invalidResponse("unexpected test RPC: \(request.method)")
            }
        }
#if PRISM_PRIVATE_BETA
        return PrismAppModel(
            service: service,
            preferences: makeIsolatedPrismPreferences().defaults,
            distribution: PrismDistributionConfiguration(channel: "public"),
            providerCredentialStore: InMemoryPrismProviderCredentialStore()
        )
#else
        return makePlainModel(service: service)
#endif
    }

    private func makePlainModel(service: any PrismCoreService) -> PrismAppModel {
        PrismAppModel(service: service, preferences: makeIsolatedPrismPreferences().defaults)
    }

    private func waitUntilIdle(_ model: PrismAppModel) async {
        for _ in 0..<300 where model.isSending {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
    }

    // MARK: - (1) The list comes from Core

    func testModeActionsComeFromCoreForTheOpenMode() async {
        let log = ModeActionRequestLog()
        let model = makeModel(log: log)

        await model.loadModeActions(for: .universal)

        XCTAssertEqual(model.currentModeActions.map(\.id), ["summarize", "explain"])
        XCTAssertEqual(model.currentModeActions.first?.title, "Кратко пересказать")
        XCTAssertNil(model.modeActionsFailure)
        let firstRequest = await log.first(method: "prism.actions.catalog")
        XCTAssertEqual(firstRequest?.params["mode"] as? String, "universal")

        model.select(mode: .coderMini)
        await model.loadModeActions(for: .coderMini)

        XCTAssertEqual(model.currentModeActions.map(\.id), ["review"])
        let requestedModes = await log.all()
            .filter { $0.method == "prism.actions.catalog" }
            .compactMap { $0.params["mode"] as? String }
        XCTAssertEqual(requestedModes, ["universal", "coder"])
    }

    // MARK: - (2) One label at a time, cleared by the cross and by a mode switch

    func testSelectingAnotherActionReplacesThePreviousOne() async {
        let model = makeModel(log: ModeActionRequestLog())
        await model.loadModeActions(for: .universal)

        model.select(action: model.currentModeActions[0])
        XCTAssertEqual(model.selectedAction?.id, "summarize")

        model.select(action: model.currentModeActions[1])
        XCTAssertEqual(model.selectedAction?.id, "explain", "Only one action may stay attached at a time")

        model.clearSelectedAction()
        XCTAssertNil(model.selectedAction, "The cross removes the label")
    }

    func testModeSwitchResetsTheSelectedAction() async {
        let model = makeModel(log: ModeActionRequestLog())
        await model.loadModeActions(for: .universal)
        model.select(action: model.currentModeActions[0])
        XCTAssertEqual(model.selectedAction?.id, "summarize")

        model.select(mode: .coderMini)

        XCTAssertNil(model.selectedAction, "A mode switch must drop the action of the previous mode")
    }

    func testForeignActionIsNeverShown() async {
        let model = makeModel(log: ModeActionRequestLog())
        await model.loadModeActions(for: .universal)
        let universalAction = model.currentModeActions[0]

        // Selecting an action while another mode is open must be ignored.
        model.select(mode: .coderMini)
        await model.loadModeActions(for: .coderMini)
        model.select(action: universalAction)
        XCTAssertNil(model.selectedAction, "An action of another mode must not attach to the open chat")

        // And an action that is not part of the open mode's catalog is not shown either.
        model.select(mode: .universal)
        model.select(action: universalAction)
        XCTAssertEqual(model.selectedAction?.id, "summarize")
        model.select(mode: .documents)
        XCTAssertNil(model.selectedAction)
    }

    // MARK: - (3) actionId + reasoningLevel travel with the request, the text stays untouched

    func testSubmitSendsActionIDAndReasoningLevelAndClearsTheLabel() async {
        let log = ModeActionRequestLog()
        let model = makeModel(log: log)
        await model.loadModeActions(for: .universal)
        model.select(action: model.currentModeActions[0])
        model.reasoningLevel = .high
        model.sendText = "Сожми этот текст"

        model.submit()

        XCTAssertNil(model.selectedAction, "The label is one-shot and fades right after sending")
        await waitUntilIdle(model)

        let execution = await log.first(method: "prism.execute")
        XCTAssertEqual(execution?.params["action_id"] as? String, "summarize")
        XCTAssertEqual(execution?.params["reasoning_level"] as? String, "high")
        XCTAssertEqual(execution?.params["input"] as? String, "Сожми этот текст", "The user's own text must not be rewritten")
        XCTAssertFalse(
            (execution?.params["input"] as? String ?? "").contains("Summarize the input"),
            "The Core instruction must travel as action_id, not inside the message"
        )
        XCTAssertEqual(model.sendText, "", "The draft is consumed by the submission")
    }

    func testRetryKeepsTheActionThatWasSent() async {
        let log = ModeActionRequestLog()
        let usage = Self.unavailableUsage
        let actions = Self.universalActions
        let service = PrismCoreServiceClient { request in
            await log.append(request)
            switch request.method {
            case "prism.actions.catalog":
                return ["mode": "universal", "actions": actions]
            case "session.create":
                return ["session_id": "runtime-retry", "stored_session_id": "stored-retry"]
            case "prism.capabilities.list":
                return ["modes": [["mode_id": "universal", "capabilities": [String]()]]]
            case "prism.execute":
                return ["status": "failed", "final_answer": "", "errors": ["provider_error"]]
            case "session.history":
                return ["count": 0, "messages": []]
            case "prism.usage.snapshot":
                return usage
            default:
                throw PrismCoreServiceError.invalidResponse("unexpected test RPC: \(request.method)")
            }
        }
        let model = makePlainModel(service: service)
        await model.loadModeActions(for: .universal)
        model.select(action: model.currentModeActions[1])
        model.reasoningLevel = .low
        model.sendText = "Проверь"

        model.submit()
        await waitUntilIdle(model)
        XCTAssertTrue(model.canRetry)

        model.retryLastRequest()
        await waitUntilIdle(model)

        let executions = await log.all().filter { $0.method == "prism.execute" }
        XCTAssertEqual(executions.count, 2)
        XCTAssertEqual(executions.last?.params["action_id"] as? String, "explain")
        XCTAssertEqual(executions.last?.params["reasoning_level"] as? String, "low")
    }

    // MARK: - (4) Chat-scoped settings

    func testReasoningLevelAndModelAreStoredPerChat() async {
        let model = makeModel(log: ModeActionRequestLog())
        await model.refreshModelCatalog()
        let firstChatID = model.selectedSessionID
        XCTAssertEqual(model.reasoningLevel, .medium, "A new chat starts at reasoning med")

        model.reasoningLevel = .high
        model.selectModel(providerID: "fixture-provider", modelID: "model-a")
        XCTAssertEqual(model.selectedModelSelection?.modelID, "model-a")

        model.sendText = "draft before a new chat"
        model.newChatInCurrentTab()
        XCTAssertNotEqual(model.selectedSessionID, firstChatID)
        XCTAssertEqual(model.reasoningLevel, .medium, "Every new chat starts at Обычно")

        model.reasoningLevel = .low
        model.selectModel(providerID: "fixture-provider", modelID: "model-b")
        XCTAssertEqual(model.selectedModelSelection?.modelID, "model-b")

        model.selectSession(id: firstChatID)
        XCTAssertEqual(model.reasoningLevel, .high, "Returning to a chat restores its depth")
        XCTAssertEqual(model.selectedModelSelection?.modelID, "model-a", "Returning to a chat restores its model")
    }

    func testReasoningLevelIsSentForTheOpenChat() async {
        let log = ModeActionRequestLog()
        let model = makeModel(log: log)
        model.reasoningLevel = .high
        let highChatID = model.selectedSessionID

        model.sendText = "draft before a new chat"
        model.newChatInCurrentTab()
        XCTAssertEqual(model.reasoningLevel, .medium)

        model.selectSession(id: highChatID)
        model.sendText = "Глубокий разбор"
        model.submit()
        await waitUntilIdle(model)

        let execution = await log.first(method: "prism.execute")
        XCTAssertEqual(execution?.params["reasoning_level"] as? String, "high")
        XCTAssertNil(execution?.params["action_id"], "No action is attached unless one was picked")
    }

    // MARK: - (5) Unsupported Core builds explain themselves

    func testUnsupportedCatalogProducesAPlainMessage() async {
        let model = makeModel(
            log: ModeActionRequestLog(),
            serviceError: .rpc(code: PrismActionCatalogSupport.methodNotFoundCode, message: "Method not found")
        )

        await model.loadModeActions(for: .universal)

        XCTAssertEqual(model.modeActionsFailure, .unsupported)
        XCTAssertTrue(model.currentModeActions.isEmpty)
        XCTAssertEqual(
            PrismCompactAttachmentMenuContract.failureTitle(.unsupported, for: .russian),
            "Действия режима недоступны: эта версия Prism Core их не поддерживает."
        )
        XCTAssertEqual(
            PrismCompactAttachmentMenuContract.failureTitle(.unsupported, for: .english),
            "Mode actions are unavailable: this Prism Core version does not support them."
        )
        XCTAssertEqual(
            PrismCompactAttachmentMenuContract.failureTitle(.unsupported, for: .chinese),
            "模式操作不可用：当前 Prism Core 版本不支持。"
        )
    }

    func testUnsupportedStatusEnvelopeIsAlsoReported() async {
        let model = makeModel(
            log: ModeActionRequestLog(),
            catalogEnvelope: ["mode": "universal", "status": "unsupported", "message": "actions are not available"]
        )

        await model.loadModeActions(for: .universal)

        XCTAssertEqual(model.modeActionsFailure, .unsupported)
    }

    func testTransportFailureIsReportedAsUnavailableAndCanBeRetried() async {
        let log = ModeActionRequestLog()
        let model = makeModel(
            log: log,
            serviceError: .transport("Core is not connected")
        )

        await model.loadModeActions(for: .universal)
        XCTAssertEqual(model.modeActionsFailure, .unavailable)

        await model.loadModeActions(for: .universal, force: true)
        let requests = await log.all().filter { $0.method == "prism.actions.catalog" }
        XCTAssertEqual(requests.count, 2, "An unavailable catalog is retried instead of being cached as unsupported")
    }

    func testCatalogDecodingKeepsCoreCopyAndSkipsRowsWithoutID() async throws {
        let service = PrismCoreServiceClient { request in
            XCTAssertEqual(request.method, "prism.actions.catalog")
            return [
                "mode": "research",
                "actions": [
                    ["id": "compare", "title": "Сравнить источники", "hint": "Две точки зрения", "instruction": "Compare the sources"],
                    ["title": "Без идентификатора"],
                    ["id": "", "title": "Пустой идентификатор"]
                ]
            ]
        }

        let actions = try await service.modeActions(mode: .research)

        XCTAssertEqual(actions.map(\.id), ["compare"])
        XCTAssertEqual(actions[0].hint, "Две точки зрения")
        XCTAssertEqual(actions[0].instruction, "Compare the sources")
    }

    // MARK: - (6) Reasoning switch, level popover, and Core clamping

    func testReasoningLevelsAreTheFullCoreLadder() {
        XCTAssertEqual(
            PrismReasoningLevel.allCases.map(\.rawValue),
            ["off", "low", "medium", "high", "xhigh", "max", "ultra"]
        )
        XCTAssertEqual(
            PrismReasoningLevel.choices.map(\.shortTitle),
            ["low", "med", "high", "xhigh", "max", "ultra"]
        )
        XCTAssertEqual(PrismReasoningLevel.choices.map(\.rawValue), ["low", "medium", "high", "xhigh", "max", "ultra"])
        XCTAssertFalse(PrismReasoningLevel.choices.contains(.off), "The switch, not the popover, turns reasoning off")
    }

    func testReasoningSwitchStartsOnAtMediumAndTurnsOffAndBackOn() {
        let model = makeModel(log: ModeActionRequestLog())
        XCTAssertTrue(model.isReasoningEnabled, "A new chat starts with reasoning on")
        XCTAssertEqual(model.reasoningLevel, .medium)

        model.reasoningLevel = .high
        model.setReasoningEnabled(false)
        XCTAssertFalse(model.isReasoningEnabled)
        XCTAssertEqual(model.reasoningLevel, .off)
        XCTAssertEqual(model.reasoningState.effectiveLevel, .off, "The disabled switch always means off")

        model.setReasoningEnabled(true)
        XCTAssertTrue(model.isReasoningEnabled)
        XCTAssertEqual(model.reasoningLevel, .medium, "Turning the switch back on starts at med")

        model.reasoningLevel = .xhigh
        model.setReasoningEnabled(true)
        XCTAssertEqual(model.reasoningLevel, .xhigh, "Enabling an already-on switch keeps the chosen level")
    }

    func testUltraIsShownAsMaxWhenTheModelStopsAtMax() {
        let state = PrismReasoningState(level: .ultra, ceiling: .max)

        XCTAssertTrue(state.isOn)
        XCTAssertEqual(state.effectiveLevel, .max, "The button shows the level Core actually applies")
        XCTAssertEqual(state.replacedLevel, .ultra, "The UI marks that ultra was replaced")
        XCTAssertEqual(
            PrismReasoningLevel.ultra.resolved(against: [.low, .medium, .high, .xhigh, .max]),
            .max
        )
    }

    func testUnsupportedLevelsFallToTheNearestLevelBelow() {
        XCTAssertEqual(PrismReasoningLevel.max.resolved(against: [.low, .medium, .high]), .high)
        XCTAssertEqual(PrismReasoningLevel.xhigh.resolved(against: [.low, .medium]), .medium)
        XCTAssertEqual(PrismReasoningLevel.medium.resolved(against: [.low, .medium]), .medium)
        XCTAssertEqual(PrismReasoningLevel.low.resolved(against: [.low, .medium]), .low)
        XCTAssertNil(PrismReasoningState(level: .high, ceiling: .high).replacedLevel)
    }

    func testReasoningSwitchAndLevelAreRestoredPerChat() {
        let model = makeModel(log: ModeActionRequestLog())
        let firstChatID = model.selectedSessionID

        model.setReasoningEnabled(false)
        XCTAssertEqual(model.reasoningLevel, .off)

        model.sendText = "draft before a new chat"
        model.newChatInCurrentTab()
        XCTAssertTrue(model.isReasoningEnabled, "Every new chat starts with reasoning on")
        XCTAssertEqual(model.reasoningLevel, .medium)

        model.reasoningLevel = .xhigh
        model.selectSession(id: firstChatID)
        XCTAssertFalse(model.isReasoningEnabled, "Returning to a chat restores the switch")
        XCTAssertEqual(model.reasoningLevel, .off, "Returning to a chat restores the level")
    }

    func testReasoningOffIsSentAsOff() async {
        let log = ModeActionRequestLog()
        let model = makeModel(log: log)
        model.setReasoningEnabled(false)
        model.sendText = "Без размышления"

        model.submit()
        await waitUntilIdle(model)

        let execution = await log.first(method: "prism.execute")
        XCTAssertEqual(execution?.params["reasoning_level"] as? String, "off")
    }

    func testCoreClampToMaxIsShownAsMaxWithAReplacementNote() async {
        let log = ModeActionRequestLog()
        let usage = Self.unavailableUsage
        let service = PrismCoreServiceClient { request in
            await log.append(request)
            switch request.method {
            case "session.create":
                return ["session_id": "runtime-ultra", "stored_session_id": "stored-ultra"]
            case "prism.capabilities.list":
                return ["modes": [["mode_id": "universal", "capabilities": [String]()]]]
            case "prism.execute":
                return [
                    "status": "success",
                    "final_answer": "done",
                    "applied_reasoning_level": "max",
                    "downgraded": true
                ]
            case "session.history":
                return ["count": 0, "messages": []]
            case "prism.usage.snapshot":
                return usage
            default:
                throw PrismCoreServiceError.invalidResponse("unexpected test RPC: \(request.method)")
            }
        }
        let model = makePlainModel(service: service)
        model.reasoningLevel = .ultra
        model.sendText = "Максимально глубоко"

        model.submit()
        await waitUntilIdle(model)

        let execution = await log.first(method: "prism.execute")
        XCTAssertEqual(execution?.params["reasoning_level"] as? String, "ultra", "The chat keeps the user's choice")

        XCTAssertEqual(model.appliedReasoningLevel, .max)
        XCTAssertTrue(model.reasoningDowngraded)
        XCTAssertEqual(model.reasoningState.effectiveLevel, .max, "The button shows the applied level")
        XCTAssertEqual(model.reasoningState.replacedLevel, .ultra, "The UI notes that max replaced ultra")

        // The learned ceiling survives a later ultra choice without another round trip.
        model.reasoningLevel = .high
        model.reasoningLevel = .ultra
        XCTAssertEqual(model.reasoningState.effectiveLevel, .max)
        XCTAssertEqual(model.reasoningState.replacedLevel, .ultra)
    }
}
