# D33 per-addressed reservation renewal

TLC v1.7.4, pinned jar SHA256
`936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88`.
Java command follows the task-lifecycle README: one worker, fp0, seed1,
512MiB heap, distinct private scratch metadirs.

- `current.cfg`: exit0; 13,926,773 generated / 1,818,156 distinct states,
  depth37, complete queue, 51 seconds. AtomicBatch, OwnReservationSafe,
  NoCountRefusal, CarrierDrained, OriginalSourceRelease and SourceFinalOnly hold.
- `negative-sum.cfg`: intended exit12; NoCountRefusal violated after one
  two-member batch prevents another otherwise legal admission. Six states
  generated, three distinct, depth2.

- `negative-return.cfg`: intended exit12; the retained premature-source-done
  mutation still violates SourceFinalOnly.

The four-run domain is a finite exploration bound, not a product run limit.
The per-run allowance model remains unchanged: it already has one OWN ledger.
These model results do not certify Python byte arithmetic, native journal fit,
providers or deployment behavior.

## Continuation page and delivery checks

TASK-23999, JOB-13091 used TLC 2.19 and OpenJDK 21.0.13.1 with the documented
pinned jar, one worker, fingerprint 0, seed 1 and separate scratch metadirs.
The job exited 0 after checking each invocation's expected exit and invariant.

| Configuration | Exit | Generated | Distinct | Depth | Result |
| --- | ---: | ---: | ---: | ---: | --- |
| `delivery-current.cfg` | 0 | 19,678 | 2,316 | 10 | Invariants and pending-page offer property hold |
| `delivery-crossed.cfg` | 12 | 673 | 163 | 5 | Violates BoundReceipt |
| `delivery-drop.cfg` | 12 | 80 | 36 | 4 | Violates Residual |
| `delivery-stale.cfg` | 12 | 876 | 237 | 6 | Violates Residual |
| `current.cfg` | 0 | 17,617,690 | 1,828,726 | 37 | Invariants hold |
| `negative-return.cfg` | 12 | 1,791 | 563 | 6 | Violates SourceFinalOnly |
| `negative-sum.cfg` | 12 | 6 | 3 | 2 | Violates NoCountRefusal |

## Two ordinary returns and recovery after dequeue

TLC 2.19 ran with OpenJDK 21.0.13.1, the pinned jar above, one worker,
fingerprint 0, seed 1, a 512 MiB heap and separate metadirs. The table
records each TLC invocation. The surrounding verification job exited 1
on a separate indexed S6a fanout fixture.

| Module and configuration | Exit | Generated | Distinct | Depth | Observation |
| --- | ---: | ---: | ---: | ---: | --- |
| WorkflowContinuation current | 0 | 26,864,931 | 2,737,192 | 38 | Invariants hold with both ordinary obligations |
| WorkflowContinuation negative-sum | 12 | 6 | 3 | 2 | Admit violates NoCountRefusal |
| WorkflowContinuation negative-return | 12 | 1,964 | 616 | 6 | Admit, Settle, Launch, Close, Return violates SourceFinalOnly |
| OrdinaryReturn periodic | 0 | 28,667 | 6,494 | 27 | Invariants and fair progress hold |
| OrdinaryReturn boot | 0 | 30 | 21 | 13 | Finite boot progresses without a periodic sweep |
| OrdinaryReturn negative-wake | 13 | 8 | 7 | 6¹ | Lose, Wire, Validate and two Scans end in stuttering without a claim |
| OrdinaryReturn negative-fence | 12 | 667 | 251 | 7 | Original, Take, Prepare, Veto, Restore, Finish violates NoStaleClaim |
| WorkflowDelivery delivery-current | 0 | 19,678 | 2,316 | 10 | Invariants and offer property hold |
| WorkflowDelivery delivery-crossed | 12 | 673 | 163 | 5 | Take, Ack, Take, Crossed violates BoundReceipt |
| WorkflowDelivery delivery-drop | 12 | 80 | 36 | 4 | Arrive, Take, Explicit violates Residual |
| WorkflowDelivery delivery-stale | 12 | 876 | 237 | 6 | Arrive, Take, Explicit, Take, Replay violates Residual |

