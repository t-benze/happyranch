import XCTest
import Foundation
@testable import HappyRanchSupervisor

final class AttachmentTransportCreditTests: XCTestCase {
    private func waitForNativeEntry(_ entered: DispatchSemaphore) -> DispatchTimeoutResult {
        entered.wait(timeout: .now() + 1)
    }

    func testSlowConsumerSavesFullSliceWithBoundedCredit() async throws {
        let transfer = AppAPITransfer(attachment: true)
        defer { transfer.cancel() }
        let url = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        XCTAssertTrue(FileManager.default.createFile(atPath: url.path, contents: nil))
        defer { try? FileManager.default.removeItem(at: url) }
        let handle = try FileHandle(forWritingTo: url), disk = AttachmentFileQueue()
        defer { try? handle.close() }
        let producer = Task.detached {
            var parser = AppHTTPResponseParser(attachmentEmpty: false)
            let header = "HTTP/1.1 206 Partial Content\r\nContent-Length: 2097152\r\nConnection: close\r\n\r\n"
            for event in try parser.receive(Data(header.utf8)) { transfer.emit(event) }
            for _ in 0..<(AttachmentPolicy.sliceBytes / 4096) {
                let ready = await withCheckedContinuation { continuation in
                    transfer.whenReadReady { continuation.resume(returning: $0) }
                }
                guard ready else { return }
                for event in try parser.receive(Data(repeating: 7, count: 4096)) { transfer.emit(event) }
            }
            _ = try parser.receive(Data(), eof: true)
            transfer.finish()
        }
        var count = 0
        for try await event in transfer.events {
            if case .bytes(let data) = event {
                // Deliberately slower than the raw producer. No dropped slice.
                try await Task.sleep(for: .milliseconds(2))
                try await disk.run { try handle.write(contentsOf: data) }
                count += data.count
            }
        }
        try await producer.value
        XCTAssertEqual(count, AttachmentPolicy.sliceBytes)
        XCTAssertEqual(try Data(contentsOf: url), Data(repeating: 7, count: AttachmentPolicy.sliceBytes))
        XCTAssertLessThanOrEqual(transfer.peakQueuedBytes, AppAPITransfer.attachmentQueuedBytes)
    }

    func testOrdinaryTrafficStillAccepts32Queued64KiBItemsAndCurrentItem() async throws {
        let transfer = AppAPITransfer()
        transfer.emit(.bytes(Data(repeating: 0, count: 65536)))
        var iterator = transfer.events.makeAsyncIterator()
        _ = try await iterator.next() // The consumer may keep this 64 KiB piece.
        for _ in 0..<32 { transfer.emit(.bytes(Data(repeating: 1, count: 65536))) }
        XCTAssertFalse(transfer.isCancelled)
        XCTAssertEqual(transfer.peakQueuedBytes, 2 * 1024 * 1024)
        transfer.finish()
        var count = 0
        while let event = try await iterator.next() { if case .bytes(let data) = event { count += data.count } }
        XCTAssertEqual(count, 2 * 1024 * 1024)
    }

    func testCancellationWakesCallbackAndBlockingCreditWaitsDirectly() {
        for smallChunks in [false, true] {
            let transfer = AppAPITransfer(attachment: true), state = AttachmentSaveState()
            state.install(transfer)
            for _ in 0..<(smallChunks ? 31 : 15) {
                transfer.emit(.bytes(Data(repeating: 0, count: smallChunks ? 1 : 65536)))
            }
            let callback = DispatchSemaphore(value: 0), managed = DispatchSemaphore(value: 0)
            transfer.whenReadReady { ready in XCTAssertFalse(ready); callback.signal() }
            DispatchQueue.global().async {
                XCTAssertFalse(transfer.waitForReadCapacity()); managed.signal()
            }
            XCTAssertEqual(callback.wait(timeout: .now() + 0.01), .timedOut)
            state.cancel(.appClosed)
            // No MainActor callback or main run loop after app-close.
            XCTAssertEqual(callback.wait(timeout: .now() + 1), .success)
            XCTAssertEqual(managed.wait(timeout: .now() + 1), .success)
        }
    }

    func testCancelAndTargetChangeSettleEachPrepublicationState() async throws {
        for reason in [AttachmentFailure.cancelled, .targetChanged, .documentChanged, .appClosed] {
            for phase in [AttachmentSavePhase.panel, .snapshot, .question, .transfer, .retryWait] {
                let state = AttachmentSaveState()
                try state.transition(phase)
                let (_, decision): (UUID, AttachmentDecision<Bool>) = state.decision()
                let transfer = AppAPITransfer(attachment: true, admission: { state.reason == nil })
                state.install(transfer); state.cancel(reason)
                do { _ = try await decision.wait(); XCTFail("Retirement must settle the native wait") }
                catch { XCTAssertEqual(error as? AttachmentFailure, reason) }
                XCTAssertFalse(transfer.beginRequest())
                XCTAssertThrowsError(try state.beginPublish())
            }
        }
    }

