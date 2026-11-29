import 'dart:async';

import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/theme.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

/// The three verdicts of the reference (`Views.swift:3918–3948`), verbatim.
const String _activeUnverified =
    'Провайдер выбран; реальный запрос к модели не выполнялся.';
const String _keySaved = 'Ключ сохранён; провайдер не выбран.';
const String _noKey = 'Ключ API ещё не сохранён.';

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

Future<void> _openProviders(WidgetTester tester) async {
  // The chat panel floats over the workspace (0.1.11.7): open it,
  // then press the bottom destination.
  await openChatPanel(tester);
  await tester.tap(find.byKey(const Key('sidebar_settings')));
  await tester.pumpAndSettle();
  await tester.tap(find.byKey(const Key('settings_nav_providers')));
  await tester.pumpAndSettle();
}

String _rowStatus(WidgetTester tester, String id) {
  return tester
      .widget<Text>(find.byKey(Key('settings_provider_status_$id')))
      .data!;
}

BoxDecoration _tileDecoration(WidgetTester tester, String id) {
  final tile = tester.widget<AnimatedContainer>(
    find.byKey(Key('settings_provider_tile_$id')),
  );
  return tile.decoration! as BoxDecoration;
}

bool _isAccented(WidgetTester tester, String id) {
  final accent = buildPrismTheme().colorScheme.primary;
  return _tileDecoration(tester, id).color == accent.withValues(alpha: 0.10);
}

Finder _formOf(String id) {
  return find.descendant(
    of: find.byKey(Key('settings_provider_tile_$id')),
    matching: find.byKey(const Key('settings_key_input')),
  );
}

const List<Map<String, dynamic>> _threeProviders = <Map<String, dynamic>>[
  <String, dynamic>{
    'id': 'anthropic',
    'label': 'Anthropic',
    'authenticated': true,
    'key_hint': '•••• 1234',
    'can_save_key': true,
    'can_check': true,
  },
  <String, dynamic>{
    'id': 'openrouter',
    'label': 'OpenRouter',
    'authenticated': true,
    'key_hint': '•••• 5678',
    'can_save_key': true,
  },
  <String, dynamic>{
    'id': 'openai',
    'label': 'OpenAI',
    'authenticated': false,
    'can_save_key': true,
  },
];

FakeGateway _gateway({
  List<Map<String, dynamic>> providerRows = _threeProviders,
  String? settingsError,
  bool providersEmpty = false,
  bool providerAuthenticated = true,
  String providerCheckStatus = 'ok',
}) {
  return FakeGateway(
    model: 'model-a',
    provider: 'anthropic',
    modelIds: const <String>['model-a', 'model-b'],
    providerRows: providerRows,
    providersEmpty: providersEmpty,
    providerAuthenticated: providerAuthenticated,
    settingsError: settingsError,
    providerCheckStatus: providerCheckStatus,
  );
}

