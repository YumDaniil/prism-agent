import SwiftUI

/// Boundary guard between the answer channel and reasoning.
///
/// The backend already streams reasoning separately. This guard covers routes
/// that still wrap reasoning in inline tags inside `final_answer`; it only
/// removes explicitly tagged blocks and never guesses at ordinary prose.
enum PrismAnswerText {
    private static let blockPattern = try! NSRegularExpression(
        pattern: #"<(think|thinking|thought|reasoning)\b[^>]*>(.*?)</\1\s*>"#,
        options: [.caseInsensitive, .dotMatchesLineSeparators]
    )

    static func answerOnly(_ text: String) -> String {
        guard !text.isEmpty else { return text }
        let range = NSRange(text.startIndex..<text.endIndex, in: text)
        let cleaned = blockPattern.stringByReplacingMatches(
            in: text,
            options: [],
            range: range,
            withTemplate: ""
        )
        return cleaned.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    static func extractedReasoning(from text: String) -> String {
        guard !text.isEmpty else { return "" }
        let range = NSRange(text.startIndex..<text.endIndex, in: text)
        let matches = blockPattern.matches(in: text, options: [], range: range)
        let blocks = matches.compactMap { match -> String? in
            guard match.numberOfRanges > 2,
                  let blockRange = Range(match.range(at: 2), in: text) else { return nil }
            let block = String(text[blockRange]).trimmingCharacters(in: .whitespacesAndNewlines)
            return block.isEmpty ? nil : block
        }
        return blocks.joined(separator: "\n\n")
    }
}

/// One turn's two independent channels plus the ordered process log.
///
/// Answer deltas can only reach `answer`; reasoning deltas can only reach
/// `reasoning`. The event log is the chronology of the turn: a reasoning
/// fragment starts when reasoning begins after anything else, and every tool
/// call keeps the position where it started while its completion updates the
/// same event in place.
struct PrismStreamingMessageState: Equatable, Sendable {
    private(set) var answer = ""
    private(set) var reasoning = ""
    private(set) var activities: [PrismToolActivity] = []
    private(set) var eventLog = PrismProcessEventLog()

    mutating func appendAnswer(_ delta: String) {
        guard !delta.isEmpty else { return }
        answer += delta
    }

    mutating func appendReasoning(_ delta: String) {
        guard !delta.isEmpty else { return }
        reasoning += delta
        eventLog.appendReasoning(delta)
    }

    mutating func apply(_ activity: PrismToolActivity) {
        if let index = activities.firstIndex(where: { $0.id == activity.id && !activity.id.isEmpty }) {
            activities[index] = activity
        } else {
            activities.append(activity)
        }
        eventLog.apply(activity)
    }

    var process: PrismAnswerProcess? {
        eventLog.events.isEmpty ? nil : PrismAnswerProcess(events: eventLog.events)
    }
}

/// One tool call as the transcript shows it inside the answer's process section.
///
/// The same value is produced from three sources: a live
/// `prism.execution.tool` event, a saved `session.history` tool row, and the
/// terminal command card's legacy fields. Keeping one type means the section
/// renders identically during streaming and after the chat is reopened.
public struct PrismToolActivity: Identifiable, Equatable, Sendable {
    public enum Status: String, Equatable, Sendable {
        case running
        case completed
    }

    public let id: String
    public var name: String
    /// Readable arguments (pretty JSON or a plain command line).
    public var arguments: String
    /// Bounded result/preview from the tool.
    public var result: String?
    /// Terminal commands keep their own block, exactly like the old card.
    public var command: String?
    public var status: Status

    public init(
        id: String,
        name: String,
        arguments: String = "",
        result: String? = nil,
        command: String? = nil,
        status: Status = .completed
    ) {
        self.id = id
        self.name = name
        self.arguments = arguments
        self.result = result
        self.command = command
        self.status = status
    }

    /// `skill_view` / `skill_manage` are skills in the chronology, even when a
    /// start event arrives before the argument payload.
    var isSkillTool: Bool {
        let normalized = name.lowercased()
        return normalized == "skill_view" || normalized == "skill_manage"
    }

