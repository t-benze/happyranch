# Usage, metrics and failure diagnostics contracts

## Current metrics freshness (THR-408 P1)

`GET /api/v1/metrics` remains additive: `as_of` is server composition time,
while `sources.*.observed_at` belongs to the actual source observation. HTTP
recordings, loop completions and cached backend probes are never re-stamped by
a read. Independent source statuses distinguish missing, stale (>45s), and
unavailable; unavailable global gauges are null rather than partial sums or
fabricated zeros. Successful empty reads remain measured zero. Legacy host
fallback fields are not valid measurements when their source is unavailable.
Public `/health` shape, redaction and access remain unchanged.

The legacy gauge fields `tasks.pending_and_in_flight`, `jobs_in_flight`,
`executor_sessions_active`, and `run_step_queue_depth` are nullable when their
source is unavailable at that observation; see each source's freshness block.
The Health page renders null as “Unknown” (never zero) and preserves numeric formatting.

Health's additive `tasks.states` partitions exactly the nonterminal
`pending`/`in_progress`/`escalated` population: `internal_carrier`, `executing`,
`parked_delegated`, `human_waiting`, `waiting_on_jobs`, `waiting_control`,
`queued_eligible`, `unknown`. `conflicting` is a subset of unknown, never another
state to sum. `reconciliation_delta` is zero after a complete read; unavailable
reads return null counts. Ownership tables identify carriers, never task names.
Execution requires a matching current tracked session, its positive diagnostic
PID recorded after start, and known ownership. An active binding without start
evidence remains unknown; no OS liveness probe is inferred from that PID.
Eligible pending records do not establish supervisor queue admission.

`jobs_in_flight` remains the exact persisted running count. `jobs_liveness`
partitions it into `counts.live` and `counts.unknown`, with zero reconciliation
delta, fixed unknown-reason counts and observation coverage. A positive sampled
recorded flock holder is advisory liveness only; no holder never proves dead.
Conflicting, failed, unsupported and over-limit evidence stays unknown.
`observed_at`/`age_seconds` refer to the oldest actual cached probe attempt,
independent of response `as_of` and the persisted-status `sources.jobs` clock.
Coverage counts jobs examined by a complete observation, including jobs with no
holder; stale coverage is historical, not current-live coverage.

The per-registry cache refreshes on demand no sooner than 30s, with at most one
background worker and one shared 1s observer deadline. Each org is capped at
1024 jobs; an over-limit org is entirely unknown while its exact count survives.
Cold/invalidation reads return unknown without waiting. At age **>45s** the
sample contributes only unknown/stale, even during a refresh; equality is fresh.
The 30s cadence leaves 15s of scheduling allowance within this advisory horizon;
it promises neither continuous observation nor cleanup authority. A cache read
never renews time. Root/DB attachment or running identity/population changes
invalidate immediately; failed source reads invalidate too. Late workers cannot
publish across invalidation, even if the same population returns. Registry or
process replacement starts cold. No job/source records are mutated, no new probe
is invented and public `/health` remains unchanged. No evidence list is added.

`persistence.last_success_at` advances only after append returns successfully;
`failures_total` accumulates contained write-cycle failures. The persistence
clock becomes stale above 180s even while live reads succeed. `boot_id` is a
random process UUID and `daemon_started_at` is the pre-import process anchor;
missing legacy fields cannot establish explicit epochs. `loop_health` exposes
the static expected inventory with separate late/healthy/unknown names, actual
source clocks and duration-aware thresholds; interval-zero run-step work has no
lateness alarm. These fields make no root-cause or useful-progress claim.

