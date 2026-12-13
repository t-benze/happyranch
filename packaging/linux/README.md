# Linux connection client

## Native account sign-in (P23)

The native window has an **Account / 账户** section, including when Main is
loaded. It opens the configured first-party sign-in page in the system browser
and receives only a one-use code on a bound IPv4 loopback callback. The package
profile is fixed to `test` / `https://test.happyranch.ai`; there is no environment,
CLI, request or UI profile selector. Account identity grants no network access.

The GTK `/usr/bin/python3 -I` process owns protocol, installation key and tokens.
Its system Depends now includes `python3-cryptography` (Ed25519 and raw
serialization, compatible with the approved Jammy 3.4.8 API); S256 uses hashlib.
The daemon and WebKit never receive account credentials. The three desktop
siblings `account_signin.py`, `account_store.py` and `account_ui.py` are required
payload and relaunch assets.

Account custody uses only the unlocked default **login** Secret Service
collection, schema `ai.happyranch.LinuxAccount.v1`, with hashed environment and
origin bindings. No unlock/create prompt, alternate collection, plaintext or
0600 file fallback exists. Unavailable/locked/denied custody gives a process-only
session with **not saved — you'll need to sign in again after closing** copy.
Saved bytes are rechecked with Services at startup; they provide no offline grace.

Refresh is serialized through save/readback. A definite 503 preserves custody;
an ambiguous/lost/invalid rotation discards the local session tuple, retains the
installation key and requires fresh sign-in, with no refresh replay. A valid
successor whose saving fails remains memory-only; stale deletion failures are
shown honestly. Errors never expose request/provider diagnostics.

Before presenting a one-use refresh, key-only custody must be confirmed. A failed
pre-issuance custody write sends no refresh; a definite nonconsumption 503 may
restore the predecessor. This prevents replay even after response/save loss.

Closing seals account admission and UI publication immediately. Shutdown joins
the panel worker and drains issued refresh custody: a valid successor is saved;
ambiguous output invalidates the predecessor while keeping the installation key.
Reopening cannot replay that issued predecessor. GTK reads an immutable snapshot;
rendering, Cancel and the close request do not wait on Secret Service I/O.
Session-list success has a separate bounded 16 KiB JSON budget for ten nine-field
rows and 128-byte labels with Go encoder expansion; other responses and keyring
records retain their strict 8 KiB cap and duplicate/depth checks.

Sign-out attempts server logout with current access. If access is expired, its
single refresh must first confirm the same key-only custody; failed confirmation
sends no refresh. Provider loss after issuance therefore cannot leave an issued
predecessor for startup restore, even when final deletion fails. Sign-out deletes
account tuple **and installation key**, even on server failure. The next sign-in is a new
installation (the accepted P23 policy for parent coordination with Mac P22).
Deletion is confirmed through a fresh Secret Service read. An inaccessible item
or missing server confirmation is reported explicitly. Home custody, local
daemon token and retained LAN home mode are unchanged.

Supported focused venue:
`PYTHONWARNINGS=ignore GSETTINGS_BACKEND=memory /usr/bin/python3 -B packaging/linux/desktop/test_account_signin.py AccountTests -v`.
Real-keyring tests require the handbook's disposable private-bus HOME/XDG venue.
Real-network/TEST-host, stock Jammy/Bookworm install and P20/P21 acceptance are
**NOT RUN**. Join, tsnet, devices, leases, connector admission, Host/Client mode,
Move and removal remain deferred; there is no home-mode fallback.

The packaged connection view and `happyranch connection client accept-invite`
support C19 same-home address recovery. When exactly one saved record matches
the home, control plane, connector and CA, changed target metadata requires a
native confirmation (or typing `update` on the controlling terminal).

Recovery verifies the saved node and live grant without redeeming the new
invite's join/pair material, then uses the existing login-keyring save/readback.
Failed validation requires separate fresh consent and normal Host approval;
declining launches nothing. The client makes no Host-wide invite invalidation claim.

The foreground CLI connects/recovers and observes access only. It calls
`ClientSession.health`, then checks access at one-second intervals until
Ctrl-C/SIGTERM or denial. It creates, prints, saves and retains no client runtime
port/URL and does not open a browser runtime. `runtimeReachable` confirms health,
never that the RELEASE UI loaded. Terminal copy follows the native language
preference: “Runtime reachable.” / “运行时可连接。” and “Observing access;
Ctrl-C disconnects.” / “正在检查访问权限；按 Ctrl-C 断开连接。”.
Local `remove-saved` confirms only saved-access removal, never Host revocation.

GUI HTTP/SSE and CLI health use HRP1 over the helper's existing inherited pipes.
One reader demultiplexes ready/state/runtime frames for saved and session-only
sessions; a serialized writer sends bounded logical-stream frames. No filesystem
Unix dial relay or loopback RuntimeProxy remains. Streams open only the immutable
admitted peer:443, with independent cancellation, credit backpressure and EOF
teardown. Mixed protocol versions refuse without a listener fallback. WebKitGTK
keeps its custom URI scheme and anonymous response-body socketpair; it creates
no client runtime listener. WebSocket remains denied. The connector retains device
policy and the raw daemon token never leaves home.

See the [Linux release handbook](../../docs/operations/linux-release-handbook.md)
for supported standalone checks, custody requirements and foreground CLI usage.
Real-network C19 acceptance is slice 7 **NOT RUN**.

The opted-in daemon unit installs under graphical-session.target and retains
linger after logout. Upgraded default-target links require explicit Settings
Repair; package installation does not migrate consent/configuration. See the
[keep-running lifecycle and upgrade limits](../../docs/operations/linux-release-handbook.md#keep-running-after-logout).
Payload qualification imports cryptography/cffi/pycparser/SecretStorage/Jeepney,
checks synthetic AES-GCM under MDWE, and requires their full wheel originals.
No new top-level dependency or ELF admission exception is introduced.

Native HTTP request bodies are capped at 64 MiB; non-SSE response bodies at
128 MiB. Headers and HTTP framing remain bounded; SSE is delivered incrementally
under the existing lifetime deadline and per-stream credit window.
