# Sub-thread history during ordinary parent resume

This manual Linux test complements the [private reader controls](local-ci.md).
It drives one ordinary lead through the registered Codex adapter, host
supervisor and Linux systemd backend. Only the external CLI is synthetic.
The [reader](../specs/2026-12-22-subthreads.md) gets an approved fixture
projection and supplied reply prefixes.

## Run

Reserve exclusive use of the private Linux venue. Check for active
restart-on-copy work and other native runs first. Use a fresh guarded
checkout with its own locked uv environment and an absolute, user-owned
0700 task TMPDIR. Run the control in a bounded durable job from the checkout
root with at least 420 seconds available.

```sh
uv sync --frozen
env -i HOME="$TMPDIR" TMPDIR="$TMPDIR" LANG=C.UTF-8 PATH=/usr/bin:/bin .venv/bin/python -IB scripts/subthread_parent_linux.py
```

This requires a non-root Linux user, bubblewrap, a user systemd manager
with cgroup v2 CPU, memory and pids delegation, systemctl, dbus-daemon,
and the locked Python interpreter with an absolute uv symlink. Missing
prerequisites fail the run. Do not run internal stages or the receiver
directly, substitute a provider or switch to an ambient backend.

## Containment and shutdown

The launcher locks the scratch directory and creates one fresh delegated
scope. It follows the [private Linux method](../agent-guides/protected-core.md)
without copying a runtime. A read-only source and interpreter are mounted
in private mount, PID, user, network, IPC, UTS and cgroup namespaces with
fresh procfs and hidden homes, temporary files and run directory. Only
members verified under the launcher move into its own init.scope. The test
checks controller readback, an isolation refusal, offline system manager,
private bus and user manager peers and native backend health before the
parent runs. It uses fresh alpha and beta SQLite fixtures, a synthetic
keyring and a private executable registry. No listener or model connection
is needed.

Namespace readiness has 30 seconds. Controller evacuation, bus and manager
readiness each have 15 seconds. Each receiver waits up to 15 seconds for
a callback acknowledgment. The driver allows 30 seconds for receipt and
45 seconds for runner completion. The private run has a 210-second outer
bound after evacuation. Cleanup joins the runner and closes state, stops
owned private children, waits for bubblewrap and checks the exact outer
unit and cgroup disappear. If the 360-second scope wait expires, the test
fails even when cleanup succeeds. It checks the direct launcher's membership
in this exact scope before sending a kill signal, allows 10 seconds to reap
it and still checks unit and cgroup absence for up to 15 seconds (each
systemctl call has a 3-second timeout). Unverified membership prohibits
signalling. A missing inner receipt leaves that cleanup unproven.
Catchable interruption of the outer driver defers exit until cleanup.
On failure retain the private parenttest-* directory for owner inspection.
Missing reaping or absence evidence blocks reuse. Never signal by name
or remove unknown residue. Share only sanitized counts and outcomes.

## Read the result

Require exit zero and three successful turns. The receiver checks in with
its actual stdin proof over a private FIFO. The driver checks PID, start
time, scope generation, applied limits, executable digest, workspace,
model, effort and sandbox arguments before submitting the callback through
in-process ASGI. A missing registration must refuse before execution.

1. The lead replies to #1. Capture the frozen reader at #18, excluding
   task-origin #12.
2. The same session receives the unique #19 marker and silently declines.
   The stored watermark and acknowledged range reach 19 with #19 still
   last. Frozen pages and renders retain 17 texts including the oldest,
   even after a pre-accept failure and on directed and summary turns.
   A fresh review includes #19. Private reads leave ordinary state intact.
3. The same session receives #20 and declines. Check final coverage,
   queue drain, admissions, process entries, callbacks, terminal receipts
   and releases. Version checks are counted separately.

At each receipt the real thread preparation and abort control must own
the invocation. After each turn and through the final release drain,
require empty owner and control maps, no delivery claim, ordered claim
and settlement events and a settled producer with one launched, settled,
quiescent attempt per invocation. The drain and custody checks also run
on failure before the database closes. A failed turn never counts as a
successful callback.

This does not exercise child execution, activation, durable recovery,
model-side isolation, a 20-message projection, daemon lifespan or general
integration. The number 20 is a parent sequence number.
