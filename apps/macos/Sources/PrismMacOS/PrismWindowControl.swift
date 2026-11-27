import AppKit
import Carbon.HIToolbox

/// One global shortcut: a Carbon key code plus Carbon modifier flags.
/// The label is stored too, so the settings row can show the same glyphs even
/// when the key has no printable name on a non-US layout.
struct PrismGlobalHotKeySpec: Codable, Equatable, Hashable, Sendable {
    let keyCode: UInt32
    let modifiers: UInt32
    let keyLabel: String

    var displayText: String {
        var text = ""
        if modifiers & UInt32(controlKey) != 0 { text += "⌃" }
        if modifiers & UInt32(optionKey) != 0 { text += "⌥" }
        if modifiers & UInt32(shiftKey) != 0 { text += "⇧" }
        if modifiers & UInt32(cmdKey) != 0 { text += "⌘" }
        return text + keyLabel
    }

    static let optionCommandP = PrismGlobalHotKeySpec(
        keyCode: UInt32(kVK_ANSI_P),
        modifiers: UInt32(optionKey | cmdKey),
        keyLabel: "P"
    )

    static let controlOptionCommandP = PrismGlobalHotKeySpec(
        keyCode: UInt32(kVK_ANSI_P),
        modifiers: UInt32(controlKey | optionKey | cmdKey),
        keyLabel: "P"
    )

    static let optionCommandK = PrismGlobalHotKeySpec(
        keyCode: UInt32(kVK_ANSI_K),
        modifiers: UInt32(optionKey | cmdKey),
        keyLabel: "K"
    )

    static let choices: [PrismGlobalHotKeySpec] = [
        .optionCommandP,
        .controlOptionCommandP,
        .optionCommandK
    ]

    static let `default` = PrismGlobalHotKeySpec.optionCommandP
}

enum PrismProcessEnvironment {
    /// Global hot keys must not be claimed by a test runner.
    static var isRunningTests: Bool {
        ProcessInfo.processInfo.environment["XCTestConfigurationFilePath"] != nil
            || NSClassFromString("XCTestCase") != nil
    }
}

/// Registers one system-wide shortcut that brings the Prism window forward.
///
/// Carbon is used instead of `NSEvent.addGlobalMonitorForEvents`, because a
/// global key monitor needs Accessibility permission while `RegisterEventHotKey`
/// does not and still delivers the key while another app is frontmost.
@MainActor
final class PrismGlobalHotKeyCenter: ObservableObject {
    static let shared = PrismGlobalHotKeyCenter()

    @Published private(set) var registrationError: String?
    @Published private(set) var registeredSpec: PrismGlobalHotKeySpec?

    private var hotKeyRef: EventHotKeyRef?
    private var handlerRef: EventHandlerRef?
    private var action: (@MainActor () -> Void)?

    private init() {}

    @discardableResult
    func register(_ spec: PrismGlobalHotKeySpec, action: @escaping @MainActor () -> Void) -> Bool {
        unregister()
        self.action = action
        registrationError = nil

        var eventType = EventTypeSpec(
            eventClass: OSType(kEventClassKeyboard),
            eventKind: UInt32(kEventHotKeyPressed)
        )
        let installStatus = InstallEventHandler(
            GetApplicationEventTarget(),
            prismHotKeyEventHandler,
            1,
            &eventType,
            nil,
            &handlerRef
        )
        guard installStatus == noErr else {
            registrationError = "InstallEventHandler failed (\(installStatus))"
            return false
        }

        var hotKeyID = EventHotKeyID(signature: OSType(0x5052_534D), id: 1) // 'PRSM'
        let status = RegisterEventHotKey(
            spec.keyCode,
            spec.modifiers,
            hotKeyID,
            GetApplicationEventTarget(),
            0,
            &hotKeyRef
        )
        guard status == noErr else {
            registrationError = "RegisterEventHotKey failed (\(status))"
            hotKeyID.id = 0
            if let handlerRef {
                RemoveEventHandler(handlerRef)
                self.handlerRef = nil
            }
            return false
        }

        registeredSpec = spec
        return true
    }

    func unregister() {
        if let hotKeyRef {
            UnregisterEventHotKey(hotKeyRef)
            self.hotKeyRef = nil
        }
        if let handlerRef {
            RemoveEventHandler(handlerRef)
            self.handlerRef = nil
        }
        registeredSpec = nil
        action = nil
    }

    /// Called from the Carbon handler on the main queue.
    func fire() {
        action?()
    }
}

/// C callback. It cannot touch main-actor state directly, so the action is
/// hopped to the main queue before it runs.
private func prismHotKeyEventHandler(
    _ nextHandler: EventHandlerCallRef?,
    _ event: EventRef?,
    _ userData: UnsafeMutableRawPointer?
) -> OSStatus {
    guard let event, GetEventKind(event) == UInt32(kEventHotKeyPressed) else {
        return OSStatus(eventNotHandledErr)
    }
    Task { @MainActor in
        PrismGlobalHotKeyCenter.shared.fire()
    }
    return noErr
}

