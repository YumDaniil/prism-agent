import SwiftUI

/// One source of truth for the automatic-approval warning.
///
/// The chat strip and the Settings card must say the same thing: before
/// 0.1.6.3 the switch silently skipped every confirmation card while the chat
/// showed nothing, so the owner could not tell why approvals had stopped.
struct PrismAutoApproveCopy {
    let language: AppLanguage

    /// The phrase pinned above every chat while the switch is on.
    var title: String {
        language.localized(
            russian: "Все действия выполняются без подтверждения",
            english: "Every action runs without confirmation"
        )
    }

    /// The stronger phrase used only when full auto-approval is on.
    var fullTitle: String {
        language.localized(
            russian: "Все действия, включая удаление, выполняются без подтверждения",
            english: "Every action, including deletion, runs without confirmation"
        )
    }

    /// One-sentence explanation of what stops appearing.
    var detail: String {
        language.localized(
            russian: "Карточки подтверждений не появляются: файлы, команды терминала, навыки, память и браузер выполняются сразу.",
            english: "Confirmation cards never appear: file changes, terminal commands, skills, memory, and browser actions run immediately."
        )
    }

    /// Explanation for the full-auto state: the floor is gone too.
    var fullDetail: String {
        language.localized(
            russian: "Карточки подтверждений не появляются: в том числе удаление файлов, rm -rf, kill процессов и откат git выполняются сразу.",
            english: "Confirmation cards never appear: deleting files, rm -rf, killing processes, and git rollback also run immediately."
        )
    }

    /// Security warning shared verbatim by the chat strip and Settings.
    var warning: String {
        language.localized(
            russian: "⚠️ Это снижает безопасность: модель может менять файлы и выполнять команды без вашего контроля. Каждое автоодобрение записывается в журнал Prism Core.",
            english: "⚠️ This lowers security: the model can change files and run commands without your control. Every automatic approval is written to the Prism Core journal."
        )
    }

    /// Security warning for full auto-approval, where nothing can be undone.
    var fullWarning: String {
        language.localized(
            russian: "⚠️ Полное автоодобрение: удаление, kill и откат git выполняются без подтверждения и не могут быть отменены. Каждое автоодобрение записывается в журнал Prism Core.",
            english: "⚠️ Full automatic approval: deletion, kill, and git rollback run without confirmation and cannot be undone. Every automatic approval is written to the Prism Core journal."
        )
    }

    /// Settings-only state line while the switch is off.
    var disabledTitle: String {
        language.localized(
            russian: "Автоодобрение выключено: подтверждения снова появляются",
            english: "Automatic approval is off: confirmation cards are back"
        )
    }

    /// Settings-only warning while the switch is off, in the future tense.
    var disabledWarning: String {
        language.localized(
            russian: "⚠️ Включение автоодобрения снизит безопасность: модель сможет менять файлы и выполнять команды без вашего контроля.",
            english: "⚠️ Turning automatic approval on will lower security: the model will be able to change files and run commands without your control."
        )
    }

    /// Red warning shown under the second Settings switch, before it is enabled.
    var irreversibleSettingWarning: String {
        language.localized(
            russian: "⚠️ Удаление файлов, kill процессов и откат git будут выполняться без подтверждения. Эти действия нельзя отменить.",
            english: "⚠️ Deleting files, killing processes, and git rollback will run without confirmation. These actions cannot be undone."
        )
    }

    var disableAction: String {
        language.localized(russian: "Выключить", english: "Turn off")
    }

    var settingsAction: String {
        language.localized(russian: "Настройки…", english: "Settings…")
    }

    /// Chat-strip title for the current depth of the switch.
    func chatTitle(irreversible: Bool) -> String {
        irreversible ? fullTitle : title
    }

    func chatDetail(irreversible: Bool) -> String {
        irreversible ? fullDetail : detail
    }

    func chatWarning(irreversible: Bool) -> String {
        irreversible ? fullWarning : warning
    }

    /// Title the Settings card shows next to the master switch.
    func settingsTitle(isEnabled: Bool, irreversible: Bool = false) -> String {
        guard isEnabled else { return disabledTitle }
        return irreversible ? fullTitle : title
    }

    func settingsDetail(irreversible: Bool) -> String {
        irreversible ? fullDetail : detail
    }

    func settingsWarning(isEnabled: Bool, irreversible: Bool) -> String {
        guard isEnabled else { return disabledWarning }
        return irreversible ? fullWarning : warning
    }
}

/// Visibility rule for the persistent chat strip.
///
/// The strip is a direct mirror of the saved switch: there is no separate
/// "dismissed" state, so turning the switch on or off updates the chat in the
/// same render pass.
enum PrismAutoApproveBannerPresentation {
    static func isVisible(
        autoApproveAllActions: Bool,
        autoApproveIrreversible: Bool = false
    ) -> Bool {
        autoApproveAllActions
    }
}

enum PrismAutoApprovePalette {
    static let tint = Color(hex: "#D9635A")
}

