import SwiftUI


enum PrismComposerHistoryDirection {
    case older
    case newer
}

enum PrismComposerKeyboard {
    static func handleReturn(
        modifiers: EventModifiers,
        submit: () -> Void
    ) -> KeyPress.Result {
        guard modifiers.isEmpty else {
            return modifiers.contains(.command) ? .handled : .ignored
        }
        submit()
        return .handled
    }

    static func handleEscape(
        canCancel: Bool,
        stop: () -> Void
    ) -> KeyPress.Result {
        guard canCancel else { return .ignored }
        stop()
        return .handled
    }

    static func handleHistory(
        direction: PrismComposerHistoryDirection,
        modifiers: EventModifiers,
        chatID: UUID,
        currentDraft: String,
        history: PrismComposerMessageHistory,
        replaceDraft: (String) -> Void
    ) -> KeyPress.Result {
        let userModifiers: EventModifiers = [.command, .control, .option, .shift]
        guard modifiers.intersection(userModifiers).isEmpty else { return .ignored }
        let message: String?
        switch direction {
        case .older:
            message = history.moveUp(in: chatID, currentDraft: currentDraft)
        case .newer:
            message = history.moveDown(in: chatID)
        }
        guard let message else { return .ignored }
        replaceDraft(message)
        return .handled
    }
}

struct PrismComposerHistoryKeyboardModifier: ViewModifier {
    @Binding var draft: String
    let chatID: UUID
    let history: PrismComposerMessageHistory

    func body(content: Content) -> some View {
        content
            .onKeyPress(.upArrow, phases: .down) { press in
                PrismComposerKeyboard.handleHistory(
                    direction: .older,
                    modifiers: press.modifiers,
                    chatID: chatID,
                    currentDraft: draft,
                    history: history
                ) { draft = $0 }
            }
            .onKeyPress(.downArrow, phases: .down) { press in
                PrismComposerKeyboard.handleHistory(
                    direction: .newer,
                    modifiers: press.modifiers,
                    chatID: chatID,
                    currentDraft: draft,
                    history: history
                ) { draft = $0 }
            }
    }
}
