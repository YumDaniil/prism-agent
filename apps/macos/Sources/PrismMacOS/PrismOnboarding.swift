import SwiftUI

// MARK: - Steps

/// One step of the Prism welcome tour.
///
/// The raw value doubles as the anchor identifier, so a step is spotlighted by
/// attaching `.prismOnboardingAnchor(.modes)` or `.prismOnboardingAnchor("modes")`
/// to the control it should point at.
public enum PrismOnboardingStep: String, CaseIterable, Identifiable, Sendable {
    case language
    case modes
    case actions
    case reasoning
    case sessions
    case approvals

    public var id: String { rawValue }

    /// Identifier used by `.prismOnboardingAnchor(_:)`.
    public var anchorID: String { rawValue }

    /// Zero-based position in the tour.
    public var index: Int {
        Self.allCases.firstIndex(of: self) ?? 0
    }

    public var isLast: Bool { self == Self.allCases.last }

    public var next: PrismOnboardingStep? {
        let steps = Self.allCases
        guard let index = steps.firstIndex(of: self), index + 1 < steps.count else { return nil }
        return steps[index + 1]
    }

    public var previous: PrismOnboardingStep? {
        let steps = Self.allCases
        guard let index = steps.firstIndex(of: self), index > 0 else { return nil }
        return steps[index - 1]
    }
}

// MARK: - Controller

/// Drives the welcome tour: which step is shown, whether the overlay is visible,
/// and whether the tour has already been completed.
///
/// The completion flag is stored in `UserDefaults`, so `startIfNeeded()` shows the
/// tour exactly once per installation.
@MainActor
public final class PrismOnboardingController: ObservableObject {
    /// Preference key holding the "tour completed" flag.
    public static let completedPreferenceKey = "prism.onboarding.completed"
    /// Preference key holding the last visited step, so an interrupted tour resumes.
    public static let stepPreferenceKey = "prism.onboarding.step"

    @Published public var isPresented: Bool
    @Published public var step: PrismOnboardingStep
    @Published public var hasCompleted: Bool

    private let preferences: UserDefaults

    public init(preferences: UserDefaults = .standard) {
        self.preferences = preferences
        let completed = preferences.bool(forKey: Self.completedPreferenceKey)
        let storedStep = preferences.string(forKey: Self.stepPreferenceKey)
        self.hasCompleted = completed
        self.isPresented = false
        self.step = storedStep.flatMap(PrismOnboardingStep.init(rawValue:)) ?? .language
    }

    public var steps: [PrismOnboardingStep] { PrismOnboardingStep.allCases }

    public var stepIndex: Int { step.index }

    public var isLastStep: Bool { step.isLast }

    /// Fraction of the tour already passed, in `0...1`.
    public var progress: Double {
        let total = PrismOnboardingStep.allCases.count
        guard total > 0 else { return 1 }
        return Double(step.index) / Double(total - 1)
    }

    /// Shows the tour when it has not been completed yet. Safe to call on every launch.
    public func startIfNeeded() {
        guard !hasCompleted, !isPresented else { return }
        step = .language
        isPresented = true
    }

    /// Advances to the next step; completing the tour on the last step.
    public func next() {
        guard let nextStep = step.next else {
            finish()
            return
        }
        step = nextStep
        preferences.set(nextStep.rawValue, forKey: Self.stepPreferenceKey)
    }

    /// Returns to the previous step; the first step stays in place.
    public func back() {
        guard let previousStep = step.previous else { return }
        step = previousStep
        preferences.set(previousStep.rawValue, forKey: Self.stepPreferenceKey)
    }

    /// Dismisses the tour and remembers that it should not appear again.
    public func skip() {
        isPresented = false
        markCompleted()
    }

    /// Finishes the tour from the last step and remembers completion.
    public func finish() {
        isPresented = false
        markCompleted()
    }

    /// Shows the tour again from the first step, ignoring the stored completion flag.
    public func restart() {
        step = .language
        hasCompleted = false
        preferences.set(false, forKey: Self.completedPreferenceKey)
        preferences.removeObject(forKey: Self.stepPreferenceKey)
        isPresented = true
    }

