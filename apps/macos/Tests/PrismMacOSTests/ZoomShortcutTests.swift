import XCTest
@testable import PrismMacOS

@MainActor
final class ZoomShortcutTests: XCTestCase {
    func testZoomShortcutsScaleTheWholeInterfaceWithoutChangingMessageTextSize() {
        let suiteName = "PrismZoomShortcutTests-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let service = PrismCoreServiceClient { _ in [:] }
        let model = PrismAppModel(service: service, preferences: preferences)

        XCTAssertEqual(model.interfaceScale, 1.0, accuracy: 0.001)
        XCTAssertEqual(model.messageFontSize, 13)
        PrismKeyboardCommand.zoomIn.perform(on: model)
        XCTAssertEqual(model.interfaceScale, 1.1, accuracy: 0.001)
        XCTAssertEqual(model.messageFontSize, 13)
        PrismKeyboardCommand.zoomOut.perform(on: model)
        XCTAssertEqual(model.interfaceScale, 1.0, accuracy: 0.001)
        XCTAssertEqual(model.messageFontSize, 13)

        PrismKeyboardCommand.zoomIn.perform(on: model)
        let reloaded = PrismAppModel(service: service, preferences: preferences)
        XCTAssertEqual(reloaded.interfaceScale, 1.1, accuracy: 0.001)
        XCTAssertEqual(reloaded.messageFontSize, 13)
    }

    func testInterfaceScaleProducesIndividualScaledLayoutMetrics() {
        XCTAssertEqual(PrismInterfaceScale.metric(10, at: 0.8), 8, accuracy: 0.001)
        XCTAssertEqual(PrismInterfaceScale.metric(10, at: 1.0), 10, accuracy: 0.001)
        XCTAssertEqual(PrismInterfaceScale.metric(10, at: 1.5), 15, accuracy: 0.001)
    }

    func testZoomShortcutsClampTheWholeInterfaceScale() {
        let suiteName = "PrismZoomClampTests-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let model = PrismAppModel(service: PrismCoreServiceClient { _ in [:] }, preferences: preferences)

        for _ in 0..<20 { model.zoomIn() }
        XCTAssertEqual(model.interfaceScale, 1.5, accuracy: 0.001)
        for _ in 0..<20 { model.zoomOut() }
        XCTAssertEqual(model.interfaceScale, 0.8, accuracy: 0.001)
        XCTAssertEqual(model.messageFontSize, 13)
    }
}
