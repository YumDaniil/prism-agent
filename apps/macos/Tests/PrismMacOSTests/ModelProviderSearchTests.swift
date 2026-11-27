import XCTest
@testable import PrismMacOS

final class ModelProviderSearchTests: XCTestCase {
    private let providers = [
        PrismModelProvider(id: "openai", name: "OpenAI", models: ["gpt-6-luna", "gpt-4.1"], isCurrent: true),
        PrismModelProvider(id: "anthropic", name: "Anthropic", models: ["claude-sonnet", "claude-haiku"])
    ]

    func testModelQueryKeepsOnlyMatchingModelsAndTheirProvider() {
        let result = PrismModelProviderSearch.filter(providers, query: "SONNET")

        XCTAssertEqual(result, [
            PrismModelProvider(id: "anthropic", name: "Anthropic", models: ["claude-sonnet"])
        ])
    }

    func testProviderQueryKeepsEveryModelFromThatProvider() {
        let result = PrismModelProviderSearch.filter(providers, query: "open")

        XCTAssertEqual(result, [providers[0]])
    }

    func testBlankQueryReturnsUnfilteredProviders() {
        XCTAssertEqual(PrismModelProviderSearch.filter(providers, query: "  \n"), providers)
    }
}
