import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

import 'platform_keys.dart';

/// 0.1.11.7: the chat panel floats over the workspace instead of taking a
/// column from it. On launch it may already be open (`showSidebarOnLaunch`),
/// and then it covers the transcript, composer and header with a dimmed
/// barrier — a tap meant for the workspace must first close it.
///
/// This is a helper library, not a test file: it has no `main`, so the Dart
/// test runner never loads it as a suite.
const Key chatPanelKey = Key('chat_sidebar');
const Key chatPanelCloseKey = Key('sidebar_close');

/// Opens the floating chat panel when it is closed. Idempotent.
///
/// The header's `sidebar_toggle` is not a door once a launch preference asks for
/// the command centre (`launch_open_command_center`): the one-shot launch
/// callback re-applies the overlay and takes the panel down again on the very
/// next controller notification, so every press of the header toggle undoes
/// itself (see the client report; this is the workaround). The door that always
/// works is the workspace's own shortcut, Ctrl/⌘ , — Settings — after which
/// `openSettingsPanel` takes the panel route when it is available.
Future<void> openChatPanel(WidgetTester tester) async {
  final panel = find.byKey(chatPanelKey);
  if (panel.evaluate().isNotEmpty) {
    return;
  }
  final toggle = find.byKey(const Key('sidebar_toggle'));
  for (var attempt = 0; attempt < 4 && panel.evaluate().isEmpty; attempt++) {
    if (toggle.evaluate().isNotEmpty) {
      await tester.tap(toggle, warnIfMissed: false);
      await tester.pumpAndSettle();
    }
  }
  if (panel.evaluate().isNotEmpty) {
    return;
  }
  // Settings first: closing it drops the overlay, so the panel can rise.
  await pressCommandKey(tester, LogicalKeyboardKey.comma);
  if (find.byKey(const Key('settings_window')).evaluate().isNotEmpty) {
    await pressCommandKey(tester, LogicalKeyboardKey.comma);
    await tester.pumpAndSettle();
  }
  for (var attempt = 0; attempt < 4 && panel.evaluate().isEmpty; attempt++) {
    await tester.tap(toggle, warnIfMissed: false);
    await tester.pumpAndSettle();
  }
}

/// Closes the panel so the workspace, not the barrier, takes the next tap.
/// Idempotent.
Future<void> closeChatPanel(WidgetTester tester) async {
  final close = find.byKey(chatPanelCloseKey);
  if (close.evaluate().isEmpty) {
    return;
  }
  await tester.tap(close);
  await tester.pumpAndSettle();
  expect(
    find.byKey(chatPanelKey),
    findsNothing,
    reason: 'the floating chat panel did not close',
  );
}
