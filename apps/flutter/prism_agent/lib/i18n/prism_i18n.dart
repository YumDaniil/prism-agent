import 'package:flutter/widgets.dart';

import 'prism_strings.dart';

/// The two interface languages the Flutter client ships. The core profile
/// setting stays `ru` (Prism Core rejects anything else); the choice is stored
/// in the client's own state file, next to the remembered mode.
enum PrismLanguage {
  russian('ru'),
  english('en');

  const PrismLanguage(this.code);

  final String code;

  static PrismLanguage fromCode(Object? raw) {
    return raw == 'en' ? PrismLanguage.english : PrismLanguage.russian;
  }
}

/// Process-wide translation state.
///
/// Widgets read [t] while they build. `PrismAgentApp` and the three long-lived
/// screens subscribe to this [ChangeNotifier], so a language switch repaints
/// the open window without a restart. Core-side model data is translated on
/// read; nothing Russian is stored in a session.
class PrismI18n extends ChangeNotifier {
  PrismI18n({PrismLanguage language = PrismLanguage.russian})
    : _language = language; // ignore: prefer_initializing_formals

  static final PrismI18n instance = PrismI18n();

  PrismLanguage _language;

  PrismLanguage get language => _language;

  bool get isEnglish => _language == PrismLanguage.english;

  /// Switch the interface language. Listeners are notified only when the value
  /// actually changes, so a repeated tap on the active segment is a no-op.
  void setLanguage(PrismLanguage language, {bool notify = true}) {
    if (_language == language) {
      return;
    }
    _language = language;
    if (notify) {
      notifyListeners();
    }
  }

  /// Translation for [key] in the active language. Missing keys return the key
  /// itself, which the string-catalog test treats as a failure.
  String t(String key, {Map<String, Object?>? args}) {
    final value = PrismStrings.lookup(key, _language);
    if (value == null) {
      return key;
    }
    if (args == null || args.isEmpty) {
      return value;
    }
    return value.replaceAllMapped(RegExp(r'\{(\w+)\}'), (match) {
      final name = match.group(1)!;
      final replacement = args[name];
      return replacement == null ? match.group(0)! : '$replacement';
    });
  }

  /// Translation for [key], or [fallback] when the catalog has no row.
  ///
  /// Used for data-driven labels such as a capability id the current Core
  /// declared but this client has no title for: the raw id is honest, while the
  /// catalog key itself would leak `settings.tools.capability.*` into the UI.
  String tOr(String key, String fallback) =>
      PrismStrings.lookup(key, _language) ?? fallback;
}

/// Exposes the translation notifier to the widget tree. Screens that use [tr]
/// also call [PrismI18nScope.watch] so an inherited dependency triggers a
/// rebuild even when the widget was created as a `const`.
class PrismI18nScope extends InheritedNotifier<PrismI18n> {
  const PrismI18nScope({
    super.key,
    required PrismI18n notifier,
    required super.child,
  }) : super(notifier: notifier);

  static PrismI18n of(BuildContext context) {
    final scope = context.dependOnInheritedWidgetOfExactType<PrismI18nScope>();
    return scope?.notifier ?? PrismI18n.instance;
  }

  /// Marks [context] as depending on the active language.
  static PrismI18n watch(BuildContext context) => of(context);
}

/// Translate [key] using the process-wide language. Usable from widgets,
/// controllers and model getters; widget rebuilds are driven by
/// [PrismI18nScope] and by the screens' listeners.
String tr(String key, {Map<String, Object?>? args}) =>
    PrismI18n.instance.t(key, args: args);

/// Translate [key], or use [fallback] when the catalog has no such row.
String trOr(String key, String fallback) =>
    PrismI18n.instance.tOr(key, fallback);
