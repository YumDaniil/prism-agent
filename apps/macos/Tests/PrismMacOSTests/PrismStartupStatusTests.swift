import XCTest
@testable import PrismMacOS

final class PrismStartupStatusTests: XCTestCase {
    private let fixedDate = Date(timeIntervalSince1970: 1_700_000_000)

    private func catalog(providerID: String = "deepseek", models: [String]) -> PrismModelCatalog {
        PrismModelCatalog(
            currentProvider: providerID,
            currentModel: models.first ?? "",
            providers: [
                PrismModelProvider(id: providerID, name: "DeepSeek", models: models, isCurrent: true)
            ]
        )
    }

    func testMissingKeyIsReportedBeforeModels() {
        let status = PrismStartupStatusEvaluator.evaluate(
            providerID: "deepseek",
            providerName: "DeepSeek",
            hasSavedKey: false,
            check: nil,
            catalog: catalog(models: ["deepseek-chat"]),
            checkedAt: fixedDate
        )

        XCTAssertEqual(status.keyState, .missing)
        XCTAssertEqual(status.modelState, .available(count: 1))
        XCTAssertFalse(status.isReady)
        XCTAssertTrue(status.summary(in: .russian).contains("Ключ не сохранён"))
        XCTAssertEqual(status.checkedAt, fixedDate)
    }

    func testSavedKeyWithLoadedModelsIsReady() {
        let status = PrismStartupStatusEvaluator.evaluate(
            providerID: "deepseek",
            providerName: "DeepSeek",
            hasSavedKey: true,
            check: nil,
            catalog: catalog(models: ["deepseek-chat", "deepseek-reasoner"]),
            checkedAt: fixedDate
        )

        XCTAssertEqual(status.keyState, .saved)
        XCTAssertEqual(status.modelState, .available(count: 2))
        XCTAssertTrue(status.isReady)
        XCTAssertTrue(status.summary(in: .russian).contains("моделей доступно: 2"))
        XCTAssertTrue(status.summary(in: .english).contains("2 models"))
    }

    func testVerifiedKeyKeepsCoreCheckResult() {
        let status = PrismStartupStatusEvaluator.evaluate(
            providerID: "deepseek",
            providerName: "DeepSeek",
            hasSavedKey: true,
            check: PrismProviderCheck(status: "ok", models: 7),
            catalog: catalog(models: ["deepseek-chat"]),
            checkedAt: fixedDate
        )

        XCTAssertEqual(status.keyState, .verified)
        XCTAssertTrue(status.isReady)
    }

    func testRejectedKeyIsInvalidAndNotReady() {
        let status = PrismStartupStatusEvaluator.evaluate(
            providerID: "deepseek",
            providerName: "DeepSeek",
            hasSavedKey: true,
            check: PrismProviderCheck(status: "invalid", models: 0),
            catalog: catalog(models: ["deepseek-chat"]),
            checkedAt: fixedDate
        )

        XCTAssertEqual(status.keyState, .invalid)
        XCTAssertFalse(status.isReady)
        XCTAssertTrue(status.summary(in: .russian).contains("не прошёл проверку"))
    }

    func testEmptyCatalogMeansModelsAreNotLoadedYet() {
        let status = PrismStartupStatusEvaluator.evaluate(
            providerID: "deepseek",
            providerName: "DeepSeek",
            hasSavedKey: true,
            check: nil,
            catalog: .empty,
            checkedAt: fixedDate
        )

        XCTAssertEqual(status.modelState, .unknown)
        XCTAssertFalse(status.isReady)
        XCTAssertTrue(status.summary(in: .english).contains("has not loaded"))
    }

    func testLoadedCatalogWithoutModelsIsEmpty() {
        let status = PrismStartupStatusEvaluator.evaluate(
            providerID: "deepseek",
            providerName: "DeepSeek",
            hasSavedKey: true,
            check: nil,
            catalog: catalog(models: []),
            checkedAt: fixedDate
        )

        XCTAssertEqual(status.modelState, .empty)
        XCTAssertFalse(status.isReady)
        XCTAssertTrue(status.summary(in: .russian).contains("доступных моделей нет"))
    }

    func testNoActiveProviderFallsBackToCatalogTotals() {
        let status = PrismStartupStatusEvaluator.evaluate(
            providerID: nil,
            providerName: nil,
            hasSavedKey: false,
            check: nil,
            catalog: catalog(models: ["a", "b", "c"]),
            checkedAt: fixedDate
        )

        XCTAssertEqual(status.modelState, .available(count: 3))
        XCTAssertFalse(status.isReady)
        XCTAssertNil(status.providerID)
    }
}
