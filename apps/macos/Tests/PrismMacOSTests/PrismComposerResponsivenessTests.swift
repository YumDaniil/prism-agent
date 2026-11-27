import AppKit
import Combine
import SwiftUI
import XCTest
@testable import PrismMacOS

/// Responsiveness contract for the composer and the streaming transcript.
///
/// The two user-visible complaints behind these tests:
/// 1. typing in the message field lagged, because the draft lived in a
///    `@Published` property of `PrismAppModel` and every character invalidated
///    the whole workspace (transcript rows included);
/// 2. the transcript jerked during an answer because every token ran an
///    animated `scrollTo`, with no idea whether the user had scrolled away.
///
/// Every number asserted here comes from the production types: the real
/// `PrismAppModel` for publishes, the real `PrismTranscriptMessageList` /
/// `TranscriptMessage` bodies for render counts, and the real follow policy.
@MainActor
final class PrismComposerResponsivenessTests: XCTestCase {

    // MARK: - Fixtures

    private func makeModel() -> PrismAppModel {
        let service = PrismCoreServiceClient { request in
            throw PrismCoreServiceError.transport("test stub: \(request.method)")
        }
        return makeIsolatedPrismAppModel(service: service)
    }

    private func makeMessages(_ count: Int) -> [PrismTranscriptMessage] {
        (0..<count).map { index in
            if index.isMultiple(of: 2) {
                return PrismTranscriptMessage(
                    role: "user",
                    text: "Вопрос \(index): как работает автопрокрутка в длинном чате?"
                )
            }
            return PrismTranscriptMessage(
                role: "assistant",
                text: "Ответ \(index): список сообщений не перестраивается на каждый токен.\n\n- строка один\n- строка два"
            )
        }
    }

    private func attachDraft(to model: PrismAppModel, delay: TimeInterval = 0.02) -> PrismComposerDraftState {
        let draft = PrismComposerDraftState()
        draft.commitDelay = delay
        draft.onCommit = { sessionID, text in
            guard model.selectedSessionID == sessionID else { return false }
            model.sendText = text
            return true
        }
        draft.activate(sessionID: model.selectedSessionID, modelText: model.sendText)
        return draft
    }

    private func pump(_ interval: TimeInterval = 0.01) {
        RunLoop.main.run(until: Date().addingTimeInterval(interval))
    }

    // MARK: - Typing: model writes per 100 characters

    func testTypingOneHundredCharactersTurnsIntoOneModelWrite() async {
        let model = makeModel()
        var publishes = 0
        let token = model.objectWillChange.sink { _ in publishes += 1 }
        defer { token.cancel() }

        // The 0.1.7.4 path: the field was bound straight to `model.sendText`.
        for _ in 0..<100 {
            model.sendText += "а"
        }
        let legacyPublishes = publishes
        XCTAssertEqual(legacyPublishes, 100, "one whole-workspace invalidation per character before the fix")

        model.sendText = ""
        publishes = 0
        let draft = attachDraft(to: model)

        var typed = ""
        for _ in 0..<100 {
            typed += "б"
            draft.type(typed)
        }

        XCTAssertEqual(publishes, 0, "typing must not publish to the chat model")
        XCTAssertEqual(draft.keystrokesReceived, 100)

        await draft.waitForScheduledCommit()

        XCTAssertEqual(publishes, 1, "a 100-character burst becomes one debounced model write")
        XCTAssertEqual(draft.commitsPerformed, 1)
        XCTAssertEqual(draft.collapsedKeystrokes, 99)
        XCTAssertEqual(model.sendText, typed)

        print("[measure] typing 100 chars: before=\(legacyPublishes) model publishes, after=\(publishes)")
    }

