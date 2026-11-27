import 'package:material_ui/material_ui.dart';

/// `.prismPadding(...)` / `.padding(...)`.
extension PrismPaddingModifier on Widget {
  Widget prismPadding({
    double? all,
    double? horizontal,
    double? vertical,
    double? top,
    double? bottom,
    double? left,
    double? right,
  }) {
    final resolvedLeft = left ?? horizontal ?? all ?? 0;
    final resolvedRight = right ?? horizontal ?? all ?? 0;
    final resolvedTop = top ?? vertical ?? all ?? 0;
    final resolvedBottom = bottom ?? vertical ?? all ?? 0;
    return Padding(
      padding: EdgeInsets.fromLTRB(
        resolvedLeft,
        resolvedTop,
        resolvedRight,
        resolvedBottom,
      ),
      child: this,
    );
  }
}

/// `.prismFrame(width:)`.
extension PrismWidthModifier on Widget {
  Widget prismWidth(double width) => SizedBox(width: width, child: this);

  /// `.prismFrame(height:)`.
  Widget prismHeight(double height) => SizedBox(height: height, child: this);

  /// `.prismFrame(maxWidth:)`.
  Widget prismMaxWidth(double maxWidth) => ConstrainedBox(
    constraints: BoxConstraints(maxWidth: maxWidth),
    child: this,
  );

  /// `.prismFrame(minHeight:)`.
  Widget prismMinHeight(double minHeight) => ConstrainedBox(
    constraints: BoxConstraints(minHeight: minHeight),
    child: this,
  );

  /// `.background(color, in: RoundedRectangle(cornerRadius:))` plus the
  /// `.overlay(RoundedRectangle(...).stroke(...))` pair that always follows it
  /// in the reference.
  Widget prismBackground({
    required Color color,
    double radius = 0,
    BorderSide? stroke,
  }) {
    if (radius <= 0 && stroke == null) {
      return ColoredBox(color: color, child: this);
    }
    return DecoratedBox(
      decoration: BoxDecoration(
        color: color,
        borderRadius: radius > 0 ? BorderRadius.circular(radius) : null,
        border: stroke == null ? null : Border.fromBorderSide(stroke),
      ),
      child: this,
    );
  }

  /// `.overlay(RoundedRectangle(cornerRadius:).stroke(...))`.
  Widget prismBorder({
    required Color color,
    double radius = 0,
    double width = 1,
  }) {
    return DecoratedBox(
      position: DecorationPosition.foreground,
      decoration: BoxDecoration(
        borderRadius: radius > 0 ? BorderRadius.circular(radius) : null,
        border: Border.all(color: color, width: width),
      ),
      child: this,
    );
  }

  /// `.opacity(...)`.
  Widget prismOpacity(double opacity) => Opacity(opacity: opacity, child: this);
}
