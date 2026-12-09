import Foundation
import XCTest
import WebKit
import HappyRanchSupervisor
@testable import HappyRanchApp

@MainActor
private final class MediaTask: NSObject, WKURLSchemeTask {
    nonisolated let request: URLRequest
    var response: HTTPURLResponse?
    var data = Data()
    var completions = 0
    var failure: Error?
    let done = AttachmentDecision<Bool>()
    init(_ url: String, range: String? = nil, method: String = "GET", tag: String? = nil) {
        var request = URLRequest(url: URL(string: url)!)
        request.httpMethod = method
        request.setValue(range, forHTTPHeaderField: "Range")
        request.setValue(tag, forHTTPHeaderField: "If-Range")
        self.request = request
    }
    nonisolated func didReceive(_ response: URLResponse) { MainActor.assumeIsolated { self.response = response as? HTTPURLResponse } }
    nonisolated func didReceive(_ data: Data) { MainActor.assumeIsolated { self.data.append(data) } }
    nonisolated func didFinish() { MainActor.assumeIsolated { completions += 1; done.settle(.success(true)) } }
    nonisolated func didFailWithError(_ error: Error) { MainActor.assumeIsolated { failure = error; completions += 1; done.settle(.success(false)) } }
}

private final class MediaSource: AppAPITransport, @unchecked Sendable {
    static let tag = "\"sha256-" + String(repeating: "a", count: 64) + "\""
    let lock = NSLock()
    var headers: [[String: String]] = []
    var transfers: [AppAPITransfer] = []
    let hold: Bool
    let changed: Bool
    init(hold: Bool = false, changed: Bool = false) { self.hold = hold; self.changed = changed }
    var count: Int { lock.withLock { headers.count } }
    func appRequest(method: String, target: String, headers: [String: String], body: Data) -> AppAPITransfer {
        let transfer = AppAPITransfer(attachment: true)
        lock.withLock { self.headers.append(headers); transfers.append(transfer) }
        let parts = headers["Range"]!.dropFirst(6).split(separator: "-").map { Int($0)! }
        let length = parts[1] - parts[0] + 1
        transfer.emit(.response(206, ["etag": changed ? "\"sha256-" + String(repeating: "b", count: 64) + "\"" : Self.tag,
            "content-length": String(length), "content-range": "bytes \(parts[0])-\(parts[1])/167772160"]))
        if !hold {
            Task.detached {
                for offset in stride(from: 0, to: length, by: 65536) {
                    let ready = await withCheckedContinuation { continuation in
                        transfer.whenReadReady { continuation.resume(returning: $0) }
                    }
                    guard ready, !transfer.isCancelled else { return }
                    transfer.emit(.bytes(Data(repeating: 42, count: min(65536, length - offset))))
                }
                transfer.finish()
            }
        }
        return transfer
    }
}

