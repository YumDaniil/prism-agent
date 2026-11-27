import XCTest
@testable import PrismMacOS

/// The long-task notification asked for the system permission at the moment a
/// task finished, and a refusal looked exactly like a delivery. These tests pin
/// the "ask early, respect a refusal, never re-prompt" behaviour.
@MainActor
final class NotificationPermissionTests: XCTestCase {
    private final class ManualClock: @unchecked Sendable {
        private(set) var date: Date
        init(date: Date) { self.date = date }
        func advance(_ seconds: TimeInterval) { date = date.addingTimeInterval(seconds) }
    }

    private actor RecordingScheduler: PrismUserNotificationScheduling {
        private var delivered: [PrismLongTaskNotification] = []
        private var deliveryResult = true

        func setDeliveryResult(_ value: Bool) { deliveryResult = value }
        func requestAuthorization() async -> Bool { true }

        func deliver(_ notification: PrismLongTaskNotification) async -> Bool {
            delivered.append(notification)
            return deliveryResult
        }

        func cancel(identifier: String) async {}
        func notifications() -> [PrismLongTaskNotification] { delivered }
    }

    // MARK: - Controller

    func testPermissionIsRequestedOnceAndTheRefusalIsRemembered() async {
        let provider = PrismStubNotificationPermission(state: .notDetermined, result: .denied)
        let controller = PrismNotificationPermissionController(provider: provider)

        let first = await controller.requestIfNeeded()
        XCTAssertEqual(first, .denied)
        XCTAssertTrue(controller.didRequest)
        XCTAssertEqual(provider.requestCount, 1)

        let second = await controller.requestIfNeeded()
        XCTAssertEqual(second, .denied)
        XCTAssertEqual(provider.requestCount, 1, "a refusal must never be re-prompted")

        let third = await controller.requestIfNeeded()
        XCTAssertEqual(third, .denied)
        XCTAssertEqual(provider.requestCount, 1)
    }

    func testAlreadyAuthorizedDoesNotPrompt() async {
        let provider = PrismStubNotificationPermission(state: .authorized)
        let controller = PrismNotificationPermissionController(provider: provider)

        let state = await controller.requestIfNeeded()

        XCTAssertEqual(state, .authorized)
        XCTAssertEqual(provider.requestCount, 0)
        XCTAssertTrue(controller.canDeliver)
        XCTAssertNil(controller.hint(in: .russian))
    }

    func testRefusalProducesALocalizedHint() async {
        let provider = PrismStubNotificationPermission(state: .denied)
        let controller = PrismNotificationPermissionController(provider: provider)
        _ = await controller.refresh()

        XCTAssertFalse(controller.canDeliver)
        let russian = controller.hint(in: .russian) ?? ""
        let english = controller.hint(in: .english) ?? ""
        XCTAssertTrue(russian.contains("Уведомления выключены"))
        XCTAssertTrue(english.contains("Notifications are turned off"))
    }

    func testUnsupportedPlatformIsReportedNotRequested() async {
        let provider = PrismStubNotificationPermission(state: .unsupported)
        let controller = PrismNotificationPermissionController(provider: provider)

        let state = await controller.requestIfNeeded()

        XCTAssertEqual(state, .unsupported)
        XCTAssertEqual(provider.requestCount, 0)
        XCTAssertNotNil(controller.hint(in: .russian))
    }

    // MARK: - Monitor

    private func makeMonitor(
        scheduler: RecordingScheduler,
        permission: PrismNotificationPermission,
        clock: ManualClock
    ) -> PrismLongTaskMonitor {
        let provider = PrismStubNotificationPermission(state: permission)
        let controller = PrismNotificationPermissionController(provider: provider)
        return PrismLongTaskMonitor(
            threshold: 1,
            scheduler: scheduler,
            permissions: controller,
            now: { clock.date }
        )
    }

