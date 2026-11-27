import '../i18n/prism_i18n.dart';

/// «Диагностика»: the profile error journal, its period windows and the twelve
/// failure kinds the reference catalog explains.
///
/// Every value here comes from `prism.diagnostics.errors` / `prism.diagnostics.check`.
/// Nothing is invented: an unparsable row is dropped, an unknown code keeps its
/// raw text and gets no highlighted description.

/// The three windows the segmented filter offers, in the reference order
/// (Views.swift:5405–5409).
enum PrismDiagnosticsPeriod {
  all('all', 'settings.diagnostics.period.all'),
  week('week', 'settings.diagnostics.period.week'),
  day('day', 'settings.diagnostics.period.day');

  const PrismDiagnosticsPeriod(this.wireValue, this.labelKey);

  /// What `prism.diagnostics.errors` expects in `period`.
  final String wireValue;

  /// Catalog key for the segment label.
  final String labelKey;

  String get label => tr(labelKey);

  static PrismDiagnosticsPeriod fromWire(Object? raw) {
    final value = raw?.toString().trim().toLowerCase();
    for (final period in values) {
      if (period.wireValue == value) {
        return period;
      }
    }
    return PrismDiagnosticsPeriod.all;
  }
}

/// One recorded failure from the profile's `logs/`.
class PrismDiagnosticsError {
  const PrismDiagnosticsError({
    required this.time,
    this.chat = '',
    required this.message,
    this.code = '',
  });

  /// The log line's own wall clock, already local.  Epoch 0 means the core did
  /// not report a usable time; the row then shows «—» instead of 01.01.1970.
  final DateTime time;

  /// Chat title when the core resolved the session id, otherwise that id.
  final String chat;
  final String message;

  /// A catalog id (`unauthorized`, `rate_limit`, …) or an empty string.
  final String code;

  /// False when the core sent no usable timestamp.
  bool get hasTime => time.millisecondsSinceEpoch != 0;

  factory PrismDiagnosticsError.fromJson(Object? raw) {
    final map = raw is Map ? raw : const <String, dynamic>{};
    return PrismDiagnosticsError(
      time: _epochToLocal(map['time']),
      chat: map['chat']?.toString().trim() ?? '',
      message: map['message']?.toString().trim() ?? '',
      code: map['code']?.toString().trim() ?? '',
    );
  }

  static List<PrismDiagnosticsError> listFromPayload(
    Map<String, dynamic> payload,
  ) {
    final raw = payload['errors'];
    if (raw is! List) {
      return const <PrismDiagnosticsError>[];
    }
    final entries = <PrismDiagnosticsError>[];
    for (final row in raw) {
      if (row is! Map) {
        continue;
      }
      final entry = PrismDiagnosticsError.fromJson(row);
      if (entry.message.isNotEmpty) {
        entries.add(entry);
      }
    }
    return entries;
  }

  /// `dd.MM.yyyy HH:mm:ss` — the reference's `diagnosticsFormatter`.
  String get formattedTime {
    if (!hasTime) {
      return '—';
    }
    String two(int value) => value.toString().padLeft(2, '0');
    return '${two(time.day)}.${two(time.month)}.${time.year} '
        '${two(time.hour)}:${two(time.minute)}:${two(time.second)}';
  }

  /// What the entry names on screen; a missing tag is not a blank line.
  String get chatLabel =>
      chat.isEmpty ? tr('settings.diagnostics.errors.no_chat') : chat;
}

/// The epoch seconds a payload field holds, or 0 for anything unusable.
///
/// A broken core (or a proxy) can send `NaN`, `Infinity`, a string or a value
/// outside Dart's `DateTime` range; `round()` on those used to throw and take
/// the whole settings window down with it.
double _epochSeconds(Object? raw) {
  final value = switch (raw) {
    final num number => number.toDouble(),
    final Object? other => double.tryParse(other?.toString() ?? ''),
  };
  if (value == null || !value.isFinite || value <= 0) {
    return 0;
  }
  final millis = value * 1000;
  if (!millis.isFinite || millis.abs() > 8640000000000000) {
    return 0;
  }
  return value;
}

