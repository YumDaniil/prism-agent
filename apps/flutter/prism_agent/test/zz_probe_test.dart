import 'dart:io';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/global_hotkey.dart';
import 'support/platform_keys.dart';

void main() {
  test('probe', () {
    // ignore: avoid_print
    print('isMac=${Platform.isMacOS} host=$hostIsMacOS mod=$commandModifier default=${PrismHotKeySpec.defaultSpec.displayText} exe=${Platform.resolvedExecutable} version=${Platform.operatingSystemVersion}');
  });
}

// hostIsMacOS true on Windows is impossible; this probe prints the values the
// other suites read so a failure can be told apart from a stale binary.
