import AppKit
import SwiftUI
import XCTest
@testable import PrismMacOS

/// Regression cover for the 0.1.5.2 interface pass: usage/cost in the Command
/// Center, the spend limit, per-mode defaults, launch status, the active search
/// hit, compact-window restore and the sub-agent slot.
@MainActor
final class PrismUI0152Tests: XCTestCase {
    private var packageSourceDirectory: URL {
        URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .appendingPathComponent("Sources/PrismMacOS")
    }

    private func snapshot(
        input: Int = 1_000,
        output: Int = 500,
        reasoning: Int = 0,
        total: Int? = nil,
        calls: Int = 1,
        model: String = "deepseek-v4.1-flash"
    ) -> PrismUsageSnapshot {
        PrismUsageSnapshot(
            available: true,
            model: model,
            inputTokens: input,
            outputTokens: output,
            reasoningTokens: reasoning,
            promptTokens: input,
            completionTokens: output,
            totalTokens: total ?? (input + output),
            apiCalls: calls
        )
    }

    // MARK: - 1. Tokens and cost in the Command Center

    func testUsageCenterShowsInputOutputTotalAndCost() {
        let snap = snapshot()
        let summary = PrismModelPricingCatalog.summary(for: snap, modelID: "deepseek-v4.1-flash")
        let presentation = PrismUsageCenterPresentation(
            snapshot: snap,
            summary: summary,
            limitUSD: nil,
            warning: nil,
            readError: false,
            language: .russian
        )

        XCTAssertTrue(presentation.hasData)
        XCTAssertEqual(presentation.inputTokens, "1 000")
        XCTAssertEqual(presentation.outputTokens, "500")
        XCTAssertEqual(presentation.totalTokens, "1 500")
        XCTAssertEqual(presentation.requestCount, "1")
        XCTAssertEqual(presentation.cost, summary.formattedCost)
        XCTAssertNotEqual(presentation.cost, "$0.0000", "Cost must not stay at zero for a priced model")
        XCTAssertNil(presentation.reasoningTokens, "Zero reasoning tokens are hidden")
        XCTAssertNil(presentation.unavailableMessage)
        XCTAssertNil(presentation.progress)
    }

    func testUsageCenterComputesSpendAgainstTheConfiguredLimit() {
        let snap = snapshot()
        let summary = PrismModelPricingCatalog.summary(for: snap, modelID: "claude-sonnet")
        let warning = PrismUsageBudget(limitUSD: 1).warning(for: summary, language: .russian)
        let presentation = PrismUsageCenterPresentation(
            snapshot: snap,
            summary: summary,
            limitUSD: 1,
            warning: warning,
            readError: false,
            language: .russian
        )

        XCTAssertEqual(presentation.limitText, "Лимит: $1.00")
        let progress = try? XCTUnwrap(presentation.progress)
        XCTAssertEqual(progress ?? -1, min(summary.totalCostUSD, 1), accuracy: 0.0001)
        XCTAssertEqual(presentation.warningLevel, warning?.level ?? .normal)
        XCTAssertEqual(presentation.warningMessage, warning?.message)
    }

    func testUsageCenterKeepsTheReadErrorAndEmptyStatesApart() {
        let empty = PrismUsageSnapshot.unavailable
        let readError = PrismUsageCenterPresentation(
            snapshot: empty,
            summary: .zero,
            limitUSD: nil,
            warning: nil,
            readError: true,
            language: .russian
        )
        XCTAssertFalse(readError.hasData)
        XCTAssertEqual(
            readError.unavailableMessage,
            "Не удалось прочитать локальную статистику этой сессии."
        )

        let notYet = PrismUsageCenterPresentation(
            snapshot: empty,
            summary: .zero,
            limitUSD: nil,
            warning: nil,
            readError: false,
            language: .english
        )
        XCTAssertEqual(notYet.unavailableMessage, "After the first response, select Refresh.")
    }

    // MARK: - 2. Spend limit

    func testLimitParserAcceptsEmptyNumbersAndCommas() {
        let empty: Result<Double?, PrismUsageLimitError> = PrismUsageLimitParser.parse("")
        XCTAssertNil(try empty.get())
        let blank: Result<Double?, PrismUsageLimitError> = PrismUsageLimitParser.parse("   ")
        XCTAssertNil(try blank.get())
        XCTAssertEqual(try PrismUsageLimitParser.parse("5").get(), 5)
        XCTAssertEqual(try PrismUsageLimitParser.parse("2,50").get(), 2.5)
        XCTAssertEqual(try PrismUsageLimitParser.parse("$ 3.00").get(), 3)
        XCTAssertEqual(try PrismUsageLimitParser.parse("0").get(), 0)
    }

