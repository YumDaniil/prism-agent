import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/core/gateway_client.dart';
import 'package:prism_agent/core/release_info.dart';
import 'package:prism_agent/core/tool_activity.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/theme.dart';
import 'package:prism_agent/ui/widgets/settings_window.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';
import 'support/platform_keys.dart';

/// Golden tests render offscreen through `flutter test`: no window is opened and
/// no real core process is started. The system UI font is loaded explicitly so
/// the PNG looks like the app instead of the test placeholder font.
Future<void> _loadFont(String family, String path) async {
  final bytes = await File(path).readAsBytes();
  final loader = FontLoader(family)
    ..addFont(Future<ByteData>.value(ByteData.sublistView(bytes)));
  await loader.load();
}

/// The engine bundle used by `flutter test` does not ship the icon font, so the
/// goldens would otherwise be full of tofu boxes.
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

ThemeData _goldenTheme({Brightness brightness = Brightness.dark}) {
  final base = buildPrismTheme(brightness: brightness);
  return base.copyWith(
    textTheme: base.textTheme.apply(fontFamily: 'SF Pro'),
    primaryTextTheme: base.primaryTextTheme.apply(fontFamily: 'SF Pro'),
  );
}

Future<void> _pumpGolden(
  WidgetTester tester,
  ChatController controller, {
  double height = 820,
  double width = 1280,
  ThemeData? theme,
}) async {
  tester.view.physicalSize = Size(width, height);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    MaterialApp(
      debugShowCheckedModeBanner: false,
      theme: theme ?? _goldenTheme(),
      home: ChatScreen(controller: controller),
    ),
  );
  await tester.pumpAndSettle();
  // 0.1.11.7: the chat panel is an overlay. Golden shots of the workspace
  // must show it undimmed, so close the panel whenever it launched open.
  await closeChatPanel(tester);
}

/// One finished answer with a settled reasoning channel. Both the collapsed
/// and expanded goldens use the same text, so the pair differs only by the tap.
ChatController _completedReasoningController() {
  final controller = ChatController(
    gateway: FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      modelIds: const <String>['claude-sonnet-4.5', 'claude-opus-4.1'],
    ),
    autoConnect: false,
  );
  final session = controller.activeSession;
  session.title = 'Почему падает CI';
  session.messages.addAll(<ChatMessage>[
    ChatMessage(
      role: ChatRole.user,
      text:
          'Сборка зелёная локально, но падает только на CI. Где искать '
          'причину?',
      createdAt: DateTime(2026, 11, 19, 9, 38),
    ),
    ChatMessage(
      role: ChatRole.assistant,
      reasoning:
          'Сначала сравниваю окружения: локальный запуск и CI используют '
          'разные часовые пояса.\n\n'
          'В CI выставлена TZ=UTC, а тест «ответ за 2 секунды» сравнивает '
          'локальное время с временем сервера. Разница в три часа и даёт '
          'падение.\n\n'
          'Дальше проверю, нет ли такой же привязки в других тестах.',
      text:
          'Причина — часовой пояс. В CI выставлена `TZ=UTC`, а тест '
          'сравнивает локальное время с временем сервера.\n\n'
          'Зафиксируйте `TZ` в конфигурации теста или сравнивайте '
          'UTC-значения — падение уйдёт.',
      createdAt: DateTime(2026, 11, 19, 9, 39),
    ),
  ]);
  return controller;
}

/// One answer whose process is a real chronology: a reasoning fragment, then
/// a terminal call and a file read, each with its own card. The same builder
/// feeds the collapsed and expanded goldens, so the pair differs only by taps.
ChatController _processController({bool withError = false}) {
  final controller = ChatController(
    gateway: FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      modelIds: const <String>['claude-sonnet-4.5'],
    ),
    autoConnect: false,
  );
  final session = controller.activeSession;
  session.title = 'Проверка сборки';
  const reasoning =
      'Сначала запускаю тесты, чтобы увидеть текущее состояние сборки. '
      'Затем открываю Package.swift и сверяю таргеты с прошлым прогоном.';
  final assistant = ChatMessage(
    role: ChatRole.assistant,
    reasoning: reasoning,
    text: withError
        ? 'Сборка не прошла: модуль PrismCore не найден. Тесты не запускались, '
              'поэтому сначала нужно восстановить зависимости.'
        : 'Сборка и тесты проходят: 165 тестов зелёные. Изменений в Package.swift '
              'нет, поэтому причину падения CI нужно искать в окружении.',
    createdAt: DateTime(2026, 11, 19, 10, 12),
  );
  assistant.process.appendReasoning(reasoning);
  if (withError) {
    assistant.applyToolActivity(
      const ToolActivity(
        id: 'call-1',
        name: 'prism_terminal',
        arguments: '{\n  "command": "swift test"\n}',
        command: 'swift test',
        result: 'error: no such module \'PrismCore\'',
        error:
            'Сборка остановлена: модуль PrismCore не найден. '
            'Проверьте, что зависимости установлены.',
        status: ToolActivityStatus.error,
        duration: Duration(milliseconds: 820),
      ),
    );
  } else {
    assistant.applyToolActivity(
      const ToolActivity(
        id: 'call-1',
        name: 'prism_terminal',
        arguments: '{\n  "command": "swift test"\n}',
        command: 'swift test',
        result: 'Executed 165 tests, with 0 failures (0 unexpected) in 4.21s',
        status: ToolActivityStatus.success,
        duration: Duration(milliseconds: 4210),
      ),
    );
    assistant.applyToolActivity(
      const ToolActivity(
        id: 'call-2',
        name: 'read_file',
        arguments: '{\n  "path": "Package.swift"\n}',
        result:
            '// swift-tools-version: 5.9\n'
            'import PackageDescription\n\n'
            'let package = Package(name: "PrismMacOS", platforms: [.macOS(.v14)])',
        status: ToolActivityStatus.success,
        duration: Duration(milliseconds: 40),
      ),
    );
  }
  session.messages.addAll(<ChatMessage>[
    ChatMessage(
      role: ChatRole.user,
      text: 'Собери проект, прогони тесты и покажи, что именно выполнилось.',
      createdAt: DateTime(2026, 11, 19, 10, 11),
    ),
    assistant,
  ]);
  return controller;
}

