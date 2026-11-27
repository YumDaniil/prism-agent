import 'dart:math' as math;

import 'package:flutter/scheduler.dart';
import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../swiftui/prism_colors.dart';
import '../swiftui/prism_metrics.dart';
import '../swiftui/prism_text.dart';
import 'markdown_model.dart';
import 'markdown_parser.dart';
import '../../i18n/prism_i18n.dart';

/// Coalesces streamed text into at most one parse per frame.
///
/// The first update of a frame is parsed synchronously, so new text appears in
/// that same frame. Further updates in the same frame are queued for the next
/// one while the previous blocks stay on screen — a half-typed fence never
/// flashes as raw text and a burst of deltas cannot repeat the work.
class MarkdownFrameParser {
  MarkdownFrameParser({required this.onParsed});

  final void Function(List<MarkdownBlock> blocks) onParsed;

  String? _pending;
  bool _scheduled = false;
  bool _parsedThisFrame = false;
  bool _disposed = false;

  /// Number of parses actually performed; tests use it to prove coalescing.
  int parseCount = 0;

  /// Parses [source] now while the current frame has not parsed yet.
  ///
  /// Called from `didUpdateWidget`, so the result is assigned before `build`
  /// and the new text appears in the same frame. A second update in the same
  /// frame is queued for the next one, which is what keeps a burst of deltas
  /// from parsing more than once per frame.
  List<MarkdownBlock>? submitSync(String source) {
    if (_disposed) {
      return null;
    }
    if (_parsedThisFrame) {
      _pending = source;
      _schedule();
      return null;
    }
    _parsedThisFrame = true;
    _pending = null;
    parseCount++;
    SchedulerBinding.instance.addPostFrameCallback((_) {
      _parsedThisFrame = false;
    });
    return MarkdownParser.parse(source);
  }

  void _schedule() {
    if (_scheduled || _disposed) {
      return;
    }
    _scheduled = true;
    SchedulerBinding.instance.scheduleFrameCallback((_) {
      _scheduled = false;
      if (_disposed) {
        return;
      }
      final source = _pending;
      _pending = null;
      if (source == null) {
        return;
      }
      _parsedThisFrame = true;
      SchedulerBinding.instance.addPostFrameCallback((_) {
        _parsedThisFrame = false;
      });
      parseCount++;
      onParsed(MarkdownParser.parse(source));
    });
  }

  void dispose() {
    _disposed = true;
    _pending = null;
  }
}

/// Renders one assistant answer with the block styles of the macOS client.
///
/// Numbers come from `PrismMarkdown.swift` and
/// `PrismSelectableMessageText.swift`; every constant is named in
/// [PrismMetrics]. The renderer never interprets HTML: the parser turns tags
/// into literal runs and everything below is a Flutter [Text] span.
class MarkdownBody extends StatefulWidget {
  const MarkdownBody({
    super.key,
    required this.source,
    required this.fontSize,
    this.accent,
    this.selectionKey,
    this.contextMenuBuilder,
  });

  final String source;

  /// `prism.settings.message_font_size`, the same value the plain bubble uses.
  final double fontSize;

  /// Overrides the theme accent; the app passes `colorScheme.primary`.
  final Color? accent;

  /// Anchor inside the selection region: `Actions.invoke` on this context
  /// reaches the region's `SelectAllTextIntent` action.
  final GlobalKey? selectionKey;

  /// Lets a parent replace the built-in selection toolbar; the message bubble
  /// installs its own right-click menu and passes an empty builder.
  final SelectableRegionContextMenuBuilder? contextMenuBuilder;

  @override
  State<MarkdownBody> createState() => _MarkdownBodyState();
}

class _MarkdownBodyState extends State<MarkdownBody> {
  late List<MarkdownBlock> _blocks;
  late final MarkdownFrameParser _frameParser;

  @override
  void initState() {
    super.initState();
    _blocks = MarkdownParser.parse(widget.source);
    _frameParser = MarkdownFrameParser(
      onParsed: (blocks) {
        if (!mounted) {
          return;
        }
        setState(() => _blocks = blocks);
      },
    );
  }

