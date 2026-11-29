import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/theme.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

const List<Map<String, dynamic>> _skills = <Map<String, dynamic>>[
  <String, dynamic>{
    'name': 'style',
    'description': 'Short, direct prose.',
    'category': 'writing',
    'enabled': true,
  },
  <String, dynamic>{
    'name': 'research',
    'description': 'Read sources before writing.',
    'category': 'writing',
    'enabled': true,
  },
  <String, dynamic>{
    'name': 'deploy',
    'description': 'Ship the build.',
    'category': 'ops',
    'enabled': false,
  },
];

Future<ChatController> _openSkills(
  WidgetTester tester, {
  List<Map<String, dynamic>> rows = _skills,
  Map<String, String> bodies = const <String, String>{
    'style': '# Style\n\nWrite plainly. No filler.',
  },
  bool missing = false,
  String? error,
}) async {
  tester.view.physicalSize = const Size(1280, 820);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final controller = ChatController(
    gateway: FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
      skillRows: rows,
      skillBodies: bodies,
      skillsMissing: missing,
      skillsError: error,
    ),
  );
  addTearDown(controller.dispose);
  await tester.pumpWidget(
    MaterialApp(
      debugShowCheckedModeBanner: false,
      theme: buildPrismTheme(),
      home: ChatScreen(controller: controller),
    ),
  );
  await tester.pumpAndSettle();
  // The chat panel floats over the workspace (0.1.11.7): open it,
  // then press the bottom destination.
  await openChatPanel(tester);
  await tester.tap(find.byKey(const Key('sidebar_settings')));
  await tester.pumpAndSettle();
  await tester.tap(find.byKey(const Key('settings_nav_skills')));
  await tester.pumpAndSettle();
  return controller;
}

void main() {
  testWidgets('the skills section lists skills grouped by category', (
    tester,
  ) async {
    await _openSkills(tester);

    expect(find.byKey(const Key('settings_heading')), findsOneWidget);
    expect(
      tester.widget<Text>(find.byKey(const Key('settings_heading'))).data,
      'Навыки',
    );
    expect(find.byKey(const Key('settings_skill_row_style')), findsOneWidget);
    expect(
      find.byKey(const Key('settings_skill_row_research')),
      findsOneWidget,
    );
    expect(find.byKey(const Key('settings_skill_row_deploy')), findsOneWidget);
    expect(find.text('writing'), findsOneWidget);
    expect(find.text('ops'), findsOneWidget);
    // The profile's verdict is shown, and the section says it cannot be changed.
    expect(find.text('выключен'), findsOneWidget);
    expect(find.byKey(const Key('settings_skills_readonly')), findsOneWidget);
  });

  testWidgets(
    'search filters by name and description and explains no matches',
    (tester) async {
      await _openSkills(tester);

      await tester.enterText(
        find.byKey(const Key('settings_skills_search')),
        'deploy',
      );
      await tester.pumpAndSettle();

      expect(
        find.byKey(const Key('settings_skill_row_deploy')),
        findsOneWidget,
      );
      expect(find.byKey(const Key('settings_skill_row_style')), findsNothing);

      // A description match, not just a name match.
      await tester.enterText(
        find.byKey(const Key('settings_skills_search')),
        'sources',
      );
      await tester.pumpAndSettle();
      expect(
        find.byKey(const Key('settings_skill_row_research')),
        findsOneWidget,
      );
      expect(find.byKey(const Key('settings_skill_row_style')), findsNothing);

      await tester.enterText(
        find.byKey(const Key('settings_skills_search')),
        'no-such-skill',
      );
      await tester.pumpAndSettle();
      expect(
        find.byKey(const Key('settings_skills_no_results')),
        findsOneWidget,
      );
    },
  );

  testWidgets('opening a skill shows its instruction text and a way back', (
    tester,
  ) async {
    await _openSkills(tester);

    await tester.ensureVisible(
      find.byKey(const Key('settings_skill_row_style')),
    );
    await tester.tap(find.byKey(const Key('settings_skill_row_style')));
    await tester.pumpAndSettle();

    final title = tester.widget<Text>(
      find.byKey(const Key('settings_skill_title')),
    );
    expect(title.data, 'style');
    final body = tester.widget<SelectableText>(
      find.byKey(const Key('settings_skill_content')),
    );
    expect(body.data, contains('Write plainly. No filler.'));
    expect(find.byKey(const Key('settings_skill_readonly')), findsOneWidget);

    await tester.tap(find.byKey(const Key('settings_skills_back')));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('settings_skill_title')), findsNothing);
    expect(find.byKey(const Key('settings_skill_row_style')), findsOneWidget);
  });

  testWidgets('an empty catalog is an honest empty state', (tester) async {
    await _openSkills(tester, rows: const <Map<String, dynamic>>[]);

    expect(find.byKey(const Key('settings_skills_empty')), findsOneWidget);
    expect(find.byKey(const Key('settings_skills_error')), findsNothing);
    expect(find.byKey(const Key('settings_skill_row_style')), findsNothing);
  });

  testWidgets('a failed catalog read shows the core message', (tester) async {
    await _openSkills(tester, error: 'профиль недоступен');

    expect(find.byKey(const Key('settings_skills_error')), findsOneWidget);
    expect(find.textContaining('профиль недоступен'), findsWidgets);
    expect(find.byKey(const Key('settings_skills_empty')), findsNothing);
  });

  testWidgets('an older core without skills.manage is named', (tester) async {
    await _openSkills(tester, missing: true);

    expect(find.byKey(const Key('settings_skills_error')), findsOneWidget);
    expect(find.textContaining('skills.manage'), findsWidgets);
  });
}
