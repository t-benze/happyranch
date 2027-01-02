# Retained job recovery

`JobSettlement` models the shared running-only CAS/audit, two matching positive
observations, registration and finalizer competition, the sweep's same-boot
leader veto, earlier-boot source, notification loss, terminal-waiter rediscovery,
a second job, root hold/Resume and one admitted session/business completion.
Unknown producer/Pause evidence is preserved. Busy/unknown/rollback stutter.
The [retained Stop model](../retained-job-stop/) owns the detailed source/identity
recheck abstraction and its unsafe final-recheck counterexample; it is unchanged.

Fairness abstracts continued bounded cursor service and eventual available
storage/readers, release of holds, completion of the second job and working
admission. It grants no liveness to permanently unknown evidence or held roots.
`safe.cfg` must exit 0. `unsafe-no-rediscovery.cfg` must exit 13 at
`EventuallyAdmitted`: commit, lose the notification, then stay up without a
persisted-waiter retry. A queue hint alone is not admission.

Use the pinned [TLC recipe](../task-lifecycle/README.md#run-tlc), TLA+ tools
v1.7.4/TLC 2.19, jar SHA-256
`936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88`,
`/usr/bin/java`, `-workers 1 -fp 0 -seed 1` and distinct private metadirs.
These are review results, not CI gates or proof of Python refinement, kernel
identity, authentic history, SQL query bounds, real I/O latency or shutdown joins.

## Visit job waits

VisitJobWait composes this model family: JobSettlement's authentic terminal CAS
is the visit model's JobTerminal action; private route/owner cases cover the
Python seam. The finite abstraction has one visit/principal/run/input selection,
two job terminal bits and two wait generations. Phase encodes the SID pair,
including an explicitly unsafe split tuple. Closed evidence and consumed waits
survive restart; volatile hints may be lost repeatedly. Unknown preparation is
sticky. Renderer/safe no-launch Hold, Pause, running cancel and immediate Held
cancel are explicit. HeldFounderCancel represents Founder/source cancellation;
HeldInitiatorCancel has the same immediate finish. Later JobTerminal changes
only job receipts, never the visit, SID, node or run. Held cancel with both bits
terminal also preserves the no-live-job regression.

visit-safe.cfg checks the wait/node separation, same visit/principal, SID pair,
one consume, proof-at-commit, positive closure/drain (with the explicit existing
Held-cancel exception), sticky unknown and eventual admission under available
service. Weak rediscovery and strong preparation fairness abstract bounded
cursor/queue service despite lost hints; a later Pause/Hold/cancel withdraws
eligibility, and no unknown or held owner receives liveness authority.
RendererRefused and PreparationFailed preserve the old closed wait without
consuming it; NoLaunchPreservesWait checks those original no-launch outcomes.
Launch clears the prior segment's native closure. CancelNativeClose abstracts
the new original owner's positive closure, so a consumed continuation cannot
borrow its predecessor's close receipt to finish cancellation.

NativeFailure records an authentic failed end after ReportWait on either wait
generation. FailureOuterClose represents that segment's original positive
terminal/outer closure, distinct from a resumable CloseWait. FailedWaitIsNotResumable
keeps its native wait unconsumed and its node result absent. The closed failure
can produce the causal Hold or finish an already running cancellation after job
drain. An uncertain outer close still becomes sticky UNKNOWN. The V21failure
selectors exercise these transitions through the actual Python proof owners.
ClosedFailureDisposed checks eventual causal Hold while eligible, and eventual
cancellation finish after authentic outer closure and all job terminal facts.
Weak Hold/cancellation-finish fairness abstracts continued settlement service;
it grants no closure to an uncertain native owner or unfinished job.

The finite safe model has 579 generated / 225 distinct states (depth 19).
The three negative configurations produce, respectively, 241 / 97 states at
WaitIsNotNodeResult, 377 / 123 at EventuallyAdmitted, and 404 / 142 at
SIDPairConsistent. Each completed in under one second with pinned TLC2.19 and
Java 21.0.13.1 on 2026-12-08. Exact command/head/timing records are in the maker's
task output; the configurations are independently rerun at the final head.

```bash
/usr/bin/java -cp "$TLA2TOOLS_JAR" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$CASE_METADIR" -config visit-safe.cfg VisitJobWait.tla
```

Use the same pinned jar above. Invoke each config separately with its own private
metadir: visit-safe.cfg (exit 0), unsafe-visit-node-result.cfg (WaitIsNotNodeResult,
exit 12), unsafe-visit-no-rediscovery.cfg (EventuallyAdmitted, exit 13), and
unsafe-visit-double-consume.cfg (SIDPairConsistent, exit 12). These counterexamples
are intentional failures. The model abstracts authentic native facts and does
not prove Python refinement, real process death, resource bounds or V28 latency.

## Linux job-scope closure

`JobScope.tla` covers THR-307 seq513: the job guardian and script share a
transient user scope, escaped descendants remain scope members, original root
reap precedes positive closure and closing the duplicate fence fd. Fallback
retains OPTION A's group/session blind spot. `ReadError` prevents positive proof;
`Crash` changes no scope membership, so parent loss alone never empties it.
`ScopeKill` abstracts the independent guardian budget and daemon post-reap
teardown. The daemon and its OrgFenceGuardians are outside the scope by launch
construction; this finite model does not simulate OS PID reuse, systemd I/O,
unit-generation validation, pipe draining, SQLite or actual lock custody.

Map: Launch → shared backend scope argv + guardian membership binding;
Escape → setsid/daemonize descendant; RootExit/Reap → native Process exit/reap;
ScopeKill → whole-scope KILL/stop; Close → confirm_job_processes_empty;
ReadError → failed native unit/hierarchical cgroup observation; Crash → daemon
loss while the user-manager scope/independent guardian survive. Existing
JobSettlement and retained-job-stop own terminal CAS and proof rechecks.

Use the pinned TLC recipe above, from this directory with private metadirs:

```sh
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TASK_TMP/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TASK_TMP/job-scope-safe" -config scope-safe.cfg JobScope
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TASK_TMP/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TASK_TMP/job-scope-unsafe" -config scope-unsafe-group-proof.cfg JobScope
```

Safe must exit 0; unsafe must violate ScopeCoversEscape (exit 12): root reap
and original-group emptiness leave an escaped scope member, yet close the fd.
This is design review evidence, not a new CI gate or proof of Python refinement.

Author TLC2.19 / Java21.0.13.1 results (2026-12-12): scope-safe.cfg exit 0,
133 generated / 68 distinct states, depth 8; scope-unsafe-group-proof.cfg exit
12 at ScopeCoversEscape, 90 generated / 51 distinct states, depth 6.

## Cancellation across wait generations

`VisitDeadline` extends `VisitJobWait`. Use the pinned TLC recipe above
with this module and a fresh metadir for each configuration. The original
transitions reach a running cancellation via either wait generation,
including Pause, preparation and the interval between binding and launch.
Immediate Held cancellation keeps its original semantics.

After the fence, stale publication and admission actions still use their
original predicates. Generation, consumed waits and node result must stay
fixed. Closing a wait can leave a pending host expectation, including
when both host publications were lost before the fence. Loss of the
expectation leaves the dependency recorded by the close outstanding.
Only matching original evidence discharges it. A closed predecessor cannot retire a newly prepared reservation
or the bound owner. Both job bits and positive original retirement are
required for release, including after expiry. The model collapses time to
before and due, with the successful original observation and decision in
one writer. [SettlementDeadline](../task-lifecycle/README.md#original-settlement)
separates receipt, observation and publication. Weak fairness applies to
clock, writer and eligible release. Jobs and Stop can remain stuck.

TLC 2.19 and OpenJDK 21.0.13.1, 2026-12-31. Counts are generated / distinct.
See `dev_agent/output/TASK-25056/tlc.txt` for the visit runs.
Separate faults allow a borrowed predecessor, ignore a pending host or
trust the absence of a stripped expectation.

| Configuration without .cfg | Exit | States | Result |
| --- | --- | --- | --- |
| visit-deadline-safe | 0 | 2777 / 797 | Complete at depth 21 |
| visit-deadline-borrow | 12 | 1124 / 307 | OriginalOnly, reserved preparation borrows a closed receipt |
| visit-deadline-host | 12 | 704 / 211 | OriginalOnly, release with host recovery still pending |
| visit-deadline-stripped | 12 | 990 / 280 | OriginalOnly, release after losing the expectation before recovery |
| visit-deadline-rotated | 13 | 2700 / 781 | NoRotatedDrain witness, both waits consumed before the fence, Failed persists across release at depth 19 |

The rotated witness negates a reachable transition in the safe model.
The original `VisitJobWait` configurations retained their results.
`visit-safe` exited 0 (579 / 225). The `unsafe-visit-` cases exposed
SIDPairConsistent in double-consume (12, 404 / 142), a closed wait with
both jobs terminal in no-rediscovery (13, 377 / 123), and
WaitIsNotNodeResult in node-result (12, 241 / 97). These checks abstract
the original evidence and scheduler. They cannot establish host custody,
database atomicity or queue reachability.
