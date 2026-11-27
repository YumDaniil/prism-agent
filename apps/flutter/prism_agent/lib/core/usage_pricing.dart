/// Pricing for the «Расход» section.
///
/// Prism does not ship a provider price table in this client: the person enters
/// two prices (USD per one million input and output tokens), and the section
/// computes `tokens / 1e6 * price`. Cache traffic is displayed as a count only;
/// it is never priced because the person supplied no cache rate.
class PrismUsagePrice {
  const PrismUsagePrice({
    required this.provider,
    required this.model,
    required this.inputPerMillionUsd,
    required this.outputPerMillionUsd,
  });

  final String provider;
  final String model;
  final double inputPerMillionUsd;
  final double outputPerMillionUsd;

  bool matches(String otherProvider, String otherModel) {
    return provider.trim().toLowerCase() ==
            otherProvider.trim().toLowerCase() &&
        model.trim().toLowerCase() == otherModel.trim().toLowerCase();
  }

  factory PrismUsagePrice.fromJson(Object? raw) {
    final map = raw is Map ? raw : const <String, dynamic>{};
    double money(Object? value) {
      if (value is num) {
        return value.toDouble();
      }
      return double.tryParse(value?.toString() ?? '') ?? 0;
    }

    return PrismUsagePrice(
      provider: map['provider']?.toString().trim() ?? '',
      model: map['model']?.toString().trim() ?? '',
      inputPerMillionUsd: money(map['input_per_million_usd']),
      outputPerMillionUsd: money(map['output_per_million_usd']),
    );
  }

  Map<String, dynamic> toJson() {
    return <String, dynamic>{
      'provider': provider,
      'model': model,
      'input_per_million_usd': inputPerMillionUsd,
      'output_per_million_usd': outputPerMillionUsd,
    };
  }
}

/// Counters from `prism.usage.snapshot` for the active chat.
class PrismUsageSnapshot {
  const PrismUsageSnapshot({
    this.available = false,
    this.source = 'local_runtime',
    this.scope = 'session',
    this.model = '',
    this.inputTokens = 0,
    this.outputTokens = 0,
    this.cacheReadTokens = 0,
    this.cacheWriteTokens = 0,
    this.reasoningTokens = 0,
    this.promptTokens = 0,
    this.completionTokens = 0,
    this.totalTokens = 0,
    this.apiCalls = 0,
    this.estimatedCostUsd = 0,
    this.costStatus = '',
    this.costSource = '',
  });

  final bool available;
  final String source;
  final String scope;
  final String model;
  final int inputTokens;
  final int outputTokens;

  /// Billed cache reads/writes. Shown as counts; no price is applied.
  final int cacheReadTokens;
  final int cacheWriteTokens;
  final int reasoningTokens;
  final int promptTokens;
  final int completionTokens;
  final int totalTokens;
  final int apiCalls;

  /// The core's provider-priced estimate. It is only ever shown with the
  /// «по тарифу» label; a user price always wins for the headline cost.
  final double estimatedCostUsd;
  final String costStatus;
  final String costSource;

  bool get hasCoreCost =>
      estimatedCostUsd > 0 && costStatus.isNotEmpty && costStatus != 'unknown';

  factory PrismUsageSnapshot.fromJson(Map<String, dynamic>? json) {
    final data = json ?? const <String, dynamic>{};
    int number(String key) {
      final value = data[key];
      if (value is num) {
        return value.toInt();
      }
      return int.tryParse(value?.toString() ?? '') ?? 0;
    }

    double money(String key) {
      final value = data[key];
      if (value is num) {
        return value.toDouble();
      }
      return double.tryParse(value?.toString() ?? '') ?? 0;
    }

    return PrismUsageSnapshot(
      available: data['available'] == true,
      source: data['source']?.toString().trim().isNotEmpty == true
          ? data['source'].toString().trim()
          : 'local_runtime',
      scope: data['scope']?.toString().trim().isNotEmpty == true
          ? data['scope'].toString().trim()
          : 'session',
      model: data['model']?.toString().trim() ?? '',
      inputTokens: number('input_tokens'),
      outputTokens: number('output_tokens'),
      cacheReadTokens: number('cache_read_tokens'),
      cacheWriteTokens: number('cache_write_tokens'),
      reasoningTokens: number('reasoning_tokens'),
      promptTokens: number('prompt_tokens'),
      completionTokens: number('completion_tokens'),
      totalTokens: number('total_tokens'),
      apiCalls: number('api_calls'),
      estimatedCostUsd: money('estimated_cost_usd'),
      costStatus: data['cost_status']?.toString().trim() ?? '',
      costSource: data['cost_source']?.toString().trim() ?? '',
    );
  }
}

