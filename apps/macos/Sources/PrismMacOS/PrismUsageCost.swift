import Foundation

// MARK: - Pricing

/// Price per million tokens. Prism only needs an approximate number: it shows
/// the cost of the current chat and warns when a user-set limit is reached.
public struct PrismModelPricing: Equatable, Sendable {
    public let inputUSDPerMillionTokens: Double
    public let outputUSDPerMillionTokens: Double

    public init(inputUSDPerMillionTokens: Double, outputUSDPerMillionTokens: Double) {
        self.inputUSDPerMillionTokens = max(0, inputUSDPerMillionTokens)
        self.outputUSDPerMillionTokens = max(0, outputUSDPerMillionTokens)
    }

    public var isFree: Bool {
        inputUSDPerMillionTokens == 0 && outputUSDPerMillionTokens == 0
    }
}

public struct PrismModelPricingRule: Equatable, Sendable {
    /// Lowercased fragment matched against `<provider> <model>`.
    public let keyword: String
    public let pricing: PrismModelPricing

    public init(keyword: String, pricing: PrismModelPricing) {
        self.keyword = keyword.lowercased()
        self.pricing = pricing
    }
}

/// One estimated cost for a cumulative usage snapshot.
public struct PrismUsageCostBreakdown: Equatable, Sendable {
    public let inputTokens: Int
    public let outputTokens: Int
    public let reasoningTokens: Int
    public let inputCostUSD: Double
    public let outputCostUSD: Double

    public init(
        inputTokens: Int,
        outputTokens: Int,
        reasoningTokens: Int,
        inputCostUSD: Double,
        outputCostUSD: Double
    ) {
        self.inputTokens = inputTokens
        self.outputTokens = outputTokens
        self.reasoningTokens = reasoningTokens
        self.inputCostUSD = inputCostUSD
        self.outputCostUSD = outputCostUSD
    }

    public var totalCostUSD: Double { inputCostUSD + outputCostUSD }
    public var totalTokens: Int { inputTokens + outputTokens }
}

/// Token + cost totals for one chat or for all chats in the ledger.
public struct PrismUsageCostSummary: Equatable, Sendable {
    public let chatCount: Int
    public let requestCount: Int
    public let inputTokens: Int
    public let outputTokens: Int
    public let reasoningTokens: Int
    public let inputCostUSD: Double
    public let outputCostUSD: Double

    public static let zero = PrismUsageCostSummary(
        chatCount: 0,
        requestCount: 0,
        inputTokens: 0,
        outputTokens: 0,
        reasoningTokens: 0,
        inputCostUSD: 0,
        outputCostUSD: 0
    )

    public init(
        chatCount: Int,
        requestCount: Int,
        inputTokens: Int,
        outputTokens: Int,
        reasoningTokens: Int,
        inputCostUSD: Double,
        outputCostUSD: Double
    ) {
        self.chatCount = chatCount
        self.requestCount = requestCount
        self.inputTokens = inputTokens
        self.outputTokens = outputTokens
        self.reasoningTokens = reasoningTokens
        self.inputCostUSD = inputCostUSD
        self.outputCostUSD = outputCostUSD
    }

    public var totalTokens: Int { inputTokens + outputTokens }
    public var totalCostUSD: Double { inputCostUSD + outputCostUSD }

    /// `$0.0123` for small amounts, `$12.34` for one dollar and above.
    public var formattedCost: String {
        totalCostUSD < 1
            ? String(format: "$%.4f", totalCostUSD)
            : String(format: "$%.2f", totalCostUSD)
    }

    /// `12 345` style grouping without depending on the user locale.
    public var formattedTokenCount: String {
        let digits = String(totalTokens)
        var grouped: [String] = []
        var index = digits.endIndex
        while index > digits.startIndex {
            let start = digits.index(index, offsetBy: -3, limitedBy: digits.startIndex) ?? digits.startIndex
            grouped.insert(String(digits[start..<index]), at: 0)
            index = start
        }
        return grouped.joined(separator: " ")
    }
}

public enum PrismModelPricingCatalog {
    /// Used when no family rule matches; roughly mid-range paid model pricing.
    public static let defaultPricing = PrismModelPricing(
        inputUSDPerMillionTokens: 1.00,
        outputUSDPerMillionTokens: 3.00
    )

