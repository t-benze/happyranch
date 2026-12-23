# Host cleanup recovery: bounded Model F

## Cleanup discovery and deferred task publication (#1981)

In the native scenario, `Discover` delivers the three records of a
verified inventory. `Discovery.tla` expands the proof required for that
abstraction. As in `BoundedLookup`, it freezes the native scenario and
checks a separate state space. Two pages cover two immutable attempts of
one task. Each page installs the corresponding outstanding cause before
comparison. A retry can see a previously retired slot empty. A page yield
allows continuation, while a failed partial scan restarts from the beginning.
Even the last page can lose owner or mode trust, change identity, signature
or publication epoch, or end with invalid evidence.

`DiscoveryMatches` checks the captured generation. On later passes starting
without a token, the last raise must also be unchanged. `Interfere` permits
one newer generation, including a raise and clear between absent samples.
The failed-pass generation saturates separately, outside this interference
window. A warning records failure and survives stale comparison. No guard
reads it. `PublishTask` requires coverage of both attempts and closure.
Retirement removes only the published, checked attempt's cause. An independent
hold and capacity still gate both queued grants.

`EventualEligibleAdmission` assumes eventual stable readable inventory,
available capacity, satisfied closure and native obligations, and release
of the independent hold. Scan steps and grants have weak fairness. Publication
and exact retirement have strong fairness because they can become eligible
only on recurring completed turns. Nothing forces external readiness. The
model abstracts storage writes, fresh native observations on immutable rows
and the exact task outcome. The executable cases own row replacement, timing,
budgets, diagnostic content and actual persistence. The model does not change
the scoped admission policy.

Run the pinned command below for each row with a fresh absolute state
directory and `-config <file> Discovery`. Retain the original `HostCleanup`
matrix below as separate controls. These checks supply review evidence only.

| Config | Expected exit and witness |
| --- | --- |
| `discovery.cfg` | 0, safety and conditional progress |
| `discovery-partial.cfg` | 12, `StableVerifiedClear` after the first page |
| `discovery-owner.cfg` | 12, `StableVerifiedClear` after owner trust fails at exit |
| `discovery-mode.cfg` | 12, `StableVerifiedClear` after mode trust fails at exit |
| `discovery-stale.cfg` | 12, `NewerDiscoveryPreserved` on clearing a newer token |
| `discovery-aba.cfg` | 12, `NewerDiscoveryPreserved` on accepting interrupted absence |
| `discovery-suffix.cfg` | 12, `TaskPublicationCovered` before the sibling is seen |
| `discovery-stale-publish.cfg` | 12, `TaskPublicationCovered` despite a rejected comparison |
| `discovery-need-token.cfg` | 13, `EventualEligibleAdmission` when a deferred publication or retirement cannot proceed after clearance |

## Pre-claim reply cancellation (#2210)

`ReplyWaiter.tla` follows one fenced pair-lock cancellation through restart.
Ordinary pair recovery skips the reply. A scoped cleanup hold and a
Founder-abort predecessor veto can clear independently. The veto can
refuse reservation repeatedly while the successor retains its own proof.
Startup and periodic publication share a ticket through reservation. The
model allows one lost notification, one coalesced arrival and stale-range
deferral. It abstracts validated closure and atomic claim, leaving dispatch
and storage faults to the standalone cases. Weak fairness covers the runner,
restart, scheduler and worker. Neither clearance is assumed. Once both
clear, the original reply must reach one claim at the latest range, with
no double ownership or launch under either block.

Archive and resume are a scope condition here. The model assumes an open
thread and current participation. The census, probe and supersession
replays skip ineligible receipts for that pass. Resume or restored
membership permits reconsideration of surviving work without recreating
discarded replies. The standalone `ArchivedReplayTests` exercise these
transitions outside the model.

Use the pinned command below with `-config reply-waiter.cfg ReplyWaiter`
and a fresh scratch metadir for each config. TLC 2.19 on OpenJDK 21.0.13.1
with one worker, fp 0 and seed 1 checked 148 generated states, 68 distinct,
depth 10, exit 0. With `reply-waiter-veto.cfg`, the old veto prevents
certification and finish. After boot, quiescence, host clearance and
coalescing, the range ends at 2 with no ticket and no claim (exit 13).
`reply-waiter-missing.cfg` still reproduces settlement without deferral
(exit 13).

