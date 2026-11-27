import Foundation

public enum CoreModeID: String, CaseIterable, Identifiable, Sendable {
    case universal
    case coderMini = "coder-mini"
    case research
    case automation
    case documents

    public var id: String { rawValue }

    public var coreModeID: String {
        self == .coderMini ? "coder" : rawValue
    }

    public var title: String {
        switch self {
        case .universal: return "Universal"
        case .coderMini: return "Coder Mini"
        case .research: return "Research"
        case .automation: return "Automation"
        case .documents: return "Documents"
        }
    }

    public var symbol: String {
        switch self {
        case .universal: return "sparkles"
        case .coderMini: return "chevron.left.forwardslash.chevron.right"
        case .research: return "magnifyingglass"
        case .automation: return "gearshape.2"
        case .documents: return "doc.text"
        }
    }
}

public struct CoreMode: Identifiable, Equatable, Sendable {
    public let id: CoreModeID
    public let isExecutable: Bool
    public let availabilityNote: String?

    public init(id: CoreModeID, isExecutable: Bool = true, availabilityNote: String? = nil) {
        self.id = id
        self.isExecutable = isExecutable
        self.availabilityNote = availabilityNote
    }
}

public struct PrismModelSelection: Codable, Equatable, Sendable {
    public let providerID: String
    public let modelID: String
    public let providerName: String

    public init(providerID: String, modelID: String, providerName: String) {
        self.providerID = providerID
        self.modelID = modelID
        self.providerName = providerName
    }
}

/// Identity of one model inside a chat.
/// Model ids repeat across providers, so the provider is part of the key.
public struct PrismModelKey: Hashable, Codable, Sendable, CustomStringConvertible {
    public let providerID: String
    public let modelID: String

    public init(providerID: String, modelID: String) {
        self.providerID = providerID
        self.modelID = modelID
    }

    public init(_ selection: PrismModelSelection) {
        self.init(providerID: selection.providerID, modelID: selection.modelID)
    }

    public var description: String { "\(providerID)/\(modelID)" }
}

/// Chat-level reasoning depth for one Prism execution.
/// The wire value (`off|low|medium|high|xhigh|max|ultra`) is sent to `prism.execute` as `reasoning_level`.
public enum PrismReasoningLevel: String, CaseIterable, Codable, Identifiable, Sendable {
    case off
    case low
    case medium
    case high
    case xhigh
    case max
    case ultra

    public var id: String { rawValue }

    /// The levels the level popover offers while reasoning is on.
    /// `off` is not in this list: the switch is the only way to turn reasoning off.
    public static let choices: [PrismReasoningLevel] = [.low, .medium, .high, .xhigh, .max, .ultra]

    /// Position on the Core ladder; `off` sits below every reasoning level.
    public var rank: Int {
        switch self {
        case .off: return 0
        case .low: return 1
        case .medium: return 2
        case .high: return 3
        case .xhigh: return 4
        case .max: return 5
        case .ultra: return 6
        }
    }

    public var isReasoning: Bool { self != .off }

    /// Short label used next to the switch; level names stay technical in every language.
    public var shortTitle: String {
        switch self {
        case .off: return "off"
        case .low: return "low"
        case .medium: return "med"
        case .high: return "high"
        case .xhigh: return "xhigh"
        case .max: return "max"
        case .ultra: return "ultra"
        }
    }

    /// Alias used by the level popover rows.
    public var title: String { shortTitle }

    /// Nearest level at or below this one that the model supports.
    /// Core performs the same clamp; the client keeps this rule for showing what will happen.
    public func resolved(against supported: [PrismReasoningLevel]) -> PrismReasoningLevel {
        guard !supported.isEmpty else { return self }
        if supported.contains(self) { return self }
        let below = supported
            .filter { $0.rank <= rank }
            .max(by: { $0.rank < $1.rank })
        return below ?? supported.min(by: { $0.rank < $1.rank }) ?? self
    }
}