/// Persistent strip shown above the transcript of every chat while
/// automatic approval is on.
///
/// It is deliberately a thin, non-modal row: it never covers the composer or
/// the transcript and offers both an immediate way out (the switch off) and a
/// route to the full explanation in Settings.
struct PrismAutoApproveBanner: View {
    let language: AppLanguage
    var accent: Color = PrismDefaultAccent.color
    /// True only when full auto-approval is on; changes the strip's wording.
    var autoApproveIrreversible: Bool = false
    let onDisable: () -> Void
    let onOpenSettings: () -> Void

    private var copy: PrismAutoApproveCopy { PrismAutoApproveCopy(language: language) }
    private var isFullAutoApproval: Bool { autoApproveIrreversible }

    var body: some View {
        HStack(alignment: .center, spacing: 10) {
            Image(systemName: "exclamationmark.shield.fill")
                .font(.system(size: 13, weight: .semibold))
                .foregroundStyle(PrismAutoApprovePalette.tint)

            VStack(alignment: .leading, spacing: 2) {
                Text(copy.chatTitle(irreversible: isFullAutoApproval))
                    .prismFont(size: 11, weight: .semibold)
                    .foregroundStyle(PrismAutoApprovePalette.tint)
                    .lineLimit(2)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("prism-auto-approve-banner-title")
                Text(copy.chatDetail(irreversible: isFullAutoApproval))
                    .prismFont(size: 9)
                    .foregroundStyle(PrismColors.muted)
                    .lineLimit(2)
                    .fixedSize(horizontal: false, vertical: true)
            }

            Spacer(minLength: 8)

            Button(copy.disableAction, action: onDisable)
                .prismButtonStyle(.borderedProminent)
                .tint(PrismAutoApprovePalette.tint)
                .controlSize(.small)
                .help(copy.chatWarning(irreversible: isFullAutoApproval))
                .accessibilityIdentifier("prism-auto-approve-banner-disable")

            Button(copy.settingsAction, action: onOpenSettings)
                .prismButtonStyle(.bordered)
                .tint(accent)
                .controlSize(.small)
                .accessibilityIdentifier("prism-auto-approve-banner-settings")
        }
        .prismPadding(.horizontal, 12)
        .prismPadding(.vertical, 8)
        .background(
            PrismAutoApprovePalette.tint.opacity(0.10),
            in: RoundedRectangle(cornerRadius: 8, style: .continuous)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 8, style: .continuous)
                .stroke(PrismAutoApprovePalette.tint.opacity(0.32), lineWidth: 1)
        )
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("prism-auto-approve-banner")
        .transition(.opacity.combined(with: .move(edge: .top)))
    }
}

/// The same information and warning, rendered under the Settings switch.
struct PrismAutoApproveSettingsNotice: View {
    let language: AppLanguage
    let isEnabled: Bool
    /// True only when the second switch is also on.
    var isIrreversibleEnabled: Bool = false

    private var copy: PrismAutoApproveCopy { PrismAutoApproveCopy(language: language) }
    private var isFullAutoApproval: Bool { isEnabled && isIrreversibleEnabled }
    private var tint: Color { isEnabled ? PrismAutoApprovePalette.tint : PrismColors.muted }

    var body: some View {
        HStack(alignment: .top, spacing: 9) {
            Image(systemName: isEnabled ? "exclamationmark.shield.fill" : "checkmark.shield")
                .prismFont(size: 12, weight: .semibold)
                .foregroundStyle(tint)

            VStack(alignment: .leading, spacing: 4) {
                Text(copy.settingsTitle(isEnabled: isEnabled, irreversible: isFullAutoApproval))
                    .prismFont(size: 10.5, weight: .semibold)
                    .foregroundStyle(tint)
                    .fixedSize(horizontal: false, vertical: true)
                if isEnabled {
                    Text(copy.settingsDetail(irreversible: isFullAutoApproval))
                        .prismFont(size: 9)
                        .foregroundStyle(PrismColors.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Text(copy.settingsWarning(isEnabled: isEnabled, irreversible: isFullAutoApproval))
                    .prismFont(size: 9)
                    .foregroundStyle(isEnabled ? PrismAutoApprovePalette.tint : PrismColors.dim)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("prism-auto-approve-all-actions-warning")
            }

            Spacer(minLength: 0)
        }
        .prismPadding(11)
        .background(
            (isEnabled ? PrismAutoApprovePalette.tint.opacity(0.10) : Color.white.opacity(0.03)),
            in: RoundedRectangle(cornerRadius: 8, style: .continuous)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 8, style: .continuous)
                .stroke(
                    isEnabled ? PrismAutoApprovePalette.tint.opacity(0.32) : Color.white.opacity(0.08),
                    lineWidth: 1
                )
        )
        .prismPadding(.horizontal, 13)
        .prismPadding(.bottom, 10)
        .accessibilityIdentifier("prism-auto-approve-settings-notice")
    }
}
