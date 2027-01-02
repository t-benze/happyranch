# Host-Resource Concurrency: Capability-Based Session Supervisor

> **Contained launch ordering (#1307, THR-433).** After the existing
> ownership/integrity/prepare/cancel-register/ownership gates, task, thread,
> wake, schedule and dream sessions on a real backend honor provider
> spacing before final validation, commitment and spawn.
> Threads also run `before_fifo()`. An attempt-scoped throttle binding
> lets the executor communicate without repeating those gates
> after spawn. The host lease spans backend cleanup and releases on abandon, veto,
> failure and success, before supervisor-owned 429 sleep/re-admission. A terminal
> winner observed after admission or caller-owned commitment abandons pending
> containment without launching. Commitment-to-bind races retain the existing
> first-wins containment protocol. Passthrough and direct self-launch retain
> their throttle wiring. No schema, lifecycle writer/row shape,
> TaskStatus, permission or callback contract changes. Historical slice wiring
> descriptions below retain their original scope.


> Status: current
> Authority: founder rulings THR-207 seq 32 (approving rulings 1/2/3/4/5/6 as
> amended by seq 31 rulings 3/4), design artifact TASK-5568
> `output/TASK-5568/host-resource-concurrency-architecture.md`
> Current Source: `runtime/orchestrator/host_supervisor.py`,
> `runtime/platform/session_backend.py`
> Notes: Slice A (TASK-5586) ships the platform-neutral core — contracts,
> admission, lifecycle — as ONE atomic ownership protocol, wired through
> **exactly one** narrow production producer (schedule fires) per the
> founder-approved real-caller amendment (THR-207 seq 41–44) with an honest
> no-enforcement passthrough backend. Slice B (TASK-5637) ships the real
> backends behind the capability factory: portable identity-safe
> descendant-tree sampling, the real Linux systemd/cgroup-v2 backend
> (operational probe, per-session scope launch, explicit whole-scope stop on
> every terminal path, cgroup-emptiness verification, authoritative
> counters, guaranteed-cleanup residue as admission-blocking), and the
> honestly capped macOS process-group/census backend (TERM/KILL bounded
> cleanup, identity-safe survivor accounting, sampled peaks). The
> task-producer slice (TASK-5810/TASK-5811) wires the daemon-wide supervisor
> through the real task producer and BOTH executor Popen launch bodies
> (`runtime/orchestrator/executors.py`), so real task sessions launch into
> the selected capability backend with opaque cancellation and supervisor-
> owned 429 retry; the thread/dream/wake producer slice (TASK-5967) wires
> the remaining top-level producers (`thread_runner.run_invocation`,
> `dream_runner.run_dream`, `wake_runner.run_wake`) against the same
> contract — each owns a real admission lease + atomic ownership at grant,
> launches through the selected capability backend, finishes containment
> before exactly-once lease release on every terminal path, and leaves a
> drain/cancellation-interrupted row for the existing daemon-restart
> recovery; `runtime/platform/isolation.py`
> (canonical-skill-store integrity + same-owner launch) is deliberately
> untouched by this design. The observability slice (this PR) wires Receipt
> publication into the EXISTING bounded operator surfaces — the bearer-authed
> `GET /api/v1/metrics` snapshot and the unauthenticated `GET /api/v1/health`
> liveness probe — through one bounded in-memory `HostSessionStore`
> (`runtime/daemon/host_session_store.py`) plus the supervisor's live
> admission/backpressure/residue/capability view, with publication failures
> contained at the supervisor seam. No schema migration, dependency, config,
> provider/pool/spacing, or producer wiring changes; thread/dream/wake stay
> unwired. Slice C (this PR) ships the founder-approved **fixed initial
> Linux enforcement policy** for real session scopes (task
> `MemoryHigh=14G`/`MemoryMax=24G`; thread/dream/wake/schedule
> `MemoryHigh=2G`/`MemoryMax=4G` exactly; `TasksMax=1024` for every
> supervised session; **no `CPUQuota`**) selected immutably from the existing
> `AdmissionRequest.invocation_kind` and applied only by the healthy Linux
> systemd/cgroup-v2 capability backend, plus **bounded receipt attribution**
> (`invocation_kind` + `executor_profile` sourced only from existing
> `AdmissionRequest` data) carried through `Receipt` and the existing bounded
> health/metrics payloads.

## Decision in one page

### THR-247 recovery addendum

Ordinary tasks, thread replies, schedules, wakes and dreams retain the
configured retry policy for failed 429 attempts. The supervisor finishes
the attempt and releases the lease before backoff, then reacquires with
the original enqueue age and a fresh handle. Supervised passthrough keeps
executor backoff empty to avoid a second retry loop.

The task launcher sets `allow_retries=False` for THR-247 Codex completion
recovery, sequential draft visits and custom adapter tasks with a model or
reasoning-effort override. Subthread attempts also disable retries. Git
repository preparation uses the same control separately from provider
launches. A rate-limited recovery ends after normal finish, receipt,
terminal hook and lease release, without backoff or readmission. These
per-invocation choices preserve global settings, admission, spacing,
cancellation reasons and diagnostics.

One daemon-wide `HostSessionSupervisor` owns admission and containment for
every top-level agent invocation. The backend contract is **capability-based**
(never an OS-name branch): each backend declares three-state capability
values (`guaranteed` / `best_effort` / `unavailable`) for limits, tree
cleanup, and reporting. Linux initially uses systemd/cgroup v2 (guaranteed
enforcement); macOS is **honestly capped** (best-effort process-group cleanup,
portable sampling, conservative binding admission cap, truthful unavailable
hard limits); a future Windows backend uses Job Objects (job-wide limits,
kill-on-close) without changing callers. Windows is **not implemented or
advertised** in any current slice.

## Live admission (THR-465 and #2314)

Defaults remain six task workers and thirteen host sessions. The four thread
workers and one each for dream, wake and schedule share that host budget.
An explicit [Apply](../agent-guides/runtime-and-configuration.md) publishes
one pair after durable verification. Ordinary legacy saves stage only.
Fifteen is a valid configured total. The non-binding Linux shadow and the
binding four-session fallback remain unchanged.

`AdmissionController` serializes publication, actual queue removal and host
grant under one condition. The pump takes the queue publication lock,
controller condition and residue locks in that order. A host hold stops selection.
An org hold leaves matching items pending. For an agent or session hold in
the candidate's org, the pump borrows the warmed runner to read ordinary
dispatch identity on the captured org. The org remains in use until the
read returns, including during stop. Neither the loop nor the admission
locks wait synchronously on this read. The pump walks pending references
in order, skipping only matching known scopes. Each pass reads current
rows, without a persisted hint or a guess from the queue key. A pending
ordinary task uses the assigned agent or the same team manager resolution
as dispatch. A rediscovered retry already owns an in-progress step with
no block kind. The pump passes the queued metadata to
`deferred_invocation(..., adopt=False)` inside the same read view. Only
a due launchable retry with a matching original owner and any required
generation proof supplies its agent and logical task ID. This allows both
covered filtering and the confirmed turn below. Adoption revalidates the
owner under the writer. Lookup cannot adopt, settle or change the journal.
Sequential logical keys, passive owners, recovery and callback consumption
retain their existing dispatch paths.

A retry can be pending before `not_before`. Time passing alone does
not wake a parked pump. When a bounded producer rediscovers a pending
key, including on a periodic sweep or direct resume, the queue still
returns false without invoking the publisher. It coalesces notifications
into at most one outstanding rediscovery callback on the pump's loop.
The event stays set across an in-flight read until the next selection.
The first pass covers deliveries queued before startup. A reservation
alone and a stopped queue produce no signal. The wake supplies no
publication receipt, generation acknowledgment or authority to launch.
The original tuple, position and count survive until removal.

Selection checks the current coverage, available preparation mode, pair
and queue item again at removal. Only the selected item ends pending
suppression. If the identity cannot be established within a narrow scope,
the delivery can use normal preparation but cannot take a confirmed turn.
A dispatch read never authorizes a launch. The dispatcher and orchestrator
still validate the actual current owner and cancellation. Host admission
checks the real request against every current cause and the current pair.
Host FIFO follows eligible ticket arrival, which can differ from dequeue
and execution order.

Every pop requires busy workers below the configured task limit. Let
`L` be task leases, `H` unexpired and uncancelled task tickets currently
blocked by a scoped cause, and `F` free effective host places after all
leases (zero during overcommit). Speculative preparation still requires

    busy < L + 6 + min(H, F, 6)

If that allowance is exhausted, the pump can hand its warmed runner to
one confirmed eligible delivery when `F > 0` and `busy - L = H`. For
example, with three other leases at effective four and seven busy scoped
waiters, a task for another uncovered agent can use the opening. All
seven keep their tickets, age, attachments and busy slots. The exact
delivery owns this turn until retirement. A later hold or uncertain
submission cannot generate a second such turn. No host lease is reserved.
Other producers compete normally.

The speculative bound remains six positions plus at most six offsets.
At a fixed effective cap from empty, ordinary pops reach at most the cap
plus six busy and at most twelve ahead of task leases. The sole confirmed
turn can use the pump's one warmed thread at exhaustion. A covered prefix
of any length needs no runner per known covered delivery. Lookup time and
the temporary reference snapshot scale with pending work. No pool is
preallocated from configured limits. Releases or reductions can leave
continuing owners above the new bound. Unresolved work, a turn itself
caught by a late veto, backoff or uncertain custody can still require
actual relief. Cause changes wake both queues. Host arrival under a hold,
grant, release, retirement and Apply can also wake the pump.

The single pump starts a private thread on demand with a no-op outside
the locks. It rechecks admission before removing the oldest eligible item.
If coverage or a limit changes meanwhile, the pump can retain one idle
thread. A refused start leaves pending counts, metadata and order intact
and retries after 100 ms. Even a late no-op cannot deliver work. Preparation,
run and retirement reuse the same worker, leaving the default pool for
replies.
An uncertain dispatcher submission keeps its busy slot and native close
barrier. It cannot be replayed or treated as a returned run.

At every grant, including the first after dequeue and each retry, task
leases must fit the current task budget as well as the effective host limit.
The first eligible ticket can proceed past a blocked task. Publication wakes both
queues. Reductions leave current owners alone until usage drops strictly
below the applicable limit. No provider semaphore restricts a ready reply.
Spacing, cancellation, admission holds and single-owner retries still apply.
No throughput or process scheduling order is guaranteed.

**Load-bearing ordering invariants** (enforced by the supervisor core, honored
by every later wiring slice):

1. **No agent subprocess launches before admission.** `backend.prepare` /
   `backend.launch` and the executor launch body run only after an admission
   lease is granted.
2. **Queued cancellation creates no handle.** A request cancelled while queued
   is removed without prepare/launch — no lease, no handle, no launch.
3. **Every terminal path finishes containment before lease release**, success
   included, in the fixed order: freeze terminal result → collect receipt →
   backend finish (tree teardown + quiescence check) → capability-appropriate
   residue accounting/reconciliation → publish bounded receipt → release lease
   (exactly once, in `finally`). Concurrent run/cancel finalizers claim one
   accounting/publication attempt under the existing condition. Different-thread
   callers wait in a predicate loop for settlement, including contained publisher
   Exception handling; same-thread claimed callback reentry is a no-op. Callbacks
   run outside the condition, and every owner exit settles/notifies without
   callback retries or copying owner errors to waiters. Settlement does not mean
   successful publication when that callback failed.
4. **Cleanup errors never replace the primary terminal reason.** Both travel
   in the outcome; the lease is still released exactly once.
5. **Residue consequences are capability-conditional.** Guaranteed-cleanup
   residue blocks admission until explicit reconciliation. Best-effort
   verified survivors stay censused/charged/visible and block only on
   census/measurement failure or a conservative survivor threshold.
6. **Policy snapshots are immutable per invocation** and are explicit canary
   inputs, never host-derived defaults.

## Capability contract

| Capability | Linux systemd/cgroup v2 | macOS initial backend | Future Windows Job Object |
|---|---|---|---|
| memory limit | guaranteed after property/file verification | unavailable | guaranteed job-wide |
| PID/process limit | guaranteed | unavailable | guaranteed active-process |
| CPU control | guaranteed quota/weight | unavailable | guaranteed CPU rate |
| tree cleanup | guaranteed after explicit stop + empty-cgroup check | best effort: process group + verified descendant census | guaranteed while job handle policy active; `KILL_ON_JOB_CLOSE` |
| memory peak | authoritative cgroup counter | sampled resident footprint sum | job accounting / sampled |
| CPU total | authoritative | sampled cumulative per-process | job accounting |
| process peak | authoritative/sample cgroup membership | sampled | job accounting / sample |
| daemon-crash cleanup | not guaranteed (daemon is not a supervised unit) | not guaranteed | credible via inheritable handle + kill-on-close, must be proven |

Capability values are three-state because a bare boolean is misleading: a
sampled peak can undercount between samples while a cgroup/job counter is
authoritative. `unavailable` is never rendered as a fabricated zero.

## Slice A scope (this PR)

- `runtime/platform/session_backend.py` — capability/report/sample/receipt/
  opaque-handle contracts; `SessionBackend` Protocol; backend error types;
  future Windows Job Object shape documented, not implemented.
- `runtime/orchestrator/host_supervisor.py` — `AdmissionController`
  (FIFO-with-aging + atomic ownership registry), `ResidueAccountant`
  (capability-conditional census + reconciliation), `HostSessionSupervisor`
  lifecycle (one atomic ownership/generation protocol: ownership transfers at
  admission grant; the durable first-wins terminal reason lives on the
  ownership record; the launch gate and bind-time observation read the same
  record; the daemon drain iterates the same registry), immutable
  `PolicySnapshot`, `CancellationToken` opaque-handle binding.
- `runtime/platform/passthrough_backend.py` — the honest no-enforcement
  backend for the real-caller wiring (all capabilities `unavailable`; no
  containment; executor + throttle stay inside the launch body unchanged).
- `runtime/daemon/schedule_runner.py` — schedule fires (the single wired
  producer) run through the supervisor; `runtime/daemon/app.py` calls
  `supervisor.shutdown()` in the lifespan drain; `runtime/daemon/state.py`
  constructs the daemon-wide supervisor.
- Focused unit tests with dependency-injected backend/measurement/publisher
  fakes covering every lifecycle truth-table row and the deterministic
  concurrency matrix (shutdown/cancellation at every transition), plus
  real-producer acceptance tests in `tests/daemon/test_schedule_fire_integration.py`.
- Protocol/CLAUDE.md text only where the load-bearing ordering invariants
  above are introduced.

**The atomic ownership protocol.** Ownership transfers the instant admission
grants a lease: the `AdmissionController` creates the ownership record under
its lock and keeps it in its registry until lease release. The durable
first-wins terminal reason lives on that record from grant; the drain always
iterates the controller registry (never a separate active set), so a shutdown
that fires when or immediately after admission is granted freezes SHUTDOWN on
the record and the attempt's next gate observes it — refusing launch before
any handle, or finishing containment exactly once if the launch was already
committed. There are no reason- or window-specific special cases.

**Explicitly NOT in Slice A:** wiring for the remaining producers (both Popen
bodies in `runtime/orchestrator/executors.py` and task/thread/dream/wake
producers stay on their current path), Linux/macOS backend implementations,
routes/metrics/audit exposure, config additions, and any change to
`runtime/platform/isolation.py`. Preserved unchanged: provider
ceiling/default, 1.5s launch spacing, 5/15/45 backoff, all
task/thread/dream/wake producer settings, and the schedule producer's
concurrency (1 worker) and row lifecycle.

## Slice B scope (this PR) — backends and measurement

- `runtime/platform/process_census.py` — portable identity-safe descendant-
  tree census + sampler: OS-shipped readers only (Linux `/proc` stat/statm;
  macOS libproc via `ctypes`), start-identity PID-reuse rejection, zombie-
  aware liveness (an unreaped zombie never counts as a survivor), sampled
  RSS+CPU+process peaks, inter-sample gaps, `unavailable` provenance never
  rendered as a fabricated zero.
- `runtime/platform/linux_systemd.py` — the real Linux systemd/cgroup-v2
  backend: `probe` operationally creates a transient scope with tiny
  non-triggering limits, verifies `ControlGroup`, the applied limit files
  (`memory.max`/`pids.max`/`cpu.max`), live membership, and the authoritative
  counters, then stops the scope, verifies cgroup emptiness, and removes the
  probe-owned slice chain from leaf through `happyranch-probe.slice`, deriving
  that boundary from `_PROBE_UNIT_PREFIX`. Cleanup never stops a parent above
  that prefix. It ends before the first candidate that is the configured backend
  slice or contains it, comparing whole dash-separated name parts; neither the
  configured slice nor any containing ancestor is stopped, including with custom
  slices. Non-probe inputs stop nothing. `launch` runs the target into a
  per-session transient scope under the aggregate `happyranch.slice` and verifies membership;
  `finish` **explicitly stops the whole scope on every terminal path, clean
  success included**, waits within the measured grace, escalates to `KILL`,
  and verifies **cgroup emptiness** (the unit can report `inactive` while a
  TERM-resistant member still lives in its cgroup — quiescence is cgroup-
  driven, never main-PID-observed). Quiescence is **fail-closed**: an
  unreadable `cgroup.procs` or an errored unit-state interrogation is
  UNKNOWN evidence that never yields `CLEAN`/`quiescent` — the receipt stays
  `INCOMPLETE` with explicit `cgroup_procs_unreadable` evidence so a
  guaranteed cleanup can never release the lease without admission-blocking
  residue semantics; verified residue is reported as `SurvivorRecord`
  (guaranteed-cleanup residue blocks admission). Counters are captured
  **while the scope is alive**: a per-session exit-watcher opens
  `memory.peak` (kernel peak), `cpu.stat` `usage_usec` (kernel cumulative),
  and `pids.peak` (authoritative kernel process peak) **independently** —
  an absent old-kernel `pids.peak` disables only that counter, never the
  guaranteed memory/CPU capture, and never invents provenance — and is
  woken by a deterministic exit notification (pidfd poll, with a
  `waitid(WNOWAIT)` fallback; no polling cadence for the exit itself) at
  the exact process-exit instant. It preads the final counters before
  systemd collects the transient scope (live evidence: the cgroup
  directory survives the exit by only ~0.3–0.6 ms while the exit-instant
  preads take ~10–30 us on the open fds; long before `finish` runs on a
  clean-success path, so a finish-time read is
  structurally too late) and carries the immutable observation through
  wait/reap and actual drain/cancellation/cleanup into the finish-time
  receipt (`finish`'s own pre-stop read remains the authoritative fallback
  when the process is still running, e.g. user cancellation / daemon
  drain). Final-read validity is tracked **per counter**: when a counter's
  exit-instant read loses the collection race, that counter's retained
  last-live value is downgraded to `sampled` provenance — never silently
  labeled the authoritative final total/peak merely because another
  counter's final read succeeded — and the receipt records a precise
  per-counter `capture_final_read_lost:<counter>` event. `pids.current` is only a
  best-effort live count: without `pids.peak` it is merged honestly with
  the sampled peak under `sampled` provenance, never labeled
  authoritative — an empty-tree teardown value of 0 must not masquerade as
  a kernel peak. A cgroup that has **vanished** at finish time is genuine
  emptiness only when corroborated by a positively-terminal unit state and
  is recorded as an explicit `cgroup_vanished` event — it never
  short-circuits to a silently-verified CLEAN (an UNKNOWN unit-state
  interrogation still fails closed to INCOMPLETE). An absent counter falls
  back to the sampled value with `sampled` provenance only when a sample
  exists; otherwise it is `unavailable` — never a fabricated zero.
  Session scopes apply **no resource limits** in Slice B (no approved limit
  values); the probe proves the enforcement machinery itself.
- `runtime/platform/macos_process_group.py` — the honestly capped
  process-group backend (also eligible on Linux when systemd is unavailable).
  Its operational probe runs short-lived sleep directly in a new session/group,
  retains group/identity checks, and bounds the direct-child wait after TERM and
  fallback KILL. Failed or unknown helper disposal refuses healthy status and
  retains the original probe failure; enumeration alone is not cleanup proof.
  This nonforking-helper check grants no arbitrary descendant reaping or hard
  containment guarantee.
  THR307seq117 corrects its production sampler wiring and per-attempt ownership:
  the default factory selects its existing sampler at the existing1s cadence;
  samples retain authenticated `(pid,start)` history and merge a fresh terminal
  observation. Every TERM/KILL requires a currently matching original root or
  previously authenticated live witness in the captured group. Fresh numeric
  group members cannot authenticate themselves. Checked observation distinguishes
  disappearance/death/reuse from unreadable/partial/capped uncertainty; the latter
  raises cleanup/measurement failure and closes admission, preserving the primary
  provider reason. History is at most1024 identities, each observation at most4096
  rows with a cooperative1s allowance; exhaustion refuses without eviction of
  live/unknown ownership. These are not hard wall-time/RSS bounds. A required
  in-flight sample settles before finish/publication/release and cannot recreate
  retired tokens or mutate terminal evidence. Finish explicitly waits/reaps its
  direct Popen even when the pre-bind terminal gate skips communicate; it claims
  no arbitrary grandchild wait. Known escaped live survivors remain in receipts
  and residue; an escape never observed while lineage/group ownership was intact
  can still be missed between samples. No arbitrary escaped-group signaling,
  daemon-crash cleanup, genuine macOS/libproc parity or historical incident
  ownership is established by Linux disposable verification.
- `runtime/platform/backend_factory.py` — the single capability-probe
  selection point: healthy Linux systemd/cgroup-v2 probe selects the Linux
  backend; otherwise a healthy process-group/census probe selects the macOS
  backend; anything else selects the honest no-capability fallback
  (`PassthroughBackend`, all capabilities `unavailable`). Callers above the
  factory branch on capabilities, never OS names. The daemon's production
  construction passes `select_session_backend()` — the real Linux/macOS
  backend when the operational probe is healthy — because the executor
  launch bodies are wired (task-producer slice); `build_default_host_supervisor()`
  with no arguments keeps the honest passthrough as the deterministic
  default for the schedule-fire integration suites.
- Tests — deterministic fake seams (probe degradation, launch failure,
  finish ordering/status mapping, residue, abandon, recover, PID-reuse
  safety) plus real integration suites gated on the operational probe with
  an explicit skip reason: mandatory success-path descendant cleanup,
  escalation, cgroup-emptiness verification, authoritative counters, no-
  residue probes, macOS escaped-descendant best-effort survivor, and
  supervisor+backend end-to-end (clean success, nonzero, shutdown drain,
  cancellation).

## Lifecycle truth table

| Event | Required behavior |
|---|---|
| queued cancellation | remove request; no launch/handle/lease leak |
| prepare failure | close partial handle; release lease; actionable failure |
| spawn failure | abandon partial containment; release lease |
| clean exit | collect receipt (authoritative kernel counters captured by the exit-watcher's exit-instant read while the scope was alive — a deterministic pidfd/waitid exit notification wakes it at the process exit itself, and systemd collects the transient scope ~0.3–0.6 ms later, so finish-time reads are too late); explicit whole-tree stop; measured low-single-digit TERM grace/KILL; capability-appropriate residue check; publish survivor charge if applicable; release |
| nonzero exit | same cleanup; preserve executor failure as primary result and attach cleanup error |
| timeout | mark timeout; tree TERM/KILL; verify; timeout remains primary result |
| user/task cancellation | cancellation route invokes opaque handle, not PID-only signal; idempotent with the executor's own finish |
| 429 retry | fully finish attempt; release; sleep without capacity; requeue with original enqueue age and a fresh containment handle |
| daemon shutdown | stop admission, cancel queued, finish all active handles within bounded drain |
| task-producer terminal cleanup | every final terminal path (pre-launch/admission failure, prepare/spawn/partial-setup failure, nonzero/no-callback exit, cancel, timeout, 429-final, shutdown) clears the `SessionTracker` opaque cancel control, PID diagnostic, and active-session record AFTER supervisor finalization/receipt/residue reconciliation and BEFORE lease release; generation/ownership-safe (an old attempt never clears a newer session of the same (task, agent)); PID diagnostics and opaque cancel controls are generation-versioned by session_id — a superseded invocation's late registration is rejected and its terminal cleanup is a no-op, so cancellation always resolves the currently active generation's control/PID and never invokes an old/already-terminal token; the first terminal reason survives a failing cleanup |
| schedule passthrough 429 | exactly ONE retry owner: the supervisor owns finish/release/sleep/reacquire with the original enqueue age; the executor's internal 429 retry is disabled on the supervisor-owned passthrough seam (no provider ceiling/backoff/global-default change) |

## Admission

One controller covers every top-level agent invocation across orgs,
producers, providers, and profiles. Phase 1 uses one global integer session
cap and FIFO-with-aging: only the queue head may be admitted; a head stalled
by a pressure gate keeps its age and `stall_reason`; aging is preserved
across 429 retry re-entry (original enqueue time). Effective cap is the
minimum of the configured cap and **binding** capability caps (never
OS-name-derived): with enforcement guaranteed the Linux `<=11` ceiling stays a
retained non-binding shadow input under the configured 13-slot producer
envelope; without
enforcement the binding cap (macOS 4) applies — missing enforcement tightens
admission. Cancellation while queued removes the request without launch.
Admission is backpressure, not task failure.

Health reads `head_stall_reason()` under the controller lock: nonempty queue
and `active >= cap` yields `capacity_full`, including a new head whose waiter
has not woken. With a free slot it returns the head's observed pressure-gate
reason; an empty queue returns null even while a lease remains active. Reads
do not evaluate gates, grant, notify, cancel or change ownership. Stored gate
reasons cannot mask current full capacity. English and zh-CN Health translate
only `capacity_full`; other diagnostic codes and older-daemon null keep their
existing display. Admission order and wake behavior are unchanged.

## Residue and reconciliation

Guaranteed-cleanup residue is an anomaly: it marks containment unhealthy and
blocks admission until explicit reconciliation. **Unknown residue evidence is
fail-closed**: a cleanup that cannot verify its own quiescence (Linux:
unreadable `cgroup.procs` / errored unit-state interrogation; macOS:
census/measurement exception at finish) is never reported CLEAN/quiescent —
it is INCOMPLETE with explicit evidence, and the supervisor blocks admission
until a successful re-probe reconciles. Best-effort verified
survivors remain in the descendant census, charged against host
pressure/admission, and visible in receipts; they block only on
census/measurement failure or a conservative survivor count/rate threshold.
Recovery inputs are modeled explicitly: **survivor exit**,
**successful re-probe/reconciliation**, and **operator acknowledgement after
verified cleanup** (unverified acknowledgements are rejected fail-closed).
The initial cleanup grace is a measured low-single-digit canary input
(injected via the policy snapshot); cleanup duration and sampling gaps are
recorded from the first canary. Final thresholds/grace remain receipt-driven
and unapproved.

### Exact Linux cleanup observations (#1944, slice 1)

Linux finish polls the combined predicate: complete empty recursive cgroup
membership corroborated by the kernel's hierarchy-wide `cgroup.events populated=0`,
a positively terminal/absent exact unit, and original processes
positively absent, dead or replaced by a different start identity. Empty
membership while the unit remains active/deactivating keeps polling through the
existing TERM and KILL budgets. Stop, query, census and sleep consume those
budgets; command timeouts never exceed the remaining allowance. Launch retains
the verified systemd InvocationID. A changed generation is neither clearance
nor authority to stop/kill its replacement. Query diagnostics are separate from
state stdout; errors, malformed/unreadable membership and exhausted observation
bounds remain unknown. Recursive observations stop at 256 groups, 4096 PID
entries, 1 MiB of membership bytes or their remaining time allowance.

The first three receipt events are `cleanup_reason:<fixed causes or none>`,
`cleanup_unit:<ActiveState>/<SubState>/<result>`, and
`cleanup_members:<empty|present|unreadable>/cgroup_<present|absent|unknown>`.
Causes are ordered `members_present,members_unreadable,unit_active`; the last
means terminality was not proved, including query errors. Existing provenance
events follow these entries. The existing three-event operator cap is unchanged.
INCOMPLETE logs retain exact unit, request correlation, textual state, result,
membership/count, escalation and causes, without argv/environment or stderr.

`CleanupInspectionBackend` is an optional capability separate from the common
backend protocol. Linux `cleanup_target(running)` captures a live authenticated
binding; `inspect_cleanup(target, timeout)` observes without signaling. Targets
bind boot, unit/InvocationID, canonical cgroup root and parent identities, exact
expected path/inode and original PID/start identities. Observations bracket a
complete census with unit reads and retain identity results. Positive unit/path
absence differs from a failed query/stat. These observations alone do not open
admission or settle a producer.

`HostCleanupStore` owns the closed version-1 outstanding-record format at
`<daemon_home>/host-cleanup/`: immutable runtime/org/database/permanent-agent/
session/preparation/attempt owner, optional real thread/strict INTEGER invocation,
exact target, generation/phase, fixed cause generations, original observation,
bounded latest/retry snapshot. Actual UTF-8 input/output is limited to 32 KiB;
duplicate keys, unknown fields, aliases, unsafe ownership/modes, changed owners
or bindings and stale generations refuse read/write. Publication uses exclusive
no-follow pending files, file fsync, expected content/generation comparison,
descriptor-relative no-clobber create or atomic replace, parent fsync and
readback. Failed pending publications remain uncertainty. Successful updates
retain the original WHY and cause generations. This is same-user durability,
not an isolation boundary.
The sole multi-link exception is an interrupted initial publication: exactly the
expected committed and pending names share an owned, authentic generation-1
preparing/armed inode with two links. A fresh native absence observation permits
completion of the pending unlink; it never substitutes for original closure.
Missing expected names, additional/foreign aliases or foreign content refuse.

Slice 2 adds daemon-owned `HostCleanupRecovery`. After the native owner's final
attempt commitment, Linux `prepare_cleanup_target(pending)` starts only its
configured aggregate `.slice` (idempotently), reads back the user manager's actual
ControlGroup and authenticates its no-follow parent identity. It never starts,
stops or kills a session unit. All preparation commands/observations share a
two-second deadline. The supervisor uses that backend-issued descriptor,
proves the exact reserved unit/path absent, and durably arms before launch. It
persists the verified live InvocationID/cgroup binding before entering the body;
failed arming refuses launch and failed binding finishes containment. Normal
quiescent receipts retire their record in the supervisor's original `returned`
terminal tail. A failed live bind retains its `cleanup_binding_unavailable`
generation. After `finished` proves quiescence with complete remembered-identity
coverage, the original `returned` tail first successfully retires the record,
then compare-clears only that saved generation for the record's cause. Admission
reopens when no other obligation or cause remains; newer generations stay
blocked. A raising `retire()` clears nothing and stays blocked; an unclean finish
stays recovery-owned.
Unknown owners or descriptors fail closed; no historical custody is invented.

The accountant tracks independent cause generations and survivor ownership.
Successful re-probe compare-clears only its captured cause generation; an
unscoped probe cannot clear sampling failures or another record. Uncertainty is
latched before fallible persistence. Original observations/WHY and cause
generations remain immutable while only the bounded latest snapshot changes.

Construction latches discovery before org startup recovery/worker admission.
Lifespan starts the service; close joins its original native/file operation before
database closure. Inventory advances at most 64 entries/2MiB/100ms per page,
including corrupt entries; only a stable, fully validated pass clears discovery.
Unreadable/partial/foreign entries retain a global block while valid later entries
still get turns. Valid interrupted publications require fresh matching native
absence before expected-generation reconciliation. No presentation cap truncates
the outstanding inventory. Own concurrent publications invalidate a scan pass.

Discovery retains a host hold because an untrusted listing can conceal owners in
any org. Each page counts every slot, including aliases and invalid entries.
Recheck the pinned home and spool descriptors and their no-follow names for
identity, ownership and mode through normal iterator exit. Verify spool signature
against both final descriptor and named samples, and check the publication
epoch after directory exit. An apparent complete page
alone cannot release admission. Install all record causes first. Only accepted
compare-clear of the generation observed at scan start permits task publication
on that pass, subject to all existing coverage and closure requirements. Other
holds can still block admission. A later clean pass can also establish inventory
coverage when the discovery token stayed absent throughout, checked against the
last discovery raise. A stale comparison establishes no such proof.

Directory checks precede entry diagnoses, home before spool and owner before
mode. Among entries prefer foreign, invalid, unknown, unreadable, then persistent
pending. Promote stronger evidence on its page. Only stable enumeration through
normal exit can exclude a stronger entry diagnosis and replace it with a weaker
one. This need not be a clean inventory. An unreadable record cannot exclude
a prior foreign or invalid record, even when another fault outranks the read
failure. A complete listing can still exclude an unknown name. Ordinary
pagination and churn alone produce no alert.

Discovery validates each listed name in its own slot. A distinct pending
successor cannot mask a foreign, invalid or unreadable committed predecessor.
That predecessor supplies diagnostic evidence only. Ordinary reads still
refuse to return it while publication is pending. Either name of a verified
interrupted link pair identifies the same pending obligation.

A valid pending publication qualifies on a fresh sighting in
a different scan at least 60 monotonic seconds after first sight of the same
file signature and exact record. Timestamp each validated sighting at the
read, before later entries or page delivery. Alias, cache and retry selection cannot age it
independently. An unreadable pending name retains prior age without counting
as a sighting. Replacement, proven disappearance or reconciliation resets that
age without releasing any unresolved custody. No timer schedules extra work.

One native observation is in flight. Records are immediately due on startup,
regardless of persisted monotonic timestamps. Retries continue indefinitely at
1,2,5,10,30,60,60… seconds, including observation/publication failures. Live,
unreadable, active-empty and changed-generation targets stay blocked. This service
issues no additional signals; it cannot stop a replacement generation.

`publish_evidence(record, fresh_observation) -> bool` is now wired by daemon
construction after the initial org population loads, before admission. The
standalone coordinator still defaults to no publisher and retains its global
block. A fresh backend observation must prove the original exact target empty
and terminal or positively absent; a daemon lock never supplies native proof.

For Founder abort, the original runner retains bounded submitted-call identities and independent
return acknowledgements, joins stop dispatch, completes its finalizer and releases
the pair guard and exits its org runner lifetime before acknowledging its tail. Its durable
`thread_original_producer_closed` fact binds the exact final lifecycle row,
worker generation, positive effect inventory, validated closed repository streams
and original attempt/record/descriptor bindings. Failed or unclosed effects,
failed dispatch and submission uncertainty cannot publish this closure.

Under move gate → DB lock, the org publisher appends and reads back
`thread_abort_predecessor_quiescent` for the exact (final row, attempt, record).
Closed schemas, duplicate-key checks and the actual ASCII-escaped audit bytes
are bounded to 16KiB; bounded fact history exhaustion refuses recovery. Lifecycle
family validation resumes across turns with unchanged 1024-row/2-MiB page bounds,
a 100-ms yield and a bounded 64-owner cursor cache. Every sibling is decoded from
the beginning, and only the selected owner's last validated state is retained.
Incomplete prefixes cannot supply a final row; appended rows must be validated
before exact-final-row binding. Active cursors are pinned; a full active cache
refuses new scans until one completes. Completed-cursor eviction restarts
validation. Each fact
contains the full target, typed fresh native observations and separate original
producer proof. Same-key retries reuse the committed fact even after uncertain
COMMIT. Prior-daemon abort recovery additionally needs a genuinely proven lifetime
lock and the closure population captured before current-boot admission; missing
legacy thread closure evidence stays blocked except for the separate failed-spawn
rule below. Task owners use the exact launch
boundary and task closure described in the #1993 subsection below.

Every uncertain settled attempt in the abort path needs its own companion. Before publishing the
first new companion, the writer requires coverage of every such attempt by
current-coordinator native checks or validated companions for the same final row.
Checks are staged in memory against the exact record generation, descriptor,
producer closure and final lifecycle row; persisted spool observations do not
supply a fresh check after reconstruction. A changed record or failed/negative
check invalidates its staged native coverage. One proved attempt out of two
therefore publishes no partial companion and retains both the veto and host
block. Once both are proved, per-attempt companions can commit through the
ordinary retry turns. Only complete durable companion coverage retires the exact
returned live/control generation. Lifecycle-v1, settled attempt
bytes, sticky failures and `_validate_append` are unchanged. The service persists
retirement, revalidates the final row again, unlinks the exact record and then
compare-clears only its captured host cause. Publication, changed-row or unlink
failure retains the block for retry. Unrelated sampling/preparation causes stay
closed. The normal 5s thread publisher can then republish the unchanged deferred
successor; no manual step or restart is needed. The bounded
[host-cleanup Model F](formal/host-cleanup/README.md) checks exact-row proof,
append-only history, cause generations, discovery, FIFO and indefinite retry,
with intended negative configurations. It is not Python/systemd proof. Health
projects the live recovery owner as described below; queued-drain closure follows.

### Thread spawn failure before launch (Founder THR-407 seq88, option A)

An ordinary failed thread invocation may retire its unbound Linux cleanup record
without an abort closure. This applies to both existing and future records.
A wrapper can exit before the backend returns a verified running handle.
The rule concerns session launch and makes no claim that the wrapper never ran.

* Require status `failed`, a consumption timestamp and the runner's
  `session spawn_failure before launch` decline, excluding cleanup arming and
  binding errors. A named scope must match the reservation.
  Require exactly one cause, `launch_uncertain`, positive
  `target.prelaunch_absent`, null `target.invocation_id`, no original observation
  or process identities, complete remembered coverage and no prelaunch closure.
* Match the runtime, org, database, thread, invocation, agent, session,
  preparation and last attempt against the validated final lifecycle and owner.
  The producer must have settled without deferral or sticky cleanup failure.
  The last host attempt is committed, settled, unlaunched, non-deferred and
  unresolved. All earlier attempts must be settled and quiescent. Check closed
  preparation streams and exclude pending/running work for that thread, agent
  and session under the move gate and DB lock.
* A host retry shares the runner's control. When the retry commits after a
  settled, quiescent contained launch (such as a clean 429), reset the control's
  launch flag for the new attempt. Keep the earlier launch in its lifecycle row.
  A launch of the retry sets the flag again and rules out this recovery path.
* A retained current owner must match the record and target, acknowledge all
  original returns and have no live owner, worker, control activity or dispatch.
  Prior-daemon recovery requires empty owner and control slots, proven lifetime
  exclusion and a final row at or below the exact startup org's pre-admission
  audit cutoff. Missing PID, daemon death, restart or empty maps alone never
  prove return.
* Count three consecutive fresh checks in this coordinator, with one boot ID
  and at least one second from finish to next start. Require complete process
  checks, matching identity, terminal unit and empty membership. Linux can
  authenticate an unbound target only with `not_found` and an absent cgroup.
  Incomplete, unknown, mismatched or nonempty checks, exceptions, changed
  records and reconstruction discard the streak. Stored observations and
  repeated publication of one observation never advance it.
* Commit and read back a separate `thread_spawn_failure_quiescent` audit fact
  with the rule, ruling, exact owner, record, target, preparation digest, final
  row and all three observations. Retries retain the first committed proof and
  recheck eligibility before exact retirement and generation compare-clear.
  This fact grants no Founder-abort predecessor clearance or attestation.
  No lifecycle, delivery, task or launch-enforcement rule changes.

### Prior-boot task host-cleanup closure (#1993)

Normal host retry initialization (host boundary, ordinal 0, enqueue/not-before
at or before the exact launch audit) does not mean a retry was consumed. The
cleanup-only journal reader accepts that single exact ordinary preparation
under all existing identity/fingerprint/session-purpose/authority guards.
Consumed ordinal >0, provider or scheduled future retry metadata remains blocked.
Retry bytes, budgets and history are preserved; only the existing post-FAILED
producer settlement flags change. Ordinary Pause-unknown recovery is unchanged.

Initial orgs retain genuine `LockProof.proven is True` custody and freeze one
`audit_log` high-water ID before current-boot admission. A dedicated daemon-wide
capture cause stays closed until every initial org has that boundary. An
unavailable scalar read keeps its publisher installed and retries at most one
pending org per turn, still before admission; dynamic attachments gain no custody.
Legacy v1 cleanup owners lack a task ID: only the exact agent/session/preparation/
attempt tuple in a strict `task_native_launch_boundary` started row supplies the
task audit scope. Unit names and retained historical Health launch observations (with separate
UUIDs; recorder removed under THR-408 seq58 on 2026-12-03) supply none.

The authoritative lookup and retry contract is the
[runtime lifecycle contract](../agent-guides/contracts/runtime-lifecycle.md#prior-boot-task-host-cleanup-closure-1993),
including task-local progressing pages, candidate-task uniqueness, exact latest
boundary checks and the frozen cutoff. Its
[host cleanup recovery contract](../agent-guides/contracts/runtime-lifecycle.md#outstanding-host-cleanup-1944-slice-2)
owns the evidence-pending retry and live/unknown fences. These contracts supersede
the former global launch-stream lookup described here.

`task_original_producer_closed` is a strict, duplicate-key rejecting fact, bounded
to the actual 16-KiB ASCII-escaped audit bytes. It binds org/database/runtime,
task/agent/session/preparation/attempt, original launch audit ID/digest, current
task fingerprint and spent step count, exact record/descriptor, remembered
identities and fresh typed native observations, and prior-daemon exclusion.
Complete discovery and fresh complete checks for every outstanding same-session
target precede publication. Native absence alone cannot close a later live attempt.
The exact current SID and latest launch boundary must still match; conflicting
live controls, held/workflow/v2/recovery ownership and unsupported states refuse.
Every remembered identity must have an identity-safe terminal/absent check;
missing coverage remains UNKNOWN. Fact history is capped at 128 rows/2 MiB.

The publisher reuses startup's existing dead-session FAILED/audit/parent-wake
path, with the closure as exact native death proof and an owner recheck at the
writer. It preserves history and spent budgets and never revives a task. Running
jobs are neither signalled nor settled by this path; their independent contract
remains controlling. Existing terminal exact owners can retire, while current
results retain their existing consumption path. Same-key retries after uncertain
COMMIT or failed unlink reuse the original fact and require fresh observations,
current-row revalidation and terminal handoff before exact unlink. Original
thread closure/companion behavior and the daemon-wide admission block are unchanged.

An absent aggregate slice is materialized before arming, including on a fresh
host. Start/query/path/identity readback failure refuses launch with a fixed WHY
and retains the admission block; no user-manager path is guessed and no unarmed
fallback exists. The optional inspection interface defaults to no descriptor.
Non-systemd backends and the ordinary fake test backend keep their existing
behavior: the supervisor skips Linux durable arming. A backend claiming the Linux
name without the Linux implementation refuses arming. This is a Linux-specific
descriptor contract, not proof of cleanup on another backend.

## Measurement

Portable sampling runs at a bounded interval; cadence and inter-sample gaps
are recorded; sampled values are never labeled authoritative. Provenance
distinguishes `kernel` (cgroup/job counters), `sampled` (portable sampler),
and `unavailable`. The supervisor collects samples and hands them to the
backend at finish time; the backend merges them into the receipt. The default
factory wires the process-group backend’s own history sampler. Its in-flight
read and sample sink serialize with finish; no late sample/error changes
finalized evidence. Linux kernel-counter production/provenance stays unchanged.

The supervisor retains a **cardinality-bounded** sample history per attempt
(dropping the oldest past the bound) so the bounded receipt's serialized
sampling gaps stay bounded; the truncated prefix's elapsed span is preserved
as the truthful leading gap — cadence is never presented as continuous or
gap-free truth.

Slice B implements the sampler (`runtime/platform/process_census.py`) and
both backends:

- Linux counters are authoritative where the kernel exposes them:
  `memory.peak` (kernel peak), `cpu.stat` `usage_usec` (kernel cumulative),
  `pids.peak` (kernel process peak). A per-session **exit-watcher** opens
  these counters independently (an absent old-kernel `pids.peak` disables
  only that counter — never the guaranteed memory/CPU capture, and never
  invents provenance) and is woken by a deterministic exit notification
  (pidfd poll / `waitid(WNOWAIT)`; no polling cadence for the exit itself)
  at the process-exit instant while the scope is alive — live evidence: the transient
  scope's cgroup is collected by systemd within ~0.3–0.6 ms of the contained
  process exiting, structurally before `finish` runs on a clean-success
  path, so a finish-time read is too late — and carries the immutable
  observation through wait/reap and actual drain/cancellation/cleanup into
  the finish-time receipt with honest KERNEL provenance (`finish`'s own
  pre-stop read remains the authoritative fallback for paths where the
  process is still running at finish time, e.g. user cancellation / daemon
  drain). Final-read validity is tracked **per counter**: if a counter's
  exit-instant read loses the collection race, that counter's retained
  last-live value is downgraded to `sampled` provenance (never silently
  labeled the authoritative final total/peak merely because another
  counter's final read succeeded) and the receipt records a precise
  per-counter `capture_final_read_lost:<counter>` enforcement event. A cgroup that has **vanished** at finish time is genuine emptiness
  corroborated by a positively-terminal unit state and is recorded as an
  explicit `cgroup_vanished` enforcement event — it never short-circuits to
  a silently-verified CLEAN (an UNKNOWN unit-state interrogation still fails
  closed to INCOMPLETE) and never fabricates kernel measurement.
  `pids.current` is only a best-effort live count: without
  `pids.peak` it is merged honestly with the sampled peak under `sampled`
  provenance and is never labeled authoritative — an empty-tree teardown
  value of 0 must not masquerade as a kernel peak. `memory.peak`'s absence
  on older kernels degrades the receipt to the sampled peak with `sampled`
  provenance **only when a sampled value exists**; a wholly or partially
  absent counter with no sample behind it is `unavailable`, never a
  fabricated zero or a labeled-sampled None.
- Available macOS peaks are `sampled` (resident-sum RSS, cumulative per-process
  CPU, census process count) and never labeled authoritative. Each RSS/CPU sum
  is `None` when no member supplies that counter; a genuine observed zero stays
  zero. When neither counter is available, the sample uses `unavailable`
  provenance while retaining any observed process count.
- Survivor/residue checks are zombie-aware and identity-safe: an unreaped
  zombie answers `kill(pid,0)` but is already dead and is never counted as a
  survivor; a PID is only acted upon when its (pid, start identity) still
  matches.

## Operator observability (receipt publication into existing surfaces)

The daemon wiring (`runtime/daemon/state.py`) binds the supervisor's
`publisher` seam to one process-wide, thread-safe, **bounded in-memory**
`HostSessionStore` (`runtime/daemon/host_session_store.py`). The EXISTING
bounded operator surfaces consume it additively — no schema migration, no
new route, no dependency, no config change:

- `GET /api/v1/metrics` (bearer-authed; `compose_metrics_snapshot`) gains a
  `host_sessions` block: the store's bounded receipt aggregates + recent
  window AND the supervisor's live admission/backpressure/residue view and
  cached capability probe. The block is also persisted by the existing
  periodic writer into `metrics_snapshots` rows (additive; the snapshot
  format marker is unchanged — its semantics are the route-template label
  format, untouched by this slice; legacy rows stay readable).
- `GET /api/v1/health` (unauthenticated liveness) gains a **bounded,
  non-sensitive** `host_sessions` block only when the supervisor is wired
  (idle states omit `host_sessions`; all states include `status`,
  `active_runtime`, `update_busy`, `api_contract` and `release` per the
  [current health contract](../agent-guides/web-and-cli.md#host-compatibility-health-metadata)): receipt
  aggregates and admission/backpressure counts yes; the per-receipt recent
  window, censused survivor identities (PIDs / start identities), and the
  backend probe evidence string (a failed probe can embed raw exception
  text) are dropped so the public surface never leaks process identity or
  raw diagnostics; the stable backend classification (healthy / capability
  levels) stays observable.

### Cleanup recovery notice (#1944 C12)

`host_sessions.residue.cleanup_recovery` is an optional, fixed-shape projection
of the coordinator and accountant, shared by authenticated metrics and public
health. It carries `state` (`idle`, `checking`, `retrying`,
`publishing_evidence`, `unavailable`), exact `outstanding_count` and `cause_count`,
UTC `last_checked_at`/`next_check_at` (old-boot monotonic values are omitted), a fixed `reason`, and optional fixed
`host_cause`. Counts cover the complete outstanding inventory, including pending
publications and unresolved live records, deduplicated by record; they are not
limited by the 64-receipt window. A nonblocking coordinator I/O read yields null
counts/times while a check is in flight. No descriptor, org/unit/process identity,
raw exception or arbitrary cause text is included in this projection.

Optional `discovery_reason` identifies the last substantiated discovery problem
while rechecking. Its closed values are `home_owner`, `home_mode`, `spool_owner`,
`spool_mode`, `directory_unsafe`, `directory_unavailable`, `foreign_record`,
`invalid_record`, `unknown_entry`, `read_unavailable` and `persistent_pending`.
It survives busy or stopped observations without overriding publication,
survivors, pressure or availability. Omit it on verified success or without a
known problem. Compact aggregate snapshots can retain it. Scalar history gains
no field. Neither the code nor any local warning participates in admission.

A live, scheduled recovery task is required to claim checking/retrying or evidence
publication. A closed, stopped, failed or absent task projects `unavailable`,
without a next-check promise. Zero cleanup records with another accountant block
projects `idle/unrelated_block`; it does not imply admission. Older daemons may
omit the entire field, which makes no recovery claim. Health's existing 15s poll
renders the small English/zh-CN notice, counts and known times; there is no new
route, manual action or locale-triggered request. Survivor and pending-evidence
copy explains that new sessions remain paused; unavailable copy promises no retry.

The Health notice and Work now panel use fixed localized discovery guidance.
The most recent verified problem can remain visible while rechecking. Only
fresh active observations can promise automatic checking. Failed refreshes
and stale readings label the previous results and suppress the next check.
`happyranch web` uses its existing health GET to warn on a known discovery
block while preserving normal browser launch, URL and exit behavior.

`host_cause=inotify_watch_pressure` is advisory evidence of low file-watch
capacity, observed read-only in this existing health observation path. On Linux,
one same-UID inotify instance using at least 95% of
`/proc/sys/fs/inotify/max_user_watches` is a positive lower bound; never sum
possibly duplicated/inherited fds. Each observation is capped at 50ms, 256 `/proc`
entries, 64 fds/process, 65,540 fdinfo lines/instance, 8MiB total and a 65,536-watch
allowance. Unreadable, distributed, larger-limit or out-of-budget usage stays
unknown: absence of this advisory code does not establish available capacity.
The UI explains that stop detection may lag and recovery keeps retrying only
while the actual coordinator is active. The observation never supplies process
absence proof, changes admission, raises limits or alters original durable WHY.

**Boundedness is by construction:** the store retains at most 64 receipts
(oldest dropped); aggregate maps are keyed by the fixed terminal-reason /
cleanup-status vocabularies (bounded by the enums), never by session/org/
task identity; the censused survivor identity list is truncated to a bounded
exposure (exact count preserved); evidence strings and enforcement-event
lists are truncated; the `recent` window is newest-first with a fixed
per-receipt summary shape.

**Provenance/capability honesty is preserved:** peak aggregates are grouped
**per provenance** (`kernel` / `sampled`) so an authoritative counter is
never blended with a sampled estimate; `unavailable` values are counted,
never rendered as fabricated zeros; capability levels are reported exactly
as declared by the cached probe (three-state), never inferred from OS names.
The unauthenticated surface drops per-receipt detail entirely.

**Publication failure is operationally contained:** a raising publisher is
caught at the supervisor's `finalize_once` seam and logged — it never
replaces the primary terminal reason, never disrupts the cleanup ordering
already completed (finish → residue accounting → publish → release), and
never leaks the admission lease (released exactly once in the run loop's
`finally`; the caller's `on_terminal` hook still fires with the real
outcome). The read path is likewise failure-contained: a broken
store/supervisor read degrades to a bounded unavailable shape and can never
crash the route or the periodic writer.

## Policy inputs

`PolicySnapshot` is an immutable per-invocation snapshot of explicit canary
inputs: global session cap, producer envelope (11), Linux `<=11` non-binding
shadow cap, macOS binding cap (4), cleanup grace (low-single-digit), and a
conservative best-effort survivor threshold. These are never derived from
host resources (CPU count, RAM) at runtime. `16 / 64 GiB / 72 GiB / 4096
PIDs / 2800% CPU` remain unapproved measurement candidates.

### Fixed initial Linux enforcement policy (Slice C, founder-approved)

In addition to the admission canary inputs, real supervised sessions get an
**immutable per-invocation enforcement envelope** (`runtime/platform/
enforcement_policy.py`) selected deterministically from the existing
`AdmissionRequest.invocation_kind` and applied **only** by the healthy
Linux systemd/cgroup-v2 capability backend at `launch`:

| invocation kind(s) | MemoryHigh (soft throttle) | MemoryMax (hard ceiling) | TasksMax | CPUQuota |
|---|---|---|---|---|
| `task` | 14G | 24G | 1024 | never emitted |
| `thread` / `dream` / `wake` / `schedule` | 2G | 4G (exactly) | 1024 | never emitted |
| unknown kind | 2G (conservative — never the task envelope) | 4G | 1024 | never emitted |

* **MemoryHigh vs MemoryMax semantics are load-bearing**: MemoryHigh is the
  **soft throttle** (above it the kernel slows the cgroup — the session
  keeps running, degraded); MemoryMax is the **hard ceiling** (above it the
  cgroup is OOM-killed/refused). Soft throttle always sits strictly below
  the hard ceiling, or the ceiling is meaningless. Names/docs/tests never
  conflate the two.
* **No `CPUQuota` is emitted for real sessions.** The probe keeps its
  deliberately tiny probe-only values (16M / 4 tasks / 10% CPU incl.
  `CPUQuota`) and they are never confused with real session policy.
* Properties are emitted as exact byte integers
  (`--property=MemoryHigh=.../MemoryMax=.../TasksMax=...`) and **verified
  as applied** byte-for-byte in the scope's cgroup (`memory.high` /
  `memory.max` / `pids.max`) at launch — a mismatch fails the launch closed
  (never a silent best-effort claim of guaranteed limits).
* An **already-exited target is terminal and fail-closed**: when the process
  exits before launch resolves its scope, launch never returns a
  RunningHandle — even if the transient scope's ControlGroup is still
  queryable and the three files exactly match. The exact applied-limits
  verification still runs and is preserved as diagnostic evidence in the
  raised :class:`BackendLaunchError`, then the scope is stopped and the
  dead process killed; the caller abandons the pending handle
  (SPAWN_FAILURE, admission released exactly once, no ``on_started``
  callback, no receipt).
* Selection is immutable and deterministic: the same kind resolves to the
  same frozen policy, including across 429 retry/reacquire. macOS stays
  honestly capped/best-effort (no limits applied); passthrough/unsupported/
  degraded backends remain explicit about unavailable enforcement.

### Bounded receipt attribution (Slice C)

Receipts carry **bounded attribution sourced only from existing
`AdmissionRequest` data** — `invocation_kind` and `executor_profile` —
populated honestly by every backend at `finish` (Linux, macOS,
passthrough, and test fakes). The bounded store:

* aggregates by the **fixed canonical invocation-kind vocabulary** (task /
  thread / dream / wake / schedule); unknown/empty kinds fold into a
  single `other` bucket, so aggregate-map cardinality never grows with
  input (**no dynamic attribution keys**);
* carries the bounded kind + **redacted executor profile** per receipt in
  the authed `/metrics` recent window (length-bounded to 64 chars,
  character-scrubbed to `[A-Za-z0-9._-]` — the profile is externally
  influenced registry/config data);
* keeps the unauthenticated `/health` **non-sensitive**: the per-receipt
  recent window stays dropped there, so per-receipt attribution never
  reaches the public surface (only the fixed-vocabulary counts remain
  observable, like the existing by-terminal-reason/by-cleanup aggregates).

## Rollout sequencing

- **A — common shadow core (PR #715):** contracts, admission, lifecycle,
  receipts, plus the founder-approved real-caller wiring: schedule fires run
  through the supervisor with the honest no-enforcement passthrough backend
  and the daemon drain calls `shutdown()`; no enforcement, provider/producer,
  or other-producer changes.
- **B — lifecycle containment (PR #719):** the real Linux systemd/cgroup-v2
  and macOS process-group/census backends behind the capability factory,
  portable identity-safe sampling, and the mandatory success-path descendant
  test gating the canary. Linux ceiling 11 stays non-binding shadow; macOS
  starts at binding cap 4. The wired schedule producer keeps the honest
  no-enforcement passthrough because its executor subprocess could not be
  contained until the executor launch bodies were wired.
- **B′ — real task sessions (TASK-5810/TASK-5811):** wire the daemon-wide
  supervisor through the actual task producer and BOTH executor Popen launch
  bodies. Task sessions now launch into the selected capability backend
  (real Linux/macOS when the operational probe is healthy, honest passthrough
  otherwise), own a real admission lease + cancellation token, register an
  opaque cancellation/cleanup control with `SessionTracker` (PID stays
  diagnostic/restart evidence only), defer the 429 retry to the supervisor
  (finish/release/sleep/reacquire with original enqueue age + fresh backend
  handle), and finish containment before exactly-once lease release on every
  terminal path — the supervisor's terminal hook clears the SessionTracker
  control/PID/session on the final path (after finalization, before lease
  release; ownership-safe against a newer session). Registration/lookup of
  the control and PID diagnostics is generation-versioned by session_id (a
  superseded invocation's late registration is rejected, its cleanup is a
  no-op, and cancellation resolves only the currently active generation). The
  schedule producer's launch body adapts to the contained mode (real argv) while keeping its
  behavior, and its honest-passthrough branch disables executor-internal 429
  retry so the supervisor is the single retry owner (same values, no
  multiplication). Thread/dream/wake producers remain unwired.
- **B″ — receipt observability (this PR):** the supervisor's publisher seam is
  bound to one bounded in-memory `HostSessionStore`; the existing `/metrics`
  snapshot (live + persisted) and the unauthenticated `/health` liveness
  probe gain the bounded `host_sessions` block (receipt aggregates + recent
  window, live admission/backpressure, residue census/gate, cached capability
  probe). Publication failures are contained at the supervisor seam. No
  schema/dependency/config/provider/producer change; thread/dream/wake stay
  unwired.
- **B‴ — thread/dream/wake producers (TASK-5967):** wire the remaining top-
  level producers (`thread_runner.run_invocation`, `dream_runner.run_dream`,
  `wake_runner.run_wake`) through the same daemon-wide supervisor. Each
  invocation owns a real admission lease + atomic ownership at grant,
  launches through the selected capability backend, finishes containment
  before exactly-once lease release on every terminal path
  (finish → residue → publish → release), and a daemon drain/cancellation
  that interrupts a producer leaves its row for the existing daemon-restart
  recovery (threads reaped/replaced, dreams `recover_running_dreams`, wakes
  `recover_running`) instead of settling it. Thread-specific semantics are
  preserved: the Claude session-not-found eviction fallback and the THR-071
  no-callback nudge re-invoke run as additional supervised phases, each
  publishing its own honest bounded receipt. The legacy uncontained path
  remains when the supervisor is absent (tests / idle state).
- **C — bounded enforcement + receipt attribution (this PR):** the founder-
  approved fixed initial Linux policy above is applied to real session
  scopes (exact systemd-run properties, applied-verified, no CPUQuota),
  and receipts carry the bounded attribution. macOS remains honestly
  capped.
- **D — evidence-based policy proposal:** only then propose session/resource
  limits, fairness complexity if needed, and provider-ceiling/spacing changes.
- **E — future Windows backend:** separate supported-platform release after
  its CI/installer/deployment contract is approved.

Rollback is configuration-selected backend disablement plus restoration of
the prior executor launch path while current provider/producer limits remain
intact. Never roll back by skipping cleanup or relabeling missing capability.

## Tests

Unit tests (all CI hosts): FIFO/aging, queued cancellation, pressure
hysteresis/gates, cap tightening, retry release/reacquire, exactly-once lease
release, `finish()` ordering for every truth-table row, primary-terminal-
reason retention under cleanup failure, idempotent finish/cancel races,
provenance preservation, policy immutability, capability-conditional residue
and reconciliation, plus the **deterministic concurrency matrix** — shutdown
and cancellation at every transition (before admission, queued,
grant→registration, registration→launch gate, gate→bind, after bind/body,
concurrent normal completion, cleanup in flight, retry/429 re-entry) — proving
one durable first winner, no body entry for pre-bind terminal winners, no
lost attempt, no leaked active registration, and exactly-once abandon/finish,
residue accounting, receipt, and lease release. The real producer (schedule
fires) is exercised in `tests/daemon/test_schedule_fire_integration.py`.
Slice B adds: census/sampler tests (real process trees on `/proc`, identity-
reuse rejection, zombie exclusion, gap/peak merging); Linux backend unit
(fake systemd seams) + real integration (probe no-residue, launch-into-
scope, mandatory success-path descendant cleanup, KILL escalation,
counter provenance, abandon) gated on the operational probe; macOS backend
unit (ownership refusal, TERM/KILL, survivor accounting) + real POSIX
integration (group cleanup, escaped-`setsid` best-effort survivor); factory
selection tests (probe-driven, honest fallback, capability-branching
callers); and supervisor+backend end-to-end (clean success, nonzero,
shutdown drain, cancellation). The Windows CI gate arrives with its
backend slice.

## Held boundaries

Deployment/restart, daemon-service promotion/crash binding,
provider-default-unlimited behavior, provider/pool/launch-spacing changes,
DRR/weighted resource classes, new top-level dependencies, schema/migrations
or overloaded-column semantics, permission/sandbox changes, auth/credentials/
notification changes, and Windows implementation are explicitly held for
later founder rulings.

### THR-346 S5 repository refresh on Darwin (2026-11-11)

Repository refresh admits a healthy `macos-process-group` probe declaring
`KILLS_TREE_BEST_EFFORT=BEST_EFFORT`; Linux's existing guaranteed admission is
unchanged. Passthrough, unhealthy, missing capability and unknown best-effort
backends remain refused. A Git descendant that leaves both the process group
and the identity-safe descendant census (e.g. setsid plus reparenting) may escape
detection. Engineering accepts this residual risk for the bounded refresh Git
operations (fetch, merge --ff-only and configured recursive submodule checkout).
Mac capability reporting remains BEST_EFFORT. Positive refresh still requires
the original settled Popen, non-passthrough Boolean-quiescent receipt, no
survivors, non-incomplete cleanup, no cleanup error and the same request.
Detected survivors or uncertain/unavailable census retain false/stale status
and latched uncertainty; settle, residue and lock order are unchanged.

Refresh precedes only its caller's executor, not every workspace session.
Linux and Darwin share Git's index/ref locks and the cooperative common-Git-dir
lease; there is no workspace-idle claim or new admission reservation. The
governing [preparation contract](../agent-guides/contracts/runtime-lifecycle.md)
describes the unchanged original-owner completion and evidence requirements.

### THR-346 S1 macOS correction (2026-11-10)

The libproc `proc_bsdinfo` layout includes `pbi_xstatus` between status and PID.
Initialization checks both its 136-byte size and a real self PID/PPID decode;
an incompatible or unavailable observation refuses backend construction. Merely
importing the macOS backend does not load libproc. The capability factory catches
construction/probe failure and selects its existing honest passthrough fallback.

The manual native `teardown` suite exercises product selection, a three-generation
session tree, one resource sample and normal finish. Independent `kill(pid, 0)` /
ESRCH checks for all spawned PIDs precede probe-owned fallback cleanup, so cleanup
cannot hide a falsely quiescent receipt. Separate subprocess fault injection
checks import and passthrough selection with libproc unavailable. Linux reports
skipped JSON; static checks establish no native behavior. Native evidence for
S1 remains pending until the one authorized Jenkins job is observed at its exact
source SHA. No frozen-app build, deployment or restart follows from this suite.

### THR-346 S1 checked-read diagnosis (2026-11-11)

`sample` reaches `_snapshot_members` → `read_all_checked` → `MacProcReader.read_all`
→ `_LibProc.bsd_info` for every enumerated PID. Launch already uses this checked
snapshot and retains any failure as sticky uncertainty. The S1 layout/self-check
correction did not introduce these calls. The permissive selection probe can
succeed before a later checked scan refuses a native read.

Checked identity exceptions now retain PID, returned/expected bytes and errno/name.
No unreadable row is excluded: a foreign UID alone cannot disprove lineage or
escaped group membership. In particular EPERM, unknown short reads and opaque
same-owner processes remain fail-closed; later readability cannot erase prior
uncertainty or fabricate a clean/quiescent receipt. Native errno evidence is
required to establish the earlier build's cause; this is not a claim of a
permission/race repair.

The existing teardown suite records at most eight failed reads and later numeric
OS PID/PPID/PGID/UID/RUID context for at most four distinct PIDs, explicitly
separating known probe workers from unknown descendant status. It compares the
full product BSD decode for self and all workers to independent OS identities,
and exercises missing/zero task counters on real census rows through both
samplers with a probe-only wrapper that is restored afterward. Sample failure
still attempts product finish and records refusal/no receipt distinctly from
probe rescue. Rescue precedes optional bounded `ps` enrichment. Worker launch
records retain native PID/start-time identities; each TERM/KILL requires a fresh
matching identity, or retained unreaped direct-child ownership for a partially
ready root. ESRCH/reaping permanently retires the worker. Unreadable or mismatched
identity permanently forbids signals and remains unknown residue, never clean;
a recycled PID cannot reactivate a retired worker. Rescue signals individual
identities, with no saved-group broadcast or atomic identity-and-signal claim.
Native and frozen-app acceptance remain separate outstanding
evidence; no new job, trigger, deploy or restart is introduced. `truth` is unchanged.

### THR-346 S1 EPERM identity fallback (2026-11-11)

This correction supersedes the unresolved-EPERM diagnosis above.

Build #3 at `4fa5e4b78f79b723893e3d82ea442fd57088309b` established EPERM on
one host PID during the all-PID checked scan. Other foreign-UID processes were
readable; UID/PPID never authorizes row exclusion. EPERM alone now triggers a
read-only `CTL_KERN/KERN_PROC/KERN_PROC_PID` sysctl identity fallback.
Apple XNU `xnu-11417.101.15` public `proc.h`, `sysctl.h`, `vm.h` and type
headers pin the arm64/x86_64 LP64 layout: `kinfo_proc`648 bytes, `extern_proc`296,
PID40, state36, PPID560, PGID564, effective UID420. Product checks these sizes/
offsets, exact returned size, requested PID, state and start-time ranges, and
cross-checks its own identity with libproc/OS before admitting this ABI.
ESRCH or successful zero-length sysctl means gone. Other errors/malformed data
remain unknown; unresolved checked rows still poison observation permanently.
Fallback identities participate in the same lineage and group decisions as
libproc identities. They carry no task counters/nfiles; RSS/CPU is unavailable.
A missing member counter makes that whole counter aggregate unavailable in both
samplers; a completely observed zero still has sampled provenance.

The teardown probe compares sysctl and independent libproc PID/PPID/PGID/start
time for self/parent/child/grandchild and records bounded numeric distinct PID,
read and triggering-errno counts for successful fallback use. Existing truth
helpers and rescue authentication/bounds are unchanged. Native execution at the
repaired head and frozen-app acceptance remain NOT RUN here.

**Open manager question; finish behavior unchanged.** The current macOS section
requires unknown observation to raise cleanup/measurement failure. Consequently
finish still refuses before TERM/KILL on unresolved census uncertainty and its
direct-child wait may time out (as build #3 demonstrated). This conflicts with
the broad terminal-teardown and INCOMPLETE wording above. Returning only an
INCOMPLETE/non-quiescent receipt in the backend would weaken the existing
supervisor gate for finish-only macOS uncertainty: its best-effort receipt path
does not itself mark measurement failure without an earlier sampler error.
Reconcile the exception/receipt and authenticated termination contracts, plus
any supervisor scope, before a separate lifecycle repair. This annotation
records the conflict rather than changing that policy or claiming termination.

### Queued thread drain with positive no-launch closure (#1944 slice 4)

A refusal before executor submission raises the existing typed deferral path.
Cancellation in the host FIFO likewise defers before `backend.prepare`; genuine
materialization, preparation and abandonment failures retain their failure and
cleanup uncertainty. Original worker/context returns and stop dispatch are joined.
The DB-only finish tail stays under the retained runner lifetime and does not
request closed native admission. Founder-aborted invocation rows stay terminal.

Pre-submit refusal includes a REPLY interrupted on the pair lock after the
runner fence (#2210). The first interruption must precede any submission or
prior cancellation signal. After acquiring the lock and joining dispatch,
the original owner verifies the unchanged pending receipt, exact queued slot
and empty running slot. It reads back the certificate by audit ID and value
before commit. Failure retains ownership. See the
[shutdown contract](../agent-guides/contracts/runtime-lifecycle.md#queued-thread-drain-1944-slice-4).

On these two drain paths only, the original owner appends `thread_no_launch_closed`
in the existing thread/agent audit scope before its ordinary lifecycle deferral.
Its strict, at-most-16-KiB payload binds the selected final row, full thread owner,
worker generation/returned submissions, closed effect inventory, validated closed
repository-preparation digest, and the unchanged explicit retry state. No attempt
or possible launch may exist. An empty map, missing PID or absent journal proves
nothing. Open/failed repository preparation and failed prepare/abandon never gain
this certificate. Lifecycle-v1, settled attempts, sticky cleanup failures and
append validation remain unchanged.

Normal startup captures the pending population before any org recovery tail,
with a proven lifetime-lock exclusion. The prepass runs before delivery cutover,
recovery and generic reaping. It rechecks the captured invocation and exact final
row/certificate, preparation streams, absence of current original owners, open
thread/participant, delivery permission and move holds before appending one real
`deferred=true, producer_settled=true` lifecycle row. Existing bounded readers and
the 4096-row/2-MiB capture sentinel refuse exhaustion. Repeated passes append
nothing. Startup and periodic `runnable_tokens` can publish the same pending
followup or reply. Queue deduplication spans queued and in-flight work.
This grants no new delivery permission, retry allowance or native census
exemption. Historical no-attempt/unsettled rows without positive closure remain
blocked, and terminal followups are never revived.
