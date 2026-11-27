import XCTest
@testable import PrismMacOS

final class ModelCatalogTests: XCTestCase {
#if PRISM_PRIVATE_BETA
    @MainActor
    func testPrivateBetaCatalogShowsOnlyConfiguredDirectProviderAndHidesUnregisteredRoutes() async {
        let suiteName = "PrismPrivateBetaProviderAllowlist-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        preferences.set("opencode-go", forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey)
        let credentials = MemoryPrismProviderCredentialStore()
        credentials.values["opencode-go"] = "synthetic-opencode-go-key"
        let providerIDs = ["opencode-go", "opencode-zen", "minimax", "deepseek", "ollama-cloud"]
        let service = PrismCoreServiceClient { _ in
            [
                "provider": "openai-codex",
                "model": "gpt-6-luna",
                "providers": [
                    ["slug": "openai-codex", "name": "OpenAI Codex", "models": ["gpt-6-luna"], "authenticated": true, "is_current": true],
                    ["slug": "opencode-go", "name": "OpenCode Go", "models": ["fixture-go-model"], "authenticated": true, "is_current": false],
                    ["slug": "custom:unlisted-provider", "name": "Unregistered alias fixture", "models": ["gpt-6-luna"], "authenticated": true, "is_current": false],
                    ["slug": "custom:alpha-ai", "name": "Alpha AI", "models": ["fixture-alpha-model"], "authenticated": true, "is_current": false]
                ]
            ]
        }
        let model = PrismAppModel(
            service: service,
            preferences: preferences,
            distribution: PrismDistributionConfiguration(
                channel: "private-beta",
                enabledPrivateBetaProviderIDs: providerIDs
            ),
            providerCredentialStore: credentials
        )

        await model.refreshModelCatalog()

        XCTAssertEqual(model.availableModelProviders.map(\.id), ["opencode-go"])
        XCTAssertEqual(model.availableModelProviders.map(\.name), ["OpenCode Go"])
        XCTAssertEqual(model.availableModelProviders.map(\.models), [["fixture-go-model"]])
        XCTAssertEqual(model.modelProvidersForManagement.map(\.id), ["opencode-go"])
        XCTAssertEqual(model.modelProvidersForManagement.map(\.models), [["fixture-go-model"]])
        model.selectModel(providerID: "openai-codex", modelID: "gpt-6-luna")
        XCTAssertNil(model.selectedModelSelection)
        model.selectModel(providerID: "custom:unlisted-provider", modelID: "gpt-6-luna")
        XCTAssertNil(model.selectedModelSelection)
    }
#endif

    func testModelOptionsReturnsOnlyConfiguredProvidersAndCurrentRoute() async throws {
        let requestCapture = ModelCatalogRequestCapture()
        let service = PrismCoreServiceClient { request in
            await requestCapture.set(request)
            return [
                "provider": "openai-codex",
                "model": "gpt-6-luna",
                "providers": [
                    ["slug": "openai-codex", "name": "OpenAI Codex", "models": ["gpt-6-luna"], "authenticated": true, "is_current": true],
                    ["slug": "anthropic", "name": "Anthropic", "models": ["fixture-anthropic-model"], "authenticated": true, "is_current": false],
                    ["slug": "openrouter", "name": "OpenRouter", "models": ["unconfigured-model"], "authenticated": false, "is_current": false]
                ]
            ]
        }

        let catalog = try await service.modelOptions(refresh: false)
        let request = await requestCapture.get()

        XCTAssertEqual(request?.method, "prism.model.catalog")
        XCTAssertEqual(request?.params["explicit_only"] as? Bool, true)
        XCTAssertEqual(request?.params["include_unconfigured"] as? Bool, false)
        XCTAssertEqual(catalog.currentProvider, "openai-codex")
        XCTAssertEqual(catalog.currentModel, "gpt-6-luna")
        XCTAssertEqual(catalog.providers.map(\.id), ["openai-codex", "anthropic"])
        XCTAssertEqual(catalog.providers.first?.models, ["gpt-6-luna"])
    }

