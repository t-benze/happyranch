# Memory consent and Test ordering

[Server contract](../../2026-12-27-memory-connection.md). Review evidence for
THR-438 and THR-386. No automatic sends, indexing, history or startup changes.

`Start` allocates a latest ticket and drops previous proof. `Return` may
complete in either order. Cancellation and failure cannot create proof.
A binding represents one exact checked destination, provider, model, width and
credential within one loaded org. `Restart` loses the review. An old completion
can still arrive in the model. `CurrentOnly` rejects stale or reused authority.

`Publish` represents the writer's successful revision check and atomic replace.
Confirm requires the current proof. Only addition, removal and disable use
`Edit`. An invalid or stale submission, failure before replace, abandonment,
or a note edit leaves durable state unchanged. Loss of the reply after replace
leaves the committed state visible on reload. `Write` advances the creation
sequence. `FreshGrant` checks retained agents keep their boundary and identity
and newly selected or switched agents get the current cutoff and a fresh ID.

## Reproduce

Use the [pinned TLC 2.19 jar](../task-lifecycle/README.md) from the official
v1.7.4 release in task scratch. Run here with a fresh state directory per case.

```bash
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TMPDIR/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TMPDIR/final-states-current" -config current.cfg MemoryConsent
```

Replace both occurrences of `current` with `stale` or `reuse` for the negative
controls. OpenJDK 21.0.13.1, one org, two agents, two connection identities,
at most two Tests, four revisions, two note creations and one restart.

| Configuration | Exit | Generated / distinct | Depth | Observation |
| --- | --- | --- | --- | --- |
| current | 0 | 112643 / 23868 | 12 | No invariant error. Queue empty. |
| stale | 12 | 37 / 31 | 4 | Test 1 starts, Test 2 starts, Test 1 finishes. Ignoring the ticket installs proof 1 against ticket 2. |
| reuse | 12 | 2984 / 1261 | 7 | Confirm A at one, Test and confirm two. Keeping A’s original grant reuses generation 1 at revision 2. |

An initial reuse control failed to detect the error. Parenthesizing the
entire next-state Boolean prevents the observation from excluding the faulty
transition. Both negative results above use the corrected model.

These are bounded safety checks. The model abstracts filesystem durability,
OS service behavior, network transport, cryptography, the exact creation count
per workspace and cross-installation isolation. It assumes current revision
and binding checks for submitted commands. There is no fairness or eventual
delivery claim. Queues, retry, purge and launch need separate modeling when
implemented. No new CI gate.
