import SwiftUI

enum PrismKeyboardCommand {
    case newChat
    case newChatTab
    case closeChatTab
    case selectChatTab(Int)
    case stopGeneration
    case zoomIn
    case zoomOut

    var shortcut: KeyboardShortcut {
        switch self {
        case .newChat: KeyboardShortcut("n", modifiers: .command)
        case .newChatTab: KeyboardShortcut("t", modifiers: .command)
        case .closeChatTab: KeyboardShortcut("w", modifiers: .command)
        case .selectChatTab(let number):
            KeyboardShortcut(Self.numberKeyEquivalent(number), modifiers: .command)
        case .stopGeneration: KeyboardShortcut(.escape, modifiers: [])
        case .zoomIn: KeyboardShortcut("+", modifiers: .command)
        case .zoomOut: KeyboardShortcut("-", modifiers: .command)
        }
    }

    @MainActor
    func perform(on model: PrismAppModel) {
        switch self {
        case .newChat:
            model.newChatInCurrentTab()
        case .newChatTab:
            model.newChatInNewTab()
        case .closeChatTab:
            model.closeChatTab(model.selectedSessionID)
        case .selectChatTab(let number):
            model.selectChatTab(number: number)
        case .stopGeneration:
            model.cancelCurrentExecution()
        case .zoomIn:
            model.zoomIn()
        case .zoomOut:
            model.zoomOut()
        }
    }

    private static func numberKeyEquivalent(_ number: Int) -> KeyEquivalent {
        switch number {
        case 1: return "1"
        case 2: return "2"
        case 3: return "3"
        case 4: return "4"
        case 5: return "5"
        case 6: return "6"
        case 7: return "7"
        case 8: return "8"
        case 9: return "9"
        default: return "0"
        }
    }
}
