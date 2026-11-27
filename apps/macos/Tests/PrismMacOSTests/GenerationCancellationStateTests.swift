import XCTest
@testable import PrismMacOS

final class GenerationCancellationStateTests: XCTestCase {
    func testUserCancellationTransitionsRunningToCancelledThenReady() {
        var state = GenerationCancellationState()

        state.beginGeneration()
        XCTAssertEqual(state.phase, .running)

        state.cancelByUser()
        XCTAssertEqual(state.phase, .cancelled)
        XCTAssertEqual(state.outcome, .userCancelled)

        state.returnToReady()
        XCTAssertEqual(state.phase, .ready)
        XCTAssertTrue(state.acceptsNextRequest)
        XCTAssertEqual(state.outcome, .userCancelled)

        state.beginGeneration()
        XCTAssertEqual(state.phase, .running)
    }

    func testUserCancellationUsesTheExactRequestedMessage() {
        var state = GenerationCancellationState()
        state.beginGeneration()
        state.cancelByUser()

        XCTAssertEqual(state.resultMessage, "Пользователя остановил генерацию ответа")
    }

    func testUserCancellationIsNotReportedAsAProviderError() {
        var state = GenerationCancellationState()
        state.beginGeneration()
        state.cancelByUser()

        XCTAssertFalse(state.outcome?.isError ?? true)
        XCTAssertNil(state.errorMessage)
        XCTAssertNotEqual(state.outcome, .providerError("Пользователя остановил генерацию ответа"))
    }

    @MainActor
    func testCancellationBeforeExecutePreventsDispatchAfterNotInterruptedResponse() async {
        let capabilitiesGate = GenerationExecutionGate()
        let requestLog = GenerationRPCRequestLog()
        let service = PrismCoreServiceClient { request in
            await requestLog.append(request)
            switch request.method {
            case "session.create":
                return ["session_id": "runtime-cancel-race", "stored_session_id": "stored-cancel-race"]
            case "prism.capabilities.list":
                await capabilitiesGate.waitUntilReleased()
                let modes: [[String: Any]] = CoreModeID.allCases.map { mode in
                    ["mode_id": mode.coreModeID, "capabilities": [String]()]
                }
                return ["modes": modes]
            case "session.interrupt":
                return ["status": "not_interrupted", "interrupted": false]
            case "prism.execute":
                return ["status": "success", "final_answer": "must not be sent"]
            case "session.history":
                return ["count": 0, "messages": []]
            case "prism.usage.snapshot":
                return [
                    "source": "local_runtime", "scope": "session", "available": false, "model": "",
                    "input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0,
                    "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "api_calls": 0
                ]
            default:
                XCTFail("Unexpected RPC method: \\(request.method)")
                return [:]
            }
        }
        let suiteName = "PrismCancelBeforeExecute-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let model = PrismAppModel(service: service, preferences: preferences)
        model.sendText = "cancel before execution"
        model.submit()
        await capabilitiesGate.waitUntilEntered()

        XCTAssertTrue(model.canCancelExecution)
        model.cancelCurrentExecution()
        for _ in 0..<200 where model.isCancelling {
            try? await Task.sleep(nanoseconds: 5_000_000)
        }
        await capabilitiesGate.release()
        for _ in 0..<200 where model.isSending {
            try? await Task.sleep(nanoseconds: 5_000_000)
        }

        let requests = await requestLog.all()
        XCTAssertFalse(requests.contains { $0.method == "prism.execute" })
        XCTAssertEqual(model.resultStatus, .cancelled)
    }

    @MainActor
    func testCancellationBeforeExecutePreventsDispatchWhenInterruptCannotBeConfirmed() async {
        let capabilitiesGate = GenerationExecutionGate()
        let requestLog = GenerationRPCRequestLog()
        let service = PrismCoreServiceClient { request in
            await requestLog.append(request)
            switch request.method {
            case "session.create":
                return ["session_id": "runtime-cancel-error", "stored_session_id": "stored-cancel-error"]
            case "prism.capabilities.list":
                await capabilitiesGate.waitUntilReleased()
                let modes: [[String: Any]] = CoreModeID.allCases.map { mode in
                    ["mode_id": mode.coreModeID, "capabilities": [String]()]
                }
                return ["modes": modes]
            case "session.interrupt":
                throw PrismCoreServiceError.transport("interrupt unavailable")
            case "prism.execute":
                return ["status": "success", "final_answer": "must not be sent"]
            case "session.history":
                return ["count": 0, "messages": []]
            case "prism.usage.snapshot":
                return [
                    "source": "local_runtime", "scope": "session", "available": false, "model": "",
                    "input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0,
                    "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "api_calls": 0
                ]
            default:
                XCTFail("Unexpected RPC method: \\(request.method)")
                return [:]
            }
        }
        let suiteName = "PrismCancelBeforeExecuteError-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let model = PrismAppModel(service: service, preferences: preferences)
        model.sendText = "cancel before execution"
        model.submit()
        await capabilitiesGate.waitUntilEntered()

        XCTAssertTrue(model.canCancelExecution)
        model.cancelCurrentExecution()
        for _ in 0..<200 where model.isCancelling {
            try? await Task.sleep(nanoseconds: 5_000_000)
        }
        await capabilitiesGate.release()
        for _ in 0..<200 where model.isSending {
            try? await Task.sleep(nanoseconds: 5_000_000)
        }

        let requests = await requestLog.all()
        XCTAssertFalse(requests.contains { $0.method == "prism.execute" })
        XCTAssertEqual(model.resultStatus, .cancelled)
    }

    func testProviderFailureRemainsDistinctFromUserCancellation() {
        let providerMessage = "Provider unavailable"
        var state = GenerationCancellationState()
        state.beginGeneration()
        state.finishWithProviderError(providerMessage)

        XCTAssertEqual(state.phase, .failed)
        XCTAssertEqual(state.outcome, .providerError(providerMessage))
        XCTAssertEqual(state.resultMessage, providerMessage)
        XCTAssertEqual(state.errorMessage, providerMessage)
        XCTAssertTrue(state.outcome?.isError ?? false)
    }
}

private actor GenerationExecutionGate {
    private var hasEntered = false
    private var isReleased = false
    private var entryWaiters: [CheckedContinuation<Void, Never>] = []
    private var releaseWaiters: [CheckedContinuation<Void, Never>] = []

    func waitUntilEntered() async {
        guard !hasEntered else { return }
        await withCheckedContinuation { continuation in
            entryWaiters.append(continuation)
        }
    }

    func waitUntilReleased() async {
        hasEntered = true
        let waiters = entryWaiters
        entryWaiters.removeAll()
        waiters.forEach { $0.resume() }
        guard !isReleased else { return }
        await withCheckedContinuation { continuation in
            releaseWaiters.append(continuation)
        }
    }

    func release() {
        isReleased = true
        let waiters = releaseWaiters
        releaseWaiters.removeAll()
        waiters.forEach { $0.resume() }
    }
}

private actor GenerationRPCRequestLog {
    private var requests: [PrismRPCRequest] = []

    func append(_ request: PrismRPCRequest) { requests.append(request) }
    func all() -> [PrismRPCRequest] { requests }
}
