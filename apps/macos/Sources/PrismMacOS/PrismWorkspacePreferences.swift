import Foundation
import SwiftUI

enum PrismRecentFileKind: String, Codable, Equatable, Sendable {
    case image
    case document
}

/// One entry of the composer's "recent files" list.
struct PrismRecentFile: Identifiable, Codable, Equatable, Sendable {
    let path: String
    let displayName: String
    let kind: PrismRecentFileKind
    let lastUsedAt: Date

    var id: String { path }
    var url: URL { URL(fileURLWithPath: path) }
    var fileExtension: String { url.pathExtension.lowercased() }

    func exists(fileManager: FileManager = .default) -> Bool {
        fileManager.fileExists(atPath: path)
    }
}

enum PrismRecentFiles {
    static let maximumCount = 6

    /// Newest first, no duplicate paths, unsupported files ignored.
    static func recording(
        _ urls: [URL],
        in existing: [PrismRecentFile],
        usedAt: Date = Date()
    ) -> [PrismRecentFile] {
        var result = existing
        for url in urls.reversed() {
            let standardized = url.standardizedFileURL
            guard ComposerAttachmentFormats.supports(fileURL: standardized) else { continue }
            let path = standardized.path
            result.removeAll { $0.path == path }
            let kind: PrismRecentFileKind = ComposerAttachmentFormats.isImage(standardized.pathExtension)
                ? .image
                : .document
            result.insert(
                PrismRecentFile(
                    path: path,
                    displayName: standardized.lastPathComponent,
                    kind: kind,
                    lastUsedAt: usedAt
                ),
                at: 0
            )
        }
        return Array(result.prefix(maximumCount))
    }

    static func removing(path: String, from existing: [PrismRecentFile]) -> [PrismRecentFile] {
        existing.filter { $0.path != path }
    }

    static func pruningMissing(
        _ existing: [PrismRecentFile],
        fileExists: (String) -> Bool = { FileManager.default.fileExists(atPath: $0) }
    ) -> [PrismRecentFile] {
        existing.filter { fileExists($0.path) }
    }
}

enum PrismChatPins {
    static let maximumCount = 20

    /// Pins are keyed by the saved session id when there is one, so they survive
    /// a relaunch: a stored chat gets a fresh local UUID every launch, while its
    /// `storedID` stays the same.
    static func key(for session: Session) -> String {
        if let storedID = session.storedID, !storedID.isEmpty {
            return "stored:\(storedID)"
        }
        return "local:\(session.id.uuidString)"
    }

    /// Pinned chats keep the order the user pinned them in; everything else
    /// keeps the order the session list already had.
    static func partition(
        _ sessions: [Session],
        pinnedKeys: [String]
    ) -> (pinned: [Session], others: [Session]) {
        let byKey = Dictionary(sessions.map { (key(for: $0), $0) }, uniquingKeysWith: { first, _ in first })
        var seen = Set<String>()
        var pinned: [Session] = []
        for key in pinnedKeys {
            guard let session = byKey[key], seen.insert(key).inserted else { continue }
            pinned.append(session)
        }
        let others = sessions.filter { !seen.contains(key(for: $0)) }
        return (pinned, others)
    }

    static func toggled(_ key: String, in order: [String]) -> [String] {
        if let index = order.firstIndex(of: key) {
            var copy = order
            copy.remove(at: index)
            return copy
        }
        return Array(([key] + order).prefix(maximumCount))
    }
}

/// How the transcript uses the workspace to the right of the chat list.
enum PrismChatLayout: String, CaseIterable, Identifiable, Sendable {
    /// Centered conversation column with a comfortable reading width.
    case chat
    /// Messages span the whole workspace with 16 pt side insets.
    case expanded

    var id: String { rawValue }

    func title(in language: AppLanguage) -> String {
        switch self {
        case .chat:
            return language.localized(russian: "Чат", english: "Chat")
        case .expanded:
            return language.localized(russian: "Развёрнутый", english: "Expanded")
        }
    }

    func detail(in language: AppLanguage) -> String {
        switch self {
        case .chat:
            return language.localized(
                russian: "Сообщения в центральной колонке удобной ширины.",
                english: "Messages stay in a centered column with a comfortable reading width."
            )
        case .expanded:
            return language.localized(
                russian: "Сообщения занимают всю рабочую область; ответы без рамки, ваши сообщения с рамкой.",
                english: "Messages fill the workspace; answers drop their frame while your messages keep theirs."
            )
        }
    }
}

/// Window and chat preferences owned by the native UI layer.
///
/// Pinning, recent files, compact mode and the global shortcut are presentation
/// concerns, so they live here instead of inside `PrismAppModel`. Everything is
/// persisted in the injected `UserDefaults`, which keeps tests isolated.
@MainActor
final class PrismWorkspacePreferences: ObservableObject {
    static let pinnedChatsKey = "prism.chats.pinned"
    static let recentFilesKey = "prism.files.recent"
    static let compactWindowKey = "prism.window.compact"
    static let chatLayoutKey = "prism.chat.layout"
    static let globalHotKeyEnabledKey = "prism.hotkey.enabled"
    static let globalHotKeySpecKey = "prism.hotkey.spec"

