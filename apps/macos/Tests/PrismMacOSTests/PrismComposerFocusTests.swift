import AppKit
import SwiftUI
import XCTest
@testable import PrismMacOS

/// Focus contract for the message composer (0.1.6.15).
///
/// The sidebar search field is the window's first text field, so AppKit can
/// leave the caret there after the chat list is rebuilt. These tests pin the
/// four user-facing paths: a new chat, launch, returning to the window, and a
/// manual click into search (which must never be overridden).
@MainActor
final class PrismComposerFocusTests: XCTestCase {
    private struct Fixture {
        let window: NSWindow
        let container: NSView
        let composer: NSTextView
        let searchField: NSTextField
    }

    private func makeFixture() -> Fixture {
        let container = NSView(frame: NSRect(x: 0, y: 0, width: 640, height: 420))
        let window = NSWindow(
            contentRect: container.frame,
            styleMask: [.titled],
            backing: .buffered,
            defer: false
        )
        window.isReleasedWhenClosed = false
        window.contentView = container

        let composer = NSTextView(frame: NSRect(x: 16, y: 16, width: 480, height: 90))
        composer.isEditable = true
        composer.isSelectable = true
        container.addSubview(composer)

        let searchField = NSTextField(frame: NSRect(x: 16, y: 380, width: 240, height: 24))
        searchField.isEditable = true
        searchField.stringValue = ""
        container.addSubview(searchField)

        window.makeKeyAndOrderFront(nil)
        window.makeFirstResponder(nil)
        return Fixture(
            window: window,
            container: container,
            composer: composer,
            searchField: searchField
        )
    }

    /// A fresh instance per test: the app uses `shared`, the tests must not
    /// inherit the previous test's deliberate-field state.
    private func makeCenter() -> PrismComposerFocusCenter {
        let center = PrismComposerFocusCenter()
        center.focusHoldDuration = 0.6
        center.focusRetryInterval = 0.02
        return center
    }

    private func searchFieldEditor(in window: NSWindow) -> NSTextView? {
        window.firstResponder as? NSTextView
    }

    // MARK: - New chat

    func testNewChatMovesFocusFromTheSearchFieldToTheComposer() throws {
        let fixture = makeFixture()
        defer { fixture.window.orderOut(nil) }
        let center = makeCenter()
        center.registerComposer(fixture.composer)

        // The bug: after copying a message and creating a chat, the rebuilt
        // sidebar leaves the search field editor as first responder.
        XCTAssertTrue(fixture.window.makeFirstResponder(fixture.searchField))
        let editor = try XCTUnwrap(searchFieldEditor(in: fixture.window))
        XCTAssertFalse(editor === fixture.composer)

        XCTAssertTrue(center.requestComposerFocus(reason: .newChat, in: fixture.window))
        XCTAssertTrue(fixture.window.firstResponder === fixture.composer)
    }

    func testNewChatKeepsTheComposerFocusedWhenSwiftUIMovesFocusLater() async throws {
        let fixture = makeFixture()
        defer { fixture.window.orderOut(nil) }
        let center = makeCenter()
        center.registerComposer(fixture.composer)

        XCTAssertTrue(center.requestComposerFocus(reason: .newChat, in: fixture.window))
        XCTAssertTrue(fixture.window.firstResponder === fixture.composer)

        // Simulate the late layout pass that is responsible for the bug: no
        // user event, only SwiftUI handing the field editor to search.
        XCTAssertTrue(fixture.window.makeFirstResponder(fixture.searchField))
        try await Task.sleep(nanoseconds: 250_000_000)

        XCTAssertTrue(
            fixture.window.firstResponder === fixture.composer,
            "the composer must win the post-layout focus race"
        )
    }

    // MARK: - Launch

    func testLaunchPutsFocusInTheComposer() throws {
        let fixture = makeFixture()
        defer { fixture.window.orderOut(nil) }
        let center = makeCenter()
        center.registerComposer(fixture.composer)

        // AppKit's default first responder for a fresh window can be the first
        // key view (the search field) once SwiftUI has built the sidebar.
        XCTAssertTrue(fixture.window.makeFirstResponder(fixture.searchField))
        let editor = try XCTUnwrap(searchFieldEditor(in: fixture.window))
        XCTAssertFalse(editor === fixture.composer)

        center.windowDidAppear(fixture.window)

        XCTAssertTrue(fixture.window.firstResponder === fixture.composer)
    }

    // MARK: - Returning to the window

