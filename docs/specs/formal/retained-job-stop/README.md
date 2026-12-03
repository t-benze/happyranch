# Retained job Stop

`RetainedJobStop` covers explicit Stop source selection, native boot-witness
ordering, repeated proof, registration/finalizer competition, running-only CAS
and the atomic single terminal audit. `live` is actual execution liveness,
separate from `Accepts`. S precedes W and launch, but W may precede launch.
Launch can occur only in S's boot; a reboot destroys the old continuation and
its descendants. A native report stores that call's kernel boot UUID before
insertion. UUIDs never return. These premises follow the supported producers,
not wall-clock order. Missing record/current-boot evidence cannot prove death.

`Observe` maps to `_retained_job_death_proof`; `ChangeSource` abstracts record,
parent or witness identity changes. `Register` is runner arrival; `Stop` is the
synchronous recheck plus existing root-writer CAS/audit. `Finalize` is the
competing native finalizer. Refusal and audit rollback stutter. Notification
follows commit and is covered by the focused ASGI/SQLite cases, not this model.

Use the pinned [TLC recipe](../task-lifecycle/README.md#run-tlc), module
`RetainedJobStop`, with separate task-scratch metadirs. `safe.cfg` must exit 0
for all five invariants. `unsafe.cfg` omits the final proof recheck and must
exit 12 at `SameProofAtCommit` after proof identity changes. This is review evidence,
not a CI lane. Actual command, runtime/jar identity and TLC output are recorded
in the implementation PR and TASK-20462 evidence.

The recorded branch's process/group/fence algorithm is abstracted as positive
death evidence; its concrete regressions remain required. SQL bounds, JSON and
UUID validation, no-follow filesystem observations, actor validation, attachment
checks, OS/SQLite latency, waiter engine and storage crash behavior are not
proved by TLC. The 64-candidate window may conservatively refuse older evidence.
Local audit/sidecar history and the real kernel proc source are trusted; arbitrary
same-UID forgery/replay or a database copied to another host can invalidate both
proofs. This change adds no authenticated-history or cross-host custody claim.
