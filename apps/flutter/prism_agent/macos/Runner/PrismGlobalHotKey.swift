import AppKit
import Carbon.HIToolbox

/// One system-wide chord: a Carbon virtual key code plus Carbon modifiers.
///
/// Kept free of Flutter types so the settings window and this file can be
/// type-checked on their own; the runner converts the dictionaries to
/// `FlutterResult` values.
struct PrismGlobalHotKeySpec: Equatable {
  let keyCode: UInt32
  let modifiers: UInt32
  let key: String

  var dictionary: [String: Any] {
    [
      "key": key,
      "control": modifiers & UInt32(controlKey) != 0,
      "alt": modifiers & UInt32(optionKey) != 0,
      "shift": modifiers & UInt32(shiftKey) != 0,
      "meta": modifiers & UInt32(cmdKey) != 0,
    ]
  }

  /// The same glyph order the Dart side prints: ⌃⌥⇧⌘.
  var displayText: String {
    var text = ""
    if modifiers & UInt32(controlKey) != 0 { text += "⌃" }
    if modifiers & UInt32(optionKey) != 0 { text += "⌥" }
    if modifiers & UInt32(shiftKey) != 0 { text += "⇧" }
    if modifiers & UInt32(cmdKey) != 0 { text += "⌘" }
    return text + (PrismGlobalHotKeySpec.labels[key] ?? key)
  }

  init?(dictionary: [String: Any]) {
    guard let rawKey = dictionary["key"] as? String,
          let keyCode = PrismGlobalHotKeySpec.keyCodes[rawKey.uppercased()] else {
      return nil
    }
    self.key = rawKey.uppercased()
    self.keyCode = keyCode
    var modifiers: UInt32 = 0
    if dictionary["control"] as? Bool == true { modifiers |= UInt32(controlKey) }
    if dictionary["alt"] as? Bool == true { modifiers |= UInt32(optionKey) }
    if dictionary["shift"] as? Bool == true { modifiers |= UInt32(shiftKey) }
    if dictionary["meta"] as? Bool == true { modifiers |= UInt32(cmdKey) }
    guard modifiers & UInt32(cmdKey | optionKey | controlKey) != 0 else {
      return nil
    }
    self.modifiers = modifiers
  }

  /// `RegisterEventHotKey` returns this when another application (or another
  /// registration in this process) already owns the chord.
  static let hotKeyExistsStatus = OSStatus(-9878)

  private static let labels: [String: String] = [
    "Space": "Space",
    "Return": "Return",
    "Tab": "Tab",
    "Escape": "Esc",
    "Left": "←",
    "Right": "→",
    "Up": "↑",
    "Down": "↓",
    "Home": "Home",
    "End": "End",
    "PageUp": "PgUp",
    "PageDown": "PgDn",
    "Delete": "Del",
    "Backspace": "⌫",
  ]

