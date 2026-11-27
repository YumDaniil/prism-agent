import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/attachments.dart';
import 'package:prism_agent/core/file_picker.dart';
import 'package:prism_agent/ui/theme.dart';
import 'package:prism_agent/ui/widgets/composer.dart';

int _tempCounter = 0;

Directory _tempDir() {
  final dir = Directory(
    '/tmp/prism_composer_test_${DateTime.now().microsecondsSinceEpoch}_'
    '${_tempCounter++}',
  );
  dir.createSync(recursive: true);
  return dir;
}

Future<void> _pumpComposer(
  WidgetTester tester, {
  required PrismComposerSend onSend,
  List<PrismAttachment> initial = const <PrismAttachment>[],
}) async {
  tester.view.physicalSize = const Size(1000, 600);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    MaterialApp(
      theme: buildPrismTheme(),
      home: Scaffold(
        backgroundColor: PrismColors.background,
        body: Align(
          alignment: Alignment.bottomCenter,
          child: PrismComposer(
            isSending: false,
            onSend: onSend,
            initialAttachments: initial,
          ),
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  late Directory dir;
  const channel = MethodChannel(attachmentChannelName);

  setUp(() => dir = _tempDir());

  tearDown(() {
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(channel, null);
    if (dir.existsSync()) {
      dir.deleteSync(recursive: true);
    }
  });

  File writeFile(String name, List<int> bytes) {
    final file = File('${dir.path}/$name')..writeAsBytesSync(bytes);
    return file;
  }

  File sparseFile(String name, int size) {
    final file = File('${dir.path}/$name');
    final handle = file.openSync(mode: FileMode.write);
    handle.truncateSync(size);
    handle.closeSync();
    return file;
  }

  void mockFiles(List<Map<String, dynamic>> rows) {
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(channel, (call) async {
          expect(call.method, 'pickFiles');
          return rows;
        });
  }

  Map<String, dynamic> rowFor(File file) {
    return <String, dynamic>{
      'path': file.path,
      'name': file.uri.pathSegments.last,
      'size': file.lengthSync(),
      'mime_type': '',
    };
  }

  Future<void> pick(WidgetTester tester) async {
    await tester.tap(find.byKey(const Key('composer_attach')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    await tester.pumpAndSettle();
  }

  testWidgets('attach button shows chips with icon, name and size', (
    tester,
  ) async {
    final image = writeFile('diagram.png', <int>[0x89, 0x50, 0x4E, 0x47]);
    final notes = writeFile('notes.md', 'hello'.codeUnits);
    mockFiles(<Map<String, dynamic>>[rowFor(image), rowFor(notes)]);

    await _pumpComposer(tester, onSend: (_, _) {});

    expect(find.byKey(const Key('composer_attachments')), findsNothing);
    await pick(tester);

    expect(find.byKey(const Key('composer_attachments')), findsOneWidget);
    expect(find.text('diagram.png'), findsOneWidget);
    expect(find.text('notes.md'), findsOneWidget);
    expect(find.text('4 Б'), findsOneWidget);
    expect(find.text('5 Б'), findsOneWidget);
    expect(find.byIcon(Icons.image_outlined), findsOneWidget);
    expect(find.byIcon(Icons.description_outlined), findsOneWidget);
    expect(find.byKey(const Key('composer_attachment_0')), findsOneWidget);
    expect(find.byKey(const Key('composer_attachment_1')), findsOneWidget);
  });

  testWidgets('the remove glyph drops one chip and then the row', (
    tester,
  ) async {
    final image = writeFile('diagram.png', <int>[0x89, 0x50, 0x4E, 0x47]);
    final notes = writeFile('notes.md', 'hello'.codeUnits);
    mockFiles(<Map<String, dynamic>>[rowFor(image), rowFor(notes)]);

    await _pumpComposer(tester, onSend: (_, _) {});
    await pick(tester);

    await tester.tap(find.byKey(const Key('composer_attachment_remove_0')));
    await tester.pumpAndSettle();

    expect(find.text('diagram.png'), findsNothing);
    expect(find.text('notes.md'), findsOneWidget);
    expect(find.byKey(const Key('composer_attachment_0')), findsOneWidget);

    await tester.tap(find.byKey(const Key('composer_attachment_remove_0')));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('composer_attachments')), findsNothing);
  });

  testWidgets('more than eight files shows the count error', (tester) async {
    final rows = <Map<String, dynamic>>[];
    for (var index = 0; index < 9; index++) {
      rows.add(rowFor(writeFile('note-$index.txt', 'x'.codeUnits)));
    }
    mockFiles(rows);

    await _pumpComposer(tester, onSend: (_, _) {});
    await pick(tester);

    expect(find.text('Можно прикрепить не более 8 файлов.'), findsOneWidget);
    expect(find.byKey(const Key('composer_attachment_7')), findsOneWidget);
    expect(find.byKey(const Key('composer_attachment_8')), findsNothing);
  });

  testWidgets('an oversized image shows the 8 MiB error and is not added', (
    tester,
  ) async {
    final image = sparseFile('wide.png', AttachmentLimits.maxImageBytes + 1);
    mockFiles(<Map<String, dynamic>>[rowFor(image)]);

    await _pumpComposer(tester, onSend: (_, _) {});
    await pick(tester);

    expect(
      find.text('Размер изображения превышает предел 8 МиБ.'),
      findsOneWidget,
    );
    expect(find.byKey(const Key('composer_attachments')), findsNothing);
  });

  testWidgets('an oversized text document shows the 2 MiB error', (
    tester,
  ) async {
    final document = sparseFile('long.txt', AttachmentLimits.maxTextBytes + 1);
    mockFiles(<Map<String, dynamic>>[rowFor(document)]);

    await _pumpComposer(tester, onSend: (_, _) {});
    await pick(tester);

    expect(
      find.text('Размер текстового документа превышает предел 2 МиБ.'),
      findsOneWidget,
    );
  });

  testWidgets('the total size limit rejects the file that would overflow', (
    tester,
  ) async {
    final first = sparseFile('one.png', AttachmentLimits.maxImageBytes);
    final second = sparseFile('two.png', AttachmentLimits.maxImageBytes);
    final notes = writeFile('notes.txt', List<int>.filled(1024, 0x61));
    mockFiles(<Map<String, dynamic>>[
      rowFor(first),
      rowFor(second),
      rowFor(notes),
    ]);

    await _pumpComposer(tester, onSend: (_, _) {});
    await pick(tester);

    expect(
      find.text('Общий размер вложений превышает предел 16 МиБ.'),
      findsOneWidget,
    );
    expect(find.byKey(const Key('composer_attachment_1')), findsOneWidget);
    expect(find.byKey(const Key('composer_attachment_2')), findsNothing);
  });

  testWidgets('an unsupported format is explained, not swallowed', (
    tester,
  ) async {
    final pdf = writeFile('report.pdf', <int>[0x25, 0x50, 0x44, 0x46]);
    mockFiles(<Map<String, dynamic>>[rowFor(pdf)]);

    await _pumpComposer(tester, onSend: (_, _) {});
    await pick(tester);

    expect(
      find.text(
        'Формат вложения не поддерживается. Используйте PNG, JPEG, GIF, '
        'WebP или текстовый документ UTF-8.',
      ),
      findsOneWidget,
    );
    expect(find.byKey(const Key('composer_attachments')), findsNothing);
  });

  testWidgets('an unreadable file is reported without a crash', (tester) async {
    mockFiles(<Map<String, dynamic>>[
      <String, dynamic>{'path': '${dir.path}/missing.png'},
    ]);

    await _pumpComposer(tester, onSend: (_, _) {});
    await pick(tester);

    expect(
      find.text('Не удалось прочитать выбранное вложение.'),
      findsOneWidget,
    );
  });

  testWidgets('a missing native picker says the picker is unavailable', (
    tester,
  ) async {
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(channel, (call) async {
          throw PlatformException(code: 'channel-error');
        });

    await _pumpComposer(tester, onSend: (_, _) {});
    await pick(tester);

    expect(find.text('Выбор файлов недоступен в этой сборке.'), findsOneWidget);
  });

  testWidgets('send passes attachments, clears the chips and the field', (
    tester,
  ) async {
    final image = writeFile('diagram.png', <int>[0x89, 0x50, 0x4E, 0x47]);
    final notes = writeFile('notes.md', 'hello'.codeUnits);
    mockFiles(<Map<String, dynamic>>[rowFor(image), rowFor(notes)]);
    String? sentText;
    List<PrismAttachment>? sentAttachments;

    await _pumpComposer(
      tester,
      onSend: (text, attachments) {
        sentText = text;
        sentAttachments = attachments;
      },
    );
    await pick(tester);
    await tester.enterText(
      find.byKey(const Key('composer_input')),
      'Посмотри вложения',
    );
    await tester.pump();
    await tester.tap(find.byKey(const Key('send_message')));
    await tester.pumpAndSettle();

    expect(sentText, 'Посмотри вложения');
    expect(sentAttachments, hasLength(2));
    expect(sentAttachments!.first.filename, 'diagram.png');
    expect(sentAttachments!.last.filename, 'notes.md');
    expect(find.byKey(const Key('composer_attachments')), findsNothing);
    expect(
      tester
          .widget<TextField>(find.byKey(const Key('composer_input')))
          .controller!
          .text,
      isEmpty,
    );
  });

  testWidgets('removing a file clears the previous limit error', (
    tester,
  ) async {
    final rows = <Map<String, dynamic>>[];
    for (var index = 0; index < 9; index++) {
      rows.add(rowFor(writeFile('note-$index.txt', 'x'.codeUnits)));
    }
    mockFiles(rows);

    await _pumpComposer(tester, onSend: (_, _) {});
    await pick(tester);
    expect(find.byKey(const Key('composer_attachment_error')), findsOneWidget);

    await tester.tap(find.byKey(const Key('composer_attachment_remove_0')));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('composer_attachment_error')), findsNothing);
  });
}
