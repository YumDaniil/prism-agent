import XCTest
@testable import PrismMacOS

/// Regression for the 0.1.5.1 blocker: after a restart the model catalog was
/// empty and the first send failed with `provider_error`, because a single
/// `prism.model.catalog` answer was treated as final while Core was still
/// starting its provider route (and its model cache is per process).
@MainActor
final class CatalogStartupRaceTests: XCTestCase {
    private final class AttemptCounter: @unchecked Sendable {
        private let lock = NSLock()
        private var count = 0
        func next() -> Int {
            lock.lock()
            defer { lock.unlock() }
            count += 1
            return count
        }
        var value: Int {
            lock.lock()
            defer { lock.unlock() }
            return count
        }
    }

    private actor Gate {
        private var opened = false
        private var entered = false
        private var waiters: [CheckedContinuation<Void, Never>] = []

        func markEntered() { entered = true }
        var hasEntered: Bool { entered }

        func wait() async {
            if opened { return }
            await withCheckedContinuation { continuation in
                waiters.append(continuation)
            }
        }

        func open() {
            opened = true
            waiters.forEach { $0.resume() }
            waiters.removeAll()
        }
    }

    private func emptyCatalogPayload() -> [String: Any] {
        [
            "provider": "openrouter",
            "model": "",
            "providers": [[
                "slug": "openrouter",
                "name": "OpenRouter",
                "models": [String](),
                "authenticated": true,
                "is_current": false
            ]]
        ]
    }

    private func fullCatalogPayload(model: String = "openai/gpt-5.1") -> [String: Any] {
        [
            "provider": "openrouter",
            "model": model,
            "providers": [[
                "slug": "openrouter",
                "name": "OpenRouter",
                "models": [model],
                "authenticated": true,
                "is_current": true
            ]]
        ]
    }

    private func capabilitiesPayload() -> [String: Any] {
        ["modes": [["mode_id": "universal", "capabilities": ["file_read"]]]]
    }

    private func makePreferences() -> UserDefaults {
        let suite = "CatalogStartupRace-" + UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defaults.removePersistentDomain(forName: suite)
        return defaults
    }

    private func makeModel(handler: @escaping PrismCoreServiceClient.RPCHandler) -> PrismAppModel {
        let model = PrismAppModel(
            service: PrismCoreServiceClient(handler: handler),
            preferences: makePreferences(),
            isUIPreview: true
        )
        model.catalogRetrySleep = { _ in }
        return model
    }

    // MARK: - Policy

    func testEmptyProviderListIsNotUsable() {
        XCTAssertFalse(PrismModelCatalogStartupPolicy.isUsable(.empty, providerID: "openrouter"))
        XCTAssertFalse(PrismModelCatalogStartupPolicy.isUsable(.empty, providerID: nil))
    }

    func testProviderWithoutModelsIsNotUsable() throws {
        let catalog = try PrismModelCatalog(payload: emptyCatalogPayload())
        XCTAssertEqual(catalog.providers.count, 1)
        XCTAssertFalse(PrismModelCatalogStartupPolicy.isUsable(catalog, providerID: "openrouter"))
        XCTAssertFalse(PrismModelCatalogStartupPolicy.isUsable(catalog, providerID: nil))
    }

    func testCatalogWithModelsIsUsableOnlyForThatProvider() throws {
        let catalog = try PrismModelCatalog(payload: fullCatalogPayload())
        XCTAssertTrue(PrismModelCatalogStartupPolicy.isUsable(catalog, providerID: "openrouter"))
        XCTAssertTrue(PrismModelCatalogStartupPolicy.isUsable(catalog, providerID: nil))
        XCTAssertFalse(PrismModelCatalogStartupPolicy.isUsable(catalog, providerID: "deepseek"))
    }

    func testRetryBudgetAndDelays() {
        let empty = PrismModelCatalog.empty
        XCTAssertEqual(
            PrismModelCatalogStartupPolicy.decision(attempt: 1, catalog: empty, providerID: "openrouter"),
            .retry(after: PrismModelCatalogStartupPolicy.retryDelays[0])
        )
        XCTAssertEqual(
            PrismModelCatalogStartupPolicy.decision(
                attempt: PrismModelCatalogStartupPolicy.maxAttempts,
                catalog: empty,
                providerID: "openrouter"
            ),
            .giveUp
        )
    }

    func testPreferredModelFallsBackToTheFirstModelOfTheProvider() throws {
        let catalog = try PrismModelCatalog(payload: fullCatalogPayload())
        let preferred = PrismModelCatalogStartupPolicy.preferredModel(in: catalog, providerID: "openrouter")
        XCTAssertEqual(preferred?.providerID, "openrouter")
        XCTAssertEqual(preferred?.modelID, "openai/gpt-5.1")
    }

    // MARK: - Loader

    func testLoaderRetriesUntilTheCatalogListsModels() async {
        var attempts = 0
        let loader = PrismModelCatalogStartupLoader(
            providerID: { "openrouter" },
            load: { _ in
                attempts += 1
                return attempts < 3
                    ? try PrismModelCatalog(payload: self.emptyCatalogPayload())
                    : try PrismModelCatalog(payload: self.fullCatalogPayload())
            },
            sleep: { _ in }
        )

        let outcome = await loader.run()

        XCTAssertEqual(outcome.attempts, 3)
        XCTAssertEqual(outcome.catalog.providers.first?.models, ["openai/gpt-5.1"])
        XCTAssertNil(outcome.lastError)
    }

