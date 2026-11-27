import 'package:material_ui/material_ui.dart';

import '../../i18n/prism_i18n.dart';
import '../swiftui/prism_colors.dart';
import '../swiftui/prism_text.dart';

/// «Обучение» — the short getting-started window from the Prism menu.
///
/// The reference restarts its onboarding flow here. This client has no staged
/// onboarding, so the window is an honest reference card: the five things a
/// person can do right now, each with the real shortcut, and no invented
/// progress, steps or completion state.
class PrismTrainingWindow extends StatelessWidget {
  const PrismTrainingWindow({
    super.key,
    required this.onClose,
    required this.onOpenSettings,
    required this.onOpenCommandCenter,
  });

  final VoidCallback onClose;
  final VoidCallback onOpenSettings;
  final VoidCallback onOpenCommandCenter;

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    return ColoredBox(
      key: const Key('training_window'),
      color: PrismColors.background.withValues(alpha: 0.97),
      child: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 760, maxHeight: 620),
          child: Container(
            margin: const EdgeInsets.all(24),
            decoration: BoxDecoration(
              color: PrismColors.surface,
              borderRadius: BorderRadius.circular(13),
              border: Border.all(color: PrismColors.line),
            ),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: <Widget>[
                _header(context, accent),
                Flexible(
                  child: SingleChildScrollView(
                    padding: const EdgeInsets.fromLTRB(24, 8, 24, 16),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      spacing: 10,
                      children: <Widget>[
                        Text(
                          tr('training.intro'),
                          key: const Key('training_intro'),
                          style: prismTextStyle(
                            size: 11,
                            height: 1.5,
                            color: PrismColors.muted,
                          ),
                        ),
                        _tip(
                          icon: Icons.chat_bubble_outline_rounded,
                          title: tr('training.tip.chat.title'),
                          body: tr('training.tip.chat.body'),
                          shortcut: '⌘N',
                        ),
                        _tip(
                          icon: Icons.key_rounded,
                          title: tr('training.tip.key.title'),
                          body: tr('training.tip.key.body'),
                          shortcut: '⌘,',
                        ),
                        _tip(
                          icon: Icons.memory_rounded,
                          title: tr('training.tip.model.title'),
                          body: tr('training.tip.model.body'),
                        ),
                        _tip(
                          icon: Icons.bolt_rounded,
                          title: tr('training.tip.modes.title'),
                          body: tr('training.tip.modes.body'),
                        ),
                        _tip(
                          icon: Icons.grid_view_rounded,
                          title: tr('training.tip.command.title'),
                          body: tr('training.tip.command.body'),
                          shortcut: '⌘.',
                        ),
                      ],
                    ),
                  ),
                ),
                _footer(accent),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _header(BuildContext context, Color accent) {
    return Container(
      height: 48,
      padding: const EdgeInsets.symmetric(horizontal: 24),
      decoration: BoxDecoration(
        border: Border(bottom: BorderSide(color: PrismColors.line)),
      ),
      child: Row(
        children: <Widget>[
          Icon(Icons.school_outlined, size: 16, color: accent),
          const SizedBox(width: 8),
          Text(
            tr('app.menu.training'),
            key: const Key('training_title'),
            style: prismTextStyle(
              size: 13,
              weight: FontWeight.w600,
              color: PrismColors.textStrong,
            ),
          ),
          const Spacer(),
          IconButton(
            key: const Key('training_close'),
            icon: const Icon(Icons.close_rounded, size: 15),
            color: PrismColors.muted,
            tooltip: tr('common.close'),
            onPressed: onClose,
          ),
        ],
      ),
    );
  }

  Widget _tip({
    required IconData icon,
    required String title,
    required String body,
    String? shortcut,
  }) {
    return Container(
      padding: const EdgeInsets.fromLTRB(13, 11, 13, 11),
      decoration: BoxDecoration(
        color: PrismColors.surfaceRaised,
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: PrismColors.line),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Icon(icon, size: 14, color: PrismColors.muted),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              spacing: 3,
              children: <Widget>[
                Text(
                  title,
                  style: prismTextStyle(
                    size: 10.5,
                    weight: FontWeight.w600,
                    color: PrismColors.textStrong,
                  ),
                ),
                Text(
                  body,
                  style: prismTextStyle(
                    size: 10,
                    height: 1.45,
                    color: PrismColors.muted,
                  ),
                ),
              ],
            ),
          ),
          if (shortcut != null) ...<Widget>[
            const SizedBox(width: 10),
            Text(
              shortcut,
              style: prismMonoStyle(fontSize: 10, color: PrismColors.dim),
            ),
          ],
        ],
      ),
    );
  }

  Widget _footer(Color accent) {
    return Container(
      padding: const EdgeInsets.fromLTRB(24, 10, 24, 14),
      decoration: BoxDecoration(
        border: Border(top: BorderSide(color: PrismColors.line)),
      ),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.end,
        spacing: 8,
        children: <Widget>[
          _TrainingButton(
            key: const Key('training_open_settings'),
            label: tr('training.open_settings'),
            onPressed: onOpenSettings,
          ),
          _TrainingButton(
            key: const Key('training_open_command_center'),
            label: tr('training.open_command_center'),
            onPressed: onOpenCommandCenter,
          ),
          _TrainingButton(
            key: const Key('training_done'),
            label: tr('training.done'),
            prominent: true,
            onPressed: onClose,
          ),
        ],
      ),
    );
  }
}

class _TrainingButton extends StatelessWidget {
  const _TrainingButton({
    super.key,
    required this.label,
    required this.onPressed,
    this.prominent = false,
  });

  final String label;
  final VoidCallback onPressed;
  final bool prominent;

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    return TextButton(
      onPressed: onPressed,
      style: TextButton.styleFrom(
        backgroundColor: prominent ? accent.withValues(alpha: 0.14) : null,
        foregroundColor: accent,
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(6),
          side: BorderSide(
            color: prominent
                ? accent.withValues(alpha: 0.45)
                : PrismColors.line,
          ),
        ),
      ),
      child: Text(
        label,
        style: prismTextStyle(
          size: 10.5,
          weight: prominent ? FontWeight.w600 : FontWeight.w500,
          color: accent,
        ),
      ),
    );
  }
}
