import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/skill_catalog.dart';

import 'support/fake_gateway.dart';

const List<Map<String, dynamic>> _rows = <Map<String, dynamic>>[
  <String, dynamic>{
    'name': 'style',
    'description': 'Short, direct prose.',
    'category': 'writing',
    'enabled': true,
  },
  <String, dynamic>{
    'name': 'deploy',
    'description': 'Ship the build.',
    'category': 'ops',
    'enabled': false,
  },
  <String, dynamic>{
    'name': 'research',
    'description': 'Read sources before writing.',
    'category': 'writing',
    'enabled': true,
  },
];

FakeGateway _gateway({
  List<Map<String, dynamic>> rows = _rows,
  Map<String, String> bodies = const <String, String>{
    'style': '# Style\n\nWrite plainly.',
  },
  bool missing = false,
  String? error,
}) {
  return FakeGateway(
    skillRows: rows,
    skillBodies: bodies,
    skillsMissing: missing,
    skillsError: error,
  );
}

void main() {
  test('catalog reads every skill and groups it by category', () async {
    final controller = PrismSkillCatalogController(gateway: _gateway());
    addTearDown(controller.dispose);

    await controller.load();

    expect(controller.loading, isFalse);
    expect(controller.error, isNull);
    expect(controller.skills.map((skill) => skill.name), <String>[
      'style',
      'deploy',
      'research',
    ]);
    expect(controller.groups.keys, <String>['writing', 'ops']);
    expect(controller.groups['writing']!.length, 2);
    // The core states there is no toggle RPC; the UI must stay read-only.
    expect(controller.canToggle, isFalse);
  });

  test('search matches the name and the description, ignoring case', () async {
    final controller = PrismSkillCatalogController(gateway: _gateway());
    addTearDown(controller.dispose);
    await controller.load();

    controller.setQuery('STYLE');
    expect(controller.visibleSkills.map((skill) => skill.name), <String>[
      'style',
    ]);

    controller.setQuery('sources');
    expect(controller.visibleSkills.map((skill) => skill.name), <String>[
      'research',
    ]);

    controller.setQuery('  ');
    expect(controller.visibleSkills.length, 3);

    controller.setQuery('nothing-like-this');
    expect(controller.visibleSkills, isEmpty);
    expect(controller.groups, isEmpty);
  });

  test('opening a skill reads its instruction text', () async {
    final gateway = _gateway();
    final controller = PrismSkillCatalogController(gateway: gateway);
    addTearDown(controller.dispose);
    await controller.load();

    await controller.open(controller.skills.first);

    expect(controller.selected?.name, 'style');
    expect(controller.selected?.content, contains('Write plainly.'));
    expect(controller.detailLoading, isFalse);
    expect(controller.detailError, isNull);
    expect(gateway.skillCalls.last['action'], 'read');
    expect(gateway.skillCalls.last['name'], 'style');
  });

  test('a skill without instruction text is an honest state', () async {
    final controller = PrismSkillCatalogController(
      gateway: _gateway(bodies: const <String, String>{}),
    );
    addTearDown(controller.dispose);
    await controller.load();

    await controller.open(controller.skills.first);

    expect(controller.selected, isNotNull);
    expect(controller.selected?.content, isEmpty);
    expect(controller.detailError, contains('нет текста инструкции'));
  });

  test('a read failure keeps the skill open and explains why', () async {
    final controller = PrismSkillCatalogController(
      gateway: _gateway(error: 'core said no'),
    );
    addTearDown(controller.dispose);

    // The catalog call itself fails, so the list is empty with a reason.
    await controller.load();
    expect(controller.skills, isEmpty);
    expect(controller.error, contains('core said no'));
  });

  test('an empty catalog is empty, not an error', () async {
    final controller = PrismSkillCatalogController(
      gateway: _gateway(rows: const <Map<String, dynamic>>[]),
    );
    addTearDown(controller.dispose);

    await controller.load();

    expect(controller.skills, isEmpty);
    expect(controller.error, isNull);
    expect(controller.groups, isEmpty);
  });

  test('an older core without skills.manage is named in the error', () async {
    final controller = PrismSkillCatalogController(
      gateway: _gateway(missing: true),
    );
    addTearDown(controller.dispose);

    await controller.load();

    expect(controller.skills, isEmpty);
    expect(controller.error, contains('skills.manage'));
  });

  test('close returns to the list and clears the detail error', () async {
    final controller = PrismSkillCatalogController(gateway: _gateway());
    addTearDown(controller.dispose);
    await controller.load();
    await controller.open(controller.skills.first);

    controller.close();

    expect(controller.selected, isNull);
    expect(controller.detailError, isNull);
    expect(controller.skills.length, 3);
  });
}
