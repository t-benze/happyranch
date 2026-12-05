import XCTest
import CryptoKit
import HappyRanchSupervisor
@testable import HappyRanchApp

@MainActor
private final class AttachmentFakePanel: AttachmentSaveUI {
    var destination: URL?
    var chooseCount = 0
    var consent = true
    var hold = false
    var chooseReply: (@Sendable (URL?) -> Void)?
    func choose(name: String, chinese: Bool, reply: @escaping @Sendable (URL?) -> Void) {
        chooseCount += 1; chooseReply = reply
        if !hold { reply(destination) }
    }
    func replace(name: String, chinese: Bool, reply: @escaping @Sendable (Bool) -> Void) { reply(consent) }
    func dismiss() { chooseReply = nil }
}

private final class AttachmentGeneratedTransport: AppAPITransport, @unchecked Sendable {
    let total: Int
    let tag: String
    let lock = NSLock()
    var requests: [[String: String]] = []
    init(total: Int) {
        self.total = total
        var hash = SHA256()
        var remaining = total
        while remaining > 0 {
            let count = min(65536, remaining); hash.update(data: Data(repeating: 0, count: count)); remaining -= count
        }
        tag = "\"sha256-" + hash.finalize().map { String(format: "%02x", $0) }.joined() + "\""
    }
    var count: Int { lock.withLock { requests.count } }
    func appRequest(method: String, target: String, headers: [String: String], body: Data) -> AppAPITransfer {
        let transfer = AppAPITransfer()
        lock.withLock { requests.append(headers) }
        let start = headers["Range"].flatMap { Int($0.dropFirst(6).split(separator: "-")[0]) } ?? 0
        let length = min(AttachmentPolicy.sliceBytes, total - start)
        transfer.emit(.response(total == 0 ? 200 : 206, total == 0 ? ["etag": tag, "content-length": "0"] :
            ["etag": tag, "content-length": String(length), "content-range": "bytes \(start)-\(start + length - 1)/\(total)"]))
        Task.detached {
            for offset in stride(from: 0, to: length, by: 65536) {
                if transfer.isCancelled { return }
                transfer.emit(.bytes(Data(repeating: 0, count: min(65536, length - offset))))
                try? await Task.sleep(for: .milliseconds(1))
            }
            transfer.finish()
        }
        return transfer
    }
}

final class AttachmentSaveBridgeTests: XCTestCase {
    private func request(size: Int) throws -> AttachmentSaveRequest {
        try AttachmentSaveRequest("{\"version\":1,\"requestId\":\"\(UUID().uuidString.lowercased())\",\"targetGeneration\":\"g\",\"path\":\"/api/v1/orgs/test/threads/THR-1/attachments/file\",\"name\":\"附件.wav\",\"sizeBytes\":\(size)}")
    }
    func testClosedDTORejectsDuplicateKeysWrongTypesAndExtraFields() throws {
        let valid = "{\"version\":1,\"requestId\":\"aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa\",\"targetGeneration\":\"g\",\"path\":\"/api/v1/orgs/test/threads/THR-1/attachments/file\",\"name\":\"a\",\"sizeBytes\":0}"
        XCTAssertNoThrow(try AttachmentSaveRequest(valid))
        for raw in [valid.replacingOccurrences(of: "\"version\":1", with: "\"version\":1,\"version\":1"),
                    valid.replacingOccurrences(of: "\"sizeBytes\":0", with: "\"sizeBytes\":true"),
                    valid.replacingOccurrences(of: "\"sizeBytes\":0", with: "\"sizeBytes\":0,\"extra\":1"),
                    valid.replacingOccurrences(of: "attachments/file", with: "attachments/file?agent=founder")] {
            XCTAssertThrowsError(try AttachmentSaveRequest(raw))
        }
    }
    @MainActor
    func testTwoSavesAndGeneratedSaveOver128MiBUseSequentialSlices() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: root) }
        let bridge = AttachmentSaveBridge(), panel = AttachmentFakePanel()
        bridge.makeUI = { _ in panel }
        for (index, size) in [0, 0, 130 * 1024 * 1024].enumerated() {
            panel.destination = root.appendingPathComponent("附件-\(index).bin")
            let transport = AttachmentGeneratedTransport(total: size)
            let done = AttachmentDecision<String>()
            try bridge.start(request(size: size), transport: transport, window: nil, chinese: true, current: { true }, progress: { _ in }, reply: { value, error in
                XCTAssertNil(error); done.settle(.success(value as? String ?? ""))
            })
            let result = try await done.wait()
            let object = try JSONSerialization.jsonObject(with: Data(result.utf8)) as! [String: Any]
            XCTAssertEqual(object["result"] as? String, "saved")
            XCTAssertEqual(object["bytes"] as? Int, size)
            XCTAssertEqual(try FileManager.default.attributesOfItem(atPath: panel.destination!.path)[.size] as? Int, size)
            XCTAssertEqual(transport.count, max(1, (size + AttachmentPolicy.sliceBytes - 1) / AttachmentPolicy.sliceBytes))
            let headers = transport.lock.withLock { transport.requests }
            XCTAssertNil(headers.first?["If-Range"])
            for header in headers.dropFirst() { XCTAssertEqual(header["If-Range"], transport.tag) }
        }
    }
    @MainActor
    func testSecondSaveBusyCancelThenImmediateSave() async throws {
        let bridge = AttachmentSaveBridge(), panel = AttachmentFakePanel()
        panel.hold = true; bridge.makeUI = { _ in panel }
        let transport = AttachmentGeneratedTransport(total: 0), first = try request(size: 0)
        let done = AttachmentDecision<String>()
        try bridge.start(first, transport: transport, window: nil, chinese: false, current: { true }, progress: { _ in }, reply: { value, _ in done.settle(.success(value as? String ?? "")) })
        XCTAssertThrowsError(try bridge.start(request(size: 0), transport: transport, window: nil, chinese: false, current: { true }, progress: { _ in }, reply: { _, _ in })) {
            XCTAssertEqual($0 as? AttachmentFailure, .busy)
        }
        XCTAssertEqual(transport.count, 0)
        bridge.cancel(first.id)
        let second = try request(size: 0), secondDone = AttachmentDecision<String>()
        try bridge.start(second, transport: transport, window: nil, chinese: false, current: { true }, progress: { _ in }, reply: { value, _ in secondDone.settle(.success(value as? String ?? "")) })
        bridge.cancel(second.id)
        for decision in [done, secondDone] {
            let result = try await decision.wait()
            let object = try JSONSerialization.jsonObject(with: Data(result.utf8)) as! [String: Any]
            XCTAssertEqual(object["result"] as? String, "cancelled")
        }
        XCTAssertEqual(transport.count, 0)
    }
}
