import SwiftUI

/// Usage card with a stacked daily token chart, the 7/30/all-time switch and
/// the per-model totals table. Drawn with plain SwiftUI shapes so the app needs
/// no chart dependency.
struct PrismUsageHistoryCard: View {
    @ObservedObject var history: PrismUsageHistoryStore
    let accent: String
    let language: AppLanguage
    let today: Date

    @State private var range: PrismUsageRange = .week

    init(
        history: PrismUsageHistoryStore,
        accent: String,
        language: AppLanguage,
        today: Date = Date()
    ) {
        self.history = history
        self.accent = accent
        self.language = language
        self.today = today
    }

    private var presentation: PrismUsageChartPresentation {
        history.presentation(range: range, today: today)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 11) {
            header
            if presentation.hasData {
                PrismUsageBarChartView(
                    days: presentation.days,
                    maximum: presentation.maximumStackedTokens,
                    accent: accent,
                    language: language
                )
                legend
            } else {
                emptyState
            }
            Rectangle()
                .fill(PrismColors.line)
                .frame(height: 1)
                .padding(.top, 1)
            modelTable
        }
        .padding(13)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(PrismColors.surface, in: RoundedRectangle(cornerRadius: 9))
        .overlay(RoundedRectangle(cornerRadius: 9).stroke(PrismColors.line, lineWidth: 1))
        .accessibilityIdentifier("prism-usage-chart")
    }

    private var header: some View {
        HStack(alignment: .center, spacing: 10) {
            VStack(alignment: .leading, spacing: 2) {
                Text(language.localized(russian: "Токены по дням", english: "Tokens by day"))
                    .prismFont(size: 11.5, weight: .semibold)
                    .foregroundStyle(PrismColors.text)
                Text(language.localized(
                    russian: "Входные, выходные и кеш по дням.",
                    english: "Input, output and cache per day."
                ))
                .prismFont(size: 9)
                .foregroundStyle(PrismColors.muted)
            }
            Spacer(minLength: 8)
            Picker(
                language.localized(russian: "Период", english: "Range"),
                selection: $range
            ) {
                ForEach(PrismUsageRange.allCases) { option in
                    Text(option.title(in: language)).tag(option)
                }
            }
            .labelsHidden()
            .pickerStyle(.segmented)
            .prismFrame(width: 190)
            .accessibilityIdentifier("prism-usage-range")
        }
    }

    private var legend: some View {
        HStack(spacing: 14) {
            legendItem(
                title: language.localized(russian: "Входные", english: "Input"),
                opacity: 0.95
            )
            legendItem(
                title: language.localized(russian: "Выходные", english: "Output"),
                opacity: 0.55
            )
            legendItem(
                title: language.localized(russian: "Кеш", english: "Cache"),
                opacity: 0.24
            )
            Spacer(minLength: 8)
            HStack(spacing: 3) {
                Text(language.localized(russian: "Всего:", english: "Total:"))
                Text(PrismUsageNumber.grouped(presentation.totalTokensInRange.stackedTokens))
                    .prismFont(size: 9, design: .monospaced)
                    .monospacedDigit()
            }
            .prismFont(size: 9)
            .foregroundStyle(PrismColors.dim)
        }
    }

    private func legendItem(title: String, opacity: Double) -> some View {
        HStack(spacing: 5) {
            RoundedRectangle(cornerRadius: 2)
                .fill(Color(hex: accent).opacity(opacity))
                .frame(width: 8, height: 8)
            Text(title)
                .prismFont(size: 8.5)
                .foregroundStyle(PrismColors.muted)
        }
    }

    private var emptyState: some View {
        Text(language.localized(
            russian: "Пока нет данных о токенах. Они появятся после первого ответа.",
            english: "No token data yet. It appears after the first answer."
        ))
        .prismFont(size: 9.5)
        .foregroundStyle(PrismColors.muted)
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.vertical, 14)
        .accessibilityIdentifier("prism-usage-chart-empty")
    }

    private var modelTable: some View {
        VStack(alignment: .leading, spacing: 7) {
            Text(language.localized(russian: "Модели", english: "Models"))
                .prismFont(size: 10, weight: .semibold)
                .foregroundStyle(PrismColors.text)
            if presentation.models.isEmpty {
                Text(language.localized(
                    russian: "Данные по моделям появятся после первого ответа.",
                    english: "Per-model data appears after the first answer."
                ))
                .prismFont(size: 9)
                .foregroundStyle(PrismColors.muted)
                .padding(.vertical, 5)
            } else {
                PrismUsageModelTable(
                    rows: presentation.models,
                    accent: accent,
                    language: language
                )
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct PrismUsageBarChartView: View {
    let days: [PrismUsageChartDay]
    let maximum: Int
    let accent: String
    let language: AppLanguage

    private let chartHeight: CGFloat = 104

    private var labelStride: Int {
        switch days.count {
        case ...8: return 1
        case ...31: return 5
        default: return max(1, days.count / 8)
        }
    }

    var body: some View {
        Group {
            if days.count <= 30 {
                GeometryReader { geometry in
                    let slot = max(8, geometry.size.width / CGFloat(max(days.count, 1)))
                    HStack(alignment: .bottom, spacing: 0) {
                        ForEach(Array(days.enumerated()), id: \.element.id) { index, day in
                            dayColumn(day: day, index: index, slot: slot)
                        }
                    }
                }
                .frame(height: chartHeight + 22)
            } else {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(alignment: .bottom, spacing: 0) {
                        ForEach(Array(days.enumerated()), id: \.element.id) { index, day in
                            dayColumn(day: day, index: index, slot: 22)
                        }
                    }
                    .padding(.horizontal, 1)
                }
                .frame(height: chartHeight + 22)
            }
        }
        .accessibilityIdentifier("prism-usage-bar-chart")
    }

    private func dayColumn(day: PrismUsageChartDay, index: Int, slot: CGFloat) -> some View {
        let barWidth = min(max(4, slot * 0.58), 22)
        return VStack(spacing: 5) {
            VStack(spacing: 1) {
                Spacer(minLength: 0)
                if day.bucket.cache > 0 {
                    segment(day.bucket.cache, opacity: 0.24, width: barWidth)
                }
                if day.bucket.output > 0 {
                    segment(day.bucket.output, opacity: 0.55, width: barWidth)
                }
                if day.bucket.input > 0 {
                    segment(day.bucket.input, opacity: 0.95, width: barWidth)
                }
            }
            .frame(width: barWidth, height: chartHeight, alignment: .bottom)
            .background(
                RoundedRectangle(cornerRadius: 2)
                    .fill(Color.white.opacity(day.bucket.isEmpty ? 0.035 : 0.02))
            )

            Text(day.shortLabel)
                .font(.system(size: 7.5, design: .monospaced))
                .monospacedDigit()
                .foregroundStyle(PrismColors.dim)
                .frame(width: slot)
                .opacity(index % labelStride == 0 || index == days.count - 1 ? 1 : 0)
        }
        .frame(width: max(slot, 8))
        .help(helpText(for: day))
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(helpText(for: day))
        .accessibilityIdentifier("prism-usage-bar-\(day.day)")
    }

    private func segment(_ value: Int, opacity: Double, width: CGFloat) -> some View {
        RoundedRectangle(cornerRadius: 1.5)
            .fill(Color(hex: accent).opacity(opacity))
            .frame(
                width: width,
                height: max(1, CGFloat(value) / CGFloat(max(maximum, 1)) * chartHeight)
            )
    }

    private func helpText(for day: PrismUsageChartDay) -> String {
        let bucket = day.bucket
        let input = language.localized(russian: "Входные", english: "Input")
        let output = language.localized(russian: "Выходные", english: "Output")
        let cache = language.localized(russian: "Кеш", english: "Cache")
        return "\(day.shortLabel) · \(input) \(PrismUsageNumber.grouped(bucket.input)) · \(output) \(PrismUsageNumber.grouped(bucket.output)) · \(cache) \(PrismUsageNumber.grouped(bucket.cache))"
    }
}

struct PrismUsageModelTable: View {
    let rows: [PrismUsageModelRow]
    let accent: String
    let language: AppLanguage

    private let numberWidth: CGFloat = 86

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 8) {
                Text(language.localized(russian: "Модель", english: "Model"))
                    .frame(maxWidth: .infinity, alignment: .leading)
                headerCell(language.localized(russian: "Выходные", english: "Output"))
                headerCell(language.localized(russian: "Входные", english: "Input"))
                headerCell(language.localized(russian: "Кеш", english: "Cache"))
            }
            .prismPadding(.horizontal, 8)
            .prismPadding(.vertical, 6)
            .background(Color.white.opacity(0.035))

            ForEach(Array(rows.enumerated()), id: \.element.id) { index, row in
                HStack(spacing: 8) {
                    Text(displayName(row.model))
                        .prismFont(size: 9.5)
                        .foregroundStyle(PrismColors.text)
                        .lineLimit(1)
                        .truncationMode(.middle)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    numberCell(row.bucket.output)
                    numberCell(row.bucket.input)
                    numberCell(row.bucket.cache)
                }
                .prismPadding(.horizontal, 8)
                .prismPadding(.vertical, 5)
                .background(index.isMultiple(of: 2) ? Color.clear : Color.white.opacity(0.018))

                if index < rows.count - 1 {
                    Rectangle()
                        .fill(Color.white.opacity(0.05))
                        .frame(height: 1)
                        .padding(.horizontal, 8)
                }
            }
        }
        .overlay(
            RoundedRectangle(cornerRadius: 6)
                .stroke(Color.white.opacity(0.09), lineWidth: 1)
        )
        .clipShape(RoundedRectangle(cornerRadius: 6))
        .accessibilityIdentifier("prism-usage-model-table")
    }

    private func headerCell(_ text: String) -> some View {
        Text(text)
            .prismFont(size: 8, weight: .semibold)
            .foregroundStyle(PrismColors.dim)
            .frame(width: numberWidth, alignment: .trailing)
    }

    private func numberCell(_ value: Int) -> some View {
        Text(PrismUsageNumber.grouped(value))
            .prismFont(size: 9, design: .monospaced)
            .monospacedDigit()
            .foregroundStyle(value > 0 ? PrismColors.text : PrismColors.dim)
            .frame(width: numberWidth, alignment: .trailing)
    }

    private func displayName(_ model: String) -> String {
        model == PrismUsageHistoryStore.unknownModelKey
            ? language.localized(russian: "Не указана", english: "Not reported")
            : model
    }
}
