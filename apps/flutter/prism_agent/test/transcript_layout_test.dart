import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/core/chat_layout.dart';
import 'package:prism_agent/core/window_layout.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/theme.dart';

import 'support/fake_gateway.dart';

/// 0.1.11.7 width contract: the workspace starts at the window's left edge.
/// The 268 pt chat panel floats OVER it instead of taking a column, so all
/// horizontal geometry below is measured against 0, never sidebarWidth.
const double _workspaceLeft = 0;

/// `Views.swift:1202` — `.expanded` keeps 24 pt on each side.
const double _expandedInset = 24;

/// `Views.swift:2725` — the composer is 22 pt from the workspace edges in
/// both layouts: the reference never caps its width.
const double _composerInset = 22;

ChatController _conversationController({String? longText}) {
  final controller = ChatController(
    gateway: FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      modelIds: const <String>['claude-sonnet-4.5'],
    ),
    autoConnect: false,
  );
  final session = controller.activeSession;
  session.title = 'Ширина ленты';
  session.messages.addAll(<ChatMessage>[
    ChatMessage(
      role: ChatRole.user,
      text:
          longText ??
          'Покажи, как лента и поле ввода занимают рабочую зону на широком '
              'окне.',
      createdAt: DateTime(2026, 11, 19, 10),
    ),
    ChatMessage(
      role: ChatRole.assistant,
      text:
          'Колонка сообщений тянется от сайдбара до правого края окна. '
          'Горизонтальные отступы — 24 pt у ленты и 22 pt у композера, как '
          'в эталонном expanded-макете.',
      createdAt: DateTime(2026, 11, 19, 10, 1),
    ),
  ]);
  return controller;
}

Future<void> _pumpAt(
  WidgetTester tester,
  ChatController controller,
  double width, {
  double height = 820,
}) async {
  tester.view.physicalSize = Size(width, height);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    MaterialApp(
      debugShowCheckedModeBanner: false,
      theme: buildPrismTheme(),
      home: ChatScreen(controller: controller),
    ),
  );
  await tester.pumpAndSettle();
}

/// The exact numbers a window of [width] points must produce. Kept in one
/// helper so every size in the loop asserts the same contract instead of
/// restating it.
void _expectExpandedWidths(WidgetTester tester, double width) {
  final workspaceWidth = width - _workspaceLeft;
  expect(tester.getRect(find.byKey(const Key('composer_container'))).left,
      closeTo(_workspaceLeft + _composerInset, 0.01));
  final transcript = tester.getRect(find.byKey(const Key('chat_transcript')));
  final composer = tester.getRect(find.byKey(const Key('composer_container')));

  expect(transcript.left, closeTo(_workspaceLeft + _expandedInset, 0.01));
  expect(transcript.right, closeTo(width - _expandedInset, 0.01));
  expect(transcript.width, closeTo(workspaceWidth - _expandedInset * 2, 0.01));

  expect(composer.left, closeTo(_workspaceLeft + _composerInset, 0.01));
  expect(composer.right, closeTo(width - _composerInset, 0.01));
  expect(composer.width, closeTo(workspaceWidth - _composerInset * 2, 0.01));

  // Same working area: the 2 pt difference is the reference's own
  // 24 pt transcript vs 22 pt composer inset.
  expect((composer.width - transcript.width).abs(), closeTo(4, 0.01));
  expect(transcript.width, greaterThan(workspaceWidth * 0.9));
}

