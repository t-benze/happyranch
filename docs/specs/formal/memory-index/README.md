# Memory index ordering

[Server contract](../../2026-12-27-memory-connection.md#per-agent-index).
THR-386 design evidence for C01 and C04–11. TLC starts with one reviewed
version, either first work or an explicit rebuild of one current success.
It explores one handoff with up to two overlapping audited edits, one
grant removal and restoration, one invalidation, one restart, one observed
retry and two abstract ticks. Edits precede any retry. At most three sends
cover a predecessor, its latest successor and one explicit retry. The
retry fault also permits a second retry. The model tracks one note in
one grant at a time. The ASGI and TLS test `test_timeout_during_history`
checks actual two-item batch membership, screening order and cold credit.
It queues the PUT before settlement and also holds the second request
open after a deadline or HTTP 504.

* The first `Edit` clears old credit and any selected lead. It can
  interrupt review or pending work through staging. `priorSends` starts
  at −1 and records whether the obsolete revision reached the wire (0 or
  1). The second linked edit inherits the same evidence. `NoReplay`
  bounds sends separately before and after this handoff.
* For pending work, `RetireOld` represents the exact obsolete attempt
  exiting after audit. `Poll` can transfer the stale row's evidence to
  the live receipt before retirement (`polled`) or after it (`retired`
  to `receipt`). Either order preserves the opportunity for `Enqueue`.
  If admission wins first, old completion has no effect. The model assumes
  one exact stamp and attempt chain for this agent, grant and note.
  `CancelAdmission` abandons the PUT. Stop, grant
  loss, invalidation or restart ends continuity. An untracked rewrite,
  lost access or a matching secret counts as invalidation.
* After a send and audit, `LoseProof` can record a known timeout while
  settlement is pending, or ledger loss after a poll and retirement.
  `Enqueue` then leaves the edit unfinished. `NoReplay` checks that the
  send count stays at the predecessor's count. Each fault admits the
  edit despite one of those conditions and reaches a second `Send`.
  The model abstracts the timeout as a single observation, combines
  pending phases after audit and represents the writer's missing-file
  result directly. It cannot verify timers, lock queues, unrelated
  batch items or the filesystem. The route tests check those orders.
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
checks run outside CI with deadlock checking off. The current run checks
`CurrentOnly`, `NoReplay`, `Clean` and `Bounded`. The fault controls below
produce safety (exit 12) or temporal (exit 13) counterexamples. The two
retirement traces start with Enqueue, OpenKey, Prepare and Send. Both
end with one send and a lost successor. The poll variant first records
retirement, then loses that evidence on Poll.

| Config | Exit | Generated / distinct | Observation |
| --- | --- | --- | --- |
| current | 0 | 80573 / 19404 | Depth 26, queue empty, no error |
| timeout | 12 | 20138 / 5443 | Send, Edit, timeout before settlement, then a second Send |
| missing | 12 | 33221 / 8787 | Send, Edit, RetireOld, Poll, ledger loss, then a second Send |
| dispatch | 12 | 2009 / 734 | Stop after preparation, then Send |
| publish | 12 | 6928 / 2037 | Stop after validation, then Return |
| screen | 12 | 2011 / 738 | Invalidate after preparation, then Send |
| credit | 12 | 6930 / 2041 | Invalidate after validation, then Return |
| key | 12 | 197 / 121 | Revoke leaves the grant live during OpenKey |
| mutex | 12 | 57 / 45 | BeginRead, Revoke leaves the grant live |
| poll | 12 | 312 / 166 | Edit, Poll loses the sole ledger anchor, Enqueue loses the edit |
| retire | 12 | 6872 / 2022 | Send, Edit, RetireOld loses proof, Enqueue loses the successor |
| retirePoll | 12 | 10430 / 2936 | Send, Edit, RetireOld, Poll drops proof, Enqueue loses the successor |
| chain | 12 | 120 / 79 | Two linked edits lose the latest enqueue |
| replace | 12 | 11 / 11 | Enqueue erases the current success |
| retry | 12 | 26785 / 7144 | Two failures consume the same retry twice |
| replay | 12 | 7 / 7 | Restart queues work without a new review |
| restore | 12 | 41 / 38 | Revoke and restore reuse the old permit |
| use | 12 | 445 / 227 | Choose, Invalidate, Use accepts a stale candidate |
| purge | 13 | 56609 / 14094 | A revoked success survives invalidation, restart and restore |
| deadline | 13 | 38802 / 11265 | Revoke, restart, invalidate, restore and stutter without fallback |
