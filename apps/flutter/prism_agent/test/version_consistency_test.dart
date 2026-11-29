import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

/// The six files that carry the shipped version: `pubspec.yaml`,
/// `lib/core/app_info.dart`, the four runner titles, and `Runner.rc`'s
/// `PrismBuild`. A release bumps all of them together; forgetting one is
/// invisible until a build opens with the previous title, so this guard reads
/// the files and names the one left behind.
///
/// `lib/core/app_info.dart` is the source of truth for the human-readable
/// four-segment version and the build number. `pubspec.yaml` carries the
/// three-segment form Flutter requires plus the same build. The four runner
/// files carry the ready-to-display title.
const List<String> _runnerFiles = <String>[
  'macos/Runner/Info.plist',
  'macos/Runner/MainFlutterWindow.swift',
  'windows/runner/main.cpp',
  'linux/runner/my_application.cc',
];

class _AppInfoVersion {
  const _AppInfoVersion(this.version, this.build);

  final String version;
  final int build;

  String get displayVersion => '$version (build $build)';
  String get windowTitle => 'Prism Agent $displayVersion';
}

_AppInfoVersion? _readAppInfo(String root, List<String> issues) {
  final file = File('$root/lib/core/app_info.dart');
  if (!file.existsSync()) {
    issues.add('lib/core/app_info.dart: файл не найден');
    return null;
  }
  final source = file.readAsStringSync();
  final version = RegExp(r"static const String version = '([^']+)';")
      .firstMatch(source)
      ?.group(1);
  final buildText = RegExp(r'static const int build = (\d+);')
      .firstMatch(source)
      ?.group(1);
  if (version == null || buildText == null) {
    issues.add(
      'lib/core/app_info.dart: не найдены `static const String version` '
      'или `static const int build`',
    );
    return null;
  }
  return _AppInfoVersion(version, int.parse(buildText));
}

void _checkPubspec(String root, _AppInfoVersion app, List<String> issues) {
  final file = File('$root/pubspec.yaml');
  if (!file.existsSync()) {
    issues.add('pubspec.yaml: файл не найден');
    return;
  }
  final match = RegExp(
    r'^version:\s*(\d+\.\d+\.\d+)\+(\d+)\s*$',
    multiLine: true,
  ).firstMatch(file.readAsStringSync());
  if (match == null) {
    issues.add(
      'pubspec.yaml: нет строки `version: <x.y.z>+<build>` '
      '(ожидалось `version: ${_baseVersion(app.version)}+${app.build}`)',
    );
    return;
  }
  final base = match.group(1)!;
  final build = int.parse(match.group(2)!);
  final expectedBase = _baseVersion(app.version);
  if (base != expectedBase) {
    issues.add(
      'pubspec.yaml: версия `$base`, а lib/core/app_info.dart говорит '
      '`$expectedBase` (полная версия ${app.version})',
    );
  }
  if (build != app.build) {
    issues.add(
      'pubspec.yaml: сборка `$build`, а lib/core/app_info.dart говорит '
      '`${app.build}`',
    );
  }
}

String _baseVersion(String version) {
  final parts = version.split('.');
  return parts.length >= 3 ? parts.take(3).join('.') : version;
}

/// The sixth place: `windows/runner/Runner.rc`'s `PrismBuild` string, which
/// the Explorer's file properties show and which the build-number columns of
/// `VERSIONINFO` cannot hold.
final RegExp _rcBuildPattern = RegExp(r'VALUE\s+"PrismBuild",\s*"([^"]+)"');

/// Returns one entry per file that disagrees. Empty means all six are in sync.
/// `skip` names paths to leave out — a tree where `apps/macos` cannot be
/// touched still checks everything else.
List<String> prismVersionIssues(String root, {Set<String> skip = const {}}) {
  final issues = <String>[];
  final app = _readAppInfo(root, issues);
  if (app == null) {
    return issues;
  }
  _checkPubspec(root, app, issues);
  final rcSource = File('$root/windows/runner/Runner.rc').readAsStringSync();
  final rcBuild = _rcBuildPattern.firstMatch(rcSource)?.group(1);
  if (rcBuild != app.displayVersion) {
    issues.add(
      rcBuild == null
          ? 'windows/runner/Runner.rc: нет строки `"PrismBuild", '
                '"${app.displayVersion}"`'
          : 'windows/runner/Runner.rc: `PrismBuild` = "$rcBuild", а ожидалось '
                '"${app.displayVersion}"',
    );
  }
  for (final path in _runnerFiles) {
    if (skip.contains(path)) {
      continue;
    }
    final file = File('$root/$path');
    if (!file.existsSync()) {
      issues.add('$path: файл не найден');
      continue;
    }
    final source = file.readAsStringSync();
    if (!source.contains(app.windowTitle)) {
      final found = RegExp(
        r'Prism Agent\s+\d+\.\d+\.\d+(?:\.\d+)?\s+\(build\s+\d+\)',
      ).firstMatch(source)?.group(0);
      issues.add(
        found == null
            ? '$path: нет заголовка `"${app.windowTitle}"`'
            : '$path: заголовок `"$found"`, а ожидался '
                  '`"${app.windowTitle}"`',
      );
    }
  }
  return issues;
}

