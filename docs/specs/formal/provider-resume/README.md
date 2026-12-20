# Thread session invalidation on a provider change

This finite safety model covers one active preparation and one participant
pair in a running daemon. `generation` is a ghost variable recording edits.
There is no generation column. Values 0, 1, 2 represent A, B and A again.
Initially the pair is absent or belongs to A. `Read` represents
`ThreadPreparation.begin_selection` before reading the definition. `Enter`
sets the pending flag in `_session_transition`. `Cancel` marks a request cancelled
while the operation drains. Both pending and cancelled requests can reach
`Reset`, which commits the reset and keeps the fence until `Finish` marks old
owners stale. Once committed, the only writer exit is `Finish`. Propagating
cancellation after settlement has no further effect on the selection.
`Failure` restores the original selection or holds the fence on uncertainty.
`Launch` models the locked commit including a possible retry. `Complete`
overapproximates a save, clear or eviction, even repeatedly. `Release`
represents retirement of the live owner. A later preparation can read afresh.

`Safe` forbids launch and session mutation by a stale owner, including after
two edits. `Fenced` excludes new reads, launches and mutations during a write
or an uncertain outcome. The model abstracts invocation checks, timeouts,
watermarks, file ownership and the database transaction. It proves neither
crash recovery nor liveness. Terminal stuttering is allowed.

Run in this directory with the [pinned TLC 2.19 jar](../task-lifecycle/README.md#run-tlc)
in private scratch and fresh state directories.

```sh
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TMPDIR/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TMPDIR/states-current" -config current.cfg ProviderResume
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TMPDIR/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TMPDIR/states-unsafe" -config unsafe.cfg ProviderResume
```

Current generated 288 states, 101 distinct, depth 12, exit 0. With only the
model's stale check disabled, the negative control generated 93 states, 37
distinct, exit 12. Read → Enter → Reset → Finish → Launch violates Safe.
