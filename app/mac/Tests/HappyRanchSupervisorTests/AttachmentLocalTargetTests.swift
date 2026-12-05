import XCTest
import Foundation
import Network
@testable import HappyRanchSupervisor

private final class AttachmentRotatingCredential: DaemonCredentialProvider, @unchecked Sendable {
    private let lock = NSLock()
    private var blocker: DispatchSemaphore?
    private var lookupCount = 0
    private var blockAt = 0
    let entered = AttachmentDecision<Bool>()
    let secondEntered = AttachmentDecision<Bool>()
    private var blockedCount = 0
    func block(after count: Int = 0) { lock.withLock { blocker = DispatchSemaphore(value: 0); blockAt = lookupCount + count + 1 } }
    func unblock() { lock.withLock { blocker }?.signal() }
    private var value: String? = "synthetic-first"
    func set(_ value: String?) { lock.withLock { self.value = value } }
    func credential() throws -> String {
        let wait = lock.withLock { lookupCount += 1; return lookupCount >= blockAt ? blocker : nil }
        if let wait {
            let index = lock.withLock { blockedCount += 1; return blockedCount }
            if index == 1 { entered.settle(.success(true)) }
            else { secondEntered.settle(.success(true)) }
            wait.wait()
        }
        return try lock.withLock { guard let value else { throw AttachmentFailure.authenticationRequired }; return value }
    }
}

/// Only closed counts escape this synthetic server; request headers are neither
/// retained nor logged. It serves complete health and empty attachment forms.
private final class AttachmentHealthServer: @unchecked Sendable {
    private let listener: NWListener
    private let queue = DispatchQueue(label: "com.happyranch.attachment-health-test")
    private let lock = NSLock()
    private var reads = 0
    var busy = false
    var count: Int { lock.withLock { reads } }
    private(set) var port: UInt16 = 0
    init() throws {
        let parameters = NWParameters.tcp
        parameters.requiredLocalEndpoint = .hostPort(host: "127.0.0.1", port: .any)
        listener = try NWListener(using: parameters)
        let ready = DispatchSemaphore(value: 0)
        listener.stateUpdateHandler = { state in
            switch state { case .ready, .failed, .cancelled: ready.signal(); default: break }
        }
        listener.newConnectionHandler = { connection in connection.cancel() }
        listener.start(queue: queue)
        guard ready.wait(timeout: .now() + 2) == .success, let bound = listener.port?.rawValue else {
            listener.cancel(); throw AttachmentFailure.connectionLost
        }
        port = bound
        listener.newConnectionHandler = { [weak self] connection in self?.accept(connection) }
    }
    deinit { listener.cancel() }
    private func accept(_ connection: NWConnection) {
        connection.stateUpdateHandler = { [self] state in
            if case .failed = state { connection.stateUpdateHandler = nil; connection.cancel(); return }
            if case .cancelled = state { connection.stateUpdateHandler = nil; return }
            guard case .ready = state else { return }
            connection.receive(minimumIncompleteLength: 1, maximumLength: 65536) { [self] data, _, _, error in
                guard error == nil, let data, let request = String(data: data, encoding: .utf8) else { connection.cancel(); return }
                let health = request.hasPrefix("GET /api/v1/health ")
                if !health { lock.withLock { reads += 1 } }
                let body = health ? #"{"api_contract":{"current":1,"min_client":1}}"# : busy ? #"{"error":"attachment_reads_busy"}"# : ""
                let tag = "\"sha256-e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855\""
                let status = !health && busy ? "503 Service Unavailable" : "200 OK"
                let response = "HTTP/1.1 \(status)\r\nRetry-After: 1\r\nContent-Length: \(body.utf8.count)\r\nContent-Type: application/json\r\nETag: \(tag)\r\nConnection: close\r\n\r\n" + body
                connection.send(content: Data(response.utf8), completion: .contentProcessed { _ in connection.stateUpdateHandler = nil; connection.cancel() })
            }
        }
        connection.start(queue: queue)
    }
}

final class AttachmentLocalTargetTests: XCTestCase {
    // Intentionally block without pumping a UI loop, outside an async context.
    // A broken shutdown must fail after two seconds rather than hang the test.
    private func shutdownWithoutRunLoop(_ workers: AttachmentSaveWorkers) -> DispatchTimeoutResult {
        let joined = DispatchSemaphore(value: 0)
        DispatchQueue.global().async { workers.shutdownAndWait(); joined.signal() }
        return joined.wait(timeout: .now() + 2)
    }

