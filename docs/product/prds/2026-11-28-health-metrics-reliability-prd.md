# Health metrics reliability PRD

| Field | Value |
| --- | --- |
| Status | draft — v1.1 decision reconciliation, pending final Founder sign-off and build approval |
| Owner | Product Lead (`product_lead`) |
| Date | 2026-11-28 |
| Source Links | THR-408 seq1–37, especially Founder seq13/28/32, Product seq33/37 and Engineering seq26/31/35; TASK-19790; TASK-19748 feasibility at `780c6e0a61bb971836bdf1949d119c702513293a`; TASK-19627 `health-metrics-assessment.md` and `evidence.md`; TASK-19671; [operational evidence PRD](2026-08-04-operational-evidence-observability-assistant-prd.md); [host-resource concurrency](../../specs/2026-08-24-host-resource-concurrency.md); [observability contract](../../agent-guides/contracts/observability.md) |
| Commitment Boundary | analysis-only — this document proposes scope and acceptance; it authorizes no implementation, deployment, schema/data change, restart, maintenance, timeline or follow-on task |
| Founder Decisions | Ruled: PRD first (seq13); D1 required counts-first scope, no launch-failure percentage and more-results-available pagination (seq28); D2 attempt recording rather than failure-only (seq32). Required: D3 budgets, design6–8 and final PRD/build approval. Design5 follows no-rate decision. D4 maintenance and any schema migration remain separately reserved. Engineering support at seq35 is not Founder approval. |

## 2026-12-07 entry-point amendment — THR-408 seq65 / seq68

Founder-approved ("a large panel is ok"): Health is daemon-wide, so it is no
longer an item in the org left sidebar. A global "System health" button at the
top right of the app bar (every page and org, beside language and theme) opens
Health as a near-full-screen, scrollable panel over the current page: inset
24px on desktop, full screen on phone widths. The panel title is Runtime
Health with the scope line "Shared across organisations on this daemon"
(zh-CN "本守护进程上的所有组织共享"), the live polling chip and a close control.

- Health keeps its URL, `/orgs/:slug/health`. Opening pushes it with the
  current page saved as the background; browser Back, Esc, the close control
  or an overlay click closes it and returns focus to the button. The page
  underneath stays mounted, so its scroll position and unsent drafts survive.
  A direct load or bookmark opens the panel over that org's Home; closing then
  goes to Home. Links out of the panel navigate normally and the panel closes.
- The button shows a small dot only when the live snapshot is stale or needs
  attention: exactly the snapshot-derived warnings the panel lists
  (transport error, older daemon shape, stale/unavailable source, collector not
  fresh, unknown jobs). History-only warnings show inside the panel only. The
  accessible name and tooltip say "System health — needs attention"; the dot
  is never colour alone.
- Request cost: no new endpoint or field. While the panel is closed the button
  reads `GET /api/v1/metrics` at the existing 15s cadence (paused while the
  tab is hidden, plus the existing immediate read on tab return); while it is
  open the panel's own 15s/60s reads apply and the button stops its own timer,
  so a tab makes one 15s `/metrics` poll either way. History is read only while
  the panel is open.
- Refresh, freshness, D3 targets, launch-metric removal and all other
  requirements below are unchanged.

## 2026-12-03 decision amendment — THR-408 seq58 / seq62

Founder seq58: “i do not want the launch related health metrics, we can remove
them”. Launch tiles/counts, their history series, evidence drawers/endpoint and
the recorder are withdrawn. The historical requirements below remain for
traceability, superseded wherever they require launch metrics or recording.
D2, M03/M04, attempt accounting, HR-F03/HR-F04, AC-H02/AC-H03/AC-H08 and the
launch-event part of HR-F08/AC-H12 are **WITHDRAWN**, not failed or accepted.
The two controlled scenarios **failed launch** and **post-start failure** are
**WITHDRAWN**. Capacity wait (AC-H04) and stopped collector (AC-H05) remain
mandatory. AC-H01/H11/H12 retain their gauge, receipt, gap and availability
requirements; only launch-specific clauses are withdrawn.

Cleanup moves into Work now beside session capacity, with `host_residue`
freshness, counts, block reason and unknown/unwired states. No investigation
panel remains. Historical native audit rows, Audit labels/filters and recovery
exemptions remain; no deletion/migration. Native Pause/refusal protection and
launch/retry/cancel/shutdown behavior are unchanged.

Freshness/unknown states, task/job/capacity/collector diagnostics, receipts,
accessibility and all D3 size/speed/cadence targets remain. Per Product Lead
seq62, investigation-link requirements still apply to the links that remain.
The final follow-up PR covers AC-H04 capacity wait reason, AC-H06 legacy
uptime-drop markers, HTTP method badge contrast and doc parity. TASK-20371's
`pr2-design-acceptance.md` accepts TASK-20380's design with all TASK-20383
corrections (R7a/R7b, R11-R16, F8 and E1); design acceptance is not behavioral
PASS. No third PR or added feature is authorized by this scope.

Capacity reason is `capacity_full`, derived from the current nonempty queue
and full controller state without changing admission. Legacy uptime evidence
is filled lazily even for already-projected rows. Compare successive valid
finite non-Boolean values >=0 in snapshot ID order, skipping examined invalid
rows; put a strict decrease in the later observation's timestamp bucket.
Include the last retained valid predecessor before the range. Never infer
across unexamined rows or move a provisional marker. Boot IDs settle pairs
where both adjacent retained rows have them, without uptime JSON/pending;
explicit evidence wins within a bucket. This establishes neither exact time
nor restart-event count.

Fill the selected range newest first, then its needed predecessor chain,
sharing at most 256 old JSON rows per request with scalar conversion. Pending
is range scoped; gauges and proven markers remain usable. When filling ends,
selected rows with neither boot ID nor usable uptime still qualify absence text.
Older-writer append/prune, concurrent readers and interrupted evidence writes
must preserve source/evidence consistency without JSON rewrites, boot scan,
table rebuild or high-watermark assumptions. New response fields are optional
for older-daemon web compatibility. The 30d window is API-only.

F8 measures every filling request separately from 100 settled requests on
43,200 approximately 49 KiB legacy rows, mixed scalar conversion populations,
through history plus JSON serialization. Each distribution must meet p95
<=500ms (linear interpolation at `(n-1)*0.95`); report p95/max time and response
size separately, with every response <=1 MiB. Warm OS cache is disclosed.
Method badges in both themes must meet unrounded >=4.5:1 small-text contrast.

## Recommendation and user decisions

Make Health a trustworthy investigation starting point. The first release must expose failed starts and blocked progress, repair misleading history and labels, and reduce repeated dashboard storage without losing access to diagnostic records. Detailed resource analysis and new HTTP analytics should wait. This gives up breadth to answer three operator questions reliably:

1. Is work executing, waiting for something, or failing?
2. What was actually observed in the selected window, and what is unknown?
3. Which canonical record should I open to investigate or make a decision?

A reachable collector is evidence about the collector. A session heartbeat is evidence of liveness. Neither proves useful work is progressing. Health must preserve these distinctions and must never combine them into a universal green score.

## Decision ledger and revision authority

v1.1 continues TASK-19671 / draft PR1924; it does not replace that PR or approve a build. The [design handoff](2026-11-28-health-metrics-claude-design-handoff.md) and [sign-off packet](2026-11-28-health-reliability-signoff.md) carry the same boundaries.

