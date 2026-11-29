import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/core/mode_store.dart';
import 'package:prism_agent/core/settings_presets.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/theme.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

PrismModeStore _tempStore(String prefix) {
  final dir = Directory.systemTemp.createTempSync(prefix);
  addTearDown(() {
    if (dir.existsSync()) {
      dir.deleteSync(recursive: true);
    }
  });
  return PrismModeStore(file: File('${dir.path}/client-state.json'));
}

/// A mode store whose preset list answers without touching the disk: widget
/// tests run in a fake-async zone where a real file read would never complete.
class _PresetModeStore extends PrismModeStore {
  _PresetModeStore({required super.file, required this.presets});

  final List<Map<String, dynamic>> presets;

  @override
  Future<List<Map<String, dynamic>>> readSettingsPresets() async => presets;
}

Future<ChatController> _pumpGeneral(
  WidgetTester tester, {
  FakeGateway? gateway,
  PrismModeStore? modeStore,
}) async {
  tester.view.physicalSize = const Size(1280, 1000);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final controller = ChatController(
    gateway:
        gateway ??
        FakeGateway(
          model: 'model-a',
          provider: 'anthropic',
          modelIds: const <String>['model-a', 'model-b'],
        ),
    modeStore: modeStore,
  );
  addTearDown(controller.dispose);
  await tester.pumpWidget(
    MaterialApp(
      debugShowCheckedModeBanner: false,
      theme: buildPrismTheme(),
      home: ChatScreen(controller: controller),
    ),
  );
  await tester.pumpAndSettle();
  // The chat panel floats over the workspace (0.1.11.7): open it,
  // then press the bottom destination.
  await openChatPanel(tester);
  await tester.tap(find.byKey(const Key('sidebar_settings')));
  await tester.pumpAndSettle();
  return controller;
}

