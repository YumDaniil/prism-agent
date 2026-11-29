import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/core/file_picker.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/theme.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  late Directory dir;
  const channel = MethodChannel(attachmentChannelName);

  setUp(() {
    dir = Directory(
      '/tmp/prism_attach_chat_${DateTime.now().microsecondsSinceEpoch}',
    )..createSync(recursive: true);
  });

  tearDown(() {
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(channel, null);
    if (dir.existsSync()) {
      dir.deleteSync(recursive: true);
    }
  });

  testWidgets('a sent user turn carries its files and the chips clear', (
    tester,
  ) async {
    final image = File('${dir.path}/diagram.png')
      ..writeAsBytesSync(<int>[0x89, 0x50, 0x4E, 0x47]);
    final notes = File('${dir.path}/notes.md')..writeAsStringSync('hello');
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(channel, (call) async {
          return <Map<String, dynamic>>[
            <String, dynamic>{
              'path': image.path,
              'name': 'diagram.png',
              'size': image.lengthSync(),
              'mime_type': 'image/png',
            },
            <String, dynamic>{
              'path': notes.path,
              'name': 'notes.md',
              'size': notes.lengthSync(),
              'mime_type': 'text/markdown',
            },
          ];
        });

    final gateway = FakeGateway();
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);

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
    await tester.pumpAndSettle();
    // The launch may open the floating chat panel; close it so the taps reach
    // the workspace under it (0.1.11.7).
    await closeChatPanel(tester);

    await tester.tap(find.byKey(const Key('composer_attach')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('composer_attachments')), findsOneWidget);
    expect(find.text('diagram.png'), findsOneWidget);
    expect(find.text('notes.md'), findsOneWidget);

    await tester.enterText(
      find.byKey(const Key('composer_input')),
      'Сравни эти два файла',
    );
    await tester.pump();
    await tester.tap(find.byKey(const Key('send_message')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));

    final params = gateway.executeParams.single;
    final attachments = params['attachments'] as List<dynamic>;
    expect(attachments, hasLength(2));
    final first = attachments.first as Map<String, dynamic>;
    expect(first['path'], image.path);
    expect(first['filename'], 'diagram.png');
    expect(first['size'], image.lengthSync());
    expect(first['mime_type'], 'image/png');
    final second = attachments.last as Map<String, dynamic>;
    expect(second['filename'], 'notes.md');
    expect(second['mime_type'], 'text/plain');

    expect(controller.activeSession.messages.first.attachments, hasLength(2));
    expect(find.byKey(const Key('composer_attachments')), findsNothing);
    expect(find.byKey(const Key('message_attachments')), findsOneWidget);
    expect(find.text('diagram.png'), findsOneWidget);
    expect(find.text('notes.md'), findsOneWidget);
  });
}
