import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/theme.dart';

import 'support/fake_gateway.dart';

Map<String, dynamic> _row({
  required String id,
  required String title,
  String preview = '',
  int messageCount = 0,
}) {
  final now = DateTime(2026, 11, 19, 15).millisecondsSinceEpoch / 1000.0;
  return <String, dynamic>{
    'id': id,
    'title': title,
    'preview': preview,
    'started_at': now,
    'last_active': now,
    'message_count': messageCount,
    'source': 'prism',
  };
}

Future<void> _pumpApp(WidgetTester tester, ChatController controller) async {
  tester.view.physicalSize = const Size(1280, 820);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    MaterialApp(
      theme: buildPrismTheme(),
      home: ChatScreen(controller: controller),
    ),
  );
  await _settle(tester);
}

/// Bounded settle: a loading spinner is intentionally indeterminate, so a
/// plain `pumpAndSettle` would wait its ten-minute default and hide the cause.
Future<void> _settle(WidgetTester tester) async {
  await tester.pumpAndSettle(
    const Duration(milliseconds: 50),
    EnginePhase.sendSemanticsUpdate,
    const Duration(seconds: 5),
  );
}

String _composerText(WidgetTester tester) {
  final field = tester.widget<TextField>(
    find.byKey(const Key('composer_input')),
  );
  return field.controller?.text ?? '';
}

