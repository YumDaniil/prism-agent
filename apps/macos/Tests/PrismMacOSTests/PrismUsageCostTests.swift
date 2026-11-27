import XCTest
@testable import PrismMacOS

final class PrismUsageCostTests: XCTestCase {
    private func snapshot(
        input: Int,
        output: Int,
        prompt: Int = 0,
        completion: Int = 0,
        reasoning: Int = 0,
        apiCalls: Int = 1,
        available: Bool = true
    ) -> PrismUsageSnapshot {
        PrismUsageSnapshot(
            available: available,
            model: "fixture-model",
            inputTokens: input,
            outputTokens: output,
            reasoningTokens: reasoning,
            promptTokens: prompt,
            completionTokens: completion,
            totalTokens: input + output + reasoning,
            apiCalls: apiCalls
        )
    }

    // MARK: - Pricing lookup

    func testPricingMatchesModelFamilies() {
        XCTAssertEqual(
            PrismModelPricingCatalog.pricing(forModelID: "deepseek-chat").inputUSDPerMillionTokens,
            0.28
        )
        XCTAssertEqual(
            PrismModelPricingCatalog.pricing(forModelID: "claude-sonnet").outputUSDPerMillionTokens,
            15.00
        )
        XCTAssertEqual(
            PrismModelPricingCatalog.pricing(forModelID: "gpt-6-luna").inputUSDPerMillionTokens,
            2.50
        )
        XCTAssertEqual(
            PrismModelPricingCatalog.pricing(forModelID: "unknown-model"),
            PrismModelPricingCatalog.defaultPricing
        )
    }

    func testPricingFallsBackToProviderWhenModelIsOpaque() {
        XCTAssertEqual(
            PrismModelPricingCatalog.pricing(forModelID: "opaque", providerID: "deepseek"),
            PrismModelPricingCatalog.pricing(forModelID: "deepseek-chat")
        )
    }

    // MARK: - Cost calculation

    func testCostUsesReportedInputAndOutputTokens() {
        let usage = snapshot(input: 1_000_000, output: 500_000, apiCalls: 2)

        let breakdown = PrismModelPricingCatalog.breakdown(
            for: usage,
            modelID: "gpt-6-luna",
            providerID: "openai"
        )

        XCTAssertEqual(breakdown.inputCostUSD, 2.50, accuracy: 0.0001)
        XCTAssertEqual(breakdown.outputCostUSD, 5.00, accuracy: 0.0001)
        XCTAssertEqual(breakdown.totalCostUSD, 7.50, accuracy: 0.0001)
        XCTAssertEqual(breakdown.totalTokens, 1_500_000)
    }

    func testCostFallsBackToPromptAndCompletionCounters() {
        let usage = snapshot(input: 0, output: 0, prompt: 1_000, completion: 2_000)

        let breakdown = PrismModelPricingCatalog.breakdown(for: usage, modelID: "unknown")

        XCTAssertEqual(breakdown.inputTokens, 1_000)
        XCTAssertEqual(breakdown.outputTokens, 2_000)
    }

    func testReasoningTokensAreBilledWhenOutputIsMissing() {
        let usage = snapshot(input: 0, output: 0, reasoning: 5_000)

        let breakdown = PrismModelPricingCatalog.breakdown(for: usage, modelID: "o3-mini")

        XCTAssertEqual(breakdown.outputTokens, 5_000)
        XCTAssertEqual(breakdown.reasoningTokens, 5_000)
        XCTAssertEqual(breakdown.outputCostUSD, 5_000.0 / 1_000_000 * 8.00, accuracy: 0.0001)
    }

    func testSummaryFormattingGroupsTokensAndPrintsFourDecimals() {
        let summary = PrismUsageCostSummary(
            chatCount: 1,
            requestCount: 1,
            inputTokens: 10_000,
            outputTokens: 2_345,
            reasoningTokens: 0,
            inputCostUSD: 0.01,
            outputCostUSD: 0.0023
        )

        XCTAssertEqual(summary.totalTokens, 12_345)
        XCTAssertEqual(summary.formattedTokenCount, "12 345")
        XCTAssertEqual(summary.formattedCost, "$0.0123")
    }

