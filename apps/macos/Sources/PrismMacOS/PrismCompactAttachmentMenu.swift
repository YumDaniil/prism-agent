import SwiftUI

struct PrismCompactAttachmentMenuItem: Identifiable {
    let kind: ComposerAttachmentKind
    let title: String
    let accessibilityIdentifier: String

    var id: String { accessibilityIdentifier }
}

enum PrismCompactAttachmentMenuContract {
    static let buttonSize = CGSize(width: 22, height: 22)

    static func accessibilityLabel(for language: AppLanguage) -> String {
        language.localized(russian: "Добавить файл", english: "Add file")
    }

    /// Section header for the actions Core returned for the current mode.
    static func actionsSectionTitle(for language: AppLanguage) -> String {
        language.localized(russian: "Действия режима", english: "Mode actions")
    }

    static func actionMenuItemIdentifier(_ actionID: String) -> String {
        "prism-mode-action-\(actionID)"
    }

    static func actionsLoadingTitle(for language: AppLanguage) -> String {
        language.localized(russian: "Загрузка действий…", english: "Loading actions…")
    }

    static func noActionsTitle(for language: AppLanguage) -> String {
        language.localized(russian: "У этого режима нет действий", english: "This mode has no actions")
    }

    /// Plain-language explanation shown when Core refuses or cannot answer the action catalog.
    static func failureTitle(_ failure: PrismActionCatalogFailure, for language: AppLanguage) -> String {
        switch failure {
        case .unsupported:
            return language.localized(
                russian: "Действия режима недоступны: эта версия Prism Core их не поддерживает.",
                english: "Mode actions are unavailable: this Prism Core version does not support them."
            )
        case .timedOut:
            return language.localized(
                russian: "Prism Core не ответил за 30 секунд. Действия не обновились.",
                english: "Prism Core did not answer within 30 seconds. Actions were not refreshed."
            )
        case .unavailable:
            return language.localized(
                russian: "Не удалось получить действия режима из Prism Core.",
                english: "Could not load mode actions from Prism Core."
            )
        }
    }

    /// Shown above a stale list so the user knows it is not the latest Core answer.
    static func staleActionsTitle(for language: AppLanguage) -> String {
        language.localized(
            russian: "Не удалось обновить действия — показан прошлый список.",
            english: "Could not refresh mode actions — showing the previous list."
        )
    }

    static func retryTitle(for language: AppLanguage) -> String {
        language.localized(russian: "Повторить", english: "Try again")
    }

    static func recentFilesSectionTitle(for language: AppLanguage) -> String {
        language.localized(russian: "Недавние файлы", english: "Recent files")
    }

    static func menuItems(for language: AppLanguage) -> [PrismCompactAttachmentMenuItem] {
        [
            PrismCompactAttachmentMenuItem(
                kind: .document,
                title: language.localized(russian: "Документ", english: "Document"),
                accessibilityIdentifier: "prism-add-document"
            )
        ]
    }
}

struct PrismCompactAttachmentMenu: View {
    private let language: AppLanguage
    private let actions: [PrismModeAction]
    private let selectedActionID: String?
    private let failure: PrismActionCatalogFailure?
    private let isLoadingActions: Bool
    private let recentFiles: [PrismRecentFile]
    private let onRequestActions: (() -> Void)?
    private let onRetryActions: (() -> Void)?
    private let onSelectAction: ((PrismModeAction) -> Void)?
    private let onSelectRecent: ((PrismRecentFile) -> Void)?
    private let onSelect: (ComposerAttachmentKind) -> Void

