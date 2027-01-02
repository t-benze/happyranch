# Task lifecycle: bounded TLA+ pilot

> **THR-436 update.** Current [preset availability and retained history](../../../agent-guides/contracts/reusable-workflows.md#withdrawn-preset-history) supersede any Draft → Review launch or registration guidance here. Original evidence is preserved.

THR-386 bounded pilot (TASK-18026 / TASK-18023), updated for the founder-approved
revisit dedupe repair (TASK-18273 / TASK-18272). Source mapping was rechecked at
`774c91572` on 2026-11-21. This models the repair in this branch; it is not a proof
of Python execution or deployment. No runtime dependency, CI job, scheduled run
or merge gate is added.

New risky lifecycle changes must update a model per the [coding practice rules](../../../agent-guides/contracts/coding-practice-rules.md).

## Ordinary interruptions (THR-461)

Run [the pinned TLC command](#run-tlc) with `-config ordinary-interruptions.cfg OrdinaryInterruptions`
and a new scratch metadir. Two contenders can lose ownership or see a later
wait, competing stop, child, hold, generation or live transitive successor.
The writer stages row and receipt components separately. Abort can discard
any prefix including all proposed writes. The invariants check visibility,
rollback, claim identity, wait clearing, terminal cuts, family links,
successor uniqueness and postcommit publication. A missed revisit publication
can be rediscovered. A cancelled predecessor stays terminal.

Park and diagnostic batches include the accepted recovery completion and
consumption marker. A failed park selection spends only that reader's
attempt. A second reader can still win. The `parkWithReport` initial state
assumes one verified pre-upgrade report. Abort preserves that prefix and
the winning transaction stages only the remaining effects.
A separate `post` starts with the linked escalation
already committed. Continue, a new episode, changed owner or dispatch,
or archival can win before this local writer. A winning post stages the
cap extension, message, invocation and receipt before queue publication.
Revisit also covers lost ownership of a terminal predecessor.

TLC 2.19, Java 21.0.13.1, one worker, seed 1 and fingerprint 0 completed
with exit 0. All ten invariants held over 46,679 generated states, 9,174
distinct states, depth 19. The model abstracts one interference, one
three-node cancellation walk and one eligible relative. It treats owner
proofs and custody as inputs. `RecoveryReceipt` assumes that inline return,
startup and the periodic reaper have selected the same accepted callback.
`Links` treats a validated, drained native initiator like any other eligible
owner and excludes an unclassified terminal. The model abstracts both
selectors. `RecoveryReceipt` rejects staging a completion already in the
prefix. Sets still collapse repeated writes within a batch and cannot count
SQL rows or authenticate their contents. The dispatcher fixture compares
bound and unbound receipts on inline return, periodic retry and startup,
including raw audit identity, multiplicity and ambiguous history.
The revisit fixture pairs legacy and drained ownership across eligible
statuses. The fixtures also check SQL NULL reconstruction and roster
ordering. The model does not verify Python, SQLite, scheduling
fairness, real process containment or guaranteed external delivery.

## Fresh ordinary completions

Manual review aid (THR-463). Rerun both checks after changing the three guards,
stored statuses, admission, consumption or revisit. Recheck this mapping first.
[Path B §A](../../2026-06-27-task-status-pathB-stored-design.md) and the
[orchestrator contract](../../../agent-guides/orchestrator-contracts.md) make
`completed`, `failed`, `cancelled` and `superseded` terminal. Fresh admission
must refuse any of them. A delayed consumer that observes one must preserve
that exact status, even across a retry on another ID.

### Source membership

From the repo root with Python 3.12+ and an absolute scratch `TMPDIR` outside
the repo, run through the first Python command for real source. The rest
demonstrates drift in copies only (Bash, expect exit 1 on the altered input).

```bash
set -eu
check=scripts/check_task_terminal_states.py
python3 -I "$check"
copy=$(mktemp -d "$TMPDIR/source.XXXXXX")
route=runtime/daemon/routes/tasks.py
db=runtime/infrastructure/database.py
step=runtime/orchestrator/run_step.py
for f in runtime/models.py "$route" "$db" "$step"; do
  mkdir -p "$copy/$(dirname "$f")"
  cp "$f" "$copy/$f"
done
sed '/^_TERMINAL_TASK_STATUSES =/,/^})/s/TaskStatus.FAILED, //' "$route" > "$copy/$route"
sed '/task\["status"\] in {$/,/^ *}:/s/"failed", //' "$db" > "$copy/$db"
sed '/^TERMINAL_STATES =/,/^})/s/TaskStatus.FAILED,/TaskStatus.ESCALATED,/' "$step" > "$copy/$step"
rc=0
python3 -I "$check" --source-root "$copy" || rc=$?
test "$rc" = 1
for f in "$route" "$db" "$step"; do cp "$f" "$copy/$f"; cmp "$f" "$copy/$f"; done
python3 -I "$check" --source-root "$copy"
python3 -I "$check"
```

At `b57407fbafa5` on 2026-12-28 (Python 3.14.4), real source exited 0.
Even with **all three** omitting `failed`, exit 1 reported `missing ['failed']`
at tasks.py:494, database.py:2057 and run_step.py:73, plus `extra ['escalated']`
at run_step.py:73. Restore all four and keep escalated nonterminal. No
`cancelled_at` marker can hide an omission in this comparison. All copies
matched on restoration, originals matched Git and both clean runs exited 0.
Missing input and an inverted writer comparison separately exited 2.

The AST reader resolves literal `TaskStatus` values in `_TERMINAL_TASK_STATUSES`
and `TERMINAL_STATES`. It looks for a positive `row["status"] in {...}` in the
writer's refusal alongside `row is None`. Review unfamiliar syntax. It neither
imports the product nor verifies aliases, data flow, guard use or SQL.

### Bounded ordering check

* `Start` models `submit_completion` / `_require_task_active` on an existing ID.
  `Admit` combines the locked recheck and
  `Database.admit_task_completion_callback`'s current-row check and durable
  admission under `BEGIN IMMEDIATE`. The stale fault trusts the first observation
  across both rechecks.
* `Close` abstracts a competing terminal outcome, including cancellation before
  arrival, after observation or after admission. It leaves pending consumption
  possible. If completion wins first, cancellation can no longer change status.
  Other outcomes test all four terminal values without modeling their causes.
* `Consume` models ordinary `done` via `_complete` / `_is_already_terminal`.
  The blind fault ignores the new status. **The model takes one atomic step.**
  The early terminal read and the update are separate. A live nonblocked
  return rechecks its claim inside the writer. See [CancelReturn](CancelReturn.tla)
  and the [cancellation spec](../../2026-05-26-cancel-race-design.md#ordinary-return-after-guard-b)
  for races after the early read. This check alone cannot establish runtime
  race freedom or liveness.
* `Revisit` abstracts `revisit_from_notification` through successor start for
  an eligible completed, failed or cancelled root with no live successor.
  Two IDs, one optional successor and at most one fresh callback per ID.
  A retry likewise needs a distinct ID. Child retry eligibility is outside scope.

Assume valid session, ownership and payload. Cancellation here combines
`cancelled` and its marker. Real guards also refuse `cancelled_at` independently
(including historical failed rows). Nonterminal feedback to pending and
escalation/continue can reuse the ID. They, sequential replay of an existing
result, recovery ownership and its conditional write are outside this fresh path.
See [task orchestration](../../../agent-guides/contracts/task-orchestration.md).

From this directory, use the [pinned jar](#run-tlc) in a fresh external
`TASK_TMP`. Verify it before running. Each iteration replaces only scratch config.

```bash
set -eu
: "${TASK_TMP:?set an absolute scratch directory}"
echo "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88  $TASK_TMP/tla2tools.jar" | sha256sum -c - || exit 1
mkdir "$TASK_TMP/tlc"
cp FreshCompletion.tla fresh-completion.cfg "$TASK_TMP/tlc/"
cd "$TASK_TMP/tlc"
for fault in stale blind witness none; do
  cp fresh-completion.cfg run.cfg
  case "$fault" in
    stale|blind) sed "s/\"none\"/\"$fault\"/" fresh-completion.cfg > run.cfg ;;
    witness) echo 'INVARIANT NoWitness' >> run.cfg ;;
    none) cmp run.cfg fresh-completion.cfg ;;
  esac
  rc=0
  /usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TASK_TMP/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TASK_TMP/states-$fault" -config run.cfg FreshCompletion > "$fault.log" 2>&1 || rc=$?
  echo "$fault exit $rc"
done
```

TLC 2.19 (5a47802), OpenJDK 21.0.13.1, 2026-12-28. Counts are generated/distinct.
Only the last run exhausts the queue. Inspect the named violations in each log.

| Run | Exit | States | Observation |
| --- | ---: | ---: | --- |
| stale | 13 | 25/24 | `NoLateAdmission` violated. Start → cancel → admit against cancelled. |
| blind | 13 | 54/46 | `PreserveTerminal` violated. Start → admit → cancel → consume rewrites cancelled to completed. |
| witness | 12 | 603/370 | `NoWitness` fails as intended. Start → admit → cancel → revisit → old ignores → new starts, admits and completes. |
| none | 0 | 692/408 | Both action properties hold within these bounds. |

## Linux Codex handoff

`CodexHandoff.tla` models a single waiting process. `Transfer` represents
`ScopeAttempt.handoff` checking the staged process list and obtaining final
authorization. `Observe` and `Decide` represent `_verify_transferred_root`
before prompt delivery. A helper can appear after exec. A replaced, missing,
moved or unknown root, a changed or unverified scope, or expiry still refuses.
This finite model abstracts the kernel observations and omits cleanup, retries
and scheduling. The standalone fixture in `scripts/test_codex_scope_handoff.py`
also checks that cleanup still observes the helper.

Using the pinned TLC recipe below on 2026-12-26 with TLC 2.19 and Java
21.0.13.1, `-workers 1 -fp 0 -seed 1 -config codex-handoff.cfg CodexHandoff`
passed all three invariants (exit 0, 128 distinct states, depth 4). Setting
`CompareMembersAfterExec = TRUE` in a scratch copy reproduced the earlier
false refusal (exit 12, `HelpersAllowed` violated, 99 distinct states).

## Prepared Git child cleanup

`PreparedChild.tla` models one previously recorded child and a separate
workflow visit. `Boot` admits a consistent unsettled history while keeping
the visit fenced, and holds the org on conflict. `Observe` is the
host coordinator's fresh probe. `Publish` and `Retire` each check the startup
receipt and the child evidence. `Change` represents an intervening conflict
or a newer cause generation. `Admit` requires all matching holds to clear.
The model treats the journal, command identity and native checks as inputs.
It assumes fair retries and stable positive evidence for eventual admission.
Quiescent blocked states are intentional. The standalone preparation test
exercises the actual receipt reader and cleanup store.

On 2026-12-21 the pinned TLC 2.19 with Java 21.0.13.1 ran
`-workers 1 -fp 0 -seed 1 -config prepared-child.cfg PreparedChild` with a
private metadir. Exit 0, 240 initial states, 980 generated, 928 distinct, depth 7.
`SafeRetirement`, `OnlyOwnCause`, `FencePreserved` and `StableProgress` passed. This finite
check supplies review evidence only.

## Terminal-source targeted layout selection (TASK-20503)

`TerminalSourceLayout.tla` models a terminal source with a Held run, a fixed
failed-visit proof and an independently unknown source owner. The unrelated
complete audit history exceeds its original allowance. A periodic tick may
close recognized F+Coding/J only after membership, native-row and point-stop
foreign-child checks; it atomically closes the carrier and emits one event.
Replay leaves state unchanged. Unsupported layouts remain complete-only and
exhaustion has a typed diagnostic. No action reconstructs a proof or clears the
unknown source owner. `ClosesSupported` assumes fair periodic ticks, valid kept
proofs and checks, with no additional authority/storage refusal; it is not an
unconditional production liveness claim.

Mapping: `Targeted` → `select_cancel`/`select_original` after exact layout
recognition; `Tick` → the periodic `WorkflowContinuation.rediscover` →
terminal-source fence transaction; `TypedRefusal` → completion-audit exhaustion
propagation. Python fixtures additionally observe actual rows, audit cause,
rollback, original unknown journals and private live-copy deltas.

Pinned TLC2.19 / Java21.0.13.1, 2026-12-04 Asia/Shanghai:

| Configuration | Exit | Generated / distinct | Result |
| --- | --- | --- | --- |
| `terminal-source-layout.cfg` | 0 | 144 / 96 | Atomic closure, fail-closed checks, unknown/proof retention, one event, typed cause and supported-layout liveness |
| `terminal-source-layout-bug.cfg` | 13 expected | 144 / 96 | Old J-only gate leaves a valid F+Coding run Held forever |
| `terminal-source-layout-cause-bug.cfg` | 12 expected | 81 / 81 | Swallowed exhaustion violates `TypedRefusal` |

Use the pinned TLC recipe below with module `TerminalSourceLayout`. These are
finite abstraction results, not proof of SQLite execution, native cleanup or
production deployment; no CI gate is added. Author receipts are in
`dev_agent/output/TASK-20503/terminal-source-layout*.log`.

## Sequential per-run allowance (PR2 Stage2C)

`SequentialAllowance.tla` covers pristine and acceptance holds, native owner
uncertainty, original proofs, cancel room and two competing queue workers.
The safe and two deliberate unsafe configurations, action mapping, commands,
states and limits are recorded in [RESULTS.md](RESULTS.md). This is finite
design evidence, not a CI gate or proof of actual meter charges.

## Independent sequential visit proofs (PR1 Stage1A)

`SequentialProof.tla` composes the original visit lifecycle with
`SequentialSourceProof.tla`. The source's own result owns a two-run batch; a third
run represents an earlier batch whose proof cannot change. Source ingress is
atomic and precedes refusable publication. Unsafe source ends record permanent
negative rows; a terminal source records none. Publication requires every own
positive proof and a live source, and replay publishes no second durable batch.

The visit model retains separate terminal/outer commits, source failure at every
boundary, arbitrary repeated fence/accept/finish refusals and loss of the original
owner at every boundary. Launched acceptance/finish requires both proofs;
pristine and Held never-launched cancellation retains its existing closure (N2).
Restart cannot reconstruct a missing visit or source proof. Launch and acceptance
require a live source at that operation. Source and visit owner loss are modelled
independently; this is not a simulation of an OS process restart.

`VisitWaitReadsFirst` models the #2077 regression for an ordinary visit end:
the job-wait interceptor reads the definition before discovering there is no
wait. A refused read loses the one-time terminal ingress. The safe routing first
checks the native outcome and exact task/principal/SID callback for a wait;
ordinary ends and native failures reach the original proof writer directly.
Actual successful waits retain their existing authenticated wait/closure path,
modelled separately by [VisitJobWait](../job-settlement/README.md#visit-job-waits).
The new `sequential-proof-visit-wait-bug.cfg` keeps source proof ordering safe
but enables that early visit read; it must exit 12 at `IngressRetained`.
Run it and the three configurations below with the pinned recipe. `readFits`
abstracts the refused definition/business read, not storage failure inside the
narrow proof transaction. This model does not prove Python refinement.

| Model action | Production boundary |
| --- | --- |
| TerminalIngress | Original host hook → `sequential_proof.terminal_proof`, before diagnostics and the native journal phase write |
| NativeCloseRelease / OuterIngress | Original native close/release/tracker gate → `sequential_proof.outer_proof` |
| Fence / Accept / Finish | Separate business transactions with existing checks |
| BatchModel!Ingress | Indexed own-result source batch → `source_outer_proofs` transaction |
| BatchModel!Refuse | Certified typed refusal after rollback, no Stop publication; original cleanup remains clean |
| ObligationCloses / BatchModel!Publish | The shared journal obligation's original close makes the later retry fit; existing rediscovery publishes from kept proofs |
| Restart / BatchModel!Restart | Original visit/source owner loss; committed rows remain, missing rows cannot be rebuilt |

Using the pinned [TLC recipe](#run-tlc), module `SequentialProof`, on
2026-12-03 13:59 Asia/Shanghai (TLC2.19, Java21.0.13.1):

| Configuration | Exit | Generated / distinct | Depth | Result |
| --- | --- | --- | --- | --- |
| `sequential-proof.cfg` | 0 | 22,336 / 3,968 | 15 | All visit and source safety/persistence properties pass |
| `sequential-proof-bug.cfg` | 12 | 54 / 52 | 2 | `SourceIngressRetained`: old order loses the original batch at a refused preflight |
| `sequential-proof-retry-witness.cfg` | 12 expected | 4,106 / 1,228 | 5 | `NoRetryWitness` counterexample demonstrates ingress → contained refusal → original obligation closes → one publication |

The safe config checks the retained visit properties and source batch membership,
positive publication, terminal-source exclusion, negative permanence, proof
persistence, no reconstruction and clean contained refusal. The witness config
is a reachability query, not a product failure or eventual-success guarantee.
Persistent refusal may prevent progress forever. These finite abstractions do
not authenticate Python exceptions, DB availability, native cleanup owners or
all actual meter charges. Author logs and exact absolute commands are retained
in `dev_agent/output/TASK-20407/handoff.md` and `tlc-final-{0,1,2}.log`.
No CI gate or runtime dependency is added.

<a id="sequential-closed-outcome-settlement-u1"></a>

## Sequential closed-outcome settlement (U1/U2)

`SequentialSettlement.tla` models the finite original-owner P0/P1 intent → native
removal → closed receipt sequence and the existing original terminal/outer path.
P2 with missing scratch/outer proof and U0–U5 retain sticky unknown. An interrupted
intent cannot produce a positive receipt; no observer reconstructs native closure.
The model freezes original results, launches and spent allowances, makes Held and
its addressed inbox one atomic action, and models replay as stuttering.
P1 execution failure now precedes a separate original outer-cleanup action:
`OuterClean` admits the existing intent sequence, while `OuterUnknown` stays
fenced. Execution failure supplies neither positive nor uncertain cleanup proof.

| Action | Production owner |
| --- | --- |
| OuterClean / OuterUnknown | `SequentialDispatcher.dispatch` original P1 exception handoff, actual `run_step_impl` outer batch and unchanged `settle_failure` cleanup qualification |
| Intent / RemoveNative / Receipt | `sequential_launch_failures.settle_failure`, original `TaskInvocation.close` and `TeamMoveCoordinator.release_task(failed=False)` |
| Interrupted | Original failure before final closed receipt; retained intent/unsettled fence and native unknown |
| Settle | `generic_closed_visit` / `generic_hold_cause`, dispatcher acceptance and deferred-FK `hold_and_wake_uncommitted` |
| AuthorityReady | Existing admission writer becoming available; no access bypass |
| Replay | Authenticated selected history, saved legacy predicates and original fallback closure; no allocation or history rewrite |

Use the pinned [TLC recipe](#run-tlc) with module `SequentialSettlement` and
`sequential-settlement.cfg`: all invariants and conditional `Completion` must pass.
`sequential-settlement-before.cfg` must expose stranded clean negative/no-callback
outcomes (temporal counterexample, exit 13). `sequential-settlement-unsafe.cfg`
permits false settlement of unknown and must fail `NoFalseHold` (exit 12).

Liveness assumes fair original finishing/settlement, eventual valid authority and
successful durable writes; uncertain states have no promised business completion.
The abstraction does not prove Python refinement, byte/digest authentication,
native containment, queue delivery, semantic reports, external effects or live
recovery. U2 extends `Restart`/`Sweep` over the closed-but-unsettled window,
with lost queue hints, delayed readiness, replay and independent `Observe`.
Restart before closure retains uncertainty; it never manufactures closure.
`sequential-settlement-restart.cfg` checks conditional Completion, Delivery and
UnknownObserved as well as the retained safety invariants. Weak fairness assumes
eventual authority, scans, storage and delivery readiness; alarm state is a log
observation only. Pages, digest/SQL budgets, clock thresholds, Python races and
host containment remain outside this finite abstraction. TLC results are review
evidence,
never a CI gate; actual commands and limits belong in the PR/task output.

## Sequential first-launch refusals

`RefusedSequentialLaunch.tla` / `sequential-refused.cfg` model the future-only
instruction-refusal path for Coding v3 and Draft→Review v1 (TASK-19020, PR #1865).
The initial journal ranges over zero, one or two historical unknown entries,
including both unsettled and producer-settled unknowns. A refused render creates
no `TaskInvocation` and no journal entry. A successful render may prepare its
own single entry and launch; this keeps the no-growth property specific to
refusals rather than prohibiting normal preparation.

| Model action | Source correspondence |
|---|---|
| `Refuse` | `SequentialDispatcher.queue_started`: `_render_node_instruction` refuses before `TaskInvocation` construction/`prepare`; `_record_preparation_free_refusal`, `sequential_launch_refusals.record_refusal` and existing `hold_and_wake_uncommitted` record count three, Held/event and the recorded initiator inbox in one writer |
| `Render`, `Prepare`, `Launch` | Successful instruction freeze, `TaskInvocation.prepare`, then existing launch COMMIT; detailed authority/cancellation revalidation remains in Python and the separate [sequential launch model](../sequential-launch/README.md) |
| `Reaper` | `discover_pause_work` / zombie-reaper queue hints, filtered by `queue_admission_allowed`; Held is ineligible |
| `Restart` | Stuttering over retained receipts, Held, inbox and journal; no counter reset or historical cleanup |

`JournalGrowthBound` requires zero added entries while queued/refused/Held and
at most one own entry after successful rendering/preparation. `RefusalCap`
requires at most three consecutive refusals, with the third reaching Held.
`HeldInboxAndNoPublication` requires exactly one Held event and one inbox item
addressed to the recorded initiator, and freezes reaper publications at Hold.
`HistoricalUnknownPreserved` retains each original unknown disposition. No
action clears or settles those entries; these receipts are not recovery proof.
`Settles` additionally checks eventual Held or launch under fair queue/host
delivery and successful durable writes. Restart does not discard queue hints
in this abstraction. Crash windows, failed writes, byte-level journals, native
closure, provider execution, human recovery and later visits are not proved.
There is no unbounded-history or Python refinement proof.

Run the pinned [TLC recipe below](#run-tlc) with module
`RefusedSequentialLaunch`, config `sequential-refused.cfg` and a distinct
task-scratch metadir. Actual TLC 2.19 / Java 21.0.13.1 result on 2026-11-24:
**exit 0**, no errors, 240 generated / 120 distinct states, depth 8, queue empty;
all five invariants and `Settles` checked. Exact argv, stream hashes and logs:
`output/TASK-19020/commands.jsonl` and
`output/TASK-19020/tlc-sequential-refused.stdout.txt`. This is review evidence,
not a CI gate or authority to recover historical entries, restart or launch a pilot.

## Refused repository preparation

THR-395: `RefusedPreparation.tla` separately abstracts the original preparation
tail for two repositories. `Close` maps to worker/outer/durable closure in
`_repo_refresh_complete`; `Release` models a lease exception; `Refuse` and
`Settle` map to native unheld refusal/held deferral and `refused_task_idle` under the Pause
writer. Launch/possibly-running, unreadable, cleanup-live and running-job flags
abstract independent missing proof. `refused-current.cfg` checks no false paused,
hold preservation, hold-winner accounting, Resume accounting and safe-case progress.
Pause may precede the original closure; only original finishing receipts drain
under hold. A held lease-error winner keeps its child pending with zero refused
rows/attempts; positive closure/cleanup removes its journal, while missing proof
stays unknown. One Resume re-prepares under unheld refusal accounting. The model
uses successful journal removal for the producer-settled disposition, without
inventing a terminal held refusal. `refused-before.cfg` must find the
stranded-tail liveness counterexample (exit13); `refused-unsafe.cfg` must find a
false-paused safety counterexample (exit12). Use the documented TLC command with
these configs and module `RefusedPreparation`. This finite model abstracts
successful durable writes; it does not prove Python execution, COMMIT behavior,
historical repair, native containment or deployment.

Prior TASK-18947 TLC v2.19 result (before the held-timing extension): current exit0, 296 generated /248 distinct states;
before exit13, 320 /312 and a retained-open last repository; unsafe exit12,
241 /201 and false paused with unreadable proof. All completed under one second
using the pinned jar below; logs are task output for TASK-18947.

TASK-18970 held-timing extension: TLC current exit0 (660 generated /506 distinct
states); before exit13 (expected liveness counterexample); unsafe exit12
(expected NoFalsePaused violation). Logs are `output/TASK-18970/tlc-*.log`.

**Result:** both historical incidents and the preserved pre-fix repeated-revisit
counterexamples reproduce. With transactional live-descendant admission,
`current.cfg` passes `OneDriver` and `current-executors.cfg` passes
`OneLiveRootProcess`. Human-control liveness exceptions remain explicit. See
[RESULTS.md](RESULTS.md) for actual outputs and limits.

## State and source correspondence

Paths in this document are relative to the repository root. `TaskStatus` and
`BlockKind` are defined in `runtime/models.py`.

| Model value | Stored task shape / interpretation |
|---|---|
| `absent` | Unallocated bounded task slot; not a stored status |
| `pending` | `TaskStatus.PENDING` |
| `in_progress`, block `none` | `IN_PROGRESS`, `block_kind IS NULL`; running claim, not proof that its process is alive |
| `in_progress`, block `delegated` | `IN_PROGRESS`, `BlockKind.DELEGATED`; waiting on children |
| `in_progress`, block `blocked_on_job` | `IN_PROGRESS`, `BlockKind.BLOCKED_ON_JOB`; waiting on jobs |
| `escalated` | Nonterminal `ESCALATED`; human decision required |
| `completed`, `failed`, `cancelled`, `superseded` | The four terminal `TaskStatus` values |

The three names `root`, `child`, `next` are slots, not fixed roles: in the
normal scenario either unused slot can become a child or a successor root.
`parent` preserves structural ancestry; `revisitOf` separately records founder
revisit edges. All roots in one run represent the same
logical work lineage, including successor roots whose stored parent is NULL.
`alive` records producer existence independently of status; `result` records an
available, session-matched callback. `queue` is a set of admitted wake hints.
`woke` is a history bit recording a terminal child's parent notification.

`journal` models the **effective producer deferral**, not a byte-for-byte journal.
The actual phase vocabulary in `runtime/infrastructure/task_pause_controls.py:PHASES`
is `prepared`, `possible_launch`, `action_started`, `running`,
`result_processing`, `retry_deferred`, `recovery_deferred`, `pending_job`,
`unknown`. All appear in `Phases`; `none` is the model's additional abstraction.
Only `running`, `result_processing`, `unknown`, `none` are reached in these
configs. `TaskInvocation.prepare`, `phase`, `commit`, `release_live` and
`settle_live` in `runtime/orchestrator/task_pause.py` implement journal ownership.
`Boot` folds interrupted preparation/launch/result phases to `unknown`, as
`restore_pause_preparations` does. Successful producer settlement is represented
by `none`; **this does not mean deleting retained unknown journal bytes**.
`OrdinaryUnknownOwner.settle` actually retains them with
`execution_unknown=true`, `producer_settled=true`.

## Action map

These are abstract transitions, often combining a committed write and its
eventually delivered tail. They are not claims that separate Python effects
are crash-atomic.

| Action(s) | Current implementing code: `file:function` |
|---|---|
| `Start` | `runtime/orchestrator/run_step.py:_run_step_body`; `runtime/infrastructure/db/tasks.py:try_claim_for_step`, `_try_claim_for_step_uncommitted`; `runtime/orchestrator/orchestrator.py:_run_agent_impl` |
| `Delegate`, `Retry` | `runtime/orchestrator/run_step.py:_consume_completion_report_body`, `_check_retry_link_required`; `runtime/infrastructure/db/tasks.py:verify_retry_link` |
| `Feedback` | `runtime/orchestrator/run_step.py:_feedback_and_reenqueue`, `_attachment_feedback_and_reenqueue`; bounded feedback returns a nonterminal row to pending |
| `RejectPreparation` | `runtime/orchestrator/run_step.py:_fail`; prelaunch refusal closes a pending task without an agent session |
| `WaitJob` | `runtime/orchestrator/run_step.py:_consume_completion_report_body`; `runtime/infrastructure/db/tasks.py:try_park_on_jobs` |
| `Wake` | `runtime/orchestrator/run_step.py:_enqueue_parent_if_waiting`, `_maybe_resume_blocked_task`; `runtime/daemon/__main__.py:_sweep_on_startup` Branches 2/3; `runtime/daemon/queue.py:TaskQueue.enqueue_if_absent` |
| `PublishResult` | `runtime/daemon/routes/tasks.py:submit_completion`; persists the current-session result before consumer effects |
| `Finish` | `runtime/orchestrator/run_step.py:_consume_completion_report`, `_consume_completion_report_body`, `_complete`, `_fail`; includes recovery consumption of a landed result |
| `Crash`, `Boot` | Environmental host/daemon loss; `runtime/daemon/__main__.py:_sweep_on_startup`; `runtime/orchestrator/task_pause.py:restore_pause_preparations` |
| `Recover` | Startup Branch 1; `runtime/daemon/zombie_reaper.py:_sweep_org_zombies`; `runtime/orchestrator/task_pause.py:ordinary_unknown_owner`, `_ordinary_unknown_entries`, `OrdinaryUnknownOwner.process_dead`, `writer`, `settle`, `pause_deferred_owner` |
| `LegacyRevisit` | Historical `_maybe_spawn_auto_revisit` in `runtime/orchestrator/run_step.py`, called after startup child failure; absent from current source (removed in PR #515) |
| `Revisit` | `runtime/daemon/routes/tasks.py:revisit_from_notification`, `_classify_predecessor_status`, `_supersede_predecessor_locked`, `_collect_eligible_revisit_family`; `runtime/infrastructure/db/tasks.py:insert_revisit_task_uncommitted` checks transitive live successors and inserts in one SQLite write transaction |
| `Rerun` | `runtime/daemon/routes/tasks.py:resolve_escalation_in_process` (`continue`); uses the same nonterminal ID |
| `ManagerSupersede` | `runtime/orchestrator/run_step.py:_consume_completion_report_body`; `runtime/infrastructure/db/tasks.py:try_manager_supersede`, `_has_live_manager_supersession_family_work_uncommitted` |
| `Cancel` | `runtime/daemon/routes/tasks.py:cancel_task`; leaf-first abstraction of the terminal cancellation path |
| `Hold` | `runtime/orchestrator/task_pause.py:assert_origin_unheld`, `origin_guard`; `runtime/infrastructure/task_pause_controls.py:TaskPauseStore.control` |

The enum comment saying escalation resolution `supersede` means `cancelled`
is stale: current `resolve_escalation_in_process` creates a successor and closes
the predecessor as `superseded`. The model follows the implementation.

## Properties

* `TypeOK`: all variables stay in their finite domains.
* `OneDriver`: at most one root in the work lineage is pending, running, or
  queued to resume. A delegated parent and its executing child are one owner
  hierarchy. A queued delegated original plus a revisit root are two drivers.
* `OneLiveRootProcess`: the weaker process-only form, checked separately to show
  the pre-fix counterexample can advance from two pending successors to two
  executing root producers.
* `TerminalAbsorbing`: once any task reaches a terminal status, its status never
  changes, including terminal-to-terminal rewrites. Retries/revisits allocate a
  new ID; only escalation `continue` and feedback rerun a nonterminal ID.
* `DeadProducerProgress`: a running claim with a dead producer eventually becomes
  terminal or wakes its parent. This states the requested broad liveness claim;
  current-design checks expose its human-hold/escalation exceptions.
* `RecoverableDeadProgress`: the same progress claim for an abandoned producer
  **without a landed callback**, in the unheld, exact ordinary-owner domain.
  This separates death recovery from consuming an intentional escalation result.

`Spec` places weak fairness on each task's recovery, parent/job wake and successful
result-consumption action, and on daemon boot. Fairness is not merely attached
to the disjunction `Next`. Crashes are bounded, so an enabled recovery cannot
lose to infinitely many restarts. No fairness is imposed on founder cancellation,
revisit, escalation resolution or releasing a hold. A human decision is not an
autonomous daemon guarantee. Terminal stuttering is permitted; TLC's deadlock
check is disabled deliberately, while temporal properties remain checked.

## Explicit assumptions and limits

1. There are three task slots and at most one restart per run. Slot exhaustion
   disables allocations; it does not stand for budget replenishment. `Retry`
   permits one linked retry per failed predecessor. Real retry schedules,
   revision counters and authority budgets are not proved here.
2. Per-task claim, session identity and current-owner revalidation are atomic
   abstractions of existing CAS/locks. One `alive` bit represents one producer
   per task. This model investigates cross-ID double driving; it assumes,
   rather than independently verifies, the implementation's same-ID CAS.
3. `Crash` can kill any subset of producers, including all of them (host crash),
   or retain live producers (daemon-only loss). A false `alive` bit means
   **positive death proof**, not an unprobed numeric PID. Recycled PID,
   permission-denied, missing identity, unavailable boot evidence and descendants
   are outside this proof. Startup/reaper timers and stale heartbeat/TTL waits
   collapse into fair recovery. No process signals are modeled or sent.
4. Ordinary unknown recovery assumes unheld legacy ownership, exact current
   task/agent/SID/fingerprint, authenticated ordinary invocation purpose, no
   mixed authority/recovery/workflow owner, and a usable death observation.
   These are real `_ordinary_unknown_entries` gates. Prepared-only uncertainty,
   retry/recovery-deferred journals, v2 continuation generations and workflow
   recovery are named in the source map but are **not verified** by these runs.
5. `result` abstracts one already-admitted current-session report; it does not
   prove callback deduplication, idempotent decision replay, transactional result
   ownership or the completion-recovery ledger. Consuming a report may escalate.
   Normal return and its decision are otherwise collapsed into `Finish`.
6. All job waits eventually observe job termination, represented by `Wake`.
   Jobs, thread delivery and workflows are not separate state machines. Passive
   carriers completing without a producer are outside the executable-task
   model; the trace audit explicitly reports that gap.
7. Queue entries are hints, collapsed into a set, and terminal tails eventually
   publish their parent wake. Enqueue/COMMIT gaps and byte-level journals are
   not refinement-checked. `Hold` is persistent and affects the single root in
   its dedicated scenario; independent successor-root hold generations are
   outside that scenario. Accepted callbacks can still be consumed while held.
8. `AllowRepeatedRevisit=FALSE` models the source guard in this branch: no new root
   while any transitive revisit descendant is nonterminal, including escalated
   and blocked rows. Reachability is closed over all three bounded slots; terminal
   intermediates are traversed. It allows another revisit after successors end,
   rather than imposing the pilot's old one-revisit-per-predecessor restriction.
   `TRUE` bypasses that guard only in `pre-fix*.cfg` to retain the old defect.
   All `current*.cfg` use the guard. `bounded-environment.cfg` is retained by
   name and now checks the same guard/scoped liveness rather than restricting
   the caller. `current`/`current-executors` use `RecoverableDeadProgress`;
   the known broad liveness counterexample remains checked in
   `current-unconditional.cfg` (and human hold in `current-hold.cfg`).
   Structural child retries and thread dispatch are outside `Revisit` admission:
   retries have non-NULL parents; thread `resolves` roots have no revisit edge.
9. Source inspection supports the mapping; TLC explores the model, not Python.
   Passing finite checks do not prove unbounded behavior or deployment state.
   No production mutation or reproduction was performed.

## Structured founder escalation (THR-460)

`Escalation.tla` and `escalation.cfg` model one step with a possible
one-shot recovery. A committed claim fences the origin before publication.
A refused ordinary session may correct its request. Recovery cannot.
Close, expiry and restart compete with acceptance, cancellation and
replacement. A runtime handoff commits status, audit, linked hook and claim
retirement together. The model includes an interrupted logical producer
settlement, active v1 and v2 fences and an unreadable accepted winner.
Acceptance fences a second callback even when reconstruction fails.
`Evidence` separates that identity from a readable result. Diagnosis
preserves the accepted recovery fence. `Resolution` checks both history
budget outcomes through Continue and Cancel. Only the escalated state
projects a current group. The model keeps one episode and abstracts the
next admission. The model's `incomplete` history maps to
`history_truncated: true`. Metered HTTP, CLI and mounted Web cases cover
the next live turn and distinguish unknown launch and progress records
from confirmed absence. TLC does not check those display choices.
A held or live first
launch at startup can progress through release, death, flag and expiry
on the same boot. Only an unfenced root can Continue.
Even if Continue precedes journal observation, readmission must
wait for settlement. A current-boot follow-up can wait for queue binding.

Rollbacks and replay stutter. Weak fairness assumes closure proof eventually
arrives for a continuously eligible owner, committed handoffs are observed,
queue wiring finishes and enabled consumption and readmission run. A cut
before minting permits zero delivery. The deferred path assumes eventual
release, positive closure and renewed proof at expiry. It abstracts real
PID checks, retry eligibility and polling intervals. The envelope fence
is fixed per run. This does not prove host custody, clock contention,
SQLite atomicity, decoding, read budgets, policy validity, UI refresh or
delivery.

With the pinned command below and `-config escalation.cfg Escalation`, TLC
2.19 checked eight invariants and four temporal properties, 1,710 generated
states, 1,161 distinct at depth 10, exit 0. Treating acceptance alone as
typed evidence violated `Evidence`. Reading full history unconditionally
after Continue violated `Resolution` in the pending state.

## Founder Continue (THR-461)

`FounderContinue.tla` and `founder-continue.cfg` cover the
[ordinary resolver](../../../agent-guides/contracts/task-orchestration.md#founder-continue-thr-461).
Request A observes an escalation with ID 1 or no receipt (0). While it
waits, a fresh Continue, Cancel or Supersede can win. Episode 2 follows
a claim or an audit-only replacement with an identical task. A row edit
and unrelated progress are separate inputs. The model isolates one
blocker at a time, including hold, cancellation stamp, live child,
generation, damaged evidence, v1, recovery and specialized ownership.

`Write` is the guarded transaction. An INSERT or COMMIT failure leaves
the previous durable state available for retry. Release precedes normal
publication. Recovery can rediscover committed work after a cut.
Five invariants check the winning snapshot and guards, coupled state and
receipt, winner identity, rollback, and publication/claim ordering.
With the pinned command below and `-config founder-continue.cfg FounderContinue`,
TLC 2.19 on Java 21.0.13.1 generated 4,198 states, 2,000 distinct at
depth 12, no errors, exit 0. This finite safety check abstracts SQLite,
lock scheduling, ownership validation and queue mechanics. It proves
neither eventual delivery nor external exactly-once execution.

## Run TLC

`ProducerRecovery.tla` / `producer-recovery.cfg` model the #2087 startup recovery
owner: one complete validation precedes the lock-held per-source decisions;
invalid history changes no source; all preserved occurrences remain owned.
The original worker must finish before its caller retires or readiness opens,
including when cancellation arrives during validation or updates. The finite
four-source abstraction adds one unsettled dream and all combinations of its
seven blockers. It checks one exhaustive scan, exact recovery, invalid-data
retention, atomic dream failure and producer settlement, joined retirement and
ordered readiness for both valid and invalid histories.
It abstracts strict JSON/append validation, SQLite locking, GIL scheduling and
real-time loop gaps; standalone regressions and private restart-copy QA cover
those boundaries. Use the pinned command below with module `ProducerRecovery`,
config `producer-recovery.cfg` and a fresh task-scratch metadir.
Author check (TLC2.19 / Java21.0.13.1) passed all seven invariants with exit 0,
12,288 generated states, 5,888 distinct states and depth 10.

`CodingStartup.tla` and `coding-startup.cfg` model startup after #2079.
The first five-second read can validate, refuse or reach a fresh check after
rollback. An attributed deadline in the ownership predicate, candidate scan
or inventory must reach that check. Only successful structural comparison and
attachment resolution allow pending status. The degraded org keeps ordinary services.
Coding/sequential readiness requires a complete successful background validation
and the original deferred startup writers. Invalid data holds the org. Exhausted
background work stays degraded with an event and cannot retry itself. `elapsed`
abstracts the separate 60-second budget. The model checks no uncertified ready
state, deadline handling, invalid-data holding, visible exhaustion and bounded
single-attempt work. TLC 2.19 on Java 21.0.13.1 checked 745 distinct states
at depth 64 without errors on 2026-12-30.
The model abstracts SQLite/GIL/I/O, exact audit persistence, cancellation and native
writer implementation. The focused tests and private copy measure those parts.
Use the pinned command below with module `CodingStartup`, config
`coding-startup.cfg` and a fresh task-scratch metadir. Model checking is review
evidence, never a CI gate.

Use the existing `/usr/bin/java`; keep the jar and all TLC state directories
outside the repo. The author used the pinned official
[TLA+ tools v1.7.4 release](https://github.com/tlaplus/tlaplus/releases/tag/v1.7.4)
(`TLC2 Version 2.19`, revision `5a47802`), jar SHA-256
`936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88`,
and OpenJDK `21.0.13.1`. See the [TLC CLI guide](https://docs.tlapl.us/using:tlc:start).

From this directory, with absolute task-scratch paths:

```sh
curl -fL https://github.com/tlaplus/tlaplus/releases/download/v1.7.4/tla2tools.jar -o "$TASK_TMP/tla2tools.jar"
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TASK_TMP/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TASK_TMP/states-bug139" -config bug139.cfg TaskLifecycle
```

Substitute each config in the results table, using a distinct `-metadir`.
Every author run completed in under three seconds; no TLC job was necessary.
If expanding the model can exceed a minute, use the repository's durable jobs
workflow. Exit 12 is an invariant counterexample; exit 13 is a temporal
counterexample. Neither is an invocation failure or a passing design.

Repair TLC logs, commands and hashes are in `output/TASK-18273/`.
The original pilot audit script and full audit report remain in `output/TASK-18026/`. None belong in this
folder. The shared audit artifact is
`dev_agent-2026-11-20-tla-audit-conformance.md`.

## Explicit never-launched cancellation business close

`NeverLaunchedCancelClose.tla` models the human-only transition in
`runtime/workflows/sequential_cancel_close.py`: `Cancel` is the existing fence;
`HumanClose` checks cancelled task plus the conjunction of no durable admission
or other launch evidence, commits one finish/CAS/audit/receipt, and `Replay`
preserves that receipt. `EngineFinish` abstracts the unchanged positive original
terminal+outer tail. `Admit` cannot run after the cancellation fence. Two keys
model conflicting requests and exact-key replay. The 256 historical unknown
entries stay unchanged; completion releases only computed business headroom.

Run with the pinned jar/command above, substituting module
`NeverLaunchedCancelClose` and configs `never-launched.cfg` and
`never-launched-unsafe.cfg`. The unsafe config deliberately removes the proof
conjunction and must violate `SafeHumanClose`. Results belong in task review
evidence. This finite atomic-transaction abstraction does not verify Python,
SQL parsers, individual proof sources, actual locks, crash storage, or native
cleanup. Refusal/rollback stutters; no cleanup or liveness claim is made.

TASK-19067 author run (TLC 2.19, official v1.7.4 jar SHA256
`936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88`):
`never-launched.cfg` exit 0, 14 generated/11 distinct states, depth 4, all five
invariants pass; `never-launched-unsafe.cfg` exit 12, 12 generated/9 distinct,
depth 3, expected `SafeHumanClose` violation with retained positive evidence.
Both used one worker, fingerprint 0, seed 1 and task-scratch state directories.
Small logs: `dev_agent/output/TASK-19067/tlc-{current,unsafe}.log`.

## D38 light startup

`LightStartup.tla` models exact recognition, then the operational mode question,
then distinct schema/complete certification and attachment. The four compatibility
triggers are separate initial modes; supported damage may attach through the
schema path but refuses the act that checks it, and the audit may report it.
`SchemaIsNotInventory` forbids using a schema fact as complete inventory;
`CompatibilityStaysComplete` preserves the old path. `ActChecksOwner` and
`RefusedOnlyAtAct` retain the local action boundary.
Attach queues one report-only cycle for schema mode. `BoundedAttachAudit` limits
it to one attempt; `PostAttachAudit` checks eventual execution under weak fairness
of the existing worker. Act never depends on audit completion or findings.

Mapping: Recognize/Question are `workflow_schema_load._LoadValidation.read_schema`
inside its caller-owned `_schema_snapshot`; Certify is `SchemaCertificate` versus
the unchanged `_complete_sequential` result; Attach is `OrgState._load_fenced`;
Act is the unchanged selected-owner guards; Audit is the report-only logical
worker. Team-move/ownership/naming/cutover consume the distinct type explicitly.
No schema fact enters `sequential_saved` or authenticates `history.retained`.
The finite model abstracts SQLite snapshot exclusion and native owners; it is
not SQL/FS refinement, an audit coverage proof or hard wall-clock guarantee, or
a CI gate. AuditCycle maps the app/dynamic handoff to
`OrgIntegrityMonitor.launch_light_attach` and its original logical helper.

Use the existing pinned TLC2.19/Java21 recipe with module `LightStartup` and
`light-startup.cfg`. Unsafe configs `light-startup-inventory-unsafe.cfg` and
`light-startup-compatibility-unsafe.cfg` respectively invent complete inventory
and let a compatibility org take the light path. Exact results are in RESULTS.md.

## Startup publication interval

TASK-21010 extends this model with separate native publication and sampling
retirement. `Wire` submits original discovery, `Published` retires it before
`Serve`, and `Stop` preserves active work until its same worker completes.
`Close` requires both publication and sampling retired (`NativeRetirement`).
`Sample` is a single serialized sampler; no parallel writer is admitted.
Cancellation permits no new serving or sampling; retained notifications may
still publish before the native join returns. Discovery liveness is conditional
on not stopping. Pinned TLC 2.19 / Java 21.0.13.1 explores 150 generated /
80 distinct states (exit 0); removing the native-retirement close guards yields
`NativeRetirement` violation (exit 12), then exact restoration passes. Logs:
`dev_agent/output/TASK-21010/offloop-model*.log`. The model does not prove OS scheduling or Python/SQLite
responsiveness; the focused heartbeat tests and private-copy run own those.

`StartupPublication.tla` and `startup-publication.cfg` model pre-worker closed
visit settlement, publication after wiring, and an initial normal reaper interval.
A completion arriving after wiring remains durable and is eventually published by
a fair periodic sweep. Startup cannot serve before settlement/wiring, and the
first periodic sweep cannot precede the interval. Two abstract ticks stand for
30 seconds; this is not a wall-clock serving bound. No cache, authority, history
validation, cancellation, native custody or queue consumption is modeled. Those
remain production/private-fixture obligations. Run the pinned TLC recipe above
with module `StartupPublication` and this config; evidence is task output.

## Native terminal observation encoding

`TerminalObservation.tla` isolates the fallible observation encoder from the
actual receipt's native settlement and retry. `HostTerminal` maps to
`TaskInvocation.host_terminal`; `Close` abstracts original close/release,
source/visit outer evidence and the supervisor retry continuation. `safe`
stands for the unchanged full-receipt cleanup/quiescence/survivor predicate;
other outer prerequisites are assumed satisfied, never inferred from the model.
`encoded` includes the existing native metadata byte bound. The model covers
previous-attempt clearing, unsafe retention, no positive proof without the current
clean receipt capture, proof and settlement independent of diagnostic encoding,
and a safe retry's continuation.
It abstracts receipt contents, native I/O, SQL atomicity and other retry vetoes;
the focused Linux-finish tests cover the concrete serialization and hook path.

Use the pinned TLC recipe above with module `TerminalObservation` and configs
`terminal-observation.cfg` and `terminal-observation-bug.cfg`, separate task-temp
metadirs. The bug config retains the early encoding exception and must violate
`SettlementIndependent`. The added `terminal-observation-proof-bug.cfg` restores
PR2000's diagnostic gate and must violate `ProofIndependent`; the safe config
must complete without errors. This small
model isolates diagnostic independence; it does not model separate proof commits,
source-fence refusals or the full proof-first order.
These results are review evidence under coding-practice-rules §2, not a CI gate.

Author TLC result (2026-12-03 10:05 Asia/Shanghai): pinned TLC 2.19 / Java
21.0.13.1; fixed config exit 0, 48 generated / 48 distinct states, depth 3,
no errors; bug config exit 12, `SettlementIndependent` violation after the
encoding failure of a clean actual receipt (25 generated / 25 distinct states).
Logs: `dev_agent/output/TASK-20377/tlc-current.log` and `tlc-bug.log`.

TASK-20393 capture checkpoint (2026-12-03 11:19 Asia/Shanghai): pinned TLC 2.19 /
Java 21.0.13.1; safe config exit 0, 48 generated / 48 distinct states, depth 3;
PR2000 proof-gate config exit 12, `ProofIndependent` violation with a clean current
capture and failed encoding (43 generated / 43 distinct states). Logs:
`dev_agent/output/TASK-20393/tlc-observation-safe-final.log` and
`tlc-observation-proof-bug.log`. The retained early-throw bug config still
violates `SettlementIndependent` (exit 12, 25 distinct states); its log is
`tlc-observation-bug-final.log`. The separate proof-first lifecycle model above
now includes the source batch, contained refusal and later retry. These capture
results describe the earlier observation-model revision; they do not replace
the outstanding native acceptance cases.

## Candidate-first publication (PR3 D35)

`FairPublication.tla` abstracts the32-candidate runtime page as width2 with two
non-candidates before candidate3. `Scan` maps to `publication_page` and advances
regardless of pending eligibility; `Publish` maps to the original exact
`notify_queued` recheck; `TaskChange` is a native change after discovery; `Crash`
loses the in-memory cursor once. Weak fairness requires continuing periodic
cycles, and liveness applies only to a candidate that stays pending. Infinite
restarts and authority that never becomes available provide no liveness claim.
The model abstracts candidate failures as non-publishable members; the real
schema case separately checks that a raised candidate exception cannot stop a
later candidate. It proves this finite ordering model, not Python execution or
native process custody; unchanged fence/proof ordering remains covered by
`SequentialProof.tla` and its prior evidence.

Pinned TLC2.19 / Java21.0.13.1, 2026-12-07 Asia/Shanghai, using the existing recipe
with module `FairPublication` and distinct task-scratch metadirs:

| Config | Exit | Generated / distinct | Result |
|---|---:|---:|---|
| fair-publication.cfg |0|95 /52|TypeOK, Safe and CandidateEventuallyOffered pass |
| unfair-publication.cfg |13|31 /16|Expected liveness counterexample: empty publishable page never advances past two non-candidates |
| stale-publication.cfg |12|36 /25|Expected Safe counterexample: observed pending, native task changes, stale enqueue |

Logs: dev_agent/output/TASK-20796/tlc-fair.log, tlc-unfair.log and tlc-stale.log.
The jar SHA256 is the pinned936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88.
These model runs are review evidence, never a new CI gate.

## Cancellation deadline and original custody

Run the [pinned TLC command](#run-tlc) with the modules below, one fresh
private metadir per configuration. Each row names the file without `.cfg`.
TLC 2.19, OpenJDK 21.0.13.1, 2026-12-31. Counts are generated / distinct.
The current settlement runs are in `dev_agent/output/TASK-25056/tlc2.txt`.
The earlier human-close traces are in `dev_agent/output/TASK-24939/tlc2-<config>.log`.

### Original settlement

`SettlementDeadline` extends `SequentialSettlement` from a cancelled P1
owner or an unresolved P2 preparation. P2 keeps its original unknown
journal through failure. A controlled original records abandonment,
guardian closure, lease release and scratch cleanup before outer close.
Worker retirement follows the receipt. The original repository inventory
is absent, closed or damaged. Only the first two permit positive release.
The model abstracts the ordered command evidence into that input.
Missing observations can stall
each stage independently of the deadline. The three clock values stand for one tick before, at and one tick
after D. Execution failure alone leaves the decision open. Definitive
teardown failure wins immediately at the writer. Clean closure needs both
the committed original receipt and a timely observation. The observation
survives a lost hint and delayed publication. A decision records one
addressed notice. The original launch count, allowance and result stay
fixed. A separate transition clears custody only with positive closure.

The clock, decision writer, eligible cleanup publication and independent
sibling get weak fairness. Stop, receipt creation and observation may stall
forever. Restart before closure preserves uncertainty. The sibling is an
independently enabled action, so the check assumes independent scheduling.
See [visit waits](../job-settlement/README.md#cancellation-across-wait-generations)
for rotation and [source delivery](../workflow-continuation/README.md)
for prompt and consumption.

| Configuration | Exit | States | Result |
| --- | --- | --- | --- |
| deadline-safe | 0 | 8207 / 2188 | Complete at depth 18 |
| deadline-equal | 12 | 3070 / 947 | StrictDeadline, observation at D wins incorrectly |
| deadline-late | 12 | 3743 / 1140 | StrictDeadline, observation after D wins incorrectly |
| deadline-absence | 12 | 948 / 373 | Custody, removal without a receipt |
| deadline-inventory | 12 | 5507 / 1596 | Custody, damaged inventory accepted after join |
| deadline-closed | 13 | 7613 / 2048 | PositiveRelease, closed inventory blocks release forever |
| deadline-join | 12 | 4188 / 1251 | Custody, release before the original worker returns |
| deadline-lost | 13 | 7391 / 2188 | Stutters after reopen with Stop pending, sibling done and clock past D |
| deadline-drain | 13 | 3076 / 949 | NoLateDrain witness, Failed persists across release |
| deadline-saved | 12 | 3939 / 1192 | NoDelayedPublication witness, timely observation still pending past D without a hint |

The last two configurations negate reachable states or transitions in
the safe model. The lost-hint mutant disables durable rediscovery. The
original `SequentialSettlement` runs retained their results. Both
`sequential-settlement` and `sequential-settlement-restart` exited 0 at
1032 / 266. The `-before` variant stalled at 926 / 242 (13) and `-unsafe`
violated NoFalseHold at 102 / 79 (12).

### Exclusive human close

`HumanDeadline` extends `NeverLaunchedCancelClose` for the eligible
never-admitted case with a stale lease. Each key represents a complete
authenticated command and caller generation. Begin, Stage and Gate share
one exclusive transaction. Only Visible calls HumanClose and changes
the durable lease. Rollback discards the tentative state. Time can pass
between Gate and Visible, then the reply can be lost. Readback uses
the committed key. Expiry waits for resolution of an outstanding writer.
A business close preserves all unknown journal entries and native custody.

| Configuration | Exit | States | Result |
| --- | --- | --- | --- |
| human-safe | 0 | 285 / 102 | Complete at depth 12 |
| human-early | 12 | 71 / 35 | FinalGate, deadline passes after Begin |
| human-anonymous | 12 | 64 / 34 | ExactCommand, checked first but committed second |
| human-stolen | 12 | 64 / 34 | OwnerBound, first command with owner 2 |
| human-leak | 12 | 8 / 8 | LeaseAtomic, rollback loses stale lease |
| human-redeem | 12 | 70 / 37 | NoRedemption, aborted commit becomes visible |
| human-release | 12 | 72 / 37 | Custody, manual close releases original |
| human-cross | 12 | 113 / 59 | NoCrossingReplay witness at depth 9 |

The crossing witness goes through Gate, Clock, Visible, lost response
and exact readback in that order. The original proof checks also ran with
`NeverLaunchedCancelClose`. The safe configuration exited 0 (14 / 11)
and removing proof violated SafeHumanClose (12, 12 / 9).

Decision assumes a fair clock, a resolving writer and available expiry
service. Delivery separately assumes a continuing eligible manager.
These finite abstractions cannot establish authentication, SQLite
ordering, lock duration, byte limits or real process and queue behavior.
