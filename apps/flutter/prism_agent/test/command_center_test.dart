import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/theme.dart';
import 'package:prism_agent/ui/widgets/command_center.dart';
import 'package:prism_agent/ui/widgets/model_manager.dart';
import 'package:prism_agent/ui/widgets/settings_window.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

Future<void> _pumpApp(WidgetTester tester, ChatController controller) async {
  tester.view.physicalSize = const Size(1280, 820);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    MaterialApp(
      theme: buildPrismTheme(),
      home: ChatScreen(controller: controller),
    ),
  );
  await tester.pumpAndSettle();
  // The launch may open the floating chat panel; close it so the taps reach
  // the workspace under it (0.1.11.7).
  await closeChatPanel(tester);
}

Future<void> _pressCommandPeriod(WidgetTester tester) async {
  await tester.sendKeyDownEvent(LogicalKeyboardKey.metaLeft);
  await tester.sendKeyEvent(LogicalKeyboardKey.period);
  await tester.sendKeyUpEvent(LogicalKeyboardKey.metaLeft);
  await tester.pumpAndSettle();
}

String _heading(WidgetTester tester) {
  return tester
      .widget<Text>(find.byKey(const Key('command_center_heading')))
      .data!;
}

Future<ChatController> _connected(WidgetTester tester) async {
  final controller = ChatController(
    gateway: FakeGateway(
      model: 'test/model-a',
      modelIds: const <String>['model-a', 'model-b'],
    ),
    autoConnect: false,
  );
  addTearDown(controller.dispose);
  await _pumpApp(tester, controller);
  await controller.connect();
  await tester.pumpAndSettle();
  return controller;
}

void main() {
  testWidgets('command center opens and closes with command-period', (
    tester,
  ) async {
    await _connected(tester);

    expect(find.byType(PrismCommandCenter), findsNothing);
    await _pressCommandPeriod(tester);
    expect(find.byType(PrismCommandCenter), findsOneWidget);
    expect(_heading(tester), 'Сеансы');
    // 1280 × 820 window with the reference's 24 pt inset (Views.swift:3522).
    expect(
      tester.getSize(find.byKey(const Key('command_center_panel'))),
      const Size(1232, 772),
    );

    await _pressCommandPeriod(tester);
    expect(find.byType(PrismCommandCenter), findsNothing);
  });

  testWidgets('escape closes the command center', (tester) async {
    await _connected(tester);
    await _pressCommandPeriod(tester);
    expect(find.byType(PrismCommandCenter), findsOneWidget);

    await tester.sendKeyEvent(LogicalKeyboardKey.escape);
    await tester.pumpAndSettle();
    expect(find.byType(PrismCommandCenter), findsNothing);
  });

  testWidgets('command center switches all five sections', (tester) async {
    await _connected(tester);
    await _pressCommandPeriod(tester);

    final center = find.byType(PrismCommandCenter);

    await tester.tap(find.byKey(const Key('command_center_nav_actions')));
    await tester.pumpAndSettle();
    expect(_heading(tester), 'Действия');
    expect(
      find.descendant(of: center, matching: find.text('Быстрые действия')),
      findsOneWidget,
    );
    expect(
      find.descendant(of: center, matching: find.text('Экспорт текущего чата')),
      findsOneWidget,
    );
    expect(
      find.descendant(of: center, matching: find.text('Настройки')),
      findsOneWidget,
    );

    await tester.tap(find.byKey(const Key('command_center_nav_memory')));
    await tester.pumpAndSettle();
    expect(_heading(tester), 'Память');
    expect(
      find.byKey(const Key('command_center_memory_empty')),
      findsOneWidget,
    );

    await tester.tap(find.byKey(const Key('command_center_nav_system')));
    await tester.pumpAndSettle();
    expect(_heading(tester), 'Система');
    expect(
      find.descendant(of: center, matching: find.text('Prism Core / Gateway')),
      findsOneWidget,
    );

    await tester.tap(find.byKey(const Key('command_center_nav_usage')));
    await tester.pumpAndSettle();
    expect(_heading(tester), 'Использование');
    expect(find.byKey(const Key('command_center_usage_empty')), findsOneWidget);

    await tester.tap(find.byKey(const Key('command_center_nav_sessions')));
    await tester.pumpAndSettle();
    expect(_heading(tester), 'Сеансы');
  });

  testWidgets('actions open the model manager and it selects a model', (
    tester,
  ) async {
    final controller = await _connected(tester);
    await _pressCommandPeriod(tester);
    await tester.tap(find.byKey(const Key('command_center_nav_actions')));
    await tester.pumpAndSettle();

    final modelsRow = find.ancestor(
      of: find.text('Модели'),
      matching: find.byType(PrismControlRow),
    );
    await tester.tap(
      find.descendant(of: modelsRow, matching: find.text('Открыть')),
    );
    await tester.pumpAndSettle();

    expect(find.byType(PrismModelManager), findsOneWidget);
    expect(find.byKey(const Key('model_manager_row_model-b')), findsOneWidget);

    await tester.tap(find.byKey(const Key('model_manager_row_model-b')));
    await tester.pumpAndSettle();

    expect((controller.gateway as FakeGateway).modelSelectCalls, hasLength(1));
    expect(controller.modelName, 'model-b');
    expect(
      find.descendant(
        of: find.byKey(const Key('model_manager_row_model-b')),
        matching: find.byIcon(Icons.check_rounded),
      ),
      findsOneWidget,
    );
  });

  testWidgets('an empty catalog is explained in the manager too', (
    tester,
  ) async {
    final controller = ChatController(
      gateway: FakeGateway(model: '', modelLabel: '', modelCount: 0),
      autoConnect: false,
    );
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    await controller.connect();
    await tester.pumpAndSettle();

    await tester.tap(find.byKey(const Key('composer_model_chip')));
    await tester.pumpAndSettle();
    expect(find.textContaining('Каталог моделей пуст'), findsOneWidget);
    await tester.tap(find.byKey(const Key('model_picker_manage')));
    await tester.pumpAndSettle();

    expect(find.byType(PrismModelManager), findsOneWidget);
    expect(find.byKey(const Key('model_manager_empty')), findsOneWidget);
  });

  testWidgets('settings action opens the real settings surface', (
    tester,
  ) async {
    await _connected(tester);
    await _pressCommandPeriod(tester);
    await tester.tap(find.byKey(const Key('command_center_nav_actions')));
    await tester.pumpAndSettle();

    final settingsRow = find.ancestor(
      of: find.text('Настройки'),
      matching: find.byType(PrismControlRow),
    );
    await tester.tap(
      find.descendant(of: settingsRow, matching: find.text('Открыть')),
    );
    await tester.pumpAndSettle();

    expect(find.byType(PrismCommandCenter), findsNothing);
    expect(find.byType(PrismSettingsWindow), findsOneWidget);
    expect(find.byKey(const Key('settings_window')), findsOneWidget);
    expect(find.byKey(const Key('settings_heading')), findsOneWidget);
    expect(
      find.descendant(
        of: find.byKey(const Key('settings_window')),
        matching: find.text('Общие'),
      ),
      findsWidgets,
    );
  });
}
