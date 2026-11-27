import 'markdown_model.dart';

/// Parses the Markdown subset the macOS client renders.
///
/// This is a direct port of `PrismMarkdownParser`
/// (`apps/macos/Sources/PrismMacOS/PrismMarkdown.swift:22-323`), extended with
/// the two things a desktop Flutter client needs and the SwiftUI view does not
/// expose: the fence language and an "unclosed fence" flag for streaming.
///
/// Deliberately safe: there is no HTML pass at all. Tags reach the renderer as
/// literal characters, and no path creates a WebView.
abstract final class MarkdownParser {
  static const int _maxInlineDepth = 8;

  // MARK: - Blocks

  static List<MarkdownBlock> parse(String markdown) {
    final normalized = markdown.replaceAll('\r\n', '\n').replaceAll('\r', '\n');
    final lines = normalized.split('\n');
    final blocks = <MarkdownBlock>[];
    final paragraph = <String>[];
    final code = <String>[];
    var fenceMarker = '';
    var fenceLanguage = '';
    var index = 0;

    void flushParagraph() {
      if (paragraph.isEmpty) {
        return;
      }
      final text = paragraph.join('\n').trim();
      if (text.isNotEmpty) {
        blocks.add(MarkdownParagraph(text));
      }
      paragraph.clear();
    }

    while (index < lines.length) {
      final line = lines[index];

      if (fenceMarker.isNotEmpty) {
        if (_closesFence(line, fenceMarker)) {
          blocks.add(
            MarkdownCodeBlock(code: code.join('\n'), language: fenceLanguage),
          );
          code.clear();
          fenceMarker = '';
          fenceLanguage = '';
        } else {
          code.add(line);
        }
        index++;
        continue;
      }

      final opening = _openingFence(line);
      if (opening != null) {
        flushParagraph();
        fenceMarker = opening.marker;
        fenceLanguage = opening.language;
        index++;
        continue;
      }

      if (line.trim().isEmpty) {
        flushParagraph();
        index++;
        continue;
      }

      final table = _tableAt(index, lines);
      if (table != null) {
        flushParagraph();
        blocks.add(
          MarkdownTable(
            header: table.header,
            alignments: table.alignments,
            rows: table.rows,
          ),
        );
        index = table.nextIndex;
        continue;
      }

      final heading = _heading(line);
      if (heading != null) {
        flushParagraph();
        blocks.add(MarkdownHeading(heading.level, heading.text));
        index++;
        continue;
      }

      if (_isDivider(line)) {
        flushParagraph();
        blocks.add(const MarkdownDivider());
        index++;
        continue;
      }

      final unordered = _unorderedItem(line);
      if (unordered != null) {
        flushParagraph();
        blocks.add(MarkdownUnorderedItem(unordered));
        index++;
        continue;
      }

      final ordered = _orderedItem(line);
      if (ordered != null) {
        flushParagraph();
        blocks.add(MarkdownOrderedItem(ordered.marker, ordered.text));
        index++;
        continue;
      }

      final quote = _quote(line);
      if (quote != null) {
        flushParagraph();
        blocks.add(MarkdownQuote(quote));
        index++;
        continue;
      }

      paragraph.add(line);
      index++;
    }

    if (fenceMarker.isNotEmpty) {
      // A stream can stop anywhere. Until the closing fence arrives the text
      // is still a code block, never a paragraph full of backticks.
      blocks.add(
        MarkdownCodeBlock(
          code: code.join('\n'),
          language: fenceLanguage,
          closed: false,
        ),
      );
    } else {
      flushParagraph();
    }
    return blocks;
  }

  static _ParsedTable? _tableAt(int index, List<String> lines) {
    if (index + 1 >= lines.length) {
      return null;
    }
    final headerCells = splitRow(lines[index]);
    if (headerCells == null ||
        headerCells.isEmpty ||
        !lines[index].contains('|')) {
      return null;
    }
    final alignmentCells = splitRow(lines[index + 1]);
    if (alignmentCells == null ||
        alignmentCells.length != headerCells.length ||
        !lines[index + 1].contains('|')) {
      return null;
    }
    final alignments = <MarkdownAlignment>[];
    for (final cell in alignmentCells) {
      final alignment = _alignmentFrom(cell);
      if (alignment == null) {
        return null;
      }
      alignments.add(alignment);
    }

    final rows = <List<String>>[];
    var cursor = index + 2;
    while (cursor < lines.length) {
      final candidate = lines[cursor];
      final trimmed = candidate.trim();
      if (trimmed.isEmpty ||
          !trimmed.contains('|') ||
          _heading(candidate) != null ||
          _isDivider(candidate) ||
          _openingFence(candidate) != null ||
          _isDelimiterRow(candidate)) {
        break;
      }
      final cells = splitRow(candidate);
      if (cells == null) {
        break;
      }
      rows.add(_normalized(cells, headerCells.length));
      cursor++;
    }
    return _ParsedTable(
      header: headerCells,
      alignments: alignments,
      rows: rows,
      nextIndex: cursor,
    );
  }

