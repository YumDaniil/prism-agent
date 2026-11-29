import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/core/gateway_client.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/markdown/markdown_body.dart';
import 'package:prism_agent/ui/theme.dart';
import 'package:prism_agent/ui/widgets/chat_header.dart';
import 'package:prism_agent/ui/widgets/command_center.dart';
import 'package:prism_agent/ui/widgets/composer.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';
import 'support/platform_keys.dart';

/// Returns the Text inside a PrismText addressed by its public key.
Text _textOf(WidgetTester tester, Finder finder) {
  return tester.widget<Text>(
    find.descendant(of: finder, matching: find.byType(Text)).first,
  );
}

/// The live scroll position of the transcript, for auto-scroll assertions.
ScrollPosition _scrollPosition(WidgetTester tester) {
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

Future<void> _pumpApp(WidgetTester tester, ChatController controller) async {
  // A maximised desktop window: 0.1.11.7 gave the workspace the whole width,
  // so the chrome (composer, header actions) has to fit at a real size.
  tester.view.physicalSize = const Size(1280, 1100);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    MaterialApp(
      theme: buildPrismTheme(),
      home: ChatScreen(controller: controller),
    ),
  );
}

Future<void> _pressComposerShortcut(
  WidgetTester tester,
  LogicalKeyboardKey key, {
  bool meta = false,
  bool control = false,
  bool shift = false,
}) async {
  if (meta) {
    await tester.sendKeyDownEvent(commandModifier);
  }
  if (control) {
    await tester.sendKeyDownEvent(LogicalKeyboardKey.controlLeft);
  }
  if (shift) {
    await tester.sendKeyDownEvent(LogicalKeyboardKey.shiftLeft);
  }
  await tester.sendKeyEvent(key);
  if (shift) {
    await tester.sendKeyUpEvent(LogicalKeyboardKey.shiftLeft);
  }
  if (control) {
    await tester.sendKeyUpEvent(LogicalKeyboardKey.controlLeft);
  }
  if (meta) {
    await tester.sendKeyUpEvent(commandModifier);
  }
  await tester.pump();
}

