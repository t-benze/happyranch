# Memory consent and Test ordering

[Server contract](../../2026-12-27-memory-connection.md). Review evidence for
THR-438 and THR-386. No automatic sends, indexing, history or startup changes.

`Start` allocates a latest ticket and drops previous proof. `Send` represents
the first authenticated write after resolution and TLS. `CurrentSend` checks
that this transition still owns the ticket, boot and revision. A pending
request can remain unsent forever. A sent request can `Return` after another
Test or a change. `CurrentOnly` rejects stale or reused proof. A binding
represents one exact destination, provider, model, width and credential
within one loaded org. `Restart` loses the review and unfinished save.

`Stage` holds the review lock across temporary sync. `Write` may still advance
the note sequence. The final decision checks that captured and current
sequences agree. `Finish` models cancellation (including deadline) or
discard. `NoCancelledSave` checks that a cancelled stage cannot publish.
`Publish` combines the final decision and successful rename under the
writer gates. A subsequent lost reply or directory sync error leaves this
state visible. `Confirm` needs a current proof. `Edit` covers addition,
removal and disable. `FreshGrant` checks identity and cutoff retention for
continuing agents and renewal for new or switched agents.

## Reproduce

Use the [pinned TLC 2.19 jar](../task-lifecycle/README.md) from the official
v1.7.4 release in task scratch. Run here with a fresh state directory per case.

```bash
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TMPDIR/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TMPDIR/final-states-current" -config current.cfg MemoryConsent
```

Replace both occurrences of `current` with the desired negative control below. OpenJDK 21.0.13.1, one org, two agents, two connection identities,
at most two Tests, four revisions, two note creations and one restart.

| Configuration | Exit | Generated / distinct | Depth | Observation |
| --- | --- | --- | --- | --- |
| current | 0 | 407393 / 120856 | 18 | No invariant error. Queue empty. |
| send | 12 | 35 / 28 | 4 | Start Tests 1 and 2. Sending 1 violates CurrentSend. |
| cancel | 12 | 134 / 99 | 4 | Stage, cancel, publish a disabled record. NoCancelledSave fails. |
| inventory | 12 | 1765 / 913 | 7 | Test, send, return, stage, write a note, confirm with cutoff zero. FreshGrant fails. |
| stale | 12 | 167 / 124 | 5 | Start and send 1, start 2, accept reply 1. CurrentOnly fails. |
| reuse | 12 | 26900 / 12229 | 11 | Confirm A at one, then switch to two. Keeping generation 1 at revision 2 violates FreshGrant. |

These are bounded safety checks. The model abstracts filesystem durability,
OS service behavior, network transport, cryptography, the exact creation count
per workspace and cross-installation isolation. It assumes current revision
and binding checks for submitted commands. The sequence abstracts one
coherent inventory and conservatively rejects competing writes during
staging. Filesystem change detection and scan limits need executable checks.
A failed rename is a discard. Post-commit reconciliation adds no state. There is no fairness or eventual
delivery claim. Queues, retry, purge and launch need separate modeling when
implemented. No new CI gate.
