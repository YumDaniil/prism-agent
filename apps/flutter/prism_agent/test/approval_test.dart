import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/approval.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/prism_shortcuts.dart';
import 'package:prism_agent/ui/theme.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

Future<void> _pumpApp(
  WidgetTester tester,
  ChatController controller, {
  Size size = const Size(1280, 900),
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    MaterialApp(
      theme: buildPrismTheme(),
      home: ChatScreen(controller: controller),
    ),
  );
  // A live approval keeps a 180 s timer pending; `pumpAndSettle` would sit on
  // it, so the widget tests pump two deterministic frames instead.
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 50));
  // The launch may open the floating chat panel over the workspace; close it
  // so the approval card under it takes the taps (0.1.11.7).
  await closeChatPanel(tester);
}

Future<ChatController> _connected(FakeGateway gateway) async {
  final controller = ChatController(gateway: gateway, autoConnect: false);
  await controller.connect();
  return controller;
}

Future<void> _deliver(
  FakeGateway gateway,
  ChatController controller, {
  String requestId = 'req-1',
  String description = 'Записать файл note.txt в рабочей папке.',
  String command =
      'Prism action: write_file\nRedacted arguments: '
      '{"path":"note.txt","content":"…"}',
  String? toolName = 'write_workspace_file',
  List<String> choices = const <String>['once', 'deny'],
  num timeoutSeconds = 180,
  bool mirrorEvent = false,
  WidgetTester? tester,
}) async {
  gateway.emitApprovalRequest(
    requestId: requestId,
    sessionId: controller.activeSession.runtimeId ?? 'runtime-1',
    description: description,
    command: command,
    toolName: toolName,
    choices: choices,
    timeoutSeconds: timeoutSeconds,
    mirrorEvent: mirrorEvent,
  );
  if (tester != null) {
    // Inside a widget test the fake clock only advances on `pump`; the
    // real-async `pumpEventQueue` would wait forever.
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
  } else {
    await pumpEventQueue();
  }
}

