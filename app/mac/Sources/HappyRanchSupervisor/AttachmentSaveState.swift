import Foundation

public enum AttachmentSavePhase: String, Sendable { case panel, snapshot, question, transfer, retryWait, publishing, finished }

/// Native lifetime independent of WebKit and MainActor. Cancel first records
/// the reason, then settles every wait, then cancels I/O. UI dismissal is cosmetic.
public final class AttachmentSaveState: @unchecked Sendable {
    private let lock = NSLock()
    private var stopped: AttachmentFailure?
    private var phaseValue = AttachmentSavePhase.panel
    private var waits: [UUID: @Sendable (AttachmentFailure) -> Void] = [:]
    private var transfer: AppAPITransfer?
    private var worker: Task<Void, Never>?
    public init() {}
    public var phase: AttachmentSavePhase { lock.withLock { phaseValue } }
    public var reason: AttachmentFailure? { lock.withLock { stopped } }
    public func check() throws { if let reason { throw reason } }
    public func transition(_ phase: AttachmentSavePhase) throws {
        try lock.withLock { if let stopped { throw stopped }; phaseValue = phase }
    }
    public func beginPublish() throws { try transition(.publishing) }
    public func install(_ transfer: AppAPITransfer?) {
        let cancel = lock.withLock { self.transfer = transfer; return stopped != nil }
        if cancel { transfer?.cancel() }
    }
    public func installWorker(_ task: Task<Void, Never>) {
        let cancel = lock.withLock { if phaseValue == .finished { return false }; worker = task; return stopped != nil && phaseValue != .publishing }
        if cancel { task.cancel() }
    }
    public func decision<Value: Sendable>() -> (UUID, AttachmentDecision<Value>) {
        let id = UUID(), decision = AttachmentDecision<Value>()
        let reason = lock.withLock { () -> AttachmentFailure? in
            waits[id] = { decision.settle(.failure($0)) }; return stopped
        }
        if let reason { decision.settle(.failure(reason)) }
        return (id, decision)
    }
    public func removeDecision(_ id: UUID) { _ = lock.withLock { waits.removeValue(forKey: id) } }
    fileprivate func retryPause() async throws {
        let (id, decision): (UUID, AttachmentDecision<Bool>) = self.decision()
        defer { removeDecision(id) }
        DispatchQueue.global().asyncAfter(deadline: .now() + 1) { decision.settle(.success(true)) }
        _ = try await decision.wait()
        try check()
    }
    public func cancel(_ reason: AttachmentFailure = .cancelled) {
        let actions: ([@Sendable (AttachmentFailure) -> Void], AppAPITransfer?, Task<Void, Never>?) = lock.withLock {
            guard stopped == nil else { return ([], nil, nil) }
            // Once publication wins, the worker alone settles the disk outcome.
            guard phaseValue != .publishing else { return ([], nil, nil) }
            stopped = reason
            return (Array(waits.values), transfer, worker)
        }
        for wake in actions.0 { wake(reason) }
        actions.1?.cancel(); actions.2?.cancel()
    }
    public func finish() { lock.withLock { phaseValue = .finished; waits.removeAll(); transfer = nil; worker = nil } }
}

/// App shutdown cancels every operation before joining. Workers never need a
/// MainActor callback after cancellation, including while a sheet is showing.
public final class AttachmentSaveWorkers: @unchecked Sendable {
    public static let shared = AttachmentSaveWorkers()
    private let lock = NSLock()
    private let group = DispatchGroup()
    private var states: [UUID: AttachmentSaveState] = [:]
    private var closed = false
    public init() {}
    public func start(_ state: AttachmentSaveState, work: @escaping @Sendable () async -> Void) throws {
        let id = UUID()
        try lock.withLock {
            guard !closed else { throw AttachmentFailure.appClosed }
            states[id] = state; group.enter()
        }
        let task = Task.detached { [self] in
            await work()
            state.finish()
            _ = lock.withLock { states.removeValue(forKey: id) }
            group.leave()
        }
        state.installWorker(task)
    }
    public func shutdownAndWait() {
        let active = lock.withLock { closed = true; return Array(states.values) }
        for state in active { state.cancel(.appClosed) }
        group.wait()
    }
    public var active: Int { lock.withLock { states.count } }
}

