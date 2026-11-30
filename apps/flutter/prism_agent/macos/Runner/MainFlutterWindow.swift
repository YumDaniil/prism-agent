import Cocoa
import FlutterMacOS
import UniformTypeIdentifiers

class MainFlutterWindow: NSWindow {
  /// Native half of the composer's attach button.
  ///
  /// The Dart side sends `pickFiles` and receives one map per selected file:
  /// `path`, `name`, `size`, `mime_type`. No file bytes cross this channel.
  private var filesChannel: FlutterMethodChannel?

  /// Window/Help menu commands that only AppKit can perform.
  private var systemChannel: FlutterMethodChannel?

  /// The one system-wide shortcut and the channel Dart configures it through.
  private let globalHotKeys = PrismGlobalHotKeyCenter()
  private var hotKeyChannel: FlutterMethodChannel?

  override func awakeFromNib() {
    let flutterViewController = FlutterViewController()
    self.contentViewController = flutterViewController
    self.title = "Prism Agent 0.1.11.13 (build 319)"

    // The reference opens at 1180 × 760 with a 980 × 620 floor
    // (`App.swift:189–190`, `PrismWindowControl.swift:161–164`). The xib now
    // carries the same initial rect, but AppKit can still hand back a smaller
    // frame (state restoration, a small display), so both numbers are applied
    // here as well. At 800 pt the workspace right of the 268 pt sidebar was
    // only 532 pt wide — the «half width» the user reported.
    self.contentMinSize = NSSize(width: 980, height: 620)
    let visible = (self.screen ?? NSScreen.main)?.visibleFrame
    if let visible {
      self.setContentSize(NSSize(
        width: min(1180, visible.width),
        height: min(760, visible.height)
      ))
      self.center()
    }

    RegisterGeneratedPlugins(registry: flutterViewController)

    let channel = FlutterMethodChannel(
      name: "prism/files",
      binaryMessenger: flutterViewController.engine.binaryMessenger
    )
    channel.setMethodCallHandler { [weak self] call, result in
      guard let self else {
        result(FlutterError(code: "unavailable", message: "Window is gone", details: nil))
        return
      }
      switch call.method {
      case "pickFiles":
        self.presentFilePicker(result: result)
      default:
        result(FlutterMethodNotImplemented)
      }
    }
    filesChannel = channel

    // Help → feedback address and Window → Close. Both are the same AppKit
    // calls the reference makes: NSWorkspace for mailto:, performClose: for
    // the standard close button behaviour (⌘W).
    let system = FlutterMethodChannel(
      name: "prism/system",
      binaryMessenger: flutterViewController.engine.binaryMessenger
    )
    system.setMethodCallHandler { [weak self] call, result in
      switch call.method {
      case "openFeedbackEmail":
        guard let address = call.arguments as? String,
              let url = URL(string: "mailto:\(address)") else {
          result(FlutterError(code: "bad_address", message: "No e-mail address", details: nil))
          return
        }
        _ = NSWorkspace.shared.open(url)
        result(nil)
      case "closeWindow":
        self?.performClose(nil)
        result(nil)
      default:
        result(FlutterMethodNotImplemented)
      }
    }
    systemChannel = system

    // Global shortcut. `register` takes the key token plus four modifier
    // flags; the Carbon layer answers `{ok, registered, spec, error}`. On a
    // taken chord the runner keeps the previous registration, so Dart can say
    // «занято другой программой» without breaking the old shortcut.
    let hotKey = FlutterMethodChannel(
      name: "prism/hotkey",
      binaryMessenger: flutterViewController.engine.binaryMessenger
    )
    hotKey.setMethodCallHandler { [weak self] call, result in
      guard let self else {
        result(FlutterError(code: "unavailable", message: "Window is gone", details: nil))
        return
      }
      switch call.method {
      case "register":
        result(self.globalHotKeys.register(call.arguments as? [String: Any] ?? [:]))
      case "unregister":
        self.globalHotKeys.unregister()
        result(["ok": true, "registered": false])
      case "beginCapture":
        self.globalHotKeys.beginMenuCapture()
        result([
          "ok": true,
          "capturing": self.globalHotKeys.isCapturingMenuKeys,
        ])
      case "endCapture":
        self.globalHotKeys.endMenuCapture()
        result(["ok": true, "capturing": false])
      case "status":
        result(self.globalHotKeys.status())
      default:
        result(FlutterMethodNotImplemented)
      }
    }
    hotKeyChannel = hotKey
    globalHotKeys.onPressed = { [weak self] in
      self?.presentFromGlobalHotKey()
    }
    // Both paths matter: the window can be closed while the app keeps running
    // for a moment, and ⌘Q terminates without a close notification.
    NotificationCenter.default.addObserver(
      self,
      selector: #selector(releaseGlobalHotKey(_:)),
      name: NSWindow.willCloseNotification,
      object: self
    )
    NotificationCenter.default.addObserver(
      self,
      selector: #selector(releaseGlobalHotKey(_:)),
      name: NSApplication.willTerminateNotification,
      object: nil
    )

    super.awakeFromNib()
  }

  /// Brings the window forward from another application and hands the caret
  /// back to the Dart composer.
  private func presentFromGlobalHotKey() {
    NSApp.unhide(nil)
    NSApp.activate(ignoringOtherApps: true)
    if isMiniaturized {
      deminiaturize(nil)
    }
    makeKeyAndOrderFront(nil)
    // Activation completes on the next runloop turn; asking for the caret in
    // the same turn can land while another window is still key.
    DispatchQueue.main.async { [weak self] in
      self?.hotKeyChannel?.invokeMethod("focusComposer", arguments: nil)
    }
  }

  @objc private func releaseGlobalHotKey(_ notification: Notification) {
    globalHotKeys.unregister()
  }

  private func presentFilePicker(result: @escaping FlutterResult) {
    let panel = NSOpenPanel()
    panel.canChooseFiles = true
    panel.canChooseDirectories = false
    panel.allowsMultipleSelection = true
    panel.allowedContentTypes = Self.allowedContentTypes
    panel.directoryURL = FileManager.default.urls(
      for: .documentDirectory,
      in: .userDomainMask
    ).first
    panel.prompt = "Добавить"
    panel.title = "Выберите файлы"
    panel.message = "PNG, JPEG, GIF, WebP или текстовый документ"

    let completion: (NSApplication.ModalResponse) -> Void = { response in
      guard response == .OK else {
        result([])
        return
      }
      result(panel.urls.map(Self.metadata(for:)))
    }
    panel.beginSheetModal(for: self, completionHandler: completion)
  }

  /// The same formats as `ComposerAttachmentFormats` in the macOS reference.
  private static var allowedContentTypes: [UTType] {
    let textExtensions = [
      "txt", "md", "csv", "json", "html", "htm", "xml", "yaml", "yml",
      "toml", "ini", "log", "py", "swift", "js", "jsx", "ts", "tsx",
      "c", "h", "cc", "cpp", "hpp", "rs", "go", "java", "kt", "sh", "sql", "css",
    ]
    var types: [UTType] = [.png, .jpeg, .gif, .webP, .plainText]
    for fileExtension in textExtensions {
      if let type = UTType(filenameExtension: fileExtension, conformingTo: .text),
         !types.contains(type) {
        types.append(type)
      }
    }
    return types
  }

  private static func metadata(for url: URL) -> [String: Any] {
    let size = (try? url.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0
    let mimeType = UTType(filenameExtension: url.pathExtension)?.preferredMIMEType ?? ""
    return [
      "path": url.path,
      "name": url.lastPathComponent,
      "size": size,
      "mime_type": mimeType,
    ]
  }
}