    @MainActor
    func testConcurrentCatalogRefreshesShareOneUpdate() async {
        let gate = ModelCatalogRefreshGate()
        let requestLog = ModelCatalogRPCRequestLog()
        let service = PrismCoreServiceClient { request in
            await requestLog.append(request)
            XCTAssertEqual(request.method, "prism.model.catalog")
            await gate.waitUntilReleased()
            return [
                "provider": "fixture-provider",
                "model": "fixture-model",
                "providers": [[
                    "slug": "fixture-provider",
                    "name": "Fixture Provider",
                    "models": ["fixture-model"],
                    "authenticated": true,
                    "is_current": true
                ]]
            ]
        }
        let model = makeIsolatedPrismAppModel(service: service)

        let firstRefresh = Task { @MainActor in
            await model.refreshModelCatalog(refresh: true)
        }
        await gate.waitUntilEntered()

        let secondStarted = expectation(description: "second catalog refresh starts while first is in flight")
        let secondRefresh = Task { @MainActor in
            secondStarted.fulfill()
            return await model.refreshModelCatalog(refresh: true)
        }
        await fulfillment(of: [secondStarted], timeout: 1)
        await gate.release()

        let firstSucceeded = await firstRefresh.value
        let secondSucceeded = await secondRefresh.value
        let requests = await requestLog.all().filter { $0.method == "prism.model.catalog" }

        XCTAssertTrue(firstSucceeded)
        XCTAssertTrue(secondSucceeded)
        XCTAssertEqual(requests.count, 1)
        XCTAssertEqual(requests.first?.params["refresh"] as? Bool, true)
        XCTAssertEqual(model.modelCatalog.currentProvider, "fixture-provider")
        XCTAssertEqual(model.modelCatalog.providers.map(\.id), ["fixture-provider"])
    }

    @MainActor
    func testModelVisibilityIsProviderScopedAndKeepsTheFullManagementCatalog() async {
        let suiteName = "PrismModelVisibility-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let service = PrismCoreServiceClient { request in
            XCTAssertEqual(request.method, "prism.model.catalog")
            return [
                "provider": "subscription-route",
                "model": "fixture-model-a",
                "providers": [
                    ["slug": "subscription-route", "name": "Subscription provider", "models": ["fixture-model-a", "fixture-model-b"], "authenticated": true, "is_current": true],
                    ["slug": "other-provider", "name": "Other provider", "models": ["fixture-model-a"], "authenticated": true, "is_current": false]
                ]
            ]
        }
        let model = makeCatalogTestModel(service: service, preferences: preferences)
        await model.refreshModelCatalog()

        XCTAssertEqual(model.availableModelProviders.first(where: { $0.id == "subscription-route" })?.models, ["fixture-model-a", "fixture-model-b"])
        model.selectModel(providerID: "subscription-route", modelID: "fixture-model-b")
        XCTAssertEqual(model.selectedModelSelection?.modelID, "fixture-model-b")
        model.setModelVisible(false, providerID: "subscription-route", modelID: "fixture-model-b")

        XCTAssertNil(model.selectedModelSelection)
        XCTAssertEqual(model.availableModelProviders.first(where: { $0.id == "subscription-route" })?.models, ["fixture-model-a"])
        XCTAssertEqual(model.availableModelProviders.first(where: { $0.id == "other-provider" })?.models, ["fixture-model-a"])
        XCTAssertEqual(model.modelProvidersForManagement.first(where: { $0.id == "subscription-route" })?.models, ["fixture-model-a", "fixture-model-b"])
        XCTAssertFalse(model.isModelVisible(providerID: "subscription-route", modelID: "fixture-model-b"))
        XCTAssertTrue(model.isModelVisible(providerID: "other-provider", modelID: "fixture-model-a"))

