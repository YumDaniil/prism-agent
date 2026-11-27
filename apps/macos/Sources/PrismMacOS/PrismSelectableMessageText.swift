import AppKit
import SwiftUI

/// Colors and type scale for one transcript message.
struct PrismMessageTextStyle {
    var fontSize: CGFloat
    var textColor: NSColor = PrismThemePalette.resolution(PrismThemePalette.text)
    var strongColor: NSColor = PrismThemePalette.resolution(PrismThemePalette.textStrong)
    var secondaryColor: NSColor = PrismThemePalette.resolution(PrismThemePalette.muted)
    var dimColor: NSColor = PrismThemePalette.resolution(PrismThemePalette.dim)
    var accentColor: NSColor = PrismThemePalette.resolution(PrismThemePalette.neutralAccent)
    var codeBackground: NSColor = PrismThemePalette.resolution(PrismThemePalette.surfaceRaised)

    var baseFont: NSFont { .systemFont(ofSize: fontSize) }
}

/// Turns a transcript message into one attributed string.
///
/// The message is rendered by a single `NSTextView` instead of a stack of
/// SwiftUI `Text` views, so the system text system owns mouse selection and a
/// drag can select across paragraphs, list items and code blocks.
enum PrismMessageTextRenderer {
    private static let inlineIntentKey = NSAttributedString.Key("NSInlinePresentationIntent")

    // MARK: - Public rendering

    static func plain(
        _ text: String,
        style: PrismMessageTextStyle,
        highlights: [NSRange] = [],
        activeHighlight: NSRange? = nil
    ) -> NSAttributedString {
        let result = NSMutableAttributedString(
            string: text,
            attributes: baseAttributes(style: style, color: style.textColor)
        )
        applyHighlights(
            to: result,
            ranges: highlights,
            active: activeHighlight,
            style: style
        )
        return result
    }

    static func markdown(
        _ source: String,
        style: PrismMessageTextStyle,
        highlightQuery: String = ""
    ) -> NSAttributedString {
        let blocks = PrismMarkdownParser.parse(source)
        let result = NSMutableAttributedString()
        for (index, block) in blocks.enumerated() {
            if index > 0 {
                result.append(NSAttributedString(
                    string: "\n",
                    attributes: baseAttributes(style: style, color: style.textColor)
                ))
            }
            result.append(render(block, style: style))
        }
        if result.length == 0 {
            result.append(NSAttributedString(
                string: source,
                attributes: baseAttributes(style: style, color: style.textColor)
            ))
        }
        if !highlightQuery.isEmpty {
            applyHighlights(
                to: result,
                ranges: ranges(of: highlightQuery, in: result.string),
                active: nil,
                style: style
            )
        }
        return result
    }

    /// Case-insensitive ranges for in-conversation search. The rendered text
    /// has markdown markers stripped, so the ranges are recomputed here instead
    /// of being reused from the source string.
    static func ranges(of query: String, in text: String) -> [NSRange] {
        guard !query.isEmpty else { return [] }
        let source = text as NSString
        var ranges: [NSRange] = []
        var cursor = 0
        while cursor < source.length {
            let found = source.range(
                of: query,
                options: [.caseInsensitive],
                range: NSRange(location: cursor, length: source.length - cursor)
            )
            guard found.location != NSNotFound else { break }
            ranges.append(found)
            cursor = NSMaxRange(found)
        }
        return ranges
    }

    // MARK: - Blocks

