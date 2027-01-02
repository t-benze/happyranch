# Threads, routing and naming contracts

## Sub-threads private history (THR-447)

The [private Start writer](../../specs/2026-12-22-subthreads.md#private-start-and-reconciliation)
is only called explicitly on synthetic scratch databases. Verify the key
against the authorized parent before lookup. Require complete membership
timestamps and matching receipt and link neighbors. A passive miss remains uncertain.
For absence and closure without a submission, recheck the opener. Prove
each submitted and stored prefix separately. All decisions still require
the complete bounded parent audit check. Exhaustion withholds the answer
and can prevent settlement indefinitely.
Explicit reconciliation returns an authorized decision
or permanently closes the missing key. No ordinary thread, membership,
invocation, charge or notification is created.

The [private logical writer](../../specs/2026-12-22-subthreads.md#private-logical-turns)
keeps Start immutable. It reserves openings in order, at most two named
follow-ups in total and a separate lead summary. Only committed answers
count. Stop freezes that prefix. Recheck the exact owner and generation,
including on reopen. A pending slot or returned result grants no execution,
cleanup or parent access.

The [private received-final handoff](../../specs/2026-12-22-subthreads.md#received-final-handoff)
binds exact received bytes to the original pending reservation. The owner
checks current authority through release and both checked SQL windows.
The first exchange caller captures its original three pipe streams before
waiting for admission. Only that caller retires them, including on refusal.
The owner retains the exact dormant claim before a possible reservation
write. Only the original successful call can enable its sender at final
validation. A lost return requires fresh sealed inspection. Each SQL window
keeps its original deadline through disposal and validation under exclusion.
A late first window refuses before replay. A late writer with a possible
committed effect retains uncertainty and custody.
The writer assigns the reply ID and stores the received bytes. An
independent retirement of the original operation is required before
succession or outside disposition. A fresh authorized keyed read can
recover the committed answer and lead summary after a lost return.

A private selected read, inspection or exact-version Stop requires an owner
binding to the operation, current store and original assignment before index
access. Recheck before each protected layout and lookup, compare both complete
sealed views and validate through construction and release. Read and Stop
return only the confirmed loaded identity, phase and version. Selected Stop
uses independent live control and the original revocation cell, without the
raw key or exchange state.

Only a [separately bound inspection](../../specs/2026-12-22-subthreads.md#selected-read-and-exact-version-stop)
returns the exact question, ordered roles, ordered committed replies and
their count, with any actual summary or recorded summary failure. It uses
the same Founder scope, no Start key, version or pending owner. Inspection
leaves all custody, pending evidence and durable state unchanged.

Both Stops, logical failure, a supplied result and checked delivery revoke
the exact pending sender under the common gate before a possible write.
The veto covers preparation, each page and fragment, and receipt
consumption. Finish validation before checking queued input and the
original idle, exchange, wall work and monotonic grant ends immediately
before release. Carry those ends through reads, drain and receipt. A
buffered line or a positive write can renew idle only from a sample still
within the previous end. Unknown ownership prevents the write. Only the veto winner
on a never-published claim can release its decision after proven rollback,
clean close and revalidation. The veto remains. Any new decision requires
fresh authority and sealed views. A close failure after reversal is
uncertain even without a callback. Keep outside pending state and inspect
with fresh authorization. A lost response does not authorize a resend.

A damaged link blocks operations that depend on it. An open owner can
still use intact intervals. Orphaned rows prevent a fresh database open
at the shared foreign-key check. Neither refusal settles a pending key.

[The private S1 contract](../../specs/2026-12-22-subthreads.md) covers a
reviewed projection, child input and one private pipe exchange. Opening setup fixes the parent cutoff.
Founder renames preserve the reviewed cutoff when the audit trail connects
the original subject to the current one. A broken trail blocks capture and replay.
Ordinary sends and parent session resume continue unchanged. A verified
conversational reply remains eligible after a self-dispatch on that turn.
Setup and each recheck require a usable consumption timestamp for the
linked reply. Inconsistent evidence blocks the entire private read.
Follow-up targets must differ from the author of the winning nomination.
Neither an invitation nor a page cursor grants parent access. The typed result grants no wake, routing or publication authority.
The [serial Linux control](../../operations/subthread-parent.md) now runs
an invitee opening, a nominated lead reply and a lead summary on separate
supervised pipes between the ordinary declines at #19 and #20. The fixture
passes parsed answers in order and interleaves a later review between turns.
After #20 it checks separate ordinary eviction, missed callback and throttle
schedules, then reconstructs a frozen lead turn under a fresh attempt. Only the parent
uses a thread token and saves its session. No live caller or product exposure.

## Provider changes

An actual model provider change resets all thread pairs for the agent. Record
`thread_session_invalidated` with `model_provider_change` and matched row count
in the reset transaction when there are matches. A combined executor switch uses
`executor_switch` once. Preserve unrelated pairs. In-flight preparations that
have begun selection are fenced at commit, save, clear and eviction, including
A → B → A. Every executor switch, founder model PUT and manager update
excludes new selection and session mutation from its first owned write through
publication and native settlement. This includes unchanged and sparse saves.
A successful unchanged save or proven rollback preserves live selections.
Under the pair guard the runner takes the teams lock and joins one registered
invocation worker. That worker revalidates the live owner and abort control,
checks exclusion and marks selection started under the move gate and DB
lock. It drops both locks for the canonical roster read and checks the owner
again before returning. This keeps provisional bytes out of the launch even
if a later rollback restores the same file and pair. A writer that finishes
before the mark can supply a new selection.
A later incompatible change revokes the mark even after a change back.
Preparation, launch commitment and retry recheck eligibility.

The runner retains the pair guard through the original worker's return,
including repeated cancellation. Each completion worker acquires the DB lock off the
event loop and either returns a transient writer to wait for or performs the
guarded operation under that same lock. The loop waits outside all synchronous
locks and submits a new attempt after wake. A successor writer can win again.
A signalled writer still installed means uncertainty and fences the mutation.

Saving, clearing and eviction require the original live owner, selection,
abort control, invocation and expected session ID **and** watermark. A first
save can start from an empty pair. A nudge clear requires a still-pending
invocation. The authentic eviction observation and conditional stale-ID
clear commit together before fallback admission. Fallback saves compare
against the cleared ID and retained watermark. A reuse audit describes the
completed resume independently of whether its pair update won.

All three settings writers take the async writer gate before the teams lock.
One worker owns native registration, naming refresh, validation, pending
checks and registration, physical changes or compensation, publication and
native exit. It runs each reset and audit transaction from lock acquisition
through commit or rollback without suspending. Only a settled writer can
retire its own event under the DB lock. It marks started owners stale on
committed invalidation and removes its matching entry in that same section.
The loop joins the original call before signalling, even on failure or
repeated cancellation. After the first cancellation, the join shields
against repeated delivery from the enclosing ASGI cancel scope so the
worker can finish. The caller still receives the interruption after the
join. A later writer has a distinct event.

Manager updates and executor switches hold the async writer, teams and DB locks
in that order from before workspace capture through drained reconciliation and
compensation. A concurrent memory POST either precedes capture or writes its
entry and index after compensation. Physical workspace locks stay local to
synchronous work.

When a manager update keeps the executor and provider, the original worker
attempts one separate `agent_managed` audit after successful publication,
certain native exit, matching retirement and deferred error checks. This
includes simple replacements and reconciled saves. Cancellation waits for
the attempt and any rollback before the loop wakes waiters. Audit failure
leaves the published edit in place. Refused, compensated and uncertain
writes never take this success path. Founder and manager selection changes
commit the reset and both applicable audits together.
After the existing access, team, revision and expected-executor checks, an
unresolved selection blocks executor switches, founder model saves and manager
updates, even identical or sparse requests. Check before bootstrap or replacement.
All three writers can lose a lease or journal receipt before observing the fence.
On refused entry, require an idle connection before and after, no namespace
lease, ready authority with no unresolved journal, unchanged definition bytes
and successful restoration of any captured bootstrap changes. This applies
even before canonical entry, including a failure to reread or render the
definition after workspace setup. Leave a newer definition untouched. A writer that
entered the mutation publishes its own journal on exit. If staging fails before
replacement, propagate the refusal through dependency rollback and lease
release. Verify the original bytes, restored profile mirror, idle database and
absent lease. Only the owned fence may remain for publication. Defer the
original error through normal settlement. Equal bytes alone cannot establish
a clean refusal. Release pending only after successful writer settlement.
A failed reset transaction acquisition requires an idle connection before and after
the attempt. After acquisition, a precommit failure requires a confirmed
rollback. The writer restores the definition it still owns and any captured
bootstrap files before publishing the old state and returning the error.
Uncertain ownership, compensation, commit or publication keeps reuse fenced.
Cancellation drains admitted work, including workspace restoration. A committed
change invalidates old owners before cancellation reaches the caller.
See the [finite safety model](../../specs/formal/provider-resume/README.md).

## Private-file message publication (P5-A)

The four JSON compose, compose-as-agent, reply and send bodies accept the closed
`file_commit={version:1,send_id,operation_ids}` opt-in for 1–5 distinct Ready
operation UUIDs. New operations plus existing private/shared references total
at most five. Every operation must have the original actor/proof and exact
thread or compose draft/recipient destination. Multipart and zero-file/legacy-only
writers retain their limits and response shapes while P5-B joins their
reservation, completed file allocation and private/message publication to the
common capacity-fence-first transaction. Existing private references never
reserve again; see the thread-file upload contract for custody/recovery. Large uploads remain off by default.

A send freezes the request and all source descriptors under one fresh secret
snapshot. It scans all selected bytes and authored metadata without writer
custody, then compares shared generation/hash/identity/lifecycle both before
intent publication and immediately before message COMMIT. Private projection,
message refs, bound operations, receipt, invocation settlement and durable
arrival work share one transaction. Only its COMMIT permits normal delivery
observation and upload `after_commit` bookkeeping.

Before admission, durable rows contain only control IDs. Different controls
conflict. The live attempt compares authored input in RAM; different input
conflicts, identical input joins. A confirmed terminal pre-admission failure
replays the original content-free error/status for matching controls regardless
of authored text, including after recovery. It never rescans. After admission,
the persisted canonical digest enforces complete payload equality. Retry after
terminal failure requires a fresh send UUID; committed IDs remain tombstones
while their messages exist. This is EM TASK-20668's clarification of THR-413.

`POST /thread-message-operations/{send_id}/status` takes Control and its matching
`X-HappyRanch-File-Proof` header, returning only version, send_id, state,
thread_id, message_seq and error. States are not_started/checking/committing/
committed/failed/held. Receipt-only access validates the original proof and
participation even after a task ends or invocation is consumed; wrong ownership
returns 404. Status never sends, retries, renews, scans or installs tables.
Startup settles sends before upload recovery and then expiry/usage refresh.
See [the publication seam](thread-file-uploads.md#p5-a-publication-seam).


## Attachment reader floor (THR-413 P1)

Private attachment GET and HEAD share the existing bearer-protected URL
`/api/v1/orgs/{slug}/threads/{thread_id}/attachments/{attachment_id}`. Founder
uses the existing `agent=founder` selection; agents retain their exact pending
reply/bootstrap/task-followup invocation and participation checks. Existing query
proofs still work. New readers may carry unpadded base64url UTF-8 JSON (at most
4,096 decoded bytes) in `X-HappyRanch-File-Proof`: the closed
`{version:1,proof:{kind:"invocation",agent_id,thread_id,invocation_token}}` or
`{version:1,proof:{kind:"founder"}}`. Conflicting query/header actors refuse;
upload task proofs grant no additional fetch authority. Bearer remains required.

Readers open a held no-follow regular single-link descriptor and stream original
bytes in at most 64 KiB blocks, awaiting ASGI backpressure. GET supplies exact
Content-Length, original Content-Type, safe Content-Disposition, strong
`"sha256-<hex>"` ETag, `Accept-Ranges: bytes`, `Cache-Control: private, no-store`
and nosniff. One inclusive `bytes=start-end`, `start-` or `-suffix` range returns
206 with clamped end and exact Content-Range/length. Invalid, multiple, empty,
unsatisfiable, over-256-byte or signed-64-bit-overflow ranges return bodyless
416 with `bytes */size`; suffix zero refuses. A weak/mismatched If-Range ignores
Range and returns bounded-streaming 200. HEAD ignores Range and returns the
no-Range representation headers without a body. No date validator is promised.

Every request checks existing authority and source before headers. Long reads
repeat bearer, invocation/participation and source checks every 2 MiB or five
seconds, whichever comes first; an independent timer also covers stalled sends.
Access/source loss after headers closes the response without appending JSON.
Four preparation/delivery slots are shared daemon-wide, including shared-file
GET. A fifth authorized request gets 429 `attachment_stream_busy`,
`Retry-After: 1`, before opening or buffering another file. Disconnect/revocation
closes its descriptor and releases its slot. There is no producer/body queue;
64 KiB reads plus the supported Uvicorn bounded transport stay within the 8 MiB
application-buffer budget per stream (32 MiB at four). OS socket/page caches and
interpreter overhead are measured separately from application buffers.

Legacy private files are SHA-256 hashed in bounded blocks on their held
descriptor without metadata changes. A process-local 256-entry LRU retains only
logical source, device/inode/size/mtime_ns/ctime_ns and digest. Unchanged seeks
reuse that digest and seek directly. A recorded identity mismatch refuses;
eviction/restart discards that evidence and requires a fresh bounded hash and
metadata-size check. No lasting historical inode/digest guarantee is invented.
Shared GET uses the same response/range primitive while retaining the existing
generation, lifecycle, stored-digest and denial checks; no alternate source or
generation is selected. Its logical cache identity includes the generation, so
a legitimate new generation does not inherit the old source's identity.
Small callers keep the separately frozen 10 MiB
`read_small` (`read` compatibility alias). Guest files have their own frozen
10 MiB constant; 10-file/50 MiB outgoing and 100 MiB incoming limits remain.

This is only a reader floor: uploads/send, all writer caps, remote policy,
capacity and feature enablement are unchanged. Reads do not depend on a large
upload switch or admission availability. See the [approved design](../../specs/2026-12-04-large-thread-attachments.md#streaming-reads-and-every-existing-reader).

## Participant removal

Founder removal from an open thread checks membership under `db_lock`, using
the permanent agent ID stored in `thread_participants.agent_name`. A current
participant can be removed even after its definition or workspace is archived
or missing. Removal keeps the existing reply-delivery discard, pending-invocation
decline, `participant_removed` system message, audit row and thread events.
For nonparticipants, a missing active definition or workspace still returns
404 `unknown_agent`; an otherwise known agent returns 409 `not_participant`.
Route authority and the open-thread requirement are unchanged.

Founder CLI: `happyranch threads remove-participant --org SLUG --thread-id THR-NNN --agent ADDRESS`.
`ADDRESS` accepts an active or terminated agent's permanent ID or current
name and resolves to the permanent ID before posting `{"agent_name": ID}` to
`/api/v1/orgs/SLUG/threads/THR-NNN/remove-participant`, using the same founder
bearer path as `threads invite`. Legacy pending agents are ineligible. An unknown
address exits 1 with the CLI's `unknown_identity` diagnostic before removal;
former names do not forward. Daemon errors also exit nonzero through the existing
CLI error handler; success prints the JSON response. This adds no termination
auto-removal behavior.

## Manual task discussions (THR-441)

A manual discussion belongs to one structural root. Several roots may share a
thread. The insert-only record in `task_thread_links` binds the Founder MESSAGE,
selected task, audience and request receipt. It leaves dispatch and revisit
history alone and grants no membership or execution rights. Existing threads
receive no links during migration.

The [Founder API](../web-and-cli.md#task-discussion-api-thr-441) checks the
whole tree, destination and content before explicit submission. New and existing
destinations use one writer under the teams and DB locks. Only a new thread
receives initial members. The ordinary Founder arrival handles the optional
message, turn and REPLY obligations. The link and audits commit with that
arrival. Thread audits keep the thread ID and `task_discussion_linked` uses
the real root task ID. Queue publication and thread events follow commit.

New cards freeze only selected and root IDs, status and task links, plus
structural delivery metadata. Labels equal IDs. Inline summary and outcome
label are null. No heading, report, note or fallback prose enters the card,
its preview, transcript or prompt. Historical cards keep their frozen fields.
Archive Markdown uses the frozen references for each Founder message ID in
that thread. It never rebuilds a card from current task data.
The runner may compact a card to task references or omit it to fit the budget.

The compatible `question` string may be empty. Whitespace alone gives the
same bodyless Founder MESSAGE. Otherwise the exact authored text supplies
mentions. A card never addresses anyone. Without mentions the usual delivery
to eligible readers applies. The message anchors the receipt in all cases.
The link grants no dispatch, retry, resolution or additional reader rights.

A link requires an open internal thread with no invited, joined or unresolved
guest seat. Ended seats retain their labels. Every chosen agent in a new thread
needs an active definition and workspace. An existing thread needs at least one
such reader. A retained participant with an archived definition, committed
termination cleanup and a later termination audit appears as inactive. Any
other unresolved participant blocks the link. Preview and confirmation bind
these classifications to the digest. Only eligible readers can be mentioned,
receive reply obligations or wake. The link records the full roster and
any inactive IDs in its audience snapshot without changing membership.

Once any link exists, a full-history guest invite returns HTTP 409
`task_thread_history_refused`. Choose **From now**
to start after the current tail. A replacement code keeps the original floor
and is refused with the same code if it would include any linked message or
delayed result. Internal agents may still join or leave and see history under
the usual rules.

The card includes the status and link for a finished root (`inline`). A live root
starts `pending` and can settle once to `posted` or `withheld`. A from-now
invitation or an internal participant addition or removal permanently withholds
pending results in the same transaction (`audience_changed`). Retirement cleanup
also withholds every pending result for a participant's threads and audits each
decision in that transaction, even if other agents remain eligible. Participant
IDs stay in the thread. Already settled links keep their decisions. Manual and
automatic archive withhold pending results (`thread_archived`). Reopening or
restoring membership never resets a decision.

The [delayed result](task-orchestration.md#manual-discussion-resolution-and-delivery-thr-441)
uses a `task_discussion_result` SYSTEM payload with only `root_id` for the task
link and `status` for the outcome. It carries no native `task_id` marker or
summary. It creates no conversational arrival, mention, agent wake, dispatcher
invocation or follow-up token.

A compose declaring a linked source via `forwarded_from_id` returns HTTP 409
`task_thread_forward_refused`, even for an internal destination. This includes
JSON, multipart, shared attachments and file commits. These protections cannot
prevent retyping, copy-paste without source metadata or same-UID filesystem
access. Threads without a manual link keep their usual invite and forward rules.

## Guest seats (THR-362, slice 1)

Founder-approved decisions 1–16 (msg56) add `thread_guests`, installed on fresh
and existing org database opens. No existing table gains a column. Guests are
never `thread_participants`, never agents and never invoked. The per-org
`org_settings.thread_guest_counter` allocates never-reused `G-n` seats;
message/audit speaker identity is `guest:G-n`. The colon lies outside the
agent/name namespace; a guest ID cannot be renamed, mentioned or addressed.
Labels are derived per app/thread, retaining ordinals across ended seats.

Founder-only, master-bearer/human-gated, loopback seat routes create, replace an
unused code and revoke. At most three non-ended seats per open thread; lifetime
choices are 1h/24h(default)/7d. Read scope defaults to 0 (whole history), or the
next sequence at invite time. Only SHA-256 invite digests persist; the 128-bit
base32 `hrinv_` code and section-4.2 prompt return once, with no-store. Replacement
invalidates the previous code and resets its ten-minute deadline. A lapsed invite
ends rather than revives. The five-second thread-breaker tick sweeps lapse/expiry.

Every ending (revoked/expired/invite_lapsed/thread_archived) atomically clears
both hashes and appends exactly one system message and `thread_guest_ended`
audit. Manual and automatic archive share this transaction; resume never revives
a seat. Retained ended seats resolve historical labels in transcripts and CLI
show/forward. GET detail exposes only id/label/app/state/expires_at/last_seen_at/
last_read_seq, plus detail-only `read_from_seq` (0 = whole thread, else first
readable seq) and `listening` (true while the joined seat has an open
`wait_for_messages` call, read from the in-process `app.state.guest_waiters`
set; THR-362 slice 4), alongside the unchanged agent participants. Invite and
new-code responses keep the original projection.

Slice-1 audits `thread_guest_invited`, `thread_guest_code_replaced` and
`thread_guest_ended` use `task_id=<thread ID>`, existing audit-row shape and
transaction ordering; payloads carry guest_id/app_id and the spec's metadata,
never a code, token or full digest. The existing internal arrival function accepts
guest speakers using agent-speaker wakes (mentions, else roster; founder-only
and frozen-exchange exceptions unchanged), with no guest invocation or usage.
The send/reply routes retain their binding/membership gates; no public guest
posting, join, MCP, setup or agent-prompt changes ship in slice 1.

### Guest tools and setup (slices 2–3)

`POST /api/v1/orgs/{slug}/guests/mcp` is plain JSON-RPC POST, no SSE or bearer
admission. It refuses non-loopback peers/Host/wrong daemon port, every Origin,
non-JSON content and HTTP credentials. Join/read/post/wait/upload/fetch are advertised.
EM clarified join as `(thread_id, guest_id, invite_code)`: selection is per seat;
wrong counts lock at five, New code resets, reuse/lapse are audited. Unknown,
wrong-thread or ended seats get the wrong-code plain response, no counter or
audit, with a credential-free daemon warning.

Join returns a one-time `hrguest_` token made from 32 random bytes, SHA-256 only
at rest, with the original fixed invite-time seat deadline. Every later tool
checks end/expiry. Read derives its thread solely from that credential, enforces
read_from_seq, projects labelled data without system payload/invocation data,
uses saved per-seat cursor by default and bounds pages to 50(default)/200 rows
and 256 KiB bodies (explicit truncated flag). Post accepts up to five unique
attachment_ids, each a thread-scoped upload owned by this guest and not yet
attached; the arrival transaction rejects the entire post otherwise. Text stays
bounded to 32 KiB and 30 messages/seat/rolling hour, with agent-only recipients.
Ordinary seq/kind audit gains attachment_count/attachment_names only when nonempty.
It never puts a guest in a wake set or participant/invocation/usage row.
Wait accepts 1..50 seconds only, one call per seat; one-second polling rechecks
end/expiry without holding org readers/DB locks across sleep, and cancellation
releases ownership. Credentials survive daemon/private-state reconstruction.

Full, resumed and delta agent prompts mark guest speakers as external untrusted
input, list active guests separately and ask the founder to nudge for an answer;
the bundled thread skill carries the same rule. Founder local `guests setup
codex_desktop` writes only the org-owned project config and AGENTS rules, no
secret or founder config. Exact prior daemon-owned rules are upgraded; edited
rules still refuse. Join returns daemon-local out_dir/in_dir under the app's
files/G-n/ (0700). Upload takes only a direct regular no-follow out/ file up to
10 MiB, validates its display name, stores uploaded_by=guest:G-n and removes the
source only after metadata commits. A failed commit preserves the source;
post-commit source-removal failure cannot compensate away committed storage.
Per-seat unattached allowance is 10 files/50 MiB. Fetch resolves a
message:<seq>:<ordinal> ref within this thread, at/above read_from_seq, from
someone else's message, then copies into in/ (100 MiB, oldest copies evicted).
Sequence must fit a positive signed 64-bit integer and ordinal must be 0–4;
out-of-range refs return the plain unavailable tool error before SQL binding.
Thread attachments and linked shared-artifact generations retain existing
availability/retention checks; artifact-name fetch and guest Shared Artifacts
publication are forbidden. Read/wait/fetch have no guest audit and stamp read
position/last seen. All file allowances are unmeasured starting values. Ended
seat folders and unattached uploads are cleaned; posted bytes remain. For a file
with its own completed legacy allocation, cleanup journals private-row retirement,
removes and syncs the owned file (or verified surviving parent for absence), then releases its
completed usage exactly once. Failed/ambiguous removal or sync retains counted
custody for the existing ended-seat sweep; repeated cleanup cannot release twice.
Capacity fencing precedes DB locking; syncing stays outside publication. Cleanup
of historical unaccounted rows remains ENOENT-tolerant even after an unrelated
configured upload; a missing inode never authorizes a guessed allocation release.
MCP/setup stay remotely denied. The Web UI is slice 4 (see
[web-and-cli](../web-and-cli.md#thread-guest-web-ui-slice-4)); Claude and
scheduled/remote pickup remain deferred. The founder's first product join/read/post/revoke passed via
SSH tunnel; same-machine desktop file behaviour is still unproven.

> Moved verbatim from the repository-root `AGENTS.md` on 2026-10-30. Sections keep
> their original relative order. Where a later section says it supersedes or
> extends an earlier one, the later section controls; sections marked
> "Historical" are retained evidence, not current instructions.

C1a/C1b private thread-delivery release source (THR317 seq25/34, ROOT12084)
has a dormant service bound to the actual initial app/state/runtime/org-map,
org/DB/path, supervisor/tracker and attachment generation. Only actual successful
ASGI/listener startup admits it; construction/readiness performs no operation or
selection. Native preview/show and the sole `release_exact_thread_delivery`
human transaction have no ACTIVE HTTP/CLI, startup, reaper or automatic caller.
THR-357 adds a separate narrow daemon startup transaction and record family; see
[the lifecycle contract](runtime-lifecycle.md#narrow-previous-boot-thread-release-thr-357-fix-1--1136).
It reuses strict selection and replacement validation, never human authority.
Temporary, dynamic, custom, replaced and missing contexts refuse. Neither
ambient credentials nor caller proof flags enable mutation. Proof-backed release
is unavailable. The approved human risk override requires exact preview, stable
org-wide key, canonical command and explicit confirmation of late producer/session
writes, overlapping work, repeated external effects and missing owner/process/
effect closure. This source supplies no live-use, deployment or restart authority.

Startup and archived-thread resume cutover share a lazy, fully materialized
release view and common lifecycle-family decoding only within one transaction's
mutation-free segment. Unbuilt differs from proven-empty; every write invalidates
both views and selected conclusions. Initialized pairs still pass evidence and
permission checks before the no-op shortcut. Recovery separately reuses common
lifecycle decoding only within ONE public preserve_pair_uncommitted call. Its
segment is lazy: held, denied, no-invocation and all-released exits build none.
Reusable ownership is discarded on every return/exception, before any enclosing
recovery write, including audit-only queued retention. Each next pair or catch-up
call, even for the SAME pair, starts fresh; recovery never shares release views.
Common sibling shape/size/duplicate/org/thread/audit-owner checks remain complete;
selected initial/append/native agent/session histories replay on demand in caller
order. Ordinary absent history remains None, distinct from bounded release
missing/orphan/1024-row refusals. Permissions, live owners, holds, Pause, effects
and raw census stay fresh. Terminal status alone is unsafe: callback consumption
can precede cleanup, and settled=true/quiescent=false or sticky failed_cleanup
retains unknown. Pending preservation still uses the stricter retry/deferral/live-
owner predicate; nonpending history must be producer-settled and known before it
stops preserving. Other readers keep their existing reads. This is full common
decoding with lazy selected replay, not unsettled-only pruning or lifecycle
clearance. Full-family raw/model/grouping retention can increase peak memory:
there is no new total-family/RSS cap, and tracebacks may retain memory after return.
If selected and common sibling evidence are both invalid, full common decoding
may change the internal first cause within the same public refusal category.
Original context and cleanup uncertainty remain; existing settings/rollback
failures can still supersede the top-level error. No arbitrary I/O-fault trace,
runtime work/memory/speed or startup improvement is verified. A legacy
triggering_seq0 write followed by another participant's native_delivery_range
refusal still rolls back the whole cutover, without reusing the prewrite view or
changing resume's prior commit.

The append-only version1 `thread_delivery_release` companion and separate daemon
`thread_delivery_startup_release` companion retain real thread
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

THR-357 automatic records use complete thread-local delivery interpretation;
the human family's org-wide validation and founder override APIs are unchanged.
The no-thread startup preflight validates human records; automatic records are
validated when cutover/recovery visits their thread. Automatic budget exhaustion
returns an explicit unavailable thread with no partial releases and denies its
pairs, retaining raw unknown evidence and queued obligations. It does not escape
into unrelated delivery or prevent startup. The automatic transaction scopes
its automatic inventory to the selected thread, while retaining complete human
validation and the independent closing graph check. Later ordinary history is
never mistaken for evidence absence or silently truncated. See the lifecycle
contract for lock proof, eligibility and restoration-failure rules.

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

**Naming core, API and routing source (THR-293 seq14/22/34, THR-404 seq144–146).** One daemon controls each org.
THR-308 seq426 Decision 4 permits only the cold `identity_names_load` caller to
omit its native reservation and active/settled audit pair when read/compare and
complete admission prove an installed namespace unchanged inside the same
`BEGIN IMMEDIATE` isolation used by reconciliation, including successful COMMIT.
Would-write loads reserve before the original reconciliation; failed, unreadable,
interrupted or uncertain proofs reserve and preserve UNKNOWN history and the
next-boot hold. If proof cleanup leaves the connection in a transaction, the native
writer owner closes it, commits the original active reservation through a short-lived
writer-only connection, and aborts the unpublished load without settlement. The next
boot therefore retains the same active-history hold as a failed reserved refresh.
No-op loads create no writer identity or epoch change. Other
writers, including compatibility and policy-manager selectors, retain their rows.
OrgState admits the existing generic/workflow/canonical source before installing
an org-only, atomic three-table naming extension. Installer-only N-SAC-1 in
`runtime/identities/admission.py` checks selected/actual DB ownership, task/audit
shapes, closed naming interactions and unchanged workflow/Pause/move/naming
validators inside the existing transaction; it builds no whole-release reference.
The original trigger-free audit shape and the complete sealed
[stage variant](runtime-lifecycle.md#ordinary-result-stage-coverage)
are distinct. No other audit trigger qualifies. Global workflow/legacy
reference consumers remain strict and separate. Non-install
refreshes/readers keep their prior behavior. Finite synthetic verification uses
`uv run --frozen python scripts/verify_naming_structural_admission.py --case B-SA-01
--scratch NEW_ABSOLUTE_TASK_TMP_CHILD --evidence NEW_ABSOLUTE_EVIDENCE_CHILD`;
select B-SA-01 through B-SA-08 separately, per the fixture README. No test Python
imports, live DB input, repair, provider or daemon lifespan is supported.
Generic Database and
runtime-audit remain naming-free. Every naming-installed database, including F,
requires a compatible naming reader; explicit F/E/G/H/I workflow migrations preserve
naming rows/revisions and never install absent naming. Flat schema1 still refuses.
Current names, permanent former claims and present IDs share one org-local
namespace. Existing agents can change their name to 1–64 Unicode 15.0 scalars.
Start with a letter or number. The rest can contain letters, numbers, attached
marks, ASCII hyphens, underscores and internal U+0020 spaces. Default-ignorable
characters are excluded. Store exact spelling. Compare the full
NFD(default full case fold(NFD(name))) key, up to 256 scalars and 576 UTF-8 bytes.
Actual ASCII IDs keep precedence. An admitted `_worker` ID can remain an
owner-bound default/address. Founder and initial agent names retain ASCII rules.

The eligible cold installer creates v2 or upgrades exact v1 inside the existing
reserved transaction. All naming rowids, revisions, lifecycle and claims carry
over. A validated v2 no-op reopen leaves reservations and epoch untouched.
Deferred v1 keeps ASCII behavior. Enhanced edits receive
`naming_upgrade_required` until an eligible cold load. Deferred v2 retains
validated reads and resumes rename when ordinary authority permits. An absent
deferred store stays absent. Diagnostic readers validate each exact layout and
marker. Pre-v2 readers refuse v2, including an ASCII-only specimen.

Founder `POST /agents` accepts exactly one of legacy `name` (an explicit ID)
or additive `display_name` (the chosen initial name). `display_name` uses the
existing editable-name rule and must start with a letter so its ID can be
generated: lowercase, hyphens replaced by underscores. Existing claims and all
retained agent IDs, including terminated IDs, are unavailable. ID collisions
try `_2` through `_1000`, truncating the base to keep IDs within 64 characters;
exhaustion refuses with `agent_id_exhausted`. The chosen label and permanent
claim are inserted with the initial owner at revision 1, under the enrollment
writer, without a rename or default-label owner commit. Naming failure compensates
the new agent file and team membership. Later workspace bootstrap failure keeps
both enrolled ID and chosen name, preserving the existing bootstrap contract.
Responses retain `name` as the ID and add `canonical_id` and `addressable_name`.
Label conflicts return `identity_name_unavailable` (409), reserved identity IDs
return `identity_name_reserved` (409), and invalid labels return
`invalid_identity_label` (422). Manager-session `/agents/manage` is unchanged.

The internal rename service uses revision CAS and one atomic existing-shaped
founder audit; pure rename changes no task/session/workspace/permission/authority
binding. Supported lifecycle writers reconcile actual terminal canonical results
under their existing shared coroutine gate. Naming-unavailable blocks new ID
creation/rename, while original same-ID guards and callbacks keep their existing
behavior. Coherent naming never proves bootstrap, workspace rollback or cleanup
success. The bounded API source mounts org-local GET /identities, POST
/identities/resolve and PUT /agents/{agent_id}/addressable-name and
/founder/addressable-name. Strict rename requires only addressable_name and
positive expected_name_revision. Raw body/query task/session/agent/composer/
speaker/thread/invocation identity-key presence refuses before decoding, even
null/partial/malformed. Existing shared bearer cannot prove a human identity;
descriptive founder/name headers confer no authority. Reads preserve canonical
IDs and expose null/unavailable label metadata on naming failure; name revision
and canonical-definition revision are distinct. Resolution is diagnostic, never
authorization or reservation.

Routing source now classifies current names and permanent IDs case-insensitively
to canonical agent IDs using explicit prose @tokens. ASCII quotes remain prose; explicit blockquote lines are literal; email/word interiors, escaped tokens and supported code are literal. Any
recognized former token rejects the entire current
message/recipient input with409 former_name and current_name, before thread-ID
allocation, exchange closure, callback settlement/consumption, message/audit/queue
mutation or application attachment finalization. Composer, speaker, task/session
and invocation fields remain ID-only; labels confer no authority. Current names
of pending/terminated owners do not designate wake targets. Agent unknown/self/nonparticipant-only intentions retain conditional fallback;
Founder unknown/nonparticipant intentions refuse422.
Unavailable naming preserves actual ID behavior; non-ID addresses refuse503
naming_unavailable. No read adapter reconciles or writes names.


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

**Current naming CLI/prompt contract.**
Operator `identities list/resolve/rename` uses existing API and name-revision CAS,
local validation and uncertain-failure readback without retries. Human targets
resolve current names to IDs; founder recipients retain `@founder`. Historical
ID filters and naming-unavailable ID access preserve owner checks. Every CLI
managed associated upload checks former body/recipient tokens first, using
explicit prose tokens (email/code are literal), without rewriting bodies or
claiming reservation/
rollback across HTTP requests. Task/manager/full/resumed/fallback/dream/wake/
schedule prompts receive current self/founder/ID-selected roster labels; metadata
failure renders ID-only context without writes or launch gates. Automation,
callbacks, delegation/chain/fanout/config/roles and provider/task/session IDs stay
ID-bound. The provider-aware UI/types, editors and name/ID pickers are present.
Source-pinned maker receipts record actual scenario5/8/9 E2E and frontend outcomes
in the current spec and maker handoff; independent acceptance remains separate. See the current naming spec and maintained guides for the
combined source contract and remaining behavioral acceptance gates.


Routing's founder_only MESSAGE classification remains ephemeral and separate from
empty agent mentions. THR-339 PR1 additionally persists an observation-only
addresses_founder bit; resolution uses it without changing wake routing. It suppresses broadcast and frozen-cohort fallback for
that message, while full-recipient required watermarks still advance. Mixed
founder/eligible-agent mentions route the agents. Founder stays human inbox only,
never participant/executor. BOOTSTRAP/TASK_FOLLOWUP keep their isolated broadcast.
Already-due stale-exchange catch-up tokens remain returned and enqueued after
commit; they are not attributed to the new founder-only message. Restart reads
existing canonical mentions_json/ranges/tokens/exchange/deferral rows, without
reparsing historical names or discarding pending work. Frozen priority membership
comes from the opening message's persisted mentions; no member/receipt column
or table is added.

Filesystem namespace capture precedes the connection RLock; DB-only snapshot
revalidation precedes the transaction's first effect. Compose/send/reply and the
shared non-HTTP dream compose boundary revalidate actions. Multipart reads finish
before final admission and application allocation/store/write has no intervening
await. Framework-owned request parsing/spooling is not published attachment
storage. The existing one-daemon ordering applies; no nested coroutine gate,
extra namespace lock or filesystem-under-DB lookup is introduced.

THR293seq34/35 requires twelve readable E2E scenarios, not the historical233/297
case matrix. The finite naming selection includes routing bodies for5/6/7/9/12;
original manifests remain historical proposed work. Python units and their collection are
RETIRED under THR-291 seq40, never PASS and never a gate. General broken integration is
SKIPPED THR243seq42. Naming E2E uses a supported disposable GitHub runner or Mac
Linux guest with finite commands/resources and actual cleanup. Source-specific
maker receipts and remaining independent gates are recorded in the current spec
and maker handoff; source publication does not grant feature acceptance. This
combined candidate includes CLI/prompt and provider-aware UI/type source with
English and Chinese editors, labels and pickers. Supported frontend checks run
in the guarded worktree; exact command/runtime/source/exit receipts and remaining
source-pinned E2E/browser/schema receipts and independent gates live in the maker
handoff. Final whole-candidate
independent reviewer APPROVE, focused behavioral QA PASS, applicable checks/hooks,
normal publication and guarded manager merge remain. Source integration and
mock-backed frontend checks do not establish whole-feature acceptance.

See the [current naming contract](../../specs/2026-10-09-identity-names-core.md).

- **GH-688 Phase 1 (thread reply-wake coalescing) is NOT deployed by merge.** Slices A/B (durable `thread_reply_delivery_state` + route/runner/API wiring) and C (web `reply_delivery` pair projection + audit lifecycle + this doc set) are merged code; the runtime only picks them up after a **daemon restart** (the deployment event). The release record/checklist lives at `docs/operations/gh-688-phase1-release-checklist.md` — it defines the deployment epoch, the two-org supersession-rate release gate (measured from the epoch, not merge time), and the post-deploy owner. Do not claim production behavior that only exists in the running daemon.
- **Thread rename/pin (THR-209 Phase 1).** Founder-only rename (`POST /threads/{id}/rename`) and pin/unpin (`POST /threads/{id}/pin`, durable `threads.pinned_at`) are presentation/organization controls. They must NEVER create a thread message/notification, touch participants/unread, or change activity timestamps; identity/URL/routing/lifecycle are immutable. Pins rank above unpinned (Pinned section, immutable numeric thread ID desc — THR-10 above THR-2, never activity/lexicographic) in open-thread views only; archived/closed views have zero pin presentation (one ordinary list, no split, no pin rank; durable pin retained for reopen/restore), and the status-less query + web "all" bucket are ordinary views too (no pin rank, no section); ordinary unpinned order stays unchanged. Audit via `thread_renamed`/`thread_pinned`/`thread_unpinned` rows (existing THR-* scope convention). See `docs/agent-guides/features-and-invariants.md` (Threads) and `docs/specs/2026-08-25-thread-rename-and-pinning-design.md`.
- **Thread list paging (THR-289).** The same GET opts into live keyset pages with `page_size=1..100` (Web uses 50) and an optional scope-bound cursor. Each page returns org-wide Open/Archived/All/dream-origin totals, a sample time and lookahead continuation from one short owned read snapshot. Omitted pagination retains legacy `{threads}` behavior and limits. New pages use deterministic stored timestamp/BINARY-ID ties; All is globally ordered by start time and Open alone ranks pins. Browser refresh stages a replacement prefix to prior depth, commits once, rejects obsolete generations and retains usable rows/counts with updating/stale labels. Literal client search exhausts remaining pages; page failures require explicit Retry. Shared list ownership includes both real and prototype providers. See the current THR-289 annotation in the Threads and Web specs.
- **Thread routing is UNCONDITIONAL (founder ruling TASK-6027).** Mention routing and the strict mention-led exchange are default and permanent — there is NO switch, route, CLI verb, UI control, or config key for either (all three were removed: the shipped per-thread `mention_routing_enabled`, the proposed per-thread `reply_exchange_enabled`, and the proposed org key `org_settings.threads.reply_exchange_enabled`). Mention routing (THR-198 Phase 2, merged Slice B): the `thread_messages.mentions_json TEXT` signal is derived server-side from `body_markdown` at write time (never client-declared) and the pure resolver `runtime/infrastructure/thread_mentions.py` routes every conversational REPLY wake at write time: one/more valid current-participant mentions → exactly that stable deduplicated set (speaker excluded); zero valid mentions (none, invalid/nonparticipant-only, self-only) → full broadcast minus speaker. The shipped `threads.mention_routing_enabled INTEGER NOT NULL DEFAULT 1` column is now an INERT legacy compatibility field: it must NEVER be read to alter behavior, written through a product surface, or exposed on the wire (persisted true/false values cannot disable routing after upgrade). Routing is write-time frozen (roster changes do not retroactively re-route minted wakes); TASK_FOLLOWUP/BOOTSTRAP are isolated and never mention-routed; GH-688 per-pair coalescing/claim/settlement/follow-on/rollback semantics are preserved. **Strict mention-led exchange (TASK-5966, founder-ratified THR-198 seq 194/195/196; design `output/TASK-5954/strict-hold-exchange-design.md`; `EXCHANGE_GRACE = 5 min`, absolute fail-open `4 h`):** additive exchange-epoch tables `thread_reply_exchange` (open/released/suppressed; partial-unique at-most-one-open-per-thread index; close_reason ∈ quiescence/max_priority_wait/founder_aborted/thread_archived/participant_removed/corrupt) + `thread_exchange_deferrals` (frozen D(E)) open on a founder-authored mention with P≠∅ and D≠∅. Inside an exchange the frozen cohort P(E) is the only wake set for no-mention messages (mention-pierces wake the mentioned agent without joining the cohort); deferred pairs get obligation-only `required_through_seq` raises (U0 — every conversational message raises `required` for EVERY recipient, separated from wake-mint eligibility) with no token and no wake audit. Closure = quiescence (no live cohort wake covering the exchange) + 5-minute grace, or the 4-hour reaper (fail-open), or suppression on abort/archive/removal/corruption — releasing every pair with unacknowledged content via exactly ONE slot-checked range-covering catch-up wake (`acknowledged+1..required`, contiguous, no fabricated acks). A pair whose live slot GENUINELY covers the released range (running `running_through >= required`, or any queued wake — its coverage is fixed at claim and `required` is monotonic) is coalesced (never a second token); a released deferral whose live slot does NOT cover it (a pre-arrival claim with immutable `running_through < required`) is durably marked `catchup_pending` and receives exactly ONE post-slot catch-up when the blocking wake reaches a TERMINAL outcome — failed/timeout settlement, or a recoverable restart terminalization — surviving daemon restart, never stranded (TASK-6057). Fail-closed recovery classifications (both-slots corruption, non-recoverable/invalid/malformed running or queued ownership) REVOKE the pending marker atomically in the same transaction and never mint a catch-up from state recovery declared untrustworthy (TASK-6065); the retained unacknowledged range is then served by the next conversational arrival (Phase-1 fail-open). Tightened D1: a wake claimed before a message never covers it (immutable claimed range + durable `started_at`/`enqueued_at` persisted in the settled audit payload `covered_from_seq/covered_through_seq/claimed_at/minted_at/exchange_held`). TASK_FOLLOWUP/BOOTSTRAP stay isolated (documented pierce source inside an exchange); daemon_restart is an interruption, never terminal, while a recovery replacement covering the exchange is queued/running (startup reconcile step 6e); corruption sweeps fail closed (suppress + diagnostic, never blind release). **Rollback is code-version rollback / operational containment only** — there is no user switch (TASK-6027): reverting the code stops new exchanges; an open epoch from a reverted deploy is closed by the normal quiescence/4h-fail-open bounds (never left stranded — the reaper, startup reconcile, and write seams evaluate closure idempotently). F1 measurement boundary `RATIFIED_EPOCH_F1` (Phase-2 epoch/window untouched; no historical backfill; any-burst deferral and the substantive-peer-engagement doctrine amendment remain separately gated — not implemented). Slice D's read-only release-measurement harness (`runtime/infrastructure/thread_release_measurement.py`, doc `docs/operations/gh-688-phase1-release-checklist.md` §8) reproduces the ratified Phase-2 acceptance metrics (mentioned-message saving 293/499→~24/204, founder coverage 698/0-loss, org-wide decline report-only) over the epoch `2026-08-26T14:25:23Z` with interim labeling until the one-month window completes. **Observation remains explicitly pending — do not claim analytics validation or a production result.** Do not revive the dead `thread_messages.addressed_to_json` (its separate cleanup plan is intact).
- **Prompt transport + thread provider-session lifecycle (THR-200).** The invocation prompt is delivered on **stdin** for claude (2.1.241), pi (0.84.2), codex, and opencode (1.18.25, TASK-6080 audit — pinned-version canaries: exact Unicode/newline semantics, `>=512 KiB` UTF-8 payloads); **Thread provider-session resume** is an optimization (never a correctness dependency; SQLite transcript canonical) for the executors whose contract is PROVEN against the installed CLI (TASK-5977, THR-200 seq 31): claude `--resume <id>`, codex `codex exec resume <thread_id> --json -` (same workspace-write sandbox + localhost network posture carried as `-c` config overrides since the resume subcommand has no `--sandbox` flag), pi `-p --mode json --session <id>` (fail-if-missing — never `--session-id`, which silently creates a fresh session), opencode 2.0.12 `run -s <id> --standalone --format json` (stdin prompt; workspace cwd and `PWD` set together; SAME project directory required — an opencode session is bound to its project dir; the thread workspace is stable per agent, and org relocation / workspace-path changes must invalidate stored opencode ids). All four re-emit the SAME stable id after non-interactive continuation and read the prompt via stdin (opencode large-prompt stdin verified live on 1.18.25: 606,099 bytes through a pipe; 2.0.12 stdin/tool-env/semantic-resume evidence: TASK-19821). Registered custom-adapter profiles stay fresh-session — their resume contract is not part of the standard envelope (custom-CLI decision matrix, TASK-6080). Provider-declared session eviction transactionally combines the eviction audit and the durable `agent_session_id = NULL` invalidation BEFORE the full-prompt fallback; a failed fallback leaves the id NULL and the delivery watermark unadvanced. Eviction is classified ONLY from each provider's exact rc=1 stderr signature ANCHORED to the regex-escaped attempted session id (claude `No conversation found with session ID: <attempted-id>`; codex `Error: thread/resume: thread/resume failed: no rollout found for thread id <attempted-id> (code -32600)` — the observed complete line including the CLI envelope; pi `No session found matching '<attempted-id>'` — each verified 2026-08-28 to echo the attempted id verbatim, matched as the COMPLETE observed stderr line with only horizontal whitespace permitted) — or, for opencode 1.18.25 (TASK-6080 audit), rc=1 + EMPTY stdout + one complete LF/CRLF-delimited physical stderr line exactly `Error: Session not found` after ANSI-SGR stripping (the attempted id is NOT echoed; unrelated physical lines may coexist, but same-line prefix/suffix and cross-line assembly never match) — for opencode 2.0.12 the additional exact lookup signature is rc=1 + empty stderr + a sole JSON stdout error envelope with empty sessionID, integer timestamp and exactly `error: {type: "unknown", message: "Session not found"}`; never from generic legacy substrings, cross-provider text, unrecognized stdout text, wrong rc, wrong/missing id, prefix/suffix near-matches, a marker embedded in auth/quota/transport output, or ambiguous output, and never with more than one fresh retry. Archive, successful executor switch, and agent termination clear resume state (id NULL, watermark 0); each boundary is a database-owned transaction (reset + `thread_session_invalidated` audit atomic; termination reset+audit inside the terminate-cleanup transaction; archive wraps the status flip + resets + audit), a failed switch is rolled back so no new executor is installed, and a failed archive leaves the thread OPEN with every session row unmodified; participant removal deletes the row and its session state together (no redundant clear). The proven contracts do NOT require executor/model/config fingerprint invalidation, so no fingerprint column is added (EXCEPTION: an opencode session is bound to its project directory — resume is safe only for the identical workspace path, so org relocation / workspace-path changes must invalidate stored opencode thread session ids). The GH-688 claim gate stays strict (`<` resumes, `=`/`>` run the full prompt — no required sequence is ever omitted), and a resumed delta is authorized ONLY when the ENTIRE required post-watermark range is proven present and contiguous at the production seam (uncapped canonical load + independent authoritative max-seq query + sequence-completeness proof; truncated loads, internal holes, and claim ends beyond the transcript fail closed to the genuinely complete canonical full prompt), and a stored provider id whose durable delivery watermark is null/zero/negative (<= 0) is NEVER eligible for resume — it must make a fresh invocation with the complete canonical transcript; the equality state self-heals after one successfully settled full-prompt turn (no watermark-comparison change). TASK execution NEVER resumes provider sessions. THR-187/195 = evicted-id wedges; THR-198 = healthy-session equality wedge that needs only transport. See `docs/agent-guides/agent-executors-and-permissions.md`, `docs/agent-guides/orchestrator-contracts.md`, and `docs/agent-guides/features-and-invariants.md` (Thread Agent-Session Resume).

- **THR-352 thread-turn actions (extends THR-225):** a pending REPLY,
  BOOTSTRAP or TASK_FOLLOWUP may dispatch N distinct self-targeted tasks.
  TASK_FOLLOWUP replacements remain manager-only and same-team, with terminal
  event/source agreement, causal lineage and original dispatch provenance checks.
  All replacements for one causal root must belong to the SAME follow-up token;
  other follow-up tokens and replacement descendants remain fenced. There is no
  replacement count cap or rate limit. Each task atomically receives its own
  `thread_invocation_dispatches` binding, task_dispatched SYSTEM message and
  thread_dispatch audit. `dispatched_task_id` retains only the FIRST task for
  legacy readers; upgrades idempotently backfill old bindings.
  Same token + SHA-256 of canonical (stripped brief, effective team, effective
  self target, resolves-or-empty, purpose) replays the original dispatch with
  `replayed: true` and no duplicate task, message, audit or supersession.
  A pending successor is republished only if absent from the task queue, so a
  post-commit enqueue failure is recoverable. Identical requests in one turn
  are one dispatch. `resolves` eligibility (including delegated children) is
  re-read inside the same writer transaction as successor creation,
  predecessor/family supersession and dispatch binding. Managers may resolve N
  in-lineage escalations in all three purposes;
  same-token/task replay uses the persisted escalation_resolved invocation ID.
  Resolution commits successor, predecessor/family supersession and that audit
  atomically. A thread-linked successor also receives a thread-scoped
  `thread_dispatch` audit (`task_id` is the thread ID; payload fields are
  `task_id`, `dispatcher`, `target_agent`, `team`, `superseded_task_id`). Its
  dispatcher is the resolving invocation's agent, or the agent actor; Founder
  break-glass inherits the predecessor's dispatcher using the ancestor-root /
  revisit-origin lookup. If unresolved, no row is written; `founder` is never a
  dispatcher. Replay writes no duplicate. This row supplies future escalation
  and terminal followup provenance without an invocation dispatch binding or
  `task_dispatched` message. Existing roots without a row stay unresolved; no
  supersession fallback, backfill, migration or startup posting scan is added.
  Parent wakes and thread followups run after commit even when
  successor enqueue fails. Replay recovers the predecessor and closed family
  from committed supersession audits and repeats their publication. Production
  parent wakes and thread-token publication deduplicate queued work; superseded
  root followups reuse one atomic message, invocation and audit set, including
  after a followup write failure. Replay of a saved followup requires an open
  thread and current dispatcher membership. A consumed followup is never reminted.
  Dispatch and resolution leave the invocation pending; terminal reply/decline
  alone consumes it and settles conversational delivery. Follow-up dispatch
  still forbids `resolves`. Self-only authority, team, participant, manager,
  lineage, open-thread, origin-unheld and supersedable-predecessor gates apply.

**Missing callback session handling (#395).** A successful subprocess saves
its provider session and advances `last_resumed_seq` only after a genuine
reply/decline callback. A pending rc=0 first pass leaves both unchanged. The
single corrective nudge rebuilds full canonical context with no resume id and
uses the existing prompt bound below, including its suffix. A second clean
exit without a callback (`no_callback_after_reprompt`, including nudge phase
reentry) clears the stored id via the existing owner/abort-guarded session
writer and preserves the prior watermark. Breaker counting and delivery
settlement stay unchanged. `prompt_too_large` retains the prior session and
watermark; it never adds a provider failure or another automatic attempt.
Provider-declared eviction still uses the transactional initial-phase seam
above; no callback failure is reclassified as a provider eviction signature.

**Thread prompt bound (#832 slice 1).** Every fresh/delta, eviction fallback,
nudge and phase-reentry build preflights the complete prompt (including skills,
policy, guardrail, delivery and corrective notes, plus the executor-added
session-lifetime preamble) before executor/supervisor
launch. `THREAD_PROMPT_MAX_BYTES` is a fixed 512 KiB UTF-8 limit, matching the
documented stdin canary floor rather than promising a provider context limit.
Sizing reserves the UTF-8 length of the actual shared executor preamble for
both acceptance and optional-history candidates.
Discussion cards use spare bytes after rendering whole messages. The runner
can compact them to task references or omit them before dropping history.
Under-bound prompts remain unchanged. Only older optional history before the
claimed range can be omitted, retaining whole messages most-recent-first with
an explicit omission marker. All messages from the claimed start onward remain;
bootstrap/task-followup use the triggering sequence as the mandatory start.
An oversized mandatory context fails `prompt_too_large` before that phase's
Popen, with its distinct reason in the existing failure audit, no session save,
no delivery/resume-watermark advance and no provider-breaker count. A preceding
real eviction still invalidates its stale session. This adds no automatic retry
loop: normal failed settlement retains the obligation for a future arrival;
the existing one-shot owed exchange catch-up is preserved. Canonical loading
and delta-completeness proof remain uncapped; full-context builds mentioned
above are subject to this presentation bound. On-demand history is a later slice.

**Thread reply provider breaker (THR-200 PR B).** One durable continuity per `(thread, agent, executor/model/policy)` opens after exactly three consecutive structured final provider-execution failures. Threshold 3 and cooldown 900 seconds are fixed policy constants, not environment/config settings, so restart cannot fork continuity or bypass an OPEN episode. Only a process proven launched and ending as provider nonzero, provider timeout, or post-launch contract failure qualifies; pre-launch/admission/host refusal (including `prompt_too_large`), interruption/cancellation, canonical transcript gap fallback, exact eviction itself, successful eviction fallback, and a successful no-callback nudge do not. A launched-provider failed eviction fallback counts exactly once. OPEN retains/coalesces the delivery range and launches nothing. After exactly 900 seconds the daemon scheduler atomically mints one HALF_OPEN probe. Each tick republishes a committed pending probe only for a current participant on an open thread with pair release permission. The process queue deduplicates queued and in-flight delivery. Worker success acknowledges that ownership, while a pre-claim exception or cancellation releases it for a later tick; the durable claim CAS preserves exactly-once provider launch. A recovered ownerless gap with no episode follows the same cooldown-probe path, never ordinary CLOSED admission. Held deferrals in an OPEN exchange remain held and excluded even when the breaker is otherwise recoverable. Probe success settles and closes; probe failure rearms 900 seconds. Episode/receipt/audit writes are idempotent and redacted; stale callbacks cannot close newer continuity. No API/OpenAPI/web projection or manual action is added by PR B.

## Explicit resolution and automatic archive (THR-339)

The opener or its current executable team manager can resolve a task-composed
thread in a substantive send from an active task session, or in its terminal
reply/decline callback on another agent's answer. The existing callback bodies
accept optional strict `resolution: {"next_owner": null | "agent_id"}`. Invocation
resolution requires a pending REPLY or TASK_FOLLOWUP, participation, open task
composition (no founder/dream composition), and opener/current executable manager
authority; a human head grants nothing. DB-owned guards recheck the actual
triggering MESSAGE: neither self nor founder, and no newer MESSAGE. BOOTSTRAP
refuses400 `resolution_wrong_invocation_purpose`; a non-answer turn refuses409
`resolution_not_answer_turn`; a newer MESSAGE refuses409 `resolution_stale`.
Refusals consume nothing and append nothing. Founder holds (including the
resolving reply's own address) or founder next_owner refuse409
`founder_decision_pending`; unknown next_owner refuses422 `unknown_next_owner`.

A resolving reply requires nonempty text (422 `resolution_body_required`),
appends the decision, sets resolved_seq to its new seq, and settles the caller's
invocation in one transaction with `thread_resolved`. It mints no new REPLY or
catch-up tokens and preserves existing obligations. A resolving decline requires
a nonempty reason (422 `resolution_reason_required`), appends no message and
sets resolved_seq to the invocation's actual triggering_seq atomically with
decline settlement/audit. Invocation resolution leaves resolved_from_task_id
NULL; list/detail JSON and web types accept it, and archive admission depends
on resolved_seq rather than task-session provenance. The audit retains existing
send keys and adds via (send/reply/decline), triggering_seq (NULL for send),
invocation_id for callbacks, and reason for decline only, with task_id=thread_id
and agent=resolver. Later MESSAGE and founder resume still clear resolution.

Automatic archive
requires open + explicitly resolved + task-composed (neither founder-created nor
dream-composed), no pending invocation of any purpose, no live reply-delivery
range/slot or held deferral on an open exchange, and no unanswered founder
address. The archive transaction rechecks the shared owner relation and PR1's
founder-hold predicate; settled rows and historical mentions already answered by
the founder do not block. Later MESSAGE rows clear resolution.

Post-commit checks follow resolving sends/replies/declines, invocation terminals, composing-task
terminals (including subtasks), startup recovery and final exchange-hold release.
Task termination only triggers cleanup: unresolved requests stay open with their
composer visible. Silence, plain decline and elapsed time never resolve. Text-only
promises are untracked in v1; leave resolution unset while work remains.
Automatic `thread_archived` uses `agent='orchestrator'`, `task_id=<thread_id>` and
`{turns_used, trigger, resolved_by, resolved_seq}`, with an orchestrator system
message and the existing transcript/SSE. Founder manual archive retains the
exact founder actor and `{turns_used}` payload. Founder-created/dream-composed
threads stay manual; the founder can inspect and resume any archived thread,
which clears resolution. No route, schema or lifecycle value is added in PR2.
See the dated `2026-11-11-thread-invocation-resolution.md` design addendum.

### Pending invocation replay after archive (#2210)

The startup and periodic runnable census, committed probe lease replay and
saved supersession followup replay check thread status and participant ID
under the DB lock. Each skips a missing or non-open thread or absent participant
for this pass only. A job already selected can still reach reserve after
archive and be refused. Queue release leaves the receipt for a fresh census.
Resume permits reconsideration of surviving eligible work on the next tick.
Existing archive discard, restart recovery, move, release, lifecycle and final
claim checks still apply. No discarded reply or consumed receipt is recreated.

## Functional naming UI and API contract

The existing org surface has an independent human-founder name editor. Active
agent detail and terminated identity surfaces expose agent
name editors, keeping immutable ID and definition settings separate. Existing
agent editors use the Unicode grammar above and preserve the exact spelling.
The Founder editor uses 1–64 ASCII characters, starting with a letter or digit
and continuing with letters, digits, underscores or hyphens. PUT sends only `addressable_name` and positive
`expected_name_revision`. A stale conflict performs authoritative GET, retains
the draft and requires explicit resubmission. An ambiguous response reads back
and reports the observed name/revision or uncertainty, with no blind retry or
claim that failed transport rolled back a commit. Absent/unavailable metadata
cannot rename. A displayed human label provides no authentication proof.

Compose and follow-up support explicit prose `@[Current Name]`
on the compatible naming receiver. To can contain A and B while the body
mentions only `@[健康 顾问]`. When that name belongs to eligible A, the message
preserves the exact body, stores A's permanent ID, and selects A for the new
wake. Existing conversational obligations still apply. The picker searches
eligible agents by ID and current name, and inserts the exact current spelling
while keeping the text after the caret.

For `@wellness Consultant`, `@wellness -Consultant` and `@wellness _Consultant`,
a longer current or former claim or unavailable claim evidence refuses the send.
Proved absence preserves short-token routing.
Use `@[wellness] Consultant` or `@wellness, please reply` to address the short ID
deliberately. Malformed or ineligible bracket intent refuses the whole send.
Code, quote lines and escaped mentions remain literal.

Legacy file submissions with active bracket intent, invalid enhanced syntax
or a possible longer name require compatible preflight. The daemon refuses
them before new file preparation or publication. The invocation reply CLI
also refuses fresh `--attach` input in these cases before Begin, legacy upload
or shared put. Prior Ready custody and historical interpretation remain intact.
For follow-ups, the complete open thread roster must still match. Check live
eligibility for selected agents without requiring an unaddressed retired
participant to have an active workspace. New To targets still require eligibility.

No-draft GET `/naming-delivery/v1/identities` returns the inventory, receiver
generation and its supported operations with `Cache-Control: no-store`.
Clients require positive support for the intended writer and its associated
steps before sending authored fields or bytes. Generation-addressed aliases
compare the original attachment before parsing. Existing bearer, task owner,
active session, recovery and participant checks still apply. Task-bound compose
uses the local-only `threads/compose-as-agent` alias and carries its ordered
raw To and exact body into the native task writer. Browser compose does not
accept task credentials.

A new text thread submitted with a comparison keeps the original deadline.
The transaction checks it before writing and again before commit. Taking the
comparison spends it even on rollback.

Compatible multipart, private uploads, Ready sends and shared-reference
delivery carry a short-lived comparison returned by preflight. The receiver
checks the original claim evidence, including absence, current eligibility
and exact destination through admission and publication. Ready and shared
upload receipts identify custody. Only an attributable original-owner terminal
send receipt settles a lost Ready-send acknowledgment. A refusal or uncertain
acknowledgment retains the draft and earlier custody. The client does not
replay the message or reroute it to another generation.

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
The compatible preflight refuses recognized former body or recipient names
before associated attachment preparation. Body intentions follow the THR310 caller policy below,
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

Naming namespace capture includes active and legacy pending agent managers and
workers; legacy pending identities remain non-executable. Mainline typed human
Founder managers have no agent definition and are
excluded from that agent set; Founder remains the separate human naming owner.
The combined I/roster/naming behavior remains unverified; see the current naming spec.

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
Picker insertion replaces the prefix through the caret and consumes a closing
bracket only when it immediately follows a bracketed prefix. Keep all other
suffix text, spaces and focus.
Thread-body rendering styles only proven exact raw intervals, noninteractively;
ambiguous transformations stay plain, code/Mermaid stay undecorated, task/KB defaults
and historical delivery stay unchanged. No render-time naming or recipient inference.
Shared data is protocol/thread-mention-corpus.json (51 lexical +13 write-path rows).
Public-unexposed mentions_json, authentic debt/outage and genuine task/dream/callback
proof require actual evidence and cannot be inferred from static/mock checks.

## Sequential Start@1 terminal followup (R1a)

An ordinary manager task may have thread-originated ancestry while retaining
its genuine task/SID/result authority. A direct thread invocation cannot start
a run. Start@1 still has one run, fixed assignments and old source-terminal
return semantics; R1a is no chain replacement or R3–R7 implementation.

The sequential return/restart owner now reuses the ordinary terminal facade and
SYSTEM writer. Root/revisit-root sources use their original thread; a non-root
source wakes its parent only, and a parked source has no tail. Under the DB lock,
a bounded marker read keys suppression by actual terminal source ID/status.
Duplicate/concurrent returns never append another marker, extend the cap or mint
again. Existing composed-thread archive admission still evaluates terminal
sources even with a marker. Restart before a marker attempts the tail; after a
marker it preserves partial cap/mint/queue effects without redelivery. Unreadable
or over-budget evidence refuses another tail. This is not an exactly-once
eventual delivery claim. See the [R1a contract](reusable-workflows.md#r1a-thread-originated-ordinary-sources-and-terminal-return).

## Queued reply reachability (#2210)

A queued REPLY covers the range through the latest required sequence at
claim. Coalescing extends that range without minting or posting a token.
Startup unions pair recovery with the runnable receipt census. On an attached
org with ready secrets, the breaker scheduler also runs this census before
probe processing. A clean settled deferral with known retry state can thus
reach a worker even when recovery preserved the pair because of a sibling.
See [shutdown proof](runtime-lifecycle.md#queued-thread-drain-1944-slice-4).

`put_once` retains one notification across queueing and consumption.
An unsettled Founder-abort predecessor can refuse deferred reservation.
The worker releases the notification and a later tick can republish the
same certified successor after quiescence without a new message.
A scoped hold may keep that worker waiting in the host FIFO. Clearing it
wakes admission without granting a claim. If the notification was released,
a later successful scan can post it again. A stale range must defer at final
validation. Only the queued-to-running transaction claims the range. This
requires continued scans, readable evidence, stable eligibility and capacity.
TASK_FOLLOWUP and BOOTSTRAP keep separate receipts without reply slots.

## Thread spawn failure before launch (THR-407 seq88)

A consumed failed spawn with only `launch_uncertain` can retire its unbound
host record after exact inactive owner and lifecycle checks, three consecutive
fresh absence checks at least one second apart in this boot, and durable
`thread_spawn_failure_quiescent` readback. Only the final host attempt must
be unlaunched. After a clean 429 the retry must return, and all earlier
attempts must have settled quiescently. Prior owners also require proven
daemon exclusion and the pre-admission audit cutoff. This rule cannot settle
a Founder-abort veto.

## Automatic exact-unit recovery after Founder abort

The daemon automatically retries an INCOMPLETE teardown with zero survivors.
Fresh exact-unit/cgroup terminal-empty or positive-absence proof and the original
callable/finalizer, dispatch and preparation closure are required. Genuine
survivors, unreadable/replacement state and unproved legacy ownership keep the
daemon-wide block. A prior-daemon lock alone never supplies native proof.

`thread_original_producer_closed` binds the exact final lifecycle row and original
worker/effect/attempt/record inventory. One append-only
`thread_abort_predecessor_quiescent` companion per uncertain settled attempt then
settles the aborted-predecessor veto at that exact row. Lifecycle-v1/settled bytes,
sticky failures, tokens/ranges/retry budgets and delivery permission remain intact.
After durable readback, exact control/record retirement and scoped cause re-probe,
the existing 5s publisher can republish the successor without user action or a
restart. Later lifecycle rows invalidate prior clearance. Manual Founder
attestation keeps its already-quiescent fallback predicate. See the
[host recovery protocol](../../specs/2026-08-24-host-resource-concurrency.md) for bounds and crash semantics.
