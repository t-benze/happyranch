import Foundation
import CryptoKit
import Security

/// App configuration, never a selector supplied by a request or a web document.
public struct NativeSignInConfiguration: Equatable, Sendable {
    public let environment: String
    public let origin: String
    public static let test = NativeSignInConfiguration(environment: "test", origin: "https://test.happyranch.ai")
    private init(environment: String, origin: String) {
        self.environment = environment
        self.origin = origin
    }
    var custodyAccount: String { "\(environment.utf8.count):\(environment)\(origin.utf8.count):\(origin)" }
}

public enum NativeSignInFailure: Error, Equatable, Sendable {
    case authorizationUnavailable, signInAgain, rateLimited, sessionLimit, invalidResponse
    case locked, denied, cancelled, identityChanged, notSaved, deletionFailed

    public static func response(status: Int, body: Data, refreshing: Bool) -> Self {
        if status == 401 && refreshing { return .signInAgain }
        guard !body.isEmpty,
              let object = try? JSONSerialization.jsonObject(with: body) as? [String: String],
              object.count == 1, let error = object["error"] else { return .authorizationUnavailable }
        switch (status, error) {
        case (503, _): return .authorizationUnavailable
        case (401, "credential_unavailable"): return .signInAgain
        case (429, "rate_limited"): return .rateLimited
        case (409, "session_limit_reached"): return .sessionLimit
        default: return .authorizationUnavailable
        }
    }

    public static func transport(_ error: Error) -> Self {
        if let failure = error as? Self { return failure }
        if error is CancellationError { return .cancelled }
        return .authorizationUnavailable
    }
}

public enum NativeSignInProtocol {
    public static let callbackPath = "/happyranch/signin/callback"
    static let clockSkew: TimeInterval = 30
    static let requestLifetime: TimeInterval = 15 * 60

    /// Skew is an admission tolerance, never additional local authority.
    static func localDeadline(expiry: Date, requestSentAt: Date) -> Date {
        min(expiry.addingTimeInterval(-clockSkew), requestSentAt.addingTimeInterval(requestLifetime))
    }

    enum NextAction: Equatable, Sendable {
        case refreshAt(ContinuousClock.Instant)
        case expireAt(ContinuousClock.Instant)
    }

    /// Renewal must advance authority and have a future wake; terminal bounds never renew.
    static func nextAction(for tuple: NativeSignInTuple, until deadline: ContinuousClock.Instant,
                           previousDeadline: ContinuousClock.Instant? = nil,
                           now: ContinuousClock.Instant) -> NextAction {
        let refreshAt = deadline.advanced(by: .seconds(-30))
        guard let access = date(tuple.access_expires_at),
              let idle = date(tuple.idle_expires_at),
              let absolute = date(tuple.absolute_expires_at),
              access < min(idle, absolute),
              previousDeadline.map({ deadline > $0 }) ?? true,
              refreshAt > now else { return .expireAt(deadline) }
        return .refreshAt(refreshAt)
    }

