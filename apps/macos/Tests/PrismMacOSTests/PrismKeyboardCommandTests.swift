import SwiftUI
import XCTest
@testable import PrismMacOS

final class PrismKeyboardCommandTests: XCTestCase {
    func testCommandNumberShortcutsCoverTheFirstNineChatTabs() {
        let expectedKeys: [KeyEquivalent] = ["1", "2", "3", "4", "5", "6", "7", "8", "9"]
        for (index, expectedKey) in expectedKeys.enumerated() {
            let shortcut = PrismKeyboardCommand.selectChatTab(index + 1).shortcut
            XCTAssertEqual(shortcut.key, expectedKey)
            XCTAssertEqual(shortcut.modifiers, .command)
        }
    }

    func testChatAndZoomCommandsExposeTheirRequiredShortcuts() {
        XCTAssertEqual(PrismKeyboardCommand.newChat.shortcut.key, "n")
        XCTAssertEqual(PrismKeyboardCommand.newChat.shortcut.modifiers, .command)
        XCTAssertEqual(PrismKeyboardCommand.newChatTab.shortcut.key, "t")
        XCTAssertEqual(PrismKeyboardCommand.newChatTab.shortcut.modifiers, .command)
        XCTAssertEqual(PrismKeyboardCommand.closeChatTab.shortcut.key, "w")
        XCTAssertEqual(PrismKeyboardCommand.closeChatTab.shortcut.modifiers, .command)
        XCTAssertEqual(PrismKeyboardCommand.stopGeneration.shortcut.key, .escape)
        XCTAssertEqual(PrismKeyboardCommand.stopGeneration.shortcut.modifiers, [])
        XCTAssertEqual(PrismKeyboardCommand.zoomIn.shortcut.key, "+")
        XCTAssertEqual(PrismKeyboardCommand.zoomIn.shortcut.modifiers, .command)
        XCTAssertEqual(PrismKeyboardCommand.zoomOut.shortcut.key, "-")
        XCTAssertEqual(PrismKeyboardCommand.zoomOut.shortcut.modifiers, .command)
    }
}
