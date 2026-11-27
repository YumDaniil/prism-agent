import XCTest
@testable import PrismMacOS

@MainActor
final class PrismExportAndKeyCheckTests: XCTestCase {
    func testExportMarkdownIncludesRolesTextAndAttachments() {
        let messages = [
            PrismTranscriptMessage(role: "user", text: "Привет", timestamp: 1_700_000_000, attachmentNames: ["план.md"]),
            PrismTranscriptMessage(role: "assistant", text: "Ответ")
        ]

        let markdown = PrismChatExporter.markdown(title: "Тестовый чат", mode: "universal", messages: messages)

        XCTAssertTrue(markdown.contains("# Тестовый чат"))
        XCTAssertTrue(markdown.contains("## Вы"))
        XCTAssertTrue(markdown.contains("## Prism"))
        XCTAssertTrue(markdown.contains("Привет"))
        XCTAssertTrue(markdown.contains("Вложения: план.md"))
        XCTAssertTrue(markdown.contains("Режим: universal"))
    }

    func testExportFileNameIsSafe() {
        let name = PrismChatExporter.suggestedFileName(title: "Чат: тест/2026?")
        XCTAssertTrue(name.hasSuffix(".md"))
        XCTAssertFalse(name.contains("/"))
        XCTAssertFalse(name.contains(":"))
    }

#if PRISM_PRIVATE_BETA
    func testCheckKeyUsesDraftWithoutSavingIt() async {
        var checked: (String, String)?
        let store = InMemoryPrismProviderCredentialStore()
        let settings = PrivateBetaProviderSettingsModel(
            distribution: PrismDistributionConfiguration(channel: "private-beta", enabledPrivateBetaProviderIDs: ["openrouter"]),
            preferences: UserDefaults(suiteName: "PrismExportAndKeyCheckTests")!,
            credentialStore: store,
            checkProvider: { providerID, key in
                checked = (providerID, key)
                return PrismProviderCheck(status: "ok", models: 42)
            }
        )
        settings.apiKeyDrafts["openrouter"] = "sk-draft"

        await settings.checkKey(providerID: "openrouter")

        XCTAssertEqual(checked?.0, "openrouter")
        XCTAssertEqual(checked?.1, "sk-draft")
        XCTAssertEqual(settings.checkResults["openrouter"], PrismProviderCheck(status: "ok", models: 42))
        XCTAssertNil(try? store.loadAPIKey(for: "openrouter"))
        XCTAssertFalse(settings.hasSavedAPIKey(providerID: "openrouter"))
    }

    func testCheckKeyWithoutAnyKeyReportsMissingKey() async {
        let settings = PrivateBetaProviderSettingsModel(
            distribution: PrismDistributionConfiguration(channel: "private-beta", enabledPrivateBetaProviderIDs: ["openrouter"]),
            preferences: UserDefaults(suiteName: "PrismExportAndKeyCheckTests2")!,
            credentialStore: InMemoryPrismProviderCredentialStore(),
            checkProvider: { _, _ in
                XCTFail("the provider must not be contacted without a key")
                return nil
            }
        )

        await settings.checkKey(providerID: "openrouter")

        XCTAssertEqual(settings.checkResults["openrouter"], PrismProviderCheck(status: "no_key", models: 0))
    }
#endif
}