    func testDraftIsKeptPerChatAndCommittedOnReturn() {
        let model = makeModel()
        let firstID = model.selectedSessionID
        let second = Session(title: "Второй чат", mode: .universal)
        model.sessions.append(second)

        let draft = attachDraft(to: model, delay: 30)
        draft.type("черновик первого чата")

        model.selectSession(id: second.id)
        draft.activate(sessionID: model.selectedSessionID, modelText: model.sendText)
        XCTAssertEqual(draft.text, "", "another chat starts with its own draft")
        XCTAssertEqual(model.sendText, "", "the first chat's text is not written into the second one")

        draft.type("черновик второго")
        model.selectSession(id: firstID)
        draft.activate(sessionID: model.selectedSessionID, modelText: model.sendText)

        XCTAssertEqual(draft.text, "черновик первого чата", "returning restores what was typed")
        draft.flush()
        XCTAssertEqual(draft.commitsPerformed, 1, "the returned draft is committed once")
        XCTAssertEqual(model.sendText, "черновик первого чата")
    }

    func testExternalModelTextIsAdoptedOnlyWhileIdle() {
        let model = makeModel()
        let draft = attachDraft(to: model, delay: 30)

        model.sendText = "текст из повтора"
        draft.adoptExternalText(model.sendText)
        XCTAssertEqual(draft.text, "текст из повтора")

        draft.type("пользователь печатает")
        draft.adoptExternalText("внешняя запись")
        XCTAssertEqual(draft.text, "пользователь печатает", "a model echo must not rewind the caret")
    }

    func testFlushWritesBeforeSubmitSeesTheText() {
        let model = makeModel()
        let draft = attachDraft(to: model, delay: 30)
        draft.type("отправить сейчас")
        XCTAssertTrue(model.sendText.isEmpty)

        draft.flush()

        XCTAssertEqual(model.sendText, "отправить сейчас")
        XCTAssertTrue(model.canSubmit)
        XCTAssertEqual(draft.commitsPerformed, 1)
    }

    // MARK: - Scroll follow policy

    func testFollowStopsWhenUserScrollsUpAndResumesAtBottom() {
        var state = PrismTranscriptFollowState()
        XCTAssertTrue(state.isFollowing)
        XCTAssertTrue(state.shouldAutoScroll(at: 0), "at the bottom the transcript follows")

        state.noteScroll(distanceFromBottom: 240)
        XCTAssertFalse(state.isFollowing, "one deliberate scroll up stops the follow")

        var scrollsWhileBrowsing = 0
        for step in 0..<100 where state.shouldAutoScroll(at: 1 + Double(step) * 0.01) {
            scrollsWhileBrowsing += 1
        }
        XCTAssertEqual(scrollsWhileBrowsing, 0, "the transcript never pulls the user back down")
        XCTAssertEqual(state.skippedWhileBrowsing, 100)

        state.noteScroll(distanceFromBottom: 4)
        XCTAssertTrue(state.isFollowing, "coming back to the bottom resumes following")
        XCTAssertTrue(state.shouldAutoScroll(at: 3))
    }

    func testFollowHysteresisIgnoresSmallContentGrowth() {
        var state = PrismTranscriptFollowState()
        // Content grew by less than a line since the last scroll: still following.
        state.noteScroll(distanceFromBottom: 30)
        XCTAssertTrue(state.isFollowing)

        // Leaving is decided by the user's scroll, resuming needs the bottom zone.
        state.noteScroll(distanceFromBottom: 41)
        XCTAssertFalse(state.isFollowing)
        state.noteScroll(distanceFromBottom: 20)
        XCTAssertFalse(state.isFollowing, "20 pt above the bottom is still browsing")
        state.noteScroll(distanceFromBottom: 11)
        XCTAssertTrue(state.isFollowing)
    }

    func testAutoScrollIsThrottledToTenPerSecond() {
        var state = PrismTranscriptFollowState()
        var times: [TimeInterval] = []
        // 200 tokens in one second: one every 5 ms.
        for step in 0..<200 {
            let time = Double(step) * 0.005
            if state.shouldAutoScroll(at: time) {
                times.append(time)
            }
        }

        XCTAssertLessThanOrEqual(times.count, 11, "at most ten scrolls per second")
        for (previous, next) in zip(times, times.dropFirst()) {
            XCTAssertGreaterThanOrEqual(next - previous, 0.099)
        }
        print("[measure] 100 tokens: scrolls=\(min(times.count, 100)) (throttled), skippedByThrottle=\(state.skippedByThrottle)")
    }

