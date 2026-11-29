import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/core/mode_store.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/theme.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

Future<PrismModeStore> _tempStore() async {
  // `createTempSync`: a widget test body runs in a fake-async zone, where a
  // real file future would never complete.
  final dir = Directory.systemTemp.createTempSync('prism-tools-settings-');
  addTearDown(() async {
    if (await dir.exists()) {
      await dir.delete(recursive: true);
    }
  });
  return PrismModeStore(file: File('${dir.path}/client-state.json'));
}

Future<ChatController> _pumpTools(
  WidgetTester tester, {
  FakeGateway? gateway,
  PrismModeStore? modeStore,
}) async {
  // Tall enough to keep the whole permissions block reachable; the toolset
  // list below it still scrolls, exactly like the real window.
  tester.view.physicalSize = const Size(1280, 2200);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final controller = ChatController(
    gateway:
        gateway ??
        FakeGateway(
          model: 'model-a',
          provider: 'anthropic',
          modelIds: const <String>['model-a'],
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
  await tester.tap(find.byKey(const Key('settings_nav_tools')));
  await tester.pumpAndSettle();
  return controller;
}

Future<void> _tap(WidgetTester tester, String key) async {
  final finder = find.byKey(Key(key));
  await tester.ensureVisible(finder);
  await tester.pumpAndSettle();
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

bool _toggleValue(WidgetTester tester, String key) {
  final semantics = tester.widget<Semantics>(
    find
        .descendant(of: find.byKey(Key(key)), matching: find.byType(Semantics))
        .first,
  );
  return semantics.properties.toggled ?? false;
}

bool _toggleEnabled(WidgetTester tester, String key) {
  final semantics = tester.widget<Semantics>(
    find
        .descendant(of: find.byKey(Key(key)), matching: find.byType(Semantics))
        .first,
  );
  return semantics.properties.enabled ?? true;
}

String _text(WidgetTester tester, String key) {
  return tester.widget<Text>(find.byKey(Key(key))).data!;
}

Future<void> _selectCapabilityMode(WidgetTester tester, String label) async {
  final select = find.byKey(const Key('settings_tools_mode_select'));
  await tester.ensureVisible(select);
  await tester.pumpAndSettle();
  await tester.tap(select);
  await tester.pumpAndSettle();
  await tester.tap(find.text(label).last);
  await tester.pumpAndSettle();
}

void main() {
  testWidgets(
    'automatic approval calls Core and unlocks irreversible only with the master',
    (tester) async {
      final gateway = FakeGateway(
        model: 'model-a',
        provider: 'anthropic',
        modelIds: const <String>['model-a'],
      );
      await _pumpTools(tester, gateway: gateway);

      expect(_toggleValue(tester, 'settings_tools_auto_all'), isFalse);
      expect(
        _toggleEnabled(tester, 'settings_tools_auto_irreversible'),
        isFalse,
      );
      // The stronger warning under the second switch is always visible.
      expect(
        _text(tester, 'settings_tools_irreversible_warning'),
        contains('Эти действия нельзя отменить'),
      );

      await _tap(tester, 'settings_tools_auto_all');

      expect(gateway.autoApproveSetCalls, hasLength(1));
      expect(gateway.autoApproveSetCalls.single, <String, dynamic>{
        'enabled': true,
        'irreversible': false,
      });
      expect(_toggleValue(tester, 'settings_tools_auto_all'), isTrue);
      expect(
        _toggleEnabled(tester, 'settings_tools_auto_irreversible'),
        isTrue,
      );
      expect(
        _text(tester, 'settings_tools_auto_warning'),
        contains('Каждое автоодобрение записывается в журнал Prism Core'),
      );

      await _tap(tester, 'settings_tools_auto_irreversible');

      expect(gateway.autoApproveSetCalls, hasLength(2));
      expect(gateway.autoApproveSetCalls.last, <String, dynamic>{
        'enabled': true,
        'irreversible': true,
      });
      final warning = tester.widget<Text>(
        find.byKey(const Key('settings_tools_auto_warning')),
      );
      expect(warning.data, contains('не могут быть отменены'));
      expect(warning.style?.color, PrismColors.danger);
      expect(
        _text(tester, 'settings_tools_auto_notice_title'),
        'Все действия, включая удаление, выполняются без подтверждения',
      );

      // Turning the master switch off clears the stronger permission too, so
      // the next «on» cannot silently restore deletion without a card.
      await _tap(tester, 'settings_tools_auto_all');

      expect(gateway.autoApproveSetCalls, hasLength(3));
      expect(gateway.autoApproveSetCalls.last, <String, dynamic>{
        'enabled': false,
        'irreversible': false,
      });
      expect(_toggleValue(tester, 'settings_tools_auto_all'), isFalse);
      expect(_toggleValue(tester, 'settings_tools_auto_irreversible'), isFalse);
      expect(
        _toggleEnabled(tester, 'settings_tools_auto_irreversible'),
        isFalse,
      );
    },
  );

  testWidgets(
    'an armed irreversible flag does not ride a master switch turned on later',
    (tester) async {
      // Core keeps the second switch in memory even while the master is off
      // (another client or an older build may have left it armed). It must
      // neither look enabled in the UI nor come back with the master switch.
      final gateway = FakeGateway(
        model: 'model-a',
        provider: 'anthropic',
        modelIds: const <String>['model-a'],
        autoApproveEnabled: false,
        autoApproveIrreversible: true,
      );
      await _pumpTools(tester, gateway: gateway);

      expect(_toggleValue(tester, 'settings_tools_auto_all'), isFalse);
      expect(_toggleValue(tester, 'settings_tools_auto_irreversible'), isFalse);

      await _tap(tester, 'settings_tools_auto_all');

      expect(gateway.autoApproveSetCalls, hasLength(1));
      expect(gateway.autoApproveSetCalls.single, <String, dynamic>{
        'enabled': true,
        'irreversible': false,
      });
      expect(_toggleValue(tester, 'settings_tools_auto_irreversible'), isFalse);
    },
  );

  testWidgets('automatic approval is saved and re-sent after a restart', (
    tester,
  ) async {
    final store = await _tempStore();
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
    );
    await _pumpTools(tester, gateway: gateway, modeStore: store);

    await _tap(tester, 'settings_tools_auto_all');
    await _tap(tester, 'settings_tools_auto_irreversible');

    expect(gateway.autoApproveEnabled, isTrue);
    expect(gateway.autoApproveIrreversible, isTrue);

    // A fresh controller with the same client file re-sends both switches,
    // because Core keeps them only in process memory.
    final secondGateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
    );
    final second = ChatController(
      gateway: secondGateway,
      modeStore: store,
      autoConnect: false,
    );
    addTearDown(second.dispose);
    await second.connect();

    expect(secondGateway.autoApproveSetCalls, hasLength(1));
    expect(secondGateway.autoApproveSetCalls.single, <String, dynamic>{
      'enabled': true,
      'irreversible': true,
    });
    expect(second.autoApproveAll, isTrue);
    expect(second.autoApproveIrreversible, isTrue);

    final decoded = store.readStartupPreferencesSync().autoApproveSettings;
    expect(decoded, (enabled: true, irreversible: true));
  });

  test(
    'a saved irreversible flag without the master is dropped on read',
    () async {
      final store = await _tempStore();
      // An older build could persist the pair incoherently; Core ignores the
      // second flag while the master is off, so the client must not re-send it.
      store.writeAutoApproveSettingsSync(enabled: false, irreversible: true);

      final saved = store.readStartupPreferencesSync().autoApproveSettings;

      expect(saved, (enabled: false, irreversible: false));
    },
  );

  testWidgets('capability permissions are stored separately for each mode', (
    tester,
  ) async {
    final store = await _tempStore();
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
    );
    final controller = await _pumpTools(
      tester,
      gateway: gateway,
      modeStore: store,
    );

    expect(
      find.byKey(const Key('settings_tools_capability_universal_file_read')),
      findsOneWidget,
    );
    expect(
      _toggleValue(tester, 'settings_tools_capability_universal_file_read'),
      isTrue,
    );

    await _tap(tester, 'settings_tools_capability_universal_file_read');

    expect(controller.isCapabilityEnabled('universal', 'file_read'), isFalse);
    expect(controller.isCapabilityEnabled('research', 'web_search'), isTrue);
    expect(controller.hasCapabilitySelection('universal'), isTrue);
    expect(controller.hasCapabilitySelection('research'), isFalse);

    await _selectCapabilityMode(tester, 'Исследование');

    // Editing another mode's permissions must not switch the open chat.
    expect(controller.selectedModeId, 'universal');
    expect(
      _toggleValue(tester, 'settings_tools_capability_research_web_search'),
      isTrue,
    );
    expect(
      find.byKey(const Key('settings_tools_capability_universal_file_read')),
      findsNothing,
    );

    // The exclusion survives a restart; the other mode stays at Core defaults.
    final secondGateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
    );
    final second = ChatController(
      gateway: secondGateway,
      modeStore: store,
      autoConnect: false,
    );
    addTearDown(second.dispose);
    await second.connect();

    expect(second.isCapabilityEnabled('universal', 'file_read'), isFalse);
    expect(second.isCapabilityEnabled('research', 'web_search'), isTrue);
    expect(second.capabilitiesForMode('universal'), <String>[
      'file_write',
      'terminal_execute',
    ]);
  });

  testWidgets('reset returns only the selected mode to Core defaults', (
    tester,
  ) async {
    final controller = await _pumpTools(tester);

    await _tap(tester, 'settings_tools_capability_universal_file_read');
    await _selectCapabilityMode(tester, 'Исследование');
    await _tap(tester, 'settings_tools_capability_research_web_search');
    await _selectCapabilityMode(tester, 'Универсальный');

    expect(controller.hasCapabilitySelection('universal'), isTrue);
    expect(controller.hasCapabilitySelection('research'), isTrue);

    await _tap(tester, 'settings_tools_reset');

    expect(controller.hasCapabilitySelection('universal'), isFalse);
    expect(controller.hasCapabilitySelection('research'), isTrue);
    expect(
      _text(tester, 'settings_tools_reset_status'),
      'Разрешения режима «Универсальный» возвращены к исходным.',
    );
    expect(
      _toggleValue(tester, 'settings_tools_capability_universal_file_read'),
      isTrue,
    );
  });

  testWidgets('refresh asks Core for the capability list again', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
    );
    await _pumpTools(tester, gateway: gateway);
    final before = gateway.modeCapabilityCalls.length;

    await _tap(tester, 'settings_tools_capabilities_refresh');

    expect(gateway.modeCapabilityCalls.length, before + 1);
    expect(
      _text(tester, 'settings_tools_capabilities_status'),
      'Список возможностей обновлён: режим «Универсальный».',
    );
    expect(
      find.byKey(const Key('settings_tools_capability_universal_file_read')),
      findsOneWidget,
    );
  });

  testWidgets('an empty capability catalog is shown honestly', (tester) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      modeRows: const <Map<String, dynamic>>[
        <String, dynamic>{
          'mode_id': 'universal',
          'label': 'Универсальный',
          'capabilities': <String>[],
        },
      ],
    );
    await _pumpTools(tester, gateway: gateway);

    expect(
      find.byKey(const Key('settings_tools_capabilities_empty')),
      findsOneWidget,
    );
    expect(
      _text(tester, 'settings_tools_capabilities_empty'),
      'Ядро не сообщило возможности для этого режима.',
    );
    expect(
      find.byKey(const Key('settings_tools_capability_universal_file_read')),
      findsNothing,
    );
    // «Сбросить» still explains there is nothing to reset, but stays safe.
    expect(find.byKey(const Key('settings_tools_reset')), findsOneWidget);
  });

  testWidgets('a core with no mode catalog says so instead of drawing rows', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      modesEmpty: true,
    );
    await _pumpTools(tester, gateway: gateway);

    expect(find.byKey(const Key('settings_tools_mode_empty')), findsOneWidget);
    expect(find.byKey(const Key('settings_tools_mode_select')), findsNothing);
    expect(
      find.byKey(const Key('settings_tools_capability_read_only')),
      findsNothing,
    );
  });

  testWidgets('a core without approval RPC explains the missing switches', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      autoApproveMissing: true,
    );
    await _pumpTools(tester, gateway: gateway);

    expect(
      find.byKey(const Key('settings_tools_auto_unsupported')),
      findsOneWidget,
    );
    expect(find.byKey(const Key('settings_tools_auto_all')), findsNothing);
    expect(
      find.byKey(const Key('settings_tools_auto_irreversible')),
      findsNothing,
    );
  });

  test('turning approval off from the chat banner is persisted too', () async {
    final store = await _tempStore();
    final gateway = FakeGateway(model: 'model-a', provider: 'anthropic');
    final controller = ChatController(
      gateway: gateway,
      modeStore: store,
      autoConnect: false,
    );
    addTearDown(controller.dispose);
    await controller.connect();
    expect(
      await controller.setAutoApprove(enabled: true, irreversible: true),
      isNull,
    );

    expect(await controller.disableAutoApprove(), isTrue);

    final secondGateway = FakeGateway(model: 'model-a', provider: 'anthropic');
    final second = ChatController(
      gateway: secondGateway,
      modeStore: store,
      autoConnect: false,
    );
    addTearDown(second.dispose);
    await second.connect();

    // The saved «off» is not re-sent (Core already starts off) and the old
    // «on» must not come back after a restart.
    expect(secondGateway.autoApproveSetCalls, isEmpty);
    expect(second.autoApproveAll, isFalse);
  });

  group('capability selection applied to a turn', () {
    test('nothing is sent until a switch is turned off', () async {
      final gateway = FakeGateway(model: 'model-a', provider: 'anthropic');
      final controller = ChatController(gateway: gateway, autoConnect: false);
      addTearDown(controller.dispose);
      await controller.connect();

      expect(controller.capabilitiesForMode('universal'), isEmpty);

      await controller.sendMessage('Привет');

      expect(gateway.executeParams.single['capabilities'], <String>[]);
    });

    test('Core receives the saved selection', () async {
      final gateway = FakeGateway(model: 'model-a', provider: 'anthropic');
      final controller = ChatController(gateway: gateway, autoConnect: false);
      addTearDown(controller.dispose);
      await controller.connect();

      final error = await controller.setCapabilityEnabled(
        'universal',
        'file_read',
        false,
      );
      expect(error, isNull);

      await controller.sendMessage('Привет');

      expect(gateway.executeParams.single['capabilities'], <String>[
        'file_write',
        'terminal_execute',
      ]);
    });

    test(
      'opt-in capabilities start off and are sent only after enabling',
      () async {
        final gateway = FakeGateway(
          model: 'model-a',
          provider: 'anthropic',
          modeRows: const <Map<String, dynamic>>[
            <String, dynamic>{
              'mode_id': 'automation',
              'label': 'Автоматизация',
              'capabilities': <String>[
                'terminal_execute',
                'delegate',
                'mcp_external',
                'network_write',
                'publish',
                'schedule',
              ],
            },
          ],
        );
        final controller = ChatController(gateway: gateway, autoConnect: false);
        addTearDown(controller.dispose);
        await controller.connect();

        // Core leaves external capabilities out of the default set, so the
        // toggle starts off and no explicit list is sent.
        expect(
          controller.isCapabilityEnabled('automation', 'mcp_external'),
          isFalse,
        );
        expect(
          controller.isCapabilityEnabled('automation', 'terminal_execute'),
          isTrue,
        );
        expect(controller.capabilitiesForMode('automation'), isEmpty);

        expect(
          await controller.setCapabilityEnabled(
            'automation',
            'mcp_external',
            true,
          ),
          isNull,
        );
        expect(controller.capabilitiesForMode('automation'), <String>[
          'terminal_execute',
          'delegate',
          'mcp_external',
        ]);

        // Turning it back off restores Core's default posture exactly; the
        // block forgets the selection instead of keeping a redundant list.
        await controller.setCapabilityEnabled(
          'automation',
          'mcp_external',
          false,
        );
        expect(controller.hasCapabilitySelection('automation'), isFalse);
        expect(controller.capabilitiesForMode('automation'), isEmpty);
      },
    );

    test('the last live capability cannot be turned off', () async {
      final gateway = FakeGateway(
        model: 'model-a',
        provider: 'anthropic',
        modeRows: const <Map<String, dynamic>>[
          <String, dynamic>{
            'mode_id': 'universal',
            'label': 'Универсальный',
            'capabilities': <String>['file_read'],
          },
        ],
      );
      final controller = ChatController(gateway: gateway, autoConnect: false);
      addTearDown(controller.dispose);
      await controller.connect();

      final error = await controller.setCapabilityEnabled(
        'universal',
        'file_read',
        false,
      );

      expect(error, contains('последнюю возможность'));
      expect(controller.isCapabilityEnabled('universal', 'file_read'), isTrue);
      expect(controller.capabilitiesForMode('universal'), isEmpty);
    });
  });
}
