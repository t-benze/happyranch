import Foundation
import Darwin

public struct AttachmentFileIdentity: Equatable, Sendable {
    let device: dev_t
    let inode: ino_t
    let mode: mode_t
    let size: off_t
    let seconds: Int
    let nanos: Int
    let links: UInt16
    var regular: Bool { mode & mode_t(S_IFMT) == mode_t(S_IFREG) && links == 1 }
    init(_ value: stat) {
        device = value.st_dev; inode = value.st_ino; mode = value.st_mode; size = value.st_size
        seconds = value.st_mtimespec.tv_sec; nanos = value.st_mtimespec.tv_nsec; links = UInt16(value.st_nlink)
    }
    func sameInode(_ other: Self) -> Bool { device == other.device && inode == other.inode }
}

/// One retained directory, followed once (linked Downloads is intentional).
/// The final component is ALWAYS inspected without following it.
public final class AttachmentDestination: @unchecked Sendable {
    public let name: String
    public let consent: AttachmentFileIdentity?
    private(set) var directory: Int32
    public init(url: URL) throws {
        guard url.isFileURL, url.path.hasPrefix("/"), !["", ".", ".."].contains(url.lastPathComponent),
              !url.lastPathComponent.contains("/"), !url.lastPathComponent.utf8.contains(0) else {
            throw AttachmentFailure.invalidRequest
        }
        name = url.lastPathComponent
        directory = open(url.deletingLastPathComponent().path, O_RDONLY | O_DIRECTORY | O_CLOEXEC)
        guard directory >= 0 else { throw AttachmentFailure.saveFailed }
        do {
            consent = try Self.info(directory, name)
            if let consent, !consent.regular { throw AttachmentFailure.destinationChanged }
        }
        catch { close(directory); directory = -1; throw error }
    }
    deinit { if directory >= 0 { close(directory) } }
    static func info(_ directory: Int32, _ name: String) throws -> AttachmentFileIdentity? {
        var value = stat()
        if fstatat(directory, name, &value, AT_SYMLINK_NOFOLLOW) != 0 {
            if errno == ENOENT { return nil }
            throw AttachmentFailure.saveFailed
        }
        return AttachmentFileIdentity(value)
    }
}

