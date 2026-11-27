import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../../core/model_catalog.dart';
import '../swiftui/prism_colors.dart';
import '../swiftui/prism_metrics.dart';
import '../swiftui/prism_text.dart';
import 'prism_controls.dart';
import 'prism_keyboard.dart';
import 'prism_popover.dart';
import 'prism_skeleton.dart';
import '../../i18n/prism_i18n.dart';

/// The composer's model chip and its 340 × 420 popover.
///
/// Geometry and copy mirror `ModelPickerMenu` in `Views.swift:2153–2326`:
/// 30 pt chip, 6 pt radius, 5.5 % white fill, 14 % stroke, 10 pt medium text,
/// a 340 × 420 surface panel with a provider tree, search and a footer.
/// The list is exactly `models` from the core; nothing here invents a model.
class PrismModelPickerChip extends StatelessWidget {
  const PrismModelPickerChip({
    super.key,
    required this.label,
    required this.models,
    required this.currentModel,
    required this.currentProvider,
    this.providerLabel,
    required this.enabled,
    required this.onSelected,
    this.reasoningLevel,
    this.modelCount,
    this.catalogError,
    this.isRefreshing = false,
    this.onRefresh,
    this.onManageModels,
  });

  final String label;
  final List<ModelOption> models;
  final String? currentModel;
  final String? currentProvider;

  /// Human-readable provider name when the core supplies one.
  final String? providerLabel;
  final String? reasoningLevel;
  final int? modelCount;
  final String? catalogError;
  final bool enabled;
  final bool isRefreshing;
  final Future<bool> Function(ModelOption option) onSelected;
  final Future<bool> Function()? onRefresh;
  final VoidCallback? onManageModels;

  @override
  Widget build(BuildContext context) {
    return PrismPopoverAnchor(
      popoverWidth: PrismMetrics.modelPopoverWidth,
      popoverHeight: PrismMetrics.modelPopoverHeight,
      triggerBuilder: (context, isOpen, toggle) {
        return Semantics(
          button: true,
          enabled: enabled,
          label: tr('model.select'),
          value: label,
          child: PrismPressable(
            key: const Key('composer_model_chip'),
            onPressed: enabled ? toggle : null,
            builder: (context, hovered, focused) {
              return AnimatedContainer(
                duration: PrismMetrics.fastTransition,
                height: PrismMetrics.modelChipHeight,
                padding: const EdgeInsets.symmetric(
                  horizontal: PrismMetrics.modelChipHorizontalPadding,
                ),
                decoration: BoxDecoration(
                  color: PrismColors.ink(
                    alpha:
                        PrismMetrics.modelChipFillOpacity +
                        (hovered && enabled ? 0.02 : 0),
                  ),
                  borderRadius: BorderRadius.circular(
                    PrismMetrics.modelChipRadius,
                  ),
                  border: Border.all(
                    color: focused
                        ? Theme.of(context).colorScheme.primary
                              .withValues(alpha: PrismMetrics.focusRingOpacity)
                        : PrismColors.ink(
                            alpha: PrismMetrics.modelChipStrokeOpacity,
                          ),
                    width: focused ? 1.2 : 1,
                  ),
                ),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Icon(
                      Icons.memory_rounded,
                      size: PrismMetrics.modelChipIconSize,
                      color: PrismColors.brandInk,
                    ),
                    const SizedBox(width: PrismMetrics.modelChipSpacing),
                    Flexible(
                      child: Text(
                        label,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: prismTextStyle(
                          size: PrismMetrics.modelChipTextSize,
                          weight: FontWeight.w500,
                          color: PrismColors.brandInk,
                        ),
                      ),
                    ),
                    const SizedBox(width: PrismMetrics.modelChipSpacing),
                    Icon(
                      Icons.keyboard_arrow_down_rounded,
                      size: PrismMetrics.modelChipChevronSize,
                      color: PrismColors.muted,
                    ),
                  ],
                ),
              );
            },
          ),
        );
      },
      popoverBuilder: (context, close) => PrismModelPickerPanel(
        models: models,
        currentModel: currentModel,
        currentProvider: currentProvider,
        reasoningLevel: reasoningLevel,
        modelCount: modelCount,
        catalogError: catalogError,
        isRefreshing: isRefreshing,
        onSelected: (option) {
          unawaited(onSelected(option));
          close();
        },
        onRefresh: onRefresh == null
            ? null
            : () {
                unawaited(onRefresh!());
              },
        onManageModels: onManageModels == null
            ? null
            : () {
                close();
                onManageModels!();
              },
      ),
    );
  }
}