    public static func base64URL(_ bytes: Data) -> String {
        bytes.base64EncodedString().replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "=", with: "")
    }

    public static func randomValue() throws -> String {
        var bytes = Data(count: 32)
        defer { bytes.resetBytes(in: 0..<bytes.count) }
        let status = bytes.withUnsafeMutableBytes { buffer in
            SecRandomCopyBytes(kSecRandomDefault, buffer.count, buffer.baseAddress!)
        }
        guard status == errSecSuccess else { throw NativeSignInFailure.authorizationUnavailable }
        return base64URL(bytes)
    }

    public static func isBase64URL(_ value: String, bytes: Int = 32) -> Bool {
        guard value.utf8.count == (bytes * 8 + 5) / 6,
              value.utf8.allSatisfy({ (65...90).contains($0) || (97...122).contains($0)
                  || (48...57).contains($0) || $0 == 45 || $0 == 95 }) else { return false }
        let padded = value.replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
            + String(repeating: "=", count: (4 - value.utf8.count % 4) % 4)
        guard let decoded = Data(base64Encoded: padded), decoded.count == bytes else { return false }
        return base64URL(decoded) == value
    }

    public static func challenge(_ verifier: String) -> String {
        base64URL(Data(SHA256.hash(data: Data(verifier.utf8))))
    }

    public static func validLabel(_ value: String) -> Bool {
        value.utf8.count <= 128 && !value.unicodeScalars.contains { CharacterSet.controlCharacters.contains($0) }
    }

    public static func callback(port: UInt16) throws -> String {
        guard port != 0 else { throw NativeSignInFailure.invalidResponse }
        return "http://127.0.0.1:\(port)\(callbackPath)"
    }

    public static func validID(_ value: String, prefix: String) -> Bool {
        guard value.hasPrefix(prefix + "_") else { return false }
        let suffix = value.dropFirst(prefix.utf8.count + 1)
        // Services IDs encode 16 bytes in canonical lowercase RFC 4648 base32.
        return suffix.utf8.count == 26 && suffix.utf8.allSatisfy {
            (97...122).contains($0) || (50...55).contains($0)
        } && suffix.last.map { "aeimquy4".contains($0) } == true
    }

    public static func constantTimeEqual(_ lhs: String, _ rhs: String) -> Bool {
        let a = Array(lhs.utf8), b = Array(rhs.utf8)
        guard a.count == 43, b.count == 43 else { return false }
        var difference: UInt8 = 0
        for index in 0..<43 { difference |= a[index] ^ b[index] }
        return difference == 0
    }

    /// Parse the complete bounded HTTP header. Refusals do not consume an attempt.
    public static func callbackCode(_ request: Data, port: UInt16, expectedState: String,
                                    active: Bool, generation: UUID, expectedGeneration: UUID) -> String? {
        guard active, generation == expectedGeneration, request.count <= 4096,
              request.allSatisfy({ $0 < 128 }), let raw = String(data: request, encoding: .ascii),
              raw.hasSuffix("\r\n\r\n") else { return nil }
        let lines = raw.components(separatedBy: "\r\n")
        let first = lines[0].components(separatedBy: " ")
        guard first.count == 3, first[0] == "GET", first[2] == "HTTP/1.1" else { return nil }
        let target = first[1].components(separatedBy: "?")
        guard target.count == 2, target[0] == callbackPath else { return nil }
        var fields: [String: String] = [:]
        for pair in target[1].components(separatedBy: "&") {
            let parts = pair.components(separatedBy: "=")
            guard parts.count == 2, ["code", "state"].contains(parts[0]),
                  fields[parts[0]] == nil, isBase64URL(parts[1]) else { return nil }
            fields[parts[0]] = parts[1]
        }
        guard fields.count == 2, let code = fields["code"], let state = fields["state"],
              constantTimeEqual(state, expectedState) else { return nil }
        var hostSeen = false
        for line in lines.dropFirst().dropLast(2) {
            guard let colon = line.firstIndex(of: ":"), !line.hasPrefix(" "), !line.hasPrefix("\t") else { return nil }
            let name = line[..<colon].lowercased()
            let value = line[line.index(after: colon)...].trimmingCharacters(in: .whitespaces)
            if name == "host" {
                guard !hostSeen, value == "127.0.0.1:\(port)" else { return nil }
                hostSeen = true
            }
            if name == "transfer-encoding" || name == "content-length" && value != "0" { return nil }
        }
        return hostSeen ? code : nil
    }

    public static func exchangeFrame(configuration: NativeSignInConfiguration, startID: String,
                                     code: String, verifier: String, state: String,
                                     callback: String, installationKey: String) throws -> Data {
        guard validID(startID, prefix: "nsi"), [code, verifier, state, installationKey].allSatisfy({ isBase64URL($0) }),
              let portText = callback.components(separatedBy: "127.0.0.1:").last?
                .components(separatedBy: "/").first,
              let port = UInt16(portText), callback == (try self.callback(port: port)) else {
            throw NativeSignInFailure.invalidResponse
        }
        return Data(["HappyRanch.NativeExchange.v1", configuration.environment, configuration.origin,
                     "POST", "/auth/native/exchange", startID, code, verifier, state, callback,
                     installationKey, ""].joined(separator: "\n").utf8)
    }

    public static func envelope(_ value: String, refresh: Bool) -> (id: String, generation: UInt64)? {
        guard value.utf8.count <= 256, value.utf8.allSatisfy({ $0 < 128 }) else { return nil }
        let fields = value.components(separatedBy: ".")
        guard fields.count == 4, fields[0] == (refresh ? "hrnr1" : "hrna1"),
              validID(fields[1], prefix: refresh ? "rfam" : "sess"),
              let generation = UInt64(fields[2]), generation > 0, String(generation) == fields[2],
              isBase64URL(fields[3]) else { return nil }
        return (fields[1], generation)
    }

    static func date(_ value: String) -> Date? {
        guard value.hasSuffix("Z") else { return nil }
        let parser = ISO8601DateFormatter()
        parser.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let date = parser.date(from: value) { return date }
        parser.formatOptions = [.withInternetDateTime]
        return parser.date(from: value)
    }
}

