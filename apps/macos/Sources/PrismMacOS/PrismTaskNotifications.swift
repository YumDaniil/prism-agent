import Foundation
#if canImport(UserNotifications)
import UserNotifications
#endif

/// One completion notification. Kept as a value so tests can assert exactly what
/// would reach the system notification center.
public struct PrismLongTaskNotification: Equatable, Sendable {
    public let identifier: String
    public let title: String
    public let body: String

    public init(identifier: String, title: String, body: String) {
        self.identifier = identifier
        self.title = title
        self.body = body
    }
}

/// Seam over `UserNotifications`; the monitor itself never talks to the system.
public protocol PrismUserNotificationScheduling: Sendable {
    func requestAuthorization() async -> Bool
    func deliver(_ notification: PrismLongTaskNotification) async -> Bool
    func cancel(identifier: String) async
}

/// Real scheduler. `UNUserNotificationCenter.current()` is touched only inside the
/// methods, so constructing the app model (including in tests) is side-effect free.
public struct PrismUserNotificationScheduler: PrismUserNotificationScheduling {
    public init() {}

    public func requestAuthorization() async -> Bool {
#if canImport(UserNotifications)
        do {
            return try await UNUserNotificationCenter.current()
                .requestAuthorization(options: [.alert, .sound])
        } catch {
            return false
        }
#else
        return false
#endif
    }

    public func deliver(_ notification: PrismLongTaskNotification) async -> Bool {
#if canImport(UserNotifications)
        guard await requestAuthorization() else { return false }
        let content = UNMutableNotificationContent()
        content.title = notification.title
        content.body = notification.body
        content.sound = .default
        let request = UNNotificationRequest(
            identifier: notification.identifier,
            content: content,
            trigger: nil
        )
        do {
            try await UNUserNotificationCenter.current().add(request)
            return true
        } catch {
            return false
        }
#else
        _ = notification
        return false
#endif
    }

    public func cancel(identifier: String) async {
#if canImport(UserNotifications)
        UNUserNotificationCenter.current().removeDeliveredNotifications(withIdentifiers: [identifier])
        UNUserNotificationCenter.current().removePendingNotificationRequests(withIdentifiers: [identifier])
#else
        _ = identifier
#endif
    }
}

/// What happened to a finished turn, so callers (and tests) can tell a silent
/// short task from a notification that the system refused to show.
public enum PrismLongTaskDeliveryOutcome: String, Equatable, Sendable {
    case notTracked
    case shortTask
    case delivered
    case permissionDenied
    case deliveryFailed
}

/// Tracks chat turns and notifies when one runs longer than the threshold.
///
/// A turn shorter than 30 seconds is the normal case and must stay silent; the
/// notification is only a signal that the user may switch away.
@MainActor
public final class PrismLongTaskMonitor: ObservableObject {
    public static let defaultThreshold: TimeInterval = 30

    public struct ActiveTask: Equatable, Sendable {
        public let id: UUID
        public let label: String
        public let startedAt: Date
    }

    private let scheduler: any PrismUserNotificationScheduling
    private let permissions: PrismNotificationPermissionController?
    private let now: () -> Date
    private var activeTasks: [UUID: ActiveTask] = [:]

    public private(set) var threshold: TimeInterval
    /// Last decision made by `finish`, for diagnostics and tests.
    public private(set) var lastOutcome: PrismLongTaskDeliveryOutcome?

    public init(
        threshold: TimeInterval = PrismLongTaskMonitor.defaultThreshold,
        scheduler: any PrismUserNotificationScheduling = PrismUserNotificationScheduler(),
        permissions: PrismNotificationPermissionController? = nil,
        now: @escaping () -> Date = { Date() }
    ) {
        self.threshold = max(1, threshold)
        self.scheduler = scheduler
        self.permissions = permissions
        self.now = now
    }

    public var activeTaskCount: Int { activeTasks.count }

    public func isTracking(_ id: UUID) -> Bool { activeTasks[id] != nil }

    public func setThreshold(_ value: TimeInterval) {
        threshold = max(1, value)
    }

    public func start(id: UUID, label: String) {
        activeTasks[id] = ActiveTask(id: id, label: label, startedAt: now())
    }

    /// Finishes a turn. Returns true only when a notification was actually
    /// delivered — short turns, unknown ids, refused permission and cancelled
    /// turns return false.
    @discardableResult
    public func finish(id: UUID, language: AppLanguage = .russian) async -> Bool {
        guard let task = activeTasks.removeValue(forKey: id) else {
            lastOutcome = .notTracked
            return false
        }
        let elapsed = max(0, now().timeIntervalSince(task.startedAt))
        // The requirement is “longer than 30 seconds”, so the threshold itself
        // stays silent.
        guard elapsed > threshold else {
            lastOutcome = .shortTask
            return false
        }

        // Ask (and cache) the permission before delivery. A refusal is a normal
        // answer: the turn completes, the notification is skipped, and the app
        // says so once instead of retrying the system prompt every turn.
        if let permissions {
            var permission = await permissions.refresh()
            if permission == .notDetermined {
                permission = await permissions.requestIfNeeded()
            }
            guard permission.canDeliver else {
                lastOutcome = .permissionDenied
                return false
            }
        }

        let notification = Self.notification(
            for: task,
            elapsed: elapsed,
            language: language
        )
        let delivered = await scheduler.deliver(notification)
        lastOutcome = delivered ? .delivered : .deliveryFailed
        return delivered
    }

    public func cancel(id: UUID) {
        guard let task = activeTasks.removeValue(forKey: id) else { return }
        Task { await scheduler.cancel(identifier: Self.identifier(for: task.id)) }
    }

    public static func identifier(for id: UUID) -> String {
        "prism.long-task.\(id.uuidString)"
    }

    public static func notification(
        for task: ActiveTask,
        elapsed: TimeInterval,
        language: AppLanguage
    ) -> PrismLongTaskNotification {
        let seconds = max(1, Int(elapsed.rounded()))
        let label = task.label.trimmingCharacters(in: .whitespacesAndNewlines)
        let body: String
        if label.isEmpty {
            body = language.localized(
                russian: "Задача выполнялась \(seconds) с и завершена.",
                english: "The task ran for \(seconds) s and finished."
            )
        } else {
            body = language.localized(
                russian: "«\(label)» выполнялась \(seconds) с и завершена.",
                english: "“\(label)” ran for \(seconds) s and finished."
            )
        }
        return PrismLongTaskNotification(
            identifier: identifier(for: task.id),
            title: language.localized(
                russian: "Задача завершена",
                english: "Task finished"
            ),
            body: body
        )
    }
}