DateTime _epochToLocal(Object? raw) {
  final seconds = _epochSeconds(raw);
  if (seconds == 0) {
    return DateTime.fromMillisecondsSinceEpoch(0);
  }
  return DateTime.fromMillisecondsSinceEpoch((seconds * 1000).round());
}

int _nonNegativeInt(Object? raw, int fallback) {
  if (raw is num) {
    if (!raw.isFinite) {
      return fallback;
    }
    final value = raw.toInt();
    return value < 0 ? 0 : value;
  }
  final parsed = int.tryParse(raw?.toString() ?? '');
  if (parsed == null) {
    return fallback;
  }
  return parsed < 0 ? 0 : parsed;
}

/// One row of «Проверить всё».
class PrismDiagnosticsCheckItem {
  const PrismDiagnosticsCheckItem({
    required this.id,
    required this.title,
    required this.ok,
    required this.detail,
  });

  /// `core`, `data_folder` or `provider_key` — the identity the client
  /// translates; [title] is the core's own words and the fallback.
  final String id;
  final String title;
  final bool ok;
  final String detail;

  factory PrismDiagnosticsCheckItem.fromJson(Object? raw) {
    final map = raw is Map ? raw : const <String, dynamic>{};
    return PrismDiagnosticsCheckItem(
      id: map['id']?.toString().trim() ?? '',
      title: map['title']?.toString().trim() ?? '',
      ok: map['ok'] == true,
      detail: map['detail']?.toString().trim() ?? '',
    );
  }

  /// The localized title for a known id, else whatever the core called it.
  String get localizedTitle {
    final key = switch (id) {
      'core' => 'settings.diagnostics.check.item.core',
      'data_folder' => 'settings.diagnostics.check.item.data_folder',
      'provider_key' => 'settings.diagnostics.check.item.provider_key',
      _ => '',
    };
    if (key.isEmpty) {
      return title.isEmpty ? id : title;
    }
    return trOr(key, title);
  }

  String get stateLabel => ok
      ? tr('settings.diagnostics.state.ok')
      : tr('settings.diagnostics.state.fail');
}

/// The answer to `prism.diagnostics.check`.
class PrismDiagnosticsCheckReport {
  const PrismDiagnosticsCheckReport({
    required this.checkedAt,
    required this.ok,
    required this.passed,
    required this.total,
    required this.items,
  });

  final DateTime checkedAt;
  final bool ok;
  final int passed;
  final int total;
  final List<PrismDiagnosticsCheckItem> items;

  factory PrismDiagnosticsCheckReport.fromJson(Map<String, dynamic> payload) {
    final raw = payload['items'];
    final items = <PrismDiagnosticsCheckItem>[
      if (raw is List)
        for (final row in raw)
          if (row is Map) PrismDiagnosticsCheckItem.fromJson(row),
    ];
    return PrismDiagnosticsCheckReport(
      checkedAt: _epochToLocal(payload['checked_at']),
      ok: payload['ok'] == true,
      passed: _nonNegativeInt(
        payload['passed'],
        items.where((item) => item.ok).length,
      ),
      total: _nonNegativeInt(payload['total'], items.length),
      items: items,
    );
  }

  String get formattedTime {
    if (checkedAt.millisecondsSinceEpoch <= 0) {
      return '—';
    }
    String two(int value) => value.toString().padLeft(2, '0');
    return '${two(checkedAt.day)}.${two(checkedAt.month)}.${checkedAt.year} '
        '${two(checkedAt.hour)}:${two(checkedAt.minute)}:'
        '${two(checkedAt.second)}';
  }

  /// The clipboard/paragraph report from PrismDiagnostics.swift:260–301.
  /// The provider row carries a title and a verdict only — never a key or mask.
  String toText() {
    final lines = <String>[
      tr('settings.diagnostics.report_title', args: {'time': formattedTime}),
      '',
      for (final item in items)
        '${item.localizedTitle}: ${item.stateLabel} — ${item.detail}',
      '',
      tr(
        'settings.diagnostics.report_passed',
        args: {'passed': passed, 'total': total},
      ),
    ];
    return lines.join('\n');
  }
}

