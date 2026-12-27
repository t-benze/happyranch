# Workflow replacement of dispatch chains: technical design and migration plan

> **THR-436 update.** Current [preset availability and retained history](../agent-guides/contracts/reusable-workflows.md#withdrawn-preset-history) supersede any Draft → Review launch or registration guidance here. Original evidence is preserved.

## THR-336 cleanup B execution boundary

Old document and Coding execution mounts referenced in this design are retired.
Current generic sequential execution and ordinary chain/fanout/Pause remain;
unsupported retained owners stay fenced. Shared org lookups use the existing
sequential dispatcher. Startup keeps pre-worker nonpublishing settlement,
diagnostics-free continuation publication, timing spans and the first normal
reaper delay. Mixed member cancellation keeps its original certificate, fresh
native owner captures and terminal/outer uncertainty; no removed family can
supply new settlement permission.

Current R2 unit (a) and (b) B2+B3 addendum: additive Coding v3/@2 setup reads/Save and separate
Founder Allow/Disable are supported in source. Save preserves admission; Disable
affects new starts only; immutable admitted pins and @1 contracts are retained.
Public Start@2 discovery/composer and genuine first/later admission, initiator
wake/recovery and source continuation are delivered together in B2+B3.
Fresh plural callbacks require discovery's exact org/task/agent session context
before publication ownership and revalidate it under the same binding lease
through commit; foreign or workflow-owned sources refuse without writes.
R2 unit(c) now adds `release/happyranch/draft-review@1` on generic ABI@2 via the same catalog, definition-only registrar and Start@2 path. Draft admission is also on Workflows → Setup (Coding | Draft → Review choice, PR 4); cap Save stays API-only and the offline script stays unchanged. See the [current contract](../agent-guides/contracts/reusable-workflows.md#r2-unit-c-supported-draft--review-bundle). R1 double-prime binds only existing
per-run/retry/revise/batch/history/cancellation bounds; there is no total-step cap
or cross-run numeric pool. Task step counts remain task-local telemetry. Registration
still creates no defaults or admission; offline fresh admission remains refused.
Live setup/Allow/deploy/restart/pilot are not performed by source delivery.
Exact routes, custody and supported fixture commands:
[R2 setup/admission contract](../agent-guides/contracts/reusable-workflows.md#r2-unit-a-saved-defaults-and-new-run-admission).

Design proposal, 2026-11-16. TASK-16668; root TASK-16667; THR-336. Author: dev_agent. **Design only; no implementation or operating authority.** The PR containing this document is a docs-only draft. Independent design review and founder sign-off precede the redesign build. R1 may be commissioned separately as described below. PR1252 stays held.

THR-336 msg472 supersedes original choice #7 and its saved/bundled role-default
precedence below: fresh Start@2 requires every role explicitly from the initiator.
There is no `default_agent` definition field or role preselection. Historical
Start@2 syntax and pinned assignments remain readable without default resolution.
PR A implements admission/discovery/composition; Setup Save keeps bindings until
PR B removes them. Original approval history below remains attributed.

## 1. Decision and evidence boundary

Use the sequential engine for generic nodes, role responsibilities, assignment, bounded outcome routing and genuine task/result lifecycle. Run failures and holds wake the **initiator**, the agent owning the task that started the run. Run return also wakes that task; it never completes the wider goal. A task can own several concurrent runs; each run has at most one outstanding step. Coding is the pilot definition, with repository work and merge performed by its agents using existing tools.

Binding inputs are Founder THR-336 message 228 and EM's interpretation in messages 227/230; the binding hold definition quoted below is msg230, confirmed by Founder msg231 (msg229 is the dispatch record). The original read-only receipt is `dev_agent/output/TASK-16668/founder-rulings.txt`. Nothing here introduces a founder/thread notification for a workflow hold or return.

The original source base is **`1a8efca4d5d7903701276d97ee6f66d1d5b85bdf`**, not the older gap-review pin `ffc5517ee9666573f947e04396aa62bff7480c52`. Original inventory references retain that pin: `gap-reference-recheck.txt` reopens the review's 43 source references; `source-reference-index.txt` records symbols and locations. **Round-2 corrections (TASK-16680) use freshly fetched origin/main `e1ff752dc59a0f953f6c5784f6727738335d2fcf`**: the return/thread owners in section 5, shared terminality in section 4, completion schema in S6a and repository-subject preimage in Appendix A were re-read there; exact excerpts are `dev_agent/output/TASK-16680/source-evidence.txt`. This does not rebase the PR or claim the entire original inventory was regenerated. Shorthand references must resolve to actual paths. Original receipts retain unsuccessful broad scans and the corrected integration scan; missing-path stderr is not an empty-search finding.

Read inputs: the TASK-16662 gap review; PRD artifact `product_lead-2026-11-11-workflow-mechanism-prd-v1.0.4.md` (downloaded to `/tmp/prd-v1.0.4.md`); reusable/Coding contracts; sequential Coding U4/U4c/U5/U6/U7/U8/U9 specs; cutover runbook; the source families in the brief; TASK-16078 design v6 and implementation split; TASK-16625 recall; KB `engineering-team-workflow`. Relevant memory bodies read: MEM-114 (actual prompt builders) and MEM-346 (immutable result-row causality). These inform integration placement, not additional authority.

### Explicit assumptions and choices requiring sign-off

1. The brief's **merged-but-not-installed, no workflow tables/no live runs** is the migration starting fact. It is not a perpetual exemption: TASK-16625 or a separately authorized restart may change it. Every future schema unit must reacquire read-only schema/run facts before choosing an upgrade path. This session made no live schema/install change.
2. Initiation remains limited to a genuine executable team manager owning a decision-producing task. Thread origin becomes allowed; direct thread sessions, recovery sessions and worker self-only sessions gain no initiation authority. Expanding initiators beyond this is a separate decision.
3. The recommended exception action replaces only a step that has stopped and positively settled. It cannot reassign an executing task or erase an uncertain native/effect owner. Options and recommendation appear in section 11; this is not a silent reading of message 228.
4. The engine keeps **zero repository/exact-head semantic checks** for new generic runs. It still checks the exact native task/SID/result identity, bytes, input selection and output provenance. Those checks are unrelated to a Git head. Section 11 explicitly distinguishes the options.
5. Proposed numeric bounds, wire names and schema version 2 below are engineering design choices, not already approved product requirements. Existing original budgets are never replenished. No dependency, permission, bearer-token or sandbox change is proposed.
6. “Running” includes an allocated outstanding step queued for execution or awaiting native settlement. This operational interpretation needs confirmation because the literal hold definition does not name scheduler/settlement gaps. The exact definition is quoted below; no fourth business state is introduced.

### Reverified gaps and owners

| Fact at the pinned source | Verified owner | Consequence |
| --- | --- | --- |
| Source/ancestor thread origin refuses | `runtime/workflows/sequential_start.py:187`, especially 199–207 | R1a changes ordinary task ancestry validation, not thread invocation authentication. |
| Coding literal selects the live path; other definitions use disposable venue | `sequential_start.py:95`, `:310`; `sequential_release.py:16`, `:57` | R1c needs a bundled catalog selector, preserving the test-venue exclusion. |
| Start bindings must equal defaults twice | `sequential_start.py:73`; `sequential_engine.py:128` | Start@2 must record resolved overrides and validate eligibility, not equality. |
| Fixed two returns/three epochs; domain output/check types | `sequential_contracts.py:31`, `:62`, `:144`, `:223` | New definition/start ABI and finite per-node limits. |
| Source and source result unique | `runtime/infrastructure/workflow_sequential_schema.py`, `workflow_seq_runs` DDL | Multi-run requires schema and ownership changes, not only removing a precheck. |
| Source is completed on return | `sequential_engine.py:554`, especially `:583`; `sequential_return.py:57`/`:75` | Close the carrier; enqueue the initiator itself. |
| Ordinary parent wake waits on children and has owner-family gates | `runtime/orchestrator/run_step.py:5694` | A generic initiator inbox must bypass the ordinary all-children barrier for exception/return wakes without altering chain joins. |
| Start dispatch exists, prompt does not offer it | `run_step.py:2845`; `runtime/orchestrator/capabilities.py:7`; `runtime/models.py:296` | Advertise and parse supported closed decisions at the actual decision seam. |
| Founder-only definition/settings reads | `runtime/daemon/routes/workflow_sequential.py:22` | Separate own-task-session discovery route; no bearer fallback. |
| Domain composition selected by contract type | `sequential_dispatch.py:622`, `:657`, `:722`, `:1147` | New generic composition must detach domain witnesses from progression. |
| Shared bounded infrastructure is named Coding | `runtime/workflows/coding_authority_history.py`; consumers receipt | Extract generic acquisition carefully; do not delete a transitive load dependency. |

## 2. Run states, exception recovery and wake contract

Use the hold definition in msg230, confirmed by Founder msg231 (msg229 is the dispatch record), as written:

> A run is in exactly one of three states:
> - **Running:** one of its step tasks is in progress.
> - **Held:** no step task is in progress, the run hasn't finished, and the engine can't choose the next step from the definition by itself.
> - **Finished:** completed, failed or cancelled.
>
> What causes a hold:
> - the step task failed or timed out without a result, or failed or timed out after a result
> - its result can't be accepted (wrong shape, too large, an outcome the definition doesn't list)
> - the assigned agent is unavailable or no longer eligible
> - the step's revision limit is used up
>
> What happens on a hold: the engine wakes the initiator with the cause and the step. The initiator then retries the step, re-briefs it, swaps that step's agent, or cancels the run. Until then the engine creates nothing.

Store business state as `running | held | finished`, with nullable terminal outcome `completed | failed | cancelled` only for Finished. Keep internal progress separately: `queued | executing | result_pending_settlement | cancelling`. A running run has one selected outstanding step; a held run has a held node cursor and zero outstanding step tasks; a finished run has neither. A held cursor may identify a never-launched node (unavailable assignee). Old stopped visit rows remain immutable history, never “in progress.” A scheduler wait is not an inability to choose a next step. Unknown native execution remains an outstanding step until safe closure; absence of a PID is insufficient. This is the explicit operational interpretation in assumption 6, subject to sign-off.

A valid result follows a declared edge: next node, bounded correction edge, hold, explicit fail, or terminal. Shape/size/outcome/native failure holds cannot be silently reclassified as success, nor produce a synthetic result. A definition fail edge finishes failed and wakes the initiator; retry within a finished run is refused. No automatic retry follows a hold. An agent-declared BLOCK mapped to a hold also wakes the initiator. Coding merge uncertainty is an agent-reported hold cause, not a workflow merge state.

### Durable wake payload

One committed event produces one durable obligation addressed to the recorded initiator task **and permanent agent ID**, not its parent, a team manager inferred later, a thread, or the founder. Proposed bounded canonical payload, `workflow-sequential-initiator-wake@2`, at most 16 KiB:

```json
{
  "format": "workflow-sequential-initiator-wake@2",
  "notification_id": "server-generated",
  "run_id": "server-generated",
  "event_id": "server-generated",
  "event_sequence": 7,
  "initiator_task_id": "TASK-source",
  "initiator_agent_id": "engineering_manager",
  "kind": "held",
  "state": "held",
  "terminal_outcome": null,
  "node_id": "review",
  "role_id": "reviewer",
  "visit_id": "last-stopped-visit-or-null",
  "step_task_id": "TASK-step-or-null",
  "result_id": null,
  "cause": "task_timed_out_without_result",
  "diagnostic": "bounded sanitized cause",
  "assignment_generation": 1,
  "remaining": {"visits": 10, "recoveries": 1, "node_revisions": 0},
  "actions": ["cancel"],
  "action_refusals": {"retry": "revision_limit_exhausted"},
  "selected_output_refs": [],
  "effect_disposition": "unverified"
}
```

This is illustrative, not a client-supplied authority record. `kind` is `held | failed | returned | cancellation_finished`; a failure observed before native closure may publish `failure_observed` with state Running, no replacement action and an explicit unsettled reason. The Held obligation follows closure. Return includes terminal outcome and selected bounded output references, not all output bodies. Cause enums cover the four hold categories plus explicit agent hold, unavailable current authority, and uncertainty. Raw provider text/credentials/private input bodies are excluded. Only addressed outputs are disclosed under current authority. Wake references do not establish remote truth or permission.

A wake is written in the same transaction as the hold/terminal event. Queue publication is post-COMMIT and replayable. Inbox acceptance is durable, indexed by `(initiator_task_id, notification_id)`; queue insertion alone is not delivery acknowledgement. The next genuinely admitted initiator session receives a bounded page of unconsumed events plus stable cursors for additional pages, under existing prompt-size limits. Once its genuine INTEGER result commits a workflow decision, the receipt atomically records the consumed notification IDs. An explicit partial or empty acknowledgement leaves the remaining IDs pending. Omission acknowledges that session's stored page. Later arrivals belong to fresh delivery. A crash before that result leaves events pending for a new genuine session. A crash after result consumption replays that decision's effects, never re-invokes them. Duplicate queue delivery can at most cause a no-op claim, not a duplicate logical continuation.

### Generic callback and result acceptance

For new visits, `workflow-sequential-callback@2` is a canonical UTF8 JSON STRING in the genuine completion summary with exactly `format`, bounded `outcome`, `content_base64` and `findings`. Remove `capability_claims`; no trusted domain-check receipts are composed. The daemon derives run/visit/task/principal/SID/INTEGER result identities from the actual committed native row. The node declares either generic canonical JSON-object content (48 KiB) or immutable UTF8 document content (1 MiB). Envelope metadata/findings retain finite original bounds. The engine validates that declared generic representation, size, selected recipient/provenance and native settlement; it does not interpret keys such as repository/head/PR/merge. Outcome names are bounded tokens declared by the definition, not a global Coding vocabulary. A next/terminal edge requires the node's declared output; a declared hold may carry empty content with causal findings. A malformed or unknown outcome holds, creates no output/successor and retains only bounded causal native evidence. Historical callback@1 and its capability receipts are unchanged.

### Closed initiator vocabulary

Keep `workflow_start` for initiation; do **not** overload start to mean recovery. Add closed `workflow_control` and `workflow_wait` decisions. No manager prose is interpreted as a command. `workflow_control` requires `format=workflow-sequential-control@2`, run ID, stable operation key, expected run CAS, and `expected_held_event_id` (a required nullable field; omission is invalid), with exactly one action below. This new @2 shape leaves historical cancellation bytes unchanged.

At the round-2 source pin, existing cancellation takes run CAS without a held-event field (`runtime/workflows/sequential_engine.py:603–608`); its writer handles both active and held runs and retained cancellation replay (`runtime/workflows/sequential_cancel.py:179–197`). The following is the proposed @2 contract, owned by S4a with native cancellation delivery in S6b, not a claim that these controls already exist.

| Action | Allowed fields and observable effect |
| --- | --- |
| `retry` | Reason; optional per-step model/effort edit. New visit/task for the same held node and selected input snapshot, carrying original assignment unless explicitly edited. No old task revival. |
| `rebrief` | Reason and a bounded replacement step supplement, optional model/effort. Replaces only that node's initiator supplement for this attempt; immutable definition responsibilities and original request remain separately visible. Fresh visit/task, original and new brief digests retained. |
| `reassign` | Reason, permanent target agent ID, optional replacement supplement and model/effort. Revalidate eligibility/independence and current target executor, then create a fresh visit/task for the held node. Does not rewrite the role's run default or other visits. |
| `cancel` | Reason. Fence new work and use native cancellation ownership/settlement; no replacement. May be requested while Running. |

For a **fresh operation**, apply this state-by-action table under the same writer/CAS boundary. The CAS field is required in every variant; where an action is allowed it must equal the current run CAS. A current held event means the event establishing this still-current Held cursor, never an earlier hold after recovery.

| Observed state | Action | Expected run CAS | `expected_held_event_id` | Result |
| --- | --- | --- | --- | --- |
| Running, including never-held or resumed after a hold | `retry`, `rebrief`, `reassign` | Required | Must be null | Refuse `run_not_held`; no allocation. A previous hold ID cannot authorize running-step replacement. |
| Running, including never-held or resumed after a hold | `cancel` | Required; must equal current CAS | Must be null | Fence/drain the current outstanding step; no held event is invented. |
| Held | `retry`, `rebrief`, `reassign` | Required; must equal current CAS | Must equal current held-event ID (nonnull) | Apply only with the settlement, eligibility and original-limit conditions below. |
| Held | `cancel` | Required; must equal current CAS | Must equal current held-event ID (nonnull) | Fence the held cursor; no replacement step. |
| Finished | Any action | Required; cannot authorize a fresh effect | Must be null | Refuse `run_finished`; inspect the retained outcome. |

Running's internal `cancelling` substatus permits only replay of the already committed cancellation; a fresh key refuses `control_in_progress` and cannot request native cancellation twice. Null during Held, a missing field, a past/noncurrent event, or a nonnull event during Running/Finished refuses without effect. Validate the closed shape, then authenticate the immutable operation identity and check committed replay **before** current-state/CAS/event preconditions: an exact Held retry replay after it made the run Running returns its original IDs with its original nonnull held event. A cancellation replay after Finished similarly retains its original bytes. Same key/different bytes conflicts. A new operation after a later hold must use that new event and CAS.

Competing retry/rebrief/reassign/cancel operations against one Held event have one CAS winner; the loser records no control event, task, counter spend or cancellation effect. Running cancel racing step settlement likewise either wins the fence before advancement or refuses the changed CAS; it never silently converts its null event into a newly Held event or cancels a successor under stale authority. Refresh is explicit; transport uncertainty is not retry authority.

Retry/rebrief/reassign require Held, no in-progress task, positive original native/outer settlement where a task launched, current initiator task/session authority, and remaining original limits. Rebrief cannot change repository authorization or widen the goal. Reassign does not grant tools or repository access. Unknown external effects must be stated in the replacement brief; Coding roles must not repeat an uncertain merge. The generic engine does not decide whether a Git effect occurred.

Control processing is owned by the same genuine completion-result consumer as start: source task + actual session + immutable INTEGER result + canonical decision bytes. `(run_id, operation_key)` is unique; exact replay returns the original event/new-task IDs even after later run transitions. Same key/different bytes conflicts. Stale CAS or held-event ID produces a precise no-effect refusal and refresh guidance; no automatic rebase/resubmit. Validation failure consumes no task or revision budget, but ordinary bounded authoring-feedback limits still apply. Explicit idempotency records must survive restart; do not derive identity from an orchestration-step audit ID.

For @2 workflow decisions, add a common `consume_notifications` array of at most 32 server-issued IDs delivered to this actual session; it is optional/empty when no workflow events were presented. `workflow_start` and `workflow_control` accept it as part of their closed decision shape; `workflow_wait` requires it or an outstanding dependency. The server authenticates those IDs against the session's durable delivery snapshot and owned task, and atomically consumes them only with that genuine result's decision receipt. It never trusts an arbitrary client event ID. Existing ordinary `done`/delegate/escalate decisions consume their actually delivered event page through the same server-owned receipt without adding keys to historical decision bytes. More than one page remains pending and schedules the next continuation; no silent truncation or lost event is an acknowledgement.

`workflow_wait` means “I consumed these events; keep this source task delegated while the named outstanding runs/ordinary children continue.” It contains only known owned run IDs and consumed notification IDs. It cannot create, resume, fail or finish a run. After a returned/failed/cancelled run wake, the initiator may inspect its wider goal and issue another `workflow_start`, use existing delegation, wait, or eventually `done`/`escalate` under its ordinary contract. A `done` decision refuses while any owned run or ordinary child remains outstanding; it cannot abandon work implicitly.

**Current-rule correction (2026-12-12):** The preceding ordinary-callback page
consumption proposal is historical: ordinary done/delegate/fanout/escalate
callbacks do not acknowledge workflow notices. Only completed workflow
start/control/wait decisions consume the effective explicit list or, when
omitted, this SID's stored delivered page. `[]` consumes nothing and checks no
IDs against the Held guard. Strict saved reports still validate the entire
delivered page.
A Held-kind notice for a currently Held run requires a control on that same
run. Otherwise the whole callback receives a zero-write
`workflow_seq_initiator_consume_unhandled_hold` HTTP 409 and the same live SID
can correct it. Held notices for runs now Running or Finished remain consumable,
and exact historical receipts still replay unchanged. See the
[current consumption contract](../agent-guides/contracts/reusable-workflows.md).

### Revision and audit rules

Replace hard-coded two-return interpretation for new definitions with per-node declared revision/attempt limits and a total run visit bound. Recommendation: keep 64 total visits, 4096 events, 32 nodes, 16 roles; per-node revisions/attempts/recoveries at most 63/64/64, further intersected with original definition, settings, requested lower limits, existing org revise/retry policy and finite combined-history/cancellation headroom. Pilot Coding can still default to two corrections; two is no longer an engine-wide product rule. Final numeric limits need sign-off and sizing evidence.

An automatic correction consumes its declared revision counter and a visit. A held-step replacement consumes an attempt/recovery and a visit; it cannot reset an exhausted revision counter. Changing model, agent, brief, key, task number or session creates no allowance. When a limit is exhausted, the wake shows the actual remaining values and why retry/rebrief/reassign are unavailable; cancel remains supported. New runs preserve prior per-run ledgers and share the existing combined-history/cancellation bounds; there is no cross-run numeric pool or total-step cap. Automatic graph cycles remain bounded; no resume edge may jump to an arbitrary node or edit the graph.

The authoritative audit is the append-only workflow event stream, extended with `held`, `control_applied`, `finished`, `initiator_wake_created`, `initiator_wake_consumed` or equivalent normalized rows. It records before/after CAS, causal native result or terminal observation ID/digest (nullable result only when genuinely absent), actor task/agent/SID, command digest, assignment generation, before/after counters, replaced visit and fresh visit. A notification/consumption table may reference the event rather than duplicate its bytes. Human-readable `audit_log` entries use the **existing actual task ID and actor**; no new `audit_log.task_id` prefix or overloaded-field meaning. Task creation's existing conditional model-selection audit remains as THR-356 defines it. Event history is the replay authority; a log line is not.

### Cancellation and initiator loss

Cancellation wins by serialized CAS: after the fence no fresh acceptance, output selection, replacement or successor task may commit. An already committed original result may replay unchanged and drain native ownership without advancing. Cancelling one run leaves sibling runs and the initiator alive. Cancelling the initiator/ordinary ancestor fences **all** owned active runs and uses existing mixed cancellation/native owner paths. Never cancel siblings by enumerating only a current visit snapshot; membership is re-read under the cancellation writer. Missing/unknown handles and remote effects remain unknown after business cancellation.

If the initiating task becomes failed/cancelled/superseded, do not revive it and do not wake another manager implicitly. Fence its runs; drain/cancel them under their actual owners; retain undeliverable inbox rows with disposition `initiator_terminal`. Its ordinary parent observes the source's native failure through existing task handling. If its agent is unavailable but the source task is nonterminal, retain the addressed wake pending with a visible unavailable reason; no replacement agent is inferred. Root Pause delays new admission/launch/wake sessions under existing policy, while preserving committed obligations and native closure; Resume does not renew limits. No new thread/founder message is emitted by this mechanism.

## 3. Role overrides and per-step model/effort

New `workflow-sequential-definition@2` keeps a sequential graph with generic node IDs, responsibilities, declared bounded output shape and outcome edges. Role data includes an optional permanent `default_agent`, eligibility class and generic independence requirements. Org settings may override definition defaults; run start overrides them again. Order: **explicit run role choice → saved org role default → bundled role default → missing-assignment refusal**. This gives every configured role a default without assuming a named agent exists in every org. Setup/Allow remains separately founder-owned. Definitions never grant authority, tools, access or production operations.

Model/effort belong to the node assignment rather than to graph routing. Proposed Start@2 fields:

```json
{
  "format": "workflow-sequential-start@2",
  "operation_key": "one-stable-run-key",
  "definition": {"identity": "release/happyranch/coding", "version": 3,
    "definition_digest": "sha256", "source_digest": "sha256",
    "compiler": "workflow-sequential-compiler@2", "validator": "workflow-sequential-validator@2",
    "interpreter": "workflow-sequential-interpreter@2", "capabilities": "workflow-sequential-capabilities@2"},
  "settings": {"generation": 4, "snapshot_digest": "sha256"},
  "request": "bounded original goal",
  "inputs": [],
  "role_overrides": [{"role": "developer", "principal": "frontend_engineer"}],
  "step_overrides": [{"node": "develop", "model": "requested-model", "reasoning_effort": "high"}],
  "lower_limits": {"max_visits": 16, "max_events": 4096,
    "node_revisions": {"develop": 2}, "max_recoveries": 2}
}
```

Digests in the example are placeholders, not valid commands. A closed manager decision is `{"action":"workflow_start","workflows":[StartAt2,...]}` (one to eight runs). No mixing `workflow` and `workflows`. The existing singular `{"action":"workflow_start","workflow":StartAt1}` remains an explicitly parsed legacy variant. A batch validates all commands, eligibility/executor pairs, per-member original limits and the existing combined-history/cancellation reservation before allocation and commits all or none. One to eight is the syntax/composer bound; actual concurrent capacity is reservation-bound (currently three unfinished runs), and larger batches refuse finitely. Members are independent runs with sequential nodes.

Start@1 remains byte-for-byte parsed and replayed under its original equality/fixed-run semantics. R1's composer initially emits @1. New starts switch to @2 after all readers, cancellation and continuation owners are mounted. Do not add optional override fields to @1 or normalize historical bytes into @2. Keep the original definition+settings pin as the defaults/admission snapshot; store a separate canonical **resolved assignment snapshot** and its digest, including field presence, origin of each choice and target executor identity. Settings defaults are not a mandatory equality check in @2. A future default/save/disable changes fresh admissions only. Current authority/eligibility is rechecked before disclosure and each new step/recovery task; no saved selection becomes a permanent access grant.

The current workflow authority snapshot includes `reviewer_agents` (`authority.py:337`). For @2 its ordinary-chain reviewer configuration is not a substitute for definition role eligibility or a separate Coding admission veto. Retain the old snapshot and legacy validation unchanged; define the @2 authority projection around actual current agent/team/executor ownership and declared role independence. Keep ordinary chain reviewer safety checks unchanged. This is a separately reviewed authority-contract change, not permission to weaken current task/session/tenant/access checks.

At start check that every role/node key exists and appears once; all selected principals are permanent IDs, active, executable, in the permitted org/team scope and meet role kind, team-manager registration and declared independence. Reassign repeats these checks against all affected run assignments/contributors. A former developer cannot become the independent reviewer of its own work simply by changing the current assignee. Retain generic contributor attribution, not a Git-head engine policy. Missing/ineligible overrides refuse before allocation with the offending role/node and finite cause.

Use the same THR-356 `model`/`reasoning_effort` field-presence semantics and existing `resolve_task_selection`/executor validation: omission at initial assignment uses the target's current defaults; explicit JSON null clears a saved override to current default; value sets it. An exception retry with both omitted carries the prior node assignment tuple/source; an explicit edit replaces/clears that field. Every created step uses existing native task override columns with manager provenance; a step never inherits the initiator's task model accidentally. Existing pre-launch validation can fail a now-invalid saved pair; hold and wake, never silently fall back. No new model catalog, executor declaration, permission or credential is introduced. Actual historical execution remains evidenced by existing session-start records, not a later default projection.

## 4. Multi-run lifecycle and coexistence with chains

The source task remains native `in_progress` with `block_kind=delegated` while it owns outstanding work and has no active manager session. A workflow carrier remains a structural subtask, one per run, with no host execution. Native visit tasks stay children of that carrier. Replace singleton source ownership with a durable source wait-set ID and normalized membership linking source task, run, source result and start key. A source result may initiate several runs; many result rows from later sessions may initiate further runs on the same source task. Never stuff multiple run IDs into `tasks.note`, `active_chain`, `active_fanout` or `blocked_on_job_ids`.

The source has exactly one ordinary native execution owner at a time. Waiting on workflows is a dependency relation, not a new permission/native host owner. Preserve native creation marks and ownership-family union checks. For @1 history, `seq_source_waiting` still denotes its original single-run record. For @2, a stable source wait-set identity resolves indexed memberships; dispatch recognizes an initiator-continuation session as the ordinary owner with workflow dependencies. A sequential visit cannot execute manager decisions or start competing chains for its own node.

Admission sequence: authenticate a genuine source result → validate all batch commands → allocate immutable runs/carriers/first visits + membership + start events/outbox under one writer → park the source → positively settle the original source host/outer owner → publish each first step. A source batch's **one** native settlement proof releases each of its runs idempotently. It must not call singleton `selected_owner` and release just the first matching run. Failed/uncertain source outer settlement releases none and records an initiator-visible cause after safe handling; it is never inferred from callback HTTP200.

An initiator may be woken for A Held while B still executes. Its continuation sees A's wake, B's state and the remaining ordinary dependency summary. It may recover A, start C or wait. All wake arrivals coalesce into a single task queue claim while preserving individual event identities; events arriving during a live manager session remain pending for its next session. Returning A cannot mark source completed or unblock its ordinary parent while B runs. Run closure completes only A's carrier, appends A's inbox event, and wakes the source itself. Root `done` remains the only normal completion of its wider goal.

Chain/fanout coexistence is transitional, without retiring them:

- Existing ordinary chain/fanout carriers continue using their exact result/verdict/newest-leg and all-children barrier rules. Do not count workflow carriers as ordinary chain legs or fail an ordinary fanout because a workflow is Held.
- A source task may have ordinary dependencies and run memberships. The ordinary join checks only its ordinary dependency set; a central initiator readiness predicate combines that join with pending workflow inbox events. A hold or individual return is an event wake even when other dependencies are running. A routine join is not permission to issue `done` while a run remains outstanding.
- Starts from an eligible manager decision can coexist with earlier outstanding work, but one result contains one decision kind: a new start batch or a control or ordinary delegation, never implicit mixed side effects. A later workflow wake provides the next session in which the manager can start more work. A dormant source without pending events is not busy-polled to create additional runs.
- If an initiator has an active fanout while handling a workflow event, do not clear its fanout state at manager entry. Preserve it until its real join; similarly preserve active chain state. Event context and join context are separately attributed. A workflow-control decision does not advance/cancel an unrelated chain.

Concrete integration: extend closed `NextStep` parsing/serialization in `runtime/models.py`; route these decisions before ordinary v2 dispatch spending in `run_step._consume_completion_report` (currently line 2805), bound to immutable result-row identity. Put workflow bookkeeping in a new workflow-owned continuation owner, with a small orchestrator bridge; do not expand run_step into another engine. `_enqueue_parent_if_waiting` delegates workflow carrier events to that bridge and otherwise retains existing behavior. Manager-entry dispatch (including fanout entry at run_step ~1608) and `_build_agent_prompt` (4546) consume bounded event context without clearing an unfinished ordinary join. Startup recovery reconstructs pending outbox/consumption receipts and outstanding membership; it never launches a second owner for a live session. Existing Pause/cancellation/authority envelopes apply at the same admission points. Changes to these load-bearing owners need independent review and scoped QA.

### Shared dispatch terminality (S6a)

At the round-2 source pin, `runtime/orchestrator/task_terminal_readers.py:68` owns `_child_landed_terminal_report`; lines 92–103 admit an exact current-session completed report but exclude only `workflow_start`. Its facade `runtime/orchestrator/run_step.py:5683` feeds parked-parent entry (`:1450`), chain release (`:5798`/`:5812`) and sibling/fanout release (`:5864`). `runtime/orchestrator/task_pause.py:56` uses that facade for delegated eligibility; `runtime/orchestrator/task_wait_readers.py:13`/`:71` imports the shared reader directly, and `runtime/daemon/routes/tasks.py:537` serves the derived child-wait projection. A local run_step-only guard would leave these readers inconsistent.

S6a owns one shared, read-only terminality rule: a genuine `completed` **callback** is not necessarily a completed **task**. `workflow_start`, `workflow_control` and `workflow_wait` never supply dispatch-terminal evidence, including during refusal/consumption lag or after their last run returns; only the initiator's later ordinary final decision may close it. For @2 initiators, any unfinished owned run or ordinary dependency also prevents an otherwise completed report from standing in for final task completion. The workflow-owned dependency observer uses the same coherent snapshot and bounded memberships as the task/result read; absent storage preserves legacy behavior, while unavailable/incoherent evidence stays nonterminal (and read projections report unavailable), never “no dependencies.” Readers do not consume decisions, acknowledge inboxes, enqueue work or install storage. Persisted genuine terminal states keep existing cancellation/failure semantics; workflow callbacks must never write a completed task state themselves.

Ordinary `delegate`, `fanout` and `parallel` callbacks likewise open more work and never supply dispatch-terminal evidence. Their manager child remains behind the enclosing fanout/chain barrier until its task row reaches a real terminal status; that transition re-evaluates the parent barrier. This includes a manager in a `then` leg and legacy JSON-in-summary decisions. No audit-row or active_chain/active_fanout JSON changes are needed.

Keep THR-211's ordinary completion-status-lag behavior: an ordinary final `done` with no outstanding dependencies may count before session finalization; retain exact task/agent/current-SID authentication, malformed/blocked refusal and fingerprint-absence-only legacy fallback. Do not turn a modern nonterminal report into a task-wide newest-row fallback. All parent entry/chain/fanout release, Pause delegated eligibility and child-wait reads use this shared recognition. S6a also updates `task_pause.eligible` and the new continuation bridge for the initiator's own readiness: pending addressed events can admit one initiator session while another run executes, subject to Pause/current ownership, without declaring that task terminal to its parent. Ordinary join readiness still requires the ordinary dependency barrier; inbox readiness is a separate reason to continue, never a reason to release the enclosing chain. Final `done` rechecks dependencies under its write/admission fence to close the read-to-action race. The regression/evidence cases below belong to S6a before public @2 admission.

## 5. R1 independent delivery

**R1a/b/c can ship before the redesign as one independent bug-fix unit**, after overlapping TASK-16625 work. It remains Start@1, one run/fixed assignments/old return semantics; its docs and prompt must describe those limitations honestly. It does not claim chain replacement or R3–R7 support. No genuine Coding pilot is authorized by merging it.

R1a: remove only the `dispatched_from_thread_id is None` ancestry refusal in `_ordinary_source` (`runtime/workflows/sequential_start.py:199–207` at the round-2 pin). Retain actual ordinary task, manager ownership, same-team ancestry, no cancellation, bounded/cycle-free ancestry, current genuine SID/result, Pause, host settlement and existing @1 no-concurrent-child guards. Thread origin is metadata, not task-session authority. **Also add the missing ordinary terminal thread tail to @1 return; it does not exist today.** `runtime/workflows/sequential_engine.py:554–587` closes the source and carrier; `runtime/workflows/sequential_dispatch.py:826–861` commits that return then calls `runtime/workflows/sequential_return.py:57–76`, which only rebuilds histories and wakes the ordinary parent. `runtime/orchestrator/run_step.py:5731` exits that parent helper for a root. Restart `runtime/workflows/recovery.py:115–128` rediscovers terminal returned sources and calls the same sequential return owner. R1a must extend that owner, not assume the ordinary completion path ran.

The existing terminal facade is `runtime/orchestrator/run_step.py:6115` (`_maybe_post_thread_followup`): it rereads actual terminal status, evaluates composed-thread archive eligibility (`:6195`), then handles root-only original thread/revisit ancestry and dispatcher lookup (`:6198–6255`). Its SYSTEM marker writer is `runtime/orchestrator/task_thread_posting.py:10`, with completed-marker append at `:55–63`, separate cap/mint at `:83–101`, and queue publication at `:103–135`. The existing marker/serialization precedent is `the retired old Coding progression provider:491–525`, **not** the sequential path. Reuse those ordinary terminal/marker contracts without importing Coding progression. The return owner must pass the supplied restart queue's thread queue through an adapter, as that precedent does; no new live queue is created.

R1a delivery/restart cases, all after complete-reader authorization of the committed return:

- No matching marker: rebuild histories/request the ordinary parent wake, then serialize the persisted-terminal check, bounded original-thread lookup and marker check with the existing DB lock before invoking the terminal facade. The SYSTEM marker is keyed by the actual terminal source task ID and actual terminal status in that original thread; do not key it by run ID or by the ancestor task. No tail fires for a parked/nonterminal source. A root/revisit-root follows its original thread; a non-root source with a thread-originated ancestor wakes its parent and does not post a root followup for that ancestor.
- Duplicate delivery, including a concurrent return notification: the lock and stored marker prevent a second completed SYSTEM message, cap extension or invocation mint. Repeated history/parent wake requests retain their existing idempotency. Composed-thread archive evaluation remains available for terminal sources even when a marker exists, using `runtime/infrastructure/thread_archive.py:111` and its existing fresh archive admission; it is not a new resolution rule.
- Restart after return COMMIT but before the tail: `returned_run_ids` (`sequential_return.py:46`) and `recovery.rediscover_returned` find the terminal source even though nonterminal startup scans omit it, and run the same guarded tail. Restart after the marker, including a crash before cap/mint or queue publication, **retains the partial tail and does not append/remint it**. A marker is evidence of an attempted ordinary tail, not proof the dispatcher ran. Existing startup reaps orphaned pending TASK_FOLLOWUP tokens (`runtime/daemon/__main__.py:620–631`); do not invent automatic redelivery or claim exactly-once eventual thread delivery. Marker-only, pending, settled and restart-failed invocation states remain inspectable under existing thread semantics. Unreadable/over-budget marker evidence refuses another tail, never treats uncertainty as absence.

**R1 remains independently shippable only with this R1a return/marker work and its duplicate/restart cases included.** It preserves @1's source-terminal behavior and the existing partial-tail limitation; it does not depend on @2 inbox/schema/control work. R3/R7 initiator-only hold/return wakes and moving thread-final bookkeeping to the initiator's eventual ordinary `done` belong to post-sign-off S5/S6. They are explicitly excluded from independent R1. A stronger thread partial-tail repair/redelivery contract is not part of either proposed change and needs a separately commissioned scope.

R1b: add a bounded task-session discovery endpoint in a **separate router** (proposed `GET /workflows/sequential/start-context?session_id=...`, optional exact definition selector). It returns supported bundled definitions, agent-readable role responsibilities, full definition/ABI pins, current saved settings generation/digest, admission, defaults, limits and finite unavailable causes for the caller's own permitted scope. It derives task/principal from the session registry, requires a live ordinary manager task and fresh current authority, refuses browser/bearer/foreign/recovery/thread audiences, and grants no configuration writes or start effect. Keep Founder projection routes unchanged. This is a new narrowly scoped audience, not weakening their bearer requirement; its exact authority contract needs the normal protected-boundary review.

Add `happyranch workflows sequential start-compose --org ORG --session-id SID --from-file ABS --json`: a read-only composer. Input holds stable key, bounded request/inputs and lower limits; it reads start-context and emits the closed genuine `workflow_start` decision for the agent's **own FINAL report-completion**. It does not POST a run, produce a fake result or invoke the callback itself. Preserve composed bytes/pins; stale settings returns a conflict, never silently adopts a different generation on retry. Add `workflow_start` to `capabilities.build_capabilities_prompt` only for eligible managers, with availability, composer and settlement/legacy limitations. Worker self-only prompts continue to refuse it. Prompt coverage is the task-owner decision path; there is no need to add task-only workflow decisions to thread/wake/dream prompts.

R1c: generalize `sequential_release` to a literal **bundled manifest** indexed by definition identity+version with exact file/source/definition/ABI pins, resource size and package provenance. A generic selector admits any supported bundled sequential definition in that manifest, with installed registration, Allowed settings, current authority and actual native attachment checks. It must not contain an `if identity == Coding` live gate. Bundled catalog data changes require normal reviewed source delivery; “bundled” does not mean an arbitrary file or fixture path. `coding.v1.json` is the retired legacy grammar, not a newly admitted sequential definition. `sequential_venue` still isolates noncatalog disposable fixtures from a live home. Keep the legacy Coding fresh-start fence atomic with new public selection; do not resurrect old starts. TASK-16625 A2's catalog registrar is the owner to extend **after A2/A4 merge**, not a competing catalog.

## 6. Coding inventory and target placement

The inventory is mechanical, not a remembered list. Receipts and exact argv are in `inventory-command-receipts.json`; `module-inventory.json` contains symbols/tables/formats. Re-run from the pinned worktree, writing outside the repo. Principal discovery commands were:

```sh
rg --files runtime/workflows runtime/infrastructure runtime/daemon/routes cli/commands scripts web/src docs runtime/skills
ls runtime/workflows/sequential_coding_*.py runtime/workflows/sequential_repository_*.py runtime/workflows/*coding*.py
rg -n -i 'coding|repository.subject|repository.preflight|repository.bind|repository.resolve|finaliz|final.observation|witness|merge.evidence' runtime/workflows runtime/infrastructure/workflow_sequential_schema.py runtime/infrastructure/workflow_coding_schema.py runtime/daemon/routes/workflow_sequential.py runtime/daemon/routes/workflow_sequential_tasks.py cli/commands/workflow_sequential_transport.py cli/commands/workflow_sequential_finalize.py cli/commands/workflow_sequential_final_journal.py cli/commands/workflows.py web/src/features/workflows web/src/lib/api/workflowSequential.ts scripts/setup_sequential_coding.py
rg -n 'workflow-(sequential|coding)-[a-zA-Z0-9_@-]+' runtime/workflows cli/commands/workflow_sequential_transport.py runtime/skills/bundled/start-task/SKILL.md
rg -n 'CREATE TABLE|CREATE INDEX|UNIQUE|CHECK|ALTER TABLE|source_task_id|active_visit|definition_id' runtime/infrastructure/workflow_sequential_schema.py runtime/infrastructure/workflow_coding_schema.py runtime/infrastructure/workflow_task_ownership.py
rg -n 'sequential_coding|sequential_repository|sequential_release|coding_authority_history|workflow_sequential_finalize|workflow_sequential_transport' runtime cli scripts web tests
rg -n -i 'sequential|workflow_start|workflow.coding|coding.workflow|held|D2|exact.head' AGENTS.md CLAUDE.md runtime/skills protocol docs/agent-guides docs/runbooks docs/specs
```

`protocol` exists but `protocol/skills` does not; bundled skills are under `runtime/skills/bundled`. `CLAUDE.md` is a tracked symlink to `AGENTS.md`; update its target once. Every inventory receipt is below 1 MiB; no gzip was necessary. Inventory text may include retired tests as **discovery evidence only**, never a supported execution venue.

Disposition vocabulary: **remove** means detach from all new generic progression/admission paths; delete source only after its historical consumers are proven absent. **relocate to role brief** means the agent performs the action/check with existing tools and reports evidence; it does not move into a new runtime “Coding plugin.” **keep for history** means old grammars/bytes/readers and genuine replay/cancel/settlement only, never fresh start. **keep generic** means no engineering-specific semantics.

### Storage, transport, UI and release inventory

| Surface (all members listed or mechanically expanded below) | Disposition | Rationale / exact target |
| --- | --- | --- |
| `workflow_seq_schema_versions`, `workflow_seq_definitions`, `workflow_seq_settings`, `workflow_seq_settings_operations` and all their pin/snapshot/request/receipt columns | Keep generic; version schema and fresh definition ABI | Definition bytes, settings pins and original save custody remain. Old settings are never rewritten into new overrides. |
| `workflow_seq_runs`: all source quartet, start bytes/digest/key, original limits, carrier, definition/settings pins | Keep generic; relax singleton source/source-result constraints in schema2 and add versioned assignments/wait membership | Many runs per task/result. Do not mutate original admission bytes. |
| `workflow_seq_runs.state`, `active_visit_id`, `epoch`, `content_returns`, visit/event counters, CAS/last-event | Keep generic with versioned state/counter semantics | Old @1 meanings remain in history; @2 uses three states plus outcome, held cursor and generic node counters. Remove three-epoch/two-return global interpretation for @2. |
| `workflow_seq_visits`: task/principal/SID/result, ordinal/predecessor, selection bytes/digest, state/selected; outputs: slot/contract/epoch/provenance/content/recipients | Keep generic | One outstanding task per run, immutable provenance and addressed data. New attempts append, never overwrite old principal/result. |
| `workflow_seq_visits.verified_checks_bytes` | Keep for @1 history; new runs retain only generic shape/provenance/native-settlement checks | No code-review/QA/merge claims promoted to trusted engine evidence. |
| `workflow_seq_evidence.kind=preflight,review,qa,intent,action,observation` and their payloads | Keep for history; relocate repository/PR semantics to role outputs | `observation` also carries business holds; split generic hold events from old domain records without reinterpreting bytes. No new subject/merge evidence rows. |
| `workflow_seq_evidence.kind=terminal,outer` and native identity/digest columns | Keep generic | Genuine lifecycle settlement is not engineering policy. |
| `workflow_seq_events` kind/CAS/causal-result/operation/prior-digest bytes; `workflow_seq_outbox` visit-queued/run-return | Keep generic, extend with hold/control/wake/consumption and nullable genuine no-result causes | Durable restart-safe continuation and no forged result. Existing append-only triggers retained/versioned. |
| Native `tasks.active_chain`, `active_fanout`, `block_kind`, `blocked_on_job_ids`, note, model/effort columns; native ownership marks | Keep generic with unchanged existing column meanings | New run dependencies use normalized tables, not overloaded notes/job IDs. Add source wait-set ownership format explicitly, not a renamed old owner value. |
| `workflow_coding_mappings` (all mapping/generation/principal/key/digest/bytes/time columns), `workflow_coding_runs` (mapping/CAS/revision/state/attempt/event), `workflow_coding_attempts` (stage/assignment/task/SID/result/submission/review/state/scope), `workflow_coding_events` (event kind, native/final/merge/control history bytes) | Keep for history | Legacy engine tables are already on the compatibility path; no destructive drop or conversion, even if new sequential tables are absent. |
| Shared `workflow_instances`, submissions/review requests, admission/authorization records, template/release/settings/artifact tables consumed by old Coding readers | Keep for history or their non-Coding generic consumers | Do not remove shared document workflow data because a Coding producer is retired. Exact shared schema is checked by `workflow_coding_schema.py`. |
| `runtime/infrastructure/workflow_coding_schema.py`, `workflow_task_ownership.py`, `workflow_sequential_ownership.py`, `workflow_schema.py`, `workflow_schema_load.py` | Keep generic coordination and old-history validation; change only explicit schema2 dispatch | Generic Database stays workflow-free. Preserve parts 2–7, FK checks and existing budgets. |
| `/workflows/sequential/repository-resolve`, `/repository-bind`, `/repository-preflight`, `/final-manager` in `workflow_sequential_tasks.py` (U4c/U7) | Remove for new runs; keep old selected-task history/replay only where actually needed | No daemon repository/subject/final selection service for new Coding. No agent may discover that route as new execution support. |
| `runtime/daemon/routes/workflow_sequential.py` definitions/settings/runs/task-link GETs; settings PUT/original-operation GET | Keep generic; add plural task links/new state and assignment projections | Founder configuration reads retain authentication and original-save recovery. New manager discovery is a separate audience. Remove Coding exception imports from new projections. |
| `sequential_task_transport.py` | Keep generic addressed own-task read; detach Coding Final/subject selection | New task-session scope remains current and narrow. |
| CLI `workflows sequential repository-resolve`, `repository-bind`, `repository-preflight`, `finalize`; `workflow_sequential_transport.py`, `workflow_sequential_finalize.py`, `workflow_sequential_final_journal.py` | Remove from fresh generic CLI; keep legacy adapters/replay where original contracts require | Repository preflight and guarded merge become agent tool usage, not workflow verbs. Preserve uncertain original effect records. |
| `workflow_final_local.py` shared Final core; legacy Coding adapter/catalog/mapping/run transports retired | Keep shared Final core and current sequential consumers; no legacy Coding command remains | Preserve original uncertain action records. Ordinary guarded merge retains its independent authority and expected-head checks. |
| `sequential_release.py` hard-coded Coding digests/resource size/selectors | Keep generic manifest selector; retain old pin records for history | Active release pins become per-bundled-definition data; old start fence stays. |
| `builtin_templates/coding.v2.json` and current v3/DraftReview resources; old Coding v1 package/readers removed by cleanup B | dormant stored v1 bytes keep for history; publish new generic Coding definition version 3 | Do not edit old released bytes/digests. New v3 role responsibilities replace the stale all-four-role preflight text in v2; no historical rewrite. |
| TASK-16625 `sequential_builtin.py` catalog/automatic registration | Keep generic; extend after A2/A4 | No duplicate registrar; no automatic settings/roles/Allow. |
| `scripts/setup_sequential_coding.py`; `setup_sequential_venue.py`; the retired legacy Coding tool; the retired legacy Coding tool; install/migration scripts | Keep history/offline compatibility; rename/generalize fresh bundled-definition setup owner in a later unit | New generic catalog setup has definition selector, no repository/SHA/merge policy. Fixture setup stays disposable-only; old Coding script is not a live agent tool. |
| `SequentialWorkflowsPage.tsx`, `SequentialSetup.tsx`, `SequentialCommon.tsx`, `strings.ts` | Keep generic; render roles/defaults/assignment/state from definition data | Remove Coding-only readiness/merge narratives for new runs; keep Disabled/setup/admission distinctions. |
| `SequentialRunDetail.tsx` Coding change/assessment/merge/witness sections | Remove for new runs; keep clearly versioned history renderer | New outputs are attributed agent reports; no engine “verified merge” badge. Show hold/cause/actions/initiator and run assignment history. |
| `web/src/lib/api/workflowSequential.ts`, `web/src/lib/workflowSequentialView.ts`, hooks, types, design-system real/mock providers, shared `SequentialTaskBanner.tsx`, task detail | Keep generic; plural runs and new state/history projections | Multiple run links cannot use a singular task banner result. Keep original-save recovery and stale-response guards. |
| `web/src/features/settings/SettingsPage.tsx`, `web/src/features/settings/sections/CodingSection.tsx`, legacy coding settings API/links | Keep history/original-save recovery, pointer to generic Workflows | No new run or founder exception-control button. Both locales and mobile/desktop parity required for changed copy. |
| `runtime/daemon/pr_ci_merge.py`, `scripts/verify_guarded_merge_cli.py`, ordinary existing guarded merge tools | Keep existing engineering tool outside workflow | Final role uses it under its actual live authorization and exact reviewed head; no engine calls/imports. No guard weakening. |

### Where exact-commit discipline goes

Publish `runtime/workflows/builtin_templates/coding.v3.json` under the new generic definition ABI. Its **develop node responsibilities** require the actual authorized repository, base SHA1, worktree/scope preflight before editing, actual branch/head/PR, evidence and spent allowances. Its **review node responsibilities** require own exact-head fetch, author/contributor independence, explicit APPROVE/REQUEST_CHANGES/BLOCK, reviewed head and findings. Its **QA node responsibilities** require own same-head fetch, actual supported verification and PASS/REVISE/BLOCK with evidence limits. Its **final node responsibilities** require matching developer/reviewer/QA heads, required literal lints, existing guarded non-admin expected-head merge, and remote MERGED/full commit/time observation or a causal hold. These are agent responsibilities, carried verbatim in the generated node brief under authored data, subject to trusted instructions.

All four nodes output a generic bounded JSON object with their own repository/base/head/PR/evidence fields described in the Coding contract/role brief; the engine validates generic JSON size/shape and declared outcome only. Review/QA/head agreement and remote truth are assessed by those agents, not parsed as workflow capabilities. Correction edges select fresh output versions and invalidate dependent references generically; the final agent checks that the new evidence concerns the new head. `docs/agent-guides/contracts/coding-workflow.md` becomes the canonical current role-output convention; the bundled start-task skill documents the generic callback plus a clearly agent-owned Coding responsibilities section. Existing engineering charters/KB and guarded helper retain their exact-head/review/QA rules. Do not move merge into a new daemon adapter or replace a witness with an equally special engine-side JSON validator.

The engine still pins definitions/settings/assignments, binds genuine task/SID/INTEGER result, enforces data recipients and native settlement, and refuses stale output selections. It **does not guarantee** that agent-reported Git heads agree, review is semantically adequate, QA was really performed or the reported remote merge occurred. Generic Finished/completed means the final declared result was accepted and settled, not an independently verified repository merge. That loss of engine assurance is explicit in EM230 and must appear in UI, PRD and acceptance criteria.

## 7. Compatibility and TASK-16625 sequencing

No live migration is authorized here. The empty sequential-run starting state makes source changes to constraints, fresh schema definitions and new command/definition ABIs feasible without converting a live run. It does **not** authorize changing legacy Coding/document rows or generic native columns. Preserve historical grammars, row identities, exact bytes, unknown effects and original-save lookup. New definition versions are append-only; old pins are never repointed.

Proposed schema2: rebuild only affected sequential tables under the existing verified-backup/owned installer transaction, retaining old rows/IDs/bytes; relax source-task/source-result uniqueness; retain unique start operation identity including actor/task scope; add assignment snapshots/generations, held cursor, node counters, controls, source wait-set membership and inbox consumption. Keep one selected outstanding step per run. Use explicit engine version to interpret @1 run/event/state/epoch semantics and @2 semantics; do not silently reinterpret `epoch` or `verified_checks_bytes`. Prefer new @2 columns/tables over overloaded old fields. Native task model columns already exist and are reused unchanged. Record schema references/immutability triggers/indexes and both fresh/upgraded reference layouts together.

If sequential tables are absent: the future supported automatic initializer can create schema2 directly. If schema1 is installed but has **zero runs**: verify backup and exact definitions/settings/original-save preservation before a schema2 upgrade. If any @1 run/history exists: preserve it under its original reader and runtime replay/cancel/settlement path; implement and review an explicit history-preserving schema upgrade before admitting @2, or refuse upgrade visibly. Do not drop a family, fake completion or assume “no live runs” means no historical rows. Backout disables new @2 admission and drains/preserves admitted runs; it cannot run an older binary that cannot read schema2. No automatic restore/downgrade is proposed.

TASK-16625 remains unchanged and owns A1 PR1561, then A2, then A4. Its actual recalled brief identifies prior merged prerequisites and retained worktree/verification gaps; this task does not touch its branch, worktree, jobs or PR. Its split file's broad closed set remains a design reference, not proof all units are merged. **All overlapping redesign units start after TASK-16625 A4 merges**, freshly fetched and re-pinned. This intentionally includes documentation overlap and prevents a new schema/catalog from invalidating A4 qualification while it is in flight.

| Automatic-setup unit | Overlap with this plan | Required sequence |
| --- | --- | --- |
| A1 / PR1561 | `runtime/workflows/authority.py`, `profile_coordinator.py`, `coding_native_history.py`; `runtime/daemon/org_state.py`, `state.py`, `sessions.py`, `host_supervisor.py`; setup/install scripts; `scripts/test-workflow-schema-load.sh`; AGENTS/runbooks/runtime docs | A1 → A2 → A4 → R1 and redesign owners. Preserve positive org-access fencing/native writer custody unchanged. |
| A2 | `runtime/infrastructure/workflow_schema.py`, `workflow_task_ownership.py`; `runtime/daemon/routes/orgs.py`, `org_state.py`; new `runtime/workflows/sequential_builtin.py`; `scripts/setup_sequential_coding.py`; schema shell; bundled start-task; reusable contract/U7/U9/setup/storage/cutover docs | A2 → A4 → schema2/catalog/skills units. Extend its registrar; do not add another bootstrap path. |
| A4 | `runtime/infrastructure/workflow_sequential_bootstrap.py`, `workflow_schema.py`, `database.py`; `runtime/daemon/workflow_setup_status.py`, `state.py`, `org_state.py`, `__main__.py`; `profile_coordinator.py`; schema/timing shell; AGENTS/lifecycle/storage/cutover/U7/U9/setup docs | A4 → schema2 automatic upgrade/references and all dependent mounts. Generic Database remains workflow-free. |
| Already merged A3/I1/I2 contracts | Setup status views/types/providers/banner/locales, integrity/install/load history and docs | Retain unavailable/absent distinction, full install/daily physical checks, load parts 2–7 and cumulative budgets. |

Retain automatic setup's 32M ordinary SQL work, separate A/B/C 2M allowances, five-second per-read deadline, row/byte/traversal limits, verified backup/unchanged-on-failure, new org vs existing org distinction and all-org first-load startup ≤10 seconds. New memberships/inbox/history add actual work; indexed selection and production-shaped sizing must prove it fits. No global workflow hook in Database, raised cap, reduced FK/authority/history predicate or repaired live row is an acceptable shortcut. If TASK-16625 installs storage meanwhile, record the changed fact and use the appropriate supported schema2 path; do not reinterpret the brief as permission to uninstall it.

## 8. Doc/spec/skill parity and PRD v1.1 request

These are future same-unit parity changes, not claims that this design PR rewrites the implementation contracts:

| Document/section | Required change and unit owner |
| --- | --- |
| `docs/agent-guides/contracts/reusable-workflows.md`: Definition/ABI; finite graph; command/result/transition; reducer; brief; bundled data; U2 storage; U3 ownership/admission/lifecycle/start/outer/return; business Held; settings; U7 transport; U9 release; U4c | Add current @2 contracts and historical @1 labels; new states/actions/limits/assignments/plural sources; remove current Coding capabilities. R1, S1–S8 below update only their owned sections. |
| `coding-workflow.md`: built-in definition/current execution, agent-read subjects/defaults, exact-commit/merge sections, sequential cutover | New current role responsibilities and report conventions; explicitly archive old engine and U4–U7 domain witness guarantees. S8. |
| `docs/operations/sequential-coding-cutover.md`, retained reusable-workflow storage contract, automatic-workflow-setup spec | Generic catalog/current schema2 setup, history-preserving upgrade and backout; source/install/admission/acceptance remain separate. S2/S9. TASK-16625's new text is the base. |
| `docs/specs/2026-11-11-sequential-coding-u4.md`, `2026-11-12-sequential-coding-u4c.md`, `2026-11-11-sequential-coding-u5.md`, `u6.md`, `u7.md`, `2026-11-12-sequential-coding-u8.md`, `u9.md` | Top annotations state which new-run behavior is superseded and link this design/current contracts, while preserving delivered historical/evidence text. U6 generic cancellation retained; U4/U4c/U5 domain capabilities historical; U7 generic native transport retained; U8 plural views; U9 manifest selection. Units owning each replacement carry its annotation. |
| U1a/U1b/U2a/U2b/U3 sequential engine/storage/start/return specs; `2026-11-09-sequential-document-witness-u3f.md` | Versioned current vs historical guarantees; generic payload/provenance stays, optional domain-specific witnesses are not required by @2. S1–S7. No bulk historical rewrite. |
| `runtime/skills/bundled/start-task/SKILL.md`: sequential callback, source workflow_start, repository subject/U4c, Coding assessment, LOCAL Final/U7/U9; historical workflow-coding sections | Keep genuine FINAL callback ordering; add @2 start/control/wait; remove new-run repository/finalize verbs/witness claims; preserve history-specific instructions behind actual binding. S3/S6/S8. No `protocol/skills` path exists. |
| Manager decision vocabulary | Actual owner is `runtime/orchestrator/capabilities.py`, used by `run_step._build_agent_prompt`; no standalone bundled manager skill was found. R1/S6 advertise only eligible supported decisions; org manager charter changes belong to EM, not an invented repo manager skill. |
| Bundled `jobs` skill LOCAL Coding-final restrictions | Label historical special-final path and ordinary guarded tool usage without broadening jobs/credential authority. S8 only if its old sequential binding text changes. |
| `AGENTS.md` / symlink `CLAUDE.md`: core/task rules and feature pointers | New source continuation/plural run/role responsibility invariants and current generic setup pointer; no permission change. S6/S8/S9. |
| `docs/agent-guides/contracts/task-orchestration.md`, `orchestrator-contracts.md`, `runtime-and-configuration.md`, features/invariants, project layout | Run dependencies vs native ownership, result-row decision/wake receipt, cancellation/Pause, new owners and startup recovery. S2/S5/S6. |
| THR-356 task-model spec | Add sequential node assignment as a consumer of the same semantics; remove only its current explicit sequential exclusion. S3. |
| `docs/operations/local-ci.md`, Web/CLI guide, OpenAPI snapshot/classification/TS mirror and bilingual workflow strings | Supported direct boundary cases and proof limits; new reads/decisions/states; no added CI lane, no revived Vitest/Python units. S1–S9 as affected. |

Product Lead owns the PRD amendment. Request v1.1 deltas, mapped to v1.0.4:

- Problem/users/flow and F2/AC2: thread-originated ordinary tasks; agent-readable start context/composer/prompt; several runs per task and return to initiator, never root auto-completion.
- F1/F3: generic nodes/roles/responsibilities/assignment, generic bounded outputs/outcomes; bundled manifest for all eligible definitions, still sequential and no definition editor.
- F2/F6/D2/AC5: role defaults vs explicit per-run overrides; per-step model/effort and field-presence semantics; only held settled-step replacement, immutable attempt history and original limits.
- F6/F8/AC8/AC9: exact R4 states/causes, initiator-only wakes, closed actions, failure-without-result, unknown settlement, revision exhaustion and source cancellation. Reverse cancel-only exception handling. Preserve “no automatic retry.”
- F4/F5/AC4/AC6/AC7: remove repository/SHA1/subject/exact-commit/merge capabilities from the engine. Keep agent-owned Coding preflight, exact-head independent review/QA, guarded merge and truthful remote observation as role responsibilities/outputs. State the lost engine guarantee plainly; no daemon repository network activity.
- F7/AC10/AC11/AC12/data provenance: multiple task/run links, assignment/control/inbox history, new state views, historical ABI/schema/backout compatibility and original-save custody. Agent reports vs engine-proven native provenance must be distinguishable.
- Scope/decision record: notifications remain no founder/thread notification; R3 is internal initiator continuation. R2 genuine four-agent pilot, live installation/restart/Allow/roles and final then/fanout retirement remain reserved. PR1252 stays held. No roadmap date or operating authority follows.

## 9. Ordered build units

No unit below is authorized to start merely by this document. EM commissions exact scopes after review/sign-off; R1 is separately permitted once independence and automatic-setup ordering are accepted. Units must fit one dev session; each is a surgical diff. The sets below are **closed**: no wildcard grants. New paths are marked `(new)`. An unlisted required owner causes a scope question before editing. Documentation deltas refer to the exact listed files/sections, not an unlimited doc sweep. Future source drift requires re-pin and exact file reconciliation.

All units with any overlap wait for TASK-16625 A4. Proposed linear order simplifies shared-owner changes; there is no delegation instruction here. Inert units may merge without admitting @2; the generic start gate remains closed until all required readers/owners are present. Each unit carries focused case/proof evidence; **full verification suites run once at that unit's final reviewed head**, not on each correction push. A later code change renews required exact-head review/QA and affected checks; it does not justify repeatedly running unrelated full suites.

| Unit | Closed production/proof file set | Same-unit docs (closed paths) | Dependencies / completion gate |
| --- | --- | --- | --- |
| R1a: thread task ancestry and terminal return tail | `runtime/workflows/sequential_start.py`, `runtime/workflows/sequential_return.py`, `runtime/workflows/recovery.py`; `runtime/orchestrator/run_step.py`, `runtime/orchestrator/task_thread_posting.py` (existing terminal facade/marker contracts only); `runtime/infrastructure/thread_archive.py` (existing composed-terminal evaluation only); `scripts/test-workflow-schema-load.sh` | `docs/agent-guides/contracts/reusable-workflows.md`, `docs/agent-guides/contracts/task-orchestration.md`, `docs/agent-guides/contracts/threads-and-naming.md`, `docs/specs/2026-11-11-sequential-coding-u7.md`, `docs/operations/local-ci.md` | After A4. Remove ancestry refusal and add the missing @1 terminal thread tail, stored-marker duplicate suppression and restart rediscovery cases in section 5. No shared thread contract/schema redesign; no @2 dependency. |
| R1c: bundled catalog start | `runtime/workflows/sequential_release.py`, `runtime/workflows/sequential_builtin.py`, `runtime/workflows/sequential_start.py`; `scripts/test-workflow-schema-load.sh` | `docs/agent-guides/contracts/reusable-workflows.md`, `docs/specs/2026-11-12-sequential-coding-u9.md`, `docs/operations/sequential-coding-cutover.md`, `docs/operations/local-ci.md` | After R1a. Generic literal manifest selector, no new live Allow or legacy start. |
| R1b1: own-task discovery | `runtime/daemon/routes/workflow_sequential_start.py` (new), `runtime/daemon/app.py`; `runtime/workflows/sequential_views.py`, `runtime/workflows/sequential_start.py`; `scripts/test-workflow-schema-load.sh`; `tests/contract/openapi.json`, `tests/contract/route-classification.json`; `web/src/lib/api/workflowSequential.ts` | `docs/agent-guides/contracts/reusable-workflows.md`, `docs/specs/2026-11-11-sequential-coding-u7.md`, `docs/operations/local-ci.md` | After R1c. Read-only authenticated manager context, no start effect. |
| R1b2: composer and prompt | `runtime/orchestrator/capabilities.py`, `runtime/orchestrator/run_step.py`; `cli/commands/workflows.py`, `cli/commands/workflow_sequential_start.py` (new); `scripts/test-workflow-schema-load.sh` | `docs/agent-guides/contracts/reusable-workflows.md`, `runtime/skills/bundled/start-task/SKILL.md`, `docs/agent-guides/web-and-cli.md`, `docs/operations/local-ci.md` | After R1b1. @1 composer and honest manager capability; this completes independently shippable R1. |
| S1: generic ABI, inert | `runtime/workflows/sequential_contracts.py`, `runtime/workflows/sequential_definition.py`, `runtime/workflows/sequential_reducer.py`, `runtime/workflows/sequential_briefs.py`; `scripts/test-workflow-schema-load.sh` | `docs/agent-guides/contracts/reusable-workflows.md`, `docs/specs/2026-11-08-reusable-workflows-u1a.md`, `docs/specs/2026-11-08-reusable-workflows-u1b.md`, `docs/operations/local-ci.md` | After R1b2 and sign-off; @1 remains unchanged; @2 has generic bounded outputs, arbitrary declared bounded outcome tokens and finite node counters. No live start. |
| S2a: schema2/reference, inert | `runtime/infrastructure/workflow_sequential_schema.py`, `runtime/infrastructure/workflow_schema.py`, `runtime/infrastructure/workflow_sequential_ownership.py`, `runtime/infrastructure/workflow_task_ownership.py`; `runtime/workflows/sequential_history.py`, `runtime/workflows/sequential_run_validation.py`, `runtime/workflows/sequential_start_metadata.py`; `scripts/install_workflow_sequential_schema.py`, `scripts/test-workflow-schema-load.sh` | `docs/agent-guides/contracts/reusable-workflows.md`, `docs/specs/2026-11-08-sequential-storage-u2a.md`, `docs/specs/2026-11-08-sequential-storage-u2b.md`, `docs/operations/local-ci.md` | After S1/A4. Versioned reference and preserved @1 rows, new memberships/control/inbox tables. Installation remains separately authorized. |
| S2b: automatic schema2 qualification | `runtime/infrastructure/workflow_sequential_bootstrap.py`, `runtime/infrastructure/workflow_schema.py`, `runtime/infrastructure/workflow_schema_load.py`; `runtime/daemon/org_state.py`, `runtime/daemon/workflow_setup_status.py`; `runtime/workflows/sequential_builtin.py`; `scripts/test-workflow-schema-load.sh`, `scripts/test-daemon-startup-timing.sh` | `docs/specs/2026-11-14-automatic-workflow-setup.md`, `docs/operations/sequential-coding-cutover.md`, `docs/agent-guides/runtime-and-configuration.md` | After S2a. Extend A4 owner, backup/qualification/unchanged-on-failure and size/startup limits; no live install. |
| S3: assignment resolution | `runtime/workflows/sequential_assignments.py` (new), `runtime/workflows/authority.py`, `runtime/workflows/sequential_start.py`, `runtime/workflows/sequential_engine.py`, `runtime/workflows/sequential_settings.py`, `runtime/workflows/sequential_run_validation.py`, `runtime/workflows/sequential_history.py`, `runtime/workflows/sequential_briefs.py`; `scripts/test-workflow-schema-load.sh` | `docs/agent-guides/contracts/reusable-workflows.md`, `docs/specs/2026-11-13-task-model-reasoning-overrides.md`, `runtime/skills/bundled/start-task/SKILL.md`, `docs/operations/local-ci.md` | After S2b. Override/default snapshots and native model columns; @2 still not publicly admitted. |
| S4a: hold/control reducer and writer | `runtime/workflows/sequential_control.py` (new), `runtime/workflows/sequential_business_hold.py`, `runtime/workflows/sequential_contracts.py`, `runtime/workflows/sequential_reducer.py`, `runtime/workflows/sequential_engine.py`, `runtime/workflows/sequential_run_validation.py`, `runtime/workflows/sequential_history.py`; `scripts/test-workflow-schema-load.sh` | `docs/agent-guides/contracts/reusable-workflows.md`, `docs/specs/2026-11-08-sequential-engine-u3c.md`, `docs/specs/2026-11-11-sequential-coding-u4.md`, `docs/operations/local-ci.md` | After S3. No-result and result-rejected holds, controls/CAS/counters/events; inactive public consumer. |
| S4b: generic dispatch/native closure | `runtime/workflows/sequential_dispatch.py`, `runtime/workflows/sequential_document_access.py`, `runtime/workflows/sequential_task_transport.py`, `runtime/workflows/sequential_start.py`; `scripts/test-workflow-schema-load.sh` | `docs/agent-guides/contracts/reusable-workflows.md`, `docs/specs/2026-11-08-sequential-engine-u3d1.md`, `docs/specs/2026-11-08-sequential-engine-u3d2.md`, `docs/specs/2026-11-09-sequential-document-witness-u3f.md`, `docs/specs/2026-11-11-sequential-coding-u7.md`, `runtime/skills/bundled/start-task/SKILL.md` | After S4a. @2 composes generic outputs/native proofs only; detaches domain capability branches for @2. Keep @1 history path. |
| S5: inbox, multi-run admission and return | `runtime/workflows/sequential_initiator.py` (new), `runtime/workflows/sequential_start.py`, `runtime/workflows/sequential_engine.py`, `runtime/workflows/sequential_return.py`, `runtime/workflows/sequential_dispatch.py`, `runtime/workflows/sequential_history.py`, `runtime/workflows/sequential_run_validation.py`; `runtime/infrastructure/workflow_task_ownership.py`; `scripts/test-workflow-schema-load.sh` | `docs/agent-guides/contracts/reusable-workflows.md`, `docs/specs/2026-11-09-sequential-engine-u3e1b-i.md`, `docs/specs/2026-11-09-sequential-engine-u3e1b-ii.md`, `docs/specs/2026-11-09-sequential-engine-u3e2.md`, `docs/agent-guides/contracts/task-orchestration.md`, `docs/agent-guides/project-layout.md` | After S4b. Batch admission, source wait sets, source settlement release of every run, durable wake+consumption. No public @2 without S6/S7. |
| S6a: decision continuation integration | `runtime/models.py`; `runtime/orchestrator/workflow_continuation.py` (new), `runtime/orchestrator/run_step.py`, `runtime/orchestrator/task_terminal_readers.py`, `runtime/orchestrator/task_pause.py`, `runtime/orchestrator/task_wait_readers.py`, `runtime/orchestrator/capabilities.py`, `runtime/orchestrator/orchestrator.py`; `runtime/daemon/routes/tasks.py`; `runtime/infrastructure/database.py` (`Database.admit_task_completion_callback` only), `runtime/infrastructure/db/tasks.py` (`set_task_executor_pid_if_current` only), `runtime/daemon/org_state.py` (continuation seam attachment only); `tests/contract/openapi.json`; `cli/commands/workflow_sequential_start.py`; `runtime/workflows/sequential_initiator.py`; `scripts/test-workflow-schema-load.sh` | `docs/agent-guides/contracts/reusable-workflows.md`, `docs/agent-guides/contracts/task-orchestration.md`, `docs/agent-guides/orchestrator-contracts.md`, `runtime/skills/bundled/start-task/SKILL.md`, `AGENTS.md`, `docs/operations/local-ci.md` | After S5. Shared terminality for enclosing parent chain/fanout, Pause, read projections and initiator join/event readiness; preserve THR-211 ordinary lag. Closed start/control/wait and exact result-row dispatch; no source auto-completion. Reconcile `CompletionBody` served alternatives (`runtime/daemon/routes/tasks.py:1159–1162` at the round-2 pin) and OpenAPI snapshot here, not deferred to S7a. R9 amendment: wait-set callbacks retain ordinary admission/v2/replay, with one attached workflow-owned result/effects/consumption seam after result/attempt insertion and before native COMMIT (absent/false/error rolls back); PID publication extends both legacy predicates without changing the stored mark. Required hosted checks unchanged. |
| S6b: cancellation and terminal initiator | `runtime/workflows/sequential_control.py`, `runtime/workflows/sequential_run_validation.py`, `runtime/workflows/sequential_cancel.py`, `runtime/workflows/sequential_cancel_owners.py`, `runtime/workflows/sequential_cancellation_tail.py`, `runtime/workflows/sequential_mixed_cancel.py`, `runtime/workflows/sequential_mixed_history.py`, `runtime/workflows/sequential_legacy_cancel.py`, `runtime/workflows/sequential_initiator.py`, `runtime/workflows/sequential_dispatch.py`; `runtime/orchestrator/workflow_continuation.py`; R2 minimal `runtime/daemon/routes/tasks.py` wait-set classification; `scripts/test-workflow-schema-load.sh` | `docs/agent-guides/contracts/reusable-workflows.md`, `docs/specs/2026-11-11-sequential-coding-u6.md`, `docs/agent-guides/contracts/task-orchestration.md`, `docs/agent-guides/contracts/runtime-lifecycle.md` | After S6a. R6 closed-set amendment adds the native-origin first fence and complete resulting-state grammar; existing S4a result-owned control/finish bytes and authentication stay unchanged. No schema change or new event kind. Every owned run fenced; original native owners/unknown facts preserved; @1 and legacy cancellation unchanged. |
| S7a: generic projection/API | `runtime/workflows/sequential_views.py`; `runtime/daemon/routes/workflow_sequential.py`, `runtime/daemon/routes/workflow_sequential_start.py`; `web/src/lib/api/workflowSequential.ts`, `web/src/lib/api/types.ts`, `web/src/lib/workflowSequentialView.ts`; `web/src/hooks/workflows.ts`; `tests/contract/openapi.json`, `tests/contract/route-classification.json`; `scripts/test-workflow-schema-load.sh` | `docs/agent-guides/contracts/reusable-workflows.md`, `docs/specs/2026-11-12-sequential-coding-u8.md`, `docs/agent-guides/web-and-cli.md` | After S6b. Versioned plural links/state/assignment/history contract; no browser initiation/control. |
| S7b: generic UI | `web/src/features/workflows/SequentialWorkflowsPage.tsx`, `web/src/features/workflows/SequentialSetup.tsx`, `web/src/features/workflows/SequentialRunDetail.tsx`, `web/src/features/workflows/SequentialCommon.tsx`, `web/src/features/workflows/strings.ts`; `web/src/shared/workflows/SequentialTaskBanner.tsx`; `web/src/design-system/providers/_real-workflows.ts`, `web/src/design-system/providers/_mock-workflows.ts`; `web/src/lib/i18n/locales/en.ts`, `web/src/lib/i18n/locales/zh-CN.ts` | `docs/specs/2026-11-12-sequential-coding-u8.md`, `docs/agent-guides/web-and-cli.md` | After S7a. Attributed generic outputs/hold/run links; old history retains explicit label and original-save recovery. |
| S8a: Coding as role data | `runtime/workflows/builtin_templates/coding.v3.json` (new); `runtime/workflows/sequential_builtin.py`, `runtime/workflows/sequential_release.py`; `runtime/skills/bundled/start-task/SKILL.md`, `runtime/skills/bundled/jobs/SKILL.md`; `scripts/test-workflow-schema-load.sh` | `docs/agent-guides/contracts/coding-workflow.md`, `docs/agent-guides/contracts/reusable-workflows.md`, `docs/specs/2026-11-11-sequential-coding-u4.md`, `docs/specs/2026-11-12-sequential-coding-u4c.md`, `docs/specs/2026-11-11-sequential-coding-u5.md`, `docs/specs/2026-11-11-sequential-coding-u7.md`, `docs/specs/2026-11-12-sequential-coding-u9.md`, `AGENTS.md`, `docs/operations/sequential-coding-cutover.md` | After S7b. Generic definition with agent-owned exact-head/merge duties, no runtime policy. Remains Disabled, no role/admission setup. |
| S8b: fresh transport/catalog cutover | `runtime/daemon/routes/workflow_sequential_tasks.py`; `cli/commands/workflows.py`, `cli/commands/workflow_sequential_transport.py`, `cli/commands/workflow_sequential_finalize.py`, `cli/commands/workflow_sequential_final_journal.py`; `runtime/workflows/sequential_start.py`, `runtime/workflows/sequential_task_transport.py`, `runtime/workflows/sequential_views.py`, `runtime/workflows/sequential_release.py`; `scripts/setup_sequential_coding.py`; `scripts/test-workflow-schema-load.sh` | `docs/agent-guides/contracts/reusable-workflows.md`, `docs/agent-guides/contracts/coding-workflow.md`, `docs/specs/2026-11-12-sequential-coding-u4c.md`, `docs/specs/2026-11-11-sequential-coding-u7.md`, `docs/specs/2026-11-12-sequential-coding-u9.md`, `runtime/skills/bundled/start-task/SKILL.md`, `docs/operations/sequential-coding-cutover.md` | After S8a. Fresh @2 paths exclude engineering transports; old selected-history/replay remains. Catalog registration only, no Allow. |
| S9: shared-reader naming and final parity | `runtime/workflows/sequential_acquisition.py` (new), `runtime/workflows/coding_authority_history.py`, `runtime/workflows/sequential_history.py`, `runtime/workflows/sequential_run_validation.py`, `runtime/workflows/sequential_engine.py`, `runtime/workflows/sequential_start.py`, `runtime/workflows/sequential_start_metadata.py`; `runtime/infrastructure/workflow_schema_load.py`, `runtime/infrastructure/workflow_sequential_ownership.py`; `scripts/test-workflow-schema-load.sh` | `docs/agent-guides/contracts/reusable-workflows.md`, `docs/agent-guides/contracts/coding-workflow.md`, `docs/operations/sequential-coding-cutover.md`, `docs/specs/2026-11-14-automatic-workflow-setup.md`, `docs/agent-guides/project-layout.md`, `docs/specs/README.md`, `docs/operations/local-ci.md` | After S8b. Extract only common bounded primitives; Coding authority/history remain legacy. If transitive extraction exceeds this closed set, defer the naming extraction instead of mass-editing all consumers. All final current/history source paths audited. |
Every row includes dev delivery → independent `code_reviewer APPROVE` → scoped **same-head** `qa_engineer PASS` → exact-head `Source Boundary Lint` + `Web Lint (Node 24)` → manager guarded merge. The maker does not approve, QA or merge its work. Design approval is not review/QA of implementation. Generic mechanism and Coding roles both obey this engineering process; workflow definitions cannot waive it. Full suite outputs are reported with exact command/runtime/cwd/head/exit, not inferred from source review.

### Test-authoring evidence plans: four answers per named case group

These are plans, **NOT RUN** in this design. At implementation every changed test/case must be explicitly named in its PR's existing evidence block. Groups can share answers only for the named cases observing one contract; multi-layer cases state distinct risks. Extend existing supported direct shell/production-seam fixtures when appropriate, never the retired Python unit tree. `scripts/test-workflow-schema-load.sh` is an existing supported venue for private storage/direct owner observations, not permission to run its full suites repeatedly or turn it into a live daemon. Nearest retired tests are discovery references only. No new verifier/harness or production test seam is authorized just to satisfy the evidence gate.

| Unit / proposed named cases | 1. Observable contract | 2. Credible regression | 3. Nearest coverage and exact gap | 4. Test-only production seam / proof plan |
| --- | --- | --- | --- | --- |
| R1 `thread_source`, `thread_ancestor`, `direct_thread_refused`, `manager_context`, `foreign_context`, `compose_no_write`, `second_bundle`, `fixture_live_refused` | Admission/refusal and zero writes; exact discovered pins/composed callback; no task from composer | Retain ancestry refusal; read through founder route; branch live admission on Coding; allow fixture on live home | Existing schema shell/catalog/start-context witnesses cover pinned Coding/venue, not supported agent discovery or thread-originated start. Inspect existing case table before extending. Route audience risk differs from catalog selection risk. | No. Real private org/session/route boundaries where authorized; before fix thread case fails intended admission assertion. Mutate actual catalog selector/audience test-side where existing venue supports it; restore bytes and pass. No fake successful authority reader. |
| R1a `thread_root_return`, `thread_ancestor_nonroot_return`, `parked_no_tail`, `duplicate_return`, `concurrent_return`, `restart_before_tail`, `restart_marker_only`, `restart_pending_or_settled_tail`, `composed_archive_recheck`, `marker_read_unavailable` | Actual persisted terminal source/history, one matching SYSTEM marker and at most one cap/mint; original-thread/root attribution; no thread tail while parked or for an ancestor of a non-root source. Restart rediscovery before a marker creates the ordinary tail; after a marker retains partial/pending/settled/restart-failed evidence without remint. Composed archive admission is still evaluated. | Leave sequential return parent-only; call the ordinary non-idempotent tail without marker serialization; scan only nonterminal sources on restart; treat unreadable marker data as absent | Extend `scripts/test-workflow-schema-load.sh` returned-storage cases (round-2 source :6205–6247), which cover absent/malformed storage rediscovery but not a valid thread-originated terminal tail. Existing Coding marker code is a precedent, not sequential coverage. | No. Invoke actual sequential return/rediscovery and ordinary marker writers on a private valid history/thread fixture, with no executor launch. Record the pre-fix missing-marker assertion failure and restored pass; for duplicate/partial cases use a credible marker-check mutation and exact restoration. Inspect rows/invocation IDs, not a mocked successful tail. Queue/tail interruption and concurrency use test-side events. No claim of eventual thread delivery after a partial tail. |
| S1 `generic_outcome`, `json_limit`, `document_limit`, `node_limit`, `bounded_cycle`, `legacy_bytes` | Actual parser/reducer accepts generic data, enforces limits and preserves @1 bytes | Reintroduce code-contract requirement or permit unbounded cycle/oversize | Existing schema/direct pure compiler cases pin @1 six output types/two returns; they do not own @2 grammar | No. Real compile/reduce against fixed literal cases; attributable defect mutation + byte-exact restore/pass. Shape is externally consumed ABI, a legitimate static contract. |
| S2a `two_runs_one_result`, `schema1_preserved`, `empty_upgrade`, `nonempty_upgrade_refused`, `rollback`, `one_outstanding` | Actual installer/reference rows/constraints and preserved bytes/FKs | Leave unique source result or silently overwrite old state/rows | Existing schema shell installation/reference cases own schema1, not @2 multi-source/refusal/preservation | No. Invoke real installer on private DB, intended prechange constraint failure; inject owned preCOMMIT fault test-side, exact restore/pass. Never a test-side DDL reimplementation. |
| S2b `absent_schema2`, `installed_empty`, `installed_history`, `qualification_failure`, `next_load`, `startup_budget` | Actual automatic coordinator backup/phase/no-effect outcomes and first/next load budgets | Qualify after COMMIT, skip original backup, or reinstall on every load | TASK-16625 A4 schema/timing keepers own schema1; extend same matrix with schema2 and unchanged fingerprints | No. Private production-shaped captures and supported timing command in authorized disposable venue; NOT RUN for unavailable venue. Preserve actual SQL/logical charges, no raised ceilings. |
| S3 `role_override`, `default_precedence`, `independence`, `model_omit`, `model_null`, `invalid_pair`, `executor_drift` | Resolved snapshot, created task selection fields/audits and no task on invalid choice | Keep defaults equality; inherit manager model; drop explicit null; omit pre-launch target validation | Existing THR-356 handoff proof observes ordinary legs, expressly excludes workflow; assignment reader cases lack per-run tuple. Creation and launch recheck have distinct drift risk. | No. Real selection/native task owners on private fixtures; intended failure with pre-fix equality/field-drop mutation, exact restore/pass. Actual provider availability unproved without authorized native run. |
| S4a `timeout_no_result`, `bad_shape`, `oversize`, `unknown_outcome`, `unavailable`, `exhausted`, `retry_cas`, `rebrief_history`, `reassign_eligible`, `replay_conflict`, `control_state_action_matrix`, `cancel_never_held`, `cancel_resumed_running`, `stale_hold_event`, `held_retry_replay_running`, `cancel_replay_finished`, `control_cas_race` | Persisted Held cursor/event/zero successor; section 2 state/action/null rules; replay returns original IDs/bytes after transitions; one CAS winner and no losing allocation/counter/cancel effect | Require nonnull event for Running cancel; accept old hold after resume; check current CAS before committed replay; omit writer CAS and apply both controls | Existing business-hold/cancel cases own @1 result+settlement and cancel-only behavior, not @2 nullable controls or Held recovery. Extend the same schema-shell control matrix; never-held vs resumed-Running distinguishes absent history from stale history. | No. Real writer/native observations on private fixtures. Before-fix null-event rejection, or a credible event/replay/CAS guard mutation, must fail the named persisted-state/ID assertions; restore exactly and pass. Use test-side barriers for competing controls and cancel-vs-settlement; no live cancellation or mock reducer implementing the contract. |
| S4b `native_before_outer`, `failed_session_closed`, `generic_json`, `no_coding_witness`, `private_recipient` | Real acceptance/output rows cannot precede positive closure; generic outputs need no domain witness; current disclosure remains scoped | Move acceptance before outer proof, leave @2 Coding branch, disclose nonrecipient | Existing sequential dispatch/document/native fixtures own @1 settlement/witness composition, not generic @2 acceptance. Lifecycle and disclosure are separate risks. | No. Existing authorized direct production seam only; any genuine multi-process/native venue not available is NOT RUN. Source/static evidence cannot establish closure behavior. |
| S5 `batch_all_or_none`, `source_outer_all_runs`, `hold_A_run_B`, `return_A_run_B`, `duplicate_wake`, `crash_before_ack`, `crash_after_ack` | Exact memberships/carriers/results; each obligation consumed once logically; source nonterminal while siblings execute | Release first run only; complete source on return; acknowledge queue as delivered | Current return shell checks source completed and parent's wake; no multi-run/source inbox. Retain those @1 history expectations, add @2 independently. | No. Real transaction/queue admission with deterministic test-side failure between actual commits. Attributable before-fix failure or credible ack mutation, exact restoration/pass. No sleeping race oracle. |
| S6a `control_result_binding`, `workflow_wait`, `done_outstanding_refused`, `fanout_not_joined`, `chain_preserved`, `manager_event_race` | Genuine result-row decision effects/feedback, correct task claim and unchanged ordinary join state | Key effect to audit ID; clear fanout on event wake; let workflow carrier advance chain | Existing ordinary chain/fanout/THR-211 keepers observe ordinary terminal joins, not early workflow events. Only extend a documented direct seam; retired unit mocks are not a venue. | No. Actual consumer boundary/private tasks where existing support permits; no successful mock dispatcher implementing the contract. Concurrent claim cases require bounded barrier/event control test-side. Otherwise PROOF NOT RUN with exact missing capability. |
| S6a shared terminality: `control_live_chain_child`, `wait_live_fanout_child`, `sibling_finishes_run_B_live`, `pause_live_initiator`, `read_waiting_children`, `initiator_event_run_B_live`, `ordinary_done_lag`, `modern_missing_no_fallback`, `final_done_after_drain` (parameterize control/wait plus start compatibility) | With ordinary parent P, live decision-capable child I and sibling S, I's completed control/wait callback while run B lives cannot advance P's chain, complete its carrier, release fanout or make Pause treat I as terminal when S finishes. Task reads show `waiting_children`; only I's addressed event may admit I, subject to Pause. After all dependencies drain, genuine final `done` releases P once, preserving ordinary completed-result status lag and exact-session evidence. | Retain the current workflow-start-only exclusion in the shared reader; fix run_step alone while leaving the direct read importer; confuse inbox readiness with enclosing-parent terminality; remove the dependency recheck at final done | Existing schema-shell returned-storage/source cases do not observe I as a live ordinary child after control/wait. `scripts/test_task_pause_resume.py::TaskPauseResumeTests.test_resume_releases_own_root_without_sweep` covers ordinary held-root release, not workflow-continuation terminality. Retired THR-211 tests are historical references, not a venue. Extend the supported schema shell's real direct boundaries; parent release, Pause/read projection and initiator admission have distinct consumers/risks. | No. Use real current-session result rows, actual shared reader, parent wake/chain writer, Pause eligibility, child-wait read/serialization and continuation bridge on private fixtures, forbidding provider launch. With @2 parsing available, retain the pre-fix shared exclusion to obtain the intended early-release/projection assertion failure, then restore/pass. Assert persisted chain/fanout/task rows and actual queue IDs, not helper-call counts. Test-side barriers cover sibling/control/claim ordering; an unavailable existing venue means NOT RUN/PROOF NOT RUN, never invented coverage or a new production hook. |
| S6b `cancel_vs_retry`, `cancel_source_all_runs`, `source_failed`, `initiator_unavailable`, `pause_resume`, `unknown_effect_kept` | Cancellation fences every fresh allocation, no revived source, pending addressed inbox and retained unknown native disposition | Enumerate one run only; clear uncertainty on PID absence; wake another manager | U6 mixed-cancel histories cover original single-run graph; new wait-set membership and owner loss are distinct | No. Real cancel writers/private snapshots with commit-boundary fault injection; intended missing-fence failure + exact restore/pass. Do not operate live cancellation for a test. |
| S7 `plural_links`, `held_cause`, `history_label`, `unavailable`, `late_org_response`, `locales` | Served projection/TS OpenAPI parity and rendered actual states at both locales/sizes | Keep singular API, display reported merge as verified, or adopt stale org response | Existing OpenAPI/snapshot/provider states and U8 UI evidence lack multiple runs/control assignment histories | No. Production route for shape cases and existing authorized screenshot/browser venue for UI. Static parity is legitimate API shape proof; it cannot claim UI behavior. Vitest retired THR-343; Product E2E scheduled only. Missing UI venue = NOT RUN. |
| S8a `coding_brief_roles`, `new_version_pin`, `reported_evidence`, `no_setup_effect` | Canonical bundled data/actual generated briefs/current docs and registration zero tasks/settings | Put merge capability back in definition; edit old release bytes; registrar sets Allowed | Existing bundled Coding pin/brief witnesses own v2 domain checks, not generic role responsibilities | No. Real resource load/compile/brief/registrar on private fixture; literal responsibility/contract bytes are consumed shape. Semantic role adherence remains genuine pilot NOT RUN. |
| S8b `new_transport_refused`, `legacy_replay`, `old_fresh_refused`, `uncertain_final_preserved` | New-run daemon/CLI surface excludes domain actions; original rows/receipts still read/replay exactly | Leave finalize advertised or apply fresh fence before old replay | Existing U4c/U7/U9 boundary/history cases cover old path, not version-selective removal | No. Real CLI/parser/selected read with fake external commands only in an existing documented venue; never actual merge. Intended new-path refusal failure + restored pass. |
| S9 `generic_acquisition`, `legacy_budget_equality`, `full_consumer_scan` | Same real bounded acquisitions/refusals/charges and original legacy history projection | Delete transitive helper or reset budget in extracted wrapper | the retired legacy Coding tool and schema shell own bounded legacy reads, not extraction identity/current generic import ownership | No. Extend named existing keeper(s), record exact current command from docs, credible changed-charge regression + byte-exact restore/pass; source inventory is not behavioral proof. If no approved existing keeper fits, defer extraction and record it. |

For every executed proof preserve intended assertion failure (not import/fixture failure), exact production restoration and restored pass. Use one attributable pair per shared contract where sufficient. Do not delete, skip, xfail or weaken a failing test. If supported tooling/venue is unavailable, record NOT RUN or PROOF NOT RUN plus the limitation and reviewer assessment; this alone does not create new testing authority or an automatic blocking gate. Full existing schema suites on documented runtimes and local lint/static run once at each unit's final reviewed head through separate serial durable jobs as required; authenticate actual result receipts. Required hosted checks remain only the two literal lints. General integration is SKIPPED (THR-243); old Python unit suite and Web Vitest are RETIRED at this base; daily main Product E2E is a separate health report, never dispatched ad hoc here. Genuine Coding proof cannot be substituted by these synthetic cases.

## 10. Design delivery verification

This task edits only this specification and its identical task-output copy; no product source, tests, schema, bundled skills or configuration are changed. Native impact: documentation-only, low execution risk; the design's future schema/lifecycle changes are high risk and require the gates above. Targeted source/config/importer scans are the receipts in section 6. Guard verification, `git diff --check`, stat and full base-to-head scope read are required for this draft; actual command exits/head/PR are recorded in the task handoff. No behavioral implementation exists to test.

The task explicitly forbids installs, daemon/DB changes and restarts. `scripts/local_ci.sh all` includes `npm ci`, so the full local suite is **NOT RUN** under this design-only/no-installs scope; do not report a fabricated success-only local_ci receipt. The stdlib-only documented `scripts/local_ci.sh boundary-lint` can run without installing. Hosted required checks may run normally on the draft; do not wait for external CI in this non-interactive turn. Design review, independent QA of the design if commissioned, product amendment, founder sign-off, implementation review/QA, hosted checks and guarded merge remain outside this maker's authority.

## 11. Risks and founder questions

| Question / ambiguity | Options and recommendation | Risk / owner |
| --- | --- | --- |
| Can reassignment affect an in-progress step? | A: only Held with positive original closure; B: stop running work then reassign after closure. **Recommend A initially**, with cancel supported during Running. Never mutate a live assignment. If B is later approved it must expose stop-pending, not overlap two agents. | Duplicate work/native custody. Founder chooses; S4/S6 implement. |
| Any exact-head check remains in the engine? | A: none beyond native/provenance/shape; B: retain a workflow merge/evidence capability. **Recommend A, matching EM230/R6**. Keep engineering helper and role obligations strict outside workflow. B would contradict the stated generic boundary and needs a changed ruling. | Loss of engine guarantee must be accepted explicitly in PRD/UI; Coding role owner retains checks. |
| Does “step in progress” include queue/settlement waits? | A: logical outstanding step includes queued/native-settling; B: add a fourth Waiting state; C: mark native pending rows in_progress early. **Recommend A** and preserve the binding hold definition's exact three-state wording with internal substatus. B changes R4; C distorts native lifecycle. | Otherwise neither Running nor Held describes a known-next queued step. Founder clarifies; no silent fourth state. |
| May recovery reset an exhausted revision limit? | A: no; only cancel/accounted new run; B: initiator may buy more allowance. **Recommend A**. Retry/rebrief/reassign are closed verbs whose preconditions can refuse. Any explicit budget-extension product needs its own rule. | Infinite exception loops/accounting. Keep finite original allowances. |
| Is reassignment step-local or a role-default change? | A: held occurrence only; B: all future occurrences of the role. **Recommend A**, as the binding hold definition says “that step”; start remains the per-run role override surface. | Silent future actor changes. Founder confirms; assignments stay append-only. |
| If an initiator dies, transfer its runs? | A: fence/drain and retain undelivered wake; B: automatically wake a different manager/root. **Recommend A** to honor initiator-only R3 and native terminal tasks. Explicit later adoption needs a separate authenticated contract. | Orphan visibility vs unauthorized continuation. Existing task parent handling remains. |
| Defaults in portable bundled definitions | A: optional ID default plus org override; B: require a concrete local ID in every bundle. **Recommend A**; refuse missing resolved roles and keep admission Disabled until configured. | A bundle cannot assume every org has engineering's IDs. Founder confirms intended meaning of “role has default.” |
| Scope of step rebrief | A: bounded supplement, same goal/selected inputs; B: edit definition/request/graph. **Recommend A**. Wider scope cancels/accounts then starts a separately authorized run. | Source scope and immutable definition compatibility. |
| New format numeric bounds / eight-run batch | A: bounded proposal in sections3/4; B: retain stricter current limits initially. **Recommend use current total ceilings and intersect all original/root policy**, with eight as admission-batch width only and no increase from new task IDs. Measure storage/work before admission. | Read budgets/startup envelope and amplification. Engineering sizes; founder approves product limits. |

Other material risks: new generic outputs cannot attest semantic truth; a lost merge response must never prompt an unqualified retry; several runs on one repository can conflict despite sequential nodes, so the initiator must isolate scopes/worktrees using existing engineering tools; automatic setup may change the empty-schema premise before redesign; legacy readers are deeply coupled to bounded native/authority acquisition; pending inbox/backlog must page without exhausting prompt/read budgets; early event wakes must not corrupt ordinary fanout joins. Independent review/QA should concentrate on reachable cancellation/replay/race paths and production-shaped work, not extra paperwork gates.

Explicitly out of scope: the genuine four-agent Coding run (R2), actual scratch merge, deploy/restart/live install/migration/DB mutation, Coding Allow/role setup, new credential/access observer/permission or sandbox changes, daemon repository network/effect execution, editor/custom user-authored definitions, parallel nodes inside one run, automatic graph surgery/ad-hoc node insertion, attachment redesign, new founder/thread notifications, retirement/removal of then/fanout, broader initiator eligibility and PR1252 disposition. Founder retains the reserved operating/pilot/retirement decisions. This document neither starts workflows nor changes the existing automatic-setup task.

## Appendix A. Exhaustive module and contract-format dispositions

The following tables retain the current providers from the original pinned
module inventory. Cleanup B removes old Coding operational providers; dormant
stored bytes and current keepers remain. “History” never authorizes a fresh
legacy run. Removed providers no longer appear as required runtime files.

| Module | Disposition | Reason |
| --- | --- | --- |
| `runtime/workflows/_coding_release_history.py` | Keep current shared helpers | Cleanup B removes old operational siblings; current native/reader consumers retain their original allowance and custody. |
| `runtime/workflows/coding_authority_history.py` | Keep generic acquisition; keep Coding authority/history | Extract only actually shared bounded primitives; original authority/history stays available. |
| `runtime/workflows/coding_bootstrap.py` | Keep current shared helpers | Cleanup B removes old operational siblings; current native/reader consumers retain their original allowance and custody. |
| `runtime/workflows/coding_builtin.py` | Keep current shared helpers | Cleanup B removes old operational siblings; current native/reader consumers retain their original allowance and custody. |
| Former standalone Coding cancellation provider | Retired by THR-336 cleanup B | Current mixed cancellation and native ownership stay with their sequential owners; retained cancellation-history helpers remain separately. |
| `runtime/workflows/coding_dispatch.py` | Keep current shared helpers | Cleanup B removes old operational siblings; current native/reader consumers retain their original allowance and custody. |
| `runtime/workflows/coding_saved_records.py` | Keep current shared helpers | Cleanup B removes old operational siblings; current native/reader consumers retain their original allowance and custody. |
| `runtime/workflows/coding_source_history.py` | Keep current shared helpers | Cleanup B removes old operational siblings; current native/reader consumers retain their original allowance and custody. |
| `runtime/workflows/coding_start_history.py` | Keep current shared helpers | Cleanup B removes old operational siblings; current native/reader consumers retain their original allowance and custody. |
| `runtime/workflows/repository_artifact_objects.py` | Keep generic/shared artifact owner | Not a sequential repository merge capability; other consumers remain. |
| `runtime/workflows/repository_artifacts.py` | Keep generic/shared artifact owner | Not a sequential repository merge capability; other consumers remain. |
| `runtime/workflows/sequential_coding_evidence.py` | Remove from new engine; keep for history; relocate duties to role brief | Repository/exact-head/assessment/Final semantics leave progression; preserve original bytes and old selected replay. |
| `runtime/workflows/sequential_coding_final.py` | Remove from new engine; keep for history; relocate duties to role brief | Repository/exact-head/assessment/Final semantics leave progression; preserve original bytes and old selected replay. |
| `runtime/workflows/sequential_coding_final_callback.py` | Remove from new engine; keep for history; relocate duties to role brief | Repository/exact-head/assessment/Final semantics leave progression; preserve original bytes and old selected replay. |
| `runtime/workflows/sequential_coding_final_history.py` | Remove from new engine; keep for history; relocate duties to role brief | Repository/exact-head/assessment/Final semantics leave progression; preserve original bytes and old selected replay. |
| `runtime/workflows/sequential_coding_final_observation.py` | Remove from new engine; keep for history; relocate duties to role brief | Repository/exact-head/assessment/Final semantics leave progression; preserve original bytes and old selected replay. |
| `runtime/workflows/sequential_coding_final_output.py` | Remove from new engine; keep for history; relocate duties to role brief | Repository/exact-head/assessment/Final semantics leave progression; preserve original bytes and old selected replay. |
| `runtime/workflows/sequential_coding_final_records.py` | Remove from new engine; keep for history; relocate duties to role brief | Repository/exact-head/assessment/Final semantics leave progression; preserve original bytes and old selected replay. |
| `runtime/workflows/sequential_coding_output.py` | Remove from new engine; keep for history; relocate duties to role brief | Repository/exact-head/assessment/Final semantics leave progression; preserve original bytes and old selected replay. |
| `runtime/workflows/sequential_coding_policy.py` | Remove from new engine; keep for history; relocate duties to role brief | Repository/exact-head/assessment/Final semantics leave progression; preserve original bytes and old selected replay. |
| `runtime/workflows/sequential_repository_command.py` | Remove from new engine; keep for history; relocate duties to role brief | Repository/exact-head/assessment/Final semantics leave progression; preserve original bytes and old selected replay. |
| `runtime/workflows/sequential_repository_preflight.py` | Remove from new engine; keep for history; relocate duties to role brief | Repository/exact-head/assessment/Final semantics leave progression; preserve original bytes and old selected replay. |
| `runtime/workflows/sequential_repository_records.py` | Remove from new engine; keep for history; relocate duties to role brief | Repository/exact-head/assessment/Final semantics leave progression; preserve original bytes and old selected replay. |
| `runtime/workflows/sequential_repository_subject.py` | Remove from new engine; keep for history; relocate duties to role brief | Repository/exact-head/assessment/Final semantics leave progression; preserve original bytes and old selected replay. |

| Persisted/wire format (every discovered sequential/Coding literal in module inventory) | Disposition |
| --- | --- |
| `workflow-coding-agent-read-role-record@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-agent-read-role-record@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-agent-read-start@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-agent-read-start@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-authorization@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-authorization@3` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-binding@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-binding@3` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-builtin-registration@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-cancellation-command@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-cancellation-event@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-cancellation-event@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-cancelled-native-command@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-cancelled-native-event@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-capability-issuance@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-capability-setup-command@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-capability@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-compiler@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-context@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-context@3` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-development@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-development@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-edge-admission@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-edge-admission@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-edge-admission@3` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-edge-admission@4` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-edge-admission@5` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-edge-command@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-edge-command@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-edge-command@3` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-edge-command@4` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-edge-command@5` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-edge-command@6` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-edge@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-edge@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-edge@3` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-edge@4` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-edge@5` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-edge@6` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-effective-bindings@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-event@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-event@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-event@3` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-event@4` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-event@5` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-event@6` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-event@7` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-event@8` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-event@9` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-final-manager@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-final-manager@3` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-final-manager@4` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-final-output@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-final-output@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-final-output@3` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-final-scope@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-final-scope@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-final-scope@3` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-final-scope@4` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-final-selection@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-final-selection@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-final-selection@3` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-final-workspace@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-finalize-command@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-finalize-command@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-internal-command@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-manager-admission@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-mapping-command@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-mapping-command@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-mapping-grant@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-mapping-receipt@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-mapping-record@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-mapping@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-native-admission@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-native-admission@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-native-manager-event@3` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-native-qa-command@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-native-qa-event@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-native-review-command@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-native-review-event@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-ordinary-cancellation@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-ordinary-cancellation@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-qa-admission@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-qa-scope@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-qa@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-qa@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-release-import-command@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-release-import-provenance@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-release-import-receipt@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-return-command@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-return@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-review-admission@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-review-scope@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-review@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-review@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-revision-native-admission@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-revision-native-command@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-revision-native-command@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-revision-native-event@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-revision-native-event@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-revision-scope@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-role-selection-command@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-role-selection@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-run@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-run@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-run@3` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-run@4` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-run@5` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-run@6` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-run@7` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-run@8` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-scope@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-scope@3` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-settings-command@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-settings-options@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-settings-publication@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-settings-receipt@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-settings-save@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-settings-snapshot@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-settings-view@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-setup-authority@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-source-admission@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-source-command@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-source-operation@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-stage-output@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-stage-output@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-start@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-start@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-successor-native-admission@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-successor-native-command@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-successor-native-command@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-successor-native-event@1` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-successor-native-event@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-task-heartbeat@2` | Keep for legacy history/replay only; no new start. |
| `workflow-coding-validator@1` | Keep for legacy history/replay only; no new start. |
| `workflow-sequential-advance-id@1` | Keep generic concept; preserve @1 exact bytes and introduce @2 only where semantics/shape changes. |
| `workflow-sequential-business-hold-id@1` | Keep generic concept; preserve @1 exact bytes and introduce @2 only where semantics/shape changes. |
| `workflow-sequential-business-hold@1` | Keep generic concept; preserve @1 exact bytes and introduce @2 only where semantics/shape changes. |
| `workflow-sequential-callback@1` | Keep generic concept; preserve @1 exact bytes and introduce @2 only where semantics/shape changes. |
| `workflow-sequential-capabilities@1` | Keep generic concept; preserve @1 exact bytes and introduce @2 only where semantics/shape changes. |
| `workflow-sequential-code-assessment@1` | Keep for @1 history; new roles report via generic bounded output, with no trusted domain witness. |
| `workflow-sequential-code-change@1` | Keep for @1 history; new roles report via generic bounded output, with no trusted domain witness. |
| `workflow-sequential-coding-final-command-result@1` | Keep for @1 history; new roles report via generic bounded output, with no trusted domain witness. |
| `workflow-sequential-coding-final-intent@1` | Keep for @1 history; new roles report via generic bounded output, with no trusted domain witness. |
| `workflow-sequential-coding-final-observation@1` | Keep for @1 history; new roles report via generic bounded output, with no trusted domain witness. |
| `workflow-sequential-coding-final-remote-observation@1` | Keep for @1 history; new roles report via generic bounded output, with no trusted domain witness. |
| `workflow-sequential-coding-final-selection@1` | Keep for @1 history; new roles report via generic bounded output, with no trusted domain witness. |
| `workflow-sequential-coding-final-summary@1` | Keep for @1 history; new roles report via generic bounded output, with no trusted domain witness. |
| `workflow-sequential-coding-final-witness@1` | Keep for @1 history; new roles report via generic bounded output, with no trusted domain witness. |
| `workflow-sequential-coding-witness@1` | Keep for @1 history; new roles report via generic bounded output, with no trusted domain witness. |
| `workflow-sequential-compiler@1` | Keep generic concept; preserve @1 exact bytes and introduce @2 only where semantics/shape changes. |
| `workflow-sequential-definition@1` | Keep generic concept; preserve @1 exact bytes and introduce @2 only where semantics/shape changes. |
| `workflow-sequential-definitions-view@1` | Keep generic concept; preserve @1 exact bytes and introduce @2 only where semantics/shape changes. |
| `workflow-sequential-document-witness@1` | Keep generic concept; preserve @1 exact bytes and introduce @2 only where semantics/shape changes. |
| `workflow-sequential-evidence-id@1` | Keep generic concept; preserve @1 exact bytes and introduce @2 only where semantics/shape changes. |
| `workflow-sequential-interpreter@1` | Keep generic concept; preserve @1 exact bytes and introduce @2 only where semantics/shape changes. |
| `workflow-sequential-node-brief@1` | Keep generic concept; preserve @1 exact bytes and introduce @2 only where semantics/shape changes. |
| `workflow-sequential-notification-storage@1` | Keep generic concept; preserve @1 exact bytes and introduce @2 only where semantics/shape changes. |
| `workflow-sequential-outer@1` | Keep generic concept; preserve @1 exact bytes and introduce @2 only where semantics/shape changes. |
| `workflow-sequential-repository-command@1` | Keep for @1 history; new roles report via generic bounded output, with no trusted domain witness. |
| `workflow-sequential-repository-hold@1` | Keep for @1 history; new roles report via generic bounded output, with no trusted domain witness. |
| `workflow-sequential-repository-preflight@1` | Keep for @1 history; new roles report via generic bounded output, with no trusted domain witness. |
| `workflow-sequential-result@1` | Keep generic concept; preserve @1 exact bytes and introduce @2 only where semantics/shape changes. |
| `workflow-sequential-run-view@1` | Keep generic concept; preserve @1 exact bytes and introduce @2 only where semantics/shape changes. |
| `workflow-sequential-runs-view@1` | Keep generic concept; preserve @1 exact bytes and introduce @2 only where semantics/shape changes. |
| `workflow-sequential-settings-operation-storage@1` | Keep generic concept; preserve @1 exact bytes and introduce @2 only where semantics/shape changes. |
| `workflow-sequential-settings-put@1` | Keep generic concept; preserve @1 exact bytes and introduce @2 only where semantics/shape changes. |
| `workflow-sequential-settings-receipt-storage@1` | Keep generic concept; preserve @1 exact bytes and introduce @2 only where semantics/shape changes. |
| `workflow-sequential-settings-receipt@1` | Keep generic concept; preserve @1 exact bytes and introduce @2 only where semantics/shape changes. |
| `workflow-sequential-settings-storage@1` | Keep generic concept; preserve @1 exact bytes and introduce @2 only where semantics/shape changes. |
| `workflow-sequential-settings-view@1` | Keep generic concept; preserve @1 exact bytes and introduce @2 only where semantics/shape changes. |
| `workflow-sequential-start@1` | Keep generic concept; preserve @1 exact bytes and introduce @2 only where semantics/shape changes. |
| `workflow-sequential-storage-event@1` | Keep generic concept; preserve @1 exact bytes and introduce @2 only where semantics/shape changes. |
| `workflow-sequential-subject@1` | Keep for historical repository-domain data only: repository-subject ID hash preimage (`runtime/workflows/sequential_repository_subject.py:21` at the round-2 pin). Preserve original IDs/bytes; no new generic subject contract or @2 replacement. |
| `workflow-sequential-task-link@1` | Keep generic concept; preserve @1 exact bytes and introduce @2 only where semantics/shape changes. |
| `workflow-sequential-terminal@1` | Keep generic concept; preserve @1 exact bytes and introduce @2 only where semantics/shape changes. |
| `workflow-sequential-transition@1` | Keep generic concept; preserve @1 exact bytes and introduce @2 only where semantics/shape changes. |
| `workflow-sequential-validator@1` | Keep generic concept; preserve @1 exact bytes and introduce @2 only where semantics/shape changes. |
| `workflow-sequential-finalize-command@1` (CLI) | Remove for new runs; retain old adapter contract/history only. |

| Remaining sequential module | Disposition |
| --- | --- |
| `runtime/workflows/sequential_briefs.py` | Keep generic owner, with explicit @1 historical dispatch; remove any Coding-specific branch from the @2 path. |
| `runtime/workflows/sequential_business_hold.py` | Keep generic owner, with explicit @1 historical dispatch; remove any Coding-specific branch from the @2 path. |
| `runtime/workflows/sequential_cancel.py` | Keep generic owner, with explicit @1 historical dispatch; remove any Coding-specific branch from the @2 path. |
| `runtime/workflows/sequential_cancel_owners.py` | Keep generic owner, with explicit @1 historical dispatch; remove any Coding-specific branch from the @2 path. |
| `runtime/workflows/sequential_cancellation_tail.py` | Keep generic owner, with explicit @1 historical dispatch; remove any Coding-specific branch from the @2 path. |
| `runtime/workflows/sequential_contracts.py` | Keep generic owner, with explicit @1 historical dispatch; remove any Coding-specific branch from the @2 path. |
| `runtime/workflows/sequential_definition.py` | Keep generic owner, with explicit @1 historical dispatch; remove any Coding-specific branch from the @2 path. |
| `runtime/workflows/sequential_dispatch.py` | Keep generic owner, with explicit @1 historical dispatch; remove any Coding-specific branch from the @2 path. |
| `runtime/workflows/sequential_document_access.py` | Keep generic owner, with explicit @1 historical dispatch; remove any Coding-specific branch from the @2 path. |
| `runtime/workflows/sequential_engine.py` | Keep generic owner, with explicit @1 historical dispatch; remove any Coding-specific branch from the @2 path. |
| `runtime/workflows/sequential_history.py` | Keep generic owner, with explicit @1 historical dispatch; remove any Coding-specific branch from the @2 path. |
| `runtime/workflows/sequential_legacy_cancel.py` | Keep generic owner, with explicit @1 historical dispatch; remove any Coding-specific branch from the @2 path. |
| `runtime/workflows/sequential_mixed_cancel.py` | Keep generic owner, with explicit @1 historical dispatch; remove any Coding-specific branch from the @2 path. |
| `runtime/workflows/sequential_mixed_history.py` | Keep generic owner, with explicit @1 historical dispatch; remove any Coding-specific branch from the @2 path. |
| `runtime/workflows/sequential_reducer.py` | Keep generic owner, with explicit @1 historical dispatch; remove any Coding-specific branch from the @2 path. |
| `runtime/workflows/sequential_release.py` | Keep generic owner, with explicit @1 historical dispatch; remove any Coding-specific branch from the @2 path. |
| `runtime/workflows/sequential_return.py` | Keep generic owner, with explicit @1 historical dispatch; remove any Coding-specific branch from the @2 path. |
| `runtime/workflows/sequential_run_validation.py` | Keep generic owner, with explicit @1 historical dispatch; remove any Coding-specific branch from the @2 path. |
| `runtime/workflows/sequential_settings.py` | Keep generic owner, with explicit @1 historical dispatch; remove any Coding-specific branch from the @2 path. |
| `runtime/workflows/sequential_start.py` | Keep generic owner, with explicit @1 historical dispatch; remove any Coding-specific branch from the @2 path. |
| `runtime/workflows/sequential_start_metadata.py` | Keep generic owner, with explicit @1 historical dispatch; remove any Coding-specific branch from the @2 path. |
| `runtime/workflows/sequential_task_transport.py` | Keep generic owner, with explicit @1 historical dispatch; remove any Coding-specific branch from the @2 path. |
| `runtime/workflows/sequential_venue.py` | Keep generic owner, with explicit @1 historical dispatch; remove any Coding-specific branch from the @2 path. |
| `runtime/workflows/sequential_views.py` | Keep generic owner, with explicit @1 historical dispatch; remove any Coding-specific branch from the @2 path. |

Appendix inventory is a design disposition, not authorization to edit every listed file in one unit. Closed unit sets control implementation. Original receipts remain in task output; no logs or DB images are committed in the documentation PR.


PR2 flat source questions (D14–D17) apply only after exact pending-layout
recognition and the unchanged engine-1/retained discriminator. Source identity
uses fixed native columns. Unfinished runs use fixed-column headers and
membership by key, without acquiring Start/snapshot payloads or replaying their events; any explicitly named control/wait run is matched by key,
including finished members, with the existing answer. Pending keys and the
current immutable delivered page retain their order, 32-row page size and
cursor. Each page notification is checked against its inbox and consumption
rows and memberships; damage refuses, never means no outstanding work. The
current-result receipt retains its exact page/consumed-set proof.

Clause(c), explicitly changed text: consumed finished source runs are no longer
replayed or listed by readiness, prompt, done/control/wait. They belong to the
audit. The prompt still names every run whose notification it delivers, even
if that run has finished; it lists unfinished runs too. Historical source
session receipts outside the addressed page/result are no longer a source
question's veto (clause(b)); current-page/current-result custody remains strict.
Eligible ordinary reads check current eligibility and pending custody without
reconstructing already handled notices. The completed command and its matching
ordered receipt identify those notices at first use. A missing spend remains
an independent integrity fault. Receipt result IDs require positive integer
values and exclude JSON booleans. Strict saved-report reads validate the
entire page, bind its ordered scope and prove the native result, decision,
receipt and spend complement before validating effects. The publication
reader binds the current session again before the original locked take. Damage
to handled history may remain invisible to the ordinary reader. The
[offline named-task audit](../agent-guides/contracts/reusable-workflows.md#offline-diagnosis-for-a-named-source)
requires successful full history replay, independent lifetime comparison and
successful release before it reports clean. Every actual delivery binds the
witnessed actor to the source principal even in the absence of a result.
The comparison uses the spent audit work and byte ledger, with C's
aggregate rows and uninterrupted SQL
scope. A selected diagnosis covers only its explicit session.
Classic, engine-1 and retained paths keep complete source validation. Only
fresh classic Start validation uses stock native recognition when a different
Start result on that source still owns a live run. This check leaves the
original cancellation reserve and exact replay intact.
The measured task-history work and byte limits apply only to its C ledger and
private saved task/result recognition. Resume, writers and other history owners
keep their existing allowances.

`workflow_seq_source_session_results` on native
`task_results(task_id,agent,session_id)` preserves the exact current-session
result predicate at flat cost. Fresh initialization creates this index
alongside the live-child index. Startup never adds it to existing orgs.
No columns or keys change, and there is no intermediate layout.
Cancellation-tail discovery uses unfinished-run keys, the
terminal-source outer fence uses unfinished runs and live native carriers,
and the native cancellation source-status proof projects only its used cell.
Native decision claims still compare all existing claim fields; legacy @1
fingerprint/ownership checks retain the brief/note values they actually use.

D17 clause(c): unfinished event damage belongs to the run writer and PR3 audit, not source questions. D25 controls perform narrow pre-overwrite checks, then fully replay the affected run before COMMIT; any refusal rolls back the whole transaction. Source-outer publication validates its keyed original proof and membership; source identity, wait set and notification custody remain strict. The prompt names one small row per unfinished run; PR3 owns paging that list.