Future<void> _ensure(WidgetTester tester, String key) async {
  await tester.ensureVisible(find.byKey(Key(key)));
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('General shows the five blocks of the reference', (tester) async {
    await _pumpGeneral(tester);

    for (final key in <String>[
      'settings_language_menu',
      'settings_default_mode',
      'settings_refresh_sessions_launch',
      'settings_model_menu',
      'settings_reasoning_menu',
      'settings_max_steps',
      'settings_max_tokens',
      'settings_notify_threshold',
      'settings_preset_name',
      'settings_presets_empty',
    ]) {
      expect(find.byKey(Key(key)), findsOneWidget, reason: key);
    }

    expect(find.text('Язык интерфейса'), findsOneWidget);
    expect(find.text('Применяется ко всему интерфейсу.'), findsOneWidget);
    expect(find.text('Запуск и поведение'), findsOneWidget);
    expect(
      find.text('Запрашивать список у Prism Gateway при старте.'),
      findsOneWidget,
    );
    expect(find.text('Модель для новых чатов'), findsOneWidget);
    expect(
      find.text(
        'Настройка применяется только к новым чатам. Уже открытые и '
        'сохранённые чаты сохраняют выбранную в них модель и уровень.',
      ),
      findsOneWidget,
    );
    expect(find.text('Ограничения и уведомления'), findsOneWidget);
    expect(find.text('Пресеты настроек'), findsOneWidget);
    expect(find.text('Например, Работа'), findsOneWidget);
    expect(find.text('Пресетов пока нет.'), findsOneWidget);

    // The two startup switches are core profile parameters; 0.1.10.52 shows
    // them instead of leaving `prism.settings.get` keys without an element.
    expect(
      find.byKey(const Key('settings_launch_command_center')),
      findsOneWidget,
    );
    expect(
      find.byKey(const Key('settings_refresh_catalog_launch')),
      findsOneWidget,
    );
    // «Общие» still has no bulk Save: each switch writes on tap.
    expect(find.byKey(const Key('settings_save_general')), findsNothing);
  });

  testWidgets(
    'Models keeps no duplicated parameters and Generation owns them',
    (tester) async {
      await _pumpGeneral(tester);

      await tester.tap(find.byKey(const Key('settings_nav_models')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('settings_model_menu')), findsNothing);
      expect(
        find.byKey(const Key('settings_model_provider_menu')),
        findsNothing,
      );
      expect(find.byKey(const Key('settings_apply_model')), findsNothing);
      expect(find.byKey(const Key('settings_catalog_error')), findsNothing);

      await tester.tap(find.byKey(const Key('settings_nav_generation')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('settings_max_steps')), findsNothing);
      expect(find.byKey(const Key('settings_max_tokens')), findsNothing);
      expect(find.byKey(const Key('settings_notify_threshold')), findsNothing);
      expect(find.byKey(const Key('settings_generation_moved')), findsNothing);
      expect(
        find.byKey(const Key('settings_generation_reasoning')),
        findsOneWidget,
      );
      expect(
        find.byKey(const Key('settings_generation_max_tokens')),
        findsOneWidget,
      );
      expect(
        find.byKey(const Key('settings_generation_max_steps')),
        findsOneWidget,
      );
    },
  );

  testWidgets('reasoning starts at Off and Apply stores the new value', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a', 'model-b'],
    );
    final controller = await _pumpGeneral(tester, gateway: gateway);

    expect(controller.defaultChatReasoning, 'off');

    await tester.tap(find.byKey(const Key('settings_reasoning_menu')));
    await tester.pumpAndSettle();
    expect(find.text('Выключено'), findsWidgets);
    await tester.tap(find.text('Высокий').last);
    await tester.pumpAndSettle();

    await _ensure(tester, 'settings_apply_model');
    await tester.tap(find.byKey(const Key('settings_apply_model')));
    await tester.pumpAndSettle();

    expect(controller.defaultChatReasoning, 'high');
    expect(
      gateway.reasoningSetCalls.where((call) => call['value'] == 'high'),
      isNotEmpty,
    );
    expect(find.byKey(const Key('settings_default_chat_note')), findsOneWidget);
  });

  testWidgets('Cancel leaves the saved default chat selection untouched', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a', 'model-b'],
    );
    final controller = await _pumpGeneral(tester, gateway: gateway);

    await tester.tap(find.byKey(const Key('settings_model_menu')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('model-b').last);
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_reasoning_menu')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Низкий').last);
    await tester.pumpAndSettle();

    await _ensure(tester, 'settings_reset_model');
    await tester.tap(find.byKey(const Key('settings_reset_model')));
    await tester.pumpAndSettle();

    expect(gateway.modelSelectCalls, isEmpty);
    expect(controller.modelName, 'model-a');
    expect(controller.defaultChatReasoning, 'off');
  });

  testWidgets('empty limits save as no limit and Reset clears a stored limit', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      profileSettings: const <String, dynamic>{
        'max_tool_steps': 8,
        'max_response_tokens': 2048,
        'notify_threshold_seconds': 30,
      },
    );
    final controller = await _pumpGeneral(tester, gateway: gateway);

    await _ensure(tester, 'settings_reset_max_steps');
    await tester.tap(find.byKey(const Key('settings_reset_max_steps')));
    await tester.pumpAndSettle();

    expect(gateway.settingsSetCalls, hasLength(1));
    expect(gateway.settingsSetCalls.single['max_tool_steps'], isNull);
    expect(gateway.settingsSetCalls.single['max_response_tokens'], 2048);
    expect(controller.clientSettings.maxToolSteps, isNull);

    await _ensure(tester, 'settings_reset_max_tokens');
    await tester.tap(find.byKey(const Key('settings_reset_max_tokens')));
    await tester.pumpAndSettle();

    expect(gateway.settingsSetCalls, hasLength(2));
    expect(gateway.settingsSetCalls.last['max_tool_steps'], isNull);
    expect(gateway.settingsSetCalls.last['max_response_tokens'], isNull);
    expect(controller.clientSettings.maxResponseTokens, isNull);

    // An empty field is the same “no limit”: nothing is invented on save.
    await _ensure(tester, 'settings_save_limits');
    await tester.tap(find.byKey(const Key('settings_save_limits')));
    await tester.pumpAndSettle();
    expect(gateway.settingsSetCalls.last['max_tool_steps'], isNull);
    expect(gateway.settingsSetCalls.last['max_response_tokens'], isNull);
  });

  testWidgets('a preset saves the draft and applies it back', (tester) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a', 'model-b'],
    );
    final controller = await _pumpGeneral(tester, gateway: gateway);

    await tester.tap(find.byKey(const Key('settings_model_menu')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('model-b').last);
    await tester.pumpAndSettle();

    await tester.enterText(find.byKey(const Key('settings_max_steps')), '8');
    await tester.enterText(
      find.byKey(const Key('settings_max_tokens')),
      '2048',
    );

    await _ensure(tester, 'settings_preset_name');
    // The save button is disabled while the name is empty.
    await tester.tap(find.byKey(const Key('settings_preset_save')));
    await tester.pumpAndSettle();
    expect(find.text('Пресетов пока нет.'), findsOneWidget);

    await tester.enterText(
      find.byKey(const Key('settings_preset_name')),
      'Работа',
    );
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_preset_save')));
    await tester.pumpAndSettle();

    expect(find.text('Работа'), findsOneWidget);
    expect(find.byKey(const Key('settings_presets_empty')), findsNothing);
    expect(find.textContaining('model-b'), findsWidgets);
    expect(find.textContaining('8'), findsWidgets);
    expect(find.textContaining('2048'), findsWidgets);

    // Put the draft back to model-a, then apply the preset.
    await tester.tap(find.byKey(const Key('settings_model_menu')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('model-a').last);
    await tester.pumpAndSettle();

    expect(controller.modelName, 'model-a');
    await tester.tap(find.text('Применить').last);
    await tester.pumpAndSettle();

    expect(gateway.modelSelectCalls, isNotEmpty);
    expect(gateway.modelSelectCalls.last['model'], 'model-b');
    expect(gateway.settingsSetCalls.last['max_tool_steps'], 8);
    expect(gateway.settingsSetCalls.last['max_response_tokens'], 2048);
    expect(controller.modelName, 'model-b');

    // Delete returns to the honest empty state.
    await tester.tap(find.text('Удалить').last);
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('settings_presets_empty')), findsOneWidget);
    expect(find.text('Пресетов пока нет.'), findsOneWidget);
  });

  testWidgets('a preset without a model still applies its reasoning level', (
    tester,
  ) async {
    final preset = PrismSettingsPreset.create(
      name: 'Только уровень',
      reasoningLevel: 'high',
    );
    final store = _PresetModeStore(
      file: File('/tmp/prism-preset-reasoning/client-state.json'),
      presets: <Map<String, dynamic>>[preset.toJson()],
    );

    final controller = await _pumpGeneral(tester, modeStore: store);
    final apply = find.byKey(Key('settings_preset_apply_${preset.id}'));
    await _ensure(tester, 'settings_preset_apply_${preset.id}');
    await tester.tap(apply);
    await tester.pumpAndSettle();

    expect(controller.defaultChatReasoning, 'high');
  });

  test('preset store keeps names trimmed and drops empty rows', () async {
    final store = _tempStore('prism-presets-');
    final presets = PrismSettingsPresetsStore(store);

    await presets.save(<PrismSettingsPreset>[
      PrismSettingsPreset.create(
        name: '  Работа  ',
        provider: 'anthropic',
        model: 'model-b',
        reasoningLevel: 'high',
        maxToolSteps: 8,
        maxResponseTokens: 2048,
      ),
      PrismSettingsPreset.create(name: '   '),
    ]);

    final loaded = await presets.load();
    expect(loaded, hasLength(1));
    expect(loaded.single.name, 'Работа');
    expect(loaded.single.provider, 'anthropic');
    expect(loaded.single.model, 'model-b');
    expect(loaded.single.reasoningLevel, 'high');
    expect(loaded.single.maxToolSteps, 8);
    expect(loaded.single.maxResponseTokens, 2048);

    // The mode and language keys live in the same file and stay untouched.
    await store.write('coder');
    await store.writeLanguage('en');
    final again = await presets.load();
    expect(again.single.name, 'Работа');
    expect(await store.read(), 'coder');
    expect(await store.readLanguage(), 'en');
  });

  test('refresh sessions off skips the startup session.list', () async {
    final store = _tempStore('prism-refresh-');
    await store.writeRefreshSessionsOnLaunch(false);
    final gateway = FakeGateway(model: 'model-a', provider: 'anthropic');
    final controller = ChatController(
      gateway: gateway,
      autoConnect: false,
      modeStore: store,
    );
    addTearDown(controller.dispose);

    await controller.connect();
    expect(controller.isConnected, isTrue);
    expect(gateway.sessionListCalls, 0);

    final secondGateway = FakeGateway(model: 'model-a', provider: 'anthropic');
    final second = ChatController(
      gateway: secondGateway,
      autoConnect: false,
      modeStore: _tempStore('prism-refresh-on-'),
    );
    addTearDown(second.dispose);
    await second.connect();
    expect(secondGateway.sessionListCalls, 1);
  });
}
