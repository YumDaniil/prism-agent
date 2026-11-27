import 'dart:convert';

import '../i18n/prism_i18n.dart';

import 'dart:io';

import 'chat_controller.dart';

/// The formats the client can write without a platform save panel.
///
/// Markdown stays the default (⇧⌘E and the command center); TXT and JSON are
/// extra menu entries, all landing in the same export folder.
enum ChatExportFormat {
  markdown('Markdown', 'md'),
  txt('TXT', 'txt'),
  json('JSON', 'json');

  const ChatExportFormat(this.label, this.extension);

  final String label;
  final String extension;
}

/// Signature the widgets depend on, so a test can replace the disk write.
typedef ChatExportRunner = Future<ChatExportResult> Function(
  ChatSession session, {
  ChatExportFormat format,
});

/// Result of a real export attempt. [path] is set only when the file was
/// written; [error] carries the operating-system message otherwise.
class ChatExportResult {
  const ChatExportResult.saved(this.path) : error = null;

  const ChatExportResult.failed(this.error) : path = null;

  final String? path;
  final String? error;

  bool get isSaved => path != null;
}

/// Writes the active conversation under `~/Documents/Prism/Exports/`.
///
/// The directory is created on demand; nothing is written until the user
/// presses Export. Markdown mirrors the original export byte for byte; TXT is
/// the same transcript for people who do not want markup; JSON keeps the
/// original roles, text, attachments and timestamps so another tool can read
/// the conversation back without parsing prose.
class ChatExport {
  ChatExport({String? homeDirectory})
    : _home =
          homeDirectory ??
          Platform.environment['HOME'] ??
          Directory.current.path;

  final String _home;

  Future<ChatExportResult> exportSession(
    ChatSession session, {
    ChatExportFormat format = ChatExportFormat.markdown,
    DateTime? now,
  }) async {
    try {
      final directory = Directory('$_home/Documents/Prism/Exports');
      await directory.create(recursive: true);
      final exportedAt = now ?? DateTime.now();
      final stamp = _fileStamp(exportedAt);
      final name = '${_slug(session.title)}-$stamp.${format.extension}';
      final file = File('${directory.path}/$name');
      await file.writeAsString(_content(session, format, exportedAt));
      return ChatExportResult.saved(file.path);
    } on FileSystemException catch (error) {
      return ChatExportResult.failed(error.message);
    } on IOException catch (error) {
      return ChatExportResult.failed(error.toString());
    }
  }

  String _content(ChatSession session, ChatExportFormat format, DateTime now) {
    return switch (format) {
      ChatExportFormat.markdown => _markdown(session, now),
      ChatExportFormat.txt => _txt(session, now),
      ChatExportFormat.json => _json(session, now),
    };
  }

  String _markdown(ChatSession session, DateTime now) {
    final buffer = StringBuffer()
      ..writeln('# ${session.displayTitle}')
      ..writeln()
      ..writeln(tr('export.exported_at', args: {'date': _dateTime(now)}))
      ..writeln(
        tr('export.message_count', args: {'count': session.messages.length}),
      )
      ..writeln()
      ..writeln('---');
    for (final message in session.messages) {
      buffer
        ..writeln()
        ..writeln(
          '## ${message.role == ChatRole.user ? tr('export.role.user') : 'Prism'}'
          ' · ${_dateTime(message.createdAt)}',
        )
        ..writeln();
      if (message.text.trim().isNotEmpty) {
        buffer
          ..writeln(message.text.trim())
          ..writeln();
      }
      if (message.reasoning.trim().isNotEmpty) {
        buffer
          ..writeln(tr('export.reasoning_header'))
          ..writeln('>')
          ..writeln(
            message.reasoning
                .trim()
                .split('\n')
                .map((line) => '> $line')
                .join('\n'),
          )
          ..writeln();
      }
      if (message.isError) {
        buffer
          ..writeln(tr('export.error_note'))
          ..writeln();
      }
    }
    return buffer.toString();
  }