struct NativeSignInStart: Decodable, Sendable {
    let status: String
    let start_id: String
    let browser_url: String
    let expires_at: String

    func validated(configuration: NativeSignInConfiguration, requestSentAt: Date, now: Date) throws -> (url: URL, deadline: Date) {
        guard status == "started", NativeSignInProtocol.validID(start_id, prefix: "nsi"),
              browser_url == configuration.origin + "/signin/native/" + start_id,
              requestSentAt <= now, let expiry = NativeSignInProtocol.date(expires_at),
              expiry <= now.addingTimeInterval(NativeSignInProtocol.requestLifetime + NativeSignInProtocol.clockSkew),
              let url = URL(string: browser_url) else { throw NativeSignInFailure.authorizationUnavailable }
        let deadline = NativeSignInProtocol.localDeadline(expiry: expiry, requestSentAt: requestSentAt)
        guard deadline > now else { throw NativeSignInFailure.authorizationUnavailable }
        return (url, deadline)
    }
}

/// Encoded only into the protected session item. Reflection never reveals tokens.
struct NativeSignInTuple: Codable, Sendable, CustomStringConvertible, CustomDebugStringConvertible, CustomReflectable {
    let status: String
    let access_token: String
    let refresh_token: String
    let session_id: String
    let family_id: String
    let generation: UInt64
    let refresh_generation: UInt64
    let kind: String
    let assurance: String
    let authenticated_at: String
    let access_expires_at: String
    let last_user_activity_at: String
    let idle_expires_at: String
    let absolute_expires_at: String
    var description: String { "NativeSignInTuple(<redacted>)" }
    var debugDescription: String { description }
    var customMirror: Mirror { Mirror(self, children: ["contents": "<redacted>"]) }

    @discardableResult
    func validate(status expected: String, now: Date, requestSentAt: Date? = nil, requireFreshAccess: Bool = true) throws -> Date {
        let sentAt = requestSentAt ?? now // Saved custody is validated only to attempt one online rotation.
        guard ["signed_in", "refreshed"].contains(expected), status == expected, kind == "native", assurance == "email_control",
              let access = NativeSignInProtocol.envelope(access_token, refresh: false),
              let refresh = NativeSignInProtocol.envelope(refresh_token, refresh: true),
              access.id == session_id, refresh.id == family_id,
              access.generation == generation, refresh.generation == refresh_generation,
              generation == refresh_generation,
              let authenticated = NativeSignInProtocol.date(authenticated_at),
              let activity = NativeSignInProtocol.date(last_user_activity_at),
              let accessExpiry = NativeSignInProtocol.date(access_expires_at),
              let idle = NativeSignInProtocol.date(idle_expires_at),
              let absolute = NativeSignInProtocol.date(absolute_expires_at),
              sentAt <= now, authenticated <= activity,
              activity <= now.addingTimeInterval(NativeSignInProtocol.clockSkew),
              idle.addingTimeInterval(-NativeSignInProtocol.clockSkew) > now,
              absolute.addingTimeInterval(-NativeSignInProtocol.clockSkew) > now,
              accessExpiry <= absolute, idle <= absolute,
              (expected != "signed_in" || accessExpiry <= idle),
              absolute <= authenticated.addingTimeInterval(30 * 86400),
              idle <= activity.addingTimeInterval(7 * 86400),
              accessExpiry <= now.addingTimeInterval(NativeSignInProtocol.requestLifetime + NativeSignInProtocol.clockSkew) else {
            throw NativeSignInFailure.authorizationUnavailable
        }
        if expected == "signed_in", generation != 1 { throw NativeSignInFailure.authorizationUnavailable }
        // Refresh access is independent of idle; all three still bound local use.
        let expiry = min(accessExpiry, min(idle, absolute))
        let deadline = NativeSignInProtocol.localDeadline(expiry: expiry, requestSentAt: sentAt)
        guard !requireFreshAccess || deadline > now else { throw NativeSignInFailure.authorizationUnavailable }
        return deadline
    }

    @discardableResult
    func validateRotation(from old: Self, now: Date, requestSentAt: Date) throws -> Date {
        let deadline = try validate(status: "refreshed", now: now, requestSentAt: requestSentAt)
        guard old.generation < UInt64.max, generation == old.generation + 1,
              session_id == old.session_id, family_id == old.family_id,
              authenticated_at == old.authenticated_at, last_user_activity_at == old.last_user_activity_at,
              idle_expires_at == old.idle_expires_at, absolute_expires_at == old.absolute_expires_at,
              access_token != old.access_token, refresh_token != old.refresh_token else {
            throw NativeSignInFailure.authorizationUnavailable
        }
        return deadline
    }
}
