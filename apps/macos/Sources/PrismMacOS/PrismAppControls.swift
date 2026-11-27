import Combine
import Foundation
import AppKit
import SwiftUI

/// The appearance mode shared by Prism buttons and switches.
enum PrismControlMode: String, CaseIterable, Identifiable, Sendable {
    case system
    case standard

    var id: String { rawValue }

    func displayName(in language: AppLanguage) -> String {
        switch (self, language) {
        case (.system, .russian): return "Системные"
        case (.standard, .russian): return "Стандартные"
        case (.system, .english): return "System"
        case (.standard, .english): return "Standard"
        case (.system, .chinese): return "系统"
        case (.standard, .chinese): return "标准"
        }
    }
}

/// Persists the selected control mode. Inject a suite-specific UserDefaults in tests.
@MainActor
final class PrismControlPreferences: ObservableObject {
    static let storageKey = "prism.controls.mode"

    @Published var mode: PrismControlMode {
        didSet {
            guard mode != oldValue else { return }
            defaults.set(mode.rawValue, forKey: Self.storageKey)
        }
    }

    private let defaults: UserDefaults

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        let savedMode = defaults.string(forKey: Self.storageKey)
            .flatMap(PrismControlMode.init(rawValue:))
        self.mode = savedMode ?? .system
    }
}

private enum PrismControlPalette {
    static let surface = Color(nsColor: .controlBackgroundColor)
    static let thumb = Color(nsColor: .windowBackgroundColor)
    static let border = Color.primary.opacity(0.18)
    static let hover = Color.primary.opacity(0.045)
    static let pressed = Color.primary.opacity(0.09)
    static let switchOff = Color.secondary.opacity(0.30)
}

private struct PrismControlModeKey: EnvironmentKey {
    static let defaultValue = PrismControlMode.system
}

private struct PrismControlTintKey: EnvironmentKey {
    static let defaultValue = Color.accentColor
}

private extension EnvironmentValues {
    var prismControlMode: PrismControlMode {
        get { self[PrismControlModeKey.self] }
        set { self[PrismControlModeKey.self] = newValue }
    }
}

extension EnvironmentValues {
    var prismControlTint: Color {
        get { self[PrismControlTintKey.self] }
        set { self[PrismControlTintKey.self] = newValue }
    }
}

extension View {
    func prismControlTint(_ color: Color) -> some View {
        environment(\.prismControlTint, color).tint(color)
    }
}

enum PrismButtonStyleVariant: Equatable, Sendable {
    case automatic
    case plain
    case borderless
    case bordered
    case borderedProminent
}

/// Attach once to a parent screen so every descendant control follows the
/// user's saved preference. Explicit styles use the companion prism modifiers.
extension View {
    func prismControlAppearance(_ preferences: PrismControlPreferences) -> some View {
        modifier(PrismControlAppearanceModifier(preferences: preferences))
    }

    func prismButtonStyle(_ variant: PrismButtonStyleVariant) -> some View {
        modifier(PrismExplicitButtonStyleModifier(variant: variant))
    }

    func prismToggleStyle() -> some View {
        modifier(PrismExplicitToggleStyleModifier())
    }
}

@MainActor
private struct PrismControlAppearanceModifier: ViewModifier {
    @ObservedObject var preferences: PrismControlPreferences

    @ViewBuilder
    func body(content: Content) -> some View {
        let prepared = content.environment(\.prismControlMode, preferences.mode)
        switch preferences.mode {
        case .system:
            prepared.buttonStyle(.automatic).toggleStyle(.switch)
        case .standard:
            prepared
                .buttonStyle(PrismStandardButtonStyle())
                .toggleStyle(PrismStandardToggleStyle())
        }
    }
}

private struct PrismExplicitButtonStyleModifier: ViewModifier {
    @Environment(\.prismControlMode) private var mode
    let variant: PrismButtonStyleVariant

