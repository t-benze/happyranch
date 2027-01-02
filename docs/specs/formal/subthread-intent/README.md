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

## Logical turns

`Turns.tla` begins with one winning Start. Original and parent represent
the immutable Start family and ordinary image. The Intent checks above
still cover issuance, selective loss, independent proof bounds, settlement
and the unconditional L4 counterexamples. The new model checks logical
transitions after Start. See [writer contract](../../2026-12-22-subthreads.md#private-logical-turns).

| Action | Concrete boundary |
| --- | --- |
| Init | IntentStore._write commits original and first progress together. Replay of that Start is a stutter on these variables. |
| Reserve | Turns.reserve and _commit compare the sealed version, append the owner step and replace progress. Actor labels stand for distinct reservation identities within the current slot. The previous exact closure is assumed available. |
| Result | Turns.result or fail checks the current reservation. The bounded parser outcome is abstracted to answer versus no answer, or summary versus failure. A nominates L and B nominates A on success. Directed L nominates B. Later B finishes. Step, optional final, prefix and next debt commit together. |
| Stop | Turns.stop races the same version. Preserve custody and all accepted replies. Terminal attempts, duplicates, wrong proof and malformed packets stutter. |
| Rollback, Lose, Release | A proved abort preserves disk. A committed return may be suppressed or lost. The release checks a live generation. Packet stands for the pending return, never an execution grant. |
| Readback, Reopen, Change | Turns.read verifies exact durable progress. A reopen drops volatile output, at most twice. Epoch 1 loses access and 2 restores it without restoring the original generation. |

Safety uses independent claim and outcome histories. An enumerated path
checks opening order, competing nominations, directed debit, countable
reply slots, terminal version, immutable original and no parent effect.
Current checks both stale commits and releases. Available checks actual
enabledness. The model serializes at the SQL writer and abstracts equal
bindings, closure, prompt validation, collision-free IDs and resource
bounds. SQLite tests own those concrete checks. There is no installed
writer, archive, launch, physical attempt ledger or cleanup proof here.

Use the reproduction procedure above with module Turns and fresh state
paths. Run SANY once and use each name below for the TLC invocation.

```sh
/usr/bin/java -Djava.io.tmpdir="$TASK_TMP" -cp "$TASK_TMP/tla2tools.jar" tla2sany.SANY Turns.tla
/usr/bin/java -Djava.io.tmpdir="$TASK_TMP" -XX:+UseParallelGC -Xmx512m -cp "$TASK_TMP/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TASK_TMP/states-$name" -config "$name.cfg" Turns
```

- turns checks Safety, Current and Available without fairness.
- turnsProgress checks eventual terminal readback with stable authority,
  available matching closure, sufficient time and resources, strong
  fairness of opportunities to advance and deliver, and weak fairness of
  durable readback. Continued loss of custody or proof has no such promise.
- turnsStale disables the generation comparison alone. Expect Current to
  fail after loss and restoration.
- turnsPath negates reachability. Expect Witness to fail after rollback,
  lost return, two reopens, four answers and delivered terminal summary.

### Private inspection

Run the Turns commands above with the following additional configurations.
`InspectionInit` and `InspectionNext` use a separate search. A and B
represent the two assignments at one cutoff. B already has its own finished
v5. A can reserve an opening, commit an answer, reserve the lead summary
and finish. `FreezePrefix` represents the competing logical Stop at each
earlier cut. The pending slot clears and the prior veto, custody and slot
debits survive. Once the summary wins there is no later freeze.

`BeginInspection` separates requested action and child from the owner's
binding. `InspectEntry`, `InspectLayout`, `InspectIndex` and `InspectLoad`
represent both post-wait checks and the indexed family reads. The detached
view abstracts validated seals, anchors, edges and history. Its right
neighbor can differ on the second load. Each commit, disposal and validation
is a separate step. `InspectReplay` stands for replay and content screening
between windows. `InspectCopy` uses the second family and first replay.
Only `InspectRelease` exposes the result. `InspectAgain` replaces the binding
and clears the views, marking the fresh handle for the last A.

`InspectInterrupt` models an expired SQL, content or control bound, loss
and regrant, uncertain disposal and independent wall expiry. A release
before loss remains valid. If loss wins, regrant cannot revive the binding.
`InspectionSafety` checks unchanged families and parent, authorization,
timing, view equality, retained debt and exact bodies against independent
tuples computed from the cut. These finite examples abstract clocks, SQLite,
the gate and physical retirement. Direct stopped inspection is unexercised.

| Configuration | Expected result |
| --- | --- |
| inspect | InspectionSafety holds with an empty queue. |
| inspectPair | PairWitness fails at finished A, B, fresh A without Stop. |
| inspectEmpty, inspectReserved | EmptyWitness and ReservedWitness fail at stopped v2 and v3 with zero answers. |
| inspectAnswered, inspectSummary | AnsweredWitness and SummaryDebtWitness fail at stopped v4 and v5 with answer 11 retained and no summary. The latter retains both debits. |
| inspectWithheld | WithheldWitness fails at second-window withholding after work expiry, loss and regrant. |
| inspectBody, inspectAction | InspectionSafety detects A's valid header with B's answer and summary, or a mismatched operation admitted before layout. |
| inspectNeighbor, inspectFirst, inspectRelease | InspectionSafety detects a changed second neighbor, replay after first expiry or release after second expiry. |
| inspectOmission, inspectInvented, inspectDebt | InspectionSafety detects a missing stopped answer, an invented summary or a lost summary debit. |

### Disconnected selected read and Stop

The separate selected schedule begins with two distinct committed assignments
at opening version 1. The owner binds A independently of the requested child.
The modeled intent index yields its own assignment reference, and the load
supplies the identity and version carried through the detached view and into
the packet. Enter and the post-wait Layout check guard both windows. Lookup
and Load verify the association before the stored view is used. Between models
first disposal, replay, exact Stop version and bounded content validation.
The second window compares the complete abstract view before Effect. Both
windows separate disposal from validation. Expiry during the latter
refuses a read and keeps an uncertain Stop pending. Return follows final
validation and outside Disposition precedes Withhold.

Original generation, work deadline and live control are distinct. Work
expiry allows read and Stop under live control. Revocation and regrant leave
the old grant invalid. A proved abort preserves A's opening and clears modeled
pending state. An unknown write, disposal or release keeps pending state and
withholds the packet. Once a real Stop return is disposed of outside and then
withheld, two useful fresh reopens can independently read A/stopped-v2. B
keeps its original obligation throughout.

Run the same SANY and TLC commands with fresh external Java temporary and TLC
state directories for each invocation.

| Configuration | Expected result |
| --- | --- |
| selected | SelectionSafety and SelectionCurrent hold. |
| selectedPath | SelectionWitness fails on a reachable opaque B refusal, A read, committed/disposed A-only Stop, disposition, withheld return and two fresh reads. |
| selectedIdentity | Removing the association checks admits B under A's binding and violates SelectionSafety. |
| selectedCurrent | Accepting the regranted control for the old selection violates SelectionCurrent at protected layout after a wait. |
| selectedLateWitness, selectedReadWitness | Expiry during second validation leaves a committed Stop uncertain or suppresses a read. |
| selectedFirstValidation, selectedEndGuard | Removing the corresponding validation check allows a late first view or late release. |

This is a finite check of identity, effects and ordering. The focus check
observes real SQLite returns and coherent typed images before and after
operations. The model abstracts SQL, contents, custody, fresh handles and
authority. Connected authentication, current storage across restore, browser
receipt, physical issue and retirement have separate evidence requirements.

### Disconnected received final

The handoff schedule starts with separate A and B assignments. The two
reservations can be pending at the same version. `Attach` retains an opaque
owner and claim before `HandoffReserve` can take effect. The writer can
abort, lose the committed return before publication, or publish once.
`MatchReservation` models fresh sealed inspection of a dormant claim.
After reversal, `DisposeReversal` requires clean close and live validation
to clear the winning dormant decision. `rolledDecision` identifies the
writer. Another decision requires a fresh match. The sender remains cut.
The first view in `ReverseFirst` has no callback. Failed disposal reports
uncertainty there as well as after a winning veto. `Transfer` records a single
owner before admission. `FirstAdmissionRefusal` retires its captured ends
before any release, and `DuplicateRefusal` preserves the winner's ends.
For A's captured opening, `WireValidate` starts with live authority and
chooses a clear path or a permissible event already in the pump buffer.
`HandoffNext` holds the gate through the sampled steps. `WireRenew`
models `_line` testing the prior idle end before replacing it. An expired
sample must leave the phase free, with refusal recorded in `wireCheck`.
`WireRelease` samples again after validation. `WireCheck` distinguishes
queued veto, idle expiry and, after a clear poll, wall work expiry or
monotonic grant expiry alone. The wall cut also ends work. The grant cut
is local to that sender, independent of selected control. The exchange
end stays live in these schedules.

The first release represents page entry and its first fragment, the
second the remaining bytes through LF. Each pair of switches isolates
one Python comparison at those positions. `HandoffSafety` freezes any
previous prefix on refusal, excludes renewal of expired idle and forbids
completion and receipt. A timely renewal before the suffix can reach
`ReceiveReceipt`. Other transfers retain the ordinary timely path.
These finite choices abstract bytes and time. They do not place a native
overrun between a clock sample and a syscall.
`BeginHandoffStop` represents each authorized writer closing eligibility
before a possible effect. The same actions cover keyed and
selected Stop, invalid failure and supplied result. The independent cell
must belong to the original assignment. `EndHandoffStop` can confirm the
decision or hold custody with an uncertain outcome. `ReceiveReceipt` requires the live
original reservation after the last fragment. `ConsumeReceipt` checks
independent receipt origin against the recipient's pending reservation.
The fixture observes A rejecting B's packet and a fresh matched control
advancing. `OutsideForeignDisposal` remains B's independent obligation.
The fixture does not observe that disposal.

A competing writer can win in the gap before `EnterWriter`. The checked
writer revalidates before proceeding. Its own veto in `HandoffCompare`
permits only the in-flight winner to complete validation and return.
Expiry can intervene between each disposal and its validation.
The post-wait layout guards hold in both SQL windows. The comparison uses
a detached first-window version and the original recipient. A late first
disposal refuses before the second acquisition. A late second disposal
holds uncertainty after a possible effect and suppresses acceptance. Effect,
commit, disposal, return and independently authorized outside retirement
are distinct. The v4 summary cites A's committed v3 answer before v5
readback. Stop freezes the pending prefix and keeps original custody.

The model represents one deliberate opening per assignment and one lead
summary for A. The existing turn and selected schedules retain their
nomination, debit, terminal-version and control checks. A release models
the authority check on a private fragment and abstracts the actual pipe
buffer. The model abstracts bytes, parser validity, detached seals and
anchors, real clocks, lock budgets, SQL, handle retirement and outside
authority. Proved rollback preserves the prior durable state. Uncertainty
withholds the return and retains custody. Fresh readback is represented
by two separately authorized read steps with the original generation.

Use the Turns SANY and TLC commands above with fresh state paths.

| Configuration | Expected result |
| --- | --- |
| handoff | Original receipt and authority, custody, committed prefix and summary constraints hold. |
| handoffPath | The negated witness fails after live B-to-A refusal, matched A through v5, outside retirement, loss and two useful reads. |
| handoffStop | The negated witness fails after selected Stop on A and refusal of its previously held receipt, with live B pending. |
| handoffSelectedPartial, handoffKeyedPartial | Each negated witness fails after its Stop entrance cuts a partial release and B can progress. |
| handoffSavedReading | The negated witness fails after selected Stop before transfer. |
| handoffAdmission, handoffDuplicate | Negated witnesses fail at pre-admission retirement and successful delivery after duplicate refusal. |
| handoffStopUnknown | The negated witness fails after Stop opens possible effect following a partial release and holds original custody. |
| handoffFirstDisposal, handoffSecondDisposal | Negated witnesses fail at first-window refusal and second-window withheld acceptance with retained custody. |
| handoffLateRelease | Removing the release veto allows an additional fragment after Stop begins. |
| handoffLateFirst, handoffLateSecond | Removing one post-disposal guard permits a second acquisition or late acceptance. |
| handoffAbort | The negated witness fails after valid rollback with no committed final and original custody. |
| handoffUncertain | The negated witness fails after a committed final whose return is uncertain, with original custody. |
| handoffRegrant | The negated witness fails with the old receipt held at its first wait after regrant. |
| handoffOrigin | Removing attribution admits a live sibling packet under A and violates handoff safety. |
| handoffCurrent | Removing the first post-wait work check admits stale protected layout. |
| handoffCurrentSecond | Removing the second post-wait work check admits stale protected layout after a legitimate first view. |
| handoffDormantWitness, handoffDecisionWitness | A lost v2 can be stopped. A separately matched supplied decision follows a confirmed dormant rollback. |
| handoffSelectedRollbackWitness | Selected Stop reverses, closes cleanly and releases only its decision. Fresh matching keyed Stop wins with the sender still cut and original custody. |
| handoffViewCloseWitness, handoffDecisionCloseWitness | Failed close after reversal holds the first view without a callback or the dormant selected decision with one. |
| handoffDecisionReleaseGuard, handoffDisposalGuard, handoffCleanCloseGuard | Strand a selected decision after clean rollback, lose uncertainty without a callback or release the winner on failed disposal. |
| handoffIdlePageWitness, handoffIdleSuffixWitness, handoffQueuedWitness | At live work, block the page or suffix on idle expiry, or the suffix on queued input. |
| handoffWorkPageWitness, handoffWorkSuffixWitness | Earlier validation succeeds, then work expires at release with control live. |
| handoffGrantPageWitness, handoffGrantSuffixWitness | The original grant alone expires after validation at each position. |
| handoffRenewPageWitness, handoffRenewSuffixWitness | A permissible buffered line reaches renewal too late before page or suffix. |
| handoffRenewReceiptWitness | A timely buffered renewal permits completion and a held v2 receipt. |
| handoffWorkPageGuard, handoffWorkSuffixGuard | Omitting the last wall check releases a page or completes a partial response after expiry. |
| handoffGrantPageGuard, handoffGrantSuffixGuard | Omitting the last grant check permits the corresponding release. |
| handoffRenewPageGuard, handoffRenewSuffixGuard | Replacing the prior end without checking it enters renewed state after expiry. |
| handoffIdleGuard, handoffIdleSuffixGuard, handoffInputGuard | Removing one final check allows progress after idle expiry before the first page or on a partial frame, or despite queued input. |
| handoffReadGenerationGuard | After loss and regrant, a stale useful read violates safety. |
| handoffInvalidWitness, handoffSuppliedWitness | A held receipt is vetoed after failure. A supplied result cuts a partial send and B progresses. |
| handoffGapWitness, handoffExpiredControlWitness | A supplied result wins the consume gap. Live selected control can Stop after work expires. |
| handoffLateValidationWitness | Expiry after disposal holds a committed result without returning it. |
| handoffRetentionGuard, handoffPublishGuard | Losing pre-effect evidence strands a pending claim. Early activation permits a sender before publication. |
| handoffCellGuard, handoffConsumeGuard, handoffWriterGuard | Removing one check admits a copied cell, stale receipt consumption or a stale writer after the gap. |
| handoffFirstValidation, handoffValidationGuard | Removing a validation check permits late replay or late acceptance. |

## First membership change

[Membership.tla](Membership.tla) refines the order abstracted by
`Intent.Change`, `Intent.Reopen` and `Turns.HandoffLive`. It models
a queued reservation Q and a checked receipt F on parent P, an independent
reservation U, an optional Start M between two changes, and one fresh
Start. Both initial states start with the same roster. One adds and removes
a keeper, the other removes and re-adds the required lead with a new stamp.
The committed history supplies the oracle. The algorithm uses the live
witness under exclusion, then the pending rows on each new opening.

| Transition | Private source boundary |
| --- | --- |
| Begin, Commit, Abort, Hold | `MembershipOwner._write` fences the writer. Only a confirmed native commit publishes the trigger row and live veto. A known reversal keeps the preimage. Uncertainty stops use. |
| Register | `_write` inserts the indexed child in the Start transaction. Registration time determines the first intersecting ceiling. |
| Prepare, Consume | `_TurnBinding.prepare` and `Prepared._consume` call the original owner's current proof before assignment or receipt release. The model records attempted refusals even when the roster has returned. |
| Write | `Turns._apply` rechecks the pending writer after consumption. A loss in the gap leaves the committed prefix unchanged. A prior accepted answer stands. |
| Healthy, Reopen | U can deliver while P is fenced. `discover` checks a complete walk against independent evidence. Truncation holds the opening. The model uses two separate admissions and keeps every obligation. |
| Decision, Fresh, Inspect | `_existing` distinguishes the original stamps from the same names. A decision hit confers no work. Only a new review and Start advance the new discussion through selected inspection. |

Positions start at one. Zero in a release field means no release. A value
of one means release before either change. `Expected` checks four
dependency pairs plus M at the second change if present. `Safety` checks
assignment, consumption, acceptance, first cause, retained debt and both
admissions independently of the algorithm's choice of cause. No fairness
is assumed. A witness establishes reachability only. Existing temporal
checks and their counterexamples still apply. This model abstracts SQL,
clocks, disposal, indexing, proof contents, peers and bytes. It grants no
authority to recover or settle a held operation.

Use the pinned Java 21 and jar above, from this directory. Give every
configuration a fresh external state path. Use the table suffix after
`member-` for each configuration.

```sh
/usr/bin/java -Djava.io.tmpdir="$TASK_TMP" -cp "$TASK_TMP/tla2tools.jar" tla2sany.SANY Membership.tla
name=member-none
/usr/bin/java -Djava.io.tmpdir="$TASK_TMP" -XX:+UseParallelGC -Xmx512m -cp "$TASK_TMP/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TASK_TMP/states-$name" -config "$name.cfg" Membership
```

SANY and `none` exited 0 with TLC 2.19. The remaining checks exited 12
at the named violation or negated witness. Counts are generated / distinct,
depth and remaining queue at exit. Partial negative searches give traces
only.

| Suffix | States | Depth | Queue | Observation |
| --- | ---: | ---: | ---: | --- |
| none | 1602 / 660 | 15 | 0 | Safety, complete search |
| restore | 59 / 40 | 4 | 25 | Prepare assigns after exact restoration |
| latest | 59 / 40 | 4 | 25 | Prepare blames the second change |
| oldest | 916 / 380 | 8 | 82 | Reopen blames the first change for M |
| drop | 4 / 4 | 2 | 2 | Commit loses the pending row |
| leak | 13 / 11 | 3 | 7 | Abort retains provisional evidence |
| clear | 21 / 17 | 3 | 12 | Consume clears despite refusal |
| late | 99 / 63 | 4 | 40 | Consume, Commit, Write accepts late |
| denyAll | 61 / 42 | 4 | 27 | Healthy refuses U |
| adopt | 653 / 295 | 7 | 102 | Reopen admits a truncated prefix |
| stamp | 1160 / 471 | 9 | 58 | Decision discloses across a changed stamp |
| NoRestoredPath | 1546 / 643 | 14 | 20 | Begin, Abort, Commit, Register, Commit, then both original refusals |
| NoGap | 1518 / 633 | 13 | 28 | Prepare, Consume, Commit, Register, Commit, then Write refuses |
| NoAccepted | 1527 / 636 | 13 | 25 | Consume, Write, Commit, Register, Commit, then Prepare refuses |
| NoChangedStamp | 1389 / 579 | 11 | 49 | Two changes, both refusals and withheld ID |

All four witnesses continue through Healthy, two Reopen steps, Decision,
Fresh and Inspect. The first three return only the old ID on the decision
path. The new prefix reaches v3 in each witness.
