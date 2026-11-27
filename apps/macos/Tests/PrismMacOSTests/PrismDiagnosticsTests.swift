import XCTest
@testable import PrismMacOS

@MainActor
final class PrismDiagnosticsTests: XCTestCase {
    func testCatalogExplainsCommonFailures() {
        XCTAssertEqual(PrismErrorCatalog.describe("HTTP 429: Rate limit exceeded").title, "Превышен лимит запросов")
        XCTAssertEqual(PrismErrorCatalog.describe("403 Access denied by security policy").title, "Сервер отклонил запрос")
        XCTAssertEqual(PrismErrorCatalog.describe("Connection timed out").title, "Сервер не ответил вовремя")
        XCTAssertEqual(PrismErrorCatalog.describe("state.db is not writable").title, "Система запретила доступ к файлам")
        XCTAssertEqual(PrismErrorCatalog.describe("совсем непонятный текст").title, "Неизвестная ошибка")
    }

    func testStoreKeepsNewestEntriesWithinLimit() {
        let suite = "PrismDiagnosticsTests.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let store = PrismDiagnosticsStore(preferences: defaults)
        let entries = (0..<205).map { index in
            PrismDiagnosticEntry(
                id: UUID(),
                date: Date(timeIntervalSince1970: Double(index)),
                chatTitle: "Чат \(index)",
                rawMessage: "429",
                plainTitle: "Превышен лимит запросов",
                plainHint: ""
            )
        }

        store.save(entries)
        let loaded = store.load()

        XCTAssertEqual(loaded.count, PrismDiagnosticsStore.limit)
        XCTAssertEqual(loaded.last?.chatTitle, "Чат 204")
        XCTAssertEqual(loaded.first?.chatTitle, "Чат 5")
    }

    func testPeriodFilterKeepsRecentEntries() {
        let now = Date()
        let entries = [
            PrismDiagnosticEntry(id: UUID(), date: now, chatTitle: "Сейчас", rawMessage: "x", plainTitle: "x", plainHint: ""),
            PrismDiagnosticEntry(id: UUID(), date: now.addingTimeInterval(-2 * 24 * 60 * 60), chatTitle: "Два дня", rawMessage: "x", plainTitle: "x", plainHint: "")
        ]

        XCTAssertEqual(PrismDiagnosticsStore.filter(entries, period: .day, now: now).count, 1)
        XCTAssertEqual(PrismDiagnosticsStore.filter(entries, period: .week, now: now).count, 2)
        XCTAssertEqual(PrismDiagnosticsStore.filter(entries, period: .all, now: now).count, 2)
    }

    func testModelRecordsErrorWithChatTitleAndTime() async {
        let service = PrismCoreServiceClient { _ in [:] }
        let suite = "PrismDiagnosticsModelTests.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let model = PrismAppModel(service: service, preferences: defaults, isUIPreview: true)

        model.recordDiagnostic("HTTP 401 Unauthorized")

        XCTAssertEqual(model.diagnostics.count, 1)
        XCTAssertEqual(model.diagnostics.first?.plainTitle, "Ключ не принят")
        XCTAssertEqual(model.diagnostics.first?.chatTitle, model.selectedSession?.title)
        XCTAssertNotNil(model.diagnostics.first?.date)

        model.clearDiagnostics()
        XCTAssertTrue(model.diagnostics.isEmpty)
    }

    // MARK: - Provider activation diagnostics

    private func makeStore() -> (PrismDiagnosticsStore, UserDefaults, String) {
        let suite = "PrismActivationDiagnosticsTests.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suite)!
        return (PrismDiagnosticsStore(preferences: defaults), defaults, suite)
    }

