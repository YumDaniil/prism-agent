import XCTest
@testable import PrismMacOS

@MainActor
final class LanguageLocalizationTests: XCTestCase {
    func testSimplifiedChineseLocaleTranslatesAndPersists() {
        let suiteName = "PrismLanguageLocalizationTests-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let service = PrismCoreServiceClient { _ in [:] }
        let model = PrismAppModel(service: service, preferences: preferences)

        model.language = .chinese

        XCTAssertEqual(model.language.localized(russian: "Настройки", english: "Settings"), "设置")
        XCTAssertEqual(model.language.localized(russian: "Настройки…", english: "Settings…"), "设置…")
        XCTAssertEqual(
            model.language.localized(russian: "Не удалось подтвердить остановку: ошибка", english: "Could not confirm stop: Gateway busy"),
            "无法确认停止请求：Gateway busy"
        )
        XCTAssertEqual(AppLanguage.chinese.localized(russian: "Чат", english: "Chat"), "聊天")
        XCTAssertEqual(AppLanguage.chinese.localized(russian: "Вид", english: "View"), "视图")
        XCTAssertEqual(AppLanguage.chinese.localized(russian: "Увеличить текст сообщений", english: "Increase message text"), "增大消息文字")
        XCTAssertEqual(AppLanguage.chinese.localized(russian: "Уменьшить текст сообщений", english: "Decrease message text"), "缩小消息文字")
        XCTAssertEqual(AppLanguage.chinese.localized(russian: "Вывод команды", english: "Command output"), "命令输出")
        XCTAssertEqual(preferences.string(forKey: "prism.language"), AppLanguage.chinese.rawValue)
        XCTAssertEqual(PrismAppModel(service: service, preferences: preferences).language, .chinese)
    }

    func testSettingsSectionTitlesAndDescriptionsHaveChineseTranslations() {
        XCTAssertEqual(PrismSettingsSectionID.allCases.count, 15)

        for section in PrismSettingsSectionID.allCases {
            let title = section.localizedTitle(in: .chinese)
            let description = section.description(in: .chinese)

            XCTAssertFalse(title.hasPrefix("⟦ZH missing⟧"), "Missing title translation for \(section.rawValue)")
            XCTAssertFalse(description.hasPrefix("⟦ZH missing⟧"), "Missing description translation for \(section.rawValue)")
            XCTAssertFalse(title.isEmpty, "Empty title for \(section.rawValue)")
            XCTAssertFalse(description.isEmpty, "Empty description for \(section.rawValue)")
        }
    }

    func testEveryStaticEnglishLocalizationEntryHasAChineseTranslation() throws {
        let testDirectory = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
        let packageRoot = testDirectory
            .deletingLastPathComponent()
            .deletingLastPathComponent()
        let sourceDirectory = packageRoot.appendingPathComponent("Sources/PrismMacOS", isDirectory: true)
        let englishPattern = try NSRegularExpression(pattern: #"english:\s*"((?:\\.|[^"\\])*)""#)
        let inlineChinesePattern = try NSRegularExpression(
            pattern: #"english:\s*"((?:\\.|[^"\\])*)"\s*,\s*chinese:\s*"((?:\\.|[^"\\])*)""#
        )
        let files = try FileManager.default.contentsOfDirectory(
            at: sourceDirectory,
            includingPropertiesForKeys: nil
        ).filter { $0.pathExtension == "swift" }
        var englishEntries = Set<String>()
        var inlineChineseEntries = Set<String>()

        for file in files {
            let source = try String(contentsOf: file, encoding: .utf8)
            let fullRange = NSRange(source.startIndex..<source.endIndex, in: source)
            for match in englishPattern.matches(in: source, range: fullRange) {
                guard let range = Range(match.range(at: 1), in: source) else { continue }
                englishEntries.insert(String(source[range]))
            }
            for match in inlineChinesePattern.matches(in: source, range: fullRange) {
                guard let englishRange = Range(match.range(at: 1), in: source),
                      let chineseRange = Range(match.range(at: 2), in: source),
                      !source[chineseRange].isEmpty else { continue }
                inlineChineseEntries.insert(String(source[englishRange]))
            }
        }

        XCTAssertGreaterThan(englishEntries.count, 200, "The source scan should cover the complete UI copy set")
        // The provider-name placeholder supplies Chinese copy inline because its name is dynamic.
        let inlineChineseTemplates: Set<String> = [#"Paste \(providerName) key"#]
        let missing = englishEntries.filter {
            !inlineChineseTemplates.contains($0)
                && !inlineChineseEntries.contains($0)
                && AppLanguage.chinese.localized(russian: "", english: $0).hasPrefix("⟦ZH missing⟧")
        }.sorted()
        XCTAssertTrue(missing.isEmpty, "Missing Simplified Chinese translations: \(missing.joined(separator: ", "))")
    }
}
