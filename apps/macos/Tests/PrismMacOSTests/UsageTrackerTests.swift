import XCTest
@testable import PrismMacOS

final class UsageTrackerTests: XCTestCase {
    func testUsageCounterPresentationKeepsInputAndOutputSeparate() {
        let snapshot = PrismUsageSnapshot(
            available: true,
            model: "gpt-6-luna",
            inputTokens: 120,
            outputTokens: 30,
            reasoningTokens: 9,
            promptTokens: 129,
            completionTokens: 30,
            totalTokens: 159,
            apiCalls: 2
        )

        let presentation = PrismUsageCountersPresentation(snapshot: snapshot)

        XCTAssertEqual(presentation.inputTokens, "120")
        XCTAssertEqual(presentation.outputTokens, "30")
    }

    func testUsageDevelopmentNoticeIsLocalizedForEverySupportedLanguage() {
        XCTAssertEqual(
            PrismUsageCountersPresentation.developmentNotice(in: .russian),
            "Счётчик использования сейчас в разработке. Показатели могут быть неполными."
        )
        XCTAssertEqual(
            PrismUsageCountersPresentation.developmentNotice(in: .english),
            "Usage counters are currently in development. Values may be incomplete."
        )
        XCTAssertEqual(
            PrismUsageCountersPresentation.developmentNotice(in: .chinese),
            "用量计数器目前仍在开发中，数据可能不完整。"
        )
    }

    func testUsageSnapshotUsesLocalSessionAndDecodesCounters() async throws {
        let capture = UsageRPCRequestCapture()
        let service = PrismCoreServiceClient { request in
            await capture.set(request)
            return [
                "source": "local_runtime",
                "scope": "session",
                "available": true,
                "model": "gpt-6-luna",
                "input_tokens": 120,
                "output_tokens": 30,
                "reasoning_tokens": 9,
                "prompt_tokens": 129,
                "completion_tokens": 30,
                "total_tokens": 159,
                "api_calls": 2
            ]
        }

        let snapshot = try await service.usageSnapshot(
            storedSessionID: "stored-session",
            runtimeSessionID: "runtime-session"
        )
        let request = await capture.get()

        XCTAssertEqual(request?.method, "prism.usage.snapshot")
        XCTAssertEqual(request?.params["session_id"] as? String, "stored-session")
        XCTAssertEqual(request?.params["runtime_session_id"] as? String, "runtime-session")
        XCTAssertEqual(snapshot, PrismUsageSnapshot(
            available: true,
            model: "gpt-6-luna",
            inputTokens: 120,
            outputTokens: 30,
            reasoningTokens: 9,
            promptTokens: 129,
            completionTokens: 30,
            totalTokens: 159,
            apiCalls: 2
        ))
    }

    func testUsageSnapshotRejectsNonLocalSource() async {
        let service = PrismCoreServiceClient { _ in
            [
                "source": "account_portal",
                "scope": "session",
                "available": true,
                "model": "gpt-6-luna",
                "input_tokens": 1,
                "output_tokens": 1,
                "reasoning_tokens": 0,
                "prompt_tokens": 1,
                "completion_tokens": 1,
                "total_tokens": 2,
                "api_calls": 1
            ]
        }

        do {
            _ = try await service.usageSnapshot(
                storedSessionID: "stored-session",
                runtimeSessionID: "runtime-session"
            )
            XCTFail("A non-local usage source must not be shown as local tracking")
        } catch let error as PrismCoreServiceError {
            XCTAssertEqual(error, .invalidResponse("prism.usage.snapshot returned a non-local usage source"))
        } catch {
            XCTFail("Unexpected error: \(error)")
        }
    }