/// Window geometry used by compact mode and by the global shortcut.
enum PrismWindowLayout {
    static let standardMinimumSize = CGSize(width: 980, height: 620)
    static let compactMinimumSize = CGSize(width: 760, height: 520)
    static let compactContentSize = CGSize(width: 820, height: 560)

    /// Absolute floor the scene applies at launch.
    ///
    /// It has to be the *compact* size: SwiftUI's `.windowResizability(.contentMinSize)`
    /// turns the root frame into the window minimum, so a hard-coded standard
    /// minimum here would keep the window at 980×620 and make ⇧⌘C do nothing.
    /// The per-mode floor is applied by the content view instead.
    static let launchMinimumSize = compactMinimumSize

    /// Content floor for the current mode.
    static func minimumSize(compact: Bool) -> CGSize {
        compact ? compactMinimumSize : standardMinimumSize
    }

    /// Frame the window had before compact mode shrank it. Leaving compact mode
    /// restores this instead of parking the window at the minimum size.
    @MainActor private(set) static var expandedFrame: NSRect?

    @MainActor
    static func applyCompact(_ compact: Bool, to window: NSWindow? = nil) {
        guard let target = window ?? activeWindow() else { return }
        let minimum = minimumSize(compact: compact)
        // AppKit derives the content floor from `minSize`, so lowering `minSize`
        // first is what actually lets the resize below succeed; SwiftUI's
        // `.contentMinSize` rule then re-applies the same value on the next pass.
        target.minSize = minimum
        if compact {
            // Remember the real frame once: a second pass while compact must
            // not overwrite it with the already shrunken size.
            if expandedFrame == nil, target.frame.width > compactContentSize.width
                || target.frame.height > compactContentSize.height {
                expandedFrame = target.frame
            }
            let current = target.contentLayoutRect.size
            if current.width > compactContentSize.width || current.height > compactContentSize.height {
                target.setContentSize(compactContentSize)
                target.center()
            }
        } else {
            if let remembered = expandedFrame {
                let restored = restoredFrame(
                    remembered: remembered,
                    screen: target.screen ?? NSScreen.main,
                    minimum: standardMinimumSize
                )
                target.setFrame(restored, display: true)
            } else {
                // Nothing was remembered (compact mode was restored from
                // preferences): only lift the window off the compact floor.
                let current = target.contentLayoutRect.size
                if current.width < standardMinimumSize.width || current.height < standardMinimumSize.height {
                    target.setContentSize(standardMinimumSize)
                }
            }
            expandedFrame = nil
        }
    }

    /// Chooses the frame to return to. A remembered frame that no longer fits
    /// any screen (display unplugged, resolution changed) falls back to the
    /// standard size centred on the current screen.
    static func restoredFrame(remembered: NSRect?, screen: NSScreen?, minimum: CGSize) -> NSRect {
        let floor = NSRect(origin: .zero, size: minimum)
        guard var frame = remembered else {
            return expandedFallback(screen: screen, minimum: minimum)
        }
        frame.size.width = max(frame.size.width, floor.size.width)
        frame.size.height = max(frame.size.height, floor.size.height)
        if let visible = screen?.visibleFrame {
            frame.size.width = min(frame.size.width, visible.width)
            frame.size.height = min(frame.size.height, visible.height)
            // Keep the title bar reachable after a display change.
            frame.origin.x = min(max(frame.origin.x, visible.minX), visible.maxX - frame.size.width)
            frame.origin.y = min(max(frame.origin.y, visible.minY), visible.maxY - frame.size.height)
        }
        return frame
    }

    static func expandedFallback(screen: NSScreen?, minimum: CGSize) -> NSRect {
        guard let visible = screen?.visibleFrame else {
            return NSRect(origin: .zero, size: minimum)
        }
        let width = max(minimum.width, visible.width * 0.72)
        let height = max(minimum.height, visible.height * 0.72)
        return NSRect(
            x: visible.midX - width / 2,
            y: visible.midY - height / 2,
            width: width,
            height: height
        )
    }

    /// Test seam: forget a remembered frame between test cases.
    @MainActor
    static func resetRememberedFrame() {
        expandedFrame = nil
    }

    @MainActor
    static func activeWindow() -> NSWindow? {
        NSApp.keyWindow ?? NSApp.mainWindow ?? NSApp.windows.first { $0.canBecomeMain }
    }

    /// Used by the global hot key: unhide, unminimise, focus, then order front.
    @MainActor
    static func bringApplicationToFront() {
        NSApp.unhide(nil)
        NSApp.activate(ignoringOtherApps: true)
        guard let window = activeWindow() else { return }
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.makeKeyAndOrderFront(nil)
    }
}
