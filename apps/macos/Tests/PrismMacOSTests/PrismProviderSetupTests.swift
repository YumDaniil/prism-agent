#if PRISM_PRIVATE_BETA
import XCTest
@testable import PrismMacOS

@MainActor
final class PrismProviderSetupTests: XCTestCase {
    private let providerIDs = ["deepseek", "openrouter"]

    private func makePreferences() -> UserDefaults {
        let suiteName = "PrismProviderSetupTests-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        addTeardownBlock { [suiteName] in
            UserDefaults(suiteName: suiteName)?.removePersistentDomain(forName: suiteName)
        }
        return preferences
    }

    private func makeDistribution(_ ids: [String]? = nil) -> PrismDistributionConfiguration {
        PrismDistributionConfiguration(
            channel: "private-beta",
            enabledPrivateBetaProviderIDs: ids ?? providerIDs
        )
    }

    private func makeController(
        preferences: UserDefaults,
        store: InMemoryPrismProviderCredentialStore,
        distribution: PrismDistributionConfiguration? = nil,
        checkProvider: @escaping @MainActor (String, String) async -> PrismProviderCheck? = { _, _ in nil }
    ) -> PrismProviderSetupController {
        PrismProviderSetupController(
            distribution: distribution ?? makeDistribution(),
            preferences: preferences,
            credentialStore: store,
            checkProvider: checkProvider
        )
    }

    // MARK: - Gating

    func testContinueStaysDisabledUntilTheCheckSucceeds() async throws {
        let preferences = makePreferences()
        let store = InMemoryPrismProviderCredentialStore()
        let controller = makeController(
            preferences: preferences,
            store: store,
            checkProvider: { _, _ in PrismProviderCheck(status: "ok", models: 42) }
        )

        controller.startIfNeeded()
        XCTAssertTrue(controller.isPresented)
        XCTAssertFalse(controller.canContinue, "Continue must be disabled before any check")

        controller.updateAPIKeyDraft("synthetic-provider-key")
        XCTAssertFalse(controller.canContinue, "A typed key is not a checked key")

        // Continue is a gate, not a hint: calling it without a passed check does nothing.
        controller.continueToApp()
        XCTAssertTrue(controller.isPresented)
        XCTAssertFalse(controller.hasCompleted)
        XCTAssertNil(try store.loadAPIKey(for: "deepseek"))

        await controller.checkKey()

        XCTAssertEqual(controller.checkState, .success(models: 42))
        XCTAssertEqual(try store.loadAPIKey(for: "deepseek"), "synthetic-provider-key")
        XCTAssertTrue(controller.canContinue)
        XCTAssertTrue(controller.isPresented, "Continue still needs the explicit button press")
    }

    func testSuccessfulCheckStoresTheKeyAndContinueClosesTheStep() async throws {
        let preferences = makePreferences()
        let store = InMemoryPrismProviderCredentialStore()
        var checkedProviderID: String?
        var checkedKey: String?
        let controller = makeController(
            preferences: preferences,
            store: store,
            checkProvider: { providerID, apiKey in
                checkedProviderID = providerID
                checkedKey = apiKey
                return PrismProviderCheck(status: "ok", models: 42)
            }
        )
        controller.startIfNeeded()
        controller.updateAPIKeyDraft("  synthetic-provider-key  ")

        await controller.checkKey()

        XCTAssertEqual(checkedProviderID, "deepseek")
        XCTAssertEqual(checkedKey, "synthetic-provider-key", "The check trims the draft before sending it")
        XCTAssertEqual(controller.checkState, .success(models: 42))
        XCTAssertEqual(controller.checkState.models, 42)
        XCTAssertEqual(controller.apiKeyDraft, "", "The secret must not stay in the draft after saving")
        XCTAssertEqual(try store.loadAPIKey(for: "deepseek"), "synthetic-provider-key")

        controller.continueToApp()

        XCTAssertFalse(controller.isPresented)
        XCTAssertTrue(controller.hasCompleted)
        XCTAssertFalse(controller.showsMissingKeyBanner)
        XCTAssertTrue(preferences.bool(forKey: PrismProviderSetupController.completedPreferenceKey))
    }

    func testFailedCheckKeepsContinueDisabledAndStoresNothing() async throws {
        let preferences = makePreferences()
        let store = InMemoryPrismProviderCredentialStore()
        let controller = makeController(
            preferences: preferences,
            store: store,
            checkProvider: { _, _ in PrismProviderCheck(status: "unauthorized", models: 0) }
        )
        controller.startIfNeeded()
        controller.updateAPIKeyDraft("synthetic-rejected-key")

        await controller.checkKey()

        XCTAssertEqual(controller.checkState, .failure(.rejected))
        XCTAssertFalse(controller.canContinue)
        XCTAssertNil(try store.loadAPIKey(for: "deepseek"))

        controller.continueToApp()
        XCTAssertTrue(controller.isPresented)
        XCTAssertFalse(controller.hasCompleted)
    }

    func testUnansweredCheckIsReportedAsUnreachable() async throws {
        let preferences = makePreferences()
        let store = InMemoryPrismProviderCredentialStore()
        let controller = makeController(preferences: preferences, store: store)
        controller.startIfNeeded()
        controller.updateAPIKeyDraft("synthetic-provider-key")

        await controller.checkKey()

        XCTAssertEqual(controller.checkState, .failure(.unreachable))
        XCTAssertFalse(controller.canContinue)
        XCTAssertNil(try store.loadAPIKey(for: "deepseek"))
    }

    func testEmptyKeyNeverReachesTheProvider() async {
        let preferences = makePreferences()
        let store = InMemoryPrismProviderCredentialStore()
        var checkCalls = 0
        let controller = makeController(
            preferences: preferences,
            store: store,
            checkProvider: { _, _ in
                checkCalls += 1
                return PrismProviderCheck(status: "ok", models: 1)
            }
        )
        controller.startIfNeeded()
        controller.updateAPIKeyDraft("   ")

        await controller.checkKey()

        XCTAssertEqual(controller.checkState, .failure(.missingKey))
        XCTAssertEqual(checkCalls, 0)
        XCTAssertFalse(controller.canContinue)
    }

    func testCheckReusesTheSavedKeyWhenTheDraftIsEmpty() async {
        let preferences = makePreferences()
        let store = InMemoryPrismProviderCredentialStore()
        try? store.saveAPIKey("synthetic-saved-key", for: "deepseek")
        var checkedKey: String?
        let controller = makeController(
            preferences: preferences,
            store: store,
            checkProvider: { _, apiKey in
                checkedKey = apiKey
                return PrismProviderCheck(status: "ok", models: 5)
            }
        )
        controller.presentSetup()

        await controller.checkKey()

        XCTAssertEqual(checkedKey, "synthetic-saved-key")
        XCTAssertEqual(controller.checkState, .success(models: 5))
        XCTAssertTrue(controller.canContinue)
    }

    func testSwitchingProviderResetsTheCheckedState() async {
        let preferences = makePreferences()
        let store = InMemoryPrismProviderCredentialStore()
        let controller = makeController(
            preferences: preferences,
            store: store,
            checkProvider: { _, _ in PrismProviderCheck(status: "ok", models: 7) }
        )
        controller.startIfNeeded()
        controller.updateAPIKeyDraft("synthetic-provider-key")
        await controller.checkKey()
        XCTAssertTrue(controller.canContinue)

        controller.selectProvider("openrouter")

        XCTAssertEqual(controller.selectedProviderID, "openrouter")
        XCTAssertEqual(controller.checkState, .idle)
        XCTAssertEqual(controller.apiKeyDraft, "")
        XCTAssertFalse(controller.canContinue)
        XCTAssertTrue(controller.isPresented)
    }

    // MARK: - Set up later

    func testLaterClosesTheStepAndShowsTheChatBanner() async throws {
        let preferences = makePreferences()
        let store = InMemoryPrismProviderCredentialStore()
        let controller = makeController(preferences: preferences, store: store)
        controller.startIfNeeded()
        controller.updateAPIKeyDraft("synthetic-unchecked-key")

        controller.deferForNow()

        XCTAssertFalse(controller.isPresented)
        XCTAssertFalse(controller.hasCompleted)
        XCTAssertTrue(controller.isDeferred)
        XCTAssertTrue(controller.showsMissingKeyBanner)
        XCTAssertEqual(controller.apiKeyDraft, "", "An unchecked draft must be discarded")
        XCTAssertNil(try store.loadAPIKey(for: "deepseek"))
        XCTAssertFalse(preferences.bool(forKey: PrismProviderSetupController.completedPreferenceKey))
        XCTAssertTrue(preferences.bool(forKey: PrismProviderSetupController.deferredPreferenceKey))

        // Reopening from the banner uses the same screen and keeps the step gated.
        controller.presentSetup()
        XCTAssertTrue(controller.isPresented)
        XCTAssertFalse(controller.canContinue)
    }

    // MARK: - Relaunch

    func testRelaunchWithoutKeyShowsTheStepAgain() async throws {
        let preferences = makePreferences()
        let store = InMemoryPrismProviderCredentialStore()
        let first = makeController(preferences: preferences, store: store)
        first.startIfNeeded()
        first.deferForNow()
        XCTAssertTrue(first.showsMissingKeyBanner)

        let relaunched = makeController(preferences: preferences, store: store)
        XCTAssertFalse(relaunched.hasCompleted)
        XCTAssertTrue(relaunched.showsMissingKeyBanner, "The banner survives the relaunch")

        relaunched.startIfNeeded()

        XCTAssertTrue(relaunched.isPresented)
        XCTAssertFalse(relaunched.canContinue)
    }

    func testRelaunchWithStoredKeyDoesNotShowTheStep() throws {
        let preferences = makePreferences()
        let store = InMemoryPrismProviderCredentialStore()
        try store.saveAPIKey("synthetic-provider-key", for: "deepseek")

        let controller = makeController(preferences: preferences, store: store)
        controller.startIfNeeded()

        XCTAssertFalse(controller.isPresented)
        XCTAssertFalse(controller.showsMissingKeyBanner)
        XCTAssertTrue(controller.hasAnyStoredKey)
    }

    func testCompletedStepWithStoredKeyStaysHiddenOnRelaunch() async {
        let preferences = makePreferences()
        let store = InMemoryPrismProviderCredentialStore()
        let controller = makeController(
            preferences: preferences,
            store: store,
            checkProvider: { _, _ in PrismProviderCheck(status: "ok", models: 3) }
        )
        controller.startIfNeeded()
        controller.updateAPIKeyDraft("synthetic-provider-key")
        await controller.checkKey()
        controller.continueToApp()

        let relaunched = makeController(preferences: preferences, store: store)
        relaunched.startIfNeeded()

        XCTAssertTrue(relaunched.hasCompleted)
        XCTAssertFalse(relaunched.isPresented)
        XCTAssertFalse(relaunched.showsMissingKeyBanner)
    }

    func testDeferredMarkAloneDoesNotShowTheStepOnTopOfAnOpenApp() async {
        let preferences = makePreferences()
        let store = InMemoryPrismProviderCredentialStore()
        preferences.set(true, forKey: PrismProviderSetupController.deferredPreferenceKey)
        let controller = makeController(preferences: preferences, store: store)

        XCTAssertFalse(controller.isPresented)
        XCTAssertTrue(controller.showsMissingKeyBanner)

        controller.startIfNeeded()
        XCTAssertTrue(controller.isPresented)
    }

    // MARK: - Copy

    func testCopyExistsInAllThreeLanguages() {
        let missingMarker = "⟦ZH missing⟧"
        let languages = AppLanguage.allCases
        var titles = Set<String>()

        for language in languages {
            let copy = PrismProviderSetupCopy(language: language)
            for string in [
                copy.eyebrow, copy.title, copy.message, copy.providerSection, copy.keySection,
                copy.keyPlaceholder, copy.check, copy.proceed, copy.later, copy.savedNote,
                copy.statusIdle, copy.statusChecking, copy.statusRejected, copy.statusUnreachable,
                copy.statusMissingKey, copy.statusStorage, copy.bannerTitle, copy.bannerMessage,
                copy.bannerAction, copy.statusSuccessFormat
            ] {
                XCTAssertFalse(string.isEmpty, "Empty provider setup copy in \(language)")
                XCTAssertFalse(string.hasPrefix(missingMarker), "Missing translation in \(language): \(string)")
            }
            titles.insert(copy.title)
        }

        XCTAssertEqual(titles.count, 3, "Titles must differ per language")
        XCTAssertEqual(
            PrismProviderSetupCopy(language: .russian).statusSuccess(models: 42),
            "Ключ принят. Доступно моделей: 42."
        )
        XCTAssertEqual(
            PrismProviderSetupCopy(language: .english).statusSuccess(models: 42),
            "Key accepted. Models available: 42."
        )
        XCTAssertTrue(
            PrismProviderSetupCopy(language: .chinese).statusSuccess(models: 42).contains("42")
        )
    }

    // MARK: - Model integration

    private func makeModel(
        preferences: UserDefaults,
        store: InMemoryPrismProviderCredentialStore,
        isUIPreview: Bool = false
    ) -> PrismAppModel {
        PrismAppModel(
            service: PrismCoreServiceClient { _ in [:] },
            preferences: preferences,
            distribution: makeDistribution(),
            providerCredentialStore: store,
            isUIPreview: isUIPreview
        )
    }

    func testSkippingTheTourStartsTheProviderStep() {
        let preferences = makePreferences()
        let store = InMemoryPrismProviderCredentialStore()
        let model = makeModel(preferences: preferences, store: store)

        model.startOnboardingIfNeeded()
        XCTAssertTrue(model.onboarding.isPresented)
        XCTAssertFalse(model.providerSetup.isPresented)

        model.onboarding.skip()

        XCTAssertTrue(model.onboarding.hasCompleted)
        XCTAssertTrue(model.providerSetup.isPresented, "The provider step follows the tour automatically")
        XCTAssertEqual(model.providerSetup.selectedProviderID, "deepseek")
    }

    func testFinishingTheTourStartsTheProviderStep() {
        let preferences = makePreferences()
        let store = InMemoryPrismProviderCredentialStore()
        let model = makeModel(preferences: preferences, store: store)
        model.startOnboardingIfNeeded()

        model.onboarding.finish()

        XCTAssertTrue(model.providerSetup.isPresented)
    }

    func testProviderStepIsSkippedWhenAKeyIsAlreadyStored() {
        let preferences = makePreferences()
        let store = InMemoryPrismProviderCredentialStore()
        try? store.saveAPIKey("synthetic-provider-key", for: "openrouter")
        let model = makeModel(preferences: preferences, store: store)

        model.startOnboardingIfNeeded()
        XCTAssertTrue(model.onboarding.isPresented, "The tour still comes first")

        model.onboarding.skip()

        XCTAssertFalse(model.providerSetup.isPresented, "A stored key closes the provider step")
        XCTAssertFalse(model.showsProviderKeyBanner)
    }

    func testPreviewLaunchNeverShowsTheProviderStepOrBanner() {
        let preferences = makePreferences()
        let store = InMemoryPrismProviderCredentialStore()
        let model = makeModel(preferences: preferences, store: store, isUIPreview: true)

        model.startOnboardingIfNeeded()

        XCTAssertFalse(model.onboarding.isPresented)
        XCTAssertFalse(model.providerSetup.isPresented)
        XCTAssertFalse(model.showsProviderKeyBanner)
    }

    func testMissingKeyBannerAfterDeferFromTheModel() {
        let preferences = makePreferences()
        let store = InMemoryPrismProviderCredentialStore()
        let model = makeModel(preferences: preferences, store: store)
        model.startOnboardingIfNeeded()
        model.onboarding.skip()
        XCTAssertTrue(model.providerSetup.isPresented)

        model.providerSetup.deferForNow()

        XCTAssertFalse(model.providerSetup.isPresented)
        XCTAssertTrue(model.showsProviderKeyBanner)

        model.openProviderSetup()
        XCTAssertTrue(model.providerSetup.isPresented)
    }
}
#endif
