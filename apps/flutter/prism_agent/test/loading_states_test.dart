import 'dart:async';

import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/core/gateway_client.dart';
import 'package:prism_agent/core/model_catalog.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/theme.dart';
import 'package:prism_agent/ui/widgets/chat_sidebar.dart';
import 'package:prism_agent/ui/widgets/model_picker.dart';
import 'package:prism_agent/ui/widgets/prism_skeleton.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

double _epoch(DateTime time) => time.millisecondsSinceEpoch / 1000.0;

Map<String, dynamic> _row({
  required String id,
  required String title,
  required DateTime startedAt,
}) {
  return <String, dynamic>{
    'id': id,
    'title': title,
    'preview': 'Восстановленный черновик',
    'started_at': _epoch(startedAt),
    'last_active': _epoch(startedAt),
    'message_count': 2,
    'source': 'prism',
  };
}

Future<void> _pump(
  WidgetTester tester,
  Widget child, {
  Size size = const Size(1280, 820),
  bool settle = true,
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(MaterialApp(theme: buildPrismTheme(), home: child));
  if (settle) {
    await tester.pumpAndSettle();
  } else {
    await tester.pump();
  }
}

void main() {
  testWidgets(
    'sidebar paints skeleton chat rows while session.list is in flight',
    (tester) async {
      final gate = Completer<void>();
      final controller = ChatController(
        gateway: FakeGateway(sessionListGate: gate.future),
        autoConnect: false,
      );
      addTearDown(controller.dispose);
      unawaited(controller.connect());
      await _pump(
        tester,
        Scaffold(
          body: AnimatedBuilder(
            animation: controller,
            builder: (context, _) => ChatSidebar(
              controller: controller,
              onNewChat: () {},
              onSelectChat: (_) {},
              onOpenCommandCenter: () {},
              onOpenSettings: () {},
            ),
          ),
        ),
        size: const Size(268, 760),
        settle: false,
      );
      await tester.pump(const Duration(milliseconds: 250));

      expect(find.byKey(const Key('session_list_loading')), findsOneWidget);
      expect(find.byType(PrismSkeletonChatRows), findsOneWidget);
      expect(find.text('Загрузка сеансов…'), findsOneWidget);

      gate.complete();
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('session_list_loading')), findsNothing);
      expect(find.byType(PrismSkeletonChatRows), findsNothing);
    },
  );

  testWidgets('opening a stored chat paints the transcript skeleton', (
    tester,
  ) async {
    final gate = Completer<void>();
    final now = DateTime(2026, 11, 19, 15);
    final gateway = FakeGateway(
      resumeGate: gate.future,
      sessionRows: <Map<String, dynamic>>[
        _row(id: 'stored-1', title: 'Долгая история', startedAt: now),
      ],
      sessionHistories: <String, List<Map<String, dynamic>>>{
        'stored-1': <Map<String, dynamic>>[
          <String, dynamic>{'role': 'user', 'text': 'Вопрос'},
          <String, dynamic>{'role': 'assistant', 'text': 'Ответ'},
        ],
      },
    );
    final controller = ChatController(
      gateway: gateway,
      autoConnect: false,
      clock: () => now,
    );
    addTearDown(controller.dispose);
    await controller.connect();
    unawaited(controller.openSession('stored-1'));
    await _pump(tester, ChatScreen(controller: controller), settle: false);
    await tester.pump(const Duration(milliseconds: 250));

    expect(find.byKey(const Key('history_loading')), findsOneWidget);
    expect(find.text('Загрузка истории…'), findsOneWidget);
    expect(find.byKey(const Key('chat_transcript')), findsNothing);

    gate.complete();
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('history_loading')), findsNothing);
    expect(find.byKey(const Key('chat_transcript')), findsOneWidget);
  });

  testWidgets(
    'model picker paints rows instead of the empty message while refreshing',
    (tester) async {
      await _pump(
        tester,
        Scaffold(
          backgroundColor: PrismColors.background,
          body: SizedBox(
            width: 352,
            height: 420,
            child: PrismModelPickerPanel(
              models: <ModelOption>[],
              currentModel: null,
              currentProvider: null,
              onSelected: _ignoreModel,
              isRefreshing: true,
            ),
          ),
        ),
      );

      expect(find.byKey(const Key('model_picker_loading')), findsOneWidget);
      expect(find.byType(PrismSkeletonTextRows), findsOneWidget);
      expect(find.textContaining('Prism Core не сообщил'), findsNothing);
    },
  );

  testWidgets('the first token replaces «Prism готовит ответ…»', (
    tester,
  ) async {
    final gateway = FakeGateway(
      holdExecute: true,
      emitInitialDelta: false,
      modelIds: const <String>['model-a'],
    );
    final controller = ChatController(gateway: gateway, autoConnect: false);
    addTearDown(controller.dispose);
    await _pump(tester, ChatScreen(controller: controller));
    await closeChatPanel(tester);
    await controller.connect();
    await tester.pump();

    await tester.enterText(find.byKey(const Key('composer_input')), 'Привет');
    await tester.pump();
    await tester.tap(find.byKey(const Key('send_message')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    expect(find.byKey(const Key('prism_thinking_indicator')), findsOneWidget);
    expect(find.text('Prism готовит ответ…'), findsOneWidget);
    expect(find.byKey(const Key('assistant_message_text')), findsNothing);

    final executionId = gateway.executeParams.single['execution_id'] as String;
    gateway.emitEvent(
      GatewayEvent(
        type: 'prism.execution.delta',
        sessionId: '',
        payload: <String, dynamic>{
          'execution_id': executionId,
          'runtime_session_id': 'runtime-1',
          'text': 'Ответ',
          'done': false,
        },
        params: const <String, dynamic>{},
      ),
    );
    await tester.pump();
    await tester.pump();

    expect(find.byKey(const Key('prism_thinking_indicator')), findsNothing);
    expect(find.byKey(const Key('assistant_message_text')), findsOneWidget);

    gateway.releaseExecute(answer: 'Ответ');
    await tester.pumpAndSettle();
  });
}

void _ignoreModel(ModelOption option) {}