  /// ANSI key codes. A physical key is what Carbon registers, so the label is
  /// stable even on a Russian or German layout.
  static let keyCodes: [String: UInt32] = [
    "A": UInt32(kVK_ANSI_A),
    "B": UInt32(kVK_ANSI_B),
    "C": UInt32(kVK_ANSI_C),
    "D": UInt32(kVK_ANSI_D),
    "E": UInt32(kVK_ANSI_E),
    "F": UInt32(kVK_ANSI_F),
    "G": UInt32(kVK_ANSI_G),
    "H": UInt32(kVK_ANSI_H),
    "I": UInt32(kVK_ANSI_I),
    "J": UInt32(kVK_ANSI_J),
    "K": UInt32(kVK_ANSI_K),
    "L": UInt32(kVK_ANSI_L),
    "M": UInt32(kVK_ANSI_M),
    "N": UInt32(kVK_ANSI_N),
    "O": UInt32(kVK_ANSI_O),
    "P": UInt32(kVK_ANSI_P),
    "Q": UInt32(kVK_ANSI_Q),
    "R": UInt32(kVK_ANSI_R),
    "S": UInt32(kVK_ANSI_S),
    "T": UInt32(kVK_ANSI_T),
    "U": UInt32(kVK_ANSI_U),
    "V": UInt32(kVK_ANSI_V),
    "W": UInt32(kVK_ANSI_W),
    "X": UInt32(kVK_ANSI_X),
    "Y": UInt32(kVK_ANSI_Y),
    "Z": UInt32(kVK_ANSI_Z),
    "0": UInt32(kVK_ANSI_0),
    "1": UInt32(kVK_ANSI_1),
    "2": UInt32(kVK_ANSI_2),
    "3": UInt32(kVK_ANSI_3),
    "4": UInt32(kVK_ANSI_4),
    "5": UInt32(kVK_ANSI_5),
    "6": UInt32(kVK_ANSI_6),
    "7": UInt32(kVK_ANSI_7),
    "8": UInt32(kVK_ANSI_8),
    "9": UInt32(kVK_ANSI_9),
    "F1": UInt32(kVK_F1),
    "F2": UInt32(kVK_F2),
    "F3": UInt32(kVK_F3),
    "F4": UInt32(kVK_F4),
    "F5": UInt32(kVK_F5),
    "F6": UInt32(kVK_F6),
    "F7": UInt32(kVK_F7),
    "F8": UInt32(kVK_F8),
    "F9": UInt32(kVK_F9),
    "F10": UInt32(kVK_F10),
    "F11": UInt32(kVK_F11),
    "F12": UInt32(kVK_F12),
    "Space": UInt32(kVK_Space),
    "Return": UInt32(kVK_Return),
    "Tab": UInt32(kVK_Tab),
    "Escape": UInt32(kVK_Escape),
    "Left": UInt32(kVK_LeftArrow),
    "Right": UInt32(kVK_RightArrow),
    "Up": UInt32(kVK_UpArrow),
    "Down": UInt32(kVK_DownArrow),
    "Home": UInt32(kVK_Home),
    "End": UInt32(kVK_End),
    "PageUp": UInt32(kVK_PageUp),
    "PageDown": UInt32(kVK_PageDown),
    "Delete": UInt32(kVK_ForwardDelete),
    "Backspace": UInt32(kVK_Delete),
  ]
}

/// One menu item's accelerator, saved for the duration of a recorder capture.
/// The item is weak: the engine may replace the whole menu while recording.
private struct PrismCapturedMenuShortcut {
  weak var item: NSMenuItem?
  let keyEquivalent: String
  let modifierMask: NSEvent.ModifierFlags
}

/// Owns the single Carbon hot key of the runner.
///
/// `RegisterEventHotKey` is used instead of `NSEvent.addGlobalMonitorForEvents`
/// because a global key monitor needs Accessibility permission; Carbon does
/// not, and still delivers the chord while another app is frontmost.
///
/// Replacing a chord registers the new one first. When that fails the old
/// registration and its reference are untouched, so the previous shortcut
/// keeps working — the UI promise behind «занято другой программой».
final class PrismGlobalHotKeyCenter {
  /// Called on the main thread when the registered chord fires.
  var onPressed: (() -> Void)?

  private(set) var activeSpec: PrismGlobalHotKeySpec?
  private(set) var lastErrorCode: String?
  private(set) var lastErrorDetail: String?

  private var hotKeyRef: EventHotKeyRef?
  private var handlerRef: EventHandlerRef?
  private var nextID: UInt32 = 1

  /// While the settings recorder waits for a chord, the menu key equivalents
  /// are removed so AppKit cannot consume ⌘N/⌘, before Flutter sees them.
  private(set) var isCapturingMenuKeys = false
  private var capturedMenuShortcuts: [PrismCapturedMenuShortcut] = []
  private var menuObserver: NSObjectProtocol?
  private var quitMonitor: Any?

  private static let signature = OSType(0x5052_534D) // 'PRSM'

  deinit {
    unregister()
  }

