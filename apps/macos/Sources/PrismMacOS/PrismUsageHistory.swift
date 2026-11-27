import Foundation
import SwiftUI

/// Token counts for one day or one model. `cache` is the cached part of the
/// prompt (`prompt_tokens - input_tokens`), which Core reports separately.
struct PrismUsageTokenBucket: Codable, Equatable, Sendable {
    var input: Int
    var output: Int
    var cache: Int

    static let zero = PrismUsageTokenBucket(input: 0, output: 0, cache: 0)

    init(input: Int, output: Int, cache: Int) {
        self.input = max(0, input)
        self.output = max(0, output)
        self.cache = max(0, cache)
    }

    var totalTokens: Int { input + output }

    /// Height of a stacked chart column: every visible segment contributes.
    var stackedTokens: Int { input + output + cache }

    var isEmpty: Bool { stackedTokens == 0 }

    func adding(_ other: PrismUsageTokenBucket) -> PrismUsageTokenBucket {
        PrismUsageTokenBucket(
            input: input + other.input,
            output: output + other.output,
            cache: cache + other.cache
        )
    }

    /// Positive difference between two cumulative snapshots.
    func delta(from previous: PrismUsageTokenBucket?) -> PrismUsageTokenBucket {
        guard let previous else { return self }
        // A cumulative counter can restart (a new runtime session). In that
        // case the current values are the new work, not a negative delta.
        if totalTokens < previous.totalTokens {
            return self
        }
        return PrismUsageTokenBucket(
            input: max(0, input - previous.input),
            output: max(0, output - previous.output),
            cache: max(0, cache - previous.cache)
        )
    }

    /// Reads the counters a `PrismUsageSnapshot` exposes. Input falls back to
    /// prompt tokens only when Core did not separate them; cache is then zero
    /// because the split is unknown.
    static func from(snapshot: PrismUsageSnapshot) -> PrismUsageTokenBucket {
        let input = snapshot.inputTokens > 0 ? snapshot.inputTokens : snapshot.promptTokens
        var output = snapshot.outputTokens > 0 ? snapshot.outputTokens : snapshot.completionTokens
        if output == 0, snapshot.reasoningTokens > 0 {
            output = snapshot.reasoningTokens
        }
        let cache = max(0, snapshot.promptTokens - input)
        return PrismUsageTokenBucket(input: input, output: output, cache: cache)
    }
}

enum PrismUsageRange: String, CaseIterable, Identifiable, Sendable {
    case week
    case month
    case all

    var id: String { rawValue }

    var dayCount: Int? {
        switch self {
        case .week: return 7
        case .month: return 30
        case .all: return nil
        }
    }

    func title(in language: AppLanguage) -> String {
        switch self {
        case .week: return language.localized(russian: "7 дней", english: "7 days")
        case .month: return language.localized(russian: "30 дней", english: "30 days")
        case .all: return language.localized(russian: "Всё время", english: "All time")
        }
    }
}

struct PrismUsageChartDay: Identifiable, Equatable, Sendable {
    /// `yyyy-MM-dd` in the store's calendar.
    let day: String
    let bucket: PrismUsageTokenBucket

    var id: String { day }

    /// Compact axis label: `11.11`.
    var shortLabel: String {
        let parts = day.split(separator: "-")
        guard parts.count == 3,
              let month = Int(parts[1]),
              let dayOfMonth = Int(parts[2]) else { return day }
        return "\(dayOfMonth).\(String(format: "%02d", month))"
    }
}

struct PrismUsageModelRow: Identifiable, Equatable, Sendable {
    let model: String
    let bucket: PrismUsageTokenBucket

    var id: String { model }
}

struct PrismUsageChartPresentation: Equatable, Sendable {
    let range: PrismUsageRange
    let days: [PrismUsageChartDay]
    let models: [PrismUsageModelRow]

    var maximumStackedTokens: Int {
        max(days.map(\.bucket.stackedTokens).max() ?? 0, 1)
    }

    var hasData: Bool {
        days.contains { !$0.bucket.isEmpty }
    }

    var totalTokensInRange: PrismUsageTokenBucket {
        days.reduce(.zero) { $0.adding($1.bucket) }
    }

    init(
        daily: [String: PrismUsageTokenBucket],
        models: [String: PrismUsageTokenBucket],
        range: PrismUsageRange,
        today: Date = Date(),
        calendar: Calendar = .current
    ) {
        self.range = range
        let todayStart = calendar.startOfDay(for: today)

        var dayKeys: [String] = []
        if let count = range.dayCount {
            dayKeys = (0..<count).reversed().compactMap { offset in
                guard let date = calendar.date(byAdding: .day, value: -offset, to: todayStart) else { return nil }
                return PrismUsageHistoryStore.dayKey(for: date, calendar: calendar)
            }
        } else if let earliest = daily.keys.min() {
            var cursor = PrismUsageHistoryStore.date(fromDayKey: earliest, calendar: calendar) ?? todayStart
            var guardCount = 0
            while cursor <= todayStart, guardCount < 3_660 {
                dayKeys.append(PrismUsageHistoryStore.dayKey(for: cursor, calendar: calendar))
                guard let next = calendar.date(byAdding: .day, value: 1, to: cursor) else { break }
                cursor = next
                guardCount += 1
            }
        } else {
            dayKeys = [PrismUsageHistoryStore.dayKey(for: todayStart, calendar: calendar)]
        }
        if dayKeys.isEmpty {
            dayKeys = [PrismUsageHistoryStore.dayKey(for: todayStart, calendar: calendar)]
        }

        days = dayKeys.map { key in
            PrismUsageChartDay(day: key, bucket: daily[key] ?? .zero)
        }
        self.models = models
            .map { PrismUsageModelRow(model: $0.key, bucket: $0.value) }
            .filter { !$0.bucket.isEmpty || !$0.model.isEmpty }
            .sorted { lhs, rhs in
                if lhs.bucket.output != rhs.bucket.output { return lhs.bucket.output > rhs.bucket.output }
                if lhs.bucket.input != rhs.bucket.input { return lhs.bucket.input > rhs.bucket.input }
                return lhs.model.localizedCaseInsensitiveCompare(rhs.model) == .orderedAscending
            }
    }
}