  @override
  void didUpdateWidget(MarkdownBody oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.source != oldWidget.source) {
      final parsed = _frameParser.submitSync(widget.source);
      if (parsed != null) {
        // Still inside `didUpdateWidget`: assigning before `build` is the
        // correct way to show the new text in this very frame. `setState`
        // here would be a build-phase error.
        _blocks = parsed;
      }
    }
  }

  @override
  void dispose() {
    _frameParser.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (_blocks.isEmpty) {
      return const SizedBox.shrink(key: Key('markdown_empty'));
    }
    final accent = widget.accent ?? Theme.of(context).colorScheme.primary;
    return SelectionArea(
      contextMenuBuilder: widget.contextMenuBuilder,
      child: KeyedSubtree(
        key: widget.selectionKey,
        child: Column(
          key: const Key('markdown_body'),
          crossAxisAlignment: CrossAxisAlignment.start,
          spacing: PrismMetrics.markdownBlockSpacing,
          children: <Widget>[
            for (var index = 0; index < _blocks.length; index++)
              _buildBlock(_blocks[index], index, accent),
          ],
        ),
      ),
    );
  }

  Widget _buildBlock(MarkdownBlock block, int index, Color accent) {
    switch (block) {
      case MarkdownHeading(:final level, :final text):
        final size = widget.fontSize * PrismMetrics.markdownHeadingScale(level);
        return Text.rich(
          _inline(
            text,
            base: prismTextStyle(
              size: size,
              weight: FontWeight.w600,
              color: PrismColors.textStrong,
              height:
                  (size * PrismMetrics.markdownFontLineHeightFactor +
                      PrismMetrics.markdownParagraphLineSpacing) /
                  size,
            ),
            accent: accent,
            fontSize: widget.fontSize,
          ),
          key: Key('markdown_heading_$index'),
          textWidthBasis: TextWidthBasis.parent,
        );
      case MarkdownParagraph(:final text):
        return Text.rich(
          _inline(
            text,
            base: _bodyStyle(widget.fontSize, PrismColors.text),
            accent: accent,
            fontSize: widget.fontSize,
          ),
          key: Key('markdown_paragraph_$index'),
          textWidthBasis: TextWidthBasis.parent,
        );
      case MarkdownUnorderedItem(:final text):
        return _listRow(
          marker: '•',
          markerStyle: prismTextStyle(
            size: widget.fontSize,
            weight: FontWeight.w600,
            color: PrismColors.muted,
          ),
          text: text,
          accent: accent,
          index: index,
        );
      case MarkdownOrderedItem(:final marker, :final text):
        return _listRow(
          marker: marker,
          markerStyle: prismMonoStyle(
            fontSize: widget.fontSize,
            fontWeight: FontWeight.w500,
            color: PrismColors.muted,
            height:
                (widget.fontSize * PrismMetrics.markdownFontLineHeightFactor +
                    PrismMetrics.markdownListLineSpacing) /
                widget.fontSize,
          ),
          text: text,
          accent: accent,
          index: index,
        );
      case MarkdownQuote(:final text):
        return IntrinsicHeight(
          child: Row(
            key: Key('markdown_quote_$index'),
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              Container(
                width: PrismMetrics.markdownQuoteBarWidth,
                decoration: BoxDecoration(
                  color: PrismColors.ink(
                    alpha: PrismMetrics.markdownQuoteBarOpacity,
                  ),
                  borderRadius: BorderRadius.circular(
                    PrismMetrics.markdownQuoteBarRadius,
                  ),
                ),
              ),
              const SizedBox(width: PrismMetrics.markdownQuoteSpacing),
              Expanded(
                child: Text.rich(
                  _inline(
                    text,
                    base: _bodyStyle(widget.fontSize, PrismColors.muted),
                    accent: accent,
                    fontSize: widget.fontSize,
                  ),
                  textWidthBasis: TextWidthBasis.parent,
                ),
              ),
            ],
          ),
        );
      case MarkdownCodeBlock(:final code, :final language):
        return _CodeBlock(
          key: Key('markdown_code_block_$index'),
          index: index,
          code: code,
          language: language,
          fontSize: widget.fontSize,
        );
      case MarkdownTable(:final header, :final alignments, :final rows):
        return _MarkdownTable(
          key: Key('markdown_table_$index'),
          index: index,
          header: header,
          alignments: alignments,
          rows: rows,
          fontSize: widget.fontSize,
          accent: accent,
        );
      case MarkdownDivider():
        return Padding(
          padding: const EdgeInsets.symmetric(
            vertical: PrismMetrics.markdownDividerVerticalPadding,
          ),
          child: Container(
            key: Key('markdown_divider_$index'),
            height: PrismMetrics.markdownDividerHeight,
            color: PrismColors.ink(alpha: PrismMetrics.markdownDividerOpacity),
          ),
        );
    }
  }

  Widget _listRow({
    required String marker,
    required TextStyle markerStyle,
    required String text,
    required Color accent,
    required int index,
  }) {
    return Padding(
      padding: const EdgeInsets.only(left: PrismMetrics.markdownListLeading),
      child: Row(
        key: Key('markdown_list_item_$index'),
        crossAxisAlignment: CrossAxisAlignment.baseline,
        textBaseline: TextBaseline.alphabetic,
        children: <Widget>[
          Text(marker, style: markerStyle),
          const SizedBox(width: PrismMetrics.markdownListSpacing),
          Expanded(
            child: Text.rich(
              _inline(
                text,
                base: _bodyStyle(
                  widget.fontSize,
                  PrismColors.text,
                  lineSpacing: PrismMetrics.markdownListLineSpacing,
                ),
                accent: accent,
                fontSize: widget.fontSize,
              ),
              textWidthBasis: TextWidthBasis.parent,
            ),
          ),
        ],
      ),
    );
  }

  TextStyle _bodyStyle(
    double size,
    Color color, {
    double lineSpacing = PrismMetrics.markdownParagraphLineSpacing,
  }) {
    return prismTextStyle(
      size: size,
      color: color,
      height:
          (size * PrismMetrics.markdownFontLineHeightFactor + lineSpacing) /
          size,
    );
  }

  TextSpan _inline(
    String source, {
    required TextStyle base,
    required Color accent,
    required double fontSize,
  }) {
    final runs = MarkdownParser.parseInline(source);
    if (runs.isEmpty) {
      return TextSpan(style: base, text: '');
    }
    final children = <InlineSpan>[];
    for (final run in runs) {
      var style = const TextStyle();
      if (run.marks.contains(MarkdownInlineMark.bold)) {
        style = style.merge(const TextStyle(fontWeight: FontWeight.w700));
      }
      if (run.marks.contains(MarkdownInlineMark.italic)) {
        style = style.merge(const TextStyle(fontStyle: FontStyle.italic));
      }
      if (run.marks.contains(MarkdownInlineMark.strikethrough)) {
        style = style.merge(
          const TextStyle(decoration: TextDecoration.lineThrough),
        );
      }
      if (run.marks.contains(MarkdownInlineMark.code)) {
        final codeSize = math.max(
          PrismMetrics.markdownCodeFontMin,
          fontSize - PrismMetrics.markdownCodeFontOffset,
        );
        style = style.merge(
          prismMonoStyle(
            fontSize: codeSize,
            color: base.color ?? PrismColors.text,
            height:
                (codeSize * PrismMetrics.markdownFontLineHeightFactor +
                    PrismMetrics.markdownParagraphLineSpacing) /
                codeSize,
          ).copyWith(backgroundColor: PrismColors.surfaceRaised),
        );
      }
      if (run.marks.contains(MarkdownInlineMark.link)) {
        // TODO(prism): open the URL through the core approval path. The client
        // has no URL opener yet, so the link is styled but deliberately inert.
        style = style.merge(
          TextStyle(
            color: accent,
            decoration: TextDecoration.underline,
            decorationColor: accent,
          ),
        );
      }
      children.add(TextSpan(text: run.text, style: style));
    }
    return TextSpan(style: base, children: children);
  }
}

