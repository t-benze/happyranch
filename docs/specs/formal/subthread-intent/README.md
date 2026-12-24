# Private Sub-thread intent decisions

[Start and reconciliation](../../2026-12-22-subthreads.md#private-start-and-reconciliation)
use one serialized writer in `runtime/infrastructure/subthread_intent.py`.
History is independent of the rows available to that writer. Closure is 1,
a winner is 1 plus the key, and zero means absent. Other answers are denial
(6), proven abort (7), conflict (8) and passive unknown (9). The finite ID
represents a stable, distinct identity. A separate write count detects
re-creation even with the same ID.

| Transition | Implementation boundary |
| --- | --- |
| Init, Queue, Drop | Explicit virgin installation and issuance of deliberate keys and generation-zero reviews. Packets may be delayed, replayed or dropped. Drop preserves pending correlation. |
| Proof, Valid, Resolve | `_owner` and `_decide` check binding before probes. `_capture` proves submitted or opener evidence and `_existing` proves any stored winner. `_neighbors` compares ordered receipt and link indexes. Minimum and maximum abstract strict seeks with anchor 0 and end 5. |
| Process, Commit | `_transaction` serializes revalidation and `_write`. One step models commit including predecessor replacement, receipt, event, first opening and summary. Denial, abort and hits preserve storage. A passive probe never closes a miss. |
| Finish | The current generation, scope, owner, expiry and policy gate release. ReleaseFault injects last-check failure in the safety runs. Offline transport loses the return. Only delivered closure or a winner for this key clears its pending flag. Conflict and unknown cannot settle. |
| Change, ChangeCondition | Revocation at epoch 1 and restoration at 2 invalidate old submissions. An intervening generation change prevents release. |
| Lose, Reopen | Delete physical families including outgoing links. The incoming edge survives. Two reopens can discard volatile work but retain pending keys, delivery and decisions. Retry queues explicit reconciliation. |

`Reopen` requires successful acquisition. The links configuration removes
a whole unit and does not compose loss with reopening. The isolated SQLite
cases cover partial damage, surviving dependencies, local refusal and
fresh commits across usable reopens. With orphaned dependents, a failed
constructor stops before a private step. It cannot advance `Reopen`, deliver
a receipt or clear pending uncertainty.

## What the checks mean

`history`, `writes`, `closures`, `work`, `reserve` and `lost` support assertions.
The writer uses receipt, family and edge. `Intact` uses the independent loss
set and original order to find a missing point or a broken interval on
either side. `Resolution` compares both denial and exact eligible result
with `Expected`, including changed submissions. `OneDecision`,
`ClosedForever`, `InitialWork`, `CurrentApproval`, `AuthorizedRelease` and
`NoParentEffect` check uniqueness, closure, obligations, generation, release
and parent isolation without fairness. `Availability` checks enabled request,
processing and finish actions and the reconciliation answer before transport.

At Process, Observe records the pre-write key, operation, disposition,
neighborhood integrity, generation and proof conditions for assertions
only. ConsistentReply checks every answer and its durable effect before
transport. For example, a valid Start on absence can create a winner
despite obstruction specific to a prior winner. The same obstruction
on replay withholds even conflict. Submitted evidence is mandatory for
every Start, including a closed hit. The deadline applies only to new
work. MayDisclose also checks the live generation and current conditions
independently of the release gate. Under the serialized owner, evidence
stays stable through return unless a final check fails. Finish (including
loss) and Reopen clear the entire volatile context.

Each configuration is a separate finite search. Below and at stand for
healthy bounds. Text, positions and peer pressure are benign for opener
recovery. Both combines full peers with later excess. Count, single and
total represent necessary audit excess. Contradiction and obstruction are
separate from excess. Rights, expiry, submitted and stored proof and
deadline vary independently of the receipt. The model partitions
conditions instead of exploring their full product.

| Config names | Expected result |
| --- | --- |
| equal, distinct | Safety and availability with two actors using the same or different keys, including scope denial and conflict. |
| links, growth, retry | Safety and availability for four ordered points with arbitrary span loss, separate growth axes, and two-key retry with interruption and reopens. |
| progress | Acknowledgment for both pending keys under Spec. |
| stale | Disable generation check alone. Violate CurrentApproval after revocation and restoration. |
| closePath, startPath | Violate Reached by unknown, abort, first commit, lost answer, two reopens and matching retry delivery. |
| restore, pending | Violate Recovered after temporary obstruction and restoration, or OtherPending when only the second key settles. |
| bridge | Without incoming-edge validation, lose closure 2 between 1 and 4, insert 3, then admit late Start 2. Violate Bridge. |
| cap, latest, noRetry | Each violates Availability independently. The late config violates LateWin when latest-only closure fails before a valid short Start. |
| capProgress, latestProgress, noRetryProgress, otherOnlyProgress | Each violates Acknowledgment with the corresponding defect, including missing scheduling and withholding delivery for key one. |
| count, single, total | Each violates StrongL4 under permanent audit exhaustion with an existing winner and closure. Restoration cannot supply missing proof. |

`Spec` allows stuttering. Strong fairness schedules each pending key when
idle recurs. Weak fairness processes queued requests and finishes replies.
`Stable` requires eventually continuous restoration of authority,
in-budget necessary evidence, joint writer, time and storage opportunity
and reliable transport, even with peer and tail growth. No fairness is
placed on a successful result. The stronger property keeps access and
transport but drops eventual audit availability. The negative scheduling
check is paired with enabledness so disabled retry cannot pass vacuously.

## Reproduction

Use [Java 21 and the pinned v1.7.4 jar](../task-lifecycle/README.md).
Verify the guard at the worktree root before and after each command.
From this directory use a fresh external state path per configuration.

```sh
/usr/bin/java -cp "$TASK_TMP/tla2tools.jar" tla2sany.SANY Intent.tla
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TASK_TMP/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TASK_TMP/states-$name" -config "$name.cfg" Intent
```

Require exit 0 and an empty queue for positives. Inspect the named
invariant trace on exit 12 or temporal cycle on exit 13 for each
negative. Parser or successor errors are failed checks. Counts and
traces belong to the exact author verification record.

The SQLite fixture separately checks scope bytes, membership, stamps,
actual bounds, writer overlap, rollback and disposal. The model assumes
serialized decisions and truthful authority. It excludes coordinated
replacement, old writers, whole-image rollback, installation, grants,
later turns and product exposure.
