import Foundation
import SwiftUI

/// Editable mail account fields returned by ``prism.mail.get_config``.
///
/// The password is deliberately absent: it lives only in the macOS Keychain
/// and the RPC reports just ``passwordSaved``.
public struct PrismMailSettings: Equatable, Sendable {
    public var host: String
    public var port: Int
    public var username: String
    public var smtpHost: String
    public var smtpPort: Int
    public var fromAddress: String
    public var mailbox: String
    public var passwordSaved: Bool
    public var isConfigured: Bool

    public init(
        host: String = "",
        port: Int = 993,
        username: String = "",
        smtpHost: String = "",
        smtpPort: Int = 465,
        fromAddress: String = "",
        mailbox: String = "INBOX",
        passwordSaved: Bool = false,
        isConfigured: Bool = false
    ) {
        self.host = host
        self.port = port
        self.username = username
        self.smtpHost = smtpHost
        self.smtpPort = smtpPort
        self.fromAddress = fromAddress
        self.mailbox = mailbox
        self.passwordSaved = passwordSaved
        self.isConfigured = isConfigured
    }

    public static let empty = PrismMailSettings()

    init(rpc result: [String: Any]) throws {
        guard let host = result["host"] as? String,
              let port = result["port"] as? Int,
              let username = result["username"] as? String,
              let smtpHost = result["smtp_host"] as? String,
              let smtpPort = result["smtp_port"] as? Int,
              let fromAddress = result["from"] as? String,
              let mailbox = result["mailbox"] as? String,
              let passwordSaved = result["password_saved"] as? Bool else {
            throw PrismCoreServiceError.invalidResponse("prism.mail.get_config omitted account fields")
        }
        self.init(
            host: host,
            port: port,
            username: username,
            smtpHost: smtpHost,
            smtpPort: smtpPort,
            fromAddress: fromAddress,
            mailbox: mailbox,
            passwordSaved: passwordSaved,
            isConfigured: result["configured"] as? Bool ?? false
        )
    }
}

/// Result of ``prism.mail.test``: login + LIST succeeded or a coded failure.
public struct PrismMailTestOutcome: Equatable, Sendable {
    public let ok: Bool
    public let folderCount: Int
    public let folders: [String]
    public let code: String
    public let detail: String

    public init(ok: Bool, folderCount: Int = 0, folders: [String] = [], code: String = "", detail: String = "") {
        self.ok = ok
        self.folderCount = folderCount
        self.folders = folders
        self.code = code
        self.detail = detail
    }

    init(rpc result: [String: Any]) throws {
        guard let ok = result["ok"] as? Bool else {
            throw PrismCoreServiceError.invalidResponse("prism.mail.test omitted ok")
        }
        let count = result["folder_count"] as? Int ?? 0
        let folders = result["folders"] as? [String] ?? []
        let code = result["code"] as? String ?? ""
        let detail = result["message"] as? String ?? result["error"] as? String ?? ""
        self.init(ok: ok, folderCount: count, folders: folders, code: code, detail: detail)
    }
}

/// Stable local validation results so the view owns all localization.
public enum PrismMailSettingsValidation: Equatable, Sendable {
    case hostRequired
    case usernameRequired
    case invalidIMAPPort
    case invalidSMTPPort
}

/// Injectable service seam: production uses ``PrismCoreService``, tests use closures.
public struct PrismMailSettingsService: Sendable {
    public var load: @Sendable () async throws -> PrismMailSettings
    public var save: @Sendable (PrismMailSettings, String?) async throws -> PrismMailSettings
    public var test: @Sendable (PrismMailSettings, String?) async throws -> PrismMailTestOutcome

    public init(
        load: @escaping @Sendable () async throws -> PrismMailSettings,
        save: @escaping @Sendable (PrismMailSettings, String?) async throws -> PrismMailSettings,
        test: @escaping @Sendable (PrismMailSettings, String?) async throws -> PrismMailTestOutcome
    ) {
        self.load = load
        self.save = save
        self.test = test
    }

    public init(service: any PrismCoreService) {
        self.init(
            load: { try await service.mailSettings() },
            save: { settings, password in try await service.saveMailSettings(settings, password: password) },
            test: { settings, password in try await service.testMailSettings(settings, password: password) }
        )
    }
}

