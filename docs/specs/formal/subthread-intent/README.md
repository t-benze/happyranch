# Private Sub-thread intent decisions

This finite safety model abstracts the disposable writer in
`runtime/infrastructure/subthread_intent.py`. Two actors hold identical
reviews at generation zero. They submit one shared key in `equal.cfg`
and distinct keys in `distinct.cfg`. Scheduling can delay either packet
indefinitely. All keys belong to parent A under one target, org and
Founder. The two submissions agree on question, audience and evidence.
A caller with rights only for B also attempts to inspect each key.

| Action | Implementation and abstraction |
| --- | --- |
| Init | Explicit initialize on a known fresh scratch database. |
| Start | IntentStore.start and _decide under the owner, then _transaction, _existing and _write. Each newly committed Start increments starts, owed and summary once. A repeated delivery reads the original disposition. |
| Close | reconcile with independent current permission can precede a delayed Start. Only the absent branch writes a closure. Return loss leaves the same decision. |
| Resolve | The common guard in _decide checks the key binding before _range_keys and _existing. Only an authorized, intact miss permits a new disposition. |
| Passive | lookup leaves durable state unchanged. B sees a uniform refusal. A can observe a genuine miss. |
| LoseRows | Delete every keyed row for one committed decision. Stored now reports absence, but Occupied still witnesses the commit. Neither Start nor Close can treat this as fresh. |
| Rollback | Proven rollback in _transaction preserves both the reviewed submission and the durable state. |
| Finish | A submission can disappear before arrival or lose its response after commit. Delivery requires current authority. The model separates receipt delivery from durability. |
| Change | The supplied owner removes access, then restores it with a new generation. Review equality in _decide gates the original request. |
| Reopen | Two successive reopens retain the committed store. Delayed requests can still arrive. |

The invariants check unique durable outcomes, absorbing closure, initial
work bounds, current approval, authorized release and an unchanged parent.
No fairness or progress claim is made. The model assumes serialized
writers, truthful revocation evidence and survival of independent
occupancy evidence. The logical decision and counters record past commits
even after loss. Occupied abstracts a matching range digest to one bit per
key. Resolution checks genuine absence, refusal after loss and uniform
cross-parent refusal. The model permits unrelated keys to remain usable.
SQLite checks a bounded range, so damage can also block a neighboring key.

Scope encoding, complete membership timestamps, content checks, capacity,
writer exclusion, rollback and actual storage behavior require separate
fixture evidence. The model omits coordinated loss of provenance, consumer
behavior, older writers, whole-store rollback, scheduling and later turns.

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

With the pinned tools and options above, all seven invariants were enabled.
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
| equal | 43675 | 5103 | 12 | 0 | 0 |
| distinct | 52069 | 6255 | 12 | 0 | 0 |
| stale | 1407 | 380 | 4 | 286 | 12 |

Only CheckGeneration differs between equal and stale. TLC violated
CurrentApproval after Init (review at epoch 0), Change (revoked at 1),
Change (restored at 2), Start (first key started at 2, stale true).
Both intact searches exhausted the queue. These are finite safety results.
Claims, grants, Stop, callbacks, clearance and later work are outside
the model.
