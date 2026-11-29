import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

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
Future<void> openChatPanel(WidgetTester tester) async {
  if (find.byKey(chatPanelKey).evaluate().isNotEmpty) {
    return;
  }
  final toggle = find.byKey(const Key('sidebar_toggle'));
  if (toggle.evaluate().isEmpty) {
    return;
  }
  await tester.tap(toggle);
  await tester.pumpAndSettle();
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
