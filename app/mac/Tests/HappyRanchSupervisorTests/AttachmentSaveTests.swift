import XCTest
import Foundation
import Darwin
@testable import HappyRanchSupervisor

final class AttachmentSaveTests: XCTestCase {
    private let tag = "\"sha256-" + String(repeating: "a", count: 64) + "\""
    func testExactSlicesEmptyAndChangedIdentity() throws {
        XCTAssertFalse(AttachmentPolicy.identifier("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa\n"))
        XCTAssertFalse(AttachmentPolicy.privatePath("/api/v1/orgs/test/threads/t/attachments/a\n"))
        XCTAssertEqual(AttachmentPolicy.safeName("  ..a/\u{202e}b..  "), "a__b")
        let headers = ["etag": tag, "content-range": "bytes 0-3/4", "content-length": "4"]
        let first = try AttachmentSlice(status: 206, headers: headers, offset: 0, size: 10, empty: false)
        XCTAssertEqual(first.total, 4); try first.validateCount(4)
        for count in [0, 3, 5] { XCTAssertThrowsError(try first.validateCount(count)) }
        for (key, value) in [("etag", "W/" + tag), ("content-range", "bytes 1-3/4"), ("content-length", "5"),
                             ("content-encoding", "gzip"), ("transfer-encoding", "chunked")] {
            var bad = headers; bad[key] = value
            XCTAssertThrowsError(try AttachmentSlice(status: 206, headers: bad, offset: 0, size: 10, empty: false))
        }
        XCTAssertThrowsError(try AttachmentSlice(status: 200, headers: headers, offset: 0, size: 10, empty: false))
        var changed = headers; changed["etag"] = "\"sha256-" + String(repeating: "b", count: 64) + "\""
        XCTAssertThrowsError(try AttachmentSlice(status: 206, headers: changed, offset: 0, size: 10, empty: false, previous: first)) {
            XCTAssertEqual($0 as? AttachmentFailure, .sourceChanged)
        }
        let empty = try AttachmentSlice(status: 200, headers: ["etag": tag, "content-length": "0"], offset: 0, size: 1, empty: true)
        XCTAssertEqual(empty.total, 0); try empty.validateCount(0)
    }
    func testRetryCodesAttemptsAndOriginalDeadline() throws {
        for (status, code) in [(429, "attachment_stream_busy"), (503, "attachment_reads_busy")] {
            var clock = AttachmentRetry(now: 10)
            let body = Data(("{\"error\":\"" + code + "\"}").utf8)
            for now in [10.0, 11, 12] { XCTAssertEqual(try clock.next(status: status, headers: ["retry-after": "1"], body: body, now: now), 25) }
            XCTAssertThrowsError(try clock.next(status: status, headers: ["retry-after": "1"], body: body, now: 13))
            var expired = AttachmentRetry(now: 10)
            XCTAssertThrowsError(try expired.next(status: status, headers: ["retry-after": "1"], body: body, now: 24))
        }
        var retry = AttachmentRetry(now: 0)
        XCTAssertThrowsError(try retry.next(status: 502, headers: [:], body: Data("{\"error\":\"attachment_response_too_large\"}".utf8), now: 0)) {
            XCTAssertEqual($0 as? AttachmentFailure, .connectionUnsuitable)
        }
        XCTAssertNil(try retry.next(status: 429, headers: [:], body: Data("{\"error\":\"attachment_stream_busy\"}".utf8), now: 0))
        for status in [401, 403, 404, 416, 500] { XCTAssertNil(try retry.next(status: status, headers: [:], body: Data(), now: 0)) }
    }
    func testFourSlotsAndByteCreditRefuseImmediately() async {
        let slots = AttachmentReadSlots()
        for _ in 0..<4 { XCTAssertTrue(slots.acquire()) }
        XCTAssertFalse(slots.acquire()); slots.release(); XCTAssertTrue(slots.acquire())
        for _ in 0..<4 { slots.release() }; XCTAssertEqual(slots.active, 0)
        let transfer = AppAPITransfer()
        for _ in 0..<33 { transfer.emit(.bytes(Data(repeating: 1, count: 65536))) }
        XCTAssertTrue(transfer.isCancelled)
        XCTAssertLessThanOrEqual(transfer.peakQueuedBytes, AppAPITransfer.maximumQueuedBytes)
        do { for try await _ in transfer.events {}; XCTFail("Dropped/over-credit data cannot finish successfully") }
        catch { XCTAssertEqual(error as? AppAPIError, .slowReader) }
    }
    func testCancellationSettlesEveryNativeWaitWithoutMainRunLoop() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: root) }
        for phase in [AttachmentSavePhase.panel, .snapshot, .question, .transfer, .retryWait] {
            let workers = AttachmentSaveWorkers(), state = AttachmentSaveState()
            let entered = DispatchSemaphore(value: 0), ended = DispatchSemaphore(value: 0)
            let shutdown = DispatchSemaphore(value: 0), descriptor = AttachmentDescriptorCapture()
            let (id, decision): (UUID, AttachmentDecision<Bool>) = state.decision()
            try state.transition(phase)
            try workers.start(state) {
                let folder = try? AttachmentDestination(url: root.appendingPathComponent("owned"))
                descriptor.set(folder?.directory ?? -1)
                defer { withExtendedLifetime(folder) {} }
                entered.signal()
                do { _ = try await decision.wait(); XCTFail("App close must fail the original decision") }
                catch { XCTAssertEqual(error as? AttachmentFailure, .appClosed) }
                state.removeDecision(id); ended.signal()
            }
            XCTAssertEqual(entered.wait(timeout: .now() + 2), .success)
            DispatchQueue.global().async { workers.shutdownAndWait(); shutdown.signal() }
            // Block this thread; NO run-loop pumping, sheet callback or MainActor hop.
            let outcome = shutdown.wait(timeout: .now() + 2)
            XCTAssertEqual(outcome, .success)
            if outcome == .timedOut { decision.settle(.failure(.appClosed)) } // Test cleanup keeps the failure.
            XCTAssertEqual(ended.wait(timeout: .now() + 1), .success); XCTAssertEqual(workers.active, 0)
            XCTAssertGreaterThanOrEqual(descriptor.get(), 0)
            let flags = fcntl(descriptor.get(), F_GETFD), code = errno
            XCTAssertEqual(flags, -1); XCTAssertEqual(code, EBADF)
            XCTAssertEqual(state.phase, .finished)
        }
        let state = AttachmentSaveState()
        try state.beginPublish(); state.cancel(.appClosed)
        XCTAssertNil(state.reason, "Once publishing wins, cancellation cannot abandon disk reconciliation")
    }
    func testCancelledBeforeWorkerStartsCannotSendAndLateDecisionCannotWin() async throws {
        let state = AttachmentSaveState()
        let transfer = AppAPITransfer(admission: { state.reason == nil })
        state.cancel(.targetChanged)
        XCTAssertFalse(transfer.beginRequest(), "Late dial/readiness cannot send after owner cancellation")
        let (_, decision): (UUID, AttachmentDecision<Bool>) = state.decision()
        XCTAssertFalse(decision.settle(.success(true)))
        do { _ = try await decision.wait(); XCTFail("A later panel reply must not resurrect the operation") }
        catch { XCTAssertEqual(error as? AttachmentFailure, .targetChanged) }
        XCTAssertThrowsError(try state.check())
        let next = AttachmentSaveState(); XCTAssertNoThrow(try next.transition(.panel))
    }
    func testAttachmentFramingDuplicateConnectionAndTrailingBytes() throws {
        var parser = AppHTTPResponseParser(attachmentEmpty: false)
        let head = "HTTP/1.1 206 Partial Content\r\nContent-Length: 1\r\nConnection: close\r\nConnection: close\r\nETag: \(tag)\r\n\r\n"
        _ = try parser.receive(Data((head + "x").utf8))
        XCTAssertFalse(parser.complete, "Must observe EOF to detect extra representation bytes")
        _ = try parser.receive(Data(), eof: true); XCTAssertTrue(parser.complete)
        for suffix in ["xx", ""] {
            var bad = AppHTTPResponseParser(attachmentEmpty: false)
            XCTAssertThrowsError(try bad.receive(Data((head + suffix).utf8), eof: true))
        }
        for extra in ["ETag: \(tag)\r\n", "Connection: keep-alive\r\n", "Content-Length: 1\r\n"] {
            var bad = AppHTTPResponseParser(attachmentEmpty: false)
            XCTAssertThrowsError(try bad.receive(Data((head.replacingOccurrences(of: "\r\n\r\n", with: "\r\n" + extra + "\r\n") + "x").utf8), eof: true))
        }
        var ordinary = AppHTTPResponseParser()
        XCTAssertThrowsError(try ordinary.receive(Data((head + "x").utf8)), "Duplicate exception is attachment-only")
        var full = AppHTTPResponseParser(attachmentEmpty: false)
        XCTAssertThrowsError(try full.receive(Data("HTTP/1.1 200 OK\r\nContent-Length: 1000000000\r\n\r\n".utf8)))
    }
    func testFileCustodyConsentArrivalRenamedFolderAndEmptyPublication() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: root) }
        let original = root.appendingPathComponent("Downloads"), moved = root.appendingPathComponent("Moved")
        try FileManager.default.createDirectory(at: original, withIntermediateDirectories: true)
        let link = root.appendingPathComponent("Linked")
        try FileManager.default.createSymbolicLink(at: link, withDestinationURL: original)
        let selected = link.appendingPathComponent("附件.txt")
        let destination = try AttachmentDestination(url: selected)
        try FileManager.default.moveItem(at: original, to: moved)
        let file = try AttachmentFile(destination); try file.probe()
        try file.seal(count: 0, consume: { _ in XCTFail("Empty file has no bytes") }, valid: { true })
        try file.publish(); try file.finish()
        XCTAssertEqual(try Data(contentsOf: moved.appendingPathComponent("附件.txt")), Data())
        let arrival = moved.appendingPathComponent("arrival")
        let free = try AttachmentDestination(url: arrival)
        try Data("existing".utf8).write(to: arrival)
        let blocked = try AttachmentFile(free); try blocked.probe()
        try blocked.seal(count: 0, consume: { _ in }, valid: { true })
        XCTAssertThrowsError(try blocked.publish()); try blocked.finish()
        XCTAssertEqual(try Data(contentsOf: arrival), Data("existing".utf8))
        let consented = try AttachmentDestination(url: arrival)
        try Data("concurrent edit".utf8).write(to: arrival)
        let changed = try AttachmentFile(consented); try changed.probe()
        try changed.seal(count: 0, consume: { _ in }, valid: { true })
        XCTAssertThrowsError(try changed.publish()); try changed.finish()
        XCTAssertEqual(try Data(contentsOf: arrival), Data("concurrent edit".utf8))
        // Consent to that exact current file now succeeds, disposes only the
        // displaced snapshot and leaves no partial/quarantine entries behind.
        let accepted = try AttachmentDestination(url: arrival)
        let replacement = try AttachmentFile(accepted); try replacement.probe()
        try replacement.write(Data("new".utf8), check: {}, didWrite: { _ in })
        try replacement.seal(count: 3, consume: { _ in }, valid: { true })
        try replacement.publish(); try replacement.finish()
        XCTAssertEqual(try Data(contentsOf: arrival), Data("new".utf8))
        XCTAssertFalse(try FileManager.default.contentsOfDirectory(atPath: moved.path).contains { $0.hasPrefix(".happyranch-save-") })
    }

    func testReaderFaultsStopWithoutReplayAndReleaseSlots() async throws {
        let tag = self.tag
        for (status, headers, body, error, expected) in [
            (200, ["etag": tag, "content-length": "1"], Data([0]), nil, AttachmentFailure.invalidResponse),
            (206, ["etag": tag, "content-length": "1", "content-range": "bytes 0-0/1"], Data(), nil, .incompleteBody),
            (206, ["etag": tag, "content-length": "1", "content-range": "bytes 0-0/1"], Data([0, 1]), nil, .invalidResponse),
            (206, ["etag": tag, "content-length": "1", "content-range": "bytes 0-0/1"], Data(), AppAPIError.unavailable, .incompleteBody),
            (401, [:], Data(), nil, .authenticationRequired), (403, [:], Data(), nil, .accessDenied),
            (404, [:], Data(), nil, .notFound), (416, [:], Data(), nil, .rangeNotSatisfiable),
            (502, [:], Data("{\"error\":\"attachment_response_too_large\"}".utf8), nil, .connectionUnsuitable)
        ] as [(Int, [String: String], Data, AppAPIError?, AttachmentFailure)] {
            let source = AttachmentFaultTransport(status: status, fields: headers, body: body, failure: error)
            let state = AttachmentSaveState()
            let reader = try AttachmentRangeReader(transport: source, path: "/api/v1/orgs/test/threads/t/attachments/a", state: state)
            do { _ = try await reader.read(offset: 0); XCTFail("Invalid response must not become a validated slice") }
            catch { XCTAssertEqual(error as? AttachmentFailure, expected) }
            XCTAssertEqual(source.count, 1); XCTAssertEqual(AttachmentReadSlots.shared.active, 0)
        }
        let source = AttachmentFaultTransport(status: 200, fields: [:], body: Data(), failure: nil)
        let state = AttachmentSaveState(); state.cancel(.appClosed)
        let reader = try AttachmentRangeReader(transport: source, path: "/api/v1/orgs/test/threads/t/attachments/a", state: state)
        do { _ = try await reader.read(offset: 0); XCTFail("Closed owner cannot send") }
        catch { XCTAssertEqual(error as? AttachmentFailure, .appClosed) }
        XCTAssertEqual(source.count, 0)
    }
    func testProofAndIfRangeStayOnTheirExactRoutes() {
        let headers = ["If-Range": tag, "X-HappyRanch-File-Proof": "synthetic"]
        let privatePath = "/api/v1/orgs/test/threads/THR-1/attachments/file-1"
        XCTAssertEqual(AppAPIHeaders.request(headers, method: "GET", target: privatePath).count, 2)
        for target in ["/api/v1/orgs", privatePath + "/more", "/api/v1/orgs/test/artifacts/file"] {
            XCTAssertTrue(AppAPIHeaders.request(headers, method: "GET", target: target).isEmpty)
        }
        XCTAssertEqual(AppAPIHeaders.request(headers, method: "PUT", target: "/api/v1/orgs/test/thread-file-operations/id/check/0"), ["x-happyranch-file-proof": "synthetic"])
    }
}

private final class AttachmentFaultTransport: AppAPITransport, @unchecked Sendable {
    let status: Int
    let fields: [String: String]
    let body: Data
    let failure: AppAPIError?
    private let lock = NSLock()
    private var requests = 0
    var count: Int { lock.withLock { requests } }
    init(status: Int, fields: [String: String], body: Data, failure: AppAPIError?) {
        self.status = status; self.fields = fields; self.body = body; self.failure = failure
    }
    func appRequest(method: String, target: String, headers: [String: String], body: Data) -> AppAPITransfer {
        lock.withLock { requests += 1 }
        let transfer = AppAPITransfer()
        transfer.emit(.response(status, fields)); transfer.emit(.bytes(self.body)); transfer.finish(failure)
        return transfer
    }
}

private final class AttachmentDescriptorCapture: @unchecked Sendable {
    private let lock = NSLock()
    private var descriptor: Int32 = -1
    func set(_ value: Int32) { lock.withLock { descriptor = value } }
    func get() -> Int32 { lock.withLock { descriptor } }
}