/// One explained failure kind: the code the journal reports, its visible label
/// and the two catalog keys for the description.
class PrismDiagnosticsKind {
  const PrismDiagnosticsKind({
    required this.code,
    required this.label,
    required this.titleKey,
    required this.hintKey,
  });

  /// The wire code `prism.diagnostics.errors` puts on a record.
  final String code;

  /// What the description row shows as the code (`401`, `500/502/503/504`,
  /// `timeout`, …). It always names [code] in a way a person can read.
  final String label;

  final String titleKey;
  final String hintKey;

  String get title => tr(titleKey);
  String get hint => tr(hintKey);
}

/// The twelve kinds, in the reference's match order
/// (`PrismDiagnostics.swift:31–105`). The order is also the classifier's
/// priority in `tui_gateway/prism_diagnostics.py`.
const List<PrismDiagnosticsKind> prismDiagnosticsKinds = <PrismDiagnosticsKind>[
  PrismDiagnosticsKind(
    code: 'unauthorized',
    label: '401',
    titleKey: 'settings.diagnostics.kind.unauthorized.title',
    hintKey: 'settings.diagnostics.kind.unauthorized.hint',
  ),
  PrismDiagnosticsKind(
    code: 'forbidden',
    label: '403',
    titleKey: 'settings.diagnostics.kind.forbidden.title',
    hintKey: 'settings.diagnostics.kind.forbidden.hint',
  ),
  PrismDiagnosticsKind(
    code: 'not_found',
    label: '404',
    titleKey: 'settings.diagnostics.kind.not_found.title',
    hintKey: 'settings.diagnostics.kind.not_found.hint',
  ),
  PrismDiagnosticsKind(
    code: 'rate_limit',
    label: '429',
    titleKey: 'settings.diagnostics.kind.rate_limit.title',
    hintKey: 'settings.diagnostics.kind.rate_limit.hint',
  ),
  PrismDiagnosticsKind(
    code: 'server_error',
    label: '500/502/503/504',
    titleKey: 'settings.diagnostics.kind.server_error.title',
    hintKey: 'settings.diagnostics.kind.server_error.hint',
  ),
  PrismDiagnosticsKind(
    code: 'timeout',
    label: 'timeout',
    titleKey: 'settings.diagnostics.kind.timeout.title',
    hintKey: 'settings.diagnostics.kind.timeout.hint',
  ),
  PrismDiagnosticsKind(
    code: 'network',
    label: 'network',
    titleKey: 'settings.diagnostics.kind.network.title',
    hintKey: 'settings.diagnostics.kind.network.hint',
  ),
  PrismDiagnosticsKind(
    code: 'missing_key',
    label: 'missing_key',
    titleKey: 'settings.diagnostics.kind.missing_key.title',
    hintKey: 'settings.diagnostics.kind.missing_key.hint',
  ),
  PrismDiagnosticsKind(
    code: 'keychain',
    label: 'keychain',
    titleKey: 'settings.diagnostics.kind.keychain.title',
    hintKey: 'settings.diagnostics.kind.keychain.hint',
  ),
  PrismDiagnosticsKind(
    code: 'core',
    label: 'core',
    titleKey: 'settings.diagnostics.kind.core.title',
    hintKey: 'settings.diagnostics.kind.core.hint',
  ),
  PrismDiagnosticsKind(
    code: 'file_access',
    label: 'file_access',
    titleKey: 'settings.diagnostics.kind.file_access.title',
    hintKey: 'settings.diagnostics.kind.file_access.hint',
  ),
  PrismDiagnosticsKind(
    code: 'catalog',
    label: 'catalog',
    titleKey: 'settings.diagnostics.kind.catalog.title',
    hintKey: 'settings.diagnostics.kind.catalog.hint',
  ),
];

/// The description for [code], or null when the journal reported a kind this
/// client has no row for (an older record, a newer core).
PrismDiagnosticsKind? prismDiagnosticsKindFor(String code) {
  final needle = code.trim();
  if (needle.isEmpty) {
    return null;
  }
  for (final kind in prismDiagnosticsKinds) {
    if (kind.code == needle) {
      return kind;
    }
  }
  return null;
}
