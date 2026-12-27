# Memory index ordering

[Server contract](../../2026-12-27-memory-connection.md#per-agent-index).
THR-386 design evidence for C01 and C04–11. TLC starts with one reviewed
version, either first work or an explicit rebuild of one current success.
It explores up to two overlapping audited edits before admission, one
grant removal and restoration, one invalidation, one restart, one observed
retry and two abstract ticks. A second retry and third send are available
to fault controls. Other entries and agents compose independently here.
The ASGI and TLS tests exercise mixed batches and shared limits.

* A first `Edit` clears old credit and any selected lead. Its anchor is
  the prior enrollment or a witnessed creation. `Poll` can run after
  either audit. It transfers the ledger anchor to the live receipt. A
  second exact write inherits that evidence. `Enqueue` must retain the
  latest admission opportunity while eligible. The model assumes one
  exact stamp chain for this agent, grant and note. An untracked rewrite,
  lost access or a matching secret invalidates it. Cancellation of the
  admission, grant loss or restart also ends continuity.
* `BeginRead` represents a stalled content screen, including progress
  competing with admission, transfer or receipt. The representative
  native slot stays occupied after caller cancellation until `Retire`.
  Retirement has no effect on disk or sends. Other callers may proceed
  after cancellation. There is no fairness assumption for that read.
  A key read may likewise remain in `opening` forever. Revoke can still
  commit in either case. The one-slot abstraction does not check pool
  capacity, mutex internals or real timeouts.
  Preparation and response validation permit intervening changes.
  `Send` models one synchronous handoff to the authenticated transport.
  `Return` models the ledger rename after staging. Each orders atomically
  against invalidation, Stop and revoke. The model assumes cooperative
  writers and does not prove the file locks or OS scheduling.
* An existing success survives enqueue, Stop, failure and restart while
  its eligibility and grant hold. Stop fences old work. Restart abandons
  pending work. Only an observed failure can consume a retry. One retry
  models racing uses of a single proof, not a lifetime retry limit.
  Restore uses a fresh grant even with identical settings.
* `Choose` and `Use` separate selection from later consumption. Weak
  fairness applies only to deadline ticks and purge. Cleanup assumes
  storage and an owner opportunity eventually become available. Two
  ticks bound fallback without imposing a real-time scheduling bound.
  The model assumes neither provider success nor another grant. It does
  not establish launch behavior, native cancellation, process crash
  durability, key service availability or measured latency.

Use the [pinned TLC 2.19 jar](../task-lifecycle/README.md), OpenJDK
21.0.13.1 and a fresh scratch directory per configuration. From here run

```bash
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TMPDIR/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TMPDIR/states-current" -config current.cfg MemoryIndex
```

Replace both occurrences of `current` with each control name. These bounded
checks run outside CI. Each control below deliberately introduces a fault.

| Config | Exit | Generated / distinct | Observation |
| --- | --- | --- | --- |
| current | 0 | 52640 / 12618 | Depth 21, queue empty, no error |
| dispatch | 12 | 1243 / 499 | Stop after preparation, then Send |
| publish | 12 | 4634 / 1450 | Stop after validation, then Return |
| screen | 12 | 1246 / 503 | Invalidate after preparation, then Send |
| credit | 12 | 4637 / 1454 | Invalidate after validation, then Return |
| key | 12 | 119 / 78 | Revoke leaves the grant live during OpenKey |
| mutex | 12 | 54 / 41 | BeginRead, Revoke leaves the grant live |
| poll | 12 | 421 / 214 | Edit, Poll loses the sole ledger anchor, Enqueue loses the edit |
| chain | 12 | 218 / 126 | Two linked edits lose the latest enqueue |
| replace | 12 | 10 / 10 | Enqueue erases the current success |
| retry | 12 | 18310 / 5009 | Two failures consume the same retry twice |
| replay | 12 | 6 / 6 | Restart queues work without a new review |
| restore | 12 | 30 / 28 | Revoke and restore reuse the old permit |
| use | 12 | 363 / 193 | Choose, Invalidate, Use accepts a stale candidate |
| purge | 13 | 31724 / 8028 | A revoked success survives invalidation, restart and restore |
| deadline | 13 | 25916 / 7563 | Revoke, restart, invalidate, restore and stutter without fallback |
