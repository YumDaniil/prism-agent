#if PRISM_PRIVATE_BETA
import XCTest
@testable import PrismMacOS

private final class MemoryPrivateBetaCredentialStore: PrismProviderCredentialStore {
    var values: [String: String] = [:]

    func loadAPIKey(for providerID: String) throws -> String? { values[providerID] }
    func saveAPIKey(_ apiKey: String, for providerID: String) throws { values[providerID] = apiKey }
    func deleteAPIKey(for providerID: String) throws { values.removeValue(forKey: providerID) }
}

@MainActor
final class PrivateBetaProviderSettingsTests: XCTestCase {
    func testApplicationCompositionUsesIsolatedPreviewPreferences() {
        let bundleIdentifier = "prism-app-composition-\(UUID().uuidString)"
        let processIdentifier = Int.random(in: 10_000...999_999)
        let applicationSuiteName = "\(bundleIdentifier).private-beta.preferences"
        let previewSuiteName = "\(bundleIdentifier).private-beta-preview.preferences.\(processIdentifier)"
        let applicationPreferences = UserDefaults(suiteName: applicationSuiteName)!
        let previewPreferences = UserDefaults(suiteName: previewSuiteName)!
        defer {
            applicationPreferences.removePersistentDomain(forName: applicationSuiteName)
            previewPreferences.removePersistentDomain(forName: previewSuiteName)
        }
        applicationPreferences.set(AppLanguage.english.rawValue, forKey: "prism.language")
        applicationPreferences.set("deepseek", forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey)
        let distribution = PrismDistributionConfiguration(
            channel: "private-beta",
            enabledPrivateBetaProviderIDs: ["deepseek"]
        )

        let model = PrismApplicationComposition.makeModel(
            service: PrismCoreServiceClient { _ in [:] },
            distribution: distribution,
            isUIPreview: true,
            bundleIdentifier: bundleIdentifier,
            processIdentifier: processIdentifier
        )

        XCTAssertEqual(model.language, .russian)
        model.language = .english
        XCTAssertEqual(previewPreferences.string(forKey: "prism.language"), AppLanguage.english.rawValue)
        XCTAssertEqual(applicationPreferences.string(forKey: "prism.language"), AppLanguage.english.rawValue)
        XCTAssertEqual(
            applicationPreferences.string(forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey),
            "deepseek"
        )
    }

    func testApplicationCompositionSharesRuntimeCredentialStoreWithProviderSettings() {
        let bundleIdentifier = "prism-shared-preview-credentials-\(UUID().uuidString)"
        let processIdentifier = Int.random(in: 10_000...999_999)
        let previewSuiteName = "\(bundleIdentifier).private-beta-preview.preferences.\(processIdentifier)"
        let previewPreferences = UserDefaults(suiteName: previewSuiteName)!
        defer { previewPreferences.removePersistentDomain(forName: previewSuiteName) }
        let distribution = PrismDistributionConfiguration(channel: "private-beta", enabledPrivateBetaProviderIDs: ["openrouter"])
        let runtimeCredentials = MemoryPrivateBetaCredentialStore()
        runtimeCredentials.values["openrouter"] = "synthetic-openrouter-shared-store-sentinel"

        let model = PrismApplicationComposition.makeModel(
            service: PrismCoreServiceClient { _ in [:] },
            distribution: distribution,
            isUIPreview: true,
            bundleIdentifier: bundleIdentifier,
            processIdentifier: processIdentifier,
            providerCredentialStore: runtimeCredentials
        )
        model.preparePrivateBetaProviderSettings()

        XCTAssertTrue(model.privateBetaProviderSettings?.hasSavedAPIKey(providerID: "openrouter") == true)
    }

