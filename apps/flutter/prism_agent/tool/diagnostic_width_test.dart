import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/core/chat_layout.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/theme.dart';
import 'package:prism_agent/ui/widgets/message_bubble.dart';

import '../test/support/fake_gateway.dart';

ChatController _controller() {
  final controller = ChatController(
    gateway: FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      modelIds: const <String>['claude-sonnet-4.5'],
    ),
    autoConnect: false,
  );
  final session = controller.activeSession;
  session.title = 'Диагностика ширины';
  session.messages.addAll(<ChatMessage>[
    ChatMessage(
      role: ChatRole.user,
      text: 'Покажи, как лента и поле ввода занимают рабочую зону.',
      createdAt: DateTime(2026, 11, 19, 10),
    ),
    ChatMessage(
      role: ChatRole.assistant,
      text:
          'Колонка сообщений тянется от сайдбара до правого края окна. '
          'Горизонтальные отступы — 24 pt у ленты и 22 pt у композера.',
      createdAt: DateTime(2026, 11, 19, 10, 1),
    ),
  ]);
  return controller;
}

String _r(Rect rect) =>
    'l=${rect.left.toStringAsFixed(1)} r=${rect.right.toStringAsFixed(1)} '
    'w=${rect.width.toStringAsFixed(1)}';

Future<void> _diag(
  WidgetTester tester, {
  required double width,
  required double height,
  double scale = 1,
  PrismChatLayout layout = PrismChatLayout.expanded,
}) async {
  tester.view.physicalSize = Size(width, height);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final controller = _controller();
  addTearDown(controller.dispose);
  if (scale != 1) {
    await controller.setInterfaceScale(scale);
  }
  if (layout != PrismChatLayout.expanded) {
    await controller.setChatLayout(layout);
  }
  await tester.pumpWidget(
    MaterialApp(
      debugShowCheckedModeBanner: false,
      theme: buildPrismTheme(),
      home: ChatScreen(controller: controller),
    ),
  );
  await tester.pumpAndSettle();

  final sidebar = tester.getRect(find.byKey(const Key('chat_sidebar')));
  final transcript = tester.getRect(find.byKey(const Key('chat_transcript')));
  final composer = tester.getRect(find.byKey(const Key('composer_container')));
  final user = tester.getRect(find.byKey(const Key('user_message_block')));
  final bubbles = find.byType(MessageBubble);
  final widestBubble = <Rect>[
    for (var i = 0; i < bubbles.evaluate().length; i++)
      tester.getRect(bubbles.at(i)),
  ].reduce((a, b) => a.width >= b.width ? a : b);
  final header = tester.getRect(
    find
        .ancestor(
          of: find.byKey(const Key('sidebar_toggle')),
          matching: find.byType(Container),
        )
        .first,
  );
  final media = MediaQuery.of(
    tester.element(find.byKey(const Key('chat_transcript'))),
  );
  final workspace = width - sidebar.width;

  debugPrint(
    'DIAG ${width.toInt()}x${height.toInt()} scale=${media.textScaler.scale(10) / 10} '
    'layout=${layout.storageValue}',
  );
  debugPrint('  workspace   ${workspace.toStringAsFixed(1)}');
  debugPrint('  sidebar     ${_r(sidebar)}');
  debugPrint('  header      ${_r(header)}');
  debugPrint('  transcript  ${_r(transcript)}  = ${(transcript.width / workspace * 100).toStringAsFixed(1)}% of workspace');
  debugPrint('  composer    ${_r(composer)}  = ${(composer.width / workspace * 100).toStringAsFixed(1)}% of workspace');
  debugPrint('  user block  ${_r(user)}');
  debugPrint('  widest bubble ${_r(widestBubble)}');
  final expectedTranscript = layout.centersTranscript
      ? (workspace - layout.transcriptHorizontalPadding * 2)
            .clamp(0, layout.transcriptMaxWidth)
      : workspace - layout.transcriptHorizontalPadding * 2;
  debugPrint(
    '  expected transcript w=${expectedTranscript.toStringAsFixed(1)} '
    'composer w=${(workspace - 44).toStringAsFixed(1)}',
  );
}

void main() {
  testWidgets('DIAG 800x600 old runner window', (tester) async {
    await _diag(tester, width: 800, height: 600);
  });

  testWidgets('DIAG 1180x760 production window', (tester) async {
    await _diag(tester, width: 1180, height: 760);
  });

  testWidgets('DIAG 1280x820', (tester) async {
    await _diag(tester, width: 1280, height: 820);
  });

  testWidgets('DIAG 1440x820', (tester) async {
    await _diag(tester, width: 1440, height: 820);
  });

  testWidgets('DIAG 1600x820', (tester) async {
    await _diag(tester, width: 1600, height: 820);
  });

  testWidgets('DIAG 1440x820 scale 110%', (tester) async {
    await _diag(tester, width: 1440, height: 820, scale: 1.1);
  });

  testWidgets('DIAG 1600x820 chat layout', (tester) async {
    await _diag(
      tester,
      width: 1600,
      height: 820,
      layout: PrismChatLayout.chat,
    );
  });
}
