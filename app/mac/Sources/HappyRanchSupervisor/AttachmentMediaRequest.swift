import Foundation

/// Main's exact identified representation, never a bearer or remote URL.
public struct AttachmentMediaRequest: Sendable {
    public let generation: String
    public let path: String
    public let mime: String
    public let identity: AttachmentSlice
    public init(_ raw: String) throws {
        let fields = try AttachmentFlatJSON.parse(raw)
        guard Set(fields.keys) == ["version", "targetGeneration", "path", "mime", "sizeBytes", "etag"],
              fields["version"] == .integer(1), let generation = fields["targetGeneration"]?.string,
              !generation.isEmpty, generation.utf8.count <= 128,
              let path = fields["path"]?.string, AttachmentPolicy.privatePath(path),
              let mime = fields["mime"]?.string,
              ["audio/wav", "audio/mpeg", "audio/mp4", "video/mp4", "audio/webm", "video/webm", "audio/ogg"].contains(mime),
              let size = fields["sizeBytes"]?.integer, (1...1_000_000_000).contains(size),
              let etag = fields["etag"]?.string else { throw AttachmentFailure.invalidRequest }
        self.generation = generation; self.path = path; self.mime = mime
        identity = try AttachmentSlice(status: 206,
            headers: ["etag": etag, "content-length": "1", "content-range": "bytes 0-0/\(size)"],
            offset: 0, size: 1, empty: false)
    }
    public static func control(_ raw: String) throws -> (String, String) {
        let fields = try AttachmentFlatJSON.parse(raw)
        guard Set(fields.keys) == ["version", "registration", "intent"], fields["version"] == .integer(1),
              let id = fields["registration"]?.string, AttachmentPolicy.identifier(id),
              let intent = fields["intent"]?.string, ["play", "pause", "seek", "retire"].contains(intent) else {
            throw AttachmentFailure.invalidRequest
        }
        return (id, intent)
    }
}

/// Short responses even for an engine's open-ended Range. No multipart or 200
/// fallback. Smaller than the 2 MiB contract ceiling to leave transport headroom.
public struct AttachmentMediaRange: Sendable {
    public static let maximumBytes = 512 * 1024
    public let offset: Int
    public let length: Int
    public init(_ raw: String?, total: Int) throws {
        guard (1...AttachmentPolicy.maximumBytes).contains(total) else { throw AttachmentFailure.invalidRequest }
        let value = raw ?? "bytes=0-"
        guard value.utf8.count <= 64,
              value.range(of: #"^bytes=([0-9]{1,10}-[0-9]{0,10}|-[0-9]{1,10})$"#, options: .regularExpression) == (value.startIndex..<value.endIndex) else {
            throw AttachmentFailure.rangeNotSatisfiable
        }
        let parts = value.dropFirst(6).split(separator: "-", omittingEmptySubsequences: false)
        let offset: Int, end: Int
        if parts[0].isEmpty {
            guard let suffix = Int(parts[1]), suffix > 0 else { throw AttachmentFailure.rangeNotSatisfiable }
            offset = max(0, total - suffix); end = total - 1
        } else {
            guard let start = Int(parts[0]), start < total,
                  let upper = parts[1].isEmpty ? total - 1 : Int(parts[1]), upper >= start else {
                throw AttachmentFailure.rangeNotSatisfiable
            }
            offset = start; end = min(total - 1, upper)
        }
        self.offset = offset
        length = min(end - offset + 1, offset < 65536 ? 65536 : Self.maximumBytes)
    }
}
