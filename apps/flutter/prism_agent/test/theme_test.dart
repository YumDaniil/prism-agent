import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/ui/theme.dart';

/// WCAG 2.1 relative-luminance contrast ratio.
double _contrast(Color foreground, Color background) {
  final a = foreground.computeLuminance();
  final b = background.computeLuminance();
  final hi = a > b ? a : b;
  final lo = a > b ? b : a;
  return (hi + 0.05) / (lo + 0.05);
}

void main() {
  test('dark palette matches the parity table exactly', () {
    // Values are copied from PrismAppearance.swift:83–108 (dark tone); a change
    // here is a deliberate design change, not an incidental refactor.
    expect(PrismColors.background, const Color(0xFF101112));
    expect(PrismColors.sidebar, const Color(0xFF151617));
    expect(PrismColors.surface, const Color(0xFF1B1D1F));
    expect(PrismColors.surfaceRaised, const Color(0xFF222426));
    expect(PrismColors.composerSurface, const Color(0xFF141516));
    expect(PrismColors.line, const Color(0xFF2A2C2F));
    expect(PrismColors.muted, const Color(0xFFA1A29F));
    // Deliberate contrast fix: the reference's #777976 is 3.85:1 on the
    // surface, below AA for the 8.5–9 pt labels drawn in `dim`.
    expect(PrismColors.dim, const Color(0xFF8A8C88));
    expect(PrismColors.text, const Color(0xFFF0F0ED));
    expect(PrismColors.textStrong, const Color(0xFFF5F5F2));
    expect(PrismColors.success, const Color(0xFF73C78C));
    expect(PrismColors.danger, const Color(0xFFE67A6B));
  });

  test('body copy is 13 over 1.45 and chrome text inherits the theme', () {
    final style = prismTextStyle(size: 13, height: 1.45);
    expect(style.fontSize, 13);
    expect(style.height, 1.45);
    expect(style.fontFamily, isNull);
  });

  test('the accent is taken from the theme, not hard-coded', () {
    const custom = Color(0xFF4FA3D1);
    final theme = buildPrismTheme(accent: custom);
    expect(theme.colorScheme.primary, custom);
    expect(theme.colorScheme.secondary, custom);
  });

  test('small palette text clears WCAG AA on every surface in both tones', () {
    // 9–13 pt copy uses text/muted/dim/success/danger; all of them must stay
    // at 4.5:1 or better wherever they can land. This is the guard that keeps
    // a future palette tweak from quietly making the light theme unreadable.
    for (final palette in <PrismPalette>[
      PrismPalette.light,
      PrismPalette.dark,
    ]) {
      // `brandInk`/`headerText` resolve from the active palette.
      PrismColors.use(palette);
      final surfaces = <String, Color>{
        'background': palette.background,
        'chrome': palette.chrome,
        'sidebar': palette.sidebar,
        'surface': palette.surface,
        'composer': palette.composerSurface,
      };
      final inks = <String, Color>{
        'text': palette.text,
        'muted': palette.muted,
        'dim': palette.dim,
        'success': palette.success,
        'danger': palette.danger,
        'brandInk': PrismColors.brandInk,
        'headerText': PrismColors.headerText,
      };
      for (final surface in surfaces.entries) {
        for (final ink in inks.entries) {
          expect(
            _contrast(ink.value, surface.value),
            greaterThanOrEqualTo(4.5),
            reason:
                '${ink.key} on ${surface.key} '
                '(${palette == PrismPalette.light ? 'light' : 'dark'})',
          );
        }
      }
    }
  });

  test('ink overlays invert with the tone', () {
    PrismColors.use(PrismPalette.dark);
    expect(
      PrismColors.ink(alpha: 0.05),
      const Color(0xFFFFFFFF).withValues(alpha: 0.05),
    );
    PrismColors.use(PrismPalette.light);
    expect(
      PrismColors.ink(alpha: 0.05),
      const Color(0xFF000000).withValues(alpha: 0.05),
    );
    // Leave the shared static in its default tone for the other tests.
    PrismColors.use(PrismPalette.dark);
  });
}