/// Worker-owned file custody. No panel or MainActor code touches descriptors.
public final class AttachmentFile {
    private let destination: AttachmentDestination
    private var partial: String
    private let descriptor: Int32
    private let created: AttachmentFileIdentity
    private var completed: AttachmentFileIdentity?
    private var pending = true
    private var preserve = false
    public private(set) var published = false
    private var closed = false
    public init(_ destination: AttachmentDestination) throws {
        // Refuse unstable volumes before allocating even the worker partial.
        try Self.requireVolumeSupport(destination.directory)
        self.destination = destination
        partial = Self.fresh()
        descriptor = openat(destination.directory, partial, O_RDWR | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0o600)
        guard descriptor >= 0 else { throw Self.diskError() }
        do { created = try Self.descriptorIdentity(descriptor) }
        catch {
            // Creation succeeded, but no identity proves this path is safe to unlink.
            close(descriptor); throw AttachmentFailure.cleanupUncertain
        }
    }
    deinit { if !closed { close(descriptor) } }
    private static func requireVolumeSupport(_ directory: Int32) throws {
        var attributes = attrlist()
        attributes.bitmapcount = UInt16(ATTR_BIT_MAP_COUNT)
        attributes.volattr = UInt32(ATTR_VOL_INFO) | UInt32(ATTR_VOL_CAPABILITIES)
        // sys/attr.h: a UInt32 result length, then vol_capabilities_attr_t's
        // four UInt32 capabilities and four UInt32 valid masks (4-byte packing).
        var words = [UInt32](repeating: 0, count: 9)
        let result = words.withUnsafeMutableBytes {
            fgetattrlist(directory, &attributes, $0.baseAddress!, $0.count, 0)
        }
        guard result == 0, words[0] == UInt32(9 * MemoryLayout<UInt32>.size) else {
            throw AttachmentFailure.filesystemUnsupported
        }
        let format = Int(VOL_CAPABILITIES_FORMAT), interfaces = Int(VOL_CAPABILITIES_INTERFACES)
        let identity = UInt32(VOL_CAP_FMT_PERSISTENTOBJECTIDS)
        let rename = UInt32(VOL_CAP_INT_RENAME_SWAP) | UInt32(VOL_CAP_INT_RENAME_EXCL)
        guard words[1 + format] & words[5 + format] & identity == identity,
              words[1 + interfaces] & words[5 + interfaces] & rename == rename else {
            throw AttachmentFailure.filesystemUnsupported
        }
    }
    private static func fresh() -> String { ".happyranch-save-" + UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased() + ".part" }
    private static func diskError() -> AttachmentFailure { errno == ENOSPC ? .diskFull : .saveFailed }
    private static func descriptorIdentity(_ descriptor: Int32) throws -> AttachmentFileIdentity {
        var value = stat()
        guard fstat(descriptor, &value) == 0 else { throw AttachmentFailure.saveFailed }
        return AttachmentFileIdentity(value)
    }
    private func info(_ name: String) throws -> AttachmentFileIdentity? { try AttachmentDestination.info(destination.directory, name) }
    private func rename(_ source: String, _ target: String, _ flags: UInt32) throws {
        guard renameatx_np(destination.directory, source, destination.directory, target, flags) == 0 else {
            switch errno {
            case ENOTSUP, EINVAL, ENOSYS: throw AttachmentFailure.filesystemUnsupported
            case EEXIST, ENOENT: throw AttachmentFailure.destinationChanged
            default: throw Self.diskError()
            }
        }
    }
    private func matches(_ name: String, _ expected: AttachmentFileIdentity, inodeOnly: Bool = false) throws -> Bool {
        guard let actual = try info(name), actual.regular else { return false }
        return inodeOnly ? actual.sameInode(expected) : actual == expected
    }
    private func ours(_ name: String) throws -> Bool { try matches(name, completed ?? created, inodeOnly: completed == nil) }
    private func edited(_ name: String) throws -> Bool {
        guard let completed, let actual = try info(name) else { return false }
        return actual.sameInode(created) && actual != completed
    }
    private func directorySync() throws {
        guard fsync(destination.directory) == 0 else { throw published ? AttachmentFailure.saveUncertain : .saveFailed }
    }
    /// Move to a fresh exclusive name BEFORE deciding whether unlink is safe.
    private func dispose(_ name: String, _ expected: AttachmentFileIdentity, inodeOnly: Bool = false) throws {
        let quarantine = Self.fresh()
        if try info(name) == nil { return }
        try rename(name, quarantine, UInt32(RENAME_EXCL))
        if published, name == partial, !(try ours(destination.name)) {
            preserve = true; throw AttachmentFailure.saveUncertain
        }
        guard try matches(quarantine, expected, inodeOnly: inodeOnly) else {
            try? rename(quarantine, name, UInt32(RENAME_EXCL))
            throw AttachmentFailure.cleanupUncertain
        }
        guard unlinkat(destination.directory, quarantine, 0) == 0 else { throw AttachmentFailure.cleanupUncertain }
    }
    /// Both operations, including their identity effects and exclusive failure,
    /// must work in this selected directory BEFORE any network read.
    public func probe() throws {
        var entries: [(String, AttachmentFileIdentity)] = []
        var failure: Error?
        do {
            for _ in 0..<2 {
                let name = Self.fresh()
                let fd = openat(destination.directory, name, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0o600)
                guard fd >= 0 else { throw Self.diskError() }
                do { entries.append((name, try Self.descriptorIdentity(fd))); close(fd) }
                catch {
                    // This sibling is not in entries yet; never hide its uncertain cleanup.
                    close(fd); throw AttachmentFailure.cleanupUncertain
                }
            }
            let moved = Self.fresh()
            try rename(entries[0].0, moved, UInt32(RENAME_EXCL)); entries[0].0 = moved
            guard try matches(moved, entries[0].1) else { throw AttachmentFailure.cleanupUncertain }
            do {
                try rename(entries[0].0, entries[1].0, UInt32(RENAME_EXCL))
                throw AttachmentFailure.filesystemUnsupported
            } catch AttachmentFailure.destinationChanged { /* expected EEXIST */ }
            try rename(entries[0].0, entries[1].0, UInt32(RENAME_SWAP))
            let first = entries[0].1; entries[0].1 = entries[1].1; entries[1].1 = first
            for (name, identity) in entries { guard try matches(name, identity) else { throw AttachmentFailure.cleanupUncertain } }
            try directorySync()
        } catch { failure = error }
        for (name, identity) in entries {
            // Never hide an owned-file cleanup uncertainty behind the probe error.
            do { try dispose(name, identity) } catch { failure = AttachmentFailure.cleanupUncertain }
        }
        if let failure { throw failure }
    }
    public func write(_ data: Data, check: () throws -> Void, didWrite: (Int) -> Void) throws {
        try data.withUnsafeBytes { buffer in
            var offset = 0
            while offset < buffer.count {
                try check()
                let count = Darwin.write(descriptor, buffer.baseAddress!.advanced(by: offset), buffer.count - offset)
                if count < 0, errno == EINTR { continue }
                guard count > 0 else { throw Self.diskError() }
                offset += count; didWrite(count)
            }
        }
    }
    public func seal(count: Int, check: () throws -> Void = {}, consume: (Data) -> Void, valid: () -> Bool) throws {
        completed = try Self.descriptorIdentity(descriptor)
        guard completed?.size == off_t(count) else { preserve = true; throw AttachmentFailure.saveUncertain }
        guard completed?.sameInode(created) == true, completed?.mode == created.mode, completed?.regular == true else {
            preserve = true; throw AttachmentFailure.saveUncertain
        }
        var offset = 0
        var buffer = [UInt8](repeating: 0, count: 65536)
        while offset < count {
            try check()
            let requested = min(65536, count - offset)
            let length = buffer.withUnsafeMutableBytes { pread(descriptor, $0.baseAddress, requested, off_t(offset)) }
            if length < 0, errno == EINTR { continue }
            guard length > 0 else { preserve = true; throw AttachmentFailure.saveUncertain }
            consume(Data(buffer.prefix(length))); offset += length
        }
        guard valid(), try Self.descriptorIdentity(descriptor) == completed else {
            preserve = true; throw AttachmentFailure.saveUncertain
        }
        try check()
        // F_FULLFSYNC asks the drive to flush its cache. Some filesystems only
        // support fsync; use that documented durability fallback, never rename.
        if fcntl(descriptor, F_FULLFSYNC) != 0 {
            guard [ENOTSUP, EINVAL, ENOSYS].contains(errno), fsync(descriptor) == 0 else { throw Self.diskError() }
        }
        guard try Self.descriptorIdentity(descriptor) == completed else { preserve = true; throw AttachmentFailure.saveUncertain }
    }
    public func publish() throws {
        guard completed != nil else { throw AttachmentFailure.saveFailed }
        if try edited(partial) { preserve = true; throw AttachmentFailure.saveUncertain }
        try rename(partial, destination.name, UInt32(destination.consent == nil ? RENAME_EXCL : RENAME_SWAP))
        pending = false; published = true
        do {
            if try edited(destination.name) { preserve = true; throw AttachmentFailure.saveUncertain }
            let displaced = destination.consent == nil ? nil : try info(partial)
            if try ours(destination.name), displaced == destination.consent {
                if let displaced { try dispose(partial, displaced) }
                try directorySync()
                guard try ours(destination.name) else { preserve = true; throw AttachmentFailure.saveUncertain }
                return
            }
            guard destination.consent != nil else {
                try rename(destination.name, partial, UInt32(RENAME_EXCL))
                preserve = true; throw AttachmentFailure.destinationChanged
            }
            if try edited(destination.name) { preserve = true; throw AttachmentFailure.saveUncertain }
            try rename(partial, destination.name, UInt32(RENAME_SWAP))
            guard try ours(partial), try info(destination.name) == displaced else {
                preserve = true; throw AttachmentFailure.saveUncertain
            }
            pending = true; published = false
            try directorySync()
            // A verified rollback restores the actual displaced snapshot,
            // including a concurrently changed file. Never dispose that file.
            guard try ours(partial), try info(destination.name) == displaced else {
                preserve = true; throw AttachmentFailure.saveUncertain
            }
            throw AttachmentFailure.destinationChanged
        } catch AttachmentFailure.destinationChanged { throw AttachmentFailure.destinationChanged }
        catch { preserve = true; throw AttachmentFailure.saveUncertain }
    }
    public func finish() throws {
        guard !closed else { return }
        defer { close(descriptor); closed = true }
        if pending, !preserve {
            do { try dispose(partial, completed ?? created, inodeOnly: completed == nil); try directorySync() }
            catch { throw completed == nil ? AttachmentFailure.cleanupUncertain : .saveUncertain }
        }
    }
}