/// What the reasoning switch and the level button show for the open chat.
///
/// `level` is the user's choice; `ceiling` is the highest level Prism Core has
/// confirmed for this chat's model (learned from `applied_reasoning_level`).
/// While the ceiling is unknown the chosen level is shown as-is.
public struct PrismReasoningState: Equatable, Sendable {
    public var level: PrismReasoningLevel
    public var ceiling: PrismReasoningLevel?

    public init(level: PrismReasoningLevel, ceiling: PrismReasoningLevel? = nil) {
        self.level = level
        self.ceiling = ceiling
    }

    /// Mirrors the "Размышление" switch.
    public var isOn: Bool { level.isReasoning }

    /// Levels the model is known to accept, highest last.
    public var supportedLevels: [PrismReasoningLevel] {
        guard let ceiling else { return PrismReasoningLevel.choices }
        guard ceiling.isReasoning else { return [.off] }
        return PrismReasoningLevel.choices.filter { $0.rank <= ceiling.rank }
    }

    /// The level Prism Core will actually run with: `off` while the switch is off,
    /// otherwise the chosen level clamped down to the model's known ceiling.
    public var effectiveLevel: PrismReasoningLevel {
        guard level.isReasoning else { return .off }
        return level.resolved(against: supportedLevels)
    }

    /// The chosen level that the model cannot run, if any. The UI shows
    /// the effective level plus an "instead of …" note when this is non-nil.
    public var replacedLevel: PrismReasoningLevel? {
        guard level.isReasoning, effectiveLevel != level else { return nil }
        return level
    }
}

/// One row of a reasoning popover, in display order.
public enum PrismReasoningRow: Hashable, Sendable {
    /// The chat-level on/off switch; it is always the first row.
    case toggle
    case level(PrismReasoningLevel)
}

/// Contents of a reasoning popover: the switch first, then the level list.
/// While the switch is off the level list is inert, so the only way back on is the switch.
public struct PrismReasoningPopoverLayout: Equatable, Sendable {
    public let isEnabled: Bool
    public let levels: [PrismReasoningLevel]
    public let rows: [PrismReasoningRow]
    public let isLevelListActive: Bool
    public let selectedLevel: PrismReasoningLevel

    public init(state: PrismReasoningState) {
        isEnabled = state.isOn
        levels = PrismReasoningLevel.choices
        rows = [.toggle] + PrismReasoningLevel.choices.map { .level($0) }
        isLevelListActive = state.isOn
        selectedLevel = state.effectiveLevel
    }
}

/// One mode action button supplied by Prism Core (`prism.actions.catalog`).
/// The native client renders the core copy as-is and never keeps its own action list.
public struct PrismModeAction: Identifiable, Equatable, Sendable {
    public let id: String
    public let title: String
    public let hint: String
    public let instruction: String

    public init(id: String, title: String, hint: String = "", instruction: String = "") {
        self.id = id
        self.title = title
        self.hint = hint
        self.instruction = instruction
    }
}

/// Why a mode-action catalog could not be shown in the "+" menu.
public enum PrismActionCatalogFailure: Equatable, Sendable {
    /// Prism Core answered `unsupported` (or does not know `prism.actions.catalog`).
    case unsupported
    /// The catalog did not answer within the client budget.
    case timedOut
    /// The catalog could not be read for another reason (transport, malformed answer).
    case unavailable
}

/// Plain-language copy for Prism Core failures the user can act on.
///
/// The client never shows a raw JSON-RPC code for an unknown action: the code alone
/// gives no clue that the action list went stale and must be picked again.
public enum PrismExecutionErrorPresentation {
    public static let actionUnavailableCode = 4034
    public static let rejectedRequestCode = 4002

