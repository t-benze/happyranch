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
    private var useDeadline: ContinuousClock.Instant?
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
            let clock = ContinuousClock()
            let startSent = clock.now
            let startSentAt = Date()
            var startBytes = try await http.post("/auth/native/start", json: [
                "challenge_method": "S256", "challenge": NativeSignInProtocol.challenge(verifier),
                "state": stateValue, "installation_key": publicKey, "label": label,
                "platform": "macos", "callback": callbackURL,
            ])
            defer { startBytes.resetBytes(in: 0..<startBytes.count) }
            try check(attempt)
            let start = try JSONDecoder().decode(NativeSignInStart.self, from: startBytes)
            let validated = try start.validated(configuration: configuration, requestSentAt: startSentAt, now: Date())
            let deadline = startSent.advanced(by: .seconds(validated.deadline.timeIntervalSince(startSentAt)))
            guard clock.now < deadline else { throw NativeSignInFailure.signInAgain }
            callback.arm(until: deadline)
            guard openBrowser(validated.url) else { throw NativeSignInFailure.authorizationUnavailable }
            state = .waiting
            let code = try await callback.wait()
            try check(attempt)
            guard clock.now < deadline, Date() < validated.deadline else { throw NativeSignInFailure.signInAgain }
            var frame = try NativeSignInProtocol.exchangeFrame(configuration: configuration, startID: start.start_id,
                code: code, verifier: verifier, state: stateValue, callback: callbackURL, installationKey: publicKey)
            defer { frame.resetBytes(in: 0..<frame.count) }
            let signature = NativeSignInProtocol.base64URL(try key.signature(for: frame))
            let exchangeSent = clock.now
            let exchangeSentAt = Date()
            var bytes = try await http.post("/auth/native/exchange", json: [
                "start_id": start.start_id, "code": code, "verifier": verifier, "state": stateValue, "signature": signature,
            ])
            defer { bytes.resetBytes(in: 0..<bytes.count) }
            try check(attempt)
            let tuple = try JSONDecoder().decode(NativeSignInTuple.self, from: bytes)
            try tuple.validate(status: "signed_in", now: Date(), requestSentAt: exchangeSentAt)
            let saved = NativeSignInRecord(configuration: configuration, installationKey: publicKey, tuple: tuple)
            try await store.save(saved, configuration: configuration)
            try check(attempt)
            let useUntil = try tuple.validate(status: "signed_in", now: Date(), requestSentAt: exchangeSentAt)
            let useDeadline = exchangeSent.advanced(by: .seconds(useUntil.timeIntervalSince(exchangeSentAt)))
            guard clock.now < useDeadline else { throw NativeSignInFailure.signInAgain }
            record = saved
            state = .signedIn
            scheduleRefresh(for: tuple, until: useDeadline)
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
        let previousDeadline = useDeadline
        try old.tuple.validate(status: old.tuple.status, now: Date(), requireFreshAccess: false)
        let attempt = generation
        let pending = NativeSignInRecord(configuration: configuration, installationKey: old.installationKey,
            tuple: old.tuple, refreshPending: true)
        try await store.replace(old, with: pending, configuration: configuration)
        record = nil // No outgoing access/refresh is usable after this point.
        try check(attempt)
        let clock = ContinuousClock()
        let requestSent = clock.now
        let requestSentAt = Date()
        var bytes = try await http.post("/auth/native/refresh", json: ["refresh_token": old.tuple.refresh_token])
        defer { bytes.resetBytes(in: 0..<bytes.count) }
        try check(attempt)
        let tuple = try JSONDecoder().decode(NativeSignInTuple.self, from: bytes)
        let useUntil = try tuple.validateRotation(from: old.tuple, now: Date(), requestSentAt: requestSentAt)
        let saved = NativeSignInRecord(configuration: configuration, installationKey: old.installationKey, tuple: tuple)
        try await store.replace(pending, with: saved, configuration: configuration)
        try check(attempt)
        try tuple.validate(status: "refreshed", now: Date(), requestSentAt: requestSentAt)
        let useDeadline = requestSent.advanced(by: .seconds(useUntil.timeIntervalSince(requestSentAt)))
        guard clock.now < useDeadline else { throw NativeSignInFailure.signInAgain }
        record = saved // New credentials become usable only after readback.
        state = .signedIn
        scheduleRefresh(for: tuple, until: useDeadline, previousDeadline: previousDeadline)
    }

    public func signOut() async {
        guard !busy else { return }
        busy = true
        generation = UUID()
        expiryTask?.cancel()
        listener?.cancel()
        let access = record?.tuple.access_token
        record = nil
        useDeadline = nil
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
        useDeadline = nil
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

    private func scheduleRefresh(for tuple: NativeSignInTuple, until deadline: ContinuousClock.Instant,
                                 previousDeadline: ContinuousClock.Instant? = nil) {
        expiryTask?.cancel()
        useDeadline = deadline
        expiryTask = Task { [weak self] in
            let action = NativeSignInProtocol.nextAction(for: tuple, until: deadline,
                previousDeadline: previousDeadline, now: ContinuousClock().now)
            switch action {
            case .refreshAt(let wake):
                do { try await Task.sleep(until: wake, clock: .continuous) } catch { return }
                await self?.refresh()
            case .expireAt(let expiry):
                do { try await Task.sleep(until: expiry, clock: .continuous) } catch { return }
                await self?.fail(NativeSignInFailure.signInAgain, clear: true)
            }
        }
    }
}
