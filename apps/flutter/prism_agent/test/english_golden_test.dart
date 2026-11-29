import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/i18n/prism_i18n.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/theme.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';
import 'support/platform_keys.dart';

/// English snapshots for the three key screens. Russian goldens stay in
/// `test/goldens/` and remain the default-language contract.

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

final bool _supported =
    Platform.isMacOS && File('/System/Library/Fonts/SFNS.ttf').existsSync();

ThemeData _goldenTheme() {
  final base = buildPrismTheme();
  return base.copyWith(
    textTheme: base.textTheme.apply(fontFamily: 'SF Pro'),
    primaryTextTheme: base.primaryTextTheme.apply(fontFamily: 'SF Pro'),
  );
}

Future<ChatController> _pumpEnglish(
  WidgetTester tester, {
  double height = 820,
}) async {
  tester.view.physicalSize = Size(1280, height);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);

  PrismI18n.instance.setLanguage(PrismLanguage.english, notify: false);
  addTearDown(() {
    PrismI18n.instance.setLanguage(PrismLanguage.russian, notify: false);
  });

  final controller = ChatController(
    gateway: FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['claude-sonnet-4.5', 'claude-opus-4.1'],
    ),
    autoConnect: false,
  );
  addTearDown(controller.dispose);
  await controller.connect();

  await tester.pumpWidget(
    MaterialApp(
      debugShowCheckedModeBanner: false,
      theme: _goldenTheme(),
      home: ChatScreen(controller: controller),
    ),
  );
  await tester.pumpAndSettle();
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

  setUpAll(() async {
    if (!_supported) {
      return;
    }
    await _loadFont('SF Pro', '/System/Library/Fonts/SFNS.ttf');
    await _loadFont('SF Mono', '/System/Library/Fonts/SFNSMono.ttf');
    await _loadFont('Apple Symbols', '/System/Library/Fonts/Apple Symbols.ttf');
    await _loadMaterialIcons();
  });

  testWidgets('golden: empty chat in English', (tester) async {
    await _pumpEnglish(tester);

    expect(find.text('New Chat'), findsWidgets);
    expect(find.text('Message Prism…'), findsOneWidget);

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens_en/empty_chat.png'),
    );
  }, skip: !_supported);

  testWidgets('golden: settings in English', (tester) async {
    await _pumpEnglish(tester, height: 1400);

    // The chat panel floats over the workspace (0.1.11.7): open it,
    // then press the bottom destination.
    await openChatPanel(tester);
    await tester.tap(find.byKey(const Key('sidebar_settings')));
    await tester.pumpAndSettle();

    expect(find.text('Interface language'), findsOneWidget);
    expect(
      tester.widget<Text>(find.byKey(const Key('settings_heading'))).data,
      'General',
    );

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens_en/settings_general.png'),
    );
  }, skip: !_supported);

  testWidgets('golden: command center in English', (tester) async {
    await _pumpEnglish(tester);

    // The chat panel floats over the workspace (0.1.11.7): open it,
    // then press the bottom destination.
    await openChatPanel(tester);
    await tester.tap(find.byKey(const Key('sidebar_command_center')));
    await tester.pumpAndSettle();

    expect(find.text('Command Center'), findsWidgets);

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens_en/command_center.png'),
    );
  }, skip: !_supported);
}
