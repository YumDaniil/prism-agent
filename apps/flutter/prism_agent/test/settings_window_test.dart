import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/app_info.dart';
import 'package:prism_agent/core/appearance.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/core/gateway_client.dart';
import 'package:prism_agent/core/global_hotkey.dart';
import 'package:prism_agent/core/global_hotkey_controller.dart';
import 'package:prism_agent/core/mode_store.dart';
import 'package:prism_agent/core/tool_activity.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/prism_shortcuts.dart';
import 'package:prism_agent/ui/theme.dart';
import 'package:prism_agent/ui/widgets/command_center.dart';
import 'package:prism_agent/ui/widgets/message_bubble.dart';
import 'package:prism_agent/ui/widgets/process_section.dart';
import 'package:prism_agent/ui/widgets/settings_window.dart';

import 'support/fake_gateway.dart';
import 'support/platform_keys.dart';

Future<ChatController> _pumpApp(
  WidgetTester tester, {
  FakeGateway? gateway,
  PrismModeStore? modeStore,
  PrismHotKeyBridge? hotKeyBridge,
  bool showAppMenu = false,
}) async {
  tester.view.physicalSize = const Size(1280, 820);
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
    hotKeyBridge: hotKeyBridge,
  );
  addTearDown(controller.dispose);
  if (hotKeyBridge != null) {
    // The app registers at startup; the widget helper mirrors that so the
    // block opens on the state a real launch would have.
    await controller.hotKey.start();
  }
  await tester.pumpWidget(
    MaterialApp(
      debugShowCheckedModeBanner: false,
      theme: buildPrismTheme(),
      home: ChatScreen(controller: controller, showAppMenu: showAppMenu),
    ),
  );
  await tester.pumpAndSettle();
  return controller;
}

Future<void> _openSettings(WidgetTester tester) async {
  // The chat panel floats over the workspace (0.1.11.7): open it,
  // then press the bottom destination.
  await openSettingsPanel(tester);
}

Future<void> _openSection(WidgetTester tester, String id) async {
  await tester.tap(find.byKey(Key('settings_nav_$id')));
  await tester.pumpAndSettle();
}

String _heading(WidgetTester tester) {
  return tester.widget<Text>(find.byKey(const Key('settings_heading'))).data!;
}

/// The `Text` painted directly under a row/card key.
String _textByKey(WidgetTester tester, String key) {
  return tester.widget<Text>(find.byKey(Key(key))).data!;
}

/// The first `Text` inside a composite control keyed by [key] (`_UsageValue`).
String _valueByKey(WidgetTester tester, String key) {
  return tester
      .widget<Text>(
        find.descendant(of: find.byKey(Key(key)), matching: find.byType(Text)),
      )
      .data!;
}

/// Reads the `toggled` state a settings switch paints, without turning on the
/// semantics tree for the whole test.
bool _toggleValue(WidgetTester tester, String key) {
  final semantics = tester.widget<Semantics>(
    find
        .descendant(of: find.byKey(Key(key)), matching: find.byType(Semantics))
        .first,
  );
  return semantics.properties.toggled ?? false;
}

/// Text inside a `_SettingsTextField` by the key on the wrapper.
String _mailField(WidgetTester tester, String key) {
  final field = tester.widget<TextField>(
    find.descendant(of: find.byKey(Key(key)), matching: find.byType(TextField)),
  );
  return field.controller?.text ?? '';
}

/// The first menu item with [label] in the live `PlatformMenuBar` model.
PlatformMenuItem? _menuItem(WidgetTester tester, String label) {
  PlatformMenuItem? search(PlatformMenuItem item) {
    if (item.label == label) {
      return item;
    }
    if (item is PlatformMenu) {
      for (final child in item.menus) {
        final match = search(child);
        if (match != null) {
          return match;
        }
      }
    } else if (item is PlatformMenuItemGroup) {
      for (final child in item.members) {
        final match = search(child);
        if (match != null) {
          return match;
        }
      }
    }
    return null;
  }

  final bar = tester.widget<PlatformMenuBar>(find.byType(PlatformMenuBar));
  for (final menu in bar.menus) {
    final match = search(menu);
    if (match != null) {
      return match;
    }
  }
  return null;
}

ScrollPosition _transcriptPosition(WidgetTester tester) {
  final scrollable = tester.state<ScrollableState>(
    find
        .descendant(
          of: find.byKey(const Key('chat_transcript')),
          matching: find.byType(Scrollable),
        )
        .first,
  );
  return scrollable.position;
}

GatewayEvent _textDelta(String executionId, String text) {
  return GatewayEvent(
    type: 'prism.execution.delta',
    sessionId: '',
    payload: <String, dynamic>{
      'execution_id': executionId,
      'runtime_session_id': 'runtime-1',
      'text': text,
    },
    params: const <String, dynamic>{},
  );
}

