import Foundation
import SwiftUI

/// Text of the message composer, kept away from `PrismAppModel`.
///
/// The draft used to be stored in a `@Published` dictionary on the app model,
/// so every keystroke published `objectWillChange` to the whole workspace: the
/// transcript body was re-evaluated and its TextKit rows were measured again
/// while the user was still typing. That is the typing lag this type removes.
///
/// The text now lives here. Only the composer's text field and its send button
/// observe this object; the transcript never does. The app model is written
/// once the typing pauses (`commitDelay`), and immediately on submit, on a chat
/// switch and when the composer disappears, so draft-dependent rules (empty
/// chat, retry availability) still see the real text.
@MainActor
final class PrismComposerDraftState: ObservableObject {
    /// Text of the composer for the active chat. Published on purpose: the text
    /// field and the send button are the only subscribers.
    @Published private(set) var text: String = ""
    /// The chat `text` belongs to.
    @Published private(set) var sessionID: UUID?

    /// Writes one chat's draft into the app model. Returns `false` when the
    /// model is showing another chat, so the draft stays pending here.
    var onCommit: ((UUID, String) -> Bool)?

    /// How long typing must pause before the model is updated. 0.2 s collapses
    /// a burst of keystrokes into one model write while staying under the
    /// threshold where the empty-chat / New Chat rules would feel stale.
    var commitDelay: TimeInterval = 0.2

    /// Drafts of chats that are not selected right now. A chat switch must not
    /// drop whatever was typed but not yet committed.
    private var drafts: [UUID: String] = [:]
    private var pendingSessions: Set<UUID> = []
    private var commitTask: Task<Void, Never>?
    /// The last value the model was known to hold for the active chat. Used to
    /// tell our own echo apart from a real external write (retry, failed send).
    private var lastModelText = ""

    // MARK: - Counters (responsiveness tests)

    /// Every text change received from the text view.
    private(set) var keystrokesReceived = 0
    /// Every write into the app model.
    private(set) var commitsPerformed = 0
    /// Keystrokes collapsed by the debounce (received - committed).
    var collapsedKeystrokes: Int { max(0, keystrokesReceived - commitsPerformed) }

    // MARK: - Lifecycle

    /// Switches the composer to `sessionID`, showing the local draft if the
    /// user already typed one for that chat, otherwise the model's text.
    func activate(sessionID: UUID, modelText: String) {
        if let current = self.sessionID, current != sessionID {
            commit(sessionID: current)
        }
        self.sessionID = sessionID
        lastModelText = modelText

        if pendingSessions.contains(sessionID), let local = drafts[sessionID] {
            if text != local { text = local }
            if local != modelText { scheduleCommit() }
        } else {
            drafts[sessionID] = modelText
            if text != modelText { text = modelText }
        }
    }

    /// A text change from the text view.
    func type(_ newText: String) {
        guard newText != text else { return }
        text = newText
        keystrokesReceived += 1
        guard let sessionID else { return }
        drafts[sessionID] = newText
        pendingSessions.insert(sessionID)
        scheduleCommit()
    }

    /// A write made elsewhere in the app (retry, a restored failed submission,
    /// the submit path clearing the field). Ignored while the user is typing so
    /// an echo cannot rewind the caret.
    func adoptExternalText(_ newText: String) {
        guard let sessionID else { return }
        guard newText != lastModelText else { return }
        lastModelText = newText
        guard !pendingSessions.contains(sessionID) else { return }
        guard newText != drafts[sessionID] else { return }
        drafts[sessionID] = newText
        if text != newText { text = newText }
    }

    /// Writes the active draft immediately (submit, chat switch, view teardown).
    func flush() {
        commitTask?.cancel()
        commitTask = nil
        guard let sessionID else { return }
        commit(sessionID: sessionID)
    }

    /// True when the local draft has something to send. The send button uses
    /// this instead of the model's (debounced) copy, so it stays instant.
    var hasSendableText: Bool {
        !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    /// Awaits the debounced write. Tests only.
    func waitForScheduledCommit() async {
        await commitTask?.value
    }

    // MARK: - Debounce

    private func scheduleCommit() {
        commitTask?.cancel()
        let delay = commitDelay
        commitTask = Task { @MainActor [weak self] in
            guard delay > 0 else {
                self?.flush()
                return
            }
            try? await Task.sleep(nanoseconds: UInt64(delay * 1_000_000_000))
            guard !Task.isCancelled else { return }
            self?.flush()
        }
    }

    private func commit(sessionID: UUID) {
        guard pendingSessions.contains(sessionID),
              let text = drafts[sessionID] else { return }
        if sessionID == self.sessionID, text == lastModelText {
            pendingSessions.remove(sessionID)
            return
        }
        guard let onCommit else { return }
        // The model can only hold the selected chat's draft. A chat that is no
        // longer selected keeps its text here and is written on return.
        guard onCommit(sessionID, text) else { return }
        pendingSessions.remove(sessionID)
        commitsPerformed += 1
        if sessionID == self.sessionID {
            lastModelText = text
        }
    }
}