    /// Skill name from `skill_view` / `skill_manage` arguments.
    var skillName: String? {
        guard isSkillTool else { return nil }
        return PrismToolArguments.stringValue(named: "name", in: arguments)
            ?? PrismToolArguments.stringValue(named: "skill", in: arguments)
    }
}

enum PrismToolArguments {
    /// Pretty-print a tool's arguments without ever losing information to a
    /// failed cast: scalars become text, dictionaries/lists become sorted JSON.
    static func readableText(_ value: Any?) -> String {
        guard let value else { return "" }
        if let string = value as? String {
            return string
        }
        if JSONSerialization.isValidJSONObject(value),
           let data = try? JSONSerialization.data(
               withJSONObject: value,
               options: [.prettyPrinted, .sortedKeys]
           ),
           let text = String(data: data, encoding: .utf8) {
            return text
        }
        return String(describing: value)
    }

    static func stringValue(named key: String, in arguments: String) -> String? {
        let trimmed = arguments.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty,
              let data = trimmed.data(using: .utf8),
              let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let value = object[key] as? String else { return nil }
        let normalized = value.trimmingCharacters(in: .whitespacesAndNewlines)
        return normalized.isEmpty ? nil : normalized
    }
}

/// One step of an answer, in the exact order it happened.
///
/// The process section is a list of these values, not three pre-grouped
/// buckets. A reasoning event carries one contiguous streamed fragment, a
/// command event carries the tool call, and a skill event is a `skill_view` /
/// `skill_manage` call shown by the skill's name.
public struct PrismProcessEvent: Identifiable, Equatable, Sendable {
    public enum Kind: String, Equatable, Sendable {
        case reasoning
        case command
        case skill
    }

    public let id: String
    public let kind: Kind
    /// 1-based number of this reasoning fragment; nil for tool events.
    public let fragmentIndex: Int?
    public var text: String
    public var activity: PrismToolActivity?

    public init(
        id: String,
        kind: Kind,
        fragmentIndex: Int? = nil,
        text: String = "",
        activity: PrismToolActivity? = nil
    ) {
        self.id = id
        self.kind = kind
        self.fragmentIndex = fragmentIndex
        self.text = text
        self.activity = activity
    }

    /// Stable key used to fold a tool's `start` and `complete` into one event.
    var activityKey: String? {
        guard let activity else { return nil }
        return activity.id.isEmpty
            ? "\(activity.name)|\(activity.arguments)"
            : activity.id
    }

    func title(in language: AppLanguage) -> String {
        switch kind {
        case .reasoning:
            let index = fragmentIndex ?? 1
            return language.localized(russian: "Фрагмент \(index)", english: "Fragment \(index)")
        case .command:
            guard let activity else {
                return language.localized(russian: "Команда", english: "Command")
            }
            return PrismToolDisplayName.title(for: activity.name, language: language)
        case .skill:
            guard let activity else {
                return language.localized(russian: "Навык", english: "Skill")
            }
            return activity.skillName ?? PrismToolDisplayName.title(for: activity.name, language: language)
        }
    }

    func typeTitle(in language: AppLanguage) -> String {
        switch kind {
        case .reasoning:
            return language.localized(russian: "Размышление", english: "Reasoning")
        case .command:
            return language.localized(russian: "Команда", english: "Command")
        case .skill:
            return language.localized(russian: "Навык", english: "Skill")
        }
    }

    var symbol: String {
        switch kind {
        case .reasoning: return "brain.head.profile"
        case .command:
            guard let activity else { return "terminal" }
            return PrismToolDisplayName.symbol(for: activity.name)
        case .skill: return "wand.and.stars"
        }
    }
}

/// Ordered event log shared by the live stream and saved-history projection.
///
/// Reasoning deltas coalesce into the fragment that is currently open. Any
/// other event closes it, so the next delta starts fragment N+1. Tool events
/// with the same call id update their existing event instead of appending a
/// second block when the completion arrives.
struct PrismProcessEventLog: Equatable, Sendable {
    private(set) var events: [PrismProcessEvent] = []
    private var reasoningFragments = 0

    init(events: [PrismProcessEvent] = []) {
        self.events = events
        self.reasoningFragments = events.filter { $0.kind == .reasoning }.count
    }

