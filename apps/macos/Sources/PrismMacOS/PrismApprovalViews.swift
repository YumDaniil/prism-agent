import SwiftUI

#if PRISM_PRIVATE_BETA
/// Thin strip above the composer while the launch-time Keychain read runs.
struct PrismKeychainStatusStrip: View {
    let language: AppLanguage
    var accent: Color = PrismDefaultAccent.color

    private var copy: PrismKeychainAccessCopy { PrismKeychainAccessCopy(language: language) }

    var body: some View {
        HStack(spacing: 9) {
            ProgressView()
                .controlSize(.small)
                .tint(accent)
            Text(copy.loading)
                .prismFont(size: 10, weight: .medium)
                .foregroundStyle(PrismColors.muted)
            Spacer(minLength: 0)
        }
        .prismPadding(.horizontal, 12)
        .prismPadding(.vertical, 8)
        .background(accent.opacity(0.05), in: RoundedRectangle(cornerRadius: 8))
        .overlay(RoundedRectangle(cornerRadius: 8).stroke(accent.opacity(0.14), lineWidth: 1))
        .accessibilityIdentifier("prism.keychain.loading")
    }
}

/// Modal explanation shown when macOS refused (or never answered) the read.
struct PrismKeychainAccessPromptView: View {
    let language: AppLanguage
    let state: PrismKeychainAccessState
    let failure: PrismKeychainAccessError?
    let onRetry: () -> Void
    let onDismiss: () -> Void

    private var copy: PrismKeychainAccessCopy { PrismKeychainAccessCopy(language: language) }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 10) {
                Image(systemName: "key.slash")
                    .font(.system(size: 18, weight: .medium))
                    .foregroundStyle(.orange)
                Text(copy.promptTitle)
                    .font(.system(size: 15, weight: .semibold))
            }

            Text(copy.statusMessage(for: failure))
                .font(.system(size: 12))
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)

            HStack(spacing: 10) {
                if state == .loading {
                    ProgressView()
                        .controlSize(.small)
                }
                Spacer(minLength: 0)
                Button(copy.later, action: onDismiss)
                    .keyboardShortcut(.cancelAction)
                Button(copy.retry, action: onRetry)
                    .keyboardShortcut(.defaultAction)
                    .disabled(state == .loading)
            }
        }
        .padding(22)
        .frame(width: 470, alignment: .leading)
        .accessibilityIdentifier("prism.keychain.prompt")
    }
}
#endif

/// One expired / undelivered approval, rendered under the chat transcript.
struct PrismApprovalNoticeRow: View {
    let notice: PrismApprovalNotice
    let language: AppLanguage
    var accent: String = "#D6D6D6"
    let onShowAgain: () -> Void

    private var copy: PrismApprovalCopy { PrismApprovalCopy(language: language) }

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: notice.kind.isDeliveryFailure
                  ? "exclamationmark.bubble"
                  : "clock.badge.exclamationmark")
                .foregroundStyle(notice.kind.isDeliveryFailure ? Color.orange : PrismColors.muted)
            VStack(alignment: .leading, spacing: 7) {
                Text(notice.message)
                    .prismFont(size: 11, weight: .medium)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                Button(copy.showAgain, action: onShowAgain)
                    .prismButtonStyle(.bordered)
                    .tint(Color(hex: accent))
                    .accessibilityIdentifier("prism.approval.showAgain")
            }
            Spacer(minLength: 0)
        }
        .prismPadding(11)
        .background(PrismColors.surfaceRaised, in: RoundedRectangle(cornerRadius: 8))
        .overlay(RoundedRectangle(cornerRadius: 8).stroke(PrismColors.line, lineWidth: 1))
        .accessibilityIdentifier("prism.approval.notice")
    }
}

/// Read-only card reopened by «Показать снова» after the 3-minute wait.
struct PrismExpiredApprovalCard: View {
    let request: PrismApprovalRequest
    let language: AppLanguage
    var accent: String = "#D6D6D6"
    let onDismiss: () -> Void

    private var copy: PrismApprovalCopy { PrismApprovalCopy(language: language) }

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: "clock.badge.exclamationmark")
                .foregroundStyle(Color(hex: accent))
            VStack(alignment: .leading, spacing: 6) {
                Text(language.localized(
                    russian: "Prism Core запросил подтверждение",
                    english: "Prism Core requested approval"
                ))
                .prismFont(size: 12, weight: .semibold)

                if !request.description.isEmpty {
                    Text(request.description).prismFont(size: 10).textSelection(.enabled)
                }
                if !request.command.isEmpty {
                    Text(request.command)
                        .prismFont(size: 10, design: .monospaced)
                        .textSelection(.enabled)
                }
                if let toolName = request.toolName {
                    Text(toolName).prismFont(size: 9).foregroundStyle(.secondary)
                }
                Text(copy.expiredNote)
                    .prismFont(size: 10)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                Button(copy.hide, action: onDismiss)
                    .prismButtonStyle(.borderless)
                    .foregroundStyle(.secondary)
            }
            Spacer(minLength: 0)
        }
        .prismPadding(13)
        .background(Color(hex: accent).opacity(0.05), in: RoundedRectangle(cornerRadius: 9))
        .overlay(RoundedRectangle(cornerRadius: 9).stroke(Color(hex: accent).opacity(0.14), lineWidth: 1))
        .accessibilityIdentifier("prism.approval.expiredCard")
    }
}
