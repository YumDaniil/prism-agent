import AppKit
import CoreText
import Foundation
import UniformTypeIdentifiers

enum PrismDocumentParagraphStyle: Equatable, Sendable {
    case title
    case subtitle
    case heading
    case body
}

struct PrismDocumentParagraph: Equatable, Sendable {
    let text: String
    let style: PrismDocumentParagraphStyle

    init(_ text: String, style: PrismDocumentParagraphStyle = .body) {
        self.text = text
        self.style = style
    }
}

enum PrismResponseExportFormat: String, CaseIterable, Identifiable, Sendable {
    case pdf
    case docx

    var id: String { rawValue }

    var fileExtension: String { rawValue }

    var contentType: UTType {
        switch self {
        case .pdf: return .pdf
        case .docx: return UTType(filenameExtension: "docx") ?? .data
        }
    }

    func title(in language: AppLanguage) -> String {
        switch self {
        case .pdf: return "PDF"
        case .docx: return "DOCX"
        }
    }

    func actionTitle(in language: AppLanguage) -> String {
        language.localized(
            russian: "Экспорт ответа в \(title(in: language))",
            english: "Export answer as \(title(in: language))"
        )
    }
}

enum PrismResponseExport {
    static func roleTitle(_ role: String, language: AppLanguage) -> String {
        switch role.lowercased() {
        case "user": return language.localized(russian: "Вы", english: "You")
        case "assistant": return "Prism"
        case "tool": return language.localized(russian: "Инструмент", english: "Tool")
        case "system": return language.localized(russian: "Система", english: "System")
        default: return language.localized(russian: "Сообщение", english: "Message")
        }
    }

    static func answerBody(_ message: PrismTranscriptMessage) -> String {
        let text = (message.text ?? message.context ?? message.terminalCommand ?? "")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        return text
    }

    /// Paragraphs for one answer, with the chat title as the document heading.
    static func paragraphs(
        chatTitle: String,
        message: PrismTranscriptMessage,
        language: AppLanguage,
        exportedAt: Date = Date()
    ) -> [PrismDocumentParagraph] {
        var paragraphs: [PrismDocumentParagraph] = [
            PrismDocumentParagraph(chatTitle, style: .title)
        ]
        let stamp = exportDateFormatter.string(from: exportedAt)
        paragraphs.append(PrismDocumentParagraph(
            language.localized(russian: "Ответ Prism · \(stamp)", english: "Prism answer · \(stamp)"),
            style: .subtitle
        ))
        paragraphs.append(PrismDocumentParagraph(
            language.localized(russian: "Роль: ", english: "Role: ") + roleTitle(message.role, language: language),
            style: .subtitle
        ))
        for line in answerBody(message).components(separatedBy: .newlines) {
            paragraphs.append(PrismDocumentParagraph(line.isEmpty ? " " : line))
        }
        if !message.attachmentNames.isEmpty {
            paragraphs.append(PrismDocumentParagraph(
                language.localized(russian: "Вложения: ", english: "Attachments: ")
                    + message.attachmentNames.joined(separator: ", "),
                style: .subtitle
            ))
        }
        return paragraphs
    }

    static func suggestedFileName(chatTitle: String, format: PrismResponseExportFormat) -> String {
        let allowed = CharacterSet.alphanumerics.union(CharacterSet(charactersIn: " -_"))
        let cleaned = String(chatTitle.unicodeScalars.map { allowed.contains($0) ? Character($0) : "-" })
            .trimmingCharacters(in: .whitespacesAndNewlines)
        let base = cleaned.isEmpty ? "Prism" : cleaned
        return "\(base.prefix(70)) — ответ.\(format.fileExtension)"
    }

    @MainActor
    static func presentSavePanel(
        data: Data,
        suggestedName: String,
        format: PrismResponseExportFormat,
        title: String? = nil
    ) {
        let panel = NSSavePanel()
        panel.title = title ?? "Экспорт ответа"
        panel.nameFieldStringValue = suggestedName
        panel.allowedContentTypes = [format.contentType]
        panel.canCreateDirectories = true
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            try data.write(to: url, options: .atomic)
        } catch {
            let alert = NSAlert()
            alert.messageText = "Не удалось сохранить файл"
            alert.informativeText = error.localizedDescription
            alert.alertStyle = .warning
            alert.runModal()
        }
    }

    private static let exportDateFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "ru_RU")
        formatter.dateFormat = "dd.MM.yyyy HH:mm"
        return formatter
    }()
}

