# Web And CLI

## Carrier-free task detail and workflow runs (THR-336 PR A)

Task detail has one Subtasks list (THR-424 P8): ordinary subtasks, Tracks and
workflow runs in recorded order, with no separate run section. Each run sits where its
carrier task (run `tasks[]` relationship `carrier`) sits in the recall children; runs
whose carrier is not in recall (historical @1, truncated recall) go after the other
rows by run number. Carriers and visit tasks stay hidden, so node tasks appear only
inside their run. The header counts tasks, tracks and runs separately ("1 task ·
1 track · 2 runs"; visits never add to it); while the run list loads it reads "runs
loading" with an inline loading row where the runs go, after a failure "runs
unavailable" with an inline Unavailable row and Retry (ordinary rows and Tracks stay
visible; the permitted plain node-task links are grouped beneath that row, never
promoted to loose Subtasks rows or counted; the execution tree still lists them), and
with retained data after a failed refresh "N runs (stale)" with a "stale · HH:MM" chip
(last successful load) on each run row. A run whose own history refresh fails keeps
its retained history with its own "stale · HH:MM" chip (that read's last successful
load) and a note whose Retry repeats only that read. It never shows a false
zero. With zero confirmed runs the Subtasks list is unchanged. A run row reuses the
Track row anatomy: chevron, workflow glyph, WORKFLOW label, workflow name · first
request line (a custom `org/` run uses the served pinned `workflow_name`, node titles
and choice labels in the title, path, status line, counters and visits; release presets
and absent fields keep the localized labels), status pill with icon (running, held, completed, cancelled, cancelling,
failed), right-aligned run ID (links to the run page; the ID is also in the toggle's
accessible name), a path strip of the actual visits (forward visits green, returns
amber with the outcome, the active visit blue, a recorded terminal failure red; after
four visits a "N earlier visits" chip replaces all but the last two; a completed run
ends with Complete) and an always-visible status line or box. When the list column is
narrow (e.g. 1024px beside the rail) the status group stacks under the title, so the
title keeps its width. The badge comes only from the recorded run status. Can't
proceed holds the run: Held, and the visit shows Can't proceed with its recorded
reason. A crash or timeout is also Held, with No outcome on the visit and its P1 hold
cause. Red Failed is only a run recorded as terminally `failed` (for example an older
Coding run). Each hold shows only the actions that run allows. Open
row state is kept per initiating task in session storage: one run opens by default, several
start collapsed unless a deep link (`/tasks/<id>?run=RUN-N`, display ID or run ID)
names one, which opens it, scrolls it into view and focuses its toggle. Expand all
runs / Collapse all runs acts only on run rows whose history loaded and never on
Tracks. Expand all runs, each run's disclosure and its run ID link have 44px-tall hit
areas (negative margins keep the row layout compact). Opening a task link changes no toggle; Back restores the open run rows and
the Track disclosures (both kept per task in session storage), then the scroll
position and focus on the opened link. That restore waits until the list is ready
(the link is rendered and nothing in the list is still loading: the run list, run
histories, and the ordinary rows from recall and their classification until those
reads resolve or fail), with no time cutoff. A Track disclosure the user never toggled
keeps its default (completed Tracks collapsed with 6+ children, failed ones open), and
that default is taken from the complete, classified rows, so it is in place before the
restore whichever read answers first. Expand all runs appears in the same render as the
run history that makes it available, so the header does not grow after the restore; user
interaction (pointer, key, wheel, touch) or navigating away cancels a pending restore,
from the Back onward. On a cold Back (for example after reloading the child) the page
first shows a classification skeleton; the restore binds to the real scroll surface
when it mounts. Retry rebuilds rows keyed by run ID,
without duplicates. While the initiating task is paused, a note under the header says
held or returned runs wait for its resume. Held, Failed and Cancelled rows
show the cause and the initiating manager as owner. A
return-limit hold lists returns per destination (`return_counters`). The row says the
run is paused at the return limit and only the initiating manager can cancel it.
It offers no retry, rebrief or reassign action. The two return-limit cases are
`revision_limit_exhausted` (null outcome: release presets, and explicit custom holds,
which also serve `cancel_only_destination`), and `limit_exhausted` with a served
`cancel_only_destination` (custom runs; the refused callback's outcome is recorded and
the served target is the return). `limit_exhausted` without a served
target is another cap (visits, events, recoveries): it keeps the P1 cause and recovery
wording, with no return-limit copy or counters. Other holds qualify retry/rebrief/reassign by the
run's remaining recovery allowances and say cancel-only once the served counts reach
the definition's ceilings (for example `max_recoveries` 0). Cancelled rows name the
origin: the cancelling agent for a control cancel, the founder, or the initiating task
ending. Only the actor is shown: the read serves no cancel time (EM decision, no API
change in THR-424). Running rows read "Now:
<node>, visit N" with the recorded progress (Queued, Executing, Finishing) and the
assignee, "is fixing <node>'s finding" after a return; Cancelling rows add a cancelling
line; completed rows count visits and list returns. Expanded,
one row per recorded visit shows node, the visit ordinal from the per-node attempt
(Second visit…), `revision` as a separate Revision N marker, assignee, outcome,
destination (`destination`, marking returns), findings and the node task link, plus a
View run link. The task column has a bounded width on both layouts, so a long visit task
ID truncates inside its link (full ID in the title, 44px target) and never pushes the
other columns out from under their headers. A refused return (null outcome with a return `destination`, as served
for `revision_limit_exhausted`, or the held visit of a `limit_exhausted` hold with a
served `cancel_only_destination`, which names that target and drops the normal return
arrow while keeping the recorded outcome and findings) shows "Return to <node>
requested, not started", also after cancellation, never an accepted result or
successor visit. After cancellation the run no longer serves the hold or
`cancel_only_destination`; once the run is no longer held, a visit whose recorded `state` is `held` or `cancelled` (the
engine records `completed` only when the transition created the successor) with a return
`destination` still reads requested, not started, with its choice and findings, and the
path never announces it as Returned. The "return limit was spent" sentence appears only
while the served target is present or when that destination's served return counter is
at its limit; otherwise the visit says no new visit was created (never inferred from a
visit cap alone). Custom runs show authored choice labels, but the reserved `BLOCK`
choice (the engine's fixed "Can't proceed") is always localized. A visit with a null
outcome reads "No outcome" in Outcome & reason (also after the run is cancelled); its
native task status appears only as a separate, labelled "Node task status" fact in
neutral text, never as an outcome or in a success colour. The client renders
gracefully if `destination`, `revision` or `return_counters` is absent. A failed
run-list or run read shows Unavailable with Retry, never zero runs; a failed refresh
(including a later page) keeps the last loaded runs marked stale with Unavailable and
Retry, and an empty retained list shows Unavailable. Run detail keeps the step rows. Step detail links
the initiating task, run and role/attempt; its lineage parent is labelled Initiator.
Carrier task rows/links are hidden on these surfaces, including the execution tree.
Task list/dashboard/search changes are reserved for PR B.

The existing authenticated task GET adds nullable `workflow_presentation` with
`task_ids`, `carrier_task_ids`, `step_task_ids`, `parent_task_id`, `is_step` and
`is_carrier`. It is a read-only native classification of this task/subtree under
the existing coherent read budget (maximum 10,000 nodes), independent of workflow
projection reads; missing/invalid ownership or the node bound produces null, never an
ordinary-task assumption. Existing task-GET read-budget refusals retain their
503 response. `parent_task_id` names the initiator for
a workflow step. Native task fields, children and recall JSON remain unchanged.
The web waits for classification, then filters only that known subtree snapshot;
an unclassified/new row is withheld until a fresh classification read. Workflow
loading/errors cannot flash a carrier. Unavailable/denied run reads show a fixed
message with Retry and retain only permitted plain native step rows, no run metadata.

Held run badges/panels use recorded run state/cause and the stopped role/agent,
with Waiting for the initiating agent and recovery explained as text. There are
no browser retry/reassign/cancel/start controls for runs. Retained @1 holds use
the historical cause translations, their recorded next owner/action and an
explicit cannot-resume notice, without promising retry/rebrief/reassignment.
There is no recorded
hold timestamp, so the time-held line is omitted without a placeholder or native
task timestamp substitution (EM ruling TASK-21376). Task Pause remains separate.
All owned copy is EN/zh-CN, and light/dark semantic tokens, mobile wrapping,
keyboard collapse, visible focus and polite status announcements apply.
Shared step rows retain current/held highlighting with AA text contrast in both
themes: highlighted task links and locally scoped badge foregrounds use stronger
existing text tokens; unreached steps use secondary text. Native statuses and
global badge tones are unchanged.
The Engine-authenticated label in recorded visit details uses primary text on
its existing info fill for AA contrast in both themes.
Run status pills (including generic/historical run pages) and task-status labels
in detail headers, rails and lineage also use primary text on info fills; their
status words and shared global tones stay unchanged.


For an engine-2 cancellation, the Subtasks row, step context and run detail
show the recorded origin, step ID, timing uncertainty when present and cleanup
separately from the run outcome. While Cancelling, the selected visit identifies
the shutdown target. Do not mark it active. The expanded history uses the
classified recall for that step during shutdown, showing status unavailable
if the terminal fact is missing. Preserve earlier terminal facts. A failed run
with “Shutdown unconfirmed” leaves the cancelled step Cancelled. Cleanup can
remain pending even on a Cancelled run after human close. Exhausted attempts
are distinct from verified cleanup. A later confirmation changes cleanup only.
No retry of the work is implied.

## File send receipt and reconciliation (P5-A)

JSON thread compose/compose-as-agent/reply/send may include closed
`file_commit={version:1,send_id:UUID,operation_ids:[UUID...]}` for selected Ready
uploads (1–5 distinct IDs; at most five total including existing refs).
Successful opt-in sends retain the endpoint's ordinary result and add
`send_id` and `message_seq`. Existing clients without this opt-in retain their
ordinary behavior; multipart does not accept new operation commits. Legacy
private multipart/standalone and guest uploads reserve before writing and join
accounting to publication; existing limits and response/error envelopes remain.
Unconfigured legacy uploads continue without a reservation row. Shared artifact
accounting is separate. See the thread-file upload contract for crash custody.

After a lost response, POST Control `{version:1,proof}` to
`/api/v1/orgs/{slug}/thread-message-operations/{send_id}/status` with the existing
bearer and identical base64url Control in `X-HappyRanch-File-Proof`. The exact
response is `{version:1,send_id,state,thread_id,message_seq,error}`. Only committed
has thread/sequence values. Unknown original IDs return not_started; wrong
ownership is 404. Checking/committing/held must remain unresolved in clients;
status performs no send. Confirmed failed attempts require a new send ID.
For a pre-admission terminal failure, matching controls replay the original
content-free failure even if the edited text differs. After admission, different
payload conflicts with 409 operation_conflict. No upload/UI activation follows
from this server interface; client transfer orchestration remains separate.


Org-secret [saved-output masking](org-secrets.md#saved-output-masking-d2) covers
runtime job/transcript/diagnostic projections. The local sequential Final adapter
constructs closed diagnostics before its first receipt write, then derives its
command/observation/callback digests from those initially safe records. Exit,
effect/uncertainty, ownership and canonical proof checks remain unchanged; there
is no local key read or historical receipt rewriting.

## Org-secret content errors (D1)

Runtime-mediated authored writes may return HTTP 409 with `Cache-Control:
no-store` and `detail={"code":"org_secret_content_refused","message":<fixed
English copy>}`. The exact EN/ZH copy, current-only/key-locked limitations and
error shapes are in [org secrets](org-secrets.md#content-admission). Preserve
the same-org unsent draft for correction; no automatic replay or saved indication.
Agent init checks every target before streaming; a racing change instead stops
with an HTTP 200 SSE `data` event whose object is
`{"agent":"<agent>","phase":"error","detail":"org_secret_content_refused"}`,
without `done`/`all_done`. Consume this as the existing streaming failure.

Web composers and forms map the code, never the server message, through their
existing feature error maps (`web/src/lib/orgSecretRefusal.ts` supplies the
shared `common.orgSecretContentRefused` catalog key, EN/ZH). The refusal renders
in the form's existing error slot; the draft, attachments and selections stay
as typed, no success toast fires and nothing is retried. The submitted text is
never echoed into the error, console or logs; for this code the alert drops any
prefix that names submitted context (an upload's file name, a repository name)
and shows only the fixed copy. The copy also shows when an unchanged form is
refused and when an explicit same-key recovery (Distill Check again) is refused;
the recorded submission and its recovery action are kept.

Input-bearing validation errors are closed at their owner boundary. Conformance
unknown steps/envelope versions/usage keys retain status and fixed categories;
KB duplicate responses omit retained titles/candidates. Task-attribute invalid
field maps use the fixed `body` path rather than user-supplied constraint keys.

## Thread guest seat CLI (THR-362 slice 1)

Founder commands, under `happyranch threads guests` (each accepts `--org SLUG`):

- `invite THR-n --app codex_desktop|claude_desktop [--expires 1h|24h|7d] [--from-now]`
  prints the one-time invite prompt. Default scope is the whole thread and
  lifetime is 24h. On a thread linked to a task, `--from-now` is required.
  Whole-history invites return HTTP 409 `task_thread_history_refused`.
  Guests invited with `--from-now` cannot see earlier messages.
  Claude desktop remains untested.
- `list THR-n` prints safe seat labels/state/expiry/read position.
- `new-code THR-n G-n` prints a replacement prompt for an unused, unexpired code.
- `revoke THR-n G-n` ends the seat permanently.

Agents must not run these founder commands. `threads show`, forwarding and archive
transcripts render guest labels; the old TUI is removed. Thread detail gains a
safe `guests` list and the three seat routes have TS mirrors. No UI, setup or
MCP tools ship in slice 1. Invite codes never appear on ordinary reads.

### Codex guest setup (slices 2–3)

Founder command `happyranch guests setup codex_desktop --org SLUG` calls the
loopback founder setup route and prints `<runtime>/orgs/SLUG/guests/codex_desktop`.
Open that project in Codex. Its `.codex/config.toml` contains exactly the
happyranch URL at the actual daemon port, default_tools_approval_mode="approve"
and tool_timeout_sec=60; AGENTS.md explains token retention, untrusted thread
content, out/ upload and in/ fetch rules and reporting seat-ended answers. Neither file holds
secrets. Re-run after port changes; symlink/nonregular/edited project files are
refused, and ~/.codex is never touched. Invite and New code prompts include
thread_id, guest_id and invite_code. MCP is external-app-only, setup CLI-only;
both routes are excluded from the browser contract and remain remotely denied.
Setup upgrades only the exact prior daemon-owned AGENTS template and creates
files/; join returns private files/G-n/out and in paths on the daemon machine.
Write a direct regular out/ file and pass only its file_name to upload_attachment;
post_message accepts up to five of that seat's own unattached upload IDs.
fetch_attachment accepts only a read_thread message ref from another speaker
within the seat's read scope; it writes a unique local in/ copy. Upload is capped
at 10 MiB; unmeasured starting allowances are 10 unattached files/50 MiB and
100 MiB in/ with oldest eviction. Seat end cleans transit/unattached files.
Guests never publish Shared Artifacts or fetch them by name. Other-machine app
files, Claude Desktop and scheduled pickup remain deferred; the Web UI
(slice 4) is described below.

### Thread guest Web UI (slice 4)

The build-time flag `thread_guest_invite_ui` defaults to on in development and
off in production. When enabled, the thread detail rail offers **Invite external
agent** beside **Invite participant** on open local threads. When disabled, the
guest invitation dialog and Organization setup section never mount, and invited
seats have no **New code** action. **Invite participant** works in both modes.

The **Guests** group stays under the agents in both modes. Each seat shows
the daemon's label, state (invited / joined / listening / ended), expiry,
"read to #n · m new"
(m counts loaded messages above the larger of `last_read_seq` and the seat's
read floor `read_from_seq - 1`, so a from-now seat never counts history from
before its invite) and when it was last active. "listening" shows while the
seat has an open `wait_for_messages` call (detail field `listening`). Guest
reads and waits publish no thread event, so while the open thread has a seat
that has not ended, the thread detail refetches every 10 seconds (paused while
the page is hidden) to refresh cursor, count, last active and listening. **Copy
nudge** (joined seats) copies the fixed English prompt `Check HappyRanch thread
THR-n for new messages and respond.`. **New code** (invited seats with invitations
enabled) and **Revoke** (any seat that has not ended) call the existing seat routes. The
invite dialog, a pending seat action and its error belong to the org/thread
they started on: navigating to another thread closes the dialog, clears the
error and drops a late New code result. Errors are held as catalog keys and
translated at render, so a locale switch re-translates them.

The invite dialog (`GuestInviteDialog`) asks for the app (Claude desktop
labelled untested), the lifetime (1 hour / 24 hours default / 7 days) and the
read scope (whole thread default / from now on). It shows the §7.5 warning
about what the guest will read. After Create invite or New code, it shows the
daemon's one-time prompt with Copy prompt, the shown-once / 10-minute note and
New code while the seat is still invited. The prompt is kept only in dialog
state.

When the app's active target is a remote Host (`useRemoteHost`), Invite external
agent, New code and Revoke are not rendered. The seat list, Copy nudge and a
short "only on this computer" note stay. With invitations disabled, the note
only explains where to revoke guest access.

Messages with a `guest:G-n` speaker show the seat label, a `guest` badge and
the Avatar `guest` tone (attention-soft). Inbox rows show `Guest G-n` for a
guest last speaker. The `thread_guest_invited`, `thread_guest_joined` and
`thread_guest_ended` system rows (`system_payload` `{kind_tag, guest_id,
label[, cause]}`) render as translated event chips with the label and cause.
Before this slice, they showed the raw tag.
These sentences appear in an open transcript without reload: Invite, New code
and Revoke refetch the thread messages when they settle, and the tail consumer
treats a `kind: "system"` event with `seq: null` (what the invite and revoke
routes publish) as a refresh of the messages and detail that leaves the
since_seq cursor alone. Other null-seq events, such as `decline_status`, are
still ignored. Join and expiry publish a seq-bearing system event, which the
existing invalidate path already refetches.

With invitations enabled, Settings ▸ Organization ▸ Desktop app guests shows
the Codex desktop setup instructions. These include the `guests setup` command,
`<runtime>/orgs/SLUG/guests/codex_desktop/`
and the config stanza. The stanza uses the page's own loopback port when the
daemon serves the page, else 8765. It calls no route. All strings ship in `en`
and `zh-CN`.

Start@2 B2+B3 uses genuine atomic first/later completion admission, original source
settlement, initiator-owned hold recovery and source-never-auto-completes semantics;
[the current contract](contracts/reusable-workflows.md#r2-unit-b-start2-admission-and-continuation) owns details.
Discovery/composition remain read-only; no UI or thread/wake/dream authority is added.

[Draft → Review was withdrawn](contracts/reusable-workflows.md#withdrawn-preset-history).
An old `?workflow=draft-review` link opens default Coding Setup with no write.
Bookmarked authoring detail and edit URLs show Not found. An unresolved
older Setup command retains read-only original-operation lookup. Explicit
selection or fresh start returns 409 `sequential_release_unavailable`.
New Save@2, Allow and Disable return 409 `sequential_definition_conflict`.

## Multipart uploads in the native app scheme

The artifacts and task-attachment API clients use same-origin `/api/v1` paths.
On `happyranch-app:` they encode FormData inside JavaScript with the platform
multipart encoder, then send a Uint8Array and its explicit boundary-bearing
Content-Type. This avoids WebKitGTK's Blob-backed scheme-request crash and Mac WKURLSchemeHandler's observed empty raw FormData body. Ordinary
daemon-served browser uploads still send native FormData with browser-set headers.
Both scheme uploads mirror the daemon's 10 MiB per-file limit before encoding,
preserving the existing artifact/task upload error contracts. Serialization adds
a multipart-sized byte buffer alongside the File and encoder buffers; the file
cap bounds this extra allocation, not total process memory or concurrent uploads.
No daemon security or native packaging behavior changes in this web slice.

Focused serializer checks use the existing standalone Node test venue:
`node --test web/scripts/multipart.test.mjs` (Node 24, repository root).
They inspect exact framing and decode with the platform multipart parser;
the retired Vitest suite remains retired.

The separate native Connection shell is built with `cd web && npm run build:connection`
and emits `web/dist-connection/`. Mac still packages it. Linux S7-L1 packages
only the main SPA and opens its Connection dialog in Main; the shared
connection/resource-manifest helper remains a main-build dependency.
Slice 5a adds the Linux host fallback:
`happyranch connection status` and `connection host --help`. Slice 5b adds Linux
`connection client --help` with terminal consent, foreground ownership and honest
`runtimeReachable` state. Slice 5c supplies the same foreground client grammar through the packaged Mac executable and its existing Keychain/native services; see [Mac CLI usage](../../app/mac/README.md#thr-379-slice-5c-foreground-mac-client-cli). I5b delivers the seven Linux host lifecycle/invite CLI mappings with terminal-only invites and replacement confirmation. B13 delivers RefreshHomeAddress; PR3 adds its Linux Main and controlling-terminal CLI consumers. Native/live acceptance, including installed prompts, real network and Mac qualification, remains pending. See the [Linux handbook](../operations/linux-release-handbook.md#linux-host-cli-fallback-slice-5a).

Mac MAC-1 also loads Main from the packaged `web/dist` at
`happyranch-app://app`, with native-selected local/remote API and stream
forwarding and placeholder-only page bootstrap. Its facade accepts the existing
`app.ownersChanged` summary and acknowledges only after native validation/storage,
so registered saves can pass their receipt gate. Native protects document
navigation with owner evidence/non-GET transfers and retains lost unresolved-save
uncertainty. MAC-2b hosts Settings/Connection in retained Main with native menu
entry; MAC-3 supplies owned-child local controls. MAC-4a / PR #1909 adds the
closed `app.locale.set` native preference: write/file fsync/atomic replace/
directory fsync → reply → delivered full-state publication, with failed writes
reported session-only. Web copy changes live; app-owned native menus/dialogs
follow the preference on the next ordinary launch, with no automatic relaunch
or locale owner prompt. Nonsecret `startup-selection` records committed local,
exact saved profile or unsaved remote choice. Missing defaults local; invalid,
unsaved and unavailable saved choices retain Connection recovery without local
startup or sole-record substitution. Saved reconnect commits through Main's
owner gate; readiness and Disconnect do not change the record. Confirmed matching
Remove/Revoke clears it. Native files live under
`~/Library/Application Support/HappyRanchApp/`, independently of daemon config,
Keychain and target/org. Native compile/tests and platform acceptance are NOT RUN
on Linux. MAC-4b option A gates Mac close, Quit and updater exits through native
consent and current Main owner receipts, holding pending/unknown saves and native
custody. Mac recovery shows guidance + Recheck and tells the user to quit and
reopen; Mac recovery Relaunch is deferred to a separate piece requiring founder
approval (THR-387 seq178). Native timing and packaging
acceptance are pending exact-reviewed-head QA; see
[Mac app-scheme qualification](../../app/mac/README.md#mac-1-main-app-scheme-and-native-api-transport).
Mac Connected requires the expected current document completion plus fresh
compatible, non-busy selected-owner admission; the access monitor rechecks both
authorization and readiness. Post-admission busy (including bounded-unknown
update readiness) publishes Busy while retaining Main's identity, drafts and
transfers, then rechecks without replay; real access loss/incompatibility retain
their existing failure handling. Owner relay messages carry a loaded-document
context revoked on retirement; stale pushes cannot replace current evidence or
clear retired-save uncertainty. The public call/on and summary schema are
unchanged. After a possible send, a lost reply fails the
scheme transfer even before response headers, preserving Result unknown for a
mutation. Pre-forward 503 recovery is reserved for proven no-send outcomes.

Linux S7-L1 always serves installed `web/dist` at `happyranch-app://app` for
local and remote targets. Main uses the in-process native adapter; no GUI
RuntimeProxy or separate Connection/Remote runtime window remains. Header
Connection and the Access wasn't saved warning deliver `app.dialogRequested`.
If Main or WebKit is unavailable, retain honest errors and the documented
installed CLI recovery. See [the Linux loader contract](../operations/linux-release-handbook.md#main-app-scheme-and-connection-dialog-s7-l1).

Linux S7-L2 routes `local.status/start/stop/restart/keepRunning.set/repair/turnOff/update.status`
from admitted Main to its existing ServiceMode supervisor. Main's control strip,
duplicate remote panel and reserved height are removed; local controls belong
in Settings → HappyRanch on this computer. The single mutation slot is reserved
before native consent, with named `busy` refusal; status reads remain available.
Foreground mode is read-only/unsupported. Stop and Restart use native interruption
consent and the existing owner/effect gate. Turn off confirms background running
changes without stopping the service. Start/Restart recheck compatibility and
refresh the local bearer through the existing loopback bootstrap, publishing
`app.stateChanged` without reloading Main or relaunching the app. The selected
remote target and candidate remain unchanged. Failed effects require explicit
fresh status reconciliation before another mutation; no automatic replay.
Opted-in packaged Linux services start automatically at graphical login on
target-integrated desktops and survive logout with linger. Reboot before login
and SSH-only login do not start the daemon. Upgraded default-target links retain
boot behavior until explicit Repair; they show Partly on, whose orderly window
close can stop the daemon. Repair changes installation links without starting or
stopping it; Turn off preserves externally enabled linger. Unknown/custom topology
requires review. See [local lifecycle semantics](../operations/linux-release-handbook.md#keep-running-after-logout).

## Thread viewer document (THR-458)

The browser daemon reserves GET `/thread-viewer-v1.html` before either SPA
fallback. It serves only the pinned, data-free web build asset with its own
scripts-only sandbox, Content-Security-Policy, empty enforcing
Connection-Allowlist and no-store response. Missing builds, missing assets
and digest mismatches return HTTP errors. No attachment route, authorization
or service worker behavior changes. Check the first HTTP response in a
disposable venue with `python web/scripts/thread-viewer-serving.py` after building.

A secure HTTP(S) page uses a fresh scripts-only, no-referrer iframe after
access succeeds. Neither desktop Main creates a frame or probes support.
The query is random correlation data only. The parent matches the browser's
iframe timing entry to that request, a direct 200 and the expected length
and digest receipt. The daemon emits the receipt only for the pinned build.
This depends on a trusted daemon, response path and unmodified stream worker.
Update the byte count and digest in AttachmentHtmlView and the daemon and
direct serving pins together when changing the asset.

The initial document offers a fresh port to the exact parent origin. On
challenge it opens its input stream and requires opaque origin, a trusted
enforcing CSP violation matching the whole policy and an enforcing empty
connection list report in that document. The local checks use a blocked
blob image and a relay-only peer without servers. Missing evidence, a
timeout or a replacement ends the attempt. Only the current authorized
attempt can send a complete file once through its document's port.
Before accepting the file, the bootstrap verifies that a document mutation
observer sees removal during its own stream reset. That observer survives
listener removal. A later document rewrite retires the preview even if its
input stream stays open. Delivery closes before parsing. A separate private
port reports retirement and trusted, non-repeating Escape presses. With frame
focus, one press exits expansion and a separate normal press closes the
viewer. The app ignores file commands. Ordinary links retain local anchors.
Browser policies enforce isolation independently of these controls. Access
refusal, source change and Close retire the frame. Expansion and language
changes keep the same live document. The frame keeps the latest reading
position in viewport pixels. At each resize it measures the scale, origin
and usable client area again on both axes. It reserves only the current
position plus that client area, leaving longer content reachable. If layout
clamps an offset, the frame corrects it during that resize. A later scroll
or in-file jump takes precedence. Repeated jumps cannot extend the range.
The frame sends no offsets or file data to the app.

See [Thread attachment viewer](features-and-invariants.md#thread-attachment-viewer-thr-413-phase-1)
for the user-visible refusal and full screen behavior.

## Browser attachment delivery (THR-413 P7)

Streaming large thread attachments to media elements and Downloads on the loopback origin:
[browser attachment delivery](browser-attachment-delivery.md).

## Composer upload queue (THR-413 P8)

The reply composer and the New thread dialog use the P4 upload protocol and the
P5 `file_commit` send **only** when `GET /thread-file-capabilities` reports
`large_uploads_enabled` and `capacity_configured` both true. While that answer is
loading, false, refused or the route is absent (older server), both composers keep
the previous small-file flow (local chips, artifact upload at Send) unchanged. No
client config is required: THR-413 seq71 makes both capabilities true for every
org. Large Begin can still return `usage_unavailable` during automatic recovery
and fresh inventory. Legacy upload config keys are ignored; no on/off switch.

Owners: `web/src/lib/api/threadFiles.ts` (route wrappers over the generated
`threadFiles.generated.ts`; founder Control proof in `X-HappyRanch-File-Proof`, sent
once, never a query parameter), `web/src/lib/sha256.ts` (incremental SHA-256 for the
EndCheck), `web/src/shared/threads/threadUploadController.ts` (queue and send
custody per composer instance) and `web/src/shared/threads/ThreadUploadQueue.tsx`
(rows, capability gate hook, unresolved-operations panel) and
`web/src/shared/threads/unresolvedUploadCustody.ts` (page-level custody of detached
uncertain work). `request()` gained a `rawBody` option for `application/octet-stream`
chunks and a `pinnedTarget` option: a non-GET pinned to an earlier native target
generation is Not sent after a target switch instead of being repinned. THR-441
added `pinnedRead`, the GET counterpart: the read keeps that generation through
the 401 bearer re-send and fails as a stale read after a switch instead of being
repinned (used by task discussion receipt and destination reads).

Behaviour:

- The reply composer and New thread dialog show no idle file-count or size-limit
  helper (THR-413 seq76/seq81). An empty queue with no warning is hidden and leaves
  no extra gap. Limit-hit refusals and capacity/custody warnings remain visible.
- One transfer at a time per composer. A row is uploaded when selected: Begin,
  check pass (hashing), `checked`, store pass, `finalize`. Progress is
  server-confirmed `check_bytes + store_bytes` over 2 × size on one continuous bar,
  labelled *Preparing file · Step 1 of 2* then *Saving file · Step 2 of 2*; the size
  column shows the original file size and the filename's Details disclosure shows the
  bytes confirmed in the current step. Finalize shows indeterminate *Checking file…*.
  Only a `ready` Status enables Send (THR-413 v2).
- `upload_busy` 429 is resent after 1 s (positive non-admission), up to 30 times.
  The busy budget is not raised: the actor's five live operations include Ready
  files held by other drafts and unresolved entries, which waiting cannot free.
  Exhaustion shows *Too many uploads are open at once…* (send or remove prepared
  files, or resolve earlier uploads, then Retry). A Begin refused with 503
  `usage_unavailable` (usage being reconciled, e.g. after a cancellation, until the
  per-org minute refresh), `store_unavailable` or `operation_held` shows the generic
  *Uploads are temporarily unavailable. Your selected files and draft are kept here.
  Try again later.* in a neutral tone with Retry and the selection kept; no duration
  is promised (THR-413 v2). Neither busy nor unavailable is retried automatically.
  A definite refusal of Begin means nothing was admitted. A definite refusal of a
  later chunk, `checked` or `finalize` (including exhausted 429 and closed 503
  codes) is **not** terminal for the operation: the row reads Status on the
  original ID, cancels it if still live and shows *failed* only once a terminal
  answer is confirmed; otherwise it stays unresolved (*Couldn't confirm
  cancellation*, Check status) and keeps Send and recipients locked. Any other lost
  or ambiguous response marks the row *unknown*; only **Check status** (POST status
  on the original operation ID) is offered. Retry first confirms the original is
  terminal (status, then cancel if still live) and then starts a new operation UUID
  at byte 0. Confirmed quota (U10) and disk (U11: `disk_full`,
  `disk_capacity_unavailable`) refusals, secret refusal (U12r), over-maximum (U08)
  and large-uploads-disabled rows offer Remove only. A `bound` Status is shown as *Sent
  with a message*, never as Ready.
- Each composer instance is pinned to the native target generation captured when it
  was created; every Begin/chunk/status/cancel/send-status call carries that pin,
  and so does the send/compose request itself: the pin rides through the TanStack
  mutation variables and the thread API wrappers into `request(... pinnedTarget)`,
  for the first send and any same-ID reissue. A changed generation is Not sent
  before anything is forwarded, including a paused mutation that resumes later;
  the controller keeps that send in custody as not sent (same `send_id`, never a
  fresh ID). After a target switch no further call reaches the replacement target,
  the row stays unresolved for the original target, and the capability answer and
  Ready refs are not reused (desktop behaviour is source-traced and probe-checked;
  desktop not run).
- Status `capacity.warning` (at or above the configured warning bytes) shows
  *Attachment storage is nearly full (used of limit bytes used)* above the queue,
  separately from a row's 413 quota refusal.
- Files over 1,000,000,000 bytes are listed under *Not added* with their exact size
  and never begin. A selection that would exceed five refs in total is refused as
  a whole; existing rows stay.
- Only a message with at least one Ready file uses `file_commit`/`send_id`. A
  text-only message (no Ready rows) uses the existing legacy send path and gets no
  send-ID recovery.
- The draft is frozen from the first async boundary (naming preflight): text,
  Subject, recipients, attach/remove and Ready-row selection are disabled until the
  outcome is known. Send freezes one snapshot with one `send_id` and the complete
  payload. A definite 4xx keeps the draft and Ready rows; the next Send uses a new
  `send_id` with the same operation IDs (no re-upload). A lost response shows
  *Check message status* on the original `send_id`. A `committed` answer, direct or
  recovered, runs the same success path: the reply draft is cleared only if it
  still matches the submitted revision and text.
  New thread navigation to the thread and close apply only to the original
  dialog that sent it, while it is still open and still owns the send; a closed
  dialog's send is recovered detached, through the draft settlement below and the
  unresolved-operations row (*Message sent*), and never navigates, closes or
  clears a reopened replacement dialog for naming sends. Legacy `not_started`
  keeps every control locked and offers **Send again**, which resends the
  identical frozen payload under the **same** `send_id`; edited content is never
  sent under that ID. Draft clearing on `committed` goes through a settlement
  channel owned with the custody (keyed by org and thread or `new`), not through
  the page that sent it: the Composer or New thread dialog mounted now (or the
  next one to mount) acknowledges the settlement after matching the draft,
  and Send in that scope stays blocked until the settlement is applied. A later
  edit or a replacement draft is kept.
- If capabilities turn true while a draft already holds small-file chips, that
  draft keeps the small-file flow until it is sent or cleared; the queue takes over
  only for a draft with no legacy selection, so a selection is never dropped.
- New thread binds each row to the recipients resolved when it was selected.
  Recipients are locked while files are preparing or unresolved. If the resolved
  audience differs at Send, Ready rows are released and the user is asked to choose
  the files again; a row is removed only after its cancel is confirmed terminal, and
  a lost or failed cancel keeps it unresolved and recipients locked. Uncertain
  uploads are never transplanted.
- Closing the dialog, leaving the thread or a native target switch disposes the
  instance: the transfer is aborted and late results cannot clear a reopened or new
  draft. Ready and in-progress rows not in a send are cancelled on their original
  IDs. Anything not positively resolved (unknown/cancel-unknown uploads, a lost
  cancel, an unknown or not-started send) moves with its original IDs to a separate
  **Unresolved from an earlier draft** panel held above the composer (Threads page
  reply area and the New thread dialog), keyed by the stable target identity
  (desktop: native `target` kind and id; browser: a constant), org and thread (or
  `new`) — not by generation, so it is shown again whenever the same Host is
  current, under any generation. On detach the entry releases its File objects,
  hashing state and page closures and keeps only the original IDs, display
  metadata and the frozen send payload (text, recipients, operation IDs).
  Detached rows offer Check status / Cancel upload / Check message status / Send
  again, never Retry (reselect the file after resolution), and Dismiss only after
  positive resolution. When the entry's generation is stale, these by-ID calls run
  under the current generation only after verifying the current target identity
  equals the original and the app state is ready; Send again first confirms
  `not_started` by the original `send_id` that way. Nothing is resent
  automatically and no chunk is re-uploaded under a new generation. Entries for a
  Host that is not current are retained (IDs only) until it is current again.
- Reload (T17): every controller that still owns unresolved work (a live
  composer or a detached entry) mirrors the minimum needed to re-query status to
  `sessionStorage` key `happyranch.threadUploadCustody.v1`: org slug, scope,
  stable target identity, original upload operation IDs with file name, size,
  last state and immutable destination, and an unresolved send's `send_id` with
  its operation IDs. No file bytes, message text, subject, proof or token is
  stored; the record is deleted as soon as nothing is unresolved. `sessionStorage`
  survives a reload of the same tab only and is not shared with another tab.
  Unresolved records are never evicted (review F1): 50 records is an admission
  bound, not a cap. At the bound a composer with no record of its own does not
  start a new upload (row: *Not started…*, with Retry, no server operation), and
  if a journal write fails (quota, storage blocked or unavailable) the previous
  stored value is kept, new uploads and file sends are refused (an upload or send
  whose new ID could not be saved is withdrawn before Begin or the send is
  issued; the upload row reads *Not started…* with Retry and no operation ID),
  and the queue says the tab cannot save recovery details and must not be
  reloaded. That warning also shows in the **Unresolved from an earlier draft**
  panel when no live composer queue is showing it (review F3). Both states clear
  once earlier entries are resolved or a write succeeds, except a read failure stays `unsaved` for the page lifetime. After
  a reload the entries reappear in the same **Unresolved from an earlier draft**
  panel, pinned to a generation that is never current, so every Check status /
  Cancel upload / Check message status runs on the original target identity
  through the verified repin above; nothing is checked or sent on its own, and the
  restored entry blocks Send in its scope while its send is unresolved. Rows read
  as unknown (a Ready file in the unresolved send stays Ready). Because no text was
  kept, a restored send cannot be reissued. For legacy sends, `not_started` means its files
  are cancelled on their original IDs so a delayed original request cannot commit,
  and only when every cancel is confirmed terminal does the row read *This message
  wasn't sent… its files were released* (Dismiss); a `bound` answer or an
  unconfirmed cancel keeps the send unknown. A restored send that reads
  `committed` shows *Message sent* but clears no draft (no text to compare).
  The panel and the Send block are rendered independently of the capability read
  (loading, failed or off) and of whether a queue exists, and the reply and New
  thread submit handlers refuse while a detached send in that scope is unresolved
  (legacy small-file path included), so reopening cannot resubmit the same
  content under fresh IDs. Drafts with no outstanding custody keep the legacy
  fallback unchanged.
- Connector 502 `attachment_response_too_large` and 503 `attachment_reads_busy`
  on read/Download already map to localized viewer copy (P7/P9,
  `lib/attachmentPreview.ts`); P8 adds no other read surface.

Frontend acceptance mapping (states from the spec's *Web state mapping*):

| State | Where | Evidence (TASK-20739 output) |
| --- | --- | --- |
| U01 original limit helper (superseded by THR-413 seq76/seq81) | `ThreadUploadQueue` (no rows) | `U01-empty-reply-composer.png` (historical; does not verify the current idle state) |
| U02 queued, U03 two-pass progress | controller `transfer`, `rowProgress` | `U02-U03-uploading-and-queued.png`, `U03-pass2-progress.png` |
| U04 unmeasurable | `rowView` indeterminate when size is null | N/A in browsers: `File.size` is always known |
| U05 checking, U06 ready | finalize → `applyStatus` | `U05-checking.png`, `U06-ready.png`, `U06-ready-390.png` |
| U07/U14 retry at byte 0, new UUID | `retry` | `U07-U14-retry-ready.png` + DB readback |
| U08 over maximum, U09 sixth file | `addFiles` | `U08-over-1gb-not-added.png`, `U09-sixth-refused-five-kept.png` |
| U10 quota 413 (7 fields) | `capacityErrorOf` | `U10-quota-refused.png` (real 413) |
| U11 disk, U12t unavailable, U12r secret | `failureKindOf` | proxy-injected refusals: `U11-*.png`, `U12t-*.png`, `U12r-*.png` |
| U13 cancelling, U15 cancel uncertain | `cancel`, `checkStatus` | `U13-cancelling.png`, `U15-cancel-unknown.png` |
| U16 upload unknown | lost finalize response | `U16-upload-unknown.png`, `U16-check-status-ready.png` |
| U17 sending, U20 sent | `send`, `issue` | `U17-sending.png`, `U20-sent.png` (1 request, 1 message) |
| U18 send failed, retry without re-upload | `issue` 4xx | `U18-send-failed.png` (0 store chunks on retry) |
| U19 send unknown | `checkSendStatus` | `U19-send-unknown.png`, `U19-check-status-committed.png` |
| Capability off | `useLargeUploadsEnabled` | `cap-off-small-file-chip.png`, `cap-off-after-send.png` |

Fix round (review TASK-20742 F1–F8), evidence in TASK-20743 output (Chrome unless noted):

| State | Where | Evidence (TASK-20743 output) |
| --- | --- | --- |
| U19 recovered commit clears the draft (F1) | `checkSendStatus` → `commit` → `onCommitted` | `chrome/shots/U19-recovered-committed-draft-cleared.png` |
| Unknown upload / unknown send kept after leaving the thread (F2) | `dispose` → `unresolvedCustody`, `UnresolvedUploadsPanel` | `chrome/shots/F2-custody-*.png` |
| Exhausted 429 reconciled before failed (F3) | `reconcileRefused` | `chrome/shots/F3-busy-exhausted-reconciled.png` (server op cancelled) |
| Late capabilities keep a legacy chip (F5) | ThreadsPage queue latch | Console result line recorded in TASK-20743 `handoff.md` (queue stayed off, chip kept, message sent, 0 new file operations). The run's screenshots and `results.json` were overwritten by a later rerun and are not retained; no retained screenshot backs this row. |
| Text-only send uses the legacy path (F7) | `onSendFollowUp` | `chrome/shots/F7-text-only-legacy.png` (request has no `file_commit`) |
| Capacity warning en/zh-CN (F8) | `ThreadUploadQueue` | `chrome/shots/F8-capacity-warning-*.png` |
| Firefox five files | controller pump | `firefox/shots/FF-5-files*.png` (0 Begin 429) |

P11a (THR-413 TASK-20826): unresolved-operations row across New thread close and
page reload (T17), A2 busy/usage copy. Evidence in TASK-20826 output.

| State | Where | Evidence (TASK-20826 output) |
| --- | --- | --- |
| Unknown send/upload → close New thread → reopen → row → Check → resolved | `dispose`, `UnresolvedUploadsPanel` | `chrome/`, `firefox/` screenshots listed in `handoff.md` |
| Same after page reload | `custodyJournal`, `ThreadUploadController.restore` | `chrome/`, `firefox/` reload screenshots |
| Late result never clears a replacement draft | `commit` settlement guard | replacement-draft screenshots |
| Busy exhausted / usage being rechecked | `failureKindOf` `busy`, `usageRefresh` | A2 screenshots |
| Journal at its bound / cannot be saved: no eviction, new custody refused | `custodyJournal.admits`, `custodyRefused` | `TASK-20875` output (probe + screenshot) |

## Native recovery states and compatibility page (THR-387 S1b-A)

In the desktop app the native shell answers API/stream requests it does not
forward with exactly `{"detail":{"code":C}}`: status 503 for `no_target`,
`target_starting`, `target_unreachable`, `incompatible` (optional
`detail.side` = `host`|`app`|`unknown`) and `busy`; status 409 for
`target_changed`. `web/src/lib/nativeRecovery.ts` owns the parser and one
app-wide recovery store. Only that exact shape is recognized: the body's only
key is `detail`, whose only key is `code` (plus `side` for `incompatible`);
any other 503/409, including daemon errors that share a status, behaves as
before. An `incompatible` side outside the three values is treated as
`unknown`. The daemon emits none of these codes, so daemon-served browser mode
is unchanged.

`request()` throws `NativeRecoveryError` (a subclass of `ApiError` with the
same status/code/detail plus `recovery`), so existing per-feature handling
still applies. The direct-fetch artifacts calls (upload, list, download,
thread-attachment download and the attachment viewer's byte fetch, which
share one `fetchDownloadBlob` path, delete), `tasks.uploadTaskAttachment`, the bearer
bootstrap and both SSE helpers (`subscribeSSE` and
`features/jobs/jobEventsHook.ts`) record the same state. A recovery answer is
never an auth failure: it never clears or re-acquires the bearer and never
logs out; the 401 clear/re-bootstrap/replay path is unchanged. A stream that
opens to a recovery answer stops (no retry), like other non-OK opens; network
errors still retry. Streams are not resubscribed after Retry; a remount
(navigation) reopens them. Since S5-W1 (next section), `busy` is a
non-blocking notice and never this page state (W-1), any successful forwarded
response clears the state (W-2a), and in the desktop app a 409
`target_changed` re-reads `app.status` instead of setting the state.

While a state is active, `NativeRecoveryFence` (in
`shared/connection/NativeRecoveryPanel`) shows the panel in place of runtime
content, which stays mounted but hidden so drafts and page state survive. The
AppShell fences every routed page except `/orgs/:slug/settings/*`; Settings
fences only its target-backed sections (Capacity, Organization, Secrets, Task
attributes, Executors) inside the page, so the Settings sub-nav and the client-only
Preferences section stay visible and usable. Settings → Secrets
(`/orgs/:slug/settings/secrets`, org secrets v1, `features/settings/secrets/`)
appears in Organization after Workflow setup. It
lists names and updated times only, creates/replaces through a concealed
value field (no reveal or copy; writes fail closed where the renderer cannot
conceal), deletes with an inline confirmation, keeps Delete while the key is
locked, holds an unknown result for Check result without resending, and shows
named unavailability (its context names the selected remote Host, not this
computer) with no Secrets request on a remote Host. Sidebar and the AppBar Language
selector stay reachable, and the index route does not redirect to onboarding.
With no organization, desktop recovery still offers Settings in the sidebar.
The header and native entries work even during bootstrap. The desktop
`/settings/*` page opens Language by default, shows unavailable General
without an editor and offers Local service where supported. It shows no
account identity or stale org data and mounts no org queries. Client connection
opens Connection and Recovery returns to `/` for Retry or Recheck. A successful
empty org list still lands on onboarding. In browser mode without an org,
Settings stays disabled and `/settings/*` remains a not-found route.
The panel content centers when it fits and otherwise starts at the scroll
origin (short viewports or page zoom), keeping the action reachable by scroll. Copy (EN and
zh-CN) follows handoff v2.4 §2/§5: `incompatible` side `host` → update
HappyRanch on the selected computer (this app needs no update), `app` →
update this app (the computer needs no update), `unknown` → compatibility
unavailable with no guessed component. The machine code is shown verbatim as
details. Retry/Recheck (`retryNativeRecovery`) clears the state, notifies
read owners that keep their own latched failure (the Threads committed-page
owner retries a read that failed with `NativeRecoveryError`, through its own
generation-fenced path) and refetches active queries; a request that still
meets the answer shows it again. No other read owner with a latched
(skipToken/`enabled:false`) failure exists in `web/src`. The panel names
Connection in copy only. The user opens Connection from the desktop header.

`web/src/lib/apiContract.ts` is the web owner of `CLIENT_CONTRACT = 1`,
`MIN_DAEMON = 1` and the pure `isCompatible(health)`: compatible iff
`health.api_contract` exists with integer fields and
`min_client <= CLIENT_CONTRACT <= current` and `current >= MIN_DAEMON`;
missing or invalid metadata is incompatible. Bump rules mirror
`runtime/daemon/api_contract.py`. Focused checks:
`node --experimental-transform-types --test web/scripts/native-recovery.test.mjs`
(Node 24, repository root; transform-types is needed for TS parameter
properties).

## Native bridge v2 target generation (THR-387 S5-W1)

Web side of spec `docs/specs/2026-11-17-web-native-bridge.md` §12. The desktop
app is detected only by origin `happyranch-app://app` with the
`window.happyranchConnection` facade; every other page (daemon-served
`happyranch web`, Mac) is browser mode: the generation is the constant
`browser`, no header is sent and none of the logic below runs.

- **Store** (`web/src/lib/native/target.ts`): seeded from `app.status` and
  updated from `app.stateChanged` (closed v2 `appState`, parsed by
  `native/appStatus.ts`; invalid payloads are ignored). A status reply is
  applied only if no event arrived meanwhile. The store also drives the page
  recovery state: `ready` clears it; `no_target`, `target_starting`,
  `unreachable` and `incompatible` set the matching state; `busy` is a notice.
- **Header**: `schemeFetch` in `lib/api/client.ts` (used by `request()`, the
  artifacts and task-attachment direct fetches) and both SSE helpers send
  `X-HappyRanch-Target` with the native-issued generation;
  `GET /api/v1/auth/bootstrap` is exempt. Until native has reported a
  generation, requests wait for the first `app.status`; if none is available
  nothing is sent (reads show the `target_changed` state, changes fail as Not
  sent).
- **Pinning** (`pinTarget`/`repinBeforeSend`): `request()`, the artifacts
  helpers and the task-attachment upload pin the generation once per logical
  operation, before any preparatory await (bearer bootstrap, multipart
  preparation), and keep it across the 401 clear/re-bootstrap/re-send. If the
  generation changed before a send, a change is never sent to the new target:
  this includes the explicit-token Workflow Setup caller (its
  saves pass `auth: { token: getToken }`, so the bearer is prepared after the
  pin and still sent once, including on 401, without clearing the bearer);
  `NotSentError` / Not sent (that send never left the page; a 401 is a
  definite refusal, so nothing was applied). A GET re-pins once and is sent
  under the new generation. Browser mode keeps the unchanged single 401
  re-send.
- **Stale drop**: a GET whose captured generation is no longer current is
  rejected with `StaleTargetError` (a `NativeRecoveryError`, never recorded as
  a state): no cache write, toast or draft update. The generation is
  rechecked after every asynchronous error-body read (client, both SSE
  open handlers and the bearer bootstrap), so an old body never publishes a
  notice or recovery state for the new target. The bootstrap is exempt from
  the header only: one generation is captured when the shared in-flight
  bootstrap starts (callers under a newer generation start their own
  bootstrap instead of sharing an older one), and a failed body that finishes after a switch publishes
  nothing (`BootstrapStaleError`); `pinnedToken` turns it into
  `StaleTargetError` for a read and Not sent for a change (browser mode and
  the stored bearer are unchanged). A change (non-GET) that is stale, answered 499
  `cancelled`, whose fetch rejects (transport loss, even with no generation
  event: upstream bytes may already have been forwarded) or whose body read
  fails is `ResultUnknownError` with the Result unknown notice; it is never
  retried. A caller's own abort keeps its `AbortError`; explicit pre-forward
  refusals (409 `target_changed` Not sent, 503 codes, 429 Throttled) stay
  distinct. So does native's exact pre-forward `403
  {"detail":{"code":"remote_read_only"}}` (S8-2b): when `app.stateChanged`
  lands before its headers or during its body, a change still fails as
  `RemoteReadOnlyError` (403 `remote_read_only`, nothing sent, no notice,
  never re-sent), recognised only from that exact status and body; every
  other stale answer stays Result unknown.
- **On change** (`native/queryClient.ts`, attached in `AppProvider`): query
  hashes include the generation of the last switch; a change cancels queries,
  moves each mounted observer to its new-generation key (one fetch under the
  new generation), removes all old-generation queries, retries latched read
  owners (as an explicit Retry) and aborts old-generation streams. Feature
  query keys are unchanged and nothing remounts. `subscribeSSE` resubscribes
  in place once the new generation is known; `useJobEventStream` re-runs its
  stream effect for the new generation.
- **Editor custody** (`custody` key prefixes; `AppProvider` passes
  `['settings']`): a mounted observer of a custody key that already shows
  data is NOT moved. It stays suspended on its older-target entry with the
  same data object (no fetch, refetch or invalidation refetch, and no
  new-target data ever lands in it), so data-gated editors such as the
  Settings Organization form stay mounted and keep their drafts; old data is
  never used as the new target's entry. While any custody hold exists, no
  change (non-GET `schemeFetch`) is sent to the current target: Not sent,
  draft kept. The pin is scoped to the observer's original logical query
  key: same-key rerenders keep it, but when the owner gives the SAME observer
  a different key (for example Settings following an org change in the
  sidebar) that observer is released and the new key resolves and fetches
  under the current generation. The hold ends when its last observer leaves
  (navigation, unmount or such a re-key); a new mount reads the new target. A custody read still
  loading at the switch moves like any other. Owner UI for the held state
  (re-key, carry or discard the draft) is S6-W1.
- **Transient recovery**: when busy/throttled clears (a native `ready`
  status or a later successful forwarded response), active queries that
  failed with a transient native error (503 `busy`, 429 `too_many_requests`,
  including the bearer bootstrap) are refetched once. A read still pending
  when the signal fires (a bootstrap busy body or the final GET backoff
  attempt) is not missed: each query records the recovery epoch its fetch
  started under, and a transient failure that settles after a newer signal
  is refetched once. Mutations are never retried. `RootRedirect` routes only on a successful (possibly empty) org
  list; a pending read shows Loading and a failed one the shell error copy, so
  an existing install is never sent to onboarding on failure (browser mode
  too).
- **409 `target_changed`** (desktop): re-read `app.status`. A GET refetches
  once when the generation is unchanged (a changed generation is dropped as
  stale and refetched by its new owners); a change is `NotSentError` with the
  Not sent notice and is never retried. A stream waits for the new generation
  before resubscribing. Browser mode keeps the S1b behavior.
- **429 `too_many_requests`** (native per-view cap) is `ThrottledError` /
  the Throttled notice, distinct from **503 `busy`** (host busy, W-1). Both
  are non-blocking: GETs and stream opens retry with backoff (0.5/1/2 s; 3
  GET retries, streams capped at 5 s), changes fail at once and are never
  retried. The next successful forwarded response clears busy/throttled and
  the page recovery state (W-2a); a stale response clears nothing.
- **Notice** (`shared/connection/NativeNotice.tsx`, mounted once above the
  routed page): busy/throttled ("retrying") clear themselves; Not sent ("your
  changes are still here") and Result unknown ("check the result before
  trying again") stay until dismissed. It never hides the page and never
  resends anything; owner-specific Check result reconciliation is S6-W2.
- **Menu state and prompt URL**: `deriveConnectionMenuState` /
  `useConnectionMenuState` expose the app.status-derived target, state,
  candidate phase, local running state and Access-not-saved badge for the S6
  dialogs (no UI here). Copy-paste CLI prompts in `shared/connect` use
  `getPromptBaseUrl()`: the page origin in browser mode, otherwise
  `local.prompt_base_url`; when that is null (remote target or not yet
  known) no token is minted and the flow shows that prompts are available
  only while using HappyRanch on this computer.

Focused checks (Node 24, repository root):
`node --experimental-transform-types --test web/scripts/native-bridge-v2.test.mjs`.
They exercise the real transport/query modules with fetch, bridge and
QueryObserver stubs (module coverage). `AppProvider`/`routes.tsx` wiring and
rendered editors are not executed by them (JSX); live WebKitGTK/native
behavior is not covered either.

## Desktop Settings and Connection (THR-455 Draft 3)

Settings uses [the shared page](#settings). The desktop web header, native
menu and shortcut remain entry points. The web host in
`features/desktop-dialogs/DesktopDialogs.tsx` owns Connection, which stays
modal inside Main. Focus goes to the Connection heading and stays inside.
Escape and Close return focus to the opener, falling back to a recovery
control or the Main landmark. Backdrop clicks do nothing. The Settings
action closes Connection and opens the fresh default without changing the
connection attempt. Opening Connection from Settings goes through the
Settings owner gate and leaves the selected page underneath.

Native presentation mode (`isDesktopShell()`) detects the app scheme or the
`call` and `on` facade. It confers no bridge capability. Focused checks use
`node --experimental-transform-types --test web/scripts/desktop-dialogs.test.mjs`.

Native entry: in native mode the provider subscribes once, at the Main shell
(including recovery states), to `app.dialogRequested` through the existing
`window.happyranchConnection.on()` facade and unsubscribes on teardown. The
data must be exactly `{"schema":2,"dialog":"settings"|"connection"}`
(`protocol/native-connection-bridge.v2.json#/$defs/dialogRequested`, bridge
spec “v2 dialog request event”); malformed JSON, missing or extra keys, another
schema or an unknown dialog are ignored without changing the current dialog.
A valid event uses `openDesktopDialog` with no invoking control. A direct
repeat keeps the current Settings editor. Fresh entries open General for
the selected org or Language without one. A shell whose `on()` refuses the
event name has no native entry.

This computer lists Local service (`features/settings/local/` at
`/orgs/:slug/settings/local` or `/settings/local`)
whenever native admits `local.status`; a shell that refuses it
`unsupportedCommand` (a shell without the S7-L2 local commands) lists nothing and that page says it is not
available. While a remote target is selected (`app.status` target kind
`remote`) the group and the page show the C5 note “These controls affect this
computer, not {host}.” with that target's name, and the page stays usable.
The page reads `local.status` and `local.update.status` on open and when
`app.status` local running changes, and shows Checking, Off/Running/Starting/
Unknown, foreground (running inside this app: every control unavailable), the
keep-running switch (Off / Fully on / mixed Partly on with Repair and Turn off;
unknown is never shown as Off; Linux hints say the opted-in daemon starts at
desktop login, not boot, so it is unavailable after a reboot until login; the
Partly on hint names the older start-at-boot setup, says Repair moves it to
desktop login without starting/stopping/restarting HappyRanch, and that closing
the app while Partly on stops HappyRanch) and update status (Update installed emphasises
Restart). Restart HappyRanch is always visible (THR-371) and disabled only
while checking, busy, unknown, unsupported or unresolved; it restarts the
service only, never the app or this dialog. Native owns consent and the one
mutation slot: a refusal shows its named copy (cancelled/busy/owner save/
in-flight change) and changes nothing; an unknown effect shows Restart failed
or the action's unknown result with Check again, and every mutation stays
disabled until a fresh fully known `local.status`. Native Start/Restart return
this computer's closed `readmission` result (`ready|unreachable|incompatible|unknown`,
with the existing incompatibility object only for `incompatible`, otherwise null),
even with a remote selected; other local mutations omit it, and a Start/Restart
result without it is unreadable (unknown effect). The local result never changes
selected-target `app.status`, carries no URL/credential and is never an
effect-retry signal. After Start/Restart the page shows the C6 steps separately
(service result, ready check, compatibility check) ending in Ready or a named
mismatch (service older than the app: update the service and restart again; app
too old: update the desktop app; compatibility unknown), unreachable, or not
confirmed (`unknown`). Under a remote selection the steps come only from
`readmission` (remote `app.status` is never read as local compatibility), the
outcome adds "{host} is not affected" and the C5 note stays visible. Under local
selection `app.status` drives the steps and a settled `readmission` that differs
from it is shown as a named disagreement (both answers named, attention tone).
Only a fully passed Ready uses the OK tone. Recheck / Check again only re-read:
under remote selection `local.status` and `local.update.status` (the earlier
readmission is kept); under local selection those plus `app.status`, whose fresh
answer supersedes the readmission. Nothing retries or replays a mutation.
Mac MAC-3 (PR #1889, Founder THR-387 seq164) adds closed `appProcess` mode
with Start/Stop/Restart of the existing owned child and `keepRunning:unavailable`.
The keep-running row is plain **Not available on Mac / Mac 上不可用**, including
while local status is loading; it has no switch/Repair/Turn off control. External
daemons report observations and refuse mutations. Native custody survives Main
loss until explicit settled status reconciliation. Mac invalidates local
compatibility and reruns AppAPIHealth through the existing per-request
LocalTokenCredentialProvider/daemon.token path. It adds no bootstrap custody,
selects no target and preserves remote appState. Update status is unknown
(no installed-daemon hint); normal Quit still stops the child. The app daemon has
no LaunchAgent,
RunAtLoad or automatic login launch and no after-Quit keep-running. Remote
connector launchd machinery is a separate lifetime. The legacy Main
phase strip is removed. Mac native execution and visual acceptance remain QA.
Real Restart sheet attachment is NOT VERIFIABLE in the SwiftPM XCTest venue
(build92: inactive/nonrunning NSApp, Main without a screen/window number, and
plain NSAlert probe without attachment). Production presentation is unchanged.
Consent coverage checks the production alert construction in EN/ZH, computer
name, Cancel first and Return-default, Restart second without a key equivalent,
Cancel/timeout versus Restart response mapping, and no-Main/already-presenting
guards. The real-child keeper drives Start/Stop through the bridge, verifies a
mapped decline causes no restart, then drives the bridge's confirmed Restart
branch with a mapped Restart response and AppDelegate's real post-consent effects.
It checks PID replacement, busy→ready and synchronous Quit's
per-PID absence before fallback. These checks do not prove sheet attachment.

The Connection
dialog body is `features/connection/ConnectionDialogBody.tsx`, composed by
`routes.tsx` through `renderConnectionBody` (see
“Connection dialog contents” below). THR-387 seq146: the desktop window header
is web UI, not native chrome. `features/desktop-dialogs/DesktopHeader.tsx`
(mounted by `AppShell` only behind the detected native bridge; browser mode is
unchanged) renders the Connection and Settings buttons, the `app.status`-derived
target/status pill and candidate line, the persistent Access wasn't saved
warning (opens Connection) and the explicit "… unavailable · Retry" action after
a failed open; see the bridge spec “v2 dialog request event” for the exact copy
and what counts as a failed open.
The header is capped at one quarter of the shell height with internal vertical
scrolling. Wrapped labels at 760×560 / 200% text keep their full content
reachable while leaving room for
Main and its navigation, including the smaller web viewport inside a 760×560
native window. The existing capture planner includes this scroll pane and still
steps by 75% of each visible viewport; its sixteen-page bound is unchanged.

Linux keeps a plain default system title bar, with no custom GTK header or
Quit/Relaunch/Exit anyway controls. Ctrl+Q and close retain native confirmation.
Document-load failures show native error + document Retry. Relaunch lives only
on app-incompatible NativeRecoveryPanel with `app_relaunch === true`; this one
optional closed appState boolean is emitted by Linux Main in status/events.
Absent/false (including unmodified Mac) means unsupported: guidance/Recheck only.
`app.relaunch` takes exactly `{}` and requests the existing guarded lifecycle;
it adds no service or daemon effect. Exit anyway is a choice inside the native
blocked exit prompt, routing to recovery Quit with the existing loss warning
and native service checks. The web header buttons use the same `openDesktopDialog`
request and owner gate as native `app.dialogRequested`. S6-W3-L's reviewed v1 Host/client commands
and `host.stateChanged` remain admitted on Main, using the existing shared
`host_bridge.py` and ClientUI/model owners. The native Connection window and
its Linux payload are retired. On CSP/frame revocation or `pagehide`, pending
mutations reject with `documentChanged`, effect `unknown` and recovery
`nativeRecovery`, without replay.
Read-only calls retain effect `none` / recovery `refresh`; new calls after
retirement are refused before dispatch with that same no-effect shape.
`app.ownersChanged` now supplies native commit/disconnect summary evidence,
including `owner_edits_pending` after the unknown/pending refusals; the web
pushes it (S6-W2b, see the owner gate section below). Native lifecycle
requests/decisions remain S7-L3.
Layout (C4): at md and wider a large centered
dialog with a left nav rail; below md (for example 760×560 at 200%) the dialog
fills the Main content area, nav groups stack and items wrap above the page in
one vertically scrolling column, and choosing a page scrolls it into view.
Unsaved drafts and sent saves are protected on close/switch/page change by
the owner gate below.

### Connection dialog contents (THR-387 S6-W3)

The Connection dialog (`web/src/features/connection/`) replaces the S6-W1
placeholder. It reads native state only and keeps no second store:

- **Sources.** The one #1774 app-status store (`useNativeAppStatus`) supplies
  the active target, state, candidate phase/deadline, `incompatible` and
  `access_unsaved`. The v1 `client.*`/`host.*` commands admitted on Main
  (#1782) go through `web/src/lib/native/connection.ts` (`callConnection`,
  closed v1 parsers, `ConnectionRefusal`/`failureOf`, `subscribeHostState`),
  which uses the same bridge accessor as `target.ts`, so
  `__setNativeBridgeForTests` covers it. Nothing reads
  `window.happyranchConnection` directly. `client.status` is read on open and
  once per `app.stateChanged` (coalesced), with one `client.savedComputers`
  discovery on open. `host.status` is read on open and `host.stateChanged`
  applies newer sequences only. Results stay in component state.
  Enable also subscribes to host.enableFinished before dispatch, matching the
  native-generated operationId from admission. One early event may await its
  Promise continuation. The native observer survives active_operation cleanup.
  Typed enablePreparationFailed retains its literal EN/zh-CN reason and unknown
  effect through read loss. Terminal delivery invalidates earlier reads/events
  and starts fresh host.status; only a fresh known state lifts unsafe-action
  holds. Check current status is read-only. Completed means worker completion,
  never confirmed Ready. Invalid/unsupported/no-result peers keep status-unclear;
  unsubscribe/close/context replacement drops observation without replay.
  Enable is rendered only after a host snapshot exists; failed reads retain
  that snapshot. The no-snapshot preparation-reason case is covered in the
  model/Node venue, not by an unreachable mounted one-click sequence.
- **Close is not Cancel or Disconnect.** Closing only unmounts the body;
  native keeps the attempt. Reopening re-reads `app.status`, `client.status`
  and `host.status` and replays no action.
- **Order.** The live attempt comes first (Switch / Cancel on top, so Cancel
  is visible on open at 380×280 CSS px), then the current connection, the
  “Access wasn't saved” detail, Connect another computer (Paste invite, saved
  computers with Connect / Remove local access) and Host management.
- **Candidate.** Each phase is named (Signing in, Waiting for approval, Ready
  to switch, Connection failed, Cancelled) with “Connecting to {name}…
  You're still using {active}.”, the deadline and the v1 steps. A candidate
  is never labelled Connected; Ready to switch needs the explicit Switch.
- **Switch and Disconnect.** Both ask the contextual owner gate over EVERY
  owner first (new effects `switchTarget` / `disconnect`: “Discard changes and
  switch computer / disconnect”). The request is bound to what the user
  chose: Switch to the candidate's kind/id plus the target in use, Disconnect
  to the active target. Any status change that no longer matches (Cancel, a
  replacement candidate, a phase change, a new target) drops that choice for
  good, while the gate itself stays as it is. After consent the body
  revalidates the choice, awaits native's receipt for the current owner
  summary (`awaitOwnersReceipt`), freezes saves with `holdOwnerSaves()`
  (`lib/native/owners.ts`), revalidates again, calls `client.commitSwitch` /
  `client.disconnect`, and releases the freeze when native answers. A changed
  choice sends nothing and asks for a fresh explicit Switch / Disconnect
  (`connection.refusal.switchChoiceChanged` / `disconnectChoiceChanged`). If
  the receipt is lost, nothing is sent (`connection.refusal.receipt`). Every refusal has named copy
  with no automatic retry: `owner_save_pending`, `owner_save_unknown`,
  `owner_edits_pending` (each lists the affected owners), `non_get_pending`,
  `target_starting`, `target_unreachable`, `incompatible` + side,
  `documentChanged` / `stateChanged`, `busy`. An unknown effect says the
  result couldn't be confirmed, never “not switched”.
- **Cancel attempt.** `client.cancelAttempt` is busy-exempt. The owner gate
  also renders an optional “Cancel connection attempt” row
  (`OwnerGate.tsx` `CandidateCancelRow`, M13) while an attempt is in flight or
  ready. It does not resolve the gate, discard drafts or bypass a hold.
- **Outcomes (M9).** Native `effect`/`recovery` drive the copy: `unknown`
  gives result-unknown copy plus Check again; “nothing changed” only for
  `effect: "none"`. Explicit retry reuses the same command and record while
  that record is still listed. A saved computer is marked “current” only for
  the committed remote target (`app.status` target remote, no candidate,
  client connected); native points `activeComputerRef` at an attempt's record
  before any commit, so attempts never show “current”.
- **Compatibility (C6).** For a remote Host-side mismatch: “Update {Host}”
  (with or without metadata; the reported contract range is shown) plus
  Recheck (an `app.status` re-read) and “Choose another computer”. For a local
  service mismatch: update the service, restart only the service, then recheck
  (guidance only). For an app-side mismatch: update the desktop app. Unknown
  side: “Compatibility unavailable”. There are no Restart or Relaunch
  buttons (M12).
- **Access wasn't saved.** Shown while `access_unsaved`. Retry protected
  saving (`client.retrySave`) is offered while the client is connected;
  otherwise the dialog explains that connecting again needs a new invite. This
  copy is separate from the C3 save-failure copy.
- **Host management.** Uses `host.status` / `host.stateChanged` and
  enable / turn off / create invite / approve / reject / next device / revoke.
  Turn off and Revoke ask for in-dialog confirmation, then native consent. An
  action with an unknown effect stays “not confirmed”, with no lifecycle
  controls, until a newer successful observation (`host.status` read or
  `host.stateChanged`); Check again and failed re-reads do not clear it. The section is hidden when `host.status` answers
  `unsupportedCommand` (Mac: no host role; no `bridge.hello`, M8).
- **Locale.** All copy is in the `connection.*` catalogs (EN + zh-CN). Keys
  were moved verbatim from `web/connection/src/strings.ts`; Linux no longer
  packages that shell, while Mac still consumes it. Native-generic names are shown as given, except
  “Saved computer N”, which is re-localized (M15).

Pure rules live in `connectionModel.ts`. Focused checks:
`node --experimental-transform-types --test web/scripts/connection-dialog.test.mjs`.

## Config owner registry and contextual owner gate (THR-387 S6-W2a)

Handoff v2.4 §3 and corrections C1–C3. `web/src/lib/owners/ownerRegistry.ts`
is a pure registry (one per app document, created by `OwnerGateProvider` in
`routes.tsx`, browser and desktop mode alike). Every config editor that can
hold unsent edits or a sent save registers an owner through
`useConfigOwner()` (`web/src/shared/owners/`) while it is mounted, with
`{scope: main|settings, page, subject?, org, computer, section?}`. `settings`
owners are desktop Settings editors (`<OwnerScope>` in
`SettingsPage.tsx`); everything else is `main`. `computer` is null for This
computer (localized at render) until the S5 native status store supplies a
selected remote name. Status is derived: `pending` (a sent save has no result)
> `unknown` (transport/authority lost, 5xx, 408, `409 target_changed`,
`499 cancelled` / `ResultUnknownError` (a forwarded save interrupted by a
target switch), an unreadable answer) > `failed` (a 4xx refusal, draft still unsaved) > `dirty` >
`confirmed` > `clean`. A save is tagged with the draft revision it was sent
for: a success for an older revision never marks a newer draft saved (the
registry reports `current: false` and the owner stays dirty); an older failure
never marks a newer in-flight save failed; a sent save is never discardable.
The registry does not protect a draft by itself: each editor must either honour
`current` or refuse draft edits while its save is pending. Organization,
custom-skill metadata and the Work Hours tier/eligibility dialogs honour it (a
dialog closes only when the acknowledged draft is still current; a newer draft
typed via Back stays open and dirty against the saved value); Agents detail
refuses repository add/remove while its save is in flight (executor/model/effort
already did), and the system prompt editor disables its textarea while sending.
Organization binds the save to the submitted draft revision so edits made
during the request stay unsaved. While an owner's result
is unknown it gets no new save ticket (`beginSave` returns null, callers
disable Save): only same-owner **Check result** can clear it, and only a
confirmed failure (`not_saved`) permits an ordinary retry. Check result
compares the complete submitted payload. Organization compares every sent
field. Custom-skill create needs a catalog row whose name, sent description and
current `content_hash` (SHA-256 of the sent SKILL.md) all match — an existing
slug alone keeps the result unknown; a new version needs a newly listed
version with the sent content hash; metadata, eligibility and
retire/restore/purge reread the skill. Editor teardown releases its owner, but
an owner with a pending/unknown save stays registered (detached) and keeps
holding until that save settles or is reconciled; the desktop Settings pane
keeps its editors mounted (error shown above) when a reread fails after data
was loaded.

`selectOwnerBlocking(owners, affects?)` is the pure aggregate S6-W2b pushes to
native (`app.ownersChanged`) and S6-L/S7-L3 use for close/Quit/target commit: `level`
is `hold` when an affected owner is pending/unknown, `prompt` when one is
dirty/failed, else `none`, plus the affected non-clean owner list.

The shared gate (`OwnerGateProvider`) checks every affected owner before
leaving a page, changing organizations or opening Connection over Settings.
On desktop, a same-org Main editor with unfinished work stays mounted in its
own route while Settings is visible. Returning to the same path and query
keeps that editor. The mounted team escalation policy editor also stays
on its route when the text is unchanged. An untouched starter can have a
pending activation, a result awaiting verification or an exact retry.
Opening Settings dismisses an unsubmitted confirmation. Returning does
not reopen it or send anything. Only unsent edits require leave consent
for this editor. Capacity still guards departure from its own Settings
page. A successful custom skill
creation behind Settings leaves the selected row and focus alone. Returning
to the create entry opens the saved detail without another POST. A foreground
creation opens detail immediately. Leaving for another page checks both
editors together.
The assignment link returns to the focused Agents roster without selecting
the first agent. Changing organizations checks both scopes. Switching
Organization fragments retains the same editors and their save owners.
Path, query and org compare the page Main actually shows: while a Health URL
is current that is the System health panel's background page
(`lib/healthPanelLocation.ts`, THR-408), so opening or closing the panel over
an editor (button, Esc/close/overlay, Back/Forward) and Health-only `?evidence=`
replacements affect no owner and never prompt or hold, while a link out of the
panel or Back/Forward to a different page still asks the gate. The blocker uses
the same comparison (`mainPageChanged` in `lib/owners/ownerTransitions.ts`) for Capacity and team
escalation policy, so their private dialogs also stay closed for the panel.
Outcomes: nothing affected → the
transition runs; dirty/failed → one prompt naming each owner's page · computer
· org, **Keep editing** (default focus, Escape and the close button) or
**Discard changes and close / open Connection / change page / change
organization / leave this page**, which rechecks all owners and discards only
unsent edits; pending/unknown → a waiting panel that cannot be escaped or
discarded (no close button, Escape does nothing), naming each owner, with
**Check result** for unknown owners that can reconcile (a fresh same-context
read) and **Back to {page}** to cancel the transition; when the results arrive
the gate re-evaluates and runs the transition or shows the prompt. A repeated
request, including Back or Forward, refocuses the open gate. The original
destination and action stay bound to the affected owners. Discard requires
the current owners and draft revisions to match the displayed list. Keep
or Back to the editor cancels that exit even if a save settles later. An
old-org draft is never shown or saved under another org, which each editor
proves individually rather than by assuming an unmount: the shared Settings
page panels (Capacity, Organization,
Executors) are keyed by org; the Main custom-skill create/detail routes remount
on an org/skill change (`KeyedByParams` in `routes.tsx`, keyed on the route's own
params, not the root router's real-URL splat, so the Health panel opening over
them does not remount them); the team escalation
policy card is keyed by organization, agent and team; and every draft-holding owner resets its
draft on Discard (`onDiscard`: Organization, Executors binary path, Capacity,
custom-skill create/metadata/version/eligibility, agent detail including the
typed Add repository fields, the agent system prompt, skill assignment,
policy). Agents detail also resets its whole draft, including repository
staging, when the org or agent changes. The Work Hours tier and eligibility dialogs belong to the
org they were opened for: Discard closes them, and any org change closes them
before they can render or save under the new org. A reread (Check result,
lifecycle, a save's refresh) moves an editor's saved baseline but never
overwrites a newer unsent draft: custom-skill metadata adopts the reread
values only while its draft still equals the previous baseline, so a newer
draft stays dirty and leaving still prompts.

One router blocker handles both the shared gate and editor-specific leave
dialogs. Capacity and team escalation policy
register with `ownNavigationGuard`. When exactly one such editor is mounted
and its unsent edits are the only outstanding work, `useOwnNavigationBlocker`
presents its own **Stay on page** and **Discard and continue** prompt.
The shared prompt or hold covers the other cases (`sharedRouterGuardNeeded`),
including pending and unknown Capacity saves.

The blocker stays mounted through settlement. A repeat, including an otherwise
allowed history traversal or a desktop Settings or Connection request,
refocuses Stay in the private dialog. Its original destination, proceed and
cancel callbacks stay together. Stay and Escape cancel that exit. Discard
checks the affected editor's identity, draft revision and unsent status again.
If the draft changed or another affected owner now needs protection, the
exit is cancelled and the user can request it again.

The policy leave dialog stays available even when the Agents or Teams list
is loading or fails. The editor keeps the unsent text pair, original
selector, baseline, revision and unload warning. It also keeps any pending
submission, result and exact retry, even for an unedited starter. The
controls, confirmation and policy queries unmount. After a failure behind
Settings, both list refreshes must settle before the card remounts,
even if the user returns during recovery. Editing resumes only
after the lists confirm the same organization, manager and team and the
policy read succeeds. An interrupted submission is never replayed on
recovery. Only an explicit exact retry reuses both original request IDs.

A matching receipt waits for eligible authoritative readback. A verified
save advances the baseline without replacing newer edits or reviving a
cancelled exit. Confirmed identity or eligibility loss cancels an affected
exit, including a shared one, and retires the editor and its operation.
Regaining eligibility starts from the current projection.

The Work Hours tier and eligibility dialogs ask the gate before their close
button, Escape and Cancel.

Registered editors: Settings Organization form (`settings.organization`) and
its Work Hours toggle and eligibility editor (`settings.workHours`, all
`PUT /orgs/{slug}/settings/org`), Capacity, Executors binary registration and
custom-profile removal, Main Agents detail (executor, model/reasoning effort
via `PUT …/agents/{name}/model`, repos, and the typed-but-not-added Add
repository fields), the agent system prompt editor as its own owner
(`agents.systemPrompt`, `PUT …/agents/{name}/system-prompt`; an unsent draft
prompts, a sent save holds even after the editor unmounts; a save settles as
saved only when the PUT is acknowledged AND the verification read matches the
receipt — an acknowledged save whose verification read fails or disagrees
settles unknown (held, not discardable, new saves refused, editor Cancel
disabled), never saved first; for that acknowledged save only a matching read
(Check result or the editor's Reload returning the sent text with the receipt
revision) settles it as saved and lets a queued transition continue — a failed
or disagreeing read keeps it unknown and held with the draft kept, because a
different current value cannot prove an acknowledged write failed; only a
never-acknowledged (lost) PUT may reconcile on a disagreeing read to a confirmed
failure with the draft kept), Skills assignment, custom-skill
create, and custom-skill metadata/version/eligibility/lifecycle writes, the
team escalation policy page draft (`agents.escalationPolicy`), and the Main
Work Hours tier editor (`work-hours-config/TierEditorDialog`, behind
`work_hours_ui`). Coding has no writer on main (read-only original-save
lookup). Not registered inside Agents detail: the addressable-name editor
(`shared/identities/AddressableNameEditor`, its own drafts keyed by
org/kind/agent, so a draft is never sent to another org, but leaving does not
prompt for it), the one-shot Retire confirmation dialog and knowledge instill
operations (operations, not config drafts). Save results use `OwnerSaveNotice` (C3): “Couldn't save {page} on
{computer} · {org}. Your changes are still here and aren't saved.” / “无法保存
{computer} · {org} 的{page}。你的更改仍保留在这里，尚未保存。”; unknown keeps Check
result; connection-attempt errors keep their own copy. Capacity keeps its
existing per-cause save copy and reconciliation. Browser mode: the only change
is that genuine unsaved edits and outstanding saves are now gated on in-app
navigation (previously only Capacity and the team escalation policy page
prompted), the C3 copy replaces the Organization failure line, and a changed
read no longer overwrites unsent Organization edits. Focused checks:
`node --experimental-transform-types --test web/scripts/owner-registry.test.mjs`.

### Native owner summary push and lifecycle gate (THR-387 S6-W2b)

Desktop only (`web/src/lib/native/owners.ts`, mounted by
`shared/owners/NativeOwnersBridge.tsx` inside `OwnerGateProvider`); browser mode
(no bridge) is a no-op. After subscribing to `app.lifecycleRequested`, the web
pushes the closed v2 summary `{schema:2, blocking, counts}` of EVERY registered
owner (Main and Settings, detached owners included; no org/page filter, so an
old-org owner whose sent save is unresolved keeps counting after an org switch)
through `call("app.ownersChanged", …)`: once initially, then on every registry
change. Counts are the owners per status (dirty/failed/pending/unknown, capped at
255); `blocking` is `selectOwnerBlocking(owners).level`. Calls are serialized
(one in flight) and deduped only against the last ACKNOWLEDGED summary; a failed
push clears it, so the next identical summary is sent again; there is no timer
retry. The payload carries no page, org, computer, owner id, draft or error text
and is never logged.

Save admission: `useConfigOwner().track()` (and `sendable()`, which Agents detail,
Capacity and the agent system prompt editor await after their own `begin()`) sends a registered save only after
native acknowledged (`"{}"`) the summary showing it pending. A refused, lost or
unanswered (5 s) push holds the save: nothing is sent and the ticket settles
`failed`, so the existing C3 failed copy shows (Capacity shows the same sentence
in its banner; the system prompt editor shows it under the editor).
Receipt admission counts as pending. `track()` is single-flight per owner: a
synchronous latch is set before the receipt wait and held through the request,
and released when the save settles (held, saved, failed or unknown). While it
is held `owner.busy`/`owner.isBusy()` are true, `begin()` returns null and a
second `track()` is refused with nothing sent. Editors disable their submit
control on `busy` as they do on the request's pending state (custom-skill
Create also disables its fields), and check `isBusy()` before replacing the
payload a Check result compares against, so a refused reentrant submit never
replaces an unresolved payload. Editors that call `begin()`/`sendable()`
themselves keep their own latch.

Lifecycle: a strictly valid `app.lifecycleRequested` (exact keys, schema 2, ID
`[A-Za-z0-9_-]{1,64}`, action close/quit/relaunch; anything else is ignored) runs
the ONE contextual gate over every owner, with **Discard changes and close /
quit / relaunch** (“放弃更改并关闭 / 退出 / 重启”). The gate outcome is answered once per
ID on the same call with `gate:{requestId, decision}`: proceed only when the
summary read at send time is `none` (otherwise keep); Keep editing, Back or
another gate already open answer keep; a repeated ID only focuses the open gate.
From a proceed answer no new save is admitted; a definitive refusal
(`effect:"none"`) restores saving, a lost acknowledgement keeps the hold. A
reload starts with empty module state and sends its own initial summary; nothing
is replayed. Linux native accepts closed gate-bearing summaries and emits
`app.lifecycleRequested` for close, Quit and Relaunch. Decisions must match the
outstanding request and current Main document; Keep cancels, and proceed is
consumed once after checking owners and native transfers. Pending/unknown saves
hold exit. Document replacement, unsubscription or WebKit death drops the
request and retains unresolved uncertainty; explicit recovery Quit uses a native
loss warning. Native confirmation rechecks owners and local service state before
applying the existing keep-running policy. Focused checks:
`node --experimental-transform-types --test web/scripts/native-owners.test.mjs`.

## Remote read-only configuration (THR-387 S8-2b)

Handoff v2.4 §4. `web/src/lib/remotePolicy/` imports the SAME authoritative
`protocol/remote-client-config-policy.v1.json` the Linux app ships, through the
`@happyranch/remote-client-config-policy` build alias (`vite.config.ts`
`resolve.alias` + `tsconfig.json` `paths`, also pinned by
`web/scripts/i18n-source-inventory.mjs`; the dev server allows that one file).
`REMOTE_OPS` names all 21 v1 `config` entries; `useRemoteReadOnly(...ops)`
returns the remote Host name only while native `app.status` reports a remote
target AND an op is a policy entry; `useRemoteHost()` returns it for any
remote target. Browser mode, This computer and a desktop whose status is not
yet known keep existing behavior. While native's committed target is remote it
answers every matching request with `403 {"detail":{"code":"remote_read_only"}}`
before forwarding (`isRemoteReadOnlyError`); the disabled UI is presentation,
native is the enforcement.

On a remote target the config controls stay visible but read-only with
“Read-only on this connection. Change this on {Host}.” / “此连接仅可查看。请在
{Host} 上更改。” (`shared/remotePolicy/RemoteReadOnlyNote`): Settings →
Organization (all fields incl. Work Hours, Save disabled; Discard stays),
Settings → Executors (binary register, Connect a CLI, custom-profile
Reconnect/Remove; Validate stays available), Main Agents detail model/effort
and CLI (a CLI change also resets the model), Add agent, skill assignment,
custom-skill create (incl. deep links) and detail metadata/new
version/retire/restore/eligibility Save (Preview stays), Main Work Hours tier
and eligibility dialogs, and schedule **Edit** (the policy classifies
`PATCH …/schedules/{schedule_id}` as configuration; Pause/Cancel/Renew and
other schedule operations are unchanged). Host-wide create organization (Add
organization, onboarding) and custom-CLI failed-connection Validate
(`/retry`)/Clear (`/forget`) say “Unavailable on this connection. Do this on
{Host}.” Settings → Capacity is named unavailable (the Host shares
no reads): “{page} is unavailable on this connection”, with recovery to change
it on the Host or switch to This computer; Capacity adds “Affects all
organizations on {Host}”. Language and HappyRanch on this computer are local
and unchanged (C5).

A `403 remote_read_only` (e.g. native committed a remote target before
`app.stateChanged` reached the page, including when the event lands while the
response is in flight) is a confirmed failure that keeps the draft. The
refusal is recorded from the response itself, never from app status alone
(`lib/remotePolicy/refusal.ts`): `useConfigOwner` records it (from `track`,
or `settle(ticket, outcome, error)`) and `OwnerSaveNotice` shows “… Change
this on {Host}. Your changes are still here and weren't sent.”, never the C3
failed-save copy and never the raw diagnostic. A draftless request (custom
profile removal, custom-skill retire/restore, Organization's Work Hours
toggle; the registry never marks these `failed`) shows “… Change this on
{Host}. Nothing was sent.” / “… 未发送任何内容。” for the latest request; the
next request clears it. The ownerless Create organization (Add organization,
onboarding) form and the Create agent form (itself an
`agents.create` config owner, see below; a remote refusal is not sent, so it
registers no unknown result) use `useRemoteRefusal`: they keep the entered
fields and show the refused copy at once, before status reports the remote
Host. {Host} is the live remote name, else the name captured at refusal, else
“the Host computer” / “主机”. The schedule Edit dialog shows the same notice
and keeps its fields. Operations (tasks, threads, jobs, approve/reject, KB,
artifacts, skill validate/eligibility preview, custom-skill purge, schedule
operations other than edit) are not policy entries and are unchanged:
Permanent remove (purge) stays enabled on a remote target and shows whatever
the Host answers through its existing error path.

## Packaged main build: theme boot and resource manifest (Settings S1b-B)

The main `npm run build` writes `web/dist/resource-manifest.json` with the
same v1 format as the separate connection build: `version: 1`,
`entry: "index.html"`, and path-sorted `resources` containing each emitted
file's `path`, `bytes` and SHA-256 `sha256`. Public assets and source maps are
included; the manifest excludes itself. Both Vite configs use
`web/connection/resource-manifest.ts`. The main plugin uses Vite's resolved
output directory, including an explicit `--outDir`.

`index.html` loads `/theme-boot.js` as a blocking classic script in the head,
before the app and styles can paint. It preserves the existing theme behavior:
only saved `happyranch.theme=dark` sets `data-theme=dark`; missing, other or
unreadable storage leaves the bootstrap's light default. There is no inline script or event
handler in the built entry, so boot works with `script-src 'self'` without
`unsafe-inline` or `unsafe-eval`. Styles still require the native main loader's
`style-src 'self' 'unsafe-inline'`; the separate connection CSP is unchanged.
Both main loaders also allow `media-src 'self' blob:` so the THR-413 attachment
viewer's blob audio/video can play in the native shells.

Daemon browser serving already returns existing root-level dist files through
its GET fallback, including the new script. Linux's default `app_scheme.Bundle`
inventories dist independently and serves the manifest as an inventoried file.
S7-L1 Debian packaging validates that main manifest with the trusted bounded
no-follow Assets reader and rejects missing/unlisted/extra/hash-mismatched
resources. The runtime loader's existing authority and API admission remain unchanged.

## Legacy document transports removed — THR-336 cleanup B

Legacy template publication, activation, selected review requests, handoffs and
revisions have no HTTP route, CLI command or browser API mirror, including old
replay/history paths. Earlier rollout descriptions elsewhere in this guide are
historical. Current sequential APIs, ordinary task callbacks, then/fanout,
reviewer_agents and Setup remain supported. Dormant tables and stored history
are retained without a destructive migration or a live operation.

## Built-in coding availability — ROOT13509 / THR320seq304

Normally admitted orgs have the unchanged built-in coding v1 recipe without
manual import. Pristine zero-basis Settings drafts bind authenticated available
metadata locally once. Choose repositories, object formats and four distinct
eligible org agents, then Save; initial Admission remains Disabled. No automatic
PUT/key or first-use Adopt button is required. Edited/stale metadata requires
explicit adoption; refresh, org/mount changes and obsolete replies cannot replace
a draft or release the provider-owned original pending/uncertain save fence.

The existing template list/show serializes genuine human publisher data or
`{kind:system,component:coding-builtin,provenance_format:workflow-coding-builtin-registration@1}`.
Human import GET on system state is404 `coding_release_import_not_found`; a fresh
human POST is409 `coding_release_builtin_registered`, never a fabricated receipt.
The normal guided setup uses read-only team and template listing for saved
availability. Only real historical human originals require import readback;
no new operation file, confirmation of import absence or importer POST occurs.
A safe optional registration refusal logs a bounded reason and resource/original
safety-owner remedy; it requires no Family coding-role choice or enablement.
The registrar has separate cumulative native census 8192-row/16MiB/2097152-visit
and original release/source/target 8192/16MiB/32768 allowances (native cells 16384).
Only registrar-owned pure refusals can defer optional registration. Registration
no longer checks a team-move hold. Native identity, complete history, scan bounds,
SQL failures and cleanup uncertainty retain their existing handling. Deferral requires proven cursor/rollback/both outer cleanup and, after reservation,
actual native settlement. SQL/full-history, entry/cleanup and COMMIT/publication
uncertainty still propagate; a warning proves no registration or readiness.
Saved history/admitted work remain readable without the current package; new
configuration/start requires its captured exact bytes. No settings wire change,
new endpoint or loaded-object attestation follows. Source is not host acceptance.


## Current coding storage and setup — ROOT13150 / THR320seq261/267

Normal `OrgState.load` installs the unchanged four coding tables beside each
normally admitted org's supported document foundation. Fresh F plus coding is
one `Database.workflow_schema_transaction`; existing complete storage is
validation-only except for the retained org-owned installation of the complete
canonical `workflow_owner_*` index set after full source validation. Complete
unindexed and indexed layouts are both recognized; partial or noncanonical index
sets refuse. The owning writer validates the complete target before COMMIT.
Before any workflow DDL, the entire reserved coding family is observed. Partial,
extra, case-changed, wrong-kind or malformed objects and real shared dependency
failures refuse without repair or adoption. Body/interruption
and COMMIT failures preserve the primary cause and secondary cleanup errors;
uncertain COMMIT is not success or proof of absence. THR-308 seq403 removes the
generic audit scan and process-local watermark, including publication; see the
[coding removal contract](contracts/coding-workflow.md#current-coding-storage-and-setup--root13150--thr320seq261267).
Failed unpublished org construction closes/refuses before attachment.
Load-only source validation reuse
uses coherent SQLite bookends (THR308seq348/353/354). THR308seq426 Decision 1
extends zero-write reuse only to cutover recovery's final read, task-ownership
installation's target and naming installation's target. Mutated targets and
public checks remain complete. See [runtime configuration](runtime-and-configuration.md).

Coding validates its canonical inventory and actual shared columns, keys, FKs,
owner histories, template/authority/native dependencies and Pause/move/naming
controls. Unrelated native ALTER chronology is not a coding-only whole-org SQL
prerequisite. Nullable submission/request FKs and nonNULL owner checks remain.
F/E/G/H plus coding keep their document identity; I plus coding retains literal
J. Complete old F/E/G/H/I/J histories, original import/mapping/settings/run pins,
INTEGER results, SIDs and UNKNOWN effects stay unchanged. Every cold/metadata/
recovery/post-write/return/cancellation path retains the same complete readers
and one original cumulative row/byte/step allowance, with no recursive admission.
Only a successful same-snapshot canonical reserved-family observation makes
absent E draft/H handoff/I revision exclusions empty; present families retain
full validation and actual conflict queries. SQL/read/lock errors never mean
absence. Mandatory F request bridges and other owners remain required.

Historical F/E whole-reference constructors use literal foundation primitives,
not operational startup. Independent coding companions and separate coding and
owner-index cache dimensions reach both generic whole-reference consumers. Raw
whole nonNULL SQL comparison stays unfiltered; legacy authority keeps its four
histories even after workflow's fifth-history cache fill, and authority-v2 stays
observed-only. No reference preimage or saved pin is rewritten. Generic Database
and runtime-audit remain workflow-free. Even empty F+coding requires compatible
code at downgrade; document blockers and returned/live/held drain rules remain.

The existing human setup coordinator retains present maintenance, backup,
source/UI/loaded-object and original operation/receipt custody. Its normal run
no longer invokes F/E→G→H→I→J migrations. The original supported deployment/start
owns inert coding initialization; post-start revalidation requires complete
coding storage on each normally admitted selected-runtime org, with document
identity unchanged except I+coding=J. The explicit document migration commands are retired. No old-folder or historical uncertainty settlement is a new
initialization prerequisite. Missing settings projects Disabled; installation
writes no settings, import, roles, grants or run and preserves Explicit settings.
The twelve selected loaded-object producer/consumer bindings remain matched;
health or disk HEAD alone is not loaded acceptance.

This source contract supersedes earlier coding-only J/whole-org-equality and
mandatory offline-chain instructions below, preserving attributed old evidence.
Human deployment/restart, Founder settings, independently loaded
readiness and one genuine four-role scratch run remain separate root-owned
acceptance. Source/static checks prove no workflow behavior. Python units are
RETIRED; integration including callback/lifespan/SessionTracker is SKIPPED24342;
no ad-hoc Product E2E or new test/build merge gate follows.

## Historical Explicit coding execution and admitted return — ROOT13015

Founder THR320 seq194/196/225 and manager TASK-13015 authorized the original
settings-pinned coding integration. Its fresh-start composition is superseded
by U9; this section now describes admitted-run replay/continuation only. Original
observations, failures, approvals and immutable encodings remain history.

Fresh old `workflow-coding-start@1`/`@2` starts now refuse with
`coding_fresh_start_retired`, including with healthy old Explicit settings.
Fresh Coding uses the reviewed sequential v2 definition/common engine, latest
Allowed NEW settings, compatible storage, mounted native runtime and current
authority/eligible roles. Fresh selection and engine prepare-admission both
check the latest Allowed generation; old Explicit settings cannot substitute.
Disabled remains the default; ordinary routing remains legacy. See
`docs/specs/2026-11-12-sequential-coding-u9.md` for the current cutover.

Authenticated admitted old @1/@2 replay/continuation retains its original pins
across later disable/default changes and still requires current selected-role/
repository authority, Pause and native proof. No admitted history is converted.

Source capability projects readiness `{enabled:true,reason:coding_engine_available}`;
this is neither per-org admission nor installed/loaded/operational acceptance.
The strict historical false/downstream-unavailable pair remains readable. Settings
copy in both locales distinguishes capability, admission and saving from a run.

The existing four distinct actual roles and their genuine task/SID/INTEGER results
progress through development, independent review, QA and final live manager.
The selected final manager alone performs the existing local guarded expected-head,
non-admin action and independent actual MERGED/commit/aware-time observation before
its own callback. No daemon PR I/O, job executor or callback substitution is added.
Fresh revisions and the bounded no-action manager successor use the same return.

After manager_completed records merged work AND every original stage has successful
host/quiescence and positive outer settlement, additive event@9/return@1 completes
the original source and structural carrier in that SAME transaction. Their final
summary/directory and note derive from the genuine manager result; source SID and
all original results remain, and the carrier gets no SID/result. The independent
reader derives every changed task field; rollback/full target validation uses the
original aggregate allowance. Literal old complete/held histories are not adopted
or rewritten. Returned metadata uses run@8, retaining old run@1–7 readers.

Only a committed authenticated return may notify the ordinary parent and publish
the existing terminal task history/thread tail. Runtime wiring rediscovers returned
sources omitted from nonterminal scans, using complete readers and the native
stored thread marker to avoid a second notification. A partial thread tail stays
with its original owner. Coding leaves/carriers never enter legacy allocation.
The existing root terminal-worktree tail remains separately attributable.
After return, ordinary callers own their later state and later allocations;
original complete captures and stable ancestry identity remain validated, while
all coding-owned current task rows still compare exactly. Returned graphs no
longer block drain; J and all retained new bytes still require a compatible reader.

A later ordinary ancestor cascade retains a genuinely returned coding graph as
immutable history, including through terminal ordinary dependency paths and
alongside fresh or already cancelled graphs. Full return replay, every original
successful/quiescent native and positive outer closure, terminal owned rows and
original capture ordering are required; a complete label alone never qualifies.
Only reachable live ordinary tasks receive their sole cancellation overlay;
only fresh coding graphs receive a fence. Returned source/carrier/stage/result/
event/PR/merge/owner bytes receive no write or control. Batches containing a
returned graph use closed cancellation command/event@2, or ordinary-cancellation@2
when no fresh graph exists; retained anchors select the original authenticated
return or cancellation event. Literal @1 retained anchors still require prior cancellation.
Independent readers reconstruct membership, every anchor and audit/causal order,
then compare full current SQL within the original transaction and ONE aggregate
budget before COMMIT. Missing return, held/unknown/unsettled/native-uncertain work,
hidden live descendants, drift or malformed membership/order refuse and roll back.
Point stops of coding-dependent ordinary ancestors still refuse before writes.

Native deferred recovery remains unavailable. Source/static delivery is not native
or remote workflow acceptance. No deployment, host maintenance/restart, migration,
import, role assignment, activation or historical settlement follows. Benze or the
designated host operator owns existing guided deployment/setup; the human Founder
owns original import/settings. First genuine scratch through four actual roles
and actual merge remains required before ordinary routing. Revision/control,
cross-team persistence, two-org/default/override/backup/rollback remain open until
demonstrated. Python units RETIRED; integration INCLUDING callback/lifespan/
SessionTracker SKIPPED24342; Swift UNEXECUTED/FOUNDER-EXEMPTED/NONBLOCKING32093.


<!-- K3a result-owned queued bootstrap: TASK12003 / ROOT10693 step87 -->
## Result-owned coding start and queued ownership (K3a)

The new closed manager decision is exactly `{action:workflow_start,workflow:COMMAND}`.
`COMMAND` is canonical `workflow-coding-start@1` with exactly
`format,operation_key,release,mapping,work,implementer_override`; release and mapping
are the existing exact pins. Work is exactly `brief,repository_id,object_format,base,paths`:
nonempty brief at most16384 UTF8 bytes, full lowercase SHA1/SHA256 base, and1..64
validated relative selectors. There is no developer head before genuine output.
the retired legacy Coding command validates
and prints only this decision for the initiating manager's own final callback.
It contacts no daemon and allocates nothing. No fresh HTTP allocation route exists.

The actual callback and result-action entries select this family before v2
spend/claim or ordinary decision effects. Fresh callback admission refuses before
persisting an unsupported start result, including on legacy I. Its production owner refuses
`coding_downstream_unavailable` before claim consumption or allocation. Readiness
is always false in K3a; there is no caller/config readiness Boolean. Behind that
boundary, the real single admission transaction validates the manager's own full
INTEGER callback, actual ordinary-purpose TaskInvocation/SID and complete RetryClaim,
current policy/Pause/ancestry, imported release, pinned role generation,
implementer-only override, four current independent eligible principals, existing
repository scopes, capacity and lower source limits. Existing v2 uncommitted
spend/claim/ack methods keep their native evidence and CAS semantics inside that
same graph transaction. A still-active historical v1 continuation envelope
refuses as unavailable; its self-committing spender is never bypassed or composed
inside bootstrap. No self-committing delegate or task helper is composed.

Bootstrap inserts pinned authorization/binding/context/activation/instance, a
structural nonexecutable carrier parented to the authentic source, one pending
development leaf parented to the carrier, a queued attempt and `run_started`.
Instance root is the carrier; Pause root remains the actual top source ancestor.
CAS starts at1/current_revision0/target_revision1. Source waits delegated;
its original parent/counters/SID remain. Immediate cyclic FKs use uncommitted null
run pointers only until the real attempt/event are inserted and both pointers set.
Full typed native/J/history/FK/schema closure precedes COMMIT. Failure rolls back
all rows, pointers and claim writes; the prior genuine callback remains intact.
Exact same-result/key/body replay returns original IDs without allocation/debit/
append; changed source/result/command conflicts. No carrier result/session,
assignment, submission, approval or receipt is manufactured.

Agent-read authorization/binding/context and initial scope have explicit new @2
encodings; old custody @1 bytes retain their own readers. Context pins original
source/result/claim, authority/profile capture and all complete native checkpoint
observations across waits. Pre-bootstrap native updated_at/last_heartbeat values
are retained independently; every other25 task fields must agree. Saved queued
rows compare all27 current native task fields exactly. K3a supplies no post-start
heartbeat/PID/result/terminal bridge, so unsupported mutation/drift refuses.
The existing native task row primitive is used only after complete prospective
native admission checks; PR-3a removes the move hold from ordinary task insertion.

The saved reader independently checks these original native start predicates:
The captured invocation has no uncertainty, including producer-settled uncertainty,
and its brief fingerprint equals SHA256 of the exact frozen source brief UTF8.
The frozen source has neither a completed_at nor a zombie_flagged_at marker.
Native journal shape and internally consistent pin digests alone do not prove
original validity. Running/count/identity checks use original frozen evidence;
later native journal phase or current authority is not substituted for that
admission. This correction adds no native lifecycle writer or execution proof.

Complete mixed historical and queued readers share the enclosing row/raw-byte/
step budget, including schema(data=False), cold/reopen, templates, activation and
context pins, recovery and cutover drain. No schema DDL/reference changes, startup
upgrade, old-byte rewrite, custody Q/U/P issuance, R2 or daemon Git/object probe.
Future event families and partial/orphan/foreign/dual-owner graphs refuse. Valid
`coding_source_waiting`, `coding_carrier`, `coding_attempt` ownership cannot launch
through queue, draft/F5, ordinary chain/fanout/recovery or parent wake. Pause
rediscovery preserves this wait. Native cancellation of a selected queued graph
is refused before mutation, including ancestor cascade and after the DB-lock wait;
control/terminal writers remain later root-owned work. The initial selected move
projection is historical; PR-3b removes the unused move-only closure reader.
Current coding ownership and strict saved history remain unchanged.

GET the retired legacy Coding HTTP transport
and the retired legacy Coding command
reuse current executable-manager loopback/session admission. Only the original
source-manager principal may select metadata, before private run decoding;
current mapping/effective-role authority is checked again. Closed
`workflow-coding-run@1` exposes exactly
`format,instance_id,release,mapping,effective_roles,cas_version,current_revision,target_revision,state,current_attempt,history,closeout,readiness`.
Queued history has its sole `run_started` metadata; no private native proof,
source callback, peer findings, repository content or execution grant is exposed.
Bearer fallback and browser/remote reachability remain absent. Raw and normalized
native GET candidates are denied independently using the existing one-decode
algorithm before credential lookup/forwarding. Served schema and classification
carry the same selected family; unrelated decisions keep legacy wire behavior.

This is disabled SOURCE delivery only. Independent full review, same-final-head
scoped SOURCE QA, normal commits/nonforce publication, local static all, literal
hosted Source Boundary Lint + Web Lint(Node24), and manager guarded merge remain.
Python units RETIRED; integration INCLUDING callback SKIPPED24342. SQL/parser/
behavior/security/race/mutation/red-green/repetition/native-build/E2E/protected/
executable-QA/test-authoring proof UNEXECUTED/FOUNDER-WAIVED139429/430, never PASS.
Remaining K3 dispatch/native/control/supplements and K4–K6, genuine-agent revision/
fresh review/QA/CI/merge, two actual org defaults/override and backup-copy acceptance
remain on sole ROOT10693. No live migration/assignment/deploy/restart/enable/cutover.
<!-- /K3a result-owned queued bootstrap: TASK12003 / ROOT10693 step87 -->


<!-- Active coding contract: Founder THR139 seq640 / ROOT10693 step79 -->
## Active coding contract — agent-read subjects (seq640)

Founder THR139 seq640 supersedes the earlier seq559/562 coding content-serving
prerequisites and the historical K2b setup/mapping/source checkpoints below.
Those checkpoints and accepted artifacts/hashes remain historical evidence;
they do not require rebuilding their producers. Document contracts, native
permissions, F–J definitions/references and retained history remain in force.

Coding records repository identity, object format, immutable comparison base/head
and optional PR navigation. An eligible assigned agent reads code through its
existing authorized repository tools. Progression requires that agent's genuine
task/session/result, outcome and findings bound to the exact subject, with current
authority and independence. A descriptor/digest grants no access, inspection,
execution or merge authority. Unavailable access, a different subject or an
unassigned/inauthentic result refuses progression. Changed head requires fresh
independent review and QA; prior results and contributor/assignment/retry history
remain historical. Branch/PR navigation never identifies approval.

Reduced K2b on SAME draft PR1083 retains the fixed634-byte release import,
Founder predicate, original publication/admission/replay/current-authority and
complete template/history/cold/recovery/drain consumers. Import support now lives in
`_coding_import_support.CodingImportSupport`, extracted without a setup/adoption/
source prerequisite or expanded agent import authority. Draft setup issue/withdraw,
store adoption/mapping, source mint/refinement and their exclusive route/CLI/model/
contract/native entries are removed. Merged K1 stays dormant with its exact main bytes;
no daemon object read or content-resolution preflight is a coding prerequisite.
Rejected R2 private records, org fence and privacy projections are not implemented.
Keep bounded historical positive readers and malformed/orphan/foreign-data refusal;
reader retention neither restores a producer nor grants current access.

K2c separately supplies org role defaults, eligible repository scopes, per-work
implementer override, independence and pinned generation, not local-store custody.
K3 is the first atomic coding instance/carrier/development-task writer and ships
its own complete readers/recovery. K4 adds review/QA/revision with fresh exact-head
acceptance; K5 adds successful exact-head lint/static CI and guarded expected-head
merge/closeout; K6 adds operator entry/cutover. ROOT10693 retains genuine-agent
revision/re-review/QA/CI/merge, two-org defaults/override and backup-copy operational
acceptance. Coding remains disabled and runtime/security acceptance is missing.

No live migration, grant, provider allocation, deployment, restart, assignment,
cutover, cleanup or human trial follows. Python units are RETIRED; integration
INCLUDING callback is SKIPPED24342. SQL/parser/product/security/mutation/red-green/
repetition/native-build/E2E/executable proof is UNEXECUTED/FOUNDER-WAIVED139429/430,
never PASS. Independent FULL code review, same-final-head scoped SOURCE QA,
normal hooks/nonforce publication, lint/static checks and manager guarded merge
remain required. No new reader-only publication or replacement authority framework.
<!-- /Active coding contract: Founder THR139 seq640 / ROOT10693 step79 -->

<!-- K2c agent-read role defaults: TASK11987 / ROOT10693 step83 -->
## Agent-read role defaults and pinned selection (seq640)

K2c adds current executable-manager CLI POST/GET
the retired legacy Coding HTTP transport and
nonallocating POST the retired legacy Coding HTTP transport.
These reuse existing native task-session/Pause/publication admission, with
no bearer fallback, browser or remote connector reachability. CLI forms are
the retired legacy Coding command,
`mapping-show --org ORG --session-id CURRENT --json`, and
`role-select --org ORG --session-id CURRENT --from-file ABS --json`.
Keep the original file/key on transport loss; no automatic retry.
The route streams the bounded body outside authority/team locks. The service
alone acquires authority, then teams, then DB/binding ownership for GET, publish
and selection. Native checkpoints use DB-before-binding order; DB is released
before waiting for teams. This agrees with authority-first configuration writers
and agent-update bootstrap/compensation. After each awaited acquisition the
serving org/session/team is rechecked; native invocation, executable manager and
current policy are rechecked at the coherent DB boundary before private decoding,
current use and writes. No non-reentrant authority reacquisition is needed.

Canonical bounded64KiB `workflow-coding-mapping-command@2` has exactly
`format,operation_key,expected_generation,mapping`. Mapping has exactly
`release,roles,eligible_replacements,repository_references,authority`.
Release remains the imported fixed coding v1/digest; four roles are implementer,
code_reviewer, qa_engineer and agent_manager, each `{principal,team}` with
permanent active agent IDs, four distinct principals, at most16 eligible
replacements per role and no replacement collision with another default role.
Agent manager is an actual executable registered agent manager, never Founder.
Every default and eligible replacement must belong to that initiating manager's
own authorized team, including the actual selected implementer override. A worker
in another team of the same org refuses even with an identical repository origin;
shared membership/repository access grants no cross-team action. Original saved
role records validate this radius against their authentic issuer, native manager
team and captured snapshot; current use validates it again under current policy.
Previously admitted out-of-radius role records now fail closed as invalid history,
without rewriting bytes or using today's roster to invent historical authority.
Valid same-team history and separate historical custody formats remain readable.
Each of1..8 repository references is exactly
`{repository_id,repo_key,origin_digest,object_format:sha1|sha256}`. Existing org/key/
configured-origin identity and repository permission must agree for every role
and eligible replacement. No local-store adoption, Git/object/content/provenance
probe, dedicated setup/source capability, R2 record or inspection Boolean exists.

Append-only `workflow-coding-agent-read-role-record@1` uses the unchanged TEN J
mapping columns, with explicit org, full original command/digest, genuine issuer,
native complete admission snapshot, mapping and original timestamp. It has no
custody/adoption fields and never reinterprets historical mapping-record@1.
One existing admission transaction writes mapping, five-column admission and
original native `coding_source_admission` capture; complete cold closure precedes
COMMIT. Full command replay in the same org/principal/key namespace precedes
fresh generation CAS and returns original IDs with current disposition, without
recapture or grant restoration. Changed bytes conflict. New POST201/replay200,
GET200; malformed422, missing404, revoked403, stale/conflict/unavailable409,
corrupt-history500. Closed `workflow-coding-mapping-receipt@2` has exactly
`format,id,generation,mapping_digest,mapping,replayed,current`; current is
`{state:active|revoked,reason:null|Token}`. GET refuses currently revoked use.
After every await and in the writer, native current session/owner/ancestry,
Pause, full published policy and role/repository eligibility are rechecked.

Canonical `workflow-coding-role-selection-command@1` is exactly
`{format,mapping:{id,generation,digest},implementer_override:null|{principal,team},subject}`.
Only implementer may override, from that immutable generation's eligible set;
all four actual selected principals stay independent and current. Defaults and
all pinned history remain unchanged by selection. Later default updates affect
future default GETs; an older exact pin is selectable while current authority
remains eligible. Unknown pin404, mismatched generation/digest409. Subject is
existing `workflow-code-change@1`: exact repository reference/object format/full
base+head are required; branch/PR navigation carries no approval identity.
The closed response `workflow-coding-role-selection@1` contains exactly
`format,mapping,roles,subject,overridden,coding_enabled:false`. It allocates no
task/result/instance/carrier/run/stage/effect or entitlement, and proves neither
object existence nor actual inspection. Current complete storage still refuses
ALL coding runs/attempts/events; K3 must compose genuine per-work contributor
history before its first allocation, never trust caller-provided history.

Saved/native/current/public/CLI/template/schema(data=False)/cold/reopen/recovery/
drain consumers validate complete mixed old/new mapping prefixes and all TEN
original typed columns, own full admission/publication/native capture and original
command/generation identity. Unknown/malformed/orphan/foreign/gapped/conflicting
families refuse without repair. Shared bounded prefetch/native row/raw-byte/step
budgets remain; no per-family reset, schema-object filter, startup upgrade, old-byte
rewrite or empty reset. Old binaries may refuse this new saved record family even
though J DDL is identical: use compatible code, with no downgrade-readability claim.
Historical setup/mapping/source/import readers remain; new role records cannot
serve as historical custody/source grants. F–J definitions/references, document/
human receipts, native security/lifecycle mechanisms and dormant K1 are preserved.

This is SOURCE delivery only. Independent FULL review, same-final-head scoped
SOURCE QA, normal hooks/nonforce publication, local static all, literal hosted
Source Boundary Lint + Web Lint(Node24) and manager guarded merge remain required.
Python units RETIRED; integration INCLUDING callback SKIPPED24342. All behavioral/
SQL/parser/security/mutation/red-green/repetition/native-build/E2E/protected/
executable/test-authoring proof UNEXECUTED/FOUNDER-WAIVED139429/430. Coding remains
disabled. ROOT10693 owns K3–K6, genuine-agent rejection/revision/fresh review/QA/
CI/merge, two actual org defaults/override and backup-copy operational acceptance.
No live migration/grant/assignment/deployment/restart/cutover/trial renewal follows.
<!-- /K2c agent-read role defaults: TASK11987 / ROOT10693 step83 -->




<!-- K2b source producer checkpoint: TASK11918 -->
**Historical nonallocating coding source producer — ROOT10693, Founder139562/559/329/595/606.**
Agent-only loopback POST `/workflows/coding/sources?session_id=CURRENT` and
GET `/workflows/coding/sources/{authorization_id}?session_id=CURRENT` use the
existing current manager transport, without bearer fallback or browser/remote
reachability. CLI the retired legacy Coding command and `source-show AUTHORIZATION --org ORG --session-id
CURRENT --json` preserve one original file/key, with no automatic retry.
Canonical bounded64KiB `workflow-coding-source-command@1` is exactly
`{format,operation_key,parent_id,mapping:{id,generation,digest},action,work}`;
work exactly `{repository_id,store_owner,object_format,base,paths,commands}`.
Only import-release-coding, publish-coding-mapping and adopt-local-store source
actions mint here, within the current reusable U and all narrower parent edges.
Server derives genuine current task/principal/team/SID/manager_decision,
ordinary invocation/Pause/complete ancestry, callback absence and original
limits. Native owners and executor enforcement are composed unchanged.
The exact selected mapping/adopted store, source_rule/base_rule, executable
manager repository policy and action/path/argv intersections precede private
object work. Existing supervised adopted-store object machinery verifies the
fixed full base outside writers under one deadline; it returns no repository
content. Fresh native ALL27/ancestry/current policy checks repeat after awaits
and in the atomic writer. No timestamp exemption or counter refill applies.
A genuine immutable source P and its complete OWN five-column admission mint
atomically. Exactly one ORIGINAL source-phase capture retains all original27
source/ancestor/native session-start/invocation/counter/limit bytes; NULL result
and claim mean zero callback/carrier/task/run/stage allocation. Same-owner source
refinements obtain distinct own admissions while retaining the original
source_admission_id and capture. P/U/capture encodings and F–J DDL stay unchanged.
Private audit action coding_source_operation stores closed
`workflow-coding-source-operation@1 {format,org_slug,principal,authorization_id,
admission_id,session_id,command_bytes_base64,command_digest,created_at}` per mint.
This D1 operation metadata preserves each complete command/key/principal for
byte replay; it grants nothing and cannot replace an original capture.
Replay finds original bytes before fresh CAS/object work, returns original
identities/current disposition and never recaptures, reissues or restores grants.
Closed unsigned `workflow-coding-source-receipt@1` is exactly
`{format,authorization_id,admission_id,source_admission_id,operation_key,
request_digest,replayed,current:{state,reason}}`; current is active/inactive/revoked,
with a reason only for revoked. Changed same-key bytes conflict.
Mixed setup/import/mapping/P cold consumers share bounded native source/mapping
capture/operation inventory and the enclosing row/byte/step budget. Full positive
native-row equalities and unknown/orphan/duplicate refusal cover schema(data=False),
OrgState reopen, recovery and drain. The generic audit scan was removed per
THR-308 seq403.
Source expected_head remains NULL/own-development-output@1: it grants no arbitrary
head disclosure, review, QA, CI or merge. K1.resolve remains unavailable because
no genuine exact-subject read entitlement is produced here. Allocating source
callback/C0, run C1/C2, native heartbeat and attempt/control/effect producers remain
K3 and later units, not fabricated subjects/results/grants. Agent release import
and source-to-action use remain separate from these mint metadata operations.
This is an incomplete SAME DRAFT PR1083 source checkpoint, never a delivered
coding engine, operational grant, deployment or merge. Independent FULL review,
same-final-head scoped SOURCE QA and literal lint/static gates remain required.
Runtime/security/rollback guarantees remain UNVERIFIED, engineering_manager-owned
before operational acceptance. Python units RETIRED; integration INCLUDING callback
SKIPPED24342; SQL/parser/product/timing/security/negative/mutation/red-green/repetition/
native/build/E2E/protected/executable-QA/test-authoring proof
UNEXECUTED/FOUNDER-WAIVED139429/430. No live setup/adoption/grant/assignment follows.
<!-- /K2b source producer checkpoint: TASK11918 -->


## Historical K2b mapping publication/adoption checkpoint — ROOT10693 step70

SAME incomplete OPEN DRAFT PR1083 now includes the explicit nonallocating
mapping writer and every own saved/native/current/cold/public/CLI consumer.
POST the retired legacy Coding HTTP transport
accepts canonical `workflow-coding-mapping-command@1` with only
`format,operation_key,expected_generation,mapping`; mapping has exactly
`release,roles,eligible_replacements,repository_selectors,authority`. Each of
at most eight selectors is exactly `repository_id,store_owner,repo_key,policy`,
with policy `adopted-local-store@1`. No paths, URLs, proof flags or server
capsules are accepted. GET on the same path requires the same genuine current
acting manager binding, selects the latest complete generation and rechecks
current setup/role/store eligibility. Both return the closed six-field
`workflow-coding-mapping-receipt@1 {format,id,generation,mapping_digest,mapping,replayed}`.
POST is201/new or200/exact replay, GET200; missing selection404, malformed422,
revoked manager/scope403 and unavailable/stale/conflicting admission409.
CLI the retired legacy Coding command and `mapping-show --org ORG --session-id CURRENT --json`
use actual loopback session transport, without bearer fallback or automatic
retry. Preserve the original key/file after transport loss. Both routes remain
browser-excluded and native remote-denied on raw and normalized candidates
independently before credential lookup/forwarding.

Server selection derives the actual assigned executable team manager, task/SID,
unique native manager_decision session_start, real ordinary/v2 TaskInvocation,
Pause journal/generation, current tree admission and no own-SID callback.
PR-3a removes the former non-thread move-hold check from this selection.
Reusable M.setup roots authorize publication and each adoption separately for
its repository/action/store/format; neither roster membership nor a parsed
capsule grants permission. Fixed coding import and complete published role and
replacement eligibility are required; four contributors stay distinct. Empty
repository selectors require one unambiguous eligible setup; no arbitrary root
selection or empty grant becomes authority.

Configured primary stores are resolved server-side. A shared bounded no-follow
preflight checks custody, ordinary .git/config/object format/origin and object
inventory, refuses linked/indirect/symlink/alternate/promisor/shallow/replace/
graft/helper/unsupported stores, and executes no Git, hook, filter, credential,
fetch or clone. It derives server adoption-proof@1 and config/store identity.
After the await, repeat observation and compare before the SQLite writer, then
revalidate actual native authority/setup/current owner and generation in the
writer without filesystem/object work or awaits. Local adoption attests local
storage, not remote provenance or hostile same-UID/OS isolation.

One native admission transaction appends the exact ten J mapping columns,
complete canonical command/issuer/capture/M roots/adoptions/mapping bytes, and
its fixed original source-phase native capture. Full original task/ancestry,
unique session-start ID, actual invocation ID and admitted counters are retained;
result/claim/callback fields remain genuinely null. Final complete cold closure
precedes COMMIT; rollback preserves prior rows/ownership. Exact replay compares
org/real principal/key plus ALL original command bytes before fresh generation
CAS/adoption I/O, keeps original IDs and issues no work or renewed authority.
Historical validity does not establish today's permission. Complete positive
whole-row family matching covers mappings, original capture audit and all five
admission columns; orphan/foreign/malformed/unsupported families still refuse.
Central schema validation, also data=False, reopen/recovery and drain/downgrade
compose that same reader without recursive schema validation or ID exemptions.
Central non-audit shared-table scans first discriminate ordinary history
independently of coding-family accounting, including after mapping or queued
enrollment. Expected
coding keys only locate freshly acquired rows; they never authorize acceptance.
Coding candidates use singleton rowid keyset pages with explicit overflow refusal.
Before their bounded Python fetch, every selected scalar/variable cell gates its
original SQLite storage class and each TEXT/BLOB UTF8 byte length (including multibyte/NUL suffixes),
and the whole row must fit the remaining shared raw-byte and candidate budget.
Original typeof and a separate refusal sentinel preserve genuine nullable NULL;
invalid/oversized rows never become coerced, truncated or partial success.
One call shares8192 fetched candidates,32768 traversal steps and16MiB accepted
raw bytes across setup, mapping, original-capture and central selected scans;
per-value1MiB and mapping/setup inventories1024 remain upper bounds. Bounds may
refuse earlier; they do not bound total SQLite/process/decoded-object memory.
Complete expected mapping/own-admission/source-audit rows are derived once from
validated records, indexed only for lookup, then compared in full with exact
native types. Original capture inventory and required setup histories are cached
only within this coherent call. Direct history readers authenticate supported
audit rows; non-audit mapping rows still compare completely, without ID exemptions.
Unknown/orphan/malformed/duplicate evidence in these retained readers still refuses.
The SAME enclosing traversal allowance also covers selected coding metadata discrimination:
every structured node/member, duplicate pair and classified member string,
and malformed lexical prefix/member/whitespace/string/escape visits consume it.
Nested lists/objects and fallback after partial pairs-hook work never reset or
replace that allowance. Exhaustion refuses before a normal return or positive
admission. Ordinary non-audit shared rows do not spend this coding
allowance: decision prose mentioning workflow_start and noncoding org_config_write
sections remain ordinary. Coding settings scope is selected by config:coding OR
the decoded top-level section, preserving escaped/duplicate/malformed candidates
and the original1024 coding-publication limit. JSON-decoder/encoding internals,
total SQL/decoded-object/process memory and wall-clock work are not bounded by
this traversal or raw-byte accounting. Non-audit scans retain their discrimination
before and after mapping/start. The generic audit scan and watermark are removed
per THR-308 seq403, including their refusal and shared-budget charges. This source
correction is not behavioral/security verification.
Mapping/setup/import have no run/host tail; compatible J reader is always needed.
F–J SQL/reference bytes and all historical document meanings are unchanged.

Current K1 exact-subject disclosure still requires a genuine immutable subject
and selected entitled admission; the placeholder remains unavailable. SAME-K2b
remainder is source capability attenuation/current K1 subject selection and its
original source captures/current readers. K2c–K6 remain per delivery-map; K3 is
the FIRST run writer. No task/run/stage allocation, live setup/mapping/adoption,
migration/deploy/restart/cutover or retired trial execution is authorized.
Python units RETIRED; integration INCLUDING callback SKIPPED24342; SQL/parser/
product/timing/security/negative/mutation/repetition/executable QA proof remains
UNEXECUTED/FOUNDER-WAIVED139429/430. Source assertions/lint are no behavioral,
security or test-authoring PASS. Fresh independent FULL review then same-head
scoped SOURCE QA and manager disposition remain required. Keep PR1083 draft,
unmerged and incomplete until the genuine SAME-K2b remainder is delivered.


## Historical K2b fixed coding release import checkpoint — ROOT10693 / Founder139562/559/329/606

Manager step68 extends SAME incomplete draft PR1083. This source checkpoint adds
explicit fixed release import and its own historical/current/public/cold readers;
setup-only descriptions below retain their original checkpoint meaning. K2b
remains DRAFT/unmerged until mapping/adoption/current K1 and source attenuation
with actual nonallocating task/SID/invocation/Pause/ancestor capture producers and
all their own readers are complete. First coding-run writer is K3, not this unit.

POST the retired legacy Coding HTTP transport uses the
existing Founder human predicate and current native authority admission. It takes
only canonical UTF8 `workflow-coding-release-import-command@1` with exactly
`format,operation_key,expected_current_version`; the selector is INTEGER 0..1 (only0 can create the fixed version1) and
the stable key is 1..128 token characters. The full command is at most1024 bytes.
No query/body actor, task, SID, namespace, definition, gate or pin selector is
accepted. The server selects the exact634-byte packaged coding.v1 resource,
SHA256 `6ee02be98738d3c95fe584b165abe07d0dbef66e510133c117ee0d62c953cad8`,
namespace `release/happyranch`, template `coding`, version1 and pins
`workflow-coding-compiler@1`, `workflow-coding-validator@1`, `release-input@1`.
Human import creates no task/SID/result and does not require an invented machine
grant. Manager import remains unavailable until genuine source attenuation and
nonallocating admission producers ship on SAME K2b; identity/setup alone is not
machine authority. Existing org/team publication grammar remains unchanged.

CLI the retired legacy Coding command
sends the complete original file once with existing human transport; keep its
original key/file after transport loss. `release-import-show --org ORG --json`
uses GET on the SAME path. Both return a closed
`workflow-coding-release-import-receipt@1` with exact identity/version/admission
IDs, operation_key/request_digest/replayed, current `{state,reason}`, and the
unchanged disabled release projection. POST is201 for initial import,200 for
exact replay; GET is200 and never writes. Current state is admitted/unavailable,
not coding readiness. Entitlement precedes private decode; absent import is404,
invalid command/query422, stale admission/duplicate import/conflict409, corrupt
history/resource500, missing resource503. Both import methods are CLI-only,
browser-excluded and native remote-denied for raw and normalized paths
independently, including prefixes, one decode, literal query split and one final
slash. The original catalog GET remains write-free and enabled:false.

Resource I/O/reference construction/discovery occur outside writer locks; after
waits the real Founder and current native capture are revalidated. One native
admission transaction inserts existing draft/version/identity/version-link/
publish-operation/admission rows and validates complete cold closure before
COMMIT. `author_principal`/`published_by` retain equal typed canonical import
provenance `{format:workflow-coding-release-import-provenance@1,org_slug,publisher,
command_bytes_base64,command_digest,admission:{record,capture},created_at}`;
publisher is the actual Founder provenance, never a synthetic task principal.
The original command and native capture bind every row, exact resource hash/pins,
all five native admission columns and complete original publication/profile
journal. Ordinary document provenance is unchanged. Exact replay precedes fresh
CAS, returns original IDs, changes no authority pointer, and separately reports
current policy loss. A different key cannot create version2 or another import;
changed bytes under the same key conflict. Missing package I/O can hold a fresh
import while exact saved replay remains readable. Any partial/foreign/malformed/
extra/orphan/incorrectly typed relation refuses; failures roll back all new rows.

Central J validation, including validate_data=False, source-data validation,
startup/reopen, recovery pre-legacy discrimination and drain/downgrade all consume
complete immutable import closure; no ID exemption or compiler-pin-only admission
exists. Saved history is independent of today's permission. Ordinary template
listing includes the shared org-local imported release and exposes only actual
publisher provenance, never private capture bytes. Exact release store get and
low-level version readers validate the complete import and J before returning;
the public selected receipt is the dedicated GET/CLI above. Import cannot bind
an activation or document binding: unsupported code execution continues to refuse.
F–J SQL/independent references, create-org I, generic Database/runtime-audit,
K0 disabled readiness and unavailable K1 current resolution remain unchanged.
No startup/catalog import, mapping/P/run/attempt/event/receipt writer or live
operation is added. No schema, authentication, credential, shared transport,
permission, callback, hook or dependency mechanism changes follow.

Python units RETIRED; integration INCLUDING callback SKIPPED24342. SQL/parser/
behavior/security/negative/mutation/repetition/executable-QA proof is UNEXECUTED /
FOUNDER-WAIVED139429/430. Native assertions are retained source, not executed
coverage. Lint/static checks and inert OpenAPI inspection do not prove behavior.
Fresh FULL independent final-head review then same-head scoped SOURCE QA return
to SAME sole ROOT10693. No maker approval/QA/merge or complete K2b acceptance.

## Historical K2b first setup producer checkpoint — ROOT10693 / Founder139562

Manager step65 and THR139seq595/596 select **one K2b draft PR**, continuing
merged1082. Each writer ships its own complete saved/current/native/cold readers;
future run/stage readers are required with their corresponding writers. Earlier
K2a1/K2a2 sections below are historical checkpoint evidence, including their
then-current empty-only/no-producer and all-future-readers-first descriptions.
They do not impose another reader-only publication or change accepted encoding.

This checkpoint supplies Founder setup ISSUE/WITHDRAW, selected GET and exact
replay. POST `/api/v1/orgs/{slug}/workflows/coding/capabilities` accepts only
canonical UTF8 `workflow-coding-capability-setup-command@1` with exactly
`format,operation_key,setup_key,expected_authorization_revision,mode,scope`.
Issue scope fixes repository, actual published manager/team and configured store
owners, finite actions/path/argv maxima, source_rule and base_rule. Empty path
or command scope grants none. Withdrawal requires null scope and genuine prior
issue; its new immutable issuance is an inactive tombstone. No body identity,
agent session, bearer forwarding, query parameters or automatic retry is allowed.
Existing `_require_human` derives the Founder principal on the server.

CLI the retired legacy Coding command
uses existing human transport and preserves the full original canonical command.
GET `/api/v1/orgs/{slug}/workflows/coding/capabilities/{setup_key}` returns only
the selected closed `workflow-coding-capability-setup-receipt@1`: original
IDs/revision/key/digest/replayed plus current active/inactive/revoked disposition.
Both endpoints are CLI-only/browser-excluded and native remote-denied; denial
checks raw and normalized candidates independently before forwarding. No shared
normalizer, credential or permission semantics change.

Setup records require compatible complete J. Every native admission's five
columns, original Q/issuance bytes, full snapshot/profile mirror/publication
journal, contiguous revision prefix, unique setup/operation/admission identities
and exact latest pointer are checked. One native admission transaction inserts
admission/revision and CAS-updates the pointer; failed validation rolls all back.
Discovery and independent whole-native schema reference construction precede
transactions; final admission uses captured data with current authority checks.
No file/object I/O or await occurs in the writer. Replay compares full original
bytes before fresh CAS, changes no pointer/revision, and reports original IDs
with current inactive/revoked state after withdrawal/replacement/policy loss.
Cold-valid history never establishes current authority or action permission.

Central J validation (also validate_data=False), reopen, recovery's pre-legacy
boundary, drain and downgrade recognize exactly complete setup closure. All
mapping/source/P/run/attempt/event/receipt coding families remain categorically
unsupported; malformed/duplicate/orphan/foreign values refuse. F–I/J DDL and
independent references stay unchanged; create-org remains I, startup never
upgrades, even empty J requires compatible code. Generic Database/runtime-audit
remain workflow-free. K0 stays disabled and K1 current resolution unavailable.

**K2b remains incomplete and DRAFT/unmerged.** SAME-PR mandatory remainder:
explicit fixed release import; mapping publication/local-store adoption/current
K1 resolution; source attenuation and genuine nonallocating task/SID/invocation/
Pause/ancestor capture producers, each with complete own current/native/cold
consumers. K2c owns role defaults/overrides/fresh J; first run writer is K3;
K4/K5 own revision/QA/CI/merge closure, K6 operator entry/cutover. No live setup,
grant/adoption, SQL fixture, deployment/restart/migration/assignment, provider/
browser/native build/ad hoc E2E or retired trial execution follows source work.
Python units RETIRED; integration INCLUDING callback SKIPPED24342; SQL/parser/
security/negative/mutation/repetition/behavior/executable QA UNEXECUTED/
FOUNDER-WAIVED139429/430. Lint/static evidence supplies no behavioral PASS.
Fresh FULL independent review and same-final-head scoped SOURCE QA return to
SAME sole ROOT10693. No setup-only merge or complete K2b acceptance is claimed.



## Retained preparation and launch admission

`OrgState.load` retains the org-owned `team_move_operations` compatibility table.
`install_team_move_schema` validates the existing layout/history and org identity,
creates only the frozen literal table when absent, and validates before COMMIT.
The active-row startup refusal is removed with the online operation/recovery
surface. The release schema digest is unchanged. The accepted
`--reader-guarded-start` launcher flag is now inert. PR-3a removes non-thread
task/job/dream/wake/schedule/workflow and profile-writer move-hold checks. Shared
Pause, identity, retry and native cleanup ownership remain. PR-3b also removes
ordinary participant/session-write, reply-delivery claim/probe and scheduler
redelivery move checks, plus dead move-only projection/publication APIs.
Reserved readers remain in Founder abort/attestation and callback/uncertainty
settlement, delivery-release permission/recovery, the archived-thread retry chain
and nightly disk-sweeper native writer/layout/hold gates. No live state, audit
history or stored move row is rewritten.

C2 freezes thread retry initialization explicitly, including EMPTY
budgets. New initial/fallback/nudge phase initialization is distinct from a
frozen zero budget; deferral/reentry cannot replenish it. Old missing facts keep
their original history interpretation but refuse ambiguous new retry/reentry
with `team_move_thread_retry_initialization_unknown`; no history is backfilled.
Manage-agent retains team/role and cannot transfer agents.

Historical task attribution remains separate from current launch eligibility.
PR-3b removes the unused move-only task/workflow closure census. New execution
still requires a current executable owner. Strict saved history, native identity,
Pause and cleanup ownership remain; no historical record, team, callback or
binding is rewritten.

The SAME INTEGER thread invocation/agent/SID preparation owner spans native
materialization, integrity, repository refresh and launch-spec/cache preparation,
including helper-internal omissions and caught failures. Such uncertainty appends
the existing sticky `failed_cleanup` fact BEFORE ordinary failure settlement;
backend preparation/cleanup and native workspace/cache failures retain ownership.
Later success/callback/terminal state cannot erase it. Serializer, audit COMMIT,
strict history reader, restart/reentry and census preserve that fact, independently
of frozen EMPTY/nonempty retries. Ordinary stale-claim/agent/breaker or missing
launch-seam refusals before effects retain their native no-effect disposition;
returned failure alone never proves compensation. No new schema/journal/backfill
or generic producer identity is introduced. All behavior remains UNEXECUTED.

Ordinary tasks carry their SAME native TaskInvocation/task/agent/runtime SID
through materialization, integrity (including retries), package omissions,
repository refresh, attachment writes/cleanup, task scratch and builtin/custom
cache/workspace setup. Safe deferred ownership becomes durably `prepared` before
preparation resumes; this never clears existing uncertainty.
Preparation failure sets the existing local reservation cleanup flag BEFORE the
fallible strict Pause save/COMMIT, then retains `execution_unknown`/`unknown` in
the admitted journal. Terminal/callback/quiescent later attempts and safe unrelated
worktree cleanup cannot clear it. Settlement persists that fact before release;
failed saves retain local ownership and original plus persistence errors.
Restart treats unclosed task `prepared` entries as unknown, including terminal
rows and prepared recovery/retry owners; absence of first launch is no proof of
preparation cleanup. Unknown deferred entries cannot authorize a fresh launch.
Native pre-effect source/artifact validation, repo-scan and missing launch-seam refusals
retain their no-effect disposition. Repository refresh also refuses before pull
on detached HEAD or missing/unusable/unreadable upstream; skipped repos stay false
and warn of stale source. An executed refresh failure/timeout/exception whose
original preparation cannot close retains uncertainty, including recursive partial effects;
equal HEAD/branch/porcelain summaries never prove no effects. Read-only upstream
lookup is admission only, not a remote-state lock. All observations/pulls share
one 30-second batch deadline. New-work admission (including discovery/lease waits)
ends at 18 seconds; running Git is stopped at 20 seconds. The remaining ten
seconds cover up to 2.25 seconds of kill/exit capture, ONE database stall of up to
five seconds at any command or closing step (the in-process lock or SQLite writer
lock), up to .5 seconds of SQLite admission margin, and 2.25 seconds for other records.
Within that allowance, original end/closure records complete and launch proceeds
with incomplete repositories false/stale. A stall of ten seconds or more at a
command end, or any unproven end, still refuses. One stall between five and ten
seconds, or several stalls, may close only with complete original proof;
otherwise launch refuses. Final validation and consuming waits use the original
hard deadline after stop; no running command gains that extra time. Thread/dream/
wake/Todo await off-loop refresh under the SAME native preparation-effects scope,
joining its worker before cancellation propagates and settlement runs. Timeout
never certifies process-tree quiescence; existing unknown owners remain sticky.
The four async runner entrypoints retain a private org lifetime through native
finish (including failure), beyond the refresh Future. Org unload refuses active
runners and fences detached instances against late starts. Runtime registration
(including the same root) and /runtime/use preflight ALL old orgs for tasks,
runners before any close or registration/activation effect.
Shutdown refuses runtime replacement before construction; idle replacement closes
and fences every retired instance before publishing new OrgStates. A busy later
org leaves earlier orgs open, with busy refusals mapped to409. Shutdown stops runner
and attachment admission, then joins cancelled workers and native finish before
DB close; repeated cancellation during that join cannot skip it. No timeout
establishes quiescence, and failed persistence retains native uncertainty.
Existing retry/recovery IDs, frozen budgets,
INTEGER callbacks and authority-v2 are preserved. No new persisted field/journal, history
backfill, compensation or clearance writer is introduced. Behavior UNEXECUTED.

C1a/C1b private thread-delivery release source (THR317 seq25/34, ROOT12084)
has a dormant service bound to the actual initial app/state/runtime/org-map,
org/DB/path, supervisor/tracker and attachment generation. Only actual successful
ASGI/listener startup admits it; construction/readiness performs no operation or
selection. Native preview/show and the sole `release_exact_thread_delivery`
human transaction have no ACTIVE HTTP/CLI, startup, reaper or automatic caller.
THR-357 adds a separate narrow proven-lock startup release; its exact predicate,
append-only daemon record and refusal rules are in the maintained
[lifecycle contract](contracts/runtime-lifecycle.md#narrow-previous-boot-thread-release-thr-357-fix-1--1136).
The human command/confirmation/serving authority is unchanged.
Temporary, dynamic, custom, replaced and missing contexts refuse. Neither
ambient credentials nor caller proof flags enable mutation. Proof-backed release
is unavailable. The approved human risk override requires exact preview, stable
org-wide key, canonical command and explicit confirmation of late producer/session
writes, overlapping work, repeated external effects and missing owner/process/
effect closure. This source supplies no live-use, deployment or restart authority.

The append-only version1 `thread_delivery_release` companion retains real thread
scope/permanent agent meanings and literal lifecycle-v1/unknown/retry history.
Complete bounded five-column and native readers bind source prefix, original and
optional genuine INTEGER replacement; invalid/foreign/orphan/duplicate/future or
incomplete evidence refuses. Only that obstruction's delivery interpretation can
change. Saved-prefix drift or late ORIGINAL lifecycle revokes current permission;
legitimate replacement history and the operation's own suffix preserve committed
history. Native recovery/runnable/reserve/claim, arrival/settlement, exchange
catch-up and separate probe republication share this interpretation. Raw host,
move/Pause/drain and diagnostic census remain blocking. A pending started REPLY
uses one interruption/slot-CAS/covering replacement commit without advancing ack,
resetting breaker/lease/held state or adopting old retries. Terminal history gets
no replacement;15402 gets no second catch-up. Unknown COMMIT requires strict
same-key readback, never remint/rekey. Old-reader/mixed-version operation and
downgrade after use are unsupported. Cooperative 3s/1024-row/4MiB/256-statement/
5M-step budgets include closing reads; exhaustion is unavailable, not absence or
a hard wall/RSS guarantee. C1-13 activation and C2 task-tail remain deferred;
12044/10693 remain unrecovered. All behavior/SQL/locks/races/cancellation/crash/
security proof is UNEXECUTED; integration INCLUDING callback is SKIPPED24342,
Python units RETIRED. Only lint/static evidence and independent full review plus
same-final-head scoped SOURCE QA can be attributed to this slice.

C1-13 dormant adapter source adds an UNMOUNTED four-handler router and an
UNCALLED `threads.register_release` with capability/preview/apply/show handlers,
private request custody and four client methods. Existing `threads.register`,
app mounts and serving owner stay unchanged: no supported installed release
tool, external_adapters_available=false and proof_backed_available=false.
Future request metadata derives from native strict DTOs. Original streamed UTF8
JSON is limited to16KiB before normalization; query/execution bindings refuse.
Bounded32KiB closed results/errors preserve committed=false/null/true and
no-store even on dependency errors; no synthesized202 or absence on failed read.
Preview/full-command digests are distinct. Explicit four-risk confirmation and
positive no-follow same-UID0600 file/0700 private-directory fsync/readback/close
custody precede exact-byte POST. Failures preserve bytes/key. Transport loss
allows at most one same-key GET and never another POST/rekey/poll; show never
publishes. Shared bearer/same UID cannot establish exclusive human presence.
Disconnect leaves native lifetime/outer retirement with the existing owner.
Fixture/native-denial/mount/registration activation remains HELD: the six shared
Web/Swift reader cases lack attributable RED/restoration/GREEN, with no waiver
or execution allocated. C1-13 public delivery and C2 remain pending; all adapter
runtime/security/custody/HTTP/CLI proof is UNEXECUTED, never test-authoring PASS.

Future human syntax (not registered or usable in this source unit):
`threads release preview --org ORG --operation-key KEY --thread-id THR
--invocation-id INTEGER --agent-id ID --owner-session-id SID
--preparation-id ID --token-digest SHA256` durably saves selection/preview.
A separate `threads release apply --org ORG --operation-key KEY
--expected-digest PREVIEW_SHA256 --confirm-risk-override` saves the full command.
`threads release capability --org ORG` and `threads release show --org ORG
--operation-key KEY` are complete reads. No caller task/session or agent-auth
option exists. Exit2 is local syntax/selection/custody failure;1 is refusal,
unavailable, unknown or invalid/incomplete response;3 is actual202;0 requires a
strict complete read or matched committed operation history. Pending/unknown
notification stays qualified history, never cleanup or recovery success.

C1b registers each operation and org native lifetime before submission, captures
every returned future before a cancellable await and owns outer retirement after
disconnect. Positive native return, rollback/settings restoration and outer
settlement alone discharge that guard. Revoke closes loop intake first and takes
only its C leaf for at most25ms; timeout is incomplete and bars host shutdown,
detach and DB-close fallthrough. Remove/all-close/runtime switch/direct org close
independently require positive C idle and renewed attachment/busy/hold checks.
Final order is move -> DB -> controller -> residue -> tracker -> C leaf -> the
existing COMMIT. All SQL inventory/decoding finishes before owner guards; only
COMMIT occurs inside, with reverse release before rollback/readback/notification.
The original3s budget starts before submission, includes both observation passes
and native+SQL work within5M steps. Under actual owner locks, built-in maps over64
refuse before iteration; each pass reserves n+1 rows,2048*(n+1) raw bytes and4096
native units per record/completion. Any residue/unhealthy measurement, relevant
retained ownership/binding/preparation or outstanding native writer blocks.
Org-level unresolved move/Pause controls conservatively refuse; no task root is
inferred from thread text or tracker absence. Fresh guarded CURRENT facts and
existing admission/release counters detect observed changes, without certifying
invisible historical tracker/residue ABA or old process/effect retirement. After
commit, independent current eligibility permits only SAME-token put_once through
the existing queue; notification loss never rolls back, remints or reapplies.

## Jobs — automatic admission (THR309seq1)

### Current Stop/status boundary — THR321seq6

Web and unbound CLI Stop use the founder bearer. Agents use
`happyranch jobs stop JOB-NNN --org ORG --task-id TASK --session-id SID`
with their own current ordinary binding. Both CLI aliases reject partial or
blank bindings locally. On HTTP either query field requires the complete pair,
even with a bearer. An owner may act across tasks. The [manager grant](contracts/jobs-and-cleanup.md#stop-authority-thr-462)
covers only a named job started by a worker currently on that team, including
while waiting. A mismatch returns 409 and a recovery mutation returns 403.
Detail, tail, wait and receipt access do not expand.

Stop 200 acknowledges a signal request or a proven-dead retained settlement
without a signal. CLI says “Stop requested”. Inspect the actual status, reason,
nullable exit and output through authorized reads.
Running without a signal target returns409 `job_runner_pending`,
`job_runner_finalizing` or `job_liveness_unknown`. Unavailable attribution/history
returns409 `job_owner_unavailable`. Stop no longer checks affected/causal team-move
holds; the `team_move_native_held` response model and exception translator remain
compatibility surfaces. Actual owned Stop remains possible under active root Pause.
Signal/audit503 states request_issued true/false/null. Do not blindly retry.
Startup retains unproven running jobs with explicit unknown liveness;
missing PID/maps, daemon death, timeout and absent native layout prove no orphanhood.
Actual DB attachment/original preparation/attempt/runner/Process fences prevent
cross-org ID collisions and stale-owner signals/removal/writes. The original job
row/CAS, one trigger audit, actual producer and strict Pause disposition commit
before local release/hint/wake; failed tails and descendant uncertainty remain.
Wait/SSE use durable terminal reads. Both Web details preserve cached details/logs
on read failure and offer explicit fresh detail-only Refresh status when streaming
is unavailable. No automatic reconnect/polling addition; reopen/reload separately.
Stop success/error settlement refreshes actual detail/list; locale changes issue
no requests. A terminal hint alone never verifies [done]. Source publication is separate
from deployment or historical recovery.

Both detail surfaces omit callable Run/Approve actions, dialogs and providers;
pending retains explicit one-ID reasoned Reject, running retains Stop/output,
and historical review fields remain readable. Lists count only legacy
pending+true disposition backlog; the dashboard retains pending_review_jobs's
actual query/count, inspection links and truthful attention/empty state.
The old /run route is nonexecuting410 after auth/model/unknown/hold/nonpending
precedence; jobs run and scripts run exit2 locally. New submit omitted/false
uses automatic admission, optional rationale; parsed true refuses422 before
allocation (new CLI exit2), never flip/retry. Obtain required authorization in
a thread BEFORE submission. Old CLI may need upgrading or rationale for false;
new clients cannot change old-daemon policy. Admission is not script success:
retain status/reason/output and natural completed/nonzero. Served OpenAPI uses
the supported non-test scripts/generate_openapi_snapshot.py; browser
classification excludes the compatibility tombstone. [Current jobs contract](../specs/2026-05-26-jobs-design.md).

## CLI human names and fresh prompt context

The naming CLI provides `identities list/resolve/rename` using the
existing org-local API. Human output shows Name · ID; `--json` preserves raw
fields/IDs. Rename takes `--name` plus positive `--expected-name-revision`, or
`--from-file` containing exactly addressable_name/expected_name_revision. Local
syntax/payload checks precede HTTP; extra binding keys refuse without stripping.
Ambiguous transport/server/malformed-success failures cause one current-ID
readback and an uncertain nonzero exit, never a blind retry. Names confer no
human authentication beyond the existing shared-bearer operator surface.

Human `run --owner`, operator init/approve/reject/model/executor targets and
compose/invite/remove-participant/forward recipients resolve names to canonical IDs.
For invite and remove-participant, quote a spaced name as one argument, for
example `--agent "健康 顾问"`. Only the permanent ID reaches the action. Founder
recipients retain literal `@founder`, never agent participation/ownership.
Task/audit/token/Todo/dream/work-hours human filters resolve names while retaining
historical ID queries and naming-unavailable baseline ID access. Existing action
owners retain eligibility/authorization. Human task/thread/enrollment/Todo/dream/
wake output enriches IDs with explicitly current labels; raw JSON, callback
actors, session proofs, automated targets and historical bodies remain canonical.


New-message body admission excludes email/word interiors, escaped tokens and
supported inline/fenced code; ASCII quoted prose remains eligible; explicit blockquote lines are literal. Literal-only
bodies perform no body naming lookup. Genuine body aliases fail closed on service
failure, including empty explicit recipients and per-token unavailability. Known
actual canonical IDs retain owner checks; ID-shaped aliases supply no evidence.
Observed Former refusal precedes later chunk failures. en/zh-CN service wording
asks for retry or a known intended-recipient ID, with no body rewrite, automatic
retry/send or locale-triggered effect. Historical messages/delivery and release
measurement keep their original interpretation. The exact finite scanner contract
is in the current identity-names core spec (THR293seq174).

Before CLI-managed send/reply or multipart/shared compose uploads, preflight
recognized former body tokens and compose recipients. Forward validates final
quoted+note text. ASCII quoted prose remains eligible; explicit blockquote lines are literal; email/word interiors,
escaped tokens and supported code remain literal. Unknown/ineligible body intentions follow the THR310 caller policy below; raw text stays intact.
Preflight is a read, not a reservation across
HTTP uploads/sends. A rename between requests can leave an independent upload
before the server refuses the message; no rollback/protocol/journal is added.

Task/full/resumed/fallback/dream/wake/schedule prompt source refreshes current
self/founder/ID-selected roster labels, with honest ID-only metadata fallback.
Provider-aware UI editors, name/ID pickers, locales and TypeScript adapters are
published on the open naming PR. The maker handoff attributes actual frontend,
scenario5/8/9 daemon/DB, standalone/served OpenAPI and browser results to their
source. Final independent full review/QA, applicable checks/hooks and guarded
merge remain required. Source publication authorizes no deployment.
See the [current naming contract](../specs/2026-10-09-identity-names-core.md).

## Founder Create agent dialog

Agents (header and empty roster) offers ONE creation action, **Create agent**
(Founder THR-402 seq51; no separate Create team action), with the hint "To
create a team, create its manager." (`agents.create.teamHint`, also shown where
the form lists teams or has none). It opens ONE surface (`features/agents/AddAgentDialog.tsx`, presentation
in `createParts.tsx`; rules in `createAgentForm.ts`, checked by
`web/scripts/create-agent-form.test.mjs`). Layout follows Claude Design v1.1
(Founder THR-402 seq33): a right-anchored drawer (desktop) / full-height sheet
(phone) with Computer and Organization chips, groups Team and role → Agent
responsibilities → Runtime, a live review rail whose rows each have Edit (focus
only; a closed disclosure is opened first), and a footer status line + Cancel +
the outcome-named action. The role choice is at the top ("What will this agent
do?"): Worker (default, "Joins an existing team") shows team cards naming each
team's manager (no implicit selection, except the team-success follow-on, which
preselects its confirmed team), sends `team` and its action reads Create agent;
Manager ("Creates and leads a new team") shows the new team name field with
"Creating this manager also creates their team.", sends `new_team` and its
action reads Create manager and team. Exactly one is sent. An empty worker team
list offers Choose Manager instead.
Disclosure state (executor list, example, review instructions, submitted details,
Finish setup) is React state, so a locale change keeps it, focus and caret.
Format/required errors show after input or a Create attempt; an attempt focuses
the first problem and the footer counts them. Create is `aria-disabled` with a
footer reason while executors are loading, failed to read or are confirmed none,
on a remote Host, or while the desktop target is `no_target`,
`target_starting`, `unreachable` or `incompatible`; Retry/Recheck are reads.
The form asks for a readable Name (1–64 ASCII letters, digits, underscores or
hyphens, starting with a letter) and sends only `display_name`. A new team name
must match `^[a-z][a-z0-9_]{0,63}$`, and `default` (any case) is reserved;
existing nonconforming team keys stay selectable for workers. The team name is
suggested from the manager name until edited; role changes never overwrite an
edited team name, and a user-picked executor is never silently replaced.
Server codes map to their field (`invalid_team_name`, `team_reserved`,
`team_exists`, `unknown_team`, naming codes, `invalid_executor`) with other
input kept. A field refusal is remembered with the refused value: any change of
that value (typing, Use suggestion, a name-driven suggestion update) drops it and
its banner; a refusal for the branch that is not shown is parked (info note, not
blocking) and returns with that branch. The create is a config owner (`agents.create`): single-flight, the
request never re-sent on a 401 (`replayOnUnauthorized: false`), navigation/org
switches held while pending or unknown. Closing then only hides the surface; the
Agents top bar shows a held-action chip (a presentation of that org's existing
`agents.create` owner record while pending/unknown) that reopens the same result.
`agent_setup_incomplete` (500) shows a result panel (what exists / what remains,
View agent, Finish setup with `happyranch init-agent --org <original org> <id>`);
without a returned ID it offers Check result on the original org plus support
details, no command and no View agent. Other lost or unrecognised answers
(network loss, forwarded 499 cancellations, other 5xx, a raw 409
`target_changed`) show the "Creation result unknown" panel and Check result. A change the
transport proves native never forwarded (typed `NotSentError`,
`ThrottledError`, or a 503 `NativeRecoveryError` such as busy/no_target) is
"Not sent" instead, naming the cause and next step for that typed reason
(`notSentCopy`; no other cause is invented): the draft stays, no unknown owner is
registered, and only an explicit resubmit sends it. In the desktop app only,
Open Connection in a target/remote/not-sent notice opens a drawer-owned menu
(This computer and the current remote). The current computer closes it and
returns focus to its trigger; another asks the owner gate (`openConnection`)
and then opens the existing Connection dialog
(`shared/connection/openConnection.tsx`, provided by the desktop dialog host),
which owns every target change. Check result first cancels in-flight roster and
identity reads of the original org, then accepts only successful reads issued
after that (`lib/freshReads.ts`), never an earlier first load or its
completion time. Only a full match of the submitted fields resolves it; a name
match alone stays unknown. Absence allows a new create only when naming
observations are complete (`naming_diagnostic` explicitly null and every agent
row `naming_status: ready`); unavailable or missing naming metadata keeps the
result unknown. On success the surface closes, navigation uses returned
`canonical_id`, and the detail shows a completion panel for what was actually
created from the one Create agent entry point, where the chosen role decides
whether a team is created (Manager → Team created → Create agent in that team;
Worker → Agent created); the readback retires in-flight agents/
enrollments/teams/identities reads before refetching, and a failed roster or
team-list readback says the creation is confirmed, names the failed read and
offers Refresh (GET of the roster and team list; never a Create). Submitted
computer labels are stored as a locale-neutral identity and translated at render. The API's legacy `name` field still means
an explicit ID; send exactly one name source.
The Agents page's once-per-org auto-selection of the first agent never navigates
while the form is open: a roster that settles after the form opened consumes
the auto-selection, so a draft is not interrupted by an unsaved-changes prompt
and closing the form does not select an agent later (browser regression:
`web/scripts/w4a-browser-evidence.mjs --slice agents-create`).
See the [naming contract](contracts/threads-and-naming.md) for derivation,
transaction and rollback details. No manager-session enrollment contract changes.

## Naming core, API and routing source

Naming install alone uses N-SAC-1 transaction-time structural admission over the
selected org DB, actual task/audit dependencies, closed naming interactions and
unchanged complete workflow/Pause/move validators. Global workflow/legacy
references retain their strict contract; naming readiness grants no authority.
Reads and ordinary non-install refreshes never invoke admission or install names.

`GET /api/v1/orgs/{slug}/identities` and `happyranch identities list --json`
expose additive `naming_diagnostic`: null for ready rows, otherwise a finite
captured naming category. A workflow read budget exhausted during naming
admission yields `naming_workflow_read_exhausted`. Unknown, malformed or
missing captured codes fall back
to `naming_database_unavailable` when any row is unavailable, including a fresh
metadata-read failure with a stale null diagnostic. The response never exposes
raw exception text, paths or SQL. Older servers may omit the field: absence is
UNKNOWN, never readiness. Canonical roster, definition revisions and existing
read/auth errors retain their behavior; GET never reconciles or installs names.
This category is an observation, not proof of a serving source SHA or root cause.
Source publication does not establish restored naming or authorize live recovery.

The bounded API source mounts four existing-org-prefix endpoints: GET
`/identities`, POST `/identities/resolve`, PUT `/agents/{agent_id}/addressable-name`
and PUT `/founder/addressable-name`. Rename body has only strict `addressable_name`
and positive strict integer `expected_name_revision`; extras/missing/null/coercion
refuse. Agent path IDs remain canonical. Read/list/resolve do not reconcile or
write names. Identity views separate canonical_id/kind/lifecycle, addressable_name,
name_revision, canonical_definition_revision and naming_status. Agent roster and
enrollment summaries add addressable_name/name_revision/naming_status while name,
revision and existing ID transport remain canonical; unavailable labels are null.

Resolver body is bounded addresses (1–128 raw names/IDs), context
thread_recipient/task_owner/lookup and optional thread_id only for thread context.
Responses retain input order and typed per-address statuses; unknown lookup is
unknown_identity, former_name exposes current name with eligible=false and never
forwards. Human diagnostic lookup and task-owner lookup fold Unicode 15.0 names.
The thread-recipient context keeps its existing ASCII syntax. Actual owner-bound
canonical-ID defaults apply. Pending and terminated identities are lookup diagnostics, not eligible agent targets; founder is human,
never task owner/agent participant. Reads grant no action authority/reservation;
later action owners must revalidate. An optional thread must exist locally and
be open, and agent recipients must be participants. Message parser/unknown @text
is unchanged.

Operator editing reuses the existing bearer/human dependency and rejects raw
body/query binding-key presence before decoding. Agent Settings, agent PUT and
`identities rename` preserve the exact submitted Unicode 15.0 name. Use a letter
or number first and 1–64 scalars total. Attached marks, underscores, hyphens and
internal spaces are allowed. The Founder PUT and creation retain ASCII rules.
Quote a name with spaces as a single CLI argument for human rename or resolve.
The editor retains the draft on stale revisions, collisions and denials. An
unconfirmed response leads to a fresh GET and deliberate CAS using the observed
owner and revision. On deferred v1, enhanced edits preserve the input and report
that an eligible cold load must complete the naming upgrade.


Current routing source resolves names/IDs case-insensitively with the unchanged
@token grammar. Former inputs refuse409 with current_name before thread creation,
stale closure, callback settlement or application attachment finalization. A
lookup grants no reservation; action boundaries revalidate. Actors/proofs remain
ID-only. Current-founder-only messages suppress new broadcast/cohort wakes, retain
full-recipient obligations and enqueue prior catch-up separately. Founder remains
human inbox only. Restart uses durable IDs/ranges/tokens/exchange/deferral rows;
no historical body reclassification or schema addition occurs. Filesystem capture
precedes the RLock and multipart reads precede final no-await admission/write.
Unavailable naming keeps actual ID behavior; non-ID addresses refuse503.

THR293seq34/35 requires twelve readable E2E scenarios. Core/API/routing,
CLI/prompt and UI/type source are present in the combined candidate. The existing
routing bodies and CLI assertions remain reusable E2E material; shipping-page
MSW assertions cover frontend portions of scenarios2/3/4/5/8/10, without daemon/DB
proof. Exact execution results and remaining obligations live in the maker
handoff. Python units/collection/duration are RETIRED under THR-291 seq40 and
general integration is SKIPPED THR243seq42, never PASS. Focused naming E2E requires
a supported disposable GitHub runner or Mac Linux guest with finite commands,
resources, output, deadline and actual cleanup. Independent full review,
behavioral QA, applicable checks, normal publication and guarded merge remain.


[Current contract](../specs/2026-10-09-identity-names-core.md).


**Document review — THR139465/480/493/506, ROOT TASK10693.**
Template pins supply output/role/outcome labels; there are no template-name
branches. Current r1/r2 and read-only History remain separate; an individual
recorded response does not establish joined approval.
Only current collection validity with approved_use establishes approved input.
Explicit Request changes or Sign off requires exact nonempty operator findings
and a matching @1/@2/@3 command.
Return to author is a separate confirmation following full server readiness;
POST independently rechecks the original r1 CAS and authority. Genuine successor
and new author task IDs/status come from the server, with no optimistic r2 bytes
or receipt. Fresh r2 responses are required; further revision is unsupported.
Frozen original owner-return replay uses current access, identity and authority
admission separately from new-effect readiness. A pending genuine successor's
held/noncurrent collection permits only explicit identical acknowledgement
recovery; it never permits a new command. Current graph/status comes from the
selected successor independently of retained r1. Pending author completion does
not mean r2 reviews closed; unsupported further revision appears only for a
current objected r2 graph.
Independent final-head review/scoped QA and the assigned public synthetic
two-template journey remain separate gates.
Real Founder Request changes AND Sign off and genuine agent judgment remain
UNOBSERVED/root-owned. Python units RETIRED; integration/callback SKIPPED24342;
broad/protected proof UNEXECUTED/FOUNDER-WAIVED139429/430. Required automated
CI/hooks remain Source Boundary Lint + Web Lint(Node24), static only.


**Document revision C1 — Founder THR139seq493/490, ROOT TASK10693.**
The same current Founder owner explicitly returns a fully collected, objected
r1 to the same author with a pinned CAS command. Pending peers survive objections.
POST `/api/v1/orgs/{slug}/workflows/instances/{instance_id}/revisions` takes
`workflow-document-revision-command@1`: operation_key, instance_id, activation_id,
expected_revision=1, predecessor_submission_id/digest, predecessor_round_id and
original authority pin. It returns201 or exact replay200 without another task.
GET `/workflows/revisions/{revision_operation_id}` selects exactly owner-human
bearer or the new-author current session; its closed receipt separates retained
identity/history from current eligibility and exposes no claim/host controls.
The new genuine task owns a new context/intent with admission_kind=revision,
attempt/generation2 and unchanged activation1, owner/binding/authorization/root.
POST `/workflows/revisions/{revision_operation_id}/submissions?session_id=CURRENT`
stages `workflow-author-revision-command@1` with literal2 and artifact_kind=document.
The historical CLI matched these transports; staging required
loopback session proof, without bearer fallback. Browser exposes owner/read only.
Staged G bytes keep permanent NULL legacy result; only the new task's own full
INTEGER callback and successful Boolean-quiescent terminal append the genuine
result link and fresh configured review requests/agent tasks. Review scope,
human/stage commands, receipts, acknowledgement and service join select explicit
@3/r2; old @1/@2 remain literal r1 and byte-compatible. Each current reviewer gets
only its own bounded r1 prior_review. The author gets all closed findings and
only originally addressed inputs. Fresh all-slot approvals yield one service
join; old receipts and tasks never approve r2. Historical r1 is needs_revision
with reason noncurrent_successor after return; current assignment replacement
retains all historical tasks/results/evidence/contributors and receipts.
Layout I changes only the draft admission enum and adds ONE
workflow_document_revision_operations table. F/E/G/H independent readers remain;
H literal r1/unique intent and every old schema/data byte are preserved. A2 fresh
POST `/orgs` creates J + Coding + sequential storage + ownership-2; startup
with an absent DB stays historical. Existing startup/reopen/enable only validates.
The explicit H→I workflow migration command is retired under THR-336 cleanup B.
Existing storage is never upgraded on startup/reopen/enable. Even empty I needs a
compatible reader; no old-reader downgrade claim. Native denies the exact new
author POST using independent raw/normalized one-pass candidates before credentials;
shared normalizer/transport/auth/host permissions remain unchanged.
C1 source is delivered; wider recovery/reassignment/owner transfer/r3/direct-submit,
B2 repository resolution and mounted end-user UI remain separate. Code activation
still refuses409 before allocation. All new behavior/assertion/red-green/mutation/
repetition/proof/executable-QA is UNEXECUTED/FOUNDER-WAIVED139429/430; integration
SKIPPED24342; Python units RETIRED. Retained source assertions have not executed.
Source checks establish no behavior or migration safety. Independent full review,
same-head scoped QA, lint/static gates, normal hooks and manager guarded merge
remain. Founder465 public two-template/revision smoke and actual Founder UI
Request changes AND Sign off remain root-owned UNOBSERVED. This current C1
section supersedes historical C1-pending/fresh-H checkpoint descriptions below.


**Current reviewer staging — Founder THR139seq493/475, ROOT TASK10693.**
Removed in P1b (historical transport): POST `/api/v1/orgs/{slug}/workflows/reviews/stages?session_id=CURRENT` and
the removed CLI formerly exposed the current
non-recovery agent reviewer writer. Selected immutable request scope chooses
`workflow-review-stage-command@1`, `@2` or revision2 `@3`; old families remain closed and byte-compatible.
The five-field @1/@2/@3 acknowledgement (format, stage_event_id, request_digest,
replayed, signed=false) is unsigned. Genuine INTEGER/full callback and successful
Boolean-quiescent terminal under current authority remain necessary for a receipt.
The actual launch supplement carries selected request/digest/revision/outcomes
and staging-before-final-callback instructions; forthcoming invocation identity
is not session admission proof. CLI uses loopback session transport without
bearer fallback or automatic retry. This POST is browser-excluded and denied
natively before credential lookup/injection/forwarding. The private stage-only
comparison independently checks raw and normalized paths: literal query split,
one percent-decode with UTF8 replacement (malformed triplets and plus literal),
one final slash removal, existing prefix strip, exact family. Shared transport,
normalizer, H/G/r1/history and receipt validators retain their contracts.
This supersedes the historical reviewer-stage deferrals below; direct-submit,
B2 repository access, wider recovery/UI and Founder465
public two-template/revision smoke plus real Request changes AND Sign off remain
separate/root-owned. New behavior/proof is UNEXECUTED/FOUNDER-WAIVED139429/430;
integration SKIPPED24342, Python units RETIRED; automation is lint/static only.


**Matched artifact admission B1 — THR139seq480/477, ROOT TASK10693.**
A closed `artifact-review` definition with strict schema_version 4 compiles to
`workflow-artifact-contract@4`; exact pins are workflow-compiler@4,
workflow-validator@4 and operator-input@4. The template selects exactly one
accepted kind in output `{primitive:"immutable-artifact-revision",description,
accepted_kinds:["document"]}` or `["code-change"]`. Role names/kinds/counts,
outcomes, approval, return rules and submission timing remain finite template
data, independently bound to actual current principals. No name/content sniffing
or new product-design branch selects policy. Submission delivery retains the
literal current-author-handoff@1 declaration; B1 implements original-author r1.

Matched activation-request/receipt/authorization/binding/initial-draft-context@4
uses draft-artifact, stage-immutable-artifact, submit-immutable-artifact and the
existing collect-review/approve-planning-input/return-to-author semantics.
These grant preparation/review-input only. Context stores artifact_contract;
request requires repository_access; for documents it is null. Authorization,
binding and context require repository_binding null. A code definition may be
stored, but valid code activation returns409 workflow_repository_reader_unavailable
before instance/task/intent allocation. No code submission, repository reading,
access grant/capsule, execution, merge or delivered-code claim is implemented.

The document r1 chain uses author-handoff-command/request/proof/receipt@2.
Command adds artifact_kind document; proof adds repository_resolution null;
public core adds artifact_kind document. The source supplement gives the actual
@2 command and stable original key, staged before the genuine final callback.
The new submission ID preimage uses workflow-author-handoff@2. The review scope
is workflow-review-request@2 with the explicit artifact identity (org namespace,
instance and output slot), submission ID, strict revision1, document kind, exact
bytes digest and content_digest subject. It adds repository_resolution null.
Human-review-command/proof/receipt, review-stage-command, agent-review-proof,
review-receipt, review-request-receipt and review-join use matched @2 families.
B1 added no stage endpoint; seq475 staging is described above. Selected-principal/grant checks
precede private decode and repeat after waits/in the writer. Both authentic
receipt lanes, INTEGER/full callback and successful Boolean-quiescent terminal,
contributor independence, retained objections and collect-all rules remain.
No object I/O occurs in the writer or historical/cold readers.

Existing @1/@2/@3 historical definitions/contexts and @1 document handoff,
scope/brief/proof/receipt/join interpretations remain byte-exact. Unknown/mixed
families refuse; no relabel, backfill or automatic repin occurs. F/E/G/H DDL,
digests, H17 columns/constraints/revision1/unique intent and marker meanings are
unchanged. Publication requires pre-existing H. Any durable @4 template,
context or authorization already requires a compatible reader before the first
H row; no old-reader downgrade or migration claim follows. Compatible-reader
rollback must retain the new history; deleting/converting it is not authorized.

Prospective frozen reservations (non-null use remains held B2): repository_access
is `{action:"read-repository-artifact",repository_id,recipients}` with ordered
roles author then all reviewers. Binding is `{format:"workflow-repository-binding@1",
action:"read-repository-artifact",org_slug,repository_id,repo_key,origin_digest,
store_owner,authority:{namespace,generation,snapshot_digest},
recipients:[{role,kind,principal,team}],reader:"local-git-objects@1"}`.
Resolution is `{binding,binding_digest,presentation_bytes_base64,presentation_digest}`;
presentation is `{format:"workflow-repository-presentation@1",repository_id,
object_format,head,base,entries:[{path,before,after}]}` with each side null or
`{mode,blob_oid,bytes_base64}`. B1 accepts/stores only null binding/resolution;
these declarations are grammar reservations, never access or object-resolution
proof. Incompatible future shapes need a fresh version.

Existing routes/CLI/TS/OpenAPI carry matched unions, without a new route,
audience, native permission or shared transport change. B2 repository access
and bounded immutable-object reader, C r2/fresh signoffs/direct submission/owner
validity/reassignment/recovery/mounted UI remain held or separate. Founder465
public two-template/revision journeys and actual Founder UI Request changes
and Sign off remain root-owned UNOBSERVED; Phase2 ordered coding/QA/CI/merge is
separate. Behavioral/assertion/red-green/mutation/repetition/proof is UNEXECUTED /
FOUNDER-WAIVED139429/430, never PASS; integration SKIPPED24342 and Python units
RETIRED. Automated checks are lint/static only; no ad hoc E2E/live operation.
Fresh full independent review/scoped QA binds the final actual pushed head.


**Retained artifact foundation A (THR139seq480/477).** Its internal projection
verifies existing document submission and human/agent receipt subjects.
Legacy scope/brief/purpose bytes and historical public models remain unchanged.
B1 adds the matched public model unions described above; native is unchanged. Code-change descriptors are representation-only,
with repository/algorithm/full head/optional base identity and pinned navigation;
no repository reader is mounted. B1 admits the document family; B2 owns
authorized immutable-object reads;
C owns fresh revisions/sign-offs, reassignment/recovery and mounted UI/CLI. Seq493 approves the seq475
reviewer-stage endpoint/native restriction described above. Historical @1/@2/@3 pins,
H revision1/unique intent, selection-before-private-decode and after-wait current
authority retain their owners. Product-design and a differently named one-human
proposal map through the same document adapter; code maps as representation only.
Founder465 public two-template journey/revision acceptance and real Founder UI
Request changes/Sign off remain UNOBSERVED. Ordered coding stages, CI/guarded merge
adapters and fork-join remain Phase2. Source-only dispositions do not prove behavior;
see [Features And Invariants](features-and-invariants.md) for exact descriptor bounds
and execution exclusions. Independent full review/scoped QA renew on the final head.


U3a(c) mounts the H/@3 public handoff and unsigned selected-request surfaces,
with CLI/TypeScript/OpenAPI/native mirrors and F5 callback/replay/cancellation/
portability owner selection. Direct-submit remains deferred; current reviewer-stage/native rules are above. Callbacks alone are unsigned. U3b(d) mounts the existing human bearer
writer and selected pending/signed reads with recipient-safe receipts and findings;
matching closed served models/OpenAPI/CLI/shared TS ship. Stored scope/brief bytes
remain unchanged. Native rules and client.ts are unchanged. Independent same-head assessment, unconditional Source Boundary Lint and
Web Lint (Node 24) under THR291 seq69,
manager-owned two-template public smoke and operator acceptance remain pending.
Source parity is not behavioral PASS or native reachability authority.

Complete H validation authenticates historical profile readiness from the saved
full dependency/store/registry mirror. Every closed variant preserves raw
nonempty source profile names; namespace and consumer identities are nonblank
UTF8 strings of 1..256 bytes without NUL, generations are exact integers in
0..9223372036854775807, and digests are full lowercase SHA256 strings. Native
row grouping/order and unrelated or removed rows remain intact. The historical
org's active requirements must have matching active store and registry
generations, and their full names, digests and ordered consumer membership must
reconstruct the pinned canonical profile projection. Empty mirror with required
profiles, missing/mismatched required rows or unbound requirements refuse
`workflow_author_handoff_storage_corrupt` before graph creation; an empty
required projection remains valid. Readiness, the offline script and producers
share this reader. Admitted GET exposes only category500; invisible scope404 and
selected-grant403 retain earlier precedence. Today's mutable mirror is never
historical evidence; a genuine later authority change remains a current hold.

New H structured witnesses compare canonical JSON bytes against authentic
retained or derived projections, including the row, immutable source intent,
activation/template and byte pins, context, snapshot, saved pointer and profile
closure. Boolean true/false cannot substitute for integer 1/0 in any such
witness. Exact integers and legitimate embedded snapshot booleans retain their
types; historical event numeric semantics remain unchanged. A mismatch refuses
`workflow_author_handoff_storage_corrupt` before graph effects, with the same
selected scope/grant precedence.

New F5 review-dispatch events also preserve types across every before/after
projection, immutable transition, adjacent event and final retained row. Each
intermediate projection anchors immutable fields to native rows and validates
mutable field types; the initial projection derives the producer's queued
values. Complete callback records and reused results retain native task_results
types, acceptance is exact integer 1, and host quiescence is genuine Boolean
true. Boolean/integer substitutions refuse before owned effects, using
`workflow_review_storage_corrupt` internally and the existing admitted H
category500 mapping. Authentic flags and historical S2 numeric semantics remain.

**G submission storage (historical THR139 seq395).**
The F/E→G workflow migration command and primitive are retired under THR-336
cleanup B. Existing storage keeps its installed layout and requires a compatible
reader. Fresh creation uses the current final schema; it never upgrades a retained
file. Independent complete references and generic byte/hash/FK integrity remain.

No existing-org workflow upgrade command remains in this release. Retained
submission/result identity and independent compatible-reader checks remain.
U3a(b) internal submission/review/link producers are staged in the stacked draft.
Genuine receipts/joins/finalization, later U3-U6 units and
independent operator acceptance, including real Founder UI actions, remain pending. This implementation work does not authorize live migration,
enablement, deployment or a Phase1-completion claim.


## Founder-managed Default (THR296)


C10 covers the existing views in English and Chinese. The shipped header locale
control receives focus after selection; returning to an editor is an explicit
user focus transfer. Open modal drafts use the supported external-tab locale
mirror because the header is outside their focus trap. Locale changes make no
API request or mutation; bounded observations distinguish already-due polling.
Work Hours shows roster loading/error/Retry separately from empty. Engineering's
current v2 editor retains exact text and target through locale/query changes;
Stay/Discard and confirmation remain required. Browser geometry and screenshots
require their own evidence; mounted Web tests do not establish them.

Moving agents between teams is no longer supported (Founder THR296 seq316).
The offline maintenance utility and its runbook are removed. Founder-managed
Default remains supported through fresh org creation and the founder command
`happyranch teams ensure-default --org ORG`.

GET teams/settings retain string manager names for agent teams; human rows
carry manager:null, manager_kind:human, human_manager:founder and is_default.
Both TypeScript wire types and existing real/mock providers accept this shape.
Settings accepts coherent worker additions and preserves pointers/principals.
Removing a still-active declared worker returns teams_consistency_drift and rolls
back. A native registry serialization add/remove roundtrip does not prove valid
HTTP removal or authorize moving an agent between teams.
Existing Agent selectors/detail and Work Hours display localized Founder
leadership while preserving executable worker selection. Demoted consultants
are ineligible for manager policy views; no transfer UI is introduced.
The existing roster shows localized loading/error/empty states and Retry;
a recovered first fetch still selects the ordinary worker detail pane.
Worker enrollment distinguishes teams loading, failed fetch with Retry and a
successful empty roster. Retry and locale changes preserve the enrollment
draft; Create requires the selected team to remain in the current roster.
`happyranch run --team default` requires an explicit active executable --owner.
Omitted requests follow task_default_team (legacy Engineering). Founder cannot
be selected as an executor. Normal and recovered review_verdict audits record
agent outcomes, not authenticated human approval.

## Daemon-managed workspace cleanup

`workspace_cleanup.reclamation_actions_enabled` is an internal, strict boolean
configuration key that defaults to `false`; it creates no Web or CLI setting.
When enabled, only the pre-agent cleanup hook may act, and only on a
third-or-later cleanup ordinal whose scheduler-created preclaim owner is
assigned to a registered in-memory `TeamsRegistry` agent and reconciles
to the invocation's initial successful claim (the first two runs stay
report-only), after its current-owner, bounded provenance, one-second deadline,
and at-most-23 read/load admissions, with no refill or recovery. It makes at
most five best-effort consumer calls. A fresh `false` value stops a later
admission but cannot preempt an already admitted call. Each attempt records the
owner `workspace_cleanup_reclamation_attempt` audit before the prompt carries the
known facts, including the literal `after` remainder or `null`. A `None`
consumer result is reported literally as
`refused_or_unavailable`; known partial/failure facts are retained, the
transported remainder is exactly the returned `after` accounting or `null`, and
publication failure stops later calls. The ordinary agent completion summary
remains the normal callback/CLI result surface.

The cleanup contract itself is the ONE shared `workspace-cleanup` TASK system
skill (`requires_repo=false`), reachable from both workspace skill roots. Manual
dispatch requires the exact first line `HAPPYRANCH SYSTEM WORKSPACE CLEANUP RUN
(manual-dispatch)`; an unmarked manual request is inventory-only. Its bundled
read-only `scripts/check_path_use.py` returns only `clear_observation`,
`blocked`, or `unknown`, using the approved THR-259 seq171/seq185 rule (exact
process name AND bounded cgroup role for fixed daemons; any other unreadable
same-user process is `unknown`). Daily and manual cleanup check
`happyranch cleanup owner-idle --org ORG --agent AGENT --task-id TASK --session-id SID --json`
via the CLI-only `GET /tasks/{task_id}/jobs/owner-idle/receipt`. Require a fresh
affirmative result even for a clear scan. Positive use vetoes. See
[owner activity](contracts/jobs-and-cleanup.md#workspace-cleanup-owner-activity)
for unknown scans, timeouts and cache restoration.

Cleanup history reads use the backward-compatible `tasks --agent --all-pages
--json` and `audit --all-pages --json` surfaces to exhaust candidate-specific
keyset pages. Scanner execution is job-only and fail-closed on any non-exact,
stale, spoofed, truncated, or incomplete structured receipt. `jobs submit
--json` returns the authenticated submission identity; `jobs show --json` and
`jobs output --json` require the current task/session and return the same closed
receipt containing stored execution identity and complete output accounting.
Human-readable `happyranch jobs show` keeps its existing layout and adds a
`Reason:` line only when the existing job `reason` field is non-null; graceful
daemon-shutdown kills therefore show `failed`, `daemon_shutdown`, and the real
exit code without an API-field change.
An owning origin task branch whose head equals or descends from the candidate,
an owning-task merged PR, and a containing any-task merged PR can preserve a
clean candidate in addition to the accepted durable ref. An existing owning
branch is authoritative: non-containment or failed containment evidence refuses
without merged-PR fallback. The any-task route
uses complete stable double-read discovery, then separately confirms
merged/default-branch state and candidate-to-PR-head containment; discovery
alone and other-task unmerged PRs never count, while owning-branch unmerged
evidence still refuses. Merged integration does not promise original commit
topology. Dirty whole worktrees are never removed, while a literal root
dependency cache can qualify under the separate 24-hour cache gates without
changing tracked source bytes or Git status. The removable worktree must be at
its owning primary checkout's exact registered `.claude/worktrees/<TASK>` path.
The literal root and descendants are walked without following symlinks before
and at action time; nested mounts, cross-device or foreign-owned entries,
protected descendants, incomplete evidence, and identity drift refuse. A
success receipt requires measured root-plus-descendant bytes, actual candidate
absence, and unchanged protected-path identities.

Root-terminal worktree reconciliation has no Web/CLI/configuration surface.
New original owner transitions to `completed`, `failed`, `cancelled` or
`superseded` reconsider only the parent tree, including NULL-parent workflow
tasks. Old child deferrals stay in results/history and become advisory during
this root pass. Fresh preservation, exact scanner and protected identity gates
remain mandatory. The committed start INTEGER id is stable; replay or missing
finish never retries. Async owners await the finite pass off-loop outside locks.
Shared10s work/1s report/1s reap targets are conditional on ordinary I/O, with
explicit caps and partial frontier/remainder. Source checks establish no
behavioral acceptance or deployment. See [the owner/evidence contract](orchestrator-contracts.md#forward-only-terminal-task-worktrees).

## Web UI

### Dashboard projection

`GET /api/v1/orgs/{slug}/dashboard/summary` reads the per-org in-memory
last-known-good projection. `runtime/orchestrator/dashboard_projection.py`
owns coalesced background refresh and atomic `dashboard_projection.json`
publication; the HTTP route never composes the summary under its request lock.
Projection refresh starts when an org is attached (at boot or at runtime) and
stops when it is removed or at shutdown.
A valid persisted projection serves after restart. Without one, the route
returns 503 until background warm-up succeeds. A refresh failure retains prior
data; `generated_at` describes that data's age and `server_now` is response time.
Database lock wait/hold warnings identify slow operations without changing the
schema. Dashboard/projection tests cover these behaviors.

The SPA supports mutations, including task cancellation/revisit and Settings.
Use `web/src/routes.tsx`, API functions, and the OpenAPI snapshot for the current
surface. The daemon defaults to loopback; remote access uses the connector.

### Internationalization (W1 foundation + W2a shell + W2b onboarding + W2c Settings + W3a Dashboard/Threads + W3b-1 Tasks + W3b-2 Jobs/preview + W4a-1 Health/Dreams + W4b Todos/Work Hours/Audit + W4c Agents/Skills)

The shipping AppBar offers a compact language selector immediately beside the
theme toggle (THR-118 seq88). It shows the current native endonym and offers
English and 简体中文, with each text carrying its own `lang`. Its accessible
name and tooltip translate with the interface. The existing Select primitive
provides keyboard selection, Escape dismissal and focus return. It calls the
same `useI18n` setter as Settings ▸ Preferences ▸ Language, so both controls
agree immediately and remain usable independently of Settings API availability.
Existing saved-choice precedence, browser reload persistence and storage-event
mirroring apply without a second state/persistence owner. Selecting the header
deliberately moves focus to that control; external tab changes preserve focused
editors, drafts and selection. Native desktop restart persistence stays deferred.
Focused ordinary-build evidence uses `w4a-browser-evidence.mjs --slice header-language`
with `--header-case default|tasks|interaction|draft` and the existing W5 startup
cases, without widening the accepted whole-console inventory. In quota-limited
browser venues, `--chrome-temp <short task-owned disk-backed path>` selects
the temporary font-allocation venue for this header slice.

**Ongoing bilingual delivery rule (THR-118 seq81/82):** every new or changed
app-owned heading, action, dialog, tooltip, accessible label, validation,
loading/empty/error state and generated narrative ships en and zh-CN in the
same PR. Use typed catalogs, named parameters, explicit plurals and locale-aware
helpers. Pure shared UI takes localized presentation props. Authored content,
machine identifiers and raw diagnostics stay verbatim.

The focused synthetic browser selections are
`web/scripts/w4a-browser-evidence.mjs --slice agents-safeguard` and
`web/scripts/w3b-jobs-browser-evidence.mjs --slice cascade`, against the ordinary
build with private profiles and ephemeral fixture/CDP ports. They observe
populated/loading/empty/error states in both locales at 390/1440, original task
navigation, control/text bounds and clipping ancestors. The Jobs case measures
every cascade-row descendant's text line boxes on both axes and rejects a row
label (waiting qualifier, task ID) split across lines. The Agents case scrolls
each recent-task label and state message into view and captures it, in
sequential shots when one viewport cannot hold them all, recording the targets
measured visible just before and after each shot. It also requires each
recent-task card header's task ID, status pill, waiting qualifier and age to
read as one line, with every header line box inside the card and viewport on
both axes, at comfortable and compact density. The Agents case uses a
valid prompt revision and checks the retained editor before any new lookup,
authored multiline draft, selection 3:8, focus and request/transport silence in
both switch directions. The unchanged prompt owner tests retain Save/readback
and Cancel contracts; actual browser receipts and human usability review remain
required evidence.

Use this checklist in the existing case record and PR template:

- Exercise both locales and applicable populated/loading/empty/error states at
  390×844 and 1440×900. Check actual affected text/control bounds against clipping
  ancestors, readable whole Chinese text after permitted scrolling, and pointer
  and keyboard reachability; document width alone is insufficient.
- Switch in both directions while retaining the actual mounted nodes, authored
  draft, focus and selection. Observe retained DOM references before fresh lookup
  or refocus, and require zero switch-window HTTP of any method, mutations and
  transport restarts/messages.
- Execute the original actions and navigation with unchanged payloads, raw
  bytes, filters and destinations. Keep existing qualified behavioral tests;
  screenshots and unrelated requests do not prove an action.
- Record source/runtime/command/exit evidence and the test-authoring gate's four
  answers, named tests/producers, attributable RED, byte-exact restoration/GREEN
  and keeper disposition for changed tests. Preserve historical receipts.
- Human review checks meaning and usability. Untranslated owned copy or broken
  Chinese layout requires `REQUEST_CHANGES`; automation establishes only its
  supported structural/completeness boundaries.

Run ordinary Web lint. The real-config `lint-owned-copy.test.ts` and source
`coverage.test.ts` guards were retired by founder decision THR-343; web behavior
belongs to Product E2E. Historically, the Node-only source inventory validated the
shipping HTML entry/static aliases and distinguished declarations/imports from
supported JSX/render-return mounts. Named/namespace router imports and reexports
retained route and parent identity. Additional createRoot renders in reachable
static runtime imports/reexports, including side-effect imports and transitive/
cyclic module graphs, discovered direct JSX or statically bound JSX constants.
Unhandled arguments refused with their source. Type-only edges were excluded;
evaluating an imported module did not mount its unused JSX declarations or
enter uncalled functions/classes. New mounted owners required
source-qualified route/dialog classification; index/wildcard could not borrow another owner's
status, and full release rejected every english-only namespace. Unsupported
entry/config/computed shapes and fixture promotion refused with the source to
review. Exact path/declaration/slot/literal/reason exceptions preserved reviewed
raw values and shared defaults; they never exempted neighboring owned copy.
See `web/ARCHITECTURE.md` for the retained scanner's finite supported shapes and limits;
retaining the scanner does not restore the retired guards.

Current W5b browser contract: English and Simplified Chinese are available. The
entry selects full mode synchronously before the first React text and hands its
one resolution through App/AppShell. AppShell also selects full mode for later
storage changes, deletion, clear and invalid values. Saved en wins Chinese;
saved zh-CN wins English; otherwise ordered supported browser languages apply
(Chinese variants map to zh-CN, with English fallback). There is no startup
preference write or locale-keyed remount. API preview defaults and native
authority/acknowledgement sequencing are unchanged. W1–W4 receipts below retain
their historical builds and preview identities. W5a finite coverage (21 translated/
3 not-applicable inventory) is accepted with PR993; inventory is not exhaustive
rendering proof. Native N0/N1 remain deferred, deployment/live verification separate.

The web console has a first-party, typed English/Simplified-Chinese contract in
`web/src/lib/i18n/` (`locale`, `catalog`, `format`, `coverage`) with the
`I18nProvider` in `web/src/hooks/i18n.tsx`. The initial locale is resolved
synchronously before the first React text and applied to `<html lang>`; the one
resolution is handed through `App`/`AppShell` to the provider so it is never
resolved twice. Production explicitly uses full mode at startup and in AppShell. A valid
`happyranch.ui.locale` choice wins; otherwise ordered supported browser languages
choose the locale, with English fallback. Startup never writes that preference.
Storage failures degrade to an in-memory session with an honest persistence
result, same-origin `storage` events sync other tabs without write loops, and
sequenced acknowledgements prevent a superseded write from reporting durable
success. Adapter `authority` declares ownership: browser authority keeps
`localStorage` and cross-tab events authoritative, while a native adapter's
injected snapshot wins. `web/src/lib/format.ts` remains the canonical display
formatter; `web/src/lib/i18n/format.ts` adds explicit-locale interfaces that
delegate to it, and `formatCount` takes an optional locale (omitting it keeps
the legacy host-default behaviour). An unexpected catalog gap renders the
English message with English plural grammar, never a raw key.

**Native locale authority (THR-387 S8-1-W).** Behind the desktop bridge
(`isNativeTarget()`), `main.tsx` and `AppShell` use
`nativeLocalePreferenceAdapter` (`web/src/lib/native/locale.ts`, chosen by
`appLocalePreferenceAdapter()`); everywhere else the browser adapter and its
`happyranch.ui.locale`/`storage`-event path are unchanged. Native mode never
reads or writes browser storage. Startup waits for the first `app.status`,
bounded by the existing status timeout, so the first text uses
`appState.locale.current`. The provider then applies later
`app.status`/`app.stateChanged` reports through `reconcileNativeReport`
(`lib/i18n/locale.ts`). Before any local choice it adopts the native locale:
`persisted:true` shows Saved and `persisted:false` shows session-only. It
ignores every report while a choice is pending. After the latest choice
settles, each report is native's latest known state: it never rolls back the
live choice, but the persistence claim follows it (the same locale with
`persisted:true` is Saved, `persisted:false` is session-only, another locale
is failed with Retry). A late report from an older attempt is therefore
overridden by the next one, and the end state follows native's final report.
`setLocale` switches Main and both dialogs live (`<html lang>` included) and
calls `app.locale.set` `{"schema":2,"locale":…}`. Only a matching reply with
`persisted:true` shows **Saved**; `persisted:false` shows session-only. A
refusal, a malformed or other-locale reply, no bridge, or no reply within the
status timeout shows failed. A lost or unusable reply re-reads `app.status`
without re-sending the setter. A later report that the latest choice is
persisted settles failed to Saved. A newer choice wins through the existing
write sequence, and stale acks are dropped. The desktop Language pane uses
native copy, with a neutral session-only status, a danger-colored failed
status, and a Retry button (`common.retry`) for both, which calls `setLocale`
again. The browser pane copy is unchanged. Built-in `kind:"local"`
target/candidate names show the live-locale `owners.computer.thisComputer`
(`appEntryName`); authored remote names stay verbatim. Native menus and
dialogs keep their launch language until the next launch. Focused check:
`node --experimental-transform-types --test web/scripts/native-locale.test.mjs`.

**W5a copy repair:** the mounted Jobs Reject, Settings Capacity/Organization, Tasks Cancel/Revisit/Resolve, Threads Archive/Invite/RemoveParticipant and shared NewThread dialogs pass the existing `common.close` label to their built-in close control. Their actions and focus-return behavior are unchanged. `Markdown` accepts optional `mermaidLoadingLabel`, and `MessageBubble.labels.mermaidLoading` forwards it. KB, Task detail/recall, Threads supply `common.mermaidLoading`; omitted props retain “Rendering diagram…”. A private Markdown-local context carries only that string to the stable code renderer. Suspense remains per Mermaid block, and changing locale preserves loaded diagrams without another render. Authored Markdown/code and raw Mermaid failure source stay verbatim, including text equal to either loading label. Coverage markers remain inventory; W5a rendering acceptance requires the finite mounted-state/browser evidence. W5a finite mounted coverage is accepted (PR993); W5b enables full browser resolution and bilingual availability copy. Desktop N0/N1 remain deferred. Historical pending-import assertions lived in Markdown.loading.test.tsx; Markdown.test.tsx SVG/error cases used an independent lazy-module instance to avoid cross-file import dependencies. Both files were retired under THR-343; web behavior belongs to Product E2E.

**Remote content in rendered Markdown (THR-406):** shared `Markdown` (threads, KB, task detail/recall, dreams) renders an image as `<img>` only when it resolves to the page's own scheme and host (relative or same-origin). `data:` and `blob:` images are not shown: react-markdown's default URL transform empties their `src` first, so they render as an `<img src="">` that fetches nothing and shows only the alt text. Any other image, including protocol-relative `//host/x`, renders as an inert placeholder: the localized `remoteImageLabel` (`common.remoteImageBlocked`; `MessageBubble.labels.remoteImage` forwards it), the alt text, and the URL as an ordinary `rel="noopener noreferrer"` link. Nothing is fetched unless the user follows that link; inside an authored link the URL is plain text, so anchors never nest. react-markdown's default URL transform and its refusal to render raw HTML are unchanged. Mermaid label HTML may not contain `img`/media/embedding tags or `style` attributes, and a diagram is not rendered when its source could carry a flowchart image shape (`A@{ img: … }`): shape metadata needs a literal `@`, and mermaid rewrites the source before parsing it (removing `%%` directives/comments, normalizing HTML quotes after `<`, dropping the `;` of a `style…#…;` run), so any source containing `@` that also contains, anywhere, `%%`, `<`, `#`, a backslash or the letters `img` in any case falls back. Sources without `@`, including ordinary `%%{init}%%` theming and `#` colors, render as before. The same applies to a source with `themeCSS`, a fetching CSS function (`url(`, `image-set(`, `image(`, `cross-fade(`, `src(`), `@import`/`@font-face` or a CSS hex escape. Each falls back to the existing raw-source view. The daemon serves the app parent without a Content-Security-Policy. The fixed Thread viewer document has a separate policy.
**W5a Work Hours reachability:** the agent-detail reconciliation heading and local edit controls wrap within the page, including long raw agent/team names. The reconciliation and overview roster tables keep every column, value and provenance cell in a localized, named, keyboard-focusable horizontal scroll region; focus the region and use the arrow keys to reach the rightmost columns. Shared Button/AppShell and editor/action semantics are unchanged. The earlier 390px document-width checks did not establish child/control or column reachability: historical clipping captures remain failed evidence. The affected ordinary-build browser case is `web/scripts/w4a-browser-evidence.mjs --slice work-hours-reachability`, checking actual control bounds, readable headings and keyboard access to the final column in en/zh-CN at 390/1440, with mounted editor/draft/focus/navigation preservation. W5a finite coverage was independently reviewed, QA-verified and manager-accepted with PR993; W5b enables full browser locale resolution. Historical evidence keeps its original source/build identity. The tier editor now stacks field rows below the small-screen breakpoint, bounds grid children and field/control groups, wraps resets/day controls and full raw title/provenance/selected-timezone text, and allows the existing dialog to scroll vertically. Desktop retains the row hierarchy. Editor child and text-range bounds must be measured against actual dialog content and viewport after scrolling, with pointer hit testing and a real Tab cycle; page/table bounds alone do not establish editor readability. The affected browser cases include all three tiers, windowed/continuous and impact stages, long raw values, both locales at390/1440, and both-direction node/focus/selection/draft preservation with zero locale HTTP. Actual Save/PUT, reset-null and verbatim422 contracts were checked by TierEditorDialog.test.tsx and work-hours.i18n.test.tsx before their THR-343 retirement. Current write evidence requires Product E2E; screenshots alone do not prove writes.


**W2a** translated the mounted shell — AppBar page titles and controls, Sidebar
navigation/aria/org-switcher/account copy, the root loading and NotFound
fallback, the ErrorBoundary fallback copy, the AddOrgDialog, and the shared
help/palette presentation (THR-372 later deleted the unreachable command
palette) — and added CJK-capable SYSTEM font fallbacks to
`web/src/design-system/tokens/tokens.css` (no webfont download or dependency).
AddOrgDialog and help also localize the built-in dialog close control:
`DialogContent` gained a backward-compatible optional `closeLabel` prop
(defaulting to the legacy English `Close`) that callers pass from the catalog,
and the pattern/primitive layers remain prop-driven with no locale hook import.
AddOrgDialog stores the product-owned error identity plus the submitted slug and
re-translates at render time, so an already-visible mapped error follows a
locale switch without resubmission while unknown external daemon detail stays
verbatim.

**W2b** translated the onboarding route (`/onboarding`): `OnboardingPage`
(first-run vs returning welcome, create/creating/success, the read-only
broken-org list and the executor-prereq panel), the `ConnectRuntimeStep`
wrapper chrome, and the shared `src/shared/connect/ConnectFlow.tsx` bodies
(built-in/custom modes, waiting/committing/connected, retryable + terminal
failure, clear/recovery, copy feedback and aria text). The add-org error
classifier/renderer is now the single shared
`src/lib/addOrgError.ts` consumed by both AddOrgDialog and the
onboarding create step. Because `ConnectFlow` is shared with Settings ▸
Executors, translating it also localizes that connect body, but the `settings`
namespace stays `english-only` in the manifest (the surrounding Settings chrome
and sections are not translated) and Settings is not claimed as translated.
At W2b, user-entered slugs, registered tool names/paths, the slug regex, broken-org raw
errors and the generated copy-paste CLI prompt (raw step ids, tokens, routes)
stayed byte-for-byte verbatim; mapped categories re-translated on a locale switch
with no resubmission. THR298 seq34 supersedes the whole-custom-prompt byte
guarantee: app-owned custom capability/update guidance translates, while
machine/executable fields, raw identifiers, routes, tokens, commands and authored
values stay verbatim. The whole custom prompt therefore changes across locales;
historical W2b outcomes and built-in prompt claims are preserved.

**W2c** translated the Settings surface (`/orgs/:slug/settings/*`): the page
header, sub-nav, API loading/error copy and panel headings, plus the
Organization, Executors (registered list, custom profiles, binary paths) and
Capacity section bodies. Raw daemon errors, identifiers, executor and
agent names, config keys, paths, commands and every capacity number stay
verbatim; only product-owned surrounding copy is localized. The shared
`EligibilityEditorDialog` (mounted by Organization but owned by Work Hours)
stayed English until W4; W4b translates it. W2c also builds the client-only **Settings ▸
Preferences** language selector (`sections/PreferencesSection.tsx`: English /
简体中文 endonym radios with their own `lang`, immediate apply through the W1
`setLocale`, `<html lang>` update, honest pending/saved/failed status) and
splits the Settings shell so the `preferences` route renders OUTSIDE the
`useSettings` loading/error/data gate; every other panel keeps that gate
unchanged. Choosing a language never writes org settings or issues any API
request. Until W3b-2 the selector was closed in production by a
`VITE_ENABLE_I18N_PREFERENCES` build gate (`languagePreferenceGate.ts`, now
removed — see W3b-2 below). The W2c browser harness
(`web/scripts/w2c-preferences-browser-evidence.mjs`) originally built a separate
preview dist with that flag; since W3b-2 both of its dists are ordinary builds
and its historical case A asserted the mounted selector (route renders, unset
preference stays English). The W5b ordinary cases own current full-mode defaults. It also proves that state-held Settings messages follow a locale
switch (the Organization Work Hours banner re-translates in place) while raw
daemon diagnostics stay verbatim, with causal negatives for a pre-translated
banner (`--defect-dist`) and a translated diagnostic. At that historical W2c/W3b-2 stage there was no browser/system
language defaulting; W5b supersedes the unset/invalid-English default.

**W3a** translated the mounted Dashboard and Threads route families (`features/dashboard/**`, `features/threads/**` list/detail/composer/strips/dialogs and the shared `shared/threads/NewThreadDialog.tsx` it mounts); pure design-system patterns (Composer, ThreadHeader, InboxRow, StatValue, CrescentMoonBadge, RecipientsInput, MentionTextarea, …) take optional localized label props with English defaults, so their other callers are unchanged. Thread errors are held as locale-neutral `ThreadErrorView` descriptors (`lib/threadErrors.ts`: mapped catalog key/params, or `raw` text rendered byte-for-byte even when empty or equal to a catalog string) and rendered at render time. Authored thread titles, message Markdown, names, IDs, filenames/hrefs, raw delivery payloads and machine values stay verbatim; a locale switch keeps drafts, attachments, selection, open dialogs and focus and issues no request. W3a browser evidence runs `scripts/w3a-core-browser-evidence.mjs` against the ORDINARY dist only (storage-event switching, no in-app instrumentation); since W3b-2 its gate case G asserts the ordinary bundle contains the Preferences selector, `/settings/preferences` renders it, and historically an unset Chinese navigator stayed English. W5b ordinary activation cases establish Chinese fallback; the former preview-dist positive control is gone with the flag.

**W3b-1** translated the mounted Tasks route family (`tasks`, `tasks/:task_id`: `features/tasks/**` list/detail panes, filters, group/status/rollup presentation, fan-out band, chain/lineage timeline, recall tree, activity log, property rail and execution-status card, loading/empty/error states, and the owned Cancel/Revisit/ResolveEscalation dialogs). The shared `StatusBadge` takes an optional localized `waitingLabels` prop with an English default, so its Jobs and TaskCard callers are unchanged. Dialog errors are held as locale-neutral `TaskErrorView` descriptors (`features/tasks/strings.ts`: mapped catalog key; an unmapped daemon code or, with no code, a non-empty string diagnostic rendered verbatim; otherwise the localized fallback) and the Revisit validation message is a state-held key, so both re-translate in place. Briefs, summaries, notes, agent names, task/thread/job IDs, status/block-kind/verdict/reason machine values, unknown escalation flavors and work-status states (the daemon label), raw event actions/payloads, hrefs and shortcut keys stay verbatim; group and lineage React keys stay locale-neutral, so a locale switch keeps rows, selection, open dialogs, typed drafts and focus and issues no request. W3b-1 browser evidence runs `scripts/w3b-tasks-browser-evidence.mjs` against the ORDINARY dist.

**Fan-out tracks on Task detail (THR-358).** `GET /tasks/{id}/recall` adds read-only keys to every node: `block_kind` and `blocked_on_job_ids` (the existing task waiting fields; the job list is parsed JSON or `null`), and `track`: `null` for ordinary tasks, or `{planned_agents, step_index, plan_source}` for a chain carrier. A carrier may have its own executor session and `task_results` row: a fitting persisted chain plan plus launch provenance proves its track. Fan-out provenance is the unique `fanout_spawned` audit naming the carrier (newest 64 rows by parent id, with a sentinel to detect overflow); its first child has the same brief and agent. A plain delegate-then carrier is also recognized when its live chain references its own `orchestration_step` delegate decision, whose first agent/prompt matches the first child and whose remaining agents/prompts match the saved chain. The first delegate agent comes from that decision, rather than the carrier’s assigned agent. An ordinary session-running subtask without a fitting chain stays `track: null`. Existing no-result fan-out carriers retain their historical projection, including plan-unavailable tracks. `planned_agents` (first leg agent, then each `then` leg) is read, in order, from the carrier's live `active_chain` (`plan_source: active_chain`, the only source of the 0-based `step_index`), the parent's live `active_fanout` entry for this child (`fanout`), or the parent's persisted fan-out launch history (`launch_history`): the single `fanout_spawned` audit whose `children_ids` names the carrier fixes the order, and every persisted fan-out decision of the parent (`orchestration_step` audit payload or `task_results.decision_json`; the `fanout_spawned` audits and each decision stream are bounded to the newest 64 rows by parent id) whose children map one-to-one by agent and prompt onto those rows must agree on the plan. Each of these three bounded streams (`fanout_spawned`, `orchestration_step`, `task_results`) reads one sentinel row past its bound; if any stream exceeds 64 rows the history is treated as truncated and the plan is unavailable, never inferred from a partial candidate set. The created legs must also be a prefix of the plan. For existing historical carriers, missing, malformed, ambiguous or non-matching provenance returns all three as `null` (plan unavailable); result-bearing carriers require a proven fitting plan and otherwise stay `track: null`; the plan is never guessed. The projection writes nothing and changes no chain, schema or orchestrator behaviour. Execution subtasks render each carrier as a track group (`features/tasks/ExecutionTracks.tsx`): header with chevron, branch glyph, `Track` label, name (first brief line minus a 16+ character prefix shared by all sibling tracks, noted once above the list; full line as tooltip), step strip, header status and the carrier ID link. Header status: any failed step → `failed · at Step N`; any cancelled → `cancelled · at Step N`; else a failed/cancelled/superseded carrier wins over all-completed children → `failed`/`cancelled · at Step K` (K = last created step); all done → `completed · N/N steps`; else the last created step: waiting on a job (`in_progress` + `blocked_on_job`) → `in_progress · Step K waiting on JOB-…`, queued → `pending · Step K queued`, otherwise `in_progress · Step K of N`. For a failed carrier the last created step is drawn failed; its row keeps the child's real status badge and shows its `verdict` (e.g. a completed reviewer with `REQUEST_CHANGES`). Waiting steps use the clock chip, a hollow ring and `in_progress · waiting on JOB-…`. Legs are `Step N · agent` rows (a revisit child replaces its leg); planned legs not yet created are dashed `not created` rows (`Created when Step K completes`, or `Not created: track ended at Step N` once ended). A non-completed carrier without a plan shows a `Remaining steps unavailable` row and a trailing `?` chip. With 6+ children, completed tracks (never failed/cancelled ones) start collapsed; Expand/Collapse all appears with 2+ tracks. Step rows stack their task link and status under the step when the list column is narrower than 32rem (a container query, e.g. 1024px with the side rail), so the list never scrolls sideways. Without carriers the list is unchanged; ordinary children keep `SubtaskRow`. Strings are in `tasks.detail.tracks.*` (en/zh-CN).

**Workflow chain timeline removed (THR-358).** Task detail no longer renders the 'Workflow chain — step N of M' timeline section for any task (roots with an active then-chain, fan-out/retry carriers or others). Display-only: the API `active_chain` field, `happyranch tasks show` chain output and orchestration are unchanged, and Task detail still reads the chain query for the escalation banner, fan-out band, job waits and lineage links.

**W3b-2** translated the mounted Jobs route family (`jobs`, `jobs/:job_id`: `features/jobs/**` list chrome, needs-you callout, status groups, columns and pending relative age; detail states, header actions, command card, If-approved cascade, gated notice, property rail and output panel; the owned Run/Reject dialogs). Daemon values stay verbatim: job/task IDs, titles, script text, rationale, agent names, interpreter/cwd values, job status tokens and `exit <code>`, exit codes, stdout/stderr and their stream names, the live `[done]` log line and rejection/failure reasons. Run/Reject/Stop errors are locale-neutral `JobErrorView` descriptors (`features/jobs/strings.ts` `classifyJobError`, the same F1 boundary as `classifyTaskError`: recognized code -> catalog key; unknown non-empty code -> raw; no/empty code with a non-empty string diagnostic -> verbatim; otherwise the localized fallback), replacing the former English `Error <status>: API <status> (<code>)` text. W3b-2 also **enables the opt-in language preview**: the `languagePreferenceGate.ts` / `VITE_ENABLE_I18N_PREFERENCES` gate is removed, so Settings ▸ Preferences ▸ Language is mounted in ordinary production builds. An unset preference stays English (production resolves in `preview` mode and never reads the browser language), and the selector discloses that secondary, not-yet-translated pages may still appear in English (`settings.preferences.coverageDisclosure`). Browser evidence runs `scripts/w3b-jobs-browser-evidence.mjs` against the ORDINARY dist.

Knowledge shows the localized retired notice and survivor link for a 410 `kb_entry_retired`, including entry links from Dreams. CLI `kb get` reports the successor and archive ID with a nonzero exit. The five `POST /kb/~maintenance/*` routes are CLI-only. See [plans, principals and recovery](../specs/2026-06-09-nightly-dreaming-design.md#kb-maintenance). Maintenance accepts a current manager task session or the shared Founder bearer when agent context is absent. The bearer cannot identify an individual human.

**W4a-1** translated the mounted Runtime Health and Dreams routes (`features/health/HealthPage.tsx`: header, history-window toggle, stat cards, uptime/relative-age units, loop and HTTP-latency tables, trends; `features/dreams/**`: header eyebrow plural, feed, status pills, counts, quiet state, overview rail and the dream detail drawer with read-only KB history). Submissions publish immediately across the org. Private memory review remains owner-only. Dreams shows the submitted total and links published entries using their actual slugs. A legacy trailing newline travels as `%250A` in the app URL so it stays escaped through wildcard matching. Knowledge restores the newline before caching and sends `%0A` in the entry GET. Exact legacy targets `search` and `stats` retain the published label without a link because those GET routes serve search and view counts. Historical pending and rejected records have no link. The authenticated accept/dismiss POSTs return 410 `kb_review_retired` for old clients. Their deprecated TypeScript mirrors have no UI callers. Browser evidence: `scripts/w4a-browser-evidence.mjs` against the ORDINARY dist; its `API_ROUTES`/`VIEW_ROUTES`/`SWITCH_ROUTES` tables are extended by later W4 slices (W4c Agents/Skills and W4d-1 KB shipped; Usage presentation W4d-2).

Schedules retains the `todos` routes and management command. The UI shows future timing separately from the latest linked task, using the schedule time zone. The creation count measures tasks created regardless of outcome. Pause has no resume action. Cancellation stops future runs and leaves created tasks alone.

**W4b** translated the mounted Todos (`features/todos/**`: list, detail, status pills, rows, recurrence/timezone presentation, Confirm/Edit dialogs), Work Hours (`features/work-hours-config/**`: overview, wakes, agent detail, TierEditorDialog; plus the Work Hours-owned `shared/work-hours/EligibilityEditorDialog.tsx` that Settings ▸ Organization mounts and its `ErrorPanel`) and Audit (`features/audit/**`: page, timeline, filters and the narrative, whose sentences are catalog templates with interpolation) route families. Agent names, task/schedule IDs, actions, timezones, cron/recurrence values and raw payload/error values stay verbatim; every visible date/time goes through `lib/i18n/format.ts` (`formatDateShapeFor` named shapes; feature-local `Intl.DateTimeFormat('en-US' | 'en-CA')` remains only for timezone-conversion parsing and `<input>` values, historically checked by a `format.test.ts` source scan retired under THR-343). Count-bearing Todos/Audit copy uses per-locale plural objects selected by a numeric `count`, and the two Work Hours dialogs pass `closeLabel={t('common.close')}`. Error sites use the same F1 boundary through feature-local `strings.ts` classifiers. Browser evidence: route-table rows added to `scripts/w4a-browser-evidence.mjs`.

**W4c** translated the mounted Agents (`features/agents/**`: roster list, agent detail pane/drawer, AddAgentDialog, TeamEscalationPolicyPage/Card; the former pending-enrollment tab is retired under THR-423) and Skills (`features/skills/**`: catalog, validation, skill detail + assignment panel, custom-skill list/create/detail) route families. User/daemon values (agent names, roles and team identifiers without translation or title-casing, team-policy bodies, contract ids, digests, skill names/slugs/descriptions/SKILL.md bodies, versions, provenance values) stay verbatim; visible dates/times, including policy release/activation history and custom-skill purge completion, use named shapes in `lib/i18n/format.ts` (`dateTime` for those timestamps; historical en/zh-CN rendered-state regressions complemented the source scan, which rejected direct locale-formatting calls before the THR-343 test retirement; current web behavior evidence belongs to Product E2E), count-bearing copy uses plural objects, in-scope dialogs pass `closeLabel={t('common.close')}`, and error sites use the F1 boundary through `classifyAgentError` / `classifySkillError`. Below `md` the Agents roster stacks above the detail pane (height-capped, internally scrolling) instead of a fixed 244px rail, so the detail is not squeezed at 390px. The outer `AgentsPage` page column (`overflow-y-auto` at all widths) is the single scroll owner (THR-376 A13): below `md` the two-pane body and the detail `<main>` no longer clip to the leftover height, so the page column scrolls to the detail pane; `md` and up is unchanged. Browser evidence: route-table rows added to `scripts/w4a-browser-evidence.mjs`.

**Agent retirement (THR-296):** the active agent detail pane (`features/agents/AgentDetailPane.tsx`) ends with a **Retire agent** section that opens `RetireAgentDialog`. The dialog lists the consequences, requires an explicit destructive confirm, and calls `POST /agents/{agent_name}/retire` once through `useRetireAgent` with the existing Founder bearer; the confirm is disabled while the request runs. The daemon is the only eligibility authority: a refusal stays in the open dialog with the server's code, message, blocking work and team members verbatim (only `agent_not_quiescent` and `team_not_empty` get an en/zh-CN headline) and the agent stays active. A refusal is a 4xx answer other than 404; a lost response, a 5xx or a 404 leaves the outcome unknown, so the dialog re-reads the roster: an agent that is gone is treated as retired, one still listed is reported as such, and if that read fails the dialog says the outcome is unconfirmed instead of claiming the agent is active. Settlement (success or failure) first cancels every in-flight read of the active roster, teams, enrollments, identities and the retained retired source, including first loads, then invalidates them, so a read that began before the retirement cannot be stored as fresh; success navigates to `?view=terminated&source=<agent>` for every role, and that retained knowledge detail offers Distill (a retired manager is a Distill source since TASK-15902). For a manager, decided from the roster role, the dialog additionally says its definition is preserved and that its now-empty team is also removed. The UI adds no eligibility rule for this.

**W4d-1** translates KB chrome, including list/detail,
search/filter/breadcrumb/empty/loading/error/Retry, gated KB Compose labels and
its supported DialogContent close control. `VITE_ENABLE_KB_COMPOSE` remains
unchanged. Compose action errors are pure F1 category/raw descriptors
rendered through the current translator, so generated messages retranslate without repeating a
mutation; unknown codes and nonblank raw diagnostics remain verbatim, while
absent/blank diagnostics use the localized fallback. KB authored content,
type/topic/tags/slug/names/IDs remain byte-verbatim. Counts use explicit-locale
display plus plural objects.
KB card/detail share relative-age rounding and catalog units, with explicit
unavailable display for invalid dates. Invalid KB age displays `Age unavailable`
instead of `NaNd`; F1 replaces synthetic HTTP action failures with raw diagnostics or
localized fallbacks. DrawerContent has no closeLabel/control; Compose's
DialogContent does, and is localized. The KB drawer fits below 640px without
changing desktop width. At that narrow breakpoint the scrollable filter rail
stacks above the feed, and the header actions stack below the title so list
copy stays readable; desktop retains the side rail and header layout. Raw KB
type badges retain their stored case (for example, `sop` rather than `SOP`)
in both locales instead of applying a CSS uppercase transform. `kb` coverage is
translated; `usage` is translated by W4d-2. W5b supersedes the historical preview default with full browser resolution
and bilingual availability disclosure; native N0/N1 remain deferred.
Browser evidence retains representative KB list/detail rows in
`web/scripts/w4a-browser-evidence.mjs`. The standalone Artifacts page, its
navigation entry, page-only translations and browser evidence rows are removed
(THR-392); its legacy routes are copy-free redirects (`not-applicable` coverage).
Shared storage, daemon file API, CLI put/list/get and thread artifact links remain.
J1 browser download coverage uses a thread attachment; see the
[J1 contract](../../e2e/README.md#j1-agent-kb-and-shared-artifacts-thr-343).

System Assistant mounted copy is retired under THR-294.
W5a finite mounted coverage is accepted with PR993. W5b replaces the historical
preview default/disclosure with bilingual availability and full browser-language
resolution. Native preference persistence remains deferred to N0/N1.
`web/src/lib/i18n/coverage.ts` marks exactly the W2a/W2b/W2c/W3a/W3b-1/W3b-2/W4a-1/W4b/W4c/W4d-1/W4d-2-migrated namespaces
(`root-shell`, `not-found`, `app-shell`, `onboarding`,
`settings`, `dashboard`, `threads`, `tasks`, `jobs`, `health`, `dreams`, `todos`, `work-hours`, `audit`, `agents`, `skills`, `kb`, `usage`) `translated` and every other mounted route namespace `english-only` (copy-free
redirects `not-applicable`), listing the actual mounted dialogs, so English
fallback is never mistaken for coverage. Foundation browser evidence (isolated
Storybook probe + the real `main.tsx` startup in headless Chrome) runs via
`web/scripts/i18n-browser-evidence.mjs`; W2a shell evidence runs via
`web/scripts/w2a-shell-browser-evidence.mjs` under an independent
`I18N_W2A_EVIDENCE`-gated, test-only build injection. It reads the actual first
committed Sidebar/AppBar DOM plus `<html lang>` and the real navigator
read-back, retains a causal negative control (`I18N_W2A_EVIDENCE=negative`:
wrong first shell, later corrected, must be rejected by the same predicate), and
covers both locales across the observed 1440x900/390x844 light/dark
combinations for root loading/no-org/NotFound/AddOrg
(S12/S17)/error. In both switch directions it records the actual
`document.activeElement`, retained DOM node identity, open state and
selection/value for the AddOrg typed slug +
mapped error (S12 wide-light; S17 zh-narrow-light/en-narrow-dark/zh-wide-dark),
and asserts each switch window issues no `PUT /settings/org` and no
`POST /api/v1/orgs`. It adds CJK-font and viewport-containment checks.
Positive receipt: 375/375 assertions, 30 PNGs. That receipt was recorded before
THR-372 removed the help-drawer S6/S11/S16 cases and then the dead command
palette. The palette removal took out the test-only palette probe, the S9/S13/S18/S19
palette scenarios and the `help-and-palette` coverage namespace, so the
current harness produces fewer assertions and PNGs. W2b onboarding evidence runs via
`web/scripts/w2b-onboarding-browser-evidence.mjs` against the ORDINARY
`web/dist` bundle and a synthetic `/api/v1` stub, driving the real `/onboarding`
route with NO evidence-only bundle instrumentation: locale switches go through
the supported browser `localStorage` preference plus a same-origin `storage`
event (there is no public selector), so the harness proves the shipping bundle
already satisfies the acceptance predicate. It covers first-run/returning
routing, built-in/custom connect modes, the waiting/committed prompt bytes
preserved across en→zh-CN→en, mapped-vs-raw error handling, success, the
broken-org list and the prereq panel. For S4-S6 and S8-S10, each en→zh-CN and
zh-CN→en transition records the actual `document.activeElement`, retained
test-only DOM identity where stable, open phase/mode and state-specific raw
values before and after. Every immediately scoped transition window asserts no
`PUT /settings/org`, duplicate `POST /api/v1/orgs`, connect/mint mutation, or
other `/api/` request; S4-S6 retain exactly one original create and S8 retains
exactly one original mint. The exact assertion and PNG counts are bound to the
pushed `receipt.json`.
These are historical W2b receipts. THR298 seq34 supersedes their
whole-custom-prompt byte predicate for app-owned custom capability/update
guidance, which now translates; machine/executable fields, raw identifiers,
routes, tokens, commands and authored values remain verbatim. Historical
outcomes and built-in prompt claims are unchanged.
Current contract:
`docs/specs/2026-09-20-web-i18n-design.md`.

### Web contract and navigation

Layer rules, boundary rules, and agent-callback omissions live in `web/ARCHITECTURE.md`. Full design: `docs/specs/2026-05-14-web-ui-design.md`.

Every browser-callable daemon route maps to one TypeScript function in `web/src/lib/api/`. The maintained contract sources are:

- Snapshot: `tests/contract/openapi.json`; its Python unit test is retired. Regenerate intentional changes with `uv run python scripts/generate_openapi_snapshot.py --write`.
- TypeScript mirrors: `web/src/lib/api/`; browser inclusions and justified exclusions: `tests/contract/route-classification.json`. Review their parity with the snapshot; the retired web coverage test no longer checks it automatically.

Settings GET `/api/v1/orgs/{slug}/settings` and PUT
`/api/v1/orgs/{slug}/settings/org` responses include
`org.reviewer_configuration` with `state: none|configured|missing|invalid` and
`missing_agents`, alongside the persisted syntactically valid reviewer IDs.
Founder PUT accepts `reviewer_agents: []` as deliberate none; null, duplicate,
blank and unknown IDs refuse. Omitted fields preserve policy. The internal v2
marker is never client-writable. Existing Founder/org/publication boundaries
remain. B1 provides the backend/TS contract. The B3 Settings ▸ Organization
reviewer choice was removed (THR-336); see the Settings section.
Snapshot path/status checks do not prove response-property parity: review
`getSettings`/`putOrgSettings`, TS models, route classification and fixtures.
The retired web openapi-coverage suite remains NOT RUN.

### Tasks list

The Tasks heading, grouping controls, inline filters and root rows share one
scroll owner. Status, Agent and Thread grouping use loaded matching roots;
counts do not claim a server total or count subtasks. Status grouping preserves
all seven lifecycle groups in display order: Waiting on you, In progress,
Pending, Failed, Completed, Cancelled, Resolved. Completed excludes superseded,
which appears in Resolved; display order does not change severity rollups or
filter-option order. Resting list rows and their lineage use the existing raised
section surface (white in light mode, semantic raised override in dark mode),
with distinct hover styling. Only superseded rows are dimmed in every grouping.
Tasks uses the shared status badges and the shared Pasture AppBar (THR-376);
there is no Tasks-only badge or AppBar presentation.

Filter supports status and exact assigned-agent name. Apply submits both drafts;
closing the panel leaves applied values unchanged. Clear omits both parameters.
An empty agent means no agent filter, not an unassigned-only request. Applied
values remain visible, including for successful empty results. A new org/filter
request starts without another context's cursor; returning to a cached context
retains its own pages. Local recovery ownership resets on context changes.

Ordinary loading is per lifecycle status (Founder THR-319 seq9). Without a status
filter the list runs seven independent `GET /tasks/roots` traversals — pending,
in_progress, escalated, completed, failed, cancelled, superseded — each with its
exact `status`, the exact `assigned_agent` when an agent filter is applied,
`limit=50` and only its own `before` cursor; a status filter runs only that one.
The first successful response of every owner therefore shows up to 50 matching
roots, so an old active root is not hidden behind newer completed history. The
tasks provider owns each traversal (key family `tasks-list-ordinary`, keyed by
org, status and agent), its cursor, errors and refresh/Retry operations; the page
owns presentation, grouping and scroll demand. Each scroll demand asks every
owner that has more for at most one page; an exhausted owner stays exhausted and
an exactly-50 owner may need a final empty page. A selected status reuses that
same owner's cached traversal. Each owner keeps only roots matching its exact
status/agent, so child rows never become list roots. When a root appears in more
than one loaded owner, the projection with the greatest `updated_at` wins; equal
timestamps use the partition order above, then that owner's page order. This is a
loaded-projection rule, not a server snapshot: owners are separate live keysets,
so a root that changes status mid-traversal can be missed or shown from an older
projection until a refresh, and continuation alone cannot guarantee discovery of
every concurrent move. Grouping changes issue no requests and keep every owner's
depth. A failed owner stays visibly incomplete with its own Retry (scoped by its
status name when more than one owner is selected) while successful siblings keep
their rows, and still-loading owners are named. Only every selected owner failing
initially shows the single error state. Before an owner (ordinary or attention)
reports a failed request, it retries that request exactly once after about
300 ms, and only for HTTP 503 whose reason — structured code or string detail —
is exactly `census_database_busy`, `census_database_deadline`,
`census_read_deadline` or `task_thread_origin_unavailable` (Founder THR-404).
Every other failure, including other 503s, any 4xx and a second transient
failure, shows at once; the API client's own native `busy`/429 retries are
unchanged. The policy lives in `providers/_task-list-retry.ts`; focused check:
`node --experimental-transform-types --test web/scripts/task-list-retry.test.mjs`.
`No tasks` and `End of list` require every
selected owner and the attention traversal to have succeeded and been exhausted,
with no visible attention rows; until then neither claim is shown. Repeated Retry while an owner is fetching is coalesced,
continuation never starts while that owner is refreshing, and an invalidation that
lands during a continuation reconciles that owner's loaded depth afterwards.
That reconciliation targets only the owner's own org/filter key: if the list
has moved to another org or filter meanwhile, the old owner is re-marked stale
and refetches when shown again, and the current owner is not refetched.
`Waiting on you` uses a separate root traversal with exact
`status=escalated`; it is never derived from loaded ordinary pages or a
severity rollup. Its rows are root-only and own the presentation when an
ordinary page contains the same task id. While its cursor remains, wording is
non-exact (`50+ waiting on you`); only an exhausted traversal may show an
exact count. Each ordinary owner's `(created_at, id)` cursor order is unchanged.
When the attention traversal has rows, they render as the FIRST group inside the
shared list shell — the same `tasks-group` wrapper, group heading (attention
dot + `Waiting on you`) and raised rows-card as every status group — directly
after the task column header and above the status groups; there is no separate
outer padded/inset card. When there are no escalated roots (and attention is
not loading or errored), no `Waiting on you` group, heading or empty card is
rendered. If attention has no rows while its traversal loads or errors, the
ordinary list remains usable and the attention loading/error state renders
separately; a non-empty escalated group can coexist with an ordinary initial
loading/error state without hiding the shared list shell, and a successful
empty ordinary result must not claim `No tasks` while escalated rows are
visible.
Ordinary status/agent filters select ordinary owners only; they do not alter the
separate attention query, whose cache identity, cursor, errors and Retry stay
distinct from the ordinary `status=escalated` owner even when both send identical
requests. Initial attention failures make
no count claim and show Retry. A failed attention refresh or continuation keeps
the deduplicated loaded rows and their honest current count visible with a
stale/error warning; continuation Retry resumes the failed attention cursor,
while ordinary pagination retains its own separate page Retry. Waiting rows
share the ordinary responsive row treatment because they live under the shared
list shell; its page-local load-more and Retry controls wrap within the group at
narrow widths; shared button behavior is unchanged.
Initial ordinary failures show an
explicit Retry per failed owner; a failed owner refresh retains its cached rows with
a stale warning until it reconciles (including failure after one of several pages
refetched); failed owner pagination retains loaded rows, pauses that owner's
automatic demand and requires its own Retry, which reuses only its failed cursor.
Refresh/Retry refetches that owner's loaded pages. Subtask severity
rollups are count-free and reflect the worst **current** status of the root's
`parent_task_id` subtree; a historical FAILED descendant whose same-parent
revisit lineage leaves no unresolved FAILED leaf does not dominate, while the
root's own severity and all escalations are preserved (see
`features-and-invariants.md` §Bounded failure-recovery). Task detail owns
subtask browsing. No New task flow is
exposed by this list.

### Current escalation reason display

See [founder escalation admission](orchestrator-contracts.md#founder-escalation-admission-and-settlement-thr-460).
Task detail, root recall Outcome, Waiting on you, CLI details and linked
thread cards show the causal `primary`, nullable `decision_requested` and
`recommendation` together. The separate `secondary` carries any automatic
diagnosis. Labels follow en and zh-CN. Authored text stays verbatim.
The dashboard keeps `question` and masks all display text on disk.
Older responses may omit the new fields. Historic reasons remain readable.
Task detail takes the root status and escalation from one task response.
Recall supplies the children. Continue and Cancel refresh both reads.
The event stream ends on `task_blocked`. A mounted detail page that saw
the escalation refreshes that task every three seconds while pending or
in progress. This catches a later commit even if the completion beat came
early. Refresh stops on another escalation, terminal status or unmount.
A delayed recall cannot restore a resolved request or hide a new one.

A 409 `task_not_escalated` can also mean the record or escalation changed
during Continue, or that the task carries a cancellation stamp. Refresh the
task before deciding again. An inherited hold returns `root_paused`.
An open direct child returns `cannot_continue_live_children` even after its
report lands. These refusals leave the winning state and receipts intact.

A 409 `cannot_continue_generation_fenced` leaves the escalation open.
An active v1 envelope, reserved generation or accepted recovery can still
own the prior turn. The task dialog and Waiting on you keep the rationale,
return focus to it and display the localized remedy.

Reserve proof for the current escalation only while escalated. Before
reading either full history, size both results and audits for every task
status. Continue and Cancel retain the rows. Detail and recall show the
new status without the old request, and a later escalation shows only
its own group. If history would exceed the row or aggregate budget,
detail returns
`history_truncated: true`, null results and an empty audit array. The
array stands for withheld data. In every status the Web shows Last start
as unavailable. For a live unblocked task, the CLI and Web show an
unavailable update alongside the independent heartbeat observation.
When history fits, detail returns
both lists in full. Recall reads no full history. While escalated, both
views show the verified current group when it fits, otherwise an automatic
diagnostic. The limits remain 4 MiB per row, 64 MiB total, 100,000 rows
and three SQL seconds.

An interrupted v2 episode follows its exact refusal attempt and result even
before step logging. Without that proof, show the automatic explanation
alone. Unrecognized refusal codes display verbatim. Pending and replay paths
send no new notice. The notification and thread snapshot use the same proven
cause and summary. Runtime invalid-input handoffs have no authored result.
No changes to resolution controls, delivery guarantees or audit scope IDs.

### Thread-detail system rows

The live `ThreadDetailTranscript` (THR-376 PR2) renders a centred stream
(`max-w-3xl`) with 18px between turns:

- **Day separators.** A separator precedes the first message of each
  host-local calendar day, computed client-side from `created_at`: "Today ·
  date", "Yesterday · date" or a localized date (year shown only outside the
  current year). Messages with an unparseable timestamp never open a day.
  Turn times are time-only; the full local timestamp stays in the tooltip.
  The labels advance at local midnight without reply activity or reload: one
  timer is armed for the next local midnight and re-armed after it fires, and
  a tab returning to `visible` re-checks immediately. It makes no request.
- **Founder turn.** A right-aligned accent-soft bubble with no avatar and the
  meta on the right; the founder's current name (IdentityName, canonical
  `founder`) remains as screen-reader text.
- **Agent turn.** A `md` Avatar, a meta row (current name, `#seq`, time) and a
  card body (surface, border, small shadow, `max-w-prose`). Markdown, mentions
  and attachments keep their existing rendering.
- **Responder receipts.** Pills under the founder message, from the existing
  `responder_status` only: replied, declined, failed, founder-aborted and
  **working**. A working receipt is hidden while a tail typing row (an agent
  meta row plus a card-styled dots bubble, from the pair projection or an
  inferred reply/followup/bootstrap wake) renders for the same agent, so one
  reply shows one in-progress indicator (THR-404); with no tail row for that
  agent the working pill stays. Terminal pills are never hidden; queued stays
  off the strip.
- **System events.** Centred chips with an inline icon, task links and the
  time (`participant_added` reads "{agent} joined the thread"); a screen-reader
  "system event" prefix replaces the old trailing metadata. Text and unbroken
  identifiers wrap inside the chip.
- **Declines.** `kind=decline` is an attention chip. A Why?/Hide expander shows
  `decline_reason` verbatim and is omitted when there is no reason.
- **Escalations.** The `task_escalated` card links to the task. Its 3px
  attention border marks the full reason and, when present, the labelled
  decision, recommendation and automatic explanation. Older cards use
  `reason`. Show more and Show less control overflowing content.

Task summaries and escalation prose preserve line breaks and display HTML-like
content as literal text. CLI forwards and stored transcript previews use up to
240 characters per escalation field. Thread prompts use a bounded preview
and keep the task reference. The complete SYSTEM payload remains on the card.

### Sidebar height and scrolling

The AppShell keeps the sidebar within the window height. Its organization
switcher and Settings/account footer do not shrink; the primary navigation
uses the remaining space and scrolls internally when needed. Navigation items
keep their order and destinations; their size and weight follow the Sidebar
contract in `web/DESIGN_SYSTEM.md` (`text-nav`, 13.5px).

From 768px, a pinned button between the switcher and Home toggles the
244px sidebar and the 56px icon rail (THR-464). Only an explicit choice writes
`happyranch.sidebar` in local storage. Only `collapsed` starts folded. An
absent, invalid or unreadable value starts expanded. Failed writes leave the
current choice usable in the mounted shell. A narrower window always shows
the compact rail without the button or its space. If the button had focus,
the enabled switcher takes it. Widening restores the latest desktop choice.

The 180ms slide follows explicit desktop input only. Click, Enter or Space
during motion reverses from the current position. Reduced motion and window
resizing settle immediately. Labels fade while the icons stay put. Hover or
focus reveals icon labels. When the switcher and toggle compete for the same
space, the latest hover or keyboard focus determines which hint is visible.
Hover leaves keyboard focus and its ring in place. Clicking the button while
the org list is open dismisses the list and toggles once. Navigation still
uses the same routes, feature flags and org access rules.

The navigation container uses `min-h-0` to permit flex shrinking and `relative`
to contain the collapsed rail's absolutely positioned accessible labels.
Internal padding and scroll padding reserve room for keyboard focus rings.
Routed page content scrolls separately in its own container (for example,
`ContentWrap`), inside the shell's `overflow-hidden` main area. An overflow
container does not contain absolutely positioned descendants, so visually
hidden (`sr-only`) text inside page content needs a positioned ancestor within
that scroller (Usage sections are `relative`); otherwise it extends the document
and the window scrolls the whole shell, leaving a blank band below it.

`Sidebar.test.tsx` historically checked navigation/footer behavior and the overflow
structure before its THR-343 retirement; jsdom did not verify layout. Web behavior
belongs to Product E2E. For browser verification, use the supported
workflow in `web/scripts/screenshot-harness/README.md` with the real routed app
and valid local fixtures. Compare a short-window baseline with the correction;
check internal navigation scrolling, reachable footer controls, keyboard focus,
org switching, page scrolling, resizing, mobile collapse and both themes.
Record the source/build, viewport, screenshots, geometry and observed errors
in task evidence. Keep any font substitutions explicit when reporting visual
fidelity.

### Settings

The browser and desktop share `features/settings/SettingsPage.tsx`.
The pinned Settings entry opens General. Direct repeats keep the selected
page. Explicit links select their destination. Under `/orgs/:slug/settings/`
the bare bookmark, retired `assistant`, `system`, `agents`, unknown and
disabled destinations replace to `daemon-capacity` before data loads.

- **Organization** names the selected slug. General (`organization`), Work
  Hours (`organization#work-hours` when enabled), Workflow setup
  (`organization#workflow-setup`), Secrets, Task attributes when enabled
  and Storage (`organization#storage`) appear in that order. General and
  Storage share one draft and save. Work Hours keeps independent writes.
  The app uses the Organization path with the selected view in router
  state for Work Hours, Workflow setup and Storage. The browser keeps the
  literal fragments.
- **Runtime** applies to all organizations. Capacity precedes Executors.
  Individual assignment stays in Agents.
- **Preferences** contains local Language (`preferences`).
- **This computer** contains Local service where supported.

At 600 CSS pixels and wider, the list and pane scroll independently.
Tab and Shift+Tab move focus without changing the panel. Enter or click
activates the row. Below 600 pixels the list wraps above the pane, activation
focuses the heading with repeated scope, and Shift+Tab returns to the selected row.

Panel behavior follows below.

- **Capacity** — stages the paired daemon-wide `queue_workers` and
  `host_global_session_cap` values for a future operator-controlled restart.
  Saving never applies live and the page cannot restart the daemon: the running
  readouts are observations and are unchanged by a save. The panel holds `base`
  (accepted only from a usable read or a usable success), the operator's
  `draft`, `latest` observations and an immutable `submission` record
  separately; a later read never silently rebases a dirty or unresolved draft,
  and only an explicit rebase / accept-latest moves `base`. Concurrency is the
  daemon's quoted strong `If-Match` revision. Numeric input is validated as
  canonical positive-decimal TEXT before any `Number` conversion, so an
  operator value outside the exactly-representable range is refused with the
  entered text preserved rather than silently rounded; that bound is an EDITOR
  representation limit and is not an API maximum. A server numeric that did not
  survive `JSON.parse` as a safe integer is withheld rather than displayed
  rounded — see the capacity note in `runtime-and-configuration.md` for the
  residual limitation this does NOT close. "Usable" means the same thing at
  every entry point: one capacity-local classifier decides it, and the provider
  applies it before a read observation is called usable or a write result
  enters the capacity cache, so a response the editor rejects can never become
  accepted cached data.
  THR-387 S9-FIX: the unsaved-edit/owner state counts edited text, a changed
  number pair, a typed reason or an unresolved outcome. Key presence alone does
  not: on a config where either key is absent, the seeded defaults plus "a
  save writes both keys" no longer make an untouched page dirty or prompt on
  leave (Save stays available and still writes both keys explicitly). The two
  fixed "Suggested starting range" guidance lines are product copy rendered
  from the en/zh-CN catalog in the current locale, so they switch live; their
  range numbers are read from the daemon's `guidance` prose, which is shown
  verbatim if it carries no recognizable range or is no longer marked
  unenforced.
  Three refusals are load-bearing and are enforced at the request handler, not
  only on the control. A refresh that FAILED leaves the last usable values on
  screen under a `Last known` label with the receipt of the response that
  actually produced them — the retained values carry their own receipt even when
  a later request succeeds with an unusable body (that response still advances
  the separate provider receipt, but never relabels the retained values), and a
  byte-identical successful response still dates those retained values with its
  OWN receipt even though React Query structurally shares the value object —
  keeps the draft, reason and acknowledgment, and
  blocks the write until a genuinely successful, usable read recovers — a
  refetch result that merely carries cached data beside an error is not a
  success. An unresolved publication outcome (typed `config_publication_uncertain`,
  or a lost response / unclassified failure) is held as its own state: repeated
  refused Save clicks and an ordinary Discard change the banner and reset the
  editor but never resolve it, because neither establishes what the daemon
  persisted. And `latest` observations are ordered by the order this editor
  accepted them, so a newer verified read supersedes an older 409 body for both
  rebase and accept-latest; an accepted write then clears the reconciliation
  state its own response made obsolete and finishes in a coherent clean state.
  The SUBMITTING editor recognises its own write by the exact request: the
  capacity mutation slot (`CapacityMutationLike.settlementOf`; the shared
  `MutationLike` is not widened) reports which provider settlement that request
  object produced, recorded before the cache write, so the editor skips exactly
  that one observation whenever its render is flushed — never a window in
  which the request happened to be in flight and never the revision it
  accepted. A revision is a content hash, so another editor saving or restoring
  the same bytes is a different settlement and is observed normally. A
  receipt of the editor's own base revision is ordinarily a no-op (no notice,
  no target), but equality to the base is not proof that nothing happened
  since: when a pending reconciliation target names another revision, a later
  observation restoring the base bytes supersedes that target like any later
  observation, so rebase and accept-latest act on the restored revision
  rather than on an obsolete one, and the explicit choice is still required. Every
  observation that is not this editor's own settlement — including another
  editor's write that lands while this editor's request is still pending — is
  handled at once by the ordinary rules: adopted when clean, recorded for an
  explicit choice when dirty or unresolved. Nothing is held back awaiting the
  outcome, so a rejected, unknown or unusable own result leaves that external
  write available and still requires an explicit rebase / accept-latest before
  any further PUT. An accepted own write fences only observations that settled
  BEFORE its own settlement; one that settled after it is adopted by the
  now-clean editor instead of being cleared. Any other editor mounted on the
  SAME client therefore treats a write it did not settle as the external change
  it is, rather than staying stale on an older base and revision; its next
  deliberate save carries the adopted (or explicitly chosen) revision.
  Draft consequence arithmetic uses the RESOLVED per-key next-start values, so
  an environment-shadowed key contributes the environment's value rather than
  the draft the environment will shadow.
  Leaving the panel with an unsaved draft — or with an unresolved publication
  outcome — is intercepted by a confirmation dialog. **Stay on page** keeps the
  route, keeps the values, reason and acknowledgment byte-identical, and
  returns focus to the control that had it before the dialog opened;
  **Discard and continue** completes the navigation. The panel carries its own
  focus-ring and primary-action tone treatment, selected from existing tokens at
  the call site rather than by changing a shared primitive or token definition,
  because the shared ring token is translucent enough to fall below the accepted
  3:1 ring threshold on this screen's surfaces. That treatment covers the
  confirmation dialog too, including the dialog Close control the shared
  primitive renders: the dialog is PORTALLED, so it inherits nothing from the
  panel wrapper and is styled and measured explicitly.
  `scripts/screenshot-harness/capacity-states.mjs` gates both, at both desktop
  widths in both themes. It declares the finite set of keyboard OPERATIONS it
  requires — the details disclosure; the acknowledgment that enables Save;
  Check saved values after a real uncertain write, with its deliberate rebase
  and the separate manual save that follows; conflict rebase; conflict
  accept-latest and the separate manual save that follows it; the leave
  dialog's Stay and its confirmed departure — independently of what any run
  records, so a required operation that is missing fails the run exactly like
  one that failed. An unfiltered run is judged against that complete inventory
  at every viewport and theme whatever scenario list it executed, so deleting a
  scenario — its definition, its callback or its records — fails the run rather
  than deleting its expectation; only an explicitly filtered run narrows, and it
  is labelled partial and never reported as acceptance. Where
  an operation has a pure verdict (Check semantics, the C1 receipt sequence)
  the gate recomputes it from the recorded evidence rather than trusting a
  recorded pass, and a focused failed-reread control proves that cached values
  beside an error are not a successful Check. While the real portalled dialog
  is open — in its own isolated context, so a measurement can never confirm a
  departure — every dialog string is contrast-sampled and the enabled
  `Discard and continue` is measured through real rest / hover / active pointer
  phases; a missing sample, a missing phase or a failed one fails the run. It
  measures every focus ring after cumulative opacity, and self-tests its own
  computed-visibility predicate against positive and negative clipping
  controls. `--gate-selftest <MANIFEST.json>` runs that same acceptance gate
  over a recorded manifest and over finite corruptions of it — missing
  operations, a removed scenario callback, a deleted scenario passed to the
  gate exactly as the run would then pass it, a full-run caller narrowing
  viewports or themes, a failed operation, a weakened Check
  assertion, a missing walk, missing dialog samples, a C1 receipt that went
  backwards — and fails unless every one of them is fatal and the unchanged
  manifest passes. Because the shell scrolls internally, a state whose evidence
  is a top-of-panel banner — the retained-receipt / unverified-read /
  unrepresentable-value notices — declares that banner as its capture subject,
  and a subject that is not inside the captured frame fails the run. Two states
  drive the receipt rule end to end under a pinned browser clock: a usable
  read, a BYTE-IDENTICAL successful 200 (proved identical by the served body
  hash, not by unchanged values), then a failed read whose retained values must
  still carry the identical response's OWN receipt, and finally a usable
  recovery that advances it.
- **Org** (editable, Phase 2) — org-level settings: session timeout override, dreaming schedule (enabled, schedule time/timezone, catch-up-on-startup), browser-managed threads config (invocation timeout only; threads are always on, so the UI shows no Enabled toggle — `threads.enabled` is an inert legacy key that old config files may still carry and the settings route still tolerates and round-trips, but the web UI neither shows nor sends it and nothing gates on it), and **working_hours** (THR-035: the Work-Hours Config UI — feature on/off switch, org-level eligibility selector, and the raw per-tier schedule blocks `default` / `teams` / `overrides`), and **Storage** (THR-417: the `shared_artifacts.automatic_cleanup` toggle, sent only when changed — every Organization save sends only the sections the user changed (session timeout, dreaming, threads, shared_artifacts), never unchanged ones — plus read-only effective status and legacy inventory/deadline visibility; see the [Shared Artifacts contract](contracts/shared-artifacts.md#automatic-cleanup-thr-417-seq1317-amendment)).
- **Executors** — effective machine executor registry, custom CLI lifecycle, and recovery.

**Reviewer agents (B3, 2026-11-14; UI removed THR-336).** Since THR-336 the web
app has no `reviewer_agents` control: Settings ▸ Organization never sends the key
(every Save omits it), so the setting is changeable only through the settings
API (PUT `/settings/org`), and new orgs default to none. Its runtime use (chain
verdict safety net, authority validation) is unchanged. Historical B3 contract:
Settings ▸ Organization edited the generic
inline-chain `reviewer_agents` setting; it did not select Coding workflow roles,
install workflows or allow runs. The picker lists the active roster from the
existing agents read, plus an explicit None; requests carry permanent IDs while
chips and options show current names (`name · id`). The field renders the
server's `org.reviewer_configuration`: none → "No reviewer configured";
missing → the configured IDs stay as chips marked unavailable with a repair
notice; invalid → a notice (never shown as none). Configured IDs are never
pruned against the roster. Roster loading or read failure disables the picker
and is never presented as none. The field joins the existing dirty/Discard/Save
flow, but `reviewer_agents` is sent only when the Founder deliberately changed
it (an unrelated Save omits the key); a successful Save re-syncs from the PUT
response. A save response always updates the Settings cache of the org it was
written to, even after an org switch. Locale switches issue no request and keep
the draft and focus. (Its `--slice reviewer-settings` browser evidence was
removed with the picker.)

The response includes operator-only `threads.default_turn_cap`, which has no
browser control (nor, since THR-336, does `reviewer_agents`, above). Removing the former System rail does not move queue-worker facts into Health. The retired maximum orchestration step setting is absent from the settings API and browser surfaces; the historical step counter remains monotonic telemetry, not an execution limit.

The [Memory consent controls](../../web/src/features/settings/memory/README.md)
are isolated from production navigation. The component uses current identity
names for display, starts with no agents selected and explains the separate consent
required for any future inclusion of earlier notes, even after edits. It never stores
keys or proofs in browser storage. After a lost response or uncertain save,
read status before acting again. Do not replay the request. These owner
operations do not process history or send notes or task briefs.

**Backend routes:**

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/v1/orgs/{slug}/settings` | Read-only System + Org snapshot (includes the raw per-tier `working_hours` blocks for the reconciliation view) |
| `GET` | `/api/v1/orgs/{slug}/settings/memory/status` | [Memory connection and consent](../specs/2026-12-27-memory-connection.md). All six operations require the local owner and an available organization. Remote connectors deny them. Read the revision before testing or editing. Unreadable storage does not imply deletion. If only the agent list returns HTTP 500, the owner can still confirm removal or disable using freshly read status. New grants remain unavailable. |
| `POST` | `/api/v1/orgs/{slug}/settings/memory/test` | Explicitly send “The orchard opens at dawn.” with a dedicated key. Charges may apply. Include the status revision for a review proof. A width alone cannot authorize sharing. Test saves and enables nothing. |
| `POST` | `/api/v1/orgs/{slug}/settings/memory/confirm` | Confirm the revision, proof, dimensions, unchanged tested selection and full list of selected permanent agent IDs. Reconnect or switch only after fresh Test and explicit review. |
| `POST` | `/api/v1/orgs/{slug}/settings/memory/change` | Add agents with the current revision and a strict superset of enrolled IDs. Continuing grants retain their original boundaries. |
| `POST` | `/api/v1/orgs/{slug}/settings/memory/remove` | Revoke one permanent ID at the current revision. Removing the last agent turns sharing off. If an active agent’s name is unavailable, refresh to recover it without revoking the grant. |
| `POST` | `/api/v1/orgs/{slug}/settings/memory/disable` | Revoke all grants and discard the saved key at the current revision. Revocation preserves notes and keyword search and cannot recall prior transfers. |
| `PUT` | `/api/v1/orgs/{slug}/settings/org` | Partial-update editable Org settings |
| `PUT` | `/api/v1/orgs/{slug}/settings/teams` | Worker-membership editing for teams |
| `GET` | `/api/v1/orgs/{slug}/work-hours/next-wakes` | Preview the next N wake timestamps for an agent's resolved effective schedule |

The serializer is an allow-list: no secret fields (permission_mode, codex_sandbox_mode, feishu credentials, daemon bind/port, allow_rules) are ever serialized. `extra='forbid'` on the PUT body rejects unknown/sensitive keys with 422.

The API exposes `org.dreaming.min_completed_tasks` (3) and
`min_memory_writes` (2). Both integers are optional under `dreaming` on PUT.
Organization and dialog saves omit them, preserving stored policy through
the recursive merge. Catch-up is a peer of `schedule` on the wire and nested
under it in storage. The API ignores legacy `agents` and `daily_cap` fields
under `dreaming` and omits them from responses and schemas. Sending only
these fields returns 200 without writing the section. Other unknown fields
are refused with 422.
See [org settings storage](runtime-and-configuration.md#org-settings-storage-thr-095).

**Work-Hours Config (THR-035):** `working_hours` writes reuse the existing validate-then-atomic-write path in `save_org_config` — the candidate config is validated by `_build_org_config` / `_parse_working_hours` (the same path config-load uses), so an invalid config can never reach disk; the last-known-good keeps running. `enabled` is a single feature-level switch (never a per-tier or per-agent leaf); eligibility (`agents`) is a single org-level gate. A pre-flight validates working_hours agent/team names against the live roster (422 on unknown) before any write. Every working_hours write emits an audit row scoped to `config:working_hours` (who/when/before→after/tiers) via `AuditLogger.log_org_config_write` — reusing the established generic-scope-id convention on `audit_log.task_id` (no column change, no real-TASK-id overload). Validation is server-authoritative; the client does cheap format hints only. Routine-task editing is **read-only in MVP** (Phase 2 is the agent-contract-file write surface).

Changes apply on the next consumer read. The dreaming loop sleeps 60 seconds
after each pass and applies changes to undecided owners on its next read.
Threads and compose read on the next request. Session timeout applies to the
next session spawn. No daemon restart is required.

The shipped frontend surface is `web/src/features/settings/SettingsPage.tsx` (grouped navigation and one active pane) with `lib/api/settings.ts`, `hooks/settings.ts`, and a `settings` domain in `DataContext`; the older `SettingsDialog.tsx` is unmounted retained test-only code.

### Agents page

The Agents page (`web/src/features/agents/`) opens on Active. Teams (THR-446) lists registered teams in server order, including empty teams and only an existing human-managed Default. Expand a team to see its workers and their descriptions. Managers remain visible and never count as workers. The human Founder is plain text. Profile links use permanent IDs verified against the active roster. While the team list or roster refreshes, cached team names can still expand, but member links and counts wait for both reads to settle. A failed team read offers Retry. Missing or inconsistent roster data leaves affected counts or links unavailable, with read-only recovery. Browsing never provisions a team.

The org Agents inbox uses `?view=teams&team=<encoded name>` for one expanded team. An active profile links back to its team. The page brings the selected team into view once on entry. Late names leave the reader’s scroll position and keyboard focus in place. Browser Back from a team member restores the originating entry’s expansion and page-column scroll position, including on repeated Forward and Back or when names arrive late. Switching orgs clears the saved positions. First-agent selection runs only on Active. Terminated retains `?view=terminated&source=<permanent ID>`.

Enrollment approval controls are retired. The mounted detail pane serves desktop and mobile; the retained drawer component shares the prompt editor without a new mount. Agent details include:

- **Repositories** — `repos` map from org/agents/<name>.md frontmatter (THR-095), shown as badge chips in the detail header.
- **System prompt** — collapsible, with Edit / Save / Cancel. The founder-only `PUT /agents/{agent_name}/system-prompt` accepts exactly `system_prompt` and the matching lowercase 64-hex `expected_revision` from `GET /agents`. Description remains read-only.
- **Model and reasoning effort** — editable per-agent selection beside Executor, with plain text, localized default, built-in token syntax and approved custom limits. CLI switches clear the draft pair. Locale changes preserve draft/focus/actions without a save.

Prompt saves preserve unrelated definition fields and normalize multiline/Unicode text through the existing parser and protected-input validators. The exact 200 receipt is `{agent, system_prompt, revision}` from one canonical byte snapshot. The editor freezes the draft base and captured org/target, disables typing/Save/Cancel through PUT and an explicit uncached GET, and shows Saved only when both body and revision match. Polling never rebases a dirty draft. Validated uncached prompt observations reconcile only the captured org/target prompt and revision in the roster cache, so leaving and returning preserves that observed base. Unrelated fields and agents stay unchanged; a newer prompt observed during readback wins and requires another explicit inspection instead of Saved. Ordinary reads already in flight are cancelled without reverting cached observations before reconciliation. Initial loading/error/empty/missing-revision/disappeared-target states refuse editing. The editor is a registered config owner (`agents.systemPrompt`, see the owner gate above): leaving, switching agent or org with an unsent draft asks Keep editing / Discard; a sent save holds the gate until its result, also after the editor unmounts. Only an acknowledged PUT followed by a matching verification read settles it as saved; a failed (for example 503) or disagreeing verification read settles it unknown, so the gate keeps holding (no Discard, no Cancel, no new save; org/target switch and Quit stay held) until a matching read: Check result or Reload returning the sent text with the receipt revision settles it as saved. A failed or disagreeing Check result or Reload keeps that acknowledged save unknown with the draft kept. Only a never-acknowledged (lost) PUT reconciles on an explicit read by text: equal settles it as saved, otherwise it becomes a confirmed failure with the draft kept. While any save result is unknown (acknowledged-unverified or lost), editor Cancel is disabled so the draft cannot be cleared. en/zh-CN switching preserves the mounted draft, focus and selection. Errors retain the draft; inspect an explicit fresh read before deliberate reapply, with no automatic PUT retry. Cancelling the request can leave an admitted save committed: its started renderer and terminal reconciliation finish before the writer gate releases, so inspect fresh canonical state before reapplying.

Missing/malformed revisions return422 `expected_revision_required`; stale bases return409 `stale_agent_revision` with `current_revision`; absent active targets return404 `agent_not_found`. Reconciliation400 includes `system_prompt_reconciliation_failed`, a bounded diagnostic and actual canonical/workspace compensation statuses (`restored`, `not_owned`, `failed`, `not_required`). Audit500 reports `system_prompt_audit_failed` / `possibly_committed`, never an invented rollback. A canonical receipt does not prove workflow readiness or retained-provider adoption. Founder THR-280 seq21 waives C16 empirical genuine Claude/Codex/Pi/OpenCode adoption, including retained sessions and finite genuine Codex recovery episodes: FOUNDER-WAIVED / NOT EXECUTED, never PASS. Prompt delivery across launch/resume, all four adapters, full/delta/hole/fallback and finite callback-recovery orchestration remains required. Deterministic external CLI stubs can establish input transport/orchestration, not model adoption; THR-211 seq371 forbids real test-generated provider sessions in every venue.

Teams membership editing (add/remove workers only — manager reassignment is founder-gated) is available via `PUT /settings/teams`, wrapping `TeamsRegistry` mutators with `validate_team_membership` consistency checks and 409 rollback on drift.

Founder `happyranch teams ensure-default --org ORG` calls the bodyless
`POST /teams/ensure-default` to provision only an absent empty human-founder
Default. It preserves other teams, all existing workers and task routing;
compatible repeat is read-only, and conflicting management refuses409. The
JSON receipt includes created, team, both resolved pointers and authority.
HTTP200/CLI exit0 requires ready current authority readback; HTTP202/CLI exit1
means Default exists but publication/recovery remains incomplete. Repeating does
not repair authority. `happyranch teams list --org ORG` reads `GET /teams`.
The TS `ensureDefaultTeam` callable preserves the same explicit/partial contract;
it is not automatically mounted or sent. Add Agent already renders the returned
human team with Founder-managed labeling: refresh teams after provisioning and
select Default without creating an agent. An old running daemon lacks the new
capability; source acceptance/merge, loaded capability and live dropdown outcome
are distinct. No adoption, restart or agent-move authority follows from this command.

**Backend:** The `GET /agents` response now includes `repos`, `system_prompt`, and `model` fields (additive, `allow_rules` remains excluded). The `PUT /agents/{agent}/model` route sets or clears the per-agent model (see below).

The agent detail pane also reads `GET /agents/{agent}/cleanup-activity`. It returns at most five newest distinct own-agent tasks eligible by a historical same-agent `workspace_cleanup_triggered` audit or the exact manual first line `HAPPYRANCH SYSTEM WORKSPACE CLEANUP RUN (manual-dispatch)` (alone, LF or CRLF; no substring/prefix matching). Eligibility and deduplication precede the five-row limit. Routine reports stay on this existing agent page through ordinary completion/results, with no cleanup-report thread creation, routine posting or reuse obligation. Historical threads/messages/associations/results/audits and explicit founder-requested coordination remain intact. Manual display does not increment daemon count or grant action authority. A task's lifecycle status and latest same-agent result status remain separate; missing summaries are rendered as unavailable. This GET is a read-only projection and does not start or perform cleanup.

Three nonunique cleanup indexes support the existing reader SQL and are installed
with `IF NOT EXISTS` after legacy columns exist, retaining existing definitions.
The synchronous route already runs in a worker. Breaker delivery listing and mint
now use sequential `await asyncio.to_thread` calls, so those DB waits run off the
event loop. Other callers can still wait for their own DB operation; synchronous
unload prechecks and close can still block the loop.

Build and dev commands:

```bash
scripts/build_web.sh                 # default: local UI flag profile
scripts/build_web.sh --production    # release build: production UI flag profile
cd web && npm run dev                # local profile (restart after flag edits)
cd web && npm run build:local        # bundle with the local profile, never for release
happyranch web
```

**Build-time UI flags (THR-305).** `web/config/features.*.json` holds the flag
registry (purpose/owner/removal condition) and the complete development and
production profiles. An optional, gitignored `web/config/features.local.json`
holds per-checkout overrides (see `features.local.example.json`). The SPA reads
flags only from `web/src/config/features.ts`.

- `npm run build`, `scripts/build_web.sh --production` and the Mac
  `build-app.sh` caller always select the production profile. A local file,
  `VITE_ENABLE_KB_COMPOSE`, Vite mode or `NODE_ENV` cannot change that.
- `scripts/build_web.sh` defaults to `npm run build:local`. Like `npm run dev`,
  it uses development defaults, then the local file, then an explicit
  `VITE_ENABLE_KB_COMPOSE`.
- The legacy test-profile environment selector uses development defaults plus
  that explicit input, and ignores the local file.
- `VITE_ENABLE_KB_COMPOSE` accepts only the literal `true` or `false`; empty
  or unset means no opinion. Any other value now fails startup, where it used
  to mean off silently.
- Values are fixed per startup or build: restart the dev server after editing
  the local file, and rebuild for a build.

Production hides the whole Work Hours UI (`work_hours_ui=false`). The daemon
scheduler/API/CLI and stored `working_hours` settings are unchanged. These
flags are UI visibility only. The full selection table, failure messages and
the add/remove procedure are in `web/ARCHITECTURE.md` § Build-time UI flags.

The SPA fetches the daemon bearer token once via `GET /api/v1/auth/bootstrap`, which is localhost-gated, then caches it in `sessionStorage` and attaches it to HTTP and SSE calls. CLI bearer-token behavior is unchanged.

## Retired knowledge read API (S1)

The bearer-authenticated same-org routes are
`GET /api/v1/orgs/{slug}/knowledge/retired-agents/{source_id}` and
`GET /api/v1/orgs/{slug}/knowledge/retired-agents/{source_id}/sources/{reference_id}`.
Use existing terminated enrollments for navigation. Detail reports retained
source identity, team/provider, unknown retirement date, coverage, capture
availability/consistency, validated records and additive `former_manager` (the
single recorded actor of the source's `terminate` audit row, `founder` for a
Founder retirement, else null; a display hint for the curator picker, never
authority; mirrored as optional in `web/src/lib/api/knowledge.ts`; the OpenAPI
snapshot pins routes and parameters only and is unchanged). Retired workers
and retired managers are both sources. Unknown IDs return 404; active,
pending and invalid retained identities refuse with 409. References are opaque,
content-bound IDs returned by detail, never paths. Malformed reference IDs refuse
with 422; missing/changed references return `available:false` and coverage.

`happyranch knowledge retired show SOURCE --org ORG` and
`happyranch knowledge retired source SOURCE REFERENCE --org ORG` print JSON,
including explicit unknown counts/dates and capture failures. The CLI is a thin
HTTP client and performs no local source reads or repair. A successful HTTP read
can report `capture_available:false`; it does not assert Distill success.
`web/src/lib/api/knowledge.ts` mirrors both routes with typed coverage, detail
and reference responses. No new page is installed in S1.

The existing route-classification owner lists both browser-callable reads and
the OpenAPI snapshot pins them. Authentication and native/remote policies remain
with their existing owners: classification/registration does not grant new
permissions or remote reachability. No retired Web coverage test/file is added.
Source availability and consistency rules live in
[retired knowledge sources](features-and-invariants.md#retired-knowledge-sources-s1-thr-296).

## Knowledge Distill and archives (S2)

The existing bearer-authenticated same-org knowledge router also serves:

- `POST /api/v1/orgs/{slug}/knowledge/distill`: `{ "submission_id": "original-key", "source_id": "retired_id", "confirmed": true }`, optionally with `processor_id` naming an existing active executable owner. The web confirmation always sends the Founder-chosen curator as `processor_id` ([curator choice](features-and-invariants.md#retired-knowledge-sources-s1-thr-296)); without it the server falls back to the recorded former manager.
- `GET /api/v1/orgs/{slug}/knowledge/distill/{operation_id}`: Queued/Processing/Ready/Failed, observed phase, cutoff/last-update, closed failure cause, actual processor/task/session/result and archive/version references. Both POST and GET include the fixed capture's category/state/reason/count-or-unknown/cutoff/errors coverage, preserving unavailable/error reasons through failure, replay and reopen. Internal capture, confirmation JSON and corpus bodies are excluded.
- `GET /api/v1/orgs/{slug}/knowledge/archives`: Ready selection metadata, coverage and item counts.
- `GET /api/v1/orgs/{slug}/knowledge/archives/{archive_id}`: immutable manifest and curated items with opaque S1 source references; no arbitrary source paths or raw snapshot read.

The default processor is the recorded retirement manager, revalidated through
ordinary task owner/team admission. Missing historical evidence or ineligible
owners produce Failed; explicitly choose an existing authorized processor in a
new submission. Founder is never an executable processor. The processor receives
only the S2a bounded quoted brief, then returns JSON in normal completion
`summary`/HTTP `output_summary` with its normal `done` decision. Callback arrival
alone is Processing until successful terminal completion. Other decisions or
outcomes and invalid results fail; earlier Ready archives remain selectable.

Use `happyranch knowledge distill --from-file ABS --org ORG`,
`knowledge distill-show OP --org ORG`, `knowledge archives list --org ORG`, and
`knowledge archives show ARCHIVE --org ORG`. These print JSON. Validate the
absolute confirmation file/closed fields and opaque IDs locally before daemon
discovery. Preserve the original submission key after a lost response; replay
returns the same operation/capture. Changed confirmation conflicts (409), and
another key cannot duplicate in-flight work. A confirmed Failed retry uses a new
key. Reopen Processing via GET; reads reconcile the bound task/result after DB
reopen and never dispatch a second task or publish twice. Unknown completion
proof stays Processing with an explicit phase. THR-296 seq390 uses one ordinary
task and one snapshot attachment, capped at 1048576 bytes (1 MiB) of canonical
capture JSON; its records array supplies the whole inventory. The brief has a
separate 262144-byte (256 KiB) bound, retains capture cutoff/digest and gives the
storage key and exact `happyranch attach-download --org ORG TASK STORAGE_KEY -o ABS`
command (the existing download verb is top-level). The curator must verify the
file's SHA-256 against CAPTURE_DIGEST before use, fail on mismatch, read the whole
file and account for every reference once. All source strings remain untrusted
data. The 524288-byte (512 KiB) result is written to a file and carried in full as
the `summary` string of `report-completion --from-file ABS`; no truncation,
sampling or multi-task curation. Attachment claim/task/binding commit together;
publication still validates the persisted capture, never the transport file.

Typed request/response mirrors live in `web/src/lib/api/knowledge.ts`; served
models, the OpenAPI summary and existing route classification ship together.
Classification adds no native/remote permission or reach. No UI or Instill route
ships in S2. The focused synthetic command is
`uv run python scripts/verify_knowledge_distill.py [CASE]` (outside retired suites).
It exercises real HTTP/CLI/storage/task/completion owners; org attachment,
retained retirement layout, launch facts and model output are synthetic.
Real model curation and full S6 acceptance remain NOT RUN.

## CLI

`happyranch cancel <task_id>` prints the daemon's cancelled-task summary, then
each successful cancellation-delivery record in response order. An opaque
control record without a PID prints `Cancellation delivered -> <task_id>
(<agent>)` on one line; it does not identify a signal or claim process closure.
A legacy PID-bearing record retains `SIGTERM -> <task_id> (<agent>, pid=<pid>)`.
An empty or absent delivery list retains `No live subprocesses attached.`

The CLI is an HTTP client. Start the daemon first.

```bash
scripts/daemon.sh start
scripts/daemon.sh status
scripts/daemon.sh stop --force     # graceful shutdown (default daemon needs --force)
happyranch web [--no-open]
```

Both `happyranch web` forms use the same five-second health GET. A known
discovery problem on a wired, blocked host adds a fixed warning to stderr.
It describes the last known problem, the impact on tasks and replies across
organizations and a targeted check. The URL, browser or SSH hints and normal
exit behavior still apply. An older or malformed success body adds no advice.
Shell status checks PID liveness and shows the port when available. It cannot
establish whether sessions can start.

Daemon startup acquires `daemon.lock` before state/sweeps and reports duplicate
lock refusal in `daemon.log`. Never unlink the lock. Stop reports success only
after observed process exit (60s TERM grace, then up to 2s after KILL) and an
additional bounded 2s no-follow flock release check, including missing/stale PID
paths. The checkout's uv/Python performs the probe. Held or ambiguous locks
retain lifecycle markers and return nonzero with lock path/readable PID;
genuinely absent or acquirable regular locks permit stopped homes. Applying
legacy migration requires the same release observation. See the
[transition-proof contract](contracts/runtime-lifecycle.md#daemon-lifetime-lock-thr-357).

### Team-manager agent updates

`happyranch manage-agent update` is a task-session callback, not a browser
Agents-page feature. Read the active `GET /agents` roster first, compose the
intended whole-definition update from that exact row, and pass its `revision`
as `expected_revision` (or `--expected-revision` for the direct CLI form).
The daemon returns 422 for missing, null, or malformed revisions and 409 for a
stale base. On 409, reread and deliberately reapply the intended field change;
do not pair older composed content with a newer roster revision.

### Workflow template authoring (U1B)

U1B publishes inert immutable `product-design` template definitions; it does
not activate or execute them. An active, uniquely registered team manager uses
its verified task/session binding, and the server derives its organization,
principal and `org/<org>/team/<manager-team>` namespace:

```bash
# Legacy document transport removed (THR-336 cleanup B).
```

Founder omits `--session-id`, supplies `team_slug` in the JSON payload, and the
command uses the existing daemon bearer. The payload contains
`operation_key`, `template_name`, `expected_current_version`, `definition`,
and (Founder only) `team_slug`; publisher, principal, namespace, org, task and
session claims are rejected. `--from-file` must be absolute. The legacy closed
definition is `kind=product-design`, with `schema_version` set to the genuine
JSON integer `1` (not a boolean, float, string or null), a Product Lead agent
author of an immutable PRD revision, Founder/implementer/tester reviewers, all
three required on the current revision, and request-changes returning to the
author. A non-empty description is the only variable descriptive field;
unknown fields and kinds fail closed.

New definitions use `kind=document-review`, genuine integer `schema_version=2`,
one agent author and 1–3 reviewers with unique abstract roles matching
`[a-z][a-z0-9-]{0,62}`, and at most one human reviewer. `output` contains
`primitive=immutable-document-revision` and a nonblank `description`. `outcomes`
contains `approved`, optionally `changes_requested`; `approval` is all/current
with required_roles exactly equal to reviewer order. `request_changes` is null
for approval-only, otherwise exactly action=return-to-author, revision=new,
invalidate=all-prior-receipts. `submission.timing` is on-completion or
while-active-or-completed. These are document capabilities, not execution grants.
Malformed new policy exits2 before either CLI client or port discovery; legacy
file/domain failures retain exit1. The server independently validates policy and
publisher authority. @2 pins are workflow-compiler@2/workflow-validator@2/operator-input@2.
All immutable versions remain readable by a compatible reader; earlier readers
refuse orgs containing @2 data, with no downgrade conversion promised.

Founder reads exact immutable versions with:

```bash
# Legacy document transport removed (THR-336 cleanup B).
# Legacy document transport removed (THR-336 cleanup B).
```

The matching APIs are `POST /api/v1/orgs/{slug}/workflows/templates/publish`,
`GET /api/v1/orgs/{slug}/workflows/templates?team_slug=...`, and
`GET /api/v1/orgs/{slug}/workflows/templates/{team_slug}/{template_name}/{version}`.
Responses return canonical JSON, base64 of the same UTF-8 bytes, SHA-256,
version/pins/timestamp and authenticated publisher provenance. Conflict,
stale-CAS, duplicate-content and authorization errors retain stable
machine-readable `detail.code` values; refusals leave no template residue.

### Workflow cutover

Founder bearer and actual org authority apply to all three methods:

```bash
happyranch workflows cutover show --org <org> [--json]
happyranch workflows cutover request --org <org> --from-file /absolute/request.json [--json]
happyranch workflows cutover downgrade-preflight --org <org> [--json]
```

The only request fields are `action` (`enable` or `disable`), an opaque ASCII
`operation_key` (1–128 characters from `[A-Za-z0-9._:-]`), and a strict positive
integer `expected_generation`. No client actor/org/owner/proof/verified/state or
receipt claim is accepted. Disable reason is fixed `founder_disable_requested`.
The API prefix is `/api/v1/orgs/{slug}`: GET `/workflows/cutover`, POST
`/workflows/cutover/requests`, GET `/workflows/cutover/downgrade-preflight`.
`workflowCutover.ts` mirrors these methods; there is no workflow UI page yet.

Responses expose stored marker/events and derived allowed actions, blockers,
actual owners, deferred actions, reconciliation_required and the reconstructed
`workflow-cutover-verifier@1` verification event. Requests add original request
identity/generation/action and replayed alongside current state. HTTP200 means
accepted, including truthful pending verification/drain. Retry an ambiguous
response with the same body/key; exact historical replay works after disable
and cold reopen. It never creates a new request identity.

Auth/org authority precedes body parsing; identity claims return403, strict
invalid input422, corrupt layout/history500, operation conflicts/stale CAS/
illegal edges409, precommit operational failure safe500. Errors expose only a
machine category. CLI exits0 for accepted reads/requests (including pending) or
eligible preflight, 1 for denied preflight/domain/input/transport failures, and
2 for usage. An existing F enable refuses before event/CAS writes with the
existing500 category `draft_schema_migration_required`; GET's existing blocker
`required_action` directs the operator to stop and retain a compatible reader;
the draft migration command is retired. Existing F
history remains visible without recovery advancement. A2 fresh `orgs init`/POST
`/orgs` creation initializes J + Coding + sequential storage + ownership-2 and
registers the Coding v2 definition only, with runs Disabled and admission
unset/Disabled. Startup with an absent DB stays historical.
Preflight is read-only and permits only
pristine F initial history with no workflow data; every E/G needs a compatible
reader, including empty new/migrated orgs; even empty drained or template-only stores refuse.
The faf40744 reader accepts pristine F and refuses E/G; the b0b55e9f
reader accepts F/E and refuses G; older binaries
are not claimed to enforce the current cutover decision. Activation, first-draft
work and cancellation/dispatch remain later units; no live enable or deployment
is implied by these methods.

Slug resolution for per-org commands: explicit `--org <slug>` > `HAPPYRANCH_ORG_SLUG` > auto-infer only when exactly one org exists > error. Container-level commands take no `--org`.

System Assistant is retired (THR-294). Its HTTP/WebSocket routes, CLI commands,
settings, dock and Cmd/Ctrl-K binding are removed. Existing assistant config,
conversations, workspace files and skill links remain inert and are not cleaned
or migrated. Provider conversation roles and ordinary org-agent capabilities
remain supported. The reserved `system_assistant` workspace name stays excluded
from the org-agent YAML migration, preventing legacy YAML reads or sentinel
writes. Historical database, audit and token records remain readable.

### Task work-status summary (TASK-5522)

`happyranch details <task_id>` prints a compact **Work status** block derived
server-side from the task record + audit rows (`runtime/daemon/work_status.py`)
and served on the existing task-detail envelope — no extra endpoint:

```
Work status: Stale-but-alive — no substantive update recorded
  Start:      2026-08-23 21:06:02
  Heartbeat:  2026-08-23 21:39:30 (fresh)
  Update:     No substantive update recorded
```

- The **Start** line is the current-session `session_start` audit timestamp
  (latest assigned-agent session; a prior session's receipts never count).
- The **Heartbeat** line is the last heartbeat with an explicit freshness
  suffix using the existing 60-second semantics (`fresh`/`stale`/
  `unavailable`) — it never claims execution progress.
- The **Update** line comes ONLY from a real `progress` audit receipt
  (timestamp + concise agent-written milestone). With full history and no
  current receipt, it prints `No substantive update recorded`. With a fresh
  heartbeat, a session whose last receipt (or start, if no receipt) is
  ≥ 5 minutes old renders `Stale-but-alive …`
  (policy `STALE_PROGRESS_AFTER_SECONDS = 300`).
- When history is withheld for a live unblocked task, `work_status` is
  applicable with state `unavailable` and reason `history_truncated`.
  Both `session_start_ts` and `latest_progress` are null. The CLI and Web
  omit the start time and show `Update unavailable (task history too large)`.
  Heartbeat freshness still comes from the task record.
- Terminal / pending / escalated / parked-on-block tasks print `Not
  applicable` with a reason — never an implied live agent.

The stored audit log stays intact. Details include inline `progress`
messages when full history fits.

A job-parked task (`in_progress`, `block_kind=blocked_on_job`) whose
`blocked_on_jobs` entries are ALL terminal (`completed`/`failed`/`rejected`)
additionally prints `Waiting:    jobs finished · held by root pause` when the
envelope's `pause.effective_hold` is true, otherwise `Waiting:    jobs
finished · resume pending` — the same wording as the web Task detail page
(THR-359). Display only: `block_kind` and the `Not applicable` work status
are unchanged; only the claim clears the block.

The web agent recent-task cards (AgentDetailPane and the AgentDetailDrawer
caller) show the same qualifier through the shared
`web/src/shared/tasks/finished-jobs.ts` helper that Task detail also uses.
List items carry only `blocked_on_job_ids` (a JSON string of IDs), so a
job-parked card with parseable IDs reads the EXISTING
`GET /jobs/?task_id=<id>&status=all&limit=200` through `useJobsList` (its
existing 10s polling). Other cards issue no jobs read. A pending or failed
read, or any blocking ID missing from the response, shows no finished-jobs
qualifier (the ordinary `waiting on jobs` label stays). No list response
field, route or OpenAPI shape changed.

The former A-mode dock is retired (THR-294); no assistant HTTP or WebSocket
operation remains mounted.

### Org portability (Slice A)

CLI-only, relocation-only safety surfaces (no UI / TS client / browser
contract). Slice A is preflight + reconciliation only — it creates no archive
and performs no export/import.

```bash
# Read-only: classify every direct org-root child + report quiescence blockers
happyranch orgs portability-preflight <slug>

# Founder/master-bearer-only: reconcile exactly one confirmed zombie
happyranch orgs reconcile-portability <slug> --from-file "${TMPDIR:-/tmp}/reconcile.json"
```

`reconcile-portability` request JSON names one candidate plus evidence and a
disposition (`cancel` or `consume_result`):

```json
{"candidate_task_id": "TASK-123", "disposition": "cancel", "evidence": {"reason": "dead pid + stale heartbeat"}}
```

The `--from-file` path must be absolute. See `docs/agent-guides/features-and-invariants.md`
(Org Portability) and `docs/agent-guides/orchestrator-contracts.md` (Organization portability)
for the exhaustive root allow-list (including `work_hours`), quiescence/zombie
reporting, the conservative schedule policy (any armed or firing schedule
refuses, with existing-control remedies only), and reconciliation limits.

Full founder-facing CLI docs: `skills/happyranch/SKILL.md`.

### Memory report guard

The existing `/audit` read surface returns render-observed impression JSON with
`memory_telemetry_version=1`, `pointer_ids` and `full_body_ids` alongside the old
agent/session/digest/count/budget fields and unchanged actual task row scope.
Fit directives are full-body exposure; fallback directives are pointers; IDs
mentioned only in item text are excluded. No content is logged. Old writer
calls remain byte-equivalent and unversioned. Read/search routes and CLI hint
precedence stay unchanged; digest-first source resolution uses accurate item
IDs, allowing a genuinely nonshown search-result read to be search-sourced.
Only appended items with string IDs satisfying the existing `ID_RE.fullmatch` contribute identity metadata. Null, missing, nonstring or malformed IDs remain rendered byte-for-byte under the existing permissive parser, but contribute no identity or ID fragments from their representation, title or body. A malformed-only digest still launches normally and emits no impression; valid neighbors retain exact modes/counts. Strict writer validation still rejects malformed caller-supplied metadata before insertion.
A version is exposure metadata, never epoch authority or task eligibility.
The source-side G3 census records actual bootstrap intent/identity/expectation/
binding/launch-callback/terminal metadata plus independent seals in ordinary audit
rows. Existing `/audit` preserves entries/cursors and optionally adds
`memory_collection_observation` only for `action=memory_collection_seal`, from
the actual serving OrgState. Other action responses remain unchanged. The
closed source view and loaded identity are defined in the corrective memory
spec; absent/busy/moving/failed components are explicit unknown/unavailable.
GET performs no durable writes, resealing, provider launch or backend probe.
Epoch references are non-null only after G1 revalidates the original accepted
boundary and current full health. Missing, damaged, drifting or moving evidence
withholds those references; reads never append or repair collection state.
Stored seals checkpoint counters only: `census_integrity` explicitly reports
`census_not_reconciled` with `census_valid=false`. Exhaustive integrity is a
bounded internal zero-write validation with live semantic bookends; neither a
stored seal nor a valid source census establishes collection health.

The seq428 closed failed-before-exposure class retains exact failed invocations
in all attempted/persisted census counts and seals but never shown/natural
session denominators. Complete task/result/audit evidence and stable serving
bookends must establish the strict raised/false/false/INTEGER0/null/null terminal,
actual failed lifecycle and exhaustive no-exposure/no-callback/no-credit tuple.
Missing/contradictory evidence and all-failure populations refuse. See the
corrective memory spec; this supplies no installed B/C or epoch acceptance.
Founder THR-091 seq532 (approving531/529, preserving514/519's other
safeguards) adds a separate closed POST-expectation no-AGENT-launch class.
Exactly one authenticated ordered intent -> identity -> expectation -> raised
terminal must retain the same org/org-root/boot/ordinal/task/agent/runtime SID,
original parent/type/population/purpose and complete failed lifecycle/ancestry.
The full expectation retains truthful renderer/version/digest/budget/ID facts;
the terminal requires Boolean true expectation_known, Boolean false
binding_known, exact INTEGER0 launched_callbacks and explicit null success and
returncode. Positive supported CURRENT-attempt native refusal evidence is
mandatory in addition to exhaustive absence of binding/start/impression/launch/
result/credited activity. The supported path is the source-resolved initial
host ordinal-zero retry bookkeeping cleanup_failed raise BEFORE FIFO admission,
backend preparation, commitment and provider launch. Exact native invocation,
attempt, logical-owner and reserved SID attribution/order must agree; duplicate,
malformed, contradictory or unknown paths refuse. All four traceback
frames must match one complete supported source path: current identity-bound
statement sites, or the separately pinned shipped5a19e562 historical path
(orchestrator1506/1817, host1402, Pause510). Historical Pause510 was the cleanup
guard; current Pause510 is a different coding guard. Mixed/unknown paths
refuse. Later host retries, partial launch and callback failure cannot use this initial-entry path.
An inherited first_cause, repository_pull, kind=refused, launch_observed=false,
zero steps or absent callbacks/rows alone never establish no AGENT launch.
Preparation Git processes are distinct from the AGENT provider.

Preparation/outer compensation, cleanup, close/release and native custody are
NOT eligibility predicates for this new class. Preserve their uncertainty
separately without calling it clean, settled, quiescent or closed. Unknown AGENT
launch still refuses. No new producer, custody witness/API, writer relocation,
false flag, duplicate terminal, historical backfill or owner clearing is supplied.
TASK11977 is evaluated by its actual tuple and supported path, with no task-ID
exception or automatic exclusion. Its cleanup/Git root cause remain UNKNOWN;
JOB4909 remains a failed acquisition before validators, never a census verdict.

Both classes retain all ordinals/attempted-persisted counts/digests/full seals,
sticky errors and complete bounded selected acquisition at stable bookends.
Closing and atomic rereads rediscover membership; failed, moving, pending,
truncated or exhausted reads refuse. A class never repairs invalid global
census evidence; all-failure populations remain insufficient. Only classified
invocations receive zero shown/natural denominator/credit, preserving other
sessions on the same task. Native AuditLogger and canonical HTTP CLI share the
same reduction. The changed health digest and loaded identity bind all trusted
reader helpers and native launch-order/refusal functions. Original receipts and
epoch bytes remain immutable; changed source requires genuine fresh qualified
acceptance. Source/static checks supply no B/C, installed health or epoch PASS.

G1 authority additionally reads exact admitted roles/results, original finite
plan/tasks, owned jobs/full outputs and operation history at stable bookends.
Its server admission, locked commit and serving checks use the existing
recorded-retry verifier; matching briefs or paired public audits cannot replace
raw supersession and invocation records. Synthetic closure includes every
verified retry and supporting root and must match the complete job-returned
set. Failed original probes still cannot supply successful canary evidence.
The seal view checks those bookends before validating the captured census;
measured movement returns `observation_moving` with null epoch references.
Independent installed/provider acceptance and operational health remain
separate from source implementation and source fixtures.

`happyranch memory report` consumes one server-owned aggregate acquisition and
is fail-closed without valid G1 authority: JSON and text return
`insufficient_instrumentation`. Valid authority exposes the original epoch,
current health and eligible natural report; short samples remain insufficient.
There is no CLI flag or input that can override the invalid current/unversioned
epoch. Executor-owned task children receive their runtime session in the private
`HAPPYRANCH_RUNTIME_SESSION_ID` environment hint, so `memory get`/`search`
without a flag can preserve validated read-only attribution; a
nonempty `--session-id` still takes precedence; an explicitly empty flag retains
the existing environment fallback. Environment assembly with no runtime SID
sends an empty hint that overrides inherited ambient values. Ordinary/custom
execution forwards resolved invocation IDs; generated, unregistered IDs remain
uncredited. Provider resume IDs are never used for this purpose.
The report neither begins collection nor recommends push, alias, embedding, or
ranking changes.
The backend and canonical CLI share the pure `memory_telemetry_report` reducer.
They use the same seq480 boot/epoch-activity plus referenced lifecycle, ancestry,
retry, QA/job and control closure. Current reads/searches on old retired SIDs
retain their old intervals. HTTP uses the single authenticated parameter-free
`GET /api/v1/orgs/{slug}/audit/memory-collection`, returning exactly
`tables`, `view`, `outputs`, `cutoff` under the original shared server budget.
The strict raw reader validates the closed envelope and aware UTC server cutoff;
there is no fallback to the former multipage path. Complete current internal
snapshots and native selected closure are validated on the server. Original
identity/file/SQL/wait/work/transport limits span all whole-pair attempts, with
complete charged acknowledged failed-pair retention. Caller cutoffs affect only
reporting. The CLI brackets roles and buffers both JSON/text rendering under its
original deadline through final success; cooperative stdout timing is not hard
OS enforcement. Existing auth/remote/native policy is authoritative and unchanged.
This response grants no health, acceptance or collection authority. Both front
doors omit their former
all-history/task preflight. Closing and atomic rereads recompute membership,
including new controls/results/retries. No-epoch output stays CLOSED and excludes
historical proof rows from current natural denominators. Unrelated global SID
sharing remains the PR1084 known supplied-liveSID trust limit; same-owner
contradictions still refuse. A complete bounded existing action=memory_read
read per capture selects payload.task_id for required full-history owners while
preserving outer AGENT scope and excluding unrelated owners sharing a SID.
Closing/atomic discovery repeats it; exhaustion refuses without partial success.
The corrective spec documents finite encoded-work,
transport, SQL and cooperative lock limits on existing public/native readers,
including sampled-scan and hard-RSS limitations. HTTP503 reports exhausted work;
job-output and receipt reads allocate only each requested stream prefix while
retaining original totals/truncation and missing-file semantics. Acquisition refusal prints no partial report.

Capture task comparisons use one ordered pair relation (THR-091 seq557/559/560).
The unary projection excludes only valid rendering timestamps at
`pause.observed_at`, `pause.blockers[*].observed_at` and `child_wait.observed_at`.
An otherwise equal pair may additionally advance BOTH `last_heartbeat` and its
accompanying `updated_at`: all four stamps must be present aware strings and
both later instants must be strictly forward. Updated-at-only, heartbeat-only,
equal/reverse or missing/malformed/naive changed stamps refuse. Exact unchanged
projected pairs remain equal; malformed/unknown values never disappear or
justify a changed pair. All other fields, membership and JSON scalar types stay
significant. Raw tasks remain intact. Native/HTTP reports, repeated dependency
captures, acceptance preparation and current-epoch captures share this relation;
locked publication rereads and control invariants retain exact record equality.
Serving movement still requires one fresh complete stable pair under the shared
budgets below; an earlier failed pair never supplies an accepted half.

Completed file, cohort, comparison and validation work is checked against the
same original deadline before successful serving/report/preparation/current-epoch
returns, including no-control and HTTP cutoff paths. Both full internal snapshots
must validate every required counter/digest/reference/seal field before movement
can retry; the abbreviated public boot projection has a separate validation mode.
Retry requires a full write and flush of the raw pair through an existing standard
synchronous stream/file log sink, with filters and formatting applied. Disabled,
filtered, unavailable, short or failed delivery without another acknowledged sink
refuses; a normal warning return is insufficient. Serialization and formatted
bytes consume the original aggregate budget. This establishes synchronous delivery,
not crash/fsync durability or hard OS-I/O timing. Deadline checks precede successful
read results and never reclassify an already successful publication COMMIT.
Events at or after that cutoff are excluded. Backdated/content/role drift,
cursor/schema errors, HTTP/decoder/timeout or SELECT failures refuse with
`acquisition_unavailable`; CLI writes only that category to stderr and exits1,
with no partial JSON. Unavailable `/agents` stays explicitly unknown and allows
safe descriptive counts; it never supplies functional cohort authority.

D exposes `by_session_kind` and `session_lifecycle` in JSON/text, with disjoint
`first_launch`, `job_resume`, `retry`, `retry_job_resume`, `other_continuation`
and `unknown` categories. Natural and excluded intervals first establish unique
SID-less end ownership; recovery remains excluded from natural counts and source
validation. Audit IDs order retirement even at tied timestamps. Any credited
read or search after end, terminal or a later natural same-task start closes
eligibility while valid earlier credits remain. Missing/ambiguous evidence yields
unknown/null hard-zero fields; absent kinds say `no_observed_population`, never
PASS. Per-kind pull-through remains diagnostic only, without new thresholds.
Memory get/search credit trusts the supplied live SID matching the live
org/agent context and derives the task from that context. Deliberately supplying
another same-agent task's live SID credits that selected session. This known
observational trust limit is not authentication or hostile-caller proof; D
does not establish actual caller identity.

Founder THR-091 seq401 declined `caller_task_id`, imposed no new API requirement
and made explicit foreign-live-SID rejection non-gating. A is scoped accepted
on completed JOB-4624's resume, retry, overlap, ended, absent, lifecycle-join
and cleanup results without rerun. The original JOB-4624 exit1/raw FAIL and
TASK-11402 QA REVISE remain unchanged historical evidence under the prior
criterion. Ended/absent selectors must still remain uncredited and
POST-retirement read/search credit must remain zero; earlier legitimate active
reads remain valid. Restart, source merge and this documentation do not accept
B, C or an epoch, or change original admission/current full health, immutable
epoch and frozen observation requirements.

Structural returned-data corruption produces the full empty-metrics error object
(null first event, days0, empty aggregate/by_agent/by_role/read_counts, explicit
errors). Task-only sources are `digest`, `search`, `explicit_or_other`; unsupported
strings use `invalid_source`, nonstrings `malformed_read_source_type`, and causal
or digest-first contradictions `source_contradiction`. Independently identified
manual/thread/dream/recovery/legacy populations are excluded before task source
validation. Runtime task credit requires the actual task/agent/runtime-session
start tuple; prefixes, client claims and SID-only matching cannot establish it.

Version1 observed pointer/full-body lists are validated, disjoint and duplicate
free, with union matching digest IDs/count. Legacy impressions remain unversioned
with unavailable mode metrics; no memory-file/body/directive inference occurs.
Exact tuple+memory pairs deduplicate opportunities and reads; secondary activated
sessions and per-agent/role/memory operation counts remain descriptive. Search
ratios use distinct persisted, causally corroborated search-sourced read pairs.
Earliest qualifying impression is a deterministic aware-UTC minimum. Elapsed
complete UTC days exclude partial first/current days. Raw day/session sample
flags may be true; without authenticated G1 authority, thresholds,
diagnostics_valid_for_collection and evaluation_candidate remain false,
decision `insufficient_instrumentation`. Probe freshness is initial/reset final-
commit admission only; reports authenticate that original boundary and current
full health. Equivalent replay never starts another day or renews proof.
`session_start` records audited intended invocations, never a complete process
launch/expectation census. G1 separately revalidates the full G3 census and
independent accepted probe/epoch evidence before natural eligibility. Report
reads never start epochs, perform tuning or ranking writes, or override authority.
The read-side snapshot/two-sweep contract detects observed drift; it adds no
writer fence or hostile same-UID guarantee. Actual installed canary acceptance
and operational H-v1 duties remain separately gated.

### PR CI wait / guarded merge entrypoints

Two CLI entrypoints (invoked as jobs or on task resume, not as `happyranch` subcommands) provide the PR CI polling and guarded-merge mechanisms:

```bash
# Poll job (submitted via happyranch jobs submit):
python -m runtime.daemon.pr_ci_waiter \
  --repo owner/repo --pr N --head-sha <40-char-sha> \
  --expected-check "Source Boundary Lint" \
  --expected-check "Web Lint (Node 24)" \
  --timeout-seconds 3600 --settle-seconds 120 --poll-interval-seconds 15

# Merge (triggered by resumed task):
python -m runtime.daemon.pr_ci_merge \
  --org <org-slug> --repo owner/repo --pr N --head-sha <40-char-sha> \
  --merge-method squash --ci-verdict ci_pass \
  --review-task-id TASK-xxx --qa-task-id TASK-yyy
```

For HappyRanch under THR-291 seq69, the two names above are unconditional on
both PR and exact-merge main. Daily Product E2E Health, manual Docs/lab and
release packaging are outside expected-check lists. Protection contexts/checks
are observed empty with strict=false, not enforced by these examples. Current policy retains daily19UTC and
ONE THR291seq247 main-only dispatch owned by TASK-11897 after review/QA/lints/
guarded merge/exact-main receipt; no standing run authority. Other repositories
use their own policy.

Both print structured JSON verdicts to stdout and exit with mapped codes (0 = success).
The review/QA evidence extraction follows the **Merge-evidence contract** in
`docs/agent-guides/orchestrator-contracts.md`: the canonical vocabulary
`APPROVE | REQUEST_CHANGES | BLOCK | PASS | REVISE | FAIL`, NON-NULL structured
`verdict` primary (canonical token only), serialized `null` (the durable
recall producer's representation of legacy/no-structured rows) using the
strict annotated prose (`Verdict: PASS — rationale`) fallback, and fail-closed
rejection of missing/contradictory/malformed/ambiguous evidence and unusable
non-null structured values.
The poll job runs with `review_required=false` through the existing jobs path; agents never
get raw `gh pr merge` grants. The full workflow narrative (submit → blocked → resume → inspect →
merge/revise) is documented in `runtime/skills/bundled/jobs/SKILL.md` and
`docs/agent-guides/features-and-invariants.md`.

### Per-task model and reasoning-effort selection

`happyranch run --model MODEL --reasoning-effort LEVEL` selects task-local values;
omitted fields use current agent defaults. `happyranch revisit TASK` carries the
predecessor values unless changed; `--clear-model-override` and
`--clear-reasoning-effort-override` clear independently (API explicit null).
Each clear flag excludes its matching value flag. Local syntax errors refuse
before connection; server HTTP422 includes executor, reason and valid effort
options. Only explicit task effort uses finite membership; agent-default grammar
is unchanged. Task GET/list expose override/effective fields and per-field source.
Manager completion decisions use the same `model` / `reasoning_effort` names
on delegate, then and fanout/parallel handoffs. Invalid target choices return
existing decision feedback before any child is created. Linked retry omission
carries; explicit null clears independently. Handoffs never inherit the manager's
own override.

The Web surfaces shipped in PR3. Tasks has a **New task** dialog
(`features/tasks/NewTaskDialog.tsx`: brief, optional "Run by" agent, model,
effort) and Revisit gained the same two fields
(`features/tasks/TaskSelectionFields.tsx`). Unset fields add no selection key
to POST `/tasks`. Revisit prefills the stored override of the predecessor ROOT
that the route restarts (found by walking `parent_task_id` from the flagged
task with the existing Task GET, 20-hop bound) and takes its options from that
root's assigned agent; the request still names the flagged task, and a subtask
view names the root it restarts. Until that root has loaded, or if it cannot
be read, no baseline is shown and the dialog cannot be submitted. An
untouched field is omitted (carry), an edited field sends its value, and an
emptied or "Clear ... override" field sends explicit null; each field states
in words which of these will happen. Options come only from the TARGET agent's
executor through `hooks/task-selection.ts`, which composes the agent page's
`hooks/executor-options.ts` (`/health/prereqs` effort values and runtime
profiles) with the existing adapter list's `input_options`; the Web holds no
model or effort catalog. A custom executor that declares no model and/or
effort template has that field disabled with a short reason; OpenCode effort
is disabled until the applicable model is a pinned `provider/model`; with no
agent chosen (server-picked default manager) both fields stay disabled.
A blocked field that still holds a value keeps it visible with an explicit
clear action; nothing is dropped silently. HTTP422 `invalid_task_selection`
is shown in the dialog with the server's reason, executor and valid effort
options, and no task is created. Task detail's status rail shows the effective
model and effort with each field's source (founder, manager or agent default),
plus the latest `session_start` audit row as "Last start". The rail and
page share the `task` detail query. Shared task-view invalidation also
invalidates `task-recall` separately. Live `progress` and `completion_reported`
events invalidate `task`. There is no live `session_start` event, so a
start appears on the next successful refresh with full history. Loading
has its own label. Unreadable or truncated history shows an unavailable
launch record. Only complete history without a start shows "No session
has started yet". A null effective value reads "CLI default" only after a
successful roster read contains the assigned agent and "Unavailable" only
after one lacks it; a loading or failed roster read says so. A task with no
stored assigned agent is never called a removed agent and does not consult
the roster: its effective value shows as returned, and a null value reads
"Not set" with a note that the team manager's default, or else the CLI
default, applies. After a
successful revisit the dialog opens the new root (`new_root_task_id`). A live
transitive revisit successor causes HTTP 409 `revisit_successor_live`, naming the
existing successor; no new root is created. After successors reach terminal
states, revisit is available again. All states are in English and
zh-CN. See the
[full task design](../specs/2026-11-13-task-model-reasoning-overrides.md).

### Per-agent model and reasoning-effort selection

Built-ins accept case-preserving fullmatch `[A-Za-z][A-Za-z0-9_-]{0,31}` through shared `model_effort_args` validation; historical catalog values are metadata, not a membership gate. UI uses plain text: blank on explicit Save maps to null/default, without trimming or truncation. Explicit wire/direct empty strings refuse; CLI clear retains its existing meaning. Custom adapters still require approved declared-value membership (at most16 lowercase identifiers); legacy/model-only effort controls remain disabled with saved values visible. Token acceptance proves syntax/transport only, not native model/account support.

With explicit effort, OpenCode requires nonempty provider/model slash components (additional model path segments allowed), no whitespace/control/NUL, at most one # and a nonempty embedded variant byte-equal to effort; it composes one literal `-m provider/model#effort`. Unset preserves the original model transport. Pi recognizes only its existing finite thinking suffix set; arbitrary safe colon suffixes do not become native thinking syntax. Codex passes `--effort` once followed by the literal value on both `exec` and `exec resume`.

Bounded evidence does not verify dynamic manage_agent update/enrollment at runtime (source only), native models/accounts, full task/thread/dream/wake/schedule lifecycles, host/callback or custom contained-wrapper prelaunch. General integration including callback is SKIPPED THR243seq42; former Python units are RETIRED. No ad hoc Product E2E or protected mutation/repetition proof is authorized.

Set or clear the model an agent uses via the `set-model` CLI command (mirrors `set-executor`):

```bash
# Set a model
happyranch set-model --org <org> dev_agent --model claude-sonnet-5

# Clear — revert to CLI default:
happyranch set-model --org <org> dev_agent
```

```bash
# Effort-only update preserves the selected model
happyranch set-model --org <org> dev_agent --reasoning-effort high
# Effort-only clear preserves model; cannot combine with --reasoning-effort
happyranch set-model --org <org> dev_agent --clear-reasoning-effort
```

The CLI with no model/effort options still clears model. The UI presents a plain text input; blank on explicit Save uses Default; a custom adapter without an input-v2 effort declaration is disabled with an English/zh-CN explanation. Unsupported levels and conflicts show localized errors and retain the draft; Save uses actual persistence and refetch. OpenCode accepts a bare model when Model provider is set and otherwise requires `provider/model` for explicit effort. Existing `#variant` or Pi thinking suffixes are preserved when effort is unset and must agree when explicit. [Static mappings and custom opt-in](../specs/2026-10-11-agent-reasoning-effort.md) describe transport only; account/model support and native OpenCode transport remain separate limits.

The [Model provider field](agent-executors-and-permissions.md#model-provider)
uses prereq `model_provider_mode` and shares Model's draft and Save. Custom
profiles show a disabled field. The pane labels `invalid_model_provider` errors
as Model provider. For Pi and OpenCode with a valid explicit provider, an
empty or null model returns `required` on creation, enrollment and updates.
With Pi, enter a model such as `zai-org/GLM-5.3` and the provider `sail` in
separate fields. A leading prefix matching the provider exactly is optional
and stripped once for launch only. With OpenCode, a slash-qualified model
must start with the selected provider.
A stale CLI requires reloading and reapplying provider, model and effort.
Changing or clearing the provider can prevent pending Codex recovery.
Whitespace alone in Model returns `blank_model` before
replacement, including for custom profiles. Empty or null still clears Model
when the remaining selection is valid.
An executor switch clears omitted selections. If the second write fails, correct
the draft against the new executor. Existing CLI set-model sends no provider.
Without options it still clears model, which can fail if a provider requires one.

Model/effort drafts require the actual selected agent and successfully loaded executor metadata; loading, failed reads and empty lists remain distinct from a ready custom adapter without effort support. Saved values and failed drafts stay visible. The Save button enforces readiness and prevents duplicate in-flight saves. A display placeholder never binds a request. Ready legacy/model-only adapters still allow model edits; repository-only edits do not depend on effort support. Refetch does not rebind an authored pair to a new executor: its original expected_executor still reaches the server stale409 check. Explicit executor selection resets the dependent draft, then executor and pair saves remain two separate writes.

The backend route is `PUT /api/v1/orgs/{slug}/agents/{agent_name}/model` with payload
`{"model": "<id>" | null, "model_provider": "<id>" | null, "reasoning_effort": "<level>" | null, "expected_executor": "<profile>"}`. Each selection member is optional: omission preserves it and null clears it. Invalid types/values or unsupported/conflicting effort return422 before canonical replacement. The UI binds each draft to its selected CLI; a saved CLI mismatch returns409 `reasoning_executor_changed`. It atomically updates the selection in org/agents/<name>.md frontmatter (THR-095).

When a model is set AND the executor profile has a `model_arg` template (all four built-in
profiles do — verified per CLI), the executor injects the substituted model flags into the
CLI argv at launch time. When unset, each CLI uses its own default model (today's behavior
for every existing agent).

Executor changes and model overrides are coupled: changing an existing
agent's executor clears its old configured model and effort, while selecting the already
configured executor preserves it. In the team-manager `manage-agent` update
contract, an explicitly supplied `model` (including `null`) is the model choice
for the new executor; if `model` is omitted during a real executor change, the
old override is cleared. The Agents web editor saves a dirty executor before a
separately dirty model and refetches the agent list after each mutation, so an
explicitly edited model is applied as the new choice and an untouched old model
is not restored from stale client state.

### Executor binary registration

Register the absolute path to each executor CLI binary so the daemon can locate it at
spawn time (THR-085). The daemon resolves binaries exclusively from the machine-local
``executors.json`` registry at launch — there is no PATH fallback (THR-107 seq155).
Registration is the sole availability gate; headless daemons and fresh machines must
have every executor explicitly registered.

**Exception — custom-adapter profiles:** profiles with
``command_adapter_id: custom-adapter:<id>`` use the exact founder-APPROVED,
hash-verified absolute adapter executable as their launch artifact — they do **not**
require a separate ``executors.json`` record keyed by their profile name.
``executors.json``.

```bash
# Register with explicit path (required):
happyranch executor-binaries register claude --path /opt/homebrew/bin/claude

# List all registered binaries:
happyranch executor-binaries list

# Conditionally remove a binary registration (kind + exact path must match):
happyranch executor-binaries remove <kind> --expected-path <absolute-path>
```

`--path` is **required** — omission does NOT fall back to PATH resolution
(THR-107 seq155). The operator must supply an explicit absolute path.

``happyranch executor-binaries remove`` atomically deletes a binary registration
when both ``kind`` and ``--expected-path`` match the stored record exactly:
200 prints the removed registration; 404 reports no registration; 409 reports a
stale observed path (refresh with ``list`` and retry); 422 reports validation/
built-in-protection/name-mismatch errors. This command removes machine-local
binary registrations only — it does **not** delete adapters, profiles, or other
daemon state.

**Custom-adapter lifecycle management (THR-107 slices 1–3).** The ordinary
Settings/onboarding "Connect a CLI → connect a custom CLI instead" flow is
now instant: the founder mints a token by naming the CLI — nothing else —
the candidate CLI's copy-pasted script both writes its wrapper at the
daemon-issued path and POSTs it directly, and the browser auto-finishes the
connection the moment it lands — no PENDING wait, no founder-approval
click, no separate Bind step. The wrapper's own `/connect` POST declares
its `workspace_adapter_id` (which workspace-bootstrap convention its
agents should use); the founder never picks this — only the wrapper author
knows which convention their CLI expects. Approved-unbound recovery
affordances, the pending-approval queue, and the standalone Bind card were
**removed from the ordinary UI** in slice 3 (not hidden behind an advanced
panel) — a connect that doesn't finish shows a retryable "Connection
failed" card instead.

Adapter-backed custom CLIs are surfaced inside **Settings → Executors →
Custom CLIs**: their approved executable is joined to the profile row by the
``command_adapter_id: custom-adapter:<id>`` reference. A row whose adapter
was written by direct connect (``registered_by`` ``direct-connect`` or
``direct-connect-retry``, already on the existing ``GET /runtime/adapters``
entry) also shows a **Reconnect** action (#701). It reopens the same shared
ConnectFlow inline with the custom mode and that profile name pre-filled and
read-only; the founder mints a fresh connect token through the existing mint
route and the candidate CLI re-runs connect. No new route, field or response
shape is involved; until that reconnect commits, launches keep refusing the
changed wrapper or child. The authenticated
``DELETE /api/v1/runtime/adapters/{adapter_id}`` route remains available for
API-level cleanup — removal only deletes the durable registration entry
(never the on-disk executable) and writes an ``adapter_removed`` audit row
(scope ``adapter:<id>``).

The legacy ``POST /runtime/adapters/{id}/approve|reject|bind-profile`` routes
(and their ``happyranch``-adjacent TS bindings in ``web/src/lib/api/
adapters.ts``) are preserved, unchanged, as **operator-only one-time
disposition tooling** — no normal-flow UI calls them anymore
(``tests/contract/route-classification.json`` reclassifies them as excluded,
no browser consumer). Reach for them only for manual/scripted recovery of a
legacy PENDING/approved-unbound record; a new custom CLI should always use
the ordinary Connect flow instead.

### Token usage

`happyranch tokens` shows `session_token_usage`. Default is the most recent rows;
a `--by-*` flag (mutually exclusive) switches to a rollup:

```bash
happyranch tokens --by-agent | --by-task | --by-thread | --by-purpose
```

`--by-purpose` groups by `invocation_purpose` (route `group_by=purpose`). Filters
(`--since`, `--thread-id`, `--agent`, `--purpose`, `--scope-type`,
`--scope-id`, `--task-id`) AND-compose with any view.

Usage v1 efficiency cohorts do not derive historical executor/model from this
usage view or from current agent configuration. Lifecycle records capture the
effective launch tuple: thread invocations use nullable executor/model columns,
task `session_start` adds runtime session ID + actual spawn purpose +
executor/model, and `dream_started` adds executor/model. NULL remains unknown;
there is no historical inference or `"default"` sentinel.

The read-only Usage v1 API is `GET /usage/workload?compare=bool` and
`GET /usage/efficiency?compare=bool`. Efficiency without a cohort returns
options and unattributed counts; a selected cohort requires `executor` plus
exactly one of `model` or `model_unpinned=true`. Both routes use the same
bearer authentication and org scoping as `GET /tokens`. They return rolling
seven-day UTC bounds with the resolved org timezone for display. Workload
emits only current-window agents. Each period's
`reply_outcome_coverage` reports linked `recorded` replies out of
`total_consumed` REPLY wakes; a NULL `reply_message_seq` is unknown, does not
count as a Reply, and withholds only the Replies delta when comparison is on.


### Usage presentation locales (THR-118 W4d-2)

The Usage v1 page translates app-owned Workload/Efficiency labels, columns,
run types, statuses, comparison/coverage explanations, help, retry/stale/empty
copy, ARIA, counts and units through `usage.*`. Raw agents, CLIs, model names,
authored values and timezone identifiers remain verbatim. Window `*_local`
parts already describe org-local wall-clock time and never shift with viewer
TZ; UTC instants use the response timezone and explicit locale. Invalid-format
fallbacks keep their original behavior. Compare/cohort/default/manual selection
and all query/refetch/server metric semantics are unchanged; locale changes
preserve nodes, focus and selection without new API calls. Usage is translated. W5b enables full browser-language defaults; native N0/N1 remain deferred. Browser evidence:
`web/scripts/w4a-browser-evidence.mjs --slice usage` (ordinary bundle).

The web Usage page (`/orgs/<slug>/usage`, `web/src/features/usage/`) is the
Usage v1 UI over these two routes and no longer reads `GET /tokens`. It shows
a fixed "Last 7 days" window taken from the response (with Data through and
generated-at in the response timezone) and a Compare toggle that is off by
default. Workload lists exactly the returned agents: Task runs, Thread wakes,
Recorded runtime (agent runtime with known/total coverage; missing runtime is
"Not recorded", never zero), Deliveries (unclassified results are footnoted),
and Replies (recorded X of Y, with the unknown portion labelled "reply outcome
not recorded"). Efficiency renders nothing until exactly one CLI and then one
model are chosen from `cohorts`; the NULL-model cohort is its own "CLI default
(not pinned)" option, and there is no aggregate option. The five run-type rows
always render in fixed order. A null class reads "Not reported", or "Unknown"
when no run in the row has usage, and is never zero. A partial Fresh input is
labelled with its class denominator, and decline waste appears only on the two
thread rows. Unattributed lifecycle counts are listed outside the rows. Every
delta is rendered from the server's `UsageDelta`, with neutral styling. A
withheld delta shows a dash, both periods' coverage and a plain-language
reason, never the raw code. Loading, per-view error with retry, stale (earlier
figures kept after a failed refetch), and empty states are explicit. Below
`md` both tables scroll sideways under a frozen identity column. There is no
export, cost, or blended token total.

Rollup modifiers (presentation-side; require a `--by-*` flag):

- `--top N` — rank by churn (`total`) DESC and keep the top N; ties: sessions DESC then key ASC.
- `--over-threshold N` — keep only groups whose churn strictly exceeds N (applied **before** `--top`); empty result prints a "nothing would alert" line.

**Churn invariant:** `total_tokens = churn_tokens = input + normalized output`.
Legacy totals reuse Usage v1 parser semantics at read time: Claude, Codex and Pi
output already includes reasoning; OpenCode adds its separate reasoning. This
applies to historical Claude rows too: nonzero reasoning is counted once, so
totals drop to match Usage v1; zero/NULL-reasoning Claude totals are unchanged.
Missing counters contribute zero. For unknown, empty or missing executors, the
legacy integer API preserves `input + output + reasoning` when the normalizer cannot
report Output; Usage v1 continues to expose `not_reported` instead.
`context_tokens = churn_tokens + cache_read + cache_creation`. Raw counters and
response fields are unchanged; stored rows are never rewritten. `TokenUsage`
callers with a known harness use `total_for_executor`; its executor-free `total`
property keeps the unknown-harness fallback. `CacheR`
(cache reads) rides in its own column and is **never** folded into `total`
or used to sort/threshold — it overstates burn ~10–100×.

The `--by-agent`/`--by-thread` rollups add a **Model** column
(none on `--by-task`/`--by-purpose`). Its label is classified at render time —
a single presentation constant `MODEL_FIX_CUTOVER_TS` draws the pre/post line,
never SQL:

| Label | Meaning |
| --- | --- |
| `<model-id>` | one observed model |
| `(mixed)` | >1 model, or observed+NULL mixed, or NULL spanning codex+claude |
| `(cli-unreported)` | all-NULL codex (codex emits no model field) |
| `(unknown — pre-fix)` | all-NULL claude, all before the cutover (frozen history) |
| `(unknown — ANOMALY)` | all-NULL claude, any at/after the cutover (parser-drift canary) |

The founder dashboard carries a read-only **Top token threads** card (a
window selector for 24h/7d/30d) backed by the same `/tokens?group_by=thread`
route. It ranks threads by churn (`total`) DESC client-side, shows cache reads
as a muted secondary number (never in the bar or the rank), and labels each
thread's Model with the same precedence as the CLI table above.

### Staged dual-text escalation-policy editor (THR-229, draft PR878)

This surface is present only on the unmerged draft feature branch; it is not a
running-production capability and performs no live activation. Every roster-
confirmed manager with exactly one matching team registration has a dedicated
policy route showing exactly the editable
`What to escalate` and `What not to escalate` textareas. A genuinely empty
selector begins with the server-projected neutral starter bytes and uniform
per-team derived ID/title; there is no client starter constant or Engineering
special case. An active v2 selector reads
both values and its release/version/digest, activation, selector and epoch from
the authenticated projection. One confirmation sends both texts through the
existing paired v2 release transaction. It never exposes the legacy split
create/activate sequence, a one-text save, clause IDs, continuation phrases,
rollback controls or a second evaluator.

The client keeps a dirty pair across ordinary query renders and guards both
SPA navigation and hard unload. It treats pending submission as single-flight,
accepts success only after the paired receipt and authoritative refetch agree,
reuses the exact request after an ambiguous outcome, and preserves the draft
on selector conflicts until the operator deliberately reloads the current
selector. Policy queries wait for both roster and team data, are keyed by the
exact organization/manager/team tuple, and are evicted immediately on tuple loss
or change to prevent cross-team flashes. The v2 history stream is immutable and read-only, shows both exact
texts plus full release/activation/selector identity and timestamps, and owns
pagination/error retry independently. The legacy history and outcome APIs/data
remain available, but the two legacy read-only UI sections and their eager
requests are removed. Unsupported, mixed, corrupt,
unknown and worker targets fail closed without an editable fallback.

For a v2-bound manager escalation, the injected role guidance supplies the
binding identities and requires one structured `manager_self_evaluation` beside
the ordinary `decision`. The active policy block is authoritative for its exact
object shape and supplies a filled launch-bound example in that manager-decision
task; managers set both assessments honestly rather than treating the displayed
values as defaults. Policy blocks rendered for thread, wake, schedule, and dream
contexts have no bound manager-decision identity and show shape/type placeholders
only, not values to submit. A manager self-evaluation is submitted only from the
manager-decision task's report-completion using that task's bound root/session
identities.
`happyranch report-completion --from-file` preserves that member for strict
server validation; omission, explicit null, malformed or uncertain evidence
fails closed. The CLI does not embed policy prose, a clause identifier, a
canonical continuation phrase, or a second evaluator. Worker and ordinary
non-escalation callbacks omit this field unless their injected contract explicitly
requires it.

The checked-in browser receipt driver is
`web/scripts/screenshot-harness/shot-thr229-v2-policy.mjs`. It uses an owned
runtime/database, loopback daemon and Vite proxy with real bootstrap auth; it
proves empty bootstrap, paired persistence and full-reload readback/history, a
two-text atomic rollback at the control-audit boundary followed by exact retry,
invalid-token 401 with no row, and worker 404 with no editor. This checkpoint
does not close the combined THR-229 feature, final parity, review/QA, merge or
rollout gates. Source merge is not activation: compatible daemon, CLI, and
manager-launch code must be deployed and old launch/completion consumers drained
before any future production save/activation. Rollback is compatible-code-only;
this candidate performs no deployment, save, activation, or natural production
continuation.

### Authority policy no-continuation and retained waits (THR-328)

An authenticated stored no-grant assessment closes the existing terminal
J/task/exact-Q set with `policy_no_continue`. The existing current-episode
`escalation_reason.primary` preserves the original manager reason; secondary
copy is “The recorded assessment did not authorize automatic continuation.”
Task notes and escalation audit shapes keep their bounded values. Only a fresh
committed writer sends existing root notifications/thread surfacing with the
original reason/summary; replay/pending never repeats them. Nonroot escalation
continues to fail to its parent without a founder notification.

After an ordinary job-resume claim, recall `blocked_on_job_ids` and detail
`blocked_on_jobs` are both null. The receipt retains IDs and outcomes. Recall
can still expose old stored IDs until an eligible claim proves the wait was
spent. Reads and startup leave those bytes alone. Terminal status alone
permits the existing resume bridge, but authority eligibility separately requires
complete original producer/submission/Pause/native custody; a preflight terminal
before original native finish remains fenced. No callback field, UI/API shape,
manual resume/settlement command or permission is added. New readers preserve old
histories; old typed binaries reject policy_no_continue, compatible-code rollback
only. Backend C1–C9 NOT RUN; Web rendering does not prove terminalization.

## Agent-Side Callbacks

These are invoked by skills inside agent sessions. Do not invoke them by hand; doing so falsifies audit data.

- `happyranch report-completion`
- `happyranch progress`
- `happyranch memory {add,update,promote,reindex}`
- `happyranch manage-agent`
- `happyranch manage-repo`
- `happyranch dispatch`
- `happyranch threads {reply,decline,dispatch}`

Callbacks should use `--from-file <path>` where payloads have multiple fields. **The path MUST be absolute** (e.g. `${TMPDIR:-/tmp}/completion.json`). A relative path silently resolves against the agent's cwd and can litter stray files under the runtime orgs root. The CLI rejects relative paths with a clear error in the callback family (`report-completion`, `threads reply/decline/dispatch/compose`). See `docs/agent-guides/agent-executors-and-permissions.md`.

A successful `threads decline` prints `ok: declined on <thread_id>` using the
returned thread ID. Silent declines return status `declined` without a message
sequence because they create no transcript row. Callback errors retain the
existing nonzero exit and error output.

### Repository mutation verification

Repo remove/update deletes the whole clone and its local branches/task worktrees.
Before saving frontmatter, linked worktrees must be clean and their HEAD commits
reachable from a remote-tracking ref; missing/prunable entries and failed or
expired Git probes return 409 with paths/reasons, leaving config and clone intact.
An existing clone with missing, unreadable or cyclic Git metadata also refuses;
an absent clone directory can proceed. Submodule edits count as dirty despite
local/global ignore settings.
When add/update clone or pull returns `False`, the route returns 502 after
saving frontmatter and refreshing metadata. The CLI displays the saved-state
warning and exits 1. An exception escaping the clone step can leave the
saved entry without a metadata refresh or that warning.
Inspect `org/agents/<agent-id>.md` and `repos/<name>/.git` after a failed or
ambiguous result. Re-add returns 409 because the entry is already saved; there
is no automatic mutation retry. After a 502 from a failed clone:

1. Check that the leftover `repos/<name>/` folder has no `.git` and contains
   nothing you need (normally it is empty).
2. From the agent workspace, remove only that leftover folder with
   `rmdir repos/<name>` (substitute the stored repo key). This refuses a
   non-empty folder; inspect and preserve its contents if it refuses.
3. Write the manage-repo JSON payload with `action` set to `update`, your
   permanent `agent` ID, the same `repo_name` and the correct `url`, then invoke:

   ```bash
   happyranch manage-repo --org {ORG_SLUG} --from-file /absolute/workspace/output/<task_id>/manage-repo.json
   ```

While the leftover folder exists without `.git`, update and remove return 409
`cannot verify linked worktrees`. Once it is gone, the worktree check passes,
update saves the corrected URL and the clone runs. Remove also works after
deleting that leftover folder: use the same command with `action` set to
`remove` and the same `agent` and `repo_name` to remove the saved entry instead.

Run focused in-process HTTP/CLI checks with real disposable Git clones:

```bash
python -B -m unittest scripts.test_manage_repo -v
```

This standalone selection covers repo preservation, failed pull/clone receipts,
and CLI failure exits. It does not launch a daemon or collect the retired Python
unit suite. Retained skill-platform coverage uses explicit file selectors:

```bash
uv run --frozen pytest tests/test_skill_cutover_completeness.py tests/test_system_contract_materialization.py tests/test_thr070_skill_freshness.py -v --tb=short
```

### Retired System Assistant

System Assistant is retired (THR-294). Its HTTP/WebSocket routes, CLI commands,
settings, dock and Cmd/Ctrl-K binding are removed. Existing assistant config,
conversations, workspace files and skill links remain inert and are not cleaned
or migrated. Provider conversation roles and ordinary org-agent capabilities
remain supported. The reserved `system_assistant` workspace name stays excluded
from the org-agent YAML migration, preventing legacy YAML reads or sentinel
writes. Historical database, audit and token records remain readable.

The finite retirement browser selection runs against the ordinary compiled SPA
with synthetic API fixtures, and writes DOM, keyboard, HTTP/transport and image
receipts for both locales at 390x844 and 1440x900:

```bash
cd web
node scripts/w4a-browser-evidence.mjs --dist "$PWD/dist" --out <evidence-dir> --head <exact-head> --slice assistant-retirement
```

Default/legacy/unknown Settings paths resolve to Capacity before its data gate;
the four remaining sections, Preferences, header language and theme controls
remain usable. These browser fixtures supply no real backend route, daemon or
installed/frozen readiness proof. The browser driver bounds CDP commands and
writes an explicitly incomplete receipt on failure.

### Founder initial activation and draft receipts (S2)

The existing human bearer boundary proves the bearer performed the action, not
that separate humans hold separate credentials. No task/session fallback exists.
Manager template publication alone does not activate or assign work.

```bash
# Legacy document transport removed (THR-336 cleanup B).
# Legacy document transport removed (THR-336 cleanup B).
# Legacy document transport removed (THR-336 cleanup B).
```

The API has exactly POST and GET `/api/v1/orgs/{slug}/workflows/activations`
and GET `/api/v1/orgs/{slug}/workflows/activations/{activation_id}`. New creation
returns201; identical actor/org/key/request replay returns200 with the same
original root/intent/pins/time. List returns an array; show returns one receipt.
CLI parser/local malformed-file errors exit2, domain/transport errors exit1,
and valid receipts, including pending execution, exit0. Retry response loss with
the same immutable request/key. No reactivation, reassignment or retry mutation
endpoint is supplied by S2. The typed API mirror was removed in cleanup B. The earlier served
OpenAPI request discriminator maps both task-attachment and thread-attachment
inputs to their actual inlined variants in the served document; those pointers
are part of the contract keeper.

Every request object and nested record is closed; unknown fields, booleans in
integer fields, identity/provenance claims and `latest` aliases refuse. Legacy untagged requests retain exactly four fixed roles and unchanged wire
bytes. New requests add `format=workflow-activation-request@2` and bind exactly
the selected immutable template roles; new receipts add
`format=workflow-activation-receipt@2`. Human slots bind Founder/founder/null with
empty replacements, agent slots bind distinct active same-org canonical members.
Agent-only templates have zero human aliases. Replacement maps have the same
exact slot keys and at most16 candidates per agent slot. Recipients are1–4 unique
abstract roles from that template. Unknown format/role syntax/duplicate recipients
refuse locally; exact template membership remains server-owned. Requests cannot
add return-to-author to a null-return template. The served request/receipt unions
and input discriminator pointers cover both formats. Concrete legacy
request fields are:

| Field | Contract |
| --- | --- |
| `operation_key` | Nonempty bounded operation key; never reminted on retry. |
| `instance_id` | Caller reference, lower-case slug beginning with a letter; never a task ID. Identity is org plus this reference. |
| `expected_activation_revision` | Integer0; initial admission only. |
| `template` | Exact `identity_id`, positive integer `version`, 64 lower-case hex `definition_digest`. |
| `authority` | Current coherent `namespace`, positive integer `generation`, 64 lower-case hex `snapshot_digest`. |
| `scope` | Nonempty bounded `brief` describing the document task. |
| `bindings` | Exactly `product-lead`, `founder`, `implementer`, `tester`. Each has `kind` (agent/human), `principal`, and nullable `team`. Founder is human/founder/null; other roles require active same-org canonical agents/teams and independent principals. |
| `eligible_replacements` | The same four role keys with explicit arrays of bindings; Founder array is empty. These are inspectable candidates, not permission to replace. |
| `allowed_actions` | Unique closed values: `draft-document`, `submit-immutable-document`, `collect-review`, `approve-planning-input`, `return-to-author`; draft-document is required. Later actions do not enable deferred producers. |
| `inputs` | Bounded array of same-org source pins. `task-attachment` has `task_id`, `storage_key`, `sha256`, `recipients`; `thread-attachment` has `thread_id`, `attachment_id`, `sha256`, `recipients`. Recipients are explicit role names. Existing visibility owners govern access; private thread inputs cannot expand participation. No host path/URL or mutable-only source reference. |

Server snapshots inputs and bounds total canonical context to1MiB. Source digest
mismatch/unavailable source returns422 with actual owner and required_action.
No private context bytes are returned in receipts or errors. No new input
entitlement follows from being selected for a role.

Each receipt carries immutable original fields `activation_id`, `instance_id`,
`instance_reference`, `activation_revision`, `root_task_id`, `intent_id`, exact
`template` (the request pin plus `version_id`, `compiler_pin`, `validator_pin`,
`source_pin`), `authority`, `bindings`, `eligible_replacements`, `allowed_actions`,
`scope_digest`, `context_digest`, `activated_by` (principal_kind human,
principal_id founder, proof_kind founder_bearer), `created_at` and
`original_request_digest`. `replayed` distinguishes exact POST replay. The separate
current projection has `state` (queued/claimed/running/uncertain/cancelled/failed/
completed), `execution_started`, `pending`, `reconciliation_required`,
`cancellation_requested`, `current_eligibility` (`eligible`, blocker code array),
and `responsible_owner`. Session registration does not set execution_started;
a genuine bound host handle does. Missing callback/ack/quiescence remains pending
uncertainty; successful transport alone is not draft completion. A completed
draft is not immutable submission or approval. Template v2 publication/reopen
cannot retarget original v1 pins. No bearer or opaque host-control token is exposed.

Safe errors retain `workflow_activation_operation_conflict`,
`workflow_activation_cas_stale`, `workflow_activation_authority_stale` (409),
`role_binding_not_authorized` (403), bounded invalid/unavailable input (422),
and `workflow_activation_storage_corrupt` (500, no repair). Existing human_only,
authority/profile and OrgDep errors remain unchanged. Disabled/busy/fenced
admission creates no activation/task and is distinct from a persisted queued or
uncertain instance. Independent review/QA/CI, U3-U6, mounted UI and separate
Founder Request changes/Sign off/operator observations remain acceptance gates.

### Thread list counts and infinite loading (THR-289)

The Web inbox reads one active Open, Archived or All stream in 50-row pages. Header/bucket/dream counts come from server totals, remain unknown before the first successful read, and show recorded values with updating/stale state during refresh/failure. All uses one global order. Search retains the literal case-insensitive subject-or-ID predicate; whitespace-only disables it, while every other filter serially exhausts the stream even when early matches fill the viewport. The ContentWrap sentinel and accessible Load more share one request latch. A failed continuation leaves rows navigable and pauses automatic demand until Retry.

Refresh restarts at a null cursor, privately stages a prefix to prior depth and commits it together. Org/bucket/generation ownership and abort signals reject late results. Inbox reconnect/events, focus and local thread mutations reconcile rows and totals. Pin freezes paging, snapshots actual legacy/infinite/detail caches, reorders loaded Open rows only, conditionally rolls back owned writes and restarts authoritatively. Scoped scroll offset/anchor/depth survives detail/back; restoration waits for enough content or termination and retains its target through errors. User movement cancels pending restoration. CLI calls retain the existing omitted-pagination contract.

### Retired manual local-CI receipt lane

The Nightly integration workflow (schedule and manual lanes) was retired under THR-291; daily Product E2E (`e2e.yml`, 19:00 UTC) is the behavioral lane.

## Functional naming UI and API contract

The existing org surface has an independent human-founder name editor. Active
agent detail and terminated identity surfaces expose agent
name editors, keeping immutable ID and definition settings separate. Editable
agent names use the Unicode naming grammar above. Founder names use the original
ASCII grammar. The editor submits the exact spelling. PUT sends only `addressable_name` and positive
`expected_name_revision`. A stale conflict performs authoritative GET, retains
the draft and requires explicit resubmission. An ambiguous response reads back
and reports the observed name/revision or uncertainty, with no blind retry or
claim that failed transport rolled back a commit. Absent/unavailable metadata
cannot rename. A displayed human label provides no authentication proof.

The CLI and browser discover supported naming operations before
dispatching bracketed, ambiguous bare or enhanced To addressing. The CLI
checks for ASCII after removing one optional `@`, before lowercasing for an
ID match. Both `Kevin` and `@Kevin` use compatible lookup for `Kevin`, even
with a literal message body. Browser mutations carry the captured org and
generation beside the payload. The receiver checks raw To and the original
body. The browser retains its draft
on Not sent or Delivery unknown. A missing naming inventory route, including
HTTP 404 with code `not_found`, means Not sent before resolution or upload.
The CLI keeps the source input and exits nonzero on refusal or uncertain
acknowledgment. Deliberate edits can
disambiguate a short ID with brackets or a comma.

On an enhanced text-only send, New thread and follow-up require resolve, text
and references support on the captured receiver generation. They preflight the
frozen draft with empty attachment references and submit the resulting comparison
with the final POST. A final POST carrying a comparison that receives HTTP 409
`naming_comparison_required` leaves Delivery unknown. The browser keeps the draft
and blocks an unchanged Send. For New thread text and shared attachments,
only the submitting org, dialog opening and draft revision can receive the
result. Cancel and reopen starts a new draft. A late response cannot replace
its warning, unlock it or navigate away. After delivery becomes uncertain,
Send and Enter compare the org, subject, parsed recipients and body before
any lookup or upload. Editing and restoring the same values still blocks
submission. A different body can be sent explicitly.

For follow-ups, Send and Enter stay blocked on
that draft revision after switching threads, losing file chips or reloading.
While the response is pending, the page claims the origin, org, thread and
draft revision before discovery. Both controls check that claim even after
leaving and returning. A different thread or a new revision can send
independently. Definite refusal releases the claim for an explicit retry.
The existing origin, org and thread key holds one body with its revision and
uncertainty flag. Legacy plaintext loads as usual. Edits save after 300 ms
up to 65,536 characters. An unknown result immediately marks only the
submitted revision. A text change starts a new revision, and clearing the
text or confirming delivery removes the matching draft. Storage failure
leaves in-memory protection only while the page lives.
A 409 at shared upload is a definite upload refusal and stops submission
before the final POST.

For naming Ready sends, direct and recovered success require the original
`send_id`, a positive safe integer `message_seq` and either the exact reply
thread or a new `THR-` ID with a positive ASCII decimal number padded to
three digits for values below 100 (e.g. `THR-001`, `THR-099`, `THR-1000`).
An incomplete or conflicting acknowledgment keeps the draft and files in
custody. Only
**Check message status** on the original target, generation and send ID can
resolve it. Even `not_started` leaves the send unresolved after reload.
A matching `failed` status has null thread and sequence. The attached composer
keeps editable files, while a detached controller can release its own rows.
A matching commit clears only the original reply revision or the same open
New thread dialog revision. Reopening or retyping identical text creates a
different revision. A restored journal has no draft identity and clears no
draft. Legacy creation still compares subject and body.

The CLI sends a comparison-bearing final POST once, even on `upload_busy`.
A final HTTP 409 `naming_comparison_required` leaves text, multipart or reference delivery unknown
(exit 5). For compatible Ready sends, the CLI validates direct success against
the original send ID, destination and sequence rules above. After a lost or
malformed reply it checks each original operation in order, then the original
send on the same generation. A matching committed result must pass the same
checks (exit 0). A matching failed result must include both `thread_id` and
`message_seq` explicitly set to null (exit 3). Otherwise the CLI reports
Delivery unknown (exit 5) with the generation, send ID, ordered operation IDs
and status command. It never resends during recovery.
If the second preflight fails after Finalize, no message was submitted.
Use the printed operation IDs and generation with `threads attachments status`
or `threads attachments cancel` and `--agent founder --naming-generation GENERATION`.
The CLI does not renew the comparison or release the files automatically.

For compatible file delivery, the CLI and browser preflight the frozen draft
before upload or queue admission. They retain the original comparison and carry
the actual attachment IDs or shared artifact generations into the writer.
When the compatible receiver advertises a naming generation, the New thread
and follow-up pickers insert `@[Current Name]` after a name or permanent ID
lookup, including when a pending or Ready file is already selected.
A separately Ready file can be sent with a new preflight for the same owner
and destination without another Begin. Use the receipt’s naming generation
with `threads message-status` to check an uncertain private-file send.

Provider-aware naming hooks share one org-scoped identity list/query. Successful
rename/readback refreshes identity metadata, preserving canonical IDs, settings
and unrelated drafts. Current labels display Name · ID (ID alone when equal or
unavailable). Bounded Founder exception (THR293seq236): the Sidebar account row
and thread list/detail/message-author/participant-rail sites show the Founder's
ready current name alone with matching avatar initials, else the canonical
`founder` ID (unnamed, loading, unavailable, error or another org still loading);
agents and every other label keep Name · ID. Historical IDs, links, keys,
owner/filter/recipient values and
stored message text remain canonical/literal. Metadata follows existing focus/
reconnect behavior and bounded 30-second polling; availability is never a global
gate for established ID operations. Editor drafts are scoped by org/kind/ID and
survive locale changes and identity refetches.

Real thread compose/follow-up/invite and task read-filter pickers search
current names and permanent IDs. Selected values stay IDs across renames. Thread-detail
composer @mention hints offer only eligible participant agents, including their
current Name · ID labels and permanent-ID matching; human Founder is never
suggested, even after renaming. Manually typed current Founder names and
`@founder` remain literal and retain existing preflight/send behavior. Human
recipient controls elsewhere still offer the separate Founder option. Clear
invalidates pending task-filter resolution; stale success/error/finalization cannot
reapply a cleared filter, show an obsolete alert or release a newer attempt. Founder
is a separate human option routed as established `@founder`, never an agent
participant or task owner. There is no task-create owner GUI in the present web
source; the existing task agent filter is the relevant selector. Prospective
invite resolve omits `thread_id` because that optional scope means existing
participants; the actual invite endpoint retains final action eligibility.
Recognized former body/recipient tokens stop UI-managed associated attachment
uploads when caught by separate preflight. Body intentions follow the THR310 caller policy below,
with ASCII quotes eligible, explicit blockquote lines literal and email/code/escaped tokens excluded. This read
is not a
reservation: final server admission may reject after an intervening rename, and
already-completed uploads are not claimed rolled back. New en/zh-CN text uses
existing controls/tokens. The naming browser adapter captures 390×844/1440×900
light/dark states in en/zh-CN. Source-pinned captures and interaction receipts are
maker evidence; they do not establish pixel fidelity or independent acceptance.

The four existing naming adapters mirror IdentityView/ResolveResponse/RenameBody.
The repository contract snapshot is a summarized route/parameter/status artifact,
not full JSON Schema. Its four entries were originally authored from source;
the supported standalone generator and genuine served-schema comparison verify
that summary independently. Source-pinned schema/frontend/browser receipts live
in the maker handoff; final-candidate independent review and behavioral QA remain
separate requirements. Historically, shipping-page MSW assertions in
`web/src/test/identity-names.test.tsx` added UI portions of scenarios2/3/4/5/8/10;
API assertions lived in `web/src/lib/api/identities.test.ts`; scenario9 also exercised
canonical skill-row attributes and stable row identity during label refresh.
These provider/component tests used frontend mocks and were retired under THR-343;
web behavior belongs to Product E2E. Historical source-specific commands,
red/keeper results and actual execution status remain in the maker handoff;
those frontend results do not establish current daemon/DB end-to-end behavior. Existing
twelve-scenario integration bodies/fixtures are preserved. Python units remain RETIRED under THR-291 seq40;
general integration remains SKIPPED THR243seq42. Published source and maker verification do not establish independent acceptance,
merge, deployment or whole-feature completion.

### OpenAPI snapshot operator

`uv run python scripts/generate_openapi_snapshot.py --check` (also the default)
compares exact summary bytes without writing or starting a daemon lifespan.
After review, `uv run python scripts/generate_openapi_snapshot.py --write`
atomically replaces `tests/contract/openapi.json`. The summarizer preserves workflow input discriminators and the health update field/count names. The former Python
contract test is retired; Web/Swift still consume the snapshot and route
classification. This operator does not run tests.


### Host compatibility health metadata

Unauthenticated `GET /api/v1/health` returns `status`, nullable `active_runtime`,
`update_busy`, `api_contract: {current: 1, min_client: 1}` and `release`.
`host_sessions` remains conditional on a wired supervisor; the route retains
`response_model_exclude_unset=True`. Existing fields keep their meanings.
The endpoint is already remote-allowed; these additive fields change no routes,
authentication, bind, CORS or remote allowlist.

`runtime/daemon/api_contract.py` owns both contract numbers. Only breaking API
changes raise `current`; additive fields/routes do not. Raise `min_client` only
to cut off old clients. Native compatibility checks (Linux: PR #1767, merged `921f126e`; Mac: pending) use
`min_client <= client contract <= current` and `current >= client min_daemon`;
missing metadata means incompatible / Update Host. Metadata alone grants no access.

`release` is `<installed distribution version>+<40-character lowercase source_sha>`
(currently version `0.1.0`). Linux `build-payload.sh` writes the existing
`build-info.json` beside the bundled `python/` prefix, located through
`sys.prefix`, independently of cwd and daemon home. The daemon reads it once at
module import, rejecting symlinks, non-regular files, files over 64 KiB, malformed
JSON and invalid/all-zero SHAs. Only the validated version and SHA are public.
Requests use the cached string without file, subprocess or Git work. Missing,
unreadable or invalid identity, unavailable distribution version, and current
frozen Mac builds (which supply no such build-info file) return exactly
`"unreleased"`. This sentinel is never a release identifier. Changing build
identity requires a new daemon process.

### Update readiness health field

Public `GET /api/v1/health` includes the read-only field `update_busy`:
`{busy: boolean, unknown: boolean, counts: {host_active, host_queued,
jobs_inflight, jobs_nonterminal, invocations_nonterminal}}`. Each count is
an integer capped at 1000, or null when unavailable; counts may overlap and
must not be presented as distinct sessions. `unknown=true` always implies
`busy=true`. There are no IDs, paths, exception strings or per-row lists.
Status, active_runtime and optional host_sessions keep their meanings.

The host snapshot is read first. The async route then performs a synchronous,
no-await read of loop-owned task queue/native-owner sets, runner lifetimes,
thread/dream/wake/schedule queue ownership and durable job registrations
(including retained unfinished tails). Existing task preparation, thread
control and native producer/writer registries also count after an async runner
returns; their ownership is only observed, never changed. Those owners precede
admission and outlive attempt release/backoff. Task session bindings are read after host
admission, so a lease granted between active/queue reads cannot erase its
logical owner. Retained pending/running jobs, pending thread invocations,
running dreams/work hours and firing schedules are counted through existing
status indexes, with at most 1000 matches per lookup and 64 attached orgs.
Only nonterminal indexed matches are read; terminal history is not scanned.
The shared DB-lock waits use the remaining cumulative 250ms observation
allowance; bound exhaustion, missing indexes, raising/unwired producers,
retiring/held/broken org inventory, unhealthy host, shutdown or residue returns
unknown/BUSY. This is a bounded observation, not a hard real-time guarantee
for existing host, membership, tracker locks or SQLite I/O.

The Mac app consumes only this field. Missing fields/old daemons and invalid
or inconsistent counts are unknown/BUSY. Idle only prompts for explicit
Restart now consent; wait-to-idle re-prompts. Immediately before TERM a fresh
read must still be idle, unless the user chose Update now and stop them.
The dialog warns that newly arriving work can be interrupted during the
remaining click-to-TERM window. This snapshot supplies no drain, exclusion,
write route, authentication change or automatic stop authority.


## Root task Pause and Resume (THR-292)

Task list/roots/detail include serializer-only child_wait observations with
state/observed_at. Generic CLI JSON carries them unchanged; plain CLI status/
block_kind and recall retain their literal contracts. EN/ZH ordinary qualifiers
are Waiting on child work, Child work pending, Child results received;
continuation pending, or Continuation pending. Legacy/malformed/unavailable
projection leaves cards/list neutral and adds subordinate unavailable copy on
detail. Both actual agent callers inject resolved text into pure TaskCard;
worse descendant rollups suppress the parent qualifier. Fanout selected-ID/
width incompleteness hides numbers; seven current-row categories remain literal,
and a historical join does not establish current parent lifecycle. Only the local
agent drawer caps its desktop clamp to100vw. Shipping route pane evidence and
separate real-provider/component drawer dist evidence are separately identified.
Unknown/job detail items show job descendant cleanup unconfirmed with raw IDs/
owner/reason, never still-running proof. All Pause UI stays task-detail-only.
Backend/protected proof remains missing; manual frontend observations and
lint/static checks do not establish behavior, deployment or historical cleanup.


Use `happyranch pause TASK --org ORG`, `resume TASK --org ORG` and `tasks --org ORG --pause-overview`. Controls read the generation and POST once unless --expected-generation is supplied; stale conflicts are not retried. --json preserves the separate pause projection; details supports --json. Overview requires explicit --org, uses bounded root pages (--all-pages follows them), reports unavailable counts honestly and never promises a safe restart. API POST /tasks/{task_id}/pause|resume accepts only expected_generation; GET /tasks/pause-overview precedes dynamic task routes. TS task client/types and OpenAPI/classification share this contract. All rendered pause UI lives on Task detail only: founder THR-292 seq41 removed the former standalone Task pause overview panel and seq45 removed every pause control, state label, drain evidence, blocker list, unavailable message and inherited-root explanation from Tasks list rows, so the list performs no overview read and shows only ordinary lifecycle, navigation and lineage (the JSON/API list projection still carries `pause`; use the CLI/API overview). Task detail adds bilingual root-only Pause/Resume in its existing header action row (founder THR-292 seq77): an unheld root shows only a compact Pause beside Revisit/Cancel and the audit link, with no unheld label, drain evidence or timestamp; Pausing shows an amber "Pausing" indicator with secondary Resume and a default-collapsed native disclosure whose rows link the actual task/job IDs and keep raw owner_kind/reason verbatim; Paused shows a separate Paused indicator with primary Resume. The disclosure summary counts only task_session/job blockers as "still running" and reports unknown job items separately as cleanup unconfirmed, remaining launch/result_processing/unknown as other items to resolve, plus incomplete evidence; the projection observation time and incomplete-evidence notice stay inside the disclosure, which also carries terminal/inherited drain diagnostics. Mobile document order is indicator/Resume, disclosure, then ordinary actions/audit; desktop keeps one row with the disclosure below. Pending roots have no Pause; parked in_progress roots can Pause. Descendant detail shows inherited hold and the actual root link. Escalated/terminal lifecycle and waiting/attention/lineage remain separate; terminal drain diagnostics stay visible and Resume never resolves escalation or revives a terminal task. Missing projection or unsafe/missing generation is unavailable. Each deliberate action uses the displayed generation once in the task provider; repeated submissions are disabled while pending, conflicts/refusals are accessible and translated, and the provider refreshes the originating org's list families and all details without automatically replaying or opposing the action. The shared HTTP client's existing401 bootstrap/retry is unchanged and is authentication recovery, not Pause enforcement evidence. CLI/API overview pages carry server timestamps, evidence_complete and nullable counts; a next page replaces the observation, never a summed completeness/zero claim. Other roots/thread/dream/wake/scheduled activity and eligible manager-created separate unheld successor roots stay independent; this is never a safe-restart certification. Prototype controls refuse as unavailable. The task-owned pause browser harness records ordinary-build UI/transport requests and bilingual responsive/keyboard evidence without a live daemon, including list absence of all pause UI and the overview panel, zero overview reads, and detail-only actions/refusals/locale focus. [Contract](../specs/2026-10-10-root-task-pause-resume.md).


### U3a(c) public handoff and unsigned request surfaces

The U3a(c) historical checkpoint initially served POST `/workflows/submissions/handoffs`, GET
`/workflows/submissions/handoffs/{handoff_id}` and GET
`/workflows/reviews/requests/{request_id}`, under `/api/v1/orgs/{slug}`.
Matched `@3` activation request/receipt schemas coexist with historical `@1/@2`.
Publication `@3` requires closed submission={timing,delivery}, with delivery
`current-author-handoff@1` and timing `on-completion` or `while-active-or-completed`;
historical `@2` remains timing-only.
An original CURRENT author supplies `session_id` and one closed
`workflow-author-handoff-command@1` JSON body containing operation_key,
activation_id, expected_revision=1, submission_bytes_base64 and submission_digest.
The command is bounded to 2MiB; the exact strict UTF8 document is 1..1MiB.
Stage commits201; exact before-callback replay returns200. Every post-callback
POST refuses409 source_not_current; after tracker clearing the session refusal
precedes replay. Staging returns no graph, launch, signature or approval.

Handoff GET chooses exactly one current proof: session_id+activation_id for the
original author; session_id+request_id for the selected actual reviewer; or
proof_kind=owner-human for the current Founder owner, including zero-human-review
configurations. Request GET uses session_id for the actual agent recipient or
proof_kind=human for the selected human recipient. Unknown, duplicate, blank,
malformed or mixed selectors refuse422. Agent lanes are header-free;
a valid bearer conflicts403 auth_path_conflict, and an invalid present header
refuses403 bearer_not_accepted. Human lanes retain the existing Founder bearer.
Selection/current membership/grants are revalidated: invisible scope404, selected
grant loss403, unready current authority409, stored corruption500. Present-H
reads select relational source/request/owner scope and the current grant before
decoding H admission/graph proof; admitted reads retain complete validation in
the authority writer and binding lease. Missing-H guidance follows independent
identity checks. Completed-handoff discovery keeps a normally revoked or
superseded reservation held individually and continues to independently
revalidate later reservations; stored corruption still refuses the scan.

The current Founder owner can read a superseded source with the SAME active
authorization pointer and collect-review grant, full immutable ownership closure
and coherent current authority; no human reviewer row is required. Source and
request agent selection remains strict. An original-current source GET after
callback and before tracker clear is allowed; tracker clear refuses the session.
After valid admission, corruption refuses500 and genuine failed/cancelled sources
retain their actual reconciliation flags. Otherwise disabled cutover takes
precedence over supersession, authority change and uncertainty:
held/new_runs_disabled, then held/source_not_current, then
held/authority_not_current, then uncertain/missing proof and eligible graph or
callback states. Every held graph is null, with the same immutable core and no
domain/queue/launch effects. Historical owner reads grant no POST/consume authority.

H receipts contain exactly format/core/replayed/current. Core has only
handoff_id, reserved_submission_id, instance_id, revision, candidate_digest,
request_digest and created_at. Current contains state, pending,
reconciliation_required, reason and graph; graph is null unless currently
consumed-authorized and then holds submission_id, round_id, request_ids and every
actual configured agent reviewer_task_id in declared role order (0..3).
Private source, admission, result, host, capability and input bytes never enter
an H receipt. Request receipts expose the pinned document and only the selected recipient's
inputs. U3b(d) derives real pending/signed status and the safe selected receipt;
the immutable scope purpose literal still says unsigned and is never rewritten.
Callbacks preserve actual execution evidence and never sign a review.

The historical handoff CLI selected a session or owner proof.
The historical request reader required either --session-id SID
or --proof-kind human. Every command forwards the exact payload/query once;
syntax/unknown fields exit2, domain/transport failure exits1, pending/held/success
exits0. Lost responses retain the original key; no automatic operation replay.

TypeScript exports stageAuthorHandoff/getAuthorHandoff/getWorkflowReviewRequest
through the unchanged shared client.ts. Bearer-sending agent TS calls expect403;
owner reads can return200. One logical operation uses one endpoint fetch, with
only the existing generic first401 token refresh permitting a second fetch of
the same URL/body/key. Domain403/409 and response loss do not replay operations.
Method/path classification includes the common GETs and U3b(d) human POST, and
excludes the agent handoff POST. SurfaceAllowList denies that exact normalized/prefixed POST, adding no GET
grant or broader permission change. Actual operator UI, revisions/reassignment/recovery and independent acceptance
remain later units; genuine receipts/joins remain dependency-incomplete;
the manager-owned same-runtime two-template public smoke is required before
Founder invitation. Source parity is not behavioral verification.



Naming verification source now has the explicit finite selection
`tests/helpers/identity_names/run.sh` for the same twelve THR293seq34 business
scenarios. Core/ASGI assertions retain their layer attribution; naming-only
`test_identity_names_e2e.py` and `web/scripts/identity-names-e2e.mjs` add real
served daemon/CLI/native callback/browser-to-SQL assertions for2/3/6/8/9 and
real390x844/1440x900 en/zh-CN light/dark captures. Source-pinned hosted receipts
record actual daemon/browser outcomes separately from MSW/component evidence. The
current case record, mutations and unselected historical branches are in
`docs/specs/2026-10-09-identity-names-core.md` under Current finite
naming verification source. Standalone OpenAPI --check and a genuine served
schema comparison are both retained in the historical hosted receipts.
The Nightly integration workflow (schedule and manual lanes) was retired under THR-291; daily Product E2E (`e2e.yml`, 19:00 UTC) is the behavioral lane.
The retained naming script selects exactly 20 function selectors / 23 parameterized cases
for the same twelve scenarios, including C1/four C2/F1. Named daemon receipts,
complete full-definition/CLI/readback evidence and every selected JUnit outcome
are required. The exact offline workload container contains nested CLI sessions;
its stopped ID/state closes that boundary. A SHA256/byte inventory authenticates
complete export before owned storage cleanup; uncertain closure/export preserves
partial receipts and exact storage names, subject to the original holder deadline.
Founder THR293seq143 excludes all 17 additional defect/restoration/repetition
proofs including O6 from naming merge conditions; they remain UNPROVEN, never
test-authoring PASS. Independent full review, separate current-candidate behavioral
QA and the existing lint/hooks/guarded merge/post-main gates still apply. The
runner preserves source/evidence sentinels through init/prepare/work/export with
a bounded offline mount holder, refuses output truncation, and reserves cleanup
under one job-start deadline. Python unit retirement and
general integration exception retain their exact scope; no behavioral acceptance,
merge, live migration or deployment is established.

### U3b(d) human write and selected signed request

Removed in P1b (historical transport): POST `/api/v1/orgs/{slug}/workflows/reviews/human-receipts` formerly used the
Founder bearer with no query proof or body principal. The body is exactly
`workflow-human-review-command@1`, action `sign-review`, operation_key/request_id
tokens (1..128 `[A-Za-z0-9._:-]`), strict integer expected_revision=1, lowercase
SHA256 request_scope_digest, declared outcome approved or changes_requested,
canonical findings_bytes_base64 (4..1398104 characters, 1..1048576 decoded UTF8
bytes) and lowercase findings_digest. The whole command is <=2097152 bytes.
The existing guarded writer revalidates current authority/recipient/contributor
independence and owns collect-all. Exact current actor/key/full-payload retry
returns HTTP200 with the original immutable receipt; changed payload/key or
cross-request key reuse conflicts409. First response preserves peers. Agent
labels cannot select this lane; wrong pinned kind/nonrecipient is invisible404.

The closed response is `{format:workflow-human-review-receipt@1,receipt}`.
Receipt has exactly format=workflow-review-receipt@1, receipt_id, request_id,
submission_id, submission_digest, assignment_generation=1, request_scope_digest,
outcome, findings_bytes_base64, findings_digest and original created_at (1..64
characters). No private proof/pins/admission, unrelated inputs, peer findings or
credentials are returned. GET `/workflows/reviews/requests/{request_id}` retains
exactly session_id OR proof_kind=human. Full genuine receipt/graph closure follows
current recipient/session/grant admission, with binding lease and after-wait
checks. Pending returns status=pending/signed=false/pending=true/receipt=null;
signed returns status=approved|changes_requested/signed=true/pending=false and
the safe receipt. Reconciliation remains an independent current flag. Expired
reviewer sessions cannot read signed history. No owner audience is added.
The saved unsigned-purpose text and stored brief bytes stay immutable.

Malformed/oversized/duplicate/unknown/mixed selectors or JSON refuse422; body
identity/proof fields refuse403. Domain conflicts409, grant/contributor/auth
refusals403, invisible request404 and category-only storage failures500 are
distinct. Existing human_only detail and authority/schema owner guidance remain.
After actual selected-human/current-grant admission, missing retained template
mapping or activation closure and malformed retained activation requests yield
only `workflow_review_receipt_storage_corrupt`500. These dependency failures
do not become caller422 or invisible404; current-after-wait checks still apply.
Removed in P1b: CLI the retired document transport uses Founder transport and forwards the retained command once.
Existing the retired document transport
(or --session-id SID) prints actual status/signed/pending. Syntax/file errors
exit2, domain/transport errors exit1, success exit0. No new automatic retry.
P2 removes the retired document API mirror and its signing-exclusive command
and human-receipt wrapper types. the retired document API mirror and
its request/receipt/error types retain the existing api index export. client.ts
retains the sole generic first401 refresh; 403/409/response loss cannot invent
a new operation. Static classification no longer includes the human POST after P1b. Reviewer staging adds only the native denial described above; direct-submit
remains deferred and no new remote reachability follows. All behavioral/proof results UNEXECUTED under
429/430; source parity is not acceptance, and root public smoke465 remains required.

### Current-reviewer stage transport (seq475/493)

Transport403 (valid bearer auth_path_conflict; any other Authorization header
bearer_not_accepted) precedes query422. Exactly one nonblank session_id token
[A-Za-z0-9._:-]{1,128} is required; mixed/unknown/duplicate selectors refuse.
Stream body is 1..2097152 bytes; UTF8 JSON object only, no BOM, duplicate keys
at any depth, nonfinite numbers or unknown command fields. Decoding422 precedes
decodable body-identity403; closed command422 follows. Allowed fields are format,
action=stage-review, operation_key, request_id, expected_revision (strict INTEGER1),
request_scope_digest, outcome, findings_bytes_base64 and findings_digest. Findings
are canonical base64 of 1..1048576 exact UTF8 bytes with matching raw SHA256.
The immutable selected template admits outcomes; request IDs/digests grant nothing.

The retained writer rechecks actual CURRENT session, recipient/grant, source and
independence after waits/in the writer before new admission or exact replay.
New stage and exact same actor/key/command/original-session replay return200
with the same event/digest and actual Boolean replayed; signed is always false.
Conflict409 never outranks revoked/currentness refusal. No receipt/join/queue or
launch is created by the transport adapter. The finite error envelope is
`detail:{code}`, with only schema-required409 permitting bounded owner/action
guidance. Selected request absence/invisibility is404; explicit stage conflict,
stale source/authority, disabled runs and schema-required are409. Other
profile/authority failures map workflow_review_stage_authority_unavailable409.
Malformed stage/scope/outcome maps workflow_review_stage_invalid_request422;
database failures map workflow_review_stage_storage_unavailable500; retained
closure/template/activation or unexpected failures map
workflow_review_stage_storage_corrupt500, never caller422 or private details.

CLI invalid file/syntax/token/command exits2 before HTTP, success exits0 and prints
only the five acknowledgement fields under --json; refusal/transport/invalid ack
exits1. Plain output is `request_id: staged signed=false replayed=<boolean>
stage_event_id=<id>`. It posts once, closes its loopback client and preserves the
original key/body on uncertainty. Served OpenAPI includes both command and ack
families, closed session proof and finite errors; summary pins parameters/statuses
only. Browser classification excludes this POST; no browser adapter is provided.
Native denial decodes once, case-insensitive octets with UTF8 replacement:
%73tages and %2F separators can match; %FF in an org prefix is replaced before
prefix stripping. %2573 remains %73, decoded %3F is never a new query split,
query data is never decoded and '+' or malformed triplets stay literal.
Nonmatching targets use the existing policy. Human POST, selected GETs and
existing author-handoff denial retain their prior rules.

## THR299 reconciliation and nonmutating retry reads

Use the [closed server contract](orchestrator-contracts.md#exact-failed-continuation-reconciliation-thr299).
There is no browser write workflow. TypeScript `verifyRetryLink` mirrors the
three read modes; the POST is classified agent-only, with matching command and
receipt types. SurfaceAllowList mirrors the POST exclusion using the existing
task suffix deny convention after shipping path normalization, on prefixed and
unprefixed forms, before credential lookup/injection or daemon forwarding.
The advisory GET and adjacent browser task routes remain allowed. Shared
transport/auth and the path normalizer are unchanged.

```bash
happyranch verify-retry-link TASK-10565 --org happyranch --mode retry --target-agent dev_agent --failed-child-id TASK-10450 --json
happyranch verify-retry-link TASK-10565 --org happyranch --mode retry --target-agent qa_engineer --failed-child-id TASK-10329 --json
happyranch verify-retry-link TASK-10343 --org happyranch --mode preflight --version 1 --operation-key thr299-task10725-reconcile-v1 --existing-successor-id TASK-10554 --current-descendant-id TASK-10565 --thread-id THR-293 --operator-task-id TASK-10725 --session-id CURRENT_ORDINARY_TASK10725_SID --json
happyranch reconcile-failed-continuation TASK-10343 --org happyranch --from-file /absolute/command.json
happyranch verify-retry-link TASK-10343 --org happyranch --mode receipt --operation-key thr299-task10725-reconcile-v1 --json
happyranch audit --org happyranch TASK-10343 --action failed_continuation_reconciled --all-pages --json
```

Only the actual ordinary TASK10725 operator may preflight/write after reviewed
installation and serving-source verification. CURRENT_ORDINARY_TASK10725_SID is
its delivered transport SID, never another worker's session. Copy the actual
preflight expected_state_digest into the closed JSON with version1/key/existing
successor/current descendant/thread/operator/session; placeholders are not proof.
SID goes only in the preflight header or POST body, never the read URL. A stale
fresh digest refuses; do not auto-retry. Preserve exact original semantic bytes
and key on response loss and query receipt before deciding whether SAME-owner
POST replay is appropriate. Actual terminal owner loss blocks POST, while
historical receipt GET remains available. Genuine ordinary SAME-task resumption
may replay with its new SID without rewriting original evidence.

Both commands print JSON. Retry exits0 valid/1 invalid; write/read success0,
semantic/refusal/transport/storage/server error1, argument or local JSON-shape
error2. Write file paths must be absolute. Duplicate/unknown fields and mode
mixing refuse. The minimal receipt plus receipt_sha256 matches POST; historical
lookup never establishes current retry validity or authority to spawn a child.


V2 on these same boundaries is restricted to THR291 / ordinary TASK13286 and
FAILED13112→existing13203, with historical FAILED13217 as current_descendant_id.
Use lexical `--version 2` for preflight, integer2 in the unchanged command body,
thread THR-291, successor TASK-13203, descendant TASK-13217 and operator TASK-13286,
on predecessor TASK-13112. Founder537 separates actual original invocation triggers
495/505/511/519 from Founder approvals495/510/518/525; the body/version/key and
public envelopes do not change. Closed saved v2 dispatches add founder_approval
and full-row system digests, with approval518/525 origin references. All loaded
producer/receipt/retry readers and rollback code must support that corrected shape;
literal v1 bytes remain unchanged. See the orchestrator contract for exact pins.
The current operator needs a genuinely fresh ordinary
SAME13286 SID/no selected-SID result and live unblocked/unheld ownership; terminal
13286 refuses. Preserve13203→13217;13286 is not an ancestry edge or old QA retry
parent. A separately human-approved application and compatible loaded code are
required. The existing escalation/continue prerequisite must occur while13286 is
nonterminal; no arbitrary replacement owner is allowed. On write transport/server
uncertainty CLI exits1 with committed:null/readback_required:true: retain exact
body/key and GET that key, without automatic resend/new key. A missing in-flight
readback is inconclusive. Historical receipt GET selects its stored v1/v2 producer
and actual predecessor route after owner end; browser POST remains excluded.


### Owner review return and selected readers (THR139 seq506)

The collection has the existing closed RevisionCollection fields, including current
validity and approved-use status.
IDs navigate independently authenticated readers and grant no access or approval.

Return readiness reuses the full read-only predicate consumed inside POST's atomic
writer: supported @3/@4 document contract/actions and I, full current authority,
a genuine successful Boolean-quiescent r1 source, all peers closed with an objection
and no join, no successor, same author and available capacity. A needs_revision
label alone is insufficient. POST retains replay/CAS/current
revalidation and allocation ordering.

Python units remain retired, integration SKIPPED24342, broad behavior/proof
UNEXECUTED and FOUNDER-WAIVED139429/430; lint/static evidence is not behavioral
acceptance.


## Disabled coding release catalog — K0

the retired legacy release-catalog command
uses the existing bearer client to GET
the retired legacy Coding HTTP transport. Org selection retains
the existing CLI rules; no session or stage supplement is consumed. The CLI
validates the closed receipt and exact canonical decoded bytes before output;
parser errors exit2, transport/server/receipt errors exit1, valid catalog output
exit0. This is catalog success only, always `enabled:false` with
`reason:release_catalog_only`. The served `workflow-release-template@1` has only
format, identity, version, definition_bytes_base64, definition_digest,
compiler_pin, validator_pin, source_pin and readiness. The ordinary org GET is
classified included for unchanged native handling; no TS/provider/web initiation
caller is shipped in K0. Authentication and existing-org resolution precede the
package read. Unknown kind/version is404;503 resource_unavailable and500
resource_corrupt expose only category, not a resource path.

See [the current ordered-coding K0 contract](../specs/2026-10-14-ordered-coding-workflow.md).
Independent final-head source review/scoped QA and lint/static checks remain
separate gates. Python units RETIRED; integration including callback SKIPPED24342;
behavioral/negative/mutation/repetition/protected proof UNEXECUTED /
FOUNDER-WAIVED139429/430. No package/native build or ad hoc daily E2E is authorized.

## Bounded repository artifact source — K1

`repository_artifacts.py` supplies closed canonical saved binding/adoption/presentation
readers; the private `repository_artifact_objects.py` supplies bounded no-follow
adopted-primary-store copies, sanitized typed Git reads, recomputed object hashes
and complete raw base/head tree manifests. Allocation failures are category-only
storage_unavailable with no launch or acquired directory. Every refusal retains
the parent's acquired private-directory identity for owner remediation; process
quiescence and omitted child metadata do not prove cleanup. Worker cleanup stays
alarm-bounded; the parent performs no recursive cleanup and accepts success only
after witnessing directory absence. Unknown launch/nested process/reap ownership
remains internal. Retained directory identity is not a claim of present storage.
Saved validation proves historical integrity only. OrgState mounts `WorkflowRepositoryArtifactService`; its current
resolve operation categorically refuses before decode or object I/O because K2b's
authenticated adoption/current authority producer is absent. No constructor flag,
caller Boolean, record/digest or injected callback authorizes content access.
K0 readiness remains false and code activation still refuses before allocation.
Current document formats/producers, routes/CLI/DTOs/schema/receipt/recovery and
native permissions are unchanged. Later coding writers must ship complete selected
read/stage/prelaunch/receipt/closeout consumers with before-I/O admission and
post-await authority revalidation. No live adoption/setup, execution or coding
readiness is delivered. Python units RETIRED; integration/callback SKIPPED24342;
behavior/security/protected proof UNEXECUTED/FOUNDER-WAIVED139429/430. Source-only
review/static checks cannot establish reader-security or behavioral acceptance.
See [the current K0/K1 contract](../specs/2026-10-14-ordered-coding-workflow.md).

## Empty-only coding schema — K2a1

Founder THR139seq562 approving559/329 and sole ROOT TASK10693 authorize this
bounded source slice. Layout J is exact I plus `workflow_coding_mappings`,
`workflow_coding_runs`, `workflow_coding_attempts`, `workflow_coding_events`:
3987 UTF8 SQL bytes/SHA256
`2c4b556671ef76582cdcbaed1e68d8575d9648ce29773f52c3d947ceaeeb0d70`,32 event
kinds,17 expected automatic constraint indexes (4/2/7/4), no explicit index or
marker. F–I DDL/history and document @1–@4/r1/r2/one-human formats remain literal.
The complete owned-layout reader and every metadata/cutover path admit J ONLY
with all four coding tables empty and valid retained I/document/native data.
Partial/extra/changed layout, any populated coding table, reserved coding
format/pin/import/source ownership or native coding audit without its readers
refuses; it never returns legacy. Arbitrary document content is not a family
discriminator; formats/kinds are checked in owned metadata. K2a2 must supply complete populated saved-data
readers before any coding producer, including setup/import/mappings.

Workflow whole-reference selection retains F–J and adds workflow-only fifth
history `v2-chronological-20260530` (THR320seq150, accepted ROOT12848 composite
TASK12862/addendum, independent DESIGN-ONLY PASS12866). Its fixed whole seed is
56585 UTF8 bytes/SHA256
`9ac9a2034d63ecc502d4038b6d50f811692b8062c921c3d04115567f61ecaad7`:
195 objects independently constructed through complete historical Database
constructors bda5d062→1be72fe7 and the authentic thread sweep. Original S2 marker
and `sqlite_sequence(session_token_usage,0)` remain intact; observed/live schema
is comparison only, never constructor input. Both old preimages remain literal.

Legacy authority still admits ONLY fresh/v0/v2/v2-organic, rejecting the fifth
name before shared cache lookup even after workflow cache fill. Generic workflow reference consumers retain their whole-reference helper;
coding import uses scoped storage validation. Cache identity includes
`(layout,history,naming,Pause,team_move,coding_extension,owner_indexed)`; ANY unavailable reference refuses
even if another digest matches. All nonNULL raw sqlite_master SQL ordered by
name participates, without normalization or object filtering. Authority-v2 stays
observed-only; generic Database/runtime-audit remain workflow-free.

Every reference first constructs the complete unindexed final layout, including
coding where requested, then optionally adds ALL canonical owner indexes on that
disposable reference and validates the final composition. Index counts without/with
coding are F31/32, E34/35, G36/37, H37/38; I document-only has 39, I+coding is J
with 40, and direct J has 40. Both wrappers default `owner_indexed=False` and reject
non-Booleans before cache lookup. Live variant selection follows complete validation
inside the same coherent read view; it never installs indexes on the live DB.

Only fifth-history J uses whole seed → current Database → unchanged complete-I
initializer with `owner_indexed=False` → shipped canonical coding DDL in
workflow_schema_transaction → require full validator J → optional complete J
owner indexes and full J validation → unchanged Pause/team-move/naming order → raw digest.
Exceptions/unexpected layout remain unavailable. Other fifth-history layouts
retain their F/E/G/H/I paths; old families keep their construction and digests.
The strict fresh-J initializer still requires empty native operational storage
and valid remote markers; it correctly refuses this retained sequence row.
That fresh-creation guard remains unchanged; independent references do not
invoke retired workflow migration primitives. A2 fresh POST
`/orgs` creates J + Coding + sequential storage + ownership-2; startup
with an absent DB stays historical. Existing startup/reopen/enable only validates.
Empty J uses the existing I draft/submission/handoff/
revision and document drain readers. Any J, even empty, blocks pre-J downgrade;
retain compatible J code or a separately approved verified pre-J backup. No
stripping, automatic migration or old-reader downgrade claim follows.

The former document/coding offline migration chain is retired. Current
sequential setup retains its own path, lifecycle and original-owner checks.
Exact import absence is HTTP404 coding_release_import_not_found/CLI1, never
empty success or clearance of uncertain original file/key/body/effects/new-key
retry. Founder save remains Admission Disabled; operational acceptance stays
NOT RUN/open. See the ordered-coding-workflow spec's historical compatibility
operator guidance for the host/offline/backup/owner prerequisites.

The cooperative offline I→J workflow migration command and primitive are retired
under THR-336 cleanup B. No existing-org document/coding upgrade path remains.
Fresh org creation uses final schema2 directly. Current path/identity observations,
complete readers, generic byte/hash/FK checks, dormant builtin seed bytes and
original-owner uncertainty remain unchanged. Retiring source grants no live
operation, owner clearance, data rewrite, downgrade or schema DROP.

The finite shared discriminator inventory covers typed scalar fields and
structured metadata using the same rules. Malformed lexical member scanning
recognizes complete, escaped, duplicate and incomplete reserved envelopes
without searching quoted document prose. Authority `source_pin` and coding
setup namespaces are checked independently of canonical/hash-valid bytes,
including orphan rows and current authority pointers. Typed scalar/native
`business_purpose=coding-replacement-selection@1` participates in the same
valid/malformed/duplicate/escaped/incomplete metadata rules. Ordinary
worker_execution/session purpose and free document prose remain noncoding.
Recovery.classify_task runs the empty/reserved boundary under its existing lock/error fence before
no-workflow and no-root/draft/F5 legacy returns; any coding-family schema
object, including unknown/case-changed names or wrong types, also requires the
complete central reader. Names and owning-table names are each checked for
tables/views/indexes/triggers; no old ownership alias is needed. Missing org identity
reconciles categorically before either legacy return. Unknown/malformed coding
returns reconciliation_required, with no coding ownership, task writer or dispatch.
Ordinary noncoding legacy and the existing document draft/F5 paths remain.

K0 stays disabled; K1 current resolution still refuses before private decode or
object I/O. No capability/setup/import/mapping/adoption/start/stage/native task/
event/audit producer, new route/DTO/native permission/dependency/hook, live SQL,
rollout/deploy/restart/assignment or trial renewal is delivered. Source inspection
and lint/static receipts cannot prove migration, readers, security, behavior or
upgrade safety: all remain UNEXECUTED. Python units RETIRED; general integration
INCLUDING callback SKIPPED24342; broad/negative/mutation/repetition/protected proof
UNEXECUTED/FOUNDER-WAIVED139429/430. Full independent review, same-final-head scoped
QA and Source Boundary Lint + Web Lint(Node24)/local all remain required, followed
by manager guarded merge. Root owns K2a2–K6 and operational/real-agent acceptance.


## Saved coding grammar source — K2a2a

Sole ROOT TASK10693, manager step48 and Founder THR139seq562/559/329
bound `runtime/workflows/coding_saved_records.py` to pure, unmounted saved-record
inspection. All eight entry points check complete canonical bytes, strict types,
bounds and contained equalities. Original command bytes/IDs/CAS/selectors remain
intact; contextual coding repository roles preserve K1 identity/owner invariants
without widening document/K1 readers. Parsing creates no adoption or authority.

Accepted TASK11459 B2/D1 appendix SHA256
`5a1baa4967ffefb07967d1aa5e5771b6048801bfcd71b37d690ab74aa3722c9b`
closes ready/pointer/profiles/full mirror, exact Founder provenance and complete
five-column native admission plus capture on issue AND withdrawal. Native v1/v2
snapshots retain their complete original projection and ordering; reconstruction
includes all consumers, generations and digests. Genuine empty profiles differ
from missing evidence; other-namespace/removed/unbound/unused mirror rows remain
validated. Historical pointer/journal/fence are retained, never read from today.

Grant selection is position-specific: setup/issuance terminates in full original
issue/withdraw Q; mapping uses closed M with 1–8 ordered distinct complete U
setups; capability selects its permitted U/P parent. Complete preimages/hash,
ID/parent/time/source ownership, source versus mint admission, level/action,
queued-null versus actual bound SID and component/argv radius attenuation are
checked without format fallback or truncation. Each ancestry ends at U→issue Q,
with at most64 capability nodes/16MiB decoded ancestry and original1MiB limits.
Mapping cannot union one repository's setup onto another. U subtree digest is
not the containing native issuance-wrapper digest. Fixed repository/base/head
and provider subject are separate from navigation. Saved ready/Founder strings,
a hash or a parsed grant never prove authentic native rows or current access.

Full relational/native↔J/event/history readers remain required BEFORE every
producer: identical genuine admissions and historical cache_installed journals,
setup issuance-subtree/native-wrapper/pointer/withdrawal, source result/start
claim and native task/session/parent chronology, mapped role eligibility and
independence, mapping generation/adoption authenticity, run/context/binding/
activation/request/receipt/contributor closure, journal replay/CAS and host/
cleanup/provider/effect ownership. Current-use owners revalidate every setup/
ancestor/grant, cancellation/Pause and actual executor permissions after
waits. Valid revoked history permits no new launch/disclosure/effect. No store,
roster, object, provider, DB or network I/O, resolver or trusted flag is supplied.

K2a1 still refuses ALL populated/reserved coding data including validate_data=False;
F–I/J schema/reference/cache/recovery/migration owners, create-org I and document
history are unchanged. K0 stays disabled and K1 current resolution unavailable.
No mount, native admission insertion, producer, transport/auth/permission change,
live setup/migration/assignment/deployment/restart or retired trial follows.
Python units RETIRED; integration INCLUDING callback SKIPPED24342; behavior/
security/negative/mutation/repetition/protected/executable proof UNEXECUTED/
FOUNDER-WAIVED139429/430. AST/raw-byte inspection and lint/static checks establish
no behavioral or test-authoring PASS. Fresh FULL independent review then
same-final-head scoped SOURCE QA and manager guarded merge remain required.


## Retained native setup issuance history — K2a2b1

Sole ROOT TASK10693 step50 / Founder THR139seq562/559/329 adds unmounted
`coding_authority_history.read_setup_issuance_history`. The caller must admit
the complete native schema and own a coherent read transaction/connection/lock
with raw native storage values. Fixed-table parameterized SELECTs only; no
BEGIN, commit, writer, repair, resolver or injected truth flag is supplied.
The org-wide setup namespace inventory checks complete canonical issuance
wrappers, exact native types, source pin `coding-capability-issuer@1`, namespace,
ID/revision/time, full original command, expected-revision CAS and unique
Founder operation keys/setup subtrees. The selected native authorization ID
resolves one contiguous same-namespace prefix with a genuine prior issue for
withdrawal. Setup IDs and authorization row IDs are distinct identities.

For every issue AND withdrawal in that prefix, the complete five-column native
admission matches the saved command digest/Founder principal/org publication
namespace/generation/ID. The named complete twelve-column historical journal
must match namespace/generation/expected generation, exact full snapshot
bytes/digest/profile fence and cache_installed state, without native NULL/type
coercion. The shipped pure readers reconstruct saved v1/v2 snapshot/profile/full
mirror evidence, including genuine empty profiles. Neither today's pointer,
cache, roster nor mirror is historical proof. Exact setup_bytes are the issue's
canonical subtree; its digest differs from the native issuance-wrapper digest.
Valid old issuance remains history after withdrawal and never restores activity.

All three SELECTs gate every projected value by exact native storage class
before Python fetch: TEXT plus byte length via CAST AS BLOB (including multibyte
characters and embedded-NUL suffixes), BLOB plus byte length, INTEGER scalar
only. Invalid/oversize values return a bounded NULL refusal sentinel while
original typeof evidence stays intact. Genuine nullable file_phase_owner NULL
is preserved; accepted values retain exact historical bytes/types without
coercion or truncation. Each projected text/BLOB value is at most1MiB.
Inventory admits at most1024 org setup rows; one additional bounded row can be
fetched only to refuse overflow. After each bounded fetch, the shared budget
enforces16MiB cumulative accepted raw native text/BLOB bytes across inventory
and required admission/journal reads. This is retained-byte accounting, not a
total process-memory ceiling: SQLite engine work, rejected fetched rows and
decoded/copied structures are outside that accounting. Overflow/missing/
mismatched/ambiguous/malformed/unsupported evidence refuses categorically.
Only the selected prefix's admissions/journals are established, not unrelated/
later histories. No live human, current grant, source task/SID/result or populated-J
admission follows. Full capability/task/result/session ancestry, mapping/J/run/
event/receipt/heartbeat and current-use closure remain NEXT serial units before
any producer; K2a2 is incomplete. No mount/OrgState/DDL/reference/cache/recovery/
migration/selector or public/CLI/TS/auth/permission/dependency/hook change.
K2a1 populated/reserved refusal INCLUDING validate_data=False, create-org I,
document history, disabled K0 and unavailable K1 current resolution stay intact.
Python units RETIRED; integration INCLUDING callback SKIPPED24342; behavior/
security/migration/negative/mutation/repetition/protected proof UNEXECUTED/
FOUNDER-WAIVED139429/430. Source/static evidence is not behavioral acceptance.
Fresh FULL independent review then same-final-head scoped SOURCE QA return to
sole ROOT10693; no operational action or trial renewal is authorized.


## Retained mapping history and setup links — K2a2b2

Sole ROOT TASK10693 step53 / Founder THR139seq562/559/329 adds unmounted
`coding_mapping_history.read_mapping_history`. Caller admission of the complete
native/J structural schema and one coherent raw-value read snapshot/connection/
lock precede this SELECT-only call. It neither starts nor ends a transaction.
The selected native mapping ID resolves its complete same-org/release generation
prefix, never the current default. All ten native columns and original typeof
labels are retained, with full saved mapping bytes/digest, original complete
command/digest/key, strict INTEGER generation and expected_generation CAS,
original time and operation principal independently compared. Attribution follows
`WorkflowTemplatePrincipal.operation_principal`: agent:<issuer.principal>,
separate from raw role IDs and human:founder issuance provenance. Missing/gapped/
forked/conflicting operations refuse; no newest-row or same-digest fallback.

For each required mapping, its actual complete five-column admission matches the
original command digest/agent operation principal/capture namespace/generation/
ID. Its historical twelve-column publication journal matches full snapshot bytes/
digest/profile fence/expected generation/cache_installed and original nullable
owner. Shipped `read_saved_mapping_record` checks complete canonical mapping/
command/adoption/M grammar, setup prior-source and adoption times, repository
radius and all binding/adoption/capture pin equalities. Each M.setup resolves by
setup ID AND full canonical bytes to one genuine issuance.setup subtree, then
its complete earlier issuance/admission/publication prefix. The private native
setup composition shares the existing history owner; wrapper hash is distinct
from setup hash. Founder issue/withdraw semantics and authentic later withdrawal
remain historical facts; this read never restores a grant. No current pointer,
roster, cache, filesystem/store scan, adoption or remote-origin attestation.

Every projected value in all four fixed-table parameterized SELECTs gates exact
SQLite storage class BEFORE fetch: TEXT byte length via CAST AS BLOB, BLOB byte
length, native INTEGER scalar; genuine owner NULL remains NULL. Invalid/oversize
values become bounded NULL refusal sentinels with original typeof evidence, not
coercion/truncation. Per text/BLOB value at most1MiB; each mapping/setup inventory
at most1024 rows plus one bounded overflow fetch solely for refusal. Across the
whole composed call one shared budget limits8192 accepted native rows,32768
traversal steps and16MiB cumulative accepted raw text/BLOB bytes after bounded
fetch. Call-local indexed inventory/verified history can avoid repeated reads;
no per-root/recursion budget reset. SQL engine work, rejected-row and decoded/
copied structures are outside this accounting; no total memory ceiling claim.
Existing `read_setup_issuance_history` signature/result and retained semantics
remain unchanged; its established smaller inventories fit these added call caps.

Return values establish complete inventory grammar/attribution/operation
uniqueness and selected mapping-prefix admissions/publications plus the required
setup issuance prefixes only. They do not authenticate actual issuer task/SID/
policy/source_rule/current grant/capability/J graph or live store observations.
Full capability/native task/result/session/ancestry/J/run/event/request/receipt/
contributor/heartbeat/current-use/recovery/cutover readers still precede EVERY
producer; K2a2 remains incomplete. No mount/__init__/OrgState/schema/reference/
cache/recovery/migration/selector/producer/public/CLI/TS/native/auth/permission/
dependency/hook change. Populated/reserved coding refusal INCLUDING
validate_data=False, create-org I, document history, disabled K0 and unavailable
K1 current resolution remain intact. Root retains K2a2–K6 and genuine-agent/
two-org/override/backup-copy operational delivery. Accepted C01/C03/C09/C14/C15/
C16 and appendix variants remain source-scoped; no new case study/execution.
Python units RETIRED; integration INCLUDING callback SKIPPED24342; parser/SQL/
product/security/negative/mutation/repetition/protected proof UNEXECUTED/
FOUNDER-WAIVED139429/430. Static lint/source assessment is not behavioral proof.
Fresh FULL independent review then same-final-head scoped SOURCE QA return to
sole ROOT10693; no maker verdict/merge/operational action or trial renewal.


## Retained native capability ancestry — K2a2b3

Sole ROOT TASK10693 step56 / Founder THR139seq562/559/329 accepts capability
encoding contract SHA25638d80c7a4cc7a3283fdea37dd6f21fb366df9c2eba5fc47415ebe2061051fc7f
following independent DESIGN PASS11478.
The former standalone capability entry (retired by THR-336 cleanup B) added the retained capability
closure after the earlier K2a2b1/b2 checkpoints. Their historical descriptions
of then-missing capability readers remain history; full K2a2 is still incomplete.

A selected actual authorization ID resolves all seven native columns: ID=P.id,
namespace=org/{org}/coding-capability/{P.id}, INTEGER revision1, complete canonical
P BLOB, full-P SHA256 TEXT, literal workflow-coding-capability@1 source pin and
exact P.created_at TEXT. ID/namespace/digest aliases conflict rather than act as
fallbacks. Each P's OWN complete five-column native admission matches its capture
ID/org publication namespace/INTEGER generation, H(complete P) request_digest
and historical agent:<P.issuer.principal> operation attribution. Neither parent
capture nor original source_admission_id substitutes for a child's admission.
H(P) is finite; capture.grant_digest still hashes the complete upstream P or U.
Historical attribution does not authenticate a currently acting source/service.

The existing pure saved reader validates the selected complete canonical P/U/Q
ancestry once, including immutable source ownership/admission, level/action,
component/argv radius attenuation, refinements, queued-null versus bound SID
and effect subject equalities. Every embedded P must then resolve to its OWN
native row with byte-identical complete P, exact envelope, own admission and
historical publication capture. Terminal U resolves by setup ID AND complete
canonical subtree bytes to the actual containing issue plus complete preceding
issuance/admission/publication history. U ID is not an authorization row alias;
H(U) is not H(issuance wrapper). Terminal original ISSUE Q stays intact. Missing,
duplicate/conflicting/cyclic/cross-org/wrong-type/mismatched evidence refuses
with one category, no private bytes or SQL diagnostics and no partial history.

Caller must admit the complete native/J structural schema and own one coherent
raw-value read transaction/connection/lock. Fixed parameterized SELECTs only,
no transaction control. All new/reused projected values gate exact SQLite storage
class and byte length BEFORE fetch; TEXT uses BLOB byte length including NUL
suffixes/multibyte characters. Original typeof/refusal sentinels and genuine
nullable journal-owner NULL survive; no coercion or truncation. Each variable
value is at most1MiB. One shared whole-call budget permits8192 accepted native
rows,32768 traversal steps,16MiB accepted raw TEXT/BLOB bytes, setup inventory1024
and selected capability ancestry64. One bounded overflow fetch only refuses.
Call-local setup caching retains complete histories; no recursive budget reset.
Enclosing/decoded saved bounds remain and can refuse before64 nodes. These raw
byte limits do not bound total SQLite/process/decoded-copy memory.

`CodingCapabilityHistory` retains source-to-selected native capability facts,
all seven columns/original typeof/matched own admissions, and actual setup issue
history. Later withdrawal preserves history without restoring any grant. No
current pointer/cache/roster/store/object/network is read. Necessary timestamp
equalities/order do not prove actual mint order, source execution, native
allocation/task/SID/result/assignment/ancestry/policy, acting-service ownership
or full J graph. Complete native source/action-claim/task/session/result/policy,
run/context/binding/activation/event/replay/request/receipt/contributor/heartbeat,
current-use/recovery/cutover readers still precede EVERY producer. No source-rule
verifier, current permission, genuine launch or provider effect follows.

Existing setup/mapping APIs and source owners are unchanged; their bounded
private composition suffices without a new helper or owner edit. No mount/
__init__/OrgState/producer/schema/reference/cache/recovery/migration/public/CLI/
TS/native/auth/permission/dependency/hook change. Populated/reserved refusal
INCLUDING validate_data=False, create-org I, document history, disabled K0 and
unavailable K1 current resolution remain intact. Original contract9f0cab1c,
appendix5a1baa49/cases17d50aa2 stay byte-preserved; only the four accepted native
envelope/own-mint/full-ancestry/history-and-bounds variants are appended to task
case evidence. Python units RETIRED; integration INCLUDING callback SKIPPED24342;
all SQL/parser/product/security/negative/mutation/repetition/protected executable
proof UNEXECUTED/FOUNDER-WAIVED139429/430. Static/source assessment establishes
no behavioral or test-authoring PASS. Fresh FULL independent reviewer then
same-final-head scoped SOURCE QA return to SAME root, with actual lint/static
checks, normal publication/hooks and manager guarded merge. Root retains full
K2a2–K6 and real-agent/two-org/override/backup-copy operational acceptance; human
trial remains retired and no live operation is authorized.


### Retained native source identities — K2a2b4

ROOT10693 step60 / Founder139562/559/329 accepts TASK11484 appendix
4ee1d1819d3b58ff1350b192d6438fa8ed8bf99ba7cc06abfb0fe315fb4312e1/cases
f55f71a1db09cf708dbad083cd8c955cd5241cf5f244586eaa3b19d7909c24ae after DESIGN11485.
Unmounted `coding_source_history.read_source_native_records` composes genuine
source-level P and complete native P/U/own-admission/publication history, sharing
one call budget/setup cache with the existing unchanged public readers. It returns
exactly immutable capability_history, source_task_record, ancestor_task_records,
session_start_audit_record and same_session_result_records.

Complete27 task/18 result/6 audit columns retain native storage classes/NULLs,
empty free text, all UTF8/JSON bytes, original timestamp spelling and finite REAL
cost. Source/parent-to-NULL rows are TODAY'S coherent records; ancestry includes
source within20 and follows no revisit alias. Missing/cyclic/foreign-team ancestry
refuses. The original source task/principal/SID selects exactly one native
manager_decision session_start under its closed owner grammar and the entire
bounded same-SID result inventory. Selected allocating INTEGER/full result must
match the source tuple and full closed workflow_start command/INITIAL work radius, never
latest result/action label alone. Nonallocating NULL selection proves neither
original callback absence nor absence of a later callback. Current assignment/SID,
tracker reconstruction, source admission/claim/current policy are separate facts.

Caller independently admits complete native/J structure and holds one raw-value
connection/transaction/lock; fixed parameterized SELECTs only, no await/transaction
control/DTO/default/converter. Original typeof/native byte gates precede fetch,
including multibyte/NUL suffixes; each new native row's combined variable bytes
must fit remaining budget. Singleton keyset pages renew that gate; bounded task
uniqueness probe prevents LIMIT1 conflict masking. Every fetched/rejected/overflow
candidate shares8192 rows/32768 steps/16MiB raw bytes,1MiB per value,P64/setup1024/
source20. Nullable/empty/finite-REAL accounting does not weaken existing mandatory
setup/admission validation. This is not a total process/SQLite/copy memory bound.
Category-only coding_source_history_invalid returns no partial records/private SQL.

Fixed callback C0/source C1 captures and independent historical consumer remain
unimplemented here: independently admitted C0/C1 compare exactly25 named fields
and preserve both timestamp observations only at the first boundary; ALL27 C1=C2
must agree after preflight, so intervening heartbeat refuses with zero partial
coding allocation/debit/publication. Full27 replay and version-aware heartbeat
handoff remain mandatory after bootstrap. Complete captures/J/native/authority/
invocation/Pause/move/host/recovery/cutover consumers must precede EVERY producer.
No capture/native writer/public mount or live authority follows. F–J/refusal,
create-org I/document history, disabled K0 and unavailable K1 remain unchanged.
FIRST FULL independent reviewer, same-final-head scoped SOURCE QA, static local
all/hosted lint, normal hooks/nonforce push and manager guarded merge remain.
Python units RETIRED; integration INCLUDING callback SKIPPED24342; all SQL/parser/
product/native/security/negative/mutation/repetition/executable proof UNEXECUTED/
FOUNDER-WAIVED139429/430. Root retains K2a2–K6 and operational acceptance.

Native result `learnings` is nullable free TEXT, inserted unchanged by its owner:
NULL, empty, prose and UTF8 bytes remain exact in EVERY same-SID result. Only
owner-serialized JSON columns undergo JSON validation; all native storage/UTF8/
prefetch per-value and shared-byte gates remain. The selected allocating callback's
full original work repository/object-format/base/paths matches the INITIAL source
P exactly, taken from the first node of the already validated complete native
source-to-selected lineage. Same-issuer source refinements may narrow paths and
retain that original callback; the selected P and all parent attenuation checks
remain intact. A callback matching only a narrower child, conflicting identity,
missing native ancestor or widening refuses; no caller-picked ancestor, broad
subset substitute, extra query, historical rewrite or current grant follows.

### Original source-capture history — K2a2b5

ROOT10693 step63 / Founder139562/559/329 selects accepted TASK11484 appendix
4ee1d1819d3b58ff1350b192d6438fa8ed8bf99ba7cc06abfb0fe315fb4312e1 and cases
f55f71a1db09cf708dbad083cd8c955cd5241cf5f244586eaa3b19d7909c24ae after DESIGN11485.
Unmounted `coding_source_admission_history.read_source_admission_history` consumes
the fixed `coding_source_admission` / `workflow-coding-source-admission@1` audits.
It returns immutable original source/callback captures, explicit INITIAL native P
and native identity links, and allocating full-decision fingerprint. Selection by
authorization_id keeps the complete selected attenuation but never substitutes a
refinement's own mint admission or a mapping capture for the original source P.
The existing five-field native identity API and its free-text learnings/INITIAL
work-radius behavior remain intact through private shared-budget composition.

Closed phase/owner/claim/budget and lossless typed27-task/18-result rows retain
NULL/empty UTF8 bytes, strict signed INTEGER and finite binary64 bits, complete
ordered original parent-to-NULL ancestry, original command and raw native audit
JSON bytes (which need not be canonical). Native immutable task identity/parent,
full result/decision and genuine unique manager_decision session-start links are
checked separately from today's mutable assignment/SID/counters. Allocating C0
and C1 compare exactly25 named load-bearing fields in every source/ancestor row;
both original updated_at/last_heartbeat observations remain independently valid
and retained. Nonallocating captured NULL means absence at that admitted boundary,
never absence of later callbacks or allocating permission. Source claim/invocation
ID/frozen limits are retained facts; actual invocation/Pause and policy proof is
still separate. Zero max_revise_rounds keeps its native meaning.

One coherent caller-owned raw SQLite transaction/lock; SELECT only. Complete
bounded fixed-action audit inventory exposes duplicate/conflicting/foreign owners
without JSON-selection predicates or latest-row fallback. Native typeof and each
row's remaining row/byte ceilings gate payloads BEFORE fetch. Shared8192 fetched
candidates/32768 traversal steps/16MiB byte budget includes conservative decoded
byte copies, with1MiB per value/whole raw audit, source20/P64/setup1024. These are
not total SQLite/process/JSON-object memory limits. Missing required captures
raise coding_source_capture_unavailable; invalid evidence raises category-only
coding_source_history_invalid, without private details or partial return.

This delivers the historical capture consumer only. Callback/source capture
WRITERS, direct mapping-history capture selection, C1=C2 ALL27 writer equality,
full J run_started/source-baseline/replay/native meaningful-writer and heartbeat
bridges, actual invocation/Pause/move/host/terminal/outer cleanup, historical and
current policy/source_rule/base/permission and recovery/cutover readers remain
mandatory BEFORE EVERY producer. No J validator, complete source authorization,
valid-run Boolean, native/public/CLI/TS mount or producer permission is supplied.
F–J/populated/reserved refusal including validate_data=False, create-org I,
document histories, disabled K0/unavailable K1 and protected owners stay unchanged.
FIRST independent FULL review, then same-final-head scoped SOURCE QA, then SAME
ROOT10693; static local all/Source Boundary Lint/Web Lint(Node24), normal hooks,
nonforce push and manager guarded merge remain. Python units RETIRED; integration
INCLUDING callback SKIPPED24342; SQL/parser/product/security/protected/executable
proof UNEXECUTED/FOUNDER-WAIVED139429/430. Root retains K2a2–K6, real-agent/two-org/
override/backup-copy operational acceptance. No live action or trial renewal.

## Literal text and recipient intentions (THR310 seq3/13)

All Founder-authenticated writes, including an unbound agent-launched CLI, reject
unknown/nonparticipant body intentions with422 and eligible current-name/ID guidance.
Genuine Former anywhere in To/body retains409 before body422; unknown explicit To
retains404 and unresolved aliases retain503 under naming failure. Preserve native
structural/auth/binding/lifecycle/file errors. To alone selects participants (plus
a genuine agent composer). BODY suggestions are eligible selected prospective
agents in a new thread, current participants in an existing one; Founder is human,
never an agent participant or BODY suggestion. Manual `@founder` remains valid.

Validated agent writers retain compatibility; CLI stderr describes ignored tokens
and canonical narrowed targets or conditional fallback: recipients minus speaker
outside an exchange, frozen cohort intersect recipients minus speaker inside one,
possibly empty. Prior catch-up is independent; pending_replies proves neither
audience nor storage/launches. Direct agent API/internal authors receive no warning
channel (accepted limitation). Complete valid JSON-only bindings count for CLI
warning/upload attribution; partial/invalid bindings retain native refusal. No
response warning field/header/auth change or preflight reservation is introduced.
Founder-only suppresses new selection while preserving obligations/prior catch-up;
Founder+unknown differs, and self-only/quote-only use ordinary conditional fallback.

Only start, finite whitespace, or `(` `[` `{` ASCII single/double quote opens an
unescaped ASCII token. Explicit physical lines with0–3 ASCII spaces then `>` are
literal; unprefixed lazy continuation and four-space indentation are outside this
quote rule. Top-level unclosed fences mask to EOF; quoted ticks/fences cannot own
later notes. The precise finite whitespace/code grammar and examples are in the
identity-names core spec's THR310 section; this is not a full Markdown parser.
Nonblank authored bodies remain exact through storage, including controls,
indentation, CRLF/bare CR and trailing whitespace. The existing strip emptiness
predicate and attachment-only null outcomes remain; subjects/history are unchanged.

Forwarders quote every physical source line/header/blank/marker. Generated source
separators may become LF; notes remain verbatim, including CLI note-file newlines.
CLI's fully serialized quoted excerpt is at most4096 UTF8 bytes, metadata/prefixes/
newlines/marker included; separator and note excluded. Reserve the quoted marker
and retain the longest valid source prefix. Web retains its last-message selection
and size policy. Raw occurrence ranges keep duplicates; admission spellings dedup.
Insertion replaces only the prefix through caret, preserving suffix/spaces/focus.
Thread-body rendering styles only proven exact raw intervals, noninteractively;
ambiguous transformations stay plain, code/Mermaid stay undecorated, task/KB defaults
and historical delivery stay unchanged. No render-time naming or recipient inference.
Shared data is protocol/thread-mention-corpus.json (51 lexical +13 write-path rows).
Public-unexposed mentions_json, authentic debt/outage and genuine task/dream/callback
proof require actual evidence and cannot be inferred from static/mock checks.

Thread detail stacks its conversation/composer and properties below the medium
breakpoint. Properties and participant controls remain reachable in the detail
scroll area. At desktop widths the properties retain their fixed rail. Resizing,
changing locale and toggling the sidebar preserve the mounted composer, draft,
attachments and selection without submitting a message. The transcript and
composer share continuous side padding between 14px and 28px. Leaving detail
still follows the existing inbox scroll and per-thread draft rules.

The private Sub threads components in `features/threads/SubThreads.tsx`
are not mounted on the ordinary route. `DiscussionPanes` keeps the conversation
and properties mounted. On a phone, Thread details scrolls the properties into
view and Back to conversation returns focus to the original composer. If
the composer cannot take focus during a pending send or while attachments
are frozen, focus returns to the Thread details button in the conversation.
Place `SubThreads` after Participants and before Linked Tasks. Without a
verified `setup` source the launch control is absent. Each row opens a
separate discussion. Hide and Escape return focus to that row even if
it moved. If a focused or open row disappears, focus returns to the
section heading. The list and properties
scroll only as needed to reveal focus, preserving the conversation's position.
A reader at the end follows new replies. A reader who scrolled up
keeps that position on reopening the same discussion.
Stop can appear or disappear independently of a reply. If the header
wraps differently, keep the latest reply in view for a reader at the end.
For a reader farther up, preserve the scroll offset in the unchanged
transcript as long as that offset still fits.

Supply only currently verified, detached inspections from one continuous
scope. Reply counts exclude the question and summary. Details lists the lead,
invitees and cited reply numbers in the lead's order. A stopped discussion
shows its partial transcript. A failed summary leaves the replies readable.
The section drops removed rows and their reading positions. The source must
withhold denied or unverified rows, reject late responses and unmount the
section on a scope change. A version orders updates to a present row only.
It cannot establish access or authorize a return.

Stop requires a separate entry in the private `stops` map for that child
and the exact integer version on display. Keep the same control object for
one uninterrupted offer. Withdraw it on loss and supply a fresh object on
reauthorization. Inspections alone and terminal rows never offer Stop.
A press on Stop opens confirmation only if the same offer remains
available through release. If the version changes, the control is
replaced or the offer disappears, release cannot open a confirmation
for a new offer, even on the same discussion at the same version.

Keep discussing, Close and Escape dismiss only the confirmation and return
focus to Stop. Moving the row or ignoring an older or duplicate inspection
keeps the choice open. A newer version, replacement control or loss of Stop
discards the choice and focuses Hide without losing the reader's place.
A deliberate confirmation consumes that offer once and passes its child
and version to the local recipient. The viewer waits for verified facts
to show a stopped prefix, with no summary. The issuer remains responsible
for continuous authorization, admission and receipt.

The optional private launcher opens a blank question and unchecked
invitees. Only a sole eligible lead is preselected. Choose a lead by
permanent ID to review the permitted text and select from the invitees
shared with that lead. Changing the lead clears the selection and preview
but keeps the question. An incomplete review, invalid question or empty
audience keeps Start disabled. The presentation issues no Start or Stop
command.

The producer owns the cutoff at opening, continuous access and immediate
withdrawal. Supply immutable verified inputs. Bind each preparation and
each selected read before delivering its result. A read must have one
issuer, linked pages, ordered speakers and text, correct UTF-8 byte
offsets and an explicit end. The projection checks completeness only.
Never fill gaps from it or the main transcript. New main messages can
trigger a notice without changing the open review.

An opening consumes its prepared input. When none is available, the next
click requests a fresh one. Dismissal retires pending callbacks and keeps
an already verified unused offer in the same scope. Remove setup on loss
and unmount the section on scope change, even if the IDs return unchanged.
Reauthorize the neighboring discussions separately. Closing setup returns
focus to its launcher or, if removed, to the section heading. The parent
must restore focus to a visible control if it removes the whole section.

Only the inner transcript follows messages and reply activity. It opens at
the latest message even as a restored draft grows. Scrolling up pauses
following. Reaching the end of the actual conversation or successfully
sending in this conversation resumes it. A taller pane or a disappearing
typing indicator can also bring the end into view.

As the width changes, a fitting conversation or a reader following the end
stays at the end. A reader at the top of a scrollable transcript stays there.
Otherwise the first visible turn keeps its offset, even if only a few pixels
remain. If the turn shrinks out of view, its last line stays visible and the
original offset returns when space allows. Temporary space below the last
row lets the reader keep that position. Reaching the edge of this space
does not resume following.

An open attachment preview suspends automatic positioning and preserves
the reader's intent. Closing the preview restores focus to its opener, but
the pane may still have a temporary viewer range. Once the preview is closed
and the pane's `data-viewer-range` marker is gone, `useTranscriptPosition`
remeasures the conversation, excluding temporary space. A reader following
the end catches up with new messages. A paused reader keeps their place
unless they reach the real end. Scrolling during release takes precedence.

The composer (THR-376) sits in the same 768px centred column as the transcript
under a top border; it keeps the auto-growing textarea, attach, @mention, Stop
(abort every in-flight reply, shown with visible "Stop" text) and send controls,
and adds a localized hint line that hides when the composer is narrow. Pending
attachment chips above the box show the file name, the selected `File`'s size
(shared `formatAttachmentSize`, locale-formatted number; no server field) and a
remove control.

<!-- TASK11932 current-ancestor correction and owner support boundary -->
**Historical TASK11932 checkpoint.** Seq640 removes this producer/worker path;
its unresolved finding and rejected R2 proposal stay history, not a prerequisite
or a runtime cleanup/security PASS. The active contract above controls.

Every selected source ancestor now revalidates its OWN saved operation and
original mapping against current admission before object work and again in the
writer. One bounded iterative traversal shares the native owner and mapping
selection; historical containment never substitutes for current admission.
P1 minted under M1 cannot authorize P2 under newer M2 while P1 is revoked; deeper
stale ancestors also refuse. Original GET/replay keeps original identities and
returns revoked metadata without recapture; an eligible initial source under U
is independent of that revoked lineage.
TASK11927's preflight ownership finding remains OPEN: the current request does
not durably retain worker/process/private-storage obligations through refusal,
cancellation or org close. A concrete private ownership support delta is returned
to ROOT10693 before dependent persistence/lifecycle edits. No cleanup, restart,
security or cancellation guarantee follows from this source correction or lint.
SAME PR1083 remains incomplete OPEN DRAFT and unmerged; independent FULL review
and same-final-head scoped SOURCE QA are still required. Python units RETIRED;
integration INCLUDING callback SKIPPED24342; behavioral/security/cleanup proof
UNEXECUTED/FOUNDER-WAIVED139429/430, never PASS. No live operation follows.
<!-- /TASK11932 current-ancestor correction and owner support boundary -->

<!-- K3b native development: TASK12023 / ROOT10693 step91 -->
## Disabled first-development native ownership (K3b)

Historical K3b (retired by cleanup B): the CodingDispatcher was mounted beside
the old coding start owner. The following records that retired delivery. Actual
owned routing, queue admission and TaskInvocation use the explicit `coding`
owner; source-wait and carrier remain structural. Both global start/callback
readiness and actual coding queue/dispatch admission remain unconditionally
unavailable before SID/host effects. No caller/config readiness Boolean exists.
This source slice does not enable the coding engine or allocate a next stage.

The first-development journal pairs full native rows with session_bound,
launch_reserved, actual handle/PID launch_observed/host_reconciled, own INTEGER
callback_recorded, terminal_recorded and late cleanup_settled observations.
Callback alone cannot complete or advance. Real terminal success still waits
for tracker/reconciliation/task-tail/root-worktree-batch/settle_live closure.
Original captures remain unchanged; unknown teardown retains the same owner.
The fixed native coding_task_heartbeat audit overlays exactly last_heartbeat and
updated_at under the actual queue worker lifetime. Unattributed full-row drift
and unsupported stage/control/cancel/retry/successor mutations refuse.
Complete mixed saved/native/J/schema(data=False)/cold/reopen/recovery/drain
consumers use the same closed first-development reader and full27 task equality.
New native `coding` journal values require compatible code, including on empty J.
F–J DDL/reference bytes and ordinary native owner/permission/host meanings stay.

The consumed development supplement pins original brief/repository/object format/
fixed base/paths and actual run/attempt/task/role/generation. The agent uses its
existing authorized tools; references grant no access or inspection assertion.
Head remains absent until genuine output. The final callback belongs to that
actual task/SID; no unavailable staging/advancement command is advertised.

Independent FULL code review then same-final-head scoped SOURCE QA remain
required. Local all and hosted Source Boundary Lint/Web Lint(Node24) are static
only. Python units RETIRED; integration INCLUDING callback SKIPPED24342. All
behavior/SQL/parser/security/race/rollback/negative/mutation/red-green/repetition/
native-build/E2E/protected/executable/test-authoring proof is UNEXECUTED /
FOUNDER-WAIVED139429/430. K3 control/recovery and K4–K6 plus actual agent/two-org/
override/backup-copy acceptance stay ROOT10693-owned. No live operation follows.
<!-- /K3b native development: TASK12023 / ROOT10693 step91 -->

<!-- K3b four-finding correction: TASK12029 / ROOT10693 step92 -->
The K3b correction separates fresh launch from the original admitted owner's
callback. Once enabled by the still-missing whole-engine prerequisites, a genuine
running owner may submit its first full INTEGER callback after root Pause;
cancellation, foreign identity, stale ownership or revoked current authority
still refuse. Launch hold/capacity/session-list checks are not callback admission.
Exact historical callback replay is read-only, including while readiness is false.
Fresh callbacks and all coding launch entrypoints remain unconditionally disabled.

Bootstrap run_started stays literal event@1 and retains its original authority A.
Native lifecycle event@2/internal-command@2 adds a closed native-admission@1
observation at session_bound and callback_recorded: the actual full authority B
capture/publication, original native invocation/Pause, bounded causal task/move
closure, effective bindings, original limits and launch-only capacity facts.
Independent saved/native/current/cold/schema(data=False)/recovery/drain readers
reconstruct source-time predicates; today's roster or the unchanged bootstrap
capture cannot substitute for original dispatch or callback admission. Unsupported
old native events/heartbeats lacking these proofs refuse without rewriting bytes.

Before the first coding heartbeat, the actual queue worker prepares its real
TaskInvocation. Heartbeat@2 carries that native entry's invocation/claim and native
Pause admission generation; current task SID may still be null. The same identity
survives real SID binding and worker retirement. No synthetic claim is replaced;
ordinary duplicate delivery retains native ownership and teardown semantics.

Native cleanup consumes the actual committed close disposition and final move
release observation. Every development cleanup independently joins original
invocation/claim/task/agent/SID/owner/fingerprint and sticky uncertainty. Null,
foreign, unknown, missing close, failed save/release or retained unknown journals
cannot certify safe settlement. Positive removal requires owned close evidence;
missing-owner gaps retain the original owner and uncertainty. Ordinary close,
deferred ownership and exception ordering remain native; no host protocol or
persistence mechanism is added. F–J/Pause DDL and references remain unchanged.

These are disabled source corrections. Runtime case results remain MISSING;
Python units RETIRED, integration INCLUDING callback SKIPPED24342. Behavioral,
security/race/rollback/negative/mutation/red-green/repetition/native-build/E2E/
protected/executable-QA/test-authoring proof UNEXECUTED/FOUNDER-WAIVED139429/430.
Fresh FULL independent review then same-final-head scoped SOURCE QA return to
ROOT10693; K3 controls/recovery/K4–K6 and operational acceptance remain root-owned.
<!-- /K3b four-finding correction: TASK12029 / ROOT10693 step92 -->


<!-- K3b native service attribution: TASK12034 / ROOT10693 step93 -->
Native lifecycle event@2 service attribution is independently fixed to
`service:coding-dispatcher:` plus the authenticated org. The saved reader requires
both the event column and operation principal to equal that value and derives
the deterministic event identity from it. Recomputed keys/digests/pointers cannot
admit a foreign service, agent principal or another org's dispatcher. Genuine
worker/source evidence.origin and original native claim/admission/callback/cleanup
proofs remain separate and independently checked. Valid dispatcher history keeps
its original meaning; unsupported attribution refuses without rewriting history.
The common saved/native/J/schema(data=False)/cold/reopen/recovery/drain readers
apply this same check. All coding readiness remains false before SID/host effects.
Runtime observations MISSING; Python units RETIRED; integration INCLUDING callback
SKIPPED24342. Behavioral/security/negative/mutation/red-green/repetition/native-build/
E2E/protected/executable-QA/test-authoring proof UNEXECUTED/FOUNDER-WAIVED139429/430.
Fresh FULL independent review then same-final-head scoped SOURCE QA return to
ROOT10693; K3 controls/recovery/K4–K6 and operational acceptance remain root-owned.
<!-- /K3b native service attribution: TASK12034 / ROOT10693 step93 -->


## Task discussion API (THR-441)

Task detail, list and roots expose `discussion` with `root_id` and `kind`
(`none`, `native`, `manual`, `unavailable`). A destination adds `thread_id`
and `archived`. Manual links carry current `delivery` and any withholding
`reason`. The native dispatch and origin fields keep their existing meanings.
Thread tasks include [manual metadata](features-and-invariants.md#founder-task-discussions-thr-441).
Thread detail and paged messages expose `discussion_card` on the exact Founder MESSAGE.
Plain `threads show` and archive Markdown include the frozen selected and root
IDs, statuses and links at that sequence, even without authored text. A shared
ID appears once as the root. Neither reader copies card headings or summaries.
Page through its receipt sequence when needed. Delayed SYSTEM messages keep
`system_payload.kind_tag=task_discussion_result`, `root_id` and `status` with
a separate message-level `root_href`.

Use the existing Founder bearer without agent, invocation or session bindings.
All three calls use `/api/v1/orgs/{slug}/tasks/{task_id}/discussion` and
no-store responses.

1. POST `/preview` with a string `question` and either `new {subject, agent_ids}`
   (permanent IDs) or `existing {thread_id}`. An empty or whitespace-only
   string means no authored body. All other text is preserved exactly.
   This exception applies only to task discussions. Check eligibility, audience,
   absent owner, selected and root cards, permanent whole-tree warning,
   later internal history access and inline or delayed outcome. Only an
   eligible preview returns a digest and Unix-second expiry five minutes out.
   `audience.agents` lists all participant IDs. Optional `audience.inactive_agents`
   marks completed retirements in the existing thread's reader list. At least
   one agent needs an active definition and workspace. Any unresolved ID or
   an entirely inactive roster returns `agent_unavailable`. New threads require
   every chosen agent to be eligible. A classification change invalidates
   confirmation. Only eligible agents receive the arrival. Delayed delivery
   skips the confirmed inactive IDs and withholds on a later retirement.
   A former name anywhere in the message takes precedence over unknown
   mentions on preview and confirmation. HTTP 409 `former_name` provides
   `current_name` and `canonical_id`. Edit the draft and preview again.
   Other changes to confirmation facts can return HTTP 409 `preview_changed`.
2. On explicit confirmation POST to the base path with the same draft,
   `preview_digest` and `request_key` formed as `<expires_at>.<random UUID>`.
   Persist the key with the selected task and org before sending. Changed
   preview facts, expiry or a daemon restart require a new preview. A 409
   `already_linked` identifies the winner. Keep the losing draft unsent.
   An identical retry returns the original receipt even after expiry.
   Changed commands cannot reuse a key.
3. After an uncertain response GET `/receipts/{key}`. A committed receipt
   gives the thread, selected and root IDs, Founder message ID, sequence
   and original delivery decision. While the operation may still commit,
   `uncertain` means retain the draft and check again. Only a serialized
   read at or after expiry can return `absent`. A backward clock adjustment
   cannot reopen the expired preview. Preview and confirm again before
   any new send. A transport or evidence error never proves absence.

The API mirrors in `web/src/lib/api/tasks.ts` are `previewTaskDiscussion`,
`commitTaskDiscussion` and `getTaskDiscussionReceipt`. The [thread contract](contracts/threads-and-naming.md#manual-task-discussions-thr-441)
defines the disclosure and delivery rules.

### Task discussion UI (THR-441 slice 4)

- **Entry points.** Task detail shows **Discuss task** in the header when
  `discussion.kind` is `none`, **Open thread** when the task or any task in its
  tree has a destination, and **Discussion unavailable** with its reason and a
  Retry (re-read only) when the association cannot be verified. The Tasks list
  shows **Discuss task** only in an empty Thread cell of a `none` root. It is a
  sibling button in the cell overlay, never nested in the row link, so row
  navigation and the thread-link overlay are unchanged. When a task carries the
  `discussion` projection it decides the Thread column, the detail rail and
  Group by thread: `native`/`manual` show `discussion.thread_id`, while `none`
  and `unavailable` show no link (never an origin or dispatch fallback). Only a
  record without the projection (older daemons) falls back to the native origin
  fields and shows no action.
- **Narrow screens.** Below 768 px each Tasks row reflows to two columns, and
  the thread-link or **Discuss task** overlay drops to its own labelled
  **Thread** line under the row (44 px touch target for the action), so both
  stay reachable by touch and keyboard in every locale. The responsive rules
  target `.tasks-row-link` / `.tasks-row-overlay`, not the DOM nesting.
- **One composer.** `features/tasks/DiscussTaskDialog.tsx` serves both entry
  points. New thread preselects the task's assignee when it is in the agent
  roster and defaults the editable subject to the localized task ID
  ("Discuss TASK-…"); brief text is never copied into a subject. Existing
  thread searches the loaded open thread pages by subject or ID. A failed
  first page or **Load more** shows a localized error with **Retry** (the
  list owner's `retry()`), keeps loaded rows, search, selection and the
  message, and disables Load more until the retry succeeds.
- **Optional Message / 消息.** The selected step opens in a new tab. The
  composer identifies the permanent whole-tree link and later history access.
  Readers, inactive participants, guest seats, absent assignee and conditional
  delivery appear beside the destination controls. Ended seats are separate.
  No preview panel or second confirmation appears. Only the current eligible
  automatic, debounced, read-only check enables **Create thread and send** or
  **Link and send**. Returning to old input requires a fresh check. Cancel
  commits nothing. Web blocks older responses with a non-ID selected or root
  heading, inline summary or fallback label before sending.
  Checks renew automatically up to three times per unchanged draft. After
  that, expiry disables submission until **Check again** succeeds. A result
  already expired by the device clock offers that action without looping
  and keeps submission available. The server enforces expiry.
- **Recovery.** Before sending, the exact command is stored in `localStorage`
  under its stable target identity (`browser` or desktop `kind:id`), org,
  selected step and request key, so tabs never overwrite each other and
  another Host never sees or resolves it. Pending and undelivered forms retain
  only the active destination’s inputs. Switching to an existing thread leaves
  the stored subject and agents empty. A new thread stores a null thread ID.
  Recovery and refused drafts use the server’s whitespace rules, including
  U+0085 and U+001C–U+001F. Blank messages have no text block or Copy action.
  The command keeps the exact input for proof and receipt matching.
  A definitive refusal (a 4xx other
  than 408 or 499, or a coded 503) clears only that record, keeps the text and
  shows the reason. `preview_changed` and `already_linked` require a fresh
  preview. A blank refusal leaves any other saved text intact.
  Refused nonblank text is kept **per tab**
  (`refusedDraft.ts`): synchronously after the commit response, at most one
  draft per target, org and selected step is written to `sessionStorage`
  (never `localStorage`, no locks, listeners or cross-tab coordination; a
  duplicated tab gets its own copy). It holds only the active destination's
  draft fields (subject and agents or thread ID, plus the message), never the preview digest, request key or command.
  `org_secret_content_refused` and `reserved_content`, from the commit or a
  preview, keep nothing and remove the tab's copy for that step, as do a
  successful send and **Discard**. Matching is by submitted destination and
  message: the tab's copy is resolved through the same path that builds the
  preview and commit body (recipients resolved to agent IDs with the current
  agent list, so `qa_engineer` and `qa_engineer, ` match) and compared with
  the body actually sent. When **Send** starts a commit whose submitted body
  matches the tab's copy, the same click synchronously removes that copy, so
  the pending command's receipt recovery alone owns that text: the dialog
  never shows both "Send not confirmed yet" and "not sent" for it, and no
  delivered copy is left after a receipt proves delivery. The existing
  pending-command write still precedes the commit request; only this new
  tab-storage work follows commit initiation, with no await or storage step
  added before it. A copy with a different destination or message, or one
  that cannot be resolved (unknown recipient, blank field), stays stored. A
  renewed definitive refusal writes the text again. Reopening
  **Discuss task** for the step in the same tab (for example after a reload)
  restores it into the composer with a localized notice and **Discard**;
  sending still needs a fresh preview and the explicit click. Choosing **Edit
  and send** on a recovery record hides that notice and its **Discard** (the
  tab's copy stays stored, untouched), and **Discard** never leaves a recovery
  record selected as the replacement source. Storage is best-effort: when it
  is unavailable or full, a failed write removes the step's older entry (so it
  is never offered as the latest refusal) and a localized notice says the text
  is kept only in the open dialog; sending and page load are unaffected.
  Nothing is restored when the tree is already linked or a stored draft is
  being edited. Cancel and close store nothing. A preview
  that shows an existing link, or a direct `already_linked`
  refusal, refreshes the task and thread views through the provider's
  `settled` invalidation (once per winner per tab) and hides **Discuss task**
  in the header and Tasks-list cell for the selected step and root it names.
  It never navigates, resends or reports the losing message as delivered.
  A former name refreshes identities and names the current name and
  permanent ID; a code-only `invalid_body_mention` uses the localized
  fallback. Any other failure is resolved by the receipt read, never by
  resending. Only the composer that sent a command, while it is still open and
  on its original target, closes and opens the thread after the commit; a
  completion that arrives after a target switch or dismissal changes nothing.
  Stored records are shown on task detail whatever the link state and inside
  the composer. Both share one resolution per command and tab
  (`discussionStore.ts`): the record is read automatically at most once per
  tab (an `absent` receipt's own switch to a saved draft does not start a
  second read), with **Check again** for more, and concurrent reads of the same record
  share one request. A receipt read (and the destination read below) is pinned
  to the generation of the target that stored the command, including across a
  401 bearer refresh (`pinnedRead`); after a target switch it fails as a stale
  read and the record stays unresolved. A different tab still reads the record
  itself. `committed` is reported in place with the thread link and refreshes
  task and thread views. It never closes a composer, discards its text or
  navigates. `uncertain` keeps **Check again**. `absent` keeps the draft as not
  sent and then reads the task again from the server before offering any
  action: a linked tree shows the winning thread (copy nonblank text or discard), an
  unlinked tree offers **Edit and send**, and a failed or unavailable read
  offers **Check again**. The offer follows the newest task data: a winner in
  the page's current task read (a linked tree never unlinks) replaces a
  stored `none`, a failing page read withdraws Edit and send, and a settled
  draft that becomes visible again (no panel in the tab was showing it) reads
  the destination once more. Edit and send keeps the stored draft until the
  composer stores its new command. The Tasks page counts unconfirmed sends and
  saved unsent drafts separately, per command, with links to each step. The
  link itself never counts as delivery, and a new send waits while an earlier
  one is unresolved. The composer on task detail belongs to the target, org
  and step it was opened for; changing any of them closes it, and the list
  composer is not shown under another target or org. It is rendered outside
  the page body, so a failed task or chain refresh (for example after another
  tab's send committed) keeps it open with its unsent text and last task
  snapshot; Send stays disabled, with a note and its own **Retry** (the
  page's Retry is behind the dialog), until both reads recover and a current
  eligible preview exists. Retry re-reads the task and chain without closing
  the composer. From its click, Send (button and handler) stays disabled
  until the latest Retry's own task and chain reads have both completed
  successfully; one held or failed read keeps Send disabled and Retry
  offered, and an earlier overlapping Retry cannot re-enable it. Other
  updates of the same task views (a saved draft's destination check, a
  progress refresh, a settled receipt) may change what is shown but never
  end Retry's hold. Retry's own reads and the saved draft's destination
  check never write the shown task views; those refresh through their
  ordinary queries, so a late, superseded read cannot replace a newer link
  (for example after the send was confirmed). Sending still needs the
  explicit Send.
- **Thread transcript.** One Founder MESSAGE anchors the frozen card,
  sequence and responder receipts. Only nonblank text gets a bubble, including
  during cardless replay. Recovery also omits empty text and copy actions.
  New inline cards show status and link without a summary notice. Historical
  headings, summaries and explicit unavailable labels remain readable. The step link opens the selected task, the top-level
  task is listed when different, and the inline outcome or the conditional
  delayed rule follows (status and link once on finish, skipped if readers
  changed or the thread was archived). Tail replay rows never move the REST
  page cursor and are not appended while REST pages remain. A replay row that
  arrives before the first REST page, a card-less Founder row that no REST
  read has returned yet (including a duplicate replayed on reconnect), and a
  live seq-bearing event without a body (which may share a read that started
  before it) are reconciled by one coalesced `/messages` read once no other
  read of that transcript is running. A pending first read is awaited; a
  failed read (including a failed first read with no page yet) is retried
  once by the next tail event or reconnect, not in a loop. Every reconnect
  also triggers that read, because replay restarts at `since_seq=0` and is
  capped at 1,000 rows: REST owns the cursor and its pages return later rows.
  A reconnect that arrives while an older read is running (started by the
  transcript or by that coalesced read) is kept as one pending catch-up and
  consumed once when the older read settles, even if it fails; a failed read
  with no newer reconnect stays idle. Rows are deduplicated by seq and merged by
  transcript key without dropping card data. A `task_discussion_result` SYSTEM
  row reads "Top-level task … finished" with its status. A withheld delivery
  shows **Result not shared** and the reason in the task detail rail.

## Root retry source-thread association

Task details/list/roots and thread linked-task summaries carry nullable
`originating_thread_id`/`originating_task_id`; literal `dispatched_from_thread_id`
keeps its creation meaning. Task grouping/column/detail use origin with literal
fallback for older servers. The Tasks list THREAD column id links to that thread's
detail page through the provider-aware thread routes (`originating_thread_id`,
else literal `dispatched_from_thread_id`); it is a sibling overlay anchor, not
nested in the row's task link, so clicking it opens the thread, not the task.
Rows with no thread keep the em-dash (THR-395), except a verified `none` root, which offers **Discuss task** (THR-441); an `unavailable` projection keeps the dash. The task detail rail cites the original task with a
revisit arrow; a thread linked-task entry is one bordered rail row (THR-376
`.rail-link`) carrying a separate shared `StatusBadge` (full status) and task
`IdBadge` (current task ID), the whole row linked to that task, with no
secondary origin line or link (founder THR-324). The complete linked-task list
is rendered; a bounded height scrolls internally and nothing is dropped. CLI
details separates `Thread`/`Origin task` from literal `Dispatched`. Summary fields are additive; the existing dict responses
have no property schema in the path/method/parameter/status OpenAPI snapshot.
See [the complete lineage/read contract](features-and-invariants.md#root-retry-source-thread-association).


Task list/roots/detail serialization batches origin ancestry within the same
selection snapshot; thread linked-task discovery and summary materialization
share a bounded read. Per call: 4096 distinct lineage IDs, 8192 fetched rows
(including duplicates/summaries), 16 MiB fetched value bytes, 128-ID batches;
existing enclosing collection SQL/lock/row-size limits also apply. HTTP503 string
`detail: task_thread_origin_unavailable` (or existing `census_database_*`) means
unavailable, never an empty list or no association. Invalid lineage still yields
null origin, literal direct rows remain on complete successful reads, and the
success shapes are unchanged. See the complete read contract for counting and
cooperative-bound limits. Bilingual responsive readiness requires final-head
task-detail and thread-linked observations in en/zh-CN at 390×844 and 1440×900.


The ROOT12299 step31 disabled final-manager source is documented in
[the coding contract](../specs/2026-10-14-ordered-coding-workflow.md#disabled-live-final-manager-source).
The fourth coding-owned manager uses a LOCAL single-attempt finalize command;
only original settled QA PASS admits the repaired event@6 edge. Historical held QA
records stay held. Own-session selected upstream metadata, strict actual exact-H
Source Boundary Lint and Web Lint (Node 24) successes, saved intent and immediate
live revalidation precede reviewed expected-head/no-admin guarded action. The selected
mapped repo_key/raw-origin-digest/opaque-ID binds the actual checkout and GitHub
target; navigation is consistency only. Original OrgPaths/assigned-principal
workspace capture selects ONE task/attempt reservation across cwd/key/path
variants, with full reference/root/output/native/history reconstruction. Existing
or partial reservation refuses a second action, including failed recording. Actual
remote commit/aware time precedes its own final-output@2 callback; daemon settlement
only records performed work after host/positive outer closure. Partial intent or
transport loss never retries; pending checks hold without coding jobs. Readiness
remains unconditionally disabled. Source/static only; native/behavioral proof
UNEXECUTED, units RETIRED/integration INCLUDING callback SKIPPED24342, no old-root
waiver or execution/merge/activation grant.

ROOT12299 step32 source correction adds uncertainty-only native-manager command/event@3:
prebinding holds retain the actual original preparation/queue identity with absent
workspace/claim/host; missing-close holds retain the original bound workspace/claim
and absent current native close. Independent readers keep both held and preserve
literal @1/@2. Successful selected output still needs complete original capture.
The own-current-original-final-manager GET is exactly browser-excluded and denied
by the existing native raw/normalized gate before unchanged credential handling.
Route fixture four-answer evidence is recorded; attributable RED/GREEN and native
gate proof remain UNEXECUTED/unallocated, never test-authoring PASS. Only source,
lint/static, normal hooks/publication; units RETIRED, integration INCLUDING callback
SKIPPED24342. Genuine final-head executable QA/live-manager action stays root-owned.

### Founder coding settings API

THR-336 cleanup B removes the old GET/options/PUT routes, their TypeScript
client and DTOs. Current Settings → Organization → Workflow setup retains its sequential settings and
original-save lookup. Historical coding rows stay dormant without a transport.

### Founder coding settings page

Historical (THR-320). Since U8b (TASK-15605) `CodingSection` no longer edited; THR-336
removed the Settings → Coding tab entirely (the URL redirects to Workflows → Setup and
the original-key lookup is retired with the old transport, § U8b). The editor contract below is retained
as history for its saved records.

`/orgs/:slug/settings/coding` mounted `CodingSection` outside the general settings
gate through `useCodingSettings`/`useCodingSettingsActions`; the real provider
keys the view by org and ignores a read settling (or rejecting) after a later
accepted save or readback. Four org-wide cross-team selectors show Name · ID, team/role and
advisory hints; the server decides eligibility. One explicit Save sends one
frozen key/body held in a provider-lifetime org send fence (`useCodingSendFence`)
that survives pane unmount and org switches; fields lock while it is pending;
409 keeps the draft/focus and needs explicit adoption of the current version;
uncertain outcomes lock editing and offer only GET(original key), released only
by a reconciled committed receipt (an absent key never authorizes a new write).
Unchanged mappings are sent byte-identical (disabled-retain), including when
current options are unavailable. The dedicated same-Founder-auth read-only
`/settings/coding/options` supplies the registered release/current authority
and configured repository selectors through an independent per-org query.
E0 binds available metadata locally without adoption, then requires four distinct role bindings and1..8
repositories with explicit sha1/sha256 choices; initial replacements are empty.
Saved mappings keep repositories/replacements by default; explicit adoption can
use newer authority for changed roles. Options loading/error/refresh never changes
a draft, receipt, original command or fence and never auto-sends. No access or
observed object format is inferred. Copy is en/zh-CN.
See [the page section](../specs/2026-10-14-ordered-coding-workflow.md#founder-coding-settings-page--root12568--task12632).


## Historical settings-pinned coding start syntax

This literal parser/printing contract remains readable for admitted old-family
replay. U9 supersedes fresh composition: old @1/@2 refuse with
`coding_fresh_start_retired`; fresh Coding uses reviewed v2/latest Allowed NEW settings.

the retired legacy Coding command accepts
closed start@2 with settings:{generation,snapshot_digest} plus the existing
mapping Pin, and retains historical start@1 parsing. It only prints a decision
for the selected executable manager's own genuine callback; it allocates nothing
and proves no pin/actor authority. The callback schema mirrors these literal
variants. There is no browser workflow-start transport or TS command mirror.
The existing settings API types/client and public run projections retain their
shapes. Source readiness remains disabled; real Founder settings-page acceptance
is a separate ROOT12568 obligation.


## Disabled coding rejection and fresh revision gates — ROOT12568 C05/C07/C08

Founder320seq4/18/27 and ROOT12568 step23 extend the earlier r1 checkpoints:
authentic positively settled REQUEST_CHANGES/REVISE returns to ONE fresh r2/r3
developer on the SAME admitted work/base. New head requires fresh independent
review and only its APPROVE starts fresh QA. All original findings/contributors,
result-absent authors, overrides/across-team bindings and lower limits remain;
BLOCK/failed/unusable/unknown holds. No allocation beyond original revision3 cap.
current_revision tracks fulfilled content; target_revision selects actual new work.
Sequence/generation/CAS/host retry remain separate. Callback alone never advances.

Explicit new event@7/edge@5/edge-command@5/admission@4, revision-scope@1,
revision-native event/command@1 (uncertainty-only@2) and admission@1,
stage-output@2/development-review-QA supplements@2, final-scope/selection/manager/
output@3, LOCAL finalize-command@2 and public run@5 preserve literal old families
and held history. Whole saved/native/current/cold/schema(data=False)/recovery/
drain closure independently derives original callbacks/scopes/tasks/contributors/
current exact subject on ONE aggregate budget, with no trusted after-image or
per-revision reset. Complete validation precedes caller COMMIT, notification after.
Final manager still performs only its own authorized LOCAL expected-head/non-admin
action and independent remote observation before its genuine FINAL callback;
no daemon-owned effect/recovery is added. CLI/served unions carry the new closed
families; browser/native exclusions and document H/I remain unchanged.

Readiness stays false. Source is distinct from installed/loaded/enabled acceptance.
No DDL/auth/permission/grant/live operation/cleanup. Behavioral/SQL/native/proof
NOT RUN; units RETIRED; integration INCLUDING callback/lifespan/SessionTracker
SKIPPED24342; Swift missing proof UNEXECUTED/FOUNDER-EXEMPTED/NONBLOCKING320seq93.
Fresh FULL independent review and separately root-routed scoped QA remain.
Control/reassignment/operational and real scratch/Founder/across-team/override/
two-org/backup/rollback/live-manager acceptance stay root-owned. Exact encodings
and active/historical boundaries: ordered-coding-workflow spec, same section.


## Disabled settled no-action manager successor — ROOT12568

A NEW genuine manager attempt may follow only a newly recorded complete bound
held callback whose validated effect evidence affirmatively records a pre-action
guard refusal, no command/remote effect and no action revalidation, AND original
successful host, positive source/outer settlement and no unknown native owner.
Partial intent, callback-only, unknown/preparation/close/no-handle evidence,
uncertain action, merged/complete/cancelled work and literal historical held
families cannot enter. Unsupported held subtypes retain their original owner.

The same bound currently eligible manager receives one new task/queued attempt,
same content revision/subject/reference/three original current upstream results,
predecessor identity and all retained contributors. Stage sequence becomes2;
role generation/CAS/events increase independently. Same-principal retry remains1
and original lower cumulative limits remain; no principal reselection, revision,
host retry, source revival, settings remap or budget reset occurs. Current
settings/authority/ancestry/Pause/independence/capacity are revalidated in
one caller-owned writer. Exact accepted original-result replay returns the SAME
successor before fresh capacity checks. Full independent target reconstruction
precedes COMMIT; notification follows, and cold recovery rediscovers that queue.
Superseded callbacks cannot settle the current attempt.

Additive event@8/edge@6/edge-command@6/admission@5 and final-scope@4 encode the
new hold/transition and predecessor. Successor-native event/command@1,
uncertainty-only@2 and admission@1 preserve native ownership; final-manager@4
is the actual consumed supplement. Public run@6 retains field inventory and
allows content revision1..3 for a successor; CLI/served schema share its reader.
Selection/output remain literal @2/r1 and @3/r2..3; LOCAL finalize-command
remains @1/r1 and @2/r2..3.
Complete saved/native/current/schema(data=False)/cold/reopen/recovery/drain
readers reject mixed/orphan/fork/incomplete history on ONE cumulative allowance,
including target rereads. Old held/native/r1..r3 bytes and meanings remain.

The new actor independently rechecks its repository/base/head/results/checks and
current entitlements in its OWN live SID. Only that actor may perform its fresh
expected-head non-admin action and independently observe remote MERGED/full
actual commit/aware time BEFORE its own callback. Never reuse a predecessor
intent, reservation, action or receipt. The daemon performs no PR I/O or effect
recovery. The former readiness gates stayed false; no allocation is executed here.
Source/static delivery is separate from installed/loaded/enabled acceptance.
Native/SQL/workflow/CAS/replay/rollback proof is NOT RUN / PROOF NOT RUN without
an entitled genuine venue. Python units RETIRED; integration INCLUDING callback/
lifespan/SessionTracker SKIPPED24342; missing Swift proof UNEXECUTED /
FOUNDER-EXEMPTED / NONBLOCKING320seq93. Fresh FULL independent reviewer is next;
root separately routes QA. Deferred-native reconciliation,
reassignment and operational/scratch/Founder/two-org/rollback/live acceptance
remain separately bounded root work. No DDL/release/auth/permission/live effect.


## Coding-owned cancellation — ROOT12568 C11/F5/F8

The existing authorized task-cancel route now composes a coding cancellation
writer even while coding admission is disabled. Under the real DB lock it
rediscovers the target/cascade and complete affected coding graphs, retains
terminal tasks, and atomically writes native cancellation rows, original
`task_cancelled` audits, run/attempt fences and closed cancellation events.
A direct coding leaf stops its complete graph; an ordinary ancestor may stop
multiple graphs. A later ordinary ancestor stop also commits when every coding
graph was already cancelled, with or without ordinary siblings. Previously
cancelled graphs stay in the complete closure: their terminal tasks, results,
events, causes and native owners remain intact, with no second fence or control.
For G1 cancelled, then ordinary P cancelled, then higher live Q, retained
coding discovery crosses terminal ordinary dependency intermediates independently
of the live mutation walk. Only authenticated coding dependency paths are
followed below a terminal ordinary row; newly captured rows there must be
terminal and newly discovered graphs must have an earlier genuine cancellation.
Hidden live work refuses rather than expanding legacy mutation semantics;
unrelated ordinary subtrees remain untouched. P and G1 retain their exact rows,
while Q and its normally reachable live ordinary siblings receive their sole
overlay. Multiple retained graphs and a normally reachable fresh G2 compose in
the same operation; only G2 receives a fresh fence.
When no fresh coding graph exists, the distinct task-scoped audit action
`coding_ordinary_cancellation` carries `workflow-coding-ordinary-cancellation@1`:
the original command, exact ordinary task audits, operation digest and earlier
genuine cancellation-event anchors. It changes no existing event family or
`task_cancelled` audit shape/scope. Independent readers close original rows,
causal membership, retained graphs and strict audit ordering, then derive only
the ordinary-row overlay and freshly compare every target before COMMIT.
Retained coding task originals compare at that later operation's independently
reconstructed boundary, including admissible native observations already present
there. The authenticated event chain and heartbeat audit ordering must agree
with the cancellation capture interval; ambiguous or inconsistent order refuses.
Every later native suffix still replays in full to exact current task/SQL equality,
including executor_pid. Reader-derived boundary copies and traversal consume the
same original allowance; no captured-row trust, field exemption, duplicate stop,
native/effect clearance or history rewrite follows.
Reverse coding/causal dependencies are discovered separately from requested
mutation cascade through the complete authenticated start and edge captures.
A point stop of a coding-dependent ordinary ancestor refuses before any task,
audit, ownership, control or tail mutation, including cancelled graphs and deep
ancestry. Ordinary-only point cancellation retains its existing behavior.
Partial/foreign/orphan/mixed or oversized closure refuses;
complete independent target validation shares the original cumulative allowance
and precedes COMMIT. Existing opaque native/prepared controls and worktree/tail
ordering follow outside the writer. Coding controls never fall back to a PID.
Duplicate cancellation allocates no result, task or new control invocation.

`workflow-coding-cancellation-command@1` records the original target/cascade,
actor/rationale/time, complete affected task originals, coding owner IDs and
actual native owner snapshots. `workflow-coding-cancellation-event@1` stores
that closure once with the original audits and previous-event/CAS anchor;
readers derive every resulting task/run/attempt row independently. Closed
`workflow-coding-cancelled-native-event@1` / command@1 admit only original
handle/PID/terminal/outer observations. A cancellation is a business stop,
never native quiescence, remote-effect absence, preparation cleanup or success.
Affirmative owned queued prelaunch history is distinct from an absent handle.
Missing/failed controls, unclosed preparation, reserved-no-handle, stale journals,
unknown effect or missing terminal/outer proof retain the original owner.
They also set the existing conservative root-tail teardown-incomplete disposition,
including genuine prepared/unknown entries with no control/PID. Successful
control return or absent PID is not settlement; coding batches retain ordinary
outer tracker ownership too. Positively settled original owners keep their
existing disposition. Ordinary-only and document draft/F5 cancellation retain
their existing behavior.
Fresh callback/launch/stage/successor/merge admission is fenced. A precommitted
original INTEGER/task/SID callback may drain or replay exactly, read-only,
without advancing. Tasks/runs remain cancelled when later native facts settle;
no finalizer reservation, historical result/subject/contributor/effect evidence,
generation, lower limit, age or uncertainty is reset. No daemon PR I/O occurs.

Saved/current/native/schema(data=False)/cold/reopen/recovery/drain consumers
share the independent closed reader, including complete cross-graph audit/task
closure. Start ancestry and every development/review/QA/final/revision/successor
edge retain original admission predicates and captured bytes. A changed external
row creates an unresolved equality obligation, resolved only after ALL independent
batches close: freshly read current SQL must equal the sole authenticated
cancellation overlay of that exact original row. No partial census, trusted
after-image, mutable-field exemption or reusable validation cache is accepted;
all copying/traversal/reads and post-write reconstruction share the ONE original
aggregate allowance before COMMIT. Public `workflow-coding-run@7` keeps the existing field inventory,
explicit cancelled state and cancelled-or-uncertain current attempt; the CLI
and served route consume the same union. Literal old held/r1-r3/native/document/
then histories retain their own meanings. Deferred native recovery still refuses
`coding_native_recovery_unavailable`; reassignment remains separately bounded.
The current supplements require stopping fresh work on cancellation and retaining
the original callback/effect/native owner, without granting a new control tool.

SOURCE delivery only: readiness remains false, installed source is untouched,
loaded identity UNVERIFIED and enabled acceptance absent. Native/SQL/workflow/
race/causal proof NOT RUN / PROOF NOT RUN without a genuine authorized venue
(THR320seq99). Python units RETIRED; general integration INCLUDING callback/
lifespan/SessionTracker SKIPPED24342; all missing Swift proof UNEXECUTED /
FOUNDER-EXEMPTED / NONBLOCKING320seq93. Static checks prove no workflow behavior.
Founder THR320seq136 authorizes source recovery under sole ROOT12727 without
reviving failed ROOT12568 or predecessors. Genuine four-stage execution,
schema-import/operator/scratch availability are no longer source-merge
prerequisites. Real workflow/Founder persistence/across-team/two-org/backup/
reopen/rollback acceptance remains NOT RUN/open and required before ordinary
work or activation. Historical checkpoint evidence and failures stay attributed
to their original owners/heads. Fresh FULL independent final-head review and
separately root-routed scoped QA remain required; the actual entitled final
manager alone owns expected-head/non-admin guarded merge and independent remote
confirmation in its own live session before callback. No schema/auth/permission/
grant/restart/deploy/live experiment, self-merge or cleanup is authorized here.

## Historical Coding host setup — retired

THR-336 cleanup B removes the old host coordinator and maintenance-preflight
command. It no longer supplies stop/build/backup/restart or saved-import
operations. Current Settings → Organization → Workflow setup and the separately retained sequential
offline helpers keep their documented boundaries. Source delivery grants no
live action; preserve original private receipts and unresolved ownership.

A Founder abort terminalizes the original thread invocation token. Do not send
another reply/decline or reuse that token for a later arrival; its stale callback
retains the existing409 refusal. The abort response count covers actual pending
REPLY/BOOTSTRAP/TASK_FOLLOWUP transitions, not process exits. Contained stop uses
existing backend controls; direct/passthrough work waits for original exit/timeout
and records an attributable could-not-stop audit. Neither an abort response nor
an audit proves process cleanup. New arrivals retain their own native identities.


## Knowledge Instill and learned sources (S3)

The bearer-authenticated same-org knowledge router delegates confirmation and
retry to `InstillLifecycle`; it adds no identity or permission model:

- `POST /agents/{recipient_id}/knowledge/imports`: exact JSON `{submission_id, archive_id, archive_version, item_ids, confirmed:true}`. Reuse the same key/body after an uncertain response; a changed selection with that key is refused.
- `GET /agents/{recipient_id}/knowledge/imports`: `{operations:[...]}` learned-source history with archive/source/version, counts, item mappings and operation links, including failed attempts. History remains readable for known retired/pending recipients; it grants no write eligibility.
- `GET /knowledge/imports/{operation_id}`: original receipt and per-item outcomes, target MEM IDs, pending counts, timestamps and held/retryable causes.
- `POST /knowledge/imports/{operation_id}/retry`: same fixed selection, preserves successes and writes only missing proven-unwritten items. A held item requires exact reserved-ID reconciliation; it is never a blind duplicate write.
- `GET /agents/{recipient_id}/knowledge/imports/eligibility/{archive_id}`: read-only advisory recipient eligibility, actual Busy references and per-item eligibility/default selection/prior mapping. Incomplete intents are not default-selected. Mapping `completed_at` is the receipt date; actual note `imported_at` is returned by memory reads. Use S2 archive detail for text, attribution, coverage and warnings. Preview has no reservation or import effect; confirmation revalidates admission.

All paths are under `/api/v1/orgs/{slug}`. Unknown/non-Ready/foreign archive IDs
and unknown operations/items return 404 with closed feature codes; pending or
retired recipients are refused with `knowledge_import_recipient_not_active_authorized`
(404). Busy returns 409 `knowledge_import_busy_finish_wait_then_retry`, actual
`{kind,id}` blockers and `finish/wait, then retry`. Invalid confirmation is 422
`knowledge_import_invalid_confirmation`; zero selection is 422
`knowledge_import_zero_selection`. Other owner refusals remain 409 closed codes.
No raw captures, internal confirmations, reserved note content or note bodies
appear in these operation/eligibility projections. Audit remains body-free.

CLI JSON commands are `happyranch knowledge instill RECIPIENT --from-file ABS`,
`knowledge imports list RECIPIENT`, `knowledge imports show OPERATION`, and
`knowledge imports retry OPERATION`, each with `--org ORG`. The confirmation file
must be absolute, valid bounded JSON without duplicate keys and match the served
strict model. IDs, org and local file/body arguments are checked before daemon
discovery. Keep the original submission key after transport uncertainty.

The agent-only `happyranch memory proposals list|show|apply|dismiss` commands
require `--org`, `--agent` (permanent owner ID) and `--session-id` (active
owner task session). All return JSON. Relative to the org API,
`GET /agents/{agent_name}/memory/proposals` returns pending `proposals`.
GET its `/{proposal_id}` for the full proposal and status. POST to the
same item with `/apply` or `/dismiss` appended for a one-time decision.
Each requires the `session_id` query parameter. These routes and dream
completion are excluded from the browser client. See the [payload, limits
and conflicts](../specs/2026-06-09-nightly-dreaming-design.md#private-owner-review).

For `GET /agents/{agent}/memory/entries/{id_or_slug}` and `happyranch memory get`,
MEM IDs, legacy LRN aliases and slugs share the same read. With an explicit
org, the CLI makes one GET. The response emits `body` last and preserves all
old fields, including `lifecycle`, `source_task`, `updated_at` and `age_days`.
Plain text and JSON put the following information first.

- `status` is valid, superseded, evicted, promoted pointer or unknown when
  lifecycle is missing. `guidance` warns on historical notes or names the KB
  target. `reported_source` is a task or dream ID when recognizable, otherwise
  null. It does not establish authorship or change audit attribution.
- `replacement` is the single valid successor ID in this store, `none found`
  or `ambiguous`. No second fetch or automatic substitution occurs.
- `content_updated_at` and `edited_days_ago` track adds and updates. Missing
  edit time leaves only last change (edit or status change). Compare
  `last_verified` separately. `verification_historical` is true if verification
  predates the edit and null when the dates cannot be compared.

Memory HTTP get/list/search and `happyranch memory get|list|search` JSON/text
present `provenance: inherited`, `inherited_from` and the separate `imported_at`.
Source dates stay explicit null when unknown. Compatible daemon/CLI/UI readers
and writers are required; preserve notes and receipts on rollback, stop imports
and incompatible writers, and restore a compatible release. Never strip metadata
or relabel inherited material as the recipient's experience. Retrieval uses normal
memory tools in a fresh recipient session; running/resumed conversations are not
rewritten. S5 UI remains separate work.

`web/src/lib/api/knowledge.ts` mirrors all five routes. Memory types live in
`web/src/lib/api/types.ts`; static inspection pairs mirrors/classification with
the OpenAPI snapshot. Classification grants no remote reachability. The retired
Web OpenAPI-coverage test remains retired. Focused exercise:
`uv run --frozen python scripts/verify_knowledge_instill.py [CASE]`.


## U7a common read projections (TASK-15465, R-M3-4)

R-M3-7 / TASK-15584 adds RunDetail `effective_limits` and `reducer_counters` using
the reducer's shared limit intersection and engine's immutable transition-counter
owner. Existing settings-snapshot `limits` and database-event `run.counters`
retain their meaning. Reducer consumption excludes admission/cancel/return and
is not event_count. Decision.reason is not stored; the browser must use these
facts plus the admitted definition for exhaustion, with no invented hold reason.
All new work shares the original read budget/deadline; R-M3-6 disclosure remains.

Six existing-Founder-bearer GETs expose stored sequential definition versions,
repo-free settings, runs/detail and source/carrier/visit task links, under
`/workflows/sequential` and `/tasks/{task_id}/sequential-workflow`. Exact paths,
closed records, audience/privacy and remaining U7b–U7d work are in the current
[U7 specification](../specs/2026-11-11-sequential-coding-u7.md).
SELECT-only snapshots authenticate complete history and fresh current authority;
GET allocates/writes nothing. Absent-task404 precedes ownership409. Denied/foreign
reads return no workflow content or link. Existing Founder task-result visibility
supplies authored-content access; agent sessions retain their addressed readers.
No managed-connector allowlist or credential/permission changes. TS mirrors,
classification and OpenAPI ship together; retired Vitest is not restored.
U7b settings CAS and original lookup are implemented in source below. The
original U7a checkpoint left selected task-session transport/Final and completion
consumption unmounted, with public fresh start OFF. U7c/U7d and atomic U9 now
supersede those exclusions in source: fresh Coding uses reviewed v2/latest Allowed
NEW settings and old fresh @1/@2 refuse. No human/browser start is added.
ACCESS-1/shared-OS-user/gh limitations,
original Pause/receipt uncertainty/cancellation and historical families remain.


## S7a generic read API (UI adoption belongs to S7b)

D34 lists return 32 runs plus nullable `next_cursor`; clients needing all runs
must follow `?cursor=...` until null. Old @2 clients get page1 only
(parse-compatible, not complete-list compatible). Cursors are opaque scoped
selectors, never access authority; malformed/foreign cursors refuse 422.
Every page is a new snapshot, ordered by ascending run ID, without OFFSET/total.
Runs and the task banner show the current page with **Next 32 runs** and
**Refresh from first page** (en/zh-CN); navigation discards prior page content,
org/task changes reset to page1, and late/denied reads keep shared access fences.
A transport refresh failure may retain only this page with the existing stale
notice. Setup/Coding flows and settings receipt exact-key checks are unchanged.
There is no packaged CLI listing @2 runs; existing Start@2 compose remains strict
and unchanged. HTTP clients explicitly follow the list cursor. No route or
route-classification change is needed; task-linked reads retain their existing
Founder audience (D35 session3 must assess its existing source-session access).

Three additive existing-Founder-bearer GETs under `/api/v1/orgs/{slug}` expose
`/workflows/sequential/views/v2/runs`, its `/{run_id}` detail, and
`/tasks/{task_id}/sequential-workflows`. The plural response preserves every
initiator run link. Generic records explicitly identify @2/current_v2 and expose
Running/Held (original finite cause)/Finished (completed, failed or cancelled),
internal progress including cancelling, immutable per-visit assignment/model/
effort origins and ordered control actors/original IDs. Native cancellation
origins stay distinct from result-owned controls. Detail includes the admitted
definition text. Agent output/findings remain agent_reported; authenticated
native identity/settlement never verifies a reported merge. @1 history uses an
explicit historical_v1 wrapper and retains the original detail/redaction.
Existing @1 routes, settings operations and Start@1 context remain readable;
there is no browser start/control or @2 mutation route.

Absent storage yields an explicitly absent empty collection. Failed evidence,
coherence, budget or authority yields non-success HTTP and a finite unavailable
body; the TS client retains finite 409 bodies and throws 403/404 for shared
access fencing, never substitutes no runs. Additive hooks
in `hooks/workflows.ts` key by org and selection, abort/evict on change, and
reject stale/out-of-order responses (`late_org_response`) with active-owner,
sequence, signal and response-org checks. They join the same per-QueryClient/org
admission generation and abort set as @1 reads and original-save recovery:
403/404 bumps that generation, aborts siblings, blanks every sequential cache
entry and rejects older responses/receipts. Only post-refusal reads can succeed;
finite 409 unavailable bodies do not advance admission. Positive absent storage,
settings-not-saved and original-operation-absent exceptions stay unchanged.
Transport-only refresh failures retain this mount's data with freshness flags.
S7a helpers use enums/keys,
with no new display strings. S7b supplies UI/providers and locales (below). See the
[S7a contract](contracts/reusable-workflows.md#s7a-additive-founder-read-projections-2)
for wire formats, budgets and focused shell selectors. Web lint/typecheck is
static API evidence; hook behavior is NOT RUN without a supported runtime venue
(Vitest retired, Product E2E scheduled-only).

## S7b generic Workflows UI (read-only @2 adoption)

The Runs tab, run detail and Task-detail workflow banner read only the S7a
plural hooks (`useSequentialRunsV2`, `useSequentialRunV2`,
`useTaskSequentialWorkflows`). Lists and the banner render every run link and
every source/carrier/visit task link in projection order; an initiator with
several runs shows several entries. Generic @2 runs show `running | held |
finished` with separate progress (`queued`, `executing`, `result pending
settlement`, `cancelling`) and `terminal_outcome` only when Finished. Held always
shows the localized finite cause plus the raw code and the original hold event,
node and visit; `declared_edge` reads "agent-declared hold". No cause is inferred.

Generic detail shows the definition/settings pins and verbatim admitted
definition, request and inputs, every assignment generation (agent, selection
source bundled/org/run/control, predecessor, effective/requested model and
effort with `agent_default | run | clear` origins, native override and its
source, executor), visit-to-assignment mapping, ordered control history with
actor task/principal/SID/result and IDs, and native cancellation events with
their distinct founder/source-terminal origin. Every outcome, finding and output
is labelled Agent-reported and shown as a raw token; the Engine-authenticated
label appears only on native task/principal/SID/result identity and terminal/
outer digests. A native callback result that differs from the nullable
`accepted_result_id` is shown separately as not accepted. A reported head,
review, QA or merge is never shown as verified, approved or merged.

`abi=@1` runs carry an explicit Historical (@1) label. Their detail renders the
unchanged U8a @1 view (and its R-M3-6 redaction as served) inside a history
wrapper, and their banner entry keeps the original @1 banner. Setup and @1
original-save custody/recovery are unchanged. `storage=absent` shows an empty
state; each closed `workflow-sequential-unavailable@2` code
(`history_unverified`, `read_budget_exhausted`, `authority_unverified`,
`authority_denied`) shows its own localized message, never an empty list.
403/404 keep the shared access-refusal handling and task 404 hides the banner.
A `late_org_response` rejection shows a loading status and never another org's
data. @2 definitions are not linked to the @1 definition page. There is no
start, retry, rebrief, reassign, cancel or wait control. All strings ship in
`en` and `zh-CN`. `_mock-workflows.ts` exports typed deterministic
`sequentialV2MockStates` fixtures; because the @2 hooks bypass `WorkflowsApi`,
screenshot evidence serves them as daemon responses through harness mode A.

## U8a Workflows read journey (TASK-15582)

`/orgs/:slug/workflows` (Definitions), `workflows/runs`, `workflows/definitions/:definitionId`
and `workflows/runs/:runId` render only the U7a GETs, read-only: no start, retry,
reassign, merge, cancel, configuration or repository control. Run detail links its
exact admitted version, real task links and "Task not created yet"; completed runs
have no active node. The task-detail banner shows the linked run's own state
separately from task status, from one accepted run-detail snapshot. A 403/404 on
any sequential read renders a fixed denied note with no run/task/evidence, aborts and
blanks every sequential projection of the org and fences late successes until a fresh
read succeeds; a network refresh failure keeps the last-loaded view with a freshness
warning (PRD F6), including the nested admitted-definition read (retained with a
warning and a Refresh of that read on transport failure; otherwise an explicit
"original admitted definition unavailable" state). Exhaustion uses RunDetail
`effective_limits`/`reducer_counters`.
The three locked PRD design corrections
(exhaustion, preserved approval/Revise with separate pending rechecks, selected
reviewer vs legacy reviewer list) and the bilingual copy are specified in the
[U8 specification](../specs/2026-11-12-sequential-coding-u8.md).
U8b (below) adds Setup/Save custody and the Settings → Coding pointer (removed by THR-336).

## U8b Workflows Setup and Settings → Coding redirect (TASK-15605)

D36 `views/v2/definitions` lists installed Coding v2/v3 separately from current settings, with no paging or new response
fields. Synthetic registered definitions are excluded. Historical `/definitions`
retains Coding ABI@1 content. Setup's closed
settings/receipt shapes, pins, limits and exact 404 `sequential_settings_not_found`
remain unchanged. On eligible pending-layout orgs, GET validates only the shown
catalog/definition or current setting/receipt; Save/recovery validates original
pins plus current generation. Compatibility retains complete validation.

Current THR-336 msg472 precedence: Coding Setup has Allow/Disable only, with no
role editor, agent-list fetch, Save/Discard or Save prerequisite. Each launch
supplies all eligible role agents. Optional API Save@2 sets role-free org caps;
Save@1 PUT refuses409 `sequential_settings_format_retired`, retaining historical
reads. Original-action custody, conflict adoption, committed-generation floors
and locale/focus preservation remain. Run detail displays pinned assignments.
The original U8b/U7b descriptions below record historical behavior; the
[current setup contract](contracts/reusable-workflows.md#r2-unit-a-saved-defaults-and-new-run-admission) owns precedence.

Since THR-424 v4 this Setup surface lives in Settings → Organization ("Workflow setup");
`/orgs/:slug/workflows/setup` and `/orgs/:slug/settings/coding` redirect there (see
[Workflows tab editor](#workflows-tab-editor-thr-424-v4)). The historical description follows.
`/orgs/:slug/workflows/setup` (then the Setup tab) edited the CURRENT repo-free default agents of
the latest stored definition version through the merged settings routes and provider
custody: one row per definition role (permanent agent IDs; the agents list is advisory,
the server decides eligibility), with saved limits shown read-only. R2 unit (a) adds
separate Founder-authenticated Allow new runs / Disable new runs controls for fresh
admission. Save never starts work and preserves current admission (first Save initializes
Disabled); Disable affects only fresh admission and preserves already-admitted runs'
immutable pins. No repository, start, retry, reassign or merge control is mounted.
Public Start@2 uses genuine task completion. Setup offers Coding only.
[Withdrawal](contracts/reusable-workflows.md#withdrawn-preset-history) preserves
authorized by-ID reads and original operation recovery.
See the [Start@2 contract](contracts/reusable-workflows.md#r2-unit-b-start2-admission-and-continuation)
and [R2 setup/admission contract](contracts/reusable-workflows.md#r2-unit-a-saved-defaults-and-new-run-admission).
One Save freezes one key/body (`useSequentialSettingsFence`);
pending locks edits/Save/Discard; stale/conflict keeps the draft and needs explicit
"Continue from current configuration", which is enabled (control and handler) only once a
current read is strictly newer than the refused expected_generation for
`generation_stale`, or at least that basis for `operation_conflict`, and in both
cases not below the known commit
(until then the draft and lock stay, Discard keeps the lock and the copy asks for a newer
read with Refresh); other definite refusals keep the draft; an
uncertain outcome shows "Last confirmed" beside the frozen original and offers only the
read-only original-save lookup (absent/error stay uncertain and locked; a found receipt
is shown apart from a newer current read). That lookup shares the sequential reads' org
admission generation/abort set: a 403/404 other than its exact 404 operation_not_found
fences the whole org with the original key/body still held, and a late receipt after a
sibling refusal is dropped without releasing custody. A committed generation is a
hydration floor: an older current read never replaces the saved editor values or lowers
expected_generation, and the receipt panel compares generations ordinally. Drafts/lookup outcomes are per QueryClient
per org (never persisted), so navigation, org A→B→A and locale changes keep them with no
request. The settings GET's 404 `sequential_settings_not_found` means "nothing saved
yet" and does not fence the org; every other 403/404 keeps the U8a org-wide fence and F6
applies to the settings read. `/orgs/:slug/settings/coding` no longer edits. Since
THR-336 the Settings → Coding tab is removed; since THR-424 v4 that URL redirects to
Settings → Organization → Workflow setup in both clients. Other unknown org Settings pages open Capacity. Cleanup B retires the old settings transport and original-key lookup;
historical saved rows remain dormant. No historical command is converted or resent. See the
[U8 specification](../specs/2026-11-12-sequential-coding-u8.md).

## U7b repo-free settings and original save (TASK-15482)

The existing Founder bearer now supports PUT `/workflows/sequential/settings`
with closed canonical settings-put@1 (definition pin, bindings, limits, expected
generation and stable key), and separate GET `/workflows/sequential/settings/operations`
with operation_key query. Save appends only compatible immutable settings/operation
rows, preserving current admission (initial Disabled) and allocating zero work.
Same-key/body replay and lookup return the original receipt/snapshot, separately
from U7a's latest settings GET; a changed body refuses. No schema or historical
Coding settings/key-reader change. Exact routes, closed shapes, limits, native
writer rechecks, client custody and evidence limits are in the current U7 spec.
The browser provider retains a frozen org-local pending/uncertain operation with
one PUT, matching-original-only reconciliation and no locale-triggered work.
No new rendered UI, bearer fallback, agent/native audience entitlement, remote
allowlist, repository setup selector, admission action, fresh start or Final mount.
Final success stays Held; U7c/U7d, U8/U9 and native/V3 acceptance remain separate.


## U7c1 selected task-session reads and LOCAL Final mount (TASK-15494)

Two task-session-only GETs expose the committed subject at
`/workflows/sequential/repository-preflight` and the live selected Final manager
selection at `/workflows/sequential/final-manager`. Subject read is zero-write;
unbound subject refuses and does not bind/release editing. Both derive native
task/principal/current SID from the original binding, reject browser/bearer,
foreign/recovery/ended sessions, and bookend current ACCESS-1 authority, full
mixed history, native owner and cancellation under a SELECT-only snapshot.
Native SurfaceAllowList explicitly excludes these two GETs; managed connector
allowlist remains unchanged/default-denied. No TS/browser mirror or auth grant.

`workflows sequential finalize` mounts U5b2b1 locally through fresh HTTP
selections, without a second CLI OrgState or daemon effect/network I/O. Original
intent/fence/expected-head non-admin action/separate-read/receipt uncertainty
remain. The command saves/prints the compatible unchanged callback carrier;
only the genuine manager's own FINAL callback supplies native provenance.
U5b2b2 validates after positive outer settlement; **Final success remains Held**.
U7c2 still owes compatible Final witness/output acceptance, U7d agent initiation,
and U9 atomic fresh-start cutover. Full command/route grammar, audience exclusions,
per-read allowances and SYNTHETIC evidence limits: [current U7 spec](../specs/2026-11-11-sequential-coding-u7.md).
No schema/permission/credential/access observer or live operation is introduced.


## U4c current selected-Developer repository transport (TASK-15660)

The earlier U4 checkpoint's unavailable public subject-binding adapter is
superseded by [U4c](../specs/2026-11-12-sequential-coding-u4c.md).
`happyranch workflows sequential repository-resolve` and `repository-bind`
require `--org ORG --session-id CURRENT --from-file /absolute/command.json --json`.
The canonical closed command contains exactly `format` with value
`workflow-sequential-repository-command@1`, `repo_key`, `base`, and `scope`.
There is no operation key or response cache. The existing 48KiB command bound
and repository service limits apply without a new allowance.

Both POSTs reuse U7c1's own-current ordinary task-session route boundary. The
server derives task/principal, then a SELECT-only adapter gate checks ownership
and the current selected Developer code-change visit before either service call.
Non-selected ordinary/non-sequential, browser/bearer, foreign, ended, recovery
and thread callers refuse with zero INSERT/UPDATE/DELETE and zero COMMITs.
Existing refusal codes remain: 403 audience/session, 404 absent task, and 409
sequential_carrier_identity_conflict for ordinary non-visit ownership or
sequential_repository_session_unavailable for unavailable Developer selection.
Native browser audience is explicitly excluded; no TS mirror applies. Current
session checks bookend off-loop service execution. The service's unchanged
selected/native checks remain authoritative: selection lost after the gate can
still refuse with the pre-existing transient lease. This residual window is
accepted; no atomic racing-session or filesystem fence is added.

Resolve returns a fresh current-authority receipt on each call and persists no
repository/subject/hold/evidence/business rows. The coordinator's transient
publication lease is acquired and released; successful resolve is not zero total
writes. It never binds or releases editing. Bind forwards existing behavior:
exact/narrower requests reuse the original immutable subject; drift returns a
durable Held, preserving original subject/hold bytes. An identical request
after origin drift yields `repository_changed`, which takes precedence over
original success. Broader supported scope yields the existing
`sequential_repository_subject_changed` Held; subsequent changed requests may
refuse `sequential_repository_hold_conflict`. No body-conflict policy is added.
The CLI prints the original service JSON, exits 2 on Held/refusal/uncertainty,
and never retries automatically. After transport loss the Developer may
explicitly reissue the same canonical body; current bind semantics still win.
Only positive subject COMMIT releases editing; failed COMMIT releases nothing.
U7c1 GET `repository-preflight` remains a read of the already-bound subject.
No selected-context, observer, schema, credential, permission generation,
network/effect, historical evidence or live deployment change follows.


## Independent workflow setup status (A3)

Founder-bearer GET `/api/v1/runtime/workflow-setup/orgs/{slug}` reads private
setup evidence and the bounded I1b latest report independently of OrgDep,
OrgState attachment and org database availability. Unknown slugs return a
closed 404 without an org inventory. Unexpected query/body is 422; idle is 409;
success uses no-store. Missing, malformed, unsafe or ambiguous attempt evidence
is `unknown/evidence_unavailable`, never inferred installation success.
The read-only setup event namespace is bounded to 64 attempts, 16 records each,
64 KiB per record, 4 MiB and one second per acquisition. A4 owns publication
and automatic setup; this slice performs neither.

The existing Workflows surface shows status independently of failed
definition/settings reads. The task banner returns empty only after a real
task, current authority and complete history prove sequential absence.
Corrupt, partial, denied or exhausted reads retain their original errors,
including when installation evidence reports success. A3 changes no integrity
reader, FK check, logical/SQL cap or five-second policy; I2 separately removes
load-time physical checks.

The card exposes only `integrity_report` outcome, closed reason, original
checked_at/scheduled_date and external/audit reporting. Stale results retain
their original date; missing or unavailable evidence never means today's
success. No raw integrity diagnostics cross the route. Setup/report evidence
grants no workflow permission. English and Simplified Chinese share this
behavior. No page, Audit UI, notification or required check is added.

## Sequential manager start composer (R1b2)

`happyranch workflows sequential start-compose --org ORG --session-id SID --from-file ABS --json`
is a read-only own-current ordinary manager task command. It consumes the
CLI-surface R1b1 start-context GET and emits the closed canonical `workflow_start`
decision for that manager's OWN genuine FINAL report-completion. It does not
start a run, write records or invoke the callback.

The absolute canonical UTF8 JSON input is at most 1 MiB and has exactly
`definition` (discovered identity@version), `settings` (discovered generation and
snapshot_digest), `operation_key`, `request`, `inputs`, and optional
`lower_limits`. Saved defaults supply fixed assignments. The shared @1 parser
checks request/input/limit bounds. A changed generation or digest conflicts
without emitting a decision or silently replacing pins. Preserve the input,
stable key and composed bytes; later callback admission may still refuse stale
settings. Foreign/ended/recovery SIDs, workers and retired selectors refuse.

@1 permits one run per source, fixed assignments and source-terminal semantics
(the source task ends when the run returns). Thread-originated ordinary tasks
retain only a partial thread tail with no redelivery guarantee. No thread, wake
or dream prompt offers the decision. See [R1b2 contracts](contracts/reusable-workflows.md#r1b2-read-only-start-composition-and-manager-guidance)
for the input example and exact boundaries.


## Shared Artifacts CLI/API (Slice A)

Automatic cleanup is the single default-ON org setting. Read it with
`happyranch orgs config ORG`; write it with
`happyranch orgs config ORG --automatic-cleanup on|off`. These wrap GET `/settings`
and PUT `/settings/org` with `shared_artifacts.automatic_cleanup`. First ON starts
fixed180-day legacy grace; seven-day safety checks latch automatically. OFF stops
expiry/deletion; overdue items receive the documented resume grace. The former
manual activation command/route and cleanup mode control are retired. See the
[settings shape and lifecycle contract](contracts/shared-artifacts.md#automatic-cleanup-thr-417-seq1317-amendment).

The [Shared Artifacts contract](contracts/shared-artifacts.md) owns the complete
metadata, provisional browser and transition rules. Agent/CLI upload:

```text
happyranch artifacts put FILE --agent ID (--task TASK-ID | --thread THR-ID) --purpose TEXT --retention default
happyranch artifacts put FILE --agent ID --task TASK-ID --purpose TEXT --retention reference --reason TEXT [--expires-at UTC]
happyranch artifacts renew NAME --agent ID --continuing-use TEXT --expires-at UTC
happyranch artifacts restore NAME --agent ID --continuing-use TEXT --expires-at UTC
happyranch artifacts get NAME --output PATH [--generation N]
```

POST `/artifacts` retains multipart file plus query metadata (`agent`, `task_id`
XOR `thread_id`, `purpose`, `retention`, optional `reason`, `expires_at`, UUID
`operation_id`). Missing metadata is422 `artifact_metadata_required` with
`missing_fields`; invalid origin/class/reason/expiry is422
`artifact_metadata_invalid` with field reasons. Default/reference maxima are90/180
UTC days. Partial Founder metadata is not a provisional fallback. CLI put always
requires metadata; retained Founder browser file/name-only requests are the sole
provisional exception. Shared CLI compose sends multipart files to its existing
compose endpoint with `shared_uploads=true`; real THR allocation precedes server
metadata derivation in the same transaction.

POST `/artifacts/{name}/renew` and `/restore` are bearer-protected CLI/operator
JSON grant verbs with `agent`, `continuing_use`, `expires_at`, optional
`retention`/`reason`. No browser client is added for these CLI-only actions.
Nested names remain supported. Unknown names return404; expired/recoverable/deleted
references return410 `artifact_unavailable` with owner/date/reason/recovery and
actual deletion date. CLI get prints that explanation, exits1 and leaves the
destination unchanged. Thread CLI labels unavailable shared attachments from the
same projection. Downloads never renew. API list includes tombstones and supports
`available_only=true`. Metadata-free public names with nonterminal compose
custody appear in API/CLI list as `publication_pending` with
`hold_reason=artifact_operation_pending`, the operation ID and
`reason=compose_compensation_unproven`. Generation/expiry remain null, no legacy
grace is assigned, and other files remain listed. CLI prints the hold explanation;
`available_only=true` excludes held entries. Direct GET remains503
`artifact_operation_pending`.

Full quota returns413 `artifact_quota_exceeded` with physical/reserved/requested
and quota bytes. Incomplete reconciliation returns503
`artifact_usage_unavailable`; unfinished publication returns503
`artifact_operation_pending`; missing or indeterminate B reference proof holds
replacement with503 `artifact_reference_check_unavailable`. Live references
return409 `artifact_live_dependency`; retained names409 `artifact_name_retained`.
Renew/restore and downloads still work at quota. DELETE remains preview-only in A;
there is no CLI delete. The service/model/private exercise entry points are
linked from the contract; required hosted checks stay lint/static only.

## Human-only sequential cancellation business close

`happyranch sequential-cancel-close-never-launched --org ORG --from-file /absolute/command.json`
sends once; `happyranch sequential-cancel-close-status RUN --org ORG --operation-key KEY`
reads its saved receipt. The closed body is `{"operation_key":"human-close-1","run_id":"seq-run-<64 lowercase hex>","expected_cas":1}`.
Only the existing human bearer may call this operation; agent sessions are refused.
Every no-launch predicate and complete history must validate. Success finishes
business cancellation, preserves the journal byte-for-byte and leaves native
cleanup unresolved. Exit 0 is a saved success/replay, 2 is a known refusal/input
error, and 1 requires exact-key readback after uncertain transport/COMMIT.
Do not automatically reapply or create a new key. See
`docs/operations/sequential-never-launched-close.md` for proof/refusal details
and separate deployment/live-operation authority.

## Custom task attribute HTTP API (THR-390 PR2)

Under `/api/v1/orgs/{slug}`, GET/POST `/task-attributes/definitions`, GET/PATCH
`/task-attributes/definitions/{definition_id}`, POST
`/task-attributes/definitions/{definition_id}/archive`, GET/PUT
`/tasks/{task_id}/attributes`, and GET `/tasks/{task_id}/attributes/history`
provide discovery, Founder definition controls and audited atomic value edits.
Task reads retain the existing bearer scope; definition discovery also accepts
current org-bound agent sessions. The server reports current editability and
stable refusal reasons, preserving finished-target edits for authorized callers.
Stale writes return 409 with concrete current state for deliberate reload;
archives retain stable-ID/historical reads and refuse writes. Native scalar,
initial/provenance/history and authority details are in the
[attribute contract](../specs/2026-11-25-custom-task-attributes.md#pr2-http-routes).
`api/taskAttributes.ts` and `taskAttributeTypes.ts` are handwritten mirrors.
Plain creation and CLI ship in PR3 below; roots filters/export ship in PR5
below. Other creation producers, UI and score seeds are separate slices.

**Settings definition keys (THR-390 PR10).** Settings › Task attributes asks
for display name, type and optional rubric/constraints; the server generates
and returns the stable key. Create has no key input. Edit shows the key
read-only and both web writes omit `key`. Renaming the display name never
changes the key. Advanced HTTP clients can still supply an explicit create
key or explicitly change an unused key before first use; historical keys are
never reused. POST omission alone requests generation; explicit invalid keys
refuse and occupied explicit keys still return 409, with no auto-suffix.
Generation checks base, `_2`…`_1000` against all historical owners in the
create transaction; exhaustion returns 422 on `name` and asks for another name.
CLI has no definition-create verb; `attributes list/show` discovers keys and
`history --key` remains a filter.

A lost/unreadable keyless-create response or any 5xx (including post-forward
502 `incomplete_body`) stays unknown: no 5xx status/code alone proves no effect.
Native owner admission refusal is retryable because the write callback has not
run; validation 4xx handling is unchanged. Save, Enter and Retry are disabled
while unknown. Check list shows current definitions without attributing any row
to that request. Only a successful check in this unknown episode enables
Acknowledge and close, which closes/forgets this owner without claiming Saved
or Not saved. Both actions also appear in its shared hold panel and desktop
close/Quit gate. Other owners still hold. A failed/cancelled check keeps the
hold. A late own success before acknowledgement settles normally; after it,
late results are ignored and the list refreshes without a saved claim. Creating
again requires a deliberate new editor and may duplicate the unknown commit.
Edit/archive retain their existing stable-ID reconciliation.

**Browser task-attribute editing (THR-390 PR7, flag `task_attributes_ui`).**
Task detail shows an Attributes card in the rail listing every item of
`GET /tasks/{id}/attributes` (all active definitions, plus archived ones with
evidence) with its value, provenance and original admission value. `timing_unknown`
has no badge; history shows “We can't confirm whether this value was supplied
before the task was dispatched.” in the en/zh-CN catalog. The browser
is the Founder path (it never sends `session_id`). Editing renders only the
server `editability`: there is no lifecycle rule, so finished tasks stay
editable unless the server refuses, and the same server refusal copy appears on
the card, at editor entry and after a refused save. Archived definitions are
read-only and their values cannot be written. One Save is one atomic PUT of
the changed fields, each carrying its read `expected_version` and
`expected_revision`; any refusal saves nothing (409 keeps the draft and offers
Reload latest, 422 maps `changes.<i>.value` to fields, a lost response is
"Save outcome unknown" until Refresh to check; never an automatic retry).
History uses the embedded projection, is append-only, shows the original
estimate as immutable and labels Founder actors from `actor_kind`. Production
has it on since PR9. Details: `web/ARCHITECTURE.md` § Task attribute values.


## Roots attribute filters and export (THR-390 PR5)

`happyranch tasks --roots` opts into `GET /tasks/roots`. Plain `tasks`
continues using `/tasks`, including descendants. Repeat `--attr-min KEY=NUMBER`,
`--attr-max KEY=NUMBER`, `--attr-set KEY`, and `--attr-not-set KEY`.
All attribute predicates AND with `--agent`, `--status`, `--block-kind`,
`--before TASK-ID`, and `--limit`. Agent names resolve to permanent IDs as
usual. Rows include current typed `attribute_values` for exactly the filtered
keys; text prints sorted `key=value` or `key=<not-set>`.

Keys match `[a-z][a-z0-9_]{0,63}` exactly. Bounds use finite JSON number syntax,
at most 128 ASCII characters: no whitespace, leading `+`, leading zeros,
NaN, infinity, booleans or quoted numbers. Integer precision is preserved;
fractional bounds on integer-only definitions are valid. Ranges are inclusive
and imply present; zero, false and empty strings are set. Never-supplied and
cleared values are not-set. Each operator/key may occur once; min+max and
set+range are allowed; inverted bounds and not-set+set/range refuse. At most
16 distinct keys and 64 predicates. HTTP uses repeatable `attr_min`,
`attr_max`, `attr_set`, `attr_not_set` arrays; encode once, including the
`+` in exponents as `%2B`.

Archived definitions' current keys remain filterable while the definition
exists. Renamed-away reservation-only keys, unknown keys and other-org keys
return 422 `attribute_filter_unknown_key`, even with no rows or a missing
cursor. Other stable filter codes are `attribute_filter_invalid`,
`attribute_filter_not_numeric` and `attribute_filter_inverted_range`.

```bash
happyranch tasks --org example --roots --attr-min effort=3 --attr-max effort=7 --status in_progress --agent worker --json
happyranch tasks --org example --roots --attr-set ready --attr-not-set comment --limit 20
happyranch tasks --org example --roots --attr-min effort=-5 --export csv --output /absolute/task-roots.csv
happyranch tasks --org example --roots --attr-min effort=-5 --export json --before TASK-123 --limit 1000
```

`--export json|csv` reads one server page from
`GET /tasks/roots/export?format=json|csv` (HTTP defaults to JSON).
`--output PATH` saves exact successful response bytes; otherwise stdout
receives those bytes with no added newline. Continuation hints use stderr.
Export requires `--roots` and conflicts with `--all-pages`, `--json` and
`--pause-overview`; roots/filter/before also conflict with pause-overview.
`--output` without export and roots-only options without roots exit 2 before
HTTP. Export server/transport failures exit 1 on stderr and preserve existing
output files.

Export-only caps: default20 rows, explicit integer1..1000 (else422
`task_export_invalid`); max256 selected attribute columns and 8MiB encoded
body (else atomic413 `task_export_too_large`). No silent column omission or
partial attachment. Existing roots list limits remain unchanged. Full pages
return their final ID as next cursor even if the next page is empty:
`X-HappyRanch-Page-Full`, `X-HappyRanch-Export-Limit`, and conditional
`X-HappyRanch-Next-Cursor` describe continuation. Repeat the same filters with
`--before` to export another page. Ordinary roots `--all-pages` traverses
pages; export never auto-pages. Each request has one coherent snapshot;
separate pages can observe separate commits.

Both exports contain task ID, first200 Unicode code points of brief, stored
status/agent/created date, then every active attribute plus filtered archived
keys in key order. JSON preserves native scalar/presence distinctions. CSV is
UTF-8 without BOM, RFC4180 quoting and CRLF records; booleans are
`true`/`false`, absence/null agent and present empty string produce empty
cells. Every CSV cell beginning `=`, `+`, `-`, `@`, TAB or CR gains
one leading apostrophe, including numeric negatives: -5 becomes `'-5`.
JSON never receives that neutralization. Both formats are read-only attachments
with the same bearer/org authority as roots and `Cache-Control: no-store`.

The [list/export contract](../specs/2026-11-25-custom-task-attributes-list-export.md)
defines response schemas, stable refusal reasons and L01–S01 cases. Focused
checks extend `uv run --frozen python -B -m unittest scripts.test_task_attributes -v`.
PR6/PR8 own the handwritten TypeScript filter/value mirrors and browser filter
UI; PR5 changes no `web/` files. The web Tasks page has no export control: the
Founder had it removed (THR-404), with its TypeScript client. Export is
available through the CLI and HTTP route above, which are unchanged.

## Optional task attributes in the CLI (THR-390 PR3)

`happyranch attributes list|show` discovers definitions with current key, type,
constraints and description. `list --include-archived` includes retained
archives; `show KEY_OR_ID` resolves a current key or stable ID. Historical keys
are not aliases. Every verb supports `--org`, `--session-id` and `--json`.
Text output is an indented complete API response; JSON output preserves native
values, typed presence, initial state, history and editability.

```bash
happyranch attributes list --org example --session-id SID
happyranch attributes show effort --org example --session-id SID
happyranch run --org example --owner worker --brief "Work" --session-id SID --attr effort=4 --attr ready=false
happyranch attributes get TASK-123 --org example --session-id SID --json
happyranch attributes set TASK-123 effort 6 --org example --session-id SID --note "Updated estimate"
happyranch attributes clear TASK-123 effort --org example --session-id SID
happyranch attributes history TASK-123 --org example --session-id SID --key effort --json
```

Keys above are illustrative; no definitions or required scores are seeded.
Plain `run` (POST `/tasks`) accepts repeated distinct `--attr KEY=VALUE`, also
with `--attach`. It splits on the first `=`. Numeric tokens follow finite JSON
number syntax, preserving integer precision; Boolean tokens are exactly `true`
and `false`; string RHS is literal, including empty text, whitespace, quotes,
Unicode, `null` and additional `=`. Duplicate/malformed pairs refuse before a
mutation. Current server definitions remain authoritative. Absent attributes
and `{}` record positive empty admission; explicit null/non-object input
refuses. Any invalid field refuses the whole create with field-keyed reasons
and no task row. There is no inheritance, automatic scoring or default value.
Delegate/fanout/then also support their own initial maps; thread dispatch accepts
`attributes` in its `--from-file` JSON and repeatable `--attr KEY=VALUE` with
the same parser as `run`. Distinct keys merge; duplicates across file/flags
refuse. No attribute keys are special.

Task, ownership, attachment links, initial values, admission/history and success
audits commit jointly before enqueue. Original estimates remain immutable when
later set/clear commands append events. Set/clear use a fresh read's definition
version and value revision, send once and exit nonzero on refusal or uncertainty.
No conflict or lost reply is automatically replayed. Read back before issuing a
new command. In a thread turn, get/set/clear/history use all of
`--thread-id THR-ID --invocation-token TOKEN --as-agent PERMANENT_AGENT_ID`
instead of `--session-id`. The API receives query `thread_id`, `invocation_token`,
`agent`. Partial/mixed proof refuses with 422. The pending token is validated
without consumption, the same owner/owning-manager roster authority applies,
and history records the agent; bearer remains required. Existing history rows
are not rewritten. Session proof is forwarded unchanged to PR2 routes and never
retried as Founder. Definition writes remain Founder-only; task edit authority
is unchanged. A plain create retains its existing trusted Founder attribution;
its optional SID is for discovery and introduces no new create authority.

The reusable creation adapter is `runtime/task_attribute_admission.py`; its
caller-owned writer contract is recorded in the PR3 spec. System producers record
empty admission at creation (cleanup, schedule/work-hours tasks, orchestrator roots,
distillation, supersession, sequential workflow carriers/visits and newly allocated
legacy no-map chain legs), including orgs with no definitions. Internal knowledge
distillation retains its binding
transaction. Existing rows/recovery are never backfilled; see the spec for the
complete creation-path inventory.

## Health entry point — System health panel (THR-408 seq65/seq68)

Health is daemon-wide, so it is not an org sidebar item. The AppShell passes a
global "System health" / "系统运行状况" button into the AppBar
(`globalControls`, before language and theme; prototypes and stories render
the AppBar without it). It opens `features/health/HealthPanel.tsx`, a
near-full-screen Radix dialog (inset 24px from `md`, full screen below) whose
header holds the title, the scope line "Shared across organisations on this
daemon" / "本守护进程上的所有组织共享", the live chip and the close control;
the Health view scrolls below it inside its own localized error boundary.

Routing uses the react-router background-location pattern
(`features/health/healthPanelRoute.ts`): the button pushes `/orgs/:slug/health`
with `history.state.healthBackground`; `AppRoutes` renders the main tree at
that background (the page underneath stays mounted with its scroll and drafts)
and a second tree renders the panel. Back, Esc, the close control or an overlay
click close it and return focus to the button. A direct load has no saved
background and shows the panel over the org Home; closing replaces the Health
entry with Home. Health's own `?evidence=` replace-navigation carries
`location.state` so the background survives. The contextual owner gate
classifies these transitions by that background page (see the owner gate
section), so a dirty or pending editor underneath stays mounted with its draft
and no Unsaved changes prompt appears. The dialog sets `aria-modal="true"`. The button's attention dot uses
`liveWarnings` (the panel's snapshot-derived warnings) from the existing
`useMetrics` read: its observer polls at 15s only while the panel is closed
(`useMetrics({ poll: false })` while open), so a tab keeps one 15s `/metrics`
poll. The dot is never colour alone: the accessible name becomes
"System health — needs attention" / "系统运行状况 — 需要关注".

## Health cleanup notice (#1944 C12)

The Health page consumes optional `host_sessions.residue.cleanup_recovery` from
its existing 15s metrics poll. Health and Work now show a known discovery
problem as the last reported finding with localized guidance. Fresh active
checks explain the pause on new tasks and replies across all organizations.
Publication, survivors and watch pressure remain visible. A stopped checker
makes no retry promise. After a failed refresh or stale source, show cached
findings as historical and omit the next check. Missing measurements never
mean clear. Unknown discovery codes are ignored. With no known finding,
checking/retrying says “Checking that a previous
session has fully stopped; auto-retrying.” / “正在确认之前的会话已完全停止；系统会自动重试。”
Survivor and pending-evidence variants explain paused new sessions and automatic
checks/publication; unavailable recovery promises no retry. Known counts and
last/next times are localized. Missing old fields claim nothing; clear state hides
the notice; a remaining unrelated block is still shown at zero cleanup records.
Observed inotify watch pressure adds plain-language file-watch-capacity context.
No manual recovery action, route, new request or dependency is introduced.

The public mirror shares fixed state/reason/count/time/cause fields and exposes
no org/unit/PID/secret/raw-error detail. Optional `discovery_reason` reports
the last substantiated inventory problem independently of `host_cause`. It
may remain while busy or stopped. Absence alone makes no admission claim. Null counts/times mean an unavailable
observation. See the [host notice contract](../specs/2026-08-24-host-resource-concurrency.md#cleanup-recovery-notice-1944-c12)
for coordinator truth and read-only detector limits. Existing browser evidence
`web/scripts/w4a-browser-evidence.mjs --slice host-cleanup` covers every variant in
en/zh-CN at 390x844/1440x900, original action/focus/selection preservation, no locale
HTTP between polls and the separate existing poll cadence. Synthetic API fixtures
establish presentation only; real coordinator/composer assertions own API truth.

## Health reliability W1 (THR-408)

`features/health/HealthPage.tsx` with `HealthPanels.tsx` follows handoff v1.1
(`docs/product/prds/2026-11-28-health-metrics-claude-design-handoff.md`) items
1–3. `hooks/metrics.ts` reads `/metrics` every 15s and bucketed
`/metrics/history` every 60s (1h/24h/7d → 60/288/336 buckets), both with an
immediate refetch on tab return. History is keyed by window token only, so each
refetch advances `[now−W, now)` and a late response for an older selection
cannot overwrite the newer one; there is no placeholder data. Source age is
`(as_of − observed_at)` plus browser time since that response, re-derived every
second: current sources are stale above 45s, collection persistence and the
latest stored sample above 180s, equality fresh. Browser fetch success never
renews evidence; an older daemon that omits a field shows Unknown.

The context band states scope (“Daemon · all loaded organizations”), window
bounds, timezone, browser transport, live-source tally/details, persistence
time/failure counter, history slot coverage and restart markers; warnings
precede content. Founder THR-408 seq58 (2026-12-03) removed launch tiles,
launch evidence drawers, the launch source row/warning and the investigation
panel. Work now holds session capacity, queue/original oldest wait/head reason,
a Cleanup block, exclusive task states and retained/observed-live/unknown jobs.
Cleanup has its own `host_residue` freshness and observation time, obstruction,
counts and raw block reason. Failed/unwired reads remain Unknown; fallback
zero/false shapes are never measurements. No empty or single-tile investigation
panel remains. Older daemon launch fields are ignored.

## Health reliability W2 (THR-408)

Handoff v1.1 items 4–5 (S05/S06/S10/S13/S14). `features/health/HealthTrends.tsx`
draws five bucketed series (tasks, active sessions, admission queue, run-step
queue, jobs recorded running) on a real
time axis over the response's `[since, until)`. Ticks are local wall-clock
times (10 min / 3 h / local midnight) built with local `Date` arithmetic, so a
DST change shows as uneven tick spacing plus a “clock change” note; the axis
never stretches. y is the bucket's sampled maximum; the API has no in-bucket
peak instant, so a peak's time is its bucket interval. Hatched = no samples
(gap, unknown not zero). Two sampled buckets are joined only when their
minute-slot counts prove the collection gap between them is under 180s: the
API exposes no in-bucket sample times, so with O of E slots observed the last
sample is no earlier than slot O−1's start and the first is before the end of
slot E−O; the bound is that tail + any empty run + that head. Adjacent full
buckets (and one empty 60s bucket in the 1h view) stay joined; two adjacent
buckets each missing a slot, or any longer empty run, break. A line also never
joins across a restart, a bucket missing ≥2 minute slots or a bucket where the
source value is missing from some samples (hollow, unconnected points).
Restarts: explicit ▼ when the boot ID changed inside a bucket or between
adjacent sampled buckets; inferred ▽ when it changed across a gap (moment
unknown), only `daemon_started_at` changed, or the API reports
`inferred_from_uptime`. Uptime inference compares valid finite non-Boolean
values >=0 in snapshot ID order (not timestamp order), skipping examined
unusable rows and looking before the selected range when needed. The later
observation's recorded time determines the bucket; no exact time/event count
is implied. Explicit evidence wins within a bucket. The inspector reads a boundary
restart as the previous bucket's last boot → this bucket's last boot and an
in-bucket restart as first → last; when the earlier boot is unknown it says so
instead of showing a pair. Invalid samples ✕. Markers are capped at 200 per kind with a
“more markers” note, never an exact total; counts are slots/samples, never
percentages. Each chart is a focusable `role="slider"` (←/→, Home/End,
Page Up/Down for the previous/next gap or restart) and accepts tap/click; one
shared inspector shows the interval, samples, observed/expected minute slots,
invalid samples, restart evidence (boot IDs, latest start, unknown-epoch
samples), every series' peak/mean/source-sample count and the series
definitions. Selection is stored as a time, so 60s refreshes and window
changes re-resolve it without moving focus; only user moves are announced.

`HealthDiagnostics.tsx` (supporting diagnostics, AC-H10): late scheduler loops
are their own block from `loop_health`, re-deriving late/on-time from the
source tick age against the duration-aware threshold. Late, no tick since
start, no threshold yet, clock schedule (`interval_seconds` null) and on-demand
(interval 0, no alarm) are distinct. The daemon reports no disabled state, so a
loop with no tick is never labelled disabled. An older daemon without
`loop_health` lists raw `loops` ticks with “lateness unknown”. Also: last
completed run-step duration, backend probe name/version/health/capabilities
with its own source age, the process-local receipt breakdown labelled with its
own window (last N of ≤64, cleared on restart), and the
HTTP retained-sample table labelled as ≤1,024 in-memory requests per route.

W4a harness: `crossTabSwitch` finishes the storage-event switch and its
quiescence before re-focusing the page and returns `localeEnd`, splitting the
ledger into locale-caused traffic (must be empty) and tab-return traffic.
`--slice host-cleanup` compares the latter with a no-locale tab-return control,
so Health's approved D3 refetch on tab return is accounted separately and the
locale check is not weakened.
`--slice health-trends` (`health-trends-browser-cases.mjs`) renders the real
Health route with synthetic bucketed history and checks the line joins above
(4/5 + 4/5 split, one vs two empty minutes) and the restart inspector wording,
in en/zh-CN, light/dark, 1440x900 and 390x844.

The context band counts the same classified explicit/inferred marked buckets
as the chart and inspector, including uptime inference. It does not count
restart events. Optional history coverage `restart_evidence_pending` is scoped
to the selected range and its predecessor chain; pending keeps usable scalar
gauges and proven markers, with explicit incomplete text. Once filling ends,
`restart_evidence_unavailable` qualifies rows with neither boot ID nor usable uptime.
Absent optional fields use the older payload's conversion/unknown-epoch
coverage. Loading, empty and unavailable states do not assert restart absence.
New selections use separate cache entries without previous-range placeholders.

Work now translates `capacity_full` as all session slots being in use in en
and zh-CN. Other reasons remain verbatim and null keeps the older-daemon text.
HTTP method badges use local `text-text-primary` on `bg-info-soft`, retaining
the shared design-system tokens and shared StatusBadge behavior elsewhere.

## Health receipt evidence (THR-408 seq58)

The retained session receipt Drawer opens from “View receipts”.
`useReceiptEvidencePage` reads `/metrics/receipts`, at most 50/page, newest first,
from the process-local window of at most 64 receipts (cleared on restart).
More-results/end/unknown states remain explicit. Pages do not poll or refetch
on focus; restart begins a fresh read generation. Previous/next/restart focus
the destination heading or limit/empty state after it renders. Read errors keep
the last observed receipt count and its original clock, labelled retained when
current data is unavailable. Expired cursors return 409 and invite restart.
Receipt fields preserve separate primary/cleanup outcomes and measurement
provenance; meanings remain available. Close/Escape returns focus to the opener.

The URL keeps `evidence=receipts`. Bookmarked obsolete launch kinds and old
`hr-health-return` snapshots with such kinds open plain Health, with no empty
or broken drawer; obsolete org/scope parameters are discarded. Health keeps
its selected history window. Bilingual/accessibility, source identity and
investigation-link requirements still apply to every link that remains
(Product Lead THR-408 seq62).

D35 adds the read-only `happyranch workflows sequential source-runs --org ORG
--session-id SID [--cursor CURSOR] --json` beside start-compose. Its closed
`workflow-sequential-source-runs@2` response contains source identity, independent
`has_unfinished`, up to 32 unfinished-run headers and nullable `next_cursor`.
Each continuation revalidates exactly start-context/v2's current own ordinary
executable team-manager SID/CLI audience, native ancestry/Pause, binding lease
and current authority. It accepts no bearer/browser/recovery/foreign audience
and writes nothing. The CLI performs one bounded GET without Founder
credentials and strictly parses the separate response. StartContextV2 and the
composer parser are untouched. Cursors bind org/source/version/kind; an empty
page with `has_unfinished=true` never authorizes done.

## Team-manager workflow creation

```bash
happyranch workflows authoring create --org ORG --session-id SID --from-file /absolute/create.json --json
```

The CLI sends the exact file bytes once to
`PUT /api/v1/orgs/{slug}/workflows/sequential/authoring/v1/agent/create?session_id=SID`.
Use the canonical Save format below with null identity and base version 0.
Only the current assigned team manager in an active, non-recovery task
session may create. The server rejects an Authorization header with 401
`bearer_not_accepted`, a worker with 403 `team_manager_required` and an
edit, retirement, settings command or preset target with 403 `agent_create_only`.
Validation errors match Founder Save. Every new identity starts Disabled.
The Founder controls edits, retirement and Allow or Disable.

On success retain the `org-workflow-receipt@2` and its original file.
After transport uncertainty the same eligible manager may resubmit those
exact bytes with the original key. A different body with that key returns
409 `operation_conflict`. The [creation contract](contracts/reusable-workflows.md#team-manager-creation)
describes verified provenance and the audit event.

## Founder workflow authoring

Use the existing Founder bearer and attached org under
`/api/v1/orgs/{slug}/workflows/sequential/authoring/v1`. Responses carry
no-store. Only the Founder can use these five routes. Org list and
detail entries include the original `created_by` without a session ID.
A manager discovers
active workflows separately through the CLI-only `start-context/v2`
with session_id and index=1. Page with after, then replace index and after
with one definition or one to eight distinct definitions parameters.
The @2 start-compose CLI issues one exact GET for the batch and preserves
repeated members. The genuine task completion performs admission. The [document contract](contracts/reusable-workflows.md#document-grammar-and-diagnostics)
lists field errors, caps and translation rules.

| Method and path | Result |
| --- | --- |
| GET /workflows | Active heads including installed read-only generic presets on page one. Pass next_after unchanged as after until null. |
| GET /workflows/{definition_id} | Active saved document, high_water and resolved legend or read-only preset definition. Historical IDs remain available through Setup detail. |
| PUT /retire | Send canonical org-workflow-retire@1 with operation_key, submitted_revision, identity, base_version and definition_digest. Only the current org head or installed Coding v3 can retire. Exact replay returns the original receipt before comparing current state. Read back uncertain results by key without resending. |
| PUT /save | One canonical org-workflow-save@1 envelope. Success returns the original org-workflow-receipt@1. |
| GET /operations?operation_key=… | Original committed receipt. Missing returns 404 operation_not_found. |

GET bodies must be empty. Reject extra or duplicate parameters. Send
application/json in strict UTF-8, sorted keys, compact separators, verbatim
Unicode, no duplicate properties, floats or NUL. Over 131072 request bytes
returns 413 request_too_large before parsing. Malformed or noncanonical
commands return 422 invalid_request. Over 98304 document bytes or 131072
compiled bytes returns 422 invalid_document at /document. A changed
command under a used key gives 409 operation_conflict. Other conflicts
include base_version_stale, retired and preset_read_only. Older layouts
need offline migration.

For example, create with identity null, base_version 0, fresh independent
32-lowercase-hex operation_key and submitted_revision, format and document.
If Save R loses its reply while R+1 is typed, keep R's lock across reload.
GET the original operation only. A matching receipt at version 1 binds the
draft to the assigned identity and confirms R alone. Preserve R+1 dirty
at base 1 even if another editor saved version 2. If an edit at base 1
returns a definite precommit validation refusal, correct the indicated fields
and deliberately submit with a new key. A GET miss, ambiguous response,
lost access or mismatched receipt never authorizes resend or unlock.

The browser coordinates Save and Setup through short exclusive Web Locks
and a verified localStorage record scoped by origin, org and Founder.
Keep the same new-draft ID on reopen. Local storage is visible to same-origin
code. Never persist credentials or raw errors. If storage cannot be verified,
do not send. Setup shows a localized alert when it cannot claim the action.
Quarantine unreadable local ownership and use only verified
server state until resolved. The server checks the request digest, original
operation and current version. Setup compares generation and exact pin.

An observing tab can release an imported Setup lock when the verified
journal records settlement of the same owner, operation key and command
digest. A matching original receipt or a definite precommit refusal records
that settlement with the release. The journal keeps the latest 32 Setup
settlements so a tab returning from another page can match an earlier claim even
after another operation settles. A newer pending claim still blocks every Setup
action in the org (the lock is org-wide, whatever identity the claim names).
Missing, evicted or corrupt evidence leaves the lock in place.

A claim whose identity has no form on the page (THR-436 PR 3: an older
browser's Draft → Review command, or Coding while it is not listed) shows a
read-only "Check original operation" panel above the form, bound to the frozen
org, identity, command kind, operation key, owner and digest. It only GETs that
operation's original-kind lookup and never sends a PUT. A matching receipt
releases only that claim, is filed under the claim's own identity (never the
Coding form's receipt, generation floor or current-settings cache) and is shown
as a confirmation notice. A lookup miss, foreign or mismatched receipt, error,
access refusal, corrupt storage or a late/superseded response keeps the lock.
Any lookup (panel or form) durably releases only the journal claim of the owner
it froze at import or at its own send; another owner holding the same key and
digest is neither adopted nor released. A confirmed original never unlocks on
its own: the same step re-reads the journal and imports its current pending
claim (for example a newer Coding claim whose tab's settlements evicted the
original's proof), so the controls stay locked until that claim's own receipt.
Unreadable storage keeps the original.
The sender still has to resolve its own conflict explicitly.
A tab ignores storage updates while it holds its own send or conflict, so it
gives that ownership up only through the same reconciling read: a late own
success or definite refusal, and an explicit "Continue from current
configuration", import any claim another tab left pending meanwhile (for
example an older browser's Draft claim) before a control unlocks. Adoption
still needs the explicit click and its generation floor; unreadable storage
keeps the conflict, and a newer fence is never replaced.
After a new send or lookup, an older lookup's receipt or error cannot
replace the newer result. A conflict retains the rejected operation key
and the action to continue from the current configuration.

## Workflows tab editor (THR-424 v4)

The Workflows tab is list / view / create / edit / delete only, plus Allow runs
on a Disabled org workflow's view (below). It has no Runs or
Setup sub-tabs, no preview step, no mobile layout and no agent assignment.
Delete (Remove from organization for Coding) is described at the end of this
section.

| Route | Surface |
| --- | --- |
| `/orgs/:slug/workflows` | List of active heads and shipped presets (name, preset tag, node count, paths). Clicking anywhere on a row opens that workflow's read-only view (the title link is stretched over the row, so it stays one tab stop and middle/Cmd-click opens a new tab); the Edit, Delete/Remove and creator task controls keep their own actions. Loading, empty and error-with-Retry states; never an empty claim on error. When the authoring read returns `migration_required`, the list and the read-only view instead show the "Workflows needs a server update" screen with a "Check again" button that refetches, and the raw code sits under a collapsed "Technical details"; other read failures keep the error-with-Retry state. On a detail 404, a confirmed retirement redirects to Workflows, an unconfirmed delete offers Check status, and otherwise the "This workflow no longer exists" panel offers Back to Workflows (see the retirement and recovery notes below). |
| `/orgs/:slug/workflows/w/:definitionId` | Read-only view: numbered nodes, responsibilities, next paths and the built-in "Can't proceed" row. Delete / Remove from organization when `actions` include `retire`. |
| `/orgs/:slug/workflows/w/:definitionId/edit` | Editor (org documents with `edit` in `actions`); anything else redirects to the view. |
| `/orgs/:slug/workflows/new`, `workflows/new/:draftKey` | Create; the draft key keeps the same local draft on reopen. Both routes mount only when creating is permitted (below); otherwise a "Creating workflows isn't available" panel, with Retry after a failed list read. |
| `/orgs/:slug/workflows/setup` | Redirects to `/orgs/:slug/settings/organization#workflow-setup`, keeping the query. Setup no longer reads `?workflow=` (THR-436 PR 3); an old `?workflow=draft-review` lands on the default Coding view. |
| `/orgs/:slug/workflows/runs` | Redirects to `/orgs/:slug/workflows`. Run detail `workflows/runs/:runId` and `workflows/definitions/:definitionId` stay. |

The list shows actionable rows as soon as a page arrives. It follows
`next_after` in order, including across empty pages, until null. The loading
message stays below the rows while more pages are coming. Only successful
exhaustion can show an empty list or establish that a pending Delete has no
row. A failed read hides the rows and keeps original-key recovery available
for pending Deletes. Refresh and Retry start at page one. A repeated cursor
fails the read. Replacing a read immediately hides its rows and actions,
even if the browser is offline and the new first page cannot start yet.
The list stays in its loading state until the read resumes. Only pages
from the current read can show rows or restore actions. Late pages from a
replaced read or a different organization cannot bring back a confirmed removal.
The list tracks a pending Delete as soon as this tab stores the claim,
even if the sending row disappears before the reply. After Refresh, a
returned row keeps Edit hidden and offers the original status check.
Only a failed read or exhausted list without that row moves the check
to the journal panel. Absence alone never settles the claim.

`/orgs/:slug/settings/coding` also redirects to Settings → Organization, keeping the query.
Setup (Coding Allow/Disable new runs, read-only limits, the setup status card
and the read-only original-operation panel) renders in Settings → Organization
under "Workflow setup". There is no workflow choice since THR-436 PR 3.
Both clients replace the old URLs with `/orgs/:slug/settings/organization`
and preserve the query. The browser keeps the literal `#workflow-setup`
anchor. On `happyranch-app://app`, the same link selects `workflow-setup`
in the Organization history entry so the document URI stays usable by
the bridge. When the app receives the document, it maps a direct link before
the initial status read. Linux rejects a cold document request containing
a fragment before the web app can run. Reload and same-document history
traversal retain the mapped selection. Setup ignores the old preset
query. Back skips the redirect.

Browser authoring and authoring reads require the Founder bearer.
The separate manager-create endpoint is CLI-only. Read-only rendering is driven by
the server's `actions`. Release presets (Coding) are read-only with the
"Shipped preset" banner. A withdrawn preset (Draft → Review, THR-436) that an
older server or cached read still returns is never shown: no list row, link,
banner or Edit, and its detail URL renders the existing Not found state. A
same-name org workflow is unaffected. An org workflow without `edit`
shows a read-only banner and no Edit link.

Created by and Allow runs (THR-424 v4 item 3). List and detail reads carry
`created_by` from the verified version-1 receipt. For an agent-created org
workflow the list row and the detail header show "Created by <agent> · <TASK-n>":
the agent's current Name · ID (the shared `IdentityName`) and a link to the
creating task, so same-named workflows can be told apart. Founder-created
workflows and presets show nothing extra. The org workflow detail view (not the
list, and not while a Delete from this browser is unconfirmed) reads the
existing settings view (`GET /workflows/sequential/views/v2/settings`) for its
identity. Outcomes, original-operation lookups and confirmed receipts share the
Settings → Organization Setup memory for that org and identity, so they survive
navigation and locale changes (PR #2178 round 2). The view claims "New runs are
disabled" or "New runs are allowed" only from a current, successful read whose
settings pin matches this exact head (identity, version and digest). While any
settings read is in flight it shows only "Checking whether new runs are
allowed…", never the previous state (PR #2178 round 3). Known retirement
(below) takes priority over everything else; after it, a read error (including
an access-fenced read) takes priority over every other state and shows the code
with Retry. A failed network refresh shows "Run settings may be
out of date" with Refresh and claims neither state. Settings pinned to a
different version show "This workflow has changed" with Refresh and a link back
to Workflows. A confirmed receipt is shown as history ("Admission confirmed at
generation N"); it stands in for current state only while the matching read is
older than it, never below a newer read. When Disabled, the Founder gets an
"Allow runs" button. It is enabled only on a current read (loaded, not
refreshing, pinned to this head) with no conflict and no other settings send
outstanding in the org. It sends the existing `workflow-sequential-admission@1`
command (Allowed) to `PUT /workflows/sequential/settings/admission` with the read
generation and definition pin, through the same provider fence and journal as
Settings → Organization. On a confirmed receipt the view reads Allowed and the
button disappears.

Only a definite refusal shows "Runs weren't allowed" with its code: a request
the browser never sent, or a precommit refusal the provider releases. A desktop
`429 {"detail":{"code":"too_many_requests"}}` (the client's `ThrottledError`) is
the shell's pre-forward refusal of that exact PUT, so it is settled as not sent
(PR #2178 round 4): the journal releases that operation's claim, the provider
reconciles the journal and releases the org lock, and the view shows "Runs
weren't allowed" with "The request wasn't sent. Nothing changed" and the code
`too_many_requests`. Settings → Organization shares this provider settlement,
keeps that reason and shows "The request wasn't sent because HappyRanch had too
many requests in progress. Nothing changed; try again." with the code (PR #2178
round 5); it no longer reports a browser-storage lock failure for it. It is never resent automatically. The daemon itself never
answers `too_many_requests`, so only the shell's pre-forward throttle is
classified this way; other 5xx and transport failures stay uncertain, and a
lookup miss still proves nothing.
`sequential_definition_retired` (the workflow was deleted elsewhere before
publication) is such a refusal. The provider and journal release its claim (the
org lock is released) and the view shows "This workflow was deleted", with no
further Allow. Known retirement (that refusal, a Delete this page confirmed,
or a Delete of this exact definition ID that another tab of this browser
confirmed with a verified receipt, recorded in the journal's confirmed
retirements) takes precedence over both admission states and over a read error,
even on an already loaded detail (PR #2178 round 4). The view takes the pending
Delete and the confirmed retirements from ONE journal snapshot, the detail
page's own read; the run panel never starts a second, independent read. Until
that snapshot has been read the view shows only "Checking whether new runs are
allowed…" and offers no Allow (PR #2178 round 5). Under the journal lock, a
fresh admission (or settings) claim for a definition ID in the confirmed
retirements is refused before any PUT and settles as known retirement ("This
workflow was deleted", code `sequential_definition_retired`, nothing sent), so
a click queued before the retirement landed never sends. Settings →
Organization settles that same lock-level refusal as known removal: "This
workflow was removed. Nothing was sent or changed." with the code, never the
browser-storage lock message, which is reserved for actual storage failures.
The retirement banner shows a diagnostic code only when it is
`sequential_definition_retired`; an earlier attempt's code (for example
`too_many_requests`) is not shown beside a journal-only retirement (PR #2178
round 6). Retirement
only appends a tombstone and settings keep returning the last row, so a later
read showing a retained Allowed row never brings back "New runs are allowed". A
retirement lookup 404 never releases anything. `sequential_definition_conflict`
(the shown head is no longer the active head) invalidates the read it was sent
from at once: Allow locks and the view shows "This workflow has changed" with
Refresh and a link to Workflows. Allow can be sent again only after a settings
read made after that refusal settles with a pin matching this head, so two
clicks never send two PUTs on the same obsolete basis without a read between
them. Any other failure (5xx, lost
transport, unverifiable reply) is uncertain. It shows "Allow runs isn't
confirmed" with the operation key and "Check original operation", which reads
only that original request and never resends. A matching receipt clears the
lock and any earlier failure, and the view then reads Allowed. A missing or
mismatched original stays locked. A refusal is never shown beside a current
Allowed read.

A CAS conflict (`sequential_settings_generation_stale` or
`sequential_settings_operation_conflict`) is never adopted automatically. The
rejected key and action stay held across navigation, and Allow stays locked. The
view asks for Refresh until a fresh matching read qualifies: for
`generation_stale` it must be strictly newer than the refused expected
generation; for `operation_conflict` it may be at that generation or newer; in
both cases it is never below a known commit (the same rule as the Setup form
above). Only then is "Continue from current configuration" enabled. That
explicit Founder action releases the conflict, after the provider reconciles the
journal, and Allow becomes available again on the current read. If the
qualifying read already shows Allowed (another change was applied first),
nothing is left to continue: the view settles the conflict through the same
journal reconciliation without adopting any write, shows "New runs are allowed",
and reports the failed attempt separately and neutrally ("Another change was
applied first"), never as "Runs weren't allowed" beside the Allowed state.

Recovery is reachable without the original detail, with phase-specific
instructions. While another org run setting is outstanding, every other org
workflow's detail locks Allow and shows the same original-operation panel as
Settings → Organization (THR-436). For genuine uncertainty it offers only Check
original operation, which reads only the original key; the confirmation is
filed under that workflow's identity, and a missing or mismatched original stays
locked. For a refused conflict it says the request was refused and offers
"Continue from current configuration" from a qualifying read of that identity's
settings (same rule as above), which releases the lock only after the provider
reconciles the journal; nothing is sent. While a request is being sent it says
so. The Workflows list shows that panel for an uncertain or conflicted
org-workflow run setting, also after its workflow was deleted, so another
workflow is never locked until a full reload. On the list the Founder first
chooses Refresh **in the conflict panel** to read the affected settings.
Each settings read requires a panel Refresh. Opening the list, refreshing
its rows, returning to the tab or reconnecting never fetches settings,
even after a previous panel read.
The same generation floor, explicit Continue and journal reconciliation
apply. There is no Disable here, and
Coding stays read-only.

First creation (EM ruling, THR-424 round 3, binding): the authoring list route
is Founder-only on the server (a non-founder read is refused 401/403), so a
FRESH successful list read made while the page is mounted is itself the create
grant, including an empty or preset-only org. Item `actions` never grant or
veto create (presets never carry `edit`; Coding's `actions` are `[view, retire]`).
A fresh successful read that lists only a withdrawn preset still grants create
(the list shows its empty state). Cached success from an
earlier page never grants it: the New workflow button and the create routes
wait for this mount's own read to finish through the final page, even
when earlier rows are already usable. Removing a cached row cannot grant
creation. The `/workflows/new` route re-checks the
query state at the moment it would allocate a draft key. A pending or failed
read allocates nothing and hides New. While the read is pending both create
routes show a "Checking whether you can create a workflow…" panel with a way
back to the list; after a failure they show the unavailable panel with Retry. There is no API or permission change and no
list-level grant field in release 1. Admission is separate from ongoing
capability: once the create editor is open, a later failed list refresh only
pauses saving (Save disabled, a banner with Retry); it never unmounts the editor
or drops its local draft. A successful refresh re-enables Save.

The editor has a workflow name, an outline of up to 16 nodes (add, move up and
down, remove) and one node editor. Each node has a name, assignee
responsibilities and up to 7 next paths. A path is an outcome label plus a
destination, which is a node or Complete. A sole path may use Auto. Every node
shows the fixed "Can't proceed" outcome, which holds for the initiating manager.
A path to an earlier node is marked as a return. Client checks follow the
server grammar: reserved names, byte limits, duplicate labels, unreachable
nodes and loops with no path to Complete. Names are stripped exactly as
Python `str.strip()` strips them (JS `trim()` is not used: it also strips U+FEFF,
which the server keeps), then lowercased, without compatibility normalization
(the server uses `str.casefold()`); pairs
only full case folding equates are left to the server's 422. A sole path's
outcome label becomes an editable field once it is invalid (for example the
reserved `BLOCK` left behind by removing the other path), so it can be focused
and corrected. A refused field that no longer exists focuses the error summary.
The list follows `next_after` until null and fails visibly on a repeated cursor. A server 422 `invalid_document` maps
`issues[].pointer` through the submitted snapshot. It lists the issues in an
error summary and focuses the offending field.

Save uses the authoring API through `lib/workflowDrafts.ts` (the Web Locks plus
localStorage journal above). The editor's data access lives in
`src/hooks/workflowAuthoring.ts`.

- One editor per workflow per browser (round 6, rule 6): the editor route for a
  workflow identity, or for a `/workflows/new/:draftKey` draft, takes an
  exclusive Web Lock (`workflow-editor:1:founder:<org>:<identity or draft key>`)
  before it opens the journal draft, and holds it until the editor actually
  unmounts (leaving, navigation, closing the tab); it is released only after
  the editor's queued journal writes finish. An edit route also takes the lock
  of every create draft key aliased to its identity, and reopening a create
  draft whose first save already confirmed also takes its identity's lock. A
  create editor whose first save confirms while it stays mounted keeps only
  its draft lock; an edit route for that identity still needs the aliased draft
  key's lock, so it shows read-only. Either way both names of one journal entry
  are covered. Only a mounted editor keeps a lock: a route that ends in a
  terminal panel instead ("This draft was saved", a missing draft, an open
  error, or a peer-held alias) releases it at once, so another tab can edit
  that workflow. A tab that cannot get a lock shows the saved
  definition read-only (a create draft shows only the panel) with "This
  workflow is open for editing in another tab" and Back to Workflows: no
  take-over and no field, Save, Check save status, Cancel or Discard. To edit
  there, close the other editor and reload. Without Web Locks the editor refuses
  to open with the storage-failure panel (`workflow_storage_unavailable`); it
  never edits unlocked. The journal's alias, revision and settlement checks are
  unchanged (defence in depth).
- Save writes the pending claim before it sends.
- While a save is unresolved, the editor offers only "Check save status". That
  check GETs the original operation and reports only the submitted revision.
- A confirmed earlier save never marks a later draft saved. The editor tracks
  its local edit generation apart from the journal: a later edit whose local
  write failed or has not landed keeps the editor dirty even when the journal
  shows the confirmed revision. The editor stays mounted (it never navigates to
  a possibly superseded edit URL) and shows "Earlier version saved. You still
  have unsaved changes." The saved banner names only confirmed data: a clean
  confirmation reads the receipt's `definition_id` (which names exactly the
  confirmed revision) and takes the name from that detail, never from the
  editor state, so a check names what was sent. The form is
  read-only while that landing read runs (Cancel then goes to the list), and
  the editor still rechecks its edit generation right before navigating.
- Freeze (round 5): while a save, a Check save status, a discard or an exit
  (Cancel, Discard, Leave) is in progress, every form field and outline control
  is disabled (one `fieldset disabled`), Cancel and Save/Check are disabled,
  and in-app navigation attempted meanwhile is held. The `leaving` flag that
  releases both guards is set only immediately before the actual navigation,
  so no edit can begin after an action starts and the editor never navigates
  over one.
- A clean confirmation lands by identity. If a newer version already replaced
  the confirmed one (its `definition_id` reads 404), the editor opens the
  identity's current version only after a fresh, complete list read, with
  "Your save was confirmed. A newer version was saved after it". A missing
  identity or failure on any page, even after a match, returns to the list
  with the saved-but-unlisted message. Once an earlier save confirmed, a save became
  unresolved (its reply may have committed) or a `base_version_stale` refusal
  arrived (another writer advanced the head), the edit URL's definition ID may
  be superseded, and it stays so for the rest of that editor's lifetime,
  whatever happens next (a later check, a refused or not-sent retry): the
  breadcrumb, Cancel, Discard and Leave all go straight to the list (where
  unresolved saves are tagged), with no lookup in between, and a browser
  Back/Forward transition to that definition ID (its detail or edit URL) is
  redirected to the list (after the usual discard/leave confirmation when edits
  would be lost). That check matches the routed org and definition ID the way
  the router does (a trailing slash, letter case of fixed segments or a
  percent-encoded spelling of the same URL is the same original). None reaches a 404 or a superseded version. The confirmed
  identity is tracked the moment a receipt is verified, so this also holds
  while a clean save's landing read is still running. Leaving keeps the
  pending operation and the original CAS base.
- A create draft whose first save confirmed is an alias of its identity.
  Reopening `/workflows/new/:draftKey` follows the alias: later unsaved edits
  (or an unresolved save) reopen in the editor under the identity, keeping its
  CAS base, with the earlier-saved notice. Only a clean identity says "This
  draft was saved". Save, Check save status and Discard always resolve the
  journal's verified alias inside the journal's critical section (as edits
  already did), so a create confirmed earlier (in this editor or before a
  reload) is saved next at its identity and CAS base, with the edits kept.
- Reopening an edit URL whose version a save replaced (for example after a lost
  reply that committed) shows "This version is no longer current" with a path
  back to the list, not a storage error. The list tags each identity whose
  journal entry holds an unresolved save ("Save not confirmed"); its editor
  offers Check save status for the original request. An unresolved FIRST save
  has no known identity, so the list shows it in a separate section linking to
  its original `/workflows/new/:draftKey`; it is never matched to a listed row.
  While any first save is unresolved the journal locks opening other
  identities (`workflow_draft_locked`); that error lists the same unresolved
  drafts as recovery links rather than guessing which identity is the result.
  Its copy says an unresolved save from this browser must be checked first; it
  never claims the save belongs to the workflow being opened (P5b).
- A reply that lands after the editor unmounted (Cancel, navigation) never
  navigates. Leaving with changes opens one discard dialog per blocked
  navigation; a failed discard keeps the editor and shows the error. A discard
  refused as `workflow_draft_stale` (the journal holds a newer revision, so it
  can never match) also offers an explicit "Leave without local edits": only
  that choice leaves, it keeps the journal's newer copy, and the discard
  comparison itself is unchanged. With rule 6 no second editor can make this
  revision stale; the choice remains as a fallback. A confirmed exit keeps its
  destination independently of the router blocker: if another navigation was
  attempted (and held) while the discard ran, the editor still completes the
  confirmed exit. Every confirmation dialog
  returns focus to the control that opened it (captured before the form
  freezes) on Escape or Keep editing.
- Under an unresolved save, leaving (Cancel, breadcrumb, sidebar) never
  discards: the journal keeps the original claim and every stored edit. If an
  edit shown in the editor never reached the journal (its local write failed or
  is still pending), leaving first asks "Leave without your latest changes?";
  only that explicit confirmation leaves, and it still keeps the claim.
- Reloading or closing the tab bypasses the router, so the editor also warns on
  `beforeunload` while an edit is unverified: an action in flight, an
  unresolved save, or an edit the journal has not stored.
- Every in-editor path where the edits shown may not be stored (a failed local
  write, a draft whose journal revision changed, Not saved before sending, a failed
  discard) shows one banner with one message in both languages: the latest
  edits may exist only on this page; keep the editor open and do not reload or
  close it. No in-editor copy advises reopening. (Route-level open errors,
  shown before any editor exists, keep their own copy.) The create-admission
  panels make no outcome claim ("nothing was created"), because
  `/workflows/new/:draftKey` may reopen a draft whose first save committed.
- Original operation: each unresolved attempt is bound, in page memory only, to
  its own original claim: the claim this editor sent, or the journal's pending
  claim it adopted when it opened (for example after a reload). The binding
  belongs to one mounted editor: every fresh open (including reopening the
  same workflow from the list without a reload) adopts the journal's CURRENT
  claim, and never a claim an earlier editor on the page was bound to. A live
  attempt is never rebound, and a detail refetch never reopens the editor. Check save
  status and a storage-event refresh look up and settle only that original
  operation. A different (newer) claim in the journal is never queried, cleared
  or reported as saved; it keeps Save locked and becomes the next bound claim
  once the original is settled. Success is never inferred from a claim's
  absence: a late reply carries a receipt verified against the original claim,
  and a refresh that no longer finds the original pending runs a read-only
  lookup of it. A verified receipt exits Saving or the unresolved state once
  (one settlement per attempt), without resending; a lookup miss keeps the
  lock.
- Unverifiable storage before the claim sends nothing and shows a visible
  error. Only failures proven to happen before the request could leave (the
  editor's own flush checks or the journal refusing the claim) say "nothing was
  sent". A failure after the claim (the request, its reply, or recording the
  receipt) whose journal cannot be read is uncertain: the editor offers Check
  save status, which rereads the original operation once storage works and
  never resends.
- Cancel with changes asks to discard. `WorkflowDrafts.discard(key, revision)`
  follows the alias and refuses while a save is pending. Otherwise it deletes a
  create draft, or drops an identity draft's document under a new revision.
- A lost save whose original operation is never found keeps its lock
  (P3 contract).
- A `base_version_stale` conflict keeps local changes; Discard is the only way
  forward.

### Delete / Remove from organization (THR-424 v4 P5b)

The list row (trash icon named for the workflow) and the detail page (Delete
button before Edit workflow) offer Delete only when the server's `actions`
include `retire` (founder-only on the server; every other reader keeps the
read-only view). Coding reads "Remove from organization" and keeps no Edit;
A withdrawn preset (Draft → Review) is not listed or shown at all. The tab that shows a workflow
read-only because another tab holds its editor lock has no Delete. The client is
the existing `retireAuthorWorkflow` / `getAuthorOperation` in
`lib/api/workflowSequential.ts` (`org-workflow-retire@1`: `operation_key`,
`submitted_revision`, `identity`, `base_version`, `definition_digest`); there is
no API change.

- Opening a new Delete confirmation takes the workflow's exclusive editor lock
  (rule 6, the same `workflow-editor:1:founder:<org>:<identity>` lock and its
  aliased create keys) and holds it until the dialog closes. Check status for a
  bound or displayed claim sends nothing and skips the lock (see below). If another tab of this browser has
  the editor open, the dialog says so and offers no Delete; nothing is sent.
  Without Web Locks nothing is sent and the dialog shows the storage error.
- The confirm dialog names the workflow and says it is removed from this
  organization, new runs can't start, and existing runs keep going with their
  history available (Coding: the shipped preset stays available to other
  organizations). If the journal holds unsaved edits for it, the dialog says they
  will be discarded. Focus starts inside the dialog, Tab and Shift+Tab stay in
  it, and Escape or Cancel returns focus to the opener. If a refresh
  replaced the list row, focus returns to the current Delete control for
  that same definition and action on the originating list.
- Same safety model as Save. `WorkflowDrafts.retire` stores a `retire` claim
  (operation key, CAS base, request digest, definition ID) in the journal
  before the one send. Unverifiable storage, or any pending claim for that
  workflow, sends nothing and shows a visible error. An unresolved first save
  also blocks it, but only for a custom identity with no local draft (it might
  be that first save's result). Both checks run before the confirmation is
  offered, too: the dialog opens only after the first-save veto passes and this
  tab holds the editor lock of every create alias of the workflow. The
  confirmation binds what it covers, the exact local draft revision (or proven
  absence) and the set of locked aliases. The critical section that writes the
  claim revalidates both. If either changed (for example a first save in another
  tab resolved into this workflow and added an alias or a newer draft while the
  dialog was open), nothing is sent (`workflow_retire_changed`, "This workflow
  changed in this browser after you opened Delete"), the lock is released and
  only a fresh Delete confirmation, with its discard warning, can send.
- One retire key per definition. `WorkflowDrafts.retire` is the only place a
  retire operation key is minted (every Delete / Remove confirmation reaches it
  through `retireAuthorWorkflow`). In the same critical section that writes the
  claim, it refuses before any key exists and before any PUT when that workflow
  already has an unresolved Delete claim from any tab (`workflow_retire_pending`)
  or its definition ID is in `confirmedRetirements` (`workflow_retire_confirmed`).
  The dialog then binds the pending original and offers only Check status, or
  lands on the list for a verified one. If the pending claim can't be read back,
  it says "A Delete of this workflow from this browser is already waiting for
  confirmation, so nothing was sent". Opening a confirmation re-reads the journal after the editor-lock
  wait and applies the same rule, so no confirmation is ever offered for a
  definition with a claim or a verified retirement. When the page displays an
  unresolved claim for that workflow, the list trash icon and the detail Delete
  button are check-only like the banner: they bind the displayed claim at click
  time, before any await, and open Check status for it.
- The 32 recent retirement IDs are a redirect shortcut. Before offering a
  new confirmation, while holding the editor locks and outside the journal
  lock, the browser reads the active detail directly from the server. It
  requires the same identity, definition ID, digest and version, with the
  retire action still available. A failed read (including 404) or a mismatch
  creates no key and sends no PUT. Closing the notice refreshes the view.
  An unresolved Coding admission change blocks removal and points to Settings
  → Organization → Workflow setup → Check original operation. An unresolved
  save still points to Workflows.
- Definite retire PUT refusals are 409 `base_version_stale`, `retired`,
  `preset_read_only` or `org_secret_content_refused`, 404 `workflow_not_found`,
  413 `request_too_large`, 422 `invalid_request` and 503 `store_unavailable`
  (the server couldn't check organization secrets before publication).
  Typed native pre-forward refusals also qualify. These include 429
  `too_many_requests`, 503 `busy`, `no_target`, `target_starting`,
  `target_unreachable` or `incompatible`, a not-sent
  target change or a typed remote read-only refusal. A stale target or
  generic error alone proves nothing. Only a matching action, owner, key
  and request digest allow release. After verified journal readback the
  draft stays intact and an open dialog shows the reason. The list and
  detail views in the same tab reread the journal even if the user has
  already left the dialog. A verified refusal in that document also ends
  a Check status binding to that exact request, even after the dialog
  closes. If a later page fails while Delete is still sending, the list
  removes the row and its dialog and offers one Check from the journal.
  Opening Check there or on a row after Retry sends no lookup. If another
  page fails, the open Check survives the loss of its row. A refusal shown
  by the sender or by Check keeps its actions until dismissal, even after
  the journal releases the claim and the row disappears. A late lookup cannot reopen
  the check or turn it into a confirmation. If no other claim blocks the
  workflow, Edit returns without a reload and a fresh Delete action is
  required to open a new confirmation. `base_version_stale` offers
  Back to Workflows. `retired` says the workflow was already removed and
  refreshes the view on close without claiming this request succeeded.
  Closing either that notice or the failed detail check on the list
  cancels any unfinished list read before invalidation. The new chain
  starts at page one. An obsolete continuation cannot restore old
  actions or make New workflow available.
  Any other outcome is uncertain: the dialog offers only Check status, which
  GETs the ORIGINAL operation (the claim this dialog sent, or the journal's
  claim adopted after a reload) and settles only on a receipt verified against
  it (`action: retire`, same key, digest, identity, base, definition). A 404 or
  mismatch keeps the claim; success is never inferred from absence and nothing
  is resent. A page bound to its original claim stays bound even after another
  tab settled it and removed the journal claim: its Delete button and banner
  reopen Check status for that original (never the confirmation, never a second
  PUT or a new key). The unconfirmed banner's Check status (detail page, list
  recovery row, 404 recovery view) is check-only: it binds the claim the page
  displays at click time, before any await, keeps an existing binding, takes no
  editor lock and never mints a key. If another tab then settles or changes the
  journal claim, Check status still reads only that bound original operation.
- The claim also records the workflow's display name and the local draft
  revision the confirmation discards (`discards`, or null: the bound revision,
  not one read at send time). A verified receipt removes the entry and its
  aliases only while the draft is still exactly that revision. The editor refuses
  to open by the identity or by any create alias (`/new/:draftKey`) while the
  claim is unresolved, and journal edits to that entry are refused
  (`workflow_retire_pending`).
- While a claim is unresolved the detail page shows "A request from this
  browser to delete this workflow isn't confirmed" with Check status and no
  Edit, the list tags the row "Delete not confirmed", and the editor refuses to
  open (`workflow_retire_pending`). Save and Setup for that identity are refused
  by the journal like any other pending claim.
- Recovery without a live row: a committed Delete hides the workflow from the
  list and its detail reads 404, so a reload after a lost reply has no row. The
  list then shows "N delete(s) from this browser aren't confirmed" with each
  claim's name and a Check status button, and that definition's detail URL shows
  the name, "This workflow can't be shown…" and the unconfirmed banner instead of
  Not found. Both are driven only by the persisted claim and offer only Check
  status for its original operation; absence is never read as settlement.
- A verified receipt removes the claim. It removes that identity's journal entry
  and aliases only when the entry's draft is the revision the confirmation
  discarded (or there is none); a different revision is kept. It also records the
  definition ID in the journal's `confirmedRetirements` (newest first, at most
  32). This page immediately excludes the confirmed definition from rendered
  rows, cancels outstanding list reads and invalidates the organization's
  authoring queries. A late page can't bring the row back. When Check
  status and the original PUT both verify the same operation, only the
  first receipt restarts the list. During that refresh, including any
  offline wait before the first request, another workflow's
  Delete keeps its pending detail check, confirmation or sending dialog,
  identity and create-alias locks, and any original claim. A failed check
  releases its locks and keeps the notice available for dismissal. Only
  current rows appear. Confirmation is disabled until the same eligible
  target returns. A changed target or lost retire action cannot inherit
  the confirmation. Leaving the view still releases its locks. A duplicate
  receipt leaves the newer dialog and claim alone. The originating list shows
  “Deleted ‘name’ from this organization…” once per operation
  (“Removed …” for Coding), even if a page error already removed the row.
  A late reply after leaving that list neither redirects the user nor shows
  the notice elsewhere. Confirmation from an open detail view still lands
  on the list with the notice. Later visits to its detail or edit
  URL in this page (for example browser Back) land on the list; in a fresh
  document a detail 404 lands on the list only when `confirmedRetirements`
  holds that definition ID. Any other 404 shows the existing "This workflow no
  longer exists" panel.
