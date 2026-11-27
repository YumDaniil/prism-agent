import XCTest
@testable import PrismMacOS

private final class ApprovalFrameWindowSpy: PrismAppWindowActivating {
    func bringPrismWindowForward() throws {}
}

/// The exact `approval` server-request frame a live Prism Core produced for a
/// `prism_terminal` call (captured from `prism.execute` over the real gateway).
/// Decoding this fixture is the contract between Core's publication and the
/// Swift window: if the shape drifts, the card silently disappears.
@MainActor
final class Prism0159ApprovalFrameTests: XCTestCase {
    private let runtimeID = "c3cd8ed1"
    private let serverRequestID = "srq-5fad8e2c041d"

    private var liveFrameParams: [String: Any] {
        [
            "session_id": runtimeID,
            "tool_name": "prism_terminal",
            "command": "Prism action: prism_terminal\nRedacted arguments: "
                + "{\"command\":\"echo APPROVED >> /tmp/prism-approval-proof.txt\",\"timeout\":30,\"workdir\":\".\"}",
            "description": "Prism will run one foreground command in the device-wide filesystem scope, "
                + "subject to macOS permissions. The OS sandbox blocks network access and confines file "
                + "changes to that scope. Review the exact command and approve this run.",
            "pattern_key": "prism-action-once",
            "pattern_keys": ["prism-action-once"],
            "allow_session": false,
            "allow_permanent": false,
            "choices": ["once", "deny"],
            "request_id": "361f72926ecf42acb033625462a309d5",
        ]
    }

    func testLiveGatewayApprovalFrameDecodesIntoTheCardModel() throws {
        let request = try XCTUnwrap(
            PrismCoreServiceClient.decodeApprovalRequest(
                serverRequestID: serverRequestID,
                params: liveFrameParams,
                expectedRuntimeID: runtimeID,
                replayed: false
            )
        )

        XCTAssertEqual(request.serverRequestID, serverRequestID)
        XCTAssertEqual(request.requestID, "361f72926ecf42acb033625462a309d5")
        XCTAssertEqual(request.sessionID, runtimeID)
        XCTAssertEqual(request.toolName, "prism_terminal")
        XCTAssertEqual(request.choices, [.once, .deny])
        XCTAssertEqual(request.allowSession, false)
        XCTAssertEqual(request.allowPermanent, false)
        XCTAssertTrue(request.command.contains("echo APPROVED"))
    }

    func testApprovalFrameForAnotherRuntimeSessionIsRejected() {
        XCTAssertNil(
            PrismCoreServiceClient.decodeApprovalRequest(
                serverRequestID: serverRequestID,
                params: liveFrameParams,
                expectedRuntimeID: "another-runtime",
                replayed: false
            )
        )
    }

    func testDecodedFrameBecomesAVisibleCardForItsChat() async throws {
        let suiteName = "PrismApprovalFrame-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }

        let model = PrismAppModel(
            service: PrismCoreServiceClient { _ in [:] },
            preferences: preferences
        )
        model.approvalWindowActivator = ApprovalFrameWindowSpy()
        model.approvalTimeoutSeconds = 5
        let chatID = model.selectedSessionID
        guard let index = model.sessions.firstIndex(where: { $0.id == chatID }) else {
            return XCTFail("missing chat")
        }
        model.sessions[index].runtimeID = runtimeID

        let request = try XCTUnwrap(
            PrismCoreServiceClient.decodeApprovalRequest(
                serverRequestID: serverRequestID,
                params: liveFrameParams,
                expectedRuntimeID: runtimeID,
                replayed: false
            )
        )
        let pending = Task { await model.presentApprovalForTesting(request, localSessionID: chatID) }

        for _ in 0..<200 where model.approvalRequests.isEmpty {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        XCTAssertTrue(model.showApproval, "the decoded frame must make the card visible")
        XCTAssertEqual(model.approvalRequests.map(\.serverRequestID), [serverRequestID])
        XCTAssertEqual(model.approvalRequests.first?.command, request.command)

        model.respondToApproval(serverRequestID: serverRequestID, choice: .once)
        let decision = await pending.value
        XCTAssertEqual(decision.choice, .once)
        XCTAssertFalse(model.showApproval)
        XCTAssertTrue(model.approvalRequests.isEmpty)
    }
}