    @ViewBuilder
    func body(content: Content) -> some View {
        switch mode {
        case .system:
            switch variant {
            case .automatic: content.buttonStyle(.automatic)
            case .plain: content.buttonStyle(.plain)
            case .borderless: content.buttonStyle(.borderless)
            case .bordered: content.buttonStyle(.bordered)
            case .borderedProminent: content.buttonStyle(.borderedProminent)
            }
        case .standard:
            content.buttonStyle(PrismStandardButtonStyle(variant: variant))
        }
    }
}

private struct PrismExplicitToggleStyleModifier: ViewModifier {
    @Environment(\.prismControlMode) private var mode

    @ViewBuilder
    func body(content: Content) -> some View {
        switch mode {
        case .system:
            content.toggleStyle(.switch)
        case .standard:
            content.toggleStyle(PrismStandardToggleStyle())
        }
    }
}

/// A native button that uses the system appearance or Prism's neutral style.
struct PrismButton<Label: View>: View {
    @Environment(\.prismControlMode) private var mode
    private let action: () -> Void
    private let label: Label

    init(action: @escaping () -> Void, @ViewBuilder label: () -> Label) {
        self.action = action
        self.label = label()
    }

    @ViewBuilder
    var body: some View {
        switch mode {
        case .system:
            Button(action: action) { label }
                .buttonStyle(.automatic)
        case .standard:
            Button(action: action) { label }
                .buttonStyle(PrismStandardButtonStyle())
        }
    }
}

/// A native toggle that uses macOS's switch or Prism's neutral switch.
struct PrismToggle<Label: View>: View {
    @Environment(\.prismControlMode) private var mode
    @Binding private var isOn: Bool
    private let label: Label

    init(isOn: Binding<Bool>, @ViewBuilder label: () -> Label) {
        self._isOn = isOn
        self.label = label()
    }

    @ViewBuilder
    var body: some View {
        switch mode {
        case .system:
            Toggle(isOn: $isOn) { label }
                .toggleStyle(.switch)
        case .standard:
            Toggle(isOn: $isOn) { label }
                .toggleStyle(PrismStandardToggleStyle())
        }
    }
}

struct PrismStandardButtonStyle: ButtonStyle {
    var variant: PrismButtonStyleVariant = .automatic

    func makeBody(configuration: Configuration) -> some View {
        PrismStandardButtonBody(configuration: configuration, variant: variant)
    }
}

private struct PrismStandardButtonBody: View {
    let configuration: ButtonStyle.Configuration
    let variant: PrismButtonStyleVariant

    @Environment(\.isEnabled) private var isEnabled
    @Environment(\.isFocused) private var isFocused
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.prismControlTint) private var tint
    @Environment(\.controlSize) private var controlSize
    @State private var isHovered = false

    private var shape: RoundedRectangle {
        RoundedRectangle(cornerRadius: 8, style: .continuous)
    }

    private var isCompact: Bool {
        variant == .plain || variant == .borderless
    }

    private var controlSizeScale: CGFloat {
        controlSize == .small ? 0.85 : 1
    }

    var body: some View {
        configuration.label
            .foregroundStyle(variant == .borderedProminent ? Color.white : (isEnabled ? Color.primary : Color.secondary))
            .padding(.horizontal, (isCompact ? 4 : 12) * controlSizeScale)
            .padding(.vertical, (isCompact ? 3 : 8) * controlSizeScale)
            .frame(minHeight: (isCompact ? 26 : 36) * controlSizeScale)
            .background {
                if variant == .borderedProminent {
                    shape.fill(isEnabled ? tint : Color.secondary.opacity(0.35))
                } else if isCompact {
                    shape.fill(Color.primary.opacity(0.035))
                } else {
                    shape.fill(PrismControlPalette.surface)
                }
                if isEnabled && isHovered {
                    shape.fill(PrismControlPalette.hover)
                }
                if isEnabled && configuration.isPressed {
                    shape.fill(PrismControlPalette.pressed)
                }
            }
            .overlay(shape.stroke(PrismControlPalette.border, lineWidth: variant == .borderless ? 0 : 1))
            .overlay {
                shape.stroke(isFocused ? Color.primary.opacity(0.72) : .clear, lineWidth: isFocused ? 2 : 0)
            }
            .contentShape(shape)
            .scaleEffect(configuration.isPressed && !reduceMotion ? 0.98 : 1)
            .opacity(isEnabled ? 1 : 0.48)
            .animation(reduceMotion ? nil : .easeOut(duration: 0.12), value: isHovered)
            .animation(reduceMotion ? nil : .easeOut(duration: 0.12), value: configuration.isPressed)
            .onHover { isHovered = $0 }
    }
}

