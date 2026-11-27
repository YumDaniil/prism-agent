import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../../core/chat_controller.dart';
import '../../core/model_catalog.dart';
import '../swiftui/prism_colors.dart';
import '../swiftui/prism_metrics.dart';
import '../swiftui/prism_text.dart';
import 'model_picker.dart';
import 'prism_controls.dart';
import 'prism_skeleton.dart';
import '../../i18n/prism_i18n.dart';

/// Model management panel: the provider's real catalog, the current model and
/// a working selection through `prism.model.select`.
///
/// The reference's `ModelVisibilityEditor` (Views.swift:2406–2525) also has
/// per-model visibility toggles. Those are stored in the macOS app's local
/// preferences and have no Core RPC, so they are intentionally not reproduced;
/// this panel only does what Core supports. Geometry, title, description,
/// search and the footer follow the reference.
class PrismModelManager extends StatefulWidget {
  const PrismModelManager({
    super.key,
    required this.controller,
    required this.onClose,
  });

  final ChatController controller;
  final VoidCallback onClose;

  @override
  State<PrismModelManager> createState() => _PrismModelManagerState();
}

class _PrismModelManagerState extends State<PrismModelManager> {
  final TextEditingController _search = TextEditingController();
  final Set<String> _collapsed = <String>{};
  String? _error;
  String? _selecting;

  @override
  void initState() {
    super.initState();
    _search.addListener(_onSearchChanged);
  }

  @override
  void dispose() {
    _search.removeListener(_onSearchChanged);
    _search.dispose();
    super.dispose();
  }

  void _onSearchChanged() {
    if (mounted) {
      setState(() {});
    }
  }

  bool get _isSearching => _search.text.trim().isNotEmpty;

  List<ModelOption> get _filtered {
    final query = _search.text.trim().toLowerCase();
    if (query.isEmpty) {
      return widget.controller.models;
    }
    return widget.controller.models
        .where(
          (option) =>
              option.id.toLowerCase().contains(query) ||
              option.label.toLowerCase().contains(query) ||
              option.provider.toLowerCase().contains(query),
        )
        .toList(growable: false);
  }

  Future<void> _select(ModelOption option) async {
    setState(() {
      _selecting = option.id;
      _error = null;
    });
    final ok = await widget.controller.selectModel(option);
    if (!mounted) {
      return;
    }
    setState(() {
      _selecting = null;
      _error = ok
          ? null
          : tr('model.select_failed', args: {'model': option.id});
    });
  }

