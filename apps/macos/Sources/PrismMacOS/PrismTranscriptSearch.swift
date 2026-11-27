import Foundation
import SwiftUI

/// One occurrence of the query inside one transcript row.
/// `range` is a UTF-16 range, which is also what `AttributedString` highlighting
/// needs after mapping back through the original text.
struct PrismTranscriptSearchMatch: Equatable, Sendable {
    let messageIndex: Int
    let range: NSRange
}

enum PrismTranscriptSearch {
    /// The text a row actually shows. Terminal output lives in `context`, so the
    /// search covers it too and never reports a hit the user cannot see.
    static func displayText(for message: PrismTranscriptMessage) -> String {
        message.terminalCommand ?? message.text ?? message.context ?? ""
    }

    static func isVisible(_ message: PrismTranscriptMessage, showsToolMessages: Bool) -> Bool {
        showsToolMessages || !message.presentationKind.isToolActivity
    }

    static func matches(
        in messages: [PrismTranscriptMessage],
        query: String,
        showsToolMessages: Bool = true
    ) -> [PrismTranscriptSearchMatch] {
        let needle = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !needle.isEmpty else { return [] }
        var result: [PrismTranscriptSearchMatch] = []
        for (index, message) in messages.enumerated() {
            guard isVisible(message, showsToolMessages: showsToolMessages) else { continue }
            let text = displayText(for: message)
            guard !text.isEmpty else { continue }
            for range in ranges(in: text, query: needle) {
                result.append(PrismTranscriptSearchMatch(messageIndex: index, range: range))
            }
        }
        return result
    }

    /// Every case- and diacritic-insensitive occurrence of `query`.
    static func ranges(in text: String, query: String) -> [NSRange] {
        let needle = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !needle.isEmpty, !text.isEmpty else { return [] }
        let source = text as NSString
        var result: [NSRange] = []
        var searchRange = NSRange(location: 0, length: source.length)
        while searchRange.length > 0 {
            let found = source.range(
                of: needle,
                options: [.caseInsensitive, .diacriticInsensitive],
                range: searchRange
            )
            guard found.location != NSNotFound, found.length > 0 else { break }
            result.append(found)
            let nextLocation = found.location + max(found.length, 1)
            guard nextLocation < source.length else { break }
            searchRange = NSRange(location: nextLocation, length: source.length - nextLocation)
        }
        return result
    }

    static func matchCount(
        byMessageIndex matches: [PrismTranscriptSearchMatch]
    ) -> [Int: Int] {
        matches.reduce(into: [:]) { counts, match in
            counts[match.messageIndex, default: 0] += 1
        }
    }

    /// Index of the match inside `matches` for a given row, used to mark the
    /// active occurrence while the row still renders every occurrence.
    static func ordinal(
        in matches: [PrismTranscriptSearchMatch],
        messageIndex: Int,
        range: NSRange
    ) -> Int? {
        matches.firstIndex { $0.messageIndex == messageIndex && $0.range == range }
    }

    /// Wraps every occurrence in `text` with a readable highlight. The active
    /// occurrence is stronger so the eye lands on the match the counter points at.
    static func highlighted(
        _ text: String,
        matches: [NSRange],
        active: NSRange? = nil
    ) -> AttributedString {
        guard !matches.isEmpty else { return AttributedString(text) }
        let sorted = matches.sorted { $0.location < $1.location }
        var result = AttributedString()
        var cursor = 0
        let length = (text as NSString).length
        for range in sorted {
            guard range.location >= cursor, range.location + range.length <= length else { continue }
            if range.location > cursor {
                result += AttributedString(Substring((text as NSString).substring(with: NSRange(location: cursor, length: range.location - cursor))))
            }
            var piece = AttributedString(Substring((text as NSString).substring(with: range)))
            let style = highlightStyle(isActive: range == active)
            piece.backgroundColor = style.background
            if let foreground = style.foreground {
                piece.foregroundColor = foreground
            }
            if style.isEmphasized {
                piece.inlinePresentationIntent = .stronglyEmphasized
            }
            result += piece
            cursor = range.location + range.length
        }
        if cursor < length {
            result += AttributedString(Substring((text as NSString).substring(from: cursor)))
        }
        return result
    }

    /// Visual difference between "a match" and "the match the arrows move to".
    ///
    /// The old pair (orange 0.55 vs yellow 0.30) read as one colour on a dark
    /// card, so every hit looked active. The active hit is now a solid fill with
    /// inverted text plus emphasis, the others stay a soft tint.
    struct HighlightStyle: Equatable {
        let background: Color
        let foreground: Color?
        let isEmphasized: Bool
    }

    static func highlightStyle(isActive: Bool) -> HighlightStyle {
        isActive
            ? HighlightStyle(background: Color(prismHex: "#F08A24"), foreground: Color(prismHex: "#141414"), isEmphasized: true)
            : HighlightStyle(background: Color.yellow.opacity(0.24), foreground: nil, isEmphasized: false)
    }

    /// A short window around the match, used to show where a hit sits inside a
    /// rendered Markdown answer where in-place highlighting is not possible.
    static func excerpt(
        _ text: String,
        around range: NSRange,
        context: Int = 36
    ) -> (text: String, range: NSRange)? {
        let source = text as NSString
        guard range.location != NSNotFound,
              range.length > 0,
              range.location + range.length <= source.length else { return nil }
        let start = max(0, range.location - context)
        let end = min(source.length, range.location + range.length + context)
        var snippet = source.substring(with: NSRange(location: start, length: end - start))
        var location = range.location - start
        if start > 0 {
            snippet = "…" + snippet
            location += 1
        }
        if end < source.length {
            snippet += "…"
        }
        // Newlines are flattened for the single-line excerpt; the replacement is
        // one character for one character, so the match offsets stay valid.
        snippet = snippet.replacingOccurrences(of: "\n", with: " ")
        return (snippet, NSRange(location: location, length: range.length))
    }

    /// Moves the active match forward/backward with wrap-around.
    static func advancedIndex(_ current: Int, count: Int, forward: Bool) -> Int? {
        guard count > 0 else { return nil }
        if forward { return (current + 1) % count }
        return (current - 1 + count) % count
    }
}
