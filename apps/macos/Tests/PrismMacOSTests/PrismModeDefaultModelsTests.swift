import XCTest
@testable import PrismMacOS

final class PrismModeDefaultModelsTests: XCTestCase {
    private let universal = PrismModelSelection(
        providerID: "deepseek",
        modelID: "deepseek-chat",
        providerName: "DeepSeek"
    )
    private let research = PrismModelSelection(
        providerID: "deepseek",
        modelID: "deepseek-reasoner",
        providerName: "DeepSeek"
    )

    func testStoreKeepsOneModelPerMode() {
        var store = PrismModeDefaultModels()
        XCTAssertTrue(store.isEmpty)

        store.set(universal, for: .universal)
        store.set(research, for: .research)

        XCTAssertEqual(store.selection(for: .universal), universal)
        XCTAssertEqual(store.selection(for: .research), research)
        XCTAssertNil(store.selection(for: .coderMini))
        XCTAssertEqual(store.allSelections.count, 2)
        XCTAssertFalse(store.isEmpty)
    }

    func testStoreClearsAMode() {
        var store = PrismModeDefaultModels(selections: [.universal: universal, .research: research])
        store.set(nil, for: .universal)

        XCTAssertNil(store.selection(for: .universal))
        XCTAssertEqual(store.selection(for: .research), research)
    }

    func testStoreRoundTripsThroughUserDefaults() {
        let suiteName = "PrismModeDefaultModelsTests-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suiteName)!
        defer { defaults.removePersistentDomain(forName: suiteName) }

        var store = PrismModeDefaultModels()
        store.set(universal, for: .universal)
        store.set(research, for: .documents)
        store.save(to: defaults)

        let restored = PrismModeDefaultModels.load(from: defaults)
        XCTAssertEqual(restored, store)
        XCTAssertEqual(restored.selection(for: .documents), research)
    }

    func testUnknownModeKeysAreIgnored() throws {
        let suiteName = "PrismModeDefaultModelsTests-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suiteName)!
        defer { defaults.removePersistentDomain(forName: suiteName) }

        let raw: [String: Any] = [
            "selections": [
                "universal": [
                    "providerID": "deepseek",
                    "modelID": "deepseek-chat",
                    "providerName": "DeepSeek"
                ],
                "telepathy": [
                    "providerID": "deepseek",
                    "modelID": "deepseek-reasoner",
                    "providerName": "DeepSeek"
                ]
            ]
        ]
        defaults.set(try JSONSerialization.data(withJSONObject: raw), forKey: PrismModeDefaultModels.preferenceKey)

        let restored = PrismModeDefaultModels.load(from: defaults)
        XCTAssertEqual(restored.selection(for: .universal), universal)
        XCTAssertEqual(restored.allSelections.count, 1)
    }

    func testSavingAnEmptyStoreRemovesThePreference() {
        let suiteName = "PrismModeDefaultModelsTests-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suiteName)!
        defer { defaults.removePersistentDomain(forName: suiteName) }

        var store = PrismModeDefaultModels(selections: [.universal: universal])
        store.save(to: defaults)
        XCTAssertNotNil(defaults.data(forKey: PrismModeDefaultModels.preferenceKey))

        store.set(nil, for: .universal)
        store.save(to: defaults)
        XCTAssertNil(defaults.data(forKey: PrismModeDefaultModels.preferenceKey))
    }
}

#if PRISM_PRIVATE_BETA
@MainActor
final class PrismModeDefaultModelAppTests: XCTestCase {
    private func makePreferences() -> (UserDefaults, String) {
        let suiteName = "PrismModeDefaultModelAppTests-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        return (preferences, suiteName)
    }

    private func makeModel(preferences: UserDefaults) -> PrismAppModel {
        preferences.set("deepseek", forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey)
        // `availableModelProviders` only exposes a provider that has a saved key.
        let credentials = InMemoryPrismProviderCredentialStore()
        try? credentials.saveAPIKey("synthetic-deepseek-key", for: "deepseek")
        let service = PrismCoreServiceClient { _ in
            [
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
        return PrismAppModel(
            service: service,
            preferences: preferences,
            distribution: PrismDistributionConfiguration(
                channel: "private-beta",
                enabledPrivateBetaProviderIDs: ["deepseek"]
            ),
            providerCredentialStore: credentials
        )
    }

    func testPerModeDefaultsAreAppliedToNewChats() async {
        let (preferences, suiteName) = makePreferences()
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let model = makeModel(preferences: preferences)
        model.newChatRepeatInterval = 0
        await model.refreshModelCatalog()

        XCTAssertTrue(model.setDefaultModel(providerID: "deepseek", modelID: "deepseek-reasoner", for: .research))
        XCTAssertTrue(model.setDefaultModel(providerID: "deepseek", modelID: "deepseek-chat", for: .universal))

        model.defaultMode = .research
        model.sendText = "draft for research"
        model.addSession()
        XCTAssertEqual(model.sessions.first?.mode, .research)
        XCTAssertEqual(model.sessions.first?.modelSelection?.modelID, "deepseek-reasoner")

        model.defaultMode = .universal
        model.sendText = "draft for universal"
        model.addSession()
        XCTAssertEqual(model.sessions.first?.mode, .universal)
        XCTAssertEqual(model.sessions.first?.modelSelection?.modelID, "deepseek-chat")
    }

    func testDefaultModelForUnknownCatalogEntryIsRejected() async {
        let (preferences, suiteName) = makePreferences()
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let model = makeModel(preferences: preferences)
        await model.refreshModelCatalog()

        XCTAssertFalse(model.setDefaultModel(providerID: "deepseek", modelID: "missing-model", for: .universal))
        XCTAssertNil(model.defaultModel(for: .universal))
    }

    func testPerModeDefaultPersistsAcrossAppModels() async {
        let (preferences, suiteName) = makePreferences()
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let first = makeModel(preferences: preferences)
        await first.refreshModelCatalog()
        XCTAssertTrue(first.setDefaultModel(
            providerID: "deepseek",
            modelID: "deepseek-reasoner",
            for: .documents
        ))

        let second = makeModel(preferences: preferences)
        XCTAssertEqual(second.defaultModel(for: .documents)?.modelID, "deepseek-reasoner")
        second.defaultMode = .documents
        second.sendText = "draft for documents"
        second.addSession()
        XCTAssertEqual(second.sessions.first?.modelSelection?.modelID, "deepseek-reasoner")
    }
    func testStartupStatusReportsSavedKeyAndLoadedModels() async {
        let (preferences, suiteName) = makePreferences()
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let model = makeModel(preferences: preferences)

        await model.refreshModelCatalog()
        await model.refreshStartupStatus()

        XCTAssertEqual(model.startupStatus?.providerID, "deepseek")
        XCTAssertEqual(model.startupStatus?.keyState, .saved)
        XCTAssertEqual(model.startupStatus?.modelState, .available(count: 2))
        XCTAssertEqual(model.startupStatus?.isReady, true)
        XCTAssertTrue(model.startupStatus?.summary(in: .russian).contains("DeepSeek") ?? false)
    }
}
#endif
