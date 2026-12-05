import XCTest
import Foundation
import Network
@testable import HappyRanchSupervisor

private final class AttachmentRotatingCredential: DaemonCredentialProvider, @unchecked Sendable {
    private let lock = NSLock()
    private var value: String? = "synthetic-first"
    func set(_ value: String?) { lock.withLock { self.value = value } }
    func credential() throws -> String {
        try lock.withLock { guard let value else { throw AttachmentFailure.authenticationRequired }; return value }
    }
}

/// Only closed counts escape this synthetic server; request headers are neither
/// retained nor logged. It serves complete health and empty attachment forms.
private final class AttachmentHealthServer: @unchecked Sendable {
    private let listener: NWListener
    private let queue = DispatchQueue(label: "com.happyranch.attachment-health-test")
    private let lock = NSLock()
    private var reads = 0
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
                let body = health ? #"{"api_contract":{"current":1,"min_client":1}}"# : ""
                let tag = "\"sha256-e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855\""
                let response = "HTTP/1.1 200 OK\r\nContent-Length: \(body.utf8.count)\r\nContent-Type: application/json\r\nETag: \(tag)\r\nConnection: close\r\n\r\n" + body
                connection.send(content: Data(response.utf8), completion: .contentProcessed { _ in connection.stateUpdateHandler = nil; connection.cancel() })
            }
        }
        connection.start(queue: queue)
    }
}

final class AttachmentLocalTargetTests: XCTestCase {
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
