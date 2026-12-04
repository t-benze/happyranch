# Retained job recovery

`JobSettlement` models the shared running-only CAS/audit, two matching positive
observations, registration and finalizer competition, the sweep's same-boot
leader veto, earlier-boot source, notification loss, terminal-waiter rediscovery,
a second job, root hold/Resume and one admitted session/business completion.
Unknown producer/Pause evidence is preserved. Busy/unknown/rollback stutter.
The [retained Stop model](../retained-job-stop/) owns the detailed source/identity
recheck abstraction and its unsafe final-recheck counterexample; it is unchanged.

Fairness abstracts continued bounded cursor service and eventual available
storage/readers, release of holds, completion of the second job and working
admission. It grants no liveness to permanently unknown evidence or held roots.
`safe.cfg` must exit 0. `unsafe-no-rediscovery.cfg` must exit 13 at
`EventuallyAdmitted`: commit, lose the notification, then stay up without a
persisted-waiter retry. A queue hint alone is not admission.

Use the pinned [TLC recipe](../task-lifecycle/README.md#run-tlc), TLA+ tools
v1.7.4/TLC 2.19, jar SHA-256
`936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88`,
`/usr/bin/java`, `-workers 1 -fp 0 -seed 1` and distinct private metadirs.
These are review results, not CI gates or proof of Python refinement, kernel
identity, authentic history, SQL query bounds, real I/O latency or shutdown joins.
