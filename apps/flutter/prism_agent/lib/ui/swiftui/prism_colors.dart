import 'package:material_ui/material_ui.dart';

/// One resolved Prism surface palette.
///
/// Both tones are copied from `PrismThemePalette` in
/// `apps/macos/Sources/PrismMacOS/PrismAppearance.swift:82–110`. The values are
/// not invented: the light column is exactly the reference's light hex, except
/// for the two AA corrections documented on `dim` and `success`.
class PrismPalette {
  const PrismPalette({
    required this.background,
    required this.chrome,
    required this.sidebar,
    required this.surface,
    required this.surfaceRaised,
    required this.composerSurface,
    required this.line,
    required this.muted,
    required this.dim,
    required this.text,
    required this.textStrong,
    required this.subtleFill,
    required this.onAccent,
    required this.success,
    required this.danger,
    required this.overlayShadow,
  });

  final Color background;
  final Color chrome;
  final Color sidebar;
  final Color surface;
  final Color surfaceRaised;
  final Color composerSurface;
  final Color line;
  final Color muted;
  final Color dim;
  final Color text;
  final Color textStrong;
  final Color subtleFill;
  final Color onAccent;
  final Color success;
  final Color danger;
  final Color overlayShadow;

  /// `PrismAppearance.swift:82–110`, dark tone.
  static const PrismPalette dark = PrismPalette(
    background: Color(0xFF101112),
    chrome: Color(0xFF191A1B),
    sidebar: Color(0xFF151617),
    surface: Color(0xFF1B1D1F),
    surfaceRaised: Color(0xFF222426),
    composerSurface: Color(0xFF141516),
    line: Color(0xFF2A2C2F),
    muted: Color(0xFFA1A29F),
    // The reference's #777976 is 3.85:1 on `surface` and would fail AA for
    // the 8.5–9 pt labels that use `dim`; #8A8C88 keeps the same neutral hue
    // and reaches 4.72:1 while staying quieter than `muted`.
    dim: Color(0xFF8A8C88),
    text: Color(0xFFF0F0ED),
    textStrong: Color(0xFFF5F5F2),
    subtleFill: Color(0xFF2B2D2F),
    onAccent: Color(0xFF101112),
    success: Color(0xFF73C78C),
    danger: Color(0xFFE67A6B),
    overlayShadow: Color(0x8C000000),
  );

  /// `PrismAppearance.swift:82–110`, light tone.
  static const PrismPalette light = PrismPalette(
    background: Color(0xFFF7F7F5),
    chrome: Color(0xFFEFEFED),
    sidebar: Color(0xFFF2F2F0),
    surface: Color(0xFFFFFFFF),
    surfaceRaised: Color(0xFFFFFFFF),
    composerSurface: Color(0xFFFBFBF9),
    line: Color(0xFFDCDCD7),
    muted: Color(0xFF5F625E),
    // #8A8D88 is 2.9:1 on the light chrome — unreadable for 8.5–9 pt copy.
    // #6A6D68 is the lightest neutral that clears AA on `chrome` (4.56:1) and
    // still sits below `muted` (5.37:1) in the hierarchy.
    dim: Color(0xFF6A6D68),
    text: Color(0xFF1B1C1A),
    textStrong: Color(0xFF111210),
    subtleFill: Color(0xFFE7E7E3),
    onAccent: Color(0xFF101112),
    // #2F7D43 is 4.41:1 on `chrome`; one step darker clears AA for the 9 pt
    // «Ключ сохранён» verdict without changing the green.
    success: Color(0xFF2E7A42),
    danger: Color(0xFFB03B2F),
    overlayShadow: Color(0x2E000000),
  );

  static PrismPalette of(Brightness brightness) =>
      brightness == Brightness.light ? light : dark;
}

/// Palette of the macOS reference.
///
/// The values are dynamic: the widgets read these getters during build, and
/// [use] swaps the active palette when the app resolves a new appearance.
/// `buildPrismTheme` calls [use] for tests and previews that pump a bare
/// `MaterialApp`; the running app also calls it from `MaterialApp.builder`
/// after the theme mode has resolved, so “как в системе” follows a live macOS
/// switch without a restart.
///
/// The accent is **not** a constant: it comes from the selected Prism accent
/// (`Theme.of(context).colorScheme.primary`). [neutralAccent] and
/// [defaultAccent] stay compile-time constants because they are default
/// parameters in previews and tests.
abstract final class PrismColors {
  static PrismPalette _active = PrismPalette.dark;

