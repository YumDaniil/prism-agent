import XCTest
@testable import PrismMacOS

/// Records RPC requests without capturing mutable state in a @Sendable closure.
private final class MailRPCProbe: @unchecked Sendable {
    private let lock = NSLock()
    private var storage: [PrismRPCRequest] = []

    var requests: [PrismRPCRequest] {
        lock.lock()
        defer { lock.unlock() }
        return storage
    }

    func record(_ request: PrismRPCRequest) {
        lock.lock()
        storage.append(request)
        lock.unlock()
    }
}

private func mailPayload(passwordSaved: Bool = true, configured: Bool = true) -> [String: Any] {
    [
        "host": "imap.example.com",
        "port": 993,
        "username": "user@example.com",
        "smtp_host": "smtp.example.com",
        "smtp_port": 465,
        "from": "user@example.com",
        "mailbox": "INBOX",
        "password_saved": passwordSaved,
        "password_source": passwordSaved ? "keychain" : "env",
        "configured": configured
    ]
}

@MainActor
final class PrismMailSettingsTests: XCTestCase {
    func testGetConfigDecodesFieldsAndIgnoresAnyPasswordField() async throws {
        var payload = mailPayload()
        // A defensive fixture: even if a future Core response tried to carry a
        // password, the UI model must not acquire a place to store it.
        payload["password"] = "should-never-reach-the-ui"
        let client = PrismCoreServiceClient { request in
            XCTAssertEqual(request.method, "prism.mail.get_config")
            return payload
        }

        let settings = try await client.mailSettings()

        XCTAssertEqual(settings.host, "imap.example.com")
        XCTAssertEqual(settings.port, 993)
        XCTAssertEqual(settings.username, "user@example.com")
        XCTAssertEqual(settings.smtpHost, "smtp.example.com")
        XCTAssertEqual(settings.smtpPort, 465)
        XCTAssertEqual(settings.fromAddress, "user@example.com")
        XCTAssertEqual(settings.mailbox, "INBOX")
        XCTAssertTrue(settings.passwordSaved)
        XCTAssertTrue(settings.isConfigured)
        XCTAssertFalse(String(describing: settings).contains("should-never-reach-the-ui"))
    }

    func testSaveSendsPasswordOnceAndClearsTheDraft() async throws {
        let probe = MailRPCProbe()
        let client = PrismCoreServiceClient { request in
            probe.record(request)
            if request.method == "prism.mail.set_config" {
                return mailPayload(passwordSaved: true)
            }
            return mailPayload()
        }
        let model = PrismMailSettingsModel(service: client)
        model.settings = PrismMailSettings(
            host: "imap.example.com",
            port: 993,
            username: "user@example.com",
            smtpHost: "smtp.example.com",
            smtpPort: 465,
            fromAddress: "user@example.com",
            mailbox: "INBOX"
        )
        model.passwordDraft = "app-specific-secret"

        await model.save()

        XCTAssertTrue(model.didSave)
        XCTAssertTrue(model.settings.passwordSaved)
        XCTAssertTrue(model.passwordDraft.isEmpty, "the draft must be cleared after Core accepts it")
        XCTAssertFalse(String(describing: model.settings).contains("app-specific-secret"))

        let save = try XCTUnwrap(probe.requests.first { $0.method == "prism.mail.set_config" })
        XCTAssertEqual(save.params["password"] as? String, "app-specific-secret")
        XCTAssertEqual(save.params["host"] as? String, "imap.example.com")
        XCTAssertEqual(save.params["smtp_host"] as? String, "smtp.example.com")
        XCTAssertEqual(save.params["smtp_port"] as? Int, 465)
    }

    func testSaveWithoutADraftDoesNotSendAPasswordKey() async throws {
        let probe = MailRPCProbe()
        let client = PrismCoreServiceClient { request in
            probe.record(request)
            return mailPayload(passwordSaved: true)
        }
        let model = PrismMailSettingsModel(service: client)
        model.settings = PrismMailSettings(
            host: "imap.example.com",
            username: "user@example.com",
            smtpHost: "smtp.example.com"
        )

        await model.save()

        let save = try XCTUnwrap(probe.requests.first { $0.method == "prism.mail.set_config" })
        XCTAssertNil(save.params["password"])
    }

