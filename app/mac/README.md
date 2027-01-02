# HappyRanch Mac app

The current Mac build follows Founder THR104 seq369: compile and assemble the
app, retain authentic dependency notices, check the basic bundle, then ZIP and
reconcile its receipt. See [the notice contract](../../packaging/manifest-notices.md)
and [workflow operations](../../docs/operations/mac-workflow-operations.md).
For the complete CI build, download/verification and owner-local signing flow,
use the [Mac release handbook](../../docs/runbooks/mac-release-handbook.md).
The primary release path is the founder-run [`scripts/release.sh`](scripts/release.sh)
in her own logged-in native arm64 macOS Terminal; Jenkins signing stays disabled.
The asset/freezer/web evidence collectors and packaging supervisor are retired
from build, spec, Vite, originals preparation, archive and independent verification.
They supply no shipping tokens, IPC, mandatory receipts or emitted-closure gates.
Retained historical source is nonshipping; it is not invoked indirectly.

`Package.swift` keeps testable app code in the `HappyRanchApp` library target.
Both test targets depend only on libraries. The `HappyRanchLauncher` executable
target contains the sole `@main` shim, which awaits the library's `AppEntry.main()`.
The explicit executable product remains `HappyRanchApp`, preserving `swift run`,
build-app/suite binary lookup, bundle identity and `Bundle.main` resource paths.
Tests never link the executable entrypoint; no runtime test-environment detection
is used. Every existing native test and parameter invocation remains enabled.

## Founder release command

Use a clean reviewed checkout, the existing private signing configuration from
the handbook, the founder's Sparkle public key and the reviewed Sparkle 2.10.1
tools. Create `$HOME/HappyRanch-signing` once with mode 0700. Run N first, then
N+1 with a strictly higher build and N's complete retained feed:

```sh
bash app/mac/scripts/release.sh --version 1.1.0 --build 1.1.0 --sparkle-public-key PUBLIC_KEY --sparkle-tools /absolute/Sparkle-2.10.1/bin --run-dir "$HOME/HappyRanch-signing/N" --bootstrap --feed-out /absolute/host/mac/appcast.xml
bash app/mac/scripts/release.sh --version 1.1.1 --build 1.1.1 --sparkle-public-key PUBLIC_KEY --sparkle-tools /absolute/Sparkle-2.10.1/bin --run-dir "$HOME/HappyRanch-signing/N-plus-1" --input "$HOME/HappyRanch-signing/N/appcast.xml" --feed-out /absolute/host/mac/appcast.xml
```

Replace the public key and absolute paths. Feed hosting is founder-selected;
`--feed-out` copies to that destination after verification and consent. Alternatively
use `--publish-cmd 'your-publisher "$1"'`; the feed is also available as
`HAPPYRANCH_RELEASE_FEED`. Use existing authentication, with no literal secrets
in the command. With neither option the verified feed stays local in RUN/appcast.xml.
Add `--dry-run` to print the full order without running build, signing, Keychain,
Apple, GitHub or publishing commands or writing files. Values produced later
(signature, length, Accepted log hash) appear as explicit runtime expressions.
`--channel internal` passes through to the feed tool; shipped apps cannot see it.

