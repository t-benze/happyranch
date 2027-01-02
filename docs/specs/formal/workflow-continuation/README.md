# Workflow source continuation model

This bounded companion extends the task-lifecycle model's explicit workflow gap.
It models four member slots and two atomic callback batches with a separate finite OWN + reserve ledger for each member,
positive original source release, independent Held/running members, one stopped
recovery, immediate and launched cancellation, carrier drain, inbox consumption,
ordinary dependencies and genuine source done. Result and receipt identities are
abstract batch IDs. Replay/reopen stutter; Disable blocks fresh admission only.
A refused oversized batch is a disabled transition with zero writes.

`WorkflowContinuation.callback_uncommitted` / `preflight_start_uncommitted` map to
Admit; `settle_source_runs` to Settle; dispatcher/hold/control to Launch, Hold and
Recover; `apply_control_uncommitted` / `finish_cancellation_uncommitted` to Cancel
and Return; result-owned consumption of a selected subset to Drain; native done to Done.
The source's one genuine terminal transition abstracts its once-only parent wake.
Done requires cleared run and ordinary dependencies and performs no page acknowledgement.

Capacity is per run; it abstracts an OWN read plus the unchanged reserve, never
a sum over active runs. NoCountRefusal checks that a legal start remains enabled
regardless of the other active members. This proves neither byte arithmetic nor
an eight-member fit. `negative-sum.cfg` reinstates the old sum and must violate
NoCountRefusal. Closure is positive
original evidence, never missing-PID inference. Authority, CAS, per-run counters,
page/receipt bytes, SQLite rollback and providers require the private source
cases; they are assumptions here, not a Python refinement or deployment proof.

## Two ordinary returns

`OrdinaryDone` discharges one of two successive obligations. The companion
`OrdinaryReturn` starts after consumption and expands this step. Each
`Finish` that commits corresponds to one decrement. The dispatch number
represents the exact parent step, session, result and child. The epoch
represents the generation and owner checks.

- `Original` represents the child publisher. `Settle` means both native
  producers have positively retired. A repair requires this evidence even
  when the original could arrive earlier. The workflow batch release in
  `SequentialSourceProof` covers a different producer.
- `Scan` models rediscovery after validation and wiring. The first page
  excludes the target. The second reaches it. As in `FairPublication`,
  a page advances independently of a successful put. A healthy single
  boot stops at the high key. Either wiring or validation may finish first.
  `StartupPublication` separately models joining the original publisher.
- `slot` models a coalesced pending item. `Take` frees it even if the
  item is subsequently lost. `QueuePublication` separately checks receipt
  and timeout arbitration. Two preparations can race. Only `Finish` can
  commit, with a fresh identity check and the native launch writes in
  one transaction. A veto can intervene after preparation.

Weak fairness covers publication, queue service, settlement and recovery
from a transient veto. The periodic case allows one loss and one veto
(Pause, mail, contention or owner change). The boot case begins with a
taken original, requires its loss and checks one healthy sweep with no
periodic assistance. The second delegation has normal service. Persistent
damage, unresolved ownership, repeated faults, mail handling itself and
unbounded populations are outside the progress claim. Native tests must
establish identity, settlement, cursor bounds and actual rollback.

The epoch includes the enclosing root generation and ancestry. A temporary
ancestor conflict, partial refusal history or accepted but unconsumed
recovery can prevent selection or invalidate a preparation. Progress
requires the conflict to clear. Mail and a drained control both have
their own publisher. Physical history exhaustion can persist indefinitely
and is outside this fairness assumption.

In `OrdinaryReturn`, `refusal.cfg` checks both completed chains and
fanouts under one accounting key. A change in membership, purpose,
receipt or current owner may invalidate the take at any gate. The same
committed debit can leave live work, retained work after a readback
failure, or a clean return. Only release permits paid discovery in this
lifetime. An unclosed preparation stays unknown even when Pause defeats
the original conditional failure.

