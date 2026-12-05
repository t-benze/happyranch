# Queue publication while a retry writer owns the DB lock

Issue #2033 / TASK-20663. `Put` maps to `_publish_on_loop` holding the
queue admission mutex across raw insertion and the receipt. `Timeout` uses
that same mutex to record a definite refusal before insertion. `Return` maps
to the publisher observing the receipt before `admit_retry_feedback` releases
its DB lock and SQLite writer reservation. No feedback/claim write is moved.
A timeout leaves the existing durable PENDING feedback eligible for startup
rediscovery. `loopBlocked` represents the old synchronous loop-side DB waiter;
the breaker fix instead waits on a worker thread. Both initial states must let
the holder return, including when the loop cannot run its queued callback.

The finite model checks refusal without late insertion, at most one insertion,
truthful positive receipts, and eventual holder return under weak fairness of
the timeout and return actions. The negative config permits a refused callback
to insert and must violate NoLatePut. SQLite validation, process crashes, queue
shutdown, OS thread starvation and unrelated synchronous route handlers are
outside this model. Queue critical sections are atomic and DB-free: no external
generation publisher runs under that mutex. TLC is review evidence, not CI.

Use the pinned jar/scratch recipe in `../task-lifecycle/README.md`, then run
from this directory (separate metadirs for each configuration):

```sh
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TASK_TMP/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TASK_TMP/queue-current" -config current.cfg QueuePublication
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TASK_TMP/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TASK_TMP/queue-negative" -config unsafe-late-put.cfg QueuePublication
```

Observed with pinned TLA+ 1.7.4 jar SHA-256
`936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88`:

| Configuration | Exit | Result |
| --- | --- | --- |
| current.cfg | 0 | 13 generated, 10 distinct states; depth 4; invariants and eventual return hold |
| unsafe-late-put.cfg | 12 (expected) | NoLatePut violated: Timeout(refused) followed by Put inserts one item |
