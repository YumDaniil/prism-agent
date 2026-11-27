import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/settings_controller.dart';

import 'support/fake_gateway.dart';

PrismUsagePrice _price(double input) {
  return PrismUsagePrice(
    provider: 'anthropic',
    model: 'model-a',
    inputPerMillionUsd: input,
    outputPerMillionUsd: 0,
  );
}

void main() {
  test(
    'price writes are serialized so the last edit reaches the core last',
    () async {
      final firstGate = Completer<void>();
      final secondGate = Completer<void>();
      final gateway = FakeGateway(
        usagePricesSetGates: <Completer<void>>[firstGate, secondGate],
      );
      final controller = PrismSettingsController(gateway: gateway);
      addTearDown(controller.dispose);

      final firstSave = controller.saveUsagePrices(<PrismUsagePrice>[
        _price(2),
      ]);
      final secondSave = controller.saveUsagePrices(<PrismUsagePrice>[
        _price(2.5),
      ]);
      await pumpEventQueue();

      // Nothing has reached the core yet: the first request is held open.
      expect(gateway.usagePricesSetCalls, isEmpty);
      // The screen already shows the newest edit.
      expect(controller.usagePrices.single.inputPerMillionUsd, 2.5);

      firstGate.complete();
      await pumpEventQueue();
      // The second write is not dispatched while the first is still in flight.
      expect(gateway.usagePricesSetCalls, hasLength(1));

      secondGate.complete();
      await pumpEventQueue();
      expect(await firstSave, isTrue);
      expect(await secondSave, isTrue);
      expect(gateway.usagePricesSetCalls, hasLength(2));

      final last = gateway.usagePricesSetCalls.last['prices'] as List;
      expect(
        (last.single as Map<String, dynamic>)['input_per_million_usd'],
        2.5,
      );
      expect(controller.usagePrices.single.inputPerMillionUsd, 2.5);
    },
  );
}