    init(
        language: AppLanguage = .russian,
        actions: [PrismModeAction] = [],
        selectedActionID: String? = nil,
        failure: PrismActionCatalogFailure? = nil,
        isLoadingActions: Bool = false,
        recentFiles: [PrismRecentFile] = [],
        onRequestActions: (() -> Void)? = nil,
        onSelectRecent: ((PrismRecentFile) -> Void)? = nil,
        onRetryActions: (() -> Void)? = nil,
        onSelectAction: ((PrismModeAction) -> Void)? = nil,
        onSelect: @escaping (ComposerAttachmentKind) -> Void
    ) {
        self.language = language
        self.actions = actions
        self.selectedActionID = selectedActionID
        self.failure = failure
        self.isLoadingActions = isLoadingActions
        self.recentFiles = recentFiles
        self.onRequestActions = onRequestActions
        self.onSelectRecent = onSelectRecent
        self.onRetryActions = onRetryActions
        self.onSelectAction = onSelectAction
        self.onSelect = onSelect
    }

    var body: some View {
        Menu {
            Group {
                Section {
                    actionsSection
                } header: {
                    Text(PrismCompactAttachmentMenuContract.actionsSectionTitle(for: language))
                }
                Divider()
                ForEach(PrismCompactAttachmentMenuContract.menuItems(for: language)) { item in
                    Button(item.title) {
                        forwardSelection(item.kind)
                    }
                    .accessibilityIdentifier(item.accessibilityIdentifier)
                }
                if !recentFiles.isEmpty {
                    Divider()
                    Section {
                        ForEach(recentFiles) { file in
                            Button {
                                onSelectRecent?(file)
                            } label: {
                                Label(
                                    file.displayName,
                                    systemImage: file.kind == .image ? "photo" : "doc.text"
                                )
                            }
                            .help(file.path)
                            .accessibilityIdentifier("prism-recent-file-\(file.id)")
                        }
                    } header: {
                        Text(PrismCompactAttachmentMenuContract.recentFilesSectionTitle(for: language))
                    }
                }
            }
            .onAppear { onRequestActions?() }
        } label: {
            Image(systemName: "plus")
                .font(.system(size: 15, weight: .semibold))
                .frame(
                    width: PrismCompactAttachmentMenuContract.buttonSize.width,
                    height: PrismCompactAttachmentMenuContract.buttonSize.height
                )
                .contentShape(Rectangle())
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .buttonStyle(.plain)
        .frame(
            width: PrismCompactAttachmentMenuContract.buttonSize.width,
            height: PrismCompactAttachmentMenuContract.buttonSize.height
        )
        .fixedSize(horizontal: true, vertical: true)
        .accessibilityLabel(PrismCompactAttachmentMenuContract.accessibilityLabel(for: language))
    }

    @ViewBuilder
    private var actionsSection: some View {
        if isLoadingActions && actions.isEmpty {
            Text(PrismCompactAttachmentMenuContract.actionsLoadingTitle(for: language))
        } else if actions.isEmpty, let failure {
            Text(PrismCompactAttachmentMenuContract.failureTitle(failure, for: language))
                .accessibilityIdentifier("prism-mode-actions-unavailable")
            retryButton
        } else if actions.isEmpty {
            Text(PrismCompactAttachmentMenuContract.noActionsTitle(for: language))
        } else {
            ForEach(actions) { action in
                Button {
                    forwardActionSelection(action)
                } label: {
                    if selectedActionID == action.id {
                        Label(action.title, systemImage: "checkmark")
                    } else {
                        Text(action.title)
                    }
                }
                .accessibilityIdentifier(PrismCompactAttachmentMenuContract.actionMenuItemIdentifier(action.id))
                .help(action.hint)
            }
            if let failure {
                // The last good list stays usable; the warning says it is stale.
                Text(PrismCompactAttachmentMenuContract.staleActionsTitle(for: language))
                    .accessibilityIdentifier("prism-mode-actions-stale")
                retryButton
            }
        }
    }

    @ViewBuilder
    private var retryButton: some View {
        Button(PrismCompactAttachmentMenuContract.retryTitle(for: language)) {
            forwardRetry()
        }
        .accessibilityIdentifier("prism-mode-actions-retry")
        .disabled(isLoadingActions)
    }

    func forwardSelection(_ kind: ComposerAttachmentKind) {
        onSelect(kind)
    }

    func forwardActionSelection(_ action: PrismModeAction) {
        onSelectAction?(action)
    }

    func forwardRetry() {
        onRetryActions?()
    }
}
