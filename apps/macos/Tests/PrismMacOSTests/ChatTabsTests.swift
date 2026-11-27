import XCTest
@testable import PrismMacOS

@MainActor
final class ChatTabsTests: XCTestCase {
    private func makeModel(suiteName requestedSuiteName: String? = nil) -> PrismAppModel {
        let suiteName = requestedSuiteName ?? "PrismChatTabs-\(UUID())"
        let service = PrismCoreServiceClient { request in
            if request.method == "session.create" {
                let id = UUID().uuidString
                return ["session_id": "runtime-\(id)", "stored_session_id": "stored-\(id)"]
            }
            return [:]
        }
        let preferences = UserDefaults(suiteName: suiteName)!
        addTeardownBlock { [suiteName] in
            UserDefaults(suiteName: suiteName)?.removePersistentDomain(forName: suiteName)
        }
        let model = PrismAppModel(service: service, preferences: preferences)
        // Tab tests create several drafts in a row; the 0.3 s guard is covered
        // by PrismNewChatTests instead of making these tests time-dependent.
        model.newChatRepeatInterval = 0
        return model
    }

    func testMakeModelRemovesItsPreferenceDomainDuringTeardown() {
        let suiteName = "PrismChatTabsCleanupProbe"
        addTeardownBlock {
            XCTAssertTrue(UserDefaults.standard.persistentDomain(forName: suiteName)?.isEmpty ?? true)
        }
        let preferences = UserDefaults(suiteName: suiteName)!
        preferences.set("present", forKey: "cleanup-probe")
        XCTAssertTrue(preferences.synchronize())
        XCTAssertNotNil(UserDefaults.standard.persistentDomain(forName: suiteName))

        _ = makeModel(suiteName: suiteName)
    }

    func testNewChatInCurrentTabKeepsPreviousSessionInHistory() {
        let model = makeModel()
        let previousID = model.selectedSessionID

        model.sendText = "draft"
        PrismKeyboardCommand.newChat.perform(on: model)

        XCTAssertNotEqual(model.selectedSessionID, previousID)
        XCTAssertEqual(model.openChatTabIDs, [model.selectedSessionID])
        XCTAssertTrue(model.sessions.contains { $0.id == previousID })
    }

    func testNewChatTabOpensSecondSessionWithoutReplacingFirstTab() {
        let model = makeModel()
        let firstID = model.selectedSessionID

        model.sendText = "draft"
        PrismKeyboardCommand.newChatTab.perform(on: model)

        XCTAssertEqual(model.openChatTabIDs.count, 2)
        XCTAssertEqual(model.openChatTabIDs.first, firstID)
        XCTAssertEqual(model.openChatTabIDs.last, model.selectedSessionID)
    }

    func testClosingTabDoesNotDeleteItsSessionFromHistory() {
        let model = makeModel()
        let closedID = model.selectedSessionID
        model.sendText = "draft"
        PrismKeyboardCommand.newChatTab.perform(on: model)

        model.closeChatTab(closedID)

        XCTAssertFalse(model.openChatTabIDs.contains(closedID))
        XCTAssertTrue(model.sessions.contains { $0.id == closedID })
        XCTAssertEqual(model.selectedSessionID, model.openChatTabIDs.last)
    }

    func testCloseChatTabCommandClosesSelectedTabAndKeepsItsSessionInHistory() {
        let model = makeModel()
        let firstID = model.selectedSessionID
        model.sendText = "draft"
        PrismKeyboardCommand.newChatTab.perform(on: model)
        let closingID = model.selectedSessionID

        PrismKeyboardCommand.closeChatTab.perform(on: model)

        XCTAssertFalse(model.openChatTabIDs.contains(closingID))
        XCTAssertTrue(model.sessions.contains { $0.id == closingID })
        XCTAssertEqual(model.selectedSessionID, firstID)
    }

    func testChatTabBarIsHiddenForOneTabAndShownForTwoOrMore() {
        let model = makeModel()
        XCTAssertFalse(model.showsChatTabsBar)

        model.sendText = "draft"
        PrismKeyboardCommand.newChatTab.perform(on: model)
        XCTAssertTrue(model.showsChatTabsBar)

        model.closeChatTab(model.selectedSessionID)
        XCTAssertFalse(model.showsChatTabsBar)
    }

    func testCommandNumberSelectsMatchingOneBasedChatTab() {
        let model = makeModel()
        let firstID = model.selectedSessionID
        model.sendText = "draft"
        PrismKeyboardCommand.newChatTab.perform(on: model)
        let secondID = model.selectedSessionID
        model.sendText = "draft"
        PrismKeyboardCommand.newChatTab.perform(on: model)
        let thirdID = model.selectedSessionID

        PrismKeyboardCommand.selectChatTab(1).perform(on: model)
        XCTAssertEqual(model.selectedSessionID, firstID)
        PrismKeyboardCommand.selectChatTab(2).perform(on: model)
        XCTAssertEqual(model.selectedSessionID, secondID)
        PrismKeyboardCommand.selectChatTab(3).perform(on: model)
        XCTAssertEqual(model.selectedSessionID, thirdID)
    }

    func testCommandNumberOutsideOpenTabRangeDoesNothing() {
        let model = makeModel()
        model.sendText = "draft"
        PrismKeyboardCommand.newChatTab.perform(on: model)
        let selectedID = model.selectedSessionID

        PrismKeyboardCommand.selectChatTab(3).perform(on: model)

        XCTAssertEqual(model.selectedSessionID, selectedID)
    }

    func testDraftsRemainPrivateToEachChatWhenSwitchingTabs() {
        let model = makeModel()
        let firstChatID = model.selectedSessionID
        model.sendText = "draft for first chat"

        PrismKeyboardCommand.newChatTab.perform(on: model)
        let secondChatID = model.selectedSessionID
        XCTAssertNotEqual(firstChatID, secondChatID)
        XCTAssertEqual(model.sendText, "", "A new chat must not inherit another chat's draft")

        model.sendText = "draft for second chat"
        model.selectSession(id: firstChatID)
        XCTAssertEqual(model.sendText, "draft for first chat")

        model.selectSession(id: secondChatID)
        XCTAssertEqual(model.sendText, "draft for second chat")
    }
}
