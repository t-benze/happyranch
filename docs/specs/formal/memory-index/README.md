# Memory index ordering

[Server contract](../../2026-12-27-memory-connection.md#per-agent-index).
THR-386 design evidence for C01 and C04–11. TLC starts with one reviewed
version, either first work or an explicit rebuild of one current success.
It explores up to two overlapping audited edits before admission, one
grant removal and restoration, one invalidation, one restart, one observed
retry and two abstract ticks. A second retry and third send are available
to fault controls. Other entries and agents compose independently here.
The ASGI and TLS tests exercise mixed batches and shared limits.

* Two exact writes can link to the tracked predecessor before enqueue.
  The model assumes these stamps belong to one authorized chain. An
  unproved edit, loss of access or matching secret is an invalidation.
* A key read may remain in `opening` forever. Revoke can still commit.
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
| current | 0 | 12830 / 4176 | Depth 19, queue empty, no error |
| dispatch | 12 | 610 / 283 | Stop after preparation, then Send |
| publish | 12 | 1725 / 663 | Stop after validation, then Return |
| screen | 12 | 612 / 286 | Invalidate after preparation, then Send |
| credit | 12 | 1727 / 666 | Invalidate after validation, then Return |
| key | 12 | 96 / 64 | Revoke leaves the grant live during OpenKey |
| chain | 12 | 75 / 53 | Two linked edits lose the latest enqueue |
| replace | 12 | 9 / 9 | Enqueue erases the current success |
| retry | 12 | 5781 / 2044 | Two failures consume the same retry twice |
| replay | 12 | 7 / 7 | Restart queues work without a new review |
| restore | 12 | 31 / 27 | Revoke and restore reuse the old permit |
| use | 12 | 225 / 128 | Choose, Invalidate, Use accepts a stale candidate |
| purge | 13 | 7490 / 2646 | A revoked retry result survives restoration forever |
| deadline | 13 | 5204 / 2217 | Restart and restoration allow indefinite stuttering without fallback |
