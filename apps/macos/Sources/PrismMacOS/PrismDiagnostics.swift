import AppKit
import Foundation

/// One recorded failure, tied to the chat that was open when it happened.
///
/// Activation failures carry the diagnostic fields below so the "Диагностика"
/// section can show the exact stage, the provider, how long it took, and the
/// Core process startup text. All values are redacted before they are stored.
struct PrismDiagnosticEntry: Codable, Identifiable, Equatable {
    let id: UUID
    let date: Date
    let chatTitle: String
    let rawMessage: String
    let plainTitle: String
    let plainHint: String
    var stage: String? = nil
    var providerID: String? = nil
    var providerName: String? = nil
    var durationSeconds: Double? = nil
    var startupError: String? = nil
}

/// Plain-language explanation for the failure texts Prism can surface.
struct PrismErrorKind: Identifiable, Equatable {
    let id: String
    let title: String
    let hint: String
    let matches: [String]
}

enum PrismErrorCatalog {
    static let all: [PrismErrorKind] = [
        PrismErrorKind(
            id: "unauthorized",
            title: "Ключ не принят",
            hint: "Сервер не принял ключ доступа. Проверьте ключ в разделе «Провайдеры».",
            matches: ["401", "unauthorized", "invalid api key", "incorrect api key"]
        ),
        PrismErrorKind(
            id: "forbidden",
            title: "Сервер отклонил запрос",
            hint: "Доступ заблокирован: часто это ограничение по стране или сети. Попробуйте другое подключение или VPN.",
            matches: ["403", "forbidden", "access denied", "security policy", "blocked"]
        ),
        PrismErrorKind(
            id: "not_found",
            title: "Адрес или модель не найдены",
            hint: "Проверьте название модели и адрес сервера провайдера.",
            matches: ["404", "not found", "no such model", "unknown model"]
        ),
        PrismErrorKind(
            id: "rate_limit",
            title: "Превышен лимит запросов",
            hint: "Сервер ограничил частоту или суточный лимит. Подождите или смените модель.",
            matches: ["429", "rate limit", "too many requests", "quota"]
        ),
        PrismErrorKind(
            id: "server_error",
            title: "Сбой на стороне провайдера",
            hint: "Сервер провайдера временно не работает. Повторите позже или выберите другую модель.",
            matches: ["500", "502", "503", "504", "internal server error", "bad gateway", "service unavailable"]
        ),
        PrismErrorKind(
            id: "timeout",
            title: "Сервер не ответил вовремя",
            hint: "Проверьте подключение к сети и повторите запрос.",
            matches: ["timeout", "timed out", "gateway timeout"]
        ),
        PrismErrorKind(
            id: "network",
            title: "Нет связи с сервером",
            hint: "Похоже, интернет недоступен или адрес сервера не отвечает.",
            matches: ["network", "offline", "not connected", "connection refused", "connection reset", "dns"]
        ),
        PrismErrorKind(
            id: "missing_key",
            title: "Нет ключа доступа",
            hint: "Для выбранного провайдера не сохранён ключ. Добавьте его в разделе «Провайдеры».",
            matches: ["no app-owned credential", "no api key", "key required", "no_key"]
        ),
        PrismErrorKind(
            id: "keychain",
            title: "Не удалось сохранить ключ",
            hint: "Система не дала записать ключ в связку ключей. Попробуйте ещё раз.",
            matches: ["keychain", "storageFailed", "secitem"]
        ),
        PrismErrorKind(
            id: "core",
            title: "Prism Core не запустился",
            hint: "Внутренний движок приложения не стартовал. Перезапустите приложение.",
            matches: ["prism core", "gateway", "did not start", "not running", "readiness"]
        ),
        PrismErrorKind(
            id: "file_access",
            title: "Система запретила доступ к файлам",
            hint: "Приложению не разрешено читать или записывать свои файлы. Перенесите его в /Applications или разрешите доступ в настройках системы.",
            matches: ["not writable", "operation not permitted", "permission denied", "read-only"]
        ),
        PrismErrorKind(
            id: "catalog",
            title: "Список моделей недоступен",
            hint: "Сервер не вернул список моделей. Проверьте ключ и связь с провайдером.",
            matches: ["catalog", "model list", "models unavailable"]
        )
    ]

    static func kind(for message: String) -> PrismErrorKind? {
        let normalized = message.lowercased()
        return all.first { kind in
            kind.matches.contains { normalized.contains($0) }
        }
    }

