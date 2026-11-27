import Foundation

/// One-line launch answer shown in the window header and in Diagnostics.
///
/// `PrismStartupStatus` already carries the facts; this type only decides how
/// they read inside a narrow chip, so the wording is testable.
struct PrismStartupStatusChipPresentation: Equatable {
    enum Tone: String, Equatable {
        /// Key present and models available.
        case ready
        /// Something is saved but not usable yet (no models, unchecked key).
        case attention
        /// No key or the provider rejected it.
        case problem
    }

    let title: String
    let detail: String
    let symbol: String
    let tone: Tone

    init(status: PrismStartupStatus, language: AppLanguage) {
        detail = status.summary(in: language)
        switch status.keyState {
        case .missing:
            title = language.localized(russian: "Ключ не задан", english: "No key")
            symbol = "key.slash"
            tone = .problem
        case .invalid:
            title = language.localized(russian: "Ключ отклонён", english: "Key rejected")
            symbol = "exclamationmark.triangle"
            tone = .problem
        case .saved, .verified:
            switch status.modelState {
            case .available(let count):
                title = language.localized(
                    russian: "Ключ есть · моделей: \(count)",
                    english: "Key ready · models: \(count)"
                )
                symbol = "checkmark.seal"
                tone = .ready
            case .empty:
                title = language.localized(russian: "Ключ есть · моделей нет", english: "Key ready · no models")
                symbol = "tray"
                tone = .attention
            case .unknown:
                title = language.localized(
                    russian: "Ключ есть · список моделей не загружен",
                    english: "Key ready · models not loaded"
                )
                symbol = "ellipsis.circle"
                tone = .attention
            }
        }
    }
}

/// Turns the raw event stream into the "assistant is working" indicator.
///
/// Core does not emit sub-agent events yet. The center is event-driven on
/// purpose: the moment a stream carries `agent`/`subagent` start and finish
/// events, the indicator switches on, and until then it renders the reserved
/// empty slot described in the release notes.
enum PrismSubagentEventPhase: String, Equatable, Sendable {
    case started
    case finished
    case failed
}

struct PrismSubagentEvent: Equatable, Sendable {
    let id: String
    let name: String?
    let phase: PrismSubagentEventPhase

    /// Recognises `subagent.started`, `agent_started`, `assistant.finished`,
    /// `helper.failed` and friends. Everything else is ignored, so unrelated
    /// RPC events can be forwarded without filtering upstream.
    static func parse(eventName: String, payload: [String: Any]) -> PrismSubagentEvent? {
        let method = eventName.lowercased()
        let mentionsAgent = method.contains("agent") || method.contains("assistant") || method.contains("helper")
        guard mentionsAgent else { return nil }

        let phase: PrismSubagentEventPhase
        if method.contains("fail") || method.contains("error") {
            phase = .failed
        } else if method.contains("start") || method.contains("spawn") || method.contains("begin") {
            phase = .started
        } else if method.contains("finish") || method.contains("done") || method.contains("end") || method.contains("stop") {
            phase = .finished
        } else {
            return nil
        }

        let id = (payload["agent_id"] as? String)
            ?? (payload["agentId"] as? String)
            ?? (payload["id"] as? String)
            ?? (payload["name"] as? String)
            ?? "assistant"
        let name = (payload["name"] as? String) ?? (payload["label"] as? String)
        return PrismSubagentEvent(id: id, name: name, phase: phase)
    }
}

/// One running child as the indicator renders it: task label plus start time.
struct PrismSubagentTask: Identifiable, Equatable, Sendable {
    let id: String
    let name: String?
    let startedAt: Date

    var label: String {
        let trimmed = name?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        return trimmed.isEmpty ? id : trimmed
    }

    func elapsed(at date: Date) -> TimeInterval {
        max(0, date.timeIntervalSince(startedAt))
    }
}

/// Compact `m:ss` / `h:mm:ss` duration for a running helper.
enum PrismSubagentDuration {
    static func text(_ interval: TimeInterval) -> String {
        let total = max(0, Int(interval.rounded(.down)))
        let hours = total / 3_600
        let minutes = (total % 3_600) / 60
        let seconds = total % 60
        if hours > 0 {
            return String(format: "%d:%02d:%02d", hours, minutes, seconds)
        }
        return String(format: "%d:%02d", minutes, seconds)
    }
}

/// Live set of running helpers. Thread-safe for the RPC callback, published for
/// the view.
@MainActor
final class PrismSubagentActivityCenter: ObservableObject {
    static let shared = PrismSubagentActivityCenter()

