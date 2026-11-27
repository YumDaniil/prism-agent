import AppKit
import SwiftUI
import XCTest
@testable import PrismMacOS

@MainActor
final class PrismAppControlsTests: XCTestCase {
    func testControlPreferencesDefaultToSystemUsingInjectedSuite() {
        let (suiteName, defaults) = makePreferencesSuite()
        defer { defaults.removePersistentDomain(forName: suiteName) }

        let preferences = PrismControlPreferences(defaults: defaults)

        XCTAssertEqual(preferences.mode, .system)
        XCTAssertNil(defaults.object(forKey: PrismControlPreferences.storageKey))
    }

    func testSelectedControlModePersistsAndReloadsFromInjectedSuite() {
        let (suiteName, defaults) = makePreferencesSuite()
        defer { defaults.removePersistentDomain(forName: suiteName) }

        let preferences = PrismControlPreferences(defaults: defaults)
        preferences.mode = .standard

        XCTAssertEqual(defaults.string(forKey: PrismControlPreferences.storageKey), "standard")
        XCTAssertEqual(PrismControlPreferences(defaults: defaults).mode, .standard)
    }

    func testUnknownPersistedModeFallsBackWithoutOverwritingStoredValue() {
        let (suiteName, defaults) = makePreferencesSuite()
        defer { defaults.removePersistentDomain(forName: suiteName) }
        defaults.set("legacy-style", forKey: PrismControlPreferences.storageKey)

        let preferences = PrismControlPreferences(defaults: defaults)

        XCTAssertEqual(preferences.mode, .system)
        XCTAssertEqual(defaults.string(forKey: PrismControlPreferences.storageKey), "legacy-style")
    }

    func testControlModeNamesAreLocalizedForAllSupportedLanguages() {
        XCTAssertEqual(PrismControlMode.system.displayName(in: .russian), "Системные")
        XCTAssertEqual(PrismControlMode.standard.displayName(in: .russian), "Стандартные")
        XCTAssertEqual(PrismControlMode.system.displayName(in: .english), "System")
        XCTAssertEqual(PrismControlMode.standard.displayName(in: .english), "Standard")
        XCTAssertEqual(PrismControlMode.system.displayName(in: .chinese), "系统")
        XCTAssertEqual(PrismControlMode.standard.displayName(in: .chinese), "标准")
    }

    func testStandardEnabledToggleUsesConfiguredAccentTint() throws {
        let (suiteName, defaults) = makePreferencesSuite()
        defer { defaults.removePersistentDomain(forName: suiteName) }
        let preferences = PrismControlPreferences(defaults: defaults)
        preferences.mode = .standard

        let renderedToggle = try renderStandardToggle(
            preferences: preferences,
            tint: Color(red: 1, green: 0, blue: 0)
        )
        let containsRedAccentPixel = (0..<renderedToggle.pixelsWide).contains { x in
            (0..<renderedToggle.pixelsHigh).contains { y in
                guard let color = renderedToggle.colorAt(x: x, y: y)?.usingColorSpace(.deviceRGB) else {
                    return false
                }
                return color.redComponent > 0.75
                    && color.greenComponent < 0.25
                    && color.blueComponent < 0.25
            }
        }

        XCTAssertTrue(containsRedAccentPixel, "The enabled Prism switch must use the configured accent color")
    }

    func testStandardButtonHonorsSmallControlSize() {
        let (suiteName, defaults) = makePreferencesSuite()
        defer { defaults.removePersistentDomain(forName: suiteName) }
        let preferences = PrismControlPreferences(defaults: defaults)
        preferences.mode = .standard

        let regularHeight = standardButtonHeight(preferences: preferences, controlSize: .regular)
        let smallHeight = standardButtonHeight(preferences: preferences, controlSize: .small)

        XCTAssertLessThan(smallHeight, regularHeight, "Prism buttons should shrink for .controlSize(.small)")
    }

