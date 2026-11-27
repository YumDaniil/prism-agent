import AppKit
import SwiftUI
import XCTest
@testable import PrismMacOS

@MainActor
final class PrismMessageTextSelectionTests: XCTestCase {
    private var style: PrismMessageTextStyle {
        PrismMessageTextStyle(fontSize: 13)
    }

    private func font(
        in attributed: NSAttributedString,
        at substring: String
    ) throws -> NSFont {
        let range = (attributed.string as NSString).range(of: substring)
        XCTAssertNotEqual(range.location, NSNotFound, "\(substring) should be rendered")
        return try XCTUnwrap(attributed.attribute(.font, at: range.location, effectiveRange: nil) as? NSFont)
    }

    // MARK: - System text view

    func testMessageBodyUsesASelectableNonEditableTextView() {
        let textView = PrismSelectableMessageTextFactory.makeTextView()
        XCTAssertTrue(textView.isSelectable, "The system text system must own mouse selection")
        XCTAssertFalse(textView.isEditable)
        XCTAssertFalse(textView.drawsBackground)
        XCTAssertEqual(textView.textContainer?.lineFragmentPadding, 0)
        XCTAssertEqual(textView.textContainerInset, .zero)
        XCTAssertTrue(textView.isVerticallyResizable)
        XCTAssertFalse(textView.isHorizontallyResizable)
    }

    func testMessageBodyKeepsTextSelectionAvailable() {
        let textView = PrismSelectableMessageTextFactory.makeTextView()
        let rendered = PrismMessageTextRenderer.markdown(
            "First paragraph with **bold** text.\n\nSecond paragraph.",
            style: style
        )
        textView.textStorage?.setAttributedString(rendered)
        textView.setSelectedRange(NSRange(location: 0, length: 5))
        XCTAssertEqual((textView.string as NSString).substring(with: textView.selectedRange()), "First")
    }

    func testSizeThatFitsMeasuresAMultilineMessage() throws {
        let textView = PrismSelectableMessageTextFactory.makeTextView()
        let long = String(
            repeating: "Prism renders this sentence so the native text view can wrap it. ",
            count: 8
        )
        textView.textStorage?.setAttributedString(
            PrismMessageTextRenderer.plain(long, style: style)
        )
        let height = try XCTUnwrap(PrismMessageTextSizing.height(for: 320, in: textView))
        XCTAssertGreaterThan(height, 40)

        let oneLine = PrismSelectableMessageTextFactory.makeTextView()
        oneLine.textStorage?.setAttributedString(
            PrismMessageTextRenderer.plain("one line", style: style)
        )
        let singleHeight = try XCTUnwrap(PrismMessageTextSizing.height(for: 320, in: oneLine))
        XCTAssertGreaterThan(height, singleHeight)
        XCTAssertNil(PrismMessageTextSizing.height(for: 0, in: textView))
    }

    // MARK: - Plain messages

    func testPlainTextKeepsEveryCharacterAndLineBreak() {
        let source = "Строка один\nСтрока два — с тире и эмодзи 🚀"
        let rendered = PrismMessageTextRenderer.plain(source, style: style)
        XCTAssertEqual(rendered.string, source)
        let color = rendered.attribute(.foregroundColor, at: 0, effectiveRange: nil) as? NSColor
        XCTAssertNotNil(color)
    }

    func testPlainTextHighlightsSearchRangesAndTheActiveMatch() throws {
        let source = "alpha beta alpha gamma"
        let alpha = PrismMessageTextRenderer.ranges(of: "alpha", in: source)
        XCTAssertEqual(alpha.count, 2)

        let rendered = PrismMessageTextRenderer.plain(
            source,
            style: style,
            highlights: alpha,
            activeHighlight: alpha[1]
        )
        let firstColor = try XCTUnwrap(
            rendered.attribute(.backgroundColor, at: alpha[0].location, effectiveRange: nil) as? NSColor
        )
        let secondColor = try XCTUnwrap(
            rendered.attribute(.backgroundColor, at: alpha[1].location, effectiveRange: nil) as? NSColor
        )
        XCTAssertNotEqual(firstColor, secondColor)
        XCTAssertNil(rendered.attribute(.backgroundColor, at: 5, effectiveRange: nil))
    }

    // MARK: - Markdown messages

    func testMarkdownKeepsInlineEmphasisAsRealFonts() throws {
        let rendered = PrismMessageTextRenderer.markdown(
            "plain **bold** *italic* `code`",
            style: style
        )
        XCTAssertEqual(rendered.string, "plain bold italic code")
        XCTAssertTrue(
            try font(in: rendered, at: "bold").fontDescriptor.symbolicTraits.contains(.bold)
        )
        XCTAssertTrue(
            try font(in: rendered, at: "italic").fontDescriptor.symbolicTraits.contains(.italic)
        )
        let code = try font(in: rendered, at: "code")
        XCTAssertTrue(
            code.fontDescriptor.symbolicTraits.contains(.monoSpace),
            "inline code keeps its monospaced face"
        )
    }

    func testMarkdownHeadingsAreLargerThanBodyText() throws {
        let rendered = PrismMessageTextRenderer.markdown(
            "# Title\n\nBody",
            style: style
        )
        let title = try font(in: rendered, at: "Title")
        let body = try font(in: rendered, at: "Body")
        XCTAssertGreaterThan(title.pointSize, body.pointSize)
        XCTAssertTrue(title.fontDescriptor.symbolicTraits.contains(.bold))
    }