¹ TLC reported progress at depth 6 and a six-state trace followed by
stuttering. It did not print a separate final depth for that temporal
counterexample. The finite checks assume the actions and fairness in the
respective models. Actual admission, lock ordering, authority evidence,
cleanup and latency require separate runtime checks.

## Ordinary return ownership and refusal accounting

TLC 2.19, OpenJDK 21.0.13.1 and the same pinned jar and options above.
These checks update the `OrdinaryReturn` module only.

| Configuration | Exit | Generated | Distinct | Depth | Observation |
| --- | ---: | ---: | ---: | ---: | --- |
| periodic | 0 | 43,819 | 9,382 | 27 | Progress and both safety invariants hold with the additional vetoes |
| boot | 0 | 30 | 21 | 13 | One healthy boot completes the lost return |
| negative-wake | 13 | 8 | 7 | 6¹ | Progress fails without repair |
| negative-fence | 12 | 1,155 | 395 | 7 | Stale preparation violates NoStaleClaim |
| refusal | 0 | 35 | 29 | 10 | OnlyOwner, BoundedDebit and Stops hold |
| negative-debit | 12 | 16 | 13 | 5 | Owner changes after the debit and the unchecked failure violates OnlyOwner |

The temporal counterexample uses the reported progress depth as above.
The model does not establish physical capacity or release custody.

## Stage coverage and fresh claims

TLC 2.19, Java 21, one worker, seed 1, fingerprint 0. The three possible
initial physical states are also held constant during the separate
scheduling and refusal checks.

| OrdinaryReturn config | Exit | Generated | Distinct | Outcome |
| --- | ---: | ---: | ---: | --- |
| lookup | 0 | 110 | 18 | Coverage, NoFalseClaim and LookupProgress hold |
| negative-promotion | 12 | 35 | 11 | Coverage fails |
| negative-lookup | 12 | 70 | 17 | NoFalseClaim fails |
| periodic | 0 | 131457 | 28146 | Progress and safety hold |
| boot | 0 | 90 | 63 | Single sweep progresses |
| refusal | 0 | 105 | 87 | Bounded owner accounting holds |
| negative-debit | 12 | 42 | 33 | OnlyOwner fails |
| negative-wake | 13 | 24 | 21 | Progress fails |
| negative-fence | 12 | 2749 | 999 | NoStaleClaim fails |

## Consumed joins and restored refusal ownership

TLC 2.19 with the pinned jar, OpenJDK 21.0.13.1, one worker, fingerprint
0, seed 1, 512 MiB heap and a fresh metadir for each configuration.
The first run of the two join and three refusal configurations exited
151 before exploration. Exposing the initial predicate and temporal
conjuncts directly in each specification allowed exploration. The deferred
join revision initially reused the operator name `Drain` and both join
configurations exited 150. The rows below use the distinct `JoinDrain`.
The later refusal revision initially exited 151 with a parameterized
top-level specification, then 75 with misaligned initial conjuncts.
The table uses explicit specifications and aligned initial predicates.
All ten OrdinaryReturn configurations ran with the same model bytes.

