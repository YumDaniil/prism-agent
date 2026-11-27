import XCTest
@testable import PrismMacOS

final class PrismOnboardingCopyTests: XCTestCase {
    private let missingMarker = "⟦ZH missing⟧"

    // MARK: - Language detection

    func testSystemLocaleSelectsLanguageByLanguageCodeOnly() {
        let cases: [([String], AppLanguage)] = [
            (["ru-RU"], .russian),
            (["ru"], .russian),
            (["RU-ru"], .russian),
            (["zh-Hans-CN"], .chinese),
            (["zh-Hant-TW"], .chinese),
            (["zh_CN"], .chinese),
            (["zh"], .chinese),
            (["en-US"], .english),
            (["en-GB"], .english),
            (["de-DE"], .english),
            (["uk-UA"], .english),
            (["ar"], .english),
            ([], .english),
            (["", "zh-Hans"], .chinese),
            (["   "], .english)
        ]

        for (identifiers, expected) in cases {
            XCTAssertEqual(
                PrismLanguageResolver.language(forPreferredLanguages: identifiers),
                expected,
                "Wrong language for \(identifiers)"
            )
        }
    }

    func testFirstPreferredLanguageWins() {
        XCTAssertEqual(
            PrismLanguageResolver.language(forPreferredLanguages: ["de-DE", "zh-Hans-CN", "ru-RU"]),
            .english
        )
        XCTAssertEqual(
            PrismLanguageResolver.language(forPreferredLanguages: ["zh-Hans-CN", "en-US"]),
            .chinese
        )
    }

    func testInitialLanguageUsesSystemDefaultAndPersistsIt() {
        let suiteName = "PrismOnboardingCopyTests-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }

        XCTAssertEqual(
            PrismLanguageResolver.initialLanguage(preferences: preferences, preferredLanguages: ["zh-Hans-CN"]),
            .chinese
        )
        XCTAssertEqual(preferences.string(forKey: PrismLanguageResolver.preferenceKey), AppLanguage.chinese.rawValue)

        // A saved choice outranks the system locale on every later launch.
        XCTAssertEqual(
            PrismLanguageResolver.initialLanguage(preferences: preferences, preferredLanguages: ["ru-RU"]),
            .chinese
        )
    }

    func testInitialLanguageFallsBackToEnglishForUnknownLocales() {
        let suiteName = "PrismOnboardingCopyTests-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }

        XCTAssertEqual(
            PrismLanguageResolver.initialLanguage(preferences: preferences, preferredLanguages: ["fr-FR"]),
            .english
        )
        XCTAssertEqual(preferences.string(forKey: PrismLanguageResolver.preferenceKey), AppLanguage.english.rawValue)
    }

    // MARK: - Six steps

    func testSixStepsWithCopyInEveryLanguage() {
        XCTAssertEqual(PrismOnboardingStep.allCases.count, 6)

        for language in AppLanguage.allCases {
            var titles = Set<String>()
            var messages = Set<String>()

            for (index, step) in PrismOnboardingStep.allCases.enumerated() {
                let copy = PrismOnboardingCopy(language: language, step: step)
                XCTAssertEqual(step.index, index)
                XCTAssertFalse(copy.eyebrow.isEmpty, "Empty eyebrow for \(step) in \(language)")
                XCTAssertFalse(copy.title.isEmpty, "Empty title for \(step) in \(language)")
                XCTAssertFalse(copy.message.isEmpty, "Empty message for \(step) in \(language)")
                XCTAssertGreaterThan(copy.message.count, 20, "Message too short for \(step) in \(language)")
                titles.insert(copy.title)
                messages.insert(copy.message)

                for label in [copy.back, copy.next, copy.skip, copy.done] {
                    XCTAssertFalse(label.isEmpty, "Empty button label for \(step) in \(language)")
                }
            }

            XCTAssertEqual(titles.count, 6, "Step titles must differ in \(language)")
            XCTAssertEqual(messages.count, 6, "Step messages must differ in \(language)")
        }
    }

