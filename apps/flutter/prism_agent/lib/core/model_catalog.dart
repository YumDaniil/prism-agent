/// Provider model catalog as the core reports it in `config.get` /
/// `prism.model.select`.
///
/// The payload is additive on the Python side (`tui_gateway/methods_config.py`,
/// `tui_gateway/methods_prism.py`): `model`, `model_label`, `reasoning_level`,
/// `models` (`[{id, label}]`) and `model_count`. A missing catalog is an empty
/// list and `model_count: 0` — never a guessed number.
class ModelOption {
  const ModelOption({
    required this.id,
    required this.label,
    this.provider = '',
  });

  final String id;
  final String label;
  final String provider;

  static List<ModelOption> parseList(Object? raw, {String provider = ''}) {
    if (raw is! List) {
      return const <ModelOption>[];
    }
    final seen = <String>{};
    final options = <ModelOption>[];
    for (final item in raw) {
      String? id;
      String? label;
      if (item is Map) {
        final rawId = item['id'];
        final rawLabel = item['label'];
        if (rawId is String && rawId.trim().isNotEmpty) {
          id = rawId.trim();
          label = rawLabel is String && rawLabel.trim().isNotEmpty
              ? rawLabel.trim()
              : id;
        }
      } else if (item is String && item.trim().isNotEmpty) {
        id = item.trim();
        label = id;
      }
      if (id == null || !seen.add(id)) {
        continue;
      }
      options.add(ModelOption(id: id, label: label!, provider: provider));
    }
    return options;
  }
}

/// Models that share one provider id, in the order the core reported them.
class ModelProviderGroup {
  const ModelProviderGroup({required this.provider, required this.models});

  final String provider;
  final List<ModelOption> models;
}

/// Groups the flat `models` list from the core by provider without reordering
/// or de-duplicating: the picker must show exactly what the core sent.
List<ModelProviderGroup> groupModelsByProvider(List<ModelOption> models) {
  final order = <String>[];
  final byProvider = <String, List<ModelOption>>{};
  for (final model in models) {
    final id = model.provider.trim();
    if (!byProvider.containsKey(id)) {
      order.add(id);
      byProvider[id] = <ModelOption>[];
    }
    byProvider[id]!.add(model);
  }
  return <ModelProviderGroup>[
    for (final id in order)
      ModelProviderGroup(provider: id, models: byProvider[id]!),
  ];
}

/// One decoded `config.get` / `prism.model.select` payload.
class ModelCatalogSnapshot {
  const ModelCatalogSnapshot({
    this.model,
    this.modelLabel,
    this.provider,
    this.reasoningLevel,
    this.models = const <ModelOption>[],
    this.modelCount,
  });

  final String? model;
  final String? modelLabel;
  final String? provider;
  final String? reasoningLevel;
  final List<ModelOption> models;

  /// `null` means the core did not report a count (an older build); `0` is a
  /// real empty catalog. The header distinguishes the two.
  final int? modelCount;

  factory ModelCatalogSnapshot.fromJson(Map<String, dynamic> payload) {
    final rawProvider = payload['provider'];
    final provider = rawProvider is String ? rawProvider.trim() : '';
    final rawModel = payload['model'];
    final model = rawModel is String ? rawModel.trim() : '';
    final rawLabel = payload['model_label'];
    final label = rawLabel is String ? rawLabel.trim() : '';
    final rawReasoning = payload['reasoning_level'];
    final reasoning = rawReasoning is String ? rawReasoning.trim() : '';

    final rawModels = payload['models'];
    List<ModelOption> models;
    int? count;
    if (rawModels is List) {
      models = ModelOption.parseList(rawModels, provider: provider);
      final rawCount = payload['model_count'];
      count = rawCount is int && rawCount >= 0 ? rawCount : models.length;
    } else {
      models = const <ModelOption>[];
      final rawCount = payload['model_count'];
      count = rawCount is int && rawCount >= 0 ? rawCount : null;
    }

    return ModelCatalogSnapshot(
      model: model.isEmpty ? null : model,
      modelLabel: label.isEmpty ? (model.isEmpty ? null : model) : label,
      provider: provider.isEmpty ? null : provider,
      reasoningLevel: reasoning.isEmpty ? null : reasoning,
      models: models,
      modelCount: count,
    );
  }
}
