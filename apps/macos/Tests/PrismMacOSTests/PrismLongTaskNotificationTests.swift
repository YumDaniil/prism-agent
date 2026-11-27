import XCTest
@testable import PrismMacOS

@MainActor
final class PrismLongTaskNotificationTests: XCTestCase {
    private final class ManualClock: @unchecked Sendable {
        private(set) var date: Date

        init(date: Date) {
            self.date = date
        }

        func advance(_ seconds: TimeInterval) {
            date = date.addingTimeInterval(seconds)
        }
    }

    private actor RecordingNotificationScheduler: PrismUserNotificationScheduling {
        private var notifications: [PrismLongTaskNotification] = []
        private var cancelledIdentifiers: [String] = []

        func requestAuthorization() async -> Bool { true }

        func deliver(_ notification: PrismLongTaskNotification) async -> Bool {
            notifications.append(notification)
            return true
        }

        func cancel(identifier: String) async {
            cancelledIdentifiers.append(identifier)
        }

        func delivered() -> [PrismLongTaskNotification] { notifications }

        func cancelled() -> [String] { cancelledIdentifiers }
    }

    private func makeMonitor(
        threshold: TimeInterval = PrismLongTaskMonitor.defaultThreshold,
        scheduler: RecordingNotificationScheduler,
        clock: ManualClock
    ) -> PrismLongTaskMonitor {
        PrismLongTaskMonitor(
            threshold: threshold,
            scheduler: scheduler,
            now: { clock.date }
        )
    }

    func testShortTaskStaysSilent() async {
        let clock = ManualClock(date: Date(timeIntervalSince1970: 1_000))
        let scheduler = RecordingNotificationScheduler()
        let monitor = makeMonitor(scheduler: scheduler, clock: clock)
        let id = UUID()

        monitor.start(id: id, label: "Сборка")
        clock.advance(29)
        let sent = await monitor.finish(id: id)

        XCTAssertFalse(sent)
        XCTAssertEqual(monitor.activeTaskCount, 0)
        let delivered = await scheduler.delivered()
        XCTAssertTrue(delivered.isEmpty)
    }

    func testExactlyThirtySecondsStaysSilent() async {
        let clock = ManualClock(date: Date(timeIntervalSince1970: 1_000))
        let scheduler = RecordingNotificationScheduler()
        let monitor = makeMonitor(scheduler: scheduler, clock: clock)
        let id = UUID()

        monitor.start(id: id, label: "Сборка")
        clock.advance(30)
        let sent = await monitor.finish(id: id)

        XCTAssertFalse(sent)
        let delivered = await scheduler.delivered()
        XCTAssertTrue(delivered.isEmpty)
    }

    func testThirtyOneSecondsNotifies() async {
        let clock = ManualClock(date: Date(timeIntervalSince1970: 1_000))
        let scheduler = RecordingNotificationScheduler()
        let monitor = makeMonitor(scheduler: scheduler, clock: clock)
        let id = UUID()

        monitor.start(id: id, label: "Сборка")
        clock.advance(31)
        let sent = await monitor.finish(id: id)

        XCTAssertTrue(sent)
        let delivered = await scheduler.delivered()
        XCTAssertEqual(delivered.count, 1)
    }

    func testLongTaskNotificationCarriesLabelAndDuration() async throws {
        let clock = ManualClock(date: Date(timeIntervalSince1970: 1_000))
        let scheduler = RecordingNotificationScheduler()
        let monitor = makeMonitor(scheduler: scheduler, clock: clock)
        let id = UUID()

        monitor.start(id: id, label: "Исследование рынка")
        clock.advance(45)
        _ = await monitor.finish(id: id, language: .russian)

        let delivered = await scheduler.delivered()
        let notification = try XCTUnwrap(delivered.first)
        XCTAssertEqual(notification.identifier, PrismLongTaskMonitor.identifier(for: id))
        XCTAssertEqual(notification.title, "Задача завершена")
        XCTAssertTrue(notification.body.contains("Исследование рынка"))
        XCTAssertTrue(notification.body.contains("45"))
    }

    func testEnglishNotificationUsesEnglishCopy() async throws {
        let clock = ManualClock(date: Date(timeIntervalSince1970: 1_000))
        let scheduler = RecordingNotificationScheduler()
        let monitor = makeMonitor(scheduler: scheduler, clock: clock)
        let id = UUID()

        monitor.start(id: id, label: "Build")
        clock.advance(31)
        _ = await monitor.finish(id: id, language: .english)

        let delivered = await scheduler.delivered()
        let notification = try XCTUnwrap(delivered.first)
        XCTAssertEqual(notification.title, "Task finished")
        XCTAssertTrue(notification.body.contains("Build"))
        XCTAssertTrue(notification.body.contains("31"))
    }

    func testEmptyLabelStillProducesReadableBody() async throws {
        let clock = ManualClock(date: Date(timeIntervalSince1970: 1_000))
        let scheduler = RecordingNotificationScheduler()
        let monitor = makeMonitor(scheduler: scheduler, clock: clock)
        let id = UUID()

        monitor.start(id: id, label: "   ")
        clock.advance(60)
        _ = await monitor.finish(id: id, language: .russian)

        let delivered = await scheduler.delivered()
        let notification = try XCTUnwrap(delivered.first)
        XCTAssertTrue(notification.body.hasPrefix("Задача выполнялась 60 с"))
    }

    func testCancelledTaskNeverNotifies() async {
        let clock = ManualClock(date: Date(timeIntervalSince1970: 1_000))
        let scheduler = RecordingNotificationScheduler()
        let monitor = makeMonitor(scheduler: scheduler, clock: clock)
        let id = UUID()

        monitor.start(id: id, label: "Сборка")
        monitor.cancel(id: id)
        clock.advance(120)
        let sent = await monitor.finish(id: id)

        XCTAssertFalse(sent)
        let delivered = await scheduler.delivered()
        XCTAssertTrue(delivered.isEmpty)
        let cancelled = await scheduler.cancelled()
        XCTAssertEqual(cancelled, [PrismLongTaskMonitor.identifier(for: id)])
    }

    func testFinishingUnknownTaskDoesNothing() async {
        let clock = ManualClock(date: Date(timeIntervalSince1970: 1_000))
        let scheduler = RecordingNotificationScheduler()
        let monitor = makeMonitor(scheduler: scheduler, clock: clock)

        let sent = await monitor.finish(id: UUID())

        XCTAssertFalse(sent)
        let delivered = await scheduler.delivered()
        XCTAssertTrue(delivered.isEmpty)
    }

    func testThresholdCanBeChanged() {
        let scheduler = RecordingNotificationScheduler()
        let monitor = PrismLongTaskMonitor(scheduler: scheduler)

        XCTAssertEqual(monitor.threshold, 30)
        monitor.setThreshold(90)
        XCTAssertEqual(monitor.threshold, 90)
        monitor.setThreshold(0)
        XCTAssertEqual(monitor.threshold, 1)
    }
}
