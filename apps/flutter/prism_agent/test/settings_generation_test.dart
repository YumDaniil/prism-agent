import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/theme.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

Future<ChatController> _pumpGeneration(
  WidgetTester tester, {
  FakeGateway? gateway,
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
  await tester.tap(find.byKey(const Key('settings_nav_generation')));
  await tester.pumpAndSettle();
  return controller;
}

Future<void> _pick(WidgetTester tester, String menuKey, String label) async {
  await tester.tap(find.byKey(Key(menuKey)));
  await tester.pumpAndSettle();
  await tester.tap(find.text(label).last);
  await tester.pumpAndSettle();
}

String _fieldText(WidgetTester tester, String key) {
  final field = tester.widget<TextField>(
    find.descendant(of: find.byKey(Key(key)), matching: find.byType(TextField)),
  );
  return field.controller?.text ?? '';
}

void main() {
  testWidgets('Generation shows the values stored in the core', (tester) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      reasoningLevel: 'high',
      profileSettings: const <String, dynamic>{
        'max_tool_steps': 8,
        'max_response_tokens': 2048,
      },
    );
    await _pumpGeneration(tester, gateway: gateway);

    expect(find.text('Параметры генерации'), findsOneWidget);
    expect(
      find.text('Уровень размышления, предел ответа и шаги инструментов.'),
      findsOneWidget,
    );
    expect(find.text('Уровень рассуждений'), findsOneWidget);
    expect(find.text('Предел ответа'), findsOneWidget);
    expect(find.text('Максимум шагов инструментов'), findsOneWidget);
    expect(find.text('Высокий'), findsOneWidget);
    expect(find.text('2 048'), findsOneWidget);
    expect(find.text('8'), findsOneWidget);

    // The reasoning menu carries every level the chat chip accepts, `off`
    // included, and the limit menus start with «Без ограничения».
    await tester.tap(find.byKey(const Key('settings_generation_reasoning')));
    await tester.pumpAndSettle();
    expect(find.text('Выключено'), findsOneWidget);
    expect(find.text('Очень высокий'), findsOneWidget);
    await tester.tap(find.text('Высокий').last);
    await tester.pumpAndSettle();

    await tester.tap(find.byKey(const Key('settings_generation_max_tokens')));
    await tester.pumpAndSettle();
    expect(find.text('Без ограничения'), findsOneWidget);
    expect(find.text('32 768'), findsOneWidget);
    await tester.tap(find.text('2 048').last);
    await tester.pumpAndSettle();

    await tester.tap(find.byKey(const Key('settings_generation_max_steps')));
    await tester.pumpAndSettle();
    expect(find.text('100'), findsOneWidget);
    await tester.tap(find.text('8').last);
    await tester.pumpAndSettle();
  });

  testWidgets('picking a level saves immediately and reaches the next turn', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      reasoningLevel: 'medium',
    );
    final controller = await _pumpGeneration(tester, gateway: gateway);

    await _pick(tester, 'settings_generation_reasoning', 'Низкий');

    expect(
      gateway.reasoningSetCalls.any(
        (call) =>
            call['key'] == 'reasoning' &&
            call['value'] == 'low' &&
            call['scope'] == 'global',
      ),
      isTrue,
    );
    expect(controller.reasoningLevel, 'low');
    expect(controller.defaultChatReasoning, 'low');
    expect(find.text('Низкий'), findsOneWidget);

    // The next turn carries the new level; a session-level choice is still
    // sent as the same `reasoning_level` field Core already reads.
    await tester.tap(find.byKey(const Key('settings_close')));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const Key('composer_input')), 'Привет');
    await tester.pump();
    await tester.tap(find.byKey(const Key('send_message')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(gateway.executeParams.last['reasoning_level'], 'low');
  });

  testWidgets('picking a limit saves immediately without a Save button', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      profileSettings: const <String, dynamic>{
        'max_tool_steps': 8,
        'max_response_tokens': 2048,
      },
    );
    await _pumpGeneration(tester, gateway: gateway);

    expect(find.byKey(const Key('settings_generation_save')), findsNothing);

    await _pick(tester, 'settings_generation_max_tokens', '512');
    expect(
      gateway.settingsSetCalls.last['max_response_tokens'],
      512,
      reason: 'the response limit travels in prism.settings.set',
    );
    expect(gateway.settingsSetCalls.last['max_tool_steps'], 8);
    expect(find.text('512'), findsOneWidget);

    await _pick(tester, 'settings_generation_max_steps', '16');
    expect(gateway.settingsSetCalls.last['max_tool_steps'], 16);
    expect(gateway.settingsSetCalls.last['max_response_tokens'], 512);
    expect(find.text('16'), findsOneWidget);
  });

  testWidgets('General and Generation read and write the same fields', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      reasoningLevel: 'medium',
      profileSettings: const <String, dynamic>{
        'max_tool_steps': 8,
        'max_response_tokens': 2048,
      },
    );
    await _pumpGeneration(tester, gateway: gateway);

    // Generation → General: the free fields show the saved limit.
    await _pick(tester, 'settings_generation_max_steps', '32');
    await tester.tap(find.byKey(const Key('settings_nav_general')));
    await tester.pumpAndSettle();
    expect(_fieldText(tester, 'settings_max_steps'), '32');
    expect(_fieldText(tester, 'settings_max_tokens'), '2048');

    // General → Generation: saving the free field moves the menu too.
    await tester.enterText(
      find.descendant(
        of: find.byKey(const Key('settings_max_steps')),
        matching: find.byType(TextField),
      ),
      '4',
    );
    await tester.ensureVisible(find.byKey(const Key('settings_save_limits')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_save_limits')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_nav_generation')));
    await tester.pumpAndSettle();
    expect(find.text('4'), findsOneWidget);
  });

  testWidgets('reasoning moves between Generation and General both ways', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      reasoningLevel: 'medium',
    );
    await _pumpGeneration(tester, gateway: gateway);

    // Generation → General.
    await _pick(tester, 'settings_generation_reasoning', 'Высокий');
    await tester.tap(find.byKey(const Key('settings_nav_general')));
    await tester.pumpAndSettle();
    expect(find.text('Высокий'), findsOneWidget);

    // General → Generation through the existing Apply button.
    await _pick(tester, 'settings_reasoning_menu', 'Низкий');
    await tester.ensureVisible(find.byKey(const Key('settings_apply_model')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_apply_model')));
    await tester.pumpAndSettle();
    expect(
      gateway.reasoningSetCalls.any((call) => call['value'] == 'low'),
      isTrue,
    );

    await tester.tap(find.byKey(const Key('settings_nav_generation')));
    await tester.pumpAndSettle();
    expect(find.text('Низкий'), findsOneWidget);
  });

  testWidgets('«Без ограничения» clears a stored limit in both sections', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      profileSettings: const <String, dynamic>{
        'max_tool_steps': 8,
        'max_response_tokens': 2048,
      },
    );
    await _pumpGeneration(tester, gateway: gateway);

    await _pick(tester, 'settings_generation_max_tokens', 'Без ограничения');
    await _pick(tester, 'settings_generation_max_steps', 'Без ограничения');

    expect(gateway.settingsSetCalls.last['max_response_tokens'], isNull);
    expect(gateway.settingsSetCalls.last['max_tool_steps'], isNull);
    expect(find.text('Без ограничения'), findsNWidgets(2));

    await tester.tap(find.byKey(const Key('settings_nav_general')));
    await tester.pumpAndSettle();
    expect(_fieldText(tester, 'settings_max_steps'), '');
    expect(_fieldText(tester, 'settings_max_tokens'), '');
  });

  testWidgets('a failed limit write is shown and rolls the row back', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      profileSettings: const <String, dynamic>{
        'max_tool_steps': 8,
        'max_response_tokens': 2048,
      },
    );
    await _pumpGeneration(tester, gateway: gateway);
    gateway.settingsSetError = 'Профиль доступен только для чтения.';

    await _pick(tester, 'settings_generation_max_steps', '16');

    expect(find.byKey(const Key('settings_generation_error')), findsOneWidget);
    expect(
      find.text('Не удалось сохранить: Профиль доступен только для чтения.'),
      findsOneWidget,
    );
    expect(find.text('8'), findsOneWidget);
    expect(find.text('16'), findsNothing);
  });

  testWidgets('a failed reasoning write is shown and rolls the row back', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      reasoningLevel: 'medium',
    );
    final controller = await _pumpGeneration(tester, gateway: gateway);
    gateway.configSetError = 'Ядро не приняло уровень.';

    await _pick(tester, 'settings_generation_reasoning', 'Высокий');

    expect(find.byKey(const Key('settings_generation_error')), findsOneWidget);
    expect(
      find.text('Не удалось сохранить: Ядро не приняло уровень.'),
      findsOneWidget,
    );
    expect(find.text('Средний'), findsOneWidget);
    expect(find.text('Высокий'), findsNothing);
    expect(controller.reasoningLevel, 'medium');
    expect(controller.defaultChatReasoning, 'off');
  });
}
