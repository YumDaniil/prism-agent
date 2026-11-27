import Foundation
import UniformTypeIdentifiers

enum ComposerAttachmentKind {
    case photoOrVideo
    case document

    var allowedContentTypes: [UTType] {
        switch self {
        case .photoOrVideo:
            return [.png, .jpeg, .gif, .webP]
        case .document:
            let extensions = [
                "txt", "md", "csv", "json", "html", "htm", "xml", "yaml", "yml",
                "toml", "ini", "log", "py", "swift", "js", "jsx", "ts", "tsx",
                "c", "h", "cc", "cpp", "hpp", "rs", "go", "java", "kt", "sh", "sql", "css"
            ]
            return [.plainText] + extensions.compactMap {
                UTType(filenameExtension: $0, conformingTo: .text)
            }
        }
    }
}

/// The one list of formats the composer accepts. Both the file picker and the
/// drag-and-drop resolver read it, so a format can never be accepted in one place
/// and rejected in the other.
enum ComposerAttachmentFormats {
    static let textExtensions: Set<String> = [
        "txt", "md", "csv", "json", "html", "htm", "xml", "yaml", "yml",
        "toml", "ini", "log", "py", "swift", "js", "jsx", "ts", "tsx",
        "c", "h", "cc", "cpp", "hpp", "rs", "go", "java", "kt", "sh", "sql", "css"
    ]

    static func imageMimeType(for fileExtension: String) -> String? {
        switch fileExtension.lowercased() {
        case "png": return "image/png"
        case "jpg", "jpeg": return "image/jpeg"
        case "gif": return "image/gif"
        case "webp": return "image/webp"
        default: return nil
        }
    }

    static func isImage(_ fileExtension: String) -> Bool {
        imageMimeType(for: fileExtension) != nil
    }

    static func isTextDocument(_ fileExtension: String) -> Bool {
        textExtensions.contains(fileExtension.lowercased())
    }

    static func supports(fileURL: URL) -> Bool {
        let extensionName = fileURL.pathExtension.lowercased()
        return isImage(extensionName) || isTextDocument(extensionName)
    }
}

enum ComposerAttachmentLimits {
    static let maxFiles = 8
    static let maxImageBytes = 8 * 1024 * 1024
    static let maxTextBytes = 2 * 1024 * 1024
    static let maxTotalBytes = 16 * 1024 * 1024
}

enum ComposerAttachmentError: Error, Equatable {
    case tooManyFiles
    case imageTooLarge
    case textTooLarge
    case totalTooLarge
    case unsupportedFormat
    case invalidData
    case invalidFilename
    case unreadableFile

    func localizedMessage(in language: AppLanguage) -> String {
        switch self {
        case .tooManyFiles:
            return language.localized(
                russian: "Можно прикрепить не более 8 файлов.",
                english: "Too many attachments. You can attach up to 8 files."
            )
        case .imageTooLarge:
            return language.localized(
                russian: "Размер изображения превышает предел 8 МиБ.",
                english: "An image exceeds the 8 MiB size limit."
            )
        case .textTooLarge:
            return language.localized(
                russian: "Размер текстового документа превышает предел 2 МиБ.",
                english: "A text document exceeds the 2 MiB size limit."
            )
        case .totalTooLarge:
            return language.localized(
                russian: "Общий размер вложений превышает предел 16 МиБ.",
                english: "Attachments exceed the 16 MiB total size limit."
            )
        case .unsupportedFormat:
            return language.localized(
                russian: "Формат вложения не поддерживается. Используйте PNG, JPEG, GIF, WebP или текстовый документ UTF-8.",
                english: "Unsupported attachment format. Use PNG, JPEG, GIF, WebP, or UTF-8 text documents."
            )
        case .invalidData:
            return language.localized(
                russian: "Выбранное изображение или текстовый документ пуст или содержит недопустимые данные.",
                english: "The selected image or text document is empty or contains invalid data."
            )
        case .invalidFilename:
            return language.localized(
                russian: "Недопустимое имя вложения.",
                english: "The selected file name is invalid."
            )
        case .unreadableFile:
            return language.localized(
                russian: "Не удалось прочитать выбранное вложение.",
                english: "The selected attachment could not be read."
            )
        }
    }
}