  static MarkdownAlignment? _alignmentFrom(String cell) {
    final trimmed = cell.trim();
    if (trimmed.isEmpty) {
      return null;
    }
    final leadingColon = trimmed.startsWith(':');
    final trailingColon = trimmed.endsWith(':');
    var dashes = trimmed;
    if (leadingColon) {
      dashes = dashes.substring(1);
    }
    if (trailingColon && dashes.isNotEmpty) {
      dashes = dashes.substring(0, dashes.length - 1);
    }
    if (dashes.isEmpty || dashes.split('').any((char) => char != '-')) {
      return null;
    }
    if (leadingColon && trailingColon) {
      return MarkdownAlignment.center;
    }
    if (trailingColon) {
      return MarkdownAlignment.trailing;
    }
    return MarkdownAlignment.leading;
  }

  static bool _isDelimiterRow(String line) {
    final cells = splitRow(line);
    if (cells == null || cells.isEmpty) {
      return false;
    }
    return cells.every((cell) => _alignmentFrom(cell) != null);
  }

  static List<String> _normalized(List<String> cells, int count) {
    if (cells.length == count) {
      return cells;
    }
    if (cells.length > count) {
      return cells.sublist(0, count);
    }
    return <String>[...cells, ...List<String>.filled(count - cells.length, '')];
  }

  /// Splits one table row on unescaped pipes. A leading/trailing pipe is
  /// optional; `\|` keeps a literal pipe inside a cell.
  ///
  /// Port of `PrismMarkdownParser.splitRow` (PrismMarkdown.swift:209-255).
  static List<String>? splitRow(String line) {
    var content = line.trim();
    if (content.isEmpty) {
      return null;
    }
    final cells = <String>[];
    final current = StringBuffer();
    var escaped = false;
    var sawPipe = false;
    var hadOuterPipe = false;
    if (content.startsWith('|')) {
      content = content.substring(1);
      hadOuterPipe = true;
    }
    if (content.endsWith('|') && !content.endsWith(r'\|')) {
      content = content.substring(0, content.length - 1);
      hadOuterPipe = true;
    }
    for (var i = 0; i < content.length; i++) {
      final character = content[i];
      if (escaped) {
        if (character == '\\') {
          current.write('\\');
        } else if (character == '|') {
          current.write('|');
        } else {
          current.write('\\');
          current.write(character);
        }
        escaped = false;
        continue;
      }
      switch (character) {
        case '\\':
          escaped = true;
        case '|':
          sawPipe = true;
          cells.add(current.toString().trim());
          current.clear();
        default:
          current.write(character);
      }
    }
    if (escaped) {
      current.write('\\');
    }
    if (!sawPipe && !hadOuterPipe) {
      return null;
    }
    cells.add(current.toString().trim());
    if (cells.length == 1 && cells.first.isEmpty) {
      return null;
    }
    return cells;
  }

  // MARK: - Line blocks

  static int _indent(String line) {
    var count = 0;
    while (count < line.length && line[count] == ' ') {
      count++;
    }
    return count;
  }

  static ({int level, String text})? _heading(String line) {
    final indent = _indent(line);
    if (indent > 3) {
      return null;
    }
    final content = line.substring(indent);
    var level = 0;
    while (level < content.length && content[level] == '#') {
      level++;
    }
    if (level < 1 || level > 6) {
      return null;
    }
    if (level >= content.length || !_isWhitespace(content.codeUnitAt(level))) {
      return null;
    }
    var text = content.substring(level).trim();
    while (text.endsWith('#')) {
      text = text.substring(0, text.length - 1).trim();
    }
    return (level: level, text: text);
  }

