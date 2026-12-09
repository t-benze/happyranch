# Shipping attachment page browser venue

`attachment-transport-browser-cases.mjs --group shipping` drives the real
production web build, served by `attachment-transport-venue.py SCRATCH DIST`.
It uses the existing Chrome CDP / Firefox WebDriver runner and loopback proxy.
It never imports the transport probe, a controller, or a React fixture into
the shipping page. There is no new helper or product export.

This is bounded coverage for Q01, Q17/Q17a and Q17d from
TASK-20882's combined plan, against [P11a/P11c and T17](../../specs/2026-12-04-large-thread-attachments.md)
and the [composer contract](../../agent-guides/web-and-cli.md#composer-upload-queue-thr-413-p8).
A command/example here is not an executed acceptance result.

## Prerequisites and isolation

Use a guarded task worktree, Node 24, the locked web/Python dependencies,
installed Linux Chrome and Firefox, and task-owned TMPDIR. Reuse the
[B06/B07 codec environment and media fixture recipe](browser-chrome-and-media.md).
Every Firefox run retains its H.264/AAC and VP8/Opus preflight. Never disable
that preflight or substitute a different codec to obtain a pass.

The shipping queue needs the capability enabled. **Explicit assumption:**
`--shipping` on the venue creator enables large uploads only in its fresh,
disposable synthetic org. It creates an example under SCRATCH and passes that
example to ordinary fresh-org creation, before the org is loaded. The policy
is 20 GB limit / 19 GB warning / 4096-byte free-disk floor, refusing new files
over the limit. This is a tiny-file UI fixture policy, not a production sizing
recommendation. The daemon still has a new private HOME/runtime and ephemeral
loopback port. No live config, runtime copy, enablement, deploy or restart is
involved. Omitting `--shipping` preserves the existing off-by-default venue.
The browser runner refuses `--group shipping` without this venue marker and
refuses `main`, `memory` or `slow` in any shipping-enabled venue.

Use a new SCRATCH and browser `--tmp` for **every browser/group invocation**;
never reuse profiles or a daemon/runtime between groups or browsers. Shipping
gets its own venue. Each `main`, `memory` and `slow` venue has uploads off and
has never run shipping. Fresh profiles alone do not isolate daemon state.
The shipping venue waits up to 90 s for a completed scheduled storage census
whose timestamp follows fixture seeding, recording it in `venue.json`. This
avoids a legitimate `usage_unavailable` Begin refusal against the boot-time
census. It only reads the synthetic DB; it does not change the admission gate.
Allow up to 150 s for the venue readiness file, including fixture creation.
New-thread cases open the real inbox route `/orgs/synthetic/threads`, whose
AppBar owns New thread; the thread detail route intentionally omits that action.
New-thread recipients are `@founder` inside this empty synthetic org, so no
agent/provider is invoked. The selected files are real browser `File` objects
provided through the shipping file input's change event. Their synthetic text
is small; neither a 1 GB upload nor native file-chooser integration is claimed.

## Named cases (each browser)

| Cases | Actual assertion boundary |
| --- | --- |
| `shipping_read_reply_en`, `shipping_read_new_en`, `shipping_read_reply_zh`, `shipping_read_new_zh` | Document-start custody-key `getItem` SecurityError, then actual file selection: Not started/Retry row, exactly one visible localized don't-reload warning **in the relevant composer**, no upload request and no message-send POST. Click/Enter cannot send the refused file-only draft. A later successful storage write leaves the earlier **read** failure unsaved, as contracted. |
| `shipping_bind_reply_en`, `shipping_bind_new_en` | First upload a keeper to Ready through the real service. Arm custody writes only after a second, newly bound op ID appears in `setItem`. Assert Not started/Retry, last journal attempt withdrew that ID, saved keeper unchanged, withdrawn ID absent from daemon DB, no Begin and no file-send POST. With a genuine Ready file present, both Send and Enter are blocked. Restore storage; Remove keeper through UI causes a real changed journal write, clears the warning, and confirms cancellation. |
| `shipping_send_reply_en`, `shipping_send_new_en` | Select small text file, observe one real Begin and DB Ready, then click Send. Assert exactly one DB message joined to its private attachment, original operation bound, matching visible message/chip, exactly one send POST, then open the shipping viewer and assert the original text bytes render. |
| `shipping_reload_reply_en`, `shipping_reload_new_en` | Upload to Ready, reload same tab before Send, reopen New thread when applicable. Original op ID remains journaled, restored row is unknown in the custody panel, daemon operation stays Ready. After initial effects settle, zero automatic Begin/chunk/status/send requests. |

Begin is **PUT** `/thread-file-operations/{operation_id}` in the actual wire
contract. The ledger also recognizes POST `/threads` and
`/threads/{thread_id}/send`; it never mistakes a naming preflight for a Send.
It records API route/method/status/byte counts, never request bodies, auth or
proof headers. Read-only SQLite checks independently observe daemon effects.
The bind case proves ID withdrawal at the journal/DB boundary; it does not
inspect a private controller or attach an operation ID to the DOM. After storage
recovery and census refresh, deliberate Retry must issue exactly one fresh
Begin and **no request on the withdrawn ID**. A failed row retaining its old
operationId would first POST Status on that ID and fails this assertion. The
retried file is then explicitly sent, releasing its live slot by binding it.

CDP `Page.addScriptToEvaluateOnNewDocument` and Firefox BiDi
`script.addPreloadScript` install the storage wrapper in the main realm before
navigation to the app. `installedReadyState=loading`, observed custody reads,
real storage writes and `html.lang` are checked. Only the custody key in
sessionStorage is faulted. Locale uses the app's real saved preference. It does
not rely on CDP's Intl-only locale override. The write fault refuses both
setItem and subsequent removeItem until explicitly restored, preserving the
unsaved interval for screenshots. The read fault has its separately contracted
page-lifetime stickiness; the write-recovery cases assert no sticky warning.

Screenshots are 1440×900: English refused/unsaved/recovered, Ready, sent,
viewer and restored composer states, plus the warning in zh-CN for both
composers. JSON receipts name the screenshots, operation IDs and ledger rows.
Failures also save bounded visible-page diagnostics and a screenshot. A
dialog warning is counted inside the dialog, excluding the inert reply page.

The bind cases wait 65 s after cancellation for the existing service census
refresh before the next admission. No retry budget or product deadline is
changed. Reload cases run last: they intentionally leave two Ready IDs in this
browser's disposable runtime, below the existing five-live actor bound.
The venue teardown retires the synthetic runtime;
no cancellation/cleanup claim is inferred from a tab closing.

## Commands and ownership

Run preparation and the finite campaign as a **durable HappyRanch job** with
`review_required:false`, `persistent:true`; follow the jobs skill's blocked
callback and authenticated terminal-receipt procedure. Do not run the venue
synchronously or leave it unowned. All paths below are private to the current
task; DIST must be built from the recorded exact committed head.

```bash
git rev-parse HEAD
node --version
uv sync --frozen
./web/scripts/setup-worktree.sh
(cd web && npm run build -- --outDir "$TMPDIR/shipping-dist")
python3 scripts/qa/make-attachment-media-fixtures.py "$TMPDIR/shipping-media" --tools-dir "$TMPDIR/shipping-media-tools"
```

The one-group launcher creates SCRATCH exclusively, seeds a fresh daemon/runtime,
runs the unchanged browser runner with `--group`, propagates its exit code, and
stops that daemon in `finally`. `--run-group shipping` selects the synthetic
shipping configuration automatically; every other group keeps uploads off.
The manifest records `run_group`, and the browser runner rejects a different
group. The job's finite supervisor owns the launcher's process group and a
bounded overall deadline. On interruption it sends INT only to that still-owned
group and waits at most 45 s; never use live runtime PID files.

```bash
.venv/bin/python web/scripts/attachment-transport-venue.py "$TMPDIR/chrome-r1-shipping-venue" "$TMPDIR/shipping-dist" "$TMPDIR/shipping-media" --run-group shipping --browser chrome --out /absolute/output/TASK-ID/chrome-r1-shipping --tmp "$TMPDIR/chrome-r1-shipping-profile"
.venv/bin/python web/scripts/attachment-transport-venue.py "$TMPDIR/chrome-r1-main-venue" "$TMPDIR/shipping-dist" "$TMPDIR/shipping-media" --run-group main --browser chrome --out /absolute/output/TASK-ID/chrome-r1-main --tmp "$TMPDIR/chrome-r1-main-profile"
```

For each browser (`chrome`, then `firefox`), run three repetitions of this
shipping / main pair with distinct `r1`, `r2`, `r3` venue/profile/output paths,
then `memory` once and `slow` once, each in another fresh venue. There are 16
independent venues in total. The launcher also forwards `--cases` with
comma-separated names for an explicitly bounded comparison, not full acceptance.
Keep all case bodies/assertions, media fixtures, 120 s main / 900 s other
per-case bounds and cleanup behavior unchanged. Allow a finite campaign deadline
covering both slow groups (about 8 minutes each). Retain every nonzero result;
never retry a failed main cell until it passes or label a timeout as NOT RUN.
On a main failure, retain its per-case detail and, when the job's bounded plan
allows, run the same named case once against the recorded integration base in
another fresh main-only venue. A base failure is pre-existing evidence; a base
pass leaves an open regression. Do not substitute that comparison for a required
candidate cell. F01/F02 remain UNPROVEN/intermittent until evidence establishes
otherwise; isolation is not a causal diagnosis or a product fix.

Maker warning sensitivity uses the existing proxy mutation mechanism in its own
fresh, supervised `--shipping` venue. Start a new venue for each browser and
each negative/restored invocation; none is shared with acceptance groups:

```bash
node web/scripts/attachment-transport-browser-cases.mjs --venue "$TMPDIR/shipping-venue/venue.json" --browser chrome --out /absolute/output/TASK-ID/chrome-warning-mutant --tmp "$TMPDIR/chrome-warning-mutant-profile" --group shipping --cases shipping_read_reply_en,shipping_read_new_en --mutate shipping:hide-warning
```

Repeat with Firefox and distinct venue/profile/output paths. This serves the
unchanged real index
with a CSS rule hiding the warning, a realistic visibility regression. Both
named assertions must fail **at the warning visibility assertion**, exit 1;
launch/selector/import errors do not count. Restore by invoking without
`--mutate` in a new venue and profile; no source or DIST file was edited.
Independent QA
uses the unmutated command. This proves warning sensitivity only, not the
separate request/ID/send/reload assertions' mutation sensitivity.

Retain the real terminal job receipt, exact commands/heads, effective Node and
Python paths/versions, per-browser JSON, screenshots, codec preflight, exits,
stream byte counts/hashes and bounded excerpts in `output/<task_id>/`.
Gzip files over 1 MB and keep scratch/builds/profiles/media out of output.
Verify recorded profile/socket directories absent and original synthetic
daemon PID/start identity gone. A forced/uncertain teardown is not success;
preserve scratch and report it. Never read live daemon PID files for teardown.

Run `scripts/local_ci.sh all` in its durable job and require exact-head hosted
Source Boundary Lint and Web Lint separately before publication acceptance.
Syntax-only checks for the two helpers are:

```bash
node --check web/scripts/attachment-transport-browser-cases.mjs
python3 - <<'PY'
import ast
from pathlib import Path
ast.parse(Path('web/scripts/attachment-transport-venue.py').read_text())
PY
```

## Test-authoring answers and remaining coverage

| Cases | Contract / credible regression / existing gap / production seam |
| --- | --- |
| All four `shipping_read_*` | Real rendered warning and conservative file admission after unreadable custody. Hiding the warning or allowing an upload despite failed journal read must fail. B05 observes only module decisions; main transport cases never select a shipping composer. No test-only product seam; document-start storage fault is external browser isolation. |
| Both `shipping_bind_*` | New ID withdrawn before effects, Ready-file Send fence, then successful save clears warning. Removing the post-bind save fence, retaining the withdrawn ID or making write-unsaved permanent must fail ledger/ID/UI assertions. B05 never drives a bind or queue. No product seam; real File, journal, daemon and UI cancellation. |
| Both `shipping_send_*` | Exactly one message/attachment and original bytes in the shipping viewer. Dropping file_commit, duplicating Send or opening the wrong attachment must fail DB/ledger/rendered-byte assertions. Transport `download_names` does not mount/send/view a message. No product seam. |
| Both `shipping_reload_*` | Same-tab original-ID restoration without automatic work. Omitting journal persistence/restoration or automatically starting/checking/sending must fail original-ID/unknown-row/ledger assertions. B05 and transport groups do not reload real composers. No product seam. |

Record attributable fail/pass evidence for each contract where authorized
existing support supplies it. The hide-warning control covers only warning
visibility. Other mutation sensitivity is **PROOF NOT RUN** unless separately
executed and recorded; lint or a positive run cannot stand in for it. There is
no test-side implementation of the expected queue, send, restoration or viewer.

**Still NOT RUN by this group:** the rest of Q01 (large files, five-file and
other surfaces); Q17a lost/delayed finalize/send/cancel responses, replacement
drafts, detached-only and capability-loading/off/failed variants; Q17b malformed
or cross-tab/target/org matrix; Q17c 50-record bound; Q17d failed send-ID write,
three retained entries and detached restored-entry write faults; Q18 duplicate
Send/Enter races during unknown/checking and confirmed-send-failure retry;
Q20 full U01–U20, focus/selection and narrow-layout matrix. These ten named
cases cover subsets, never whole plan rows. Q19 media and Q21 worker mechanism
groups keep their separate scope; this text-file viewer is not full media QA.

No Mac, Safari, AT speech, physical sound, live tailnet, installed native shell,
native Save, .deb build, protected runtime-copy/drain, mixed-load or large-upload
campaign is executed here. Retired Python units/Web Vitest and Product E2E are
NOT RUN. General integration remains SKIPPED under THR-243. The feature root
owns combined acceptance after independent review and scoped QA.