        let restoredModel = makeCatalogTestModel(service: service, preferences: preferences)
        await restoredModel.refreshModelCatalog()
        XCTAssertEqual(restoredModel.availableModelProviders.first(where: { $0.id == "subscription-route" })?.models, ["fixture-model-a"])
        XCTAssertEqual(restoredModel.modelProvidersForManagement.first(where: { $0.id == "subscription-route" })?.models, ["fixture-model-a", "fixture-model-b"])
        restoredModel.setModelVisible(false, providerID: "subscription-route", modelID: "fixture-model-a")
        XCTAssertNil(restoredModel.availableModelProviders.first(where: { $0.id == "subscription-route" }))
        XCTAssertEqual(restoredModel.modelProvidersForManagement.first(where: { $0.id == "subscription-route" })?.models, ["fixture-model-a", "fixture-model-b"])
    }

    @MainActor
    private func makeCatalogTestModel(
        service: any PrismCoreService,
        preferences: UserDefaults
    ) -> PrismAppModel {
#if PRISM_PRIVATE_BETA
        return PrismAppModel(
            service: service,
            preferences: preferences,
            distribution: PrismDistributionConfiguration(channel: "public"),
            providerCredentialStore: MemoryPrismProviderCredentialStore()
        )
#else
        return PrismAppModel(service: service, preferences: preferences)
#endif
    }

    func testExecuteCarriesModelSelectionInRequestScopedWorkspaceContext() async throws {
        let requestCapture = ModelCatalogRequestCapture()
        let service = PrismCoreServiceClient { request in
            await requestCapture.set(request)
            return ["status": "success", "final_answer": "selected route used"]
        }

        _ = try await service.execute(
            "hello",
            mode: .universal,
            storedSessionID: "stored-session",
            runtimeSessionID: "runtime-session",
            executionID: "execution-1",
            capabilities: ["file_read"],
            workspaceRoot: "/",
            modelSelection: PrismModelSelection(
                providerID: "openrouter",
                modelID: "vendor/model-7",
                providerName: "OpenRouter"
            ),
            onDelta: { _ in },
            onApproval: { _ in PrismApprovalDecision(choice: .deny) },
            onApprovalCancelled: { _, _ in }
        )

        let request = await requestCapture.get()
        let workspace = request?.params["workspace"] as? [String: Any]
        XCTAssertEqual(workspace?["workspace_root"] as? String, "/")
        XCTAssertEqual(
            workspace?["model_selection"] as? [String: String],
            ["provider": "openrouter", "model": "vendor/model-7"]
        )
        XCTAssertNil(request?.params["model_selection"])
    }

