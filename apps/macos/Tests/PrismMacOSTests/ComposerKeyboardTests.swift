import AppKit
import SwiftUI
import XCTest
@testable import PrismMacOS

final class ComposerKeyboardTests: XCTestCase {
    func testPlainReturnSubmitsTheMessage() {
        var didSubmit = false
        let result = PrismComposerKeyboard.handleReturn(modifiers: []) { didSubmit = true }

        XCTAssertTrue(didSubmit)
        if case .handled = result { } else { XCTFail("Plain Return should be consumed after submitting") }
    }

    func testShiftReturnPassesThroughWithoutSubmitting() {
        var didSubmit = false
        let result = PrismComposerKeyboard.handleReturn(modifiers: .shift) { didSubmit = true }

        XCTAssertFalse(didSubmit)
        if case .ignored = result { } else { XCTFail("Shift+Return must reach the multiline editor") }
    }

    func testCommandReturnIsConsumedWithoutSubmitting() {
        var didSubmit = false
        let result = PrismComposerKeyboard.handleReturn(modifiers: .command) { didSubmit = true }

        XCTAssertFalse(didSubmit)
        if case .handled = result { } else { XCTFail("Command+Return should not leak to another app command") }
    }

    func testEscapeStopsAnActiveResponse() {
        var didStop = false
        let result = PrismComposerKeyboard.handleEscape(canCancel: true) { didStop = true }

        XCTAssertTrue(didStop)
        if case .handled = result { } else { XCTFail("Escape should be consumed when stopping a response") }
    }

    func testEscapePassesThroughWhenNoResponseCanBeCancelled() {
        var didStop = false
        let result = PrismComposerKeyboard.handleEscape(canCancel: false) { didStop = true }

        XCTAssertFalse(didStop)
        if case .ignored = result { } else { XCTFail("Escape should pass through when no response is active") }
    }

    func testArrowKeysReplaceTheDraftWithOlderAndNewerSentMessages() {
        let chatID = UUID()
        let history = PrismComposerMessageHistory()
        history.replaceSentMessages(["older", "newest"], in: chatID)
        var draft = "unsent draft"

        let up = PrismComposerKeyboard.handleHistory(
            direction: .older,
            modifiers: [],
            chatID: chatID,
            currentDraft: draft,
            history: history
        ) { draft = $0 }
        XCTAssertEqual(draft, "newest")
        if case .handled = up { } else { XCTFail("Up arrow should recall the latest sent message") }

        _ = PrismComposerKeyboard.handleHistory(
            direction: .older,
            modifiers: [],
            chatID: chatID,
            currentDraft: draft,
            history: history
        ) { draft = $0 }
        XCTAssertEqual(draft, "older")

        let down = PrismComposerKeyboard.handleHistory(
            direction: .newer,
            modifiers: [],
            chatID: chatID,
            currentDraft: draft,
            history: history
        ) { draft = $0 }
        XCTAssertEqual(draft, "newest")
        if case .handled = down { } else { XCTFail("Down arrow should recall a newer sent message") }

        _ = PrismComposerKeyboard.handleHistory(
            direction: .newer,
            modifiers: [],
            chatID: chatID,
            currentDraft: draft,
            history: history
        ) { draft = $0 }
        XCTAssertEqual(draft, "unsent draft")
    }

    @MainActor
    func testFocusedEditorRoutesArrowKeysThroughComposerHistoryModifier() throws {
        let chatID = UUID()
        let history = PrismComposerMessageHistory()
        history.replaceSentMessages(["older", "newest"], in: chatID)
        var draft = "unsent draft"
        let binding = Binding<String>(get: { draft }, set: { draft = $0 })
        let editor = TextEditor(text: binding)
            .modifier(PrismComposerHistoryKeyboardModifier(
                draft: binding,
                chatID: chatID,
                history: history
            ))
            .frame(width: 320, height: 120)

        let hostingView = NSHostingView(rootView: editor)
        hostingView.frame = NSRect(x: 0, y: 0, width: 320, height: 120)
        let previousActivationPolicy = NSApplication.shared.activationPolicy()
        NSApplication.shared.setActivationPolicy(.regular)
        defer { NSApplication.shared.setActivationPolicy(previousActivationPolicy) }
        NSApplication.shared.activate(ignoringOtherApps: true)
        let window = NSWindow(
            contentRect: hostingView.frame,
            styleMask: [.titled],
            backing: .buffered,
            defer: false
        )
        defer { window.orderOut(nil) }
        window.contentView = hostingView
        window.makeKeyAndOrderFront(nil)
        hostingView.layoutSubtreeIfNeeded()
        guard let textView = firstTextView(in: hostingView) else {
            XCTFail("The focused SwiftUI editor must expose its native text view")
            return
        }
        XCTAssertTrue(window.makeFirstResponder(textView))
        XCTAssertTrue(window.firstResponder === textView)

        try sendArrow(keyCode: 126, character: "\u{F700}", to: window)
        XCTAssertEqual(draft, "newest")
        try sendArrow(keyCode: 126, character: "\u{F700}", to: window)
        XCTAssertEqual(draft, "older")
        try sendArrow(keyCode: 125, character: "\u{F701}", to: window)
        XCTAssertEqual(draft, "newest")
        try sendArrow(keyCode: 125, character: "\u{F701}", to: window)
        XCTAssertEqual(draft, "unsent draft")
    }

    func testModifiedOrUnavailableHistoryArrowsPassThrough() {
        let chatID = UUID()
        let history = PrismComposerMessageHistory()
        history.replaceSentMessages(["older"], in: chatID)
        var draft = "draft"

        let modifiedCases: [(EventModifiers, String)] = [
            (.command, "Command"),
            (.control, "Control"),
            (.option, "Option"),
            (.shift, "Shift")
        ]
        let arrowCases: [(PrismComposerHistoryDirection, String)] = [
            (.older, "Up"),
            (.newer, "Down")
        ]

        for (modifiers, modifierName) in modifiedCases {
            for (direction, arrowName) in arrowCases {
                let result = PrismComposerKeyboard.handleHistory(
                    direction: direction,
                    modifiers: modifiers,
                    chatID: chatID,
                    currentDraft: draft,
                    history: history
                ) { draft = $0 }
                if case .ignored = result { } else {
                    XCTFail("\(modifierName)+\(arrowName) should pass through to the editor")
                }
                XCTAssertEqual(draft, "draft", "\(modifierName)+\(arrowName) should not replace the draft")
            }
        }

        let unavailable = PrismComposerKeyboard.handleHistory(
            direction: .newer,
            modifiers: [],
            chatID: UUID(),
            currentDraft: draft,
            history: history
        ) { draft = $0 }
        if case .ignored = unavailable { } else { XCTFail("No history should leave the arrow to the editor") }
        XCTAssertEqual(draft, "draft")
    }

    @MainActor
    private func firstTextView(in view: NSView) -> NSTextView? {
        if let textView = view as? NSTextView { return textView }
        for subview in view.subviews {
            if let textView = firstTextView(in: subview) { return textView }
        }
        return nil
    }

    @MainActor
    private func sendArrow(keyCode: UInt16, character: String, to window: NSWindow) throws {
        let event = try XCTUnwrap(NSEvent.keyEvent(
            with: .keyDown,
            location: .zero,
            modifierFlags: [.numericPad],
            timestamp: ProcessInfo.processInfo.systemUptime,
            windowNumber: window.windowNumber,
            context: nil,
            characters: character,
            charactersIgnoringModifiers: character,
            isARepeat: false,
            keyCode: keyCode
        ))
        NSApplication.shared.sendEvent(event)
    }
}
