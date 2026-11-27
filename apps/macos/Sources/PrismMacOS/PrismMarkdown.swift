import Foundation
import SwiftUI

/// Column alignment declared by a pipe table's delimiter row.
enum PrismMarkdownAlignment: String, Equatable, Sendable {
    case leading
    case center
    case trailing
}

enum PrismMarkdownBlock: Equatable {
    case heading(level: Int, text: String)
    case paragraph(String)
    case unorderedItem(String)
    case orderedItem(marker: String, text: String)
    case quote(String)
    case code(String)
    case table(header: [String], alignments: [PrismMarkdownAlignment], rows: [[String]])
    case divider
}

enum PrismMarkdownParser {
    static func parse(_ markdown: String) -> [PrismMarkdownBlock] {
        let normalized = markdown
            .replacingOccurrences(of: "\r\n", with: "\n")
            .replacingOccurrences(of: "\r", with: "\n")
        let lines = normalized.components(separatedBy: "\n")
        var blocks: [PrismMarkdownBlock] = []
        var paragraphLines: [String] = []
        var codeLines: [String] = []
        var activeFence: Character?
        var index = 0

        func flushParagraph() {
            guard !paragraphLines.isEmpty else { return }
            let text = paragraphLines.joined(separator: "\n")
                .trimmingCharacters(in: .whitespacesAndNewlines)
            if !text.isEmpty { blocks.append(.paragraph(text)) }
            paragraphLines.removeAll(keepingCapacity: true)
        }

        while index < lines.count {
            let line = lines[index]

            if let marker = activeFence {
                if closesFence(line, marker: marker) {
                    blocks.append(.code(codeLines.joined(separator: "\n")))
                    codeLines.removeAll(keepingCapacity: true)
                    activeFence = nil
                } else {
                    codeLines.append(line)
                }
                index += 1
                continue
            }

            if let marker = openingFence(in: line) {
                flushParagraph()
                activeFence = marker
                index += 1
                continue
            }

            if line.trimmingCharacters(in: .whitespaces).isEmpty {
                flushParagraph()
                index += 1
                continue
            }

            if let table = table(startingAt: index, lines: lines) {
                flushParagraph()
                blocks.append(.table(
                    header: table.header,
                    alignments: table.alignments,
                    rows: table.rows
                ))
                index = table.nextIndex
                continue
            }

            if let heading = heading(in: line) {
                flushParagraph()
                blocks.append(.heading(level: heading.level, text: heading.text))
                index += 1
                continue
            }
            if isDivider(line) {
                flushParagraph()
                blocks.append(.divider)
                index += 1
                continue
            }
            if let item = unorderedItem(in: line) {
                flushParagraph()
                blocks.append(.unorderedItem(item))
                index += 1
                continue
            }
            if let item = orderedItem(in: line) {
                flushParagraph()
                blocks.append(.orderedItem(marker: item.marker, text: item.text))
                index += 1
                continue
            }
            if let quote = quote(in: line) {
                flushParagraph()
                blocks.append(.quote(quote))
                index += 1
                continue
            }
            paragraphLines.append(line)
            index += 1
        }

        if activeFence != nil {
            blocks.append(.code(codeLines.joined(separator: "\n")))
        } else {
            flushParagraph()
        }
        return blocks
    }

