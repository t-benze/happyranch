# Scoped admission causes (D2)

Status: Approved by EM with amendments (TASK-20951). Implementation: TASK-20959. Design: TASK-20954 for
TASK-20951 / TASK-20948, THR-416, founder approval “ok for D2”, 2026-12-08.
Source baseline: `67a7434b2ebd17bbebd1313ddf44f31bf84a049a` (`origin/main`).
References below use baseline line numbers. The linked
[finite model](formal/scoped-admission/README.md) is design evidence, not a
claim of runtime correctness or a new CI gate.

## Current behavior and boundaries

* `runtime/orchestrator/host_supervisor.py:639` `AdmissionController.acquire`
  considers only `self._queue[0]` (`:674`), then consults all gates without a
  candidate (`:714`). A denied head prevents every later grant even with free
  capacity. Cancellation precedes grant; grant installs `_AttemptContext` in
  `_ownerships` under the controller condition (`:697`).
* `host_supervisor.py:796` stores `_cleanup_causes[cause_id] = (generation,
  reason)` alongside one `_gate_reason`. `note_measurement_failure` (`:851`)
  overwrites that global reason; `evaluate` (`:865`) returns one verdict.
  `account` (`:831`) retains survivor ownership, but derived guaranteed residue
  and threshold gates are global. `_recompute_block_locked` (`:949`) selects
  one cause instead of evaluating candidate coverage.
* `handle_successful_reprobe` (`:888`) compare-clears only a supplied cause ID
  and exact generation. Shared survivors remain until every owning cause is
  reconciled. Operator acknowledgement (`:917`) requires verified evidence.
  These are retained safety rules, including PR #2048's #2047 bind-failure fix.
* `runtime/daemon/host_cleanup_recovery.py:240` arms from `_owner` (`:206`),
  which validates the native owner against request org/agent. `bind` (`:338`)
  captures the bind-failure generation; `returned` (`:392`) clears that exact
  generation only after quiescent retirement. Discovery (`:440`) and `turn`
  (`:489`) retain unknowns and publish exact original-producer closure before
  retirement. Discovery completion is not per-record death proof.
* `runtime/infrastructure/host_cleanup_store.py:37` `CleanupOwner` already
  holds canonical runtime/database, org, agent, session, preparation, attempt
  and optional thread/invocation. `HostCleanupRecord` (`:66`) retains target,
  original/remembered process identities, completeness and observations. Its
  strict version-1 format remains unchanged.
* `host_supervisor.py:1291` `finalize_once` uses record IDs or `legacy`, and a
  distinct `sample:<id>` measurement cause. `HostSessionSupervisor.run:1537`
  and `_finish_and_reconcile:2066` also raise return/publication/cleanup causes.
* `host_supervisor.py:2257` `admission_observation` is a cached nonblocking
  observer, while `health_snapshot:2291` composes operator health. Consumers
  are `runtime/daemon/state.py:115` `admission_health_snapshot`,
  `runtime/daemon/runtime_health.py:152` `sample`, and
  `runtime/daemon/host_session_store.py:222` `compose_host_sessions_block`.
  The watchdog currently labels any cause `host_admission:host`.

