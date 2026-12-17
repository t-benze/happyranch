# One delayed task result

One manual link starts pending. `Finish` represents any of the four terminal
root statuses. The terminal signal and the periodic sweep both enter `Append`.
SQLite serializes these writers with archive, resume and audience changes.
`Change` models the slice-one triggers, including restoring the original readers
or reopening after a withholding decision.

`Retirement` models one participant losing access while the stored reader IDs
stay the same. The teams lock excludes delivery from archive through cleanup
or compensation. Cleanup withholds a pending link even before `Finish` and
preserves a committed result. A crash can leave the definition missing after
the lock is released. Delivery then defers until cleanup or restoration.
Compensation and restoration return the agent to active without settling.

`staged` represents a private SYSTEM insert. `Crash` rolls it back. `Commit`
publishes the message, pending claim and audit together. `Retry` checks the
durable receipt after an acknowledgement loss. `withheld` remembers a previous
decision independently of the current state. The model checks safety only.
It assumes atomic SQLite commit and omits scheduling fairness, native routing,
payload validation and the event bus.

## TLC results

From this directory with the [pinned jar](../task-lifecycle/README.md#run-tlc)
under the task temporary directory, use a fresh state directory per run.

```sh
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TMPDIR/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TMPDIR/review-states" -config current.cfg TaskDiscussion
```

On 2026-12-17 TLC 2.19 on OpenJDK 21.0.13.1 exited 0 for `AtMostOne`,
`NeverAfterWithhold`, `Receipt`, `Serialized` and `CleanupDecided`.

```text
Model checking completed. No error has been found.
288 states generated, 71 distinct states found, 0 states left on queue.
The depth of the complete state graph search is 8.
```

Allowing `Append` after an interrupted archive violated `Serialized`.
Skipping withholding during cleanup violated `CleanupDecided`. Both scratch
mutations exited 12.

An earlier scratch copy without the pending guard on `Append` violated
`NeverAfterWithhold` (exit 12). Restoring eligibility after a reader or archive
change allowed a result to commit despite the earlier withholding decision.
