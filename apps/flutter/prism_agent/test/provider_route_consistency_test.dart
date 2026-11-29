import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/core/gateway_client.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/theme.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

/// Stabilization №8, client half.
///
/// The complaint: a saved CommandCode key left the header, «Prism Core» and
/// «Расход» painting the stale `zai` / `z-ai/glm-5.3` pair, and the key looked
/// lost after a models refresh. Every surface must paint the one route Core
/// reports after the save, including while another settings section is open.
class _SwitchingGateway extends FakeGateway {
  _SwitchingGateway()
    : super(
        model: 'z-ai/glm-5.3',
        provider: 'zai',
        modelIds: const <String>['z-ai/glm-5.3', 'glm-5.2'],
        providerAuthenticated: false,
        providerRows: const <Map<String, dynamic>>[
          <String, dynamic>{
            'id': 'zai',
            'label': 'Z.AI / GLM',
            'authenticated': false,
            'can_save_key': true,
          },
          <String, dynamic>{
            'id': 'commandcode',
            'label': 'CommandCode',
            'authenticated': false,
            'can_save_key': true,
          },
        ],
        aboutProvider: 'zai',
        aboutModel: 'z-ai/glm-5.3',
      );

  static const Map<String, String> _labels = <String, String>{
    'zai': 'Z.AI / GLM',
    'commandcode': 'CommandCode',
  };
  static const Map<String, List<String>> _catalogs = <String, List<String>>{
    'zai': <String>['z-ai/glm-5.3', 'glm-5.2'],
    'commandcode': <String>[
      'deepseek/deepseek-v4.1-flash',
      'deepseek/deepseek-v4-pro',
    ],
  };

  String _currentProvider = 'zai';
  String _currentModel = 'z-ai/glm-5.3';
  final Map<String, String> _hints = <String, String>{};

  /// Makes the active-provider catalog read fail, like an unreachable endpoint.
  bool failCatalog = false;

  String get currentProvider => _currentProvider;

  Map<String, dynamic> _row(String provider) {
    return <String, dynamic>{
      'id': provider,
      'label': _labels[provider] ?? provider,
      'authenticated': _hints.containsKey(provider),
      'key_hint': _hints[provider] ?? '',
      'can_save_key': true,
      'can_check': true,
    };
  }

  Map<String, dynamic> _route() {
    final models = _catalogs[_currentProvider] ?? const <String>[];
    return <String, dynamic>{
      'provider': _currentProvider,
      'provider_label': _labels[_currentProvider] ?? _currentProvider,
      'model': _currentModel,
      'model_label': _currentModel,
      'models': <Map<String, String>>[
        for (final id in models) <String, String>{'id': id, 'label': id},
      ],
      'model_count': models.length,
      'authenticated': _hints.containsKey(_currentProvider),
      'authenticated_reported': true,
      'key_hint': _hints[_currentProvider] ?? '',
      'can_save_key': true,
      'can_check': true,
      'source': 'selected',
      'reasoning_level': 'medium',
    };
  }

  List<Map<String, dynamic>> _rows() {
    return <Map<String, dynamic>>[
      for (final provider in _catalogs.keys) _row(provider),
    ];
  }

