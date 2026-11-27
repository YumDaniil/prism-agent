import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/core/chat_export.dart';

void main() {
  test('export writes the real transcript to Markdown', () async {
    final home = await Directory.systemTemp.createTemp('prism-export-test-');
    addTearDown(() async {
      if (await home.exists()) {
        await home.delete(recursive: true);
      }
    });
    final session = ChatSession(id: 'local-0', title: 'Проверка экспорта')
      ..messages.addAll(<ChatMessage>[
        ChatMessage(
          role: ChatRole.user,
          text: 'Привет',
          createdAt: DateTime(2026, 11, 18, 10, 0),
        ),
        ChatMessage(
          role: ChatRole.assistant,
          text: 'Ответ ядра',
          createdAt: DateTime(2026, 11, 18, 10, 1),
        ),
      ]);

    final result = await ChatExport(homeDirectory: home.path)
        .exportSession(session, now: DateTime(2026, 11, 18, 10, 2, 3));

    expect(result.isSaved, isTrue);
    final file = File(result.path!);
    expect(await file.exists(), isTrue);
    expect(
      file.path,
      '${home.path}/Documents/Prism/Exports/Проверка экспорта-20261118-100203.md',
    );
    final text = await file.readAsString();
    expect(text, contains('# Проверка экспорта'));
    expect(text, contains('## Пользователь · 18.11.2026 10:00'));
    expect(text, contains('Привет'));
    expect(text, contains('## Prism · 18.11.2026 10:01'));
    expect(text, contains('Ответ ядра'));
  });

  test('an empty title still gets a readable file name', () async {
    final home = await Directory.systemTemp.createTemp('prism-export-test-');
    addTearDown(() async {
      if (await home.exists()) {
        await home.delete(recursive: true);
      }
    });
    final result = await ChatExport(homeDirectory: home.path).exportSession(
      ChatSession(id: 'local-0', title: '   '),
      now: DateTime(2026, 11, 18, 10, 2, 3),
    );

    expect(result.isSaved, isTrue);
    expect(result.path, endsWith('/prism-chat-20261118-100203.md'));
  });
}