    @MainActor
    func testAppModelRefreshesUsageForTheSelectedConnectedSession() async {
        let domain = "PrismUsageTrackerTests-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: domain)!
        defer { preferences.removePersistentDomain(forName: domain) }
        let service = PrismCoreServiceClient { _ in
            [
                "source": "local_runtime",
                "scope": "session",
                "available": true,
                "model": "gpt-6-luna",
                "input_tokens": 120,
                "output_tokens": 30,
                "reasoning_tokens": 9,
                "prompt_tokens": 129,
                "completion_tokens": 30,
                "total_tokens": 159,
                "api_calls": 2
            ]
        }
        let model = PrismAppModel(service: service, preferences: preferences)
        model.sessions[0].storedID = "stored-session"
        model.sessions[0].runtimeID = "runtime-session"

        await model.refreshUsageSnapshot()

        XCTAssertEqual(model.usageSnapshot, PrismUsageSnapshot(
            available: true,
            model: "gpt-6-luna",
            inputTokens: 120,
            outputTokens: 30,
            reasoningTokens: 9,
            promptTokens: 129,
            completionTokens: 30,
            totalTokens: 159,
            apiCalls: 2
        ))
        XCTAssertNil(model.usageError)
    }
    @MainActor
    func testUsageRefreshFailureRetainsLastSuccessfulSnapshotAndShowsReadError() async {
        let domain = "PrismUsageTrackerTests-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: domain)!
        defer { preferences.removePersistentDomain(forName: domain) }
        let attempts = UsageSnapshotAttemptCounter()
        let service = PrismCoreServiceClient { request in
            guard request.method == "prism.usage.snapshot" else {
                XCTFail("Unexpected Gateway method: \\(request.method)")
                return [:]
            }
            guard await attempts.nextAttempt() == 1 else {
                throw PrismCoreServiceError.transport("usage refresh failed")
            }
            return [
                "source": "local_runtime",
                "scope": "session",
                "available": true,
                "model": "gpt-6-luna",
                "input_tokens": 120,
                "output_tokens": 30,
                "reasoning_tokens": 9,
                "prompt_tokens": 129,
                "completion_tokens": 30,
                "total_tokens": 159,
                "api_calls": 2
            ]
        }
        let model = PrismAppModel(service: service, preferences: preferences)
        model.sessions[0].storedID = "stored-session"
        model.sessions[0].runtimeID = "runtime-session"

        await model.refreshUsageSnapshot()
        XCTAssertTrue(model.usageSnapshot.available)
        XCTAssertNil(model.usageError)

        await model.refreshUsageSnapshot()
        for _ in 0..<100 {
            if model.usageError != nil { break }
            try? await Task.sleep(nanoseconds: 10_000_000)
        }

        XCTAssertNotNil(model.usageError)
        XCTAssertTrue(model.usageSnapshot.available)
        XCTAssertEqual(model.usageSnapshot.inputTokens, 120)
        XCTAssertEqual(model.usageSnapshot.outputTokens, 30)
        XCTAssertEqual(model.usageSnapshot.totalTokens, 159)
        let attemptCount = await attempts.count()
        XCTAssertEqual(attemptCount, 2)

        let presentation = PrismCommandCenterUsagePresentation(
            snapshot: model.usageSnapshot,
            hasReadError: model.usageError != nil,
            language: .russian
        )
        XCTAssertEqual(presentation.counters?.inputTokens, "120")
        XCTAssertEqual(presentation.counters?.outputTokens, "30")
        XCTAssertEqual(
            presentation.unavailableMessage,
            "Не удалось прочитать локальную статистику этой сессии."
        )
    }

