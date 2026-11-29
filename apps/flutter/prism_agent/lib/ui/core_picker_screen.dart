import 'dart:io';

import 'package:material_ui/material_ui.dart';

import '../core/file_picker.dart';
import '../core/gateway_client.dart';
import '../i18n/prism_i18n.dart';
import 'swiftui/prism_metrics.dart';
import 'theme.dart';
import 'widgets/command_center.dart';

/// Full-window screen shown when the client could not find Prism Core on its
/// own: it says what is missing, offers the native folder picker, refuses a
/// folder without a core, and remembers the one that worked.
///
/// Shown instead of the workspace only for [GatewayConfigurationException];
/// every other connection failure keeps the in-place error banner, because a
/// core that is merely restarting needs a retry, not a path.
class PrismCorePickerScreen extends StatefulWidget {
  const PrismCorePickerScreen({
    super.key,
    required this.errorMessage,
    required this.onConnect,
    this.pathStore,
    this.picker,
  });

  /// The configuration error that sent the person here (kept for context).
  final String errorMessage;

  /// Called with a verified core folder when the person presses reconnect.
  final void Function(GatewayConfig config) onConnect;

  /// Where the choice is remembered; `null` in tests that only exercise the
  /// screen, in which case nothing is persisted.
  final PrismCorePathStore? pathStore;

  /// Injectable native picker for widget tests.
  final PrismDirectoryPicker? picker;

  @override
  State<PrismCorePickerScreen> createState() => _PrismCorePickerScreenState();
}

class _PrismCorePickerScreenState extends State<PrismCorePickerScreen> {
  late final PrismDirectoryPicker _picker;
  String? _chosenRoot;
  String? _problem;
  bool _picking = false;

  @override
  void initState() {
    super.initState();
    _picker = widget.picker ?? PrismDirectoryPicker();
  }

  Future<void> _chooseFolder() async {
    if (_picking) {
      return;
    }
    setState(() {
      _picking = true;
      _problem = null;
    });
    final result = await _picker.pickDirectory();
    if (!mounted) {
      return;
    }
    if (result.error != null) {
      setState(() {
        _picking = false;
        _problem = tr('core_picker.failed', args: {'error': result.error});
      });
      return;
    }
    final path = result.path;
    if (path == null) {
      setState(() => _picking = false);
      return;
    }
    // A folder with nothing in it is a mistake, not a choice: say so and keep
    // the previous state instead of storing a path that cannot start a core.
    if (!GatewayConfig.looksLikeCoreRoot(path)) {
      setState(() {
        _picking = false;
        _problem = tr('core_picker.not_a_core');
      });
      return;
    }
    final python = GatewayConfig.venvPython(
      path,
      isWindows: Platform.isWindows,
    );
    if (python == null) {
      setState(() {
        _picking = false;
        _problem = tr('core_picker.not_a_core');
      });
      return;
    }
    widget.pathStore?.write(root: path, python: python, leaf: false);
    setState(() {
      _picking = false;
      _chosenRoot = path;
      _problem = null;
    });
  }

  void _reconnect() {
    final root = _chosenRoot;
    if (root == null) {
      return;
    }
    final python = GatewayConfig.venvPython(
      root,
      isWindows: Platform.isWindows,
    );
    if (python == null) {
      setState(() => _problem = tr('core_picker.not_a_core'));
      return;
    }
    widget.onConnect(
      GatewayConfig(projectRoot: root, pythonExecutable: python),
    );
  }

  @override
  Widget build(BuildContext context) {
    final chosen = _chosenRoot;
    return ColoredBox(
      key: const Key('core_picker_screen'),
      color: PrismColors.background,
      child: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 560),
          child: Padding(
            padding: const EdgeInsets.all(PrismMetrics.emptyTitlePadding),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              spacing: 14,
              children: <Widget>[
                Text(
                  tr('core_picker.title'),
                  key: const Key('core_picker_title'),
                  style: prismTextStyle(
                    size: 16,
                    weight: FontWeight.w600,
                    color: PrismColors.text,
                  ),
                ),
                SelectableText(
                  tr('core_picker.explainer'),
                  style: prismTextStyle(
                    size: 11,
                    height: 1.4,
                    color: PrismColors.muted,
                  ),
                ),
                Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 10,
                    vertical: 8,
                  ),
                  decoration: BoxDecoration(
                    color: PrismColors.surface,
                    borderRadius: BorderRadius.circular(6),
                    border: Border.all(color: PrismColors.line),
                  ),
                  child: SelectableText(
                    tr('core_picker.hint'),
                    key: const Key('core_picker_hint'),
                    style: prismTextStyle(
                      size: 10,
                      height: 1.45,
                      color: PrismColors.muted,
                    ),
                  ),
                ),
                if (chosen != null)
                  SelectableText(
                    tr('core_picker.chosen', args: {'path': chosen}),
                    key: const Key('core_picker_chosen'),
                    style: prismTextStyle(
                      size: 10.5,
                      height: 1.4,
                      color: PrismColors.text,
                    ),
                  ),
                if (_problem != null)
                  SelectableText(
                    _problem!,
                    key: const Key('core_picker_error'),
                    style: prismTextStyle(
                      size: 10.5,
                      height: 1.4,
                      color: PrismColors.danger,
                    ),
                  ),
                Row(
                  spacing: 8,
                  children: <Widget>[
                    PrismControlButton(
                      key: const Key('core_picker_choose'),
                      label: tr('core_picker.choose'),
                      prominent: chosen == null,
                      onPressed: _picking ? null : _chooseFolder,
                    ),
                    if (chosen != null)
                      PrismControlButton(
                        key: const Key('core_picker_retry'),
                        label: tr('core_picker.retry'),
                        prominent: true,
                        onPressed: _reconnect,
                      ),
                  ],
                ),
                Text(
                  widget.errorMessage,
                  key: const Key('core_picker_detail'),
                  style: prismTextStyle(
                    size: 9,
                    height: 1.4,
                    color: PrismColors.dim,
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
