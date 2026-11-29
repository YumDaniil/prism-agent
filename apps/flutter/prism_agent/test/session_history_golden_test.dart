import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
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

ChatController _sidebarController(DateTime now) {
  final gateway = FakeGateway(
    sessionRows: <Map<String, dynamic>>[
      _row(
        id: 'today-1',
        title: 'История чатов из ядра',
        startedAt: _at(now, 0, hour: 9),
        lastActive: _at(now, 0, hour: 14, minute: 20),
        preview: 'Список сеансов приходит из session.list',
        messageCount: 12,
      ),
      _row(
        id: 'today-2',
        title: 'Проверка сборки',
        startedAt: _at(now, 0, hour: 11),
        lastActive: _at(now, 0, hour: 12),
        preview: 'flutter test — 233 теста зелёные',
        messageCount: 6,
      ),
      _row(
        id: 'yesterday-1',
        title: 'Разбор падения CI',
        startedAt: _at(now, 1, hour: 18),
        lastActive: _at(now, 1, hour: 19),
        preview: 'Причина — часовой пояс в тесте',
        messageCount: 8,
      ),
      _row(
        id: 'earlier-1',
        title: 'Макет сайдбара',
        startedAt: _at(now, 5, hour: 10),
        lastActive: _at(now, 5, hour: 11),
        preview: 'Группы Сегодня / Вчера / Ранее',
        messageCount: 4,
      ),
    ],
  );
  final controller = ChatController(
    gateway: gateway,
    autoConnect: false,
    clock: () => now,
  );
  controller.activeSession.messages.add(
    ChatMessage(role: ChatRole.user, text: 'черновик'),
  );
  // Keep the draft's position deterministic: the golden fixture uses a fixed
  // afternoon clock, while a ChatSession created by the constructor stamps
  // `DateTime.now()`. Without this the row order depends on the wall clock.
  controller.activeSession.lastActive = _at(now, 0, hour: 13);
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
    final supported =
        Platform.isMacOS && File('/System/Library/Fonts/SFNS.ttf').existsSync();
    if (!supported) {
      return;
    }
    await _loadFont('SF Pro', '/System/Library/Fonts/SFNS.ttf');
    await _loadFont('SF Mono', '/System/Library/Fonts/SFNSMono.ttf');
    // `⌘` is missing from the SF Mono subset and falls back to this font.
    await _loadFont('Apple Symbols', '/System/Library/Fonts/Apple Symbols.ttf');
    await _loadMaterialIcons();
  });

  testWidgets('golden: sidebar with session date groups', (tester) async {
    final now = DateTime(2026, 11, 19, 15);
    final controller = _sidebarController(now);
    addTearDown(controller.dispose);
    await controller.connect();
    await controller.openSession('stored-today-1');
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

    await expectLater(
      find.byType(ChatSidebar),
      matchesGoldenFile('goldens/sidebar_sessions.png'),
    );
  }, skip: !hostIsMacOS);

  testWidgets('golden: opened session with core history', (tester) async {
    final now = DateTime(2026, 11, 19, 15);
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      sessionRows: <Map<String, dynamic>>[
        _row(
          id: 'history-1',
          title: 'История чатов из ядра',
          startedAt: _at(now, 0, hour: 9),
          lastActive: _at(now, 0, hour: 14),
          preview: 'Открываю сохранённый сеанс',
          messageCount: 5,
        ),
      ],
      sessionHistories: <String, List<Map<String, dynamic>>>{
        'history-1': <Map<String, dynamic>>[
          <String, dynamic>{
            'role': 'user',
            'text':
                'Проверь, почему история пропадает после перезапуска. '
                'Скриншот приложен.\n@image:/tmp/prism-history.png',
            'timestamp': _epoch(DateTime(2026, 11, 19, 9, 30)),
          },
          <String, dynamic>{
            'role': 'assistant',
            'text': '',
            'reasoning':
                'Сначала смотрю, что список сеансов читается из ядра, '
                'затем проверяю, что сообщения подтягиваются из сохранённой '
                'истории, а не из памяти клиента.',
            'timestamp': _epoch(DateTime(2026, 11, 19, 9, 31)),
          },
          <String, dynamic>{
            'role': 'tool',
            'name': 'read_file',
            'timestamp': _epoch(DateTime(2026, 11, 19, 9, 32)),
            'context': '{"path": "lib/core/chat_controller.dart"}',
            'args': <String, dynamic>{'path': 'lib/core/chat_controller.dart'},
          },
          <String, dynamic>{
            'role': 'assistant',
            'text':
                'Список теперь приходит из `session.list`, а открытие '
                'сеанса вызывает `session.resume` и рисует историю теми же '
                'компонентами, что и живые сообщения.\n\n'
                'Переключение между чатами сохраняет уже загруженную ленту '
                'каждого чата — повторный запрос истории не нужен.',
            'reasoning': 'Данные приходят из ядра, локальных заглушек нет.',
            'timestamp': _epoch(DateTime(2026, 11, 19, 9, 33)),
          },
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
    // Same wall-clock pin as the sidebar golden: the draft must sort below the
    // stored session whose fixture time is fixed at 14:00.
    controller.activeSession.lastActive = _at(now, 0, hour: 8);
    await controller.connect();
    await controller.openSession('stored-history-1');

    tester.view.physicalSize = const Size(1280, 820);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(
      MaterialApp(
        debugShowCheckedModeBanner: false,
        theme: _goldenTheme(),
        home: ChatScreen(controller: controller),
      ),
    );
    await tester.pumpAndSettle();
    // Expand the restored process block so the golden proves the tool cards
    // are replayed, not just the answer text.
    await tester.tap(find.byKey(const Key('process_section_toggle')));
    await tester.pumpAndSettle();

    await expectLater(
      find.byType(ChatScreen),
      matchesGoldenFile('goldens/session_history.png'),
    );
  }, skip: !hostIsMacOS);
}
