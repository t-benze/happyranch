# Thread session invalidation on a provider change

The model covers one daemon, one agent, one live preparation, a participant
pair and one independent memory POST. The pair starts absent or belongs to A.
The history variable `generation` counts two incompatible edits, A → B → A.
No generation is stored in production. Value 3 denotes an absent pair or
owner. The runner can launch twice, including a retry.

## Publication and refusal

`Read` marks selection before the runner reads the definition. `Bootstrap`
captures the workspace and excludes new selections. The writer can also go
directly to `Enter` or `SameSelection`. Failed bootstrap or a final reread or
render failure goes through `Compensate`. Failed restoration holds the agent.

Before canonical entry, `Refused` requires proof of no effects. `Residue`
models a lease or journal whose receipt was lost. After `Lease` or `SameLease`,
`Denied` represents proven staging failure, successful profile rollback and
lease release. The writer still owes publication of the original state.
`PublishOriginal` precedes `CleanExit`. `CleanRelease` checks that a successful
exit leaves the agent usable. `ExitFailure` covers genuine uncertainty during
cleanup, publication or native settlement. A cold attachment holds on durable
uncertainty.

`SameWrite` leaves the generation unchanged. It can publish, roll back after
reconciliation or fail publication. For an incompatible change, `Reset`
commits invalidation while exclusion continues. `Finish` marks older owners
stale on release. `Hold` covers publication failure after commit. Cancellation
during physical work drains through the same transitions. Lost commit
receipts are represented by unresolved ownership.

## Contention and original return

`StartRead` and `Submit` admit the reader and the writer independently.
`ReadTick` and `Tick` represent an unrelated callback while storage is
contended. `LoopFree` requires that turn to be available. `Mark` combines
the selection check and mark. `Capture` reads the actual bytes. Readers
exclude writers across both steps through the join. `Replace` exposes the
opposite parity until commit or compensation. `Launch` checks both the
captured parity and the generation, since equal bytes after two edits
cannot restore a stale owner. The bytes control permits a writer between
mark and capture. A rollback then leaves the old pair and a wrong selector.
`CancelRead` includes refusal when a writer
won first. `JoinRead` is required before launch or owner retirement.

`batch` distinguishes registration, SQL and retirement waits. Each tick
enables an indivisible storage step. SQL includes unchanged and changed
paths. Terminal `Advance` includes the locked stale mark and removal on
successful retirement or retention on uncertainty. `JoinWriter` precedes
`Signal`. The early wake control exposes a waiter resuming before retirement.
The model identifies a successor by a new admission after signal. Actual
event identity, worker submission and deferred errors require runtime probes.

## Separate management audit

For unchanged manager edits, `Published` distinguishes success from
compensation. Only `Settle` after that success represents certain native
exit and matching retirement with no deferred error. It leaves `batch`
at `owed`. The agent is readable now. The async writer gate still prevents
another writer from submitting. `Attempt` increments the attempt count.
`Inserted` and `Rejected` represent durable success or failure including
cleanup. Neither reverses publication. Both precede `OriginalReturn`.

`Interrupt` records cancellation, with repeated requests stuttering.
`JoinWriter` delivers the recorded interruption only after return. The
original loop then signals and clears this operation's history. A successor
can submit before a woken completion retries. `AuditOrder` checks the
attempt count and disallows returning with a published or unpaid obligation.
The missing control interrupts and skips directly from owed to returned.
The duplicate control attempts again after success. The premature control
attempts at the retirement wait while the writer is still settling.

## Outstanding work

* `Returned` admits a worker for a completion. Under the DB lock it can
  apply `Complete`, refuse a revoked result, or return a writer to wait for.
  `Wait` combines the latter return and its join. No pool slot is held while
  waiting. `Signal` wakes that waiter on writer exit. Another writer can
  enter before `Retry` or before the next locked decision. `Replacement`
  models the unsafe split where that race loses the completion. `BlockLoop`
  models a synchronous contender stalling the event loop. The model uses
  writer activity as the source of contention. Runtime probes separately
  exercise the physical lock and schedule an unrelated callback.
* `Abort` during an admitted call requires `Join` before retirement, even
  after an applied effect. Repeated interruptions while draining stutter.
  Cancellation between calls can retire directly. `Custody` checks that an
  outstanding call retains an owner. `CompletionKept` rejects lost results.
  `Safe` and `Fenced` cover stale or excluded reads, launches and writes.
