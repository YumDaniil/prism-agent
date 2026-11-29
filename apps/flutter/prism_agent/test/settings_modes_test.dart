import 'dart:convert';
import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/core/mode_default_models.dart';
import 'package:prism_agent/core/mode_store.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/theme.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

Future<ChatController> _pumpModes(
  WidgetTester tester, {
  FakeGateway? gateway,
  PrismModeStore? modeStore,
  double height = 1400,
  double width = 1280,
}) async {
  tester.view.physicalSize = Size(width, height);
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
    modeStore: modeStore,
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
  await tester.tap(find.byKey(const Key('settings_nav_modes')));
  await tester.pumpAndSettle();
  return controller;
}

Future<void> _tapVisible(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await tester.pumpAndSettle();
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

String _text(WidgetTester tester, String key) {
  final root = find.byKey(Key(key));
  final widget = tester.widget(root);
  if (widget is Text) {
    return widget.data!;
  }
  return tester
      .widget<Text>(find.descendant(of: root, matching: find.byType(Text)))
      .data!;
}

void main() {
  testWidgets('the five modes use the reference names and descriptions', (
    tester,
  ) async {
    await _pumpModes(tester);

    expect(
      tester.widget<Text>(find.byKey(const Key('settings_description'))).data,
      'Пять режимов, поддерживаемых Prism Core. Coder Max — отдельное приложение.',
    );
    for (final row in <(String, String)>[
      ('Universal', 'Общие вопросы и планирование'),
      ('Coder Mini', 'Работа с кодом'),
      ('Research', 'Исследования по источникам'),
      ('Automation', 'Планирование действий'),
      ('Documents', 'Работа с документами'),
    ]) {
      expect(find.text(row.$1), findsOneWidget, reason: row.$1);
      expect(find.text(row.$2), findsOneWidget, reason: row.$2);
    }
    for (final id in <String>[
      'universal',
      'coder',
      'research',
      'automation',
      'documents',
    ]) {
      expect(
        find.byKey(Key('settings_mode_default_model_$id')),
        findsOneWidget,
        reason: id,
      );
      // Capabilities stay visible next to the reference description.
      expect(
        _text(tester, 'settings_mode_capabilities_$id'),
        startsWith('Возможности: '),
        reason: id,
      );
    }
    expect(_text(tester, 'settings_mode_state_universal'), 'Текущая сессия');
    expect(_text(tester, 'settings_mode_state_coder'), 'Выбрать');
    expect(find.text('Coder Max'), findsOneWidget);
    expect(
      find.text('Отдельное приложение; не входит в режимы Prism Core.'),
      findsOneWidget,
    );
    expect(find.text('В разработке'), findsOneWidget);
    expect(find.text('Не задана'), findsNWidgets(5));
  });

  testWidgets(
    'a mode default from another provider stays visible when the model id also exists here',
    (tester) async {
      // The saved default names openrouter/shared-model, while the current
      // route is anthropic with a model of the same id. The dropdown must show
      // the saved pair instead of silently painting «Не задана» while the
      // description above says a default is set.
      final gateway = FakeGateway(
        model: 'shared-model',
        provider: 'anthropic',
        modelIds: const <String>['shared-model'],
        modeDefaultModels: const <String, Map<String, String>>{
          'research': <String, String>{
            'provider': 'openrouter',
            'model': 'shared-model',
          },
        },
      );
      await _pumpModes(tester, gateway: gateway);

      final label = tester
          .widgetList<Text>(
            find.descendant(
              of: find.byKey(const Key('settings_mode_default_model_research')),
              matching: find.byType(Text),
            ),
          )
          .map((text) => text.data ?? '')
          .join(' ');
      expect(label, contains('openrouter'));
      expect(label, contains('нет в списке'));
      // The four modes without a default still say so.
      expect(find.text('Не задана'), findsNWidgets(4));
    },
  );

  testWidgets('selecting a mode changes the current session and its actions', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      modeActionsByMode: const <String, List<Map<String, dynamic>>>{
        'coder': <Map<String, dynamic>>[
          <String, dynamic>{
            'id': 'diff',
            'title': 'Дифф',
            'hint': 'Показать изменение',
          },
        ],
      },
    );
    final controller = await _pumpModes(tester, gateway: gateway);

    await _tapVisible(
      tester,
      find.byKey(const Key('settings_mode_state_coder')),
    );

    expect(controller.selectedModeId, 'coder');
    expect(_text(tester, 'settings_mode_state_coder'), 'Текущая сессия');
    expect(find.text('Действия режима Coder Mini'), findsOneWidget);
    expect(find.text('Дифф'), findsOneWidget);
    expect(gateway.modeActionCalls.last['mode'], 'coder');
  });

  testWidgets('choosing a model stores the mode default in the core', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a', 'model-b'],
      providerRows: const <Map<String, dynamic>>[
        <String, dynamic>{'id': 'anthropic', 'label': 'Anthropic'},
      ],
    );
    final controller = await _pumpModes(tester, gateway: gateway);

    expect(
      find.text(
        'Новые чаты «Research» используют модель из предыдущего выбора.',
      ),
      findsOneWidget,
    );

    await _tapVisible(
      tester,
      find.byKey(const Key('settings_mode_default_model_research')),
    );
    await tester.tap(find.text('model-b').last);
    await tester.pumpAndSettle();

    expect(gateway.modeDefaultModelSetCalls, hasLength(1));
    expect(gateway.modeDefaultModelSetCalls.single, <String, dynamic>{
      'mode_id': 'research',
      'provider': 'anthropic',
      'model': 'model-b',
    });
    expect(
      controller.modeDefaultModelFor('research'),
      const PrismModeDefaultModel(provider: 'anthropic', model: 'model-b'),
    );
    expect(controller.modeDefaultModelsInCore, isTrue);
    expect(
      find.text('Новые чаты «Research» начнутся с Anthropic · model-b.'),
      findsOneWidget,
    );

    // Choosing «Не задана» clears the mode again instead of keeping a dead row.
    await _tapVisible(
      tester,
      find.byKey(const Key('settings_mode_default_model_research')),
    );
    await tester.tap(find.text('Не задана').last);
    await tester.pumpAndSettle();

    expect(controller.modeDefaultModelFor('research'), isNull);
    expect(gateway.modeDefaultModelSetCalls, hasLength(2));
    expect(gateway.modeDefaultModelSetCalls.last, <String, dynamic>{
      'mode_id': 'research',
    });
  });

  testWidgets('an older core says the defaults live in this client', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      modeDefaultModelsMissing: true,
    );
    final controller = await _pumpModes(tester, gateway: gateway);

    expect(controller.modeDefaultModelsInCore, isFalse);
    expect(find.byKey(const Key('settings_modes_storage')), findsOneWidget);
    expect(
      find.textContaining('выбор хранится в этом клиенте'),
      findsOneWidget,
    );
  });

  testWidgets('an empty model catalog keeps the picker honest', (tester) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      // No modelIds: the provider catalog is empty.
    );
    await _pumpModes(tester, gateway: gateway);

    expect(
      find.text(
        'Список моделей текущего провайдера не загружен. '
        'Обновите его в разделе «Модели».',
      ),
      findsNWidgets(5),
    );
    for (final id in <String>[
      'universal',
      'coder',
      'research',
      'automation',
      'documents',
    ]) {
      final dropdown = tester.widget(
        find.descendant(
          of: find.byKey(Key('settings_mode_default_model_$id')),
          matching: find.byWidgetPredicate(
            (widget) => widget is DropdownButton,
          ),
        ),
      );
      expect((dropdown as dynamic).onChanged, isNull, reason: id);
    }
  });

  group('default model applied to a new chat', () {
    test('a new chat in the mode selects the saved model', () async {
      final gateway = FakeGateway(
        model: 'model-a',
        provider: 'anthropic',
        modelIds: const <String>['model-a', 'model-b'],
        modeDefaultModels: const <String, Map<String, String>>{
          'coder': <String, String>{
            'provider': 'anthropic',
            'model': 'model-b',
          },
        },
      );
      final controller = ChatController(gateway: gateway, autoConnect: false);
      addTearDown(controller.dispose);
      await controller.connect();

      controller.selectMode('coder');
      // Content makes «Новый чат» open a second draft rather than reuse one.
      controller.activeSession.messages.add(
        ChatMessage(role: ChatRole.user, text: 'Есть текст'),
      );
      await controller.newChat();

      expect(controller.activeSession.modeId, 'coder');
      expect(gateway.modelSelectCalls.single, <String, dynamic>{
        'provider': 'anthropic',
        'model': 'model-b',
      });
      expect(controller.modelName, 'model-b');
    });

    test('no model call is made when the route already matches', () async {
      final gateway = FakeGateway(
        model: 'model-b',
        provider: 'anthropic',
        modelIds: const <String>['model-a', 'model-b'],
        modeDefaultModels: const <String, Map<String, String>>{
          'universal': <String, String>{
            'provider': 'anthropic',
            'model': 'model-b',
          },
        },
      );
      final controller = ChatController(gateway: gateway, autoConnect: false);
      addTearDown(controller.dispose);
      await controller.connect();

      controller.activeSession.messages.add(
        ChatMessage(role: ChatRole.user, text: 'Есть текст'),
      );
      await controller.newChat();

      expect(gateway.modelSelectCalls, isEmpty);
      expect(controller.modelName, 'model-b');
    });

    test('a core without the RPC keeps the map in the client state', () async {
      final dir = await Directory.systemTemp.createTemp('prism-mode-models-');
      addTearDown(() async {
        if (await dir.exists()) {
          await dir.delete(recursive: true);
        }
      });
      final store = PrismModeStore(file: File('${dir.path}/client-state.json'));
      final gateway = FakeGateway(
        model: 'model-a',
        provider: 'anthropic',
        modelIds: const <String>['model-a', 'model-b'],
        modeDefaultModelsMissing: true,
      );
      final controller = ChatController(
        gateway: gateway,
        modeStore: store,
        autoConnect: false,
      );
      addTearDown(controller.dispose);
      await controller.connect();

      expect(controller.modeDefaultModelsInCore, isFalse);
      final saved = await controller.setModeDefaultModel(
        'research',
        const PrismModeDefaultModel(provider: 'anthropic', model: 'model-b'),
      );
      expect(saved, isTrue);
      expect(gateway.modeDefaultModelSetCalls, isEmpty);

      final decoded = jsonDecode(
        await File('${dir.path}/client-state.json').readAsString(),
      );
      expect(decoded['mode_default_models']['research'], <String, dynamic>{
        'provider': 'anthropic',
        'model': 'model-b',
      });

      // A fresh controller reads the same client map because Core still has no
      // such RPC — no state was lost just because the core is older.
      final secondGateway = FakeGateway(
        model: 'model-a',
        provider: 'anthropic',
        modelIds: const <String>['model-a', 'model-b'],
        modeDefaultModelsMissing: true,
      );
      final second = ChatController(
        gateway: secondGateway,
        modeStore: store,
        autoConnect: false,
      );
      addTearDown(second.dispose);
      await second.connect();
      expect(
        second.modeDefaultModelFor('research'),
        const PrismModeDefaultModel(provider: 'anthropic', model: 'model-b'),
      );

      // The fallback map is applied to a new chat exactly like a core-owned one.
      second.selectMode('research');
      second.activeSession.messages.add(
        ChatMessage(role: ChatRole.user, text: 'Есть текст'),
      );
      await second.newChat();
      expect(secondGateway.modelSelectCalls.single, <String, dynamic>{
        'provider': 'anthropic',
        'model': 'model-b',
      });
      expect(second.modelName, 'model-b');
    });
  });

  group('PrismModeDefaultModels parsing', () {
    test('drops rows without a provider or model', () {
      final models = PrismModeDefaultModels.fromJson(<String, dynamic>{
        'coder': <String, dynamic>{'provider': 'anthropic', 'model': 'model-b'},
        'research': <String, dynamic>{'provider': '', 'model': 'model-a'},
        'automation': <String, dynamic>{'provider': 'anthropic'},
        'documents': 'not-a-map',
      });
      expect(models.byMode.keys, <String>['coder']);
    });

    test('withSelection returns a new map and clear removes one key', () {
      const empty = PrismModeDefaultModels.empty;
      final one = empty.withSelection(
        'coder',
        const PrismModeDefaultModel(provider: 'anthropic', model: 'model-b'),
      );
      expect(empty.isEmpty, isTrue);
      expect(one.forMode('coder')?.model, 'model-b');
      expect(one.withSelection('coder', null).forMode('coder'), isNull);
      expect(one.forMode('coder')?.model, 'model-b');
    });
  });
}
