/// Default model per Prism Core mode.
///
/// The mode owns the default, not the last chat: a Research chat should start
/// with the Research model even if the user last picked a Coder model. The map
/// is keyed by the core's `mode_id`; an unknown mode saved by a future build is
/// ignored instead of breaking the whole dictionary.
///
/// Prism Core stores the map under `prism.mode_default_models` and answers
/// `prism.mode.default_model.get/set`. A core that does not know those methods
/// is reported honestly, and the client keeps the same map in its own state
/// file (`PrismModeStore`) rather than pretending the core saved it.
library;

/// One `provider · model` pair remembered for a mode.
class PrismModeDefaultModel {
  const PrismModeDefaultModel({required this.provider, required this.model});

  final String provider;
  final String model;

  static PrismModeDefaultModel? fromJson(Object? raw) {
    if (raw is! Map) {
      return null;
    }
    final provider = raw['provider']?.toString().trim().toLowerCase() ?? '';
    final model = raw['model']?.toString().trim() ?? '';
    if (provider.isEmpty || model.isEmpty) {
      return null;
    }
    return PrismModeDefaultModel(provider: provider, model: model);
  }

  Map<String, Object?> toJson() => <String, Object?>{
    'provider': provider,
    'model': model,
  };

  @override
  bool operator ==(Object other) =>
      other is PrismModeDefaultModel &&
      other.provider == provider &&
      other.model == model;

  @override
  int get hashCode => Object.hash(provider, model);

  @override
  String toString() => '$provider/$model';
}

/// The per-mode defaults exactly as the core (or the client fallback) stores
/// them. Immutable: every write returns the next map, so a failed save cannot
/// leave a half-updated value on screen.
class PrismModeDefaultModels {
  const PrismModeDefaultModels([
    Map<String, PrismModeDefaultModel> byMode =
        const <String, PrismModeDefaultModel>{},
  ]) : _byMode = byMode;

  static const PrismModeDefaultModels empty = PrismModeDefaultModels();

  final Map<String, PrismModeDefaultModel> _byMode;

  bool get isEmpty => _byMode.isEmpty;

  Map<String, PrismModeDefaultModel> get byMode =>
      Map<String, PrismModeDefaultModel>.unmodifiable(_byMode);

  PrismModeDefaultModel? forMode(String modeId) => _byMode[modeId.trim()];

  /// Returns the next map with [selection] set, or with the mode removed when
  /// [selection] is null.
  PrismModeDefaultModels withSelection(
    String modeId,
    PrismModeDefaultModel? selection,
  ) {
    final id = modeId.trim();
    if (id.isEmpty) {
      return this;
    }
    final next = Map<String, PrismModeDefaultModel>.from(_byMode);
    if (selection == null) {
      next.remove(id);
    } else {
      next[id] = selection;
    }
    return PrismModeDefaultModels(next);
  }

  static PrismModeDefaultModels fromJson(Object? raw) {
    if (raw is! Map) {
      return empty;
    }
    final byMode = <String, PrismModeDefaultModel>{};
    for (final entry in raw.entries) {
      final modeId = entry.key.toString().trim();
      if (modeId.isEmpty) {
        continue;
      }
      final selection = PrismModeDefaultModel.fromJson(entry.value);
      if (selection != null) {
        byMode[modeId] = selection;
      }
    }
    return PrismModeDefaultModels(byMode);
  }

  Map<String, Object?> toJson() => <String, Object?>{
    for (final entry in _byMode.entries) entry.key: entry.value.toJson(),
  };

  @override
  bool operator ==(Object other) {
    if (other is! PrismModeDefaultModels ||
        other._byMode.length != _byMode.length) {
      return false;
    }
    for (final entry in _byMode.entries) {
      if (other._byMode[entry.key] != entry.value) {
        return false;
      }
    }
    return true;
  }

  @override
  int get hashCode => Object.hashAll(
    _byMode.entries.map((entry) => Object.hash(entry.key, entry.value)),
  );
}