The fetched issues describe distinct failures: [#2047](https://github.com/t-benze/happyranch/issues/2047)
is a retired bind cause without a clearer; [#2034](https://github.com/t-benze/happyranch/issues/2034)
is proven-dead cleanup waiting on history publication; [#1944](https://github.com/t-benze/happyranch/issues/1944)
is inconclusive aborted-thread cleanup plus a separate durable predecessor veto.
D2 changes admission coverage, not those producers' settlement/publication rules.
The #2034 fix PR #2058 and sibling PRs #2055/#2057/#2058/#2059/#2061 are untouched.

## Scope and cause state

Use an immutable tagged `AdmissionScope`, with exactly these alternatives:

| Kind | Identity | Covers candidate `(org, agent_id, logical_id)` |
| --- | --- | --- |
| host | none | every candidate |
| org | org | same org |
| agent | org, permanent agent ID | same org and agent |
| session | org, permanent agent ID, logical ID | exact tuple |

Here session means the logical admission invocation, not an OS PID or a bare
`sessions.id`. `AdmissionRequest.logical_id` is a task/thread/schedule/etc.
identifier (`host_supervisor.py:256`); for example thread requests use
`inv.thread_id` (`runtime/daemon/thread_runner.py:1979`). Never compare it
directly with `CleanupOwner.session_id`. For a current attempt the validated
request/native binding can supply the tuple; recovered records default to
agent scope. Do not scan audit history to reconstruct a narrower session scope.
Org/agent comparisons always include org; equal agent names in different orgs
are different owners. Missing candidate agent identity matches every agent or
session block in that org conservatively; an invalid/unavailable org matches
all scopes. Invalid cause identity is host scope, never an empty coverage set.

Replace the cause tuple with immutable cause state: `cause_id`, monotone
`generation`, registered reason, effective scope, validated owner attribution,
and a process/record revision to which proof applies. Scope is coverage;
attribution identifies the responsible producer; neither is cleanup proof.
All outstanding causes participate, including derived survivor causes; a
single last-written reason cannot decide admission. `evaluate(request)` returns
deny if any effective scope covers it, with deterministic reason selection
(widest first, then oldest insertion ticket/cause ID). Keep `evaluate()` as a
conservative aggregate for existing non-admission callers, including attestation.
The global unhealthy bit remains an aggregate observation, not a candidate veto.

Cause generations must never decrease or be recycled while an outstanding
callback can refer to them. Scope narrowing/widening is an atomic compare-update
of exact cause generation and record/identity revision; it does **not** silently
bump the existing clear token. A later raise advances the cause generation and
invalidates proof. A stale clear/narrow can then do nothing. This preserves
`returned`'s captured bind generation across a justified scope update, while a
new recovery raise still defeats the old callback. Durable record generation
and in-memory cause generation remain distinct; never equate them implicitly.

## Declared per-cause policy

This table covers every entry in `runtime/daemon/admission_causes.py:11` at the
baseline. **A** means initial agent scope only with complete validated owner
and exact native identity coverage; otherwise host. **P** means agent scope
with positive no-launch proof or fresh complete death proof; otherwise host.
**H** means host. Any transition from an existing wider scope to a narrower one
also requires the proof rule below, regardless of initial policy.

| Registered reason | Policy | Attribution and transition |
| --- | --- | --- |
| measurement_unhealthy | A / H | Exact attempt measurement may identify an owner; missing identity/coverage is H. After fresh death proof retain agent coverage for outstanding publication. No attribution stays H. |
| guaranteed_cleanup_residue | A / H | Verified survivor identities and all owning causes determine coverage; missing/conflicting ownership is H. Clear only through the existing evidence-backed survivor reconciliation. |
| survivor_threshold_exceeded | H | EM amendment 1 (TASK-20951): preserve the existing global survivor count and threshold (default 3). Exceeding the host leak budget blocks every candidate, regardless of contributing owners. |
| cleanup_discovery | H | Unreadable/partial/unstable spool can hide arbitrary owners. Complete bounded discovery alone clears only its captured generation. |
| task_cleanup_capture_pending | org / H | Loaded orgs own their captured org/database tokens. Compare the current-startup root inventory with all loaded and explicitly held orgs: a known failed org retains its existing org-admission fence and does not make host inventory incomplete. Unaccounted roots/owners or an uncertain attachment swap retain a separate H token. Complete accounting compare-clears that exact H generation; it never narrows the token by label. |
| cleanup_arm_pending | P | Current `_owner` plus the original prelaunch reservation/no-launch boundary. In-flight prelaunch custody stays held; an uncertain launch widens to H. |
| cleanup_binding_unavailable | P | Original record owns the cause and captured bind generation. Failed binding is uncertain until original finish/death proof, even if owner is known. Preserve PR #2048 retirement then exact compare-clear. |
| cleanup_arm_unavailable | P | Original registered record and positive no-launch closure/native proof. Missing record attribution or ambiguous descriptor remains H. |
| cleanup_identity_unavailable | H | Remembered-identity truncation, incomplete coverage, mismatched identity or backend/cgroup uncertainty cannot be scoped from owner labels. Lost identities cannot be reconstructed from a later partial census. |
| cleanup_incomplete | A / H | Known exact target with complete remembered identities may be A even while a verified survivor lives; unknown native membership/identity is H. |
| cleanup_exception | A / H | Classify the failed operation: identity/backend/store uncertainty is H; a fully identified owner-specific publication failure may be A. Exception text alone supplies no attribution. |
| cleanup_pending | P | Restart discovery initially raises H. Fresh exact-target quiescence allows agent scope while original-producer evidence remains pending (#2034). An unreadable observation keeps H. |
| cleanup_retry_unavailable | A / H | Retain prior validated scope only if failure cannot affect identity coverage; native/store/unknown failure widens H. No exception-driven optimistic narrowing. |
| cleanup_return_unavailable | A / H | Supervisor passes original record and validated request. Quiescent finish/complete identities permits A; missing or changed record, cleanup uncertainty stays H. |
| cleanup_publication_unavailable | A / H | Complete exact-target proof plus original owner allows A while durable publication retries. Missing proof/coverage or unreadable store remains H. |
| cleanup_failed | A / H | `_finish_and_reconcile` supplies exact original record/owner; unknown native cleanup is H. Attribution plus complete verified native identities is needed for A. |

Additional identities and durable WHY codes are not new gate reasons:

| Identity / source | Scope policy |
| --- | --- |
| `legacy` cause or ownerless survivors | H, including non-durable backend paths lacking complete attribution. Never guess owner from PID, thread name or string prefixes. |
| `sample:<record_id>` / `sample:legacy` | Independent cause/generation, not an alias cleared by the record cause. Carry the original attempt attribution plus its own completeness proof; actual unknown process identity is H. After complete death proof it may narrow to A. Register its recovery ownership explicitly in the implementation; it must not become another orphan cause. |
| backend/cgroup unavailable; native process identity unknown | H regardless of record labels; preserve original wider uncertainty. No new reason string without registry/clearer declaration. |
| durable `measurement_failure`, `publication_failure`, `launch_uncertain`, `preparation_uncertain` | Existing `CleanupCause.code` values are retained unchanged. Project into registered measurement/publication/pending/arm reasons using the associated record and the rules above. Durable WHY does not determine scope on its own. |

Extend each registry entry with literal `scope_policy`, `allowed_scopes`,
`attribution_owner`, `narrowing_proof_owner`, and `fallback_scope="host"`.
Allowed values and per-reason policy correspond to this table; H-only entries
reject narrow scopes, org capture allows org/host, A/P entries allow agent/host
(session only for a declared current-request producer with exact binding).
Extend `scripts/check_admission_causes.py` to require these declarations and
validate literal scope arguments at all producers. Dynamic scope forwarding
needs an exact source/function/expression entry, just as `DYNAMIC_CAUSES` does
today. Require proof-bearing compare-update ownership for narrowing and declared
sample/legacy policies; forbid silent missing-scope defaults in production
producers. Keep existing reason resolution, clearer existence/clear-call checks,
`bind_generation` keyword checks and explanatory failure messages. The checker
remains AST/static evidence, never proof that native death was measured.

## Producer attribution and fresh narrowing proof

Do not add an independent mutable `record_id -> owner` cache with a separate
lifetime. The record in recovery's `_live`, `_records`, `_pending` or
`_unpublished` custody already owns `CleanupOwner`. Pass that validated owner
and exact record revision through `arm`, `bind`, `finished`, `returned`,
`_bounded_snapshot` and `turn`. Validate store runtime, original org/database
binding and record ID as today. A label in an unreadable or conflicting file is
not usable attribution. The stable discovery pass retains an H cause until all
records are registered; it cannot expose a gap between removing discovery and
installing per-record causes.

For `sample:<record_id>`, retain its exact generation and parent-record binding
in the cause context. `HostCleanupRecovery.turn` owns a separate compare-clear
after the normal durable publication/retirement sequence, only if its fresh
observation also proves complete coverage of that sample failure's original
target and remembered identities. A record's successful clear never implicitly
clears a sample cause. A stale sample token fails the same generation comparison.
If sampling lost identity coverage, target quiescence alone is insufficient:
retain H until the declared owner obtains exhaustive proof; no finite recovery
bound is promised. `sample:legacy` retains H and requires explicit exact-target
reconciliation by the supervisor rather than a guessed record association.

`run` and `_finish_and_reconcile` pass a cause context from `_AttemptContext`'s
original request/native binding and registered cleanup record to `account`,
measurement/sample failure and publication/return paths. A failed arm's
registered record remains available even when publication throws. Do not use
the last receipt deque as recovery custody. Recovery may inherit attribution,
but never fresh proof, from a previous boot's disk snapshot.

Post-commit proof failure also preserves that custody. If `finished` has already
committed `retiring` when its native probe or proof-store read raises, the real
supervisor wrapper raises a newer host-wide publication cause. `returned` must
not unlink that record with only the earlier bind-generation token: it transfers
the exact committed record into scheduled recovery. Recovery raises its own
generation, obtains fresh native/store proof, then uses the existing original
evidence-publication, retirement and compare-clear sequence. The old bind token
never clears the newer cause. The standalone #2047 regression exercises both
I/O failures through the wrapper and original returned tail, checks wider
fail-closed coverage, then observes actual A/x, A/y and B/x grants after recovery.

Narrowing is a separate action from clearing. Under recovery's existing I/O
serialization, obtain a fresh bounded native observation of the original exact
target, original processes and **all** remembered survivors, with matching
boot/manager/cgroup identity, complete checks and quiescence. Positive original
no-launch closure plus exact absent reservation is the prelaunch equivalent.
Revalidate current record, owner, remembered identity set, cause generation and
observation revision before the atomic scope update. Any newer raise, changed
target, PID reuse, unit mismatch, lost coverage, unavailable backend, timeout,
restart or unavailable store invalidates the proof and retains/widens coverage.
“No PID”, an empty member list, elapsed time, owner labels, old disk observations
and daemon death alone are never proof. No native/FS/DB I/O occurs under the
accountant or admission lock. Publication may then remain pending at agent scope;
existing original-row publication, retirement and compare-clear requirements
remain mandatory. A pure H infrastructure cause cannot be narrowed into a
per-record cause: clear it with its declared infrastructure proof and separately
retain the record cause.

Widening requires no death proof and is atomic. Before committing new uncertainty
that could invalidate attribution, widen/increment the cause first; never leave
a narrower visible window. Each survivor retains every owning cause ID;
reconciliation removes only identities no longer owned elsewhere. A survivor
with owners in different orgs uses host coverage; same-org distinct agents retain
separate agent coverage without losing either owner. Host-scoped
unknown survives any unrelated agent's exit. Operator acknowledgement remains
identity-specific and requires verified cleanup evidence; it cannot clear a
measurement cause or authorize narrowing by assertion.

## Queue algorithm, concurrency and fairness

Retain the condition-protected queue and one lease owner per waiter. Entries
receive a stable insertion ticket; blocked entries are never moved or re-aged.
Preserve original `enqueued_at` through retries as today; retry insertion remains
tail insertion, not priority by a backdated timestamp. FIFO applies to retained
tickets; `enqueued_at` remains the wait-age observation.

On enqueue, release, cause raise/clear/scope change, cancellation, timeout or
shutdown, notify all waiters. Under the controller condition, find the first
queued entry that is neither cancelled nor expired and whose candidate verdict
admits. A waiter grants **only itself** if it is that entry and the existing cap
has space. Other waiters never manufacture a lease for a sleeping thread. Remove
only the granting entry; retain all earlier blocked tickets. Refresh each
inspected entry's cached stall reason and blocking scopes. Cancelled/expired
entries are excluded immediately and their original waiter removes them with
the existing return/exception/counter semantics; notify when removing them.

Take the accountant lock under the controller condition for the final selection
and grant (controller -> accountant order, already used by observation guards).
That freezes all relevant cause coverage through `_ownerships` insertion and
cap increment. A selection snapshot followed by an unlocked grant would race a
new host cause and is forbidden. Producers release accountant before calling
the controller waker, as today. No native/DB/store/probe operation is allowed
in this critical section. Keep other pressure gates' conservative host behavior;
unknown custom topology continues to refuse the existing observation guards.

Cancellation is rechecked immediately before self-grant, and shutdown generation,
ownership-at-grant, release-once, cap accounting and drain visibility are
unchanged. A cause raised after a grant does not revoke an already-owned lease;
existing cancellation/finish machinery owns it. Safety means no matching cause
**at the atomic grant**, not retroactive invalidation of running sessions.

For a continuously eligible retained ticket, only finitely many earlier tickets
can precede it. Each grant removes one, new entries append behind it, blocked
predecessors are skipped, and cap holders eventually release under the existing
finish assumption. Fair waiter scheduling and notifications therefore eventually
grant it. No starvation promise applies to a candidate repeatedly blocked, a
never-released cap, unavailable observation, cancellation or shutdown. Infinite
intermittent eligibility would need stronger fairness than this design claims.
Queue scans are O(queue length) over in-memory metadata only; do not truncate a
scan and misreport later eligibility as all-blocked. Benchmark large queues in
the implementation; any budget exhaustion must remain explicit unknown.

## Health and alerts: additive scope projection

Preserve all existing fields, types, reason vocabulary, aggregate meanings and
public redaction. In particular `residue.admission_blocked` remains “at least one
block exists”, and `block_reason` remains a conservative representative reason.
Neither is used as the new per-candidate grant predicate. `head_stall_reason`
still describes the oldest retained entry; it does not claim later entries are
blocked. Existing capacity/shutdown reasons remain separate from cleanup scopes.

Add only scope fields: a bounded `scope_blocks` projection with exact counts by
kind and a capped detail list. Each detail contains scope kind and, on authorized
surfaces only, org/agent/logical identifiers, registered cause, cause ID,
generation, affected queued count and oldest affected age. Include truncation/
unavailable indicators inside that projection; never interpret omitted details
as unblocked. Public `/health` exposes fixed counts by host/org/agent/session and
ages only, with **no newly exposed identity, record, process or proof details**.
The authed metrics/Health panel can display the bounded identified list and
clarify a blocked agent while unrelated agents continue admitting.

Maintain counts and immutable bounded observer summaries during cause/queue
mutations. `admission_observation` reads them nonblockingly without evaluating
gates, walking the census/queue, touching recovery files or probing the backend.
Busy means unavailable and preserves prior notices. Exact enforcement always
uses the complete live cause table, independent of display caps.

`DaemonState.admission_health_snapshot` projects each scope into an independent
watchdog episode key (structured/escaped tuple, no ambiguous string join), with
cause IDs/generations in the cached detail. Keep existing host/org episode
prefixes; extend internal cleanup to agent/session prefixes. Existing startup
org holds remain org episodes. `RuntimeHealthMonitor` tracks the same >60s
admission-stall threshold separately for each scope, with masked bounded WARNING
detail and recovery notice. A new generation updates detail without resetting
continuous blocked age; narrower scope ends the host episode and starts or
updates the agent episode. Unrelated grants do not clear a scoped episode.
Coalesced/capped detail never clears an episode whose absence is not positively
observed; overflow is explicitly reported by scope kind. Boot's internal
host-wide decision derives from host-kind blocks, while org/agent/session
problems remain visible individually. Preserve global legacy observation fields
for old consumers. Loop-freeze monitoring is unchanged.

## Compatibility and implementation gates

No DB migration, schema column change, new dependency, authentication change,
new action endpoint or durable record-version change is expected. Scope is
derived in memory from existing validated owners; persisted cleanup records
retain version 1 and original immutable WHY/generation fields. Restart begins
with H discovery/uncertainty and reacquires proof, never trusts a saved narrow
scope. Existing audit actions, payload shapes, `audit_log.task_id` prefixes,
agent/session/preparation/attempt meanings and original-producer closure order
remain byte/shape compatible. Do not store scope in overloaded columns or add
audit fields as an incidental part of D2. `PressureGate.evaluate(request)` is an
internal interface extension; retain aggregate `evaluate()` for current callers.
The only external additions proposed are scope fields on existing health/alert
projections. If implementation requires any other external contract change or
schema migration, stop and return the exact choice to the manager.

Keep `ReleaseUnavailable` guards (`host_supervisor.py:588`, `:808`, `:2143`)
conservative and constant-size: any residue/unknown still refuses original
thread release observations, including below-threshold survivors and blocks
outside the selected agent. D2 is not permission to relax attestation/release.
Reconcile their exact supported topology checks with the candidate-aware gate,
without weakening unknown-owner refusals or changing returned guard tuples.

The EM approved implementation with amendments in TASK-20951. The combined
implementation PR retains Part A's merged restart harness as a prerequisite
for copy QA and protected-core/CLAUDE guidance.
Reuse TASK-20940's venue findings without touching its worktree, branch or
JOB-11352. Retained copied Linux identity mismatch remains unknown; D2 cannot
fabricate native proof to make that venue pass. No live restart, signal, DB
write, E2E dispatch or runtime-data upload is authorized here.

Later doc parity in the implementation PR:

* `docs/agent-guides/protected-core.md`: scope coverage, proof rule and per-scope
  restart-on-copy evidence (after Part A merges).
* `CLAUDE.md` (symlink to canonical `AGENTS.md`): update the canonical admission
  invariant/pointer only, after Part A merges; do not replace the symlink.
* `docs/agent-guides/runtime-and-configuration.md`: queue fairness, conservative
  legacy health fields, scoped blocks and operator interpretation.
* Registry/checker documentation and affected Health panel/observability docs:
  additive projection, redaction, overflow and per-scope episodes.

## Implementation evidence plan (standalone D2 venue)

Use supported direct production-boundary/native venues, never add to or run the
retired Python unit suite. These named scenarios have the standalone venue
`scripts/test_scoped_admission.py` (EM amendment 3); native I/O is synthetic and
restart-on-copy QA remains separate. Each must
observe actual grants/leases and retained cause generations, without a mock
that implements eligibility itself:

| Scenario | Required observation |
| --- | --- |
| `bind_2047_retire_exact_generation_agent_only` | Fully attributed bind failure followed by fresh quiescent finish, retirement failure/retry and exact successful retirement. At attributable/proven stage only A/x waits; A/y and B/x grant. A newer raise survives stale bind-generation clear. Before death proof an H fallback blocks all. |
| `publication_2034_proven_dead_agent_only` | Recovery discovers an uncertain prior attempt, proves all original/remembered identities gone, then holds original-row publication (20,000+ launch boundaries for the later timing acceptance). Narrow H -> A/x; blocked oldest A/x stays queued while A/y and B/x grant. Publication/retirement clears exactly that cause. Missing/duplicate boundary retains A/x, not a fabricated close. |
| `abort_1944_reprobe_scoped_measurement` | Incomplete guaranteed teardown with zero survivors and unknown identity is H initially; complete exact reprobe permits A/x scope while predecessor publication remains pending. Other agents/orgs grant; original thread's separate durable predecessor veto remains. Include independent `sample:<id>` cause and prove record clear cannot clear it. |
| `host_unknown_blocks_every_org` | Unreadable discovery, backend/cgroup loss, lost identity coverage, measurement without attribution, and ownerless survivor each deny every request until their declared proof. Known owner labels alone cannot narrow. |
| `scope_matrix_and_shared_survivors` | Session blocks exact logical tuple, agent includes all that agent's logical requests, org includes all org agents, host includes all. Equal names across orgs stay independent. Shared survivor remains until all owners reconcile; threshold preserves total-count criterion. Missing identities remain conservative. |
| `eligible_fifo_cancel_shutdown_grant_race` | Blocked head plus eligible followers, multiple free slots, retry age/ticket preservation, expired/cancelled head or follower, simultaneous cause raise/clear and grant, shutdown between grant and launch, exactly-once release and ownership visible at grant. Restore older eligibility without starvation. |
| `scoped_health_alert_redaction` | Independent per-scope >60s episodes, generation update without timer reset, widening/narrowing, unrelated grants, overflow and busy snapshots; public redaction and conservative legacy shapes; no gate/native/FS/DB calls in watchdog. |

For each production scenario: credible regressions are unscoped `evaluate`,
queue-head-only selection, narrowing from stored owner labels, dropped generation
comparison, sample alias clearing, or global health episode clearing. The nearest
existing keeper is the baseline host-cleanup formal model, which does not model
candidate scope/eligible FIFO, and the retired historical unit suite, which is
not an execution venue. New model cases below cover design transitions only;
they cannot replace actual Python concurrency, producer custody and native QA.
No test-only production seam is proposed. Before implementation, select a
documented supported direct/native runner with the manager; if none exists,
report product scenarios NOT RUN rather than restore the retired suite.

The finite model checks scope coverage, cap, eligible FIFO, process/proof
freshness and compare-clear across two orgs, three agents and four logical
requests. Unsafe narrowing and stale-generation clear configurations must
produce their intended counterexamples. Its README states conditional liveness,
source correspondence and exclusions; task output records commands, actual
exits/counts, small trace excerpts and full-stream hashes. Independent review,
implementation QA, exact-head lint/static checks and manager merge remain open.

F1 custody-model boundary (TASK-20969): the scoped model has cause generations,
native proof and clearing but no durable record phase, live original callable,
scheduled recovery owner, publication wrapper or returned tail. Adding one
Boolean would assume the very ownership transfer at issue; a faithful extension
requires a separate lifecycle scenario and its scheduling/proof transitions,
rather than a cheap change to scope comparison. This repair therefore leaves
the scoped TLA+/config bytes unchanged and does not claim new TLC evidence for
custody. Its existing safe/unsafe results prove only the listed scope/generation/
eligible-FIFO abstraction. The executable two-case regression owns F1; native
durability/reconstruction and Part A restart-on-copy QA remain separate gates.