    var isEmpty: Bool { events.isEmpty }

    mutating func appendReasoning(_ delta: String) {
        guard !delta.isEmpty else { return }
        if let last = events.indices.last, events[last].kind == .reasoning {
            events[last].text += delta
            return
        }
        reasoningFragments += 1
        events.append(PrismProcessEvent(
            id: "reasoning-\(reasoningFragments)",
            kind: .reasoning,
            fragmentIndex: reasoningFragments,
            text: delta
        ))
    }

    /// Append a trimmed reasoning block from saved history. An identical
    /// consecutive block is a duplicate projection, not a second fragment.
    mutating func appendReasoningBlock(_ text: String) {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        if let last = events.last, last.kind == .reasoning,
           last.text.trimmingCharacters(in: .whitespacesAndNewlines) == trimmed {
            return
        }
        reasoningFragments += 1
        events.append(PrismProcessEvent(
            id: "reasoning-\(reasoningFragments)",
            kind: .reasoning,
            fragmentIndex: reasoningFragments,
            text: trimmed
        ))
    }

    mutating func apply(_ activity: PrismToolActivity) {
        let key = activity.id.isEmpty
            ? "\(activity.name)|\(activity.arguments)"
            : activity.id
        if let index = events.firstIndex(where: { $0.activityKey == key }) {
            events[index].activity = activity
            return
        }
        let kind: PrismProcessEvent.Kind = activity.isSkillTool ? .skill : .command
        events.append(PrismProcessEvent(
            id: "\(kind.rawValue)-\(key)",
            kind: kind,
            text: "",
            activity: activity
        ))
    }
}

/// Everything the answer block shows above the final text.
struct PrismAnswerProcess: Equatable, Sendable {
    var events: [PrismProcessEvent]

    init(events: [PrismProcessEvent] = []) {
        self.events = events
    }

    /// Legacy equality-friendly initializer: one reasoning fragment followed
    /// by the given activities. New code should pass an ordered event list.
    init(reasoning: String = "", activities: [PrismToolActivity] = []) {
        var log = PrismProcessEventLog()
        log.appendReasoningBlock(reasoning)
        for activity in activities {
            log.apply(activity)
        }
        self.events = log.events
    }

    var isEmpty: Bool { events.isEmpty }

    var reasoning: String {
        events
            .filter { $0.kind == .reasoning }
            .map(\.text)
            .joined(separator: "\n\n")
    }

    var activities: [PrismToolActivity] {
        events.compactMap(\.activity)
    }

    var skills: [String] {
        var seen = Set<String>()
        return events
            .filter { $0.kind == .skill }
            .compactMap { $0.activity?.skillName }
            .filter { seen.insert($0).inserted }
    }

    var tools: [String] {
        var seen = Set<String>()
        return activities
            .map(\.name)
            .filter { !$0.isEmpty && seen.insert($0).inserted }
    }
}

enum PrismAnswerProcessBuilder {
    /// Build the process block for one assistant answer from the intermediate
    /// rows that preceded it. Rows are consumed in transcript order, so a
    /// reasoning-only row, then a tool row, then another reasoning row produce
    /// three events in exactly that order. Saved messages are never mutated.
    static func make(
        from rows: [PrismTranscriptRow],
        ownReasoning: String? = nil,
        ownActivities: [PrismToolActivity] = [],
        ownEvents: [PrismProcessEvent] = [],
        includeToolActivity: Bool = true
    ) -> PrismAnswerProcess? {
        var log = PrismProcessEventLog()

        for row in rows {
            let message = row.message
            if let reasoning = message.reasoning,
               !reasoning.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                log.appendReasoningBlock(reasoning)
            }
            guard includeToolActivity else { continue }
            if message.presentationKind.isToolActivity {
                log.apply(activity(from: message, index: row.sourceIndex))
            }
            for activity in message.toolActivities {
                log.apply(activity)
            }
        }

