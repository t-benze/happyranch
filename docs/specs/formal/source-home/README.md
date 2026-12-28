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

## T1 transfer before provisioning

`SourceTransfer` starts at successful launch health. Two operation identities
may reuse one port. Queue separates worker success from prompt dispatch.
Prompt and grant each require live ownership. Cancel retains the slot
through settlement. Settle represents a terminal reply or an acknowledged
cancellation. One delayed grant can arrive during a successor attempt
without changing its state. Offer passes the original private channel and
pidfd and matches the independent pin and evidence. Overlap includes the
first challenge with exit evidence already retained. Pin completes that
check and acknowledges. Commit is the helper's single decision against loss.
The final manifest read in `_receive` is still in the committed phase.
Withdrawal there disables Receipt and leads to Fence. Receipt requires
`Continuous` at the transition. The watcher checks serving proof after
the read, then checks the original deadline before sending T without
waiting. Expiry maps to Fault. The model abstracts that order within
the transition, so the private fixture pauses the actual manifest open
and separately crosses the deadline during the last challenge.
Receipt permits the old mutation slot to clear. Exit represents withdrawal
of the old authority, including expiry or sender loss before commit, and
normal launcher or helper exit afterward. Withdraw ends serving while the
original daemon remains alive. ProcessExit can follow withdrawal or model
a crash with immediate port reuse. Die removes the watcher. A suspended
consumer may have resolved a connection before loss. Confirm requires
current serving proof again.

Fence closes proof and any pending dial and releases the exchange and slot.
Withdrawal during overlap, after commit before receipt, or while held
requires ExitResult even when the original process has already exited.
The pinned phase awaiting commit can discard an authenticated withdrawn
offer. Fault represents a failed exchange or consumer independently of
withdrawal. A watcher waiting for process exit has no serving authority.
ExitResult models the bounded pidfd observation.
Expiry with a live process fails the unit. The model assumes no particular
drain time or eventual process exit. Quiesce requires exit and abstracts
a fresh free inventory, including inactive units and no queued work.
A failed unit cannot return to idle. The drained marker records the phase
of the first launch at fencing with the daemon still live. The held witness
also requires prior caller exit. Each retry witness requires a new receipt
with the second launch's consent and acknowledgment.
Weak fairness for Fence, ExitResult, Cancel and Settle assumes bounded
checks and eventual terminal reply or cancellation acknowledgment.
With unresolved transport the real slot stays sealed.
The model abstracts kernel observation, authentication, lock and build
checks as predicates. It grants no provisioning or serving authority.
Use the pinned command above with module `SourceTransfer` and a fresh
scratch metadir per config. Author results with TLC 2.19 revision 5a47802,
Java 21.0.13.1, one worker, seed 1, fingerprint polynomial 0.

| Config | Exit | Generated / distinct | Depth | Result |
| --- | ---: | ---: | ---: | --- |
| transfer.cfg | 0 | 3423 / 839 | 27 | Authorization, overlap, fenced state and eventual closure hold |
| transfer-prompt.cfg | 12 | 35 / 28 | 5 | Without the dispatch check, Queue → Withdraw → Prompt violates Authorized while the daemon is live |
| transfer-stale.cfg | 12 | 229 / 102 | 9 | Without rechecking, Pin → Exit → Commit violates Authorized |
| transfer-exit.cfg | 12 | 449 / 168 | 11 | Expected reachability witness against NoSurvivor through Commit → Receipt → Exit → Resolve |
| transfer-overlap.cfg | 12 | 2021 / 581 | 19 | NoOverlapRetry witness from Offer → Withdraw before ACK through Fence → ProcessExit → ExitResult → Quiesce to a fresh receipt |
| transfer-committed.cfg | 12 | 2449 / 675 | 21 | NoCommittedRetry witness from Commit → Withdraw before receipt through the same exit and retry sequence |
| transfer-drain.cfg | 12 | 2826 / 749 | 23 | NoDrainedRetry witness through Receipt → Exit → Withdraw → Fence → ProcessExit → ExitResult → Quiesce, then a fresh prompt and second transfer |
| transfer-timeout.cfg | 12 | 501 / 182 | 11 | NoTimeout witness through Commit → Withdraw → Fence → ExitResult with the original daemon still live and the unit failed |
