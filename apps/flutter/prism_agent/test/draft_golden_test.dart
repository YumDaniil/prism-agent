import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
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

double _epoch(DateTime time) => time.millisecondsSinceEpoch / 1000.0;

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
    final supported =
        Platform.isMacOS && File('/System/Library/Fonts/SFNS.ttf').existsSync();
    if (!supported) {
      return;
    }
    await _loadFont('SF Pro', '/System/Library/Fonts/SFNS.ttf');
    await _loadFont('SF Mono', '/System/Library/Fonts/SFNSMono.ttf');
    await _loadFont('Apple Symbols', '/System/Library/Fonts/Apple Symbols.ttf');
    await _loadMaterialIcons();
  });

  testWidgets('golden: sidebar with a draft and one saved chat', (
    tester,
  ) async {
    final now = DateTime(2026, 11, 19, 15);
    final gateway = FakeGateway(
      sessionRows: <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'today-1',
          'title': 'История чатов из ядра',
          'preview': 'Список сеансов приходит из session.list',
          'started_at': _epoch(DateTime(2026, 11, 19, 9)),
          'last_active': _epoch(DateTime(2026, 11, 19, 14, 20)),
          'message_count': 12,
          'source': 'prism',
        },
      ],
    );
    final controller = ChatController(
      gateway: gateway,
      autoConnect: false,
      clock: () => now,
    );
    addTearDown(controller.dispose);
    await controller.connect();

    // The launch restore opens the saved chat; the golden is about the sidebar,
    // so put the untouched draft back on screen. It stays local: no
    // `session.create` has run for it.
    final draft = controller.sessions.firstWhere((session) => session.isDraft);
    draft.lastActive = DateTime(2026, 11, 19, 14, 50);
    controller.selectChat(draft.id);
    expect(gateway.createCalls, 0);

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
          body: SizedBox(
            width: 268,
            height: 760,
            child: ChatSidebar(
              controller: controller,
              onNewChat: () {},
              onSelectChat: controller.selectChat,
              onOpenCommandCenter: () {},
              onOpenSettings: () {},
            ),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    // 0.1.11.7: a draft lives only in the tab strip — the chat list holds
    // stored chats, so the draft must NOT have a session tile here.
    expect(find.byKey(Key('session_tile_${draft.id}')), findsNothing);
    expect(find.text('Черновик'), findsNothing);
    expect(find.text('История чатов из ядра'), findsOneWidget);

    await expectLater(
      find.byType(ChatSidebar),
      matchesGoldenFile('goldens/sidebar_draft_and_chat.png'),
    );
  }, skip: !hostIsMacOS);
}
