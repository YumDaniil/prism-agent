import XCTest
@testable import PrismMacOS

final class PrismDefaultChatSettingsTests: XCTestCase {
    private let deepseekChat = PrismModelSelection(
        providerID: "deepseek",
        modelID: "deepseek-chat",
        providerName: "DeepSeek"
    )
    private let deepseekReasoner = PrismModelSelection(
        providerID: "deepseek",
        modelID: "deepseek-reasoner",
        providerName: "DeepSeek"
    )

    private func makeDefaults(_ label: String) -> UserDefaults {
        let suite = "\(label)-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suite)!
        defaults.removePersistentDomain(forName: suite)
        addTeardownBlock {
            UserDefaults(suiteName: suite)?.removePersistentDomain(forName: suite)
        }
        return defaults
    }

    func testSettingsRoundTripThroughUserDefaults() {
        let defaults = makeDefaults("PrismDefaultChatSettingsRoundTrip")
        let settings = PrismDefaultChatSettings(
            modelSelection: deepseekReasoner,
            reasoningLevel: .high
        )

        settings.save(to: defaults)

        let restored = PrismDefaultChatSettings.load(from: defaults)
        XCTAssertEqual(restored, settings)
        XCTAssertEqual(restored.modelSelection, deepseekReasoner)
        XCTAssertEqual(restored.reasoningLevel, .high)
        XCTAssertFalse(restored.isEmpty)
    }

    func testModelOnlyAndLevelOnlySettingsRoundTrip() {
        let defaults = makeDefaults("PrismDefaultChatSettingsParts")

        PrismDefaultChatSettings(modelSelection: deepseekChat).save(to: defaults)
        XCTAssertEqual(
            PrismDefaultChatSettings.load(from: defaults),
            PrismDefaultChatSettings(modelSelection: deepseekChat)
        )

        PrismDefaultChatSettings(reasoningLevel: .max).save(to: defaults)
        XCTAssertEqual(
            PrismDefaultChatSettings.load(from: defaults),
            PrismDefaultChatSettings(reasoningLevel: .max)
        )
    }

    func testSavingEmptySettingsRemovesThePreference() {
        let defaults = makeDefaults("PrismDefaultChatSettingsEmpty")
        var settings = PrismDefaultChatSettings(
            modelSelection: deepseekChat,
            reasoningLevel: .low
        )
        settings.save(to: defaults)
        XCTAssertNotNil(defaults.data(forKey: PrismDefaultChatSettings.preferenceKey))

        settings.modelSelection = nil
        settings.reasoningLevel = nil
        XCTAssertTrue(settings.isEmpty)
        settings.save(to: defaults)

        XCTAssertNil(defaults.data(forKey: PrismDefaultChatSettings.preferenceKey))
        XCTAssertTrue(PrismDefaultChatSettings.load(from: defaults).isEmpty)
    }

    func testLoadReturnsEmptySettingsForMissingAndBrokenData() {
        let defaults = makeDefaults("PrismDefaultChatSettingsBroken")

        XCTAssertTrue(PrismDefaultChatSettings.load(from: defaults).isEmpty)

        defaults.set(Data("not json".utf8), forKey: PrismDefaultChatSettings.preferenceKey)
        XCTAssertTrue(PrismDefaultChatSettings.load(from: defaults).isEmpty)

        defaults.set(
            Data(#"{"reasoningLevel":"telepathy"}"#.utf8),
            forKey: PrismDefaultChatSettings.preferenceKey
        )
        XCTAssertTrue(PrismDefaultChatSettings.load(from: defaults).isEmpty)

        defaults.set("a string, not data", forKey: PrismDefaultChatSettings.preferenceKey)
        XCTAssertTrue(PrismDefaultChatSettings.load(from: defaults).isEmpty)
    }

    func testCustomPreferenceKeyIsHonored() {
        let defaults = makeDefaults("PrismDefaultChatSettingsCustomKey")
        let customKey = "prism.test.defaultChatSettings"
        PrismDefaultChatSettings(modelSelection: deepseekChat).save(to: defaults, key: customKey)

        XCTAssertNotNil(defaults.data(forKey: customKey))
        XCTAssertNil(defaults.data(forKey: PrismDefaultChatSettings.preferenceKey))
        XCTAssertEqual(
            PrismDefaultChatSettings.load(from: defaults, key: customKey).modelSelection,
            deepseekChat
        )
    }
}

/// App-level behavior: the setting seeds only chats created after the change.
@MainActor
final class PrismDefaultChatSettingsAppTests: XCTestCase {
    private let deepseekChat = PrismModelSelection(
        providerID: "deepseek",
        modelID: "deepseek-chat",
        providerName: "DeepSeek"
    )
    private let deepseekReasoner = PrismModelSelection(
        providerID: "deepseek",
        modelID: "deepseek-reasoner",
        providerName: "DeepSeek"
    )

    private func makeDefaults(_ label: String) -> UserDefaults {
        let suite = "\(label)-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suite)!
        defaults.removePersistentDomain(forName: suite)
        addTeardownBlock {
            UserDefaults(suiteName: suite)?.removePersistentDomain(forName: suite)
        }
        return defaults
    }