    private func markCompleted() {
        hasCompleted = true
        preferences.set(true, forKey: Self.completedPreferenceKey)
        preferences.removeObject(forKey: Self.stepPreferenceKey)
    }
}

// MARK: - Copy

/// Localized copy for a single onboarding step.
///
/// Every string is resolved through `AppLanguage`, so the overlay never keeps
/// duplicate Russian-only or English-only text of its own.
public struct PrismOnboardingCopy: Equatable, Sendable {
    public let eyebrow: String
    public let title: String
    public let message: String
    public let back: String
    public let next: String
    public let skip: String
    public let done: String

    public init(language: AppLanguage, step: PrismOnboardingStep) {
        self.eyebrow = language.prismOnboardingText(
            russian: "PRISM · ЗНАКОМСТВО",
            english: "PRISM · GETTING STARTED",
            chinese: "PRISM · 入门"
        )

        switch step {
        case .language:
            self.title = language.prismOnboardingText(
                russian: "Выберите язык",
                english: "Choose your language",
                chinese: "选择语言"
            )
            self.message = language.prismOnboardingText(
                russian: "Интерфейс Prism сразу переключится на выбранный язык. Позже язык можно изменить в настройках.",
                english: "The Prism interface switches to the selected language right away. You can change it later in Settings.",
                chinese: "Prism 界面会立即切换为所选语言。之后可在设置中更改。"
            )
        case .modes:
            self.title = language.prismOnboardingText(
                russian: "Режимы Prism Core",
                english: "Prism Core modes",
                chinese: "Prism Core 模式"
            )
            self.message = language.prismOnboardingText(
                russian: "Пять режимов задают набор инструментов и стиль ответа: Universal, Coder, Research, Automation и Documents. Переключатель режима находится в шапке текущей сессии.",
                english: "Five modes shape the toolset and the answer style: Universal, Coder, Research, Automation, and Documents. The mode switch sits in the header of the current session.",
                chinese: "五种模式决定工具集和回答风格：Universal、Coder、Research、Automation 和 Documents。模式开关位于当前会话的顶部。"
            )
        case .actions:
            self.title = language.prismOnboardingText(
                russian: "Действия режима",
                english: "Mode actions",
                chinese: "模式操作"
            )
            self.message = language.prismOnboardingText(
                russian: "Каждый режим предлагает готовые действия. Действие применяется к текущей сессии, а его результат остаётся в переписке.",
                english: "Each mode offers ready-made actions. An action applies to the current session and its result stays in the conversation.",
                chinese: "每种模式都提供现成操作。操作作用于当前会话，结果保留在对话中。"
            )
        case .reasoning:
            self.title = language.prismOnboardingText(
                russian: "Глубина рассуждений",
                english: "Reasoning depth",
                chinese: "推理深度"
            )
            self.message = language.prismOnboardingText(
                russian: "Уровень задаётся для каждого чата и модели. Если модель не поддерживает выбранный уровень, Prism применит ближайший доступный.",
                english: "The level is set per chat and per model. If the model does not support the chosen level, Prism applies the nearest available one.",
                chinese: "推理级别按聊天和模型设置。若模型不支持所选级别，Prism 会应用最接近的可用级别。"
            )
        case .sessions:
            self.title = language.prismOnboardingText(
                russian: "Сессии и история",
                english: "Sessions and history",
                chinese: "会话与历史"
            )
            self.message = language.prismOnboardingText(
                russian: "Список сессий хранит историю и режим каждой сессии. Поиск находит старые чаты, а новая сессия начинается с уровня рассуждений из настроек.",
                english: "The session list keeps the history and the mode of every session. Search finds older chats, and a new session starts with the reasoning level from Settings.",
                chinese: "会话列表保存每个会话的历史和模式。搜索可找到旧聊天，新会话以设置中的推理级别开始。"
            )
        case .approvals:
            self.title = language.prismOnboardingText(
                russian: "Подтверждения и доступ",
                english: "Approvals and access",
                chinese: "确认与访问"
            )
            self.message = language.prismOnboardingText(
                russian: "Команды и действия с файлами выполняются только после подтверждения. Каждая команда подтверждается отдельно, а область доступа задаётся в настройках.",
                english: "Commands and file actions run only after approval. Every command is confirmed separately, and the access scope is set in Settings.",
                chinese: "命令和文件操作只有在确认后才会执行。每条命令单独确认，访问范围在设置中指定。"
            )
        }

        self.back = language.prismOnboardingText(
            russian: "Назад",
            english: "Back",
            chinese: "返回"
        )
        self.next = language.prismOnboardingText(
            russian: "Далее",
            english: "Next",
            chinese: "下一步"
        )
        self.skip = language.prismOnboardingText(
            russian: "Пропустить",
            english: "Skip",
            chinese: "跳过"
        )
        self.done = language.prismOnboardingText(
            russian: "Готово",
            english: "Done",
            chinese: "完成"
        )
    }
}