final class AttachmentMediaBridgeTests: XCTestCase {
    private func request(_ mime: String = "audio/wav") throws -> AttachmentMediaRequest {
        let raw = try JSONSerialization.data(withJSONObject: ["version": 1, "targetGeneration": "g",
            "path": "/api/v1/orgs/test/threads/THR-1/attachments/media", "mime": mime,
            "sizeBytes": 167772160, "etag": MediaSource.tag])
        return try AttachmentMediaRequest(String(decoding: raw, as: UTF8.self))
    }
    @MainActor
    func testRepeatedSlicesSeekAndHEADKeepExactPinnedIdentityAndBoundedBodies() async throws {
        let bridge = AttachmentMediaBridge(), source = MediaSource(), view = WKWebView()
        defer { bridge.retireAll(.appClosed) }
        let registration = try bridge.register(request(), transport: source, view: view, current: { true })
        try bridge.intent(registration.id, "play")
        for offset in [0, 16_777_216, 83_886_080, 150_994_944, 150_994_944] {
            let task = MediaTask(registration.url, range: "bytes=\(offset)-")
            bridge.start(view, task: task)
            let success = try await task.done.wait()
            XCTAssertTrue(success); XCTAssertNil(task.failure); XCTAssertEqual(task.completions, 1)
            let length = offset == 0 ? 65536 : AttachmentMediaRange.maximumBytes
            XCTAssertEqual(task.response?.statusCode, 206)
            XCTAssertEqual(task.response?.value(forHTTPHeaderField: "Content-Range"), "bytes \(offset)-\(offset + length - 1)/167772160")
            XCTAssertEqual(task.response?.value(forHTTPHeaderField: "Content-Length"), String(length))
            XCTAssertEqual(task.data, Data(repeating: 42, count: length))
        }
        let head = MediaTask(registration.url, method: "HEAD")
        bridge.start(view, task: head)
        XCTAssertEqual(head.response?.statusCode, 200); XCTAssertTrue(head.data.isEmpty)
        XCTAssertEqual(source.count, 5, "HEAD uses registered identity without a remote HEAD")
        for headers in source.lock.withLock({ source.headers }) { XCTAssertEqual(headers["If-Range"], MediaSource.tag) }
    }
    @MainActor
    func testStalledReadStopSeekAndRetirementCancelBeforeLateCompletion() async throws {
        for reason in [AttachmentFailure.documentChanged, .targetChanged, .connectionLost] {
            let bridge = AttachmentMediaBridge(), source = MediaSource(hold: true), view = WKWebView()
            let registration = try bridge.register(request(), transport: source, view: view, current: { true })
            let active = MediaTask(registration.url, range: "bytes=10000000-")
            bridge.start(view, task: active)
            let deadline = Date().addingTimeInterval(2)
            while source.count == 0 && Date() < deadline { try await Task.sleep(for: .milliseconds(10)) }
            XCTAssertEqual(source.count, 1)
            try bridge.intent(registration.id, "pause")
            try bridge.intent(registration.id, "seek")
            let next = MediaTask(registration.url, range: "bytes=150000000-")
            bridge.start(view, task: next)
            XCTAssertEqual(active.completions, 1)
            XCTAssertEqual((active.failure as? URLError)?.code, .cancelled)
            bridge.retireAll(reason)
            let nextCompleted = try await next.done.wait()
            XCTAssertFalse(nextCompleted)
            XCTAssertEqual((next.failure as? URLError)?.code, .cancelled)
            let old = MediaTask(registration.url)
            bridge.start(view, task: old)
            XCTAssertNotNil(old.failure)
            for transfer in source.lock.withLock({ source.transfers }) {
                XCTAssertTrue(transfer.isCancelled)
                transfer.emit(.bytes(Data(repeating: 42, count: 65536))); transfer.finish()
            }
            try await Task.sleep(for: .milliseconds(20))
            XCTAssertTrue(active.data.isEmpty); XCTAssertTrue(next.data.isEmpty)
            XCTAssertEqual(active.completions, 1); XCTAssertEqual(next.completions, 1)
        }
        let bridge = AttachmentMediaBridge(), source = MediaSource(hold: true), view = WKWebView()
        let registration = try bridge.register(request(), transport: source, view: view, current: { true })
        let task = MediaTask(registration.url)
        bridge.start(view, task: task)
        XCTAssertTrue(bridge.stop(task))
        try await Task.sleep(for: .milliseconds(20))
        XCTAssertEqual(task.completions, 0, "WebKit stop forbids any subsequent callback")
        bridge.retireAll(.appClosed)
    }
    @MainActor
    func testForeignViewStaleDocumentChangedETagAndRegistrationCapacityRefuse() async throws {
        let bridge = AttachmentMediaBridge(), view = WKWebView(), foreign = WKWebView(), source = MediaSource(changed: true)
        defer { bridge.retireAll(.appClosed) }
        var current = true
        let registration = try bridge.register(request(), transport: source, view: view, current: { current })
        let wrongView = MediaTask(registration.url)
        bridge.start(foreign, task: wrongView)
        XCTAssertNotNil(wrongView.failure); XCTAssertEqual(source.count, 0)
        current = false
        let stale = MediaTask(registration.url)
        bridge.start(view, task: stale)
        XCTAssertNotNil(stale.failure); XCTAssertEqual(source.count, 0)
        current = true
        let changed = MediaTask(registration.url)
        bridge.start(view, task: changed)
        let success = try await changed.done.wait()
        XCTAssertFalse(success); XCTAssertTrue(changed.data.isEmpty)
        XCTAssertNil(changed.response, "Validate the entire slice before handing it to WebKit")
        for _ in 0..<4 { _ = try bridge.register(request(), transport: source, view: view, current: { true }) }
        XCTAssertThrowsError(try bridge.register(request(), transport: source, view: view, current: { true }))
        XCTAssertThrowsError(try request("application/octet-stream"))
    }
    @MainActor
    func testInitialMetadataStopsAtEightMiBAndQueueKeepsOnlyNewestPendingRead() async throws {
        let bridge = AttachmentMediaBridge(), view = WKWebView(), source = MediaSource()
        defer { bridge.retireAll(.appClosed) }
        let registration = try bridge.register(request(), transport: source, view: view, current: { true })
        for _ in 0..<16 {
            let task = MediaTask(registration.url, range: "bytes=2000000-")
            bridge.start(view, task: task)
            let success = try await task.done.wait()
            XCTAssertTrue(success)
        }
        let overflow = MediaTask(registration.url, range: "bytes=2000000-")
        bridge.start(view, task: overflow)
        let success = try await overflow.done.wait()
        XCTAssertFalse(success); XCTAssertEqual(source.count, 16)
        bridge.retireAll(.documentChanged)
        let held = MediaSource(hold: true)
        let next = try bridge.register(request(), transport: held, view: view, current: { true })
        var tasks: [MediaTask] = []
        for index in 0..<100 {
            let task = MediaTask(next.url, range: "bytes=\(2000000 + index)-")
            tasks.append(task); bridge.start(view, task: task)
        }
        XCTAssertTrue(tasks.dropLast().allSatisfy { $0.completions == 1 && $0.data.isEmpty })
        let deadline = Date().addingTimeInterval(2)
        while held.count == 0 && Date() < deadline { try await Task.sleep(for: .milliseconds(10)) }
        XCTAssertEqual(held.count, 1, "Canceled owners must drain before the one latest request starts")
        XCTAssertTrue(bridge.stop(tasks.last!))
        bridge.retireAll(.documentChanged)
    }
    func testRangeBoundaryTableRejectsMultipartOverflowAndUnsatisfiableRanges() throws {
        for (raw, offset, length) in [("bytes=0-", 0, 65536), ("bytes=9000000-", 9000000, 512 * 1024),
                                      ("bytes=-12", 9999988, 12), ("bytes=9999999-9999999999", 9999999, 1)] {
            let range = try AttachmentMediaRange(raw, total: 10000000)
            XCTAssertEqual(range.offset, offset); XCTAssertEqual(range.length, length)
        }
        for raw in ["bytes=0-1,2-3", "bytes=99999999999-", "bytes=10000000-", "bytes=2-1", "bytes=-0", "bytes=+1-2"] {
            XCTAssertThrowsError(try AttachmentMediaRange(raw, total: 10000000))
        }
    }
}
