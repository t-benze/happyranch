# Scheduled root acceptance

This model covers the race between an admitted callback, a fresh callback and
the runner's terminal write. One source represents a single wake or up to two
schedule occurrences. The second can follow a failed series attempt with no
increase in successful dispatch count. A changed owner, registry, admitted
input or occurrence invalidates the first request.

* `Prepare` represents final selection in `occurrence_writer`. The private
  write set contains one schedule root or the successful prefix of three wake
  routines. A caught routine error rolls back just that savepoint. A tail
  has no IDs. Work in progress is invisible to independent readers.
* `Commit` makes roots, source links, outcome and ordered receipts visible in
  one transition. `Abort` discards everything. A late tail or consumed replay
  leaves state unchanged. The scheduler's claim and runner start precede
  this boundary.
* `stages` represents already masked content identified by the winner, ordered
  IDs, revision and branch. A failed replace leaves this evidence. `Publish`
  either publishes the latest committed winner or rejects stale or orphaned
  input. A newer occurrence may begin before repair.
* `Crash` loses the private transaction and RAM queue at any point, retaining
  files. One `Sweep` repopulates the fresh queue from pending IDs before
  repair. `Claim` consumes a pending ID once. The model allows arbitrary
  delivery order and stuttering. It checks safety, without assuming eventual
  publication, a working disk or a live worker.

`Exact` checks root/link equality, one outcome per slot, receipt shape and
snapshot freshness. `SafeFile` checks provenance and recoverability.
`Delivery` checks pending-only dispatch and exact cold redelivery. Calendar
math, SQLite locking, producer history, audit payloads, masking bytes and the
order and number of actual puts are checked at the Python boundaries in
`scripts/test_todo_scheduler.py` and `scripts/scheduled_spawn_cases.py`.

## TLC evidence

Use the [pinned jar](../task-lifecycle/README.md#run-tlc) and a fresh absolute
task scratch directory. From this folder run the following commands.

```sh
for fault in none early stale tail unbound; do
  sed "s/\"none\"/\"$fault\"/" scheduled.cfg > "$TASK_TMP/$fault.cfg"
  rc=0
  /usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TASK_TMP/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TASK_TMP/states-$fault" -config "$TASK_TMP/$fault.cfg" ScheduledSpawn || rc=$?
  echo "$fault exit $rc"
done
```

TLC 2.19 (5a47802), Java 21.0.13.1, 2026-12-31. Negative controls each
produced the intended counterexample. These checks are review evidence only.

| Fault | Generated | Distinct | Depth | Exit | Result |
| --- | ---: | ---: | ---: | ---: | --- |
| none | 11958 | 3718 | 14 | 0 | Complete, no violation |
| early | 10 | 7 | 2 | 12 | Exact, premature root |
| stale | 211 | 90 | 4 | 12 | Exact, stale admission |
| tail | 187 | 93 | 4 | 12 | Exact, duplicate outcome |
| unbound | 396 | 224 | 5 | 12 | SafeFile, orphan publication |
