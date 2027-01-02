# When a failed repository request can finish

The first writer holds the gate, and a waiter already has a reservation.
Only the two qualifying refusals with positive proof can write a paired
failure and settlement. The model collapses the admission prerequisites
into `ready`. This covers the original error, stable effects, process
closure, no cancellation, successful naming and confirmed compensation.
`claimAttempt` includes a denied claim. The waiter may finish before
the original terminal commit. Neither writer can settle the other's ID.

Restart may happen at any step. It uses only committed native lifecycle
states. Other startup holds are outside this model. Aborted persistence
leaves the reservation active. A lost acknowledgement preserves the
committed pair and live ownership until process exit. The model checks
safety. It does not prove process exhaustion, filesystem contents, SQLite
atomicity or eventual progress.

Run from this directory with the [documented jar and checksum](../host-cleanup/README.md).

```bash
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TMPDIR/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TMPDIR/states-current" -config current.cfg RepoFailure
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TMPDIR/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TMPDIR/states-bare" -config bare.cfg RepoFailure
```

TLC 2.19 generated 218 states and found 126 distinct states at depth 7
with no invariant violation (exit 0). The negative control commits
settlement without the failure action and violates `Atomic` (exit 12).
