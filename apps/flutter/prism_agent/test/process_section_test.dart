import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/core/gateway_client.dart';
import 'package:prism_agent/core/process_timeline.dart';
import 'package:prism_agent/core/tool_activity.dart';
import 'package:prism_agent/ui/theme.dart';
import 'package:prism_agent/ui/widgets/message_bubble.dart';
import 'package:prism_agent/ui/widgets/process_section.dart';

import 'support/fake_gateway.dart';

GatewayEvent _toolEvent(
  String executionId,
  String runtimeId,
  Map<String, dynamic> payload,
) {
  return GatewayEvent(
    type: 'prism.execution.tool',
    sessionId: '',
    payload: <String, dynamic>{
      'execution_id': executionId,
      'runtime_session_id': runtimeId,
      ...payload,
    },
    params: const <String, dynamic>{},
  );
}

GatewayEvent _reasoningEvent(
  String executionId,
  String runtimeId,
  String text,
) {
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

ToolActivity _activity({
  required String id,
  String name = 'prism_terminal',
  String arguments = '{"command": "swift test"}',
  String? command = 'swift test',
  String? result,
  String? error,
  ToolActivityStatus status = ToolActivityStatus.success,
  Duration? duration = const Duration(milliseconds: 1250),
}) {
  return ToolActivity(
    id: id,
    name: name,
    arguments: arguments,
    command: command,
    result: result,
    error: error,
    status: status,
    duration: duration,
  );
}

Future<void> _pumpMessage(
  WidgetTester tester,
  ChatMessage message, {
  double width = 760,
  bool showToolMessages = true,
}) async {
  await tester.binding.setSurfaceSize(const Size(1000, 1800));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  await tester.pumpWidget(
    MaterialApp(
      theme: buildPrismTheme(),
      home: Scaffold(
        body: Align(
          alignment: Alignment.topLeft,
          child: SizedBox(
            width: width,
            child: SingleChildScrollView(
              child: MessageBubble(
                message: message,
                showTimestamp: false,
                showToolMessages: showToolMessages,
              ),
            ),
          ),
        ),
      ),
    ),
  );
  await tester.pump();
}

void main() {
  testWidgets('tool messages off hides command cards and keeps the answer', (
    tester,
  ) async {
    final toolOnly = ChatMessage(
      role: ChatRole.assistant,
      text: 'Тесты прошли.',
    );
    toolOnly.applyToolActivity(
      _activity(id: 'call-1', result: '42 tests passed'),
    );

    await _pumpMessage(tester, toolOnly);
    expect(find.byType(ProcessSection), findsOneWidget);
    expect(find.byKey(const Key('assistant_message_text')), findsOneWidget);

    await _pumpMessage(tester, toolOnly, showToolMessages: false);
    // A turn that carried only a command keeps its answer and loses the card.
    expect(find.byType(ProcessSection), findsNothing);
    expect(find.byKey(const Key('assistant_message_text')), findsOneWidget);

    final mixed = ChatMessage(role: ChatRole.assistant, text: 'Готово.');
    mixed.process.appendReasoning('Сначала запущу проверки.');
    mixed.applyToolActivity(_activity(id: 'call-2', result: '42 tests passed'));
    await _pumpMessage(tester, mixed, showToolMessages: false);
    // Reasoning stays in the block; only the command row is gone.
    expect(find.byType(ProcessSection), findsOneWidget);
    expect(find.byKey(const Key('reasoning_title')), findsOneWidget);
    expect(find.byKey(const Key('process_section_title')), findsNothing);
    expect(
      tester
          .widget<ProcessSection>(find.byType(ProcessSection))
          .timeline
          .hasActivities,
      isFalse,
    );
    expect(find.byKey(const Key('assistant_message_text')), findsOneWidget);
  });

  testWidgets('tool start and complete fold into one card', (tester) async {
    final gateway = FakeGateway(holdExecute: true);
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();

    final turn = controller.sendMessage('Запусти тесты');
    await tester.pump();
    await tester.pump();
    final executionId = gateway.executeParams.single['execution_id'] as String;
    final assistant = controller.activeSession.messages.last;

    gateway.emitEvent(
      _toolEvent(executionId, 'runtime-1', <String, dynamic>{
        'phase': 'start',
        'tool_call_id': 'call-1',
        'name': 'prism_terminal',
        'arguments': <String, dynamic>{'command': 'swift test'},
        'status': 'running',
        'started_at': 1700000000.0,
      }),
    );
    await tester.pump();

    expect(assistant.toolActivities, hasLength(1));
    expect(assistant.toolActivities.single.status, ToolActivityStatus.running);
    expect(assistant.toolActivities.single.command, 'swift test');
    expect(assistant.toolActivities.single.visibleResult, isNull);

    gateway.emitEvent(
      _toolEvent(executionId, 'runtime-1', <String, dynamic>{
        'phase': 'complete',
        'tool_call_id': 'call-1',
        'name': 'prism_terminal',
        'arguments': <String, dynamic>{'command': 'swift test'},
        'result': '42 tests passed',
        'status': 'success',
        'duration_ms': 1250,
        'started_at': 1700000000.0,
        'finished_at': 1700000001.25,
      }),
    );
    await tester.pump();

    expect(
      assistant.toolActivities,
      hasLength(1),
      reason: 'the completion updates the start event, never appends a second',
    );
    final activity = assistant.toolActivities.single;
    expect(activity.status, ToolActivityStatus.success);
    expect(activity.result, '42 tests passed');
    expect(activity.duration, const Duration(milliseconds: 1250));
    expect(assistant.isError, isFalse);

    gateway.releaseExecute(answer: 'Готово.');
    await turn;
    await tester.pump();
  });

  testWidgets('tool error is a card state, not a red message', (tester) async {
    final gateway = FakeGateway(holdExecute: true);
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();

    final turn = controller.sendMessage('Запусти сборку');
    await tester.pump();
    await tester.pump();
    final executionId = gateway.executeParams.single['execution_id'] as String;

    gateway.emitEvent(
      _toolEvent(executionId, 'runtime-1', <String, dynamic>{
        'phase': 'start',
        'tool_call_id': 'call-fail',
        'name': 'prism_terminal',
        'arguments': <String, dynamic>{'command': 'make build'},
      }),
    );
    gateway.emitEvent(
      _toolEvent(executionId, 'runtime-1', <String, dynamic>{
        'phase': 'complete',
        'tool_call_id': 'call-fail',
        'name': 'prism_terminal',
        'arguments': <String, dynamic>{'command': 'make build'},
        'result': 'exit status 2',
        'is_error': true,
        'error': 'Command failed: exit status 2',
        'duration_ms': 820,
      }),
    );
    await tester.pump();

    final assistant = controller.activeSession.messages.last;
    final activity = assistant.toolActivities.single;
    expect(activity.status, ToolActivityStatus.error);
    expect(activity.error, 'Command failed: exit status 2');
    expect(
      assistant.isError,
      isFalse,
      reason: 'one failed tool is not a failed turn',
    );

    await _pumpMessage(tester, assistant);
    expect(find.byKey(const Key('assistant_error_text')), findsNothing);

    await tester.tap(find.byKey(const Key('process_section_toggle')));
    await tester.pumpAndSettle();
    await tester.tap(
      find.byKey(const Key('process_event_toggle_command-call-fail')),
    );
    await tester.pumpAndSettle();

    expect(find.text('Ошибка'), findsWidgets);
    expect(find.text('Command failed: exit status 2'), findsOneWidget);
    expect(
      find.byKey(const Key('tool_status_command-call-fail')),
      findsOneWidget,
    );
    expect(find.text('820 мс'), findsOneWidget);

    gateway.releaseExecute(answer: 'Готово.');
    await turn;
    await tester.pump();
  });

  testWidgets('reasoning and calls keep their real chronology', (tester) async {
    final gateway = FakeGateway(holdExecute: true);
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await controller.connect();

    final turn = controller.sendMessage('Проверь два файла');
    await tester.pump();
    await tester.pump();
    final executionId = gateway.executeParams.single['execution_id'] as String;
    final assistant = controller.activeSession.messages.last;

    gateway.emitEvent(_reasoningEvent(executionId, 'runtime-1', 'Первый шаг.'));
    gateway.emitEvent(
      _toolEvent(executionId, 'runtime-1', <String, dynamic>{
        'phase': 'start',
        'tool_call_id': 'call-1',
        'name': 'read_file',
        'arguments': <String, dynamic>{'path': 'README.md'},
      }),
    );
    gateway.emitEvent(
      _toolEvent(executionId, 'runtime-1', <String, dynamic>{
        'phase': 'complete',
        'tool_call_id': 'call-1',
        'name': 'read_file',
        'arguments': <String, dynamic>{'path': 'README.md'},
        'result': 'Prism',
        'duration_ms': 40,
      }),
    );
    gateway.emitEvent(_reasoningEvent(executionId, 'runtime-1', 'Второй шаг.'));
    gateway.emitEvent(
      _toolEvent(executionId, 'runtime-1', <String, dynamic>{
        'phase': 'start',
        'tool_call_id': 'call-2',
        'name': 'skill_view',
        'arguments': <String, dynamic>{'name': 'prism-agent-project'},
      }),
    );
    gateway.emitEvent(
      _toolEvent(executionId, 'runtime-1', <String, dynamic>{
        'phase': 'complete',
        'tool_call_id': 'call-2',
        'name': 'skill_view',
        'arguments': <String, dynamic>{'name': 'prism-agent-project'},
        'result': 'loaded',
        'duration_ms': 12,
      }),
    );
    await tester.pump();

    final timeline = assistant.process;
    expect(
      timeline.events.map((event) => event.kind).toList(),
      <ProcessEventKind>[
        ProcessEventKind.reasoning,
        ProcessEventKind.command,
        ProcessEventKind.reasoning,
        ProcessEventKind.skill,
      ],
    );
    expect(timeline.events.map((event) => event.fragmentIndex).toList(), <int?>[
      1,
      null,
      2,
      null,
    ]);
    expect(timeline.events.map((event) => event.title).toList(), <String>[
      'Фрагмент 1',
      'Чтение файла',
      'Фрагмент 2',
      'prism-agent-project',
    ]);
    expect(timeline.events.last.kind, ProcessEventKind.skill);

    gateway.releaseExecute(answer: 'Готово.');
    await turn;
    await tester.pump();
  });

  testWidgets('one process block expands events independently', (tester) async {
    final message = ChatMessage(
      role: ChatRole.assistant,
      text: 'Итог.',
      reasoning: 'Сначала проверяю вход.',
    );
    message.process.appendReasoning('Сначала проверяю вход.');
    message.applyToolActivity(
      _activity(
        id: 'call-1',
        result: '42 tests passed',
        duration: const Duration(milliseconds: 1250),
      ),
    );
    message.applyToolActivity(
      _activity(
        id: 'call-2',
        name: 'read_file',
        arguments: '{"path": "README.md"}',
        command: null,
        result: 'Prism',
        duration: const Duration(milliseconds: 40),
      ),
    );

    await _pumpMessage(tester, message);

    expect(find.byKey(const Key('process_section')), findsOneWidget);
    expect(find.text(ProcessSection.title), findsOneWidget);
    expect(find.byKey(const Key('tool_card_call-1')), findsNothing);
    expect(
      find.byKey(const Key('process_reasoning_body_reasoning-1')),
      findsNothing,
    );

    await tester.tap(find.byKey(const Key('process_section_toggle')));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('process_event_reasoning-1')), findsOneWidget);
    expect(
      find.byKey(const Key('process_event_command-call-1')),
      findsOneWidget,
    );
    expect(
      find.byKey(const Key('process_event_command-call-2')),
      findsOneWidget,
    );
    expect(find.byKey(const Key('tool_card_call-1')), findsNothing);

    await tester.tap(find.byKey(const Key('process_event_toggle_reasoning-1')));
    await tester.pumpAndSettle();
    expect(find.text('Сначала проверяю вход.'), findsOneWidget);
    expect(find.byKey(const Key('tool_card_call-1')), findsNothing);

    await tester.tap(
      find.byKey(const Key('process_event_toggle_command-call-1')),
    );
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('tool_card_call-1')), findsOneWidget);
    expect(find.text('swift test'), findsOneWidget);
    expect(find.text('42 tests passed'), findsOneWidget);
    expect(find.text('1,3 с'), findsOneWidget);

    await tester.tap(
      find.byKey(const Key('process_event_toggle_command-call-1')),
    );
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('tool_card_call-1')), findsNothing);
  });

  testWidgets('long results scroll inside a bounded card', (tester) async {
    final longResult = List<String>.generate(
      240,
      (index) => 'строка результата $index',
    ).join('\n');
    final activity = ToolActivity(
      id: 'call-long',
      name: 'prism_terminal',
      arguments: '{"command": "cat build.log"}',
      command: 'cat build.log',
      result: longResult,
      status: ToolActivityStatus.success,
      duration: const Duration(seconds: 2),
    );
    final rebuilt = ChatMessage(role: ChatRole.assistant, text: 'Готово.');
    rebuilt.process.appendReasoning('Читаю большой лог.');
    rebuilt.applyToolActivity(activity);

    await _pumpMessage(tester, rebuilt);
    await tester.tap(find.byKey(const Key('process_section_toggle')));
    await tester.pumpAndSettle();
    await tester.tap(
      find.byKey(const Key('process_event_toggle_command-call-long')),
    );
    await tester.pumpAndSettle();

    final scroll = find.byKey(const Key('tool_result_scroll_call-long'));
    expect(scroll, findsOneWidget);
    expect(tester.getSize(scroll).height, lessThanOrEqualTo(130));
    expect(
      tester
          .widget<SelectableText>(
            find.byKey(const Key('tool_result_call-long')),
          )
          .data,
      longResult,
    );
    expect(tester.takeException(), isNull);
  });

  testWidgets('two consecutive calls keep their execution order', (
    tester,
  ) async {
    final message = ChatMessage(role: ChatRole.assistant, text: 'Оба готовы.');
    message.process.appendReasoning('Проверяю оба файла.');
    message.applyToolActivity(
      _activity(id: 'call-1', name: 'read_file', result: 'Первый'),
    );
    message.applyToolActivity(
      _activity(
        id: 'call-2',
        name: 'read_file',
        result: 'Второй',
        status: ToolActivityStatus.error,
        error: 'Файл не найден',
      ),
    );

    await _pumpMessage(tester, message);
    await tester.tap(find.byKey(const Key('process_section_toggle')));
    await tester.pumpAndSettle();
    await tester.tap(
      find.byKey(const Key('process_event_toggle_command-call-1')),
    );
    await tester.pumpAndSettle();
    await tester.tap(
      find.byKey(const Key('process_event_toggle_command-call-2')),
    );
    await tester.pumpAndSettle();

    final first = tester.getTopLeft(find.byKey(const Key('tool_card_call-1')));
    final second = tester.getTopLeft(find.byKey(const Key('tool_card_call-2')));
    expect(first.dy, lessThan(second.dy));
    expect(find.text('Первый'), findsOneWidget);
    expect(find.text('Второй'), findsOneWidget);
    expect(find.text('Файл не найден'), findsOneWidget);
  });

  testWidgets('reasoning without tools keeps the single reasoning card', (
    tester,
  ) async {
    final message = ChatMessage(
      role: ChatRole.assistant,
      text: 'Ответ.',
      reasoning: 'Только рассуждение.',
    );
    await _pumpMessage(tester, message);

    expect(find.byKey(const Key('process_section')), findsOneWidget);
    expect(find.byKey(const Key('reasoning_block')), findsOneWidget);
    expect(find.text('Размышления'), findsOneWidget);
    expect(find.text(ProcessSection.title), findsNothing);
    expect(find.byKey(const Key('tool_card_call-1')), findsNothing);

    await tester.tap(find.byKey(const Key('reasoning_toggle')));
    await tester.pumpAndSettle();
    expect(find.text('Только рассуждение.'), findsOneWidget);
  });

  test('tool duration formatting is readable', () {
    expect(formatToolDuration(const Duration(milliseconds: 820)), '820 мс');
    expect(formatToolDuration(const Duration(milliseconds: 1250)), '1,3 с');
    expect(formatToolDuration(const Duration(seconds: 65)), '1 мин 05 с');
  });

  test('a start without an id folds into its completion by name and args', () {
    final timeline = ChatMessage(role: ChatRole.assistant).process;
    timeline.apply(
      ToolActivity.fromPayload(<String, dynamic>{
        'phase': 'start',
        'tool_call_id': '',
        'name': 'web_search',
        'arguments': <String, dynamic>{'query': 'prism'},
        'status': 'running',
      }),
    );
    timeline.apply(
      ToolActivity.fromPayload(<String, dynamic>{
        'phase': 'complete',
        'tool_call_id': '',
        'name': 'web_search',
        'arguments': <String, dynamic>{'query': 'prism'},
        'result': 'found',
        'duration_ms': 30,
      }),
    );

    expect(timeline.events, hasLength(1));
    expect(timeline.events.single.activity?.status, ToolActivityStatus.success);
    expect(timeline.events.single.activity?.result, 'found');
  });

  test('two identical calls without ids stay two cards', () {
    final timeline = ChatMessage(role: ChatRole.assistant).process;
    ToolActivity payload(String phase, [String? result]) {
      return ToolActivity.fromPayload(<String, dynamic>{
        'phase': phase,
        'tool_call_id': '',
        'name': 'web_search',
        'arguments': <String, dynamic>{'query': 'prism'},
        'result': ?result,
      });
    }

    timeline.apply(payload('start'));
    timeline.apply(payload('complete', 'first'));
    timeline.apply(payload('start'));
    timeline.apply(payload('complete', 'second'));

    expect(timeline.events, hasLength(2));
    expect(
      timeline.events.map((event) => event.activity?.result).toList(),
      <String?>['first', 'second'],
    );
  });
}
