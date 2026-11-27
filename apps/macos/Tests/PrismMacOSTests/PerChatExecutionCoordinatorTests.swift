import XCTest
@testable import PrismMacOS

final class PerChatExecutionCoordinatorTests: XCTestCase {
    func testDifferentChatsCanRunAtTheSameTime() async {
        let coordinator = PerChatExecutionCoordinator()

        async let firstStart = coordinator.start(chatID: "chat-a")
        async let secondStart = coordinator.start(chatID: "chat-b")
        let (firstResult, secondResult) = await (firstStart, secondStart)

        guard case .started(let firstToken) = firstResult else {
            XCTFail("First chat should be admitted")
            return
        }
        guard case .started(let secondToken) = secondResult else {
            XCTFail("Second chat should be admitted independently")
            return
        }

        XCTAssertNotEqual(firstToken, secondToken)
        XCTAssertEqual(firstToken.chatID, "chat-a")
        XCTAssertEqual(secondToken.chatID, "chat-b")

        let firstState = await coordinator.state(for: "chat-a")
        let secondState = await coordinator.state(for: "chat-b")
        XCTAssertEqual(firstState, .running(token: firstToken))
        XCTAssertEqual(secondState, .running(token: secondToken))
    }

    func testCompletionAndFailureOnlyChangeTheirOwnChat() async {
        let coordinator = PerChatExecutionCoordinator()
        let firstResult = await coordinator.start(chatID: "chat-a")
        let secondResult = await coordinator.start(chatID: "chat-b")
        guard case .started(let firstToken) = firstResult,
              case .started(let secondToken) = secondResult else {
            XCTFail("Both chats should start")
            return
        }

        let completed = await coordinator.succeed(firstToken)
        XCTAssertTrue(completed)
        let secondWhileFirstFinished = await coordinator.state(for: "chat-b")
        XCTAssertEqual(secondWhileFirstFinished, .running(token: secondToken))

        let failed = await coordinator.fail(secondToken, message: "provider unavailable")
        XCTAssertTrue(failed)
        let firstState = await coordinator.state(for: "chat-a")
        let secondState = await coordinator.state(for: "chat-b")
        XCTAssertEqual(firstState, .succeeded(token: firstToken))
        XCTAssertEqual(secondState, .failed(token: secondToken, message: "provider unavailable"))
    }

    func testRepeatedStartForBusyChatReturnsExistingTokenWithoutReplacingIt() async {
        let coordinator = PerChatExecutionCoordinator()
        let firstResult = await coordinator.start(chatID: "chat-a")
        guard case .started(let firstToken) = firstResult else {
            XCTFail("Initial start should be admitted")
            return
        }

        let repeatedResult = await coordinator.start(chatID: "chat-a")
        XCTAssertEqual(repeatedResult, .alreadyRunning(token: firstToken))
        let stateWhileBusy = await coordinator.state(for: "chat-a")
        XCTAssertEqual(stateWhileBusy, .running(token: firstToken))

        let completed = await coordinator.succeed(firstToken)
        XCTAssertTrue(completed)
        let nextResult = await coordinator.start(chatID: "chat-a")
        guard case .started(let nextToken) = nextResult else {
            XCTFail("A terminal chat should accept a new execution")
            return
        }
        XCTAssertNotEqual(firstToken, nextToken)
    }

    func testCancellationByTokenOnlyCancelsThatChat() async {
        let coordinator = PerChatExecutionCoordinator()
        let firstResult = await coordinator.start(chatID: "chat-a")
        let secondResult = await coordinator.start(chatID: "chat-b")
        guard case .started(let firstToken) = firstResult,
              case .started(let secondToken) = secondResult else {
            XCTFail("Both chats should start")
            return
        }

        let cancelled = await coordinator.cancel(firstToken)
        XCTAssertTrue(cancelled)
        let firstState = await coordinator.state(for: "chat-a")
        let secondState = await coordinator.state(for: "chat-b")
        XCTAssertEqual(firstState, .cancelled(token: firstToken))
        XCTAssertEqual(secondState, .running(token: secondToken))

        let staleCompletion = await coordinator.succeed(firstToken)
        XCTAssertFalse(staleCompletion)
        let stateAfterStaleCompletion = await coordinator.state(for: "chat-a")
        XCTAssertEqual(stateAfterStaleCompletion, .cancelled(token: firstToken))
    }
}
