import XCTest
@testable import PrismMacOS

final class PrismBrandTests: XCTestCase {
    func testApplicationBrandNameIsPrismAgent() {
        XCTAssertEqual(PrismBrand.displayName, "Prism Agent")
    }
}
