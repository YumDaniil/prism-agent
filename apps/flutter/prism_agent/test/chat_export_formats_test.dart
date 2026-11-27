import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/attachments.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/core/chat_export.dart';

ChatSession _richSession() {
  return ChatSession(
      id: 'local-7',
      storedId: 'stored-7',
      title: 'Кавычки и слэши / отчёт',
      modeId: 'review',
      startedAt: DateTime(2026, 11, 18, 9, 59),
      lastActive: DateTime(2026, 11, 18, 10, 2),
    )
    ..messages.addAll(<ChatMessage>[
      ChatMessage(
        role: ChatRole.user,
        text: 'Он сказал "привет" и оставил \\ слэш\nвторая строка',
        createdAt: DateTime(2026, 11, 18, 10, 0),
        attachments: const <PrismAttachment>[
          PrismAttachment(
            path: '/tmp/лог сборки.txt',
            filename: 'лог сборки.txt',
            size: 2048,
            mimeType: 'text/plain',
          ),
        ],
      ),
      ChatMessage(
        role: ChatRole.assistant,
        text: 'Ответ с <тегом> & амперсандом.',
        reasoning: 'Сначала читаю лог.\nПотом отвечаю.',
        createdAt: DateTime(2026, 11, 18, 10, 1),
        cancelled: true,
      ),
    ]);
}

void main() {
  test('TXT export keeps roles, text, reasoning and attachments', () async {
    final home = await Directory.systemTemp.createTemp('prism-export-txt-');
    addTearDown(() async {
      if (await home.exists()) {
        await home.delete(recursive: true);
      }
    });

    final result = await ChatExport(homeDirectory: home.path).exportSession(
      _richSession(),
      format: ChatExportFormat.txt,
      now: DateTime(2026, 11, 18, 10, 2, 3),
    );

    expect(result.isSaved, isTrue);
    expect(
      result.path,
      '${home.path}/Documents/Prism/Exports/'
      'Кавычки и слэши - отчёт-20261118-100203.txt',
    );
    final text = await File(result.path!).readAsString();
    expect(text, startsWith('Prism Agent — экспорт чата'));
    expect(text, contains('Название: Кавычки и слэши / отчёт'));
    expect(text, contains('[18.11.2026 10:00] Пользователь'));
    expect(text, contains('"привет"'));
    expect(text, contains('\\ слэш'));
    expect(text, contains('Рассуждение:'));
    expect(text, contains('  Потом отвечаю.'));
    expect(text, contains('Вложения:'));
    expect(text, contains('- лог сборки.txt (text/plain, 2048 байт)'));
    expect(text, contains('[18.11.2026 10:01] Prism'));
    expect(text, contains('Генерация остановлена пользователем.'));
  });

  test('JSON export is valid, escaped and carries timestamps', () async {
    final home = await Directory.systemTemp.createTemp('prism-export-json-');
    addTearDown(() async {
      if (await home.exists()) {
        await home.delete(recursive: true);
      }
    });

    final result = await ChatExport(homeDirectory: home.path).exportSession(
      _richSession(),
      format: ChatExportFormat.json,
      now: DateTime(2026, 11, 18, 10, 2, 3),
    );

    expect(result.isSaved, isTrue);
    expect(result.path, endsWith('-20261118-100203.json'));
    final raw = await File(result.path!).readAsString();
    final decoded = jsonDecode(raw) as Map<String, dynamic>;

    expect(decoded['schema'], 'prism.chat.export');
    expect(decoded['schema_version'], 1);
    expect(decoded['exported_at'], '2026-11-18T10:02:03.000');
    expect(decoded['message_count'], 2);
    final session = decoded['session'] as Map<String, dynamic>;
    expect(session['id'], 'local-7');
    expect(session['stored_id'], 'stored-7');
    expect(session['title'], 'Кавычки и слэши / отчёт');
    expect(session['mode_id'], 'review');

    final messages = (decoded['messages'] as List<dynamic>)
        .cast<Map<String, dynamic>>();
    expect(messages, hasLength(2));
    expect(messages.first['role'], 'user');
    expect(
      messages.first['text'],
      'Он сказал "привет" и оставил \\ слэш\nвторая строка',
    );
    expect(messages.first['created_at'], '2026-11-18T10:00:00.000');
    final attachments = (messages.first['attachments'] as List<dynamic>)
        .cast<Map<String, dynamic>>();
    expect(attachments, hasLength(1));
    expect(attachments.single['filename'], 'лог сборки.txt');
    expect(attachments.single['path'], '/tmp/лог сборки.txt');
    expect(attachments.single['mime_type'], 'text/plain');
    expect(attachments.single['size_bytes'], 2048);

    expect(messages[1]['role'], 'assistant');
    expect(messages[1]['reasoning'], 'Сначала читаю лог.\nПотом отвечаю.');
    expect(messages[1]['cancelled'], isTrue);
    expect(messages[1]['is_error'], isFalse);
    expect(messages[1]['attachments'], isEmpty);

    // The raw bytes must remain parseable when the text itself contains JSON
    // metacharacters; no hand-built string is allowed to break the document.
    expect(raw, contains('\\"привет\\"'));
    expect(raw, contains('\\\\ слэш'));
  });

  test(
    'every format shares the export folder and only changes the extension',
    () async {
      final home = await Directory.systemTemp.createTemp('prism-export-all-');
      addTearDown(() async {
        if (await home.exists()) {
          await home.delete(recursive: true);
        }
      });
      final now = DateTime(2026, 11, 18, 10, 2, 3);
      for (final format in ChatExportFormat.values) {
        final result = await ChatExport(homeDirectory: home.path)
            .exportSession(_richSession(), format: format, now: now);
        expect(result.isSaved, isTrue);
        expect(
          result.path,
          '${home.path}/Documents/Prism/Exports/'
          'Кавычки и слэши - отчёт-20261118-100203.${format.extension}',
        );
        expect(await File(result.path!).length(), greaterThan(0));
      }
    },
  );
}