* `Post` advances both the durable entry and its index. Value 2 denotes no
  captured snapshot. `WithIndex` restores the captured index on successful
  compensation. The async DB lock covers workspace changes through
  publication. The model permits a POST after the last possible restore. `WinnerKept` compares the
  visible index with the latest committed entry.
* `Drainable` checks an enabled decreasing writer step and the applicable
  reply step. Without new arrivals, choose a decreasing step from each
  nonterminal writer state. Rank is at most eight. Including initial entry,
  at most nine transitions each need at most two extra steps for submission
  and tick. Add join and signal plus at most three audit steps for a bound of 32 writer
  steps on this path, excluding the optional interrupt.
  A pending reader needs at most tick, mark, capture and join. An awake
  completion can retry, decide, join and retire. These bounds describe
  reachable progress assuming returning calls and a scheduled loop and
  workers. Stuttering and repeated arrivals have no time bound.

The model abstracts file identity, SQL statements, invocation statuses,
watermarks, process lifetime and individual audit errors.
Physical failure and prompt ordering require the corresponding runtime probes.

## Reproduction

Use the [pinned TLC 2.19 jar](../task-lifecycle/README.md#run-tlc) in private
scratch. Run each configuration from this directory with a fresh state path.
Expect a counterexample for every unsafe control.

```sh
for name in current unsafe unsafe-bootstrap unsafe-same unsafe-refusal unsafe-completion unsafe-index unsafe-block unsafe-split unsafe-select unsafe-acquire unsafe-sql unsafe-retire unsafe-wake unsafe-missing unsafe-duplicate unsafe-premature unsafe-bytes
do
  rc=0
  /usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TMPDIR/tla2tools.jar" tlc2.TLC -workers 1 -coverage 1 -fp 0 -seed 1 -metadir "$TMPDIR/states-$name" -config "$name.cfg" ProviderResume || rc=$?
  echo "$name $rc"
done
```

| Configuration | Exit | Generated | Distinct | Depth | Observation |
| --- | --- | --- | --- | --- | --- |
| current | 0 | 145472 | 35652 | 65 | All invariants hold |
| unsafe | 12 | 236 | 126 | 6 | Fenced detects retry after failed undo |
| unsafe-bootstrap | 12 | 236 | 126 | 6 | Safe detects release after failed undo |
| unsafe-same | 12 | 2081 | 775 | 9 | Safe detects release after failed unchanged publication |
| unsafe-refusal | 12 | 3029 | 1070 | 10 | CleanRelease detects a hold after proven refusal and publication |
| unsafe-completion | 12 | 16308 | 4833 | 16 | CompletionKept detects retirement during unchanged publication |
| unsafe-index | 12 | 640 | 274 | 7 | WinnerKept detects a POST between capture and restoration |
| unsafe-block | 12 | 6184 | 1977 | 12 | LoopFree detects a blocked loop |
| unsafe-split | 12 | 34494 | 9015 | 22 | CompletionKept detects lost work after wake and writer replacement |
| unsafe-select | 12 | 4 | 4 | 2 | LoopFree detects synchronous selection |
| unsafe-acquire | 12 | 3 | 3 | 2 | LoopFree detects synchronous writer registration |
| unsafe-sql | 12 | 280 | 147 | 6 | LoopFree detects synchronous transaction entry |
| unsafe-retire | 12 | 260 | 139 | 6 | LoopFree detects synchronous retirement |
| unsafe-wake | 12 | 13019 | 3959 | 15 | Joined detects wake before retirement |
| unsafe-missing | 12 | 9189 | 2831 | 14 | AuditOrder detects cancellation skipping the attempt |
| unsafe-duplicate | 12 | 11802 | 3590 | 15 | AuditOrder detects a second attempt |
| unsafe-premature | 12 | 4421 | 1463 | 11 | AuditOrder detects an attempt before retirement |
| unsafe-bytes | 12 | 31316 | 8798 | 19 | Safe detects launch with a rolled-back selector |

The safe run reached selection, registration, SQL, retirement, both joins,
wait, wake, retry, cancellation, staging denial, publication of the original state,
completion arrival, memory POST, restoration, both audit outcomes and
original return. The controls use the same
transition system and each enables one escape.