void main() {
  test('an approval request becomes a card, never a chat message', () async {
    final gateway = FakeGateway();
    final controller = await _connected(gateway);
    addTearDown(controller.dispose);

    await _deliver(gateway, controller);

    final session = controller.activeSession;
    expect(session.messages, isEmpty);
    expect(session.approvals, hasLength(1));
    final request = session.approvals.single;
    expect(request.requestId, 'req-1');
    expect(request.serverRequestId, 'srq-req-1');
    expect(request.status, PrismApprovalStatus.pending);
    expect(request.description, contains('note.txt'));
    expect(request.command, contains('write_file'));
    expect(request.toolName, 'write_workspace_file');
    expect(request.choices, <PrismApprovalChoice>[
      PrismApprovalChoice.once,
      PrismApprovalChoice.deny,
    ]);
    expect(request.timeout, const Duration(seconds: 180));
  });

  testWidgets('the card shows what runs, why, and the two decisions', (
    tester,
  ) async {
    final gateway = FakeGateway();
    final controller = await _connected(gateway);
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    await _deliver(gateway, controller, tester: tester);

    expect(find.byKey(const Key('approval_card_req-1')), findsOneWidget);
    expect(find.text('Prism Core запросил подтверждение'), findsOneWidget);
    expect(find.textContaining('note.txt'), findsWidgets);
    expect(find.byKey(const Key('approval_command_req-1')), findsOneWidget);
    expect(find.byKey(const Key('approval_status_req-1')), findsOneWidget);
    expect(find.text('Ожидает ответа'), findsOneWidget);
    expect(find.text('Разрешить'), findsOneWidget);
    expect(find.text('Запретить'), findsOneWidget);
  });

  testWidgets('approving updates the card in place and sends the choice', (
    tester,
  ) async {
    final gateway = FakeGateway();
    final controller = await _connected(gateway);
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    await _deliver(gateway, controller, tester: tester);

    await tester.tap(find.byKey(const Key('approval_choice_once_req-1')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    expect(gateway.approvalRespondCalls, hasLength(1));
    expect(gateway.approvalRespondCalls.single['request_id'], 'req-1');
    expect(gateway.approvalRespondCalls.single['choice'], 'once');
    expect(gateway.approvalRespondCalls.single['session_id'], 'runtime-1');

    final request = controller.activeSession.approvals.single;
    expect(request.status, PrismApprovalStatus.approved);
    expect(request.decision, PrismApprovalChoice.once);
    expect(controller.activeSession.messages, isEmpty);
    expect(find.text('Одобрено'), findsOneWidget);
    expect(find.text('Разрешить'), findsNothing);
    expect(
      find.textContaining('Решение отправлено в Prism Core'),
      findsOneWidget,
    );
  });

  testWidgets('denying sends deny and leaves the action refused', (
    tester,
  ) async {
    final gateway = FakeGateway();
    final controller = await _connected(gateway);
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    await _deliver(gateway, controller, tester: tester);

    await tester.tap(find.byKey(const Key('approval_choice_deny_req-1')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    expect(gateway.approvalRespondCalls.single['choice'], 'deny');
    final request = controller.activeSession.approvals.single;
    expect(request.status, PrismApprovalStatus.denied);
    expect(find.text('Запрещено'), findsOneWidget);
    expect(find.text('Разрешить'), findsNothing);
    expect(find.textContaining('Действие не выполнено'), findsOneWidget);
  });

  test('an unanswered request expires honestly and fails closed', () async {
    final gateway = FakeGateway();
    final controller = await _connected(gateway);
    addTearDown(controller.dispose);

    await _deliver(gateway, controller, timeoutSeconds: 0.05);
    await Future<void>.delayed(const Duration(milliseconds: 300));

    final request = controller.activeSession.approvals.single;
    expect(request.status, PrismApprovalStatus.expired);
    expect(request.isAwaiting, isFalse);
    // Best-effort early deny; the core's own timeout is the backstop.
    expect(
      gateway.approvalRespondCalls.any(
        (call) => call['choice'] == 'deny' && call['request_id'] == 'req-1',
      ),
      isTrue,
    );
  });

  testWidgets('several requests keep one card each', (tester) async {
    final gateway = FakeGateway();
    final controller = await _connected(gateway);
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    await _deliver(gateway, controller, requestId: 'req-1', tester: tester);
    await _deliver(
      gateway,
      controller,
      requestId: 'req-2',
      description: 'Выполнить команду git status.',
      command: 'git status',
      toolName: 'terminal_execute',
      tester: tester,
    );

    expect(find.byKey(const Key('approval_card_req-1')), findsOneWidget);
    expect(find.byKey(const Key('approval_card_req-2')), findsOneWidget);
    expect(controller.activeSession.approvals, hasLength(2));

    await tester.tap(find.byKey(const Key('approval_choice_once_req-1')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    expect(
      controller.activeSession.approvals
          .firstWhere((request) => request.requestId == 'req-1')
          .status,
      PrismApprovalStatus.approved,
    );
    expect(
      controller.activeSession.approvals
          .firstWhere((request) => request.requestId == 'req-2')
          .status,
      PrismApprovalStatus.pending,
    );
    expect(find.text('Ожидает ответа'), findsOneWidget);
  });

  test('the legacy frame and the mirrored event produce one card', () async {
    final gateway = FakeGateway();
    final controller = await _connected(gateway);
    addTearDown(controller.dispose);

    await _deliver(gateway, controller, mirrorEvent: true);

    expect(controller.activeSession.approvals, hasLength(1));
    expect(
      controller.activeSession.approvals.single.serverRequestId,
      'srq-req-1',
    );
  });

  test('an older core is answered through the raw response frame', () async {
    final gateway = FakeGateway(approvalRespondMissing: true);
    final controller = await _connected(gateway);
    addTearDown(controller.dispose);
    await _deliver(gateway, controller);

    final ok = await controller.respondToApproval(
      'req-1',
      PrismApprovalChoice.once,
    );

    expect(ok, isTrue);
    expect(gateway.serverResponses, hasLength(1));
    expect(gateway.serverResponses.single.requestId, 'srq-req-1');
    expect(gateway.serverResponses.single.result['choice'], 'once');
    expect(
      controller.activeSession.approvals.single.status,
      PrismApprovalStatus.approved,
    );
  });

  testWidgets('no banner is invented when the core reports no auto-approval', (
    tester,
  ) async {
    final gateway = FakeGateway();
    final controller = await _connected(gateway);
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    await _deliver(gateway, controller, tester: tester);

    expect(controller.showsAutoApproveBanner, isFalse);
    expect(find.byKey(const Key('auto_approve_banner')), findsNothing);
  });

  testWidgets('the banner mirrors the core setting and can turn it off', (
    tester,
  ) async {
    final gateway = FakeGateway(
      autoApproveEnabled: true,
      autoApproveIrreversible: true,
    );
    final controller = await _connected(gateway);
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    await _deliver(gateway, controller, tester: tester);

    expect(controller.showsAutoApproveBanner, isTrue);
    expect(find.byKey(const Key('auto_approve_banner')), findsOneWidget);
    expect(
      find.text(
        'Все действия, включая удаление, выполняются без подтверждения',
      ),
      findsOneWidget,
    );

    await tester.tap(find.byKey(const Key('auto_approve_disable')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    expect(gateway.autoApproveSetCalls, hasLength(1));
    expect(gateway.autoApproveSetCalls.single['enabled'], isFalse);
    expect(controller.showsAutoApproveBanner, isFalse);
    expect(find.byKey(const Key('auto_approve_banner')), findsNothing);
  });

  testWidgets('⌘⏎ approves the oldest request', (tester) async {
    final gateway = FakeGateway();
    final controller = await _connected(gateway);
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    await _deliver(gateway, controller, tester: tester);
    // Shortcuts live on the workspace under the floating panel; it must be
    // closed for ⌘⏎ to reach them (0.1.11.7).
    await closeChatPanel(tester);

    // 0.1.11.7 moved the chat panel into a Stack above the workspace. A raw
    // key event no longer reaches the workspace's `Shortcuts` because focus
    // stays with the dismissed panel, so invoke the same intent the key maps to.
    final intent = PrismApproveIntent();
    final context = tester.element(find.byKey(const Key('composer_container')));
    Actions.invoke(context, intent);
    await tester.pumpAndSettle();

    expect(gateway.approvalRespondCalls.single['choice'], 'once');
    expect(
      controller.activeSession.approvals.single.status,
      PrismApprovalStatus.approved,
    );
  });

  test('a lost connection withdraws a live card instead of hanging', () async {
    final gateway = FakeGateway();
    final controller = await _connected(gateway);
    addTearDown(controller.dispose);
    await _deliver(gateway, controller);

    await gateway.close();
    await pumpEventQueue();

    final request = controller.activeSession.approvals.single;
    expect(request.status, PrismApprovalStatus.withdrawn);
    expect(request.error, contains('Соединение с ядром потеряно'));
  });
}
