import XCTest
@testable import PrismMacOS

final class PrismUsageSessionStoreTests: XCTestCase {
    func testSnapshotsBelongToTheirChatAndKeepExactCounters() async {
        let store = PrismUsageSessionStore()
        let firstSnapshot = makeSnapshot(
            model: "provider/model-a",
            input: 17,
            output: 5,
            reasoning: 3,
            prompt: 20,
            completion: 8,
            total: 28,
            apiCalls: 2
        )
        let secondSnapshot = makeSnapshot(
            model: "provider/model-b",
            input: 31,
            output: 11,
            reasoning: 7,
            prompt: 38,
            completion: 18,
            total: 56,
            apiCalls: 4
        )

        await store.refresh(chatID: "chat-a") { firstSnapshot }
        await store.refresh(chatID: "chat-b") { secondSnapshot }

        let firstState = await store.state(for: "chat-a")
        let secondState = await store.state(for: "chat-b")

        XCTAssertEqual(firstState.snapshot, firstSnapshot)
        XCTAssertEqual(firstState.snapshot?.model, "provider/model-a")
        XCTAssertEqual(firstState.snapshot?.inputTokens, 17)
        XCTAssertEqual(firstState.snapshot?.outputTokens, 5)
        XCTAssertEqual(firstState.snapshot?.reasoningTokens, 3)
        XCTAssertEqual(firstState.snapshot?.promptTokens, 20)
        XCTAssertEqual(firstState.snapshot?.completionTokens, 8)
        XCTAssertEqual(firstState.snapshot?.totalTokens, 28)
        XCTAssertEqual(firstState.snapshot?.apiCalls, 2)
        XCTAssertEqual(secondState.snapshot, secondSnapshot)
        XCTAssertEqual(secondState.snapshot?.model, "provider/model-b")
        XCTAssertEqual(secondState.snapshot?.inputTokens, 31)
        XCTAssertEqual(secondState.snapshot?.outputTokens, 11)
        XCTAssertEqual(secondState.snapshot?.totalTokens, 56)
        XCTAssertFalse(firstState.isLoading)
        XCTAssertFalse(secondState.isLoading)
        XCTAssertNil(firstState.errorMessage)
        XCTAssertNil(secondState.errorMessage)
    }

    func testLoadingAndCompletionAreTrackedIndependentlyForEachChat() async {
        let store = PrismUsageSessionStore()
        let firstGate = UsageRefreshGate()
        let firstSnapshot = makeSnapshot(
            model: "provider/model-a",
            input: 9,
            output: 4,
            reasoning: 1,
            prompt: 10,
            completion: 5,
            total: 15,
            apiCalls: 1
        )
        let firstRefresh = Task {
            await store.refresh(chatID: "chat-a") {
                try await firstGate.wait()
            }
        }

        await firstGate.waitUntilEntered()
        let firstLoadingState = await store.state(for: "chat-a")
        let secondInitialState = await store.state(for: "chat-b")
        XCTAssertTrue(firstLoadingState.isLoading)
        XCTAssertFalse(secondInitialState.isLoading)

        let secondSnapshot = makeSnapshot(
            model: "provider/model-b",
            input: 21,
            output: 6,
            reasoning: 2,
            prompt: 23,
            completion: 8,
            total: 31,
            apiCalls: 3
        )
        await store.refresh(chatID: "chat-b") { secondSnapshot }

        let secondCompletedState = await store.state(for: "chat-b")
        XCTAssertEqual(secondCompletedState.snapshot, secondSnapshot)
        XCTAssertFalse(secondCompletedState.isLoading)
        let firstStateWhileOtherChatCompleted = await store.state(for: "chat-a")
        XCTAssertTrue(firstStateWhileOtherChatCompleted.isLoading)

        await firstGate.succeed(firstSnapshot)
        await firstRefresh.value

        let firstCompletedState = await store.state(for: "chat-a")
        XCTAssertEqual(firstCompletedState.snapshot, firstSnapshot)
        XCTAssertFalse(firstCompletedState.isLoading)
    }

    func testCompetingRefreshesDoNotAllowLateOlderSnapshotToOverwriteNewer() async {
        let store = PrismUsageSessionStore()
        let olderGate = UsageRefreshGate()
        let newerGate = UsageRefreshGate()
        let olderSnapshot = makeSnapshot(
            model: "provider/model-a-old",
            input: 13,
            output: 4,
            reasoning: 1,
            prompt: 14,
            completion: 5,
            total: 19,
            apiCalls: 1
        )
        let newerSnapshot = makeSnapshot(
            model: "provider/model-a-new",
            input: 26,
            output: 9,
            reasoning: 3,
            prompt: 29,
            completion: 12,
            total: 41,
            apiCalls: 2
        )

        let olderRefresh = Task {
            await store.refresh(chatID: "chat-a") {
                try await olderGate.wait()
            }
        }
        await olderGate.waitUntilEntered()

        let newerRefresh = Task {
            await store.refresh(chatID: "chat-a") {
                try await newerGate.wait()
            }
        }
        await newerGate.waitUntilEntered()

        await newerGate.succeed(newerSnapshot)
        await newerRefresh.value
        let stateAfterNewerResponse = await store.state(for: "chat-a")
        XCTAssertEqual(stateAfterNewerResponse.snapshot, newerSnapshot)
        XCTAssertFalse(stateAfterNewerResponse.isLoading)

        await olderGate.succeed(olderSnapshot)
        await olderRefresh.value
        let stateAfterLateOlderResponse = await store.state(for: "chat-a")
        XCTAssertEqual(stateAfterLateOlderResponse.snapshot, newerSnapshot)
        XCTAssertFalse(stateAfterLateOlderResponse.isLoading)
    }