void main() {
  // 1180 × 760 is the window the runner actually opens (App.swift:189–190),
  // so the first size is what the user sees on launch; 1280/1440/1600 are the
  // QA window sizes from the report.
  for (final width in <double>[1180, 1280, 1440, 1600]) {
    testWidgets('transcript and composer fill the workspace at $width px', (
      tester,
    ) async {
      final controller = _conversationController();
      addTearDown(controller.dispose);
      await _pumpAt(tester, controller, width);

      _expectExpandedWidths(tester, width);
    });
  }

  testWidgets('the production window opens at 1180 × 760', (tester) async {
    final controller = _conversationController();
    addTearDown(controller.dispose);
    await _pumpAt(
      tester,
      controller,
      PrismWindowLayout.defaultContentSize.width,
      height: PrismWindowLayout.defaultContentSize.height,
    );

    expect(tester.view.physicalSize, const Size(1180, 760));
    // 1180 − 48 = 1132: the 1180 pt window minus the 24 pt insets. The chat
    // panel floats over it and takes nothing (0.1.11.7).
    final transcript = tester.getRect(find.byKey(const Key('chat_transcript')));
    expect(transcript.width, closeTo(1132, 0.01));
    // The pre-0.1.11.7 layout produced 864 pt — 73 % of this width, which is
    // exactly the «ширина не исправлена» report.
    expect(transcript.width, greaterThan(1000));
  });

  testWidgets('message blocks span the transcript column', (tester) async {
    final controller = _conversationController();
    addTearDown(controller.dispose);
    await _pumpAt(tester, controller, 1600);

    final transcript = tester.getRect(find.byKey(const Key('chat_transcript')));
    final user = tester.getRect(find.byKey(const Key('user_message_block')));
    expect(user.left, closeTo(transcript.left, 0.01));
    expect(user.right, closeTo(transcript.right, 0.01));
  });

  testWidgets('interface scale 110 % grows type, never the column', (
    tester,
  ) async {
    final controller = _conversationController();
    addTearDown(controller.dispose);
    await controller.setInterfaceScale(1.1);
    await _pumpAt(tester, controller, 1440);

    _expectExpandedWidths(tester, 1440);

    final media = MediaQuery.of(
      tester.element(find.byKey(const Key('chat_transcript'))),
    );
    expect(media.textScaler.scale(10), closeTo(11, 0.001));
  });

  testWidgets('chat layout spans full width with 30 pt horizontal padding', (
    tester,
  ) async {
    final controller = _conversationController();
    addTearDown(controller.dispose);
    await controller.setChatLayout(PrismChatLayout.chat);
    await _pumpAt(tester, controller, 1600);

    final transcript = tester.getRect(find.byKey(const Key('chat_transcript')));
    // Chat layout spans the full window with 30 pt side insets
    // (1600 window; - 60 insets = 1540 content). The panel floats over it.
    expect(transcript.width, closeTo(1540, 0.01));
    expect(transcript.left, closeTo(_workspaceLeft + 30, 0.01));
    expect(transcript.right, closeTo(1600 - 30, 0.01));

    // The composer is full-width in both layouts.
    final composer = tester.getRect(
      find.byKey(const Key('composer_container')),
    );
    expect(composer.width, closeTo(1600 - 44, 0.01));
  });

  testWidgets('expanded is the shipped default', (tester) async {
    expect(PrismChatLayout.initial, PrismChatLayout.expanded);
    expect(PrismChatLayout.expanded.transcriptMaxWidth, double.infinity);
    expect(PrismChatLayout.expanded.transcriptHorizontalPadding, 24);
    expect(PrismChatLayout.expanded.centersTranscript, isFalse);
    // 0.1.10.60: the `chat` view keeps only its 30 pt insets; it no longer
    // caps the feed at a centred 820 pt column.
    expect(PrismChatLayout.chat.transcriptMaxWidth, double.infinity);
    expect(PrismChatLayout.chat.transcriptHorizontalPadding, 30);
    expect(PrismChatLayout.chat.centersTranscript, isFalse);
  });

  testWidgets('a stored chat view never narrows the feed to 820 pt', (
    tester,
  ) async {
    final controller = _conversationController();
    addTearDown(controller.dispose);
    await controller.setChatLayout(PrismChatLayout.chat);
    await _pumpAt(tester, controller, 1600);

    final transcript = tester.getRect(find.byKey(const Key('chat_transcript')));
    // The whole window is used as is instead of being squeezed into a
    // centred 820 pt column: 1600 - 2 × 30 = 1540 pt.
    expect(transcript.width, closeTo(1540, 0.01));
    expect(transcript.right, closeTo(1600 - 30, 0.01));
  });

  testWidgets('narrow window wraps a long turn without clipping', (
    tester,
  ) async {
    final controller = _conversationController(
      longText:
          'Это длинный вопрос, который на узком окне обязан переноситься на '
          'несколько строк, а не обрезаться справа. Проверяем, что блок '
          'сообщения растёт по высоте, текст остаётся внутри колонки, а '
          'композер не выходит за рабочую зону. Добавим ещё немного текста, '
          'чтобы перенос точно произошёл: ширина колонки на девятистах '
          'пикселях заметно меньше длины этой строки.',
    );
    addTearDown(controller.dispose);
    await _pumpAt(tester, controller, 900);

    expect(tester.takeException(), isNull);

    final user = tester.getRect(find.byKey(const Key('user_message_block')));
    final transcript = tester.getRect(find.byKey(const Key('chat_transcript')));
    final composer = tester.getRect(
      find.byKey(const Key('composer_container')),
    );

    // Two or more text lines: the fix must not shrink the row to one clipped
    // line on a narrow window.
    expect(user.height, greaterThan(60));
    expect(user.right, lessThanOrEqualTo(transcript.right + 0.01));
    expect(composer.right, lessThanOrEqualTo(900 - 22 + 0.01));
    expect(find.byKey(const Key('user_message_block')), findsOneWidget);
  });

  testWidgets('auto-scroll still follows a new turn at full width', (
    tester,
  ) async {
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
              'чтобы лента точно прокручивалась на широком окне.',
        ),
      ),
    );

    await _pumpAt(tester, controller, 1600);
    await controller.connect();
    await tester.pumpAndSettle();

    final position = tester
        .state<ScrollableState>(
          find
              .descendant(
                of: find.byKey(const Key('chat_transcript')),
                matching: find.byType(Scrollable),
              )
              .first,
        )
        .position;
    position.jumpTo(position.maxScrollExtent);
    await tester.pump();

    final turn = controller.sendMessage('Новая генерация');
    await tester.pump();
    await tester.pump();

    expect(position.pixels, closeTo(position.maxScrollExtent, 1));

    gateway.releaseExecute(answer: 'Ответ');
    await turn;
    await tester.pumpAndSettle();
  });
}
