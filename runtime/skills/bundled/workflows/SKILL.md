---
name: workflows
description: Use a bundled sequential workflow for an authorized repeatable process; discover roles, compose a start, return node results, and handle initiator recovery and completion.
---

# workflows

## Readable run labels

Use `RUN-<rowid>` in prose when a run projection, source-run header, Start@2 receipt
or notice supplies it (`display_id`, with numeric `run_number`). Existing runs
also derive the number from SQLite's implicit rowid; there is no schema change,
migration or backfill, and numbers may have gaps. The run INSERT allocates the
number atomically; an exact repeated start does not allocate another one.
Always keep the original `seq-run-<sha256>` in `run_id`, controls, waits,
callbacks, operation keys and journals. Never substitute the readable label.
Its stability relies on the load-bearing invariant that the org database is
never VACUUMed and `workflow_seq_runs` is never rebuilt or its runs deleted.
The metrics store uses a separate database.

Plural Start@2 completion receipts and CLI output include `workflow_runs`
entries with `run_id`, `run_number` and `display_id` at start. Singular Start@1
(legacy Coding v2) keeps its initial receipt as callback acceptance only: its
run row is created later by the committed-result consumer. Do not change that
admission or receipt timing. Once created, its run views, CLI run/source-runs
reads, Web, wake notices and step task text display the same readable run ID.

## Choose the mechanism and your lane

Use a bundled sequential workflow for a well-scoped, repeatable process whose
declared roles, inputs, outcomes and correction edges fit the authorized request.
Keep ordinary `delegate`/`then` chains and disjoint `fanout` for open-ended work.
Use a manager-led root when scope, design or dependencies need ongoing judgment.
These mechanisms remain supported. Do not create a parallel chain for steps
already owned by a workflow run. This guidance grants no adoption, setup or live
run authorization beyond your actual brief.

An **initiator** must be an executable registered team manager in its own current
ordinary decision-owning task, or that task's owned generic wait set. A task
originally dispatched from a thread can qualify. Direct thread, working-hours
wake, dream, recovery, worker, visit and carrier sessions cannot start a run.
From a thread, follow the `thread` skill's self-dispatch rule first.

A **node agent**, including a manager assigned Final, follows its actual trusted
`workflow-sequential-node-brief@2`, addressed inputs and any recovery restriction.
It returns a result; it does not start tasks or choose the next step. An actual
historical @1 binding retains its original supplement and callback. Do not use
this @2 recipe to reinterpret historical bytes or revive retired transports.

## Discover and compose a start

Read your own session's CLI-only context (empty GET body, no bearer or Origin):

```http
GET /api/v1/orgs/{org}/workflows/sequential/start-context/v2?session_id={sid}&index=1
X-HappyRanch-Surface: cli
```

Page with the same SID and index=1, passing next_after as after until null,
even on an empty page. Read exact entries by replacing index and after with
`definition=identity@version`, or repeat `definitions=identity@version`
for 1–8 unique selectors. The composer deduplicates this read for repeated
members. Never split an atomic batch to evade a limit. Check each
entry's `selector`, exact `pin`, `registered`, `settings.generation` and
`settings.snapshot_digest`, `admission: Allowed`, `unavailable_cause`,
`required_inputs`, `definition_limits` and `limits`. The context declares
`assignments: explicit-required`; every role has `role`, `required: true`,
`requirement`, `responsibilities` and `eligible_agent_ids`. Settings discovery
contains only `id`, `generation` and `snapshot_digest`, with no preselected agent.
Discovery reserves nothing and grants no install, setup or Allow authority. Check the current responses for org workflows and Coding.

| Selector | Roles and responsibility |
| --- | --- |
| `release/happyranch/coding@3` | `developer` makes the scoped change; `reviewer` independently reviews; `qa` independently verifies; `final_manager` checks evidence and performs its authorized guarded merge. |

Eligibility requires active executable agents in the source team: workers must
be registered workers; Final must be its registered executable team manager.
Respect every `independent_of` edge. Coding needs four distinct agents.
Eligibility is rechecked at admission and recovery.

Choose a permanent agent ID explicitly for **every** declared role at launch.
Never fill a missing role from a bundle, org setting or a previous run. Use the
discovered `eligible_agent_ids`; candidate listing is advisory and
does not prove that a whole tuple meets independence. Settings control Allow/Disable; preserve their generation/snapshot_digest pins.
Role agents are always assigned at launch, without defaults.

Create an absolute canonical UTF-8 JSON input file: sorted keys, compact
separators, Unicode verbatim, no duplicate keys or trailing newline; at most
1,048,576 bytes. Shape illustration below uses synthetic identities/pins: replace
them with your discovered settings and eligible IDs, and use limits no greater
than the discovered effective limits, including any node revision ceilings.

