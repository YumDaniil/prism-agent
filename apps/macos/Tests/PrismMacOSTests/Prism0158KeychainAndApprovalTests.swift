import Security
import XCTest
@testable import PrismMacOS

// MARK: - Fixtures

#if PRISM_PRIVATE_BETA
/// A stand-in for the system Keychain: every read sleeps, and the test can see
/// whether the call happened on the main thread.
private final class BlockingKeychainStore: PrismProviderCredentialStore, @unchecked Sendable {
    var blocksOnUserInteraction = true
    var delay: TimeInterval
    var failure: PrismKeychainAccessError?
    var storedValues: [String: String]
    private let lock = NSLock()
    private var calls = 0
    private var mainThreadCall = false

    init(delay: TimeInterval = 0, failure: PrismKeychainAccessError? = nil, storedValues: [String: String] = [:]) {
        self.delay = delay
        self.failure = failure
        self.storedValues = storedValues
    }

    var loadCalls: Int {
        lock.lock()
        defer { lock.unlock() }
        return calls
    }

    var sawMainThread: Bool {
        lock.lock()
        defer { lock.unlock() }
        return mainThreadCall
    }

    func loadAPIKey(for providerID: String) throws -> String? {
        lock.lock()
        calls += 1
        if Thread.isMainThread { mainThreadCall = true }
        let failure = self.failure
        let value = storedValues[providerID]
        lock.unlock()

        if delay > 0 { Thread.sleep(forTimeInterval: delay) }
        if let failure { throw PrismProviderKeychainError.status(failure.osStatus) }
        return value
    }

    func saveAPIKey(_ secret: String, for providerID: String) throws {
        lock.lock()
        storedValues[providerID] = secret
        lock.unlock()
    }

    func deleteAPIKey(for providerID: String) throws {
        lock.lock()
        storedValues.removeValue(forKey: providerID)
        lock.unlock()
    }
}

private extension PrismKeychainAccessError {
    var osStatus: OSStatus {
        switch self {
        case .accessDenied: return errSecInteractionNotAllowed
        case .timedOut: return errSecInternalError
        case .unavailable(let status): return status
        case .unreadableValue: return errSecDecode
        }
    }
}

/// A priming store used where the AppModel only needs the report.
private final class ScriptedPrimingStore: PrismProviderCredentialStore,
                                          PrismProviderCredentialPriming,
                                          @unchecked Sendable {
    var blocksOnUserInteraction = true
    var values: [String: String] = [:]
    var failure: PrismKeychainAccessError?
    var primeDelay: TimeInterval = 0
    private let lock = NSLock()
    private var calls = 0
    private var didPrime = false

    var primeCalls: Int {
        lock.lock()
        defer { lock.unlock() }
        return calls
    }

    var isPrimed: Bool {
        lock.lock()
        defer { lock.unlock() }
        return didPrime
    }

    func loadAPIKey(for providerID: String) throws -> String? {
        guard isPrimed else { return nil }
        return values[providerID]
    }

    func saveAPIKey(_ secret: String, for providerID: String) throws {
        values[providerID] = secret
    }

    func deleteAPIKey(for providerID: String) throws {
        values.removeValue(forKey: providerID)
    }

    @discardableResult
    func prime(providerIDs: [String], timeout: TimeInterval) async -> PrismKeychainLoadReport {
        lock.lock()
        calls += 1
        let failure = self.failure
        lock.unlock()
        if primeDelay > 0 {
            try? await Task.sleep(nanoseconds: UInt64(primeDelay * 1_000_000_000))
        }
        var report = PrismKeychainLoadReport()
        if let failure {
            for providerID in providerIDs { report.failures[providerID] = failure }
        } else {
            for providerID in providerIDs {
                if let value = values[providerID], !value.isEmpty {
                    report.keys[providerID] = value
                }
            }
        }
        lock.lock()
        didPrime = true
        lock.unlock()
        return report
    }
}
#endif

private final class ApprovalWindowSpy: PrismAppWindowActivating {
    private(set) var calls = 0
    var failure: PrismWindowActivationError?

    func bringPrismWindowForward() throws {
        calls += 1
        if let failure { throw failure }
    }
}

private func unavailableUsageSnapshot() -> [String: Any] {
    [
        "source": "local_runtime",
        "scope": "session",
        "available": false,
        "model": "",
        "input_tokens": 0,
        "output_tokens": 0,
        "reasoning_tokens": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "api_calls": 0
    ]
}

