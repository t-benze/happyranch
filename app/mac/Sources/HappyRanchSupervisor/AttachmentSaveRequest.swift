import Foundation

public struct AttachmentSaveRequest: Sendable {
    public let id: String
    public let generation: String
    public let path: String
    public let name: String
    public let size: Int
    public init(_ raw: String) throws {
        let args = try AttachmentFlatJSON.parse(raw)
        guard
              Set(args.keys) == ["version", "requestId", "targetGeneration", "path", "name", "sizeBytes"],
              args["version"] == .integer(1), let id = args["requestId"]?.string, AttachmentPolicy.identifier(id),
              let generation = args["targetGeneration"]?.string, let path = args["path"]?.string, AttachmentPolicy.privatePath(path),
              let name = args["name"]?.string, (1...200).contains(name.unicodeScalars.count),
              let size = args["sizeBytes"]?.integer, (0...1_000_000_000).contains(size) else { throw AttachmentFailure.invalidRequest }
        self.id = id; self.generation = generation; self.path = path; self.name = name; self.size = Int(size)
    }
    public static func cancelID(_ raw: String) throws -> String {
        let args = try AttachmentFlatJSON.parse(raw)
        guard
              Set(args.keys) == ["version", "requestId"], args["version"] == .integer(1),
              let id = args["requestId"]?.string, AttachmentPolicy.identifier(id) else { throw AttachmentFailure.invalidRequest }
        return id
    }
}


/// The attachment wire object is flat. Decode each scalar only AFTER preserving
/// its key boundaries, so Foundation cannot silently discard duplicate fields.
private enum AttachmentFlatJSON: Equatable {
    case string(String), integer(Int64)
    var string: String? { if case .string(let value) = self { return value }; return nil }
    var integer: Int64? { if case .integer(let value) = self { return value }; return nil }
    static func parse(_ raw: String) throws -> [String: Self] {
        guard raw.utf8.count <= 3072 else { throw AttachmentFailure.invalidRequest }
        var parser = Parser(bytes: Array(raw.utf8))
        guard parser.take(123) else { throw AttachmentFailure.invalidRequest }
        var fields: [String: Self] = [:]
        if !parser.take(125) {
            repeat {
                let key = try parser.text()
                guard fields[key] == nil, parser.take(58) else { throw AttachmentFailure.invalidRequest }
                parser.space()
                if parser.peek == 34 { fields[key] = .string(try parser.text()) }
                else { fields[key] = .integer(try parser.number()) }
                if parser.take(125) { break }
                guard parser.take(44) else { throw AttachmentFailure.invalidRequest }
            } while true
        }
        parser.space()
        guard parser.index == parser.bytes.count else { throw AttachmentFailure.invalidRequest }
        return fields
    }
    private struct Parser {
        let bytes: [UInt8]
        var index = 0
        var peek: UInt8? { index < bytes.count ? bytes[index] : nil }
        mutating func space() { while let byte = peek, [9, 10, 13, 32].contains(byte) { index += 1 } }
        mutating func take(_ byte: UInt8) -> Bool {
            space(); guard peek == byte else { return false }; index += 1; return true
        }
        mutating func text() throws -> String {
            space(); let start = index
            guard take(34) else { throw AttachmentFailure.invalidRequest }
            while let byte = peek {
                index += 1
                if byte == 34 { return try JSONDecoder().decode(String.self, from: Data(bytes[start..<index])) }
                if byte == 92 { index += 1 }
            }
            throw AttachmentFailure.invalidRequest
        }
        mutating func number() throws -> Int64 {
            space(); let start = index
            if peek == 45 { index += 1 }
            guard let byte = peek, (48...57).contains(byte) else { throw AttachmentFailure.invalidRequest }
            if byte == 48 { index += 1 }
            else { while let byte = peek, (48...57).contains(byte) { index += 1 } }
            guard let value = Int64(String(decoding: bytes[start..<index], as: UTF8.self)) else { throw AttachmentFailure.invalidRequest }
            return value
        }
    }
}