    func testUnavailableSnapshotProducesZeroSummary() {
        let summary = PrismModelPricingCatalog.summary(
            for: snapshot(input: 100, output: 100, available: false),
            modelID: "gpt-6-luna"
        )

        XCTAssertEqual(summary, .zero)
    }

    // MARK: - Budget

    func testBudgetLevels() {
        let budget = PrismUsageBudget(limitUSD: 10, warningRatio: 0.8)

        XCTAssertEqual(budget.warningLevel(forCost: 0), .normal)
        XCTAssertEqual(budget.warningLevel(forCost: 7.99), .normal)
        XCTAssertEqual(budget.warningLevel(forCost: 8.0), .approaching)
        XCTAssertEqual(budget.warningLevel(forCost: 9.99), .approaching)
        XCTAssertEqual(budget.warningLevel(forCost: 10.0), .exceeded)
        XCTAssertEqual(budget.warningLevel(forCost: 10.5), .exceeded)
    }

    func testBudgetWithoutLimitNeverWarns() {
        let budget = PrismUsageBudget(limitUSD: nil)
        let summary = PrismUsageCostSummary(
            chatCount: 1,
            requestCount: 1,
            inputTokens: 1_000_000,
            outputTokens: 1_000_000,
            reasoningTokens: 0,
            inputCostUSD: 10,
            outputCostUSD: 30
        )

        XCTAssertEqual(budget.warningLevel(forCost: 40), .normal)
        XCTAssertNil(budget.warning(for: summary, language: .russian))
    }

    func testExceededBudgetProducesLocalizedWarning() throws {
        let budget = PrismUsageBudget(limitUSD: 5)
        let summary = PrismUsageCostSummary(
            chatCount: 1,
            requestCount: 1,
            inputTokens: 1_000_000,
            outputTokens: 1_000_000,
            reasoningTokens: 0,
            inputCostUSD: 2,
            outputCostUSD: 4
        )

        let warning = try XCTUnwrap(budget.warning(for: summary, language: .russian))

        XCTAssertEqual(warning.level, .exceeded)
        XCTAssertEqual(warning.costUSD, 6, accuracy: 0.0001)
        XCTAssertEqual(warning.limitUSD, 5)
        XCTAssertTrue(warning.message.contains("превысил лимит"))
        XCTAssertTrue(warning.message.contains("$6.00"))
    }

    func testApproachingBudgetProducesWarning() throws {
        let budget = PrismUsageBudget(limitUSD: 10)
        let summary = PrismUsageCostSummary(
            chatCount: 1,
            requestCount: 1,
            inputTokens: 1_000_000,
            outputTokens: 1_000_000,
            reasoningTokens: 0,
            inputCostUSD: 4,
            outputCostUSD: 4.5
        )

        let warning = try XCTUnwrap(budget.warning(for: summary, language: .english))

        XCTAssertEqual(warning.level, .approaching)
        XCTAssertTrue(warning.message.contains("approaching"))
        XCTAssertTrue(warning.message.contains("$10.00"))
    }

    // MARK: - Settings

    func testCostSettingsRoundTripThroughUserDefaults() {
        let suiteName = "PrismUsageCostTests-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suiteName)!
        defer { defaults.removePersistentDomain(forName: suiteName) }

        let settings = PrismUsageCostSettings(warningEnabled: false, limitUSD: 12.5, warningRatio: 0.7)
        settings.save(to: defaults)

        let restored = PrismUsageCostSettings.load(from: defaults)
        XCTAssertEqual(restored, settings)
        XCTAssertEqual(restored.limitUSD, 12.5)
        XCTAssertFalse(restored.warningEnabled)
    }

    func testCostSettingsClampInvalidValues() {
        let settings = PrismUsageCostSettings(warningEnabled: true, limitUSD: -3, warningRatio: 2.0)

        XCTAssertEqual(settings.limitUSD, 0)
        XCTAssertEqual(settings.warningRatio, 1.0)
    }