// MARK: - Placement

/// Edge of the spotlight the card was placed on.
public enum PrismOnboardingCardEdge: String, Equatable, Sendable {
    case right
    case left
    case below
    case above
    case center
}

/// Resolved card rectangle inside the overlay and the edge it hugs.
public struct PrismOnboardingPlacement: Equatable, Sendable {
    public let frame: CGRect
    public let edge: PrismOnboardingCardEdge

    public init(frame: CGRect, edge: PrismOnboardingCardEdge) {
        self.frame = frame
        self.edge = edge
    }
}

/// Pure placement math for the onboarding card.
///
/// The card prefers the right side of the spotlight, then the left side, then
/// below it, then above it; when none of those fit it falls back to the center.
public enum PrismOnboardingLayout {
    /// Minimum distance between the card and the overlay edges.
    public static let margin: CGFloat = 24
    /// Distance between the card and the spotlight rectangle.
    public static let gap: CGFloat = 18

    public static func placement(
        anchor: CGRect?,
        cardSize: CGSize,
        bounds: CGSize
    ) -> PrismOnboardingPlacement {
        let availableWidth = max(bounds.width - margin * 2, 0)
        let availableHeight = max(bounds.height - margin * 2, 0)
        let cardWidth = min(cardSize.width, availableWidth)
        let cardHeight = min(cardSize.height, availableHeight)
        let size = CGSize(width: cardWidth, height: cardHeight)

        guard let anchor,
              anchor.width > 0,
              anchor.height > 0,
              anchor.origin.x.isFinite,
              anchor.origin.y.isFinite,
              anchor.width.isFinite,
              anchor.height.isFinite else {
            return centered(size: size, in: bounds)
        }

        let verticalY = clamp(
            anchor.midY - cardHeight / 2,
            low: margin,
            high: bounds.height - cardHeight - margin
        )

        if anchor.maxX + gap + cardWidth + margin <= bounds.width {
            return PrismOnboardingPlacement(
                frame: CGRect(x: anchor.maxX + gap, y: verticalY, width: cardWidth, height: cardHeight),
                edge: .right
            )
        }

        if anchor.minX - gap - cardWidth - margin >= 0 {
            return PrismOnboardingPlacement(
                frame: CGRect(x: anchor.minX - gap - cardWidth, y: verticalY, width: cardWidth, height: cardHeight),
                edge: .left
            )
        }

        let horizontalX = clamp(
            anchor.midX - cardWidth / 2,
            low: margin,
            high: bounds.width - cardWidth - margin
        )

        if anchor.maxY + gap + cardHeight + margin <= bounds.height {
            return PrismOnboardingPlacement(
                frame: CGRect(x: horizontalX, y: anchor.maxY + gap, width: cardWidth, height: cardHeight),
                edge: .below
            )
        }

        if anchor.minY - gap - cardHeight - margin >= 0 {
            return PrismOnboardingPlacement(
                frame: CGRect(x: horizontalX, y: anchor.minY - gap - cardHeight, width: cardWidth, height: cardHeight),
                edge: .above
            )
        }

        return centered(size: size, in: bounds)
    }

