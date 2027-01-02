# ADR 0001 — Per-Provider Shared Executor Throttle

- **Status:** Amended on 2027-01-01 by THR-465 and #2314
- **Date:** 2026-06-12
- **Issue:** [#85](https://github.com/t-benze/happyranch/issues/85)
- **Thread:** THR-017 (founder-ratified architecture, approach (b))
- **Tasks:** TASK-217 (design), TASK-225 (implementation)

## Current decision

Use daemon-wide paired task and host admission for concurrency. At eight
busy Codex tasks a ready reply can now enter as session nine when effective
host capacity is thirteen and the remaining gates allow it. A second
per-executor ceiling could reserve a host lease while blocking that launch.
Remove it across all keys, including custom and passthrough launches.
Both legacy ceiling settings still load but are ignored.

Keep per-key launch spacing and bounded retries for unsuccessful rate
limits only. Supervised attempts release their lease before backoff and
acquire a fresh lease and handle. Direct launches retain the throttle retry
owner. See [current admission](../specs/2026-08-24-host-resource-concurrency.md#live-admission-thr-465-and-2314).

## Original context and decision (historical)

The remainder records the 2026 design. The ceiling, slot waits and related
configuration guidance below are superseded.

### Context

Two independent launch pools shell out to the same provider CLIs with **no
shared ceiling**:

| Pool | Site | Cap before this change |
| --- | --- | --- |
| Task `run_step` workers | `app.py` → `queue.start_workers(n=settings.queue_workers)` | `queue_workers` (default/deployed 6) |
| Thread-reply workers | `app.py::_lifespan` → `[thread_worker_loop(...) for _ in range(4)]` | hard-coded 4 |

Peak concurrent subprocesses for a single provider was therefore **additive**
(`queue_workers + 4`, e.g. 6 + 4 = 10) on **one** provider account. Rate limits
are per-account-per-provider, so bursts walked straight into 429s — the
TASK-110/136/151/163/194 retry storms were all transient 429 session-limit
failures.

Originally both surfaces converged on a single synchronous call on an OS
thread.

- **Task path:** queue worker thread → `Orchestrator._run_agent` →
  `executor.run()` → **`executors._run_command`**.
- **Thread path:** `thread_runner` → `loop.run_in_executor(None, ...)` →
  `executor.run()` → **`executors._run_command`** (same function, on the default
  thread-pool thread).

## Decision

Use a **process-wide, per-provider throttle** (`runtime/orchestrator/throttle.py`,
class `ProviderThrottle`). Keyed by provider string (`claude | codex | opencode |
pi | ...`), it holds three gates:

1. **Ceiling** — a lazily-created `threading.BoundedSemaphore(ceiling)`. A
   `threading.BoundedSemaphore` is the one primitive that gates both the task
   path and the thread path with no async/sync impedance, because both land on
   OS threads.
2. **Spacing** — a per-provider `Lock` + last-launch monotonic stamp; sleeps the
   residual minimum inter-launch interval before stamping the new launch.
3. **Reactive 429 retry** — a backoff schedule. On a detected rate limit the
   launch **releases its slot**, sleeps `backoff[attempt]`, re-acquires, and
   retries.

For contained task, wake, schedule and dream sessions (THR-433) and thread
replies (#1307), the supervisor calls the producer's `prelaunch_wrapper`
after preparation and cancel registration.
`run_contained` acquires the slot and applies spacing before final commitment
and spawn. Otherwise a burst can leave Claude waiting for stdin past its
three-second limit. The executor reuses that admission through communication,
and the slot releases after cleanup. The supervisor alone tracks retries and
re-admits each eligible 429 with a fresh handle. Passthrough still acquires
inside the executor before self-launch, with supervisor-owned retries.

For direct launches, `_run_command` still owns the full loop.

```
acquire provider slot                       # ── per-provider CEILING (blocks if saturated)
  for attempt in range(1 + len(backoff)):
    spacing_gate(provider)                   # ── proactive SPACING
    result = <existing Popen + communicate>
    if not (result.rate_limited and not result.success) or no attempts left:
        return result                        # ── retry ONLY a FAILED, rate-limited launch
    release slot; sleep(backoff[attempt]); re-acquire slot   # ── reactive 429 BACKOFF
release slot                                 # ── finally: freed on success/error/timeout/exception
```

### Why per-provider, not global

The founder's hard requirement: a Claude session must **not** consume a slot
that would block a Codex session. Rate limits are per-account-per-provider, so
the ceiling is keyed by provider — each provider gets an independent semaphore.
A dedicated regression test
(`test_provider_isolation_claude_saturation_does_not_block_codex`) proves
provider A at its ceiling does not delay provider B; it is the founder's hard
merge gate.

### Why release the slot during backoff sleep

A backing-off session that kept its slot would **effectively lower the ceiling**
— the founder explicitly forbade lowering ceilings. Releasing during the sleep
keeps the ceiling honest and lets a healthy session use the slot meanwhile. The
slot is freed in a `finally` so it is released on success, error, timeout, AND
exception.

### Retry idempotency

The 429 retry re-launches **only** when the prior attempt both **failed**
(`success` is False / non-zero exit / session-limit error) **and** was
rate-limited — the subprocess did no useful work and never called
`report-completion`, so re-launching is idempotent. `on_started` simply
re-stamps the new pid into `SessionTracker` (overwrite, safe). A
partial/successful session is **never** retried, even when its output matched a
rate-limit signature. The gate is `rate_limited and not success` in
`ProviderThrottle.run`, with `success` defaulting True so an indeterminate
result is treated as success (conservative: never spuriously relaunched).
Because a genuine transient 429 IS a failure, gating on failure does not weaken
the de-bursting purpose. Every real 429 is absorbed by in-process backoff; any
429 that survives all backoff attempts marks the task terminal FAILED with no
daemon successor (TASK-3604). Recovery is explicit manager/founder action.

### Normalized `rate_limited`

`ExecutorResult` gains an additive `rate_limited: bool = False`, set centrally in
`_run_command` from a shared `is_rate_limit_signature(text)` helper.

> **Post-TASK-3604 note:** The original design routed surviving 429s through
> `run_step._classify_failure_kind` to a heavy auto-revisit path (a whole new
> task session). `_classify_failure_kind` and the automatic successor mechanism
> were removed in TASK-3604. Surviving 429s now reach the terminal FAILED path
> — the task is marked FAILED with no daemon successor. Recovery is explicit
> manager/founder action. Provider backoff is still the primary defense line;
> the in-process retry schedule absorbs the vast majority of transient rate
> limits before reaching the terminal-failure handler.

### Layer-1 audit surfacing

The throttle exposes an optional `on_throttle_event(action, payload)` callback,
wired at the two call sites (`_run_agent` for tasks, `thread_runner` for threads)
to a closure that writes via the **existing** `insert_audit_log(...)`. Two new
action strings — additive action+payload only, **no** new/altered SQLite columns
and **no** row-shape change (precedent: `revisit_of`,
`agent_session_evicted_fallback`):

| action | fires when | payload |
| --- | --- | --- |
| `executor_slot_wait` | a launch waited >0s for a provider slot (burst signal) | `{provider, wait_seconds, ceiling}` |
| `executor_rate_limit_backoff` | each 429 backoff handled by the throttle. Contained supervisor retries do not emit this event. | `{provider, attempt, backoff_seconds}` |

`task_id` carries the task id or `THR-` thread id exactly as the other
thread-scoped audit rows do. Wake, schedule and dream runners supply no
throttle callback and emit neither action.

## Chosen schedule (config keys, all new — within authority)

| Key | Default | Rationale |
| --- | --- | --- |
| `executor_ceiling_default: int` | **8** | Founder-set at the THR-017 checkpoint (raising the proposed 6 → 8). Holds total concurrent provider subprocesses ≤ 8 regardless of which pool launches them — below the bursty additive 10, with more parallelism headroom than 6. Per-deployment tunable. |
| `executor_ceiling_overrides: dict[str,int]` | `{}` | Per-provider override (config.yaml), e.g. a roomier Codex account. |
| `executor_launch_spacing_seconds: float` | **1.5** | Midpoint of the issue's 1–2s. De-bursts simultaneous chain fan-out with negligible throughput cost given multi-minute sessions. `0` disables. |
| `executor_rate_limit_backoff_seconds: list[int]` | **[5, 15, 45]** | Exactly the issue's suggestion. Up to 3 retries ≈ 65s of in-process backoff. Surviving failures reach terminal FAILED handling — no daemon successor is spawned (TASK-3604). Empty list disables retries. |

## Scope deliberately left unchanged

- The hard-coded `range(4)` thread pool and configured `queue_workers` stay as
  **producers**; the semaphore is the real consumer-side cap. Resizing pools is
  unnecessary once the ceiling exists.
- `thread_runner._invocation_lock` (per-`(org, thread, agent)`, provider-agnostic,
  THR-042) serializes active thread invocations for the same org/thread/agent
  across all executor providers (Claude, Codex, opencode, pi). Formerly
  `_session_lock` and Claude-only; now provider-agnostic. Claude-only
  session-resume behavior (`get_thread_session` / `update_thread_session`,
  `resume_session_id`, delta-prompt building, eviction fallback, watermark
  advancement) is unchanged and remains gated to Claude. No permission-surface
  change.
- No change to the permission model, Codex sandbox flags, opencode permission
  map, Claude `--allowedTools` generation, auth/bearer-token flow, Feishu, or
  notification routing. The throttle is purely a launch-timing wrapper.

## Consequences

- Total concurrent subprocesses per provider are capped at the ceiling across
  both pools; bursts that previously hit 429s are de-bursted and the survivors
  are absorbed by backoff. Surviving failures reach terminal FAILED handling
  — no daemon successor is spawned (TASK-3604). Recovery is explicit
  manager/founder action.
- A new daemon-wide singleton (`get_throttle()`) is built lazily from `Settings`;
  tests install a deterministic instance via `set_throttle`/`reset_throttle`.
- Spacing adds at most `executor_launch_spacing_seconds` of latency between
  same-provider launches — negligible against multi-minute sessions, and `0`
  disables it for latency-sensitive deployments.

## Known risk

`is_rate_limit_signature` matches the same stdout/stderr substrings the
classifier has always used, so a genuinely **successful** session whose output
happens to contain "rate limit" / "hit your limit · reset" still has
`rate_limited=True` set on its `ExecutorResult`. That flag is cosmetic on the
success path: the reactive 429 retry is gated on launch **failure**
(`rate_limited and not success`), so a successful flagged session is **never**
relaunched — no duplicated commits/pushes/completion rows/thread replies. The
flag had no other consumer at the time of writing (`run_step._classify_failure_kind`
was its sole failure-path reader; that function was removed in TASK-3604).
The success-path flag therefore has no downstream effect. The self-referential
false-positive risk is therefore contained to a harmless flag, not a spurious
relaunch (regression tests:
`test_successful_result_flagged_rate_limited_is_not_relaunched` and
`test_failed_rate_limited_result_still_retries_full_schedule`).