    /// Posted by whoever owns the RPC stream; `object` is the event name and
    /// `userInfo` carries `payload`.
    static let notificationName = Notification.Name("prism.subagent.activity")

    @Published private(set) var running: [PrismSubagentEvent] = []
    @Published private(set) var tasks: [PrismSubagentTask] = []
    @Published private(set) var lastFailure: String?

    private init() {}

    var isActive: Bool { !tasks.isEmpty }

    var activeCount: Int { tasks.count }

    func apply(_ event: PrismSubagentEvent) {
        apply(event, at: Date())
    }

    func apply(_ event: PrismSubagentEvent, at date: Date) {
        switch event.phase {
        case .started:
            guard !tasks.contains(where: { $0.id == event.id }) else { return }
            running.append(event)
            tasks.append(PrismSubagentTask(id: event.id, name: event.name, startedAt: date))
        case .finished, .failed:
            running.removeAll { $0.id == event.id }
            tasks.removeAll { $0.id == event.id }
            lastFailure = event.phase == .failed ? (event.name ?? event.id) : nil
        }
    }

    func apply(eventName: String, payload: [String: Any]) {
        guard let event = PrismSubagentEvent.parse(eventName: eventName, payload: payload) else { return }
        apply(event)
    }

    func reset() {
        running.removeAll()
        tasks.removeAll()
        lastFailure = nil
    }

    /// `nil` when nothing runs: the indicator is hidden entirely.
    func statusText(in language: AppLanguage) -> String? {
        guard isActive else { return nil }
        return Self.activityTitle(count: tasks.count, in: language)
    }

    /// "3 субагента работают" with Russian plural forms and a matching English
    /// label. Kept static so the wording is testable without a live stream.
    static func activityTitle(count: Int, in language: AppLanguage) -> String {
        let value = max(0, count)
        switch language {
        case .russian:
            let remainder100 = value % 100
            let remainder10 = value % 10
            if remainder100 >= 11 && remainder100 <= 14 {
                return "\(value) субагентов работают"
            }
            switch remainder10 {
            case 1: return "\(value) субагент работает"
            case 2...4: return "\(value) субагента работают"
            default: return "\(value) субагентов работают"
            }
        case .english:
            return value == 1 ? "1 subagent working" : "\(value) subagents working"
        case .chinese:
            return "\(value) 个子代理正在工作"
        }
    }
}

// MARK: - Live roster

/// One child returned by `subagent.list` while a Prism execution is running.
public struct PrismSubagentRosterEntry: Equatable, Sendable, Identifiable {
    public let id: String
    public let name: String?
    public let status: String?

    public init(id: String, name: String? = nil, status: String? = nil) {
        self.id = id
        self.name = name
        self.status = status
    }

    init?(row: [String: Any]) {
        guard let id = (row["subagent_id"] as? String) ?? (row["id"] as? String),
              !id.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return nil }
        let rawName = (row["goal"] as? String) ?? (row["name"] as? String)
        self.id = id
        self.name = rawName.map(Self.shortName)
        self.status = row["status"] as? String
    }

    var isFailed: Bool {
        guard let normalized = status?.lowercased() else { return false }
        return normalized.contains("fail") || normalized.contains("error")
    }

    /// Goals can be a paragraph; the header chip only has room for a label.
    static func shortName(_ value: String) -> String {
        let trimmed = value.trimmingCharacters(in: .whitespacesAndNewlines)
        guard trimmed.count > 48 else { return trimmed }
        return String(trimmed.prefix(47)) + "…"
    }

    var event: PrismSubagentEvent {
        PrismSubagentEvent(id: id, name: name, phase: isFailed ? .failed : .started)
    }
}

/// Difference between two roster snapshots.
///
/// The RPC lists only running children, so a disappeared id is a finished
/// child. Keeping the diff pure makes the start/finish publication testable
/// without a live Core.
struct PrismSubagentRosterDiff: Equatable {
    let started: [PrismSubagentRosterEntry]
    let finished: [PrismSubagentRosterEntry]
    let failed: [PrismSubagentRosterEntry]

    static func between(
        previous: [PrismSubagentRosterEntry],
        current: [PrismSubagentRosterEntry]
    ) -> PrismSubagentRosterDiff {
        let previousByID = Dictionary(previous.map { ($0.id, $0) }, uniquingKeysWith: { first, _ in first })
        let currentByID = Dictionary(current.map { ($0.id, $0) }, uniquingKeysWith: { first, _ in first })

        let failed = current.filter { entry in
            entry.isFailed && !(previousByID[entry.id]?.isFailed ?? false)
        }
        let failedIDs = Set(failed.map(\.id))
        let started = current.filter { entry in
            !entry.isFailed && previousByID[entry.id] == nil
        }
        let finished = previous.filter { entry in
            currentByID[entry.id] == nil && !failedIDs.contains(entry.id)
        }
        return PrismSubagentRosterDiff(started: started, finished: finished, failed: failed)
    }

