# Thread session invalidation on a provider change

This finite safety model covers one active preparation and one participant
pair in a running daemon. `generation` is a ghost variable recording edits.
There is no generation column. Values 0, 1, 2 represent A, B and A again.
Initially the pair is absent or belongs to A. `Read` represents
`ThreadPreparation.begin_selection` before reading the definition. `Enter`
sets the pending flag in `_SelectionWrite.begin`. `Lease` represents successful
entry into the canonical mutation. `Refused` includes the proof of no effect
and normal settlement before releasing pending for each of the three writers.
For a switch this includes bootstrap restoration. `Residue` represents a
durable lease or prepared journal before entry returns. `SettleEntry` keeps
selection blocked in that case. An owned journal after `Lease` is expected
until publication. `Cancel` marks a request cancelled
while the operation drains. Both pending and cancelled requests can reach
`Reset`, which commits the reset and keeps the fence until `Finish` marks old
owners stale. Only successful publication and settlement
permit `Finish`. `Hold` covers failed publication after reset.
Cancellation after settlement has no further effect on the selection.
`Rollback` begins compensation, including after a failed transaction acquisition.
Cancellation during restoration stutters while the shielded operation drains.
`Failure` releases the fence only after proven restoration and writer settlement,
or holds it on uncertainty. Lost commit receipts are abstracted by the fenced
state, which permits no further use of the pair.
`Launch` models the locked commit including a possible retry. `Complete`
overapproximates a save, clear or eviction, even repeatedly. `Release`
represents retirement of the live owner. A later preparation can read afresh.

`Safe` forbids releasing a writer with unresolved entry effects. It also
forbids launch and session mutation by a stale owner, including after
two edits. `Fenced` excludes new reads, launches and mutations during a write
or an uncertain outcome. This includes `Enter` and `SameSelection`, an identical
or sparse save that can write the file and success audit without changing the
modeled generation. Rejected requests stutter. The model abstracts invocation
checks, timeouts, watermarks, file ownership and the database transaction.
It proves neither crash recovery nor liveness. Terminal stuttering is allowed.

Run in this directory with the [pinned TLC 2.19 jar](../task-lifecycle/README.md#run-tlc)
in private scratch and fresh state directories.

```sh
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TMPDIR/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TMPDIR/states-current" -config current.cfg ProviderResume
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TMPDIR/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TMPDIR/states-unsafe" -config unsafe.cfg ProviderResume
```

Current generated 462 states, 168 distinct, depth 14, exit 0. With the
guards disabled, the negative control generated 41 states, 22 distinct,
exit 12. Enter → Residue → SettleEntry releases a writer with unresolved
publication state and violates Safe. Repeating the unsafe command with
`-continue` and a fresh state directory also shows violations of Fenced
and stale launches. That diagnostic run exits 0 despite reporting violations.