  static String? _unorderedItem(String line) {
    final indent = _indent(line);
    if (indent > 3) {
      return null;
    }
    final content = line.substring(indent);
    if (content.isEmpty) {
      return null;
    }
    final marker = content[0];
    if (marker != '-' && marker != '+' && marker != '*') {
      return null;
    }
    if (content.length < 2 || !_isWhitespace(content.codeUnitAt(1))) {
      return null;
    }
    return content.substring(1).trim();
  }

  static ({String marker, String text})? _orderedItem(String line) {
    final indent = _indent(line);
    if (indent > 3) {
      return null;
    }
    final content = line.substring(indent);
    var digits = 0;
    while (digits < content.length && _isDigit(content.codeUnitAt(digits))) {
      digits++;
    }
    if (digits == 0 || digits >= content.length) {
      return null;
    }
    final punctuation = content[digits];
    if (punctuation != '.' && punctuation != ')') {
      return null;
    }
    if (digits + 1 >= content.length ||
        !_isWhitespace(content.codeUnitAt(digits + 1))) {
      return null;
    }
    return (
      marker: content.substring(0, digits + 1),
      text: content.substring(digits + 1).trim(),
    );
  }

  static String? _quote(String line) {
    final indent = _indent(line);
    if (indent > 3) {
      return null;
    }
    final content = line.substring(indent);
    if (content.isEmpty || content[0] != '>') {
      return null;
    }
    return content.substring(1).trim();
  }

  static bool _isDivider(String line) {
    final candidate = line.replaceAll(RegExp(r'\s'), '');
    if (candidate.length < 3) {
      return false;
    }
    final marker = candidate[0];
    if (marker != '-' && marker != '*' && marker != '_') {
      return false;
    }
    return candidate.split('').every((char) => char == marker);
  }

  static _FenceOpening? _openingFence(String line) {
    final indent = _indent(line);
    if (indent > 3) {
      return null;
    }
    final content = line.substring(indent);
    if (content.isEmpty) {
      return null;
    }
    final marker = content[0];
    if (marker != '`' && marker != '~') {
      return null;
    }
    var count = 0;
    while (count < content.length && content[count] == marker) {
      count++;
    }
    if (count < 3) {
      return null;
    }
    var language = '';
    final rest = content.substring(count).trim();
    if (rest.isNotEmpty) {
      language = rest.split(RegExp(r'\s+')).first;
      if (language.startsWith('{') && language.endsWith('}')) {
        language = language.substring(1, language.length - 1);
      }
      if (language.startsWith('.')) {
        language = language.substring(1);
      }
    }
    return _FenceOpening(marker, language);
  }

  static bool _closesFence(String line, String marker) {
    final indent = _indent(line);
    if (indent > 3) {
      return false;
    }
    final content = line.substring(indent);
    var count = 0;
    while (count < content.length && content[count] == marker) {
      count++;
    }
    if (count < 3) {
      return false;
    }
    return content.substring(count).trim().isEmpty;
  }

  static bool _isWhitespace(int codeUnit) =>
      codeUnit == 0x20 ||
      codeUnit == 0x09 ||
      codeUnit == 0x0A ||
      codeUnit == 0x0D;

  static bool _isDigit(int codeUnit) => codeUnit >= 0x30 && codeUnit <= 0x39;

  // MARK: - Inline

  /// Splits one inline string into styled runs.
  ///
  /// Supports strong, emphasis, strong+emphasis, code spans, strikethrough,
  /// inline links and `<https://…>` autolinks. Bracketed text without a
  /// destination stays literal, exactly like CommonMark.
  static List<MarkdownInlineRun> parseInline(String markdown) {
    final runs = <MarkdownInlineRun>[];
    _parseInline(
      markdown,
      0,
      markdown.length,
      const <MarkdownInlineMark>{},
      null,
      runs,
      0,
    );
    return _merge(runs);
  }

