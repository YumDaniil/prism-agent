import 'package:material_ui/material_ui.dart';

import 'prism_colors.dart';

/// SwiftUI's `.font(.system(size:weight:design:))` for Flutter.
///
/// Chrome text uses the platform UI font (no explicit family, so it inherits
/// the app font); `monospaced` switches to SF Mono with the same fallbacks the
/// previous text helper used.
class PrismText extends StatelessWidget {
  const PrismText(
    this.text, {
    super.key,
    this.size = 13,
    this.weight = FontWeight.w400,
    this.color,
    this.monospaced = false,
    this.letterSpacing,
    this.height,
    this.maxLines,
    this.overflow,
    this.textAlign,
    this.softWrap,
  });

  final String text;
  final double size;
  final FontWeight weight;
  final Color? color;
  final bool monospaced;
  final double? letterSpacing;
  final double? height;
  final int? maxLines;
  final TextOverflow? overflow;
  final TextAlign? textAlign;
  final bool? softWrap;

  @override
  Widget build(BuildContext context) {
    final style = monospaced
        ? prismMonoStyle(
            fontSize: size,
            color: color ?? PrismColors.text,
            fontWeight: weight,
            height: height ?? 1.35,
          ).copyWith(letterSpacing: letterSpacing)
        : prismTextStyle(
            size: size,
            weight: weight,
            color: color ?? PrismColors.text,
            height: height,
            letterSpacing: letterSpacing,
          );
    return Text(
      text,
      style: style,
      maxLines: maxLines,
      overflow: overflow,
      textAlign: textAlign,
      softWrap: softWrap,
    );
  }
}

/// Base style for chrome copy. `height` is nullable on purpose: most labels in
/// the Swift reference rely on the font's natural line height.
TextStyle prismTextStyle({
  double size = 13,
  FontWeight weight = FontWeight.w400,
  Color? color,
  double? height,
  double? letterSpacing,
  FontStyle? fontStyle,
}) {
  return TextStyle(
    fontSize: size,
    fontWeight: weight,
    color: color ?? PrismColors.text,
    height: height,
    letterSpacing: letterSpacing,
    fontStyle: fontStyle,
  );
}

/// Monospaced style for shortcuts, paths and command output.
TextStyle prismMonoStyle({
  double fontSize = 9,
  Color? color,
  FontWeight fontWeight = FontWeight.w400,
  double height = 1.35,
}) {
  return TextStyle(
    fontFamily: 'SF Mono',
    fontFamilyFallback: const <String>[
      'Menlo',
      'Consolas',
      'DejaVu Sans Mono',
      'monospace',
    ],
    fontSize: fontSize,
    fontWeight: fontWeight,
    color: color ?? PrismColors.dim,
    height: height,
  );
}

/// Shortcut chords contain `⌘`, which SF Mono does not cover. Apple Symbols
/// supplies it on macOS; the rest of the fallback chain keeps the chord
/// readable elsewhere.
TextStyle prismShortcutStyle({double fontSize = 10, Color? color}) {
  return prismMonoStyle(
    fontSize: fontSize,
    color: color ?? PrismColors.muted,
  ).copyWith(
    fontFamilyFallback: const <String>[
      'Apple Symbols',
      'Menlo',
      'Consolas',
      'DejaVu Sans Mono',
      'monospace',
    ],
  );
}
