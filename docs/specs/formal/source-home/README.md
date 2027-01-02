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
| ownership.cfg | 0 | 13729 / 10206 | 51 | All exclusion, publication, ownership and terminal safety predicates hold |
| first.cfg | 12 | 3395 / 2372 | 21 | First creation reaches the invite attempt without retry |
| foreign.cfg | 12 | 49 / 36 | 6 | Weak identity permits adoption of a competing creation |
| foreign-open.cfg | 12 | 76 / 56 | 7 | A displaced name is opened and published as if created here |
| foreign-sync.cfg | 12 | 77 / 57 | 7 | The synced inode is displaced before rename and a foreign inode moves |
| child-adoption.cfg | 12 | 2379 / 1698 | 19 | Weak child checks use directory 2 for admission on directory 1 at epoch 2 |
| child-refusal.cfg | 12 | 2813 / 1956 | 19 | The same switch at epoch 2 stops before the first holder write |
| recovery.cfg | 12 | 10038 / 7144 | 31 | Both launches retire and release publishes after a crash |
| residue.cfg | 12 | 62 / 49 | 6 | A crash between publications leaves blocked residue |
| resume-source.cfg | 12 | 5583 / 3906 | 24 | Release succeeds after displaced source 2 refuses |
| resume-release.cfg | 12 | 4331 / 3045 | 22 | Launch 2 claims after displaced release refuses |
| no-parent.cfg | 12 | 46 / 30 | 5 | A rival enters while the obsolete description is held |
| stale-release.cfg | 12 | 1336 / 865 | 14 | An unchecked capture admits release over witnessed intent |
| unpinned.cfg | 12 | 10330 / 5854 | 21 | With both protections removed, launch 2 commits beside release |
| no-final.cfg | 12 | 1414 / 986 | 16 | Stale release uses retired epoch 2 despite parent exclusion |
| late-reply.cfg | 12 | 2241 / 1590 | 19 | Weak identity allows success with a different owner |
| final-delivery.cfg | 12 | 2267 / 1611 | 19 | Weak identity allows delivery after displacement between validation and construction |
| uncertain.cfg | 12 | 5472 / 3830 | 24 | Loss after the tail read at retired epoch 2 reaches uncertainty |
| issuer-lock.cfg | 12 | 420 / 280 | 11 | Weak owner check creates a lock after lineage loss |
| issuer-publish.cfg | 12 | 705 / 484 | 13 | Weak owner check publishes after pending sync and displacement |
| issuer-refusal.cfg | 12 | 809 / 552 | 13 | The original admission blocks that publication |
| constructed.cfg | 12 | 2263 / 1607 | 19 | Weak owner check sends after construction and displacement |
| expired.cfg | 12 | 2890 / 2062 | 19 | Ignoring the original deadline permits an expired send with unchanged owner |
| deadline-refusal.cfg | 12 | 2313 / 1599 | 18 | The same timeout with checks intact withholds delivery |
| caller-loss.cfg | 12 | 2684 / 1859 | 19 | Blocking the callback permits an invite attempt after observed loss |
| caller-refusal.cfg | 12 | 2684 / 1859 | 19 | The same loss with the check active leads to a closed error under valid custody |
| failed-attempt.cfg | 12 | 3104 / 2163 | 20 | Loss after commitment and transport failure retain exactly one attempt |

The 26 exit-12 controls deliberately violate their named predicates.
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

Directory 0 is legacy absence. Under parent exclusion, `Stage` separates
creation from opening, locking and syncing. A substitution can precede the
open or follow sync. `First` compares the source again and models the
separate final-destination race. Only inode 1 can continue that invocation.

`Admit` records the tuple and releases both locks at stage 7. A claimant
can intervene before `EnterRelease` reacquires them. `ChildUse` compares
the independently locked directory at the first holder write (8).
`PublishRelease` checks the producer against the same admission. The packaged path now
continues through an issuer transaction. Stages 9, 10 and 11 separate
return from lineage, lock acquisition and journal read, and pending sync.
Each transition checks the original tuple, including publication from 11.
These stages abstract the shared write boundaries in issue and recovery.

`Advance` then covers tail observation (1), append (2), sync (3), validation
(4), message construction (12) and a successful final UID check (13).
At 13, the original owner check is still outstanding. A matching
`CallerLoss` can occur here or after the worker commits the attempt (5).
Only caller-loss.cfg hides that loss from the decision. With checks on,
earlier loss commits one closed error (6). Later loss cannot undo the
attempt. `TransportFailure` ends at 14 without another reply. The reply
count covers the decision at stage 13, including its closed error path.
`Displace` or `ReplaceDuringSettlement` can preserve the pair while changing
the directory. `Expire` permanently exhausts the original budget at any
outstanding stage. Only expired.cfg overrides `CheckDeadline`. Loss before
the next effect leads to refusal or uncertainty (6). The child controls
compare identical retired generation 2 with and without the directory
check. Recording the stage of loss distinguishes displacement after
construction from earlier validation failure or timeout.

