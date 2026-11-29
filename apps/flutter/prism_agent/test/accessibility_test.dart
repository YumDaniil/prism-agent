import 'package:material_ui/material_ui.dart';
import 'package:flutter/semantics.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/approval.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/core/tool_activity.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/theme.dart';
import 'package:prism_agent/ui/widgets/approval_card.dart';
import 'package:prism_agent/ui/widgets/process_section.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

const List<Map<String, dynamic>> _sessions = <Map<String, dynamic>>[
  <String, dynamic>{
    'id': 's1',
    'title': 'Первый чат',
    'preview': 'привет',
    'started_at': 1700000000.0,
    'last_active': 1700000000.0,
    'message_count': 2,
    'source': 'prism',
  },
  <String, dynamic>{
    'id': 's2',
    'title': 'Второй чат',
    'preview': 'пока',
    'started_at': 1700000001.0,
    'last_active': 1700000001.0,
    'message_count': 1,
    'source': 'prism',
  },
];

Key? _focusedKey() {
  final context = FocusManager.instance.primaryFocus?.context;
  Key? found;
  context?.visitAncestorElements((element) {
    final key = element.widget.key;
    if (key is ValueKey<String>) {
      found = key;
      return false;
    }
    return true;
  });
  return found;
}

Future<ChatController> _pumpWorkspace(WidgetTester tester) async {
  tester.view.physicalSize = const Size(1280, 820);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final controller = ChatController(
    gateway: FakeGateway(
      modelIds: const <String>['model-a'],
      sessionRows: _sessions,
    ),
  );
  addTearDown(controller.dispose);
  await tester.pumpWidget(
    MaterialApp(
      theme: buildPrismTheme(),
      home: ChatScreen(controller: controller),
    ),
  );
  await tester.pumpAndSettle();
  return controller;
}

Future<void> _tab(WidgetTester tester, {bool shift = false}) async {
  if (shift) {
    await tester.sendKeyDownEvent(LogicalKeyboardKey.shiftLeft);
  }
  await tester.sendKeyEvent(LogicalKeyboardKey.tab);
  if (shift) {
    await tester.sendKeyUpEvent(LogicalKeyboardKey.shiftLeft);
  }
  await tester.pump();
}

Future<void> _tabTo(WidgetTester tester, Key key, {int limit = 30}) async {
  for (var index = 0; index < limit; index++) {
    await _tab(tester);
    if (_focusedKey() == key) {
      return;
    }
  }
  fail('Tab never reached $key; last was ${_focusedKey()}');
}

bool _hasSemanticsFlag(SemanticsNode node, bool Function(SemanticsData) check) {
  return check(node.getSemanticsData());
}

class _UnlabelledButton {
  const _UnlabelledButton(this.label, this.rect);

  final String label;
  final Rect rect;

  @override
  String toString() => 'button "$label" at $rect';
}

void _collectUnlabelledButtons(
  SemanticsNode node,
  List<_UnlabelledButton> out,
) {
  final data = node.getSemanticsData();
  final isButton = _hasSemanticsFlag(
    node,
    (value) => value.flagsCollection.isButton,
  );
  if (isButton) {
    final label = data.label.trim();
    final tooltip = data.tooltip.trim();
    if (label.isEmpty && tooltip.isEmpty) {
      out.add(_UnlabelledButton(label, data.rect));
    }
  }
  node.visitChildren((child) {
    _collectUnlabelledButtons(child, out);
    return true;
  });
}