    func testErrorsAndLoadingBelongOnlyToTheChatThatFailed() async {
        let store = PrismUsageSessionStore()
        let firstSnapshot = makeSnapshot(
            model: "provider/model-a",
            input: 12,
            output: 4,
            reasoning: 1,
            prompt: 13,
            completion: 5,
            total: 18,
            apiCalls: 1
        )
        let secondSnapshot = makeSnapshot(
            model: "provider/model-b",
            input: 24,
            output: 8,
            reasoning: 3,
            prompt: 27,
            completion: 11,
            total: 38,
            apiCalls: 2
        )
        await store.refresh(chatID: "chat-a") { firstSnapshot }
        await store.refresh(chatID: "chat-b") { secondSnapshot }

        let failureGate = UsageRefreshGate()
        let failingRefresh = Task {
            await store.refresh(chatID: "chat-a") {
                try await failureGate.wait()
            }
        }
        await failureGate.waitUntilEntered()

        let firstLoadingState = await store.state(for: "chat-a")
        let secondUnaffectedState = await store.state(for: "chat-b")
        XCTAssertTrue(firstLoadingState.isLoading)
        XCTAssertNil(firstLoadingState.errorMessage)
        XCTAssertEqual(firstLoadingState.snapshot, firstSnapshot)
        XCTAssertFalse(secondUnaffectedState.isLoading)
        XCTAssertNil(secondUnaffectedState.errorMessage)
        XCTAssertEqual(secondUnaffectedState.snapshot, secondSnapshot)

        await failureGate.fail()
        await failingRefresh.value

        let firstFailedState = await store.state(for: "chat-a")
        let secondStateAfterFailure = await store.state(for: "chat-b")
        XCTAssertFalse(firstFailedState.isLoading)
        XCTAssertEqual(firstFailedState.errorMessage, "usage refresh failed")
        XCTAssertEqual(firstFailedState.snapshot, firstSnapshot)
        XCTAssertFalse(secondStateAfterFailure.isLoading)
        XCTAssertNil(secondStateAfterFailure.errorMessage)
        XCTAssertEqual(secondStateAfterFailure.snapshot, secondSnapshot)
    }

    private func makeSnapshot(
        model: String,
        input: Int,
        output: Int,
        reasoning: Int,
        prompt: Int,
        completion: Int,
        total: Int,
        apiCalls: Int
    ) -> PrismUsageSnapshot {
        PrismUsageSnapshot(
            available: true,
            model: model,
            inputTokens: input,
            outputTokens: output,
            reasoningTokens: reasoning,
            promptTokens: prompt,
            completionTokens: completion,
            totalTokens: total,
            apiCalls: apiCalls
        )
    }
}

private enum UsageRefreshTestFailure: Error, LocalizedError, Sendable {
    case expected

    var errorDescription: String? {
        "usage refresh failed"
    }
}

private actor UsageRefreshGate {
    private typealias Outcome = Result<PrismUsageSnapshot, UsageRefreshTestFailure>

    private var hasEntered = false
    private var entryWaiters: [CheckedContinuation<Void, Never>] = []
    private var outcomeContinuation: CheckedContinuation<Outcome, Never>?
    private var pendingOutcome: Outcome?

    func wait() async throws -> PrismUsageSnapshot {
        hasEntered = true
        let waiters = entryWaiters
        entryWaiters.removeAll()
        waiters.forEach { $0.resume() }

        let outcome = await withCheckedContinuation { continuation in
            if let pendingOutcome {
                self.pendingOutcome = nil
                continuation.resume(returning: pendingOutcome)
            } else {
                outcomeContinuation = continuation
            }
        }
        return try outcome.get()
    }

    func waitUntilEntered() async {
        guard !hasEntered else { return }
        await withCheckedContinuation { continuation in
            entryWaiters.append(continuation)
        }
    }

    func succeed(_ snapshot: PrismUsageSnapshot) {
        complete(.success(snapshot))
    }

    func fail() {
        complete(.failure(.expected))
    }

    private func complete(_ outcome: Outcome) {
        guard let continuation = outcomeContinuation else {
            pendingOutcome = outcome
            return
        }
        outcomeContinuation = nil
        continuation.resume(returning: outcome)
    }
}
