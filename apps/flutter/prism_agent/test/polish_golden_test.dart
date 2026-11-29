import 'dart:async';
import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/core/chat_export.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/theme.dart';
import 'package:prism_agent/ui/widgets/chat_sidebar.dart';

import 'support/fake_gateway.dart';
import 'support/platform_keys.dart';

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

/// The golden PNGs are rendered with the macOS UI font and were captured on
/// macOS; on another host the pixels differ and the comparison is meaningless.
/// The suites still built their widgets before, because a `skip:` on each test
/// is only read when that test starts and `setUpAll` ran regardless — the first
/// pump then outlived the `testWidgets` timeout on Windows. `main` returns
/// before the suite declares anything, so the runner reports «skipped».
final bool goldenSupportedOnThisHost = hostIsMacOS;

void main() {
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

  testWidgets('golden: sidebar skeleton while sessions load', (tester) async {
    final gate = Completer<void>();
    final controller = ChatController(
      gateway: FakeGateway(sessionListGate: gate.future),
      autoConnect: false,
    );
    addTearDown(controller.dispose);
    unawaited(controller.connect());

    tester.view.physicalSize = const Size(268, 760);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(
      MaterialApp(
        debugShowCheckedModeBanner: false,
        theme: _goldenTheme(),
        home: Scaffold(
          backgroundColor: PrismColors.background,
          body: AnimatedBuilder(
            animation: controller,
            builder: (context, _) => ChatSidebar(
              controller: controller,
              onNewChat: () {},
              onSelectChat: (_) {},
              onOpenCommandCenter: () {},
              onOpenSettings: () {},
            ),
          ),
        ),
      ),
    );
    // No `pumpAndSettle`: the refresh spinner is a live indicator. Three
    // frames cover the 220 ms skeleton fade and leave the spinner mid-turn.
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 260));

    expect(find.byKey(const Key('session_list_loading')), findsOneWidget);
    await expectLater(
      find.byType(ChatSidebar),
      matchesGoldenFile('goldens/sidebar_loading_skeleton.png'),
    );

    gate.complete();
    await tester.pumpAndSettle();
  }, skip: !supported);

  testWidgets('golden: JSON export confirmation with its path', (tester) async {
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      modelIds: const <String>['claude-sonnet-4.5'],
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();
    final session = controller.activeSession;
    session.title = 'Экспорт переписки';
    session.messages.addAll(<ChatMessage>[
      ChatMessage(
        role: ChatRole.user,
        text: 'Сохрани этот разбор в JSON, пожалуйста.',
        createdAt: DateTime(2026, 11, 19, 18, 28),
      ),
      ChatMessage(
        role: ChatRole.assistant,
        text:
            'Экспорт пишет роли, текст, вложения и время в тот же файл, '
            'который открывает Markdown.',
        createdAt: DateTime(2026, 11, 19, 18, 29),
      ),
    ]);

    tester.view.physicalSize = const Size(1280, 820);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(
      MaterialApp(
        debugShowCheckedModeBanner: false,
        theme: _goldenTheme(),
        home: ChatScreen(
          controller: controller,
          exportSession:
              (session, {format = ChatExportFormat.markdown}) async =>
                  const ChatExportResult.saved(
                    '/Users/prism/Documents/Prism/Exports/'
                    'Экспорт переписки-20261119-183000.json',
                  ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    await pressCommandKey(tester, LogicalKeyboardKey.period);
    await tester.tap(find.byKey(const Key('command_center_nav_actions')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('command_center_export_json')));
    await tester.pumpAndSettle();

    expect(
      find.textContaining('Сохранено (JSON): /Users/prism/Documents'),
      findsOneWidget,
    );
    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens/export_json_confirmation.png'),
    );
  }, skip: !supported);
}
