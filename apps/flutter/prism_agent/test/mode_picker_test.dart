import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/core/gateway_client.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/theme.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

Future<ChatController> _pumpApp(
  WidgetTester tester, {
  FakeGateway? gateway,
}) async {
  tester.view.physicalSize = const Size(1280, 820);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final controller = ChatController(
    gateway: gateway ?? FakeGateway(),
    autoConnect: false,
  );
  await controller.connect();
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
  return controller;
}

Future<void> _openModeChip(WidgetTester tester) async {
  await tester.tap(find.byKey(const Key('mode_chip')));
  await tester.pumpAndSettle();
}

Future<void> _openActions(WidgetTester tester) async {
  await tester.tap(find.byKey(const Key('composer_actions_chip')));
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('the chip lists the modes the core reported', (tester) async {
    final controller = await _pumpApp(tester);

    await _openModeChip(tester);

    expect(find.byKey(const Key('mode_picker_panel')), findsOneWidget);
    for (final label in <String>[
      'Универсальный',
      'Кодер',
      'Исследование',
      'Автоматизация',
      'Документы',
    ]) {
      expect(
        find.descendant(
          of: find.byKey(const Key('mode_picker_panel')),
          matching: find.text(label),
        ),
        findsOneWidget,
      );
    }
    // The five core ids are shown under their labels, so the mapping to what
    // `prism.execute` sends is visible.
    expect(find.text('coder'), findsOneWidget);

    controller.dispose();
  });

  testWidgets('picking a mode closes the panel and updates the chip', (
    tester,
  ) async {
    final controller = await _pumpApp(tester);
    await _openModeChip(tester);

    await tester.tap(find.byKey(const Key('mode_option_coder')));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('mode_picker_panel')), findsNothing);
    expect(controller.selectedModeId, 'coder');
    expect(
      find.descendant(
        of: find.byKey(const Key('mode_chip')),
        matching: find.text('Кодер'),
      ),
      findsOneWidget,
    );

    // The next turn carries the picked mode id.
    await tester.enterText(
      find.byKey(const Key('composer_input')),
      'Спроектируй изменение',
    );
    await tester.pump();
    await tester.tap(find.byKey(const Key('send_message')));
    await tester.pumpAndSettle();

    final gateway = controller.gateway as FakeGateway;
    expect(gateway.executeParams.single['mode_id'], 'coder');

    controller.dispose();
  });

  testWidgets('a mode change keeps the visible transcript', (tester) async {
    final controller = await _pumpApp(tester);
    controller.activeSession.messages.addAll(<ChatMessage>[
      ChatMessage(role: ChatRole.user, text: 'Старое сообщение'),
      ChatMessage(role: ChatRole.assistant, text: 'Старый ответ'),
    ]);
    await tester.pumpAndSettle();

    await _openModeChip(tester);
    await tester.tap(find.byKey(const Key('mode_option_research')));
    await tester.pumpAndSettle();

    expect(find.text('Старое сообщение'), findsWidgets);
    expect(find.text('Старый ответ'), findsWidgets);
    expect(controller.selectedModeId, 'research');

    controller.dispose();
  });

  testWidgets('the actions panel lists the core titles and hints', (
    tester,
  ) async {
    final controller = await _pumpApp(tester);

    await _openActions(tester);

    expect(find.byKey(const Key('mode_actions_panel')), findsOneWidget);
    expect(find.text('План'), findsOneWidget);
    expect(find.text('Разложить задачу на шаги'), findsOneWidget);
    expect(find.text('Разбор'), findsOneWidget);
    expect(find.text('Проверить результат и риски'), findsOneWidget);
    expect(
      find.descendant(
        of: find.byKey(const Key('mode_actions_panel')),
        matching: find.text('ДЕЙСТВИЯ РЕЖИМА · Универсальный'),
      ),
      findsOneWidget,
    );

    controller.dispose();
  });

  testWidgets('a picked action becomes a one-shot chip above the input', (
    tester,
  ) async {
    final controller = await _pumpApp(tester);
    await _openActions(tester);

    await tester.tap(find.byKey(const Key('mode_action_option_review')));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('mode_actions_panel')), findsNothing);
    expect(controller.selectedActionId, 'review');
    expect(
      find.descendant(
        of: find.byKey(const Key('composer_action_chip')),
        matching: find.text('Разбор'),
      ),
      findsOneWidget,
    );

    // Clearing the label never sends anything.
    await tester.tap(find.byKey(const Key('composer_action_clear')));
    await tester.pumpAndSettle();
    expect(controller.selectedActionId, isNull);
    expect(find.byKey(const Key('composer_action_chip')), findsNothing);

    controller.dispose();
  });

  testWidgets('an empty catalog is named as empty, not filled with rows', (
    tester,
  ) async {
    final controller = await _pumpApp(
      tester,
      gateway: FakeGateway(
        modeActionsByMode: const <String, List<Map<String, dynamic>>>{
          'universal': <Map<String, dynamic>>[],
        },
      ),
    );

    await _openActions(tester);

    expect(find.byKey(const Key('mode_actions_empty')), findsOneWidget);
    expect(find.textContaining('ядро вернуло пустой каталог'), findsOneWidget);
    expect(find.byKey(const Key('mode_action_option_plan')), findsNothing);

    controller.dispose();
  });

  testWidgets('a refused catalog explains the refusal and offers retry', (
    tester,
  ) async {
    final controller = await _pumpApp(
      tester,
      gateway: FakeGateway(modeActionsMissing: true),
    );

    await _openActions(tester);

    expect(find.byKey(const Key('mode_actions_unavailable')), findsOneWidget);
    expect(find.textContaining('не поддерживает'), findsOneWidget);
    expect(find.byKey(const Key('mode_actions_retry')), findsOneWidget);

    controller.dispose();
  });

  testWidgets('a core without modes says so instead of inventing a list', (
    tester,
  ) async {
    final controller = await _pumpApp(
      tester,
      gateway: _ModeCatalogMissingGateway(),
    );

    await _openModeChip(tester);

    expect(find.byKey(const Key('mode_picker_unavailable')), findsOneWidget);
    expect(find.textContaining('prism.capabilities.list'), findsOneWidget);
    expect(find.byKey(const Key('mode_picker_retry')), findsOneWidget);

    controller.dispose();
  });
}

class _ModeCatalogMissingGateway extends FakeGateway {
  @override
  Future<Map<String, dynamic>> call(
    String method, [
    Map<String, dynamic> params = const <String, dynamic>{},
  ]) {
    if (method == 'prism.capabilities.list') {
      throw GatewayRpcException(
        method: method,
        code: -32601,
        message: 'unknown method: prism.capabilities.list',
      );
    }
    return super.call(method, params);
  }
}