  bool _isCurrent(ModelOption option) {
    final current = widget.controller.modelName?.trim();
    if (current == null || current.isEmpty) {
      return false;
    }
    final provider = widget.controller.providerId?.trim();
    if (provider != null &&
        provider.isNotEmpty &&
        option.provider.isNotEmpty &&
        provider != option.provider) {
      return false;
    }
    return option.id == current ||
        current.endsWith('/${option.id}') ||
        option.id.endsWith('/$current');
  }

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: widget.controller,
      builder: (context, _) {
        return Stack(
          children: [
            Positioned.fill(
              child: GestureDetector(
                behavior: HitTestBehavior.opaque,
                onTap: widget.onClose,
                child: ColoredBox(
                  color: Colors.black.withValues(
                    alpha: PrismMetrics.commandCenterBarrierOpacity,
                  ),
                ),
              ),
            ),
            Center(
              child: Material(
                type: MaterialType.transparency,
                child: Container(
                  width: PrismMetrics.modelEditorWidth,
                  height: PrismMetrics.modelEditorHeight,
                  padding: const EdgeInsets.all(
                    PrismMetrics.modelEditorPadding,
                  ),
                  decoration: BoxDecoration(
                    color: PrismColors.surface,
                    borderRadius: BorderRadius.circular(
                      PrismMetrics.modelPopoverRadius,
                    ),
                    border: Border.all(color: PrismColors.line),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    spacing: PrismMetrics.modelEditorSpacing,
                    children: [
                      Text(
                        tr('model.manager_title'),
                        key: const Key('model_manager_title'),
                        style: prismTextStyle(
                          size: PrismMetrics.modelEditorTitleSize,
                          weight: FontWeight.w600,
                          color: PrismColors.brandInk,
                        ),
                      ),
                      Text(
                        tr('model.manager_desc'),
                        style: prismTextStyle(
                          size: PrismMetrics.modelEditorBodySize,
                          height: 1.35,
                          color: PrismColors.dim,
                        ),
                      ),
                      PrismModelSearchField(
                        controller: _search,
                        fieldKey: const Key('model_manager_search'),
                      ),
                      Expanded(child: _buildList()),
                      if (_error != null)
                        Text(
                          _error!,
                          key: const Key('model_manager_error'),
                          style: prismTextStyle(
                            size: 9,
                            height: 1.35,
                            color: PrismColors.danger,
                          ),
                        ),
                      Divider(height: 1, thickness: 1, color: PrismColors.line),
                      Row(
                        mainAxisAlignment: MainAxisAlignment.end,
                        children: [
                          TextButton(
                            key: const Key('model_manager_done'),
                            onPressed: widget.onClose,
                            style: TextButton.styleFrom(
                              backgroundColor: Theme.of(context)
                                  .colorScheme
                                  .primary,
                              foregroundColor: Theme.of(context)
                                  .colorScheme
                                  .onPrimary,
                              padding: const EdgeInsets.symmetric(
                                horizontal: 10,
                                vertical: 5,
                              ),
                              minimumSize: const Size(0, 26),
                              tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                              shape: RoundedRectangleBorder(
                                borderRadius: BorderRadius.circular(5),
                              ),
                            ),
                            child: Text(
                              tr('model.done'),
                              style: prismTextStyle(
                                size: 10,
                                weight: FontWeight.w500,
                                color: Theme.of(context).colorScheme.onPrimary,
                              ),
                            ),
                          ),
                        ],
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ],
        );
      },
    );
  }

  Widget _buildList() {
    if (widget.controller.models.isEmpty) {
      if (widget.controller.isRefreshingCatalog) {
        return const Padding(
          key: Key('model_manager_loading'),
          padding: EdgeInsets.only(top: 2),
          child: PrismSkeletonTextRows(rows: 5),
        );
      }
      return Align(
        alignment: Alignment.topLeft,
        child: Text(
          widget.controller.catalogError == null
              ? tr('model.manager_empty')
              : tr(
                  'model.manager_error',
                  args: {'error': widget.controller.catalogError},
                ),
          key: const Key('model_manager_empty'),
          style: prismTextStyle(
            size: PrismMetrics.modelEditorEmptyTextSize,
            height: 1.35,
            color: PrismColors.muted,
          ),
        ),
      );
    }
    final groups = groupModelsByProvider(_filtered);
    if (groups.isEmpty) {
      return Align(
        alignment: Alignment.topLeft,
        child: Text(
          tr('model.none_found'),
          style: prismTextStyle(
            size: PrismMetrics.modelEditorEmptyTextSize,
            color: PrismColors.muted,
          ),
        ),
      );
    }
    return SingleChildScrollView(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: PrismMetrics.modelEditorProviderSpacing,
        children: [for (final group in groups) _providerSection(group)],
      ),
    );
  }

  Widget _providerSection(ModelProviderGroup group) {
    final expanded = _isSearching || !_collapsed.contains(group.provider);
    final name = group.provider.isEmpty
        ? tr('model.provider_unspecified')
        : group.provider;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: PrismMetrics.modelEditorProviderSpacing,
      children: [
        PrismPressable(
          key: Key('model_manager_provider_${group.provider}'),
          onPressed: () {
            setState(() {
              if (!_collapsed.remove(group.provider)) {
                _collapsed.add(group.provider);
              }
            });
          },
          builder: (context, hovered, focused) => AnimatedContainer(
            duration: PrismMetrics.fastTransition,
            curve: Curves.easeOut,
            padding: const EdgeInsets.symmetric(
              horizontal: PrismMetrics.modelEditorProviderHorizontalPadding,
              vertical: PrismMetrics.modelEditorProviderVerticalPadding,
            ),
            decoration: BoxDecoration(
              color: hovered
                  ? PrismColors.ink(alpha: PrismMetrics.rowHoverFillOpacity)
                  : Colors.transparent,
              borderRadius: BorderRadius.circular(
                PrismMetrics.modelProviderRadius,
              ),
            ),
            foregroundDecoration: focused
                ? BoxDecoration(
                    borderRadius: BorderRadius.circular(
                      PrismMetrics.modelProviderRadius,
                    ),
                    border: Border.all(
                      color: Theme.of(context).colorScheme.primary
                          .withValues(alpha: PrismMetrics.focusRingOpacity),
                    ),
                  )
                : null,
            child: Row(
              spacing: PrismMetrics.modelProviderSpacing,
              children: [
                Expanded(
                  child: Text(
                    name,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: prismTextStyle(
                      size: PrismMetrics.modelProviderTextSize,
                      weight: FontWeight.w600,
                      color: PrismColors.brandInk,
                    ),
                  ),
                ),
                Icon(
                  expanded ? Icons.remove_rounded : Icons.add_rounded,
                  size: PrismMetrics.modelProviderTextSize,
                  color: PrismColors.muted,
                ),
              ],
            ),
          ),
        ),
        if (expanded)
          for (final option in group.models) _modelRow(option),
      ],
    );
  }

  Widget _modelRow(ModelOption option) {
    final current = _isCurrent(option);
    final accent = Theme.of(context).colorScheme.primary;
    final busy = _selecting == option.id;
    return PrismPressable(
      key: Key('model_manager_row_${option.id}'),
      onPressed: current || busy ? null : () => unawaited(_select(option)),
      builder: (context, hovered, focused) => AnimatedContainer(
        duration: PrismMetrics.fastTransition,
        curve: Curves.easeOut,
        padding: const EdgeInsets.symmetric(
          horizontal: PrismMetrics.modelEditorProviderHorizontalPadding,
          vertical: 4,
        ),
        decoration: BoxDecoration(
          color: hovered
              ? PrismColors.ink(alpha: PrismMetrics.rowHoverFillOpacity)
              : Colors.transparent,
          borderRadius: BorderRadius.circular(PrismMetrics.modelProviderRadius),
        ),
        foregroundDecoration: focused
            ? BoxDecoration(
                borderRadius: BorderRadius.circular(
                  PrismMetrics.modelProviderRadius,
                ),
                border: Border.all(
                  color: accent.withValues(
                    alpha: PrismMetrics.focusRingOpacity,
                  ),
                ),
              )
            : null,
        child: Row(
          spacing: PrismMetrics.modelRowSpacing,
          children: [
            Expanded(
              child: Text(
                option.id,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: prismTextStyle(
                  size: PrismMetrics.modelRowTextSize,
                  color: current
                      ? accent
                      : (busy ? PrismColors.dim : PrismColors.text),
                ),
              ),
            ),
            if (busy)
              SizedBox(
                width: 10,
                height: 10,
                child: CircularProgressIndicator(
                  strokeWidth: 1.2,
                  color: PrismColors.muted,
                ),
              )
            else if (current)
              Icon(
                Icons.check_rounded,
                size: PrismMetrics.modelRowCheckSize,
                color: accent,
              ),
          ],
        ),
      ),
    );
  }
}