void main() {
  test('a new chat is a local draft, not a core session', () async {
    final gateway = FakeGateway(
      sessionRows: <Map<String, dynamic>>[
        _row(id: 's1', title: 'Сохранённый чат', messageCount: 2),
      ],
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();
    await pumpEventQueue();

    final listCallsBefore = gateway.sessionListCalls;
    final storedBefore = controller.sessions.where((s) => s.isStored).length;

    controller.newChat();

    final draft = controller.activeSession;
    expect(draft.isDraft, isTrue);
    expect(draft.isStored, isFalse);
    expect(draft.storedId, isNull);
    expect(draft.messages, isEmpty);
    expect(gateway.createCalls, 0);
    expect(gateway.deleteCalls, isEmpty);
    expect(gateway.sessionListCalls, listCallsBefore);
    expect(controller.sessions.where((s) => s.isStored).length, storedBefore);
    expect(gateway.sessionRows, hasLength(1));
  });

  test('pressing New Chat twice reuses the one empty draft', () async {
    final gateway = FakeGateway();
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();

    final draftId = controller.activeSession.id;
    controller.newChat();
    controller.newChat();

    expect(controller.sessions, hasLength(1));
    expect(controller.activeSession.id, draftId);
    expect(controller.activeSession.isDraft, isTrue);
    expect(gateway.createCalls, 0);
  });

  test('closing a draft leaves no row and no core record', () async {
    final gateway = FakeGateway(
      sessionRows: <Map<String, dynamic>>[
        _row(id: 's1', title: 'Сохранённый чат', messageCount: 2),
      ],
      sessionHistories: <String, List<Map<String, dynamic>>>{
        's1': <Map<String, dynamic>>[
          <String, dynamic>{'role': 'user', 'text': 'Старый вопрос'},
          <String, dynamic>{'role': 'assistant', 'text': 'Старый ответ'},
        ],
      },
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();
    await pumpEventQueue();

    controller.newChat();
    final draftId = controller.activeSession.id;
    controller.updateComposerText(draftId, 'Несохранённый текст');

    final closed = await controller.deleteChat(draftId);

    expect(closed, isTrue);
    expect(controller.sessions.any((s) => s.id == draftId), isFalse);
    expect(controller.sessions.any((s) => s.storedId == draftId), isFalse);
    expect(controller.composerTextFor(draftId), isEmpty);
    expect(gateway.createCalls, 0);
    expect(gateway.closeCalls, isEmpty);
    expect(gateway.deleteCalls, isEmpty);
    expect(gateway.sessionRows, hasLength(1));
  });

  test(
    'the first message creates a core session titled from that message',
    () async {
      final gateway = FakeGateway(sessionCreateAddsRow: true);
      final controller = ChatController(gateway: gateway, autoConnect: false);
      addTearDown(controller.dispose);
      await controller.connect();
      final draftId = controller.activeSession.id;

      await controller.sendMessage('Почини сборку CI');
      await pumpEventQueue();

      expect(gateway.createCalls, 1);
      expect(gateway.createdTitles.single, 'Почини сборку CI');
      expect(controller.activeSession.id, draftId);
      expect(controller.activeSession.isStored, isTrue);
      expect(controller.activeSession.storedId, 'stored-1');
      expect(controller.activeSession.title, 'Почини сборку CI');

      final saved = controller.sessions.where((s) => s.isStored).toList();
      expect(saved, hasLength(1));
      expect(saved.single.id, draftId);
      expect(saved.single.title, 'Почини сборку CI');
      expect(saved.single.preview, isNot('Черновик'));

      // From here it is an ordinary chat: rename goes to the core, not to a
      // client-only title.
      expect(await controller.renameChat(draftId, 'Сборка CI'), isTrue);
      expect(gateway.titleCalls.single['title'], 'Сборка CI');
      expect(controller.activeSession.title, 'Сборка CI');
    },
  );

  testWidgets('typed draft text survives switching to another chat', (
    tester,
  ) async {
    final gateway = FakeGateway(
      sessionRows: <Map<String, dynamic>>[
        _row(id: 's1', title: 'Сохранённый чат', messageCount: 2),
      ],
      sessionHistories: <String, List<Map<String, dynamic>>>{
        's1': <Map<String, dynamic>>[
          <String, dynamic>{'role': 'user', 'text': 'Старый вопрос'},
          <String, dynamic>{'role': 'assistant', 'text': 'Старый ответ'},
        ],
      },
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();
    await _pumpApp(tester, controller);

    controller.newChat();
    await _settle(tester);
    final draftId = controller.activeSession.id;

    await tester.enterText(
      find.byKey(const Key('composer_input')),
      'Черновик не должен потеряться',
    );
    await tester.pump();
    expect(
      controller.composerTextFor(draftId),
      'Черновик не должен потеряться',
    );

    await tester.tap(find.byKey(const Key('session_tile_stored-s1')));
    await _settle(tester);
    expect(controller.activeSession.storedId, 's1');
    expect(_composerText(tester), isEmpty);
    expect(
      controller.composerTextFor(draftId),
      'Черновик не должен потеряться',
    );

    await tester.tap(find.byKey(Key('session_tile_$draftId')));
    await _settle(tester);
    expect(controller.activeSession.id, draftId);
    expect(_composerText(tester), 'Черновик не должен потеряться');
  });

  testWidgets('the sidebar closes a draft without a delete dialog', (
    tester,
  ) async {
    final gateway = FakeGateway(
      sessionRows: <Map<String, dynamic>>[
        _row(id: 's1', title: 'Сохранённый чат', messageCount: 2),
      ],
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();
    await _pumpApp(tester, controller);

    controller.newChat();
    await _settle(tester);
    final draftId = controller.activeSession.id;

    await tester.tap(find.byKey(Key('session_menu_$draftId')));
    await _settle(tester);
    expect(find.text('Закрыть черновик'), findsOneWidget);
    await tester.tap(find.byKey(const Key('session_menu_delete')));
    await _settle(tester);

    expect(find.byKey(const Key('session_delete_dialog')), findsNothing);
    expect(find.byKey(Key('session_tile_$draftId')), findsNothing);
    expect(controller.sessions.any((s) => s.id == draftId), isFalse);
    expect(gateway.deleteCalls, isEmpty);
    expect(gateway.closeCalls, isEmpty);
    expect(gateway.createCalls, 0);
  });
}