    /// Order matters: the first matching keyword wins, so narrower families
    /// (`gpt-6`) must stay above broader ones (`gpt-`).
    public static let rules: [PrismModelPricingRule] = [
        PrismModelPricingRule(
            keyword: "deepseek",
            pricing: PrismModelPricing(inputUSDPerMillionTokens: 0.28, outputUSDPerMillionTokens: 0.42)
        ),
        PrismModelPricingRule(
            keyword: "claude",
            pricing: PrismModelPricing(inputUSDPerMillionTokens: 3.00, outputUSDPerMillionTokens: 15.00)
        ),
        PrismModelPricingRule(
            keyword: "anthropic",
            pricing: PrismModelPricing(inputUSDPerMillionTokens: 3.00, outputUSDPerMillionTokens: 15.00)
        ),
        PrismModelPricingRule(
            keyword: "gpt-6",
            pricing: PrismModelPricing(inputUSDPerMillionTokens: 2.50, outputUSDPerMillionTokens: 10.00)
        ),
        PrismModelPricingRule(
            keyword: "gpt-5",
            pricing: PrismModelPricing(inputUSDPerMillionTokens: 1.25, outputUSDPerMillionTokens: 10.00)
        ),
        PrismModelPricingRule(
            keyword: "gpt-4",
            pricing: PrismModelPricing(inputUSDPerMillionTokens: 2.50, outputUSDPerMillionTokens: 10.00)
        ),
        PrismModelPricingRule(
            keyword: "o3",
            pricing: PrismModelPricing(inputUSDPerMillionTokens: 2.00, outputUSDPerMillionTokens: 8.00)
        ),
        PrismModelPricingRule(
            keyword: "o4",
            pricing: PrismModelPricing(inputUSDPerMillionTokens: 2.00, outputUSDPerMillionTokens: 8.00)
        ),
        PrismModelPricingRule(
            keyword: "gemini",
            pricing: PrismModelPricing(inputUSDPerMillionTokens: 1.25, outputUSDPerMillionTokens: 5.00)
        ),
        PrismModelPricingRule(
            keyword: "grok",
            pricing: PrismModelPricing(inputUSDPerMillionTokens: 2.00, outputUSDPerMillionTokens: 10.00)
        ),
        PrismModelPricingRule(
            keyword: "qwen",
            pricing: PrismModelPricing(inputUSDPerMillionTokens: 0.40, outputUSDPerMillionTokens: 1.20)
        ),
        PrismModelPricingRule(
            keyword: "kimi",
            pricing: PrismModelPricing(inputUSDPerMillionTokens: 0.60, outputUSDPerMillionTokens: 2.50)
        ),
        PrismModelPricingRule(
            keyword: "moonshot",
            pricing: PrismModelPricing(inputUSDPerMillionTokens: 0.60, outputUSDPerMillionTokens: 2.50)
        ),
        PrismModelPricingRule(
            keyword: "minimax",
            pricing: PrismModelPricing(inputUSDPerMillionTokens: 0.30, outputUSDPerMillionTokens: 1.20)
        ),
        PrismModelPricingRule(
            keyword: "glm",
            pricing: PrismModelPricing(inputUSDPerMillionTokens: 0.60, outputUSDPerMillionTokens: 2.20)
        ),
        PrismModelPricingRule(
            keyword: "zhipu",
            pricing: PrismModelPricing(inputUSDPerMillionTokens: 0.60, outputUSDPerMillionTokens: 2.20)
        ),
        PrismModelPricingRule(
            keyword: "mistral",
            pricing: PrismModelPricing(inputUSDPerMillionTokens: 0.40, outputUSDPerMillionTokens: 2.00)
        ),
        PrismModelPricingRule(
            keyword: "llama",
            pricing: PrismModelPricing(inputUSDPerMillionTokens: 0.20, outputUSDPerMillionTokens: 0.60)
        ),
        PrismModelPricingRule(
            keyword: "ollama",
            pricing: PrismModelPricing(inputUSDPerMillionTokens: 0, outputUSDPerMillionTokens: 0)
        )
    ]

    public static func pricing(forModelID modelID: String?, providerID: String? = nil) -> PrismModelPricing {
        let haystack = ([providerID ?? "", modelID ?? ""].joined(separator: " "))
            .lowercased()
        guard !haystack.trimmingCharacters(in: .whitespaces).isEmpty else { return defaultPricing }
        for rule in rules where haystack.contains(rule.keyword) {
            return rule.pricing
        }
        return defaultPricing
    }