struct ComposerAttachmentPayload: Equatable, Sendable {
    let filename: String
    let mimeType: String
    let dataBase64: String

    var rpcParameters: [String: String] {
        [
            "filename": filename,
            "mime_type": mimeType,
            "data_base64": dataBase64
        ]
    }
}

enum ComposerAttachmentExecutionContext {
    // PrismAppModel starts its existing execution Task in submit(); Swift task-local values
    // are inherited by that child task, so attachment bytes follow the normal service path.
    @TaskLocal static var payloads: [ComposerAttachmentPayload] = []
}

struct ComposerAttachment: Identifiable, Equatable {
    let id: UUID
    let url: URL

    init(id: UUID = UUID(), url: URL) {
        self.id = id
        self.url = url
    }
}

struct ComposerAttachmentCollection: Equatable {
    private(set) var items: [ComposerAttachment] = []

    mutating func add(fileURLs: [URL]?) {
        guard let fileURLs else { return }
        for url in fileURLs where !items.contains(where: { $0.url == url }) {
            items.append(ComposerAttachment(url: url))
        }
    }

    mutating func remove(id: UUID) {
        items.removeAll { $0.id == id }
    }

    func makeProviderPayloads() throws -> [ComposerAttachmentPayload] {
        guard items.count <= ComposerAttachmentLimits.maxFiles else {
            throw ComposerAttachmentError.tooManyFiles
        }

        var totalBytes = 0
        var payloads: [ComposerAttachmentPayload] = []
        payloads.reserveCapacity(items.count)

        for attachment in items {
            let url = attachment.url
            let filename = url.lastPathComponent
            guard Self.isValidFilename(filename) else {
                throw ComposerAttachmentError.invalidFilename
            }

            let fileExtension = url.pathExtension.lowercased()
            let mimeType: String
            let perFileLimit: Int
            let kind: AttachmentContentKind
            if let imageMimeType = ComposerAttachmentFormats.imageMimeType(for: fileExtension) {
                mimeType = imageMimeType
                perFileLimit = ComposerAttachmentLimits.maxImageBytes
                kind = .image
            } else if ComposerAttachmentFormats.isTextDocument(fileExtension) {
                mimeType = "text/plain"
                perFileLimit = ComposerAttachmentLimits.maxTextBytes
                kind = .text
            } else {
                throw ComposerAttachmentError.unsupportedFormat
            }

            let remainingTotalBytes = ComposerAttachmentLimits.maxTotalBytes - totalBytes
            guard remainingTotalBytes > 0 else { throw ComposerAttachmentError.totalTooLarge }

            let read = try Self.readBoundedFile(
                at: url,
                maximumBytes: min(perFileLimit, remainingTotalBytes),
                perFileLimit: perFileLimit,
                remainingTotalBytes: remainingTotalBytes,
                kind: kind
            )
            guard !read.isEmpty else { throw ComposerAttachmentError.invalidData }

            switch kind {
            case .image:
                guard Self.hasValidImageSignature(read, fileExtension: fileExtension) else {
                    throw ComposerAttachmentError.unsupportedFormat
                }
            case .text:
                guard let text = String(data: read, encoding: .utf8), !text.contains("\0") else {
                    throw ComposerAttachmentError.unsupportedFormat
                }
            }

            totalBytes += read.count
            guard totalBytes <= ComposerAttachmentLimits.maxTotalBytes else {
                throw ComposerAttachmentError.totalTooLarge
            }
            payloads.append(ComposerAttachmentPayload(
                filename: filename,
                mimeType: mimeType,
                dataBase64: read.base64EncodedString()
            ))
        }
        return payloads
    }

    // The UI calls its send closure only after the complete bounded payload has been validated.
    func submitProviderPayloads(using submit: ([ComposerAttachmentPayload]) -> Void) throws {
        submit(try makeProviderPayloads())
    }

    private enum AttachmentContentKind: Equatable {
        case image
        case text
    }

    private static func isValidFilename(_ filename: String) -> Bool {
        !filename.isEmpty
            && filename != "."
            && filename != ".."
            && filename.unicodeScalars.count <= 160
            && !filename.contains("/")
            && !filename.contains("\\")
            && !filename.contains("\0")
    }

