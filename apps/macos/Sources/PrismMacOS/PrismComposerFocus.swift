import AppKit
import SwiftUI

/// The field the user deliberately put the caret into.
enum PrismComposerFocusField: Equatable {
    case composer
    case other
}

/// Keeps keyboard focus in the message composer.
///
/// The sidebar search field is one of the first text fields SwiftUI installs in
/// the window, so whenever the chat list is rebuilt (a new chat, the first frame
/// after launch, a window that becomes key again) AppKit can leave the search
/// field editor as the first responder. Typing then goes to the search box
/// instead of the message.
///
/// The center owns three pieces of state:
/// - the composer registered for every window,
/// - the last field the *user* chose (a click or a keystroke is the only proof:
///   a field that receives focus because SwiftUI re-rendered is not a choice),
/// - a short verification window that re-asserts the composer if SwiftUI moves
///   focus after the request and stops immediately when the user interacts.
@MainActor
final class PrismComposerFocusCenter {
    static let shared = PrismComposerFocusCenter()

    /// Internal so tests can build an isolated center; the app uses `shared`.
    init() {}

    enum Reason: String, Equatable {
        /// ⌘N / the New Chat button: the user is about to type a message.
        case newChat
        /// The first frame of the app.
        case launch
        /// The window became key again (Dock, ⌘Tab, the global hot key).
        case windowActivation
    }

    private struct WeakComposer {
        weak var view: NSTextView?
    }

    /// How long focus is re-asserted after a request. SwiftUI can move the field
    /// editor on a later layout pass, so one `makeFirstResponder` is not enough.
    /// The window is short, and any click or keystroke cancels it, so a slow app
    /// can never fight the user.
    var focusHoldDuration: TimeInterval = 1.0
    var focusRetryInterval: TimeInterval = 0.04

    /// The last field the user chose. `nil` means there is no evidence of a
    /// deliberate choice yet, so the composer may take focus.
    private(set) var deliberateField: PrismComposerFocusField?

    /// Bumped on every pointer-down and keystroke. A focus request captures it
    /// and abandons its retries as soon as the user does anything.
    private var interactionRevision = 0

    private var composers: [ObjectIdentifier: WeakComposer] = [:]
    private var focusTask: Task<Void, Never>?
    private var observers: [NSObjectProtocol] = []
    private var eventMonitor: Any?
    private var launchedWindows: Set<ObjectIdentifier> = []
    private var isInstalled = false

    /// Settings and the onboarding tour occupy the window; moving the caret to
    /// the composer behind them would swallow typing into an invisible field.
    private var isAmbientFocusSuppressed = false

    // MARK: - Registration

    /// Called by the composer's text view when it joins a window.
    func registerComposer(_ textView: NSTextView) {
        guard let window = textView.window else { return }
        pruneComposers()
        composers[ObjectIdentifier(window)] = WeakComposer(view: textView)
    }

    func unregisterComposer(_ textView: NSTextView) {
        composers = composers.filter { $0.value.view !== nil && $0.value.view !== textView }
    }

    func composer(in window: NSWindow) -> NSTextView? {
        pruneComposers()
        guard let view = composers[ObjectIdentifier(window)]?.view,
              view.window === window else { return nil }
        return view
    }

    private func forgetComposer(in window: NSWindow) {
        composers.removeValue(forKey: ObjectIdentifier(window))
    }

    private func pruneComposers() {
        composers = composers.filter { $0.value.view?.window != nil }
    }

    // MARK: - User intent

    /// The composer became first responder. Whether by click or by our own
    /// request, the composer is where the user's next keystroke should land, so
    /// a previous "other field" choice no longer applies.
    func noteComposerFocused() {
        deliberateField = .composer
    }

    /// A click is the only reliable proof that the user picked a field: AppKit
    /// also moves focus when SwiftUI rebuilds the hierarchy, and that must not
    /// be mistaken for intent.
    ///
    /// `locationInWindow` lets the settle pass check that the click really
    /// landed in the field that owns the caret; clicking a button can leave a
    /// text field as first responder without the user touching it.
    func notePointerDown(in window: NSWindow?, at locationInWindow: NSPoint? = nil) {
        cancelPendingFocus()
        interactionRevision &+= 1
        guard let window else { return }
        let revision = interactionRevision
        DispatchQueue.main.async { [weak self, weak window] in
            guard let self, let window, self.interactionRevision == revision else { return }
            _ = self.recordFirstResponder(in: window, at: locationInWindow)
        }
    }

    /// Keyboard focus changes (Tab, ⌘F) are user intent too.
    func noteKeyboardIntent(in window: NSWindow?) {
        cancelPendingFocus()
        interactionRevision &+= 1
        guard let window else { return }
        let revision = interactionRevision
        DispatchQueue.main.async { [weak self, weak window] in
            guard let self, let window, self.interactionRevision == revision else { return }
            _ = self.recordFirstResponder(in: window)
        }
    }