    @MainActor
    func testCompletedModelTurnRefreshesLocalUsage() async {
        let domain = "PrismUsageTrackerTests-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: domain)!
        defer { preferences.removePersistentDomain(forName: domain) }
        let methods = UsageRPCMethodCapture()
        let service = PrismCoreServiceClient { request in
            await methods.append(request.method)
            switch request.method {
            case "prism.capabilities.list":
                return ["modes": [["mode_id": "universal", "capabilities": []]]]
            case "prism.execute":
                return ["status": "success", "final_answer": "Completed"]
            case "session.history":
                return ["count": 0, "messages": []]
            case "prism.usage.snapshot":
                return [
                    "source": "local_runtime",
                    "scope": "session",
                    "available": true,
                    "model": "gpt-6-luna",
                    "input_tokens": 7,
                    "output_tokens": 5,
                    "reasoning_tokens": 0,
                    "prompt_tokens": 7,
                    "completion_tokens": 5,
                    "total_tokens": 12,
                    "api_calls": 1
                ]
            default:
                XCTFail("Unexpected Gateway method: \\(request.method)")
                return [:]
            }
        }
        let model = PrismAppModel(service: service, preferences: preferences)
        model.sessions[0].storedID = "stored-session"
        model.sessions[0].runtimeID = "runtime-session"
        model.sendText = "Hello"

        model.submit()
        for _ in 0..<100 {
            if model.usageSnapshot.totalTokens == 12 { break }
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        let refreshed = await methods.contains("prism.usage.snapshot")

        XCTAssertFalse(model.isSending)
        XCTAssertEqual(model.resultStatus, .success)
        XCTAssertNil(model.errorText)
        XCTAssertTrue(refreshed, "A finished model turn must refresh its local usage snapshot")
        XCTAssertEqual(model.usageSnapshot.totalTokens, 12)
    }

    @MainActor
    func testFailedModelTurnRefreshesLocalUsage() async {
        let domain = "PrismUsageTrackerTests-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: domain)!
        defer { preferences.removePersistentDomain(forName: domain) }
        let methods = UsageRPCMethodCapture()
        let service = PrismCoreServiceClient { request in
            await methods.append(request.method)
            switch request.method {
            case "prism.capabilities.list":
                return ["modes": [["mode_id": "universal", "capabilities": []]]]
            case "prism.execute":
                throw PrismCoreServiceError.transport("execution failed")
            case "prism.usage.snapshot":
                return [
                    "source": "local_runtime",
                    "scope": "session",
                    "available": true,
                    "model": "gpt-6-luna",
                    "input_tokens": 7,
                    "output_tokens": 5,
                    "reasoning_tokens": 0,
                    "prompt_tokens": 7,
                    "completion_tokens": 5,
                    "total_tokens": 12,
                    "api_calls": 1
                ]
            default:
                XCTFail("Unexpected Gateway method: \\(request.method)")
                return [:]
            }
        }
        let model = PrismAppModel(service: service, preferences: preferences)
        model.sessions[0].storedID = "stored-session"
        model.sessions[0].runtimeID = "runtime-session"
        model.sendText = "Hello"

        model.submit()
        for _ in 0..<100 {
            if model.usageSnapshot.totalTokens == 12 { break }
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        let refreshed = await methods.contains("prism.usage.snapshot")
        for _ in 0..<100 {
            if !model.isSending { break }
            try? await Task.sleep(nanoseconds: 10_000_000)
        }

        XCTAssertFalse(model.isSending)
        XCTAssertEqual(model.resultStatus, .error)
        XCTAssertTrue(refreshed, "A failed model turn must refresh its local usage snapshot")
        XCTAssertEqual(model.usageSnapshot.totalTokens, 12)
    }

    func testCommandCenterUsagePresentationShowsDevelopmentNoticeWhenCountersAreUnavailable() {
        let presentation = PrismCommandCenterUsagePresentation(
            snapshot: .unavailable,
            hasReadError: false,
            language: .russian
        )

        XCTAssertEqual(
            presentation.developmentNotice,
            "Счётчик использования сейчас в разработке. Показатели могут быть неполными."
        )
        XCTAssertNil(presentation.counters)
        XCTAssertEqual(
            presentation.unavailableMessage,
            "После первого ответа нажмите «Обновить»."
        )
        XCTAssertEqual(presentation.refreshActionTitle, "Обновить счётчик")
        XCTAssertEqual(presentation.refreshButtonTitle, "Обновить")
        let chinesePresentation = PrismCommandCenterUsagePresentation(
            snapshot: .unavailable,
            hasReadError: false,
            language: .chinese
        )
        XCTAssertEqual(chinesePresentation.unavailableMessage, "收到首次回复后，请点击“刷新”。")
    }

    func testCommandCenterUsagePresentationShowsDevelopmentNoticeWithAvailableCounters() {
        let snapshot = PrismUsageSnapshot(
            available: true,
            model: "gpt-6-luna",
            inputTokens: 120,
            outputTokens: 30,
            reasoningTokens: 9,
            promptTokens: 129,
            completionTokens: 30,
            totalTokens: 159,
            apiCalls: 2
        )
        let presentation = PrismCommandCenterUsagePresentation(
            snapshot: snapshot,
            hasReadError: false,
            language: .russian
        )

        XCTAssertEqual(
            presentation.developmentNotice,
            "Счётчик использования сейчас в разработке. Показатели могут быть неполными."
        )
        XCTAssertEqual(presentation.counters?.inputTokens, "120")
        XCTAssertEqual(presentation.counters?.outputTokens, "30")
        XCTAssertNil(presentation.unavailableMessage)
        XCTAssertEqual(presentation.refreshActionTitle, "Обновить счётчик")
        XCTAssertEqual(presentation.refreshButtonTitle, "Обновить")
    }

    func testCommandCenterUsagePresentationShowsReadErrorAlongsideAvailableCounters() {
        let snapshot = PrismUsageSnapshot(
            available: true,
            model: "gpt-6-luna",
            inputTokens: 120,
            outputTokens: 30,
            reasoningTokens: 9,
            promptTokens: 129,
            completionTokens: 30,
            totalTokens: 159,
            apiCalls: 2
        )
        let presentation = PrismCommandCenterUsagePresentation(
            snapshot: snapshot,
            hasReadError: true,
            language: .russian
        )

        XCTAssertEqual(presentation.counters?.inputTokens, "120")
        XCTAssertEqual(presentation.counters?.outputTokens, "30")
        XCTAssertEqual(
            presentation.unavailableMessage,
            "Не удалось прочитать локальную статистику этой сессии."
        )
    }

    func testCommandCenterUsagePresentationKeepsReadErrorDistinctFromUnavailableCounters() {
        let presentation = PrismCommandCenterUsagePresentation(
            snapshot: .unavailable,
            hasReadError: true,
            language: .russian
        )

        XCTAssertEqual(
            presentation.unavailableMessage,
            "Не удалось прочитать локальную статистику этой сессии."
        )
        XCTAssertNotEqual(
            presentation.unavailableMessage,
            "Счётчик пока недоступен для этой сессии. После первого ответа запросите обновление."
        )
    }

    func testCommandCenterSectionIDsAreExactAndExcludeMaintenance() {
        XCTAssertEqual(
            PrismCommandCenterSectionID.allCases.map(\.rawValue),
            ["sessions", "actions", "memory", "system", "usage"]
        )
    }
}

private actor UsageRPCMethodCapture {
    private var methods: [String] = []

    func append(_ method: String) { methods.append(method) }
    func contains(_ method: String) -> Bool { methods.contains(method) }
}

private actor UsageRPCRequestCapture {
    private var request: PrismRPCRequest?

    func set(_ request: PrismRPCRequest) { self.request = request }
    func get() -> PrismRPCRequest? { request }
}

private actor UsageSnapshotAttemptCounter {
    private var attempts = 0

    func nextAttempt() -> Int {
        attempts += 1
        return attempts
    }

    func count() -> Int { attempts }
}
