import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/core/gateway_client.dart';
import 'package:prism_agent/core/mode_catalog.dart';

import 'support/fake_gateway.dart';

/// The reference for every assertion here is the core, not a preset list:
/// `prism.capabilities.list` supplies modes, `prism.actions.catalog` supplies
/// the actions of one mode (`tui_gateway/methods_prism.py:427,562`).
void main() {
  test(
    'modes are read from prism.capabilities.list with the core labels',
    () async {
      final gateway = FakeGateway();
      final controller = ChatController(gateway: gateway, autoConnect: false);
      await controller.connect();

      expect(controller.modes.map((mode) => mode.id), <String>[
        'universal',
        'coder',
        'research',
        'automation',
        'documents',
      ]);
      expect(controller.modes.first.label, 'Универсальный');
      expect(controller.selectedModeId, 'universal');
      expect(controller.selectedModeLabel, 'Универсальный');
      expect(gateway.modeCapabilityCalls, hasLength(1));
      expect(controller.modesError, isNull);
      expect(controller.modesLoaded, isTrue);

      controller.dispose();
    },
  );

  test('a core without the mode catalog is reported honestly', () async {
    final gateway = _ModeCatalogMissingGateway();
    final controller = ChatController(gateway: gateway, autoConnect: false);
    await controller.connect();

    expect(controller.modes, isEmpty);
    expect(controller.modesSupported, isFalse);
    expect(controller.modesError, contains('prism.capabilities.list'));
    // The chat still sends a valid mode id: the fallback label names the mode
    // the client actually uses, not a mode the core never reported.
    expect(controller.selectedModeLabel, 'Универсальный');

    await controller.sendMessage('Проверка без каталога');
    expect(gateway.executeParams.single['mode_id'], 'universal');

    controller.dispose();
  });

  test('a mode the core does not list is refused by the client', () async {
    final controller = ChatController(
      gateway: FakeGateway(),
      autoConnect: false,
    );
    await controller.connect();

    controller.selectMode('does-not-exist');

    expect(controller.selectedModeId, 'universal');

    controller.dispose();
  });

  test('a mode pick reaches prism.execute as mode_id', () async {
    final gateway = FakeGateway();
    final controller = ChatController(gateway: gateway, autoConnect: false);
    await controller.connect();

    controller.selectMode('coder');
    expect(controller.selectedModeId, 'coder');
    expect(controller.selectedModeLabel, 'Кодер');

    await controller.sendMessage('Спроектируй изменение');

    expect(gateway.executeParams.single['mode_id'], 'coder');
    expect(gateway.executeParams.single.containsKey('action_id'), isFalse);

    controller.dispose();
  });

  test('switching mode keeps the transcript and the chat untouched', () async {
    final gateway = FakeGateway();
    final controller = ChatController(gateway: gateway, autoConnect: false);
    await controller.connect();
    final session = controller.activeSession;
    session.title = 'Мой чат';
    session.messages.add(
      ChatMessage(role: ChatRole.user, text: 'Старое сообщение'),
    );
    session.messages.add(
      ChatMessage(role: ChatRole.assistant, text: 'Старый ответ'),
    );
    final before = List<ChatMessage>.of(session.messages);

    controller.selectMode('research');

    expect(controller.activeSession.id, session.id);
    expect(controller.activeSession.messages, before);
    expect(controller.activeSession.title, 'Мой чат');
    expect(controller.isSending, isFalse);

    controller.dispose();
  });

  test('mode is per chat and a new chat inherits the current one', () async {
    final controller = ChatController(
      gateway: FakeGateway(),
      autoConnect: false,
    );
    await controller.connect();
    final first = controller.activeSession.id;
    controller.selectMode('coder');
    // Give the first tab content so «Новый чат» opens a second draft instead of
    // reusing the still-empty one.
    controller.activeSession.messages.add(
      ChatMessage(role: ChatRole.user, text: 'Первый чат'),
    );

    controller.newChat();
    expect(controller.selectedModeId, 'coder');
    controller.selectMode('research');

    controller.selectChat(first);
    expect(controller.selectedModeId, 'coder');

    controller.dispose();
  });

  test(
    'the action catalog of the selected mode is loaded from the core',
    () async {
      final gateway = FakeGateway();
      final controller = ChatController(gateway: gateway, autoConnect: false);
      await controller.connect();

      expect(controller.modeActions.map((action) => action.id), <String>[
        'plan',
        'review',
      ]);
      expect(controller.modeActions.first.title, 'План');
      expect(controller.modeActions.first.hint, 'Разложить задачу на шаги');
      expect(controller.modeActions.first.instruction, isNotEmpty);
      expect(controller.modeActionsFailure, isNull);
      expect(
        gateway.modeActionCalls.map((params) => params['mode']),
        contains('universal'),
      );

      controller.dispose();
    },
  );

  test('each mode gets its own catalog and the selection is dropped', () async {
    final gateway = FakeGateway(
      modeActionsByMode: const <String, List<Map<String, dynamic>>>{
        'coder': <Map<String, dynamic>>[
          <String, dynamic>{
            'id': 'test',
            'title': 'Тесты',
            'hint': 'Проверить изменение',
            'instruction': 'Запусти тесты.',
          },
        ],
      },
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    await controller.connect();
    controller.selectAction(controller.modeActions.first);
    expect(controller.selectedActionId, 'plan');

    controller.selectMode('coder');
    await Future<void>.delayed(Duration.zero);

    expect(controller.modeActions.map((action) => action.id), <String>['test']);
    expect(controller.selectedActionId, isNull);
    expect(gateway.modeActionCalls.last['mode'], 'coder');

    controller.dispose();
  });

  test(
    'a picked action reaches prism.execute as action_id and is one-shot',
    () async {
      final gateway = FakeGateway();
      final controller = ChatController(gateway: gateway, autoConnect: false);
      await controller.connect();

      controller.selectAction(controller.modeActions.first);
      expect(controller.selectedActionId, 'plan');

      await controller.sendMessage('Разложи задачу');

      expect(gateway.executeParams.single['action_id'], 'plan');
      expect(gateway.executeParams.single['mode_id'], 'universal');
      expect(controller.selectedActionId, isNull);

      controller.dispose();
    },
  );

  test('retry re-sends the mode and the action of the failed turn', () async {
    final gateway = FakeGateway(providerMissingOnce: true);
    final controller = ChatController(gateway: gateway, autoConnect: false);
    await controller.connect();
    controller.selectMode('coder');
    await controller.loadModeActions();
    controller.selectAction(controller.modeActions.first);

    await controller.sendMessage('Проверь сборку');
    expect(controller.activeSession.messages.last.isError, isTrue);
    expect(gateway.executeParams.last['action_id'], 'plan');

    await controller.retryFailedTurn();

    expect(gateway.executeParams, hasLength(2));
    expect(gateway.executeParams.last['mode_id'], 'coder');
    expect(gateway.executeParams.last['action_id'], 'plan');

    controller.dispose();
  });

  test(
    'an empty catalog is a successful empty answer, not a failure',
    () async {
      final controller = ChatController(
        gateway: FakeGateway(
          modeActionsByMode: const <String, List<Map<String, dynamic>>>{
            'universal': <Map<String, dynamic>>[],
          },
        ),
        autoConnect: false,
      );
      await controller.connect();

      expect(controller.modeActions, isEmpty);
      expect(controller.modeActionsFailure, isNull);
      expect(controller.modeActionsError, isNull);
      expect(controller.selectedActionId, isNull);

      controller.dispose();
    },
  );

  test(
    'an older core without the action catalog explains the refusal',
    () async {
      final controller = ChatController(
        gateway: FakeGateway(modeActionsMissing: true),
        autoConnect: false,
      );
      await controller.connect();

      expect(controller.modeActions, isEmpty);
      expect(
        controller.modeActionsFailure,
        PrismActionCatalogFailure.unsupported,
      );
      expect(controller.modeActionsError, contains('не поддерживает'));

      controller.dispose();
    },
  );

  test('a broken catalog is reported as unavailable, never as empty', () async {
    final controller = ChatController(
      gateway: FakeGateway(modeActionsError: 'gateway exploded'),
      autoConnect: false,
    );
    await controller.connect();

    expect(
      controller.modeActionsFailure,
      PrismActionCatalogFailure.unavailable,
    );
    expect(controller.modeActionsError, contains('Не удалось получить'));

    controller.dispose();
  });

  test(
    'a mode the core stopped listing falls back to the first reported one',
    () async {
      final rows = <Map<String, dynamic>>[
        <String, dynamic>{'mode_id': 'universal', 'label': 'Универсальный'},
        <String, dynamic>{'mode_id': 'coder', 'label': 'Кодер'},
      ];
      final gateway = FakeGateway(modeRows: rows);
      final controller = ChatController(gateway: gateway, autoConnect: false);
      await controller.connect();
      controller.selectMode('coder');
      expect(controller.selectedModeId, 'coder');

      rows.removeWhere((row) => row['mode_id'] == 'coder');
      await controller.loadModes(force: true);

      expect(controller.selectedModeId, 'universal');
      await controller.sendMessage('После смены каталога');
      expect(gateway.executeParams.last['mode_id'], 'universal');

      controller.dispose();
    },
  );

  test('the parser drops rows the client could not send back', () {
    final modes = PrismCoreMode.listFromPayload(<Object?>[
      <String, dynamic>{'mode_id': 'universal', 'label': 'Универсальный'},
      <String, dynamic>{'mode_id': '   '},
      <String, dynamic>{'label': 'Без id'},
      <String, dynamic>{'mode_id': 'universal', 'label': 'Дубль'},
      'not a map',
    ]);
    expect(modes.map((mode) => mode.id), <String>['universal']);

    final actions = PrismModeAction.listFromPayload(<Object?>[
      <String, dynamic>{'id': 'plan', 'title': 'План', 'hint': 'Шаги'},
      <String, dynamic>{'id': '', 'title': 'Пусто'},
      <String, dynamic>{'title': 'Без id'},
    ]);
    expect(actions.single.id, 'plan');
    expect(actions.single.instruction, isEmpty);
  });
}

/// A core build that predates `prism.capabilities.list`.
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
