import AppKit
import SwiftUI

/// How the Prism window follows the macOS appearance.
///
/// `system` keeps the app on whatever macOS is using right now, which is the
/// default the settings offer. The palette below resolves every surface for both
/// tones, so switching appearance never leaves dark text on a dark card.
enum PrismAppearanceMode: String, CaseIterable, Identifiable, Sendable {
    case system
    case light
    case dark

    var id: String { rawValue }

    /// `nil` lets SwiftUI follow the system setting.
    var colorScheme: ColorScheme? {
        switch self {
        case .system: return nil
        case .light: return .light
        case .dark: return .dark
        }
    }

    /// The AppKit twin of `colorScheme`. Both are needed: SwiftUI rebuilds the
    /// views, AppKit has to drop the window override as well.
    var nsAppearance: NSAppearance? {
        switch self {
        case .system: return nil
        case .light: return NSAppearance(named: .aqua)
        case .dark: return NSAppearance(named: .darkAqua)
        }
    }

    func title(in language: AppLanguage) -> String {
        switch self {
        case .system:
            return language.localized(russian: "Как в системе", english: "Match system")
        case .light:
            return language.localized(russian: "Светлая", english: "Light")
        case .dark:
            return language.localized(russian: "Тёмная", english: "Dark")
        }
    }

    /// The saved choice, read before the first window exists.
    static func stored(in defaults: UserDefaults = .standard) -> PrismAppearanceMode {
        defaults.string(forKey: PrismAppearanceStore.storageKey)
            .flatMap(PrismAppearanceMode.init(rawValue:)) ?? .system
    }
}

enum PrismPaletteTone: String, Sendable {
    case light
    case dark
}

/// One surface expressed for both macOS tones.
struct PrismPaletteEntry: Equatable, Sendable {
    let lightHex: String
    let darkHex: String

    init(light: String, dark: String) {
        self.lightHex = Self.normalized(light)
        self.darkHex = Self.normalized(dark)
    }

    func hex(for tone: PrismPaletteTone) -> String {
        tone == .light ? lightHex : darkHex
    }

    private static func normalized(_ value: String) -> String {
        let trimmed = value.trimmingCharacters(in: .whitespacesAndNewlines).uppercased()
        return trimmed.hasPrefix("#") ? trimmed : "#\(trimmed)"
    }
}

/// The single source of truth for Prism's chrome in both appearances.
///
/// Every entry is a dynamic `NSColor`, so a window that follows the system
/// repaints itself when macOS switches without rebuilding the view tree.
enum PrismThemePalette {
    static let background = PrismPaletteEntry(light: "#F7F7F5", dark: "#101112")
    static let chrome = PrismPaletteEntry(light: "#EFEFED", dark: "#191A1B")
    static let sidebar = PrismPaletteEntry(light: "#F2F2F0", dark: "#151617")
    static let surface = PrismPaletteEntry(light: "#FFFFFF", dark: "#1B1D1F")
    static let surfaceRaised = PrismPaletteEntry(light: "#FFFFFF", dark: "#222426")
    static let composerSurface = PrismPaletteEntry(light: "#FBFBF9", dark: "#141516")
    static let line = PrismPaletteEntry(light: "#DCDCD7", dark: "#2A2C2F")
    static let muted = PrismPaletteEntry(light: "#5F625E", dark: "#A1A29F")
    static let dim = PrismPaletteEntry(light: "#8A8D88", dark: "#777976")
    static let text = PrismPaletteEntry(light: "#1B1C1A", dark: "#F0F0ED")
    static let textStrong = PrismPaletteEntry(light: "#111210", dark: "#F5F5F2")
    /// Low-contrast fill used for chips and secondary controls.
    static let subtleFill = PrismPaletteEntry(light: "#E7E7E3", dark: "#2B2D2F")
    /// Text drawn on top of an accent-filled button. The accent is a light gray
    /// in both appearances, so the label stays dark on purpose.
    static let onAccent = PrismPaletteEntry(light: "#101112", dark: "#101112")
    /// Positive status text and dots; the dark tone has to be lighter to keep
    /// the contrast on a near-black card.
    static let success = PrismPaletteEntry(light: "#2F7D43", dark: "#73C78C")
    /// Negative status text and dots.
    static let danger = PrismPaletteEntry(light: "#B03B2F", dark: "#E67A6B")
    /// Drop shadow of floating cards and overlays.
    static let overlayShadow = PrismPaletteEntry(light: "#0000002E", dark: "#0000008C")
    /// Fallback accent for previews and tests; the running app supplies the
    /// accent from the selected Prism theme.
    static let neutralAccent = PrismPaletteEntry(light: "#D6D6D6", dark: "#D6D6D6")

    static func color(_ entry: PrismPaletteEntry) -> Color {
        Color(nsColor: resolution(entry))
    }

    /// The dynamic `NSColor` behind `color(_:)`, resolved lazily per appearance.
    static func resolution(_ entry: PrismPaletteEntry) -> NSColor {
        NSColor(name: nil) { appearance in
            let tone: PrismPaletteTone = appearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
                ? .dark
                : .light
            return NSColor(prismHex: entry.hex(for: tone)) ?? .labelColor
        }
    }
}

