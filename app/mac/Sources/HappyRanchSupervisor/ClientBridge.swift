import Foundation
import Network
import CTsnet
import Darwin

// MARK: - RedeemPairingError

/// Errors surfaced by the client-side pairing-redeem handshake.
public enum RedeemPairingError: Error, Equatable, LocalizedError {
    /// The home connector returned 403 — the pairing code is invalid or expired.
    case refused

    /// Could not connect to the home connector (network error, unreachable).
    case connectionFailed(String)

    /// The home connector returned an unexpected response
    /// (e.g. 200 without a credential field, or malformed JSON).
    case invalidResponse

    /// Fixed native categories, distinct from pairing-code refusal.
    case managed(ManagedNetworkError)

    static func managedDialFailure(_ result: Int32) -> Self {
        switch result {
        case -13: return .connectionFailed("Request timed out")
        case -14: return .connectionFailed("Unreachable")
        default: return .managed(.result(result))
        }
    }

    public var errorDescription: String? {
        switch self {
        case .refused: return "Invalid or expired pairing code"
        case .connectionFailed(let message): return message
        case .invalidResponse: return "Invalid response from home connector"
        case .managed(let error): return error.localizedDescription
        }
    }
}

// MARK: - ClientBridge

/// The CLIENT LOOPBACK BRIDGE — runs on the **client** (away) machine.
///
/// This component:
/// 1. Stands up an HTTP listener on `http://127.0.0.1:<ephemeral>/` so the
///    unmodified SPA (WKWebView) connects via the existing
///    ``LocalLoopbackTransport`` seam — **the SPA is UNMODIFIED**.
/// 2. Answers `GET /auth/bootstrap` with a **session-scoped credential**
///    (`hr_session_<random>`) — **NEVER** the raw daemon token (which is
///    home-only and NEVER leaves the home machine).
/// 3. Forwards all other HTTP requests (framed HTTP, SSE, WebSocket upgrade)
///    to the home connector over the tailnet, **stripping** the SPA's
///    Authorization header so the session credential never crosses the tailnet.
///
/// The home connector (A2.1) injects the real daemon token on its loopback
/// hop to the daemon.  The raw daemon token NEVER leaves the home machine.
///
/// ## Hard invariants (reviewer BLOCKs on breach):
/// - Client bridge answers bootstrap with session-scoped credential,
///   **never the raw daemon token**.
/// - The SPA is **unmodified** — reuses the ``RuntimeTransport`` loopback
///   seam; zero changes to web code or `RuntimeTransport.swift`.
/// - Ride-installed only: No new dependency, no new entitlement.
/// - Zero `runtime/daemon/` change.
public final class ClientBridge: @unchecked Sendable {

    // MARK: - State

    /// Current lifecycle state of the bridge.
    public enum State: Equatable, CustomStringConvertible {
        case stopped
        case running(port: UInt16)
        case failed(String)

        public var description: String {
            switch self {
            case .stopped: return "stopped"
            case .running(let port): return "running(\(port))"
            case .failed(let msg): return "failed(\(msg))"
            }
        }
    }

    public private(set) var state: State = .stopped

    /// The port the bridge is listening on (nil until started).
    public var bridgePort: UInt16? {
        if case .running(let port) = state { return port }
        return nil
    }

    // MARK: - Configuration

    /// The home connector's tailnet address (e.g. "100.64.0.1").
    private let homeConnectorHost: String

    /// The home connector's listening port.
    private let homeConnectorPort: UInt16

    /// Optional pre-specified bridge port.  When nil, the bridge allocates
    /// an ephemeral port (port 0).
    private let requestedBridgePort: UInt16?

    /// Dispatch queue for the listener and connections.
    private let queue: DispatchQueue

    /// The underlying network listener.
    private var listener: NWListener?

    /// The per-device pairing credential to inject on forwarded requests.
    ///
    /// Set after a successful pairing handshake (A2.3).  When non-nil,
    /// the bridge adds `X-HappyRanch-Device-Credential: <credential>` to
    /// every forwarded request so the home connector can authorize the device.
    /// When nil (default), the home connector will reject all non-pairing requests.
    ///
    /// Thread-safe: this is set from outside the bridge, read on the bridge's
    /// internal dispatch queue.
    private let credentialLock = NSLock()
    private var storedDeviceCredential: String?
    private var attachmentEpoch = UUID()
    public var deviceCredential: String? {
        get { credentialLock.withLock { storedDeviceCredential } }
        set { credentialLock.withLock { storedDeviceCredential = newValue; attachmentEpoch = UUID() } }
    }

    /// Explicit selection; DIY preserves the existing system-Tailscale path.
    public enum Lane: Sendable, Equatable, Hashable { case diy, managed }
    public let lane: Lane

    // One native engine per process. The queue settles Up/Close before reuse;
    // the lock fences cancellation, owner admission and late credential results.
    private static let tsnetLock = NSLock()
    private static let engineQueue = DispatchQueue(label: "com.happyranch.managed-engine")
    nonisolated(unsafe) private static var managedOwner: UUID?
    // Helpers isolate Go-global roots by process. Reserve both profile and
    // helper identity until confirmed teardown; the legacy engine stays global.
    nonisolated(unsafe) private static var helperOwners: [String: UUID] = [:]
    nonisolated(unsafe) private static var helperSessions: [ObjectIdentifier: UUID] = [:]
    private var managedReservation: UUID?
    private var managedProfile: String?
    private var managedHelperID: ObjectIdentifier?

    // Called only under tsnetLock, including after managedAttempt is invalidated.
    private func ownsManagedReservation(_ attempt: UUID) -> Bool {
        guard managedReservation == attempt else { return false }
        if let profile = managedProfile, let helperID = managedHelperID {
            return Self.helperOwners[profile] == attempt && Self.helperSessions[helperID] == attempt
        }
        return Self.managedOwner == attempt
    }
    private func releaseManagedReservation(_ attempt: UUID) {
        guard ownsManagedReservation(attempt) else { return }
        if let profile = managedProfile, let helperID = managedHelperID {
            Self.helperOwners.removeValue(forKey: profile); Self.helperSessions.removeValue(forKey: helperID)
        } else { Self.managedOwner = nil }
        managedReservation = nil; managedProfile = nil; managedHelperID = nil
    }
    private var managedAttempt: UUID?
    private var nativeConfigured = false
    private var homeProcess: HomeBridgeProcess?
    private var managedReady = false
    private var managedPaired = false
    private var managedFailure: ManagedNetworkError?
    private let managedDials = DispatchGroup()
    private var managedPairing: RedeemCompleter?
    private var managedHandles: Set<Int32> = []
    private var clients: [ObjectIdentifier: NWConnection] = [:] // listener queue only

