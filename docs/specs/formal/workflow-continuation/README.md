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
The original model and its liveness exceptions remain unchanged.

Use the pinned jar/Java command documented in
[task lifecycle](../task-lifecycle/README.md#run-tlc), replacing the module with
`WorkflowContinuation` and config with `current.cfg` or `negative-return.cfg` / `negative-sum.cfg`,
and a distinct task-scratch metadir. The negative config must violate
SourceFinalOnly when a member return completes its source. TLC results belong in
the PR/task evidence, not a new CI gate; the bounded renewal is recorded in
[RESULTS.md](RESULTS.md).

## Shutdown notice delivery

Use the same pinned command and a fresh metadir for each configuration below.
The original batch specification keeps the new manager state inactive. Two
smaller specifications reuse its membership, carrier, inbox and consumption
variables with explicit ordering and no symmetry reduction.

* `delivery.cfg` starts after source release. H stands for a full page of 32
  lower Held keys. F is the only higher key. Expiry publishes F while Stop
  stays stuck, either before admission or after the immutable H snapshot.
  The manager retains H in a genuine wait. Each original retires and loses
  the volatile wake before reopen. Rediscovery and admission alternate two
  SID labels. Only the immediately preceding committed wait on the full
  retained page permits a seek. A short F page stays short. The manager
  reports the failure, consumes F once and sees H again.
* `negative-prefix.cfg` changes only selection to start at the lowest key.
  The temporal witness must miss F despite repeated queue service.
  `trace-early.cfg` and `trace-late.cfg` negate reachability of the final
  wrap to obtain example traces for both orders.

`Expire` abstracts the Failed outcome and addressed notice commit.
`Preliminary` prepares without a live read while the old SID and page
remain unchanged. Both manager scenarios require the preliminary prompt
to omit the page. In `negative-preclaim.cfg`, requiring a current delivery
at that point prevents the manager from reaching admission.
`BindPage` represents `retained_wait_cursor` and `admission_delivery`.
It treats the staged page, native claim and live recipient check as one
committed admission. The private runtime cases also check rollback.
`Prompt` reads the stored delivery even after interruption. `Report`
represents the manager reporting Shutdown unconfirmed and `CommitWait`
records the result and receipt together. SID labels distinguish adjacent
sessions only. The model assumes intact authenticated records, a fixed
audience and positive retirement. It abstracts SQL, receipt bytes, the
runtime clock and the contents of prompts and reports.

Weak fairness applies to expiry and eligible service. At each stage only
one service step can progress. An optional interruption before a prompt
cannot recur in that admission. The trace requires eventual availability
of the manager, queue and writer. It gives no real-time bound and makes no
assumption that Stop returns.

### Last pending failure

`sole.cfg` removes H and starts with an admitted empty page. The timer can
win before the first done check, between refusal and correction, or after
a wait on the unfinished run. `RefuseDone` changes only client control flow.
`CorrectWait` records the same SID's wait with no consumption. It represents
a wait on the active run before failure, or an explicit empty wait for an
unseen pending failure after it. `SoleAdmission` uses pending keys first,
then allows the final decision turn after consumption without creating
another notice. `AcceptDone` represents a genuinely satisfied independent
goal. Terminal replay is read-only. The stale mutation in
`negative-stale.cfg` drops only the pending check.

These predicates follow `WorkflowContinuation.callback_uncommitted` and
`observe_dependencies`. One optional Pause blocks enqueue and admission,
including an already queued claim. Expiry stays enabled. The liveness check
assumes eventual Resume if paused and the same eligible principal. It does
not assume an outcome for an unresolved goal.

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

### Initiator waiting on a job

Use the same pinned command with `job-wait.cfg`, `negative-job-header.cfg`
and `negative-job-wake.cfg`. Start with a released batch. Session 1 either
resumed from A and B before adoption or still owns running job C.
Session 2 receives F alone. In the first history it reports and consumes F.
In the second it blocks without consuming F. C can finish on either side
of that park. A lost hint or rolled-back claim leaves the original wait
available for rediscovery. Session 3 receives both F and the C header.

`JobAdmission` abstracts a winning claim, binding and journal as one step.
`receipt` identifies the SID that got the native receipt. The writer tests
check its integer audit ID. `JobLoss` permits one loss before commit.
`JobSafety` checks the header owner, stable page and result-bound
consumption. `JobHandled` assumes eventual terminal C, eligible service
and eventual Resume after an optional Pause. The model abstracts queue
contents, job execution and the individual writes inside a transaction.
