import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../../core/chat_memory.dart';
import '../../i18n/prism_i18n.dart';
import '../../core/gateway_client.dart';
import '../swiftui/prism_colors.dart';
import '../swiftui/prism_metrics.dart';
import '../swiftui/prism_text.dart';
import 'command_center.dart';
import 'prism_skeleton.dart';

/// The command center's «Память» section.
///
/// Counters and rows come from `prism.memory.snapshot`; every mutation is
/// followed by a fresh read, so the screen never shows a locally invented
/// state. A missing database is an honest empty store, not an error.
class PrismMemorySection extends StatefulWidget {
  const PrismMemorySection({
    super.key,
    required this.gateway,
    required this.query,
  });

  final GatewayConnection gateway;
  final String query;

  @override
  State<PrismMemorySection> createState() => _PrismMemorySectionState();
}

class _PrismMemorySectionState extends State<PrismMemorySection> {
  late final ChatMemoryController _memory;
  String? _status;

  @override
  void initState() {
    super.initState();
    _memory = ChatMemoryController(gateway: widget.gateway);
    unawaited(_memory.load(query: widget.query));
  }

  @override
  void didUpdateWidget(covariant PrismMemorySection oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.query != widget.query) {
      unawaited(_memory.load(query: widget.query));
    }
  }

  @override
  void dispose() {
    _memory.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: _memory,
      builder: (context, _) {
        final snapshot = _memory.snapshot;
        if (_memory.loading && snapshot == null) {
          return Column(
            key: const Key('memory_loading'),
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: PrismMetrics.commandCenterContentSpacing,
            children: <Widget>[
              Text(
                tr('memory.reading'),
                style: TextStyle(fontSize: 10, color: PrismColors.muted),
              ),
              PrismSkeletonCard(lines: 3),
              PrismSkeletonCard(lines: 2),
            ],
          );
        }
        if (_memory.error != null) {
          return _errorCard();
        }
        if (snapshot == null) {
          return PrismControlCard(
            title: tr('memory.title'),
            children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
                child: Text(
                  tr('memory.no_snapshot'),
                  key: const Key('command_center_memory_error'),
                  style: prismTextStyle(
                    size: 10,
                    height: 1.45,
                    color: PrismColors.muted,
                  ),
                ),
              ),
            ],
          );
        }
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: PrismMetrics.commandCenterContentSpacing,
          children: [
            if (_memory.actionError != null)
              Text(
                _memory.actionError!,
                key: const Key('memory_action_error'),
                style: prismTextStyle(
                  size: 9,
                  height: 1.4,
                  color: PrismColors.danger,
                ),
              ),
            if (_status != null)
              Text(
                _status!,
                key: const Key('command_center_memory_status'),
                style: prismTextStyle(size: 9, color: PrismColors.muted),
              ),
            _storageCard(snapshot),
            _entriesCard(snapshot),
          ],
        );
      },
    );
  }

  Widget _errorCard() {
    return PrismControlCard(
      title: tr('memory.unavailable'),
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            spacing: 10,
            children: [
              Text(
                _memory.error!,
                key: const Key('command_center_memory_error'),
                style: prismTextStyle(
                  size: 10,
                  height: 1.45,
                  color: PrismColors.muted,
                ),
              ),
              PrismControlButton(
                key: const Key('memory_retry'),
                label: tr('common.retry'),
                onPressed: () {
                  unawaited(_memory.load(query: widget.query, force: true));
                },
              ),
            ],
          ),
        ),
      ],
    );
  }

  Widget _storageCard(ChatMemorySnapshot snapshot) {
    return PrismControlCard(
      title: tr('memory.storage_card'),
      children: [
        PrismControlRow(
          title: tr('memory.entries'),
          description: tr('memory.entries_desc'),
          control: Text(
            '${snapshot.totalEntries}',
            key: const Key('memory_total_entries'),
            style: prismTextStyle(
              size: 10,
              weight: FontWeight.w600,
              color: PrismColors.text,
            ),
          ),
        ),
        PrismControlRow(
          title: tr('memory.chats'),
          description: tr('memory.chats_desc'),
          control: Text(
            '${snapshot.sessionCount}',
            key: const Key('memory_session_count'),
            style: prismTextStyle(
              size: 10,
              weight: FontWeight.w600,
              color: PrismColors.text,
            ),
          ),
        ),
        PrismControlRow(
          title: tr('memory.db_size'),
          description: snapshot.databaseExists
              ? tr('memory.file_exists')
              : tr('memory.file_missing'),
          control: Text(
            formatMemoryBytes(snapshot.databaseSizeBytes),
            key: const Key('memory_database_size'),
            style: prismTextStyle(size: 9, color: PrismColors.muted),
          ),
        ),
        if (_memory.supportsClear && snapshot.totalEntries > 0)
          PrismControlRow(
            title: tr('memory.clear_all'),
            description: tr('memory.clear_all_desc'),
            control: PrismControlButton(
              key: const Key('memory_clear_button'),
              label: tr('debug.clear'),
              onPressed: _confirmClear,
            ),
          ),
      ],
    );
  }

  Widget _entriesCard(ChatMemorySnapshot snapshot) {
    final query = widget.query.trim();
    final capabilitiesNote = _capabilitiesNote();
    return PrismControlCard(
      title: tr('memory.entries_card'),
      children: [
        if (capabilitiesNote != null)
          Padding(
            padding: const EdgeInsets.fromLTRB(13, 0, 13, 8),
            child: Text(
              capabilitiesNote,
              key: const Key('memory_read_only'),
              style: prismTextStyle(
                size: 9,
                height: 1.4,
                color: PrismColors.muted,
              ),
            ),
          ),
        if (snapshot.entries.isEmpty)
          Padding(
            padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
            child: Text(
              query.isEmpty
                  ? tr('memory.empty')
                  : tr('memory.no_match', args: {'query': query}),
              key: Key(
                query.isEmpty
                    ? 'command_center_memory_empty'
                    : 'command_center_memory_no_results',
              ),
              style: prismTextStyle(
                size: 10,
                height: 1.45,
                color: PrismColors.muted,
              ),
            ),
          )
        else
          for (final entry in snapshot.entries)
            _MemoryEntryRow(
              entry: entry,
              query: query,
              canPin: _memory.supportsPin,
              canDelete: _memory.supportsDelete,
              onPin: () => _togglePin(entry),
              onDelete: () => _confirmDelete(entry),
            ),
      ],
    );
  }

  String? _capabilitiesNote() {
    final missing = <String>[
      if (!_memory.supportsPin) tr('memory.pin'),
      if (!_memory.supportsDelete) tr('memory.delete'),
      if (!_memory.supportsClear) tr('memory.clear'),
    ];
    if (missing.isEmpty) {
      return null;
    }
    if (missing.length == 3) {
      return tr('memory.read_only_all');
    }
    final joined = missing.length == 1
        ? missing.single
        : '${missing.take(missing.length - 1).join(', ')} ${tr('memory.and')} ${missing.last}';
    return tr('memory.unsupported', args: {'actions': joined});
  }

  Future<void> _togglePin(ChatMemoryEntry entry) async {
    await _memory.setPinned(entry.id, !entry.pinned);
  }

  Future<void> _confirmDelete(ChatMemoryEntry entry) async {
    final preview = entry.text.length > 160
        ? '${entry.text.substring(0, 160)}…'
        : entry.text;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) {
        return AlertDialog(
          key: const Key('memory_delete_dialog'),
          title: Text(
            tr('memory.delete_title'),
            style: prismTextStyle(size: 13, weight: FontWeight.w600),
          ),
          content: Text(
            tr('memory.delete_body', args: {'preview': preview}),
            style: prismTextStyle(
              size: 10.5,
              height: 1.45,
              color: PrismColors.muted,
            ),
          ),
          actions: [
            TextButton(
              key: const Key('memory_delete_cancel'),
              onPressed: () => Navigator.of(context).pop(false),
              child: Text(
                tr('common.cancel'),
                style: prismTextStyle(size: 10.5, color: PrismColors.muted),
              ),
            ),
            TextButton(
              key: const Key('memory_delete_confirm'),
              onPressed: () => Navigator.of(context).pop(true),
              child: Text(
                tr('common.delete'),
                style: prismTextStyle(size: 10.5, color: PrismColors.danger),
              ),
            ),
          ],
        );
      },
    );
    if (!mounted || confirmed != true) {
      return;
    }
    final deleted = await _memory.deleteEntry(entry.id);
    if (!mounted) {
      return;
    }
    setState(() {
      _status = deleted ? tr('memory.deleted') : null;
    });
  }

  Future<void> _confirmClear() async {
    final snapshot = _memory.snapshot;
    if (snapshot == null) {
      return;
    }
    final first = await showDialog<bool>(
      context: context,
      builder: (context) {
        return AlertDialog(
          key: const Key('memory_clear_dialog'),
          title: Text(
            tr('memory.clear_title'),
            style: prismTextStyle(size: 13, weight: FontWeight.w600),
          ),
          content: Text(
            tr(
              'memory.clear_body',
              args: {
                'entries': snapshot.totalEntries,
                'chats': snapshot.sessionCount,
              },
            ),
            style: prismTextStyle(
              size: 10.5,
              height: 1.45,
              color: PrismColors.muted,
            ),
          ),
          actions: [
            TextButton(
              key: const Key('memory_clear_cancel'),
              onPressed: () => Navigator.of(context).pop(false),
              child: Text(
                tr('common.cancel'),
                style: prismTextStyle(size: 10.5, color: PrismColors.muted),
              ),
            ),
            TextButton(
              key: const Key('memory_clear_continue'),
              onPressed: () => Navigator.of(context).pop(true),
              child: Text(
                tr('memory.continue'),
                style: prismTextStyle(size: 10.5, color: PrismColors.danger),
              ),
            ),
          ],
        );
      },
    );
    if (!mounted || first != true) {
      return;
    }
    final second = await showDialog<bool>(
      context: context,
      builder: (context) {
        return AlertDialog(
          key: const Key('memory_clear_final_dialog'),
          title: Text(
            tr('memory.confirm_clear'),
            style: prismTextStyle(size: 13, weight: FontWeight.w600),
          ),
          content: Text(
            tr('memory.confirm_clear_desc'),
            style: prismTextStyle(
              size: 10.5,
              height: 1.45,
              color: PrismColors.muted,
            ),
          ),
          actions: [
            TextButton(
              key: const Key('memory_clear_final_cancel'),
              onPressed: () => Navigator.of(context).pop(false),
              child: Text(
                tr('common.cancel'),
                style: prismTextStyle(size: 10.5, color: PrismColors.muted),
              ),
            ),
            TextButton(
              key: const Key('memory_clear_final_confirm'),
              onPressed: () => Navigator.of(context).pop(true),
              child: Text(
                tr('memory.delete_forever'),
                style: prismTextStyle(size: 10.5, color: PrismColors.danger),
              ),
            ),
          ],
        );
      },
    );
    if (!mounted || second != true) {
      return;
    }
    final deleted = await _memory.clearAll();
    if (!mounted) {
      return;
    }
    setState(() {
      _status = deleted == null
          ? null
          : tr('memory.cleared', args: {'count': deleted});
    });
  }
}