/// Settings state. The password draft is write-only: it is sent once to Core,
/// cleared on success and never mirrored into ``settings`` or an error.
@MainActor
public final class PrismMailSettingsModel: ObservableObject {
    @Published public var settings: PrismMailSettings = .empty
    @Published public var passwordDraft: String = ""
    @Published public private(set) var isLoading = false
    @Published public private(set) var isSaving = false
    @Published public private(set) var isTesting = false
    @Published public private(set) var didSave = false
    @Published public private(set) var errorMessage: String?
    @Published public private(set) var validation: PrismMailSettingsValidation?
    @Published public private(set) var testOutcome: PrismMailTestOutcome?

    private let service: PrismMailSettingsService
    private var hasLoaded = false

    public init(service: PrismMailSettingsService) {
        self.service = service
    }

    public convenience init(service: any PrismCoreService) {
        self.init(service: PrismMailSettingsService(service: service))
    }

    public func loadIfNeeded() async {
        guard !hasLoaded else { return }
        await load()
    }

    public func load() async {
        guard !isLoading else { return }
        isLoading = true
        errorMessage = nil
        defer { isLoading = false }
        do {
            settings = try await service.load()
            hasLoaded = true
        } catch {
            errorMessage = Self.message(for: error)
        }
    }

    public func save() async {
        guard !isSaving else { return }
        didSave = false
        validation = validate()
        guard validation == nil else { return }
        isSaving = true
        errorMessage = nil
        defer { isSaving = false }
        let password = passwordDraft.isEmpty ? nil : passwordDraft
        do {
            let saved = try await service.save(settings, password)
            settings = saved
            passwordDraft = ""
            didSave = true
        } catch {
            errorMessage = Self.message(for: error)
        }
    }

    public func testConnection() async {
        guard !isTesting else { return }
        validation = validate()
        guard validation == nil else { return }
        isTesting = true
        errorMessage = nil
        testOutcome = nil
        defer { isTesting = false }
        let password = passwordDraft.isEmpty ? nil : passwordDraft
        do {
            testOutcome = try await service.test(settings, password)
        } catch {
            errorMessage = Self.message(for: error)
        }
    }

    private func validate() -> PrismMailSettingsValidation? {
        if settings.host.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            return .hostRequired
        }
        if settings.username.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            return .usernameRequired
        }
        if !(1...65535).contains(settings.port) {
            return .invalidIMAPPort
        }
        if !(1...65535).contains(settings.smtpPort) {
            return .invalidSMTPPort
        }
        return nil
    }

    private static func message(for error: Error) -> String {
        if let serviceError = error as? PrismCoreServiceError {
            return serviceError.description
        }
        if let described = error as? any CustomStringConvertible {
            return described.description
        }
        return error.localizedDescription
    }
}

/// The «Почта» settings section.
struct PrismMailSettingsView: View {
    @StateObject private var model: PrismMailSettingsModel
    let language: AppLanguage

    init(service: any PrismCoreService, language: AppLanguage) {
        _model = StateObject(wrappedValue: PrismMailSettingsModel(service: service))
        self.language = language
    }