    func testBetaCardsExposeAllTwentyTwoRequestedProviderRoutesAndKeys() {
        let providerIDs = [
            "opencode-go", "opencode-zen", "minimax", "deepseek", "ollama-cloud",
            "openrouter", "anthropic", "xai", "nvidia", "xiaomi", "arcee", "gmi", "azure-foundry",
            "alibaba-coding-plan-cn", "alibaba-coding-plan", "alibaba-token-plan-cn", "alibaba-token-plan",
            "alibaba-cn", "commandcode", "commandcode-anthropic", "deepinfra", "copilot"
        ]
        let providerNames = [
            "OpenCode Go", "OpenCode Zen", "MiniMax", "DeepSeek API", "Ollama Cloud",
            "OpenRouter", "Anthropic", "xAI", "NVIDIA NIM", "Xiaomi MiMo", "Arcee AI", "GMI Cloud", "Azure Foundry",
            "Alibaba Cloud (Coding Plan, China)", "Alibaba Cloud (Coding Plan)",
            "Alibaba Cloud (Token Plan, China)", "Alibaba Cloud (Token Plan)",
            "Alibaba Cloud DashScope (China)", "CommandCode", "CommandCode (Anthropic)", "DeepInfra", "GitHub Copilot"
        ]
        let distribution = PrismDistributionConfiguration(
            channel: "private-beta",
            enabledPrivateBetaProviderIDs: providerIDs
        )

        XCTAssertEqual(distribution.visiblePrivateBetaProviderCards.map(\.id), providerIDs)
        XCTAssertEqual(distribution.visiblePrivateBetaProviderCards.map(\.title), providerNames)
        XCTAssertEqual(distribution.visiblePrivateBetaProviderCards.map(\.routeProviderID), providerIDs)
        XCTAssertEqual(
            providerIDs.compactMap(distribution.apiKeyEnvironmentName(for:)),
            [
                "OPENCODE_GO_API_KEY", "OPENCODE_ZEN_API_KEY", "MINIMAX_API_KEY", "DEEPSEEK_API_KEY", "OLLAMA_API_KEY",
                "OPENROUTER_API_KEY", "ANTHROPIC_API_KEY", "XAI_API_KEY", "NVIDIA_API_KEY", "XIAOMI_API_KEY",
                "ARCEEAI_API_KEY", "GMI_API_KEY", "AZURE_FOUNDRY_API_KEY",
                "ALIBABA_CODING_PLAN_CN_API_KEY", "ALIBABA_CODING_PLAN_API_KEY",
                "ALIBABA_TOKEN_PLAN_CN_API_KEY", "ALIBABA_TOKEN_PLAN_API_KEY", "DASHSCOPE_API_KEY",
                "COMMANDCODE_API_KEY", "COMMANDCODE_API_KEY", "DEEPINFRA_API_KEY", "COPILOT_GITHUB_TOKEN"
            ]
        )
        for providerID in providerIDs {
            XCTAssertEqual(distribution.privateBetaProviderID(forRouteProviderID: providerID), providerID)
            XCTAssertEqual(distribution.allowedModels(for: providerID, discovered: ["account-model"]), ["account-model"])
        }
        XCTAssertTrue(distribution.visiblePrivateBetaProviderCards.allSatisfy { $0.authentication == .apiKey })
        XCTAssertEqual(distribution.providerBaseURLEnvironmentName(for: "azure-foundry"), "AZURE_FOUNDRY_BASE_URL")
        XCTAssertNil(distribution.providerBaseURLEnvironmentName(for: "openrouter"))
        XCTAssertEqual(
            distribution.validatedProviderBaseURL(for: "azure-foundry", value: "https://Resource.Example.invalid/openai/v1/"),
            "https://resource.example.invalid/openai/v1"
        )
        XCTAssertNil(distribution.validatedProviderBaseURL(for: "azure-foundry", value: "http://resource.example.invalid/openai/v1"))
        XCTAssertTrue(PrismDistributionConfiguration(channel: "public", enabledPrivateBetaProviderIDs: providerIDs)
            .visiblePrivateBetaProviderCards.isEmpty)
    }