    func testHundredTokensAtTheBottomProduceAtMostOneScrollPerHundredMilliseconds() {
        var state = PrismTranscriptFollowState()
        var performed = 0
        // 100 tokens arriving as fast as the transport can deliver them.
        for _ in 0..<100 where state.shouldAutoScroll(at: 10) {
            performed += 1
        }
        // Same timestamp: only the first one can pass.
        XCTAssertEqual(performed, 1)
        XCTAssertEqual(state.skippedByThrottle, 99)

        var overOneSecond = 0
        for step in 0..<100 where state.shouldAutoScroll(at: 11 + Double(step) * 0.01) {
            overOneSecond += 1
        }
        XCTAssertLessThanOrEqual(overOneSecond, 10)
    }

    func testScrollGeometryHandlesFlippedAndUnflippedDocuments() {
        let flippedBottom = NSRect(x: 0, y: 700, width: 600, height: 300)
        XCTAssertEqual(
            PrismTranscriptScrollMetrics.distanceFromBottom(
                documentHeight: 1000, visibleRect: flippedBottom, isFlipped: true
            ),
            0
        )
        XCTAssertEqual(
            PrismTranscriptScrollMetrics.distanceFromBottom(
                documentHeight: 1000,
                visibleRect: NSRect(x: 0, y: 400, width: 600, height: 300),
                isFlipped: true
            ),
            300
        )
        XCTAssertEqual(
            PrismTranscriptScrollMetrics.distanceFromBottom(
                documentHeight: 1000,
                visibleRect: NSRect(x: 0, y: 700, width: 600, height: 300),
                isFlipped: false
            ),
            700
        )
        // A short document cannot report a negative distance.
        XCTAssertEqual(
            PrismTranscriptScrollMetrics.distanceFromBottom(
                documentHeight: 100,
                visibleRect: NSRect(x: 0, y: 0, width: 600, height: 300),
                isFlipped: true
            ),
            0
        )
    }

    func testDriverUsedByTheViewFollowsOnlyWhilePinned() {
        let driver = PrismTranscriptScrollDriver()
        var now: TimeInterval = 100
        driver.clock = { now }

        XCTAssertTrue(driver.shouldAutoScroll(), "a fresh transcript follows the answer")
        driver.noteScroll(distanceFromBottom: 200)
        XCTAssertFalse(driver.shouldAutoScroll(), "scrolling up stops the follow")
        driver.noteScroll(distanceFromBottom: 0)
        now += 1
        XCTAssertTrue(driver.shouldAutoScroll(), "returning to the bottom resumes it")
    }

    // MARK: - The streaming answer does not rebuild the saved list

    /// Hosts the production list next to the production streaming row. The
    /// host itself observes the model, so every token re-evaluates the host
    /// body exactly like `WorkspaceView` does; `.equatable()` is what keeps the
    /// saved rows out of that pass.
    private struct TranscriptHostProbe: View {
        @ObservedObject var model: PrismAppModel
        let messages: [PrismTranscriptMessage]

