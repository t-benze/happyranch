# Memory index ordering

[Server contract](../../2026-12-27-memory-connection.md#per-agent-index).
THR-386 review evidence for C06–11. One representative accepted note, one
grant with one removal and a fresh replacement, one invalidation, one
restart, one observed retry and two abstract ticks. A second retry and
third send are available to fault controls. Unaffected agents and entries
compose independently in the model. The implementation tests cover shared
capacity and mixed batches.

`Send` is the authenticated write. `Return` is publication after receipt.
`Stop` invalidates pending work. `Retry` consumes a known failure.
`Invalidate` abstracts revision, access or screening loss. `Revoke` removes
authority before cleanup. `Restore` represents identical settings with a
fresh grant. `Restart` invalidates outstanding work while preserving committed
results and revocations. `Choose` and `Use` separate a usable candidate
from a subsequent consumption. The deadline pressure models a future caller.
It makes no claim about launch behavior or measured task latency.

Weak fairness applies only to `Tick` and `Purge`. A continuously enabled
clock advances and cleanup eventually has available storage and an owner
opportunity. No successful provider reply, recovery or new consent is assumed.
Bounded fallback means two clock advances at most. It imposes no real-time
bound on their scheduling. The model abstracts OS custody, bytes, filesystem
atomicity, native cancellation, provider behavior and CPU time.

Use the [pinned TLC 2.19 jar](../task-lifecycle/README.md), OpenJDK
21.0.13.1 and a fresh scratch directory per configuration. From here run

```bash
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TMPDIR/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TMPDIR/states-current" -config current.cfg MemoryIndex
```

Replace both occurrences of `current` with each control name. Results are
bounded design checks outside CI.

| Config | Exit | Generated / distinct | Observation |
| --- | --- | --- | --- |
| current | 0 | 1846 / 696 | Depth 13, queue empty, no error |
| dispatch | 12 | 16 / 15 | Stop then Send violates CurrentOnly |
| publish | 12 | 48 / 37 | Send, Stop, Return violates CurrentOnly |
| retry | 12 | 575 / 266 | Two failures consume a retry twice, violating NoReplay |
| replay | 12 | 6 / 6 | Restart leaves a queued attempt, violating NoReplay |
| restore | 12 | 25 / 22 | Revoke and restore reuse the old permit |
| use | 12 | 300 / 154 | Send, Return, Choose, Invalidate, Use accepts a stale candidate |
| purge | 13 | 1466 / 576 | An invalidated result survives revoke, restoration and restart forever |
| deadline | 13 | 588 / 298 | A stopped, restarted lookup stutters without fallback |