Weak fairness of Next allows stuttering at quiescence. This is a bounded
safety and reachability check, with no per-writer progress guarantee.
The final owner result and attempt decision form one step. The model
does not prove receipt, exclude malicious root action inside that step,
or cover rollback of a committed pair, native inventory accuracy, fork
supervision or B16 timing. No formal run is a CI gate.

## T1 private inert provisioning

`SourceProvision` starts at a witnessed claim. Launches 1 and 2 share the
port and have distinct operations and generations. A capture may outlive
abandonment and packaged or source takeover. The lock represents both
exclusive descriptions from `SourceOwnership`. Each of eight publications
can stop with an exclusive pending name or after rename. Record and witness
advance separately from intent to staging, then to staged after the four
files. `Current` requires the same live authorized operation and intact paths,
account, token and inventory. Loss or drift can interleave with a suspended
writer. A new reader must recapture and recheck the complete pair.

With weak fairness for refusal when a suspended writer can settle, a writer
that lost proof releases the locks. No progress assumption forces completion
or permits repair. File identity, native observation, fsync and contents are
abstracted. See `scripts/test_source_provision.py` for the separate Linux
fault cases. This model ends at checked readback, before activation or Off.

Use the pinned command above with module `SourceProvision`, each config
below and a fresh scratch metadir per run. OpenJDK 21.0.13.1, TLC 2.19
revision 5a47802, one worker, seed 1 and fingerprint polynomial 0.

| Config | Exit | Generated / distinct | Depth | Result |
| --- | ---: | ---: | ---: | --- |
| provision-safety.cfg | 0 | 697 / 444 | 26 | Exclusive, Bound, NoLate, Exact, Fenced and Settles hold |
| provision-success.cfg | 12 | 642 / 412 | 22 | Launch 2 completes after abandonment |
| provision-recovery.cfg | 12 | 634 / 406 | 22 | Stop after the final witness, fresh capture and same-owner readback |
| provision-residue.cfg | 12 | 255 / 170 | 12 | Loss and stop with a pending second member |
| provision-takeover.cfg | 12 | 11 / 11 | 3 | Packaged takeover after clean abandonment |
| provision-stale.cfg | 12 | 179 / 121 | 10 | Without recheck, loss after Prepare allows a late first file |

The four reachability runs deliberately violate negated witnesses. Only the
last run disables a model check on publication and violates `NoLate`.
No TLC run is a CI gate.

## T1 private withdrawal before service authority

`SourceWithdrawal` starts at the last monitored stage publication with
four inert files. Launch 1 holds both locks. Launch 2 shares the port and
owner 3 represents a packaged claimant. Only a complete stage supplies
identities. Fencing a suspended writer leads to blocked residue on drain.
After publication, `Prepare` witnesses the next exact intent. `Unlink`
requires renewed proof and `Record` includes checked unlink, sync and
fresh absence. One crash can leave a recoverable checkpoint or a torn
publication. Absence without a durable result blocks recovery.

`Verify` and `Release` abstract clean readback and durable terminal
publication. Loss before release blocks it. A veto during a forward read
precedes `Publish` and prevents it. Loss during a final source read
precedes `Unlink` or `Release`. The owner must serialize each effect
with loss after the read and keep the grant until the effect finishes.
The model has no policy clock. Expiry alone does not block `Recover`
or `Repeat` for an inert setup with intact evidence.

`Repeat` represents fresh observation after completion, including a lost
reply. `Take` requires release. The model assumes an independent owner
enforcing continuous
inhibition and history, serialized writers, exact identities and reliable
detection of lost proof. Weak fairness of `Progress` assumes enabled
cleanup or refusal eventually runs. It guarantees settlement after the
fence, which can mean blocked residue. It does not force publication,
failure, or a successful retry. Pair writes, late native activity, parent
changes and reply loss inside the abstract steps are covered separately
in `scripts/test_source_withdrawal.py`. No service, revoke or Off is modeled.

Use the pinned command above with module `SourceWithdrawal`, one fresh
scratch metadir per config, OpenJDK 21.0.13.1, TLC 2.19 revision 5a47802,
one worker, seed 1 and fingerprint polynomial 0.

| Config | Exit | Generated / distinct | Depth | Result |
| --- | ---: | ---: | ---: | --- |
| withdraw-safety.cfg | 0 | 182 / 146 | 20 | Exclusive, Count, NoStale and Settles hold |
| withdraw-success.cfg | 12 | 160 / 133 | 18 | Four results, verify, release and repeat |
| withdraw-recovery.cfg | 12 | 176 / 144 | 20 | Cut after first result, recover, finish and repeat |
| withdraw-residue.cfg | 12 | 21 / 20 | 6 | Cut after first unlink, three files and zero results |
| withdraw-stale.cfg | 12 | 19 / 18 | 6 | With Recheck false, loss after Prepare allows stale unlink |

The first three counterexamples violate deliberately negated witnesses.
Only the last changes the model's recheck and violates `NoStale`.
