import Foundation

struct PrismUsageSessionState: Equatable, Sendable {
    let snapshot: PrismUsageSnapshot?
    let isLoading: Bool
    let errorMessage: String?

    static let empty = PrismUsageSessionState()

    init(
        snapshot: PrismUsageSnapshot? = nil,
        isLoading: Bool = false,
        errorMessage: String? = nil
    ) {
        self.snapshot = snapshot
        self.isLoading = isLoading
        self.errorMessage = errorMessage
    }
}

actor PrismUsageSessionStore {
    private struct ChatSession {
        var state = PrismUsageSessionState.empty
        var latestRequestID: UUID?
    }

    private var sessionsByChatID: [String: ChatSession] = [:]
    private let history: PrismUsageHistoryStore?

    /// `history` is the long-lived daily ledger. It is optional so focused tests
    /// can exercise the session cache without touching the app's preferences.
    init(history: PrismUsageHistoryStore? = nil) {
        self.history = history
    }

    func state(for chatID: String) -> PrismUsageSessionState {
        sessionsByChatID[chatID]?.state ?? .empty
    }

    func refresh(
        chatID: String,
        historyKey: String? = nil,
        load: @escaping @Sendable () async throws -> PrismUsageSnapshot
    ) async {
        let requestID = UUID()
        var session = sessionsByChatID[chatID] ?? ChatSession()
        session.latestRequestID = requestID
        session.state = PrismUsageSessionState(
            snapshot: session.state.snapshot,
            isLoading: true
        )
        sessionsByChatID[chatID] = session

        do {
            let snapshot = try await load()
            guard var currentSession = sessionsByChatID[chatID],
                  currentSession.latestRequestID == requestID else {
                return
            }
            currentSession.latestRequestID = nil
            currentSession.state = PrismUsageSessionState(snapshot: snapshot)
            sessionsByChatID[chatID] = currentSession
            await history?.record(snapshot: snapshot, sessionID: historyKey ?? chatID)
        } catch {
            guard var currentSession = sessionsByChatID[chatID],
                  currentSession.latestRequestID == requestID else {
                return
            }
            currentSession.latestRequestID = nil
            currentSession.state = PrismUsageSessionState(
                snapshot: currentSession.state.snapshot,
                errorMessage: error.localizedDescription
            )
            sessionsByChatID[chatID] = currentSession
        }
    }
}
