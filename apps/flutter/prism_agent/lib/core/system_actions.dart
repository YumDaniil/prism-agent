import 'package:flutter/services.dart';

/// The native macOS side of the two menu commands AppKit has to perform.
///
/// `MainFlutterWindow.swift` answers `openFeedbackEmail` by handing the
/// `mailto:` URL to `NSWorkspace`, and `closeWindow` by sending
/// `performClose:` to the key window. No pub dependency and no shell command:
/// the same two calls the reference app makes.
const String systemActionsChannelName = 'prism/system';

/// Thin, testable wrapper over the channel.
///
/// A missing host (widget tests, Linux, Windows) answers `false` instead of
/// throwing; the menu item stays honest and simply does nothing.
class PrismSystemActions {
  PrismSystemActions({MethodChannel? channel})
    : _channel = channel ?? const MethodChannel(systemActionsChannelName);

  final MethodChannel _channel;

  /// Opens the default mail client with [address] in the To: field.
  Future<bool> openFeedbackEmail(String address) async {
    final target = address.trim();
    if (target.isEmpty) {
      return false;
    }
    return _invoke('openFeedbackEmail', target);
  }

  /// Closes the key window with the standard AppKit close animation.
  Future<bool> closeWindow() => _invoke('closeWindow');

  Future<bool> _invoke(String method, [Object? arguments]) async {
    try {
      await _channel.invokeMethod<void>(method, arguments);
      return true;
    } on MissingPluginException {
      return false;
    } on PlatformException {
      // `flutter test` answers channel-error when no native handler exists.
      return false;
    }
  }
}