    func testLoaderStopsAtTheBudgetWhenCoreKeepsAnsweringEmpty() async {
        var attempts = 0
        let loader = PrismModelCatalogStartupLoader(
            providerID: { "openrouter" },
            load: { _ in
                attempts += 1
                return try PrismModelCatalog(payload: self.emptyCatalogPayload())
            },
            sleep: { _ in }
        )

        let outcome = await loader.run()

        XCTAssertEqual(attempts, PrismModelCatalogStartupPolicy.maxAttempts)
        XCTAssertEqual(outcome.attempts, attempts)
        XCTAssertNotNil(outcome.lastError)
    }

    func testLoaderReportsTransportFailureButKeepsTrying() async {
        var attempts = 0
        let loader = PrismModelCatalogStartupLoader(
            providerID: { "openrouter" },
            load: { _ in
                attempts += 1
                throw PrismCoreServiceError.transport("socket closed")
            },
            sleep: { _ in }
        )

        let outcome = await loader.run()

        XCTAssertEqual(attempts, PrismModelCatalogStartupPolicy.maxAttempts)
        XCTAssertTrue(outcome.lastError?.contains("socket closed") ?? false)
    }

    // MARK: - App model

    func testStartupLoadRecoversAnEmptyFirstAnswer() async throws {
        let counter = AttemptCounter()
        let model = makeModel { request in
            switch request.method {
            case "prism.model.catalog":
                let attempt = counter.next()
                return attempt < 3 ? self.emptyCatalogPayload() : self.fullCatalogPayload()
            default:
                return self.capabilitiesPayload()
            }
        }

        let loaded = await model.ensureModelCatalogLoaded(providerID: "openrouter", reason: "test")

        XCTAssertTrue(loaded)
        XCTAssertEqual(model.modelCatalogStartupAttempts, 3)
        XCTAssertEqual(model.modelCatalog.providers.first?.models, ["openai/gpt-5.1"])
        XCTAssertNil(model.modelCatalogError)
        XCTAssertEqual(counter.value, 3)
    }

    func testStartupLoadGivesUpWithADiagnosticWhenCoreNeverListsModels() async throws {
        let model = makeModel { request in
            request.method == "prism.model.catalog" ? self.emptyCatalogPayload() : self.capabilitiesPayload()
        }

        let loaded = await model.ensureModelCatalogLoaded(providerID: "openrouter", reason: "test")

        XCTAssertFalse(loaded)
        XCTAssertEqual(model.modelCatalogStartupAttempts, PrismModelCatalogStartupPolicy.maxAttempts)
        XCTAssertFalse(model.diagnostics.isEmpty)
        XCTAssertEqual(model.diagnostics.first?.stage, PrismProviderActivationStage.modelCatalog.rawValue)
    }

    func testStartupLoadSkipsWorkWhenNoProviderIsConfigured() async throws {
        final class Counter: @unchecked Sendable {
            private let lock = NSLock()
            private(set) var value = 0
            func bump() { lock.lock(); value += 1; lock.unlock() }
        }
        let counter = Counter()
        let model = makeModel { _ in
            counter.bump()
            return self.capabilitiesPayload()
        }

        let loaded = await model.ensureModelCatalogLoaded(reason: "test")

        XCTAssertFalse(loaded)
        XCTAssertEqual(counter.value, 0)
    }

    /// The catalog answer that crosses a Core restart belongs to the previous
    /// process; accepting it would re-create the empty-picker blocker.
    func testCatalogAnswerFromThePreviousCoreIsDiscarded() async throws {
        let gate = Gate()
        let model = makeModel { request in
            switch request.method {
            case "prism.model.catalog":
                await gate.markEntered()
                await gate.wait()
                return self.fullCatalogPayload()
            default:
                return self.capabilitiesPayload()
            }
        }

        let refresh = Task { await model.refreshModelCatalog(refresh: true) }
        let deadline = Date().addingTimeInterval(2)
        var entered = await gate.hasEntered
        while !entered, Date() < deadline {
            await Task.yield()
            try await Task.sleep(nanoseconds: 1_000_000)
            entered = await gate.hasEntered
        }
        XCTAssertTrue(entered, "the catalog request never started")

        try await model.reconnectToCore()
        XCTAssertTrue(model.modelCatalog.providers.isEmpty)

        await gate.open()
        _ = await refresh.value

        XCTAssertTrue(
            model.modelCatalog.providers.isEmpty,
            "a catalog from the previous Core process must not be published"
        )
    }

    func testReconnectClearsTheCatalogBeforeTheNewCoreAnswers() async throws {
        let model = makeModel { request in
            request.method == "prism.model.catalog" ? self.fullCatalogPayload() : self.capabilitiesPayload()
        }
        _ = await model.refreshModelCatalog(refresh: true)
        XCTAssertFalse(model.modelCatalog.providers.isEmpty)

        try await model.reconnectToCore()

        XCTAssertTrue(model.modelCatalog.providers.isEmpty)
        XCTAssertNil(model.modelCatalogError)
        XCTAssertFalse(model.isRefreshingModelCatalog)
    }
}

private extension PrismModelCatalog {
    /// Test helper mirroring the wire payload the service decodes.
    init(payload: [String: Any]) throws {
        let data = try JSONSerialization.data(withJSONObject: payload)
        struct Wire: Decodable {
            struct Provider: Decodable {
                let slug: String
                let name: String
                let models: [String]
                let isCurrent: Bool?
            }
            let provider: String
            let model: String
            let providers: [Provider]
        }
        let wire = try JSONDecoder().decode(Wire.self, from: data)
        self.init(
            currentProvider: wire.provider,
            currentModel: wire.model,
            providers: wire.providers.map {
                PrismModelProvider(id: $0.slug, name: $0.name, models: $0.models, isCurrent: $0.isCurrent ?? false)
            }
        )
    }
}
