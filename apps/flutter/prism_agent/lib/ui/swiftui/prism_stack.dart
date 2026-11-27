import 'package:material_ui/material_ui.dart';

/// Vertical alignment of [PrismHStack], mirroring SwiftUI's `VerticalAlignment`.
enum PrismVerticalAlignment { top, center, bottom, firstBaseline }

/// Horizontal alignment of [PrismVStack], mirroring SwiftUI's
/// `HorizontalAlignment`.
enum PrismHorizontalAlignment { leading, center, trailing }

/// `HStack(alignment:spacing:)`.
///
/// Flutter's [Row] takes the spacing directly, so the translation is exact.
class PrismHStack extends StatelessWidget {
  const PrismHStack({
    super.key,
    this.alignment = PrismVerticalAlignment.center,
    this.spacing = 0,
    required this.children,
  });

  final PrismVerticalAlignment alignment;
  final double spacing;
  final List<Widget> children;

  @override
  Widget build(BuildContext context) {
    return Row(
      crossAxisAlignment: switch (alignment) {
        PrismVerticalAlignment.top => CrossAxisAlignment.start,
        PrismVerticalAlignment.center => CrossAxisAlignment.center,
        PrismVerticalAlignment.bottom => CrossAxisAlignment.end,
        PrismVerticalAlignment.firstBaseline => CrossAxisAlignment.baseline,
      },
      textBaseline: alignment == PrismVerticalAlignment.firstBaseline
          ? TextBaseline.alphabetic
          : null,
      spacing: spacing,
      children: children,
    );
  }
}

/// `VStack(alignment:spacing:)`.
class PrismVStack extends StatelessWidget {
  const PrismVStack({
    super.key,
    this.alignment = PrismHorizontalAlignment.center,
    this.spacing = 0,
    this.mainAxisSize = MainAxisSize.max,
    required this.children,
  });

  final PrismHorizontalAlignment alignment;
  final double spacing;
  final MainAxisSize mainAxisSize;
  final List<Widget> children;

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: switch (alignment) {
        PrismHorizontalAlignment.leading => CrossAxisAlignment.start,
        PrismHorizontalAlignment.center => CrossAxisAlignment.center,
        PrismHorizontalAlignment.trailing => CrossAxisAlignment.end,
      },
      mainAxisSize: mainAxisSize,
      spacing: spacing,
      children: children,
    );
  }
}

/// `Spacer(minLength:)`.
///
/// The widget expands along the parent [Flex] axis. SwiftUI's `minLength` is a
/// lower bound that Flutter's [Expanded] cannot express (the parent hands down
/// a tight constraint), so it is only applied when the spacer is laid out
/// loosely; in practice the reference uses `minLength: 0` and `8`.
class PrismSpacer extends StatelessWidget {
  const PrismSpacer({super.key, this.minLength = 0});

  final double minLength;

  @override
  Widget build(BuildContext context) {
    return Expanded(
      child: ConstrainedBox(
        constraints: BoxConstraints(minWidth: minLength, minHeight: minLength),
        child: const SizedBox.shrink(),
      ),
    );
  }
}

/// `ZStack(alignment:)`.
class PrismZStack extends StatelessWidget {
  const PrismZStack({
    super.key,
    this.alignment = Alignment.center,
    this.fit = StackFit.loose,
    required this.children,
  });

  final AlignmentGeometry alignment;
  final StackFit fit;
  final List<Widget> children;

  @override
  Widget build(BuildContext context) {
    return Stack(alignment: alignment, fit: fit, children: children);
  }
}

/// Fixed gap used where SwiftUI writes `Spacer().frame(width:)` or a bare
/// `SizedBox`. Not part of the reference API, but repeating `SizedBox` in the
/// screen code hides intent.
class PrismGap extends StatelessWidget {
  const PrismGap(this.size, {super.key, this.axis = Axis.horizontal});

  final double size;
  final Axis axis;

  @override
  Widget build(BuildContext context) {
    return axis == Axis.horizontal
        ? SizedBox(width: size)
        : SizedBox(height: size);
  }
}