    func testCheckConnectionShowsTheFolderCount() async throws {
        let probe = MailRPCProbe()
        let client = PrismCoreServiceClient { request in
            probe.record(request)
            return [
                "ok": true,
                "message": "Подключение установлено: доступно папок 3.",
                "folder_count": 3,
                "folders": ["INBOX", "Sent", "Archive"]
            ]
        }
        let model = PrismMailSettingsModel(service: client)
        model.settings = PrismMailSettings(
            host: "imap.example.com",
            username: "user@example.com",
            smtpHost: "smtp.example.com"
        )

        await model.testConnection()

        let outcome = try XCTUnwrap(model.testOutcome)
        XCTAssertTrue(outcome.ok)
        XCTAssertEqual(outcome.folderCount, 3)
        XCTAssertEqual(outcome.folders, ["INBOX", "Sent", "Archive"])
        XCTAssertNil(model.errorMessage)
        let probeRequest = try XCTUnwrap(probe.requests.first { $0.method == "prism.mail.test" })
        XCTAssertEqual(probeRequest.params["host"] as? String, "imap.example.com")
        XCTAssertEqual(probeRequest.params["timeout"] as? Int, 15)
    }

    func testCheckConnectionFailureKeepsACodedOutcomeAndNoSecret() async throws {
        let model = PrismMailSettingsModel(service: PrismMailSettingsService(
            load: { .empty },
            save: { settings, _ in settings },
            test: { _, _ in
                PrismMailTestOutcome(
                    ok: false,
                    folderCount: 0,
                    folders: [],
                    code: "auth_failed",
                    detail: "AUTHENTICATIONFAILED for user@example.com"
                )
            }
        ))
        model.settings = PrismMailSettings(host: "imap.example.com", username: "user@example.com")
        model.passwordDraft = "never-shown-secret"

        await model.testConnection()

        let outcome = try XCTUnwrap(model.testOutcome)
        XCTAssertFalse(outcome.ok)
        XCTAssertEqual(outcome.code, "auth_failed")
        XCTAssertFalse(outcome.detail.contains("never-shown-secret"))
        XCTAssertNil(model.errorMessage)
    }

    func testValidationStopsAnEmptyHostBeforeTouchingCore() async throws {
        let probe = MailRPCProbe()
        let client = PrismCoreServiceClient { request in
            probe.record(request)
            return mailPayload()
        }
        let model = PrismMailSettingsModel(service: client)
        model.settings = PrismMailSettings(host: "", username: "user@example.com")

        await model.save()

        XCTAssertEqual(model.validation, .hostRequired)
        XCTAssertTrue(probe.requests.isEmpty)
        XCTAssertFalse(model.didSave)
    }

    func testValidationStopsAnInvalidPort() async throws {
        let model = PrismMailSettingsModel(service: PrismMailSettingsService(
            load: { .empty },
            save: { settings, _ in settings },
            test: { _, _ in PrismMailTestOutcome(ok: true) }
        ))
        model.settings = PrismMailSettings(
            host: "imap.example.com",
            port: 0,
            username: "user@example.com",
            smtpPort: 465
        )

        await model.save()

        XCTAssertEqual(model.validation, .invalidIMAPPort)
        XCTAssertFalse(model.didSave)
    }

    func testRPCErrorIsShownAndDoesNotEchoThePasswordDraft() async throws {
        let model = PrismMailSettingsModel(service: PrismMailSettingsService(
            load: { .empty },
            save: { _, _ in throw PrismCoreServiceError.rpc(code: 5021, message: "Keychain denied") },
            test: { _, _ in PrismMailTestOutcome(ok: true) }
        ))
        model.settings = PrismMailSettings(host: "imap.example.com", username: "user@example.com")
        model.passwordDraft = "must-not-leak"

        await model.save()

        let message = try XCTUnwrap(model.errorMessage)
        XCTAssertTrue(message.contains("5021"))
        XCTAssertTrue(message.contains("Keychain denied"))
        XCTAssertFalse(message.contains("must-not-leak"))
        XCTAssertFalse(model.didSave)
    }
}
