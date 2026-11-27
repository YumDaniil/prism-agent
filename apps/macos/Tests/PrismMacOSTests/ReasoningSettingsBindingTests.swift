import XCTest
@testable import PrismMacOS

/// Records the RPCs the native client sends while reasoning is bound to Settings.
private actor SettingsReasoningRequestLog {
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
final class ReasoningSettingsBindingTests: XCTestCase {
    private static let unavailableUsage: [String: Any] = [
        "source": "local_runtime", "scope": "session", "available": false, "model": "",
        "input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0,
        "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "api_calls": 0
    ]

    private static let modelA = PrismModelKey(providerID: "fixture-provider", modelID: "model-a")
    private static let modelB = PrismModelKey(providerID: "fixture-provider", modelID: "model-b")

    // MARK: - Settings surface

    func testGenerationSettingsOfferTheFullCoreLadder() throws {
        XCTAssertEqual(
            PrismReasoningLevel.allCases.map(\.rawValue),
            ["off", "low", "medium", "high", "xhigh", "max", "ultra"]
        )
        XCTAssertEqual(PrismGenerationSettings().reasoningLevel, .medium)

        let views = try sourceText("Views.swift")
        let models = try sourceText("Models.swift")
        XCTAssertTrue(
            views.contains("selection: $model.generationSettings.reasoningLevel"),
            "The Settings picker must write the shared reasoning level"
        )
        XCTAssertTrue(
            views.contains("ForEach(PrismReasoningLevel.allCases)"),
            "The Settings picker must offer every Core level"
        )
        XCTAssertFalse(views.contains("PrismReasoningEffort"), "The retired effort picker must be gone")
        XCTAssertFalse(models.contains("enum PrismReasoningEffort"), "The retired effort type must be gone")
    }

    func testLegacyGenerationSettingsMigrateTheOldEffort() throws {
        let high = try JSONDecoder().decode(
            PrismGenerationSettings.self,
            from: Data(#"{"reasoningEffort":"high","maxResponseTokens":4096}"#.utf8)
        )
        XCTAssertEqual(high.reasoningLevel, .high)
        XCTAssertEqual(high.maxResponseTokens, 4_096)

        let automatic = try JSONDecoder().decode(
            PrismGenerationSettings.self,
            from: Data(#"{"reasoningEffort":"auto"}"#.utf8)
        )
        XCTAssertEqual(automatic.reasoningLevel, .medium, "The old automatic default becomes medium")
    }

    // MARK: - Settings to chat

    func testChangingSettingsAppliesToTheOpenChatAndCurrentModel() async {
        let model = makeModel()
        await model.refreshModelCatalog()
        XCTAssertEqual(model.currentReasoningModelKey, Self.modelA)
        XCTAssertEqual(model.reasoningLevel, .medium)

        model.generationSettings.reasoningLevel = .xhigh

        XCTAssertEqual(model.reasoningLevel, .xhigh, "The setting is the level of the open chat right away")
        XCTAssertFalse(model.hasReasoningOverride(for: Self.modelA), "Settings must not create a manual chat override")
        XCTAssertEqual(model.selectedSession?.reasoningLevel, .xhigh, "The chat fallback follows the setting")
    }

    func testManualChatChoiceHasPriorityOverSettings() async {
        let model = makeModel()
        await model.refreshModelCatalog()
        model.selectModel(providerID: Self.modelA.providerID, modelID: Self.modelA.modelID)
        model.setReasoningLevel(.low, forModel: Self.modelA)

        model.generationSettings.reasoningLevel = .ultra

        XCTAssertEqual(model.reasoningLevel, .low, "A manually chosen chat level wins over Settings")
        XCTAssertEqual(model.selectedSession?.reasoningLevelsByModel[Self.modelA], .low)

        model.setReasoningEnabled(false, forModel: Self.modelA)
        model.generationSettings.reasoningLevel = .max
        XCTAssertEqual(model.reasoningLevel, .off, "A manual off also wins over Settings")
    }

    func testSelectedModelShowsItsSavedLevelOtherwiseTheSettingsLevel() async {
        let model = makeModel()
        await model.refreshModelCatalog()
        model.generationSettings.reasoningLevel = .high

        model.selectModel(providerID: Self.modelA.providerID, modelID: Self.modelA.modelID)
        model.setReasoningLevel(.max, forModel: Self.modelA)
        XCTAssertEqual(model.reasoningLevel, .max)

        model.selectModel(providerID: Self.modelB.providerID, modelID: Self.modelB.modelID)
        XCTAssertEqual(model.reasoningLevel, .high, "A model without its own level uses Settings")

        model.selectModel(providerID: Self.modelA.providerID, modelID: Self.modelA.modelID)
        XCTAssertEqual(model.reasoningLevel, .max, "The saved model level comes back")
    }

    func testSettingsLevelSurvivesRestartAndSeedsNewChats() async {
        let suiteName = "PrismReasoningSettingsRestart-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let log = SettingsReasoningRequestLog()

        let first = PrismAppModel(service: makeService(log: log), preferences: preferences)
        first.generationSettings.reasoningLevel = .xhigh

        let restarted = PrismAppModel(service: makeService(log: log), preferences: preferences)
        XCTAssertEqual(restarted.generationSettings.reasoningLevel, .xhigh, "The setting survives a restart")
        XCTAssertEqual(restarted.reasoningLevel, .xhigh, "The restored chat uses the saved setting")

        restarted.newChatInCurrentTab()
        XCTAssertEqual(restarted.reasoningLevel, .xhigh, "A new chat starts at the saved setting")
        XCTAssertEqual(
            restarted.selectedSession?.reasoningLevel,
            .xhigh,
            "The chat copy starts from the setting, not from a hard-coded medium"
        )
    }

    // MARK: - Wire payload

    func testRequestUsesTheSettingsLevelWhenTheChatHasNoManualChoice() async {
        let log = SettingsReasoningRequestLog()
        let model = makeModel(log: log)
        model.generationSettings.reasoningLevel = .ultra
        model.sendText = "Глубокий разбор"

        model.submit()
        await waitUntilIdle(model)

        let execution = await log.first(method: "prism.execute")
        XCTAssertEqual(execution?.params["reasoning_level"] as? String, "ultra")
        let settings = execution?.params["generation_settings"] as? [String: Any]
        XCTAssertNil(settings?["reasoning_effort"], "The retired effort must not travel with generation settings")
        XCTAssertNil(settings?["reasoning_level"], "Reasoning must not be duplicated inside generation settings")
    }

    func testManualChatLevelTravelsOnceAndNeverDuplicatesTheLegacyEffort() async {
        let log = SettingsReasoningRequestLog()
        let model = makeModel(log: log)
        await model.refreshModelCatalog()
        model.selectModel(providerID: Self.modelA.providerID, modelID: Self.modelA.modelID)
        model.setReasoningLevel(.low, forModel: Self.modelA)
        model.generationSettings.reasoningLevel = .ultra
        model.sendText = "Коротко"

        model.submit()
        await waitUntilIdle(model)

        let execution = await log.first(method: "prism.execute")
        XCTAssertEqual(execution?.params["reasoning_level"] as? String, "low", "The chat choice is authoritative")
        let settings = execution?.params["generation_settings"] as? [String: Any]
        XCTAssertNil(settings?["reasoning_effort"], "No second reasoning value may reach Core")
        XCTAssertNil(settings?["reasoning_level"], "The level lives only at the top level")
        let selection = (execution?.params["workspace"] as? [String: Any])?["model_selection"] as? [String: Any]
        XCTAssertEqual(selection?["model"] as? String, "model-a")
    }

    // MARK: - Fixtures

    private func makeModel(log: SettingsReasoningRequestLog = SettingsReasoningRequestLog()) -> PrismAppModel {
        PrismAppModel(service: makeService(log: log), preferences: makeIsolatedPrismPreferences().defaults)
    }

    private func makeService(log: SettingsReasoningRequestLog) -> PrismCoreServiceClient {
        let usage = Self.unavailableUsage
        return PrismCoreServiceClient { request in
            await log.append(request)
            switch request.method {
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
                return ["session_id": "runtime-settings", "stored_session_id": "stored-settings"]
            case "session.list":
                return ["sessions": [[String: Any]]()]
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
    }

    private func waitUntilIdle(_ model: PrismAppModel) async {
        for _ in 0..<300 where model.isSending {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
    }

    private func sourceText(_ fileName: String) throws -> String {
        try String(contentsOf: sourceDirectory().appendingPathComponent(fileName), encoding: .utf8)
    }

    private func sourceDirectory() -> URL {
        URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .appendingPathComponent("Sources/PrismMacOS", isDirectory: true)
    }
}