class _CodeBlock extends StatefulWidget {
  const _CodeBlock({
    super.key,
    required this.index,
    required this.code,
    required this.language,
    required this.fontSize,
  });

  final int index;
  final String code;
  final String language;
  final double fontSize;

  @override
  State<_CodeBlock> createState() => _CodeBlockState();
}

class _CodeBlockState extends State<_CodeBlock> {
  bool _copied = false;

  Future<void> _copy() async {
    await Clipboard.setData(ClipboardData(text: widget.code));
    if (!mounted) {
      return;
    }
    setState(() => _copied = true);
    await Future<void>.delayed(
      const Duration(milliseconds: PrismMetrics.markdownCodeCopyConfirmationMs),
    );
    if (mounted) {
      setState(() => _copied = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final codeSize = math.max(
      PrismMetrics.markdownCodeFontMin,
      widget.fontSize - PrismMetrics.markdownCodeFontOffset,
    );
    final label = widget.language.isEmpty
        ? tr('markdown.code')
        : widget.language.toUpperCase();
    return Container(
      decoration: BoxDecoration(
        color: PrismColors.ink(alpha: PrismMetrics.markdownCodeFillOpacity),
        borderRadius: BorderRadius.circular(PrismMetrics.markdownCodeRadius),
        border: Border.all(
          color: PrismColors.ink(alpha: PrismMetrics.markdownCodeBorderOpacity),
        ),
      ),
      clipBehavior: Clip.antiAlias,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          Container(
            height: PrismMetrics.markdownCodeToolbarHeight,
            padding: const EdgeInsets.symmetric(
              horizontal: PrismMetrics.markdownCodePadding,
            ),
            decoration: BoxDecoration(
              border: Border(
                bottom: BorderSide(color: PrismColors.ink(alpha: 0.06)),
              ),
            ),
            child: Row(
              spacing: PrismMetrics.markdownCodeToolbarSpacing,
              children: <Widget>[
                Text(
                  label,
                  key: Key('markdown_code_language_${widget.index}'),
                  style: prismMonoStyle(
                    fontSize: PrismMetrics.markdownCodeToolbarLabelSize,
                    color: PrismColors.dim,
                  ),
                ),
                const Spacer(),
                _CopyCodeButton(
                  key: Key('markdown_code_copy_${widget.index}'),
                  copied: _copied,
                  onPressed: _copy,
                ),
              ],
            ),
          ),
          SingleChildScrollView(
            key: Key('markdown_code_scroll_${widget.index}'),
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.all(PrismMetrics.markdownCodePadding),
            child: Text.rich(
              TextSpan(
                text: widget.code.isEmpty ? ' ' : widget.code,
                style: prismMonoStyle(
                  fontSize: codeSize,
                  color: PrismColors.text,
                  height:
                      (codeSize * PrismMetrics.markdownFontLineHeightFactor +
                          PrismMetrics.markdownCodeLineSpacing) /
                      codeSize,
                ),
              ),
              key: Key('markdown_code_text_${widget.index}'),
            ),
          ),
        ],
      ),
    );
  }
}

