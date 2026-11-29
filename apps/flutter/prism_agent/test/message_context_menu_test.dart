import 'package:material_ui/material_ui.dart';
import 'package:flutter/gestures.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/theme.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

ChatController _conversation({
  bool twoAnswers = false,
  bool errorAnswer = false,
}) {
  final controller = ChatController(
    gateway: FakeGateway(modelIds: const <String>['model-a']),
    autoConnect: false,
  );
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
      text: errorAnswer
          ? 'Ядро недоступно'
          : '## План\n\n1. Собрать\n2. Проверить',
      isError: errorAnswer,
      createdAt: DateTime(2026, 11, 19, 10, 1),
    ),
    if (twoAnswers) ...<ChatMessage>[
      ChatMessage(
        role: ChatRole.user,
        text: 'Уточни сроки',
        createdAt: DateTime(2026, 11, 19, 10, 2),
      ),
      ChatMessage(
        role: ChatRole.assistant,
        text: 'Сроки: пятница.',
        createdAt: DateTime(2026, 11, 19, 10, 3),
      ),
    ],
  ]);
  return controller;
}

Future<void> _pump(WidgetTester tester, ChatController controller) async {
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

Future<void> _rightClick(WidgetTester tester, Finder target) async {
  await tester.tap(target, buttons: kSecondaryButton);
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('assistant right-click offers copy, retry and select all only', (
    tester,
  ) async {
    final controller = _conversation();
    addTearDown(controller.dispose);
    await _pump(tester, controller);

    await _rightClick(tester, find.byKey(const Key('assistant_message_text')));

    expect(find.byKey(const Key('message_menu_copy')), findsOneWidget);
    expect(find.byKey(const Key('message_menu_retry')), findsOneWidget);
    expect(find.byKey(const Key('message_menu_select_all')), findsOneWidget);
    expect(find.text('Копировать'), findsOneWidget);
    expect(find.text('Повторить'), findsOneWidget);
    expect(find.text('Выделить всё'), findsOneWidget);
    // Not in the macOS reference, so the menu never pretends to support it.
    expect(find.text('Копировать как Markdown'), findsNothing);
    expect(find.text('Ветка от сообщения'), findsNothing);
  });

  testWidgets('a user turn has no retry item', (tester) async {
    final controller = _conversation();
    addTearDown(controller.dispose);
    await _pump(tester, controller);

    await _rightClick(tester, find.byKey(const Key('user_message_text')));

    expect(find.byKey(const Key('message_menu_copy')), findsOneWidget);
    expect(find.byKey(const Key('message_menu_select_all')), findsOneWidget);
    expect(find.byKey(const Key('message_menu_retry')), findsNothing);
  });

  testWidgets('only the newest answer can be retried', (tester) async {
    final controller = _conversation(twoAnswers: true);
    addTearDown(controller.dispose);
    await _pump(tester, controller);

    // The first assistant bubble is the "## План" answer.
    final firstAnswer = find.text('План', findRichText: true);
    await _rightClick(tester, firstAnswer);
    expect(find.byKey(const Key('message_menu_retry')), findsNothing);
  });

  testWidgets('copy puts the whole message on the clipboard', (tester) async {
    final calls = <MethodCall>[];
    tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
      SystemChannels.platform,
      (call) async {
        calls.add(call);
        return null;
      },
    );
    addTearDown(
      () => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
        SystemChannels.platform,
        null,
      ),
    );

    final controller = _conversation();
    addTearDown(controller.dispose);
    await _pump(tester, controller);

    await _rightClick(tester, find.byKey(const Key('assistant_message_text')));
    await tester.tap(find.byKey(const Key('message_menu_copy')));
    await tester.pumpAndSettle();

    final copy = calls.where((call) => call.method == 'Clipboard.setData');
    expect(copy, hasLength(1));
    expect(
      (copy.single.arguments as Map<Object?, Object?>)['text'],
      controller.activeSession.messages.last.text,
    );
    // The copy confirmation keeps a 1.4 s timer alive.
    await tester.pump(const Duration(seconds: 2));
  });

  testWidgets('select all selects the whole user message', (tester) async {
    final controller = _conversation();
    addTearDown(controller.dispose);
    await _pump(tester, controller);

    await _rightClick(tester, find.byKey(const Key('user_message_text')));
    await tester.tap(find.byKey(const Key('message_menu_select_all')));
    await tester.pump();

    final editable = tester.state<EditableTextState>(
      find.descendant(
        of: find.byKey(const Key('user_message_text')),
        matching: find.byType(EditableText),
      ),
    );
    expect(
      editable.textEditingValue.selection,
      const TextSelection(
        baseOffset: 0,
        extentOffset: 'Собери план релиза'.length,
      ),
    );
  });

  testWidgets('retry runs the last turn again without duplicating it', (
    tester,
  ) async {
    final gateway = FakeGateway(modelIds: const <String>['model-a']);
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    final session = controller.activeSession;
    session.messages.addAll(<ChatMessage>[
      ChatMessage(role: ChatRole.user, text: 'Собери план релиза'),
      ChatMessage(role: ChatRole.assistant, text: 'Черновик'),
    ]);
    await _pump(tester, controller);

    await _rightClick(tester, find.byKey(const Key('assistant_message_text')));
    await tester.tap(find.byKey(const Key('message_menu_retry')));
    await tester.pumpAndSettle();

    expect(gateway.executeCalls, 1);
    expect(session.messages, hasLength(2));
    expect(session.messages.first.text, 'Собери план релиза');
    expect(session.messages.last.text, 'Ответ ядра');
  });
}