    func testUIPreviewUsesIsolatedMemoryCredentialsAndPreferences() async {
        let appSuiteName = "prism-provider-settings-app-\(UUID().uuidString)"
        let previewSuiteName = "prism-provider-settings-preview-\(UUID().uuidString)"
        let appPreferences = UserDefaults(suiteName: appSuiteName)!
        defer {
            appPreferences.removePersistentDomain(forName: appSuiteName)
            UserDefaults(suiteName: previewSuiteName)?.removePersistentDomain(forName: previewSuiteName)
        }
        appPreferences.set("opencode-go", forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey)

        let distribution = PrismDistributionConfiguration(
            channel: "private-beta",
            enabledPrivateBetaProviderIDs: ["opencode-go", "opencode-zen", "minimax", "deepseek", "ollama-cloud"]
        )
        let settings = PrivateBetaProviderSettingsModelFactory.make(
            distribution: distribution,
            applicationPreferences: appPreferences,
            isUIPreview: true,
            previewSuiteName: previewSuiteName
        )

        XCTAssertFalse(settings.hasSavedAPIKey(providerID: "opencode-go"))
        XCTAssertFalse(settings.isActive(providerID: "opencode-go"))
        settings.apiKeyDrafts["deepseek"] = "fixture-key"
        await settings.saveAndUse(providerID: "deepseek")

        XCTAssertTrue(settings.hasSavedAPIKey(providerID: "deepseek"))
        XCTAssertTrue(settings.isActive(providerID: "deepseek"))
        XCTAssertEqual(appPreferences.string(forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey), "opencode-go")
    }

    func testCorePreviewActivationRestartsGatewayBeforeRefreshingCatalog() async {
        let appSuiteName = "prism-core-preview-app-\(UUID().uuidString)"
        let previewSuiteName = "prism-core-preview-settings-\(UUID().uuidString)"
        let appPreferences = UserDefaults(suiteName: appSuiteName)!
        let previewPreferences = UserDefaults(suiteName: previewSuiteName)!
        defer {
            appPreferences.removePersistentDomain(forName: appSuiteName)
            previewPreferences.removePersistentDomain(forName: previewSuiteName)
        }
        var events: [String] = []
        let runtimeCredentials = MemoryPrivateBetaCredentialStore()
        let settings = PrivateBetaProviderSettingsModelFactory.make(
            distribution: PrismDistributionConfiguration(channel: "private-beta", enabledPrivateBetaProviderIDs: ["openrouter"]),
            applicationPreferences: appPreferences,
            isUIPreview: true,
            previewPreferences: previewPreferences,
            credentialStore: runtimeCredentials,
            coreEnabled: true,
            restartGateway: { events.append("restart") },
            onProviderActivated: { events.append("refresh-catalog") }
        )
        let syntheticKey = "synthetic-openrouter-preview-sentinel"
        settings.apiKeyDrafts["openrouter"] = syntheticKey

        await settings.saveAndUse(providerID: "openrouter")

        XCTAssertEqual(events, ["restart", "refresh-catalog"])
        XCTAssertEqual(runtimeCredentials.values["openrouter"], syntheticKey)
        XCTAssertEqual(previewPreferences.string(forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey), "openrouter")
        XCTAssertNil(appPreferences.string(forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey))
        XCTAssertTrue(settings.isActive(providerID: "openrouter"))
        XCTAssertTrue(settings.hasSavedAPIKey(providerID: "openrouter"))
    }

    func testUIPreviewCredentialStoreFactoryUsesOnlyInMemoryStorage() throws {
        let productionStore = MemoryPrivateBetaCredentialStore()
        productionStore.values["openrouter"] = "production-fixture-key"
        let previewStore = MemoryPrivateBetaCredentialStore()
        var productionStoreWasRequested = false

        let selectedStore = PrismProviderCredentialStoreFactory.make(
            isUIPreview: true,
            keychainStore: {
                productionStoreWasRequested = true
                return productionStore
            },
            inMemoryStore: { previewStore }
        )

        XCTAssertFalse(productionStoreWasRequested)
        XCTAssertNil(try selectedStore.loadAPIKey(for: "openrouter"))
        try selectedStore.saveAPIKey("preview-fixture-key", for: "openrouter")
        XCTAssertEqual(try selectedStore.loadAPIKey(for: "openrouter"), "preview-fixture-key")
        XCTAssertEqual(productionStore.values["openrouter"], "production-fixture-key")
    }