| Module and configuration | Exit | Generated | Distinct | Depth | Observation |
| --- | ---: | ---: | ---: | ---: | --- |
| WorkflowContinuation current | 0 | 26,864,931 | 2,737,192 | 38 | Source invariants hold |
| WorkflowContinuation negative-sum | 12 | 6 | 3 | 2 | NoCountRefusal fails |
| WorkflowContinuation negative-return | 12 | 1,964 | 616 | 6 | SourceFinalOnly fails |
| WorkflowContinuation join | 0 | 3,296 | 1,848 | 16 | JoinOwner, JoinPublication and JoinProgress hold |
| WorkflowContinuation negative-join | 12 | 1,672 | 684 | 5 | A displaced paid then owner publishes after wiring and validation, violating JoinOwner |
| OrdinaryReturn periodic | 0 | 176,913 | 36,810 | 27 | Progress and safety hold with the additional vetoes |
| OrdinaryReturn boot | 0 | 90 | 63 | 13 | One healthy boot progresses |
| OrdinaryReturn negative-wake | 13 | 24 | 21 | 6¹ | Lost publication ends in stuttering |
| OrdinaryReturn negative-fence | 12 | 3,901 | 1,367 | 7 | NoStaleClaim fails |
| OrdinaryReturn refusal | 0 | 7,170 | 5,340 | 25 | OnlyOwner, BoundedDebit, PaidDelivery, Stops, ServiceProgress and SpentProgress hold for both joins |
| OrdinaryReturn negative-debit | 12 | 299 | 267 | 5 | Fault, Debit, Change, Fail violates OnlyOwner |
| OrdinaryReturn negative-spent | 12 | 5,441 | 4,148 | 20 | Pause and Resume at count three permit a fourth price, violating BoundedDebit before another debit |
| OrdinaryReturn lookup | 0 | 110 | 18 | 5 | Coverage, NoFalseClaim and LookupProgress hold |
| OrdinaryReturn negative-promotion | 12 | 35 | 11 | 4 | Coverage fails |
| OrdinaryReturn negative-lookup | 12 | 70 | 17 | 5 | NoFalseClaim fails |

¹ Progress depth before the stuttering step. The join and refusal checks
assume fair service and model ownership changes as discrete transitions.
They leave actual lock order, stored evidence and resource retirement to
the native cases.

## Original delivery, retirement and publication receipts

TLC 2.19 (5a47802), OpenJDK 21.0.13.1, the same pinned jar, one worker,
fingerprint 0, seed 1, 512 MiB heap and distinct scratch metadirs.
The positive runs exhausted their state queues. The negative runs stopped
at the first counterexample.

| Module and configuration | Exit | Generated | Distinct | Depth | Observation |
| --- | ---: | ---: | ---: | ---: | --- |
| WorkflowContinuation join | 0 | 16,306 | 6,872 | 19 | JoinOwner, JoinPublication, KeepTake and JoinProgress hold |
| WorkflowContinuation negative-join | 12 | 6,493 | 2,714 | 5 | A displaced paid chain publishes, violating JoinOwner |
| OrdinaryReturn refusal | 0 | 22,320 | 15,924 | 31 | OnlyOwner, BoundedDebit, PaidDelivery, PublicationReceipt, Stops, ServiceProgress and SpentProgress hold |
| OrdinaryReturn negative-debit | 12 | 453 | 412 | 5 | A displaced owner fails the task, violating OnlyOwner |
| OrdinaryReturn negative-spent | 12 | 14,503 | 10,879 | 23 | A spent take returns to pricing, violating BoundedDebit |

## Terminal writers, prior membership and validation order

TLC 2.19 (5a47802) used the pinned jar, OpenJDK 21.0.13.1, one worker,
fingerprint 0, seed 1, a 512 MiB heap and fresh metadirs. The six
positive checks exhausted their queues. Eight negative checks found the
expected invariant violations and one found a liveness counterexample.
The join model tracks the validation outcome whether a definition
changes before or after rollback. The persisted feedback alone
cannot date validation. The refusal model checks ownership when a
sole member is replaced or a retired child still has active work.

