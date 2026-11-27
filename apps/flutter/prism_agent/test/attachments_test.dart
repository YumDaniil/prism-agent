import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/attachments.dart';
import 'package:prism_agent/core/file_picker.dart';

int _tempCounter = 0;

Directory _tempDir() {
  final dir = Directory(
    '/tmp/prism_attachment_test_${DateTime.now().microsecondsSinceEpoch}_'
    '${_tempCounter++}',
  );
  dir.createSync(recursive: true);
  return dir;
}

PrismAttachment _item(String name, int size) {
  return PrismAttachment.fromFile(
    path: '/tmp/$name',
    filename: name,
    size: size,
  );
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('AttachmentDraft', () {
    test('accepts supported files and de-duplicates by path', () {
      final draft = AttachmentDraft();
      final image = _item('diagram.png', 2048);
      final notes = _item('notes.md', 512);

      expect(draft.add(image), isNull);
      expect(draft.add(notes), isNull);
      expect(draft.add(image), isNull);
      expect(draft.items, <PrismAttachment>[image, notes]);
      expect(draft.totalBytes, 2560);
    });

    test('enforces the eight-file limit', () {
      final draft = AttachmentDraft();
      for (var index = 0; index < AttachmentLimits.maxFiles; index++) {
        expect(draft.add(_item('note-$index.txt', 10)), isNull);
      }

      expect(draft.add(_item('extra.txt', 10)), AttachmentIssue.tooManyFiles);
      expect(draft.items, hasLength(8));
    });

    test('enforces the 8 MiB image and 2 MiB text limits', () {
      final draft = AttachmentDraft();

      expect(
        draft.add(_item('big.png', AttachmentLimits.maxImageBytes + 1)),
        AttachmentIssue.imageTooLarge,
      );
      expect(
        draft.add(_item('big.txt', AttachmentLimits.maxTextBytes + 1)),
        AttachmentIssue.textTooLarge,
      );
      expect(
        draft.add(_item('fits.png', AttachmentLimits.maxImageBytes)),
        isNull,
      );
    });

    test('enforces the 16 MiB total', () {
      final draft = AttachmentDraft();
      expect(
        draft.add(_item('one.png', AttachmentLimits.maxImageBytes)),
        isNull,
      );
      expect(
        draft.add(_item('two.png', AttachmentLimits.maxImageBytes)),
        isNull,
      );

      expect(
        draft.add(_item('three.txt', 1024)),
        AttachmentIssue.totalTooLarge,
      );
    });

    test('rejects unsupported formats, empty files and unsafe names', () {
      final draft = AttachmentDraft();

      expect(
        draft.add(_item('document.pdf', 100)),
        AttachmentIssue.unsupportedFormat,
      );
      expect(draft.add(_item('empty.txt', 0)), AttachmentIssue.invalidData);
      expect(draft.add(_item('..', 10)), AttachmentIssue.invalidFilename);
      expect(
        draft.add(
          const PrismAttachment(
            path: '/tmp/a',
            filename: 'a/b.txt',
            size: 10,
            mimeType: 'text/plain',
          ),
        ),
        AttachmentIssue.invalidFilename,
      );
    });

    test('removes by identity and clears', () {
      final draft = AttachmentDraft();
      final image = _item('diagram.png', 2048);
      final notes = _item('notes.md', 512);
      draft.add(image);
      draft.add(notes);

      expect(draft.remove(image), isTrue);
      expect(draft.items, <PrismAttachment>[notes]);
      expect(draft.remove(image), isFalse);
      draft.clear();
      expect(draft.isEmpty, isTrue);
    });
  });

  test('formats sizes the way the chip shows them', () {
    expect(formatAttachmentSize(12), '12 Б');
    expect(formatAttachmentSize(842 * 1024), '842 КБ');
    expect(formatAttachmentSize((1.4 * 1024 * 1024).round()), '1,4 МБ');
  });

  group('PrismFilePicker', () {
    late Directory dir;
    late MethodChannel channel;

    setUp(() {
      dir = _tempDir();
      channel = const MethodChannel(attachmentChannelName);
    });

    tearDown(() async {
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(channel, null);
      if (dir.existsSync()) {
        dir.deleteSync(recursive: true);
      }
    });

    void mockFiles(List<Map<String, dynamic>> rows) {
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(channel, (call) async {
            expect(call.method, 'pickFiles');
            return rows;
          });
    }

    test('returns metadata for selected files', () async {
      final image = File('${dir.path}/diagram.png')
        ..writeAsBytesSync(<int>[0x89, 0x50, 0x4E, 0x47, 1, 2, 3]);
      final notes = File('${dir.path}/notes.md')..writeAsStringSync('hello');
      mockFiles(<Map<String, dynamic>>[
        <String, dynamic>{
          'path': image.path,
          'name': 'diagram.png',
          'size': 7,
          'mime_type': 'image/png',
        },
        <String, dynamic>{
          'path': notes.path,
          'name': 'notes.md',
          'size': 5,
          'mime_type': 'text/markdown',
        },
      ]);

      final result = await PrismFilePicker(channel: channel).pickFiles();

      expect(result.error, isNull);
      expect(result.attachments, hasLength(2));
      expect(result.attachments.first.path, image.path);
      expect(result.attachments.first.filename, 'diagram.png');
      expect(result.attachments.first.size, 7);
      expect(result.attachments.first.mimeType, 'image/png');
      // The native type for .md is text/markdown; the core accepts text/plain.
      expect(result.attachments.last.mimeType, 'text/plain');
    });

    test('reports an unreadable or empty selection without throwing', () async {
      final empty = File('${dir.path}/empty.txt')..writeAsStringSync('');
      mockFiles(<Map<String, dynamic>>[
        <String, dynamic>{'path': '${dir.path}/missing.txt'},
      ]);

      final missing = await PrismFilePicker(channel: channel).pickFiles();
      expect(missing.error, AttachmentIssue.unreadableFile);

      mockFiles(<Map<String, dynamic>>[
        <String, dynamic>{'path': empty.path, 'name': 'empty.txt'},
      ]);
      final blank = await PrismFilePicker(channel: channel).pickFiles();
      expect(blank.error, AttachmentIssue.invalidData);
    });

    test('cancelled panel is not an error', () async {
      mockFiles(<Map<String, dynamic>>[]);

      final result = await PrismFilePicker(channel: channel).pickFiles();

      expect(result.isCancelled, isTrue);
      expect(result.error, isNull);
    });

    test('missing native handler is a clear picker error', () async {
      final result = await PrismFilePicker(channel: channel).pickFiles();

      expect(result.error, AttachmentIssue.pickerUnavailable);
    });

    test('platform failure is a clear picker error', () async {
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(channel, (call) async {
            throw PlatformException(code: 'broken');
          });

      final result = await PrismFilePicker(channel: channel).pickFiles();

      expect(result.error, AttachmentIssue.pickerFailed);
    });
  });
}