        if ownEvents.isEmpty {
            if let ownReasoning = ownReasoning,
               !ownReasoning.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                log.appendReasoningBlock(ownReasoning)
            }
            if includeToolActivity {
                for activity in ownActivities {
                    log.apply(activity)
                }
            }
        } else {
            // A live turn already recorded the chronology; merging keeps the
            // events in their real positions instead of moving all reasoning
            // ahead of all tools.
            for event in ownEvents {
                switch event.kind {
                case .reasoning:
                    log.appendReasoningBlock(event.text)
                case .command, .skill:
                    guard includeToolActivity, let activity = event.activity else { continue }
                    log.apply(activity)
                }
            }
        }

        return log.events.isEmpty ? nil : PrismAnswerProcess(events: log.events)
    }

    static func make(reasoning: String, activities: [PrismToolActivity]) -> PrismAnswerProcess? {
        var log = PrismProcessEventLog()
        log.appendReasoningBlock(reasoning)
        for activity in activities {
            log.apply(activity)
        }
        return log.events.isEmpty ? nil : PrismAnswerProcess(events: log.events)
    }

    private static func activity(
        from message: PrismTranscriptMessage,
        index: Int
    ) -> PrismToolActivity {
        let name = message.name ?? "tool"
        let arguments = message.toolArguments
            ?? message.terminalCommand.map { PrismToolArguments.readableText(["command": $0]) }
            ?? ""
        let result = message.toolResult
            ?? (message.terminalCommand == nil ? message.context : nil)
        return PrismToolActivity(
            id: message.rowID.map { "saved-\($0)" } ?? "saved-\(index)-\(name)",
            name: name,
            arguments: arguments,
            result: result,
            command: message.terminalCommand,
            status: .completed
        )
    }
}

/// One renderable transcript row. `sourceIndex` stays the index in the saved
/// array so editing, search and retry keep addressing the original message.
struct PrismTranscriptRow: Identifiable, Equatable {
    let sourceIndex: Int
    let message: PrismTranscriptMessage
    let process: PrismAnswerProcess?

    var id: Int { sourceIndex }
}

enum PrismTranscriptProcessGrouper {
    /// Project saved messages into rows where the answer owns its reasoning and
    /// tool calls. Tool rows and reasoning-only assistant rows stop being
    /// standalone transcript rows; they appear inside the answer's process
    /// section instead.
    static func rows(
        from messages: [PrismTranscriptMessage],
        showsToolActivity: Bool = true
    ) -> [PrismTranscriptRow] {
        var rows: [PrismTranscriptRow] = []
        var pending: [PrismTranscriptRow] = []

        func flushPending() {
            rows.append(contentsOf: pending)
            pending.removeAll(keepingCapacity: true)
        }

        for (index, message) in messages.enumerated() {
            if message.presentationKind == .user {
                flushPending()
                rows.append(PrismTranscriptRow(sourceIndex: index, message: message, process: nil))
                continue
            }
            if message.presentationKind == .assistant,
               !(message.text ?? "").trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                let process = PrismAnswerProcessBuilder.make(
                    from: pending,
                    ownReasoning: message.reasoning,
                    ownActivities: message.toolActivities,
                    ownEvents: message.processEvents,
                    includeToolActivity: showsToolActivity
                )
                rows.append(PrismTranscriptRow(
                    sourceIndex: index,
                    message: message,
                    process: process
                ))
                pending.removeAll(keepingCapacity: true)
                continue
            }
            if isProcessMessage(message) {
                pending.append(PrismTranscriptRow(sourceIndex: index, message: message, process: nil))
                continue
            }
            flushPending()
            rows.append(PrismTranscriptRow(sourceIndex: index, message: message, process: nil))
        }
        flushPending()
        return rows
    }

    private static func isProcessMessage(_ message: PrismTranscriptMessage) -> Bool {
        if message.presentationKind.isToolActivity { return true }
        if message.presentationKind == .assistant {
            return (message.text ?? "").trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        }
        return false
    }
}