  static PrismPalette get palette => _active;

  /// Switches the palette every following build reads. Called from the theme
  /// root, never from a widget's own build.
  static void use(PrismPalette palette) {
    _active = palette;
  }

  /// PrismAppearance.swift:83
  static Color get background => _active.background;

  /// PrismAppearance.swift:84
  static Color get chrome => _active.chrome;

  /// PrismAppearance.swift:85
  static Color get sidebar => _active.sidebar;

  /// PrismAppearance.swift:86
  static Color get surface => _active.surface;

  /// PrismAppearance.swift:87
  static Color get surfaceRaised => _active.surfaceRaised;

  /// PrismAppearance.swift:88 (`composerSurface`)
  static Color get composerSurface => _active.composerSurface;

  /// PrismAppearance.swift:89
  static Color get line => _active.line;

  /// PrismAppearance.swift:90
  static Color get muted => _active.muted;

  /// PrismAppearance.swift:91
  static Color get dim => _active.dim;

  /// PrismAppearance.swift:92
  static Color get text => _active.text;

  /// PrismAppearance.swift:93
  static Color get textStrong => _active.textStrong;

  /// PrismAppearance.swift:95 — chips and secondary controls.
  static Color get subtleFill => _active.subtleFill;

  /// PrismAppearance.swift:98 — label drawn on an accent-filled control.
  static Color get onAccent => _active.onAccent;

  /// PrismAppearance.swift:101
  static Color get success => _active.success;

  /// PrismAppearance.swift:103
  static Color get danger => _active.danger;

  /// PrismAppearance.swift:105
  static Color get overlayShadow => _active.overlayShadow;

  /// `PrismAppearance.swift:108` — fallback accent for previews and tests.
  static const neutralAccent = Color(0xFFD6D6D6);

  /// A translucent ink for hover fills, chips and hairlines.
  ///
  /// White at 4–12 % is the reference's way of lifting a control off a dark
  /// card, but the same white is invisible on the light `#FFFFFF` surface.
  /// Every such fill must go through this helper so the light tone darkens
  /// instead of disappearing.
  static Color ink({required double alpha}) =>
      (_active.background.computeLuminance() > 0.5
              ? const Color(0xFF000000)
              : const Color(0xFFFFFFFF))
          .withValues(alpha: alpha);

  /// The neutral brand ink: the quiet gray diamond, selected rail markers and
  /// breadcrumb accents. `#D6D6D6` is invisible on the light `#F2F2F0` chrome,
  /// so the light tone uses a dark neutral instead. It is intentionally not
  /// the user accent: brand markers stay neutral when a colour is chosen.
  /// `#777976` read as 3.9:1 on the light rail — below AA for the 9–10 pt
  /// selected labels — so the light value is the darker `#4A4D48` (7.7:1).
  static Color get brandInk => _active.background.computeLuminance() > 0.5
      ? const Color(0xFF4A4D48)
      : neutralAccent;

  /// The window-title ink used by the settings and command-center headers.
  /// The dark reference uses `#D7D8D5`; on the light chrome the same label is
  /// the palette's primary text colour.
  static Color get headerText => _active.background.computeLuminance() > 0.5
      ? const Color(0xFF1B1C1A)
      : const Color(0xFFD7D8D5);

  /// Models.swift:521 — the violet preset of `PrismThemeTokens`. Kept only as
  /// an explicit preview value; the app starts on [neutralAccent].
  static const defaultAccent = Color(0xFF9B7BEA);
}

/// `Color(hex:)` equivalent for six- or eight-digit hex strings.
///
/// The Swift helper lives in `Views.swift:6177`; accent values arrive from the
/// core as `#RRGGBB`, so the parser must accept the `#` and be case-insensitive.
Color prismColorFromHex(String value, {Color? fallback}) {
  final resolvedFallback = fallback ?? PrismColors.text;
  var hex = value.trim().toUpperCase();
  if (hex.startsWith('#')) {
    hex = hex.substring(1);
  }
  if (hex.length != 6 && hex.length != 8) {
    return resolvedFallback;
  }
  final parsed = int.tryParse(hex, radix: 16);
  if (parsed == null) {
    return resolvedFallback;
  }
  if (hex.length == 6) {
    return Color(0xFF000000 | parsed);
  }
  // `#RRGGBBAA`, the same byte order as the Swift parser.
  final alpha = parsed & 0xFF;
  final rgb = (parsed >> 8) & 0xFFFFFF;
  return Color((alpha << 24) | rgb);
}
