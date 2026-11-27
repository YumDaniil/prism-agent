import Foundation

/// Everything the transcript message list needs to draw the saved messages.
///
/// The list is an `Equatable` view, so SwiftUI compares this value before it
/// evaluates the body. The streaming answer is deliberately *not* part of the
/// snapshot: it changes on every token and lives in its own view, so a token
/// can never invalidate every saved row (which used to rebuild each row's
/// markdown signature string and re-parse markdown).
struct PrismTranscriptSnapshot: Equatable {
    var messages: [PrismTranscriptMessage] = []
    var showToolMessages = true
    var accent = ""
    var language: AppLanguage = .russian
    var fontSize: Double = 13
    var showsTimestamp = false
    var chatLayout: PrismChatLayout = .chat
    var searchQuery = ""
    var searchMatches: [PrismTranscriptSearchMatch] = []
    var activeMatch: PrismTranscriptSearchMatch?
    var editingIndex: Int?
    var canStartNewSession = true
}

/// How many SwiftUI bodies the transcript actually evaluated.
///
/// Used by `PrismComposerResponsivenessTests` to prove that typing and
/// streaming do not rebuild the saved message list. The counters are plain
/// integer increments on the main thread.
@MainActor
enum PrismTranscriptRenderMetrics {
    /// Bodies of `PrismTranscriptMessageList` (the whole saved list).
    private(set) static var listEvaluations = 0
    /// Bodies of saved `TranscriptMessage` rows.
    private(set) static var savedRowEvaluations = 0
    /// Bodies of the live streaming row (expected to run once per token).
    private(set) static var streamingRowEvaluations = 0

    static var totalRowBodyEvaluations: Int {
        savedRowEvaluations + streamingRowEvaluations
    }

    static func noteListBody() {
        listEvaluations += 1
    }

    static func noteRowBody(streaming: Bool) {
        if streaming {
            streamingRowEvaluations += 1
        } else {
            savedRowEvaluations += 1
        }
    }

    static func reset() {
        listEvaluations = 0
        savedRowEvaluations = 0
        streamingRowEvaluations = 0
        PrismReasoningRenderMetrics.reset()
    }
}