class _CopyCodeButton extends StatelessWidget {
  const _CopyCodeButton({
    super.key,
    required this.copied,
    required this.onPressed,
  });

  final bool copied;
  final VoidCallback onPressed;

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    final color = copied ? accent : PrismColors.muted;
    return Tooltip(
      message: copied ? tr('common.copied') : tr('markdown.copy_code'),
      child: MouseRegion(
        cursor: SystemMouseCursors.click,
        child: GestureDetector(
          behavior: HitTestBehavior.opaque,
          onTap: onPressed,
          child: Row(
            mainAxisSize: MainAxisSize.min,
            spacing: 4,
            children: <Widget>[
              Icon(
                copied ? Icons.check_rounded : Icons.copy_rounded,
                size: 11,
                color: color,
              ),
              Text(
                copied ? tr('common.copied') : tr('markdown.copy'),
                style: prismTextStyle(
                  size: PrismMetrics.markdownCodeToolbarLabelSize,
                  weight: FontWeight.w500,
                  color: color,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _MarkdownTable extends StatelessWidget {
  const _MarkdownTable({
    super.key,
    required this.index,
    required this.header,
    required this.alignments,
    required this.rows,
    required this.fontSize,
    required this.accent,
  });

  final int index;
  final List<String> header;
  final List<MarkdownAlignment> alignments;
  final List<List<String>> rows;
  final double fontSize;
  final Color accent;

  @override
  Widget build(BuildContext context) {
    final bodySize = math.max(
      PrismMetrics.markdownTableBodyFontMin,
      fontSize - PrismMetrics.markdownTableBodyFontOffset,
    );
    return SingleChildScrollView(
      key: Key('markdown_table_scroll_$index'),
      scrollDirection: Axis.horizontal,
      child: Container(
        decoration: BoxDecoration(
          color: PrismColors.ink(alpha: PrismMetrics.markdownTableFillOpacity),
          borderRadius: BorderRadius.circular(PrismMetrics.markdownTableRadius),
          border: Border.all(
            color: PrismColors.ink(
              alpha: PrismMetrics.markdownTableBorderOpacity,
            ),
          ),
        ),
        clipBehavior: Clip.antiAlias,
        child: Table(
          defaultColumnWidth: const IntrinsicColumnWidth(),
          defaultVerticalAlignment: TableCellVerticalAlignment.middle,
          children: <TableRow>[
            TableRow(
              children: <Widget>[
                for (var column = 0; column < header.length; column++)
                  _cell(
                    header[column],
                    column,
                    header: true,
                    bodySize: bodySize,
                    lastRow: rows.isEmpty,
                  ),
              ],
            ),
            for (var row = 0; row < rows.length; row++)
              TableRow(
                children: <Widget>[
                  for (var column = 0; column < header.length; column++)
                    _cell(
                      column < rows[row].length ? rows[row][column] : '',
                      column,
                      header: false,
                      bodySize: bodySize,
                      lastRow: row == rows.length - 1,
                    ),
                ],
              ),
          ],
        ),
      ),
    );
  }

  Widget _cell(
    String text,
    int column, {
    required bool header,
    required double bodySize,
    required bool lastRow,
  }) {
    final alignment = column < alignments.length
        ? alignments[column]
        : MarkdownAlignment.leading;
    final textAlign = switch (alignment) {
      MarkdownAlignment.leading => TextAlign.left,
      MarkdownAlignment.center => TextAlign.center,
      MarkdownAlignment.trailing => TextAlign.right,
    };
    final boxAlignment = switch (alignment) {
      MarkdownAlignment.leading => Alignment.centerLeft,
      MarkdownAlignment.center => Alignment.center,
      MarkdownAlignment.trailing => Alignment.centerRight,
    };
    final size = header ? fontSize : bodySize;
    return Container(
      alignment: boxAlignment,
      constraints: BoxConstraints(
        minWidth: header
            ? PrismMetrics.markdownTableHeaderMinWidth
            : PrismMetrics.markdownTableBodyMinWidth,
      ),
      padding: const EdgeInsets.symmetric(
        horizontal: PrismMetrics.markdownTableCellHorizontalPadding,
        vertical: PrismMetrics.markdownTableCellVerticalPadding,
      ),
      decoration: BoxDecoration(
        color: header
            ? PrismColors.ink(
                alpha: PrismMetrics.markdownTableHeaderFillOpacity,
              )
            : null,
        border: Border(
          bottom: BorderSide(
            color: PrismColors.ink(
              alpha: header
                  ? PrismMetrics.markdownTableHeaderRuleOpacity
                  : (lastRow ? 0 : PrismMetrics.markdownTableRowRuleOpacity),
            ),
          ),
        ),
      ),
      child: Text.rich(
        _inline(text, size, header),
        textAlign: textAlign,
        textWidthBasis: TextWidthBasis.parent,
      ),
    );
  }

  TextSpan _inline(String source, double size, bool header) {
    final base = prismTextStyle(
      size: size,
      weight: header ? FontWeight.w600 : FontWeight.w400,
      color: header ? PrismColors.textStrong : PrismColors.text,
      height:
          (size * PrismMetrics.markdownFontLineHeightFactor +
              PrismMetrics.markdownTableLineSpacing) /
          size,
    );
    final runs = MarkdownParser.parseInline(source);
    final children = <InlineSpan>[];
    for (final run in runs) {
      var style = const TextStyle();
      if (run.marks.contains(MarkdownInlineMark.bold)) {
        style = style.merge(const TextStyle(fontWeight: FontWeight.w700));
      }
      if (run.marks.contains(MarkdownInlineMark.italic)) {
        style = style.merge(const TextStyle(fontStyle: FontStyle.italic));
      }
      if (run.marks.contains(MarkdownInlineMark.code)) {
        style = style.merge(
          prismMonoStyle(
            fontSize: math.max(PrismMetrics.markdownCodeFontMin, size - 1),
            color: base.color ?? PrismColors.text,
          ).copyWith(backgroundColor: PrismColors.surfaceRaised),
        );
      }
      if (run.marks.contains(MarkdownInlineMark.link)) {
        // TODO(prism): open the URL through the core approval path. The client
        // has no URL opener yet, so the link is styled but deliberately inert.
        style = style.merge(
          TextStyle(
            color: accent,
            decoration: TextDecoration.underline,
            decorationColor: accent,
          ),
        );
      }
      children.add(TextSpan(text: run.text, style: style));
    }
    return TextSpan(style: base, children: children);
  }
}
