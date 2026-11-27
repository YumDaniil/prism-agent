import Foundation

public struct PrismServiceStatus: Equatable, Sendable {
    public let isConnected: Bool
    public let label: String

    public init(isConnected: Bool, label: String) {
        self.isConnected = isConnected
        self.label = label
    }
}

public enum PrismExecutionStatus: String, Equatable, Sendable {
    case success
    case partial
    case pendingApproval = "pending_approval"
    case failed
    case notVerified = "not_verified"
    case error
    case timeout
    case cancelled

    public var displayName: String {
        displayName(in: .russian)
    }

    func displayName(in language: AppLanguage) -> String {
        switch self {
        case .success: return language.localized(russian: "Завершено", english: "Completed")
        case .partial: return language.localized(russian: "Завершено частично", english: "Partially completed")
        case .pendingApproval: return language.localized(russian: "Ожидает подтверждения", english: "Waiting for approval")
        case .failed: return language.localized(russian: "Не выполнено", english: "Failed")
        case .notVerified: return language.localized(russian: "Не проверено", english: "Unverified")
        case .error: return language.localized(russian: "Ошибка Core", english: "Core error")
        case .timeout: return language.localized(russian: "Тайм-аут", english: "Timed out")
        case .cancelled: return language.localized(russian: "Отменено", english: "Cancelled")
        }
    }
}

public struct PrismGatewaySession: Equatable, Sendable {
    public let runtimeID: String
    public let storedID: String

    public init(runtimeID: String, storedID: String) {
        self.runtimeID = runtimeID
        self.storedID = storedID
    }
}

public enum PrismTranscriptPresentationKind: Equatable, Sendable {
    case user
    case assistant
    case other
    case tool
    case terminalCommand

    public var isToolActivity: Bool {
        self == .tool || self == .terminalCommand
    }
}

public struct PrismProviderCheck: Equatable, Sendable {
    public let status: String
    public let models: Int

    public init(status: String, models: Int) {
        self.status = status
        self.models = models
    }
}

public enum PrismTranscriptContentKind: Equatable, Sendable {
    case markdown
    case terminalCommand
    case plainText
}

public enum PrismTranscriptHorizontalPlacement: Equatable, Sendable {
    case leading
    case trailing
}

public struct PrismTranscriptMessage: Equatable, Sendable {
    public let role: String
    public let text: String?
    public let name: String?
    public let context: String?
    public let timestamp: Double?
    public let rowID: Int?
    public let terminalCommand: String?
    public let attachmentNames: [String]
    public let responseDurationSeconds: Double?
    public let responseCompletedAt: Double?
    /// Reasoning text attached to this assistant answer or to an intermediate
    /// reasoning-only row. Never part of ``text``.
    public let reasoning: String?
    /// Readable tool arguments for a saved tool row.
    public let toolArguments: String?
    /// Bounded tool result/preview for a saved tool row.
    public let toolResult: String?
    /// Live tool calls attached to a final answer before the chat is reloaded.
    public let toolActivities: [PrismToolActivity]
    /// Ordered process events captured from the live stream. Saved history
    /// normally leaves this empty and the transcript rebuilds the chronology
    /// from the interleaved reasoning/tool rows.
    public let processEvents: [PrismProcessEvent]

    public var presentationKind: PrismTranscriptPresentationKind {
        switch role.lowercased() {
        case "user": return .user
        case "assistant": return .assistant
        case "tool": return terminalCommand == nil ? .tool : .terminalCommand
        default: return .other
        }
    }

    public init(
        role: String,
        text: String?,
        name: String? = nil,
        context: String? = nil,
        timestamp: Double? = nil,
        rowID: Int? = nil,
        terminalCommand: String? = nil,
        attachmentNames: [String] = [],
        responseDurationSeconds: Double? = nil,
        responseCompletedAt: Double? = nil,
        reasoning: String? = nil,
        toolArguments: String? = nil,
        toolResult: String? = nil,
        toolActivities: [PrismToolActivity] = [],
        processEvents: [PrismProcessEvent] = []
    ) {
        self.role = role
        self.text = text
        self.name = name
        self.context = context
        self.timestamp = timestamp
        self.rowID = rowID
        self.terminalCommand = terminalCommand
        self.attachmentNames = attachmentNames
        self.responseDurationSeconds = responseDurationSeconds
        self.responseCompletedAt = responseCompletedAt
        self.reasoning = reasoning
        self.toolArguments = toolArguments
        self.toolResult = toolResult
        self.toolActivities = toolActivities
        self.processEvents = processEvents
    }
}

public enum PrismResponseTimingPresentation {
    public static func durationText(_ duration: Double, language: AppLanguage) -> String {
        let safeDuration = duration.isFinite ? max(0, duration) : 0
        let boundedDuration = min(safeDuration, 1_000_000_000_000)
        let totalTenths = Int((boundedDuration * 10).rounded())
        let totalWholeSeconds = totalTenths / 10
        let minutes = totalWholeSeconds / 60
        let seconds = Double(totalWholeSeconds % 60) + Double(totalTenths % 10) / 10

        let localeID: String
        switch language {
        case .russian: localeID = "ru_RU"
        case .english: localeID = "en_US"
        case .chinese: localeID = "zh_CN"
        }
        let formatter = NumberFormatter()
        formatter.locale = Locale(identifier: localeID)
        formatter.numberStyle = .decimal
        formatter.usesGroupingSeparator = false
        formatter.minimumFractionDigits = 1
        formatter.maximumFractionDigits = 1
        let secondsText = formatter.string(from: NSNumber(value: seconds)) ?? "0.0"
        let secondsUnit = language.localized(russian: "с", english: "s")
        guard minutes > 0 else { return "\(secondsText) \(secondsUnit)" }

        formatter.minimumFractionDigits = 0
        formatter.maximumFractionDigits = 0
        let minutesText = formatter.string(from: NSNumber(value: minutes)) ?? "\(minutes)"
        let minutesUnit = language.localized(russian: "мин", english: "min")
        return "\(minutesText) \(minutesUnit) \(secondsText) \(secondsUnit)"
    }
}

public enum PrismTranscriptPresentation {
    public static func contentKind(
        for kind: PrismTranscriptPresentationKind,
        hasTerminalCommand: Bool
    ) -> PrismTranscriptContentKind {
        if hasTerminalCommand { return .terminalCommand }
        if kind == .assistant { return .markdown }
        return .plainText
    }

    public static func horizontalPlacement(
        for kind: PrismTranscriptPresentationKind
    ) -> PrismTranscriptHorizontalPlacement {
        kind == .user ? .trailing : .leading
    }

    /// Assistant actions live in the permanent footer now; hovering never gates
    /// them. `hovering` stays in the signature so older call sites keep compiling.
    public static func shouldShowResponseActions(role: String, streaming: Bool, hovering: Bool = false) -> Bool {
        role.caseInsensitiveCompare("assistant") == .orderedSame && !streaming
    }
}

public struct PrismStoredSession: Equatable, Sendable, Identifiable {
    public let id: String
    public let title: String
    public let preview: String
    public let startedAt: Double
    public let messageCount: Int
    public let source: String

    public var storedID: String { id }
}

public struct PrismCoreResult: Equatable, Sendable {
    public let answer: String
    public let status: PrismExecutionStatus
    public let errors: [String]
    public let pendingApprovals: [String]
    public let toolCalls: [String]
    public let sideEffects: [String]
    public let toolCallsReported: Bool
    public let sideEffectsReported: Bool
    /// The level Core actually ran with (`applied_reasoning_level`); `nil` when Core did not report it.
    public let appliedReasoningLevel: PrismReasoningLevel?
    /// True when Core lowered the requested level to the nearest supported one.
    public let reasoningDowngraded: Bool?
    /// Core ran the turn without a usable workspace folder, so file tools were
    /// hidden and answered with an explicit "choose a folder" error. The UI
    /// turns this into the composer banner instead of a red error line.
    public let workspaceRequired: Bool
    /// Machine-readable reason (`workspace_required`, `workspace_invalid`, …).
    public let workspaceError: String?
    /// Model reasoning returned separately from the final answer.
    public let reasoning: String?

    public init(
        answer: String,
        status: PrismExecutionStatus = .success,
        errors: [String] = [],
        pendingApprovals: [String] = [],
        toolCalls: [String] = [],
        sideEffects: [String] = [],
        toolCallsReported: Bool = false,
        sideEffectsReported: Bool = false,
        appliedReasoningLevel: PrismReasoningLevel? = nil,
        reasoningDowngraded: Bool? = nil,
        workspaceRequired: Bool = false,
        workspaceError: String? = nil,
        reasoning: String? = nil
    ) {
        self.answer = answer
        self.status = status
        self.errors = errors
        self.pendingApprovals = pendingApprovals
        self.toolCalls = toolCalls
        self.sideEffects = sideEffects
        self.toolCallsReported = toolCallsReported
        self.sideEffectsReported = sideEffectsReported
        self.appliedReasoningLevel = appliedReasoningLevel
        self.reasoningDowngraded = reasoningDowngraded
        self.workspaceRequired = workspaceRequired
        self.workspaceError = workspaceError
        self.reasoning = reasoning
    }
}

