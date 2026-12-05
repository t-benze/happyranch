import Foundation

public enum AttachmentFailure: String, Error, Sendable {
    case cancelled, targetChanged, documentChanged, appClosed, ownerChanged, busy
    case connectionUnsuitable, authenticationRequired, accessDenied, notFound, rangeNotSatisfiable
    case invalidRequest, invalidResponse, sourceChanged, incompleteBody, connectionLost
    case destinationChanged, diskFull, saveFailed, saveUncertain, cleanupUncertain, filesystemUnsupported
}

public enum AttachmentPolicy {
    public static let sliceBytes = 2 * 1024 * 1024
    public static let maximumBytes = 1_000_000_000
    public static func privatePath(_ value: String) -> Bool {
        value.utf8.count <= 1024 && value.range(of: #"^/api/v1/orgs/[A-Za-z0-9_-]+/threads/[A-Za-z0-9_-]+/attachments/[A-Za-z0-9_-]+$"#,
                    options: .regularExpression) == (value.startIndex..<value.endIndex)
    }
    public static func identifier(_ value: String) -> Bool {
        value.range(of: #"^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$"#,
                    options: .regularExpression) == (value.startIndex..<value.endIndex)
    }
    public static func strongETag(_ value: String) -> Bool {
        value.range(of: #"^"sha256-[a-f0-9]{64}"$"#, options: .regularExpression) == (value.startIndex..<value.endIndex)
    }
    public static func safeName(_ value: String) -> String {
        var result = String(value.unicodeScalars.map { scalar -> Character in
            switch scalar.properties.generalCategory {
            case .control, .format, .surrogate, .privateUse, .unassigned: return "_"
            default: return scalar == "/" || scalar == "\\" ? "_" : Character(String(scalar))
            }
        }).trimmingCharacters(in: .whitespacesAndNewlines).trimmingCharacters(in: CharacterSet(charactersIn: "."))
        while result.utf8.count > 200 { result.removeLast() }
        return result.isEmpty ? "download" : result
    }
}

/// Header facts are provisional until the body has ended with exactly length bytes.
public struct AttachmentSlice: Equatable, Sendable {
    public let total: Int
    public let length: Int
    public let etag: String
    public init(status: Int, headers: [String: String], offset: Int, size: Int, empty: Bool,
                previous: AttachmentSlice? = nil) throws {
        guard offset >= 0, (1...AttachmentPolicy.sliceBytes).contains(size),
              let tag = headers["etag"], AttachmentPolicy.strongETag(tag),
              headers["content-encoding", default: "identity"] == "identity",
              headers["transfer-encoding"] == nil else { throw AttachmentFailure.invalidResponse }
        let total: Int, length: Int
        if empty {
            guard status == 200, headers["content-length"] == "0", headers["content-range"] == nil else {
                throw AttachmentFailure.invalidResponse
            }
            total = 0; length = 0
        } else {
            guard status == 206, let raw = headers["content-range"],
                  raw.range(of: #"^bytes [0-9]{1,10}-[0-9]{1,10}/[0-9]{1,10}$"#, options: .regularExpression) == (raw.startIndex..<raw.endIndex) else {
                throw AttachmentFailure.invalidResponse
            }
            let numbers = raw.dropFirst(6).split(whereSeparator: { $0 == "-" || $0 == "/" }).compactMap { Int($0) }
            guard numbers.count == 3 else { throw AttachmentFailure.invalidResponse }
            total = numbers[2]
            guard (1...AttachmentPolicy.maximumBytes).contains(total), numbers[0] == offset,
                  offset < total, numbers[1] == min(offset + size - 1, total - 1) else { throw AttachmentFailure.invalidResponse }
            length = numbers[1] - offset + 1
            guard headers["content-length"] == String(length) else { throw AttachmentFailure.invalidResponse }
        }
        if let previous, previous.total != total || previous.etag != tag { throw AttachmentFailure.sourceChanged }
        self.total = total; self.length = length; etag = tag
    }
    public func validateCount(_ count: Int) throws {
        guard count == length else { throw count < length ? AttachmentFailure.incompleteBody : .invalidResponse }
    }
}

/// One original deadline. The initial hash wait has its own 120s allowance;
/// once a busy response is seen, even that first wait has spent retry time.
public struct AttachmentRetry: Sendable {
    private let deadline: TimeInterval
    private var attempts = 1
    public init(now: TimeInterval) { deadline = now + 15 }
    public mutating func next(status: Int, headers: [String: String], body: Data, now: TimeInterval) throws -> TimeInterval? {
        let value = (try? JSONSerialization.jsonObject(with: body)) as? [String: Any]
        let detail = value?["detail"] as? [String: Any]
        let raw = value?["error"] ?? detail?["code"]
        let code = raw as? String ?? (raw as? [String: Any])?["code"] as? String
        if status == 502, code == "attachment_response_too_large" { throw AttachmentFailure.connectionUnsuitable }
        let retry = status == 429 && code == "attachment_stream_busy" && headers["retry-after"] == "1"
            || status == 503 && code == "attachment_reads_busy"
        guard retry else { return nil }
        guard attempts < 4, now + 1 < deadline else { throw AttachmentFailure.busy }
        attempts += 1
        return deadline
    }
}

/// Process-global slots; a fifth caller never waits or starts a GET.
public final class AttachmentReadSlots: @unchecked Sendable {
    public static let shared = AttachmentReadSlots()
    private let lock = NSLock()
    private var count = 0
    public init() {}
    public func acquire() -> Bool { lock.withLock { guard count < 4 else { return false }; count += 1; return true } }
    public func release() { lock.withLock { precondition(count > 0); count -= 1 } }
    public var active: Int { lock.withLock { count } }
}

/// The cancellation result is written under the SAME lock as the decision.
/// No cancellation or shutdown path relies on a subsequent MainActor callback.
public final class AttachmentDecision<Value: Sendable>: @unchecked Sendable {
    private let lock = NSLock()
    private var result: Result<Value, AttachmentFailure>?
    private var waiter: CheckedContinuation<Value, Error>?
    public init() {}
    @discardableResult public func settle(_ value: Result<Value, AttachmentFailure>) -> Bool {
        let outcome: (Bool, CheckedContinuation<Value, Error>?) = lock.withLock {
            guard result == nil else { return (false, nil) }
            result = value; defer { waiter = nil }; return (true, waiter)
        }
        outcome.1?.resume(with: value.mapError { $0 as Error })
        return outcome.0
    }
    public func wait() async throws -> Value {
        try await withCheckedThrowingContinuation { continuation in
            let ready = lock.withLock { () -> Result<Value, AttachmentFailure>? in
                if let result { return result }
                precondition(waiter == nil); waiter = continuation; return nil
            }
            if let ready { continuation.resume(with: ready.mapError { $0 as Error }) }
        }
    }
}
