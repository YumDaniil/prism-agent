import 'package:flutter/foundation.dart';

import '../i18n/prism_i18n.dart';

import 'gateway_client.dart';

/// Capabilities Prism Core grants a mode when the client sends no explicit
/// list (`_PRISM_IMPLICIT_CAPABILITIES` in `tui_gateway/methods_prism.py`).
///
/// Everything a mode declares outside this set — browser control, external MCP
/// tools, network writes, publishing and scheduling — is opt-in: Core leaves it
/// out of the default set. The settings toggle must therefore start off and the
/// id may only travel to `prism.execute` after an explicit «on», otherwise
/// editing one permission would silently grant the others.
const Set<String> prismDefaultCapabilities = <String>{
  'file_read',
  'file_write',
  'file_delete',
  'document_read',
  'document_write',
  'terminal_execute',
  'web_search',
  'web_extract',
  'memory_read',
  'memory_write',
  'session_state_read',
  'delegate',
};

bool prismCapabilityEnabledByDefault(String capabilityId) =>
    prismDefaultCapabilities.contains(capabilityId);

/// One tool inside a core toolset (`tools.list` → `toolsets[].tools[]`).
class PrismToolInfo {
  const PrismToolInfo({required this.name, this.description = ''});

  final String name;
  final String description;
}

/// One row of `tools.list`. The core groups tools into toolsets; that is the
/// only granularity `tools.configure` can enable or disable, so individual
/// tools are displayed read-only.
class PrismToolset {
  const PrismToolset({
    required this.name,
    this.description = '',
    this.toolCount = 0,
    this.enabled = true,
    this.tools = const <PrismToolInfo>[],
  });

  final String name;
  final String description;
  final int toolCount;
  final bool enabled;
  final List<PrismToolInfo> tools;

  PrismToolset copyWith({bool? enabled}) {
    return PrismToolset(
      name: name,
      description: description,
      toolCount: toolCount,
      enabled: enabled ?? this.enabled,
      tools: tools,
    );
  }

  static PrismToolset? fromJson(Object? raw) {
    final map = raw is Map ? raw : null;
    if (map == null) {
      return null;
    }
    final name = map['name']?.toString().trim() ?? '';
    if (name.isEmpty) {
      return null;
    }
    final tools = <PrismToolInfo>[];
    final rawTools = map['tools'];
    if (rawTools is List) {
      for (final entry in rawTools) {
        if (entry is Map) {
          final toolName = entry['name']?.toString().trim() ?? '';
          if (toolName.isNotEmpty) {
            tools.add(
              PrismToolInfo(
                name: toolName,
                description: entry['description']?.toString().trim() ?? '',
              ),
            );
          }
        } else if (entry != null) {
          final toolName = entry.toString().trim();
          if (toolName.isNotEmpty) {
            tools.add(PrismToolInfo(name: toolName));
          }
        }
      }
    }
    final reported = map['tool_count'];
    return PrismToolset(
      name: name,
      description: map['description']?.toString().trim() ?? '',
      toolCount: reported is int && reported >= 0 ? reported : tools.length,
      enabled: map['enabled'] != false,
      tools: List<PrismToolInfo>.unmodifiable(tools),
    );
  }
}

/// Reads and toggles the core toolset list.
///
/// `tools.list` and `tools.configure` are pre-existing gateway methods; no
/// client-side defaults are invented. A core without them yields an explicit
/// read-only state instead of an empty-looking list.
class PrismToolsController extends ChangeNotifier {
  PrismToolsController({required this.gateway});

  final GatewayConnection gateway;

  List<PrismToolset> _toolsets = const <PrismToolset>[];
  bool _loading = false;
  String? _error;
  final Set<String> _busy = <String>{};
  bool _disposed = false;

  List<PrismToolset> get toolsets => _toolsets;
  bool get loading => _loading;
  String? get error => _error;
  bool isBusy(String name) => _busy.contains(name);

  Future<void> load() async {
    _loading = true;
    _error = null;
    _notify();
    try {
      // `tools.list` is session-scoped (`_SessionScoped`); `include_disabled`
      // belongs to `cron.manage` and is rejected by the core's strict schema.
      final payload = await gateway.call('tools.list', <String, dynamic>{});
      final rows = <PrismToolset>[];
      final raw = payload['toolsets'];
      if (raw is List) {
        for (final entry in raw) {
          final row = PrismToolset.fromJson(entry);
          if (row != null) {
            rows.add(row);
          }
        }
      }
      rows.sort((a, b) => a.name.compareTo(b.name));
      _toolsets = List<PrismToolset>.unmodifiable(rows);
    } on GatewayRpcException catch (error) {
      _error = error.isMethodNotFound
          ? tr('tools.error.unsupported')
          : tr('tools.error.list_failed', args: {'error': error.message});
    } on GatewayException catch (error) {
      _error = tr('tools.error.list_failed', args: {'error': error.message});
    } finally {
      _loading = false;
      _notify();
    }
  }

  /// Enable or disable one toolset. Returns null on success or a readable
  /// error. The group is the only unit the core exposes.
  Future<String?> setEnabled(
    PrismToolset toolset,
    bool enabled, {
    String? sessionId,
  }) async {
    if (isBusy(toolset.name)) {
      return tr('tools.error.toggle_busy');
    }
    _busy.add(toolset.name);
    _notify();
    try {
      final params = <String, dynamic>{
        'action': enabled ? 'enable' : 'disable',
        'names': <String>[toolset.name],
      };
      if (sessionId != null && sessionId.isNotEmpty) {
        params['session_id'] = sessionId;
      }
      final payload = await gateway.call('tools.configure', params);
      final changed = payload['changed'];
      if (changed is List &&
          !changed.map((value) => value.toString()).contains(toolset.name)) {
        return tr(
          'tools.error.toggle_unconfirmed',
          args: {'name': toolset.name},
        );
      }
      _toolsets = <PrismToolset>[
        for (final row in _toolsets)
          if (row.name == toolset.name) row.copyWith(enabled: enabled) else row,
      ];
      return null;
    } on GatewayRpcException catch (error) {
      return error.isMethodNotFound
          ? tr('tools.error.toggle_unsupported')
          : error.message;
    } on GatewayException catch (error) {
      return error.message;
    } finally {
      _busy.remove(toolset.name);
      _notify();
    }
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