  static void _parseInline(
    String text,
    int start,
    int end,
    Set<MarkdownInlineMark> marks,
    String? href,
    List<MarkdownInlineRun> out,
    int depth,
  ) {
    if (depth > _maxInlineDepth) {
      out.add(
        MarkdownInlineRun(text.substring(start, end), marks: marks, href: href),
      );
      return;
    }
    final buffer = StringBuffer();
    var i = start;

    void flush() {
      if (buffer.isEmpty) {
        return;
      }
      out.add(MarkdownInlineRun(buffer.toString(), marks: marks, href: href));
      buffer.clear();
    }

    while (i < end) {
      final character = text[i];

      if (character == '\\' && i + 1 < end && _isEscapable(text[i + 1])) {
        buffer.write(text[i + 1]);
        i += 2;
        continue;
      }

      if (character == '`') {
        var count = 1;
        while (i + count < end && text[i + count] == '`') {
          count++;
        }
        final close = _findBacktickClose(text, i + count, count, end);
        if (close >= 0) {
          flush();
          var code = text.substring(i + count, close);
          if (code.length > 1 &&
              code.startsWith(' ') &&
              code.endsWith(' ') &&
              code.trim().isNotEmpty) {
            code = code.substring(1, code.length - 1);
          }
          out.add(
            MarkdownInlineRun(
              code,
              marks: <MarkdownInlineMark>{...marks, MarkdownInlineMark.code},
              href: href,
            ),
          );
          i = close + count;
          continue;
        }
        buffer.write(text.substring(i, i + count));
        i += count;
        continue;
      }

      if (character == '!' && i + 1 < end && text[i + 1] == '[') {
        final link = _matchLink(text, i + 1, end);
        if (link != null) {
          flush();
          // Images have no renderer in the reference (its text view disables
          // graphics); the alt text is the honest fallback.
          _parseInline(
            text,
            link.labelStart,
            link.labelEnd,
            marks,
            href,
            out,
            depth + 1,
          );
          i = link.end;
          continue;
        }
        buffer.write('!');
        i++;
        continue;
      }

      if (character == '[') {
        final link = _matchLink(text, i, end);
        if (link != null) {
          flush();
          final safe = _safeHref(link.url);
          if (safe == null) {
            // `javascript:`, `file:` and friends never become links.
            _parseInline(
              text,
              link.labelStart,
              link.labelEnd,
              marks,
              href,
              out,
              depth + 1,
            );
          } else {
            _parseInline(
              text,
              link.labelStart,
              link.labelEnd,
              <MarkdownInlineMark>{...marks, MarkdownInlineMark.link},
              safe,
              out,
              depth + 1,
            );
          }
          i = link.end;
          continue;
        }
        buffer.write('[');
        i++;
        continue;
      }

      if (character == '<') {
        final close = text.indexOf('>', i + 1);
        if (close > i + 1 && close < end) {
          final candidate = text.substring(i + 1, close);
          final safe = _safeHref(candidate);
          if (safe != null && _isAbsoluteUrl(candidate)) {
            flush();
            out.add(
              MarkdownInlineRun(
                candidate,
                marks: <MarkdownInlineMark>{...marks, MarkdownInlineMark.link},
                href: safe,
              ),
            );
            i = close + 1;
            continue;
          }
        }
        buffer.write('<');
        i++;
        continue;
      }

      if (character == '~' && i + 1 < end && text[i + 1] == '~') {
        final close = text.indexOf('~~', i + 2);
        if (close > i + 2 && close < end) {
          flush();
          _parseInline(
            text,
            i + 2,
            close,
            <MarkdownInlineMark>{...marks, MarkdownInlineMark.strikethrough},
            href,
            out,
            depth + 1,
          );
          i = close + 2;
          continue;
        }
        buffer.write('~~');
        i += 2;
        continue;
      }

      if (character == '*' || character == '_') {
        var length = 1;
        while (length < 3 &&
            i + length < end &&
            text[i + length] == character) {
          length++;
        }
        if (length == 1 &&
            character == '_' &&
            i > 0 &&
            _isWordChar(text.codeUnitAt(i - 1))) {
          buffer.write(character);
          i++;
          continue;
        }
        final delimiter = character * length;
        final closing = _findEmphasisClose(
          text,
          i + length,
          delimiter,
          character,
          length,
          end,
        );
        if (closing >= 0) {
          flush();
          final inner = <MarkdownInlineMark>{...marks};
          if (length >= 2) {
            inner.add(MarkdownInlineMark.bold);
          }
          if (length != 2) {
            inner.add(MarkdownInlineMark.italic);
          }
          _parseInline(text, i + length, closing, inner, href, out, depth + 1);
          i = closing + length;
          continue;
        }
        buffer.write(delimiter);
        i += length;
        continue;
      }

      buffer.write(character);
      i++;
    }
    flush();
  }

  static int _findBacktickClose(String text, int from, int count, int end) {
    var cursor = from;
    while (cursor < end) {
      final found = text.indexOf('`', cursor);
      if (found < 0 || found >= end) {
        return -1;
      }
      var run = 0;
      while (found + run < end && text[found + run] == '`') {
        run++;
      }
      if (run == count) {
        return found;
      }
      cursor = found + run;
    }
    return -1;
  }

