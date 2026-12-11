import Foundation
import CryptoKit

public enum NativeSignInState: Equatable, Sendable {
    case signedOut, starting, waiting, signedIn, signingOut
    case failed(NativeSignInFailure)
}

/// Main-actor serialization plus an explicit busy gate covers reentrant awaits.
/// This owner exposes presentation state only, never network-join authority.
@MainActor
public final class NativeSignInClient: CustomStringConvertible, CustomDebugStringConvertible, CustomReflectable {
    public nonisolated var description: String { "NativeSignInClient(<redacted>)" }
    public nonisolated var debugDescription: String { description }
    public nonisolated var customMirror: Mirror { Mirror(self, children: ["contents": "<redacted>"]) }
    public private(set) var state: NativeSignInState = .signedOut {
        didSet { onStateChange?(state) }
    }
    public var onStateChange: (@MainActor (NativeSignInState) -> Void)?
    private let configuration: NativeSignInConfiguration
    private let store = NativeSignInKeychain()
    private let http: NativeSignInHTTP
    private var generation = UUID()
    private var listener: NativeSignInCallback?
    private var record: NativeSignInRecord?
    private var busy = false
    private var expiryTask: Task<Void, Never>?

    public init(configuration: NativeSignInConfiguration) {
        self.configuration = configuration
        self.http = NativeSignInHTTP(configuration: configuration)
    }

    /// A reopened item is not current authority: rotate once before showing signed in.
    public func restore() async {
        guard !busy, record == nil else { return }
        busy = true
        let attempt = generation
        state = .starting
        defer { busy = false }
        do {
            let loaded = try await store.load(configuration)
            try check(attempt)
            guard let saved = loaded else { state = .signedOut; return }
            guard !saved.refreshPending else { throw NativeSignInFailure.signInAgain }
            try saved.tuple.validate(status: saved.tuple.status, now: Date(), requireFreshAccess: false)
            var key = try await store.installationKey(configuration, createIfMissing: false)
            defer { key.resetBytes(in: 0..<key.count) }
            try check(attempt)
            let publicKey = try Curve25519.Signing.PrivateKey(rawRepresentation: key).publicKey.rawRepresentation
            guard NativeSignInProtocol.base64URL(publicKey) == saved.installationKey else {
                throw NativeSignInFailure.identityChanged
            }
            record = saved
            try await rotate()
        } catch {
            await fail(generation == attempt ? error : NativeSignInFailure.cancelled,
                       clear: record != nil || (error as? NativeSignInFailure) == .signInAgain)
        }
    }

    public func signIn(label: String, openBrowser: @escaping @MainActor (URL) -> Bool) async {
        guard !busy else { return }
        busy = true
        generation = UUID()
        let attempt = generation
        state = .starting
        expiryTask?.cancel()
        defer { listener?.cancel(); listener = nil; busy = false }
        do {
            guard NativeSignInProtocol.validLabel(label) else {
                throw NativeSignInFailure.invalidResponse
            }
            // Explicit sign-in replaces only this environment's account custody.
            record = nil
            try await store.clear(configuration)
            try check(attempt)
            let verifier = try NativeSignInProtocol.randomValue()
            let stateValue = try NativeSignInProtocol.randomValue()
            var privateBytes = try await store.installationKey(configuration)
            defer { privateBytes.resetBytes(in: 0..<privateBytes.count) }
            try check(attempt)
            let key = try Curve25519.Signing.PrivateKey(rawRepresentation: privateBytes)
            let publicKey = NativeSignInProtocol.base64URL(key.publicKey.rawRepresentation)
            let callback = try NativeSignInCallback(state: stateValue, generation: attempt,
                currentGeneration: { [weak self] in self?.generation ?? UUID() })
            listener = callback
            let callbackURL = try await callback.bind()
            try check(attempt)
            var startBytes = try await http.post("/auth/native/start", json: [
                "challenge_method": "S256", "challenge": NativeSignInProtocol.challenge(verifier),
                "state": stateValue, "installation_key": publicKey, "label": label,
                "platform": "macos", "callback": callbackURL,
            ])
            defer { startBytes.resetBytes(in: 0..<startBytes.count) }
            try check(attempt)
            let start = try JSONDecoder().decode(NativeSignInStart.self, from: startBytes)
            let browserURL = try start.validated(configuration: configuration, now: Date())
            guard let deadline = NativeSignInProtocol.date(start.expires_at) else {
                throw NativeSignInFailure.authorizationUnavailable
            }
            callback.arm(until: deadline)
            guard openBrowser(browserURL) else { throw NativeSignInFailure.authorizationUnavailable }
            state = .waiting
            let code = try await callback.wait()
            try check(attempt)
            guard Date() < deadline else { throw NativeSignInFailure.signInAgain }
            var frame = try NativeSignInProtocol.exchangeFrame(configuration: configuration, startID: start.start_id,
                code: code, verifier: verifier, state: stateValue, callback: callbackURL, installationKey: publicKey)
            defer { frame.resetBytes(in: 0..<frame.count) }
            let signature = NativeSignInProtocol.base64URL(try key.signature(for: frame))
            var bytes = try await http.post("/auth/native/exchange", json: [
                "start_id": start.start_id, "code": code, "verifier": verifier, "state": stateValue, "signature": signature,
            ])
            defer { bytes.resetBytes(in: 0..<bytes.count) }
            try check(attempt)
            let tuple = try JSONDecoder().decode(NativeSignInTuple.self, from: bytes)
            try tuple.validate(status: "signed_in", now: Date())
            let saved = NativeSignInRecord(configuration: configuration, installationKey: publicKey, tuple: tuple)
            try await store.save(saved, configuration: configuration)
            try check(attempt)
            try tuple.validate(status: "signed_in", now: Date())
            record = saved
            state = .signedIn
            scheduleRefresh(tuple)
        } catch {
            // Cancellation cannot undo a server commit, but can prevent local use.
            await fail(generation == attempt ? error : NativeSignInFailure.cancelled, clear: true)
        }
    }

