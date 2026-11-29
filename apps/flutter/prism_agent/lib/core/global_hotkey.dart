import 'dart:io';

import 'package:flutter/services.dart';

/// Why a chord could not be turned into a [PrismHotKeySpec].
enum PrismHotKeyError {
  empty,
  missingKey,
  missingModifier,
  reserved,
  unknownKey,
}

/// A parsed chord or the reason parsing failed.
class PrismHotKeyParse {
  const PrismHotKeyParse.ok(PrismHotKeySpec this.spec) : error = null;
  const PrismHotKeyParse.failed(PrismHotKeyError this.error) : spec = null;

  final PrismHotKeySpec? spec;
  final PrismHotKeyError? error;

  bool get isOk => spec != null;
}

/// One system-wide shortcut: a printable key plus Carbon-style modifiers.
///
/// The value is layout independent: [key] is the ANSI label of the physical
/// key, not the character the current keyboard layout would produce. That is
/// what `RegisterEventHotKey` takes, so ⌥⌘P on a Russian layout still means
/// the physical P key.
class PrismHotKeySpec {
  const PrismHotKeySpec({
    required this.key,
    this.control = false,
    this.alt = false,
    this.shift = false,
    this.meta = false,
  });

  /// Uppercase letter, digit, `F1`–`F12` or a named key (`Space`, `Left`, …).
  final String key;
  final bool control;
  final bool alt;
  final bool shift;
  final bool meta;

  /// The reference's default, `PrismGlobalHotKeySpec.optionCommandP` (⌥⌘P).
  static const PrismHotKeySpec optionCommandP = PrismHotKeySpec(
    key: 'P',
    alt: true,
    meta: true,
  );

  /// ⌃⌥P — the same chord after the owner's rule (Command → Control,
  /// Option → Alt) off macOS.
  static const PrismHotKeySpec controlAltP = PrismHotKeySpec(
    key: 'P',
    control: true,
    alt: true,
  );

  /// The default chord for [isMac]'s platform: ⌥⌘P on macOS, Ctrl+Alt+P
  /// everywhere else. On Windows/Linux `meta` is the Win/Super key, which is
  /// reserved by the shell, so the system-wide chord must not use it.
  static PrismHotKeySpec defaultFor(bool isMac) =>
      isMac ? optionCommandP : controlAltP;

  /// The default chord for the platform this build runs on.
  static PrismHotKeySpec get defaultSpec => defaultFor(Platform.isMacOS);

  /// At least one of ⌘, ⌥ or ⌃. Shift alone is not accepted: a global
  /// `⇧P` would steal an ordinary capital letter from every application.
  bool get hasCommandModifier => control || alt || meta;

  /// `⌃⌥⇧⌘P`, the order the reference prints.
  String get displayText {
    final buffer = StringBuffer();
    if (control) {
      buffer.write('⌃');
    }
    if (alt) {
      buffer.write('⌥');
    }
    if (shift) {
      buffer.write('⇧');
    }
    if (meta) {
      buffer.write('⌘');
    }
    buffer.write(_displayLabels[key] ?? key);
    return buffer.toString();
  }

  /// The durable form written to `client-state.json`: `alt+cmd+p`.
  String get storageValue {
    final parts = <String>[
      if (control) 'ctrl',
      if (alt) 'alt',
      if (shift) 'shift',
      if (meta) 'cmd',
      key.toLowerCase(),
    ];
    return parts.join('+');
  }

  /// What the macOS runner reads to build a Carbon hot key.
  Map<String, Object?> toChannelMap() => <String, Object?>{
    'key': key,
    'control': control,
    'alt': alt,
    'shift': shift,
    'meta': meta,
  };

  /// Returns null when the chord breaks a rule the system cannot honour.
  PrismHotKeyError? validate() {
    if (!hasCommandModifier) {
      return PrismHotKeyError.missingModifier;
    }
    // ⌘Q and ⇧⌘Q are the system Quit equivalents; Carbon would either refuse
    // them or take Quit away from every application. ⌥⌘Q is left available.
    if (key == 'Q' && meta && !control && !alt) {
      return PrismHotKeyError.reserved;
    }
    return null;
  }

