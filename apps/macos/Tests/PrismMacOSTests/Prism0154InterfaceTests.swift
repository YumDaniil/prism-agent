import AppKit
import SwiftUI
import XCTest
@testable import PrismMacOS

@MainActor
final class Prism0154InterfaceTests: XCTestCase {
    private var calendar: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(secondsFromGMT: 0)!
        return calendar
    }

    private func makeDefaults(_ label: String) -> UserDefaults {
        let suite = "\(label)-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suite)!
        defaults.removePersistentDomain(forName: suite)
        addTeardownBlock {
            UserDefaults(suiteName: suite)?.removePersistentDomain(forName: suite)
        }
        return defaults
    }

    private func date(_ day: Int, month: Int = 11, year: Int = 2026, hour: Int = 12) -> Date {
        calendar.date(from: DateComponents(year: year, month: month, day: day, hour: hour))!
    }

    private func snapshot(
        input: Int,
        output: Int,
        prompt: Int,
        model: String = "deepseek-v4",
        calls: Int = 1
    ) -> PrismUsageSnapshot {
        PrismUsageSnapshot(
            available: true,
            model: model,
            inputTokens: input,
            outputTokens: output,
            reasoningTokens: 0,
            promptTokens: prompt,
            completionTokens: output,
            totalTokens: input + output,
            apiCalls: calls
        )
    }

    private var sourceDirectory: URL {
        URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .appendingPathComponent("Sources/PrismMacOS")
    }

    private func source(_ name: String) throws -> String {
        try String(contentsOf: sourceDirectory.appendingPathComponent(name), encoding: .utf8)
    }

    private actor SnapshotBox {
        private var value: PrismUsageSnapshot

        init(_ value: PrismUsageSnapshot) {
            self.value = value
        }

        func set(_ value: PrismUsageSnapshot) {
            self.value = value
        }

        func current() -> PrismUsageSnapshot {
            value
        }
    }

    // MARK: - 1. Chat view layout

    func testChatLayoutDefaultsToChatAndPersistsExpanded() {
        let defaults = makeDefaults("PrismChatLayout")
        let store = PrismWorkspacePreferences(defaults: defaults)
        XCTAssertEqual(store.chatLayout, .chat)
        XCTAssertEqual(PrismChatLayout.chat.title(in: .russian), "Чат")
        XCTAssertEqual(PrismChatLayout.expanded.title(in: .russian), "Развёрнутый")
        XCTAssertEqual(PrismChatLayout.expanded.title(in: .english), "Expanded")

        store.chatLayout = .expanded

        let reloaded = PrismWorkspacePreferences(defaults: defaults)
        XCTAssertEqual(reloaded.chatLayout, .expanded)
        XCTAssertEqual(defaults.string(forKey: PrismWorkspacePreferences.chatLayoutKey), "expanded")
    }

    func testChatViewSettingIsWiredIntoTheAppearanceSectionAndTheTranscript() throws {
        let views = try source("Views.swift")
        XCTAssertTrue(views.contains("prism-chat-layout-setting"))
        XCTAssertTrue(views.contains("PrismChatLayout.allCases"))
        XCTAssertTrue(views.contains("PrismChatLayoutMetrics.transcriptHorizontalPadding"))
        XCTAssertTrue(views.contains("ui.chatLayout == .expanded ? .infinity"))
        XCTAssertTrue(views.contains("chatLayout: ui.chatLayout"))
        XCTAssertTrue(views.contains("isExpandedLayout && isAssistant"))
    }

    // MARK: - 2. Permanent message footer

    func testMessageFooterIsPermanentAndHoverIndependent() throws {
        let views = try source("Views.swift")
        XCTAssertTrue(views.contains("prism-message-footer"))
        XCTAssertTrue(views.contains(".prismFrame(height: 22)"))
        XCTAssertFalse(views.contains("showsActionBar"))
        XCTAssertTrue(PrismTranscriptPresentation.shouldShowResponseActions(
            role: "assistant",
            streaming: false,
            hovering: false
        ))
    }

    // MARK: - 3. Usage chart and model table

    func testUsageHistoryRecordsCumulativeDeltasAndDerivesCache() {
        let defaults = makeDefaults("PrismUsageHistory")
        let store = PrismUsageHistoryStore(defaults: defaults, calendar: calendar)
        let firstDay = date(10)
        let secondDay = date(11)

        store.record(snapshot: snapshot(input: 100, output: 50, prompt: 150), sessionID: "chat-a", at: firstDay)
        let firstKey = PrismUsageHistoryStore.dayKey(for: firstDay, calendar: calendar)
        XCTAssertEqual(store.daily[firstKey]?.input, 100)
        XCTAssertEqual(store.daily[firstKey]?.output, 50)
        XCTAssertEqual(store.daily[firstKey]?.cache, 50, "prompt 150 minus separated input 100 is cached prompt")

        // The same cumulative snapshot must not add anything twice.
        store.record(snapshot: snapshot(input: 100, output: 50, prompt: 150), sessionID: "chat-a", at: firstDay)
        XCTAssertEqual(store.daily[firstKey]?.input, 100)
        XCTAssertEqual(store.daily[firstKey]?.output, 50)

        store.record(snapshot: snapshot(input: 160, output: 80, prompt: 220), sessionID: "chat-a", at: secondDay)
        let secondKey = PrismUsageHistoryStore.dayKey(for: secondDay, calendar: calendar)
        XCTAssertEqual(store.daily[secondKey]?.input, 60)
        XCTAssertEqual(store.daily[secondKey]?.output, 30)
        XCTAssertEqual(store.daily[secondKey]?.cache, 10)
        XCTAssertEqual(store.models["deepseek-v4"]?.input, 160)
        XCTAssertEqual(store.models["deepseek-v4"]?.output, 80)
        XCTAssertEqual(store.models["deepseek-v4"]?.cache, 60)
    }

    func testUsageHistoryPersistsAndSupportsEveryRange() {
        let defaults = makeDefaults("PrismUsageHistoryPersistence")
        let key = "custom.usage.history"
        let store = PrismUsageHistoryStore(defaults: defaults, calendar: calendar, storageKey: key)
        let today = date(11)
        store.record(snapshot: snapshot(input: 100, output: 20, prompt: 120, model: "alpha"), sessionID: "a", at: date(1))
        store.record(snapshot: snapshot(input: 40, output: 60, prompt: 60, model: "beta"), sessionID: "b", at: today)

        let week = store.presentation(range: .week, today: today)
        XCTAssertEqual(week.days.count, 7)
        let month = store.presentation(range: .month, today: today)
        XCTAssertEqual(month.days.count, 30)
        let all = store.presentation(range: .all, today: today)
        XCTAssertEqual(all.days.count, 11, "All time zero-fills from the first recorded day through today")
        XCTAssertEqual(all.days.first?.bucket.input, 100)
        XCTAssertEqual(all.days.last?.bucket.output, 60)

        let rows = all.models
        XCTAssertEqual(rows.map(\.model), ["beta", "alpha"], "Models sort by output volume")
        XCTAssertEqual(rows.first?.bucket.cache, 20, "prompt 60 minus separated input 40")

        let reloaded = PrismUsageHistoryStore(defaults: defaults, calendar: calendar, storageKey: key)
        XCTAssertEqual(reloaded.daily, store.daily)
        XCTAssertEqual(reloaded.models, store.models)

        reloaded.reset()
        XCTAssertTrue(reloaded.daily.isEmpty)
        XCTAssertTrue(reloaded.models.isEmpty)
    }

    func testUsageHistoryAttributesModelsAndUsesEmptyModelFallback() {
        let defaults = makeDefaults("PrismUsageHistoryModels")
        let store = PrismUsageHistoryStore(defaults: defaults, calendar: calendar)
        let today = date(11)
        store.record(snapshot: snapshot(input: 10, output: 5, prompt: 15, model: "model-b"), sessionID: "b", at: today)
        store.record(snapshot: snapshot(input: 20, output: 30, prompt: 25, model: "model-a"), sessionID: "a", at: today)
        store.record(snapshot: snapshot(input: 1, output: 2, prompt: 3, model: ""), sessionID: "c", at: today)

        let rows = store.presentation(range: .week, today: today).models
        XCTAssertEqual(rows.map(\.model), ["model-a", "model-b", PrismUsageHistoryStore.unknownModelKey])
        XCTAssertEqual(rows.map(\.bucket.output), [30, 5, 2])
        XCTAssertEqual(rows.last?.bucket.cache, 2, "prompt 3 minus input 1 is cache 2")
    }

    func testUsageHistoryTreatsCounterRestartAsNewWork() {
        let defaults = makeDefaults("PrismUsageHistoryRestart")
        let store = PrismUsageHistoryStore(defaults: defaults, calendar: calendar)
        let today = date(11)
        store.record(snapshot: snapshot(input: 100, output: 50, prompt: 150), sessionID: "chat", at: today)
        store.record(snapshot: snapshot(input: 8, output: 4, prompt: 9), sessionID: "chat", at: today)

        XCTAssertEqual(store.daily[PrismUsageHistoryStore.dayKey(for: today, calendar: calendar)]?.input, 108)
        XCTAssertEqual(store.daily[PrismUsageHistoryStore.dayKey(for: today, calendar: calendar)]?.output, 54)
    }

    func testUsageSessionStoreFeedsTheDailyHistoryOncePerRefresh() async {
        let defaults = makeDefaults("PrismUsageSessionHistory")
        let history = PrismUsageHistoryStore(defaults: defaults, calendar: calendar)
        let box = SnapshotBox(snapshot(input: 100, output: 50, prompt: 150))
        let store = PrismUsageSessionStore(history: history)
        let todayKey = PrismUsageHistoryStore.dayKey(for: Date(), calendar: calendar)

        await store.refresh(chatID: "session-1") { await box.current() }
        XCTAssertEqual(history.daily[todayKey]?.input, 100)
        XCTAssertEqual(history.daily[todayKey]?.output, 50)

        await store.refresh(chatID: "session-1") { await box.current() }
        XCTAssertEqual(history.daily[todayKey]?.input, 100, "A repeated cumulative refresh must not double-count")
        XCTAssertEqual(history.daily[todayKey]?.output, 50)

        await box.set(snapshot(input: 150, output: 80, prompt: 220))
        await store.refresh(chatID: "session-1") { await box.current() }
        XCTAssertEqual(history.daily[todayKey]?.input, 150)
        XCTAssertEqual(history.daily[todayKey]?.output, 80)
    }

    func testUsageChartPresentationMarksDataAndComputesMaximum() {
        let defaults = makeDefaults("PrismUsageChartPresentation")
        let store = PrismUsageHistoryStore(defaults: defaults, calendar: calendar)
        let today = date(11)
        store.record(snapshot: snapshot(input: 100, output: 50, prompt: 150), sessionID: "a", at: today)

        let presentation = store.presentation(range: .week, today: today)
        XCTAssertTrue(presentation.hasData)
        XCTAssertEqual(presentation.maximumStackedTokens, 200)
        XCTAssertEqual(presentation.totalTokensInRange.stackedTokens, 200)
        XCTAssertEqual(presentation.days.last?.shortLabel, "11.11")
    }

    func testUsageChartAndModelTableAreWiredIntoTheUsageSection() throws {
        let views = try source("Views.swift")
        let chart = try source("PrismUsageChartView.swift")
        XCTAssertTrue(views.contains("PrismUsageHistoryCard"))
        XCTAssertTrue(views.contains("usageHistory"))
        XCTAssertTrue(chart.contains("prism-usage-chart"))
        XCTAssertTrue(chart.contains("prism-usage-range"))
        XCTAssertTrue(chart.contains("prism-usage-model-table"))
        XCTAssertTrue(chart.contains("Выходные"))
        XCTAssertTrue(chart.contains("Входные"))
        XCTAssertTrue(chart.contains("Кеш"))
        XCTAssertEqual(PrismUsageRange.week.title(in: .english), "7 days")
        XCTAssertEqual(PrismUsageRange.month.title(in: .english), "30 days")
        XCTAssertEqual(PrismUsageRange.all.title(in: .english), "All time")
    }

    // MARK: - 4. Sub-agent indicator

    func testSubagentActivityTitleUsesRussianPluralForms() {
        XCTAssertEqual(PrismSubagentActivityCenter.activityTitle(count: 1, in: .russian), "1 субагент работает")
        XCTAssertEqual(PrismSubagentActivityCenter.activityTitle(count: 2, in: .russian), "2 субагента работают")
        XCTAssertEqual(PrismSubagentActivityCenter.activityTitle(count: 5, in: .russian), "5 субагентов работают")
        XCTAssertEqual(PrismSubagentActivityCenter.activityTitle(count: 11, in: .russian), "11 субагентов работают")
        XCTAssertEqual(PrismSubagentActivityCenter.activityTitle(count: 21, in: .russian), "21 субагент работает")
        XCTAssertEqual(PrismSubagentActivityCenter.activityTitle(count: 1, in: .english), "1 subagent working")
        XCTAssertEqual(PrismSubagentActivityCenter.activityTitle(count: 4, in: .english), "4 subagents working")
        XCTAssertEqual(PrismSubagentActivityCenter.activityTitle(count: 3, in: .chinese), "3 个子代理正在工作")
    }

    func testSubagentCenterTracksTaskStartTimeAndClearsItOnFinish() {
        let center = PrismSubagentActivityCenter.shared
        center.reset()
        defer { center.reset() }
        let start = Date(timeIntervalSince1970: 1_000)

        center.apply(
            PrismSubagentEvent(id: "a1", name: "Исследовать рынок", phase: .started),
            at: start
        )
        XCTAssertEqual(center.tasks.count, 1)
        XCTAssertEqual(center.tasks.first?.label, "Исследовать рынок")
        XCTAssertEqual(center.tasks.first?.elapsed(at: start.addingTimeInterval(65)), 65)
        XCTAssertEqual(center.statusText(in: .russian), "1 субагент работает")

        center.apply(PrismSubagentEvent(id: "a2", name: nil, phase: .started), at: start)
        XCTAssertEqual(center.statusText(in: .russian), "2 субагента работают")
        XCTAssertEqual(center.tasks.last?.label, "a2")

        center.apply(PrismSubagentEvent(id: "a1", name: "Исследовать рынок", phase: .finished), at: start)
        XCTAssertEqual(center.tasks.map(\.id), ["a2"])
        XCTAssertEqual(center.statusText(in: .russian), "1 субагент работает")
    }

    func testSubagentDurationFormatting() {
        XCTAssertEqual(PrismSubagentDuration.text(0), "0:00")
        XCTAssertEqual(PrismSubagentDuration.text(65), "1:05")
        XCTAssertEqual(PrismSubagentDuration.text(3_661), "1:01:01")
    }

    func testSubagentBarSitsAboveTheComposerAndExpandsToTaskRows() throws {
        let views = try source("Views.swift")
        let bar = try source("PrismSubagentStatusView.swift")
        XCTAssertTrue(views.contains("PrismSubagentStatusBar"))
        XCTAssertFalse(views.contains("PrismSubagentIndicator"))
        let barIndex = try XCTUnwrap(views.range(of: "PrismSubagentStatusBar")?.lowerBound)
        let composerIndex = try XCTUnwrap(views.range(of: "Composer(\n                model: model")?.lowerBound)
        XCTAssertLessThan(barIndex, composerIndex, "The indicator must be above the input row")
        XCTAssertTrue(bar.contains("prism-subagent-panel"))
        XCTAssertTrue(bar.contains("prism-subagent-task-"))
        XCTAssertTrue(bar.contains("isExpanded.toggle()"))
        XCTAssertTrue(bar.contains("Spacer(minLength: 12)"))
    }

    // MARK: - 5. Markdown selection

    func testPipeTableParsesHeaderAlignmentAndRows() {
        let blocks = PrismMarkdownParser.parse("""
        | Модель | Входные | Выходные | Кеш |
        | :--- | :---: | ---: | --- |
        | alpha | 1 200 | 340 | 120 |
        | beta | 900 | 1 100 | 0 |
        """)

        XCTAssertEqual(blocks, [
            .table(
                header: ["Модель", "Входные", "Выходные", "Кеш"],
                alignments: [.leading, .center, .trailing, .leading],
                rows: [
                    ["alpha", "1 200", "340", "120"],
                    ["beta", "900", "1 100", "0"]
                ]
            )
        ])
    }

    func testPipeTableStopsAtParagraphAndKeepsEscapedPipes() {
        let blocks = PrismMarkdownParser.parse("""
        a | b
        --- | ---
        x \\| y | z

        После таблицы | это уже абзац.
        """)

        XCTAssertEqual(blocks.count, 2)
        guard case let .table(header, alignments, rows) = blocks[0] else {
            return XCTFail("Expected a table")
        }
        XCTAssertEqual(header, ["a", "b"])
        XCTAssertEqual(alignments, [.leading, .leading])
        XCTAssertEqual(rows, [["x | y", "z"]])
        XCTAssertEqual(blocks[1], .paragraph("После таблицы | это уже абзац."))
    }

    func testPipeSyntaxInFencedCodeStaysCode() {
        let blocks = PrismMarkdownParser.parse("""
        ```
        | a | b |
        | --- | --- |
        ```
        """)
        XCTAssertEqual(blocks, [.code("| a | b |\n| --- | --- |")])
    }

    func testTableRowsArePaddedAndTrimmedToTheHeaderWidth() {
        let blocks = PrismMarkdownParser.parse("""
        | one | two |
        | --- | --- |
        | only |
        | a | b | extra |
        """)
        guard case let .table(_, _, rows) = blocks.first else {
            return XCTFail("Expected a table")
        }
        XCTAssertEqual(rows, [["only", ""], ["a", "b"]])
    }

    func testEveryMarkdownBlockEnablesTextSelection() throws {
        let markdown = try source("PrismMarkdown.swift")
        let count = markdown.components(separatedBy: ".textSelection(.enabled)").count - 1
        XCTAssertGreaterThanOrEqual(count, 8, "Headings, paragraphs, lists, quotes, code, tables and cells must be selectable")
    }

    func testMarkdownTableAndUsageChartRenderInAHostingView() {
        let table = PrismMarkdownView(
            source: """
            | Модель | Выходные | Входные | Кеш |
            | :--- | ---: | ---: | :---: |
            | alpha | 1 200 | 900 | 120 |
            | beta | 340 | 1 100 | 0 |
            """,
            fontSize: 13
        )
        let tableHost = NSHostingView(rootView: table)
        tableHost.frame = NSRect(x: 0, y: 0, width: 620, height: 360)
        tableHost.layoutSubtreeIfNeeded()
        XCTAssertGreaterThan(tableHost.fittingSize.height, 20)

        let defaults = makeDefaults("PrismUsageChartRender")
        let history = PrismUsageHistoryStore(defaults: defaults, calendar: calendar)
        let today = date(11)
        history.record(snapshot: snapshot(input: 1_200, output: 340, prompt: 1_450), sessionID: "a", at: today)
        let card = PrismUsageHistoryCard(
            history: history,
            accent: "#D6D6D6",
            language: .russian,
            today: today
        )
        let cardHost = NSHostingView(rootView: card)
        cardHost.frame = NSRect(x: 0, y: 0, width: 620, height: 460)
        cardHost.layoutSubtreeIfNeeded()
        XCTAssertGreaterThan(cardHost.fittingSize.height, 150)
    }
}