```json
{"format":"workflow-sequential-start-compose@2","workflows":[{"definition":"release/happyranch/coding@3","inputs":[],"lower_limits":{"max_events":4096,"max_recoveries":4,"max_visits":16},"operation_key":"authorized-change-1","request":"Implement the authorized bounded request","role_overrides":[{"principal":"synthetic_developer","role":"developer"},{"principal":"synthetic_final_manager","role":"final_manager"},{"principal":"synthetic_qa","role":"qa"},{"principal":"synthetic_reviewer","role":"reviewer"}],"settings":{"generation":2,"snapshot_digest":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},"step_overrides":[]}]}
```

Compose through the real read-only CLI:

```bash
happyranch workflows sequential start-compose --org ORG --session-id SID --from-file /absolute/start.json --json
```

The file accepts **1–8** members with distinct stable operation keys. This is a
batch-size bound. Classic and eligible pending layouts have no run-count admission limit.
Each cancellation must fit independently. Pending compatibility mode (engine-1
or retained/unsupported work) still sums reservations. The atomic 1–8 batch syntax and
unchanged per-run, payload and native-journal bounds still apply; a genuine bound
refuses the whole batch. Do not split a refused batch to evade a bound.

Missing/empty/partial role lists refuse the whole fresh batch with
`sequential_assignment_role_required` (HTTP 409 at callback), allocating no
result, wait set, run or task. Duplicate or unknown role keys retain their own
refusals and precede completeness. The compose-file model requires the field.

Each member supplies selector, settings pin, key, request, `inputs`,
`role_overrides`, `step_overrides` and explicit `lower_limits`. Extra inputs use
`name`, `contract: bounded-text@1`, `value`; the request is its own field. Optional
per-node model/effort edits preserve omitted/value/null: omission uses the target's
defaults, null clears the override, and a value selects explicitly. On recovery,
omission carries the prior tuple. Do not inherit the initiator's model selection. Launch limits must fit both the discovered
settings ceilings and definition maxima; include any lowered `node_revisions`.
Limits create no new allowance.

The composer prints a closed decision with `action: workflow_start` and
`workflows`: full pinned `workflow-sequential-start@2` commands. Copy that object
unchanged into your **own genuine completion file's `decision`**, retaining the
actual task/agent/SID and any policy assessment required by your injected ordinary
manager contract. Submit with the `start-task` skill's final callback:

```bash
happyranch report-completion --org ORG --from-file /absolute/completion.json
```

Composition never starts work or calls completion. The real callback rechecks
session, authority, pins, admission, assignments and budgets, then atomically
records the result, wait set, all members and receipt. Entry nodes wait for
positive original source closure. Preserve original input, composed decision,
pins and keys after refusal or uncertainty; never silently repin or replay an
ended callback. Disable affects only fresh starts, not admitted pins.

## Native task identities

New workflow carriers and visits receive ordinary `TASK-NNN` counter task IDs.
Run and visit identities remain deterministic internal IDs. Use the stored task
ID from delivered context or run views; never derive a task ID from a run/visit
hash or infer ownership from its prefix. Persisted `TASK-SEQ-*` task IDs remain
valid and readable without migration.

## Founder authoring and return findings

- Only team managers can create org workflows through the agent CLI.
  Use your own active, current, non-recovery task session. Never supply
  actor fields or a bearer.
- Use 1–16 nodes with 1–7 paths each. Each return destination has a fixed
  maximum of two revisions. Omit limits from the create request.
- Every new workflow starts Disabled, even if its name already exists.
  The Founder must click **Allow runs** before launch.
- Agents cannot edit or retire (delete) org workflows or change run
  settings. Those actions are reserved for the Founder. Coding is
  read-only, but the Founder can retire it.

In **Feature delivery**, Review sends approved work to QA or returns it
to Development for changes. Each `to.key` matches a node's unique nonzero
16-digit lowercase hex key. This create request is pretty-printed for readability.

