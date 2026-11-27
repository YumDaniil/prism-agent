import Foundation
import SwiftUI

/// Opens a model's reasoning panel only after the pointer rests on its row,
/// and closes it again as soon as the pointer leaves both the row and the panel.
///
/// The row and the panel report hover separately: moving from the row into the
/// open panel must not count as leaving, otherwise the panel would close before
/// a level can be picked. A short hide delay covers the gap between the two.
public final class PrismReasoningHoverController: ObservableObject {
    public enum Zone: Sendable {
        case row
        case panel
    }

    /// How long the pointer must rest on a model row before the panel appears.
    public static let revealDelay: TimeInterval = 1.0
    /// Grace period that lets the pointer travel from the row into the open panel.
    public static let hideDelay: TimeInterval = 0.22

    @Published public private(set) var isPresented = false

    private let revealDelay: TimeInterval
    private let hideDelay: TimeInterval
    private var isRowHovered = false
    private var isPanelHovered = false
    private var revealTask: Task<Void, Never>?
    private var hideTask: Task<Void, Never>?

    public init(
        revealDelay: TimeInterval = PrismReasoningHoverController.revealDelay,
        hideDelay: TimeInterval = PrismReasoningHoverController.hideDelay
    ) {
        self.revealDelay = revealDelay
        self.hideDelay = hideDelay
    }

    private var isHovered: Bool { isRowHovered || isPanelHovered }

    @MainActor
    public func setHovering(_ hovering: Bool, in zone: Zone) {
        switch zone {
        case .row: isRowHovered = hovering
        case .panel: isPanelHovered = hovering
        }
        updatePresentation()
    }

    /// Close from a click on a level or from the popover itself.
    @MainActor
    public func dismiss() {
        revealTask?.cancel()
        hideTask?.cancel()
        revealTask = nil
        hideTask = nil
        isPresented = false
    }

    @MainActor
    private func updatePresentation() {
        if isHovered {
            hideTask?.cancel()
            hideTask = nil
            guard !isPresented, revealTask == nil else { return }
            let delay = revealDelay
            revealTask = Task { [weak self] in
                try? await Task.sleep(nanoseconds: Self.nanoseconds(delay))
                guard !Task.isCancelled, let self else { return }
                self.revealTask = nil
                self.isPresented = true
            }
        } else {
            revealTask?.cancel()
            revealTask = nil
            guard isPresented, hideTask == nil else { return }
            let delay = hideDelay
            hideTask = Task { [weak self] in
                try? await Task.sleep(nanoseconds: Self.nanoseconds(delay))
                guard !Task.isCancelled, let self else { return }
                self.hideTask = nil
                self.isPresented = false
            }
        }
    }

    private static func nanoseconds(_ seconds: TimeInterval) -> UInt64 {
        UInt64(max(0, seconds) * 1_000_000_000)
    }
}