    private static func centered(size: CGSize, in bounds: CGSize) -> PrismOnboardingPlacement {
        PrismOnboardingPlacement(
            frame: CGRect(
                x: max((bounds.width - size.width) / 2, 0),
                y: max((bounds.height - size.height) / 2, 0),
                width: size.width,
                height: size.height
            ),
            edge: .center
        )
    }

    private static func clamp(_ value: CGFloat, low: CGFloat, high: CGFloat) -> CGFloat {
        guard high > low else { return low }
        return min(max(value, low), high)
    }
}

// MARK: - Anchors

/// Collects spotlight rectangles (`[anchorID: frame]`) published by
/// `.prismOnboardingAnchor(_:)`. Frames are recorded in the global coordinate
/// space and normalized by the overlay, so no named coordinate space is required.
public struct PrismOnboardingAnchorPreferenceKey: PreferenceKey {
    public static var defaultValue: [String: CGRect] { [:] }

    public static func reduce(value: inout [String: CGRect], nextValue: () -> [String: CGRect]) {
        value.merge(nextValue(), uniquingKeysWith: { _, newValue in newValue })
    }
}

/// Publishes the frame of the view it is attached to for the onboarding spotlight.
public struct PrismOnboardingAnchorModifier: ViewModifier {
    private let id: String

    public init(id: String) {
        self.id = id
    }

    public func body(content: Content) -> some View {
        content.background(
            GeometryReader { proxy in
                Color.clear.preference(
                    key: PrismOnboardingAnchorPreferenceKey.self,
                    value: [id: proxy.frame(in: .global)]
                )
            }
        )
    }
}

// MARK: - Overlay

/// Full-window onboarding overlay: a dimmed background with a spotlight cutout,
/// a soft ring around the highlighted control, and a card with the step copy,
/// progress dots, and navigation buttons.
///
/// The card is placed to the right of the spotlight when it fits, otherwise to
/// the left, below, above, or in the center of the window. When the current step
/// has no registered anchor the card is simply centered without a spotlight.
public struct PrismOnboardingOverlay: View {
    @ObservedObject private var controller: PrismOnboardingController
    @Binding private var language: AppLanguage
    private let anchorRects: [String: CGRect]
    private let accent: Color
    @State private var cardSize: CGSize = .zero

    public init(
        controller: PrismOnboardingController,
        language: Binding<AppLanguage>,
        anchorRects: [String: CGRect],
        accent: Color = PrismDefaultAccent.color
    ) {
        self._controller = ObservedObject(wrappedValue: controller)
        self._language = language
        self.anchorRects = anchorRects
        self.accent = accent
    }

    public init(
        controller: PrismOnboardingController,
        language: AppLanguage,
        anchorRects: [String: CGRect],
        accent: Color = PrismDefaultAccent.color
    ) {
        self.init(
            controller: controller,
            language: .constant(language),
            anchorRects: anchorRects,
            accent: accent
        )
    }

