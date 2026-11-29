/// Build identity of the Flutter client.
///
/// `pubspec.yaml` carries `0.1.11+318` (the three-segment form pub requires);
/// the human-readable display version is the fourth-digit release the desktop
/// reference uses. Both are compiled in, so the About section never has to
/// guess and never reads a file at runtime.
abstract final class PrismAppInfo {
  static const String appName = 'Prism Agent';
  static const String version = '0.1.11.12';
  static const int build = 318;

  /// Feedback address shown in the Help menu; `MainFlutterWindow.swift` opens
  /// it through `NSWorkspace`.
  static const String supportEmail = 'prerelease@prism-agent.ru';

  /// What the About card and the window title show.
  static const String displayVersion = '$version (build $build)';
  static const String windowTitle = '$appName $displayVersion';
  static const String platform = 'Flutter';
}
