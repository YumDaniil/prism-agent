import 'dart:async';

import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/theme.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

DateTime _at(DateTime now, int daysAgo, {int hour = 12}) {
  final day = now.subtract(Duration(days: daysAgo));
  return DateTime(day.year, day.month, day.day, hour);
}

double _epoch(DateTime time) => time.millisecondsSinceEpoch / 1000.0;

Map<String, dynamic> _sessionRow({
  required String id,
  required String title,
  required DateTime startedAt,
  required DateTime lastActive,
  String preview = '',
  int messageCount = 0,
}) {
  return <String, dynamic>{
    'id': id,
    'title': title,
    'preview': preview,
    'started_at': _epoch(startedAt),
    'last_active': _epoch(lastActive),
    'message_count': messageCount,
    'source': 'prism',
  };
}

final List<Map<String, dynamic>> _history = <Map<String, dynamic>>[
  <String, dynamic>{
    'role': 'user',
    'text': 'Разбери лог\n@image:/tmp/screenshot.png',
    'timestamp': 1700000000.0,
  },
  <String, dynamic>{
    'role': 'assistant',
    'text': '',
    'reasoning': 'Сначала читаю журнал и ищу первую ошибку.',
  },
  <String, dynamic>{
    'role': 'tool',
    'name': 'read_file',
    'context': '{"path": "/tmp/build.log"}',
    'args': <String, dynamic>{'path': '/tmp/build.log'},
  },
  <String, dynamic>{
    'role': 'assistant',
    'text': 'Причина — **таймаут** сборки. Увеличьте лимит.',
    'reasoning': 'Ошибка повторяется на шаге линковки.',
    'timestamp': 1700000010.0,
  },
];

Future<void> _pumpApp(
  WidgetTester tester,
  ChatController controller, {
  bool settle = true,
}) async {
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
  if (settle) {
    await tester.pumpAndSettle();
  } else {
    await tester.pump();
  }
}

/// Keeps the launch selection on the draft, so a test can open a stored chat
/// explicitly instead of racing the automatic newest-chat restore.
void _pinDraft(ChatController controller) {
  controller.activeSession.messages.add(
    ChatMessage(role: ChatRole.user, text: 'черновик'),
  );
}