    func testUIPreviewApplicationPreferencesUseAnIsolatedSuite() {
        let bundleIdentifier = "prism-preview-preferences-\(UUID().uuidString)"
        let applicationSuiteName = "\(bundleIdentifier).private-beta.preferences"
        let previewProcessIdentifier = 918273
        let previewSuiteName = "\(bundleIdentifier).private-beta-preview.preferences.\(previewProcessIdentifier)"
        let applicationPreferences = UserDefaults(suiteName: applicationSuiteName)!
        defer {
            applicationPreferences.removePersistentDomain(forName: applicationSuiteName)
            UserDefaults(suiteName: previewSuiteName)?.removePersistentDomain(forName: previewSuiteName)
        }
        applicationPreferences.set("opencode-go", forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey)

        let previewPreferences = PrismDistributionConfiguration.applicationPreferences(
            distribution: PrismDistributionConfiguration(
                channel: "private-beta",
                enabledPrivateBetaProviderIDs: ["opencode-go"]
            ),
            isUIPreview: true,
            bundleIdentifier: bundleIdentifier,
            processIdentifier: previewProcessIdentifier
        )

        XCTAssertNil(previewPreferences.string(forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey))
        previewPreferences.set("deepseek", forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey)
        XCTAssertEqual(applicationPreferences.string(forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey), "opencode-go")
    }

    func testProviderAllowlistRejectsUnregisteredIDsWithoutHidingSupportedCards() {
        let supported = [
            "opencode-go", "opencode-zen", "minimax", "deepseek", "ollama-cloud",
            "openrouter", "anthropic", "xai", "nvidia", "xiaomi", "arcee", "gmi", "azure-foundry",
            "alibaba-coding-plan-cn", "alibaba-coding-plan", "alibaba-token-plan-cn", "alibaba-token-plan",
            "alibaba-cn", "commandcode", "commandcode-anthropic", "deepinfra", "copilot"
        ]
        let distribution = PrismDistributionConfiguration(
            channel: "private-beta",
            enabledPrivateBetaProviderIDs: supported
        )
        let invalidMixedDistribution = PrismDistributionConfiguration(
            channel: "private-beta",
            enabledPrivateBetaProviderIDs: supported + ["unlisted-provider"]
        )
        let alphaOnly = PrismDistributionConfiguration(
            channel: "private-beta",
            enabledPrivateBetaProviderIDs: ["alpha-ai"]
        )

        XCTAssertEqual(distribution.enabledPrivateBetaProviderIDs, supported)
        XCTAssertEqual(distribution.visiblePrivateBetaProviderCards.map(\.id), supported)
        XCTAssertNil(distribution.privateBetaProviderID(forRouteProviderID: "openai-codex"))
        XCTAssertTrue(invalidMixedDistribution.enabledPrivateBetaProviderIDs.isEmpty)
        XCTAssertFalse(invalidMixedDistribution.isPrivateBeta)
        XCTAssertNil(invalidMixedDistribution.privateBetaProviderID(forRouteProviderID: "custom:unlisted-provider"))
        XCTAssertTrue(alphaOnly.enabledPrivateBetaProviderIDs.isEmpty)
        XCTAssertFalse(alphaOnly.isPrivateBeta)
        XCTAssertNil(alphaOnly.privateBetaProviderID(forRouteProviderID: "custom:alpha-ai"))
    }