/// Display names for the tools a Prism turn can use. Unknown names are shown
/// verbatim: a custom/MCP tool should never disappear behind a missing key.
enum PrismToolDisplayName {
    static func title(for name: String, language: AppLanguage) -> String {
        switch name.lowercased() {
        case "prism_terminal", "terminal", "terminal_execute":
            return language.localized(russian: "Терминал", english: "Terminal")
        case "read_file", "file_read", "read":
            return language.localized(russian: "Чтение файла", english: "Read file")
        case "write_file", "file_write", "write":
            return language.localized(russian: "Запись файла", english: "Write file")
        case "delete_file", "file_delete":
            return language.localized(russian: "Удаление файла", english: "Delete file")
        case "web_search", "search":
            return language.localized(russian: "Поиск в интернете", english: "Web search")
        case "web_extract", "extract":
            return language.localized(russian: "Чтение страницы", english: "Read page")
        case "skill_view", "skills_list":
            return language.localized(russian: "Просмотр навыка", english: "Skill view")
        case "skill_manage":
            return language.localized(russian: "Управление навыком", english: "Skill manage")
        case "memory", "memory_read", "memory_write":
            return language.localized(russian: "Память", english: "Memory")
        case "delegate", "delegation":
            return language.localized(russian: "Субагент", english: "Subagent")
        default:
            return name
        }
    }

    static func symbol(for name: String) -> String {
        switch name.lowercased() {
        case "prism_terminal", "terminal", "terminal_execute":
            return "terminal"
        case "read_file", "file_read", "read":
            return "doc.text"
        case "write_file", "file_write", "write":
            return "square.and.pencil"
        case "web_search", "search":
            return "magnifyingglass"
        case "web_extract", "extract":
            return "globe"
        case "skill_view", "skills_list", "skill_manage":
            return "wand.and.stars"
        case "memory", "memory_read", "memory_write":
            return "brain"
        case "delegate", "delegation":
            return "person.2"
        default:
            return "wrench.and.screwdriver"
        }
    }
}

/// Expansion state of the answer's process section.
///
/// The outer section starts collapsed; every event block keeps its own state
/// and also starts collapsed. The event ids are stable across streamed
/// updates, so a fragment stays open while more tokens arrive.
struct PrismReasoningSectionState: Equatable, Sendable {
    private(set) var isExpanded = false
    private(set) var expandedEvents: Set<String> = []

    mutating func toggleSection() {
        isExpanded.toggle()
    }

    mutating func toggle(_ eventID: String) {
        if expandedEvents.contains(eventID) {
            expandedEvents.remove(eventID)
        } else {
            expandedEvents.insert(eventID)
        }
    }

    func eventIsExpanded(_ eventID: String) -> Bool {
        isExpanded && expandedEvents.contains(eventID)
    }
}

/// Shared boundaries for cards inside an answer.
///
/// The process section deliberately matches the terminal command card that
/// existed before this feature: 7 pt corner, 10 pt padding, 3.5% accent fill,
/// 13% accent border. Changing one constant updates every surface.
enum PrismProcessCardMetrics {
    static let cornerRadius: CGFloat = 7
    static let padding: CGFloat = 10
    static let backgroundOpacity: Double = 0.035
    static let borderOpacity: Double = 0.13
}

/// Render counters for the responsiveness contract.
@MainActor
enum PrismReasoningRenderMetrics {
    private(set) static var sectionBodies = 0
    private(set) static var eventBodies = 0
    private(set) static var reasoningBodies = 0
    private(set) static var commandBodies = 0
    private(set) static var skillsBodies = 0

    static func noteSectionBody() { sectionBodies += 1 }
    static func noteEventBody() { eventBodies += 1 }
    static func noteReasoningBody() { reasoningBodies += 1 }
    static func noteCommandBody() { commandBodies += 1 }
    static func noteSkillsBody() { skillsBodies += 1 }

    static func reset() {
        sectionBodies = 0
        eventBodies = 0
        reasoningBodies = 0
        commandBodies = 0
        skillsBodies = 0
    }
}

/// User-facing copy for the process section.
enum PrismProcessSectionCopy {
    static func title(in language: AppLanguage) -> String {
        language.localized(
            russian: "Процесс размышления, выполненные команды и использованные навыки и инструменты",
            english: "Reasoning process, executed commands, and skills and tools used"
        )
    }
}

/// Collapsible "process" card at the top of one assistant answer.
///
/// The body is a chronology, not three buckets: every reasoning fragment,
/// command and skill is its own block in the order it happened.
struct PrismReasoningSectionView: View {
    let process: PrismAnswerProcess
    let language: AppLanguage
    let accent: String
    var fontSize: Double = 13
    @Binding var state: PrismReasoningSectionState

