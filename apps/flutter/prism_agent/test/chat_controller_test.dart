import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/attachments.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/core/client_settings.dart';
import 'package:prism_agent/core/gateway_client.dart';

import 'support/fake_gateway.dart';

GatewayEvent _delta(
  String executionId,
  String runtimeId,
  String text, {
  bool done = false,
}) {
  return GatewayEvent(
    type: 'prism.execution.delta',
    sessionId: '',
    payload: <String, dynamic>{
      'execution_id': executionId,
      'runtime_session_id': runtimeId,
      'text': text,
      'done': done,
    },
    params: const <String, dynamic>{},
  );
}

void main() {
  test(
    'sending a message passes the prism.execute contract without a 4000',
    () async {
      final gateway = FakeGateway();
      final controller = ChatController(gateway: gateway, autoConnect: false);
      await controller.connect();

      await controller.sendMessage('Привет');

      final assistant = controller.activeSession.messages.last;
      // FakeGateway applies the same extra="forbid" gate as
      // `tui_gateway/contracts/prism.py`: an unknown key here would have thrown
      // 4000 and painted an error bubble.
      expect(assistant.isError, isFalse, reason: assistant.text);
      expect(assistant.text, isNot(contains('4000')));
      expect(gateway.executeCalls, 1);
      expect(gateway.executeParams.single.containsKey('provider'), isFalse);
      expect(gateway.executeParams.single.containsKey('model'), isFalse);

      controller.dispose();
    },
  );

  test('attachments travel with the turn and survive a retry', () async {
    final gateway = FakeGateway(providerMissingOnce: true);
    final controller = ChatController(gateway: gateway, autoConnect: false);
    await controller.connect();
    final attachment = PrismAttachment.fromFile(
      path: '/tmp/diagram.png',
      filename: 'diagram.png',
      size: 2048,
    );

    await controller.sendMessage('Сравни схему', attachments: [attachment]);

    final user = controller.activeSession.messages.first;
    expect(user.attachments, <PrismAttachment>[attachment]);
    expect(
      (gateway.executeParams.first['attachments'] as List).single,
      <String, dynamic>{
        'path': '/tmp/diagram.png',
        'filename': 'diagram.png',
        'size': 2048,
        'mime_type': 'image/png',
      },
    );

    await controller.retryFailedTurn();

    expect(gateway.executeParams, hasLength(2));
    expect(
      (gateway.executeParams.last['attachments'] as List).single,
      containsPair('filename', 'diagram.png'),
    );
    expect(controller.activeSession.messages.first.attachments, hasLength(1));

    controller.dispose();
  });

  test(
    'a missing prism.execute is an honest build error, not an echo',
    () async {
      final gateway = FakeGateway(prismExecuteMissing: true);
      final controller = ChatController(gateway: gateway, autoConnect: false);

      await controller.sendMessage('Проверка честной ошибки');

      final assistant = controller.activeSession.messages.last;
      expect(assistant.role, ChatRole.assistant);
      expect(assistant.isError, isTrue);
      expect(assistant.text, contains('-32601'));
      expect(assistant.text, contains('не ответ модели'));
      expect(assistant.text, isNot(contains('Проверка честной ошибки')));
      expect(controller.debug.errorCount, greaterThan(0));

      controller.dispose();
    },
  );

  test(
    'a provider_error is shown as a core error without a fake answer',
    () async {
      final gateway = FakeGateway(providerMissing: true);
      final controller = ChatController(gateway: gateway, autoConnect: false);
      await controller.connect();

      await controller.sendMessage('Привет');

      final assistant = controller.activeSession.messages.last;
      expect(assistant.isError, isTrue);
      // Either the gateway's own `error` event detail or the provider_error
      // explanation — both are honest; neither is an answer.
      expect(
        assistant.text,
        anyOf(
          contains('not connected to any AI provider'),
          contains('provider_error'),
        ),
      );
      expect(assistant.text, isNot(contains('Привет')));
      expect(controller.providerWarning, isNull);

      controller.dispose();
    },
  );

  test('an unauthenticated provider is surfaced from config.get', () async {
    final gateway = FakeGateway(providerAuthenticated: false);
    final controller = ChatController(gateway: gateway, autoConnect: false);

    await controller.connect();

    expect(controller.providerWarning, contains('нет ключа провайдера'));
    expect(controller.providerWarning, contains('test'));

    controller.dispose();
  });

  test(
    'config.get fills the real model chip, catalog and reasoning level',
    () async {
      final gateway = FakeGateway(
        model: 'test/model-a',
        modelLabel: 'Model A',
        modelIds: const <String>['model-a', 'model-b'],
        reasoningLevel: 'high',
      );
      final controller = ChatController(gateway: gateway, autoConnect: false);

      await controller.connect();

      expect(controller.modelName, 'test/model-a');
      expect(controller.modelLabel, 'Model A');
      expect(controller.models.map((option) => option.id), <String>[
        'model-a',
        'model-b',
      ]);
      expect(controller.modelCount, 2);
      expect(controller.reasoningLevel, 'high');

      controller.dispose();
    },
  );

  test('an empty catalog stays empty with an explicit zero count', () async {
    final gateway = FakeGateway(model: '', modelLabel: '', modelCount: 0);
    final controller = ChatController(gateway: gateway, autoConnect: false);

    await controller.connect();

    expect(controller.modelName, isNull);
    expect(controller.modelLabel, isNull);
    expect(controller.models, isEmpty);
    expect(controller.modelCount, 0);

    controller.dispose();
  });

  test('streamed deltas append text and done ends the live label', () async {
    final gateway = FakeGateway(
      holdExecute: true,
      modelIds: const <String>['model-a'],
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    await controller.connect();

    final turn = controller.sendMessage('Поток');
    await pumpEventQueue();
    expect(gateway.executeParams, hasLength(1));
    final executionId = gateway.executeParams.single['execution_id'] as String;

    gateway.emitEvent(_delta(executionId, 'runtime-1', 'Первая '));
    await pumpEventQueue();
    final assistant = controller.activeSession.messages.last;
    expect(assistant.text, 'Ответ Первая ');
    expect(assistant.streaming, isTrue);
    expect(controller.isSending, isTrue);

    gateway.emitEvent(_delta(executionId, 'runtime-1', 'часть', done: true));
    await pumpEventQueue();
    expect(assistant.text, 'Ответ Первая часть');
    expect(assistant.streaming, isFalse);

    gateway.releaseExecute(answer: 'Ответ Первая часть');
    await turn;
    expect(controller.isSending, isFalse);
    expect(assistant.text, 'Ответ Первая часть');
    expect(assistant.isError, isFalse);

    controller.dispose();
  });

  test(
    'cancel sends the exact execution to Core and keeps partial text',
    () async {
      final gateway = FakeGateway(
        holdExecute: true,
        modelIds: const <String>['model-a'],
      );
      final controller = ChatController(gateway: gateway, autoConnect: false);
      await controller.connect();

      final turn = controller.sendMessage('Останови меня');
      await pumpEventQueue();
      final executionId =
          gateway.executeParams.single['execution_id'] as String;

      await controller.cancelGeneration();
      await turn;

      expect(gateway.interruptCalls, hasLength(1));
      expect(gateway.interruptCalls.single, <String, dynamic>{
        'session_id': 'runtime-1',
        'expected_prism_execution_id': executionId,
      });
      final assistant = controller.activeSession.messages.last;
      expect(assistant.cancelled, isTrue);
      expect(assistant.isError, isFalse);
      expect(assistant.streaming, isFalse);
      expect(assistant.text, 'Ответ ');
      expect(controller.isSending, isFalse);
      expect(controller.isCancelling, isFalse);

      controller.dispose();
    },
  );

  test('display settings round-trip through the wire payload', () {
    const settings = PrismClientSettings(
      showToolMessages: false,
      showLiveResponse: false,
      autoScrollToLatest: false,
    );
    final params = settings.toSetParams();
    expect(params['show_tool_messages'], isFalse);
    expect(params['show_live_response'], isFalse);
    expect(params['auto_scroll_to_latest'], isFalse);

    final restored = PrismClientSettings.fromJson(params);
    expect(restored.showToolMessages, isFalse);
    expect(restored.showLiveResponse, isFalse);
    expect(restored.autoScrollToLatest, isFalse);
    // An older core that omits the keys keeps the reference's defaults.
    expect(const PrismClientSettings().showToolMessages, isTrue);
    expect(const PrismClientSettings().showLiveResponse, isTrue);
    expect(
      PrismClientSettings.fromJson(const <String, dynamic>{}).showToolMessages,
      isTrue,
    );
  });

  test('display switches load from the profile on connect', () async {
    final gateway = FakeGateway(
      modelIds: const <String>['model-a'],
      profileSettings: const <String, dynamic>{
        'show_tool_messages': false,
        'show_live_response': false,
        'auto_scroll_to_latest': false,
      },
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    await controller.connect();

    expect(controller.clientSettings.showToolMessages, isFalse);
    expect(controller.clientSettings.showLiveResponse, isFalse);
    expect(controller.clientSettings.autoScrollToLatest, isFalse);

    controller.dispose();
  });

  test(
    'live output off withholds deltas and shows the answer in one piece',
    () async {
      final gateway = FakeGateway(
        holdExecute: true,
        modelIds: const <String>['model-a'],
      );
      final controller = ChatController(gateway: gateway, autoConnect: false);
      await controller.connect();
      controller.applyClientSettings(
        const PrismClientSettings(showLiveResponse: false),
      );

      final turn = controller.sendMessage('Без потока');
      await pumpEventQueue();
      final executionId =
          gateway.executeParams.single['execution_id'] as String;
      final assistant = controller.activeSession.messages.last;

      // The fake already streamed «Ответ »: nothing of it is drawn.
      expect(assistant.text, isEmpty);
      expect(assistant.streaming, isTrue);

      gateway.emitEvent(
        GatewayEvent(
          type: 'prism.execution.reasoning',
          sessionId: '',
          payload: <String, dynamic>{
            'execution_id': executionId,
            'runtime_session_id': 'runtime-1',
            'text': 'Проверяю.',
          },
          params: const <String, dynamic>{},
        ),
      );
      await pumpEventQueue();
      expect(assistant.reasoning, isEmpty);
      expect(assistant.process.isEmpty, isTrue);

      gateway.releaseExecute(answer: 'Ответ ядра');
      await turn;

      expect(assistant.text, 'Ответ ядра');
      // Reasoning was withheld with the text and arrives at the same moment.
      expect(assistant.reasoning, 'Проверяю.');
      expect(assistant.process.reasoning, 'Проверяю.');
      expect(assistant.streaming, isFalse);
      expect(assistant.isError, isFalse);
      expect(controller.isSending, isFalse);

      controller.dispose();
    },
  );

  test(
    'cancel works with live output off and keeps the withheld text',
    () async {
      final gateway = FakeGateway(
        holdExecute: true,
        modelIds: const <String>['model-a'],
      );
      final controller = ChatController(gateway: gateway, autoConnect: false);
      await controller.connect();
      controller.applyClientSettings(
        const PrismClientSettings(showLiveResponse: false),
      );

      final turn = controller.sendMessage('Останови без потока');
      await pumpEventQueue();
      final executionId =
          gateway.executeParams.single['execution_id'] as String;
      final assistant = controller.activeSession.messages.last;
      expect(assistant.text, isEmpty);

      await controller.cancelGeneration();
      await turn;

      expect(gateway.interruptCalls, hasLength(1));
      expect(
        gateway.interruptCalls.single['expected_prism_execution_id'],
        executionId,
      );
      expect(assistant.cancelled, isTrue);
      expect(assistant.isError, isFalse);
      // The turn ended, so the withheld partial answer is committed as-is.
      expect(assistant.text, 'Ответ ');
      expect(controller.isSending, isFalse);

      controller.dispose();
    },
  );

  test(
    'an empty cancelled turn is labelled as stopped, not as an error',
    () async {
      final gateway = FakeGateway(
        holdExecute: true,
        cancelCompletesExecution: false,
        emitInitialDelta: false,
        modelIds: const <String>['model-a'],
      );
      final controller = ChatController(gateway: gateway, autoConnect: false);
      await controller.connect();

      final turn = controller.sendMessage('Пустой поток');
      await pumpEventQueue();
      await controller.cancelGeneration();
      gateway.releaseExecute(status: 'cancelled', answer: '');
      await turn;

      final assistant = controller.activeSession.messages.last;
      expect(assistant.cancelled, isTrue);
      expect(assistant.isError, isFalse);
      expect(assistant.text, 'Генерация остановлена.');
      expect(controller.isSending, isFalse);

      controller.dispose();
    },
  );

  test(
    'selecting a model persists it through Core and repaints the chip',
    () async {
      final gateway = FakeGateway(
        model: 'test/model-a',
        modelIds: const <String>['model-a', 'model-b'],
      );
      final controller = ChatController(gateway: gateway, autoConnect: false);
      await controller.connect();

      final picked = controller.models.firstWhere(
        (option) => option.id == 'model-b',
      );
      final ok = await controller.selectModel(picked);

      expect(ok, isTrue);
      expect(gateway.modelSelectCalls, hasLength(1));
      expect(gateway.modelSelectCalls.single['provider'], 'test');
      expect(gateway.modelSelectCalls.single['model'], 'model-b');
      expect(controller.modelName, 'model-b');
      expect(controller.modelLabel, 'model-b');
      expect(controller.modelCount, 2);

      controller.dispose();
    },
  );

  test(
    'selecting a reasoning level sends config.set and updates the chip',
    () async {
      final gateway = FakeGateway(reasoningLevel: 'medium');
      final controller = ChatController(gateway: gateway, autoConnect: false);
      await controller.connect();

      final ok = await controller.selectReasoningLevel('xhigh');

      expect(ok, isTrue);
      expect(gateway.reasoningSetCalls, hasLength(1));
      expect(gateway.reasoningSetCalls.single['key'], 'reasoning');
      expect(gateway.reasoningSetCalls.single['value'], 'xhigh');
      expect(controller.reasoningLevel, 'xhigh');

      controller.dispose();
    },
  );

  test('the execute request carries the selected reasoning level', () async {
    final gateway = FakeGateway(
      modelIds: const <String>['model-a'],
      reasoningLevel: 'high',
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    await controller.connect();

    await controller.sendMessage('Уровень');

    expect(gateway.executeParams.single['reasoning_level'], 'high');

    controller.dispose();
  });

  test(
    'retry replaces the failed bubble without duplicating the user turn',
    () async {
      final gateway = FakeGateway(providerMissingOnce: true);
      final controller = ChatController(gateway: gateway, autoConnect: false);
      await controller.connect();

      await controller.sendMessage('Повтори');
      expect(controller.activeSession.messages, hasLength(2));
      expect(controller.activeSession.messages.last.isError, isTrue);

      await controller.retryFailedTurn();

      final messages = controller.activeSession.messages;
      expect(messages, hasLength(2));
      expect(messages.first.role, ChatRole.user);
      expect(messages.first.text, 'Повтори');
      expect(messages.last.role, ChatRole.assistant);
      expect(messages.last.isError, isFalse);
      expect(messages.last.text, 'Ответ ядра');
      expect(gateway.executeCalls, 2);

      controller.dispose();
    },
  );

  test('accepts the short prism.delta event without a runtime id', () async {
    final gateway = FakeGateway(
      holdExecute: true,
      emitInitialDelta: false,
      modelIds: const <String>['model-a'],
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    await controller.connect();

    final turn = controller.sendMessage('Короткое событие');
    await pumpEventQueue();
    final executionId = gateway.executeParams.single['execution_id'] as String;

    gateway.emitEvent(
      GatewayEvent(
        type: 'prism.delta',
        sessionId: '',
        payload: <String, dynamic>{
          'execution_id': executionId,
          'text': 'Короткий ответ',
          'done': true,
        },
        params: const <String, dynamic>{},
      ),
    );
    await pumpEventQueue();

    final assistant = controller.activeSession.messages.last;
    expect(assistant.text, 'Короткий ответ');
    expect(assistant.streaming, isFalse);

    gateway.releaseExecute(answer: 'Короткий ответ');
    await turn;
    controller.dispose();
  });

  test('refresh reads the provider catalog from Core', () async {
    final gateway = FakeGateway(
      model: 'test/model-a',
      modelIds: const <String>['model-a', 'model-b'],
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    await controller.connect();

    final ok = await controller.refreshModelCatalog();

    expect(ok, isTrue);
    expect(gateway.modelCatalogCalls, hasLength(1));
    expect(gateway.modelCatalogCalls.single['refresh'], isTrue);
    expect(controller.models.map((option) => option.id), <String>[
      'model-a',
      'model-b',
    ]);
    expect(controller.modelCount, 2);
    controller.dispose();
  });

  test(
    'a message search shorter than the contract minimum is not sent',
    () async {
      final gateway = FakeGateway();
      final controller = ChatController(gateway: gateway, autoConnect: false);
      await controller.connect();

      final hits = await controller.searchMessages(' a ');

      expect(hits, isEmpty);
      expect(gateway.searchCalls, isEmpty);
      controller.dispose();
    },
  );
}
