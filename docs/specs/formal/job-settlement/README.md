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