The authoritative field definitions, inventory and exact equality semantics are
in [runtime metrics](../runtime-and-configuration.md#current-metrics-freshness-and-restart-epochs-thr-408-p1).
Both current and persisted snapshots share the composer; format 3 persistence
projects aggregates rather than copying evidence and per-route HTTP detail. Current payload
≤128KiB and collection p95 ≤100ms are measured with the documented disposable
workload; a miss remains a miss.

THR-308 PR4 queues the first metrics snapshot after successful ASGI/listener
startup returns. Early scheduler ticks skip telemetry persistence; recovery stays
before serving. The same composer/throttle/retention owns later writes. Live
metrics and readiness use current state; history permits an empty store.

> Moved verbatim from the repository-root `AGENTS.md` on 2026-10-30. Sections keep
> their original relative order. Where a later section says it supersedes or
> extends an earlier one, the later section controls; sections marked
> "Historical" are retained evidence, not current instructions.

- **Usage v1 lifecycle attribution and reply linkage (THR-272 PR2/PR2b).** Invocation-time cohort identity is additive and never inferred from current agent configuration after the fact. `thread_invocations.executor` and `.model` are nullable TEXT populated with `started_at`; legacy rows remain NULL. `thread_invocations.reply_message_seq` is a nullable INTEGER set atomically with a reply message only when that transaction terminalizes the same thread/agent wake; a partial unique `(thread_id, reply_message_seq)` index enforces one wake per persisted message. NULL means the reply outcome was not recorded (legacy or no persisted message), not “no reply”; there is no inference or backfill. Task `session_start` retains `workspace` and also records runtime `session_id`, actual spawn purpose (`worker_execution`, `manager_decision`, or `unattributed`), executor, and nullable model. Decision versus worker purpose follows the immutable spawn mode (`task` versus `subtask`), not role, ownership, or root/leaf shape; THR-247 callback-only recovery sessions are `unattributed` and remain durably identifiable through `task_completion_recoveries.recovery_session_id`. `dream_started` records executor and nullable model. A missing configured model remains SQL/JSON null, never the guessed literal `default`; no historical backfill occurs. Current contract: `docs/specs/2026-09-30-usage-v1-design.md`.
- For new built-in Codex conversational REPLY observations from `exec resume`, including declines, the thread writer stores five NULL counts with the model and masked raw evidence. Starts remain in coverage denominators. Fresh fallback and nudge writes retain their own counts subject to the existing first-commit rule.
- Sequential task Usage follows the [task session contract](../../specs/2026-09-30-usage-v1-design.md#task-session-starts). Each final executor return with Usage gets one best-effort observation under the launch identity, including raw-only and unsuccessful returns. A missing row does not establish whether the invocation ran or settled.
- **Usage v1 read model (THR-272 PR3).** Bearer-authenticated `GET /usage/workload` and `GET /usage/efficiency` compute adjacent rolling 168-hour windows from lifecycle facts before optional usage correlation. Workload emits only agents active in the current window; comparison never fabricates previous-only rows. Replies count only consumed REPLY wakes with non-NULL `reply_message_seq`, disclose recorded/total-consumed outcome coverage, and withhold the Replies delta if either window contains an unknown outcome. Task usage joins by task/agent/runtime session, thread usage by thread/agent/runtime session (invocation-token fallback), and dream usage by dream ID/agent—never provider session ID. Missing or ambiguous usage remains in denominators; normalization alone defines coverage and reported token observations. NULL model is the distinct unpinned cohort, recovery stays outside Efficiency rows, and server-computed deltas enforce row-level 95%/unattributed suppression plus metric-level baseline withholding. No DDL or writer behavior is involved. Current contract: `docs/specs/2026-09-30-usage-v1-design.md`.

- **Metrics persistence** (THR-066): daemon-global `metrics.db` at `<runtime_root>/metrics.db` (NOT per-org). Append-only snapshots every ~60s, 30-day retention. The store is `runtime/daemon/metrics_store.py`; its cross-thread SQLite connection is serialized by one reentrant lock across initialization, reads/fetches, writes/commits, health, offline maintenance and close; the periodic writer piggybacks the work-hours and schedule scheduler loops. **Routes**: `GET /api/v1/metrics` (live snapshot + pull-gauges), `GET /api/v1/metrics/history` (bucketed series by default, explicit raw compatibility, bearer-authed, `?since=&until=&mode=&buckets=&limit=` query params). HTTP latency is labelled by the matched FastAPI **route template** (e.g. `POST /api/v1/orgs/{slug}/tasks/{task_id}/completion`), never the literal `request.url.path`; an unmatched request records `METHOD __unmatched__` and a handler exception records `METHOD __error__` (elapsed time still recorded, exception re-raised). Snapshots carry an additive `format_version` marker (`3` = aggregate persistence, `2` = template labels; a stored row without it is legacy raw-path format and stays readable). Each persist cycle logs non-sensitive storage telemetry (route-label cardinality, serialized bytes, row/prune counts, oldest/newest capture, DB/WAL bytes, page/free-list counts). Never delete `metrics.db`, `-wal`, or `-shm` manually. **Offline maintenance (startup-only, TASK-5443 replacement):** `python -m runtime.daemon --maintenance` (or `scripts/daemon.sh maintenance`) is an explicit one-shot that runs BEFORE the daemon binds an HTTP listener or starts its lifespan/schedulers/workers and then exits — it never serves traffic and never coexists with a running daemon. It runs the ordered MetricsStore sequence (strict-before prune at the unchanged 30-day cutoff → WAL checkpoint → `PRAGMA integrity_check` must be exactly `ok` → controlled `VACUUM` → post-VACUUM WAL checkpoint → post-vacuum integrity evidence), logs bounded before/after telemetry (DB/WAL bytes, rows, cutoff, page/free-list counts, duration, pre-/post-vacuum checkpoint and integrity outcomes, prune count, snapshot-size and route-label cardinality — never raw IDs/labels/content), and returns 0 on success / nonzero on fail-closed failure with a bounded, redacted classification (stable code or `operational-error`) plus fixed recovery guidance — never raw exception text, tracebacks, filesystem paths, or injected content — and no automatic retry (a fresh explicit invocation is required). Run it only while the daemon is stopped; it first takes the same daemon lifetime lock (lock failures keep the bounded redacted error), refuses when a daemon pid is alive, and SQLite fail-closes (checkpoint busy / VACUUM locked) if a live holder exists. There is deliberately no live maintenance route, gate, or scheduler.

**Failure diagnostics (THR-220).** Failed thread-invocation audits retain capped raw stdout/stderr tails as additive payload keys. For failed Codex thread turns with a nonzero exit and no callback, the timeline [prefers the masked `turn.failed` message](../features-and-invariants.md#thread-agent-session-resume). Signal exits keep this display text in the audit reason and the original classification with its signed exit in the invocation. Except for Codex task failures below, other task, thread, and dream reports select one bounded human cause from complete stderr before tailing. They ignore exact known benign launcher/trust lines and retain meaningful stderr, including lookalikes. The proven API-error/session-limit envelope separately retains its bounded reset notice on those existing surfaces. This is not a comprehensive redaction guarantee and does not alter raw classifier, rate-limit, exact-eviction, retry-owner, or breaker inputs. Claude's session-limit notice is terminal but is not a short-backoff rate-limit retry signal.

**Codex task failures (THR-472).** For workers and managers, read complete stdout
JSONL before newline conversion or truncation. LF and CRLF separate records.
A bare CR cannot introduce a new event. Other stream consumers keep their
existing newline handling. Only the last turn outcome can supply a cause. For
`turn.failed`, use `error.code` or, only if absent, decode the whole
`error.message` once for nested `error.code`. The only mapped diagnostic is
`cyber_policy — Provider policy restriction`. Otherwise show Codex and the
observed exit status, or state that the status is unavailable. Neither provider
prose nor stream excerpts belong in this note. Recall and eligible thread
failures use the same note. Web task detail, recall and human CLI details
hide historical raw session previews, including those copied into a carrier's
`causal_reason`. Stored notes and JSON responses stay intact. This leaves direct thread
invocations, classification, callback acceptance and recovery unchanged.



## Daily workflow physical integrity advisory (I1b)

The existing machine-local future 03:00 disk-sweeper wake independently launches
`org_integrity_monitor` before sweep admission, stop-file, markers or native
writer reservation. It checks known roots, including broken/unattached orgs,
serially. A missing wake is missed; startup does not catch up. Advisory results
never gate loads, tasks, workflows or admission and trigger no repair,
notification, restore, hold or cancellation.

The existing Audit filter `action=workflow_integrity_check` exposes the closed
`workflow-integrity-report@1` payload in the unchanged empty-task/daemon envelope.
It carries org/runtime key, local date/timezone, UTC start/finish, outcome,
reason/stage, elapsed/steps, snapshot identity digest, report id and reporting.
Native corruption text, SQL, paths from cells, credentials and row data never
cross this boundary. `ok/full_integrity_ok` requires one literal native `ok`
and normal EOF. Native non-ok or CORRUPT/NOTADB is failed; unavailable is never
success or proof of no corruption.

Under `<daemon_home>/workflow-integrity/<runtime-key>/<slug>/`, exclusive date
reservation/final files retain each attempt; private 0700 directories and 0600
files use literal no-follow, single-link, dir-fd writes and fsync. An interrupted
reservation is unavailable, never success. Date observations remain immutable;
`latest.json` carries separately observed external/audit reporting status after
audit mirroring. A pending audit state in the immutable date record does not
claim audit persistence. Latest reads are bounded to 32 KiB and a cooperative
one-second deadline; late publication refuses and preserves uncertainty.
Audit mirroring uses a separate bounded writer after the checker closes.
If both sinks fail, the sanitized log is
`workflow_integrity_report_unavailable`; no persistence is claimed. Stale latest
retains its date. Reports have no automatic retention cleanup. A3 owns the later
independent setup-status projection; this change adds no Audit UI.

### Narrow thread startup release (THR-357)

`thread_startup_release` logs an unproven-lock skip with its proof reason, a
capture-unavailable category, or each attempted invocation's released/retained
category. It never logs invocation tokens, command bodies or raw exceptions.
`thread_delivery_startup_release` is the append-only daemon audit in existing
thread scope. Raw `failed_cleanup` history and selected-history cleanup diagnostics
remain available after release; delivery permission is a separate interpretation.
Before-COMMIT failures retain the obstruction; unknown COMMIT/restoration aborts
startup without retry. See [the lifecycle contract](runtime-lifecycle.md#narrow-previous-boot-thread-release-thr-357-fix-1--1136).

## Retained native launch audit history

Founder THR-408 seq58 (2026-12-03) withdrew launch Health metrics and their
exclusive recorder. No new `native_launch_attempt_eligible`,
`native_launch_attempt_started` or `native_launch_attempt_failed_before_start`
observations are written. Retained rows are not deleted or migrated. Audit
keeps bilingual labels and action filters for them. The exact three action names
remain informational in human failed-leaf recovery; unknown actions still yield
`ambiguous_history`. They confer no native ownership or cleanup authority.
`task_native_launch_boundary` and `TaskInvocation._begin_launch_attempt` remain
Pause/refusal protection and are independent of the removed Health recorder.

## Bounded Health history and evidence (THR-408 P5)

`GET /api/v1/metrics/history` defaults to `mode=bucketed`, 400 buckets
(`buckets=1..400`). A missing `until` pins server UTC now; missing `since`
means the preceding 24 elapsed hours. Aware ISO offsets are normalized to UTC;
naive/reversed bounds return 422. Bounds and every bucket are **[since,until)**,
including across DST. `limit` applies only to `mode=raw`, the old inclusive,
newest-first `{snapshots:[{id,captured_at,snapshot_json}]}` contract (1..5000).
The Health page reads `mode=bucketed` (THR-408 W1); the raw web adapter
remains exported but unused. That opt-in compatibility response is outside the bucketed byte
budget and can still be large; the default API never returns raw receipt rows.

Bucketed JSON contains `definition_version`, normalized bounds, `bucket_seconds`,
`buckets`, `series`, `coverage`, and `limitations`. The shared bucket array has
sample/invalid counts, expected/occupied UTC minute slots, `gap`, and `restart`.
Each fixed named series has parallel `max`, `mean`, and `samples` arrays. Null
with zero series samples is a gap/unknown, never measured zero. Maxima preserve
observed peaks, not incidents between samples. Restart objects expose epoch
count, first/last boot IDs, earliest/latest `daemon_started_at`, unknown-epoch
samples, `spans_restart`, and `changed_since_previous` known sample bucket.
These bounded extrema disclose multiple boot identities inside one bucket without
an unbounded marker list. `inferred_from_uptime` marks a strict decrease between
valid finite non-Boolean uptimes >=0, including zero. Compare in snapshot ID
order, skipping examined unusable values; use the later sample's recorded UTC
time to choose its bucket. Equal timestamps and wall-clock rollback do not
reverse capture order. The previous valid retained observation can precede
`since`; a pruned/missing predecessor is never invented. Inference supplies
neither exact restart time nor event count. Explicit boot-ID evidence takes
precedence in the same bucket. If a row and its immediately preceding retained
row both have boot IDs, those IDs settle the pair without uptime JSON/pending.

The 20 series are task population and eight exclusive states; persisted/live/
unknown jobs; executor sessions and run-step queue; host active/cap/queue/oldest
wait seconds; and receipt publications/residue count. SQL aggregates the scalar projection into at most 400 rows; HTTP p95
history is deliberately absent. Coverage carries valid/invalid sample counts,
earliest/latest valid observations, expected/occupied/missing UTC minute slots,
widest consecutive missing slots, and pending legacy rows. Slot coverage is not
uptime. Series sample counts independently disclose missing source values.
There is no event-accounting completeness claim.

**Migration:** `MetricsStore` idempotently adds `metrics_history_samples`
(snapshot PK, UTC epoch, validity, boot/start markers, fixed scalar columns),
its epoch index, and `metrics_uptime_evidence(snapshot_id PRIMARY KEY,
uptime_seconds REAL)`. An evidence row means examined; null remembers unusable
uptime, including invalid JSON. Already scalar-projected rows participate too.
No existing column changes meaning and startup does no JSON backfill.
Each bucketed read shares a **256 old-JSON-row** budget between conversion and
uptime evidence, under the same store lock/transaction. It fills the selected
range newest capture first, then the predecessor chain it needs. Metadata joins
discover missing evidence after older-daemon writes even with older timestamps;
no high-water mark is trusted. Old JSON stays byte-for-byte intact. Invalid
values are never zero. No inferred marker crosses an unexamined retained row;
confirmed markers remain stable while independent pending work fills.

Coverage's optional `restart_evidence_pending` describes only this range and
its predecessor dependencies. `restart_evidence_unavailable` counts selected
rows with neither a boot ID nor usable uptime; `legacy_json_rows_examined` reports the
shared read budget. Pending makes coverage `partial` without erasing available
scalar gauges. `legacy_rows_pending` separately qualifies unconverted gauges,
lower-bound maxima and gaps. Exhausting pending does not make unusable evidence
proof of restart absence. No background fill: fixed minute fixtures with one
valid predecessor take up to 1/6/169 successful reads for 1h/24h/30d at 256 rows;
long invalid predecessor chains can take more. At the 60s cadence after an
immediate first read, 24h is about 5 minutes and 30d about 168 minutes; hidden
tabs, errors and tighter budgets extend this. The 7d UI is about 40 reads;
30d remains API-only. New aggregate JSON, scalar and evidence rows commit
atomically; failed fills/appends roll back rather than declaring completion.
Existing 30-day pruning also prunes the projection and orphan evidence left by
older writers. Source joins prevent such orphans contributing before prune.
There is no VACUUM, file deletion,
disk reclamation, new background migration or live deployment in this change.

**Persistence:** format 3 keeps existing counts/freshness/epochs, loop records,
host aggregates and only the `http.__all__` sample statistics. Receipt `recent`,
survivor identities, backend evidence text and per-route HTTP entries stay on
their diagnostic/live sources. Compact UTF-8 JSON is capped at **16,384 bytes**;
an oversize sample fails containment/persistence telemetry rather than silently
dropping numeric measurements. Legacy format 2/raw-path rows stay readable.
The default collection cadence and retention do not change.

**Retired launch fields:** current snapshots have no launch section or source,
and bucketed history has no launch series. Existing projection tables keep old
launch columns unused; inserts name active columns so upgraded stores accept
new samples and lazy conversion. There is no ALTER, rebuild or startup scan.
Raw history retains its inclusive/newest-first envelope but omits the old
`launch_attempts` field and source from decoded response JSON only. Corrupt JSON
remains unchanged. Stored snapshot bytes and historical scalar values are never
rewritten. New compact snapshots ignore legacy launch fields too.
`/metrics/launch-attempts` is removed. A new web bundle ignores an old daemon's
extra launch fields; obsolete bookmarked/restored launch drawers open plain Health.

`/metrics/receipts?cursor=...` pages the retained 64-receipt window at 50/page.
Current `/metrics.host_sessions.receipts.recent` is the same first page with
`more_results_available`/`next_cursor`. Cursors pin boot/publication identity;
restart or eviction returns 409 rather than shifting the page or inventing old
receipts. Publication sets `observed_at`; repeated reads never renew it. Receipts
are process-local retained diagnostics, not a durable attempt ledger. Public
`/health` still omits receipt detail and this private source clock. Survivor
identities remain bounded to 16; other Health lists use fixed inventories.

Focused fixtures and production-shaped measurement commands are in
[local CI](../../operations/local-ci.md#bounded-health-history-observation).

Focused supervisor outcome preservation and history upgrade checks use the
supported standalone scripts documented in local CI. The deleted recorder-only
suite is superseded by those remaining behavior contracts; no retired Python
unit suite or Product E2E run is implied.
