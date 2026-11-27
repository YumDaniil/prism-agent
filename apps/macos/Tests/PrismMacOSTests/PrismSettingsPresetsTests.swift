import XCTest
@testable import PrismMacOS

final class PrismSettingsPresetsStoreTests: XCTestCase {
    private let deepseekChat = PrismModelSelection(
        providerID: "deepseek",
        modelID: "deepseek-chat",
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

    func testPresetsRoundTripThroughUserDefaults() {
        let defaults = makeDefaults("PrismSettingsPresetsRoundTrip")
        let first = PrismSettingsPreset(
            name: "Fast",
            modelSelection: deepseekChat,
            reasoningLevel: .low,
            maxToolSteps: 3,
            maxResponseTokens: 1_024,
            createdAt: Date(timeIntervalSince1970: 1_700_000_000)
        )
        let second = PrismSettingsPreset(
            name: "Deep work",
            reasoningLevel: .ultra,
            maxToolSteps: 40,
            maxResponseTokens: 16_000,
            createdAt: Date(timeIntervalSince1970: 1_710_000_000)
        )

        PrismSettingsPresetsStore.save([first, second], to: defaults)

        let restored = PrismSettingsPresetsStore.load(from: defaults)
        XCTAssertEqual(restored, [first, second])
        XCTAssertEqual(restored.map(\.name), ["Fast", "Deep work"])
    }

    func testSavingTrimsNamesAndDropsBlankOnes() {
        let defaults = makeDefaults("PrismSettingsPresetsTrim")
        let blank = PrismSettingsPreset(name: " \n\t ")
        let padded = PrismSettingsPreset(name: "  Balanced  ", reasoningLevel: .medium)

        PrismSettingsPresetsStore.save([blank, padded], to: defaults)

        let restored = PrismSettingsPresetsStore.load(from: defaults)
        XCTAssertEqual(restored.count, 1)
        XCTAssertEqual(restored.first?.name, "Balanced")
    }

    func testLoadReturnsEmptyListForMissingAndBrokenData() {
        let defaults = makeDefaults("PrismSettingsPresetsBroken")

        XCTAssertEqual(PrismSettingsPresetsStore.load(from: defaults), [])

        defaults.set(Data("not json".utf8), forKey: PrismSettingsPresetsStore.preferenceKey)
        XCTAssertEqual(PrismSettingsPresetsStore.load(from: defaults), [])

        defaults.set(Data(#"{"presets":[]}"#.utf8), forKey: PrismSettingsPresetsStore.preferenceKey)
        XCTAssertEqual(PrismSettingsPresetsStore.load(from: defaults), [])

        defaults.set("a string, not data", forKey: PrismSettingsPresetsStore.preferenceKey)
        XCTAssertEqual(PrismSettingsPresetsStore.load(from: defaults), [])
    }

    func testCustomPreferenceKeyIsHonored() {
        let defaults = makeDefaults("PrismSettingsPresetsCustomKey")
        let customKey = "prism.test.settingsPresets"
        let preset = PrismSettingsPreset(name: "Custom")

        PrismSettingsPresetsStore.save([preset], to: defaults, key: customKey)

        XCTAssertEqual(PrismSettingsPresetsStore.load(from: defaults, key: customKey), [preset])
        XCTAssertEqual(PrismSettingsPresetsStore.load(from: defaults), [])
    }
}

@MainActor
final class PrismSettingsPresetsAppTests: XCTestCase {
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

    func testSaveCurrentSettingsAsPresetCapturesDefaults() async throws {
        let preferences = makeDefaults("PrismSettingsPresetsCapture")
        let model = await makeModel(preferences: preferences)
        XCTAssertTrue(model.setDefaultChatModel(providerID: "deepseek", modelID: "deepseek-reasoner"))
        model.setDefaultChatReasoningLevel(.high)
        model.generationSettings.maxToolSteps = 12
        model.generationSettings.maxResponseTokens = 4_096

        let preset = try XCTUnwrap(model.saveCurrentSettingsAsPreset(named: "  Deep  "))

        XCTAssertEqual(preset.name, "Deep")
        XCTAssertEqual(preset.modelSelection, deepseekReasoner)
        XCTAssertEqual(preset.reasoningLevel, .high)
        XCTAssertEqual(preset.maxToolSteps, 12)
        XCTAssertEqual(preset.maxResponseTokens, 4_096)
        XCTAssertEqual(model.settingsPresets, [preset])
    }

    func testBlankPresetNameIsNotSaved() async {
        let preferences = makeDefaults("PrismSettingsPresetsBlankName")
        let model = await makeModel(preferences: preferences)

        XCTAssertNil(model.saveCurrentSettingsAsPreset(named: ""))
        XCTAssertNil(model.saveCurrentSettingsAsPreset(named: "  \n\t "))
        XCTAssertTrue(model.settingsPresets.isEmpty)
        XCTAssertNil(preferences.data(forKey: PrismSettingsPresetsStore.preferenceKey))
    }

    func testSameNameInAnotherCaseReplacesInsteadOfDuplicating() async throws {
        let preferences = makeDefaults("PrismSettingsPresetsReplace")
        let model = await makeModel(preferences: preferences)
        XCTAssertTrue(model.setDefaultChatModel(providerID: "deepseek", modelID: "deepseek-chat"))
        let first = try XCTUnwrap(model.saveCurrentSettingsAsPreset(named: "Fast"))

        XCTAssertTrue(model.setDefaultChatModel(providerID: "deepseek", modelID: "deepseek-reasoner"))
        let second = try XCTUnwrap(model.saveCurrentSettingsAsPreset(named: " fAsT "))

        XCTAssertEqual(model.settingsPresets.count, 1)
        XCTAssertEqual(second.id, first.id)
        XCTAssertEqual(second.name, "fAsT")
        XCTAssertEqual(model.settingsPresets.first?.modelSelection, deepseekReasoner)
        XCTAssertEqual(model.settingsPresets.first?.createdAt, first.createdAt)
    }

    func testApplyingPresetChangesDefaultsAndLimitsButNotExistingChat() async throws {
        let preferences = makeDefaults("PrismSettingsPresetsApply")
        let model = await makeModel(preferences: preferences)
        XCTAssertTrue(model.setDefaultChatModel(providerID: "deepseek", modelID: "deepseek-chat"))
        model.generationSettings.maxToolSteps = 5
        model.generationSettings.maxResponseTokens = 1_000

        model.sendText = "existing chat"
        model.addSession()
        let existing = try XCTUnwrap(model.selectedSession)
        XCTAssertEqual(existing.modelSelection, deepseekChat)

        // Capture a different configuration as the preset.
        XCTAssertTrue(model.setDefaultChatModel(providerID: "deepseek", modelID: "deepseek-reasoner"))
        model.setDefaultChatReasoningLevel(.high)
        model.generationSettings.maxToolSteps = 20
        model.generationSettings.maxResponseTokens = 8_000
        let preset = try XCTUnwrap(model.saveCurrentSettingsAsPreset(named: "Deep reasoning"))

        // Move the defaults away, then apply the preset.
        XCTAssertTrue(model.setDefaultChatModel(providerID: "deepseek", modelID: "deepseek-chat"))
        model.setDefaultChatReasoningLevel(.low)
        model.generationSettings.maxToolSteps = 2
        model.generationSettings.maxResponseTokens = 500

        model.applySettingsPreset(id: preset.id)

        XCTAssertEqual(model.defaultChatSettings.modelSelection, deepseekReasoner)
        XCTAssertEqual(model.defaultChatSettings.reasoningLevel, .high)
        XCTAssertEqual(model.generationSettings.maxToolSteps, 20)
        XCTAssertEqual(model.generationSettings.maxResponseTokens, 8_000)

        let unchanged = try XCTUnwrap(model.sessions.first(where: { $0.id == existing.id }))
        XCTAssertEqual(unchanged.modelSelection, deepseekChat)
        XCTAssertEqual(unchanged.reasoningLevel, existing.reasoningLevel)
        XCTAssertEqual(unchanged.hasCustomReasoningLevel, existing.hasCustomReasoningLevel)
    }

    func testApplyingPresetWithNilFieldsClearsDefaults() async throws {
        let preferences = makeDefaults("PrismSettingsPresetsNilReset")
        let model = await makeModel(preferences: preferences)
        XCTAssertTrue(model.setDefaultChatModel(providerID: "deepseek", modelID: "deepseek-reasoner"))
        model.setDefaultChatReasoningLevel(.high)
        model.generationSettings.maxToolSteps = 9
        model.generationSettings.maxResponseTokens = 2_000
        let preset = PrismSettingsPreset(name: "Reset")
        model.settingsPresets = [preset]

        model.applySettingsPreset(id: preset.id)

        XCTAssertNil(model.defaultChatSettings.modelSelection)
        XCTAssertNil(model.defaultChatSettings.reasoningLevel)
        XCTAssertNil(model.generationSettings.maxToolSteps)
        XCTAssertNil(model.generationSettings.maxResponseTokens)
        XCTAssertEqual(model.generationSettings.reasoningLevel, .medium)
    }

    func testDeletingPresetRemovesItAndPersists() async throws {
        let preferences = makeDefaults("PrismSettingsPresetsDelete")
        let model = await makeModel(preferences: preferences)
        let first = try XCTUnwrap(model.saveCurrentSettingsAsPreset(named: "Fast"))
        let second = try XCTUnwrap(model.saveCurrentSettingsAsPreset(named: "Deep"))
        XCTAssertEqual(model.settingsPresets.map(\.name), ["Fast", "Deep"])

        model.deleteSettingsPreset(id: first.id)

        XCTAssertEqual(model.settingsPresets.map(\.name), ["Deep"])
        let reloaded = await makeModel(preferences: preferences)
        XCTAssertEqual(reloaded.settingsPresets.map(\.name), ["Deep"])
        XCTAssertEqual(reloaded.settingsPresets.first?.id, second.id)
    }

    func testPresetsPersistAcrossAppModels() async throws {
        let preferences = makeDefaults("PrismSettingsPresetsPersisted")
        let first = await makeModel(preferences: preferences)
        XCTAssertTrue(first.setDefaultChatModel(providerID: "deepseek", modelID: "deepseek-reasoner"))
        first.setDefaultChatReasoningLevel(.max)
        first.generationSettings.maxToolSteps = 7
        let saved = try XCTUnwrap(first.saveCurrentSettingsAsPreset(named: "Max"))

        let second = await makeModel(preferences: preferences)

        XCTAssertEqual(second.settingsPresets, [saved])
        XCTAssertEqual(second.settingsPresets.first?.modelSelection, deepseekReasoner)
        XCTAssertEqual(second.settingsPresets.first?.reasoningLevel, .max)
        XCTAssertEqual(second.settingsPresets.first?.maxToolSteps, 7)
    }
}
