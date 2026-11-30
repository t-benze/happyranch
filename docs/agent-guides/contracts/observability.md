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
- **Usage v1 read model (THR-272 PR3).** Bearer-authenticated `GET /usage/workload` and `GET /usage/efficiency` compute adjacent rolling 168-hour windows from lifecycle facts before optional usage correlation. Workload emits only agents active in the current window; comparison never fabricates previous-only rows. Replies count only consumed REPLY wakes with non-NULL `reply_message_seq`, disclose recorded/total-consumed outcome coverage, and withhold the Replies delta if either window contains an unknown outcome. Task usage joins by task/agent/runtime session, thread usage by thread/agent/runtime session (invocation-token fallback), and dream usage by dream ID/agent—never provider session ID. Missing or ambiguous usage remains in denominators; normalization alone defines coverage and reported token observations. NULL model is the distinct unpinned cohort, recovery stays outside Efficiency rows, and server-computed deltas enforce row-level 95%/unattributed suppression plus metric-level baseline withholding. No DDL or writer behavior is involved. Current contract: `docs/specs/2026-09-30-usage-v1-design.md`.

- **Metrics persistence** (THR-066): daemon-global `metrics.db` at `<runtime_root>/metrics.db` (NOT per-org). Append-only snapshots every ~60s, 30-day retention. The store is `runtime/daemon/metrics_store.py`; its cross-thread SQLite connection is serialized by one reentrant lock across initialization, reads/fetches, writes/commits, health, offline maintenance and close; the periodic writer piggybacks the work-hours and schedule scheduler loops. **Routes**: `GET /api/v1/metrics` (live snapshot + pull-gauges), `GET /api/v1/metrics/history` (bucketed series by default, explicit raw compatibility, bearer-authed, `?since=&until=&mode=&buckets=&limit=` query params). HTTP latency is labelled by the matched FastAPI **route template** (e.g. `POST /api/v1/orgs/{slug}/tasks/{task_id}/completion`), never the literal `request.url.path`; an unmatched request records `METHOD __unmatched__` and a handler exception records `METHOD __error__` (elapsed time still recorded, exception re-raised). Snapshots carry an additive `format_version` marker (`3` = aggregate persistence, `2` = template labels; a stored row without it is legacy raw-path format and stays readable). Each persist cycle logs non-sensitive storage telemetry (route-label cardinality, serialized bytes, row/prune counts, oldest/newest capture, DB/WAL bytes, page/free-list counts). Never delete `metrics.db`, `-wal`, or `-shm` manually. **Offline maintenance (startup-only, TASK-5443 replacement):** `python -m runtime.daemon --maintenance` (or `scripts/daemon.sh maintenance`) is an explicit one-shot that runs BEFORE the daemon binds an HTTP listener or starts its lifespan/schedulers/workers and then exits — it never serves traffic and never coexists with a running daemon. It runs the ordered MetricsStore sequence (strict-before prune at the unchanged 30-day cutoff → WAL checkpoint → `PRAGMA integrity_check` must be exactly `ok` → controlled `VACUUM` → post-VACUUM WAL checkpoint → post-vacuum integrity evidence), logs bounded before/after telemetry (DB/WAL bytes, rows, cutoff, page/free-list counts, duration, pre-/post-vacuum checkpoint and integrity outcomes, prune count, snapshot-size and route-label cardinality — never raw IDs/labels/content), and returns 0 on success / nonzero on fail-closed failure with a bounded, redacted classification (stable code or `operational-error`) plus fixed recovery guidance — never raw exception text, tracebacks, filesystem paths, or injected content — and no automatic retry (a fresh explicit invocation is required). Run it only while the daemon is stopped; it first takes the same daemon lifetime lock (lock failures keep the bounded redacted error), refuses when a daemon pid is alive, and SQLite fail-closes (checkpoint busy / VACUUM locked) if a live holder exists. There is deliberately no live maintenance route, gate, or scheduler.

**Failure diagnostics (THR-220).** Failed thread-invocation audits retain capped raw stdout/stderr tails as additive payload keys. Task, thread, and dream reports select one bounded human cause from complete stderr before tailing; exact known benign launcher/trust lines do not win, while meaningful stderr (including lookalikes) does. The proven API-error/session-limit envelope separately retains its bounded reset notice on those existing surfaces. This is not a comprehensive redaction guarantee and does not alter raw classifier, rate-limit, exact-eviction, retry-owner, or breaker inputs. Claude's session-limit notice is terminal but is not a short-backoff rate-limit retry signal.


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

## Native launch attempt evidence