    func testLimitParserRejectsBadInput() {
        XCTAssertThrowsError(try PrismUsageLimitParser.parse("abc").get()) { error in
            XCTAssertEqual(error as? PrismUsageLimitError, .notANumber)
        }
        XCTAssertThrowsError(try PrismUsageLimitParser.parse("-2").get()) { error in
            XCTAssertEqual(error as? PrismUsageLimitError, .negative)
        }
        XCTAssertThrowsError(try PrismUsageLimitParser.parse("5000").get()) { error in
            XCTAssertEqual(error as? PrismUsageLimitError, .tooLarge)
        }
    }

    func testLimitTextRoundTripsForTheField() {
        XCTAssertEqual(PrismUsageLimitParser.text(for: nil), "")
        XCTAssertEqual(PrismUsageLimitParser.text(for: 5), "5")
        XCTAssertEqual(PrismUsageLimitParser.text(for: 2.5), "2.50")
        XCTAssertEqual(try PrismUsageLimitParser.parse(PrismUsageLimitParser.text(for: 2.5)).get(), 2.5)
    }

    func testSpendLineMentionsTheRemainder() {
        let snap = snapshot(input: 1_000_000, output: 0)
        let summary = PrismModelPricingCatalog.summary(for: snap, modelID: "deepseek")
        let text = PrismUsageSpendLine.text(summary: summary, limitUSD: 10, language: .russian)

        XCTAssertTrue(text.contains("из $10.00"))
        XCTAssertTrue(text.contains("осталось"))
    }

    // MARK: - 3. Default model per mode

    func testModeDefaultOptionsListEveryProviderModelAndFlagStaleChoices() {
        let providers = [
            PrismModelProvider(id: "commandcode", name: "CommandCode", models: ["deepseek-v4.1-flash", "gpt-6"]),
            PrismModelProvider(id: "openrouter", name: "OpenRouter", models: ["claude-sonnet"])
        ]
        let options = PrismModeDefaultModelOptions(providers: providers, language: .russian)

        XCTAssertEqual(options.options.count, 3)
        XCTAssertNil(options.emptyMessage)
        XCTAssertEqual(
            options.options.first?.id,
            "commandcode/deepseek-v4.1-flash"
        )

        let fresh = PrismModelSelection(
            providerID: "commandcode",
            modelID: "gpt-6",
            providerName: "CommandCode"
        )
        XCTAssertFalse(options.isStale(fresh))
        XCTAssertEqual(options.label(for: fresh, language: .russian), "gpt-6 · CommandCode")
        XCTAssertEqual(options.label(for: nil, language: .russian), "Не задана")

        let stale = PrismModelSelection(providerID: "commandcode", modelID: "retired", providerName: "CommandCode")
        XCTAssertTrue(options.isStale(stale))
        XCTAssertTrue(options.label(for: stale, language: .russian).contains("нет в списке"))
    }

    func testModeDefaultOptionsExplainAnEmptyCatalog() {
        let options = PrismModeDefaultModelOptions(providers: [], language: .russian)
        XCTAssertTrue(options.isEmpty)
        XCTAssertEqual(
            options.emptyMessage,
            "Список моделей не загружен. Обновите его в разделе «Модели»."
        )

        let hint = PrismModeDefaultModelHint.text(
            mode: .research,
            selection: nil,
            hasCatalog: false,
            language: .russian
        )
        XCTAssertEqual(hint, "Сначала загрузите список моделей.")
    }

    func testModeDefaultHintNamesTheModeAndModel() {
        let selection = PrismModelSelection(providerID: "commandcode", modelID: "gpt-6", providerName: "CommandCode")
        let hint = PrismModeDefaultModelHint.text(
            mode: .coderMini,
            selection: selection,
            hasCatalog: true,
            language: .russian
        )
        XCTAssertTrue(hint.contains("Coder Mini"))
        XCTAssertTrue(hint.contains("gpt-6"))
    }

    // MARK: - 4. Launch status

