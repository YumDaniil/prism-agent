import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/gateway_client.dart';
import 'package:prism_agent/core/session_search.dart';

MessageSearchHit _hit(
  String snippet, {
  int id = 1,
  String session = 'chat-1',
  String title = 'Отчёт по релизу',
}) {
  return MessageSearchHit(
    sessionId: session,
    sessionTitle: title,
    messageId: id,
    role: 'user',
    snippet: snippet,
    query: 'поиск',
  );
}

void main() {
  group('parseMessageSearchResults', () {
    test('keeps the chat title, snippet and highlight ranges', () {
      final payload = <String, dynamic>{
        'results': <Map<String, dynamic>>[
          <String, dynamic>{
            'message_id': 42,
            'session_id': 'chat-1',
            'session_title': 'Отчёт по релизу',
            'role': 'assistant',
            'snippet': 'Проверили поиск по сообщениям.',
            'highlights': <Map<String, dynamic>>[
              <String, dynamic>{'start': 10, 'end': 15},
            ],
            'timestamp': 1700000000.0,
          },
        ],
      };

      final hits = parseMessageSearchResults(payload, query: 'поиск');

      expect(hits, hasLength(1));
      final hit = hits.single;
      expect(hit.sessionId, 'chat-1');
      expect(hit.chatTitle, 'Отчёт по релизу');
      expect(hit.messageId, 42);
      expect(hit.role, 'assistant');
      expect(hit.highlights.single.start, 10);
      expect(hit.timestamp, isNotNull);
    });

    test('skips malformed rows instead of drawing blank hits', () {
      final payload = <String, dynamic>{
        'results': <dynamic>[
          <String, dynamic>{'session_id': '', 'message_id': 1},
          <String, dynamic>{'session_id': 'chat-1'},
          'not a map',
          <String, dynamic>{'session_id': 'chat-1', 'message_id': 3},
        ],
      };

      final hits = parseMessageSearchResults(payload, query: 'поиск');

      expect(hits, hasLength(1));
      expect(hits.single.messageId, 3);
      expect(hits.single.chatTitle, 'Без названия');
    });

    test('an absent results list is an honest empty answer', () {
      expect(
        parseMessageSearchResults(<String, dynamic>{}, query: 'поиск'),
        isEmpty,
      );
    });
  });

  group('MessageSearchHit.parts', () {
    test('splits plain and matched runs in snippet order', () {
      final hit = MessageSearchHit(
        sessionId: 'chat-1',
        sessionTitle: 'Чат',
        messageId: 1,
        role: 'user',
        snippet: 'Проверили поиск по сообщениям.',
        query: 'поиск',
        highlights: const <SnippetHighlight>[
          SnippetHighlight(start: 10, end: 15),
        ],
      );

      final parts = hit.parts;

      expect(parts.map((part) => part.text).join(), hit.snippet);
      expect(parts.where((part) => part.matched).single.text, 'поиск');
    });

    test('clamps malformed or overlapping ranges', () {
      final hit = MessageSearchHit(
        sessionId: 'chat-1',
        sessionTitle: 'Чат',
        messageId: 1,
        role: 'user',
        snippet: 'короткий текст',
        query: 'текст',
        highlights: const <SnippetHighlight>[
          SnippetHighlight(start: 9, end: 400),
          SnippetHighlight(start: 12, end: 12),
        ],
      );

      final parts = hit.parts;

      expect(parts.map((part) => part.text).join(), 'короткий текст');
      // The out-of-range tail is clamped and the empty range is dropped, so no
      // character is drawn twice and the build cannot throw.
      expect(parts.where((part) => part.matched).single.text, 'текст');
    });
  });

  group('SessionSearchController', () {
    testWidgets('needs two characters before calling the core', (tester) async {
      final queries = <String>[];
      final controller = SessionSearchController(
        loader: (query) async {
          queries.add(query);
          return <MessageSearchHit>[_hit('поиск')];
        },
      );
      addTearDown(controller.dispose);

      controller.updateQuery('п');
      await tester.pump(const Duration(milliseconds: 400));

      expect(controller.isActive, isFalse);
      expect(queries, isEmpty);
      expect(controller.hits, isEmpty);
    });

    testWidgets('waits 250 ms and sends the trimmed query', (tester) async {
      final queries = <String>[];
      final controller = SessionSearchController(
        loader: (query) async {
          queries.add(query);
          return <MessageSearchHit>[_hit('поиск')];
        },
      );
      addTearDown(controller.dispose);

      controller.updateQuery('  поиск  ');
      await tester.pump(const Duration(milliseconds: 249));
      expect(queries, isEmpty);

      await tester.pump(const Duration(milliseconds: 2));
      expect(queries, <String>['поиск']);

      await tester.pump();
      expect(controller.isLoading, isFalse);
      expect(controller.hits, hasLength(1));
    });

    testWidgets('a slow older answer never replaces the newer one', (
      tester,
    ) async {
      final pending = <String, Completer<List<MessageSearchHit>>>{};
      final controller = SessionSearchController(
        loader: (query) =>
            (pending[query] = Completer<List<MessageSearchHit>>()).future,
      );
      addTearDown(controller.dispose);

      controller.updateQuery('первый');
      await tester.pump(const Duration(milliseconds: 250));
      controller.updateQuery('второй');
      await tester.pump(const Duration(milliseconds: 250));

      pending['второй']!.complete(<MessageSearchHit>[_hit('второй текст')]);
      await tester.pump();
      pending['первый']!.complete(<MessageSearchHit>[_hit('первый текст')]);
      await tester.pump();

      expect(controller.hits, hasLength(1));
      expect(controller.hits.single.snippet, 'второй текст');
      expect(controller.isLoading, isFalse);
    });

    testWidgets('caps a chatty answer at the 50-row limit', (tester) async {
      final controller = SessionSearchController(
        loader: (_) async => <MessageSearchHit>[
          for (var index = 0; index < 55; index++)
            _hit('фрагмент $index', id: index),
        ],
      );
      addTearDown(controller.dispose);

      controller.updateQuery('фрагмент');
      await tester.pump(const Duration(milliseconds: 250));
      await tester.pump();

      expect(controller.hits, hasLength(50));
    });

    testWidgets('a missing RPC is reported as a version gap', (tester) async {
      final controller = SessionSearchController(
        loader: (_) async => throw const GatewayRpcException(
          method: 'prism.search.messages',
          code: -32601,
          message: 'unknown method: prism.search.messages',
        ),
      );
      addTearDown(controller.dispose);

      controller.updateQuery('поиск');
      await tester.pump(const Duration(milliseconds: 250));
      await tester.pump();

      expect(controller.hits, isEmpty);
      expect(controller.error, 'ядро не поддерживает поиск по сообщениям');
      expect(controller.isLoading, isFalse);
    });

    testWidgets('clear cancels a pending request', (tester) async {
      var calls = 0;
      final controller = SessionSearchController(
        loader: (_) async {
          calls++;
          return <MessageSearchHit>[_hit('поиск')];
        },
      );
      addTearDown(controller.dispose);

      controller.updateQuery('поиск');
      controller.clear();
      await tester.pump(const Duration(milliseconds: 400));

      expect(calls, 0);
      expect(controller.query, isEmpty);
      expect(controller.hits, isEmpty);
    });
  });
}