void main() {
  testWidgets('settings window opens from the sidebar and closes', (
    tester,
  ) async {
    await _pumpApp(tester);
    await _openSettings(tester);

    expect(find.byType(PrismSettingsWindow), findsOneWidget);
    expect(find.byKey(const Key('settings_window')), findsOneWidget);
    // Views.swift:3399–3527: 24 pt inset, 48 pt header, 235 pt rail,
    // 28 pt footer, 13 pt radius.
    expect(
      tester.getSize(find.byKey(const Key('settings_window'))),
      const Size(1232, 772),
    );
    expect(tester.getSize(find.byKey(const Key('settings_header'))).height, 48);
    expect(tester.getSize(find.byKey(const Key('settings_nav'))).width, 235);
    expect(tester.getSize(find.byKey(const Key('settings_footer'))).height, 28);

    for (final section in PrismSettingsSection.values) {
      expect(
        find.byKey(Key('settings_nav_${section.id}')),
        findsOneWidget,
        reason: 'missing section ${section.id}',
      );
    }

    await tester.tap(find.byKey(const Key('settings_close')));
    await tester.pumpAndSettle();
    expect(find.byType(PrismSettingsWindow), findsNothing);
  });

  testWidgets('all fifteen sections open with data or an honest empty state', (
    tester,
  ) async {
    await _pumpApp(tester);
    await _openSettings(tester);

    for (final section in PrismSettingsSection.values) {
      await _openSection(tester, section.id);
      expect(_heading(tester), section.title);
      expect(
        find.byKey(Key('settings_placeholder_${section.id}')),
        findsNothing,
        reason: '${section.id} must not be a deferral placeholder',
      );
      expect(find.text('Переносится в следующей версии'), findsNothing);
      expect(find.byKey(const Key('settings_footer')), findsOneWidget);
    }
  });

  testWidgets('launch behavior opens the command center only when enabled', (
    tester,
  ) async {
    await _pumpApp(
      tester,
      gateway: FakeGateway(
        model: 'model-a',
        provider: 'anthropic',
        modelIds: const <String>['model-a'],
        profileSettings: const <String, dynamic>{
          'launch_open_command_center': true,
        },
      ),
    );

    expect(find.byType(PrismCommandCenter), findsOneWidget);
  });

  testWidgets('startup behavior saves the default mode and session refresh', (
    tester,
  ) async {
    final dir = Directory.systemTemp.createTempSync('prism-general-');
    addTearDown(() {
      if (dir.existsSync()) {
        dir.deleteSync(recursive: true);
      }
    });
    final store = PrismModeStore(file: File('${dir.path}/client-state.json'));
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
    );
    final controller = await _pumpApp(
      tester,
      gateway: gateway,
      modeStore: store,
    );
    await _openSettings(tester);

    expect(controller.refreshSessionsOnLaunch, isTrue);
    await tester.tap(find.byKey(const Key('settings_refresh_sessions_launch')));
    await tester.pumpAndSettle();
    expect(controller.refreshSessionsOnLaunch, isFalse);

    await tester.tap(find.byKey(const Key('settings_default_mode')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Кодер').last);
    await tester.pumpAndSettle();

    expect(controller.defaultModeId, 'coder');
    // The open chat keeps its own mode; a new chat starts with the pick.
    expect(controller.selectedModeId, 'universal');
    controller.newChat();
    expect(controller.activeSession.modeId, 'coder');
  });

  test('startup preferences are written to the client state file', () async {
    final dir = Directory.systemTemp.createTempSync('prism-general-store-');
    addTearDown(() {
      if (dir.existsSync()) {
        dir.deleteSync(recursive: true);
      }
    });
    final store = PrismModeStore(file: File('${dir.path}/client-state.json'));
    final controller = ChatController(
      gateway: FakeGateway(model: 'model-a', provider: 'anthropic'),
      autoConnect: false,
      modeStore: store,
    );
    addTearDown(controller.dispose);

    expect(controller.refreshSessionsOnLaunch, isTrue);
    await controller.setRefreshSessionsOnLaunch(false);
    expect(await store.readRefreshSessionsOnLaunch(), isFalse);

    await controller.setDefaultMode('coder');
    expect(await store.read(), 'coder');
    expect(controller.selectedModeId, 'universal');

    await controller.setDefaultChatReasoning('high');
    expect(await store.readDefaultChatReasoning(), 'high');

    // A fresh controller restores every client-owned value.
    final restored = ChatController(
      gateway: FakeGateway(model: 'model-a', provider: 'anthropic'),
      autoConnect: false,
      modeStore: store,
    );
    addTearDown(restored.dispose);
    expect(restored.refreshSessionsOnLaunch, isFalse);
    expect(restored.defaultChatReasoning, 'high');
    await restored.restoreSavedMode();
    expect(restored.defaultModeId, 'coder');
  });

  testWidgets('saving a provider key never shows the value again', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a', 'model-b'],
      providerAuthenticated: false,
      providerRows: const <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'anthropic',
          'label': 'Anthropic',
          'authenticated': false,
          'can_save_key': true,
        },
      ],
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'providers');

    expect(
      tester.widget<Text>(find.byKey(const Key('settings_key_status'))).data,
      'нет',
    );

    await tester.enterText(
      find.byKey(const Key('settings_key_input')),
      '[REDACTED]',
    );
    await tester.pump();
    await tester.tap(find.byKey(const Key('settings_save_key')));
    await tester.pumpAndSettle();

    expect(gateway.saveKeyCalls, hasLength(1));
    expect(gateway.saveKeyCalls.single['provider'], 'anthropic');
    expect(gateway.saveKeyCalls.single['api_key'], '[REDACTED]');
    final status = tester
        .widget<Text>(find.byKey(const Key('settings_key_status')))
        .data!;
    expect(status, startsWith('есть'));
    expect(status, contains('••••'));
    expect(find.text('[REDACTED]'), findsNothing);
    final field = tester.widget<TextField>(
      find.descendant(
        of: find.byKey(const Key('settings_key_input')),
        matching: find.byType(TextField),
      ),
    );
    expect(field.controller!.text, isEmpty);
  });

  testWidgets('the default model changes only after Apply', (tester) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a', 'model-b'],
      providerRows: const <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'anthropic',
          'label': 'Anthropic',
          'authenticated': true,
          'key_hint': '•••• 1234',
          'can_save_key': true,
        },
      ],
    );
    final controller = await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'general');

    expect(controller.modelName, 'model-a');
    // Nothing was written just by opening the section.
    expect(gateway.modelSelectCalls, isEmpty);

    await tester.tap(find.byKey(const Key('settings_model_menu')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('model-b').last);
    await tester.pumpAndSettle();

    // A draft pick alone must not change the route.
    expect(gateway.modelSelectCalls, isEmpty);
    expect(controller.modelName, 'model-a');

    await tester.ensureVisible(find.byKey(const Key('settings_apply_model')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_apply_model')));
    await tester.pumpAndSettle();

    expect(gateway.modelSelectCalls, hasLength(1));
    expect(gateway.modelSelectCalls.single['provider'], 'anthropic');
    expect(gateway.modelSelectCalls.single['model'], 'model-b');
    expect(
      gateway.reasoningSetCalls.where((call) => call['key'] == 'reasoning'),
      isNotEmpty,
    );
    expect(controller.modelName, 'model-b');
  });

  testWidgets('limits reject out-of-range values before writing', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
    );
    final controller = await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'general');

    await tester.enterText(find.byKey(const Key('settings_max_steps')), '101');
    await tester.enterText(find.byKey(const Key('settings_max_tokens')), '10');
    await tester.enterText(
      find.byKey(const Key('settings_notify_threshold')),
      '2',
    );
    await tester.ensureVisible(find.byKey(const Key('settings_save_limits')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_save_limits')));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('settings_limits_error')), findsOneWidget);
    expect(gateway.settingsSetCalls, isEmpty);

    await tester.enterText(find.byKey(const Key('settings_max_steps')), '8');
    await tester.enterText(
      find.byKey(const Key('settings_max_tokens')),
      '2048',
    );
    await tester.enterText(
      find.byKey(const Key('settings_notify_threshold')),
      '60',
    );
    await tester.ensureVisible(find.byKey(const Key('settings_save_limits')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_save_limits')));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('settings_limits_error')), findsNothing);
    expect(gateway.settingsSetCalls, hasLength(1));
    expect(gateway.settingsSetCalls.single['max_tool_steps'], 8);
    expect(gateway.settingsSetCalls.single['max_response_tokens'], 2048);
    expect(gateway.settingsSetCalls.single['notify_threshold_seconds'], 60);
    expect(controller.clientSettings.maxToolSteps, 8);
    expect(controller.clientSettings.maxResponseTokens, 2048);
    expect(controller.clientSettings.notifyThresholdSeconds, 60);
  });

  testWidgets('appearance offers all themes and a neutral default accent', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
    );
    final controller = await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'appearance');

    // «Как в системе» is the shipped default, not the old dark-only label.
    expect(find.text('Как в системе'), findsOneWidget);
    expect(find.text('В разработке'), findsNothing);
    expect(controller.appearanceMode, PrismAppearanceMode.system);

    // Neutral #D6D6D6 is the default accent; violet is only a preset.
    expect(controller.accentHex, '#D6D6D6');
    final accentField = tester.widget<TextField>(
      find.descendant(
        of: find.byKey(const Key('settings_accent_input')),
        matching: find.byType(TextField),
      ),
    );
    expect(accentField.controller?.text, '#D6D6D6');

    final slider = tester.widget<Slider>(
      find.descendant(
        of: find.byKey(const Key('settings_font_size')),
        matching: find.byType(Slider),
      ),
    );
    slider.onChanged!(16);
    await tester.pump();
    expect(
      tester
          .widget<Text>(find.byKey(const Key('settings_font_size_value')))
          .data,
      '16 pt',
    );

    await tester.ensureVisible(
      find.byKey(const Key('settings_save_appearance')),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_save_appearance')));
    await tester.pumpAndSettle();

    expect(gateway.settingsSetCalls, hasLength(1));
    expect(gateway.settingsSetCalls.single['message_font_size'], 16);
    expect(controller.clientSettings.messageFontSize, 16);
  });

  testWidgets('appearance and messages save only their own keys', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
    );
    final controller = await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'appearance');

    // «Плотность ленты» has one home — «Сообщения». The appearance section
    // must not carry a second switch for `compact_messages`.
    expect(find.byKey(const Key('settings_appearance_compact')), findsNothing);
    expect(find.byKey(const Key('settings_compact_messages')), findsNothing);

    // An unsaved slider move belongs to this section only: saving «Сообщения»
    // must not persist it.
    final slider = tester.widget<Slider>(
      find.descendant(
        of: find.byKey(const Key('settings_font_size')),
        matching: find.byType(Slider),
      ),
    );
    slider.onChanged!(16);
    await tester.pump();

    await _openSection(tester, 'messages');
    expect(find.byKey(const Key('settings_compact_messages')), findsOneWidget);
    expect(
      find.byKey(const Key('settings_show_tool_messages')),
      findsOneWidget,
    );
    await tester.tap(find.byKey(const Key('settings_show_tool_messages')));
    await tester.pump();
    await tester.tap(find.byKey(const Key('settings_save_messages')));
    await tester.pumpAndSettle();

    final saved = gateway.settingsSetCalls.single;
    expect(saved['show_tool_messages'], isFalse);
    expect(saved['message_font_size'], 13);
    expect(controller.clientSettings.messageFontSize, 13);

    // And the reverse direction: an unsaved Messages toggle is not committed
    // by «Сохранить» in «Внешний вид».
    await _openSection(tester, 'messages');
    await tester.tap(find.byKey(const Key('settings_show_live_response')));
    await tester.pump();
    await _openSection(tester, 'appearance');
    final sliderAgain = tester.widget<Slider>(
      find.descendant(
        of: find.byKey(const Key('settings_font_size')),
        matching: find.byType(Slider),
      ),
    );
    sliderAgain.onChanged!(15);
    await tester.pump();
    await tester.ensureVisible(
      find.byKey(const Key('settings_save_appearance')),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_save_appearance')));
    await tester.pumpAndSettle();

    expect(gateway.settingsSetCalls, hasLength(2));
    final appearanceSave = gateway.settingsSetCalls.last;
    expect(appearanceSave['message_font_size'], 15);
    expect(appearanceSave['show_live_response'], isTrue);
    expect(controller.clientSettings.showLiveResponse, isTrue);
  });

  testWidgets('message display settings save and reach the transcript', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      // Owned by «Сеансы»; saving «Сообщения» must carry it through unchanged
      // instead of writing a default.
      profileSettings: const <String, dynamic>{'auto_scroll_to_latest': false},
    );
    final controller = await _pumpApp(tester, gateway: gateway);
    final session = controller.activeSession;
    session.messages.add(
      ChatMessage(
        role: ChatRole.user,
        text: 'Проверка ленты',
        createdAt: DateTime(2026, 11, 18, 10, 30),
      ),
    );
    await tester.pump();

    await _openSettings(tester);
    await _openSection(tester, 'messages');
    // Auto-scroll lives in «Сеансы» since 0.1.10.30; the Messages section must
    // not carry a second switch for it.
    expect(find.byKey(const Key('settings_auto_scroll')), findsNothing);
    expect(
      find.byKey(const Key('settings_show_tool_messages')),
      findsOneWidget,
    );
    expect(
      find.byKey(const Key('settings_show_live_response')),
      findsOneWidget,
    );
    await tester.tap(find.byKey(const Key('settings_show_tool_messages')));
    await tester.pump();
    await tester.tap(find.byKey(const Key('settings_show_live_response')));
    await tester.pump();
    await tester.tap(find.byKey(const Key('settings_show_timestamps')));
    await tester.pump();
    await tester.tap(find.byKey(const Key('settings_compact_messages')));
    await tester.pump();
    await tester.tap(find.byKey(const Key('settings_save_messages')));
    await tester.pumpAndSettle();

    expect(gateway.settingsSetCalls, hasLength(1));
    final saved = gateway.settingsSetCalls.single;
    expect(saved['show_tool_messages'], isFalse);
    expect(saved['show_live_response'], isFalse);
    expect(saved['show_message_timestamps'], isFalse);
    expect(saved['compact_messages'], isTrue);
    expect(saved['auto_scroll_to_latest'], isFalse);
    expect(controller.clientSettings.showToolMessages, isFalse);
    expect(controller.clientSettings.showLiveResponse, isFalse);
    expect(controller.clientSettings.showMessageTimestamps, isFalse);
    expect(controller.clientSettings.compactMessages, isTrue);
    expect(controller.clientSettings.autoScrollToLatest, isFalse);

    await tester.tap(find.byKey(const Key('settings_close')));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('message_time')), findsNothing);
    final bubble = tester.widget<MessageBubble>(find.byType(MessageBubble));
    expect(bubble.showTimestamp, isFalse);
    expect(bubble.showToolMessages, isFalse);
    expect(bubble.compact, isTrue);
    final block = tester.widget<Container>(
      find.byKey(const Key('user_message_block')),
    );
    expect((block.padding! as EdgeInsets).left, 8);
    final body = tester.widget<SelectableText>(
      find.byKey(const Key('user_message_text')),
    );
    expect(body.style?.fontSize, 13);

    // The same saved switch reaches the feed: a command card on an assistant
    // turn is not drawn, while the answer text is.
    controller.activeSession.messages
      ..clear()
      ..add(
        ChatMessage(role: ChatRole.assistant, text: 'Тесты прошли.')
          ..applyToolActivity(
            ToolActivity(
              id: 'call-1',
              name: 'prism_terminal',
              arguments: '{"command": "swift test"}',
              command: 'swift test',
              result: '42 tests passed',
              status: ToolActivityStatus.success,
            ),
          ),
      );
    controller.applyClientSettings(controller.clientSettings);
    await tester.pump();
    expect(find.byType(ProcessSection), findsNothing);
    expect(find.byKey(const Key('assistant_message_text')), findsOneWidget);

    // Reopening reads the saved values back from `prism.settings.get`: the
    // switches are restored, not reset to their defaults.
    await _openSettings(tester);
    await _openSection(tester, 'messages');
    expect(_toggleValue(tester, 'settings_show_tool_messages'), isFalse);
    expect(_toggleValue(tester, 'settings_show_live_response'), isFalse);
    expect(_toggleValue(tester, 'settings_show_timestamps'), isFalse);
    expect(_toggleValue(tester, 'settings_compact_messages'), isTrue);
  });

  testWidgets('deleting a chat asks for confirmation first', (tester) async {
    final controller = await _pumpApp(tester);
    controller.activeSession.messages.add(
      ChatMessage(role: ChatRole.user, text: 'Первый чат'),
    );
    controller.newChat();
    controller.activeSession.title = 'Второй чат';
    await tester.pump();
    await _openSettings(tester);
    await _openSection(tester, 'sessions');

    final activeId = controller.activeSession.id;
    expect(find.byKey(Key('settings_session_row_$activeId')), findsOneWidget);
    final countBefore = controller.sessions.length;

    await tester.tap(find.byKey(Key('settings_session_delete_$activeId')));
    await tester.pumpAndSettle();
    expect(
      find.byKey(const Key('settings_session_delete_dialog')),
      findsOneWidget,
    );

    await tester.tap(find.byKey(const Key('settings_session_delete_cancel')));
    await tester.pumpAndSettle();
    expect(controller.sessions, hasLength(countBefore));
    expect(find.byKey(Key('settings_session_row_$activeId')), findsOneWidget);

    await tester.tap(find.byKey(Key('settings_session_delete_$activeId')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_session_delete_confirm')));
    await tester.pumpAndSettle();

    expect(controller.sessions, hasLength(countBefore - 1));
    expect(find.byKey(Key('settings_session_row_$activeId')), findsNothing);
    expect(
      tester
          .widget<Text>(find.byKey(const Key('settings_session_status')))
          .data,
      'Чат удалён.',
    );
  });

  testWidgets('session rename stays local', (tester) async {
    final controller = await _pumpApp(tester);
    await _openSettings(tester);
    await _openSection(tester, 'sessions');

    final id = controller.activeSession.id;
    await tester.tap(find.byKey(Key('settings_session_rename_$id')));
    await tester.pumpAndSettle();
    await tester.enterText(
      find.byKey(const Key('settings_session_rename_field')),
      'Новое имя',
    );
    await tester.tap(find.byKey(const Key('settings_session_rename_confirm')));
    await tester.pumpAndSettle();

    expect(controller.activeSession.title, 'Новое имя');
    expect(find.text('Новое имя'), findsWidgets);
  });

  testWidgets('session display saves and restores both switches', (
    tester,
  ) async {
    final dir = Directory.systemTemp.createTempSync('prism-sessions-');
    addTearDown(() {
      if (dir.existsSync()) {
        dir.deleteSync(recursive: true);
      }
    });
    final store = PrismModeStore(file: File('${dir.path}/client-state.json'));
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
    );
    final controller = await _pumpApp(
      tester,
      gateway: gateway,
      modeStore: store,
    );
    await _openSettings(tester);
    await _openSection(tester, 'sessions');

    expect(_toggleValue(tester, 'settings_show_sidebar_on_launch'), isTrue);
    expect(_toggleValue(tester, 'settings_auto_scroll'), isTrue);

    await tester.tap(find.byKey(const Key('settings_show_sidebar_on_launch')));
    await tester.pumpAndSettle();
    expect(controller.showSidebarOnLaunch, isFalse);

    await tester.tap(find.byKey(const Key('settings_auto_scroll')));
    await tester.pumpAndSettle();
    expect(controller.clientSettings.autoScrollToLatest, isFalse);
    expect(gateway.settingsSetCalls, hasLength(1));
    expect(gateway.settingsSetCalls.single['auto_scroll_to_latest'], isFalse);

    // A fresh window reads both values back from their stores.
    await tester.tap(find.byKey(const Key('settings_close')));
    await tester.pumpAndSettle();
    await _openSettings(tester);
    await _openSection(tester, 'sessions');
    expect(_toggleValue(tester, 'settings_show_sidebar_on_launch'), isFalse);
    expect(_toggleValue(tester, 'settings_auto_scroll'), isFalse);
  });

  testWidgets('the launch preference starts with the sidebar hidden', (
    tester,
  ) async {
    final dir = Directory.systemTemp.createTempSync('prism-sidebar-');
    addTearDown(() {
      if (dir.existsSync()) {
        dir.deleteSync(recursive: true);
      }
    });
    final store = PrismModeStore(file: File('${dir.path}/client-state.json'));
    await tester.runAsync(() => store.writeShowSidebarOnLaunch(false));

    final controller = await _pumpApp(tester, modeStore: store);

    expect(controller.showSidebarOnLaunch, isFalse);
    expect(find.byKey(const Key('chat_sidebar')), findsNothing);
    // The workspace itself is still there — only the list is collapsed.
    expect(find.byKey(const Key('composer_input')), findsOneWidget);
    expect(find.byKey(const Key('chat_title')), findsOneWidget);
  });

  testWidgets('session refresh asks the core for session.list', (tester) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'sessions');

    final before = gateway.sessionListCalls;
    await tester.tap(find.byKey(const Key('settings_sessions_refresh')));
    await tester.pumpAndSettle();

    expect(gateway.sessionListCalls, before + 1);
    expect(
      tester.widget<Text>(find.byKey(const Key('settings_session_count'))).data,
      '${gateway.sessionRows.length + 1}',
    );
  });

  testWidgets('session auto-scroll off keeps the reader position on deltas', (
    tester,
  ) async {
    final gateway = FakeGateway(
      holdExecute: true,
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
    );
    final controller = await _pumpApp(tester, gateway: gateway);
    controller.activeSession.messages.addAll(
      List<ChatMessage>.generate(
        30,
        (index) => ChatMessage(
          role: ChatRole.assistant,
          text:
              'Сохранённый ответ $index с достаточно длинной строкой, '
              'чтобы лента точно прокручивалась.',
        ),
      ),
    );
    await tester.pump();

    await _openSettings(tester);
    await _openSection(tester, 'sessions');
    await tester.tap(find.byKey(const Key('settings_auto_scroll')));
    await tester.pumpAndSettle();
    expect(controller.clientSettings.autoScrollToLatest, isFalse);
    await tester.tap(find.byKey(const Key('settings_close')));
    await tester.pumpAndSettle();

    final position = _transcriptPosition(tester);
    position.jumpTo(position.maxScrollExtent);
    await tester.pump();
    final before = position.pixels;

    final turn = controller.sendMessage('Новая генерация');
    await tester.pump();
    await tester.pump();
    expect(position.pixels, closeTo(before, 0.5));
    expect(position.maxScrollExtent, greaterThan(before));

    final executionId = gateway.executeParams.single['execution_id'] as String;
    gateway.emitEvent(_textDelta(executionId, ' и ещё текст'));
    await tester.pump();
    await tester.pump();
    expect(position.pixels, closeTo(before, 0.5));

    gateway.releaseExecute(answer: 'Ответ');
    await turn;
    await tester.pumpAndSettle();
  });

  testWidgets('shortcut table matches the wired bindings', (tester) async {
    await _pumpApp(tester);
    await _openSettings(tester);
    await _openSection(tester, 'shortcuts');

    expect(find.text('Работает'), findsNWidgets(prismShortcutRows.length));
    expect(find.text('В разработке'), findsNothing);

    for (final row in prismShortcutRows) {
      final rowFinder = find.byKey(Key('settings_shortcut_${row.id}'));
      expect(rowFinder, findsOneWidget, reason: row.id);
      expect(
        find.descendant(of: rowFinder, matching: find.text(row.keys)),
        findsOneWidget,
        reason: '${row.id} must show ${row.keys}',
      );
    }

    final rows = <String, PrismShortcutSpec>{
      for (final row in prismShortcutRows) row.id: row,
    };
    // The three chords the brief fixes, plus the windows they toggle.
    expect(rows['send']!.keys, 'Enter');
    expect(rows['newline']!.keys, '⇧ Enter');
    expect(rows['settings']!.keys, '⌘ ,');
    expect(rows['command_center']!.keys, '⌘ .');
    expect(PrismShortcutKeys.settings.trigger, LogicalKeyboardKey.comma);
    expect(PrismShortcutKeys.settings.meta, isTrue);
    expect(PrismShortcutKeys.settings.shift, isFalse);
    expect(PrismShortcutKeys.commandCenter.trigger, LogicalKeyboardKey.period);
    expect(PrismShortcutKeys.commandCenter.meta, isTrue);
    expect(PrismShortcutKeys.closeOverlay.trigger, LogicalKeyboardKey.escape);
  });

  testWidgets('global hotkey block toggles and records a chord', (
    tester,
  ) async {
    final dir = Directory.systemTemp.createTempSync('prism-hotkey-ui-');
    addTearDown(() {
      if (dir.existsSync()) {
        dir.deleteSync(recursive: true);
      }
    });
    final store = PrismModeStore(file: File('${dir.path}/client-state.json'));
    final bridge = _FakeHotKeyBridge();
    final controller = await _pumpApp(
      tester,
      modeStore: store,
      hotKeyBridge: bridge,
    );
    await _openSettings(tester);
    await _openSection(tester, 'shortcuts');
    await tester.ensureVisible(find.byKey(const Key('settings_hotkey_toggle')));
    await tester.pumpAndSettle();

    expect(find.text('Глобальная горячая клавиша'), findsOneWidget);
    expect(find.byKey(const Key('settings_hotkey_toggle')), findsOneWidget);
    expect(find.byKey(const Key('settings_hotkey_recorder')), findsOneWidget);
    expect(find.byKey(const Key('settings_hotkey_reset')), findsOneWidget);
    expect(
      find.textContaining('Назначено: ${hostIsMacOS ? '⌥⌘P' : '⌃⌥P'}'),
      findsOneWidget,
    );

    await tester.tap(find.byKey(const Key('settings_hotkey_toggle')));
    await tester.pumpAndSettle();
    expect(controller.hotKey.enabled, isFalse);
    expect(bridge.unregisterCalls, 1);
    expect(store.readGlobalHotKeySync().enabled, isFalse);
    expect(find.textContaining('Выключена'), findsOneWidget);

    await tester.tap(find.byKey(const Key('settings_hotkey_toggle')));
    await tester.pumpAndSettle();
    expect(controller.hotKey.enabled, isTrue);
    expect(bridge.active, PrismHotKeySpec.defaultSpec);

    await tester.tap(find.byKey(const Key('settings_hotkey_recorder')));
    await tester.pump();
    expect(find.text('Записываем…'), findsOneWidget);

    await tester.sendKeyDownEvent(LogicalKeyboardKey.altLeft);
    await tester.sendKeyDownEvent(commandModifier);
    await tester.sendKeyDownEvent(LogicalKeyboardKey.keyK);
    await tester.sendKeyUpEvent(LogicalKeyboardKey.keyK);
    await tester.sendKeyUpEvent(commandModifier);
    await tester.sendKeyUpEvent(LogicalKeyboardKey.altLeft);
    await tester.pumpAndSettle();

    expect(controller.hotKey.spec.displayText, hostIsMacOS ? '⌥⌘K' : '⌃⌥K');
    expect(bridge.active!.displayText, hostIsMacOS ? '⌥⌘K' : '⌃⌥K');
    expect(
      store.readGlobalHotKeySync().spec,
      hostIsMacOS ? 'alt+cmd+k' : 'ctrl+alt+k',
    );
    expect(
      find.textContaining('Назначено: ${hostIsMacOS ? '⌥⌘K' : '⌃⌥K'}'),
      findsOneWidget,
    );
  });

  testWidgets('an occupied global chord keeps the old one and says so', (
    tester,
  ) async {
    final dir = Directory.systemTemp.createTempSync('prism-hotkey-busy-');
    addTearDown(() {
      if (dir.existsSync()) {
        dir.deleteSync(recursive: true);
      }
    });
    final store = PrismModeStore(file: File('${dir.path}/client-state.json'));
    final bridge = _FakeHotKeyBridge()
      ..taken.add(PrismHotKeySpec.parse('alt+cmd+k').spec!);
    final controller = await _pumpApp(
      tester,
      modeStore: store,
      hotKeyBridge: bridge,
    );
    await _openSettings(tester);
    await _openSection(tester, 'shortcuts');
    await tester.ensureVisible(
      find.byKey(const Key('settings_hotkey_recorder')),
    );
    await tester.pumpAndSettle();

    await _recordWithAltCommandK(tester);

    expect(find.textContaining('занято другой программой'), findsWidgets);
    expect(
      find.textContaining('Прежнее сочетание продолжает работать'),
      findsWidgets,
    );
    expect(controller.hotKey.spec, PrismHotKeySpec.defaultSpec);
    expect(bridge.active, PrismHotKeySpec.defaultSpec);
    expect(store.readGlobalHotKeySync().spec, isNull);
    expect(find.text(hostIsMacOS ? '⌥⌘P' : '⌃⌥P'), findsWidgets);
  });

  testWidgets('recording ⌘N suspends the menu and captures the chord', (
    tester,
  ) async {
    // The menu suspension is the macOS app menu's own contract.
    if (!Platform.isMacOS) {
      return;
    }
    tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
      SystemChannels.menu,
      (call) async => null,
    );
    addTearDown(
      () => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
        SystemChannels.menu,
        null,
      ),
    );
    final dir = Directory.systemTemp.createTempSync('prism-hotkey-menu-');
    addTearDown(() {
      if (dir.existsSync()) {
        dir.deleteSync(recursive: true);
      }
    });
    final store = PrismModeStore(file: File('${dir.path}/client-state.json'));
    final bridge = _FakeHotKeyBridge();
    final controller = await _pumpApp(
      tester,
      modeStore: store,
      hotKeyBridge: bridge,
      showAppMenu: true,
    );
    await _openSettings(tester);
    await _openSection(tester, 'shortcuts');
    await tester.ensureVisible(
      find.byKey(const Key('settings_hotkey_recorder')),
    );
    await tester.pumpAndSettle();

    expect(_menuItem(tester, 'Новый чат')!.shortcut, isNotNull);

    await tester.tap(find.byKey(const Key('settings_hotkey_recorder')));
    await tester.pumpAndSettle();

    expect(find.text('Записываем…'), findsOneWidget);
    expect(bridge.captureCalls, <bool>[true]);
    // The menu model no longer advertises ⌘N, so AppKit will not consume it.
    expect(_menuItem(tester, 'Новый чат')!.shortcut, isNull);
    expect(_menuItem(tester, 'Настройки…')!.shortcut, isNull);

    await _pressPrimaryModifierPlus(tester, LogicalKeyboardKey.keyN);
    await tester.pumpAndSettle();

    expect(controller.hotKey.spec.displayText, '⌘N');
    expect(bridge.active!.displayText, '⌘N');
    expect(bridge.captureCalls, <bool>[true, false]);
    expect(_menuItem(tester, 'Новый чат')!.shortcut, isNotNull);
    // ⌘N recorded a global chord instead of creating a second chat.
    expect(controller.sessions, hasLength(1));
  });

  testWidgets('Escape cancels recording and restores the menu', (tester) async {
    if (!Platform.isMacOS) {
      return;
    }
    tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
      SystemChannels.menu,
      (call) async => null,
    );
    addTearDown(
      () => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
        SystemChannels.menu,
        null,
      ),
    );
    final dir = Directory.systemTemp.createTempSync('prism-hotkey-escape-');
    addTearDown(() {
      if (dir.existsSync()) {
        dir.deleteSync(recursive: true);
      }
    });
    final store = PrismModeStore(file: File('${dir.path}/client-state.json'));
    final bridge = _FakeHotKeyBridge();
    final controller = await _pumpApp(
      tester,
      modeStore: store,
      hotKeyBridge: bridge,
      showAppMenu: true,
    );
    await _openSettings(tester);
    await _openSection(tester, 'shortcuts');
    await tester.ensureVisible(
      find.byKey(const Key('settings_hotkey_recorder')),
    );
    await tester.pumpAndSettle();

    await tester.tap(find.byKey(const Key('settings_hotkey_recorder')));
    await tester.pumpAndSettle();
    expect(bridge.captureCalls, <bool>[true]);
    expect(find.text('Записываем…'), findsOneWidget);
    expect(
      FocusManager.instance.primaryFocus?.debugLabel,
      'settings-hotkey-recorder',
    );

    await tester.sendKeyEvent(LogicalKeyboardKey.escape);
    await tester.pumpAndSettle();

    expect(bridge.captureCalls, <bool>[true, false]);
    expect(controller.hotKey.spec, PrismHotKeySpec.defaultSpec);
    expect(_menuItem(tester, 'Новый чат')!.shortcut, isNotNull);
    expect(find.byType(PrismSettingsWindow), findsOneWidget);
    expect(find.text('Нажмите сочетание'), findsOneWidget);
  });

  testWidgets('a corrupt saved chord is reported, not silently replaced', (
    tester,
  ) async {
    final dir = Directory.systemTemp.createTempSync('prism-hotkey-badfile-');
    addTearDown(() {
      if (dir.existsSync()) {
        dir.deleteSync(recursive: true);
      }
    });
    final store = PrismModeStore(file: File('${dir.path}/client-state.json'))
      ..writeGlobalHotKeySync(enabled: true, spec: 'alt+cmd+hyper');
    final bridge = _FakeHotKeyBridge();
    final controller = await _pumpApp(
      tester,
      modeStore: store,
      hotKeyBridge: bridge,
    );
    await _openSettings(tester);
    await _openSection(tester, 'shortcuts');
    await tester.ensureVisible(
      find.byKey(const Key('settings_hotkey_current')),
    );
    await tester.pumpAndSettle();

    expect(controller.hotKey.spec, PrismHotKeySpec.defaultSpec);
    expect(bridge.active, PrismHotKeySpec.defaultSpec);
    expect(
      find.textContaining('Сохранённое сочетание было повреждено'),
      findsOneWidget,
    );
    expect(
      // The repair stores what production registers on this host: the
      // platform default, which is ⌥⌘P only on macOS.
      store.readGlobalHotKeySync().spec,
      PrismHotKeySpec.defaultSpec.storageValue,
    );
  });

  testWidgets('about shows the compiled version and real core data', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['anthropic/claude-sonnet-4.5'],
      coreVersion: '0.21.3',
      profileHome: '/tmp/prism-agent-test/profile',
    );
    final controller = await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'about');
    await tester.pumpAndSettle();

    expect(
      tester
          .widget<Text>(find.byKey(const Key('settings_about_app_version')))
          .data,
      PrismAppInfo.displayVersion,
    );
    expect(
      tester
          .widget<Text>(find.byKey(const Key('settings_about_core_version')))
          .data,
      '0.21.3',
    );
    expect(
      tester
          .widget<Text>(find.byKey(const Key('settings_about_provider')))
          .data,
      'anthropic',
    );
    expect(
      tester.widget<Text>(find.byKey(const Key('settings_about_model'))).data,
      'anthropic/claude-sonnet-4.5',
    );
    expect(
      tester
          .widget<SelectableText>(
            find.byKey(const Key('settings_about_profile_path')),
          )
          .data,
      '/tmp/prism-agent-test/profile',
    );
    expect(controller.isConnected, isTrue);
  });

  testWidgets('tools section reads the core list, searches and toggles', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      toolsetRows: const <Map<String, dynamic>>[
        <String, dynamic>{
          'name': 'files',
          'description': 'Чтение и запись файлов',
          'enabled': true,
          'tools': <String>['read_file', 'write_file'],
        },
        <String, dynamic>{
          'name': 'terminal',
          'description': 'Команды оболочки',
          'enabled': false,
          'tools': <String>['run_command'],
        },
      ],
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'tools');
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('settings_toolset_files')), findsOneWidget);
    expect(find.byKey(const Key('settings_toolset_terminal')), findsOneWidget);
    expect(find.textContaining('инструментов: 3'), findsOneWidget);

    await tester.enterText(
      find.byKey(const Key('settings_tools_search')),
      'run_command',
    );
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('settings_toolset_files')), findsNothing);
    expect(find.byKey(const Key('settings_toolset_terminal')), findsOneWidget);
    expect(
      find.descendant(
        of: find.byKey(const Key('settings_toolset_terminal')),
        matching: find.text('run_command'),
      ),
      findsOneWidget,
    );

    await tester.enterText(find.byKey(const Key('settings_tools_search')), '');
    await tester.pumpAndSettle();
    await tester.ensureVisible(
      find.byKey(const Key('settings_tools_toggle_files')),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_tools_toggle_files')));
    await tester.pumpAndSettle();

    expect(gateway.toolsConfigureCalls, hasLength(1));
    expect(gateway.toolsConfigureCalls.single['action'], 'disable');
    expect(gateway.toolsConfigureCalls.single['names'], <String>['files']);
  });

  testWidgets('mail reports config_missing without drawing empty fields', (
    tester,
  ) async {
    await _pumpApp(tester);
    await _openSettings(tester);
    await _openSection(tester, 'mail');
    await tester.pumpAndSettle();

    expect(
      tester.widget<Text>(find.byKey(const Key('settings_mail_status'))).data,
      'Не настроено',
    );
    expect(
      find.byKey(const Key('settings_mail_config_missing')),
      findsOneWidget,
    );
    expect(find.textContaining('config_missing'), findsWidgets);
    expect(find.byKey(const Key('settings_mail_host')), findsNothing);
    expect(find.byKey(const Key('settings_mail_username')), findsNothing);
    expect(find.byKey(const Key('settings_mail_edit')), findsOneWidget);
  });

  testWidgets('mail shows the server, mailbox and configured state', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      mailConfig: const <String, dynamic>{
        'host': 'imap.example.com',
        'port': 993,
        'username': 'user@example.com',
        'smtp_host': 'smtp.example.com',
        'smtp_port': 465,
        'from': 'user@example.com',
        'mailbox': 'INBOX',
        'password_saved': true,
        'configured': true,
      },
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'mail');
    await tester.pumpAndSettle();

    expect(
      tester.widget<Text>(find.byKey(const Key('settings_mail_status'))).data,
      'Настроено',
    );
    expect(
      tester.widget<Text>(find.byKey(const Key('settings_mail_host'))).data,
      'imap.example.com:993',
    );
    expect(
      tester.widget<Text>(find.byKey(const Key('settings_mail_username'))).data,
      'user@example.com',
    );
    expect(
      tester.widget<Text>(find.byKey(const Key('settings_mail_password'))).data,
      'Сохранён',
    );
    expect(find.byKey(const Key('settings_mail_config_missing')), findsNothing);
  });

  testWidgets('mail editing writes through the core and keeps the password out '
      'of the display', (tester) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'mail');
    await tester.pumpAndSettle();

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

    expect(gateway.mailSetCalls, hasLength(1));
    expect(gateway.mailSetCalls.single['host'], 'imap.example.com');
    expect(gateway.mailSetCalls.single['username'], 'user@example.com');
    expect(gateway.mailSetCalls.single['password'], '[REDACTED]');
    expect(
      tester.widget<Text>(find.byKey(const Key('settings_mail_status'))).data,
      'Настроено',
    );
    expect(find.text('[REDACTED]'), findsNothing);
  });

  testWidgets('mail is read-only when the core has no settings RPC', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      mailSupported: false,
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'mail');
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('settings_mail_read_only')), findsOneWidget);
    expect(find.byKey(const Key('settings_mail_edit')), findsNothing);
    expect(find.byKey(const Key('settings_mail_error')), findsOneWidget);
  });

  testWidgets('mail loads the saved account into the open form', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      mailConfig: const <String, dynamic>{
        'host': 'imap.example.com',
        'port': 143,
        'username': 'user@example.com',
        'smtp_host': 'smtp.example.com',
        'smtp_port': 587,
        'from': 'sender@example.com',
        'mailbox': 'Archive',
        'password_saved': true,
        'configured': true,
      },
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'mail');
    await tester.pumpAndSettle();

    // A configured account opens the form without a second tap.
    expect(find.byKey(const Key('settings_mail_edit')), findsNothing);
    expect(_mailField(tester, 'settings_mail_host_input'), 'imap.example.com');
    expect(_mailField(tester, 'settings_mail_port_input'), '143');
    expect(
      _mailField(tester, 'settings_mail_username_input'),
      'user@example.com',
    );
    expect(_mailField(tester, 'settings_mail_mailbox_input'), 'Archive');
    expect(_mailField(tester, 'settings_mail_smtp_input'), 'smtp.example.com');
    expect(_mailField(tester, 'settings_mail_smtp_port_input'), '587');
    expect(
      _mailField(tester, 'settings_mail_from_input'),
      'sender@example.com',
    );
    // The password never comes back from the core, even when one is saved.
    expect(_mailField(tester, 'settings_mail_password_input'), '');
    expect(
      find.byKey(const Key('settings_mail_keychain_note')),
      findsOneWidget,
    );
    expect(find.byKey(const Key('settings_mail_test_note')), findsOneWidget);
  });

  testWidgets('mail keeps the current password when the field is empty', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      mailConfig: const <String, dynamic>{
        'host': 'imap.example.com',
        'port': 993,
        'username': 'user@example.com',
        'smtp_host': 'imap.example.com',
        'smtp_port': 465,
        'from': 'user@example.com',
        'mailbox': 'INBOX',
        'password_saved': true,
        'configured': true,
      },
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'mail');
    await tester.pumpAndSettle();

    await tester.ensureVisible(find.byKey(const Key('settings_mail_save')));
    await tester.tap(find.byKey(const Key('settings_mail_save')));
    await tester.pumpAndSettle();

    expect(gateway.mailSetCalls, hasLength(1));
    expect(
      gateway.mailSetCalls.single.containsKey('password'),
      isFalse,
      reason:
          'an empty password must not be sent, so the core keeps the saved one',
    );
    expect(
      tester.widget<Text>(find.byKey(const Key('settings_mail_password'))).data,
      'Сохранён',
    );
    expect(_mailField(tester, 'settings_mail_password_input'), '');
    expect(find.byKey(const Key('settings_mail_saved')), findsOneWidget);
  });

  testWidgets('mail sends a new password once and never shows it again', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      mailConfig: const <String, dynamic>{
        'host': 'imap.example.com',
        'port': 993,
        'username': 'user@example.com',
        'smtp_host': 'imap.example.com',
        'smtp_port': 465,
        'from': 'user@example.com',
        'mailbox': 'INBOX',
        'password_saved': true,
        'configured': true,
      },
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'mail');
    await tester.pumpAndSettle();

    await tester.enterText(
      find.byKey(const Key('settings_mail_password_input')),
      '[REDACTED]',
    );
    await tester.ensureVisible(find.byKey(const Key('settings_mail_save')));
    await tester.tap(find.byKey(const Key('settings_mail_save')));
    await tester.pumpAndSettle();

    expect(gateway.mailSetCalls, hasLength(1));
    expect(gateway.mailSetCalls.single['password'], '[REDACTED]');
    expect(_mailField(tester, 'settings_mail_password_input'), '');
    expect(find.text('[REDACTED]'), findsNothing);
  });

  testWidgets('mail validation rejects missing fields and bad ports', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'mail');
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_mail_edit')));
    await tester.pumpAndSettle();

    await tester.ensureVisible(find.byKey(const Key('settings_mail_save')));
    await tester.tap(find.byKey(const Key('settings_mail_save')));
    await tester.pumpAndSettle();
    expect(find.text('Укажите сервер IMAP.'), findsOneWidget);

    await tester.enterText(
      find.byKey(const Key('settings_mail_host_input')),
      'imap.example.com',
    );
    await tester.ensureVisible(find.byKey(const Key('settings_mail_save')));
    await tester.tap(find.byKey(const Key('settings_mail_save')));
    await tester.pumpAndSettle();
    expect(find.text('Укажите логин.'), findsOneWidget);

    await tester.enterText(
      find.byKey(const Key('settings_mail_username_input')),
      'user@example.com',
    );
    await tester.enterText(
      find.byKey(const Key('settings_mail_port_input')),
      '70000',
    );
    await tester.ensureVisible(find.byKey(const Key('settings_mail_save')));
    await tester.tap(find.byKey(const Key('settings_mail_save')));
    await tester.pumpAndSettle();
    expect(find.text('Порт IMAP должен быть от 1 до 65535.'), findsOneWidget);

    await tester.enterText(
      find.byKey(const Key('settings_mail_port_input')),
      '993',
    );
    await tester.enterText(
      find.byKey(const Key('settings_mail_smtp_port_input')),
      '0',
    );
    await tester.ensureVisible(find.byKey(const Key('settings_mail_save')));
    await tester.tap(find.byKey(const Key('settings_mail_save')));
    await tester.pumpAndSettle();
    expect(find.text('Порт SMTP должен быть от 1 до 65535.'), findsOneWidget);

    expect(gateway.mailSetCalls, isEmpty);
  });

  testWidgets('mail test reports a successful login and the folder list', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      mailConfig: const <String, dynamic>{
        'host': 'imap.example.com',
        'port': 993,
        'username': 'user@example.com',
        'smtp_host': 'imap.example.com',
        'smtp_port': 465,
        'from': 'user@example.com',
        'mailbox': 'INBOX',
        'password_saved': true,
        'configured': true,
      },
      mailTestResult: const <String, dynamic>{
        'ok': true,
        'code': 'ok',
        'folders': <String>['INBOX', 'Sent'],
        'folder_count': 2,
      },
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'mail');
    await tester.pumpAndSettle();

    await tester.ensureVisible(find.byKey(const Key('settings_mail_test')));
    await tester.tap(find.byKey(const Key('settings_mail_test')));
    await tester.pumpAndSettle();

    expect(gateway.mailTestCalls, hasLength(1));
    expect(gateway.mailTestCalls.single['host'], 'imap.example.com');
    expect(
      find.text('Подключение установлено. Папок доступно: 2.'),
      findsOneWidget,
    );
    expect(find.text('INBOX, Sent'), findsOneWidget);
  });

  testWidgets('mail saving new settings clears the previous probe result', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      mailConfig: const <String, dynamic>{
        'host': 'imap.example.com',
        'port': 993,
        'username': 'user@example.com',
        'smtp_host': 'imap.example.com',
        'smtp_port': 465,
        'from': 'user@example.com',
        'mailbox': 'INBOX',
        'password_saved': true,
        'configured': true,
      },
      mailTestResult: const <String, dynamic>{
        'ok': true,
        'code': 'ok',
        'folders': <String>['INBOX'],
        'folder_count': 1,
      },
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'mail');
    await tester.pumpAndSettle();

    await tester.ensureVisible(find.byKey(const Key('settings_mail_test')));
    await tester.tap(find.byKey(const Key('settings_mail_test')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('settings_mail_test_result')), findsOneWidget);

    // The green line described imap.example.com; the account is now different,
    // so the result must not survive the save as if it were re-checked.
    await tester.enterText(
      find.byKey(const Key('settings_mail_host_input')),
      'imap2.example.com',
    );
    await tester.ensureVisible(find.byKey(const Key('settings_mail_save')));
    await tester.tap(find.byKey(const Key('settings_mail_save')));
    await tester.pumpAndSettle();

    expect(gateway.mailSetCalls.single['host'], 'imap2.example.com');
    expect(find.byKey(const Key('settings_mail_test_result')), findsNothing);
    expect(find.byKey(const Key('settings_mail_test_folders')), findsNothing);
  });

  testWidgets('mail test explains a rejected login', (tester) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      mailConfig: const <String, dynamic>{
        'host': 'imap.example.com',
        'port': 993,
        'username': 'user@example.com',
        'smtp_host': 'imap.example.com',
        'smtp_port': 465,
        'from': 'user@example.com',
        'mailbox': 'INBOX',
        'password_saved': true,
        'configured': true,
      },
      mailTestResult: const <String, dynamic>{
        'ok': false,
        'code': 'auth_failed',
        'detail': 'AUTHENTICATIONFAILED',
        'folder_count': 0,
      },
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'mail');
    await tester.pumpAndSettle();

    await tester.ensureVisible(find.byKey(const Key('settings_mail_test')));
    await tester.tap(find.byKey(const Key('settings_mail_test')));
    await tester.pumpAndSettle();

    expect(gateway.mailTestCalls, hasLength(1));
    expect(
      find.text('Сервер отклонил вход. Проверьте логин и пароль приложения.'),
      findsOneWidget,
    );
  });

  testWidgets('mail refresh reads the account again', (tester) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      mailConfig: const <String, dynamic>{
        'host': 'imap.example.com',
        'port': 993,
        'username': 'user@example.com',
        'smtp_host': 'imap.example.com',
        'smtp_port': 465,
        'from': 'user@example.com',
        'mailbox': 'INBOX',
        'password_saved': true,
        'configured': true,
      },
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'mail');
    await tester.pumpAndSettle();
    final before = gateway.mailGetCalls;

    await tester.ensureVisible(find.byKey(const Key('settings_mail_refresh')));
    await tester.tap(find.byKey(const Key('settings_mail_refresh')));
    await tester.pumpAndSettle();

    expect(gateway.mailGetCalls, before + 1);
    expect(_mailField(tester, 'settings_mail_host_input'), 'imap.example.com');
  });

  testWidgets('mail clearing saved values asks before overwriting them', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      mailConfig: const <String, dynamic>{
        'host': 'imap.example.com',
        'port': 993,
        'username': 'user@example.com',
        'smtp_host': 'smtp.example.com',
        'smtp_port': 465,
        'from': 'user@example.com',
        'mailbox': 'Archive',
        'password_saved': true,
        'configured': true,
      },
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'mail');
    await tester.pumpAndSettle();

    await tester.enterText(
      find.byKey(const Key('settings_mail_smtp_input')),
      '',
    );
    await tester.enterText(
      find.byKey(const Key('settings_mail_mailbox_input')),
      '',
    );
    await tester.ensureVisible(find.byKey(const Key('settings_mail_save')));
    await tester.tap(find.byKey(const Key('settings_mail_save')));
    await tester.pumpAndSettle();

    expect(gateway.mailSetCalls, isEmpty);
    expect(
      find.byKey(const Key('settings_mail_clear_confirm')),
      findsOneWidget,
    );
    expect(find.textContaining('Сервер SMTP'), findsWidgets);
    expect(find.textContaining('Папка по умолчанию'), findsWidgets);

    await tester.ensureVisible(
      find.byKey(const Key('settings_mail_clear_yes')),
    );
    await tester.tap(find.byKey(const Key('settings_mail_clear_yes')));
    await tester.pumpAndSettle();

    expect(gateway.mailSetCalls, hasLength(1));
    expect(gateway.mailSetCalls.single['smtp_host'], '');
    expect(gateway.mailSetCalls.single['mailbox'], 'INBOX');
  });

  testWidgets('modes list the core modes, actions and the current mode', (
    tester,
  ) async {
    await _pumpApp(tester);
    await _openSettings(tester);
    await _openSection(tester, 'modes');
    await tester.pumpAndSettle();

    for (final id in <String>[
      'universal',
      'coder',
      'research',
      'automation',
      'documents',
    ]) {
      expect(
        find.byKey(Key('settings_mode_state_$id')),
        findsOneWidget,
        reason: 'missing mode $id',
      );
      expect(
        find.byKey(Key('settings_mode_default_model_$id')),
        findsOneWidget,
        reason: 'missing default model for $id',
      );
    }
    expect(
      tester
          .widget<Text>(find.byKey(const Key('settings_mode_state_universal')))
          .data,
      'Текущая сессия',
    );
    expect(
      tester
          .widget<Text>(
            find.descendant(
              of: find.byKey(const Key('settings_mode_state_coder')),
              matching: find.byType(Text),
            ),
          )
          .data,
      'Выбрать',
    );
    for (final name in <String>[
      'Universal',
      'Coder Mini',
      'Research',
      'Automation',
      'Documents',
    ]) {
      expect(find.text(name), findsOneWidget, reason: name);
    }
    expect(find.text('Общие вопросы и планирование'), findsOneWidget);
    expect(find.text('Работа с кодом'), findsOneWidget);
    expect(find.text('Coder Max'), findsOneWidget);
    expect(
      find.text('Отдельное приложение; не входит в режимы Prism Core.'),
      findsOneWidget,
    );
    expect(find.text('В разработке'), findsOneWidget);
    expect(find.text('План'), findsOneWidget);
    expect(find.text('Разбор'), findsOneWidget);
    expect(find.byKey(const Key('settings_modes_read_only')), findsOneWidget);
    expect(
      find.byKey(const Key('settings_mode_action_state_plan')),
      findsOneWidget,
    );
  });

  testWidgets(
    'costs compute the session from the two user prices and show cache',
    (tester) async {
      final gateway = FakeGateway(
        model: 'model-a',
        provider: 'anthropic',
        modelIds: const <String>['model-a'],
        sessionRows: const <Map<String, dynamic>>[
          <String, dynamic>{
            'id': 'stored-1',
            'title': 'Chat',
            'preview': '',
            'started_at': 1700000000,
            'last_active': 1700000100,
            'message_count': 2,
          },
        ],
        usagePrices: const <Map<String, dynamic>>[
          <String, dynamic>{
            'provider': 'anthropic',
            'model': 'model-a',
            'input_per_million_usd': 3.0,
            'output_per_million_usd': 15.0,
          },
        ],
        usageSnapshot: const <String, dynamic>{
          'available': true,
          'model': 'model-a',
          'input_tokens': 1000000,
          'output_tokens': 100000,
          'cache_read_tokens': 1200,
          'cache_write_tokens': 300,
          'reasoning_tokens': 0,
          'prompt_tokens': 1001500,
          'completion_tokens': 100000,
          'total_tokens': 1101500,
          'api_calls': 2,
          'estimated_cost_usd': 99.0,
          'cost_status': 'estimated',
          'cost_source': 'provider_rate',
        },
      );
      await _pumpApp(tester, gateway: gateway);
      await _openSettings(tester);
      await _openSection(tester, 'costs');
      await tester.pumpAndSettle();

      String value(String key) => tester
          .widget<Text>(
            find.descendant(
              of: find.byKey(Key(key)),
              matching: find.byType(Text),
            ),
          )
          .data!;
      expect(value('settings_usage_current_requests'), '2');
      expect(value('settings_usage_current_input'), '1 000 000');
      expect(value('settings_usage_current_output'), '100 000');
      expect(value('settings_usage_current_cache'), '1 200 / 300');
      expect(value('settings_usage_current_total'), '1 101 500');
      // 1M × $3 + 0.1M × $15 = $4.50; the core's $99.00 is only a tariff line.
      expect(value('settings_usage_current_cost'), r'$4.50');
      expect(find.byKey(const Key('settings_usage_core_cost')), findsOneWidget);
      expect(gateway.usageSnapshotCalls, hasLength(1));
      expect(gateway.usageSnapshotCalls.single['session_id'], 'stored-1');
      expect(
        gateway.usageSnapshotCalls.single['runtime_session_id'],
        'runtime-stored-1',
      );
    },
  );

  testWidgets('costs price fields are prefilled and save on edit', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      sessionRows: const <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'stored-1',
          'title': 'Chat',
          'preview': '',
          'started_at': 1700000000,
          'last_active': 1700000100,
          'message_count': 2,
        },
      ],
      usagePrices: const <Map<String, dynamic>>[
        <String, dynamic>{
          'provider': 'anthropic',
          'model': 'model-a',
          'input_per_million_usd': 0.28,
          'output_per_million_usd': 0.42,
        },
      ],
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'costs');
    await tester.pumpAndSettle();

    TextField field(String key) => tester.widget<TextField>(
      find.descendant(
        of: find.byKey(Key(key)),
        matching: find.byType(TextField),
      ),
    );
    expect(
      field('settings_usage_price_anthropic_model_a_input').controller!.text,
      '0.28',
    );
    expect(
      field('settings_usage_price_anthropic_model_a_output').controller!.text,
      '0.42',
    );

    await tester.enterText(
      find.byKey(const Key('settings_usage_price_anthropic_model_a_input')),
      '2.5',
    );
    await tester.pump(const Duration(milliseconds: 350));
    await tester.enterText(
      find.byKey(const Key('settings_usage_price_anthropic_model_a_output')),
      '10',
    );
    await tester.pump(const Duration(milliseconds: 350));
    await tester.pumpAndSettle();

    expect(gateway.usagePricesSetCalls, isNotEmpty);
    final saved = gateway.usagePricesSetCalls.last['prices'] as List;
    expect(saved, hasLength(1));
    final row = saved.single as Map<String, dynamic>;
    expect(row['provider'], 'anthropic');
    expect(row['model'], 'model-a');
    expect(row['input_per_million_usd'], 2.5);
    expect(row['output_per_million_usd'], 10);
  });

  testWidgets('costs save a comma-separated price and reload it from the core', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      sessionRows: const <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'stored-1',
          'title': 'Chat',
          'preview': '',
          'started_at': 1700000000,
          'last_active': 1700000100,
          'message_count': 2,
        },
      ],
      usagePrices: const <Map<String, dynamic>>[
        <String, dynamic>{
          'provider': 'anthropic',
          'model': 'model-a',
          'input_per_million_usd': 0.28,
          'output_per_million_usd': 0.42,
        },
      ],
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'costs');
    await tester.pumpAndSettle();

    String fieldText(String key) => tester
        .widget<TextField>(
          find.descendant(
            of: find.byKey(Key(key)),
            matching: find.byType(TextField),
          ),
        )
        .controller!
        .text;

    await tester.enterText(
      find.byKey(const Key('settings_usage_price_anthropic_model_a_input')),
      '3,5',
    );
    await tester.pump(const Duration(milliseconds: 350));
    await tester.enterText(
      find.byKey(const Key('settings_usage_price_anthropic_model_a_output')),
      '7,25',
    );
    await tester.pump(const Duration(milliseconds: 350));
    await tester.pumpAndSettle();

    final saved = gateway.usagePricesSetCalls.last['prices'] as List;
    final row = saved.single as Map<String, dynamic>;
    expect(row['input_per_million_usd'], 3.5);
    expect(row['output_per_million_usd'], 7.25);

    // Closing and reopening re-reads `prism.usage.prices.get`; the saved value
    // must come back, not the constructor fixture.
    await tester.tap(find.byKey(const Key('settings_close')));
    await tester.pumpAndSettle();
    await _openSettings(tester);
    await _openSection(tester, 'costs');
    await tester.pumpAndSettle();

    expect(fieldText('settings_usage_price_anthropic_model_a_input'), '3.5');
    expect(fieldText('settings_usage_price_anthropic_model_a_output'), '7.25');
    expect(gateway.usagePricesGetCalls, greaterThanOrEqualTo(2));
  });

  testWidgets('costs apply the tariff of the model that served the session', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a', 'model-b'],
      sessionRows: const <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'stored-1',
          'title': 'Chat',
          'preview': '',
          'started_at': 1700000000,
          'last_active': 1700000100,
          'message_count': 2,
        },
      ],
      usagePrices: const <Map<String, dynamic>>[
        <String, dynamic>{
          'provider': 'anthropic',
          'model': 'model-a',
          'input_per_million_usd': 3.0,
          'output_per_million_usd': 15.0,
        },
        <String, dynamic>{
          'provider': 'anthropic',
          'model': 'model-b',
          'input_per_million_usd': 7.0,
          'output_per_million_usd': 21.0,
        },
      ],
      usageSnapshot: const <String, dynamic>{
        'available': true,
        // The route chip still says model-a, but this chat was served by
        // model-b; the price must follow the session model.
        'model': 'model-b',
        'input_tokens': 1000000,
        'output_tokens': 0,
        'total_tokens': 1000000,
        'api_calls': 1,
      },
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'costs');
    await tester.pumpAndSettle();

    expect(
      tester
          .widget<Text>(
            find.descendant(
              of: find.byKey(const Key('settings_usage_current_cost')),
              matching: find.byType(Text),
            ),
          )
          .data,
      r'$7.00',
    );
  });

  testWidgets('costs find the billed provider after a cross-provider switch', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'openai',
      modelIds: const <String>['model-a'],
      sessionRows: const <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'stored-1',
          'title': 'Chat',
          'preview': '',
          'started_at': 1700000000,
          'last_active': 1700000100,
          'message_count': 2,
        },
      ],
      usageReport: const <String, dynamic>{
        'available': true,
        'models': <Map<String, dynamic>>[
          <String, dynamic>{
            'provider': 'anthropic',
            'model': 'model-b',
            'requests': 1,
            'input_tokens': 1000000,
            'output_tokens': 0,
          },
        ],
      },
      usagePrices: const <Map<String, dynamic>>[
        <String, dynamic>{
          'provider': 'anthropic',
          'model': 'model-b',
          'input_per_million_usd': 7.0,
          'output_per_million_usd': 21.0,
        },
      ],
      usageSnapshot: const <String, dynamic>{
        'available': true,
        'model': 'model-b',
        'input_tokens': 1000000,
        'output_tokens': 0,
        'total_tokens': 1000000,
        'api_calls': 1,
      },
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'costs');
    await tester.pumpAndSettle();

    expect(
      tester
          .widget<Text>(
            find.descendant(
              of: find.byKey(const Key('settings_usage_current_cost')),
              matching: find.byType(Text),
            ),
          )
          .data,
      r'$7.00',
    );
    expect(
      tester
          .widget<TextField>(
            find.descendant(
              of: find.byKey(
                const Key('settings_usage_price_anthropic_model_b_input'),
              ),
              matching: find.byType(TextField),
            ),
          )
          .controller!
          .text,
      '7',
    );
  });

  testWidgets('costs treat a zero limit as no limit and warn below the spend', (
    tester,
  ) async {
    FakeGateway gatewayWith(Object? limit) => FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      profileSettings: <String, dynamic>{'usage_limit_usd': limit},
      sessionRows: const <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'stored-1',
          'title': 'Chat',
          'preview': '',
          'started_at': 1700000000,
          'last_active': 1700000100,
          'message_count': 2,
        },
      ],
      usagePrices: const <Map<String, dynamic>>[
        <String, dynamic>{
          'provider': 'anthropic',
          'model': 'model-a',
          'input_per_million_usd': 4.0,
          'output_per_million_usd': 0.0,
        },
      ],
      usageSnapshot: const <String, dynamic>{
        'available': true,
        'model': 'model-a',
        'input_tokens': 1000000,
        'output_tokens': 0,
        'total_tokens': 1000000,
        'api_calls': 1,
      },
    );

    await _pumpApp(tester, gateway: gatewayWith(0));
    await _openSettings(tester);
    await _openSection(tester, 'costs');
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('settings_usage_warning')), findsNothing);
    await tester.tap(find.byKey(const Key('settings_close')));
    await tester.pumpAndSettle();

    // $4 spend against a $1 limit is already over 100 %.
    await _pumpApp(tester, gateway: gatewayWith(1.0));
    await _openSettings(tester);
    await _openSection(tester, 'costs');
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('settings_usage_warning')), findsOneWidget);
    expect(
      find.descendant(
        of: find.byKey(const Key('settings_usage_warning')),
        matching: find.textContaining('превыс'),
      ),
      findsOneWidget,
    );
    await tester.tap(find.byKey(const Key('settings_close')));
    await tester.pumpAndSettle();

    // A limit above the spend stays quiet.
    await _pumpApp(tester, gateway: gatewayWith(10.0));
    await _openSettings(tester);
    await _openSection(tester, 'costs');
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('settings_usage_warning')), findsNothing);
  });

  testWidgets('turning the warning off hides an already exceeded banner', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      profileSettings: const <String, dynamic>{
        'usage_limit_usd': 1.0,
        'usage_warning_enabled': true,
      },
      sessionRows: const <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'stored-1',
          'title': 'Chat',
          'preview': '',
          'started_at': 1700000000,
          'last_active': 1700000100,
          'message_count': 2,
        },
      ],
      usagePrices: const <Map<String, dynamic>>[
        <String, dynamic>{
          'provider': 'anthropic',
          'model': 'model-a',
          'input_per_million_usd': 4.0,
          'output_per_million_usd': 0.0,
        },
      ],
      usageSnapshot: const <String, dynamic>{
        'available': true,
        'model': 'model-a',
        'input_tokens': 1000000,
        'output_tokens': 0,
        'total_tokens': 1000000,
        'api_calls': 1,
      },
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'costs');
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('settings_usage_warning')), findsOneWidget);
    await tester.tap(find.byKey(const Key('settings_usage_warning_toggle')));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('settings_usage_warning')), findsNothing);
    expect(gateway.settingsSetCalls.last['usage_warning_enabled'], isFalse);
  });

  testWidgets('costs refuse out-of-range prices and limits before the core', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'costs');
    await tester.pumpAndSettle();

    await tester.enterText(
      find.byKey(const Key('settings_usage_price_anthropic_model_a_input')),
      '1000001',
    );
    await tester.pump(const Duration(milliseconds: 350));
    await tester.pumpAndSettle();

    expect(gateway.usagePricesSetCalls, isEmpty);
    expect(
      find.byKey(const Key('settings_usage_prices_action_error')),
      findsOneWidget,
    );

    await tester.enterText(
      find.byKey(const Key('settings_usage_limit')),
      '1000001',
    );
    await tester.tap(find.byKey(const Key('settings_usage_limit_apply')));
    await tester.pumpAndSettle();

    expect(gateway.settingsSetCalls, isEmpty);
    expect(
      find.byKey(const Key('settings_usage_action_error')),
      findsOneWidget,
    );
  });

  testWidgets('costs show tokens and «цена не задана» without a price', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      sessionRows: const <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'stored-1',
          'title': 'Chat',
          'preview': '',
          'started_at': 1700000000,
          'last_active': 1700000100,
          'message_count': 2,
        },
      ],
      usageSnapshot: const <String, dynamic>{
        'available': true,
        'model': 'model-a',
        'input_tokens': 1000,
        'output_tokens': 500,
        'cache_read_tokens': 0,
        'cache_write_tokens': 0,
        'total_tokens': 1500,
        'api_calls': 1,
        'estimated_cost_usd': 0.0,
        'cost_status': 'unknown',
      },
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'costs');
    await tester.pumpAndSettle();

    String value(String key) => tester
        .widget<Text>(
          find.descendant(
            of: find.byKey(Key(key)),
            matching: find.byType(Text),
          ),
        )
        .data!;
    expect(value('settings_usage_current_input'), '1 000');
    expect(value('settings_usage_current_output'), '500');
    expect(value('settings_usage_current_cost'), 'цена не задана');
    expect(find.byKey(const Key('settings_usage_core_cost')), findsNothing);
  });

  testWidgets(
    'costs show the core tariff estimate only with the «По тарифу» label',
    (tester) async {
      final gateway = FakeGateway(
        model: 'model-a',
        provider: 'anthropic',
        modelIds: const <String>['model-a'],
        sessionRows: const <Map<String, dynamic>>[
          <String, dynamic>{
            'id': 'stored-1',
            'title': 'Chat',
            'preview': '',
            'started_at': 1700000000,
            'last_active': 1700000100,
            'message_count': 2,
          },
        ],
        usageSnapshot: const <String, dynamic>{
          'available': true,
          'model': 'model-a',
          'input_tokens': 1000,
          'output_tokens': 500,
          'total_tokens': 1500,
          'api_calls': 1,
          'estimated_cost_usd': 0.4213,
          'cost_status': 'estimated',
          'cost_source': 'provider_rate',
        },
      );
      await _pumpApp(tester, gateway: gateway);
      await _openSettings(tester);
      await _openSection(tester, 'costs');
      await tester.pumpAndSettle();

      expect(
        tester
            .widget<Text>(
              find.descendant(
                of: find.byKey(const Key('settings_usage_current_cost')),
                matching: find.byType(Text),
              ),
            )
            .data,
        'цена не задана',
      );
      expect(
        tester
            .widget<Text>(
              find.descendant(
                of: find.byKey(const Key('settings_usage_core_cost')),
                matching: find.byType(Text),
              ),
            )
            .data,
        r'$0.4213',
      );
      expect(find.text('По тарифу'), findsOneWidget);
    },
  );

  testWidgets('costs warn at 80% of a set limit and stay silent without one', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      profileSettings: const <String, dynamic>{'usage_limit_usd': 5.0},
      sessionRows: const <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'stored-1',
          'title': 'Chat',
          'preview': '',
          'started_at': 1700000000,
          'last_active': 1700000100,
          'message_count': 2,
        },
      ],
      usagePrices: const <Map<String, dynamic>>[
        <String, dynamic>{
          'provider': 'anthropic',
          'model': 'model-a',
          'input_per_million_usd': 4.0,
          'output_per_million_usd': 0.0,
        },
      ],
      usageSnapshot: const <String, dynamic>{
        'available': true,
        'model': 'model-a',
        'input_tokens': 1000000,
        'output_tokens': 0,
        'total_tokens': 1000000,
        'api_calls': 1,
      },
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'costs');
    await tester.pumpAndSettle();

    // 1M × $4 = $4, exactly 80 % of the $5 limit.
    expect(find.byKey(const Key('settings_usage_warning')), findsOneWidget);
    expect(
      find.descendant(
        of: find.byKey(const Key('settings_usage_warning')),
        matching: find.textContaining('80%'),
      ),
      findsOneWidget,
    );
  });

  testWidgets('costs apply a limit and clear it with an empty field', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'costs');
    await tester.pumpAndSettle();

    await tester.enterText(
      find.byKey(const Key('settings_usage_limit')),
      '7,5',
    );
    await tester.tap(find.byKey(const Key('settings_usage_limit_apply')));
    await tester.pumpAndSettle();

    expect(gateway.settingsSetCalls, isNotEmpty);
    expect(gateway.settingsSetCalls.last['usage_limit_usd'], 7.5);

    await tester.enterText(find.byKey(const Key('settings_usage_limit')), '');
    await tester.tap(find.byKey(const Key('settings_usage_limit_apply')));
    await tester.pumpAndSettle();

    expect(gateway.settingsSetCalls.last['usage_limit_usd'], isNull);
    expect(find.byKey(const Key('settings_usage_warning')), findsNothing);
  });

  testWidgets('costs load failure offers «Повторить» and recovers', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      usageError: 'ядро не ответило',
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'costs');
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('settings_usage_error')), findsOneWidget);
    expect(find.byKey(const Key('settings_usage_retry')), findsOneWidget);

    gateway.usageError = null;
    await tester.tap(find.byKey(const Key('settings_usage_retry')));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('settings_usage_error')), findsNothing);
    expect(find.text('Лимит за сессию'), findsOneWidget);
    expect(find.text('Цены для расчёта'), findsOneWidget);
    expect(find.text('Текущая сессия'), findsOneWidget);
  });

  testWidgets('a failed session snapshot offers «Повторить» in its card', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      sessionRows: const <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'stored-1',
          'title': 'Chat',
          'preview': '',
          'started_at': 1700000000,
          'last_active': 1700000100,
          'message_count': 2,
        },
      ],
      usageSnapshot: const <String, dynamic>{
        'available': true,
        'model': 'model-a',
        'input_tokens': 1000,
        'output_tokens': 500,
        'total_tokens': 1500,
        'api_calls': 1,
      },
      usageSnapshotError: 'сессия не ответила',
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'costs');
    await tester.pumpAndSettle();

    expect(
      find.byKey(const Key('settings_usage_snapshot_error')),
      findsOneWidget,
    );
    gateway.usageSnapshotError = null;
    await tester.ensureVisible(
      find.byKey(const Key('settings_usage_snapshot_retry')),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_usage_snapshot_retry')));
    await tester.pumpAndSettle();

    expect(
      find.byKey(const Key('settings_usage_snapshot_error')),
      findsNothing,
    );
    expect(
      tester
          .widget<Text>(
            find.descendant(
              of: find.byKey(const Key('settings_usage_current_input')),
              matching: find.byType(Text),
            ),
          )
          .data,
      '1 000',
    );
  });

  testWidgets('diagnostics shows real core data and copies a secret-free '
      'report', (tester) async {
    final calls = <MethodCall>[];
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(SystemChannels.platform, (call) async {
          calls.add(call);
          return null;
        });
    addTearDown(
      () => TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(SystemChannels.platform, null),
    );

    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['anthropic/claude-sonnet-4.5'],
      coreVersion: '0.21.3',
      profileHome: '/tmp/prism-agent-test/profile',
      logPath: '/tmp/prism-agent-test/gateway-stderr.log',
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'diagnostics');
    await tester.pumpAndSettle();

    expect(
      tester
          .widget<Text>(
            find.byKey(const Key('settings_diagnostics_core_version')),
          )
          .data,
      '0.21.3',
    );
    expect(
      tester
          .widget<SelectableText>(
            find.byKey(const Key('settings_diagnostics_log_path')),
          )
          .data,
      '/tmp/prism-agent-test/gateway-stderr.log',
    );
    expect(
      tester
          .widget<Text>(
            find.byKey(const Key('settings_diagnostics_connection')),
          )
          .data,
      'Подключено',
    );

    await tester.ensureVisible(
      find.byKey(const Key('settings_diagnostics_check')),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_diagnostics_check')));
    await tester.pumpAndSettle();
    await tester.ensureVisible(
      find.byKey(const Key('settings_diagnostics_copy')),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_diagnostics_copy')));
    await tester.pumpAndSettle();

    final clipboard = calls.where((call) => call.method == 'Clipboard.setData');
    expect(clipboard, hasLength(1));
    final report =
        (clipboard.single.arguments as Map<Object?, Object?>)['text']!
            as String;
    expect(report, contains('Prism Agent'));
    expect(report, contains('0.21.3'));
    expect(report, contains('/tmp/prism-agent-test/gateway-stderr.log'));
    expect(report, contains('anthropic'));
    expect(report, isNot(contains('[REDACTED]')));
    expect(report, isNot(contains('api_key')));
    expect(report, isNot(contains('sk-')));
    expect(report, isNot(contains('••••')));
  });

  testWidgets('diagnostics lists journal errors newest first and explains a '
      'tapped code', (tester) async {
    final now = DateTime.now();
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['anthropic/claude-sonnet-4.5'],
      diagnosticsErrors: <Map<String, dynamic>>[
        <String, dynamic>{
          'time':
              now.subtract(const Duration(hours: 2)).millisecondsSinceEpoch /
              1000.0,
          'chat': 'Старый чат',
          'message': 'LLM call failed: 401 invalid api key',
          'code': 'unauthorized',
        },
        <String, dynamic>{
          'time':
              now.subtract(const Duration(minutes: 5)).millisecondsSinceEpoch /
              1000.0,
          'chat': 'Ремонт кухни',
          'message': 'LLM call failed: 500 internal server error',
          'code': 'server_error',
        },
      ],
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'diagnostics');
    await tester.pumpAndSettle();

    expect(gateway.diagnosticsPeriodCalls.first['period'], 'all');
    expect(
      find.byKey(const Key('settings_diagnostics_errors_empty')),
      findsNothing,
    );
    expect(
      find.descendant(
        of: find.byKey(const Key('settings_diagnostics_error_0')),
        matching: find.textContaining('500 internal server error'),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: find.byKey(const Key('settings_diagnostics_error_1')),
        matching: find.textContaining('401 invalid api key'),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: find.byKey(const Key('settings_diagnostics_error_0')),
        matching: find.text('Ремонт кухни'),
      ),
      findsOneWidget,
    );

    // Descriptions start folded; a tapped record opens them and selects its
    // kind, while the other kinds stay unhighlighted.
    expect(find.text('Ключ не принят'), findsNothing);
    await tester.ensureVisible(
      find.byKey(const Key('settings_diagnostics_error_1')),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_diagnostics_error_1')));
    await tester.pumpAndSettle();

    expect(find.text('Ключ не принят'), findsOneWidget);
    expect(find.text('Сбой на стороне провайдера'), findsOneWidget);
    expect(
      find.byKey(const Key('settings_diagnostics_kind_unauthorized')),
      findsOneWidget,
    );
    final highlighted = tester.widget<AnimatedContainer>(
      find
          .descendant(
            of: find.byKey(const Key('settings_diagnostics_kind_unauthorized')),
            matching: find.byType(AnimatedContainer),
          )
          .first,
    );
    expect(
      (highlighted.decoration! as BoxDecoration).color,
      isNot(Colors.transparent),
    );
    final idle = tester.widget<AnimatedContainer>(
      find
          .descendant(
            of: find.byKey(const Key('settings_diagnostics_kind_server_error')),
            matching: find.byType(AnimatedContainer),
          )
          .first,
    );
    expect((idle.decoration! as BoxDecoration).color, Colors.transparent);
  });

  testWidgets('diagnostics filters the journal and shows the empty state', (
    tester,
  ) async {
    final now = DateTime.now();
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['anthropic/claude-sonnet-4.5'],
      diagnosticsErrors: <Map<String, dynamic>>[
        <String, dynamic>{
          'time':
              now.subtract(const Duration(days: 10)).millisecondsSinceEpoch /
              1000.0,
          'chat': 'Архив',
          'message': 'LLM call failed: 429 too many requests',
          'code': 'rate_limit',
        },
      ],
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'diagnostics');
    await tester.pumpAndSettle();

    expect(
      find.byKey(const Key('settings_diagnostics_error_0')),
      findsOneWidget,
    );
    expect(
      find.byKey(const Key('settings_diagnostics_errors_empty')),
      findsNothing,
    );

    await tester.ensureVisible(find.text('За 24 часа'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('За 24 часа'));
    await tester.pumpAndSettle();

    expect(gateway.diagnosticsPeriodCalls.last['period'], 'day');
    expect(
      find.byKey(const Key('settings_diagnostics_errors_empty')),
      findsOneWidget,
    );
    expect(find.text('Ошибок нет'), findsOneWidget);

    await tester.tap(find.text('За 7 дней'));
    await tester.pumpAndSettle();
    expect(gateway.diagnosticsPeriodCalls.last['period'], 'week');
    expect(
      find.byKey(const Key('settings_diagnostics_errors_empty')),
      findsOneWidget,
    );

    await tester.tap(find.text('За всё время'));
    await tester.pumpAndSettle();
    expect(gateway.diagnosticsPeriodCalls.last['period'], 'all');
    expect(
      find.byKey(const Key('settings_diagnostics_error_0')),
      findsOneWidget,
    );
  });

  testWidgets('diagnostics keeps its selection on a second tap of the same '
      'record', (tester) async {
    final now = DateTime.now();
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['anthropic/claude-sonnet-4.5'],
      diagnosticsErrors: <Map<String, dynamic>>[
        <String, dynamic>{
          'time':
              now.subtract(const Duration(minutes: 5)).millisecondsSinceEpoch /
              1000.0,
          'chat': 'Ремонт кухни',
          'message': 'LLM call failed: 401 invalid api key',
          'code': 'unauthorized',
        },
      ],
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'diagnostics');
    await tester.pumpAndSettle();

    await tester.tap(find.byKey(const Key('settings_diagnostics_error_0')));
    await tester.pumpAndSettle();
    expect(find.text('Ключ не принят'), findsOneWidget);

    await tester.ensureVisible(
      find.byKey(const Key('settings_diagnostics_error_0')),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_diagnostics_error_0')));
    await tester.pumpAndSettle();

    expect(tester.takeException(), isNull);
    expect(find.text('Ключ не принят'), findsOneWidget);
    final row = tester.widget<AnimatedContainer>(
      find
          .descendant(
            of: find.byKey(const Key('settings_diagnostics_kind_unauthorized')),
            matching: find.byType(AnimatedContainer),
          )
          .first,
    );
    expect((row.decoration! as BoxDecoration).color, isNot(Colors.transparent));
  });

  testWidgets('diagnostics scrolls a two-hundred entry journal and brings '
      'the tapped description into view', (tester) async {
    final now = DateTime.now();
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['anthropic/claude-sonnet-4.5'],
      diagnosticsErrors: <Map<String, dynamic>>[
        for (var index = 0; index < 200; index++)
          <String, dynamic>{
            'time':
                now.subtract(Duration(minutes: index)).millisecondsSinceEpoch /
                1000.0,
            'chat': 'Чат $index',
            'message': 'LLM call failed: 500 boom $index',
            'code': 'server_error',
          },
      ],
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'diagnostics');
    await tester.pumpAndSettle();

    expect(
      find.byKey(const Key('settings_diagnostics_error_0')),
      findsOneWidget,
    );
    expect(
      find.byKey(const Key('settings_diagnostics_error_199')),
      findsOneWidget,
    );

    await tester.ensureVisible(
      find.byKey(const Key('settings_diagnostics_error_199')),
    );
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    final last = tester.getRect(
      find.byKey(const Key('settings_diagnostics_error_199')),
    );
    expect(last.top, lessThan(820));
    expect(last.bottom, greaterThan(0));

    await tester.ensureVisible(
      find.byKey(const Key('settings_diagnostics_error_0')),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_diagnostics_error_0')));
    await tester.pumpAndSettle();

    expect(tester.takeException(), isNull);
    expect(find.text('Сбой на стороне провайдера'), findsOneWidget);
    final section = tester.getRect(
      find.byKey(const Key('settings_diagnostics_kinds_section')),
    );
    expect(section.top, greaterThanOrEqualTo(0));
    expect(section.top, lessThan(820));
  });

  testWidgets('diagnostics check reports every point and copies a secret-free '
      'report', (tester) async {
    final calls = <MethodCall>[];
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(SystemChannels.platform, (call) async {
          calls.add(call);
          return null;
        });
    addTearDown(
      () => TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(SystemChannels.platform, null),
    );

    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['anthropic/claude-sonnet-4.5'],
      coreVersion: '0.21.3',
      profileHome: '/tmp/prism-agent-test/profile',
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'diagnostics');
    await tester.pumpAndSettle();

    expect(
      find.byKey(const Key('settings_diagnostics_check_all_waiting')),
      findsOneWidget,
    );
    await tester.ensureVisible(
      find.byKey(const Key('settings_diagnostics_check_all')),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_diagnostics_check_all')));
    await tester.pumpAndSettle();

    expect(gateway.diagnosticsCheckCalls, 1);
    expect(
      find.byKey(const Key('settings_diagnostics_check_results')),
      findsOneWidget,
    );
    expect(find.text('Prism Core: В порядке'), findsOneWidget);
    expect(find.text('Папка данных: В порядке'), findsOneWidget);
    expect(find.text('Ключ активного провайдера: В порядке'), findsOneWidget);
    expect(find.textContaining('Всё в порядке: 3 из 3'), findsOneWidget);

    await tester.ensureVisible(
      find.byKey(const Key('settings_diagnostics_check_copy')),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_diagnostics_check_copy')));
    await tester.pumpAndSettle();

    final clipboard = calls.where((call) => call.method == 'Clipboard.setData');
    expect(clipboard, hasLength(1));
    final report =
        (clipboard.single.arguments as Map<Object?, Object?>)['text']!
            as String;
    expect(report, contains('Проверка Prism:'));
    expect(report, contains('Prism Core: В порядке'));
    expect(report, contains('/tmp/prism-agent-test/profile'));
    expect(report, contains('Пройдено проверок: 3 / 3'));
    expect(report, isNot(contains('sk-')));
    expect(report, isNot(contains('api_key')));
    expect(report, isNot(contains('••••')));
  });

  testWidgets('diagnostics check shows a refusal instead of a green summary', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['anthropic/claude-sonnet-4.5'],
      providerAuthenticated: false,
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'diagnostics');
    await tester.pumpAndSettle();

    await tester.ensureVisible(
      find.byKey(const Key('settings_diagnostics_check_all')),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_diagnostics_check_all')));
    await tester.pumpAndSettle();

    expect(find.textContaining('Есть отказ: пройдено 2 из 3'), findsOneWidget);
    expect(find.text('Ключ активного провайдера: Ошибка'), findsOneWidget);
    expect(find.textContaining('Всё в порядке'), findsNothing);
  });

  testWidgets('diagnostics says the core cannot read the journal instead of '
      'showing an empty list', (tester) async {
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['anthropic/claude-sonnet-4.5'],
      diagnosticsMissing: true,
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'diagnostics');
    await tester.pumpAndSettle();

    expect(
      find.byKey(const Key('settings_diagnostics_errors_error')),
      findsOneWidget,
    );
    expect(
      find.text('Это ядро не умеет читать журнал ошибок.'),
      findsOneWidget,
    );
    expect(
      find.byKey(const Key('settings_diagnostics_errors_empty')),
      findsNothing,
    );
  });

  testWidgets('Prism Core shows version, route, level, profile and RPC list', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['anthropic/claude-sonnet-4.5'],
      coreVersion: '0.21.3',
      profileHome: '/tmp/prism-agent-test/profile',
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'core');
    await tester.pumpAndSettle();

    expect(
      tester.widget<Text>(find.byKey(const Key('settings_core_version'))).data,
      '0.21.3',
    );
    expect(
      tester.widget<Text>(find.byKey(const Key('settings_core_provider'))).data,
      'anthropic',
    );
    expect(
      tester.widget<Text>(find.byKey(const Key('settings_core_model'))).data,
      'anthropic/claude-sonnet-4.5',
    );
    expect(
      tester.widget<Text>(find.byKey(const Key('settings_core_level'))).data,
      'средний',
    );
    expect(
      tester
          .widget<SelectableText>(
            find.byKey(const Key('settings_core_profile')),
          )
          .data,
      '/tmp/prism-agent-test/profile',
    );
    expect(
      tester
          .widget<Text>(find.byKey(const Key('settings_core_rpc_count')))
          .data,
      '20',
    );
    final rpc = find.byKey(const Key('settings_core_rpc_list'));
    expect(rpc, findsOneWidget);
    expect(
      find.descendant(of: rpc, matching: find.text('prism.memory.snapshot')),
      findsOneWidget,
    );
    expect(
      find.descendant(of: rpc, matching: find.text('prism.usage.get')),
      findsOneWidget,
    );
    expect(
      find.descendant(of: rpc, matching: find.text('prism.settings.get')),
      findsOneWidget,
    );
  });

  testWidgets('Prism Core reads the route from settings.get, not about.get', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'claude-sonnet-4.5',
      provider: 'commandcode',
      modelIds: const <String>['claude-sonnet-4.5'],
      aboutProvider: 'zai',
      aboutModel: 'z-ai/glm-5.3',
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'core');
    await tester.pumpAndSettle();

    // `prism.about.get` still names the stale zai pair; the card must paint
    // the route `prism.settings.get` reports for the saved key instead.
    expect(_textByKey(tester, 'settings_core_provider'), 'commandcode');
    expect(_textByKey(tester, 'settings_core_model'), 'claude-sonnet-4.5');
    expect(find.text('zai'), findsNothing);
    expect(find.text('z-ai/glm-5.3'), findsNothing);
  });

  testWidgets('Prism Core says the key is missing instead of a foreign route', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'z-ai/glm-5.3',
      provider: 'zai',
      modelIds: const <String>['z-ai/glm-5.3'],
      providerAuthenticated: false,
      aboutProvider: 'zai',
      aboutModel: 'z-ai/glm-5.3',
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'core');
    await tester.pumpAndSettle();

    expect(_textByKey(tester, 'settings_core_provider'), 'ключ не задан');
    expect(_textByKey(tester, 'settings_core_model'), '—');
    expect(find.byKey(const Key('settings_core_no_key')), findsOneWidget);
  });

  testWidgets('Prism Core «Проверить» makes a real check and times it', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['claude-sonnet-4.5'],
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'core');
    await tester.pumpAndSettle();

    final checksBefore = gateway.capabilitiesCalls;
    await tester.tap(find.byKey(const Key('settings_core_check')));
    await tester.pumpAndSettle();

    expect(gateway.capabilitiesCalls, checksBefore + 1);
    expect(_textByKey(tester, 'settings_core_connection'), 'Подключено');
    expect(
      _textByKey(tester, 'settings_core_check_ms'),
      startsWith('Ответ за '),
    );
    expect(find.byKey(const Key('settings_core_check_error')), findsNothing);
  });

  testWidgets('Prism Core «Проверить» shows the refusal reason', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'claude-sonnet-4.5',
      provider: 'anthropic',
      modelIds: const <String>['claude-sonnet-4.5'],
      capabilitiesError: 'Ядро не ответило на gateway.capabilities',
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'core');
    await tester.pumpAndSettle();

    final checksBefore = gateway.capabilitiesCalls;
    await tester.tap(find.byKey(const Key('settings_core_check')));
    await tester.pumpAndSettle();

    expect(gateway.capabilitiesCalls, checksBefore + 1);
    expect(_textByKey(tester, 'settings_core_connection'), 'Нет связи');
    expect(
      _valueByKey(tester, 'settings_core_check_error'),
      'Ядро не ответило на gateway.capabilities',
    );
    expect(find.byKey(const Key('settings_core_check_ms')), findsNothing);
  });

  testWidgets('Prism Core counter shows the session cost and requests', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      sessionRows: const <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'stored-1',
          'title': 'Chat',
          'preview': '',
          'started_at': 1700000000,
          'last_active': 1700000100,
          'message_count': 2,
        },
      ],
      usageSnapshot: const <String, dynamic>{
        'available': true,
        'model': 'model-a',
        'input_tokens': 1000,
        'output_tokens': 500,
        'total_tokens': 1500,
        'api_calls': 3,
        'estimated_cost_usd': 0.0123,
        'cost_status': 'estimated',
        'cost_source': 'provider_rate',
      },
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'core');
    await tester.pumpAndSettle();

    expect(_valueByKey(tester, 'settings_core_usage_cost'), r'$0.0123');
    expect(_valueByKey(tester, 'settings_core_usage_requests'), '3');
    expect(find.byKey(const Key('settings_core_usage_missing')), findsNothing);

    final callsBefore = gateway.usageSnapshotCalls.length;
    await tester.ensureVisible(
      find.byKey(const Key('settings_core_usage_refresh')),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_core_usage_refresh')));
    await tester.pumpAndSettle();
    expect(gateway.usageSnapshotCalls.length, callsBefore + 1);
  });

  testWidgets('Prism Core lists core methods and searches them', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      rpcMethods: const <String>[
        'prism.about.get',
        'prism.settings.get',
        'prism.usage.get',
        'prism.rpc.list',
        'prism.execute',
      ],
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'core');
    await tester.pumpAndSettle();

    expect(_textByKey(tester, 'settings_core_rpc_count'), '5');
    expect(find.text('prism.about.get'), findsOneWidget);
    expect(find.text('prism.execute'), findsOneWidget);

    await tester.enterText(
      find.descendant(
        of: find.byKey(const Key('settings_core_methods_search')),
        matching: find.byType(TextField),
      ),
      'usage',
    );
    await tester.pumpAndSettle();

    expect(find.text('prism.usage.get'), findsOneWidget);
    expect(find.text('prism.about.get'), findsNothing);
    expect(find.text('prism.settings.get'), findsNothing);

    await tester.enterText(
      find.descendant(
        of: find.byKey(const Key('settings_core_methods_search')),
        matching: find.byType(TextField),
      ),
      'zzz',
    );
    await tester.pumpAndSettle();

    expect(
      find.byKey(const Key('settings_core_methods_empty')),
      findsOneWidget,
    );
    expect(find.byKey(const Key('settings_core_rpc_list')), findsNothing);
  });

  testWidgets('Prism Core reports a missing method list and retries', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      rpcError: 'Ядро не отдало список методов',
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'core');
    await tester.pumpAndSettle();

    expect(
      _valueByKey(tester, 'settings_core_rpc_error'),
      'Ядро не отдало список методов',
    );
    expect(_textByKey(tester, 'settings_core_rpc_count'), '0');
    expect(find.byKey(const Key('settings_core_rpc_retry')), findsOneWidget);

    gateway.rpcError = null;
    await tester.ensureVisible(
      find.byKey(const Key('settings_core_rpc_retry')),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_core_rpc_retry')));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('settings_core_rpc_error')), findsNothing);
    expect(_textByKey(tester, 'settings_core_rpc_count'), '20');
    expect(find.text('prism.usage.get'), findsOneWidget);
  });

  testWidgets('Prism Core reports a failed about read honestly', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      aboutError: 'Ядро не ответило',
    );
    await _pumpApp(tester, gateway: gateway);
    await _openSettings(tester);
    await _openSection(tester, 'core');
    await tester.pumpAndSettle();

    expect(_valueByKey(tester, 'settings_core_error'), 'Ядро не ответило');
    expect(_textByKey(tester, 'settings_core_version'), 'не сообщена');
  });
}

