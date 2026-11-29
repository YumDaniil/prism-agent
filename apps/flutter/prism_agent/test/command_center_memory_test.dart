import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/theme.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

Map<String, dynamic> _entry({
  required int id,
  required String text,
  String sessionId = 'chat-1',
  double createdAt = 1763000000,
  bool pinned = false,
  String kind = 'turn',
}) {
  return <String, dynamic>{
    'id': id,
    'session_id': sessionId,
    'kind': kind,
    'role': 'user+assistant',
    'text': text,
    'created_at': createdAt,
    'pinned': pinned,
  };
}

Future<FakeGateway> _openMemory(
  WidgetTester tester, {
  List<Map<String, dynamic>> entries = const <Map<String, dynamic>>[],
  int size = 0,
  bool canPin = true,
  bool missing = false,
  bool pinMissing = false,
}) async {
  tester.view.physicalSize = const Size(1280, 820);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);

  final gateway = FakeGateway(
    memoryEntries: entries,
    memoryDatabaseSizeBytes: size,
    memoryDatabaseExists: entries.isNotEmpty,
    memoryCanPin: canPin,
    memoryMissing: missing,
    memoryPinMissing: pinMissing,
  );
  final controller = ChatController(gateway: gateway, autoConnect: false);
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
  await controller.connect();
  await tester.pumpAndSettle();

  await tester.sendKeyDownEvent(LogicalKeyboardKey.metaLeft);
  await tester.sendKeyEvent(LogicalKeyboardKey.period);
  await tester.sendKeyUpEvent(LogicalKeyboardKey.metaLeft);
  await tester.pumpAndSettle();
  await tester.tap(find.byKey(const Key('command_center_nav_memory')));
  await tester.pumpAndSettle();
  return gateway;
}

String _textOf(WidgetTester tester, String key) {
  return tester.widget<Text>(find.byKey(Key(key))).data!;
}

