# Task orchestration contracts

Start@2 B2+B3 uses genuine atomic first/later completion admission, original source
settlement, initiator-owned hold recovery and source-never-auto-completes semantics;
[the current contract](reusable-workflows.md#r2-unit-b-start2-admission-and-continuation) owns details.
Discovery/composition remain read-only; no UI or thread/wake/dream authority is added.

THR-336 cleanup B detaches old document execution services from OrgState and
native task paths. Unknown or retired ownership still refuses callback, launch,
recovery and ordinary cancellation; it never grants ordinary task authority.
Human-team failed-recovery and delegated-reviewer lookups now obtain the same
org through the existing sequential dispatcher. Ordinary chains/fanout, Pause
journals and conservative native cleanup observations retain their contracts.

## S5 version boundary

S5 provides an internal plural Start@2 writer with a stable version3
`seq_source_wait_set` mark and normalized per-run source/result/start-key
memberships. One positive original source settlement releases all of its admitted
runs. Admission preserves valid ordinary chain/fanout bytes and earlier run
memberships while retaining native claim/current-authority checks and refusing
malformed/conflicting dependency metadata. Settlement authenticates members first;
a later SID with no admitted batch does nothing, even after ordinary completion.
Positive release of an actual batch still requires its current active source.
Generic return closes only its carrier and writes a durable addressed inbox
wake, keeping source/parent/siblings alive. Delivery is not ack: only the actual
SID's stored page can be consumed with its genuine INTEGER result's decision
receipt, atomically with recorded effects. Receipt replay never re-applies effects.
An empty snapshot is write-once by S6a's single admission call site; later reads
never select late arrivals. No run IDs are stuffed into task note/chain/fanout/job
fields. S6a continuation/terminal guards and S6b cancellation are separate owners;
no public @2 decision mount is added. Historical @1 behavior below is unchanged.

> Moved verbatim from the repository-root `AGENTS.md` on 2026-10-30. Sections keep
> their original relative order. Where a later section says it supersedes or
> extends an earlier one, the later section controls; sections marked
> "Historical" are retained evidence, not current instructions.

## Task memory digest (THR-366 change set A)

Per-task memory uses the brief with memory search's shared tokenizer and term
weights, minus the digest-only `_DIGEST_STOP_WORDS` English function words.
Within the existing directive/full-body and pointer groups, term score wins,
then newest `updated_at`, then title/ID; zero-match entries fill by recency.
Salience and lineage boosts no longer rank candidates. Directive-first rendering
and pointer fallback remain; lines keep provenance without a salience label.
The character budget stays 1,500 by default and configured 0 disables injection.
Stored salience and `_index.md` rendering do not change. The impression payload
keys/types remain identical, and `digest_ids` remains actual full-body IDs then
pointer IDs in render order, with unique/disjoint exposure lists. See the
[orchestrator contract](../orchestrator-contracts.md) for session binding and
single-pass render accounting.

`memory_matching.rank_memory_vectors` is a standalone local comparison. Task
launch and the keyword digest do not call it. The caller supplies one screened
snapshot of unique note IDs for the same org, permanent agent, grant and model.
The matcher rounds signed cosine to 15 decimal places before applying the
inclusive provisional floor of 0.80. It ranks by that same rounded score
in descending order, breaking ties by ascending ID, without padding.
The floor carries no provider quality claim.

Vectors must have 1–8,192 finite numeric components and a finite nonzero norm.
Unusable notes and widths differing from the query are skipped. An unusable
query, more than 1,024 notes or expiry of the caller's absolute monotonic
deadline returns no IDs. Comparison shares the caller's remaining time and
discards partial results on expiry. The caller owns eligibility, revision and
access rechecks, keyword fallback, deduplication, packing and impression order.

## Founder Continue (THR-461)

For ordinary `POST /tasks/{task_id}/resolve-escalation` with decision
`continue`, the first read pairs the full task record with the latest
`audit_log.id` for that exact task and action `escalation`. No receipt
is a valid legacy value. A later receipt identifies a different episode
even if the row, reason and time all match. Other audit traffic is irrelevant.

Content admission finishes before the writer. Under the org lock, origin
gate, move gate and DB lock, one `BEGIN IMMEDIATE` transaction checks the
inherited hold, unchanged record and episode, escalated status, absence of a
cancellation stamp, direct children and turn ownership. A landed result
does not close an open child. The owner-checked update keeps the ID, step
and session, sets pending, refreshes the update time and clears the block kind
and zombie flag. The note uses the trimmed rationale. The existing
`escalation_resolved` receipt keeps the original rationale. Both writes
commit together. A refusal or rollback publishes nothing.

After release the winner calls the attached publisher once. If interrupted
after commit and before publication, startup can rediscover the pending
task. The ordinary claim still arbitrates duplicate deliveries.

## Ordinary interruptions (THR-461)

The consumer checks a current result against the task, owner, step and session.
For a stored job wait or root escalation, SQL NULL in `output_summary`
matches the reconstructed empty string. Other text must match exactly.
Consumption leaves the original result unchanged.
Job parking and its `task_blocked_on_jobs` receipt commit together. A winning
all-terminal resume clears both wait fields to SQL NULL in the claim writer.
Its `task_resumed_from_jobs` receipt keeps the ordered IDs, terminal outcomes
and queue trigger. Pause admission includes the new binding and journal.
Direct admission drops the previous SID before its later bind so restart
cannot consume the old blocking result as a new decision. See the
[wait and history contract](../../specs/2026-05-28-task-blocked-by-job-design.md).

For a root report with an omitted decision, the parser's current diagnostic
becomes both the note and the sole `reason` in the escalation receipt in one
transaction. The ordinary decision audit can already exist on retry.
Structured escalations keep their result and session fields. For an accepted
ordinary recovery park or root escalation, the disposition writer commits
any new completion receipt and ledger consumption together. Inline return
leaves that receipt to the writer. An abort leaves the callback accepted for
retry. Startup and periodic recovery use the same writer for a structured
escalation, an omitted-decision diagnostic or a genuine job wait. On a
flagged task the periodic sweep requires the current task, agent, session
and result ID to match the accepted ledger entry. A broken binding or a
different result cannot trigger ordinary effects or clear the flag. A
replacement session keeps its own marker. The Continue fence stays in force
until recovery consumes the callback.

If the dispatch read fails for an accepted job wait, that attempt stops
before recording a report, parking, notifying observers or checking readiness. The
callback and any periodic flag remain available for normal recovery. A
classified result still follows its existing dispatch and refusal rules.

A v2 manager's accepted job wait can have an admitted attempt without a
finalized continuation. Its one full completion carries the authenticated
`_result_row_id` and `_result_session_id`. An older writer could commit it
before the park. Under the same ownership checks the park transaction
reuses a single exact [prior report](../../specs/2026-05-28-task-blocked-by-job-design.md)
and preserves it across rollback. Unbound reports keep their existing
shape and give no evidence for reuse. A typed policy refusal remains a
separate disposition.

Only the winner can notify after commit. A linked thread uses the winning
audit ID and the corresponding root result, even if a later result arrives
before delivery.
The local thread writer checks the episode, agent, session, original dispatch
and open dispatcher membership before appending. It commits the SYSTEM message,
any cap extension, invocation and receipts together. A prior resolution or
replacement makes the stale post inert. Queue publication follows release.
Recovery promises no replay of external notices.

## Founder cancellation and delegated parent wake

Ordinary cancellation rechecks ownership and selects the batch inside
`BEGIN IMMEDIATE`. A cascade stops at a terminal node, even if it has open
descendants. Point cancellation selects only the target. The writer commits
each selected row's cancellation and completion stamps, cleared block kind,
note and `task_cancelled` receipt together across the entire batch. A stop
does not consume a job wait. Process controls, parent wake, thread delivery,
events, job stops and worktree cleanup follow release. Rollback discards
captured cleanup work. Mixed and selected owners keep their separate routes.

After the founder task-cancel route commits, it calls the existing parent-wake
helper once for the topmost newly cancelled node, outside DB locks. Workflow
owners may include ancestors of the requested node in that batch. A root batch,
refused or rolled-back cancellation, or an empty replay produces no wake call.
The helper retains ownership checks and wakes a delegated parent only when all
its children are terminal; cancelled descendants are never individually notified.
This does not add stale-parent detection or restart/replacement tooling.

## Manager task attribute handoffs (THR-390 PR4)

`delegate`, each `fanout`/`parallel` child and each direct/nested `then` leg
accept an optional native JSON object `attributes`. Discover definitions first.
Every created task gets its own values with initial actor = the trusted permanent
ID of the deciding task owner, kind `agent`. Omission/{} records positive empty
admission; explicit null/non-objects refuse. Nothing is inherited from parent,
sibling, carrier or retry predecessor. Linked retries must re-supply values.
Model/effort carry and attachment ancestry remain separate contracts.

Raw JSON material and key presence survive decision parse/serialization, so an
authentic authoring error reaches existing owned feedback after unchanged result
binding/dispatch gates. All direct and saved future maps, plus each carrier's
separate implicit-first empty map, validate inside the writer before any task ID
allocation. One invalid map rejects the entire decision with original path/key/
reason. Child/task ownership, initial history/current values/events/set audits,
attachment links and parent state commit together through the shared PR3 adapter.
No future task admission or definition freeze occurs at decision admission.

`children[i].attributes` belongs to the direct task, including a pipeline carrier;
its implicit first executable task has empty attributes. Each later leg uses its
own saved map and the original deciding actor. Creation validates against current
definitions. Invalid/archive/key/type/constraint drift creates no leg and wakes
the owner with a durable reason. The normal owner's chain clear and feedback
commit together; applicable feedback remains in the next prompt after note is
cleared and is suppressed after the next decision. A carrier's chain clear,
feedback/reason and FAILED terminal row commit in one guarded transaction;
postcommit effects feed the outer barrier only after all siblings drain. No
cleared-but-live carrier refusal state or synthetic carrier session/result exists.
PR1880's manager-branch barrier and terminal readers remain in force.

Old chains without the runtime `attributes_actor_id` marker and without explicit
maps record empty `daemon` / `system` admission only for a newly allocated next
leg, inside the chain transaction. Parent/predecessor admission and history are
unchanged. Explicit saved maps without trusted provenance refuse. Generic/internal
insertion and workflow-engine
sequential nodes do not use this manager-supplied-map contract. Supported system
producers, including sequential carriers/visits, instead record empty system
admission in their creation transaction; see the
[custom task attributes spec](../../specs/2026-11-25-custom-task-attributes.md).

## Manager model and effort handoffs (THR-356)

Ordinary manager handoffs accept optional `model` and `reasoning_effort` on
`delegate`, each `then` leg, and each `fanout`/`parallel` child, including
pipeline-carrier nested legs. PR1's resolver validates the whole decision
against each target's current executor before creating children. An invalid
choice returns the existing authoring feedback result/step, naming the child/leg, reason and
valid model shapes/escape hatch or effort options; the owner becomes PENDING and is re-enqueued once.
Selected rows have source `manager`; unset handoffs use target defaults, never
the manager's task overrides. Linked retries carry omitted fields and source;
explicit values replace, explicit null clears independently, and any explicit
edit adopts manager provenance for the remaining tuple (both clear => NULL).
Then settings persist as optional additive JSON keys; omitted keys, legacy
state and unset audits stay unchanged. Explicit null selection fields survive
decision audit serialization, including nested legs/children, so attachment
correction retains its exact accepted-result/audit binding. Historical omitted
keys still match without normalization. Auto-advance stores the saved setting;
the unchanged PR1 pre-launch check refuses invalidated choices with
`saved model no longer valid for this agent` before executor construction.
When a wait-set owner returns from a linked delegation, check the effective
tuple against the predecessor, accepted fields and `task_created` record.
Reconstruct the failed siblings and the edges retiring them as they stood
before allocation. In both reads exclude the same authenticated child IDs
from this fanout batch or this chain's actual advances. Keep earlier edges
and failures in the check. A new sibling or later leg that failed still
appears in the manager's terminal context. Each advance uses its own settings.
See [THR-356](../../specs/2026-11-13-task-model-reasoning-overrides.md).

## Creation-time task ownership (THR320 seq432/433, seq436/437)

The daemon persists one `workflow_task_ownership` record per task in the same
transaction as task creation and its native binding. Ordinary producers write
`legacy` explicitly. Document authors/revision authors use their draft intent;
reviewers use their request; coding stages use their actual attempt, while the
structural carrier and existing source use the admitted instance. Only the
controlled coding-start writer can transition an existing ordinary source.
A mark supplies routing ownership, never execution authority or a review/merge
permission. TaskRecord, model output, briefs and API update fields cannot set it.

OrgState load initializes this additive companion store before producers attach,
after the existing complete compatibility readers. Initialization inventories
instances, instance-task links, reviewer bridges, document draft intents and all
coding runs/attempts, including source/carrier and historical generations. A
positively empty complete inventory permits ordinary initialization. Nonempty
owners get their actual binding once; ambiguity refuses with the selected task.
The table/view and all records commit atomically. Reopen validates existing
records and never fills a missing one again. Missing/uninitialized storage or
records never mean ordinary. Generic Database/runtime-audit stay workflow-free.

Routine classification reads the indexed mark and selected scalar binding
relations through `workflow_task_owner_bindings`. This literal per-layout view
contains no payload or history reader. It detects selected conflicting/dual
owners and local task/principal/run/attempt inconsistencies without schema,
integrity/FK, audit or unrelated-history scans. Errors return
`reconciliation_required`; enqueue logs the existing refusal. After authorization
and org resolution, the completion endpoint first rejects an absent task with
HTTP404 `detail={"code":"unknown_task","task_id":task_id}`, preserving the
original task ID, before classifying ownership. An existing task with missing,
unsupported or conflicting ownership still refuses with HTTP409
`workflow_reconciliation_required`. This existence-only read supplies no admission
authority: subsequent replay, active-task and session checks retain their order,
including fresh ownership/task/session validation at locked writer admission. Historical
document-only roots/links remain owned and recovery-held. Foreign payload-only
claims refuse at their own complete boundary (Founder347), without inventing an
owner for another task. Actual admission, mutation, recovery and compatibility
owners retain fresh complete semantic/authority/native validation.

PID publication classifies even without a coding dispatcher. Only current
ordinary task/agent/SID/in-progress/noncancelled identity reaches the ordinary
UPDATE, with another ownership check inside its writer transaction. A genuine
coding attempt uses its original native PID journal or refuses when unavailable;
all other selections refuse. The five indirect ordinary mutation guards use
this same selected lookup, never an old all-org Coding inventory for an unrelated run. Ordinary
update/chain/fanout guard checks and writes share their native writer interval.

Companion storage preserves frozen `_TASK_COLUMNS`, SELECT-* task captures,
encode_row bytes, INTEGER results, SIDs, audit/chain shapes and historical pins.
Complete independent references distinguish task marks separately from document
layout, coding extension and retained `workflow_owner_*` index dimensions.
Offline layout migrations refresh only the companion's literal binding view;
old document/coding DDL, rows and installed indexes retain their original meaning.
Marked databases require a compatible reader, including when empty; source
rollback does not remove the store or grant old-reader downgrade compatibility.

Historical PR1251 exhausted its per-call schema/history allowance on real
ordinary histories, including the reported19-row case. PR1253 rolled that reader
back; PR1254 repaired complete indexed-reference compatibility. Those failures
and installed owner indexes remain preserved. This mark replaces routine
reconstruction; it does not rewrite reader budgets or assert live relief.
Isolated SQLite/static evidence is separate from full workflow behavior and
post-deployment verification. Family Coding stays Disabled; no workflow start,
live initialization, deployment or host lifecycle action follows from source.

Each attachment storage_key can be claimed by one task only, including within
the same tree. Each direct, child or then-leg list allows at most five refs;
keys must be unique across the entire initial decision, including siblings and
nested legs. Carrier top-level refs belong to the carrier; its first leg reads
through ancestry without a second claim. Initial fanout preserves both child
and nested attachment fields; later chain advancement keeps its existing rules.

Recognized initial pre-child errors include too_many_attachments,
duplicate_attachment, task_attachment_not_found, attachment_already_claimed,
invalid_attachment_display_name and unsupported_attachment_type. Feedback gives
the code, escaped key when supplied, and remediation. Correct in a genuinely
new authorized session/result; never replay the consumed result. Each
decision-owning task has at most TWO committed attachment-error feedback
opportunities shared across sessions and initial delegate/fanout/parallel.
Committed A consumes a chance even if B/enqueue is lost. The third recognized
error uses the existing root ESCALATED or nonroot FAILED disposition. A valid
correction after two remains eligible under current authority and revision
limits. Other authoring, revise, slice and total-step rules stay unchanged.
The exact-task append-only orchestration_step feedback audit adds
attachment_correction version1 with opportunity, accepted_result_id,
accepted_session_id, feedback_result_id and error_code. Strict history reads
validate genuine result/step associations; ambiguous history refuses without
repair. One synchronized BEGIN IMMEDIATE checks the ORIGINAL RetryClaim and
history/count, then commits A (feedback/PENDING) or the exhausted stop atomically.
B separately reserves the exact pending fingerprint through synchronous enqueue;
queue insertion is not a durable claim or crash-atomic exactly-once guarantee.
SQLite/OSError/transaction/postcommit failures retain their existing boundaries;
only six exact built-in ValueError shapes at initial validation/preparation
recover. Callback admission, receipt identity/history and once-only consumption
are preserved. Old schema readers do not enforce this new budget policy.
Stop tails use the captured winning owner and recheck before initiation. Existing
external cross-process/cross-await job, cleanup and notification limits remain;
source inspection supplies no behavioral or automatic-startup coverage.
Keep task-only evidence in output/<actual-task-id>, report output_dir and use
supported recall. Do not reattach an already-claimed maker key to a reviewer.
For a distinct attachment handoff upload a fresh authorized copy with
`happyranch attach-upload --org ORG --as-agent CURRENT_AGENT --file /absolute/source`
within the actual authorized environment (upload has no --session-id flag).
Inherited access grants reading, not another claim. Never upload task-only
logs/screenshots/review packets to Shared Artifacts as an ownership workaround.


**Verified retry transactions.** Final single/fanout spawn rereads the original
report claim and recorded retry evidence only after `BEGIN IMMEDIATE` under the
Database RLock. `Committed` alone enqueues children; `InvalidLineage` uses owned
atomic feedback, and `LostClaim` drops without writes. Ordinary revision delta
rolls back with spawn. Retry feedback admission holds a separate no-write writer
reservation through synchronous queue insertion, released on every path. It is
not a durable task claim or an exactly-once queue guarantee. Cross-root provenance
is bounded to 20 root records / 19 recorded supersession edges; failed history
and original parent links stay intact. See orchestrator-contracts.md.

A pending wait-set owner retains its prior session ID during ordinary retry
feedback and generation-tagged v2 continuation. The preliminary prompt omits the
workflow delivery request until admission binds a fresh session. The launched
prompt includes its stored delivery, even when empty. For a cross-root retry,
the ordinary return checks the recorded lineage again at selection and claim.
It excludes the newly inserted child from the pre-spawn sibling checks. A
changed manager, cycle or competing successor prevents admission.

**Delegated retry failures.** An exhausted per-slice retry lineage is durable
causal context for the owning manager, not a runtime `runtime_retry_ceiling`
escalation or automatic successor. Apply the fresh-work rule above when selecting
independent work versus linked continuation. Existing native same-parent/same-agent
checks still require a valid failed-child `revisit_of_task_id` where applicable;
report a refusal rather than inventing provenance or a bypass. A manager may
propose escalation through the existing THR-181 path; completed/superseded
descendants retire historical failed ancestors from causal selection, preserving
their history.

## Root task Pause and Resume (THR-292)

At job end, Linux jobs launched with a healthy systemd user-scope backend
stop their own transient scope and require fresh generation-bound whole-cgroup
emptiness after leader reap before closing the job Pause entry. This covers
setsid/daemonize descendants and the original group/session. Any scope/unit read
error refuses closure. The duplicate org-fence fd closes only after that positive
proof; daemon-owned fence guardians remain outside job scopes.
macOS and Linux hosts without a healthy scope backend retain THR-359 OPTION A:
killpg ESRCH plus complete original-session emptiness, with the accepted
setsid/daemonize escape blind spot. Linux fallback is recorded in saved stderr
and a containment sidecar. All unconfirmable cases, failed tails, missing handles,
restart/legacy Pause entries and historical unknowns remain unknown; periodic/
startup do not re-probe those entries. Terminal status/PID absence never proves
closure. See the [job scope contract](jobs-and-cleanup.md#linux-job-scopes-thr-307-seq513).

THR-350's narrow ordinary unknown-session exception permits existing startup
failure or periodic flag/TTL recovery only with positive death proof and no
operator hold. Its post-terminal writer records producer_settled while retaining
unknown history; it never certifies cleanup or releases Pause. Ordinary
job-wake provenance stays ordinary, while job-owned entries, workflows,
authority/recovery episodes and other deferrals keep their own owners. See
[the exact lifecycle contract](runtime-lifecycle.md#ordinary-pause-unknown-crash-recovery-thr-350).

TASK-11437's bounded correction adds only coherent serializer child_wait
observations (256/query257 per parent,1000 inspected children/250ms per response,
no refill), exact current completed-report recognition and neutral unavailable
fallback. Delegated alone is no outstanding-child/running proof. EN/ZH ordinary
qualifiers reach list/detail/header/rail/timeline and both actual agent cards;
worse rollups suppress parent reasons. Fanout counts require exact selected IDs/
width and seven literal row categories; prior audit join never proves resumed/
completed parent. Unknown/job detail blockers read descendant cleanup unconfirmed
and retain raw IDs/reasons and fail-closed uncertainty. No Pause UI on lists or
agent cards. Only AgentDetailDrawer's local100vw cap is added; shared Drawer,
providers/routes/config, execution/consumption/wakes/stores remain unchanged.
Backend/protected proof remains unexecuted; finite synthetic frontend observations
are separate from lint gates and behavioral Pause acceptance. No live control,
deployment/restart or historical closure is authorized. See the current Pause spec.


Root Pause/Resume (THR-292) is an org-owned control, separate from TaskStatus/BlockKind. New Pause requires a NULL-parent in_progress root; Pending refuses409 without claiming it. Descendants inherit only actual ancestry. Final producer commitment arbitrates with the hold before ordinary/v2/workflow admission and binding. Committed work and genuine results drain; every retry retains the original SID/G/count/owner and budget and checks again. Unknown host/tree/ACTION evidence remains a blocker, including terminal diagnostics. Only actual ordinary-purpose running sessions (including normal v2-admitted manager sessions) captured by that hold generation retain the unreviewed job exception; founder work-starting origin actions refuse before mutation. Separate manager successor roots remain unheld. Org-only installation leaves generic Database/runtime-audit unchanged and requires a compatible reader for rollback. Read-only overview/CLI/TS contract is in docs/specs/2026-10-10-root-task-pause-resume.md; PR2 owns web controls. Python unit source/gates are RETIRED under THR-291 seq40, never PASS; corrected product E2E behavior remains pending after historical failures. Required current CI and independent exact-head review/QA remain.

Pause reads all current non-recovery tracker bindings inside the serialized root/DB writer and keeps the short tracker mutex through COMMIT. Durable positively-running evidence, exact current task/agent/SID and server-admitted ordinary purpose must agree. New or moved bindings are considered there; ended or replaced SIDs are excluded. Advisory pre-request snapshots never decide capture. The tracker mutex is a leaf lock: no binding lease is acquired beneath root/DB, and no await, host/provider operation or backoff runs under these locks. Duplicate Pause preserves capture; Resume followed by a new Pause replaces previous-generation capture.

Unclaimed completion recovery retains the actual original return and SIDs while held, with no running deadline. Its 120-second deadline is pinned atomically with the accepted real admission/claim, binding and launch journal. Preclaim/admission waiting spends nothing; claimed recovery retains its expiry across Resume, duplicates, retry and restart, including committed no-launch failure. Unresolved original host/tree evidence is separately retained under the original session/owner/generation before recovery conversion. It remains an unknown drain blocker after callbacks, terminal lifecycle, restart or quiescent recovery, without owning a new producer. Known-quiescent originals add no unknown blocker, and deferred unclaimed recovery alone is not execution.

The original PR1022 L4 run at `6472d886` retained an internal timeout exit 124,
not complete recovery proof. Its incremental traces identify a missing bound
completion audit for successful human-team leaf recovery, two failed-recovery
reads of a nonexistent supervisor method, and fixture startup fingerprint
refusals. Human-team completed recovery now atomically records the actual
INTEGER result and recovery session in its completion audit; historical
agent-team payloads retain their prior shape. Failed recovery reads shutdown
from the existing admission controller without changing host enforcement.
Test-side compiled-code fingerprints use marshal format 2, retaining full
code comparison while excluding object-sharing reference flags. All 224 C4
parameters and their original behavioral assertions remain. These corrections
are source readiness; final-head hosted execution and the existing held proof
inventory remain required, and no partial result is a feature-readiness claim.

C10 canonical enrollment readback includes the existing AgentDef writer's final LF.
The exact submitted draft/POST, focus/selection and all 89 assertions remain;
four readable draft screenshots do not establish completed 29-row browser proof.


The original PR1022 L4 archive at `18e01cfa` retains parent/command exit124,
45 failed calls, 24 passed calls, two setup errors and one interrupted setup-only
case; it is not complete 224-case proof. Its task teardown emitted the existing
informational `task_scratch_report`, which the human failed-recovery reader had
incorrectly treated as foreign causal history. That exact report action remains
informational. Failed recovery permits only the native task-scoped memory
observations: `memory_added`, `memory_digest_impression`, `memory_search`,
`memory_runtime_intent`, `memory_runtime_identity`, `memory_runtime_expectation`,
`memory_runtime_binding`, `memory_runtime_launched`, `memory_runtime_terminal`,
and `memory_collection_seal`. Agent-scoped memory read/update/promotion/lifecycle
rows are outside this task history; collection acceptance/invalidation controls
are not informational recovery exemptions. The exact native launch/refusal
observation `task_native_launch_boundary` is also informational; it does not
select or consume the recovery result. The three task-scoped native attempt
historical observations (recorder removed by THR-408 seq58, 2026-12-03)
`native_launch_attempt_eligible`, `native_launch_attempt_started`
and `native_launch_attempt_failed_before_start` are likewise informational,
whether emitted for the original or selected recovery session. They remain in
the task audit history with their native payloads and do not select a result or
establish recovery cause. Only these exact actions receive this exemption;
foreign/unknown actions still refuse as `ambiguous_history`. Session starts accept
exactly the native five required keys, optionally with a nonempty string
`reasoning_effort`.
Job audits are separately authenticated, never informational: `job_submitted`
accepts the exact legacy shape or journal shape with `submit_session_id` and
`submission_digest`; `job_auto_started`, `job_run_started`, `job_run_completed`
and `job_run_failed` accept only their exact native shapes and an existing jobs
row owned by this task and worker. Any recorded submit session must be the
original or selected recovery session. Submission metadata must match the job;
the journal digest must equal the native submission producer's SHA256 over the
persisted submission fields, including script bytes and creation time. Every
accepted action requires a consistent persisted lifecycle with aware, ordered
creation/review/start/finish timestamps as applicable. Start audits require an
actual start and a running, completed or failed row, with matching recorded
runner, working directory, timeout and interpreter. Pending rows cannot carry
launch or terminal metadata; running rows cannot carry terminal metadata.
Submission and automatic-start actors are the worker. Legacy internal
`job_run_started` uses `founder` as both actor and recorded reviewer; terminal
actors match the recorded runner (worker or founder). Terminal audits require
the matching completed/failed status and finish timestamp, plus a start/reviewer
and output paths for launched runs. Completed rows require integer exit/duration
and no failure reason. A native prelaunch `spawn_failed` refusal is worker-authored:
no start, review, working directory or output paths, false review requirement,
NULL exit, zero duration and a finish at or after creation. Terminal exit,
duration and failure reason must match the job row. Foreign ownership,
malformed shapes and extra keys refuse. Unknown actions, including a
dictionary-payload `memory_unrecognized_transition`, refuse as
`ambiguous_history` before failure, review, marker, job or parent effects.
Selected result/session/owner, review ordering and replay fences are unchanged.
Fixture jobs are submitted
by the original ordinary child before clean omission, never by the purpose-bound
completion-recovery session. The restart-only no-job observer excludes the initial
marker-interruption launch. Native diagnostic events link fully flushed JSON
without replacing existing events, and actual job-submit refusals are retained
before assertions. All 224 C4 cases and their behavioral assertions remain.
These are source corrections only: no new behavioral execution, GREEN,
causal/restoration/repetition or held migration/restore/reboot proof is claimed.

**Root retry source-thread association.** Task details/lists/roots expose nullable
`originating_thread_id`/`originating_task_id` from complete root revisit lineage;
thread linked-task reads include valid root retries. Literal dispatch provenance
and terminal routing stay unchanged; no backfill or authority follows. See
[the read contract](../../agent-guides/features-and-invariants.md#root-retry-source-thread-association).

Association reads batch shared ancestry inside the selection/serialization
snapshot and refuse aggregate exhaustion with HTTP503, never empty/null success.
Per call limits are 4096 distinct lineage IDs, 8192 fetched rows (including
repeated discovery/summaries), 16 MiB fetched value bytes and 128-ID batches;
existing collection SQL/lock/row-size limits also apply. See the linked read
contract for precise counting, `task_thread_origin_unavailable`/`census_database_*`
refusals and cooperative-bound limits. Complete 200-node lineage remains valid;
201-node/malformed lineage has null derived origin, with literal direct rows
preserved on complete successful reads. No cross-snapshot cache is retained.

## Manual discussion resolution and delivery (THR-441)

`resolve_task_discussions` in `runtime/infrastructure/db/task_discussions.py`
reads one snapshot. It follows stored parents through workflow carriers to a
NULL parent, ignoring child retry edges. It then checks the root-only revisit
chain. Each walk allows 200 records. A verified original dispatch wins even
when a retry has a blank dispatch or a manual link. Only the current structural
root can supply a manual destination. Revisits, replacements and independent
successors never inherit a predecessor's manual link.

The reader checks descendant dispatches and the destination, including archived
history. It shares the native reader's batch, node, row and byte limits.
Missing, cyclic, conflicting or over-budget evidence yields `unavailable`.
Only proven absence yields `none`. This lookup leaves native provenance,
execution, Pause, lineage and resolution checks unchanged.

The terminal signal and recovery sweep both call `deliver_task_discussion`.
Each delivery takes `teams_lock` then `db_lock` through settlement. The sweep
releases its page read lock before delivery. Retirement holds `teams_lock`
from before archive through membership removal, cleanup and any compensation.
A result committed first stays posted. Retirement cleanup permanently withholds
pending results for every thread listing the retiring agent.

Before settlement the worker skips only the IDs confirmed inactive in the
link's audience snapshot. Older snapshots without `inactive_agents` skip nobody.
For every other participant a missing active definition, including an archive
left by a crash, defers delivery with one warning. The link stays pending
without a message or wake. The next sweep checks again. Restoration permits
delivery if cleanup has not withheld it.
Under the DB lock and BEGIN IMMEDIATE the `settle_task_discussion` writer
checks the stored root, open thread and recorded audience. Pending, in-progress
(including waits and holds) and escalated roots do not deliver. Completed,
failed, cancelled and superseded retain their exact status. The
[thread guards](threads-and-naming.md#manual-task-discussions-thr-441) permanently
withhold on archive or reader change. A verified native origin also suppresses
a competing manual result (`native_thread`). Unresolved evidence cannot post.

A successful writer commits one SYSTEM message, the pending-to-posted change
with its message ID and sequence, and an audit keyed to the real root together.
After an uncertain commit it checks the posted receipt against the message.
A rolled-back append leaves the link pending. Only a committed post can trigger
thread and inbox cache invalidation. See the
[delivery model and TLC evidence](../../specs/formal/task-discussion/README.md).

## Unattached ownership companion@2 reference (THR336 U2a)

TASK-14536 adds `workflow_sequential_ownership.py` as a standalone reference and
reader. Existing ownership storage literals and v1 writers remain unchanged.
The proposed explicit companion rebuild preserves original columns
and v1 marks and allows version2 only for `seq_source_waiting`, `seq_carrier`,
`seq_visit`; its literal view appends relations without changing old branches.
Selected v1 marks use the existing scalar reader. New marks require complete
matching run/visit/native task relations; absent marks never mean ordinary.
Complete companion validation in the full history reader uses run-scoped
primary-key native-task/mark lookups and cached run/visit relations under allowance
C and the original deadline, without per-task inventory rescans. No binding-view
text is acquired inside C; retained legacy `_inventory` completeness runs under L.
TASK-14576 adds installed selected v2 recognition:
validate exact org/version/kind/owner and binding/native relations. U3a returns
that exact kind from `selected_owner`; `classify_task` exposes it only with an
attached same-org `SequentialDispatcher`, otherwise `reconciliation_required`.
The standalone selected reader returns the exact new kind; v1 routing remains
with the original reader and results. Unknown, missing or inconsistent marks
refuse, never become ordinary. The original complete ownership reader accepts v2
only inside the complete sequential read scope; default full readers retain their
original refusal.
No writer, adoption, allocation or execution permission is implemented here.
Native TaskRecord/SELECT-* encodings, results, chains and audit scopes stay
unchanged. Complete old/new reader composition is source-only; the U2b operator
installer and U3 source adoption remain separate. See [the storage boundary](reusable-workflows.md#u2a-storage-and-standalone-reader-boundary).


## U3a sequential ownership holds (THR336 msg85/95)

`seq_source_waiting`, `seq_carrier` and `seq_visit` are routing selections only.
The OrgState-constructed `SequentialDispatcher` is mirrored to the orchestrator
and database; all its ports refuse or do nothing. No mark/task/run producer,
source adoption, engine, launch, callback acceptance or caller return is attached.
Queue admission and heartbeat explicitly hold these kinds. Recovery and routing
return owned without enqueue or dispatch; ordinary PID publication refuses.
Native mutation guards hold them with the existing refusal codes, including the
sole caller of the unchanged historical Coding guard. Enqueue logs the hold.
Completion keeps unknown-task HTTP404 before classification, then HTTP409
`workflow_reconciliation_required` for sequential owners; cancel uses that same
HTTP409. Job, portability, ordinary result-action and parent propagation gates
continue to exclude non-legacy owners. Missing storage/marks, dual bindings,
read errors and missing/wrong-org dispatcher never become ordinary.

See [the U3a boundary](reusable-workflows.md#u3a-ownership-union-and-holding-attachment)
and [source pointer](../../specs/2026-11-08-sequential-engine-u3a.md).


## U3b creation-time sequential marks (THR336 msg85/95)

The inert U3b engine adds `insert_owner_uncommitted`'s version2 branch only for
`SEQUENTIAL_KINDS`; the existing v1 INSERT remains unchanged for every other
kind, including ordinary legacy tasks. `adopt_sequential_source_uncommitted`
requires a caller transaction and updates exactly the same-org source's
`version=1,kind=legacy,owner_id=NULL` mark to `version=2,kind=seq_source_waiting`
with its actual run ID. Exactly one row must change or the writer raises.
Carrier and first-visit native insertion use unchanged Database row primitives,
with `seq_carrier`/run and `seq_visit`/visit marks in the same transaction.

No native task ID, audit scope, active chain/fanout or old mark is repurposed.
Only the selected engine's original source is adopted; all failure paths leave
the graph to the caller-owned authority writer's rollback. This producer is
unattached: U3a continues to hold sequential tasks; no source completion,
callback, launcher, recovery or return caller is added. Admission's selected
validator is admission-only; the full reader remains the offline oracle under
[D2's A/B/C/L allowances](reusable-workflows.md#u2a-storage-and-standalone-reader-boundary)
and one original deadline. See [U3b contract](reusable-workflows.md#u3b-inert-admission-and-first-activation-thr336-msg8595).
Disposable observations are not V3 behavioral acceptance or live enablement.


## Sequential visit callback consumer (U3d-1)

U4a adds unmounted task-session repository preflight records/service only; it
does not change this callback or settlement path. U4b2's internal Developer
path starts resolve-only inside its existing node task, binds repository/origin,
base/scope and verified SHA1 before editing. U4b1 records post-settlement
business refusals as durable Held after positive outer COMMIT; U4b2 separately
records pre-result repository refusals without terminal/result proof. U4a receipt bytes alone neither bind
the run nor change its lifecycle. There is no four-role duty-access checkpoint
or readiness label. Later disclosures/publication/actions still require current
authority/access. See the [U4 split and native ordering contract](../../specs/2026-11-11-sequential-coding-u4.md).

The inert observer checks literal no-follow clone/object metadata before Git
and at close. Common-directory/gitdir indirection, gitfiles, object alternates,
grafts, replacement refs and linked/unsupported object topology refuse with
Held / `repository_unavailable`. Config includes and inherited Git overrides
are unavailable; shallow history is allowed. No subject is emitted for a
refused preflight observation; that inert service adds no callback or writer.
U4b1 separately attaches the post-settlement business-Held writer below.
U4b2 adds an internal pre-result subject writer and distinct repository-Held
observation; it never borrows callback/terminal proof or manufactures a result.

Only selected seq_visit joins workflow callback admission/replay. The existing
order remains404, classify, local409, task-active, v2, session, exact idempotency,
callback_admission, locked owner/task/session recheck, native writer. Source/carrier
and cancellation still409; recovery.SEQUENTIAL_HELD_KINDS is unchanged. D5 reuses
the existing coding_admission keyword for sequential capture, without a Database
signature change or Coding budget reuse. Sequential typed refusals map409 at the
old Coding error position (that provider retired under THR-336 cleanup B). Legacy/Coding/document projections retain their meanings.

Summary is the exact canonical workflow-sequential-callback@1 JSON STRING described
in reusable-workflows.md, not an agent-authored result envelope. Actual decoded
JSON/document byte limits are49152/1048576; over-limit gives409
sequential_output_limit_exceeded with zero new native/seq DML. Metadata/native
aggregate bounds are16384; summary1414488. Other categorical409 codes are
sequential_carrier_limit_exceeded, sequential_carrier_invalid,
sequential_carrier_storage_unavailable and sequential_carrier_identity_conflict.
Do not echo content. Earlier explicit empty waiting_on_job_ids remains400.

A manually corrected zero-write refusal can use the same still-live SID before
any result committed. After uncertain transport preserve the exact body; no
automatic retry/new SID/result. Exact stored full-projection callback replay stays
read-only after tracker removal; changed payload gives workflow_callback_payload_mismatch.
Fresh ended/foreign sessions cannot author output. Native summaries retain their
existing audience; role recipients are no private-custody guarantee. Claims supply
no capability/access or settlement proof. U3f supplies document-only
recipient and typed witnesses after actual native/outer proof; missing repository
U5 proof still leaves advancement unavailable. Source presence grants no live enablement.


## Sequential native queue owner (U3d-2)

A source-only sequential visit can own the native queue preparation tuple and
Pause journal owner `sequential`. `Dispatcher.worker_started` adds one ownership
classification before the unchanged Coding call; legacy and other kinds retain
that Coding tuple. Selected visit admission requires positive source-outer
evidence; no current producer writes it. Queue finish retains the actual native
preparation's close/release obligations. Heartbeat remains a no-op for all three
sequential kinds.

`route_owned_task` sends only `seq_visit` to the sequential dispatcher; source
and carrier return owned without enqueue or launch. Startup `recover_owned_task`
remains unchanged and holds all sequential kinds. Pause discovery may notify a
queued visit through the same source-outer gate. Normal mutation guards remain
unchanged; the dedicated current-invocation PID port is the only added PID route
and refuses without the original live sequential invocation. Cancellation still
returns409: U3e must attach its cancellation fence before a start producer.
No real launch/PID/callback/settlement or V3 behavior has been verified.

### U3e-2 returned source parent bookkeeping

Only the original `seq_source_waiting` task can wake its ordinary caller after
the unchanged complete reader admits the actual returned event and `run_return`
obligation for that same source. Completed-without-return is insufficient, and
the structural carrier never separately wakes the caller. The existing shared
parent helper retains parked/delegated, sibling/lineage, current-owner and
current-generation gates. Its optional attachment queue is passed explicitly to
both reservation and generation-aware publication; existing callers keep their
ordinary queue selection. The real Orchestrator remains the domain owner.

The terminal return writer projects only the final visit task's retained output
summary/directory, clears source/carrier block kinds and records a bounded run
note, after U3c's unchanged return. U3c remains the status/timestamp owner. No
source result is consumed again and no carrier result/SID is created. Postcommit
history rebuilding and parent wake are replayable through returned-only
rediscovery; this gives no durable acknowledgement of caller execution. Thread
follow-up, SYSTEM messages and invocation minting are excluded. No new command
or bundled start-task instruction is required at this source checkpoint.

`returned_run_ids` first uses the org-layout selector's bounded main/TEMP schema
inspection in the same coherent view. With no `workflow_seq_` object name or
table association it returns `()` without the complete sequential/retained
reader: no sequential returned obligations can exist. Any presence, including
partial or TEMP storage, retains the complete reader and its fail-closed
refusals before selection. `notify_returned` retains its complete validation.


## U3e-1a selected-run cancellation

This section describes the retained engine-1 selected-run path. Pure engine-2
family, source and member selection follows the targeted contract below.

The existing authenticated task-cancel route retains unknown-task 404 ordering
and its original post-COMMIT tail. A direct nonterminal sequential source,
carrier or current visit uses the selected-run cancellation owner and never
falls through to generic update_task. A cancelled direct target can replay only
its exact original stop request. Unsupported source/carrier point stops, mixed
closures and ordinary ancestors containing sequential descendants refuse with
409 and zero task/event/audit writes. The ancestor guard includes terminal paths
and refuses beyond 512 distinct rows on its one unchanged read budget.

The owned transaction collects prepared/live opaque controls and prior statuses,
fences the run and stamps live selected native rows with one aware UTC timestamp
for cancelled_at, completed_at and updated_at, block_kind NULL and the existing
cancellation note. Existing task_cancelled audits are emitted once per changed
task. Historical rows, original result/SID/PID and Pause ownership are retained.
After COMMIT the existing tail invokes controls outside locks in its original
order. Sequential work never uses bare-PID signalling or tracker clearing.
In-progress ownership or retained preparation without positive original
close/release remains teardown-incomplete even when no control exists or a
control returns successfully. Source/carrier cascade=false refuses remaining
live work; a current visit stop fences the whole selected run.


## U3e-1b-i sequential start adapter

This source checkpoint attaches the closed `SequentialStartDecision` to the
existing completion seam: exactly `action=workflow_start` and the unchanged
`workflow-sequential-start@1` StartCommand. Only that exact format selects the
sequential adapter; Coding @1/@2 keep their existing validator and interpretation.
`CompletionBody.decision` advertises an `anyOf` with the unchanged Coding schema
first and the closed, fully inlined sequential schema second. The existing `if`
selector and `dict | None` transport stay unchanged; JSON Schema extras do not
perform runtime validation. The historical OpenAPI snapshot predates the Coding
schema extra and is retained without unrelated regeneration.

Fresh callbacks retain 404 → ownership classification → unsupported-owner 409 →
task-active ordering, then the existing manager/session/native-policy gates.
The exact sequential decision needs an actual executable team manager's `task`.
Before committing its callback, the route freshly checks the outside-live-home
venue marker and coherent current Allowed settings, definition/pins, bindings,
lower limits and source ancestry. Refusal is 409 `sequential_start_unavailable`
with zero callback/business writes. Malformed sequential decisions use 422
`sequential_start_invalid_decision`; wrong manager/source uses 409
`sequential_start_manager_result_required`. An adopted source accepts only its
original quartet and complete saved completion projection as read-only replay;
changed/fresh source callbacks refuse.

The consumer authenticates the actual INTEGER callback before another fresh
venue/read-only precheck and authority capture. Authority → teams → database
locks precede the sole admission writer. It revalidates the RetryClaim, actual
native invocation, current executable manager, noncancelled ordinary ancestry,
absence of chain/fanout/job wait and independent bindings. R1a treats thread
origin as metadata: eligible ordinary sources/ancestors may originate in a
thread; sequential-owned sources/ancestors still refuse. Only an actually
terminal root source gets the guarded original-thread tail; a parked source
has no tail, and a non-root source only wakes its parent. D1 original limits
are computed inside the writer from the exact pinned settings snapshot; native
allowances are never replenished or converted. Native v2 spend/claim/ack uses only existing uncommitted
APIs and rolls back with the unchanged U3b admission/activation graph.

The source must still be the same live, admitted and attempt-committed ordinary
or v2 invocation after positive `host_terminal`: `unsettled` is False, its journal
phase is `result_processing`, and its bounded native terminal observation records
`success` with no cleanup error. Pause generation, pre-step count and brief digest
must still match, with no execution uncertainty or recovery deadline. Running
before host terminal, unknown, passthrough, non-quiescent, survivor, cleanup-failed,
missing-observation, foreign/stale-owner, paused/cancelled and continuation-envelope
states refuse before graph, native-action or journal writes. This admission check
does not supply the separate original source-outer settlement proof.

The terminal observation is a bounded JSON projection, not the stored receipt.
Linux cleanup observations retain scalar safety facts, member counts, counts for
all five process-check result classes, an explicit `summarized=true`, and SHA-256
of the complete canonical observation (sorted keys, compact separators, ASCII JSON,
no non-finite numbers). Individual identities and paths remain in the full model.
Nonempty sample-gap, enforcement-event and survivor collections carry explicit
count/digest summaries; `survivors == []` remains true only for an actually empty
collection. The existing 16,384-byte native metadata ceiling is unchanged.
Encoding errors clear any previous attempt's observation to `None` and are logged.
They cannot interrupt failed-cleanup handling, reservation terminal settlement or
the journal phase write: those use the actual full receipt. Original engine-2
visit terminal evidence commits before capture, diagnostic encoding or journal
phase writes. It authenticates the live original request/attempt/handle and
selected visit by key, and encodes only the five stored receipt fields. Its
transaction reads no source status, ancestors, definition, history or journal;
it retains the native task/progress projections and original evidence bytes.
The source-outer predicate reads a separate small capture taken before encoding:
the current request/attempt, terminal reason, cleanup-error presence and five
receipt fields (backend, terminal reason, cleanup status, quiescence and survivor
emptiness). A diagnostic failure alone therefore cannot prevent positive
proof for a clean actual receipt. Unsafe or missing receipts still provide no
positive proof, and both captures clear any previous attempt first. Retained
engine-1 and cancellation evidence keep their diagnostic requirements. Cleanup
recovery's full-model inspection and earlier lost proofs remain unchanged.

A terminal-proof write failure still runs the current receipt capture, native
failed-cleanup handling, move-reservation terminal step, journal phase, tracker
clear and root worktree batch exactly once. The original proof exception reaches
the host even if a later tail step raises; the host retains its failed-cleanup
handling, including for `BaseException`. This error is not a contained business
refusal, and cannot authorize a positive outer proof. An unobserved (`None`)
outcome clears both captures. Outer settlement returns quietly without writing
when the run is Held, Finished or cancelled, or the visit is no longer the active
selected running visit, including prelaunch Held refusals. Active visits retain
strict native task/principal/session and original terminal-proof identity checks;
an exact repeated settlement keeps the first proof bytes.

After the original proofs commit, engine-2 settlement contains only typed
refusals certified by the business transaction owner after rollback, before any
Stop publication. This applies to source fencing, finish/accept, source release
validation and the original continuation tail. The cause vocabulary is owned by
`runtime/workflows/sequential_refusals.py`: `root_journal_exhausted`,
`call_budget_exhausted`, `call_deadline_exceeded`, `native_obligation_unsettled`,
`history_allowance_exhausted`, `history_invalid`, `authority_unavailable`.
Meter causes use typed causal attribution, including the journal's existing
charged bytes; history damage is distinct from exhaustion. The proof-seam and
sweep diagnostics emit a closed cause and integer journal charge, never exception
text. Unlisted exceptions report `unclassified` and gain no containment authority.
A contained refusal keeps both proofs and this original session's clean close;
it cannot accept, finish, launch or clear somebody else's native obligation.
Database failures without typed meter attribution, unexpected errors and failures
at/after COMMIT, control delivery or owner sealing retain their prior handling.
The proof writer itself is always outside containment. Other refusal surfaces
now carry the same safe cause/count. Pure engine-2 family cancellation uses
selected downward paths plus reached run families, preserving point-stop and
terminal dependency refusals. A selected visit expands its carrier and sibling
visits without stamping the shared source or other runs; a selected wait-set
source includes all its batches. Full selected native rows feed original-owner
capture; selected-task lookups replace global live-invocation scans.
Selected native callback metadata, including older source results, still
validates through its existing discriminator and saved-Start recognition.
Planning is read-only under its original savepoint and schema/change guards.
Status-conditional native stamps check row counts. Each run's fence owns a fresh
post-lock deadline outside the task walk. Every fence precedes the request's
stamps and owners in the same transaction; Stop is published after COMMIT.
Retained, engine-1 and old-layout families keep the existing path, selected
before mutation, with no error-triggered fallback. Unrelated whole-family damage
is no longer certified by a pure engine-2 cancel, and several run fences may
hold the writer beyond five seconds total. The run cap, native journals and
run replay of the source's history remain unchanged until their later PRs.
Member-only capture uses the same lookup for exactly its carrier and visits;
source, sibling runs and ordinary descendants remain outside that native set.
A state/selection/observation change is not damaged history: only explicitly
classified SequentialRefusal codes gain containment. A cancelled run's committed
finish invokes the continuation in original-settlement mode, including other
already-fenced runs. Outside original settlement, a refused source fence escapes
after that drain; Pause retains its pending release marker instead of treating
the refusal as absent publication work.

For an authenticated closed visit whose source is terminal and whose run has no
cancel fence yet, the sweep reports `waiting for source fence` and enters no
acceptance path. A certified refusal of a terminal-source fence still allows the
same wake to drain that source's already-fenced runs from their original proofs.
Unfenced members stay unfinished; no source wake or new acceptance follows that
refusal. Unexpected and post-commit fence failures retain their handling.

Non-success original executions (failed, timed out or killed executor results)
use the same original terminal/outer proof path. Failure observation reads the
engine-2 selection by key. For a committed attempt with safe outer cleanup,
`settle_failure` authenticates its stored terminal proof before any definition
read and lets the original native close/release and outer writer run. A missing
or foreign terminal proof grants no fast path; prelaunch uncertainty keeps its
original unknown disposition and creates no successful session or visit proof.
Retained engine-1 failure handling and no-launch dispositions remain unchanged.

Run and visit identities retain their deterministic hashes. Newly created
carriers, first visits and later visits use ordinary `TASK-NNN` counter IDs from
`Database.next_task_id`, allocated under the same lock and `BEGIN IMMEDIATE`
transaction that inserts task/visit/run/outbox rows. Batch starts assign distinct
consecutive numbers before their atomic insert; ordinary task insert factories
also allocate after acquiring the SQLite writer, including across connections.
Existing visit-ID primary keys, run/ordinal and predecessor-event uniqueness,
start-operation keys and replay checks prevent duplicate allocation. Persisted
`TASK-SEQ-<64 lowercase hex>` and `TASK-SEQ-seq-(carrier|first-task|visit)-<64 lowercase hex>`
identities remain valid without migration. Readers and links use stored task IDs.
The single business COMMIT
parks the original source by changing only `block_kind=delegated`,
`note=sequential-owned:<run_id>` and aware `updated_at`; its status, principal,
SID, result, step and revision remain. Carrier/visit have no invented SID/result.
Initial exact admission replay returns original IDs; conflict or later lifecycle
admission replay holds.

Native task scratch accepts ordinary counter IDs and both exact legacy
`TASK-SEQ-` forms in addition to its existing task-ID grammar. If scratch preparation
refuses a sequential held task, the native launch seam records the existing
`task_scratch_containment_failed` audit and returns its failed `ExecutorResult`
without a generic task-note write. The sequential task row and its mutation
guard remain unchanged; this reporting supplies no retry or cleanup authority.

This unit publishes no queue item and has no source-outer producer. The admitted
first visit remains ineligible: `queue_admission_allowed` stays false without the
positive original null-visit source-outer evidence. U3e-1b-ii owns that separate
producer and manager skill instructions. Existing U3e-1a cancellation, U3e-2
caller return, default Disabled admission, repository/mixed U5 successful-output hold,
Pause backout remains controlling. The stale-settings continuation limit is
historical and superseded by [U9 Option A](../../specs/2026-11-12-sequential-coding-u9.md#mounted-atomic-boundary-and-pin-compatibility-repair-task-15624):
admission replay, lifecycle and the cancel fence retain admitted original Allowed
pins after newer Allowed or Disabled settings; fresh selection and engine
prepare-admission still require latest Allowed settings. Marker removal refuses
the next noncatalog fixture fresh start; it grants no continuation/activation
authority over public Coding.
Structural fixtures and static lint are not genuine callback/host/launch,
restart, cancellation, return or two-template acceptance. V3/V3-0b/U5 remainder remain
UNVERIFIED; no live install/settings/admission/deploy/restart is authorized.

### Complete-reader recognition and native carrier preflight

The complete same-snapshot reader recognizes the entire closed sequential
callback in `task_results.decision_json`. In `workflow_coding_schema.py`,
`_read_retained_coding` passes its already validated sequential inventory and
original retained budget into `_refuse_coding_metadata`; its specialized type
masks follow canonical column names in the selected projection. The same generic reader excludes recognized sequential sources
from old Coding callbacks/runs/owners and retains a separate local proof inventory.
Its native completion-audit acquisition recognizes a strict,
duplicate-free full report matching exactly one such original result and its
actual task/agent, including any existing INTEGER-result/SID attribution. Native
self-evaluation and every non-decision member retain their residual marker checks.
Matched audits still pass full typed row equality; failed matches remain for the
original discriminator and its first refusal, with all charges retained on the
same budget. There is no general audit-location exemption or synthesized audit
field. Coding returned-only discovery composes `read_org_layout` on its original
connection/budget with the original legacy fallback, before selecting any returns;
notification ownership, routing and queues are unchanged. Successful recognition
continues through unchanged validators: independent corruption reports its own
first owning validator. There is no suppressed-refusal receipt or enclosing-reader
exception, and this additional readability supplies no admission or authority.

The command must match exactly one complete definition pin and historical
settings generation/digest/bindings in that snapshot; a referenced run must
match its actual INTEGER result and original command bytes. Recognition exempts
only outer `action=workflow_start` and the matched
`workflow.definition.identity=release/happyranch/coding`. Every other member,
including the native self-evaluation carrier, keeps the original reserved-value
scan. Other locations, forged context, malformed/duplicate envelopes and mixed
markers remain refused. Pending callback readability supplies no admission or
current authority. Genuine Coding @1/@2 keep their original parsers.

Before native carrier validation, the pure helper walks the unchanged native
models' declared closed field annotations. Each visited schema/value node
prepays 512 bytes, each model object another 4096 bytes, on the original budget.
Wrong-shaped list members refuse before native model construction; valid lists
are charged element by element without a new cardinality limit. The strict
parse reserves `20N + 4096K + 768(T+1) + 1024` per actual parse (raw length N,
opening containers K, lexical tokens T); original canonical comparisons reserve
`12N + 4096` and each examined definition 4096 bytes. Failed work remains spent;
there is no replacement allowance, refund or cross-call cache. These accounting
terms do not certify hard RSS or wall time.

Finite structural acceptance covers the pinned 16/3/2 run limits and 15000
ordinary tasks. Scope A uses the ROOT exception: at most 4608 rows, invariant
within each layout (I4198/J4492); its schema-row headroom is 3994/I and 3700/J,
and schema growth consumes that allowance. A non-row dimensions and every other
individual scope retain their 50% thresholds; native caps and units are
unchanged. Instrumented elapsed is report-only. Uninstrumented timing uses
warm-up plus five samples; relative comparisons apply only to outcome-matched
pairs, with matched ordinary controls for newly readable sequential subjects.
Authentic native-v2 spend/claim/ack plus graph rollback and genuine host/outer
settlement remain UNVERIFIED; labelled fixtures do not close those gaps.


## U3e-1b-ii source outer producer (ROOT TASK-14640)

A genuine executable team manager may use its own final completion decision `workflow_start` with the unchanged `workflow-sequential-start@1` StartCommand, exact pins, stable key and actual remaining limits. Unavailable venue is a refusal, never setup authority. R1a permits otherwise eligible ordinary sources with thread-originated ancestry; genuine task-session authority and the existing manager, same-team, bounded ancestry and ownership guards remain required. Direct thread invocations still refuse.

Admission alone cannot publish the first visit. After the original native invocation settles, the source producer reselects the retained source/run/current first visit and actual completed INTEGER result, authenticates the saved command and checks cancellation inside the existing evidence writer. It uses the existing null-visit outer identity and exact source callback identity. One positive evidence COMMIT precedes the existing notify_queued port; exact replay is a no-op and conflicts roll back. Carrier and source gain no result/SID. Existing visit settlement is unchanged; report-completion remains FINAL.

That paragraph describes retained engine-1 sources. Engine-2 wait-set sources
commit their original result's indexed source-outer batch independently, using
keyed ownership/result/membership checks and the small native terminal capture.
The source fence and full source validation follow in separate transactions;
their refusal delays publication while retaining the proofs. Terminal
failed/cancelled/superseded sources record no row. Existing permanent negatives
and exact evidence bytes/keys are preserved; no later owner rebuilds a lost proof.


## U3f document-only task evidence and disclosure

For an all-document immutable definition, U3f derives sorted producer/current-
consumer recipients from definition data and maps them through the original
fixed bindings under fresh current authority. Before rendering, exact selected
refs, native provenance, stored recipients and content hashes must match and be
addressed to the actual selected principal. Native summaries keep their existing
audience; this is no private-custody promise or repository entitlement.

Only settled original produced documents (null verdict) and APPROVE document
reviews (matching verdict, canonical JSON object and selected document subject)
receive their registered typed checks. Reviewers differ from every selected
DOCUMENT producer; a prior contextual review may share the reviewer principal.
Nonempty capability_claims remain held. Repository/mixed graphs stayed held
at U3f delivery; the U4b3 exception below attaches Coding declaration output. Current
authority vetoes without changing deterministic original witness bytes.
Document start context is charged. U4b3 adds the same charged binding context
for code-change composition; other unsupported contracts retain the original
lazy start parse at fresh NextEdge successor selection.

Original callback replay remains read-only. Original c/c+1 transition/return,
purpose-separated keys, prior-CAS replay, no incomplete-pair repair and
post-COMMIT publication remain unchanged. A new sequential refusal preserves
prior native/terminal/outer commits and emits no newly accepted output. No new
callback route, completion DTO, skill staging command or native identity exists.
The bundled skill adds one document paragraph; the carrier stays unchanged.

The [current U3f contract](reusable-workflows.md#u3f--u5a-document-witnesses-and-addressed-delivery)
and [source record](../../specs/2026-11-09-sequential-document-witness-u3f.md)
cover per-scope SB-5 and the separate open F-U3f-ENTRY, F-U3f-AUTH and
F-U3f-MOVE follow-ups.
Under R-U3f-SB5-2, node_instruction starts its original reader budget before
fresh capture, charges four snapshot JSON decodes/token walks and captured
profile-mirror/digest-map work, and carries the same allowance/deadline through
admission_writer, `_entry` and document/non-document rendering. Protected capture
configuration parsing remains uncharged (F-U3f-AUTH, owner ROOT
engineering_manager), an existing shared-dispatcher class rather than accounting
PASS. PR-3a removes the non-thread team-move guard, including node_instruction
and sequential_engine admission calls. The earlier R-U3f-SB5-3/F-U3f-MOVE
checkpoint records historical uncharged parsing. PR-3b removes the scoped
thread/coordinator readers while Founder settlement,
delivery-release permission, R1 retry and nightly-sweeper readers remain reserved.
U3f C1 used document-only digest deferral; U4b3 extends it only to
code-change composition: terminal/outer serialization occurs only
in the document or supported code-change branch, each prepaid at `48 * 16384 + 512` bytes and one step
on the original budget. Unsupported non-code hold/foreign-result scopes retain zero such
serializations; supported code-change scopes prepay the same proof copies. No duplicate configuration acquisition is added;
any NEW uncharged work outside the three disclosed classes requires STOP to ROOT.
Structural SEEDS are not genuine
callbacks or M1/V3 behavior; Coding/U4/U5 remainder/native recovery remain held.


## U4b1 sequential post-settlement refusal overlay

After genuine callback/native terminal settlement and positive outer evidence
COMMIT, the sequential owner catches only its finite typed business advance
refusals after rollback. An independent non-authorizing native DB writer checks
the original task/principal/SID/INTEGER, successful terminal/positive outer,
callback identity and unchanged CAS/last-event before atomically appending a
closed hold observation and marking visit/run Held. Cancellation or a settled
competing transition wins. Held preserves accepted-result NULL and the entire
event prefix, with no output, successor, return, retry or additional outbox.

The complete and selected readers authenticate cause, original identities,
proof digests and selecting event before recognizing this overlay. Exact outer
redelivery acknowledges saved IDs/cause without fresh access or advancement.
Unknown/mismatched/conflicting observations and failed persistence still error;
no false durable Held is returned. The cause records accountable-manager next
owner and no-automatic-retry/resume-unavailable limitation.

The coding tail observer still precedes the sequential one in unchanged
`task_pause.settle_live`; `run_step` retains its original finally/real-error
aggregation. Callback validation, document composition/limits/witnesses and
agent-facing instructions remain unchanged. See the
[finite causes and U4 status](reusable-workflows.md#u4b1-post-settlement-business-held-thr336--root-task-15144).
Scratch retained-snapshot diagnostics are not native/V3 acceptance; genuine
concurrency and Pause-tail execution remain NOT RUN.


## U4b2 pre-edit subject binding

The selected code-change node's trusted supplement is resolve-only until one
successful U4a receipt commits to the run-level preflight slot. An explicit
internal worker-thread bind observes the exact current SHA1 clone outside its
transaction, then revalidates actual live task/principal/SID, current authority,
configuration and selected run pins in the short writer. It returns the original
receipt only after successful COMMIT; rollback releases no editing phase.
Correction visits inherit the original subject, never a latest repository.
This is the repository/base/scope boundary, not the removed four-role duty check.

The bounded closed subject reader and both complete/selected readers validate
original issuer/native identity, canonical bytes/digest and pins. All native
provenance columns remain NULL before and after later genuine results; no fake
INTEGER, task or session is allocated. Different target/origin/base or expanded
scope, and unsupported preflight, use a distinct non-authorizing repository-Held
observation with finite cause and accountable-manager new-run action. Exact
replay preserves original bytes/IDs; no automatic retry/resume/output/successor
or event-prefix rewrite follows. Cancellation is the only later lifecycle event.

The authenticated original live task/principal/SID may still commit its canonical
negative `BLOCK` callback under current authority, with empty content/claims and causal
findings. Success-shaped callbacks and foreign sessions refuse; exact full-payload
replay retains the one original INTEGER result. Original safe terminal/positive outer
settlement drains without sequential acceptance: run/visit stay Held, accepted result
stays NULL, and no output, successor, editing release, resume or retry follows. Native
completed/failed status is retained; a blocked callback keeps its blocked
result/classification and closes the native task as failed after safe terminal proof.
Cancellation wins over fresh callbacks/settlement; an already committed callback may
only replay unchanged. The immutable subject, hold bytes/cause and event prefix are
preserved.

The repository-Held callback drain preserves callback/terminal/outer ordering.
No native preparation, execution enforcement or public transport changes. U7 owns
the unavailable adapter; U4b3 below attaches successful code-change
declarations/current-authority disclosure. U5 retains review/QA capability and merge. Disposable synthetic-native
scratch diagnostics are not full native first-edit/callback/correction/V3 proof.
Details: [U4b2 subject contract](../../specs/2026-11-11-sequential-coding-u4.md).


## U4b3 current-authority publication and addressed disclosure

Founder THR-336 msg131 ACCESS-1 (PRD v1.0.4 update tracked in THR-351) controls
prior access-observer wording. Agents share one OS user and one gh credential;
per-agent effective repository access is not independently observable by the
runtime. Daemon checks current eligible/active fixed principals and unchanged
U4b2 subject only, without GitHub/network I/O/fetch, credentials or permission
changes. Original local clone metadata preflight and native settlement stay
unchanged. Selected reviewers/QA prove access through their own exact-head fetch;
manager expected-head non-admin guarded merge remains U5. Failed operation ->
BLOCK -> Held, distinguishing denied from unverified.

Post-outer code-change composition now validates the closed bounded declaration
and current epoch against the original subject, genuine native result and
terminal/outer proofs. Claims never authorize checks. Malformed declaration,
subject/epoch mismatch or authority loss rolls back and uses the U4b1 finite
Held writer with zero output/check/successor publication; failed COMMIT grants
nothing. At every downstream Coding node_instruction, fresh owned authority and
original addressed selected refs/recipients are checked before returning bytes.
Positively unavailable/ineligible binding is denied; inability to establish
current authority is unverified. Both block disclosure without editing bindings,
recipient set or selection. This slice does not produce/disclose U5 outputs.
Document behavior and 1 MiB document / 49152-byte JSON limits are preserved.

See the [U4b3 declaration and evidence contract](reusable-workflows.md#u4b3-coding-composition-and-access-1-thr-336-msg131).
Disposable synthetic diagnostics are not genuine native/provider/V3 acceptance.
No public start, U7 transport, live install/configuration or action is enabled.


## U6a mixed task history, without cancellation attachment

The explicit complete/selected mixed-history interfaces close native parent/child
and workflow-member dependencies through terminal tasks under the original D2
allowance. They retain exact task values and INTEGER result identities, without
interpreting callback content, native ownership or current authority. They are
inert history readers; their inventory is not a cancellation write set. The
existing ordinary-ancestor mixed refusal and direct selected-run cancellation
remain unchanged. U6b owns mixed cascade/audit/CAS/native-tail integration, and
U5b2b2/U7 remain separate. [U6 source contract](../../specs/2026-11-11-sequential-coding-u6.md).


## U6b1 producer interface; Founder attachment still U6b2

The unmounted `sequential_mixed_cancel.cancel_mixed` can atomically cancel a
normal live ordinary/new-sequential write set after complete mixed-history
validation. Terminal dependency rows are retained; live retained document or old
Coding work refuses. Ordinary point stops still refuse sequential/Coding-dependent
ancestors. It neither replaces nor changes the existing task-cancel route.
U6b2 still owns live retained-family writer composition, cross-family overlay
closure, Founder route attachment and native-tail consumption. See the
[precise U6 split](../../specs/2026-11-11-sequential-coding-u6.md).


## U6b2a one-owner interface; mixed route remains unavailable

The unmounted original-owner native-tail disposition reader validates complete
mixed history and actual native observations for ONE original source/visit.
It allocates no task/result/event/control and clears no ownership. A qualified
owner cannot establish whole-root clearance. The existing Founder route still
uses direct `cancel_selected`, `guard_ordinary_ancestor` and the original old
Coding/ordinary/document owners; nobody newly reaches U6b1 `cancel_mixed`.
U6b2b must compose live retained-family writers/cross-family overlays, aggregate
all original owners and attach the complete route/native tail. Hidden live work
and coding-dependent ordinary point stops still refuse. See the
[U6 remainder](../../specs/2026-11-11-sequential-coding-u6.md).


## U6b2b existing Founder-route composition (TASK-15349)

Superseding the earlier unmounted U6 statuses, `cancel_task` routes fresh
sequential stops and ordinary/Coding ancestors with sequential descendants to
`cancel_mixed`. Exact cancelled selected replay and ordinary-only/document-only
paths retain their original owners. One outer writer reuses native family
commands/events and sole live task overlays, validates complete target history,
then returns opaque Stop controls for delivery outside locks after COMMIT.
Hidden live work and family-dependent ordinary point stops still refuse.
Original committed callbacks only drain unchanged. There is no new endpoint or
Retry/Resume/Reassign/cleanup transport. The original root captures go through
all-original-owner qualification, never one-owner clearance; ordinary/document
positive-proof unavailability stays UNSETTLED as specified by manager Option B.
See the [current U6 contract](../../specs/2026-11-11-sequential-coding-u6.md#u6b2b-mounted-composition-task-15349).


## U7d ordinary sequential-start completion (TASK-15578)

The unchanged sequential StartCommand is consumed only through its executable
team manager's own ordinary `workflow_start` completion. Sequential intake now
requires the CLI label with no browser Origin, and under the original binding
lease compares supplied identities to the actual tracker org/task/principal/SID,
rejects recovery and requires completed status without a job wait. The label is
not a credential. The existing venue/settings/pin/ancestry precheck precedes
result insertion. The existing result consumer derives the positive INTEGER
from the committed native PK/full report and authenticates the original native
invocation before atomic native-action/graph/source parking. Pending replay after
tracker clear also selects the saved sequential decision and compares the full native payload, including when the incoming action changes.
Exact full replay keeps original bytes/IDs; changed body/key reuse refuses and
transport loss never authorizes reissue. Cancellation, original limits and positive original host/outer
settlement before first-visit release remain with their unchanged owners.

At the historical U7d checkpoint, public live fresh start was OFF behind the
disposable-venue guard. U9 now mounts reviewed-v2 public Coding selection and
old fresh @1/@2 refusal atomically. Fresh Coding requires latest Allowed NEW
settings, compatible storage, mounted native runtime and current authority;
`check_venue_start` remains only for noncatalog V3 fixtures. A missing marker
supplies no authority and a marker cannot bypass Coding selection. There is no
flag shortcut or historical engine fallback. Admitted old @1/@2, original return and
source/thread association, U7a/U7b/U7c, Pause/U6 and LOCAL Final/receipt uncertainty
are unchanged. R1a permits thread-origin metadata on eligible ordinary task
ancestry and extends the complete-reader-authorized return owner with the
ordinary terminal thread tail. Root/revisit-root terminals use the original
thread; non-root sources wake their parent only. Persisted source/status markers
under the DB lock suppress duplicate/concurrent cap/mint effects; restart retains
partial tails and refuses unreadable marker evidence. Composed-thread archive
admission still runs. This remains Start@1: one run, fixed assignments and old
source-terminal return semantics, with no chain replacement or R3–R7 behavior.
See [R1a return details](reusable-workflows.md#r1a-thread-originated-ordinary-sources-and-terminal-return).
No new route/schema/credential/permission/access observer or daemon network I/O.
See the [current U7 source and evidence limits](../../specs/2026-11-11-sequential-coding-u7.md#u7d-ordinary-source-completion-consumer-task-15578).


U4c supersedes the earlier unmounted repository adapter checkpoint only: see
[repository transport](../../specs/2026-11-12-sequential-coding-u4c.md).
The callback and native settlement contracts above remain unchanged.

## Workflow continuation terminality (S6a)

A completed start/control/wait callback is not dispatch-terminal evidence,
including the ordinary consumer's legacy JSON-in-`output_summary` representation
when `decision_json` is absent. Both readers use that same decision parser. The
same exclusion applies to `delegate`, `fanout` and its `parallel` alias: those
reports open more work, so a manager child stays behind its enclosing fanout or
chain barrier until its task row is terminal. A later genuine final `done`
retains the ordinary completion-status-lag fast path.
The shared reader serves parent chain/fanout release, delegated Pause eligibility
and child-wait projection. A wait-set initiator's unfinished owned runs/ordinary
dependencies also prevent early release; unavailable workflow evidence is
nonterminal and projects unavailable. Readers do not acknowledge, enqueue or
install storage. Absent workflow storage preserves ordinary THR-211 behavior,
including exact current-session ordinary final done before native finalization
and fingerprint-absence-only legacy fallback. Inbox readiness admits only its
addressed initiator, preserving unfinished ordinary joins. See the S6a section
of [reusable workflows](reusable-workflows.md) for internal decision wire fields
and the native callback transaction boundary.

Resume/discovery republishes a ready `seq_source_wait_set` through its continuation
owner after a wake was consumed during Pause. The actual queue coalesces repeated
discovery; unchanged Pause generation/current-ownership and TaskInvocation fences
control admission without changing the stored owner mark or consuming events.
Actual delivery or an already-pending coalesced item acknowledges that owner's
publication. Queue refusal, including a stopping queue, retains Resume release
intent; no-longer-ready initiators need no publication.

For an untagged wake after a native join, distinguish pending mail,
a drained control and a completed chain or fanout. Capture the current
purpose at take. A completed join has to match again before preparation,
at claim and at each refusal writer. Check the same manager revision,
session, decision, ordered members and authenticated reports under
roster-before-DB ownership. The shared refusal fingerprint survives
Pause and does not identify which purpose is due.

The first generic delivery can reach a consumer while a child, an inner
leg or the source itself is still retiring. Retain this take and its exact
producer references through positive journal close, move release and
native retirement. Recheck the original purpose before pricing. A native
failure, failed verdict gate or rolled-back advance preserves the original
manager handoff. A fanout retains the ordered outcomes, including a
manager child's decision, passive carrier outcome and any cancelled or
superseded members. The claim records one `fanout_join` and clears that
membership in the same transaction. These outcomes alone grant no retry.

For a failed child manager, match the bound session to its own start
and same-agent end. A completed non-root escalation or refused supersede
needs its exact report, applied decision and corresponding failure note.
A structured decision takes precedence. On a legacy binding with a NULL
decision column, require an unambiguous JSON object in the summary that
validates as a native next step, including every supersession attestation.
Compare the full normalized decision to the final applied step. A fallback
escalation can produce the same reason and still lacks that evidence.
After the parent's first debit, startup can close the failed manager's
escalation attempt. Discovery distinguishes the later `owner_lost`
stage and `cancelled` receipt from the attributed POST by matching the
attempt, binding, result and audit order. The parent remains ineligible
for paid repair. The receipt grants no delivery or admission.
An executor failure without POST needs the current failure and an interval
free of a result, completion report, applied decision or recovery for that
turn. Rebuild an earlier join with the latest result by ID for each
child across its sessions. Check the earlier POST in its own interval.
A delegation at confidence 63 still supplies 63 after a later failure
without POST if no newer result exists. Preserve a reported zero and
its verdict. Use 80 only on absence. Compare the complete ordered
markdown with the saved join.

A rejected decision can leave a newer system result at zero with an
empty session ID. Pair it in task order with the bound report, the
original action and the same-step feedback audit. Require the exact
row shape and rejection reason. Only the unowned control or wait
rejection can write feedback before an original step is recorded.
Check each attachment correction against its accepted and feedback
IDs, session, error, timestamps and opportunity. Plain rejections
spend no attachment opportunity. Check late direct feedback against
the trigger and winning clear. A passive carrier writes no such result.

Check each rejected proposal against the evidence available in its own
interval. The retry check tests existence, then status, then agent identity.
An ID missing at lookup can belong to a later delegate even after the
parent delegates again. Assign the full indexed child population to
the applied decisions before reconstructing the saved join. Bound each
child's audits by the decision and next start or feedback. Bound its
results independently by the parent's POST and next POST or system row.

A rejected retry commits a delegate step and matching feedback at the
same step number with zero new children. The next turn starts pending.
A cancellation before launch needs the matching control and no launch
evidence. A verdict mismatch can clear a chain even with a planned tail.
Check the terminal report and reviewer policy. For an actual advance,
verify the origin, trigger, successor, prior-leg context and next report
in order. When the verdict matches but no successor was inserted, verify
the entire closed prefix, its delegated verdict, the absence of a further
link or member and the next manager claim. A lost attachment and an
insert rollback can leave the same records. Only the live writer can
distinguish them. A lost race cannot clear. Earlier wakes never fund
another turn.
An initial attribute refusal also leaves the parent pending with no
child. An advance refused after validation has a completed trigger.
Match the same-step audit and the next system result to that actual
prefix. A failed last worker can instead leave a self-block report
without jobs or a session end without a report. Require the exact
failure disposition after any earlier worker waits. Neither failure
authorizes a successor.

A worker can also fail before its first launch. Keep all ordered
refusal receipts and verify retirement, including when no invocation
was published. No turn or result belongs to that failure. A recovery has an
origin and a recovery session on one turn. Completion writes two reports
for one accepted result. A blocked recovery writes one report and settles
with the park. Each subsequent ordinary launch starts a new turn. Match
its preclaim snapshot to the parked session, count and serialized jobs.
A refusal before a recovery claim retains that launch and its usage.
Earlier wait results remain valid. The refusal has no result or claim. Bound each disposition by its own allocation
and the next manager start or feedback.

A fanout can be rejected at its first invalid child or commit a batch.
For each committed batch bind the ordered slots to one spawn and one
join on the same parent before its next start. The carrier is a
direct slot. Its first leg is inserted with that batch and belongs only
to that carrier. Carry insertion evidence back through earlier proposals
and nested feedback. Exclude only the appropriate direct rows when
checking failed siblings and outgoing retry edges. A late first start
cannot date the insertion. Keep separate
joins when a child manager dispatches between two rejections.

For each insertion, exclude its batch and later insertions from both retry
queries. Earlier sibling edges remain visible regardless of their target.
A passive carrier already existed at spawn even if it never started.
Preserve the first invalid leg in fanout order.

The rejecting manager could not have observed itself failed. Another
task can save a result and exit unsuccessfully before consumption.
Check all results of that task, the exact session spanning feedback
and any applicable policy binding. An admitted delegation can remain
unapplied even with a verdict. A non-NULL decision column must decode
and takes precedence over the summary. Only SQL NULL permits a legacy
summary containing a single valid decision object with unique keys.
A malformed proposal or competing application blocks the return. It supplies no child, settlement or retry authority. A foreign
result cannot count as absence. An end alone does not date the failure write. An earlier
failed leaf needs independent post-failure evidence such as a matching
rejected review before lookup with no POST.
For initial attribute rejection, group reserved spellings by definition
and check the ordered errors at one possible cut across all versions.
Successful admissions still require the original validated definitions.
For successive failed advances, prove each allocation through its own
trigger and clear. The parent posts one intervening delegation with no
feedback row. Its worker may park and resume before completing. Match
every worker wait and the final report inside that allocation. Compare
each wait verdict with its own completion audit. A job wait preserves
the chain pointer through resume. Only the final report can resolve the
expectation. Require retirement before excluding the child from an earlier allocation.
An extra child or an unexplained successor blocks the return.

A team manager assigned as a worker keeps the actor's launch binding
and the worker's execution purpose. Match the session to its static
binding, legacy release and selector, or active v2 binding and admitted
attempt. The reserved assessment conveys no decision authority.
The manager has no delegated review of its own work. Keep the review
check for other workers. With a planned successor, a legacy report can
reach insertion and rollback. A v2 assessment alone leaves no action
for the chain reader and wakes the parent before insertion. A stored
clear cannot distinguish these causes or reconstruct an earlier verdict.

A preceding blocked job report uses one result and no decision, system
feedback or correction opportunity. For each wait match the session,
report, reserved evaluation and admission where bound, park, terminal
jobs and, on a successful resume, the receipt and following start.
Two capacity refusals can precede that start. At the refusal limit a
winning failure leaves the last park unmatched, with its original
session and job list. Check each debit against the blocked owner and
verify the terminal outcome. A request to wake the parent can precede
release of the worker. Require both registrations to retire before
admission. Check every interval even
when [the claim cleared both wait fields](../../specs/2026-05-28-task-blocked-by-job-design.md).
An older retained list must match the writer's exact JSON for the
sorted, distinct IDs of the final wait. An earlier terminal notification
can reach dispatch after another take has resumed that wait. Its job
must belong to a verified current or earlier wait of this owner. Only
the current wait supplies IDs and outcomes to the claim and input.
Check for active jobs separately,
including jobs outside the last list.

The zero remains on display whether a new session fails without a
POST or the pending correction is cancelled before another start.
Cancellation retains the preceding session and its report. Prove the
terminal interval or control separately and require positive producer
retirement. Recheck the history in the current metered view at each
dependent action. Feedback grants no additional recovery.

For a pending chain leg, match cancellation to the newest allocation and
its control record. An inner cancellation fails the carrier and keeps
the leaf's cancelled status in its reason. A successful trigger can
instead lose its next leg to validation or an insert rollback. Both
leave the same admission failure after a winning clear. Check the exact
trigger and absence of a successor. A lost clear cannot wake the parent.

A non-null first expectation, including the empty string, creates a
chain even with no later legs. Its untagged take binds the sole member,
verdict or cancellation control, policy and payments. With neither an
expectation nor later legs, require a tagged return for the current worker.

A completed worker may still leave the chain without a usable terminal
report. Check the exact stored row with the terminal reader's rules.
A manager working as a worker can supply only a reserved assessment.
With a null decision column, the legacy summary can instead request
another delegation. Neither establishes chain success. Check the final
leaf, unchanged expectation, absence of an advance, the failed carrier
when present and the applicable review. Preserve the original wake.
A pure refusal still costs one debit but cannot buy this wake a retry.

For a silent failure, bind the start to the session, actor, purpose and
applicable policy, then check the ordered end and surviving result,
review, carrier and join copies. Only a start recording Codex permits
its exact current failure messages. Keep each historical diagnostic
check for older Codex sessions and other executors. A roster edit
cannot change a past launch. The end contains no session ID, status
code or provider reason. A consistent substitution across all copies
of a possible status cannot be detected from that end.

For retry feedback, distinguish a target still running at the action
from a worker whose rejected review already followed its end before
the action. An end alone cannot date the rejection. An independent
manager can fail after storing one unapplied proposal or with no POST.
Check the full row count before matching its session. The saved proposal
does not establish consumption, a review or a retry right.

In both selectors, a terminal child's current session start before the
decision proves earlier insertion. Without a start, identify the
allocating manager decision even when a control exists. For a fanout,
match the unique ordered spawn and every member to the one winning
join before the next manager start. Check cancellations, their refusal
prefixes, exhausted workers and passive pipeline outcomes separately.
Retain retirement evidence for the whole batch. A conflicting sibling
can invalidate the proof even if only one worker matches the new request.
Keep these children in prompt history without repeating a join. Exclude
workflow carriers by their own membership. Exhaust the metered parent
range and require unique membership. A delayed start, a task ID or the
delegate note cannot resolve a rival. Reconstruct retry selection against
the population before insertion in both retry queries. Revision accounting still counts the
earliest completed or failed direct child, including a workflow carrier.

A future attribute can validate at proposal time and fail on advance.
The direct manager keeps the authorizing decision and gains one feedback
step at the same number and one later empty-session result with the same
reason and zero confidence. Feedback replaces the delegate note. A passive
carrier records step-zero feedback and terminal failure together without a
result. Verify the complete advance prefix, trigger, winning clear and
absence of a successor in either case.

The failed validation rolls back before the clear. No validation version
survives. Seek the reserved key owners and contiguous immutable versions
for the proposal, preserving relative insertion order within that table.
Use configuration audits and witnessed value assignments to constrain
the order. Direct definition edits can lack a configuration audit.
Require one valid proposal and a later possible state between trigger
and clear producing the whole ordered error map, including correct paths,
reason order and valid omissions. Compare all persisted copies. An edit
between rollback and clear can have the same durable order as one just
before validation. Either complete outcome can be genuine. Never align
row IDs across tables or infer the instant from timestamps. Incomplete,
inconsistent or exhausted evidence withholds the handoff.

For a previously charged successful join, Resume can acknowledge an actual
put or a matching pending generic item. The unheld root writer compares
purpose, manager revision, authority, payment, release and generation
again. A changed manager can invalidate credit even in the same generation.
The writer retains the original queue observation through the debt update.
An intervening take, including a lost or failed dispatch, vetoes credit
even if another item has replaced it. Uncertain publication retains the
release intent. See the
[publication and retirement rules](runtime-lifecycle.md#sequential-closed-visit-rediscovery-u2-hardening).

For a plain ordinary return on that source, queue metadata binds the org
attachment, manager revision, step, session, result, committed child and
Pause and authority generations. A worker checks the current dispatch
before preparation. The native admission writer repeats the proof and
excludes only its own preparation from competing custody. A later, identical
delegation needs its own delivery. An ambiguous dispatch, a conflicting
audit row or exhausted validation budget prevents admission.

A nested manager retains its own session, step and wait set. Follow the
live same-team fanout path to the actual root for Pause, within the native
20-task ancestry bound. Validate the parent membership at each hop. A
changed path, cancelled or superseded ancestor, cycle or conflicting
control prevents use of that delivery. Finishing the nested task still
leaves the enclosing join to its original owner.

Match the original attribute map to the immutable initial values,
admission events, historical definitions and post-delegation set audits.
A first edit of a previously unset attribute can also have revision one,
even from the same actor. It needs its own edit event and audit. A later
clear leaves both the edit history and the original admission intact.
For each fanout member and advanced leg, check admission and each ordered
attachment link after the originating step or prior report and before
`fanout_spawned` or `chain_auto_advance`. A launch boundary or session
start must follow that announcement. The initial delegate has no such
announcement. Its first attempt bounds allocation, or the cancellation
itself when no attempt occurred. A pending leg can have refused attempts
before cancellation. Recheck the entire ordered prefix against its pending
owner, unique attempt identities, bounded counts and first cause. Require
independent retirement of both queue and attachment registrations, even
when preparation never installed an invocation pointer. The parent pays
only for its own attempts.

The child can complete through a consumed Codex recovery. Match its
original worker and recovery starts, ends, agent, exact accepted result,
ordinary and consumption audits and terminal settlement. Neither an
unattributed start nor acceptance alone suffices. A child that never
reached admission can also fail after three distinct bounded refusals.
Verify the native pending owner, ordered consecutive refusal records
after delegation, first cause and failure note, with no admission, launch,
result or unresolved custody. The manager receives the existing failure
context and decides what to do next. At selection and again at the
native writer, historical saturated counts require a complete 1, 2, 3
prefix with only distinct count-three refusals thereafter. The latest
three records alone cannot establish the child's history. Charge the
identity set and receipt tuples for the full history before allocation.
The admission and refusal writers instead seek this task in
`idx_audit_log_task_id` and return up to three matching payloads in
descending audit ID order. Post-commit capacity readback returns at most
one. Nonmatching actions on the task count toward rows examined and
consume no place in the result.

If Codex recovery selection refuses before claim, the original session
can own the failure. Require one ordered worker start, matching native
positive-launch boundary and same-agent end, consistent usage if present
and the exact native selection refusal on the failed child. Both readers
require the six fields written for a start, including zero count. A
refusal disposition on that row, an overlapping refusal or a refusal
reusing the launch identities invalidates the proof. The end
alone identifies neither a session nor a return code. A callback or
recovery claim retains its own path. A legacy deferred return without
selection proof cannot authorize a recovery launch. Request fresh parent
checks only after the converted owner closes and releases its move.
Uncertain original custody still blocks the return, including a settled
producer with an UNKNOWN entry.

For a retired v2 pointer the reader authenticates the closed receipts for
the current and earlier generations. A spending delegate must match the
settled session, spending result and applied decision. The ordinary child
must also be independently attributable to that step. A later delegate
requires a newer result from the current owner and session after the
lineage retired. A claimed decision without acknowledgement, interrupted
dispatch or conflicting history cannot authorize recovery.

An omitted v2 assessment requires absence of conflicting stage evidence
across the whole indexed action, including foreign columns and payloads.
In the current transaction the reader verifies the sealed org stage lookup,
then seeks invalid evidence, result, attempt, binding and all four combinations
of physical and payload task and agent with the payload session. Any hit
refuses. The state index also selects every unresolved ID in order. Each
requires a size check and a strict read by audit primary key in this view.
The reader never promotes or repairs a record. The flat decoder checks
duplicate members on small ASCII objects. Other inputs use the shared
strict decoder. Selection gives no credit to the admission writer.

Each fence still shares 8,192 candidates, 65,536 traversals, 64 MiB,
two million SQLite steps and five seconds with the remaining proof.
Unrelated certified misses require no payload reads. A large unresolved
set or another exhausted dimension can still prevent progress. The raw
attempt disjunction, omission marker, binding and dispatch proof remain
mandatory. See [stage storage](runtime-lifecycle.md#ordinary-result-stage-coverage).

Only active ordinary dependencies enter the bounded join observation; settled
historical children and structural workflow carriers never impose a lifetime
continuation/completion limit. Active-set overflow stays unavailable until it
settles. Native blocked/job waits, failed results and ordinary decisions do not
require a workflow receipt or consume pending events. Final ordinary done still
rechecks outstanding work under native admission. Event-session ordinary
delegate/fanout/parallel/then dispatch refuses under that same fence while a
native join is unfinished, rolling back the result and retaining its exact
chain/fanout bytes. With no unfinished join, ordinary dispatch is unchanged.


## S6b source cancellation and pending-event dispositions

The explicit human-only [never-launched business close](../../operations/sequential-never-launched-close.md)
is the narrow exception for a durably queued/null-SID cancelled visit with all
no-launch predicates satisfied. It releases computed run headroom and retains
all unknown journals and native-cleanup requirements; automatic tails are unchanged.

Founder cancellation of an @2 source or ordinary ancestor selects the existing
mixed owner and re-reads all wait-set memberships under its authority writer.
Every unfinished member is fenced; a one-run S4a control leaves siblings/source
alive. Failed/cancelled/superseded sources are fenced by existing settlement and
rediscovery hooks without revival or a replacement manager. Original failure
handling and ordinary-parent observation remain native-owned.

Dependency observations derive `initiator_terminal` or `unavailable` with an
`initiator_agent_unavailable` reason; immutable inbox/delivery rows are neither
rewritten nor acknowledged. An unavailable initiator cannot enter through the
ordinary empty-child barrier. Pause/Resume retain committed obligations,
original limits and native closure. See [S6b](reusable-workflows.md#s6b-source-cancellation-and-terminal-initiators-2)
for event, ownership, replay and private-verification boundaries.


PR2 chain joins (D14): `ChainState.current_child_id` is an optional native
JSON member, omitted when absent. Child creation and this pointer commit in
one transaction, including fan-out carrier chains and auto-advance; existing
CAS predicates compare the actual stored text. Every ordinary task insertion
under an active chain maintains main's newest ordinary child (created_at,
then rowid), and the explicit chain setter reconciles it too. Sequential
carriers do not replace that pointer. Pause/resume, cancellation, lineage and
verdict behavior remain unchanged. On the eligible pending layout a reader
proves the pointer by primary key, parent and non-carrier identity on every
use; damaged IDs refuse `initiator_dependency_missing`, without fallback.
Pre-version chains lacking the key retain main's historical query and its
history cost until rewritten or completed. Every classic-layout chain uses
that query. The previous version ignores the new key and drops it on its
next chain write; a subsequent new reader therefore uses the legacy fallback.
