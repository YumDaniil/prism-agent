import XCTest
@testable import PrismMacOS

final class PrismComposerMessageHistoryTests: XCTestCase {
    func testUpArrowStartsAtNewestAndStopsAtOldest() {
        let chatID = UUID()
        let history = PrismComposerMessageHistory()
        history.recordSentMessage("first", sender: .user, chatID: chatID)
        history.recordSentMessage("second", sender: .user, chatID: chatID)
        history.recordSentMessage("third", sender: .user, chatID: chatID)

        XCTAssertEqual(history.moveUp(in: chatID, currentDraft: "unfinished draft"), "third")
        XCTAssertEqual(history.moveUp(in: chatID, currentDraft: "third"), "second")
        XCTAssertEqual(history.moveUp(in: chatID, currentDraft: "second"), "first")
        XCTAssertEqual(history.moveUp(in: chatID, currentDraft: "first"), "first")
    }

    func testDownArrowReturnsNewerMessagesThenRestoresOriginalDraft() {
        let chatID = UUID()
        let history = PrismComposerMessageHistory()
        history.recordSentMessage("older", sender: .user, chatID: chatID)
        history.recordSentMessage("newer", sender: .user, chatID: chatID)

        XCTAssertEqual(history.moveUp(in: chatID, currentDraft: "unsent draft"), "newer")
        XCTAssertEqual(history.moveUp(in: chatID, currentDraft: "newer"), "older")
        XCTAssertEqual(history.moveDown(in: chatID), "newer")
        XCTAssertEqual(history.moveDown(in: chatID), "unsent draft")
        XCTAssertNil(history.moveDown(in: chatID))
    }

    func testOnlyNonemptyUserMessagesAreNavigable() {
        let chatID = UUID()
        let history = PrismComposerMessageHistory()
        history.recordSentMessage("assistant reply", sender: .assistant, chatID: chatID)
        history.recordSentMessage("", sender: .user, chatID: chatID)
        history.recordSentMessage(" \n\t ", sender: .user, chatID: chatID)

        XCTAssertNil(history.moveUp(in: chatID, currentDraft: "keep this draft"))

        history.recordSentMessage("user message", sender: .user, chatID: chatID)
        XCTAssertEqual(history.moveUp(in: chatID, currentDraft: "keep this draft"), "user message")
        XCTAssertEqual(history.moveUp(in: chatID, currentDraft: "user message"), "user message")
    }

    func testNavigationAndDraftAreIsolatedByChatID() {
        let firstChatID = UUID()
        let secondChatID = UUID()
        let history = PrismComposerMessageHistory()
        history.recordSentMessage("first chat older", sender: .user, chatID: firstChatID)
        history.recordSentMessage("first chat newer", sender: .user, chatID: firstChatID)
        history.recordSentMessage("second chat only", sender: .user, chatID: secondChatID)

        XCTAssertEqual(history.moveUp(in: firstChatID, currentDraft: "first draft"), "first chat newer")
        XCTAssertEqual(history.moveUp(in: firstChatID, currentDraft: "first chat newer"), "first chat older")
        XCTAssertEqual(history.moveUp(in: secondChatID, currentDraft: "second draft"), "second chat only")

        XCTAssertEqual(history.moveDown(in: firstChatID), "first chat newer")
        XCTAssertEqual(history.moveDown(in: secondChatID), "second draft")
        XCTAssertEqual(history.moveDown(in: firstChatID), "first draft")
    }

    func testRecordingASentMessageStartsANewNavigationSession() {
        let chatID = UUID()
        let history = PrismComposerMessageHistory()
        history.recordSentMessage("previous", sender: .user, chatID: chatID)
        XCTAssertEqual(history.moveUp(in: chatID, currentDraft: "draft before send"), "previous")

        history.recordSentMessage("newly sent", sender: .user, chatID: chatID)

        XCTAssertEqual(history.moveUp(in: chatID, currentDraft: ""), "newly sent")
        XCTAssertEqual(history.moveDown(in: chatID), "")
    }

    func testPersistedMessagesCanHydrateAndReplaceTheHistoryForAChat() {
        let chatID = UUID()
        let history = PrismComposerMessageHistory()
        history.replaceSentMessages(["older", "newer"], in: chatID)

        XCTAssertEqual(history.moveUp(in: chatID, currentDraft: "draft"), "newer")
        XCTAssertEqual(history.moveUp(in: chatID, currentDraft: "newer"), "older")

        history.replaceSentMessages(["updated history"], in: chatID)

        XCTAssertEqual(history.moveUp(in: chatID, currentDraft: "fresh draft"), "updated history")
        XCTAssertEqual(history.moveDown(in: chatID), "fresh draft")
    }

    func testHistorySnapshotDetectsTextChangesWithoutMessageCountChanges() {
        let initial = [
            PrismTranscriptMessage(role: "user", text: "older"),
            PrismTranscriptMessage(role: "assistant", text: "answer"),
            PrismTranscriptMessage(role: "user", text: "newest")
        ]
        let edited = [
            PrismTranscriptMessage(role: "user", text: "older"),
            PrismTranscriptMessage(role: "assistant", text: "answer"),
            PrismTranscriptMessage(role: "user", text: "newest revised")
        ]

        let initialSnapshot = PrismComposerMessageHistorySnapshot.sentMessages(from: initial)
        let editedSnapshot = PrismComposerMessageHistorySnapshot.sentMessages(from: edited)

        XCTAssertEqual(initialSnapshot, ["older", "newest"])
        XCTAssertEqual(editedSnapshot, ["older", "newest revised"])
        XCTAssertNotEqual(initialSnapshot, editedSnapshot)
    }
}