    func testStandardToggleIndicatorHonorsSmallControlSize() throws {
        let (suiteName, defaults) = makePreferencesSuite()
        defer { defaults.removePersistentDomain(forName: suiteName) }
        let preferences = PrismControlPreferences(defaults: defaults)
        preferences.mode = .standard
        let tint = Color(red: 1, green: 0, blue: 0)

        let regularBitmap = try renderStandardToggle(
            preferences: preferences,
            tint: tint,
            controlSize: .regular
        )
        let smallBitmap = try renderStandardToggle(
            preferences: preferences,
            tint: tint,
            controlSize: .small
        )
        let regularBounds = try XCTUnwrap(accentPixelBounds(in: regularBitmap))
        let smallBounds = try XCTUnwrap(accentPixelBounds(in: smallBitmap))

        XCTAssertLessThan(smallBounds.height, regularBounds.height, "Prism switches should shrink for .controlSize(.small)")
    }

    private func accentPixelBounds(in bitmap: NSBitmapImageRep) -> CGRect? {
        var minX = bitmap.pixelsWide
        var minY = bitmap.pixelsHigh
        var maxX = -1
        var maxY = -1

        for x in 0..<bitmap.pixelsWide {
            for y in 0..<bitmap.pixelsHigh {
                guard let color = bitmap.colorAt(x: x, y: y)?.usingColorSpace(.deviceRGB),
                      color.redComponent > 0.75,
                      color.greenComponent < 0.25,
                      color.blueComponent < 0.25 else { continue }
                minX = min(minX, x)
                minY = min(minY, y)
                maxX = max(maxX, x)
                maxY = max(maxY, y)
            }
        }

        guard maxX >= minX, maxY >= minY else { return nil }
        return CGRect(x: minX, y: minY, width: maxX - minX + 1, height: maxY - minY + 1)
    }

    private func standardButtonHeight(
        preferences: PrismControlPreferences,
        controlSize: ControlSize
    ) -> CGFloat {
        let hostingView = NSHostingView(
            rootView: PrismStandardButtonSizeFixture(preferences: preferences, controlSize: controlSize)
        )
        hostingView.layoutSubtreeIfNeeded()
        return hostingView.fittingSize.height
    }

    private func renderStandardToggle(
        preferences: PrismControlPreferences,
        tint: Color,
        controlSize: ControlSize = .regular
    ) throws -> NSBitmapImageRep {
        let hostingView = NSHostingView(
            rootView: PrismStandardToggleFixture(
                preferences: preferences,
                tint: tint,
                controlSize: controlSize
            )
        )
        hostingView.frame = NSRect(x: 0, y: 0, width: 360, height: 180)
        hostingView.layoutSubtreeIfNeeded()
        hostingView.displayIfNeeded()
        let bounds = hostingView.bounds
        let bitmap = try XCTUnwrap(hostingView.bitmapImageRepForCachingDisplay(in: bounds))
        hostingView.cacheDisplay(in: bounds, to: bitmap)
        return bitmap
    }

    private func makePreferencesSuite() -> (String, UserDefaults) {
        let suiteName = "PrismAppControlsTests-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suiteName)!
        defaults.removePersistentDomain(forName: suiteName)
        return (suiteName, defaults)
    }
}

private struct PrismStandardToggleFixture: View {
    @ObservedObject var preferences: PrismControlPreferences
    @State private var isOn = true
    let tint: Color
    let controlSize: ControlSize

    var body: some View {
        Toggle("Accent fixture", isOn: $isOn)
            .controlSize(controlSize)
            .prismToggleStyle()
            .padding(24)
            .frame(width: 360, height: 180)
            .background(Color(nsColor: .windowBackgroundColor))
            .prismControlAppearance(preferences)
            .prismControlTint(tint)
    }
}

private struct PrismStandardButtonSizeFixture: View {
    @ObservedObject var preferences: PrismControlPreferences
    let controlSize: ControlSize

    var body: some View {
        Button("Size fixture") { }
            .prismButtonStyle(.bordered)
            .controlSize(controlSize)
            .prismControlAppearance(preferences)
    }
}