    private static func render(
        _ block: PrismMarkdownBlock,
        style: PrismMessageTextStyle
    ) -> NSAttributedString {
        switch block {
        case let .heading(level, text):
            var attributes = baseAttributes(style: style, color: style.strongColor)
            attributes[.font] = NSFont.systemFont(
                ofSize: style.fontSize * headingScale(level),
                weight: .semibold
            )
            attributes[.paragraphStyle] = paragraphStyle(
                paragraphSpacing: 6,
                paragraphSpacingBefore: 6
            )
            let line = NSMutableAttributedString(
                attributedString: inline(text, style: style)
            )
            line.addAttributes(attributes, range: NSRange(location: 0, length: line.length))
            return line

        case let .paragraph(text):
            let line = NSMutableAttributedString(
                attributedString: inline(text, style: style)
            )
            line.addAttribute(
                .paragraphStyle,
                value: paragraphStyle(),
                range: NSRange(location: 0, length: line.length)
            )
            return line

        case let .unorderedItem(text):
            return listLine(
                marker: "•\t",
                text: text,
                style: style,
                headIndent: 18
            )

        case let .orderedItem(marker, text):
            return listLine(
                marker: "\(marker)\t",
                text: text,
                style: style,
                headIndent: 22
            )

        case let .quote(text):
            let line = NSMutableAttributedString(
                string: "│ ",
                attributes: baseAttributes(style: style, color: style.dimColor)
            )
            let body = NSMutableAttributedString(
                attributedString: inline(text, style: style)
            )
            body.addAttribute(
                .foregroundColor,
                value: style.secondaryColor,
                range: NSRange(location: 0, length: body.length)
            )
            line.append(body)
            line.addAttribute(
                .paragraphStyle,
                value: paragraphStyle(headIndent: 10, firstLineHeadIndent: 0),
                range: NSRange(location: 0, length: line.length)
            )
            return line

        case let .code(text):
            let codeFont = NSFont.monospacedSystemFont(
                ofSize: max(10, style.fontSize - 1),
                weight: .regular
            )
            let line = NSMutableAttributedString(
                string: text.isEmpty ? " " : text,
                attributes: [
                    .font: codeFont,
                    .foregroundColor: style.textColor,
                    .backgroundColor: style.codeBackground,
                    .paragraphStyle: paragraphStyle(
                        lineSpacing: 1,
                        paragraphSpacing: 8,
                        headIndent: 10,
                        firstLineHeadIndent: 10
                    )
                ]
            )
            return line

        case let .table(header, alignments, rows):
            return table(
                header: header,
                alignments: alignments,
                rows: rows,
                style: style
            )

        case .divider:
            return NSAttributedString(
                string: "────────────────────────",
                attributes: [
                    .font: style.baseFont,
                    .foregroundColor: style.dimColor,
                    .paragraphStyle: paragraphStyle(paragraphSpacing: 6)
                ]
            )
        }
    }

    private static func listLine(
        marker: String,
        text: String,
        style: PrismMessageTextStyle,
        headIndent: CGFloat
    ) -> NSAttributedString {
        let line = NSMutableAttributedString(
            string: marker,
            attributes: baseAttributes(style: style, color: style.secondaryColor)
        )
        line.append(inline(text, style: style))
        line.addAttribute(
            .paragraphStyle,
            value: paragraphStyle(
                lineSpacing: 2,
                paragraphSpacing: 3,
                headIndent: headIndent,
                firstLineHeadIndent: 0
            ),
            range: NSRange(location: 0, length: line.length)
        )
        return line
    }

    private static func table(
        header: [String],
        alignments: [PrismMarkdownAlignment],
        rows: [[String]],
        style: PrismMessageTextStyle
    ) -> NSAttributedString {
        let normalizedRows = rows.map { row in
            header.indices.map { column in
                row.indices.contains(column) ? row[column] : ""
            }
        }
        let widths = header.indices.map { column in
            max(
                header[column].count,
                normalizedRows.map { $0[column].count }.max() ?? 0
            )
        }

        func cell(_ value: String, column: Int, alignment: PrismMarkdownAlignment) -> String {
            let width = widths[column]
            let padding = max(0, width - value.count)
            switch alignment {
            case .leading:
                return value + String(repeating: " ", count: padding)
            case .trailing:
                return String(repeating: " ", count: padding) + value
            case .center:
                let left = padding / 2
                let right = padding - left
                return String(repeating: " ", count: left) + value
                    + String(repeating: " ", count: right)
            }
        }

        func line(_ cells: [String]) -> String {
            cells.enumerated()
                .map { cell($0.element, column: $0.offset, alignment: alignments[$0.offset]) }
                .joined(separator: "  ")
        }

        let codeFont = NSFont.monospacedSystemFont(
            ofSize: max(10, style.fontSize - 1),
            weight: .regular
        )
        let tableStyle = paragraphStyle(lineSpacing: 1, paragraphSpacing: 1)
        let result = NSMutableAttributedString()
        let headerLine = NSAttributedString(
            string: line(header),
            attributes: [
                .font: NSFontManager.shared.convert(codeFont, toHaveTrait: .boldFontMask),
                .foregroundColor: style.strongColor,
                .paragraphStyle: tableStyle
            ]
        )
        result.append(headerLine)
        result.append(NSAttributedString(
            string: "\n" + String(repeating: "─", count: max(1, headerLine.length))
                + "\n",
            attributes: [
                .font: codeFont,
                .foregroundColor: style.dimColor,
                .paragraphStyle: tableStyle
            ]
        ))
        for (index, row) in normalizedRows.enumerated() {
            result.append(NSAttributedString(
                string: line(row),
                attributes: [
                    .font: codeFont,
                    .foregroundColor: style.textColor,
                    .paragraphStyle: tableStyle
                ]
            ))
            if index < normalizedRows.count - 1 {
                result.append(NSAttributedString(
                    string: "\n",
                    attributes: [
                        .font: codeFont,
                        .foregroundColor: style.textColor,
                        .paragraphStyle: tableStyle
                    ]
                ))
            }
        }
        return result
    }