## Unbound thread spawn failure (THR-407 seq88)

`SpawnFailure.tla` checks one reservation with current original return,
unproved ownership or proven exclusion. A good sample represents a fresh,
spaced, complete exact absence check. The independent last-three history
checks streak reset on a bad sample or restart, including restart between
audit commit and removal. Eligibility abstracts the DB and descriptor gates.
The model distinguishes a first attempt, a retry after a clean launch and a
retry with uncertain prior cleanup. `CommitFinal` includes any launch callback.
`Safe` excludes a launched final attempt or uncertain prior cleanup.
`RetryReady` checks that a returned, eligible unlaunched retry can publish
after three good samples without a restart. It checks availability of that
transition, without modeling scheduling, SQLite or Linux behavior.

Run the pinned TLC command below with `-config spawn-failure.cfg SpawnFailure`
and a fresh task-scratch metadir. TLC 2.19, one worker, fp 0 and seed 1
checked 3,390 generated and 806 distinct states without a violation.

## Bounded task evidence lookup (#2034)

`HostCleanup.tla` defines `LookupResult`, `BoundedLaunchProof` and
`EvidenceRetry`; `BoundedLookup.tla` checks this factored boundary while freezing
Model F's existing native/store context. It models zero/one/at-least-two
candidate tasks, 1/128/129/257 audit rows, zero/one/duplicate matches, startup
cutoff eligibility, latest-boundary equality, quiescence, cutoff capture,
evidence publication and retry scheduling. `Page` advances at most 128 rows;
proof remains pending until the entire frozen candidate history is scanned.
The `matches` value abstracts the eventual full-history result, not an early
page's observed count. A missing cutoff also yields pending. Ambiguity,
a post-cutoff row or a later boundary refuses. Only quiescent pending evidence
gets the one-second retry. Host waits and definitive refusals retain the
saturated 60-second delay. Capture, paging, evaluation and publication have weak
fairness; eligible finite history eventually closes, including more than 128 rows.
`LookupRecovery` has no lifetime row-count eligibility restriction.

Production rechecks `tasks(assigned_agent,current_session_id) LIMIT 2` using
`idx_cleanup_tasks_agent_created_id`, then explicitly selects
`idx_audit_log_task_id` for that task's pre-cutoff audit rows, descending with
`LIMIT 128`. Filtering action after acquisition bounds traversal even with sparse
launch boundaries. Each call processes at most 128 rows / 2 MiB of launch
payloads, with a 16-KiB per-payload guard and a 100-ms yield between rows. Later
turns resume the one active cursor; 64 completed task/owner results are cached
against immutable frozen history. Cache eviction never restarts an active scan.
Payload guards, strict started-boundary decoding, complete task-local tuple
uniqueness and `_current`'s fresh latest id+digest fence remain mandatory.
No index or schema is added. This is bounded progress through same-task history,
not constant total work for arbitrarily large same-task history. The task lookup
index narrows by agent and still filters session; SQL plans alone do not prove
mathematical constant-time acquisition.

The publisher returns `True` only after the existing proof chain, `False` for
refusal, and `None` for an uncaptured cutoff or unfinished history scan (including
waiting for the active scan). The coordinator caps that record's retry at one
second only after a fresh quiescent observation with complete remembered
identities, at both evidence-publication calls. Exceptions, definitive refusals,
discovery waits and unquiescent/unknown native observations retain ordinary
backoff. No process observation or signalling policy changes.

