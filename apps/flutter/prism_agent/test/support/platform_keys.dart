import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

import 'sidebar_panel.dart';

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

/// Opens Settings from the floating chat panel's bottom destination.
///
/// The panel covers the workspace with its barrier, so it is opened first;
/// then the settings destination is tapped until the settings window appears.
/// The destination sits under the panel's navigator at some viewport heights,
/// so a single tap can land on the panel instead of the button — the first
/// frame after a restart is the fragile one. Idempotent: when Settings is
/// already open it does nothing.
///
/// This lives here, not in each suite, because every suite had grown its own
/// retry loop and a Windows-only tap miss then failed a different set of tests.
Future<void> openSettingsPanel(WidgetTester tester) async {
  const settingsWindow = Key('settings_window');
  if (find.byKey(settingsWindow).evaluate().isNotEmpty) {
    return;
  }
  await openChatPanel(tester);
  final button = find.byKey(const Key('sidebar_settings'));
  if (button.evaluate().isEmpty) {
    throw StateError('the chat panel has no settings destination');
  }
  for (
    var attempt = 0;
    attempt < 10 && find.byKey(settingsWindow).evaluate().isEmpty;
    attempt++
  ) {
    await tester.ensureVisible(button);
    await tester.pumpAndSettle();
    await tester.tap(button, warnIfMissed: false);
    await tester.pumpAndSettle();
  }
  expect(
    find.byKey(settingsWindow),
    findsOneWidget,
    reason: 'the settings window did not open from the sidebar destination',
  );
}
