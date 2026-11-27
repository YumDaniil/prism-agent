import Foundation

struct ChatExecutionToken: Hashable, Sendable {
    let chatID: String
    let id: UUID

    init(chatID: String, id: UUID = UUID()) {
        self.chatID = chatID
        self.id = id
    }
}

enum ChatExecutionState: Equatable, Sendable {
    case idle
    case running(token: ChatExecutionToken)
    case succeeded(token: ChatExecutionToken)
    case failed(token: ChatExecutionToken, message: String)
    case cancelled(token: ChatExecutionToken)

    var token: ChatExecutionToken? {
        switch self {
        case .idle:
            return nil
        case .running(let token), .succeeded(let token), .cancelled(let token):
            return token
        case .failed(let token, _):
            return token
        }
    }

    var isRunning: Bool {
        if case .running = self { return true }
        return false
    }
}

enum ChatExecutionStartResult: Equatable, Sendable {
    case started(token: ChatExecutionToken)
    case alreadyRunning(token: ChatExecutionToken)

    var token: ChatExecutionToken {
        switch self {
        case .started(let token), .alreadyRunning(let token):
            return token
        }
    }
}

/// Tracks one active execution per chat without coupling the state of different chats.
/// The caller owns the actual work task and reports its terminal result with the token.
actor PerChatExecutionCoordinator {
    private var statesByChatID: [String: ChatExecutionState] = [:]

    func start(chatID: String) -> ChatExecutionStartResult {
        if case .running(let currentToken) = statesByChatID[chatID] {
            return .alreadyRunning(token: currentToken)
        }

        let token = ChatExecutionToken(chatID: chatID)
        statesByChatID[chatID] = .running(token: token)
        return .started(token: token)
    }

    func state(for chatID: String) -> ChatExecutionState {
        statesByChatID[chatID] ?? .idle
    }

    func forget(chatID: String) {
        statesByChatID.removeValue(forKey: chatID)
    }

    @discardableResult
    func succeed(_ token: ChatExecutionToken) -> Bool {
        transition(token, to: .succeeded(token: token))
    }

    @discardableResult
    func fail(_ token: ChatExecutionToken, message: String) -> Bool {
        transition(token, to: .failed(token: token, message: message))
    }

    @discardableResult
    func cancel(_ token: ChatExecutionToken) -> Bool {
        transition(token, to: .cancelled(token: token))
    }

    private func transition(_ token: ChatExecutionToken, to terminalState: ChatExecutionState) -> Bool {
        guard case .running(let currentToken) = statesByChatID[token.chatID],
              currentToken == token else {
            return false
        }

        statesByChatID[token.chatID] = terminalState
        return true
    }
}