The old global scan also rejected a same-key boundary on a different task. The
new lookup rejects multiple tasks currently claiming the owner's agent/session
and duplicate tuples within its one candidate. The normal launch writer uses
`invocation.task.id`, checks current task/session custody, and uses fresh UUID
session/preparation/attempt identities; no normal writer path was found that
copies that tuple to another task. An arbitrarily injected historical duplicate
on a different task that no longer claims the session is outside this lookup's
population. This is an explicit limit, not global historical uniqueness proof.
The model abstracts task-local proof eligibility; it does not establish UUID
uniqueness, database integrity, cross-task historical uniqueness, cache fairness
across multiple owners, SQL/byte/time bounds, or Python execution correctness.

Focused TLC results, TASK-20857, 2026-12-07: pinned jar SHA-256 from the recipe
below verified, TLC 2.19 / OpenJDK 21.0.13.1, one worker, fp 0, seed 1 and
512-MiB heap. Each run completed in under one second.

| Config | Exit | Generated | Distinct | Result |
| --- | ---: | ---: | ---: | --- |
| `bounded-lookup.cfg` | 0 | 5,792 | 3,560 | Safety, short pending retry, unchanged host wait and conditional recovery pass |
| `bounded-lookup-ambiguity.cfg` | 12 | 4,715 | 3,265 | Intended `LookupSafety` violation |
| `bounded-lookup-pending.cfg` | 12 | 1,157 | 1,155 | Intended `PendingRetryShort` violation |
| `bounded-lookup-ceiling.cfg` | 13 | 5,788 | 3,556 | Intended `LookupRecovery` temporal violation after restoring the lifetime ceiling |

```sh
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TASK_TMP/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TASK_TMP/states-bounded" -config bounded-lookup.cfg BoundedLookup
```

Repeat with each negative config and a distinct absolute scratch metadir.
Transcripts: `dev_agent/output/TASK-20857/tlc-bounded-lookup.log`,
`tlc-bounded-lookup-ambiguity.log`, `tlc-bounded-lookup-pending.log` and
`tlc-bounded-lookup-ceiling.log` (task recall). These supersede the focused
TASK-20842 lookup results; earlier Model F and binding results below remain
historical, not reruns. SQL plans, payload guards, byte limits, process identity
and complete proof/retirement behavior require executable tests and independent
QA. The task-specific selection is
`uv run --frozen pytest tests/daemon/test_task_cleanup_recovery.py -q -s --tb=short`
with an explicit `--basetemp` under `$TMPDIR`; this one named file is admitted in
`tests/conftest.py`. Broad collection stays retired; required CI stays lint/static.

## Bind-failure retirement (#2047 / #2048)

`BindingSpec` extends this module with the original-return boundary fixed in
merged #2048. Two independent record IDs each fail bind once, capturing the
accountant's returned generation `g` (1 or 2), rather than assuming that it equals
the durable record generation. A clean finish represents both positive native
quiescence and complete remembered-identity coverage. Its original `returned`
tail pops the saved token, successfully retires the record, then compare-clears
exactly `g` under that record's cause. The other record's cause is untouched.
One optional newer same-cause generation `g+1` must survive. An unclean finish
also represents a newer recovery-owned cause; the unresolved original return
hands it to recovery. A failed retire pops the token but removes neither the
record nor any cause.

`BindingOutstandingCauses`, `BindingRetirementSound`,
`BindingUncleanRecoveryOwned` and `BindingRetireFailurePreserves` check these
boundaries. `BindingNewGenerationPreserved` rejects clearing `g+1`.
`BindingAdmissionRecovery` requires eventual admission once all records have
successfully retired and no newer cause exists. Weak fairness of admission makes
a leaked bind cause observable as a permanent block. The two negative configs
override only the clear behavior; they retain the same properties.

This is a factored scenario, not the Cartesian product of binding and startup
recovery. `Spec` freezes `binding` at its initial value; `BindingSpec` freezes
the old recovery variables, whose initial values are inactive context in this
scenario. Recovery fairness uses the original `recoveryVars` tuple because its
subactions do not assign `binding`; `Next` separately keeps that state frozen.
`binding.admitted` assumes every other host obligation is absent.
The existing `Spec` continues to check discovery, durable recovery, task/thread
closure and FIFO. No new claim about their interleavings follows from the
binding results. Recovery after failed retirement or an unclean return remains
the existing Model F boundary; this scenario promises no admission for those
paths. Store crashes, partial writes, reconstruction and Python execution still
require separate executable evidence.

