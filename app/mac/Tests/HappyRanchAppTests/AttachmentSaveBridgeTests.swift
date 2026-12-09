import XCTest
import CryptoKit
import WebKit
import Darwin
import HappyRanchSupervisor
@testable import HappyRanchApp

@MainActor
private final class AttachmentFakePanel: AttachmentSaveUI {
    var destination: URL?
    var chooseCount = 0
    var dismissCount = 0
    var consent = true
    var hold = false
    var holdQuestion = false
    var questionCount = 0
    var afterQuestion: (() -> Void)?
    var chooseReply: (@Sendable (URL?) -> Void)?
    func choose(name: String, chinese: Bool, reply: @escaping @Sendable (URL?) -> Void) {
        chooseCount += 1; chooseReply = reply
        if !hold { reply(destination) }
    }
    func replace(name: String, chinese: Bool, reply: @escaping @Sendable (Bool) -> Void) {
        questionCount += 1
        if !holdQuestion { let accepted = consent; afterQuestion?(); reply(accepted) }
    }
    func dismiss() { dismissCount += 1; chooseReply = nil }
}

private final class AttachmentGeneratedTransport: AppAPITransport, @unchecked Sendable {
    let total: Int
    let tag: String
    let lock = NSLock()
    let release = AttachmentDecision<Bool>()
    let hold: Bool
    var requests: [[String: String]] = []
    init(total: Int, hold: Bool = false) {
        self.total = total; self.hold = hold
        var hash = SHA256()
        var remaining = total
        while remaining > 0 {
            let count = min(65536, remaining); hash.update(data: Data(repeating: 0, count: count)); remaining -= count
        }
        tag = "\"sha256-" + hash.finalize().map { String(format: "%02x", $0) }.joined() + "\""
    }
    var count: Int { lock.withLock { requests.count } }
    func appRequest(method: String, target: String, headers: [String: String], body: Data) -> AppAPITransfer {
        let transfer = AppAPITransfer(attachment: target != "/api/v1/health")
        if target == "/api/v1/health" {
            transfer.emit(.response(200, [:]))
            transfer.emit(.bytes(Data(#"{"api_contract":{"current":1,"min_client":1}}"#.utf8)))
            transfer.finish(); return transfer
        }
        lock.withLock { requests.append(headers) }
        let start = headers["Range"].flatMap { Int($0.dropFirst(6).split(separator: "-")[0]) } ?? 0
        let length = min(AttachmentPolicy.sliceBytes, total - start)
        transfer.emit(.response(total == 0 ? 200 : 206, total == 0 ? ["etag": tag, "content-length": "0"] :
            ["etag": tag, "content-length": String(length), "content-range": "bytes \(start)-\(start + length - 1)/\(total)"]))
        Task.detached { [self] in
            if hold { _ = try? await release.wait() }
            for offset in stride(from: 0, to: length, by: 65536) {
                let ready = await withCheckedContinuation { continuation in
                    transfer.whenReadReady { continuation.resume(returning: $0) }
                }
                if !ready || transfer.isCancelled { return }
                transfer.emit(.bytes(Data(repeating: 0, count: min(65536, length - offset))))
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
            if index == 1 { try Data("consented existing file".utf8).write(to: panel.destination!) }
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
        XCTAssertEqual(panel.questionCount, 1)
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

    @MainActor
    func testRetiredCompletionCannotClearOrDismissNewSaveAndIDsBelongToDocument() async throws {
        for reason in [AttachmentFailure.targetChanged, .connectionLost, .documentChanged] {
            let bridge = AttachmentSaveBridge(), oldUI = AttachmentFakePanel(), newUI = AttachmentFakePanel()
            oldUI.hold = true; newUI.hold = true
            bridge.makeUI = { _ in oldUI }
            let source = AttachmentGeneratedTransport(total: 0), first = try request(size: 0)
            let oldDone = AttachmentDecision<String>(), newDone = AttachmentDecision<String>()
            try bridge.start(first, transport: source, window: nil, chinese: false, current: { true }, progress: { _ in },
                reply: { value, _ in oldDone.settle(.success(value as? String ?? "")) })
            bridge.retire(reason)
            let second: AttachmentSaveRequest
            if reason == .documentChanged { second = first }
            else {
                XCTAssertThrowsError(try bridge.start(first, transport: source, window: nil, chinese: false,
                    current: { true }, progress: { _ in }, reply: { _, _ in })) {
                    XCTAssertEqual($0 as? AttachmentFailure, .invalidRequest)
                }
                second = try request(size: 0)
            }
            bridge.makeUI = { _ in newUI }
            // No await before replacement admission: old completion is still
            // queued, then drains while the replacement is active.
            try bridge.start(second, transport: source, window: nil, chinese: false, current: { true }, progress: { _ in },
                reply: { value, _ in newDone.settle(.success(value as? String ?? "")) })
            let old = try await oldDone.wait()
            XCTAssertTrue(old.contains(reason.rawValue))
            XCTAssertEqual(newUI.dismissCount, 0)
            bridge.cancel(second.id)
            let result = try await newDone.wait()
            XCTAssertTrue(result.contains("cancelled"))
            XCTAssertEqual(newUI.dismissCount, 1)
            XCTAssertEqual(source.count, 0)
        }
    }

    @MainActor
    func testSuiteOwnedFullAndUnsupportedVolumesNeverSaveOrOverwrite() async throws {
        for (key, expected, total) in [("HAPPYRANCH_ATTACHMENT_FULL_VOLUME", AttachmentFailure.diskFull, 64 * 1024 * 1024),
                                      ("HAPPYRANCH_ATTACHMENT_UNSUPPORTED_VOLUME", .filesystemUnsupported, 1)] {
            guard let path = ProcessInfo.processInfo.environment[key] else {
                throw XCTSkip("Requires suite-owned hdiutil fixture: " + key)
            }
            let root = URL(fileURLWithPath: path), destination = root.appendingPathComponent("existing.txt")
            if expected == .diskFull {
                let attributes = try FileManager.default.attributesOfFileSystem(forPath: path)
                let free = try XCTUnwrap(attributes[.systemFreeSize] as? NSNumber)
                XCTAssertLessThan(free.uint64Value, UInt64(total), "Fixture must exhaust space during the transfer")
                XCTAssertGreaterThan(free.uint64Value, 4 * 1024 * 1024, "Fixture must leave room for preflight")
            }
            let original = Data("synthetic existing file".utf8)
            try original.write(to: destination, options: .withoutOverwriting)
            let before = Set(try FileManager.default.contentsOfDirectory(atPath: path))
            let identity = try AttachmentDestination(url: destination).consent
            if expected == .filesystemUnsupported {
                let selected = try AttachmentDestination(url: destination)
                XCTAssertThrowsError(try AttachmentFile(selected)) {
                    XCTAssertEqual($0 as? AttachmentFailure, .filesystemUnsupported)
                }
                XCTAssertEqual(Set(try FileManager.default.contentsOfDirectory(atPath: path)), before,
                               "Unsupported volume must be rejected before creating even a partial")
            }
            let bridge = AttachmentSaveBridge(), panel = AttachmentFakePanel(), done = AttachmentDecision<String>()
            panel.destination = destination; bridge.makeUI = { _ in panel }
            let source = AttachmentGeneratedTransport(total: total)
            try bridge.start(request(size: total), transport: source, window: nil, chinese: false, current: { true }, progress: { _ in },
                reply: { value, _ in done.settle(.success(value as? String ?? "")) })
            let result = try await done.wait()
            let object = try JSONSerialization.jsonObject(with: Data(result.utf8)) as! [String: Any]
            XCTAssertEqual(object["result"] as? String, "failed")
            let code = object["code"] as? String
            if expected == .diskFull {
                XCTAssertTrue(["diskFull", "saveUncertain", "cleanupUncertain"].contains(code ?? ""), result)
                XCTAssertGreaterThan(source.count, 0, "Must reach the write, not fail preflight")
            } else {
                XCTAssertEqual(code, expected.rawValue)
                XCTAssertEqual(source.count, 0, "Unsupported filesystem must fail before GET")
            }
            XCTAssertEqual(try Data(contentsOf: destination), original)
            XCTAssertEqual(try AttachmentDestination(url: destination).consent, identity)
            let after = Set(try FileManager.default.contentsOfDirectory(atPath: path))
            XCTAssertFalse(after.contains { $0.hasPrefix(".happyranch-save-") }, "Our own partial must be gone")
            XCTAssertTrue(before.isSubset(of: after), "Existing entries must remain untouched")
            try FileManager.default.removeItem(at: destination) // own fixture, second test library reuses volume
        }
    }

    @MainActor
    func testViewerRemovalAndProgressUnsubscribeKeepFacadeSaveRunning() async throws {
        let physical = try XCTUnwrap(realpath(FileManager.default.temporaryDirectory.path, nil))
        defer { free(physical) }
        let root = URL(fileURLWithFileSystemRepresentation: physical, isDirectory: true, relativeTo: nil)
            .appendingPathComponent(UUID().uuidString, isDirectory: true)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: root) }
        let assets = root.appendingPathComponent("web", isDirectory: true)
        try FileManager.default.createDirectory(at: assets, withIntermediateDirectories: true)
        try Data("hello".utf8).write(to: assets.appendingPathComponent("index.html"))
        try Data(#"{"version":1,"entry":"index.html","resources":[{"path":"index.html","bytes":5,"sha256":"2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"}]}"#.utf8)
            .write(to: assets.appendingPathComponent("resource-manifest.json"))
        let policy = root.appendingPathComponent("policy.json")
        try Data(#"{"version":1,"entries":[{"method":"PUT","path_template":"/api/v1/config","class":"config"}]}"#.utf8).write(to: policy)
        let transport = AttachmentGeneratedTransport(total: 65536, hold: true)
        defer { transport.release.settle(.success(true)) }
        let scheme = try AppScheme(root: assets, transport: transport, remote: false, policyURL: policy, attachmentSaveEnabled: true)
        defer { scheme.close() }
        let panel = AttachmentFakePanel(); panel.destination = root.appendingPathComponent("saved.bin")
        scheme.attachmentSaves.makeUI = { _ in panel }
        let configuration = WKWebViewConfiguration(); scheme.configure(configuration)
        let view = WKWebView(frame: .zero, configuration: configuration)
        scheme.documentDidStart(); scheme.attach(view, load: URL(string: AppSchemeRoute.origin + "/")!)
        let deadline = Date().addingTimeInterval(5)
        while Date() < deadline {
            if (try? await view.callAsyncJavaScript("return typeof window.__hrAppContext === 'string';", arguments: [:], in: nil, contentWorld: .page)) as? Bool == true { break }
            try await Task.sleep(for: .milliseconds(10))
        }
        try await scheme.admitDocument()
        let request = try self.request(size: 65536)
        let raw = "{\"version\":1,\"requestId\":\"\(request.id)\",\"targetGeneration\":\"\(scheme.generation)\",\"path\":\"\(request.path)\",\"name\":\"a.bin\",\"sizeBytes\":65536}"
        _ = try await view.callAsyncJavaScript("window.progressCount=0;window.unsub=happyranchConnection.on('attachment.saveProgress',()=>window.progressCount++);document.body.innerHTML='<div id=viewer></div>';window.saved=null;window.saveError=null;happyranchConnection.call('attachment.save',raw).then(v=>window.saved=JSON.parse(v)).catch(e=>window.saveError=String(e).slice(0,512));return true;", arguments: ["raw": raw], in: nil, contentWorld: .page)
        let started = Date().addingTimeInterval(5)
        while transport.count == 0, Date() < started { try await Task.sleep(for: .milliseconds(10)) }
        let startError = try await view.callAsyncJavaScript("return window.saveError;", arguments: [:], in: nil, contentWorld: .page)
        XCTAssertEqual(transport.count, 1, "Save rejection: \(String(describing: startError)); panel choices: \(panel.chooseCount)")
        _ = try await view.callAsyncJavaScript("window.unsub();document.getElementById('viewer').remove();await new Promise(r=>setTimeout(r,0));await happyranchConnection.call('app.status','{}');return true;", arguments: [:], in: nil, contentWorld: .page)
        transport.release.settle(.success(true))
        let ended = Date().addingTimeInterval(5)
        var result: [String: Any]?
        while result == nil, Date() < ended {
            result = try await view.callAsyncJavaScript("return window.saved;", arguments: [:], in: nil, contentWorld: .page) as? [String: Any]
            if result == nil { try await Task.sleep(for: .milliseconds(10)) }
        }
        XCTAssertEqual(result?["result"] as? String, "saved")
        XCTAssertEqual(try Data(contentsOf: panel.destination!), Data(repeating: 0, count: 65536))
        let delivered = try await view.callAsyncJavaScript("return window.progressCount;", arguments: [:], in: nil, contentWorld: .page) as? Int
        XCTAssertEqual(delivered, 0, "Unsubscribe must suppress queued native progress while Save finishes")
    }

    @MainActor
    func testTargetRetirementInPanelAndQuestionSendsNoGETAndPreservesDestination() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: root) }
        let destination = root.appendingPathComponent("existing")
        try Data("original".utf8).write(to: destination)
        for question in [false, true] {
            let bridge = AttachmentSaveBridge(), panel = AttachmentFakePanel()
            panel.destination = destination; panel.hold = !question; panel.holdQuestion = question
            bridge.makeUI = { _ in panel }
            let source = AttachmentGeneratedTransport(total: 0), done = AttachmentDecision<String>()
            try bridge.start(request(size: 0), transport: source, window: nil, chinese: false, current: { true }, progress: { _ in }, reply: { value, _ in done.settle(.success(value as? String ?? "")) })
            let deadline = Date().addingTimeInterval(2)
            while (question ? panel.questionCount == 0 : panel.chooseCount == 0), Date() < deadline {
                try await Task.sleep(for: .milliseconds(1))
            }
            XCTAssertEqual(question ? panel.questionCount : panel.chooseCount, 1)
            bridge.retire(.targetChanged)
            let result = try await done.wait()
            let object = try JSONSerialization.jsonObject(with: Data(result.utf8)) as! [String: Any]
            XCTAssertEqual(object["code"] as? String, "targetChanged")
            XCTAssertEqual(source.count, 0)
            XCTAssertEqual(try Data(contentsOf: destination), Data("original".utf8))
            XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: root.path), ["existing"])
        }
    }

    @MainActor
    func testDecliningReplacementSelectsFreshDestinationWithoutOverwritingOriginal() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: root) }
        let existing = root.appendingPathComponent("existing"), other = root.appendingPathComponent("other")
        try Data("original".utf8).write(to: existing)
        let bridge = AttachmentSaveBridge(), panel = AttachmentFakePanel(), done = AttachmentDecision<String>()
        panel.destination = existing; panel.consent = false
        panel.afterQuestion = { panel.destination = other }
        defer { panel.afterQuestion = nil }
        bridge.makeUI = { _ in panel }
        let source = AttachmentGeneratedTransport(total: 0)
        try bridge.start(request(size: 0), transport: source, window: nil, chinese: false, current: { true }, progress: { _ in }, reply: { value, _ in done.settle(.success(value as? String ?? "")) })
        let result = try await done.wait()
        let object = try JSONSerialization.jsonObject(with: Data(result.utf8)) as! [String: Any]
        XCTAssertEqual(object["result"] as? String, "saved")
        XCTAssertEqual(panel.chooseCount, 2); XCTAssertEqual(panel.questionCount, 1)
        XCTAssertEqual(source.count, 1)
        XCTAssertEqual(try Data(contentsOf: existing), Data("original".utf8))
        XCTAssertEqual(try Data(contentsOf: other), Data())
    }
}