    private static func readBoundedFile(
        at url: URL,
        maximumBytes: Int,
        perFileLimit: Int,
        remainingTotalBytes: Int,
        kind: AttachmentContentKind
    ) throws -> Data {
        guard url.isFileURL, maximumBytes >= 0 else { throw ComposerAttachmentError.unreadableFile }
        let didStartAccessing = url.startAccessingSecurityScopedResource()
        defer {
            if didStartAccessing { url.stopAccessingSecurityScopedResource() }
        }

        if let resourceValues = try? url.resourceValues(forKeys: [.fileSizeKey]),
           let reportedSize = resourceValues.fileSize {
            if reportedSize > perFileLimit {
                throw kind == .image ? ComposerAttachmentError.imageTooLarge : ComposerAttachmentError.textTooLarge
            }
            if reportedSize > remainingTotalBytes {
                throw ComposerAttachmentError.totalTooLarge
            }
        }

        do {
            let handle = try FileHandle(forReadingFrom: url)
            defer { try? handle.close() }
            let bytes = try handle.read(upToCount: maximumBytes + 1) ?? Data()
            if bytes.count > perFileLimit {
                throw kind == .image ? ComposerAttachmentError.imageTooLarge : ComposerAttachmentError.textTooLarge
            }
            if bytes.count > remainingTotalBytes {
                throw ComposerAttachmentError.totalTooLarge
            }
            return bytes
        } catch let error as ComposerAttachmentError {
            throw error
        } catch {
            throw ComposerAttachmentError.unreadableFile
        }
    }

    private static func hasValidImageSignature(_ data: Data, fileExtension: String) -> Bool {
        switch fileExtension {
        case "png":
            return data.starts(with: [0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A])
        case "jpg", "jpeg":
            return data.starts(with: [0xFF, 0xD8, 0xFF])
        case "gif":
            return data.starts(with: Data("GIF87a".utf8)) || data.starts(with: Data("GIF89a".utf8))
        case "webp":
            return data.count >= 12
                && data.prefix(4) == Data("RIFF".utf8)
                && data[8..<12] == Data("WEBP".utf8)
        default:
            return false
        }
    }
}

struct ComposerAttachmentDraftSubmission {
    let chatID: UUID
    fileprivate let attachmentIDs: [UUID]
    let payloads: [ComposerAttachmentPayload]
}

struct ComposerAttachmentDrafts {
    private var collections: [UUID: ComposerAttachmentCollection] = [:]

    func items(for chatID: UUID) -> [ComposerAttachment] {
        collections[chatID]?.items ?? []
    }

    mutating func add(fileURLs: [URL]?, to chatID: UUID) {
        var collection = collections[chatID] ?? ComposerAttachmentCollection()
        collection.add(fileURLs: fileURLs)
        collections[chatID] = collection
    }

    mutating func remove(id: UUID, from chatID: UUID) {
        guard var collection = collections[chatID] else { return }
        collection.remove(id: id)
        if collection.items.isEmpty {
            collections.removeValue(forKey: chatID)
        } else {
            collections[chatID] = collection
        }
    }

    func prepareSubmission(for chatID: UUID) throws -> ComposerAttachmentDraftSubmission {
        let collection = collections[chatID] ?? ComposerAttachmentCollection()
        return ComposerAttachmentDraftSubmission(
            chatID: chatID,
            attachmentIDs: collection.items.map(\.id),
            payloads: try collection.makeProviderPayloads()
        )
    }

    @discardableResult
    mutating func submit(
        _ submission: ComposerAttachmentDraftSubmission,
        ifSelected selectedChatID: UUID,
        using submit: ([ComposerAttachmentPayload]) -> Bool
    ) -> Bool {
        guard submission.chatID == selectedChatID else { return false }
        let currentItems = collections[submission.chatID]?.items ?? []
        guard submission.attachmentIDs.allSatisfy({ id in currentItems.contains { $0.id == id } }) else {
            return false
        }
        guard submit(submission.payloads) else { return false }

        guard var collection = collections[submission.chatID] else { return true }
        for id in submission.attachmentIDs {
            collection.remove(id: id)
        }
        if collection.items.isEmpty {
            collections.removeValue(forKey: submission.chatID)
        } else {
            collections[submission.chatID] = collection
        }
        return true
    }
}
