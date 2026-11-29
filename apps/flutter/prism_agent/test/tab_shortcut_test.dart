import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/prism_shortcuts.dart';
import 'package:prism_agent/ui/theme.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

/// 0.1.11.8: ⌘/Ctrl+1 … ⌘/Ctrl+9 switch to the tab with that number (1 is the
/// leftmost). A number past the last tab does nothing at all.
Future<ChatController> _pumpApp(WidgetTester tester) async {
  tester.view.physicalSize = const Size(1280, 820);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final controller = ChatController(
    gateway: FakeGateway(modelIds: const <String>['model-a']),
    autoConnect: false,
  );
  addTearDown(controller.dispose);
  await tester.pumpWidget(
    MaterialApp(
      theme: buildPrismTheme(),
      home: ChatScreen(controller: controller),
    ),
  );
  await tester.pumpAndSettle();
  await closeChatPanel(tester);
  return controller;
}

/// The production modifier: ⌘ Command on macOS (the host of this suite is a
/// Mac in release runs) and Ctrl elsewhere. The key map's own chord decides,
/// so this test proves the binding rather than hard-coding a modifier.
Future<void> _pressNumber(WidgetTester tester, int number) async {
  final activator = PrismShortcutKeys.selectTabFor(
    number,
    isMac: Platform.isMacOS,
  )!;
  final modifier = activator.meta
      ? LogicalKeyboardKey.metaLeft
      : LogicalKeyboardKey.controlLeft;
  final key = LogicalKeyboardKey(LogicalKeyboardKey.digit1.keyId + number - 1);
  await tester.sendKeyDownEvent(modifier);
  await tester.sendKeyEvent(key);
  await tester.sendKeyUpEvent(modifier);
  await tester.pumpAndSettle();
}

/// Opens three tabs: the launch draft (given text), then two more via ⌘/Ctrl+T.
Future<ChatController> _threeTabs(WidgetTester tester) async {
  final controller = await _pumpApp(tester);
  final first = controller.activeSession.id;
  controller.updateComposerText(first, 'Первый вопрос');
  await tester.pump();
  await controller.newTab();
  await tester.pumpAndSettle();
  final second = controller.activeSession.id;
  controller.updateComposerText(second, 'Второй вопрос');
  await tester.pump();
  await controller.newTab();
  await tester.pumpAndSettle();
  expect(controller.openTabIds, hasLength(3));
  return controller;
}

void main() {
  testWidgets('⌘/Ctrl+2 switches to the second tab', (tester) async {
    final controller = await _threeTabs(tester);
    final tabs = controller.openTabIds;
    // Start on the third tab so the switch is a real move.
    expect(controller.activeTabId, tabs[2]);

    await _pressNumber(tester, 2);

    expect(
      controller.activeTabId,
      tabs[1],
      reason: '⌘/Ctrl+2 must make the second tab from the left active',
    );
    expect(find.byKey(Key('chat_tab_${tabs[1]}')), findsOneWidget);
  });

  testWidgets('⌘/Ctrl+1 and ⌘/Ctrl+3 reach the first and last tab', (
    tester,
  ) async {
    final controller = await _threeTabs(tester);
    final tabs = controller.openTabIds;

    await _pressNumber(tester, 1);
    expect(controller.activeTabId, tabs[0]);

    await _pressNumber(tester, 3);
    expect(controller.activeTabId, tabs[2]);
  });

  testWidgets('⌘/Ctrl+9 with two tabs does nothing', (tester) async {
    final controller = await _pumpApp(tester);
    final first = controller.activeSession.id;
    controller.updateComposerText(first, 'Первый вопрос');
    await tester.pump();
    await controller.newTab();
    await tester.pumpAndSettle();
    final second = controller.activeSession.id;
    expect(controller.openTabIds, <String>[first, second]);

    await _pressNumber(tester, 9);

    expect(controller.openTabIds, <String>[first, second]);
    expect(controller.activeTabId, second, reason: 'no tab number 9 exists');
    expect(controller.sessions, hasLength(2), reason: 'no chat was created');
  });

  test('the key map carries ⌘1…9 on macOS and Ctrl1…9 elsewhere', () {
    for (final isMac in <bool>[true, false]) {
      final bindings = PrismShortcuts.bindingsFor(isMac);
      for (var number = 1; number <= 9; number++) {
        final chord = PrismShortcutKeys.selectTabFor(number, isMac: isMac)!;
        expect(chord.meta, isMac, reason: 'number $number');
        expect(chord.control, !isMac, reason: 'number $number');
        expect(chord.shift, isFalse, reason: 'number $number');
        expect(
          chord.trigger,
          LogicalKeyboardKey(LogicalKeyboardKey.digit1.keyId + number - 1),
          reason: 'number $number',
        );
        Intent? found;
        for (final entry in bindings.entries) {
          final key = entry.key as SingleActivator;
          if (key.trigger == chord.trigger &&
              key.meta == chord.meta &&
              key.control == chord.control &&
              key.shift == chord.shift) {
            found = entry.value;
          }
        }
        expect(found, isA<PrismSelectTabIntent>(), reason: 'number $number');
        expect((found as PrismSelectTabIntent).index, number - 1);
      }
    }
    expect(PrismShortcutKeys.selectTabFor(0, isMac: true), isNull);
    expect(PrismShortcutKeys.selectTabFor(10, isMac: false), isNull);
    expect(PrismShortcutKeys.selectTab, hasLength(9));
  });
}
