# Workflow authoring transactions

I1b, S2a, S2b and S5a cover one org, two offline observers, one identity, two
competing edits from version 1 and retirement at either version. A writer
owns the transaction from its base check to commit or crash. The DDL stages
represent tables, indexes and guards. The five save stages represent the
definition, settings, settings operation, author operation and version.
Retirement uses two appends. Uncommitted stages remain private.

Each key denotes one fixed request. The log order encodes the version CAS
and each committed save includes its paired settings generation. The version-1 Allow, limits-only Save and Disable commands race both
edits and retirement. Each requires the expected generation and version.
Atomic checks the permitted settings prefixes and inheritance of the
latest admission, scalar cap and surviving node set. Recovery
can acknowledge an original key in any order, including after retirement.
An unsuccessful CAS, conflicting request, repeated check or already installed
apply leaves the durable state unchanged. Atomic checks one receipt per
append, no partial installation, correct base order, no competing winners,
terminal retirement and acknowledgment of the original entry. The SQLite
cases separately check byte equality, actual key conflicts, settings changes
between edits, rowid collisions, lock contention and checkpoint safety.
This finite safety model makes no liveness, file durability or scheduler claim.

From this directory with the [pinned TLC jar](../task-lifecycle/README.md)
in task scratch, use fresh state directories for each invocation.

```sh
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TMPDIR/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TMPDIR/states-current" -config current.cfg WorkflowAuthoring
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TMPDIR/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TMPDIR/states-partial" -config partial.cfg WorkflowAuthoring
```

TLC 2.19 (tools 1.7.4) checked 5,469 generated states, 1,045 distinct, depth 32, exit 0.
The negative control exposes staged writes at crash. It violated Atomic
after 28 generated states, 12 distinct, exit 12. Review evidence only.
