import 'package:material_ui/material_ui.dart';

import '../core/interface_scale.dart';

/// Applies the saved interface zoom to a subtree.
///
/// `MediaQuery.textScaler` is the Flutter-native equivalent of the reference's
/// metric multiplier: every `Text` in the subtree (chat, sidebar, settings,
/// command center, dialogs opened above this widget in the real app) grows and
/// shrinks by the same factor, and a rebuild repaints immediately.
///
/// The value is absolute, not multiplicative, so nesting this widget (the app
/// root and the workspace) cannot compound the percentage.
class PrismInterfaceScaleView extends StatelessWidget {
  const PrismInterfaceScaleView({
    super.key,
    required this.scale,
    required this.child,
  });

  /// Key used by tests to read the applied [TextScaler].
  static const Key mediaQueryKey = Key('interface_scale_media_query');

  final double scale;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    final zoom = PrismInterfaceScale.normalized(scale);
    // Always the same widget shape: swapping `child` for a `MediaQuery` around
    // it would re-inflate the whole workspace (and the PlatformMenuBar locked
    // delegate) on the first zoom step.
    return MediaQuery(
      key: mediaQueryKey,
      data: MediaQuery.of(context).copyWith(
        textScaler: zoom == PrismInterfaceScale.normal
            ? TextScaler.noScaling
            : TextScaler.linear(zoom),
      ),
      child: child,
    );
  }
}