void main() {
  testWidgets('memory shows counters and the latest entries from the core', (
    tester,
  ) async {
    await _openMemory(
      tester,
      entries: <Map<String, dynamic>>[
        _entry(id: 1, text: 'Пользователь: проект Prism | Ассистент: готово.'),
        _entry(
          id: 2,
          text: 'Пользователь: как работает память? | Ассистент: через SQLite.',
          sessionId: 'chat-2',
          createdAt: 1763000100,
          pinned: true,
        ),
      ],
      size: 1536,
    );

    expect(_textOf(tester, 'memory_total_entries'), '2');
    expect(_textOf(tester, 'memory_session_count'), '2');
    expect(_textOf(tester, 'memory_database_size'), '1,5 КБ');
    expect(find.byKey(const Key('memory_text_1')), findsOneWidget);
    expect(find.byKey(const Key('memory_text_2')), findsOneWidget);
    expect(find.text('закреплено'), findsOneWidget);
    expect(find.byKey(const Key('command_center_memory_empty')), findsNothing);
  });

  testWidgets('search asks the core for words and highlights matches', (
    tester,
  ) async {
    final gateway = await _openMemory(
      tester,
      entries: <Map<String, dynamic>>[
        _entry(id: 1, text: 'Пользователь: проект Prism | Ассистент: готово.'),
        _entry(id: 2, text: 'Пользователь: рецепт борща | Ассистент: свёкла.'),
      ],
    );

    await tester.enterText(
      find.byKey(const Key('command_center_search')),
      'проект',
    );
    await tester.pumpAndSettle();

    expect(gateway.memorySnapshotCalls.last['query'], 'проект');
    expect(find.byKey(const Key('memory_text_1')), findsOneWidget);
    expect(find.byKey(const Key('memory_text_2')), findsNothing);

    final text = tester.widget<Text>(find.byKey(const Key('memory_text_1')));
    final span = text.textSpan! as TextSpan;
    final highlighted = span.children!
        .whereType<TextSpan>()
        .where((child) => child.style?.backgroundColor != null)
        .toList();
    expect(highlighted, hasLength(1));
    expect(highlighted.single.text, 'проект');
  });

  testWidgets('search with no matches shows an honest empty result', (
    tester,
  ) async {
    await _openMemory(
      tester,
      entries: <Map<String, dynamic>>[
        _entry(id: 1, text: 'Пользователь: проект Prism.'),
      ],
    );

    await tester.enterText(
      find.byKey(const Key('command_center_search')),
      'вертолёт',
    );
    await tester.pumpAndSettle();

    expect(
      find.byKey(const Key('command_center_memory_no_results')),
      findsOneWidget,
    );
    expect(find.textContaining('По запросу «вертолёт»'), findsOneWidget);
    expect(find.byKey(const Key('memory_text_1')), findsNothing);
  });

  testWidgets('pin toggles through the core and updates the row', (
    tester,
  ) async {
    final gateway = await _openMemory(
      tester,
      entries: <Map<String, dynamic>>[
        _entry(id: 1, text: 'Пользователь: проект Prism.'),
      ],
    );

    await tester.tap(find.byKey(const Key('memory_pin_1')));
    await tester.pumpAndSettle();

    expect(gateway.memoryPinCalls.single, <String, dynamic>{
      'id': 1,
      'pinned': true,
    });
    expect(
      find.descendant(
        of: find.byKey(const Key('memory_pin_1')),
        matching: find.text('Открепить'),
      ),
      findsOneWidget,
    );
    expect(find.text('закреплено'), findsOneWidget);

    await tester.tap(find.byKey(const Key('memory_pin_1')));
    await tester.pumpAndSettle();

    expect(gateway.memoryPinCalls.last, <String, dynamic>{
      'id': 1,
      'pinned': false,
    });
    expect(
      find.descendant(
        of: find.byKey(const Key('memory_pin_1')),
        matching: find.text('Закрепить'),
      ),
      findsOneWidget,
    );
    expect(find.text('закреплено'), findsNothing);
  });

  testWidgets('a core without pin support is explicitly read-only', (
    tester,
  ) async {
    await _openMemory(
      tester,
      entries: <Map<String, dynamic>>[
        _entry(id: 1, text: 'Пользователь: проект Prism.'),
      ],
      canPin: false,
    );

    expect(find.byKey(const Key('memory_read_only')), findsOneWidget);
    expect(find.byKey(const Key('memory_pin_1')), findsNothing);
    expect(find.byKey(const Key('memory_delete_1')), findsOneWidget);
  });

  testWidgets('a rejected pin keeps the list and explains read-only', (
    tester,
  ) async {
    await _openMemory(
      tester,
      entries: <Map<String, dynamic>>[
        _entry(id: 1, text: 'Пользователь: проект Prism.'),
      ],
      pinMissing: true,
    );

    await tester.tap(find.byKey(const Key('memory_pin_1')));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('memory_action_error')), findsOneWidget);
    expect(find.byKey(const Key('memory_read_only')), findsOneWidget);
    expect(find.byKey(const Key('memory_text_1')), findsOneWidget);
    expect(find.byKey(const Key('memory_pin_1')), findsNothing);
  });

  testWidgets('delete asks once and removes only the chosen entry', (
    tester,
  ) async {
    final gateway = await _openMemory(
      tester,
      entries: <Map<String, dynamic>>[
        _entry(id: 1, text: 'Пользователь: проект Prism.'),
        _entry(id: 2, text: 'Пользователь: рецепт борща.'),
      ],
    );

    await tester.tap(find.byKey(const Key('memory_delete_1')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('memory_delete_dialog')), findsOneWidget);

    await tester.tap(find.byKey(const Key('memory_delete_confirm')));
    await tester.pumpAndSettle();

    expect(gateway.memoryDeleteCalls.single, <String, dynamic>{'id': 1});
    expect(find.byKey(const Key('memory_text_1')), findsNothing);
    expect(find.byKey(const Key('memory_text_2')), findsOneWidget);
    expect(find.text('Запись удалена из памяти.'), findsOneWidget);
  });

  testWidgets('clear requires two confirmations and sends confirm=true', (
    tester,
  ) async {
    final gateway = await _openMemory(
      tester,
      entries: <Map<String, dynamic>>[
        _entry(id: 1, text: 'Пользователь: проект Prism.'),
        _entry(id: 2, text: 'Пользователь: рецепт борща.', sessionId: 'chat-2'),
      ],
    );

    await tester.tap(find.byKey(const Key('memory_clear_button')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('memory_clear_dialog')), findsOneWidget);
    expect(find.textContaining('резервной копии нет'), findsOneWidget);

    await tester.tap(find.byKey(const Key('memory_clear_continue')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('memory_clear_final_dialog')), findsOneWidget);
    expect(find.textContaining('Восстановить их будет нельзя'), findsOneWidget);

    await tester.tap(find.byKey(const Key('memory_clear_final_confirm')));
    await tester.pumpAndSettle();

    expect(gateway.memoryClearCalls.single, <String, dynamic>{'confirm': true});
    expect(
      find.byKey(const Key('command_center_memory_empty')),
      findsOneWidget,
    );
    expect(find.text('Память очищена: удалено записей — 2.'), findsOneWidget);
  });

  testWidgets('cancelling the first clear dialog sends nothing', (
    tester,
  ) async {
    final gateway = await _openMemory(
      tester,
      entries: <Map<String, dynamic>>[
        _entry(id: 1, text: 'Пользователь: проект Prism.'),
      ],
    );

    await tester.tap(find.byKey(const Key('memory_clear_button')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('memory_clear_cancel')));
    await tester.pumpAndSettle();

    expect(gateway.memoryClearCalls, isEmpty);
    expect(find.byKey(const Key('memory_text_1')), findsOneWidget);
  });

  testWidgets('an empty memory uses an honest empty state', (tester) async {
    await _openMemory(tester);

    expect(_textOf(tester, 'memory_total_entries'), '0');
    expect(_textOf(tester, 'memory_session_count'), '0');
    expect(_textOf(tester, 'memory_database_size'), '0 Б');
    expect(
      find.byKey(const Key('command_center_memory_empty')),
      findsOneWidget,
    );
    expect(find.textContaining('Файл ещё не создан'), findsOneWidget);
  });

  testWidgets('a missing core method is an error, not invented counters', (
    tester,
  ) async {
    await _openMemory(tester, missing: true);

    expect(
      find.byKey(const Key('command_center_memory_error')),
      findsOneWidget,
    );
    expect(find.textContaining('prism.memory.snapshot'), findsOneWidget);
    expect(find.byKey(const Key('memory_total_entries')), findsNothing);
  });
}