public struct PrismUsageSnapshot: Equatable, Sendable {
    public let available: Bool
    public let model: String
    public let inputTokens: Int
    public let outputTokens: Int
    public let reasoningTokens: Int
    public let promptTokens: Int
    public let completionTokens: Int
    public let totalTokens: Int
    public let apiCalls: Int

    public static let unavailable = PrismUsageSnapshot(
        available: false,
        model: "",
        inputTokens: 0,
        outputTokens: 0,
        reasoningTokens: 0,
        promptTokens: 0,
        completionTokens: 0,
        totalTokens: 0,
        apiCalls: 0
    )

    public init(
        available: Bool,
        model: String,
        inputTokens: Int,
        outputTokens: Int,
        reasoningTokens: Int,
        promptTokens: Int,
        completionTokens: Int,
        totalTokens: Int,
        apiCalls: Int
    ) {
        self.available = available
        self.model = model
        self.inputTokens = inputTokens
        self.outputTokens = outputTokens
        self.reasoningTokens = reasoningTokens
        self.promptTokens = promptTokens
        self.completionTokens = completionTokens
        self.totalTokens = totalTokens
        self.apiCalls = apiCalls
    }
}

struct PrismUsageCountersPresentation: Equatable, Sendable {
    let inputTokens: String
    let outputTokens: String

    init(snapshot: PrismUsageSnapshot) {
        inputTokens = String(snapshot.inputTokens)
        outputTokens = String(snapshot.outputTokens)
    }

    static func developmentNotice(in language: AppLanguage) -> String {
        language.localized(
            russian: "Счётчик использования сейчас в разработке. Показатели могут быть неполными.",
            english: "Usage counters are currently in development. Values may be incomplete."
        )
    }
}

struct PrismCommandCenterUsagePresentation: Equatable, Sendable {
    let developmentNotice: String
    let counters: PrismUsageCountersPresentation?
    let unavailableMessage: String?
    let refreshActionTitle: String
    let refreshButtonTitle: String

    init(snapshot: PrismUsageSnapshot, hasReadError: Bool, language: AppLanguage) {
        developmentNotice = PrismUsageCountersPresentation.developmentNotice(in: language)
        counters = snapshot.available ? PrismUsageCountersPresentation(snapshot: snapshot) : nil

        if hasReadError {
            unavailableMessage = language.localized(
                russian: "Не удалось прочитать локальную статистику этой сессии.",
                english: "Could not read this session’s local usage counters."
            )
        } else if snapshot.available {
            unavailableMessage = nil
        } else {
            unavailableMessage = language.localized(
                russian: "После первого ответа нажмите «Обновить».",
                english: "After the first response, select Refresh."
            )
        }

        refreshActionTitle = language.localized(russian: "Обновить счётчик", english: "Refresh counters")
        refreshButtonTitle = language.localized(russian: "Обновить", english: "Refresh")
    }
}

public struct PrismRPCRequest {
    public typealias EventHandler = @Sendable (String, [String: Any]) async -> Void
    public typealias ServerRequestHandler = @Sendable (String, String, [String: Any], Bool) async -> [String: Any]?
    public typealias ServerRequestCancelHandler = @Sendable (String, String) async -> Void

    public let id: Int
    public let method: String
    public let params: [String: Any]
    private let eventHandler: EventHandler?
    private let serverRequestHandler: ServerRequestHandler?
    private let serverRequestCancelHandler: ServerRequestCancelHandler?

    public init(
        id: Int = 1,
        method: String,
        params: [String: Any],
        eventHandler: EventHandler? = nil,
        serverRequestHandler: ServerRequestHandler? = nil,
        serverRequestCancelHandler: ServerRequestCancelHandler? = nil
    ) {
        self.id = id
        self.method = method
        self.params = params
        self.eventHandler = eventHandler
        self.serverRequestHandler = serverRequestHandler
        self.serverRequestCancelHandler = serverRequestCancelHandler
    }

    public func emit(event: String, payload: [String: Any]) async {
        await eventHandler?(event, payload)
    }

    public func canHandleServerRequest(sessionID: String) -> Bool {
        guard serverRequestHandler != nil else { return false }
        return method == "prism.execute" && params["runtime_session_id"] as? String == sessionID
    }

    public func respondToServerRequest(
        id: String,
        method: String,
        params: [String: Any],
        replayed: Bool = false
    ) async -> [String: Any]? {
        await serverRequestHandler?(id, method, params, replayed)
    }

    public func cancelServerRequest(id: String, reason: String) async {
        await serverRequestCancelHandler?(id, reason)
    }
}

public enum PrismCoreServiceError: Error, CustomStringConvertible, Equatable {
    case invalidResponse(String = "")
    case rpc(code: Int, message: String)
    case transport(String)

    public var description: String {
        switch self {
        case let .invalidResponse(detail):
            return detail.isEmpty ? "Invalid Prism gateway response" : "Invalid Prism gateway response: \(detail)"
        case let .rpc(code, message): return "RPC \(code): \(message)"
        case let .transport(message): return "Transport: \(message)"
        }
    }
}

/// A Prism Core request did not answer inside the client budget.
/// It is separate from `.transport` so the UI can offer a plain "try again" instead of
/// reporting a broken connection.
public struct PrismCoreTimeout: Error, Equatable, CustomStringConvertible, Sendable {
    public let seconds: TimeInterval

    public init(seconds: TimeInterval) {
        self.seconds = seconds
    }

    public var description: String {
        "Prism Core не ответил за \(Int(seconds)) с"
    }
}

/// Prism Core explicitly refused `prism.actions.catalog` for the requested mode.
public struct PrismActionCatalogUnsupported: Error, Equatable, CustomStringConvertible, Sendable {
    public let detail: String

    public init(detail: String = "") {
        self.detail = detail
    }

    public var description: String {
        detail.isEmpty ? "prism.actions.catalog is unsupported" : "prism.actions.catalog is unsupported: \(detail)"
    }
}

public enum PrismActionCatalogSupport {
    public static let method = "prism.actions.catalog"
    /// A hung Core must never leave the action menu on "Loading actions…" forever.
    public static let timeout: TimeInterval = 30

    /// JSON-RPC "method not found" is how a Core build without the catalog answers.
    public static let methodNotFoundCode = -32601

    public static func params(for mode: CoreModeID) -> [String: Any] {
        ["mode": mode.coreModeID]
    }

    /// Classify a transport/RPC failure as "Core does not support the action catalog".
    public static func isUnsupported(_ error: Error) -> Bool {
        guard let serviceError = error as? PrismCoreServiceError else { return false }
        switch serviceError {
        case let .rpc(code, message):
            if code == methodNotFoundCode { return true }
            return mentionsUnsupported(message)
        case let .invalidResponse(detail):
            return mentionsUnsupported(detail)
        case .transport:
            return false
        }
    }

    /// True for the client-side deadline and for older transport timeout wording.
    public static func isTimeout(_ error: Error) -> Bool {
        if error is PrismCoreTimeout { return true }
        guard let serviceError = error as? PrismCoreServiceError,
              case let .transport(message) = serviceError else { return false }
        return message.contains("не ответил за")
    }

    /// A Core build may report the refusal in the result envelope instead of an RPC error.
    public static func reportsUnsupported(_ result: [String: Any]) -> Bool {
        guard let status = result["status"] as? String else { return false }
        let normalized = status.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return normalized == "unsupported" || normalized == "not_supported" || normalized == "unsupported_mode"
    }

    public static func unsupportedMessage(_ result: [String: Any]) -> String {
        for key in ["message", "detail", "reason", "error"] {
            if let value = result[key] as? String, !value.isEmpty { return value }
        }
        return ""
    }

    private static func mentionsUnsupported(_ text: String) -> Bool {
        let normalized = text.lowercased()
        return normalized.contains("unsupported")
            || normalized.contains("method not found")
            || normalized.contains("not implemented")
            || normalized.contains("unknown method")
    }
}

/// Applied values of the two independent automatic-approval switches.
///
/// `enabled` is the original master switch; `irreversible` is the separate
/// full-auto opt-in added in 0.1.6.6.  Core keeps both only in process memory.
public struct PrismAutoApproveSettings: Equatable, Sendable {
    public let enabled: Bool
    public let irreversible: Bool

    public init(enabled: Bool, irreversible: Bool) {
        self.enabled = enabled
        self.irreversible = irreversible
    }
}