    public var body: some View {
        GeometryReader { proxy in
            let bounds = proxy.size
            let globalOrigin = proxy.frame(in: .global).origin
            let anchor = localAnchor(globalOrigin: globalOrigin, bounds: bounds)
            let copy = PrismOnboardingCopy(language: language, step: controller.step)
            let placement = PrismOnboardingLayout.placement(
                anchor: anchor,
                cardSize: cardSize == .zero ? PrismOnboardingMetrics.estimatedCardSize : cardSize,
                bounds: bounds
            )

            ZStack(alignment: .topLeading) {
                dimLayer(anchor: anchor, bounds: bounds)

                if controller.isPresented, let anchor {
                    highlightRing(anchor: anchor)
                }

                if controller.isPresented {
                    card(copy: copy)
                        .frame(width: PrismOnboardingMetrics.cardWidth)
                        .background(cardSizeReader)
                        .position(x: placement.frame.midX, y: placement.frame.midY)
                        .animation(.easeOut(duration: 0.2), value: cardSize)
                        .transition(.opacity.combined(with: .offset(y: 12)))
                        .id(controller.step)
                        .zIndex(2)
                }
            }
            .frame(width: bounds.width, height: bounds.height)
            .animation(.easeOut(duration: 0.25), value: controller.isPresented)
            .animation(.easeInOut(duration: 0.3), value: controller.step)
            .onPreferenceChange(PrismOnboardingCardSizePreferenceKey.self) { size in
                guard size.width > 0, size.height > 0, size != cardSize else { return }
                cardSize = size
            }
        }
        .allowsHitTesting(controller.isPresented)
        .onExitCommand {
            guard controller.isPresented else { return }
            controller.skip()
        }
        .accessibilityIdentifier("prism.onboarding.overlay")
    }

    // MARK: Layers

    private func dimLayer(anchor: CGRect?, bounds: CGSize) -> some View {
        ZStack {
            Color.black
                .opacity(controller.isPresented ? 0.6 : 0)

            if controller.isPresented, let anchor {
                RoundedRectangle(
                    cornerRadius: PrismOnboardingMetrics.highlightCornerRadius,
                    style: .continuous
                )
                .frame(
                    width: anchor.width + PrismOnboardingMetrics.highlightInset * 2,
                    height: anchor.height + PrismOnboardingMetrics.highlightInset * 2
                )
                .position(x: anchor.midX, y: anchor.midY)
                .blendMode(.destinationOut)
            }
        }
        .compositingGroup()
        .frame(width: bounds.width, height: bounds.height)
        .animation(.easeInOut(duration: 0.3), value: controller.step)
        .animation(.easeOut(duration: 0.25), value: controller.isPresented)
    }

    private func highlightRing(anchor: CGRect) -> some View {
        RoundedRectangle(
            cornerRadius: PrismOnboardingMetrics.highlightCornerRadius,
            style: .continuous
        )
        .stroke(accent.opacity(0.85), lineWidth: 1.5)
        .frame(
            width: anchor.width + PrismOnboardingMetrics.highlightInset * 2,
            height: anchor.height + PrismOnboardingMetrics.highlightInset * 2
        )
        .shadow(color: accent.opacity(0.35), radius: 12)
        .position(x: anchor.midX, y: anchor.midY)
        .allowsHitTesting(false)
        .animation(.easeInOut(duration: 0.3), value: controller.step)
        .animation(.easeOut(duration: 0.25), value: controller.isPresented)
    }

    // MARK: Card