    /// True when Core refused the `action_id` sent with a request.
    public static func isActionRefusal(_ error: Error) -> Bool {
        guard let serviceError = error as? PrismCoreServiceError,
              case let .rpc(code, message) = serviceError else { return false }
        if code == actionUnavailableCode { return true }
        guard code == rejectedRequestCode else { return false }
        let normalized = message.lowercased()
        return normalized.contains("action") || normalized.contains("mode")
    }

    public static func message(for error: Error, language: AppLanguage) -> String {
        if PrismActionCatalogSupport.isTimeout(error) {
            return language.localized(
                russian: "Prism Core не ответил за 30 секунд. Повторите попытку.",
                english: "Prism Core did not answer within 30 seconds. Try again."
            )
        }
        guard let serviceError = error as? PrismCoreServiceError else {
            return String(describing: error)
        }
        switch serviceError {
        case let .rpc(code, _) where code == actionUnavailableCode:
            return language.localized(
                russian: "Это действие больше недоступно в выбранном режиме. Выберите действие заново — список уже обновляется.",
                english: "This action is no longer available in the selected mode. Choose the action again — the list is being refreshed."
            )
        case let .rpc(code, _) where code == rejectedRequestCode:
            return language.localized(
                russian: "Prism Core отклонил запрос. Проверьте режим и выберите действие заново.",
                english: "Prism Core rejected the request. Check the mode and choose the action again."
            )
        case let .transport(message):
            let detail = language.localized(
                russian: "Связь с Prism Core прервалась. Сообщение сохранено — нажмите «Отправить ещё раз».",
                english: "The connection to Prism Core was lost. Your message is saved — select “Send again”."
            )
            return message.isEmpty ? detail : "\(detail) \(message)"
        case let .rpc(code, message):
            return "RPC \(code): \(message)"
        case let .invalidResponse(detail):
            return detail.isEmpty ? "Invalid Prism Core response" : "Invalid Prism Core response: \(detail)"
        }
    }
}

public struct PrismGenerationSettings: Codable, Equatable, Sendable {
    /// Default reasoning depth for chats and models without their own level.
    public var reasoningLevel: PrismReasoningLevel
    public var maxResponseTokens: Int?
    public var maxToolSteps: Int?

    public init(
        reasoningLevel: PrismReasoningLevel = .medium,
        maxResponseTokens: Int? = nil,
        maxToolSteps: Int? = nil
    ) {
        self.reasoningLevel = reasoningLevel
        self.maxResponseTokens = maxResponseTokens.map { min(max($0, 128), 32_768) }
        self.maxToolSteps = maxToolSteps.map { min(max($0, 1), 100) }
    }

    private enum CodingKeys: String, CodingKey {
        case reasoningLevel
        /// The retired generator-level effort. Kept only so saved settings migrate.
        case reasoningEffort
        case maxResponseTokens
        case maxToolSteps
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let level: PrismReasoningLevel
        if let raw = try container.decodeIfPresent(String.self, forKey: .reasoningLevel),
           let stored = PrismReasoningLevel(rawValue: raw) {
            level = stored
        } else if let raw = try container.decodeIfPresent(String.self, forKey: .reasoningEffort) {
            // "auto" was the old default and has no direct ladder equivalent.
            level = PrismReasoningLevel(rawValue: raw) ?? .medium
        } else {
            level = .medium
        }
        self.init(
            reasoningLevel: level,
            maxResponseTokens: try container.decodeIfPresent(Int.self, forKey: .maxResponseTokens),
            maxToolSteps: try container.decodeIfPresent(Int.self, forKey: .maxToolSteps)
        )
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(reasoningLevel.rawValue, forKey: .reasoningLevel)
        try container.encodeIfPresent(maxResponseTokens, forKey: .maxResponseTokens)
        try container.encodeIfPresent(maxToolSteps, forKey: .maxToolSteps)
    }

