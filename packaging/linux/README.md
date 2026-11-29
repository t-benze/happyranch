# Linux connection client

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
