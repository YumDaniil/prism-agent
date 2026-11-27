/// Appearance choices stored in the client state file.
///
/// The reference keeps the same three modes in `PrismAppearanceMode`
/// (`PrismAppearance.swift:1–45`) and the same 15 swatches in `AccentPreset`
/// (`Models.swift:454–510`): one monochrome neutral plus 14 chromatic shades.
/// The neutral swatch is the product default, not the violet one.
library;

import 'package:material_ui/material_ui.dart';

enum PrismAppearanceMode {
  system('system'),
  light('light'),
  dark('dark');

  const PrismAppearanceMode(this.storageValue);

  final String storageValue;

  /// The value handed to `MaterialApp.themeMode`. `system` follows the current
  /// macOS setting, including a switch while the app is open.
  ThemeMode get themeMode => switch (this) {
    PrismAppearanceMode.system => ThemeMode.system,
    PrismAppearanceMode.light => ThemeMode.light,
    PrismAppearanceMode.dark => ThemeMode.dark,
  };

  String get titleKey => 'settings.appearance.mode.$storageValue';

  static PrismAppearanceMode fromStorage(Object? value) {
    final raw = value?.toString().trim().toLowerCase() ?? '';
    for (final mode in values) {
      if (mode.storageValue == raw) {
        return mode;
      }
    }
    return PrismAppearanceMode.system;
  }
}

/// One ready-made accent. [hex] is the exact value from
/// `ThemeTokens.forPreset` (`Models.swift:515–527`).
class PrismAccentPreset {
  const PrismAccentPreset(this.id, this.hex);

  final String id;
  final String hex;

  String get titleKey => 'settings.appearance.accent.$id';

  Color get color => PrismAccentPalette.colorOf(hex);

  bool matches(String value) =>
      PrismAccentPalette.normalize(value) == PrismAccentPalette.normalize(hex);
}

abstract final class PrismAccentPalette {
  /// `#D6D6D6`, the monochrome preset and the default for a new profile.
  static const String neutralHex = '#D6D6D6';

  /// `AccentPreset.allCases`: neutral first, then the 14 chromatic shades.
  static const List<PrismAccentPreset> presets = <PrismAccentPreset>[
    PrismAccentPreset('monochrome', neutralHex),
    PrismAccentPreset('red', '#E05252'),
    PrismAccentPreset('orange', '#ED7748'),
    PrismAccentPreset('amber', '#D4AE70'),
    PrismAccentPreset('yellow', '#E3CF58'),
    PrismAccentPreset('lime', '#A7C95C'),
    PrismAccentPreset('green', '#57B77B'),
    PrismAccentPreset('mint', '#45C3A0'),
    PrismAccentPreset('teal', '#36B5AD'),
    PrismAccentPreset('cyan', '#43B9D1'),
    PrismAccentPreset('blue', '#568DE8'),
    PrismAccentPreset('indigo', '#6875DF'),
    PrismAccentPreset('violet', '#9B7BEA'),
    PrismAccentPreset('magenta', '#BF6FDB'),
    PrismAccentPreset('pink', '#E678A2'),
  ];

  /// `#AABBCC` / `AABBCC`, case-insensitive. Anything else is rejected so a
  /// malformed draft can never repaint the whole interface.
  static String? normalize(String value) {
    final trimmed = value.trim().toUpperCase();
    final hex = trimmed.startsWith('#') ? trimmed.substring(1) : trimmed;
    if (!RegExp(r'^[0-9A-F]{6}$').hasMatch(hex)) {
      return null;
    }
    return '#$hex';
  }

  static bool isValid(String value) => normalize(value) != null;

  static Color colorOf(String value) {
    final normalized = normalize(value) ?? neutralHex;
    final parsed = int.parse(normalized.substring(1), radix: 16);
    return Color(0xFF000000 | parsed);
  }

  static PrismAccentPreset? presetFor(String value) {
    for (final preset in presets) {
      if (preset.matches(value)) {
        return preset;
      }
    }
    return null;
  }
}

/// How Prism paints buttons and switches.
///
/// `system` keeps the compact flat chrome that matches the macOS control
/// metrics this client already uses. `standard` uses the reference's custom
/// style: an 8 pt rounded, filled surface and a larger switch
/// (`PrismAppControls.swift:285–360`). Every settings control reads the same
/// scope, so one choice changes all of them at once.
enum PrismControlStyle {
  system('system'),
  standard('standard');

  const PrismControlStyle(this.storageValue);

  final String storageValue;

  String get titleKey => 'settings.appearance.controls.$storageValue';

  static PrismControlStyle fromStorage(Object? value) {
    return value?.toString().trim().toLowerCase() == standard.storageValue
        ? standard
        : system;
  }
}

/// Inherited control style. Null means this subtree was built outside the app
/// (tests, previews) and keeps the shipped `system` look.
class PrismControlStyleScope extends InheritedWidget {
  const PrismControlStyleScope({
    super.key,
    required this.style,
    required super.child,
  });

  final PrismControlStyle style;

  static PrismControlStyle of(BuildContext context) {
    return context
            .dependOnInheritedWidgetOfExactType<PrismControlStyleScope>()
            ?.style ??
        PrismControlStyle.system;
  }

  @override
  bool updateShouldNotify(PrismControlStyleScope oldWidget) =>
      oldWidget.style != style;
}