    /// Uses `inputTokens`/`outputTokens` when Core reported them and falls back to
    /// prompt/completion counters. Reasoning tokens are billed as output only when
    /// Core reported no output tokens at all, because providers normally include
    /// them in the completion count.
    public static func breakdown(
        for snapshot: PrismUsageSnapshot,
        modelID: String?,
        providerID: String? = nil
    ) -> PrismUsageCostBreakdown {
        let pricing = pricing(forModelID: modelID, providerID: providerID)
        let inputTokens = snapshot.inputTokens > 0 ? snapshot.inputTokens : snapshot.promptTokens
        var outputTokens = snapshot.outputTokens > 0 ? snapshot.outputTokens : snapshot.completionTokens
        if outputTokens == 0, snapshot.reasoningTokens > 0 {
            outputTokens = snapshot.reasoningTokens
        }
        let inputCost = Double(max(0, inputTokens)) / 1_000_000 * pricing.inputUSDPerMillionTokens
        let outputCost = Double(max(0, outputTokens)) / 1_000_000 * pricing.outputUSDPerMillionTokens
        return PrismUsageCostBreakdown(
            inputTokens: max(0, inputTokens),
            outputTokens: max(0, outputTokens),
            reasoningTokens: max(0, snapshot.reasoningTokens),
            inputCostUSD: inputCost,
            outputCostUSD: outputCost
        )
    }

    /// One-chat summary for the current cumulative snapshot.
    public static func summary(
        for snapshot: PrismUsageSnapshot,
        modelID: String?,
        providerID: String? = nil,
        chatCount: Int = 1
    ) -> PrismUsageCostSummary {
        guard snapshot.available else { return .zero }
        let breakdown = breakdown(for: snapshot, modelID: modelID, providerID: providerID)
        return PrismUsageCostSummary(
            chatCount: max(0, chatCount),
            requestCount: max(0, snapshot.apiCalls),
            inputTokens: breakdown.inputTokens,
            outputTokens: breakdown.outputTokens,
            reasoningTokens: breakdown.reasoningTokens,
            inputCostUSD: breakdown.inputCostUSD,
            outputCostUSD: breakdown.outputCostUSD
        )
    }
}

// MARK: - Ledger

/// Keeps the latest cumulative snapshot per chat.
///
/// Snapshots are cumulative, so a chat's entry is replaced, never added: a
/// second refresh of the same chat must not double its tokens or cost.
public actor PrismUsageLedger {
    private struct Entry {
        let snapshot: PrismUsageSnapshot
        let modelID: String?
        let providerID: String?
    }

    private var entries: [String: Entry] = [:]

    public init() {}

    public func record(
        snapshot: PrismUsageSnapshot,
        for chatID: String,
        modelID: String? = nil,
        providerID: String? = nil
    ) {
        guard snapshot.available else { return }
        entries[chatID] = Entry(snapshot: snapshot, modelID: modelID, providerID: providerID)
    }

    public func summary(for chatID: String) -> PrismUsageCostSummary {
        guard let entry = entries[chatID] else { return .zero }
        return PrismModelPricingCatalog.summary(
            for: entry.snapshot,
            modelID: entry.modelID,
            providerID: entry.providerID
        )
    }

    public func overallSummary() -> PrismUsageCostSummary {
        guard !entries.isEmpty else { return .zero }
        var chatCount = 0
        var requestCount = 0
        var inputTokens = 0
        var outputTokens = 0
        var reasoningTokens = 0
        var inputCost = 0.0
        var outputCost = 0.0
        for entry in entries.values {
            let summary = PrismModelPricingCatalog.summary(
                for: entry.snapshot,
                modelID: entry.modelID,
                providerID: entry.providerID
            )
            chatCount += 1
            requestCount += summary.requestCount
            inputTokens += summary.inputTokens
            outputTokens += summary.outputTokens
            reasoningTokens += summary.reasoningTokens
            inputCost += summary.inputCostUSD
            outputCost += summary.outputCostUSD
        }
        return PrismUsageCostSummary(
            chatCount: chatCount,
            requestCount: requestCount,
            inputTokens: inputTokens,
            outputTokens: outputTokens,
            reasoningTokens: reasoningTokens,
            inputCostUSD: inputCost,
            outputCostUSD: outputCost
        )
    }

    public func remove(chatID: String) {
        entries.removeValue(forKey: chatID)
    }

    public func reset() {
        entries.removeAll()
    }
}

// MARK: - Budget

public enum PrismUsageWarningLevel: String, Equatable, Sendable, Comparable {
    case normal
    case approaching
    case exceeded

    public static func < (lhs: PrismUsageWarningLevel, rhs: PrismUsageWarningLevel) -> Bool {
        lhs.severityRank < rhs.severityRank
    }

    private var severityRank: Int {
        switch self {
        case .normal: return 0
        case .approaching: return 1
        case .exceeded: return 2
        }
    }
}

