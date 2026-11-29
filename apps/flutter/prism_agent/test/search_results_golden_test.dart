import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/ui/theme.dart';
import 'package:prism_agent/ui/widgets/chat_sidebar.dart';

import 'support/fake_gateway.dart';
import 'support/platform_keys.dart';
import 'support/sidebar_panel.dart';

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

DateTime _at(DateTime now, int daysAgo, {int hour = 12, int minute = 0}) {
  final day = now.subtract(Duration(days: daysAgo));
  return DateTime(day.year, day.month, day.day, hour, minute);
}

double _epoch(DateTime time) => time.millisecondsSinceEpoch / 1000.0;

Map<String, dynamic> _row({
  required String id,
  required String title,
  required DateTime startedAt,
  required DateTime lastActive,
  String preview = '',
  int messageCount = 0,
}) {
  return <String, dynamic>{
    'id': id,
    'title': title,
    'preview': preview,
    'started_at': _epoch(startedAt),
    'last_active': _epoch(lastActive),
    'message_count': messageCount,
    'source': 'prism',
  };
}

Map<String, dynamic> _hit({
  required int messageId,
  required String sessionId,
  required String sessionTitle,
  required String role,
  required String snippet,
  required DateTime at,
  required int start,
  required int end,
}) {
  return <String, dynamic>{
    'message_id': messageId,
    'session_id': sessionId,
    'session_title': sessionTitle,
    'role': role,
    'snippet': snippet,
    'highlights': <Map<String, dynamic>>[
      <String, dynamic>{'start': start, 'end': end},
    ],
    'timestamp': _epoch(at),
    'source': 'prism',
  };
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

  testWidgets('golden: sidebar with mixed title and message search results', (
    tester,
  ) async {
    final now = DateTime(2026, 11, 19, 15);
    final gateway = FakeGateway(
      sessionRows: <Map<String, dynamic>>[
        _row(
          id: 'search-1',
          title: 'Поиск по истории',
          startedAt: _at(now, 0, hour: 9),
          lastActive: _at(now, 0, hour: 14, minute: 20),
          preview: 'Расширяем строку поиска',
          messageCount: 18,
        ),
        _row(
          id: 'search-2',
          title: 'Отчёт по релизу',
          startedAt: _at(now, 0, hour: 10),
          lastActive: _at(now, 0, hour: 13, minute: 5),
          preview: 'Проверили лимит результатов',
          messageCount: 12,
        ),
        _row(
          id: 'search-3',
          title: 'Разбор падения CI',
          startedAt: _at(now, 1, hour: 11),
          lastActive: _at(now, 1, hour: 16),
          preview: 'Логи линковки',
          messageCount: 7,
        ),
      ],
      searchResultsByQuery: <String, List<Map<String, dynamic>>>{
        'поиск': <Map<String, dynamic>>[
          _hit(
            messageId: 41,
            sessionId: 'search-2',
            sessionTitle: 'Отчёт по релизу',
            role: 'assistant',
            snippet: 'Лимит поиска — 50 результатов, запрос уходит на сервер.',
            at: _at(now, 0, hour: 13, minute: 5),
            start: 7,
            end: 13,
          ),
          _hit(
            messageId: 18,
            sessionId: 'search-2',
            sessionTitle: 'Отчёт по релизу',
            role: 'user',
            snippet: 'Проверь, что поиск по сообщениям не ломает esc-символы.',
            at: _at(now, 0, hour: 12, minute: 40),
            start: 18,
            end: 24,
          ),
          _hit(
            messageId: 9,
            sessionId: 'search-3',
            sessionTitle: 'Разбор падения CI',
            role: 'assistant',
            snippet: 'Поиск в логах показал таймаут на шаге линковки.',
            at: _at(now, 1, hour: 15, minute: 30),
            start: 0,
            end: 6,
          ),
        ],
      },
    );
    final controller = ChatController(
      gateway: gateway,
      autoConnect: false,
      clock: () => now,
    );
    addTearDown(controller.dispose);
    controller.activeSession.messages.add(
      ChatMessage(role: ChatRole.user, text: 'черновик'),
    );
    await controller.connect();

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
    await openChatPanel(tester);
    await tester.enterText(find.byKey(const Key('sidebar_search')), 'поиск');
    await tester.pump(const Duration(milliseconds: 260));
    await tester.pumpAndSettle();

    await expectLater(
      find.byType(ChatSidebar),
      matchesGoldenFile('goldens/sidebar_search_results.png'),
    );
  }, skip: !hostIsMacOS);
}