/// Completes a chord recording the test started.
///
/// The recorder swallows the first key once capture is on. The tap is followed
/// by `pumpAndSettle` (not a single `pump()`), and the letter is pressed twice
/// with Option held on purpose: under the widget-tester injector the modifier's
/// «pressed» flag did not reliably reach `HardwareKeyboard`, so the first
/// Windows run recorded ⌥K without ⌘. macOS records the chord on the first
/// press and refuses the second as a duplicate, so one path serves both.
Future<void> _recordWithAltCommandK(WidgetTester tester) async {
  await tester.tap(find.byKey(const Key('settings_hotkey_recorder')));
  await tester.pumpAndSettle();
  for (var press = 0; press < 2; press++) {
    // Hold caught live: whatever the runner pressed lazily, a real keyboard
    // also holds Option with the letter, and the recorder reads the held set.
    await tester.sendKeyDownEvent(LogicalKeyboardKey.altLeft);
    await pressCommandKey(tester, LogicalKeyboardKey.keyK);
    await tester.sendKeyUpEvent(LogicalKeyboardKey.altLeft);
    await tester.pumpAndSettle();
  }
}

/// Scriptable runner for the settings block. Mirrors the native rule that a
/// refused chord leaves the previous registration in place.
/// Presses the platform's Command key (⌘ on macOS, Ctrl elsewhere) plus [key].
///
/// The recorder stores the physical modifiers it saw, so a test that
/// presses Meta on Linux would record a chord the real keyboard cannot make
/// there. The platform probe keeps these tests honest on every host.
Future<void> _pressPrimaryModifierPlus(
  WidgetTester tester,
  LogicalKeyboardKey key,
) async {
  final modifier = commandModifier;
  await tester.sendKeyDownEvent(modifier);
  await tester.sendKeyDownEvent(key);
  await tester.sendKeyUpEvent(key);
  await tester.sendKeyUpEvent(modifier);
}

