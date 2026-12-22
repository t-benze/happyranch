# Thread session invalidation on a provider change

This finite safety model covers one active preparation and one participant
pair in a running daemon. `generation` is a ghost variable recording edits.
There is no generation column. Values 0, 1, 2 represent A, B and A again.
Initially the pair is absent or belongs to A. `Read` represents
`ThreadPreparation.begin_selection` before reading the definition.

`Bootstrap` begins exclusion before workspace effects. `Compensate` covers
bootstrap errors and failures to reread or render the definition. `Restored`
requires proof of complete restoration. `FailedRestore` retains uncertainty.
`Enter` and `SameSelection` continue that writer or start a save directly.
`Lease` enters the canonical mutation. `Refused` includes proof of no effect.
`Residue` covers a durable lease or prepared journal before entry returns.
`SettleEntry` keeps selection blocked in that case. An owned journal after
entry is expected until publication.

`SameWrite` can replace bytes without a session reset. `Published` leaves
owners valid. `FailedPublication` holds the writer even without a reset.
`Settle` permits another save or selection only after successful settlement.
`ColdHold` represents startup refusal on durable uncertainty after local state
is lost. There is no automatic recovery from that hold.

For changing saves, `Cancel` marks a request cancelled
while the operation drains. Both pending and cancelled requests can reach
`Reset`, which commits the reset and keeps the fence until `Finish` marks old
owners stale. Only successful publication and settlement
permit `Finish`. `Hold` covers failed publication after reset.
Cancellation after settlement has no further effect on the selection.
`Rollback` begins compensation, including after a failed transaction acquisition.
Cancellation during restoration stutters while the shielded operation drains.
`Failure` moves to settlement after proven restoration or holds on uncertainty. Lost commit receipts are abstracted by the fenced
state, which permits no further use of the pair.
`Launch` models the locked commit including a possible retry. `Complete`
overapproximates a save, clear or eviction, even repeatedly. `Release`
represents retirement of the live owner. A later preparation can read afresh.

`Safe` forbids releasing a writer with unresolved entry effects. It also
forbids launch and session mutation by a stale owner, including after
two edits. `Fenced` excludes new reads, launches and mutations during a write
or an uncertain outcome. Only the existing writer can continue from workspace
setup to canonical entry.
Rejected requests stutter. The model abstracts invocation
checks, timeouts, watermarks, file ownership and the database transaction.
It proves neither crash recovery nor liveness. Terminal stuttering is allowed.

Run in this directory with the [pinned TLC 2.19 jar](../task-lifecycle/README.md#run-tlc)
in private scratch and fresh state directories.

```sh
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TMPDIR/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TMPDIR/states-current" -config current.cfg ProviderResume
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TMPDIR/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TMPDIR/states-unsafe" -config unsafe.cfg ProviderResume
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TMPDIR/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TMPDIR/states-unsafe-bootstrap" -config unsafe-bootstrap.cfg ProviderResume
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TMPDIR/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TMPDIR/states-unsafe-same" -config unsafe-same.cfg ProviderResume
```

The current model generated 1,119 states, 396 distinct, depth 18, exit 0.
The three negative controls each exit 12. The original disabled guard permits
a retry after failed restoration and violates `Fenced`. With the guard enabled,
`unsafe-bootstrap` releases after `Bootstrap → Compensate → FailedRestore`
and `unsafe-same` releases after `SameSelection → SameWrite → FailedPublication`.
Both violate `Safe`. The model abstracts physical drain during setup and
unchanged writes as stuttering. The separate manager audit and response errors
do not change session state and are outside the model.