    /// Takes custody immediately, even on validation/busy/cancellation failure.
    /// PR2 must delete the Keychain item BEFORE invoking this API. No String key.
    public func joinManagedNetwork(
        key: ManagedEnrollmentKey, controlURL: String, hostname: String, stateDirectory: String,
        homeTrust: SavedHomeTrust? = nil, helper: HomeBridgeProcess? = nil,
        addressRecovery: SavedDeviceCredential? = nil
    ) async throws {
        defer { key.discard() }
        guard lane == .managed else { throw ManagedNetworkError.invalidConfiguration }
        guard (homeTrust == nil) == (helper == nil) else { throw ManagedNetworkError.invalidConfiguration }
        let attempt = UUID()
        try Self.tsnetLock.withLock {
            guard managedReservation == nil else { throw ManagedNetworkError.busy }
            if let helper {
                let profile = URL(fileURLWithPath: stateDirectory).standardizedFileURL.resolvingSymlinksInPath().path
                let helperID = ObjectIdentifier(helper)
                guard Self.helperOwners[profile] == nil, Self.helperSessions[helperID] == nil else { throw ManagedNetworkError.busy }
                Self.helperOwners[profile] = attempt; Self.helperSessions[helperID] = attempt
                managedProfile = profile; managedHelperID = helperID
            } else {
                guard Self.managedOwner == nil else { throw ManagedNetworkError.busy }
                Self.managedOwner = attempt
            }
            managedReservation = attempt
            managedAttempt = attempt
            nativeConfigured = false
            managedReady = false
            managedPaired = false
            managedFailure = nil
            deviceCredential = nil
        }
        try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, Error>) in
                Self.engineQueue.async {
                    var result: Int32 = -12
                    do {
                        if let homeTrust {
                            guard let helper, homeTrust.controlURL == controlURL,
                                  homeTrust.homeEndpoint == "\(self.homeConnectorHost):\(self.homeConnectorPort)" else {
                                throw ManagedNetworkError.invalidConfiguration
                            }
                            try Self.tsnetLock.withLock {
                                guard self.managedAttempt == attempt else { throw ManagedNetworkError.canceled }
                                self.homeProcess = helper
                            }
                            var material = try key.consume { auth in Data(bytes: auth, count: strlen(auth)) }
                            defer { material.resetBytes(in: 0..<material.count) }
                            try helper.start(trust: homeTrust, hostname: hostname, stateDirectory: stateDirectory,
                                joinKey: material, addressRecovery: addressRecovery)
                            result = 0
                        } else {
                            guard helper == nil, addressRecovery == nil else { throw ManagedNetworkError.invalidConfiguration }
                            // Init configures only. Holding this lock closes cancel-before-init.
                            result = try Self.tsnetLock.withLock {
                                guard self.managedAttempt == attempt else { return -12 }
                                guard Self.validManagedConfiguration(controlURL, hostname, stateDirectory) else { return -10 }
                                let configured = try key.consume { auth in
                                    controlURL.withCString { control in
                                        hostname.withCString { name in
                                            stateDirectory.withCString { directory in
                                                tsnet_init_managed(auth, control, name, directory)
                                            }
                                        }
                                    }
                                }
                                self.nativeConfigured = configured == 0
                                return configured
                            }
                        }
                    } catch { result = (error as? ManagedNetworkError)?.rawValue ?? -10 }
                    // Wipe also when validation failed before consume, before any Up.
                    key.discard()
                    if result == 0 && homeTrust == nil { result = tsnet_up_managed(120_000) }
                    let accepted = Self.tsnetLock.withLock {
                        if result == 0 && self.managedAttempt == attempt {
                            self.managedReady = true
                            return true
                        }
                        return false
                    }
                    if accepted {
                        continuation.resume()
                    } else {
                        if Self.tsnetLock.withLock({ self.nativeConfigured }) { tsnet_close() }
                        if let helper = Self.tsnetLock.withLock({ self.homeProcess }) {
                            do { try helper.stop() } catch {
                                continuation.resume(throwing: ManagedNetworkError.stateFailure); return
                            }
                            Self.tsnetLock.withLock { self.homeProcess = nil }
                        }
                        self.queue.sync {} // settle queued local teardown before reuse
                        Self.tsnetLock.withLock {
                            self.nativeConfigured = false
                            self.releaseManagedReservation(attempt)
                            if self.managedAttempt == attempt { self.managedAttempt = nil }
                        }
                        continuation.resume(throwing: result == 0 ? ManagedNetworkError.canceled : ManagedNetworkError.result(result))
                    }
                }
            }
        } onCancel: {
            self.cancelManagedNetwork()
        }
    }

    /// Explicit saved-membership check. Never supplies/replays an enrollment key.
    public func resumeManagedNetwork(controlURL: String, hostname: String, stateDirectory: String,
        homeTrust: SavedHomeTrust? = nil, helper: HomeBridgeProcess? = nil,
        addressRecovery: SavedDeviceCredential? = nil) async throws {
        guard let allocation = calloc(1, 1) else { throw ManagedNetworkError.unavailable }
        let empty = ManagedEnrollmentKey(taking: allocation, byteCount: 1)
        try await joinManagedNetwork(key: empty, controlURL: controlURL, hostname: hostname, stateDirectory: stateDirectory, homeTrust: homeTrust, helper: helper, addressRecovery: addressRecovery)
    }

    /// Closes traffic/pin and discards pairing authority, retaining saved membership.
    /// A new target uses a new bridge, empty-key reopen, and explicit fresh pairing.
    public func cancelManagedNetwork() {
        cancelManagedNetwork(preserving: nil, failure: nil)
    }

    private func cancelManagedNetwork(preserving errorConnection: NWConnection?, failure: ManagedNetworkError?, expectedAttempt: UUID? = nil) {
        guard lane == .managed else { return }
        let cancellation: (Bool, UUID?) = Self.tsnetLock.withLock {
            // A late refusal from an old relay must not cancel a reopened engine.
            if let expectedAttempt, managedAttempt != expectedAttempt { return (false, nil) }
            let previous = managedAttempt
            managedAttempt = nil
            managedReady = false
            managedPaired = false
            managedFailure = failure
            deviceCredential = nil
            managedHandles.removeAll()
            // Owner stays reserved until the serial worker has settled Close.
            if let previous, ownsManagedReservation(previous) {
                homeProcess?.cancel()
                if nativeConfigured { tsnet_cancel() }
            }
            return (true, previous)
        }
        guard cancellation.0 else { return }
        let previous = cancellation.1
        queue.async {
            // Keep only the local fixed-error response alive until it flushes.
            // No managed remote handle survives tsnet_cancel/Close.
            for client in self.clients.values where client !== errorConnection { client.cancel() }
            self.clients = self.clients.filter { $0.value === errorConnection }
            self.listener?.cancel()
            self.listener = nil
            self.state = failure.map { .failed($0.localizedDescription) } ?? .stopped
        }
        let pairing = Self.tsnetLock.withLock { managedPairing }
        pairing?.finish(with: .failure(RedeemPairingError.managed(.canceled)))
        guard let previous else { return }
        Self.engineQueue.async {
            guard Self.tsnetLock.withLock({ self.ownsManagedReservation(previous) }) else { return }
            if Self.tsnetLock.withLock({ self.nativeConfigured }) { tsnet_close() }
            if let helper = Self.tsnetLock.withLock({ self.homeProcess }) {
                do { try helper.stop() } catch { return } // preserve owner on uncertain exit
                Self.tsnetLock.withLock { self.homeProcess = nil }
            }
            self.managedDials.wait()
            self.queue.sync {} // local listener/client teardown also belongs to this attempt
            Self.tsnetLock.withLock {
                self.nativeConfigured = false
                self.releaseManagedReservation(previous)
            }
        }
    }

    private static func validManagedConfiguration(_ control: String, _ hostname: String, _ directory: String) -> Bool {
        guard [control, hostname, directory].allSatisfy({ !$0.isEmpty && !$0.unicodeScalars.contains(where: { $0.value < 32 || $0.value == 127 }) }),
              let url = URLComponents(string: control), url.scheme == "https", url.host?.isEmpty == false,
              url.user == nil, url.password == nil, url.query == nil, url.fragment == nil,
              url.port == nil || (1...65535).contains(url.port!), directory.hasPrefix("/") else { return false }
        return true
    }

    private func managedDial(timeoutMs: Int32, expectedAttempt: UUID) -> Int32 {
        let attempt: UUID? = Self.tsnetLock.withLock {
            guard managedReady, let attempt = managedAttempt, attempt == expectedAttempt, ownsManagedReservation(attempt) else { return nil }
            managedDials.enter()
            return attempt
        }
        guard let attempt else { return -15 }
        defer { managedDials.leave() }
        let helper = Self.tsnetLock.withLock { homeProcess }
        let handle = helper?.dial(timeoutMs: timeoutMs) ?? homeConnectorHost.withCString { tsnet_conn_dial_managed($0, Int32(homeConnectorPort), timeoutMs) }
        if handle >= 0 {
            let accepted = Self.tsnetLock.withLock {
                guard managedReady && managedAttempt == attempt && ownsManagedReservation(attempt) else { return false }
                managedHandles.insert(handle)
                return true
            }
            if !accepted { closeManagedHandle(handle); return -12 }
        }
        return handle
    }

    /// Health I/O has its own worker; it never occupies engineQueue or holds
    /// tsnetLock over the C call. The existing teardown group prevents a new
    /// owner from configuring the global engine until this request has settled.
    public func healthRecord(timeoutMs: Int32 = 10_000) async -> TsnetHealthRecord? {
        guard lane == .managed else { return nil }
        return await withCheckedContinuation { continuation in
            DispatchQueue.global(qos: .utility).async {
                let attempt: UUID? = Self.tsnetLock.withLock {
                    guard self.nativeConfigured, self.managedReady,
                          let attempt = self.managedAttempt,
                          self.ownsManagedReservation(attempt) else { return nil }
                    self.managedDials.enter()
                    return attempt
                }
                guard let attempt else { continuation.resume(returning: nil); return }
                defer { self.managedDials.leave() }
                guard let pointer = tsnet_health_json(min(max(timeoutMs, 1), 10_000)) else {
                    continuation.resume(returning: nil)
                    return
                }
                defer { tsnet_free_string(pointer) }
                let record = TsnetHealthRecord.decode(String(cString: pointer))
                let accepted = Self.tsnetLock.withLock {
                    self.managedReady && self.managedAttempt == attempt && self.ownsManagedReservation(attempt)
                }
                if accepted, let record { DiagnosticsCollector.shared?.recordTsnetHealth(record) }
                continuation.resume(returning: accepted ? record : nil)
            }
        }
    }

    private func closeManagedHandle(_ handle: Int32) {
        Self.tsnetLock.withLock { _ = managedHandles.remove(handle) }
        if let helper = Self.tsnetLock.withLock({ homeProcess }) { helper.close(handle) }
        else { tsnet_conn_close(handle) }
    }

    private func readManaged(_ handle: Int32, _ buffer: UnsafeMutablePointer<CChar>, _ count: Int32) -> Int32 {
        if let helper = Self.tsnetLock.withLock({ homeProcess }) { return helper.read(handle, buffer, count) }
        return tsnet_conn_read(handle, buffer, count)
    }

    private func writeAll(_ data: Data, handle: Int32) -> Int32 {
        data.withUnsafeBytes { bytes in
            guard let base = bytes.baseAddress else { return 0 }
            var offset = 0
            while offset < bytes.count {
                let pointer = base.advanced(by: offset).assumingMemoryBound(to: CChar.self)
                let size = Int32(min(bytes.count - offset, 65536))
                let helper = Self.tsnetLock.withLock { homeProcess }
                let n = helper?.write(handle, pointer, size) ?? tsnet_conn_write(handle, pointer, size)
                guard n > 0 else { return n == 0 ? -14 : n }
                offset += Int(n)
            }
            return 0
        }
    }

    /// The session-scoped credential prefix.
    private static let sessionCredentialPrefix = "hr_session_"

    /// TCP parameters that bypass the system proxy.
    ///
    /// NWConnection honours system-level SOCKS/HTTP proxies by default.
    /// The home connector lives on the tailnet (100.x.x.x) and must be
    /// reached directly — routing through a local proxy causes hangs or
    /// timeouts when the proxy doesn't relay the response correctly.
    private static var directTCP: NWParameters {
        let tcp = NWProtocolTCP.Options()
        let params = NWParameters(tls: nil, tcp: tcp)
        params.preferNoProxies = true
        return params
    }

    // MARK: - Init

    /// - Parameters:
    ///   - homeConnectorHost: Home connector tailnet IP (e.g. from TailscaleStatusProvider).
    ///   - homeConnectorPort: Home connector listening port.
    ///   - bridgePort: Local loopback port for the bridge listener.  If nil,
    ///     the bridge allocates an ephemeral port (pass 0 to NWListener).
    ///   - queue: Dispatch queue (default: new serial queue).
    public init(
        homeConnectorHost: String,
        homeConnectorPort: UInt16,
        bridgePort: UInt16? = nil,
        lane: Lane = .diy,
        queue: DispatchQueue = DispatchQueue(label: "com.happyranch.client-bridge")
    ) {
        self.lane = lane
        self.homeConnectorHost = homeConnectorHost
        self.homeConnectorPort = homeConnectorPort
        self.requestedBridgePort = bridgePort
        self.queue = queue
        self.deviceCredential = nil
    }

    // MARK: - Lifecycle

    /// Start the bridge listener on `127.0.0.1:<bridgePort>`.
    ///
    /// - Throws: ``ClientBridgeError`` if the listener cannot be created
    ///   or if the bridge is already running.
    public func start() throws {
        guard case .stopped = state else {
            throw ClientBridgeError.alreadyRunning
        }

        let actualPort = requestedBridgePort ?? 0

        let parameters = NWParameters.tcp
        parameters.requiredLocalEndpoint = NWEndpoint.hostPort(
            host: NWEndpoint.Host("127.0.0.1"),
            port: NWEndpoint.Port(integerLiteral: actualPort)
        )

        let listener: NWListener
        do {
            listener = try NWListener(using: parameters)
        } catch {
            state = .failed(error.localizedDescription)
            throw ClientBridgeError.listenerCreationFailed(underlying: error.localizedDescription)
        }

        listener.stateUpdateHandler = { [weak self, weak listener] newState in
            guard let self, let listener else { return }
            self.queue.async {
                guard self.listener === listener else { return }
                self.handleListenerState(newState)
            }
        }

        listener.newConnectionHandler = { [weak self, weak listener] connection in
            guard let self, let listener else { connection.cancel(); return }
            self.queue.async {
                guard self.listener === listener else { connection.cancel(); return }
                self.handleNewConnection(connection)
            }
        }

        listener.start(queue: queue)
        self.listener = listener
    }

    /// Stop listening and drop all active connections.
    public func stop() {
        credentialLock.withLock { attachmentEpoch = UUID() }
        cancelManagedNetwork()
        queue.sync {
            clients.values.forEach { $0.cancel() }
            clients.removeAll()
            listener?.cancel()
            listener = nil
            state = .stopped
        }
    }

    /// UI cancellation waits for the existing serialized native teardown before
    /// allowing a new custody attempt. This adds no second lifecycle owner.
    public func stopManagedNetwork() async {
        stop()
        await withCheckedContinuation { (continuation: CheckedContinuation<Void, Never>) in
            Self.engineQueue.async { continuation.resume() }
        }
    }

    /// Read only after stopManagedNetwork's serialized teardown barrier.
    public var managedStopConfirmed: Bool {
        Self.tsnetLock.withLock { homeProcess == nil && !nativeConfigured && managedReservation == nil }
    }

    /// Install delivered/saved home authority; the connector still checks the
    /// actual WhoIs node, current grant and release verifier on every request.
    var homeStableNodeID: String? { Self.tsnetLock.withLock { homeProcess?.stableNodeID } }

    public func useHomeCredential(_ credential: SavedDeviceCredential) throws {
        try Self.tsnetLock.withLock {
            guard managedReady, managedAttempt != nil,
                  homeProcess?.stableNodeID == credential.binding.stableNodeID else { throw HomeConnectionFailure.identityUnavailable }
            deviceCredential = credential.withBearer { String(decoding: $0, as: UTF8.self) }
            managedPaired = true
        }
    }

    /// Fixed home ceremony requests, never DIY or the OS network. Body/header
    /// bytes and native exception text are never logged. One ten-second bound
    /// covers dial, partial writes and fragmented reads; cancel closes the FD.
    func homeRequest(_ path: HomeRequestPath, body: Data = Data()) async throws -> HomeHTTPResponse {
        let attempt = try Self.tsnetLock.withLock { () throws -> UUID in
            guard managedReady, homeProcess != nil, let attempt = managedAttempt else { throw HomeConnectionFailure.identityUnavailable }
            return attempt
        }
        guard body.count <= 8192 else { throw HomeConnectionFailure.authorizationIncomplete }
        let completer = RedeemCompleter()
        let response: String = try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { continuation in
                completer.configure(continuation: continuation)
                DispatchQueue.global().asyncAfter(deadline: .now() + 10) {
                    completer.finish(with: .failure(HomeConnectionFailure.homeUnavailable))
                }
                DispatchQueue.global().async {
                    guard !completer.isCompleted else { return }
                    let handle = self.managedDial(timeoutMs: 10_000, expectedAttempt: attempt)
                    guard handle >= 0 else {
                        completer.finish(with: .failure(HomeConnectionFailure.homeUnavailable)); return
                    }
                    defer { self.closeManagedHandle(handle) }
                    guard completer.installManagedHandle(handle, close: { self.closeManagedHandle($0) }) else { return }
                    let method = path == .invite || path == .complete ? "POST" : "GET"
                    var header = "\(method) \(path.rawValue) HTTP/1.1\r\nHost: \(self.homeConnectorHost):443\r\nContent-Type: text/plain; charset=utf-8\r\nContent-Length: \(body.count)\r\nConnection: close\r\n"
                    if path == .health || path == .runtime {
                        guard let credential = self.deviceCredential else {
                            completer.finish(with: .failure(HomeConnectionFailure.authorizationIncomplete)); return
                        }
                        header += "X-HappyRanch-Device-Credential: \(credential)\r\n"
                    }
                    var request = Data((header + "\r\n").utf8)
                    request.append(body)
                    defer { request.resetBytes(in: 0..<request.count) }
                    guard self.writeAll(request, handle: handle) == 0 else {
                        completer.finish(with: .failure(HomeConnectionFailure.homeUnavailable)); return
                    }
                    var bytes = Data(), buffer = [CChar](repeating: 0, count: 8192)
                    defer { bytes.resetBytes(in: 0..<bytes.count); buffer.withUnsafeMutableBytes { $0.initializeMemory(as: UInt8.self, repeating: 0) } }
                    while !completer.isCompleted {
                        let count = self.readManaged(handle, &buffer, 8192)
                        guard count >= 0 else {
                            completer.finish(with: .failure(HomeConnectionFailure.homeUnavailable)); return
                        }
                        if count > 0 { bytes.append(buffer.withUnsafeBytes { Data($0.prefix(Int(count))) }) }
                        guard bytes.count <= 65536 else {
                            completer.finish(with: .failure(HomeConnectionFailure.authorizationIncomplete)); return
                        }
                        do {
                            if let text = try Self.completePairingResponse(bytes, eof: count == 0) {
                                completer.finish(with: .success(text)); return
                            }
                        } catch {
                            completer.finish(with: .failure(HomeConnectionFailure.authorizationIncomplete)); return
                        }
                    }
                }
            }
        } onCancel: { completer.finish(with: .failure(CancellationError())) }
        try Task.checkCancellation()
        guard Self.tsnetLock.withLock({ managedReady && managedAttempt == attempt }) else { throw CancellationError() }
        return try HomeHTTPResponse.parse(response)
    }

    /// Authenticated runtime health via this bridge's local loopback listener.
    /// No redirects/proxies: a remote Location must never escape the selected lane.
    public enum RuntimeHealth: Sendable, Equatable {
        case healthy, denied, unreachable
        case managed(ManagedNetworkError)
    }

    public func checkRuntimeHealth() async -> Bool {
        await runtimeHealth() == .healthy
    }

    /// Fixed categories let the managed UI distinguish denial from reachability.
    /// The Bool API remains for existing DIY callers.
    public func runtimeHealth() async -> RuntimeHealth {
        if lane == .managed, let failure = Self.tsnetLock.withLock({ managedFailure }) { return .managed(failure) }
        guard let credential = deviceCredential, !credential.isEmpty, let port = bridgePort,
              let url = URL(string: "http://127.0.0.1:\(port)/api/v1/health") else { return .unreachable }
        let attempt = Self.tsnetLock.withLock { managedAttempt }
        let configuration = URLSessionConfiguration.ephemeral
        configuration.connectionProxyDictionary = [:]
        configuration.timeoutIntervalForRequest = 5
        configuration.timeoutIntervalForResource = 5
        let session = URLSession(configuration: configuration, delegate: BridgeHealthDelegate(), delegateQueue: nil)
        defer { session.invalidateAndCancel() }
        do {
            let (_, response) = try await session.bytes(from: url)
            if lane == .managed, let failure = Self.tsnetLock.withLock({ managedFailure }) { return .managed(failure) }
            guard let response = response as? HTTPURLResponse,
                  bridgePort == port, deviceCredential == credential else { return .unreachable }
            if lane == .managed && !Self.tsnetLock.withLock({ managedReady && managedPaired && managedAttempt == attempt }) { return .unreachable }
            if response.statusCode == 401 || response.statusCode == 403 { return .denied }
            return (200...299).contains(response.statusCode) ? .healthy : .unreachable
        } catch { return .unreachable }
    }

    // MARK: - Pairing redeem (GAP #1)

    /// Redeem a one-time pairing code with the home connector.
    ///
    /// Opens a direct TCP connection to the home connector on the tailnet,
    /// sends `POST /pair` with the one-time code as the body, and parses
    /// the response.
    ///
    /// On a 200 response containing `{"credential":"hrpair_..."}`,
    /// sets ``deviceCredential`` and returns normally.  The caller should
    /// then set `webViewURL` to `http://127.0.0.1:<bridgePort>/` so the
    /// unmodified SPA loads through the bridge loopback.
    ///
    /// - Parameters:
    ///   - code: The one-time pairing code from the home-side UI.
    ///   - homeHost: The home connector's tailnet address (e.g. "100.64.0.1").
    ///   - homePort: The home connector's listening port.
    ///   - timeout: Maximum time to wait for the response (default: 30s).
    /// - Throws: ``RedeemPairingError/refused`` if the home connector returns
    ///   403 (invalid/expired code), ``RedeemPairingError/connectionFailed``
    ///   if the home connector is unreachable, or
    ///   ``RedeemPairingError/invalidResponse`` if the response is unparseable.
    public func redeemPairing(
        code: String,
        homeHost: String,
        homePort: UInt16,
        timeout: TimeInterval = 30
    ) async throws {
        if lane == .managed {
            try await redeemPairingManaged(code: code, homeHost: homeHost, homePort: homePort, timeout: timeout)
            return
        }
        DiagnosticsCollector.shared?.recordConnectPathLog(
            stage: "redeemPairing-start",
            message: "Attempting to redeem pairing with \(homeHost):\(homePort), timeout=\(timeout)s (code length=\(code.count))"
        )

        let completer = RedeemCompleter()
        let credential: String = try await withCheckedThrowingContinuation {
            (continuation: CheckedContinuation<String, Error>) in
            let redeemQueue = DispatchQueue(label: "com.happyranch.redeem-\(UUID().uuidString)")

            let endpoint = NWEndpoint.hostPort(
                host: NWEndpoint.Host(homeHost),
                port: NWEndpoint.Port(integerLiteral: homePort)
            )
            let connection = NWConnection(to: endpoint, using: Self.directTCP)

            DiagnosticsCollector.shared?.recordConnectPathLog(
                stage: "redeemPairing-connection-created",
                message: "NWConnection created to \(homeHost):\(homePort)"
            )

            completer.configure(continuation: continuation, connection: connection)

            // Timeout guard (30s to avoid CI flakiness — MEM-118)
            redeemQueue.asyncAfter(deadline: .now() + timeout) {
                DiagnosticsCollector.shared?.recordConnectPathLog(
                    stage: "redeemPairing-timeout-fired",
                    message: "Timeout boundary reached after \(timeout)s — no response received from home connector"
                )
                completer.finish(with: .failure(
                    RedeemPairingError.connectionFailed("Request timed out")
                ))
            }

            connection.stateUpdateHandler = { [completer] state in
                switch state {
                case .waiting(let error):
                    DiagnosticsCollector.shared?.recordConnectPathLog(
                        stage: "redeemPairing-connection-waiting",
                        message: "NWConnection waiting: \(error.localizedDescription)"
                    )
                case .preparing:
                    DiagnosticsCollector.shared?.recordConnectPathLog(
                        stage: "redeemPairing-connection-preparing",
                        message: "NWConnection preparing"
                    )
                case .ready:
                    DiagnosticsCollector.shared?.recordConnectPathLog(
                        stage: "redeemPairing-connection-ready",
                        message: "NWConnection ready — sending POST /pair (code NOT logged)"
                    )
                    let requestBody = code
                    let request = """
                        POST /pair HTTP/1.1\r
                        Host: \(homeHost):\(homePort)\r
                        Content-Type: text/plain\r
                        Content-Length: \(requestBody.utf8.count)\r
                        Connection: close\r
                        \r
                        \(requestBody)
                        """
                    connection.send(
                        content: request.data(using: .utf8),
                        completion: .contentProcessed { _ in
                            DiagnosticsCollector.shared?.recordConnectPathLog(
                                stage: "redeemPairing-request-sent",
                                message: "POST /pair request sent, waiting for response"
                            )
                            connection.receive(
                                minimumIncompleteLength: 1,
                                maximumLength: 65536
                            ) { data, _, _, error in
                                if let error = error {
                                    DiagnosticsCollector.shared?.recordConnectPathLog(
                                        stage: "redeemPairing-receive-error",
                                        message: "Receive error: \(error.localizedDescription)"
                                    )
                                    completer.finish(with: .failure(
                                        RedeemPairingError.connectionFailed(error.localizedDescription)
                                    ))
                                    return
                                }
                                guard let data = data,
                                      let response = String(data: data, encoding: .utf8) else {
                                    DiagnosticsCollector.shared?.recordConnectPathLog(
                                        stage: "redeemPairing-response-empty",
                                        message: "Response data is nil or not UTF-8 decodable"
                                    )
                                    completer.finish(with: .failure(RedeemPairingError.invalidResponse))
                                    return
                                }

                                // Log status line from response (NO body — avoid credential leak)
                                let statusLine = response.components(separatedBy: "\r\n").first ?? "(unknown)"
                                DiagnosticsCollector.shared?.recordConnectPathLog(
                                    stage: "redeemPairing-response-received",
                                    message: "Response received: \(statusLine) (body NOT logged — may contain credential)"
                                )

                                Self.parseRedeemResponse(response, completer: completer)
                            }
                        }
                    )
                case .failed(let error):
                    DiagnosticsCollector.shared?.recordConnectPathLog(
                        stage: "redeemPairing-connection-failed",
                        message: "NWConnection failed: \(error.localizedDescription)"
                    )
                    completer.finish(with: .failure(
                        RedeemPairingError.connectionFailed(error.localizedDescription)
                    ))
                case .cancelled:
                    DiagnosticsCollector.shared?.recordConnectPathLog(
                        stage: "redeemPairing-connection-cancelled",
                        message: "NWConnection cancelled"
                    )
                    completer.finish(with: .failure(
                        RedeemPairingError.connectionFailed("Connection cancelled")
                    ))
                default:
                    break
                }
            }
            connection.start(queue: redeemQueue)
            DiagnosticsCollector.shared?.recordConnectPathLog(
                stage: "redeemPairing-connection-started",
                message: "NWConnection.start() called on redeem queue"
            )
        }

        DiagnosticsCollector.shared?.recordConnectPathLog(
            stage: "redeemPairing-success",
            message: "Pairing redeemed successfully (credential NOT logged)"
        )
        self.deviceCredential = credential
    }

    private func redeemPairingManaged(code: String, homeHost: String, homePort: UInt16, timeout: TimeInterval) async throws {
        // Configuration is immutable. A changed audience invalidates all authority.
        guard homeHost == homeConnectorHost && homePort == homeConnectorPort else {
            cancelManagedNetwork(preserving: nil, failure: .peerChanged)
            throw RedeemPairingError.managed(.peerChanged)
        }
        let completer = RedeemCompleter()
        let attempt: UUID = try Self.tsnetLock.withLock {
            guard managedReady, let attempt = managedAttempt else { throw RedeemPairingError.managed(managedFailure ?? .unavailable) }
            guard managedPairing == nil, deviceCredential == nil else { throw RedeemPairingError.managed(.busy) }
            managedPairing = completer
            return attempt
        }
        let seconds = timeout.isFinite && timeout > 0 ? min(timeout, 30) : 30
        let deadline = DispatchTime.now() + seconds
        let credential: String = try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<String, Error>) in
                completer.configure(continuation: continuation)
                DispatchQueue.global().asyncAfter(deadline: deadline) {
                    completer.finish(with: .failure(RedeemPairingError.connectionFailed("Request timed out")))
                }
                DispatchQueue.global().async {
                    defer { Self.tsnetLock.withLock { self.managedPairing = nil } }
                    guard !completer.isCompleted else { return }
                    let remaining = max(1, Int32(min(30_000, Double(deadline.uptimeNanoseconds - min(deadline.uptimeNanoseconds, DispatchTime.now().uptimeNanoseconds)) / 1_000_000)))
                    let handle = self.managedDial(timeoutMs: remaining, expectedAttempt: attempt)
                    guard handle >= 0 else {
                        let error = ManagedNetworkError.result(handle)
                        completer.finish(with: .failure(RedeemPairingError.managedDialFailure(handle)))
                        if error == .peerChanged { self.cancelManagedNetwork(preserving: nil, failure: .peerChanged, expectedAttempt: attempt) }
                        return
                    }
                    defer { self.closeManagedHandle(handle) }
                    guard completer.installManagedHandle(handle, close: { self.closeManagedHandle($0) }) else { return }
                    let request = "POST /pair HTTP/1.1\r\nHost: \(homeHost):\(homePort)\r\nContent-Type: text/plain\r\nContent-Length: \(code.utf8.count)\r\nConnection: close\r\n\r\n\(code)"
                    let written = self.writeAll(Data(request.utf8), handle: handle)
                    guard written == 0 else {
                        completer.finish(with: .failure(RedeemPairingError.managedDialFailure(written)))
                        if written == -18 { self.cancelManagedNetwork(preserving: nil, failure: .peerChanged, expectedAttempt: attempt) }
                        return
                    }
                    var response = Data()
                    var buffer = [CChar](repeating: 0, count: 8192)
                    while !completer.isCompleted {
                        let n = self.readManaged(handle, &buffer, 8192)
                        guard n >= 0 else {
                            completer.finish(with: .failure(RedeemPairingError.connectionFailed("Unreachable")))
                            return
                        }
                        if n > 0 { response.append(buffer.withUnsafeBytes { Data($0.prefix(Int(n))) }) }
                        guard response.count <= 65536 else {
                            completer.finish(with: .failure(RedeemPairingError.invalidResponse)); return
                        }
                        do {
                            if let text = try Self.completePairingResponse(response, eof: n == 0) {
                                Self.parseRedeemResponse(text, completer: completer)
                                return
                            }
                        } catch {
                            completer.finish(with: .failure(error)); return
                        }
                    }
                }
            }
        } onCancel: {
            completer.finish(with: .failure(RedeemPairingError.managed(.canceled)))
        }
        try Self.tsnetLock.withLock {
            guard managedReady && managedAttempt == attempt else { throw RedeemPairingError.managed(.canceled) }
            deviceCredential = credential
            managedPaired = true
        }
    }

    /// Bounded fragmented HTTP response framing; absent length requires EOF.
    private static func completePairingResponse(_ data: Data, eof: Bool) throws -> String? {
        guard let boundary = data.range(of: Data("\r\n\r\n".utf8)) else {
            if eof { throw RedeemPairingError.invalidResponse }
            return nil
        }
        guard let header = String(data: data[..<boundary.lowerBound], encoding: .utf8) else { throw RedeemPairingError.invalidResponse }
        let fields = header.components(separatedBy: "\r\n").dropFirst()
        guard !fields.contains(where: { $0.lowercased().hasPrefix("transfer-encoding:") }) else { throw RedeemPairingError.invalidResponse }
        let lengths = fields.filter { $0.lowercased().hasPrefix("content-length:") }
        if !lengths.isEmpty {
            guard lengths.count == 1, let length = Int(lengths[0].dropFirst("content-length:".count).trimmingCharacters(in: .whitespaces)),
                  length >= 0, length <= 65536 - boundary.upperBound else { throw RedeemPairingError.invalidResponse }
            if data.count < boundary.upperBound + length {
                if eof { throw RedeemPairingError.invalidResponse }
                return nil
            }
            guard let text = String(data: data.prefix(boundary.upperBound + length), encoding: .utf8) else { throw RedeemPairingError.invalidResponse }
            return text
        }
        if !eof { return nil }
        guard let text = String(data: data, encoding: .utf8) else { throw RedeemPairingError.invalidResponse }
        return text
    }

    /// Parse the POST /pair response and resolve the completer.
    private static func parseRedeemResponse(
        _ response: String,
        completer: RedeemCompleter
    ) {
        let lines = response.components(separatedBy: "\r\n")
        guard let statusLine = lines.first else {
            completer.finish(with: .failure(RedeemPairingError.invalidResponse))
            return
        }
        let statusParts = statusLine.components(separatedBy: " ")
        guard statusParts.count >= 2,
              let statusCode = Int(statusParts[1]) else {
            completer.finish(with: .failure(RedeemPairingError.invalidResponse))
            return
        }

        if statusCode == 403 {
            completer.finish(with: .failure(RedeemPairingError.refused))
            return
        }

        guard statusCode == 200 else {
            completer.finish(with: .failure(
                RedeemPairingError.connectionFailed("Unexpected status \(statusCode)")
            ))
            return
        }

        // Parse body for credential
        guard let bodyRange = response.range(of: "\r\n\r\n") else {
            completer.finish(with: .failure(RedeemPairingError.invalidResponse))
            return
        }
        let bodyText = String(response[bodyRange.upperBound...])
            .trimmingCharacters(in: .whitespacesAndNewlines)

        guard let bodyData = bodyText.data(using: .utf8),
              let json = try? JSONSerialization.jsonObject(with: bodyData) as? [String: Any],
              let credential = json["credential"] as? String,
              !credential.isEmpty else {
            completer.finish(with: .failure(RedeemPairingError.invalidResponse))
            return
        }

        // Success — pass the credential back
        DiagnosticsCollector.shared?.recordConnectPathLog(
            stage: "redeemPairing-credential-extracted",
            message: "Parsed 200 response — credential extracted (value NOT logged)"
        )
        completer.finish(with: .success(credential))
    }

    // MARK: - Listener state

    private func handleListenerState(_ newState: NWListener.State) {
        switch newState {
        case .ready:
            if let port = listener?.port {
                state = .running(port: port.rawValue)
            } else if let port = requestedBridgePort, port != 0 {
                state = .running(port: port)
            } else {
                state = .failed("Listener ready but port unknown")
            }
        case .failed(let error):
            state = .failed(error.localizedDescription)
        case .cancelled:
            if case .running = state {
                state = .stopped
            }
        default:
            break
        }
    }

    // MARK: - Connection handling

    private func handleNewConnection(_ clientConnection: NWConnection) {
        clients[ObjectIdentifier(clientConnection)] = clientConnection
        clientConnection.stateUpdateHandler = { [weak self, weak clientConnection] state in
            guard let self, let clientConnection else { return }
            switch state {
            case .ready:
                self.receiveFromClient(clientConnection)
            case .failed, .cancelled:
                self.clients.removeValue(forKey: ObjectIdentifier(clientConnection))
                clientConnection.cancel()
            default:
                break
            }
        }
        clientConnection.start(queue: queue)
    }

    // MARK: - Request reading and routing

    /// Read the HTTP request from the SPA, route to bootstrap handler or forward.
    private func receiveFromClient(_ clientConnection: NWConnection) {
        clientConnection.receive(minimumIncompleteLength: 1, maximumLength: 65536) {
            [weak self] data, _, isComplete, error in

            guard let self else { return }

            if error != nil {
                clientConnection.cancel()
                return
            }

            guard let data, !data.isEmpty else {
                if isComplete { clientConnection.cancel() }
                return
            }

            guard let requestString = String(data: data, encoding: .utf8) else {
                self.sendErrorResponse(to: clientConnection, status: 400, message: "Bad Request")
                return
            }

            let lines = requestString.components(separatedBy: "\r\n")
            guard let requestLine = lines.first else {
                self.sendErrorResponse(to: clientConnection, status: 400, message: "Bad Request")
                return
            }

            let parts = requestLine.components(separatedBy: " ")
            guard parts.count >= 2 else {
                self.sendErrorResponse(to: clientConnection, status: 400, message: "Bad Request")
                return
            }

            let method = parts[0]
            let path = parts[1]

            // Normalize path: strip trailing slash AND /api/vN prefix.
            // The SPA bootstraps via /api/v1/auth/bootstrap (web/src/lib/auth.ts:10),
            // so the unprefixed-only check was a CRITICAL bypass (reviewer FINDING 1).
            var normalizedPath = path.hasSuffix("/") && path.count > 1
                ? String(path.dropLast())
                : path
            // Strip any /api/vN prefix so all path matching is prefix-agnostic.
            normalizedPath = DaemonPathNormalizer.stripApiPrefix(normalizedPath)

            // --- BOOTSTRAP INTERCEPTION ---
            // The bridge answers /auth/bootstrap (AND /api/v1/auth/bootstrap)
            // locally with a session-scoped credential — NEVER forwarding it
            // to the home connector.
            if normalizedPath == "/auth/bootstrap" && method == "GET" {
                self.handleAuthBootstrap(clientConnection: clientConnection)
                return
            }

            // --- FORWARD TO HOME CONNECTOR ---
            // Strip the SPA's Authorization header before forwarding
            let strippedRequest = self.stripAuthorizationHeader(from: requestString)
            self.forwardToHomeConnector(
                clientConnection: clientConnection,
                forwardedRequest: strippedRequest
            )
        }
    }

    // MARK: - /auth/bootstrap handler

    /// Answer `GET /auth/bootstrap` (and `GET /api/v1/auth/bootstrap`) with
    /// a session-scoped credential.
    ///
    /// The credential is a fresh random token with `hr_session_` prefix.
    /// It is NOT the raw daemon token — that token is home-only and NEVER
    /// leaves the home machine.  The SPA uses this session credential for
    /// subsequent requests, but the bridge STRIPS it before forwarding.
    ///
    /// Both prefixed and unprefixed forms are handled here; the path
    /// normalizer (DaemonPathNormalizer) strips the /api/v1 prefix before
    /// the comparison in receiveFromClient.
    private func handleAuthBootstrap(clientConnection: NWConnection) {
        let sessionToken = ClientBridge.generateSessionCredential()
        let body = """
            {"token":"\(sessionToken)","user":"founder","role":"admin"}
            """
        let response = """
            HTTP/1.1 200 OK\r
            Content-Type: application/json\r
            Content-Length: \(body.utf8.count)\r
            Connection: close\r
            \r
            \(body)
            """

        clientConnection.send(
            content: response.data(using: .utf8),
            contentContext: .finalMessage,
            isComplete: true,
            completion: .idempotent
        )
    }

    // MARK: - Header injection helpers

    /// Inject the `X-HappyRanch-Device-Credential` header into the request.
    ///
    /// Adds `X-HappyRanch-Device-Credential: <credential>\r\n` before the
    /// first `\r\n\r\n` (end of headers).
    private static func injectDeviceCredential(
        _ credential: String,
        into request: String
    ) -> String {
        let credHeader = "\r\nX-HappyRanch-Device-Credential: \(credential)"

        // Insert the credential header before the \r\n\r\n header/body
        // separator.  We insert at lowerBound (before the separator).
        // Swift treats \r\n as a single Character, so the old offsetBy:2
        // actually landed past the entire \r\n\r\n separator, placing the
        // header in the body.
        if let headerEndRange = request.range(of: "\r\n\r\n") {
            var modified = request
            modified.insert(contentsOf: credHeader, at: headerEndRange.lowerBound)
            return modified
        }

        // Fallback: append at end
        return request + "\r\n" + credHeader
    }

    // MARK: - Authorization header stripping

    /// Strip any `Authorization:` header from the request.
    ///
    /// The SPA sends its session-scoped credential via `Authorization: Bearer ...`.
    /// This credential must NEVER cross the tailnet — the home connector injects
    /// the real daemon token on its loopback hop.  Removing the header here
    /// ensures the SPA's credential never reaches the home machine.
    private func stripAuthorizationHeader(from request: String) -> String {
        let lines = request.components(separatedBy: "\r\n")
        let filteredLines = lines.filter { line in
            !line.lowercased().hasPrefix("authorization:")
        }
        // If nothing was filtered, return the original request unchanged.
        // The split/join cycle adds extra \r\n (from trailing empty strings
        // created by components(separatedBy:)), which corrupts the header/body
        // boundary and causes subsequent header injection (e.g.
        // injectDeviceCredential) to merge into the preceding header line.
        if filteredLines.count == lines.count {
            return request
        }
        return filteredLines.joined(separator: "\r\n")
    }

    // MARK: - Forward to home connector

    /// Open a connection to the home connector, forward the (stripped) request,
    /// and relay the response back to the client.
    private func forwardToHomeConnector(
        clientConnection: NWConnection,
        forwardedRequest: String
    ) {
        if lane == .managed {
            forwardToHomeConnectorViaTsnet(clientConnection: clientConnection, forwardedRequest: forwardedRequest)
            return
        }
        // Inject the device credential header if we have one
        let requestToSend: String
        if let credential = deviceCredential, !credential.isEmpty {
            requestToSend = Self.injectDeviceCredential(
                credential,
                into: forwardedRequest
            )
        } else {
            requestToSend = forwardedRequest
        }

        forwardToHomeConnectorViaNWConnection(
            clientConnection: clientConnection,
            requestToSend: requestToSend
        )
    }

    /// Forward the request to the home connector via the existing Tailscale/
    /// NWConnection path (DEFAULT).
    private func forwardToHomeConnectorViaNWConnection(
        clientConnection: NWConnection,
        requestToSend: String
    ) {
        let homeEndpoint = NWEndpoint.hostPort(
            host: NWEndpoint.Host(homeConnectorHost),
            port: NWEndpoint.Port(integerLiteral: homeConnectorPort)
        )
        let homeConnection = NWConnection(to: homeEndpoint, using: Self.directTCP)

        homeConnection.stateUpdateHandler = { [weak self, weak clientConnection] state in
            guard let self, let clientConnection else { return }
            switch state {
            case .ready:
                let requestData = requestToSend.data(using: .utf8) ?? Data()
                homeConnection.send(
                    content: requestData,
                    completion: .contentProcessed { [weak self] _ in
                        self?.relayHomeResponse(
                            home: homeConnection,
                            client: clientConnection
                        )
                    }
                )
            case .failed:
                // Home connector unreachable — send 502 to SPA
                self.sendErrorResponse(
                    to: clientConnection,
                    status: 502,
                    message: "Bad Gateway — home connector unreachable"
                )
                homeConnection.cancel()
            case .cancelled:
                clientConnection.cancel()
            default:
                break
            }
        }
        homeConnection.start(queue: queue)
    }

    /// Every managed HTTP/SSE/upgrade/probe uses the peer-only native boundary.
    private func forwardToHomeConnectorViaTsnet(clientConnection: NWConnection, forwardedRequest: String) {
        let authority: (UUID, String)? = Self.tsnetLock.withLock {
            guard managedReady, managedPaired, let attempt = managedAttempt, let credential = deviceCredential else { return nil }
            return (attempt, credential)
        }
        guard let (attempt, credential) = authority else {
            let failure = Self.tsnetLock.withLock { managedFailure }
            sendErrorResponse(to: clientConnection, status: 502, message: failure?.localizedDescription ?? "Pair with the managed home runtime first")
            return
        }
        let requestToSend = Self.injectDeviceCredential(credential, into: forwardedRequest)
        DispatchQueue.global().async {
            let handle = self.managedDial(timeoutMs: 30_000, expectedAttempt: attempt)
            guard handle >= 0 else {
                let error = ManagedNetworkError.result(handle)
                if error == .peerChanged { self.cancelManagedNetwork(preserving: clientConnection, failure: .peerChanged, expectedAttempt: attempt) }
                self.sendErrorResponse(to: clientConnection, status: 502, message: RedeemPairingError.managedDialFailure(handle).localizedDescription)
                return
            }
            let written = self.writeAll(Data(requestToSend.utf8), handle: handle)
            guard written == 0 else {
                self.closeManagedHandle(handle)
                if written == -18 { self.cancelManagedNetwork(preserving: clientConnection, failure: .peerChanged, expectedAttempt: attempt) }
                self.sendErrorResponse(to: clientConnection, status: 502, message: RedeemPairingError.managedDialFailure(written).localizedDescription)
                return
            }
            let relayQueue = DispatchQueue(label: "com.happyranch.managed-relay")
            // Duplex continuation is needed for upgrades and streaming request bodies.
            self.relayClientToTsnet(client: clientConnection, handle: handle, attempt: attempt)
            self.relayTsnetToClient(connID: handle, client: clientConnection, queue: relayQueue)
        }
    }

    private func relayClientToTsnet(client: NWConnection, handle: Int32, attempt: UUID) {
        client.receive(minimumIncompleteLength: 1, maximumLength: 65536) { [self] data, _, complete, error in
            DispatchQueue.global().async {
                guard error == nil else { self.closeManagedHandle(handle); return }
                if let data, !data.isEmpty {
                    let result = self.writeAll(data, handle: handle)
                    guard result == 0 else {
                        self.closeManagedHandle(handle)
                        if result == -18 { self.cancelManagedNetwork(preserving: nil, failure: .peerChanged, expectedAttempt: attempt) }
                        client.cancel()
                        return
                    }
                }
                if !complete { self.relayClientToTsnet(client: client, handle: handle, attempt: attempt) }
            }
        }
    }

    /// Read from tsnet connection and write to the client NWConnection.
    /// Runs on a dedicated queue because tsnet_conn_read is a blocking call.
    private func relayTsnetToClient(
        connID: Int32,
        client: NWConnection?,
        queue: DispatchQueue
    ) {
        let bufSize = 65536
        let buf = UnsafeMutablePointer<CChar>.allocate(capacity: bufSize)
        defer { buf.deallocate() }

        let n = readManaged(connID, buf, Int32(bufSize))

        if n > 0 {
            let data = Data(bytes: buf, count: Int(n))
            guard let client else { closeManagedHandle(connID); return }
            client.send(
                content: data,
                completion: .contentProcessed { [self] error in
                    guard error == nil else { closeManagedHandle(connID); client.cancel(); return }
                    queue.async {
                        self.relayTsnetToClient(
                            connID: connID,
                            client: client,
                            queue: queue
                        )
                    }
                }
            )
        } else {
            // n == 0: clean close by peer; n < 0: error
            client?.cancel()
            closeManagedHandle(connID)
        }
    }

    /// Relay home connector response chunks to the SPA until the home
    /// connector closes the connection.
    private func relayHomeResponse(
        home: NWConnection,
        client: NWConnection
    ) {
        home.receive(minimumIncompleteLength: 1, maximumLength: 65536) {
            [weak self] data, _, isComplete, error in

            guard let self else { return }

            if error != nil {
                client.cancel()
                return
            }

            if let data, !data.isEmpty {
                client.send(
                    content: data,
                    completion: .contentProcessed { _ in
                        if isComplete {
                            client.cancel()
                        } else {
                            self.relayHomeResponse(home: home, client: client)
                        }
                    }
                )
            } else if isComplete {
                client.cancel()
            } else {
                self.relayHomeResponse(home: home, client: client)
            }
        }
    }

    // MARK: - Error responses

    /// Send an HTTP error response and close the connection.
    private func sendErrorResponse(
        to connection: NWConnection,
        status: Int,
        message: String
    ) {
        let statusText: String = {
            switch status {
            case 400: return "Bad Request"
            case 403: return "Forbidden"
            case 500: return "Internal Server Error"
            case 502: return "Bad Gateway"
            default: return "Error"
            }
        }()

        let body = "{\"error\":\"\(message)\"}"
        let response = """
            HTTP/1.1 \(status) \(statusText)\r
            Content-Type: application/json\r
            Content-Length: \(body.utf8.count)\r
            Connection: close\r
            \r
            \(body)
            """

        connection.send(
            content: response.data(using: .utf8),
            contentContext: .finalMessage,
            isComplete: true,
            completion: .idempotent
        )
    }

    // MARK: - Session credential generation

    /// Generate a fresh session-scoped credential.
    ///
    /// Uses `hr_session_` prefix so it's visually and programmatically
    /// distinguishable from `hr_token_` (the real daemon token) and
    /// `hrreg_` (scoped registration tokens in the daemon).
    ///
    /// Each call produces a new random token — no caching, no reuse.
    static func generateSessionCredential() -> String {
        let randomBytes = (0..<16).map { _ in UInt8.random(in: 0...255) }
        let hex = randomBytes.map { String(format: "%02x", $0) }.joined()
        return "\(sessionCredentialPrefix)\(hex)"
    }
}