| Item | Settled or outstanding | Evidence / effect |
| --- | --- | --- |
| D1 | **Founder settled** | seq28 “D1: ok”: required P0+P1 counts-first release; exact evidence-list totals omitted in favor of “more results available.” Exact metric counts still reconcile to source records. |
| Rate / design5 | **Founder settled** | seq28 “no launch failure rate then,” retained through seq32/33. No percentage widget, rate-unavailable/zero-cohort placeholder, fixture control or conditional automatic unlock. Reintroducing a rate needs a separate Founder decision even if recording becomes complete. |
| D2 attempt record — **WITHDRAWN seq58 (2026-12-03)** | **Founder settled at product-choice level** | seq32 “attempt record” chooses Engineering's seq31 attempt/start/outcome reconciliation over Product's superseded seq30 failure-only recommendation. Stable identity, unresolved attempts, known-failure counts and explicit source coverage are required. Recording starts at rollout only; no historical backfill or perfect-coverage claim. Launch-path design/review and final build approval remain pending. |
| D3 | **Product recommendation; Engineering supported; Founder pending** | seq33 numeric budgets below; seq35 supports them with caveats, not a waiver or approval. |
| Design6–8 | **Product recommendation; Engineering supported; Founder pending** | seq33: late loops as supporting issues; remove HTTP p95 history chart; side-by-side desktop, investigation first, one column on phone. seq35 concurrence is feasibility support. |
| D4 | **Separately reserved** | Product seq33 recommends deferral; Engineering seq35 concurs. No stopped-daemon maintenance is authorized or made a release prerequisite. |
| Build | **Proposal only; Founder pending** | seq35 proposes approximately 6 PRs and ≤3 fix rounds per PR through normal review, QA and guarded merge. This task delivers documents and closes; no dispatch or timeline commitment. |

Earlier seq16/23/25/26 conditional-rate language and seq30 failure-only advice are superseded by seq28/32. Historical artifacts remain provenance, not operative release instructions. A schema migration, source-retention/access change, rate return, maintenance or changed acceptance target requires separate explicit scope/approval.

## Problem and evidence

### Observed evidence, with boundaries

**E1 — prior runtime observation.** Engineering TASK-19627 captured read-only evidence around 2026-11-28 00:20 Asia/Shanghai. It reported 1,383 snapshots in 24h and 9,868 in 7d, while the default history request returned 500; its oldest returned point was roughly 8.5 hours old. It reported approximately 24 MB per history response, a 1.90 GB metrics DB, approximately 48.8 KB per recent snapshot, and approximately 36.9 KB of repeated receipt detail per row. These are attributed historical measurements, not current baselines or acceptance results. This PRD does not repeat the runtime audit or re-measure these values.

**E2 — failure evidence.** THR-408 records TASK-19620 failing at launch, followed by a successful replacement assessment. The assessment recorded 11 `failure`, 51 `success` and one `cancelled` terminal receipt in a recent retained set of 63. This establishes a terminal-receipt breakdown only. It establishes neither 11 failed launches nor an eligible-attempt denominator, a time-window rate, a root cause or a current incident. The sampled history cannot exclude short incidents between snapshots.

**E3 — inspected source.** This draft inspected repository `t-benze/happyranch` at fetched `origin/main` **`30849beb3664bf200fa1f0fc2933ae195bf50aa3`**. Session bootstrap had failed to refresh the primary checkout, which remained at `65107878735d082265f039456f0c9e062430dd84`; a successful `git fetch origin main` and a separate guarded worktree reconciled documentation source freshness without resetting it. The assessed health/metrics/host-session files have no diff between Engineering's recorded remote `f3d603a84` and this inspected revision. Source inspection is not proof of the daemon's loaded revision or current runtime state; loaded-version parity and live measurements remain unverified. `happyranch-services` was not needed or refreshed for this PRD.

**E4 — feasibility and freshness reconciliation for v1.1.** TASK-19748 inspected `780c6e0a61bb971836bdf1949d119c702513293a`; its feasibility findings are source evidence, not runtime validation. TASK-19790 fetched main successfully to **`34494bd9cfa7551fb7b3d331f272add661cbf56f`**, retained the original PR head as its edit base and inspected the intervening source diff plus audit URL codec read-only in its own guarded worktree. Core Health/metrics/supervisor/job-liveness/token sources do not differ from the Engineering feasibility head. Other main changes include task detail and shared UI sources; link usability and rendered parity are not inferred. The primary checkout was not reset. Loaded-runtime identity remains **UNVERIFIED**. The v1.0 evidence below retains its original-head attribution.

At the original inspected revision:

- `HealthPage.tsx` fixes `since` when the window is selected and passes no history limit. `useMetrics` polls every 15s; `useMetricsHistory` has no polling interval. Trends use an index-based Sparkline and compute maxima from returned points.
- `routes/metrics.py` defaults to 500 rows and permits at most 5,000. `metrics_store.py` takes daemon-global snapshots on scheduler ticks, throttled to at least 55s between writes, and retains 30 days. This is approximately minute sampling, not continuous incident accounting.
- `metrics.py` retains the last at most 1,024 latency samples per route and separately for all routes. Its count is retained samples; percentiles overlap across successive snapshots and reset with the registry.
- `host_session_store.py` keeps at most 64 receipts in memory. `published_total` is process-lifetime publications; `by_terminal_reason` and other receipt aggregates describe the retained deque, not all publications. Receipt summaries lack durable attempt identity and occurrence timestamps. Empty fallback shapes can resemble measured zeroes unless explicit availability is added.
- Supervisor admission already exposes active/cap/queue/oldest wait/head stall reason, backend capabilities and residue gates. A pre-start prepare/spawn failure can return without a receipt. `on_started` is a distinct boundary after launch/bind. Task native launch-refusal audits and session-start records are additional evidence, not automatically a complete common attempt ledger.
- Task and job headline gauges count loaded-org nonterminal tasks and a default-limited list of retained `running` job rows (the DB list defaults to 50). These do not establish execution or process liveness. The job detail route can explicitly return `job_liveness_unknown`. `run_step_worker` duration covers an entire queue run step, including awaited session work and finalization, and records completion with interval zero.

### Product interpretation and hypotheses

**Inference:** plausible cards and green connection copy can reassure the Founder while a launch has failed, work is queued, or data collection has stopped. Misleading time windows prevent reliable incident comparison. These are product risks grounded in E1–E3, not measured user-error rates.

**Hypothesis to validate:** compact aggregate snapshots could reduce new metrics payload growth by roughly 75% at comparable workload. This is an efficiency estimate from E1's payload mix. It is not the primary user outcome, a guaranteed saving or permission to reclaim existing DB space.

## Users and workflows

The primary user is the Founder operating a multi-org daemon and deciding whether to investigate failed work, handle a human decision, or ask Engineering to examine capacity or runtime behavior. A delegated operator uses the same evidence within existing access. Engineering investigates canonical task/session/job/audit records; QA verifies reconciliation. This PRD creates no new operator role or permissions.

| Workflow | Health must enable | Decision stays elsewhere |
| --- | --- | --- |
| A requested review does not start | Find a recorded pre-start failure/refusal, its attempt stage and time, and open its task and diagnostic evidence | Retry, recovery, cancellation and policy decisions remain on canonical authorized surfaces |
| Work is waiting | See active/capacity, queued demand, oldest wait and observed reason; distinguish human decision, dependency, provider/admission wait and parked parent | Capacity/provider changes and human approvals remain explicit decisions |
| Investigate the previous day/week | Select a rolling window, see actual coverage, event counts, sampled peaks, gaps and restart boundaries; open an incident's retained sources | No inferred root cause or automatic remediation |
| Page answers but collector stops | See connection reachable separately from stale historical collection and uncertain workload visibility | Investigate collection; do not conclude workloads are healthy or failed |
| Review an old running job | Distinguish positive current runner evidence from unknown retained status and follow the job detail | No automatic declaration of death, cleanup or job-state repair |