public struct PrismUsageWarning: Equatable, Sendable {
    public let level: PrismUsageWarningLevel
    public let costUSD: Double
    public let limitUSD: Double
    public let message: String

    public init(level: PrismUsageWarningLevel, costUSD: Double, limitUSD: Double, message: String) {
        self.level = level
        self.costUSD = costUSD
        self.limitUSD = limitUSD
        self.message = message
    }
}

/// Compares a session cost with the user-configured limit.
public struct PrismUsageBudget: Equatable, Sendable {
    public let limitUSD: Double?
    /// Fraction of the limit at which the softer warning appears (0.5…1.0).
    public let warningRatio: Double

    public init(limitUSD: Double?, warningRatio: Double = 0.8) {
        self.limitUSD = limitUSD.map { max(0, $0) }
        self.warningRatio = min(max(warningRatio, 0.5), 1.0)
    }

    public func warningLevel(forCost costUSD: Double) -> PrismUsageWarningLevel {
        guard let limitUSD, limitUSD > 0 else { return .normal }
        if costUSD >= limitUSD { return .exceeded }
        if costUSD >= limitUSD * warningRatio { return .approaching }
        return .normal
    }

    public func warning(for summary: PrismUsageCostSummary, language: AppLanguage) -> PrismUsageWarning? {
        guard let limitUSD, limitUSD > 0 else { return nil }
        let level = warningLevel(forCost: summary.totalCostUSD)
        guard level != .normal else { return nil }
        let costText = summary.formattedCost
        let limitText = Self.format(limitUSD)
        let message: String
        switch level {
        case .approaching:
            message = language.localized(
                russian: "Расход по сессии \(costText) приближается к лимиту \(limitText).",
                english: "Session spend \(costText) is approaching the \(limitText) limit."
            )
        case .exceeded:
            message = language.localized(
                russian: "Расход по сессии \(costText) превысил лимит \(limitText).",
                english: "Session spend \(costText) exceeded the \(limitText) limit."
            )
        case .normal:
            return nil
        }
        return PrismUsageWarning(level: level, costUSD: summary.totalCostUSD, limitUSD: limitUSD, message: message)
    }

    private static func format(_ value: Double) -> String {
        value < 1
            ? String(format: "$%.4f", value)
            : String(format: "$%.2f", value)
    }
}

// MARK: - Settings

/// The cost limit lives in the same `UserDefaults` as the rest of the app, so
/// it survives relaunches and stays testable with a suite-specific store.
public struct PrismUsageCostSettings: Equatable, Sendable {
    public static let limitPreferenceKey = "prism.usage.costLimitUSD"
    public static let warningEnabledPreferenceKey = "prism.usage.costWarningEnabled"
    public static let warningRatioPreferenceKey = "prism.usage.costWarningRatio"

    public var warningEnabled: Bool
    public var limitUSD: Double?
    public var warningRatio: Double

    public init(warningEnabled: Bool = true, limitUSD: Double? = nil, warningRatio: Double = 0.8) {
        self.warningEnabled = warningEnabled
        self.limitUSD = limitUSD.map { max(0, $0) }
        self.warningRatio = min(max(warningRatio, 0.5), 1.0)
    }

    public var budget: PrismUsageBudget {
        PrismUsageBudget(limitUSD: warningEnabled ? limitUSD : nil, warningRatio: warningRatio)
    }

    public static func load(from defaults: UserDefaults) -> PrismUsageCostSettings {
        let storedLimit = (defaults.object(forKey: limitPreferenceKey) as? NSNumber)?.doubleValue
        let enabled: Bool
        if let stored = defaults.object(forKey: warningEnabledPreferenceKey) as? Bool {
            enabled = stored
        } else if let stored = defaults.object(forKey: warningEnabledPreferenceKey) as? NSNumber {
            enabled = stored.boolValue
        } else {
            enabled = true
        }
        let storedRatio = (defaults.object(forKey: warningRatioPreferenceKey) as? NSNumber)?.doubleValue
        return PrismUsageCostSettings(
            warningEnabled: enabled,
            limitUSD: storedLimit,
            warningRatio: storedRatio ?? 0.8
        )
    }

    public func save(to defaults: UserDefaults) {
        if let limitUSD {
            defaults.set(limitUSD, forKey: Self.limitPreferenceKey)
        } else {
            defaults.removeObject(forKey: Self.limitPreferenceKey)
        }
        defaults.set(warningEnabled, forKey: Self.warningEnabledPreferenceKey)
        defaults.set(warningRatio, forKey: Self.warningRatioPreferenceKey)
    }
}