private func approvalService(
    requestID: String,
    onChoice: @escaping @Sendable (String?) async -> Void
) -> PrismCoreServiceClient {
    PrismCoreServiceClient { request in
        switch request.method {
        case "session.create":
            return ["session_id": "runtime-approval", "stored_session_id": "stored-approval"]
        case "prism.capabilities.list":
            return ["modes": [[
                "mode_id": "automation",
                "capabilities": ["terminal_execute", "file_read"]
            ]]]
        case "prism.execute":
            let response = await request.respondToServerRequest(
                id: requestID,
                method: "approval",
                params: [
                    "session_id": "runtime-approval",
                    "request_id": "request-\(requestID)",
                    "command": "printf approval",
                    "description": "Run a terminal command",
                    "choices": ["once", "deny"],
                    "tool_name": "terminal_execute"
                ]
            )
            await onChoice(response?["choice"] as? String)
            return ["status": "success", "final_answer": "Approval handled"]
        case "session.history":
            return ["count": 0, "messages": []]
        case "prism.usage.snapshot":
            return unavailableUsageSnapshot()
        default:
            return [:]
        }
    }
}

// MARK: - Keychain

#if PRISM_PRIVATE_BETA
@MainActor
final class Prism0158KeychainTests: XCTestCase {
    func testCachedStoreNeverReadsTheKeychainBeforePrime() throws {
        let backing = BlockingKeychainStore(delay: 0.5, storedValues: ["openrouter": "sk-live"])
        let store = PrismCachingProviderCredentialStore(backing: backing)

        let started = Date()
        XCTAssertNil(try store.loadAPIKey(for: "openrouter"))
        XCTAssertLessThan(Date().timeIntervalSince(started), 0.2)
        XCTAssertEqual(backing.loadCalls, 0)
        XCTAssertFalse(store.isPrimed)
    }

    func testPrimeReadsOffMainThreadAndCachesValues() async throws {
        let backing = BlockingKeychainStore(storedValues: [
            "openrouter": "sk-live",
            "deepseek": "sk-deep"
        ])
        let store = PrismCachingProviderCredentialStore(backing: backing)

        let report = await store.prime(providerIDs: ["openrouter", "deepseek", "missing"], timeout: 2)

        XCTAssertEqual(report.savedProviderIDs, ["openrouter", "deepseek"])
        XCTAssertTrue(report.failures.isEmpty)
        XCTAssertFalse(backing.sawMainThread)
        XCTAssertTrue(store.isPrimed)
        XCTAssertEqual(try store.loadAPIKey(for: "openrouter"), "sk-live")
        XCTAssertEqual(try store.loadAPIKey(for: "deepseek"), "sk-deep")
        XCTAssertNil(try store.loadAPIKey(for: "missing"))
    }

    func testPrimeReportsTimeoutInsteadOfBlockingTheCaller() async {
        let backing = BlockingKeychainStore(delay: 1.0, storedValues: ["openrouter": "sk-live"])
        let store = PrismCachingProviderCredentialStore(backing: backing)

        let started = Date()
        let report = await store.prime(providerIDs: ["openrouter"], timeout: 0.1)
        let elapsed = Date().timeIntervalSince(started)

        XCTAssertEqual(report.failures["openrouter"], .timedOut)
        XCTAssertLessThan(elapsed, 1.0)
        XCTAssertTrue(store.isPrimed)
        XCTAssertNil(try? store.loadAPIKey(for: "openrouter"))
    }

    func testPrimeMapsInteractionNotAllowedToAccessDenied() async {
        let backing = BlockingKeychainStore(failure: .accessDenied)
        let store = PrismCachingProviderCredentialStore(backing: backing)

        let report = await store.prime(providerIDs: ["openrouter"], timeout: 1)

        XCTAssertEqual(report.failures["openrouter"], .accessDenied)
        XCTAssertEqual(report.firstAccessError, .accessDenied)
        XCTAssertTrue(report.firstAccessError?.isAccessProblem == true)
    }

    func testFactoryWrapsOnlyStoresThatCanBlock() throws {
        let blocking = BlockingKeychainStore(storedValues: ["openrouter": "sk-live"])
        let wrapped = PrismProviderCredentialStoreFactory.make(
            isUIPreview: false,
            keychainStore: { blocking },
            inMemoryStore: { InMemoryPrismProviderCredentialStore() }
        )
        XCTAssertTrue(wrapped is PrismCachingProviderCredentialStore)
        XCTAssertNil(try wrapped.loadAPIKey(for: "openrouter"))
        XCTAssertEqual(blocking.loadCalls, 0)

        let inMemory = InMemoryPrismProviderCredentialStore()
        let transparent = PrismProviderCredentialStoreFactory.make(
            isUIPreview: false,
            keychainStore: { inMemory },
            inMemoryStore: { InMemoryPrismProviderCredentialStore() }
        )
        XCTAssertFalse(transparent is PrismCachingProviderCredentialStore)
    }