    /// The request carries reasoning exactly once: as the top-level `reasoning_level`.
    /// `generation_settings` keeps only the response and tool limits.
    public var requestPayload: [String: Any] {
        var payload: [String: Any] = [:]
        if let maxResponseTokens { payload["max_response_tokens"] = maxResponseTokens }
        if let maxToolSteps { payload["max_tool_steps"] = maxToolSteps }
        return payload
    }
}

public struct PrismModelProvider: Equatable, Sendable, Identifiable {
    public let id: String
    public let name: String
    public let models: [String]
    public let isCurrent: Bool

    public init(id: String, name: String, models: [String], isCurrent: Bool = false) {
        self.id = id
        self.name = name
        self.models = models
        self.isCurrent = isCurrent
    }
}

public enum PrismModelProviderSearch {
    public static func filter(_ providers: [PrismModelProvider], query: String) -> [PrismModelProvider] {
        let needle = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !needle.isEmpty else { return providers }

        return providers.compactMap { provider in
            if provider.name.localizedCaseInsensitiveContains(needle)
                || provider.id.localizedCaseInsensitiveContains(needle) {
                return provider
            }

            let matchingModels = provider.models.filter { $0.localizedCaseInsensitiveContains(needle) }
            guard !matchingModels.isEmpty else { return nil }
            return PrismModelProvider(
                id: provider.id,
                name: provider.name,
                models: matchingModels,
                isCurrent: provider.isCurrent
            )
        }
    }
}

public struct PrismModelCatalog: Equatable, Sendable {
    public let currentProvider: String
    public let currentModel: String
    public let providers: [PrismModelProvider]

    public init(currentProvider: String, currentModel: String, providers: [PrismModelProvider]) {
        self.currentProvider = currentProvider
        self.currentModel = currentModel
        self.providers = providers
    }

    public static let empty = PrismModelCatalog(currentProvider: "", currentModel: "", providers: [])
}

public struct PrismToolCapabilityOption: Identifiable, Equatable, Sendable {
    public let id: String
    private let russianTitle: String
    private let englishTitle: String

    public var title: String { russianTitle }

    public func title(in language: AppLanguage) -> String {
        language.localized(russian: russianTitle, english: englishTitle)
    }

    private init(_ id: String, russian: String, english: String) {
        self.id = id
        self.russianTitle = russian
        self.englishTitle = english
    }

    public static func options(for mode: CoreModeID) -> [PrismToolCapabilityOption] {
        let all: [String: PrismToolCapabilityOption] = [
            "file_read": .init("file_read", russian: "Чтение файлов", english: "Read files"),
            "file_write": .init("file_write", russian: "Запись файлов", english: "Write files"),
            "file_delete": .init("file_delete", russian: "Удаление файлов", english: "Delete files"),
            "terminal_execute": .init("terminal_execute", russian: "Выполнение команд", english: "Run commands"),
            "web_search": .init("web_search", russian: "Поиск в интернете", english: "Search the web"),
            "web_extract": .init("web_extract", russian: "Чтение страниц по запросу", english: "Extract web pages"),
            "browser": .init("browser", russian: "Управление браузером", english: "Browser control"),
            "memory_read": .init("memory_read", russian: "Чтение памяти режима", english: "Read mode memory"),
            "memory_write": .init("memory_write", russian: "Запись памяти режима", english: "Write mode memory"),
            "session_state_read": .init("session_state_read", russian: "Поиск по сессиям", english: "Search sessions"),
            "mcp_external": .init("mcp_external", russian: "Внешние инструменты", english: "External tools"),
            "network_write": .init("network_write", russian: "Запись в сеть", english: "Network writes"),
            "publish": .init("publish", russian: "Публикация", english: "Publishing"),
            "schedule": .init("schedule", russian: "Планирование задач", english: "Scheduling"),
            "document_read": .init("document_read", russian: "Чтение документов", english: "Read documents"),
            "document_write": .init("document_write", russian: "Создание документов", english: "Write documents"),
            "delegate": .init("delegate", russian: "Субагенты", english: "Subagents")
        ]
        let ids: [String]
        switch mode {
        case .universal:
            ids = ["file_read", "file_write", "file_delete", "web_search", "web_extract", "memory_read", "memory_write", "session_state_read", "delegate"]
        case .coderMini:
            ids = ["file_read", "file_write", "file_delete", "memory_read", "session_state_read", "delegate"]
        case .research:
            ids = ["file_read", "file_write", "file_delete", "web_search", "web_extract", "browser", "memory_read", "memory_write", "session_state_read"]
        case .automation:
            ids = ["file_read", "file_write", "file_delete", "terminal_execute", "memory_read", "memory_write", "session_state_read", "mcp_external", "network_write", "publish", "schedule"]
        case .documents:
            ids = ["file_read", "file_write", "file_delete", "document_read", "document_write"]
        }
        return ids.compactMap { all[$0] }
    }
}