`SingleDelivery` includes manager failure, a cancelled leg, failed
carrier admission, direct and passive feedback and other original-only
outcomes. `PublicationReceipt` bounds each to one price and at most one
debit, with no paid publication. A partial membership or carrier range
can invalidate a previously complete proof before either writer.
A matched sole worker enters the successful class. A mismatch, a
legacy denial or a stop after a retired child refusal uses the original
handoff alone. The parent starts at zero charges. Replaced controls or
retained child custody can invalidate the same accounting key.
For a retired child, `Inspect` records a clean observation before each
action. `Intervene` can introduce unrelated work, a conflict, a one-sided
registration, stop or uncertainty before the effect. A disjoint user
preserves the take. The next action checks ownership again. A loss after
debit can prevent failure while preserving the charge. Each price here
stands for initial admission. The keeper separately observes the other
price stages and the actual transitions in both registries.
Even a released debit cannot make these outcomes discoverable. For successful
worker joins, `BeginPublish` separates the proof in flight from `Publish`,
which either inserts or matches a generic pending item. A single
`Withdraw` can lose the attempt before that effect. The pending item,
if any, survives without a receipt. `PublicationReceipt` checks that only
an actual effect can enter the acknowledgement phase. `Ack` rechecks
the evidence and matching debt before `Retake`. A change of purpose
or a second hold can preempt acknowledgement.
`PaidDelivery` checks generation, custody and claim count. Under fair
service, a current released owner reaches a claim or conditional failure
unless a competing owner or unavailable proof intervenes. Restoring
capacity before the third debit allows a fresh claim. A spent Resume
must reach failure without another price. A rival priced earlier cannot
borrow the third charge. The model assumes the native history, queue
and lock predicates. Worker cases check them in each deciding view.

`negative-debit.cfg` removes the final owner check and must violate
`OnlyOwner`. `negative-spent.cfg` sends the spent take back to pricing
and must violate `BoundedDebit`. Complete history, including a prefix
behind a saturated suffix, remains an independent native obligation.

In `WorkflowContinuation`, run `join.cfg` and `negative-join.cfg` using
the same command and fresh metadirs. This separate cut of `OrdinaryDone`
starts with a consumed recovery. Selection may need the wired boot after
roster contention. `JoinDrain`, `Validate` and `Wire` may arrive in any
order. Selection needs all three. Invalid and exhausted outcomes withhold
the effect. `Tick` can change timestamps before advance, clear or put
without displacing the receipt, parent, roster or join. `Displace`
models a competing writer, including one after
an insert rolls back and before the conditional clear. Only a matching
then leg advances. A verdict mismatch or rollback still needs the clear.
Fanout waits for the other member in either landing order. A failure,
manager or carrier outcome can authorize the original wake. A denied
manager decision and failure without a report both wait for the sibling.
`ClearTerminal` models the winning clear after cancellation, failed
admission or late refusal. `JoinOwner` requires that clear before wake,
no successor, and the appropriate feedback for a direct manager or a
passive carrier. A proved prior terminal batch permits selection. A
missing end, ambiguous member, retained child, parser fallback, impossible
map, allocation outside its interval or invalid selection prevents it.
`Prior` varies the earlier batch for a sole stop, direct feedback and
the original final return. `Mixed` includes a worker POST at zero.
`FailedManager` retains the earlier 63 and `AbsentReport` uses 80.
In `RetryFailed` and `PendingCancel` the latest result is a system
zero after 63. The failed retry has no scoped POST. Cancellation keeps
the preceding POST at 63. `TwoMarked` interleaves a plain rejection
between opportunities one and two. All witnesses require an ordered
batch, a terminal outcome and retired producers.

`LiveTarget` and `EarlierFailure` distinguish the first invalid leg
at lookup from a target that had already failed. `Rename` allows either
whole error map around a rename. It excludes a map assembled from
different versions. `Waits` and `LegacyWaits` require both ordered
outcomes whether the last list was cleared or retained. A contradictory
first outcome loses even with a valid second one. `TwoClears` requires
one matching trigger per clear, in order. These cases abstract the
evidence at each interval. The component cases check the actual writer
transactions, version reservations, releases and session identities.

`ALaterChild` and `Repeated` check a missing target against one or two
later allocations. Match each distinct worker to its verified interval.
Exclude that worker and all later workers at its insertion. A bad first
report still prevents selection after the second delegation.
`SavedExit` and `SavedDelegate` match one proposal to its posting session
and require that it remained unapplied after the provider failed.
`Delayed` checks the notice against the prefix of verified waits while
keeping both claimed outcomes exact. `Middle` adds a completed child
between two clears. Its five results carry only two feedback marks.
Changing just the middle assignment must prevent selection. `WorkerWait`
keeps those same five parent results and checks the middle worker's
wait and resume separately. A missing resume, misplaced owner or
contradictory earlier outcome prevents selection despite completion.