    func testStalledFileQueueLeavesOtherSaveAndCancellationRunnable() async throws {
        let blockedDisk = AttachmentFileQueue(), otherDisk = AttachmentFileQueue()
        let entered = DispatchSemaphore(value: 0), release = DispatchSemaphore(value: 0)
        let blocked = Task {
            try await blockedDisk.run { entered.signal(); release.wait() }
        }
        defer { release.signal() }
        XCTAssertEqual(waitForNativeEntry(entered), .success)
        let state = AttachmentSaveState()
        let (_, decision): (UUID, AttachmentDecision<Bool>) = state.decision()
        let timeout = Task.detached { try await Task.sleep(for: .milliseconds(10)); state.cancel() }
        let available = AttachmentDecision<Int>()
        let other = Task.detached { available.settle(.success(try await otherDisk.run { 42 })) }
        let safety = Task.detached {
            try? await Task.sleep(for: .seconds(1)); available.settle(.failure(.busy))
        }
        defer { safety.cancel() }
        let value = try await available.wait()
        XCTAssertEqual(value, 42)
        do { _ = try await decision.wait(); XCTFail("Cancellation must run while the disk is stalled") }
        catch { XCTAssertEqual(error as? AttachmentFailure, .cancelled) }
        try await timeout.value
        release.signal(); try await blocked.value; _ = try await other.value
    }

    func testPublishingWinnerReconcilesBeforeShutdownJoins() throws {
        for reason in [AttachmentFailure.cancelled, .targetChanged, .appClosed] {
            let workers = AttachmentSaveWorkers(), state = AttachmentSaveState()
            let entered = DispatchSemaphore(value: 0), release = DispatchSemaphore(value: 0)
            let reconciled = DispatchSemaphore(value: 0), joined = DispatchSemaphore(value: 0)
            try state.beginPublish()
            try workers.start(state) {
                let disk = AttachmentFileQueue()
                try? await disk.run { entered.signal(); release.wait(); reconciled.signal() }
            }
            XCTAssertEqual(entered.wait(timeout: .now() + 1), .success)
            state.cancel(reason)
            DispatchQueue.global().async { workers.shutdownAndWait(); joined.signal() }
            XCTAssertNil(state.reason)
            XCTAssertEqual(joined.wait(timeout: .now() + 0.01), .timedOut)
            release.signal()
            XCTAssertEqual(reconciled.wait(timeout: .now() + 1), .success)
            XCTAssertEqual(joined.wait(timeout: .now() + 1), .success)
            XCTAssertEqual(state.phase, .finished)
        }
    }

    func testUnpinnedLocalTransportFailsBeforeCredentialLookupOrDial() async {
        let transport = LocalAppAPITransport(port: 1, credential: AttachmentUnexpectedCredential())
        let transfer = transport.attachmentTarget().attachmentRequest(
            target: "/api/v1/orgs/test/threads/t/attachments/a?agent=founder", headers: [:], empty: true, admission: { true })
        do { for try await _ in transfer.events { XCTFail("Unpinned target cannot send") }; XCTFail("Missing health pin must fail") }
        catch { XCTAssertEqual(error as? AttachmentFailure, .ownerChanged) }
    }

    func testCancelDuringRealRetryWaitWakesWithoutAnInstalledWorker() async throws {
        for status in [429, 503] {
            for reason in [AttachmentFailure.cancelled, .targetChanged, .appClosed] {
                let state = AttachmentSaveState(), source = AttachmentBusyTransport(status)
                let reader = try AttachmentRangeReader(transport: source, path: "/api/v1/orgs/test/threads/t/attachments/a", state: state)
                let result = AttachmentDecision<AttachmentFailure>()
                let reading = Task.detached {
                    do { _ = try await reader.read(offset: 0); result.settle(.success(.saveFailed)) }
                    catch { result.settle(.success(error as? AttachmentFailure ?? .saveFailed)) }
                }
                let deadline = Date().addingTimeInterval(1)
                while state.phase != .retryWait, Date() < deadline { try await Task.sleep(for: .milliseconds(1)) }
                XCTAssertEqual(state.phase, .retryWait)
                state.cancel(reason)
                let safety = Task.detached {
                    try? await Task.sleep(for: .milliseconds(200))
                    if !Task.isCancelled { result.settle(.success(.connectionLost)) }
                }
                let actual = try await result.wait(); safety.cancel()
                XCTAssertEqual(actual, reason, "Cancellation must wake backoff directly, before its one-second timer")
                await reading.value
                XCTAssertEqual(source.count, 1); XCTAssertEqual(AttachmentReadSlots.shared.active, 0)
            }
        }
    }
}

private final class AttachmentUnexpectedCredential: DaemonCredentialProvider, Sendable {
    func credential() throws -> String { XCTFail("No credential may be read before health admission"); throw AttachmentFailure.authenticationRequired }
}

private final class AttachmentBusyTransport: AppAPITransport, @unchecked Sendable {
    private let lock = NSLock()
    private var requests = 0
    private let status: Int
    init(_ status: Int) { self.status = status }
    var count: Int { lock.withLock { requests } }
    func appRequest(method: String, target: String, headers: [String: String], body: Data) -> AppAPITransfer {
        lock.withLock { requests += 1 }
        let transfer = AppAPITransfer()
        let code = status == 429 ? "attachment_stream_busy" : "attachment_reads_busy"
        transfer.emit(.response(status, ["retry-after": "1"]))
        transfer.emit(.bytes(Data(("{\"error\":\"" + code + "\"}").utf8))); transfer.finish()
        return transfer
    }
}