    static func describe(_ message: String) -> (title: String, hint: String) {
        guard let kind = kind(for: message) else {
            return ("Неизвестная ошибка", "Точную причину определить не удалось. Попробуйте повторить запрос.")
        }
        return (kind.title, kind.hint)
    }
}

enum PrismDiagnosticsPeriod: String, CaseIterable, Identifiable {
    case all
    case day
    case week

    var id: String { rawValue }
}

final class PrismDiagnosticsStore {
    static let preferenceKey = "prism.diagnostics.entries"
    static let limit = 200

    private let preferences: UserDefaults
    private let encoder = JSONEncoder()
    private let decoder = JSONDecoder()

    init(preferences: UserDefaults = .standard) {
        self.preferences = preferences
    }

    func load() -> [PrismDiagnosticEntry] {
        guard let data = preferences.data(forKey: Self.preferenceKey),
              let entries = try? decoder.decode([PrismDiagnosticEntry].self, from: data) else {
            return []
        }
        return entries
    }

    func save(_ entries: [PrismDiagnosticEntry]) {
        let trimmed = Array(entries.suffix(Self.limit))
        guard let data = try? encoder.encode(trimmed) else { return }
        preferences.set(data, forKey: Self.preferenceKey)
    }

    func clear() {
        preferences.removeObject(forKey: Self.preferenceKey)
    }

    /// Append one detailed failure record, redacted, and persist it.
    ///
    /// This is the single entry point used by provider activation failures so
    /// every branch stores the same fields: stage, provider, duration, and the
    /// Core `startupError` text.
    @discardableResult
    func record(_ record: PrismDiagnosticRecord, now: Date = Date()) -> PrismDiagnosticEntry {
        let entry = PrismDiagnosticEntry(
            id: UUID(),
            date: now,
            chatTitle: PrismDiagnosticRedaction.redact(record.chatTitle),
            rawMessage: PrismDiagnosticRedaction.redact(record.message),
            plainTitle: PrismDiagnosticRedaction.redact(record.plainTitle),
            plainHint: PrismDiagnosticRedaction.redact(record.plainHint),
            stage: record.stage,
            providerID: record.providerID.map(PrismDiagnosticRedaction.redact),
            providerName: record.providerName.map(PrismDiagnosticRedaction.redact),
            durationSeconds: record.durationSeconds,
            startupError: record.startupError.map(PrismDiagnosticRedaction.redact)
        )
        var entries = load()
        entries.append(entry)
        save(entries)
        return entry
    }

    static func filter(_ entries: [PrismDiagnosticEntry], period: PrismDiagnosticsPeriod, now: Date = Date()) -> [PrismDiagnosticEntry] {
        switch period {
        case .all:
            return entries
        case .day:
            let threshold = now.addingTimeInterval(-24 * 60 * 60)
            return entries.filter { $0.date >= threshold }
        case .week:
            let threshold = now.addingTimeInterval(-7 * 24 * 60 * 60)
            return entries.filter { $0.date >= threshold }
        }
    }
}

enum PrismDiagnosticsCheckIdentifier: String, CaseIterable, Identifiable, Sendable {
    case core
    case dataFolder
    case providerKey

    var id: String { rawValue }

    func title(in language: AppLanguage) -> String {
        switch self {
        case .core:
            return language.localized(russian: "Prism Core", english: "Prism Core")
        case .dataFolder:
            return language.localized(russian: "Папка данных", english: "Data folder")
        case .providerKey:
            return language.localized(russian: "Ключ активного провайдера", english: "Active provider key")
        }
    }
}

enum PrismDiagnosticsCheckState: String, Equatable, Sendable {
    case passed
    case failed
    case skipped

    func title(in language: AppLanguage) -> String {
        switch self {
        case .passed:
            return language.localized(russian: "В порядке", english: "Passed")
        case .failed:
            return language.localized(russian: "Ошибка", english: "Failed")
        case .skipped:
            return language.localized(russian: "Пропущено", english: "Skipped")
        }
    }
}

struct PrismDiagnosticsCheckResult: Identifiable, Equatable, Sendable {
    let id: PrismDiagnosticsCheckIdentifier
    let state: PrismDiagnosticsCheckState
    let detail: String

    init(id: PrismDiagnosticsCheckIdentifier, state: PrismDiagnosticsCheckState, detail: String) {
        self.id = id
        self.state = state
        self.detail = detail
    }
}