public enum Destination: String, CaseIterable, Identifiable, Sendable {
    case workspace
    case settings

    public var id: String { rawValue }
}

public enum AccentPreset: String, CaseIterable, Identifiable, Sendable {
    case monochrome, red, orange, amber, yellow, lime, green, mint, teal, cyan, blue, indigo, violet, magenta, pink

    public var id: String { rawValue }
    public var title: String { title(in: .russian) }

    func title(in language: AppLanguage) -> String {
        switch self {
        case .monochrome: return language.localized(russian: "Монохром", english: "Monochrome")
        case .red: return language.localized(russian: "Красный", english: "Red")
        case .orange: return language.localized(russian: "Оранжевый", english: "Orange")
        case .amber: return language.localized(russian: "Янтарный", english: "Amber")
        case .yellow: return language.localized(russian: "Жёлтый", english: "Yellow")
        case .lime: return language.localized(russian: "Лаймовый", english: "Lime")
        case .green: return language.localized(russian: "Зелёный", english: "Green")
        case .mint: return language.localized(russian: "Мятный", english: "Mint")
        case .cyan: return language.localized(russian: "Голубой", english: "Cyan")
        case .blue: return language.localized(russian: "Синий", english: "Blue")
        case .indigo: return language.localized(russian: "Индиго", english: "Indigo")
        case .violet: return language.localized(russian: "Фиолетовый", english: "Violet")
        case .magenta: return language.localized(russian: "Пурпурный", english: "Magenta")
        case .pink: return language.localized(russian: "Розовый", english: "Pink")
        case .teal: return language.localized(russian: "Сдержанный teal", english: "Muted teal")
        }
    }
}

public enum AppLanguage: String, CaseIterable, Identifiable, Sendable {
    case russian = "Русский"
    case english = "English"
    case chinese = "简体中文"

    public var id: String { rawValue }

    func localized(russian: String, english: String) -> String {
        switch self {
        case .russian:
            return russian
        case .english:
            return english
        case .chinese:
            if let translation = PrismSupplementaryChineseLocalizations.translations[english]
                ?? ChineseLocalizations.translations[english] {
                return translation
            }
            let prefixes = ChineseLocalizations.interpolatedPrefixes
                .merging(PrismSupplementaryChineseLocalizations.interpolatedPrefixes) { current, _ in current }
            for (prefix, translatedPrefix) in prefixes.sorted(by: {
                $0.key.count > $1.key.count
            }) where english.hasPrefix(prefix) {
                return translatedPrefix + english.dropFirst(prefix.count)
            }
            return "⟦ZH missing⟧" + english
        }
    }
}

public struct ThemeTokens: Equatable, Sendable {
    public let accent: String
    public let background: String

    public static func forPreset(_ preset: AccentPreset) -> ThemeTokens {
        let accents: [AccentPreset: String] = [
            .monochrome: "#D6D6D6", .red: "#E05252", .orange: "#ED7748",
            .amber: "#D4AE70", .yellow: "#E3CF58", .lime: "#A7C95C",
            .green: "#57B77B", .mint: "#45C3A0", .teal: "#36B5AD",
            .cyan: "#43B9D1", .blue: "#568DE8", .indigo: "#6875DF",
            .violet: "#9B7BEA", .magenta: "#BF6FDB", .pink: "#E678A2"
        ]
        return ThemeTokens(accent: accents[preset] ?? "#D6D6D6", background: "#101112")
    }