    private func card(copy: PrismOnboardingCopy) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 8) {
                Circle()
                    .fill(accent)
                    .frame(width: 6, height: 6)
                Text(copy.eyebrow)
                    .font(.system(size: 9, weight: .bold))
                    .tracking(1.3)
                    .foregroundStyle(PrismOnboardingPalette.muted)
                Spacer(minLength: 0)
                Text("\(controller.step.index + 1) / \(PrismOnboardingStep.allCases.count)")
                    .font(.system(size: 9, weight: .medium, design: .monospaced))
                    .foregroundStyle(PrismOnboardingPalette.dim)
            }

            Text(copy.title)
                .font(.system(size: 18, weight: .semibold))
                .foregroundStyle(PrismOnboardingPalette.text)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 12)

            Text(copy.message)
                .font(.system(size: 12))
                .foregroundStyle(PrismOnboardingPalette.muted)
                .lineSpacing(3)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 7)

            if controller.step == .language {
                languagePicker
                    .padding(.top, 14)
            }

            progressDots
                .padding(.top, 16)

            HStack(spacing: 8) {
                Button(action: controller.skip) {
                    Text(copy.skip)
                        .font(.system(size: 11))
                        .foregroundStyle(PrismOnboardingPalette.dim)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityIdentifier("prism.onboarding.skip")

                Spacer(minLength: 0)

                secondaryButton(
                    title: copy.back,
                    enabled: controller.step.previous != nil,
                    identifier: "prism.onboarding.back",
                    action: controller.back
                )

                Button {
                    if controller.step.isLast {
                        controller.finish()
                    } else {
                        controller.next()
                    }
                } label: {
                    Text(controller.step.isLast ? copy.done : copy.next)
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(PrismOnboardingPalette.onAccent)
                        .frame(minWidth: 84)
                        .frame(height: 30)
                        .background(accent, in: RoundedRectangle(cornerRadius: 7, style: .continuous))
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityIdentifier(controller.step.isLast ? "prism.onboarding.done" : "prism.onboarding.next")
            }
            .padding(.top, 16)
        }
        .padding(22)
        .background(PrismOnboardingPalette.surface)
        .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .stroke(PrismOnboardingPalette.line, lineWidth: 1)
        )
        .shadow(color: PrismOnboardingPalette.shadow, radius: 28, y: 14)
    }

    private func secondaryButton(
        title: String,
        enabled: Bool,
        identifier: String,
        action: @escaping () -> Void
    ) -> some View {
        Button(action: action) {
            Text(title)
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(enabled ? PrismOnboardingPalette.text : PrismOnboardingPalette.dim)
                .frame(minWidth: 70)
                .frame(height: 30)
                .padding(.horizontal, 4)
                .background(
                    PrismOnboardingPalette.surfaceRaised.opacity(enabled ? 1 : 0.5),
                    in: RoundedRectangle(cornerRadius: 7, style: .continuous)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 7, style: .continuous)
                        .stroke(PrismOnboardingPalette.line, lineWidth: 1)
                )
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(!enabled)
        .accessibilityIdentifier(identifier)
    }

    private var languagePicker: some View {
        HStack(spacing: 8) {
            ForEach(AppLanguage.allCases) { option in
                let selected = option == language
                Button {
                    language = option
                } label: {
                    Text(option.prismOnboardingNativeName)
                        .font(.system(size: 11, weight: selected ? .semibold : .regular))
                        .foregroundStyle(selected ? accent : PrismOnboardingPalette.muted)
                        .frame(maxWidth: .infinity)
                        .frame(height: 30)
                        .background(
                            selected ? accent.opacity(0.12) : PrismOnboardingPalette.surfaceRaised,
                            in: RoundedRectangle(cornerRadius: 7, style: .continuous)
                        )
                        .overlay(
                            RoundedRectangle(cornerRadius: 7, style: .continuous)
                                .stroke(
                                    selected ? accent.opacity(0.8) : PrismOnboardingPalette.line,
                                    lineWidth: 1
                                )
                        )
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(selected ? .isSelected : [])
                .accessibilityIdentifier("prism.onboarding.language.\(option.rawValue)")
            }
        }
        .animation(.easeOut(duration: 0.18), value: language)
    }

    private var progressDots: some View {
        HStack(spacing: 6) {
            ForEach(PrismOnboardingStep.allCases) { step in
                Capsule(style: .continuous)
                    .fill(step == controller.step ? accent : PrismOnboardingPalette.subtleFill)
                    .frame(width: step == controller.step ? 16 : 6, height: 6)
            }
        }
        .animation(.easeInOut(duration: 0.25), value: controller.step)
        .accessibilityIdentifier("prism.onboarding.progress")
    }

    private var cardSizeReader: some View {
        GeometryReader { proxy in
            Color.clear.preference(
                key: PrismOnboardingCardSizePreferenceKey.self,
                value: proxy.size
            )
        }
    }

    // MARK: Geometry

    private func localAnchor(globalOrigin: CGPoint, bounds: CGSize) -> CGRect? {
        guard let global = anchorRects[controller.step.anchorID] else { return nil }
        let rect = CGRect(
            x: global.minX - globalOrigin.x,
            y: global.minY - globalOrigin.y,
            width: global.width,
            height: global.height
        )
        guard rect.width > 1, rect.height > 1 else { return nil }
        let visible = rect.intersection(CGRect(origin: .zero, size: bounds))
        guard !visible.isNull, visible.width > 1, visible.height > 1 else { return nil }
        return rect
    }
}