public protocol PrismCoreService: Sendable {
    var status: PrismServiceStatus { get }
    func createSession(title: String) async throws -> PrismGatewaySession
    func listSessions(limit: Int) async throws -> [PrismStoredSession]
    func closeSession(runtimeID: String) async throws
    func renameSession(runtimeID: String?, storedID: String?, title: String) async throws -> String
    func deleteSession(storedID: String) async throws
    func resumeSession(storedID: String) async throws -> PrismGatewaySession
    func resumeSession(
        storedID: String,
        onApproval: @escaping @Sendable (PrismApprovalRequest) async -> PrismApprovalDecision,
        onApprovalCancelled: @escaping @Sendable (String, String) async -> Void
    ) async throws -> PrismGatewaySession
    func sessionHistory(runtimeID: String) async throws -> [PrismTranscriptMessage]
    func usageSnapshot(storedSessionID: String, runtimeSessionID: String) async throws -> PrismUsageSnapshot
    /// Live sub-agent roster for the runtime session. Empty when Core has no
    /// delegation registered or does not support the RPC.
    func subagentRoster(runtimeSessionID: String) async throws -> [PrismSubagentRosterEntry]
    func availableCapabilities(for mode: CoreModeID) async throws -> [String]
    /// Applies the owner's global "approve everything without asking" switch.
    func setAutoApproveAllActions(_ enabled: Bool) async throws -> Bool
    /// Applies both switches atomically and returns what Core accepted.
    func setAutoApproveSettings(enabled: Bool, irreversible: Bool) async throws -> PrismAutoApproveSettings
    /// Reads the Mail account fields. The password is never part of the response.
    func mailSettings() async throws -> PrismMailSettings
    /// Saves the Mail account; a non-nil password is written to the macOS Keychain.
    func saveMailSettings(_ settings: PrismMailSettings, password: String?) async throws -> PrismMailSettings
    /// Tests IMAP login + LIST with the draft or saved account.
    func testMailSettings(_ settings: PrismMailSettings, password: String?) async throws -> PrismMailTestOutcome
    func modeActions(mode: CoreModeID) async throws -> [PrismModeAction]
    func modelOptions(refresh: Bool) async throws -> PrismModelCatalog
    func checkProviderKey(providerID: String, apiKey: String) async throws -> PrismProviderCheck
    func resetTransport() async
    func submit(_ text: String, mode: CoreModeID, sessionID: String) async throws -> PrismCoreResult
    func execute(
        _ text: String,
        mode: CoreModeID,
        storedSessionID: String,
        runtimeSessionID: String,
        executionID: String,
        onDelta: @escaping @Sendable (String) async -> Void
    ) async throws -> PrismCoreResult
    func execute(
        _ text: String,
        mode: CoreModeID,
        storedSessionID: String,
        runtimeSessionID: String,
        executionID: String,
        onDelta: @escaping @Sendable (String) async -> Void,
        onApproval: @escaping @Sendable (PrismApprovalRequest) async -> PrismApprovalDecision,
        onApprovalCancelled: @escaping @Sendable (String, String) async -> Void
    ) async throws -> PrismCoreResult
    func execute(
        _ text: String,
        mode: CoreModeID,
        storedSessionID: String,
        runtimeSessionID: String,
        executionID: String,
        capabilities: [String],
        onDelta: @escaping @Sendable (String) async -> Void,
        onApproval: @escaping @Sendable (PrismApprovalRequest) async -> PrismApprovalDecision,
        onApprovalCancelled: @escaping @Sendable (String, String) async -> Void
    ) async throws -> PrismCoreResult
    func execute(
        _ text: String,
        mode: CoreModeID,
        storedSessionID: String,
        runtimeSessionID: String,
        executionID: String,
        capabilities: [String],
        workspaceRoot: String?,
        modelSelection: PrismModelSelection?,
        generationSettings: PrismGenerationSettings,
        actionID: String?,
        reasoningLevel: PrismReasoningLevel?,
        onDelta: @escaping @Sendable (String) async -> Void,
        onApproval: @escaping @Sendable (PrismApprovalRequest) async -> PrismApprovalDecision,
        onApprovalCancelled: @escaping @Sendable (String, String) async -> Void
    ) async throws -> PrismCoreResult
    /// Additive execution seam: the two extra closures receive live reasoning
    /// and tool lifecycle events. Existing clients keep using `execute`.
    func executeWithProcess(
        _ text: String,
        mode: CoreModeID,
        storedSessionID: String,
        runtimeSessionID: String,
        executionID: String,
        capabilities: [String],
        workspaceRoot: String?,
        modelSelection: PrismModelSelection?,
        generationSettings: PrismGenerationSettings,
        actionID: String?,
        reasoningLevel: PrismReasoningLevel?,
        onDelta: @escaping @Sendable (String) async -> Void,
        onApproval: @escaping @Sendable (PrismApprovalRequest) async -> PrismApprovalDecision,
        onApprovalCancelled: @escaping @Sendable (String, String) async -> Void,
        onReasoning: @escaping @Sendable (String) async -> Void,
        onTool: @escaping @Sendable (PrismToolActivity) async -> Void
    ) async throws -> PrismCoreResult
    func cancelExecution(runtimeSessionID: String, executionID: String) async throws -> Bool
}

public extension PrismCoreService {
    func closeSession(runtimeID: String) async throws {
        throw PrismCoreServiceError.transport("session.close is unavailable")
    }

    func renameSession(runtimeID: String?, storedID: String?, title: String) async throws -> String {
        throw PrismCoreServiceError.transport("session title updates are unavailable")
    }

    func deleteSession(storedID: String) async throws {
        throw PrismCoreServiceError.transport("session.delete is unavailable")
    }

    func usageSnapshot(storedSessionID: String, runtimeSessionID: String) async throws -> PrismUsageSnapshot {
        .unavailable
    }

    func subagentRoster(runtimeSessionID: String) async throws -> [PrismSubagentRosterEntry] {
        []
    }

    func availableCapabilities(for mode: CoreModeID) async throws -> [String] {
        []
    }

    func setAutoApproveAllActions(_ enabled: Bool) async throws -> Bool {
        throw PrismCoreServiceError.transport("auto-approval setting is unavailable")
    }

    func setAutoApproveSettings(enabled: Bool, irreversible: Bool) async throws -> PrismAutoApproveSettings {
        let applied = try await setAutoApproveAllActions(enabled)
        return PrismAutoApproveSettings(enabled: applied, irreversible: false)
    }

    func mailSettings() async throws -> PrismMailSettings {
        throw PrismCoreServiceError.transport("mail settings are unavailable")
    }

    func saveMailSettings(_ settings: PrismMailSettings, password: String?) async throws -> PrismMailSettings {
        throw PrismCoreServiceError.transport("mail settings are unavailable")
    }

    func testMailSettings(_ settings: PrismMailSettings, password: String?) async throws -> PrismMailTestOutcome {
        throw PrismCoreServiceError.transport("mail settings are unavailable")
    }

    func modeActions(mode: CoreModeID) async throws -> [PrismModeAction] {
        throw PrismActionCatalogUnsupported(detail: "mode actions are unavailable")
    }

    func modelOptions(refresh: Bool = false) async throws -> PrismModelCatalog {
        .empty
    }

    func resetTransport() async {}

    func checkProviderKey(providerID: String, apiKey: String) async throws -> PrismProviderCheck {
        throw PrismCoreServiceError.transport("provider credential check is unavailable")
    }

    func execute(
        _ text: String,
        mode: CoreModeID,
        storedSessionID: String,
        runtimeSessionID: String,
        executionID: String,
        capabilities: [String],
        onDelta: @escaping @Sendable (String) async -> Void,
        onApproval: @escaping @Sendable (PrismApprovalRequest) async -> PrismApprovalDecision,
        onApprovalCancelled: @escaping @Sendable (String, String) async -> Void
    ) async throws -> PrismCoreResult {
        try await execute(
            text,
            mode: mode,
            storedSessionID: storedSessionID,
            runtimeSessionID: runtimeSessionID,
            executionID: executionID,
            onDelta: onDelta,
            onApproval: onApproval,
            onApprovalCancelled: onApprovalCancelled
        )
    }

    /// Clients that do not stream process events still answer normally; the
    /// new channels are additive and empty rather than a reason to fail.
    func executeWithProcess(
        _ text: String,
        mode: CoreModeID,
        storedSessionID: String,
        runtimeSessionID: String,
        executionID: String,
        capabilities: [String],
        workspaceRoot: String?,
        modelSelection: PrismModelSelection?,
        generationSettings: PrismGenerationSettings,
        actionID: String?,
        reasoningLevel: PrismReasoningLevel?,
        onDelta: @escaping @Sendable (String) async -> Void,
        onApproval: @escaping @Sendable (PrismApprovalRequest) async -> PrismApprovalDecision,
        onApprovalCancelled: @escaping @Sendable (String, String) async -> Void,
        onReasoning: @escaping @Sendable (String) async -> Void,
        onTool: @escaping @Sendable (PrismToolActivity) async -> Void
    ) async throws -> PrismCoreResult {
        _ = onReasoning
        _ = onTool
        return try await execute(
            text,
            mode: mode,
            storedSessionID: storedSessionID,
            runtimeSessionID: runtimeSessionID,
            executionID: executionID,
            capabilities: capabilities,
            workspaceRoot: workspaceRoot,
            modelSelection: modelSelection,
            generationSettings: generationSettings,
            actionID: actionID,
            reasoningLevel: reasoningLevel,
            onDelta: onDelta,
            onApproval: onApproval,
            onApprovalCancelled: onApprovalCancelled
        )
    }

    func resumeSession(
        storedID: String,
        onApproval: @escaping @Sendable (PrismApprovalRequest) async -> PrismApprovalDecision,
        onApprovalCancelled: @escaping @Sendable (String, String) async -> Void
    ) async throws -> PrismGatewaySession {
        try await resumeSession(storedID: storedID)
    }

    func submit(_ text: String, mode: CoreModeID) async throws -> PrismCoreResult {
        try await submit(text, mode: mode, sessionID: UUID().uuidString)
    }