    func noteUserEvent(_ event: NSEvent) {
        switch event.type {
        case .leftMouseDown, .rightMouseDown:
            notePointerDown(in: event.window, at: event.locationInWindow)
        case .keyDown:
            noteKeyboardIntent(in: event.window)
        default:
            break
        }
    }

    /// The app opened a field because the user asked for it (⌘F, an editor).
    /// This is a deliberate destination even though the focus itself is set in
    /// code, so returning to the window must not pull the caret away.
    func noteFieldOpenedByUser() {
        cancelPendingFocus()
        deliberateField = .other
    }

    /// Reads the window's first responder after a user event and remembers
    /// whether the caret landed in the composer or in another editable field.
    ///
    /// Selectable but non-editable text (a message the user is selecting to
    /// copy) is not an input field: copying a message must not count as
    /// "the user chose another field".
    @discardableResult
    func recordFirstResponder(in window: NSWindow, at locationInWindow: NSPoint? = nil) -> PrismComposerFocusField? {
        guard let responder = window.firstResponder else { return nil }
        if responder === composer(in: window) {
            deliberateField = .composer
            return .composer
        }
        guard Self.isEditableTextInput(responder) else {
            // No editable field holds the caret, so there is no field choice to
            // protect any more.
            deliberateField = nil
            return nil
        }
        if let locationInWindow,
           !Self.responder(responder, contains: locationInWindow, in: window) {
            // The click landed outside the field that still owns the caret
            // (a button click does not always resign a text field). The user
            // moved on, so the field is not a deliberate destination.
            deliberateField = nil
            return nil
        }
        deliberateField = .other
        return .other
    }

    private static func responder(
        _ responder: NSResponder,
        contains locationInWindow: NSPoint,
        in window: NSWindow
    ) -> Bool {
        guard let view = responder as? NSView, view.window === window else { return false }
        let point = view.convert(locationInWindow, from: nil)
        return view.bounds.contains(point)
    }

    static func isEditableTextInput(_ responder: NSResponder) -> Bool {
        if let textView = responder as? NSTextView { return textView.isEditable }
        if let textField = responder as? NSTextField { return textField.isEditable }
        return false
    }

    // MARK: - Policy

    /// Whether a focus request may move the caret in `currentResponder`.
    ///
    /// Ambient requests (launch, the window becoming key again) never override
    /// a field the user deliberately clicked into, so the app cannot interrupt
    /// someone who is typing in search. A new chat is an explicit request to
    /// start typing a message, so it takes the composer; a composer that
    /// already holds focus never blocks anything.
    static func shouldMoveFocus(
        reason: Reason,
        currentResponder: NSResponder?,
        composer: NSTextView,
        deliberateField: PrismComposerFocusField?
    ) -> Bool {
        if let currentResponder, currentResponder === composer { return true }
        return !blocksFocus(
            reason: reason,
            currentResponder: currentResponder,
            deliberateField: deliberateField
        )
    }

    /// A deliberate choice of another editable field wins over an ambient
    /// request. Shared with the "composer not built yet" path, where there is
    /// no composer to compare identities with.
    private static func blocksFocus(
        reason: Reason,
        currentResponder: NSResponder?,
        deliberateField: PrismComposerFocusField?
    ) -> Bool {
        guard reason != .newChat,
              let currentResponder,
              isEditableTextInput(currentResponder) else { return false }
        return deliberateField == .other
    }

    // MARK: - Requests

    /// Puts the caret in the composer and keeps it there for
    /// `focusHoldDuration`, unless the user interacts first.
    ///
    /// - Returns: `true` when the composer is the first responder right away.
    @discardableResult
    func requestComposerFocus(reason: Reason, in explicitWindow: NSWindow? = nil) -> Bool {
        guard !isAmbientFocusSuppressed else {
            cancelPendingFocus()
            return false
        }
        guard let window = explicitWindow ?? Self.activeWindow() else { return false }
        guard window.attachedSheet == nil else { return false }

        let revision = interactionRevision
        guard let composer = composer(in: window) else {
            guard !Self.blocksFocus(
                reason: reason,
                currentResponder: window.firstResponder,
                deliberateField: deliberateField
            ) else {
                cancelPendingFocus()
                return false
            }
            // The view tree may still be building (first frame, a new chat that
            // re-creates rows): keep trying for the hold window.
            startFocusLoop(reason: reason, window: window, revision: revision)
            return false
        }
        guard Self.shouldMoveFocus(
            reason: reason,
            currentResponder: window.firstResponder,
            composer: composer,
            deliberateField: deliberateField
        ) else {
            cancelPendingFocus()
            return false
        }

        _ = window.makeFirstResponder(composer)
        let focused = window.firstResponder === composer
        startFocusLoop(reason: reason, window: window, revision: revision)
        return focused
    }

