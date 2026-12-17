# One delayed task result

One manual link starts pending. `Finish` represents any of the four terminal
root statuses. The terminal signal and the periodic sweep both enter `Append`.
SQLite serializes these writers with archive, resume and audience changes.
`Change` models the slice-one triggers, including restoring the original readers
or reopening after a withholding decision.

`staged` represents a private SYSTEM insert. `Crash` rolls it back. `Commit`
publishes the message, pending claim and audit together. `Retry` checks the
durable receipt after an acknowledgement loss. `withheld` remembers a previous
decision independently of the current state. The model checks safety only.
It assumes atomic SQLite commit and omits scheduling fairness, native routing,
payload validation and the event bus.

## Author check

From this directory with the [pinned jar](../task-lifecycle/README.md#run-tlc)
under the task temporary directory, use a fresh state directory per run.

```sh
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TMPDIR/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TMPDIR/review-states" -config current.cfg TaskDiscussion
```

On 2026-12-17 TLC 2.19 on OpenJDK 21.0.13.1 exited 0 for `AtMostOne`,
`NeverAfterWithhold` and `Receipt`.

```text
Model checking completed. No error has been found.
50 states generated, 19 distinct states found, 0 states left on queue.
The depth of the complete state graph search is 6.
```

A scratch copy without the pending guard on `Append` violated
`NeverAfterWithhold` (exit 12). Restoring eligibility after a reader or archive
change allowed a result to commit despite the earlier withholding decision.
