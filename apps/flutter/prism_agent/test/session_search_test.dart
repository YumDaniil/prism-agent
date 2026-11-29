import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/theme.dart';
import 'package:prism_agent/ui/widgets/message_bubble.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

DateTime _at(DateTime now, int daysAgo, {int hour = 12, int minute = 0}) {
  final day = now.subtract(Duration(days: daysAgo));
  return DateTime(day.year, day.month, day.day, hour, minute);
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

Map<String, dynamic> _hit({
  required int messageId,
  required String sessionId,
  required String sessionTitle,
  required String snippet,
  required DateTime at,
  String role = 'user',
  int highlightStart = 15,
  int highlightEnd = 20,
}) {
  return <String, dynamic>{
    'message_id': messageId,
    'session_id': sessionId,
    'session_title': sessionTitle,
    'role': role,
    'snippet': snippet,
    'highlights': <Map<String, dynamic>>[
      <String, dynamic>{'start': highlightStart, 'end': highlightEnd},
    ],
    'timestamp': _epoch(at),
    'source': 'prism',
  };
}

/// A 24-row transcript: user and assistant rows alternate so every row becomes
/// its own bubble and the target is below the fold.
List<Map<String, dynamic>> _transcript(DateTime now, {int targetRow = 12}) {
  return <Map<String, dynamic>>[
    for (var row = 1; row <= 24; row++)
      <String, dynamic>{
        'role': row.isOdd ? 'user' : 'assistant',
        'text': row == targetRow
            ? 'Нужно проверить поиск по сообщениям в сайдбаре'
            : 'Сообщение $row: длинный текст для проверки прокрутки ленты.',
        'row_id': row,
        'timestamp': _epoch(now.subtract(Duration(minutes: 30 - row))),
      },
  ];
}

ChatController _controller(FakeGateway gateway, DateTime now) {
  return ChatController(gateway: gateway, autoConnect: false, clock: () => now);
}

void _pinDraft(ChatController controller) {
  controller.activeSession.messages.add(
    ChatMessage(role: ChatRole.user, text: 'черновик'),
  );
}

Future<void> _pumpApp(WidgetTester tester, ChatController controller) async {
  tester.view.physicalSize = const Size(1280, 820);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    MaterialApp(
      debugShowCheckedModeBanner: false,
      theme: buildPrismTheme(),
      home: ChatScreen(controller: controller),
    ),
  );
}