  /// Parses `alt+cmd+p`, `⌥⌘P`, `option+command+P` and similar forms.
  ///
  /// Modifier order does not matter and duplicates collapse. A failed parse
  /// says exactly which rule was broken so the settings row can explain it.
  static PrismHotKeyParse parse(String raw) {
    // The display form (`⌥⌘P`) glues the glyphs to the key; split the leading
    // modifier glyphs before the ordinary `+` split.
    final tokens = <String>[];
    var rest = raw.trim();
    while (rest.isNotEmpty && '⌃⌥⇧⌘'.contains(rest[0])) {
      tokens.add(rest[0]);
      rest = rest.substring(1);
    }
    tokens.addAll(
      rest
          .split('+')
          .map((token) => token.trim().toLowerCase())
          .where((token) => token.isNotEmpty),
    );
    if (tokens.isEmpty) {
      return const PrismHotKeyParse.failed(PrismHotKeyError.empty);
    }
    var control = false;
    var alt = false;
    var shift = false;
    var meta = false;
    String? key;
    for (final token in tokens) {
      switch (token) {
        case 'ctrl' || 'control' || '⌃':
          control = true;
        case 'alt' || 'option' || 'opt' || '⌥':
          alt = true;
        case 'shift' || '⇧':
          shift = true;
        case 'cmd' || 'command' || 'meta' || 'super' || '⌘':
          meta = true;
        default:
          final parsedKey = _keyTokens[token];
          if (parsedKey == null) {
            return const PrismHotKeyParse.failed(PrismHotKeyError.unknownKey);
          }
          if (key != null && key != parsedKey) {
            return const PrismHotKeyParse.failed(PrismHotKeyError.unknownKey);
          }
          key = parsedKey;
      }
    }
    if (key == null) {
      return const PrismHotKeyParse.failed(PrismHotKeyError.missingKey);
    }
    final spec = PrismHotKeySpec(
      key: key,
      control: control,
      alt: alt,
      shift: shift,
      meta: meta,
    );
    final invalid = spec.validate();
    if (invalid != null) {
      return PrismHotKeyParse.failed(invalid);
    }
    return PrismHotKeyParse.ok(spec);
  }

  /// Convenience for callers that treat any failure the same way.
  static PrismHotKeySpec? tryParse(String raw) => parse(raw).spec;

  /// Builds a spec from a recorded key press. Returns the broken rule instead
  /// of a spec when the press is not a usable global chord (a bare letter, a
  /// bare modifier, an unsupported key).
  static PrismHotKeyParse capture(
    PhysicalKeyboardKey physicalKey, {
    required bool control,
    required bool alt,
    required bool shift,
    required bool meta,
  }) {
    final token = _physicalKeys[physicalKey];
    if (token == null) {
      return const PrismHotKeyParse.failed(PrismHotKeyError.unknownKey);
    }
    final spec = PrismHotKeySpec(
      key: token,
      control: control,
      alt: alt,
      shift: shift,
      meta: meta,
    );
    final invalid = spec.validate();
    if (invalid != null) {
      return PrismHotKeyParse.failed(invalid);
    }
    return PrismHotKeyParse.ok(spec);
  }

  @override
  bool operator ==(Object other) {
    return other is PrismHotKeySpec &&
        other.key == key &&
        other.control == control &&
        other.alt == alt &&
        other.shift == shift &&
        other.meta == meta;
  }

  @override
  int get hashCode => Object.hash(key, control, alt, shift, meta);

  @override
  String toString() => displayText;
}

/// Printable labels for keys whose [PrismHotKeySpec.key] is a word.
const Map<String, String> _displayLabels = <String, String>{
  'Space': 'Space',
  'Return': 'Return',
  'Tab': 'Tab',
  'Escape': 'Esc',
  'Left': '←',
  'Right': '→',
  'Up': '↑',
  'Down': '↓',
  'Home': 'Home',
  'End': 'End',
  'PageUp': 'PgUp',
  'PageDown': 'PgDn',
  'Delete': 'Del',
  'Backspace': '⌫',
};

const Map<String, String> _keyTokens = <String, String>{
  'a': 'A',
  'b': 'B',
  'c': 'C',
  'd': 'D',
  'e': 'E',
  'f': 'F',
  'g': 'G',
  'h': 'H',
  'i': 'I',
  'j': 'J',
  'k': 'K',
  'l': 'L',
  'm': 'M',
  'n': 'N',
  'o': 'O',
  'p': 'P',
  'q': 'Q',
  'r': 'R',
  's': 'S',
  't': 'T',
  'u': 'U',
  'v': 'V',
  'w': 'W',
  'x': 'X',
  'y': 'Y',
  'z': 'Z',
  '0': '0',
  '1': '1',
  '2': '2',
  '3': '3',
  '4': '4',
  '5': '5',
  '6': '6',
  '7': '7',
  '8': '8',
  '9': '9',
  'f1': 'F1',
  'f2': 'F2',
  'f3': 'F3',
  'f4': 'F4',
  'f5': 'F5',
  'f6': 'F6',
  'f7': 'F7',
  'f8': 'F8',
  'f9': 'F9',
  'f10': 'F10',
  'f11': 'F11',
  'f12': 'F12',
  'space': 'Space',
  'return': 'Return',
  'enter': 'Return',
  'tab': 'Tab',
  'escape': 'Escape',
  'esc': 'Escape',
  'left': 'Left',
  'right': 'Right',
  'up': 'Up',
  'down': 'Down',
  'home': 'Home',
  'end': 'End',
  'pageup': 'PageUp',
  'pgup': 'PageUp',
  'pagedown': 'PageDown',
  'pgdn': 'PageDown',
  'delete': 'Delete',
  'del': 'Delete',
  'backspace': 'Backspace',
};

