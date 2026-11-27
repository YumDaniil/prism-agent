/// Modes and the per-mode action catalog Prism Core reports over RPC.
///
/// Both lists are data from the core — the client never keeps its own action
/// list. `prism.capabilities.list` answers `{modes: [{mode_id, label,
/// capabilities}]}` and `prism.actions.catalog` answers `{mode, actions: [{id,
/// title, hint, instruction}]}` (`tui_gateway/methods_prism.py`,
/// `prism_core/actions.py`). An unknown or missing catalog is shown as an
/// honest empty state, never as invented rows.
library;

import '../i18n/prism_i18n.dart';

/// One mode from `prism.capabilities.list`.
class PrismCoreMode {
  const PrismCoreMode({
    required this.id,
    required this.label,
    this.capabilities = const <String>[],
  });

  /// `mode_id` sent to `prism.execute`, e.g. `universal` or `coder`.
  final String id;

  /// The core's own label; falls back to [id] when the core omitted it.
  final String label;

  final List<String> capabilities;

  /// Parses the `modes` array. Rows without a usable id are skipped: a mode
  /// the client cannot address must not appear in the picker.
  static List<PrismCoreMode> listFromPayload(Object? raw) {
    final rows = <PrismCoreMode>[];
    if (raw is! List) {
      return const <PrismCoreMode>[];
    }
    final seen = <String>{};
    for (final item in raw) {
      if (item is! Map) {
        continue;
      }
      final id = item['mode_id']?.toString().trim() ?? '';
      if (id.isEmpty || !seen.add(id)) {
        continue;
      }
      final label = item['label']?.toString().trim() ?? '';
      final capabilities = <String>[
        if (item['capabilities'] is List)
          for (final capability in item['capabilities'] as List)
            if (capability.toString().trim().isNotEmpty)
              capability.toString().trim(),
      ];
      rows.add(
        PrismCoreMode(
          id: id,
          label: label.isEmpty ? id : label,
          capabilities: List<String>.unmodifiable(capabilities),
        ),
      );
    }
    return List<PrismCoreMode>.unmodifiable(rows);
  }

  @override
  bool operator ==(Object other) =>
      other is PrismCoreMode &&
      other.id == id &&
      other.label == label &&
      _sameList(other.capabilities, capabilities);

  @override
  int get hashCode => Object.hash(id, label, Object.hashAll(capabilities));

  static bool _sameList(List<String> a, List<String> b) {
    if (a.length != b.length) {
      return false;
    }
    for (var index = 0; index < a.length; index++) {
      if (a[index] != b[index]) {
        return false;
      }
    }
    return true;
  }
}

/// One action of a mode from `prism.actions.catalog`.
///
/// The copy is the core's: [title] is what the picker shows, [hint] explains
/// the action under it, and [instruction] is what the model receives as a
/// separate control — the client never concatenates it into the message.
class PrismModeAction {
  const PrismModeAction({
    required this.id,
    required this.title,
    this.hint = '',
    this.instruction = '',
  });

  final String id;
  final String title;
  final String hint;
  final String instruction;

  /// Parses the `actions` array. An entry without an id cannot be sent back,
  /// so it is dropped rather than shown as a dead row.
  static List<PrismModeAction> listFromPayload(Object? raw) {
    final rows = <PrismModeAction>[];
    if (raw is! List) {
      return const <PrismModeAction>[];
    }
    final seen = <String>{};
    for (final item in raw) {
      if (item is! Map) {
        continue;
      }
      final id = item['id']?.toString().trim() ?? '';
      if (id.isEmpty || !seen.add(id)) {
        continue;
      }
      final title = item['title']?.toString().trim() ?? '';
      rows.add(
        PrismModeAction(
          id: id,
          title: title.isEmpty ? id : title,
          hint: item['hint']?.toString().trim() ?? '',
          instruction: item['instruction']?.toString().trim() ?? '',
        ),
      );
    }
    return List<PrismModeAction>.unmodifiable(rows);
  }

  @override
  bool operator ==(Object other) =>
      other is PrismModeAction &&
      other.id == id &&
      other.title == title &&
      other.hint == hint &&
      other.instruction == instruction;

  @override
  int get hashCode => Object.hash(id, title, hint, instruction);
}

/// Why `prism.capabilities.list` could not be shown.
enum PrismModeCatalogFailure {
  /// This core build does not register `prism.capabilities.list`.
  unsupported,

  /// The call failed for another reason (transport, malformed answer).
  unavailable,
}

/// Why `prism.actions.catalog` could not be shown for a mode.
///
/// Mirrors the reference's `PrismActionCatalogFailure`
/// (`Models.swift:220–228`) so both clients explain a refusal the same way.
enum PrismActionCatalogFailure {
  /// The core answered `unsupported` / does not know the method.
  unsupported,

  /// The catalog did not answer within the client budget.
  timedOut,

  /// Transport, malformed answer, or another RPC failure.
  unavailable,
}

/// Plain-language explanation of a missing action catalog. The client never
/// shows a raw JSON-RPC code here: it would not tell the user that the list is
/// stale and has to be picked again.
String prismActionFailureMessage(PrismActionCatalogFailure failure) {
  switch (failure) {
    case PrismActionCatalogFailure.unsupported:
      return tr('mode.error.actions_unavailable');
    case PrismActionCatalogFailure.timedOut:
      return tr('mode.error.timeout');
    case PrismActionCatalogFailure.unavailable:
      return tr('mode.error.actions_failed');
  }
}

/// Whether [error] is the core refusing the method, rather than failing.
bool prismCatalogUnsupported({required int? code, required String message}) {
  if (code == -32601) {
    return true;
  }
  final normalized = message.trim().toLowerCase();
  return normalized == 'unsupported' ||
      normalized == 'not_supported' ||
      normalized == 'unsupported_mode';
}

/// Reference copy for the five production modes (`Views.swift:3240–3246`).
///
/// Only a description: the label always comes from the core. An unknown mode
/// returns null so the picker shows no invented sentence under it.
String? prismModeDescription(String modeId) {
  switch (modeId) {
    case 'universal':
      return tr('mode.desc.universal');
    case 'coder':
      return tr('mode.desc.coder');
    case 'research':
      return tr('mode.desc.research');
    case 'automation':
      return tr('mode.desc.automation');
    case 'documents':
      return tr('mode.desc.documents');
    default:
      return null;
  }
}

/// Label used until the core's catalog answers, and for a mode the catalog
/// does not list. The ids are the contract's; the words are the core's own
/// labels (`prism_modes`), not a promise that the mode exists.
String prismModeFallbackLabel(String modeId) {
  switch (modeId) {
    case 'universal':
      return tr('mode.label.universal');
    case 'coder':
      return tr('mode.label.coder');
    case 'research':
      return tr('mode.label.research');
    case 'automation':
      return tr('mode.label.automation');
    case 'documents':
      return tr('mode.label.documents');
    default:
      return modeId;
  }
}

/// English UI translates the five built-in mode names even though Core reports
/// its own Russian labels; an unknown mode keeps the core's label verbatim.
String prismModeDisplayLabel(String modeId, String coreLabel) {
  if (!PrismI18n.instance.isEnglish) {
    return coreLabel;
  }
  final translated = prismModeFallbackLabel(modeId);
  return translated == modeId ? coreLabel : translated;
}
