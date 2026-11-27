import 'mode_store.dart';

/// A named snapshot of the settings a new chat starts with.
///
/// Mirrors `PrismSettingsPreset` (`PrismSettingsPresets.swift`): the model and
/// reasoning level plus the optional response limits. Applying a preset never
/// rewrites chats that are already open or saved.
class PrismSettingsPreset {
  const PrismSettingsPreset({
    required this.id,
    required this.name,
    this.provider = '',
    this.model = '',
    this.reasoningLevel = 'off',
    this.maxToolSteps,
    this.maxResponseTokens,
    required this.createdAt,
  });

  final String id;
  final String name;
  final String provider;
  final String model;
  final String reasoningLevel;
  final int? maxToolSteps;
  final int? maxResponseTokens;
  final DateTime createdAt;

  bool get hasModel => provider.isNotEmpty && model.isNotEmpty;

  static const Set<String> _reasoningLevels = <String>{
    'off',
    'low',
    'medium',
    'high',
    'xhigh',
    'max',
  };

  /// True when the preset carries no model, reasoning or limit to apply.
  bool get isEmpty =>
      !hasModel && maxToolSteps == null && maxResponseTokens == null;

  static int _sequence = 0;

  /// Creates a preset with a stable, sortable id; no UUID package is needed.
  factory PrismSettingsPreset.create({
    required String name,
    String provider = '',
    String model = '',
    String reasoningLevel = 'off',
    int? maxToolSteps,
    int? maxResponseTokens,
  }) {
    final now = DateTime.now();
    _sequence += 1;
    return PrismSettingsPreset(
      id: '${now.microsecondsSinceEpoch}-$_sequence',
      name: name.trim(),
      provider: provider.trim(),
      model: model.trim(),
      reasoningLevel: reasoningLevel.trim().isEmpty
          ? 'off'
          : reasoningLevel.trim().toLowerCase(),
      maxToolSteps: maxToolSteps,
      maxResponseTokens: maxResponseTokens,
      createdAt: now,
    );
  }

  factory PrismSettingsPreset.fromJson(Object? raw) {
    final map = raw is Map ? raw : const <String, dynamic>{};
    int? optionalInt(String key, int minimum, int maximum) {
      final value = map[key];
      if (value is! int || value < minimum || value > maximum) {
        return null;
      }
      return value;
    }

    final created = map['created_at']?.toString().trim() ?? '';
    final rawReasoning =
        map['reasoning_level']?.toString().trim().toLowerCase() ?? 'off';
    return PrismSettingsPreset(
      id: map['id']?.toString().trim() ?? '',
      name: map['name']?.toString().trim() ?? '',
      provider: map['provider']?.toString().trim() ?? '',
      model: map['model']?.toString().trim() ?? '',
      reasoningLevel: _reasoningLevels.contains(rawReasoning)
          ? rawReasoning
          : 'off',
      maxToolSteps: optionalInt('max_tool_steps', 1, 100),
      maxResponseTokens: optionalInt('max_response_tokens', 128, 32768),
      createdAt:
          DateTime.tryParse(created) ?? DateTime.fromMillisecondsSinceEpoch(0),
    );
  }

  Map<String, dynamic> toJson() {
    return <String, dynamic>{
      'id': id,
      'name': name,
      'provider': provider,
      'model': model,
      'reasoning_level': reasoningLevel,
      'max_tool_steps': maxToolSteps,
      'max_response_tokens': maxResponseTokens,
      'created_at': createdAt.toIso8601String(),
    };
  }

  /// Parses the stored list, trimming names and dropping entries that have no
  /// usable name or id — the same forgiveness as the reference store.
  static List<PrismSettingsPreset> listFromJson(Object? raw) {
    if (raw is! List) {
      return const <PrismSettingsPreset>[];
    }
    final presets = <PrismSettingsPreset>[];
    final seen = <String>{};
    for (final row in raw) {
      final preset = PrismSettingsPreset.fromJson(row);
      if (preset.name.isEmpty || preset.id.isEmpty || !seen.add(preset.id)) {
        continue;
      }
      presets.add(preset);
    }
    return List<PrismSettingsPreset>.unmodifiable(presets);
  }
}

/// Reads and writes presets through the client state file, so the mode,
/// language and preset list never overwrite one another.
class PrismSettingsPresetsStore {
  const PrismSettingsPresetsStore(this.modeStore);

  final PrismModeStore modeStore;

  Future<List<PrismSettingsPreset>> load() async {
    final raw = await modeStore.readSettingsPresets();
    return PrismSettingsPreset.listFromJson(raw);
  }

  Future<void> save(List<PrismSettingsPreset> presets) async {
    await modeStore.writeSettingsPresets(<Map<String, dynamic>>[
      for (final preset in presets)
        if (preset.name.isNotEmpty) preset.toJson(),
    ]);
  }
}