| Module and configuration | Exit | Generated | Distinct | Depth | Observation |
| --- | ---: | ---: | ---: | ---: | --- |
| WorkflowContinuation join | 0 | 107,156 | 44,148 | 20 | JoinOwner, JoinPublication, KeepTake and JoinProgress hold with cancellation, feedback and failed admission |
| WorkflowContinuation negative-join | 12 | 45,291 | 18,660 | 5 | A displaced paid chain publishes, violating JoinOwner |
| WorkflowContinuation current | 0 | 26,864,931 | 2,737,192 | 38 | Source invariants hold |
| WorkflowContinuation negative-sum | 12 | 6 | 3 | 2 | NoCountRefusal fails |
| WorkflowContinuation negative-return | 12 | 1,964 | 616 | 6 | SourceFinalOnly fails |
| OrdinaryReturn refusal | 0 | 39,879 | 28,605 | 31 | Ownership, debit, publication and progress checks hold including the single-delivery cases |
| OrdinaryReturn negative-debit | 12 | 1,958 | 1,834 | 5 | A displaced owner fails the task, violating OnlyOwner |
| OrdinaryReturn negative-spent | 12 | 26,854 | 20,149 | 23 | A fourth price after three debits violates BoundedDebit |
| OrdinaryReturn periodic | 0 | 188,277 | 38,976 | 27 | Periodic delivery progresses |
| OrdinaryReturn boot | 0 | 90 | 63 | 13 | One boot progresses |
| OrdinaryReturn negative-wake | 13 | 24 | 21 | 6¹ | Lost publication ends in stuttering |
| OrdinaryReturn negative-fence | 12 | 4,189 | 1,459 | 7 | NoStaleClaim fails |
| OrdinaryReturn lookup | 0 | 110 | 18 | 5 | Coverage, NoFalseClaim and LookupProgress hold |
| OrdinaryReturn negative-promotion | 12 | 35 | 11 | 4 | Coverage fails |
| OrdinaryReturn negative-lookup | 12 | 70 | 17 | 5 | NoFalseClaim fails |

¹ Progress depth before stuttering. The models abstract the database
history and query plan. The native cases check the writer order,
authenticated membership and the cost of the terminal miss separately.

## Prior fanouts and ownership at each action

TLC 2.19 (5a47802) ran with the same pinned jar, OpenJDK 21.0.13.1,
one worker, fingerprint 0, seed 1, a 512 MiB heap and fresh metadirs.
All six positive checks exhausted their queues. The join check separates
the result displayed for a prior member from evidence of its final
attempt. The refusal and lookup checks allow ownership to change between
an initial observation and the action that depends on it.

| Module and configuration | Exit | Generated | Distinct | Depth | Observation |
| --- | ---: | ---: | ---: | ---: | --- |
| WorkflowContinuation join | 0 | 125,468 | 52,052 | 20 | JoinOwner, JoinPublication, KeepTake and JoinProgress hold |
| WorkflowContinuation negative-join | 12 | 48,590 | 20,101 | 5 | JoinOwner fails |
| WorkflowContinuation current | 0 | 26,864,931 | 2,737,192 | 38 | Source invariants hold |
| WorkflowContinuation negative-sum | 12 | 6 | 3 | 2 | NoCountRefusal fails |
| WorkflowContinuation negative-return | 12 | 1,964 | 616 | 6 | SourceFinalOnly fails |
| OrdinaryReturn refusal | 0 | 40,605 | 29,187 | 31 | Ownership, debit, publication and progress checks hold |
| OrdinaryReturn negative-debit | 12 | 2,150 | 2,026 | 5 | OnlyOwner fails |
| OrdinaryReturn negative-spent | 12 | 27,580 | 20,731 | 23 | BoundedDebit fails |
| OrdinaryReturn periodic | 0 | 188,277 | 38,976 | 27 | Periodic delivery progresses |
| OrdinaryReturn boot | 0 | 90 | 63 | 13 | A single boot progresses |
| OrdinaryReturn negative-wake | 13 | 24 | 21 | 6¹ | Lost publication ends in stuttering |
| OrdinaryReturn negative-fence | 12 | 4,189 | 1,459 | 7 | NoStaleClaim fails |
| OrdinaryReturn lookup | 0 | 790 | 103 | 9 | Coverage, NoFalseClaim and LookupProgress hold |
| OrdinaryReturn negative-promotion | 12 | 41 | 17 | 4 | Coverage fails |
| OrdinaryReturn negative-lookup | 12 | 498 | 83 | 7 | NoFalseClaim fails |

