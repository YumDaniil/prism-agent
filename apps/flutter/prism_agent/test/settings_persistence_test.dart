import 'dart:io';

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/app.dart';
import 'package:prism_agent/core/appearance.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/core/chat_layout.dart';
import 'package:prism_agent/core/mode_store.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

/// Stabilization 0.1.10.52: every preference named in the settings brief is
/// written once and read back by a *second* controller and a *second* core
/// process (a fresh [FakeGateway] seeded with the first one's profile). A
/// preference that only lives in a widget draft fails here.
Directory _tempDir() {
  // `testWidgets` runs in a fake-async zone where a real IO future never
  // completes; the store itself writes synchronously for the same reason.
  final dir = Directory.systemTemp.createTempSync('prism-settings-restart-');
  addTearDown(() {
    if (dir.existsSync()) {
      dir.deleteSync(recursive: true);
    }
  });
  return dir;
}

PrismModeStore _store(Directory dir) =>
    PrismModeStore(file: File('${dir.path}/client-state.json'));

Future<ChatController> _pump(
  WidgetTester tester, {
  required FakeGateway gateway,
  required PrismModeStore store,
}) async {
  tester.view.physicalSize = const Size(1280, 2000);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  // Two `PlatformMenuBar`s must not be mounted at once: a restart disposes
  // the previous app (and its menu) before the next one locks the delegate.
  await tester.pumpWidget(const SizedBox.shrink());
  await tester.pumpAndSettle();
  final controller = ChatController(gateway: gateway, modeStore: store);
  addTearDown(controller.dispose);

  await tester.pumpWidget(
    PrismAgentApp(
      key: ValueKey<ChatController>(controller),
      controller: controller,
      modeStore: store,
    ),
  );
  await tester.pumpAndSettle();
  // The app launches with the floating chat panel shown (0.1.11.8); when the
  // preference hid it, fall back to the ⌘, settings shortcut.
  await openChatPanel(tester);
  final sidebarSettings = find.byKey(const Key('sidebar_settings'));
  // A compact window (this suite turns it on) hides the floating panel, so
  // the button never exists; ⌘, opens Settings either way.
  // A compact window (this suite turns it on) hides the floating panel, and
  // its button stays in the tree under the barrier without being tappable:
  // ⌘, is the door there.
  if (sidebarSettings.hitTestable().evaluate().isEmpty) {
    await tester.sendKeyDownEvent(LogicalKeyboardKey.metaLeft);
    await tester.sendKeyEvent(LogicalKeyboardKey.comma);
    await tester.sendKeyUpEvent(LogicalKeyboardKey.metaLeft);
    await tester.pumpAndSettle();
  } else {
    await tester.ensureVisible(sidebarSettings);
    // Кнопка нижней строки сайдбара при высоком вьюпорте может попадать под
    // оверлей навигатора на первом кадре после рестарта; тап повторяется,
    // пока окно настроек не откроется.
    for (
      var attempt = 0;
      attempt < 10 &&
          find.byKey(const Key('settings_window')).evaluate().isEmpty;
      attempt++
    ) {
      await tester.tap(sidebarSettings, warnIfMissed: false);
      await tester.pumpAndSettle();
    }
  }
  return controller;
}

Future<void> _open(WidgetTester tester, String id) async {
  // A restart returns to the workspace; when the settings window is not up
  // (it closed, or the app restarted), ⌘, reopens it before the section.
  if (find.byKey(const Key('settings_window')).evaluate().isEmpty) {
    await tester.sendKeyDownEvent(LogicalKeyboardKey.metaLeft);
    await tester.sendKeyEvent(LogicalKeyboardKey.comma);
    await tester.sendKeyUpEvent(LogicalKeyboardKey.metaLeft);
    await tester.pumpAndSettle();
  }
  final nav = find.byKey(Key('settings_nav_$id'));
  if (nav.evaluate().isEmpty) {
    // Already on this section; navigation button may be hidden.
    // Pump to ensure the section content is built.
    await tester.pumpAndSettle();
    return;
  }
  await tester.ensureVisible(nav);
  await tester.tap(nav);
  await tester.pumpAndSettle();
}

String _fieldText(WidgetTester tester, String key) {
  final field = tester.widget<TextField>(
    find.descendant(of: find.byKey(Key(key)), matching: find.byType(TextField)),
  );
  return field.controller?.text ?? '';
}

bool _toggle(WidgetTester tester, String key) {
  final semantics = tester.widget<Semantics>(
    find
        .descendant(of: find.byKey(Key(key)), matching: find.byType(Semantics))
        .first,
  );
  return semantics.properties.toggled ?? false;
}