The command wraps originals preparation → build/receipt reconciliation → exact
eight-line pins → preflight/sign/submit/status → full-log review → finalize/test
→ Sparkle sign/verify → feed creation → GitHub upload/download/hash comparison
→ explicitly confirmed publication (y/N, default N). Type `REVIEWED <log SHA256>`
only after reading the entire printed Apple log and resolving warnings.
The private run directory retains hash checkpoints. Rerun the **identical command**
to resume; a pending Apple observation stops and never resubmits. There is one
observation per invocation; keep the handbook's limit of three per local session
at owner-chosen times. Missing Apple ID requires history reconciliation, then
`--recover-id ACTUAL_APPLE_UUID`. Partial signing/finalization and uncertain
external effects stop for reconciliation; never delete attempt markers to retry.
See the [resume details and manual reference](../../docs/runbooks/mac-release-handbook.md#single-command-release-founder-only).

**Native execution is unproven on Linux.** Stub transcripts and shell/static
checks do not prove building, signing, notarization, Keychain, Gatekeeper,
publishing or signed N→N+1 acceptance. Agents do not run these release operations.

## Development

### P22: native account sign-in groundwork

**NOT COMPILED - awaiting Mac build allowance.** Source and pure XCTest additions
only: not compiled, no tests run. No Mac build, signing, notarization or Jenkins
job is authorized by this change.

The separate **Account sign-in…** system-menu/window entry uses the configured
TEST environment (`test`, `https://test.happyranch.ai`). It binds an ephemeral
literal `127.0.0.1` callback before start, opens only the validated first-party
system-browser URL, validates the active callback/state/generation, signs the
exact M4 exchange frame, and saves the returned native tuple before displaying
Signed in. It does not select a computer, join a network, start tsnet, or
grant Host/Client authority. P20/P21-dependent work remains deferred. Existing
LAN home-invite consumers and their custody are unchanged.

Native custody uses file-based login Keychain only, non-synchronizing, with
exactly the current executable trusted by every decrypt ACL:

- `ai.happyranch.HappyRanchApp.native-signin.installation-key.v1`: Ed25519 private
  key, account bound to configured environment and origin.
- `ai.happyranch.HappyRanchApp.native-signin.session.v1`: native access/refresh
  tuple and installation binding, account additionally bound to session ID.

Creation is create-only with consent-enabled readback; rotation updates data
only and verifies readback. Refresh is serialized and first persists a pending
marker. A lost reply, cancellation or restart with that marker requires new
sign-in rather than replaying an outgoing token. A reopened saved session must
refresh before displaying Signed in. No offline grace or ordinary-config
fallback exists. Sign out sends `{}` and attempts deletion of both purposes,
confirming absence even when HTTP fails. Failed deletion remains visible.
Locked/denied/changed-identity custody cannot report a saved sign-in. Mutable
seed/key/HTTP/encoded-record buffers are cleared; Swift/Foundation may retain
temporary string/data copies, so this is not a claim of complete memory erasure.

Timestamp admission tolerates at most 30 seconds of positive server skew for
activity and the 15-minute response lifetime. This tolerance adds no grace:
local use reserves 30 seconds from server expiries and is capped at 15 minutes
from request send, with a monotonic deadline that receipt, custody work or a
wall-clock rollback cannot renew. Start bounds the callback timer this way.
Tuple use and refresh scheduling take the earliest access, idle and absolute
expiry before applying those local bounds. Services refresh may return access
expiry after the unchanged idle expiry; that live successor is saved before
use, and idle authority is never extended. Expired local bounds refuse use.
Renewal is scheduled only for an access-bound deadline that advances beyond
the previous monotonic deadline, with a wake strictly in the future. Idle or
absolute bounds (including ties), nonadvancing successors and elapsed refresh
wakes arm local expiry at the existing conservative deadline instead; expiry
clears local custody and asks the user to sign in again.

503, TLS/DNS/timeout, empty and non-JSON responses display exactly
`authorization unavailable`. An unrecoverable refresh 401 clears local custody
and asks for sign-in again; 429 has separate rate-limit copy. All new native
presentation copy follows the immutable launch-locale pattern in `NativeCopy`.

After independent source review and a founder-granted Mac build allowance,
the first build scope is `swift build --package-path app/mac`, including targets
`HappyRanchSupervisor` and `HappyRanchApp`, followed by
`swift test --package-path app/mac --filter 'NativeSignInProtocolTests|NativeCopyTests'`.
The new class is `NativeSignInProtocolTests`; `NativeCopyTests` extends existing
copy coverage. Protocol/frame/PKCE/parser/envelope/tuple/error tests are pure;
no new test requires a live Keychain, browser, network or UI session. Their
intended-failure/restored-pass proof is NOT RUN because this Linux host has no
Swift toolchain and no Mac build/test is authorized. Real unsigned-app
create/reopen/ACL/update/delete, browser return, cancellation and refresh/logout
failure behavior still need later native qualification. The finite model lives
under [Models](Models/README.md), not shared specs.

### MAC-4a: language preference and startup selection

Language is an installation-local native preference: shared web content changes
live, while native menus and dialogs use the confirmed preference on the next
ordinary launch. Language changes never trigger a relaunch or lifecycle prompt.
Startup selection records only the committed computer, using a nonsecret stable
selector. Candidate readiness and ordinary Disconnect do not choose the next
startup target. Missing and invalid records are distinct; a saved, unsaved or
unavailable remote choice must not silently start or select this computer.
Confirmed removal or revocation clears the matching startup reference.
MAC-4b option A gates close, Quit and updater exits through current Main owners
and preserves the app-owned child teardown. Mac recovery offers guidance +
Recheck and tells the user to quit and reopen. Mac recovery Relaunch is deferred
to a separate piece requiring founder approval (THR-387 seq178), with no
keep-running migration.

`AppPreferences.swift` stores bounded nonsecret records in
`~/Library/Application Support/HappyRanchApp/locale` and `startup-selection`.
Locale accepts only `en`/`zh-CN`. Missing/invalid/unreadable locale falls back to
native preferred language with `persisted:false`; valid saved data reports true.
The Main dispatcher independently validates duplicate-free `app.locale.set`,
serializes write → reply → delivered full-state publication → next choice, and
rejects retired queued documents before writing. Writes use a private 0600 file,
complete unbuffered write, file fsync, same-directory atomic replacement and
parent-directory fsync (including newly created ancestor entries). Any failure,
including after replacement, is session-only. Status reads retain that choice.
App-owned native copy freezes at launch; ordinary GUI entry also sets the
process-only AppleLanguages domain for system menus. No locale setter changes
UserDefaults, target generation, daemon requests, transport or owner state.

Startup records are `local`, `remote:<saved-network-profile-UUID>` or
`remote:unsaved`; they contain no endpoint, computer name, invite or credential.
A missing record defaults to local; invalid/unsafe/unreadable data gives remote
recovery. Local launch configures/discovers the existing daemon and starts the
owned child only if startable. Saved launch discovers Keychain metadata and
resumes only the exact profile, then commits through Main's existing owner gate.
A removed/unreadable profile, unsaved choice or failed reconnect leaves named
Connection recovery with no local start or sole-record substitution. Readiness
and Disconnect leave the startup choice unchanged. Confirmed Remove/Revoke of
the matching binding clears it to local; confirmed save of selected session
access promotes an unsaved choice to its saved profile. A failed startup-record
write retains the actual session selection with `persisted:false` internally;
next launch reads the last durable bytes, so no persistence promise is made.
CLI invocations do not update GUI startup selection.

Headless native coverage is in `AppPreferencesTests` and the `startup*` cases in
`HomeInviteModelTests` (including `remoteAndInvalidStartupNeverLaunchLocalAndLocalStartsOnce`).
After independent exact-head review, on an authorized Mac:
`swift test --package-path app/mac --filter 'AppPreferencesTests|HomeInviteModelTests'`.
The existing unfiltered native suite includes both. No sheet attachment is
required by these cases. Native compile/tests and syscall-stage failure proof
are **NOT RUN on Linux**, including post-replacement fsync fault injection;
Linux Node relay evidence does not prove native durability or platform routing.
No Mac build is authorized for the maker; MAC-4's shared allowance is 3/8 used.

### MAC-3: app-owned local controls

Founder THR-387 seq164 retains the app-owned daemon child. Settings → HappyRanch
on this computer owns Start, Stop and daemon-only Restart. Mac has no background
keep-running control: it displays **Not available on Mac / Mac 上不可用**.
Quit continues to stop the owned child; there is no LaunchAgent or service
migration. External daemons remain observation-only. Native readmission uses
AppAPIHealth and the existing LocalTokenCredentialProvider/daemon.token path.

The closed projection is `mode:"appProcess"`, `keepRunning:"unavailable"`.
Start/Stop/Restart use the one app-lifetime MacLocalControls owner, reserved before
native Restart consent. External daemons refuse mutations. Reads remain available
during effects; failures/lost documents retain custody until explicit settled
local.status reconciliation. Main, its dialog, owners and selected remote target
are retained. Health compatibility is invalidated before local interruption and
rechecked after Start/Restart/reconnect with revision fencing. Start/Restart carry
this computer’s readmission even under remote selection. No local bearer is
cached: each native request rereads daemon.token through the existing provider.
An `app.status` read preserves producer-published busy readiness without starting
another health admission. Busy from local post-effect/health admission is instead
refreshed by Recheck through a fresh AppAPIHealth read, fenced by the current
document, readiness revision and generation. It publishes ready once health is
compatible and not busy, preserving Main/generation and never repeating a
lifecycle effect.
Update status is unknown because Sparkle’s pending app update is not an
installed-daemon update hint. No daemon auth/bootstrap policy changes.

Linux maker checks use the existing Node 24 focused venue:
`node --experimental-transform-types --test web/scripts/local-service.test.mjs web/scripts/local-service-page.test.mjs web/scripts/mac-local-relay.test.mjs`.
The page render checks require the repository’s existing `npm ci` dependencies.
Mac execution is NOT RUN by the maker. After independent exact-head review,
QA’s unfiltered Swift Testing/XCTest selection must include MacLocalControlsTests,
AppSchemeSwitchTests (including MacLocalAdmissionTests.swift extension) and
MainDialogTests. Real-process Start/Stop/Restart, dialog preservation, phase-strip
absence and bilingual compact/200% screenshots remain native QA acceptance.
See the [finite model](../../docs/specs/formal/mac-local-controls/README.md).

### MAC-2b: Settings/Connection in Main

The application menu requests the existing shared web Settings and Connection
dialogs in the retained Main document. Settings… keeps Cmd+,. ContentView
creates Main on a cold client with no selected target; dialog subscription
readiness is independent of transport readiness. API calls without a selected
target return `503 no_target`. Dialog entry starts no daemon and makes no
connection. The packager no longer builds/stages the obsolete `dist-connection`
/ `Contents/Resources/Connection` auxiliary app. No second web app or listener
is created. The shared dialog owner gate owns switching, unsaved edits, focus
and close; opening a dialog never selects a candidate, reconnects or retries a
save. Loading/recovery never replays a dropped click.

Founder THR-387 seq146 removes the native window toolbar and its controls.
Settings, Connection, target/status pill, persistent **Access wasn't saved /
访问权限未保存** warning and named **… unavailable · Retry** action belong in
the web header; Track B implements that header. The native app-menu entries
remain and route directly through `app.dialogRequested`. A menu request without
an admitted Main subscriber is dropped and requires a fresh explicit action.
Native continues to supply `app.status` / `app.stateChanged`, including
`access_unsaved`, and existing validated bridge commands/confirmations own
native effects. This round does not implement the web header or change
Stop/Quit/restart behavior.

The web header's warning opens Connection, whose existing Retry action uses the
existing native parser, mutation ledger, confirmation/Keychain and write/readback
implementation. Main reuses that
dispatcher without constructing its former auxiliary window or bundle. Named
dialog/client subscriptions are document scoped; retirement revokes them and
late replies cannot enter a replacement Main. A missing document never clears
the warning as though access had been saved. A valid HOME/CLIENT role change
retires the old command adapter and restores any active client subscription on
a fresh adapter in the same Main document, continuing its client event sequence.
Old-role work remains refused even after switching back; Main's owners, target
and generation are preserved.
Disconnect, Cancel, target changes and navigation retain failed-save outcomes,
without retaining session credentials.
The existing protected write/readback for the matching binding clears its
warning. Confirmed removal also forgets only that binding's failed-save outcome,
including revoked unsaved B while saved computer A remains selected. Failed or
unknown removal retains the warning; saving another computer does not settle it.
MAC-3 removes the legacy phase strip without reserving height or adding fallback
copy. Settings owns local controls. MAC-4b option A adds close/Quit/updater
gates; Mac recovery Relaunch remains deferred to a separately founder-approved
piece, with quit-and-reopen guidance + Recheck available now.
Recovery evidence is required in both locales at 100% and 200% text. The
dark-theme captures retain `mac-recovery-no-relaunch-en.png` and
`mac-recovery-no-relaunch-zh.png` for 200%, and add
`mac-recovery-no-relaunch-en-100.png` and `mac-recovery-no-relaunch-zh-100.png`.
These four PNGs are additional to every existing top/scroll capture below;
the closed archive requires their matching locale/theme/scale receipts.
At 200%, recovery also uses the maintained overlapping scroll plan, retaining
`mac-recovery-no-relaunch-{en,zh}-scroll-N.png` through every visible pane's
bottom (at most 16 companions per locale). The original EN 60 / ZH 52 capture
sets remain required; exact counts increase by each locale's recovery
`capture_complete` page count. Its seventh completion receipt uses
`dialog: recovery`, dark theme and 200% text.
At **each** scale, the qualifier additionally scrolls guidance, quit-and-reopen
copy and Recheck into view with `scrollIntoView(block: start)`. It retains
`mac-recovery-no-relaunch-{locale}-{scale}-{guidance,reopen,recheck}-N.png`;
tall elements get overlapping slices (1–8 per element). Two additional
`recovery_capture_complete` receipts declare each scale's three exact page
counts. The collector requires every declared PNG and matching receipt,
without replacing or lowering any original top/scroll count.

Every recovery screenshot records strict whole-rectangle `recoveryVisible`
booleans and per-element `recoveryDiagnostics`: identity/text prefix, actual
computed root font size, bounding rectangle, effective ancestor client clip,
style eligibility, hit-test point/target/result, visible interval and rejection
reason. These remain in the collector's process events and recovery diagnostics,
including failures. A fitting element must still be wholly visible in one
capture. If its rectangle is taller than the effective viewport, the union of
its visibly captured vertical intervals must cover its **entire** height.
Each eligible segment must have the requested font size, visible styles,
positive size, full horizontal containment and a successful hit test inside
that segment; gaps, clipping in the horizontal direction, occlusion and wrong
scale cannot pass. Stable identity/text/size/scale are required across intervals.
This preserves the full-content requirement when one-frame containment is
physically impossible. Boolean-only historical receipts retain the old strict
requirement and cannot be upgraded into interval coverage. QA still inspects
the actual PNGs; all companions preserve the 760×560 viewport and full copy.

After independent exact-head review, the existing Jenkins `SUITE=app-scheme`
still runs the full unfiltered XCTest + Swift Testing workload and transport
qualification. It additionally launches the same product's existing qualifier
in `dialogs-en` and `dialogs-zh` modes (40 seconds each, within the existing
2,100-second suite deadline). Each captures Settings, Connection and Main with
the web viewport, in light/dark and 100%/200% web text: **24 top PNGs,
each 760×560**, plus overlapping scroll captures at 200% for every visible
vertical scrolling pane, through its bottom. The collapsed sidebar footer has
no horizontal insets and centers the profile avatar so it fits its 56px rail at
200% text; the wider sidebar keeps its existing insets. It drives the shipping
`happyranch.theme` storage key, `data-theme` attribute and storage listener,
and checks the applied theme before every snapshot. The qualifier checks the
rendered destination, focused dialog and locale. WebKit's page snapshot is composited with AppKit's native window
frame; no screen-recording permission is requested. Only the commissioned
qualification process sets its isolated launch language/theme/text size.

At light 100% Settings retains its initial Preferences view; dark 100% shows the
running local-service page with Stop/Restart enabled. At 200% it selects the
local-service page: light shows stopped with Start/Restart enabled; dark shows
running with Stop/Restart disabled by a reserved busy owner. Both locales must
render the plain Mac-unavailable lifetime row before capture. These are synthetic
visual inputs at the existing MacLocalControls backend boundary, with no child
effect; they do not prove real-process lifecycle behavior.

Real Restart sheet attachment is **NOT VERIFIABLE in the SwiftPM XCTest venue**:
build92 observed NSApp not running/active, Main windowNumber 0/no screen, and
no attachment even for a plain NSAlert on a throwaway window. Round7 keeps
production presentation unchanged. The existing consent keeper exercises the
production alert factory in EN and ZH (copy, computer name, Cancel first/Return,
Restart second/no key equivalent), response mapping (Cancel/timeout false,
Restart true), and the no-Main/already-presenting guards without presentation.
Its test-side NSWindow models an already-owned sheet; it proves the guard, not
AppKit attachment. Attachment waits and round6 probe/diagnostics are removed.

`AppSchemeSwitchTests.testBridgeOwnsRealChildStartStopRestartAndQuit` runs in the
existing unfiltered headless XCTest command. Start and Stop drive the actual Main
JS bridge, MacLocalControls and AppDelegate supervisor. A Cancel response uses
the production mapping at the existing backend boundary and proves bridge
refusal with no restart. A mapped Restart response drives the real bridge's
confirmed branch and AppDelegate's unchanged post-consent effects, retaining the
controller's busy reservation, followed by synchronous Quit. Neither response
claims an accepted native sheet.
Child execution substitutes the executable at the existing ProcessControlling
boundary: a minimal
Python HTTP child (the native job already requires Python), since the SwiftPM
test bundle has no frozen daemon. Real handles/PIDs, signals, exit callbacks,
port files and authenticated loopback health are used with disposable data and
a synthetic credential. The keeper observes bridge busy/ready/stopped events,
refuses premature ready while child health remains busy, checks a new PID after
Restart and no live child after Quit/queued callbacks. Every launched PID and
its `isRunning` / `kill(pid, 0)` / errno census is logged. Teardown runs the
same absence assertions after synchronous Quit even on failure, before any
fallback cleanup can hide a leak; a fallback has a separately labelled census.
This is automated child lifecycle coverage; it does not establish full
bundled-daemon product behavior.
Native execution of these revised cases is NOT RUN by the Linux maker.

`probe.json.app_scheme.dialogs` retains each PNG's closed name, dimensions,
locale/theme/text percentage, byte count, SHA256 and `base64` data through the
existing JSON artifact collection. Decode `data` and verify `bytes`/`sha256`.
The app-scheme dispatcher prints only a short status/counts/artifact-path/SHA256
summary; it never duplicates the JSON/embedded PNGs into the capped console log.
The full report, including failed/partial evidence, remains in that artifact.
The collector refuses missing/aliased/oversized files, wrong PNG dimensions,
missing/duplicate receipts, missing 200% completion records, wrong web theme or
a nonzero process exit. Scroll names append `-scroll-N` before `.png`; completion
records retain pane ranges/page counts, and image receipts retain actual offsets.
Bounds are eight scrolling panes and sixteen additional captures per 200% view,
2 MiB per PNG and 8 MiB per locale, within the unchanged 40-second process cap.
Exhaustion fails qualification rather than claiming complete content.

MAC-4a additionally runs a separate `live-switch` qualification process, starting
with an English native preference seeded only under the checked qualification
scratch HOME. The actual rendered Language radio receives a change event through
its click action; the qualifier never calls the locale bridge setter. It requires
one actual `app.locale.set` persisted reply, passively observed while forwarding
all messages/results unchanged to the shipping handler, plus Chinese native Saved
text, checked Chinese control and no retry. It directly reads `zh-CN` from the
scratch native preference file. In the same document it closes Settings, asserts
Chinese Main onboarding text and header controls, and opens Settings and Connection
AFTER the choice, asserting their Chinese titles/content. Six separate
`live-switch-zh-{light-100|dark-200}-{main|settings|connection}.png` snapshots retain
the frame/header and web content. Native launch locale must remain English and is
logged explicitly; this does not claim rendered native chrome evidence.
`probe.json.app_scheme.live_switch` archives these PNGs separately from `dialogs`,
using closed names, 760×560 dimensions, 2 MiB/image and 8 MiB aggregate bounds.
Its separate validator requires every ordered choice/Saved/readback/chrome step,
every Chinese DOM capture receipt, matching applied web theme, and zero process
exit; missing, duplicate, partial, error or session-only evidence fails the suite.
Original bilingual dialog predicates, equality checks, fixtures, limits and failure
paths are unchanged. Both processes retain the 35-second watchdog / 40-second
command cap and existing total suite deadline. Jenkins configuration is unchanged.
The zero-org fixture remains on ConnectRuntimeStep until Continue/Skip: Main's
heading must be `连接你的智能体 CLI。`, alongside `窗口控件` / `设置` / `连接`
in the header. The later welcome heading is not present at this point. Expectations
are independent zh-CN catalog literals; English or mixed-locale content fails.
On a live-switch Chinese DOM failure only, `live-switch-dom-failure` records the
surface, failed predicate clauses and the first 2,048 UTF-16 units of visible body
text in the existing diagnostic stream. It reads no input values or hidden text;
this process uses only the synthetic qualification fixture.
Linux maker: native compile, UI execution/captures and native regression proof are
NOT RUN. QA owns MAC-4 build 4/8 after independent exact-head review round 6 APPROVE;
3/8 builds have been used (97 fixture failure, 98 success, 99 live-switch predicate
failure). Native GUI rendering is not verifiable on Jenkins
(no display); copy is verified there by headless native tests, subject to QA's
actual result. This source addition itself supplies no Mac PASS.

The desktop header is capped at one quarter of the shell height and scrolls
internally. At 760×560 outer-window / 200% text, native title-bar space leaves a
shorter web viewport; the former 40% header cap plus fixed sidebar header/footer
left about 65px for navigation (a 48px capture step). The smaller header leaves
more navigation space; the planner still steps by 75% of its visible viewport.
Header content remains reachable and is included by the existing scrolling-pane
planner; no capture
page, pane, image, byte or time budget is increased.
When a dialog is open, planning is confined to that dialog and intersects ancestor
clipping; covered Main panes cannot consume its scroll budget. Shape, pane-limit
and page-limit failures identify `scroll-plan` (with bounded geometry for page
exhaustion). A failure after successful admission is a capture `failure`, not
`admission_failure`. The existing pane/page/image/time limits remain in force.
The focused Node24 geometry regression runs with
`node --experimental-transform-types --test web/scripts/desktop-dialogs.test.mjs`
from the repository root; it executes the embedded planner without proving
native WebKit layout or completed PNG captures.
Before navigation/admission and each dialog/theme/locale/scroll/settle/snapshot/
PNG step, the qualifier fsyncs `capture_progress` with its closed step name and
capture coordinates. A background timer allocates navigation up to 10 seconds
and each later step up to 2 seconds, independently of MainActor/WebKit callbacks,
within the unchanged process watchdog and suite limits. `capture_step` records completion,
error or timeout; errors retain bounded reason/domain/code and the WebKit
JavaScript exception message when present. Scroll-plan validation distinguishes
invalid shape/page counts and pane/page budget exhaustion. Timeout exits 124
with a short diagnostic line. Navigation
still waits for `WKNavigation.didFinish` before admission, with fsynced
`capture_navigation` checkpoints for provisional/committed/finished phases and
monotonic elapsed time on completion/timeout. This redistributes startup time
inside the existing 34s failure/35s hard watchdog (40s external process cap),
leaving about 25s after navigation for admission/capture; no retry is added.
Build 80 proves EN reached didFinish in 3.191s while ZH exceeded its old 4s
allocation (timeout at 4.264s), before admission or capture. It does not prove
why: first-launch localization, font fallback, wrapped layout, scheduling and
EN-before-ZH ordering remain hypotheses. Its retained records do not identify
the last navigation phase; the new checkpoints address that diagnostic gap.
Native timing sufficiency remains unverified until independent exact-head QA.
Scrolling uses instant offsets and a short timer settle rather than animation
frames, which may stop in an occluded window.
The collector retains these diagnostics, the last step and the closed validation
reason even when no PNG/completion receipt exists or a final JSONL write is partial.
Complete locale captures survive a failure in the other
locale; an incomplete locale is FAIL. No Jenkins job/configuration changed.

Maker native compilation, XCTest/Swift Testing, screenshot capture, native
layout/focus/VoiceOver and managed/DIY live traffic are **NOT RUN on Linux**.
PR #1863 earlier builds **72–80 remain used**. Founder THR-387 seq155 grants a
fresh allowance of up to **8 builds per Mac piece**, **0/8 used** for #1863 at
round-10 authorization (engineering_manager TASK-19210). Each QA build requires
independent code_reviewer APPROVE of its exact head; final Mac code must be
built at its exact final head before merge. Return to Founder if all eight are
used without a mergeable result, the ~23 engineer-week cap would be exceeded,
or a daemon security change appears.
The maker runs no Mac/Jenkins build. The existing portable command below
checks collector failures and the shipping JavaScript event/retirement seam;
it does not establish native acceptance. `MainDialogTests` adds real WebKit
drop/subscription/retirement coverage to the
unfiltered native workload. The same product qualifier also runs a portless
`cold-client` case through the real ContentView/AppDelegate composition, using
the release assets at its normal bundle resource paths. It requires focused
Settings/Connection from explicit menu actions, no native toolbar, no replay/selection,
and explicit `503 no_target`; its receipt is required independently of captures.
The native save-outcome cases exercise model → scheme Disconnect → `app.status.access_unsaved` and
a matching production Keychain write/readback in the existing disposable login
fixture. These added native cases and their regression proofs are **NOT RUN**
on Linux.

### MAC-1 / MAC-2a: Main app scheme, transport and ownership

Main loads the single packaged `Contents/Resources/web/dist` at
`happyranch-app://app/`, with persistent per-origin WebKit storage. The upstream
port in AppDelegate is native endpoint identity only; WebKit never loads it.
The loader pins every static file to the existing resource manifest, uses its
no-follow descriptor reader, serves the pinned index for SPA routes/deep reload,
and enforces CSP plus an independent WebKit resource allowlist. Release map
removal also removes those entries from the packaged manifest.

Main-frame response policy requires the current document's exact native-loader
response and its 2xx status, the app route, matching MIME type and WebKit display
support. WebKit reconstructs custom-scheme responses as `URLResponse`, so the
policy does not require its HTTP subclass to survive. Document retirement clears
the native response receipt. Bounded redacted callback diagnostics record action
and response decisions, the exact refusing guard, response class/MIME/status and
native source status alongside the sanitized callback URL. Health refusal tests
must reach readiness with at least one health invocation and successful relay
context/bind; a navigation failure cannot satisfy a negative health row.

A relay-context refusal also captures a pre-guard bootstrap marker and the last
script stage (top/origin guard, native handler lookup, randomness, context
definition, facade definition, fetch installation or completion). Failure-only
page facts classify initial/current origin as app, null or other, and report
the exact app protocol/host matches, top-frame and secure-context flags,
WebKit/handler/postMessage and crypto/randomness types, and document readiness.
Throwing lookups are explicit. Native retains only closed keys/values, with no
context token, arbitrary page strings, URL paths/queries or JavaScript error
messages; it checks document/view identity across this diagnostic read. Each
native context, bind and diagnostic evaluation also records only its result
class: nil, null, string, dictionary, number, bool, other or threw (with
not-attempted/in-flight lifecycle markers). A missing bootstrap marker can then
be distinguished from an unusable native result.

Admission and its native tests use WebKit's value-returning async
`callAsyncJavaScript(_:arguments:in:contentWorld:)`, targeting the main frame
(`in: nil`) in `.page`. The callback API's second `in:` label instead returns
Swift `Void` when its default nil handler is used; `try await` does not select
the async overload. That mismatch explains build 60's missing context and all
15 invalid page facts. Build 61 reports aggregate 12 tests / 0 failures, but
individual loader outcomes/diagnostics were not retained and SPA qualification
failed at deep reload; final-head qualification remains pending.
Status emission intentionally keeps the explicit
nil callback because it consumes no result.

`AppScheme` admits only the selected view/origin, `/api/v1/`, fixed methods,
32 requests (two with bodies), 64 MiB bodies and the native target generation.
The document-start adapter serializes request bodies, assigns cancellation IDs
and retains abort forwarding until EOF/cancel. Shared `multipart.ts` already
encodes FormData; it avoids Mac's observed empty raw FormData body as well as
Linux's crash. Shared artifact downloads already use fetch → blob → download;
Main's WKDownloadDelegate asks for a save destination. Direct API navigation is
blocked. HTTP(S) links use the system browser.

The page bootstrap returns only `hr_native_session`. Local calls read the
existing daemon credential natively at the already verified port. Remote calls
reuse ClientBridge's selected managed peer or DIY dial and in-memory credential
from existing native/Keychain custody. The GUI no longer starts a proxy listener;
the foreground CLI no longer starts one either; it checks access natively and
observes it until Ctrl-C or denial. Redirects, cookies,
page authorization and identity headers are not forwarded. The packaged
`remote-client-config-policy.v1.json` supplies the same native config-write
refusals as Linux; the daemon/home connector remote allowlist is unchanged.
Health contract admission uses `current >= 1` and `min_client <= 1`, including
missing-contract and busy refusals, before API forwarding. The native document
completion callback checks the current navigation/load identity and, when a
target is selected, awaits its fresh admission. An initially unselected Main
can admit the release document without selecting a candidate. The active monitor rechecks
the same readiness contract after its existing access check. After admission,
ordinary or bounded-unknown `update_busy` publishes the existing Busy/忙碌 status
and preserves Main, its document identity, drafts and in-flight transfers; the
periodic check restores ready/Connected without replay. Initial busy admission
still refuses Connected. Genuine access loss and incompatibility keep their
existing failure handling. Owner relay envelopes capture the loaded Main
context, revoked at document retirement; late pushes cannot alter current
evidence or clear retired-save uncertainty. The public call/on API and owner
summary schema are unchanged.

Only a proven no-send transport outcome can return the pre-forward 503 recovery
shape. The managed/DIY transports fence before their first write/send. Local
URLSession failures after resume conservatively fail the scheme transfer,
including a lost reply before response headers; mutations become Result unknown
in the shared client and are never automatically retried.

The Main bridge exposes `app.status`, full `app.stateChanged`, request cancel,
`client.commitSwitch`, `client.disconnect`, and the existing `app.ownersChanged`
receipt required before registered saves. Commit/disconnect take exactly `{}`.
Native parses the bounded, duplicate-free closed summary and stores its owner
protection before replying `"{}"`. Voluntary document navigation refuses missing,
dirty/failed or unresolved owner evidence and native non-GET transfers. Document
loss retains unresolved-save uncertainty; a replacement clean summary cannot
clear it. Unsolicited lifecycle decisions are refused; lifecycle actions remain
MAC-4b. MAC-4a's locale field reports the live native session preference and its
acknowledged persistence, with native chrome fixed at launch. MAC-2b adds
Settings/Connection hosting and app-menu entry; MAC-3 supplies local controls.
See the MAC-4a section for selection-driven startup. The transport PR alone did
not qualify those later contracts.

CLIENT→HOME uses the same Main disconnect gate: absent Main or pending/unknown
owner evidence preserves CLIENT and its bridge. Successful admission retires
the bridge before clearing the presentation URL and persisting HOME. Native
`client.disconnect` still retains Main at `no_target`. The Swift remote-surface
mirror follows the existing route-classification contract, including browser
adapter list/status and operator-only adapter bind/reject. Daemon policy and
route-classification semantics are unchanged.

The mirror also denies the CLI-only GET routes `/tasks/{task_id}/session-deadline`
and `/workflows/sequential/source-runs`, in both prefixed and unprefixed forms.
`SurfaceAllowListDriftGuardTests` checks both the browser classification and
local-only exceptions. Under `/api/v1/orgs/{slug}/settings/memory`, the browser
API includes GET `status` and POST `test`, `confirm`, `change`, `remove` and
`disable`. Even a paired device gets a surface 403 from `HomeConnector` before
daemon credential lookup or forwarding. The adjacent Settings GET remains
available.

Historical build 62 measured incremental delivery of all five normal SSE events,
but the page never reported EOF after native `didFinish`; that build remains **FAIL**.
The MAC-1 baseline subsequently passed build 65 and merged as `efeee6e9`
(PR #1839). MAC-2a native compilation and XCTest execution remain NOT RUN on
the Linux maker host. The PR body carries the current separate build ledger,
including failed attempts; source delivery never renews that allowance.
The build-62 EOF cause was **unproven** at that head. Framing headers are stripped before delivery,
and the handler is MainActor-owned, but build 62 did not retain expected length,
page read/parse/emit state or finish/stop facts. No speculative framing or
buffering change is made. After independent review
APPROVE at the exact head, the existing Jenkins job accepts `SUITE=app-scheme`.
It first builds the product and runs the separately receipted P3-A media qualifier
(described below), then runs **all tests in both app/mac test targets** in two
separate unfiltered `swift test -c release` commands, then launches that same
product's explicit `--qualify-app-scheme` entry against a synthetic daemon, then
uses the production loader/adapter and built SPA. The full tests reuse the
supervisor suite's disposable, unlocked login Keychain inside scratch HOME for
EnrollmentKeyStoreTests. Its generated password travels only over stdin;
creation/unlock output is discarded. Exact scratch-Keychain deletion and
read-only real-user search-list/default preference bookends run even on failure,
and any fixture/cleanup discrepancy fails the suite. The real user's Keychain
preferences are never set. No real daemon, helper, signing or production data
is used. The synthetic local venue uses the
SwiftPM development tsnet stubs; live managed/DIY traffic needs separate QA.
The internal app-scheme qualification entry is explicitly commissioned by MAC-1;
ordinary app startup never selects it. P3-A's media entry below is separately
excluded from shipping builds by its compilation definition.

Both commands enable testable imports and use `--no-parallel` for invocation
attribution. XCTest uses `--enable-xctest --disable-swift-testing`; Swift Testing
uses `--disable-xctest --enable-swift-testing`. Both run the entire package
without case filters, sharing the same build scratch. XCTest failure/timeout
does not suppress the separate Swift Testing command. Release testing
with `--enable-testable-imports` is supported by SwiftPM; this harness does not
substitute a debug product. Native compatibility and elapsed time at the revised
head are **NOT RUN on Linux**. Unsupported options or output fail closed.
The full workload includes MAC-1 transport tests, MAC-2a ownership cases,
MAC-2b dialog and save-outcome cases, and Swift Testing cases such as
HomeInviteModelTests. The census is recomputed from both test directories at
the checked-out source by
[`source_inventory()`](../../scripts/mac_native/app_scheme_test_evidence.py).
`probe.json.app_scheme.native_tests.inventory` retains that run's expected
XCTest methods and Swift Testing functions. Parameterized functions can execute
more than one case; the source census is not a fixed pass count.

`app_scheme.native_tests` records each XCTest method and each Swift Testing
invocation separately with PASS/FAIL (or INCOMPLETE), using function ID plus a
case ordinal for parameters. Ordinary functions use `testStarted/testEnded`;
parameterized functions additionally require their `testCaseStarted/testCaseEnded`
rows. Structured verdict rows omit argument/issue values. XCTest
start/terminal lines and Swift Testing version-0 JSON events must agree with
the independent source census. Every function needs one ordered start/end pair and at least one
completed invocation; missing/duplicate/failed/skipped/cancelled evidence, a missing
run boundary, nonzero exit, malformed/unsupported capture, or exhaustion fails
the suite. Swift Testing uses `--event-stream-output-path` and
`--event-stream-version 0`, so display names and aggregate console counts cannot
hide omitted functions. Named terminal lines and structured cases are never
truncated to the former 16 KiB bound. The native command and JSON event stream
each have a 16 MiB acceptance cap; exceeding either refuses PASS. Before scratch
cleanup (also on command failure/timeout), `native_tests.event_archive` in the
collected `probe.json` retains the exact raw JSONL as `gzip+base64`, with raw and
gzip byte counts/SHA256. The gzip limit is 4 MiB; missing/oversized archives fail
closed without truncation. Decode `data` as base64, verify `gzip_sha256`, gunzip,
and verify `sha256` to reconstruct issues and lifecycle events. The existing
JSON artifact collection needs no Jenkins configuration change. Raw events may
contain synthetic test argument/issue details; verdict rows remain closed.

The native compile/test commands each have a 570-second execution deadline plus
up to 30 seconds for timeout diagnostics (1,200 seconds combined) within the
unchanged 2,100-second suite deadline. At timeout, before the existing group
kill/reap, a bounded `ps` census selects the command group and its descendants;
`sample <pid> 1 1 -file <scratch-path>` captures stacks, prioritizing test runners.
The diagnostic budget covers at most 32 processes, five seconds per sample and
30 seconds total including census. Missing/failed/oversized samples and omitted
processes are explicit, never stack evidence. Timing sufficiency and native
`sample`/SwiftPM compatibility remain **NOT RUN on Linux**.

`--output /absolute/evidence/probe.json` is required for app-scheme. Before
scratch cleanup, the same directory receives `mac-native-xctest.json` and
`mac-native-swift_testing.json`, covered by the existing `evidence/*.json` glob.
Each includes source/build identity, command/exit metadata, complete captured
stdout/stderr and (for Swift Testing) JSONL events, plus timeout process/sample
records. Byte-exact streams use `gzip+base64` with raw/compressed byte counts and
SHA256; an empty stream is represented explicitly. XCTest start/end lines are
in its stdout, Swift Testing function/parameter start/end events in its JSONL;
`native_tests.lifecycle` records each start/end;
`native_tests.unfinished_cases` names started cases without completion. A partial
final JSONL line retains its completed prefix for diagnosis while verdict FAIL
and the raw archive preserve the incomplete evidence.
Each command's combined stream input remains capped at 16 MiB, each sample at
1 MiB, and each JSON artifact at 8 MiB (below the existing 10 MB transfer cap).
Overflow/missing capture fails closed, without silently truncating a passing
archive. The report links artifact filename/bytes/SHA256. Files are initialized
for the current source/build before tests; old diagnostic artifacts cannot
satisfy current evidence. Full streams stay outside the capped console/probe
log. The existing `native_tests.event_archive` is retained for compatibility.

Node transfer (90s), npm install (240s), SPA build (180s), and qualification
process budgets remain unchanged, as do the bounded Keychain cleanup grace,
reviewed Jenkins shell, SUITE parameter, credentials and 90-minute envelope.
Neither this source change nor portable tests authorize a Mac/Jenkins run.

Each suite command retains its byte count, SHA-256 and 2 KiB head/tail, plus
`error_context`: lines containing `: error:` or beginning `error:`, with two
lines of surrounding context and original line numbers. Its serialized JSON is
bounded to 64 KiB, with the total matching-line count and an explicit truncation
flag. This evidence survives command failure and scratch removal; it does not
change the build or qualification verdict.
`test_results` also retains all named terminal outcome lines without truncation,
independently of head/tail. The loader table prints `MAC1_LOADER`
JSON at every initial row and ready checkpoint: closed result classes,
context/bind/readiness, all 15 filtered page facts and callback/health counts.
The collector projects only those closed fields into `loader_diagnostics`
(64 KiB, matching-line count and explicit truncation); no context values,
URLs, drafts or arbitrary page text are retained in these records.

Each page receipt is sent immediately to native and fsynced to JSONL; timeout
retains earlier events. Every one of five events at 1s intervals must arrive in
under **500 ms** (less than half the interval); the two-event abort must stop its
native owner within **500 ms**, with no writes from that owner afterward. No
completion-only receipt array can pass. The normal stream must also reach actual
reader EOF with all five data receipts and no partial trailing frame.
Stream, abort and download each run in a fresh invocation of the built product,
with separate native MainActor, WebKit view/content process and JSONL evidence.
Their page deadlines remain 9s, 4s and 5s. Each emits one `step` PASS/FAIL. The
collector launches abort and download even after a stream watchdog, native
command timeout or unreadable stream evidence; every process exit and its own
`done` receipt are required for overall PASS. Download awaits the native WKDownload result within its own deadline;
fetch bytes alone cannot pass saving. The assessor reports each step separately
and requires all three PASS plus every existing timing/body/navigation check.
Any failure remains an overall FAIL, even if later steps pass.

Failure-only `page_stream_failure` records retain the last read/decode/parse/emit
or save stage, received byte/frame counts and pending framing byte count.
`native_stream_failure` records correlate native owner IDs with delivered byte
counts, closed response-header names (unexpected names become `other`), framing
header presence, expected content length and didFinish main-thread/MainActor,
cancellation and task-stopped facts. Page progress stays in bounded native memory
until failure; native snapshots are capped at 32 streams. Neither diagnostic
contains header values, body bytes, context/credential values, arbitrary errors
or URLs. Ordinary app startup does not enable this qualification observer.
The 34s main-thread failure dump precedes the 35s background hard watchdog in
each process. Native background probes run every second: request and 750ms
pending records distinguish missing main dispatch from a pending JavaScript
reply. Main evaluates only current qualifier step/reader state, received byte/
frame counts, pending framing bytes and qualifier timer count. Results are
projected to closed native keys, enums and bounded integers; they do not use the
page message handler. Native content-process termination and provisional/
committed navigation failures have dedicated records. API scheme lifecycle
records precede and follow response/data/finish callbacks and owner retirement,
with delivered totals, cancellation/thread facts, stop and completion guards.
Completion is claimed before WebKit is called, preventing a second completion;
stop removes ownership before cancellation. These records are written as events
occur, so a later stalled main queue cannot suppress already retained facts.
At most 35 liveness requests and 32 retained completed-owner IDs per process are
needed before its watchdog. Raw page results and error values are never logged.

Builds 62 and 63 measured incremental SSE; the post-finish stall remains
unproven. Build 63 also lacked the native main-queue timeout, so page timers
alone cannot attribute it. Process isolation repairs the proven qualifier
dependency; it does not claim WebKit EOF closure or change response framing.
Round-15 authority: engineering_manager `output/TASK-18895/round15-decision.md`
and `ledger.md`. Builds 54–64 were used through round 15. The PR body records
the current build ledger. Only independent QA may build after independent review
APPROVE at the exact head. The maker runs no Mac build.

The suite also checks JSON POST/PUT,
10 MiB serialized upload/digest, saved blob bytes, and root/deep reload. Root
honestly expects `/onboarding`: the fixture returns a successful empty `orgs`
list, exactly the `RootRedirect` branch in `web/src/routes.tsx`; it never converts
an error or missing response into onboarding. Reload retains `/onboarding`,
the fixture's stable global deep route. `DesktopSettingsRoute` intentionally
opens a dialog and replaces a cold org-less `/settings` link with `/`, so that
dialog route is unsuitable for a pathname-persistence assertion. Qualification
requires the reload's native navigation to allow `/onboarding`, the scheme
handler to serve that exact requested path, and the rendered SPA pathname and
app origin to survive. A reload of `/` followed by another onboarding redirect
cannot pass. Failure-only `deep_reload_failure` records requested/served paths,
navigation path/decision and final pathname as closed classes (`/`,
`/onboarding`, `/settings`, `other` or missing/not-observed/not-served).
A timeout/failure is FAIL with partial evidence, not proof
of WebKit buffering. If actual timing establishes buffering, the manager must
commission native-message streaming fallback and renewed review/build.

Build/test command timeouts retain captured stdout and stderr separately in
`app_scheme.commands`: each stream has byte count, SHA256, 2 KiB head/tail and
an explicit excerpt-truncation flag. Counts/hashes cover bytes drained before
the deadline, not output the killed process might have produced afterward.
Existing combined fields and named XCTest/compiler/loader diagnostics use
stdout followed by stderr; cross-stream ordering is not inferred. Partial
XCTest outcomes and the byte-exact Swift event archive are assessed before
scratch cleanup, retaining the last started/incomplete Swift invocation.
Timeout keeps `exit_code:null` and `swift test exit unobserved`, and always
fails even if every captured test outcome passed. Process-group kill/reap,
output caps and the 2,100s suite deadline remain. Each library gets 570s plus
up to 30s of sampling, retaining the 1,200s combined allowance above.

Linux maker commands (no Mac build):

```sh
python3 -B -m unittest scripts.mac_native.test_app_scheme -v
python3 -B scripts/mac_native/probe.py --suite app-scheme --output /absolute/probe.json
bash -n app/mac/scripts/build-app.sh
```

The dispatcher on Linux explicitly skips Darwin execution; this is not native
PASS. Swift tests are `AppHTTPResponseParserTests`, `AppSchemeRouteTests` and
`AppSchemeLoadTests` (production document admission, busy draft/transfer retention,
retired-document messages and lost-reply delivery) in
the existing SwiftPM venue, run by the native suite. They are NOT RUN on Linux.
`HomeInviteModelTests.admittedBusyReadinessRetainsDocument` also checks the real
periodic connected → busy/unknown → ready monitor, unchanged lifetime/webURL,
no session reopen/replay and genuine revocation teardown in the existing
HomeInviteModelTests venue.
Founder THR-387 seq136 (2026-11-24T00:25:44Z) raised PR #1839's allowance
to **14 total Mac builds**, combined across Jenkins and GitHub Actions unsigned
builds. The seq89/95 default of **6 builds per Mac PR** still applies to other
Mac PRs. Build only after independent review APPROVE at the exact head; never
merge Mac code not built at its exact final head.
The PR body records the current build ledger. No diagnostic-only run,
extra retry, new Jenkins job or required check is added.


### THR-379 slice 5c: foreground Mac client CLI

Use the CLI shipped inside the same app bundle (adjust the app location):

```sh
/Applications/HappyRanch.app/Contents/Resources/daemon/happyranch connection status
/Applications/HappyRanch.app/Contents/Resources/daemon/happyranch connection client --help
/Applications/HappyRanch.app/Contents/Resources/daemon/happyranch connection client accept-invite
/Applications/HappyRanch.app/Contents/Resources/daemon/happyranch connection client saved-computers
/Applications/HappyRanch.app/Contents/Resources/daemon/happyranch connection client connect-saved
/Applications/HappyRanch.app/Contents/Resources/daemon/happyranch connection client remove-saved
```

The frozen CLI execs the fixed sibling `Contents/MacOS/HappyRanch` with
`--connection-client <action>`. This foreground branch runs before SwiftUI or
AppDelegate startup and directly reuses ManagedHomeInviteSession and
LoginKeychainDeviceStore, including the existing helper, private profile lock,
normal unlock/consent UI and exact-executable ACL. No additional signing is
required. Source-only Python reports unavailable instead of searching for an app;
the packaged native binary also accepts the fixed internal grammar directly.
Mac host commands remain unavailable/deferred.

A controlling terminal is required before invite/selection work. Paste is hidden,
limited to 5500 UTF-8 bytes and 120 seconds. Terminal readiness uses Darwin
`select` with a 100 ms cancellation interval.
Echo is disabled before the hidden prompt and terminal mode is restored on exit.
The terminal displays the exact target; type `connect` to consent and optionally
`save` to save access in login Keychain.
The comparison phrase stays on the terminal for comparison with Linux Host.
No invite arguments, environment/file/stdin intake, clipboard read or secret
export exists. Saved connect/remove enumerates at most 32 choices, waits at most
120 seconds per input, defaults to Cancel and rereads the exact binding, trust,
profile and bearer after explicit target confirmation. Local removal uses the
existing native profile deletion, then exact Keychain delete/absence verification;
it never claims Host revocation. Denied, locked or changed executable identity is
reported through the existing closed storage outcomes, with no ACL repair or
plaintext fallback. Failed/declined saving has an explicit session-only warning.

Connections belong only to this invocation. `status` reports `notOwned` with an
unavailable observation. Separate `disconnect`, `cancel-attempt`, `retry`,
`retry-save` and `health` verbs return closed `unavailable/notOwned`, effect none.
Ctrl-C/SIGTERM in the owning invocation cancels/disconnects, preserves observed
save/deletion settlement and performs independently bounded session teardown.
Unconfirmed cleanup is `cleanupIncomplete`/unknown. Retry uses a new invocation
and fresh consent. Native `checkAccess(credential)` binds the existing device
authority and checks authenticated health without starting ClientBridge's listener;
subsequent checks run every five seconds until cancellation or denial. This is
`runtimeReachable`, never Connected or a claim that the RELEASE page loaded.
The terminal says “Runtime reachable.” / “运行时可连接。” and “Observing access;
Ctrl-C disconnects.” / “正在检查访问权限；按 Ctrl-C 断开连接。”, using NativeCopy
and the existing app language preference. No client runtime port/URL is created,
printed, saved or retained; this command does not open a browser runtime. GUI
native transport/join/health/cleanup still need ClientBridge, so the class and
its tests remain. JSON stdout contains
closed states/effects and generic saved-computer labels/opaque refs; no target,
invite, phrase, URL, bearer, fingerprint or diagnostics. Exit 0 means completed
read/action or cancellation, 1 a closed error, 2 invalid grammar without argument
echo. No GUI/other CLI session control or new IPC/service is provided.

Focused native tests: from `app/mac`, `swift test --filter ConnectionCLITests`.
They use `/usr/bin/script -q /dev/null` to create an isolated controlling PTY.
An embedded `/usr/bin/python3` observer opens `/dev/tty` with the production flags
and records actual `poll` ready/revents/errno before executing the adjacent built
`HappyRanchApp --connection-client accept-invite`. The cause case requires
`POLLNVAL`; a different native result is reported and fails that characterization.
The CLI regression sends a synthetic malformed invite through the PTY master
after the hidden prompt, requires `invalidInvite` instead of `unavailable`, and
rejects echoed or unexpected terminal output. It adds no production test entry.
Xcode's `/usr/bin/python3` and the SwiftPM-built product are required; missing
prerequisites fail. Additional direct-slave PTY cases cover echo/restoration,
editing (with CR/LF translation disabled), cancellation, deadline, Ctrl-D,
byte limits and UTF-8 through the approved internal descriptor/timeout seam.
Production still opens only `/dev/tty` with a 120-second deadline. Native tests
and fail-before/pass-after proof are NOT RUN on the Linux maker host;
reviewed-head QA uses the existing `app-scheme` venue described above.
The existing unsigned
`build-mac-app.yml` builds release app sources only and does not compile or run
Swift tests. Native terminal/signal behavior, Keychain consent/unsigned reopen,
helper integration and home/different-network acceptance remain NOT RUN.

### THR-379 slices 3b-2a/3b-2b: static Mac client bridge contract

The separate packaged Connection view asynchronously dispatches `bridge.hello`,
`client.status`, `client.savedComputers`, `client.health` and ordinary
`client.retrySave`, plus the 3b-2b consent-dependent commands below. Hello
advertises all ten v1 client capabilities in the managed lane; Mac host commands
are unavailable. Status, saved-computer lists, health and
subscriptions read existing native memory only: they never start discovery,
Keychain prompts, retries or a connection. Health observes the existing native
cadence, becomes stale after ten seconds, and never grants Connected. The
originating mutation remains native while health/recovery is observed.

Projections are hand-written. Saved-computer refs are opaque and bound to this
view's current native records; generic numbered labels (English/Chinese) expose
no endpoint, binding, home ID or fingerprint. **32 is a bridge-projection bound
only.** At most 32 known valid computers returns every computer in deterministic
native-ID order. Above 32, both `ClientSnapshot.computers` and
`savedComputers.computers` are null and hello limits `computers`; the known active
ref remains. Native custody/discovery is uncapped, partial valid discovery and
ordinary startup reconnect are unchanged. A stale/unresolvable ref refuses
`stateChanged` with effect none. Read/subscribe cannot refresh protected discovery.

The per-document ledger retains up to 64 mutation IDs/outcomes, including
archived cancellation replays, without eviction. It refuses same-ID/different-body
and admits one ordinary mutation and one native app-owned prompt without a queue.
The current attempt-cancellation record has a separate slot, exempt from ordinary
saturation/busy but never from confirmation; repeated Cancel shares that record
through storage and stopping. After settled Keep or sheet expiry, a new request
ID admits a fresh default-Keep confirmation for the same attempt only if archiving
the previous cancellation fits within the shared 64-entry bound. At saturation,
ordinary mutations and new cancellation IDs requiring archival refuse with
`busy`/`effect:none`/`recovery:refresh`; retained exact IDs still replay and body
conflicts still refuse. No entry is evicted. Closing the Connection window or
using the existing native app Disconnect remains available outside the journal. Retry
save invokes the existing non-replacement save path and awaits write/readback;
it does not delete or replace access after an identity/consent failure. Genuine
Keychain consent remains native. A 130-second transport deadline reports
unknown effect and keeps mutation ownership until native settlement. The app
prompt slot covers actual app-owned sheets, not an in-flight SecItem call.
Document loss fences bridge-owned work, retains observed storage outcomes and
discards stale delivery. Reads do not acquire ownership of existing sessions.

`client.stateChanged` starts with a full snapshot and coalesces native model
changes into increasing per-view sequences. The internal on/unsubscribe relay
starts/stops one native observation stream. Events use structured arguments to
`callAsyncJavaScript` in the admitted main frame/named world, with fresh native
generation and document checks; runtime content receives no bridge.

`client.acceptInvite` opens native secure paste, offline validation and a
separate captured-target/save confirmation. Clipboard access requires explicit
user paste; invites never enter JS. `client.connectSaved` resolves an opaque ref,
confirms native binding/CA details, then rereads exact trust/profile/bearer before
joining without an invite. `client.removeSaved` uses default-Cancel native
consent and staged native-state/Keychain deletion with verified absence; partial
removal remains removalIncomplete/unknown. The captured local session stops
before the custody reread, even if access is denied, cancelled, locked, changed
or missing. A failed reread authorizes no deletion and retains the exact target
for explicit Retry removal without stopping the settled session again.
`client.retry` confirms the retained removal target, eligible saved reconnect, fresh invite, or freshly delivered
replacement as applicable. Ordinary Retry save refuses identity replacement; its closed identityChanged
result offers an explicit Retry into native replacement consent. Failed deletion
cannot become a successful replacement. No spent invite is replayed.

`client.disconnect` retains saved access. `client.cancelAttempt` captures the
current attempt and admitted generation and opens a native window-modal
confirmation on Connection, default Keep, with captured-computer/local-only
wording. Only existing **app-owned** sheets are focused; their own Cancel is
used without stacking or queueing. **An OS-owned Keychain ACL/unlock dialog is
not app-observable.** The store returns final SecItem results only; no prompt
observation exists. The saving rule applies unconditionally during Keychain
write/readback: the app's cancellation confirmation stays reachable and explains
that storage cannot be interrupted. Any concurrent OS dialog is left alone;
its answer is a save outcome, never attempt cancellation. Confirmation invalidates
the token immediately and shows Stopping; teardown waits for the SecItem safe
point and retains observed save and incomplete/unknown cleanup outcomes. Only
confirmed teardown reports effect confirmed. Dismissal keeps the attempt with
effect none and releases only a still-current native loaded-UI gate.

The persistent, accessible native-chrome save warning over the runtime explains
that reopening may need a new invite. Its bilingual Retry save action opens the
packaged Connection view even after that view was closed; runtime content gets
no custody authority. Main uses its scoped app-scheme bridge. The first native
RELEASE UI load is a prerequisite; explicit owner-gated commit alone selects
the candidate and publishes Connected. Existing native screens remain until qualified
cutover. This source delivery and unsigned app build do not establish native
GUI/Keychain execution or cross-device acceptance. Focused Swift tests on an
authorized Mac: `swift test --package-path app/mac --filter 'ConnectionContractTests|HomeInviteModelTests'`.
They are NOT RUN on the Linux maker host and are not compiled by the unsigned
workflow.

### MAC-2a active/candidate selection

`HomeInviteModel` retains a selected session independently of the candidate's
attempt, transport, health, Keychain result and cancellation. Failure or Cancel
of a different-home candidate preserves a still-valid selected session and its
save warning. Selected/retiring home or profile identity cannot be started
again; saved reconnect to that identity refuses before creating another helper.
`ManagedJoinModel` stages candidate membership separately from its active
membership; the legacy in-process engine still has a global singleton fence.
Helper-backed `ClientBridge` ownership reserves both canonical profile path and
helper identity, while `HomeBridgeProcess` profile locks and teardown fencing
remain. A failed/unknown stop retains the reservation.

Main's SwiftUI identity is independent of target and attempt. Switch/disconnect
preserve the WKWebView, its loaded document and its owner registry. Native refuses
with `non_get_pending`, `owner_save_pending`, `owner_save_unknown` or
`owner_edits_pending` while those protections apply; missing owner evidence
fails closed. Admitted commit swaps target and generation synchronously, fails
old-generation transfers with an error (never clean EOF), and emits full status
with the real candidate. Cleanup settles separately: action results report
`unknown` until observed, or `incomplete` after failure; cleanup cannot roll
back selection or authorize duplicate identity. Active revocation keeps its exact
profile/Keychain erasure path without touching a concurrent candidate. Failed
revocation cleanup retains that owner for explicit Retry. Disconnect uses the same gate.
Removing selected saved access first uses that gate and waits for confirmed
cleanup before deleting profile state. The retained native form's Disconnect and
Remove controls use these same gates, display named refusals, and retain saved
identity when teardown is incomplete. Cancel remains candidate-only; confirmed
candidate cancellation reports confirmed local cleanup even with another owner
still connected. The native warning/Retry and savedAccess projection read the
selected owner's save result independently of candidate reset, success or Cancel.

Direct DIY pairing completion explicitly rebinds the stable Main through the
same owner/transfer admission; reconnect after disconnect installs the fresh
transport and generation without reloading the document. Local endpoint changes
also use this admission and update the local prompt URL. Ordinary health cadence
for the same endpoint is a no-op and cannot reselect a disconnected target.
No shared-web/protocol/schema, daemon credential, remote-allowlist, dependency
or auth change is included.

Dialog/menu/screenshot work is MAC-2b; Track B owns the web header. Quit/close/Relaunch gating remains MAC-4b.
MAC-4a implements language and committed startup selection as described above. Native tests use the existing SwiftPM targets; on an
authorized Mac after review: `swift test --package-path app/mac --filter 'HomeCandidateOwnershipTests|AppSchemeSwitchTests|ManagedOwnerFenceTests|ConnectionOwnershipStateTests|ManagedCandidateMembershipTests|HomeInviteModelTests'`.
No native execution or Mac/Jenkins build is authorized for the maker.

### THR-327 slice 5: home invite UI, saved reconnect and address recovery

First launch offers **Run HappyRanch on this Mac** and **Connect to another
computer**; the Daemon menu exposes the same role-switch wording. The CLIENT
form defaults to **Home invite**. Paste one invite and choose Connect, without
separate URL, key or pairing-code entry. The app validates it offline, displays
the control host and release runtime, joins through the isolated home helper,
pairs, shows the comparison phrase with **Waiting for approval on [computer]**,
then **Opening runtime** and **Ready to switch**. Compatible, non-busy health
and the first authorized release-document load permit readiness only.
**Connected** is published by explicit `client.commitSwitch`, after Main owner
and current-generation transfer admission. The
periodic access monitor repeats that readiness check. Network membership and
authorization alone cannot publish it. Existing DIY
Tailscale remains an explicit separate selection, never an error fallback. Custom-server
URL/key intake does not exist and is not planned; outside-home access uses a fixed
build-configured server (see [the spec](../../docs/specs/2026-11-16-one-click-remote-access.md#outside-home-access-fixed-operator-server)).
QR transfer remains deferred.

`HomeInviteModel` owns attempt IDs, native document generations, the actual
invite-expiry countdown and cancel fencing. Native load callbacks capture both
identities for the first document. Saved reconnect and later candidates reuse
that admitted Main document. A native confirmation hold defers readiness until
dismissal and a still-current authorized first load; direct Cancel in
the native attempt form needs no second confirmation. The static contract layer
above reuses these seams; 3b-2b supplies web-initiated confirmations. `ManagedHomeInviteSession`
uses the 5b helper and the existing managed peer-only bridge for every ceremony, health and product request. Native/helper
join has a 120-second bound, each ceremony request and opening navigation a
10-second bound, and approval cannot outlive the invite. Cancel forgets draft,
pairing material and handle; late results cannot reconnect. The explicit Saving
phase covers Keychain write/readback. Cancel fences progression immediately and
shows Stopping until that storage step settles, retaining its observed saved
access or save failure before local teardown; it cannot advance to Opening or
Connected. Failed or unknown teardown remains visible.
The native release-UI load observation is retained if it arrives during Retry
saving; readiness still waits for saving and any native confirmation to settle,
and selection still requires explicit commit.
The ten-second navigation deadline remains effective while Retry saving waits.
A failed join, including a helper TLS-close failure, reaches a closed failure
with Retry (#1563).
A spent join key is never retried. A retained same-trust unfinished membership,
or a saved computer, reopens with an empty key. An interrupted first enrollment
is checked explicitly without a key; if that check refuses, a fresh invite may
use its new key in a new profile after confirmed teardown. The old key/profile
is never repaired or replayed. Fresh pairing still needs Linux approval. #1564 Home-mode Start Connector is outside this path
and remains queued; this change does not reproduce or repair that crash.

After durable approval/delivery, the existing local login-Keychain store saves
the grant, exact home/control/node binding, CA/trust and native profile UUID in
one record. Discovery reads those protected records, with no plaintext index.
Valid computers remain available when another item is denied, obsolete or invalid;
closed per-item recovery messages remain visible. There is no service-wide 32-item
failure threshold. Each item still requires consent and exact ACL validation;
inaccessible items are retained, and fresh approval requires explicit consent.
There is no synchronized/shared item, CA installation, plaintext fallback or
signing prerequisite. Reads retain normal unlock/consent UI and the sole-current-
executable ACL validation from 5a. Changed executable identity/denial stays visible;
there is no silent ACL expansion or replacement. A fresh delivered grant may
replace an obsolete local item only after explicit consent. Failed saving offers
Retry while delivery remains in memory; process loss before saving needs a new
invite. Signed-release migration is still **REMAINING**, not automatic behavior.

One saved computer reconnects on ordinary reopen without an invite. Multiple
computers require selection. Disconnect keeps saved access. Remove saved computer
stops the session, removes only its owned private flat native profile under the
native flock, then deletes its exact Keychain item and verifies absence. Unknown,
unsafe or future nested layouts refuse visibly. Failed native deletion retains
the protected record for retry; failed Keychain deletion names that remaining
storage. Revocation observed through the closed connector code closes access
and runs local removal for the exact active credential/profile, including a
newly delivered credential whose save failed. Picker selection never chooses an
automatic deletion target. Failed removal retains that exact target for Retry;
new connection attempts wait for removal. Interrupting removal keeps a visible
Removal incomplete warning and Retry removal for that captured target. If the
dispatched deletion confirms erasure before cancellation settles, the current
cancellation owner reconciles that result without reconnecting. Local removal
never claims host revocation.

**Pairing wire reconciled against merged Linux** (`origin/main` at
`19c952c05502c1b091f8dc66e8acdd2f9a7de838`, PRs #1574/#1578): POST
`/pair/invite` sends only the raw UTF-8 base64url pair-secret text, with no JSON,
invite ID or identity header. HTTP 200 returns exactly `state: pending-approval`,
`completion_handle`, `comparison_phrase`, and an ISO-8601 aware `expires_at`
(with or without fractional seconds). POST `/pair/complete` sends only the raw
UTF-8 handle; HTTP 200 returns exactly `credential`. The helper reports actual
local tsnet Self StableID in its bounded private readiness frame; the Mac binds
the delivered bearer to it and the admitted home/control-plane profile. Linux
independently pins the HRID WhoIs identity, never a Mac-supplied identity header.
The runtime uses the existing `X-HappyRanch-Device-Credential` header, stripped
by Linux before forwarding. Home/connector identity is established by admitted
trust and peer transport, not invented response fields.

The merged completion route returns the same HTTP 403 `pairing_denied` before
approval, after rejection and after lost/spent delivery. Only that exact closed
response is polled with the same handle until the original expiry; no new
redemption occurs. Rejection/handle loss cannot be distinguished early; expiry
then requires a new invite. HTTP 403 `revocation_denied` or
`revocation_stream_closed` triggers exact active-grant cleanup (F4).
`daemon_unavailable` on 403/503 identifies the release/daemon failure category.
Unknown failures remain closed. Live interoperability is NOT RUN; no Linux
source or protocol was changed. Slice 3c must hash the exact pair-secret text
sent here and conform to section 6's pinned v2 wire literals.

**Same-CA address recovery (Go v2, leg 5f).** The canonical control URL is
`https://control.happyranch.invalid:28443`; an optional root slash normalizes away
(F2). The CA/fingerprint, home/control-plane IDs and saved node distinguish homes,
never the shared DNS alias. A refreshed v2 invite supplies a new RFC1918 `dialIP`
for the same home/CA; recovery uses an empty join key and discards the new invite's
unused enrollment/pair material. Linux owns its expiry/cleanup. The runtime
`home_endpoint` keeps its existing tailnet host:443 meaning.

The dedicated helper validates protected v2 bindings and the consumed marker under
the native flock, then uses existing membership through the fresh forwarder. It
checks tsnet Self StableID and the saved grant on the fixed connector
`/api/v1/health` route through peer-only dialing. Only HTTP 200 permits an atomic,
fsynced `profile.json` replacement of `dialIP`/`previousDialIP`. Canonical URL,
protected IDs/CA fingerprint, version, hostname/profile UUID, stable node,
`tailscaled.state` and the v2 consumed-marker bytes stay unchanged. There is no
marker migration. Failed replacement retains the old committed metadata; an
unknown pending writer refuses a later write. An exact committed old/new/node
receipt supports retry after a failed Keychain update, with another live grant
check. Replayed metadata, changed home/CA/node, redirects and invalid grants refuse.

Saved v1 IP profiles (including the original unversioned format) return the closed
`-21` / `home_reapproval_required` outcome: obtain a new v2 invite and Linux
approval in a new profile. Never rewrite a v1 marker/profile into v2 or repin from
the DNS alias. Ordinary v2 restart and same-CA leaf renewal at the same address
need no invite. Address/home changes require a new dedicated process, flushing
old connections/resolver caches and creating a new issuer and owned in-memory
dialer.

Swift now sends the exact v2 frame below and saves version 2 plus `dialIP`
in the protected Keychain trust record. Same-CA recovery changes only `dialIP`
in that record; canonical URL, IDs, CA, bearer, node, profile UUID and ACL stay
bound. Old/unversioned saved trust decodes to the closed **New invite and approval
required** result. The service name remains unchanged to discover/report those
items; no v1 binding or consumed marker is converted. The helper's `-21` has the
same visible result. CA changes still say **Home identity changed — approve again**.

### THR-327 slice 5g: v2 invite and saved trust

`RemoteInvite.parse(_:now:)` accepts only `hrinvite2:` plus strict bounded JSON
under [section 6](../../docs/specs/2026-11-16-one-click-remote-access.md).
The exact top-level keys are `v`, `mode`, `control_url`, `control_plane_id`,
`control_tls`, `home_endpoint`, `home_id`, `connector_id`, `invite_id`, `join_key`,
`pair_secret`, `issued_at`, `expires_at`; `v` must be 2. Home control URL is exactly
`https://control.happyranch.invalid:28443`, with only an optional trailing slash
normalized away. Other names, IP URLs, userinfo/query/fragment/paths refuse.
`control_tls` local trust is exactly `{kind: local_ca, ca_der, sha256, dial_ip}`;
RFC1918 canonical dotted IPv4 `dial_ip` is a separate upstream address.
`home_endpoint` remains the tailnet runtime on 443. The trust display names the
control host, dial IP, home/control-plane identity and release runtime.

The parser refuses >4096 decoded or >5500 encoded UTF-8 bytes including prefix,
never truncates, and refuses duplicate/missing/unknown keys, noncanonical encoding,
wrong types/versions, mode/trust mismatches, malformed/non-CA/expired DER,
fingerprint mismatch and invalid invite times. `hrinvite1:` requires new invite
and approval. System-trust envelopes and non-home modes refuse with a closed unsupported result;
there is no URL/key intake UI. Display/debug/mirror and diagnostics redact v1/v2
invites and secrets. Swift/Data copies cannot promise cryptographic erasure.

**Normative issuer contract for slice 3c.** The [v2 wire literals (pinned)
table in section 6](../../docs/specs/2026-11-16-one-click-remote-access.md#v2-wire-literals-pinned)
adopts the implemented representations. Slice 3c MUST conform; issuer/parser
round-trip fixtures are the shared contract. `RemoteInviteTests` owns the Mac
round-trip fixture and strict refusal cases, including padded envelopes, wrong
union discriminators, float/string times and uppercase fingerprints.
`TestHomeTransportAdmission/uppercase-fingerprint` independently checks the Go
transport boundary. The helper's private launch frame is a separate protocol;
its CA bytes use Go/Swift JSON Data encoding, not the invite's base64url spelling.
CA SAN is not needed; B verifies the **server leaf's fixed DNS SAN**. The issuer
must floor fractional deadlines so no response extends the envelope deadline.
Known limitation: metadata-only recovery cannot observe invalidation of an
unredeemed old invite. Slice 3c is not built yet; live issuer interoperability
remains NOT RUN.

`SavedDeviceCredentialStore` separates custody from UI/network work.
`LoginKeychainDeviceStore` uses a separate local login-Keychain generic password,
non-synchronizing, without an access group or plaintext fallback. Its service
and length-delimited hashed account bind home/control-plane/stable-node identity.
The record includes endpoint, CA DER/fingerprint and delivered bearer together.
At creation, `SecAccessCreate` restricts access to the current executable as the
sole trusted application via `kSecAttrAccess`. Reads allow normal consent UI,
then inspect the decrypt ACL, executable identity and exact saved trust binding.
No ACL update, item replacement or CA trust-store installation occurs. A duplicate
save only reads/verifies the same record/bearer; it never overwrites it.
Deletion is exact and absence is checked; failure remains visible.

`SavedAccessModel.saveAfterDelivery` must be called only after durable Linux
approval and credential delivery. Save failure retains the in-memory grant for
Retry; process loss needs a new invite. Not-found, cancellation, denial, locked
Keychain, identity/ACL mismatch and removal failure remain distinct closed
outcomes. Custody state never implies runtime access or Connected.
Explicit replacement consent and same-CA address migration are integrated as
described above. Signed-release migration remains a separate release acceptance
item; unsigned access has no signing prerequisite. No automatic CA migration or
storage downgrade exists.

The dedicated process receives validated v2 CA/profile/dial-IP data and applies
B to `/key` and DERP while retaining Noise authentication. Source-level Linux
wire reconciliation is complete; native execution and live interop remain unverified.

On an authorized macOS host, the existing XCTest venue is:
`swift test --package-path app/mac --filter 'RemoteInviteTests|SavedDeviceAccessTests|HomeInviteProtocolTests|HomeBridgeProcessTests|HomeInviteModelTests'`.
The maker Linux host has no Swift/macOS Security framework: tests, failure/pass
mutation proof and unsigned Keychain quit/reopen acceptance are **NOT RUN**.
`build-mac-app.yml` can compile an independently reviewed exact SHA/tree but does
not run Swift tests; `ci.yml` is lint-only and `managed-m4.yml` tests the C ABI,
not Swift. Mac-mini unsigned artifact acceptance belongs to slice 6.

Xcode 16 / Swift 6 and a macOS build host are required. From `app/mac`, use
`swift build` and `swift run HappyRanchApp`. Existing development weak tsnet
stubs remain available when no Go archive exists. When the freshly built
archive exists, CTsnet exposes the unchanged header without compiling stubs;
Darwin `-force_load` selects that exact archive with separate path arguments,
including paths with spaces. Darwin `-u` roots each unchanged ABI export against
SwiftPM release dead stripping. Retained native sources can inspect ABI exports; the simplified shipping build
uses basic bundle checks. Native tests remain separate from automated lint/static
merge checks.

## THR-327 slices 5e/5f: strict home-only transport and startup

`tsnet-bridge/home_transport.go` implements the Client-only control/DERP
transport without an OS CONNECT listener. `newHomeTransport` validates exactly
one current CA DER/fingerprint and an RFC1918 IPv4, and creates an in-memory
ephemeral CA and fixed `control.happyranch.invalid` DNS leaf. `LocalCA` returns
only public issuer DER for the dedicated helper's isolated fallback pool.
The caller must call `Close`; it cancels setup, closes both sides of all owned
streams, waits for handlers and releases key references. Keys are never
serialized, installed or logged.

The owned `proxy.Dialer`/`proxy.ContextDialer` accepts only TCP/TCP4 to the exact
home name or admitted IP on 443/28443; both map to literal `dial_ip:28443`.
Other destinations, networks and port 80 refuse without invoking the supplied
forwarding dialer or cancelling the permitted HTTPS fallback. Concurrent streams
are capped at 128 and setup at 10 seconds. An explicit outer TLS pool contains
only the admitted home CA. Standard verification checks the fixed DNS name,
validity and server-auth purpose before returning any connection or application
byte. Only then does an inner `net.Pipe` TLS server present the process-local
leaf. The relay preserves arbitrary upgrade/Noise/DERP bytes and TLS half-close.
There is no public-root, redirect or direct retry path in this transport.

`home_helper.go` now wires this transport only in the dedicated executable.
Startup validates the bounded exact v2 frame and CA/pin/dial IP, then creates
the ephemeral issuer. It sets owned `GODEBUG=x509usefallbackroots=1`
**before** the single `x509.SetFallbackRoots` call with only that local issuer.
It clears inherited upper/lowercase proxy, trust and debug overrides, then sets
a private `ALL_PROXY=happyranch-home://owned` selection after registering the
owned x/net dialer, before proxy environment caches initialize. HTTP(S) proxy
variables and upper/lower bypass variants stay absent. Before tsnet starts,
startup requires netns to return that exact owned wrapper and rejects effective
standard HTTP or Tailscale HTTP/system proxy selection, stale caches and bypass
wrappers. Local HTTP/HTTPS selector probes include a NUL-only host, which cannot
match per-host `NO_PROXY` entries in the pinned matchers: environment values
cannot contain NUL and successful IDNA normalization cannot produce it. Only
global `*` can mask it, disabling all environment proxy destinations. These
selector calls send no network request. Accepted selector configs
stay cached for the process lifetime, including across link-change invalidation.
Darwin has no system-proxy hook in this pin. Linux uses its immutable distro
cache; the Client helper refuses Synology before roots/engine startup because
its dynamic `/etc/proxy.conf` hook has no exported disabling API. Other helper
platforms also refuse. Thus engine DERP cannot select an ambient proxy before
netns or bypass the owned outer verifier later. Registered upstream debug caches
are reset too. A nonempty inherited
`SSLKEYLOGFILE` refuses before roots
or clients: pinned tlsdial caches it at package init, so clearing it later would
not revoke key logging. No keylog file is opened. The immutable process resolver
and `dnscache.Get().Forward` answer only the fixed home name with admitted IPv4,
return empty AAAA and refuse other names through in-memory pipes. No host DNS
configuration or resolver socket changes. Only then is tsnet started with
the canonical URL. The C archive installs none of these globals.

Upstream dial/verifier failure, parent EOF, shutdown or cancellation closes
tsnet admission, exported streams and the transport and its owned streams. The
inherited runtime pipe also seals and closes its logical streams and their peer ends. Keys are released after TLS handlers exit. Local issuer expiry
(24 hours) cancels this owner, requiring a fresh dedicated process; no expired
issuer or direct/public fallback remains admitted. One home per process; a
second initialization refuses and each start uses a new issuer. Caller
cancellation closes only its speculative stream and retains the admitted owner.
The transport needs no root, signing, entitlement or trust-store installation.
Real pinned controlclient `/key`/Noise and DERP region clients run through these
dialer/root/resolver APIs against synthetic loopback upstreams on Linux. Full tsnet
netmap/startup and native unsigned Darwin, save/reopen/rebuild and sequential-home
acceptance remain **NOT RUN**, not inferred from these checks.

Socket tests use synthetic CAs and owned loopback upstream fakes, checking the
constructor's fixed RFC1918:28443 target independently before test-side endpoint
isolation. Matching-name and wildcard public-equivalent chains independently
verify in a separate synthetic public pool and are refused by the home verifier.
No real public-CA private keys or production test hooks are used.

```sh
cd app/mac/tsnet-bridge
GOTOOLCHAIN=go1.23.12 CGO_ENABLED=0 GOFLAGS=-mod=readonly GOWORK=off go test -count=1 home_transport.go home_transport_test.go
GOTOOLCHAIN=go1.23.12 CGO_ENABLED=1 GOFLAGS=-mod=readonly GOWORK=off go test -count=1 ./...
GOTOOLCHAIN=go1.23.12 CGO_ENABLED=1 GOFLAGS=-mod=readonly GOWORK=off go vet ./...
```

Before full-module bridge checks, prepare its client-only Tailscale replacement
with `python3 -I third_party/prepare_tailscale.py` from the bridge directory.
The shipping Mac and Linux build scripts do this automatically. See the
[pin, provenance and qualification procedure](tsnet-bridge/third_party/README.md).

The module declares Go 1.23.1; the existing documented verification pin is
Go 1.23.12. The pure-Go helper and C archive share engine state and shutdown;
the exported C wrappers retain their ABI. Darwin arm64
`CGO_ENABLED=0 go build ./...` checks the helper production sources. For
cross-platform vet, pass the production GoFiles selected by `go list` to
`go vet`; the full test package includes C-ABI tests requiring native cgo.
The self-contained transport source and test also run directly with cgo disabled.
Swift build/XCTest and actual unsigned Mac transport acceptance are NOT RUN on
this Linux host. No hosted Mac/managed-m4 build is dispatched.

## THR-327 slice 5b: isolated home trust process

`build-app.sh` builds `Contents/Helpers/happyranch-home-bridge` from the existing
`tsnet-bridge` Go module, alongside its C archive. Only the separate executable's
fixed `--home-bridge-v2` mode installs fallback roots; the archive never runs
`main`. No dependency, entitlement, CA installation, public-root mode or URL/key
intake is added. Optional signing inventories include the helper; signing is
not needed for this milestone.

The HRP1 launch frame carries exact v2 trust JSON (1..16384 bytes).
Required keys: `version` (2), `caDER` (standard JSON base64 bytes), `fingerprint`,
`dialIP`, `homeID`, `controlPlaneID`, `controlURL`, `hostname`, `stateDirectory`,
`joinKey` (empty for saved membership), `target`. Optional `recovery`
contains exactly `previousDialIP`, `stableNodeID`, `bearer`. Unknown/duplicate,
case-aliased, missing/null or extra trust fields, trailing JSON, IP control URLs
and v1 frames refuse. The control URL accepts only the fixed DNS URL above,
with its optional trailing slash. No secret enters argv/env or an IPC file.
EOF/cancellation ends the helper. Changed trust stops/reaps it before replacement;
uncertain stop retains ownership. `HomeBridgeProcess` sends that exact frame
with fixed argv `--home-bridge-v2` and an empty child environment; no inherited
proxy, SSL/trust, keylog or GODEBUG setting enters Go package initialization.
Go creates its own derived settings before clients/roots. HRP1 uses a 16-byte
header: magic/version `HRP1`, one closed type byte, three zero reserved bytes,
big-endian uint32 stream ID and payload length. Types are launch=1, ready=2,
state=3, open=4, data=5, credit=6, close=7. Launch/ready/state use ID zero;
runtime IDs are positive, odd, increasing and never reused. Unknown versions,
types, flags, malformed lengths and mixed adapter/helper versions refuse without
fallback. Ready contains a signed big-endian int32 result plus the authenticated
Self StableID on success (1..256 ASCII non-space bytes); readiness is not approval.

Both parent pipes remain inherited and private for the entire session. One
reader demultiplexes all output and a serialized writer preserves frames. At most
32 streams open only the immutable launch target on 443; OPEN carries a 1..10000 ms
dial deadline, never another address. Its response carries a signed result.
Each direction starts with 64 KiB credit; DATA is at most 16 KiB and CREDIT is a
positive uint32 replenished only after consumption. CLOSE carries a signed result
and closes that stream independently; a nonzero result is a transport failure,
not successful response EOF. A full downstream window has a 30-second
grace; quiet SSE with credit remains healthy. Remote writes/output writes have
10-second bounds. The existing managed peer pin is revalidated before forwarding
bytes in either direction and every two seconds while quiet. EOF, signal or owner
failure closes admission and every remote stream. No filesystem runtime socket,
TCP listener, target dial endpoint, or listener fallback is created.

Native HTTP request bodies are capped at 64 MiB; non-SSE response bodies at
128 MiB. Headers and HTTP framing remain bounded; SSE is delivered incrementally
under the existing lifetime deadline and per-stream credit window.

`ClientBridge.joinManagedNetwork` / `resumeManagedNetwork` select the process
only when passed both `homeTrust` and `helper`; inconsistent selection refuses.
Pairing, HTTP and incremental SSE use this helper through the existing AppScheme
transport. WebSocket upgrades remain denied. Monotonic logical handles prevent
stale IDs from referring to new streams. Stop closes streams and confirms
process exit before releasing the profile. Readiness never means Connected.

The slice-5 UI now uses v2 invites/saved records through this seam.
Go leg 5f implements the same-CA, same-node, saved-grant metadata recovery above;
protected marker conflicts still refuse. Signed credential migration
and native acceptance remain separate.

Supported commands with the existing readonly Go graph:

```sh
cd app/mac/tsnet-bridge
GOTOOLCHAIN=local go build -mod=readonly -o /tmp/happyranch-home-bridge .
GOTOOLCHAIN=local go test -mod=readonly -v ./...
GOTOOLCHAIN=local go vet -mod=readonly ./...
```

The new Go tests drive actual upstream controlclient `/key`/Noise registration
and a separate embedded DERP server using synthetic TLS certificates. Startup
subprocesses prove exactly-once roots before engine admission and reject empty,
multiple, invalid, non-CA, expired and pin-mismatched input. Synthetic secret
canaries stay out of output. The PR records intended-failure/restored-pass
proof. Launcher tests use the existing fake process controller. Swift build and
XCTest are NOT RUN on this Linux host; the existing exact-reviewed-SHA/tree
packaging workflow compiles Swift without XCTest, while ci.yml and managed-m4
provide no Swift test job. Actual unsigned Mac/Keychain acceptance remains
NOT RUN, owed to slice 6/native qualification: unsigned bootstrap/DERP matrix,
save/quit/reopen, rebuilt executable identity, address refresh, two sequential
homes, signed migration and packaged acceptance. Linux transport checks do not
establish any of those gates. No live Headscale or Mac-mini operation is authorized.

## Daemon child environment

The bundled and development launchers request mode `0700` when creating
the selected daemon home before launch. A diagnostics export can be the
first writer, including after a failed preflight. It uses the home captured
when the collector was initialized, which may differ from the later launch
selection. Only the new home leaf requests private permissions. Existing
directories retain their ownership and mode.

Both bundled and development launches use `EnvironmentSanitizer` to pass through
only inherited `PATH`, `HOME`, `USER`, `LOGNAME`, and optional `HAPPYRANCH_WEB_DIST`,
and to set `HAPPYRANCH_DAEMON_HOME` explicitly. Agent CLIs such as Claude need
`USER`/`LOGNAME` for macOS Keychain credential lookup; absent values are never
synthesized. Other inherited `HAPPYRANCH_*` overrides and arbitrary secrets are
stripped. The bundled launcher explicitly sets its web distribution path and
ephemeral daemon port after sanitization. See the
[spawn-environment invariant](../../docs/agent-guides/agent-executors-and-permissions.md#spawn-environment-invariant-and-worktree-isolation).

## Managed daemon Stop and health

Stop sends TERM to the app's current managed child, waits up to sixty seconds,
then sends KILL if it is still running and waits up to two more seconds. The
waits use elapsed monotonic time. Diagnostics record the observed exit status
and actual uncaught signal, including an exit during the TERM grace. A signal
request alone never counts as an exit. If the child remains running, the app
reports Stop incomplete (including a native KILL error when present), retains
the handle and keeps Start disabled. A pending Restart waits for the real exit
callback. External daemons are not signaled through this managed-child path.

Quit cancels any pending Restart before exit callbacks can run during teardown,
so an exiting child cannot launch a replacement. It attempts the same bounded
TERM/KILL teardown for any live child the app owns, including one still stopping
after an earlier incomplete Stop or a refused HOME to CLIENT switch. If the
same owned handle has exited, Quit synchronously settles the supervisor and
records its actual exit code and signal before returning; it does not depend
on a queued MainActor callback running before app termination. Exit settlement
is consumed once per launch, so a later callback cannot settle it again or
restart it. The callback can still record captured output. If the
child survives again, the outcome remains
Stop incomplete and ownership is retained; Quit never fabricates an exit.
External daemons remain untouched.

The Stop/Quit/Restart Swift Testing suites apply a two-minute limit per test
case (including each dev/bundled invocation). Fake children which deliberately
survive TERM/KILL use injected 0.01s/0.01s grace; shipping defaults remain 60s/2s,
and the real TERM-ignoring-child test retains the production grace and SIGKILL
assertions. The Quit-during-Restart test proves synchronous Quit settlement,
then awaits an actor job instead of pumping a nested run loop for a queued
MainActor settlement. Swift Testing cancellation is cooperative: these traits
name overruns but cannot preempt an unreturning native synchronous call.
The CLI entry point likewise awaits its MainActor operation and keeps the
existing signal cancellation sources alive until that operation finishes.

Switching from HOME to CLIENT stops the managed child before changing the role.
If it survives, the switch is refused: the effective and saved role stay HOME,
the live handle stays owned, the state stays stopping, Start stays disabled,
and the Stop incomplete diagnostic remains visible. This also applies when
an earlier Stop already left the child alive; that switch attempt preserves
the existing diagnostic without sending signals again. Retry the role switch
after the child has exited.

Startup retains 30 health attempts at 0.5-second intervals (HTTP requests may
each take up to five seconds). After reaching running, checks continue five
seconds after each completed attempt, including while unhealthy. One failed
check or unavailable port file marks a running daemon unhealthy; a successful
check restores running. Stopping, process exit, or a replacement handle ends
the old monitor; an HTTP response arriving after Stop cannot revive it.

The manual native `supervisor` probe discovers developer directory, macOS SDK,
Swift path and Swift >=6 first. Missing tooling produces UNAVAILABLE rows and
nonzero `toolchain unavailable`, without a build/test attempt. It runs focused
`swift test` for `AppDelegateStopHonestyTests|ManagedHealthPollingTests|ManagedClientBridgeTests|EnrollmentKeyStoreTests|ManagedJoinTests|ManagedMembershipRevocationTests`, then
repeats the scripted TERM-ignoring disposable-child test with `--skip-build`.
HOME, temporary files, SwiftPM scratch/cache/config/security paths, compiler
module caches and products stay in build scratch. Release/no-debug compilation
reduces debug product size; the existing 32 MiB/file cap is never raised.
Before testing, the probe creates and unlocks a disposable login Keychain at
scratch HOME's `Library/Keychains/login.keychain-db` and disables its timeout.
Its random per-run password travels through `security -i` stdin, outside argv
and retained output. Cleanup deletes that exact Keychain before removing scratch,
including on test failure. Read-only search-list/default-keychain observations
use the OS account's real HOME (without CFFIXED_USER_HOME) before and after,
because Jenkins already redirects its inherited HOME. Each read records its exit
code, normalized stdout and fixed stderr category; an empty search list and the
known missing-default-keychain response are valid baselines. Unavailable reads
or unexpected errors abort before fixture creation. The AFTER comparison is
registered before creation and runs on failure too; only exact equality of both
observations produces unchanged-preference PASS rows. Any difference fails the probe.
The probe never sets the user's search list, default or login preference.
`probe.json` retains named terminal test/suite lines up to 16 KiB (with an
explicit truncation flag), alongside full-output byte counts, SHA-256 and tails.
The full Swift suite, GUI integration and frozen-app acceptance are separate
and are not proven by this focused source suite.

## Internal candidate build

Use a clean independently reviewed full commit/tree, an arm64 Mac, Xcode16 /
Swift6, bootstrap Python3.12–3.14, uv, Node24/npm and Go1.23.12 as pinned by the
existing workflow. Version/build1.0.1 and minimumOS14.0 are declarations; actual
Mac14 installation remains unproven. This unsigned internal candidate grants no
signing, notarization, public upload/download or release approval.

### Installing an unsigned internal candidate

For an unsigned internal candidate copied/downloaded onto a Mac that macOS refuses
to open because it is quarantined and unsigned, run after copying it to Applications:

```sh
xattr -dr com.apple.quarantine /Applications/HappyRanch.app
```

This does not apply to signed and notarized builds: those must open normally.
Never strip quarantine from a signed/notarized final ZIP or app, or during the
quarantined-download acceptance case. The signing agent's hard rules remain unchanged.

The existing workflow interface is unchanged:

```sh
python3 app/mac/scripts/prepare_web_originals.py --source /clean/source --destination /owned/private/new-originals
bash app/mac/scripts/build-app.sh --version 1.0.1 --build 1.0.1 \
  --source-sha FULL_COMMIT --source-tree FULL_TREE --arch arm64 \
  --web-tool-originals /owned/private/new-originals --output-dir /owned/private/new-output
```

The output must be absent, disjoint from source, with an existing uid-owned
mode0700 parent and no symlink ancestry. Source SHA/tree/cleanliness is checked
before build effects and before final success. The wrapper exports that commit,
uses invocation-local Go/npm/Swift/temp caches, and builds Go c-archive, frozen
daemon+CLI, Vite web and Swift app with ordinary tools. Iconutil produces the
app icon. Runtime skill/catalog resources and their originals remain bundled.

Sparkle **2.10.1** is a direct binary dependency of the HappyRanchApp library,
linked into the HappyRanchApp executable product through HappyRanchLauncher. The
official `Sparkle-for-Swift-Package-Manager.zip` is pinned in `Package.swift`
with SHA256 `4c2e48a3e50ebcc2c88a58a4c7264a1a99c3c31857ce754357afb9cdb323022a`;
SwiftPM checks the download. No git package dependency or `Package.resolved`
is needed. This release includes the fixes for the published advisories
through 2.9.6 and supports our macOS14 minimum.

The build copies Sparkle.framework into `Contents/Frameworks` with `ditto`,
preserving the pinned relative links, then removes `Versions/B/XPCServices`
and its top-level alias (both Installer.xpc and Downloader.xpc are unused in
this non-sandboxed app). The executable at `Contents/MacOS/HappyRanch` uses
`@executable_path/../Frameworks` to locate that sibling directory. Exactly eight
framework links are allowed: `Versions/Current -> B` and `Sparkle`, `Resources`,
`Headers`, `PrivateHeaders`, `Modules`, `Autoupdate`, `Updater.app` each pointing
to `Versions/Current/<name>`. Other app/archive links are refused.

The app constructs an updater with `startingUpdater: false` and starts it only
when the bundle has a canonical base64 `SUPublicEDKey` of exactly 32 bytes.
Optional `--sparkle-public-key PUBLIC_KEY` is validated before building. With
a key the build writes `SUEnableAutomaticChecks=true` and
`SUAutomaticallyUpdate=true` as the defaults for automatic checks/downloads;
without one the key is omitted and both settings stay false. The fixed feed is
`https://app.happyranch.ai/mac/appcast.xml`. A missing/invalid key leaves
Check for Updates disabled and records the reason in Diagnostics → Updates.
No private key is generated or handled. The notice manifest includes
`swift:Sparkle` and the release's complete LICENSE with all four external licences.

**Update disclosure and opt-out:** open **HappyRanch → Update Settings…**
(Chinese: **更新设置…**), beside **Check for Updates…** in the app menu.
This uses the existing native menu/dialog pattern and remains available before
a local or remote runtime connects. The English and Chinese dialog explains
the feed request and provides **Automatically check for updates** with Save
and Cancel. Turning it off sets Sparkle's `automaticallyDownloadsUpdates=false`
before `automaticallyChecksForUpdates=false`; Sparkle persists both in the app's
user defaults. It affects future automatic checks/downloads; an in-progress
or already downloaded update may still complete. Turning it back on enables
checks and downloads. Saving an unchanged checkbox or cancelling preserves
existing preferences, including an independently disabled download preference.
Startup does not overwrite the user's check/download choices. Manual
**Check for Updates…** remains available when the updater is configured and ready.
Builds without a valid update public key show the disclosure with the checkbox
disabled and an explanation.

With our pinned **Sparkle 2.10.1** configuration, the HTTPS feed request exposes
the client's public IP address to `app.happyranch.ai`. Its default `User-Agent`
is `HappyRanch/<CFBundleShortVersionString> Sparkle/2.10.1` (the name comes from
the app bundle). It also sets `Accept: application/rss+xml,*/*;q=0.1`.
Contrary to the initial audit assumption, Sparkle does **not** explicitly add
the macOS version to this request. Optional system-profile sending is off by
default and is explicitly kept off through `sendsSystemProfile=false` before
starting our updater. No custom feed parameters, HTTP headers or User-Agent
are configured. The feed URL has no profiling query parameters; macOS version,
hardware details and preferred language are not added as a Sparkle system profile.
This describes Sparkle's application-level request, not a packet capture or
a claim about additional platform HTTP/TLS metadata.

Confirmed against the 2.10.1 source:
[User-Agent construction](https://github.com/sparkle-project/Sparkle/blob/2.10.1/Sparkle/SPUUserAgent%2BPrivate.m),
[feed parameters](https://github.com/sparkle-project/Sparkle/blob/2.10.1/Sparkle/SPUUpdater.m),
[request headers](https://github.com/sparkle-project/Sparkle/blob/2.10.1/Sparkle/SUAppcastDriver.m),
[profile/defaults and preference setter behavior](https://github.com/sparkle-project/Sparkle/blob/2.10.1/Sparkle/SPUUpdaterSettings.m),
and [supported persisted updater properties](https://github.com/sparkle-project/Sparkle/blob/2.10.1/Sparkle/SPUUpdater.h).

Every Sparkle relaunch request, including its scheduled/impatient prompt,
is postponed through `SPUUpdaterDelegate`. The pure `UpdateGate` policy lives
in HappyRanchSupervisor. For a live owned daemon it reads the public loopback
`GET /api/v1/health` field `update_busy` (see the [API contract](../../docs/agent-guides/web-and-cli.md#update-readiness-health-field)).
Additive `api_contract` and `release` fields are ignored by the existing decoder;
current frozen Mac builds use the `"unreleased"` identity fallback
([health metadata](../../docs/agent-guides/web-and-cli.md#host-compatibility-health-metadata)).
The old `host_sessions.admission.active` gauge measures attempt capacity;
it does not cover durable jobs or logical invocations during retry backoff.
The new observation includes those producers and retained running job rows.
Missing/invalid data, an older daemon without the field, HTTP failures,
timeouts, unreadable port files or any unavailable producer mean BUSY.
Requests stay on loopback; redirects are refused.

| Condition or choice | Result |
| --- | --- |
| Owned daemon, idle snapshot | Ask “Restart HappyRanch to install the update?” with Cancel (Return default) / Restart now; never stop automatically |
| Owned daemon, busy | Cancel (Return default) / Update when they finish / Update now and stop them |
| Update when they finish | Re-read every five seconds; when idle, show the restart confirmation and wait for a new click |
| Restart now | Fresh re-read immediately before stop; busy/unknown returns to the busy prompt |
| Update now and stop them | Fresh known status; explicit consent permits stopping busy work |
| Unknown work status | Hold; immediate update disabled; wait/retry or Later only |
| Either authorized stop | After native consent, request the web all-owner gate; synchronously recheck its matching receipt, ACK, then TERM/KILL and confirm same-child exit before one Sparkle release |
| Later | Hold without polling; Install Downloaded Update in the app menu resumes the gate |
| Stop incomplete | Never release; retain old app and app-lifetime outcome custody. A later exit, empty summary or resume is not permission to replay installation |
| Truly unowned/external daemon | No signals; release only after the matching web lifecycle gate and final recheck. Selection/CLIENT role does not negate ownership of a local child |
| Plain Quit | Existing owned-daemon stop/exit path; Sparkle installs after app exit, without a relaunch-block call |

The confirmation explicitly warns that work starting before the stop will be
interrupted. The read-only observation is not an admission lock: a residual
click-to-TERM window remains, covered by that explicit consent. No drain or
admission-close route is added. Controlled Quit/Main close now stay open if bounded owned-child teardown is incomplete; Sparkle is not released. `applicationWillTerminate` retains the synchronous bounded retry for forced platform termination. A forced OS/process exit is outside the controlled gate guarantee.

Check for Updates is user-initiated. Pending relaunches disable that action;
Install Downloaded Update lets the user revisit Later. Updater startup/abort and
download errors are retained in a bounded, redacted Diagnostics → Updates log
and its JSON export. A released update grants only one platform termination
callback; updater abort/installer error revokes any unused grant. A later Quit
requires fresh native consent and the current Main owner gate, including new
dirty drafts and pending/unknown saves. Ordinary Quit grants admission only
during its synchronous platform delivery; a returned delivery retains no grant.
Background errors produce no app-owned alert. The first
launch from Downloads, `/Volumes`, a read-only volume or AppTranslocation shows
one notice asking the user to move the app to Applications and reopen it.

On an authorized Mac at the exact PR head, run:

```sh
swift test --package-path app/mac --filter 'UpdateGateTests|UpdateConfigurationTests'
```

Linux has no Swift/macOS toolchain: those tests and their old-behavior RED proof
are **NOT RUN** here. The existing `happyranch-mac-native-probe` `packaged` suite
runs `build-app.sh` (which uses `swift build`), installs/launches/drives the app
and collects process evidence. After numbered steps 1–7 pass and the daemon has
stopped, it also runs the command above, using the supervisor's existing
toolchain discovery and private SwiftPM/cache/environment helpers. This required
result lives at `probe.json.packaged.update_tests`; numbered steps 1–8 and the
outer EXIT receipt stay unchanged. A test failure preserves packaged step and
build evidence but makes the suite fail. The test command has at most 600 seconds
within a shared 4800-second suite deadline, 1 MiB combined output, a 2 KiB tail,
SHA-256/byte count and bounded named test results. It requires exit 0, a nonzero
test run and at least one executed-and-passed child in each actual suite type
(`--verbose` exposes their identities; `--no-parallel` preserves child ownership
between suite start/end lines). Skipped, cancelled or failed test/suite results
fail acceptance, for Swift Testing and XCTest alike. Timeout, output overflow,
missing results or unavailable tooling fail; interrupted output is explicitly unavailable, never a test pass.
HOME, temporary files, SwiftPM paths and compiler caches stay under job scratch;
the job's existing 90-minute / 256 MiB-file envelope is unchanged. Its separate
`supervisor` suite retains its existing filter. No job configuration is changed.
The manager owns the budgeted native run and signed update proof.

The PR3 signing package accepts this Sparkle build using an owner-supplied,
strictly validated public pin file (version, build, unsigned ZIP size/hash, member
layout, source commit/tree and `SUPublicEDKey`). Both versions retain the current
builder’s three-component format. It signs Autoupdate → Updater.app → framework
before the app, with Hardened Runtime, timestamps and no entitlements, retaining
exactly the eight known framework links. See the [per-build signing procedure](../../docs/runbooks/mac-release-handbook.md#step-3--sign-locally-one-separate-stage-at-a-time).
N+1 must have a strictly higher three-component build. The offline
[`appcast_entry.py`](scripts/appcast_entry.py) checks every existing feed item,
ZIP length/plist/public pins and signature shape, then writes a new feed without
changing existing items. It performs no Ed25519 verification or publishing;
the founder must verify with Sparkle 2.10.1 `sign_update --verify` before publishing.
`--channel internal` is invisible to shipped builds because none opts into
`allowedChannels`; promotion reruns without that flag against the pre-staging
feed. See the [archive-signing and feed procedure](../../docs/runbooks/mac-release-handbook.md#step-4--sign-the-final-archive-and-prepare-the-feed-founder-only).
No private EdDSA key is read here.
After review and QA, the separately authorized native packaged run must observe
the embedded framework, all eight links resolving, no XPCServices, successful app
launch with the updater inert when no key is supplied, every packaged step passing, and the archive notice
check passing. Linux script checks do not establish any of those native outcomes.

The managed remote-access sidecar is built separately from
`app/linux/tsnet-sidecar/cmd/happyranch-tsnet-sidecar` for Darwin/arm64 with
Go1.23.12, `GOTOOLCHAIN=local`, `-mod=readonly`, `GOWORK=off` and `CGO_ENABLED=0`.
It ships at `Contents/Helpers/happyranch-tsnet-sidecar`; the build and basic
bundle reader check its executable bit and arm64 architecture. Its separate
`third_party/darwin-arm64/THIRD_PARTY_NOTICES.md` and `dependency-inventory.json`
are retained byte-for-byte in the licenses manifest under
`runtime:Go-sidecar-Darwin-arm64`, with both original source names recorded.
The existing bridge and in-app Swift connector keep their behavior.

The bundled daemon's hidden `--remote-access` dispatch reuses the source
connector parser (`run --managed ...`) and the Darwin installer parser
(`installer install ...`, `installer check-drift`, and the same lifecycle
commands). For example, with an operator-prepared private sidecar config:

```sh
/Applications/HappyRanch.app/Contents/Resources/daemon/happyranch-daemon --remote-access installer install --sidecar-config /absolute/private/sidecar.json --enrollment-key-file /absolute/private/enrollment.key
/Applications/HappyRanch.app/Contents/Resources/daemon/happyranch-daemon --remote-access installer check-drift
```

Frozen installs default to the bundled helper; `--sidecar-binary` overrides it.
Source installs still require the explicit executable. Absolute plist paths
are intentional: after moving the app, run check-drift from its current path.
Missing executables or a different current daemon path require uninstall then
reinstall; there is no automatic plist rewrite. Keep the app installed at the
selected location. The existing signing scripts enumerate a retained sidecar
before the outer app using their existing exec-signing identity/options, without
new entitlements. Their older artifact pins remain; this is not approval to
rebind/sign/release a new artifact. C7 has no app build or native execution;
packaged connector acceptance depends on the separate THR-346 packaged-app check
pending founder approval.

Both frozen entry points retain `runtime.infrastructure.learnings_store` source
at `daemon/_internal/runtime/infrastructure/learnings_store.py` alongside their
ordinary PYZ bytecode, using PyInstaller's standard `pyz+py` collection mode. The
existing import-time renderer digest needs that source through `inspect.getsource`.
The actual frozen `--help` check still must pass on macOS. It does not qualify
later memory-collection identity/refusal semantics or their diagnostics.

The freezer retains the frozen dependency bundle, CPython3.12.10 managed-only
selection, private installation and absent exported .venv, no global bin links,
explicit project/directory and no-dotenv runs. Unexpected UV/PYTHON controls,
VIRTUAL_ENV, discovered uv.toml or ancestor pyproject refuse. Offline/download
prohibitions are respected by refusal. After managed installation, automatic
Python downloads are disabled. No ambient interpreter fallback or external
mode/configuration repair occurs. [Packaging](../../packaging/README.md) describes
the standalone command and selected standard PyInstaller path.

The spec exports direct notice inputs only: installed distribution metadata,
selected interpreter library and native input owners. CPython's required
original is selected from its base-prefix root or current sysconfig stdlib
under that prefix (uv standalone's installed location, checked against the
pinned original bytes). Only absence from both invokes the unchanged exact
offline fallback; supplemental vendor originals remain separately required.
The managed-only exact 3.12.10 selection is unchanged. The notice collector reads
resolved npm/uv/Go manifests, applicable generated-web tool originals, GOROOT
vendor owners and included font/icon/public assets. Unknown required native
owners or missing/corrupt originals refuse. All required original associations,
including multiple versions/locations and multiple texts, survive into the app.

For the license-less `@napi-rs/canvas-darwin-arm64` 1.2.1 tarball, the collector
uses the complete installed same-release `@napi-rs/canvas/LICENSE`, including
MIT and Chromium terms. Exact lock URLs/integrities, published metadata hashes
and the original text hash gate this one association. Other versions, changed
or missing source text and unrelated missing originals still refuse. See the
[pinned notice association](../../packaging/manifest-notices.md).

Basic inspection checks Info.plist executable/package/identifier, versions,
minimum14.0, source identities, required resources/licenses/README, executable
presence/modes and actual Mach-O arm64 headers. The wrapper also exercises
frozen help/catalog commands and records trust observations without claiming
signature or Gatekeeper acceptance. Archive repeats notice/basic checks, uses
ditto, then compares ZIP members/notice bytes, nonzero size, SHA256 and effective
identity to the receipt. It asserts ZIP integrity, not emitted/linker closure.

Foreground tools propagate nonzero status. The existing runner supplies build45 /
job95 minute limits and ordinary cancellation; no custom supervisor protocol or
cleanup/quiescence guarantee is added. Standard inspection subprocesses have
bounded timeouts. Best-effort bounded failure diagnostics preserve the original
exit and remain distinct from success artifacts. Interrupted tools/runner loss
can leave invocation-owned scratch; keep that uncertainty and all historical
failures. The venue owner handles those exact paths after evidence retention.

## Runtime prerequisites and support limits

Frozen help/startup/catalog should require no developer checkout, uv, Python,
Go or npm; actual Mac execution is pending. Provider operations separately
require externally installed, authorized claude/codex/opencode/pi CLIs or a
capability-registered custom profile with its admitted adapter and executable
binding. Repository operations require git. File-backed Python skill helpers
require an external compatible Python environment. The shipped skill-local
`uv --project` shim is development-only. Optional installed Tailscale CLI/socket
integration is distinct from linked tsnet; neither linkage nor packaging proves
remote/network operation.

Cleanup resources rely on Linux `/proc` process/namespace/cgroup observation;
Mac cleanup capability remains unverified and platform dependent. The verifier
hashes helper bytes and calculates the ordinary bundled root, with
`ordinary_reader_execution=UNEXECUTED`; it never imports runtime, constructs
Settings or executes guards/cleanup. Managed catalog success is separate.

## Independent acceptance and publication

ROOT TASK12599 owns independent full review, same-head scoped QA, guarded merge,
exact-main lints, a fresh complete native census/ledger, justified unsigned
confirmation and independent inspection of the actual ZIP/notices/version/arch/
size/hash/integrity. Source/static and fixture results are not native success.
MinimumOS14 installation, GUI/runtime/provider operation, trust, signing and
public distribution require their actual independent venues and authorization.
No maker native build, E2E, Jenkins run, public tag/upload or deployment follows.

<details>
<summary>Historical pre-seq369 build and acceptance notes — retired, nonshipping</summary>

The following original text preserves historical failures, investigations and
superseded acceptance requirements. It does not control the current build.

## Internal candidate build

For unsigned installation, use only the current
[quarantine-removal step](#installing-an-unsigned-internal-candidate).

Use a clean, independently reviewed full commit and tree. Version/build 1.0.1,
arm64 and minimum 14.0 are candidate inputs, not compatibility acceptance.
Build prerequisites are native arm64 macOS, Xcode 16 / Swift 6, Go compatible
with the checked-in module graph (1.23.1 or newer), CGO/SDK, bootstrap Python 3.12–3.14,
uv with Python install `--no-bin` support, Node 24 and npm. Dependencies stay locked. The script records effective
toolchains; missing tools or evidence fail explicitly.

The freezer requests **CPython 3.12.10** through uv into a newly reserved,
uid-owned private install root under freeze-work; it never falls back to the
ambient framework or creates global/user bin links. Before sync, the actual
CPython 3.12.10 executable must match the separately validated concrete selection;
raw prefix/base prefix must agree within the private installation and raw
stdlib must be beneath that base. Sync and both no-dotenv runs share the
patch-bearing `--python cpython@3.12.10` request to retain fixed venv upgrade
semantics, with the concrete executable kept as the physical identity
expectation. They bind the absent absolute exported-source/.venv, retain the
frozen local Darwin PyInstaller wheel, and disable subsequent downloads.
Before writing the strict four-field toolchain receipt, the actual venv must
pass executable/version/platform/machine checks, raw prefix must equal that
absolute .venv and raw base prefix must equal the admitted concrete base.
Raw venv/base/stdlib directories pass the existing no-follow ancestry/FD,
owner/mode/device and identity rechecks within source/install/base boundaries
before resolved executable comparisons. Directory aliases refuse; permitted
executable leaf links retain the separate later executable_alias checks.
Earlier admission grants no later root/toolchain exemption or same-UID race
guarantee. The receipt describes only the actual venv interpreter's
executable/version/platform/machine.

Before any uv command (including the early version read), both entries refuse
inherited UV_* selection/source/mirror/catalog/mode controls. The only exceptions
are cache (replaced), offline/download policy (honored by refusal when downloads
are prohibited), progress, and UV_PYTHON only when absent or exactly the
literal `3.12` supplied by the pinned workflow caller. Empty, path, patch,
alternate and whitespace selectors refuse without exposing values. After the
entire inherited-environment check succeeds, each parent shell explicitly
unsets UV_PYTHON before any uv command or wrapper handoff. The literal is only
a compatibility input; the fixed private CPython request and absolute managed
executable control selection. Mismatched VIRTUAL_ENV and inherited PYTHON*
controls refuse without exposing values. The wrapper validates its private
temp/cache ancestry and mode before use; standalone freezer temp/cache/install
allocations receive the same custody predicates before effects. Discovered
uv.toml overrides and unexpected source-project uv configuration refuse before
install, without suppressing the committed source table. Every ancestor above
the source through `/` must have no pyproject.toml: unrelated, malformed,
oversized or unreadable entries, directories, all symlinks (including dangling)
and inspection errors refuse via pinned ancestry descriptors before freezer
dist/work reservations, install or sync. The source's own project retains its
exact frozen uv-settings check. At this freezer boundary the wrapper has
already reserved scratch, exported source and read the uv version; its existing
finish diagnostics apply. Early environment refusal occurs before that trap.
See the complete
[freezer selection and allocation contract](../../packaging/README.md#frozen-mac-packaging).
No shared framework modes or external environments are repaired. Original
nonzero install/discovery/sync failures stop without ambient retry, with the
existing wrapper finish diagnostics and available=false retained.

This is a source repair, not an observed successful Python relocation. Managed
installer effects, unchanged external bytes, actual selection/failure transitions,
new-distribution notice originals/fallback eligibility/library ownership, native
app/archive/install/launch acceptance remain **UNVERIFIED**; engineering_manager
owns the risk of another fail-closed build/finalization refusal. Installed
original precedence, unsafe-original refusal, full fallback identity/hashes,
both EXE.python_lib checks, separate notice owners and final collector gate
are unchanged. No additional native build or distribution is authorized.

The web lockfile selects a checked-in local `react-remove-scroll-bar` derivative
from immutable upstream `8ca9ba5ea52de03308fe8ced94f7b159a44d28ff`, version
`2.3.7+upstream.8ca9ba5ea52d`, through a same-package file dependency/override.
The git archive source export includes its tarball, original source/LICENSE and
explicit [preparation/check script](../../web/vendor/react-remove-scroll-bar/README.md).
The build's ordinary npm ci installs regular package files and the original
notice without compiling this package or downloading upstream build tooling.
Existing Radix/react-remove-scroll consumers and notice attribution remain.
Native build allocation remains owned by the delivery root. Native build,
macOS/WKWebView behavior, minimum OS, installation, trust and release acceptance
remain separate from the manifest-notice shipping standard.

Web font source delivery retains unmodified Hanken Grotesk and Newsreader
variable TTFs plus their two full co-version original OFL texts under
`web/public/fonts/`. The pinned source/notice relations are in
[`font-assets.json`](../../packaging/notice-data/font-assets.json). The
existing Vite public-copy step emits all five files to `web/dist/fonts/`,
and existing app assembly copies that directory with the rest of dist to
`Contents/Resources/web/dist/`. Font bytes total 1,080,240 (+850,516 versus
the removed WOFF2 subsets), with another 8,796 bytes of notices before
transport compression. This source retention does not establish actual
app/archive custody, macOS 14 / WKWebView font loading or rasterization,
ICNS transformation evidence or native acceptance. Original notices are checked
under the current manifest standard; no whole-program closure is claimed.

The release wrapper now measures the complete selected Git/export public tree
(including hidden and unreferenced files), ordinary dist, and actual app copy.
Only existing basename `*.map` removals are exceptions. Unknown generated/other
files remain explicitly unattributed. Its private `scripts/asset_evidence.py`
retains the two unchanged OFLs at
`Contents/Resources/licenses/assets/{HankenGrotesk,Newsreader}-OFL.txt` and
returns three separate font component rows; both Newsreader rows share one
notice. Existing identical safe targets are preserved; conflicts persist as
failures. Installed-original Python/Radix precedence is unchanged.

The same helper prepares seven PNG originals into ten iconset members, then
runs the selected real iconutil once on Darwin/arm64 into new private
`scratch/icon-output/AppIcon.icns`. Exclusive publication to the app is a byte
copy, not another transform. Catchable interruption is deferred until the child
handle is owned; bounded cleanup preserves the first failure and actual exit
(or explicit unknown) and attempts each acquired resource independently.
Six one-shot local records and two bounded tool
streams bind explicit caller roots, candidate, run, tool and synchronous stage
tokens. The independent licenses reader reopens complete subjects before the
unchanged strict legacy license checks; it never reruns iconutil. See the
[packaging reader arguments and limits](../../packaging/README.md).

Portable synthetic-copy fixture results cover shipping helper operations only.
Actual native process capture, PYNOTICES append/token capture, full reader,
macOS14/WKWebView/install remain unexecuted. The former six sentinels and
literal False gate are retired by THR104seq260. Concrete failed original-text
rows still refuse. Source delivery grants no native execution, signing,
deployment or release authority.

The existing Jenkins `happyranch-mac-native-probe` toolchain suite independently
provisions official SHA256-pinned uv 0.12.21, Node 24.19.0 LTS (bundled npm) and
Go 1.23.12 Darwin/arm64 into its private scratch. Preflight requires their exact
versions and paths; GOROOT/GOPATH/Go caches are private and GOTOOLCHAIN=local,
with GOFLAGS unchanged. This uses the same conservative Go line described below;
newer maintained compatibility remains unestablished. The reviewed job template
increases only timeout 30->90min and per-file cap 32->256MiB; other caps stay fixed.
Native provisioner proof follows merge + manager config apply because the live
32MiB cap rejects the 52,234,372-byte Node archive. No app build/run occurs in
that preflight. See the [probe contract](../../ci/jenkins/mac-native-probe/README.md).

The existing hosted workflow installs exact native arm64 Go **1.23.12** with
`actions/setup-go@b7ad1dad31e06c5925ef5d2fc7ad053ef454303e` (v7.0.0), with
shared setup caching disabled. Before packaging it logs PATH, the resolved Go
executable, version, GOHOSTOS/GOHOSTARCH and GOTOOLCHAIN, and refuses anything
other than that version on Darwin/arm64 with `GOTOOLCHAIN=local`. The latter
applies to the entire job, including initial queries, preventing automatic
toolchain substitution. Actual compilation still uses the invocation-owned
Go caches and `-mod=readonly` against the unchanged module graph.

This is a conservative bootstrap choice, not proof that any Go version above
the module's 1.23.1 directive is compatible. Tailscale v1.78.0's
[pinned upstream toolchain](https://github.com/tailscale/tailscale/blob/v1.78.0/go.toolchain.rev)
identifies [Go 1.23.3](https://github.com/tailscale/go/blob/96578f73d04e1a231fa2a495ad3fa97747785bc6/VERSION).
Its pinned gVisor dependency uses Go runtime/ABI internals, including the old
[map type layout](https://github.com/google/gvisor/blob/64c016c92987/pkg/sync/runtime_unsafe.go);
[Go 1.24 changed the default map implementation](https://go.dev/doc/go1.24).
The selected 1.23.12 is the newest archived patch in that upstream-used minor
line, [available for Darwin/arm64](https://go.dev/dl/). Go 1.23 is outside the
[upstream maintenance window](https://go.dev/doc/devel/release); a maintained
compatible toolchain for this unchanged graph has not been established.
No Go/Tailscale dependency update or native compatibility acceptance follows.
The earlier hosted run failed with `BUILD_TOOL_MISSING: go` before output
allocation; success with this corrected configuration remains UNEXECUTED
pending a separately authorized independent QA run.

```bash
sha="$(git rev-parse HEAD)"
tree="$(git rev-parse HEAD^{tree})"
bash app/mac/scripts/build-app.sh --version 1.0.1 --build 1.0.1 \
  --source-sha "$sha" --source-tree "$tree" --arch arm64 \
  --web-tool-originals "/absolute/admitted-originals" \
  --output-dir "/absolute/owned-parent/new candidate"
```

The absolute originals directory must meet the [generated web input contract](#generated-web-custody-inputs-and-verification).

The output parent must already exist, be private (no group/other permission
bits), be owned by the current user and have no symlink ancestors. The leaf
must be absent and outside the source and Desktop.
No output overwrite or implicit Desktop copy exists. Paths with spaces are
supported. Builds export the pinned tree to an invocation-owned disposable
checkout. Go/archive, Python environment, web, Swift, icon and caches stay there;
no existing debug/archive/dist output is reused. Failed stages retain scratch
and diagnostics, exit nonzero and produce no successful build receipt. The
venue owner disposes of only that exact run after retaining evidence.

The hosted workflow atomically reserves a unique mode-0700 run directory under
`RUNNER_TEMP` using `mktemp -d`; it never changes the shared temp directory's
permissions. `web-originals` and the initially absent `output` are children of
that run directory. Step outputs carry these exact paths to preparation, build
and both artifact collectors. Success uploads only `output/HappyRanch-*.zip`,
`output/build-receipt.json` and `output/diagnostics/*.json`; failure uploads the
run's `setup-status.txt`, available `output/preflight.json` and
`output/diagnostics/bounded/*`. The status file reports the last entered setup
stage, not build success. If allocation fails before the root is published,
artifact collection is skipped and the workflow log is the diagnostic evidence;
no fallback glob scans shared temp. No candidate receipt is invented for early
setup or native-tool failures.

Portable layout verification (no compilation or native acceptance):
`python packaging/verify_mac_run_layout.py --scratch /absolute/new-fixture-root`.
It executes the workflow reservation shell and real preflight/bindings boundary,
including existing-destination, nonprivate-parent and symlink refusal. It also
exercises real directory/subject guards and the freezer process-root admission
helper with disposable fixtures, including role order, repeated equal paths,
first refusal, descriptor cleanup and uncaught Python stderr propagation.
Synthetic wrong-owner/formatter boundaries are separate from real filesystem
observations. Native build and hosted upload execution remain separately
allocated observations.

Directory guard refusals retain their original category and error text. Python
tracebacks can additionally show one `DIRECTORY_CONTEXT ` note containing compact
ASCII JSON: category, full held-descriptor octal `mode`, `uid`, the actual `owned`
predicate, process-root `role` (or null), truncation flags, offending `cursor` and
selected `root` (or null). Original process roles are checked in order: `prefix`,
`base_prefix`, `stdlib`, `usr-bin`. At the later native stage the selected lipo
and install_name_tool immediate bin roots are each checked before deduplication,
with cap16 preserved before native snapshots and Analysis. An unsafe ancestor names that ancestor even
when the selected root is a safe child. The note is at most 768 ASCII bytes;
each path is at most 192 serialized characters including JSON quotes. Long paths
keep a whole-codepoint prefix plus `...` and an explicit truncation flag. The
note uses the already held stat observation; it performs no diagnostic stat or
permission repair. Ancillary formatting failures preserve the original refusal
and descriptor cleanup, but can leave the diagnostic absent.

These notes are traceback/stderr evidence only. Existing subject, `Session.fail`
and attribution strings do not persist them; whole-file collector caps can also
omit a log. Portable subprocess checks do not establish PyInstaller/spec,
`build.log` or archived diagnostic propagation. No native cause, Python relocation
fix, successful build, app or launch acceptance follows from the diagnostic.
Every root still requires the original ancestry, ownership, mode, no-follow and
identity checks, including repeated equal process roots before admission deduplication.

Native-tool selection, alias and snapshot refusals can additionally carry one
best-effort `NATIVE_TOOL_CONTEXT ` exception note with compact ASCII JSON (at
most 1024 bytes including the prefix). It names the literal tool role, operation
(`selection`, `executable_alias` or `native_snapshot`), selected and terminal
paths, and separate path truncation flags. Each path is null when unknown or at
most 192 serialized ASCII characters including quotes; truncation keeps whole
Unicode codepoints/escapes plus `...`. The terminal comes from the snapshot's
actual resolution, then from the actual opened subject at a pre-read refusal.
Earlier selection/alias/root/open failures leave unknown fields null.

Only a refusal at the regular-file pre-read admission checks supplies
`observation=opened_before_admission`, full octal `mode`, octal `type_bits`,
file `type`, `uid` and `nlink`, taken from that operation's existing same-descriptor
`fstat`. Before that observation, and for post-read instability, all descriptor
fields remain null. There is no diagnostic stat, reopen, payload read, native
command or changed tool selection. Formatting or note attachment failure can
leave the note absent; the same original exception, nonzero exit and descriptor
cleanup remain controlling. Existing `DIRECTORY_CONTEXT` notes are preserved.

Native notes are stderr/traceback evidence only. `str(error)` and `Session.fail`
do not persist notes in failure records, and successful records, schemas, roots
and tokens carry no diagnostic context. Existing tee/build.log and allowlisted
failure collectors can carry the note, but whole-file caps can omit logs: the
wrapper collector permits 8 MiB per input/32 MiB total read and 2 MiB per stored
file/8 MiB total stored. Actual hosted log/artifact propagation, runtime bounds,
descriptor/race/negative behavior and final native consumers remain unverified.
This diagnostic establishes no tool execution identity, successful build or app
acceptance. Literal codesign and original vendor PATH argv remain; the custody
selection described below aligns the two affected PATH roles.

For full-app custody builds, spec setup now discovers real lipo/install_name_tool
paths before `spec_begin` and either Analysis using the fixed developer directory
`/Library/Developer/CommandLineTools`. Only the resolver child environment
overrides `DEVELOPER_DIR`, retaining the original PATH and other settings.
Caller-selected `DEVELOPER_DIR` is not consulted; `xcode-select` is not queried.
Exactly two sequential `/usr/bin/xcrun --sdk macosx --find` queries select the
two roles. Each query has a 10-second deadline, streaming combined8192-byte
stdout/stderr cap and4096-byte
path plus optional LF limit, drains both pipes and settles only its owned child.
Strict UTF8/single-path/control/colon/component/length validation precedes use;
spaces are allowed. No host selection/cache mutation, probe execution, retry,
alternate installation or copied tool is used. Discovery failures report bounded
role/category errors with descriptor facts unknown, never wholesale stderr/env.

The transient selection is validated again in `spec_begin` after the original
caller/context/platform/root/wheel/receipt/Python sequence. Candidates must have
the exact raw spelling `/Library/Developer/CommandLineTools/usr/bin/<role>`;
the developer string must be exactly `/Library/Developer/CommandLineTools`.
Dispatchers, aliases, other SDK/toolchain/installations and alternative raw
spellings refuse. Only those exact bin roots are admitted; `/Library`,
Developer/CLT/SDK trees and `/` gain no general read permission. Raw ancestry
and all existing single-link/type/uid/mode/no-follow/nonblocking/device/cap and
stable-identity safeguards remain controlling. Returned leaf aliases and
nonexecutables refuse; no unsafe path or attributes are assumed. Native row and
snapshot order stays codesign,lipo,install_name_tool, with literal
`/usr/bin/codesign`. Original same-descriptor refusal notes remain authoritative.

After successful snapshots, candidate parents (lipo then install_name_tool,
deduplicated) precede the complete original PATH. Both `shutil.which` results
must equal the discovered paths before activation, so cross-shadow/disappearance/
fallback refuses before Analysis and tentative PATH is restored on refusal.
Only this PyInstaller process receives the PATH for both lanes and the whole
PYZ/EXE/COLLECT lifetime. The original vendor PATH argv for the two affected
roles inherits this selection; no wheel edit is involved. The parent shell,
active Xcode/outer SDK selection, later web/Go/Swift and frozen CLI inspection
environments are unchanged; custody-absent standalone freezes perform no
discovery/PATH change.

Native row shapes, `selection_observation`, `origin_unobserved`, root propagation
and four caller-held digests stay unchanged. Fresh accept/before-copy/copy/licenses
readers reopen recorded roots/selected paths/aliases/live and snapshot subjects,
never their own PATH or a new xcrun result. Final verify-release PATH lipo
inspection is a separate unchanged consumer. This observes intended selection,
not an executed image or publisher, and cannot detect invisible same-UID
replacement/restore. Actual CLT ancestry/leaf suitability, command compatibility
and discovery, bounded cleanup/FD/race/negative behavior, both-lane completion
and fresh native consumers remain
UNEXECUTED/UNVERIFIED; source/static success establishes no app/archive/receipt,
native or release acceptance. The full
[freezer selection contract](../../packaging/README.md#freezer-operation-custody)
retains original-backed notices and all independent package checks.

The shared freezer overrides inherited `PYINSTALLER_CONFIG_DIR` with a fresh,
validated cache under this run's freeze work path before invoking build tools.
PyInstaller `--clean` therefore stays within the invocation's allocations,
including for standalone freezer builds; external caches remain untouched.

The read-only verifier captures the adjacent asset helper path before parsing
the subcommand. Each shared Git/native tool call reopens that captured helper
and uses its original supervisor inspection path; the subcommand is never used
as a helper filename. Preflight validates source identity and the absent output
path without constructing an app. This does not establish native acceptance.

Success requires a real release executable, all fifteen strong tsnet exports
bound to fresh archive members, native component inspection, all 29 exact
resources, exact frozen catalog JSON, manifest notices and ZIP reconciliation.
Each export requires one final strong definition and one unambiguous map object
whose origin exactly matches the full archive path and a unique `ar -t` member.
Both `archive(member)` and Apple's `archive[3](member)` syntax are accepted;
the optional numeric index does not prove an archive ordinal. Foreign paths,
prefixes/suffixes, malformed origins and duplicate object/member/symbol
associations refuse; all fifteen observations and raw origins remain evidence.
App and ZIP inventories share relative-path string ordering and UTF8 JSON
encoding, including hidden members and symlink targets. Native inspection
resolves every loader/executable-relative rpath in its component context and
requires bundle containment through symlinks, even for unused paths. Absolute
system exceptions use only `/usr/lib` and `/System/Library` roots and children;
unknown tokens, escaping paths and spelling prefixes refuse with raw diagnostics.
A named `TSNET_STRONG_LINK_UNPROVEN` still refuses release finalization. Small
independent error/all-fifteen symbol receipts survive separately from bulky nm
and link-map evidence. Failed builds retain available Analysis/CLI PYZ/native
union, toolchain and component provenance through the fixed diagnostic allowlist
and whole-file raw/gzip bounds described in the packaging instructions. Missing,
malformed, unsafe and over-cap inputs carry explicit loss records; no byte-tail
JSON is called a complete mapping. Native linkage acceptance remains pending.

Notice collection retains original installed texts and actual Analysis/Go/web
input mappings. The shipping gate now checks resolved manifest membership,
explicit selections, original texts and separate asset owners. A complete
inventory can archive; concrete missing vendor originals still refuse with the
owner/path. This is not a per-byte/linker closure or legal-certification claim. See
[packaging instructions](../../packaging/README.md) and
[notice dispositions](../../packaging/THIRD_PARTY_NOTICES.md).

## Runtime prerequisites and support limits

Frozen help/startup/catalog should require no developer checkout, uv, Python,
Go or npm; actual Mac execution is pending. Provider operations separately
require externally installed, authorized claude/codex/opencode/pi CLIs or a
capability-registered custom profile with its admitted adapter and executable
binding. Repository operations require git. File-backed Python skill helpers
require an external compatible Python environment. The shipped skill-local
`uv --project` shim is development-only. Optional installed Tailscale CLI/socket
integration is distinct from linked tsnet; neither linkage nor packaging proves
remote/network operation.

Cleanup resources rely on Linux `/proc` process/namespace/cgroup observation;
Mac cleanup capability remains unverified and platform dependent. The verifier
hashes helper bytes and calculates the ordinary bundled root, with
`ordinary_reader_execution=UNEXECUTED`; it never imports runtime, constructs
Settings or executes guards/cleanup. Managed catalog success is separate.

## Independent native and GUI acceptance

The manual/tag-only workflow is the existing internal native venue. The maker
does not dispatch it. QA records one manager-authorized reviewed-head run and
its exact inputs/run ID before observing it; uncertainty never triggers a
competing build. A hosted macOS 15 result cannot prove macOS 14 support, GUI
acceptance or signing trust. Intel/universal support is not claimed.

Use an existing manager-named disposable real account/VM with a display and no
checkout/interpreter fallback. Initially no daemon, PID/port files, runtime
registry, app-support home or defaults exist. Relocate the app to a path with
spaces, open normally, select Home and press Start. Within 60 seconds record
the app-owned child PID/start identity, actual bundled executable/hash,
app-support cwd/home, bundled web/asset hashes, assigned loopback port and
visible SPA. External prestarted-daemon discovery cannot substitute. Normal
Quit must terminate that same child/bootloader lineage and its listener within
15 seconds, confirmed twice one second apart. Failure stays failure; any later
harness teardown is separately authorized and limited to proven owned identities.

For synthetic replacement, create an empty valid runtime using the bundled
CLI against that managed daemon, snapshot valid `home` role preference,
unrelated defaults, registry and inert data hashes, quit, replace only the
isolated app, then repeat Start/quit. Bundle/defaults identity and data survive;
current launch writes the real account's app-support HappyRanchDaemonHome.
Preservation of an arbitrary stale custom home is not promised.

A real minimum-OS launch, trust inspection and quarantined install remain
separate missing assertions. Signing needs an authorized custodian and exact
artifact authority. Preserve distinct unsigned-app, signed-app, submission ZIP,
notary UUID/log, stapled-app and final ZIP receipts. Parent TASK11196 owns public
admission and anonymous download verification; local matching never sets
`available=true` or an approved URL. No Gatekeeper-bypass installation procedure
is supplied for signed/public releases; unsigned internal candidates use only the
documented [quarantine-removal step](#installing-an-unsigned-internal-candidate).
See accepted TASK11214 C01–C18 for the full independent contract.

The freezer operation observer uses the original-backed PyInstaller input and
bounded independent archive reader described in
[the freezer contract](../../packaging/README.md#freezer-operation-custody).
Darwin selects custody revision 5 (`1happyranchcustody5`) with descriptor-relative
snapshot writes and ZIP metadata budgets enforced before allocation. Revision 5
adds the missing `api.py` module-global `hashlib` import for the existing COLLECT
ledger digest, preserving its reader and limits. Build14 failed there after both
EXEs built; app inspection was not reached. Custody5 build15
(`39518819733`, attempt1, input `a9970abb52e3a444c7172674a1eca360a08f8c00`)
completed both EXEs and COLLECT, then failed in the base-library ZIP observer:
CPython3.12.10's ZipFile member reader requires `seekable()`, absent on mmap.
The observer now borrows the held snapshot mapping through a seekable read
interface, without a whole-container copy or path reopen. Metadata admission
still precedes ZipFile allocation; closing the interface leaves mapping and
descriptor ownership with the enclosing snapshot context. Native confirmation
of this helper repair remains UNEXECUTED; build15 is not a package pass. The original
base-library producer sorts modules by name before each original lane capture,
with or without custody. It retains membership, cached-code selection,
optimization and ZIP member bytes.
Both original Analysis observations and all contributor edges remain, with exact
byte/kind collision and live-drift refusal unchanged. Equal module tuples do not
prove equal cached code, and build12's exact changed subject remains unknown.
Fixed operation-selected freezer inputs/output profiles are32MiB each with both
lexical/object1,000,000-node admission; context64KiB and copy/default8MiB/smaller
site caps remain. All retain strict UTF8/duplicates/nonfinite/types/Boolean-field
checks, depth16 and string4096B. Object preflight and bounded incremental encoding
preserve full canonical records, every occurrence/order/ID and lineage. All fresh
accept/before-copy/copy/verify/licenses readers use matching caps, reopen/hash full
bytes and preserve the four-digest DAG; copy references actual stored output.
One enclosing attempted JSON-I/O256MiB meter per helper command/spec Session
charges every write/readback/load/reference and standalone/nested fragment read,
including both parse and retained-byte reads, without path discounts/nested reset.
Readback reserves written length plus an EOF probe before creation under an
exact-length domain within the kind cap; partial IO does not refund reservations.
Exhaustion stays sticky; original failure/nonzero/partial diagnostics remain.
Ordinary reads8GiB/snapshots2GiB/members16384/names8MiB are independent; fragment
JSON also charges ordinary reads. Vendor COLLECT independently reads the entire
32MiB ledger with declared integer size/full consumed digest/lexical1m and original
object1m/depth16/string4096 guards, ordered arguments and stable observation.
Those reads charge its8GiB meter; vendor fragments/default parse remain8MiB,
fragment writes32MiB/run. Unrelated marshal/PYZ/ZIP and asset budgets stay unchanged.
The224MiB/spec and232.125MiB/fresh-reader formulas plus small records/EOF probes
bound the current call graph, not native totals or hard RSS/time. Build13's exact
rejected size/content remain UNKNOWN; finite capacities do not guarantee native
success. Original schema/notice/guard/default/occurrence semantics remain.
The new wheel/provenance/lock/wrapper/reader pins agree; historical revision 1/2/3
evidence and retained wheels keep their original identities. Deterministic
source-repack reproduction and build15's EXE/COLLECT success do not establish
changed-helper Darwin compatibility, complete lane equality or fresh-reader
behavior, which remain UNEXECUTED/UNVERIFIED.
App/archive/receipt and final manifest notices remain NOT_REACHED; original-backed
notice precedence, unsafe-original refusal, exact missing-original fallback and
both-lane interpreter/RECORD/native ownership obligations are unchanged.
The existing daemon freeze and app cp-R execute once; observers retain their
actual generations and results. Preserve the full local scratch tree for the
independent reader. Removing intermediate subjects makes custody unavailable.

The strict `licenses` invocation additionally requires each of these original
caller-held tokens exactly once:

```sh
--freezer-context-sha256 "$FREEZER_CONTEXT" \
--freezer-inputs-sha256 "$FREEZER_INPUTS" \
--freezer-output-sha256 "$FREEZER_OUTPUT" \
--freezer-copy-sha256 "$FREEZER_COPY"
```

These tokens cannot be discovered from candidate diagnostics. The ordinary
wrapper retains them synchronously and supplies them alongside unchanged asset
expectations. Missing/foreign/partial observations refuse. Selected technical
relations and portable fixtures do not establish native/full-reader execution.
The fifth native allocation and exact-source review remain root-owned; the
manifest standard replaces the former six-closure prerequisite.

### Generated web custody inputs and verification

`build-app.sh` now additionally requires `--web-tool-originals
/absolute/admitted-directory`, containing exactly the fourteen lock-authenticated
original tarballs described in packaging/README.md. The directory must be
separate from source/output. Preserve it, the invocation-owned npm tree, scratch
and diagnostics until independent verification completes. The native workflow prepares this same pinned input directory; dispatch inputs
and allocation controls are unchanged. This source change is not an execution grant.

The wrapper performs normal npm ci in a subshell with umask 022 so authentic
package executables retain mode 0755. The parent mask remains 077 and the
previously created output, scratch and source directories remain private.
It then performs exact esbuild optimized-alias preparation,
then one ordinary npm build with a bound packaging Tailwind adapter and the
original-backed Vite CSS observation patch. The content policy includes pinned
web tests/stories and needs actual matched baseline/candidate CSS/UI evidence.
Plain split ES CSS with esbuild minification is the admitted profile; unsupported
imports/modules/source directives/URL forms refuse instead of silently extending
it. The prepared P/A binary paths are both revalidated throughout custody.
Both web readers require each asset-cache store to consume a read under the
same enclosing hook, preserving interleaved read parents. Hits require a stored
URL; incomplete read/store histories refuse.
Each CSS finalization consumes one pending minifier result under its own hook,
or none when disabled. Reused, duplicate and unconsumed minifier results refuse.

The final observer uses the fixed `web-completion.jsonl` leaf, never an extra
inherited FD. Python completes only the actual publish token after independent
full validation, exclusive write/fsync/close/readback, then echoes its exact
555-byte canonical line. TS admits only raw equality to the original direct
caller/context/preparation and actual published token. The wrapper independently
requires actual npm exit0 before accept/seal; later postbuild failure wins.
Existing markers/attempts remain evidence and cannot be deleted for retry.

The completion token and direct caller-held `WEB_CALLER`,
`WEB_CONTEXT`, `WEB_PREPARATION`, `WEB_BUILD`, `WEB_DIST` and `WEB_NOTICES` values
must survive from the genuine wrapper, alongside all existing asset/freezer
expectations. Standalone `verify-release.sh licenses` additionally requires
`--web-tool-originals "$WEB_TOOL_ORIGINALS" --web-caller "$WEB_CALLER" --web-context-sha256 "$WEB_CONTEXT"
--web-preparation-sha256 "$WEB_PREPARATION" --web-build-sha256 "$WEB_BUILD"
--web-dist-sha256 "$WEB_DIST" --web-notices-sha256 "$WEB_NOTICES"`.
Never discover expectations from candidate receipts. Retained web originals
append rows while preserving the complete pre-addition mapping prefix. Source
and portable web observations are distinct from a real Mac wrapper/licenses run.
The former six-closure requirement is retired, without asserting that claim.
Concrete failed rows and incomplete manifest membership prevent archiving.
Release=null, available=false and approved_url=null remain unchanged.

Packaging compilation preserves the ordinary Tailwind `AtProperty` and
`ColorMix` polyfills, with the same recorded option checked by both readers.
The existing custody observer also captures each public final `moduleParsed`
callback; publisher and fresh reader require its code to match the module chain.
Generated web evidence uses the fixed `web-private-plain@2` profile documented
in packaging/README.md: lossless262144 observations, other named domains32768,
96 MiB input /112 MiB envelope (+16 MiB),12582912 build nodes/depth32,
8 MiB aggregate UTF8 name occurrences (including repeats), unchanged4096-byte
individual metadata strings,
1024 MiB represented body work, unchanged512 MiB guarded regular reads and
web-only192 MiB aggregate JSON per command. Native asset lanes retain one
persistent512/32 MiB submeter through the whole command; reentry and nested
bounded calls never replenish it. Every repeated parse/read counts. Default
asset/freezer limits and shared census semantics stay unchanged. Portable
measurements are separate from actual Mac execution and release acceptance.

Both build serialization and every independent stored-build read enforce the
same input/envelope addition limits; a stored registry cannot bypass the 16 MiB
addition bound through complete, accept, seal or fresh verify.

The actual single Tailwind compile now has a helper-owned loader lifecycle in
`web-css-loads/`: unique invocation and original transform-call binding, input
size/hash/options, ordered per-compile stylesheet ordinals and opaque read
receipts written before callback return, then a successful end from that same
awaited call. Repeats retain distinct tokens; zero-import compiles still have
begin/end. Interleaved invocations keep their own sequence. The helper derives
the complete directory inventory and exclusively creates `seal.json` before
validating mutable operations. Publisher and separate fresh full verifier both
reopen that inventory, every event and its original source descriptor, and
require a complete bijection with compile operations and ordered imports.
Partial imports, equal-byte subject substitutions, owner/order swaps, duplicate
imports and whole missing compiles refuse. Unknown leaves, gaps, open compiles,
extra reads and post-seal writes refuse; failed prefixes are diagnostic only.

Additional sublimits are 32768 lifecycle/read files total, 256 KiB per event,
8 MiB aggregate event JSON and 8 MiB terminal seal. Bounded enumeration stops
before excess entries are retained. All existing read/JSON/build/name/body and
transport caps still apply; event writes/readbacks, parsing and producer
transport are charged. These limits supply no measured-fit or host-RSS claim.
The selected optimizer profile passes no map and refuses an unexpected non-null
returned map before handing code to Vite; both readers require null optimizer
input/result maps. Vite's later CSS map is a separate relation. Map-bearing P
graphs are unsupported-profile negatives, not production-positive evidence.
Each CSS emission consumes its original emission observation once and matches
its resolved output filename, including when separate emissions have equal bytes.
This is local custody under the reviewed helper/producer model, not authenticated
compiler execution or resistance to invisible same-UID forgery/restore.

The packaging preparation checks the authenticated oxide, Rollup and lightningcss
loaders before Vite or static config imports execute. It refuses earlier local
and universal bindings, WASI/local fallbacks, nested package shadows and tool
overrides, and probes Node 24 platform, architecture and importer resolutions
without loading native modules. Preparation and context retain selected members,
locked originals, actual ancestor/global package lookup locations and the complete
excluded file relation: exact stems plus `.js`, `.json` and `.node` candidates,
even for requests already ending in `.node`. Existing excluded directories refuse
without reading their package entry metadata. Rollup's exact `existsSync` branch
retains its loader-specific reachability. Non-loading Node probes corroborate
excluded-request nonresolution; errors other than `MODULE_NOT_FOUND` refuse.
Both publication and a fresh reopened reader
revalidate that relation and the actual build process's resolved paths and loaded
CJS native cache members. Linux/glibc/x64 observations remain portable evidence;
Darwin/arm64 execution remains separately required. These local custody checks
provide no same-UID race or authenticated-execution guarantee.

The embedded notice collector enters the existing 192 MiB JSON web budget before
parsing the caller and constructing its Session. Nested native asset work retains
the persistent 32 MiB asset submeter; neither budget is reset or enlarged. Notice
tokens leave the wrapper only after the complete mapping is successfully written.

### Bounded web packaging progress

The existing packaging custody observer emits content-free progress directly to
stderr with synchronous writes before each actual parent helper spawn and after
its return or failure. Selected `renderStart`, `renderChunk`, `generateBundle`,
`writeBundle` and `closeBundle` wrappers mark observation, original-hook completion
and settlement; `renderChunk` selects the first and every 32nd call per plugin.
The observer's own final write/close, measurement and serialization are marked,
with helper markers covering publish/completion. Fixed event/boundary/stage names,
numeric ordinal/call/plugin numbers and monotonic elapsed milliseconds identify
these boundaries. Caller JSON, tokens, payloads, source/module/chunk names, paths,
environment values and error text/stacks are never included in these diagnostics.
Load/transform/moduleParsed calls have no progress logging.

One custody instance shares the original 65536-byte total diagnostic budget,
including the existing single suppression notice. At construction it charges a
1024-byte terminal complete-build grant, even if never spent. Ordinary progress
and each 3072-byte snapshot grant use the remainder while retaining the notice.
Unused or partially written grants are never refunded, reset or replenished.
If a snapshot grant cannot fit, the existing notice suppresses ordinary progress
and snapshot diagnostics; the upfront terminal grant survives. Unavailable stderr
retains the original three-pipe helper fallback. Short or failed writes affect
only diagnostics. The previous 47546-byte reservation through call 22 (14 snapshot
grants plus parent records and notice) becomes 48570 bytes including the terminal
grant, still within the same 65536 bytes. Later suppression may occur earlier.

A reserved snapshot maps fixed child fd3 directly to the parent's existing stderr,
so its lines remain visible while the original synchronous spawn is blocked.
Numeric private CLI metadata grants the helper its call number and byte allowance;
there is no caller-selected descriptor or destination. The child writes at most
24 lines of at most 128 bytes each, including newlines, within its granted bytes.
Missing/invalid metadata or unavailable fd3 disables child diagnostics; short or
failed writes disable further child lines without retry. Borrowed descriptors
are never closed. fd0/1/2, captured protocol stdout/stderr, CSS transport and
original helper result/error handling are unchanged.

Fixed `[packaging-snapshot]` records pair `start`/`end` for `bindings`, `assets`,
`toolchain`, `source` (Git tree and helper pins), `stdin`, `mutable`, `context`,
`create` (snapshot creation/readback), and `reply`. They carry only the numeric
parent helper call number and fixed phase/event names. Operations and guarded
reads remain in their original order. The `assets` phase follows the selected
venue: a portable end does not exercise native asset context/source validation.
A missing end leaves that phase's outcome UNKNOWN; even a reply end does not
prove child exit or native/package acceptance.
There is no retained stream queue, timer, monitor or deadline guarantee for OS
stderr I/O. A start without its matching end identifies only a selected boundary;
it does not identify an exact inner cause, and suppression, I/O failure or
cancellation can also omit an end. Hook promise identity/lifetime/order, helper
capture/transport limits, native source validation and build acceptance stay as
before. Ordinary builds retain the existing null packaging-custody path.

Native build17 (`39571904074`, attempt 1, source `22eea903`, tree `5fa018a`;
workflow definition `be36c7a`) completed both EXEs and COLLECT. Its 43 immediate
parent helper records show calls 1–21 returning, then snapshot call 22 starting
at `2026-10-21T08:52:24.4387860Z` without an end/failure before cancellation at
14:48:45Z after six hours. Node's synchronous helper spawn had not returned;
Python admission, asset/source validation, Git, stdin, snapshot work and child
closure were not distinguished. Precise cause remains UNKNOWN. Reserving for
all 14 snapshots through that call costs 43008 bytes, leaving room for the
observed parent records and the suppression allowance within 65536 bytes.
The fd3 phases are optional diagnostics for the next root-owned changed-source
native confirmation, not a causal or performance fix. Portable TASK-12265/12271
success is a baseline only; its 788662-byte blob 14 is not known to equal native
input, and an earlier portable blob was larger. JOB5031 exit 0 is collection
only. Native artifacts were absent; archive/receipt/final metadata, manifest
notices/hash/ZIP and install/launch acceptance remain unverified.

Native build18 (`39630410187`, attempt 1, checkout `49a30dfe`, workflow definition
`be36c7a`) completed both EXEs, COLLECT and the Vite body, then complete-build
refused `AGGREGATE_READ_CAP_EXCEEDED: web-evidence-v1`. Call 22 returned all nine
snapshot phase pairs; progress was suppressed at call 28. The failed native
read/phase, enclosing counters and record closure remain UNKNOWN. Native used
Node 24.20.0/npm 11.19.0/CPython 3.12.10. Collection JOB5055 exit 0 supplies no
package acceptance and is not a successful build.

Portable original-helper JOB5058 exit 0 measured accept-build in 49.6917 seconds:
regular 527830544/536870912 (9040368 bytes headroom), JSON 79744940, sticky failure
null. Each of its two full context passes charged 174139703 regular bytes;
the build load charged 136247034 regular and 68123517 JSON bytes. Linux used
Node 24.19.0/npm 11.17.0/Python 3.14.4. This is portable accept evidence, not
native complete-build reproduction or grounds to remove either context pass.

The upfront terminal grant uses the same optional borrowed fd3 transport with
checked integer call/grant metadata. It permits one `[packaging-complete]` line
of at most 1024 bytes, including newline, on actual failure or success while the
SAME original command budget is active. Fixed phase/operation vocabulary separates
admission, prefix context, checked-build record load, validation context and
subsequent validation, completion write and reply. A failed subject import also
reports its ordinal and declared size. Regular/JSON counters come from the
existing enclosing and asset-lane read-only views after attempted charging;
`-1` means an unavailable lane. These counters may exceed a refused cap. No paths,
subject/caller bodies, environment, secrets or exception text are emitted.
Local annotations do not change read/charge/validation order, both full context
loads or context/plan prefix import timing. The terminal failure line precedes
outer failure handling and preserves the original exception/status and sticky
refusal; it cannot become a receipt. Missing/invalid metadata, unavailable fd3,
short/failed output or a line exceeding its grant disable only diagnostics,
without retry or alternate output. Failure/refusal paths remain source-audited
and UNEXECUTED here. Native attribution and cap resolution remain UNVERIFIED;
portable success cannot establish native/package/archive/install/launch acceptance.

Native build16 (`39521557858`, attempt 1, source `a17cf29`) completed both EXEs and
COLLECT, then logged Vite's 4695 modules before silence and six-hour cancellation;
artifacts were absent and cause remains UNKNOWN. The unchanged-source portable
JOB5026 at `d723ad06` completed the actual npm producer with exit 0 in 111.3826 s
and accept-build with exit 0 in 16.7244 s on Linux Node 24.19.0/npm 11.17.0.
Its retained helper timing included 153 snapshots (19.4324 s total), publish-build
(29.1517 s) and complete-build (23.6445 s); these externally traced intervals
include startup/validation/tracing overhead. Native-only asset context/source
validation was unexercised. This evidence does not establish native root cause,
a performance fix, Darwin timing or package/launch acceptance.

### Named helper deadlines and owned cleanup

`packaging_supervisor.py` is the packaging-local standard-library owner used by
Node custody, the Bash build adapter, archive manifest verification and the
release verifier. Its finite operation table refuses unknown labels. There is
no timeout override or operation retry. Clocks begin before child launch and
include initialization, transport and private control handshakes.

| Named work | Seconds |
| --- | ---: |
| Asset/freezer/web token-field; freezer/web fail; internal failure persistence | 30 |
| Web read-input, compile-begin, compile-end, snapshot | 120 |
| Web prepare/begin | 300 |
| Other enumerated asset/freezer/web stages, embedded notices, manifest collect/verify | 600 |
| Verifier preflight/native/resources/catalog/trust/inventory/archive/reconcile | 300 |
| Verifier licenses; frozen-entrypoint diagnostic outer | 600 |
| Existing capture and verifier inspection tools; failure diagnostic collector | 60 |
| Build log finalization after finish/EOF | 10 |

Internal failure persistence is additionally clipped to the original remaining
operation clock; an unsupervised PyInstaller import has no external30s timer.
The verifier's direct `ar -p` is specifically outer-contained by native300s;
trust observations retain their existing60s arguments within trust300s. The
seven frozen diagnostic calls retain60s each within the600s outer. These are
not per-tool registered descendant-cleanup claims. Manifest validation bodies,
notice texts, input guards, complete-build context passes/live reopens and all
original read/JSON/diagnostic caps remain unchanged.

The actual parent may signal its child group only while holding the positively
unreaped direct-child handle. It disarms before every poll/reap and rearms only
on a confirmed still-running result. Exceptional construction, ECHILD and
ambiguous control never rearm. Open output pipes keep an exited leader pinned
until cleanup, including resistant pipe holders. EOF with a live leader follows
the separate disarm/poll/rearm path. Private registration informs settlement;
it gives no other parent numeric kill authority. No post-reap kill or global
process scan occurs. Group absence, EOF and actual status are observations, not
proof of global descendant quiescence; parent loss/escape can leave cleanup
UNKNOWN and must never be called complete containment.

The relay retains pending input/output across retryable nonblocking readiness
loss, including stdout/stderr/fd3 sinks that alias one pipe; partial writes
advance only the bytes delivered. These retries consume the original clock.
Secondary and terminal diagnostics make only a best-effort nonblocking attempt
within the existing cleanup window; unavailable diagnostics cannot replace the
computed status or delay return by waiting for a sink. Borrowed stdio flags are
restored after their last use. CLI error diagnostics likewise never wait.

Failure attribution adds at most512 advisory stderr bytes per relay or verifier
inspection invocation, separately from the unchanged65536-byte custody budget,
its upfront1024-byte reserve and3072-byte snapshot grants. Each invocation has
one first-error slot and one settlement slot, each limited to256 bytes including
the newline. Slots are consumed before classification/output, even when either
fails; there is no queue, retry, additional clock or production option.
`PACKAGING_HELPER_FIRST_ERROR` is attempted immediately at the first existing
caught-error boundary, before error cleanup can be interrupted by an outer owner.
It contains only owner (`relay` or `inspection`), phase (`setup`, `launch`,
`relay`, `inspect`, `kill`, `reap`, `settle`, `close`, `flags`, or `unknown`),
category (`lifecycle`, `timeout`, `os`, `value`, `subprocess`, `interrupt`, `exit`,
or `unknown`) and numeric errno (a positive signed32-bit integer, otherwise0).
It never formats exception text/repr/tracebacks, paths, arguments, environment,
tokens or user content. Classification and emission are both best effort;
secondary failures cannot replace the original error or result.

`PACKAGING_HELPER_SETTLEMENT` is attempted at the relay's existing unresolved
boundary, or the inspection's final error/timeout/interruption boundary. Its
fixed0/1 fields report `control_unknown`, outstanding `nested`, output `complete`,
observed group `absent`, and `code_known` (the local code was returned), plus
`child_known`, `child_zero`, `child_nonzero` and `child_signal` from the actual
parent-stored returncode, without polling. A known signal is also nonzero.
Inspection additionally reports `error`, `timeout` and `interrupted`; relay-only
control/nested fields default to0 there, while inspection-only fields default
to0 for relay. Relay settlement precedes borrowed-flag restoration, as does the
original unresolved message. These bits describe that observation, not a native
root cause or global quiescence. No added message is emitted on an ordinary
successful or settled nonzero child outcome. Unavailable/truncated diagnostics
prove neither successful cleanup nor native/package acceptance. Build21's
native preflight125 remains unexplained by its original collected log.

The first caught signal is latched through error and final settlement, including
handler restoration, and the result is selected after restoration. With no
earlier observed failure/deadline, it returns the conventional signal result
even after a successful child poll; an earlier primary cause remains unchanged.
The parent uses the genuine nonzero status already stored by its child poll or
reap, including a child signal, before considering a later caught signal,
exception or cleanup result. This applies before the caller receives that
status and when reap subsequently raises; unobserved kernel exits do not imply
an earlier owner observation.

One shared5s outer cleanup allowance covers TERM (at most2s grace), held-child
KILL, drain and reap/closure. Asset capture retains its stricter60s/0.25s/1s/1s
schedule. Node has an independent D+10s SIGKILL fallback; failure is sticky and
never admits a partial reply. The Bash3.2 adapter preserves original stdin and
heredocs through asynchronous launch, assigns a token only after accepted status
and bounded reply, and retains command-substitution trailing-LF behavior. Its
same-module guardian owns the worker; D+10 fallback and D+12 timed observation
slots never give Bash bare-PID kill authority or an unconditional wait.

Finish retains the original npm/helper/signal status while attempting secondary
freezer30s, web30s and diagnostic60s persistence independently. Tee retains the
original build.log and stdout sinks; after writers close, its owner allows7s
drain,1s TERM and remaining2s KILL/drain/reap within10s (shell observes at most12
slots). Primary deadline124, cleanup-only125, actual child signals and existing
nonzero failures remain distinct. Secondary failure cannot replace a primary.
One600s helper plus ordinary cleanup/finish/logger allowance is750s, or780s
with guardian/caller fallbacks; neither is a total-build or hard OS walltime.

Compilers, npm producers, PyInstaller itself, compression, tiny scalar/environment
checks and file operations remain workflow-only. This helper correction grants
no native run or workflow acceptance. Build preflight uses a synchronous
substitution: parent traps can be deferred until its300s+5s return. A late signal
can leave an already-written one-shot marker; failed transport/status still
withholds acceptance. Uninterruptible kernel I/O and scheduler/parent loss can
exceed observed bounds. Actual Darwin Bash finish/logger, native freezer and
archive/notices/hash/ZIP acceptance require their real native venue; portable
relay checks do not establish those outcomes. Native18's aggregate cap and the
native17/19 unknown stall causes are not resolved by these deadlines.

</details>

## Managed client native engine (PR1a)

The separate Mac `tsnet-bridge` archive now exposes `tsnet_init_managed`,
`tsnet_up_managed`, `tsnet_cancel`, and `tsnet_conn_dial_managed`. Swift managed
lane selection is implemented in PR1b; Keychain custody and join UI are the next slice.
Legacy init remains ephemeral; legacy Start starts the engine without waiting
for Running/IP. Managed selection makes both legacy dial exports refuse `-17`.

Managed init only validates/configures; pass a trusted explicit HTTPS control
URL, stable hostname, and absolute
`~/Library/Application Support/ai.happyranch.HappyRanchApp/ManagedTailnet/<UUID>`
(expand `~` before calling). The native boundary validates the literal path,
private owned directories/files and exclusive lock. Fresh profiles take one
explicit enrollment key. Up persists `submitting` before networking and uses
one deadline capped at 120 seconds for Running, enrollment-engine close/release,
same-state empty-key reopen, Running again, and durable consumed-marker commit.
Saved membership always uses an empty key. Interrupted `submitting` state may
only be checked by an explicit empty-key init/Up; missing or conflicting state
refuses. No enrollment key is persisted by the bridge or included in errors.
Cancellation can leave remote enrollment complete; it never replays the key.
Cancel closes traffic; Close settles engine ownership before another init.
An Up published while Close is pending is canceled before network start, and
Close invalidates the selected engine generation before teardown.

Managed TCP resolves exact current peer IPs/full map DNS names using embedded
status only, checks the engine's exact peer route/address/key, pins the first
peer key, and calls the captured netstack TCP callback directly. Post-dial,
handle admission and each write recheck peer/generation. `-17` means unsafe
initial target; `-18` means peer lost/changed and requires reconnect/fresh pairing.
There is no OS-DNS or system-TCP fallback and no atomic control-plane revocation
guarantee. Connector authorization/revocation remains authoritative.

Native tests use the existing Go module with Go 1.23.12 (also on Linux):

```sh
cd app/mac/tsnet-bridge
GOTOOLCHAIN=local go test -mod=readonly -v ./...
GOTOOLCHAIN=local go vet -mod=readonly ./...
```

These local cases cover refusal, state admission, cancellation and bounded
unreachable enrollment. Real enrollment/empty-key reopen and N1–N6/P1 require
an authorized disposable tailnet; Swift entrypoint/sink tests belong to PR1b.
Passing local cases do not establish those live-network or macOS results.


## Managed ClientBridge lane (PR1b)

`ClientBridge(..., lane: .managed)` explicitly selects the persistent embedded
engine. The default `.diy` keeps “Connect to Remote Runtime” over system
Tailscale/NWConnection. GUI developer environment enrollment/transport settings
are removed: `HAPPYRANCH_TSNET_AUTH_KEY`, `HAPPYRANCH_TSNET_CONTROL_URL`,
`HAPPYRANCH_TSNET_HOSTNAME`, and `HAPPYRANCH_TSNET_TRANSPORT` do not select or
configure a GUI connection. Managed failure never switches to DIY.

PR2 calls `joinManagedNetwork(key:controlURL:hostname:stateDirectory:)` only after
successful login-Keychain deletion. `ManagedEnrollmentKey(taking:byteCount:)`
takes ownership of a malloc/calloc allocation; the positive byte count covers
the entire initialized allocation including its final NUL. The caller must
neither access nor free it afterwards. No enrollment-key String API is supplied.
The bridge checks bounded NUL termination, wipes with `memset_s` before
free on all exits, and wipes immediately after configure-only native init,
before Up. This is custody minimization, not forensic erasure. The bridge never
reads enrollment configuration from the environment or publishes raw native
errors. `resumeManagedNetwork` explicitly uses a one-byte empty key.

One serial native owner runs init/Up with a single 120-second Up bound.
Cancellation latches via `tsnet_cancel`, rejects late callbacks, settles Close
and outstanding dials before releasing ownership. Busy attempts refuse without
replay. Cancel/timeout can leave enrollment complete and the key consumed.
Disconnect closes traffic and retains the saved profile; another attempt is
explicit. Target host/port are immutable: changing either requires a new bridge,
empty-key membership reopen and fresh pairing. Native peer-change `-18` closes
the engine/pin and discards the pairing credential; `-17` (not a current peer)
and `-18` have distinct fixed errors, separate from pairing 403 and unreachable.

Pairing uses the managed-only dial, partial writes and bounded (64 KiB)
fragmented HTTP responses under one maximum 30-second deadline. Timeout or task
cancellation closes the handle; the pairing code is never retried. The first
managed remote dial is pairing. HTTP, SSE and health probes
then share the same managed dial/read/write/close boundary. Client WebViews use
AppScheme and inherited helper pipes, without a local runtime listener. The app publishes CLIENT online only
after a successful runtime health request through the paired bridge.

From `app/mac`, the existing Mac venues are `swift build` and `swift test`.
`ClientBridgeTests.swift` retains the DIY pairing/forwarding keepers and adds
explicit-lane, refusal, fixed-error, audience-change and owned-buffer cases.
An unjoined refusal is lane-admission evidence only. Running-engine N1–N6,
P1 encrypted success, fragmentation/deadline with a real managed peer, and
zero-byte sinks require an authorized disposable tailnet and native archive.
They are NOT RUN on Linux. Buffer non-reuse is observable in Swift tests;
zero-before-free is source reviewed, not observed after free or through a
production test hook. Keychain/UI/screenshots remain PR2; release pins and
owner-run signing remain PR3. No manual main-only Mac workflow is dispatched.

## Managed join and pairing screen (PR2, superseded)

This historical manual-managed UI description is superseded by the single-invite
5c flow above. Its model compatibility seams/tests remain; the current home form
does not expose URL/key or separate pairing-code entry.

In the existing CLIENT “Connect to Remote Runtime” form, DIY Tailscale remains
selected by default. Select Managed network explicitly. Enter a trusted HTTPS
control URL, enrollment key, home peer address/full tailnet DNS name and nonzero
port, then Join Network. The home target is entered before joining because the
existing ClientBridge binds it immutably; it stays frozen through pairing.
Pair & Connect becomes available only after confirmed native join. Pairing alone
is offline; authenticated runtime health publishes online. Five-second managed
health checks distinguish access denied/expired (401/403), unreachable and native
unsafe-target/peer-change errors. A session loss shows reconnecting, then
unreachable. These do not assert revocation. The user must explicitly confirm
“Device was revoked / Rejoin”; that closes traffic, discards pairing authority
and writes a private nonsecret resume block. The confirmation identifies the
active membership while connected, or the explicitly selected saved membership
after disconnect. Its displayed hostname, UUID and control server stay bound to
the membership marked; failed persistence keeps that same membership blocked
through refresh in this process. Fresh recovery uses a new profile,
fresh enrollment key and fresh pairing approval.

Enrollment custody uses only the existing file-based login Keychain, generic
password service `ai.happyranch.HappyRanchApp.managed-enrollment`, UUID account,
synchronizable=false, default creator ACL, no access group or secret metadata.
Data Protection and accessibility attributes are omitted. Add is scoped to the
opened login Keychain; reads/deletes use its explicit search list. No entitlement,
provisioning or signing policy changes are required. Security work is serialized
off MainActor. The private SecureField is cleared synchronously on submission
and disappearance; draft/key text is never restored or published in AppDelegate.
One staging Add is followed by CopyMatching into owned C storage, successful
exact Delete and absence confirmation, before ClientBridge init/Up. Errors gate
network with fixed unlock/access guidance and no plaintext/defaults/file fallback.
All owned allocations are wiped before free, including failed deletion and
cancellation; ARC/String/Data/Security and OS copies preclude forensic-erasure
claims. No enrollment value enters logs, error detail, argv or environment.

Managed selection first enumerates metadata, deletes each exact stale service/
account item and confirms absence. Late Security results settle before another
action; cancellation awaits the existing native teardown queue. No automatic
retry, key replay or interrupted resume occurs. Check Keychain and saved profiles
is explicit. Select a saved UUID profile and Check saved membership to use an
empty key; native validation still owns the marker/state/lock decision. Unknown,
missing or unsafe saved metadata refuses resume; fresh-key enrollment into a new
UUID remains available without adopting that historical state. Disconnect retains membership. Remote
registration may have completed after cancellation; operator removal may be needed.

Run `swift build` and `swift test` from `app/mac` on an authorized macOS host.
`EnrollmentKeyStoreTests` uses synthetic items in the real **disposable** login
Keychain and requires no preexisting app service items and no app running. It
never locks a real user's Keychain or modifies its ACL/search list. It observes
absence before owned-key consumption, multi-account cleanup and canceled custody.
`ManagedJoinTests` covers validation, state/action gates, truthful errors, health
transitions, fresh nonsecret identity and DIY defaults. Existing ClientBridge
real-listener pairing/forwarding keepers remain, with health category assertions.
These tests and Swift build are NOT RUN on the Linux PR2 maker host; source
review is not execution, ACL proof or zero-before-free observation.

Native capture checklist (later authorized macOS GUI session, disposable inputs,
no secrets/codes visible): open this same form and capture draft, Keychain check,
ACL waiting/denied, locked/unavailable Keychain, joining, joined, pairing, paired
health check, online, reconnecting, unreachable, pairing-code refusal, join refusal
(used/expired/invalid keys share one honest message), -17, -18, canceling,
interrupted/relaunch/saved-membership check, confirmed revoked and fresh recovery.
Use actual operator/OS/network actions; there is no screenshot-mode flag or test
state injection. `managed-join-status` is an accessibility identifier on the real
status text. Native screenshots, actual locked/ACL/deletion-failure behavior,
private-cell join/relaunch/revocation and memory-wipe execution remain NOT RUN.

The existing manual `build-mac-app.yml` uses reviewed `source_sha`/`source_tree`
on macos-15 and builds the real archive/app, but does not run `swift test` or
capture GUI states. It was inspected, not dispatched. Existing Jenkins native
probe suites are bounded allowlisted probes. The `supervisor` suite compiles all
Swift app/test targets with weak stubs, then runs the six selected classes listed
above, including join, revocation and scratch login-Keychain custody; it does not
capture GUI states. The Mac mini was
online at read-only inspection. No Jenkins app-build job is installed, signing
remains disabled. A later
owner decision is required for any native run. PR3 retains release pins, source/
resource hashes and the existing owner-run signing route.

### Managed Go health export (THR-327 A3a)

`tsnet_health_json(timeoutMs)` returns one compact, allow-listed v1 JSON record
(≤2 KiB), or NULL with fixed `Managed health unavailable`. Free successful
results with `tsnet_free_string`. It requires a running managed engine; legacy
and uninitialized engines cannot export it. Positive timeouts are capped at
10 seconds; nonpositive values use 10 seconds, including waiting for another
health call. Cancellation/close invalidates outstanding results.

Each successful up creates a fresh shared `tsnethealth.Runner`. The first
successful export is `join`, later exports are `on_demand`; failed calls retain
the probe's ten-minute cap. Probes use only the current DERP map (5 seconds,
one in flight), and each call makes at most one disco ping (3 seconds). Only
the pinned home peer is selected; before the first managed dial the peer is an
empty placeholder. Keys, addresses, AuthURL, other peers and raw health text
are excluded. Health serialization uses a separate cancellable gate; the engine
lock is released before LocalAPI/probe/ping I/O, so dial/cancel/close can proceed.

The module uses `happyranch/tsnethealth => ../../shared/tsnethealth`; the full-tree
export in `scripts/build-app.sh` preserves this path. Notice collection exempts
only this exact first-party replacement and retains all third-party obligations.
Swift calls this export off the main actor with a 10-second bound. The managed
connection form shows one privacy-safe line (direct kind or relay region, RTT,
and UDP-blocked warning), hidden when unavailable. **Check connection** refreshes
on demand and is disabled while a request is in flight. Refresh also runs every
60 seconds while that form's hosting NSWindow is visible, unoccluded and not
minimized, and its SwiftUI scene is active. Disappearance or loss of eligibility
cancels the cadence; an already-running bounded call may finish. No background
refresh runs. The Go export still labels cadence calls `on_demand` after `join`.

Diagnostics displays and exports `tsnet_health`: the full latest successful
cached v1 record as a JSON string, passed through DiagnosticsRedactor, or the
explicit string `unavailable`. Export never waits for a network probe. The cache
can be older than the current connection; use its `at` timestamp. Native
archive/app linkage remains a Mac build check. Focused macOS tests:
`swift test --package-path app/mac --filter TsnetHealthRecordTests`.


## MAC-4b: app-owned close, Quit and updater gate

Founder THR-387 seq178 option A; TASK-19576 R1/R2. `MacAppLifetime` owns one
reservation across actual Main-window close, AppKit Quit and Sparkle. Main close
maps to ordinary Quit: stop the same owned local child synchronously, observe
exit/settle the supervisor, close Main and its shared dialogs/revoke AppScheme,
then complete AppKit termination. Remote selection does not change local child
ownership. External daemons and remote Host services/grants/saved access are not
stopped/revoked/removed. Connection presentation close retains its operation;
active candidate, protected-save/cleanup custody and local mutations hold exit.

Native actual-effects confirmation comes first, with Cancel as Return default,
frozen launch-locale EN/zh-CN copy and a single token-bound response ingress.
Missing Main/conflicting sheet, abort, timeout or Cancel ends an unstarted
attempt. Only then does native send `app.lifecycleRequested` to the current
admitted subscribed Main; the shared web Keep editing / Discard gate owns all
Main/Settings/detached unsent draft generations. Pending/unknown saves cannot be
discarded. No summary/subscriber means no queued event or automatic replay.

The matching gate-bearing `app.ownersChanged` reply is synchronous: final
current-document/target/generation/process/custody recheck, then either a string
`effect:none` refusal (ordinary saving can resume) or success ACK followed by
effects. No human prompt, await or I/O occupies the unchanged 5000 ms shared
receipt deadline. Lost/unreadable receipts keep the existing save hold; ACK is
not exit success. Consumed/incomplete effects retain native ownership across
retirement/reload and cannot replay. When idle requires fresh observation,
reservation, native consent and the current web gate.
Native child tests wait for the consumed lifetime reservation to finish before
checking final exit/close/release effects: the ACK may resume JavaScript during
the stop's nested run loop. Replacement-document tests with retired unknown
saves synchronize relay/subscription admission without waiting for a lifetime
anchor; that anchor intentionally remains unavailable. This changes no exit
policy or receipt deadline.

Wire mapping: Main close = `close`; ordinary Quit and install-on-Quit = `quit`;
Sparkle install-and-restart = `relaunch` because Sparkle performs that launch.
Install-on-Quit never calls the relaunch-install callback. This wire action does
not enable Mac recovery Relaunch: `app.relaunch` has no handler and Mac status,
state changes and locale publication omit `app_relaunch` consistently. App-side
version mismatch keeps guidance + Recheck and says to update, quit and reopen.
Linux's supported Relaunch behavior is unchanged.

Mac recovery Relaunch, post-exit handoff, packaged C/K declaration and its
reader/validator are **deferred by founder THR-387 seq178**, requiring separate
later approval. No LaunchAgent/keep-running, daemon/security, dependency,
packaging or CI/build-trigger change is included. The finite model is in
[mac-app-lifetime](../../docs/specs/formal/mac-app-lifetime/README.md).

Focused Linux transport/render keepers (after `cd web; npm ci`, then repo root):
`node --experimental-transform-types --test web/scripts/mac-local-relay.test.mjs web/scripts/local-service-page.test.mjs web/scripts/native-owners.test.mjs web/scripts/owner-registry.test.mjs web/scripts/native-recovery.test.mjs`.
Native `MacAppLifetimeTests` and the existing serialized `UpdateGateTests` run
in the unchanged unfiltered app-scheme XCTest and Swift Testing venues. Native
compile/execution, real sheets/focus/VoiceOver, built-SPA EN/ZH/200% screenshots
and exact-head Mac build/QA are NOT RUN on the Linux maker. No Mac/Jenkins build
is triggered before independent review APPROVE at the exact head.


### P3-A: gated attachment Save and transport

P3-A follows `docs/specs/linux-attachment-bridge-v1.md` on PR #2020: the same
`attachment.save`, `attachment.cancelSave`, `attachment.saveProgress`, v1 fields,
terminal results/error codes, private path/UUID/name/size limits, and conditional
`attachment_save_version:1` status capability. The existing
`happyranchConnection.call(command, JSON-string)` facade and current Main
context admit calls. `AppScheme`'s `attachmentSaveEnabled` defaults false; no
shipping constructor or launcher enables it. Disabled calls return
`unsupportedCommand`; no capability is added to ordinary status. No web adapter
or product media path is implemented by this slice.

Mac differences from Linux:

- NSSavePanel keeps its system replacement prompt. That prompt returns a URL,
  not the inode/mode/size/mtime it inspected. After it returns, a worker opens the
  selected directory once, follows a directory symlink once, and snapshots the
  final component without following it. An existing regular single-link file
  needs a **second native question**, bound solely to this snapshot. Keep existing
  file is the default, in English and Chinese. Declining returns to the chooser
  and takes a fresh snapshot. No GET, partial or filesystem probe precedes
  consent. A new arrival at an initially free name is preserved.
- The same retained folder descriptor survives folder rename/move and linked
  Downloads. Darwin `renameatx_np(RENAME_EXCL/RENAME_SWAP)` is exercised with owned
  empty siblings before the first GET. There is no weaker rename/overwrite
  fallback. Unsupported filesystems return `filesystemUnsupported`; uncertain
  random siblings may remain rather than deleting an unproven entry.
  HFS+ and FAT destinations are refused before download with `filesystemUnsupported`.
  Before creating any file, `fgetattrlist` on the retained directory requires valid
  persistent-object-ID, exclusive-rename and swap-rename capability bits. Missing,
  unknown or unreadable capabilities refuse without a partial or probe file.
  If creation succeeds but the initial descriptor identity read fails, Save
  closes that descriptor and reports `cleanupUncertain` without unlinking an
  unproven path.
  The existing live rename/identity probe remains a second check; any failure to
  clean its owned files reports `cleanupUncertain` even if preflight already failed.
  The [Apple SDK declarations](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/sys/attr.h)
  define the capability/valid arrays and these bits; Apple's
  [APFS guide](https://developer.apple.com/library/archive/documentation/FileManagement/Conceptual/APFS_Guide/ToolsandAPIs/ToolsandAPIs.html)
  documents the safe-Save rename APIs. The
  [LP64 libc declaration](https://github.com/apple-oss-distributions/Libc/blob/main/include/unistd.h)
  takes the descriptor, attribute-list/buffer pointers, size and UInt32 options.
  APFS is expected to advertise all
  three requirements, HFS+ persistent IDs without swap, and msdos neither
  persistent IDs nor swap. These are capability assumptions, not new-head Mac
  observations; admission always uses actual valid bits and the live probe.
- Completed bytes are checked against SHA-256 both during transfer and by a
  bounded reread of the destination descriptor. Full completed identity includes
  device, inode, type/mode, single link, size and mtime. It is retained before
  reread/sync and checked through publication, displaced-file disposal, rollback,
  cleanup and the final directory sync. File sync uses `F_FULLFSYNC`, with `fsync`
  only for unsupported-operation errors; directory sync uses `fsync`. A failed
  publication sync or ambiguous rollback is never Saved. Disposal moves to an
  exclusive random quarantine name, verifies there, then unlinks. No uncertain
  entry is removed. The same-user race limits in the Linux contract apply.
- Scoped local reads use a raw Network.framework loopback connection. URLSession
  folds duplicate headers and hides trailing bytes beyond Content-Length, so it
  cannot certify exact EOF. Ordinary local API requests retain URLSession.
  Scoped raw local/remote framing accepts repeated identical `Connection: close`
  only; duplicate representation/framing fields remain invalid. Actual length,
  encoding, range and ETag reach the reader; ordinary SSE framing stays filtered.
- Save is a native worker independent of viewer lifetime or subscriptions.
  Cancel/committed target replacement/local service change/navigation/close end
  it; candidate changes and viewer close do not. Every decision wait is settled
  directly by cancellation before optional UI dismissal. No worker awaits a
  MainActor hop. Filesystem snapshot/open/probe/write/rehash/sync/publish/cleanup
  run on one dedicated serial Dispatch queue per Save; the async coordinator
  never runs those blocking calls on Swift's cooperative executor. A stalled
  disk does not occupy the executor needed for timeouts, other Saves or native
  cancellation. Application termination cancels all workers before joining
  their native completion group; publishing that already won finishes disk
  reconciliation. An outstanding kernel filesystem call must return before its
  original worker can close its descriptors; shutdown does not abandon custody.
  Panel/question adapters are fakeable without display. IDs remain remembered
  across target/service/connection retirement (256 per document); only document
  retirement/app close resets them. Terminal completion clears/dismisses only
  its exact state object, while its original terminal reply remains independent.
  Cancel and retirement both release a prepublication operation immediately;
  both retain a publishing winner until reconciliation completes.

The first complete 206 fixes size and exact SHA-256 ETag; later slices send
If-Range. Maximum slice is 2 MiB; known empty alone uses zero-byte 200; no HEAD.
The reader captures its selected transport, including remote credential/attempt
identity and the local credential from its first authenticated health response.
Credential rotation refuses the Save; it never adopts a restarted service token.
Ordinary document startup stays `target_starting` until selected-transport health
admission completes; Save before then rejects with bridge `stateChanged`.
`localServiceWillChange` retires old Saves with terminal `targetChanged` and
sets `localInterrupted`; Save during restart rejects `stateChanged`. The new
transport is health-probed before `localServiceDidChange` can publish ready.
At the raw reader boundary, a target captured before any health pin fails
`ownerChanged` without a credential lookup or GET. A token differing from its
captured pin fails `targetChanged`; credential lookup failure and HTTP 401 give
`authenticationRequired`. A later health call cannot upgrade an already captured
target. These closed failures never replay to the new service. Scoped reads return a
cancellable transfer before token-file lookup on a blocking Dispatch worker.
The original read deadline includes lookup; cancel/retirement/timeout frees the
Save and read slot without waiting for that worker. A late lookup rechecks
cancellation, admission/deadline and equality with the captured pin before dial.
A blocked token-file syscall may outlive the Save; it retains no destination or
Save worker. Ordinary health/token lookup behavior is unchanged.
The final send admission also checks cancellation and the absolute retry deadline. It never retries on another target. Headers allow If-Range only for
private attachment GET and file proof only for private attachment/capability GET
and operation check/store PUT. No idempotency header is invented.

Only exact 429 `attachment_stream_busy` plus Retry-After 1, and exact 503
`attachment_reads_busy`, retry: four attempts at most, one second apart, inside
one original 15-second deadline. The initial hash/header allowance is 120s;
late busy replies have already spent the retry deadline. 502 does not loop.
Four process-wide reader slots refuse a fifth immediately and release before
backoff. Ordinary 128 MiB response, 64 MiB request and SSE policies remain.

Application buffer accounting: each yielded event is at most 64 KiB. Ordinary
traffic retains 32 queued items and **2 MiB queued byte credit**, releasing credit
when dequeued; its current consumer may separately hold one 64 KiB piece.
Scoped attachments count both queued and currently consumed events in **1 MiB**,
including header strings. Local/DIY Network.framework readers park their next
receive until there is room for two events/128 KiB (one receive's maximum header
and body output); the managed blocking reader waits on the same byte/item
condition. Dequeue releases credit; cancel/app close directly wake callback and
condition waiters. No main run loop or later UI callback is required. Retry wait
also uses a cancellable native decision, independent of an installed Save task.
Overflow/dropped events remain a final failure guard and ordinary traffic keeps
that failure behavior. Peak credit is exposed by `AppAPITransfer`.

A Save holds one reserved 2 MiB assembled slice. The queue/current event budget
is 1 MiB; raw receive, managed C buffer, parser pending storage, parser event
and forced owned event copy together allow a conservative 512 KiB. Disk reread
uses a 64 KiB array plus 64 KiB Data; hashing/writing the slice borrows its Data
storage. Even conservatively counting assembly and reread at once gives 3.625 MiB
of application byte storage per Save, leaving 4.375 MiB inside the 8 MiB limit.
Remote PUT sends header and existing body separately rather than copying a 2 MiB
body into a second encoded request. Framework allocation/RSS and Mac URLSession
behavior still require native measurement; static accounting is not that proof.

P3-A coverage additions include a full 2 MiB slice emitted in 4 KiB pieces to a
deliberately slow file consumer, the ordinary 32×64 KiB allowance, direct wake of
both credit waits, cancellation/target/document/app retirement in every native
prepublication state, real reader retry-wait cancellation, publishing-winner
reconciliation, local health/credential admission, consented replacement and
changed-destination rollback. A real facade test removes the viewer DOM and
unsubscribes progress while Save remains in flight; it asserts saved bytes and
no delivered progress. Its native panel uses the brief-authorized fake UI adapter.
Round 5 isolates `AttachmentSaveBridgeTests` in a fresh XCTest process, then
runs the complementary remainder in another process (`swift test` with
`--enable-xctest --disable-swift-testing --no-parallel`, first
`--filter HappyRanchAppTests.AttachmentSaveBridgeTests`, then the matching
`--skip`). Every inventoried case must still start and pass exactly once; no
case is omitted. Both selections share the original 570-second XCTest budget,
and Swift Testing runs independently after either failure. Per-selection
stdout/stderr, command and timeout diagnostics stay in `mac-native-xctest.json`
under `invocations`; `library_exit_code` covers both, while legacy top-level
command/stream fields describe the latest invocation. Production workers remain
closed after real app termination. The earlier real-quit fixture had closed
that process-wide registry before the Save suite in run 3. The facade test also
retains a bounded promise rejection and panel count if it fails before GET.

The app-scheme suite creates its own 128 MiB APFS image under job scratch,
mounts it there with `hdiutil -nobrowse -noautoopen` and runs a 64 MiB native Save.
A bounded, actually written filler leaves 4–16 MiB free (recorded before/after),
less than the 64 MiB transfer while leaving room for preflight. The native test
also asserts free space is below the transfer size. It requires `diskFull` (or truthful `saveUncertain`/`cleanupUncertain`), never Saved,
an unchanged existing file and no owned partial. A second 64 MiB FAT32 image
checks `filesystemUnsupported`, no GET and no overwrite. Run 4 exposed the old HFS+ preflight refusal and FAT EACCES fixture defects;
run 5 passed the APFS disk-full case but FAT returned cleanupUncertain and left
an owned file. Rename-unstable identity is a source-supported inference; the
exact failing inode comparison was not logged. The new capability preflight
and strengthened no-allocation assertion remain NOT RUN on Mac; missing fixtures fail the suite while
the ordinary test libraries still run. Outside this suite, that fixture test
reports an explicit environmental skip. No sudo, Finder or install is used.
Cleanup reconciles even a failed attach by exact image path, detaches only its
own devices and deletes the image after verified detach, including after a test
failure. Failed detach preserves the image/scratch inside the suite and fails
cleanup; suite scratch deletion never crosses an outstanding mount. The job's
outer EXIT trap still removes its scratch, so this is not job-level preservation.

Images use blank read/write `-type UDIF`, `-layout GPTSPUD -fs APFS`
for APFS and `-layout NONE -fs FAT32` for FAT, and DOS-safe label `HRSAVEPROBE`. The 64 MiB FAT32 image exceeds
Apple's 32.5 MiB minimum for forced FAT32. Attach explicitly requests
`-readwrite -owners off`; the private mountpoint is created with mode 0700.
Owners-off avoids enforcing FAT's synthetic ownership against the Jenkins user.
After attach, `attachment_volumes` records effective uid/gid, mountpoint uid/gid/mode,
Darwin `statfs` filesystem/flags/read-only/free bytes, and create/remove probe
outcome/errno. A wrong filesystem, read-only mount or failed probe fails fixture
setup with these facts retained. The old receipt cannot identify its mounted owner.
Apple documents [APFS disk image creation](https://developer.apple.com/library/archive/documentation/FileManagement/Conceptual/APFS_Guide/ToolsandAPIs/ToolsandAPIs.html);
the Apple `hdiutil(1)` manual documents UDIF, GPTSPUD, sizes and owners-off.
Each create/attach/info/detach receipt
records argv, nullable exit code, 30-second timeout and at most 4096 stderr bytes;
a failed first image does not prevent trying the second. Exact-image info plist
validation and verified detach still gate deletion. Compiler receipts additionally
archive every captured `error:` line as gzip+base64, independent of the bounded
human-readable context; existing command/artifact limits remain unchanged.

### P3-A: first short-206 media qualification

The existing `SUITE=app-scheme` builds with the scratch-only
`ATTACHMENT_MEDIA_QUALIFICATION` definition and immediately invokes
`--qualify-attachment-media`, **before either test library**. Shipping builds omit
this definition: qualification classes do not compile in, and the argument
exits 2. The probe has no real bearer, remote origin, daemon or web adapter;
P3-B exercises the gated production media owner with synthetic transport. The original unfiltered XCTest and Swift Testing workloads still run
when this qualifier reports a failure. No Jenkins configuration/trigger changes.

`attachment-media-receipt.json` is written independently and refreshed while the
child runs. It survives later tests/builds/timeouts. It records individual
ordered native request IDs, raw requested bounds, capped slice bounds, served
byte counts, acknowledged seek/reached markers, play, direct 90% seek, rapid
paused seeks, deliberately
stalled/abandoned requests, system-encoder availability, and process-tree RSS
samples with attributed WebContent, GPU and Networking PIDs at 16/160 MiB. WAV PCM zeros and MP3 zero
granules are generated without a dependency; H.264/AAC MP4 is generated by the
system encoders. Each codec has a full file-URL control. A failed control means
codec/fixture/venue is inconclusive about slices, never a sliced-media failure.
MP3 fixture decodability and MP4 generation are NOT RUN on this Linux host.

Round 4 diagnostics retain bounded exception name (128 characters), message
(512 characters), the `play()` promise outcome (`not-called`, `pending`,
`resolved`, `rejected`) and its rejection, ready/network state, current time,
finite duration or null plus its original state, and `canPlayType` for every
fixture MIME (including the H.264/AAC codec string). Snapshots precede failure
cleanup, so `paused` describes the failed observation. A pending play promise
has a seven-second deadline; late settlements change only that case's locals.
The classifier retains these fields for each control and scheme case.

The qualification-only app requests regular activation, centers and makes its
window key/front, and records actual visibility, occlusion, key and active state.
Activation is a request, not proof of visibility. The existing `loadFileURL`
directory read grant already covers sibling controls and stays unchanged. Each
source explicitly sets muted/defaultMuted and uses a visible inline element;
metadata preload and the no-user-gesture configuration stay enabled.
These remove plausible harness causes, not establish run 2's missing cause.
See Apple's [window ordering](https://developer.apple.com/documentation/appkit/nswindow/makekeyandorderfront(_:)),
[file read grant](https://developer.apple.com/documentation/webkit/wkwebview/loadfileurl(_:allowingreadaccessto:))
and WebKit's [autoplay guidance](https://webkit.org/blog/7734/auto-play-policy-changes-for-macos/).

Round 5 additionally sets the public macOS 14
[`inactiveSchedulingPolicy`](https://developer.apple.com/documentation/webkit/wkpreferences/inactiveschedulingpolicy-swift.property)
to [`.none`](https://developer.apple.com/documentation/webkit/wkpreferences/inactiveschedulingpolicy-swift.enum/none)
before creating the qualification view. WebKit's
[implementation](https://github.com/WebKit/WebKit/blob/main/Source/WebKit/UIProcess/API/Cocoa/WKPreferences.mm)
disables background RunningBoard throttling and retains the near-suspended
assertion for this policy. This controls scheduling; it does not promise visible
media playback on an occluded desktop. The qualification window also calls
[`orderFrontRegardless()`](https://developer.apple.com/documentation/appkit/nswindow/orderfrontregardless()),
which orders it front even while its app is inactive, without making it key.
The receipt records the requested policy/order operation, reads back the actual
policy per case, and retains actual document/window visibility, occlusion, key
and activation. No synthetic visibility override is used. Run 3 reached ready
state 4 and resolved `play()` in every control/case, but time stayed zero while
the document was hidden and the window occluded. Whether these public controls
restore playback on that host remains NOT RUN; continued hidden/occluded
playback failure stays `HOST_OR_HARNESS_CANNOT_PLAY_MEDIA`, INCONCLUSIVE and
undecided, never a qualified WKWebView negative. Shipping code and the player
choice rules are unchanged.

The first 206 supplies at most 64 KiB, then at most 2 MiB, so crossing one second
of PCM playback requires continuation. Scheme PASS requires all codec controls,
play/seek/pause cases, WAV continuation at both sizes, initial reads <=8 MiB,
bounded slices, direct late ranges without scanning preceding bytes, and abandoned
request stop with no pending owner. Memory needs >=2 samples at each size,
at least two samples containing all three attributed WebKit roles, and <=32 MiB
peak RSS growth for the tenfold size increase. The compile-gated probe uses
checked `pid_t` Objective-C getters on its own WKWebView and nonpersistent data
store, matching WebKit's [MiniBrowser](https://github.com/WebKit/WebKit/blob/main/Tools/MiniBrowser/mac/WK2BrowserWindowController.m).
It checks selector existence, argument count and return encoding before calling;
no KVC or private key exception is used. Missing/zero/changed SPI means not observed.
Sampling cross-checks exact reported PIDs against same-user `com.apple.WebKit.*`
processes absent before launch and gone after exit (including start identity),
never another app's merely contemporaneous WebKit process. Raw PID candidates,
baseline, teardown snapshot and samples remain in the receipt for reassessment.
Private selectors/classes are entirely inside the qualification compilation gate;
Linux parsing and stub typechecks do not establish macOS 14 SPI availability.

Each large-WAV seek has an acknowledged intent, ordered requests/deliveries,
`reached` (including readyState/paused) and `seek_end` marker. Reached alone
never closes the fetch window. After each seek the probe waits up to two seconds
while paused for a target fetch; either seek then has an explicitly labelled
`play_after_seek` of at most three seconds before pausing again (five seconds
maximum fetch observation per seek). Each reached marker requires the real
`seeked` event (within the existing seven-second seek deadline), records `seeked:true`
and the actual paused state. Rapid seeks must remain paused through completion
and the passive two-second window; the separate play window cannot erase a
pause failure. `preload=auto` requests data while paused, with metadata preload
restored for each new case. No fetch at an uncached target remains inconclusive.
The first seek ends before rapid paused seeks begin. Count requested capped
bytes through the first fetch covering or within 5% of the target, and retain
served/raw requested bytes. More than 8 MiB scanned first is a qualified negative;
a target fetch within budget passes. No target fetch within the bound and no
observed over-budget scan is inconclusive. Later buffering cannot turn an already
direct fetch into a negative.
A target already covered by prior delivery, a small file or no observed uncached
request makes that seek INCONCLUSIVE, never an engine negative. Short small-file
cases still prove codec/slice playback; both large WAV cases must independently
supply uncached first and rapid-seek observations to select the scheme.

Only a complete positive receipt selects the bounded scheme. A codec-qualified slice or measured memory/cancellation
negative is FAIL; missing controls, process evidence, child exit or completion
is INCONCLUSIVE: the choice stays `undecided`, with explicit `missing_facts`.
Only a qualified negative selects AVPlayer with AVAssetResourceLoaderDelegate
for P3-B to implement and qualify. The ordered raw events remain independent of
the current classifier so a later review can reassess the same run. The same probe records the first custom-scheme
AVAsset resource-loader offset/length/all-to-end request, then deliberately
refuses it; this is an API fact, not AVPlayer playback evidence.

The additive `result` distinguishes `SCHEME_QUALIFIED`,
`WKWEBVIEW_QUALIFIED_NEGATIVE`, `HOST_OR_HARNESS_CANNOT_PLAY_MEDIA` and
`MISSING_FACTS`. Observed controls that cannot play, policy rejection or hidden/
occluded windows without observed playback yield the host/harness result with INCONCLUSIVE/undecided,
unless another codec has an independently qualified negative. Missing controls
or a control that played but could not seek remain missing facts.
Visibility/occlusion remain diagnostics and cannot invalidate actual playback.
`play: true` requires currentTime to advance by more than one second; the receipt
also records playStartTime/playEndTime and bounded play-after-seek promise/errors. Run-4 replay still stays undecided because
its large-WAV seeks observed no new fetch, despite successful hidden playback.
The exact run-5 event/sample replay also stays MISSING_FACTS/undecided: both
large-WAV seek90 observations pass, but both rapid paused seeks have zero new
requests. Both fixtures retain every original event and sample; the run-5 fixture
also records the source receipt SHA-256. No failed
control qualifies its codec's sliced-media negative.

Portable receipt checks (Python and the existing Node runtime; no Mac evidence).
The embedded case JS runs against a synthetic browser boundary for ordinary
sequences, rejection/timeout diagnostics and late play settlements across source
replacement. This does not execute native media:

```sh
python3 -B -m unittest scripts.mac_native.test_attachment_media_probe scripts.mac_native.test_app_scheme -q
```

Mac run ledger: all six original slice runs were spent under THR-413 seq45.
Founder seq60 authorized four additional runs, rows 7–10; runs 7 and 8 used two,
leaving rows 9–10 for manager-owned P3-B work (10 is the last P3 run). Full receipts
and pinned heads are in [PR #2023](https://github.com/t-benze/happyranch/pull/2023)
and [PR #2100](https://github.com/t-benze/happyranch/pull/2100).

| Row | Jenkins build | Observed result |
| --- | --- | --- |
| 1 | #114 | Production compile error; volume fixture fault |
| 2 | #115 | Test-target compile error; no native test ran; media could not play |
| 3 | #116 | Seven Save-bridge failures; hidden/time-zero media INCONCLUSIVE |
| 4 | #117 | One Save volume failure; media played; late fetch unobserved |
| 5 | #118 | One FAT32 Save failure; media played; both WAV 90% fetches passed; rapid paused fetch unobserved |
| 6 | #119 | Production Darwin integer compile error; nothing ran |
| 7 | #120 | All targets compiled; Save XCTest 8/8 (APFS disk-full and FAT32 refusal), other XCTest 108/108, Swift Testing 585/585; hidden/time-zero media INCONCLUSIVE |
| 8 | #121 (454 s) | FAILURE at d0d06e90: all targets compiled; Save XCTest PASS; Swift Testing 585/585; other XCTest process crashed with SIGPIPE (signal 13) in HomePipeTransportTests.testMixedProtocolVersionRefusesAdmission (passed run 7), later cases NOT RUN; npm ci ECONNRESET, app-scheme page checks NOT RUN; media INCONCLUSIVE/HOST_VISIBILITY_UNAVAILABLE, HOST_WINDOW_NOT_VISIBLE at 8 s, zero media facts observed |

P3-A merged into integration as `f8aec974`; Save's run-7 evidence is native
PASS. Media has no qualified negative. The manager selected the bounded
WKWebView P3-B path using the positive run-5 evidence; qualification gaps stay
explicit. This authoring change starts no Mac run.

1. Reviewed P3-A head, `SUITE=app-scheme`: first media decision/own receipt,
   product compilation, then every XCTest/Swift Testing case and existing
   app-scheme workload. A compile failure needs source correction; a negative
   media receipt chooses the named P3-B fallback; missing evidence stays
   inconclusive. Test failures retain media evidence and need focused repair.
2. Combined reviewed P3-A/P3-B head, same suite with selected media qualification:
   play/paused-seek/retirement plus direct/connector >128 MiB Saves below 256 MiB,
   checksums, real folders/dialogs, memory/slots and source/access faults. Failure
   means the selected path is not qualified; fix its bounded ownership/codec path.
3. Only if needed within the remaining allowance, same suite for concrete remaining
   failures plus installed-shell/filesystem/full-disk cases. No automatic rerun.

The job keeps `ulimit -f 262144` (256 MiB per file). A full
1,000,000,000-byte Save on a Mac is **NOT RUN** in this venue; the limit must
not be changed for this plan.

The bounded lifecycle model is `app/mac/Models/AttachmentSave.tla`; the task file
boundary places it here instead of the generic `docs/specs/formal` location.
Pinned TLC 2.19 completed with exit 0 (182 generated / 112 distinct states,
depth 15); the model README records the recipe and receipt. Its logical
invariants are not filesystem or timing proof.

All Darwin/AppKit/WebKit/URLSession-on-Mac execution, native tests, real dialogs,
filesystem capability/durability/rollback, 130 MiB generated Save and media/memory
observations are **NOT RUN** in the P3-A Linux authoring session. General integration
is SKIPPED (THR-243 seq42); retired units and Product E2E are not run.

### P3-B: gated bounded WKWebView media resources

`AttachmentMediaBridge` serves `happyranch-app://app/_attachment-media/<opaque-id>`
through `AppScheme`. The existing `attachmentSaveEnabled` gate defaults false
in shipping initializers and gates both media commands and resource requests.
No new capability or large-upload admission is advertised.

Admitted Main calls `attachment.registerMedia` with a closed version-1 JSON
object: `targetGeneration`, exact private attachment `path`, strong `etag`,
`sizeBytes` and `mime`. The reply contains `version`, `registration` and `url`.
The existing relay forwards it only after document admission. Native binds the
registration to the current webview/document/target generations and pins the
transport once. Subsequent media requests need no invented frame field or JS
credentials. The bare attachment API keeps its existing target/request-ID checks.
The native adapter does not claim support for a codec just because its MIME is
accepted; actual decoder errors remain errors, unknown duration disables seek,
and play remains an explicit page intent.

`attachment.mediaIntent` accepts exactly `version`, `registration`, `intent`
(`play`, `pause`, `seek`, `retire`). The page controls its media element and sends
intent before play/seek and on pause/abandon. Native never calls play on a read
completion. Pause/seek cancel obsolete reads with Foundation's URL cancellation
error (so WebKit distinguishes cancellation from a general network failure);
page play-promise completions must
also belong to its current intent. Reload/navigation, target/service retirement,
connection loss and close retire every resource and pending callback.

Responses reuse `AttachmentRangeReader`, expected size/ETag, pinned native
credentials, the existing four process read slots, 32-item credit and 64 KiB
events. GET responds with exact short 206/Content-Range/length/ETag, at most
512 KiB (64 KiB at sniff offsets), including for open-ended Range. Suffix ranges,
repeat reads, If-Range and HEAD are supported; HEAD uses registered metadata and
makes no remote HEAD. Invalid/multipart ranges, changed identities and full-200
fallbacks fail. No whole-file stream, Blob or preceding-prefix seek is used.

Four registration slots include retired workers until they drain. Each has one
read plus one replaceable pending request, no waiting-reader queue. Completed
slices are handed once to WebKit; the owner caches no body. At most 2 MiB of
media slice bodies plus the existing four 1 MiB transport queues leave room for
raw 64 KiB receive buffers inside the 8 MiB application budget. Metadata admission
stops at 8 MiB before an explicit play/seek intent. WebKit decoder/cache memory
is separately measured; didReceive is not consumer credit or eviction proof.

The qualifier now exercises this production media owner/reader with synthetic
file-backed bounded transport, while retaining file-URL codec controls and
16/160 MiB WAV process sampling (WebContent/GPU/Networking included). It observes
paused 10/50/90% positions, two rapid paused seeks, bounded post-intent requests,
actual page reload, abandonment and an unsupported track's decoder error.
Round-9 seeked/reached and two-second paused/follow-up explicit-play observation
remain. A preload metadata→auto transition requests paused data at the latest
rapid-seek position. Explicit-play follow-up bytes cannot qualify a rapid
**paused** fetch; absent paused bytes remain INCONCLUSIVE.

Run comparison: run 4 added inactive scheduling `.none`/front ordering and played;
run 7 retained them but stalled. Runs 4/5 also reported hidden/inactive windows,
so visibility alone is not an established cause. Display/session scheduling is
still a hypothesis: run 8 stopped at the visibility gate and observed no media.
The harness requests activation/key/front and yields the AppKit loop for at most
eight seconds, then attempts every media case even if visibility is unavailable.
It records page visibility and native active/key/visible/occlusion facts at activation
and each case start/end, including abandonment and errors. Hidden observations
are labelled in receipt `hidden_page_observations`; only actual play/seek/bytes,
decoder, cancellation and measured memory facts count. Missing facts stay missing.
`HOST_WINDOW_NOT_VISIBLE` still holds the overall result at
`HOST_VISIBILITY_UNAVAILABLE`, with no qualified media negative. The 210-second
child watchdog and 220-second outer phase limit are unchanged.

Run 8's SIGPIPE came from the test peer's unprotected reply writer. Shipping
`HomePipeTransport` already sets `F_SETNOSIGPIPE` on its write fd; the test peer
now matches that protection. Fragmented writes report POSIX EPIPE when refusal
closes the reader; the mixed-version case accepts only that expected write race
and still requires failed admission/inactive transport. A deterministic closed-peer
case checks EPIPE. No shipping transport change was needed. `npm ci` ECONNRESET
is treated as transient: the existing 240-second command uses npm's fetch retries;
no whole-install retry is added because it can replay lifecycle scripts. No Mac
or Jenkins configuration changes accompany these repairs.
The media phase alone requests `/usr/bin/caffeinate -u -t 220`, then terminates
that owned assertion. It cannot unlock the session and changes no system setting,
Mac installation or Jenkins configuration. Private process getters, probe transport,
observers and snapshots compile only under `ATTACHMENT_MEDIA_QUALIFICATION`.

Native XCTest additions cover bounded exact slices/repeats/HEAD, pinned identity,
foreign webview/stale document, four registration slots, the initial metadata
ceiling, a stalled/latest-only queue, cancellation/retirement and no late callback.
`Models/AttachmentMedia.tla` models bounded owner draining and generation fencing.
All new native compile/runtime, codec, memory and filesystem observations are
**NOT RUN** by this Linux author. The next manager-owned Mac run must qualify
them before any enabling decision. MP4 fast-start/tail-moov, MP3 VBR, WebM/Opus
and real local/remote connector codec matrices beyond the existing synthetic
WAV/CBR MP3/H.264-AAC fixtures remain **NOT RUN**; no codec qualification is
inferred from MIME acceptance. The 256 MiB per-file job limit and 1 GB Save gap
remain unchanged.