/// The user-priced part of one session.
class PrismUsageEstimate {
  const PrismUsageEstimate({
    required this.inputCostUsd,
    required this.outputCostUsd,
  });

  final double inputCostUsd;
  final double outputCostUsd;

  /// The exact sum before display rounding. Kept separate so precision checks
  /// can see the real arithmetic; [totalCostUsd] is what the section reports.
  double get exactTotalCostUsd => inputCostUsd + outputCostUsd;

  /// The sum rounded to 1/10000 USD — the precision the section displays.
  double get totalCostUsd => roundPrismUsd4(exactTotalCostUsd);
}

/// Rounds USD to four decimal places (`$0.0001`).
///
/// Values at or above 1e12 are returned unchanged: at that magnitude a double
/// no longer has four meaningful fractional digits, and scaling by 10000 would
/// overflow into an infinity.
double roundPrismUsd4(double value) {
  if (!value.isFinite) {
    return 0;
  }
  if (value.abs() >= 1e12) {
    return value;
  }
  return (value * 10000).roundToDouble() / 10000;
}

/// `input × input price / 1e6 + output × output price / 1e6`.
///
/// The token count is multiplied first and divided once, so a small per-million
/// rate on a large token count keeps its significant digits instead of
/// accumulating two rounding steps. Returns `null` when the model has no user
/// price, so the UI can say «цена не задана» instead of inventing a rate or a
/// zero.
PrismUsageEstimate? estimatePrismUsageCost({
  required PrismUsageSnapshot snapshot,
  required PrismUsagePrice? price,
}) {
  if (price == null) {
    return null;
  }
  final input = snapshot.inputTokens < 0 ? 0 : snapshot.inputTokens;
  final output = snapshot.outputTokens < 0 ? 0 : snapshot.outputTokens;
  return PrismUsageEstimate(
    inputCostUsd: input * price.inputPerMillionUsd / 1000000,
    outputCostUsd: output * price.outputPerMillionUsd / 1000000,
  );
}

enum PrismUsageWarningLevel { normal, approaching, exceeded }

/// The single warning rule for the session limit: 80 % is «приближается»,
/// 100 % is «превышен». A null, zero or disabled limit never warns.
PrismUsageWarningLevel prismUsageWarningLevel({
  required double costUsd,
  required double? limitUsd,
  bool enabled = true,
}) {
  if (!enabled || limitUsd == null || limitUsd <= 0) {
    return PrismUsageWarningLevel.normal;
  }
  if (costUsd >= limitUsd) {
    return PrismUsageWarningLevel.exceeded;
  }
  if (costUsd >= limitUsd * 0.8) {
    return PrismUsageWarningLevel.approaching;
  }
  return PrismUsageWarningLevel.normal;
}

/// `$0.0123` under one dollar, `$12.34` at and above it — the reference's
/// `formattedCost` (PrismUsageCost.swift).
String formatPrismUsd(double value) {
  return value < 1
      ? '\$${value.toStringAsFixed(4)}'
      : '\$${value.toStringAsFixed(2)}';
}

/// A price field value: integers without a decimal tail, fractions trimmed.
///
/// Ten decimal places are kept before trimming so a genuinely tiny rate
/// (`0.00001` USD per million) survives a save/reload round-trip instead of
/// being flattened to `0` by a four-place display format.
String formatPrismPriceInput(double value) {
  if (!value.isFinite || value <= 0) {
    return '0';
  }
  if (value == value.truncateToDouble()) {
    return value.toStringAsFixed(0);
  }
  var text = value.toStringAsFixed(10);
  text = text.replaceFirst(RegExp(r'0+$'), '');
  text = text.replaceFirst(RegExp(r'\.$'), '');
  return text.isEmpty ? '0' : text;
}