```json
{
  "format": "org-workflow-save@1",
  "identity": null,
  "base_version": 0,
  "operation_key": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "submitted_revision": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "document": {
    "format": "org-workflow@1",
    "name": "Feature delivery",
    "nodes": [
      {
        "key": "0000000000000001",
        "name": "Development",
        "responsibilities": "Implement the request and report the changes and checks.",
        "paths": [
          {"label": "Done", "to": {"kind": "node", "key": "0000000000000002"}}
        ]
      },
      {
        "key": "0000000000000002",
        "name": "Review",
        "responsibilities": "Review the changes and explain any required fixes.",
        "paths": [
          {"label": "Approved", "to": {"kind": "node", "key": "0000000000000003"}},
          {"label": "Changes requested", "to": {"kind": "node", "key": "0000000000000001"}}
        ]
      },
      {
        "key": "0000000000000003",
        "name": "QA",
        "responsibilities": "Verify the reviewed changes against the request and report the results.",
        "paths": [
          {"label": "Done", "to": {"kind": "complete"}}
        ]
      }
    ]
  }
}
```

For each new workflow, replace `operation_key` and `submitted_revision` with
independent fresh 32-digit lowercase hex values. Run
`python -c 'import secrets; print(secrets.token_hex(16))'` once per value.
The file you send must be canonical JSON with sorted keys, compact UTF-8
and no trailing newline. Use your own SID and an absolute file path.

```bash
happyranch workflows authoring create --org ORG --session-id SID --from-file /absolute/create.json --json
```

Keep the original bytes and `org-workflow-receipt@2`. If the outcome is
uncertain, only the same manager can recover it by repeating the exact
command bytes and key from a current eligible session.

Use the exact Allowed selector at launch. Edits and retirement leave
existing runs on their launch pins.

At a custom return limit the initiating manager may only cancel. A
confirmed crash or timeout holds the visit. Keep unknown work outstanding.
After all dependencies drain, the initiator must still issue genuine done.

An authored definition records one same-team worker role per node.
At launch each role requires an explicit assignment. A direct return
requires distinct assignees for its sender and destination. Follow the
declared machine outcome and addressed inputs. Include actionable return
reasons in findings so the recipient can correct invalidated work.
A return with a report can legally have empty findings under the generic ABI.

The revision-1 legend records a custom budget of 352 bytes per visit.
For each finding charge one comma plus the canonical UTF-8 size of the
object with source_visit equal to the visit ID, source_result equal to
9223372036854775807 and text equal to that finding. Prefer one short
finding. Put longer report details in the addressed JSON output. This
rule applies to every custom callback. Use the pinned choice token and a
canonical JSON object report. For BLOCK use empty content and a finding.
HTTP 422 custom_findings_too_large writes no result. Correct only while
the same session remains live and refusal is certain. Shipped callbacks
keep their original limits.

## Return a node result

Put a canonical UTF-8 **JSON string** in the completion file's `summary` with
exactly `format`, `outcome`, `content_base64`, `findings`. This example is a
causal BLOCK for a node declaring BLOCK:

```json
{"content_base64":"","findings":["Required evidence is unavailable."],"format":"workflow-sequential-callback@2","outcome":"BLOCK"}
```

The outer completion file wraps that object as a **string**, not a nested object.
For an actual execution blocker, its synthetic shape is:

```json
{"agent":"synthetic_developer","confidence":0,"session_id":"synthetic_sid","status":"blocked","summary":"{\"content_base64\":\"\",\"findings\":[\"Required evidence is unavailable.\"],\"format\":\"workflow-sequential-callback@2\",\"outcome\":\"BLOCK\"}","task_id":"TASK-SYNTHETIC"}
```

Replace the task, SID and agent with your actual binding before submission.

Encode exact output bytes as padded standard base64 without whitespace. A
`canonical-json-object@1` output is a nonempty canonical object of at most
**49,152 bytes**; an `immutable-document@1` output is UTF-8 of at most
**1,048,576 bytes**. Metadata measured with empty content_base64 is at most
**16,384 bytes**; at most 32 own finding strings, each at most 16,384 UTF-8 bytes,
fit within that shared metadata cap. Use only a declared outcome. Advancing and
terminal outcomes require nonempty content, including correction assessments.
BLOCK/held/uncertain use empty content and own causal findings. Put correction
findings in the callback array too so the engine can attribute them downstream.

Keep actual task/agent/SID, preserve genuine failed/blocked causes, and use the
final callback above. A completed negative assessment can carry its matching
review/QA verdict; an execution failure must stay a failure. Omit `decision`,
`manager_self_evaluation` (even null), and `waiting_on_job_ids` from a final node result,
including Final. Add no capability_claims, result/run/visit IDs or invented
references to callback@2. After transport uncertainty preserve the exact body;
do not automatically retry or borrow another SID. Summary has ordinary task-result visibility; do not put
narrower private material in it. The engine composes provenance; representation
and settlement checks do not verify repository effects or semantic truth.