#if PRISM_PRIVATE_BETA
    @MainActor
    func testUnregisteredCustomRouteCannotBeSelectedInPrivateBetaCatalog() async {
        let requestLog = ModelCatalogRPCRequestLog()
        let service = PrismCoreServiceClient { request in
            await requestLog.append(request)
            switch request.method {
            case "prism.model.catalog":
                return [
                    "provider": "openai-codex",
                    "model": "gpt-6-luna",
                    "providers": [[
                        "slug": "openai-codex", "name": "OpenAI Codex",
                        "models": ["gpt-6-luna", "fixture-other-model"],
                        "authenticated": true, "is_current": true
                    ]]
                ]
            case "session.create":
                return ["session_id": "runtime-unlisted-alias", "stored_session_id": "stored-unlisted-alias"]
            case "prism.capabilities.list":
                return ["modes": [["mode_id": "universal", "capabilities": []]]]
            case "prism.execute":
                return ["status": "success", "final_answer": "Hermes route received"]
            case "prism.usage.snapshot":
                return [
                    "source": "local_runtime", "scope": "session", "available": true,
                    "model": "gpt-6-luna", "input_tokens": 1, "output_tokens": 2,
                    "reasoning_tokens": 0, "prompt_tokens": 1, "completion_tokens": 2,
                    "total_tokens": 3, "api_calls": 1
                ]
            case "session.history":
                return ["count": 0, "messages": []]
            default:
                XCTFail("Unexpected RPC method: \\(request.method)")
                return [:]
            }
        }
        let suiteName = "PrismUnregisteredAliasSubmission-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let distribution = PrismDistributionConfiguration(
            channel: "private-beta",
            enabledPrivateBetaProviderIDs: ["unlisted-provider"]
        )
        let model = PrismAppModel(
            service: service,
            preferences: preferences,
            distribution: distribution,
            providerCredentialStore: MemoryPrismProviderCredentialStore()
        )

        await model.refreshModelCatalog()
        XCTAssertTrue(model.availableModelProviders.isEmpty)
        XCTAssertTrue(model.modelProvidersForManagement.isEmpty)
        model.selectModel(providerID: "openai-codex", modelID: "gpt-6-luna")
        XCTAssertNil(model.selectedModelSelection)

        let requests = await requestLog.all()
        XCTAssertFalse(requests.contains { $0.method == "prism.execute" })
    }
    #endif

    @MainActor
    func testSubmissionRefreshesAndRejectsAProviderThatIsNoLongerAuthenticated() async {
        let requestLog = ModelCatalogRPCRequestLog()
        #if PRISM_PRIVATE_BETA
        let providerID = "opencode-go"
        let modelID = "fixture-go-model"
        let providerName = "OpenCode Go"
        #else
        let providerID = "openai-codex"
        let modelID = "gpt-6-luna"
        let providerName = "OpenAI Codex"
        #endif
        let service = PrismCoreServiceClient { request in
            await requestLog.append(request)
            switch request.method {
            case "prism.model.catalog":
                let catalogRequests = await requestLog.all().filter { $0.method == "prism.model.catalog" }
                return [
                    "provider": providerID,
                    "model": modelID,
                    "providers": [[
                        "slug": providerID,
                        "name": providerName,
                        "models": [modelID],
                        "authenticated": catalogRequests.count == 1,
                        "is_current": true
                    ]]
                ]
            case "session.create":
                return ["session_id": "runtime-stale-catalog", "stored_session_id": "stored-stale-catalog"]
            case "prism.capabilities.list":
                return ["modes": [["mode_id": "universal", "capabilities": []]]]
            case "prism.execute":
                return ["status": "success", "final_answer": "must not execute"]
            case "prism.usage.snapshot":
                return [
                    "source": "local_runtime", "scope": "session", "available": false, "model": "",
                    "input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0,
                    "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "api_calls": 0
                ]
            case "session.history":
                return ["count": 0, "messages": []]
            default:
                XCTFail("Unexpected RPC method: \\(request.method)")
                return [:]
            }
        }
        let suiteName = "PrismRevalidatesModelRoute-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        #if PRISM_PRIVATE_BETA
        preferences.set(providerID, forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey)
        let credentials = MemoryPrismProviderCredentialStore()
        credentials.values[providerID] = "synthetic-opencode-go-test-key"
        let model = PrismAppModel(
            service: service,
            preferences: preferences,
            distribution: PrismDistributionConfiguration(
                channel: "private-beta",
                enabledPrivateBetaProviderIDs: [providerID]
            ),
            providerCredentialStore: credentials
        )
        #else
        let model = PrismAppModel(service: service, preferences: preferences)
        #endif

        await model.refreshModelCatalog()
        model.selectModel(providerID: providerID, modelID: modelID)
        XCTAssertEqual(model.selectedModelSelection?.modelID, modelID)
        model.sendText = "hello"
        model.submit()
        for _ in 0..<200 where model.isSending {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }

        let requests = await requestLog.all()
        XCTAssertEqual(requests.filter { $0.method == "prism.model.catalog" }.count, 2)
        XCTAssertFalse(requests.contains { $0.method == "prism.execute" })
        XCTAssertNil(model.selectedModelSelection)
        XCTAssertEqual(model.sendText, "hello", "A blocked stale route must preserve the unsent draft")
        XCTAssertNotNil(model.errorText)
        XCTAssertEqual(model.resultStatus, .failed)
    }

    #if PRISM_PRIVATE_BETA
    @MainActor
    func testPrivateBetaCatalogHidesLegacyCodexRouteEvenWhenAuthenticated() async {
        let suiteName = "PrismPrivateBetaCatalog-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let credentials = MemoryPrismProviderCredentialStore()
        var codexAuthenticated = true
        let service = PrismCoreServiceClient { _ in
            [
                "provider": "openai-codex",
                "model": "gpt-6-luna",
                "providers": [
                    ["slug": "openai-codex", "name": "OpenAI Codex", "models": ["gpt-6-luna", "another-model"], "authenticated": codexAuthenticated, "is_current": true],
                    ["slug": "custom:unlisted-provider", "name": "Unregistered Codex API", "models": ["gpt-6-luna"], "authenticated": true, "is_current": false],
                    ["slug": "custom:alpha-ai", "name": "Alpha AI", "models": ["alpha-live-model"], "authenticated": true, "is_current": false]
                ]
            ]
        }
        let distribution = PrismDistributionConfiguration(
            channel: "private-beta",
            enabledPrivateBetaProviderIDs: ["unlisted-provider"]
        )
        let model = PrismAppModel(
            service: service,
            preferences: preferences,
            distribution: distribution,
            providerCredentialStore: credentials
        )

        await model.refreshModelCatalog()

        XCTAssertTrue(model.availableModelProviders.isEmpty)
        XCTAssertNil(model.selectedModelSelection)
        model.selectModel(providerID: "openai-codex", modelID: "gpt-6-luna")
        XCTAssertNil(model.selectedModelSelection)

        codexAuthenticated = false
        await model.refreshModelCatalog(refresh: true)
        XCTAssertTrue(model.availableModelProviders.isEmpty)
        XCTAssertTrue(model.modelProvidersForManagement.isEmpty)
        XCTAssertNil(model.selectedModelSelection)
    }
    #endif

    @MainActor
    func testGenerationSettingsPersistAndAreSentWithExecution() async {
        let suiteName = "PrismGenerationSettings-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let requestLog = ModelCatalogRPCRequestLog()
        let service = PrismCoreServiceClient { request in
            await requestLog.append(request)
            switch request.method {
            case "session.create":
                return ["session_id": "runtime-generation", "stored_session_id": "stored-generation"]
            case "prism.capabilities.list":
                return ["modes": [["mode_id": "universal", "capabilities": []]]]
            case "prism.execute":
                return ["status": "success", "final_answer": "complete"]
            case "session.history":
                return ["count": 0, "messages": []]
            case "prism.usage.snapshot":
                return [
                    "available": true, "model": "fixture-model",
                    "input_tokens": 1, "output_tokens": 1, "reasoning_tokens": 0,
                    "prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2, "api_calls": 1
                ]
            default:
                XCTFail("Unexpected RPC method: \\(request.method)")
                return [:]
            }
        }
        let model = PrismAppModel(service: service, preferences: preferences)
        let expected = PrismGenerationSettings(reasoningLevel: .low, maxResponseTokens: 4_096, maxToolSteps: 22)
        model.generationSettings = expected
        model.sendText = "hello"
        model.submit()
        for _ in 0..<300 where model.isSending {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }

        let execution = await requestLog.all().first { $0.method == "prism.execute" }
        let settings = execution?.params["generation_settings"] as? [String: Any]
        XCTAssertNil(settings?["reasoning_effort"], "Reasoning must not be duplicated inside generation settings")
        XCTAssertEqual(execution?.params["reasoning_level"] as? String, "low")
        XCTAssertEqual(settings?["max_response_tokens"] as? Int, 4_096)
        XCTAssertEqual(settings?["max_tool_steps"] as? Int, 22)
        XCTAssertEqual(PrismAppModel(service: service, preferences: preferences).generationSettings, expected)
    }
}

