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

/// Golden rendering runs offscreen through `flutter test`: no window opens and
/// no real core process starts. Fonts are loaded explicitly so the PNG matches
/// the app instead of the test placeholder.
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

const List<Map<String, dynamic>> _catalog = <Map<String, dynamic>>[
  <String, dynamic>{
    'name': 'style',
    'description': 'Короткие и прямые формулировки без воды и канцелярита.',
    'category': 'writing',
    'enabled': true,
  },
  <String, dynamic>{
    'name': 'editing',
    'description': 'Правка черновика: структура, ритм, точность формулировок.',
    'category': 'writing',
    'enabled': true,
  },
  <String, dynamic>{
    'name': 'ticktick',
    'description': 'Планирование задач и колонок в TickTick через API.',
    'category': 'productivity',
    'enabled': false,
  },
];

const String _styleBody = '''
# Style

Пиши коротко и прямо. Одна мысль — одно предложение.

## Правила

- Убирай вводные конструкции: «стоит отметить», «важно понимать».
- Не повторяй вопрос пользователя.
- Называй вещи своими именами: «файл», «запрос», «ошибка».
- Если факт не проверен, скажи об этом прямо.

## Пример

Плохо: «Хотелось бы отметить, что данный подход может быть полезен».
Хорошо: «Подход экономит один шаг».
''';

Future<void> _openSkillsGolden(WidgetTester tester) async {
  tester.view.physicalSize = const Size(1280, 820);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final controller = ChatController(
    gateway: FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['claude-sonnet-4.5'],
      skillRows: _catalog,
      skillBodies: const <String, String>{'style': _styleBody},
    ),
  );
  addTearDown(controller.dispose);
  await tester.pumpWidget(
    MaterialApp(
      debugShowCheckedModeBanner: false,
      theme: _goldenTheme(),
      home: ChatScreen(controller: controller),
    ),
  );
  await tester.pumpAndSettle();
  // The chat panel floats over the workspace (0.1.11.7): open it,
  // then press the bottom destination.
  await openChatPanel(tester);
  await tester.tap(find.byKey(const Key('sidebar_settings')));
  await tester.pumpAndSettle();
  await tester.tap(find.byKey(const Key('settings_nav_skills')));
  await tester.pumpAndSettle();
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

  final supported = Platform.isMacOS;

  setUpAll(() async {
    if (!supported) {
      return;
    }
    await _loadFont('SF Pro', '/System/Library/Fonts/SFNS.ttf');
    await _loadFont('SF Mono', '/System/Library/Fonts/SFNSMono.ttf');
    await _loadMaterialIcons();
  });

  testWidgets('golden: skills list', (tester) async {
    await _openSkillsGolden(tester);

    await expectLater(
      find.byType(ChatScreen),
      matchesGoldenFile('goldens/settings_skills_list.png'),
    );
  }, skip: !supported);

  testWidgets('golden: skill card', (tester) async {
    await _openSkillsGolden(tester);

    await tester.ensureVisible(
      find.byKey(const Key('settings_skill_row_style')),
    );
    await tester.tap(find.byKey(const Key('settings_skill_row_style')));
    await tester.pumpAndSettle();

    await expectLater(
      find.byType(ChatScreen),
      matchesGoldenFile('goldens/settings_skill_detail.png'),
    );
  }, skip: !supported);
}