## Goals and measurable success criteria

The D3 cadence, freshness, cost and threshold numbers below are **Product recommendations** (seq33), Engineering-supported (seq35), pending Founder approval and measurement. Other scripted acceptance measures remain the proposed final contract. No numeric target is a Founder SLA. Release verification uses controlled fixtures/disposable venues under existing test policy; this documentation task executes none of these runtime scenarios.

| Goal | Measurement and proposed acceptance signal |
| --- | --- |
| Diagnose interrupted work | In each of the controlled failed-launch, post-start failure, capacity-wait and collector-stop cases, a Founder/operator can identify the correct distinct condition and open the retained source in at most two navigation actions from Health. Historical four-case requirement: failed-launch and post-start cases WITHDRAWN seq58; capacity-wait and collector-stop cases must pass; time-to-diagnosis baseline is not yet measured. |
| Trust every displayed number | Every required metric and state has a source/window/scope/availability contract below. Exact counts equal eligible source records at a pinned cutoff, durations match source units, and any sampled approximation is labelled. No unexplained mismatch is accepted. |
| Trust history labels | 1h/24h/7d requests cover their entire requested interval or explicitly disclose partial/absent coverage. Fixture peaks, gaps, boundary events and restarts survive aggregation; an open page advances its window. All AC-H01–H07 pass. |
| Avoid false certainty | Every missing, stale, unsupported, unavailable, empty and zero-activity fixture renders its distinct text state; no unproven zero or connection-based workload-health verdict. AC-H04/H08/H09/H11 pass. |
| Keep dashboard cost bounded | Meet the proposed budgets below at a documented production-shaped workload; report bytes, rows scanned, elapsed/CPU and DB growth before/after. The approximately 75% estimate is reported as observed/not observed, never a reason to overlook a failed user case. |

## Priorities, v1 cutline and no-list

Both P0 and P1 below are required for a complete first release. Priority orders implementation planning only after approval; it does not allow a partial truthfulness release to be labelled complete.

| Priority | Required scope | Cost and tradeoff |
| --- | --- | --- |
| P0 | Honest history/window/labels; independent collector/workload states; failed launch versus post-start failure and refusal; source-linked investigation; capacity/wait visibility | Requires evidence joins or bounded additive instrumentation; relabelling the current receipt deque alone cannot meet the failure requirement |
| P0 | Explicit task execution/wait/park/internal distinctions and unknown job liveness; per-source freshness/coverage | More state modelling than a single count; prefer unknown to optimistic inference |
| P1 | Peak-preserving bounded history; moving windows; restart/gap/time axis; aggregate-only dashboard persistence with diagnostic-source preservation; minimal loop staleness and backend/residue presentation | Requires compatible history readers and cost validation; no historical rewrite or retention change |
| P0 · settled D2 — **WITHDRAWN seq58 (2026-12-03)** | Forward-only attempt recording, start/outcome reconciliation and unresolved attempts, with known-failure counts and explicit source coverage | New bounded instrumentation in existing audit storage is Engineering's recommended design. It cannot reconstruct missing history or guarantee all launches were captured. No launch-failure percentage is in this release. |

**Deferred/non-goals:** launch-failure percentage and every rate widget/placeholder/automatic eligibility unlock; exact evidence-list totals; detailed memory/CPU/process resource charts, cross-host analytics, expanded HTTP request/error-rate analytics, per-org HTTP attribution, percentile histograms, external alerting/paging infrastructure, new retention policy, a new diagnostic log/archive service, automatic retry/remediation, changes to session admission/enforcement, new auth/RBAC, currency/cost analytics, root-cause prediction and universal health scores. Existing resource values may remain accessible in their canonical diagnostics with provenance. Adding any of these needs a separate explicit decision, not assumed v1 scope.

**Reserved maintenance:** reclaiming existing SQLite space requires a separate Founder-approved stopped-daemon maintenance operation under the existing runbook. No stop, restart, VACUUM, DB-file deletion, migration, backfill or repair is authorized here. Reduced future logical growth does not imply a smaller existing file.

## Measurement contract

### Shared time, scope, freshness and coverage rules

All proposed values carry source identity/type, definition version, `as_of`, unit, scope, availability, and a coverage descriptor. Event projections additionally carry occurrence time and completeness/watermark; gauges carry collection time and sampling cadence; sample statistics carry their sample basis. Browser request success alone cannot refresh these timestamps.

- **Time:** store/compare aware instants in UTC. Render the user's timezone explicitly, with UTC in details. Calendar/DST offsets must not change a rolling elapsed-hour window. A history response pins server cutoff T and exact interval **[T−W, T)**. Bucket boundaries use the same half-open convention; no duplicated event on a boundary. Live cards state their own as-of, distinct from historical T.
- **Scope:** current metrics and supervisor are daemon-global across loaded orgs. Health appears beneath an org URL, so prominently say “Daemon · all loaded organizations.” Selecting another org must not silently relabel these values. Task/job diagnostic links preserve their actual org. Org-specific projections require genuine attribution; unknown-org evidence stays unattributed. A supervisor lease, tracked task session and running task are separate units and need not be equal.
- **Freshness proposal:** while visible, live reads every 15s and rolling history every 60s; refresh immediately on returning to a hidden tab or changing windows. Live collection is stale when age **>45s**; persisted collection stale when age **>180s**, based on the approximate 60s cadence. Equality remains fresh. A response received now with old source time remains stale. Display the actual age even below the threshold. These three-missed-cycle thresholds tolerate ordinary jitter; they do not assert outage or workload failure.
- **Coverage:** report requested bounds, earliest/latest valid observation, expected/observed sample slots, missing/invalid slots, widest gap, and event-accounting coverage separately for every source. For proposed 60s sampling, assign each sample to its UTC minute slot; show occupied valid slots and expected slots intersecting the requested interval as counts. This is **sample-slot coverage**, never uptime or incident-free coverage. Expose source-specific cadence for legacy rows; if not reconstructable, coverage is unknown. Do not add a coverage-percentage widget. Do not subtract downtime to inflate coverage. Warm-up, rollout start, eviction, reset and invalid data are explicit limitations.
- **States:** loading; available with measured zero; available with no events/zero traffic; empty history (no stored observations); partial; stale (retain last known with age); unavailable (collection/query failed); unsupported/unwired; denied; invalid/unknown. These are independent of workload states and can coexist (for example, a known failure plus partial coverage). An unavailable store/fallback must not serialize or render a convincing measured zero. Unresolved attempts remain visible separately, including when there are no known failures. Omit rate-related placeholders entirely.

### Per-metric source and semantics

Every row inherits the shared time/scope/coverage rules. “Proposed” denotes a product requirement, not an existing field. History stores only explicitly supported metrics; absent legacy fields stay unknown.