¹ Progress depth before stuttering. The models assume discrete changes
and fair service. The isolated runtime cases check the actual registration
order, stored join text, release and admission boundaries. The enclosing
job exited 1 during a later remote revision check.

## System feedback in an earlier fanout

TLC 2.19 (5a47802) ran the two join configurations with the pinned jar,
OpenJDK 21.0.13.1, one worker, fingerprint 0, seed 1, a 512 MiB heap and
fresh metadirs. Both started with 1,056 distinct states.

| Module and configuration | Exit | Generated | Distinct | Depth | Observation |
| --- | ---: | ---: | ---: | ---: | --- |
| WorkflowContinuation join | 0 | 162,898 | 68,140 | 20 | JoinOwner, JoinPublication, KeepTake and JoinProgress hold |
| WorkflowContinuation negative-join | 12 | 57,068 | 23,799 | 5 | A displaced paid chain publishes, violating JoinOwner |

The positive check exhausted the queue. It includes a retry ending
without a report, cancellation before a retry and two marked corrections
separated by a plain rejection. The negative check still exercises stale
publication. The model abstracts feedback order and assumes fair service.
The isolated cases check actual row identities, emitted timestamps and
the saved and rendered join. The enclosing job exited 1 at a later remote
revision check after both model runs finished.

## Historical decisions and job waits

TLC 2.19 (5a47802) ran both configurations with the pinned jar,
OpenJDK 21.0.13.1, one worker, fingerprint 0, seed 1, a 512 MiB heap
and fresh metadirs. Each started with 1,224 distinct states.

| Module and configuration | Exit | Generated | Distinct | Depth | Observation |
| --- | ---: | ---: | ---: | ---: | --- |
| WorkflowContinuation join | 0 | 223,558 | 94,396 | 20 | JoinOwner, JoinPublication, KeepTake and JoinProgress hold |
| WorkflowContinuation negative-join | 12 | 65,723 | 27,580 | 5 | A displaced paid chain publishes, violating JoinOwner |

The positive search exhausted the queue. It checks the first invalid
retry target, one consistent version for both attribute names, paired
waits with cleared or retained IDs and two ordered rollback intervals.
The model abstracts storage and assumes fair service. The enclosing
verification job exited 123 on two separate component checks.

## Historical allocation and delayed notification

TLC 2.19 (5a47802) ran both configurations with the pinned jar,
OpenJDK 21.0.13.1, one worker, fingerprint 0, seed 1, a 512 MiB heap
and separate metadirs. Each started with 1,368 distinct states.

| Module and configuration | Exit | Generated | Distinct | Depth | Observation |
| --- | ---: | ---: | ---: | ---: | --- |
| WorkflowContinuation join | 0 | 265,886 | 112,668 | 20 | JoinOwner, JoinPublication, KeepTake and JoinProgress hold |
| WorkflowContinuation negative-join | 12 | 73,139 | 30,820 | 5 | A stale paid chain publishes, violating JoinOwner |

The positive search exhausted the queue. It includes an allocation after
a missing target, storage before a failed exit, an earlier notice claiming
a later wait and a completed child between clears. The model assumes fair
service and abstracts SQL, callback contents and worker retirement.
Both runs finished before the enclosing job exited 123 on two separate
rollback checks in the component suite.

## Repeated delegation, unapplied proposal and worker wait

TLC 2.19 (5a47802) used the pinned jar and OpenJDK 21.0.13.1,
one worker, fingerprint 0, seed 1, a 512 MiB heap and separate
metadirs. Each search started with 1,500 distinct states.