    var isEmpty: Bool { started.isEmpty && finished.isEmpty && failed.isEmpty }
}

@MainActor
enum PrismSubagentEventPublisher {
    /// Applies the event to the shared indicator and broadcasts it for any view
    /// that observes `PrismSubagentActivityCenter.notificationName`.
    static func publish(
        _ event: PrismSubagentEvent,
        center: PrismSubagentActivityCenter = .shared
    ) {
        center.apply(event)
        var payload: [String: Any] = ["agent_id": event.id]
        if let name = event.name { payload["name"] = name }
        NotificationCenter.default.post(
            name: PrismSubagentActivityCenter.notificationName,
            object: event.notificationName,
            userInfo: payload
        )
    }
}

extension PrismSubagentEvent {
    var notificationName: String {
        switch phase {
        case .started: return "subagent.started"
        case .finished: return "subagent.finished"
        case .failed: return "subagent.failed"
        }
    }
}

/// Publishes sub-agent start/finish events while one Prism execution runs.
///
/// Core has no push event for children in the Prism path, but it exposes the
/// live roster through `subagent.list`. The execution layer owns the lifetime:
/// the monitor polls that roster for the duration of the turn and turns each
/// appearance/disappearance into a start/finish event. When the turn ends, any
/// child still listed is reported finished so the header cannot stick.
@MainActor
final class PrismSubagentActivityMonitor {
    typealias RosterLoader = @Sendable (String) async throws -> [PrismSubagentRosterEntry]

    private let loader: RosterLoader
    private let center: PrismSubagentActivityCenter
    private let interval: TimeInterval
    private var task: Task<Void, Never>?
    private var known: [PrismSubagentRosterEntry] = []
    private var runtimeSessionID: String?
    private var consecutiveFailures = 0

    init(
        loader: @escaping RosterLoader,
        center: PrismSubagentActivityCenter = .shared,
        interval: TimeInterval = 1.5
    ) {
        self.loader = loader
        self.center = center
        self.interval = interval
    }

    var isTracking: Bool { task != nil }

    func start(runtimeSessionID: String) {
        stop()
        self.runtimeSessionID = runtimeSessionID
        known = []
        consecutiveFailures = 0
        task = Task { [weak self] in
            while !Task.isCancelled {
                await self?.pollOnce()
                guard !Task.isCancelled else { return }
                let interval = self?.interval ?? 1.5
                try? await Task.sleep(nanoseconds: UInt64(max(interval, 0.1) * 1_000_000_000))
            }
        }
    }

    /// One roster read, applied as events. Exposed for tests.
    func pollOnce() async {
        guard let runtimeSessionID else { return }
        do {
            let entries = try await loader(runtimeSessionID)
            // `stop()` may have run while the RPC was in flight; publishing now
            // would resurrect a chip the end of the turn already closed.
            guard !Task.isCancelled else { return }
            consecutiveFailures = 0
            sync(entries)
        } catch {
            guard !Task.isCancelled else { return }
            consecutiveFailures += 1
            // An older Core without `subagent.list` must not be polled forever.
            if consecutiveFailures >= 3 {
                stop()
            }
        }
    }

    func sync(_ entries: [PrismSubagentRosterEntry]) {
        let diff = PrismSubagentRosterDiff.between(previous: known, current: entries)
        guard !diff.isEmpty else {
            known = entries.filter { !$0.isFailed }
            return
        }
        for entry in diff.started {
            PrismSubagentEventPublisher.publish(entry.event, center: center)
        }
        for entry in diff.failed {
            PrismSubagentEventPublisher.publish(entry.event, center: center)
        }
        for entry in diff.finished {
            PrismSubagentEventPublisher.publish(
                PrismSubagentEvent(id: entry.id, name: entry.name, phase: .finished),
                center: center
            )
        }
        known = entries.filter { !$0.isFailed }
    }

    /// Ends the turn: stop polling and close every child the header still shows.
    func stop() {
        task?.cancel()
        task = nil
        for entry in known {
            PrismSubagentEventPublisher.publish(
                PrismSubagentEvent(id: entry.id, name: entry.name, phase: .finished),
                center: center
            )
        }
        known = []
        runtimeSessionID = nil
    }
}
