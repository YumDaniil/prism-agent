import AppKit
import SwiftUI

/// Find-in-conversation strip above the transcript.
struct PrismTranscriptSearchBar: View {
    @Binding var query: String
    let matchCount: Int
    /// Zero-based index of the active match.
    let currentIndex: Int
    let language: AppLanguage
    let accent: String
    let onPrevious: () -> Void
    let onNext: () -> Void
    let onClose: () -> Void

    @FocusState private var isFieldFocused: Bool

    private var counterText: String {
        guard matchCount > 0 else {
            return language.localized(russian: "Нет совпадений", english: "No matches")
        }
        return "\(min(currentIndex + 1, matchCount)) \(language.localized(russian: "из", english: "of")) \(matchCount)"
    }

    var body: some View {
        HStack(spacing: 8) {
            Image(systemName: "magnifyingglass")
                .font(.system(size: 11))
                .foregroundStyle(PrismColors.dim)

            TextField(
                language.localized(russian: "Поиск по переписке", english: "Search this conversation"),
                text: $query
            )
            .textFieldStyle(.plain)
            .font(.system(size: 11))
            .focused($isFieldFocused)
            .accessibilityIdentifier("prism-transcript-search-field")
            .onSubmit { onNext() }

            Text(counterText)
                .font(.system(size: 9, design: .monospaced))
                .foregroundStyle(matchCount > 0 ? PrismColors.muted : PrismColors.dim)
                .monospacedDigit()

            Button(action: onPrevious) {
                Image(systemName: "chevron.up").font(.system(size: 9, weight: .semibold))
            }
            .buttonStyle(.plain)
            .foregroundStyle(PrismColors.muted)
            .disabled(matchCount == 0)
            .help(language.localized(russian: "Предыдущее совпадение", english: "Previous match"))
            .accessibilityIdentifier("prism-transcript-search-previous")

            Button(action: onNext) {
                Image(systemName: "chevron.down").font(.system(size: 9, weight: .semibold))
            }
            .buttonStyle(.plain)
            .foregroundStyle(PrismColors.muted)
            .disabled(matchCount == 0)
            .help(language.localized(russian: "Следующее совпадение", english: "Next match"))
            .accessibilityIdentifier("prism-transcript-search-next")

            Button(action: onClose) {
                Image(systemName: "xmark").font(.system(size: 9, weight: .semibold))
            }
            .buttonStyle(.plain)
            .foregroundStyle(PrismColors.dim)
            .help(language.localized(russian: "Закрыть поиск", english: "Close search"))
            .accessibilityIdentifier("prism-transcript-search-close")
        }
        .padding(.horizontal, 10)
        .frame(height: 30)
        .background(PrismColors.surface, in: RoundedRectangle(cornerRadius: 7))
        .overlay(RoundedRectangle(cornerRadius: 7).stroke(Color(prismHex: accent).opacity(0.25), lineWidth: 1))
        .padding(.horizontal, 22)
        .padding(.vertical, 6)
        .background(PrismColors.background)
        .onAppear {
            // ⌘F is an explicit request for the find field: returning to the
            // window must not move the caret to the composer while it is open.
            PrismComposerFocusCenter.shared.noteFieldOpenedByUser()
            isFieldFocused = true
        }
    }
}

/// Inline editor shown instead of a user message while it is being changed.
struct PrismMessageEditorRow: View {
    @Binding var text: String
    let language: AppLanguage
    let accent: String
    let canSubmit: Bool
    let onCancel: () -> Void
    let onSubmit: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(language.localized(russian: "Изменить сообщение", english: "Edit message"))
                .font(.system(size: 10, weight: .semibold))
                .foregroundStyle(PrismColors.muted)