    func testStartupChipSummarisesReadyAttentionAndProblemStates() {
        let ready = PrismStartupStatus(
            providerID: "commandcode",
            providerName: "CommandCode",
            keyState: .verified,
            modelState: .available(count: 97)
        )
        let readyChip = PrismStartupStatusChipPresentation(status: ready, language: .russian)
        XCTAssertEqual(readyChip.tone, .ready)
        XCTAssertEqual(readyChip.title, "Ключ есть · моделей: 97")
        XCTAssertTrue(readyChip.detail.contains("97"))

        let noModels = PrismStartupStatus(
            providerID: "commandcode",
            providerName: "CommandCode",
            keyState: .saved,
            modelState: .empty
        )
        XCTAssertEqual(PrismStartupStatusChipPresentation(status: noModels, language: .russian).tone, .attention)

        let missing = PrismStartupStatus(
            providerID: nil,
            providerName: nil,
            keyState: .missing,
            modelState: .unknown
        )
        let missingChip = PrismStartupStatusChipPresentation(status: missing, language: .russian)
        XCTAssertEqual(missingChip.tone, .problem)
        XCTAssertEqual(missingChip.title, "Ключ не задан")

        let rejected = PrismStartupStatus(
            providerID: "commandcode",
            providerName: "CommandCode",
            keyState: .invalid,
            modelState: .available(count: 3)
        )
        XCTAssertEqual(PrismStartupStatusChipPresentation(status: rejected, language: .english).tone, .problem)
    }

    // MARK: - 5. Appearance refresh

    func testAppearanceModesMapToAppKitAppearances() {
        XCTAssertNil(PrismAppearanceMode.system.nsAppearance)
        XCTAssertEqual(PrismAppearanceMode.light.nsAppearance?.name, .aqua)
        XCTAssertEqual(PrismAppearanceMode.dark.nsAppearance?.name, .darkAqua)
        XCTAssertNil(PrismAppearanceMode.system.colorScheme)
        XCTAssertNotEqual(
            PrismAppearanceRefresh.identity(.light),
            PrismAppearanceRefresh.identity(.system),
            "The settings subtree has to rebuild when the mode changes"
        )
    }

    // MARK: - 6. Active search match

    func testActiveSearchMatchIsVisuallyDistinctFromTheOthers() {
        let active = PrismTranscriptSearch.highlightStyle(isActive: true)
        let inactive = PrismTranscriptSearch.highlightStyle(isActive: false)

        XCTAssertNotEqual(active.background, inactive.background)
        XCTAssertNotNil(active.foreground, "The active hit inverts its text")
        XCTAssertNil(inactive.foreground)
        XCTAssertTrue(active.isEmphasized)
        XCTAssertFalse(inactive.isEmphasized)
    }

    func testHighlightedTextMarksOnlyTheActiveRange() {
        let text = "Prism помогает prism"
        let ranges = PrismTranscriptSearch.ranges(in: text, query: "prism")
        XCTAssertEqual(ranges.count, 2)

        let highlighted = PrismTranscriptSearch.highlighted(text, matches: ranges, active: ranges.last)
        XCTAssertEqual(String(highlighted.characters), text)

        let foregroundRuns = highlighted.runs.filter { $0.foregroundColor != nil }
        XCTAssertEqual(foregroundRuns.count, 1, "Only the active occurrence gets an inverted colour")
    }

    // MARK: - 7. Compact mode restores the previous window size

    func testCompactModeRestoresTheRememberedFrame() {
        PrismWindowLayout.resetRememberedFrame()
        let window = NSWindow(
            contentRect: NSRect(x: 120, y: 120, width: 1_100, height: 700),
            styleMask: [.titled, .resizable],
            backing: .buffered,
            defer: true
        )
        let original = window.frame

        PrismWindowLayout.applyCompact(true, to: window)
        XCTAssertNotNil(PrismWindowLayout.expandedFrame)
        XCTAssertLessThanOrEqual(
            window.contentLayoutRect.width,
            PrismWindowLayout.compactContentSize.width + 0.5
        )

        PrismWindowLayout.applyCompact(false, to: window)
        XCTAssertEqual(window.frame.width, original.width, accuracy: 1)
        XCTAssertEqual(window.frame.height, original.height, accuracy: 1)
        XCTAssertNil(PrismWindowLayout.expandedFrame)
    }

    func testRestoredFrameNeverDropsBelowTheStandardMinimum() {
        let restored = PrismWindowLayout.restoredFrame(
            remembered: NSRect(x: 0, y: 0, width: 200, height: 120),
            screen: nil,
            minimum: PrismWindowLayout.standardMinimumSize
        )
        XCTAssertGreaterThanOrEqual(restored.width, PrismWindowLayout.standardMinimumSize.width)
        XCTAssertGreaterThanOrEqual(restored.height, PrismWindowLayout.standardMinimumSize.height)
    }