| ID / metric and decision | Definition and source | Window, scope and freshness | Limitations / required label |
| --- | --- | --- | --- |
| M01 Connection | Result/time of last metrics transport request; API client | Current browser connection to daemon; last success/error and request time | “Connected” describes transport only. Keep separate from collector and workload. 401/403 is denied; timeout/disconnect does not prove daemon death. |
| M02 Collector/history | Proposed last successful collection/persist timestamps, expected cadence, failures and source watermarks; persistence owner | Per source, daemon-global; 60s expected cadence; stale >180s for history | A fresh `/metrics` response may coexist with stopped persistence. Failed/disabled/unwired collection is unavailable, not zero. Collector heartbeat is not task progress. |
| M03 Failed launch / pre-start refusal — **WITHDRAWN seq58 (2026-12-03)** | Proposed eligible-attempt projection from actual producer/native preparation outcomes, supervisor launch stage and session-start evidence; task native refusal audits as applicable | Event counts by recorded outcome time in selected 1h/24h/7d window; attributed scope plus unattributed count; watermark required | Show failed launch, intentional refusal, cancellation and unknown-stage outcome separately. A retained `failure` receipt alone cannot prove launch failure. Eligible rules below. |
| M04 Failures after start — **WITHDRAWN seq58 (2026-12-03)** | Non-success outcomes with positive authoritative session-start evidence, separated into failure, timeout, rate-limited, cancellation/shutdown and unknown outcome; canonical lifecycle records plus receipts | Same event window/scope as M03, stage explicit | Session start is launch liveness, not useful progress. Receipt absence is evidence missing, not success. Retries are attempts, not extra failed tasks. |
| M05 Retired metric ID — no rate in release | Reserved to preserve v1.0 traceability; no derived rate field or UI | Not applicable | No percentage, placeholder, production fixture toggle or automatic unlock. Attempt recording serves incident reconciliation; any future rate needs a separate Founder decision. |
| M06 Host capacity and queue | Supervisor `admission.active`, `cap`, `queue_depth`, `oldest_wait_seconds`, `head_stall_reason`, shutdown and residue gate | Current daemon-global lease/demand gauges, 15s refresh; timestamped sampled history | Active leases include lifecycle phases/cleanup, not only executing tasks. Cap is effective observed cap, never a new recommendation. Queue zero is instantaneous. Age is continuous wait since original enqueue, not task creation. Head reason does not characterize every queued item. |
| M07 Task execution and waiting | Proposed exclusive projection of current task lifecycle, actual session/start/owner, dependency/wait and internal-carrier evidence | Current loaded-org tasks; refresh 15s. History is sampled state counts, never distinct-task throughput | Split executing, queued/eligible, waiting for human, waiting for dependency/job/provider/admission, parked parent, internal carrier, and unknown. Keep lifecycle status visible. No count of nonterminal rows labelled “running.” |
| M08 Job state and liveness | Retained job status plus bounded runner/native identity observation through existing job owner; `job_liveness_unknown` | Current loaded-org jobs; expose actual observation time/age, method, supported/observed/unobserved population and observation coverage independently of API/browser freshness | Cached observation time is never renewed by an API refresh. An old live observation becomes stale/unknown under the validated liveness policy; unsupported, exhausted or unobserved jobs remain unknown. Cache cadence, max trustworthy age, invalidation/restart and platform rules are Engineering-owned validation dependencies, not assumed 15s observations. No probe in browser per row. |
| M09 Tracked task sessions | `SessionTracker.count_active()` summed across loaded orgs | Current gauge; refresh 15s; sampled max in history | Label “Tracked task sessions,” not all host invocations. Reconcile by unit; difference from supervisor active leases is not automatically a leak. |
| M10 Run-step queue | `asyncio.Queue.qsize()` | Current daemon-global queue, refresh 15s; observed sample max | Label “Run-step queue,” secondary to admission wait. Not end-to-end backlog, age, or proof a short queue spike never occurred. |
| M11 Daemon uptime/restarts | Registry monotonic age since initialization; proposed explicit daemon epoch/start metadata; legacy inferred uptime decreases | Current process age; history restart markers with time/uncertainty | “Since this daemon start.” New explicit epochs preferred. Legacy decrease is an inferred restart boundary, not precise restart count/time; gaps can hide multiple restarts. Never draw a continuous series across reset. |
| M12 Periodic loop tick | Registry loop completion time, configured interval and last iteration elapsed duration | Per loop, daemon-global; live and sampled history | Proposed late threshold age >max(3×interval, 2×last_duration + interval, 45s), interval >0 only. Show actual age/threshold and “Late tick,” not root cause. Missing/never-started loop distinct; awaited duration is not event-loop blocking time. Engineering must inventory expected active loops. |
| M13 Last run-step duration | Queue worker monotonic elapsed run-step time, including preparation/session awaits and finalization; completion timestamp | Last completed step, not a fixed-time percentile; daemon-global shared last observation | Separate from periodic loops. Label “Last completed run-step duration”; old completion may mean idle or a long running step. Interval zero has no missed-tick alert. Not per-task/session duration unless separately recorded. |
| M14 HTTP samples / p50 / p95 / max | Registry per-route and `__all__` rings; linear-interpolated quantile of retained latency seconds | Last ≤1,024 samples **per row**, since registry start/reset, variable elapsed span; daemon-global; snapshot freshness | “Retained latency samples (last ≤1,024)” and “p95 of retained samples.” Sample span unknown until timestamped. Includes polling; route samples overlap aggregate. Not requests this interval, throughput, error rate, or p95 of 24h/7d. Zero samples => null percentiles. |
| M15 Backend capability | Supervisor cached backend probe, name, probe time, health and capability levels | Current daemon-wide selected backend; expose probe age independently of fetch time | Guaranteed / best effort / unavailable as reported, never infer from OS. Backend healthy does not certify workload success. Missing probe is unknown, not guaranteed. |
| M16 Cleanup/residue | Supervisor residue gate/reason, survivor count; receipt cleanup status/quiescence and separate cleanup error | Current gate plus selected event-window known cleanup outcomes; retained-receipt fallback must name its own window | Cleanup problems never overwrite primary failure. A terminal task, missing process or successful callback is not a positive cleanup proof. Unknown remains unknown; navigation only, no cleanup action. |
| M17 Retained receipt breakdown | `HostSessionStore.window_size`, `published_total`, by-terminal/by-cleanup/by-kind counts | Explicit “Recent ≤64 receipts in this daemon process,” not selected 24h/7d. Refresh 15s | Deque aggregates must sum to window_size; published_total can exceed it. Keep fallback outside time-window event charts unless occurrence timestamps/identity exist. No per-attempt navigation invented from array position. |
| M18 Resource peaks (diagnostic only) | Receipt memory/process peaks and CPU total with `kernel`, `sampled`, `unavailable` provenance | Per receipt or explicitly retained set; no new primary charts in v1 | Kernel and sampled aggregates never blended; sampled peak may miss inter-sample excursions. CPU total is cumulative seconds, not instantaneous CPU %. Unavailable remains null. |

### Attempt accounting and reconciliation — WITHDRAWN seq58 (historical)

The required feature is failure visibility, including failures with no terminal receipt. Founder seq32 selected attempt recording; failure-only recording is not the release contract. Existing receipt memory cannot provide complete identity/stage coverage. Do not create a second task/session authority in a metrics store.