| Coding role | Outcome and required own evidence |
| --- | --- |
| Developer | `produced` or `BLOCK`. Resolve authorized repository/base SHA/worktree/scope before edits; report repository, base, full head, branch/PR, supported commands/exits and spent allowances. |
| Reviewer | `APPROVE`, `REQUEST_CHANGES`, `BLOCK`. Fetch the selected exact head yourself; check contributor independence; report repository/base/head/PR, verdict, contributors, independence, findings, evidence and limits. |
| QA | `PASS`, `REVISE`, `BLOCK`. Fetch that same head yourself; run supported checks; report repository/base/head/PR, verdict, commands/exits, evidence and evidence_limits. Missing checks are NOT RUN. |
| Final manager | `merged`, `held`, `uncertain`. Compare repository/base/head/PR across all reports, independent APPROVE and same-head PASS. Require successful literal **Source Boundary Lint** and **Web Lint (Node 24)** at that head. Use the existing authorized non-admin merge guarded by expected head; separately observe remote MERGED, full merge commit and timezone-aware observation time. Report repository/base/head/PR, evidence, heads, lints, original command/receipt and remote observation. Preserve uncertainty; never reissue an uncertain Final or re-merge. |

### Coding role duties

Developers commit and push to their task branch early and often, at least after
each coherent slice. Well before the step time limit (currently 60 minutes),
reserve time to commit, push and return `BLOCK` if work remains. In that BLOCK's
causal findings, name the repository, branch, full pushed head, PR (if any), and
remaining work and verification. Do not let the step time out with unpushed work.
Follow normal hooks; if publication fails, report the failure and exact local
worktree/head and remaining edits without claiming they were pushed.

QA has the same preservation and pre-limit BLOCK duties whenever it writes
files: commit and push repository changes to its task branch, and keep task-only
evidence in authorized task output with its paths in the handoff. Preservation
does not make incomplete checks PASS or waive independent review/QA at a new head.