/// A gateway whose profile is exactly the one the first gateway saved.
FakeGateway _restarted(
  FakeGateway previous, {
  List<Map<String, dynamic>>? prices,
}) {
  return FakeGateway(
    model: 'model-a',
    provider: 'anthropic',
    modelIds: const <String>['model-a'],
    profileSettings: Map<String, dynamic>.from(previous.profileSettings),
    usagePrices: prices ?? const <Map<String, dynamic>>[],
    usageReport: const <String, dynamic>{
      'available': true,
      'reason': 'ok',
      'models': <Map<String, dynamic>>[
        <String, dynamic>{
          'provider': 'anthropic',
          'model': 'model-a',
          'requests': 1,
          'input_tokens': 10,
          'output_tokens': 5,
        },
      ],
    },
  );
}

void main() {
  group('Общие: limits and startup switches', () {
    testWidgets('all three limits keep their values across a restart', (
      tester,
    ) async {
      final dir = _tempDir();
      final store = _store(dir);
      // A neighbouring section's value must survive the limit save.
      final gateway = FakeGateway(
        model: 'model-a',
        provider: 'anthropic',
        modelIds: const <String>['model-a'],
        profileSettings: const <String, dynamic>{'message_font_size': 17},
      );
      await _pump(tester, gateway: gateway, store: store);

      await tester.enterText(find.byKey(const Key('settings_max_steps')), '7');
      await tester.enterText(
        find.byKey(const Key('settings_max_tokens')),
        '2048',
      );
      await tester.enterText(
        find.byKey(const Key('settings_notify_threshold')),
        '45',
      );
      await tester.ensureVisible(find.byKey(const Key('settings_save_limits')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('settings_save_limits')));
      await tester.pumpAndSettle();

      expect(gateway.profileSettings['max_tool_steps'], 7);
      expect(gateway.profileSettings['max_response_tokens'], 2048);
      expect(gateway.profileSettings['notify_threshold_seconds'], 45);
      // The save carried the appearance value through untouched.
      expect(gateway.profileSettings['message_font_size'], 17);

      final restarted = _restarted(gateway);
      final second = await _pump(tester, gateway: restarted, store: store);
      expect(second.clientSettings.maxToolSteps, 7);
      expect(second.clientSettings.maxResponseTokens, 2048);
      expect(second.clientSettings.notifyThresholdSeconds, 45);
      expect(_fieldText(tester, 'settings_max_steps'), '7');
      expect(_fieldText(tester, 'settings_max_tokens'), '2048');
      expect(_fieldText(tester, 'settings_notify_threshold'), '45');
    });

    testWidgets('the two startup switches are stored and read back', (
      tester,
    ) async {
      final dir = _tempDir();
      final store = _store(dir);
      final gateway = FakeGateway(
        model: 'model-a',
        provider: 'anthropic',
        modelIds: const <String>['model-a'],
      );
      await _pump(tester, gateway: gateway, store: store);

      await tester.tap(find.byKey(const Key('settings_launch_command_center')));
      await tester.pumpAndSettle();
      await tester.ensureVisible(
        find.byKey(const Key('settings_refresh_catalog_launch')),
      );
      await tester.pumpAndSettle();
      await tester.tap(
        find.byKey(const Key('settings_refresh_catalog_launch')),
      );
      await tester.pumpAndSettle();

      expect(gateway.profileSettings['launch_open_command_center'], isTrue);
      expect(gateway.profileSettings['refresh_catalog_on_launch'], isTrue);

      final restarted = _restarted(gateway);
      final second = await _pump(tester, gateway: restarted, store: store);
      await _open(tester, 'general');
      await tester.ensureVisible(
        find.byKey(const Key('settings_launch_command_center')),
      );
      await tester.ensureVisible(
        find.byKey(const Key('settings_refresh_catalog_launch')),
      );
      expect(second.clientSettings.launchOpenCommandCenter, isTrue);
      expect(second.clientSettings.refreshCatalogOnLaunch, isTrue);
      expect(_toggle(tester, 'settings_launch_command_center'), isTrue);
      expect(_toggle(tester, 'settings_refresh_catalog_launch'), isTrue);
    });
  });

  group('Внешний вид / Сообщения / Сеансы', () {
    testWidgets('theme, accent, scale, layout, lines and text size survive a '
        'restart', (tester) async {
      final dir = _tempDir();
      final store = _store(dir);
      final gateway = FakeGateway(
        model: 'model-a',
        provider: 'anthropic',
        modelIds: const <String>['model-a'],
        // Owned by «Общие»; none of the appearance writes below may reset it.
        profileSettings: const <String, dynamic>{'max_tool_steps': 9},
      );
      final first = await _pump(tester, gateway: gateway, store: store);
      await _open(tester, 'appearance');
      expect(
        find.byKey(const Key('settings_theme_mode')),
        findsOneWidget,
        reason: 'the appearance section did not open',
      );

      await tester.tap(find.byKey(const Key('settings_theme_mode')));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Светлая').last);
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('settings_accent_blue')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('settings_compact_window')));
      await tester.pumpAndSettle();
      await tester.ensureVisible(
        find.byKey(const Key('settings_composer_lines')),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('settings_composer_lines')));
      await tester.pumpAndSettle();
      await tester.tap(find.text('2 стр.').last);
      await tester.pumpAndSettle();
      await tester.tap(
        find.descendant(
          of: find.byKey(const Key('settings_chat_layout')),
          matching: find.text('Чат'),
        ),
      );
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.byKey(const Key('settings_zoom_in')));
      await tester.tap(find.byKey(const Key('settings_zoom_in')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('settings_zoom_in')));
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.byKey(const Key('settings_font_size')));

      final slider = tester.widget<Slider>(
        find.descendant(
          of: find.byKey(const Key('settings_font_size')),
          matching: find.byType(Slider),
        ),
      );
      slider.onChanged!(16);
      await tester.pump();
      await tester.ensureVisible(
        find.byKey(const Key('settings_save_appearance')),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('settings_save_appearance')));
      await tester.pumpAndSettle();

      await _open(tester, 'messages');
      await tester.tap(find.byKey(const Key('settings_show_timestamps')));
      await tester.pump();
      await tester.tap(find.byKey(const Key('settings_save_messages')));
      await tester.pumpAndSettle();

      await _open(tester, 'sessions');
      await tester.tap(find.byKey(const Key('settings_auto_scroll')));
      await tester.pumpAndSettle();

      await _open(tester, 'appearance');
      await tester.pumpAndSettle();
      expect(first.appearanceMode, PrismAppearanceMode.light);
      expect(first.accentHex, '#568DE8');
      expect(first.compactWindow, isTrue);
      expect(first.composerMaximumLines, 2);
      expect(first.chatLayout, PrismChatLayout.chat);
      expect(first.interfaceScale, closeTo(1.2, 1e-9));
      // Saving the card (above) rewrites every appearance field from the
      // drafts, so the switches that need the restarted app are set now:
      // compact mode off again and the core section off. Each row's own
      // rebuild needs a pump before its tap lands.
      // Compact stays on so the restart proves it is remembered. Saving the
      // card rewrites even an untouched switch, so it is clicked back on.
      for (var attempt = 0; !first.compactWindow && attempt < 3; attempt++) {
        await tester.ensureVisible(
          find.byKey(const Key('settings_compact_window')),
        );
        await tester.pumpAndSettle();
        await tester.tap(find.byKey(const Key('settings_compact_window')));
        await tester.pumpAndSettle();
      }
      for (
        var attempt = 0;
        attempt < 3 && first.showPrismCoreSection;
        attempt++
      ) {
        await tester.ensureVisible(
          find.byKey(const Key('settings_show_core_section')),
        );
        await tester.pumpAndSettle();
        await tester.tap(find.byKey(const Key('settings_show_core_section')));
        await tester.pumpAndSettle();
      }
      expect(first.compactWindow, isTrue);
      expect(first.showPrismCoreSection, isFalse);

      final restarted = _restarted(gateway);
      final second = await _pump(tester, gateway: restarted, store: store);

      expect(second.appearanceMode, PrismAppearanceMode.light);
      expect(second.accentHex, '#568DE8');
      expect(second.compactWindow, isTrue);
      expect(second.composerMaximumLines, 2);
      expect(second.chatLayout, PrismChatLayout.chat);
      expect(second.interfaceScale, closeTo(1.2, 1e-9));
      expect(second.showPrismCoreSection, isFalse);
      expect(second.clientSettings.messageFontSize, 16);
      expect(second.clientSettings.showMessageTimestamps, isFalse);
      expect(second.clientSettings.autoScrollToLatest, isFalse);
      // Another section's limit is untouched by all of the above.
      expect(second.clientSettings.maxToolSteps, 9);

      await _open(tester, 'appearance');
      expect(
        tester
            .widget<Text>(find.byKey(const Key('settings_font_size_value')))
            .data,
        '16 pt',
      );
      expect(find.byKey(const Key('settings_nav_core')), findsNothing);

      await _open(tester, 'messages');
      expect(_toggle(tester, 'settings_show_timestamps'), isFalse);

      await _open(tester, 'sessions');
      expect(_toggle(tester, 'settings_auto_scroll'), isFalse);

      await _open(tester, 'general');
      expect(_fieldText(tester, 'settings_max_steps'), '9');
    });
  });

  group('Расход / Почта', () {
    testWidgets('the session limit and prices come back after a restart', (
      tester,
    ) async {
      final dir = _tempDir();
      final store = _store(dir);
      final gateway = FakeGateway(
        model: 'model-a',
        provider: 'anthropic',
        modelIds: const <String>['model-a'],
        usageReport: const <String, dynamic>{
          'available': true,
          'reason': 'ok',
          'models': <Map<String, dynamic>>[
            <String, dynamic>{
              'provider': 'anthropic',
              'model': 'model-a',
              'requests': 1,
              'input_tokens': 10,
              'output_tokens': 5,
            },
          ],
        },
        usagePrices: const <Map<String, dynamic>>[
          <String, dynamic>{
            'provider': 'anthropic',
            'model': 'model-a',
            'input_per_million_usd': 3.5,
            'output_per_million_usd': 7.5,
          },
        ],
      );
      await _pump(tester, gateway: gateway, store: store);
      await _open(tester, 'costs');

      await tester.enterText(
        find.byKey(const Key('settings_usage_limit')),
        '12.5',
      );
      await tester.tap(find.byKey(const Key('settings_usage_limit_apply')));
      await tester.pumpAndSettle();
      expect(gateway.profileSettings['usage_limit_usd'], 12.5);

      final prices = await gateway.call('prism.usage.prices.get');
      final restarted = _restarted(
        gateway,
        prices: <Map<String, dynamic>>[
          for (final row in prices['prices'] as List)
            Map<String, dynamic>.from(row as Map),
        ],
      );
      final second = await _pump(tester, gateway: restarted, store: store);
      await _open(tester, 'costs');

      expect(second.clientSettings.usageLimitUsd, 12.5);
      expect(_fieldText(tester, 'settings_usage_limit'), '12.5');
      // The price editor is seeded from the core again, not from a draft.
      final values = <String>[
        for (final field in tester.widgetList<TextField>(
          find.byType(TextField),
        ))
          field.controller?.text ?? '',
      ];
      expect(values, contains('3.5'));
      expect(values, contains('7.5'));
      expect(
        find.byKey(const Key('settings_usage_prices_empty')),
        findsNothing,
      );
    });

    testWidgets('a saved mail account is shown as configured after a restart', (
      tester,
    ) async {
      final dir = _tempDir();
      final store = _store(dir);
      final gateway = FakeGateway(
        model: 'model-a',
        provider: 'anthropic',
        modelIds: const <String>['model-a'],
      );
      await _pump(tester, gateway: gateway, store: store);
      await _open(tester, 'mail');

      await tester.tap(find.byKey(const Key('settings_mail_edit')));
      await tester.pumpAndSettle();
      await tester.enterText(
        find.byKey(const Key('settings_mail_host_input')),
        'imap.example.com',
      );
      await tester.enterText(
        find.byKey(const Key('settings_mail_username_input')),
        'user@example.com',
      );
      await tester.enterText(
        find.byKey(const Key('settings_mail_password_input')),
        '[REDACTED]',
      );
      await tester.ensureVisible(find.byKey(const Key('settings_mail_save')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('settings_mail_save')));
      await tester.pumpAndSettle();

      final mail = await gateway.call('prism.mail.get_config');
      final restarted = FakeGateway(
        model: 'model-a',
        provider: 'anthropic',
        modelIds: const <String>['model-a'],
        profileSettings: Map<String, dynamic>.from(gateway.profileSettings),
        mailConfig: Map<String, dynamic>.from(mail),
      );
      await _pump(tester, gateway: restarted, store: store);
      await _open(tester, 'mail');

      expect(
        tester.widget<Text>(find.byKey(const Key('settings_mail_status'))).data,
        'Настроено',
      );
      expect(
        tester.widget<Text>(find.byKey(const Key('settings_mail_host'))).data,
        'imap.example.com:993',
      );
      expect(
        tester
            .widget<Text>(find.byKey(const Key('settings_mail_username')))
            .data,
        'user@example.com',
      );
    });
  });
}
