/// One Prism Core confirmation request.
///
/// The wire shape is the gateway's server→client `approval` request
/// (`tui_gateway/contracts/server_requests.py`, `ApprovalRequestParams`): the
/// core names the action (`command`), the reason (`description`), the tool and
/// the choices it can accept. The same payload may also arrive as a
/// `prism.approval.request` notification on a core that mirrors it; the
/// controller de-duplicates both by the durable `request_id`.
library;

import '../i18n/prism_i18n.dart';

/// Mirrors `PrismApprovalChoice` (`Models.swift:614–628`).
enum PrismApprovalChoice {
  once('once', 'approval.choice.once'),
  session('session', 'approval.choice.session'),
  always('always', 'approval.choice.always'),
  deny('deny', 'approval.choice.deny');

  const PrismApprovalChoice(this.wireValue, this.labelKey);

  final String wireValue;
  final String labelKey;

  /// Button label. `deny` is «Запретить» in this client; the reference says
  /// «Отклонить» but the card's contract is the same one-operation refusal.
  String get label => tr(labelKey);

  bool get isDeny => this == deny;

  static PrismApprovalChoice? fromWire(Object? value) {
    if (value is! String) {
      return null;
    }
    for (final choice in PrismApprovalChoice.values) {
      if (choice.wireValue == value) {
        return choice;
      }
    }
    return null;
  }
}

/// Card lifecycle. `sending` is a local, in-flight state between a tap and the
/// core's answer; the settled states never go back to `pending`.
enum PrismApprovalStatus {
  pending,
  sending,
  approved,
  denied,
  expired,
  withdrawn,
}

/// One request as the feed renders it. Immutable: the controller replaces the
/// list entry, so a card can never be half-updated.
class PrismApprovalRequest {
  const PrismApprovalRequest({
    required this.requestId,
    this.serverRequestId,
    required this.sessionId,
    this.command = '',
    this.description = '',
    this.toolName,
    required this.choices,
    this.replayed = false,
    required this.receivedAt,
    this.timeout = const Duration(seconds: 180),
    this.status = PrismApprovalStatus.pending,
    this.decision,
    this.error,
  });

  /// Durable queue id (`request_id`); survives a reconnect and is the key for
  /// `approval.respond` / `approval.pending`.
  final String requestId;

  /// JSON-RPC id of the legacy `approval` server request (`srq-…`). Present
  /// when the request arrived as a server→client frame, null for an event-only
  /// mirror. Kept for a raw-response fallback on older cores.
  final String? serverRequestId;

  /// Runtime session id the core queued the approval under.
  final String sessionId;

  /// What will actually run: a shell command, a file path, or the redacted
  /// tool arguments the core prepared for the card.
  final String command;

  /// Why the core is asking (human sentence from the tool).
  final String description;

  final String? toolName;

  /// Choices the core offered, in wire order. Always contains `deny`.
  final List<PrismApprovalChoice> choices;

  /// True when the core restored the request after a reconnect.
  final bool replayed;

  final DateTime receivedAt;

  /// The exact window the core waits, from `timeout_seconds`. The fallback is
  /// the reference's three minutes (`PrismApprovalPolicy.timeoutSeconds`).
  final Duration timeout;

  final PrismApprovalStatus status;

  /// The choice that settled the card, when one was sent.
  final PrismApprovalChoice? decision;

  /// Transport error that left the request pending; cleared on the next tap.
  final String? error;

  DateTime get expiresAt => receivedAt.add(timeout);

  bool get isAwaiting =>
      status == PrismApprovalStatus.pending ||
      status == PrismApprovalStatus.sending;

  bool get isSettled => !isAwaiting;

  /// Allow choices the core actually offered, in wire order.
  List<PrismApprovalChoice> get allowChoices =>
      choices.where((choice) => !choice.isDeny).toList(growable: false);

  bool get canDeny => choices.contains(PrismApprovalChoice.deny);

  String get statusLabel {
    switch (status) {
      case PrismApprovalStatus.pending:
        return tr('approval.status.pending');
      case PrismApprovalStatus.sending:
        return tr('approval.status.sending');
      case PrismApprovalStatus.approved:
        return switch (decision) {
          PrismApprovalChoice.session => tr('approval.status.session'),
          PrismApprovalChoice.always => tr('approval.status.always'),
          _ => tr('approval.status.approved'),
        };
      case PrismApprovalStatus.denied:
        return tr('approval.status.denied');
      case PrismApprovalStatus.expired:
        return tr('approval.status.expired');
      case PrismApprovalStatus.withdrawn:
        return tr('approval.status.withdrawn');
    }
  }