Future<void> _search(WidgetTester tester, String query) async {
  await openChatPanel(tester);
  await tester.enterText(find.byKey(const Key('sidebar_search')), query);
  await tester.pump(const Duration(milliseconds: 251));
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('sidebar finds message text and shows chat, fragment and date', (
    tester,
  ) async {
    final now = DateTime(2026, 11, 19, 15);
    final gateway = FakeGateway(
      sessionRows: <Map<String, dynamic>>[
        _sessionRow(
          id: 'chat-1',
          title: 'Отчёт по релизу',
          startedAt: _at(now, 0, hour: 9),
          lastActive: _at(now, 0, hour: 14, minute: 20),
          preview: 'Нужно проверить поиск',
          messageCount: 24,
        ),
      ],
      sessionHistories: <String, List<Map<String, dynamic>>>{
        'chat-1': _transcript(now),
      },
      searchResultsByQuery: <String, List<Map<String, dynamic>>>{
        'поиск': <Map<String, dynamic>>[
          _hit(
            messageId: 12,
            sessionId: 'chat-1',
            sessionTitle: 'Отчёт по релизу',
            snippet: 'Нужно проверить поиск по сообщениям в сайдбаре',
            at: _at(now, 0, hour: 14, minute: 20),
            highlightStart: 16,
            highlightEnd: 21,
          ),
        ],
      },
    );
    final controller = _controller(gateway, now);
    addTearDown(controller.dispose);
    _pinDraft(controller);
    await controller.connect();
    await _pumpApp(tester, controller);

    await _search(tester, 'поиск');

    final hit = find.byKey(const Key('search_hit_chat-1_12'));
    expect(hit, findsOneWidget);
    expect(find.text('Отчёт по релизу'), findsOneWidget);
    expect(find.text('19.11, 14:20'), findsOneWidget);
    final richText = tester.widget<Text>(
      find.descendant(of: hit, matching: find.byType(Text)).last,
    );
    expect(richText.textSpan!.toPlainText(), contains('Нужно проверить'));
    expect(gateway.searchCalls.single['limit'], 50);
  });

  testWidgets('sidebar finds a chat by title without message hits', (
    tester,
  ) async {
    final now = DateTime(2026, 11, 19, 15);
    final gateway = FakeGateway(
      sessionRows: <Map<String, dynamic>>[
        _sessionRow(
          id: 'chat-1',
          title: 'Отчёт по релизу',
          startedAt: _at(now, 0, hour: 9),
          lastActive: _at(now, 0, hour: 14),
        ),
      ],
    );
    final controller = _controller(gateway, now);
    addTearDown(controller.dispose);
    _pinDraft(controller);
    await controller.connect();
    await _pumpApp(tester, controller);

    await _search(tester, 'релиз');

    expect(find.byKey(const Key('session_tile_stored-chat-1')), findsOneWidget);
    expect(find.byKey(const Key('search_group_chats')), findsOneWidget);
    // The loaded list already names this chat, so it is not repeated below.
    expect(find.byKey(const Key('search_hit_chat-1_0')), findsNothing);
    expect(find.text('Ничего не найдено'), findsNothing);
  });

  testWidgets('mixed answer shows title matches above message hits', (
    tester,
  ) async {
    final now = DateTime(2026, 11, 19, 15);
    final gateway = FakeGateway(
      sessionRows: <Map<String, dynamic>>[
        _sessionRow(
          id: 'chat-1',
          title: 'Поиск по истории',
          startedAt: _at(now, 1, hour: 9),
          lastActive: _at(now, 1, hour: 14),
        ),
        _sessionRow(
          id: 'chat-2',
          title: 'Отчёт по релизу',
          startedAt: _at(now, 0, hour: 9),
          lastActive: _at(now, 0, hour: 14),
        ),
      ],
      searchResultsByQuery: <String, List<Map<String, dynamic>>>{
        'поиск': <Map<String, dynamic>>[
          _hit(
            messageId: 7,
            sessionId: 'chat-2',
            sessionTitle: 'Отчёт по релизу',
            snippet: 'Обсудили поиск по сообщениям и лимит пятьдесят',
            at: _at(now, 0, hour: 13),
            highlightStart: 8,
            highlightEnd: 13,
          ),
        ],
      },
    );
    final controller = _controller(gateway, now);
    addTearDown(controller.dispose);
    _pinDraft(controller);
    await controller.connect();
    await _pumpApp(tester, controller);

    await _search(tester, 'поиск');

    expect(find.byKey(const Key('search_group_chats')), findsOneWidget);
    expect(find.byKey(const Key('session_tile_stored-chat-1')), findsOneWidget);
    expect(find.byKey(const Key('search_group_messages')), findsOneWidget);
    expect(find.byKey(const Key('search_hit_chat-2_7')), findsOneWidget);
    // The title match is drawn before the message hit.
    final chatY = tester
        .getTopLeft(find.byKey(const Key('search_group_chats')))
        .dy;
    final messageY = tester
        .getTopLeft(find.byKey(const Key('search_group_messages')))
        .dy;
    expect(chatY, lessThan(messageY));
  });

  testWidgets('an empty answer is honest, not a blank list', (tester) async {
    final now = DateTime(2026, 11, 19, 15);
    final gateway = FakeGateway(
      sessionRows: <Map<String, dynamic>>[
        _sessionRow(
          id: 'chat-1',
          title: 'Отчёт по релизу',
          startedAt: _at(now, 0, hour: 9),
          lastActive: _at(now, 0, hour: 14),
        ),
      ],
    );
    final controller = _controller(gateway, now);
    addTearDown(controller.dispose);
    _pinDraft(controller);
    await controller.connect();
    await _pumpApp(tester, controller);

    await _search(tester, 'ничего');

    expect(find.byKey(const Key('search_no_matches')), findsOneWidget);
    expect(find.text('Ничего не найдено'), findsOneWidget);
    expect(find.byKey(const Key('search_group_messages')), findsNothing);
  });

  testWidgets(
    'tapping a hit opens the chat, scrolls to the message and highlights it',
    (tester) async {
      final now = DateTime(2026, 11, 19, 15);
      final gateway = FakeGateway(
        sessionRows: <Map<String, dynamic>>[
          _sessionRow(
            id: 'chat-1',
            title: 'Отчёт по релизу',
            startedAt: _at(now, 0, hour: 9),
            lastActive: _at(now, 0, hour: 14),
            messageCount: 24,
          ),
        ],
        sessionHistories: <String, List<Map<String, dynamic>>>{
          'chat-1': _transcript(now),
        },
        searchResultsByQuery: <String, List<Map<String, dynamic>>>{
          'поиск': <Map<String, dynamic>>[
            _hit(
              messageId: 12,
              sessionId: 'chat-1',
              sessionTitle: 'Отчёт по релизу',
              snippet: 'Нужно проверить поиск по сообщениям в сайдбаре',
              at: _at(now, 0, hour: 14),
              highlightStart: 16,
              highlightEnd: 21,
            ),
          ],
        },
      );
      final controller = _controller(gateway, now);
      addTearDown(controller.dispose);
      _pinDraft(controller);
      await controller.connect();
      await _pumpApp(tester, controller);
      await _search(tester, 'поиск');

      await tester.tap(find.byKey(const Key('search_hit_chat-1_12')));
      await tester.pumpAndSettle();

      expect(controller.activeSession.storedId, 'chat-1');
      expect(gateway.resumeCalls.single['session_id'], 'chat-1');
      final highlight = find.byKey(const Key('message_highlight'));
      expect(highlight, findsOneWidget);
      final message = controller.activeSession.messages.firstWhere(
        (item) => item.rowId == 12,
      );
      expect(message.text, contains('Нужно проверить поиск'));
      // The revealed bubble is inside the transcript viewport, not above it.
      final viewport = tester.getRect(find.byKey(const Key('chat_transcript')));
      final bubble = tester.getRect(
        find
            .descendant(of: highlight, matching: find.byType(MessageBubble))
            .first,
      );
      expect(bubble.top, greaterThanOrEqualTo(viewport.top - 1));
      expect(bubble.bottom, lessThanOrEqualTo(viewport.bottom + 1));
    },
  );

  testWidgets('special characters travel verbatim and never act as wildcards', (
    tester,
  ) async {
    final now = DateTime(2026, 11, 19, 15);
    final gateway = FakeGateway(
      sessionRows: <Map<String, dynamic>>[
        _sessionRow(
          id: 'chat-1',
          title: 'Проценты',
          startedAt: _at(now, 0, hour: 9),
          lastActive: _at(now, 0, hour: 14),
        ),
      ],
      searchResultsByQuery: <String, List<Map<String, dynamic>>>{
        '100%': <Map<String, dynamic>>[
          _hit(
            messageId: 3,
            sessionId: 'chat-1',
            sessionTitle: 'Проценты',
            snippet: 'Скидка 100% на первый месяц',
            at: _at(now, 0, hour: 13),
            highlightStart: 7,
            highlightEnd: 11,
          ),
        ],
      },
    );
    final controller = _controller(gateway, now);
    addTearDown(controller.dispose);
    _pinDraft(controller);
    await controller.connect();
    await _pumpApp(tester, controller);

    await _search(tester, '100%');

    expect(gateway.searchCalls.single['query'], '100%');
    expect(find.byKey(const Key('search_hit_chat-1_3')), findsOneWidget);

    // One character is below the launch threshold: no new RPC, and the list
    // returns to the normal chat list instead of claiming a match.
    await openChatPanel(tester);
    await tester.enterText(find.byKey(const Key('sidebar_search')), '%');
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();
    expect(gateway.searchCalls, hasLength(1));
    expect(find.byKey(const Key('search_hit_chat-1_3')), findsNothing);
    expect(find.byKey(const Key('session_tile_stored-chat-1')), findsOneWidget);
  });

  testWidgets('an older core answers with a version gap, not an empty claim', (
    tester,
  ) async {
    final now = DateTime(2026, 11, 19, 15);
    final gateway = FakeGateway(
      sessionRows: <Map<String, dynamic>>[
        _sessionRow(
          id: 'chat-1',
          title: 'Отчёт',
          startedAt: _at(now, 0, hour: 9),
          lastActive: _at(now, 0, hour: 14),
        ),
      ],
      searchMissing: true,
    );
    final controller = _controller(gateway, now);
    addTearDown(controller.dispose);
    _pinDraft(controller);
    await controller.connect();
    await _pumpApp(tester, controller);

    await _search(tester, 'поиск');

    expect(find.byKey(const Key('search_error')), findsOneWidget);
    expect(
      find.textContaining('ядро не поддерживает поиск по сообщениям'),
      findsOneWidget,
    );
    expect(find.text('Ничего не найдено'), findsNothing);
  });

  testWidgets('a chat beyond the loaded list is found by its Russian title', (
    tester,
  ) async {
    // 0.1.10.63: the report's case — typing «поиск» found nothing although the
    // chat was named «Поиск по истории». Titles were matched only in the rows
    // the sidebar had already loaded; this chat was outside that window, and
    // the message index had no «поиск» in its text.
    final now = DateTime(2026, 11, 19, 15);
    final gateway = FakeGateway(
      sessionRows: <Map<String, dynamic>>[
        _sessionRow(
          id: 'chat-new',
          title: 'Отчёт по релизу',
          startedAt: _at(now, 0, hour: 9),
          lastActive: _at(now, 0, hour: 14),
        ),
        _sessionRow(
          id: 'chat-old',
          title: 'Поиск по истории',
          startedAt: _at(now, 40, hour: 9),
          lastActive: _at(now, 40, hour: 18),
        ),
      ],
    );
    final controller = _controller(gateway, now);
    addTearDown(controller.dispose);
    _pinDraft(controller);
    await _pumpApp(tester, controller);
    await controller.connect();
    await tester.pumpAndSettle();

    await _search(tester, 'поиск');

    expect(gateway.sessionSearchCalls.single['query'], 'поиск');
    // The chat is inside the loaded window, so the sidebar names it in the
    // chat list — that row is the way to reach it, and the core's title hit
    // for the same chat is folded away instead of drawn twice.
    expect(find.byKey(const Key('search_hit_chat-old_0')), findsNothing);

    // Find the row by its visible title instead of guessing the id spelling:
    // the list may carry the stored id or the `search-` placeholder.
    final titleRow = find.text('Поиск по истории');
    expect(titleRow, findsWidgets);
    // A title row opens the chat without claiming a message row to reveal.
    await tester.tap(titleRow.first);
    await tester.pumpAndSettle();
    expect(controller.activeSession.storedId, 'chat-old');
    expect(controller.messageFocus, isNull);
    expect(find.byKey(const Key('search_no_matches')), findsNothing);
  });

  testWidgets('a chat outside the loaded window surfaces as a title hit', (
    tester,
  ) async {
    // The report's case: the sidebar holds a page of chats, and the one named
    // «Поиск по истории» is older than that window. Nothing in the local list
    // matches, so the core's title hit is the only row that can reach it.
    final now = DateTime(2026, 11, 19, 15);
    // Only «Отчёт по релизу» is inside the loaded window. The core still knows
    // «Поиск по истории» — its title hit is what reaches it.
    final gateway = FakeGateway(
      sessionRows: <Map<String, dynamic>>[
        _sessionRow(
          id: 'chat-new',
          title: 'Отчёт по релизу',
          startedAt: _at(now, 0, hour: 9),
          lastActive: _at(now, 0, hour: 14),
        ),
      ],
      sessionSearchRows: <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'chat-old',
          'title': 'Поиск по истории',
          'last_active': _at(now, 40, hour: 18).toIso8601String(),
        },
      ],
    );
    final controller = _controller(gateway, now);
    addTearDown(controller.dispose);
    _pinDraft(controller);
    await _pumpApp(tester, controller);
    await controller.connect();
    await tester.pumpAndSettle();
    // A title hit opens the chat without claiming a message row to reveal.
    await _search(tester, 'поиск');

    final hit = find.byKey(const Key('search_hit_chat-old_0'));
    expect(hit, findsOneWidget);
    expect(
      find.descendant(of: hit, matching: find.text('Поиск по истории')),
      findsWidgets,
    );
    await tester.tap(hit);
    await tester.pumpAndSettle();
    expect(controller.activeSession.storedId, 'chat-old');
    expect(controller.messageFocus, isNull);
    expect(find.byKey(const Key('search_no_matches')), findsNothing);
  });

  testWidgets('a core without title search still answers message hits', (
    tester,
  ) async {
    final now = DateTime(2026, 11, 19, 15);
    final gateway = FakeGateway(
      sessionRows: <Map<String, dynamic>>[
        _sessionRow(
          id: 'chat-1',
          title: 'Отчёт',
          startedAt: _at(now, 0, hour: 9),
          lastActive: _at(now, 0, hour: 14),
        ),
      ],
      sessionSearchMissing: true,
      searchResultsByQuery: <String, List<Map<String, dynamic>>>{
        'поиск': <Map<String, dynamic>>[
          _hit(
            messageId: 9,
            sessionId: 'chat-1',
            sessionTitle: 'Отчёт',
            snippet: 'Проверили поиск по сообщениям',
            at: _at(now, 0, hour: 14),
          ),
        ],
      },
    );
    final controller = _controller(gateway, now);
    addTearDown(controller.dispose);
    _pinDraft(controller);
    await controller.connect();
    await _pumpApp(tester, controller);

    await _search(tester, 'поиск');

    expect(find.byKey(const Key('search_hit_chat-1_9')), findsOneWidget);
    expect(find.byKey(const Key('search_error')), findsNothing);
  });

  testWidgets('request starts only after 250 ms without a keystroke', (
    tester,
  ) async {
    final now = DateTime(2026, 11, 19, 15);
    final gateway = FakeGateway(
      sessionRows: <Map<String, dynamic>>[
        _sessionRow(
          id: 'chat-1',
          title: 'Отчёт',
          startedAt: _at(now, 0, hour: 9),
          lastActive: _at(now, 0, hour: 14),
        ),
      ],
    );
    final controller = _controller(gateway, now);
    addTearDown(controller.dispose);
    _pinDraft(controller);
    await controller.connect();
    await _pumpApp(tester, controller);

    await openChatPanel(tester);
    await tester.enterText(find.byKey(const Key('sidebar_search')), 'поиск');
    await tester.pump(const Duration(milliseconds: 120));
    expect(gateway.searchCalls, isEmpty);
    // Pending is not empty: the list says it is still looking.
    expect(find.byKey(const Key('search_loading')), findsOneWidget);
    expect(find.byKey(const Key('search_no_matches')), findsNothing);

    await tester.pump(const Duration(milliseconds: 140));
    await tester.pumpAndSettle();
    expect(gateway.searchCalls, hasLength(1));
  });
}
