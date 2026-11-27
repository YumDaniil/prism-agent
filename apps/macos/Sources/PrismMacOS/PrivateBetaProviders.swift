#if PRISM_PRIVATE_BETA
import Foundation
import Security
import SwiftUI

protocol PrismProviderCredentialStore {
    func loadAPIKey(for providerID: String) throws -> String?
    func saveAPIKey(_ secret: String, for providerID: String) throws
    func deleteAPIKey(for providerID: String) throws

    /// True when a read can sit inside a macOS Keychain prompt.
    ///
    /// Such stores must never be read synchronously from a launch path: the
    /// prompt can block the main thread before the first window exists. The
    /// factory wraps them in `PrismCachingProviderCredentialStore`, which is
    /// primed off the main thread.
    var blocksOnUserInteraction: Bool { get }
}

extension PrismProviderCredentialStore {
    var blocksOnUserInteraction: Bool { false }
}

struct KeychainPrismProviderCredentialStore: PrismProviderCredentialStore {
    static let service = "dev.prism.agent.private-beta.provider-credentials"
    private let serviceName: String

    init(service: String = KeychainPrismProviderCredentialStore.service) {
        serviceName = service
    }

    /// `SecItemCopyMatching` may wait for the system access prompt.
    let blocksOnUserInteraction = true

    func loadAPIKey(for providerID: String) throws -> String? {
        var query = baseQuery(for: providerID)
        query[kSecReturnData as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &result)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess else { throw PrismProviderKeychainError.status(status) }
        guard let data = result as? Data, let value = String(data: data, encoding: .utf8) else {
            throw PrismProviderKeychainError.unreadableValue
        }
        return value
    }