class _GoldenReleaseSource implements PrismReleaseSource {
  @override
  Future<PrismReleaseInfo> fetchLatest() async {
    return const PrismReleaseInfo(
      name: '0.1.10.47 (build 285)',
      tag: 'build-285',
      version: '0.1.10.47',
      build: 285,
      body:
          'Проверка версии\n\n'
          '• Сравнение с последним релизом на GitHub.\n'
          '• Честное сообщение, когда сети нет.\n'
          '• «Что нового» с заметками и прокруткой.\n'
          '• Карточка подключения к ядру с временем ответа.',
    );
  }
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

  // The PNGs are rendered with the macOS UI font, exactly like the reference
  // app. Other hosts fall back to the placeholder font, so the comparison is
  // only meaningful where that font exists.
  final supported =
      Platform.isMacOS && File('/System/Library/Fonts/SFNS.ttf').existsSync();

  setUpAll(() async {
    if (!supported) {
      return;
    }
    await _loadFont('SF Pro', '/System/Library/Fonts/SFNS.ttf');
    await _loadFont('SF Mono', '/System/Library/Fonts/SFNSMono.ttf');
    // `⌘` is missing from the SF Mono subset and falls back to this font.
    await _loadFont('Apple Symbols', '/System/Library/Fonts/Apple Symbols.ttf');
    await _loadMaterialIcons();
  });

  testWidgets('golden: empty chat', (tester) async {
    final controller = ChatController(
      gateway: FakeGateway(
        model: 'anthropic/claude-sonnet-4.5',
        modelIds: const <String>['claude-sonnet-4.5', 'claude-opus-4.1'],
      ),
    );
    addTearDown(controller.dispose);
    await _pumpGolden(tester, controller);

    await expectLater(
      find.byType(ChatScreen),
      matchesGoldenFile('goldens/empty_chat.png'),
    );
  }, skip: !supported);

  testWidgets('golden: home with the neutral accent', (tester) async {
    final controller = ChatController(
      gateway: FakeGateway(
        model: 'anthropic/claude-sonnet-4.5',
        modelIds: const <String>['claude-sonnet-4.5', 'claude-opus-4.1'],
      ),
      autoConnect: false,
    );
    addTearDown(controller.dispose);
    // The product default: neutral #D6D6D6, not the violet preview preset.
    await controller.setAccentHex('#D6D6D6');
    final session = controller.activeSession;
    session.title = 'Нейтральный акцент';
    session.messages.addAll(<ChatMessage>[
      ChatMessage(
        role: ChatRole.user,
        text: 'Покажи главный экран с нейтральным акцентом.',
        createdAt: DateTime(2026, 11, 20, 10, 0),
      ),
      ChatMessage(
        role: ChatRole.assistant,
        text:
            'Акцент по умолчанию — нейтральный серый. Фиолетовый остаётся '
            'одним из 14 оттенков палитры.',
        createdAt: DateTime(2026, 11, 20, 10, 1),
      ),
    ]);
    await _pumpGolden(tester, controller);

    await expectLater(
      find.byType(ChatScreen),
      matchesGoldenFile('goldens/home_neutral_accent.png'),
    );
  }, skip: !supported);

  testWidgets('golden: home in the light theme', (tester) async {
    final controller = ChatController(
      gateway: FakeGateway(
        model: 'anthropic/claude-sonnet-4.5',
        modelIds: const <String>['claude-sonnet-4.5'],
      ),
      autoConnect: false,
    );
    addTearDown(controller.dispose);
    await controller.setAccentHex('#D6D6D6');
    await _pumpGolden(
      tester,
      controller,
      theme: _goldenTheme(brightness: Brightness.light),
    );

    await expectLater(
      find.byType(ChatScreen),
      matchesGoldenFile('goldens/home_light_theme.png'),
    );
  }, skip: !supported);

  testWidgets('golden: user turn and provider error', (tester) async {
    final controller = ChatController(
      gateway: FakeGateway(
        model: 'anthropic/claude-sonnet-4.5',
        provider: 'openrouter',
        providerAuthenticated: false,
      ),
    );
    addTearDown(controller.dispose);

    final session = controller.activeSession;
    session.title = 'Провайдер не отвечает';
    session.messages.addAll(<ChatMessage>[
      ChatMessage(
        role: ChatRole.user,
        text:
            'Проверь, почему провайдер не отвечает, и покажи, что именно '
            'сломалось.',
        createdAt: DateTime(2026, 11, 18, 10, 24),
      ),
      ChatMessage(
        role: ChatRole.assistant,
        isError: true,
        text:
            'Ядро не смогло запустить модель (provider_error).\n'
            'Провайдер «openrouter» не авторизован в изолированном профиле: '
            'ключа нет.\n'
            'Ответа модели нет. Добавьте ключ провайдера в изолированный '
            'профиль или выберите доступную модель.',
        createdAt: DateTime(2026, 11, 18, 10, 25),
      ),
    ]);

    await _pumpGolden(tester, controller);

    await expectLater(
      find.byType(ChatScreen),
      matchesGoldenFile('goldens/provider_error_chat.png'),
    );
  }, skip: !supported);

