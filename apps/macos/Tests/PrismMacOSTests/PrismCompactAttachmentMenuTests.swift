import XCTest
@testable import PrismMacOS

@MainActor
final class PrismCompactAttachmentMenuTests: XCTestCase {
    func testButtonSizeContractIsCompactAndFixed() {
        XCTAssertEqual(
            PrismCompactAttachmentMenuContract.buttonSize,
            CGSize(width: 22, height: 22)
        )
    }

    func testAccessibleLabelsAndMenuItemsAreLocalized() {
        XCTAssertEqual(PrismCompactAttachmentMenuContract.accessibilityLabel(for: .russian), "Добавить файл")
        XCTAssertEqual(PrismCompactAttachmentMenuContract.accessibilityLabel(for: .english), "Add file")
        XCTAssertEqual(PrismCompactAttachmentMenuContract.accessibilityLabel(for: .chinese), "添加文件")
        XCTAssertEqual(
            PrismCompactAttachmentMenuContract.menuItems(for: .russian).map(\.title),
            ["Документ"]
        )
        XCTAssertEqual(
            PrismCompactAttachmentMenuContract.menuItems(for: .english).map(\.title),
            ["Document"]
        )
        XCTAssertEqual(
            PrismCompactAttachmentMenuContract.menuItems(for: .chinese).map(\.title),
            ["文档"]
        )
        XCTAssertEqual(
            PrismCompactAttachmentMenuContract.menuItems(for: .russian).map(\.accessibilityIdentifier),
            ["prism-add-document"]
        )

        guard PrismCompactAttachmentMenuContract.menuItems(for: .russian).count == 1 else {
            XCTFail("The compact menu must expose exactly one attachment choice for now.")
            return
        }
        if case .document = PrismCompactAttachmentMenuContract.menuItems(for: .russian)[0].kind {
            // The document label continues to route through the existing document picker kind.
        } else {
            XCTFail("Документ must keep the existing document attachment kind.")
        }
    }

    func testSelectionForwardsTheChosenKindThroughTheProvidedClosure() {
        var forwardedKinds: [String] = []
        let menu = PrismCompactAttachmentMenu { kind in
            switch kind {
            case .photoOrVideo:
                forwardedKinds.append("photoOrVideo")
            case .document:
                forwardedKinds.append("document")
            }
        }

        for item in PrismCompactAttachmentMenuContract.menuItems(for: .russian) {
            menu.forwardSelection(item.kind)
        }

        XCTAssertEqual(forwardedKinds, ["document"])
    }
}