void main() {
  test('grouping uses last activity: Сегодня, Вчера, Ранее', () {
    final now = DateTime(2026, 11, 19, 15);
    final sessions = <ChatSession>[
      ChatSession(id: 'a', title: 'Сегодня', lastActive: _at(now, 0, hour: 9)),
      ChatSession(
        id: 'b',
        title: 'Вчера',
        lastActive: now.subtract(const Duration(days: 1, hours: 3)),
      ),
      ChatSession(
        id: 'c',
        title: 'Ранее',
        lastActive: now.subtract(const Duration(days: 9)),
      ),
      ChatSession(
        id: 'd',
        title: 'Тоже сегодня',
        lastActive: _at(now, 0, hour: 14),
      ),
    ];

    final groups = groupSessionsByDate(sessions, now: now);

    expect(groups.map((group) => group.label), <String>[
      'Сегодня',
      'Вчера',
      'Ранее',
    ]);
    expect(groups[0].sessions.map((session) => session.id), <String>['d', 'a']);
    expect(groups[1].sessions.map((session) => session.id), <String>['b']);
    expect(groups[2].sessions.map((session) => session.id), <String>['c']);
  });

  test('session.list fills the chat list with core rows', () async {
    final now = DateTime(2026, 11, 19, 15);
    final gateway = FakeGateway(
      sessionRows: <Map<String, dynamic>>[
        _sessionRow(
          id: 's1',
          title: 'Разбор CI',
          startedAt: _at(now, 0, hour: 9),
          lastActive: _at(now, 0, hour: 10),
          preview: 'Сборка падает на линковке',
          messageCount: 4,
        ),
        _sessionRow(
          id: 's2',
          title: 'Старый чат',
          startedAt: _at(now, 3),
          lastActive: _at(now, 1, hour: 18),
          messageCount: 2,
        ),
      ],
    );
    final controller = ChatController(
      gateway: gateway,
      autoConnect: false,
      clock: () => now,
    );
    addTearDown(controller.dispose);
    _pinDraft(controller);

    await controller.connect();
    await pumpEventQueue();

    final stored = controller.sessions.where((session) => session.isStored);
    expect(stored.map((session) => session.storedId), <String>['s1', 's2']);
    expect(stored.first.title, 'Разбор CI');
    expect(stored.first.preview, 'Сборка падает на линковке');
    expect(stored.first.displayMessageCount, 4);
    expect(gateway.sessionListCalls, 1);
    expect(controller.sessionsLoaded, isTrue);
    expect(controller.sessionListError, isNull);

    final groups = groupSessionsByDate(stored.toList(), now: now);
    expect(groups.map((group) => group.label), <String>['Сегодня', 'Вчера']);
  });

  test(
    'opening a stored chat replays text, reasoning, process and attachments',
    () async {
      final now = DateTime(2026, 11, 19, 15);
      final gateway = FakeGateway(
        sessionRows: <Map<String, dynamic>>[
          _sessionRow(
            id: 's1',
            title: 'Разбор лога',
            startedAt: _at(now, 0, hour: 9),
            lastActive: _at(now, 0, hour: 10),
            messageCount: 4,
          ),
        ],
        sessionHistories: <String, List<Map<String, dynamic>>>{'s1': _history},
      );
      final controller = ChatController(
        gateway: gateway,
        autoConnect: false,
        clock: () => now,
      );
      addTearDown(controller.dispose);
      _pinDraft(controller);
      await controller.connect();

      await controller.openSession('stored-s1');

      expect(gateway.resumeCalls, hasLength(1));
      expect(gateway.resumeCalls.single['session_id'], 's1');
      expect(gateway.resumeCalls.single['defer_history'], isFalse);
      final session = controller.activeSession;
      expect(session.storedId, 's1');
      expect(session.runtimeId, 'runtime-s1');
      expect(session.messages, hasLength(2));

      final user = session.messages.first;
      expect(user.role, ChatRole.user);
      expect(user.text, 'Разбери лог');
      expect(user.attachments, hasLength(1));
      expect(user.attachments.single.path, '/tmp/screenshot.png');
      expect(user.attachments.single.filename, 'screenshot.png');
      expect(user.attachments.single.isImage, isTrue);

      final assistant = session.messages.last;
      expect(assistant.role, ChatRole.assistant);
      expect(assistant.text, contains('**таймаут**'));
      expect(assistant.reasoning, contains('Сначала читаю журнал'));
      expect(assistant.reasoning, contains('Ошибка повторяется'));
      expect(assistant.process.activities, hasLength(1));
      final activity = assistant.process.activities.single;
      expect(activity.name, 'read_file');
      expect(activity.historical, isTrue);
      expect(activity.arguments, contains('/tmp/build.log'));
      expect(activity.result, isNull);
      expect(session.historyError, isNull);
    },
  );

  test('provider-shaped reasoning_details are replayed as one block', () {
    final messages = parseSessionHistory(<Map<String, dynamic>>[
      <String, dynamic>{'role': 'user', 'text': 'Почему?'},
      <String, dynamic>{
        'role': 'assistant',
        'text': 'Потому что.',
        'reasoning_details': <Map<String, dynamic>>[
          <String, dynamic>{'text': 'Шаг один.'},
          <String, dynamic>{'content': 'Шаг два.'},
        ],
      },
    ]);

    expect(messages.last.reasoning, 'Шаг один.\n\nШаг два.');
    expect(messages.last.process.activities, isEmpty);
  });

  test('Prism provider-content attachments become chips, never raw base64', () {
    final messages = parseSessionHistory(<Map<String, dynamic>>[
      <String, dynamic>{
        'role': 'user',
        'text':
            'Смотри схему\n[Image attachment: diagram.png]\n'
            'data:image/png;base64,AAAABBBBCCCC',
      },
      <String, dynamic>{
        'role': 'user',
        'text': 'И лог\n[Text attachment: build.log]\nline one',
      },
    ]);

    expect(messages, hasLength(2));
    expect(messages[0].text, 'Смотри схему');
    expect(messages[0].attachments.single.filename, 'diagram.png');
    expect(messages[0].attachments.single.isImage, isTrue);
    expect(messages[0].text, isNot(contains('base64')));
    expect(messages[1].text, contains('line one'));
    expect(messages[1].attachments.single.filename, 'build.log');
  });

  test('switching chats keeps each transcript in memory', () async {
    final now = DateTime(2026, 11, 19, 15);
    final gateway = FakeGateway(
      sessionRows: <Map<String, dynamic>>[
        _sessionRow(
          id: 's1',
          title: 'Первый',
          startedAt: _at(now, 0, hour: 9),
          lastActive: _at(now, 0, hour: 10),
        ),
        _sessionRow(
          id: 's2',
          title: 'Второй',
          startedAt: _at(now, 1),
          lastActive: _at(now, 1, hour: 18),
        ),
      ],
      sessionHistories: <String, List<Map<String, dynamic>>>{
        's1': <Map<String, dynamic>>[
          <String, dynamic>{'role': 'user', 'text': 'Вопрос первого'},
          <String, dynamic>{'role': 'assistant', 'text': 'Ответ первого'},
        ],
        's2': <Map<String, dynamic>>[
          <String, dynamic>{'role': 'user', 'text': 'Вопрос второго'},
          <String, dynamic>{'role': 'assistant', 'text': 'Ответ второго'},
        ],
      },
    );
    final controller = ChatController(
      gateway: gateway,
      autoConnect: false,
      clock: () => now,
    );
    addTearDown(controller.dispose);
    _pinDraft(controller);
    await controller.connect();

    await controller.openSession('stored-s1');
    final firstId = controller.activeSession.id;
    expect(controller.activeSession.messages.first.text, 'Вопрос первого');
    await controller.openSession('stored-s2');
    expect(controller.activeSession.messages.first.text, 'Вопрос второго');

    await controller.openSession(firstId);
    expect(controller.activeSession.messages.first.text, 'Вопрос первого');
    expect(controller.activeSession.messages.last.text, 'Ответ первого');
    // The second visit reuses the loaded transcript: exactly one read per chat.
    expect(gateway.resumeCalls, hasLength(2));
    expect(gateway.historyCalls, isEmpty);
  });

  test('rename writes through the core, live or stored', () async {
    final now = DateTime(2026, 11, 19, 15);
    final gateway = FakeGateway(
      sessionRows: <Map<String, dynamic>>[
        _sessionRow(
          id: 's1',
          title: 'Старое имя',
          startedAt: _at(now, 0, hour: 9),
          lastActive: _at(now, 0, hour: 10),
        ),
      ],
      sessionHistories: <String, List<Map<String, dynamic>>>{
        's1': <Map<String, dynamic>>[
          <String, dynamic>{'role': 'user', 'text': 'Привет'},
        ],
      },
    );
    final controller = ChatController(
      gateway: gateway,
      autoConnect: false,
      clock: () => now,
    );
    addTearDown(controller.dispose);
    _pinDraft(controller);
    await controller.connect();

    expect(await controller.renameChat('stored-s1', 'Новое имя'), isTrue);
    expect(gateway.titleCalls.single['method'], 'prism.session.title');
    expect(
      controller.sessions.firstWhere((s) => s.storedId == 's1').title,
      'Новое имя',
    );

    await controller.openSession('stored-s1');
    expect(await controller.renameChat('stored-s1', 'Ещё имя'), isTrue);
    expect(gateway.titleCalls.last['method'], 'session.title');
    expect(gateway.titleCalls.last['session_id'], 'runtime-s1');
    expect(controller.activeSession.title, 'Ещё имя');
  });

  test(
    'delete closes the live runtime, deletes the row and verifies it',
    () async {
      final now = DateTime(2026, 11, 19, 15);
      final gateway = FakeGateway(
        sessionRows: <Map<String, dynamic>>[
          _sessionRow(
            id: 's1',
            title: 'Удаляемый',
            startedAt: _at(now, 0, hour: 9),
            lastActive: _at(now, 0, hour: 10),
          ),
        ],
        sessionHistories: <String, List<Map<String, dynamic>>>{
          's1': <Map<String, dynamic>>[
            <String, dynamic>{'role': 'user', 'text': 'Удали меня'},
          ],
        },
      );
      final controller = ChatController(
        gateway: gateway,
        autoConnect: false,
        clock: () => now,
      );
      addTearDown(controller.dispose);
      _pinDraft(controller);
      await controller.connect();
      await controller.openSession('stored-s1');

      expect(await controller.deleteChat('stored-s1'), isTrue);

      expect(gateway.closeCalls.single['session_id'], 'runtime-s1');
      expect(gateway.deleteCalls.single['session_id'], 's1');
      expect(controller.sessions.where((s) => s.isStored), isEmpty);
      expect(controller.sessionActionError, isNull);
    },
  );

  test('sending in a stored chat resumes instead of forking, and a late history read cannot wipe it', () async {
    final now = DateTime(2026, 11, 19, 15);
    final gate = Completer<void>();
    final gateway = FakeGateway(
      sessionRows: <Map<String, dynamic>>[
        _sessionRow(
          id: 's1',
          title: 'Сохранённый',
          startedAt: _at(now, 0, hour: 9),
          lastActive: _at(now, 0, hour: 10),
        ),
      ],
      sessionHistories: <String, List<Map<String, dynamic>>>{
        's1': <Map<String, dynamic>>[
          <String, dynamic>{'role': 'user', 'text': 'Старый вопрос'},
          <String, dynamic>{'role': 'assistant', 'text': 'Старый ответ'},
        ],
      },
      resumeGate: gate.future,
    );
    final controller = ChatController(
      gateway: gateway,
      autoConnect: false,
      clock: () => now,
    );
    addTearDown(controller.dispose);
    _pinDraft(controller);
    await controller.connect();

    final opening = controller.openSession('stored-s1');
    await pumpEventQueue();
    expect(controller.activeSession.historyLoading, isTrue);

    final turn = controller.sendMessage('Новый вопрос');
    await pumpEventQueue();
    gate.complete();
    await opening;
    await turn;
    await pumpEventQueue();

    expect(gateway.createCalls, 0);
    expect(controller.activeSession.storedId, 's1');
    expect(
      controller.activeSession.messages.map((message) => message.text),
      <String>['Новый вопрос', 'Ответ ядра'],
    );
    expect(controller.activeSession.historyError, isNull);
  });

  test('a finished turn refreshes the core session list', () async {
    final gateway = FakeGateway();
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();
    expect(gateway.sessionListCalls, 1);

    await controller.sendMessage('Проверка обновления');
    await pumpEventQueue();

    expect(gateway.sessionListCalls, greaterThanOrEqualTo(2));
  });

  testWidgets('sidebar shows the date groups and filters by title', (
    tester,
  ) async {
    final now = DateTime(2026, 11, 19, 15);
    final gateway = FakeGateway(
      sessionRows: <Map<String, dynamic>>[
        _sessionRow(
          id: 's1',
          title: 'Отчёт по CI',
          startedAt: _at(now, 0, hour: 9),
          lastActive: _at(now, 0, hour: 10),
        ),
        _sessionRow(
          id: 's2',
          title: 'Старая сборка',
          startedAt: _at(now, 4),
          lastActive: _at(now, 4, hour: 11),
        ),
      ],
    );
    final controller = ChatController(
      gateway: gateway,
      autoConnect: false,
      clock: () => now,
    );
    addTearDown(controller.dispose);
    _pinDraft(controller);
    await controller.connect();
    await _pumpApp(tester, controller);

    expect(find.text('СЕГОДНЯ'), findsOneWidget);
    expect(find.text('РАНЕЕ'), findsOneWidget);
    expect(find.byKey(const Key('session_tile_stored-s1')), findsOneWidget);
    expect(find.byKey(const Key('session_tile_stored-s2')), findsOneWidget);

    await openChatPanel(tester);
    await tester.enterText(find.byKey(const Key('sidebar_search')), 'отчёт');
    await tester.pump();

    expect(find.byKey(const Key('session_tile_stored-s1')), findsOneWidget);
    expect(find.byKey(const Key('session_tile_stored-s2')), findsNothing);
    expect(find.text('Сессии не найдены'), findsNothing);
  });

  testWidgets('sidebar reports loading and an honest empty core list', (
    tester,
  ) async {
    final gate = Completer<void>();
    final gateway = FakeGateway(sessionListGate: gate.future);
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);

    unawaited(controller.connect());
    await _pumpApp(tester, controller, settle: false);
    expect(find.byKey(const Key('session_list_loading')), findsOneWidget);
    expect(find.text('Загрузка сеансов…'), findsOneWidget);

    gate.complete();
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('session_list_loading')), findsNothing);
    expect(find.byKey(const Key('session_list_empty')), findsOneWidget);
    expect(find.text('Нет сохранённых сеансов'), findsOneWidget);
  });

  testWidgets('rename dialog writes the new title', (tester) async {
    final now = DateTime(2026, 11, 19, 15);
    final gateway = FakeGateway(
      sessionRows: <Map<String, dynamic>>[
        _sessionRow(
          id: 's1',
          title: 'Старое имя',
          startedAt: _at(now, 0, hour: 9),
          lastActive: _at(now, 0, hour: 10),
        ),
      ],
    );
    final controller = ChatController(
      gateway: gateway,
      autoConnect: false,
      clock: () => now,
    );
    addTearDown(controller.dispose);
    _pinDraft(controller);
    await controller.connect();
    await _pumpApp(tester, controller);

    await tester.tap(find.byKey(const Key('session_menu_stored-s1')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('session_menu_rename')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('session_rename_dialog')), findsOneWidget);

    await tester.enterText(
      find.byKey(const Key('session_rename_field')),
      'Новое имя',
    );
    await tester.tap(find.byKey(const Key('session_rename_confirm')));
    await tester.pumpAndSettle();

    expect(
      controller.sessions.firstWhere((s) => s.storedId == 's1').title,
      'Новое имя',
    );
    expect(find.text('Новое имя'), findsOneWidget);
  });

  testWidgets('delete asks for confirmation before touching the core', (
    tester,
  ) async {
    final now = DateTime(2026, 11, 19, 15);
    final gateway = FakeGateway(
      sessionRows: <Map<String, dynamic>>[
        _sessionRow(
          id: 's1',
          title: 'Удаляемый',
          startedAt: _at(now, 0, hour: 9),
          lastActive: _at(now, 0, hour: 10),
        ),
      ],
      sessionHistories: <String, List<Map<String, dynamic>>>{
        's1': <Map<String, dynamic>>[
          <String, dynamic>{'role': 'user', 'text': 'История'},
        ],
      },
    );
    final controller = ChatController(
      gateway: gateway,
      autoConnect: false,
      clock: () => now,
    );
    addTearDown(controller.dispose);
    _pinDraft(controller);
    await controller.connect();
    await controller.openSession('stored-s1');
    await _pumpApp(tester, controller);

    await tester.tap(find.byKey(const Key('session_menu_stored-s1')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('session_menu_delete')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('session_delete_dialog')), findsOneWidget);
    await tester.tap(find.byKey(const Key('session_delete_cancel')));
    await tester.pumpAndSettle();
    expect(gateway.deleteCalls, isEmpty);
    expect(find.byKey(const Key('session_tile_stored-s1')), findsOneWidget);

    await tester.tap(find.byKey(const Key('session_menu_stored-s1')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('session_menu_delete')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('session_delete_confirm')));
    await tester.pumpAndSettle();

    expect(gateway.closeCalls, hasLength(1));
    expect(gateway.deleteCalls, hasLength(1));
    expect(find.byKey(const Key('session_tile_stored-s1')), findsNothing);
  });
}