1. **Unit and seam:** one actual native launch attempt with stable org/producer invocation identity, daemon epoch, attempt ID/ordinal, occurrence timestamps, positive start evidence (known true/known false/unknown), disposition/reason and canonical source links. Cover task/thread/dream/wake/schedule. Record eligibility once immediately before actual backend preparation, after producer admission/preflight. Queue entries and reserved session IDs are not attempts. Pre-seam policy/Pause/integrity/admission refusals remain separately visible, without inventing an attempted launch.
2. **Forward-only lifecycle recording:** Engineering proposes a new append-only audit action at the shared supervisor seam: attempted/eligible, then positively started or known pre-start failure. Existing fixed-shape native-boundary and producer lifecycle actions keep their meanings. A DB sink, scope mapping, fields, bounded read design and launch-path review remain Engineering design dependencies. Reuse existing audit retention/access; no migration is authorized by this document. Recording begins at rollout; never reconstruct absent events from notes or the receipt ring.
3. **Reconciliation, not a percentage:** at pinned cutoff T, reconcile recorded attempts → positive start or pre-start failure → post-start outcome → optional receipt. Show recorded attempts, known failed launches, failures after starting, intentional refusal/cancellation and unresolved/missing/duplicate/unattributed evidence separately. Attempts with no recorded outcome remain unresolved, never implicit success. Post-start failure never becomes a failed launch. Exact counts reconcile to the covered source population, with known failures placed by outcome occurrence time in [T−W,T). Details show attempt/start times and links for cross-window joins; an unresolved carry-over remains visible with its original time. No denominator calculation or rate eligibility/unlock is a release requirement.
4. **Retries and uncertainty:** a genuine new preparation/relaunch gets a new attempt ID linked to its original invocation, including a supervisor re-admission that actually crosses the seam again. Callback recovery, duplicate delivery and retry requests alone are not new attempts. Keep pre/post-start cancellation distinct. Ambiguous stage, unsupported producer, missing join, failed write and missing publication reduce stated coverage; never infer a root cause or assign a record by timestamp proximity.
5. **Receipts and durability:** receipts are optional evidence, not the accounting source. Preserve primary outcome separately from cleanup and publication status. An unmatched receipt remains unattributed; missing receipt does not erase a known failure. Covered event counts must survive >64 receipts and projection/daemon restart under existing source retention, or explicitly disclose lost continuity. Late events update their source-time bucket once. Source completeness for older intervals remains partial/unknown.
6. **Collection-failure boundary:** recording must not block or change launch outcomes. Engineering must validate failure/skip signals, independent coverage reporting, crash windows and missing first-write behavior. An attempt record helps expose missing outcomes but cannot prove perfect producer coverage or that no first attempt write was lost. Zero means no known failures within explicitly stated coverage, not universal success. No historical backfill, automatic rate, remediation or retention expansion follows.

### Task state projection

The task breakdown is exclusive and reconciles to the included nonterminal record total at a pinned cutoff, with scope and excluded terminal rows stated. Use authoritative task type/ownership/control/wait markers; never `TASK-SEQ` name heuristics. Proposed classification precedence: internal carrier; otherwise positive current execution; otherwise parked parent with outstanding owned dependencies; otherwise explicit human wait; otherwise explicit dependency/job/provider/admission wait; otherwise eligible queued; otherwise unknown. If authoritative states conflict, use unknown with conflicting-source disclosure rather than forcing precedence. Preserve secondary wait reasons and existing lifecycle status in details. Parent and child are distinct records, but never summed and labelled independent running work. Liveness/last receipt alone does not measure substantive progress.

## Collection, aggregation and bounded cost

### Event accounting versus gauges

- Launch/refusal/start/terminal/retry/receipt publication are **events**. Count each identified event once in its time bucket; maintain source completeness and reason distributions. A failure that begins and ends between minute samples must still be counted if the lifecycle source covered it. No “zero failures” claim from gauges or a missing event collector.
- Admission demand, job/task state, session counts and queue depth are **gauges**. Proposed sampling remains approximately 60s, with live reads at 15s. Each historical bucket retains first/last timestamps and values, min, max, sample count, slot coverage and gaps; expose the **maximum observed sample**, not an asserted continuous maximum. For wait age, preserve observed maximum age and corresponding time/reason. Avoid retaining only averages or the last point, which erase useful pressure peaks.
- Historical HTTP data is a **snapshot of a rolling sample statistic**. If retained, label each point accordingly. Never average snapshot p95s into a window p95 or sum retained ring counts into traffic. Product recommends removing the misleading HTTP p95 history chart and retaining the truthful current table (design7, Founder pending); adding interval histograms/real request counters is deferred.

### History representation

Proposed bounded resolutions are 1h in 1-minute buckets (60), 24h in 5-minute buckets (288), and 7d in 30-minute buckets (336), at most **400 buckets per series** including partial edge buckets. The axis remains the requested time interval even with empty edges. Server cutoff T and requested bounds are returned, not inferred from the first point. Bucket alignment is UTC; the chart uses actual instants and names display timezone.

Show a gauge max envelope plus last observation where useful; first/min/max/last values carry timestamps in inspection details. Event counts are sums of deduplicated events, not sampled maxima. Partial buckets disclose coverage. A missing/invalid slot remains missing inside a nonempty bucket; coarse bucketing must not conceal its span. Do not join a line across a collection gap greater than **180s** or a known restart. Smaller missing slots still contribute to missing coverage and tooltip gaps. Bound detailed gap/restart markers (proposed 200 of each); overflow shows exact total if known plus a “more gaps/restarts” summary and investigation range, never silent truncation or a fake continuous segment. Legacy inferred markers are labelled inferred. Data out of retention or before instrumentation began remains unavailable.

Rolling windows recompute T−W and T on each refresh; both cards and history show independent as-of times. A later response for an old selection must not overwrite the current window. Returning to a hidden tab refreshes first. An optional fixed incident interval must explicitly say it is fixed; a long-open “Last 24h” cannot become a fixed historical interval.

### Cost proposals and storage boundaries

These budgets bound dashboard work and are negotiable only at G2/D3 with measured evidence:

| Surface | Proposed bound and justification | Validation |
| --- | --- | --- |
| History response | ≤1 MiB uncompressed JSON, ≤400 buckets/series, fixed metric/reason vocabularies; no receipt/log bodies | 7d production-shaped fixture plus legacy large-row fixture; measure response bytes and requested coverage. ≤1 MiB is a pragmatic initial transport budget against the reported ~24 MB; validate against required field sizes rather than assume a particular compression ratio. |
| Live dashboard | ≤128 KiB uncompressed; no more than 50 incident summaries per page, bounded source references, explicit cursor / “more results available,” no exact list total | Serialize maximal bounded shapes; large evidence opens only through existing authorized record views. No unbounded per-org/per-ID maps. |
| New gauge snapshot | ≤16 KiB serialized aggregate payload at approximately one/minute (target upper logical payload ≈23 MiB/day before DB/index overhead) | Compare `serialized_bytes` and successful persist cadence; no repeated `receipts.recent`, logs, raw process census or HTTP ring contents in history. Exceeding the cap produces explicit partial/unavailable fields, never dropped required failures disguised as zero. |
| Collection/query work | Proposed p95 collection ≤100ms and history query ≤500ms over 100 warm calls at a documented 30-day, ~43,200-snapshot fixture including representative oversized legacy history rows and event density; one in-flight request per browser dataset | Report venue/CPU/rows/event density/bytes and cold latency separately. Use narrow projection and existing indexed time reads or bounded aggregate design; no full diagnostic serialization each refresh. The legacy path is in the same ≤500ms target; a measured miss is a miss. No automatic first-week waiver. These are test budgets, not production availability promises. |
| Source exhaustion | Explicit bounded response with coverage/truncation and diagnostics; no newest-N masquerading as full-window history | Force scan/byte/deadline exhaustion; required result is partial/unavailable, never a falsely complete value. |

