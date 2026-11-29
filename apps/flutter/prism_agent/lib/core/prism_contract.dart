/// The request shape this client sends to `prism.execute`.
///
/// The contract lives in `tui_gateway/contracts/prism.py` (`PrismExecuteParams`).
/// The handler is registered by `prism_cli.main` on the `serve` path
/// (`register_prism_gateway_handlers()`), which is exactly the gateway this
/// client starts; the answer is streamed back as `prism.execution.delta` /
/// `prism.execution.reasoning` / `prism.execution.tool` and finalised by the
/// RPC result.
///
/// Attachments travel as paths plus metadata (`path`, `filename`, `size`,
/// `mime_type`); the core reads the bytes from the local disk, validates them
/// and builds provider content. The inline `data_base64` form of the contract
/// is accepted for older clients, but this client never puts file bytes on the
/// JSON-RPC wire.
///
/// Mode and action catalogs ARE wired: `mode_id` is the mode the header chip
/// shows and `action_id` is the action picked from `prism.actions.catalog` for
/// that mode (`mode_catalog.dart`, `ChatController.loadModes`). The chosen
/// mode also survives a restart in the client state file
/// (`PrismModeStore.write` / `ChatController.restoreSavedMode`), not in the
/// request: Core owns the turn's mode from `mode_id` on the wire.
///
/// Approval round-trips are handled by `ChatController` and
/// `lib/core/approval.dart`: a server→client `approval` request becomes a card
/// in the feed and is answered with `approval.respond`.
///
/// Provider and model are NOT part of this request. `prism.model.select`
/// persists the pair in `prism.route`, and the core resolves every turn from
/// that saved route (`_prism_route_state` in `tui_gateway/methods_prism.py`),
/// so the header, the composer and the actual turn read one source of truth.
/// The contract is `extra="forbid"`: a `provider` or `model` key here answers
/// JSON-RPC 4000 before the handler runs (this is exactly what broke 0.1.10.27).
library;

import 'attachments.dart';
import 'debug_log.dart';

class PrismExecuteRequest {
  const PrismExecuteRequest({
    required this.input,
    required this.storedSessionId,
    required this.runtimeSessionId,
    required this.executionId,
    this.modeId = 'universal',
    this.actionId,
    this.capabilities = const <String>[],
    this.workspaceRoot,
    this.reasoningLevel,
    this.debug,
    this.attachments = const <PrismAttachment>[],
  });

  final String input;
  final String storedSessionId;
  final String runtimeSessionId;
  final String executionId;
  final String modeId;

  /// Catalog action id for [modeId]; null means a plain turn. Core rejects an
  /// action that does not belong to the mode (`prism_core/actions.py`), so the
  /// controller clears it whenever the mode changes or a turn is sent.
  final String? actionId;

  /// An empty list is deliberate: Prism Core then applies the mode's own
  /// default capability set (see `_effective_prism_capabilities`).
  final List<String> capabilities;

  final String? workspaceRoot;

  /// One of `off|low|medium|high|xhigh|max` (`ultra` is normalized to `max`
  /// inside the core). `null` leaves the core default.
  final String? reasoningLevel;

  /// The levels `prism.execute` accepts on the wire. `ultra` is deliberately
  /// absent: the core accepts it as an input alias only, and the client sends
  /// the canonical level instead.
  static const List<String> acceptedReasoningLevels = <String>[
    'off',
    'low',
    'medium',
    'high',
    'xhigh',
    'max',
  ];

  /// Where a refused reasoning level is reported; null in tests.
  final DebugLog? debug;

  /// Files attached to this turn; empty means a text-only message.
  final List<PrismAttachment> attachments;

  Map<String, dynamic> toParams() {
    final workspace = <String, dynamic>{};
    final root = workspaceRoot?.trim();
    if (root != null && root.isNotEmpty) {
      workspace['workspace_root'] = root;
    }
    final level = reasoningLevel == null ? null : _wireReasoningLevel();
    final action = actionId?.trim();
    return <String, dynamic>{
      'mode_id': modeId,
      'input': input,
      'session_id': storedSessionId,
      'runtime_session_id': runtimeSessionId,
      'execution_id': executionId,
      'capabilities': capabilities,
      'workspace': workspace,
      'attachments': <Map<String, dynamic>>[
        for (final attachment in attachments) attachment.toJson(),
      ],
      if (action != null && action.isNotEmpty) 'action_id': action,
      'reasoning_level': ?level,
    };
  }

  /// The level this request may carry, or null to let the core apply its own.
  ///
  /// A value outside the vocabulary (an old `none` from a core that reported
  /// disabled thinking, `ultra`, or junk) is never sent: the core would answer
  /// 4002 and the whole turn would fail. It is dropped and reported honestly
  /// through [debug]. The diagnostic leaves out the Russian refusal text on
  /// purpose: the guard keeps every literal outside the catalog Russian-free, and a
  /// log line is service text, not interface copy.
  String? _wireReasoningLevel() {
    final raw = reasoningLevel?.trim().toLowerCase();
    if (raw == null || raw.isEmpty) {
      return null;
    }
    if (raw == 'none') {
      return 'off';
    }
    if (acceptedReasoningLevels.contains(raw)) {
      return raw;
    }
    debug?.warning(
      'reasoning level «$raw» is not one of $acceptedReasoningLevels; '
      'not sent, the core applies its own level',
    );
    return null;
  }
}
