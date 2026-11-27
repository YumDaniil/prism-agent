#if PRISM_PRIVATE_BETA
import Foundation
import Security

/// Why a Keychain read did not return a value.
///
/// `accessDenied` and `timedOut` both mean “the app could not get an answer”,
/// not “there is no key”: the UI must offer a retry instead of silently
/// pretending the provider was never configured.
enum PrismKeychainAccessError: Error, Equatable, Sendable {
    case accessDenied
    case timedOut
    case unavailable(OSStatus)
    case unreadableValue

    init(status: OSStatus) {
        switch status {
        case errSecInteractionNotAllowed,
             errSecAuthFailed,
             errSecUserCanceled,
             errSecNotAvailable,
             errSecNoSuchKeychain:
            self = .accessDenied
        default:
            self = .unavailable(status)
        }
    }

    var isAccessProblem: Bool {
        switch self {
        case .accessDenied, .timedOut: return true
        case .unavailable, .unreadableValue: return false
        }
    }

    func message(in language: AppLanguage) -> String {
        switch self {
        case .accessDenied:
            return PrismKeychainAccessCopy(language: language).accessDeniedReason
        case .timedOut:
            return PrismKeychainAccessCopy(language: language).timeoutReason
        case .unavailable(let status):
            return PrismKeychainAccessCopy(language: language).unavailableReason(status)
        case .unreadableValue:
            return PrismKeychainAccessCopy(language: language).unreadableReason
        }
    }
}

/// Result of priming the Keychain once for a known provider list.
struct PrismKeychainLoadReport: Equatable, Sendable {
    /// Successfully read values, keyed by provider id.
    var keys: [String: String] = [:]
    /// Per-provider failures. A provider is in exactly one of `keys`/`failures`.
    var failures: [String: PrismKeychainAccessError] = [:]

    var savedProviderIDs: Set<String> { Set(keys.keys) }

    var firstAccessError: PrismKeychainAccessError? {
        if failures.values.contains(.accessDenied) { return .accessDenied }
        if failures.values.contains(.timedOut) { return .timedOut }
        return failures.keys.sorted().compactMap { failures[$0] }.first
    }
}

/// Current state of the launch-time Keychain read, mirrored by the UI.
enum PrismKeychainAccessState: Equatable, Sendable {
    case idle
    case loading
    case ready
    case accessDenied
    case failed
}

/// Reads one or more app-owned Keychain items off the main thread.
///
/// `SecItemCopyMatching` can block until macOS finishes its ACL prompt (or
/// forever when the prompt never appears). Every read therefore runs on a
/// background queue and is raced against a timeout; the caller always gets an
/// answer even when Security.framework does not.
protocol PrismKeychainKeyLoading: AnyObject {
    func loadAPIKey(for providerID: String, timeout: TimeInterval) async -> Result<String?, PrismKeychainAccessError>
    func loadAPIKeys(for providerIDs: [String], timeout: TimeInterval) async -> PrismKeychainLoadReport
}

final class PrismKeychainKeyLoader: PrismKeychainKeyLoading, @unchecked Sendable {
    /// A Keychain read that takes longer than this is reported as unavailable.
    static let defaultTimeout: TimeInterval = 4

    private let store: any PrismProviderCredentialStore
    private let queue: DispatchQueue
    private let lock = NSLock()
    /// Reads that are still inside Security.framework. A retry never starts a
    /// second blocked read for the same item: it reports the timeout again.
    private var activeProviderIDs: Set<String> = []

    init(
        store: any PrismProviderCredentialStore,
        queue: DispatchQueue = DispatchQueue(
            label: "dev.prism.agent.keychain-read",
            qos: .userInitiated,
            attributes: .concurrent
        )
    ) {
        self.store = store
        self.queue = queue
    }

    func loadAPIKeys(for providerIDs: [String], timeout: TimeInterval) async -> PrismKeychainLoadReport {
        let uniqueIDs = Array(Set(providerIDs)).sorted()
        guard !uniqueIDs.isEmpty else { return PrismKeychainLoadReport() }

        let results = await withTaskGroup(
            of: (String, Result<String?, PrismKeychainAccessError>).self,
            returning: [(String, Result<String?, PrismKeychainAccessError>)].self
        ) { group in
            for providerID in uniqueIDs {
                group.addTask { [self] in
                    (providerID, await loadAPIKey(for: providerID, timeout: timeout))
                }
            }
            var collected: [(String, Result<String?, PrismKeychainAccessError>)] = []
            for await result in group {
                collected.append(result)
            }
            return collected
        }

        var report = PrismKeychainLoadReport()
        for (providerID, result) in results {
            switch result {
            case .success(let value):
                if let value, !value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                    report.keys[providerID] = value
                }
            case .failure(let error):
                report.failures[providerID] = error
            }
        }
        return report
    }

    func loadAPIKey(for providerID: String, timeout: TimeInterval) async -> Result<String?, PrismKeychainAccessError> {
        guard beginRead(for: providerID) else {
            // The previous attempt is still stuck inside Security.framework.
            return .failure(.timedOut)
        }

        return await withCheckedContinuation { continuation in
            let box = PrismKeychainResultBox(continuation: continuation)
            queue.async { [self, store] in
                let outcome: Result<String?, PrismKeychainAccessError>
                do {
                    outcome = .success(try store.loadAPIKey(for: providerID))
                } catch let error as PrismProviderKeychainError {
                    outcome = .failure(error.accessError)
                } catch {
                    outcome = .failure(.unavailable(errSecInternalError))
                }
                finishRead(for: providerID)
                box.resume(outcome)
            }
            let deadline = DispatchTime.now() + max(0, timeout)
            DispatchQueue.global(qos: .utility).asyncAfter(deadline: deadline) {
                box.resume(.failure(.timedOut))
            }
        }
    }

    private func beginRead(for providerID: String) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        guard !activeProviderIDs.contains(providerID) else { return false }
        activeProviderIDs.insert(providerID)
        return true
    }

    private func finishRead(for providerID: String) {
        lock.lock()
        activeProviderIDs.remove(providerID)
        lock.unlock()
    }
}