2026-12-07 12:49:26 Asia/Shanghai, TASK-20781: pinned jar SHA-256 verified,
TLC 2.19 / OpenJDK 21.0.13.1, one worker, fp 0, seed 1, 512-MiB heap and
distinct absolute task-scratch metadirs. From this directory, run the pinned
command below, substituting each binding config:

```sh
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TASK_TMP/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TASK_TMP/states-bind-failure" -config bind-failure.cfg HostCleanup
```

| Config | Exit | Generated | Distinct | Result |
| --- | ---: | ---: | ---: | --- |
| `bind-failure.cfg` | 0 | 2,194 | 890 | All binding safety and temporal properties pass |
| `bind-failure-bug.cfg` | 13 | 2,354 | 882 | Intended `BindingAdmissionRecovery` violation |
| `bind-failure-noncompare.cfg` | 12 | 196 | 124 | Intended `BindingNewGenerationPreserved` violation |

The no-clear trace retires both records at captured generation 2, keeps both
causes at 2 with no bump, and stutters forever without admission. The
non-compare trace captures 1, bumps that cause to 2, then a successful clean
retirement incorrectly clears it to 0. Both runs finished in under one second.
Transcripts are `dev_agent/output/TASK-20781/tlc-bind-failure.log`,
`tlc-bind-failure-bug.log` and `tlc-bind-failure-noncompare.log` (task recall).
These results cover the binding scenario only; historical recovery results
below are not a rerun of this revision.

The first combined verification (JOB-11197, 2026-12-07 13:06 Asia/Shanghai)
reproduced the five existing safety counterexamples, but `current.cfg` and
`finite-retry.cfg` exited 255 with an undefined `binding` during fairness
evaluation (11 generated / 10 distinct each). Those are tool/model errors,
not passes or intended violations. Recovery fairness now uses `recoveryVars`
as described above; the all-config rerun and its bounded transcripts are
recorded in TASK-20781's verification output and follow-up PR.

## Recovery scenario

Issue #1944 slices 1–4, on the retained PR1949 branch. This is a finite
protocol model, **not a proof of Python execution, SQLite/systemd behavior,
native containment or deployment**. TLC is review evidence; no dependency,
CI trigger, merge gate or live recovery operation is added. Slice 4 adds queued-drain/no-launch deferral and `drain-no-deferral.cfg`.

Three outstanding records preserve the two uncertain attempts of one thread
invocation and add one stranded task attempt. Thread controls still require both
current-row companions and both original closures. Their immutable owners include
org, task/thread, session, preparation,
attempt, record and target. The thread's selected lifecycle row can advance once;
the task's captured launch boundary stays fixed. A task starts either stranded on
that exact boundary or with a different live later attempt. `TaskClose` requires
prior-daemon exclusion plus fresh exact-target native proof and the matching task
row; `TaskFail` hands that attempt to the existing failure path. Both durable
closure and a terminal current task row precede task retirement. The later-live
case never closes, even when the old native target is absent. `TaskLaterAttempt`
also races a new live owner against observation, closure COMMIT and failure handoff;
a committed closure for the old attempt cannot fail or retire that new owner.

Companion history is append-only and same-key publication is idempotent. Restart
retains durable obligations, task closure, history and retry index, invalidates
observations, reconstructs causes and requires complete discovery and prior-daemon
exclusion. Exclusion alone never substitutes for native proof. This finite model
abstracts bounded identity coverage into `readable`; escaped-identity coverage,
byte limits, uncertain SQLite COMMIT and job-row preservation remain executable
contracts, not claims made by TLC.

The #1993 round-3 first-launch fix does not change model assumptions or
transitions. The eligible matching task owner already abstracted by `TaskClose`
includes host-initialized ordinal-0 metadata, which spends no retry. Consumed,
provider, future-scheduled and foreign journal states remain outside readiness;
no retry budget or scheduling transition is added. Exact journal writer checks
and preservation are executable host-regression contracts. Model/config bytes
and their retained TLC evidence remain unchanged; TLC was not rerun for this fix.

