import Foundation
import XCTest
@testable import PrismMacOS

final class PrismMarkdownTests: XCTestCase {
    func testParsesCommonMarkdownBlockStyles() {
        let blocks = PrismMarkdownParser.parse("""
        # Заголовок
        ## Подзаголовок

        **важно**
        - пункт
        1. шаг
        > цитата
        ```swift
        let value = 1
        ```
        """)

        XCTAssertEqual(blocks, [
            .heading(level: 1, text: "Заголовок"),
            .heading(level: 2, text: "Подзаголовок"),
            .paragraph("**важно**"),
            .unorderedItem("пункт"),
            .orderedItem(marker: "1.", text: "шаг"),
            .quote("цитата"),
            .code("let value = 1")
        ])
    }

    func testInlineMarkdownPreservesEmphasisAndDoesNotCreateClickableLinks() throws {
        let styled = try PrismMarkdownParser.inline(
            "**жирный** *курсив* ~~зачёркнутый~~ `код` [ссылка](https://example.invalid)"
        )
        let runs = Array(styled.runs)
        func run(for text: String) -> AttributedString.Runs.Run? {
            runs.first { String(styled[$0.range].characters) == text }
        }

        XCTAssertTrue(run(for: "жирный")?.inlinePresentationIntent?.contains(.stronglyEmphasized) == true)
        XCTAssertTrue(run(for: "курсив")?.inlinePresentationIntent?.contains(.emphasized) == true)
        XCTAssertTrue(run(for: "зачёркнутый")?.inlinePresentationIntent?.contains(.strikethrough) == true)
        XCTAssertTrue(run(for: "код")?.inlinePresentationIntent?.contains(.code) == true)
        let renderedText = String(styled.characters)
        XCTAssertTrue(renderedText.contains("ссылка"))
        let linkRuns = runs.filter { String(styled[$0.range].characters).contains("ссылка") }
        XCTAssertFalse(linkRuns.isEmpty)
        XCTAssertTrue(linkRuns.allSatisfy { $0.link == nil }, "Rendered assistant links must not bypass Prism's navigation approval path")
    }
}
