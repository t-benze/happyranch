import Darwin
import Foundation

/// Only the leaf needs a private creation mode. Foundation attributes may be
/// applied after creation, when another process can already see the directory.
package func ensureDaemonHome(_ path: String) throws {
    var leaf = path
    while leaf.count > 1 && (leaf.hasSuffix("/") || leaf.hasSuffix("/.")) {
        leaf.removeLast()
    }
    let parent = (leaf as NSString).deletingLastPathComponent
    if !parent.isEmpty {
        try FileManager.default.createDirectory(atPath: parent, withIntermediateDirectories: true)
    }
    try createDirectoryIfMissing(leaf, mode: 0o700)
}

/// Never retry by recursively creating a missing parent with default permissions.
func createDirectoryIfMissing(_ path: String, mode: mode_t) throws {
    guard mkdir(path, mode) != 0 else { return }
    let code = errno
    var directory: ObjCBool = false
    if code == EEXIST, FileManager.default.fileExists(atPath: path, isDirectory: &directory),
       directory.boolValue { return }
    throw POSIXError(POSIXErrorCode(rawValue: code) ?? .EIO)
}
