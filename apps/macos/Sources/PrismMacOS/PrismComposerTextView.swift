import AppKit
import SwiftUI

/// NSTextView used by the composer.
///
/// SwiftUI's `TextEditor` is backed by a private `NSTextView` that sits above
/// the window's SwiftUI `.onDrop` layer. A file dragged exactly onto the text
/// was therefore answered by AppKit itself — it offered a text insertion and
/// dropped the file on the floor instead of attaching it. Owning the text view
/// makes the whole input, not just its padding, a real file drop target.
final class PrismComposerNSTextView: NSTextView {
    var onFilesDropped: (([URL]) -> Void)?
    var onDragTargeted: ((Bool) -> Void)?

    /// Whether the drag carries file URLs rather than text.
    static func dragCarriesFile(_ pasteboard: NSPasteboard) -> Bool {
        pasteboard.canReadObject(
            forClasses: [NSURL.self],
            options: [.urlReadingFileURLsOnly: true]
        )
    }

    /// File URLs from a drag, in pasteboard order.
    static func fileURLs(in pasteboard: NSPasteboard) -> [URL] {
        (pasteboard.readObjects(
            forClasses: [NSURL.self],
            options: [.urlReadingFileURLsOnly: true]
        ) ?? []).compactMap { $0 as? URL }
    }

    override func draggingEntered(_ sender: any NSDraggingInfo) -> NSDragOperation {
        guard Self.dragCarriesFile(sender.draggingPasteboard) else {
            return super.draggingEntered(sender)
        }
        guard onFilesDropped != nil else { return [] }
        onDragTargeted?(true)
        return .copy
    }

    override func draggingUpdated(_ sender: any NSDraggingInfo) -> NSDragOperation {
        guard Self.dragCarriesFile(sender.draggingPasteboard) else {
            return super.draggingUpdated(sender)
        }
        guard onFilesDropped != nil else { return [] }
        return .copy
    }

    override func draggingExited(_ sender: (any NSDraggingInfo)?) {
        onDragTargeted?(false)
        super.draggingExited(sender)
    }

    override func draggingEnded(_ sender: any NSDraggingInfo) {
        onDragTargeted?(false)
        super.draggingEnded(sender)
    }

    override func performDragOperation(_ sender: any NSDraggingInfo) -> Bool {
        guard Self.dragCarriesFile(sender.draggingPasteboard) else {
            return super.performDragOperation(sender)
        }
        // Never fall through to AppKit for a file drag: its fallback inserts
        // the dropped file's path into the draft.
        guard let onFilesDropped else { return false }
        onDragTargeted?(false)
        let urls = Self.fileURLs(in: sender.draggingPasteboard)
        guard !urls.isEmpty else { return false }
        onFilesDropped(urls)
        return true
    }

    /// AppKit re-registers a text view's dragged types when it joins a window.
    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        registerForDraggedTypes([.fileURL])
        if window == nil {
            PrismComposerFocusCenter.shared.unregisterComposer(self)
        } else {
            PrismComposerFocusCenter.shared.registerComposer(self)
        }
    }

    /// The composer is the destination a click in it proves the user wants;
    /// remembering it clears an earlier "search field" choice.
    override func becomeFirstResponder() -> Bool {
        let accepted = super.becomeFirstResponder()
        if accepted {
            PrismComposerFocusCenter.shared.noteComposerFocused()
        }
        return accepted
    }
}

/// The composer's input field: a binding-backed `NSTextView` that accepts files
/// dropped anywhere on the text and keeps the composer keyboard contract.
struct PrismComposerTextView: NSViewRepresentable {
    @Binding var text: String
    var fontSize: CGFloat = 13
    var textColor: NSColor = .labelColor
    var minHeight: CGFloat = 30
    var maxHeight: CGFloat = 120
    var onSubmit: () -> Void = {}
    var onCancel: () -> Void = {}
    var onFilesDropped: ([URL]) -> Void = { _ in }
    var onDragTargeted: (Bool) -> Void = { _ in }
    var onMoveUp: ((String) -> String?)? = nil
    var onMoveDown: ((String) -> String?)? = nil
    var accessibilityLabel: String? = nil
    var accessibilityIdentifier: String? = nil

    func makeCoordinator() -> Coordinator {
        Coordinator(text: $text)
    }

    func makeNSView(context: Context) -> NSScrollView {
        let textView = PrismComposerNSTextView()
        textView.delegate = context.coordinator
        textView.isRichText = false
        textView.isEditable = true
        textView.isSelectable = true
        textView.allowsUndo = true
        textView.drawsBackground = false
        textView.backgroundColor = .clear
        textView.font = .systemFont(ofSize: fontSize)
        textView.textColor = textColor
        textView.insertionPointColor = textColor
        textView.isAutomaticQuoteSubstitutionEnabled = false
        textView.isAutomaticDashSubstitutionEnabled = false
        textView.isAutomaticTextReplacementEnabled = false
        textView.isAutomaticSpellingCorrectionEnabled = false
        textView.isContinuousSpellCheckingEnabled = false
        textView.textContainer?.lineFragmentPadding = 0
        textView.textContainer?.widthTracksTextView = true
        textView.textContainerInset = .zero
        textView.isVerticallyResizable = true
        textView.isHorizontallyResizable = false
        textView.autoresizingMask = [.width]
        textView.maxSize = NSSize(
            width: CGFloat.greatestFiniteMagnitude,
            height: CGFloat.greatestFiniteMagnitude
        )
        textView.onFilesDropped = onFilesDropped
        textView.onDragTargeted = onDragTargeted
        applyAccessibility(to: textView)

        let scrollView = NSScrollView()
        scrollView.documentView = textView
        scrollView.hasVerticalScroller = true
        scrollView.hasHorizontalScroller = false
        scrollView.autohidesScrollers = true
        scrollView.scrollerStyle = .overlay
        scrollView.drawsBackground = false
        scrollView.backgroundColor = .clear
        scrollView.borderType = .noBorder
        return scrollView
    }