    func execute(
        _ text: String,
        mode: CoreModeID,
        storedSessionID: String,
        runtimeSessionID: String,
        executionID: String,
        onDelta: @escaping @Sendable (String) async -> Void,
        onApproval: @escaping @Sendable (PrismApprovalRequest) async -> PrismApprovalDecision,
        onApprovalCancelled: @escaping @Sendable (String, String) async -> Void
    ) async throws -> PrismCoreResult {
        try await execute(
            text,
            mode: mode,
            storedSessionID: storedSessionID,
            runtimeSessionID: runtimeSessionID,
            executionID: executionID,
            onDelta: onDelta
        )
    }

    func execute(
        _ text: String,
        mode: CoreModeID,
        storedSessionID: String,
        runtimeSessionID: String,
        executionID: String,
        capabilities: [String],
        workspaceRoot: String? = nil,
        modelSelection: PrismModelSelection? = nil,
        generationSettings: PrismGenerationSettings = PrismGenerationSettings(),
        onDelta: @escaping @Sendable (String) async -> Void,
        onApproval: @escaping @Sendable (PrismApprovalRequest) async -> PrismApprovalDecision,
        onApprovalCancelled: @escaping @Sendable (String, String) async -> Void
    ) async throws -> PrismCoreResult {
        try await execute(
            text,
            mode: mode,
            storedSessionID: storedSessionID,
            runtimeSessionID: runtimeSessionID,
            executionID: executionID,
            capabilities: capabilities,
            workspaceRoot: workspaceRoot,
            modelSelection: modelSelection,
            generationSettings: generationSettings,
            actionID: nil,
            reasoningLevel: nil,
            onDelta: onDelta,
            onApproval: onApproval,
            onApprovalCancelled: onApprovalCancelled
        )
    }
}

public final class PrismCoreServiceClient: PrismCoreService, @unchecked Sendable {
    public typealias RPCHandler = (PrismRPCRequest) async throws -> [String: Any]

    private let handler: RPCHandler
    private let rpc: PrismWebSocketRPC?
    private let statusLock = NSLock()
    private var currentStatus: PrismServiceStatus

    public var status: PrismServiceStatus {
        statusLock.lock()
        defer { statusLock.unlock() }
        return currentStatus
    }

    public init(status: PrismServiceStatus = PrismServiceStatus(isConnected: true, label: "Подключено"), handler: @escaping RPCHandler) {
        self.currentStatus = status
        self.handler = handler
        self.rpc = nil
    }

    private init(status: PrismServiceStatus, handler: @escaping RPCHandler, rpc: PrismWebSocketRPC?) {
        self.currentStatus = status
        self.handler = handler
        self.rpc = rpc
    }

    public convenience init(endpoint: URL?) {
        guard let endpoint else {
            self.init(status: PrismServiceStatus(isConnected: false, label: "Нет связи")) { _ in
                throw PrismCoreServiceError.transport("Prism Core endpoint is unavailable in visual-only preview")
            }
            return
        }
        let rpc = PrismWebSocketRPC(endpoint: endpoint)
        self.init(
            status: PrismServiceStatus(isConnected: false, label: "Проверка при первом запросе"),
            handler: { try await rpc.call($0) },
            rpc: rpc
        )
    }

    public func checkProviderKey(providerID: String, apiKey: String) async throws -> PrismProviderCheck {
        let result = try await call("prism.provider.check", params: [
            "provider": providerID,
            "api_key": apiKey
        ], timeout: 30)
        guard let status = result["status"] as? String else {
            throw PrismCoreServiceError.invalidResponse("prism.provider.check omitted status")
        }
        return PrismProviderCheck(status: status, models: result["models"] as? Int ?? 0)
    }

    public func resetTransport() async {
        await rpc?.reset()
        updateStatus(isConnected: false)
    }

    public func createSession(title: String) async throws -> PrismGatewaySession {
        let normalizedTitle = title.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !normalizedTitle.isEmpty else {
            throw PrismCoreServiceError.invalidResponse("session title is required")
        }
        let result = try await call("session.create", params: ["title": normalizedTitle])
        guard let runtimeID = result["session_id"] as? String, !runtimeID.isEmpty,
              let storedID = result["stored_session_id"] as? String, !storedID.isEmpty else {
            throw PrismCoreServiceError.invalidResponse("session.create omitted runtime or stored session ID")
        }
        return PrismGatewaySession(runtimeID: runtimeID, storedID: storedID)
    }

    public func listSessions(limit: Int = 200) async throws -> [PrismStoredSession] {
        let result = try await call("session.list", params: [
            "limit": max(1, min(limit, 500)),
            "include_hidden": false
        ])
        guard let rows = result["sessions"] as? [[String: Any]] else {
            throw PrismCoreServiceError.invalidResponse("session.list omitted sessions")
        }
        return try rows.map { row in
            guard let storedID = row["id"] as? String, !storedID.isEmpty else {
                throw PrismCoreServiceError.invalidResponse("session.list row omitted stored ID")
            }
            return PrismStoredSession(
                id: storedID,
                title: row["title"] as? String ?? "",
                preview: row["preview"] as? String ?? "",
                startedAt: row["started_at"] as? Double ?? 0,
                messageCount: row["message_count"] as? Int ?? 0,
                source: row["source"] as? String ?? ""
            )
        }
    }

    public func closeSession(runtimeID: String) async throws {
        let normalizedID = runtimeID.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !normalizedID.isEmpty else {
            throw PrismCoreServiceError.invalidResponse("runtime session ID is required")
        }
        let result = try await call("session.close", params: ["session_id": normalizedID])
        guard result["closed"] as? Bool != nil else {
            throw PrismCoreServiceError.invalidResponse("session.close omitted closed status")
        }
    }

    public func renameSession(runtimeID: String?, storedID: String?, title: String) async throws -> String {
        let normalizedTitle = title.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !normalizedTitle.isEmpty else {
            throw PrismCoreServiceError.invalidResponse("session title is required")
        }
        let liveID = runtimeID?.trimmingCharacters(in: .whitespacesAndNewlines)
        let savedID = storedID?.trimmingCharacters(in: .whitespacesAndNewlines)
        let targetID: String
        let method: String
        if let liveID, !liveID.isEmpty {
            targetID = liveID
            method = "session.title"
        } else if let savedID, !savedID.isEmpty {
            targetID = savedID
            method = "prism.session.title"
        } else {
            throw PrismCoreServiceError.invalidResponse("session ID is required")
        }

        let updated = try await call(method, params: ["session_id": targetID, "title": normalizedTitle])
        guard updated["title"] as? String == normalizedTitle else {
            throw PrismCoreServiceError.invalidResponse("session title update did not return the requested title")
        }
        let readBack = try await call(method, params: ["session_id": targetID])
        guard let savedTitle = readBack["title"] as? String, savedTitle == normalizedTitle else {
            throw PrismCoreServiceError.invalidResponse("session title read-back did not match the requested title")
        }
        return savedTitle
    }

    public func deleteSession(storedID: String) async throws {
        let normalizedID = storedID.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !normalizedID.isEmpty else {
            throw PrismCoreServiceError.invalidResponse("stored session ID is required")
        }
        let result = try await call("session.delete", params: ["session_id": normalizedID])
        guard result["deleted"] as? String == normalizedID else {
            throw PrismCoreServiceError.invalidResponse("session.delete omitted the stored session ID")
        }
    }

    public func resumeSession(storedID: String) async throws -> PrismGatewaySession {
        let normalizedID = storedID.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !normalizedID.isEmpty else {
            throw PrismCoreServiceError.invalidResponse("stored session ID is required")
        }
        let result = try await call("session.resume", params: [
            "session_id": normalizedID,
            "defer_history": false,
            "omit_messages": false
        ])
        return try Self.decodeGatewaySession(result, fallbackStoredID: normalizedID)
    }

    public func resumeSession(
        storedID: String,
        onApproval: @escaping @Sendable (PrismApprovalRequest) async -> PrismApprovalDecision,
        onApprovalCancelled: @escaping @Sendable (String, String) async -> Void
    ) async throws -> PrismGatewaySession {
        let normalizedID = storedID.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !normalizedID.isEmpty else {
            throw PrismCoreServiceError.invalidResponse("stored session ID is required")
        }
        let request = PrismRPCRequest(
            method: "session.resume",
            params: [
                "session_id": normalizedID,
                "defer_history": false,
                "omit_messages": false
            ],
            serverRequestHandler: { serverRequestID, method, params, replayed in
                guard replayed,
                      method == "approval",
                      let expectedRuntimeID = params["session_id"] as? String,
                      let approval = Self.decodeApprovalRequest(
                        serverRequestID: serverRequestID,
                        params: params,
                        expectedRuntimeID: expectedRuntimeID,
                        replayed: true
                      ) else { return nil }
                return Self.encodeApprovalDecision(await onApproval(approval))
            },
            serverRequestCancelHandler: onApprovalCancelled
        )
        let result = try await call(request)
        return try Self.decodeGatewaySession(result, fallbackStoredID: normalizedID)
    }