    var body: some View {
        PrismScaledVStack(alignment: .leading, spacing: 12) {
            ControlCard(language.localized(russian: "Входящая почта (IMAP)", english: "Incoming mail (IMAP)")) {
                ControlSettingRow(
                    language.localized(russian: "Сервер IMAP", english: "IMAP host"),
                    language.localized(russian: "Например, imap.example.com.", english: "For example, imap.example.com.")
                ) {
                    field("imap.example.com", text: $model.settings.host, width: 250)
                        .accessibilityIdentifier("prism-mail-host")
                }
                ControlSettingRow(
                    language.localized(russian: "Порт IMAP", english: "IMAP port"),
                    language.localized(russian: "993 — SSL, 143 — STARTTLS.", english: "993 for SSL, 143 for STARTTLS.")
                ) {
                    portField($model.settings.port)
                        .accessibilityIdentifier("prism-mail-port")
                }
                ControlSettingRow(
                    language.localized(russian: "Логин", english: "Username"),
                    language.localized(russian: "Обычно полный адрес почты.", english: "Usually the full email address.")
                ) {
                    field("user@example.com", text: $model.settings.username, width: 250)
                        .accessibilityIdentifier("prism-mail-username")
                }
                ControlSettingRow(
                    language.localized(russian: "Папка по умолчанию", english: "Default mailbox"),
                    language.localized(russian: "Список и поиск начинаются с этой папки.", english: "Listing and search start in this mailbox.")
                ) {
                    field("INBOX", text: $model.settings.mailbox, width: 160)
                        .accessibilityIdentifier("prism-mail-mailbox")
                }
            }

            ControlCard(language.localized(russian: "Исходящая почта (SMTP)", english: "Outgoing mail (SMTP)")) {
                ControlSettingRow(
                    language.localized(russian: "Сервер SMTP", english: "SMTP host"),
                    language.localized(russian: "Пусто — используется сервер IMAP.", english: "Empty uses the IMAP host.")
                ) {
                    field("smtp.example.com", text: $model.settings.smtpHost, width: 250)
                        .accessibilityIdentifier("prism-mail-smtp-host")
                }
                ControlSettingRow(
                    language.localized(russian: "Порт SMTP", english: "SMTP port"),
                    language.localized(russian: "465 — SSL, 587 — STARTTLS.", english: "465 for SSL, 587 for STARTTLS.")
                ) {
                    portField($model.settings.smtpPort)
                        .accessibilityIdentifier("prism-mail-smtp-port")
                }
                ControlSettingRow(
                    language.localized(russian: "Адрес отправителя", english: "From address"),
                    language.localized(russian: "Пусто — используется логин.", english: "Empty uses the username.")
                ) {
                    field("user@example.com", text: $model.settings.fromAddress, width: 250)
                        .accessibilityIdentifier("prism-mail-from")
                }
            }

            ControlCard(language.localized(russian: "Пароль", english: "Password")) {
                ControlSettingRow(
                    language.localized(russian: "Пароль приложения", english: "App password"),
                    model.settings.passwordSaved
                        ? language.localized(russian: "Сохранён в Связке ключей. Значение не показывается.", english: "Saved in the Keychain. Its value is never shown.")
                        : language.localized(russian: "Ещё не сохранён. Введите пароль приложения.", english: "Not saved yet. Enter an app password.")
                ) {
                    SecureField(
                        language.localized(russian: "Новый пароль", english: "New password"),
                        text: $model.passwordDraft
                    )
                    .textFieldStyle(.plain)
                    .prismFont(size: 10, design: .monospaced)
                    .prismPadding(.horizontal, 8)
                    .prismFrame(width: 250, height: 26)
                    .background(PrismColors.background, in: RoundedRectangle(cornerRadius: 6))
                    .overlay(RoundedRectangle(cornerRadius: 6).stroke(PrismColors.line, lineWidth: 1))
                    .accessibilityIdentifier("prism-mail-password")
                }
                Text(language.localized(
                    russian: "Пароль сохраняется только в Связке ключей macOS и никогда не записывается в config.yaml, не возвращается в интерфейс и не попадает в журналы. Пустое поле сохраняет текущий пароль.",
                    english: "The password is stored only in the macOS Keychain. It is never written to config.yaml, returned to the interface, or logged. An empty field keeps the current password."
                ))
                .prismFont(size: 9).foregroundStyle(PrismColors.dim)
                .fixedSize(horizontal: false, vertical: true)
                .prismPadding(.horizontal, 13).prismPadding(.bottom, 11)
            }

            PrismScaledHStack(spacing: 8) {
                Button {
                    Task { await model.save() }
                } label: {
                    if model.isSaving { ProgressView().controlSize(.small) }
                    else { Text(language.localized(russian: "Сохранить", english: "Save")) }
                }
                .prismButtonStyle(.borderedProminent).controlSize(.small)
                .disabled(model.isSaving || model.isLoading)
                .accessibilityIdentifier("prism-mail-save")

                Button {
                    Task { await model.testConnection() }
                } label: {
                    if model.isTesting { ProgressView().controlSize(.small) }
                    else { Text(language.localized(russian: "Проверить подключение", english: "Check connection")) }
                }
                .prismButtonStyle(.bordered).controlSize(.small)
                .disabled(model.isTesting || model.isSaving)
                .accessibilityIdentifier("prism-mail-test")

                Button {
                    Task { await model.load() }
                } label: {
                    if model.isLoading { ProgressView().controlSize(.small) }
                    else { Text(language.localized(russian: "Обновить", english: "Refresh")) }
                }
                .prismButtonStyle(.bordered).controlSize(.small)
                .disabled(model.isLoading || model.isSaving || model.isTesting)
                .accessibilityIdentifier("prism-mail-refresh")

                if model.didSave {
                    Text(language.localized(russian: "Сохранено.", english: "Saved."))
                        .prismFont(size: 9).foregroundStyle(PrismColors.muted)
                        .accessibilityIdentifier("prism-mail-saved")
                }
                PrismScaledSpacer(minLength: 0)
            }

            statusContent

            Text(language.localized(
                russian: "Проверка выполняет вход по IMAP и запрашивает список папок. Письма не читаются и не отправляются.",
                english: "The check logs in over IMAP and requests the folder list. No message is read or sent."
            ))
            .prismFont(size: 9).foregroundStyle(PrismColors.dim)
            .fixedSize(horizontal: false, vertical: true)
        }
        .task { await model.loadIfNeeded() }
    }

