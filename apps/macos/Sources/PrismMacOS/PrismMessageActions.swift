import Foundation

enum PrismMessageActionError: Error, Equatable {
    case indexOutOfRange
    case notUserMessage
    case emptyText
}

/// Transcript operations behind edit-and-resend, retry and branching.
///
/// These helpers only touch the local transcript. Prism Core keeps its own
/// history for a chat, so an edited or branched turn is a new request: Core
/// never sees the old text removed. The native client states that plainly in the
/// editor hint instead of pretending the model's context changed.
enum PrismMessageActions {
    static func isUserMessage(_ message: PrismTranscriptMessage) -> Bool {
        message.role.caseInsensitiveCompare("user") == .orderedSame
    }

    static func isAssistantMessage(_ message: PrismTranscriptMessage) -> Bool {
        message.role.caseInsensitiveCompare("assistant") == .orderedSame
    }

    static func text(of message: PrismTranscriptMessage) -> String {
        message.terminalCommand ?? message.text ?? message.context ?? ""
    }

    /// The draft shown when a user message opens for editing.
    static func editingDraft(for message: PrismTranscriptMessage) -> String {
        message.text ?? ""
    }

    /// Replaces one user message's text, keeping every other field intact.
    static func replacingUserMessage(
        _ messages: [PrismTranscriptMessage],
        at index: Int,
        text: String
    ) throws -> [PrismTranscriptMessage] {
        guard messages.indices.contains(index) else { throw PrismMessageActionError.indexOutOfRange }
        let message = messages[index]
        guard isUserMessage(message) else { throw PrismMessageActionError.notUserMessage }
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { throw PrismMessageActionError.emptyText }

        var copy = messages
        copy[index] = PrismTranscriptMessage(
            role: message.role,
            text: trimmed,
            name: message.name,
            context: message.context,
            timestamp: message.timestamp,
            rowID: message.rowID,
            terminalCommand: message.terminalCommand,
            attachmentNames: message.attachmentNames,
            responseDurationSeconds: message.responseDurationSeconds,
            responseCompletedAt: message.responseCompletedAt
        )
        return copy
    }

    /// History that stays in the chat while the edited turn is resent.
    ///
    /// `PrismAppModel.submit()` appends the user message itself, so the edited
    /// row and everything after it must be dropped first: the resent message is
    /// then the only copy on screen.
    static func historyBeforeResend(
        _ messages: [PrismTranscriptMessage],
        editingAt index: Int
    ) -> [PrismTranscriptMessage] {
        guard messages.indices.contains(index) else { return messages }
        return Array(messages.prefix(index))
    }

    /// Text of the closest user turn above `index`; that is what "Повторить"
    /// sends again for an answer.
    static func precedingUserText(
        in messages: [PrismTranscriptMessage],
        before index: Int
    ) -> String? {
        guard index > 0, index <= messages.count else { return nil }
        for candidate in stride(from: index - 1, through: 0, by: -1) {
            let message = messages[candidate]
            guard isUserMessage(message) else { continue }
            let text = (message.text ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            if !text.isEmpty { return text }
        }
        return nil
    }

    static func lastAssistantIndex(in messages: [PrismTranscriptMessage]) -> Int? {
        messages.lastIndex { isAssistantMessage($0) }
    }

    /// True when "Повторить" belongs on this row: only the newest answer can be
    /// regenerated without silently duplicating an older turn.
    static func canRetryAnswer(in messages: [PrismTranscriptMessage], at index: Int) -> Bool {
        guard messages.indices.contains(index), isAssistantMessage(messages[index]) else { return false }
        return lastAssistantIndex(in: messages) == index
    }

    static func branchMessages(
        _ messages: [PrismTranscriptMessage],
        upTo index: Int
    ) -> [PrismTranscriptMessage] {
        guard messages.indices.contains(index) else { return messages }
        return Array(messages.prefix(index + 1))
    }

    static func branchTitle(_ title: String, language: AppLanguage) -> String {
        let trimmed = title.trimmingCharacters(in: .whitespacesAndNewlines)
        let base = trimmed.isEmpty
            ? language.localized(russian: "Чат", english: "Chat")
            : trimmed
        let prefix = language.localized(russian: "Ветка", english: "Branch")
        let combined = "\(prefix) · \(base)"
        return combined.count > 80 ? String(combined.prefix(80)) : combined
    }

    /// A new local chat that carries a copy of the transcript up to `index`.
    /// It has no Core identifiers yet, so the first request in it opens a fresh
    /// Core session.
    static func makeBranch(
        of session: Session,
        upTo index: Int,
        id: UUID = UUID(),
        language: AppLanguage
    ) -> Session {
        Session(
            id: id,
            title: branchTitle(session.title, language: language),
            mode: session.mode,
            messages: branchMessages(session.messages, upTo: index),
            reasoningLevel: session.reasoningLevel,
            hasCustomReasoningLevel: session.hasCustomReasoningLevel,
            reasoningLevelsByModel: session.reasoningLevelsByModel,
            modelSelection: session.modelSelection
        )
    }
}