    func testProviderAccordionStartsCollapsedAndExpandsEachCardIndependently() {
        var expansion = PrivateBetaProviderAccordionState()

        XCTAssertFalse(expansion.isExpanded(providerID: "azure-foundry"))
        expansion.toggle(providerID: "azure-foundry")
        expansion.toggle(providerID: "openrouter")
        XCTAssertTrue(expansion.isExpanded(providerID: "azure-foundry"))
        XCTAssertTrue(expansion.isExpanded(providerID: "openrouter"))

        expansion.toggle(providerID: "azure-foundry")
        XCTAssertFalse(expansion.isExpanded(providerID: "azure-foundry"))
        XCTAssertTrue(expansion.isExpanded(providerID: "openrouter"))
    }

    func testAzureFoundryRejectsMissingOrInsecureEndpointBeforeSavingCredential() async {
        let suiteName = "PrismAzureFoundryInvalidEndpoint-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let credentials = MemoryPrivateBetaCredentialStore()
        var restartCount = 0
        let settings = PrivateBetaProviderSettingsModel(
            distribution: PrismDistributionConfiguration(channel: "private-beta", enabledPrivateBetaProviderIDs: ["azure-foundry"]),
            preferences: preferences,
            credentialStore: credentials,
            restartGateway: { restartCount += 1 }
        )
        settings.apiKeyDrafts["azure-foundry"] = "synthetic-azure-foundry-settings-sentinel"

        await settings.saveAndUse(providerID: "azure-foundry")

        XCTAssertEqual(settings.status["azure-foundry"], .invalidConfiguration)
        XCTAssertNil(credentials.values["azure-foundry"])
        XCTAssertNil(preferences.string(forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey))
        XCTAssertEqual(restartCount, 0)

        settings.baseURLDrafts["azure-foundry"] = "http://foundry.example.invalid/openai/v1"
        await settings.saveAndUse(providerID: "azure-foundry")

        XCTAssertEqual(settings.status["azure-foundry"], .invalidConfiguration)
        XCTAssertNil(credentials.values["azure-foundry"])
        XCTAssertNil(preferences.string(forKey: PrivateBetaProviderSettingsModel.baseURLPreferenceKey(for: "azure-foundry")))
        XCTAssertEqual(restartCount, 0)
    }

    func testAzureFoundryStoresNormalizedEndpointSeparatelyFromCredential() async {
        let suiteName = "PrismAzureFoundryValidEndpoint-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let credentials = MemoryPrivateBetaCredentialStore()
        var restartCount = 0
        let settings = PrivateBetaProviderSettingsModel(
            distribution: PrismDistributionConfiguration(channel: "private-beta", enabledPrivateBetaProviderIDs: ["azure-foundry"]),
            preferences: preferences,
            credentialStore: credentials,
            restartGateway: { restartCount += 1 }
        )
        let endpointDraft = "https://Resource.Example.invalid/openai/v1/"
        let syntheticKey = "synthetic-azure-foundry-settings-sentinel"
        settings.apiKeyDrafts["azure-foundry"] = syntheticKey
        settings.baseURLDrafts["azure-foundry"] = endpointDraft

        await settings.saveAndUse(providerID: "azure-foundry")

        XCTAssertEqual(credentials.values["azure-foundry"], syntheticKey)
        XCTAssertEqual(
            preferences.string(forKey: PrivateBetaProviderSettingsModel.baseURLPreferenceKey(for: "azure-foundry")),
            "https://resource.example.invalid/openai/v1"
        )
        XCTAssertEqual(settings.baseURLDrafts["azure-foundry"], "https://resource.example.invalid/openai/v1")
        XCTAssertFalse(preferences.dictionaryRepresentation().values.contains { ($0 as? String) == syntheticKey })
        XCTAssertEqual(preferences.string(forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey), "azure-foundry")
        XCTAssertEqual(settings.status["azure-foundry"], .configuredUnverified)
        XCTAssertEqual(restartCount, 1)
    }

