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
| ownership.cfg | 0 | 3388 / 2346 | 38 | Exclusive, NoForeignOrStale, Blocked, ParentExclusion, NoDualAuthority, NoLateReply and NoAdoption hold |
| stale-release.cfg | 12 | 377 / 246 | 10 | An unchecked capture admits release over witnessed intent |
| recovery.cfg | 12 | 2775 / 1892 | 27 | Both launches retire and release publishes after a crash |
| residue.cfg | 12 | 71 / 54 | 6 | A crash between publications leaves blocked residue |
| resume-source.cfg | 12 | 1525 / 1024 | 20 | Release succeeds after displaced source 2 refuses |
| resume-release.cfg | 12 | 1913 / 1279 | 22 | Launch 2 claims after displaced release refuses |
| no-parent.cfg | 12 | 50 / 33 | 5 | A rival enters while the obsolete description is held |
| no-final.cfg | 12 | 638 / 426 | 16 | Stale release uses retired epoch 2 despite parent exclusion |
| unpinned.cfg | 12 | 3215 / 1693 | 19 | With both protections removed, launch 2 commits beside release |
| first.cfg | 12 | 284 / 196 | 10 | First creation reaches successful delivery without retry |
| foreign.cfg | 12 | 13 / 12 | 4 | Weak identity permits adoption of a competing creation |
| late-reply.cfg | 12 | 256 / 184 | 10 | Weak identity delivers after final validation and displacement |
| uncertain.cfg | 12 | 1045 / 714 | 17 | Loss after the tail read at retired epoch 2 reaches uncertainty |

The twelve exit-12 controls deliberately violate their named predicates.
`Observe` reads the record under the directory and parent locks. One
`Displace` can occur before final use, retaining the old open description
and copying the current pair to a second inode, including after retirement.
`Contend` records an attempted admission. The stable parent prevents
`EnterSource` and `EnterRelease` while the old operation is live.
`Resume` checks the original witness and compares the old path identity
with the current directory before use. In both resume witnesses the first
launch has retired, a rival tries, the old operation stops, then its rival
wins. With no final check the old release uses its still-matching pair on
directory 1 after replacement by directory 2. With neither check the
replacement first admits release, then suspended launch 2 publishes.

Directory 0 is legacy absence. `First` holds parent exclusion while
publishing the locked staging inode 1 or refusing an independent inode 2.
Only directory 1 can continue that first invocation. `Observe` precedes
the final packaged effect, including a marker write or native command.
`PublishRelease` starts one settlement with the original directory and
epoch. `Advance` separates tail observation, append, sync, final validation
and delivery. A displacement can intervene at each cut. The next use
must settle uncertain (stage 6). The late-reply trace changes the directory
between stages 4 and 5 with PinDirectory disabled. First creation and
settlement are finite abstractions of separate production paths.

Weak fairness of Next allows stuttering at quiescence. This is a bounded
safety and reachability check, with no per-writer progress guarantee.
The final validation and syscall form one step. No malicious root action
inside that step, rollback of a committed pair, native inventory accuracy,
fork supervision or B16 timing is modeled. No formal run is a CI gate.