    @Published private(set) var pinnedChatKeys: [String]
    @Published private(set) var recentFiles: [PrismRecentFile]

    @Published var chatLayout: PrismChatLayout {
        didSet {
            guard chatLayout != oldValue else { return }
            defaults.set(chatLayout.rawValue, forKey: Self.chatLayoutKey)
        }
    }

    @Published var isCompactWindow: Bool {
        didSet {
            guard isCompactWindow != oldValue else { return }
            defaults.set(isCompactWindow, forKey: Self.compactWindowKey)
        }
    }

    @Published var isGlobalHotKeyEnabled: Bool {
        didSet {
            guard isGlobalHotKeyEnabled != oldValue else { return }
            defaults.set(isGlobalHotKeyEnabled, forKey: Self.globalHotKeyEnabledKey)
        }
    }

    @Published var hotKeySpec: PrismGlobalHotKeySpec {
        didSet {
            guard hotKeySpec != oldValue else { return }
            if let data = try? JSONEncoder().encode(hotKeySpec) {
                defaults.set(data, forKey: Self.globalHotKeySpecKey)
            }
        }
    }

    private let defaults: UserDefaults

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        self.pinnedChatKeys = defaults.stringArray(forKey: Self.pinnedChatsKey) ?? []
        let storedRecent = defaults.data(forKey: Self.recentFilesKey)
            .flatMap { try? JSONDecoder().decode([PrismRecentFile].self, from: $0) } ?? []
        self.recentFiles = storedRecent
        self.chatLayout = defaults.string(forKey: Self.chatLayoutKey)
            .flatMap(PrismChatLayout.init(rawValue:)) ?? .chat
        self.isCompactWindow = defaults.object(forKey: Self.compactWindowKey) as? Bool ?? false
        self.isGlobalHotKeyEnabled = defaults.object(forKey: Self.globalHotKeyEnabledKey) as? Bool ?? true
        self.hotKeySpec = defaults.data(forKey: Self.globalHotKeySpecKey)
            .flatMap { try? JSONDecoder().decode(PrismGlobalHotKeySpec.self, from: $0) }
            ?? .default
    }

    // MARK: - Pinned chats

    func isPinned(_ session: Session) -> Bool {
        pinnedChatKeys.contains(PrismChatPins.key(for: session))
    }

    func isPinned(key: String) -> Bool {
        pinnedChatKeys.contains(key)
    }

    func togglePin(_ session: Session) {
        setPinned(!isPinned(session), key: PrismChatPins.key(for: session))
    }

    func setPinned(_ pinned: Bool, key: String) {
        let updated: [String]
        if pinned {
            updated = PrismChatPins.toggled(key, in: pinnedChatKeys.filter { $0 != key })
        } else {
            updated = pinnedChatKeys.filter { $0 != key }
        }
        guard updated != pinnedChatKeys else { return }
        pinnedChatKeys = updated
        defaults.set(updated, forKey: Self.pinnedChatsKey)
    }

    func prunePins(keeping sessions: [Session]) {
        let alive = Set(sessions.map(PrismChatPins.key(for:)))
        let pruned = pinnedChatKeys.filter { alive.contains($0) }
        guard pruned != pinnedChatKeys else { return }
        pinnedChatKeys = pruned
        defaults.set(pruned, forKey: Self.pinnedChatsKey)
    }

    // MARK: - Recent files

    func recordRecentFiles(_ urls: [URL], usedAt: Date = Date()) {
        guard !urls.isEmpty else { return }
        let updated = PrismRecentFiles.recording(urls, in: recentFiles, usedAt: usedAt)
        guard updated != recentFiles else { return }
        recentFiles = updated
        persistRecentFiles()
    }

    func recordRecentFile(_ url: URL, usedAt: Date = Date()) {
        recordRecentFiles([url], usedAt: usedAt)
    }

    func removeRecentFile(path: String) {
        let updated = PrismRecentFiles.removing(path: path, from: recentFiles)
        guard updated != recentFiles else { return }
        recentFiles = updated
        persistRecentFiles()
    }

    func clearRecentFiles() {
        guard !recentFiles.isEmpty else { return }
        recentFiles = []
        persistRecentFiles()
    }

    /// Entries whose file disappeared are dropped from the menu but kept on disk
    /// until the next explicit change, so a temporarily unmounted volume does not
    /// erase the list.
    var availableRecentFiles: [PrismRecentFile] {
        PrismRecentFiles.pruningMissing(recentFiles)
    }

    private func persistRecentFiles() {
        guard let data = try? JSONEncoder().encode(recentFiles) else { return }
        defaults.set(data, forKey: Self.recentFilesKey)
    }
}
