# Logical audit checkpoint ordering

D37 is read-only with respect to workflows and changes no task/publication
lifecycle. Its new checkpoint restart/retry ordering falls under
coding-practice-rules.md §2, so this model accompanies the implementation.

Fail abstracts the first attempt and one fresh-snapshot retry. Record is the
existing audit writer's durable commit. Advance is skipped_position; Save is
the atomic checkpoint replace. Crash loses only unsaved progress. Healthy is a
later range. RecordedBeforeSkip forbids either volatile or durable advancement
past an unresolved range without its finding. The unsafe variant permits
advance before record and must produce a counterexample. No liveness proof,
SQLite/filesystem refinement, or semantic replay proof is claimed.

TASK-20803 adds ReplayPage/ReplaySave/ReplayCrash: the sequence cursor and
reducer continuation advance and are saved together. ReducerAtCursor forbids a
saved reducer ahead of its saved cursor (or the reverse). `unsafe-replay.cfg`
enables a split save and must produce a counterexample. The executable codec
saves scalar projection keys/counters, closed enum tags, consumed keys, state
digests and references to the last reduced decision/hold; it never saves output
or finding text. Existing `_save` atomically replaces the entire object.

Use the pinned Java/TLC recipe in
[task lifecycle](../task-lifecycle/README.md#run-tlc), with module LogicalAudit,
current.cfg or unsafe.cfg and separate task-scratch state directories. Execution
results are recorded in TASK-20800 and TASK-20803's handoffs. This is review
evidence, no CI gate. Safe current.cfg and both unsafe configurations are retained.
