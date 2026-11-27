import 'package:material_ui/material_ui.dart';

import '../../i18n/prism_i18n.dart';
import '../swiftui/prism_colors.dart';
import '../swiftui/prism_metrics.dart';
import '../swiftui/prism_text.dart';

/// The persistent strip above the transcript while the core auto-approves
/// every action.
///
/// Mirrors `PrismAutoApproveBanner` (`PrismAutoApproveBanner.swift:144–203`)
/// and its copy (`PrismAutoApproveCopy`, `:8–118`): red shield, the exact
/// consequence in the title, what stops appearing in the detail, a direct way
/// out («Выключить») and the route to the full explanation («Настройки…»).
/// It is a thin, non-modal row: it never covers the composer.
class PrismAutoApproveBanner extends StatelessWidget {
  const PrismAutoApproveBanner({
    super.key,
    required this.irreversible,
    required this.onDisable,
    required this.onOpenSettings,
    this.accent,
  });

  /// True when the second switch is also on: deletion, kill and git rollback
  /// skip the card too, so the text must be stronger.
  final bool irreversible;
  final VoidCallback onDisable;
  final VoidCallback onOpenSettings;
  final Color? accent;

  /// `PrismAutoApprovePalette.tint` (`PrismAutoApproveBanner.swift:135`).
  static const Color tint = Color(0xFFD9635A);

  String get _title =>
      irreversible ? tr('banner.auto_all_delete') : tr('banner.auto_all');

  String get _detail =>
      irreversible ? tr('banner.desc_full') : tr('banner.desc_normal');

  String get _warning =>
      irreversible ? tr('banner.warning_full') : tr('banner.warning_normal');

  @override
  Widget build(BuildContext context) {
    final accent = this.accent ?? Theme.of(context).colorScheme.primary;
    // See approval_card.dart: a ButtonStyle.textStyle without a family
    // replaces the ambient font and renders tofu in the golden bundle.
    final family = DefaultTextStyle.of(context).style.fontFamily;
    final buttonTextStyle = prismTextStyle(
      size: PrismMetrics.approvalButtonTextSize,
      weight: FontWeight.w600,
      color: Theme.of(context).colorScheme.onPrimary,
    ).copyWith(fontFamily: family);
    return Container(
      key: const Key('auto_approve_banner'),
      padding: const EdgeInsets.symmetric(
        horizontal: PrismMetrics.autoApproveBannerPaddingHorizontal,
        vertical: PrismMetrics.autoApproveBannerPaddingVertical,
      ),
      decoration: BoxDecoration(
        color: tint.withValues(
          alpha: PrismMetrics.autoApproveBannerFillOpacity,
        ),
        borderRadius: BorderRadius.circular(
          PrismMetrics.autoApproveBannerRadius,
        ),
        border: Border.all(
          color: tint.withValues(
            alpha: PrismMetrics.autoApproveBannerBorderOpacity,
          ),
        ),
      ),
      child: Row(
        children: [
          const Icon(
            Icons.gpp_maybe_rounded,
            size: PrismMetrics.autoApproveBannerIconSize,
            color: tint,
          ),
          const SizedBox(width: PrismMetrics.autoApproveBannerSpacing),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              spacing: 2,
              children: [
                Text(
                  _title,
                  key: const Key('auto_approve_banner_title'),
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: prismTextStyle(
                    size: PrismMetrics.autoApproveBannerTitleSize,
                    weight: FontWeight.w600,
                    color: tint,
                  ),
                ),
                Text(
                  _detail,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: prismTextStyle(
                    size: PrismMetrics.autoApproveBannerDetailSize,
                    color: PrismColors.muted,
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(width: 8),
          Tooltip(
            message: _warning,
            child: FilledButton(
              key: const Key('auto_approve_disable'),
              onPressed: onDisable,
              style: FilledButton.styleFrom(
                backgroundColor: tint,
                foregroundColor: Theme.of(context).colorScheme.onPrimary,
                padding: const EdgeInsets.symmetric(horizontal: 10),
                minimumSize: const Size(
                  0,
                  PrismMetrics.autoApproveBannerButtonHeight,
                ),
                tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(
                    PrismMetrics.approvalButtonRadius,
                  ),
                ),
                textStyle: buttonTextStyle,
              ),
              child: Text(tr('banner.disable')),
            ),
          ),
          const SizedBox(width: 8),
          OutlinedButton(
            key: const Key('auto_approve_settings'),
            onPressed: onOpenSettings,
            style: OutlinedButton.styleFrom(
              foregroundColor: accent,
              side: BorderSide(color: accent.withValues(alpha: 0.55)),
              padding: const EdgeInsets.symmetric(horizontal: 10),
              minimumSize: const Size(
                0,
                PrismMetrics.autoApproveBannerButtonHeight,
              ),
              tapTargetSize: MaterialTapTargetSize.shrinkWrap,
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(
                  PrismMetrics.approvalButtonRadius,
                ),
              ),
              textStyle: buttonTextStyle.copyWith(color: accent),
            ),
            child: Text(tr('banner.settings')),
          ),
        ],
      ),
    );
  }
}