The #1993 round-2 history fix does not change model assumptions or transitions.
Production freezes one pre-admission audit high-water ID, then resolves only
outstanding exact owners through resumable bounded pages with no lifetime-history
ceiling. Initial watermark failures retain a separate global cause until capture
succeeds, so delayed capture is still before current-boot admission. Incomplete
or failed lookups stutter at the existing discovery/retry boundary; `TaskClose`
still requires the same exact prior-boot owner, exclusion and fresh native proof.
The existing eventual-storage-availability condition remains necessary for
`Recovery`. History sizing, cursor progress and transient read recovery are
executable regression evidence, outside this finite model. Model/config bytes
and the retained TLC evidence below are unchanged; TLC was not rerun for this fix.

| Model action/state | Production correspondence |
| --- | --- |
| Initial `due` obligations / `Owner` | `HostCleanupStore`, supervisor arm-before-launch and immutable Linux descriptor/binding; initial model boundary is already armed, unresolved and producer-settled lifecycle history |
| `Observe` / native predicates | `LinuxSystemdBackend.inspect_cleanup`; exact identity, complete readable empty census and terminal/positive-absence unit; a foreign identity is rejected |
| `OriginalReturn` | Original runner worker acknowledgements, joined stop dispatch and positively closed effect/preparation inventory; lifecycle settlement alone is insufficient |
| `TaskClose` / `TaskFail` | `TaskCleanupPublisher`: pre-admission captured exact launch boundary, strict `task_original_producer_closed`, then shared startup dead-session FAILED/audit/parent-wake path; job settlement is excluded |
| `Publish` / `history` | `ThreadMoveAdmission.publish_cleanup_evidence`: move gate → DB lock, exact-final-row recheck, append/COMMIT/readback and `(final row, attempt, record)` dedupe |
| `AdvanceFinalRow` | New selected lifecycle row racing observation, companion publication or retirement; older evidence remains historical and loses clearance authority |
| `RetireControl` | `ThreadMoveAdmission` retires exact live/control generation only after all uncertain attempts have companions |
| `Retire` / `Unlink` | `HostCleanupRecovery.turn` expected-generation retirement, final-row revalidation, owned unlink and parent fsync |
| `BindingBind` / `binding.captured` | `HostCleanupRecovery.bind` retains the generation returned by `note_measurement_failure("cleanup_binding_unavailable", cause_id=record_id)` |
| `BindingFinish` / `BindingReturned` | `finished` proves quiescence and complete identity coverage; `returned`'s retiring branch calls `handle_successful_reprobe(cause_id=record_id, generation=bind_generation)` only after successful `store.retire` |
| `BindingBump` / `BindingRecoveryHandoff` | A newer same-record cause survives compare-clear; an unclean original return leaves the record and cause recovery-owned |
| `causes` / `NewCauseGeneration` | Accountant cause ownership; record captures generation 1, and a concurrent generation 2 must survive compare-clear |
| `Discover` / `Restart` / `ExcludePriorDaemon` | Discovery latch through a complete inventory; startup due-now recovery and separate proven prior-daemon exclusion with retained original closure population |
| `Retry` / `retry` / `Delays` | Cleanup backoff 1,2,5,10,30,60,60…; the model quotients intermediate delay indices to first (0) and capped (5), whose transition repeats and leaves observation enabled. These are cleanup intervals, not provider retry allowances |
| `DrainClose` / `DrainDefer` / `DrainReserve` | Original queued no-launch closure certificate, ordinary deferral append, then normal pending followup reservation; no process or native clearance inferred from an empty attempt list |
| `Admit` / `Release` / `queue` | Daemon-wide host gate plus predecessor proof coverage; two existing waiters keep order and identity, with the first lease released before the second admission |

Safety checks retain every required cause until its obligation retires, preserve
newer cause generations, require complete positive native proof and exact
identities, reject stale-row retirement, require every record's current-row
companion before admission, and preserve FIFO. `AppendOnly` checks the full
transition relation for prefix preservation of both audit and lifecycle
sequences; it does not merely compare their final lengths.