    func testAppModelShowsKeychainPromptAndRetryRecovers() async {
        let suiteName = "PrismKeychainPrompt-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }

        let store = ScriptedPrimingStore()
        store.failure = .accessDenied
        let model = PrismAppModel(
            service: PrismCoreServiceClient { _ in [:] },
            preferences: preferences,
            distribution: PrismDistributionConfiguration(
                channel: "private-beta",
                enabledPrivateBetaProviderIDs: ["openrouter"]
            ),
            providerCredentialStore: store,
            isUIPreview: true
        )

        await model.prepareProviderCredentialsAtLaunch()

        XCTAssertEqual(model.keychainAccessState, .accessDenied)
        XCTAssertEqual(model.keychainAccessFailure, .accessDenied)
        XCTAssertTrue(model.isKeychainAccessPromptPresented)
        XCTAssertEqual(store.primeCalls, 1)

        store.failure = nil
        store.values["openrouter"] = "sk-recovered"
        await model.retryKeychainAccess()

        XCTAssertEqual(model.keychainAccessState, .ready)
        XCTAssertNil(model.keychainAccessFailure)
        XCTAssertFalse(model.isKeychainAccessPromptPresented)
        XCTAssertEqual(store.primeCalls, 2)
        XCTAssertTrue(model.providerSetup.hasStoredKey(for: "openrouter"))
    }

    func testAppModelReportsLoadingWhilePrimeIsRunning() async {
        let suiteName = "PrismKeychainLoading-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }

        let store = ScriptedPrimingStore()
        store.primeDelay = 0.25
        store.values["openrouter"] = "sk-live"
        let model = PrismAppModel(
            service: PrismCoreServiceClient { _ in [:] },
            preferences: preferences,
            distribution: PrismDistributionConfiguration(
                channel: "private-beta",
                enabledPrivateBetaProviderIDs: ["openrouter"]
            ),
            providerCredentialStore: store,
            isUIPreview: true
        )

        let task = Task { await model.prepareProviderCredentialsAtLaunch() }
        try? await Task.sleep(nanoseconds: 50_000_000)
        XCTAssertEqual(model.keychainAccessState, .loading)
        await task.value
        XCTAssertEqual(model.keychainAccessState, .ready)
    }

    func testProviderSetupInitDoesNotWaitForTheKeychain() {
        let suiteName = "PrismSetupInit-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let backing = BlockingKeychainStore(delay: 1.0, storedValues: ["openrouter": "sk-live"])
        let store = PrismCachingProviderCredentialStore(backing: backing)

        let started = Date()
        let controller = PrismProviderSetupController(
            distribution: PrismDistributionConfiguration(
                channel: "private-beta",
                enabledPrivateBetaProviderIDs: ["openrouter"]
            ),
            preferences: preferences,
            credentialStore: store
        )
        let elapsed = Date().timeIntervalSince(started)

        XCTAssertLessThan(elapsed, 0.3)
        XCTAssertEqual(backing.loadCalls, 0)
        XCTAssertFalse(controller.hasAnyStoredKey)
    }

    func testProviderSettingsInitDoesNotWaitForTheKeychain() {
        let suiteName = "PrismSettingsInit-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let backing = BlockingKeychainStore(delay: 1.0, storedValues: ["openrouter": "sk-live"])
        let store = PrismCachingProviderCredentialStore(backing: backing)

        let started = Date()
        let settings = PrivateBetaProviderSettingsModel(
            distribution: PrismDistributionConfiguration(
                channel: "private-beta",
                enabledPrivateBetaProviderIDs: ["openrouter"]
            ),
            preferences: preferences,
            credentialStore: store
        )
        let elapsed = Date().timeIntervalSince(started)

        XCTAssertLessThan(elapsed, 0.3)
        XCTAssertEqual(backing.loadCalls, 0)
        XCTAssertFalse(settings.hasSavedAPIKey(providerID: "openrouter"))
    }

    func testKeychainPromptCopyMatchesTheRequiredRussianText() {
        let copy = PrismKeychainAccessCopy(language: .russian)
        XCTAssertEqual(copy.promptTitle, "Разрешите доступ к Связке ключей")
        XCTAssertEqual(copy.retry, "Повторить")
        XCTAssertEqual(copy.loading, "Проверяем доступ к Связке ключей…")
        XCTAssertTrue(copy.promptMessage.contains("Связке ключей"))
    }
}
#endif

// MARK: - Approval

@MainActor
final class Prism0158ApprovalTests: XCTestCase {
    func testApprovalPolicyWaitsThreeMinutes() {
        XCTAssertEqual(PrismApprovalPolicy.timeoutSeconds, 180)
        let copy = PrismApprovalCopy(language: .russian)
        XCTAssertEqual(copy.timedOut, "Время подтверждения истекло")
        XCTAssertEqual(copy.showAgain, "Показать снова")
        XCTAssertEqual(
            copy.deliveryFailure(reason: "нет окна"),
            "Не удалось показать запрос на подтверждение: нет окна"
        )
    }