    /// The SwiftUI hierarchy appeared in `window`; this is the launch path.
    func windowDidAppear(_ window: NSWindow?) {
        guard let window else { return }
        let identifier = ObjectIdentifier(window)
        guard launchedWindows.insert(identifier).inserted else { return }
        requestComposerFocus(reason: .launch, in: window)
    }

    /// The window became key again (Dock, ⌘Tab, the global hot key).
    func windowDidBecomeKey(_ window: NSWindow?) {
        guard let window, window.isVisible else { return }
        requestComposerFocus(reason: .windowActivation, in: window)
    }

    func cancelPendingFocus() {
        focusTask?.cancel()
        focusTask = nil
    }

    /// Settings and the onboarding tour are full-window overlays: the composer
    /// must not collect keystrokes behind them.
    func setAmbientFocusSuppressed(_ suppressed: Bool) {
        isAmbientFocusSuppressed = suppressed
        if suppressed {
            cancelPendingFocus()
        }
    }

    private func startFocusLoop(reason: Reason, window: NSWindow, revision: Int) {
        cancelPendingFocus()
        let deadline = Date().addingTimeInterval(focusHoldDuration)
        let interval = focusRetryInterval
        focusTask = Task { @MainActor [weak self, weak window] in
            while !Task.isCancelled {
                guard let self, let window else { return }
                // Any click or keystroke since the request belongs to the user.
                guard self.interactionRevision == revision else { return }
                if let composer = self.composer(in: window),
                   window.firstResponder !== composer,
                   Self.shouldMoveFocus(
                       reason: reason,
                       currentResponder: window.firstResponder,
                       composer: composer,
                       deliberateField: self.deliberateField
                   ) {
                    _ = window.makeFirstResponder(composer)
                }
                guard Date() < deadline else { return }
                try? await Task.sleep(nanoseconds: UInt64(interval * 1_000_000_000))
            }
        }
    }

    private static func activeWindow() -> NSWindow? {
        // `NSApp` is nil until `NSApplication.shared` is first touched; tests
        // and model-only callers must not crash here. Only a key or main window
        // is targeted: guessing from `windows` could steal focus in a panel.
        let application = NSApplication.shared
        if let key = application.keyWindow, key.isVisible { return key }
        if let main = application.mainWindow, main.isVisible { return main }
        return nil
    }

    // MARK: - Installation

    /// Observes window activation and user input. Called once from the app
    /// delegate; unit tests drive the methods above directly.
    func install() {
        guard !isInstalled else { return }
        isInstalled = true
        let center = NotificationCenter.default

        observers.append(center.addObserver(
            forName: NSWindow.didBecomeKeyNotification,
            object: nil,
            queue: .main
        ) { [weak self] note in
            MainActor.assumeIsolated {
                self?.windowDidBecomeKey(note.object as? NSWindow)
            }
        })

        observers.append(center.addObserver(
            forName: NSApplication.didBecomeActiveNotification,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated {
                self?.windowDidBecomeKey(NSApplication.shared.keyWindow)
            }
        })

        observers.append(center.addObserver(
            forName: NSWindow.willCloseNotification,
            object: nil,
            queue: .main
        ) { [weak self] note in
            MainActor.assumeIsolated {
                guard let window = note.object as? NSWindow else { return }
                self?.launchedWindows.remove(ObjectIdentifier(window))
                self?.forgetComposer(in: window)
            }
        })

        eventMonitor = NSEvent.addLocalMonitorForEvents(
            matching: [.leftMouseDown, .rightMouseDown, .keyDown]
        ) { [weak self] event in
            MainActor.assumeIsolated {
                self?.noteUserEvent(event)
            }
            return event
        }
    }

    // MARK: - Test support

    /// Clears all state between tests. Not used by the app.
    func resetStateForTesting() {
        cancelPendingFocus()
        deliberateField = nil
        interactionRevision = 0
        composers.removeAll()
        launchedWindows.removeAll()
        isAmbientFocusSuppressed = false
    }
}

/// Reports the AppKit window the SwiftUI hierarchy is installed in, so launch
/// focus does not depend on `NSApp.keyWindow` being set yet.
struct PrismWindowAccessor: NSViewRepresentable {
    let onWindowChange: (NSWindow?) -> Void

    func makeNSView(context: Context) -> NSView {
        let view = PrismWindowProbeView()
        view.onWindowChange = onWindowChange
        return view
    }

    func updateNSView(_ nsView: NSView, context: Context) {
        (nsView as? PrismWindowProbeView)?.onWindowChange = onWindowChange
    }
}

private final class PrismWindowProbeView: NSView {
    var onWindowChange: ((NSWindow?) -> Void)?

    /// A background probe must never eat clicks or drags meant for the window.
    override func hitTest(_ point: NSPoint) -> NSView? { nil }

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        onWindowChange?(window)
    }
}
