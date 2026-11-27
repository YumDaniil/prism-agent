import XCTest
@testable import PrismMacOS

final class PrismTranscriptAttachmentsTests: XCTestCase {
    func testDisplayNamesUseBasenamesAndPreserveOriginalOrder() {
        let names = [
            "/Users/example/report.pdf",
            "images\\diagram.png",
            "notes.txt",
            "notes.txt"
        ]

        XCTAssertEqual(
            PrismTranscriptAttachmentPresentation.displayNames(from: names),
            ["report.pdf", "diagram.png", "notes.txt", "notes.txt"]
        )
    }

    func testDisplayNamesOmitEmptyAndInvalidValues() {
        let names = [
            "",
            "   ",
            "\n",
            ".",
            "..",
            "/",
            "\\",
            "/tmp/",
            "folder/..",
            "folder/.",
            "bad\u{0}name",
            "visible.txt"
        ]

        XCTAssertEqual(
            PrismTranscriptAttachmentPresentation.displayNames(from: names),
            ["visible.txt"]
        )
    }

    func testDisplayNamesTrimSurroundingWhitespaceWithoutChangingFilename() {
        let names = ["  /tmp/meeting notes.md  ", "  résumé.txt\n"]

        XCTAssertEqual(
            PrismTranscriptAttachmentPresentation.displayNames(from: names),
            ["meeting notes.md", "résumé.txt"]
        )
    }
}