`ClearedWorker` and `MissedWorker` exercise a matched and a mismatched
one-leg wake. Both preserve the original handoff. A contradictory
terminal audit or outcome vetoes selection. `SavedPass` carries the
optional verdict on the stored proposal. Its posting session and
lack of consumption still matter. `LabeledWait`, `MiddleChain` and
`LabeledChain` separate and combine a wait verdict and an expectation.
The wait audit must agree with the wait result. Only the terminal
verdict determines the chain outcome.

`PlannedMiss`, `Advance` and `Stopped` distinguish an unused tail,
an ordered link and a cancellation control. `Rejected(Advance)` keeps
two members in the first interval and none in the second. Reassigning
one member to the empty turn preserves the total but breaks ownership.
The retry exclusions include every member of the current and later
batches. `MiddleMiss` and `Opposite` keep the wait separate from the
terminal mismatch. `LegacyPass` needs an unambiguous summary when the
column is NULL. `Precedence` uses the structured decision even with a
different summary. Neither proposal has been consumed.

`NoLaunch`, `Consumed` and `Preclaim` distinguish a worker that never
started, a single accepted result with two reports and a refusal before
a recovery claim. Check these as prior members when another child
returns. `Correction` links a rejected proposal to its system result
and requires zero allocation. `Prefix` keeps the earlier pair across a
join and an intervening plain rejection. A crossed first session and a
repeated opportunity are independent faults. The native cases check
the actual proposal, audit intervals, provider selection and custody.

`Silent` and `Blocked` distinguish exit without a report from a
self-block. `InnerExit` and `WaitExit` retain the failed middle child
between rejections. The earlier wait can have a verdict of its own.
`RolledBack` keeps its actual trigger. `InitialError` and `FirstInvalid`
have an empty batch and must match the submitted field or first bad
slot. `SecondJoin` and `InnerJoin` bind slot order to different parents
and turns. The inner passive slot has a separate first leg. A misplaced
marker or a competing physical attempt or stage prevents selection.
`ManagerWait` has a park and a matching resume, with no decision or
feedback. It assumes the resume reached the consumer. It makes no
claim about the publisher.

`PeerExit` and `LaterPeer` separate a wait display from the silent
session. `Nested` and `InnerNested` keep the carrier's first leg out
of direct exclusions while matching a prior absent lookup. The
native cases check the intervening writes and both retry queries.
`ResumedRefusal` checks the previous park in the launch snapshot.
`RecoveredPark` keeps the one blocked report and a later completion
on distinct sessions. `ClosedPrefix` needs a corroborated terminal
verdict, no next member or link and a later owner. The model cannot
identify the live failure cause.

`LegExit` and `PeerStop` retain the earlier display while checking
the second session's disposition. `FailedSlot` dates a passive retry
from the joined slot and its own leg. `TwoLosses` resumes the parked
owner. `ThreeLosses` requires the same owner, a winning failure,
reread, retained list and retirement. `SelfStatic`, `SelfLegacy` and
`SelfAdmitted` distinguish worker purpose and binding from the live
advance outcome. The model abstracts the binding and debit identities.
The native cases check their fields and actual release on both paths.

`JoinOwner` checks selection against that explicit set of witnesses.
`JoinProgress` also detects a reader that strands a valid witness.
`ordered` abstracts the per-turn decision and feedback order. The
native cases check actual IDs, marker fields, the saved markdown and
changes between selection and the writers.

