# Private discussion during ordinary parent resume

This manual Linux test complements the [private reader controls](local-ci.md).
It drives one ordinary lead through the registered Codex adapter, host
supervisor and Linux systemd backend. The registered executable is a
deterministic stub for both the parent and the directed child.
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

After verifying the full run and its teardown, use another fresh 0700
task TMPDIR for the additional stream controls. Run both commands in
separate bounded invocations of the same fixture with the same prerequisites.
The second invocation keeps the extra launches outside the original time budget.

```sh
env -i HOME="$TMPDIR" TMPDIR="$TMPDIR" LANG=C.UTF-8 PATH=/usr/bin:/bin .venv/bin/python -IB scripts/subthread_parent_linux.py --streams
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
On failure before verified teardown retain any private parenttest-* directory
for owner inspection. A final candidate assertion can fail after verified
scratch removal. Require the reaping, launcher exit, unit and cgroup receipts
in either case. Missing evidence blocks reuse even if scratch is absent. Never signal by name
or remove unknown residue. Share only sanitized counts and outcomes.

## Read the result

Require exit zero and three successful ordinary turns. The receiver checks in with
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
3. Before #20, run the invitee opening, nominated lead reply and lead
   summary twice against the old review. Before the second series, reject
   one attempt at the loaded hook check and explicitly reassemble. Between
   the first opening and reply run a fresh opening and reply including #19.
   Each series has its own reply IDs and facts. Compare exact frame sizes,
   order and hashes over a private FIFO. Require the oldest row through a
   null namespace and test omission on the fresh review. Check the summary
   against both parsed answers and their IDs. Corrupt the cutoff, session,
   operation count and failed-start count separately.
4. Invalid assignments, prefixes, nominations and reused identities start
   no process. Rotate synthetic custody after spec construction. Check the
   registered receiver, agent workspace, session, generation and applied
   limits. Hook warnings and revoked evidence stop after negotiation.
   Early exit after submission leaves unknown usage. A full answer followed
   by exit 8 or final revocation retains 11 reported tokens and no candidate.
   Cancel a real launch before handle binding and separately withhold the
   stdout pipe. Require closed available streams, joined worker, quiescent
   original receipt, retirement and one release. Compare ordinary thread,
   queue, pair, task, audit and usage state across every attempt.
5. The same parent session receives #20 and declines. Check final coverage,
   queue drain, admissions, process entries, callbacks, terminal receipts
   and releases. Version checks are counted separately.

At each parent receipt the real thread preparation and abort control must own
the invocation. After each turn and through the final release drain,
require empty owner and control maps, no delivery claim, ordered claim
and settlement events and a settled producer with one launched, settled,
quiescent attempt per invocation. The drain and custody checks also run
on failure before the database closes. A failed turn never counts as a
successful callback.

The original schedule requires 19 entries and 19 quiescent receipts, three thread and 16 other,
with zero version probes. Eight child candidates survive. The other eight
starts include the rejected submission and seven failure controls.

## Prepared inputs and stream loss

The first series uses the ordinary synthetic workspaces. Before the second
series and again for reconstruction, seed distinct role, memory, index,
history, saved parent session, sibling, workspace and cache data. Restore
the fixture files and ambient variables on exit. Real preparation refreshes
the instruction pair and manages both skill roots. The receiver reads both
copies of the thread skill. Compare them with the bundled bytes.

The receiver hashes its argv, cwd, selected environment and file digests.
Check these against the assigned workspace, refreshed runtime ID, synthetic
rotation, sandbox arguments and six cache paths. A late ambient marker
must survive the Linux overlay while a stale runtime ID must lose to the
admitted one. These are process observations. Compare all LF-terminated
frames independently through EOF, including the four unscoped frames,
question, reply prefix and oldest page. Require the exact typed answers
and takeaway through final review. Neither the process observations nor
the simulated hook inventory establish hidden hook or final model behavior.

The `--streams` run retains the three ordinary turns, a clean opening and
a seeded opening. Withhold only stdin, then only stderr, on separate
seeded opening launches. Require seven distinct entries, generations,
quiescent receipts and releases with zero probes. Check the original
handle and every available pipe. The receiver must observe the expected
pipe set, empty input and exit 6. With stdin redirected to the null device,
EOF can precede binding. The receiver waits for its stdout reader to close
before exiting. Only the host can establish that no exchange started.
Require no result, usage claim, retry or ordinary effect. The full run
retains its separate stdout loss and cancellation cases.

## Reentry controls

After the original drain, nine more threads each establish a distinct
session by declining #1. Each #2 wake holds one claim and one runtime
session through all its processes. Check the receiver’s actual resume
argument, delivery range and ordered history digest, normalizing only
message timestamps. Fresh execs use new provider IDs. The original ledger
ID remains reserved.

| Second wake | Starts | Terminal result and saved session |
| --- | ---: | --- |
| Exact eviction, fresh decline | 2 | Declined with new ID through #2 |
| Exact eviction, fresh failure or clean miss | 2 each | Failed with ID cleared at #1 |
| Wrong eviction ID or bare 429 | 1 each | Failed with original ID at #1 |
| Clean miss, fresh corrective decline | 2 | Declined with new ID through #2 |
| Two clean misses | 2 | Failed with ID cleared at #1 |
| Rate limit, successful resume | 2 | Declined with original ID through #2 |
| Repeated rate limits | 4 | Failed with original ID at #1 |

At fresh fallback entry an independent SQLite reader must already see the
cleared pointer, unchanged watermark and matching thread eviction audit.
A clean fallback miss ends the wake. Only an initial clean miss gets a
corrective prompt. Successful exits without a callback leave delivery
unacknowledged. Compare each attempt’s reported usage to the parsed result.
The first usage row wins for a given scope, agent and runtime session.

For each failed start require exactly one receiver error line. After the
seed drains, the private test process sets `SYSTEMD_LOG_LEVEL=notice` only
for the second wake of the three exact evictions and the wrong-ID control.
Require the variable to be absent on entry and restore its absence even on
failure. Require zero launcher announcements across those seven starts.
Each of the other 20 reentry starts must have one announcement matching
the live unit and invocation ID, preceding any receiver error. Warnings
and unexpected diagnostics fail the check.

The human error selector ignores a recognized announcement. The eviction
classifier still sees the full stderr tail, so random digits in a mixed
launcher and receiver stream can veto a valid eviction line. Such a veto
stops the proof. These clean inputs do not establish mixed-stream recovery.

A nonzero exit with rate limit text exercises host re-admission. Observe
release and the persisted ordinal during each configured backoff of 5,
15 and 45 seconds before waiting for the next receiver. The same host
schedule bounds retries. Count each generation and receipt, including
failures, independently of callback count.

Finally reassemble the original nominated lead turn after #20 with a new
attempt and the same #18 review and reply prefix. Reject reserved identities
and missing context before launch. Check the exact frames, oldest page,
typed answer and unchanged ordinary state. This tests private reconstruction
from retained inputs within one process lifetime.

Across both schedules require 47 entries, distinct generations, clean
receipts and releases, with 30 ordinary starts and 17 child starts, zero
probes and 12 additional declines over 18 additional wakes.

This does not exercise activation, durable recovery,
model-side isolation, a 20-message projection, daemon lifespan or general
integration. The number 20 is a parent sequence number.
