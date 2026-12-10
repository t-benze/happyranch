# Automatic large thread admission

THR-413 seq71 / EM B1–B6: `ThreadFileAdmission.tla` models one service attachment,
proven recovery, native/legacy writer drain, restarted inventory, generation
invalidation and large Begin. `ready` maps to `LargeAdmissionBarrier._ready`;
`fresh` abstracts the generation token captured only after recovery and drain.
Every writer entry invalidates that token. Attach resets proof and readiness;
unproven recovery clears certification, and unavailable/invalid inventory cannot grant
readiness. Small-file accounting, filesystem identities, lock proof, SQLite,
content scanning, real threads and actual bytes are outside this finite model;
the retained standalone lifecycle/capacity tests cover those boundaries.

Use the pinned Java/TLC recipe in [task lifecycle](../task-lifecycle/README.md#run-tlc),
substituting this module and `admission.cfg`, with a fresh task-scratch metadir.
`negative-premature.cfg` must produce a `ReadyNeedsCertificate` counterexample
(exit 12) when completion can open without post-recovery/post-drain freshness.
The model is review evidence, never a CI gate.

Author result (2026-12-10, TLC 2.19 / OpenJDK 21): `admission.cfg` exit 0,
62 generated / 11 distinct states, depth 6; all three invariants passed.
`negative-premature.cfg` exit 12 with `ReadyNeedsCertificate` violated at depth 2.
This finite check does not prove Python execution or lock/file identity.