    func testMarkdownListsQuotesAndCodeBlocksRenderTheirText() {
        let source = """
        - first item
        - second item

        1. numbered

        > quoted line

        ```
        let value = 42
        ```
        """
        let rendered = PrismMessageTextRenderer.markdown(source, style: style)
        XCTAssertTrue(rendered.string.contains("•\tfirst item"))
        XCTAssertTrue(rendered.string.contains("1.\tnumbered"))
        XCTAssertTrue(rendered.string.contains("│ quoted line"))
        XCTAssertTrue(rendered.string.contains("let value = 42"))
    }

    func testMarkdownTableKeepsHeaderAndRows() {
        let source = """
        | Name | Value |
        | --- | --- |
        | alpha | 1 |
        | beta | 22 |
        """
        let rendered = PrismMessageTextRenderer.markdown(source, style: style)
        XCTAssertTrue(rendered.string.contains("Name"))
        XCTAssertTrue(rendered.string.contains("Value"))
        XCTAssertTrue(rendered.string.contains("alpha"))
        XCTAssertTrue(rendered.string.contains("22"))
    }

    func testMarkdownSearchQueryIsHighlightedAfterMarkersAreStripped() {
        let rendered = PrismMessageTextRenderer.markdown(
            "A **bold** answer about alpha and alpha.",
            style: style,
            highlightQuery: "alpha"
        )
        let ranges = PrismMessageTextRenderer.ranges(of: "alpha", in: rendered.string)
        XCTAssertEqual(ranges.count, 2)
        for range in ranges {
            XCTAssertNotNil(rendered.attribute(.backgroundColor, at: range.location, effectiveRange: nil))
        }
    }

    func testSwiftUILayoutGivesTheMessageANonZeroHeight() throws {
        let view = PrismSelectableMessageText(
            text: "# Heading\n\nA paragraph long enough to wrap when SwiftUI proposes a narrow column.",
            format: .markdown,
            fontSize: 13
        )
        .frame(width: 360)
        let host = NSHostingView(rootView: view)
        host.frame = NSRect(x: 0, y: 0, width: 360, height: 400)
        host.layoutSubtreeIfNeeded()

        func firstTextView(in view: NSView) -> NSTextView? {
            if let textView = view as? NSTextView { return textView }
            for subview in view.subviews {
                if let found = firstTextView(in: subview) { return found }
            }
            return nil
        }

        let textView = try XCTUnwrap(firstTextView(in: host), "SwiftUI must host the native message view")
        XCTAssertGreaterThan(textView.frame.height, 20, "The wrapped message needs a real height")
        XCTAssertTrue(textView.string.contains("Heading"))

    }

    func testMessageBodyActuallyDrawsItsText() throws {
        let textView = PrismSelectableMessageTextFactory.makeTextView()
        textView.textStorage?.setAttributedString(
            PrismMessageTextRenderer.markdown(
                "# Report\n\nA paragraph with **bold** text and a list:\n\n- first\n- second",
                style: style
            )
        )
        let width: CGFloat = 460
        let height = try XCTUnwrap(PrismMessageTextSizing.height(for: width, in: textView))
        textView.setFrameSize(NSSize(width: width, height: height))
        textView.layoutSubtreeIfNeeded()

        let rep = try XCTUnwrap(textView.bitmapImageRepForCachingDisplay(in: textView.bounds))
        textView.cacheDisplay(in: textView.bounds, to: rep)
        let png = try XCTUnwrap(rep.representation(using: .png, properties: [:]))

        let bitmap = try XCTUnwrap(NSBitmapImageRep(data: png))
        var inked = 0
        for y in stride(from: 0, to: bitmap.pixelsHigh, by: 2) {
            for x in stride(from: 0, to: bitmap.pixelsWide, by: 2) {
                if let color = bitmap.colorAt(x: x, y: y), color.alphaComponent > 0.1 {
                    inked += 1
                }
            }
        }
        XCTAssertGreaterThan(inked, 100, "The message must paint visible glyphs, not an empty box")
    }

    // MARK: - Wiring

    func testTranscriptUsesTheNativeSelectableViewForBothRoles() throws {
        let views = try String(
            contentsOf: sourceDirectory.appendingPathComponent("Views.swift"),
            encoding: .utf8
        )
        XCTAssertTrue(views.contains("PrismSelectableMessageText("))
        XCTAssertTrue(views.contains("format: .markdown"))
        XCTAssertTrue(views.contains("format: .plain"))
        XCTAssertFalse(
            views.contains("PrismMarkdownView(source: text"),
            "Assistant answers must go through the native text view"
        )
    }

    func testSelectableTextIsNotWrappedInASwiftUIButton() throws {
        let views = try String(
            contentsOf: sourceDirectory.appendingPathComponent("Views.swift"),
            encoding: .utf8
        )
        // A Button around the message body would swallow the drag before
        // NSTextView sees it; the transcript must keep the view free-standing.
        XCTAssertFalse(views.contains("Button {\n                                            PrismSelectableMessageText"))
    }

    private var sourceDirectory: URL {
        URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .appendingPathComponent("Sources/PrismMacOS")
    }
}
