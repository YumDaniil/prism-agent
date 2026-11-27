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
  test('the runner opens the reference 1180 × 760 window', () {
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

  test('the Swift runner applies the same default and floor', () {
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
}