/// Persists the deltas between cumulative usage snapshots, so the Usage screen
/// can draw a daily history even though Core only exposes per-session totals.
@MainActor
final class PrismUsageHistoryStore: ObservableObject {
    static let shared = PrismUsageHistoryStore()

    nonisolated static let storageKey = "prism.usage.history.v1"

    private struct Cursor: Codable, Equatable {
        var bucket: PrismUsageTokenBucket
        var model: String
    }

    private struct State: Codable {
        var daily: [String: PrismUsageTokenBucket] = [:]
        var models: [String: PrismUsageTokenBucket] = [:]
        var cursors: [String: Cursor] = [:]
    }

    @Published private(set) var daily: [String: PrismUsageTokenBucket]
    @Published private(set) var models: [String: PrismUsageTokenBucket]

    private var cursors: [String: Cursor]
    private let defaults: UserDefaults
    private let calendar: Calendar

    init(
        defaults: UserDefaults = .standard,
        calendar: Calendar = .current,
        storageKey: String = PrismUsageHistoryStore.storageKey
    ) {
        self.defaults = defaults
        self.calendar = calendar
        self.storageKey = storageKey
        let state = defaults.data(forKey: storageKey)
            .flatMap { try? JSONDecoder().decode(State.self, from: $0) }
            ?? State()
        self.daily = state.daily
        self.models = state.models
        self.cursors = state.cursors
    }

    private let storageKey: String

    /// Records the positive difference between this snapshot and the previous
    /// one for the same chat. Repeated refreshes with the same totals add
    /// nothing, so the chart never double-counts.
    func record(
        snapshot: PrismUsageSnapshot,
        sessionID: String,
        at date: Date = Date()
    ) {
        guard snapshot.available else { return }
        let current = PrismUsageTokenBucket.from(snapshot: snapshot)
        let previous = cursors[sessionID]?.bucket
        let delta = current.delta(from: previous)
        let model = snapshot.model.trimmingCharacters(in: .whitespacesAndNewlines)

        cursors[sessionID] = Cursor(
            bucket: current,
            model: model.isEmpty ? (cursors[sessionID]?.model ?? "") : model
        )
        guard !delta.isEmpty else {
            persist()
            return
        }

        let key = Self.dayKey(for: calendar.startOfDay(for: date), calendar: calendar)
        daily[key] = (daily[key] ?? .zero).adding(delta)
        let modelKey = model.isEmpty ? PrismUsageHistoryStore.unknownModelKey : model
        models[modelKey] = (models[modelKey] ?? .zero).adding(delta)
        persist()
    }

    func presentation(
        range: PrismUsageRange,
        today: Date = Date()
    ) -> PrismUsageChartPresentation {
        PrismUsageChartPresentation(
            daily: daily,
            models: models,
            range: range,
            today: today,
            calendar: calendar
        )
    }

    func reset() {
        daily = [:]
        models = [:]
        cursors = [:]
        defaults.removeObject(forKey: storageKey)
    }

    /// Model name used when Core reports an empty model id.
    nonisolated static let unknownModelKey = "—"

    nonisolated static func dayKey(for date: Date, calendar: Calendar = .current) -> String {
        let components = calendar.dateComponents([.year, .month, .day], from: date)
        return String(
            format: "%04d-%02d-%02d",
            components.year ?? 1970,
            components.month ?? 1,
            components.day ?? 1
        )
    }

    nonisolated static func date(fromDayKey key: String, calendar: Calendar = .current) -> Date? {
        let parts = key.split(separator: "-").compactMap { Int($0) }
        guard parts.count == 3 else { return nil }
        var components = DateComponents()
        components.year = parts[0]
        components.month = parts[1]
        components.day = parts[2]
        return calendar.date(from: components)
    }

    private func persist() {
        let state = State(daily: daily, models: models, cursors: cursors)
        guard let data = try? JSONEncoder().encode(state) else { return }
        defaults.set(data, forKey: storageKey)
    }
}

/// Shared number formatting for the chart captions and model table.
enum PrismUsageNumber {
    static func grouped(_ value: Int) -> String {
        PrismUsageCenterPresentation.grouped(value)
    }

    static func compact(_ value: Int) -> String {
        let number = max(0, value)
        if number >= 1_000_000 {
            let millions = Double(number) / 1_000_000
            return millions >= 10
                ? String(format: "%.0fM", millions)
                : String(format: "%.1fM", millions)
        }
        if number >= 1_000 {
            let thousands = Double(number) / 1_000
            return thousands >= 10
                ? String(format: "%.0fk", thousands)
                : String(format: "%.1fk", thousands)
        }
        return "\(number)"
    }
}
