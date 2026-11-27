import AppKit
import Foundation
import UniformTypeIdentifiers

/// Renders a Prism chat as Markdown and offers a save panel.
enum PrismChatExporter {
    static func markdown(
        title: String,
        mode: String,
        messages: [PrismTranscriptMessage],
        exportedAt: Date = Date()
    ) -> String {
        var lines: [String] = []
        lines.append("# \(title)")
        lines.append("")
        lines.append("Режим: \(mode)")
        lines.append("Экспортировано: \(stampFormatter.string(from: exportedAt))")
        lines.append("")
        lines.append(contentsOf: messageLines(messages, headingLevel: 2))
        return lines.joined(separator: "\n")
    }

    /// One Markdown document with every chat: title, mode, date, messages, attachments.
    static func allChatsMarkdown(sessions: [Session], exportedAt: Date = Date()) -> String {
        var lines: [String] = []
        lines.append("# Prism — все чаты")
        lines.append("")
        lines.append("Экспортировано: \(stampFormatter.string(from: exportedAt))")
        lines.append("Чатов: \(sessions.count)")
        for (index, session) in sessions.enumerated() {
            lines.append("")
            lines.append("---")
            lines.append("")
            lines.append("## \(index + 1). \(session.title)")
            lines.append("")
            lines.append("Режим: \(session.mode.rawValue)")
            lines.append("Дата: \(chatDateText(session))")
            lines.append("")
            lines.append(contentsOf: messageLines(session.messages, headingLevel: 3))
        }
        return lines.joined(separator: "\n")
    }

    static func suggestedFileName(title: String) -> String {
        let allowed = CharacterSet.alphanumerics.union(CharacterSet(charactersIn: " -_"))
        let cleaned = String(title.unicodeScalars.map { allowed.contains($0) ? Character($0) : "-" })
            .trimmingCharacters(in: .whitespacesAndNewlines)
        let base = cleaned.isEmpty ? "Prism чат" : cleaned
        return "\(base.prefix(80)).md"
    }

    static func suggestedAllChatsFileName(exportedAt: Date = Date()) -> String {
        let stamp = fileNameFormatter.string(from: exportedAt)
        return "Prism все чаты \(stamp).md"
    }

    @MainActor
    static func presentSavePanel(
        markdown: String,
        suggestedName: String,
        title: String = "Экспорт чата"
    ) {
        let panel = NSSavePanel()
        panel.title = title
        panel.nameFieldStringValue = suggestedName
        panel.allowedContentTypes = [.init(filenameExtension: "md") ?? .plainText]
        panel.canCreateDirectories = true
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            try markdown.write(to: url, atomically: true, encoding: .utf8)
        } catch {
            let alert = NSAlert()
            alert.messageText = "Не удалось сохранить файл"
            alert.informativeText = error.localizedDescription
            alert.alertStyle = .warning
            alert.runModal()
        }
    }

    private static func messageLines(_ messages: [PrismTranscriptMessage], headingLevel: Int) -> [String] {
        let heading = String(repeating: "#", count: max(1, headingLevel))
        var lines: [String] = []
        for message in messages {
            let body = messageBody(message)
            guard !body.isEmpty else { continue }
            lines.append("\(heading) \(roleTitle(message.role))")
            if let timestamp = message.timestamp {
                lines.append("*\(stampFormatter.string(from: Date(timeIntervalSince1970: timestamp)))*")
            }
            lines.append("")
            lines.append(body)
            if !message.attachmentNames.isEmpty {
                lines.append("")
                lines.append("Вложения: \(message.attachmentNames.joined(separator: ", "))")
            }
            lines.append("")
        }
        return lines
    }

    private static func chatDateText(_ session: Session) -> String {
        guard let earliest = session.messages.compactMap(\.timestamp).min() else { return "—" }
        return stampFormatter.string(from: Date(timeIntervalSince1970: earliest))
    }

    private static func messageBody(_ message: PrismTranscriptMessage) -> String {
        if let text = message.text?.trimmingCharacters(in: .whitespacesAndNewlines), !text.isEmpty {
            return text
        }
        if let command = message.terminalCommand?.trimmingCharacters(in: .whitespacesAndNewlines), !command.isEmpty {
            return "```\n\(command)\n```"
        }
        return ""
    }

    private static func roleTitle(_ role: String) -> String {
        switch role.lowercased() {
        case "user": return "Вы"
        case "assistant": return "Prism"
        case "tool": return "Инструмент"
        case "system": return "Система"
        default: return role.isEmpty ? "Сообщение" : role
        }
    }

    private static let stampFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "ru_RU")
        formatter.dateFormat = "dd.MM.yyyy HH:mm"
        return formatter
    }()

    private static let fileNameFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "yyyy-MM-dd HH.mm"
        return formatter
    }()
}
