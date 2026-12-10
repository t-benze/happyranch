# Teams and org administration contracts

The canonical [Create agent (a manager creates its team) Product build specification](../../product/prds/2026-11-26-team-and-agent-creation.md)
consolidates creation UX and acceptance under THR-402 seq5. Founder seq51 made
**Create agent** the single creation entry point: there is no separate Create
team action, and choosing the Manager role creates the manager and its new team
(same `new_team` manager enrollment). PR1901/PR1902 delivered
the original entry points and recovery. Founder seq16 requested a later design
handoff; seq33 then authorized the v1.1 build, delivered by
[PR1935](https://github.com/t-benze/happyranch/pull/1935) at reviewed/QA head
`d20ee84ddd40d05f0df4feed4d82aadfbcd75999`, merged as
`5ff2b76746720cfa864d04ef049c81caa25d9a72`. The PRD records held-result reopening,
canonical-detail completion/follow-on, executor blocking/read-only Retry, typed
not-sent reasons and the undelivered S4m authority-readiness design state.
Existing authority enforcement, A1–A10, Default, membership, naming and
endpoint-specific remote-configuration restrictions remain unchanged. Its scoped
web QA record is distinct from the older packaged A7 evidence; no new packaged,
installed/deployed or user-research proof follows. The historical May 30 design
and subsequent design proposals retain their provenance; the PRD identifies the
authorized implementation and remaining evidence limits.

## Founder creation API (THR-402)

Founder `POST /agents` retains worker enrollment into an existing `team` and
manager enrollment with a `new_team`. New team names must match
`^[a-z][a-z0-9_]{0,63}$`: 1–64 ASCII characters, lowercase letter first, then
lowercase letters, digits or underscores. Invalid names, including empty text,
return HTTP422 `detail={"code":"invalid_team_name","team":<submitted value>}`.
Case-insensitive `default` is reserved and returns HTTP409
`detail={"code":"team_reserved","team":<submitted value>}` before grammar or
duplicate checks. These checks precede membership and naming writes.
Duplicate new teams retain HTTP409 `team_exists`; unknown worker teams retain
HTTP404 `unknown_team`. Existing nonconforming team keys remain valid worker
destinations. This tightens NEW team input only; manager-session enrollment
retains its own-team worker authority and creates active agents directly.

After enrollment commits, workspace bootstrap failure returns HTTP500
`detail={"code":"agent_setup_incomplete","canonical_id":<id>,"team":<team>,"role":<role>,"agent_created":true,"recovery":"Repair setup with init-agent; do not enroll this name again."}`.
Agent definitions, membership and committed names remain retained; no rollback,
deletion or automatic re-creation follows. Raised clone/workspace/directory
errors are translated only around bootstrap, before the existing enrollment
audit. A false clone result retains its existing uncertainty disposition and
later bootstrap/audit call order, then returns the same incomplete signal.
Audit failures retain their original handling. Success receipts are unchanged.
Unrecognised errors, cancellation and transport loss still require unknown-result
handling; this signal does not establish absence for any other failure.

Focused synthetic ASGI/SQLite checks (no lifespan, listener, provider or live org):
`PYTHONPATH=$PWD uv run --frozen pytest scripts/test_founder_create_contract.py scripts/test_empty_default.py -v --tb=short`.
They cover new-name boundaries/refusals with unchanged files/claims, legacy worker
teams, retained enrollment after bootstrap failure, unchanged audit placement,
and ensure-default → worker enrollment on the same in-memory registry. They add
no CI trigger and do not invoke retired units or skipped general integration.

> Moved verbatim from the repository-root `AGENTS.md` on 2026-10-30. Sections keep
> their original relative order. Where a later section says it supersedes or
> extends an earlier one, the later section controls; sections marked
> "Historical" are retained evidence, not current instructions.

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

Dynamic `DaemonState.add_org` owns a strong attachment child before submission.
`OrgState.load`, selector initialization, dependency capture/validation and profile
publication run natively. The loop wires queue/session/host/thread references before
the native profile interval inserts the org into the original shared map. Profile
leases acquire/use/release on that same thread; no lease crosses an await.
A contended profile lease gives loop callers the existing
`profile_coordinator_busy` refusal immediately; native callers retain their
original bounded wait. The loop never sleeps behind the attachment worker.
A short state mutex protects membership capture/publication only, with no I/O,
DB/profile acquisition, worker join or await inside it. Profile and metrics reads
retain actual captured OrgStates. Ordinary request dependencies retain their
selected org. Thread/task/job event responses instead release the endpoint reader
before transport, retaining the original attachment only during synchronous DB
replay or job polling. EventBus registration, replay order, terminal handling and
cleanup use the original bus; idle bus waits and sends hold no DB reader. Later
reads atomically refuse a detached/replaced OrgState, including same-slug reuse.
Task attachment bytes and audit bodies are materialized before endpoint return;
the audit transport keeps its original deadline/identity fence without later SQL.
Detach/swap/close refuse retained readers and atomically fence new captures before
DB close. Shutdown fences insertion, joins attachment children and retains unknown
workers/loaded DBs/failed closes. Failed post-publication work never closes or
removes the published owner; fresh-org rollback preserves its skeleton.
Returned-coding rediscovery reuses its existing native owner: real task puts run
on the original loop before native exact acknowledgement/failure; original thread
notifications are joined through their actual loop puts. Both task and thread
put outcomes are registered before submission and checked before attachment
retirement. An uncertain task submission retains its SAME bounded reservation,
even if the generation publisher records/catches the submission error. A known
callback error is a retired put and retains its original failure meaning. Native
return or a cancelled bridge alone never retires a put; no automatic retry or
uncertainty clearance is added. Broken-org diagnostics clear
after successful attachment and notification completion. Startup/scheduler
business rules and final native execution admission stay unchanged. Source/static
evidence establishes no responsiveness/behavioral acceptance or filesystem bound.

- **Web Contract** — see the dedicated section below. Org-portability Slice A (THR-187) adds CLI-only `happyranch orgs portability-preflight <slug>` (read-only exhaustive root classification + quiescence) and founder-only `happyranch orgs reconcile-portability <slug> --from-file <abs.json>` (zombie reconciliation). No archive/export/import yet. Preflight refuses when **any** schedule is armed or firing and reports only existing controls as remedies (`happyranch todos pause|cancel` for armed; wait-for-terminal for firing; `happyranch cancel`/`jobs stop` for live work; `reconcile-portability` for a confirmed zombie). See `docs/agent-guides/features-and-invariants.md` (Org Portability) and `docs/agent-guides/orchestrator-contracts.md`.

Adapter removal translates only `ProfileCoordinatorError` from its coordinator
span to HTTP409 with `detail.code`. Unrelated exceptions keep their existing
handling; removal, audit and compensation stay with the native adapter-store owner.

PR-3b removes the unused move-only producer census and coordinator/store active
projection APIs. Shared native ownership and strict saved history readers remain;
source/static evidence supplies no cleanup clearance or behavioral acceptance.

## Founder-managed teams (THR296)

Task allocation/claim and final launch no longer consult the move hold. Shared C1
preparation and final Pause/host exclusion remain, including
causal task/workflow ownership and permanent-ID retry metadata. Preparation lives
through callback consumption and actual cleanup tails; unknown quiescence or
failed callback cleanup remains reserved. Binding/root Pause -> historical serialization gate -> DB
transaction -> terminal leaf; nested graph writers retain their native transactions without a move-hold check.
Terminal settlement uses DB only.
Shared preparation refusals propagate through the inner launch handler to the existing
pending-work owner without task failure, parent wake, followup or callback consumption.
Frozen schema validation remains separate from task admission. Direct 429 and
supervised passthrough retries preserve each returned uncertain attempt as a separate
Pause journal/reservation blocker; the next actual attempt keeps the original retry
budget, session and enqueue age and rechecks durable admission before FIFO/commit.
Provider return never proves containment. Durable Pause attribution remains through
workflow reconciliation and the actual outer cleanup batch. Its explicit disposition
distinguishes safe no-action/preservation from halted, unreaped, action/report failure
or unknown teardown; uncertainty retains the exact task/session owner and cleanup
facts, without changing the normal terminal result or expanding cleanup authority.
Retry attribution uses the existing entry id, task/agent/SID, owner identity,
fingerprint, generation and retry fields; the retained reservation adopts that
entry id only after journal COMMIT. The closed Pause journal format is unchanged.
Failed-tail diagnostics append to existing `cleanup.suffix_lines` within its
65536-byte UTF8 allowance, preserving earlier lines; excess new diagnostics are
explicitly truncated and logged. `execution_unknown` retains ownership independently
of diagnostic capacity. These lines are diagnostics, never quiescence proof or
permission to replay an unknown entry. A refused save retains failed ownership
and propagates unless an original exception is already unwinding; then that
original exception carries the settlement failure note and log. Every collected
outer-tail owner is visited even if another settlement fails.

The installed move layout no longer gates legacy task or draft claim/preparation.
Shared native producer-owner lookup remains for native ownership and cleanup. Manage-agent cannot transfer teams.
C2 now reserves trusted thread/participant/INTEGER invocation/SID ownership before
preparation, then composes final claims and launch with the short gate, DB and
host terminal ordering. All purposes and actual host/direct429, eviction and
bounded-nudge paths participate. The existing thread audit owner stores strict
bounded append-only attempt/deferral evidence; no schema or task-Pause format
changes. Unknown prior retries stay blockers after later clean outcomes.
Strictly validated clean settled deferred producers recheck the actual aborted
predecessor veto before republishing ownership. Unchanged blocked polls preserve
the original control and lifecycle without new rows; fresh initial/deferral,
genuine resumption and attempt evidence remain. Final admission validation still
checks fresh predecessor and abort races; R1 reservation retains its move refusal.
Each aborted-predecessor check shares one complete lifecycle decode and exact
final audit-row IDs within that mutation-free call, including attestation
matching. No result is cached across calls and no settlement/veto rule changes.
Reserved callback/settlement readers still require the captured actual running
owner under WAITING; they grant no new launch entitlement. The unused move-only
capture/drain entrypoints are removed. Queue dedup spans queued/in-flight work;
typed deferrals release
notification ownership, and complete durable runnable discovery/redelivery keeps
pending tokens/ranges/probe/catchup obligations intact. Native thread recovery
and raw reapers preserve held/C2-owned history. A pending receipt whose
producer settled without deferral or unknown cleanup and has no live owner
takes ordinary daemon_restart recovery; a shutdown cancellation after every
attempt settled quiescent records no failed_cleanup. Ordinary participant/session writes
no longer consult the move hold; native transaction and identity checks remain.
The unused move-only census/drain/post-release entrypoints are removed. Reserved
recovery, callback/settlement and delivery-release permission readers remain.
Behavior remains UNEXECUTED,
integration SKIPPED24342; no new product tests/fixtures or activation authority.
Native archive admission no longer checks the move-only participant-write hold.
Delivery discard, BOOTSTRAP reaping, status, participant resets, audits and the
archive system message retain their single DB-owned transaction. Native refusal
leaves obligations/history unchanged; transcript files/events follow COMMIT.
Authentic provider eviction audit and compare-and-clear of the attempted stale
SID commit before fallback phase selection/admission. Only the actual live
producer's durable launched/settled initial attempt can record that observation
under a winning hold. Its actual owner validation and reserved callback/settlement
checks remain; ordinary participant/session-write move guards are removed.
Watermarks, delivery ranges/tokens and runtime SID are retained;
unknown cleanup remains a blocker. Deferred re-entry cannot reuse the evicted SID.
These archive/eviction/re-entry behavioral observations remain UNEXECUTED.

Dream/wake/schedule/job creation, claims and final host/direct launch no longer
check the move hold. C3 still registers native source, permanent org/agent and
owning session before preparation, rechecks identity/claims and retains original
retry budgets/SID/enqueue age on safe deferral.
Pending work stays native; recurring schedule occurrences retain distinct
history. Existing queue/timer release seams deduplicate redelivery; reapers
preserve lifecycle-owned uncertainty. The unused move-only C3 causal census is removed. Native lifecycle and writer
history readers remain; terminal rows or missing trackers never prove cleanup. Native profile/workflow,
roster/name/settings/skill/policy/cleanup writers reserve affected IDs and
membership, keeping their original synchronization and journals without a move-hold
check. The nightly disk sweeper keeps its separate native move-hold gate.
Strict bounded version1 producer/writer audits append in existing audit_log;
earlier uncertainty survives later clean outcomes. No extra table, permission
or auth change. The online move/reset/publication service is removed;
Shared C3 admission and native writer ownership remain.
All behavior/migration/recovery remains UNEXECUTED; integration SKIPPED24342,
Python units RETIRED, no new cases/fixtures or activation/live-operation authority.

C3 schedule preparation/spec/execution uses the SAME pinned runtime SID;
provider resume identity remains separate. Native caught materialization,
integrity/package/repository failures retain sticky failed_cleanup after source
terminalization; normal return is not cleanup proof. Agent custom-skill identity
admission precedes reservations. Authority/profile sync/async intervals expose
the same native disposition to explicit pre-effect validators, including stale
rename/prompt revisions and roster/profile fallback paths. Naming refresh must
complete its finite native transaction; caught reconciliation/publication/clone
failures retain uncertainty even on a normal return. An unfenced interval or an
HTTP status never certifies absence of effects. Exact validation exceptions may
settle only after native rollback and terminal reconciliation finish. Scratch
cleanup uses no-follow lstat: only ENOENT establishes literal absence; surviving
entries (including dangling symlinks), inspection errors and prior uncertainty
remain blockers, with actual cleanup causes retained in logs/exception notes.
Cancellation, partial files/packages, failed rollback or uncertain compensation
stay unknown. Existing unknown history is immutable; no runtime path clears it.
The only exception is the explicit, Founder-authorized operator tool
`scripts/settle_native_writer.py` (daemon stopped, named writer IDs, non-sweep,
mandatory justification, dry run by default); see the runtime lifecycle
contract. Agent update refuses reserved agent-body headers during validation,
before the canonical write, so that refusal settles instead of leaving UNKNOWN.
Retry initialization explicitly freezes EMPTY as well as nonempty schedules;
missing legacy facts preserve history but cannot grant new retries or automatic
ambiguous reentry. These are source corrections only; behavior UNEXECUTED,
integration INCLUDING callback SKIPPED24342.

Founder THR296 seq107 / TASK11050 authorizes the separate online empty-team
correction: `happyranch teams ensure-default --org ORG` calls founder-bearer
POST `/api/v1/orgs/{slug}/teams/ensure-default`. It creates only an absent
`default` with `{kind: human, principal: founder}` and no workers. Compatible
replay preserves existing workers and performs no save, audit or publication;
conflicting management refuses409 before mutation. Registry serialization saves
the candidate before changing the shared object; the existing async writer gate
precedes teams_lock and the short canonical fence, with owned publication after
lease release. Only an absent display `default_team` pointer becomes Default;
explicit pointers and omitted-task Engineering routing remain unchanged.
HTTP200 requires current canonical/cache authority readback; HTTP202 means the
team exists but authority is not ready (CLI exit1). Retry does not repair that
partial state; existing supported publication/cold recovery retains ownership.
`happyranch teams list --org ORG` reads the roster. Add Agent already lists human
teams; refresh its teams read after provision, then select Default without
creating an agent. Source acceptance, loaded capability and actual live selection
are separate evidence. No startup seeding, live raw edits, agent move/creation,
offline migration, deployment/restart or broader administration follows.
Moving agents between teams is no longer supported (Founder THR296 seq316).
The offline maintenance utility and its runbook are removed; fresh org creation
and `teams ensure-default` retain founder-managed Default. No new cases or
fixtures, retired Python units, integration or ad hoc E2E execution follows.

Historical TASK10394/TASK10553 PR1022 runs used the finite
L1/L4/L5/L7/L8/L9/W10 selections with the closed integration parent,
independently pinned b317 reader and transient exact browser tooling.
Merged PR1025/THR291seq69 supersedes that automatic PR entry with lint-only
checks and daily-only Product E2E; retained case source grants no new execution.
See `docs/operations/local-ci.md`. Python units remain RETIRED and broad integration SKIPPED.
The removed maintenance cases supplied no executed move/restore/reboot proof.
Source checks are not behavioral proof; preserve exits and missing evidence.


C10 uses the existing built SPA and isolated integration fixture, with en/zh-CN
at 390×844 and 1440×900. Authored availability/empty-team projections are UI
boundaries, not evidence of a team transfer. Header locale selection transfers
focus to its trigger; modal external-tab locale updates preserve their focused
drafts. Work Hours
roster loading/error/Retry is distinct from empty. Emitted completion guidance
references the canonical start-task skill: worker-owned roots have only
server-authorized `done`, self-only `delegate` or `escalate` decisions;
delegated leaves return plain completions. An attempted non-root founder
escalation fails the child and wakes its parent; manager-only operations stay
restricted.

Team managers may be existing agent names or closed tagged principals
`{kind: agent|human, principal: ...}`. The sole human principal is `founder`;
its executable manager is absent. Founder never enters AgentDef, all_agents,
workspace, callback or executor identity. Attachment validates duplicates and
both directions of active/pending roster and AgentDef role/team agreement.
An exactly registered legacy pending bootstrap manager may attach only with matching
team/manager role and a unique active-or-pending identity. It stays absent from
the active launch roster and current policy eligibility; workflow authority
remains fenced until offline promotion and ordinary startup publish an active manager.
Use the [offline promotion procedure](../../operations/legacy-agent-promotion.md);
enrollment approve/reject actions are retired.
Missing/mismatched definitions and active/pending duplicates refuse attachment.
HTTP removal of a still-active declared worker is invalid and rolls back; native
registry add/remove roundtrips are separate serialization coverage.

Existing omitted task routing defaults to Engineering unless an explicit
`task_default_team` is present. Proven fresh org creation adds empty human
Default and writes both `default_team` and `task_default_team` as Default.
Selecting a human team requires an active executable owner before task,
attachment or queue persistence (`422 owner_required_for_human_team`). Malformed
active definitions after attachment also refuse owner admission before allocation. Workers
remain ordinary decision owners of roots, with self-only decomposition.

New workflow authority uses schema2 typed managers and both routing pointers;
retained schema1 bytes/digests and pinned workflow contexts keep their original
interpretation. Human manager principals are never executable role candidates
or policy-selector managers. Startup never moves or reconstructs the roster.
Human delegated outcomes name the valid persisted executable parent owner, or
`unknown_manager` on invalid ancestry. Only absent verdict maps implicitly;
blank/custom/standard strings remain exact. These are agent outcome records,
not authenticated Founder approval.

Selected human failed-leaf recovery uses exact positive INTEGER result identity,
complete selected-only history and separate guarded commits. The review/history
precede the consumed marker. A finite process-local operation retains the same
identity, phase and original parent effect through writer contention; 50ms
outside-lock retries have no count cap. Pending is never settlement, and
shutdown leaves authentic residue for next-start recovery. Native drain exception
or cancellation retains the original exceptional operation, phase and captured
jobs. Same-process same-result reentry returns recovery_required without
settlement, parent handoff or success-only bookkeeping; FAILED job rows do not
prove cleanup. Healthy finished same-result reentry renews the current
owner/history checks; cached done is not authority. Agent-team and
completed-leaf transaction behavior is preserved. See the current THR296 spec
and operator runbook; source authoring is not behavioral verification.

Current-main C3 composition preserves automatic job admission: omitted/false
review_required executes through native owner checks; true refuses before allocation,
legacy true pending is inert, and /run remains a tombstone. Authenticated later
prerequisite loss rechecks native causal task ownership in the Pause transaction
before its failed-before-launch CAS, audit/journal COMMIT and genuine wake. Only
that exact completed no-launch refusal may settle; partial scratch/environment,
output or process effects and earlier uncertainty remain in producer history.
Naming keeps INSTALL-only N-SAC-1 structural admission and actual install-diagnostic
provenance alongside SAME native disposition, rollback and reconciliation rules;
no removed whole-release naming fingerprint is restored.

The scheduled daemon disk worker reserves a global native writer per admitted
org before spawn, through supervision/reap/report. Held/unowned orgs defer with
bounded codes in the existing summary/audit; other admitted orgs continue. On-mode
child admission and prune re-read the actual parent's active global writer ID
through strict append-only history and validate the optional move layout/hold.
An installed layout with missing/unknown ownership refuses before mutation; absent
layout preserves native behavior. Missing/incomplete effect closure, interruption
and partial mutation retain unknown writer evidence; a clean later provider result
cannot erase it. The common1800-second window includes reservation admission.
THR307seq134 scheduled deletion covers every admitted org; metadata/jobs/age/
containment safeguards and explicit manual dry-run remain. This C3 source
checkpoint grants no live cleanup authority. These source changes have no
behavioral/migration/recovery proof; integration INCLUDING callback SKIPPED24342,
Python units RETIRED. Retained C3 admission/native-writer hooks grant no
live move or cleanup authority.