    // MARK: - Inline markdown

    private static func inline(
        _ markdown: String,
        style: PrismMessageTextStyle
    ) -> NSAttributedString {
        let parsed = (try? AttributedString(
            markdown: markdown,
            options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace)
        )) ?? AttributedString(markdown)
        let result = NSMutableAttributedString(attributedString: NSAttributedString(parsed))
        let fullRange = NSRange(location: 0, length: result.length)
        result.addAttributes(
            baseAttributes(style: style, color: style.textColor),
            range: fullRange
        )
        result.removeAttribute(.link, range: fullRange)
        result.enumerateAttribute(inlineIntentKey, in: fullRange) { value, range, _ in
            guard let rawValue = (value as? NSNumber)?.uintValue, rawValue != 0 else { return }
            var font = style.baseFont
            if rawValue & 4 != 0 {
                font = NSFont.monospacedSystemFont(
                    ofSize: max(10, style.fontSize - 1),
                    weight: .regular
                )
            }
            var traits: NSFontTraitMask = []
            if rawValue & 1 != 0 { traits.insert(.italicFontMask) }
            if rawValue & 2 != 0 { traits.insert(.boldFontMask) }
            if !traits.isEmpty {
                font = NSFontManager.shared.convert(font, toHaveTrait: traits)
            }
            result.addAttribute(.font, value: font, range: range)
            if rawValue & 4 != 0 {
                result.addAttribute(.backgroundColor, value: style.codeBackground, range: range)
            }
            if rawValue & 8 != 0 {
                result.addAttribute(
                    .strikethroughStyle,
                    value: NSUnderlineStyle.single.rawValue,
                    range: range
                )
            }
        }
        return result
    }

    // MARK: - Helpers

    private static func baseAttributes(
        style: PrismMessageTextStyle,
        color: NSColor
    ) -> [NSAttributedString.Key: Any] {
        [
            .font: style.baseFont,
            .foregroundColor: color,
            .paragraphStyle: paragraphStyle()
        ]
    }

    private static func paragraphStyle(
        lineSpacing: CGFloat = 3,
        paragraphSpacing: CGFloat = 6,
        paragraphSpacingBefore: CGFloat = 0,
        headIndent: CGFloat = 0,
        firstLineHeadIndent: CGFloat = 0
    ) -> NSParagraphStyle {
        let paragraph = NSMutableParagraphStyle()
        paragraph.lineSpacing = lineSpacing
        paragraph.paragraphSpacing = paragraphSpacing
        paragraph.paragraphSpacingBefore = paragraphSpacingBefore
        paragraph.headIndent = headIndent
        paragraph.firstLineHeadIndent = firstLineHeadIndent
        if headIndent > 0 {
            paragraph.tabStops = [NSTextTab(textAlignment: .left, location: headIndent)]
        }
        return paragraph
    }

    private static func applyHighlights(
        to string: NSMutableAttributedString,
        ranges: [NSRange],
        active: NSRange?,
        style: PrismMessageTextStyle
    ) {
        for range in ranges where range.location != NSNotFound
            && NSMaxRange(range) <= string.length {
            string.addAttribute(
                .backgroundColor,
                value: style.accentColor.withAlphaComponent(0.18),
                range: range
            )
        }
        if let active, active.location != NSNotFound, NSMaxRange(active) <= string.length {
            string.addAttribute(
                .backgroundColor,
                value: style.accentColor.withAlphaComponent(0.38),
                range: active
            )
        }
    }

    private static func headingScale(_ level: Int) -> Double {
        switch level {
        case 1: return 1.55
        case 2: return 1.35
        case 3: return 1.2
        case 4: return 1.1
        default: return 1.0
        }
    }
}

/// Measures a message without a SwiftUI layout pass.
enum PrismMessageTextSizing {
    /// Pure TextKit measurement: an off-screen text view may not have a frame
    /// or a layout manager yet, so the height is measured against a temporary
    /// container of the proposed width.
    static func height(for width: CGFloat, text: NSAttributedString) -> CGFloat? {
        guard width.isFinite, width > 0, text.length > 0 else { return nil }
        let storage = NSTextStorage(attributedString: text)
        let container = NSTextContainer(size: NSSize(width: width, height: .greatestFiniteMagnitude))
        container.lineFragmentPadding = 0
        let manager = NSLayoutManager()
        manager.addTextContainer(container)
        storage.addLayoutManager(manager)
        manager.ensureLayout(for: container)
        return ceil(manager.usedRect(for: container).height) + 1
    }

    static func height(for width: CGFloat, in textView: NSTextView) -> CGFloat? {
        guard let storage = textView.textStorage else { return nil }
        return height(for: width, text: storage)
    }
}