For the direct and passive feedback cases, A is already archived.
After the trigger, `Tighten` makes B invalid. `Rollback` records what
validation observed in either order. The winning clear must publish
A alone if rollback came first, or both ordered errors otherwise.
The model tracks the order as a witness. Only the edit and clear
survive on disk. The reader checks whether one consistent order can
explain every field. The sole-member cases advance no successor. The
native cases establish report ordering, prompt contents and physical
task-index bounds through the last miss.
Once the original wake is authorized, `Retirement` advances the last
producer from live through close and release to retired, or leaves it
unsafe. A consumer can take before, between or after these transitions.
`KeepTake` requires the same take to survive until claim. Only positive
retirement allows that claim. `JoinPublication` checks the selection and
put limits. The paid boot cases assume an independently proved current
obligation and retirement. Discovery and the consumed handoff can coalesce
while pending or publish twice across tracked removal. They permit one
claim. Progress assumes valid allocation and selection, successful
validation, safe retirement, fair service and a current owner.
Removing the receipt fence violates `JoinOwner`.

The join witnesses distinguish a displayed wait from the later
silent launch. `CurrentExit` binds the diagnostic to that launch's
executor and a dependent copy. `OldExit` and `OtherExit` keep legacy
messages. `SpentPark` binds three refusals to the consumed recovery
and one accepted wait. The publishing path requires return and
retirement without assuming an invocation. The model abstracts each
refusal identity as a separate position and the exact publishing
work as one producer. Native checks establish both identities.

In the refusal model, reserved-only and legacy delegation outcomes
keep a single delivery even after a debit. `ScopeRead` can intervene
before publication or acknowledgment of a successful sole join.
A disjoint pin leaves the obligation intact. A same-key pin ends the
clear interval. The native cases check the tuple, actual queue removal,
both registrations, coverage changes and release credit.

Use the pinned jar/Java command documented in
[task lifecycle](../task-lifecycle/README.md#run-tlc), replacing the module with
`WorkflowContinuation` and config with `current.cfg` or `negative-return.cfg` / `negative-sum.cfg`,
and a distinct task-scratch metadir. For `OrdinaryReturn` use `periodic.cfg`,
`boot.cfg`, `negative-wake.cfg` and `negative-fence.cfg`. The last two
must violate progress and stale-claim safety respectively. The original
negative return config must violate SourceFinalOnly when a member return
completes its source. TLC results belong in
the PR/task evidence, not a new CI gate; the bounded renewal is recorded in
[RESULTS.md](RESULTS.md).

`WorkflowDelivery` models immutable ordered pages with two sessions, three
notices and a two-key page cap. Arrivals after Take cannot enter its frozen
page. Omission selects that page. Explicit submission can select any subset,
including empty. Ack records the receipt and spent keys together. Ordinary
observation and exact replay change no delivery state. A clean audit requires
successful replay and a complete independent witness. Historical damage can
survive ordinary observation. With weak fairness of Take, a pending page is
eventually offered while another session is available. Acknowledgement remains
a caller decision.

Use the same pinned TLC command with module `WorkflowDelivery` and
`delivery-current.cfg`. Use separate metadirs for `delivery-crossed.cfg`,
`delivery-drop.cfg` and `delivery-stale.cfg`. Crossed authority must violate
BoundReceipt. Dropping unacknowledged IDs or applying a stale receipt to a new
page must violate Residual. These are finite state checks of identity and
delivery conservation. They give no deadline or capacity measurements.

The models cover receipt, delivery and continuation state. BoundReceipt
requires the selection and spends to agree. Ordinary observation is a
stuttering step. The runtime cases check how the reader establishes that
agreement, including fault order, actor identity and JSON integer typing.
Reader work and byte limits, SQLite progress and row charging, and classic
admission exhaustion before the cancellation reserve also require separate
evidence on the corresponding runtime paths.

### Result-stage lookup

Run the same pinned TLC command for `lookup.cfg`, `negative-promotion.cfg`
and `negative-lookup.cfg`. The independent `LookupSpec` follows a changing
audit ID. Installation and native writes publish a checked key atomically.
Plain SQL dirties the key or removes the association when the stage leaves.
A dirty read uses the current physical value. A writer may intervene after
selection. `PutReturn` orders tagged insertion against a registration.
`StageReturn` and `FreshClaim` each check physical absence and native
custody again. A disjoint entry leaves the path open. A later hit cannot
undo a committed claim. This cut permits fresh selection for an eligible
plain return after a veto. Fair progress assumes release of the competing
registration, lasting physical absence and sufficient read budget. The controls
allow a stale promotion or consume a selection without a fresh check.
SQL shape, byte decoding, real transaction rollback and physical limits
still require the native keeper.
