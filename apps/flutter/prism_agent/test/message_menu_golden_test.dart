import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/gestures.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/theme.dart';

import 'support/fake_gateway.dart';
import 'support/platform_keys.dart';

/// Offscreen render of the message context menu. No window is opened; the PNG
/// is produced by `flutter test --update-goldens`.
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

  // The PNG was captured on macOS; off it the pixels differ and the check is
  // meaningless. A `skip` says so in the report, a bare `return` hides it.
  final supported = hostIsMacOS;

  setUpAll(() async {
    if (!supported) {
      return;
    }
    await _loadFont('SF Pro', '/System/Library/Fonts/SFNS.ttf');
    await _loadFont('SF Mono', '/System/Library/Fonts/SFNSMono.ttf');
    await _loadFont('Apple Symbols', '/System/Library/Fonts/Apple Symbols.ttf');
    await _loadMaterialIcons();
  });

  testWidgets('golden: message context menu', (tester) async {
    tester.view.physicalSize = const Size(1280, 820);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    final controller = ChatController(
      gateway: FakeGateway(modelIds: const <String>['model-a']),
      autoConnect: false,
    );
    addTearDown(controller.dispose);
    final session = controller.activeSession;
    session.title = 'План релиза';
    session.messages.addAll(<ChatMessage>[
      ChatMessage(
        role: ChatRole.user,
        text: 'Собери план релиза',
        createdAt: DateTime(2026, 11, 19, 10, 0),
      ),
      ChatMessage(
        role: ChatRole.assistant,
        text:
            '## План\n\n'
            '1. Собрать сборку\n'
            '2. Прогнать 311 тестов\n'
            '3. Проверить меню и горячие клавиши',
        createdAt: DateTime(2026, 11, 19, 10, 1),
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

    // Right-click the block padding above the body: the menu is the same, and
    // no text-selection handle is painted into the golden.
    final bodyTopLeft = tester.getTopLeft(
      find.byKey(const Key('assistant_message_text')),
    );
    await tester.tapAt(
      bodyTopLeft + const Offset(24, -6),
      buttons: kSecondaryButton,
    );
    await tester.pumpAndSettle();

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens/message_context_menu.png'),
    );

    // Dismiss the route so no timer or overlay outlives the test.
    await tester.sendKeyEvent(LogicalKeyboardKey.escape);
    await tester.pumpAndSettle();
  }, skip: !supported);
}
