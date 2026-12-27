# T1 · Linux source launch and loss

Two attempts can use one loopback port. Zero denotes absence, 1 and 2
identify process generations and 3 records a stale write. The model tracks
one outstanding connection at a time, including a suspended writer.
`Arm` captures the authenticated issuer and one challenge. `Boot` abstracts
the ordinary lock winner and post-ASGI signal. `Consume` is the one-shot
peer and evidence check in `source_proof.Arm.verify`. `Resolve`, `Confirm`
and `Write` cover the health socket and each subsequent forwarder open.
`Health` models a compatible response followed by current proof.
Eligibility ends before any admin action in this slice.

`Loss` covers expiry, cancel, channel or bus loss, exec, death and proof
mismatch. A replacement can already be listening. `Close` models disposal
of the attempt and in-flight dial. Weak fairness assumes the owner observes
loss and settles those bounded operations. There is no fairness assumption
that a launch succeeds. File checks, kernel observations, probe parsing and
deadlines are abstract predicates exercised separately. Activation, grants,
stream drain and effect retirement require later model extensions.

Use the [pinned TLC 2.19 recipe](../task-lifecycle/README.md#run-tlc) here,
with a fresh scratch metadir per config and the verified jar in TASK_TMP.

```sh
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TASK_TMP/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TASK_TMP/states-launch" -config launch.cfg SourceHome
```

Author run with Java 21.0.13.1, TLC revision 5a47802

| Config | Exit | Generated / distinct | Depth | Result |
| --- | ---: | ---: | ---: | --- |
| launch.cfg | 0 | 99 / 49 | 13 | No stale write, late eligibility or replay. Fenced attempts eventually close. |
| stale.cfg | 12 | 37 / 25 | 8 | Expected NoStaleWrite counterexample when a cached proof permits reopen. |
| witness.cfg | 12 | 72 / 40 | 11 | Negated reachability witness fails. A fresh second launch can qualify. |

Stale trace starts with Arm 1 → Boot → Consume → Resolve → Confirm.
Loss replaces listener 1 with 2. Write with proof 1 violates NoStaleWrite.
The witness instead loses Arm 1, closes, then arms and verifies 2 through
health. These deliberate counterexamples are separate from the safety run.

## T1 ownership extension

`SourceOwnership` starts at the live verified operation boundary after
`SourceHome.Health` and the future independent consent check. Each of two
launches has a distinct operation. Lock 3 is the packaged writer. A capture
may wait across claim and abandonment. Even states are free, odd states are
intent and the witness must agree. Prepare and rename expose both loss
windows. Crash releases the lock without repairing anything. A blocked
inconsistent state must admit no transition. The release flag represents
any first persistent packaged effect including a retained Off provision.
No post-provision source effect or automatic retirement is modeled.

Use the pinned command above with `SourceOwnership`, a fresh metadir and
each config. Java 21.0.13.1, TLC 2.19 revision 5a47802, one worker, seed 1,
fingerprint polynomial 0.

| Config | Exit | Generated / distinct | Depth | Result |
| --- | ---: | ---: | ---: | --- |
| ownership.cfg | 0 | 1095 / 600 | 26 | Exclusive, NoForeignOrStale and Blocked hold |
| stale-release.cfg | 12 | 117 / 72 | 7 | An unchecked capture admits a stale release after loss |
| recovery.cfg | 12 | 1020 / 568 | 22 | Both launches retire and release publishes after a crash |
| residue.cfg | 12 | 33 / 27 | 5 | A crash between publications leaves blocked residue |
| unpinned.cfg | 12 | 113 / 76 | 7 | A stale source writer commits a witnessed intent beside release |
| resume-source.cfg | 12 | 122 / 76 | 7 | Source resumes after release wins and leaves release alone |
| resume-release.cfg | 12 | 214 / 127 | 9 | Release resumes after source wins and leaves the pair alone |

`Displace` replaces the directory once before the first source witness or
packaged effect. The old descriptor stays locked. A rival can take the new
lock while the stale writer is suspended. `Resume` records the old writer
returning (4 for source, 5 for release). With pinning, it cannot change
ownership. `Blocked` excludes ordinary transitions on interrupted residue
even when an old descriptor can still be discarded. The six exit-12 runs
are intentional counterexamples, including the two negated reachability
checks for displacement. The model abstracts the check and its effect as
one step. It does not cover malicious root interference inside a syscall,
rollback of a committed pair, native inventory accuracy, or supervision.
No formal run is a CI gate.