    public func cancel() {
        guard state == .starting || state == .waiting else { return }
        generation = UUID()
        listener?.cancel()
        state = .failed(.cancelled)
        // busy remains reserved until the original operation and custody settle.
    }

    public func refresh() async {
        guard !busy, record != nil else { return }
        busy = true
        let attempt = generation
        state = .starting
        defer { busy = false }
        do { try await rotate() }
        catch { await fail(generation == attempt ? error : NativeSignInFailure.cancelled, clear: true) }
    }

    private func rotate() async throws {
        guard let old = record, !old.refreshPending else { throw NativeSignInFailure.signInAgain }
        let attempt = generation
        let pending = NativeSignInRecord(configuration: configuration, installationKey: old.installationKey,
            tuple: old.tuple, refreshPending: true)
        try await store.replace(old, with: pending, configuration: configuration)
        record = nil // No outgoing access/refresh is usable after this point.
        try check(attempt)
        var bytes = try await http.post("/auth/native/refresh", json: ["refresh_token": old.tuple.refresh_token])
        defer { bytes.resetBytes(in: 0..<bytes.count) }
        try check(attempt)
        let tuple = try JSONDecoder().decode(NativeSignInTuple.self, from: bytes)
        try tuple.validateRotation(from: old.tuple, now: Date())
        let saved = NativeSignInRecord(configuration: configuration, installationKey: old.installationKey, tuple: tuple)
        try await store.replace(pending, with: saved, configuration: configuration)
        try check(attempt)
        try tuple.validate(status: "refreshed", now: Date())
        record = saved // New credentials become usable only after readback.
        state = .signedIn
        scheduleRefresh(tuple)
    }

    public func signOut() async {
        guard !busy else { return }
        busy = true
        generation = UUID()
        expiryTask?.cancel()
        listener?.cancel()
        let access = record?.tuple.access_token
        record = nil
        state = .signingOut
        defer { busy = false }
        // Settle local deletion first, so a lost logout reply cannot restore it.
        var deletionFailed = false
        do { try await store.clear(configuration) }
        catch { deletionFailed = true }
        var remoteFailure: NativeSignInFailure?
        do { _ = try await http.post("/auth/native/logout", json: [:], access: access) }
        catch { remoteFailure = NativeSignInFailure.transport(error) }
        state = deletionFailed ? .failed(.deletionFailed) : remoteFailure.map { .failed($0) } ?? .signedOut
    }

    private func fail(_ error: Error, clear: Bool) async {
        record = nil
        expiryTask?.cancel()
        let failure = NativeSignInFailure.transport(error)
        if clear {
            do { try await store.clear(configuration) }
            catch {
                // Preserve actionable consent/unlock states while making no save claim.
                switch failure {
                case .locked, .denied, .identityChanged: state = .failed(failure)
                default: state = .failed(.deletionFailed)
                }
                return
            }
        }
        state = .failed(failure)
    }

    private func check(_ attempt: UUID) throws {
        guard generation == attempt, !Task.isCancelled else { throw NativeSignInFailure.cancelled }
    }

    private func scheduleRefresh(_ tuple: NativeSignInTuple) {
        expiryTask?.cancel()
        guard let expiry = NativeSignInProtocol.date(tuple.access_expires_at) else { return }
        expiryTask = Task { [weak self] in
            do { try await Task.sleep(for: .seconds(max(0, expiry.timeIntervalSinceNow - 30))) } catch { return }
            await self?.refresh()
        }
    }
}