// MARK: - PDF

enum PrismPDFExporter {
    /// Two A4-ish paragraphs at a time, drawn with CoreText so pagination stays
    /// readable for long answers. No printing machinery is involved, which also
    /// makes the exporter usable from tests.
    static func data(
        title: String,
        paragraphs: [PrismDocumentParagraph],
        pageSize: CGSize = CGSize(width: 595, height: 842),
        margin: CGFloat = 48
    ) -> Data {
        let attributed = attributedString(title: title, paragraphs: paragraphs)
        guard attributed.length > 0 else { return Data() }

        let output = NSMutableData()
        var mediaBox = CGRect(origin: .zero, size: pageSize)
        guard let consumer = CGDataConsumer(data: output as CFMutableData),
              let context = CGContext(consumer: consumer, mediaBox: &mediaBox, nil) else {
            return Data()
        }

        let framesetter = CTFramesetterCreateWithAttributedString(attributed)
        let textRect = CGRect(
            x: margin,
            y: margin,
            width: pageSize.width - margin * 2,
            height: pageSize.height - margin * 2
        )
        var location = 0
        let total = attributed.length
        repeat {
            context.beginPDFPage(nil)
            let path = CGPath(rect: textRect, transform: nil)
            let frame = CTFramesetterCreateFrame(
                framesetter,
                CFRange(location: location, length: 0),
                path,
                nil
            )
            CTFrameDraw(frame, context)
            context.endPDFPage()
            let visible = CTFrameGetVisibleStringRange(frame)
            guard visible.length > 0 else { break }
            location += visible.length
        } while location < total
        context.closePDF()
        return output as Data
    }

    static func attributedString(
        title: String,
        paragraphs: [PrismDocumentParagraph]
    ) -> NSAttributedString {
        let result = NSMutableAttributedString()
        let style = NSMutableParagraphStyle()
        style.lineSpacing = 3
        style.paragraphSpacing = 7

        for paragraph in paragraphs {
            let font: NSFont
            let color: NSColor
            let extraSpacing: CGFloat
            switch paragraph.style {
            case .title:
                font = .systemFont(ofSize: 20, weight: .semibold)
                color = .black
                extraSpacing = 10
            case .subtitle:
                font = .systemFont(ofSize: 9.5)
                color = NSColor(calibratedWhite: 0.35, alpha: 1)
                extraSpacing = 2
            case .heading:
                font = .systemFont(ofSize: 13, weight: .semibold)
                color = .black
                extraSpacing = 6
            case .body:
                font = .systemFont(ofSize: 11)
                color = .black
                extraSpacing = 0
            }
            let paragraphStyle = style.mutableCopy() as? NSMutableParagraphStyle ?? style
            paragraphStyle.paragraphSpacing = 7 + extraSpacing
            let attributes: [NSAttributedString.Key: Any] = [
                .font: font,
                .foregroundColor: color,
                .paragraphStyle: paragraphStyle
            ]
            result.append(NSAttributedString(string: paragraph.text, attributes: attributes))
            result.append(NSAttributedString(string: "\n", attributes: attributes))
        }
        return result
    }
}

// MARK: - DOCX

enum PrismDOCXExporter {
    static func data(
        title: String,
        paragraphs: [PrismDocumentParagraph],
        createdAt: Date = Date()
    ) -> Data {
        let entries: [PrismZipEntry] = [
            PrismZipEntry(path: "[Content_Types].xml", text: contentTypesXML),
            PrismZipEntry(path: "_rels/.rels", text: rootRelationshipsXML),
            PrismZipEntry(path: "word/document.xml", text: documentXML(paragraphs: paragraphs)),
            PrismZipEntry(path: "word/styles.xml", text: stylesXML),
            PrismZipEntry(path: "word/_rels/document.xml.rels", text: documentRelationshipsXML),
            PrismZipEntry(path: "docProps/core.xml", text: corePropertiesXML(title: title, createdAt: createdAt)),
            PrismZipEntry(path: "docProps/app.xml", text: appPropertiesXML)
        ]
        return PrismZipArchive.data(entries: entries, modified: createdAt)
    }

