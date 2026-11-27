#if PRISM_PRIVATE_BETA
import XCTest
@testable import PrismMacOS

@MainActor
final class PrismProviderAutoActivationTests: XCTestCase {
    private struct RestartFailure: Error {}

    private final class RestartRecorder {
        private(set) var count = 0
        var failure: Error?

        func restart() async throws {
            count += 1
            if let failure { throw failure }
        }
    }

    private func makePreferences() -> (UserDefaults, String) {
        let suiteName = "PrismProviderAutoActivationTests-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        return (preferences, suiteName)
    }

    private func makeModel(
        preferences: UserDefaults,
        store: InMemoryPrismProviderCredentialStore,
        restarts: RestartRecorder,
        check: @escaping @MainActor (String, String) async -> PrismProviderCheck?
    ) -> PrivateBetaProviderSettingsModel {
        PrivateBetaProviderSettingsModel(
            distribution: PrismDistributionConfiguration(
                channel: "private-beta",
                enabledPrivateBetaProviderIDs: ["deepseek"]
            ),
            preferences: preferences,
            credentialStore: store,
            restartGateway: { try await restarts.restart() },
            checkProvider: check
        )
    }

    func testSuccessfulCheckSavesKeyAndSwitchesProvider() async throws {
        let (preferences, suiteName) = makePreferences()
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let store = InMemoryPrismProviderCredentialStore()
        let restarts = RestartRecorder()
        let model = makeModel(preferences: preferences, store: store, restarts: restarts) { _, key in
            XCTAssertEqual(key, "synthetic-deepseek-key")
            return PrismProviderCheck(status: "ok", models: 9)
        }

        model.apiKeyDrafts["deepseek"] = "synthetic-deepseek-key"
        let outcome = await model.checkAndAutoActivate(providerID: "deepseek")

        XCTAssertEqual(outcome, .activated(PrismProviderCheck(status: "ok", models: 9)))
        XCTAssertEqual(try store.loadAPIKey(for: "deepseek"), "synthetic-deepseek-key")
        XCTAssertEqual(
            preferences.string(forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey),
            "deepseek"
        )
        XCTAssertEqual(restarts.count, 1)
        XCTAssertEqual(model.status["deepseek"], .configuredUnverified)
        XCTAssertEqual(model.checkResults["deepseek"]?.models, 9)
    }

    func testRejectedKeyDoesNotSaveOrSwitch() async throws {
        let (preferences, suiteName) = makePreferences()
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let store = InMemoryPrismProviderCredentialStore()
        let restarts = RestartRecorder()
        let model = makeModel(preferences: preferences, store: store, restarts: restarts) { _, _ in
            PrismProviderCheck(status: "invalid", models: 0)
        }

        model.apiKeyDrafts["deepseek"] = "synthetic-bad-key"
        let outcome = await model.checkAndAutoActivate(providerID: "deepseek")

        XCTAssertEqual(outcome, .checkFailed(PrismProviderCheck(status: "invalid", models: 0)))
        XCTAssertNil(try store.loadAPIKey(for: "deepseek"))
        XCTAssertNil(preferences.string(forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey))
        XCTAssertEqual(restarts.count, 0)
        XCTAssertEqual(model.status["deepseek"], .invalidConfiguration)
    }

    func testUnreachableCoreDoesNotSaveOrSwitch() async throws {
        let (preferences, suiteName) = makePreferences()
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let store = InMemoryPrismProviderCredentialStore()
        let restarts = RestartRecorder()
        let model = makeModel(preferences: preferences, store: store, restarts: restarts) { _, _ in nil }

        model.apiKeyDrafts["deepseek"] = "synthetic-deepseek-key"
        let outcome = await model.checkAndAutoActivate(providerID: "deepseek")

        XCTAssertEqual(outcome, .unreachable)
        XCTAssertNil(try store.loadAPIKey(for: "deepseek"))
        XCTAssertNil(preferences.string(forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey))
        XCTAssertEqual(restarts.count, 0)
        XCTAssertEqual(model.checkResults["deepseek"]?.status, "unreachable")
    }

    func testMissingKeySkipsTheNetworkCheck() async throws {
        let (preferences, suiteName) = makePreferences()
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let store = InMemoryPrismProviderCredentialStore()
        let restarts = RestartRecorder()
        var checks = 0
        let model = makeModel(preferences: preferences, store: store, restarts: restarts) { _, _ in
            checks += 1
            return PrismProviderCheck(status: "ok", models: 1)
        }

        let outcome = await model.checkAndAutoActivate(providerID: "deepseek")

        XCTAssertEqual(outcome, .noKey)
        XCTAssertEqual(checks, 0)
        XCTAssertEqual(restarts.count, 0)
        XCTAssertEqual(model.status["deepseek"], .keyRequired)
    }

    func testRestartFailureRestoresThePreviousProvider() async throws {
        let (preferences, suiteName) = makePreferences()
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let store = InMemoryPrismProviderCredentialStore()
        let restarts = RestartRecorder()
        restarts.failure = RestartFailure()
        let model = makeModel(preferences: preferences, store: store, restarts: restarts) { _, _ in
            PrismProviderCheck(status: "ok", models: 3)
        }

        model.apiKeyDrafts["deepseek"] = "synthetic-deepseek-key"
        let outcome = await model.checkAndAutoActivate(providerID: "deepseek")

        XCTAssertEqual(outcome, .restartFailed)
        XCTAssertNil(preferences.string(forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey))
        // One activation attempt plus one restart that restores the previous provider.
        XCTAssertEqual(restarts.count, 2)
        XCTAssertEqual(model.status["deepseek"], .activationFailed)
    }

    func testSavedKeyIsReusedWithoutANewDraft() async throws {
        let (preferences, suiteName) = makePreferences()
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let store = InMemoryPrismProviderCredentialStore()
        try store.saveAPIKey("synthetic-saved-key", for: "deepseek")
        let restarts = RestartRecorder()
        let model = makeModel(preferences: preferences, store: store, restarts: restarts) { _, key in
            XCTAssertEqual(key, "synthetic-saved-key")
            return PrismProviderCheck(status: "ok", models: 2)
        }

        let outcome = await model.checkAndAutoActivate(providerID: "deepseek")

        XCTAssertEqual(outcome, .activated(PrismProviderCheck(status: "ok", models: 2)))
        XCTAssertEqual(restarts.count, 1)
    }
}
#endif
