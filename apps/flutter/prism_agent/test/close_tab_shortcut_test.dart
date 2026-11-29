import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/ui/app_menu.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/prism_shortcuts.dart';
import 'package:prism_agent/ui/theme.dart';
import 'package:prism_agent/ui/widgets/settings_window.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

/// 0.1.11.9: ⌘/Ctrl+W closes the ACTIVE tab while several are open. With one
/// tab the workspace does not consume the chord at all, so macOS still closes
/// the window through its own AppKit item.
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

/// The production modifier for ⌘W: Command on macOS, Ctrl elsewhere.
Future<void> _pressCloseTab(WidgetTester tester) async {
  final activator = PrismShortcutKeys.closeTab;
  final modifier = activator.meta
      ? LogicalKeyboardKey.metaLeft
      : LogicalKeyboardKey.controlLeft;
  await tester.sendKeyDownEvent(modifier);
  await tester.sendKeyEvent(LogicalKeyboardKey.keyW);
  await tester.sendKeyUpEvent(modifier);
  await tester.pumpAndSettle();
}

/// Two real tabs: the launch draft given text, then one opened with ⌘T.
Future<ChatController> _twoTabs(WidgetTester tester) async {
  final controller = await _pumpApp(tester);
  final first = controller.activeSession.id;
  controller.updateComposerText(first, 'Первый вопрос');
  await tester.pump();
  await controller.newTab();
  await tester.pumpAndSettle();
  expect(controller.openTabIds, hasLength(2));
  return controller;
}

/// The workspace's own `Shortcuts` layer: the one carrying a Prism intent.
/// Material installs its own `Shortcuts` widgets around a page, so the test
/// cannot simply take the first one in the tree.
Shortcuts _workspaceShortcuts(WidgetTester tester) {
  final found = tester
      .widgetList<Shortcuts>(find.byType(Shortcuts))
      .where(
        (widget) => widget.shortcuts.values.any(
          (intent) => intent is PrismNewChatIntent,
        ),
      )
      .toList();
  expect(found, hasLength(1), reason: 'one Prism shortcut map');
  return found.single;
}

SingleActivator? _chordIn(
  Map<ShortcutActivator, Intent> bindings,
  SingleActivator chord,
) {
  for (final entry in bindings.entries) {
    final key = entry.key as SingleActivator;
    if (key.trigger == chord.trigger &&
        key.meta == chord.meta &&
        key.control == chord.control &&
        key.shift == chord.shift &&
        key.alt == chord.alt) {
      return key;
    }
  }
  return null;
}

