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
and Return; result-owned delivery consumption to Drain; native done to Done.
The source's one genuine terminal transition abstracts its once-only parent wake.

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
`BindPage` represents `retained_wait_cursor` and `snapshot_delivery`.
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