    public func sessionHistory(runtimeID: String) async throws -> [PrismTranscriptMessage] {
        let normalizedID = runtimeID.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !normalizedID.isEmpty else {
            throw PrismCoreServiceError.invalidResponse("runtime session ID is required")
        }
        let result = try await call("session.history", params: ["session_id": normalizedID])
        guard let rows = result["messages"] as? [[String: Any]] else {
            throw PrismCoreServiceError.invalidResponse("session.history omitted messages")
        }
        return try rows.map { row in
            guard let role = row["role"] as? String, !role.isEmpty else {
                throw PrismCoreServiceError.invalidResponse("session.history row omitted role")
            }
            let name = row["name"] as? String
            let arguments = row["args"] as? [String: Any]
            let rawCommand = name == "prism_terminal" ? arguments?["command"] as? String : nil
            let terminalCommand = rawCommand?.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty == false ? rawCommand : nil
            let rawReasoning = (row["reasoning"] as? String) ?? (row["reasoning_content"] as? String)
            let reasoning = rawReasoning?.trimmingCharacters(in: .whitespacesAndNewlines)
            let rawText = row["text"] as? String
            let text = role.lowercased() == "assistant"
                ? rawText.map(PrismAnswerText.answerOnly)
                : rawText
            let context = row["context"] as? String
            return PrismTranscriptMessage(
                role: role,
                text: text,
                name: name,
                context: context,
                timestamp: row["timestamp"] as? Double,
                rowID: row["row_id"] as? Int,
                terminalCommand: terminalCommand,
                reasoning: reasoning?.isEmpty == false ? reasoning : nil,
                toolArguments: arguments.map(PrismToolArguments.readableText),
                toolResult: role.lowercased() == "tool" ? context : nil
            )
        }
    }

    public func usageSnapshot(storedSessionID: String, runtimeSessionID: String) async throws -> PrismUsageSnapshot {
        let storedID = storedSessionID.trimmingCharacters(in: .whitespacesAndNewlines)
        let runtimeID = runtimeSessionID.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !storedID.isEmpty, !runtimeID.isEmpty else {
            throw PrismCoreServiceError.invalidResponse("stored and runtime session IDs are required")
        }
        let result = try await call("prism.usage.snapshot", params: [
            "session_id": storedID,
            "runtime_session_id": runtimeID
        ])
        guard result["source"] as? String == "local_runtime" else {
            throw PrismCoreServiceError.invalidResponse("prism.usage.snapshot returned a non-local usage source")
        }
        guard result["scope"] as? String == "session" else {
            throw PrismCoreServiceError.invalidResponse("prism.usage.snapshot returned a non-session usage scope")
        }
        guard let available = result["available"] as? Bool else {
            throw PrismCoreServiceError.invalidResponse("prism.usage.snapshot omitted availability")
        }
        guard let model = result["model"] as? String else {
            throw PrismCoreServiceError.invalidResponse("prism.usage.snapshot omitted model")
        }
        func counter(_ key: String) throws -> Int {
            guard let value = result[key] as? Int, value >= 0 else {
                throw PrismCoreServiceError.invalidResponse("prism.usage.snapshot returned an invalid \(key)")
            }
            return value
        }
        return PrismUsageSnapshot(
            available: available,
            model: model,
            inputTokens: try counter("input_tokens"),
            outputTokens: try counter("output_tokens"),
            reasoningTokens: try counter("reasoning_tokens"),
            promptTokens: try counter("prompt_tokens"),
            completionTokens: try counter("completion_tokens"),
            totalTokens: try counter("total_tokens"),
            apiCalls: try counter("api_calls")
        )
    }

    public func subagentRoster(runtimeSessionID: String) async throws -> [PrismSubagentRosterEntry] {
        let runtimeID = runtimeSessionID.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !runtimeID.isEmpty else {
            throw PrismCoreServiceError.invalidResponse("runtime session ID is required")
        }
        let result = try await call("subagent.list", params: ["session_id": runtimeID], timeout: 10)
        guard let rows = result["subagents"] as? [[String: Any]] else {
            throw PrismCoreServiceError.invalidResponse("subagent.list omitted subagents")
        }
        return rows.compactMap(PrismSubagentRosterEntry.init(row:))
    }

    public func modelOptions(refresh: Bool = false) async throws -> PrismModelCatalog {
        let result = try await call("prism.model.catalog", params: [
            "explicit_only": true,
            "include_unconfigured": false,
            "refresh": refresh
        ], timeout: 60)
        guard let currentProvider = result["provider"] as? String,
              let currentModel = result["model"] as? String,
              let rows = result["providers"] as? [[String: Any]] else {
            throw PrismCoreServiceError.invalidResponse("prism.model.catalog omitted provider, model, or providers")
        }
        let providers = rows.compactMap { row -> PrismModelProvider? in
            guard let id = (row["slug"] as? String) ?? (row["id"] as? String),
                  !id.isEmpty,
                  let name = row["name"] as? String,
                  row["authenticated"] as? Bool == true,
                  let models = row["models"] as? [String] else { return nil }
            return PrismModelProvider(
                id: id,
                name: name,
                models: models.filter { !$0.isEmpty },
                isCurrent: row["is_current"] as? Bool ?? false
            )
        }
        return PrismModelCatalog(currentProvider: currentProvider, currentModel: currentModel, providers: providers)
    }

    public func availableCapabilities(for mode: CoreModeID) async throws -> [String] {
        let result = try await call("prism.capabilities.list", params: [:])
        guard let modes = result["modes"] as? [[String: Any]] else {
            throw PrismCoreServiceError.invalidResponse("prism.capabilities.list omitted modes")
        }
        guard let selected = modes.first(where: { $0["mode_id"] as? String == mode.coreModeID }) else {
            return []
        }
        return try Self.stringArray(selected["capabilities"], field: "capabilities")
    }

    public func setAutoApproveAllActions(_ enabled: Bool) async throws -> Bool {
        let result = try await call(
            "prism.approvals.set_auto_approve",
            params: ["enabled": enabled],
            timeout: 10
        )
        guard let applied = result["enabled"] as? Bool else {
            throw PrismCoreServiceError.invalidResponse(
                "prism.approvals.set_auto_approve omitted enabled"
            )
        }
        guard applied == enabled else {
            throw PrismCoreServiceError.invalidResponse(
                "prism.approvals.set_auto_approve did not apply the requested value"
            )
        }
        return applied
    }

    public func setAutoApproveSettings(
        enabled: Bool,
        irreversible: Bool
    ) async throws -> PrismAutoApproveSettings {
        let result = try await call(
            "prism.approvals.set_auto_approve",
            params: ["enabled": enabled, "irreversible": irreversible],
            timeout: 10
        )
        guard let appliedEnabled = result["enabled"] as? Bool else {
            throw PrismCoreServiceError.invalidResponse(
                "prism.approvals.set_auto_approve omitted enabled"
            )
        }
        return PrismAutoApproveSettings(
            enabled: appliedEnabled,
            irreversible: result["irreversible"] as? Bool ?? false
        )
    }

    public func mailSettings() async throws -> PrismMailSettings {
        let result = try await call("prism.mail.get_config", params: [:], timeout: 10)
        return try PrismMailSettings(rpc: result)
    }

    public func saveMailSettings(
        _ settings: PrismMailSettings,
        password: String?
    ) async throws -> PrismMailSettings {
        var params = Self.mailSettingsParams(settings)
        if let password, !password.isEmpty {
            // Write-only: the password is never decoded back into a UI model.
            params["password"] = password
        }
        let result = try await call("prism.mail.set_config", params: params, timeout: 30)
        return try PrismMailSettings(rpc: result)
    }

    public func testMailSettings(
        _ settings: PrismMailSettings,
        password: String?
    ) async throws -> PrismMailTestOutcome {
        var params = Self.mailSettingsParams(settings)
        if let password, !password.isEmpty {
            params["password"] = password
        }
        params["timeout"] = 15
        let result = try await call("prism.mail.test", params: params, timeout: 25)
        return try PrismMailTestOutcome(rpc: result)
    }

    private static func mailSettingsParams(_ settings: PrismMailSettings) -> [String: Any] {
        [
            "host": settings.host,
            "port": settings.port,
            "username": settings.username,
            "smtp_host": settings.smtpHost,
            "smtp_port": settings.smtpPort,
            "from": settings.fromAddress,
            "mailbox": settings.mailbox
        ]
    }

    public func modeActions(mode: CoreModeID) async throws -> [PrismModeAction] {
        try await modeActions(mode: mode, timeout: PrismActionCatalogSupport.timeout)
    }

