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

Use the pinned Java/TLC recipe in
[task lifecycle](../task-lifecycle/README.md#run-tlc), with module LogicalAudit,
current.cfg or unsafe.cfg and separate task-scratch state directories. Execution
results are recorded in TASK-20800's handoff. This is review evidence, no CI gate.