  @override
  Future<Map<String, dynamic>> call(
    String method, [
    Map<String, dynamic> params = const <String, dynamic>{},
  ]) async {
    switch (method) {
      case 'prism.route.get':
        return _route();
      case 'prism.settings.get':
        final base = await super.call(method, params);
        return <String, dynamic>{
          ...base,
          'current': <String, dynamic>{
            'provider': _currentProvider,
            'model': _currentModel,
            'reasoning_level': 'medium',
          },
          'route': _route(),
          'providers': _rows(),
        };
      case 'prism.about.get':
        // Deliberately stale: the old `about.get` pair must never win.
        final base = await super.call(method, params);
        return <String, dynamic>{
          ...base,
          'provider': 'zai',
          'model': 'z-ai/glm-5.3',
        };
      case 'prism.provider.save_key':
        final base = await super.call(method, params);
        final provider = params['provider']?.toString() ?? '';
        final key = params['api_key']?.toString() ?? '';
        _hints[provider] = key.length < 8
            ? '••••'
            : '•••• ${key.substring(key.length - 4)}';
        _currentProvider = provider;
        _currentModel = (_catalogs[provider] ?? const <String>[]).first;
        return <String, dynamic>{
          ...base,
          'provider': _row(provider),
          'route': _route(),
        };
      case 'prism.model.catalog':
        final requested = params['provider']?.toString().trim() ?? '';
        if (requested.isNotEmpty) {
          final models = _catalogs[requested] ?? const <String>[];
          return <String, dynamic>{
            'provider': requested,
            'provider_label': _labels[requested] ?? requested,
            'model': '',
            'models': models,
            'model_count': models.length,
            'authenticated': _hints.containsKey(requested),
            'key_hint': _hints[requested] ?? '',
            'providers': <Map<String, dynamic>>[
              <String, dynamic>{
                'slug': requested,
                'name': _labels[requested] ?? requested,
                'models': models,
                'authenticated': _hints.containsKey(requested),
                'key_hint': _hints[requested] ?? '',
                'is_current': requested == _currentProvider,
              },
            ],
            'route': _route(),
          };
        }
        final base = await super.call(method, params);
        if (failCatalog) {
          throw GatewayRpcException(
            method: method,
            code: 5033,
            message: 'model catalog is unavailable',
          );
        }
        return <String, dynamic>{
          ...base,
          'provider': _currentProvider,
          'model': _currentModel,
          'providers': <Map<String, dynamic>>[
            for (final provider in _catalogs.keys)
              <String, dynamic>{
                'slug': provider,
                'name': _labels[provider] ?? provider,
                'models': _catalogs[provider]!,
              },
          ],
          'route': _route(),
        };
      default:
        return super.call(method, params);
    }
  }
}

Future<ChatController> _pumpApp(
  WidgetTester tester,
  FakeGateway gateway,
) async {
  tester.view.physicalSize = const Size(1280, 820);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final controller = ChatController(gateway: gateway);
  addTearDown(controller.dispose);
  await tester.pumpWidget(
    MaterialApp(
      debugShowCheckedModeBanner: false,
      theme: buildPrismTheme(),
      home: ChatScreen(controller: controller),
    ),
  );
  await tester.pumpAndSettle();
  return controller;
}

Future<void> _openSettings(WidgetTester tester) async {
  // The chat panel floats over the workspace (0.1.11.7): open it,
  // then press the bottom destination.
  await openChatPanel(tester);
  await tester.tap(find.byKey(const Key('sidebar_settings')));
  await tester.pumpAndSettle();
}

Future<void> _openSection(WidgetTester tester, String id) async {
  await tester.tap(find.byKey(Key('settings_nav_$id')));
  await tester.pumpAndSettle();
}

String _textByKey(WidgetTester tester, String key) {
  final root = find.byKey(Key(key));
  final widget = root.evaluate().single.widget;
  if (widget is Text) {
    return widget.data!;
  }
  return tester
      .widget<Text>(
        find.descendant(of: root, matching: find.byType(Text)).first,
      )
      .data!;
}

Future<void> _saveKeyFor(
  WidgetTester tester,
  String provider,
  String key,
) async {
  await _openSection(tester, 'providers');
  await tester.tap(find.byKey(Key('settings_provider_row_$provider')));
  await tester.pumpAndSettle();
  await tester.enterText(find.byKey(const Key('settings_key_input')), key);
  await tester.pump();
  await tester.tap(find.byKey(const Key('settings_save_key')));
  await tester.pumpAndSettle();
}

void _expectHeaderRoute(WidgetTester tester, String label, String model) {
  expect(
    _textByKey(tester, 'header_model_route'),
    '$label · $model',
    reason: 'the workspace header must paint the route Core just returned',
  );
}

void _expectCoreRoute(WidgetTester tester, String provider, String model) {
  expect(_textByKey(tester, 'settings_core_provider'), provider);
  expect(_textByKey(tester, 'settings_core_model'), model);
}