    func testBlockedCredentialLookupCancelReplacementAndCloseReleaseReadSlotsBeforeLookupReturns() async throws {
        for reason in [AttachmentFailure.cancelled, .targetChanged, .appClosed] {
            let server = try AttachmentHealthServer(), credential = AttachmentRotatingCredential()
            let local = LocalAppAPITransport(port: server.port, credential: credential)
            _ = try await AppAPIHealth.read(from: local)
            credential.block()
            defer { credential.unblock() }
            let state = AttachmentSaveState(), workers = AttachmentSaveWorkers()
            let reader = try AttachmentRangeReader(transport: local, path: "/api/v1/orgs/test/threads/t/attachments/a", state: state)
            let done = AttachmentDecision<AttachmentFailure>()
            try workers.start(state) {
                do { _ = try await reader.read(offset: 0, empty: true); done.settle(.failure(AttachmentFailure.saveFailed)) }
                catch { done.settle(.success((error as? AttachmentFailure) ?? .saveFailed)) }
            }
            _ = try await credential.entered.wait()
            // Lookup is still blocked. Shutdown cannot rely on MainActor or on
            // this semaphore being released; the worker must unwind first.
            if reason == .appClosed {
                let outcome = shutdownWithoutRunLoop(workers)
                XCTAssertEqual(outcome, .success)
                if outcome == .timedOut { credential.unblock() } // retain failure, let fixture unwind
            } else { state.cancel(reason) }
            let failure = try await done.wait()
            XCTAssertEqual(failure, reason)
            XCTAssertEqual(AttachmentReadSlots.shared.active, 0)
            let next = AttachmentSaveState()
            let replacement = try AttachmentRangeReader(transport: local, path: "/api/v1/orgs/test/threads/t/attachments/a", state: next)
            let replacementDone = AttachmentDecision<AttachmentFailure>()
            let task = Task {
                do { _ = try await replacement.read(offset: 0, empty: true); replacementDone.settle(.failure(AttachmentFailure.saveFailed)) }
                catch { replacementDone.settle(.success((error as? AttachmentFailure) ?? .saveFailed)) }
            }
            _ = try await credential.secondEntered.wait()
            next.cancel()
            let replacementFailure = try await replacementDone.wait()
            XCTAssertEqual(replacementFailure, .cancelled)
            _ = await task.value
            credential.unblock()
            try await Task.sleep(for: .milliseconds(50))
            XCTAssertEqual(server.count, 0) // late original lookup must not dial
            XCTAssertEqual(AttachmentReadSlots.shared.active, 0)
        }
    }

    func testRetryDeadlineIncludesBlockedCredentialBootstrapAndForbidsLateDial() async throws {
        let server = try AttachmentHealthServer(), credential = AttachmentRotatingCredential()
        server.busy = true
        let local = LocalAppAPITransport(port: server.port, credential: credential)
        _ = try await AppAPIHealth.read(from: local)
        credential.block(after: 1) // first attempt gets busy; retry lookup blocks
        defer { credential.unblock() }
        let reader = try AttachmentRangeReader(transport: local, path: "/api/v1/orgs/test/threads/t/attachments/a", state: AttachmentSaveState())
        do { _ = try await reader.read(offset: 0, empty: true); XCTFail("Deadline must end blocked bootstrap") }
        catch { XCTAssertEqual(error as? AttachmentFailure, .busy) }
        XCTAssertEqual(server.count, 1)
        XCTAssertEqual(AttachmentReadSlots.shared.active, 0)
        credential.unblock()
        try await Task.sleep(for: .milliseconds(50))
        XCTAssertEqual(server.count, 1)
    }

    func testHealthPinStartupRestartAndCredentialRotationCodes() async throws {
        let server = try AttachmentHealthServer(), credential = AttachmentRotatingCredential()
        let local = LocalAppAPITransport(port: server.port, credential: credential)
        let path = "/api/v1/orgs/test/threads/t/attachments/a"
        let cold = try AttachmentRangeReader(transport: local, path: path, state: AttachmentSaveState())
        do { _ = try await cold.read(offset: 0, empty: true); XCTFail("Save before health must fail") }
        catch { XCTAssertEqual(error as? AttachmentFailure, .ownerChanged) }
        XCTAssertEqual(server.count, 0)
        let health = try await AppAPIHealth.read(from: local)
        XCTAssertEqual(health.state, "ready")
        let admitted = try AttachmentRangeReader(transport: local, path: path, state: AttachmentSaveState())
        let empty = try await admitted.read(offset: 0, empty: true)
        XCTAssertTrue(empty.isEmpty); XCTAssertEqual(server.count, 1)
        let pinned = try AttachmentRangeReader(transport: local, path: path, state: AttachmentSaveState())
        credential.set("synthetic-second")
        do { _ = try await pinned.read(offset: 0, empty: true); XCTFail("Cannot adopt a rotated credential") }
        catch { XCTAssertEqual(error as? AttachmentFailure, .targetChanged) }
        credential.set(nil)
        do { _ = try await admitted.read(offset: 0, empty: true); XCTFail("Unavailable credential cannot send") }
        catch { XCTAssertEqual(error as? AttachmentFailure, .authenticationRequired) }
        XCTAssertEqual(server.count, 1)
        credential.set("synthetic-second")
        // A service-replacement transport needs its own earlier health, even
        // when the replacement is listening on the same local endpoint.
        let restarted = LocalAppAPITransport(port: server.port, credential: credential)
        let beforeHealth = try AttachmentRangeReader(transport: restarted, path: path, state: AttachmentSaveState())
        do { _ = try await beforeHealth.read(offset: 0, empty: true); XCTFail("Replacement must re-admit health") }
        catch { XCTAssertEqual(error as? AttachmentFailure, .ownerChanged) }
        _ = try await AppAPIHealth.read(from: restarted)
        let afterHealth = try AttachmentRangeReader(transport: restarted, path: path, state: AttachmentSaveState())
        _ = try await afterHealth.read(offset: 0, empty: true)
        XCTAssertEqual(server.count, 2)
    }
}
