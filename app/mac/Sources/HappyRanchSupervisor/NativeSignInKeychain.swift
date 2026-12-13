import Foundation
import Security
import CryptoKit

struct NativeSignInRecord: Codable, Sendable, CustomStringConvertible, CustomDebugStringConvertible, CustomReflectable {
    let environment: String
    let origin: String
    let installationKey: String
    let tuple: NativeSignInTuple
    let refreshPending: Bool
    var description: String { "NativeSignInRecord(<redacted>)" }
    var debugDescription: String { description }
    var customMirror: Mirror { Mirror(self, children: ["contents": "<redacted>"]) }

    init(configuration: NativeSignInConfiguration, installationKey: String,
         tuple: NativeSignInTuple, refreshPending: Bool = false) {
        self.environment = configuration.environment
        self.origin = configuration.origin
        self.installationKey = installationKey
        self.tuple = tuple
        self.refreshPending = refreshPending
    }
}

/// Login Keychain only. This store never opens home-access services or changes an ACL.
actor NativeSignInKeychain {
    private enum Purpose: String {
        case session = "ai.happyranch.HappyRanchApp.native-signin.session.v1"
        case installation = "ai.happyranch.HappyRanchApp.native-signin.installation-key.v1"
    }

    private func failure(_ status: OSStatus) -> NativeSignInFailure {
        switch status {
        case errSecUserCanceled: return .cancelled
        case errSecAuthFailed: return .denied
        case errSecInteractionNotAllowed, errSecNotAvailable: return .locked
        case errSecDuplicateItem: return .identityChanged
        default: return .notSaved
        }
    }

    private func login() throws -> SecKeychain {
        let path = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Keychains/login.keychain-db").path
        var keychain: SecKeychain?
        let opened = SecKeychainOpen(path, &keychain)
        guard opened == errSecSuccess, let keychain else { throw failure(opened) }
        var status: SecKeychainStatus = 0
        guard SecKeychainGetStatus(keychain, &status) == errSecSuccess,
              status & SecKeychainStatus(kSecUnlockStateStatus) != 0 else { throw NativeSignInFailure.locked }
        return keychain
    }

    private func query(_ login: SecKeychain, _ purpose: Purpose, _ account: String? = nil) -> [String: Any] {
        var result: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: purpose.rawValue,
            kSecAttrSynchronizable as String: false,
            kSecMatchSearchList as String: [login],
        ]
        if let account { result[kSecAttrAccount as String] = account }
        return result
    }

    private func trustedApplication() throws -> SecTrustedApplication {
        guard let path = Bundle.main.executableURL?.resolvingSymlinksInPath().path else {
            throw NativeSignInFailure.identityChanged
        }
        var app: SecTrustedApplication?
        guard path.withCString({ SecTrustedApplicationCreateFromPath($0, &app) }) == errSecSuccess,
              let app else { throw NativeSignInFailure.identityChanged }
        return app
    }

    private func access() throws -> SecAccess {
        let app = try trustedApplication()
        var access: SecAccess?
        guard SecAccessCreate("HappyRanch native sign-in" as CFString, [app] as CFArray, &access) == errSecSuccess,
              let access else { throw NativeSignInFailure.notSaved }
        return access
    }

    private func validateACL(_ item: SecKeychainItem) throws {
        var access: SecAccess?
        guard SecKeychainItemCopyAccess(item, &access) == errSecSuccess, let access,
              let acls = SecAccessCopyMatchingACLList(access, kSecACLAuthorizationDecrypt) as? [SecACL],
              !acls.isEmpty else { throw NativeSignInFailure.identityChanged }
        var currentData: CFData?
        guard SecTrustedApplicationCopyData(try trustedApplication(), &currentData) == errSecSuccess,
              let currentData else { throw NativeSignInFailure.identityChanged }
        for acl in acls {
            var applications: CFArray?
            var label: CFString?
            var prompt = SecKeychainPromptSelector()
            guard SecACLCopyContents(acl, &applications, &label, &prompt) == errSecSuccess,
                  let apps = applications as? [SecTrustedApplication], apps.count == 1 else {
                throw NativeSignInFailure.identityChanged
            }
            var appData: CFData?
            guard SecTrustedApplicationCopyData(apps[0], &appData) == errSecSuccess, let appData,
                  appData as Data == currentData as Data else { throw NativeSignInFailure.identityChanged }
        }
    }

    private func item(_ login: SecKeychain, _ purpose: Purpose, _ account: String) throws -> SecKeychainItem? {
        var request = query(login, purpose, account)
        request[kSecReturnRef as String] = true
        request[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: CFTypeRef?
        let status = SecItemCopyMatching(request as CFDictionary, &result)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess, let result else { throw failure(status) }
        guard CFGetTypeID(result) == SecKeychainItemGetTypeID() else { throw NativeSignInFailure.notSaved }
        return unsafeBitCast(result, to: SecKeychainItem.self)
    }

    private func read(_ ref: SecKeychainItem) throws -> Data {
        let request: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
            kSecMatchItemList as String: [ref], kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne]
        var result: CFTypeRef?
        let status = SecItemCopyMatching(request as CFDictionary, &result)
        guard status == errSecSuccess else { throw failure(status) }
        guard var bytes = result as? Data, bytes.count <= 16384 else { throw NativeSignInFailure.notSaved }
        result = nil
        defer { bytes.resetBytes(in: 0..<bytes.count) }
        // Consent-enabled read first, then verify every decrypt ACL before release.
        try validateACL(ref)
        return bytes
    }

    private func create(_ purpose: Purpose, account: String, bytes: Data) throws {
        let keychain = try login()
        let add: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: purpose.rawValue, kSecAttrAccount as String: account,
            kSecAttrSynchronizable as String: false, kSecUseKeychain as String: keychain,
            kSecAttrAccess as String: try access(), kSecValueData as String: bytes,
        ]
        let status = SecItemAdd(add as CFDictionary, nil)
        guard status == errSecSuccess else { throw failure(status) }
        guard let ref = try item(keychain, purpose, account) else { throw NativeSignInFailure.notSaved }
        var saved = try read(ref)
        defer { saved.resetBytes(in: 0..<saved.count) }
        guard saved == bytes else { throw NativeSignInFailure.notSaved }
    }

    private func sessionAccount(_ configuration: NativeSignInConfiguration, _ session: String) -> String {
        configuration.custodyAccount + "|session:" + session
    }

    private func sessionAccounts(_ configuration: NativeSignInConfiguration) throws -> [String] {
        var request = query(try login(), .session)
        request[kSecReturnAttributes as String] = true
        request[kSecMatchLimit as String] = kSecMatchLimitAll
        var result: CFTypeRef?
        let status = SecItemCopyMatching(request as CFDictionary, &result)
        if status == errSecItemNotFound { return [] }
        guard status == errSecSuccess, let rows = result as? [[String: Any]] else { throw failure(status) }
        return try rows.compactMap { row in
            guard let account = row[kSecAttrAccount as String] as? String else { throw NativeSignInFailure.notSaved }
            return account.hasPrefix(configuration.custodyAccount + "|session:") ? account : nil
        }
    }

    func installationKey(_ configuration: NativeSignInConfiguration, createIfMissing: Bool = true) throws -> Data {
        let keychain = try login()
        if let ref = try item(keychain, .installation, configuration.custodyAccount) {
            var bytes = try read(ref)
            defer { bytes.resetBytes(in: 0..<bytes.count) }
            guard bytes.count == 32 else { throw NativeSignInFailure.identityChanged }
            _ = try Curve25519.Signing.PrivateKey(rawRepresentation: bytes)
            return bytes
        }
        guard createIfMissing else { throw NativeSignInFailure.identityChanged }
        var bytes = Curve25519.Signing.PrivateKey().rawRepresentation
        defer { bytes.resetBytes(in: 0..<bytes.count) }
        try create(.installation, account: configuration.custodyAccount, bytes: bytes)
        return bytes
    }

    func load(_ configuration: NativeSignInConfiguration) throws -> NativeSignInRecord? {
        let accounts = try sessionAccounts(configuration)
        guard accounts.count <= 1 else { throw NativeSignInFailure.identityChanged }
        guard let account = accounts.first, let ref = try item(login(), .session, account) else { return nil }
        var bytes = try read(ref)
        defer { bytes.resetBytes(in: 0..<bytes.count) }
        let record = try JSONDecoder().decode(NativeSignInRecord.self, from: bytes)
        guard record.environment == configuration.environment, record.origin == configuration.origin,
              account == sessionAccount(configuration, record.tuple.session_id),
              NativeSignInProtocol.isBase64URL(record.installationKey) else { throw NativeSignInFailure.identityChanged }
        return record
    }

    func save(_ record: NativeSignInRecord, configuration: NativeSignInConfiguration) throws {
        guard try sessionAccounts(configuration).isEmpty else { throw NativeSignInFailure.identityChanged }
        var bytes = try JSONEncoder().encode(record)
        defer { bytes.resetBytes(in: 0..<bytes.count) }
        try create(.session, account: sessionAccount(configuration, record.tuple.session_id), bytes: bytes)
    }

    /// Data-only update, including a durable pending marker BEFORE refresh leaves.
    /// A crash/lost reply can never cause a saved outgoing token to be replayed.
    func replace(_ old: NativeSignInRecord, with new: NativeSignInRecord,
                 configuration: NativeSignInConfiguration) throws {
        guard old.tuple.session_id == new.tuple.session_id,
              let ref = try item(login(), .session, sessionAccount(configuration, old.tuple.session_id)) else {
            throw NativeSignInFailure.notSaved
        }
        var current = try read(ref)
        var replacement = try JSONEncoder().encode(new)
        defer {
            current.resetBytes(in: 0..<current.count)
            replacement.resetBytes(in: 0..<replacement.count)
        }
        // JSON object ordering is unspecified; compare decoded values by canonical encoding.
        let encoder = JSONEncoder()
        encoder.outputFormatting = .sortedKeys
        var canonical = try encoder.encode(JSONDecoder().decode(NativeSignInRecord.self, from: current))
        var canonicalExpected = try encoder.encode(old)
        defer {
            canonical.resetBytes(in: 0..<canonical.count)
            canonicalExpected.resetBytes(in: 0..<canonicalExpected.count)
        }
        guard canonical == canonicalExpected else { throw NativeSignInFailure.identityChanged }
        let status = SecItemUpdate([kSecClass as String: kSecClassGenericPassword,
            kSecMatchItemList as String: [ref]] as CFDictionary,
            [kSecValueData as String: replacement] as CFDictionary)
        guard status == errSecSuccess else { throw failure(status) }
        var saved = try read(ref)
        defer { saved.resetBytes(in: 0..<saved.count) }
        guard saved == replacement else { throw NativeSignInFailure.notSaved }
    }

    private func delete(_ purpose: Purpose, account: String) throws {
        let keychain = try login()
        guard let ref = try item(keychain, purpose, account) else { return }
        let status = SecItemDelete([kSecClass as String: kSecClassGenericPassword,
            kSecMatchItemList as String: [ref]] as CFDictionary)
        guard status == errSecSuccess, try item(keychain, purpose, account) == nil else {
            throw NativeSignInFailure.deletionFailed
        }
    }

    func clear(_ configuration: NativeSignInConfiguration) throws {
        var failed = false
        do {
            for account in try sessionAccounts(configuration) {
                do { try delete(.session, account: account) } catch { failed = true }
            }
            if try !sessionAccounts(configuration).isEmpty { failed = true }
        } catch { failed = true }
        do { try delete(.installation, account: configuration.custodyAccount) } catch { failed = true }
        guard !failed else { throw NativeSignInFailure.deletionFailed }
    }
}
