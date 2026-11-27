import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_memory.dart';

import 'support/fake_gateway.dart';

Map<String, dynamic> _entry({
  required int id,
  String text = 'Пользователь: проект Prism | Ассистент: память чата.',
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

Map<String, dynamic> _snapshot({
  List<Map<String, dynamic>>? entries,
  int? total,
  int? sessions,
  int size = 4096,
  bool databaseExists = true,
  bool available = true,
  String reason = '',
  bool canPin = true,
}) {
  final rows = entries ?? <Map<String, dynamic>>[];
  return <String, dynamic>{
    'available': available,
    'database_exists': databaseExists,
    'total_entries': total ?? rows.length,
    'session_count': sessions ?? rows.length,
    'database_size_bytes': size,
    'entries': rows,
    'can_pin': canPin,
    'can_delete': true,
    'can_clear': true,
    'reason': reason,
  };
}

void main() {
  test('parses a snapshot and converts epoch seconds to local time', () {
    final parsed = ChatMemorySnapshot.fromJson(
      _snapshot(
        entries: <Map<String, dynamic>>[_entry(id: 4, pinned: true)],
        total: 12,
        sessions: 3,
      ),
    );

    expect(parsed.available, isTrue);
    expect(parsed.totalEntries, 12);
    expect(parsed.sessionCount, 3);
    expect(parsed.databaseSizeBytes, 4096);
    expect(parsed.entries.single.id, 4);
    expect(parsed.entries.single.pinned, isTrue);
    expect(parsed.entries.single.createdAt.isUtc, isFalse);
    expect(
      parsed.entries.single.createdAt.toUtc().millisecondsSinceEpoch,
      1763000000000,
    );
  });

  test('rejects a snapshot without the required counters', () {
    expect(
      () => ChatMemorySnapshot.fromJson(<String, dynamic>{
        'available': true,
        'entries': const <Object>[],
      }),
      throwsFormatException,
    );
  });

  test('matches every query word, merges overlaps and ignores case', () {
    final matches = chatMemoryMatches(
      'Проект Prism: память проекта.',
      'проект ПАМЯТЬ',
    );

    expect(matches.length, 3);
    expect(matches.first.start, 0);
    expect(matches.first.end, 6);
  });

  test('returns no matches for an empty query', () {
    expect(chatMemoryMatches('текст', '   '), isEmpty);
  });

  test('formats dates and byte counts for the cards', () {
    expect(
      formatChatMemoryDate(DateTime(2026, 3, 7, 9, 4)),
      '07.03.2026 09:04',
    );
    expect(formatMemoryBytes(0), '0 Б');
    expect(formatMemoryBytes(900), '900 Б');
    expect(formatMemoryBytes(1536), '1,5 КБ');
    expect(formatMemoryBytes(12 * 1024 * 1024), '12 МБ');
  });

  test('load sends the search query and exposes the snapshot', () async {
    final gateway = FakeGateway(
      memoryEntries: <Map<String, dynamic>>[
        _entry(id: 1),
        _entry(id: 2, text: 'Пользователь: другой разговор.'),
      ],
      memoryDatabaseSizeBytes: 8192,
    );
    final controller = ChatMemoryController(gateway: gateway);
    addTearDown(controller.dispose);

    await controller.load(query: 'проект');

    expect(gateway.memorySnapshotCalls.single['query'], 'проект');
    expect(gateway.memorySnapshotCalls.single['limit'], 100);
    expect(controller.snapshot?.totalEntries, 2);
    expect(controller.snapshot?.entries.single.id, 1);
    expect(controller.error, isNull);
  });

  test('a missing snapshot method is explained, not shown as zeroes', () async {
    final gateway = FakeGateway(memoryMissing: true);
    final controller = ChatMemoryController(gateway: gateway);
    addTearDown(controller.dispose);

    await controller.load();

    expect(controller.snapshot, isNull);
    expect(controller.methodMissing, isTrue);
    expect(controller.error, contains('prism.memory.snapshot'));
  });

  test('an unreadable database reason is human-readable', () async {
    final gateway = FakeGateway(
      memoryAvailable: false,
      memoryReason: 'database_unreadable',
      memoryDatabaseExists: true,
    );
    final controller = ChatMemoryController(gateway: gateway);
    addTearDown(controller.dispose);

    await controller.load();

    expect(controller.snapshot, isNull);
    expect(controller.error, contains('не смогло его прочитать'));
  });

  test(
    'pin, delete and clear call the core and re-read the snapshot',
    () async {
      final gateway = FakeGateway(
        memoryEntries: <Map<String, dynamic>>[
          _entry(id: 1, pinned: false),
          _entry(id: 2, text: 'Вторая запись про код.'),
        ],
      );
      final controller = ChatMemoryController(gateway: gateway);
      addTearDown(controller.dispose);
      await controller.load();

      expect(await controller.setPinned(1, true), isTrue);
      expect(gateway.memoryPinCalls.single, <String, dynamic>{
        'id': 1,
        'pinned': true,
      });
      expect(
        controller.snapshot!.entries
            .firstWhere((entry) => entry.id == 1)
            .pinned,
        isTrue,
      );

      expect(await controller.deleteEntry(2), isTrue);
      expect(gateway.memoryDeleteCalls.single, <String, dynamic>{'id': 2});
      expect(controller.snapshot?.totalEntries, 1);

      expect(await controller.clearAll(), 1);
      expect(gateway.memoryClearCalls.single, <String, dynamic>{
        'confirm': true,
      });
      expect(controller.snapshot?.totalEntries, 0);
      expect(controller.lastDeleted, 1);
    },
  );

  test('a core without pin support degrades to read-only', () async {
    final gateway = FakeGateway(
      memoryEntries: <Map<String, dynamic>>[_entry(id: 1)],
      memoryPinMissing: true,
    );
    final controller = ChatMemoryController(gateway: gateway);
    addTearDown(controller.dispose);
    await controller.load();

    expect(await controller.setPinned(1, true), isFalse);
    expect(controller.pinUnavailable, isTrue);
    expect(controller.supportsPin, isFalse);
    expect(controller.actionError, contains('не поддерживает закрепление'));
    expect(controller.snapshot, isNotNull);
  });
}
