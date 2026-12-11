import Foundation
@preconcurrency import Network

/// One bounded attempt, literal IPv4 loopback, with no logging or reusable port.
@MainActor
final class NativeSignInCallback: CustomStringConvertible, CustomDebugStringConvertible, CustomReflectable {
    nonisolated var description: String { "NativeSignInCallback(<redacted>)" }
    nonisolated var debugDescription: String { description }
    nonisolated var customMirror: Mirror { Mirror(self, children: ["contents": "<redacted>"]) }
    private let listener: NWListener
    private let state: String
    private let generation: UUID
    private let currentGeneration: @MainActor () -> UUID
    private var port: UInt16 = 0
    private var live = true
    private var armed = false
    private var accepted: String?
    private var ready: CheckedContinuation<String, Error>?
    private var callback: CheckedContinuation<String, Error>?
    private var connections: [UUID: NWConnection] = [:]
    private var expiryTask: Task<Void, Never>?

    init(state: String, generation: UUID, currentGeneration: @escaping @MainActor () -> UUID) throws {
        self.state = state
        self.generation = generation
        self.currentGeneration = currentGeneration
        let parameters = NWParameters.tcp
        parameters.requiredLocalEndpoint = .hostPort(host: "127.0.0.1", port: .any)
        parameters.allowLocalEndpointReuse = false
        self.listener = try NWListener(using: parameters, on: .any)
    }

    func bind() async throws -> String {
        try await withCheckedThrowingContinuation { continuation in
            ready = continuation
            listener.stateUpdateHandler = { [weak self] state in
                Task { @MainActor in
                    guard let self, self.live else { return }
                    switch state {
                    case .ready:
                        guard let port = self.listener.port?.rawValue, port > 0 else {
                            self.cancel(.authorizationUnavailable); return
                        }
                        self.port = port
                        self.expiryTask?.cancel()
                        self.ready?.resume(returning: "http://127.0.0.1:\(port)\(NativeSignInProtocol.callbackPath)")
                        self.ready = nil
                    case .failed: self.cancel(.authorizationUnavailable)
                    case .cancelled: self.cancel(.cancelled)
                    default: break
                    }
                }
            }
            listener.newConnectionHandler = { [weak self] connection in
                Task { @MainActor in self?.receive(connection) }
            }
            listener.start(queue: .main)
            // Binding itself is bounded, independently of start's server deadline.
            expiryTask = Task { [weak self] in
                do { try await Task.sleep(for: .seconds(10)) } catch { return }
                self?.cancel(.authorizationUnavailable)
            }
        }
    }

    func arm(until deadline: Date) {
        guard live else { return }
        armed = true
        expiryTask?.cancel()
        let seconds = max(0, min(deadline.timeIntervalSinceNow, 15 * 60))
        expiryTask = Task { [weak self] in
            do { try await Task.sleep(for: .seconds(seconds)) } catch { return }
            self?.cancel(.signInAgain)
        }
    }

    func wait() async throws -> String {
        guard live else { throw NativeSignInFailure.cancelled }
        if let accepted { return accepted }
        return try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { callback = $0 }
        } onCancel: {
            Task { @MainActor [weak self] in self?.cancel(.cancelled) }
        }
    }

    func cancel(_ failure: NativeSignInFailure = .cancelled) {
        guard live else { return }
        live = false
        armed = false
        expiryTask?.cancel()
        listener.cancel()
        for connection in connections.values { connection.cancel() }
        connections.removeAll()
        ready?.resume(throwing: failure); ready = nil
        callback?.resume(throwing: failure); callback = nil
        accepted = nil
    }

    private func receive(_ connection: NWConnection) {
        guard live, connections.count < 8 else { connection.cancel(); return }
        let id = UUID()
        connections[id] = connection
        connection.start(queue: .main)
        read(connection, id: id, prefix: Data())
        Task { [weak self] in
            do { try await Task.sleep(for: .seconds(5)) } catch { return }
            self?.finish(id)
        }
    }

    private func finish(_ id: UUID) {
        connections.removeValue(forKey: id)?.cancel()
    }

    private func read(_ connection: NWConnection, id: UUID, prefix: Data) {
        connection.receive(minimumIncompleteLength: 1, maximumLength: 4097 - prefix.count) { [weak self] bytes, _, complete, error in
            Task { @MainActor in
                guard let self, self.live, self.connections[id] != nil else { connection.cancel(); return }
                var request = prefix
                if let bytes { request.append(bytes) }
                guard request.count <= 4096 else { self.respond(connection, id: id, accepted: false); return }
                if request.range(of: Data("\r\n\r\n".utf8)) != nil {
                    let code = NativeSignInProtocol.callbackCode(request, port: self.port, expectedState: self.state,
                        active: self.armed && self.accepted == nil, generation: self.currentGeneration(),
                        expectedGeneration: self.generation)
                    if let code {
                        self.accepted = code
                        self.callback?.resume(returning: code); self.callback = nil
                    }
                    self.respond(connection, id: id, accepted: code != nil)
                } else if complete || error != nil { self.finish(id) }
                else { self.read(connection, id: id, prefix: request) }
            }
        }
    }

    private func respond(_ connection: NWConnection, id: UUID, accepted: Bool) {
        // Static, empty HTML: no code/state/credentials or user-controlled content.
        let page = "<!doctype html><html><body></body></html>"
        let status = accepted ? "200 OK" : "400 Bad Request"
        let response = "HTTP/1.1 \(status)\r\nContent-Type: text/html; charset=utf-8\r\nCache-Control: no-store\r\nPragma: no-cache\r\nReferrer-Policy: no-referrer\r\nContent-Security-Policy: default-src 'none'; frame-ancestors 'none'\r\nConnection: close\r\nContent-Length: \(page.utf8.count)\r\n\r\n\(page)"
        connection.send(content: Data(response.utf8), completion: .contentProcessed { [weak self] _ in
            Task { @MainActor in self?.finish(id) }
        })
    }
}