  testWidgets('golden: conversation', (tester) async {
    final controller = ChatController(
      gateway: FakeGateway(
        model: 'anthropic/claude-sonnet-4.5',
        modelIds: const <String>['claude-sonnet-4.5', 'claude-opus-4.1'],
      ),
      autoConnect: false,
    );
    addTearDown(controller.dispose);

    final session = controller.activeSession;
    session.title = 'Лента сообщений';
    session.messages.addAll(<ChatMessage>[
      ChatMessage(
        role: ChatRole.user,
        text:
            'Объясни, как Prism Core собирает ответ и что видит пользователь, '
            'пока модель думает.',
        createdAt: DateTime(2026, 11, 18, 12, 5),
      ),
      ChatMessage(
        role: ChatRole.assistant,
        text:
            'Prism Core принимает запрос, выбирает режим и запускает '
            'инструменты. Пока ответ идёт, лента показывает метку '
            '«Prism · ответ поступает» и не перестраивает уже сохранённые '
            'сообщения.\n\n'
            'Когда поток завершается, текст остаётся выделяемым, а под ним '
            'появляется время ответа. Блок пользователя залит subtleFill, '
            'ответ — акцентной подложкой 6 %.',
        createdAt: DateTime(2026, 11, 18, 12, 6),
      ),
    ]);

    await _pumpGolden(tester, controller);

    await expectLater(
      find.byType(ChatScreen),
      matchesGoldenFile('goldens/conversation.png'),
    );
  }, skip: !supported);

  /// The full-width contract: the transcript column and the composer must
  /// span the workspace at both sizes instead of a centered 820 pt strip.
  for (final width in <double>[1280, 1600]) {
    testWidgets('golden: conversation at ${width.toInt()} px', (tester) async {
      final controller = ChatController(
        gateway: FakeGateway(
          model: 'anthropic/claude-sonnet-4.5',
          modelIds: const <String>['claude-sonnet-4.5', 'claude-opus-4.1'],
        ),
        autoConnect: false,
      );
      addTearDown(controller.dispose);

      final session = controller.activeSession;
      session.title = 'Лента сообщений';
      session.messages.addAll(<ChatMessage>[
        ChatMessage(
          role: ChatRole.user,
          text:
              'Объясни, как Prism Core собирает ответ и что видит пользователь, '
              'пока модель думает.',
          createdAt: DateTime(2026, 11, 18, 12, 5),
        ),
        ChatMessage(
          role: ChatRole.assistant,
          text:
              'Prism Core принимает запрос, выбирает режим и запускает '
              'инструменты. Пока ответ идёт, лента показывает метку '
              '«Prism · ответ поступает» и не перестраивает уже сохранённые '
              'сообщения.\n\n'
              'Когда поток завершается, текст остаётся выделяемым, а под ним '
              'появляется время ответа. Лента занимает всю рабочую зону: '
              'сообщения и поле ввода больше не сжаты в центральную колонку.',
          createdAt: DateTime(2026, 11, 18, 12, 6),
        ),
      ]);

      await _pumpGolden(tester, controller, width: width);

      await expectLater(
        find.byType(ChatScreen),
        matchesGoldenFile('goldens/transcript_full_width_${width.toInt()}.png'),
      );
    }, skip: !supported);
  }

  /// The window the runner actually opens (`App.swift:189–190`). The two
  /// full-width goldens above use the QA surface; this one is the first frame
  /// a user sees after 0.1.10.29 fixed the 800 × 600 runner default.
  testWidgets('golden: production window 1180 × 760', (tester) async {
    final controller = ChatController(
      gateway: FakeGateway(
        model: 'anthropic/claude-sonnet-4.5',
        modelIds: const <String>['claude-sonnet-4.5', 'claude-opus-4.1'],
      ),
      autoConnect: false,
    );
    addTearDown(controller.dispose);

    final session = controller.activeSession;
    session.title = 'Лента сообщений';
    session.messages.addAll(<ChatMessage>[
      ChatMessage(
        role: ChatRole.user,
        text:
            'Объясни, как Prism Core собирает ответ и что видит пользователь, '
            'пока модель думает.',
        createdAt: DateTime(2026, 11, 19, 12, 5),
      ),
      ChatMessage(
        role: ChatRole.assistant,
        text:
            'Prism Core принимает запрос, выбирает режим и запускает '
            'инструменты. Пока ответ идёт, лента показывает метку '
            '«Prism · ответ поступает» и не перестраивает уже сохранённые '
            'сообщения.\n\n'
            'Окно открывается в 1180 × 760, как в эталоне: лента получает '
            '864 pt вместо прежних 484 pt на окне 800 × 600.',
        createdAt: DateTime(2026, 11, 19, 12, 6),
      ),
    ]);

    await _pumpGolden(tester, controller, width: 1180, height: 760);

    await expectLater(
      find.byType(ChatScreen),
      matchesGoldenFile('goldens/transcript_default_window_1180.png'),
    );
  }, skip: !supported);

  testWidgets('golden: generating chat with partial text and stop button', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      modelIds: const <String>['claude-sonnet-4.5', 'claude-opus-4.1'],
      holdExecute: true,
      emitInitialDelta: false,
    );
    final controller = ChatController(
      gateway: gateway,
      autoConnect: false,
      clock: () => DateTime(2026, 11, 18, 14, 20),
    );
    addTearDown(controller.dispose);

    final session = controller.activeSession;
    session.title = 'Живой поток';

    await controller.connect();
    await _pumpGolden(tester, controller);

    final turn = controller.sendMessage(
      'Собери короткий план релиза и объясни, что уже готово, а что ещё в работе.',
    );
    await tester.pump();
    await tester.pump();
    final executionId = gateway.executeParams.single['execution_id'] as String;
    gateway.emitEvent(
      GatewayEvent(
        type: 'prism.execution.delta',
        sessionId: '',
        payload: <String, dynamic>{
          'execution_id': executionId,
          'runtime_session_id': 'runtime-1',
          'text': 'Prism Core уже читает ',
          'done': false,
        },
        params: const <String, dynamic>{},
      ),
    );
    gateway.emitEvent(
      GatewayEvent(
        type: 'prism.execution.delta',
        sessionId: '',
        payload: <String, dynamic>{
          'execution_id': executionId,
          'runtime_session_id': 'runtime-1',
          'text': 'контекст и готовит ответ…',
          'done': false,
        },
        params: const <String, dynamic>{},
      ),
    );
    await tester.pump();
    await tester.pump();