// MARK: - ClientBridgeError

public enum ClientBridgeError: Error, Equatable {
    case alreadyRunning
    case listenerCreationFailed(underlying: String)
}

// MARK: - RedeemPairingCompleter (GAP #1)

/// Thread-safe, single-fire completion wrapper for the redeem-POST-handshake.
///
/// The redeem flow opens ONE NWConnection, sends POST /pair, reads ONE
/// response, and resolves exactly once.  This class prevents double-resume
/// races (timeout vs response vs .cancelled) without mutable captures in
/// Swift 6 Sendable closures.
private final class RedeemCompleter: @unchecked Sendable {

    private let lock = NSLock()
    private var continuation: CheckedContinuation<String, Error>?
    private var connection: NWConnection?
    private var completed = false
    private var managedHandle: Int32?
    private var closeHandle: (@Sendable (Int32) -> Void)?

    var isCompleted: Bool { lock.withLock { completed } }

    func installManagedHandle(_ handle: Int32, close: @escaping @Sendable (Int32) -> Void) -> Bool {
        lock.withLock {
            guard !completed else { close(handle); return false }
            managedHandle = handle
            closeHandle = close
            return true
        }
    }

    func configure(
        continuation: CheckedContinuation<String, Error>,
        connection: NWConnection? = nil
    ) {
        lock.lock()
        guard !completed else {
            lock.unlock()
            connection?.cancel()
            continuation.resume(throwing: RedeemPairingError.managed(.canceled))
            return
        }
        self.continuation = continuation
        self.connection = connection
        lock.unlock()
    }

