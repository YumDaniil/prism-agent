import XCTest
@testable import PrismMacOS

@MainActor
final class PrismOnboardingIntegrationTests: XCTestCase {
    private func makeModel(
        isUIPreview: Bool,
        preferences: UserDefaults
    ) -> PrismAppModel {
        PrismAppModel(
            service: PrismCoreServiceClient { _ in [:] },
            preferences: preferences,
            isUIPreview: isUIPreview
        )
    }

    func testPreviewLaunchNeverShowsTheTour() {
        let suite = makeIsolatedPrismPreferences()
        let model = makeModel(isUIPreview: true, preferences: suite.defaults)

        model.startOnboardingIfNeeded()

        XCTAssertFalse(model.onboarding.isPresented)
        XCTAssertFalse(model.onboarding.hasCompleted)
        XCTAssertTrue(model.canCollapseSidebar)
    }

    func testFirstLaunchStartsOnLanguageAndLocksSidebarUntilSkip() {
        let suite = makeIsolatedPrismPreferences()
        let model = makeModel(isUIPreview: false, preferences: suite.defaults)

        XCTAssertFalse(model.onboarding.isPresented)
        XCTAssertFalse(model.canCollapseSidebar)

        model.startOnboardingIfNeeded()

        XCTAssertTrue(model.onboarding.isPresented)
        XCTAssertEqual(model.onboarding.step, .language)
        XCTAssertFalse(model.canCollapseSidebar)

        model.onboarding.skip()

        XCTAssertFalse(model.onboarding.isPresented)
        XCTAssertTrue(model.canCollapseSidebar)
        XCTAssertTrue(suite.defaults.bool(forKey: PrismOnboardingController.completedPreferenceKey))
    }

    func testRestartFromMenuClearsTheStoredMarkAndWalksFromTheStart() {
        let suite = makeIsolatedPrismPreferences()
        let model = makeModel(isUIPreview: false, preferences: suite.defaults)
        model.startOnboardingIfNeeded()
        model.onboarding.finish()

        XCTAssertTrue(model.onboarding.hasCompleted)

        model.restartOnboarding()

        XCTAssertFalse(suite.defaults.bool(forKey: PrismOnboardingController.completedPreferenceKey))
        XCTAssertTrue(model.onboarding.isPresented)
        XCTAssertEqual(model.onboarding.step, .language)
        XCTAssertFalse(model.canCollapseSidebar)
    }

    func testStoredMarkIsSharedWithTheModelPreferences() {
        let suite = makeIsolatedPrismPreferences()
        suite.defaults.set(true, forKey: PrismOnboardingController.completedPreferenceKey)

        let model = makeModel(isUIPreview: false, preferences: suite.defaults)

        XCTAssertTrue(model.onboarding.hasCompleted)
        XCTAssertTrue(model.canCollapseSidebar)

        model.startOnboardingIfNeeded()

        XCTAssertFalse(model.onboarding.isPresented)
    }
}
