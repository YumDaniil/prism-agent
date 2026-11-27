import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/usage_pricing.dart';

PrismUsageSnapshot _snapshot({
  int input = 0,
  int output = 0,
  int cacheRead = 0,
  int cacheWrite = 0,
  double coreCost = 0,
  String costStatus = 'unknown',
}) {
  return PrismUsageSnapshot(
    available: true,
    inputTokens: input,
    outputTokens: output,
    cacheReadTokens: cacheRead,
    cacheWriteTokens: cacheWrite,
    totalTokens: input + output,
    estimatedCostUsd: coreCost,
    costStatus: costStatus,
  );
}

void main() {
  test('cost is input/1e6 × input price + output/1e6 × output price', () {
    final estimate = estimatePrismUsageCost(
      snapshot: _snapshot(input: 1000000, output: 500000),
      price: const PrismUsagePrice(
        provider: 'anthropic',
        model: 'model-a',
        inputPerMillionUsd: 3,
        outputPerMillionUsd: 15,
      ),
    );

    expect(estimate, isNotNull);
    expect(estimate!.inputCostUsd, 3);
    expect(estimate.outputCostUsd, 7.5);
    expect(estimate.totalCostUsd, 10.5);
  });

  test('a different price pair changes only the money, not the tokens', () {
    final snapshot = _snapshot(input: 2000000, output: 250000);
    final cheap = estimatePrismUsageCost(
      snapshot: snapshot,
      price: const PrismUsagePrice(
        provider: 'p',
        model: 'm',
        inputPerMillionUsd: 0.28,
        outputPerMillionUsd: 0.42,
      ),
    )!;
    final expensive = estimatePrismUsageCost(
      snapshot: snapshot,
      price: const PrismUsagePrice(
        provider: 'p',
        model: 'm',
        inputPerMillionUsd: 2.5,
        outputPerMillionUsd: 10,
      ),
    )!;

    expect(cheap.totalCostUsd, closeTo(0.56 + 0.105, 1e-12));
    expect(expensive.totalCostUsd, 5.0 + 2.5);
    expect(snapshot.inputTokens, 2000000);
    expect(snapshot.outputTokens, 250000);
  });

  test('no user price is null, never a fabricated zero', () {
    expect(
      estimatePrismUsageCost(
        snapshot: _snapshot(input: 1000, output: 500),
        price: null,
      ),
      isNull,
    );
  });

  test('the core estimate is only usable when it is priced and labelled', () {
    expect(_snapshot(coreCost: 0.42).hasCoreCost, isFalse);
    expect(
      _snapshot(coreCost: 0.42, costStatus: 'estimated').hasCoreCost,
      isTrue,
    );
  });

  test('warning starts at 80 % and becomes exceeded at the limit', () {
    expect(
      prismUsageWarningLevel(costUsd: 3.99, limitUsd: 5),
      PrismUsageWarningLevel.normal,
    );
    expect(
      prismUsageWarningLevel(costUsd: 4, limitUsd: 5),
      PrismUsageWarningLevel.approaching,
    );
    expect(
      prismUsageWarningLevel(costUsd: 5, limitUsd: 5),
      PrismUsageWarningLevel.exceeded,
    );
  });

  test('an empty or disabled limit never warns', () {
    for (final level in <PrismUsageWarningLevel>[
      prismUsageWarningLevel(costUsd: 100, limitUsd: null),
      prismUsageWarningLevel(costUsd: 100, limitUsd: 0),
      prismUsageWarningLevel(costUsd: 100, limitUsd: 5, enabled: false),
    ]) {
      expect(level, PrismUsageWarningLevel.normal);
    }
  });

  test('snapshot parses cache counters without pricing them', () {
    final snapshot = PrismUsageSnapshot.fromJson(const <String, dynamic>{
      'available': true,
      'input_tokens': 1000,
      'output_tokens': 200,
      'cache_read_tokens': 300,
      'cache_write_tokens': 40,
      'total_tokens': 1200,
      'api_calls': 2,
      'estimated_cost_usd': 0.5,
      'cost_status': 'estimated',
    });

    expect(snapshot.cacheReadTokens, 300);
    expect(snapshot.cacheWriteTokens, 40);
    final estimate = estimatePrismUsageCost(
      snapshot: snapshot,
      price: const PrismUsagePrice(
        provider: 'p',
        model: 'm',
        inputPerMillionUsd: 1,
        outputPerMillionUsd: 1,
      ),
    )!;
    // Cache tokens are deliberately absent from the formula.
    expect(estimate.totalCostUsd, closeTo(0.0012, 1e-12));
  });

  test('a session with only cache traffic costs nothing in the formula', () {
    final estimate = estimatePrismUsageCost(
      snapshot: _snapshot(cacheRead: 9000000, cacheWrite: 1000000),
      price: const PrismUsagePrice(
        provider: 'p',
        model: 'm',
        inputPerMillionUsd: 100,
        outputPerMillionUsd: 100,
      ),
    )!;

    expect(estimate.totalCostUsd, 0);
    expect(estimate.exactTotalCostUsd, 0);
  });

  test('large token counts stay exact to the cent', () {
    final estimate = estimatePrismUsageCost(
      snapshot: _snapshot(input: 3000000000, output: 1500000000),
      price: const PrismUsagePrice(
        provider: 'p',
        model: 'm',
        inputPerMillionUsd: 0.28,
        outputPerMillionUsd: 0.42,
      ),
    )!;

    expect(estimate.inputCostUsd, closeTo(840, 1e-9));
    expect(estimate.outputCostUsd, closeTo(630, 1e-9));
    expect(estimate.totalCostUsd, 1470);
  });

  test(
    'a tiny per-million rate keeps full precision until display rounding',
    () {
      final estimate = estimatePrismUsageCost(
        snapshot: _snapshot(input: 12345678),
        price: const PrismUsagePrice(
          provider: 'p',
          model: 'm',
          inputPerMillionUsd: 0.0001,
          outputPerMillionUsd: 0,
        ),
      )!;

      expect(estimate.exactTotalCostUsd, closeTo(0.0012345678, 1e-15));
      expect(estimate.totalCostUsd, 0.0012);
    },
  );

  test('cost is rounded to four decimal places', () {
    final estimate = estimatePrismUsageCost(
      snapshot: _snapshot(input: 1234567),
      price: const PrismUsagePrice(
        provider: 'p',
        model: 'm',
        inputPerMillionUsd: 0.1,
        outputPerMillionUsd: 0,
      ),
    )!;

    expect(estimate.exactTotalCostUsd, closeTo(0.1234567, 1e-12));
    expect(estimate.totalCostUsd, 0.1235);
    expect(roundPrismUsd4(1.99995), 2);
    expect(roundPrismUsd4(0.00004), 0);
  });

  test('price fields keep tiny rates and trim ordinary fractions', () {
    expect(formatPrismPriceInput(0.00001), '0.00001');
    expect(formatPrismPriceInput(0.0001), '0.0001');
    expect(formatPrismPriceInput(0.28), '0.28');
    expect(formatPrismPriceInput(3), '3');
    expect(formatPrismPriceInput(1000), '1000');
    expect(formatPrismPriceInput(0), '0');
  });

  test(
    'warning reaches exceeded exactly at 100 % and stays quiet below 80 %',
    () {
      expect(
        prismUsageWarningLevel(costUsd: 3.999, limitUsd: 5),
        PrismUsageWarningLevel.normal,
      );
      expect(
        prismUsageWarningLevel(costUsd: 4.9999, limitUsd: 5),
        PrismUsageWarningLevel.approaching,
      );
      expect(
        prismUsageWarningLevel(costUsd: 5.0001, limitUsd: 5),
        PrismUsageWarningLevel.exceeded,
      );
    },
  );
}
