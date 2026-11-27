import Foundation

/// Launch-time model catalog policy.
///
/// The catalog used to be loaded exactly once while Core was still coming up.
/// A cold Core answers `prism.model.catalog` with an empty provider list (the
/// per-process model cache is empty until something refreshes it), the answer
/// was accepted as final, and the model picker stayed empty until the user
/// pressed «Обновить список». Sending in that state fails inside Core with
/// `provider_error`, so the load must be retried until it produces a usable
/// catalog or the budget is exhausted.
public enum PrismModelCatalogStartupPolicy {
    /// One immediate attempt plus four retries. The whole window is ~8 s of
    /// waiting, which covers a slow provider discovery without blocking the UI
    /// for long: the loader runs off the launch path.
    public static let maxAttempts = 5

    /// Delay before retry N, indexed from 0. The last value repeats.
    public static let retryDelays: [TimeInterval] = [0.25, 0.75, 1.5, 3.0]

    public enum Decision: Equatable {
        case satisfied
        case retry(after: TimeInterval)
        case giveUp
    }

    /// A catalog is usable when it contains at least one model for the provider
    /// the app is allowed to use. An empty provider list and a provider with an
    /// empty model list are both "not loaded yet", not "no models exist".
    public static func isUsable(_ catalog: PrismModelCatalog, providerID: String?) -> Bool {
        usableModelCount(in: catalog, providerID: providerID) > 0
    }

    public static func usableModelCount(in catalog: PrismModelCatalog, providerID: String?) -> Int {
        let providers: [PrismModelProvider]
        if let providerID, !providerID.isEmpty {
            let matching = catalog.providers.filter { $0.id == providerID }
            providers = matching.isEmpty ? [] : matching
        } else {
            providers = catalog.providers
        }
        return providers.reduce(0) { partial, provider in
            partial + provider.models.filter { !$0.isEmpty }.count
        }
    }

    /// First model the app may offer, in catalog order.
    public static func preferredModel(in catalog: PrismModelCatalog, providerID: String?) -> (providerID: String, modelID: String)? {
        let providers: [PrismModelProvider]
        if let providerID, !providerID.isEmpty {
            providers = catalog.providers.filter { $0.id == providerID }
        } else if let current = catalog.providers.first(where: { $0.id == catalog.currentProvider && !$0.models.isEmpty }) {
            providers = [current] + catalog.providers.filter { $0.id != current.id }
        } else {
            providers = catalog.providers
        }
        for provider in providers {
            if provider.isCurrent,
               !catalog.currentModel.isEmpty,
               provider.models.contains(catalog.currentModel) {
                return (provider.id, catalog.currentModel)
            }
            if let model = provider.models.first(where: { !$0.isEmpty }) {
                return (provider.id, model)
            }
        }
        return nil
    }

    public static func decision(
        attempt: Int,
        catalog: PrismModelCatalog,
        providerID: String?
    ) -> Decision {
        if isUsable(catalog, providerID: providerID) { return .satisfied }
        guard attempt < maxAttempts else { return .giveUp }
        let index = min(max(attempt - 1, 0), retryDelays.count - 1)
        return .retry(after: retryDelays[index])
    }
}

/// Runs the retry loop against an injected loader, so the launch behaviour is
/// testable without a live Core.
@MainActor
public final class PrismModelCatalogStartupLoader {
    public struct Outcome: Equatable {
        public let catalog: PrismModelCatalog
        public let attempts: Int
        public let lastError: String?

        public var isSatisfied: Bool { lastError == nil && !catalog.providers.isEmpty }
    }

    public typealias Loader = (Bool) async throws -> PrismModelCatalog
    public typealias Sleeper = (TimeInterval) async -> Void

    private let load: Loader
    private let sleep: Sleeper
    private let providerID: () -> String?

    public init(
        providerID: @escaping () -> String?,
        load: @escaping Loader,
        sleep: @escaping Sleeper = { seconds in
            guard seconds > 0 else { return }
            try? await Task.sleep(nanoseconds: UInt64(seconds * 1_000_000_000))
        }
    ) {
        self.providerID = providerID
        self.load = load
        self.sleep = sleep
    }

    /// Loads the catalog until it is usable. The first attempt always asks Core
    /// for a fresh discovery (`refresh: true`) because a freshly started Core has
    /// nothing cached; later attempts do the same, since a cached empty answer is
    /// exactly what has to be replaced.
    public func run() async -> Outcome {
        var attempts = 0
        var lastError: String?
        var catalog = PrismModelCatalog.empty

        while attempts < PrismModelCatalogStartupPolicy.maxAttempts {
            attempts += 1
            do {
                catalog = try await load(true)
                lastError = nil
            } catch {
                lastError = String(describing: error)
            }
            switch PrismModelCatalogStartupPolicy.decision(
                attempt: attempts,
                catalog: catalog,
                providerID: providerID()
            ) {
            case .satisfied:
                return Outcome(catalog: catalog, attempts: attempts, lastError: nil)
            case .giveUp:
                return Outcome(catalog: catalog, attempts: attempts, lastError: lastError ?? emptyReason)
            case .retry(let delay):
                await sleep(delay)
            }
        }
        return Outcome(catalog: catalog, attempts: attempts, lastError: lastError ?? emptyReason)
    }

    private var emptyReason: String {
        "Prism Core вернул пустой каталог моделей"
    }
}
