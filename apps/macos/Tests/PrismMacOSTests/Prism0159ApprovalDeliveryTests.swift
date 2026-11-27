import XCTest
@testable import PrismMacOS

private final class ApprovalWindowActivationSpy: PrismAppWindowActivating {
    private(set) var calls = 0

    func bringPrismWindowForward() throws {
        calls += 1
    }
}

/// Regression coverage for approval requests that arrive while another chat is
/// selected, and for the model state the pinned approval card reads.
///
/// The delivery bug in 0.1.5.8 was not in the model: the request was published
/// and stored, but the card was rendered at the end of the transcript's scroll
/// content and could not be reached. These tests pin the model half of the
/// contract: a request owned by another chat becomes visible as soon as that
/// chat is selected, and a decision resolves the waiting handler.
@MainActor
final class Prism0159ApprovalDeliveryTests: XCTestCase {
    func testPendingApprovalBecomesVisibleWhenItsChatIsSelected() async throws {
        let suiteName = "PrismApprovalSwitch-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }

        let model = PrismAppModel(
            service: PrismCoreServiceClient { _ in [:] },
            preferences: preferences
        )
        let activator = ApprovalWindowActivationSpy()
        model.approvalWindowActivator = activator
        model.approvalTimeoutSeconds = 5

        let firstChatID = model.selectedSessionID
        // `canCreateNewChat` refuses to stack another draft on an empty chat.
        if let firstIndex = model.sessions.firstIndex(where: { $0.id == firstChatID }) {
            model.sessions[firstIndex].messages = [
                PrismTranscriptMessage(role: "user", text: "first chat")
            ]
        }
        model.addSession()
        let approvalChatID = model.selectedSessionID
        XCTAssertNotEqual(firstChatID, approvalChatID)

        guard let index = model.sessions.firstIndex(where: { $0.id == approvalChatID }) else {
            return XCTFail("approval chat disappeared")
        }
        model.sessions[index].runtimeID = "runtime-approval-chat"
        model.sessions[index].messages = [
            PrismTranscriptMessage(role: "user", text: "long transcript"),
            PrismTranscriptMessage(role: "assistant", text: "still waiting")
        ]

        // The user is looking at the other chat when the request arrives.
        model.selectSession(id: firstChatID)

        let request = PrismApprovalRequest(
            serverRequestID: "srq-switch",
            requestID: "request-switch",
            sessionID: "runtime-approval-chat",
            command: "write_workspace_file",
            description: "Prism wants to create or replace a file.",
            choices: [.once, .deny],
            toolName: "write_workspace_file"
        )
        let pending = Task {
            await model.presentApprovalForTesting(request, localSessionID: approvalChatID)
        }

        try await Task.sleep(nanoseconds: 100_000_000)
        XCTAssertFalse(model.showApproval, "a card for a background chat must not overlay the current one")
        XCTAssertTrue(model.approvalRequests.isEmpty)

        // Selecting the owner chat is what makes the request actionable.
        model.selectSession(id: approvalChatID)

        XCTAssertTrue(model.showApproval)
        XCTAssertEqual(model.approvalRequests.map(\.serverRequestID), ["srq-switch"])
        XCTAssertEqual(activator.calls, 1)

        model.respondToApproval(serverRequestID: "srq-switch", choice: .deny)
        let decision = await pending.value
        XCTAssertEqual(decision.choice, .deny)
        XCTAssertFalse(model.showApproval)
        XCTAssertTrue(model.approvalRequests.isEmpty)
    }
}
