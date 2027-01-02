import SwiftUI
import AppKit
import HappyRanchSupervisor

/// A separate OS-menu entry point; no home-invite model, bridge or target selection.
@MainActor
final class NativeSignInPresentation: ObservableObject {
    @Published private(set) var state: NativeSignInState = .signedOut
    let client = NativeSignInClient(configuration: .test)
    private var restored = false

    init() {
        client.onStateChange = { [weak self] state in self?.state = state }
    }

    func restore() async {
        guard !restored else { return }
        restored = true
        await client.restore()
    }

    func signIn() async {
        // Blank is a valid protocol label and avoids exposing an OS/user hostname.
        await client.signIn(label: "", openBrowser: { NSWorkspace.shared.open($0) })
    }
}

struct NativeSignInView: View {
    @StateObject private var model = NativeSignInPresentation()

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text(NativeCopy.accountSignIn.text).font(.title2)
            Text(NativeCopy.accountSignInScope.text).foregroundStyle(.secondary)
            Text(message.text).accessibilityIdentifier("native-signin-state")
            HStack {
                switch model.state {
                case .signedOut, .failed:
                    Button(NativeCopy.signIn.text) { Task { await model.signIn() } }
                    if case .failed = model.state {
                        Button(NativeCopy.signOut.text) { Task { await model.client.signOut() } }
                    }
                case .starting, .waiting:
                    ProgressView().controlSize(.small)
                    Button(NativeCopy.cancel.text) { model.client.cancel() }
                case .signedIn:
                    Button(NativeCopy.signOut.text) { Task { await model.client.signOut() } }
                case .signingOut:
                    ProgressView().controlSize(.small)
                }
            }
        }
        .padding(24)
        .frame(minWidth: 440, minHeight: 220, alignment: .topLeading)
        .task { await model.restore() }
    }

    private var message: NativeCopy {
        switch model.state {
        case .signedOut: return .accountSignedOut
        case .starting: return .accountSigningIn
        case .waiting: return .accountWaiting
        case .signedIn: return .accountSignedIn
        case .signingOut: return .accountSigningOut
        case .failed(let failure): return NativeCopy.signInFailure(failure)
        }
    }
}
