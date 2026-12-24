# Private Sub-thread intent decisions

This finite safety model abstracts the disposable writer in
`runtime/infrastructure/subthread_intent.py`. Two actors hold identical
reviews at generation zero. They submit one shared key in `equal.cfg`
and distinct keys in `distinct.cfg`. Scheduling can delay either packet
indefinitely. A key is scoped to one target, org and Founder. All modeled
parents, questions, audiences and evidence agree.

| Action | Implementation and abstraction |
| --- | --- |
| Init | Explicit initialize on a known fresh scratch database. |
| Start | IntentStore.start and _decide under the owner, then _transaction, _existing and _write. Each newly committed Start increments starts, owed and summary once. A repeated delivery reads the original disposition. |
| Close | reconcile with independent current permission can precede a delayed Start. Only the absent branch writes a closure. Return loss leaves the same decision. |
| Passive | lookup leaves durable state unchanged, including when no decision exists. |
| Rollback | Proven rollback in _transaction preserves both the reviewed submission and the durable state. |
| Finish | A submission can disappear before arrival or lose its response after commit. Delivery requires current authority. The model separates receipt delivery from durability. |
| Change | The supplied owner removes access, then restores it with a new generation. Review equality in _decide gates the original request. |
| Reopen | Two successive reopens retain the committed store. Delayed requests can still arrive. |

The invariants check unique durable outcomes, absorbing closure, initial
work bounds, current approval, authorized release and an unchanged parent.
No fairness or progress claim is made. The model assumes serialized
writers, immutable decision history, truthful revocation evidence and
durable commit. It omits SQLite details, consumer behavior, older writers,
whole-store rollback, scheduling and all subsequent turns.

Use the [pinned tools](../task-lifecycle/README.md) and a fresh external
state directory per run. Substitute each of equal, distinct and stale for
`name`.

```sh
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TASK_TMP/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TASK_TMP/states-$name" -config "$name.cfg" Intent
```

The stale configuration disables the generation check. It must produce
a CurrentApproval counterexample after removal and restoration. An
incomplete successor or any other model error leaves that check unverified.

## Author check

With the pinned tools and options above, all six invariants were enabled.
The observation records the last outcome, including a lost Close response.
It grants no authority and cannot deliver a packet. The Start step models
the commit boundary. Finish is the optional delivery of its result.
A revocation between those steps prevents delivery. Close models decision
and optional delivery under a single fresh owner. OneDecision checks that
the counted writes agree with the durable decision. ClosedForever relies
on the monotonic close count. InitialWork checks the first opening and
reserved summary. CurrentApproval observes the actual epoch independently
of the admission switch. AuthorizedRelease and NoParentEffect check
disclosure and parent writes at this boundary.

| Config | Generated | Distinct | Depth | Queued at exit | Exit |
| --- | ---: | ---: | ---: | ---: | ---: |
| equal | 11707 | 1521 | 10 | 0 | 0 |
| distinct | 12811 | 1710 | 10 | 0 | 0 |
| stale | 988 | 272 | 4 | 193 | 12 |

Only CheckGeneration differs between equal and stale. TLC violated
CurrentApproval after Init (review at epoch 0), Change (revoked at 1),
Change (restored at 2), Start (first key started at 2, stale true).
Both intact searches exhausted the queue. These are finite safety results.
Claims, grants, Stop, callbacks, clearance and later work are outside
the model.