    private var title: String {
        PrismProcessSectionCopy.title(in: language)
    }

    var body: some View {
        let _ = PrismReasoningRenderMetrics.noteSectionBody()
        VStack(alignment: .leading, spacing: 8) {
            Button {
                state.toggleSection()
            } label: {
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Image(systemName: state.isExpanded ? "chevron.down" : "chevron.right")
                        .font(.system(size: 9, weight: .semibold))
                        .foregroundStyle(PrismColors.muted)
                        .frame(width: 10)
                    Text(title)
                        .font(.system(size: 10, weight: .semibold))
                        .foregroundStyle(PrismColors.text)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 0)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("prism-process-toggle")
            .help(language.localized(
                russian: "Показать или скрыть процесс работы модели",
                english: "Show or hide the model's process"
            ))

            if state.isExpanded {
                VStack(alignment: .leading, spacing: 6) {
                    ForEach(process.events) { event in
                        PrismProcessEventView(
                            event: event,
                            isExpanded: Binding(
                                get: { state.eventIsExpanded(event.id) },
                                set: { newValue in
                                    guard newValue != state.eventIsExpanded(event.id) else { return }
                                    state.toggle(event.id)
                                }
                            ),
                            language: language,
                            accent: accent,
                            fontSize: fontSize
                        )
                    }
                }
            }
        }
        .padding(PrismProcessCardMetrics.padding)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            Color(hex: accent).opacity(PrismProcessCardMetrics.backgroundOpacity),
            in: RoundedRectangle(cornerRadius: PrismProcessCardMetrics.cornerRadius)
        )
        .overlay(
            RoundedRectangle(cornerRadius: PrismProcessCardMetrics.cornerRadius)
                .stroke(Color(hex: accent).opacity(PrismProcessCardMetrics.borderOpacity), lineWidth: 1)
        )
        .accessibilityIdentifier("prism-process-section")
    }
}

/// One step of the chronology: its own header, type and collapsed body.
private struct PrismProcessEventView: View {
    let event: PrismProcessEvent
    @Binding var isExpanded: Bool
    let language: AppLanguage
    let accent: String
    var fontSize: Double = 13

