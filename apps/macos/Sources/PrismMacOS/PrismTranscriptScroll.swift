import AppKit
import SwiftUI

/// Geometry helpers for the transcript's scroll position.
enum PrismTranscriptScrollMetrics {
    /// Distance in points between the bottom edge of the visible area and the
    /// bottom of the document. Zero means "the last line is on screen".
    ///
    /// `visibleRect` is `NSScrollView.contentView.documentVisibleRect`, i.e. in
    /// the document view's coordinates, so the flipped/non-flipped case has to
    /// be handled explicitly.
    static func distanceFromBottom(
        documentHeight: CGFloat,
        visibleRect: NSRect,
        isFlipped: Bool
    ) -> CGFloat {
        guard documentHeight.isFinite, visibleRect.height.isFinite, visibleRect.height > 0 else {
            return 0
        }
        let distance = isFlipped ? documentHeight - visibleRect.maxY : visibleRect.minY
        guard distance.isFinite else { return 0 }
        return max(0, distance)
    }
}

/// When the transcript is allowed to follow a streaming answer.
///
/// Two rules, both user-facing:
/// - the transcript follows the answer only while the user is at the bottom;
///   one deliberate scroll up stops it until they come back;
/// - at most one scroll per `minimumInterval` (10 per second by default), so a
///   fast token stream cannot queue one animation per token.
struct PrismTranscriptFollowState: Equatable {
    enum Phase: Equatable {
        case following
        case browsing
    }

    /// Leaving the bottom by more than this stops the follow.
    var leaveThreshold: CGFloat = 40
    /// Coming back within this distance resumes it. The gap between the two
    /// thresholds is hysteresis: a row that grows by a line cannot flip the
    /// state back and forth.
    var resumeThreshold: CGFloat = 12
    /// Minimum time between two automatic scrolls (10 per second).
    var minimumInterval: TimeInterval = 0.1

    private(set) var phase: Phase = .following
    private(set) var lastAutoScrollTime: TimeInterval = -.greatestFiniteMagnitude

    // MARK: - Counters (responsiveness tests)

    private(set) var autoScrollsPerformed = 0
    private(set) var skippedWhileBrowsing = 0
    private(set) var skippedByThrottle = 0

    var isFollowing: Bool { phase == .following }

    /// Reports the current distance from the bottom, usually from a scroll
    /// notification. Our own `scrollTo` lands at distance 0 and therefore never
    /// stops the follow.
    mutating func noteScroll(distanceFromBottom: CGFloat) {
        let distance = distanceFromBottom.isFinite ? max(0, distanceFromBottom) : 0
        switch phase {
        case .following:
            if distance > leaveThreshold {
                phase = .browsing
            }
        case .browsing:
            if distance <= resumeThreshold {
                phase = .following
            }
        }
    }

    /// Whether the caller may scroll now. Records the decision, so a burst of
    /// tokens turns into at most ten scrolls per second.
    mutating func shouldAutoScroll(at time: TimeInterval) -> Bool {
        guard isFollowing else {
            skippedWhileBrowsing += 1
            return false
        }
        guard time - lastAutoScrollTime >= minimumInterval else {
            skippedByThrottle += 1
            return false
        }
        lastAutoScrollTime = time
        autoScrollsPerformed += 1
        return true
    }

    /// The user sent a message or switched chats: follow again from now on.
    mutating func pinToBottom() {
        phase = .following
        lastAutoScrollTime = -.greatestFiniteMagnitude
    }
}

/// Reference holder for `PrismTranscriptFollowState`.
///
/// Deliberately not an `ObservableObject`: scroll notifications arrive many
/// times per second and must never invalidate the transcript. The view reads it
/// only inside scroll callbacks.
@MainActor
final class PrismTranscriptScrollDriver {
    private(set) var state = PrismTranscriptFollowState()
    var clock: () -> TimeInterval = { ProcessInfo.processInfo.systemUptime }

    func noteScroll(distanceFromBottom: CGFloat) {
        state.noteScroll(distanceFromBottom: distanceFromBottom)
    }

    func shouldAutoScroll() -> Bool {
        state.shouldAutoScroll(at: clock())
    }

    func pinToBottom() {
        state.pinToBottom()
    }

    var isFollowing: Bool { state.isFollowing }
}

/// Reports how far the enclosing `NSScrollView` is from its bottom edge.
///
/// SwiftUI's `ScrollView` exposes no scroll-offset API on macOS 14, so the
/// transcript drops this invisible probe into its content and listens to the
/// clip view's bounds notifications. Nothing is rendered or hit-tested.
struct PrismTranscriptScrollObserver: NSViewRepresentable {
    /// Distance from the bottom, in points.
    let onScroll: (CGFloat) -> Void

    func makeNSView(context: Context) -> NSView {
        let view = PrismTranscriptScrollProbeView()
        view.onScroll = onScroll
        return view
    }

    func updateNSView(_ nsView: NSView, context: Context) {
        guard let probe = nsView as? PrismTranscriptScrollProbeView else { return }
        probe.onScroll = onScroll
        // The probe can be installed before its NSScrollView exists; retry the
        // attachment on every update so the observer is never silently missing.
        probe.refresh()
    }
}

private final class PrismTranscriptScrollProbeView: NSView {
    var onScroll: ((CGFloat) -> Void)?
    private weak var observedClipView: NSClipView?
    private var boundsObserver: NSObjectProtocol?

    /// A probe must never eat a click or a drag meant for the transcript.
    override func hitTest(_ point: NSPoint) -> NSView? { nil }

    func refresh() {
        attach()
    }

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        attach()
    }

    override func viewDidMoveToSuperview() {
        super.viewDidMoveToSuperview()
        attach()
    }

    private func attach() {
        guard let scrollView = enclosingScrollView,
              scrollView.documentView != nil else { return }
        let clipView = scrollView.contentView
        guard clipView !== observedClipView else {
            report()
            return
        }
        detach()
        clipView.postsBoundsChangedNotifications = true
        observedClipView = clipView
        boundsObserver = NotificationCenter.default.addObserver(
            forName: NSView.boundsDidChangeNotification,
            object: clipView,
            queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated {
                self?.report()
            }
        }
        report()
    }

    private func detach() {
        if let boundsObserver {
            NotificationCenter.default.removeObserver(boundsObserver)
        }
        boundsObserver = nil
        observedClipView = nil
    }

    private func report() {
        guard let scrollView = enclosingScrollView,
              let documentView = scrollView.documentView else { return }
        let distance = PrismTranscriptScrollMetrics.distanceFromBottom(
            documentHeight: documentView.frame.height,
            visibleRect: scrollView.contentView.documentVisibleRect,
            isFlipped: documentView.isFlipped
        )
        onScroll?(distance)
    }

    deinit {
        if let boundsObserver {
            NotificationCenter.default.removeObserver(boundsObserver)
        }
    }
}