  String _txt(ChatSession session, DateTime now) {
    final buffer = StringBuffer()
      ..writeln(tr('export.title'))
      ..writeln(tr('export.name', args: {'title': session.displayTitle}))
      ..writeln(tr('export.exported', args: {'date': _dateTime(now)}))
      ..writeln(tr('export.messages', args: {'count': session.messages.length}))
      ..writeln('=' * 56);
    for (final message in session.messages) {
      buffer
        ..writeln()
        ..writeln(
          '[${_dateTime(message.createdAt)}] '
          '${message.role == ChatRole.user ? tr('export.role.user') : 'Prism'}',
        );
      final text = message.text.trim();
      if (text.isNotEmpty) {
        buffer
          ..writeln(text)
          ..writeln();
      }
      final reasoning = message.reasoning.trim();
      if (reasoning.isNotEmpty) {
        buffer.writeln(tr('export.reasoning_label'));
        for (final line in reasoning.split('\n')) {
          buffer.writeln('  $line');
        }
        buffer.writeln();
      }
      if (message.attachments.isNotEmpty) {
        buffer.writeln(tr('export.attachments_label'));
        for (final attachment in message.attachments) {
          buffer.writeln(
            '  - ${attachment.filename} '
            '${tr('export.attachment_line', args: {'mime': attachment.mimeType, 'bytes': attachment.size})}',
          );
          buffer.writeln('    ${attachment.path}');
        }
        buffer.writeln();
      }
      if (message.isError) {
        buffer
          ..writeln(tr('export.error_answer'))
          ..writeln();
      }
      if (message.cancelled) {
        buffer
          ..writeln(tr('export.stopped'))
          ..writeln();
      }
    }
    return buffer.toString();
  }

  String _json(ChatSession session, DateTime now) {
    final payload = <String, Object?>{
      'schema': 'prism.chat.export',
      'schema_version': 1,
      'exported_at': now.toIso8601String(),
      'session': <String, Object?>{
        'id': session.id,
        'stored_id': session.storedId,
        'title': session.title,
        'mode_id': session.modeId,
        'started_at': session.startedAt.toIso8601String(),
        'last_active': session.lastActive.toIso8601String(),
      },
      'message_count': session.messages.length,
      'messages': <Map<String, Object?>>[
        for (final message in session.messages)
          <String, Object?>{
            'role': message.role == ChatRole.user ? 'user' : 'assistant',
            'text': message.text,
            'reasoning': message.reasoning,
            'created_at': message.createdAt.toIso8601String(),
            'is_error': message.isError,
            'cancelled': message.cancelled,
            'attachments': <Map<String, Object?>>[
              for (final attachment in message.attachments)
                <String, Object?>{
                  'filename': attachment.filename,
                  'path': attachment.path,
                  'mime_type': attachment.mimeType,
                  'size_bytes': attachment.size,
                },
            ],
          },
      ],
    };
    return const JsonEncoder.withIndent('  ').convert(payload);
  }

  static String _slug(String title) {
    final cleaned = title
        .trim()
        .replaceAll(RegExp(r'[\\/:*?"<>|\x00-\x1F]'), '-')
        .replaceAll(RegExp(r'\s+'), ' ')
        .trim();
    final value = cleaned.isEmpty ? 'prism-chat' : cleaned;
    return value.length <= 60 ? value : value.substring(0, 60).trim();
  }

  static String _fileStamp(DateTime time) {
    return '${time.year}'
        '${_two(time.month)}${_two(time.day)}-'
        '${_two(time.hour)}${_two(time.minute)}${_two(time.second)}';
  }

  static String _dateTime(DateTime time) {
    return '${_two(time.day)}.${_two(time.month)}.${time.year} '
        '${_two(time.hour)}:${_two(time.minute)}';
  }

  static String _two(int value) => value.toString().padLeft(2, '0');
}
