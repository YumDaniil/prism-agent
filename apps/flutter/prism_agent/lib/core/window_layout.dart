import 'dart:ui' show Size;

/// Window geometry of the desktop client.
///
/// The native runner opens the window, so these numbers have to stay in sync
/// with `macos/Runner/Base.lproj/MainMenu.xib` (initial content rect) and
/// `macos/Runner/MainFlutterWindow.swift` (floor). The values are the
/// reference's `PrismWindowLayout` / `.defaultSize` from `App.swift:189–190`
/// and `PrismWindowControl.swift:161–164`.
///
/// Why this exists: widget tests set their own surface size, so a runner that
/// opens 800 × 600 instead of 1180 × 760 passes every layout test while the
/// user sees a workspace barely half as wide as the reference's. The guard in
/// `test/window_layout_test.dart` reads the two runner files so that
/// regression cannot hide behind a green `flutter test` again.
abstract final class PrismWindowLayout {
  /// `App.swift:189` — `.defaultSize(width: 1180, height: 760)`.
  static const Size defaultContentSize = Size(1180, 760);

  /// `PrismWindowControl.swift:161` — the non-compact floor.
  static const Size minimumContentSize = Size(980, 620);
}