    func testReturningToTheWindowFocusesTheComposer() {
        let fixture = makeFixture()
        defer { fixture.window.orderOut(nil) }
        let center = makeCenter()
        center.registerComposer(fixture.composer)

        center.windowDidBecomeKey(fixture.window)

        XCTAssertTrue(fixture.window.firstResponder === fixture.composer)
    }

    // MARK: - A manual click into search wins

    func testManualClickInSearchIsNotOverriddenWhenTheWindowReturns() throws {
        let fixture = makeFixture()
        defer { fixture.window.orderOut(nil) }
        let center = makeCenter()
        center.registerComposer(fixture.composer)

        XCTAssertTrue(fixture.window.makeFirstResponder(fixture.searchField))
        let editor = try XCTUnwrap(searchFieldEditor(in: fixture.window))

        // A click is what proves the user chose the field; the settle pass reads
        // the first responder that the click produced.
        center.notePointerDown(in: fixture.window)
        center.recordFirstResponder(in: fixture.window)
        XCTAssertEqual(center.deliberateField, .other)

        center.windowDidBecomeKey(fixture.window)

        XCTAssertTrue(
            fixture.window.firstResponder === editor,
            "the app must not pull the caret out of a field the user clicked"
        )
        XCTAssertFalse(fixture.window.firstResponder === fixture.composer)
    }

    func testManualClickInSearchSurvivesTheFocusHoldWindow() async throws {
        let fixture = makeFixture()
        defer { fixture.window.orderOut(nil) }
        let center = makeCenter()
        center.registerComposer(fixture.composer)

        center.windowDidBecomeKey(fixture.window)
        XCTAssertTrue(fixture.window.firstResponder === fixture.composer)

        // The user clicks search while the composer's hold window is still open.
        XCTAssertTrue(fixture.window.makeFirstResponder(fixture.searchField))
        let editor = try XCTUnwrap(searchFieldEditor(in: fixture.window))
        center.notePointerDown(in: fixture.window)
        center.recordFirstResponder(in: fixture.window)

        try await Task.sleep(nanoseconds: 250_000_000)

        XCTAssertTrue(fixture.window.firstResponder === editor)
    }

    // MARK: - Copying a message is not a field choice

    func testSelectingAndCopyingTranscriptTextDoesNotCountAsChoosingAField() {
        let fixture = makeFixture()
        defer { fixture.window.orderOut(nil) }
        let center = makeCenter()
        center.registerComposer(fixture.composer)

        let transcript = NSTextView(frame: NSRect(x: 16, y: 140, width: 480, height: 200))
        transcript.isEditable = false
        transcript.isSelectable = true
        transcript.string = "a message the user copies"
        fixture.container.addSubview(transcript)
        XCTAssertTrue(fixture.window.makeFirstResponder(transcript))

        center.notePointerDown(in: fixture.window)
        center.recordFirstResponder(in: fixture.window)

        XCTAssertNotEqual(
            center.deliberateField,
            .other,
            "selecting text to copy is not the same as choosing an input field"
        )
        XCTAssertTrue(center.requestComposerFocus(reason: .newChat, in: fixture.window))
        XCTAssertTrue(fixture.window.firstResponder === fixture.composer)
    }

    // MARK: - Policy

    func testAmbientFocusRequestsRespectADeliberateFieldChoice() {
        let composer = NSTextView()
        composer.isEditable = true
        let search = NSTextField()
        search.isEditable = true

        XCTAssertFalse(PrismComposerFocusCenter.shouldMoveFocus(
            reason: .windowActivation,
            currentResponder: search,
            composer: composer,
            deliberateField: .other
        ))
        XCTAssertFalse(PrismComposerFocusCenter.shouldMoveFocus(
            reason: .launch,
            currentResponder: search,
            composer: composer,
            deliberateField: .other
        ))
        XCTAssertTrue(PrismComposerFocusCenter.shouldMoveFocus(
            reason: .newChat,
            currentResponder: search,
            composer: composer,
            deliberateField: .other
        ))
        XCTAssertTrue(PrismComposerFocusCenter.shouldMoveFocus(
            reason: .windowActivation,
            currentResponder: search,
            composer: composer,
            deliberateField: nil
        ))
        XCTAssertTrue(PrismComposerFocusCenter.shouldMoveFocus(
            reason: .newChat,
            currentResponder: search,
            composer: composer,
            deliberateField: nil
        ))
        XCTAssertTrue(PrismComposerFocusCenter.shouldMoveFocus(
            reason: .windowActivation,
            currentResponder: composer,
            composer: composer,
            deliberateField: .other
        ))
    }