  func register(_ raw: [String: Any]) -> [String: Any] {
    // A chord is only registered after the recorder restored the menu; doing
    // it defensively here also covers a caller that skipped `endCapture`.
    endMenuCapture()
    guard let spec = PrismGlobalHotKeySpec(dictionary: raw) else {
      lastErrorCode = "unsupported_key"
      lastErrorDetail = "No Carbon key code for this key"
      return failure("unsupported_key", detail: lastErrorDetail)
    }
    if spec == activeSpec, hotKeyRef != nil {
      return success()
    }
    guard installHandlerIfNeeded() else {
      return failure("registration_failed", detail: lastErrorDetail)
    }

    var newRef: EventHotKeyRef?
    let hotKeyID = EventHotKeyID(signature: Self.signature, id: nextID)
    let status = RegisterEventHotKey(
      spec.keyCode,
      spec.modifiers,
      hotKeyID,
      GetApplicationEventTarget(),
      0,
      &newRef
    )
    nextID += 1
    guard status == noErr, let newRef else {
      lastErrorCode = status == PrismGlobalHotKeySpec.hotKeyExistsStatus
        ? "hotkey_taken"
        : "registration_failed"
      lastErrorDetail = "RegisterEventHotKey failed (\(status))"
      // Leave hotKeyRef and activeSpec alone: the old chord stays claimed.
      return failure(lastErrorCode ?? "registration_failed", detail: lastErrorDetail)
    }

    if let oldRef = hotKeyRef {
      UnregisterEventHotKey(oldRef)
    }
    hotKeyRef = newRef
    activeSpec = spec
    lastErrorCode = nil
    lastErrorDetail = nil
    return success()
  }

  func unregister() {
    endMenuCapture()
    if let hotKeyRef {
      UnregisterEventHotKey(hotKeyRef)
      self.hotKeyRef = nil
    }
    if let handlerRef {
      RemoveEventHandler(handlerRef)
      self.handlerRef = nil
    }
    activeSpec = nil
    lastErrorCode = nil
    lastErrorDetail = nil
  }