    public static func custom(hex: String) -> ThemeTokens? {
        let normalized = hex.trimmingCharacters(in: .whitespacesAndNewlines).uppercased()
        guard normalized.range(of: #"^#[0-9A-F]{6}$"#, options: .regularExpression) != nil else { return nil }
        return ThemeTokens(accent: normalized, background: "#101112")
    }
}

public struct Session: Identifiable, Equatable, Sendable {
    public let id: UUID
    public var title: String
    public var mode: CoreModeID
    public var runtimeID: String?
    public var storedID: String?
    public var messages: [PrismTranscriptMessage]
    /// Chat-scoped reasoning depth; a new chat starts with the level from Settings.
    /// It is the fallback for every model that has no entry in `reasoningLevelsByModel`.
    public var reasoningLevel: PrismReasoningLevel
    /// True when the fallback was chosen by the user inside this chat. A change in
    /// Settings must not overwrite a level the user picked here.
    public var hasCustomReasoningLevel: Bool
    /// Per-model overrides inside this chat. A missing entry means "use `reasoningLevel`".
    public var reasoningLevelsByModel: [PrismModelKey: PrismReasoningLevel]
    /// The level Core actually applied for the latest turn; `nil` until Core reports one.
    public var appliedReasoningLevel: PrismReasoningLevel?
    /// Highest level Core has confirmed for this chat's model. Learned when Core
    /// clamps a request; reset when the chat switches model.
    public var reasoningCeiling: PrismReasoningLevel?
    /// True when Core replaced the chosen level with the nearest supported one.
    public var reasoningDowngraded: Bool
    /// Chat-scoped model choice; restored whenever the chat is opened again.
    public var modelSelection: PrismModelSelection?

    public init(
        id: UUID = UUID(),
        title: String,
        mode: CoreModeID,
        runtimeID: String? = nil,
        storedID: String? = nil,
        messages: [PrismTranscriptMessage] = [],
        reasoningLevel: PrismReasoningLevel = .medium,
        hasCustomReasoningLevel: Bool = false,
        reasoningLevelsByModel: [PrismModelKey: PrismReasoningLevel] = [:],
        modelSelection: PrismModelSelection? = nil,
        appliedReasoningLevel: PrismReasoningLevel? = nil,
        reasoningCeiling: PrismReasoningLevel? = nil,
        reasoningDowngraded: Bool = false
    ) {
        self.id = id
        self.title = title
        self.mode = mode
        self.runtimeID = runtimeID
        self.storedID = storedID
        self.messages = messages
        self.reasoningLevel = reasoningLevel
        self.hasCustomReasoningLevel = hasCustomReasoningLevel
        self.reasoningLevelsByModel = reasoningLevelsByModel
        self.modelSelection = modelSelection
        self.appliedReasoningLevel = appliedReasoningLevel
        self.reasoningCeiling = reasoningCeiling
        self.reasoningDowngraded = reasoningDowngraded
    }

    /// Level for one model: its own entry in this chat, otherwise the chat default.
    public func reasoningLevel(for model: PrismModelKey?) -> PrismReasoningLevel {
        guard let model, let level = reasoningLevelsByModel[model] else { return reasoningLevel }
        return level
    }