`Recovery` is conditional on eventually stable terminal-empty/readable native
state, returned thread workers and dispatch/effects, proven exclusion and a matching task row, successful durable writes,
and absence of a new independent cause. The model deliberately does **not**
force the environment, owners or storage to become ready. Weak fairness covers
discovery, exclusion, publication, retry, control retirement, file retirement,
unlink, admission and release.
Strong fairness for each correct exact-target observation rules out endlessly
choosing only foreign/mismatching observations while the target remains eligible.
Under these assumptions all three obligations retire and both FIFO waiters admit.
A populated survivor, permanently unreadable census, unreturned producer, failed
writes or newer independent cause may keep admission closed forever.

Bounds and omissions: three records, two selected thread rows and one fixed task launch boundary, first/capped retry indices
(the four intermediate time-only delays are collapsed), one optional restart, one
cause-generation race and two waiters. Native convergence is monotonic through
active-empty / populated / unreadable states to clean; stuttering represents
permanent failure. The final-row race occurs before the first unlink. An
unexplained newer row after retirement remains blocked in production and has no
liveness promise here. Arm/publication syscall crashes, actual time budgets,
byte/schema validation, PID/cgroup identity authentication, SQL uncertainty,
locks, process scheduling, preparation streams, provider effects and OS teardown
need the separate executable tests and independent QA. Atomic actions abstract
one observation at a time; they do not prove lock ordering or I/O cancellation.

In particular the monotonic native abstraction does not model a descendant
leaving a scope while remaining alive. Production retains authenticated
original/survivor PID/start identities monotonically in the durable record and
requires fresh identity-safe checks of all of them, even outside that scope.
The executable `test_escaped_remembered_survivor_blocks_until_identity_safe_death`
covers live escape, reconstruction, unreadability, absence/zombie/PID reuse and
companion publication without adding signalling authority. Identity-budget
exhaustion stays UNKNOWN.
`test_identity_byte_exhaustion_stays_unknown_after_reconstruction` covers the
unchanged record byte cap without granting clearance from a smaller old snapshot.
Model F also begins after pre-arm parent resolution:
the durable `preparing` obligation and original positive no-launch return are
covered by `test_prelaunch_parent_failure_retries_after_original_no_launch_return`;
fresh parent/unit/path proof cannot replace that original closure. These are
executable contracts, not additional claims from the existing TLC results.

The recorded run tables below are historical pre-#1993 evidence. New results
for the three-record extension must be recorded separately with their actual
commands, counts and exits.

