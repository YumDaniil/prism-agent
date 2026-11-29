import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/theme.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';
import 'support/platform_keys.dart';

/// Goldens for the two surfaces this release adds: the header mode picker and
/// the composer's action catalog. Both live in the root overlay, so the app —
/// not the `ChatScreen` subtree — is captured. Rendered offscreen by
/// `flutter test`; no window and no core process.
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

Future<ChatController> _pumpGolden(WidgetTester tester) async {
  tester.view.physicalSize = const Size(1280, 820);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final controller = ChatController(
    gateway: FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      modelIds: const <String>['claude-sonnet-4.5'],
    ),
    autoConnect: false,
  );
  await controller.connect();
  final session = controller.activeSession;
  session.title = 'Режимы и действия ядра';
  session.messages.addAll(<ChatMessage>[
    ChatMessage(
      role: ChatRole.user,
      text: 'Разложи переезд на шаги и проверь риски.',
      createdAt: DateTime(2026, 11, 19, 10, 4),
    ),
    ChatMessage(
      role: ChatRole.assistant,
      text:
          'Черновик плана готов: сначала инвентаризация, затем упаковка, '
          'перевозка и приёмка. Риски — сроки доставки и доступ к лифту.',
      createdAt: DateTime(2026, 11, 19, 10, 5),
    ),
  ]);
  await tester.pumpWidget(
    MaterialApp(
      debugShowCheckedModeBanner: false,
      theme: _goldenTheme(),
      home: ChatScreen(controller: controller),
    ),
  );
  await tester.pumpAndSettle();
  // 0.1.11.7: the chat panel floats over the workspace; goldens want it out of
  // the way so the shot shows the workspace itself.
  await closeChatPanel(tester);
  return controller;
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
    await _loadMaterialIcons();
  });

  testWidgets('golden: core mode picker', (tester) async {
    final controller = await _pumpGolden(tester);
    addTearDown(controller.dispose);

    await tester.tap(find.byKey(const Key('mode_chip')));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('mode_picker_panel')), findsOneWidget);
    expect(find.text('Кодер'), findsOneWidget);

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens/mode_picker_menu.png'),
    );
  }, skip: !supported);

  testWidgets('golden: core mode actions', (tester) async {
    final controller = await _pumpGolden(tester);
    addTearDown(controller.dispose);

    controller.selectAction(controller.modeActions[1]);
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('composer_actions_chip')));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('mode_actions_panel')), findsOneWidget);
    expect(find.text('Разбор'), findsWidgets);

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens/mode_actions_list.png'),
    );
  }, skip: !supported);
}
