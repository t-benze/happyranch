# Direct Connect generation ownership

A ledger belongs to a runtime root. Reopening that root creates a fresh
serving generation. The model bounds this to two roots and three generations,
including same-root replacement and a return to the original root.

* `Acquire` selects one eligible pending projection or immutable retry from
  the serving ledger. The single outstanding operation represents any reader
  that must prevent replacement. `Cancel` loses the waiter. Only `Return`
  releases the reader. An unsuccessful attempt can leave the item pending.
* `Barrier` represents the final check in `_begin_attachment_swap`. Before
  retirement the route may reopen admission unchanged. After retirement it
  either adopts a complete generation or stays fenced. The ledger of each
  root survives every switch.
* Shutdown closes admission before draining. `OwnsWork` requires the original
  generation and an open or draining phase until return. `OnlySelectedWrites`
  excludes a commit on another generation.

The model assumes existing eligibility, conformance, profile fencing and
ledger transactions. It checks safety of selection and retirement. It does
not model retry limits, simultaneous writers, crash durability or liveness.
The standalone profile tests exercise the Python routes and actual thread
completion. TLC is review evidence outside CI.

Run from this directory using the [pinned v1.7.4 jar](../task-lifecycle/README.md#run-tlc)
in private scratch. Use a fresh state directory for each configuration.

```sh
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TMPDIR/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TMPDIR/states-current" -config current.cfg DirectConnect
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TMPDIR/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TMPDIR/states-negative" -config negative.cfg DirectConnect
```

On 2026-12-28, TLC 2.19 with OpenJDK 21.0.13.1 completed the current
configuration with exit 0, 961 generated states, 440 distinct, depth 15
and no errors. The negative control allows replacement on waiter cancellation
and violated `OwnsWork` at Acquire → Cancel → Barrier (exit 12, depth 4).
