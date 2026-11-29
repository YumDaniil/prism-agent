import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/approval.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/theme.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';
import 'support/platform_keys.dart';

/// Same offscreen bootstrap as `golden_test.dart`: the macOS UI font and the
/// Material icon font are loaded explicitly, no window is opened and no core
/// process is started.
Future<void> _loadFont(String family, String path) async {
  final bytes = await File(path).readAsBytes();
  final loader = FontLoader(family)
    ..addFont(Future<ByteData>.value(ByteData.sublistView(bytes)));
  await loader.load();
}

Future<void> _loadMaterialIcons() async {
  final root = Platform.environment['FLUTTER_ROOT'];
  final candidates = <String>[
    if (root != null && root.isNotEmpty)
      '$root/bin/cache/artifacts/material_fonts/MaterialIcons-Regular.otf',
    '/opt/homebrew/share/flutter/bin/cache/artifacts/material_fonts/MaterialIcons-Regular.otf',
  ];
  for (final path in candidates) {
    if (File(path).existsSync()) {
      await _loadFont('MaterialIcons', path);
      return;
    }
  }
}

ThemeData _goldenTheme() {
  final base = buildPrismTheme();
  return base.copyWith(
    textTheme: base.textTheme.apply(fontFamily: 'SF Pro'),
    primaryTextTheme: base.primaryTextTheme.apply(fontFamily: 'SF Pro'),
  );
}

Future<void> _pumpGolden(
  WidgetTester tester,
  ChatController controller, {
  double height = 900,
}) async {
  tester.view.physicalSize = Size(1280, height);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    MaterialApp(
      debugShowCheckedModeBanner: false,
      theme: _goldenTheme(),
      home: ChatScreen(controller: controller),
    ),
  );
  await tester.pumpAndSettle();
  // 0.1.11.7: the chat panel floats over the workspace; goldens want it out of
  // the way so the shot shows the workspace itself.
  await closeChatPanel(tester);
}

/// One turn that asked for permission to write a file. The approval is seeded
/// directly (no controller timer) so the PNG is deterministic.
ChatController _approvalController({
  PrismApprovalStatus status = PrismApprovalStatus.pending,
}) {
  final controller = ChatController(
    gateway: FakeGateway(model: 'anthropic/claude-sonnet-4.5'),
    autoConnect: false,
  );
  final session = controller.activeSession;
  session.title = 'Запись отчёта';
  session.messages.addAll(<ChatMessage>[
    ChatMessage(
      role: ChatRole.user,
      text: 'Собери отчёт за ноябрь и запиши его в note.txt.',
      createdAt: DateTime(2026, 11, 19, 10, 2),
    ),
    ChatMessage(
      role: ChatRole.assistant,
      text:
          'Подготовил текст отчёта. Перед записью файла Prism Core '
          'запрашивает подтверждение.',
      createdAt: DateTime(2026, 11, 19, 10, 2, 30),
    ),
  ]);
  session.approvals.add(
    PrismApprovalRequest(
      requestId: 'req-golden',
      serverRequestId: 'srq-golden',
      sessionId: 'runtime-1',
      command:
          'Prism action: write_file\n'
          'Redacted arguments: {"path":"note.txt",'
          '"content":"November report: 42 tasks closed."}',
      description: 'Записать файл note.txt в рабочей папке проекта.',
      toolName: 'write_workspace_file',
      choices: const <PrismApprovalChoice>[
        PrismApprovalChoice.once,
        PrismApprovalChoice.deny,
      ],
      receivedAt: DateTime(2026, 11, 19, 10, 2, 31),
      timeout: const Duration(seconds: 180),
      status: status,
      decision: status == PrismApprovalStatus.approved
          ? PrismApprovalChoice.once
          : null,
    ),
  );
  session.approvalRevision++;
  return controller;
}

ChatController _autoApproveController() {
  final controller = ChatController(
    gateway: FakeGateway(
      model: 'anthropic/claude-sonnet-4.5',
      autoApproveEnabled: true,
    ),
    autoConnect: false,
  );
  final session = controller.activeSession;
  session.title = 'Автоодобрение';
  session.messages.addAll(<ChatMessage>[
    ChatMessage(
      role: ChatRole.user,
      text: 'Переименуй файл и запусти тесты.',
      createdAt: DateTime(2026, 11, 19, 10, 5),
    ),
    ChatMessage(
      role: ChatRole.assistant,
      text:
          'Файл переименован, тесты запущены. Подтверждение не '
          'запрашивалось: включено автоодобрение.',
      createdAt: DateTime(2026, 11, 19, 10, 5, 30),
    ),
  ]);
  return controller;
}

/// The golden PNGs are rendered with the macOS UI font and were captured on
/// macOS; on another host the pixels differ and the comparison is meaningless.
/// The suites still built their widgets before, because a `skip:` on each test
/// is only read when that test starts and `setUpAll` ran regardless — the first
/// pump then outlived the `testWidgets` timeout on Windows. `main` returns
/// before the suite declares anything, so the runner reports «skipped».
final bool goldenSupportedOnThisHost = hostIsMacOS;

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  if (!goldenSupportedOnThisHost) {
    return;
  }

  final supported =
      Platform.isMacOS && File('/System/Library/Fonts/SFNS.ttf').existsSync();

  setUpAll(() async {
    if (!supported) {
      return;
    }
    await _loadFont('SF Pro', '/System/Library/Fonts/SFNS.ttf');
    // `prismMonoStyle` names SF Mono; without registering it the test engine
    // falls back to the block-shaped test font and the command preview looks
    // redacted.
    if (File('/System/Library/Fonts/SFNSMono.ttf').existsSync()) {
      await _loadFont('SF Mono', '/System/Library/Fonts/SFNSMono.ttf');
    }
    await _loadMaterialIcons();
  });

  testWidgets('golden: approval card awaiting an answer', (tester) async {
    final controller = _approvalController();
    addTearDown(controller.dispose);
    await _pumpGolden(tester, controller);

    expect(find.byKey(const Key('approval_card_req-golden')), findsOneWidget);
    expect(find.text('Ожидает ответа'), findsOneWidget);
    expect(find.text('Разрешить'), findsOneWidget);
    expect(find.text('Запретить'), findsOneWidget);

    await expectLater(
      find.byType(ChatScreen),
      matchesGoldenFile('goldens/approval_card_pending.png'),
    );
  }, skip: !supported);

  testWidgets('golden: approval card after approval', (tester) async {
    final controller = _approvalController(
      status: PrismApprovalStatus.approved,
    );
    addTearDown(controller.dispose);
    await _pumpGolden(tester, controller);

    expect(find.text('Одобрено'), findsOneWidget);
    expect(find.text('Разрешить'), findsNothing);
    expect(
      find.textContaining('Решение отправлено в Prism Core'),
      findsOneWidget,
    );

    await expectLater(
      find.byType(ChatScreen),
      matchesGoldenFile('goldens/approval_card_approved.png'),
    );
  }, skip: !supported);

  testWidgets('golden: automatic-approval banner', (tester) async {
    final controller = _autoApproveController();
    addTearDown(controller.dispose);
    await controller.connect();
    await _pumpGolden(tester, controller, height: 820);

    expect(find.byKey(const Key('auto_approve_banner')), findsOneWidget);
    expect(
      find.text('Все действия выполняются без подтверждения'),
      findsOneWidget,
    );

    await expectLater(
      find.byType(ChatScreen),
      matchesGoldenFile('goldens/auto_approve_banner.png'),
    );
  }, skip: !supported);
}