// MARK: - Integration

public extension View {
    /// Publishes this view's frame for the onboarding spotlight.
    ///
    /// - Parameter id: anchor identifier; `PrismOnboardingStep.rawValue` by default.
    func prismOnboardingAnchor(_ id: String) -> some View {
        modifier(PrismOnboardingAnchorModifier(id: id))
    }

    /// Publishes this view's frame for the spotlight of a specific step.
    func prismOnboardingAnchor(_ step: PrismOnboardingStep) -> some View {
        prismOnboardingAnchor(step.anchorID)
    }

    /// Attaches the onboarding overlay and feeds it every anchor registered below.
    ///
    /// ```swift
    /// @StateObject private var onboarding = PrismOnboardingController()
    ///
    /// content
    ///     .prismOnboardingAnchor(.modes)       // on the mode switch
    ///     .prismOnboardingAnchor("actions")    // on the actions control
    ///     .prismOnboardingOverlay(controller: onboarding, language: $model.language)
    ///     .onAppear { onboarding.startIfNeeded() }
    /// ```
    func prismOnboardingOverlay(
        controller: PrismOnboardingController,
        language: Binding<AppLanguage>,
        accent: Color = PrismDefaultAccent.color
    ) -> some View {
        overlayPreferenceValue(PrismOnboardingAnchorPreferenceKey.self) { anchors in
            PrismOnboardingOverlay(
                controller: controller,
                language: language,
                anchorRects: anchors,
                accent: accent
            )
        }
    }
}

// MARK: - Private support

private struct PrismOnboardingCardSizePreferenceKey: PreferenceKey {
    static var defaultValue: CGSize { .zero }

    static func reduce(value: inout CGSize, nextValue: () -> CGSize) {
        let next = nextValue()
        if next.width > 0, next.height > 0 {
            value = next
        }
    }
}

private enum PrismOnboardingMetrics {
    static let cardWidth: CGFloat = 360
    static let estimatedCardSize = CGSize(width: cardWidth, height: 296)
    static let highlightCornerRadius: CGFloat = 10
    static let highlightInset: CGFloat = 7
}

private enum PrismOnboardingPalette {
    // Every surface is taken from `PrismThemePalette`, so the tour card follows
    // the light/dark choice instead of pinning a dark card on a light window.
    static let text = PrismThemePalette.color(PrismThemePalette.text)
    static let muted = PrismThemePalette.color(PrismThemePalette.muted)
    static let dim = PrismThemePalette.color(PrismThemePalette.dim)
    static let surface = PrismThemePalette.color(PrismThemePalette.surface)
    static let surfaceRaised = PrismThemePalette.color(PrismThemePalette.surfaceRaised)
    static let line = PrismThemePalette.color(PrismThemePalette.line)
    static let subtleFill = PrismThemePalette.color(PrismThemePalette.subtleFill)
    static let onAccent = PrismThemePalette.color(PrismThemePalette.onAccent)
    static let shadow = PrismThemePalette.color(PrismThemePalette.overlayShadow)
}

private extension AppLanguage {
    /// Three-language lookup used by the onboarding copy.
    ///
    /// The Chinese translation is supplied inline because `PrismOnboarding.swift`
    /// is the only file this pass may add: `ChineseLocalizations` stays untouched,
    /// while the source-scan localization test still sees a matching translation.
    func prismOnboardingText(russian: String, english: String, chinese: String) -> String {
        switch self {
        case .russian:
            return russian
        case .english:
            return english
        case .chinese:
            return chinese
        }
    }

    /// Native language name shown on the language step, readable in any UI language.
    var prismOnboardingNativeName: String {
        switch self {
        case .russian:
            return "Русский"
        case .english:
            return "English"
        case .chinese:
            return "中文"
        }
    }
}