void main() {
  testWidgets('provider rows show the three core verdicts with key masks', (
    tester,
  ) async {
    await _pumpApp(tester, _gateway());
    await _openProviders(tester);

    // The "All Providers" card starts expanded and carries the reference explanation.
    expect(
      tester
          .widget<Text>(find.byKey(const Key('settings_providers_description')))
          .data,
      'Стандартные провайдеры из каталога ядра.',
    );
    expect(find.byKey(const Key('settings_providers_toggle')), findsOneWidget);

    // The "Custom Endpoint" card starts collapsed (no custom providers in test).
    expect(
      find.byKey(const Key('settings_provider_row_openai')),
      findsOneWidget,
    );

    // Key saved + the provider Core actually uses.
    expect(_rowStatus(tester, 'anthropic'), _activeUnverified);
    // Key saved, but not the active route.
    expect(_rowStatus(tester, 'openrouter'), _keySaved);
    // No key at all.
    expect(_rowStatus(tester, 'openai'), _noKey);

    // The mask is the only key material the core returns.
    expect(
      tester
          .widget<Text>(
            find.byKey(const Key('settings_provider_mask_anthropic')),
          )
          .data,
      '•••• 1234',
    );
    expect(
      tester
          .widget<Text>(
            find.byKey(const Key('settings_provider_mask_openrouter')),
          )
          .data,
      '•••• 5678',
    );
    expect(
      find.byKey(const Key('settings_provider_mask_openai')),
      findsNothing,
    );

    // Selection starts on the route provider and is drawn with the accent.
    expect(_isAccented(tester, 'anthropic'), isTrue);
    expect(_isAccented(tester, 'openai'), isFalse);
  });

  testWidgets('clicking a row selects it and moves the key form there', (
    tester,
  ) async {
    await _pumpApp(tester, _gateway());
    await _openProviders(tester);

    expect(_formOf('anthropic'), findsOneWidget);
    expect(_formOf('openai'), findsNothing);

    await tester.tap(find.byKey(const Key('settings_provider_row_openai')));
    await tester.pumpAndSettle();

    // Selected without a key: accent stays honest about the missing credential.
    expect(_isAccented(tester, 'openai'), isTrue);
    expect(_isAccented(tester, 'anthropic'), isFalse);
    expect(_rowStatus(tester, 'openai'), _noKey);
    expect(_formOf('openai'), findsOneWidget);
    expect(_formOf('anthropic'), findsNothing);
    expect(
      tester.widget<Text>(find.byKey(const Key('settings_key_status'))).data,
      'нет',
    );

    // A second click folds that provider's form but keeps the selection.
    await tester.tap(find.byKey(const Key('settings_provider_row_openai')));
    await tester.pumpAndSettle();
    expect(_formOf('openai'), findsNothing);
    expect(_isAccented(tester, 'openai'), isTrue);

    // A saved key moves the form to that provider with its mask.
    await tester.tap(find.byKey(const Key('settings_provider_row_openrouter')));
    await tester.pumpAndSettle();
    expect(_formOf('openrouter'), findsOneWidget);
    expect(
      tester.widget<Text>(find.byKey(const Key('settings_key_status'))).data,
      'есть · •••• 5678',
    );
  });

  testWidgets('the provider list collapses and expands again', (tester) async {
    await _pumpApp(tester, _gateway());
    await _openProviders(tester);

    expect(
      find.byKey(const Key('settings_provider_row_openai')),
      findsOneWidget,
    );
    expect(find.byKey(const Key('settings_key_input')), findsOneWidget);

    await tester.tap(find.byKey(const Key('settings_providers_toggle')));
    await tester.pumpAndSettle();

    // Collapsed: rows and the form are gone, the explanation stays.
    expect(find.byKey(const Key('settings_provider_row_openai')), findsNothing);
    expect(find.byKey(const Key('settings_key_input')), findsNothing);
    expect(
      find.byKey(const Key('settings_providers_description')),
      findsOneWidget,
    );

    await tester.tap(find.byKey(const Key('settings_providers_toggle')));
    await tester.pumpAndSettle();
    expect(
      find.byKey(const Key('settings_provider_row_openai')),
      findsOneWidget,
    );
    expect(_formOf('anthropic'), findsOneWidget);
  });

  testWidgets('saving and checking a key report only what the core answered', (
    tester,
  ) async {
    final gateway = _gateway(
      providerAuthenticated: false,
      providerRows: const <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'anthropic',
          'label': 'Anthropic',
          'authenticated': false,
          'can_save_key': true,
          'can_check': true,
        },
      ],
    );
    await _pumpApp(tester, gateway);
    await _openProviders(tester);

    expect(_rowStatus(tester, 'anthropic'), _noKey);
    expect(find.byKey(const Key('settings_check_key')), findsOneWidget);

    await tester.enterText(
      find.byKey(const Key('settings_key_input')),
      '[REDACTED]',
    );
    await tester.pump();
    await tester.tap(find.byKey(const Key('settings_save_key')));
    await tester.pumpAndSettle();

    expect(gateway.saveKeyCalls.single['provider'], 'anthropic');
    expect(gateway.saveKeyCalls.single['api_key'], '[REDACTED]');
    // After a save the provider is the active route, and the row says so.
    expect(_rowStatus(tester, 'anthropic'), _activeUnverified);
    final mask = tester
        .widget<Text>(find.byKey(const Key('settings_provider_mask_anthropic')))
        .data!;
    expect(mask, startsWith('••••'));
    expect(find.text('[REDACTED]'), findsNothing);

    await tester.tap(find.byKey(const Key('settings_check_key')));
    await tester.pumpAndSettle();

    expect(gateway.checkKeyCalls.single['provider'], 'anthropic');
    expect(find.text('Ключ работает'), findsOneWidget);
  });

  testWidgets('a rejected key is reported as rejected, not as working', (
    tester,
  ) async {
    final gateway = _gateway(providerCheckStatus: 'unauthorized');
    await _pumpApp(tester, gateway);
    await _openProviders(tester);

    await tester.tap(find.byKey(const Key('settings_check_key')));
    await tester.pumpAndSettle();

    expect(gateway.checkKeyCalls.single['provider'], 'anthropic');
    expect(find.text('Ключ отклонён провайдером'), findsOneWidget);
    expect(find.text('Ключ работает'), findsNothing);
  });

  testWidgets('an empty provider list names the state instead of a blank box', (
    tester,
  ) async {
    await _pumpApp(tester, _gateway(providersEmpty: true));
    await _openProviders(tester);

    expect(
      find.byKey(const Key('settings_providers_not_configured')),
      findsOneWidget,
    );
    expect(
      find.byKey(const Key('settings_provider_row_anthropic')),
      findsNothing,
    );
    expect(find.byKey(const Key('settings_key_input')), findsNothing);
  });

  testWidgets('a pristine profile says no provider is configured and offers '
      'adding a key', (tester) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      providersEmpty: true,
    );
    await _pumpApp(tester, gateway);
    await _openProviders(tester);

    // Explicit state, not an empty list and not «не найдено».
    expect(
      find.byKey(const Key('settings_providers_not_configured')),
      findsOneWidget,
    );
    expect(find.text('Провайдер не настроен'), findsOneWidget);
    expect(
      find.byKey(const Key('settings_providers_not_configured_desc')),
      findsOneWidget,
    );
    final availability = tester.widget<Text>(
      find.byKey(const Key('settings_providers_available')),
    );
    expect(availability.data, 'Доступные провайдеры: Test.');
    final button = find.byKey(const Key('settings_providers_add_key'));
    expect(button, findsOneWidget);
    expect(find.text('Добавить ключ'), findsOneWidget);
    expect(find.byKey(const Key('settings_key_input')), findsNothing);

    await tester.ensureVisible(button);
    await tester.pumpAndSettle();
    await tester.tap(button);
    await tester.pumpAndSettle();

    // The action opens the key form of the first catalog provider in place.
    expect(find.byKey(const Key('settings_key_input')), findsOneWidget);
    expect(
      find.byKey(const Key('settings_provider_row_anthropic')),
      findsOneWidget,
    );
  });

  testWidgets('the not-configured card survives a core without a catalog', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: '',
      provider: '',
      providerAuthenticated: false,
      providersEmpty: true,
      providerRows: const <Map<String, dynamic>>[],
      modelIds: const <String>[],
    );
    await _pumpApp(tester, gateway);
    await _openProviders(tester);

    expect(
      find.byKey(const Key('settings_providers_not_configured')),
      findsOneWidget,
    );
    final button = find.byKey(const Key('settings_providers_add_key'));
    await tester.ensureVisible(button);
    await tester.pumpAndSettle();
    await tester.tap(button);
    await tester.pumpAndSettle();
    // Nothing to write to: the card says so instead of a dead button.
    expect(
      find.byKey(const Key('settings_providers_add_key_unavailable')),
      findsOneWidget,
    );
    expect(find.byKey(const Key('settings_key_input')), findsNothing);
  });

  testWidgets('a failed provider read offers retry and recovers', (
    tester,
  ) async {
    final gateway = _gateway(settingsError: 'ядро не ответило');
    await _pumpApp(tester, gateway);
    await _openProviders(tester);

    expect(find.byKey(const Key('settings_providers_error')), findsOneWidget);
    expect(find.byKey(const Key('settings_providers_retry')), findsOneWidget);
    expect(
      find.byKey(const Key('settings_provider_row_anthropic')),
      findsNothing,
    );

    gateway.settingsError = null;
    await tester.tap(find.byKey(const Key('settings_providers_retry')));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('settings_providers_error')), findsNothing);
    expect(
      find.byKey(const Key('settings_provider_row_anthropic')),
      findsOneWidget,
    );
    expect(_rowStatus(tester, 'anthropic'), _activeUnverified);
  });

  testWidgets('the list shows a loading row while the core answers', (
    tester,
  ) async {
    final gate = Completer<void>();
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      providerRows: _threeProviders,
      settingsGate: gate,
    );
    await _pumpApp(tester, gateway);
    await openChatPanel(tester);
    await tester.tap(find.byKey(const Key('sidebar_settings')));
    await tester.pump();
    await tester.tap(find.byKey(const Key('settings_nav_providers')));
    await tester.pump();

    expect(find.byKey(const Key('settings_providers_loading')), findsOneWidget);
    expect(
      find.byKey(const Key('settings_provider_row_anthropic')),
      findsNothing,
    );

    gate.complete();
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('settings_providers_loading')), findsNothing);
    expect(
      find.byKey(const Key('settings_provider_row_anthropic')),
      findsOneWidget,
    );
  });
}
