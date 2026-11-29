import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

/// The modifier that stands for «Command» on the host running the test.
///
/// Production maps ⌘ to Command on macOS and to Ctrl everywhere else
/// (`PrismShortcutKeys`), and `Platform.isMacOS` — not a faked
/// `defaultTargetPlatform` — is what it reads. A test that presses the literal
/// `metaLeft` therefore exercises the macOS chord only: on Windows (and on
/// Linux CI, should it ever run there) Meta is the Win/Super key, the binding
/// never fires, and the failure has nothing to do with the code under test.
///
/// This is a helper library, not a test file: it has no `main`, so the Dart
/// test runner never loads it as a suite.
LogicalKeyboardKey get commandModifier =>
    _fromPlatform(isMac: Platform.isMacOS);

/// Whether the host is macOS, spelled once so every suite agrees.
bool get hostIsMacOS => Platform.isMacOS;

/// The mapping itself, out of the host so it can be read and proved on any host.
LogicalKeyboardKey _fromPlatform({required bool isMac}) =>
    isMac ? LogicalKeyboardKey.metaLeft : LogicalKeyboardKey.controlLeft;

/// Holds [commandModifier] down, sends [key], and releases the modifier again,
/// settling the frame afterwards. The shape 39 tests used to hand-roll.
Future<void> pressCommandKey(
  WidgetTester tester,
  LogicalKeyboardKey key, {
  LogicalKeyboardKey? modifier,
}) async {
  final held = modifier ?? commandModifier;
  await tester.sendKeyDownEvent(held);
  await tester.sendKeyEvent(key);
  await tester.sendKeyUpEvent(held);
  await tester.pumpAndSettle();
}
