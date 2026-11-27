import Foundation

/// Picks the first-run interface language from the macOS locale.
///
/// The rule is locale-only: it reads the preferred UI language identifiers that
/// macOS already reports and never asks for region or geolocation data.
/// Russian → Russian, Chinese → Chinese, everything else → English.
public enum PrismLanguageResolver {
    /// Preferences key shared with `PrismAppModel.language`.
    public static let preferenceKey = "prism.language"

    /// Maps macOS preferred-language identifiers (e.g. `ru-RU`, `zh-Hans-CN`, `en-US`)
    /// to a UI language. The first non-empty identifier wins.
    public static func language(forPreferredLanguages identifiers: [String]) -> AppLanguage {
        guard let first = identifiers.first(where: {
            !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        }) else {
            return .english
        }

        let normalized = first
            .trimmingCharacters(in: .whitespacesAndNewlines)
            .replacingOccurrences(of: "_", with: "-")
            .lowercased()

        let primary = normalized.split(separator: "-", maxSplits: 2).first.map(String.init) ?? normalized

        switch primary {
        case "ru":
            return .russian
        case "zh":
            return .chinese
        default:
            return .english
        }
    }

    /// What the current system locale selects.
    public static func systemDefault(
        preferredLanguages: [String] = Locale.preferredLanguages
    ) -> AppLanguage {
        language(forPreferredLanguages: preferredLanguages)
    }

    /// Language for launch: the saved choice when there is one, otherwise the
    /// system default, which is then saved so the language no longer shifts.
    @discardableResult
    public static func initialLanguage(
        preferences: UserDefaults,
        preferredLanguages: [String] = Locale.preferredLanguages
    ) -> AppLanguage {
        if let stored = preferences.string(forKey: preferenceKey),
           let language = AppLanguage(rawValue: stored) {
            return language
        }

        let resolved = systemDefault(preferredLanguages: preferredLanguages)
        preferences.set(resolved.rawValue, forKey: preferenceKey)
        return resolved
    }
}