/// Search row shared by the picker and the model management panel.
/// `ModelProviderSearchField` — Views.swift:2116–2151.
class PrismModelSearchField extends StatefulWidget {
  const PrismModelSearchField({
    super.key,
    required this.controller,
    this.fieldKey,
    this.enabled = true,
  });

  final TextEditingController controller;
  final Key? fieldKey;
  final bool enabled;

  @override
  State<PrismModelSearchField> createState() => _PrismModelSearchFieldState();
}

class _PrismModelSearchFieldState extends State<PrismModelSearchField> {
  final FocusNode _focus = FocusNode();

  @override
  void dispose() {
    _focus.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    return SizedBox(
      height: PrismMetrics.modelSearchHeight,
      child: ListenableBuilder(
        listenable: _focus,
        builder: (context, _) => AnimatedContainer(
          duration: PrismMetrics.fastTransition,
          curve: Curves.easeOut,
          padding: const EdgeInsets.symmetric(
            horizontal: PrismMetrics.modelSearchHorizontalPadding,
            vertical: PrismMetrics.modelSearchVerticalPadding,
          ),
          decoration: BoxDecoration(
            color: PrismColors.background,
            borderRadius: BorderRadius.circular(PrismMetrics.modelSearchRadius),
            border: Border.all(
              color: _focus.hasFocus
                  ? accent.withValues(alpha: PrismMetrics.focusRingOpacity)
                  : PrismColors.line,
            ),
          ),
          child: Row(
            children: [
              Icon(
                Icons.search_rounded,
                size: PrismMetrics.modelSearchIconSize,
                color: PrismColors.dim,
              ),
              const SizedBox(width: PrismMetrics.modelSearchSpacing),
              Expanded(
                child: TextField(
                  key: widget.fieldKey,
                  controller: widget.controller,
                  focusNode: _focus,
                  enabled: widget.enabled,
                  cursorColor: accent,
                  style: prismTextStyle(
                    size: PrismMetrics.modelSearchTextSize,
                    color: PrismColors.text,
                  ),
                  decoration: InputDecoration(
                    isDense: true,
                    filled: false,
                    border: InputBorder.none,
                    enabledBorder: InputBorder.none,
                    focusedBorder: InputBorder.none,
                    contentPadding: EdgeInsets.zero,
                    hintText: tr('model.search_hint'),
                    hintStyle: prismTextStyle(
                      size: PrismMetrics.modelSearchTextSize,
                      color: PrismColors.dim,
                    ),
                  ),
                ),
              ),
              if (widget.controller.text.isNotEmpty)
                Semantics(
                  button: true,
                  label: tr('model.clear_search'),
                  child: PrismPressable(
                    onPressed: () {
                      widget.controller.clear();
                    },
                    builder: (context, hovered, focused) => Container(
                      padding: const EdgeInsets.all(1),
                      decoration: BoxDecoration(
                        shape: BoxShape.circle,
                        border: focused
                            ? Border.all(
                                color: accent.withValues(alpha: 0.9),
                                width: 1.2,
                              )
                            : null,
                      ),
                      child: Icon(
                        Icons.cancel_rounded,
                        size: PrismMetrics.modelSearchTextSize,
                        color: hovered ? PrismColors.text : PrismColors.dim,
                      ),
                    ),
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }
}

/// Panel body: search, provider tree, empty states, refresh and management.
class PrismModelPickerPanel extends StatefulWidget {
  const PrismModelPickerPanel({
    super.key,
    required this.models,
    required this.currentModel,
    required this.currentProvider,
    this.providerLabel,
    required this.onSelected,
    this.reasoningLevel,
    this.modelCount,
    this.catalogError,
    this.isRefreshing = false,
    this.onRefresh,
    this.onManageModels,
  });

  final List<ModelOption> models;
  final String? currentModel;
  final String? currentProvider;

  /// Human-readable provider name when the core supplies one.
  final String? providerLabel;
  final String? reasoningLevel;
  final int? modelCount;
  final String? catalogError;
  final bool isRefreshing;
  final ValueChanged<ModelOption> onSelected;
  final VoidCallback? onRefresh;
  final VoidCallback? onManageModels;

  @override
  State<PrismModelPickerPanel> createState() => _PrismModelPickerPanelState();
}

class _PrismModelPickerPanelState extends State<PrismModelPickerPanel> {
  final TextEditingController _search = TextEditingController();
  final PrismKeyboardListController _list = PrismKeyboardListController(
    debugLabel: 'model-list',
  );
  final Set<String> _expanded = <String>{};

  @override
  void initState() {
    super.initState();
    _search.addListener(_onSearchChanged);
  }

  @override
  void dispose() {
    _search.removeListener(_onSearchChanged);
    _search.dispose();
    _list.dispose();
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
      return widget.models;
    }
    return widget.models
        .where(
          (option) =>
              option.id.toLowerCase().contains(query) ||
              option.label.toLowerCase().contains(query) ||
              option.provider.toLowerCase().contains(query),
        )
        .toList(growable: false);
  }

  bool _isCurrent(ModelOption option) {
    final current = widget.currentModel?.trim();
    if (current == null || current.isEmpty) {
      return false;
    }
    final provider = widget.currentProvider?.trim();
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

  String? get _shortLevel {
    final level = widget.reasoningLevel?.trim();
    if (level == null || level.isEmpty) {
      return null;
    }
    return level == 'medium' ? 'med' : level;
  }

  String get _emptyText {
    final error = widget.catalogError;
    if (error != null && error.isNotEmpty) {
      return tr('model.load_failed', args: {'error': error});
    }
    if (widget.modelCount == 0) {
      return tr('model.catalog_empty');
    }
    return tr('model.not_reported');
  }

  /// The rows actually on screen, in paint order. Collapsed providers hide
  /// their models, so arrow navigation must skip them too.
  List<ModelOption> get _visibleOptions {
    final groups = groupModelsByProvider(_filtered);
    return <ModelOption>[
      for (final group in groups)
        if (_isSearching || _expanded.contains(group.provider)) ...group.models,
    ];
  }

  @override
  Widget build(BuildContext context) {
    final groups = groupModelsByProvider(_filtered);
    final visible = _visibleOptions;
    _list.sync(visible.length);
    return Container(
      key: const Key('model_picker_panel'),
      padding: const EdgeInsets.all(PrismMetrics.modelPopoverPadding),
      decoration: BoxDecoration(
        color: PrismColors.surface,
        borderRadius: BorderRadius.circular(PrismMetrics.modelPopoverRadius),
        border: Border.all(color: PrismColors.line),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: PrismMetrics.modelPopoverSpacing,
        children: [
          PrismModelSearchField(
            controller: _search,
            fieldKey: const Key('model_picker_search'),
            enabled: !widget.isRefreshing,
          ),
          Expanded(
            child: widget.models.isEmpty
                ? widget.isRefreshing
                      ? const Padding(
                          key: Key('model_picker_loading'),
                          padding: EdgeInsets.only(top: 2),
                          child: PrismSkeletonTextRows(rows: 4),
                        )
                      : Align(
                          alignment: Alignment.topLeft,
                          child: Text(
                            _emptyText,
                            style: prismTextStyle(
                              size: PrismMetrics.modelPopoverFooterTextSize,
                              height: 1.35,
                              color: PrismColors.muted,
                            ),
                          ),
                        )
                : groups.isEmpty
                ? Align(
                    alignment: Alignment.topLeft,
                    child: Text(
                      tr('model.none_found'),
                      style: prismTextStyle(
                        size: PrismMetrics.modelPopoverFooterTextSize,
                        color: PrismColors.muted,
                      ),
                    ),
                  )
                : SingleChildScrollView(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      spacing: PrismMetrics.modelListSpacing,
                      children: [
                        for (final group in groups)
                          _providerSection(context, group),
                      ],
                    ),
                  ),
          ),
          Divider(height: 1, thickness: 1, color: PrismColors.line),
          _PopoverAction(
            icon: Icons.refresh_rounded,
            label: widget.isRefreshing
                ? tr('common.refreshing')
                : tr('model.refresh_list'),
            onTap: widget.isRefreshing ? null : widget.onRefresh,
            actionKey: const Key('model_picker_refresh'),
          ),
          _PopoverAction(
            icon: Icons.tune_rounded,
            label: tr('model.manage'),
            onTap: widget.onManageModels,
            actionKey: const Key('model_picker_manage'),
          ),
        ],
      ),
    );
  }

  Widget _providerSection(BuildContext context, ModelProviderGroup group) {
    final provider = group.provider;
    final expanded = _isSearching || _expanded.contains(provider);
    final name = provider.isEmpty ? tr('model.provider_unspecified') : provider;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: PrismMetrics.modelProviderListSpacing,
      children: [
        PrismPressable(
          key: Key('model_picker_provider_$provider'),
          onPressed: () {
            setState(() {
              if (!_expanded.remove(provider)) {
                _expanded.add(provider);
              }
            });
          },
          builder: (context, hovered, focused) => AnimatedContainer(
            duration: PrismMetrics.fastTransition,
            curve: Curves.easeOut,
            padding: const EdgeInsets.symmetric(
              horizontal: PrismMetrics.modelProviderHorizontalPadding,
              vertical: PrismMetrics.modelProviderVerticalPadding,
            ),
            decoration: BoxDecoration(
              color: hovered
                  ? Color.alphaBlend(
                      PrismColors.ink(alpha: PrismMetrics.rowHoverFillOpacity),
                      PrismColors.background,
                    )
                  : PrismColors.background,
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
                  expanded
                      ? Icons.keyboard_arrow_down_rounded
                      : Icons.chevron_right_rounded,
                  size: PrismMetrics.modelProviderChevronSize,
                  color: PrismColors.muted,
                ),
              ],
            ),
          ),
        ),
        if (expanded)
          for (final option in group.models)
            _ModelRow(
              option: option,
              isSelected: _isCurrent(option),
              level: _isCurrent(option) ? _shortLevel : null,
              focusNode: _list.nodeAt(_visibleOptions.indexOf(option)),
              onKeyEvent: (node, event) =>
                  _list.handleKeyEvent(_visibleOptions.indexOf(option), event),
              onTap: () => widget.onSelected(option),
            ),
      ],
    );
  }
}

class _ModelRow extends StatelessWidget {
  const _ModelRow({
    required this.option,
    required this.isSelected,
    required this.level,
    required this.onTap,
    this.focusNode,
    this.onKeyEvent,
  });

  final ModelOption option;
  final bool isSelected;
  final String? level;
  final VoidCallback onTap;
  final FocusNode? focusNode;
  final KeyEventResult Function(FocusNode, KeyEvent)? onKeyEvent;

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    return Tooltip(
      message: option.provider.isEmpty
          ? option.id
          : '${option.provider}/${option.id}',
      waitDuration: const Duration(milliseconds: 500),
      child: Focus(
        onKeyEvent: onKeyEvent,
        child: Semantics(
          button: true,
          selected: isSelected,
          label: option.label,
          child: PrismPressable(
            key: Key('model_picker_row_${option.id}'),
            focusNode: focusNode,
            onPressed: onTap,
            builder: (context, hovered, focused) => AnimatedContainer(
              duration: PrismMetrics.fastTransition,
              curve: Curves.easeOut,
              padding: const EdgeInsets.symmetric(
                horizontal: PrismMetrics.modelRowHorizontalPadding,
                vertical: PrismMetrics.modelRowVerticalPadding,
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
                        color: isSelected ? accent : PrismColors.muted,
                      ),
                    ),
                  ),
                  if (level != null)
                    Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: PrismMetrics.modelRowBadgeHorizontalPadding,
                        vertical: PrismMetrics.modelRowBadgeVerticalPadding,
                      ),
                      decoration: BoxDecoration(
                        color: PrismColors.ink(
                          alpha: PrismMetrics.modelRowBadgeFillOpacity,
                        ),
                        borderRadius: BorderRadius.circular(
                          PrismMetrics.modelRowBadgeRadius,
                        ),
                      ),
                      child: Text(
                        level!,
                        style: prismTextStyle(
                          size: PrismMetrics.modelRowBadgeTextSize,
                          weight: FontWeight.w500,
                          color: PrismColors.dim,
                        ),
                      ),
                    ),
                  if (isSelected)
                    Icon(
                      Icons.check_rounded,
                      size: PrismMetrics.modelRowCheckSize,
                      color: accent,
                    ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _PopoverAction extends StatelessWidget {
  const _PopoverAction({
    required this.icon,
    required this.label,
    required this.onTap,
    this.actionKey,
  });

  final IconData icon;
  final String label;
  final VoidCallback? onTap;
  final Key? actionKey;

  @override
  Widget build(BuildContext context) {
    final enabled = onTap != null;
    return Semantics(
      button: true,
      enabled: enabled,
      child: PrismPressable(
        key: actionKey,
        onPressed: onTap,
        builder: (context, hovered, focused) => Container(
          padding: const EdgeInsets.symmetric(vertical: 3),
          foregroundDecoration: focused
              ? BoxDecoration(
                  borderRadius: BorderRadius.circular(4),
                  border: Border.all(
                    color: Theme.of(context).colorScheme.primary
                        .withValues(alpha: PrismMetrics.focusRingOpacity),
                  ),
                )
              : null,
          child: Row(
            spacing: PrismMetrics.modelPopoverFooterSpacing,
            children: [
              Icon(
                icon,
                size: PrismMetrics.modelPopoverFooterTextSize,
                color: enabled
                    ? (hovered ? PrismColors.text : PrismColors.muted)
                    : PrismColors.dim,
              ),
              Expanded(
                child: Text(
                  label,
                  style: prismTextStyle(
                    size: PrismMetrics.modelPopoverFooterTextSize,
                    weight: FontWeight.w500,
                    color: enabled ? PrismColors.text : PrismColors.dim,
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
