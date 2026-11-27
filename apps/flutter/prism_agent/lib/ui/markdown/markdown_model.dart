/// Blocks and inline runs of the assistant answer.
///
/// The shape mirrors `PrismMarkdownBlock` in
/// `apps/macos/Sources/PrismMacOS/PrismMarkdown.swift:11-20`; the code block
/// keeps the fence info string and the "still open" flag because a streamed
/// answer routinely ends in the middle of a fence.
library;

enum MarkdownAlignment { leading, center, trailing }

/// One top-level block of an answer.
sealed class MarkdownBlock {
  const MarkdownBlock();
}

final class MarkdownHeading extends MarkdownBlock {
  const MarkdownHeading(this.level, this.text);

  final int level;
  final String text;
}

final class MarkdownParagraph extends MarkdownBlock {
  const MarkdownParagraph(this.text);

  final String text;
}

final class MarkdownUnorderedItem extends MarkdownBlock {
  const MarkdownUnorderedItem(this.text);

  final String text;
}

final class MarkdownOrderedItem extends MarkdownBlock {
  const MarkdownOrderedItem(this.marker, this.text);

  /// `1.` or `1)` exactly as written, like the reference keeps it.
  final String marker;
  final String text;
}

final class MarkdownQuote extends MarkdownBlock {
  const MarkdownQuote(this.text);

  final String text;
}

final class MarkdownCodeBlock extends MarkdownBlock {
  const MarkdownCodeBlock({
    required this.code,
    this.language = '',
    this.closed = true,
  });

  final String code;

  /// Fence info string (`dart` in ```` ```dart ````). The macOS parser drops
  /// it; it is kept here so the app can label the block.
  final String language;

  /// `false` while a stream has not produced the closing fence yet.
  final bool closed;
}

final class MarkdownTable extends MarkdownBlock {
  const MarkdownTable({
    required this.header,
    required this.alignments,
    required this.rows,
  });

  final List<String> header;
  final List<MarkdownAlignment> alignments;
  final List<List<String>> rows;
}

final class MarkdownDivider extends MarkdownBlock {
  const MarkdownDivider();
}

/// Inline emphasis carried by one run of text.
enum MarkdownInlineMark { bold, italic, code, strikethrough, link }

final class MarkdownInlineRun {
  const MarkdownInlineRun(
    this.text, {
    this.marks = const <MarkdownInlineMark>{},
    this.href,
  });

  final String text;
  final Set<MarkdownInlineMark> marks;

  /// Only set together with [MarkdownInlineMark.link]; sanitised by the parser.
  final String? href;

  MarkdownInlineRun withMark(MarkdownInlineMark mark) => MarkdownInlineRun(
    text,
    marks: <MarkdownInlineMark>{...marks, mark},
    href: href,
  );
}