    func testApprovalBringsTheWindowForward() async throws {
        let suiteName = "PrismApprovalActivation-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let spy = ApprovalWindowSpy()
        let service = approvalService(requestID: "server-activation") { _ in }
        let model = PrismAppModel(service: service, preferences: preferences)
        model.approvalWindowActivator = spy
        model.approvalTimeoutSeconds = 5
        model.select(mode: .automation)
        model.sendText = "Run"
        model.submit()

        for _ in 0..<200 where model.approvalRequests.isEmpty {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }

        XCTAssertEqual(model.approvalRequests.first?.serverRequestID, "server-activation")
        XCTAssertTrue(model.showApproval)
        XCTAssertEqual(spy.calls, 1)
        XCTAssertTrue(model.approvalNotices.isEmpty)

        model.respondToApproval(serverRequestID: "server-activation", choice: .deny)
    }

    func testApprovalTimeoutDeniesAndShowsTheChatNotice() async throws {
        let suiteName = "PrismApprovalTimeout-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let spy = ApprovalWindowSpy()
        let recorder = ApprovalChoiceRecorder()
        let service = approvalService(requestID: "server-timeout") { choice in
            await recorder.record(choice)
        }
        let model = PrismAppModel(service: service, preferences: preferences)
        model.approvalWindowActivator = spy
        model.approvalTimeoutSeconds = 0.1
        model.select(mode: .automation)
        model.sendText = "Run"
        model.submit()

        for _ in 0..<200 where model.approvalRequests.isEmpty {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        for _ in 0..<300 where model.approvalNotices.isEmpty {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }

        let notice = try XCTUnwrap(model.approvalNotices.first)
        XCTAssertEqual(notice.message, "Время подтверждения истекло")
        XCTAssertEqual(notice.kind, .timedOut)
        XCTAssertFalse(model.showApproval)
        XCTAssertTrue(model.approvalRequests.isEmpty)

        var choice = await recorder.value()
        for _ in 0..<200 where choice == nil {
            try? await Task.sleep(nanoseconds: 10_000_000)
            choice = await recorder.value()
        }
        XCTAssertEqual(choice, "deny")
    }

    func testShowAgainReopensATimedOutRequestReadOnly() async throws {
        let suiteName = "PrismApprovalShowAgain-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let spy = ApprovalWindowSpy()
        let service = approvalService(requestID: "server-reopen") { _ in }
        let model = PrismAppModel(service: service, preferences: preferences)
        model.approvalWindowActivator = spy
        model.approvalTimeoutSeconds = 0.1
        model.select(mode: .automation)
        model.sendText = "Run"
        model.submit()

        for _ in 0..<300 where model.approvalNotices.isEmpty {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }

        let notice = try XCTUnwrap(model.approvalNotices.first)
        model.showApprovalAgain(noticeID: notice.id)

        XCTAssertEqual(model.approvalPreviewRequest?.serverRequestID, "server-reopen")
        XCTAssertTrue(model.showApproval)
        XCTAssertEqual(spy.calls, 2)
        XCTAssertTrue(model.approvalRequests.isEmpty)

        model.dismissApprovalPreview()
        XCTAssertNil(model.approvalPreviewRequest)
        XCTAssertFalse(model.showApproval)
    }

    func testDeliveryFailureShowsReasonAndRetryClearsIt() async throws {
        let suiteName = "PrismApprovalDelivery-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let spy = ApprovalWindowSpy()
        spy.failure = .noWindow
        let service = approvalService(requestID: "server-delivery") { _ in }
        let model = PrismAppModel(service: service, preferences: preferences)
        model.approvalWindowActivator = spy
        model.approvalTimeoutSeconds = 5
        model.select(mode: .automation)
        model.sendText = "Run"
        model.submit()

        for _ in 0..<200 where model.approvalRequests.isEmpty {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }

        let notice = try XCTUnwrap(model.approvalNotices.first)
        XCTAssertEqual(
            notice.message,
            "Не удалось показать запрос на подтверждение: окно приложения не найдено"
        )
        XCTAssertTrue(notice.kind.isDeliveryFailure)
        XCTAssertTrue(model.showApproval)
        XCTAssertEqual(model.approvalRequests.count, 1)

        spy.failure = nil
        model.showApprovalAgain(noticeID: notice.id)

        XCTAssertTrue(model.approvalNotices.isEmpty)
        XCTAssertEqual(spy.calls, 2)
        XCTAssertEqual(model.approvalRequests.count, 1)

        model.respondToApproval(serverRequestID: "server-delivery", choice: .deny)
    }
}

private actor ApprovalChoiceRecorder {
    private var choice: String?

    func record(_ value: String?) {
        choice = value
    }

    func value() -> String? { choice }
}
