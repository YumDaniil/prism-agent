import Foundation
import SwiftUI
import UniformTypeIdentifiers

/// Result of dropping files or folders onto the window.
struct PrismFileDropResult: Equatable {
    let accepted: [URL]
    let rejectedCount: Int
    let wasTruncated: Bool

    var isEmpty: Bool { accepted.isEmpty }

    static let empty = PrismFileDropResult(accepted: [], rejectedCount: 0, wasTruncated: false)
}

/// Drop target that accepts on hover instead of on release.
///
/// The refusal was a timing problem: with only `performDrop` implemented,
/// SwiftUI keeps the session in "maybe" until the gesture ends, so a quick
/// throw ended before the target confirmed the type and was dropped on the
/// floor. Returning a proposal from `dropUpdated` marks the drag acceptable
/// from the first frame and makes fast drops stick.
struct PrismFileDropDelegate: DropDelegate {
    @Binding var isTargeted: Bool
    let onDrop: ([NSItemProvider]) -> Void

    static let acceptedTypes: [UTType] = [.fileURL]

    static func accepts(_ info: DropInfo) -> Bool {
        info.hasItemsConforming(to: acceptedTypes.map(\.identifier))
    }

    func validateDrop(info: DropInfo) -> Bool {
        Self.accepts(info)
    }

    func dropEntered(info: DropInfo) {
        guard Self.accepts(info) else { return }
        isTargeted = true
    }

    func dropUpdated(info: DropInfo) -> DropProposal? {
        guard Self.accepts(info) else { return nil }
        return DropProposal(operation: .copy)
    }

    func dropExited(info: DropInfo) {
        isTargeted = false
    }

    func performDrop(info: DropInfo) -> Bool {
        isTargeted = false
        let providers = info.itemProviders(for: Self.acceptedTypes)
        guard !providers.isEmpty else { return false }
        onDrop(providers)
        return true
    }
}

/// Turns a drop of files and folders into the flat list the composer can attach.
///
/// Folders are expanded one or two levels deep, hidden entries and packages are
/// skipped, and the result is capped at the composer limit so a large folder can
/// never stall the attachment pipeline.
enum PrismFileDropResolver {
    static func resolve(
        _ urls: [URL],
        limit: Int = ComposerAttachmentLimits.maxFiles,
        maximumFolderDepth: Int = 2,
        fileManager: FileManager = .default
    ) -> PrismFileDropResult {
        guard limit > 0 else { return .empty }
        var accepted: [URL] = []
        var rejected = 0
        var seen = Set<String>()

        func append(_ url: URL) {
            let standardized = url.standardizedFileURL
            guard ComposerAttachmentFormats.supports(fileURL: standardized) else {
                rejected += 1
                return
            }
            guard seen.insert(standardized.path).inserted else { return }
            guard accepted.count < limit else {
                rejected += 1
                return
            }
            accepted.append(standardized)
        }

        for url in urls {
            let standardized = url.standardizedFileURL
            var isDirectory: ObjCBool = false
            guard fileManager.fileExists(atPath: standardized.path, isDirectory: &isDirectory) else {
                rejected += 1
                continue
            }
            if !isDirectory.boolValue {
                append(standardized)
                continue
            }

            let basePath = standardized.resolvingSymlinksInPath().path

            var folderFiles: [URL] = []
            guard let enumerator = fileManager.enumerator(
                at: standardized,
                includingPropertiesForKeys: [.isDirectoryKey],
                options: [.skipsHiddenFiles, .skipsPackageDescendants]
            ) else { continue }
            while let candidate = enumerator.nextObject() as? URL {
                // The enumerator resolves symlinks (`/var` becomes `/private/var`),
                // so depth is measured against the resolved base path.
                let candidatePath = candidate.path.hasPrefix(basePath)
                    ? candidate.path
                    : candidate.resolvingSymlinksInPath().path
                let relativePath = candidatePath.hasPrefix(basePath)
                    ? String(candidatePath.dropFirst(basePath.count))
                    : candidatePath
                let depth = relativePath.split(separator: "/").count
                var candidateIsDirectory: ObjCBool = false
                guard fileManager.fileExists(atPath: candidate.path, isDirectory: &candidateIsDirectory) else {
                    continue
                }
                if candidateIsDirectory.boolValue {
                    // Deeper folders are skipped instead of walked: a dropped
                    // home directory must not turn into a full disk scan.
                    if depth >= maximumFolderDepth {
                        enumerator.skipDescendants()
                    }
                    continue
                }
                folderFiles.append(candidate)
                // Enough candidates to fill the composer cap and still report
                // what was skipped; a dropped home folder must not be scanned whole.
                if folderFiles.count >= max(limit * 4, limit + 8) {
                    break
                }
            }
            for file in folderFiles.sorted(by: { $0.path < $1.path }) {
                append(file)
            }
        }

        return PrismFileDropResult(
            accepted: accepted,
            rejectedCount: rejected,
            wasTruncated: rejected > 0
        )
    }
}

