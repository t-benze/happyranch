# Scoped admission causes and eligible FIFO

D2 design approved with EM amendments (TASK-20951), implemented in TASK-20959;
original design TASK-20954 / root TASK-20948, THR-416.
See the [design note](../../2026-12-08-scoped-admission-causes.md).
This finite model accompanies the implementation and checks the design under the
[coding practice rules](../../../agent-guides/contracts/coding-practice-rules.md);
it adds no CI gate or runtime policy.

## Source correspondence

Source baseline: `67a7434b2ebd17bbebd1313ddf44f31bf84a049a`.
The right column distinguishes shipping mechanisms from proposed extensions.

| Model | Existing source / proposed refinement |
| --- | --- |
| `Requests`, `Org`, `Agent`, `Owner`, `Covers` | `host_supervisor.py:AdmissionRequest`; proposed tagged host/org/agent/logical-session coverage. Four logical requests, three org/agent pairs, two orgs; `ax1` and `ax2` share one agent. |
| `live`, `gen`, `scope`, `Raise` | `ResidueAccountant._cleanup_causes`, `note_measurement_failure`; proposed immutable scope per cause. First raise can have complete agent attribution; replacement uncertainty is host scoped. Two independently owned causes, generations 1 and 2. |
| `alive`, `Gone`, `ObserveGone`, `proof` | `HostCleanupRecovery._inspect/_remember`, `CleanupObservation.quiescent`, complete remembered-process checks. Proposed narrowing requires current-generation death proof; old proof deliberately survives a new raise to test stale evidence. |
| `Narrow`, `Widen` | Proposed scope compare-update against original cause and native identity revision. Model generation abstracts the identity revision as well; Python must compare both distinct revisions explicitly. |
| `clearToken`, `CompareClear`, `GenerationSafe` | `ResidueAccountant.handle_successful_reprobe`, `HostCleanupRecovery.returned` captured bind generation (#2047/PR #2048). Capture proof at generation 1, raise generation 2, then attempt the stale clear. |
| `queue`, `First`, `Grant`, `EligibleFIFO` | Proposed `AdmissionController.acquire`: skip blocked tickets, choose first eligible, remove only that ticket and atomically install ownership. Initial head `ax1` permits a concrete head-of-line witness. |
| `active`, `Cap`, `Release` | Existing admission cap/lease registry and exactly-once release abstraction. Cap is 2. A released request stays `served`; no duplicate grant. |
| `Cancel`, `Shutdown` | Existing queued cancellation and shutdown refusal, abstracted as atomic exclusion/removal. No future grants after shutdown. |
| grant history flags | Atomic-grant snapshots of coverage, host blockers and eligible order. A later cause does not retroactively invalidate a lease already granted. |

The scope levels form a per-owner chain: 0=session, 1=agent, 2=org, 3=host.
An unrelated owner's scope is never a legal narrowing target. Initial agent
raise assumes complete attribution (not merely an owner label). A live cause
means an outstanding admission obligation; its process may already be gone
while publication still waits. Conversely a later generation can have a living
process and a stale earlier proof/token. This is intentional.

## Checked contracts and fairness

* `TypeOK`: typed state, queue uniqueness, no served/cancelled queued request,
  no served/cancelled overlap, active ownership is a subset of served.
* `WithinCap`: active ownership never exceeds two.
* `NoCoveredGrant`: no candidate covered by any live cause grants at that
  transition. It deliberately does not forbid raising a cause after a grant.
* `HostBlocksAll`: any host cause leaves zero eligible candidates and no grant
  occurs while a host cause exists.
* `ProofBeforeNarrow`: every narrowing used current-generation complete death
  proof; a possibly alive process or stale proof rejects narrowing.
* `GenerationSafe`: no stale compare-clear removes a newer cause.
* `EligibleFIFO`: every granted request was the oldest eligible ticket.
* `NoStarvation`: for each initially queued request, if it eventually remains
  continuously unblocked, the controller remains running, and it is never
  cancelled, it eventually grants. The model weakly fairly schedules `Grant`
  and each active request's `Release`. New arrivals would append after every
  retained ticket; the finite predecessor argument extends to them provided
  enqueue/scan scheduling itself is fair and scans finish. Infinite intermittent
  eligibility, permanent capacity retention and permanent causes have no
  completion promise. Cause clearing, process exit and proof actions receive
  **no** fairness assumption: uncertainty may remain indefinitely.

The liveness claim has a deliberate negative control: strict head-only admission
can stutter forever behind one scoped blocked request while another is eligible,
even under the same grant/release weak fairness.

## Run TLC

Use the pinned official TLC 2.19 / v1.7.4 jar and `/usr/bin/java` from the
[existing recipe](../task-lifecycle/README.md#run-tlc). Jar SHA-256:
`936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88`.
Keep the jar, state directories and full logs in task scratch outside the repo.
From this directory, set `TASK_TMP` to the absolute task scratch directory:

```sh
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TASK_TMP/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TASK_TMP/states-current" -config current.cfg ScopedAdmission
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TASK_TMP/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TASK_TMP/states-unsafe-narrow" -config unsafe-narrow.cfg ScopedAdmission
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TASK_TMP/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TASK_TMP/states-unsafe-clear" -config unsafe-clear.cfg ScopedAdmission
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TASK_TMP/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TASK_TMP/states-unsafe-head" -config unsafe-head.cfg ScopedAdmission
```

Author results (OpenJDK 21.0.13.1, single worker, seed 1, fp 0):

| Config | Exit | Generated / distinct | Result |
| --- | --- | --- | --- |
| `current.cfg` | 0 | 1,540,527 / 194,259 | All invariants and conditional liveness; graph depth 23, 22 seconds. |
| `unsafe-narrow.cfg` | 12 | 76 / 51 | `ProofBeforeNarrow`, depth 3: an attributed agent cause narrows to session while its process is alive and no proof exists. |
| `unsafe-clear.cfg` | 12 | 6,843 / 2,070 | `GenerationSafe`, depth 6: proof/token 1, new live generation 2, stale clear removes it. |
| `unsafe-head.cfg` | 13 | 178,131 / 30,643 | Conditional liveness counterexample, strict head-only queue stutters with unrelated eligible requests. This config uses one generation; others use two. |

Task evidence: `dev_agent/output/TASK-20954/tlc-manifest.json`,
`tlc-current.txt`, `counterexample-narrow.txt`, `counterexample-clear.txt` and
`counterexample-head.txt`. These contain small excerpts and full-stream hashes,
not TLC state stores. Initial model-authoring failures are retained separately
in that manifest; they are not claimed as intended regression proof.

## Four authoring answers and limits

The four configurations share the model's externally stated grant/scope,
generation and eventual-admission contracts. Credible regressions are (a)
narrowing using owner labels without fresh native proof, (b) deleting the
generation check on an asynchronous clear, and (c) retaining head-only queue
selection. Each unsafe config changes just that guard in the **model**, fails
the intended invariant/property, and the unchanged safe config passes. There
is no production mutation/restoration or claim of product RED/GREEN here.

The nearest keeper, [HostCleanup](../host-cleanup/README.md), models durable
recovery/publication/retirement and FIFO but not per-candidate scope, narrowing,
or eligible skipping. This model adds those distinct risks without replacing
that keeper. No test-only production seam, dependency or runtime flag is added.
The former Python unit suite is retired and is not a test venue.

This is a finite design model, not Python refinement. Native containment,
survivor co-ownership, operator acknowledgement evidence, disk/DB durability,
original-producer row matching, sample-cause linkage, lock order/deadlines,
independent record-versus-cause revision checks, arbitrary policies/populations,
restart and health redaction are not proved. Cancellation and shutdown remove
queued requests atomically; actual wake/removal races need production evidence.
The queue is finite with one admission per request; retries/new arrivals and
wall-clock aging are covered by the design argument and later implementation
tests, not this state space. A proof value abstracts exhaustive fresh checks;
the model cannot certify that a native observer supplied them. It does explore
stale proof across a replacement raise, direct agent attribution, all four
scope levels, multiple simultaneous independent causes, cancellation, shutdown,
cap pressure, and later cause raises after a lease already exists.

TLC is review evidence only. Runtime scenario tests, Part A restart-on-copy QA,
independent review/QA and exact-head required lint/static checks remain open.

EM amendment 1 (TASK-20951): the global `survivor_threshold_exceeded` guard remains host-wide with its existing total-count threshold. The model's host cause represents that guard; owner-specific survivor coverage never scopes the host leak budget. No transition or model configuration changed in TASK-20959.

TASK-21007 corrects startup capture classification: current-startup roots must
equal the union of loaded and explicitly held orgs before the host inventory
token compare-clears. A known failed org keeps its existing org-admission fence;
its missing publisher does not imply unknown host ownership. Unaccounted roots
or owners and uncertain attachment swaps retain the host token. Native cleanup
discovery and identity uncertainty remain independent host causes, even for a
known held org. This changes no model transition, scope lattice, narrowing proof
or generation rule. The finite model does not prove startup inventory capture;
the production regression covers a held org plus a stale mismatched native
observation, actual unrelated leases and unknown-host negative controls.