    static func inline(_ markdown: String) throws -> AttributedString {
        var result = try AttributedString(
            markdown: markdown,
            options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace)
        )
        let linkedRanges = result.runs.compactMap { run in
            run.link == nil ? nil : run.range
        }
        for range in linkedRanges {
            result[range].link = nil
        }
        return result
    }

    // MARK: - Tables

    private struct ParsedTable {
        let header: [String]
        let alignments: [PrismMarkdownAlignment]
        let rows: [[String]]
        let nextIndex: Int
    }

    /// Recognises a GitHub-style pipe table: a header row, a delimiter row with
    /// optional alignment colons, then any number of body rows.
    private static func table(startingAt index: Int, lines: [String]) -> ParsedTable? {
        guard index + 1 < lines.count,
              let headerCells = splitRow(lines[index]),
              !headerCells.isEmpty,
              lines[index].contains("|"),
              let alignmentCells = splitRow(lines[index + 1]),
              alignmentCells.count == headerCells.count,
              lines[index + 1].contains("|") else { return nil }
        let alignments = alignmentCells.compactMap(alignment(from:))
        guard alignments.count == headerCells.count else { return nil }

        var rows: [[String]] = []
        var cursor = index + 2
        while cursor < lines.count {
            let candidate = lines[cursor]
            let trimmed = candidate.trimmingCharacters(in: .whitespaces)
            guard !trimmed.isEmpty,
                  trimmed.contains("|"),
                  heading(in: candidate) == nil,
                  !isDivider(candidate),
                  openingFence(in: candidate) == nil,
                  !isDelimiterRow(candidate) else { break }
            guard let cells = splitRow(candidate) else { break }
            rows.append(normalized(cells, to: headerCells.count))
            cursor += 1
        }
        return ParsedTable(
            header: headerCells,
            alignments: alignments,
            rows: rows,
            nextIndex: cursor
        )
    }

    private static func alignment(from cell: String) -> PrismMarkdownAlignment? {
        let trimmed = cell.trimmingCharacters(in: .whitespaces)
        guard !trimmed.isEmpty else { return nil }
        let leadingColon = trimmed.hasPrefix(":")
        let trailingColon = trimmed.hasSuffix(":")
        var dashes = trimmed
        if leadingColon { dashes.removeFirst() }
        if trailingColon, !dashes.isEmpty { dashes.removeLast() }
        guard !dashes.isEmpty, dashes.allSatisfy({ $0 == "-" }) else { return nil }
        if leadingColon && trailingColon { return .center }
        if trailingColon { return .trailing }
        return .leading
    }

    private static func isDelimiterRow(_ line: String) -> Bool {
        guard let cells = splitRow(line), !cells.isEmpty else { return false }
        return cells.allSatisfy { alignment(from: $0) != nil }
    }

    private static func normalized(_ cells: [String], to count: Int) -> [String] {
        if cells.count == count { return cells }
        if cells.count > count { return Array(cells.prefix(count)) }
        return cells + Array(repeating: "", count: count - cells.count)
    }

    /// Splits one table row on unescaped pipes. A leading/trailing pipe is
    /// optional; `\|` keeps a literal pipe inside a cell.
    static func splitRow(_ line: String) -> [String]? {
        var content = line.trimmingCharacters(in: .whitespaces)
        guard !content.isEmpty else { return nil }

        var cells: [String] = []
        var current = ""
        var escaped = false
        var sawPipe = false
        var hadOuterPipe = false
        if content.hasPrefix("|") {
            content.removeFirst()
            hadOuterPipe = true
        }
        if content.hasSuffix("|"), !content.hasSuffix("\\|") {
            content.removeLast()
            hadOuterPipe = true
        }
        for character in content {
            if escaped {
                if character == "\\" {
                    current.append("\\")
                } else if character == "|" {
                    current.append("|")
                } else {
                    current.append("\\")
                    current.append(character)
                }
                escaped = false
                continue
            }
            switch character {
            case "\\":
                escaped = true
            case "|":
                sawPipe = true
                cells.append(current.trimmingCharacters(in: .whitespaces))
                current = ""
            default:
                current.append(character)
            }
        }
        if escaped { current.append("\\") }
        guard sawPipe || hadOuterPipe else { return nil }
        cells.append(current.trimmingCharacters(in: .whitespaces))
        guard !cells.isEmpty, !(cells.count == 1 && cells[0].isEmpty) else { return nil }
        return cells
    }

    // MARK: - Inline blocks

    private static func leadingContent(_ line: String) -> (indent: Int, content: String) {
        let indent = line.prefix(while: { $0 == " " }).count
        return (indent, String(line.dropFirst(indent)))
    }

    private static func heading(in line: String) -> (level: Int, text: String)? {
        let (indent, content) = leadingContent(line)
        guard indent <= 3 else { return nil }
        let level = content.prefix(while: { $0 == "#" }).count
        guard (1...6).contains(level), content.dropFirst(level).first?.isWhitespace == true else { return nil }
        var text = String(content.dropFirst(level)).trimmingCharacters(in: .whitespaces)
        while text.last == "#" {
            text.removeLast()
            text = text.trimmingCharacters(in: .whitespaces)
        }
        return (level, text)
    }

    private static func unorderedItem(in line: String) -> String? {
        let (indent, content) = leadingContent(line)
        guard indent <= 3,
              let marker = content.first,
              ["-", "+", "*"].contains(marker),
              content.dropFirst().first?.isWhitespace == true else { return nil }
        return String(content.dropFirst()).trimmingCharacters(in: .whitespaces)
    }

    private static func orderedItem(in line: String) -> (marker: String, text: String)? {
        let (indent, content) = leadingContent(line)
        guard indent <= 3 else { return nil }
        let digits = content.prefix(while: { $0.isNumber })
        guard !digits.isEmpty else { return nil }
        let rest = content.dropFirst(digits.count)
        guard let punctuation = rest.first, punctuation == "." || punctuation == ")",
              rest.dropFirst().first?.isWhitespace == true else { return nil }
        return (String(digits) + String(punctuation), String(rest.dropFirst()).trimmingCharacters(in: .whitespaces))
    }

    private static func quote(in line: String) -> String? {
        let (indent, content) = leadingContent(line)
        guard indent <= 3, content.first == ">" else { return nil }
        return String(content.dropFirst()).trimmingCharacters(in: .whitespaces)
    }

    private static func isDivider(_ line: String) -> Bool {
        let candidate = line.filter { !$0.isWhitespace }
        guard candidate.count >= 3, let marker = candidate.first,
              marker == "-" || marker == "*" || marker == "_" else { return false }
        return candidate.allSatisfy { $0 == marker }
    }

    private static func openingFence(in line: String) -> Character? {
        let (indent, content) = leadingContent(line)
        guard indent <= 3, let marker = content.first, marker == "`" || marker == "~" else { return nil }
        return content.prefix(while: { $0 == marker }).count >= 3 ? marker : nil
    }

    private static func closesFence(_ line: String, marker: Character) -> Bool {
        let (indent, content) = leadingContent(line)
        guard indent <= 3 else { return false }
        let count = content.prefix(while: { $0 == marker }).count
        guard count >= 3 else { return false }
        return content.dropFirst(count).allSatisfy(\.isWhitespace)
    }
}