void main() {
  testWidgets('workspace matches the reference structure', (tester) async {
    final controller = ChatController(
      gateway: FakeGateway(modelIds: ['model-a', 'model-b', 'model-c']),
    );
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    await tester.pumpAndSettle();

    // The chat panel floats over the workspace (0.1.11.7): it opens from the
    // header and takes no width from the transcript or composer.
    await openChatPanel(tester);
    // Sidebar: fixed 268, brand, new chat, search, section and bottom links.
    expect(find.byKey(const Key('chat_sidebar')), findsOneWidget);
    expect(tester.getSize(find.byKey(const Key('chat_sidebar'))).width, 268);
    expect(find.byKey(const Key('sidebar_logo')), findsOneWidget);
    expect(find.text('Prism'), findsOneWidget);
    expect(find.text('рабочее пространство'), findsOneWidget);
    // «Новый чат» in the panel, and the same words as the draft header title.
    expect(find.text('Новый чат'), findsNWidgets(2));
    expect(find.byKey(const Key('sidebar_search')), findsOneWidget);
    expect(find.text('Поиск по чатам и сообщениям…'), findsOneWidget);
    expect(find.text('⌘F'), findsOneWidget);
    expect(find.text('ЧАТЫ'), findsOneWidget);
    expect(find.text('Командный центр'), findsOneWidget);
    expect(find.text('Настройки'), findsOneWidget);

    final searchBox = tester.widget<Container>(
      find
          .ancestor(
            of: find.byKey(const Key('sidebar_search')),
            matching: find.byType(Container),
          )
          .first,
    );
    expect(
      ((searchBox.decoration! as BoxDecoration).borderRadius! as BorderRadius)
          .topLeft
          .x,
      6,
    );
    expect(
      tester
          .getSize(
            find
                .ancestor(
                  of: find.byKey(const Key('sidebar_search')),
                  matching: find.byType(Container),
                )
                .first,
          )
          .height,
      33,
    );
    expect(tester.getSize(find.byKey(const Key('new_chat_button'))).height, 36);

    // Header: 72 px, 16 semibold title, mode chip, honest key/core statuses.
    expect(tester.getSize(find.byType(PrismChatHeader)).height, 72);
    final title = _textOf(tester, find.byKey(const Key('chat_title')));
    expect(title.style?.fontSize, 16);
    expect(title.style?.fontWeight, FontWeight.w600);
    expect(title.style?.letterSpacing, -0.25);
    // The chip label is the core's own `label` from `prism.capabilities.list`
    // (`Универсальный` in the fake), never a client-side preset name.
    expect(
      find.descendant(
        of: find.byKey(const Key('mode_chip')),
        matching: find.text('Универсальный'),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: find.byKey(const Key('mode_chip')),
        matching: find.text(' · Prism Core'),
      ),
      findsOneWidget,
    );
    expect(find.text('Ключ есть · моделей: 3'), findsOneWidget);
    expect(find.text('Core подключен'), findsOneWidget);

    // Empty chat: one accent wordmark, no square "P" logo.
    final emptyTitle = _textOf(
      tester,
      find.byKey(const Key('empty_chat_title')),
    );
    expect(emptyTitle.data, ChatScreen.emptyTitle);
    // The wordmark is sized from the window it is centred in (LayoutBuilder,
    // 5.8 % of the available width), so 1280 reads ~74 and 1012 ~59.
    expect(emptyTitle.style?.fontSize, closeTo(1280 * 0.058, 0.01));
    expect(emptyTitle.style?.fontWeight, FontWeight.w500);
    expect(emptyTitle.style?.letterSpacing, closeTo(1280 * 0.0093, 0.01));
    expect(emptyTitle.style?.color, PrismColors.neutralAccent);
    expect(
      find.text('Спросите Prism о чём угодно — ответ появится здесь.'),
      findsNothing,
    );

    // Composer: composerSurface, 8 radius, plus on the left, chips and a
    // 22 px round send button.
    final composer = tester.widget<Container>(
      find.byKey(const Key('composer_container')),
    );
    final decoration = composer.decoration! as BoxDecoration;
    expect(decoration.color, PrismColors.composerSurface);
    expect((decoration.borderRadius! as BorderRadius).topLeft.x, 8);
    expect(find.byKey(const Key('composer_attach')), findsOneWidget);
    expect(find.byKey(const Key('composer_model_chip')), findsOneWidget);
    expect(find.byKey(const Key('composer_level_chip')), findsOneWidget);
    // The chip is the reference's 30 pt control (Views.swift:2182, 2970).
    expect(
      tester.getSize(find.byKey(const Key('composer_model_chip'))).height,
      30,
    );
    expect(
      tester.getSize(find.byKey(const Key('composer_level_chip'))).height,
      30,
    );
    final level = tester.widget<Text>(find.text('med'));
    expect(level.style?.fontSize, 10);
    expect(level.style?.fontWeight, FontWeight.w500);
    expect(tester.getSize(find.byKey(const Key('send_message'))).width, 22);

    // No avatars, no user glyphs: labels are text only.
    expect(find.byType(CircleAvatar), findsNothing);
    expect(find.byIcon(Icons.person), findsNothing);
    expect(find.byIcon(Icons.person_outline), findsNothing);
  });

  testWidgets('the chat panel lists a selected chat row and floats over the '
      'workspace', (tester) async {
    final gateway = FakeGateway(
      modelIds: const <String>['model-a'],
      sessionRows: <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'chat-1',
          'title': 'Сохранённый чат',
          'preview': 'Ответ ядра',
          'started_at': 1.7e9,
          'last_active': 1.7e9,
          'message_count': 2,
          'source': 'prism',
        },
      ],
    );
    final controller = ChatController(gateway: gateway);
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    await tester.pumpAndSettle();
    controller.selectChat('stored-chat-1');
    await tester.pumpAndSettle();

    await openChatPanel(tester);

    // The panel takes no width from the workspace: the composer keeps the
    // full window width while the panel is open (0.1.11.7).
    final composer = tester.getSize(find.byType(PrismComposer));
    expect(composer.width, greaterThanOrEqualTo(1280 - 40));

    final selectedTile = tester.widget<Container>(
      find
          .descendant(
            of: find.byKey(const Key('session_tile_stored-chat-1')),
            matching: find.byType(Container),
          )
          .first,
    );
    final selectedDecoration = selectedTile.decoration! as BoxDecoration;
    expect(
      selectedDecoration.color,
      PrismColors.neutralAccent.withValues(alpha: 0.11),
    );
    expect((selectedDecoration.borderRadius! as BorderRadius).topLeft.x, 6);
    expect(
      selectedDecoration.border,
      Border.all(color: PrismColors.neutralAccent.withValues(alpha: 0.13)),
    );
  });

  testWidgets('header reports key, model count and core status', (
    tester,
  ) async {
    final controller = ChatController(
      gateway: FakeGateway(modelIds: ['model-a', 'model-b', 'model-c']),
    );
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    if (find.byKey(const Key('sidebar_close')).evaluate().isNotEmpty) {
      await tester.tap(find.byKey(const Key('sidebar_close')));
      await tester.pumpAndSettle();
    }
    await tester.pumpAndSettle();

    final keyStatus = _textOf(tester, find.byKey(const Key('key_status')));
    expect(keyStatus.data, 'Ключ есть · моделей: 3');
    expect(keyStatus.style?.fontSize, 9);
    expect(keyStatus.style?.color, PrismColors.muted);
    expect(find.text('Core подключен'), findsOneWidget);

    final dot = tester.widget<Container>(
      find.byKey(const Key('core_status_dot')),
    );
    expect((dot.decoration! as BoxDecoration).color, PrismColors.success);
    expect(find.byKey(const Key('debug_button')), findsOneWidget);
  });

  testWidgets('header omits the model count the core did not report', (
    tester,
  ) async {
    final controller = ChatController(gateway: FakeGateway());
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    await tester.pumpAndSettle();

    expect(find.text('Ключ есть'), findsOneWidget);
    expect(find.textContaining('моделей'), findsNothing);
  });

  testWidgets('sidebar search filters the local thread list', (tester) async {
    final controller = ChatController(
      gateway: FakeGateway(),
      autoConnect: false,
    );
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    controller.activeSession.messages.add(
      ChatMessage(role: ChatRole.user, text: 'Первый чат'),
    );
    controller.newChat();
    await tester.pumpAndSettle();
    await openChatPanel(tester);
    await tester.pumpAndSettle();

    // Both chats are local drafts here (the fake core stores none), so they
    // are tabs, not sidebar rows (0.1.11.7): a draft becomes a chat row only
    // when its first message created a core session.
    expect(find.byKey(const Key('session_tile_local-0')), findsNothing);
    expect(find.byKey(const Key('session_tile_local-1')), findsNothing);
    expect(controller.chatListSessions, isEmpty);

    await openChatPanel(tester);
    await tester.enterText(find.byKey(const Key('sidebar_search')), 'ничего');
    await tester.pump(const Duration(milliseconds: 300));
    await tester.pumpAndSettle();

    expect(find.text('Ничего не найдено'), findsOneWidget);
    expect(find.byKey(const Key('session_tile_local-0')), findsNothing);
  });

  testWidgets('empty chat has no extra invitation copy', (tester) async {
    final controller = ChatController(
      gateway: FakeGateway(),
      autoConnect: false,
    );
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    if (find.byKey(const Key('sidebar_close')).evaluate().isNotEmpty) {
      await tester.tap(find.byKey(const Key('sidebar_close')));
      await tester.pumpAndSettle();
    }

    expect(find.byKey(const Key('empty_chat_title')), findsOneWidget);
    expect(controller.activeSession.messages, isEmpty);
  });

  testWidgets('sending adds the user turn and the streamed answer', (
    tester,
  ) async {
    final gateway = FakeGateway();
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    if (find.byKey(const Key('sidebar_close')).evaluate().isNotEmpty) {
      await tester.tap(find.byKey(const Key('sidebar_close')));
      await tester.pumpAndSettle();
    }

    await tester.enterText(
      find.byKey(const Key('composer_input')),
      'Привет, Prism',
    );
    await tester.pump();
    expect(find.byKey(const Key('chat_sidebar')), findsNothing);
    await tester.tap(find.byKey(const Key('send_message')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));

    expect(find.byKey(const Key('empty_chat_title')), findsNothing);
    expect(controller.activeSession.messages.first.role, ChatRole.user);
    expect(controller.activeSession.messages.first.text, 'Привет, Prism');
    expect(gateway.executeCalls, 1);

    final selectableTexts = tester
        .widgetList<SelectableText>(find.byType(SelectableText))
        .map((widget) => widget.data)
        .toList();
    expect(selectableTexts, contains('Привет, Prism'));
    final answer = tester.widget<MarkdownBody>(
      find.byKey(const Key('assistant_message_text')),
    );
    expect(answer.source, 'Ответ ядра');
  });

  testWidgets('messages use labels, one user block and a quiet footer', (
    tester,
  ) async {
    final controller = ChatController(
      gateway: FakeGateway(),
      autoConnect: false,
    );
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    if (find.byKey(const Key('sidebar_close')).evaluate().isNotEmpty) {
      await tester.tap(find.byKey(const Key('sidebar_close')));
      await tester.pumpAndSettle();
    }

    // The launch opens the chat panel over the workspace (showSidebarOnLaunch);
    // close it so the workspace, not the barrier, takes the taps.
    if (find.byKey(const Key('sidebar_close')).evaluate().isNotEmpty) {
      await tester.tap(find.byKey(const Key('sidebar_close')));
      await tester.pumpAndSettle();
    }
    await tester.enterText(
      find.byKey(const Key('composer_input')),
      'Привет, Prism',
    );
    await tester.pump();
    await tester.tap(find.byKey(const Key('send_message')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));

    expect(find.text('Вы'), findsOneWidget);
    // The «Prism» assistant label. The panel's brand is not on screen.
    expect(find.text('Prism'), findsOneWidget);
    expect(find.byKey(const Key('user_message_block')), findsOneWidget);
    expect(find.byKey(const Key('assistant_message_text')), findsOneWidget);
    expect(find.byKey(const Key('user_message_text')), findsOneWidget);
    expect(find.byKey(const Key('assistant_error_text')), findsNothing);
    expect(find.byType(CircleAvatar), findsNothing);

    final block = tester.widget<Container>(
      find.byKey(const Key('user_message_block')),
    );
    final blockDecoration = block.decoration! as BoxDecoration;
    expect(blockDecoration.color, PrismColors.subtleFill);
    expect((blockDecoration.borderRadius! as BorderRadius).topLeft.x, 8);

    // Labels: 10 semibold, muted.
    final label = tester.widget<Text>(find.text('Вы'));
    expect(label.style?.fontSize, 10);
    expect(label.style?.fontWeight, FontWeight.w600);
    expect(label.style?.color, PrismColors.muted);

    // Body: the assistant answer goes through the markdown renderer at the
    // configured 13 pt; the user turn keeps the plain selectable style.
    final body = tester.widget<MarkdownBody>(
      find.byKey(const Key('assistant_message_text')),
    );
    expect(body.fontSize, 13);
    final userText = tester.widget<SelectableText>(
      find.byKey(const Key('user_message_text')),
    );
    expect(userText.style?.fontSize, 13);
    expect(userText.style?.height, 1.45);
    expect(
      find.ancestor(
        of: find.byKey(const Key('assistant_message_text')),
        matching: find.byKey(const Key('user_message_block')),
      ),
      findsNothing,
    );

    // Time is 9 pt monospaced, as in the reference footer.
    expect(find.byKey(const Key('message_time')), findsNWidgets(2));
    final time = _textOf(tester, find.byKey(const Key('message_time')).first);
    expect(time.style?.fontSize, 9);
    expect(time.style?.fontFamily, 'SF Mono');
    expect(time.style?.color, PrismColors.dim);
  });

  testWidgets('a provider error is shown as an error, not as an answer', (
    tester,
  ) async {
    final controller = ChatController(
      gateway: FakeGateway(providerMissing: true),
      autoConnect: false,
    );
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    if (find.byKey(const Key('sidebar_close')).evaluate().isNotEmpty) {
      await tester.tap(find.byKey(const Key('sidebar_close')));
      await tester.pumpAndSettle();
    }

    await tester.enterText(find.byKey(const Key('composer_input')), 'Ответь');
    await tester.pump();
    await tester.tap(find.byKey(const Key('send_message')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));

    final error = tester.widget<SelectableText>(
      find.byKey(const Key('assistant_error_text')),
    );
    expect(error.style?.color, PrismColors.danger);
    expect(error.data, contains('provider'));
    expect(find.byKey(const Key('user_message_block')), findsOneWidget);
  });

  testWidgets('enter sends, shift+enter inserts a newline', (tester) async {
    final gateway = FakeGateway();
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    if (find.byKey(const Key('sidebar_close')).evaluate().isNotEmpty) {
      await tester.tap(find.byKey(const Key('sidebar_close')));
      await tester.pumpAndSettle();
    }

    final field = tester.widget<TextField>(
      find.byKey(const Key('composer_input')),
    );
    expect(field.maxLines, 4);
    expect(field.textInputAction, TextInputAction.newline);

    await tester.tap(find.byKey(const Key('composer_input')));
    await tester.pump();
    await tester.enterText(find.byKey(const Key('composer_input')), 'Первая');
    await tester.pump();

    // Shift+Enter is a line break, never a send.
    await _pressComposerShortcut(tester, LogicalKeyboardKey.enter, shift: true);
    expect(gateway.executeCalls, 0);
    expect(field.controller?.text, 'Первая\n');

    await tester.enterText(
      find.byKey(const Key('composer_input')),
      'Вторая строка',
    );
    await tester.pump();
    await _pressComposerShortcut(tester, LogicalKeyboardKey.enter);
    expect(gateway.executeCalls, 1);
    expect(field.controller?.text, isEmpty);
  });

  testWidgets('ctrl+enter and command+enter still send', (tester) async {
    final gateway = FakeGateway();
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    if (find.byKey(const Key('sidebar_close')).evaluate().isNotEmpty) {
      await tester.tap(find.byKey(const Key('sidebar_close')));
      await tester.pumpAndSettle();
    }

    await tester.tap(find.byKey(const Key('composer_input')));
    await tester.pump();
    await tester.enterText(find.byKey(const Key('composer_input')), 'Первый');
    await tester.pump();
    await _pressComposerShortcut(
      tester,
      LogicalKeyboardKey.enter,
      control: true,
    );
    expect(gateway.executeCalls, 1);

    await tester.enterText(find.byKey(const Key('composer_input')), 'Второй');
    await tester.pump();
    await _pressComposerShortcut(tester, LogicalKeyboardKey.enter, meta: true);
    expect(gateway.executeCalls, 2);
  });

  testWidgets('an active IME composition blocks Enter', (tester) async {
    final gateway = FakeGateway();
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    if (find.byKey(const Key('sidebar_close')).evaluate().isNotEmpty) {
      await tester.tap(find.byKey(const Key('sidebar_close')));
      await tester.pumpAndSettle();
    }

    final field = tester.widget<TextField>(
      find.byKey(const Key('composer_input')),
    );
    await tester.tap(find.byKey(const Key('composer_input')));
    await tester.pump();
    // Pinyin still being composed: Enter belongs to the IME, not to Prism.
    field.controller!.value = const TextEditingValue(
      text: 'nihao',
      selection: TextSelection.collapsed(offset: 5),
      composing: TextRange(start: 0, end: 5),
    );
    await tester.pump();

    await _pressComposerShortcut(tester, LogicalKeyboardKey.enter);
    expect(gateway.executeCalls, 0);
    expect(field.controller?.text, 'nihao');

    // Once the IME commits, the same Enter submits.
    field.controller!.value = const TextEditingValue(
      text: '你好',
      selection: TextSelection.collapsed(offset: 2),
    );
    await tester.pump();
    await _pressComposerShortcut(tester, LogicalKeyboardKey.enter);
    expect(gateway.executeCalls, 1);
  });

  testWidgets('send button uses the accent colour when enabled', (
    tester,
  ) async {
    final controller = ChatController(
      gateway: FakeGateway(),
      autoConnect: false,
    );
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    if (find.byKey(const Key('sidebar_close')).evaluate().isNotEmpty) {
      await tester.tap(find.byKey(const Key('sidebar_close')));
      await tester.pumpAndSettle();
    }

    await tester.enterText(find.byKey(const Key('composer_input')), 'Текст');
    await tester.pump();

    final button = tester.widget<AnimatedContainer>(
      find.descendant(
        of: find.byKey(const Key('send_message')),
        matching: find.byType(AnimatedContainer),
      ),
    );
    final decoration = button.decoration! as BoxDecoration;
    expect(decoration.color, PrismColors.neutralAccent);
    expect(decoration.shape, BoxShape.circle);
    expect(
      tester.getSize(find.byKey(const Key('send_message'))),
      const Size(22, 22),
    );
  });

  testWidgets('new chat creates a fresh local thread', (tester) async {
    final controller = ChatController(
      gateway: FakeGateway(),
      autoConnect: false,
    );
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    controller.activeSession.messages.add(
      ChatMessage(role: ChatRole.user, text: 'Первый чат'),
    );

    await tester.tap(find.byKey(const Key('new_chat_button')));
    await tester.pump();

    expect(controller.sessions, hasLength(2));
    expect(controller.activeSession.messages, isEmpty);
    expect(find.byKey(const Key('empty_chat_title')), findsOneWidget);
  });

  testWidgets('tool activity is a collapsed bordered card', (tester) async {
    final controller = ChatController(
      gateway: FakeGateway(),
      autoConnect: false,
    );
    addTearDown(controller.dispose);
    controller.activeSession.messages.add(
      ChatMessage(
        role: ChatRole.assistant,
        text: 'Готово.',
        createdAt: DateTime(2026, 11, 18, 10, 30),
      )..toolNotes.addAll(<String>['▶ read_file', '✓ read_file: ok']),
    );

    await _pumpApp(tester, controller);
    await tester.pump();
    if (find.byKey(const Key('sidebar_close')).evaluate().isNotEmpty) {
      await tester.tap(find.byKey(const Key('sidebar_close')));
      await tester.pumpAndSettle();
    }

    final card = tester.widget<Container>(
      find.byKey(const Key('process_card')),
    );
    final decoration = card.decoration! as BoxDecoration;
    expect(
      decoration.color,
      PrismColors.neutralAccent.withValues(alpha: 0.035),
    );
    expect((decoration.borderRadius! as BorderRadius).topLeft.x, 7);
    expect(
      decoration.border,
      Border.all(color: PrismColors.neutralAccent.withValues(alpha: 0.13)),
    );
    expect(find.text('Инструменты · 2'), findsOneWidget);
    expect(find.text('✓ read_file: ok'), findsNothing);

    await tester.tap(find.text('Инструменты · 2'));
    await tester.pumpAndSettle();
    expect(find.text('✓ read_file: ok'), findsOneWidget);
  });

  testWidgets('conversation survives a narrow window', (tester) async {
    final controller = ChatController(
      gateway: FakeGateway(),
      autoConnect: false,
    );
    addTearDown(controller.dispose);
    controller.activeSession.messages.addAll(<ChatMessage>[
      ChatMessage(
        role: ChatRole.user,
        text:
            'Длинный вопрос пользователя, который должен переноситься по '
            'строкам, а не вылезать за край узкого окна.',
      ),
      ChatMessage(
        role: ChatRole.assistant,
        text:
            'Длинный ответ ассистента, который тоже обязан переноситься '
            'внутри своей колонки и не создавать горизонтальный overflow.',
      ),
    ]);

    tester.view.physicalSize = const Size(620, 700);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(
      MaterialApp(
        theme: buildPrismTheme(),
        home: ChatScreen(controller: controller),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('user_message_block')), findsOneWidget);
    expect(find.byKey(const Key('assistant_message_text')), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('debug panel shows protocol errors', (tester) async {
    final controller = ChatController(
      gateway: FakeGateway(),
      autoConnect: false,
    );
    addTearDown(controller.dispose);
    controller.debug.error(
      'Ошибка формата уведомления: prism.execution.delta без text',
    );

    await _pumpApp(tester, controller);
    if (find.byKey(const Key('sidebar_close')).evaluate().isNotEmpty) {
      await tester.tap(find.byKey(const Key('sidebar_close')));
      await tester.pumpAndSettle();
    }

    await tester.tap(find.byKey(const Key('debug_button')));
    await tester.pumpAndSettle();

    expect(find.text('Отладка'), findsOneWidget);
    final texts = tester
        .widgetList<SelectableText>(find.byType(SelectableText))
        .map((widget) => widget.data)
        .whereType<String>();
    expect(
      texts.any((text) => text.contains('Ошибка формата уведомления')),
      isTrue,
    );
  });

  testWidgets('model chip shows the core model and sends the menu pick', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'test/model-a',
      modelIds: const <String>['model-a', 'model-b'],
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    if (find.byKey(const Key('sidebar_close')).evaluate().isNotEmpty) {
      await tester.tap(find.byKey(const Key('sidebar_close')));
      await tester.pumpAndSettle();
    }
    await controller.connect();
    await tester.pumpAndSettle();

    expect(
      _textOf(tester, find.byKey(const Key('composer_model_chip'))).data,
      'test/model-a',
    );

    await tester.tap(find.byKey(const Key('composer_model_chip')));
    await tester.pumpAndSettle();
    expect(
      tester.getSize(find.byKey(const Key('model_picker_panel'))),
      const Size(340, 420),
    );
    await tester.tap(find.byKey(const Key('model_picker_refresh')));
    await tester.pumpAndSettle();
    expect(gateway.modelCatalogCalls, hasLength(1));
    // The reference starts with providers collapsed; tapping the section
    // reveals the core's models (Views.swift:2281–2315).
    await tester.tap(find.byKey(const Key('model_picker_provider_test')));
    await tester.pumpAndSettle();
    expect(find.text('model-b'), findsOneWidget);

    await tester.tap(find.text('model-b'));
    await tester.pumpAndSettle();

    expect(gateway.modelSelectCalls, hasLength(1));
    expect(gateway.modelSelectCalls.single['provider'], 'test');
    expect(gateway.modelSelectCalls.single['model'], 'model-b');
    expect(controller.modelName, 'model-b');
    expect(
      _textOf(tester, find.byKey(const Key('composer_model_chip'))).data,
      'model-b',
    );
  });

  testWidgets('an empty catalog says so instead of inventing models', (
    tester,
  ) async {
    final gateway = FakeGateway(model: '', modelLabel: '', modelCount: 0);
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    if (find.byKey(const Key('sidebar_close')).evaluate().isNotEmpty) {
      await tester.tap(find.byKey(const Key('sidebar_close')));
      await tester.pumpAndSettle();
    }
    await controller.connect();
    await tester.pumpAndSettle();

    expect(
      _textOf(tester, find.byKey(const Key('composer_model_chip'))).data,
      'Модель не выбрана',
    );

    await tester.tap(find.byKey(const Key('composer_model_chip')));
    await tester.pumpAndSettle();

    expect(find.textContaining('Каталог моделей пуст'), findsOneWidget);
  });

  testWidgets('reasoning chip shows and sends the chosen level', (
    tester,
  ) async {
    final gateway = FakeGateway(reasoningLevel: 'medium');
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    if (find.byKey(const Key('sidebar_close')).evaluate().isNotEmpty) {
      await tester.tap(find.byKey(const Key('sidebar_close')));
      await tester.pumpAndSettle();
    }
    await controller.connect();
    await tester.pumpAndSettle();

    expect(
      _textOf(tester, find.byKey(const Key('composer_level_chip'))).data,
      'med',
    );

    await tester.tap(find.byKey(const Key('composer_level_chip')));
    await tester.pumpAndSettle();
    expect(tester.getSize(find.byKey(const Key('reasoning_panel'))).width, 248);
    expect(find.text('high'), findsOneWidget);

    await tester.tap(find.text('high'));
    await tester.pumpAndSettle();

    expect(gateway.reasoningSetCalls, hasLength(1));
    expect(gateway.reasoningSetCalls.single['value'], 'high');
    expect(controller.reasoningLevel, 'high');
    expect(
      _textOf(tester, find.byKey(const Key('composer_level_chip'))).data,
      'high',
    );
  });

  testWidgets('reasoning switch turns depth off and back on', (tester) async {
    final gateway = FakeGateway(reasoningLevel: 'high');
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    if (find.byKey(const Key('sidebar_close')).evaluate().isNotEmpty) {
      await tester.tap(find.byKey(const Key('sidebar_close')));
      await tester.pumpAndSettle();
    }
    await controller.connect();
    await tester.pumpAndSettle();

    await tester.tap(find.byKey(const Key('composer_level_chip')));
    await tester.pumpAndSettle();
    expect(find.text('high'), findsWidgets);

    await tester.tap(find.byKey(const Key('reasoning_toggle')));
    await tester.pumpAndSettle();

    expect(gateway.reasoningSetCalls.last['value'], 'off');
    expect(controller.reasoningLevel, 'off');
    expect(
      _textOf(tester, find.byKey(const Key('composer_level_chip'))).data,
      'off',
    );

    await tester.tap(find.byKey(const Key('reasoning_toggle')));
    await tester.pumpAndSettle();

    expect(gateway.reasoningSetCalls.last['value'], 'medium');
    expect(controller.reasoningLevel, 'medium');
  });

  testWidgets('a running turn shows a cancel button that interrupts Core', (
    tester,
  ) async {
    final gateway = FakeGateway(
      holdExecute: true,
      modelIds: const <String>['model-a'],
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    if (find.byKey(const Key('sidebar_close')).evaluate().isNotEmpty) {
      await tester.tap(find.byKey(const Key('sidebar_close')));
      await tester.pumpAndSettle();
    }
    await controller.connect();
    await tester.pump();

    await tester.enterText(find.byKey(const Key('composer_input')), 'Стоп');
    await tester.pump();
    await tester.tap(find.byKey(const Key('send_message')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    expect(find.byKey(const Key('composer_cancel')), findsOneWidget);
    expect(find.byKey(const Key('send_message')), findsNothing);

    await tester.tap(find.byKey(const Key('composer_cancel')));
    await tester.pumpAndSettle();

    expect(gateway.interruptCalls, hasLength(1));
    expect(controller.isSending, isFalse);
    expect(find.byKey(const Key('composer_cancel')), findsNothing);
    expect(find.byKey(const Key('send_message')), findsOneWidget);
    expect(find.text('Prism · остановлено'), findsOneWidget);
  });

  testWidgets('a provider error offers a retry that re-runs the turn', (
    tester,
  ) async {
    final gateway = FakeGateway(providerMissingOnce: true);
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    if (find.byKey(const Key('sidebar_close')).evaluate().isNotEmpty) {
      await tester.tap(find.byKey(const Key('sidebar_close')));
      await tester.pumpAndSettle();
    }
    await controller.connect();
    await tester.pump();

    await tester.enterText(find.byKey(const Key('composer_input')), 'Ответь');
    await tester.pump();
    await tester.tap(find.byKey(const Key('send_message')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    expect(find.byKey(const Key('retry_message')), findsOneWidget);

    await tester.tap(find.byKey(const Key('retry_message')));
    await tester.pumpAndSettle();

    expect(gateway.executeCalls, 2);
    expect(controller.activeSession.messages, hasLength(2));
    expect(controller.activeSession.messages.last.isError, isFalse);
    expect(find.byKey(const Key('retry_message')), findsNothing);
    expect(find.byKey(const Key('assistant_error_text')), findsNothing);
    expect(find.byKey(const Key('assistant_message_text')), findsOneWidget);
  });

  testWidgets(
    'auto-scroll follows deltas near the bottom but yields past 48 px',
    (tester) async {
      final gateway = FakeGateway(
        holdExecute: true,
        modelIds: const <String>['model-a'],
      );
      final controller = ChatController(gateway: gateway, autoConnect: false);
      addTearDown(controller.dispose);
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

      await _pumpApp(tester, controller);
      await controller.connect();
      await tester.pumpAndSettle();

      final position = _scrollPosition(tester);
      position.jumpTo(position.maxScrollExtent);
      await tester.pump();

      final turn = controller.sendMessage('Новая генерация');
      await tester.pump();
      await tester.pump();
      final executionId =
          gateway.executeParams.single['execution_id'] as String;

      // Within the 48 px threshold: a new delta keeps the view pinned.
      position.jumpTo(position.maxScrollExtent - 40);
      await tester.pump();
      gateway.emitEvent(_delta(executionId, 'runtime-1', ' рядом'));
      await tester.pump();
      await tester.pump();
      expect(position.pixels, closeTo(position.maxScrollExtent, 1));

      // Beyond it: the reader owns the scroll position; deltas must not move it.
      final before = position.maxScrollExtent - 200;
      position.jumpTo(before);
      await tester.pump();
      gateway.emitEvent(_delta(executionId, 'runtime-1', ' далеко'));
      await tester.pump();
      await tester.pump();
      expect(position.pixels, closeTo(before, 0.5));
      expect(position.maxScrollExtent, greaterThan(before + 48));

      gateway.releaseExecute(answer: 'Ответ');
      await turn;
      await tester.pumpAndSettle();
    },
  );

  testWidgets('turning auto-scroll off keeps the reader position on deltas', (
    tester,
  ) async {
    final gateway = FakeGateway(
      holdExecute: true,
      modelIds: const <String>['model-a'],
      profileSettings: const <String, dynamic>{'auto_scroll_to_latest': false},
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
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

    await _pumpApp(tester, controller);
    await controller.connect();
    await tester.pumpAndSettle();
    expect(controller.clientSettings.autoScrollToLatest, isFalse);

    final position = _scrollPosition(tester);
    position.jumpTo(position.maxScrollExtent);
    await tester.pump();
    final before = position.pixels;

    final turn = controller.sendMessage('Новая генерация');
    await tester.pump();
    await tester.pump();
    expect(position.pixels, closeTo(before, 0.5));
    expect(position.maxScrollExtent, greaterThan(before));

    final executionId = gateway.executeParams.single['execution_id'] as String;
    gateway.emitEvent(_delta(executionId, 'runtime-1', ' и ещё текст'));
    await tester.pump();
    await tester.pump();
    expect(position.pixels, closeTo(before, 0.5));

    gateway.releaseExecute(answer: 'Ответ');
    await turn;
    await tester.pumpAndSettle();
  });

  testWidgets(
    '⌘T opens the chat in a new tab and ⌘K opens the command search',
    (tester) async {
      final controller = ChatController(
        gateway: FakeGateway(modelIds: const <String>['model-a']),
        autoConnect: false,
      );
      addTearDown(controller.dispose);
      await _pumpApp(tester, controller);
      if (find.byKey(const Key('sidebar_close')).evaluate().isNotEmpty) {
        await tester.tap(find.byKey(const Key('sidebar_close')));
        await tester.pumpAndSettle();
      }
      await tester.pumpAndSettle();
      controller.activeSession.messages.add(
        ChatMessage(role: ChatRole.user, text: 'Первый чат'),
      );

      final previousId = controller.activeSession.id;
      expect(controller.openTabIds, <String>[previousId]);
      await _pressComposerShortcut(tester, LogicalKeyboardKey.keyT, meta: true);
      expect(controller.sessions, hasLength(2));
      expect(controller.activeSession.id, isNot(previousId));
      // ⌘T is a tab, not a plain new chat: both chats are open side by side.
      expect(controller.openTabIds, <String>[
        previousId,
        controller.activeSession.id,
      ]);
      expect(controller.openTabIds, hasLength(2));
      expect(find.byKey(const Key('tab_strip')), findsOneWidget);

      await _pressComposerShortcut(tester, LogicalKeyboardKey.keyK, meta: true);
      await tester.pumpAndSettle();
      expect(find.byType(PrismCommandCenter), findsOneWidget);

      await tester.sendKeyEvent(LogicalKeyboardKey.escape);
      await tester.pumpAndSettle();
      expect(find.byType(PrismCommandCenter), findsNothing);
    },
  );

  testWidgets('⌘, opens settings and closes them again', (tester) async {
    final controller = ChatController(
      gateway: FakeGateway(modelIds: const <String>['model-a']),
      autoConnect: false,
    );
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    if (find.byKey(const Key('sidebar_close')).evaluate().isNotEmpty) {
      await tester.tap(find.byKey(const Key('sidebar_close')));
      await tester.pumpAndSettle();
    }
    await tester.pumpAndSettle();

    await tester.tap(find.byKey(const Key('composer_input')));
    await tester.pump();
    final composerNode = tester
        .widget<TextField>(find.byKey(const Key('composer_input')))
        .focusNode;
    expect(composerNode?.hasFocus, isTrue);

    await _pressComposerShortcut(tester, LogicalKeyboardKey.comma, meta: true);
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('settings_window')), findsOneWidget);

    // The same chord closes what it opened and gives focus back.
    await _pressComposerShortcut(tester, LogicalKeyboardKey.comma, meta: true);
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('settings_window')), findsNothing);
    expect(composerNode?.hasFocus, isTrue);

    await _pressComposerShortcut(tester, LogicalKeyboardKey.comma, meta: true);
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('settings_window')), findsOneWidget);
  });

  testWidgets('⌘. toggles the command center', (tester) async {
    final controller = ChatController(
      gateway: FakeGateway(modelIds: const <String>['model-a']),
      autoConnect: false,
    );
    addTearDown(controller.dispose);
    await _pumpApp(tester, controller);
    await tester.pumpAndSettle();

    await _pressComposerShortcut(tester, LogicalKeyboardKey.period, meta: true);
    await tester.pumpAndSettle();
    expect(find.byType(PrismCommandCenter), findsOneWidget);

    await _pressComposerShortcut(tester, LogicalKeyboardKey.period, meta: true);
    await tester.pumpAndSettle();
    expect(find.byType(PrismCommandCenter), findsNothing);

    await _pressComposerShortcut(tester, LogicalKeyboardKey.period, meta: true);
    await tester.pumpAndSettle();
    expect(find.byType(PrismCommandCenter), findsOneWidget);
  });
}