class _MemoryEntryRow extends StatelessWidget {
  const _MemoryEntryRow({
    required this.entry,
    required this.query,
    required this.canPin,
    required this.canDelete,
    required this.onPin,
    required this.onDelete,
  });

  final ChatMemoryEntry entry;
  final String query;
  final bool canPin;
  final bool canDelete;
  final VoidCallback onPin;
  final VoidCallback onDelete;

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Padding(
          padding: const EdgeInsets.symmetric(
            horizontal: PrismMetrics.controlRowHorizontalPadding,
            vertical: PrismMetrics.controlRowVerticalPadding,
          ),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            spacing: PrismMetrics.controlRowSpacing,
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  spacing: 5,
                  children: [
                    Row(
                      spacing: 5,
                      children: [
                        if (entry.pinned)
                          Icon(Icons.push_pin_rounded, size: 10, color: accent),
                        Text(
                          formatChatMemoryDate(entry.createdAt),
                          key: Key('memory_date_${entry.id}'),
                          style: prismTextStyle(
                            size: 9,
                            color: entry.pinned
                                ? PrismColors.muted
                                : PrismColors.dim,
                          ),
                        ),
                        if (entry.pinned)
                          Text(
                            tr('memory.pinned'),
                            style: prismTextStyle(size: 8.5, color: accent),
                          ),
                        if (entry.kind == 'checkpoint')
                          Text(
                            tr('memory.checkpoint'),
                            style: prismTextStyle(
                              size: 8.5,
                              color: PrismColors.dim,
                            ),
                          ),
                      ],
                    ),
                    Text.rich(
                      TextSpan(
                        children: _highlightedSpans(context, entry.text, query),
                      ),
                      key: Key('memory_text_${entry.id}'),
                      style: prismTextStyle(
                        size: 10,
                        height: 1.45,
                        color: PrismColors.text,
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(width: 8),
              Row(
                mainAxisSize: MainAxisSize.min,
                spacing: 6,
                children: [
                  if (canPin)
                    PrismControlButton(
                      key: Key('memory_pin_${entry.id}'),
                      label: entry.pinned
                          ? tr('memory.unpin')
                          : tr('memory.pin_action'),
                      onPressed: onPin,
                    ),
                  if (canDelete)
                    PrismControlButton(
                      key: Key('memory_delete_${entry.id}'),
                      label: tr('common.delete'),
                      onPressed: onDelete,
                    ),
                ],
              ),
            ],
          ),
        ),
        Container(
          height: 1,
          margin: const EdgeInsets.symmetric(
            horizontal: PrismMetrics.controlRowHorizontalPadding,
          ),
          color: PrismColors.ink(alpha: PrismMetrics.controlRowDividerOpacity),
        ),
      ],
    );
  }

  List<InlineSpan> _highlightedSpans(
    BuildContext context,
    String text,
    String query,
  ) {
    final ranges = chatMemoryMatches(text, query);
    if (ranges.isEmpty) {
      return <InlineSpan>[TextSpan(text: text)];
    }
    final accent = Theme.of(context).colorScheme.primary;
    final highlight = prismTextStyle(
      size: 10,
      height: 1.45,
      weight: FontWeight.w500,
      color: PrismColors.textStrong,
    ).copyWith(backgroundColor: accent.withValues(alpha: 0.30));
    final spans = <InlineSpan>[];
    var cursor = 0;
    for (final range in ranges) {
      if (range.start > cursor) {
        spans.add(TextSpan(text: text.substring(cursor, range.start)));
      }
      spans.add(
        TextSpan(
          text: text.substring(range.start, range.end),
          style: highlight,
        ),
      );
      cursor = range.end;
    }
    if (cursor < text.length) {
      spans.add(TextSpan(text: text.substring(cursor)));
    }
    return spans;
  }
}
