# Attachment Save lifecycle model

## P22 native sign-in

`NativeSignIn.tla` models cancellation generations, persistence before use,
one refresh in flight, a durable pending marker before sending, and deletion
after a lost refresh reply or restart with pending custody. It deliberately
abstracts HTTP, Keychain ACLs/consent and real clocks; source review and future
Mac execution must qualify those. The P22 edit boundary keeps the model here.
Use the pinned command below with `NativeSignIn.cfg NativeSignIn`.
Pinned TLC 2.19 / OpenJDK 21.0.13.1, one worker/fp 0/seed 1/512 MiB:
exit 0, four invariants, 43 generated / 27 distinct states, depth 14,
empty queue. Receipt: dev_agent `output/TASK-21431/tlc-signin.txt`.
This finite result never proves Swift behavior.

The TASK-20607 file boundary permits app/mac and excludes docs/specs/formal;
this model therefore lives here instead of the general coding-practice location.
It models direct native cancellation wakeup, folder release, no new GET after
close, a publishing winner completing reconciliation, and bounded retry admission.
Two reads stand for a multi-slice Save. Weak fairness assumes native work that
is enabled eventually executes. It does not assume any main run-loop callback.

It does not model OS calls, checksums, filesystem identity, memory or real time;
those require the native tests and qualification. Review must assess the model
and actual Swift together; a logical result is not Mac acceptance.

## Author result (TASK-20611)

The repository's official pinned TLC v1.7.4/2.19 jar verified SHA-256
`936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88`.
OpenJDK 21.0.13.1, one worker, fp 0, seed 1, 512 MiB heap, private task temp
and state directories: exit 0, no error, 182 generated / 112 distinct states,
depth 15, empty queue. All four invariants and ShutdownEnds were checked.
Receipt: dev_agent `output/TASK-20611/tlc.txt`.

From this directory, using that verified jar in task scratch:

```sh
/usr/bin/java -XX:+UseParallelGC -Xmx512m -Djava.io.tmpdir="$TASK_TMP" -cp "$TASK_TMP/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TASK_TMP/states" -config AttachmentSave.cfg AttachmentSave
```

## Round 2 bridge identity model (TASK-20616)

`AttachmentBridge.tla` bounds three operations, two request IDs and two documents.
It explores cancel/target retirement, document retirement, publication and late
completion with ID reuse across documents. It checks one live operation, a
findable active operation, per-document ID uniqueness and retention of a
publishing winner. Target retirement never clears the document ID set.
It abstracts native decisions/file/network work; it does not prove their runtime.
Use the same pinned command with `AttachmentBridge.cfg AttachmentBridge`.

Pinned TLC 2.19, one worker/fp 0/seed 1/512 MiB: exit 0, all four
invariants checked, 2678 generated / 1292 distinct states, depth 10.
Receipt: dev_agent `output/TASK-20616/tlc-bridge.txt`. Logical model only.

## P3-B media ownership

`AttachmentMedia.tla` explores two representative registration slots, one read
and one replaceable pending request per slot, two document/target generations,
retirement and draining before reuse. Retired workers keep their slots until
drained. It checks bounded ownership, no queued retired request and no stale
delivery. Production uses four slots. This is a finite logical model, not proof
of WebKit callbacks, network cancellation or memory eviction. Use the same pinned
command with `AttachmentMedia.cfg AttachmentMedia`; native acceptance remains
the manager's app-scheme run. It also explores two per-owner seek revisions;
a read from an older intent drains without delivering. Pinned TLC 2.19,
one worker/fp 0/seed 1/512 MiB: exit 0, 20,274 generated / 5,138 distinct states,
depth 17, no error. Receipt: dev_agent `output/TASK-21133/tlc.json`.

The updated `AttachmentSave.tla` also includes a cancellable pre-GET bootstrap
phase. Blocked lookup cannot require a UI callback to end the Save. Pinned TLC
with the same options: exit 0, all four invariants plus ShutdownEnds checked,
188 generated / 115 distinct states, depth 16 (`output/TASK-20616/tlc-save.txt`).
