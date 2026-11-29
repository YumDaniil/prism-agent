import 'dart:async';

import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/theme.dart';
import 'package:prism_agent/ui/widgets/settings_window.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

/// Stabilization 0.1.10.52: every settings section is exercised against the
/// three failure shapes the core can produce — an honest empty answer, a
/// network error and a slow answer — without leaving the settings window.
///
/// The tables name what each section must show. A new section without an entry
/// fails the "every section is covered" guard instead of being silently
/// skipped.
const Map<String, List<String>> _sectionMethods = <String, List<String>>{
  'general': <String>['prism.settings.get', 'prism.model.catalog'],
  'sessions': <String>['session.list', 'prism.settings.get'],
  'messages': <String>['prism.settings.get', 'prism.model.catalog'],
  'mail': <String>['prism.mail.get_config'],
  'appearance': <String>['prism.settings.get', 'prism.model.catalog'],
  'modes': <String>[
    'prism.capabilities.list',
    'prism.actions.catalog',
    'prism.mode.default_model.get',
  ],
  'tools': <String>[
    'tools.list',
    'prism.capabilities.list',
    'prism.approvals.get_auto_approve',
  ],
  'skills': <String>['skills.manage'],
  'providers': <String>['prism.settings.get'],
  'models': <String>['prism.settings.get', 'prism.model.catalog'],
  'generation': <String>['prism.settings.get', 'prism.model.catalog'],
  'costs': <String>[
    'prism.usage.get',
    'prism.usage.prices.get',
    'prism.usage.snapshot',
    'prism.settings.get',
  ],
  'diagnostics': <String>[
    'prism.about.get',
    'prism.diagnostics.errors',
    'prism.diagnostics.check',
  ],
  'shortcuts': <String>[],
  'about': <String>['prism.about.get'],
  'core': <String>[
    'prism.about.get',
    'prism.rpc.list',
    'prism.settings.get',
    'prism.usage.snapshot',
  ],
};

/// The honest empty state each section paints when the core answers `{}`.
const Map<String, String> _emptyKeys = <String, String>{
  'general': 'settings_language_menu',
  'sessions': 'settings_sessions_empty',
  'messages': 'settings_show_tool_messages',
  'mail': 'settings_mail_config_missing',
  'appearance': 'settings_theme_mode',
  'modes': 'settings_modes_empty',
  'tools': 'settings_tools_empty',
  'skills': 'settings_skills_empty',
  'providers': 'settings_providers_empty',
  'models': 'settings_catalog_empty',
  'generation': 'settings_generation_reasoning',
  'costs': 'settings_usage_profile_empty',
  'diagnostics': 'settings_diagnostics_errors_empty',
  'shortcuts': 'settings_heading',
  'about': 'settings_about_app_version',
  'core': 'settings_core_version',
};

/// The «Повторить» control each section must offer after a failed read.
const Map<String, String?> _retryKeys = <String, String?>{
  'general': 'settings_load_retry',
  'sessions': 'settings_sessions_retry',
  'messages': 'settings_load_retry',
  'mail': 'settings_mail_retry',
  'appearance': 'settings_load_retry',
  'modes': 'settings_modes_retry',
  'tools': 'settings_tools_retry_error',
  'skills': 'settings_skills_error_retry',
  'providers': 'settings_providers_retry',
  'models': 'settings_load_retry',
  'generation': 'settings_load_retry',
  'costs': 'settings_usage_retry',
  'diagnostics': 'settings_diagnostics_errors_retry',
  // «Сочетания клавиш» reads no core data: there is nothing to retry.
  'shortcuts': null,
  'about': 'settings_about_retry',
  'core': 'settings_core_retry',
};

/// The loading row each section shows while its read is still in flight.
/// `null` means the section has no data read of its own (shortcuts) or paints
/// the loading state inside an existing row (diagnostics version).
const Map<String, String?> _loadingKeys = <String, String?>{
  'general': 'settings_loading',
  'sessions': 'settings_session_count',
  'messages': 'settings_loading',
  'mail': 'settings_mail_loading',
  'appearance': 'settings_loading',
  'modes': 'settings_modes_loading',
  'tools': 'settings_tools_loading',
  'skills': 'settings_skills_loading',
  'providers': 'settings_providers_loading',
  'models': 'settings_loading',
  'generation': 'settings_loading',
  'costs': 'settings_usage_profile_loading',
  'diagnostics': 'settings_diagnostics_core_version',
  'shortcuts': 'settings_heading',
  'about': 'settings_about_loading',
  'core': 'settings_core_loading',
};

const Set<String> _dataMethods = <String>{
  'prism.route.get',
  'prism.settings.get',
  'prism.settings.set',
  'prism.model.catalog',
  'prism.model.select',
  'prism.usage.get',
  'prism.usage.prices.get',
  'prism.usage.prices.set',
  'prism.usage.snapshot',
  'prism.about.get',
  'prism.rpc.list',
  'prism.mail.get_config',
  'prism.mail.set_config',
  'prism.mail.test',
  'prism.capabilities.list',
  'prism.actions.catalog',
  'prism.approvals.get_auto_approve',
  'prism.approvals.set_auto_approve',
  'prism.mode.default_model.get',
  'prism.mode.default_model.set',
  'prism.provider.save_key',
  'prism.provider.check',
  'prism.diagnostics.errors',
  'prism.diagnostics.check',
  'tools.list',
  'tools.configure',
  'skills.manage',
  'session.list',
  'session.resume',
  'session.history',
  'session.create',
  'session.close',
  'session.delete',
  'session.title',
  'prism.session.title',
  'config.get',
  'config.set',
};

