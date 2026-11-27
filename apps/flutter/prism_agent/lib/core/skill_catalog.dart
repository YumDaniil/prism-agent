import 'package:flutter/foundation.dart';

import '../i18n/prism_i18n.dart';

import 'gateway_client.dart';

/// One installed skill as `skills.manage` (`action: catalog`) reports it.
///
/// [enabled] is the core's own verdict from the profile's `skills.disabled`
/// list. The read-only surface never flips it: the gateway has no toggle RPC,
/// and `can_toggle` says so.
class PrismSkill {
  const PrismSkill({
    required this.name,
    this.description = '',
    this.category = '',
    this.enabled = true,
    this.content,
    this.path = '',
  });

  final String name;
  final String description;
  final String category;
  final bool enabled;

  /// Instruction text without frontmatter; filled by `action: read`.
  final String? content;
  final String path;

  static PrismSkill? fromJson(Object? raw) {
    final map = raw is Map ? raw : null;
    if (map == null) {
      return null;
    }
    final name = map['name']?.toString().trim() ?? '';
    if (name.isEmpty) {
      return null;
    }
    return PrismSkill(
      name: name,
      description: map['description']?.toString().trim() ?? '',
      category: map['category']?.toString().trim() ?? '',
      enabled: map['enabled'] != false,
      content: map['content']?.toString(),
      path: map['path']?.toString().trim() ?? '',
    );
  }

  PrismSkill withContent(String text) {
    return PrismSkill(
      name: name,
      description: description,
      category: category,
      enabled: enabled,
      content: text,
      path: path,
    );
  }
}

/// Reads the profile's skills through `skills.manage`.
///
/// * `{"action": "catalog"}` → every installed skill, including disabled ones.
/// * `{"action": "read", "name": …}` → the same row plus the instruction text.
///
/// The gateway answers `can_toggle: false`, so this controller exposes no
/// setter and the UI explains that the list is read-only instead of drawing a
/// switch that cannot work.
class PrismSkillCatalogController extends ChangeNotifier {
  PrismSkillCatalogController({required this.gateway});

  final GatewayConnection gateway;

  List<PrismSkill> _skills = const <PrismSkill>[];
  bool _loading = false;
  String? _error;
  String _query = '';
  PrismSkill? _selected;
  bool _detailLoading = false;
  String? _detailError;
  bool _canToggle = false;
  bool _disposed = false;

  List<PrismSkill> get skills => _skills;
  bool get loading => _loading;
  String? get error => _error;
  String get query => _query;
  PrismSkill? get selected => _selected;
  bool get detailLoading => _detailLoading;
  String? get detailError => _detailError;
  bool get canToggle => _canToggle;

  /// Skills matching [query] by name or description, case-insensitively.
  List<PrismSkill> get visibleSkills {
    final needle = _query.trim().toLowerCase();
    if (needle.isEmpty) {
      return _skills;
    }
    return _skills
        .where(
          (skill) =>
              skill.name.toLowerCase().contains(needle) ||
              skill.description.toLowerCase().contains(needle),
        )
        .toList(growable: false);
  }

  /// The visible skills grouped by the core's category, in catalog order.
  Map<String, List<PrismSkill>> get groups {
    final grouped = <String, List<PrismSkill>>{};
    for (final skill in visibleSkills) {
      final category = skill.category.isEmpty
          ? tr('skills.error.no_category')
          : skill.category;
      grouped.putIfAbsent(category, () => <PrismSkill>[]).add(skill);
    }
    return grouped;
  }

  void setQuery(String value) {
    if (_query == value) {
      return;
    }
    _query = value;
    _notify();
  }

  Future<void> load() async {
    if (_disposed) {
      return;
    }
    _loading = true;
    _error = null;
    _notify();
    try {
      final payload = await gateway.call('skills.manage', <String, dynamic>{
        'action': 'catalog',
      });
      final rows = <PrismSkill>[];
      final raw = payload['catalog'];
      if (raw is List) {
        for (final entry in raw) {
          final skill = PrismSkill.fromJson(entry);
          if (skill != null) {
            rows.add(skill);
          }
        }
      }
      _skills = List<PrismSkill>.unmodifiable(rows);
      _canToggle = payload['can_toggle'] == true;
      // A skill that disappeared between reads must not leave its stale text on
      // screen; a still-present one is re-read on open anyway.
      final selected = _selected;
      if (selected != null &&
          !_skills.any((skill) => skill.name == selected.name)) {
        _selected = null;
      }
    } on GatewayRpcException catch (error) {
      _error = error.isMethodNotFound
          ? tr('skills.error.unsupported')
          : tr('skills.error.list_failed', args: {'error': error.message});
    } on GatewayException catch (error) {
      _error = tr('skills.error.list_failed', args: {'error': error.message});
    } finally {
      _loading = false;
      _notify();
    }
  }

  /// Opens [skill] and reads its instruction text. A cached body is shown
  /// immediately; the read still runs so an edited `SKILL.md` is not stale.
  Future<void> open(PrismSkill skill) async {
    if (_disposed) {
      return;
    }
    _selected = skill;
    _detailError = null;
    _detailLoading = skill.content == null;
    _notify();
    try {
      final payload = await gateway.call('skills.manage', <String, dynamic>{
        'action': 'read',
        'name': skill.name,
      });
      if (_disposed) {
        return;
      }
      final read = PrismSkill.fromJson(payload);
      if (read == null) {
        _detailError = tr(
          'skills.error.empty_answer',
          args: {'name': skill.name},
        );
        return;
      }
      final body = read.content?.trim() ?? '';
      if (body.isEmpty) {
        _detailError = tr(
          'skills.error.no_instruction',
          args: {'name': skill.name},
        );
        _selected = read.withContent('');
        return;
      }
      _selected = read.withContent(body);
    } on GatewayRpcException catch (error) {
      _detailError = error.isMethodNotFound
          ? tr('skills.error.detail_unsupported')
          : tr('skills.error.read_failed', args: {'error': error.message});
    } on GatewayException catch (error) {
      _detailError = tr(
        'skills.error.read_failed',
        args: {'error': error.message},
      );
    } finally {
      _detailLoading = false;
      _notify();
    }
  }

  void close() {
    if (_selected == null && _detailError == null) {
      return;
    }
    _selected = null;
    _detailError = null;
    _detailLoading = false;
    _notify();
  }

  void _notify() {
    if (!_disposed) {
      notifyListeners();
    }
  }

  @override
  void dispose() {
    _disposed = true;
    super.dispose();
  }
}