    expect(find.byKey(const Key('composer_cancel')), findsOneWidget);
    await expectLater(
      find.byType(ChatScreen),
      matchesGoldenFile('goldens/generating_chat.png'),
    );

    gateway.releaseExecute(answer: 'Ответ');
    await turn;
    await tester.pump();
  }, skip: !supported);

  testWidgets('golden: reasoning collapsed', (tester) async {
    final controller = _completedReasoningController();
    addTearDown(controller.dispose);

    await _pumpGolden(tester, controller);

    expect(find.text('Размышления'), findsOneWidget);
    expect(find.byKey(const Key('reasoning_body')), findsNothing);
    await expectLater(
      find.byType(ChatScreen),
      matchesGoldenFile('goldens/reasoning_collapsed.png'),
    );
  }, skip: !supported);

  testWidgets('golden: reasoning expanded', (tester) async {
    final controller = _completedReasoningController();
    addTearDown(controller.dispose);

    await _pumpGolden(tester, controller);
    await tester.tap(find.byKey(const Key('reasoning_toggle')));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('reasoning_body')), findsOneWidget);
    await expectLater(
      find.byType(ChatScreen),
      matchesGoldenFile('goldens/reasoning_expanded.png'),
    );
  }, skip: !supported);

  testWidgets('golden: reasoning streaming', (tester) async {
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      modelIds: const <String>['claude-sonnet-4.5', 'claude-opus-4.1'],
      holdExecute: true,
      emitInitialDelta: false,
    );
    final controller = ChatController(
      gateway: gateway,
      autoConnect: false,
      clock: () => DateTime(2026, 11, 19, 9, 42),
    );
    addTearDown(controller.dispose);

    await controller.connect();
    await _pumpGolden(tester, controller);
    final turn = controller.sendMessage(
      'Проверь, почему сборка падает только на CI, и предложи точное исправление.',
    );
    await tester.pump();
    await tester.pump();
    final executionId = gateway.executeParams.single['execution_id'] as String;
    gateway.emitEvent(
      GatewayEvent(
        type: 'prism.execution.reasoning',
        sessionId: '',
        payload: <String, dynamic>{
          'execution_id': executionId,
          'runtime_session_id': 'runtime-1',
          'text':
              'Сначала сравниваю локальный и CI-конфиг. Локально переменная '
              'TZ не задана, а в CI выставлена UTC.',
        },
        params: const <String, dynamic>{},
      ),
    );
    gateway.emitEvent(
      GatewayEvent(
        type: 'prism.execution.delta',
        sessionId: '',
        payload: <String, dynamic>{
          'execution_id': executionId,
          'runtime_session_id': 'runtime-1',
          'text': 'Проверяю тесты, которые сравнивают локальное время…',
          'done': false,
        },
        params: const <String, dynamic>{},
      ),
    );
    await tester.pump();
    await tester.pump();

    expect(find.text('Размышляет…'), findsOneWidget);
    expect(find.byKey(const Key('reasoning_body')), findsNothing);
    await expectLater(
      find.byType(ChatScreen),
      matchesGoldenFile('goldens/reasoning_streaming.png'),
    );

    gateway.releaseExecute(answer: 'Ответ');
    await turn;
    await tester.pump();
  }, skip: !supported);

  testWidgets('golden: model picker popover', (tester) async {
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>[
        'claude-sonnet-4.5',
        'claude-opus-4.1',
        'claude-haiku-4.0',
      ],
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);

    await controller.connect();
    await _pumpGolden(tester, controller);

    await tester.tap(find.byKey(const Key('composer_model_chip')));
    await tester.pumpAndSettle();
    // The reference opens providers collapsed; expand the core's provider so
    // the golden shows the real model rows (Views.swift:2281–2315).
    await tester.tap(find.byKey(const Key('model_picker_provider_anthropic')));
    await tester.pumpAndSettle();

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens/model_picker_popover.png'),
    );
  }, skip: !supported);

  testWidgets('golden: reasoning popover', (tester) async {
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      modelIds: const <String>['claude-sonnet-4.5'],
      reasoningLevel: 'medium',
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);

    await controller.connect();
    await _pumpGolden(tester, controller);

    await tester.tap(find.byKey(const Key('composer_level_chip')));
    await tester.pumpAndSettle();

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens/reasoning_popover.png'),
    );
  }, skip: !supported);

  testWidgets('golden: settings providers and key', (tester) async {
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['claude-sonnet-4.5', 'claude-opus-4.1'],
      providerRows: const <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'anthropic',
          'label': 'Anthropic',
          'authenticated': true,
          'key_hint': '•••• 1234',
          'can_save_key': true,
        },
        <String, dynamic>{
          'id': 'openrouter',
          'label': 'OpenRouter',
          'authenticated': false,
          'can_save_key': true,
        },
      ],
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();
    await _pumpGolden(tester, controller);

    // The chat panel floats over the workspace (0.1.11.7): open it,
    // then press the bottom destination.
    await openChatPanel(tester);
    await tester.tap(find.byKey(const Key('sidebar_settings')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_nav_providers')));
    await tester.pumpAndSettle();

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens/settings_providers_key.png'),
    );
  }, skip: !supported);

  testWidgets('golden: settings providers list with a selected provider', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['claude-sonnet-4.5', 'claude-opus-4.1'],
      providerRows: const <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'anthropic',
          'label': 'Anthropic',
          'authenticated': true,
          'key_hint': '•••• 1234',
          'can_save_key': true,
          'can_check': true,
        },
        <String, dynamic>{
          'id': 'openrouter',
          'label': 'OpenRouter',
          'authenticated': true,
          'key_hint': '•••• 5678',
          'can_save_key': true,
          'can_check': true,
        },
        <String, dynamic>{
          'id': 'openai',
          'label': 'OpenAI',
          'authenticated': false,
          'can_save_key': true,
        },
      ],
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();
    await _pumpGolden(tester, controller);

    // The chat panel floats over the workspace (0.1.11.7): open it,
    // then press the bottom destination.
    await openChatPanel(tester);
    await tester.tap(find.byKey(const Key('sidebar_settings')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_nav_providers')));
    await tester.pumpAndSettle();
    // The list is expanded by default; the golden also shows a provider that
    // is chosen in the list but is not the active Core route.
    await tester.tap(find.byKey(const Key('settings_provider_row_openrouter')));
    await tester.pumpAndSettle();

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens/settings_providers_list.png'),
    );
  }, skip: !supported);

  testWidgets('golden: settings general', (tester) async {
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>[
        'claude-sonnet-4.5',
        'claude-opus-4.1',
        'claude-haiku-4.0',
      ],
      providerRows: const <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'anthropic',
          'label': 'Anthropic',
          'authenticated': true,
          'key_hint': '•••• 1234',
          'can_save_key': true,
        },
      ],
      profileSettings: const <String, dynamic>{
        'max_tool_steps': 8,
        'max_response_tokens': 2048,
        'notify_threshold_seconds': 30,
      },
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();
    // The whole General section: five cards, nothing clipped by the viewport.
    await _pumpGolden(tester, controller, height: 1400);

    // The chat panel floats over the workspace (0.1.11.7): open it,
    // then press the bottom destination.
    await openChatPanel(tester);
    await tester.tap(find.byKey(const Key('sidebar_settings')));
    await tester.pumpAndSettle();

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens/settings_general.png'),
    );
  }, skip: !supported);

  testWidgets('golden: settings generation', (tester) async {
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['claude-sonnet-4.5', 'claude-opus-4.1'],
      reasoningLevel: 'high',
      profileSettings: const <String, dynamic>{
        'max_tool_steps': 8,
        'max_response_tokens': 2048,
        'notify_threshold_seconds': 30,
      },
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();
    await _pumpGolden(tester, controller);

    // The chat panel floats over the workspace (0.1.11.7): open it,
    // then press the bottom destination.
    await openChatPanel(tester);
    await tester.tap(find.byKey(const Key('sidebar_settings')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_nav_generation')));
    await tester.pumpAndSettle();

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens/settings_generation.png'),
    );
  }, skip: !supported);

  testWidgets('golden: settings modes', (tester) async {
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>[
        'claude-sonnet-4.5',
        'claude-opus-4.1',
        'claude-haiku-4.0',
      ],
      providerRows: const <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'anthropic',
          'label': 'Anthropic',
          'authenticated': true,
          'key_hint': '•••• 1234',
          'can_save_key': true,
        },
      ],
      modeDefaultModels: const <String, Map<String, String>>{
        'research': <String, String>{
          'provider': 'anthropic',
          'model': 'claude-opus-4.1',
        },
      },
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();
    // The whole «Режимы Core» page: five mode blocks, Coder Max, actions and
    // the switching note, nothing cropped by the viewport.
    await _pumpGolden(tester, controller, height: 1700);

    // The chat panel floats over the workspace (0.1.11.7): open it,
    // then press the bottom destination.
    await openChatPanel(tester);
    await tester.tap(find.byKey(const Key('sidebar_settings')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_nav_modes')));
    await tester.pumpAndSettle();

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens/settings_modes.png'),
    );
  }, skip: !supported);

  testWidgets('golden: settings tools with automatic approval', (tester) async {
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['claude-sonnet-4.5'],
      autoApproveEnabled: true,
      autoApproveIrreversible: true,
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();
    // The red notice and both switches are at the top of the section; the
    // per-mode block below stays reachable but is not part of this PNG.
    await _pumpGolden(tester, controller, height: 1500);

    // The chat panel floats over the workspace (0.1.11.7): open it,
    // then press the bottom destination.
    await openChatPanel(tester);
    await tester.tap(find.byKey(const Key('sidebar_settings')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_nav_tools')));
    await tester.pumpAndSettle();

    expect(
      tester
          .widget<Text>(
            find.byKey(const Key('settings_tools_auto_notice_title')),
          )
          .data,
      'Все действия, включая удаление, выполняются без подтверждения',
    );
    expect(
      tester
          .widget<Text>(find.byKey(const Key('settings_tools_auto_warning')))
          .data,
      contains('не могут быть отменены'),
    );

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens/settings_tools_auto_approve.png'),
    );
  }, skip: !supported);

  testWidgets('golden: settings mail', (tester) async {
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['claude-sonnet-4.5', 'claude-opus-4.1'],
      mailConfig: const <String, dynamic>{
        'host': 'imap.example.com',
        'port': 993,
        'username': 'user@example.com',
        'smtp_host': 'smtp.example.com',
        'smtp_port': 465,
        'from': 'user@example.com',
        'mailbox': 'INBOX',
        'password_saved': true,
        'configured': true,
      },
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();
    // Status card plus the three form cards and the action row, uncropped.
    await _pumpGolden(tester, controller, height: 1460);

    // The chat panel floats over the workspace (0.1.11.7): open it,
    // then press the bottom destination.
    await openChatPanel(tester);
    await tester.tap(find.byKey(const Key('sidebar_settings')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_nav_mail')));
    await tester.pumpAndSettle();

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens/settings_mail.png'),
    );
  }, skip: !supported);

  testWidgets('golden: settings sessions', (tester) async {
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['claude-sonnet-4.5', 'claude-opus-4.1'],
      sessionRows: const <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 's1',
          'title': 'Почему падает CI',
          'preview': 'Проверь последний прогон и найди причину падения.',
          'message_count': 14,
          'last_active': 1763551800,
        },
        <String, dynamic>{
          'id': 's2',
          'title': 'Разбор контракта prism.execute',
          'preview': 'Сверь параметры клиента со схемой ядра.',
          'message_count': 6,
          'last_active': 1763465400,
        },
        <String, dynamic>{
          'id': 's3',
          'title': 'План раздела «Сеансы»',
          'preview': 'Совместить переключатели SwiftUI со списком Flutter.',
          'message_count': 3,
          'last_active': 1763379000,
        },
      ],
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();
    // `connect()` selects the newest stored chat; the section still lists the
    // empty draft beside it, so give that draft a title and a preview.
    final draft = controller.sessions.firstWhere(
      (session) => !session.isStored,
    );
    draft.title = 'Новый чат';
    draft.messages.addAll(<ChatMessage>[
      ChatMessage(
        role: ChatRole.user,
        text: 'С чего начать рефакторинг настроек?',
        createdAt: DateTime(2026, 11, 19, 10, 12),
      ),
      ChatMessage(
        role: ChatRole.assistant,
        text:
            'Начни с раздела «Сеансы»: в нём два переключателя и список чатов.',
        createdAt: DateTime(2026, 11, 19, 10, 13),
      ),
    ]);
    // The whole Sessions section: the display card, every chat row and the
    // «Что меняется» explanation, nothing clipped by the viewport.
    await _pumpGolden(tester, controller, height: 1400);

    // The chat panel floats over the workspace (0.1.11.7): open it,
    // then press the bottom destination.
    await openChatPanel(tester);
    await tester.tap(find.byKey(const Key('sidebar_settings')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_nav_sessions')));
    await tester.pumpAndSettle();

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens/settings_sessions.png'),
    );
  }, skip: !supported);

  testWidgets('golden: command center actions', (tester) async {
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      modelIds: const <String>['claude-sonnet-4.5', 'claude-opus-4.1'],
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);

    await controller.connect();
    final session = controller.activeSession;
    session.title = 'Командный центр';
    session.messages.addAll(<ChatMessage>[
      ChatMessage(
        role: ChatRole.user,
        text: 'Покажи состояние Prism Core и что можно сделать дальше.',
        createdAt: DateTime(2026, 11, 18, 16, 4),
      ),
      ChatMessage(
        role: ChatRole.assistant,
        text:
            'Ядро подключено, модель отвечает. Командный центр собирает '
            'сеансы, действия, память, состояние и счётчики в одном окне.',
        createdAt: DateTime(2026, 11, 18, 16, 5),
      ),
    ]);
    await _pumpGolden(tester, controller);

    await pressCommandKey(tester, LogicalKeyboardKey.period);

    await tester.tap(find.byKey(const Key('command_center_nav_actions')));
    await tester.pumpAndSettle();

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens/command_center_actions.png'),
    );
  }, skip: !supported);

  testWidgets('golden: command center memory', (tester) async {
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      modelIds: const <String>['claude-sonnet-4.5', 'claude-opus-4.1'],
      memoryDatabaseSizeBytes: 24576,
      memoryEntries: <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 1,
          'session_id': 'chat-1',
          'kind': 'turn',
          'role': 'user+assistant',
          'text':
              'Пользователь: собери план релиза Prism 0.1.10.16 | '
              'Ассистент: память чата, поиск и очистка уже в работе.',
          'created_at':
              DateTime(2026, 11, 18, 16, 4).millisecondsSinceEpoch / 1000,
          'pinned': false,
        },
        <String, dynamic>{
          'id': 2,
          'session_id': 'chat-1',
          'kind': 'turn',
          'role': 'user+assistant',
          'text':
              'Пользователь: где хранится память? | Ассистент: в '
              'prism_chat_memory.db внутри профиля ядра.',
          'created_at':
              DateTime(2026, 11, 18, 16, 6).millisecondsSinceEpoch / 1000,
          'pinned': true,
        },
        <String, dynamic>{
          'id': 3,
          'session_id': 'chat-2',
          'kind': 'checkpoint',
          'role': 'system',
          'text':
              'Контрольная точка чата: обсудили поиск по словам, закрепление '
              'и честное предупреждение перед полной очисткой.',
          'created_at':
              DateTime(2026, 11, 18, 16, 9).millisecondsSinceEpoch / 1000,
          'pinned': false,
        },
      ],
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();
    await _pumpGolden(tester, controller);

    await pressCommandKey(tester, LogicalKeyboardKey.period);
    await tester.tap(find.byKey(const Key('command_center_nav_memory')));
    await tester.pumpAndSettle();

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens/command_center_memory.png'),
    );
  }, skip: !supported);

  testWidgets('golden: command center memory clear confirmation', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      modelIds: const <String>['claude-sonnet-4.5', 'claude-opus-4.1'],
      memoryDatabaseSizeBytes: 24576,
      memoryEntries: <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 1,
          'session_id': 'chat-1',
          'kind': 'turn',
          'role': 'user+assistant',
          'text': 'Пользователь: что помнит Prism? | Ассистент: записи чата.',
          'created_at':
              DateTime(2026, 11, 18, 16, 4).millisecondsSinceEpoch / 1000,
          'pinned': false,
        },
      ],
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();
    await _pumpGolden(tester, controller);

    await pressCommandKey(tester, LogicalKeyboardKey.period);
    await tester.tap(find.byKey(const Key('command_center_nav_memory')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('memory_clear_button')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('memory_clear_continue')));
    await tester.pumpAndSettle();

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens/command_center_memory_clear_confirm.png'),
    );
  }, skip: !supported);

  testWidgets('golden: settings appearance', (tester) async {
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['claude-sonnet-4.5', 'claude-opus-4.1'],
      profileSettings: const <String, dynamic>{'message_font_size': 14},
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();
    // A tall viewport so the golden shows the whole section, including the
    // HEX field, the control style, text size and the Prism Core switch.
    await _pumpGolden(tester, controller, height: 1500);

    // The chat panel floats over the workspace (0.1.11.7): open it,
    // then press the bottom destination.
    await openChatPanel(tester);
    await tester.tap(find.byKey(const Key('sidebar_settings')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_nav_appearance')));
    await tester.pumpAndSettle();

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens/settings_appearance.png'),
    );
  }, skip: !supported);

  testWidgets('golden: settings appearance in the light theme', (tester) async {
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['claude-sonnet-4.5'],
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();
    await _pumpGolden(
      tester,
      controller,
      height: 1500,
      theme: _goldenTheme(brightness: Brightness.light),
    );

    // The chat panel floats over the workspace (0.1.11.7): open it,
    // then press the bottom destination.
    await openChatPanel(tester);
    await tester.tap(find.byKey(const Key('sidebar_settings')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_nav_appearance')));
    await tester.pumpAndSettle();

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens/settings_appearance_light.png'),
    );
  }, skip: !supported);

  testWidgets('golden: settings messages', (tester) async {
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['claude-sonnet-4.5', 'claude-opus-4.1'],
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();
    await _pumpGolden(tester, controller);

    // The chat panel floats over the workspace (0.1.11.7): open it,
    // then press the bottom destination.
    await openChatPanel(tester);
    await tester.tap(find.byKey(const Key('sidebar_settings')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_nav_messages')));
    await tester.pumpAndSettle();

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens/settings_messages.png'),
    );
  }, skip: !supported);

  testWidgets('golden: settings shortcuts', (tester) async {
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['claude-sonnet-4.5'],
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();
    await _pumpGolden(tester, controller);

    // The chat panel floats over the workspace (0.1.11.7): open it,
    // then press the bottom destination.
    await openChatPanel(tester);
    await tester.tap(find.byKey(const Key('sidebar_settings')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_nav_shortcuts')));
    await tester.pumpAndSettle();

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens/settings_shortcuts.png'),
    );
  }, skip: !supported);

  testWidgets('golden: settings shortcuts global hotkey', (tester) async {
    const channel = MethodChannel('prism/hotkey');
    tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(channel, (
      call,
    ) async {
      if (call.method == 'status') {
        return <String, Object?>{
          'ok': true,
          'registered': true,
          'spec': <String, Object?>{
            'key': 'P',
            'control': false,
            'alt': true,
            'shift': false,
            'meta': true,
          },
        };
      }
      return <String, Object?>{'ok': true, 'registered': true};
    });
    addTearDown(
      () => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
        channel,
        null,
      ),
    );

    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['claude-sonnet-4.5'],
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();
    // Tall enough that the shortcut table and the whole global block fit in
    // one frame; the block lives below the eleven existing rows.
    await _pumpGolden(tester, controller, height: 1180);

    // The chat panel floats over the workspace (0.1.11.7): open it,
    // then press the bottom destination.
    await openChatPanel(tester);
    await tester.tap(find.byKey(const Key('sidebar_settings')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_nav_shortcuts')));
    await tester.pumpAndSettle();

    expect(find.text('Глобальная горячая клавиша'), findsOneWidget);
    expect(find.textContaining('Назначено: ⌥⌘P'), findsOneWidget);
    expect(find.byKey(const Key('settings_hotkey_recorder')), findsOneWidget);

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens/settings_shortcuts_global.png'),
    );
  }, skip: !supported);

  testWidgets('golden: settings about', (tester) async {
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['claude-sonnet-4.5'],
      coreVersion: '0.21.3',
      profileHome: '/Users/prism/.hermes/profiles/work',
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();
    await _pumpGolden(tester, controller);

    // The chat panel floats over the workspace (0.1.11.7): open it,
    // then press the bottom destination.
    await openChatPanel(tester);
    await tester.tap(find.byKey(const Key('sidebar_settings')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_nav_about')));
    await tester.pumpAndSettle();

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens/settings_about.png'),
    );
  }, skip: !supported);

  testWidgets('golden: settings usage', (tester) async {
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['claude-sonnet-4.5'],
      profileSettings: const <String, dynamic>{'usage_limit_usd': 7.0},
      sessionRows: const <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'stored-golden',
          'title': 'Разбор релиза',
          'preview': 'Проверить контракт',
          'started_at': 1700000000,
          'last_active': 1700000100,
          'message_count': 6,
        },
      ],
      usageReport: const <String, dynamic>{
        'available': true,
        'source': 'profile_store',
        'sessions': 4,
        'requests': 12,
        'input_tokens': 24810,
        'output_tokens': 6120,
        'total_tokens': 30930,
        'estimated_cost_usd': 0.4213,
        'cost_status': 'estimated',
        'reason': '',
        'models': <Map<String, dynamic>>[
          <String, dynamic>{
            'provider': 'anthropic',
            'model': 'anthropic/claude-sonnet-4.5',
            'requests': 8,
            'input_tokens': 24810,
            'output_tokens': 6120,
          },
          <String, dynamic>{
            'provider': 'anthropic',
            'model': 'claude-haiku-4.5',
            'requests': 4,
            'input_tokens': 9000,
            'output_tokens': 2000,
          },
        ],
      },
      usagePrices: const <Map<String, dynamic>>[
        <String, dynamic>{
          'provider': 'anthropic',
          'model': 'anthropic/claude-sonnet-4.5',
          'input_per_million_usd': 3.0,
          'output_per_million_usd': 15.0,
        },
        <String, dynamic>{
          'provider': 'anthropic',
          'model': 'claude-haiku-4.5',
          'input_per_million_usd': 0.8,
          'output_per_million_usd': 4.0,
        },
      ],
      usageSnapshot: const <String, dynamic>{
        'available': true,
        'model': 'anthropic/claude-sonnet-4.5',
        'input_tokens': 1200000,
        'output_tokens': 180000,
        'cache_read_tokens': 240000,
        'cache_write_tokens': 60000,
        'reasoning_tokens': 0,
        'prompt_tokens': 1500000,
        'completion_tokens': 180000,
        'total_tokens': 1380000,
        'api_calls': 6,
        'estimated_cost_usd': 0.4213,
        'cost_status': 'estimated',
        'cost_source': 'provider_rate',
      },
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();
    await _pumpGolden(tester, controller, height: 1250);

    // The chat panel floats over the workspace (0.1.11.7): open it,
    // then press the bottom destination.
    await openChatPanel(tester);
    await tester.tap(find.byKey(const Key('sidebar_settings')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_nav_costs')));
    await tester.pumpAndSettle();

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens/settings_usage.png'),
    );
  }, skip: !supported);

  testWidgets('golden: settings diagnostics', (tester) async {
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['claude-sonnet-4.5'],
      coreVersion: '0.21.3',
      profileHome: '/Users/prism/.hermes/profiles/work',
      logPath: '/Users/prism/.hermes/profiles/work/gateway-stderr.log',
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();
    await _pumpGolden(tester, controller);

    // The chat panel floats over the workspace (0.1.11.7): open it,
    // then press the bottom destination.
    await openChatPanel(tester);
    await tester.tap(find.byKey(const Key('sidebar_settings')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_nav_diagnostics')));
    await tester.pumpAndSettle();

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens/settings_diagnostics.png'),
    );
  }, skip: !supported);

  testWidgets('golden: settings prism core overview', (tester) async {
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['claude-sonnet-4.5'],
      coreVersion: '0.21.3',
      profileHome: '/Users/prism/.hermes/profiles/work',
      sessionRows: const <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'stored-1',
          'title': 'Chat',
          'preview': '',
          'started_at': 1700000000,
          'last_active': 1700000100,
          'message_count': 2,
        },
      ],
      usageSnapshot: const <String, dynamic>{
        'available': true,
        'model': 'claude-sonnet-4.5',
        'input_tokens': 1000,
        'output_tokens': 500,
        'total_tokens': 1500,
        'api_calls': 3,
        'estimated_cost_usd': 0.0123,
        'cost_status': 'estimated',
        'cost_source': 'provider_rate',
      },
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();
    await _pumpGolden(tester, controller, height: 1250);

    // The chat panel floats over the workspace (0.1.11.7): open it,
    // then press the bottom destination.
    await openChatPanel(tester);
    await tester.tap(find.byKey(const Key('sidebar_settings')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_nav_core')));
    await tester.pumpAndSettle();

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens/settings_core_overview.png'),
    );
  }, skip: !supported);

  testWidgets('golden: unified process block collapsed', (tester) async {
    final controller = _processController();
    addTearDown(controller.dispose);
    await _pumpGolden(tester, controller);

    expect(find.byKey(const Key('process_section')), findsOneWidget);
    expect(find.byKey(const Key('process_section_title')), findsOneWidget);
    expect(find.byKey(const Key('process_event_reasoning-1')), findsNothing);
    expect(find.byKey(const Key('process_event_command-call-1')), findsNothing);
    expect(find.byKey(const Key('process_event_command-call-2')), findsNothing);
    expect(find.byKey(const Key('tool_card_call-1')), findsNothing);

    await expectLater(
      find.byType(ChatScreen),
      matchesGoldenFile('goldens/process_collapsed.png'),
    );
  }, skip: !supported);

  testWidgets('golden: unified process block expanded', (tester) async {
    final controller = _processController();
    addTearDown(controller.dispose);
    await _pumpGolden(tester, controller, height: 1250);

    await tester.tap(find.byKey(const Key('process_section_toggle')));
    await tester.pumpAndSettle();
    for (final id in <String>[
      'reasoning-1',
      'command-call-1',
      'command-call-2',
    ]) {
      final toggle = find.byKey(Key('process_event_toggle_$id'));
      await tester.ensureVisible(toggle);
      await tester.pumpAndSettle();
      await tester.tap(toggle);
      await tester.pumpAndSettle();
    }

    expect(find.text('swift test'), findsOneWidget);
    expect(
      find.text('Executed 165 tests, with 0 failures (0 unexpected) in 4.21s'),
      findsOneWidget,
    );
    expect(find.text('4,2 с'), findsOneWidget);

    await expectLater(
      find.byType(ChatScreen),
      matchesGoldenFile('goldens/process_expanded.png'),
    );
  }, skip: !supported);

  testWidgets('golden: failed tool card', (tester) async {
    final controller = _processController(withError: true);
    addTearDown(controller.dispose);
    await _pumpGolden(tester, controller, height: 950);

    await tester.tap(find.byKey(const Key('process_section_toggle')));
    await tester.pumpAndSettle();
    await tester.tap(
      find.byKey(const Key('process_event_toggle_command-call-1')),
    );
    await tester.pumpAndSettle();

    expect(find.text('Ошибка'), findsWidgets);
    expect(
      find.text(
        'Сборка остановлена: модуль PrismCore не найден. '
        'Проверьте, что зависимости установлены.',
      ),
      findsOneWidget,
    );
    expect(find.byKey(const Key('assistant_error_text')), findsNothing);

    await expectLater(
      find.byType(ChatScreen),
      matchesGoldenFile('goldens/tool_error_card.png'),
    );
  }, skip: !supported);

  testWidgets('golden: settings about full', (tester) async {
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['claude-sonnet-4.5'],
      coreVersion: '0.21.3',
      profileHome: '/Users/prism/.hermes/profiles/work',
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();
    tester.view.physicalSize = const Size(1280, 1180);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(
      MaterialApp(
        debugShowCheckedModeBanner: false,
        theme: _goldenTheme(),
        home: PrismSettingsWindow(
          controller: controller,
          onClose: () {},
          initialSection: PrismSettingsSection.about,
          releaseSource: _GoldenReleaseSource(),
        ),
      ),
    );
    await tester.pumpAndSettle();

    await tester.tap(find.byKey(const Key('settings_about_check_version')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_about_whats_new')));
    await tester.pumpAndSettle();

    await expectLater(
      find.byType(MaterialApp),
      matchesGoldenFile('goldens/settings_about_full.png'),
    );
  }, skip: !supported);
}