When a retry/recovery supplement names a predecessor repository, branch, full
pushed head and PR (if any), the developer fetches and verifies those references
and continues from that head, keeping the existing PR where practical. Report
the exact head used as the starting point. A new task creates its own canonical
folder and `task/<own_task_id>` branch from that head, with its own guard ID;
never check out the predecessor branch or name the folder after it. Follow the
[make-worktree continuation recipe](../make-worktree/SKILL.md#ownership-on-retries-and-continuations):
fast-forward push the verified full local commit to
`refs/heads/task/<predecessor_task_id>` and recheck the full PR identity,
base and head against live observations. Same-task resumptions
verify the retained guard baseline. If references cannot be verified or
ownership prevents continuation, return BLOCK with the conflict; do not silently
restart from main.

The Final manager follows the [existing guarded merge tools](../jobs/SKILL.md#pr-ci-and-guarded-merge):
`runtime.daemon.pr_ci_waiter` observes CI only; `runtime.daemon.pr_ci_merge`
performs the authorized expected-head action in the live Final session. Keep
Final selection, merge and remote observation out of jobs/recovery runners.
An uncertain original command stays uncertain after a later remote read; no
second merge is authorized. These reports are agent evidence, not engine
verification of external truth.

Coding correction edges return to develop and retire downstream selections;
new heads require new independent review/QA.

For an already admitted historical document run, follow the pinned node brief.
The author returns `produced` with the document or BLOCK. The reviewer returns
`APPROVE` or `REQUEST_CHANGES` with a bounded JSON assessment, or BLOCK.
Include the selected reference and digest, findings, evidence and limits.
Use callback findings for corrections. Undeclared `REVISE` holds the visit.

## Handle initiator wakes and finish the wider task

Read the stored **Workflow events** delivery and owned-run context in your fresh
initiator prompt: run IDs, state, CAS, Held event, counters, limits and offered
controls. A run return **never completes the source task or releases its ordinary
parent**. Decide the next action for the original goal.

The stored notification page, its ordering, 32-notification consumption cursor
and redelivery stay unchanged. Every delivered member is named. On the eligible
layout the background context includes at most 32 unfinished-run headers. If
`more unfinished runs exist` appears, follow its supplied read-only continuation:

```bash
happyranch workflows sequential source-runs --org ORG --session-id SID --cursor CURSOR --json
```

Omit `--cursor` to refresh from page 1. Follow `next_cursor` until null; each page
is a fresh snapshot of your own current source and gives `has_unfinished`
independently of the displayed page. An empty page does not permit done while
that fact is true. This uses the same own-current-task SID/CLI audience as
start-context, with no Founder bearer or new grant. Compatibility retains its
complete source validation and previous prompt behavior.

Use a closed `workflow_control` decision, not a separate control CLI or invented
POST. Example for an actually Held, positively settled stopped step (replace
synthetic values with the observed context):

```json
{"action":"workflow_control","consume_notifications":[],"workflow":{"action":"retry","expected_cas":3,"expected_held_event_id":"synthetic_held_event","format":"workflow-sequential-control@2","operation_key":"recover-1","reason":"Address the recorded hold","run_id":"synthetic_owned_run"}}
```

- `retry` preserves selected inputs, assignment and prior supplement.
- `rebrief` requires a same-goal `supplement` of at most 16,384 UTF-8 bytes.
- `reassign` requires `target_agent_id`: an eligible permanent ID satisfying
  independence, including prior contributors. It changes only the stopped
  occurrence, not all future occurrences or Setup. It may include a supplement.
- `cancel` has no supplement, target, model or effort fields. Running cancel
  requires null expected_held_event_id; Held cancel uses its exact event ID.

Before retry/rebrief/reassign of a held develop step, the initiator locates the
predecessor's pushed work through authorized task evidence and repository/PR
reads. Name the repository, branch, full pushed head and PR (if any) in a rebrief
supplement, or a reassign supplement when changing the developer. Use retry only
when its retained supplement already names those exact predecessor references;
retry cannot add a supplement. Recovery creates a new task ID, and trusted
lineage supplies predecessor visit IDs, not the predecessor task or Git branch.
Do not derive a branch from the new task ID. If predecessor work cannot be
located or verified, leave the step Held and report what is missing.

Controls retain original per-run limits and spent visits/events/recoveries,
node attempts/revisions, history budgets and wider-goal allowances. There is no
total-step cap or cross-run numeric allowance pool. Never invent retry links or
change task numbers to replenish budgets. Retry/rebrief/reassign require positive
original native closure. Unknown execution does not become a settled Held step.
Any trusted read-only reconciliation restriction remains controlling: observe
existing effects and receipts, report them, and never repeat an irreversible or
uncertain operation to obtain a successful callback.

Wait using a genuine final completion decision such as:

```json
{"action":"workflow_wait","consume_notifications":[],"run_ids":["synthetic_owned_run"]}
```

Only reference owned run IDs. Optional `consume_notifications` has at most 32
distinct IDs actually delivered to **this SID**. Omission consumes the whole
stored delivered page on workflow start/control/wait; `[]` consumes none. A
notification is not settlement or completion proof. Ordinary decisions do not
acknowledge the page. A partial acknowledgement leaves the other delivered
IDs pending for a fresh session. A later arrival also remains pending until a
session receives and acknowledges it.

**Shutdown unconfirmed** means the run failed and cleanup may still be pending.
Report the blocker, run and step. Keep effects unverified. Continue independent
work. Never retry automatically. Wait for verified release and normal approval
before conflicting work. For a delivered shutdown failure, match its
`run_id` to the prompt's `runs` entry. Read `cleanup` there. Both `pending`
and `exhausted` leave custody unresolved. A later prompt may show
`verified` for the same failure. The original notice still applies and
external effects remain unverified.

A pending shutdown failure blocks successful `done` even beyond the stored page.
On HTTP 409 `workflow_seq_workflow_shutdown_pending`, the result rolled back.
Correct in the same live SID. Use `workflow_wait` to consume handled notices
on this page. If the page is empty and other work has drained, submit exactly

```json
{"action":"workflow_wait","consume_notifications":[],"run_ids":[]}
```

This parks the source for fresh delivery. Never resnapshot this SID, consume
an unseen ID or start another run for delivery. Handle the failure on delivery.
After the last wait, use the fresh final turn for genuine done.

A delivered Held notice whose run is currently Held can be consumed only by
`workflow_control` on that same run (any action). Check the whole effective
consumed list: controlling one run cannot dismiss another still-Held run's
notice. Held-kind notices for runs now Running or Finished remain consumable;
`[]` checks no IDs for this Held guard, and omission checks this SID's stored
page. The saved report still validates the complete delivered page.
`workflow_seq_initiator_consume_unhandled_hold` is a zero-write HTTP 409:
correct the decision in the same still-live SID, controlling the Held run or
retaining its notice. Exact historical receipt replay remains valid.

Keep a cancel reason to 512 characters or fewer; a longer one can be refused,
then send a shorter one in a new source session or use Founder cancellation.
The parser limit remains 16,384 characters. A longer reason works when it fits;
`call_budget_exhausted` refuses it whole, changes nothing and keeps every proof.
The native check has one cumulative 32,768-step / 16 MiB ledger for the run's
start batch and earlier controls, including reasons and supplements. Earlier
growth is bounded by the eligible per-run allowance. Shared journals, deadlines,
invalid history and authority may still refuse a short cancel whole. Do not
change a limit or proof.

Cancel fences future work and preserves prior effects. A pristine queued
step may close immediately. A deferred cancellation needs complete shutdown
confirmation before the 60-second deadline. Definitive teardown failure or
expiry without timely confirmation fails the run with **Shutdown unconfirmed**.
Unverified custody still blocks conflicting work. Source cancellation also
fences owned members. After runs and ordinary dependencies drain and shutdown
notices are handled, assess the wider goal and send your own genuine `done`.

## Refusals: read the actual cause, then choose a supported remedy

These spellings come from the audited source, including wire prefixes. CLI
diagnostics can add status/role/node suffixes. A refusal is not permission to
install, change admission, bypass eligibility, raise budgets or mutate history.

Founder cancel HTTP409 keeps `sequential_cancellation_reconciliation_required`
and adds `cause` plus integer `journal_bytes`, also visible in its categorical
log and existing CLI error. The closed causes are `root_journal_exhausted`,
`call_budget_exhausted`, `call_deadline_exceeded`, `native_obligation_unsettled`,
`history_allowance_exhausted`, `history_invalid`, `authority_unavailable`.
`unclassified` labels other failures and grants no permission to contain them.
Keep the original refusal and obligations; these diagnostics never authorize
raising a limit, rebuilding a proof or retrying an uncertain effect.

On positively recognized owner-indexed F+Coding schema2/ownership2 storage,
pure engine-2 cancellation and its original-owner tail use the same targeted
selection as J. Other layouts and retained owners keep the complete reader.
Periodic terminal-source settlement can close a Held run without clearing the
source's unknown native owner or rebuilding a lost proof. Exhausted retained
completion-audit recognition preserves its typed `call_budget_exhausted` cause;
it cannot become an ordinary non-match, even if a failed reservation left credit.

Result-owned control HTTP409 responses also add the same safe fields while
preserving their existing code and status. The terminal-source fence,
cancellation tail, original proof settlement and sweep report the same closed
cause/count without changing which exceptions propagate or are contained.
unclassified never enables containment. The existing task cancel error and
run-state detail display these diagnostics in English and Simplified Chinese.
Cancellation-tail finishes use a separate transaction and post-lock allowance
per run; a later refusal does not undo an earlier committed finish.

Pure engine-2 family cancellation selects downward paths and the complete run
families they reach. Selecting a visit includes its carrier and all its visits,
but leaves the shared source and sibling runs unstamped. Selecting the wait-set
source includes all its original batches. Its extra source discovery uses only
unfinished runs on the recognized pending layout. Without that suffix, the
original all-source expansion and its refusals remain, including a finished
carrier displaced outside its source subtree. The choice uses exact layout
recognition and never installs or repairs storage. Point-stop and terminal-path refusals
are retained. Selected full native rows and indexed original-owner lookups feed
capture; native callback metadata on selected tasks still validates, including
older source results. These selected tasks use
the same atomic request: every run is fenced before request stamps and owner
attachment, COMMIT precedes Stop. Planning cannot write, and stamps check the
status read and row count. Each fence has its own post-lock counters/deadline;
one request can therefore hold the writer beyond five seconds total.
Unrelated whole-family damage is no longer discovered by this cancel. Each
run's fence uses the per-run core on the exact pending layout only after indexed
checks exclude engine-1 and retained/unsupported work. It replays that run in
full, validates its original batch and every command's definition/settings/receipt pins, and point-checks
its own inbox pending facts. Other runs' events are outside this write's scope.
Native journal and per-run/payload bounds stay. Retained/engine-1/old-layout families
select their unchanged compatibility path before mutation; refusal never causes
fallback. Member-only capture uses the same lookup for exactly its own carrier
and visits; source, siblings and ordinary descendants stay outside its set.

Fresh org storage has a trigger-maintained, key-only pending
notification list and query indexes, recognized as a complete second layout
under marker 2. Installed readers accept both exact shapes; existing org startup
never upgrades. Pending keys have no authority; immutable inbox/consumption
receipts keep custody. Eligible run-owned writers now use that core; complete
readers retain their previous reads. Settings Save and registration use
current/pinned settings and their own receipts on eligible layouts; only
compatibility layouts retain their previous chain reads. Source
delivery validates its complete page (at most 32), and consumption/receipt
replay validate that entire page and exact consumed set across runs. These
source-session writes have no cancellation reservation; original source-outer
publication freshly checks its current session, result, receipt and recorded
effects before the original locked take. Eligible run writers each
read OWN and apply the unchanged cancellation reserve on that run’s fresh meter,
never summed with another run. Classic writes still validate the affected source
and all unfinished identities. The largest individual cancellation must fit the
remaining budget. Pending compatibility mode still sums reservations.
Fresh initialization creates the pending layout. Existing classic orgs stay
on the classic layout. There is currently no supported upgrade path to pending.
Eligible SQL-meter scopes now share native journal data by root and exact stored
text inside one connection/transaction. Native control-row writers invalidate
positive and negative copies before every mutation. Every reference still
checks its own current native identity, ancestry, receipts and closure; callers
without an elected meter keep independent reads. Large journals can refuse a
cancel whole and unknown entries may keep it refused; original proofs survive.
Flat source questions and the per-run history allowance are delivered on the
eligible pending layout, with per-addressed reservation and no run-count cap. No live migration, deployment
or restart authority follows from this source delivery.

Generic run detail adds nullable latest_refusal: {cause, journal_bytes}.
It is process memory only, bounded to256 run entries per org/DB object, lost
on restart, and superseded when CAS/state/progress/active visit changes.
It creates no workflow row or event and is never consulted by a decision.
A diagnostic evicted from memory is absent; it is never reconstructed as proof.

| Code(s) | Agent action |
| --- | --- |
| `sequential_task_session_required`, `sequential_start_context_invalid`, `sequential_source_paused` | Use only the eligible current ordinary binding and exact CLI GET; report a paused or unavailable context. Never borrow a SID. |
| `sequential_storage_unavailable`, `sequential_definition_not_registered`, `sequential_settings_absent`, `sequential_settings_version_conflict`, `sequential_settings_disabled`, `sequential_assignments_unavailable` | Report the precise missing prerequisite to the accountable owner. Discovery supplies no setup authority. |
| `sequential_compose_input_invalid`, `sequential_start_context_too_large`, `sequential_definition_conflict`, `sequential_release_unavailable` | Correct bounded canonical input/selector or report package/context unavailability; do not invent a fallback file or release. |
| `sequential_settings_conflict:409` (CLI), `sequential_admission_pin_conflict`, `sequential_lower_limits_exceed_settings` | Read the exact definition's current pins/ceilings, reconcile deliberately, then compose a new authorized request. Do not silently repin uncertain work. |
| `sequential_assignment_role_required`, `sequential_assignment_role_key`, `sequential_assignment_principal_unavailable`, `sequential_assignment_team_scope`, `sequential_assignment_role_ineligible`, `sequential_assignment_independence` | Supply the complete valid role tuple and eligible independent IDs; never select a fallback automatically. |
| `control_cas_conflict`, `held_event_conflict`, `run_not_held`, `run_finished`, `control_in_progress` | Reread state/CAS/Held event and original receipt. Preserve in-flight controls; do not replay blindly. |
| `control_input_retired`, `exhausted` | Retired selections cannot be recovered, and spent limits cannot be renewed. Leave Held or cancel; complete the source only after draining. |
| `workflow_seq_workflow_run_not_owned`, `workflow_seq_initiator_consume_not_delivered`, `workflow_seq_initiator_already_consumed` | Use only this initiator's runs and this SID's unconsumed delivery. |
| `workflow_seq_initiator_consume_unhandled_hold` | In the same live SID, control the notice's currently Held run, or retain that notice with an explicit consume list (including `[]`). The refused callback committed no result/effect/consumption; preserve an uncertain callback unchanged. |
| `workflow_seq_workflow_shutdown_pending` | Handle delivered notices or use the empty-page correction above in the same live SID. |
| `workflow_seq_workflow_wait_without_dependency`, `workflow_seq_workflow_done_outstanding` | Wait only on real work; delay done until runs and ordinary dependencies drain. |
| `workflow_seq_read_bytes_exhausted`, `workflow_seq_read_rows_exhausted`, `workflow_seq_read_work_exhausted`, `workflow_seq_read_sql_exhausted`, `workflow_seq_read_deadline_exhausted` | Report finite capacity/history refusal; retain cancellation capability and original limits. |
| `workflow_sequential_callback_invalid`, `sequential_domain_transport_unavailable` | Correct the actual bound callback grammar if the same live session has a zero-write refusal; generic @2 must use existing authorized tools rather than historical repository/finalize transports. Preserve uncertain callbacks. |

For formal invariants and historical binding details consult the
[reusable workflow contract](../../../../docs/agent-guides/contracts/reusable-workflows.md)
and [Coding contract](../../../../docs/agent-guides/contracts/coding-workflow.md).
Keep generic task lifecycle and final callback ordering in [start-task](../start-task/SKILL.md).
`then` retirement, setup/Allow changes, deployment, restart and live pilots
remain separately authorized operations; PR1252 stays held.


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


PR2 pending shape includes `workflow_seq_live_children`, the partial native
`tasks(parent_task_id,created_at)` index excluding all four terminal states.
Only fresh initialization creates this index. Startup never adds it to an
existing org. Exact complete, selected and retained
layout readers include its DDL; missing/changed/extra shapes refuse. Native
canonical reference projections include its required columns without changing
org task columns. `--pr2-layout=live-index` checks actual query plans/costs and
classic generic reopen. There is no supported intermediate
pending shape that omits this index.


PR2 flat source questions (D14–D17) apply only after exact pending-layout
recognition and the unchanged engine-1/retained discriminator. Source identity
uses fixed native columns. Unfinished runs use fixed-column headers and
membership by key, without replaying events or acquiring Start/snapshot payloads; any explicitly named control/wait run is matched by key,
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
Eligible standalone ordinary resume and preview use the current pending
complement. The completed command and ordered receipt identify handled IDs.
A missing spend for a bound ID still fails the read without reconstructing
that notice. A strict saved report validates the full page in
its one read and does not share that proof with a later read. Damage to older
handled notices may stay invisible until a strict reader reaches them. On a
complete private offline copy the named-task audit can check full replay and
independent result, delivery, receipt and effect evidence. Every actual delivery
must match the witnessed source actor even without a result. A receipt's result
ID must be a positive JSON integer. Comparison uses the
remaining audit work and bytes after replay, with the replay's aggregate rows
and SQL handler still in force. Exhaustion or missing witness coverage produces
incomplete. See the reusable workflows
contract for the operator command and witness format.
Classic, engine-1 and retained paths keep complete source validation.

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

D17 clause(c): damaged unfinished-run events no longer veto readiness, prompt,
done, control/wait observation or original source-outer publication. The run's
own next write still replays it and refuses; the control writer replays once
before commit and rolls the entire transaction back on refusal. Source identity,
wait set, membership and page custody still refuse damage. The prompt names each unfinished run as one small row; cost is linear
in those rows and PR3 owns paging that list. Lifetime integrity belongs to the
PR3 audit. Delivery/consumption/receipt already validate exact page keys;
source-outer publication now validates only its original proof and membership.


`history_allowance_exhausted` means the next step would leave too little room
to hold and cancel this run safely. The run keeps its result. Its initiator can
leave it Held, cancel with a reason of 512 characters or fewer, or try shorter
retry or rebrief text. A longer cancel reason can be refused whole; send a
shorter one in a new session as described above.

A start or Held retry/rebrief/reassign that would leave too little history room
is refused whole with `history_allowance_exhausted`. No run is finished by that
refusal; shorter recovery text may fit. At acceptance the same arithmetic holds
the run and wakes its initiator in one transaction, keeping the original native
callback. Proof recording, cancellation and source notification receipt or
consumption never check this allowance. Keep the run Held or cancel it when no
fitting continuation remains. Compatibility layouts retain their prior behavior.


PR2 checks a queued visit's own allowance before rendering, choosing a SID or
creating TaskInvocation. Arithmetic exhaustion writes one Held event with
`history_allowance_exhausted`, closure `{kind: pristine, result_id: null}` and
its initiator notification in the same transaction. It authenticates unbound
native task state, no callback/failure disposition and no journal entry for the
visit along its native ancestry; no preparation or refusal receipt is invented.
A prepared or commit-entered original remains outstanding under its existing
owner. The three-genuine-receipt rendering hold is unchanged. Saved pristine
holds replay through the same native-absence check and can cancel immediately.
API/OpenAPI GenericHoldView, CLI's machine cause, Web type and bilingual banner
all carry the same cause.
## Wait on a current visit's jobs

A live selected engine-2/@2 visit may submit its authorized background work using
the jobs skill. To wait, return a native blocked completion with a plain summary
and actual owned waiting_on_job_ids; omit decision, verdict, local_ci and
manager_self_evaluation. Do not encode callback@2 in this wait. The positive
original native outer closure parks the task; job completion alone never
settles a visit/run or creates a node result. After all jobs terminate, native
continuation preserves task/visit/run/principal/inputs and rotates the SID.
Inspect real job receipts, then report the declared node outcome through the
ordinary final callback@2 using the new current binding. No successor, ordinary
decision, merge, retry budget or recovery authority follows from a wait.
Retained engine-1/@1 visits cannot submit or wait on jobs. Pause and business
Held retain their own guards; post-Held/cancelled/terminal completion is a no-op
wake. Running cancellation joins the actual original job/native drain.