Aggregate dashboard storage is separate from canonical task/session/job/audit/receipt diagnostics. Compact **future dashboard snapshots** while preserving existing records, permissions, retention and diagnostic paths. Do not delete/rewrite old snapshots or source receipts to achieve savings; legacy large rows remain readable through a bounded projection, without fetching all JSON into the browser. Historical raw URL labels remain private and must not be republished as new public identifiers.

Current metrics retention remains 30 days. Other source retention stays unchanged and may limit event lookback independently; disclose the intersection. The in-memory receipt window is not a durable archive to preserve by copying it forever. If enough history cannot be reconstructed without a new event store, Engineering must describe incremental bytes/day, retained fields, access, crash behavior and retention compatibility for D2. The seq32 attempt-record choice supports new forward-only instrumentation in principle; the proposed new audit action must preserve existing action readers and scope semantics. No log archive, retention expansion or change to existing audit meanings is authorized. New optional fields need a compatible format/version strategy; old missing fields remain unknown. Publication/collection failures cannot block workload execution or change lifecycle outcomes.

Evaluate the approximate 75% growth hypothesis using new serialized dashboard bytes/day and bytes/successful snapshot at comparable invocation volume, route mix and cadence; record count/coverage and event-store overhead alongside it. Compare logical growth, DB allocated bytes and WAL separately. No primary acceptance target depends on that percentage; user truthfulness and bounded costs do.

## UI information hierarchy and states

1. **Context strip:** “Daemon · all loaded organizations,” selected rolling window, timezone, transport state, live as-of and historical collection as-of/age. Show partial coverage or a collector warning before charts. No green “Live” health claim.
2. **Work requiring investigation:** failed launches, post-start failures/timeouts, pre-start refusals, unknown outcomes and cleanup/residue obstruction. Show separate counts by kind/reason, selected event window, exclusions/coverage and latest known evidence. No rate line, placeholder or complete-data toggle appears in production. No incident text invents a cause. A known incident remains visible when another source becomes unavailable.
3. **Progress and waiting:** active leases/capacity, admission queue/oldest wait/head reason, task breakdown and job observed/unknown liveness. Present human waits and parked parents as states, not failures. Unknown reason says “Reason unavailable.” Show a source timestamp beside numeric age.
4. **Trends:** time axis over actual requested bounds, observed sample peaks/event counts, gap/restart markers and coverage inspector. Current cards must not be mistaken for values at historical cutoff.
5. **Supporting diagnostics:** loop late ticks, last run-step duration, backend capabilities, retained-receipt window, truthful HTTP sample table and existing diagnostic resource provenance. Progressive detail keeps failures/waits primary.

Every card supports source/window/scope/limitations details without requiring the user to interpret a metric field name. Loading has placeholders, never zero. Empty history says “No stored observations for this interval”; known complete event population with zero events says “No recorded failures in covered interval.” Zero recorded attempts is shown with source coverage; unresolved attempts stay visible. Zero HTTP samples uses its specific state. Stale keeps last known values with age; unavailable/denied offers an authorized retry or canonical navigation. No red failure status is inferred from unavailable data alone. Freshness, coverage and workload condition must be visible in text, not color only.

### Canonical diagnostic navigation

TASK-19748 item9 source inspection confirms task, job, thread, workflow-run and audit pages: `/orgs/:slug/tasks/:task_id`, `/orgs/:slug/jobs/:job_id`, `/orgs/:slug/threads/:thread_id`, `/orgs/:slug/workflows/runs/:runId`, and `/orgs/:slug/audit`. Use a detail page only when that retained owner record exists and its association is proven. Launch-attempt-only evidence can navigate to the audit list using the actual scope key and action. Existing `task_native_launch_boundary` is an example action for existing task refusal rows; do not use it as the new attempt action or invent receipt/audit-detail routes.

**Supported filters:** audit API accepts equality `task_id`, `agent`, `action`, ISO `since`, `limit`, keyset `cursor`, and `include_thread_origin`. Web deep links accept `task_id`, `agent`, `action`, and `since=24h|7d|all`; `class` is client-only. No `until`, `source` or offset filter exists. Show the selected incident times/record IDs in Health details; do not claim the destination is bounded to that exact interval. Any filter extension is separate proposed work, not existing evidence.

**Task-only fallback:** `happyranch preparation-recovery TASK --org ORG --json` is a durable-data read-only GET for an existing task's preparation/native-boundary evidence. It does not cover thread/dream/wake/schedule/job launches and does not diagnose generic backend prepare/spawn failure when no boundary row exists. It can return null cause/identity and missing predicates. Keep it in task-refusal details only, outside the two-navigation-action browser acceptance path. The human-only reconcile write is not a Health action.

**Pagination:** audit keyset paging exists, tasks have a keyset, and jobs need a cursor projection/extension (current jobs route has only a limit); metrics history's row limit is not evidence pagination. Return at most 50 evidence summaries/page with next cursor and “more results available.” Exact list totals are excluded; no COUNT/index migration is implied. This does not relax exact metric-count reconciliation, including the existing jobs count's default-LIMIT-50 defect. If a scan is bounded/incomplete, label the metric partial rather than substitute the page length as a total. No claim of a working investigation link is made until browser/auth QA proves it.

An expired, missing, denied or unattributed source says so and preserves the known count and evidence timestamp. No cross-org switch to the current URL's org, no anonymous access to private receipt/source detail, and no exposure of raw diagnostic bodies, survivor PID identities or probe exceptions on public `/health`. The existing unauthenticated liveness endpoint remains an independent minimal surface. Health offers navigation, not recovery/stop/retry/maintenance buttons.

Implement affected app-owned text in English and Simplified Chinese together under the existing web contract. Keyboard and screen-reader users must reach filters, sources, legends and gap/coverage details. State announcements must not steal focus; locale switching preserves selection/drafts/focus and triggers no extra requests or mutations. Proposed verification viewports are the repository's 390×844 and 1440×900.

## Functional requirements

Stable IDs below are the acceptance anchors. Subsequent revisions retain IDs when meanings are unchanged.

| ID | Priority | Requirement |
| --- | --- | --- |
| HR-F01 | P0 | Display per-source scope, unit, window, as-of, availability and limitations; enforce shared state semantics and daemon-global context. |
| HR-F02 | P0 | Separately render connection, collector freshness/coverage, backend capability and workload condition, without an overall health score. |
| HR-F03 — **WITHDRAWN seq58 (2026-12-03)** | P0 | Count/source-link pre-start failures/refusals and post-start failures with positive stage evidence; unknown stage remains unknown; preserve primary versus cleanup outcome. |
| HR-F04 — **WITHDRAWN seq58 (2026-12-03)** | P0 | Apply eligible-attempt, deduplication, retry/cancellation, time-boundary and no-rate release rules; reconcile unmatched/missing receipts and coverage. |
| HR-F05 | P0 | Expose active/cap, queue, original oldest wait age and observed reason; distinguish admission queue and run-step queue. |
| HR-F06 | P0 | Reconcile exclusive task state counts and job status/liveness evidence with actual org/owner records; preserve unknowns and internal/parked distinctions. |
| HR-F07 | P0 | Provide truthful requested 1h/24h/7d bounds, actual time axis, source-specific coverage, missing/invalid states and restart boundaries. |
| HR-F08 | P1 | Aggregate events and gauges with their distinct contracts; preserve observed gauge peaks/time and count short covered events once; never derive incident absence from sampled gauges. |
| HR-F09 | P1 | Continuously advance rolling windows, refresh on visibility/selection, prevent response races, and keep current versus history timestamps explicit. |
| HR-F10 | P0 | Provide canonical investigation paths with actual org/source identity, timestamps, authorization and missing/expired states; no invented diagnostic route or action authority. |
| HR-F11 | P1 | Correct HTTP sample/percentile labels and run-step duration meaning; show loop late ticks only with valid expected intervals and the stated threshold. |
| HR-F12 | P1 | Persist compact future dashboard aggregates under budgets, preserve diagnostic sources and legacy reading, keep retention/access unchanged, and expose collection/read failures. |
| HR-F13 | P1 | Enforce payload/collection/query/cardinality bounds with explicit exhaustion and partial results; measure comparable workload/storage costs. |
| HR-F14 | P0 | Meet text-state accessibility and bilingual presentation requirements, including denied, empty, stale, partial, missing and unknown states. |

