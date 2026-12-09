# Upload custody safety model

Status: bounded protocol model for the approved [large attachment
contract](../../2026-12-04-large-thread-attachments.md). The P4 implementation is
implemented through A3b in the synchronous domain service, with B1 daemon
lifecycle wiring. B2/B3 HTTP/connector and P5 publication remain separate. This model is not executable
filesystem, caller-fence, crash-test or HTTP evidence.

One operation has two chunks, one reservation, one possible attachment, and at
most one crash. Check/clean-manifest COMMIT, exclusive create, inode receipt,
chunk verification/write, fsync, rename and Ready COMMIT are separate actions.
Cancel and expiry race the active worker; they cannot clear it. Drain means an
observed worker finish. A crash preserves that uncertainty until Recover, whose
precondition abstracts **positive exclusive daemon/org fence acquisition**.
It does not establish that the production caller acquired those fences.

`unreceipted` models a create-intent/file without a committed inode receipt.
It is never owned merely by name. `LoseIdentity` abstracts replacement,
hardlinks, symlinks, missing reference queries or uncertain custody. Both become
held, with their reservation intact. Reference/pin/Bind abstract the P5
transaction boundary; this model neither implements nor qualifies P5. After a
crash, A3a leaves pins untouched for A3b/P5 settlement; committed references win.

The six invariants cover unchecked stored bytes, deletion of bound/uncertain
objects, release once and only after absence, at most one attachment, preservation
of a bound file, and no file creation before whole-file admission. Deletion and
release audit booleans record the actual old-state predicate, including an
unreceipted inode; checking a state label alone would hide unsafe effects.

`current.cfg` is the safe protocol. The three negative configs independently
introduce an unchecked write, cleanup without full ownership/reference proof,
and release while an inode remains. They must produce invariant counterexamples.