The three append-only audit actions are `native_launch_attempt_eligible`,
`native_launch_attempt_started` and `native_launch_attempt_failed_before_start`.
Phase is encoded in the action, not a payload discriminator. Every row carries
the supervisor-minted `attempt_id`, `invocation_kind`, `logical_id`, `agent`,
nullable `session_id`, zero-based `retry_ordinal` and UTC `observed_at`.
`terminal_reason` occurs only on failed-before-start. The ordinal is the actual
supervisor outcome attempt, including retained task/thread/producer retry state;
it does not rely on a stale producer request ordinal. `observed_at` is occurrence
time; the shared audit writer stamps `audit_log.timestamp` at insertion. The read
helper uses occurrence time for windows, start times and session-failure joins,
including late writes. The Web action-level registry
classifies eligible/started as dispatch and failed-before-start as failure;
narratives are supplied in English and Simplified Chinese within the Audit feature.

Task rows use the actual task ID, even where admission's logical id is a draft
request key. Non-task rows use `thread:<thread_id>`, `dream:<dream_id>`,
`wake:<work_hour_id>` and `schedule:<schedule_id>`. This follows the existing
collision-free generic scope convention documented under artifacts/config in
[features and invariants](../features-and-invariants.md); it changes neither
`audit_log.task_id` meaning nor historical lifecycle scope keys. No migration,
index or backfill is added; existing task/action indices are reused.

Human failed-leaf recovery reads these task-scoped rows as informational
observations for exactly the three actions above, including original and
recovery-session attempts. The rows and payloads remain intact. They neither
select a recovery result nor establish its cause; selected owner/session/result
checks and foreign/unknown-action rejection remain unchanged. See the
[recovery-history contract](task-orchestration.md).

Launch/supervisor paths only submit bounded in-memory queue entries; they never
perform or await the sink write. Full queues drop immediately and increment
`not_measured`. The single off-launch worker delegates through `AuditLogger` to
the existing synchronized `Database.insert_audit_log`: exactly one row's
INSERT+commit per transaction, with no batching or wait between rows under the
DB lock. The independent SQLite writer connection is removed. Audit writes
cannot enter a native lifecycle/boundary transaction; the shared lock serializes
them after its owner releases it. An already-open transaction is refused without
committing or rolling back its owner's work. Failed audit SQL rolls back its own
row under the same lock before returning to the worker. Observation submission
does not change the original freeze/abandon/cleanup/publication/lease steps.

Accepted residual: shared-DB single-row contention, **including a storage-stalled
INSERT+commit**, can delay native admission/start/terminal persistence and thus
launch/lease completion when those paths need the same DB. This is the coupling
of any existing concurrent audit row; the writer does not isolate native DB
work from a stalled commit. The 100ms deadline counts measurement loss and
skips expired queued writes; it does not interrupt an active commit or release
its lock. Sink raises, timeouts and drops do not replace the launch outcome and
increment `not_measured` once per write. Late active writes may still persist.

`runtime/daemon/launch_attempts.py:read_launch_attempts` returns separate pages
for recent attempts, unresolved, failed-before-start and post-start failure
evidence. Each page fetches 51, returns at most 50 summaries and exposes
`more_results_available` and `next_before_id`, without an exact list total.
Callers retain `cutoff_id`, `since` and the independent cursors for subsequent
pages. The audit watermark freezes action membership; existing task result
sources are observed at the current read snapshot and can acquire later evidence.
A zero-busy-timeout read-only connection and 250ms SQLite VM deadline bound the
source query. Budget/DB failure marks the source unavailable and pagination
unknown, rather than reporting an empty complete population.

Eligible-only and started-only observations remain `unresolved`; no success or
failure is inferred from age, a missing callback, current task state, cleanup
state or absence of a later row. The helper separately links persisted failed
`task_results` by exact task/agent/runtime-session and an occurrence at or after
positive start. This is **session-level failure evidence**, not an outcome or
cause assigned to each retry sharing that session. Existing non-task failure
audits lack a matching runtime-session identity; the helper does not claim that
scope-only matches establish a post-start failure. It exposes task, thread and
audit investigation links only to routes present in `web/src/routes.tsx`.
The process-lifetime `not_measured` counter is independent of the selected org
and window. Recording is explicitly forward-only and partial. Health consumes read-only counts and pages as described below; no rate is computed.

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
These bounded extrema disclose even several restarts inside one bucket without
an unbounded marker list. Legacy rows without epoch evidence stay unknown.