    func finish(with result: Result<String, Error>) {
        lock.lock()
        guard !completed else { lock.unlock(); return }
        completed = true
        let cont = continuation
        let conn = connection
        let handle = managedHandle
        let close = closeHandle
        closeHandle = nil
        managedHandle = nil
        continuation = nil
        connection = nil
        lock.unlock()

        conn?.cancel()
        if let handle { close?(handle) }

        guard let cont = cont else { return }
        switch result {
        case .success(let credential):
            cont.resume(returning: credential)
        case .failure(let error):
            cont.resume(throwing: error)
        }
    }
}


/// Health stays on the selected bridge even when a peer responds with Location.
private final class BridgeHealthDelegate: NSObject, URLSessionTaskDelegate, Sendable {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

// The GUI's app scheme calls the selected owner directly. This does not start
// a client listener, redeem or read keys. Foreground CLI uses native health.
extension ClientBridge: AppAPITransport {
    /// GUI health uses the same direct API path, never the legacy listener.
    public func appRuntimeHealth() async -> RuntimeHealth {
        if lane == .managed, let failure = Self.tsnetLock.withLock({ managedFailure }) { return .managed(failure) }
        let transfer = appRequest(method: "GET", target: "/api/v1/health", headers: [:], body: Data())
        let timeout = Task { try await Task.sleep(for: .seconds(5)); transfer.cancel() }
        defer { timeout.cancel() }
        do {
            for try await event in transfer.events {
                if case .response(let status, _) = event {
                    transfer.cancel()
                    if status == 401 || status == 403 { return .denied }
                    return (200...299).contains(status) ? .healthy : .unreachable
                }
            }
        } catch { return .unreachable }
        return .unreachable
    }
    public func attachmentTarget() -> any AppAPITransport {
        let captured = credentialLock.withLock { (attachmentEpoch, storedDeviceCredential) }
        let attempt = Self.tsnetLock.withLock { managedAttempt }
        return PinnedAttachmentTransport { [self] target, headers, empty, admission in
            request(method: "GET", target: target, headers: headers, body: Data(), attachmentEmpty: empty,
                    expectedAttachment: (captured.0, captured.1, attempt), admission: admission)
        }
    }
    public func appRequest(method: String, target: String, headers: [String: String], body: Data) -> AppAPITransfer {
        request(method: method, target: target, headers: headers, body: body, attachmentEmpty: nil)
    }
    public func attachmentRequest(target: String, headers: [String: String], empty: Bool, admission: @escaping @Sendable () -> Bool) -> AppAPITransfer {
        request(method: "GET", target: target, headers: headers, body: Data(), attachmentEmpty: empty, admission: admission)
    }
    private func request(method: String, target: String, headers: [String: String], body: Data, attachmentEmpty: Bool?, expectedAttachment: (UUID, String?, UUID?)? = nil, admission: @escaping @Sendable () -> Bool = { true }) -> AppAPITransfer {
        let transfer = AppAPITransfer(attachment: attachmentEmpty != nil, admission: admission)
        guard admission() else { transfer.cancel(); return transfer }
        guard ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"].contains(method),
              target.hasPrefix("/api/v1/"), !target.contains("\r"), !target.contains("\n"),
              body.count <= 67108864, let credential = deviceCredential,
              !credential.isEmpty, credential.utf8.allSatisfy({ (33...126).contains($0) }) else {
            transfer.finish(AppAPIError.notSent); return transfer
        }
        if let expectedAttachment {
            guard credentialLock.withLock({ attachmentEpoch == expectedAttachment.0 && credential == expectedAttachment.1 }),
                  lane != .managed || Self.tsnetLock.withLock({ managedAttempt == expectedAttachment.2 }) else {
                transfer.finish(AttachmentFailure.targetChanged); return transfer
            }
        }
        let kept = AppAPIHeaders.request(headers, method: method, target: target)
        var text = "\(method) \(target) HTTP/1.1\r\nHost: \(homeConnectorHost):\(homeConnectorPort)\r\n"
        for (key, value) in kept { text += "\(key): \(value)\r\n" }
        text += "X-HappyRanch-Device-Credential: \(credential)\r\nAccept-Encoding: identity\r\nConnection: close\r\nContent-Length: \(body.count)\r\n\r\n"
        let request = Data(text.utf8)
        let reader = AppRemoteReader(transfer, head: method == "HEAD", attachmentEmpty: attachmentEmpty)
        DispatchQueue.global().asyncAfter(deadline: .now() + 3600) { [weak transfer] in transfer?.cancel() }
        if lane == .managed {
            let attempt: UUID? = Self.tsnetLock.withLock {
                guard managedReady, managedPaired, let attempt = managedAttempt,
                      expectedAttachment == nil || expectedAttachment?.2 == attempt else { return nil }
                managedDials.enter()
                return attempt
            }
            guard let attempt else { transfer.finish(AppAPIError.notSent); return transfer }
            DispatchQueue.global(qos: .userInitiated).async { [self, request] in
                defer { managedDials.leave() }
                let handle = managedDial(timeoutMs: 30_000, expectedAttempt: attempt)
                guard handle >= 0 else {
                    if handle == -18 { cancelManagedNetwork(preserving: nil, failure: .peerChanged, expectedAttempt: attempt) }
                    transfer.finish(AppAPIError.notSent); return
                }
                // Install after dial: cancellation during dial closes immediately.
                transfer.onCancel { [self] in
                    let current = Self.tsnetLock.withLock { managedAttempt == attempt && managedHandles.contains(handle) }
                    if current { closeManagedHandle(handle) }
                }
                guard transfer.beginRequest() else { return }
                let headSent = writeAll(request, handle: handle)
                let sent = headSent == 0 ? writeAll(body, handle: handle) : headSent
                guard sent == 0 else {
                    if sent == -18 { cancelManagedNetwork(preserving: nil, failure: .peerChanged, expectedAttempt: attempt) }
                    transfer.finish(AppAPIError.unavailable); return
                }
                var buffer = [CChar](repeating: 0, count: 65536)
                while transfer.waitForReadCapacity(), !transfer.isCancelled {
                    let count = readManaged(handle, &buffer, Int32(buffer.count))
                    guard count >= 0 else { transfer.finish(AppAPIError.unavailable); return }
                    reader.receive(count == 0 ? Data() : buffer.withUnsafeBytes { Data($0.prefix(Int(count))) }, eof: count == 0)
                    if count == 0 { return }
                }
            }
        } else {
            let connection = NWConnection(host: NWEndpoint.Host(homeConnectorHost),
                port: NWEndpoint.Port(rawValue: homeConnectorPort)!, using: Self.directTCP)
            transfer.onCancel { connection.cancel() }
            connection.stateUpdateHandler = { state in
                switch state {
                case .ready:
                    guard transfer.beginRequest() else { return }
                    connection.send(content: request, completion: .contentProcessed { error in
                        if error != nil { transfer.finish(AppAPIError.unavailable) }
                        else if body.isEmpty { reader.receive(from: connection) }
                        else {
                            connection.send(content: body, completion: .contentProcessed { error in
                                if error != nil { transfer.finish(AppAPIError.unavailable) }
                                else { reader.receive(from: connection) }
                            })
                        }
                    })
                case .failed: transfer.connectionFailed()
                default: break
                }
            }
            connection.start(queue: DispatchQueue(label: "com.happyranch.app-api"))
        }
        return transfer
    }
}

private final class AppRemoteReader: @unchecked Sendable {
    private var parser: AppHTTPResponseParser
    private let transfer: AppAPITransfer
    init(_ transfer: AppAPITransfer, head: Bool, attachmentEmpty: Bool? = nil) { self.transfer = transfer; parser = AppHTTPResponseParser(head: head, attachmentEmpty: attachmentEmpty) }
    func receive(_ data: Data, eof: Bool) {
        guard !transfer.isCancelled else { return }
        do {
            for event in try parser.receive(data, eof: eof) { transfer.emit(event) }
            if parser.complete { transfer.finish() }
        } catch { transfer.finish((error as? AttachmentFailure).map { $0 as Error } ?? AppAPIError.invalidResponse) }
    }
    func receive(from connection: NWConnection) {
        transfer.whenReadReady { [self] ready in
            guard ready, !transfer.isCancelled else { return }
            connection.receive(minimumIncompleteLength: 1, maximumLength: 65536) { [self] data, _, complete, error in
            if error != nil { transfer.finish(AppAPIError.unavailable); return }
            receive(data ?? Data(), eof: complete)
            if !transfer.isCancelled { receive(from: connection) }
            }
        }
    }
}