  /// The sentence under a settled card. `null` while the buttons are live.
  String? get settlementNote {
    switch (status) {
      case PrismApprovalStatus.pending:
      case PrismApprovalStatus.sending:
        return null;
      case PrismApprovalStatus.approved:
        return tr('approval.note.approved');
      case PrismApprovalStatus.denied:
        return tr('approval.note.denied');
      case PrismApprovalStatus.expired:
        return tr('approval.note.expired');
      case PrismApprovalStatus.withdrawn:
        return tr('approval.note.withdrawn');
    }
  }

  PrismApprovalRequest copyWith({
    String? serverRequestId,
    PrismApprovalStatus? status,
    PrismApprovalChoice? decision,
    String? error,
    bool clearError = false,
  }) {
    return PrismApprovalRequest(
      requestId: requestId,
      serverRequestId: serverRequestId ?? this.serverRequestId,
      sessionId: sessionId,
      command: command,
      description: description,
      toolName: toolName,
      choices: choices,
      replayed: replayed,
      receivedAt: receivedAt,
      timeout: timeout,
      status: status ?? this.status,
      decision: decision ?? this.decision,
      error: clearError ? null : (error ?? this.error),
    );
  }

  /// Decode one approval payload. Returns null when the core omitted the
  /// durable id or the request cannot be shown honestly.
  static PrismApprovalRequest? fromPayload(
    Map<String, dynamic> payload, {
    String? serverRequestId,
    DateTime? receivedAt,
  }) {
    final rawId = payload['request_id'];
    if (rawId is! String || rawId.trim().isEmpty) {
      return null;
    }
    final rawChoices = payload['choices'];
    final choices = <PrismApprovalChoice>[];
    if (rawChoices is List) {
      for (final value in rawChoices) {
        final choice = PrismApprovalChoice.fromWire(value);
        if (choice != null && !choices.contains(choice)) {
          choices.add(choice);
        }
      }
    }
    if (choices.isEmpty) {
      choices.addAll(const <PrismApprovalChoice>[
        PrismApprovalChoice.once,
        PrismApprovalChoice.deny,
      ]);
    } else if (!choices.contains(PrismApprovalChoice.deny)) {
      // Silence is never consent: a card without a refusal button would be a
      // trap, even if a future core forgot to offer one.
      choices.add(PrismApprovalChoice.deny);
    }
    final rawTimeout = payload['timeout_seconds'];
    var seconds = 180.0;
    if (rawTimeout is num && rawTimeout > 0) {
      seconds = rawTimeout.toDouble();
    }
    final rawSession = payload['session_id'];
    return PrismApprovalRequest(
      requestId: rawId.trim(),
      serverRequestId: serverRequestId,
      sessionId: rawSession is String ? rawSession : '',
      command: payload['command'] is String ? payload['command'] as String : '',
      description: payload['description'] is String
          ? payload['description'] as String
          : '',
      toolName:
          payload['tool_name'] is String &&
              (payload['tool_name'] as String).trim().isNotEmpty
          ? (payload['tool_name'] as String).trim()
          : null,
      choices: List<PrismApprovalChoice>.unmodifiable(choices),
      replayed: payload['replayed'] == true,
      receivedAt: receivedAt ?? DateTime.now(),
      timeout: Duration(milliseconds: (seconds * 1000).round()),
    );
  }
}

/// The process-wide auto-approval switches reported by
/// `prism.approvals.get_auto_approve` (`PrismAutoApproveSettings` in the
/// reference). When [enabled] is true the core skips confirmation cards; the
/// chat must say so above the transcript.
class PrismApprovalSettings {
  const PrismApprovalSettings({
    required this.enabled,
    this.irreversible = false,
  });

  final bool enabled;
  final bool irreversible;

  bool get isFullAutoApproval => enabled && irreversible;

  factory PrismApprovalSettings.fromJson(Map<String, dynamic> payload) {
    final enabled =
        payload['auto_approve_all'] == true || payload['enabled'] == true;
    // Core keeps the second switch in memory even while the master is off, but
    // it is ineffective there. Reporting it as armed would let the next
    // master-on silently restore delete/kill auto-approval, so the stored flag
    // only counts together with the master switch.
    final irreversible =
        enabled &&
        (payload['auto_approve_irreversible'] == true ||
            payload['irreversible'] == true);
    return PrismApprovalSettings(enabled: enabled, irreversible: irreversible);
  }
}
