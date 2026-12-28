# Jobs — Design Spec

> **THR-436 update.** Current [preset availability and retained history](../agent-guides/contracts/reusable-workflows.md#withdrawn-preset-history) supersede any Draft → Review launch or registration guidance here. Original evidence is preserved.

## Automatic job admission — THR309seq1

Obtain any required content authorization in an existing thread BEFORE job
submission. From a genuine active ordinary task/session, omit deprecated
`review_required` or set it false; rationale is optional context. Parsed true
refuses422 `review_required_removed` after the existing identity/purpose/title
checks and before allocation. New CLI true exits2 before HTTP; never silently
flip/retry. Old clients may need an upgrade or optional rationale for false
mode. New clients cannot change old-server policy; deployment is separate.

Accepted jobs use existing automatic admission, limits and Pause/owner checks.
HTTP201/CLI exit0 is admission, never successful script execution. False
nonpersistent defaults300s; persistent defaults unbounded; explicit1..86400s
wins. Natural nonzero remains completed/nonzero and is an unsuccessful operation.
Inspect actual reason/exit/output and retain all partial/unknown-launch evidence.

Manual `POST /jobs/{id}/run` is a nonexecuting410 `job_manual_run_removed`
compatibility tombstone after existing auth/model/unknown/hold/nonpending checks.
`jobs run` and `scripts run` exit2 locally. Both Web detail surfaces expose
reject for pending and stop for running, with output/history intact. Historical
review fields and true pending rows remain unchanged and never auto-launch on
startup or Resume. `pending_review_jobs` remains the actual pending+true legacy
disposition backlog. Inspect and explicitly reject one ID with a reason when
appropriate; no bulk disposal, migration or automatic resubmission.

Shared side-effect-free cwd/interpreter preflight runs before insertion. A real
later prerequisite loss can settle only the authenticated false pending,
never-started, proven-no-launch owner under the existing locks/lease/provenance:
failed/spawn_failed, NULL exit/start, actual finish, bounded diagnostic and genuine
submitting-agent failure audit, no start audit. Journal settlement commits with
the row/audit; the existing all-terminal wake runs after commit. Hold/owner/session
refusal, lost CAS and possible launch are never converted into this failure.
Errors identify a committed failed job_id/status. Reserved-launch failures keep
their actual running-to-failed semantics. No runner limits, terminal predicate,
root Pause algorithm, schema/auth/permission/credential or general notifier change.

Wait on actual owned nonterminal IDs through status=blocked/waiting_on_job_ids,
then authenticate the receipt on resume. A job already terminal needs inspection,
not a new wait; reject is a nonexecution disposition, never script success.
Completion-recovery sessions cannot submit; a thread invocation token is not a
task session. Job admission grants no content authorization or lasting permission.


## Truthful Stop and durable results — THR321seq6

Stop is a signal request against the actual DB attachment/job/original native
preparation/attempt/runner/Process, never ownership inferred from matching IDs.
Two orgs may allocate the same job/task IDs. Registration precedes launch;
duplicate live or uncertain owners refuse. Signal, first real cause, removal,
terminal write and postcommit release compare the captured owner. An earlier
actual timeout/output cap/task/shutdown/Stop cause survives later requests;
ProcessLookupError removes only that unsuccessful request's provisional cause.

HTTP200 `{ok:true,id}` acknowledges a real Stop signal request, or the
[positively proven dead retained-job settlement](../agent-guides/contracts/jobs-and-cleanup.md#independent-runtime-budgets-and-retained-job-diagnostics-1699)
with original run attribution. That settlement records failure/NULL exit without
signalling. CLI says “Stop requested”; inspect the durable row for the result.
Unknown jobs return 404 and 409 `not_running` reports the actual nonrunning
status, including pending, before binding checks. THR-462 supersedes the old
bearer-first rule for Stop only. Either query field selects the caller's
ordinary task and session even alongside a valid bearer. Only a valid bearer
with both fields absent selects founder. See §7 for the manager grant.
Running without a signal target returns409: `job_runner_pending`,
`job_runner_finalizing`, or (without retained death/attribution proof)
`job_liveness_unknown`, each with job_id/status.
Non-thread job Stop no longer checks an affected/causal move hold. The existing
409 `team_move_native_held` response model with job_id/status/operation_id and
exception translator remain for compatibility; they do not establish a live
move-hold check. Unavailable attribution/history uses
`job_owner_unavailable` with job_id/status (nullable)/unavailable_code. Actual
owned Stop remains possible under root Pause. No refusal clears holds/history.
503 `job_stop_unavailable` has job_id, request_issued (true/false/null), and
unavailable_code (`signal_failed` or `request_audit_failed`). Refresh before
trying again; an audit failure after signal is request_issued=true. New servers
never emit already_terminal; that legacy field supplies no terminal proof.

The genuine original job owner stages a running-only terminal CAS, one
original-trigger terminal audit, its actual producer observation and required
strict Pause disposition in one short COMMIT. No nested self-committing terminal,
producer finish or audit calls. Direct child return settles that observed attempt
with quiescent=false, never tree closure. Failed/unfinished tails, older attempts
and failed_cleanup remain unknown. Lost CAS adds no terminal effects. Rollback
or ambiguous COMMIT retains ownership and explicit unknown diagnostics; there is
no blind append/retry. Local owner release and terminal hint/wake follow COMMIT.
Notification failure cannot overwrite the result. One durable winner/audit is
distinct from replayable hints, queue dedupe and genuine task claim.

Output publication is owned by the two stream pumps, each directly awaiting
one line at a time with a cooperative yield before fresh attachment, original
owner/preparation/attempt, pump Task and Process checks. No per-line Task,
intermediate queue or normal-line producer-history replay is created. Full
durable validation remains at launch, signal, terminal and release boundaries.
Child exit alone does not cut off buffered output: the actual pumps are joined
before terminal composition. Error/cancel tails are reconciled; failed or
unclosed publication retains unknown ownership. A failed live output channel
is logged and remaining output is captured to the original files; its failure
cannot replace the actual process result or first cause. This bounds pending
job-local publications to two, not line length, subscriber buffers or runtime.

Startup retains unproven running rows and reports job_liveness_unknown. Missing
maps/PID, old daemon death, timeout or absent native layout prove no orphanhood.
Stop, startup and the 30-second sweep settle a retained row only on positive
proof that its process tree is dead; see [Automatic retained-job settlement](#automatic-retained-job-settlement).
Unproven rows stay running, and no process is adopted or signalled by that
settlement. preserve_uncommitted is unchanged. Original start/logs and unknown
exit/duration remain intact. Source delivery alone changes no live job; a
running daemon applies the same proof to older rows.

wait/SSE terminal hints require a fresh authoritative terminal row; status,
reason and nullable result come from that row. Existing native-list all-terminal
waiter, queue/claim, cancellation, Pause and startup rediscovery rules remain;
non-thread rediscovery no longer checks a move hold.
Decoded wrong JSON shapes and a parked missing-row producer are unsupported,
UNVERIFIED manager debt; the sweep skips malformed job lists and repairs none
of them. It does retry valid waiters whose jobs are all terminal.

Both Web details retain cached row/actions/logs when a read fails. Unexpected
stream error/EOF exposes unavailable guidance; intentional terminal/unmount abort
does not. There is no automatic reconnect/retry/polling addition or silent
half-open detector. “Refresh status / 刷新状态” explicitly fetches fresh detail
into ['job',slug,id] with staleTime0/retry=false, without restarting the stream.
Both Stop success and error settlement refresh detail/list. Header/Stop follow
the durable row, never an optimistic terminal hint or verified [done]. Same-job
received logs survive running-to-terminal while canonical output loads/fails;
they remain labelled last-received fallback. Locale switches issue no requests.
Reopen/reload separately to try live output again. Fixture presentation and static
checks do not establish backend behavior, deployment or historical recovery.

The earlier approval-specific design below is retained as historical context:
its true-mode queue, manual-run producer, notification promise, embedded skill
draft and retired test commands are superseded by the current contract above.
Historical SQL/receipts and unrelated remote-job addenda keep their meanings.
For current operational instructions use the release-owned bundled jobs skill.
OpenAPI generation uses `uv run python scripts/generate_openapi_snapshot.py
--check` (or reviewed `--write`), never retired Python units.


> Test-policy amendment (THR-291 seq40): Python unit source and gates cited below
> are retired. Product invariants and acceptance obligations remain unchanged;
> replacement E2E coverage is PENDING. See [the coverage gap record](../operations/python-test-reset.md).

**Date:** 2026-05-26
**Status:** Draft, pending implementation plan.
**Supersedes:**
- `docs/specs/2026-05-23-agent-script-requests-design.md` — the "Script Requests" v1 spec; this design renames the module to `jobs` and extends it.
- `docs/specs/2026-05-25-feishu-script-request-notifications-design.md` — Feishu integration for the SR path; the notification kind is renamed and the rest carries over verbatim.

**Relates to:**
- `docs/specs/2026-04-21-opc-revisit-design.md` — the unblock path after a founder-reviewed job runs (`happyranch revisit <task-id>` surfaces job outputs in its context header).
- `docs/specs/2026-05-14-web-ui-design.md` — three-layer web architecture (`lib/api → features/<domain> → components`) and OpenAPI snapshot contract.
- `docs/specs/2026-05-13-threads-design.md` — agent-initiated → founder-review pattern reused.

## 2026-09-02 remote-jobs S1 addendum

The generic remote-job program extends this local-jobs design without changing
its request behavior, lifecycle, `JobStatus`, or reason semantics. S1 ships
only `runtime.remote_jobs` pure v1 contract models: closed/strict envelopes and
payloads, immutable whole-job bundles, deterministic compact sorted-key UTF-8
JSON and SHA-256 digests, the complete stable remote-reason taxonomy and exact
primary precedence, and the corrected reuse identity:

1. exact admitted `pre_run` digest;
2. exact `(runner_id, runner_generation, workspace_id, workspace_generation)`;
3. exact versioned exclusions/observation-policy digest; and
4. a fresh complete observation matching the successful receipt over every
   required reusable root.

The pure observation policy binds both required roots and observed roots and
refuses a required root hidden by an exclusion. V0 supports only bounded
full-content SHA-256 observation; the coarse-manifest proposal is omitted, and
the policy digest is derived from the complete normalized supported policy.
S1 performs no observation and
creates no receipt. It also has no runtime importer: later slices must prove
that every producer supplies complete authoritative inputs.

The shipping typed frame parser rejects unknown/malformed payloads and requires
the exact admission offer plus admitted phase name/ordinal/digest context for
every phase and terminal frame. It binds envelope runner/generation/attempt/
fence/lease facts to that admission and rejects supplied phase context unless
its identities and bundle-derived digests match the immutable bundle exactly.
Phase receipts enforce phase-matched
reasons, setup-only skip semantics, timestamps, output caps, exit-code shape,
observation-policy identity, and derived receipt digests. Terminal proposals
are checked against the supplied canonical `PhaseFinished` receipts, reject
duplicate/reused digests and incomplete/extra or same-phase/different-ordinal
evidence against the bundle-derived identity cardinality, require exactly one
finalization, and derive canonical precedence only from validated receipts.
Every context-dependent public validator is fail-closed: script receipts require
their admitted phase spec, observation receipts require their admitted policy
digest, terminal proposals require both admitted-bundle and canonical-receipt
context, and admission-bound frames require their admitted bundle. Omitting
context rejects direct model construction rather than selecting a lenient path.

## 2026-09-03 remote-jobs S2 addendum

S2 adds only dark persistence: six exact tables (`remote_runners`,
`remote_runner_workspaces`, `remote_job_attempts`, `remote_phase_receipts`,
`remote_pre_run_observations`, and `remote_protocol_frames`), their approved
partial indexes/composite foreign keys, a named staged migration marker, and
five nullable linkage columns on `jobs`. The sole active certificate serial
and SPKI fingerprint live on `remote_runners`; no key-history table exists.
Migration preflights existing objects before writes, resumes exact partial
stages, and refuses conflicting shapes or duplicate live workspaces without
repairing or choosing data. Legacy job values and local HTTP/CLI behavior are
unchanged and no remote runner, attempt, or linkage is backfilled.

## 2026-09-05 TASK-6611 additive identity/enrollment persistence correction

The shipped persistence-only correction adds `cert_expires_at TEXT NOT NULL`
immediately after `cert_spki_sha256`, plus the exact
`remote_runner_enrollment_challenges` table and its partial `(org_slug,
expires_at)` index for unconsumed, unrevoked rows. The distinct six-stage
`generic_remote_runner_identity_enrollment_v1` marker runs first at every
managed database open. Until it completes, exactly two `remote_runners` shapes
are accepted: untouched merged S2 only when the entire six-table runner graph
(and any stage-allowed identity table) is empty, or the amended canonical
shape regardless of rows. Once complete, only the amended parent and exact
challenge objects are valid. Every other partial, nullable, reordered,
constraint/index/FK-drifted, marker-mismatched, or temporary-parent state is
refused before mutation. Empty-S2 replacement and each marker advance are
atomic; deterministic inert test hooks immediately before parent replacement
and after rename execute inside the same rebuild transaction, and no certificate
expiry is guessed or backfilled. The compatibility fixtures execute authentic
`script_requests` stores from initial DDL commit `da539c3a…` and exact pre-jobs
parent `4b73416a…`, plus the archived merged-S2 commit, instead of synthesizing
or relabeling current jobs. Canonical/FK validation immediately before
`complete` and the marker write share one `BEGIN IMMEDIATE` transaction;
post-commit validation is defense in depth. Full schema/all-row snapshots, two
further reopens, systematic mutations spanning the marker, all inherited and
new tables/indexes/columns/CHECKs/UNIQUEs/FKs/orders/predicates and marker/object
constellations, and executable two-way requirement-to-validator/test
traceability preserve existing jobs linkage, `audit_log.task_id`,
`tasks.blocked_on_job_ids`, and every unrelated object/value.

Challenge creation/consumption/replay and runner authentication/enrollment,
renewal/rotation/revocation services or routes, actual transport, leases/fences/journals,
observation execution, subprocess phase
engine/finalization, coordinator and terminal-before-resume integration,
CLI/API/UI, deployment, and activation are explicitly unimplemented. No S1
model authorizes work, authenticates a peer, or changes existing local jobs.

## Current local-job output-cap support (2026-10-12)

Public submission currently uses a fixed default of **50 MiB (52428800 bytes)
per stream**, separately for stdout and stderr. `SubmitBody` has no
`max_output_bytes` field; submission constructs `JobRecord` with its default,
which is persisted and passed to the runner. Forwarding that key in CLI JSON
does not provide an effective override. The stored/internal field is not a
supported public submission option.

A configurable per-job output cap remains **unimplemented design intent**.
The original plan (removed; see Git history) described that
planned support as historical design, not current API behavior. This
clarification neither implements nor withdraws it. The current examples and
cap-specific guidance below reflect the implemented limitation; unrelated
historical design sections retain their original scope.

## Historical design — original goal

Today's `scripts` module exists to solve one problem — an agent hits a permission wall, founder runs the command, agent unblocks via revisit. It can't address a second problem that turns out to be just as common: **agents block on shell calls that don't return** (dev servers, watchers, polling loops, long builds). The current bash tool synchronously blocks until the command exits or the session times out — at which point the task is marked terminal FAILED and the agent has made no progress.

Both problems share the same underlying machinery: spawn a subprocess inside the daemon, capture stdout/stderr to disk with a DB head cap, stream events over SSE, expose detail/list/stop over HTTP, audit transitions, kill cleanly on daemon shutdown. The only differences are **policy**: who gates the start, and whether the subprocess has a bounded timeout.

This design unifies both flows under a single noun (`jobs`) and lets the agent declare its desired policy via two booleans on the submission form. The daemon executes accordingly. No mode enum, no daemon-side classification, no `allow_rules` introspection — the form *is* the differentiation.

Use cases:

- Engineering worker needs to run `gh pr close 247` — submits with `review_required=true, persistent=false`. Founder reviews, runs, agent revisits.
- Engineering worker needs `npm run dev` to verify a UI change — submits with `review_required=false, persistent=true`. Daemon auto-runs; agent tails output via `happyranch jobs tail`.
- Support worker spawns a 15-minute backup script — submits with `review_required=false, persistent=false`. Daemon auto-runs with default timeout; agent checks result later via `happyranch jobs show` / `wait`.
- Founder wants an agent-monitored process under explicit oversight — agent submits with `review_required=true, persistent=true`. Founder reviews, then triggers a persistent run.

## 2. Non-goals

Out of scope for v1:

- Multi-reviewer approval. Founder is the sole reviewer.
- Founder edits the script before running. If wrong, founder rejects with reason; agent re-submits.
- Scheduled / cron jobs. v1 is on-demand only.
- Per-job secrets injection. Daemon uses its own environment.
- Auto-unblock on completion. The agent self-blocks (when it chose to); founder uses `happyranch revisit` to unblock. No "task wakes itself" channel.
- Agent-readable output during a `review_required=true` flow before the founder runs it.
- Job dependency graphs (job B starts when A exits).
- Restart-on-failure policies.
- Resource limits (CPU/memory/network).
- Cross-task persistence — a job dies when its owning task transitions terminal.
- Daemon-side validation of the script against the agent's `allow_rules`. The form is honor-system; misclassification is visible in audit and corrected via the existing talk + learning loop.

In scope but minimal:

- Interpreter set: `bash`, `sh`, `zsh`, `python3`. Same as the current SR module.
- Output truncation: ~64 KB head per stream in DB; full streams written to disk.
- Output-size ceiling: the internal `max_output_bytes` defaults to 50 MiB (52428800 bytes) per stream; public submission currently uses that fixed default. Cap detection signals the runner to kill with `reason=output_cap` (see §10). A public override remains unimplemented design intent.

## 3. Module rename — `scripts` → `jobs`

This spec ships as one cutover: the existing `scripts` module is renamed wholesale and the two new boolean fields are added in the same migration. Two-step (rename now, extend later) is rejected — the names would diverge from the semantics for the duration of the gap.

| Layer | Before | After |
|--|--|--|
| ID prefix | `SR-NNN` | `JOB-NNN` |
| DB table | `script_requests` | `jobs` |
| Disk dir | `<runtime>/orgs/<slug>/scripts/` | `<runtime>/orgs/<slug>/jobs/` |
| Files | `SR-NNN.{out,err,script}` | `JOB-NNN.{out,err,script}` |
| Routes | `/api/v1/orgs/{slug}/scripts/...` | `/api/v1/orgs/{slug}/jobs/...` |
| CLI noun | `happyranch scripts ...` | `happyranch jobs ...` |
| Skill dir | `protocol/skills/scripts/` | `protocol/skills/jobs/` |
| Audit kinds | `script_submitted`, `script_run`, `script_completed`, `script_rejected`, `script_failed` | `job_submitted`, `job_run`, `job_completed`, `job_rejected`, `job_failed` (plus new: `job_auto_started`, `job_killed`, `job_stopped`) |
| Runtime module | `src/daemon/scripts_runner.py` | `src/daemon/jobs_runner.py` |
| Routes module | `src/daemon/routes/scripts.py` | `src/daemon/routes/jobs.py` |
| TS API client | `web/src/lib/api/scripts.ts` | `web/src/lib/api/jobs.ts` |
| Web feature | `web/src/features/scripts/` | `web/src/features/jobs/` |
| Feishu notification kind | `script_request` (in `escalation_notifications.kind`) | `job_request` |

### 3.1 Backwards-compat shim

A `happyranch scripts ...` CLI namespace remains for one release. It prints a single-line deprecation warning to stderr and dispatches to the corresponding `jobs` handler:

```
$ happyranch scripts submit --from-file payload.json
[deprecated] `happyranch scripts` is renamed to `happyranch jobs` — alias removed in next release.
ok: submitted JOB-019 ...
```

No HTTP route aliases (the OpenAPI snapshot would reject duplicates). No Python module aliases. Removed in the next release.

## 4. The submission form

The agent's submission payload is a JSON object with these fields. **Everything the framework needs to know about how to handle the job is in this form.**

```json
{
  "task_id": "TASK-091",
  "session_id": "<active session_id>",
  "title": "Run dev server for browser testing",
  "script": "npm run dev\n",
  "interpreter": "bash",
  "cwd_hint": "repos/web-app",
  "rationale": "Need live server to verify component renders.",
  "review_required": false,
  "persistent": true,
  "max_runtime_seconds": null
}
```

### 4.1 Required fields

- `task_id` — must match an active task whose `assigned_agent` equals the submitting session's agent.
- `session_id` — must match the agent's currently-active session for `task_id`. Stale sessions get `409 session_mismatch`.
- `title` — ≤ 200 chars, founder-facing one-line summary.
- `script` — full source text. ≤ 64 KB hard cap enforced in the route.
- `interpreter` — one of `bash`, `sh`, `zsh`, `python3`. Other values → `400 unknown_interpreter`.

### 4.2 Policy flags (the two booleans)

- **`review_required`** (default `false`) — when `true`, the job is enqueued in `status=pending` and the founder must explicitly run or reject it. When `false`, the daemon auto-runs immediately on submission.
- **`persistent`** (default `false`) — when `false`, the job has a bounded runtime (default 300 s; agent can override via `max_runtime_seconds`). When `true`, the job has no daemon-side runtime ceiling (unless agent sets one); it exits naturally, is killed on task terminal transition, or is stopped explicitly via `POST /stop`.

The four cells of (review × persistent) are all valid; nothing is special-cased in code beyond the two boolean checks at the right call sites.

### 4.3 Optional fields

- `cwd_hint` — relative path under the agent's workspace; absent = workspace root. Same semantics as the current SR module.
- `rationale` — required when `review_required=true` (founder needs context to approve). Optional otherwise; recorded in audit even when blank.
- `max_runtime_seconds` — agent-imposed runtime ceiling. When `null` and `persistent=false`, defaults to 300 s. When `null` and `persistent=true`, no ceiling. When positive, enforced regardless of `persistent`.

`max_output_bytes` is not a supported public optional field. Current submissions
use the `JobRecord` default of 50 MiB (52428800 bytes) per stream. The internal
record/schema field remains; configurable submission is an unimplemented design
gap. When a pump detects the cap, it signals the runner, which kills the process
group and records `failed` with `reason=output_cap` (see §10).

### 4.4 Honor system

The agent decides which classification to declare. The daemon does not introspect the script against `allow_rules`. The judgment is captured in the skill (§9), and the audit log surfaces every submission for retrospective founder review. Misclassification — an agent runs a sensitive command via `review_required=false` — is recoverable: founder stops the job, audit-logs the correction, opens a talk + learning entry to update the agent's behavior.

This is a deliberate choice: the cost of daemon-side validation (parsing compound scripts, tracking allow_rules, handling shell builtins, edge cases around quoting) exceeds the cost of trusting the agent within a system that already audits everything else.

## 5. Lifecycle and state machine

```
                    ┌─ review_required=false ─→ running (auto-spawn)
   submit ──────────┤
                    └─ review_required=true ──→ pending
                                                  │
                                          founder /reject → rejected (terminal)
                                          founder /run    → running

   running ──→ subprocess exits zero            → completed (terminal)
            ├─ subprocess exits non-zero        → failed (terminal)
            ├─ subprocess killed by timeout     → failed   (reason: timeout)
            ├─ subprocess killed by output cap  → failed   (reason: output_cap)
            ├─ subprocess killed by /stop       → failed   (reason: founder_stop | agent_stop)
            ├─ task transitions terminal        → failed   (reason: task_ended)  ← persistent jobs
            └─ daemon shutdown                  → failed   (reason: daemon_shutdown)
```

Terminal states: `rejected`, `completed`, `failed`. Once terminal, the row is frozen.

For a `review_required=true` submission from an open founder thread, the daemon
also appends one durable SYSTEM message to that originating thread identifying
the pending job and its canonical `/orgs/{slug}/jobs/{job_id}` action surface.
It is a visibility note only: it does not mint an invocation or change job,
task, or thread state. Missing or archived threads are a safe no-op.

`reason` (see §6) is null for natural exits. Runtime failure causes include
`timeout`, `output_cap`, `founder_stop`, `agent_stop`, `task_ended`,
`daemon_shutdown`, `spawn_failed` and `internal_error`. Positively proven
retained-job settlement uses `orphaned_process_dead` or `prior_boot_process_dead`
without sending a signal; `daemon_crash` belongs to the one-time legacy
`script_requests` migration (§6.2).

### 5.1 Task-terminal kill (persistent jobs)

When a task transitions to a terminal state (`completed` / `failed` / `failed-cancelled`), the daemon enumerates all `running` jobs with `task_id == <terminating task>` and `persistent=true`, sends SIGTERM to each (5 s grace), then SIGKILL. Each gets `kill_reason=task_ended` and an audit entry.

Non-persistent jobs (`persistent=false`) are bound by their `max_runtime_seconds` ceiling and typically have already terminated by the time the task ends; if one is still running when the task terminates, it's killed by the same task-terminal hook (also with `kill_reason=task_ended`). The hook is uniform across both kinds.

### 5.2 Daemon shutdown

Implemented shutdown protocol (`begin_job_shutdown` + `TaskQueue.stop` +
`terminate_all_inflight`, THR-357 Fix 3 mitigation):

Before this protocol, the normal daemon's Uvicorn configuration allows at most
**5 s** for open HTTP connections and request tasks to drain. On expiry it
cancels remaining requests (including long-lived streams), then sends the ASGI
lifespan shutdown event. This prevents a streaming client from indefinitely
delaying the first job TERM. Within the unchanged **60 s** wrapper window,
5 s HTTP drain + 30 s job grace + up to 5 s finalizer wait leaves 20 s for
other existing drains/overhead. This does not impose a new overall cleanup
deadline or waive any native quiescence/DB-close proof.

1. The existing synchronous runner/attachment fence closes task-queue producer
   admission. Immediately fence job-terminal resume hooks and send TERM to
   owned in-flight jobs, before the first shutdown await and runner drain.
   A Process whose spawn was already awaiting completion receives TERM when
   it binds to its original registration. No new task state is introduced.
2. Preserve the first actual timeout/cap/task/shutdown/Stop cause. A process
   already exited naturally or whose group is gone keeps its natural result;
   only a successfully issued signal establishes `daemon_shutdown`.
3. Drain attachments, thread releases, host sessions, producer runners and
   reapers in their existing order, then stop task-queue consumers with the
   existing `TaskQueue.stop` native drain. Do not move the DB-close fence.
4. In the existing final job phase, allow the remainder of the **30 s** grace
   measured from each actual TERM, SIGKILL survivors, then await runner
   finalizers with the existing bounded wait before cleanup diagnostics and
   per-org DB close. A slow runner drain consumes grace rather than starting
   another full grace. A timed-out finalizer is not proof of cleanup.
5. The waiter remains `in_progress(blocked_on_job)` with its session unchanged
   for startup Branch 3, the lifespan scan or the 30-second waiter retry to
   rediscover. Branch 3 and the 30-second retry add a wake only when none is
   pending. The lifespan scan uses the ordinary enqueue and may add a duplicate
   hint; the task claim admits only one.
   Startup wiring resets the process-local resume fence; it does not rewrite
   job or task history.

Daemon stop wrappers allow **60 s** before KILL: `scripts/daemon.sh`, the
packaged Linux daemon service/desktop child, the in-repo Mac managed child and
legacy migration helper. Remote-access connector/sidecar/verifier units stop
separate processes and retain their 10/35/5 s limits. The separate
`happyranch-app` repo is not changed. This section covers graceful stops only.
Jobs left running by a crash follow [§5.3](#53-startup-recovery); the rest of
#1276 remains on hold.

### 5.3 Startup recovery

Startup keeps `status=running` jobs unless process-tree death is positively
proven. Startup and the 30-second sweep settle proven-dead retained jobs through
the same terminal owner as Stop; an unreachable subprocess alone is not proof.
See [Automatic retained-job settlement](#automatic-retained-job-settlement) and
the [jobs and cleanup contract](../agent-guides/contracts/jobs-and-cleanup.md#automatic-retained-job-settlement)
for the proof and settlement rules.

**Stale never-started pending observation (THR-195).** On the same daemon startup, the daemon runs a READ-ONLY observation for `status='pending' AND started_at IS NULL` rows older than a justified threshold (`STALE_PENDING_JOB_MAX_AGE`, 7 days — far beyond the synchronous auto-run dispatch window; the only legitimate long-lived `pending` class is a review-gated job awaiting founder action, and one past the threshold is exactly what the consumer should see). Findings are logged as a startup warning per org. This is **observation only — never an automatic reaper/retry/cancel mechanism**: no row is mutated, no task is resumed, no notification is sent. The scan is **registry-wide** (`RuntimeDir.iter_org_roots`), covering every current org root — including a DB-bearing org whose `OrgState.load` failed (`broken_orgs`), which the loaded-org set `state.orgs` omits. Observation opens **genuine read-only SQLite connections** (`scan_stale_pending_jobs_readonly`), never `Database(db_path)`: it cannot create a missing DB, cannot enable WAL, and cannot run schema migration guards (cleanly-closed stores are read via `immutable=1`; stores with live sidecars are read DIRECTLY via a genuine read-only WAL-aware connection (`mode=ro`) on the source itself). **The founder contract (TASK-5544) protects the durable source `happyranch.db` and `happyranch.db-wal` BYTES ONLY**: both remain **byte-identical** before/after every observation, while the SQLite WAL-index `happyranch.db-shm` may be **created, modified, or removed** by read-side WAL access as transient reader/lock/index behavior — explicitly permitted, and no `-shm` existence/hash/mtime identity is ever asserted. **No snapshot or temporary directory is ever created** — the temporary snapshot/copy machinery was retired in the fourth-round correction. **Startup-safe seam:** each org root is observed independently; a per-org observation failure (malformed file, legacy/pre-migration schema without a `jobs` table, a locked DB, or any other SQLite read error) is **logged with org/root/error context** and that org reports empty — it **cannot abort daemon startup and cannot suppress the other org roots**, and failures are never swallowed silently. An org seeded by `orgs init` (which materializes `org/teams.yaml` before any `happyranch.db`) has nothing to observe and is reported as empty without creating anything; an EXISTING pre-migration/legacy store is never migrated or altered (`.db` bytes and schema unchanged; `-wal` bytes unchanged; only the permitted `-shm` shared-memory surface may appear/change across scans), and a malformed/irrelevant store **fails closed at the leaf** (raises) without durable mutation — the all-org coordinator isolates that failure — so observation cannot durably mutate any org. Rationale: on the auto-run path the dispatch handoff is synchronous — a row still `pending` after the submit response has never been dispatched — and when the handoff fails validation (e.g. `409 cwd_missing` from a bad `cwd_hint`; see KB `job-cwd-hint-is-a-relative-path-not-a-note`) the submit route re-raises to the caller and the row stays `pending` forever, silently stranding the owning task's bookkeeping (THR-195 JOB-155/191/193/201, JOB-002/003/004).

The one-time reconciliation seam was retired under THR-274 seq38; there is no automatic stale-pending reaper, retry or cancel sweep, the startup observation remains read-only, and pending rows change only through ordinary launch, founder rejection or authenticated prelaunch failure (`spawn_failed`).

## 6. Data model

### 6.1 Table — `jobs`

New table per-org DB, replaces `script_requests`. Idempotent `CREATE TABLE IF NOT EXISTS` on daemon startup:

```sql
CREATE TABLE IF NOT EXISTS jobs (
    id                  TEXT PRIMARY KEY,                  -- "JOB-NNN", monotonically allocated per-org
    task_id             TEXT NOT NULL,                     -- FK to submitting agent's active task
    agent_name          TEXT NOT NULL,                     -- composer (= tasks.assigned_agent at submit time)
    title               TEXT NOT NULL,                     -- ≤ 200 chars
    rationale           TEXT,                              -- required when review_required=true; nullable otherwise
    script_text         TEXT NOT NULL,                     -- full source; route enforces 64 KB cap
    interpreter         TEXT NOT NULL,                     -- {bash, sh, zsh, python3}
    cwd_hint            TEXT,                              -- relative to workspace; NULL = root

    -- Policy flags (the two booleans driving the four cells)
    review_required     INTEGER NOT NULL DEFAULT 0,        -- bool 0/1
    persistent          INTEGER NOT NULL DEFAULT 0,        -- bool 0/1

    -- Limits
    max_runtime_seconds INTEGER,                           -- NULL = no agent-imposed ceiling
    max_output_bytes    INTEGER NOT NULL DEFAULT 52428800, -- 50 MiB per stream

    -- Status
    status              TEXT NOT NULL DEFAULT 'pending',   -- {pending, rejected, running, completed, failed}
    exit_code           INTEGER,
    reason              TEXT,                              -- {timeout, output_cap, founder_stop, agent_stop, task_ended, daemon_shutdown, spawn_failed, internal_error, orphaned_process_dead, prior_boot_process_dead, daemon_crash (legacy migration only)} or NULL
    duration_ms         INTEGER,

    -- Output
    stdout_head         TEXT,
    stderr_head         TEXT,
    stdout_path         TEXT,
    stderr_path         TEXT,
    stdout_bytes        INTEGER,
    stderr_bytes        INTEGER,

    -- Resolved at run-time
    cwd_resolved        TEXT,                              -- absolute path used by subprocess

    -- Timestamps
    started_at          TEXT,                              -- set when status enters 'running'
    finished_at         TEXT,                              -- set when status enters terminal
    reviewed_at         TEXT,                              -- review or run start
    reviewed_by         TEXT,                              -- running initiator (submitting agent or legacy founder)
    reject_reason       TEXT,                              -- required when status='rejected'
    created_at          TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS jobs_task_id_idx ON jobs(task_id);
CREATE INDEX IF NOT EXISTS jobs_status_idx ON jobs(status);
```

Compared to the current `script_requests` table:

- Renamed.
- New columns: `review_required`, `persistent`, `max_output_bytes`, `stdout_bytes`, `stderr_bytes`, `reason`.
- `rationale` is now nullable (was NOT NULL); the route enforces non-empty when `review_required=true`.
- `timeout_seconds` removed; replaced by `max_runtime_seconds` (nullable, semantics adjusted per §4.3).

### 6.2 Migration

A one-shot per-org migration runs in the daemon startup `_migrate_schema` path the first time it sees a `script_requests` table without a `jobs` table:

```sql
BEGIN;
-- Rename table
ALTER TABLE script_requests RENAME TO jobs;

-- Add new columns. DEFAULT 0 matches the §6.1 fresh-install schema for future INSERTs;
-- the UPDATE below backfills legacy rows to the values that describe their semantics.
ALTER TABLE jobs ADD COLUMN review_required INTEGER NOT NULL DEFAULT 0;
ALTER TABLE jobs ADD COLUMN persistent INTEGER NOT NULL DEFAULT 0;
ALTER TABLE jobs ADD COLUMN max_output_bytes INTEGER NOT NULL DEFAULT 52428800;
ALTER TABLE jobs ADD COLUMN stdout_bytes INTEGER;
ALTER TABLE jobs ADD COLUMN stderr_bytes INTEGER;
ALTER TABLE jobs ADD COLUMN reason TEXT;

-- Backfill legacy rows: every pre-existing row was a "script request" with founder review,
-- and was always one-shot (the only kind that existed). The DEFAULT 0 on the column
-- governs all FUTURE inserts.
UPDATE jobs SET review_required = 1 WHERE review_required = 0;
-- persistent stays 0 for legacy rows (correct — they were all one-shot).

-- Map legacy timeout_seconds → max_runtime_seconds
ALTER TABLE jobs ADD COLUMN max_runtime_seconds INTEGER;
UPDATE jobs SET max_runtime_seconds = timeout_seconds WHERE timeout_seconds IS NOT NULL;
ALTER TABLE jobs DROP COLUMN timeout_seconds;

-- Any rows in 'running' at migration time are orphaned by definition: the daemon
-- has exited (otherwise this migration wouldn't be running on startup). Force-fail
-- them so the rest of the rewrite has only terminal-state rows to touch. The
-- one-time legacy migration policy is separate from §5.3's proof-only
-- settlement of retained 'jobs' rows.
UPDATE jobs
   SET status = 'failed',
       reason = 'daemon_crash',
       finished_at = COALESCE(finished_at, started_at, created_at)
 WHERE status = 'running';

-- Rename IDs in the jobs table itself
UPDATE jobs SET id = 'JOB-' || SUBSTR(id, 4) WHERE id LIKE 'SR-%';

-- Rewrite stored output paths from .../scripts/SR-NNN.{out,err} to .../jobs/JOB-NNN.{out,err}.
-- The filesystem move below physically relocates the files; without this UPDATE, the row's
-- stdout_path/stderr_path columns still point at the pre-rename location and GET /{id},
-- /output, /tail all fail for migrated rows.
UPDATE jobs
   SET stdout_path = REPLACE(REPLACE(stdout_path, '/scripts/SR-', '/jobs/JOB-'), '/scripts/', '/jobs/')
 WHERE stdout_path IS NOT NULL;
UPDATE jobs
   SET stderr_path = REPLACE(REPLACE(stderr_path, '/scripts/SR-', '/jobs/JOB-'), '/scripts/', '/jobs/')
 WHERE stderr_path IS NOT NULL;

-- Ripple ID rename through cross-referencing tables
UPDATE escalation_notifications
   SET task_id = 'JOB-' || SUBSTR(task_id, 4)
 WHERE kind = 'script_request' AND task_id LIKE 'SR-%';

UPDATE escalation_notifications
   SET kind = 'job_request'
 WHERE kind = 'script_request';

-- Rewrite audit actions (the audit_log table's verb column is `action`, not `kind`)
UPDATE audit_log
   SET action = 'job_' || SUBSTR(action, 8)
 WHERE action LIKE 'script_%';

-- Rewrite audit payloads that reference SR-NNN ids
-- (`payload` is opaque JSON-text; do a string replace on the {"script_id":"SR-..."} pattern)
UPDATE audit_log
   SET payload = REPLACE(payload, '"script_id"', '"job_id"')
 WHERE payload LIKE '%"script_id"%';

UPDATE audit_log
   SET payload = REPLACE(payload, '"SR-', '"JOB-')
 WHERE payload LIKE '%"SR-%';

-- Rename indexes if any (script_requests_*)
DROP INDEX IF EXISTS script_requests_task_id_idx;
DROP INDEX IF EXISTS script_requests_status_idx;
CREATE INDEX IF NOT EXISTS jobs_task_id_idx ON jobs(task_id);
CREATE INDEX IF NOT EXISTS jobs_status_idx ON jobs(status);
COMMIT;
```

After the DB migration, a filesystem migration runs (idempotent, no transaction):

```bash
# Per org
mv <runtime>/orgs/<slug>/scripts <runtime>/orgs/<slug>/jobs
cd <runtime>/orgs/<slug>/jobs
for f in SR-*.out SR-*.err SR-*.script; do
    mv "$f" "JOB-${f#SR-}"
done
```

The migration is automatic — no `happyranch migrate-scripts-to-jobs` command is required because the rename is unambiguous and reversible at the schema level (we can write a backstop reverse-rename if needed, but expect not to). The migration handles legacy `running` rows inline (force-failing them with `reason=daemon_crash` as shown above) rather than aborting and asking the founder to bounce the daemon. This one-time migration policy is separate from §5.3: current retained `jobs` rows stay running unless process-tree death is positively proven.

## 7. Routes

Per-org routes under `/api/v1/orgs/{slug}/jobs/`:

| Method + path | Auth | Purpose |
|--|--|--|
| `POST /submit` | bearer and live task binding | Submit a new job. Excluded from OpenAPI. |
| `GET /` | bearer (founder via web/CLI) | List, with filters: `?status=pending|running|completed|failed|rejected`, `?task=TASK-NNN`, `?review_required=true|false`, `?persistent=true|false` |
| `GET /{id}` | bearer OR session-binding (agent inspects own job) | Detail (full row + head text). Agent path returns 409 `session_mismatch` for someone else's job, same shape as `/stop` and `/tail`. |
| `POST /{id}/run` | bearer | Retired. Eligible pending rows get 410 without execution. |
| `POST /{id}/reject` | bearer | Founder rejects a `pending` row with reason. 409 if not pending. |
| `POST /{id}/stop` | unbound bearer or current owner/manager binding | Request Stop for one running ID. See the current Stop boundary above. |
| `POST /{id}/wait?timeout_seconds=N` | bearer OR session-binding (own job) | Long-poll; returns when status terminal or timeout. |
| `GET /{id}/output` | bearer | Terminal output with stream and byte limit. |
| `GET /{id}/receipt` | exact owning task and current session even with bearer | Terminal job identity and output. |
| `GET /{id}/tail?stream=stdout|stderr&lines=N` | bearer OR session-binding (own job) | Last N lines from the on-disk file. New for v1. |
| `GET /{id}/events` | bearer | SSE stream (line events + terminal). Same pattern as SR. |

**Stop binding (THR-462).** Both `task_id` and `session_id` must identify
the caller's uncancelled in-progress task, assigned agent and current session
in this org's tracker and database. An owner can Stop across tasks. For a
different agent's job, require exactly one executable manager registration
for the caller and explicit membership of the worker on that team. Current
active definitions must agree with the roster on both roles and team. The
worker must own the job and its task and have started the run
(`reviewed_by` equals the worker). Ancestry and asserted labels confer no
authority. No worker session is required. A mismatch gets 409
`session_mismatch`, and recovery-purpose Stop gets 403. This check precedes
both signalling and retained settlement. Detail, tail and wait keep their
bearer shortcut and same-agent session checks. Recovery reads stay confined
to the exact task. Submit still derives the agent from the bound task.

**OpenAPI** — `POST /submit` is in the EXCLUDED set (agent callback); everything else is in INCLUDED and mirrored in `web/src/lib/api/jobs.ts`.

## 8. CLI

The CLI noun is `jobs`. All verbs work for any row regardless of policy flags — the row's own `review_required` / `persistent` / `status` fields drive the behavior, not the CLI verb.

### 8.1 Founder-facing

```bash
happyranch jobs list [--status pending|running|completed|failed|rejected]
                   [--review-required true|false]
                   [--persistent true|false]
                   [--task TASK-NNN]
happyranch jobs show <id>
happyranch jobs run <id>                            # retired, exits 2 locally
happyranch jobs reject <id> --reason "<text>"        # pending → rejected
happyranch jobs stop <id>                            # founder request, inspect actual result
happyranch jobs output <id> [--stream stdout|stderr]
happyranch jobs tail <id> [--stream stdout|stderr] [--lines N]
happyranch jobs wait <id> [--timeout-seconds N]
```

### 8.2 Agent-facing

Use a single command line. Submission requires an absolute payload path.

```bash
happyranch jobs submit --from-file /tmp/job-<rand>.json [--org <slug>]
happyranch jobs tail   <id> [--stream stdout|stderr] [--lines N]
happyranch jobs wait   <id> [--timeout-seconds N]
happyranch jobs stop   <id> --org ORG --task-id TASK --session-id SID
happyranch jobs show   <id>
```

Use the caller's current binding. Both Stop aliases reject partial or blank
bindings locally. A stale or unauthorized pair is refused without fallback.

### 8.3 `happyranch scripts ...` shim

For one release, `happyranch scripts <verb>` prints `[deprecated] happyranch scripts is renamed to happyranch jobs — alias removed in next release.` to stderr and dispatches to the corresponding `jobs` handler. Removed in the next release.

## 9. Skill

A single skill at `protocol/skills/jobs/SKILL.md`. The previous `scripts/SKILL.md` is deleted (no `protocol/skills/scripts/` directory survives the rename). Workspaces regenerate their skill tree on next session start; in-flight sessions hold the old skill in their workspace, which still works against the new CLI via the deprecation shim for one release.

### 9.1 Full SKILL.md draft

````markdown
---
name: jobs
description: Run a script in the background or request founder review; manage the result.
---

# jobs

You want to run a script that either takes longer than your session can wait for, doesn't return at all (a dev server, a watcher), or needs permissions you don't have. Submit a job, fill in the form, and the framework handles the rest.

## When to use

Three signals you should reach for jobs instead of running the command inline:

1. **The command doesn't return.** Dev servers, log watchers, polling loops, things you want running while you do other work.
2. **The command takes too long.** A build, a backup, a long migration that would consume the rest of your session.
3. **The command needs permissions you don't have.** A `gh`, `aws`, `stripe`, `ssh`, or `sudo` invocation your `allow_rules` block — submit with `review_required=true` and the founder will run it for you.

Do NOT use jobs for one-shot, fast, in-sandbox commands. Run those inline — `bash` is still the right tool. Jobs add audit overhead and only pay off for the three signals above.

## The form

You fill in a JSON payload with these fields:

```json
{
  "task_id": "TASK-091",
  "session_id": "<your active session_id>",
  "title": "Run dev server for browser testing",
  "script": "npm run dev\n",
  "interpreter": "bash",
  "cwd_hint": "repos/web-app",
  "rationale": "Need live server to verify component renders.",
  "review_required": false,
  "persistent": true,
  "max_runtime_seconds": null
}
```

**Required:** `task_id`, `session_id`, `title`, `script`, `interpreter`.
**Allowed `interpreter`:** `bash`, `sh`, `zsh`, `python3`.
**Optional:** `cwd_hint`, `rationale`, `max_runtime_seconds`.

**Current output-cap limitation:** public submission uses a fixed default of
50 MiB (52428800 bytes) per stream (stdout and stderr separately).
`max_output_bytes` is an internal record/runner field, not a supported public
input. A configurable submission override remains unimplemented design intent.

### The two policy flags

**`review_required`** — set to `true` when:

- Your script uses credentials your agent doesn't have (`aws`, `stripe`, `ssh`, `sudo`).
- The leading binary of any line isn't in your `allow_rules`.
- The script mutates external state in ways you couldn't roll back (`gh pr close`, `git push --force`, anything destructive).
- You're uncertain about whether the founder would want to review it. **When in doubt, request review.**

`rationale` is required when `review_required=true` — the founder needs context to approve.

**`persistent`** — set to `true` when:

- Your script doesn't return on its own (`npm run dev`, `tail -f`, polling loops).
- You expect to check on it across multiple bash calls in this session.

If `persistent=false`, the job has a default 300-second timeout. Override with `max_runtime_seconds` if you need longer.

If `persistent=true`, the job has no timeout by default. It runs until you stop it, the task transitions terminal, or the daemon shuts down. You can still set `max_runtime_seconds` as a safety cap.

The two flags are independent. All four combinations are valid:

| review_required | persistent | meaning |
|--|--|--|
| false | false | Auto-run, one-shot — fire and forget a backup, then check `wait`. |
| false | true | Auto-run, long-running — dev server, watcher. |
| true | false | Founder reviews and runs a bounded command — the old "script request" flow. |
| true | true | Founder reviews and runs a long-running process — rare; use when oversight matters more than speed. |

## How to submit

1. Write the payload to `/tmp/job-<random>.json` with the Write tool.
2. Submit as a single line (`--from-file` is mandatory; multi-line bash is rejected by the permission matcher):

   ```bash
   happyranch jobs submit --from-file /tmp/job-<random>.json --org <slug>
   ```

3. Output is `ok: submitted JOB-NNN ...`. Keep the JOB-NNN id.

## After submitting

**If `review_required=true`:** the job is `pending`. You can't proceed until the founder reviews. Self-block your task with `report-completion status=blocked` referencing the JOB-NNN. The founder will run it and use `happyranch revisit <task-id>` to bring you back with the output available via the revisit header.

**If `review_required=false`:** the job is `running`. Continue your work. Check on the job with:

- `happyranch jobs tail JOB-NNN` — see recent output.
- `happyranch jobs wait JOB-NNN --timeout-seconds 30` — block until terminal or timeout.
- `happyranch jobs show JOB-NNN` — full status snapshot.
- `happyranch jobs stop JOB-NNN --org ORG --task-id TASK --session-id SID` requests Stop as owner or eligible manager. Check the durable result through authorized reads.

## Cleanup

Before reporting your task complete, stop any of your own jobs you no longer need. Persistent jobs you forget about will be auto-killed when your task transitions terminal, but explicit cleanup makes the audit log cleaner and avoids ambiguous "did the agent forget about this?" questions.

## Error handling

- `422 empty_<field>` — required field missing or whitespace-only. Check and resubmit.
- `400 unknown_interpreter` — `interpreter` not in the allowed set.
- `400 rationale_required` — submitted `review_required=true` without a `rationale`.
- `400 script_too_large` — script body exceeded 64 KB.
- `404 not_found` — `task_id` or `session_id` doesn't exist.
- `409 session_mismatch` — daemon spawned a newer session for this `(task_id, agent)`. Exit immediately.

Retry once after 1 second on any non-listed error.
````

(The skill file is committed as part of this spec's implementation; this draft is the source of truth.)

## 10. Runtime — `src/daemon/jobs_runner.py`

Rename of `scripts_runner.py` with three behavioral changes:

1. **Optional timeout.** The `run_script(..., timeout_seconds: int | None)` becomes `run_job(..., max_runtime_seconds: int | None)`. When `None`, no `asyncio.wait_for` wrapper — `await proc.wait()` runs to natural completion. Otherwise unchanged.
2. **Output-size cap (current implementation).** Each `_pump_stream` writes a chunk to disk and increments its stream's byte counter. If `max_bytes` and `cap_event` are supplied, `byte_counter[0] >= max_bytes`, and the shared event is not already set, that pump sets the event and returns immediately, before processing that chunk into the head buffer or line events. The `run_job` cap watcher closes both read transports and sends SIGKILL to the process group; the runner records `failed` with `reason=output_cap`. This describes the detecting branch, not a strict file-size or total overshoot guarantee for both streams sharing the event.
3. **Task-terminal kill API.** A new module-level function `terminate_jobs_for_task(task_id: str)` returns the in-flight JOB-NNN ids matching that task, sends SIGTERM to each (5 s grace), then SIGKILL. Called from the task-status update path (§11).

The in-flight registry, `register_runner_task` and shutdown await pattern carry
over. Startup recovery follows §5.3's shared proof-only settlement path.
`terminate_all_inflight` now
implements §5.2's explicit `failed/daemon_shutdown` classification and queue-
first ordering rather than recording a signal death as a natural completion.

## 11. Task-lifecycle integration

Persistent jobs must die when their owning task transitions terminal. The hook lives in the task-status update path in `src/infrastructure/database.py` and `src/orchestrator/run_step.py`:

- `Database.update_task_status(task_id, status)` — when the new status is in `{completed, failed, failed-cancelled}`, the daemon dispatches `terminate_jobs_for_task(task_id)` (fire-and-forget via `asyncio.create_task` or a daemon-thread bridge, matching the Feishu notifier pattern).
- The terminate function:
  1. Queries `SELECT id FROM jobs WHERE task_id = ? AND status = 'running'`.
  2. For each, calls into the in-flight registry and sends SIGTERM (5 s grace) then SIGKILL.
  3. Audit-logs `job_killed` with `reason=task_ended` per row.

Audit-log entries from this path use `kind=job_killed` with payload `{job_id, reason: "task_ended", terminating_task_id}` so weekly review can spot tasks that left a lot of jobs to clean up.

## 12. Audit events

| Kind | Trigger | Payload |
|--|--|--|
| `job_submitted` | `POST /submit` succeeds | `{job_id, task_id, agent, review_required, persistent, max_runtime_seconds, max_output_bytes, title}` |
| `job_auto_started` | `review_required=false` job transitions submit → running | `{job_id, task_id, agent}` |
| `job_run_started` | Historical founder-initiated run (manual endpoint retired) | `{job_id, task_id, agent, max_runtime_seconds_override?}` |
| `job_rejected` | Founder triggers `POST /{id}/reject` | `{job_id, task_id, agent, reject_reason}` |
| `job_run_completed` | Runner exits naturally (including nonzero subprocess exit) | `{script_request_id, exit_code, duration_ms, stdout_bytes, stderr_bytes, truncated_stdout, truncated_stderr}` |
| `job_run_failed` | Runner failure or proven-dead settlement | `{script_request_id, reason, exit_code, duration_ms}` (exit and duration nullable) |
| `job_stopped` | Successful signal request, scoped to the original job task | `{script_request_id, stopped_by: "founder" or "agent"}` |

For `job_run_completed` and `job_run_failed`, `audit_log.agent` is the actor that initiated that run: the submitting agent for an autonomous run, or `founder` for a founder-triggered run. This initiating-trigger attribution is fixed for the run and is not inferred later from exit code, lifecycle status, review requirements, a stop actor, or session state.

For new `job_stopped` rows, `audit_log.agent` identifies the actual
requester (founder, owner or manager). Older generic agent attribution is
historical. No request audit is added for a refusal or retained settlement.
The later terminal event keeps the original initiator and uses
`script_request_id`, exit code and duration, plus reason for failure.

## 13. Feishu integration

The `script_request` notification kind is renamed to `job_request`. Behavior carries over verbatim from `2026-05-25-feishu-script-request-notifications-design.md` with one extension: notifications are only sent for `review_required=true` jobs. Auto-running jobs (`review_required=false`) don't ping the founder — the whole point is autonomy.

- Submission with `review_required=true` → `notify_job_submitted` (founder-facing approval ping; reply with `APPROVE` → run, `REJECT\n<reason>` → reject).
- Terminal transition on a previously-notified job → `notify_job_run_result` (success / failure / killed, with a snippet of stdout/stderr head).
- Auto-running jobs (`review_required=false`): no submission notification, no result notification (founder browses `/jobs` to see them).

The `escalation_notifications.kind` enum gains `job_request`; the old `script_request` value is rewritten by the migration (§6.2).

## 14. Web UI

`web/src/features/jobs/` replaces `web/src/features/scripts/`. The `web/src/lib/api/jobs.ts` module mirrors `web/src/lib/api/scripts.ts` route-by-route. OpenAPI snapshot regenerates (`HAPPYRANCH_REGEN_OPENAPI=1 uv run pytest tests/contract/test_openapi_snapshot.py`).

UI surface:

- `/jobs` — table view, grouped or filterable by status. Columns: id, title, agent, task, status, review_required (icon), persistent (icon), duration, age.
- `/jobs/:id` — detail panel with the full row, head text, live SSE stream when `status=running`, action buttons:
  - `pending` → Run / Reject
  - `running` → Stop
  - terminal → (no actions; immutable)
- Filter chips at top of the list: `Pending review` (review_required=true, status=pending), `Running`, `Completed`, `Failed`, `Rejected`.

The "split into request vs job columns" idea from earlier brainstorming is rejected — the row's status + flags are the right primary axes. A founder filtering by "pending review" sees exactly the review queue without a per-mode column.

## 15. Test coverage

Unit tests (per `tests/orchestrator/` and `tests/daemon/` patterns):

- `tests/daemon/test_jobs_runner.py` — adapts the existing `test_scripts_runner.py`, plus new tests for `max_runtime_seconds=None`, output-cap kill, task-terminal kill.
- `tests/daemon/test_jobs_routes.py` — adapts `test_scripts_routes.py`; new tests for both policy flags, validation of `rationale` when `review_required=true`, `tail` endpoint.
- `tests/infrastructure/test_jobs_migration.py` — new; runs the §6.2 migration against a fixture v0 DB with mixed SR-NNN rows + audit + notification rows, asserts every reference renames atomically.

Integration tests (under `tests/integration/`, opt-in via `-m integration`):

- `tests/integration/test_jobs_persistent.py` — spawns a real daemon, submits a `persistent=true` job (a `sleep 60 && echo done` loop), confirms agent can `tail`/`stop`, confirms task-terminal kill.
- `tests/integration/test_jobs_review_required.py` — submits `review_required=true`, confirms founder approval path via the route, confirms Feishu notification kind is `job_request`.
- `tests/integration/test_jobs_legacy_alias.py` — `happyranch scripts <verb>` shim writes deprecation warning + dispatches correctly.

## 16. Open questions / known limitations

- **No daemon-side allow_rules validation.** Misclassified `review_required=false` submissions can run anything the daemon can run. Tradeoff acceptable for the one-person org context; revisitable when multi-tenant or multi-founder org variants are introduced.
- **No output rotation or public cap override.** Current public submissions use a fixed 50 MiB (52428800-byte) default per stream. Cap detection follows §10; it is not a strict on-disk byte ceiling. Agents cannot currently request a lower cap through the submission form. For a chatty process, reduce output at its source or stop the job when no longer needed. Configurable per-job output caps remain unimplemented design intent.
- **No job dependencies / queueing.** All `review_required=false` jobs auto-run in parallel. A future enhancement could add a per-agent or per-org concurrency cap if the founder observes resource problems.
- **Task-terminal kill is best-effort SIGTERM → SIGKILL.** A subprocess that ignores both (extremely unlikely with the 5s grace) would survive — the daemon would log the failure but not block the task transition. Startup and the 30-second sweep retain running rows unless process-tree death is positively proven; an unreachable subprocess alone is not proof. Proven-dead rows use Stop's shared terminal owner under [§5.3](#53-startup-recovery) and [Automatic retained-job settlement](#automatic-retained-job-settlement).
- **Cross-agent access.** THR-462 supersedes the original owner-only agent Stop rule with the narrow §7 exception. Managers gain no access to inspect, wait on, submit, run or reject a worker's jobs. Founder access is unchanged.

### Automatic retained-job settlement

Startup and a 30-second native loop share Stop's terminal owner and unchanged
positive proofs, with a sweep-only occupied/unreadable same-boot leader veto.
Bounded, quiet persisted-waiter rediscovery survives lost notifications; held
roots wait for Resume and ended owners never revive. Unknown outcomes name
on-disk results in the resumed prompt. Producer/Pause evidence stays intact.
See the [bounds, proof sources and shutdown contract](../agent-guides/contracts/jobs-and-cleanup.md#automatic-retained-job-settlement).

## Current engine-2 visit extension

Current Coding v3 and Draft-to-Review @2 visits share ordinary job validation,
ownership and limits. New allocation requires the actual admitted live visit
SID; original-proof pending delivery may outlive that SID. A separate blocked
native wait stores real results and positive original close evidence, then
continues the same task/visit/run/principal with atomically rotated SIDs. It
never enters ordinary decision consumption or supplies a workflow node result.
Retained @1/structural/recovery/terminal owners stay refused. Root Pause and
business Held retain their guards; post-Held/cancelled/terminal job completion
is a no-op wake. Running cancellation joins original native/job drain.
Current contract: [visit jobs](../agent-guides/contracts/reusable-workflows.md#current-engine-2-visit-job-ownership).