    public func hasReasoningOverride(for model: PrismModelKey?) -> Bool {
        guard let model else { return false }
        return reasoningLevelsByModel[model] != nil
    }
}

public enum PrismSessionSearch {
    public static func filter(_ sessions: [Session], query: String) -> [Session] {
        let needle = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !needle.isEmpty else { return sessions }
        return sessions.filter { session in
            session.title.localizedCaseInsensitiveContains(needle)
                || session.mode.title.localizedCaseInsensitiveContains(needle)
                || session.messages.contains { message in
                    message.text?.localizedCaseInsensitiveContains(needle) == true
                }
        }
    }
}

public enum PrismApprovalChoice: String, CaseIterable, Sendable {
    case once
    case session
    case always
    case deny

    func title(in language: AppLanguage) -> String {
        switch self {
        case .once: return language.localized(russian: "Разрешить один раз", english: "Allow once")
        case .session: return language.localized(russian: "Разрешить на сессию", english: "Allow for session")
        case .always: return language.localized(russian: "Разрешить всегда", english: "Always allow")
        case .deny: return language.localized(russian: "Отклонить", english: "Deny")
        }
    }
}

public struct PrismApprovalRequest: Identifiable, Equatable, Sendable {
    public let serverRequestID: String
    public let requestID: String
    public let sessionID: String
    public let command: String
    public let description: String
    public let choices: [PrismApprovalChoice]
    public let allowPermanent: Bool?
    public let allowSession: Bool?
    public let smartDenied: Bool?
    public let toolName: String?
    public let replayed: Bool

    public var id: String { serverRequestID }

    public init(
        serverRequestID: String,
        requestID: String,
        sessionID: String,
        command: String,
        description: String,
        choices: [PrismApprovalChoice],
        allowPermanent: Bool? = nil,
        allowSession: Bool? = nil,
        smartDenied: Bool? = nil,
        toolName: String? = nil,
        replayed: Bool = false
    ) {
        self.serverRequestID = serverRequestID
        self.requestID = requestID
        self.sessionID = sessionID
        self.command = command
        self.description = description
        self.choices = choices
        self.allowPermanent = allowPermanent
        self.allowSession = allowSession
        self.smartDenied = smartDenied
        self.toolName = toolName
        self.replayed = replayed
    }
}

public struct PrismApprovalDecision: Equatable, Sendable {
    public let choice: PrismApprovalChoice
    public let all: Bool?

    public init(choice: PrismApprovalChoice, all: Bool? = nil) {
        self.choice = choice
        self.all = all
    }
}

/// User-facing name of a chat that has no messages yet.
///
/// The name is intentionally identical for every draft: the old
/// `Сессия N` counter leaked the number of local drafts into the sidebar and
/// made two fresh chats look like different conversations.
enum PrismNewChatTitle {
    static let russian = "Новый чат"
    static let english = "Untitled session"
    static let chinese = "未命名会话"

    static func title(for language: AppLanguage) -> String {
        switch language {
        case .russian: return russian
        case .english: return english
        case .chinese: return chinese
        }
    }
}

/// Creation rules for a draft chat.
///
/// A chat is empty while it has neither a message nor a single character in
/// the composer. Creating another chat from an empty one only produces a row of
/// indistinguishable drafts, so creation is blocked until the current chat has
/// content. A short repeat interval also swallows a double press of ⌘T/⌘N.
enum PrismNewChatPolicy {
    /// Two creation commands closer than this are one user gesture.
    static let repeatInterval: TimeInterval = 0.3

    static func isEmpty(
        messages: [PrismTranscriptMessage],
        draft: String,
        hasActivity: Bool = false
    ) -> Bool {
        messages.isEmpty && draft.isEmpty && !hasActivity
    }

    static func canCreate(
        isEmpty: Bool,
        lastCreation: Date?,
        now: Date,
        repeatInterval: TimeInterval = PrismNewChatPolicy.repeatInterval
    ) -> Bool {
        guard !isEmpty else { return false }
        guard let lastCreation else { return true }
        // Date arithmetic can land a hair below the interval for a value that
        // is exactly 0.3 s; the tiny epsilon keeps the documented boundary.
        return now.timeIntervalSince(lastCreation) >= repeatInterval - 0.000_001
    }
}