    func testRestoredFrameIsPulledBackOntoTheScreen() {
        let screen = NSScreen.main
        let restored = PrismWindowLayout.restoredFrame(
            remembered: NSRect(x: -5_000, y: -5_000, width: 1_100, height: 700),
            screen: screen,
            minimum: PrismWindowLayout.standardMinimumSize
        )
        guard let visible = screen?.visibleFrame else { return }
        XCTAssertGreaterThanOrEqual(restored.minX, visible.minX - 0.5)
        XCTAssertGreaterThanOrEqual(restored.minY, visible.minY - 0.5)
    }

    // MARK: - 8. Drag and drop

    func testDropTargetAcceptsFileURLs() {
        XCTAssertEqual(PrismFileDropDelegate.acceptedTypes, [.fileURL])
    }

    // MARK: - 9. Sub-agent indicator

    func testSubagentEventsParseOnlyAgentLifecycleNames() {
        XCTAssertEqual(
            PrismSubagentEvent.parse(eventName: "subagent.started", payload: ["agent_id": "a1"]),
            PrismSubagentEvent(id: "a1", name: nil, phase: .started)
        )
        XCTAssertEqual(
            PrismSubagentEvent.parse(eventName: "assistant.finished", payload: ["id": "a2"])?.phase,
            .finished
        )
        XCTAssertEqual(
            PrismSubagentEvent.parse(eventName: "agent.error", payload: [:])?.phase,
            .failed
        )
        XCTAssertNil(PrismSubagentEvent.parse(eventName: "prism.execute.delta", payload: [:]))
        XCTAssertNil(PrismSubagentEvent.parse(eventName: "subagent.progress", payload: [:]))
    }

    func testIndicatorTurnsOnWhileAHelperRunsAndOffWhenItFinishes() {
        let center = PrismSubagentActivityCenter.shared
        center.reset()
        XCTAssertNil(center.statusText(in: .russian), "Idle keeps only the reserved slot")

        center.apply(eventName: "subagent.started", payload: ["agent_id": "a1", "name": "Исследователь"])
        XCTAssertTrue(center.isActive)
        XCTAssertEqual(center.activeCount, 1)
        XCTAssertEqual(center.statusText(in: .russian), "1 субагент работает")

        center.apply(eventName: "subagent.finished", payload: ["agent_id": "a1"])
        XCTAssertFalse(center.isActive)
        XCTAssertNil(center.statusText(in: .russian))
        center.reset()
    }

    func testAssistantWorkingTextWithoutAName() {
        let center = PrismSubagentActivityCenter.shared
        center.reset()
        center.apply(eventName: "subagent.started", payload: [:])
        XCTAssertEqual(center.statusText(in: .russian), "1 субагент работает")
        center.reset()
    }

    // MARK: - Source wiring

    func testCommandCenterNoLongerShowsTheDevelopmentNotice() throws {
        let source = try String(
            contentsOf: packageSourceDirectory.appendingPathComponent("Views.swift"),
            encoding: .utf8
        )
        XCTAssertFalse(
            source.contains("prism-command-center-usage-development-notice"),
            "The Usage section must show real numbers, not the old placeholder"
        )
        XCTAssertFalse(
            source.contains("prism-usage-development-notice"),
            "The Core settings counters must not keep the old placeholder either"
        )
        XCTAssertFalse(
            source.contains("PrismUsageCountersPresentation.developmentNotice"),
            "No screen may render the development notice any more"
        )
        XCTAssertTrue(source.contains("prism-command-center-usage-cost"))
        XCTAssertTrue(source.contains("prism-core-usage-cost"))
        XCTAssertTrue(source.contains("usageCostLimitUSD"))
        XCTAssertTrue(source.contains("usageCostWarningsEnabled"))
        XCTAssertTrue(source.contains("prism-mode-default-model-"))
        XCTAssertTrue(source.contains("prism-startup-status-chip"))
        XCTAssertTrue(source.contains("PrismSubagentStatusBar"))
        let subagentSource = try String(
            contentsOf: packageSourceDirectory.appendingPathComponent("PrismSubagentStatusView.swift"),
            encoding: .utf8
        )
        XCTAssertTrue(subagentSource.contains("prism-subagent-indicator"))
        XCTAssertTrue(source.contains("PrismFileDropDelegate"))
    }
}
