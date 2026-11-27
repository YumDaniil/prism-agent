import 'package:material_ui/material_ui.dart';

import 'swiftui/prism_colors.dart';
import 'swiftui/prism_text.dart';

// The palette and text helpers live in the SwiftUI translation layer. They are
// re-exported here so every existing `import 'theme.dart'` keeps working.
export 'swiftui/prism_colors.dart';
export 'swiftui/prism_text.dart';

/// Builds the Prism theme for [brightness] with the chosen [accent].
///
/// There is one builder for every screen: the app passes it to both
/// `MaterialApp.theme` and `MaterialApp.darkTheme`, and the selected
/// `ThemeMode` decides which one Flutter resolves. The surfaces come from
/// [PrismPalette] (both tones copied from `PrismAppearance.swift:82–110`), so a
/// light theme never paints dark text on a near-black card.
///
/// The function also makes [palette] the active one. That is what makes the
/// existing `PrismColors.*` reads in the widget tree resolve the new tone when
/// `MaterialApp` rebuilds after a settings change. The running app overrides it
/// once more in `MaterialApp.builder` after Flutter resolves “как в системе”.
ThemeData buildPrismTheme({
  Color accent = PrismColors.neutralAccent,
  Brightness brightness = Brightness.dark,
}) {
  final palette = PrismPalette.of(brightness);
  PrismColors.use(palette);
  final isDark = brightness == Brightness.dark;
  final resolvedAccent = _readableAccent(accent, brightness);
  final onAccent = _contrastingOnAccent(resolvedAccent);

  final scheme = ColorScheme(
    brightness: brightness,
    primary: resolvedAccent,
    onPrimary: onAccent,
    primaryContainer: resolvedAccent.withValues(alpha: isDark ? 0.18 : 0.14),
    onPrimaryContainer: palette.text,
    secondary: resolvedAccent,
    onSecondary: onAccent,
    secondaryContainer: palette.subtleFill,
    onSecondaryContainer: palette.text,
    tertiary: resolvedAccent,
    onTertiary: onAccent,
    error: palette.danger,
    onError: onAccent,
    surface: palette.surface,
    onSurface: palette.text,
    onSurfaceVariant: palette.muted,
    outline: palette.line,
    outlineVariant: palette.line,
    surfaceContainerLowest: palette.background,
    surfaceContainerLow: palette.sidebar,
    surfaceContainer: palette.surface,
    surfaceContainerHigh: palette.surfaceRaised,
    surfaceContainerHighest: palette.surfaceRaised,
    shadow: palette.overlayShadow,
  );

  final base = ThemeData(
    brightness: brightness,
    useMaterial3: true,
    colorScheme: scheme,
    scaffoldBackgroundColor: palette.background,
    canvasColor: palette.background,
    dividerColor: palette.line,
    splashFactory: NoSplash.splashFactory,
    highlightColor: Colors.transparent,
    hoverColor: Colors.transparent,
  );

  return base.copyWith(
    textTheme: base.textTheme
        .apply(bodyColor: palette.text, displayColor: palette.textStrong)
        .copyWith(
          bodyMedium: prismTextStyle(size: 13, height: 1.45),
          bodySmall: prismTextStyle(size: 11, color: palette.muted),
          titleSmall: prismTextStyle(
            size: 12,
            weight: FontWeight.w600,
            color: palette.textStrong,
          ),
          labelSmall: prismTextStyle(
            size: 8.5,
            weight: FontWeight.w700,
            letterSpacing: 1.3,
            color: palette.dim,
          ),
        ),
    dividerTheme: DividerThemeData(color: palette.line, thickness: 1, space: 1),
    iconTheme: IconThemeData(color: palette.muted, size: 16),
    tooltipTheme: TooltipThemeData(
      decoration: BoxDecoration(
        color: palette.surfaceRaised,
        border: Border.all(color: palette.line),
        borderRadius: BorderRadius.circular(6),
      ),
      textStyle: prismTextStyle(size: 10, color: palette.text),
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 5),
      waitDuration: const Duration(milliseconds: 500),
    ),
    dialogTheme: DialogThemeData(
      backgroundColor: palette.surface,
      surfaceTintColor: Colors.transparent,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(12),
        side: BorderSide(color: palette.line),
      ),
    ),
    bottomSheetTheme: BottomSheetThemeData(
      backgroundColor: palette.surface,
      surfaceTintColor: Colors.transparent,
      shape: RoundedRectangleBorder(
        borderRadius: const BorderRadius.vertical(top: Radius.circular(12)),
        side: BorderSide(color: palette.line),
      ),
    ),
    textSelectionTheme: TextSelectionThemeData(
      cursorColor: resolvedAccent,
      selectionColor: resolvedAccent.withValues(alpha: 0.28),
      selectionHandleColor: resolvedAccent,
    ),
    scrollbarTheme: ScrollbarThemeData(
      thickness: WidgetStateProperty.all(6),
      radius: const Radius.circular(3),
      thumbColor: WidgetStateProperty.all(palette.line),
      trackColor: WidgetStateProperty.all(Colors.transparent),
    ),
    snackBarTheme: SnackBarThemeData(
      backgroundColor: palette.surfaceRaised,
      contentTextStyle: prismTextStyle(size: 11.5),
      behavior: SnackBarBehavior.floating,
    ),
  );
}

/// In a light theme a pale accent is darkened just enough to stay readable as
/// ink and icons. The stored value and the swatch keep the exact chosen hex —
/// only the interactive colour is adjusted. `#D6D6D6` becomes a mid gray
/// instead of vanishing on the `#F7F7F5` surface.
Color _readableAccent(Color accent, Brightness brightness) {
  if (brightness != Brightness.light || accent.computeLuminance() <= 0.45) {
    return accent;
  }
  return Color.alphaBlend(const Color(0x8A000000), accent);
}

/// Dark ink on a light accent, white ink on a dark accent.
///
/// The reference's neutral accent is `#D6D6D6` and keeps a dark label; a custom
/// deep blue must not inherit that label and become unreadable.
Color _contrastingOnAccent(Color accent) {
  final luminance = accent.computeLuminance();
  return luminance > 0.45 ? const Color(0xFF101112) : const Color(0xFFF7F7F5);
}