    func updateNSView(_ scrollView: NSScrollView, context: Context) {
        guard let textView = scrollView.documentView as? PrismComposerNSTextView else { return }
        context.coordinator.update(binding: $text)
        context.coordinator.onSubmit = onSubmit
        context.coordinator.onCancel = onCancel
        context.coordinator.onMoveUp = onMoveUp
        context.coordinator.onMoveDown = onMoveDown

        textView.onFilesDropped = onFilesDropped
        textView.onDragTargeted = onDragTargeted

        if textView.string != text, !textView.hasMarkedText() {
            context.coordinator.isApplyingModelText = true
            textView.string = text
            context.coordinator.isApplyingModelText = false
            if let layoutManager = textView.layoutManager,
               let container = textView.textContainer {
                layoutManager.ensureLayout(for: container)
            }
            textView.scrollRangeToVisible(NSRange(location: 0, length: 0))
        }

        let font = NSFont.systemFont(ofSize: fontSize)
        if textView.font != font { textView.font = font }
        if textView.textColor != textColor { textView.textColor = textColor }
        if textView.insertionPointColor != textColor { textView.insertionPointColor = textColor }
        applyAccessibility(to: textView)
    }

    func sizeThatFits(_ proposal: ProposedViewSize, nsView: NSScrollView, context: Context) -> CGSize? {
        guard let textView = nsView.documentView as? NSTextView,
              let layoutManager = textView.layoutManager,
              let container = textView.textContainer else {
            return CGSize(width: proposal.width ?? nsView.bounds.width, height: minHeight)
        }
        layoutManager.ensureLayout(for: container)
        let used = layoutManager.usedRect(for: container)
        let contentHeight = used.height + textView.textContainerInset.height * 2 + 2
        let height = min(max(contentHeight, minHeight), maxHeight)
        return CGSize(width: proposal.width ?? nsView.bounds.width, height: height)
    }

    private func applyAccessibility(to textView: NSTextView) {
        if let accessibilityLabel {
            textView.setAccessibilityLabel(accessibilityLabel)
        }
        if let accessibilityIdentifier {
            textView.setAccessibilityIdentifier(accessibilityIdentifier)
        }
    }

    @MainActor
    final class Coordinator: NSObject, NSTextViewDelegate {
        private var text: Binding<String>
        var onSubmit: () -> Void = {}
        var onCancel: () -> Void = {}
        var onMoveUp: ((String) -> String?)?
        var onMoveDown: ((String) -> String?)?
        var isApplyingModelText = false

        init(text: Binding<String>) {
            self.text = text
        }

        func update(binding: Binding<String>) {
            self.text = binding
        }

        func textDidChange(_ notification: Notification) {
            guard !isApplyingModelText,
                  let textView = notification.object as? NSTextView else { return }
            text.wrappedValue = textView.string
        }

        func textView(_ textView: NSTextView, doCommandBy commandSelector: Selector) -> Bool {
            switch commandSelector {
            case #selector(NSResponder.insertNewline(_:)):
                return handleReturn(in: textView)
            case #selector(NSResponder.insertLineBreak(_:)):
                return false
            case #selector(NSResponder.cancelOperation(_:)):
                onCancel()
                return true
            case #selector(NSResponder.moveUp(_:)):
                return handleHistory(in: textView, move: onMoveUp)
            case #selector(NSResponder.moveDown(_:)):
                return handleHistory(in: textView, move: onMoveDown)
            default:
                return false
            }
        }

        private func handleReturn(in textView: NSTextView) -> Bool {
            guard !textView.hasMarkedText() else { return false }
            let modifiers = NSApp.currentEvent?.modifierFlags
                .intersection(.deviceIndependentFlagsMask) ?? []
            if modifiers.contains(.command) {
                // ⌘↩ is reserved and must not submit.
                return true
            }
            if modifiers.isEmpty {
                onSubmit()
                return true
            }
            return false
        }

        private func handleHistory(
            in textView: NSTextView,
            move: ((String) -> String?)?
        ) -> Bool {
            let modifiers = NSApp.currentEvent?.modifierFlags
                .intersection(.deviceIndependentFlagsMask) ?? []
            let userModifiers: NSEvent.ModifierFlags = [.command, .control, .option, .shift]
            guard modifiers.intersection(userModifiers).isEmpty,
                  !textView.hasMarkedText(),
                  let replacement = move?(textView.string) else {
                return false
            }
            text.wrappedValue = replacement
            textView.string = replacement
            textView.setSelectedRange(NSRange(location: (replacement as NSString).length, length: 0))
            return true
        }
    }
}