            TextEditor(text: $text)
                .scrollContentBackground(.hidden)
                .font(.system(size: 13))
                .foregroundStyle(PrismColors.text)
                .padding(.horizontal, 8)
                .padding(.vertical, 6)
                .frame(minHeight: 64, maxHeight: 160)
                .background(PrismColors.surface, in: RoundedRectangle(cornerRadius: 6))
                .overlay(RoundedRectangle(cornerRadius: 6).stroke(Color(prismHex: accent).opacity(0.35), lineWidth: 1))
                .accessibilityIdentifier("prism-message-editor-field")

            Text(language.localized(
                russian: "Новый текст заменит сообщение здесь и уйдёт в Prism Core новым запросом.",
                english: "The new text replaces the message here and is sent to Prism Core as a new request."
            ))
            .font(.system(size: 9))
            .foregroundStyle(PrismColors.dim)
            .fixedSize(horizontal: false, vertical: true)

            HStack(spacing: 8) {
                Spacer(minLength: 0)
                Button(language.localized(russian: "Отмена", english: "Cancel"), action: onCancel)
                    .buttonStyle(.bordered)
                    .controlSize(.small)
                Button(language.localized(russian: "Отправить", english: "Send"), action: onSubmit)
                    .buttonStyle(.borderedProminent)
                    .tint(Color(prismHex: accent))
                    .controlSize(.small)
                    .disabled(!canSubmit || text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    .accessibilityIdentifier("prism-message-editor-send")
            }
        }
        .padding(12)
        .frame(maxWidth: 680, alignment: .leading)
        .background(PrismColors.surfaceRaised, in: RoundedRectangle(cornerRadius: 8))
        .overlay(RoundedRectangle(cornerRadius: 8).stroke(Color(prismHex: accent).opacity(0.22), lineWidth: 1))
        .frame(maxWidth: .infinity, alignment: .trailing)
    }
}

/// Secondary row actions: retry, edit, branch, export.
struct PrismMessageActionMenu: View {
    let language: AppLanguage
    let canRetry: Bool
    let canEdit: Bool
    let onRetry: () -> Void
    let onEdit: () -> Void
    let onBranch: () -> Void
    let onExport: (PrismResponseExportFormat) -> Void

    var body: some View {
        Menu {
            if canRetry {
                Button(action: onRetry) {
                    Label(language.localized(russian: "Повторить", english: "Retry"), systemImage: "arrow.clockwise")
                }
                .accessibilityIdentifier("prism-message-retry")
            }
            if canEdit {
                Button(action: onEdit) {
                    Label(language.localized(russian: "Изменить", english: "Edit"), systemImage: "pencil")
                }
                .accessibilityIdentifier("prism-message-edit")
            }
            Button(action: onBranch) {
                Label(language.localized(russian: "Ветка от сообщения", english: "Branch from message"), systemImage: "arrow.triangle.branch")
            }
            .accessibilityIdentifier("prism-message-branch")
            Divider()
            ForEach(PrismResponseExportFormat.allCases) { format in
                Button {
                    onExport(format)
                } label: {
                    Label(format.actionTitle(in: language), systemImage: format == .pdf ? "doc.richtext" : "doc.text")
                }
                .accessibilityIdentifier("prism-message-export-\(format.rawValue)")
            }
        } label: {
            Image(systemName: "ellipsis")
                .font(.system(size: 10, weight: .semibold))
                .foregroundStyle(PrismColors.muted)
                .frame(width: 18, height: 18)
                .contentShape(Rectangle())
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .fixedSize()
        .help(language.localized(russian: "Действия с сообщением", english: "Message actions"))
        .accessibilityIdentifier("prism-message-actions")
    }
}

/// Banner shown when the model hands over a newer release.
struct PrismUpdateBannerHost: View {
    @ObservedObject var center: PrismUpdateCenter
    let language: AppLanguage
    var accent: Color = Color(red: 0.84, green: 0.84, blue: 0.84)