extension NSColor {
    /// `#RRGGBB` / `#RRGGBBAA`, the same shape `Color(hex:)` already accepts.
    convenience init?(prismHex: String) {

        var value = prismHex.trimmingCharacters(in: .whitespacesAndNewlines).uppercased()
        if value.hasPrefix("#") { value.removeFirst() }
        guard value.count == 6 || value.count == 8,
              let number = UInt64(value, radix: 16) else { return nil }

        let red: CGFloat
        let green: CGFloat
        let blue: CGFloat
        let alpha: CGFloat
        if value.count == 6 {
            red = CGFloat((number & 0xFF0000) >> 16) / 255
            green = CGFloat((number & 0x00FF00) >> 8) / 255
            blue = CGFloat(number & 0x0000FF) / 255
            alpha = 1
        } else {
            red = CGFloat((number & 0xFF00_0000) >> 24) / 255
            green = CGFloat((number & 0x00FF_0000) >> 16) / 255
            blue = CGFloat((number & 0x0000_FF00) >> 8) / 255
            alpha = CGFloat(number & 0x0000_00FF) / 255
        }
        self.init(srgbRed: red, green: green, blue: blue, alpha: alpha)
    }
}

/// Accent the presentation layer falls back to when the caller passes none.
///
/// Onboarding and the provider step are public views with an `accent` parameter;
/// the running app always supplies the selected Prism accent, so this neutral
/// gray is only used by previews and tests.
public enum PrismDefaultAccent {
    public static var color: Color {
        PrismThemePalette.color(PrismThemePalette.neutralAccent)
    }
}

/// Persists the user's appearance choice. Inject a suite in tests.
@MainActor
final class PrismAppearanceStore: ObservableObject {
    static let storageKey = "prism.appearance.mode"

    @Published var mode: PrismAppearanceMode {
        didSet {
            guard mode != oldValue else { return }
            defaults.set(mode.rawValue, forKey: Self.storageKey)
            // An already open panel keeps the previous tone unless AppKit is
            // told to drop its override too, so the change is applied eagerly
            // instead of waiting for the next open.
            PrismAppearanceRefresh.apply(mode)
        }
    }

    private let defaults: UserDefaults

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        self.mode = PrismAppearanceMode.stored(in: defaults)
    }
}

/// A window that can be repainted after the appearance changes.
///
/// The protocol exists so the refresh path is testable without a window server:
/// a fake records that it received `nil` (follow the system) or an explicit
/// `NSAppearance`, and that its content was asked to redraw.
@MainActor
protocol PrismAppearanceSurface: AnyObject {
    var appearance: NSAppearance? { get set }
    func prismApplyAppearance(_ appearance: NSAppearance?)
}

extension NSWindow: PrismAppearanceSurface {
    /// Sets (or clears) the window override, then invalidates every AppKit view
    /// below it. `needsDisplay` alone is not enough: a SwiftUI host keeps the
    /// resolved colours of its display list until the view is told that its
    /// effective appearance changed.
    func prismApplyAppearance(_ appearance: NSAppearance?) {
        self.appearance = appearance
        contentView?.prismRefreshAppearanceTree()
        invalidateShadow()
        displayIfNeeded()
    }
}

extension NSView {
    /// Walks the view tree and forces AppKit/SwiftUI to re-resolve dynamic colours.
    func prismRefreshAppearanceTree() {
        viewDidChangeEffectiveAppearance()
        needsDisplay = true
        layer?.setNeedsDisplay()
        for subview in subviews {
            subview.prismRefreshAppearanceTree()
        }
    }
}

/// Repaints the running app after the appearance mode changes.
///
/// `.preferredColorScheme(nil)` does not reliably clear the override SwiftUI
/// already installed on the window: going Light → "Match system" left the
/// Settings panel light until it was closed and reopened. The app therefore
/// owns the appearance explicitly — NSApp and every window get the selected
/// `NSAppearance` (or `nil` for "Match system"), and the view trees are
/// invalidated in the same pass.
enum PrismAppearanceRefresh {
    @MainActor
    static func apply(
        _ mode: PrismAppearanceMode,
        application: NSApplication? = NSApp,
        surfaces: [PrismAppearanceSurface]? = nil
    ) {
        let appearance = mode.nsAppearance
        application?.appearance = appearance
        // `nil` means "all current windows"; tests pass explicit fakes.
        let targets = surfaces ?? application?.windows.map { $0 as PrismAppearanceSurface } ?? []
        for surface in targets {
            surface.prismApplyAppearance(appearance)
        }
    }

    /// Views that must rebuild their color-dependent content. Applied as an
    /// `.id` so SwiftUI resubmits the subtree instead of reusing cached layers.
    static func identity(_ mode: PrismAppearanceMode) -> String {
        "prism-appearance-\(mode.rawValue)"
    }
}

extension Color {
    /// Internal alias so view files outside `Views.swift` (where the original
    /// `init(hex:)` is file-private) can resolve theme hex strings.
    init(prismHex: String) {
        self.init(nsColor: NSColor(prismHex: prismHex) ?? .labelColor)
    }
}
