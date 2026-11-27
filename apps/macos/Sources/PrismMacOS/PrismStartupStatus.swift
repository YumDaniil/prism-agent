import Foundation

/// Compact result of the launch-time check: is a provider key present and can
/// the app actually offer models? It is deliberately free of network calls so
/// it can be built from whatever the app already knows.
public struct PrismStartupStatus: Equatable, Sendable {
    public enum KeyState: String, Equatable, Sendable {
        /// No provider is active or no key is stored for it.
        case missing
        /// A key is stored in the Keychain but was not checked in this pass.
        case saved
        /// Core answered `prism.provider.check` with `ok`.
        case verified
        /// A key exists, but the provider rejected it.
        case invalid
    }

    public enum ModelState: Equatable, Sendable {
        /// The catalog has not loaded yet; nothing can be said about models.
        case unknown
        /// The catalog loaded but the active provider exposes no models.
        case empty
        case available(count: Int)
    }

    public let providerID: String?
    public let providerName: String?
    public let keyState: KeyState
    public let modelState: ModelState
    public let checkedAt: Date

    public init(
        providerID: String?,
        providerName: String?,
        keyState: KeyState,
        modelState: ModelState,
        checkedAt: Date = Date()
    ) {
        self.providerID = providerID
        self.providerName = providerName
        self.keyState = keyState
        self.modelState = modelState
        self.checkedAt = checkedAt
    }

    public var hasKey: Bool {
        keyState == .saved || keyState == .verified
    }

    public var availableModelCount: Int? {
        guard case .available(let count) = modelState else { return nil }
        return count
    }

    /// The app can start a chat without another setup step.
    public var isReady: Bool {
        hasKey && (availableModelCount ?? 0) > 0
    }

    public var shortTitle: String {
        if isReady { return "Ready" }
        if !hasKey { return "Key required" }
        return "Models unavailable"
    }

    /// One or two sentences for a banner or the diagnostics panel.
    public func summary(in language: AppLanguage) -> String {
        let name = providerName ?? providerID ?? ""
        switch keyState {
        case .missing:
            return language.localized(
                russian: "Ключ не сохранён. Выберите провайдера и добавьте ключ в настройках.",
                english: "No key is saved. Choose a provider and add a key in Settings."
            )
        case .invalid:
            return language.localized(
                russian: "Ключ не прошёл проверку провайдера.",
                english: "The provider rejected the saved key."
            )
        case .saved, .verified:
            switch modelState {
            case .unknown:
                return language.localized(
                    russian: "Ключ сохранён. Список моделей ещё не загружен.",
                    english: "The key is saved. The model list has not loaded yet."
                )
            case .empty:
                return language.localized(
                    russian: "Ключ сохранён, но доступных моделей нет.",
                    english: "The key is saved, but no models are available."
                )
            case .available(let count):
                if name.isEmpty {
                    return language.localized(
                        russian: "Ключ сохранён, моделей доступно: \(count).",
                        english: "The key is saved; \(count) models are available."
                    )
                }
                return language.localized(
                    russian: "\(name) готов: ключ сохранён, моделей доступно: \(count).",
                    english: "\(name) is ready: the key is saved and \(count) models are available."
                )
            }
        }
    }
}

/// Pure evaluator, kept separate from the app model so every branch is testable.
public enum PrismStartupStatusEvaluator {
    public static func evaluate(
        providerID: String?,
        providerName: String?,
        hasSavedKey: Bool,
        check: PrismProviderCheck?,
        catalog: PrismModelCatalog,
        checkedAt: Date = Date()
    ) -> PrismStartupStatus {
        let keyState: PrismStartupStatus.KeyState
        if !hasSavedKey {
            keyState = .missing
        } else if let check {
            keyState = check.status == "ok" ? .verified : .invalid
        } else {
            keyState = .saved
        }

        let modelState: PrismStartupStatus.ModelState
        if catalog.providers.isEmpty {
            modelState = .unknown
        } else if let providerID {
            let matched = catalog.providers.filter { $0.id == providerID }
            let source = matched.isEmpty
                ? catalog.providers.filter { $0.id == catalog.currentProvider }
                : matched
            let count = source.reduce(0) { $0 + $1.models.count }
            modelState = count > 0 ? .available(count: count) : .empty
        } else {
            let count = catalog.providers.reduce(0) { $0 + $1.models.count }
            modelState = count > 0 ? .available(count: count) : .empty
        }

        return PrismStartupStatus(
            providerID: providerID,
            providerName: providerName,
            keyState: keyState,
            modelState: modelState,
            checkedAt: checkedAt
        )
    }
}