## Traceable acceptance cases

These are release acceptance specifications, **NOT RUN** in TASK-19671 or TASK-19790. Accessibility, contrast, rendered desktop/phone layout, DST behavior, return-to-tab behavior and working investigation links are **NOT RUN**; written rules, prototype claims and source route inspection are not pass evidence. Engineering chooses supported test levels and disposable venues under current repository policy; source/static checks alone do not establish runtime acceptance.

| Case / requirements | Scenario, action and level | Observable pass condition |
| --- | --- | --- |
| AC-H01 · F01/F07/F08/F13 | Seed >500 daily and >5,000 weekly observations across exact 24h/7d windows, a narrow sampled queue peak, first/last edges and one boundary event; query all windows. Projection/API + chart verification. | Axis spans requested bounds, not newest-N rows; observed peak/value/time survives; event at T−W included, event at T excluded; ≤400 buckets/series and payload cap met. No average erases peak. |
| AC-H02 · F03/F04/F08/F10 — **WITHDRAWN seq58 (2026-12-03)** | Controlled failed launch after eligibility but before started boundary, with no receipt; separate controlled producer refusal before eligibility. Disposable lifecycle + UI. | Failure visible after next successful event projection/live refresh; stage/source/task/timestamp inspectable; known failed-launch count increases once; no positive start is invented; refusal stays separate. Matching investigation paths work; no guessed cause. A legacy task with insufficient stage evidence stays unknown. |
| AC-H03 · F03/F04/F10 — **WITHDRAWN seq58 (2026-12-03)** | Controlled start then runtime nonzero/timeout; inject cleanup failure separately. Disposable lifecycle + UI. | Positive start is recorded once, known failed-launch count unchanged; post-start failure/timeout visible; primary reason and cleanup problem retained separately. Task/session/receipt links reconcile or explicitly name missing receipt. |
| AC-H04 · F01/F02/F05/F06 | Fill capacity and queue one controlled eligible request for >two live polls; include a human-waiting task and parked parent. Owner projection + UI. | Active/cap/queue reconcile, original oldest age grows, exact observed wait reason shown; human wait/park remain distinct. Request does not appear as failed launch or executing while waiting. Head reason not generalized to all rows. |
| AC-H05 · F02/F07/F09 | Stop only persistence collection in a disposable venue while live metrics answers, then resume. UI/API. | Connection remains reachable; history age >180s is stale, missing interval visible, prior values retained/caveated; no new measured zero, no failed-work inference, no line through gap. Recovery resumes with gaps intact. |
| AC-H06 · F07/F08 | Include a 45h gap, corrupt/missing rows, mid-bucket gaps and two known epochs; inspect DST/local-time rendering and legacy uptime-decrease evidence. Projection + chart. | Requested axis/timezone correct; gap duration and missing slots shown, no interpolation across >180s gap/restart. Explicit epoch differs from inferred marker. Unknown restarts in gaps never become a precise total. Marker overflow disclosed. |
| AC-H07 · F07/F09 | Keep page open for 25h with a controlled clock, switch windows quickly with reversed response arrival, then hide/show. Hook/browser. | Bounds move on successful scheduled refresh; expired points leave selected window; latest response selection wins; visibility refreshes immediately. All timestamps/cutoffs visible, no frozen “Last 24h.” |
| AC-H08 · F01/F04/F12 — **WITHDRAWN seq58 (2026-12-03)** | Reconcile at pinned cutoff recorded attempts, positive starts/outcomes, pre/post-start cancellation, genuine retries, duplicates, missing first write/start/outcome/publication, unsupported producer, carry-over and restart. Source projection/API. | Stable attempt IDs deduplicate genuine attempts; source counts and distinct affected-task counts reconcile; no-outcome attempts stay unresolved. Missing first-write evidence reduces coverage independently. Explicit forward-only start, source scope/window and exclusions; no reconstructed history. Late events update once. No percentage, rate placeholder, production fixture toggle or automatic unlock in any state. |
| AC-H09 · F01/F06/F14 | Retained old `running` job without current runner evidence, fresh live job, then an aged cached live observation while API refreshes; unsupported/over-limit/failed probes, restart/invalidation and pending/finalizing job if supported; task/internal/carrier/parked/human/queued states, conflict and unknown. Source projection + UI. | Exclusive counts reconcile to source population; internal carrier never labelled executing by name/status alone; unknown jobs never declared alive/dead; conflicting facts remain unknown. Actual observation time/age, observation coverage and method remain distinct from browser freshness. API refresh cannot keep an old observation current-live. At the Engineering-validated age/invalidation boundary it is stale/unknown; missing policy/evidence is unresolved, never a pass. Correct org links; >50 running jobs reconcile beyond the list limit. |
| AC-H10 · F01/F11 | Feed 1,025 HTTP latencies, zero samples, long/idle run step, periodic loop just at and just above lateness boundary. Registry/source fixture + UI. | 1,024 retained samples label; p95 matches linear interpolation of ring, never window p95; null for zero. Polling caveat present. Run step correctly named, no interval-zero alert. Periodic equality not late; above threshold late without a root-cause claim. |
| AC-H11 · F01/F02/F10/F14 | Empty store, covered zero-event interval, zero recorded attempts with unresolved carry-over, unwired supervisor, fallback read error, denied/missing/expired sources, partial fresh source and stale other source. API/UI in both locales. | Distinct text states survive navigation; source failure not coerced to zero; known incident remains visible; no rate-related UI exists; permission checks and public-health redaction unchanged. Keyboard and screen-reader paths work. |
| AC-H12 · F03/F04/F08/F12 | Emit a complete launch/failure between two gauge samples; publish >64 receipts then restart event projection/daemon in disposable venue. | Covered events remain counted once and source-linked despite deque eviction/restart; gauge view labels its sample limit and cannot assert incident absence. Lost continuity explicitly reduces event coverage rather than reporting zero. |
| AC-H13 · F10/F12/F13 | Compare old/new at matched recorded workload, 30-day fixture including oversized legacy rows, maximal cardinality, source-scan timeout/byte exhaustion and legacy raw-path rows. Storage/API. | Bounds measured; no repeated receipt bodies in new dashboard snapshots; source records/access/retention unchanged. Legacy output stays safe/bounded and remains in the ≤500ms history query p95 target. A miss is reported as a failed target; no automatic one-week waiver. A proposed temporary rollout exception needs measured results, affected users/queries, impact, mitigation and separate Founder acceptance before it changes release disposition. Exhaustion disclosed. Logical/day and allocated/WAL bytes separated; growth estimate measured, not guaranteed. |
| AC-H14 · F01/F06/F10/F14 | Use a second loaded org with task/job failures; open Health under first org; navigate sources in en/zh-CN at both viewports, switch locale with focus/selection. Browser + auth API. | Global label/counts correct; actual source-org routing; no org leakage beyond existing authorization; links within two actions. No clipping/unreachable controls, stolen focus, locale-triggered request or mutation. |