    // MARK: - Ledger

    func testLedgerSumsChatsAndReplacesCumulativeSnapshots() async {
        let ledger = PrismUsageLedger()
        await ledger.record(
            snapshot: snapshot(input: 1_000, output: 500, apiCalls: 1),
            for: "chat-a",
            modelID: "deepseek-chat"
        )
        await ledger.record(
            snapshot: snapshot(input: 2_000, output: 1_000, apiCalls: 2),
            for: "chat-b",
            modelID: "deepseek-chat"
        )

        let first = await ledger.overallSummary()
        XCTAssertEqual(first.chatCount, 2)
        XCTAssertEqual(first.requestCount, 3)
        XCTAssertEqual(first.inputTokens, 3_000)
        XCTAssertEqual(first.outputTokens, 1_500)

        // A refresh of the same chat is cumulative, not additive.
        await ledger.record(
            snapshot: snapshot(input: 4_000, output: 2_000, apiCalls: 3),
            for: "chat-a",
            modelID: "deepseek-chat"
        )
        let second = await ledger.overallSummary()
        XCTAssertEqual(second.chatCount, 2)
        XCTAssertEqual(second.requestCount, 5)
        XCTAssertEqual(second.inputTokens, 6_000)
        XCTAssertEqual(second.outputTokens, 3_000)
    }

    func testLedgerIgnoresUnavailableSnapshots() async {
        let ledger = PrismUsageLedger()
        await ledger.record(
            snapshot: snapshot(input: 500, output: 500, available: false),
            for: "chat-a",
            modelID: "deepseek-chat"
        )

        let summary = await ledger.summary(for: "chat-a")
        XCTAssertEqual(summary, .zero)
    }

    func testLedgerPerChatSummaryUsesThatChatsModel() async {
        let ledger = PrismUsageLedger()
        await ledger.record(
            snapshot: snapshot(input: 1_000_000, output: 0, apiCalls: 1),
            for: "chat-a",
            modelID: "claude-sonnet"
        )

        let summary = await ledger.summary(for: "chat-a")
        XCTAssertEqual(summary.inputCostUSD, 3.00, accuracy: 0.0001)
        XCTAssertEqual(summary.chatCount, 1)
    }
}

@MainActor
final class PrismUsageCostAppTests: XCTestCase {
    func testAppModelPublishesWarningWhenSnapshotExceedsLimit() {
        let suiteName = "PrismUsageCostAppTests-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let model = PrismAppModel(service: PrismCoreServiceClient { _ in [:] }, preferences: preferences)

        model.usageSnapshot = PrismUsageSnapshot(
            available: true,
            model: "unknown-model",
            inputTokens: 1_000_000,
            outputTokens: 1_000_000,
            reasoningTokens: 0,
            promptTokens: 0,
            completionTokens: 0,
            totalTokens: 2_000_000,
            apiCalls: 1
        )
        model.usageCostLimitUSD = 1
        model.refreshUsageCost()

        XCTAssertEqual(model.usageCostSummary.totalCostUSD, 4.00, accuracy: 0.0001)
        XCTAssertEqual(model.usageCostWarning?.level, .exceeded)
        XCTAssertTrue(model.usageCostWarning?.message.contains("$1.00") ?? false)
    }

    func testAppModelKeepsWarningSilentWithoutALimit() {
        let suiteName = "PrismUsageCostAppTests-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let model = PrismAppModel(service: PrismCoreServiceClient { _ in [:] }, preferences: preferences)

        model.usageSnapshot = PrismUsageSnapshot(
            available: true,
            model: "unknown-model",
            inputTokens: 1_000_000,
            outputTokens: 1_000_000,
            reasoningTokens: 0,
            promptTokens: 0,
            completionTokens: 0,
            totalTokens: 2_000_000,
            apiCalls: 1
        )
        model.refreshUsageCost()

        XCTAssertNil(model.usageCostWarning)
        XCTAssertEqual(model.usageCostSummary.requestCount, 1)
    }
}
