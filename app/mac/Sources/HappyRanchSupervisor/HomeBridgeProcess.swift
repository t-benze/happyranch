import Foundation
import Darwin

/// One helper owns one home/profile and its Go-global roots. All blocking work
/// runs on ClientBridge's engine worker, never on the main actor.
public final class HomeBridgeProcess: @unchecked Sendable {
    private let controller: any ProcessControlling
    private let executable: URL
    private let lock = NSLock()
    private var process: (any ProcessHandle)?
    private var pipe: HomePipeTransport?
    private var trust: SavedHomeTrust?
    private var profile: String?
    private var hostname: String?
    private var nodeID: String?
    var stableNodeID: String? { lock.withLock { process?.isRunning == true && pipe?.active == true ? nodeID : nil } }
    private var descriptors: [Int32: UInt32] = [:]
    private var cancelled = false
    private let owner = UUID()
    private static let ownerLock = NSLock()
    nonisolated(unsafe) private static var owners: [String: UUID] = [:]
    private static let handleLock = NSLock()
    nonisolated(unsafe) private static var nextHandle: Int32 = 1_000_000

    public init(controller: any ProcessControlling, executable: URL) {
        self.controller = controller
        self.executable = executable
    }

    /// Caller has validated/explicitly accepted this trust; a trust change always
    /// stops/reaps the old helper first. No key is retained after pipe handoff.
    public func start(trust: SavedHomeTrust, hostname: String, stateDirectory: String, joinKey: Data, addressRecovery: SavedDeviceCredential? = nil) throws {
        do { try trust.validateVersionAndAddress() }
        catch SavedAccessFailure.reapprovalRequired { throw ManagedNetworkError.homeReapprovalRequired }
        catch { throw ManagedNetworkError.homeTrust }
        if let addressRecovery {
            _ = try addressRecovery.updatingAddress(to: trust)
            guard let id = addressRecovery.networkProfileID, joinKey.isEmpty,
                  stateDirectory == HomeNetworkState.directory(id) else {
                throw ManagedNetworkError.invalidConfiguration
            }
        }
        guard !lock.withLock({ cancelled }) else { throw ManagedNetworkError.canceled }
        if lock.withLock({ process?.isRunning == true && pipe?.active == true && self.trust == trust && profile == stateDirectory && self.hostname == hostname }) {
            guard joinKey.isEmpty else { throw ManagedNetworkError.busy }
            return
        }
        try stop()
        try Self.ownerLock.withLock {
            guard Self.owners[stateDirectory] == nil else { throw ManagedNetworkError.busy }
            Self.owners[stateDirectory] = owner
        }
        lock.withLock { profile = stateDirectory }
        let incoming = Pipe(), outgoing = Pipe()
        lock.withLock { self.trust = trust; self.hostname = hostname }
        do {
            let handle = try controller.launchPiped(executableURL: executable,
                arguments: ["--home-bridge-v2"], environment: [:],
                input: incoming.fileHandleForReading, output: outgoing.fileHandleForWriting)
            try lock.withLock {
                process = handle
                guard !cancelled else { handle.terminate(); throw ManagedNetworkError.canceled }
                self.trust = trust; profile = stateDirectory
            }
            try incoming.fileHandleForReading.close()
            try outgoing.fileHandleForWriting.close()
            let transport = try HomePipeTransport(input: incoming.fileHandleForWriting, output: outgoing.fileHandleForReading)
            lock.withLock { pipe = transport }
            transport.start()
            var fields: [String: Any] = ["version": 2, "dialIP": trust.dialIP,
                "homeID": trust.homeID, "controlPlaneID": trust.controlPlaneID, "caDER": trust.caDER.base64EncodedString(),
                "fingerprint": trust.caSHA256, "controlURL": trust.controlURL, "hostname": hostname,
                "stateDirectory": stateDirectory, "joinKey": String(decoding: joinKey, as: UTF8.self),
                "target": trust.homeEndpoint]
            if let addressRecovery {
                fields["recovery"] = addressRecovery.withBearer { bearer in
                    ["previousDialIP": addressRecovery.trust.dialIP,
                     "stableNodeID": addressRecovery.binding.stableNodeID,
                     "bearer": String(decoding: bearer, as: UTF8.self)]
                }
            }
            var payload = try JSONSerialization.data(withJSONObject: fields)
            fields.removeAll()
            defer { payload.resetBytes(in: 0..<payload.count) }
            guard payload.count <= 16384 else { throw ManagedNetworkError.invalidConfiguration }
            try transport.send(1, data: payload)
            payload.resetBytes(in: 0..<payload.count)
            payload.removeAll()
            let node = try transport.ready()
            lock.withLock { nodeID = node }
        } catch {
            do { try stop() } catch { throw ManagedNetworkError.stateFailure }
            // No library exception/input bytes cross the launcher boundary.
            throw (error as? ManagedNetworkError) ?? .unavailable
        }
    }

    /// Logical streams can open only the helper's immutable admitted target.
    func dial(timeoutMs: Int32) -> Int32 {
        guard let transport = lock.withLock({ process?.isRunning == true ? pipe : nil }),
              let stream = transport.open(timeoutMs: timeoutMs) else { return -14 }
        let handle = Self.handleLock.withLock { () -> Int32 in
            Self.nextHandle += 1; return Self.nextHandle
        }
        let accepted = lock.withLock { () -> Bool in
            guard process?.isRunning == true, pipe === transport, !cancelled else { return false }
            descriptors[handle] = stream; return true
        }
        if !accepted { transport.close(stream); return -12 }
        return handle
    }

    func close(_ handle: Int32) {
        let owned = lock.withLock { (pipe, descriptors.removeValue(forKey: handle)) }
        if let transport = owned.0, let stream = owned.1 { transport.close(stream) }
    }

    func read(_ handle: Int32, _ buffer: UnsafeMutablePointer<CChar>, _ count: Int32) -> Int32 {
        let owned = lock.withLock { (pipe, descriptors[handle]) }
        guard let transport = owned.0, let stream = owned.1 else { return -12 }
        return transport.read(stream, buffer, count)
    }

    func write(_ handle: Int32, _ buffer: UnsafePointer<CChar>, _ count: Int32) -> Int32 {
        let owned = lock.withLock { (pipe, descriptors[handle]) }
        guard let transport = owned.0, let stream = owned.1 else { return -12 }
        return transport.write(stream, buffer, count)
    }

    func cancel() {
        let owned = lock.withLock { () -> (HomePipeTransport?, (any ProcessHandle)?) in
            cancelled = true; return (pipe, process)
        }
        owned.0?.stop()
        if owned.1?.isRunning == true { owned.1?.terminate() }
    }

    public func stop() throws {
        let handle = lock.withLock { () -> (any ProcessHandle)? in
            descriptors.removeAll()
            pipe?.stop(); pipe = nil
            return process
        }
        if let handle, handle.isRunning {
            handle.terminate()
            let deadline = Date().addingTimeInterval(2)
            while handle.isRunning && Date() < deadline { usleep(10000) }
            if handle.isRunning { _ = handle.forceKill() }
            let killDeadline = Date().addingTimeInterval(2)
            while handle.isRunning && Date() < killDeadline { usleep(10000) }
            guard !handle.isRunning else { throw ManagedNetworkError.stateFailure }
        }
        let oldProfile = lock.withLock { () -> String? in
            defer { process = nil; trust = nil; profile = nil; hostname = nil; nodeID = nil }
            return profile
        }
        if let oldProfile { Self.ownerLock.withLock { if Self.owners[oldProfile] == owner { Self.owners.removeValue(forKey: oldProfile) } } }
    }
}