struct PrismMarkdownView: View {
    let source: String
    let fontSize: Double

    private var blocks: [PrismMarkdownBlock] { PrismMarkdownParser.parse(source) }

    var body: some View {
        VStack(alignment: .leading, spacing: 7) {
            ForEach(Array(blocks.enumerated()), id: \.offset) { entry in
                blockView(entry.element)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .textSelection(.enabled)
    }

    @ViewBuilder
    private func blockView(_ block: PrismMarkdownBlock) -> some View {
        switch block {
        case let .heading(level, text):
            Text(inlineText(text))
                .font(.system(size: fontSize * headingScale(level), weight: .semibold))
                .fixedSize(horizontal: false, vertical: true)
                .textSelection(.enabled)
        case let .paragraph(text):
            Text(inlineText(text))
                .font(.system(size: fontSize))
                .fixedSize(horizontal: false, vertical: true)
                .textSelection(.enabled)
        case let .unorderedItem(text):
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text("•").font(.system(size: fontSize, weight: .semibold)).foregroundStyle(.secondary)
                Text(inlineText(text))
                    .font(.system(size: fontSize))
                    .textSelection(.enabled)
            }
            .padding(.leading, 7)
            .fixedSize(horizontal: false, vertical: true)
        case let .orderedItem(marker, text):
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(marker).font(.system(size: fontSize, weight: .medium, design: .monospaced)).foregroundStyle(.secondary)
                Text(inlineText(text))
                    .font(.system(size: fontSize))
                    .textSelection(.enabled)
            }
            .padding(.leading, 7)
            .fixedSize(horizontal: false, vertical: true)
        case let .quote(text):
            HStack(alignment: .top, spacing: 9) {
                RoundedRectangle(cornerRadius: 1).fill(Color.white.opacity(0.24)).frame(width: 2)
                Text(inlineText(text))
                    .font(.system(size: fontSize))
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
            }
            .fixedSize(horizontal: false, vertical: true)
        case let .code(text):
            ScrollView(.horizontal) {
                Text(text)
                    .font(.system(size: max(10, fontSize - 1), design: .monospaced))
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(10)
            }
            .background(Color.white.opacity(0.045), in: RoundedRectangle(cornerRadius: 7))
            .overlay(RoundedRectangle(cornerRadius: 7).stroke(Color.white.opacity(0.08), lineWidth: 1))
        case let .table(header, alignments, rows):
            tableBlock(header: header, alignments: alignments, rows: rows)
        case .divider:
            Rectangle().fill(Color.white.opacity(0.12)).frame(height: 1).padding(.vertical, 3)
        }
    }