void main() {
  test('all six version files carry the same version and build', () {
    // `apps/macos/**` is the reference app and stays untouched by Flutter
    // releases; its two files are checked whenever they are edited there.
    final issues = prismVersionIssues(
      Directory.current.path,
      skip: const {
        'macos/Runner/Info.plist',
        'macos/Runner/MainFlutterWindow.swift',
      },
    );
    expect(
      issues,
      isEmpty,
      reason:
          'Версия разошлась между файлами. Поднимите все шесть мест одной '
          'правкой:\n${issues.map((issue) => '  • $issue').join('\n')}',
    );
  });

  test('the guard names the file that was left on the previous build', () {
    final root = Directory.systemTemp.createTempSync('prism-version-guard-');
    addTearDown(() => root.deleteSync(recursive: true));
    void write(String path, String text) {
      final file = File('${root.path}/$path');
      file.parent.createSync(recursive: true);
      file.writeAsStringSync(text);
    }

    write(
      'lib/core/app_info.dart',
      "abstract final class PrismAppInfo {\n"
          "  static const String version = '0.1.10.49';\n"
          '  static const int build = 287;\n'
          '}\n',
    );
    write('pubspec.yaml', 'name: prism_agent\nversion: 0.1.10+287\n');
    write(
      'windows/runner/Runner.rc',
      'VALUE "PrismBuild", "0.1.10.49 (build 287)" "\\0"',
    );
    for (final path in _runnerFiles) {
      write(path, 'Prism Agent 0.1.10.49 (build 287)');
    }
    // One runner still opens with the previous build.
    write(
      'linux/runner/my_application.cc',
      'gtk_window_set_title(window, "Prism Agent 0.1.10.48 (build 286)");',
    );

    final issues = prismVersionIssues(root.path);
    expect(issues, hasLength(1));
    expect(issues.single, contains('linux/runner/my_application.cc'));
    expect(issues.single, contains('0.1.10.48 (build 286)'));
    expect(issues.single, contains('0.1.10.49 (build 287)'));
  });

  test('the guard accepts the next consistent build', () {
    final root = Directory.systemTemp.createTempSync('prism-version-guard-');
    addTearDown(() => root.deleteSync(recursive: true));
    void write(String path, String text) {
      final file = File('${root.path}/$path');
      file.parent.createSync(recursive: true);
      file.writeAsStringSync(text);
    }

    write(
      'lib/core/app_info.dart',
      "abstract final class PrismAppInfo {\n"
          "  static const String version = '0.1.10.49';\n"
          '  static const int build = 287;\n'
          '}\n',
    );
    write('pubspec.yaml', 'name: prism_agent\nversion: 0.1.10+287\n');
    write(
      'windows/runner/Runner.rc',
      'VALUE "PrismBuild", "0.1.10.49 (build 287)" "\\0"',
    );
    for (final path in _runnerFiles) {
      write(path, 'Prism Agent 0.1.10.49 (build 287)');
    }

    expect(prismVersionIssues(root.path), isEmpty);
  });

  test('the guard names Runner.rc left on the previous build', () {
    final root = Directory.systemTemp.createTempSync('prism-version-guard-');
    addTearDown(() => root.deleteSync(recursive: true));
    void write(String path, String text) {
      final file = File('${root.path}/$path');
      file.parent.createSync(recursive: true);
      file.writeAsStringSync(text);
    }

    write(
      'lib/core/app_info.dart',
      "abstract final class PrismAppInfo {\n"
          "  static const String version = '0.1.10.49';\n"
          '  static const int build = 287;\n'
          '}\n',
    );
    write('pubspec.yaml', 'name: prism_agent\nversion: 0.1.10+287\n');
    for (final path in _runnerFiles) {
      write(path, 'Prism Agent 0.1.10.49 (build 287)');
    }
    write(
      'windows/runner/Runner.rc',
      'VALUE "PrismBuild", "0.1.10.48 (build 286)" "\\0"',
    );

    final issues = prismVersionIssues(root.path);
    expect(issues, hasLength(1));
    expect(issues.single, contains('windows/runner/Runner.rc'));
    expect(issues.single, contains('0.1.10.48 (build 286)'));
  });

  test('the guard reports a pubspec build that was not bumped', () {
    final root = Directory.systemTemp.createTempSync('prism-version-guard-');
    addTearDown(() => root.deleteSync(recursive: true));
    void write(String path, String text) {
      final file = File('${root.path}/$path');
      file.parent.createSync(recursive: true);
      file.writeAsStringSync(text);
    }

    write(
      'lib/core/app_info.dart',
      "abstract final class PrismAppInfo {\n"
          "  static const String version = '0.1.10.49';\n"
          '  static const int build = 287;\n'
          '}\n',
    );
    write('pubspec.yaml', 'name: prism_agent\nversion: 0.1.10+286\n');
    write(
      'windows/runner/Runner.rc',
      'VALUE "PrismBuild", "0.1.10.49 (build 287)" "\\0"',
    );
    for (final path in _runnerFiles) {
      write(path, 'Prism Agent 0.1.10.49 (build 287)');
    }

    final issues = prismVersionIssues(root.path);
    expect(issues, hasLength(1));
    expect(issues.single, contains('pubspec.yaml'));
    expect(issues.single, contains('286'));
    expect(issues.single, contains('287'));
  });
}