/// ANSI physical keys the recorder accepts. Kept explicit so a chord can be
/// stored as a stable label and mapped to the same Carbon key code on macOS.
final Map<PhysicalKeyboardKey, String> _physicalKeys =
    <PhysicalKeyboardKey, String>{
      PhysicalKeyboardKey.keyA: 'A',
      PhysicalKeyboardKey.keyB: 'B',
      PhysicalKeyboardKey.keyC: 'C',
      PhysicalKeyboardKey.keyD: 'D',
      PhysicalKeyboardKey.keyE: 'E',
      PhysicalKeyboardKey.keyF: 'F',
      PhysicalKeyboardKey.keyG: 'G',
      PhysicalKeyboardKey.keyH: 'H',
      PhysicalKeyboardKey.keyI: 'I',
      PhysicalKeyboardKey.keyJ: 'J',
      PhysicalKeyboardKey.keyK: 'K',
      PhysicalKeyboardKey.keyL: 'L',
      PhysicalKeyboardKey.keyM: 'M',
      PhysicalKeyboardKey.keyN: 'N',
      PhysicalKeyboardKey.keyO: 'O',
      PhysicalKeyboardKey.keyP: 'P',
      PhysicalKeyboardKey.keyQ: 'Q',
      PhysicalKeyboardKey.keyR: 'R',
      PhysicalKeyboardKey.keyS: 'S',
      PhysicalKeyboardKey.keyT: 'T',
      PhysicalKeyboardKey.keyU: 'U',
      PhysicalKeyboardKey.keyV: 'V',
      PhysicalKeyboardKey.keyW: 'W',
      PhysicalKeyboardKey.keyX: 'X',
      PhysicalKeyboardKey.keyY: 'Y',
      PhysicalKeyboardKey.keyZ: 'Z',
      PhysicalKeyboardKey.digit0: '0',
      PhysicalKeyboardKey.digit1: '1',
      PhysicalKeyboardKey.digit2: '2',
      PhysicalKeyboardKey.digit3: '3',
      PhysicalKeyboardKey.digit4: '4',
      PhysicalKeyboardKey.digit5: '5',
      PhysicalKeyboardKey.digit6: '6',
      PhysicalKeyboardKey.digit7: '7',
      PhysicalKeyboardKey.digit8: '8',
      PhysicalKeyboardKey.digit9: '9',
      PhysicalKeyboardKey.f1: 'F1',
      PhysicalKeyboardKey.f2: 'F2',
      PhysicalKeyboardKey.f3: 'F3',
      PhysicalKeyboardKey.f4: 'F4',
      PhysicalKeyboardKey.f5: 'F5',
      PhysicalKeyboardKey.f6: 'F6',
      PhysicalKeyboardKey.f7: 'F7',
      PhysicalKeyboardKey.f8: 'F8',
      PhysicalKeyboardKey.f9: 'F9',
      PhysicalKeyboardKey.f10: 'F10',
      PhysicalKeyboardKey.f11: 'F11',
      PhysicalKeyboardKey.f12: 'F12',
      PhysicalKeyboardKey.space: 'Space',
      PhysicalKeyboardKey.enter: 'Return',
      PhysicalKeyboardKey.tab: 'Tab',
      PhysicalKeyboardKey.escape: 'Escape',
      PhysicalKeyboardKey.arrowLeft: 'Left',
      PhysicalKeyboardKey.arrowRight: 'Right',
      PhysicalKeyboardKey.arrowUp: 'Up',
      PhysicalKeyboardKey.arrowDown: 'Down',
      PhysicalKeyboardKey.home: 'Home',
      PhysicalKeyboardKey.end: 'End',
      PhysicalKeyboardKey.pageUp: 'PageUp',
      PhysicalKeyboardKey.pageDown: 'PageDown',
      PhysicalKeyboardKey.delete: 'Delete',
      PhysicalKeyboardKey.backspace: 'Backspace',
    };