/// A read-only message view that reports its wrapped height as its intrinsic
/// size, so SwiftUI can size it even before the first width proposal.
final class PrismMessageNSTextView: NSTextView {
    override var intrinsicContentSize: NSSize {
        let width = bounds.width > 0 ? bounds.width : 320
        guard let storage = textStorage,
              let height = PrismMessageTextSizing.height(for: width, text: storage) else {
            return NSSize(width: NSView.noIntrinsicMetric, height: 0)
        }
        return NSSize(width: NSView.noIntrinsicMetric, height: height)
    }
}

/// Builds the AppKit text view used for every transcript message.
///
/// Kept separate from the representable so tests can assert the system
/// selection contract without rendering a window.
enum PrismSelectableMessageTextFactory {
    static func makeTextView() -> NSTextView {
        let textView = PrismMessageNSTextView(usingTextLayoutManager: false)
        textView.isEditable = false
        textView.isSelectable = true
        textView.drawsBackground = false
        textView.isRichText = true
        textView.importsGraphics = false
        textView.usesFontPanel = false
        textView.textContainerInset = .zero
        textView.textContainer?.lineFragmentPadding = 0
        textView.textContainer?.widthTracksTextView = true
        textView.isVerticallyResizable = true
        textView.isHorizontallyResizable = false
        textView.autoresizingMask = [.width]
        textView.isAutomaticQuoteSubstitutionEnabled = false
        textView.isAutomaticDashSubstitutionEnabled = false
        textView.isAutomaticDataDetectionEnabled = false
        textView.isAutomaticLinkDetectionEnabled = false
        textView.isAutomaticTextReplacementEnabled = false
        textView.isAutomaticSpellingCorrectionEnabled = false
        textView.isContinuousSpellCheckingEnabled = false
        textView.isGrammarCheckingEnabled = false
        textView.setContentHuggingPriority(.defaultLow, for: .horizontal)
        textView.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        return textView
    }
}

/// Selectable message body backed by AppKit's text system.
///
/// SwiftUI's per-`Text` selection cannot span the many `Text` views a markdown
/// answer is made of, and the transcript used to lose mouse drags between
/// paragraphs. One `NSTextView` per message gives selection, ⌘C, the system
/// context menu and accessibility back to AppKit.
struct PrismSelectableMessageText: NSViewRepresentable {
    enum Format {
        case plain
        case markdown
    }

    let text: String
    var format: Format = .plain
    let fontSize: CGFloat
    var accent: Color = PrismDefaultAccent.color
    /// Ranges into `text` for the transcript search. Used for plain messages,
    /// whose source and rendered text are identical.
    var highlights: [NSRange] = []
    var activeHighlight: NSRange? = nil
    /// Query for markdown messages; ranges are recomputed on the rendered text
    /// because markdown markers are stripped.
    var highlightQuery: String = ""

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeNSView(context: Context) -> NSTextView {
        PrismSelectableMessageTextFactory.makeTextView()
    }

    func updateNSView(_ textView: NSTextView, context: Context) {
        let signature = "\(format)|\(fontSize)|\(text)|\(highlightQuery)|\(highlights)|\(String(describing: activeHighlight))|\(String(describing: accent))"
        guard signature != context.coordinator.lastSignature else { return }
        context.coordinator.lastSignature = signature

        let style = PrismMessageTextStyle(
            fontSize: fontSize,
            accentColor: NSColor(accent)
        )
        let rendered: NSAttributedString
        switch format {
        case .plain:
            rendered = PrismMessageTextRenderer.plain(
                text,
                style: style,
                highlights: highlights,
                activeHighlight: activeHighlight
            )
        case .markdown:
            rendered = PrismMessageTextRenderer.markdown(
                text,
                style: style,
                highlightQuery: highlightQuery
            )
        }

        let previousSelection = textView.selectedRange()
        textView.textStorage?.setAttributedString(rendered)
        if previousSelection.location <= rendered.length {
            let available = rendered.length - previousSelection.location
            textView.setSelectedRange(NSRange(
                location: previousSelection.location,
                length: min(previousSelection.length, available)
            ))
        }
        textView.invalidateIntrinsicContentSize()
    }

    func sizeThatFits(
        _ proposal: ProposedViewSize,
        nsView: NSTextView,
        context: Context
    ) -> CGSize? {
        let width = proposal.width ?? nsView.frame.width
        guard width.isFinite, width > 0 else { return nil }
        guard let height = PrismMessageTextSizing.height(for: width, in: nsView) else { return nil }
        return CGSize(width: width, height: height)
    }

    final class Coordinator {
        var lastSignature: String?
    }
}
