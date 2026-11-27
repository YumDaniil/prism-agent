import XCTest
@testable import PrismMacOS

@MainActor
final class OnboardingTests: XCTestCase {
    private struct Harness {
        let controller: PrismOnboardingController
        let preferences: UserDefaults
        let suiteName: String
    }

    private func makeHarness() -> Harness {
        let suiteName = "PrismOnboardingTests-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        addTeardownBlock { [suiteName] in
            UserDefaults(suiteName: suiteName)?.removePersistentDomain(forName: suiteName)
        }
        let controller = PrismOnboardingController(preferences: preferences)
        return Harness(controller: controller, preferences: preferences, suiteName: suiteName)
    }

    private func advanceToLastStep(_ controller: PrismOnboardingController) {
        controller.startIfNeeded()
        for _ in 0..<(PrismOnboardingStep.allCases.count - 1) {
            controller.next()
        }
    }

    // MARK: - Step order

    func testSixStepsStayInDocumentedOrder() {
        let controller = makeHarness().controller

        XCTAssertEqual(
            PrismOnboardingStep.allCases,
            [.language, .modes, .actions, .reasoning, .sessions, .approvals]
        )
        XCTAssertEqual(PrismOnboardingStep.allCases.count, 6)
        XCTAssertEqual(PrismOnboardingStep.allCases.map(\.index), [0, 1, 2, 3, 4, 5])
        XCTAssertEqual(controller.steps, PrismOnboardingStep.allCases)
        XCTAssertEqual(controller.step, .language)
        XCTAssertEqual(controller.stepIndex, 0)
    }

    // MARK: - Starting

    func testStartIfNeededOpensFirstStepOnce() {
        let controller = makeHarness().controller

        XCTAssertFalse(controller.isPresented)
        XCTAssertFalse(controller.hasCompleted)

        controller.startIfNeeded()

        XCTAssertTrue(controller.isPresented)
        XCTAssertEqual(controller.step, .language)
        XCTAssertEqual(controller.stepIndex, 0)
        XCTAssertFalse(controller.hasCompleted)

        // A second launch call while the tour is open must not jump anywhere.
        controller.next()
        controller.startIfNeeded()
        XCTAssertTrue(controller.isPresented)
        XCTAssertEqual(controller.step, .modes)
    }

    // MARK: - Forward / backward transitions

    func testNextWalksForwardThroughAllSixSteps() {
        let controller = makeHarness().controller
        controller.startIfNeeded()

        var visited: [PrismOnboardingStep] = [controller.step]
        for _ in 0..<5 {
            controller.next()
            visited.append(controller.step)
        }

        XCTAssertEqual(visited, PrismOnboardingStep.allCases)
        XCTAssertEqual(controller.step, .approvals)
        XCTAssertTrue(controller.isLastStep)
        XCTAssertTrue(controller.isPresented)
        XCTAssertFalse(controller.hasCompleted)
    }

    func testBackWalksBackwardStepByStep() {
        let controller = makeHarness().controller
        advanceToLastStep(controller)
        XCTAssertEqual(controller.step, .approvals)

        var visited: [PrismOnboardingStep] = []
        for _ in 0..<5 {
            controller.back()
            visited.append(controller.step)
        }

        XCTAssertEqual(visited, [.sessions, .reasoning, .actions, .modes, .language])
        XCTAssertEqual(controller.step, .language)
        XCTAssertEqual(controller.stepIndex, 0)
        XCTAssertTrue(controller.isPresented)
        XCTAssertFalse(controller.hasCompleted)
    }

    func testForwardAndBackTransitionsRoundTrip() {
        let controller = makeHarness().controller
        controller.startIfNeeded()

        controller.next()
        controller.next()
        XCTAssertEqual(controller.step, .actions)

        controller.back()
        XCTAssertEqual(controller.step, .modes)

        controller.next()
        controller.next()
        controller.next()
        XCTAssertEqual(controller.step, .sessions)
    }

    // MARK: - Finishing

    func testNextOnLastStepFinishesAndLeavesLastStep() {
        let controller = makeHarness().controller
        advanceToLastStep(controller)
        XCTAssertEqual(controller.step, .approvals)

        controller.next()

        XCTAssertEqual(controller.step, .approvals)
        XCTAssertEqual(controller.stepIndex, PrismOnboardingStep.allCases.count - 1)
        XCTAssertTrue(controller.isLastStep)
        XCTAssertFalse(controller.isPresented)
        XCTAssertTrue(controller.hasCompleted)
    }

    func testFinishFromLastStepClosesAndKeepsLastStep() {
        let controller = makeHarness().controller
        advanceToLastStep(controller)

        controller.finish()

        XCTAssertEqual(controller.step, .approvals)
        XCTAssertTrue(controller.isLastStep)
        XCTAssertFalse(controller.isPresented)
        XCTAssertTrue(controller.hasCompleted)
    }

    // MARK: - Skip

    func testSkipClosesTourAndMarksCompleted() {
        let controller = makeHarness().controller
        controller.startIfNeeded()
        controller.next()

        controller.skip()

        XCTAssertFalse(controller.isPresented)
        XCTAssertTrue(controller.hasCompleted)
    }

    // MARK: - After completion

    func testStartIfNeededStaysHiddenAfterCompletion() {
        let controller = makeHarness().controller
        advanceToLastStep(controller)
        controller.finish()
        XCTAssertTrue(controller.hasCompleted)

        controller.startIfNeeded()
        XCTAssertFalse(controller.isPresented)

        controller.startIfNeeded()
        XCTAssertFalse(controller.isPresented)
        XCTAssertEqual(controller.step, .approvals)
    }

    func testCompletionSurvivesControllerRecreation() {
        let harness = makeHarness()
        harness.controller.startIfNeeded()
        harness.controller.finish()
        XCTAssertTrue(harness.preferences.synchronize())

        let relaunched = PrismOnboardingController(preferences: harness.preferences)
        XCTAssertTrue(relaunched.hasCompleted)
        XCTAssertFalse(relaunched.isPresented)

        relaunched.startIfNeeded()
        XCTAssertFalse(relaunched.isPresented)
    }

    // MARK: - Restart

    func testRestartShowsFirstStepAgainAfterCompletion() {
        let controller = makeHarness().controller
        advanceToLastStep(controller)
        controller.finish()
        XCTAssertTrue(controller.hasCompleted)

        controller.restart()

        XCTAssertTrue(controller.isPresented)
        XCTAssertEqual(controller.step, .language)
        XCTAssertEqual(controller.stepIndex, 0)
        XCTAssertFalse(controller.hasCompleted)

        controller.next()
        XCTAssertEqual(controller.step, .modes)
    }

    // MARK: - Bounds

    func testProgressStaysWithinBoundsOnFullWalk() {
        let controller = makeHarness().controller
        controller.startIfNeeded()
        XCTAssertEqual(controller.progress, 0, accuracy: 1e-9)

        var observed: [Double] = [controller.progress]
        for _ in 0..<5 {
            controller.next()
            observed.append(controller.progress)
        }

        XCTAssertEqual(controller.progress, 1, accuracy: 1e-9)
        for value in observed {
            XCTAssertGreaterThanOrEqual(value, 0)
            XCTAssertLessThanOrEqual(value, 1)
        }
    }

    func testRepeatedNextPastLastStepCannotOverflowProgress() {
        let controller = makeHarness().controller
        advanceToLastStep(controller)

        for _ in 0..<5 {
            controller.next()
        }

        XCTAssertEqual(controller.step, .approvals)
        XCTAssertEqual(controller.stepIndex, PrismOnboardingStep.allCases.count - 1)
        XCTAssertEqual(controller.progress, 1, accuracy: 1e-9)
        XCTAssertTrue(controller.hasCompleted)
        XCTAssertFalse(controller.isPresented)
    }

    func testBackOnFirstStepStaysOnFirstStep() {
        let controller = makeHarness().controller
        controller.startIfNeeded()

        controller.back()
        controller.back()
        controller.back()

        XCTAssertEqual(controller.step, .language)
        XCTAssertEqual(controller.stepIndex, 0)
        XCTAssertEqual(controller.progress, 0, accuracy: 1e-9)
        XCTAssertTrue(controller.isPresented)
        XCTAssertFalse(controller.hasCompleted)
    }
}
