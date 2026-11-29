import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/attachments.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/ui/theme.dart';
import 'package:prism_agent/ui/widgets/composer.dart';
import 'package:prism_agent/ui/widgets/message_bubble.dart';

import 'support/platform_keys.dart';

/// Same font/bootstrap as `golden_test.dart`: the PNGs are rendered offscreen
/// with the macOS UI font, and the test is skipped on hosts that lack it.
Future<void> _loadFont(String family, String path) async {
  final bytes = await File(path).readAsBytes();
  final loader = FontLoader(family)
    ..addFont(Future<ByteData>.value(ByteData.sublistView(bytes)));
  await loader.load();
}

Future<void> _loadMaterialIcons() async {
  final root = Platform.environment['FLUTTER_ROOT'];
  final candidates = <String>[
    if (root != null && root.isNotEmpty)
      '$root/bin/cache/artifacts/material_fonts/MaterialIcons-Regular.otf',
    '/opt/homebrew/share/flutter/bin/cache/artifacts/material_fonts/MaterialIcons-Regular.otf',
  ];
  for (final path in candidates) {
    if (File(path).existsSync()) {
      await _loadFont('MaterialIcons', path);
      return;
    }
  }
}

ThemeData _goldenTheme() {
  final base = buildPrismTheme();
  return base.copyWith(
    textTheme: base.textTheme.apply(fontFamily: 'SF Pro'),
    primaryTextTheme: base.primaryTextTheme.apply(fontFamily: 'SF Pro'),
  );
}

Future<void> _pump(
  WidgetTester tester,
  Widget child, {
  required Size size,
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    MaterialApp(
      debugShowCheckedModeBanner: false,
      theme: _goldenTheme(),
      home: Scaffold(backgroundColor: PrismColors.background, body: child),
    ),
  );
  await tester.pumpAndSettle();
}

List<PrismAttachment> _twoAttachments() {
  return <PrismAttachment>[
    PrismAttachment.fromFile(
      path: '/tmp/diagram.png',
      filename: 'diagram.png',
      size: 862_208,
    ),
    PrismAttachment.fromFile(
      path: '/tmp/release-notes.md',
      filename: 'release-notes.md',
      size: 1_468_006,
    ),
  ];
}

/// The golden PNGs are rendered with the macOS UI font and were captured on
/// macOS; on another host the pixels differ and the comparison is meaningless.
/// The suites still built their widgets before, because a `skip:` on each test
/// is only read when that test starts and `setUpAll` ran regardless — the first
/// pump then outlived the `testWidgets` timeout on Windows. `main` returns
/// before the suite declares anything, so the runner reports «skipped».
final bool goldenSupportedOnThisHost = hostIsMacOS;

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  if (!goldenSupportedOnThisHost) {
    return;
  }

  final supported =
      Platform.isMacOS && File('/System/Library/Fonts/SFNS.ttf').existsSync();

  setUpAll(() async {
    if (!supported) {
      return;
    }
    await _loadFont('SF Pro', '/System/Library/Fonts/SFNS.ttf');
    await _loadFont('SF Mono', '/System/Library/Fonts/SFNSMono.ttf');
    await _loadFont('Apple Symbols', '/System/Library/Fonts/Apple Symbols.ttf');
    await _loadMaterialIcons();
  });

  testWidgets('golden: composer with two attachment chips', (tester) async {
    final text = TextEditingController(
      text: 'Сравни схему и заметки к релизу.',
    );
    addTearDown(text.dispose);

    await _pump(
      tester,
      Align(
        alignment: Alignment.bottomCenter,
        child: PrismComposer(
          isSending: false,
          onSend: (_, _) {},
          controller: text,
          modelName: 'anthropic/claude-sonnet-4.5',
          modelLabel: 'Claude Sonnet 4.5',
          reasoningLevel: 'medium',
          initialAttachments: _twoAttachments(),
        ),
      ),
      size: const Size(1100, 190),
    );

    expect(find.text('diagram.png'), findsOneWidget);
    expect(find.text('release-notes.md'), findsOneWidget);
    expect(find.text('842 КБ'), findsOneWidget);
    expect(find.text('1,4 МБ'), findsOneWidget);

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens/composer_attachments.png'),
    );
  }, skip: !supported);

  testWidgets('golden: user message with an attachment', (tester) async {
    final message = ChatMessage(
      role: ChatRole.user,
      text: 'Сравни схему и заметки к релизу.',
      attachments: _twoAttachments(),
      createdAt: DateTime(2026, 11, 19, 12, 41),
    );

    await _pump(
      tester,
      Align(
        alignment: Alignment.topCenter,
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: SizedBox(
            width: 760,
            child: MessageBubble(message: message, fontSize: 13),
          ),
        ),
      ),
      size: const Size(820, 320),
    );

    expect(find.byKey(const Key('message_attachments')), findsOneWidget);
    expect(find.text('diagram.png'), findsOneWidget);
    expect(find.text('release-notes.md'), findsOneWidget);

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens/user_message_attachments.png'),
    );
  }, skip: !supported);
}
