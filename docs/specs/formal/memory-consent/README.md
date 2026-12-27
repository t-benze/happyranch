# Memory consent and Test ordering

[Server contract](../../2026-12-27-memory-connection.md). Review evidence for
THR-438 and THR-386. No automatic sends, indexing, history or startup changes.

`Start` represents a Test claiming the slot at the current revision.
`Stale` represents a rejected prior revision. `PreserveReview` checks it
leaves an outstanding proof intact. `Send` represents
the first authenticated write after resolution and TLS. `CurrentSend` checks
that this transition still owns the ticket, boot and revision. A pending
request can remain unsent forever. A sent request can `Return` after another
Test or a change. `CurrentOnly` rejects stale or reused proof. A binding
represents one exact destination, provider, model, width and credential
within one loaded org. `Restart` loses the review and unfinished save.

`Stage` holds the review lock across temporary sync. `Write` may still advance
the note sequence. `Queue` dispatches the final operation. `Cancel` covers
an abort, disconnect or expiry before rename. `Claim` tests the cancellation
flag and observed allocator under the writer gates. It excludes other
writes until `Publish` commits or `Discard` drains a failed operation.
Earlier staging failures go straight to `Discard`. `NoCancelledSave` checks
that cancellation before the claim prevents publication. A subsequent lost reply or directory sync error leaves this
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
| current | 0 | 627724 / 181622 | 26 | No invariant error. Queue empty. |
| send | 12 | 35 / 27 | 4 | Start Tests 1 and 2. Sending 1 violates CurrentSend. |
| cancel | 12 | 1098 / 577 | 6 | Stage, queue, cancel, claim and commit disable. NoCancelledSave fails. |
| inventory | 12 | 5391 / 2299 | 9 | Write after staging. Publishing the old cutoff violates FreshGrant. |
| layout | 12 | 5926 / 2638 | 8 | An ambiguous layout produces a stable wrong cutoff. FreshGrant fails. |
| revision | 12 | 6966 / 2986 | 9 | Disable, obtain fresh proof, then clear it on a rejected old Test. PreserveReview fails. |
| stale | 12 | 163 / 116 | 5 | Start and send 1, start 2, accept reply 1. CurrentOnly fails. |
| reuse | 12 | 55204 / 20723 | 15 | A switch keeps generation 1 at revision 2. FreshGrant fails. |

These are bounded safety checks. The model abstracts filesystem durability,
OS service behavior, network transport, cryptography, the exact creation count
per workspace and cross-installation isolation. It assumes current revision
and binding checks for submitted commands. The model separates the observed active sequence from the proposed
cutoff. Only an active layout can supply a new cutoff. The layout control
allows a legacy maximum one above or below the allocator even when no
writer intervenes. The inventory control admits movement after staging.
Filesystem witnesses, gate latency, proof lifetime and slow request
ordering require executable checks.
A failed rename is a discard. Post-commit reconciliation adds no state. There is no fairness or eventual
delivery claim. Queues, retry, purge and launch need separate modeling when
implemented. No new CI gate.
