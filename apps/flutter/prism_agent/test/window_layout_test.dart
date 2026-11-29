import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/window_layout.dart';

/// Widget tests set `tester.view.physicalSize` themselves, so they cannot see
/// the window the runner actually opens. The 0.1.10.28 client shipped an
/// 800 × 600 xib: every width test passed on a surface the user never had.
///
/// These guards read the two files that decide the real window — the xib's
/// initial content rect and the Swift floor — and compare them to
/// [PrismWindowLayout], the numbers the reference uses (`App.swift:189–190`,
/// `PrismWindowControl.swift:161–164`).
void main() {
  // The guards read the macOS runner (xib + Swift). On Linux and Windows the
  // runner files use other formats and other file names, so the macOS guard is
  // skipped there instead of failing `flutter test` on a non-Apple host.
  final macOnly = !Platform.isMacOS ? 'macOS runner files' : null;

  test('the runner opens the reference 1180 × 760 window', skip: macOnly, () {
    final xib = File('macos/Runner/Base.lproj/MainMenu.xib').readAsStringSync();
    final match = RegExp(
      r'<rect key="contentRect"[^>]*width="([\d.]+)" height="([\d.]+)"',
    ).firstMatch(xib);

    expect(match, isNotNull, reason: 'MainMenu.xib has no contentRect');
    expect(
      double.parse(match!.group(1)!),
      PrismWindowLayout.defaultContentSize.width,
    );
    expect(
      double.parse(match.group(2)!),
      PrismWindowLayout.defaultContentSize.height,
    );
  });

  test('the Swift runner applies the same default and floor', skip: macOnly, () {
    final swift = File('macos/Runner/MainFlutterWindow.swift')
        .readAsStringSync();

    final minimum = RegExp(
      r'contentMinSize\s*=\s*NSSize\(width:\s*([\d.]+),\s*height:\s*([\d.]+)\)',
    ).firstMatch(swift);
    expect(minimum, isNotNull, reason: 'contentMinSize is not applied');
    expect(
      double.parse(minimum!.group(1)!),
      PrismWindowLayout.minimumContentSize.width,
    );
    expect(
      double.parse(minimum.group(2)!),
      PrismWindowLayout.minimumContentSize.height,
    );

    // The default size is clamped to the screen, so it is written as two
    // `min(...)` calls against the reference numbers.
    expect(swift, contains('min(1180, visible.width)'));
    expect(swift, contains('min(760, visible.height)'));
  });

  test('the floor leaves a usable transcript, not an 800 pt window', () {
    // 980 − 268 sidebar − 2 × 24 transcript insets = 664 pt of messages. The
    // old 800 × 600 runner gave 484 pt, which is what the user saw as “half”.
    expect(
      PrismWindowLayout.minimumContentSize.width - 268 - 48,
      greaterThan(600),
    );
    expect(PrismWindowLayout.defaultContentSize.width - 268 - 48, 864);
  });

  // The Linux runner is C++, so the macOS format guards above never look at
  // it. This block reads the GTK runner and checks the same reference numbers
  // and the channel registration the platform channels need to exist at all.
  test('the Linux runner opens the reference window with the same floor', () {
    final cc = File('linux/runner/my_application.cc').readAsStringSync();
    final width = RegExp(
      r'gtk_window_set_default_size\(window, kPrismDefaultWidth, kPrismDefaultHeight\)',
    );
    expect(width.hasMatch(cc), isTrue, reason: 'default size is not applied');
    expect(
      cc,
      contains(
        'kPrismDefaultWidth = ${PrismWindowLayout.defaultContentSize.width.toInt()}',
      ),
    );
    expect(
      cc,
      contains(
        'kPrismDefaultHeight = ${PrismWindowLayout.defaultContentSize.height.toInt()}',
      ),
    );
    expect(
      cc,
      contains(
        'kPrismMinimumWidth = ${PrismWindowLayout.minimumContentSize.width.toInt()}',
      ),
    );
    expect(
      cc,
      contains(
        'kPrismMinimumHeight = ${PrismWindowLayout.minimumContentSize.height.toInt()}',
      ),
    );
    expect(cc, contains('gtk_window_set_geometry_hints'));
    expect(cc, contains('GDK_HINT_MIN_SIZE'));
  });

  test('the Linux runner registers both native channels on the engine', () {
    final cc = File('linux/runner/my_application.cc').readAsStringSync();
    final platform = File('linux/runner/prism_native_platform.cc')
        .readAsStringSync();
    expect(
      cc,
      contains('fl_engine_get_binary_messenger(fl_view_get_engine(view))'),
    );
    expect(cc, contains('prism_native_platform_new('));
    expect(platform, contains('"prism/files"'));
    expect(platform, contains('"prism/system"'));
    expect(platform, contains('"pickFiles"'));
    expect(platform, contains('"openFeedbackEmail"'));
    expect(platform, contains('"closeWindow"'));
    // 0.1.11.4: the runner now answers `prism/hotkey` itself. The X11 grab,
    // the Wayland refusal and the channel all live in `prism_hotkey.cc`;
    // `prism_native_platform.cc` must create and free it on the view engine.
    expect(platform, contains('prism_hotkey_new(messenger, window)'));
    expect(platform, contains('prism_hotkey_free('));
    final hotkey = File('linux/runner/prism_hotkey.cc').readAsStringSync();
    expect(hotkey, contains('"prism/hotkey"'));
    expect(hotkey, contains('XGrabKey('));
    expect(hotkey, contains('ControlMask'));
    expect(hotkey, contains('Mod1Mask'));
    expect(hotkey, contains('"hotkey_taken"'));
    expect(hotkey, contains('"unsupported"'));
    expect(hotkey, contains('"focusComposer"'));
    final cmake = File('linux/runner/CMakeLists.txt').readAsStringSync();
    expect(cmake, contains('"prism_hotkey.cc"'));
    expect(cmake, contains('PkgConfig::X11'));
  });
}