Acceptance does not require manufacturing failures in the live daemon. The historical TASK-19620 incident is a diagnostic-reference case: show its retained evidence honestly if still accessible; do not rewrite its cause/stage or promise a receipt that never existed.

## Dependencies, risks and decisions

| Gate / owner | Required decision or evidence | Recommendation / consequence |
| --- | --- | --- |
| G1 · Founder (D1) | Settled at seq28: required counts-first P0+P1 cutline and more-results-available evidence pagination; no rate | Preserve these rulings. Exact metric counts still need source reconciliation. No conditional rate unlock. |
| G2 · Engineering / Product (D2) | Founder chose attempt record at seq32. TASK-19748 source feasibility delivered; implementation design and validation remain | Validate producer seam/identity, start/outcomes, unresolved and failed writes, source coverage/timestamps/joins, exclusive tasks, independent cached job observation, compatible history and real diagnostic navigation. Existing-table audit action is proposed design, not schema authority or runtime proof. |
| G3 · Founder (D3 and design6–8) | Product seq33 recommendations supported by Engineering seq35, pending Founder decision | Budgets below and layout/HTTP/loop choices need final sign-off. Cache cadence/age/invalidation/coverage details remain Engineering validation dependencies; the legacy ≤500ms target is retained. No automatic waiver or silent target tuning. |
| G4 · Founder | Final PRD and proposed build approval together | [Sign-off packet](2026-11-28-health-reliability-signoff.md): ~6 PRs, ≤3 fix rounds each are Engineering proposals only. No build, successor, merge, deploy or external timeline is authorized by this documentation task. |
| G5 · Independent review, applicable QA and Product acceptance | Final-head review/checks and AC-H01–H14 evidence; separately verified source/runtime identity | Seq58: failed launch and post-start failure scenarios WITHDRAWN; capacity wait and stopped collector remain mandatory. Accessibility/contrast/layout/DST/working links are NOT RUN. Static/source evidence does not close them. |
| D4 · Founder reserved maintenance | Whether/when to reclaim existing DB space | Product recommends deferral (seq33), Engineering concurs (seq35). Separate stopped-daemon maintenance, outside this release contract and task. |

Principal risks are incomplete producer accounting, receipt loss at prepare/spawn/publication, ambiguous task states, cost of global org/job reads, and dashboard failure coupled to scheduler failure. Missing data must degrade to partial/unknown; collection errors must remain operationally contained. A source heartbeat must not be promoted into useful-progress proof. Aggregate history reduces repeated data but could destroy diagnostic value if implemented as source deletion; preserve sources and validate AC-H12/H13. Cached probes and sampled peaks cannot establish continuous host safety. An event outage and a quiet workload can look alike without coverage metadata; do not ship an unlabeled zero.

### Engineering caveats and unresolved validation dependencies

- **Oversized legacy history:** the first seven-day view can contain old large snapshots until they age out. This is a performance risk to measure, not a grace period. Retain representative legacy rows in the 30-day workload and the ≤500ms query p95 target (AC-H13). Any temporary rollout exception must name measured latency/bytes/coverage, affected population, user impact, mitigation, bounds/exit criteria and separate Founder acceptance. Until accepted, a miss remains a miss. Do not rewrite/delete history or schedule maintenance to pass it.
- **Cached job liveness:** Engineering seq35 proposes caching the up-to-1s bounded observer to protect collection p95 ≤100ms. This is acceptable as a design approach only if actual observation time/age and per-source coverage remain independently visible. Browser/API refresh cannot refresh cached evidence or retain stale current-live status. Engineering owns and must document/measure cache cadence, maximum trustworthy age, source/method/platform coverage, limits, invalidation/restart, failures and cold/expired behavior before acceptance. Where those facts are not known, preserve unknown and mark the dependency unresolved. D3's 15s/45s browser-source proposal does not invent a liveness policy.

### Proposed rollout and verification sequence (no timeline commitment)

1. Preserve seq28/32 rulings; close remaining D3/design6–8 and final build gates with Founder decisions and Engineering validation design; record exact source revisions and approved measurement definitions. Insufficient instrumentation is an explicit dependency, not accepted implementation evidence.
2. After G4 authorizes work, implement version-compatible projections/readers and event coverage, then truthful Health presentation and future aggregate persistence. Reconcile old/new values at pinned cutoffs without rewriting history or duplicating workload effects. Separate storage-schema approval if needed.
3. Verify AC-H01–H14 in supported disposable venues, plus required static checks and independent documentation/code review under current repository rules. Record actual pass/fail/NOT RUN per case, payload/CPU/query results, event/gauge coverage and exact tested head. Do not infer runtime acceptance from source equality.
4. Seek separate operational rollout authorization with loaded-version parity, observation window/venue, access/retention checks and rollback plan. Observe successful collection and controlled-case diagnostic paths. Rollback must preserve source records and unknowns, disable/revert the projection/UI change through normal deployment, and never repair/delete task/session/DB history to make charts look consistent.

No external alerting, new resource policy, retention change, daemon restart, maintenance or implementation successor is implied by these gates. This bounded task ends with the proposed PRD delivered for review.

## Source map for feasibility review

Original source claims were checked at `30849beb3664bf200fa1f0fc2933ae195bf50aa3`; Engineering feasibility at `780c6e0a61bb971836bdf1949d119c702513293a`; v1.1 freshness reconciliation at `34494bd9cfa7551fb7b3d331f272add661cbf56f` as described in E4. These are inspected source revisions, not a loaded-runtime identity. Relative links navigate this PR copy.

- [HealthPage](../../../web/src/features/health/HealthPage.tsx), [metrics hooks](../../../web/src/hooks/metrics.ts), [metrics API types](../../../web/src/lib/api/metrics.ts), [API type mirror](../../../web/src/lib/api/types.ts), [browser routes](../../../web/src/routes.tsx).
- [Registry](../../../runtime/daemon/metrics.py), [persistence/composer](../../../runtime/daemon/metrics_store.py), [metrics routes](../../../runtime/daemon/routes/metrics.py), [bounded receipt store/composer](../../../runtime/daemon/host_session_store.py).
- [Supervisor/admission/lifecycle](../../../runtime/orchestrator/host_supervisor.py), [receipt and terminal reason types](../../../runtime/platform/session_backend.py), [native launch-refusal evidence](../../../runtime/orchestrator/launch_refusals.py), [preparation recovery reader](../../../runtime/daemon/preparation_recovery.py), [run-step worker](../../../runtime/daemon/queue.py), [job liveness detail route](../../../runtime/daemon/routes/jobs.py), [task records](../../../runtime/infrastructure/db/tasks.py).
- Process: shared KB `product-prd-convention`, `outcome-metric-contract-before-build`, `docs-only-pr-scope-verification`; [repository instructions](../../../AGENTS.md). This is a focused feasibility reading of the prior assessment, not a new technical audit.