    func testOpenCodeGoActivationStoresOnlyTheKeyAndProviderSelection() async {
        let suiteName = "PrismPrivateBetaOpenCodeGo-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let credentials = MemoryPrivateBetaCredentialStore()
        var restartCount = 0
        let settings = PrivateBetaProviderSettingsModel(
            distribution: PrismDistributionConfiguration(
                channel: "private-beta", enabledPrivateBetaProviderIDs: ["opencode-go"]
            ),
            preferences: preferences,
            credentialStore: credentials,
            restartGateway: { restartCount += 1 }
        )
        let syntheticKey = "synthetic-opencode-go-settings-sentinel"
        settings.apiKeyDrafts["opencode-go"] = syntheticKey

        await settings.saveAndUse(providerID: "opencode-go")

        XCTAssertEqual(credentials.values["opencode-go"], syntheticKey)
        XCTAssertEqual(preferences.string(forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey), "opencode-go")
        XCTAssertNil(preferences.string(forKey: "prism.privateBeta.opencode-go.baseURL"))
        XCTAssertNil(preferences.string(forKey: "prism.privateBeta.opencode-go.apiMode"))
        XCTAssertFalse(preferences.dictionaryRepresentation().values.contains { ($0 as? String) == syntheticKey })
        XCTAssertEqual(settings.apiKeyDrafts["opencode-go"], "")
        XCTAssertEqual(settings.status["opencode-go"], .configuredUnverified)
        XCTAssertEqual(restartCount, 1)
    }

    func testSavingProviderKeyRefreshesAndDisplaysItsModels() async {
        let suiteName = "PrismProviderCatalogAfterSave-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let credentials = MemoryPrivateBetaCredentialStore()
        let providerID = "opencode-go"
        let modelID = "fixture-go-model-after-save"
        let distribution = PrismDistributionConfiguration(
            channel: "private-beta",
            enabledPrivateBetaProviderIDs: [providerID]
        )
        let service = PrismCoreServiceClient { request in
            guard request.method == "prism.model.catalog",
                  request.params["refresh"] as? Bool == true else {
                return ["provider": "", "model": "", "providers": []]
            }
            return [
                "provider": providerID,
                "model": modelID,
                "providers": [[
                    "slug": providerID,
                    "name": "OpenCode Go",
                    "models": [modelID],
                    "authenticated": true,
                    "is_current": true,
                ]]
            ]
        }
        let appModel = PrismAppModel(
            service: service,
            preferences: preferences,
            distribution: distribution,
            providerCredentialStore: credentials
        )
        let settings = PrivateBetaProviderSettingsModel(
            distribution: distribution,
            preferences: preferences,
            credentialStore: credentials,
            restartGateway: {},
            onProviderActivated: {
                _ = await appModel.refreshModelCatalog(refresh: true)
            }
        )
        settings.apiKeyDrafts[providerID] = "synthetic-opencode-go-model-catalog-sentinel"

        await settings.saveAndUse(providerID: providerID)

        XCTAssertEqual(appModel.availableModelProviders.map(\.models), [[modelID]])
        XCTAssertEqual(appModel.modelPickerTitle, modelID)
        XCTAssertEqual(settings.status[providerID], .configuredUnverified)
    }