/// Shared attachment path for every drop target (window and composer).
@MainActor
enum PrismFileDropHandler {
    static func apply(
        _ urls: [URL],
        to chatID: UUID,
        drafts: PrismComposerDraftStore,
        language: AppLanguage,
        recordRecentFiles: ([URL]) -> Void,
        toast: (String) -> Void
    ) {
        let result = PrismFileDropResolver.resolve(urls)
        guard !result.isEmpty else {
            toast(language.localized(
                russian: "Среди перетащенных файлов нет поддерживаемых вложений.",
                english: "None of the dropped files can be attached."
            ))
            return
        }

        let added = drafts.add(fileURLs: result.accepted, to: chatID)
        recordRecentFiles(result.accepted)
        var message = language.localized(
            russian: "Прикреплено файлов: \(added).",
            english: "Attached files: \(added)."
        )
        if result.rejectedCount > 0 {
            message += " " + language.localized(
                russian: "Пропущено: \(result.rejectedCount).",
                english: "Skipped: \(result.rejectedCount)."
            )
        }
        toast(message)
    }
}

/// Owns the attachment drafts for every open chat.
///
/// It used to be `@State` inside the composer. The window-wide drop target and the
/// paste handler live outside the composer, so the drafts moved into an observable
/// box that all of them can reach.
@MainActor
final class PrismComposerDraftStore: ObservableObject {
    @Published private(set) var drafts = ComposerAttachmentDrafts()

    init() {
        // The ⌘V monitor lives outside the view tree; it needs the box that owns
        // the drafts for the open chat.
        PrismComposerPasteRouter.shared.register(store: self)
    }

    func items(for chatID: UUID) -> [ComposerAttachment] {
        drafts.items(for: chatID)
    }

    func isEmpty(for chatID: UUID) -> Bool {
        drafts.items(for: chatID).isEmpty
    }

    /// Returns how many files were actually new.
    @discardableResult
    func add(fileURLs: [URL], to chatID: UUID) -> Int {
        let before = drafts.items(for: chatID).count
        drafts.add(fileURLs: fileURLs, to: chatID)
        return drafts.items(for: chatID).count - before
    }

    func remove(id: UUID, from chatID: UUID) {
        drafts.remove(id: id, from: chatID)
    }

    func prepareSubmission(for chatID: UUID) throws -> ComposerAttachmentDraftSubmission {
        try drafts.prepareSubmission(for: chatID)
    }

    @discardableResult
    func submit(
        _ submission: ComposerAttachmentDraftSubmission,
        ifSelected selectedChatID: UUID,
        using submit: ([ComposerAttachmentPayload]) -> Bool
    ) -> Bool {
        drafts.submit(submission, ifSelected: selectedChatID, using: submit)
    }
}
