import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/approval.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/widgets/approval_card.dart';
import 'package:prism_agent/ui/widgets/message_bubble.dart';

import 'support/fake_gateway.dart';

/// Regression for 0.1.10.63: the transcript used to draw every approval card
/// AFTER the last message, so a card that arrived mid-conversation dangled at
/// the bottom and the turns that followed it were drawn above it. The list is
/// now one timeline ordered by `ChatMessage.createdAt` / card `receivedAt`.
ChatController _controllerWith({
  required List<ChatMessage> messages,
  required List<PrismApprovalRequest> approvals,
}) {
  final controller = ChatController(
    gateway: FakeGateway(model: 'anthropic/claude-sonnet-4.5'),
    autoConnect: false,
  );
  final session = controller.activeSession;
  session.title = 'Одобрения в ленте';
  session.messages.addAll(messages);
  session.approvals.addAll(approvals);
  session.approvalRevision += 1;
  return controller;
}

PrismApprovalRequest _card(String id, DateTime at) {
  return PrismApprovalRequest(
    requestId: id,
    serverRequestId: 'srq-$id',
    sessionId: 'runtime-1',
    command:
        'Prism action: write_file\n'
        'Redacted arguments: {"path":"note.txt"}',
    description: 'Записать файл note.txt в рабочей папке проекта.',
    toolName: 'write_workspace_file',
    choices: const <PrismApprovalChoice>[
      PrismApprovalChoice.once,
      PrismApprovalChoice.deny,
    ],
    receivedAt: at,
    timeout: const Duration(seconds: 180),
  );
}

Future<void> _pump(WidgetTester tester, ChatController controller) async {
  tester.view.physicalSize = const Size(1280, 2000);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    MaterialApp(
      debugShowCheckedModeBanner: false,
      home: ChatScreen(controller: controller),
    ),
  );
  await tester.pumpAndSettle();
}

ChatMessage _bubble(ChatRole role, String text, DateTime at) =>
    ChatMessage(role: role, text: text, createdAt: at);

/// Top edge of the bubble carrying [text] (the composer never contains it).
double _bubbleTop(WidgetTester tester, String text) {
  final bubble = find.ancestor(
    of: find.text(text),
    matching: find.byType(MessageBubble),
  );
  expect(bubble, findsOneWidget, reason: 'bubble «$text» must be on screen');
  return tester.getTopLeft(bubble.first).dy;
}

double _cardTop(WidgetTester tester, String id) {
  final card = find.byKey(Key('approval_card_$id'));
  expect(card, findsOneWidget);
  return tester.getTopLeft(card).dy;
}

void main() {
  testWidgets('an approval card sits between the turns that surround it', (
    tester,
  ) async {
    final controller = _controllerWith(
      messages: <ChatMessage>[
        _bubble(
          ChatRole.user,
          'Запиши отчёт в note.txt.',
          DateTime(2026, 11, 19, 10),
        ),
        _bubble(
          ChatRole.assistant,
          'Нужно подтверждение записи файла.',
          DateTime(2026, 11, 19, 10, 0, 30),
        ),
        _bubble(
          ChatRole.user,
          'Разрешил. Теперь проверь тесты.',
          DateTime(2026, 11, 19, 10, 5),
        ),
        _bubble(
          ChatRole.assistant,
          'Тесты прошли: 719 из 721.',
          DateTime(2026, 11, 19, 10, 6),
        ),
      ],
      approvals: <PrismApprovalRequest>[
        _card('req-mid', DateTime(2026, 11, 19, 10, 1)),
      ],
    );
    addTearDown(controller.dispose);
    await _pump(tester, controller);
    expect(find.byType(PrismApprovalCard), findsOneWidget);

    final before = _bubbleTop(tester, 'Нужно подтверждение записи файла.');
    final card = _cardTop(tester, 'req-mid');
    final after = _bubbleTop(tester, 'Разрешил. Теперь проверь тесты.');
    final last = _bubbleTop(tester, 'Тесты прошли: 719 из 721.');

    expect(before, lessThan(card));
    expect(card, lessThan(after));
    expect(after, lessThan(last));
  });

  testWidgets(
    'a card older than every loaded turn still leads the transcript',
    (tester) async {
      final controller = _controllerWith(
        messages: <ChatMessage>[
          _bubble(
            ChatRole.user,
            'Продолжай в фоне.',
            DateTime(2026, 11, 19, 12),
          ),
        ],
        approvals: <PrismApprovalRequest>[
          _card('req-old', DateTime(2026, 11, 19, 9)),
        ],
      );
      addTearDown(controller.dispose);
      await _pump(tester, controller);

      expect(
        _cardTop(tester, 'req-old'),
        lessThan(_bubbleTop(tester, 'Продолжай в фоне.')),
      );
    },
  );

  testWidgets('two cards keep their own arrival order inside the timeline', (
    tester,
  ) async {
    final controller = _controllerWith(
      messages: <ChatMessage>[
        _bubble(ChatRole.user, 'Первый ход.', DateTime(2026, 11, 19, 10)),
        _bubble(ChatRole.user, 'Третий ход.', DateTime(2026, 11, 19, 10, 20)),
      ],
      approvals: <PrismApprovalRequest>[
        _card('req-a', DateTime(2026, 11, 19, 10, 5)),
        _card('req-b', DateTime(2026, 11, 19, 10, 10)),
      ],
    );
    addTearDown(controller.dispose);
    await _pump(tester, controller);

    final first = _bubbleTop(tester, 'Первый ход.');
    final a = _cardTop(tester, 'req-a');
    final b = _cardTop(tester, 'req-b');
    final third = _bubbleTop(tester, 'Третий ход.');
    expect(first, lessThan(a));
    expect(a, lessThan(b));
    expect(b, lessThan(third));
  });

  testWidgets('a card that arrives after the last turn is drawn last', (
    tester,
  ) async {
    final controller = _controllerWith(
      messages: <ChatMessage>[
        _bubble(ChatRole.user, 'Последний ход.', DateTime(2026, 11, 19, 10)),
      ],
      approvals: <PrismApprovalRequest>[
        _card('req-tail', DateTime(2026, 11, 19, 10, 1)),
      ],
    );
    addTearDown(controller.dispose);
    await _pump(tester, controller);

    expect(
      _bubbleTop(tester, 'Последний ход.'),
      lessThan(_cardTop(tester, 'req-tail')),
    );
  });
}