    func testActivationFailureRecordStoresStageProviderDurationAndStartupError() {
        let (store, defaults, suite) = makeStore()
        defer { defaults.removePersistentDomain(forName: suite) }
        let failure = PrismProviderActivationFailure(
            stage: .coreRestart,
            providerID: "commandcode",
            providerName: "CommandCode",
            reason: "Prism Core не стал готов за 12.0 с: readiness timeout",
            startupError: "Process exited with code 78",
            durationSeconds: 12.4,
            stageTimings: "остановка 1.2 с, запуск 0.1 с, готовность 12.1 с"
        )

        let entry = store.record(failure.diagnosticRecord(chatTitle: "Рабочий чат"))

        XCTAssertEqual(entry.stage, "core-restart")
        XCTAssertEqual(entry.providerID, "commandcode")
        XCTAssertEqual(entry.providerName, "CommandCode")
        XCTAssertEqual(entry.durationSeconds, 12.4)
        XCTAssertEqual(entry.startupError, "Process exited with code 78")
        XCTAssertEqual(entry.plainTitle, "Не удалось выбрать провайдера CommandCode")
        XCTAssertTrue(entry.rawMessage.contains("core-restart"))
        XCTAssertTrue(entry.rawMessage.contains("CommandCode"))
        XCTAssertTrue(entry.rawMessage.contains("12.4"))
        XCTAssertTrue(entry.rawMessage.contains("готовность 12.1 с"))
        XCTAssertEqual(entry.chatTitle, "Рабочий чат")

        let persisted = store.load()
        XCTAssertEqual(persisted.count, 1)
        XCTAssertEqual(persisted.first?.stage, "core-restart")
        XCTAssertEqual(persisted.first?.providerID, "commandcode")
    }

    func testActivationFailureRecordNeverContainsTheAPIKey() {
        let (store, defaults, suite) = makeStore()
        defer { defaults.removePersistentDomain(forName: suite) }
        let key = "sk-live-9f8e7d6c5b4a3210SECRETKEY"
        let failure = PrismProviderActivationFailure(
            stage: .coreReconnect,
            providerID: "commandcode",
            providerName: "CommandCode",
            reason: "HTTP 401 for Authorization: Bearer \(key); api_key=\(key); raw \(key)",
            startupError: "Core rejected \(key) during startup",
            durationSeconds: 1.5
        )

        let entry = store.record(failure.diagnosticRecord(chatTitle: "Чат с ключом \(key)"))

        let stored = [
            entry.rawMessage,
            entry.plainTitle,
            entry.plainHint,
            entry.chatTitle,
            entry.startupError ?? "",
            entry.providerID ?? "",
            entry.providerName ?? ""
        ].joined(separator: "\n")
        XCTAssertFalse(stored.contains(key))
        XCTAssertFalse(store.load().map(\.rawMessage).joined().contains(key))
        XCTAssertTrue(stored.contains(PrismDiagnosticRedaction.placeholder))
    }

    func testModelRecordsActivationFailureWithStageAndProvider() {
        let service = PrismCoreServiceClient { _ in [:] }
        let suite = "PrismActivationModelTests.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let model = PrismAppModel(service: service, preferences: defaults, isUIPreview: true)

        model.recordProviderActivationFailure(PrismProviderActivationFailure(
            stage: .capabilities,
            providerID: "commandcode",
            providerName: "CommandCode",
            reason: "Prism Core вернул пустой список возможностей Universal.",
            startupError: nil,
            durationSeconds: 0.8
        ))

        XCTAssertEqual(model.diagnostics.count, 1)
        XCTAssertEqual(model.diagnostics.first?.stage, "capabilities")
        XCTAssertEqual(model.diagnostics.first?.providerID, "commandcode")
        XCTAssertEqual(model.diagnostics.first?.plainTitle, "Не удалось выбрать провайдера CommandCode")
    }

    func testRestartBudgetStaysBounded() {
        XCTAssertLessThanOrEqual(PrismGatewayRestartTimings.defaultStopTimeout, 2)
        XCTAssertLessThanOrEqual(PrismGatewayRestartTimings.defaultReadinessTimeout, 12)
        let worstCase = PrismGatewayRestartTimings.defaultStopTimeout
            + PrismGatewayRestartTimings.defaultReadinessTimeout
        XCTAssertLessThanOrEqual(worstCase, 15, "The restart must not reproduce the old ~50 s pause")
    }

    func testRedactionLeavesOrdinaryTextUntouched() {
        let text = "Prism Core вернул пустой список возможностей Universal (commandcode)."
        XCTAssertEqual(PrismDiagnosticRedaction.redact(text), text)
        let identifier = "session 7c9e6679-7425-40de-944b-e07fc1f90ae7 failed"
        XCTAssertEqual(PrismDiagnosticRedaction.redact(identifier), identifier)
    }
}