Run from this directory using the pinned [task-lifecycle TLC recipe](../task-lifecycle/README.md#run-tlc).
Keep the jar and every distinct state directory in absolute task scratch:

```sh
curl -fL https://github.com/tlaplus/tlaplus/releases/download/v1.7.4/tla2tools.jar -o "$TASK_TMP/tla2tools.jar"
printf '%s  %s\n' 936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88 "$TASK_TMP/tla2tools.jar" | sha256sum -c -
/usr/bin/java -XX:+UseParallelGC -Xmx16g -cp "$TASK_TMP/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TASK_TMP/states-current" -config current.cfg HostCleanup
```

Repeat the final command with each config and a fresh `-metadir`. Use persistent
jobs for these checks, inspect actual receipts, and record exits, distinct-state
counts and wall durations. Exit 12 means an invariant counterexample; exit 13
means a temporal counterexample. A syntax/tool failure is neither intended proof
nor a passing model.

| Config | Required outcome |
| --- | --- |
| `task-without-closure.cfg` | Removing the task closure/state precondition violates `NoConcurrentLiveTask` (exit 12); old-target native absence alone permits admission over a later live task |
| `current.cfg` | All safety properties, `AppendOnly` and conditional `Recovery` pass (exit 0) |
| `global-clear.cfg` | Clearing one record globally violates `RequiredCauses` (exit 12) |
| `empty-active.cfg` | Accepting an empty active unit violates `NativeProofSound` (exit 12) |
| `stale-row.cfg` | Using old-row evidence violates `ExactFinalRowRetirement` (exit 12) |
| `finite-retry.cfg` | A finite retry cap strands a now-safe record and violates `Recovery` (exit 13) |
| `drain-no-deferral.cfg` | Dropping the real deferral before ordinary reservation violates `DrainDeferral` (exit 12) |
| `bind-failure.cfg` | Binding safety, failed-retire preservation and conditional admission recovery pass (exit 0) |
| `bind-failure-bug.cfg` | Pre-#2048 retirement without clear violates `BindingAdmissionRecovery` (exit 13) |
| `bind-failure-noncompare.cfg` | Unconditional clear erases a newer same-cause generation and violates `BindingNewGenerationPreserved` (exit 12) |

An initial unquotiented exploratory current run exhausted the 512 MiB heap during
liveness checking (exit 1 after 145.274s, 1,598,915 distinct states last reported).
It is not a model PASS or counterexample. The bounded first/cap quotient removes
intermediate time-only states; discarded transient observation snapshots are
canonicalized after retry/publication. Final results follow below.

## Executed TLC results

2026-11-29, TASK-19950 / JOB-10204: pinned jar digest verified, TLC 2.19,
OpenJDK 21.0.13.1, one worker, fp 0, seed 1, `-Xmx512m`, distinct task-scratch
metadirs. All four negative outcomes are intentional model defects, not passes.

| Config | Exit | Generated | Distinct | Wall seconds | Checked/violated property |
| --- | ---: | ---: | ---: | ---: | --- |
| `current.cfg` | 0 | 1,340,959 | 174,496 | 17.572 | `All safety + AppendOnly + Recovery` |
| `global-clear.cfg` | 12 | 109,635 | 19,590 | 1.070 | `RequiredCauses` |
| `empty-active.cfg` | 12 | 8,723 | 2,262 | 0.717 | `NativeProofSound` |
| `stale-row.cfg` | 12 | 199,318 | 32,693 | 1.378 | `ExactFinalRowRetirement` |
| `finite-retry.cfg` | 13 | 419,150 | 59,652 | 5.975 | `Recovery` |

The finite-retry trace ends with the environment clean/readable, both original
returns complete, writes ready, discovery complete, exclusion proven and no new
cause. Record 2 remains `due` at index 5; its observation is disabled, controls
remain retained and both waiters stay queued forever. This violates `Recovery`;
both histories remain append-only. The other traces respectively show another
outstanding record with its cause erased, a committed fact with terminal=false,
and an unlinked record whose only fact names the older final row.

Exact argv, exits, durations, stream byte counts/hashes and raw bounded logs are
`output/TASK-19950/tlc-2-results.json`, `tlc-job-receipt.json`,
`tlc-*-2-stdout.log` and `model-source-hashes.json` in the dev_agent workspace
(retrieve via task recall). The initial heap failure remains recorded separately.
The later slices explicitly initialized the shared fresh-org workflow schema
and added C08's executable two-attempt/one-proof fixture. Their executed results
remain attributed to the later maker receipts; these TLC results alone establish
neither executable behavior nor deployed acceptance.
The correction keepers additionally drive real repository refresh through Linux
durable arming, resume full-family lifecycle validation beyond 1024 rows (including
foreign-tail and changed-final refusal), and reconcile the authentic interrupted
initial link/unlink pair while rejecting foreign aliases and missing producer
closure. Those executable checks own the concrete mechanisms abstracted by this
model. All historical TLC receipts in this README predate the task extension and do not verify it.

## Slice 4 drain extension

`drainState` adds a distinct pending TASK_FOLLOWUP with no native attempt. Its
original callable/dispatch and repository preparation must positively close
before an exact-row certificate; durable writes and prior-daemon exclusion after
restart precede the real deferral stamp. Only that deferral permits the ordinary
reservation. `DrainDeferral` rejects reservation after silently dropping the
stamp. Weak fairness for closure/deferral/reservation extends conditional
`Recovery` to this pending token. The finite model abstracts the closed evidence;
it does not prove Python/SQLite preparation, lock ordering or systemd behavior.
Existing negative configs retain their original definitions; the new config
overrides the zero-argument `DrainNoDeferral` definition.

TASK-19976 / JOB-10233, same pinned digest, Java21/TLC2.19, one worker, fp0/seed1,
512-MiB heap and separate scratch metadirs:

| Config | Exit | Generated | Distinct | Seconds | Result |
| --- | ---: | ---: | ---: | ---: | --- |
| `current.cfg` | 0 | 1882185 | 278128 | 29.989 | Safety, AppendOnly, conditional Recovery |
| `drain-no-deferral.cfg` | 12 | 71877 | 14071 | 1.008 | Intended `DrainDeferral` violation |

The negative trace closes the original producer, passes certificate/deferral
publication, then reserves while `drainDeferred=FALSE`. Its invariant violation is
intentional. Exact commands, stream sizes/hashes and authenticated receipt are in
`output/TASK-19976/tlc-results.json` and `tlc-job-receipt.json` (task recall).

For #1993, `NoConcurrentLiveTask` asserts that any admission has a durable task closure and a terminal exact task row. The negative override removes the task producer precondition from publication, retirement and unlink; the invariant itself remains unchanged. Task budgets, parent/founder routing and running jobs are intentionally outside this finite protocol model and require the focused executable checks.

## Task extension verification (#1993)

TASK-20293 / JOB-10586, 2026-11-30: the pinned jar digest was verified;
TLC 2.19, OpenJDK 21.0.13.1, one worker, fp 0, seed 1 and separate scratch
metadirs. The initial extension run used `-Xmx512m`.

| Config | Exit | Generated | Distinct | Seconds | Result |
| --- | ---: | ---: | ---: | ---: | --- |
| `task-without-closure.cfg` | 12 | 150775258 | 15909977 | 504.118 | Intended `NoConcurrentLiveTask` violation |
| `empty-active.cfg` | 12 | 23491 | 5752 | 0.818 | Intended `NativeProofSound` violation |
| `global-clear.cfg` | 12 | 703559 | 118235 | 3.452 | Intended `RequiredCauses` violation |
| `stale-row.cfg` | 12 | 1790723 | 272346 | 7.481 | Intended `ExactFinalRowRetirement` violation |
| `drain-no-deferral.cfg` | 12 | 299394 | 55789 | 1.935 | Intended `DrainDeferral` violation |
| `finite-retry.cfg` | 1 | — | — | 385.597 | Heap exhausted during liveness checking; incomplete |
| `current.cfg` | 1 | — | — | 288.944 | Heap exhausted during liveness checking; incomplete |

The two heap failures prove neither safety nor liveness. Their last progress
reports were 1,566,678 and 1,498,757 distinct states respectively, with queued
states remaining. The unchanged model/configs were retried with `-Xmx16g` using
the recipe above; all invariants, fairness and properties remained enabled.

| Config / job | Exit | Generated | Distinct | Seconds | Result |
| --- | ---: | ---: | ---: | ---: | --- |
| `finite-retry.cfg` / JOB-10588 | 13 | 26138560 | 2851612 | 652.698 | Intended `Recovery` temporal violation |
| `current.cfg` / JOB-10588 | — | — | — | 3000.757 | Deadline reached; incomplete |
| `current.cfg` / JOB-10590 | 0 | 170947606 | 17061792 | 5353.234 | All safety, `AppendOnly` and conditional `Recovery`; no errors |

The positive retry changed only its deadline from 3000 to 14400 seconds and
used a fresh state directory. It completed on 2026-11-30 UTC; its terminal
receipt was authenticated on 2026-12-01 Asia/Shanghai. The model/config bytes
remain identical after the sibling #1992 rebase. Neither earlier heap failure
nor timeout is counted as a passing check. Exact argv, stream bytes/SHA-256,
durations and transcripts are retained under `output/TASK-20293/` in
`verification-results.json`, `verification-retry-results.json`,
`verification-current-long-result.json`, `job-10590-receipt.json` and
`tlc-*.log` (retrieve via task recall).
