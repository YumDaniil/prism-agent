import Foundation

enum PrismComposerMessageSender: Equatable {
    case user
    case assistant
}

enum PrismComposerMessageHistorySnapshot {
    static func sentMessages(from messages: [PrismTranscriptMessage]) -> [String] {
        messages.compactMap { message in
            guard message.role.caseInsensitiveCompare("user") == .orderedSame else { return nil }
            return message.text
        }
    }
}

final class PrismComposerMessageHistory {
    private struct ChatState {
        var messages: [String] = []
        var navigationIndex: Int?
        var navigationDraft: String?
    }

    private var chats: [UUID: ChatState] = [:]

    func recordSentMessage(
        _ message: String,
        sender: PrismComposerMessageSender,
        chatID: UUID
    ) {
        guard sender == .user,
              !message.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return }

        var state = chats[chatID] ?? ChatState()
        state.messages.append(message)
        state.navigationIndex = nil
        state.navigationDraft = nil
        chats[chatID] = state
    }

    func replaceSentMessages(_ messages: [String], in chatID: UUID) {
        let nonemptyMessages = messages.filter {
            !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        }
        var state = chats[chatID] ?? ChatState()
        guard state.messages != nonemptyMessages else { return }
        state.messages = nonemptyMessages
        state.navigationIndex = nil
        state.navigationDraft = nil
        chats[chatID] = state
    }

    func moveUp(in chatID: UUID, currentDraft: String) -> String? {
        guard var state = chats[chatID], !state.messages.isEmpty else { return nil }

        let nextIndex: Int
        if let navigationIndex = state.navigationIndex {
            nextIndex = max(0, navigationIndex - 1)
        } else {
            state.navigationDraft = currentDraft
            nextIndex = state.messages.count - 1
        }

        state.navigationIndex = nextIndex
        chats[chatID] = state
        return state.messages[nextIndex]
    }

    func moveDown(in chatID: UUID) -> String? {
        guard var state = chats[chatID], let navigationIndex = state.navigationIndex else { return nil }

        if navigationIndex < state.messages.count - 1 {
            state.navigationIndex = navigationIndex + 1
            chats[chatID] = state
            return state.messages[navigationIndex + 1]
        }

        let draft = state.navigationDraft
        state.navigationIndex = nil
        state.navigationDraft = nil
        chats[chatID] = state
        return draft
    }
}