struct PrismStandardToggleStyle: ToggleStyle {
    func makeBody(configuration: Configuration) -> some View {
        let accessibilityBinding = Binding<Bool>(
            get: { configuration.isOn },
            set: { configuration.isOn = $0 }
        )

        return Button {
            configuration.isOn.toggle()
        } label: {
            HStack(spacing: 12) {
                configuration.label
                Spacer(minLength: 8)
                PrismStandardSwitchIndicator(isOn: configuration.isOn)
            }
        }
        .buttonStyle(PrismStandardButtonStyle())
        .accessibilityRepresentation {
            Toggle(isOn: accessibilityBinding) {
                configuration.label
            }
            .toggleStyle(.switch)
        }
    }
}

private struct PrismStandardSwitchIndicator: View {
    let isOn: Bool

    @Environment(\.isEnabled) private var isEnabled
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.prismControlTint) private var tint
    @Environment(\.controlSize) private var controlSize

    private var controlSizeScale: CGFloat {
        controlSize == .small ? 0.82 : 1
    }

    var body: some View {
        ZStack(alignment: isOn ? .trailing : .leading) {
            Capsule().fill(isOn ? tint : PrismControlPalette.switchOff)
            Circle()
                .fill(PrismControlPalette.thumb)
                .overlay(Circle().stroke(Color.primary.opacity(0.18), lineWidth: 1))
                .frame(width: 18 * controlSizeScale, height: 18 * controlSizeScale)
                .padding(3 * controlSizeScale)
        }
        .frame(width: 42 * controlSizeScale, height: 24 * controlSizeScale)
        .overlay(Capsule().stroke(Color.primary.opacity(isEnabled ? 0.18 : 0.10), lineWidth: 1))
        .opacity(isEnabled ? 1 : 0.48)
        .animation(reduceMotion ? nil : .easeOut(duration: 0.14), value: isOn)
        .accessibilityHidden(true)
    }
}

/// A standalone settings card; the host Settings registry/navigation stays owned by the app.
struct PrismAppControlsSettingsSection: View {
    @ObservedObject private var preferences: PrismControlPreferences
    private let language: AppLanguage

    init(preferences: PrismControlPreferences, language: AppLanguage) {
        self.preferences = preferences
        self.language = language
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(copy(
                russian: "Кнопки и переключатели",
                english: "Buttons & switches",
                chinese: "按钮和开关"
            ))
            .font(.headline)
            .accessibilityAddTraits(.isHeader)

            Text(copy(
                russian: "Системные использует оформление macOS; Стандартные — собственные элементы Prism.",
                english: "System uses macOS controls; Standard uses Prism's custom controls.",
                chinese: "系统使用 macOS 控件外观；标准使用 Prism 自有控件。"
            ))
            .font(.subheadline)
            .foregroundStyle(.secondary)
            .fixedSize(horizontal: false, vertical: true)

            Picker(copy(
                russian: "Стиль кнопок и переключателей",
                english: "Button and switch style",
                chinese: "按钮和开关样式"
            ), selection: $preferences.mode) {
                ForEach(PrismControlMode.allCases) { mode in
                    Text(mode.displayName(in: language)).tag(mode)
                }
            }
            .pickerStyle(.segmented)
            .controlSize(.small)
            .tint(.accentColor)
            .accessibilityHint(copy(
                russian: "Стандартные — собственные элементы оформления Prism.",
                english: "Standard selects Prism's custom control appearance.",
                chinese: "标准选项使用 Prism 自有控件外观。"
            ))
        }
        .padding(14)
        .background(PrismControlPalette.surface, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).stroke(PrismControlPalette.border, lineWidth: 1))
    }

    private func copy(russian: String, english: String, chinese: String) -> String {
        switch language {
        case .russian: russian
        case .english: english
        case .chinese: chinese
        }
    }
}
