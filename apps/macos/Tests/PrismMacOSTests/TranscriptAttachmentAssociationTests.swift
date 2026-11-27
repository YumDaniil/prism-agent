import XCTest
@testable import PrismMacOS

final class TranscriptAttachmentAssociationTests: XCTestCase {
    func testAttachmentNamesStayOnTheUserTranscriptMessageTheyBelongTo() {
        let payloads = [
            ComposerAttachmentPayload(filename: "report.pdf", mimeType: "application/pdf", dataBase64: ""),
            ComposerAttachmentPayload(filename: "diagram.png", mimeType: "image/png", dataBase64: "")
        ]
        let message = PrismTranscriptAttachmentPresentation.userMessage(
            text: "Review these files",
            attachmentPayloads: payloads
        )

        XCTAssertEqual(message.role, "user")
        XCTAssertEqual(message.text, "Review these files")
        XCTAssertEqual(message.attachmentNames, ["report.pdf", "diagram.png"])
    }
}