struct PrismDiagnosticsCheckReport: Equatable, Sendable {
    let createdAt: Date
    let results: [PrismDiagnosticsCheckResult]

    init(createdAt: Date = Date(), results: [PrismDiagnosticsCheckResult]) {
        self.createdAt = createdAt
        self.results = results
    }

    var passedCount: Int { results.filter { $0.state == .passed }.count }
}

enum PrismDiagnosticsReportRenderer {
    static func text(
        _ report: PrismDiagnosticsCheckReport,
        language: AppLanguage,
        formatter: DateFormatter = stampFormatter
    ) -> String {
        var lines: [String] = []
        lines.append(language.localized(russian: "Проверка Prism: ", english: "Prism check: ") + formatter.string(from: report.createdAt))
        lines.append("")
        for result in report.results {
            lines.append(
                result.id.title(in: language)
                    + ": "
                    + result.state.title(in: language)
                    + " — "
                    + result.detail
            )
        }
        lines.append("")
        lines.append(
            language.localized(russian: "Пройдено проверок: ", english: "Checks passed: ")
                + "\(report.passedCount) / \(report.results.count)"
        )
        return lines.joined(separator: "\n")
    }

    static func copyToPasteboard(
        _ report: PrismDiagnosticsCheckReport,
        language: AppLanguage,
        pasteboard: NSPasteboard = .general
    ) {
        pasteboard.clearContents()
        pasteboard.setString(text(report, language: language), forType: .string)
    }

    private static let stampFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "ru_RU")
        formatter.dateFormat = "dd.MM.yyyy HH:mm:ss"
        return formatter
    }()
}


/// A diagnostic entry before redaction and persistence.
struct PrismDiagnosticRecord: Equatable {
    var chatTitle: String = "—"
    var message: String
    var plainTitle: String
    var plainHint: String = ""
    var stage: String? = nil
    var providerID: String? = nil
    var providerName: String? = nil
    var durationSeconds: Double? = nil
    var startupError: String? = nil
}

/// Removes API keys and bearer tokens from anything written to diagnostics or logs.
///
/// Prism never passes a key into a diagnostic record, but error text can echo a
/// request header or an environment line, so every stored value is scrubbed.
enum PrismDiagnosticRedaction {
    static let placeholder = "<скрыто>"