    /// The timeout is injectable so a test can prove a hung Core is cut off without waiting 30 s.
    func modeActions(mode: CoreModeID, timeout: TimeInterval) async throws -> [PrismModeAction] {
        let result: [String: Any]
        do {
            result = try await call(
                PrismActionCatalogSupport.method,
                params: PrismActionCatalogSupport.params(for: mode),
                timeout: timeout
            )
        } catch {
            if PrismActionCatalogSupport.isUnsupported(error) {
                throw PrismActionCatalogUnsupported(detail: String(describing: error))
            }
            if PrismActionCatalogSupport.isTimeout(error) {
                throw PrismCoreTimeout(seconds: timeout)
            }
            throw error
        }
        if PrismActionCatalogSupport.reportsUnsupported(result) {
            throw PrismActionCatalogUnsupported(detail: PrismActionCatalogSupport.unsupportedMessage(result))
        }
        guard let rows = result["actions"] as? [[String: Any]] else {
            throw PrismCoreServiceError.invalidResponse("prism.actions.catalog omitted actions")
        }
        return rows.compactMap { row in
            guard let id = (row["id"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines),
                  !id.isEmpty else { return nil }
            let title = (row["title"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            return PrismModeAction(
                id: id,
                title: title.isEmpty ? id : title,
                hint: row["hint"] as? String ?? "",
                instruction: row["instruction"] as? String ?? ""
            )
        }
    }

    public func submit(_ text: String, mode: CoreModeID, sessionID: String) async throws -> PrismCoreResult {
        guard !sessionID.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            throw PrismCoreServiceError.invalidResponse("session_id is required")
        }
        let result = try await call("prism.execute", params: [
            "mode_id": mode.coreModeID,
            "input": text,
            "session_id": sessionID,
            "capabilities": [],
            "workspace": [:]
        ])
        return try Self.decodeCoreResult(result)
    }

    public func execute(
        _ text: String,
        mode: CoreModeID,
        storedSessionID: String,
        runtimeSessionID: String,
        executionID: String,
        onDelta: @escaping @Sendable (String) async -> Void
    ) async throws -> PrismCoreResult {
        try await execute(
            text,
            mode: mode,
            storedSessionID: storedSessionID,
            runtimeSessionID: runtimeSessionID,
            executionID: executionID,
            onDelta: onDelta,
            onApproval: { _ in PrismApprovalDecision(choice: .deny) },
            onApprovalCancelled: { _, _ in }
        )
    }

    public func execute(
        _ text: String,
        mode: CoreModeID,
        storedSessionID: String,
        runtimeSessionID: String,
        executionID: String,
        onDelta: @escaping @Sendable (String) async -> Void,
        onApproval: @escaping @Sendable (PrismApprovalRequest) async -> PrismApprovalDecision,
        onApprovalCancelled: @escaping @Sendable (String, String) async -> Void
    ) async throws -> PrismCoreResult {
        try await execute(
            text,
            mode: mode,
            storedSessionID: storedSessionID,
            runtimeSessionID: runtimeSessionID,
            executionID: executionID,
            capabilities: [],
            onDelta: onDelta,
            onApproval: onApproval,
            onApprovalCancelled: onApprovalCancelled
        )
    }

    public func execute(
        _ text: String,
        mode: CoreModeID,
        storedSessionID: String,
        runtimeSessionID: String,
        executionID: String,
        capabilities: [String],
        onDelta: @escaping @Sendable (String) async -> Void,
        onApproval: @escaping @Sendable (PrismApprovalRequest) async -> PrismApprovalDecision,
        onApprovalCancelled: @escaping @Sendable (String, String) async -> Void
    ) async throws -> PrismCoreResult {
        let storedID = storedSessionID.trimmingCharacters(in: .whitespacesAndNewlines)
        let runtimeID = runtimeSessionID.trimmingCharacters(in: .whitespacesAndNewlines)
        let normalizedExecutionID = executionID.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !storedID.isEmpty, !runtimeID.isEmpty, !normalizedExecutionID.isEmpty else {
            throw PrismCoreServiceError.invalidResponse("stored session, runtime session, and execution IDs are required")
        }
        let request = PrismRPCRequest(
            method: "prism.execute",
            params: [
                "mode_id": mode.coreModeID,
                "input": text,
                "session_id": storedID,
                "runtime_session_id": runtimeID,
                "execution_id": normalizedExecutionID,
                "capabilities": capabilities,
                "workspace": [:]
            ],
            eventHandler: { event, payload in
                guard event == "prism.execution.delta",
                      payload["execution_id"] as? String == normalizedExecutionID,
                      payload["runtime_session_id"] as? String == runtimeID,
                      let text = payload["text"] as? String,
                      !text.isEmpty else { return }
                await onDelta(text)
            },
            serverRequestHandler: { serverRequestID, method, params, replayed in
                guard method == "approval",
                      let request = Self.decodeApprovalRequest(
                        serverRequestID: serverRequestID,
                        params: params,
                        expectedRuntimeID: runtimeID,
                        replayed: replayed
                      ) else { return nil }
                let decision = await onApproval(request)
                var result: [String: Any] = ["choice": decision.choice.rawValue]
                if let all = decision.all { result["all"] = all }
                return result
            },
            serverRequestCancelHandler: onApprovalCancelled
        )
        return try Self.decodeCoreResult(await call(request))
    }

    public func execute(
        _ text: String,
        mode: CoreModeID,
        storedSessionID: String,
        runtimeSessionID: String,
        executionID: String,
        capabilities: [String],
        workspaceRoot: String? = nil,
        modelSelection: PrismModelSelection? = nil,
        generationSettings: PrismGenerationSettings = PrismGenerationSettings(),
        actionID: String? = nil,
        reasoningLevel: PrismReasoningLevel? = nil,
        onDelta: @escaping @Sendable (String) async -> Void,
        onApproval: @escaping @Sendable (PrismApprovalRequest) async -> PrismApprovalDecision,
        onApprovalCancelled: @escaping @Sendable (String, String) async -> Void
    ) async throws -> PrismCoreResult {
        try await executeWithProcess(
            text,
            mode: mode,
            storedSessionID: storedSessionID,
            runtimeSessionID: runtimeSessionID,
            executionID: executionID,
            capabilities: capabilities,
            workspaceRoot: workspaceRoot,
            modelSelection: modelSelection,
            generationSettings: generationSettings,
            actionID: actionID,
            reasoningLevel: reasoningLevel,
            onDelta: onDelta,
            onApproval: onApproval,
            onApprovalCancelled: onApprovalCancelled,
            onReasoning: { _ in },
            onTool: { _ in }
        )
    }

    /// Full execution seam with both live process channels.
    ///
    /// Kept separate from the protocol's `execute` so existing service fakes
    /// keep compiling: reasoning and tool events are additive, not a new
    /// requirement for every client.
    public func executeWithProcess(
        _ text: String,
        mode: CoreModeID,
        storedSessionID: String,
        runtimeSessionID: String,
        executionID: String,
        capabilities: [String],
        workspaceRoot: String? = nil,
        modelSelection: PrismModelSelection? = nil,
        generationSettings: PrismGenerationSettings = PrismGenerationSettings(),
        actionID: String? = nil,
        reasoningLevel: PrismReasoningLevel? = nil,
        onDelta: @escaping @Sendable (String) async -> Void,
        onApproval: @escaping @Sendable (PrismApprovalRequest) async -> PrismApprovalDecision,
        onApprovalCancelled: @escaping @Sendable (String, String) async -> Void,
        onReasoning: @escaping @Sendable (String) async -> Void,
        onTool: @escaping @Sendable (PrismToolActivity) async -> Void
    ) async throws -> PrismCoreResult {
        let storedID = storedSessionID.trimmingCharacters(in: .whitespacesAndNewlines)
        let runtimeID = runtimeSessionID.trimmingCharacters(in: .whitespacesAndNewlines)
        let normalizedExecutionID = executionID.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !storedID.isEmpty, !runtimeID.isEmpty, !normalizedExecutionID.isEmpty else {
            throw PrismCoreServiceError.invalidResponse("stored session, runtime session, and execution IDs are required")
        }
        var workspace: [String: Any] = [:]
        if let workspaceRoot { workspace["workspace_root"] = workspaceRoot }
        if let modelSelection {
            workspace["model_selection"] = [
                "provider": modelSelection.providerID,
                "model": modelSelection.modelID
            ]
        }
        var params: [String: Any] = [
            "mode_id": mode.coreModeID,
            "input": text,
            "session_id": storedID,
            "runtime_session_id": runtimeID,
            "execution_id": normalizedExecutionID,
            "capabilities": capabilities,
            "workspace": workspace,
            "generation_settings": generationSettings.requestPayload
        ]
        // The chosen mode action is a separate Core parameter: the user's own text is never rewritten.
        if let actionID = actionID?.trimmingCharacters(in: .whitespacesAndNewlines), !actionID.isEmpty {
            params["action_id"] = actionID
        }
        let effectiveReasoningLevel = reasoningLevel ?? generationSettings.reasoningLevel
        // Reasoning travels exactly once: the top-level `reasoning_level`.
        params["reasoning_level"] = effectiveReasoningLevel.rawValue
        if var settings = params["generation_settings"] as? [String: Any] {
            // Drop the retired generator effort so Core never receives two reasoning settings.
            settings.removeValue(forKey: "reasoning_effort")
            settings.removeValue(forKey: "reasoning_level")
            params["generation_settings"] = settings
        }
        let attachmentPayloads = ComposerAttachmentExecutionContext.payloads
        if !attachmentPayloads.isEmpty {
            params["attachments"] = attachmentPayloads.map(\.rpcParameters)
        }
        let request = PrismRPCRequest(
            method: "prism.execute",
            params: params,
            eventHandler: { event, payload in
                guard payload["execution_id"] as? String == normalizedExecutionID,
                      payload["runtime_session_id"] as? String == runtimeID else { return }
                switch event {
                case "prism.execution.delta":
                    guard let text = payload["text"] as? String, !text.isEmpty else { return }
                    await onDelta(text)
                case "prism.execution.reasoning":
                    guard let text = payload["text"] as? String, !text.isEmpty else { return }
                    await onReasoning(text)
                case "prism.execution.tool":
                    guard let activity = Self.decodeToolActivity(payload) else { return }
                    await onTool(activity)
                default:
                    return
                }
            },
            serverRequestHandler: { serverRequestID, method, params, replayed in
                guard method == "approval",
                      let request = Self.decodeApprovalRequest(
                        serverRequestID: serverRequestID,
                        params: params,
                        expectedRuntimeID: runtimeID,
                        replayed: replayed
                      ) else { return nil }
                let decision = await onApproval(request)
                var result: [String: Any] = ["choice": decision.choice.rawValue]
                if let all = decision.all { result["all"] = all }
                return result
            },
            serverRequestCancelHandler: onApprovalCancelled
        )
        return try Self.decodeCoreResult(await call(request))
    }

    public func cancelExecution(runtimeSessionID: String, executionID: String) async throws -> Bool {
        let runtimeID = runtimeSessionID.trimmingCharacters(in: .whitespacesAndNewlines)
        let normalizedExecutionID = executionID.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !runtimeID.isEmpty, !normalizedExecutionID.isEmpty else {
            throw PrismCoreServiceError.invalidResponse("runtime session and execution IDs are required")
        }
        let response = try await call("session.interrupt", params: [
            "session_id": runtimeID,
            "expected_prism_execution_id": normalizedExecutionID
        ])
        guard let status = response["status"] as? String else {
            throw PrismCoreServiceError.invalidResponse("session.interrupt response status is missing")
        }
        let interrupted: Bool
        switch status {
        case "interrupted": interrupted = true
        case "not_interrupted": interrupted = false
        default: throw PrismCoreServiceError.invalidResponse("unknown session.interrupt status")
        }
        if let reported = response["interrupted"] as? Bool, reported != interrupted {
            throw PrismCoreServiceError.invalidResponse("session.interrupt status conflicts with interrupted flag")
        }
        return interrupted
    }

    private func call(_ method: String, params: [String: Any], timeout: TimeInterval? = nil) async throws -> [String: Any] {
        try await call(PrismRPCRequest(method: method, params: params), timeout: timeout)
    }

    private func call(_ request: PrismRPCRequest, timeout: TimeInterval? = nil) async throws -> [String: Any] {
        do {
            let response: [String: Any]
            if let rpc {
                response = try await rpc.call(request, timeout: timeout)
            } else if let timeout, timeout > 0 {
                response = try await Self.callHandler(handler, request: request, timeout: timeout)
            } else {
                response = try await handler(request)
            }
            updateStatus(isConnected: true)
            return response
        } catch {
            let gatewayResponded: Bool
            if let serviceError = error as? PrismCoreServiceError {
                switch serviceError {
                case .rpc, .invalidResponse: gatewayResponded = true
                case .transport: gatewayResponded = false
                }
            } else {
                gatewayResponded = false
            }
            updateStatus(isConnected: gatewayResponded)
            throw error
        }
    }

    /// The preview/test handler has no WebSocket deadline of its own, so the same
    /// client budget is enforced here. Without this, a stub that never returns would
    /// keep the menu on "Loading actions…" forever.
    private static func callHandler(
        _ handler: @escaping RPCHandler,
        request: PrismRPCRequest,
        timeout: TimeInterval
    ) async throws -> [String: Any] {
        try await withThrowingTaskGroup(of: [String: Any].self) { group in
            group.addTask { try await handler(request) }
            group.addTask {
                try await Task.sleep(nanoseconds: UInt64(max(0, timeout) * 1_000_000_000))
                throw PrismCoreTimeout(seconds: timeout)
            }
            guard let result = try await group.next() else {
                throw PrismCoreTimeout(seconds: timeout)
            }
            group.cancelAll()
            return result
        }
    }

    private func updateStatus(isConnected: Bool) {
        statusLock.lock()
        currentStatus = PrismServiceStatus(
            isConnected: isConnected,
            label: isConnected ? "Подключено" : "Нет связи"
        )
        statusLock.unlock()
    }

    private static func stringArray(_ value: Any?, field: String) throws -> [String] {
        guard let value else { return [] }
        guard let values = value as? [String] else {
            throw PrismCoreServiceError.invalidResponse("\(field) must be a string array")
        }
        return values
    }

    private static func decodeGatewaySession(
        _ result: [String: Any],
        fallbackStoredID: String
    ) throws -> PrismGatewaySession {
        guard let runtimeID = result["session_id"] as? String, !runtimeID.isEmpty else {
            throw PrismCoreServiceError.invalidResponse("session.resume omitted runtime session ID")
        }
        let resolvedStoredID = (result["session_key"] as? String)
            ?? (result["stored_session_id"] as? String)
            ?? fallbackStoredID
        return PrismGatewaySession(runtimeID: runtimeID, storedID: resolvedStoredID)
    }

    private static func encodeApprovalDecision(_ decision: PrismApprovalDecision) -> [String: Any] {
        var result: [String: Any] = ["choice": decision.choice.rawValue]
        if let all = decision.all { result["all"] = all }
        return result
    }

    /// Decode one `prism.execution.tool` event. The complete phase replaces the
    /// start phase for the same tool-call id, so `PrismStreamingMessageState`
    /// keeps a single row per call.
    static func decodeToolActivity(_ payload: [String: Any]) -> PrismToolActivity? {
        guard let name = payload["name"] as? String,
              !name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return nil }
        let argumentsValue = payload["arguments"]
        let argumentsText = PrismToolArguments.readableText(argumentsValue)
        let argumentsObject = argumentsValue as? [String: Any]
        let command = name == "prism_terminal" ? argumentsObject?["command"] as? String : nil
        let result = (payload["result"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines)
        let callID = (payload["tool_call_id"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines)
        let phase = payload["phase"] as? String == "complete" ? "complete" : "start"
        let identifier: String
        if let callID, !callID.isEmpty {
            identifier = callID
        } else {
            identifier = "\(name)-\(phase)-\(argumentsText.hashValue)"
        }
        return PrismToolActivity(
            id: identifier,
            name: name,
            arguments: argumentsText,
            result: result?.isEmpty == false ? result : nil,
            command: command?.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty == false ? command : nil,
            status: phase == "complete" ? .completed : .running
        )
    }

    static func decodeCoreResult(_ result: [String: Any]) throws -> PrismCoreResult {
        guard let rawAnswer = result["final_answer"] as? String else { throw PrismCoreServiceError.invalidResponse() }
        guard let rawStatus = result["status"] as? String,
              let status = PrismExecutionStatus(rawValue: rawStatus) else {
            throw PrismCoreServiceError.invalidResponse("response status is missing or unknown")
        }
        let inlineReasoning = PrismAnswerText.extractedReasoning(from: rawAnswer)
        let answer = PrismAnswerText.answerOnly(rawAnswer)
        let explicitReasoning = (result["reasoning"] as? String)?
            .trimmingCharacters(in: .whitespacesAndNewlines)
        let reasoning = explicitReasoning?.isEmpty == false ? explicitReasoning : inlineReasoning
        let errors = try stringArray(result["errors"], field: "errors")
        let workspaceError = (result["workspace_error"] as? String)
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .flatMap { $0.isEmpty ? nil : $0 }
        // Newer Core sends an explicit flag; older payloads only list the code in
        // `errors`. Either shape must light up the folder banner.
        let workspaceRequired = (result["workspace_required"] as? Bool) == true
            || workspaceError != nil
            || errors.contains("workspace_required")
        return PrismCoreResult(
            answer: answer,
            status: status,
            errors: errors,
            pendingApprovals: try stringArray(result["pending_approvals"], field: "pending_approvals"),
            toolCalls: try stringArray(result["tool_calls"], field: "tool_calls"),
            sideEffects: try stringArray(result["side_effects"], field: "side_effects"),
            toolCallsReported: result["tool_calls"] != nil,
            sideEffectsReported: result["side_effects"] != nil,
            appliedReasoningLevel: decodeAppliedReasoningLevel(result),
            reasoningDowngraded: result["downgraded"] as? Bool,
            workspaceRequired: workspaceRequired,
            workspaceError: workspaceError,
            reasoning: reasoning
        )
    }

    /// `applied_reasoning_level` is the new contract field. Older Core builds only send
    /// `reasoning_level` plus `reasoning_level_status == "applied"`, so that pair is accepted too.
    private static func decodeAppliedReasoningLevel(_ result: [String: Any]) -> PrismReasoningLevel? {
        if let raw = result["applied_reasoning_level"] as? String,
           let level = PrismReasoningLevel(rawValue: raw) {
            return level
        }
        guard result["reasoning_level_status"] as? String == "applied",
              let raw = result["reasoning_level"] as? String else { return nil }
        return PrismReasoningLevel(rawValue: raw)
    }

    static func decodeApprovalRequest(
        serverRequestID: String,
        params: [String: Any],
        expectedRuntimeID: String,
        replayed: Bool
    ) -> PrismApprovalRequest? {
        guard let sessionID = params["session_id"] as? String,
              sessionID == expectedRuntimeID,
              let requestID = params["request_id"] as? String,
              !requestID.isEmpty,
              let rawChoices = params["choices"] as? [String],
              !rawChoices.isEmpty else { return nil }
        let choices = rawChoices.compactMap(PrismApprovalChoice.init(rawValue:))
        guard choices.count == rawChoices.count else { return nil }
        return PrismApprovalRequest(
            serverRequestID: serverRequestID,
            requestID: requestID,
            sessionID: sessionID,
            command: params["command"] as? String ?? "",
            description: params["description"] as? String ?? "",
            choices: choices,
            allowPermanent: params["allow_permanent"] as? Bool,
            allowSession: params["allow_session"] as? Bool,
            smartDenied: params["smart_denied"] as? Bool,
            toolName: params["tool_name"] as? String,
            replayed: replayed
        )
    }
}

private actor PrismWebSocketRPC {
    private struct PendingCall {
        let continuation: CheckedContinuation<[String: Any], Error>
        let request: PrismRPCRequest
    }

    private struct ActiveServerRequest {
        let request: PrismRPCRequest
        let token: UUID
    }

    private let endpoint: URL
    private var task: URLSessionWebSocketTask?
    private var receiverTask: Task<Void, Never>?
    private var nextID = 1
    private var pending: [Int: PendingCall] = [:]
    private var activeServerRequests: [String: ActiveServerRequest] = [:]

    init(endpoint: URL) {
        self.endpoint = endpoint
    }

    func call(_ request: PrismRPCRequest, timeout: TimeInterval? = nil) async throws -> [String: Any] {
        connectIfNeeded()
        guard let task else { throw PrismCoreServiceError.transport("WebSocket is unavailable") }
        let id = nextID
        nextID += 1
        let payload: [String: Any] = ["jsonrpc": "2.0", "id": id, "method": request.method, "params": request.params]
        guard JSONSerialization.isValidJSONObject(payload) else { throw PrismCoreServiceError.invalidResponse("request is not JSON") }
        let data = try JSONSerialization.data(withJSONObject: payload)
        guard let text = String(data: data, encoding: .utf8) else {
            throw PrismCoreServiceError.invalidResponse("request is not UTF-8")
        }
        if let timeout, timeout > 0 {
            Task { [weak self] in
                try? await Task.sleep(nanoseconds: UInt64(timeout * 1_000_000_000))
                await self?.expire(id: id, timeout: timeout)
            }
        }
        return try await withCheckedThrowingContinuation { continuation in
            pending[id] = PendingCall(continuation: continuation, request: request)
            Task { [weak self] in
                do {
                    try await task.send(.string(text))
                } catch {
                    await self?.connectionFailed(task, error: error)
                }
            }
        }
    }

    private func expire(id: Int, timeout: TimeInterval) {
        guard let call = pending.removeValue(forKey: id) else { return }
        call.continuation.resume(throwing: PrismCoreTimeout(seconds: timeout))
    }

    func reset() {
        receiverTask?.cancel()
        receiverTask = nil
        task?.cancel(with: .goingAway, reason: nil)
        task = nil
        let calls = pending.values
        pending.removeAll()
        for call in calls {
            call.continuation.resume(throwing: PrismCoreServiceError.transport(
                "Соединение с Prism Core перезапущено"
            ))
        }
        activeServerRequests.removeAll()
    }

    private func connectIfNeeded() {
        guard task == nil else { return }
        let connection = URLSession.shared.webSocketTask(with: endpoint)
        task = connection
        connection.resume()
        receiverTask = Task { [weak self] in
            guard let self else { return }
            await self.receiveLoop(on: connection)
        }
    }

    private func receiveLoop(on connection: URLSessionWebSocketTask) async {
        do {
            while !Task.isCancelled {
                let message = try await connection.receive()
                let responseData: Data
                switch message {
                case let .data(data): responseData = data
                case let .string(text):
                    guard let data = text.data(using: .utf8) else {
                        throw PrismCoreServiceError.invalidResponse("text frame is not UTF-8")
                    }
                    responseData = data
                @unknown default:
                    throw PrismCoreServiceError.invalidResponse()
                }
                guard let response = try JSONSerialization.jsonObject(with: responseData) as? [String: Any] else {
                    throw PrismCoreServiceError.invalidResponse("frame is not an object")
                }
                await route(response)
            }
        } catch {
            connectionFailed(connection, error: error)
        }
    }

    private func route(_ response: [String: Any]) async {
        if response["method"] as? String == "event" {
            guard let params = response["params"] as? [String: Any],
                  let event = params["type"] as? String else { return }
            let payload = params["payload"] as? [String: Any] ?? [:]
            if event == "request.cancel",
               let serverRequestID = payload["id"] as? String,
               let activeRequest = activeServerRequests.removeValue(forKey: serverRequestID) {
                let reason = payload["reason"] as? String ?? "cancelled"
                Task {
                    await activeRequest.request.cancelServerRequest(id: serverRequestID, reason: reason)
                }
            }
            let requests = pending.values.map(\.request)
            for request in requests {
                await request.emit(event: event, payload: payload)
            }
            return
        }
        if let serverRequestID = response["id"] as? String,
           let method = response["method"] as? String {
            let params = response["params"] as? [String: Any] ?? [:]
            let runtimeID = params["session_id"] as? String ?? ""
            guard let request = pending.values.map(\.request).first(where: {
                $0.canHandleServerRequest(sessionID: runtimeID)
            }) else {
                await sendServerRequestResponse(serverRequestID, result: nil)
                return
            }
            await startServerRequest(
                serverRequestID,
                method: method,
                params: params,
                request: request,
                replayed: false
            )
            return
        }
        guard let id = response["id"] as? Int,
              let call = pending.removeValue(forKey: id) else { return }
        if let error = response["error"] as? [String: Any] {
            call.continuation.resume(throwing: PrismCoreServiceError.rpc(
                code: error["code"] as? Int ?? -1,
                message: error["message"] as? String ?? "unknown error"
            ))
            return
        }
        guard let result = response["result"] as? [String: Any] else {
            call.continuation.resume(throwing: PrismCoreServiceError.invalidResponse("response has neither error nor result"))
            return
        }
        await replayOpenRequests(from: result, for: call.request)
        call.continuation.resume(returning: result)
    }

    private func replayOpenRequests(from result: [String: Any], for request: PrismRPCRequest) async {
        guard request.method == "session.resume",
              let runtimeID = result["session_id"] as? String,
              let openRequests = result["open_requests"] as? [[String: Any]] else { return }
        for openRequest in openRequests {
            guard let id = openRequest["id"] as? String, !id.isEmpty else { continue }
            guard let method = openRequest["method"] as? String,
                  let params = openRequest["params"] as? [String: Any],
                  params["session_id"] as? String == runtimeID else {
                await sendServerRequestResponse(id, result: nil)
                continue
            }
            await startServerRequest(
                id,
                method: method,
                params: params,
                request: request,
                replayed: true
            )
        }
    }

    private func startServerRequest(
        _ id: String,
        method: String,
        params: [String: Any],
        request: PrismRPCRequest,
        replayed: Bool
    ) async {
        guard activeServerRequests[id] == nil else { return }
        let activeRequest = ActiveServerRequest(request: request, token: UUID())
        activeServerRequests[id] = activeRequest
        Task { [weak self] in
            let result = await request.respondToServerRequest(
                id: id,
                method: method,
                params: params,
                replayed: replayed
            )
            await self?.completeServerRequest(id, token: activeRequest.token, result: result)
        }
    }

    private func completeServerRequest(_ id: String, token: UUID, result: [String: Any]?) async {
        guard activeServerRequests[id]?.token == token else { return }
        activeServerRequests.removeValue(forKey: id)
        await sendServerRequestResponse(id, result: result)
    }

    private func sendServerRequestResponse(_ id: String, result: [String: Any]?) async {
        guard let task else { return }
        var frame: [String: Any] = ["jsonrpc": "2.0", "id": id]
        if let result, JSONSerialization.isValidJSONObject(result) {
            frame["result"] = result
        } else {
            frame["error"] = [
                "code": -32601,
                "message": "no handler for server request"
            ]
        }
        guard JSONSerialization.isValidJSONObject(frame),
              let data = try? JSONSerialization.data(withJSONObject: frame),
              let text = String(data: data, encoding: .utf8) else { return }
        do {
            try await task.send(.string(text))
        } catch {
            connectionFailed(task, error: error)
        }
    }

    private func connectionFailed(_ connection: URLSessionWebSocketTask, error: Error) {
        guard task === connection else { return }
        task = nil
        receiverTask?.cancel()
        receiverTask = nil
        connection.cancel(with: .goingAway, reason: nil)
        let calls = pending.values
        pending.removeAll()
        for call in calls {
            call.continuation.resume(throwing: PrismCoreServiceError.transport(String(describing: error)))
        }
        let activeRequests = activeServerRequests
        activeServerRequests.removeAll()
        for (id, activeRequest) in activeRequests {
            Task {
                await activeRequest.request.cancelServerRequest(id: id, reason: "transport_disconnected")
            }
        }
    }
}