    var body: some View {
        let _ = PrismReasoningRenderMetrics.noteEventBody()
        VStack(alignment: .leading, spacing: 6) {
            Button {
                isExpanded.toggle()
            } label: {
                HStack(spacing: 5) {
                    Image(systemName: isExpanded ? "chevron.down" : "chevron.right")
                        .font(.system(size: 8, weight: .semibold))
                        .foregroundStyle(PrismColors.dim)
                        .frame(width: 9)
                    Image(systemName: event.symbol)
                        .font(.system(size: 9))
                        .foregroundStyle(PrismColors.muted)
                    Text(event.title(in: language))
                        .font(.system(size: 9.5, weight: .medium))
                        .foregroundStyle(PrismColors.muted)
                        .lineLimit(1)
                    Spacer(minLength: 4)
                    Text(event.typeTitle(in: language))
                        .font(.system(size: 8, weight: .semibold))
                        .foregroundStyle(PrismColors.dim)
                        .padding(.horizontal, 4)
                        .padding(.vertical, 1)
                        .background(PrismColors.subtleFill, in: Capsule())
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("prism-process-event-\(event.id)")
            .accessibilityLabel("\(event.typeTitle(in: language)): \(event.title(in: language))")

            if isExpanded {
                content
                    .padding(.leading, 14)
            }
        }
        .padding(.vertical, 5)
        .padding(.horizontal, 7)
        .background(
            Color(hex: accent).opacity(PrismProcessCardMetrics.backgroundOpacity),
            in: RoundedRectangle(cornerRadius: PrismProcessCardMetrics.cornerRadius)
        )
        .overlay(
            RoundedRectangle(cornerRadius: PrismProcessCardMetrics.cornerRadius)
                .stroke(Color(hex: accent).opacity(PrismProcessCardMetrics.borderOpacity), lineWidth: 1)
        )
    }

    @ViewBuilder
    private var content: some View {
        switch event.kind {
        case .reasoning:
            let _ = PrismReasoningRenderMetrics.noteReasoningBody()
            Text(event.text)
                .font(.system(size: max(10, fontSize - 1)))
                .foregroundStyle(PrismColors.muted)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
        case .command:
            if let activity = event.activity {
                PrismToolActivityCard(
                    activity: activity,
                    language: language,
                    accent: accent,
                    fontSize: fontSize
                )
            }
        case .skill:
            skillContent
        }
    }

    @ViewBuilder
    private var skillContent: some View {
        let _ = PrismReasoningRenderMetrics.noteSkillsBody()
        VStack(alignment: .leading, spacing: 4) {
            if let arguments = event.activity?.arguments, !arguments.isEmpty {
                Text(arguments)
                    .font(.system(size: max(10, fontSize - 1), design: .monospaced))
                    .foregroundStyle(PrismColors.muted)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if let result = event.activity?.result?.trimmingCharacters(in: .whitespacesAndNewlines),
               !result.isEmpty {
                Text(language.localized(russian: "Результат", english: "Result"))
                    .font(.system(size: 9, weight: .semibold))
                    .foregroundStyle(PrismColors.muted)
                let lineCount = max(1, result.split(separator: "\n", omittingEmptySubsequences: false).count)
                Group {
                    if lineCount > 6 {
                        ScrollView(.vertical) {
                            skillResultText(result)
                        }
                        .frame(height: 110)
                    } else {
                        skillResultText(result)
                    }
                }
                .background(Color.black.opacity(0.16), in: RoundedRectangle(cornerRadius: 5))
            }
        }
    }

    private func skillResultText(_ result: String) -> some View {
        Text(result)
            .font(.system(size: max(10, fontSize - 1), design: .monospaced))
            .textSelection(.enabled)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(8)
    }
}

/// One executed command inside the process section.
///
/// Terminal commands keep the old card's exact hierarchy: a terminal label,
/// a monospaced command, then an optional bounded output block.
struct PrismToolActivityCard: View {
    let activity: PrismToolActivity
    let language: AppLanguage
    let accent: String
    var fontSize: Double = 13

    private var visibleResult: String? {
        guard let result = activity.result?.trimmingCharacters(in: .whitespacesAndNewlines),
              !result.isEmpty,
              result != activity.arguments,
              result != activity.command else { return nil }
        return result
    }

    var body: some View {
        let _ = PrismReasoningRenderMetrics.noteCommandBody()
        VStack(alignment: .leading, spacing: 6) {
            if let command = activity.command, !command.isEmpty {
                ScrollView(.horizontal) {
                    Text(command)
                        .font(.system(size: max(10, fontSize - 1), design: .monospaced))
                        .textSelection(.enabled)
                        .fixedSize(horizontal: true, vertical: false)
                        .padding(8)
                }
                .background(Color.black.opacity(0.22), in: RoundedRectangle(cornerRadius: 5))
            } else if !activity.arguments.isEmpty {
                ScrollView(.horizontal) {
                    Text(activity.arguments)
                        .font(.system(size: max(10, fontSize - 1), design: .monospaced))
                        .textSelection(.enabled)
                        .fixedSize(horizontal: true, vertical: false)
                        .padding(8)
                }
                .background(Color.black.opacity(0.22), in: RoundedRectangle(cornerRadius: 5))
            }

            if let visibleResult {
                VStack(alignment: .leading, spacing: 4) {
                    Text(language.localized(russian: "Результат", english: "Result"))
                        .font(.system(size: 9, weight: .semibold))
                        .foregroundStyle(PrismColors.muted)
                    ScrollView(.vertical) {
                        Text(visibleResult)
                            .font(.system(size: max(10, fontSize - 1), design: .monospaced))
                            .textSelection(.enabled)
                            .fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(8)
                    }
                    .frame(maxHeight: 130)
                    .background(Color.black.opacity(0.16), in: RoundedRectangle(cornerRadius: 5))
                }
            }
        }
        .padding(8)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.black.opacity(0.14), in: RoundedRectangle(cornerRadius: 6))
        .overlay(RoundedRectangle(cornerRadius: 6).stroke(Color(hex: accent).opacity(0.10), lineWidth: 1))
    }
}
