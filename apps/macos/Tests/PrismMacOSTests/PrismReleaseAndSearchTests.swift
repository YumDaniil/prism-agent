import XCTest
@testable import PrismMacOS

final class PrismReleaseAndSearchTests: XCTestCase {
    func testExportAllChatsIncludesEverySessionWithModeDateAndAttachments() {
        let first = Session(
            title: "План релиза",
            mode: .universal,
            messages: [
                PrismTranscriptMessage(
                    role: "user",
                    text: "Проверь сборку",
                    timestamp: 1_700_000_000,
                    attachmentNames: ["макет.png"]
                ),
                PrismTranscriptMessage(role: "assistant", text: "Готово")
            ]
        )
        let second = Session(title: "Исследование рынка", mode: .research)
        let exportedAt = Date(timeIntervalSince1970: 1_700_100_000)

        let markdown = PrismChatExporter.allChatsMarkdown(
            sessions: [first, second],
            exportedAt: exportedAt
        )

        XCTAssertTrue(markdown.contains("# Prism — все чаты"))
        XCTAssertTrue(markdown.contains("Чатов: 2"))
        XCTAssertTrue(markdown.contains("## 1. План релиза"))
        XCTAssertTrue(markdown.contains("## 2. Исследование рынка"))
        XCTAssertTrue(markdown.contains("Режим: universal"))
        XCTAssertTrue(markdown.contains("Режим: research"))
        XCTAssertTrue(markdown.contains("### Вы"))
        XCTAssertTrue(markdown.contains("### Prism"))
        XCTAssertTrue(markdown.contains("Проверь сборку"))
        XCTAssertTrue(markdown.contains("Вложения: макет.png"))
        XCTAssertTrue(markdown.contains("Дата: "))
        XCTAssertTrue(markdown.contains("Экспортировано: "))
    }

    func testExportAllChatsFileNameIsSafeAndDated() {
        let name = PrismChatExporter.suggestedAllChatsFileName(
            exportedAt: Date(timeIntervalSince1970: 1_700_100_000)
        )

        XCTAssertTrue(name.hasSuffix(".md"))
        XCTAssertFalse(name.contains("/"))
        XCTAssertFalse(name.contains(":"))
    }

    func testSessionSearchFindsMessageTextAndKeepsTitleMatches() {
        let target = Session(
            title: "Без совпадений в заголовке",
            mode: .universal,
            messages: [PrismTranscriptMessage(role: "user", text: "Обсудим квантовый релиз")]
        )
        let other = Session(
            title: "Другой чат",
            mode: .automation,
            messages: [PrismTranscriptMessage(role: "assistant", text: "Ничего общего")]
        )
        let sessions = [target, other]

        XCTAssertEqual(PrismSessionSearch.filter(sessions, query: "квантовый").map(\.id), [target.id])
        XCTAssertEqual(PrismSessionSearch.filter(sessions, query: "Без совпадений").map(\.id), [target.id])
        XCTAssertEqual(PrismSessionSearch.filter(sessions, query: "automation").map(\.id), [other.id])
        XCTAssertEqual(PrismSessionSearch.filter(sessions, query: "   ").count, 2)
        XCTAssertTrue(PrismSessionSearch.filter(sessions, query: "нет такой фразы").isEmpty)
    }

    func testVersionCheckReportsNoUpdatesWithoutNetwork() {
        let info = PrismVersionInfo(version: "0.1.3.5", build: "166")

        XCTAssertEqual(info.displayText, "0.1.3.5 (166)")
        XCTAssertEqual(info.releaseNotesFileName, "README-RU-0.1.3.5.md")
        XCTAssertEqual(info.simulatedNextVersion.displayText, "0.1.3.6 (167)")

        let outcome = PrismUpdateChecker.check(current: info)
        XCTAssertEqual(outcome, .noUpdates)
        XCTAssertEqual(PrismUpdateChecker.message(for: outcome, language: .russian), "Обновлений нет")
        XCTAssertFalse(
            PrismUpdateChecker.message(for: outcome, language: .chinese).hasPrefix("⟦ZH missing⟧")
        )
    }

    func testVersionInfoReadsBundleDictionaryWithFallback() {
        let info = PrismVersionInfo(infoDictionary: [
            "CFBundleShortVersionString": "0.1.3.5",
            "CFBundleVersion": "166"
        ])
        XCTAssertEqual(info.version, "0.1.3.5")
        XCTAssertEqual(info.build, "166")

        let fallback = PrismVersionInfo(infoDictionary: nil)
        XCTAssertEqual(fallback.version, "0.0.0")
        XCTAssertNil(fallback.build)
        XCTAssertEqual(fallback.displayText, "0.0.0")
    }

    func testReleaseNotesReturnNilWhenTheVersionFileIsMissing() {
        XCTAssertNil(
            PrismReleaseNotes.text(
                version: "0.1.3.5",
                buildDirectory: URL(fileURLWithPath: "/nonexistent-prism-release-notes", isDirectory: true)
            )
        )
    }

    func testDiagnosticsReportListsEveryCheck() {
        let report = PrismDiagnosticsCheckReport(
            createdAt: Date(timeIntervalSince1970: 1_700_000_000),
            results: [
                PrismDiagnosticsCheckResult(id: .core, state: .passed, detail: "Core отвечает."),
                PrismDiagnosticsCheckResult(id: .dataFolder, state: .failed, detail: "Нет доступа."),
                PrismDiagnosticsCheckResult(id: .providerKey, state: .skipped, detail: "Не выбран.")
            ]
        )

        let text = PrismDiagnosticsReportRenderer.text(report, language: .russian)

        XCTAssertTrue(text.contains("Prism Core: В порядке"))
        XCTAssertTrue(text.contains("Папка данных: Ошибка"))
        XCTAssertTrue(text.contains("Ключ активного провайдера: Пропущено"))
        XCTAssertTrue(text.contains("Пройдено проверок: 1 / 3"))
        XCTAssertEqual(report.passedCount, 1)
    }
}