/// P3-B can use the same validated random-access slice reader. It never caches
/// slices, reselects a target, sends HEAD or silently retries a transport error.
public final class AttachmentRangeReader: @unchecked Sendable {
    private let transport: any AppAPITransport
    private let path: String
    private let state: AttachmentSaveState
    private let readLock = NSLock()
    private var reading = false
    public private(set) var identity: AttachmentSlice?
    public init(transport: any AppAPITransport, path: String, state: AttachmentSaveState, identity: AttachmentSlice? = nil) throws {
        guard AttachmentPolicy.privatePath(path) else { throw AttachmentFailure.invalidRequest }
        self.transport = transport.attachmentTarget(); self.path = path; self.state = state
        self.identity = identity
    }
    public func read(offset: Int, size: Int = AttachmentPolicy.sliceBytes, empty: Bool = false) async throws -> Data {
        let admitted = readLock.withLock { if reading { return false }; reading = true; return true }
        guard admitted else { throw AttachmentFailure.busy }
        defer { readLock.withLock { reading = false } }
        try state.check()
        guard offset >= 0, offset <= AttachmentPolicy.maximumBytes, (1...AttachmentPolicy.sliceBytes).contains(size) else { throw AttachmentFailure.invalidRequest }
        let now = { ProcessInfo.processInfo.systemUptime }
        var retry = AttachmentRetry(now: now()), retryDeadline: TimeInterval?
        while true {
            try state.check()
            if let retryDeadline, now() >= retryDeadline { throw AttachmentFailure.busy }
            try state.transition(.transfer)
            let slot = try AttachmentReadLease()
            defer { slot.release() }
            var headers = empty ? [:] : ["Range": "bytes=\(offset)-\(offset + size - 1)"]
            if let identity { headers["If-Range"] = identity.etag }
            let readDeadline = retryDeadline ?? (now() + 120)
            let transfer = transport.attachmentRequest(target: path + "?agent=founder", headers: headers, empty: empty) { [state] in
                state.reason == nil && ProcessInfo.processInfo.systemUptime < readDeadline
            }
            state.install(transfer)
            let seconds = max(0.001, readDeadline - now())
            let timeout = Task.detached { try? await Task.sleep(for: .seconds(seconds)); if !Task.isCancelled { transfer.cancel() } }
            var status = 0, fields: [String: String] = [:], slice: AttachmentSlice?, data = Data()
            do {
                for try await event in transfer.events {
                    try state.check()
                    if let retryDeadline, now() >= retryDeadline { throw AttachmentFailure.busy }
                    switch event {
                    case .response(let code, let headers):
                        guard status == 0 else { throw AttachmentFailure.invalidResponse }
                        status = code; fields = headers
                        switch code {
                        case 200, 206:
                            slice = try AttachmentSlice(status: code, headers: headers, offset: offset, size: size, empty: empty, previous: identity)
                            data.reserveCapacity(slice!.length)
                        case 401: throw AttachmentFailure.authenticationRequired
                        case 403: throw AttachmentFailure.accessDenied
                        case 404: throw AttachmentFailure.notFound
                        case 416: throw AttachmentFailure.rangeNotSatisfiable
                        case 429, 503, 502: break
                        default: throw AttachmentFailure.invalidResponse
                        }
                    case .bytes(let bytes):
                        let limit = slice?.length ?? 16384
                        guard status != 0, bytes.count <= limit - data.count else { throw AttachmentFailure.invalidResponse }
                        data.append(bytes)
                    }
                }
                timeout.cancel(); transfer.cancel(); state.install(nil); slot.release()
                try state.check()
                if let slice {
                    try slice.validateCount(data.count)
                    identity = slice
                    return data
                }
                if let deadline = try retry.next(status: status, headers: fields, body: data, now: now()) {
                    retryDeadline = deadline
                    try state.transition(.retryWait)
                    try await state.retryPause()
                    continue
                }
                throw AttachmentFailure.invalidResponse
            } catch {
                timeout.cancel(); transfer.cancel(); state.install(nil); slot.release()
                try state.check()
                if let failure = error as? AttachmentFailure { throw failure }
                if error as? AppAPIError == .invalidResponse { throw AttachmentFailure.invalidResponse }
                if let retryDeadline, now() >= retryDeadline { throw AttachmentFailure.busy }
                if slice != nil, data.count < slice!.length { throw AttachmentFailure.incompleteBody }
                throw AttachmentFailure.connectionLost
            }
        }
    }
}

private final class AttachmentReadLease {
    private var held = true
    init() throws { guard AttachmentReadSlots.shared.acquire() else { throw AttachmentFailure.busy } }
    func release() { if held { held = false; AttachmentReadSlots.shared.release() } }
    deinit { release() }
}