Future<ChatController> _pumpApp(
  WidgetTester tester,
  FakeGateway gateway,
) async {
  tester.view.physicalSize = const Size(1280, 900);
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

Future<void> _openSection(WidgetTester tester, String id) async {
  final nav = find.byKey(Key('settings_nav_$id'));
  if (nav.evaluate().isEmpty) {
    // The search box may hide a section; clear it before navigating.
    await tester.enterText(find.byKey(const Key('settings_search')), '');
    await tester.pumpAndSettle();
  }
  await tester.tap(find.byKey(Key('settings_nav_$id')));
  await tester.pumpAndSettle();
}

String _heading(WidgetTester tester) =>
    tester.widget<Text>(find.byKey(const Key('settings_heading'))).data!;

void main() {
  test('every section has empty, error and slow coverage', () {
    final ids = <String>[
      for (final section in PrismSettingsSection.values) section.id,
    ];
    expect(ids.length, 16);
    for (final id in ids) {
      expect(_sectionMethods.containsKey(id), isTrue, reason: 'methods $id');
      expect(_emptyKeys.containsKey(id), isTrue, reason: 'empty $id');
      expect(_retryKeys.containsKey(id), isTrue, reason: 'retry $id');
      expect(_loadingKeys.containsKey(id), isTrue, reason: 'loading $id');
    }
    // The error table is built from the per-section methods; a method the
    // table forgot would make the "network error" test pass for the wrong
    // reason.
    for (final methods in _sectionMethods.values) {
      for (final method in methods) {
        expect(_dataMethods, contains(method), reason: method);
      }
    }
  });

  testWidgets('all sixteen sections survive an honest empty core answer', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      emptyCoreAnswers: true,
    );
    await _pumpApp(tester, gateway);
    // The chat panel floats over the workspace (0.1.11.7): open it,
    // then press the bottom destination.
    await openChatPanel(tester);
    await tester.tap(find.byKey(const Key('sidebar_settings')));
    await tester.pumpAndSettle();

    for (final section in PrismSettingsSection.values) {
      await _openSection(tester, section.id);
      expect(_heading(tester), section.title, reason: section.id);
      expect(find.byKey(const Key('settings_footer')), findsOneWidget);
      expect(
        find.byKey(Key(_emptyKeys[section.id]!)),
        findsOneWidget,
        reason: '${section.id}: expected an honest empty state',
      );
      expect(
        tester.takeException(),
        isNull,
        reason: '${section.id} threw on an empty core answer',
      );
    }
  });

  testWidgets('all sixteen sections offer a retry after a network failure', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      methodErrors: <String, String>{
        for (final method in _dataMethods) method: 'нет связи с ядром',
      },
    );
    await _pumpApp(tester, gateway);
    // The chat panel floats over the workspace (0.1.11.7): open it,
    // then press the bottom destination.
    await openChatPanel(tester);
    await tester.tap(find.byKey(const Key('sidebar_settings')));
    await tester.pumpAndSettle();

    for (final section in PrismSettingsSection.values) {
      await _openSection(tester, section.id);
      expect(_heading(tester), section.title, reason: section.id);
      final key = _retryKeys[section.id];
      if (key != null) {
        expect(
          find.byKey(Key(key)),
          findsOneWidget,
          reason: '${section.id}: missing «Повторить» ($key)',
        );
      }
      expect(
        tester.takeException(),
        isNull,
        reason: '${section.id} threw on a network failure',
      );
    }
  });

  testWidgets('all sixteen sections open while the core is slow', (
    tester,
  ) async {
    final gate = Completer<void>();
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      callGates: <String, Completer<void>>{
        for (final method in _dataMethods) method: gate,
      },
    );
    await _pumpApp(tester, gateway);
    await openChatPanel(tester);
    await tester.tap(find.byKey(const Key('sidebar_settings')));
    await tester.pump();

    for (final section in PrismSettingsSection.values) {
      await tester.tap(find.byKey(Key('settings_nav_${section.id}')));
      await tester.pump();
      expect(
        find.byKey(Key(_loadingKeys[section.id]!)),
        findsOneWidget,
        reason: '${section.id}: expected an honest loading state',
      );
      expect(
        tester.takeException(),
        isNull,
        reason: '${section.id} threw on a slow core answer',
      );
    }

    gate.complete();
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    // The same window is usable after the slow answer lands.
    expect(find.byKey(const Key('settings_heading')), findsOneWidget);
  });

  testWidgets('the shared settings retry recovers when the core answers', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      settingsError: 'ядро не ответило',
    );
    await _pumpApp(tester, gateway);
    // The chat panel floats over the workspace (0.1.11.7): open it,
    // then press the bottom destination.
    await openChatPanel(tester);
    await tester.tap(find.byKey(const Key('sidebar_settings')));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('settings_load_error')), findsOneWidget);
    gateway.settingsError = null;
    await tester.tap(find.byKey(const Key('settings_load_retry')));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('settings_load_error')), findsNothing);
    expect(find.byKey(const Key('settings_language_menu')), findsOneWidget);
    expect(find.byKey(const Key('settings_max_steps')), findsOneWidget);
  });
}