    private static let rules: [(pattern: String, template: String)] = [
        (#"(?i)\b(?:sk|pk|rk)-[A-Za-z0-9._\-]{6,}"#, placeholder),
        (#"(?i)(bearer\s+)[A-Za-z0-9._\-]{6,}"#, "$1" + placeholder),
        (#"(?i)((?:api[_-]?key|access[_-]?token|auth[_-]?token|token|secret|password|authorization)\s*[:=]\s*["']?)[A-Za-z0-9._\-]{6,}"#, "$1" + placeholder),
        (#"(?<![A-Za-z0-9])[A-Za-z0-9_\-]{40,}(?![A-Za-z0-9])"#, placeholder)
    ]

    static func redact(_ text: String) -> String {
        guard !text.isEmpty else { return text }
        var result = text
        for rule in rules {
            guard let expression = try? NSRegularExpression(pattern: rule.pattern) else { continue }
            let range = NSRange(result.startIndex..<result.endIndex, in: result)
            result = expression.stringByReplacingMatches(
                in: result,
                range: range,
                withTemplate: rule.template
            )
        }
        return result
    }
}

/// The step of a provider switch that failed.
enum PrismProviderActivationStage: String, CaseIterable, Sendable {
    case credentialStorage = "credential-storage"
    case coreRestart = "core-restart"
    case coreReconnect = "core-reconnect"
    case capabilities = "capabilities"
    case keyVerification = "key-verification"
    case modelCatalog = "model-catalog"

    func title(in language: AppLanguage) -> String {
        switch self {
        case .credentialStorage:
            return language.localized(russian: "Связка ключей", english: "Keychain")
        case .coreRestart:
            return language.localized(russian: "Перезапуск Prism Core", english: "Prism Core restart")
        case .coreReconnect:
            return language.localized(russian: "Повторное подключение к Prism Core", english: "Prism Core reconnect")
        case .capabilities:
            return language.localized(russian: "Возможности Prism Core", english: "Prism Core capabilities")
        case .keyVerification:
            return language.localized(russian: "Проверка ключа", english: "Key check")
        case .modelCatalog:
            return language.localized(russian: "Каталог моделей", english: "Model catalog")
        }
    }

    static func displayTitle(forRawValue rawValue: String, language: AppLanguage) -> String? {
        guard let stage = PrismProviderActivationStage(rawValue: rawValue) else { return nil }
        return stage.title(in: language)
    }
}

/// A staged failure that carries the timing and the Core startup text.
protocol PrismActivationStageError: Error {
    var activationStage: PrismProviderActivationStage { get }
    var activationDuration: TimeInterval { get }
    var activationStartupError: String? { get }
    var activationStageTimings: String? { get }
}

extension PrismActivationStageError {
    var activationStageTimings: String? { nil }
}

/// One failed provider switch: who, where, why, how long, and what Core said.
struct PrismProviderActivationFailure: Equatable, Sendable {
    let stage: PrismProviderActivationStage
    let providerID: String
    let providerName: String
    let reason: String
    let startupError: String?
    let durationSeconds: TimeInterval
    var stageTimings: String? = nil

    var plainTitle: String {
        "Не удалось выбрать провайдера \(providerName)"
    }

    var plainHint: String {
        "Прежний выбор провайдера восстановлен. Подробности записаны в журнал Prism Core "
            + "и в раздел «Диагностика»."
    }

    var message: String {
        var parts: [String] = []
        parts.append("Сбой активации провайдера \(providerName) (идентификатор: \(providerID)).")
        parts.append("Этап: \(stage.rawValue) — \(stage.title(in: .russian)).")
        parts.append("Причина: \(reason)")
        parts.append("Длительность этапа: \(Self.format(durationSeconds)) с.")
        if let stageTimings {
            parts.append("Длительности этапов перезапуска Core: \(stageTimings).")
        }
        parts.append("Ошибка запуска Prism Core: \(startupErrorText ?? "нет")")
        return parts.joined(separator: " ")
    }

    var startupErrorText: String? {
        guard let startupError else { return nil }
        let trimmed = startupError.trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty ? nil : trimmed
    }

    /// One line for `<runtimeHome>/logs/core.log`, written by the app itself.
    var journalLine: String {
        "provider activation failed | stage=\(stage.rawValue) | provider=\(providerID) "
            + "| duration=\(Self.format(durationSeconds))s "
            + "| stage_timings=\(stageTimings ?? "none") "
            + "| reason=\(reason) "
            + "| core_startup_error=\(startupErrorText ?? "none")"
    }

    func diagnosticRecord(chatTitle: String) -> PrismDiagnosticRecord {
        PrismDiagnosticRecord(
            chatTitle: chatTitle,
            message: message,
            plainTitle: plainTitle,
            plainHint: plainHint,
            stage: stage.rawValue,
            providerID: providerID,
            providerName: providerName,
            durationSeconds: durationSeconds,
            startupError: startupErrorText
        )
    }

    static func format(_ seconds: TimeInterval) -> String {
        String(format: "%.1f", max(0, seconds))
    }
}

/// An error raised by any stage of a provider switch.
struct PrismProviderStageFailure: Error, CustomStringConvertible, PrismActivationStageError, Equatable {
    let stage: PrismProviderActivationStage
    let reason: String
    let startupError: String?
    let durationSeconds: TimeInterval
    var stageTimings: String? = nil

    var description: String { reason }
    var activationStage: PrismProviderActivationStage { stage }
    var activationDuration: TimeInterval { durationSeconds }
    var activationStartupError: String? { startupError }
    var activationStageTimings: String? { stageTimings }
}

/// Measured stages of one Core restart.
struct PrismGatewayRestartTimings: Equatable, Sendable {
    /// Graceful window before SIGKILL. The Core drains cron/housekeeping for up
    /// to 65 s on SIGTERM; Prism does not wait for that drain.
    static let defaultStopTimeout: TimeInterval = 2
    /// The Core is ready in ~2–6 s on this machine; 12 s leaves headroom without
    /// reproducing the old 45 s (90 × 0.5 s) wait.
    static let defaultReadinessTimeout: TimeInterval = 12

    let stop: TimeInterval
    let start: TimeInterval
    let readiness: TimeInterval

    var total: TimeInterval { stop + start + readiness }

    /// Human-readable per-stage durations for journals and diagnostics.
    var summary: String {
        "остановка \(PrismProviderActivationFailure.format(stop)) с, "
            + "запуск \(PrismProviderActivationFailure.format(start)) с, "
            + "готовность \(PrismProviderActivationFailure.format(readiness)) с"
    }
}

