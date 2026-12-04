# Upload custody safety model

Status: bounded protocol model for the approved [large attachment
contract](../../2026-12-04-large-thread-attachments.md). The P4 implementation is
incomplete. This model is not evidence of working filesystem recovery or HTTP.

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
crash, pins are cleared only by fenced reconciliation; committed references win.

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
