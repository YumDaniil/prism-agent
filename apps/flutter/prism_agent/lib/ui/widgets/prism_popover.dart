import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';

/// A non-modal anchored popover, the Flutter counterpart of SwiftUI's
/// `.popover(isPresented:arrowEdge:)`.
///
/// The panel is measured first and then placed above the anchor, exactly like
/// the reference's bottom-arrow popovers; when there is no room above it flips
/// below. A transparent full-screen layer closes it on an outside click.
/// [popoverHeight] is only passed for panels whose height the reference fixes
/// (the model picker is 340 × 420); every other panel keeps its intrinsic
/// height so no size is invented here.
class PrismPopoverAnchor extends StatefulWidget {
  const PrismPopoverAnchor({
    super.key,
    required this.popoverWidth,
    required this.triggerBuilder,
    required this.popoverBuilder,
    this.popoverHeight,
    this.anchorGap = _arrowGap,
  });

  /// The space SwiftUI's popover arrow occupies between the panel and the
  /// anchor. The port draws no arrow, so the same distance is kept as a gap.
  static const double _arrowGap = 8;

  final double popoverWidth;
  final double? popoverHeight;
  final double anchorGap;
  final Widget Function(BuildContext context, bool isOpen, VoidCallback toggle)
  triggerBuilder;
  final Widget Function(BuildContext context, VoidCallback close)
  popoverBuilder;

  @override
  State<PrismPopoverAnchor> createState() => _PrismPopoverAnchorState();
}

class _PrismPopoverAnchorState extends State<PrismPopoverAnchor> {
  final GlobalKey _anchorKey = GlobalKey();
  OverlayEntry? _entry;

  bool get _isOpen => _entry != null;

  @override
  void dispose() {
    _removeEntry();
    super.dispose();
  }

  @override
  void didUpdateWidget(covariant PrismPopoverAnchor oldWidget) {
    super.didUpdateWidget(oldWidget);
    // The host rebuilt with new data (a level pick, a refreshed catalog). The
    // overlay lives outside this subtree, so ask it to rebuild from the
    // current widget instead of keeping the snapshot taken when it opened.
    // markNeedsBuild is illegal while the host is building, so defer one frame.
    _scheduleOverlayRebuild();
  }

  bool _overlayRebuildScheduled = false;

  void _scheduleOverlayRebuild() {
    final entry = _entry;
    if (entry == null || _overlayRebuildScheduled) {
      return;
    }
    _overlayRebuildScheduled = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _overlayRebuildScheduled = false;
      if (!mounted || _entry != entry) {
        return;
      }
      entry.markNeedsBuild();
    });
  }

  void _removeEntry() {
    _entry?.remove();
    _entry = null;
  }

  void _close() {
    if (_entry == null) {
      return;
    }
    _removeEntry();
    if (mounted) {
      setState(() {});
    }
  }

  void _toggle() {
    if (_isOpen) {
      _close();
    } else {
      _open();
    }
  }

  void _open() {
    // The nearest overlay, so the panel stays inside the window the chip lives
    // in: opening settings (or the chat panel) must not leave a mode popover
    // drawn above them from a backdrop that is no longer on top.
    final overlay = Overlay.of(context);
    final anchorContext = _anchorKey.currentContext;
    final anchorBox = anchorContext?.findRenderObject() as RenderBox?;
    final overlayBox = overlay.context.findRenderObject() as RenderBox?;
    if (anchorBox == null || overlayBox == null || !anchorBox.hasSize) {
      return;
    }
    final origin = anchorBox.localToGlobal(Offset.zero, ancestor: overlayBox);
    final anchor = origin & anchorBox.size;

    _entry = OverlayEntry(
      builder: (overlayContext) => _PrismPopoverLayer(
        anchor: anchor,
        width: widget.popoverWidth,
        height: widget.popoverHeight,
        gap: widget.anchorGap,
        onClose: _close,
        builder: (overlayContext, close) =>
            widget.popoverBuilder(overlayContext, close),
      ),
    );
    overlay.insert(_entry!);
    setState(() {});
  }

  @override
  Widget build(BuildContext context) {
    return KeyedSubtree(
      key: _anchorKey,
      child: widget.triggerBuilder(context, _isOpen, _toggle),
    );
  }
}

class _PrismPopoverLayer extends StatelessWidget {
  const _PrismPopoverLayer({
    required this.anchor,
    required this.width,
    required this.height,
    required this.gap,
    required this.onClose,
    required this.builder,
  });

  final Rect anchor;
  final double width;
  final double? height;
  final double gap;
  final VoidCallback onClose;
  final Widget Function(BuildContext context, VoidCallback close) builder;

  @override
  Widget build(BuildContext context) {
    Widget panel = builder(context, onClose);
    if (height != null) {
      panel = SizedBox(width: width, height: height, child: panel);
    } else {
      panel = ConstrainedBox(
        constraints: BoxConstraints(maxWidth: width),
        child: panel,
      );
    }
    return Stack(
      children: [
        Positioned.fill(
          child: GestureDetector(
            behavior: HitTestBehavior.opaque,
            onTap: onClose,
            child: const SizedBox.expand(),
          ),
        ),
        Positioned.fill(
          child: CustomSingleChildLayout(
            delegate: _PrismPopoverLayout(anchor: anchor, gap: gap),
            child: Material(type: MaterialType.transparency, child: panel),
          ),
        ),
      ],
    );
  }
}

class _PrismPopoverLayout extends SingleChildLayoutDelegate {
  const _PrismPopoverLayout({required this.anchor, required this.gap});

  final Rect anchor;
  final double gap;

  static const double _edge = 8;

  @override
  BoxConstraints getConstraintsForChild(BoxConstraints constraints) {
    return BoxConstraints(
      maxWidth: math.max(_edge, constraints.maxWidth - _edge * 2),
      maxHeight: math.max(_edge, constraints.maxHeight - _edge * 2),
    );
  }

  @override
  Offset getPositionForChild(Size size, Size childSize) {
    var left = anchor.center.dx - childSize.width / 2;
    left = left.clamp(
      _edge,
      math.max(_edge, size.width - childSize.width - _edge),
    );
    var top = anchor.top - childSize.height - gap;
    if (top < _edge) {
      top = anchor.bottom + gap;
    }
    top = top.clamp(
      _edge,
      math.max(_edge, size.height - childSize.height - _edge),
    );
    return Offset(left, top);
  }

  @override
  bool shouldRelayout(_PrismPopoverLayout oldDelegate) {
    return anchor != oldDelegate.anchor || gap != oldDelegate.gap;
  }
}
