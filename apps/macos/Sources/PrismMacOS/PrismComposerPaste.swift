import AppKit
import Foundation

/// Pasting a bitmap into the composer.
///
/// SwiftUI's `onPasteCommand` never fires for the composer's `TextEditor`: the
/// field editor inside it consumes ⌘V first, so the handler that turned a pasted
/// image into an attachment was dead code and nothing appeared in the chip row.
/// The paste therefore moves to an application-level key monitor that claims ⌘V
/// only when the pasteboard really holds an image; text paste stays untouched.
enum PrismComposerPasteOutcome: Equatable {
    case attached(URL)
    case alreadyAttached(URL)
    case noImage
    case composerUnavailable
    case failed(String)
}

@MainActor
final class PrismComposerPasteRouter {
    static let shared = PrismComposerPasteRouter()

    /// The composer's draft box, registered by the window that owns it.
    weak var store: PrismComposerDraftStore?
    /// The app model, used for the open chat and for overlay state.
    weak var model: PrismAppModel?

    init() {}

    func register(store: PrismComposerDraftStore) {
        self.store = store
    }

    func register(model: PrismAppModel) {
        self.model = model
    }

    var isComposerAvailable: Bool {
        guard let model else { return false }
        return model.destination == .workspace && model.activeOverlay == nil
    }

    /// Physical key code of the Latin `V` key (`kVK_ANSI_V`). The character
    /// produced by a key depends on the active input source: on a Russian
    /// ЙЦУКЕН layout the same key yields «м», so comparing
    /// `charactersIgnoringModifiers` to "v" silently disabled image paste.
    static let pasteKeyCode: UInt16 = 9

    /// ⌘V is ours only while the chat composer is on screen and the pasteboard
    /// carries a bitmap. Everything else keeps the standard paste behaviour.
    func shouldIntercept(_ event: NSEvent, pasteboard: NSPasteboard = .general) -> Bool {
        let flags = event.modifierFlags.intersection(.deviceIndependentFlagsMask)
        guard flags == .command else { return false }
        // The hardware key, not the layout-dependent character.
        guard event.keyCode == Self.pasteKeyCode else { return false }
        guard isComposerAvailable else { return false }
        return PrismPasteboardImage.hasImage(pasteboard) || PrismPasteboardImage.pngData(from: pasteboard) != nil
    }

    /// Reads the clipboard image, writes it into the paste cache and adds it to
    /// the composer's draft for the open chat.
    @discardableResult
    func attachImage(
        from pasteboard: NSPasteboard = .general,
        directory: URL? = nil,
        now: Date = Date()
    ) -> PrismComposerPasteOutcome {
        guard isComposerAvailable, let model else { return .composerUnavailable }
        guard let store else { return .composerUnavailable }
        guard let data = PrismPasteboardImage.pngData(from: pasteboard) else { return .noImage }
        do {
            let url = try PrismPasteboardImage.write(
                data,
                in: directory,
                now: now,
                suffix: "-\(UUID().uuidString.prefix(4))"
            )
            let added = store.add(fileURLs: [url], to: model.selectedSessionID)
            PrismGatewayRuntime.shared.appendCoreLog(
                "paste: image \(data.count) bytes cached at \(url.lastPathComponent), added \(added)"
            )
            return added > 0 ? .attached(url) : .alreadyAttached(url)
        } catch {
            let message = String(describing: error)
            PrismGatewayRuntime.shared.appendCoreLog("paste: image could not be saved: \(message)")
            return .failed(message)
        }
    }
}

/// Installs one local key monitor for the whole app.
@MainActor
enum PrismComposerPasteMonitor {
    private static var monitor: Any?

    static func install(router: PrismComposerPasteRouter = .shared) {
        guard monitor == nil, !PrismProcessEnvironment.isRunningTests else { return }
        monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
            MainActor.assumeIsolated {
                guard router.shouldIntercept(event) else { return event }
                _ = router.attachImage()
                // Swallow the event so the field editor does not also paste text.
                return nil
            }
        }
    }

    static func uninstall() {
        if let monitor {
            NSEvent.removeMonitor(monitor)
        }
        monitor = nil
    }
}