| Module and configuration | Exit | Generated | Distinct | Depth | Observation |
| --- | ---: | ---: | ---: | ---: | --- |
| WorkflowContinuation join | 0 | 299,048 | 126,948 | 20 | JoinOwner, JoinPublication, KeepTake and JoinProgress hold |
| WorkflowContinuation negative-join | 12 | 79,937 | 33,790 | 5 | The unchecked paid chain violates JoinOwner with a stale publication |

The positive search exhausted the queue. It checks the two worker
intervals and their insertion sets, an unapplied delegation bound to
its posting session, and an owned wait before completion between
clears. The model assumes fair service. It abstracts the SQL reads,
individual audit fields and physical worker retirement.

## One-leg wakes and optional verdicts

TLC 2.19 (5a47802) used the pinned jar, OpenJDK 21.0.13.1, one
worker, fingerprint 0, seed 1, a 512 MiB heap and separate metadirs.
Both runs started with 1,656 distinct states.

| Module and configuration | Exit | Generated | Distinct | Depth | Observation |
| --- | ---: | ---: | ---: | ---: | --- |
| WorkflowContinuation join | 0 | 359,000 | 152,916 | 20 | JoinOwner, JoinPublication, KeepTake and JoinProgress hold |
| WorkflowContinuation negative-join | 12 | 87,971 | 37,300 | 5 | A stale paid chain violates JoinOwner |

The positive search exhausted the queue. It covers original wakes on
match and mismatch, a verdict on an unapplied proposal, and the separate
wait and terminal verdicts between clears. The model assumes fair
service and abstracts storage, provider timing and physical retirement.

## Actual allocations and stored proposals

TLC 2.19 (5a47802) ran with OpenJDK 21.0.13.1, one worker, fingerprint
0, seed 1, a 512 MiB heap and separate metadirs. Each configuration
started with 1,896 distinct states.

| Module and configuration | Exit | Generated | Distinct | Depth | Observation |
| --- | ---: | ---: | ---: | ---: | --- |
| WorkflowContinuation join | 0 | 449,282 | 192,012 | 20 | JoinOwner, JoinPublication, KeepTake and JoinProgress hold |
| WorkflowContinuation negative-join | 12 | 100,331 | 42,700 | 5 | A stale paid chain violates JoinOwner |

The positive search exhausted the queue. It distinguishes a linked
advance followed by a rejection from two single allocations, even with
the same total. It also checks cancellation, a planned mismatch after
a wait and the choice between legacy and structured proposals. The
model assumes fair service. Native cases check the actual callback,
database reads, writer transactions and producer retirement.

## Retained worker, fanout and job outcomes

TLC 2.19 (5a47802) ran on OpenJDK 21.0.13.1 with one worker, fingerprint
0, seed 1, a 512 MiB heap and separate metadirs. Each configuration
started with 2,184 distinct states.

| Module and configuration | Exit | Generated | Distinct | Depth | Observation |
| --- | ---: | ---: | ---: | ---: | --- |
| WorkflowContinuation join | 0 | 550,854 | 235,964 | 20 | JoinOwner, JoinPublication, KeepTake and JoinProgress hold |
| WorkflowContinuation negative-join | 12 | 115,163 | 49,180 | 5 | A stale paid chain violates JoinOwner |

The first draft stranded the retained trigger by treating all feedback
as an empty allocation (exit 13). The revised model requires an empty
batch for initial rejection and the actual trigger for rollback. The
positive search exhausted the queue. Manager wait coverage assumes a
resume. Actual publication, SQLite evidence and native release require
separate checks.

## Historical native outcomes and attachment corrections

TLC 2.19 (5a47802) on OpenJDK 21.0.13.1 used the pinned jar, one
worker, fingerprint 0, seed 1, a 512 MiB heap and separate metadirs.
Each configuration started with 2,364 distinct states.

