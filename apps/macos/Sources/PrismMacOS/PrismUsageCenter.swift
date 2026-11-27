import Foundation

/// What the Command Center shows in its Usage section.
///
/// The screen used to be a single "in development" plate even though Core
/// already reported tokens and the pricing table already produced a cost. All
/// of the numbers are derived here so the view stays declarative and the math
/// can be checked in tests without a window.
struct PrismUsageCenterPresentation: Equatable {
    let hasData: Bool
    let modelName: String
    let inputTokens: String
    let outputTokens: String
    let totalTokens: String
    let reasoningTokens: String?
    let requestCount: String
    let cost: String
    let costCaption: String
    let limitText: String
    let warningLevel: PrismUsageWarningLevel
    let warningMessage: String?
    let unavailableMessage: String?
    /// Share of the limit already spent, `nil` when no limit is configured.
    let progress: Double?

    init(
        snapshot: PrismUsageSnapshot,
        summary: PrismUsageCostSummary,
        limitUSD: Double?,
        warning: PrismUsageWarning?,
        readError: Bool,
        language: AppLanguage
    ) {
        hasData = snapshot.available
        modelName = snapshot.model

        let input = summary.inputTokens > 0 ? summary.inputTokens : snapshot.inputTokens
        let output = summary.outputTokens > 0 ? summary.outputTokens : snapshot.outputTokens
        inputTokens = Self.grouped(input)
        outputTokens = Self.grouped(output)
        totalTokens = Self.grouped(max(summary.totalTokens, snapshot.totalTokens))
        reasoningTokens = snapshot.reasoningTokens > 0 ? Self.grouped(snapshot.reasoningTokens) : nil
        requestCount = Self.grouped(max(summary.requestCount, snapshot.apiCalls))
        cost = summary.formattedCost
        costCaption = language.localized(
            russian: "Оценка по тарифу выбранной модели.",
            english: "Estimate at the selected model’s rate."
        )

        if let limitUSD, limitUSD > 0 {
            let limit = Self.money(limitUSD)
            limitText = language.localized(
                russian: "Лимит: \(limit)",
                english: "Limit: \(limit)"
            )
            progress = min(max(summary.totalCostUSD / limitUSD, 0), 1)
        } else {
            limitText = language.localized(
                russian: "Лимит расхода не задан.",
                english: "No spend limit is set."
            )
            progress = nil
        }

        warningLevel = warning?.level ?? .normal
        warningMessage = warning?.message

        if readError {
            unavailableMessage = language.localized(
                russian: "Не удалось прочитать локальную статистику этой сессии.",
                english: "Could not read this session’s local usage counters."
            )
        } else if snapshot.available {
            unavailableMessage = nil
        } else {
            unavailableMessage = language.localized(
                russian: "После первого ответа нажмите «Обновить».",
                english: "After the first response, select Refresh."
            )
        }
    }

    static func grouped(_ value: Int) -> String {
        let digits = String(max(0, value))
        var grouped: [String] = []
        var index = digits.endIndex
        while index > digits.startIndex {
            let start = digits.index(index, offsetBy: -3, limitedBy: digits.startIndex) ?? digits.startIndex
            grouped.insert(String(digits[start..<index]), at: 0)
            index = start
        }
        return grouped.joined(separator: " ")
    }

    static func money(_ value: Double) -> String {
        value < 1 ? String(format: "$%.4f", value) : String(format: "$%.2f", value)
    }
}

/// Parses the text field that holds the spend limit.
///
/// An empty field means "no limit", so it is a success with `nil` instead of an
/// error; anything that is not a non-negative amount is rejected so a typo can
/// never silently disable the warning.
enum PrismUsageLimitError: Error, Equatable {
    case notANumber
    case negative
    case tooLarge
}

enum PrismUsageLimitParser {
    static let maximumUSD: Double = 1_000

    static func parse(_ text: String) -> Result<Double?, PrismUsageLimitError> {
        var normalized = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !normalized.isEmpty else { return .success(nil) }
        normalized = normalized.replacingOccurrences(of: "$", with: "")
        normalized = normalized.replacingOccurrences(of: "\u{00A0}", with: "")
        normalized = normalized.replacingOccurrences(of: " ", with: "")
        normalized = normalized.replacingOccurrences(of: ",", with: ".")
        guard let value = Double(normalized), value.isFinite else { return .failure(.notANumber) }
        if value < 0 { return .failure(.negative) }
        if value > maximumUSD { return .failure(.tooLarge) }
        return .success(value)
    }

    /// Text the field shows for a stored value.
    static func text(for limitUSD: Double?) -> String {
        guard let limitUSD else { return "" }
        if limitUSD == limitUSD.rounded() {
            return String(format: "%.0f", limitUSD)
        }
        return String(format: "%.2f", limitUSD)
    }

    static func message(for error: PrismUsageLimitError, language: AppLanguage) -> String {
        switch error {
        case .notANumber:
            return language.localized(
                russian: "Введите число, например 5 или 2,50.",
                english: "Enter a number such as 5 or 2.50."
            )
        case .negative:
            return language.localized(
                russian: "Лимит не может быть отрицательным.",
                english: "The limit cannot be negative."
            )
        case .tooLarge:
            return language.localized(
                russian: "Слишком большое значение: максимум $1000.",
                english: "Value is too large: $1000 maximum."
            )
        }
    }
}

/// One line for the compact spend summary shown in Settings and the header.
enum PrismUsageSpendLine {
    static func text(
        summary: PrismUsageCostSummary,
        limitUSD: Double?,
        language: AppLanguage
    ) -> String {
        let spent = summary.formattedCost
        guard let limitUSD, limitUSD > 0 else {
            return language.localized(
                russian: "Израсходовано \(spent) за эту сессию.",
                english: "Spent \(spent) in this session."
            )
        }
        let limit = PrismUsageCenterPresentation.money(limitUSD)
        let remaining = max(0, limitUSD - summary.totalCostUSD)
        if remaining == 0 {
            return language.localized(
                russian: "Израсходовано \(spent) из \(limit): лимит достигнут.",
                english: "Spent \(spent) of \(limit): the limit is reached."
            )
        }
        let remainingText = PrismUsageCenterPresentation.money(remaining)
        return language.localized(
            russian: "Израсходовано \(spent) из \(limit), осталось \(remainingText).",
            english: "Spent \(spent) of \(limit); \(remainingText) left."
        )
    }
}
