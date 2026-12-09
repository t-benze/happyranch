import Foundation

/// One queue per Save. Blocking filesystem calls never occupy a Swift
/// cooperative executor thread or a queue needed by another Save's cancellation.
public final class AttachmentFileQueue: Sendable {
    private let queue = DispatchQueue(label: "com.happyranch.attachment-file", qos: .utility)
    public init() {}
    public func run<Value: Sendable>(_ work: @escaping @Sendable () throws -> Value) async throws -> Value {
        try await withCheckedThrowingContinuation { continuation in
            queue.async { continuation.resume(with: Result { try work() }) }
        }
    }
}
