import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/prism_shortcuts.dart';
import 'package:prism_agent/ui/theme.dart';
import 'package:prism_agent/ui/widgets/chat_tabs.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

/// ⌘/Ctrl+T must open a new chat in a NEW TAB, not just another chat; ⌘N keeps
/// creating a plain new chat. The strip switches and closes tabs.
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
  // The launch may open the floating chat panel; close it so the taps reach
  // the workspace under it (0.1.11.7).
  await closeChatPanel(tester);
  return controller;
}

Future<void> _pressCommand(WidgetTester tester, LogicalKeyboardKey key) async {
  await tester.sendKeyDownEvent(LogicalKeyboardKey.metaLeft);
  await tester.sendKeyEvent(key);
  await tester.sendKeyUpEvent(LogicalKeyboardKey.metaLeft);
  await tester.pumpAndSettle();
}

/// The close control of the tab labelled [title] (drafts are all «Новый чат»).
Finder _closeOf(WidgetTester tester, String id) {
  return find.descendant(
    of: find.byKey(Key('chat_tab_$id')),
    matching: find.byIcon(Icons.close),
  );
}

void main() {
  testWidgets('⌘T adds a tab, a single tab stays hidden', (tester) async {
    final controller = await _pumpApp(tester);
    // One chat: no strip on screen.
    expect(find.byType(PrismTabStrip), findsOneWidget);
    expect(find.byKey(const Key('tab_strip')), findsNothing);

    final first = controller.activeSession.id;
    // The first tab is the launch draft; give it text so it is a real chat to
    // leave behind. ⌘T on a blank draft tab adopts it instead (0.1.11.7).
    controller.updateComposerText(first, 'Первый вопрос');
    await tester.pump();
    await _pressCommand(tester, LogicalKeyboardKey.keyT);

    expect(controller.openTabIds, hasLength(2));
    expect(controller.openTabIds.first, first);
    expect(controller.openTabIds.last, controller.activeSession.id);
    expect(controller.activeTabId, controller.activeSession.id);
    expect(find.byKey(const Key('tab_strip')), findsOneWidget);
    expect(find.byKey(Key('chat_tab_$first')), findsOneWidget);
    expect(
      find.byKey(Key('chat_tab_${controller.activeSession.id}')),
      findsOneWidget,
    );
  });

  testWidgets('empty delegate: ⌘N creates a chat without a tab verb', (
    tester,
  ) async {
    final controller = await _pumpApp(tester);
    final first = controller.activeSession.id;
    // Give the first draft some text so it is not a reusable blank draft.
    controller.updateComposerText(first, 'черновик');
    final before = ChatController(
      gateway: FakeGateway(modelIds: const <String>['model-a']),
      autoConnect: false,
    );
    addTearDown(before.dispose);

    await _pressCommand(tester, LogicalKeyboardKey.keyN);

    expect(controller.sessions, hasLength(2));
    expect(controller.activeSession.id, isNot(first));
    // ⌘N is still a plain new chat: the new chat joins the strip, which now
    // has to be visible because two chats are open.
    expect(controller.openTabIds, hasLength(2));
    expect(controller.openTabIds.last, controller.activeSession.id);
    expect(find.byKey(const Key('tab_strip')), findsOneWidget);
    expect(before.openTabIds, hasLength(1));
  });

  testWidgets('clicking a tab switches the active chat back', (tester) async {
    final controller = await _pumpApp(tester);
    final first = controller.activeSession.id;
    controller.activeSession.messages.add(
      ChatMessage(role: ChatRole.user, text: 'Первый чат'),
    );
    await tester.pump();
    await _pressCommand(tester, LogicalKeyboardKey.keyT);
    final second = controller.activeSession.id;
    expect(controller.activeSession.id, second);
    expect(controller.activeSession.messages, isEmpty);

    await tester.tap(find.byKey(Key('chat_tab_$first')));
    await tester.pumpAndSettle();

    expect(controller.activeSession.id, first);
    expect(controller.activeTabId, first);
    expect(controller.activeSession.messages.single.text, 'Первый чат');

    await tester.tap(find.byKey(Key('chat_tab_$second')));
    await tester.pumpAndSettle();
    expect(controller.activeSession.id, second);
  });

  testWidgets('closing a tab removes it and keeps the chat', (tester) async {
    final controller = await _pumpApp(tester);
    final first = controller.activeSession.id;
    // A blank draft tab would be adopted by ⌘T (0.1.11.7); give it text.
    controller.updateComposerText(first, 'Первый вопрос');
    await tester.pump();
    await _pressCommand(tester, LogicalKeyboardKey.keyT);
    final second = controller.activeSession.id;
    expect(controller.activeSession.id, second);

    await tester.tap(_closeOf(tester, second));
    await tester.pumpAndSettle();

    expect(controller.openTabIds, <String>[first]);
    expect(controller.activeTabId, first);
    expect(controller.activeSession.id, first);
    // Closing a tab is not deleting a chat: both chats still exist.
    expect(controller.sessions, hasLength(2));
    expect(find.byKey(const Key('tab_strip')), findsNothing);
    // The last remaining tab cannot be closed either — the strip stays honest.
    controller.closeTab(first);
    expect(controller.openTabIds, <String>[first]);
  });

  testWidgets('the strip «+» behaves like ⌘T', (tester) async {
    final controller = await _pumpApp(tester);
    controller.updateComposerText(controller.activeSession.id, 'Первый вопрос');
    await tester.pump();
    await _pressCommand(tester, LogicalKeyboardKey.keyT);
    // The tab ⌘T added is a blank draft and stays active, so «+» adopts it
    // rather than stacking a third tab (0.1.11.7); switch to the first chat.
    await tester.tap(
      find.byKey(Key('chat_tab_${controller.openTabIds.first}')),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('tab_strip_new')));
    await tester.pumpAndSettle();
    expect(controller.openTabIds, hasLength(3));
    expect(controller.activeTabId, controller.activeSession.id);
  });

  testWidgets('a blank draft tab is adopted, not duplicated (0.1.11.7)', (
    tester,
  ) async {
    final controller = await _pumpApp(tester);
    final first = controller.activeSession.id;
    expect(controller.activeSession.isDraft, isTrue);
    expect(controller.activeSession.messages, isEmpty);
    await _pressCommand(tester, LogicalKeyboardKey.keyN);
    expect(controller.openTabIds, <String>[first]);
    // ⌘T on the untouched draft tab: no third blank tab, the same one.
    await _pressCommand(tester, LogicalKeyboardKey.keyT);
    expect(controller.openTabIds, <String>[first]);
    expect(controller.sessions, hasLength(1));
    // Once it holds text, ⌘T makes a genuinely new tab next to it.
    controller.updateComposerText(first, 'черновик');
    await tester.pump();
    await _pressCommand(tester, LogicalKeyboardKey.keyT);
    expect(controller.openTabIds, hasLength(2));
    expect(controller.activeSession.id, isNot(first));
    // Switching back to the first tab keeps the original draft on screen.
    controller.selectTab(first);
    expect(controller.activeSession.id, first);
  });

  testWidgets('the «+» on a blank draft tab does not add a second one', (
    tester,
  ) async {
    final controller = await _pumpApp(tester);
    final first = controller.activeSession.id;
    // Two tabs are needed for the strip to show its «+»: a real chat, then
    // the blank draft ⌘T opened.
    controller.updateComposerText(first, 'Первый вопрос');
    await tester.pump();
    await _pressCommand(tester, LogicalKeyboardKey.keyT);
    final draft = controller.activeSession.id;
    expect(controller.openTabIds, <String>[first, draft]);
    await tester.tap(find.byKey(const Key('tab_strip_new')));
    await tester.pumpAndSettle();
    expect(controller.openTabIds, <String>[first, draft]);
    expect(controller.activeSession.id, draft);
    expect(controller.sessions, hasLength(2));
  });

  test('the ⌘T binding is its own intent, not a second «new chat»', () {
    for (final isMac in <bool>[true, false]) {
      final bindings = PrismShortcuts.bindingsFor(isMac);
      final t = PrismShortcutKeys.command(
        LogicalKeyboardKey.keyT,
        isMac: isMac,
      );
      final n = PrismShortcutKeys.command(
        LogicalKeyboardKey.keyN,
        isMac: isMac,
      );
      // The map's own activator instances are compared by chord, so look the
      // entry up by an equal chord instead of by object identity.
      Intent? intentFor(SingleActivator chord) {
        for (final entry in bindings.entries) {
          final key = entry.key as SingleActivator;
          if (key.trigger == chord.trigger &&
              key.meta == chord.meta &&
              key.control == chord.control &&
              key.shift == chord.shift &&
              key.alt == chord.alt) {
            return entry.value;
          }
        }
        return null;
      }

      expect(intentFor(t), isA<PrismNewTabIntent>());
      expect(intentFor(n), isA<PrismNewChatIntent>());
    }
  });

  testWidgets('a host without tabs falls back to a plain new chat', (
    tester,
  ) async {
    var newChat = 0;
    await tester.pumpWidget(
      MaterialApp(
        home: PrismShortcuts(
          actions: PrismShortcutActions(
            newChat: () => newChat++,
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
    await _pressCommand(tester, LogicalKeyboardKey.keyT);
    expect(newChat, 1);
  });

  test('newTab adds a tab, selectTab switches, closeTab removes', () async {
    final controller = ChatController(
      gateway: FakeGateway(modelIds: const <String>['model-a']),
      autoConnect: false,
    );
    addTearDown(controller.dispose);
    final first = controller.activeSession.id;
    expect(controller.openTabIds, <String>[first]);
    expect(controller.hasMultipleTabs, isFalse);

    // The launch chat is a blank draft; a real one before ⌘T, or the draft is
    // adopted instead of a second tab being made.
    controller.updateComposerText(first, 'Первый вопрос');
    await controller.newTab();
    final second = controller.activeSession.id;
    expect(controller.openTabIds, <String>[first, second]);
    expect(second, isNot(first));
    expect(controller.sessions, hasLength(2));

    // A plain newChat does not add a tab of its own on top of two open ones.
    controller.selectTab(first);
    expect(controller.activeSession.id, first);
    expect(controller.openTabIds, <String>[first, second]);

    controller.closeTab(first);
    expect(controller.openTabIds, <String>[second]);
    expect(controller.activeSession.id, second);
    // The chat is only closed as a tab, not deleted.
    expect(controller.sessions, hasLength(2));

    // The last tab stays.
    controller.closeTab(second);
    expect(controller.openTabIds, <String>[second]);
  });
}