    var body: some View {
        if let notice = center.visibleNotice {
            PrismUpdateBanner(
                notice: notice,
                language: language,
                accent: accent,
                onDownload: { _ = center.download() },
                onLater: { center.dismissCurrent() }
            )
            .padding(.horizontal, 30)
            .padding(.bottom, 10)
            .transition(.opacity.combined(with: .offset(y: 6)))
            .animation(.easeOut(duration: 0.2), value: center.isVisible)
        }
    }
}

struct PrismUpdateBanner: View {
    let notice: PrismUpdateNotice
    let language: AppLanguage
    var accent: Color = Color(red: 0.84, green: 0.84, blue: 0.84)
    let onDownload: () -> Void
    let onLater: () -> Void

    var body: some View {
        HStack(spacing: 10) {
            Image(systemName: "arrow.down.circle")
                .font(.system(size: 13, weight: .medium))
                .foregroundStyle(accent)

            VStack(alignment: .leading, spacing: 2) {
                Text(language.localized(russian: "Доступно обновление", english: "Update available"))
                    .font(.system(size: 10.5, weight: .semibold))
                    .foregroundStyle(PrismColors.text)
                Text(messageText)
                    .font(.system(size: 9.5))
                    .foregroundStyle(PrismColors.muted)
                    .lineLimit(2)
                    .fixedSize(horizontal: false, vertical: true)
            }

            Spacer(minLength: 8)

            Button(action: onLater) {
                Text(language.localized(russian: "Позже", english: "Later"))
                    .font(.system(size: 10, weight: .medium))
                    .foregroundStyle(PrismColors.muted)
                    .padding(.horizontal, 10)
                    .frame(height: 26)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("prism-update-banner-later")

            Button(action: onDownload) {
                Text(language.localized(russian: "Скачать", english: "Download"))
                    .font(.system(size: 10, weight: .semibold))
                    .foregroundStyle(Color.black.opacity(0.85))
                    .padding(.horizontal, 12)
                    .frame(height: 26)
                    .background(accent, in: RoundedRectangle(cornerRadius: 6, style: .continuous))
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .disabled(notice.downloadURL == nil)
            .opacity(notice.downloadURL == nil ? 0.5 : 1)
            .accessibilityIdentifier("prism-update-banner-download")
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 9)
        .background(PrismColors.surfaceRaised, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 8, style: .continuous)
                .stroke(accent.opacity(0.28), lineWidth: 1)
        )
        .accessibilityIdentifier("prism-update-banner")
    }

    private var messageText: String {
        let base = language.localized(
            russian: "Версия \(notice.displayVersion) готова к загрузке.",
            english: "Version \(notice.displayVersion) is ready to download."
        )
        guard let notes = notice.notes?.trimmingCharacters(in: .whitespacesAndNewlines), !notes.isEmpty else {
            return base
        }
        return "\(base) \(notes)"
    }
}

/// Shown while files hover over the window.
struct PrismDropOverlay: View {
    let language: AppLanguage
    let accent: String

    var body: some View {
        ZStack {
            RoundedRectangle(cornerRadius: 14)
                .fill(Color(prismHex: accent).opacity(0.06))
            RoundedRectangle(cornerRadius: 14)
                .strokeBorder(
                    Color(prismHex: accent).opacity(0.75),
                    style: StrokeStyle(lineWidth: 1.5, dash: [7, 5])
                )
            VStack(spacing: 7) {
                Image(systemName: "paperclip")
                    .font(.system(size: 18, weight: .medium))
                Text(language.localized(russian: "Отпустите файлы, чтобы прикрепить", english: "Drop files to attach"))
                    .font(.system(size: 11, weight: .medium))
                Text(language.localized(
                    russian: "Можно перетащить файлы и папки",
                    english: "Files and folders are supported"
                ))
                .font(.system(size: 9))
                .opacity(0.75)
            }
            .foregroundStyle(Color(prismHex: accent))
        }
        .padding(14)
        .allowsHitTesting(false)
        .transition(.opacity)
    }
}