| Module and configuration | Exit | Generated | Distinct | Depth | Observation |
| --- | ---: | ---: | ---: | ---: | --- |
| WorkflowContinuation join | 0 | 603,764 | 258,804 | 20 | JoinOwner, JoinPublication, KeepTake and JoinProgress hold |
| WorkflowContinuation negative-join | 12 | 124,433 | 53,230 | 5 | JoinOwner fails on a stale claim |

The positive search exhausted the queue. The model distinguishes the
three worker outcomes and rejects both an earlier session mismatch
and a repeated opportunity. Native audit contents, queue deliveries
and actual provider inputs require separate evidence.

## Worker waits, nested allocations and closed chains

TLC 2.19 (5a47802) on OpenJDK 21.0.13.1 used the pinned jar, one
worker, fingerprint 0, seed 1, a 512 MiB heap and separate metadirs.
Each configuration started with 2,604 distinct states.

| Module and configuration | Exit | Generated | Distinct | Depth | Observation |
| --- | ---: | ---: | ---: | ---: | --- |
| WorkflowContinuation join | 0 | 677,130 | 290,492 | 20 | JoinOwner, JoinPublication, KeepTake and JoinProgress hold |
| WorkflowContinuation negative-join | 12 | 136,793 | 58,630 | 5 | A stale paid chain publishes and violates JoinOwner |

The positive search exhausted the queue. The model separates the
displayed wait from a silent exit and checks the earlier lookup, the
resumed launch, the recovered park and the closed prefix. Only the
native cases can distinguish loss of an attachment from a rolled-back
insert at the writer.

## Worker controls, passive retries and manager assignments

TLC 2.19 (5a47802) on OpenJDK 21.0.13.1 used the pinned jar, one
worker, fingerprint 0, seed 1, a 512 MiB heap and separate metadirs.
Each configuration started with 2,868 distinct states.

| Module and configuration | Exit | Generated | Distinct | Depth | Observation |
| --- | ---: | ---: | ---: | ---: | --- |
| WorkflowContinuation join | 0 | 760,370 | 326,460 | 20 | JoinOwner, JoinPublication, KeepTake and JoinProgress hold |
| WorkflowContinuation negative-join | 12 | 150,389 | 64,570 | 5 | A stale paid chain publishes and violates JoinOwner |

The positive search exhausted the queue. The model distinguishes a
resumed worker's exit from cancellation, dates a failed passive slot
and checks whether a park was spent or retained after refusal. It also
separates a manager's worker purpose from the outcome of a planned
advance. The native cases check the exact bindings, actual rollback
or wake and release of the worker.

## Failure provenance, producer retirement and scope reads

TLC 2.19 (5a47802) ran on OpenJDK 21.0.13.1 with the pinned jar,
one worker, fingerprint 0, seed 1, a 512 MiB heap and separate
metadirs. The join checks started from 2,988 distinct states and
the refusal checks from 42.

| Module and configuration | Exit | Generated | Distinct | Depth | Observation |
| --- | ---: | ---: | ---: | ---: | --- |
| WorkflowContinuation join | 0 | 797,026 | 342,812 | 20 | JoinOwner, JoinPublication, KeepTake and JoinProgress hold |
| WorkflowContinuation negative-join | 12 | 156,569 | 67,270 | 5 | A stale paid chain violates JoinOwner |
| OrdinaryReturn refusal | 0 | 56,535 | 40,419 | 32 | Ownership, bounded debit, delivery, receipt and progress checks hold |
| OrdinaryReturn negative-debit | 12 | 2,456 | 2,314 | 5 | Failure under a different owner violates OnlyOwner |
| OrdinaryReturn negative-spent | 12 | 36,865 | 27,703 | 23 | A fourth charge after resume violates BoundedDebit |

Both positive searches exhausted the queue. These finite models
assume the stated fairness conditions. Native checks separately
exercise the stored copies, launch identity, queue removal and
release. A session end alone cannot establish the exit status.