    func testDeniedPermissionStopsDeliveryAndIsReported() async {
        let clock = ManualClock(date: Date(timeIntervalSince1970: 1_000))
        let scheduler = RecordingScheduler()
        let monitor = makeMonitor(scheduler: scheduler, permission: .denied, clock: clock)
        let id = UUID()

        monitor.start(id: id, label: "Сборка")
        clock.advance(45)
        let sent = await monitor.finish(id: id)

        XCTAssertFalse(sent)
        XCTAssertEqual(monitor.lastOutcome, .permissionDenied)
        let delivered = await scheduler.notifications()
        XCTAssertTrue(delivered.isEmpty, "a denied permission must not reach the notification centre")
    }

    func testAuthorizedPermissionDelivers() async {
        let clock = ManualClock(date: Date(timeIntervalSince1970: 1_000))
        let scheduler = RecordingScheduler()
        let monitor = makeMonitor(scheduler: scheduler, permission: .authorized, clock: clock)
        let id = UUID()

        monitor.start(id: id, label: "Сборка")
        clock.advance(45)
        let sent = await monitor.finish(id: id)

        XCTAssertTrue(sent)
        XCTAssertEqual(monitor.lastOutcome, .delivered)
        let delivered = await scheduler.notifications()
        XCTAssertEqual(delivered.count, 1)
        XCTAssertEqual(delivered.first?.identifier, PrismLongTaskMonitor.identifier(for: id))
    }

    func testNotDeterminedIsAskedWhenTheTurnFinishes() async {
        let clock = ManualClock(date: Date(timeIntervalSince1970: 1_000))
        let scheduler = RecordingScheduler()
        let provider = PrismStubNotificationPermission(state: .notDetermined, result: .denied)
        let controller = PrismNotificationPermissionController(provider: provider)
        let monitor = PrismLongTaskMonitor(
            threshold: 1,
            scheduler: scheduler,
            permissions: controller,
            now: { clock.date }
        )
        let id = UUID()

        monitor.start(id: id, label: "Сборка")
        clock.advance(45)
        let sent = await monitor.finish(id: id)

        XCTAssertFalse(sent)
        XCTAssertEqual(monitor.lastOutcome, .permissionDenied)
        XCTAssertEqual(provider.requestCount, 1)
    }

    func testShortTurnNeverTouchesThePermission() async {
        let clock = ManualClock(date: Date(timeIntervalSince1970: 1_000))
        let scheduler = RecordingScheduler()
        let provider = PrismStubNotificationPermission(state: .notDetermined)
        let controller = PrismNotificationPermissionController(provider: provider)
        let monitor = PrismLongTaskMonitor(threshold: 30, scheduler: scheduler, permissions: controller, now: { clock.date })
        let id = UUID()

        monitor.start(id: id, label: "Быстро")
        clock.advance(5)
        _ = await monitor.finish(id: id)

        XCTAssertEqual(monitor.lastOutcome, .shortTask)
        XCTAssertEqual(provider.requestCount, 0)
        let delivered = await scheduler.notifications()
        XCTAssertTrue(delivered.isEmpty)
    }

    func testUnknownTaskIsReportedAsNotTracked() async {
        let clock = ManualClock(date: Date(timeIntervalSince1970: 1_000))
        let monitor = makeMonitor(scheduler: RecordingScheduler(), permission: .authorized, clock: clock)

        _ = await monitor.finish(id: UUID())

        XCTAssertEqual(monitor.lastOutcome, .notTracked)
    }

    func testSchedulerFailureIsNotReportedAsDelivered() async {
        let clock = ManualClock(date: Date(timeIntervalSince1970: 1_000))
        let scheduler = RecordingScheduler()
        await scheduler.setDeliveryResult(false)
        let monitor = makeMonitor(scheduler: scheduler, permission: .authorized, clock: clock)
        let id = UUID()

        monitor.start(id: id, label: "Сборка")
        clock.advance(45)
        let sent = await monitor.finish(id: id)

        XCTAssertFalse(sent)
        XCTAssertEqual(monitor.lastOutcome, .deliveryFailed)
    }
}