    func testClickingTheNewChatButtonClearsAStaleSearchChoice() {
        let fixture = makeFixture()
        defer { fixture.window.orderOut(nil) }
        let center = makeCenter()
        center.registerComposer(fixture.composer)

        XCTAssertTrue(fixture.window.makeFirstResponder(fixture.searchField))

        // A click inside the search field is a deliberate choice.
        let insideSearch = NSPoint(x: 100, y: 390)
        center.notePointerDown(in: fixture.window, at: insideSearch)
        center.recordFirstResponder(in: fixture.window, at: insideSearch)
        XCTAssertEqual(center.deliberateField, .other)

        // SwiftUI buttons do not always resign the text field. A click outside
        // search means the user moved on, so a new chat may focus the composer.
        let outsideSearch = NSPoint(x: 520, y: 200)
        center.notePointerDown(in: fixture.window, at: outsideSearch)
        center.recordFirstResponder(in: fixture.window, at: outsideSearch)
        XCTAssertNil(center.deliberateField)

        XCTAssertTrue(center.requestComposerFocus(reason: .newChat, in: fixture.window))
        XCTAssertTrue(fixture.window.firstResponder === fixture.composer)
    }

    func testSelectableTranscriptTextIsNotAnInputField() {
        let transcript = NSTextView()
        transcript.isEditable = false
        transcript.isSelectable = true
        XCTAssertFalse(PrismComposerFocusCenter.isEditableTextInput(transcript))

        let editor = NSTextView()
        editor.isEditable = true
        XCTAssertTrue(PrismComposerFocusCenter.isEditableTextInput(editor))
    }

    // MARK: - Real representable wiring

    func testRealComposerViewRegistersItsTextViewForFocus() throws {
        PrismComposerFocusCenter.shared.resetStateForTesting()
        var draft = ""
        let binding = Binding(get: { draft }, set: { draft = $0 })
        let root = VStack(spacing: 8) {
            TextField("Search", text: Binding(get: { "" }, set: { _ in }))
                .textFieldStyle(.plain)
            PrismComposerTextView(
                text: binding,
                accessibilityIdentifier: "prism-message-input"
            )
            .frame(width: 420, height: 80)
        }
        .frame(width: 520, height: 200)

        let hosting = NSHostingView(rootView: root)
        hosting.frame = NSRect(x: 0, y: 0, width: 520, height: 200)
        let window = NSWindow(
            contentRect: hosting.frame,
            styleMask: [.titled],
            backing: .buffered,
            defer: false
        )
        window.isReleasedWhenClosed = false
        window.contentView = hosting
        window.makeKeyAndOrderFront(nil)
        hosting.layoutSubtreeIfNeeded()
        defer {
            PrismComposerFocusCenter.shared.resetStateForTesting()
            window.orderOut(nil)
        }

        let composer = try XCTUnwrap(Self.firstComposer(in: hosting))
        XCTAssertTrue(
            PrismComposerFocusCenter.shared.composer(in: window) === composer,
            "the representable must register its text view when it joins the window"
        )

        XCTAssertTrue(
            PrismComposerFocusCenter.shared.requestComposerFocus(reason: .newChat, in: window)
        )
        XCTAssertTrue(window.firstResponder === composer)
    }

    private static func firstComposer(in view: NSView) -> PrismComposerNSTextView? {
        if let composer = view as? PrismComposerNSTextView { return composer }
        for subview in view.subviews {
            if let found = firstComposer(in: subview) { return found }
        }
        return nil
    }

    func testOverlaySuppressionKeepsTheComposerFromCollectingHiddenKeystrokes() throws {
        let fixture = makeFixture()
        defer { fixture.window.orderOut(nil) }
        let center = makeCenter()
        center.registerComposer(fixture.composer)
        center.setAmbientFocusSuppressed(true)

        XCTAssertTrue(fixture.window.makeFirstResponder(fixture.searchField))
        let editor = try XCTUnwrap(searchFieldEditor(in: fixture.window))

        XCTAssertFalse(center.requestComposerFocus(reason: .newChat, in: fixture.window))
        XCTAssertTrue(fixture.window.firstResponder === editor)

        center.setAmbientFocusSuppressed(false)
        XCTAssertTrue(center.requestComposerFocus(reason: .windowActivation, in: fixture.window))
        XCTAssertTrue(fixture.window.firstResponder === fixture.composer)
    }
}