    private func tableBlock(
        header: [String],
        alignments: [PrismMarkdownAlignment],
        rows: [[String]]
    ) -> some View {
        ScrollView(.horizontal, showsIndicators: false) {
            Grid(alignment: .leading, horizontalSpacing: 0, verticalSpacing: 0) {
                GridRow {
                    ForEach(header.indices, id: \.self) { column in
                        tableCell(
                            header[column],
                            alignment: alignments[column],
                            isHeader: true
                        )
                        .gridColumnAlignment(columnAlignment(alignments[column]))
                    }
                }
                Rectangle()
                    .fill(Color.white.opacity(0.12))
                    .frame(height: 1)
                    .gridCellColumns(max(header.count, 1))
                ForEach(rows.indices, id: \.self) { rowIndex in
                    GridRow {
                        ForEach(header.indices, id: \.self) { column in
                            tableCell(
                                rows[rowIndex].indices.contains(column) ? rows[rowIndex][column] : "",
                                alignment: alignments[column],
                                isHeader: false
                            )
                        }
                    }
                    if rowIndex < rows.count - 1 {
                        Rectangle()
                            .fill(Color.white.opacity(0.07))
                            .frame(height: 1)
                            .gridCellColumns(max(header.count, 1))
                    }
                }
            }
            .background(Color.white.opacity(0.025), in: RoundedRectangle(cornerRadius: 7))
            .overlay(
                RoundedRectangle(cornerRadius: 7)
                    .stroke(Color.white.opacity(0.10), lineWidth: 1)
            )
            .clipShape(RoundedRectangle(cornerRadius: 7))
        }
        .textSelection(.enabled)
    }

    private func tableCell(_ text: String, alignment: PrismMarkdownAlignment, isHeader: Bool) -> some View {
        Text(inlineText(text))
            .font(.system(size: isHeader ? fontSize : max(10, fontSize - 0.5), weight: isHeader ? .semibold : .regular))
            .foregroundStyle(isHeader ? PrismColors.textStrong : PrismColors.text)
            .multilineTextAlignment(textAlignment(alignment))
            .fixedSize(horizontal: false, vertical: true)
            .textSelection(.enabled)
            .padding(.horizontal, 9)
            .padding(.vertical, 6)
            .frame(
                minWidth: isHeader ? 64 : 52,
                alignment: frameAlignment(alignment)
            )
            .background(isHeader ? Color.white.opacity(0.05) : Color.clear)
    }

    private func textAlignment(_ alignment: PrismMarkdownAlignment) -> TextAlignment {
        switch alignment {
        case .leading: return .leading
        case .center: return .center
        case .trailing: return .trailing
        }
    }

    private func frameAlignment(_ alignment: PrismMarkdownAlignment) -> Alignment {
        switch alignment {
        case .leading: return .leading
        case .center: return .center
        case .trailing: return .trailing
        }
    }

    private func columnAlignment(_ alignment: PrismMarkdownAlignment) -> HorizontalAlignment {
        switch alignment {
        case .leading: return .leading
        case .center: return .center
        case .trailing: return .trailing
        }
    }

    private func inlineText(_ value: String) -> AttributedString {
        (try? PrismMarkdownParser.inline(value)) ?? AttributedString(value)
    }

    private func headingScale(_ level: Int) -> Double {
        switch level {
        case 1: return 1.55
        case 2: return 1.35
        case 3: return 1.2
        case 4: return 1.1
        default: return 1.0
        }
    }
}