Use the existing pinned [TLC venue](../task-lifecycle/README.md#run-tlc), keeping
the jar and state directories in task scratch:

```sh
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TASK_TMP/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TASK_TMP/thread-files-current" -config current.cfg UploadCustody
```

Substitute each negative config and a distinct metadir. No CI gate or dependency
is added. Author evidence (2026-12-05 Asia/Shanghai), TLC 2.19 / Java 21.0.13.1,
official v1.7.4 jar SHA-256
`936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88`:

| Config | Exit | Result |
| --- | --- | --- |
| current | 0 | 1,092 generated, 590 distinct, depth 21, queue empty; all six invariants held |
| unchecked-write | 12 | `NoUncheckedByteStored` violated at depth 9 |
| uncertain-delete | 12 | `NoBoundOrUncertainFileDeleted` violated at depth 7 |
| early-release | 12 | `ReservationReleasedOnceAfterAbsence` violated at depth 8 |

Actual commands, stream hashes and logs are in dev_agent
`output/TASK-20569/tlc-results.json` and `tlc-*.log`, retrievable with task recall.
The first uncertain-delete run exited 75 because an unparenthesized disjunction
left an action variable unspecified; both audit assignments were parenthesized,
then all four configs were rerun. That initial failure is retained in task output.

This finite model abstracts hash/secret correctness, real disk identities,
deadlines (Expire is nondeterministic), capacity arithmetic, batching, multiple
orgs, transport framing, OS worker retirement and liveness. A1 separately checks
capacity arithmetic, inventory, two-org contention and reservation death/reopen
through the standalone capacity script. The model does not prove those checks.
A2/A3 own the remaining lifecycle implementation and real-process custody evidence;
the executable foundations also own strict models, RAM-only whole-file admission
and the additive schema.

A3a updates Recover to preserve send pins and cancelling outcomes, and to recover
prepared Ready even when the upload owner's authority ended. ReconcileHeld
abstracts the later positive full identity/hash/reference proof that permits
cleanup; it never infers ownership from a generated name. The interrupted-write
cleanup exception refines `receipt` plus verified stored chunks, and absent
cancelling release refines the existing Delete/Release split. Hash offsets,
64 KiB/time batching, metadata details, and repeated concrete kills remain
outside this finite model. The standalone recovery script exercises those
concrete boundaries. Author TLC results for this revision are recorded with
TASK-20609. TLC 2.19 / the same pinned jar and Java venue: current exit 0,
1,175 generated / 616 distinct states, depth 21, queue empty, all six invariants
held. Unchecked-write, uncertain-delete and early-release each exit 12 with
their intended invariant counterexample. Logs and exact commands are in
`output/TASK-20609/tlc-results.json` and `tlc-*.log` (task recall).

Round 2 (TASK-20614) adds the durable abstract `cleanupIntent` bit and
`CleanupUncertain` after deletion: a held row with a cleanup marker can reconcile
an absent file, while an unmarked missing inode cannot. This corrects the old
ReconcileHeld restriction to present owned/renamed files. Terminal-intent
ctime reconciliation refines the existing receipt predicate; surviving-parent
fsync, mtime and repeated SIGKILL remain concrete script obligations. The model
contains one process crash and no host/filesystem crash; its absence predicate
abstracts the successful durability proof and does not establish fsync ordering.
TLC rerun: current exit 0, 1,779 generated / 884 distinct, depth 21, queue empty,
all six invariants held; the three negative configs each exit 12 with the intended
counterexample. Initial four exit-75 runs exposed an unparenthesized disjunction
in the new assignment; that was corrected and every config rerun. Exact commands
and original failures are retained in `output/TASK-20614/tlc-results.json` and
`tlc-initial-incomplete-results.json`.

A3b (TASK-20618) adds explicit MoveForSend, ReturnForUnpin, ProveReturn and
Unpin. The new `returnStep` abstracts the Ready path, moved destination,
returned-but-unproven ctime and refreshed full proof. Unpin can run after
session authority ends or process death but cannot clear a moved/unproven pin.
Bind requires the moved location. The concrete service rechecks the frozen
stat/revision in the caller transaction; the out-of-transaction SHA, uid/mode,
single-link, SQL projection and lock-order details remain script obligations.
Two added invariants require unpinned Ready at Ready and bound at destination.
`unproven-unpin.cfg` independently removes the return/proof guard.

TLC 2.19 / the same pinned jar and Java venue: current exit 0, 1,853 generated /
920 distinct, depth 22, queue empty, all eight invariants held. Existing three
negative configs exit 12 with their intended invariants (depths 9, 7 and 8);
unproven-unpin exit 12 violates `UnpinnedAtReady` at depth 18. Exact argv, exits
and stream hashes: `dev_agent/output/TASK-20618/tlc-results.json` and `tlc-*.log`
(task recall). No host/power-loss or unconditional liveness claim follows.


B1 adds `DaemonLifecycle.tla`, a separate finite close/admission/recovery model.
Five worker kinds abstract body, hash, recovery, inventory and tick custody.
Removal refusal keeps admission open; Stop fences new work; Finish drains an
existing worker; Close requires drain and returns slots before DB retirement.
Recovery requires the original proof (abstracted as an immutable bit).
`daemon-lifecycle.cfg` checks native DB custody, closed-slot return and proven
recovery. Each of `daemon-close-before-drain.cfg`, `daemon-slot-leak.cfg`, and
`daemon-invent-proof.cfg` removes its corresponding guard and must produce a
counterexample. Use the same pinned TLC recipe with module `DaemonLifecycle`.
This does not model Python scheduling, descriptors/lock acquisition, timers,
two-org fairness, hash budgets, repeated attachments or filesystem durability;
the standalone lifecycle script owns those concrete observations. No
unconditional liveness or production/service-manager claim follows.

B1 author TLC 2.19 / Java 21.0.13.1 (2026-12-05 Asia/Shanghai):
`daemon-lifecycle` exit 0, 1,861 generated / 390 distinct, depth 10, queue empty;
all three invariants held. The three negative configs each exit 12 with their
intended native-DB, slot-return and proof counterexamples (depths 4, 3 and 3).
Exact commands/exits and stream hashes are in
`dev_agent/output/TASK-20628/tlc-results.json` (task recall). An initial invocation
from the wrong directory exited 255 with no model loaded; it is not a pass.


## P5-A send/bind model

`SendBind.tla` models one immutable actor/send ID, two Ready inputs, live
RAM-only payload selection, the pre-admission terminal replay clarification,
admitted digest comparison, durable intents, partial renames, atomic message/
refs/bound/receipt publication, crashes and failed/held recovery. Live guards
prevent a crashed scan or intent from automatically publishing. Matching-control
terminal pre-admission replay stutters for either authored payload; different
controls or admitted/live payloads add a conflict. Terminal states cannot Begin
again. The two-file finite instance covers partial publication; the concrete
standalone script additionally uses five files.

Run with the pinned jar above, separate task-scratch metadirs:

```sh
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TASK_TMP/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TASK_TMP/send-bind" -config send-bind.cfg SendBind
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TASK_TMP/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TASK_TMP/send-bind-negative" -config send-bind-unsafe.cfg SendBind
```

Author evidence, TASK-20691 (2026-12-05 Asia/Shanghai), existing TLC 2.19 /
Java 21.0.13.1 and jar SHA-256
`936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88`:

| Selection | Exit | Evidence |
| --- | --- | --- |
| send-bind | 0 | 1,403 generated / 265 distinct, queue empty, depth 10; six invariants held |
| send-bind-unsafe | 12 (expected) | AtomicPublication counterexample at depth 4; message and one bound file appear without the atomic receipt |

Authenticated durable job `JOB-11110` reran this unchanged model at
`0e7d99dedba330bba292050e70cc5962cd680e03`. Exact commands, exits and stream
hashes are in dev_agent `output/TASK-20691/tlc-results.json` (task recall).

This is a finite ordering abstraction, not a proof of SHA collision resistance,
SQL/OS implementations, directory identity races, clock fairness or power-loss
fsync durability. Concrete SIGKILL/reopen checks cover intent, partial rename,
before message COMMIT and after COMMIT windows. Unpin hash cursors refine the
recovery action without changing its publication or failure states.
