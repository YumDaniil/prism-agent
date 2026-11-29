import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/i18n/prism_i18n.dart';
import 'package:prism_agent/i18n/prism_strings.dart';
import 'package:prism_agent/ui/widgets/command_center.dart';
import 'package:prism_agent/ui/widgets/settings_window.dart';

/// Guards the translation layer:
///  * every key used through `tr('…')` exists in the catalog;
///  * every catalog entry has both languages;
///  * no user-visible Russian literal lives outside the catalog.
///
/// Debug/log statements are service text, not interface copy: the scanner
/// skips literals whose statement is a `debug.*`, `_log`, `_protocolError` or
/// `_append` call. Everything else in `lib/` must go through the catalog.

/// One string literal found in a Dart source file.
class _Literal {
  const _Literal(this.line, this.text);

  final int line;
  final String text;
}

/// Strips comments and returns every string literal with its line number.
List<_Literal> _literals(String source) {
  final result = <_Literal>[];
  var index = 0;
  var line = 1;
  var inLineComment = false;
  var inBlockComment = false;
  String? quote;
  var triple = false;

  void advance() {
    if (source[index] == '\n') {
      line++;
    }
    index++;
  }

  while (index < source.length) {
    if (inLineComment) {
      if (source[index] == '\n') {
        inLineComment = false;
      }
      advance();
      continue;
    }
    if (inBlockComment) {
      if (source.startsWith('*/', index)) {
        inBlockComment = false;
        index += 2;
      } else {
        advance();
      }
      continue;
    }
    if (quote != null) {
      final marker = triple ? quote * 3 : quote;
      final startLine = line;
      final buffer = StringBuffer();
      while (index < source.length) {
        if (source.startsWith(marker, index)) {
          index += marker.length;
          break;
        }
        if (!triple && source[index] == r'\' && index + 1 < source.length) {
          buffer.write(source[index]);
          index++;
          buffer.write(source[index]);
          advance();
          continue;
        }
        if (source[index] == '\n') {
          line++;
        }
        buffer.write(source[index]);
        index++;
      }
      result.add(_Literal(startLine, buffer.toString()));
      quote = null;
      triple = false;
      continue;
    }
    if (source.startsWith('//', index)) {
      inLineComment = true;
      index += 2;
      continue;
    }
    if (source.startsWith('/*', index)) {
      inBlockComment = true;
      index += 2;
      continue;
    }
    final char = source[index];
    if (char == "'" || char == '"') {
      final isTriple = source.startsWith(char * 3, index);
      quote = char;
      triple = isTriple;
      index += isTriple ? 3 : 1;
      continue;
    }
    advance();
  }
  return result;
}

bool _isServiceStatement(List<String> lines, int lineNumber) {
  // Walk back to the beginning of the statement (a line ending with `;`), and
  // treat a debug/log call anywhere in that span as service text. Multi-line
  // adjacent string literals inherit the call that started them.
  for (
    var line = lineNumber - 1;
    line >= 0 && line >= lineNumber - 12;
    line--
  ) {
    final text = lines[line];
    if (text.contains('debug.') ||
        text.contains('_log(') ||
        text.contains('_protocolError(') ||
        text.contains('_append(')) {
      return true;
    }
    if (text.trimRight().endsWith(';')) {
      return false;
    }
  }
  return false;
}

void main() {
  final lib = Directory('lib');
  // Paths arrive with the host separator (`lib\i18n\…` on Windows), so the
  // exclusion is built from the separator rather than hard-coded to `/`.
  final i18n = '${Platform.pathSeparator}i18n${Platform.pathSeparator}';
  final dartFiles = lib
      .listSync(recursive: true)
      .whereType<File>()
      .where((file) => file.path.endsWith('.dart'))
      .where((file) => !file.path.contains(i18n))
      .toList();

  test('the catalog has both languages for every key', () {
    expect(PrismStrings.keys, isNotEmpty);
    for (final key in PrismStrings.keys) {
      final ru = PrismStrings.lookup(key, PrismLanguage.russian);
      final en = PrismStrings.lookup(key, PrismLanguage.english);
      expect(ru, isNotNull, reason: 'missing ru for $key');
      expect(en, isNotNull, reason: 'missing en for $key');
      expect(ru, isNotEmpty, reason: 'empty ru for $key');
      expect(en, isNotEmpty, reason: 'empty en for $key');
    }
  });

  test('every tr() key used in lib exists in the catalog', () {
    final pattern = RegExp(r"\btr\(\s*'([^']+)'");
    final missing = <String>{};
    for (final file in dartFiles) {
      final source = file.readAsStringSync();
      for (final match in pattern.allMatches(source)) {
        final key = match.group(1)!;
        if (key.contains(r'$')) {
          continue; // Dynamic key; covered by the section loop below.
        }
        if (!PrismStrings.keys.contains(key)) {
          final line = source.substring(0, match.start).split('\n').length;
          missing.add('${file.path}:$line → $key');
        }
      }
    }
    expect(missing, isEmpty, reason: 'unknown translation keys: $missing');
  });

  test('settings and command-center dynamic keys exist for every section', () {
    for (final section in PrismSettingsSection.values) {
      for (final suffix in <String>['title', 'description', 'keywords']) {
        final key = 'settings.nav.${section.id}.$suffix';
        expect(PrismStrings.keys, contains(key), reason: 'missing $key');
      }
    }
    for (final section in PrismCommandCenterSection.values) {
      final key = 'command.tab.${section.id}';
      expect(PrismStrings.keys, contains(key), reason: 'missing $key');
    }
  });

  test('no visible Russian literal lives outside the catalog', () {
    final cyrillic = RegExp('[А-Яа-яЁё]');
    final violations = <String>[];
    for (final file in dartFiles) {
      final source = file.readAsStringSync();
      final lines = source.split('\n');
      for (final literal in _literals(source)) {
        if (!cyrillic.hasMatch(literal.text)) {
          continue;
        }
        if (_isServiceStatement(lines, literal.line)) {
          continue;
        }
        violations.add(
          '${file.path}:${literal.line} → "${literal.text.trim()}"',
        );
      }
    }
    expect(
      violations,
      isEmpty,
      reason:
          'Russian UI text must go through PrismStrings (lib/i18n/prism_strings.dart):\n'
          '${violations.join('\n')}',
    );
  });
}