  /// Removes every menu key equivalent and remembers it for [endMenuCapture].
  ///
  /// The engine can rebuild the native menu while recording (a language or
  /// settings change). `NSMenu.didAddItemNotification` makes this run again, so
  /// the accelerators stay suspended for the whole capture window.
  func beginMenuCapture() {
    guard !isCapturingMenuKeys else { return }
    isCapturingMenuKeys = true
    clearMenuKeyEquivalents()
    menuObserver = NotificationCenter.default.addObserver(
      forName: NSMenu.didAddItemNotification,
      object: nil,
      queue: .main
    ) { [weak self] _ in
      guard let self, self.isCapturingMenuKeys else { return }
      DispatchQueue.main.async { [weak self] in
        guard let self, self.isCapturingMenuKeys else { return }
        self.clearMenuKeyEquivalents()
      }
    }
    // ⌘Q and ⇧⌘Q are reserved by validation and never assigned. Swallow them
    // while recording so a menu rebuild cannot quit the app mid-capture.
    quitMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) {
      [weak self] event in
      guard let self, self.isCapturingMenuKeys else { return event }
      let flags = event.modifierFlags.intersection(.deviceIndependentFlagsMask)
      // Only ⌘Q and ⇧⌘Q are reserved. ⌥⌘Q and ⌃⌘Q are valid chords and must
      // reach the recorder.
      if flags.contains(.command),
         !flags.contains(.option),
         !flags.contains(.control),
         event.charactersIgnoringModifiers?.lowercased() == "q" {
        return nil
      }
      return event
    }
  }

  /// Puts every captured key equivalent back, including items the engine added
  /// while recording. Safe to call when no capture is active.
  func endMenuCapture() {
    guard isCapturingMenuKeys else { return }
    isCapturingMenuKeys = false
    if let menuObserver {
      NotificationCenter.default.removeObserver(menuObserver)
      self.menuObserver = nil
    }
    if let quitMonitor {
      NSEvent.removeMonitor(quitMonitor)
      self.quitMonitor = nil
    }
    for captured in capturedMenuShortcuts {
      guard let item = captured.item else { continue }
      item.keyEquivalent = captured.keyEquivalent
      item.keyEquivalentModifierMask = captured.modifierMask
    }
    capturedMenuShortcuts.removeAll()
  }

  private func clearMenuKeyEquivalents() {
    guard let mainMenu = NSApp.mainMenu else { return }
    for item in Self.menuItems(in: mainMenu) where !item.keyEquivalent.isEmpty {
      if !capturedMenuShortcuts.contains(where: { $0.item === item }) {
        capturedMenuShortcuts.append(
          PrismCapturedMenuShortcut(
            item: item,
            keyEquivalent: item.keyEquivalent,
            modifierMask: item.keyEquivalentModifierMask
          )
        )
      }
      item.keyEquivalent = ""
    }
  }

  private static func menuItems(in menu: NSMenu) -> [NSMenuItem] {
    var items: [NSMenuItem] = []
    for item in menu.items {
      items.append(item)
      if let submenu = item.submenu {
        items.append(contentsOf: menuItems(in: submenu))
      }
    }
    return items
  }

  func status() -> [String: Any] {
    var result: [String: Any] = [
      "ok": true,
      "registered": hotKeyRef != nil,
      "capturing": isCapturingMenuKeys,
    ]
    if let activeSpec {
      result["spec"] = activeSpec.dictionary
    }
    if let lastErrorCode {
      result["error"] = lastErrorCode
    }
    if let lastErrorDetail {
      result["detail"] = lastErrorDetail
    }
    return result
  }

  /// Called from the Carbon callback on the main queue.
  func fire() {
    onPressed?()
  }

  private func installHandlerIfNeeded() -> Bool {
    if handlerRef != nil {
      return true
    }
    var eventType = EventTypeSpec(
      eventClass: OSType(kEventClassKeyboard),
      eventKind: UInt32(kEventHotKeyPressed)
    )
    let status = InstallEventHandler(
      GetApplicationEventTarget(),
      prismGlobalHotKeyCallback,
      1,
      &eventType,
      Unmanaged.passUnretained(self).toOpaque(),
      &handlerRef
    )
    if status != noErr {
      lastErrorCode = "registration_failed"
      lastErrorDetail = "InstallEventHandler failed (\(status))"
      return false
    }
    return true
  }

  private func success() -> [String: Any] {
    // A no-op re-registration of the chord that is already active also clears
    // the verdict of an earlier failed attempt, so `status` cannot keep
    // reporting an error that no longer applies.
    lastErrorCode = nil
    lastErrorDetail = nil
    return [
      "ok": true,
      "registered": true,
      "spec": activeSpec?.dictionary ?? [:],
    ]
  }

  private func failure(_ code: String, detail: String?) -> [String: Any] {
    var result: [String: Any] = [
      "ok": false,
      "registered": hotKeyRef != nil,
      "error": code,
    ]
    if let detail {
      result["detail"] = detail
    }
    if let activeSpec {
      result["spec"] = activeSpec.dictionary
    }
    return result
  }
}

/// C callback. It cannot touch the center's state directly, so the press is
/// hopped to the main queue before the action runs.
private func prismGlobalHotKeyCallback(
  _ nextHandler: EventHandlerCallRef?,
  _ event: EventRef?,
  _ userData: UnsafeMutableRawPointer?
) -> OSStatus {
  guard let event,
        let userData,
        GetEventKind(event) == UInt32(kEventHotKeyPressed) else {
    return OSStatus(eventNotHandledErr)
  }
  let center = Unmanaged<PrismGlobalHotKeyCenter>
    .fromOpaque(userData)
    .takeUnretainedValue()
  DispatchQueue.main.async {
    center.fire()
  }
  return noErr
}