    @ViewBuilder
    private var statusContent: some View {
        if let validation = model.validation {
            Text(validationText(validation))
                .prismFont(size: 9).foregroundStyle(Color(hex: "#D9635A"))
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("prism-mail-validation")
        }
        if let error = model.errorMessage {
            Text(language.localized(russian: "Ошибка: ", english: "Error: ") + error)
                .prismFont(size: 9).foregroundStyle(Color(hex: "#D9635A"))
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("prism-mail-error")
        }
        if let outcome = model.testOutcome {
            PrismScaledVStack(alignment: .leading, spacing: 3) {
                Text(outcome.ok ? successText(outcome) : failureText(outcome))
                    .prismFont(size: 10, weight: .medium)
                    .foregroundStyle(outcome.ok ? PrismColors.text : Color(hex: "#D9635A"))
                    .fixedSize(horizontal: false, vertical: true)
                if outcome.ok {
                    if !outcome.folders.isEmpty {
                        Text(outcome.folders.prefix(6).joined(separator: ", "))
                            .prismFont(size: 9, design: .monospaced)
                            .foregroundStyle(PrismColors.dim)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                } else if !outcome.detail.isEmpty {
                    Text(outcome.detail)
                        .prismFont(size: 9, design: .monospaced)
                        .foregroundStyle(PrismColors.dim)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .accessibilityIdentifier("prism-mail-test-result")
        }
    }

    private func field(_ placeholder: String, text: Binding<String>, width: CGFloat) -> some View {
        TextField(placeholder, text: text)
            .textFieldStyle(.plain)
            .prismFont(size: 10, design: .monospaced)
            .prismPadding(.horizontal, 8)
            .prismFrame(width: width, height: 26)
            .background(PrismColors.background, in: RoundedRectangle(cornerRadius: 6))
            .overlay(RoundedRectangle(cornerRadius: 6).stroke(PrismColors.line, lineWidth: 1))
    }

    private func portField(_ value: Binding<Int>) -> some View {
        TextField("", value: value, format: .number)
            .textFieldStyle(.plain)
            .prismFont(size: 10, design: .monospaced)
            .prismPadding(.horizontal, 8)
            .prismFrame(width: 86, height: 26)
            .background(PrismColors.background, in: RoundedRectangle(cornerRadius: 6))
            .overlay(RoundedRectangle(cornerRadius: 6).stroke(PrismColors.line, lineWidth: 1))
    }

    private func validationText(_ validation: PrismMailSettingsValidation) -> String {
        switch validation {
        case .hostRequired:
            return language.localized(russian: "Укажите сервер IMAP.", english: "Enter the IMAP host.")
        case .usernameRequired:
            return language.localized(russian: "Укажите логин.", english: "Enter the username.")
        case .invalidIMAPPort:
            return language.localized(russian: "Порт IMAP должен быть от 1 до 65535.", english: "The IMAP port must be between 1 and 65535.")
        case .invalidSMTPPort:
            return language.localized(russian: "Порт SMTP должен быть от 1 до 65535.", english: "The SMTP port must be between 1 and 65535.")
        }
    }

    private func successText(_ outcome: PrismMailTestOutcome) -> String {
        language.localized(russian: "Подключение установлено. Папок доступно: ", english: "Connection OK. Folders available: ") + "\(outcome.folderCount)"
    }

    private func failureText(_ outcome: PrismMailTestOutcome) -> String {
        switch outcome.code {
        case "auth_failed":
            return language.localized(russian: "Сервер отклонил вход. Проверьте логин и пароль приложения.", english: "The server rejected the login. Check the username and app password.")
        case "connection_failed":
            return language.localized(russian: "Не удалось подключиться. Проверьте сервер и порт.", english: "Could not connect. Check the host and port.")
        case "tls_required":
            return language.localized(russian: "Не удалось установить защищённое соединение. Проверьте порт и TLS.", english: "A secure connection could not be established. Check the port and TLS.")
        case "config_missing":
            return language.localized(russian: "Укажите сервер, логин и пароль.", english: "Enter the host, username, and password.")
        case "keychain_denied":
            return language.localized(russian: "macOS не разрешила доступ к Связке ключей.", english: "macOS did not allow access to the Keychain.")
        case "keychain_timeout":
            return language.localized(russian: "Связка ключей не ответила вовремя.", english: "The Keychain did not respond in time.")
        default:
            return language.localized(russian: "Проверка не удалась.", english: "The check failed.")
        }
    }
}
