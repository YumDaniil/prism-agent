import Foundation
#if canImport(UserNotifications)
import UserNotifications
#endif

/// What the system currently allows for Prism notifications.
public enum PrismNotificationPermission: String, Sendable, Equatable {
    /// The user has not been asked yet.
    case notDetermined
    case authorized
    case denied
    /// The platform has no notification centre (or the framework is missing).
    case unsupported

    public var canDeliver: Bool { self == .authorized }
}

/// Seam over `UNUserNotificationCenter` authorization, kept separate from the
/// scheduling seam so tests never touch the system.
public protocol PrismNotificationPermissionProviding: Sendable {
    func currentPermission() async -> PrismNotificationPermission
    func requestPermission() async -> PrismNotificationPermission
}

public struct PrismSystemNotificationPermission: PrismNotificationPermissionProviding {
    public init() {}

    public func currentPermission() async -> PrismNotificationPermission {
#if canImport(UserNotifications)
        let settings = await UNUserNotificationCenter.current().notificationSettings()
        switch settings.authorizationStatus {
        case .authorized, .provisional, .ephemeral:
            return .authorized
        case .denied:
            return .denied
        case .notDetermined:
            return .notDetermined
        @unknown default:
            return .unsupported
        }
#else
        return .unsupported
#endif
    }

    public func requestPermission() async -> PrismNotificationPermission {
#if canImport(UserNotifications)
        do {
            let granted = try await UNUserNotificationCenter.current()
                .requestAuthorization(options: [.alert, .sound])
            return granted ? .authorized : .denied
        } catch {
            return .denied
        }
#else
        return .unsupported
#endif
    }
}

/// Asks once, remembers the answer, and never turns a refusal into a repeated
/// system prompt.
///
/// The launch path calls `requestIfNeeded()` before any long task can finish, so
/// the permission sheet is not racing a completed turn. A refusal is a normal
/// state: the monitor stays silent, and the model exposes one localized hint for
/// diagnostics/settings instead of pretending the notification was delivered.
@MainActor
public final class PrismNotificationPermissionController: ObservableObject {
    @Published public private(set) var permission: PrismNotificationPermission = .notDetermined
    @Published public private(set) var didRequest = false

    private let provider: any PrismNotificationPermissionProviding
    private var isRequesting = false

    public init(provider: any PrismNotificationPermissionProviding = PrismSystemNotificationPermission()) {
        self.provider = provider
    }

    /// Reads the current state without prompting.
    @discardableResult
    public func refresh() async -> PrismNotificationPermission {
        let state = await provider.currentPermission()
        permission = state
        return state
    }

    /// Prompts only when the system still says "not determined". A second call
    /// is a no-op after the user answered, so macOS never shows the sheet twice.
    @discardableResult
    public func requestIfNeeded() async -> PrismNotificationPermission {
        guard !isRequesting else { return permission }
        isRequesting = true
        defer { isRequesting = false }

        let current = await provider.currentPermission()
        switch current {
        case .authorized, .denied, .unsupported:
            permission = current
            return current
        case .notDetermined:
            break
        }
        didRequest = true
        let result = await provider.requestPermission()
        permission = result
        return result
    }

    public var canDeliver: Bool { permission.canDeliver }

    /// One sentence for the diagnostics panel; nil while the permission is fine.
    public func hint(in language: AppLanguage) -> String? {
        switch permission {
        case .authorized:
            return nil
        case .denied:
            return language.localized(
                russian: "Уведомления выключены в системных настройках. Завершение долгих задач не будет показано; включите уведомления для Prism Agent в «Системные настройки → Уведомления».",
                english: "Notifications are turned off in System Settings. Long-task completions stay silent; enable them for Prism Agent in System Settings → Notifications."
            )
        case .notDetermined:
            return language.localized(
                russian: "Разрешение на уведомления ещё не запрошено.",
                english: "Notification permission has not been requested yet."
            )
        case .unsupported:
            return language.localized(
                russian: "Системные уведомления на этой платформе недоступны.",
                english: "System notifications are unavailable on this platform."
            )
        }
    }
}

/// Test double-friendly helper: a fixed provider with a request counter.
public final class PrismStubNotificationPermission: PrismNotificationPermissionProviding, @unchecked Sendable {
    private let lock = NSLock()
    private var state: PrismNotificationPermission
    private let result: PrismNotificationPermission
    private(set) var requestCount = 0

    public init(state: PrismNotificationPermission, result: PrismNotificationPermission? = nil) {
        self.state = state
        self.result = result ?? state
    }

    public func currentPermission() async -> PrismNotificationPermission {
        lock.lock()
        defer { lock.unlock() }
        return state
    }

    public func requestPermission() async -> PrismNotificationPermission {
        lock.lock()
        defer { lock.unlock() }
        requestCount += 1
        state = result
        return result
    }
}