        var body: some View {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    PrismTranscriptMessageList(
                        snapshot: PrismTranscriptSnapshot(messages: messages, canStartNewSession: false),
                        editingText: .constant(""),
                        onCancelEditing: {},
                        onSubmitEditing: { _ in },
                        onRetry: { _ in },
                        onEdit: { _ in },
                        onBranch: { _ in },
                        onExport: { _, _ in }
                    )
                    .equatable()
                    PrismStreamingAnswerSection(model: model)
                }
            }
            .environmentObject(PrismWorkspacePreferences())
        }
    }

    private func host<V: View>(_ view: V) -> NSWindow {
        let frame = NSRect(x: 0, y: 0, width: 760, height: 640)
        let host = NSHostingView(rootView: view)
        host.frame = frame
        let window = NSWindow(contentRect: frame, styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.orderFront(nil)
        host.layoutSubtreeIfNeeded()
        pump(0.05)
        host.layoutSubtreeIfNeeded()
        return window
    }

    private struct StreamingMeasurement {
        var seconds: TimeInterval
        var savedRows: Int
        var listBodies: Int
        var streamingRows: Int
    }

    /// Drives `tokenCount` tokens into a hosted transcript and records what
    /// SwiftUI did. The host observes the model, so every token re-evaluates
    /// the host body exactly like `WorkspaceView` does.
    private func measureStreaming(
        messages: [PrismTranscriptMessage],
        tokenCount: Int
    ) throws -> StreamingMeasurement {
        let model = makeModel()
        model.sessions[0].messages = messages
        let window = host(TranscriptHostProbe(model: model, messages: messages))
        defer { window.orderOut(nil) }
        pump(0.05)
        let documentHeight = firstScrollView(in: window.contentView ?? NSView())?
            .documentView?.frame.height ?? 0
        guard documentHeight > 100 else {
            throw XCTSkip("SwiftUI did not lay out the hosted transcript in this environment")
        }

        PrismTranscriptRenderMetrics.reset()
        let started = Date()
        for _ in 0..<tokenCount {
            model.streamingAnswer += "т"
            pump(0.003)
        }
        let elapsed = Date().timeIntervalSince(started)
        return StreamingMeasurement(
            seconds: elapsed,
            savedRows: PrismTranscriptRenderMetrics.savedRowEvaluations,
            listBodies: PrismTranscriptRenderMetrics.listEvaluations,
            streamingRows: PrismTranscriptRenderMetrics.streamingRowEvaluations
        )
    }

    func testStreamingTokensDoNotRebuildTheSavedTranscript() throws {
        let messages = makeMessages(40)
        let after = try measureStreaming(messages: messages, tokenCount: 100)

        print("[measure] 100 tokens over 40 saved messages (new list): saved-row bodies=\(after.savedRows), list bodies=\(after.listBodies), streaming row=\(after.streamingRows), \(Int(after.seconds * 1000)) ms")

        XCTAssertEqual(after.savedRows, 0, "a token must not re-evaluate a saved row")
        XCTAssertGreaterThan(after.streamingRows, 50, "the live row still follows the stream")
        XCTAssertLessThanOrEqual(after.listBodies, 1, "the equatable list body is skipped while the snapshot is unchanged")
    }

    /// A long transcript must not materialize every row: the old plain stack
    /// re-measured every row's TextKit view on each token.
    func testLongTranscriptOnlyMaterializesVisibleRows() throws {
        let messages = makeMessages(60)
        let model = makeModel()
        model.sessions[0].messages = messages
        let window = host(TranscriptHostProbe(model: model, messages: messages))
        defer { window.orderOut(nil) }
        pump(0.05)

        let rows = PrismTranscriptRenderMetrics.savedRowEvaluations
        print("[measure] 60 saved messages on screen: \(rows) row bodies materialized")
        XCTAssertGreaterThan(rows, 0)
        XCTAssertLessThan(rows, 60, "a lazy transcript only builds the visible rows")
    }

    private final class DistanceRecorder {
        var distances: [CGFloat] = []
        var last: CGFloat? { distances.last }
    }

    private struct ScrollObserverProbeHost: View {
        let recorder: DistanceRecorder

        var body: some View {
            ScrollView {
                VStack(spacing: 0) {
                    Color.clear.frame(height: 2000)
                    PrismTranscriptScrollObserver { distance in
                        recorder.distances.append(distance)
                    }
                    .frame(height: 1)
                }
            }
        }
    }

    /// The auto-scroll policy is only as good as the distance it is fed.
    func testScrollObserverReportsDistanceFromBottom() throws {
        let recorder = DistanceRecorder()
        let window = host(ScrollObserverProbeHost(recorder: recorder))
        defer { window.orderOut(nil) }
        pump(0.05)

        guard let scrollView = firstScrollView(in: window.contentView ?? NSView()),
              let document = scrollView.documentView else {
            throw XCTSkip("the hosted ScrollView is not backed by NSScrollView here")
        }
        let documentHeight = document.frame.height
        let viewport = scrollView.contentView.bounds.height
        XCTAssertFalse(recorder.distances.isEmpty, "the probe must report at least once")
        let atTop = try XCTUnwrap(recorder.last)
        XCTAssertEqual(atTop, documentHeight - viewport, accuracy: 2, "a fresh transcript reports the whole content below the fold")

        scrollView.contentView.scroll(to: NSPoint(x: 0, y: 600))
        scrollView.reflectScrolledClipView(scrollView.contentView)
        pump(0.05)
        let afterScroll = try XCTUnwrap(recorder.last)
        XCTAssertEqual(afterScroll, atTop - 600, accuracy: 2)

        scrollView.contentView.scroll(to: NSPoint(x: 0, y: documentHeight))
        scrollView.reflectScrolledClipView(scrollView.contentView)
        pump(0.05)
        XCTAssertEqual(try XCTUnwrap(recorder.last), 0, accuracy: 2, "the bottom reads as zero distance")
    }

    private final class ScrollTargetBox: ObservableObject {
        @Published var target: Int?
    }

    private struct ScrollToProbeHost: View {
        let messages: [PrismTranscriptMessage]
        @ObservedObject var box: ScrollTargetBox

        var body: some View {
            ScrollViewReader { proxy in
                ScrollView {
                    VStack(alignment: .leading, spacing: 16) {
                        PrismTranscriptMessageList(
                            snapshot: PrismTranscriptSnapshot(messages: messages, canStartNewSession: false),
                            editingText: .constant(""),
                            onCancelEditing: {},
                            onSubmitEditing: { _ in },
                            onRetry: { _ in },
                            onEdit: { _ in },
                            onBranch: { _ in },
                            onExport: { _, _ in }
                        )
                        .equatable()
                        Color.clear.frame(height: 1).id("conversation-bottom")
                    }
                }
                .onChange(of: box.target) { _, target in
                    guard let target else { return }
                    proxy.scrollTo(target == -1 ? "conversation-bottom" : "message-\(target)", anchor: .center)
                }
            }
        }
    }

    private func firstScrollView(in view: NSView) -> NSScrollView? {
        if let scrollView = view as? NSScrollView { return scrollView }
        for subview in view.subviews {
            if let found = firstScrollView(in: subview) { return found }
        }
        return nil
    }

    /// The lazy stack must not break "jump to message" (search) or the bottom
    /// sentinel the auto-scroll uses.
    func testScrollToWorksWithLazyTranscriptRows() throws {
        let messages = makeMessages(60)
        let box = ScrollTargetBox()
        let window = host(ScrollToProbeHost(messages: messages, box: box))
        defer { window.orderOut(nil) }
        pump(0.05)

        guard let scrollView = firstScrollView(in: window.contentView ?? NSView()) else {
            throw XCTSkip("the hosted ScrollView is not backed by NSScrollView here")
        }
        let initialY = scrollView.contentView.documentVisibleRect.origin.y
        XCTAssertEqual(initialY, 0)

        box.target = 55
        pump(0.1)
        let jumpedY = scrollView.contentView.documentVisibleRect.origin.y
        XCTAssertGreaterThan(jumpedY, 100, "scrollTo must reach a row far down the lazy list")

        box.target = -1
        pump(0.1)
        let bottomY = scrollView.contentView.documentVisibleRect.origin.y
        XCTAssertGreaterThan(bottomY, jumpedY, "the bottom sentinel is always materialized")
    }

    func testTypingDoesNotRebuildTheSavedTranscript() throws {
        let model = makeModel()
        let messages = makeMessages(40)
        model.sessions[0].messages = messages
        let window = host(TranscriptHostProbe(model: model, messages: messages))
        defer { window.orderOut(nil) }
        pump(0.05)
        let renderedAtLaunch = PrismTranscriptRenderMetrics.listEvaluations
        try XCTSkipIf(renderedAtLaunch == 0, "SwiftUI did not evaluate the hosted transcript in this environment")

        PrismTranscriptRenderMetrics.reset()
        let draft = attachDraft(to: model, delay: 30)
        var typed = ""
        for _ in 0..<100 {
            typed += "в"
            draft.type(typed)
            pump(0.003)
        }
        let savedRows = PrismTranscriptRenderMetrics.savedRowEvaluations
        let lists = PrismTranscriptRenderMetrics.listEvaluations

        print("[measure] typing 100 chars over 40 saved messages: saved-row bodies=\(savedRows), list bodies=\(lists)")
        XCTAssertEqual(savedRows, 0, "typing must not re-evaluate saved rows")
        XCTAssertLessThanOrEqual(lists, 1)
    }
}