The 25 series are task population and eight exclusive states; persisted/live/
unknown jobs; executor sessions and run-step queue; host active/cap/queue/oldest
wait seconds; receipt publications/residue count; and five recorded launch
counts. SQL aggregates the scalar projection into at most 400 rows; HTTP p95
history is deliberately absent. Coverage carries valid/invalid sample counts,
earliest/latest valid observations, expected/occupied/missing UTC minute slots,
widest consecutive missing slots, and pending legacy rows. Slot coverage is not
uptime. Series sample counts independently disclose missing source values.
There is no event-accounting completeness claim.

**Migration:** `MetricsStore` idempotently adds `metrics_history_samples`
(snapshot PK, UTC epoch, validity, boot/start markers, fixed scalar columns)
and its epoch index. No existing column changes meaning and startup does no
backfill. Each bucketed read converts at most **256** matching legacy JSON rows
under the store lock; old JSON stays byte-for-byte intact. Invalid JSON is
recorded invalid, never zero. While rows remain, coverage is `partial`, maxima
are lower bounds, and gaps may contain unconverted evidence. Further reads
continue the bounded conversion; no silent full-coverage claim or first-week
budget waiver. New aggregate JSON and scalar rows commit atomically. Existing
30-day pruning also prunes the projection. There is no VACUUM, file deletion,
disk reclamation, new background migration or live deployment in this change.

**Persistence:** format 3 keeps existing counts/freshness/epochs, loop records,
host aggregates and only the `http.__all__` sample statistics. Receipt `recent`,
survivor identities, backend evidence text and per-route HTTP entries stay on
their diagnostic/live sources. Compact UTF-8 JSON is capped at **16,384 bytes**;
an oversize sample fails containment/persistence telemetry rather than silently
dropping numeric measurements. Legacy format 2/raw-path rows stay readable.
The default collection cadence and retention do not change.

**Launch counts:** current `/metrics.launch_attempts.counts` carries `eligible`,
`started`, `failed_before_start`, `unresolved`, `failure_after_start`, or null
when unavailable/cold. These counts overlap by definition, not exclusive states.
Unresolved means no recorded pre-start failure, even after a start or a correlated
failed session. `failure_after_start` is exact task/agent/runtime-session failed
`task_results` evidence at/after start, not an assigned attempt outcome. Coverage
is retained forward-only partial audit across loaded orgs. `not_measured` is the
writer's single process-lifetime counter, never summed once per org. The cache
refreshes on demand every 30s on one nonblocking worker; each org read retains
the helper's read-only/zero-busy-timeout/250ms SQL budget. Attachment/DB identity
changes invalidate it, and old workers cannot publish across invalidation.
`not_measured_observed_at` records the writer's initial zero observation or
latest counter increment, independently of audit event time. Reads and cache
refreshes never renew this clock. `observed_at` and `sources.launch_attempts`
retain original event time when events exist, so a recent counter increment
cannot renew old event evidence. A successfully read zero-event loaded org is
supported: its counts are zero and its source clock falls back to the writer's
counter observation, rather than reporting missing evidence. Unknown clocks
remain null; failed/cold audit reads remain unavailable/null, even when the
process counter is known. No launch-failure rate is exposed.

**Evidence:** bearer-authenticated `/metrics/launch-attempts?org=...&kind=...`
requires a loaded source org, with optional aware `since` and opaque `cursor`.
Kinds are `recent_attempts`, `unresolved`, `failed_before_start`, and
`post_start_failure_evidence`. Every response returns `items` (at most 50),
`more_results_available` (null on unavailable), `next_cursor`, source time,
source availability, org/kind and recording/counter metadata, without an exact
list total. Keep org/kind/since unchanged when returning the cursor. It pins
the audit watermark, keyset position and retained audit-source window. A
subsequent read compares the pinned oldest row and source-row count under that
watermark in the same SQLite snapshot; partial or complete source eviction
returns HTTP 409 and requires restarting the retained window. Later audit
appends do not invalidate the cursor. Task-result evidence remains a separate
current read snapshot. Returned investigation links preserve the actual org.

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

Focused standalone verification (synthetic SQLite, supervisor/backend boundary
fixtures and real local generic/custom executor children, no provider calls):
`PYTHONPATH=$PWD uv run --frozen pytest scripts/test_native_launch_attempts.py -q --tb=short`.
The fixtures isolate the unrelated org guardian and cover all five launch kinds,
the two exclusions, positive PID versus placeholder PID, frozen pre-start
reasons, fresh/restored retries, cleanup failure stage, actual shared-writer
raising/stalled commits, native transaction exclusion, external DB locks, bounded
queue drops, unresolved reporting, exact session evidence and pagination.
The same venue drives the real fresh-org schema, roster, supervisor/shared sink
and human failed-recovery history reader: all three native actions preserve an
eligible selected recovery; a foreign unknown action still yields
`ambiguous_history` and wrong selected owner/session/result still refuses.