    func testFailedActivationReportsStageProviderAndRestoresPreviousSelection() async {
        let suiteName = "PrismPrivateBetaActivationFailure-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        preferences.set("deepseek", forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey)
        let credentials = MemoryPrivateBetaCredentialStore()
        var failures: [PrismProviderActivationFailure] = []
        let settings = PrivateBetaProviderSettingsModel(
            distribution: PrismDistributionConfiguration(
                channel: "private-beta", enabledPrivateBetaProviderIDs: ["opencode-go", "commandcode"]
            ),
            preferences: preferences,
            credentialStore: credentials,
            restartGateway: {
                throw PrismProviderStageFailure(
                    stage: .coreReconnect,
                    reason: "Prism Core не подтвердил WebSocket-подключение после перезапуска.",
                    startupError: "Process exited with code 78",
                    durationSeconds: 4.2
                )
            },
            reportActivationFailure: { failures.append($0) }
        )
        let syntheticKey = "synthetic-commandcode-activation-sentinel"
        settings.apiKeyDrafts["commandcode"] = syntheticKey

        await settings.saveAndUse(providerID: "commandcode")

        XCTAssertEqual(settings.status["commandcode"], .activationFailed)
        XCTAssertEqual(
            preferences.string(forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey),
            "deepseek"
        )
        XCTAssertEqual(failures.count, 1)
        XCTAssertEqual(failures.first?.stage, .coreReconnect)
        XCTAssertEqual(failures.first?.providerID, "commandcode")
        XCTAssertEqual(failures.first?.providerName, "CommandCode")
        XCTAssertEqual(failures.first?.startupError, "Process exited with code 78")
        XCTAssertEqual(failures.first?.durationSeconds, 4.2)
        XCTAssertFalse(failures.first?.reason.contains(syntheticKey) == true)
        XCTAssertTrue(failures.first?.plainTitle.hasPrefix("Не удалось выбрать провайдера") == true)
    }

    func testDeactivationPreservesTheCredentialButRemovesTheActiveRoute() async {
        let suiteName = "PrismPrivateBetaDeactivate-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        preferences.set("opencode-go", forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey)
        let credentials = MemoryPrivateBetaCredentialStore()
        credentials.values["opencode-go"] = "synthetic-beta-deactivate-sentinel"
        var restartCount = 0
        let settings = PrivateBetaProviderSettingsModel(
            distribution: PrismDistributionConfiguration(channel: "private-beta", enabledPrivateBetaProviderIDs: ["opencode-go"]),
            preferences: preferences,
            credentialStore: credentials,
            restartGateway: { restartCount += 1 }
        )

        await settings.deactivate(providerID: "opencode-go")

        XCTAssertNil(preferences.string(forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey))
        XCTAssertEqual(credentials.values["opencode-go"], "synthetic-beta-deactivate-sentinel")
        XCTAssertFalse(settings.isActive(providerID: "opencode-go"))
        XCTAssertEqual(settings.status["opencode-go"], .deactivated)
        XCTAssertEqual(restartCount, 1)
    }

    func testOpenCodeGoPickerUsesAccountCatalogOnlyAfterPrismHasAnActiveSavedKey() async {
        let suiteName = "PrismPrivateBetaOpenCodeGoCatalog-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        preferences.set("opencode-go", forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey)
        let credentials = MemoryPrivateBetaCredentialStore()
        let gatewayModels = ["fixture-go-account-model"]
        let service = PrismCoreServiceClient { _ in
            [
                "provider": "opencode-go",
                "model": gatewayModels[0],
                "providers": [[
                    "slug": "opencode-go", "name": "OpenCode Go", "models": gatewayModels,
                    "authenticated": true, "is_current": true
                ]]
            ]
        }
        let model = PrismAppModel(
            service: service,
            preferences: preferences,
            distribution: PrismDistributionConfiguration(channel: "private-beta", enabledPrivateBetaProviderIDs: ["opencode-go"]),
            providerCredentialStore: credentials
        )

        await model.refreshModelCatalog()
        XCTAssertTrue(model.availableModelProviders.isEmpty)

        credentials.values["opencode-go"] = "synthetic-go-catalog-sentinel"
        XCTAssertEqual(model.availableModelProviders.map(\.models), [gatewayModels])
        XCTAssertEqual(model.modelPickerTitle, gatewayModels[0])
        model.selectModel(providerID: "opencode-go", modelID: gatewayModels[0])
        XCTAssertEqual(model.selectedModelSelection?.providerID, "opencode-go")
        XCTAssertEqual(model.selectedModelSelection?.modelID, gatewayModels[0])
    }

}
#endif