  static int _findEmphasisClose(
    String text,
    int from,
    String delimiter,
    String marker,
    int length,
    int end,
  ) {
    var cursor = from;
    while (cursor < end) {
      final found = text.indexOf(delimiter, cursor);
      if (found < 0 || found >= end) {
        return -1;
      }
      // A run longer than the delimiter belongs to a nested marker; do not
      // split `***` into `**` + `*`.
      var run = 0;
      while (found + run < end && text[found + run] == marker) {
        run++;
      }
      if (run == length) {
        if (marker == '_' &&
            found + length < end &&
            _isWordChar(text.codeUnitAt(found + length))) {
          cursor = found + run;
          continue;
        }
        return found;
      }
      cursor = found + run;
    }
    return -1;
  }

  static ({int labelStart, int labelEnd, String url, int end})? _matchLink(
    String text,
    int openBracket,
    int limit,
  ) {
    if (openBracket >= limit || text[openBracket] != '[') {
      return null;
    }
    final closeBracket = text.indexOf(']', openBracket + 1);
    if (closeBracket < 0 ||
        closeBracket >= limit ||
        closeBracket + 1 >= limit ||
        text[closeBracket + 1] != '(') {
      return null;
    }
    var depth = 1;
    var cursor = closeBracket + 2;
    while (cursor < limit) {
      final character = text[cursor];
      if (character == '(') {
        depth++;
      } else if (character == ')') {
        depth--;
        if (depth == 0) {
          break;
        }
      }
      cursor++;
    }
    if (cursor >= limit) {
      return null;
    }
    final labelStart = openBracket + 1;
    final labelEnd = closeBracket;
    final url = text.substring(closeBracket + 2, cursor).trim();
    if (labelEnd <= labelStart || url.isEmpty) {
      return null;
    }
    return (
      labelStart: labelStart,
      labelEnd: labelEnd,
      url: url,
      end: cursor + 1,
    );
  }

  static String? _safeHref(String raw) {
    final value = raw.trim();
    if (value.isEmpty ||
        value.contains(RegExp(r'[\u0000-\u0020]')) ||
        value.contains('"') ||
        value.contains("'")) {
      return null;
    }
    final lower = value.toLowerCase();
    if (lower.startsWith('http://') ||
        lower.startsWith('https://') ||
        lower.startsWith('mailto:')) {
      return value;
    }
    return null;
  }

  static bool _isAbsoluteUrl(String value) {
    final lower = value.toLowerCase();
    return lower.startsWith('http://') ||
        lower.startsWith('https://') ||
        lower.startsWith('mailto:');
  }

  static bool _isEscapable(String character) {
    const escapable = '\\`*_{}[]()#+-.!|~><';
    return escapable.contains(character);
  }

  static bool _isWordChar(int codeUnit) {
    if (_isDigit(codeUnit)) {
      return true;
    }
    if ((codeUnit >= 0x41 && codeUnit <= 0x5A) ||
        (codeUnit >= 0x61 && codeUnit <= 0x7A)) {
      return true;
    }
    return codeUnit >= 0x80;
  }

  static List<MarkdownInlineRun> _merge(List<MarkdownInlineRun> runs) {
    final merged = <MarkdownInlineRun>[];
    for (final run in runs) {
      if (run.text.isEmpty) {
        continue;
      }
      if (merged.isNotEmpty && _sameStyle(merged.last, run)) {
        final last = merged.removeLast();
        merged.add(
          MarkdownInlineRun(
            last.text + run.text,
            marks: last.marks,
            href: last.href,
          ),
        );
        continue;
      }
      merged.add(run);
    }
    return merged;
  }

  static bool _sameStyle(MarkdownInlineRun a, MarkdownInlineRun b) {
    if (a.href != b.href || a.marks.length != b.marks.length) {
      return false;
    }
    return a.marks.containsAll(b.marks);
  }
}

final class _FenceOpening {
  const _FenceOpening(this.marker, this.language);

  final String marker;
  final String language;
}

final class _ParsedTable {
  const _ParsedTable({
    required this.header,
    required this.alignments,
    required this.rows,
    required this.nextIndex,
  });

  final List<String> header;
  final List<MarkdownAlignment> alignments;
  final List<List<String>> rows;
  final int nextIndex;
}