    func testNavigationLabelsAndProgressInEveryLanguage() {
        XCTAssertEqual(PrismOnboardingNavigationCopy(language: .russian).back, "Назад")
        XCTAssertEqual(PrismOnboardingNavigationCopy(language: .english).next, "Next")
        XCTAssertEqual(PrismOnboardingNavigationCopy(language: .chinese).skip, "跳过")
        XCTAssertEqual(PrismOnboardingNavigationCopy(language: .chinese).done, "完成")

        XCTAssertEqual(PrismOnboardingNavigationCopy(language: .russian).progressLabel(step: 3, total: 6), "Шаг 3 из 6")
        XCTAssertEqual(PrismOnboardingNavigationCopy(language: .english).progressLabel(step: 3, total: 6), "Step 3 of 6")
        XCTAssertEqual(PrismOnboardingNavigationCopy(language: .chinese).progressLabel(step: 3, total: 6), "第 3 步，共 6 步")

        for language in AppLanguage.allCases {
            let navigation = PrismOnboardingNavigationCopy(language: language)
            for label in [navigation.back, navigation.next, navigation.skip, navigation.done] {
                XCTAssertFalse(label.isEmpty)
                XCTAssertFalse(label.hasPrefix(missingMarker), "Missing button translation in \(language)")
            }
        }
    }

    func testLanguageCaptionsCoverAllThreeLanguages() {
        XCTAssertEqual(PrismOnboardingLanguageOption.all.count, 3)
        XCTAssertEqual(PrismOnboardingLanguageOption.all.map(\.nativeName), ["Русский", "English", "简体中文"])

        for interfaceLanguage in AppLanguage.allCases {
            for option in PrismOnboardingLanguageOption.all {
                let caption = option.caption(in: interfaceLanguage)
                XCTAssertFalse(caption.isEmpty, "Empty caption for \(option.id) in \(interfaceLanguage)")
                XCTAssertFalse(caption.hasPrefix(missingMarker), "Missing caption for \(option.id) in \(interfaceLanguage)")
            }
        }

        XCTAssertEqual(
            PrismOnboardingLanguageOption(language: .chinese).caption(in: .russian),
            "Китайский (упрощённый)"
        )
        XCTAssertEqual(PrismOnboardingLanguageOption(language: .russian).caption(in: .chinese), "俄语")
    }

    func testFolderAccessCopyExistsInEveryLanguage() {
        for language in AppLanguage.allCases {
            let copy = PrismOnboardingFolderAccessCopy(language: language)
            let strings = [copy.title, copy.message, copy.systemPromptNote, copy.footnote] + copy.facts

            XCTAssertEqual(copy.facts.count, 3)
            for string in strings {
                XCTAssertFalse(string.isEmpty, "Empty folder access copy in \(language)")
                XCTAssertFalse(string.hasPrefix(missingMarker), "Missing folder access translation in \(language)")
            }
            XCTAssertTrue(copy.message.contains("macOS"), "The folder access text should name the system prompt")
        }
    }

    // MARK: - Translation coverage for the onboarding sources

    func testEveryEnglishOnboardingStringHasChineseTranslation() throws {
        let testDirectory = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
        let packageRoot = testDirectory
            .deletingLastPathComponent()
            .deletingLastPathComponent()
        let sourceDirectory = packageRoot.appendingPathComponent("Sources/PrismMacOS", isDirectory: true)
        let sources = [
            "PrismOnboarding.swift",
            "PrismOnboardingCopyCatalog.swift",
            "PrismLanguageResolver.swift"
        ].map { sourceDirectory.appendingPathComponent($0) }

        let pattern = try NSRegularExpression(pattern: #"english:\s*"((?:\\.|[^"\\])*)""#)
        var keys = Set<String>()

        for source in sources {
            let text = try String(contentsOf: source, encoding: .utf8)
            let fullRange = NSRange(text.startIndex..<text.endIndex, in: text)
            for match in pattern.matches(in: text, range: fullRange) {
                guard let range = Range(match.range(at: 1), in: text) else { continue }
                keys.insert(String(text[range]))
            }
        }

        XCTAssertGreaterThanOrEqual(keys.count, 25, "The scan should see the whole onboarding copy set")

        let missing = keys.filter {
            AppLanguage.chinese.localized(russian: "", english: $0).hasPrefix(missingMarker)
        }.sorted()
        XCTAssertTrue(missing.isEmpty, "Missing Simplified Chinese translations: \(missing.joined(separator: " | "))")
    }
}