#if PRISM_PRIVATE_BETA
private final class MemoryPrismProviderCredentialStore: PrismProviderCredentialStore {
    var values: [String: String] = [:]

    func loadAPIKey(for providerID: String) throws -> String? { values[providerID] }
    func saveAPIKey(_ apiKey: String, for providerID: String) throws { values[providerID] = apiKey }
    func deleteAPIKey(for providerID: String) throws { values.removeValue(forKey: providerID) }
}
#endif

private actor ModelCatalogRefreshGate {
    private var hasEntered = false
    private var isReleased = false
    private var entryWaiters: [CheckedContinuation<Void, Never>] = []
    private var releaseWaiters: [CheckedContinuation<Void, Never>] = []

    func waitUntilEntered() async {
        guard !hasEntered else { return }
        await withCheckedContinuation { continuation in
            entryWaiters.append(continuation)
        }
    }

    func waitUntilReleased() async {
        hasEntered = true
        let waiters = entryWaiters
        entryWaiters.removeAll()
        waiters.forEach { $0.resume() }
        guard !isReleased else { return }
        await withCheckedContinuation { continuation in
            releaseWaiters.append(continuation)
        }
    }

    func release() {
        isReleased = true
        let waiters = releaseWaiters
        releaseWaiters.removeAll()
        waiters.forEach { $0.resume() }
    }
}

private actor ModelCatalogRequestCapture {
    private var request: PrismRPCRequest?
    func set(_ request: PrismRPCRequest) { self.request = request }
    func get() -> PrismRPCRequest? { request }
}

private actor ModelCatalogRPCRequestLog {
    private var requests: [PrismRPCRequest] = []
    func append(_ request: PrismRPCRequest) { requests.append(request) }
    func all() -> [PrismRPCRequest] { requests }
}

