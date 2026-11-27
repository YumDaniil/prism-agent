import 'package:material_ui/material_ui.dart';

import '../swiftui/prism_colors.dart';
import '../swiftui/prism_metrics.dart';

/// A quiet grey block standing in for text that has not arrived from Core yet.
///
/// The fill is the same white 5.5 % overlay the reference uses for row
/// separators (`Views.swift:3627`), so a skeleton reads as chrome rather than
/// as a second, invented surface.
class PrismSkeletonLine extends StatelessWidget {
  const PrismSkeletonLine({
    super.key,
    this.width,
    this.height = PrismMetrics.skeletonLineHeight,
    this.radius = PrismMetrics.skeletonRadius,
  });

  final double? width;
  final double height;
  final double radius;

  @override
  Widget build(BuildContext context) {
    return Container(
      width: width,
      height: height,
      decoration: BoxDecoration(
        color: PrismColors.ink(alpha: PrismMetrics.skeletonFillOpacity),
        borderRadius: BorderRadius.circular(radius),
      ),
    );
  }
}

/// Fades its child in once, on the first frame.
///
/// Deliberately a one-shot tween: an indefinitely repeating shimmer would keep
/// `pumpAndSettle` from ever settling in the widget tests and would also pull
/// attention away from the answer that is being read.
class PrismSkeletonFade extends StatelessWidget {
  const PrismSkeletonFade({super.key, required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) {
    return TweenAnimationBuilder<double>(
      tween: Tween<double>(begin: 0, end: 1),
      duration: PrismMetrics.skeletonFade,
      curve: Curves.easeOut,
      builder: (context, value, child) => Opacity(opacity: value, child: child),
      child: child,
    );
  }
}

/// Sidebar-shaped placeholder rows: dot, title and a shorter second line.
///
/// Anatomy follows `_ChatTile` below (`9` pt insets, 7 pt dot, 9 pt gap,
/// 4 pt text gap), so the list does not jump when the real rows replace it.
class PrismSkeletonChatRows extends StatelessWidget {
  const PrismSkeletonChatRows({
    super.key,
    this.rows = 3,
    this.padding = const EdgeInsets.symmetric(
      horizontal: PrismMetrics.skeletonRowHorizontalPadding,
    ),
  });

  final int rows;
  final EdgeInsets padding;

  static const List<double> _titleWidths = <double>[118, 92, 104, 84];
  static const List<double> _subtitleWidths = <double>[72, 56, 64, 48];

  @override
  Widget build(BuildContext context) {
    return PrismSkeletonFade(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: <Widget>[
          for (var index = 0; index < rows; index++)
            Padding(
              padding: padding.add(
                const EdgeInsets.only(bottom: PrismMetrics.skeletonRowSpacing),
              ),
              child: SizedBox(
                height: PrismMetrics.skeletonRowHeight,
                child: Padding(
                  padding: const EdgeInsets.symmetric(
                    vertical: PrismMetrics.skeletonRowVerticalPadding,
                  ),
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: <Widget>[
                      Padding(
                        padding: const EdgeInsets.only(top: 4),
                        child: PrismSkeletonLine(
                          width: PrismMetrics.skeletonDotSize,
                          height: PrismMetrics.skeletonDotSize,
                          radius: PrismMetrics.skeletonDotSize / 2,
                        ),
                      ),
                      const SizedBox(
                        width: PrismMetrics.sidebarRowInnerSpacing,
                      ),
                      Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        spacing: PrismMetrics.skeletonTextSpacing,
                        children: <Widget>[
                          PrismSkeletonLine(
                            width: _titleWidths[index % _titleWidths.length],
                            height: PrismMetrics.skeletonTitleHeight,
                          ),
                          PrismSkeletonLine(
                            width:
                                _subtitleWidths[index % _subtitleWidths.length],
                            height: 5,
                          ),
                        ],
                      ),
                    ],
                  ),
                ),
              ),
            ),
        ],
      ),
    );
  }
}

/// Flat list placeholder for panels that are not the sidebar (model picker,
/// model manager, skill list).
class PrismSkeletonTextRows extends StatelessWidget {
  const PrismSkeletonTextRows({
    super.key,
    this.rows = 4,
    this.padding = const EdgeInsets.symmetric(
      horizontal: PrismMetrics.skeletonRowHorizontalPadding,
    ),
  });

  final int rows;
  final EdgeInsets padding;

  static const List<double> _widths = <double>[168, 132, 196, 148, 120];

  @override
  Widget build(BuildContext context) {
    return PrismSkeletonFade(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          for (var index = 0; index < rows; index++)
            Padding(
              padding: padding.add(
                const EdgeInsets.symmetric(vertical: 6, horizontal: 4),
              ),
              child: Row(
                children: <Widget>[
                  PrismSkeletonLine(
                    width: _widths[index % _widths.length],
                    height: PrismMetrics.skeletonLineHeight + 1,
                  ),
                  const SizedBox(width: 10),
                  const Expanded(child: PrismSkeletonLine(height: 5)),
                ],
              ),
            ),
        ],
      ),
    );
  }
}

/// Card-shaped placeholder used by «Память» and the skill list: a short
/// heading followed by a few body lines.
class PrismSkeletonCard extends StatelessWidget {
  const PrismSkeletonCard({super.key, this.lines = 3});

  final int lines;

  static const List<double> _lineWidths = <double>[220, 260, 180, 240];

  @override
  Widget build(BuildContext context) {
    return PrismSkeletonFade(
      child: Container(
        padding: const EdgeInsets.all(PrismMetrics.skeletonCardPadding),
        decoration: BoxDecoration(
          color: PrismColors.sidebar,
          borderRadius: BorderRadius.circular(PrismMetrics.controlCardRadius),
          border: Border.all(
            color: PrismColors.ink(
              alpha: PrismMetrics.controlCardStrokeOpacity,
            ),
          ),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          spacing: PrismMetrics.skeletonCardSpacing,
          children: <Widget>[
            const PrismSkeletonLine(width: 96, height: 8),
            for (var index = 0; index < lines; index++)
              PrismSkeletonLine(
                width: _lineWidths[index % _lineWidths.length],
                height: 5,
              ),
          ],
        ),
      ),
    );
  }
}