    /// Builds an app model whose Core stub serves a small DeepSeek catalog.
    private func makeModel(preferences: UserDefaults) async -> PrismAppModel {
        let service = PrismCoreServiceClient { request in
            guard request.method == "prism.model.catalog" else { return [:] }
            return [
                "provider": "deepseek",
                "model": "deepseek-chat",
                "providers": [
                    [
                        "slug": "deepseek",
                        "name": "DeepSeek",
                        "models": ["deepseek-chat", "deepseek-reasoner"],
                        "authenticated": true,
                        "is_current": true
                    ]
                ]
            ]
        }
        let model = PrismAppModel(service: service, preferences: preferences)
        model.newChatRepeatInterval = 0
        await model.refreshModelCatalog()
        return model
    }

    func testNewChatUsesGlobalDefaultModelEvenWhenModeHasAnother() async {
        let preferences = makeDefaults("PrismDefaultChatSettingsGlobal")
        let model = await makeModel(preferences: preferences)
        XCTAssertFalse(model.availableModelProviders.isEmpty)

        XCTAssertTrue(model.setDefaultModel(providerID: "deepseek", modelID: "deepseek-chat", for: .research))
        XCTAssertTrue(model.setDefaultChatModel(providerID: "deepseek", modelID: "deepseek-reasoner"))

        model.defaultMode = .research
        model.sendText = "draft for a research chat"
        model.addSession()

        XCTAssertEqual(model.selectedSession?.mode, .research)
        XCTAssertEqual(model.selectedSession?.modelSelection, deepseekReasoner)
    }

    func testNewChatUsesGlobalReasoningLevelOverGenerationSettings() async {
        let preferences = makeDefaults("PrismDefaultChatSettingsReasoning")
        let model = await makeModel(preferences: preferences)
        model.generationSettings.reasoningLevel = .low
        model.setDefaultChatReasoningLevel(.high)

        model.sendText = "draft"
        model.addSession()

        XCTAssertEqual(model.selectedSession?.reasoningLevel, .high)
        // The chosen level must be marked as this chat's own; otherwise the chat
        // silently falls back to the generation level and shows the old value.
        XCTAssertEqual(model.selectedSession?.hasCustomReasoningLevel, true)
        XCTAssertEqual(model.reasoningLevel, .high)
    }

    func testNewChatWithoutDefaultReasoningFollowsGenerationSettings() async {
        let preferences = makeDefaults("PrismDefaultChatSettingsReasoningFallback")
        let model = await makeModel(preferences: preferences)
        model.generationSettings.reasoningLevel = .low
        model.clearDefaultChatModel()
        model.setDefaultChatReasoningLevel(nil)

        model.sendText = "draft"
        model.addSession()

        XCTAssertEqual(model.selectedSession?.reasoningLevel, .low)
        XCTAssertEqual(model.selectedSession?.hasCustomReasoningLevel, false)
    }

    func testNewChatFallsBackToModeDefaultWhenGlobalModelIsUnset() async {
        let preferences = makeDefaults("PrismDefaultChatSettingsModeFallback")
        let model = await makeModel(preferences: preferences)
        XCTAssertTrue(model.setDefaultModel(providerID: "deepseek", modelID: "deepseek-chat", for: .research))

        model.defaultMode = .research
        model.sendText = "draft"
        model.addSession()

        XCTAssertEqual(model.selectedSession?.modelSelection, deepseekChat)
        XCTAssertEqual(model.selectedSession?.reasoningLevel, model.generationSettings.reasoningLevel)
    }

    func testNewChatFallsBackToLegacyModelWhenGlobalAndModeAreUnset() async throws {
        let preferences = makeDefaults("PrismDefaultChatSettingsLegacyFallback")
        let legacy = PrismModelSelection(
            providerID: "legacy-provider",
            modelID: "legacy-model",
            providerName: "Legacy"
        )
        preferences.set(
            try JSONEncoder().encode(legacy),
            forKey: PrismAppModel.modelSelectionPreferenceKey
        )
        let model = await makeModel(preferences: preferences)

        model.sendText = "draft"
        model.addSession()

        XCTAssertEqual(model.selectedSession?.modelSelection, legacy)
    }

    func testExistingChatKeepsItsModelAfterGlobalDefaultChanges() async throws {
        let preferences = makeDefaults("PrismDefaultChatSettingsExistingChat")
        let model = await makeModel(preferences: preferences)
        XCTAssertTrue(model.setDefaultChatModel(providerID: "deepseek", modelID: "deepseek-chat"))

        model.sendText = "first draft"
        model.addSession()
        let existing = try XCTUnwrap(model.selectedSession)
        XCTAssertEqual(existing.modelSelection, deepseekChat)

        XCTAssertTrue(model.setDefaultChatModel(providerID: "deepseek", modelID: "deepseek-reasoner"))

        let unchanged = try XCTUnwrap(model.sessions.first(where: { $0.id == existing.id }))
        XCTAssertEqual(unchanged.modelSelection, deepseekChat)

        model.sendText = "second draft"
        model.addSession()
        XCTAssertEqual(model.selectedSession?.modelSelection, deepseekReasoner)
    }

    func testDefaultChatSettingsPersistAcrossAppModels() async {
        let preferences = makeDefaults("PrismDefaultChatSettingsPersisted")
        let first = await makeModel(preferences: preferences)
        XCTAssertTrue(first.setDefaultChatModel(providerID: "deepseek", modelID: "deepseek-reasoner"))
        first.setDefaultChatReasoningLevel(.xhigh)

        let second = await makeModel(preferences: preferences)
        XCTAssertEqual(second.defaultChatSettings.modelSelection, deepseekReasoner)
        XCTAssertEqual(second.defaultChatSettings.reasoningLevel, .xhigh)
    }
}