    static func escapeXML(_ value: String) -> String {
        var escaped = value
        escaped = escaped.replacingOccurrences(of: "&", with: "&amp;")
        escaped = escaped.replacingOccurrences(of: "<", with: "&lt;")
        escaped = escaped.replacingOccurrences(of: ">", with: "&gt;")
        escaped = escaped.replacingOccurrences(of: "\"", with: "&quot;")
        escaped = escaped.replacingOccurrences(of: "'", with: "&apos;")
        return escaped
    }

    private static func styleID(for style: PrismDocumentParagraphStyle) -> String? {
        switch style {
        case .title: return "Title"
        case .subtitle: return "Subtitle"
        case .heading: return "Heading1"
        case .body: return nil
        }
    }

    static func documentXML(paragraphs: [PrismDocumentParagraph]) -> String {
        var body = ""
        for paragraph in paragraphs {
            let styleXML: String
            if let styleID = styleID(for: paragraph.style) {
                styleXML = "<w:pPr><w:pStyle w:val=\"\(styleID)\"/></w:pPr>"
            } else {
                styleXML = ""
            }
            let runs = paragraph.text.components(separatedBy: "\n").enumerated().map { index, line in
                let breakXML = index == 0 ? "" : "<w:br/>"
                return "<w:r>\(breakXML)<w:t xml:space=\"preserve\">\(escapeXML(line))</w:t></w:r>"
            }.joined()
            body += "<w:p>\(styleXML)\(runs)</w:p>"
        }
        return """
        <?xml version="1.0" encoding="UTF-8" standalone="yes"?>
        <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>\(body)<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134"/></w:sectPr></w:body></w:document>
        """
    }

    private static let contentTypesXML = """
    <?xml version="1.0" encoding="UTF-8" standalone="yes"?>
    <Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/><Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/><Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/><Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/></Types>
    """

    private static let rootRelationshipsXML = """
    <?xml version="1.0" encoding="UTF-8" standalone="yes"?>
    <Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/><Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/></Relationships>
    """

    private static let documentRelationshipsXML = """
    <?xml version="1.0" encoding="UTF-8" standalone="yes"?>
    <Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>
    """

    private static let stylesXML = """
    <?xml version="1.0" encoding="UTF-8" standalone="yes"?>
    <w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Helvetica" w:hAnsi="Helvetica" w:cs="Helvetica"/><w:sz w:val="22"/><w:szCs w:val="22"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="140" w:line="276" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults><w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style><w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/><w:pPr><w:spacing w:after="240"/></w:pPr><w:rPr><w:b/><w:sz w:val="40"/><w:szCs w:val="40"/></w:rPr></w:style><w:style w:type="paragraph" w:styleId="Subtitle"><w:name w:val="Subtitle"/><w:basedOn w:val="Normal"/><w:rPr><w:color w:val="595959"/><w:sz w:val="19"/><w:szCs w:val="19"/></w:rPr></w:style><w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/><w:pPr><w:spacing w:before="240" w:after="120"/></w:pPr><w:rPr><w:b/><w:sz w:val="28"/><w:szCs w:val="28"/></w:rPr></w:style></w:styles>
    """

    private static func corePropertiesXML(title: String, createdAt: Date) -> String {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime]
        return """
        <?xml version="1.0" encoding="UTF-8" standalone="yes"?>
        <cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><dc:title>\(escapeXML(title))</dc:title><dc:creator>Prism</dc:creator><cp:lastModifiedBy>Prism</cp:lastModifiedBy><dcterms:created xsi:type="dcterms:W3CDTF">\(formatter.string(from: createdAt))</dcterms:created><dcterms:modified xsi:type="dcterms:W3CDTF">\(formatter.string(from: createdAt))</dcterms:modified></cp:coreProperties>
        """
    }

    private static let appPropertiesXML = """
    <?xml version="1.0" encoding="UTF-8" standalone="yes"?>
    <Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"><Application>Prism</Application></Properties>
    """
}