/// Resumes a continuation exactly once: first success, timeout, or late reply.
private final class PrismKeychainResultBox: @unchecked Sendable {
    private let lock = NSLock()
    private var continuation: CheckedContinuation<Result<String?, PrismKeychainAccessError>, Never>?

    init(continuation: CheckedContinuation<Result<String?, PrismKeychainAccessError>, Never>) {
        self.continuation = continuation
    }

    func resume(_ result: Result<String?, PrismKeychainAccessError>) {
        lock.lock()
        let pending = continuation
        continuation = nil
        lock.unlock()
        pending?.resume(returning: result)
    }
}

/// A credential store that can be read ahead of time.
///
/// The synchronous protocol remains in place because the rest of the app uses
/// it from user-initiated flows. For a blocking store (the system Keychain) the
/// wrapper answers synchronous reads from its cache and never touches
/// Security.framework until `prime` has run off the main thread.
protocol PrismProviderCredentialPriming: AnyObject {
    var isPrimed: Bool { get }
    @discardableResult
    func prime(providerIDs: [String], timeout: TimeInterval) async -> PrismKeychainLoadReport
}

final class PrismCachingProviderCredentialStore: PrismProviderCredentialStore,
                                                PrismProviderCredentialPriming,
                                                @unchecked Sendable {
    private let backing: any PrismProviderCredentialStore
    private let loader: PrismKeychainKeyLoader
    private let lock = NSLock()
    private var cachedKeys: [String: String] = [:]
    private var primed = false

    init(
        backing: any PrismProviderCredentialStore,
        loader: PrismKeychainKeyLoader? = nil
    ) {
        self.backing = backing
        self.loader = loader ?? PrismKeychainKeyLoader(store: backing)
    }

    /// A synchronous read of this wrapper never waits on the system prompt.
    var blocksOnUserInteraction: Bool { false }

    var isPrimed: Bool {
        lock.lock()
        defer { lock.unlock() }
        return primed
    }

    func loadAPIKey(for providerID: String) throws -> String? {
        lock.lock()
        defer { lock.unlock() }
        guard primed else { return nil }
        return cachedKeys[providerID]
    }

    func saveAPIKey(_ apiKey: String, for providerID: String) throws {
        try backing.saveAPIKey(apiKey, for: providerID)
        lock.lock()
        cachedKeys[providerID] = apiKey
        lock.unlock()
    }

    func deleteAPIKey(for providerID: String) throws {
        try backing.deleteAPIKey(for: providerID)
        lock.lock()
        cachedKeys.removeValue(forKey: providerID)
        lock.unlock()
    }

    @discardableResult
    func prime(providerIDs: [String], timeout: TimeInterval) async -> PrismKeychainLoadReport {
        let report = await loader.loadAPIKeys(for: providerIDs, timeout: timeout)
        lock.lock()
        for providerID in providerIDs where report.keys[providerID] == nil {
            cachedKeys.removeValue(forKey: providerID)
        }
        cachedKeys.merge(report.keys) { _, fresh in fresh }
        primed = true
        lock.unlock()
        return report
    }
}

/// Three-language copy for the Keychain access prompt and the loading strip.
struct PrismKeychainAccessCopy {
    let language: AppLanguage

    private func pick(_ russian: String, _ english: String, _ chinese: String) -> String {
        switch language {
        case .russian: return russian
        case .english: return english
        case .chinese: return chinese
        }
    }

    var promptTitle: String {
        pick("Разрешите доступ к Связке ключей", "Allow access to the Keychain", "允许访问钥匙串")
    }

    var promptMessage: String {
        pick(
            "Prism Agent хранит ключи API в Связке ключей macOS. Без доступа к ним провайдеры не работают. Разрешите доступ в Связке ключей и нажмите «Повторить».",
            "Prism Agent stores provider API keys in the macOS Keychain. Providers cannot work without access to them. Allow access in Keychain Access, then press Retry.",
            "Prism Agent 将服务商 API 密钥保存在 macOS 钥匙串中。没有访问权限时服务商无法工作。请在“钥匙串访问”中允许访问，然后点按“重试”。"
        )
    }

    var retry: String { pick("Повторить", "Retry", "重试") }
    var later: String { pick("Позже", "Later", "稍后") }
    var loading: String {
        pick("Проверяем доступ к Связке ключей…", "Checking Keychain access…", "正在检查钥匙串访问权限…")
    }

    var accessDeniedReason: String {
        pick(
            "Система не разрешила прочитать ключи из Связки ключей.",
            "macOS did not allow reading keys from the Keychain.",
            "macOS 未允许从钥匙串读取密钥。"
        )
    }

    var timeoutReason: String {
        pick(
            "Связка ключей не ответила вовремя.",
            "The Keychain did not respond in time.",
            "钥匙串未及时响应。"
        )
    }

    func unavailableReason(_ status: OSStatus) -> String {
        pick(
            "Связка ключей вернула ошибку \(status).",
            "The Keychain returned error \(status).",
            "钥匙串返回错误 \(status)。"
        )
    }

    var unreadableReason: String {
        pick(
            "Сохранённый ключ имеет неверный формат.",
            "The saved key has an invalid format.",
            "已保存密钥的格式无效。"
        )
    }

    func statusMessage(for failure: PrismKeychainAccessError?) -> String {
        guard let failure else { return promptMessage }
        return promptMessage + "\n\n" + failure.message(in: language)
    }
}
#endif
