import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/core/gateway_client.dart';
import 'package:prism_agent/ui/theme.dart';
import 'package:prism_agent/ui/widgets/message_bubble.dart';
import 'package:prism_agent/ui/widgets/reasoning_block.dart';

import 'support/fake_gateway.dart';

GatewayEvent _reasoning(String executionId, String runtimeId, String text) {
  return GatewayEvent(
    type: 'prism.execution.reasoning',
    sessionId: '',
    payload: <String, dynamic>{
      'execution_id': executionId,
      'runtime_session_id': runtimeId,
      'text': text,
    },
    params: const <String, dynamic>{},
  );
}

Widget _messageApp(ChatMessage message) {
  return MaterialApp(
    theme: buildPrismTheme(),
    home: Scaffold(
      body: Center(
        child: SizedBox(
          width: 700,
          child: MessageBubble(message: message, showTimestamp: false),
        ),
      ),
    ),
  );
}

void main() {
  testWidgets('reasoning deltas reach the message and never the answer text', (
    tester,
  ) async {
    final gateway = FakeGateway(holdExecute: true);
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();

    final turn = controller.sendMessage('Проверь поток рассуждений');
    await tester.pump();
    await tester.pump();
    final executionId = gateway.executeParams.single['execution_id'] as String;
    final assistant = controller.activeSession.messages.last;

    gateway.emitEvent(_reasoning(executionId, 'runtime-1', 'Сначала '));
    gateway.emitEvent(_reasoning(executionId, 'runtime-1', 'проверяю вход.'));
    await tester.pump();

    expect(assistant.reasoning, 'Сначала проверяю вход.');
    expect(assistant.text, isNot(contains('проверяю')));
    expect(assistant.streaming, isTrue);

    gateway.releaseExecute(answer: 'Готово.');
    await turn;
    await tester.pump();

    expect(assistant.streaming, isFalse);
    expect(assistant.reasoning, 'Сначала проверяю вход.');
    expect(assistant.text, 'Готово.');
  });

  testWidgets('a reasoning-only turn is not reported as an empty answer', (
    tester,
  ) async {
    final gateway = FakeGateway(holdExecute: true, emitInitialDelta: false);
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();

    final turn = controller.sendMessage('Подумай без финального текста');
    await tester.pump();
    await tester.pump();
    final executionId = gateway.executeParams.single['execution_id'] as String;
    gateway.emitEvent(
      _reasoning(executionId, 'runtime-1', 'Только размышление.'),
    );
    await tester.pump();

    gateway.releaseExecute(answer: '', emitTailDelta: false);
    await turn;
    await tester.pump();

    final assistant = controller.activeSession.messages.last;
    expect(assistant.isError, isFalse);
    expect(assistant.text, isEmpty);
    expect(assistant.reasoning, 'Только размышление.');
  });

  testWidgets('reasoning block is collapsed by default and expands on click', (
    tester,
  ) async {
    final message = ChatMessage(
      role: ChatRole.assistant,
      text: 'Ответ после размышления.',
      reasoning: 'Сначала проверяю ввод, затем собираю ответ.',
    );
    await tester.pumpWidget(_messageApp(message));

    expect(find.byKey(const Key('reasoning_block')), findsOneWidget);
    expect(find.text(ReasoningBlock.completedTitle), findsOneWidget);
    expect(find.byKey(const Key('reasoning_body')), findsNothing);

    await tester.tap(find.byKey(const Key('reasoning_toggle')));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('reasoning_body')), findsOneWidget);
    expect(
      find.text('Сначала проверяю ввод, затем собираю ответ.'),
      findsOneWidget,
    );

    await tester.tap(find.byKey(const Key('reasoning_toggle')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('reasoning_body')), findsNothing);
  });

  testWidgets('no reasoning means no block at all', (tester) async {
    final message = ChatMessage(
      role: ChatRole.assistant,
      text: 'Просто ответ без процесса.',
    );
    await tester.pumpWidget(_messageApp(message));

    expect(find.byKey(const Key('reasoning_block')), findsNothing);
    expect(find.byKey(const Key('reasoning_toggle')), findsNothing);
    expect(find.text(ReasoningBlock.completedTitle), findsNothing);
    expect(find.text(ReasoningBlock.streamingTitle), findsNothing);
  });

  testWidgets('a collapsed block stays collapsed while deltas lengthen it', (
    tester,
  ) async {
    final message = ChatMessage(
      role: ChatRole.assistant,
      streaming: true,
      reasoning: 'Первый шаг.',
    );
    await tester.pumpWidget(_messageApp(message));

    expect(find.text(ReasoningBlock.streamingTitle), findsOneWidget);
    expect(find.byKey(const Key('reasoning_body')), findsNothing);

    message.reasoning = 'Первый шаг. Второй шаг. Третий шаг.';
    await tester.pumpWidget(_messageApp(message));
    await tester.pump();

    expect(find.text(ReasoningBlock.streamingTitle), findsOneWidget);
    expect(find.byKey(const Key('reasoning_body')), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('an open block survives text updates and the finished title', (
    tester,
  ) async {
    final message = ChatMessage(
      role: ChatRole.assistant,
      streaming: true,
      reasoning: 'Первый шаг.',
    );
    await tester.pumpWidget(_messageApp(message));

    await tester.tap(find.byKey(const Key('reasoning_toggle')));
    await tester.pumpAndSettle();
    expect(find.text('Первый шаг.'), findsOneWidget);

    message.reasoning = 'Первый шаг. Второй шаг.';
    await tester.pumpWidget(_messageApp(message));
    await tester.pump();
    expect(find.byKey(const Key('reasoning_body')), findsOneWidget);
    expect(find.text('Первый шаг. Второй шаг.'), findsOneWidget);

    message.streaming = false;
    message.text = 'Готовый ответ.';
    await tester.pumpWidget(_messageApp(message));
    await tester.pump();

    expect(find.text(ReasoningBlock.completedTitle), findsOneWidget);
    expect(find.byKey(const Key('reasoning_body')), findsOneWidget);
    expect(find.text('Первый шаг. Второй шаг.'), findsOneWidget);
  });

  testWidgets('the reasoning body follows the transcript font size', (
    tester,
  ) async {
    final message = ChatMessage(
      role: ChatRole.assistant,
      text: 'Ответ.',
      reasoning: 'Размышление.',
    );
    await tester.pumpWidget(
      MaterialApp(
        theme: buildPrismTheme(),
        home: Scaffold(
          body: SizedBox(
            width: 700,
            child: MessageBubble(
              message: message,
              showTimestamp: false,
              fontSize: 16,
            ),
          ),
        ),
      ),
    );
    await tester.tap(find.byKey(const Key('reasoning_toggle')));
    await tester.pumpAndSettle();

    final body = tester.widget<SelectableText>(
      find.byKey(const Key('reasoning_body')),
    );
    expect(body.style?.fontSize, 15, reason: 'max(10, 16 - 1)');
  });

  testWidgets('a very long reasoning fragment scrolls inside the block', (
    tester,
  ) async {
    final longText = List<String>.generate(
      300,
      (index) => 'Строка рассуждения $index.',
    ).join(' ');
    final message = ChatMessage(
      role: ChatRole.assistant,
      text: 'Итог.',
      reasoning: longText,
    );
    await tester.pumpWidget(_messageApp(message));

    await tester.tap(find.byKey(const Key('reasoning_toggle')));
    await tester.pumpAndSettle();

    final scroll = find.byKey(const Key('reasoning_body_scroll'));
    expect(scroll, findsOneWidget);
    expect(tester.getSize(scroll).height, lessThanOrEqualTo(420));
    expect(
      tester
          .widget<SelectableText>(find.byKey(const Key('reasoning_body')))
          .data,
      longText,
    );
    expect(tester.takeException(), isNull);
  });
}
