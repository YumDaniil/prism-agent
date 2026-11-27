import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/settings_controller.dart';

import 'support/fake_gateway.dart';

/// Regression: the header used to blink «Ключ есть» → «Ключа нет» after a
/// catalog refresh, while the settings window still reported the key.
/// One snapshot from Core must carry provider, model and credential state,
/// and refreshing models must not touch the credential part.
void main() {
  test('key status survives closing settings and refreshing models', () async {
    final gateway = FakeGateway(
      provider: 'commandcode',
      model: 'deepseek/deepseek-v4.1-flash',
      modelIds: const <String>['deepseek/deepseek-v4.1-flash'],
      modelCount: 1,
      providerAuthenticated: false,
      providerRows: const <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'commandcode',
          'label': 'CommandCode',
          'authenticated': false,
          'key_hint': '',
          'can_save_key': true,
        },
      ],
    );
    addTearDown(gateway.close);

    final settings = PrismSettingsController(gateway: gateway);
    addTearDown(settings.dispose);

    await settings.load();
    expect(settings.route.provider, 'commandcode');
    expect(settings.route.authenticated, isFalse);

    final error = await settings.saveKey('commandcode', 'sk-test-1234');
    expect(error, isNull);
    expect(settings.route.authenticated, isTrue);
    expect(settings.route.keyHint, isNotEmpty);
    final hintAfterSave = settings.route.keyHint;

    // Leaving settings does not reset anything: the controller keeps the route.
    await settings.refreshCatalog();
    expect(
      settings.route.authenticated,
      isTrue,
      reason: 'catalog refresh must not clear the key status',
    );
    expect(settings.route.keyHint, hintAfterSave);
    expect(settings.route.provider, 'commandcode');

    // Coming back and reloading the whole snapshot keeps the same picture.
    await settings.load();
    expect(settings.route.authenticated, isTrue);
    expect(settings.route.keyHint, hintAfterSave);

    // The key was never applied twice.
    expect(gateway.saveKeyCalls, hasLength(1));
  });

  test('catalog refresh keeps the selected provider and model', () async {
    final gateway = FakeGateway(
      provider: 'commandcode',
      model: 'deepseek/deepseek-v4.1-flash',
      modelIds: const <String>[
        'deepseek/deepseek-v4.1-flash',
        'deepseek/deepseek-v4.1',
      ],
      providerAuthenticated: true,
    );
    addTearDown(gateway.close);

    final settings = PrismSettingsController(gateway: gateway);
    addTearDown(settings.dispose);

    await settings.load();
    await settings.refreshCatalog();

    expect(settings.route.provider, 'commandcode');
    expect(settings.route.model, 'deepseek/deepseek-v4.1-flash');
    expect(
      settings.route.models.map((m) => m.id),
      contains('deepseek/deepseek-v4.1'),
    );
  });
}