void main() {
  testWidgets('saving a key repaints header, Prism Core and Расход alike', (
    tester,
  ) async {
    final gateway = _SwitchingGateway();
    addTearDown(gateway.close);
    await _pumpApp(tester, gateway);

    // Before the key: the honest keyless state, not a live route.
    expect(_textByKey(tester, 'key_status'), 'Ключа нет');

    await _openSettings(tester);
    await _saveKeyFor(tester, 'commandcode', 'cc-key-12345678');

    // «Провайдеры»: the saved mask belongs to commandcode.
    expect(
      _textByKey(tester, 'settings_provider_mask_commandcode'),
      '•••• 5678',
    );
    expect(gateway.currentProvider, 'commandcode');

    // The header behind the settings overlay already moved.
    _expectHeaderRoute(tester, 'CommandCode', 'deepseek/deepseek-v4.1-flash');
    expect(_textByKey(tester, 'key_status'), startsWith('Ключ есть'));

    // «Prism Core» reads the same `prism.settings.get` answer, not `about.get`.
    await _openSection(tester, 'core');
    _expectCoreRoute(tester, 'commandcode', 'deepseek/deepseek-v4.1-flash');

    // «Расход» prices the same provider/model pair.
    await _openSection(tester, 'costs');
    expect(find.text('CommandCode'), findsWidgets);
    expect(find.text('deepseek/deepseek-v4.1-flash'), findsWidgets);
    expect(find.text('zai'), findsNothing);
    expect(find.text('z-ai/glm-5.3'), findsNothing);

    // «Инструменты» has no route of its own: opening it must not repaint a
    // different provider behind the person's back.
    await _openSection(tester, 'tools');
    _expectHeaderRoute(tester, 'CommandCode', 'deepseek/deepseek-v4.1-flash');
    expect(find.text('zai'), findsNothing);
  });

  testWidgets(
    'switching to the second provider keeps the first key and repaints',
    (tester) async {
      final gateway = _SwitchingGateway();
      addTearDown(gateway.close);
      await _pumpApp(tester, gateway);
      await _openSettings(tester);

      await _saveKeyFor(tester, 'commandcode', 'cc-key-12345678');
      await _saveKeyFor(tester, 'zai', 'zai-key-abcdefgh');

      _expectHeaderRoute(tester, 'Z.AI / GLM', 'z-ai/glm-5.3');
      expect(_textByKey(tester, 'settings_provider_mask_zai'), '•••• efgh');
      // The first provider is still keyed, only no longer active.
      expect(
        _textByKey(tester, 'settings_provider_mask_commandcode'),
        '•••• 5678',
      );

      await _openSection(tester, 'core');
      _expectCoreRoute(tester, 'zai', 'z-ai/glm-5.3');

      await _openSection(tester, 'costs');
      expect(find.text('Z.AI / GLM'), findsWidgets);
      expect(find.text('CommandCode'), findsNothing);

      // And back again: the route follows the newest saved key.
      await _saveKeyFor(tester, 'commandcode', 'cc-key-12345678');
      _expectHeaderRoute(tester, 'CommandCode', 'deepseek/deepseek-v4.1-flash');
      await _openSection(tester, 'core');
      _expectCoreRoute(tester, 'commandcode', 'deepseek/deepseek-v4.1-flash');
    },
  );

  testWidgets('a catalog failure keeps the saved route and the key', (
    tester,
  ) async {
    final gateway = _SwitchingGateway();
    addTearDown(gateway.close);
    final controller = await _pumpApp(tester, gateway);
    await _openSettings(tester);
    await _saveKeyFor(tester, 'commandcode', 'cc-key-12345678');

    _expectHeaderRoute(tester, 'CommandCode', 'deepseek/deepseek-v4.1-flash');
    final hint = _textByKey(tester, 'settings_provider_mask_commandcode');

    // The models endpoint is unreachable; refreshing must report the failure
    // without clearing the credential or moving the route.
    gateway.failCatalog = true;
    expect(await controller.refreshModelCatalog(), isFalse);
    await tester.pumpAndSettle();

    _expectHeaderRoute(tester, 'CommandCode', 'deepseek/deepseek-v4.1-flash');
    expect(_textByKey(tester, 'key_status'), startsWith('Ключ есть'));
    expect(_textByKey(tester, 'settings_provider_mask_commandcode'), hint);

    await _openSection(tester, 'core');
    _expectCoreRoute(tester, 'commandcode', 'deepseek/deepseek-v4.1-flash');
  });

  testWidgets(
    'a keyless default is shown as «ключ не задан», never as a route',
    (tester) async {
      final gateway = _SwitchingGateway();
      addTearDown(gateway.close);
      await _pumpApp(tester, gateway);
      await _openSettings(tester);

      await _openSection(tester, 'core');
      expect(_textByKey(tester, 'settings_core_provider'), 'ключ не задан');
      expect(_textByKey(tester, 'settings_core_model'), '—');
      expect(find.byKey(const Key('settings_core_no_key')), findsOneWidget);

      // The header agrees: no key, and the status chip is the warning surface.
      expect(_textByKey(tester, 'key_status'), 'Ключа нет');

      await _openSection(tester, 'providers');
      expect(
        _textByKey(tester, 'settings_provider_status_zai'),
        'Ключ API ещё не сохранён.',
      );
    },
  );
}