class _FakeHotKeyBridge implements PrismHotKeyBridge {
  PrismHotKeySpec? active;
  final Set<PrismHotKeySpec> taken = <PrismHotKeySpec>{};
  int registerCalls = 0;
  int unregisterCalls = 0;
  final List<bool> captureCalls = <bool>[];
  VoidCallback? _onActivated;

  @override
  set onActivated(VoidCallback? callback) => _onActivated = callback;

  void fire() => _onActivated?.call();

  @override
  Future<PrismHotKeyRegistration> register(PrismHotKeySpec spec) async {
    registerCalls++;
    if (taken.contains(spec)) {
      return PrismHotKeyRegistration(
        ok: false,
        registered: active != null,
        spec: active,
        error: 'hotkey_taken',
      );
    }
    active = spec;
    return PrismHotKeyRegistration(ok: true, registered: true, spec: spec);
  }

  @override
  Future<void> unregister() async {
    unregisterCalls++;
    active = null;
  }

  @override
  Future<PrismHotKeyRegistration> status() async {
    return PrismHotKeyRegistration(
      ok: true,
      registered: active != null,
      spec: active,
    );
  }

  @override
  Future<bool> setMenuCapture(bool active) async {
    captureCalls.add(active);
    return true;
  }

  @override
  void dispose() {}
}