void main() {
  group('⌘/Ctrl+W closes a tab', () {
    testWidgets('with two tabs it closes the active one and reveals its '
        'neighbour', (tester) async {
      final controller = await _twoTabs(tester);
      final first = controller.openTabIds.first;
      final second = controller.openTabIds.last;
      expect(controller.activeTabId, second);

      await _pressCloseTab(tester);

      expect(controller.openTabIds, <String>[first]);
      // The neighbouring tab takes over; the chat itself is not deleted.
      expect(controller.activeTabId, first);
      expect(controller.sessions, hasLength(2));
    });

    testWidgets('a middle tab hands over to its neighbour, not to the first', (
      tester,
    ) async {
      final controller = await _twoTabs(tester);
      final first = controller.openTabIds.first;
      final second = controller.openTabIds.last;
      // A third tab, then back to the middle one.
      controller.updateComposerText(second, 'Второй вопрос');
      await tester.pump();
      await controller.newTab();
      await tester.pumpAndSettle();
      final third = controller.activeSession.id;
      controller.selectTab(second);
      await tester.pumpAndSettle();
      expect(controller.openTabIds, <String>[first, second, third]);

      await _pressCloseTab(tester);

      expect(controller.openTabIds, <String>[first, third]);
      expect(controller.activeTabId, third);
    });

    testWidgets('with one tab the chord is not bound and the tab survives', (
      tester,
    ) async {
      final controller = await _pumpApp(tester);
      final only = controller.activeSession.id;
      expect(controller.openTabIds, <String>[only]);

      await _pressCloseTab(tester);

      // The controller still refuses it, and — the macOS contract — the chord
      // was never consumed here, so the AppKit «Закрыть окно» item can answer
      // it. If Flutter had claimed it, the window would stay open below.
      expect(controller.openTabIds, <String>[only]);
      expect(controller.activeSession.id, only);
      expect(tester.takeException(), isNull);

      final shortcuts = _workspaceShortcuts(tester);
      expect(
        shortcuts.shortcuts.containsKey(PrismShortcutKeys.closeTab),
        isFalse,
      );
    });

    testWidgets('the last tab cannot be closed even by calling closeTab', (
      tester,
    ) async {
      final controller = await _twoTabs(tester);
      final tabs = controller.openTabIds;
      expect(tabs, hasLength(2));
      controller.closeTab(tabs.last);
      await tester.pumpAndSettle();
      expect(controller.openTabIds, hasLength(1));
      // Now the remaining one: refused.
      controller.closeTab(controller.openTabIds.single);
      await tester.pumpAndSettle();
      expect(controller.openTabIds, hasLength(1));
    });
  });

  group('shortcut map', () {
    test('⌘W on macOS, Ctrl+W elsewhere, bound to its own intent', () {
      for (final isMac in <bool>[true, false]) {
        final chord = PrismShortcutKeys.command(
          LogicalKeyboardKey.keyW,
          isMac: isMac,
        );
        expect(chord.meta, isMac);
        expect(chord.control, !isMac);
        expect(chord.trigger, LogicalKeyboardKey.keyW);

        final bindings = PrismShortcuts.bindingsFor(isMac);
        expect(_chordIn(bindings, chord), isNotNull);
        final intent = bindings.entries.firstWhere((entry) {
          final key = entry.key as SingleActivator;
          return key.trigger == chord.trigger && key.meta == chord.meta;
        }).value;
        expect(intent, isA<PrismCloseTabIntent>());
      }
      // The exported key itself follows the host's platform.
      expect(PrismShortcutKeys.closeTab.meta, Platform.isMacOS);
      expect(PrismShortcutKeys.closeTab.control, !Platform.isMacOS);
    });

    testWidgets('closeTabEnabled=false drops only ⌘W from the live map', (
      tester,
    ) async {
      var closes = 0;
      await tester.pumpWidget(
        MaterialApp(
          home: PrismShortcuts(
            closeTabEnabled: false,
            actions: PrismShortcutActions(
              newChat: () {},
              closeTab: () => closes++,
              openSettings: () {},
              exportChat: () {},
              openCommandCenter: () {},
              focusSearch: () {},
              focusCommandSearch: () {},
              closeOverlay: () {},
              approveOldest: () {},
              denyOldest: () {},
            ),
            child: ColoredBox(color: PrismColors.background),
          ),
        ),
      );
      final shortcuts = _workspaceShortcuts(tester);
      expect(shortcuts.shortcuts.containsKey(PrismShortcutKeys.closeTab), false);
      // ⌘T is untouched, and the shared map still carries ⌘W for hosts that
      // can close a tab.
      expect(shortcuts.shortcuts.values, contains(isA<PrismNewTabIntent>()));
      expect(shortcuts.shortcuts.containsKey(PrismShortcutKeys.closeTab), false);

      // The exact matrix entry the workspace one-tab guard relies on: the
      // chord is gone from the workspace map. (DefaultTextEditingShortcuts
      // still maps ⌘W below it, so pressing the key here proves nothing —
      // that fall-through is exactly what macOS uses to reach AppKit.)
      expect(closes, 0);

      // With the flag on, the same chord reaches the callback.
      await tester.pumpWidget(
        MaterialApp(
          home: PrismShortcuts(
            actions: PrismShortcutActions(
              newChat: () {},
              closeTab: () => closes++,
              openSettings: () {},
              exportChat: () {},
              openCommandCenter: () {},
              focusSearch: () {},
              focusCommandSearch: () {},
              closeOverlay: () {},
              approveOldest: () {},
              denyOldest: () {},
            ),
            child: ColoredBox(color: PrismColors.background),
          ),
        ),
      );
      await _pressCloseTab(tester);
      expect(closes, 1);
    });
  });

  group('help and menu', () {
    test('«Сочетания клавиш» advertises ⌘W / Ctrl+W', () {
      final row = prismShortcutRows.firstWhere((row) => row.id == 'close_tab');
      expect(row.keys, '⌘W / Ctrl+W');
      expect(row.title, contains('вкладку'));
      // The row sits right after the tab-number switch, where a person looks.
      final ids = <String>[for (final row in prismShortcutRows) row.id];
      expect(ids.indexOf('close_tab'), ids.indexOf('select_tab') + 1);
    });

    test('the Window menu never gives two items the same ⌘W', () {
      final calls = <String>[];
      PrismAppMenuActions actions({required bool multiple}) =>
          PrismAppMenuActions(
            openAbout: () {},
            openSettings: () {},
            newChat: () {},
            openCommandCenter: () {},
            openTraining: () {},
            exportChat: () {},
            copySelection: () {},
            paste: () {},
            selectAll: () {},
            zoomIn: () {},
            zoomOut: () {},
            actualSize: () {},
            toggleSidebar: () {},
            focusComposer: () {},
            sidebarVisible: true,
            closeWindow: () => calls.add('window'),
            closeTab: () => calls.add('tab'),
            hasMultipleTabs: multiple,
            openFeedback: () {},
          );

      final several = buildPrismAppMenus(
        actions(multiple: true),
        includePlatformItems: false,
      );
      final single = buildPrismAppMenus(
        actions(multiple: false),
        includePlatformItems: false,
      );

      PlatformMenuItem wItem(List<PlatformMenuItem> menus) {
        final matches = menus
            .expand((menu) => (menu as PlatformMenu).menus)
            .whereType<PlatformMenuItem>()
            .where(
              (item) =>
                  item.shortcut != null &&
                  (item.shortcut! as SingleActivator).trigger ==
                      LogicalKeyboardKey.keyW,
            )
            .toList();
        expect(matches, hasLength(1), reason: 'exactly one ⌘W item');
        return matches.single;
      }

      final many = wItem(several);
      final one = wItem(single);
      expect(many.label, 'Закрыть вкладку');
      expect(one.label, 'Закрыть окно');

      many.onSelected?.call();
      one.onSelected?.call();
      expect(calls, <String>['tab', 'window']);
    });
  });
}