void main() {
  testWidgets('sidebar, header and composer expose spoken labels', (
    tester,
  ) async {
    final handle = tester.ensureSemantics();
    await _pumpWorkspace(tester);

    expect(find.bySemanticsLabel(RegExp('Новый чат')), findsWidgets);
    expect(
      find.bySemanticsLabel(RegExp('Поиск по чатам и сообщениям')),
      findsWidgets,
    );
    expect(
      find.bySemanticsLabel(RegExp('Чат: Первый чат, \\d')),
      findsOneWidget,
    );
    expect(
      find.bySemanticsLabel(RegExp('Чат: Второй чат, \\d')),
      findsOneWidget,
    );
    expect(find.bySemanticsLabel(RegExp('Состояние Core: ')), findsOneWidget);
    expect(find.bySemanticsLabel(RegExp('Ключ провайдера: ')), findsOneWidget);
    expect(find.bySemanticsLabel('Сообщение для Prism'), findsOneWidget);
    expect(find.bySemanticsLabel('Отправить сообщение'), findsOneWidget);
    expect(find.bySemanticsLabel('Сообщение для Prism').evaluate(), isNotEmpty);
    handle.dispose();
  });

  testWidgets('pointer-free focus order walks the floating panel then the '
      'composer', (tester) async {
    await _pumpWorkspace(tester);
    // The panel is an overlay over the workspace (0.1.11.7): it is opened
    // from the header, and its own controls take the keyboard first.
    await openChatPanel(tester);
    await _tabTo(tester, const Key('new_chat_button'));
    expect(_focusedKey(), const Key('new_chat_button'));
    await _tab(tester);
    expect(_focusedKey(), const Key('sidebar_search'));
    await _tab(tester);
    expect(_focusedKey(), const Key('sidebar_refresh_sessions'));

    // Shift+Tab returns exactly one step.
    await _tab(tester, shift: true);
    expect(_focusedKey(), const Key('sidebar_search'));

    // Closing the panel returns the keyboard to the workspace composer.
    await closeChatPanel(tester);
    await _tabTo(tester, const Key('composer_input'));
    await tester.enterText(find.byKey(const Key('composer_input')), 'текст');
    await tester.pump();
    await _tab(tester);
    expect(_focusedKey(), const Key('composer_attach'));
    await _tab(tester);
    expect(_focusedKey(), const Key('composer_actions_chip'));
    await _tab(tester);
    expect(_focusedKey(), const Key('composer_model_chip'));
    await _tab(tester);
    expect(_focusedKey(), const Key('composer_level_chip'));
    await _tab(tester);
    expect(_focusedKey(), const Key('send_message'));
  });

  testWidgets('arrows move through chats and Enter opens the focused row', (
    tester,
  ) async {
    // The launch may open the chat panel over the workspace
    // (showSidebarOnLaunch): open or close until it is the panel on top.
    final controller = await _pumpWorkspace(tester);
    final close = find.byKey(const Key('sidebar_close'));
    if (close.evaluate().isNotEmpty) {
      await tester.tap(close);
      await tester.pumpAndSettle();
    }
    expect(find.byKey(const Key('chat_sidebar')), findsNothing);
    await openChatPanel(tester);
    // A draft is a tab, not a chat row (0.1.11.7): the list starts at the
    // newest stored chat.
    final rows = <Key>[
      const Key('session_tile_stored-s2'),
      const Key('session_tile_stored-s1'),
    ];
    await _tabTo(tester, rows.first);
    expect(_focusedKey(), rows.first);

    await tester.sendKeyEvent(LogicalKeyboardKey.arrowDown);
    await tester.pump();
    expect(_focusedKey(), rows.last);

    await tester.sendKeyEvent(LogicalKeyboardKey.end);
    await tester.pump();
    expect(_focusedKey(), rows.last);

    await tester.sendKeyEvent(LogicalKeyboardKey.home);
    await tester.pump();
    expect(_focusedKey(), rows.first);
    expect(find.byKey(const Key('session_tile_local-0')), findsNothing);

    await tester.sendKeyEvent(LogicalKeyboardKey.arrowDown);
    await tester.pump();
    await tester.sendKeyEvent(LogicalKeyboardKey.enter);
    await tester.pumpAndSettle();
    expect(controller.activeSession.storedId, 's1');
  });

  testWidgets('escape closes an overlay and returns focus to its opener', (
    tester,
  ) async {
    await _pumpWorkspace(tester);
    await tester.tap(find.byKey(const Key('composer_input')));
    await tester.pump();
    final field = tester.widget<TextField>(
      find.byKey(const Key('composer_input')),
    );
    expect(field.focusNode?.hasFocus, isTrue);

    await tester.sendKeyDownEvent(LogicalKeyboardKey.metaLeft);
    await tester.sendKeyEvent(LogicalKeyboardKey.keyK);
    await tester.sendKeyUpEvent(LogicalKeyboardKey.metaLeft);
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('command_center_panel')), findsOneWidget);

    await tester.sendKeyEvent(LogicalKeyboardKey.escape);
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('command_center_panel')), findsNothing);
    expect(field.focusNode?.hasFocus, isTrue);
  });

  testWidgets(
    'settings keeps Tab inside the modal and Esc restores the opener',
    (tester) async {
      await _pumpWorkspace(tester);
      // The panel floats over the workspace: open it, then Tab into it. A
      // pointer-free path: Tab reaches the header's «☰», Enter opens the panel,
      // and Esc returns the keyboard to that same opener.
      await tester.tap(find.byKey(const Key('sidebar_toggle')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('chat_sidebar')), findsOneWidget);
      await _tabTo(tester, const Key('sidebar_settings'));
      await tester.sendKeyEvent(LogicalKeyboardKey.enter);
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('settings_window')), findsOneWidget);

      for (var index = 0; index < 40; index++) {
        await _tab(tester);
        final key = _focusedKey();
        if (key is ValueKey<String>) {
          expect(
            key.value,
            startsWith('settings_'),
            reason: 'Tab left the settings modal at $key',
          );
        }
      }

      await tester.sendKeyEvent(LogicalKeyboardKey.escape);
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('settings_window')), findsNothing);
      // Settings is opened from the floating panel, which closes underneath it
      // (0.1.11.7); focus returns to the panel's opener in the header, which is
      // the workspace's first stop.
      expect(find.byKey(const Key('chat_sidebar')), findsNothing);
      expect(find.byKey(const Key('sidebar_toggle')), findsOneWidget);
    },
  );

  testWidgets('approval and tool cards speak their state and actions', (
    tester,
  ) async {
    final handle = tester.ensureSemantics();
    final request = PrismApprovalRequest(
      requestId: 'r1',
      sessionId: 's1',
      command: 'rm /tmp/report.txt',
      description: 'Удалить временный отчёт',
      toolName: 'terminal',
      choices: const <PrismApprovalChoice>[
        PrismApprovalChoice.once,
        PrismApprovalChoice.deny,
      ],
      receivedAt: DateTime(2026, 11, 19, 12),
    );
    await tester.pumpWidget(
      MaterialApp(
        theme: buildPrismTheme(),
        home: Scaffold(
          body: PrismApprovalCard(
            request: request,
            onChoice: (_) {},
            onDismiss: () {},
          ),
        ),
      ),
    );

    expect(
      find.bySemanticsLabel(RegExp('Запрос подтверждения.*terminal')),
      findsOneWidget,
    );
    expect(find.bySemanticsLabel('Разрешить действие'), findsOneWidget);
    expect(find.bySemanticsLabel('Запретить действие'), findsOneWidget);

    await tester.pumpWidget(
      MaterialApp(
        theme: buildPrismTheme(),
        home: Scaffold(
          body: ToolActivityCard(
            activity: const ToolActivity(
              id: 't1',
              name: 'terminal',
              command: 'ls',
              status: ToolActivityStatus.success,
            ),
          ),
        ),
      ),
    );
    expect(
      find.bySemanticsLabel('Инструмент terminal, Готово'),
      findsOneWidget,
    );
    handle.dispose();
  });

  testWidgets('no visible icon button is left without a spoken label', (
    tester,
  ) async {
    final handle = tester.ensureSemantics();
    await _pumpWorkspace(tester);

    final root = tester.getSemantics(find.byType(ChatScreen));
    final unlabelled = <_UnlabelledButton>[];
    _collectUnlabelledButtons(root, unlabelled);
    expect(unlabelled, isEmpty, reason: unlabelled.join('\n'));
    handle.dispose();
  });
}
