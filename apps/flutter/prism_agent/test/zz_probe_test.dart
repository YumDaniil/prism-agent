import 'dart:io';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/global_hotkey.dart';
import 'support/platform_keys.dart';

void main() {
  test('probe', () {
    final a = PrismHotKeySpec.parse('alt+cmd+p').spec;
    final b = PrismHotKeySpec.defaultSpec;
    print('PROBE isMac=${Platform.isMacOS} host=$hostIsMacOS mod=$commandModifier default=${b.displayText} eq=${a == b} defForFalse=${PrismHotKeySpec.defaultFor(false).displayText} exe=${Platform.resolvedExecutable}');
  });
}