    func saveAPIKey(_ apiKey: String, for providerID: String) throws {
        guard !apiKey.isEmpty else { throw PrismProviderKeychainError.emptyValue }
        let query = baseQuery(for: providerID)
        let value = Data(apiKey.utf8)
        let updateStatus = SecItemUpdate(query as CFDictionary, [kSecValueData as String: value] as CFDictionary)
        if updateStatus == errSecSuccess { return }
        guard updateStatus == errSecItemNotFound else { throw PrismProviderKeychainError.status(updateStatus) }
        var addQuery = query
        addQuery[kSecValueData as String] = value
        addQuery[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlocked
        let addStatus = SecItemAdd(addQuery as CFDictionary, nil)
        if addStatus == errSecSuccess { return }
        if addStatus == errSecDuplicateItem {
            let retry = SecItemUpdate(query as CFDictionary, [kSecValueData as String: value] as CFDictionary)
            guard retry == errSecSuccess else { throw PrismProviderKeychainError.status(retry) }
            return
        }
        throw PrismProviderKeychainError.status(addStatus)
    }

    func deleteAPIKey(for providerID: String) throws {
        let status = SecItemDelete(baseQuery(for: providerID) as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else {
            throw PrismProviderKeychainError.status(status)
        }
    }

    private func baseQuery(for providerID: String) -> [String: Any] {
        [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: serviceName,
            kSecAttrAccount as String: providerID
        ]
    }
}

enum PrismProviderKeychainError: Error {
    case status(OSStatus)
    case unreadableValue
    case emptyValue

    var accessError: PrismKeychainAccessError {
        switch self {
        case .status(let status): return PrismKeychainAccessError(status: status)
        case .unreadableValue: return .unreadableValue
        case .emptyValue: return .unavailable(errSecParam)
        }
    }
}

struct PrivateBetaProviderAccordionState: Equatable, Sendable {
    private(set) var expandedProviderIDs: Set<String> = []

    func isExpanded(providerID: String) -> Bool {
        expandedProviderIDs.contains(providerID)
    }

    mutating func toggle(providerID: String) {
        if expandedProviderIDs.contains(providerID) {
            expandedProviderIDs.remove(providerID)
        } else {
            expandedProviderIDs.insert(providerID)
        }
    }
}

enum PrivateBetaProviderStatus: Equatable {
    case keyRequired
    case configuredUnverified
    case invalidConfiguration
    case deactivated
    case keyRemoved
    case activationFailed
    case restartFailed
    case storageFailed
}

/// Result of the one-step flow “check the key, then switch to that provider”.
enum PrismProviderAutoActivationOutcome: Equatable, Sendable {
    case activated(PrismProviderCheck)
    case checkFailed(PrismProviderCheck)
    case unreachable
    case noKey
    case invalidBaseURL
    case storageFailed
    case restartFailed
}

@MainActor
final class PrivateBetaProviderSettingsModel: ObservableObject {
    static let activeProviderPreferenceKey = "prism.model.provider"
    static func baseURLPreferenceKey(for providerID: String) -> String {
        "prism.privateBeta.\(providerID).baseURL"
    }

    let distribution: PrismDistributionConfiguration
    let preferences: UserDefaults
    private let credentialStore: any PrismProviderCredentialStore
    private let restartGateway: @MainActor () async throws -> Void
    private let onProviderActivated: @MainActor () async -> Void
    private let checkProvider: @MainActor (String, String) async -> PrismProviderCheck?
    private let reportActivationFailure: @MainActor (PrismProviderActivationFailure) -> Void

    @Published var apiKeyDrafts: [String: String] = [:]
    @Published var baseURLDrafts: [String: String] = [:]
    @Published private(set) var status: [String: PrivateBetaProviderStatus] = [:]
    @Published private(set) var applyingProviderIDs: Set<String> = []
    @Published private(set) var checkingProviderIDs: Set<String> = []
    @Published private(set) var checkResults: [String: PrismProviderCheck] = [:]
    @Published private(set) var savedCredentialProviderIDs: Set<String> = []

    init(
        distribution: PrismDistributionConfiguration,
        preferences: UserDefaults,
        credentialStore: any PrismProviderCredentialStore = KeychainPrismProviderCredentialStore(),
        restartGateway: @escaping @MainActor () async throws -> Void = {
            try await PrismGatewayRuntime.shared.restartAndWait()
        },
        onProviderActivated: @escaping @MainActor () async -> Void = {},
        checkProvider: @escaping @MainActor (String, String) async -> PrismProviderCheck? = { _, _ in nil },
        reportActivationFailure: @escaping @MainActor (PrismProviderActivationFailure) -> Void = { _ in }
    ) {
        self.distribution = distribution
        self.preferences = preferences
        self.credentialStore = credentialStore
        self.restartGateway = restartGateway
        self.onProviderActivated = onProviderActivated
        self.checkProvider = checkProvider
        self.reportActivationFailure = reportActivationFailure
        for providerID in providerIDs {
            apiKeyDrafts[providerID] = ""
            if distribution.providerBaseURLEnvironmentName(for: providerID) != nil {
                baseURLDrafts[providerID] = preferences.string(forKey: Self.baseURLPreferenceKey(for: providerID)) ?? ""
            }
            if (try? credentialStore.loadAPIKey(for: providerID))?.isEmpty == false {
                savedCredentialProviderIDs.insert(providerID)
            }
            if isActive(providerID: providerID) && !hasSavedAPIKey(providerID: providerID) {
                status[providerID] = .keyRequired
            }
        }
    }

    var providerIDs: [String] { distribution.configurablePrivateBetaProviderIDs }

    func hasSavedAPIKey(providerID: String) -> Bool {
        savedCredentialProviderIDs.contains(providerID)
    }

    /// Re-reads the (already primed) credential cache after the launch-time
    /// Keychain pass finished. Cheap: the store answers from memory.
    func refreshStoredCredentialFlags() {
        var storedIDs = Set<String>()
        for providerID in providerIDs {
            if let value = try? credentialStore.loadAPIKey(for: providerID),
               !value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                storedIDs.insert(providerID)
            }
        }
        savedCredentialProviderIDs = storedIDs
        for providerID in providerIDs where isActive(providerID: providerID) {
            if storedIDs.contains(providerID) {
                if status[providerID] == .keyRequired { status[providerID] = nil }
            } else if status[providerID] == nil {
                status[providerID] = .keyRequired
            }
        }
    }

    /// Check the draft key first, then the saved one; never stores the draft.
    func checkKey(providerID: String) async {
        guard providerIDs.contains(providerID), !checkingProviderIDs.contains(providerID) else { return }
        let checkStart = Date()
        let draft = (apiKeyDrafts[providerID] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        let saved = (try? credentialStore.loadAPIKey(for: providerID))?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        let key = draft.isEmpty ? saved : draft
        guard !key.isEmpty else {
            checkResults[providerID] = PrismProviderCheck(status: "no_key", models: 0)
            reportFailure(
                stage: .keyVerification,
                providerID: providerID,
                reason: "Ключ не введён, проверка не выполнена.",
                duration: Date().timeIntervalSince(checkStart)
            )
            return
        }
        checkingProviderIDs.insert(providerID)
        defer { checkingProviderIDs.remove(providerID) }
        if let result = await checkProvider(providerID, key) {
            checkResults[providerID] = result
            if result.status != "ok" {
                reportFailure(
                    stage: .keyVerification,
                    providerID: providerID,
                    reason: "Проверка ключа вернула статус «\(result.status)», доступно моделей: \(result.models).",
                    duration: Date().timeIntervalSince(checkStart)
                )
            }
        } else {
            checkResults[providerID] = PrismProviderCheck(status: "unreachable", models: 0)
            reportFailure(
                stage: .keyVerification,
                providerID: providerID,
                reason: "Проверка ключа не вернула ответ: Prism Core недоступен.",
                duration: Date().timeIntervalSince(checkStart)
            )
        }
    }

    func isActive(providerID: String) -> Bool {
        preferences.string(forKey: Self.activeProviderPreferenceKey) == providerID
    }

    /// Checks the key and, only when the provider accepts it, saves the draft,
    /// selects the provider, restarts Core and waits for readiness.
    ///
    /// A failed check leaves the previously active provider untouched: the app
    /// must not lose a working configuration because of a typo in a new key.
    @discardableResult
    func checkAndAutoActivate(providerID: String) async -> PrismProviderAutoActivationOutcome {
        guard providerIDs.contains(providerID),
              !applyingProviderIDs.contains(providerID),
              !checkingProviderIDs.contains(providerID) else {
            return .unreachable
        }
        let draft = (apiKeyDrafts[providerID] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        let saved = (try? credentialStore.loadAPIKey(for: providerID))?
            .trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        let key = draft.isEmpty ? saved : draft
        guard !key.isEmpty else {
            checkResults[providerID] = PrismProviderCheck(status: "no_key", models: 0)
            status[providerID] = .keyRequired
            return .noKey
        }

        if distribution.providerBaseURLEnvironmentName(for: providerID) != nil,
           distribution.validatedProviderBaseURL(for: providerID, value: baseURLDrafts[providerID]) == nil {
            status[providerID] = .invalidConfiguration
            return .invalidBaseURL
        }

        checkingProviderIDs.insert(providerID)
        let result = await checkProvider(providerID, key)
        checkingProviderIDs.remove(providerID)

        guard let result else {
            checkResults[providerID] = PrismProviderCheck(status: "unreachable", models: 0)
            return .unreachable
        }
        checkResults[providerID] = result
        guard result.status == "ok" else {
            status[providerID] = .invalidConfiguration
            return .checkFailed(result)
        }

        await saveAndUse(providerID: providerID)
        guard let finalStatus = status[providerID] else { return .restartFailed }
        switch finalStatus {
        case .configuredUnverified:
            return .activated(result)
        case .invalidConfiguration:
            return .invalidBaseURL
        case .storageFailed:
            return .storageFailed
        case .restartFailed, .activationFailed:
            return .restartFailed
        default:
            return .restartFailed
        }
    }

    func providerTitle(for providerID: String) -> String {
        distribution.visiblePrivateBetaProviderCards.first(where: { $0.id == providerID })?.title
            ?? providerID
    }

    private func reportFailure(
        stage: PrismProviderActivationStage,
        providerID: String,
        reason: String,
        duration: TimeInterval,
        startupError: String? = nil
    ) {
        reportActivationFailure(PrismProviderActivationFailure(
            stage: stage,
            providerID: providerID,
            providerName: providerTitle(for: providerID),
            reason: reason,
            startupError: startupError,
            durationSeconds: duration
        ))
    }

    func saveAndUse(providerID: String) async {
        guard providerIDs.contains(providerID),
              !applyingProviderIDs.contains(providerID) else { return }
        let activationStart = Date()
        let candidate = (apiKeyDrafts[providerID] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        var normalizedBaseURL: String?
        if distribution.providerBaseURLEnvironmentName(for: providerID) != nil {
            guard let validBaseURL = distribution.validatedProviderBaseURL(
                for: providerID,
                value: baseURLDrafts[providerID]
            ) else {
                status[providerID] = .invalidConfiguration
                reportFailure(
                    stage: .credentialStorage,
                    providerID: providerID,
                    reason: "Неверный адрес API провайдера: нужен безопасный HTTPS-адрес.",
                    duration: Date().timeIntervalSince(activationStart)
                )
                return
            }
            normalizedBaseURL = validBaseURL
        }
        do {
            if !candidate.isEmpty {
                try credentialStore.saveAPIKey(candidate, for: providerID)
                savedCredentialProviderIDs.insert(providerID)
                apiKeyDrafts[providerID] = ""
            }
            guard hasSavedAPIKey(providerID: providerID),
                  let savedKey = try credentialStore.loadAPIKey(for: providerID),
                  !savedKey.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
                status[providerID] = .keyRequired
                reportFailure(
                    stage: .credentialStorage,
                    providerID: providerID,
                    reason: "Ключ API не сохранён в Связке ключей.",
                    duration: Date().timeIntervalSince(activationStart)
                )
                return
            }
        } catch {
            status[providerID] = .storageFailed
            reportFailure(
                stage: .credentialStorage,
                providerID: providerID,
                reason: "Связка ключей не сохранила ключ: \(String(describing: error))",
                duration: Date().timeIntervalSince(activationStart)
            )
            return
        }

        if let normalizedBaseURL {
            preferences.set(normalizedBaseURL, forKey: Self.baseURLPreferenceKey(for: providerID))
            baseURLDrafts[providerID] = normalizedBaseURL
        }

        let previousProvider = preferences.string(forKey: Self.activeProviderPreferenceKey)
        preferences.set(providerID, forKey: Self.activeProviderPreferenceKey)
        applyingProviderIDs.insert(providerID)
        defer { applyingProviderIDs.remove(providerID) }
        do {
            try await restartGateway()
            status[providerID] = .configuredUnverified
            await onProviderActivated()
        } catch {
            let elapsed = Date().timeIntervalSince(activationStart)
            let staged = error as? PrismActivationStageError
            reportActivationFailure(PrismProviderActivationFailure(
                stage: staged?.activationStage ?? .coreRestart,
                providerID: providerID,
                providerName: providerTitle(for: providerID),
                reason: String(describing: error),
                startupError: staged?.activationStartupError,
                durationSeconds: staged?.activationDuration ?? elapsed,
                stageTimings: staged?.activationStageTimings
            ))
            restoreProvider(previousProvider)
            status[providerID] = .activationFailed
            if previousProvider != providerID {
                let recoveryStart = Date()
                do {
                    try await restartGateway()
                    PrismGatewayRuntime.shared.appendCoreLog(
                        "provider switch: previous provider restored in "
                            + "\(PrismProviderActivationFailure.format(Date().timeIntervalSince(recoveryStart))) s"
                    )
                } catch {
                    PrismGatewayRuntime.shared.appendCoreLog(
                        "provider switch: restore restart failed: \(String(describing: error))"
                    )
                }
            }
        }
    }

    func deactivate(providerID: String) async {
        guard providerIDs.contains(providerID),
              !applyingProviderIDs.contains(providerID), isActive(providerID: providerID) else { return }
        let started = Date()
        preferences.removeObject(forKey: Self.activeProviderPreferenceKey)
        applyingProviderIDs.insert(providerID)
        defer { applyingProviderIDs.remove(providerID) }
        do {
            try await restartGateway()
            status[providerID] = .deactivated
        } catch {
            let staged = error as? PrismActivationStageError
            reportActivationFailure(PrismProviderActivationFailure(
                stage: staged?.activationStage ?? .coreRestart,
                providerID: providerID,
                providerName: providerTitle(for: providerID),
                reason: String(describing: error),
                startupError: staged?.activationStartupError,
                durationSeconds: staged?.activationDuration ?? Date().timeIntervalSince(started),
                stageTimings: staged?.activationStageTimings
            ))
            preferences.set(providerID, forKey: Self.activeProviderPreferenceKey)
            status[providerID] = .restartFailed
        }
    }

    func deleteSavedAPIKey(providerID: String) async {
        guard providerIDs.contains(providerID),
              !applyingProviderIDs.contains(providerID), hasSavedAPIKey(providerID: providerID) else { return }
        let started = Date()
        if isActive(providerID: providerID) {
            preferences.removeObject(forKey: Self.activeProviderPreferenceKey)
            applyingProviderIDs.insert(providerID)
            do {
                try await restartGateway()
            } catch {
                let staged = error as? PrismActivationStageError
                reportActivationFailure(PrismProviderActivationFailure(
                    stage: staged?.activationStage ?? .coreRestart,
                    providerID: providerID,
                    providerName: providerTitle(for: providerID),
                    reason: String(describing: error),
                    startupError: staged?.activationStartupError,
                    durationSeconds: staged?.activationDuration ?? Date().timeIntervalSince(started),
                    stageTimings: staged?.activationStageTimings
                ))
                preferences.set(providerID, forKey: Self.activeProviderPreferenceKey)
                applyingProviderIDs.remove(providerID)
                status[providerID] = .restartFailed
                return
            }
            applyingProviderIDs.remove(providerID)
        }
        do {
            try credentialStore.deleteAPIKey(for: providerID)
            savedCredentialProviderIDs.remove(providerID)
            apiKeyDrafts[providerID] = ""
            status[providerID] = .keyRemoved
        } catch {
            status[providerID] = .storageFailed
            reportFailure(
                stage: .credentialStorage,
                providerID: providerID,
                reason: "Связка ключей не удалила ключ: \(String(describing: error))",
                duration: Date().timeIntervalSince(started)
            )
        }
    }

    private func restoreProvider(_ provider: String?) {
        if let provider { preferences.set(provider, forKey: Self.activeProviderPreferenceKey) }
        else { preferences.removeObject(forKey: Self.activeProviderPreferenceKey) }
    }
}

final class InMemoryPrismProviderCredentialStore: PrismProviderCredentialStore {
    private var values: [String: String] = [:]

    func loadAPIKey(for providerID: String) throws -> String? { values[providerID] }
    func saveAPIKey(_ apiKey: String, for providerID: String) throws { values[providerID] = apiKey }
    func deleteAPIKey(for providerID: String) throws { values.removeValue(forKey: providerID) }
}

enum PrismProviderCredentialStoreFactory {
    static func make(
        isUIPreview: Bool,
        keychainStore: () -> any PrismProviderCredentialStore = { KeychainPrismProviderCredentialStore() },
        inMemoryStore: () -> any PrismProviderCredentialStore = { InMemoryPrismProviderCredentialStore() }
    ) -> any PrismProviderCredentialStore {
        if isUIPreview { return inMemoryStore() }
        let store = keychainStore()
        // A store that can block on a system prompt is never read on the
        // launch path. The cache answers synchronously and `prime` fills it on
        // a background queue with a timeout.
        guard store.blocksOnUserInteraction else { return store }
        return PrismCachingProviderCredentialStore(backing: store)
    }
}

@MainActor
enum PrivateBetaProviderSettingsModelFactory {
    static func make(
        distribution: PrismDistributionConfiguration,
        applicationPreferences: UserDefaults,
        isUIPreview: Bool,
        previewSuiteName: String? = nil,
        previewPreferences: UserDefaults? = nil,
        credentialStore: (any PrismProviderCredentialStore)? = nil,
        coreEnabled: Bool = PrismGatewayRuntime.usesIsolatedPreviewStores(
            arguments: ProcessInfo.processInfo.arguments
        ) && PrismGatewayRuntime.shouldStartBundledCore(arguments: ProcessInfo.processInfo.arguments),
        restartGateway: @escaping @MainActor () async throws -> Void = {
            try await PrismGatewayRuntime.shared.restartAndWait()
        },
        onProviderActivated: @escaping @MainActor () async -> Void = {},
        checkProvider: @escaping @MainActor (String, String) async -> PrismProviderCheck? = { _, _ in nil },
        reportActivationFailure: @escaping @MainActor (PrismProviderActivationFailure) -> Void = { _ in }
    ) -> PrivateBetaProviderSettingsModel {
        let selectedCredentialStore = credentialStore
            ?? PrismProviderCredentialStoreFactory.make(isUIPreview: isUIPreview)
        guard isUIPreview else {
            return PrivateBetaProviderSettingsModel(
                distribution: distribution,
                preferences: applicationPreferences,
                credentialStore: selectedCredentialStore,
                restartGateway: restartGateway,
                onProviderActivated: onProviderActivated,
                checkProvider: checkProvider,
                reportActivationFailure: reportActivationFailure
            )
        }

        let resolvedPreviewPreferences: UserDefaults
        if let previewPreferences {
            resolvedPreviewPreferences = previewPreferences
        } else {
            let suiteName = previewSuiteName
                ?? "dev.prism.agent.private-beta-preview.preferences.\(ProcessInfo.processInfo.processIdentifier)"
            guard let isolated = UserDefaults(suiteName: suiteName) else {
                preconditionFailure("Could not create isolated provider settings for UI preview")
            }
            resolvedPreviewPreferences = isolated
        }
        let previewRestartGateway: @MainActor () async throws -> Void = coreEnabled ? restartGateway : {}
        let previewProviderActivated: @MainActor () async -> Void = coreEnabled ? onProviderActivated : {}
        return PrivateBetaProviderSettingsModel(
            distribution: distribution,
            preferences: resolvedPreviewPreferences,
            credentialStore: selectedCredentialStore,
            restartGateway: previewRestartGateway,
            onProviderActivated: previewProviderActivated,
            checkProvider: checkProvider,
            reportActivationFailure: reportActivationFailure
        )
    }
}
#endif
