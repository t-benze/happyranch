# Project Layout

In HappyRanch, a human founder sets policy and handles escalations. Each
org defines its own teams, manager and worker agents, and review rules.
The [sample org](../../examples/orgs/hk-macau-tourism/) illustrates the layout.
Whether a review rule is enforced automatically depends on the workflow.

## Architecture Summary

One Python daemon per daemon home serves the eligible orgs attached to the
active runtime. They share execution capacity. Each has its own tasks, threads
and database. A task can finish before the founder gets an answer because
the reply takes a separate agent turn.

```text
Web browser and happyranch CLI
    | HTTP requests                  ^ responses and SSE
    v                                |
+--- Python daemon (FastAPI / Uvicorn) ----------------------+
| DaemonState                                                |
|   shared TaskQueue and workers -> org by slug              |
|   shared HostSessionSupervisor for agent launches          |
|                                                            |
| OrgState (one per attached org)                            |
|   Orchestrator, SessionTracker, EventBus                   |
|   thread, schedule, wake and dream queues                  |
|   org database connection                                  |
+------------------------------------------------------------+
    | launches                ^ HTTP callbacks     | reads/writes
    +--> Agent executors -----+                    v
    +--> Job processes                       Per-org SQLite
         (stdin, stdout, stderr)             and files
```

The [task workers](../../runtime/daemon/queue.py) run steps inside the daemon.
The [host supervisor](../../runtime/orchestrator/host_supervisor.py) manages
admission and cleanup for external agent sessions across orgs. Executors
run as the daemon's OS user. A job has a separate process and lifecycle.

### From boot to serving

1. [`main`](../../runtime/daemon/__main__.py) takes the exclusive
   [lifetime lock](contracts/runtime-lifecycle.md#daemon-lifetime-lock-thr-357)
   before building state. With no active runtime, `_build_state` selects the
   first registered runtime or provisions a default if the registry is empty.
2. [`DaemonState.from_runtime`](../../runtime/daemon/state.py) calls
   [`OrgState.load`](../../runtime/daemon/org_state.py) to open each org's
   database, validate its configuration and construct its orchestrator.
   `_initialize_runnable_startup` checks for unfinished work. An org that
   fails attachment or recovery can be held while others serve requests.
3. FastAPI's [`_lifespan`](../../runtime/daemon/app.py) connects each
   orchestrator to its thread queue and the event loop **before task workers
   start**. Even a fast task can then post back to its thread. Recovered
   invocations enter the queues before thread workers start.

Port and PID files appear before Uvicorn finishes startup. A successful
[health request](../../runtime/daemon/routes/health.py) shows the daemon
can respond. Individual orgs or sessions can still face
[admission holds](protected-core.md#admission).

### From a founder's message to an answer

Suppose the founder asks a manager, “Which release notes still need a draft?”
In this example the manager dispatches one task to itself. An ordinary
`REPLY` also permits a direct answer or
[several distinct dispatches](contracts/threads-and-naming.md).
Paths here are relative to `/api/v1/orgs/{slug}`.

1. **Receive the question.** The browser's
   [`composeThread`](../../web/src/lib/api/threads.ts) reaches
   [`_compose_thread`](../../runtime/daemon/routes/threads.py). The message
   and the recipient's delivery state commit together. The daemon queues a
   `REPLY`. A [thread worker](../../runtime/daemon/thread_queue.py) calls
   [`run_invocation`](../../runtime/daemon/thread_runner.py).
   [`ThreadPreparation`](../../runtime/orchestrator/thread_move.py)
   claims the unread sequence range for this manager.
2. **Dispatch and acknowledge.** The manager's
   [CLI callbacks](../../cli/commands/threads.py) are separate.
   `POST /threads/{id}/dispatch` verifies the pending token and checks
   that the manager targets itself.
   [`_dispatch_thread_task_uncommitted`](../../runtime/infrastructure/db/tasks.py)
   writes the pending root, invocation binding, `task_dispatched` message and
   `thread_dispatch` audit in one transaction. The route calls
   [`enqueue_task`](../../runtime/daemon/runner.py) after commit.
   The manager uses the still-pending token to acknowledge
   the request with `POST /threads/{id}/reply` (“I’ll check the drafts”).
3. **Run the task.** The shared queue carries the org slug and task ID.
   [`Dispatcher.run_step`](../../runtime/daemon/dispatcher.py) calls that
   org's [`Orchestrator.run_step`](../../runtime/orchestrator/orchestrator.py).
   At admission [`TaskInvocation`](../../runtime/orchestrator/task_pause.py)
   claims the step. The daemon binds the manager's task session before the
   supervisor launches the executor.
4. **Accept a result.** [`report-completion`](../../cli/commands/tasks.py)
   posts to `/tasks/{id}/completion`.
   [`submit_completion`](../../runtime/daemon/routes/tasks.py) checks the
   session and owner.
   [`admit_task_completion_callback`](../../runtime/infrastructure/database.py)
   stores the report in `task_results`. HTTP success acknowledges that report.
5. **Finish the root.** On executor return the orchestrator reads the result
   for this task, agent and session. Here the manager's `done` decision
   leads to [`_complete`](../../runtime/orchestrator/run_step.py).
   The task is now terminal. `_maybe_post_thread_followup` checks the
   stored status and traces the original root. It finds the dispatcher
   by searching the thread's `thread_dispatch` audits for the original
   task ID in the payload. A closed thread or missing dispatch record
   leads to an audited skip.
6. **Publish the answer.** For this open thread,
   [`_append_followup_system_and_reinvoke`](../../runtime/orchestrator/task_thread_posting.py)
   appends a `task_completed` system message, then separately creates a
   [`TASK_FOLLOWUP`](features-and-invariants.md#thread-task-followup) for
   the dispatcher and queues it on the event loop.
   In that turn the manager posts “The import and export notes still need
   drafts” via the same reply route.
   [`reply_conversational`](../../runtime/infrastructure/db/reply_delivery.py)
   commits the message and consumes the token together. The
   [browser](../../web/src/design-system/providers/_real-threads.ts) can now
   read the answer through `GET /threads/{id}/messages`.

### HTTP and live updates

[`create_app`](../../runtime/daemon/app.py) mounts daemon and container
routes such as `/api/v1/health`, `/api/v1/runtime` and `/api/v1/orgs`.
[`resolve_org`](../../runtime/daemon/routes/_org_dep.py) holds the selected
org during a request. Streams reacquire the original org for database reads.

Each org's [`EventBus`](../../runtime/daemon/event_bus.py) has in-memory
subscribers. Server-sent events (SSE) have different replay limits.

| Stream | What a new subscriber can see |
| --- | --- |
| `/tasks/{id}/events` | Task and descendant audits in audit ID order, plus a terminal event when applicable. The live `completion_reported` notification is absent from replay. |
| `/threads/{id}/tail` | Up to 1,000 messages after `since_seq`, then a live subscription. Messages can fall in the gap. Paged message reads recover the transcript. |
| `/jobs/{id}/events` | Live output lines. The route checks stored status on entry, on idle timeouts and on a terminal hint. Earlier output lives in files. |

### Other ways work advances

- **Delegation.** [`try_delegate`](../../runtime/infrastructure/db/tasks.py)
  creates a child and parks the parent before queuing the child. The subtask
  reports back to the [task owner](orchestrator-contracts.md). A chain can
  advance on a required verdict. A fan-out waits for its children to finish.
  The parent needs no executor while waiting.
- **Workflows.** [`route_owned_task`](../../runtime/workflows/recovery.py)
  checks persisted ownership. Eligible [sequential visits](contracts/reusable-workflows.md)
  use `SequentialDispatcher` and skip ordinary decision handling.
  Ambiguous ownership can hold work for reconciliation.
- **Timers.** [Schedules](../../runtime/daemon/schedule_scheduler.py),
  [work-hours wakes](../../runtime/daemon/work_hours_scheduler.py) and
  [dreams](../../runtime/daemon/dream_scheduler.py) have dedicated queues
  and runners sharing the host supervisor. Schedule and wake callbacks can
  create root tasks. Dreams run private reflection sessions.
- **Jobs.** [`submit_job`](../../runtime/daemon/routes/jobs.py) stores
  [`script_text`](../../runtime/infrastructure/db/jobs.py) in SQLite.
  A job can be marked running before the process starts.
  [`run_job`](../../runtime/daemon/jobs_runner.py) sends the script to the
  interpreter on stdin and captures stdout and stderr. A waiting task can
  resume only after **all** listed jobs are terminal, including failures
  and rejections.
  The daemon checks when the task parks, when jobs settle and at startup.
  A `completed` job can have a nonzero exit code.

### What survives a restart

Each org's SQLite database retains tasks, session bindings, results, audit
rows, messages, delivery ranges and jobs. Output files live separately. See
[Runtime Container](#runtime-container) for files and [DB locking](protected-core.md#db-locking)
for shared access. Queues, subscriptions and process handles live in memory.

On [graceful stop](runtime-and-configuration.md#graceful-daemon-stop-thr-357-fix-3)
Uvicorn bounds the request drain. The daemon closes admission, signals jobs,
drains supervised sessions and workers, and checks for outstanding users
before closing databases. Persistent jobs can still be stopped.

At restart, [`_sweep_on_startup`](../../runtime/daemon/__main__.py) handles
tasks and thread invocations. [Job recovery](../../runtime/daemon/job_recovery.py)
continues in the background.

- **Tasks.** Eligible pending tasks can be queued again. Parked parents wait
  for terminal children or jobs. For an ordinary interrupted step, the sweep
  leaves an apparently live process alone. If the process appears gone,
  it can consume a matching task, agent and session result before falling
  back to failure. Pause, workflow and cleanup holds can defer action.
- **Conversations.** [`recover_reply_delivery_state`](../../runtime/infrastructure/db/reply_delivery.py)
  can retain a valid queued `REPLY` or replace an eligible interrupted one
  from the first unacknowledged sequence.
- **Follow-ups.** The sweep fails ordinary pending `BOOTSTRAP` and
  `TASK_FOLLOWUP` invocations with `daemon_restart` **before** collecting
  remaining runnable tokens. The sweep excludes protected invocations.
  Team moves can hold them, and
  [proof that no launch occurred](contracts/runtime-lifecycle.md#queued-thread-drain-1944-slice-4)
  can preserve a deferred turn. A stop between the system message and
  invocation creation leaves no token to recover. **The completed task and
  system message can survive without the answer.** A committed reply remains
  visible.
- **Jobs.** [Retained-job recovery](contracts/jobs-and-cleanup.md#automatic-retained-job-settlement)
  requires [evidence of process death](../../runtime/daemon/job_settlement.py)
  to settle a retained running job as failed. Uncertain rows can stay running.
  Recovery does not replay the script.

## Current behavior and navigation

See the [tech stack](#tech-stack), [source tree](#source-repo) and
[reading map](../../AGENTS.md#read-when-touching) for detailed guides.
Implementation, request models, [OpenAPI](../../tests/contract/openapi.json)
and behavior tests define current behavior. The [specs index](../specs/README.md)
distinguishes current references from dated designs.

[Bundled instructions](../../runtime/skills/bundled/) teach agents to use
implemented workflows. Ordinary agent sessions discover eligible skills.

## Implementation notes

THR-336 cleanup B keeps the authority package exports while retiring the old
template-service re-exports. Current local Final owns its strict check-evidence,
aware-time and GitHub-origin grammar; sequential Final imports that owner.
Old operational models remain only until their remaining legacy consumers retire.

The retained `runtime/workflows/coding_dispatch.py` provider now owns native
terminal observation encoding used by current task invocation, Pause and
sequential visit evidence. It summarizes growing receipt collections and Linux
cleanup observations with explicit counts and canonical SHA-256 digests within
the existing native metadata ceiling. The full receipt stays with the backend
and cleanup recovery; encoding failure supplies no positive workflow proof and
does not prevent native terminal settlement. Its
old Coding dispatcher class and instruction producers are removed; retaining
this provider does not restore old workflow execution.

Org startup retains the native census provider in `coding_builtin.py` for
current sequential registration; the old v1 registration writer and startup
call are removed. Resource capability readers await their last old consumers.


The old Coding start/progression service definitions and standalone cancellation
provider are retired. Shared Coding exceptions, pure history helpers, native terminal
observations and current sequential owners remain in their existing providers. The
central old Coding semantic reader has retired under P21/F01; generic dormant
integrity and current metadata recognition remain.


P21/F01 retire the central old Coding semantic providers after detaching their mounted loader. The unchanged dormant DDL, native validator and metadata/inventory keepers remain beside the generic retained-data reader.


K03/F02 remove the cleared old Coding start, progression and revision-writer modules. `coding_dispatch.py` remains as the current native terminal-observation provider for Pause; `coding_start_history.py` retains the full queued-storage and native completion-audit helpers used by current readers.


K04 removes the unmounted old Coding native replay, progression history and cancellation reconstruction definitions. Current native observations, sequential source recognition and retained-absence helpers keep their original providers.


K05/F03 remove the cleared old Coding cancellation, progression and revision history providers after their last callers. Current sequential native and budget helpers are retained.


K06/F04 retain the complete `QueuedStorage`, completion-audit comparison and typed `encode_row` helpers in their original providers. Old mapping/native/source reconstruction and obsolete scan helpers retire; current retained-absence metadata discrimination and native validation remain.

## S9 shared-reader ownership

Shared bounded acquisition remains in
`runtime/workflows/coding_authority_history.py`; the proposed
`sequential_acquisition.py` naming extraction is deferred. `_ReadBudget` in
`sequential_history.py` extends that retained ledger. `sequential_run_validation.py`
owns selected reads; `workflow_schema_load.py` owns unpublished-load reuse and
pins the original class/method/policy identities. Coding authority and history
stay in their legacy owners. The [current/history source map](contracts/reusable-workflows.md#s9-final-reader-parity-and-naming-deferral)
records the version boundary and unchanged proof limits.

Direct generic consumers outside S9's closed set include
`sequential_initiator.py`, `sequential_builtin.py`, `sequential_views.py`,
`sequential_return.py`, `sequential_business_hold.py`, cancellation/mixed-history
owners and `recovery.py`; infrastructure schema/Database and template consumers
also share the primitives. Completing their migration requires a separately
scoped change with original class/error/policy identities and cumulative charges
preserved. No partial rename, duplicate reader or new compatibility layer is
introduced in S9.

## S5 version boundary

`runtime/workflows/sequential_initiator.py` owns internal @2 wait-set/inbox
history, write-once session delivery snapshots, read-only delivered pages and
result-owned receipt/consumption. `sequential_start.py` owns internal all-or-none
batch preparation/admission and source settlement for all members;
`sequential_return.py` owns member-carrier closure. Complete history and selected
run readers validate those normalized relationships on existing budgets. Session
admission and run_step continuation remain S6a, cancellation S6b. No public @2
mount or schema change is part of S5; historical @1 remains version-selected.

## Legacy document transports removed — THR-336 cleanup B

Legacy template, activation, selected-review-request, handoff and revision
HTTP routes, CLI verbs and browser mirrors are removed, including replay and
history transports. The earlier rollout sections are historical. Current
sequential workflows, ordinary callbacks and original native custody retain
their own contracts. Dormant SQL bytes remain unchanged; cleanup grants no live
migration, launch or settlement authority.


`runtime/platform/process_census.py` remains the census API. Its S1 `_LibProc`,
exceptions and checked thread-local state are re-exported from the single
stdlib-only `runtime/skills/bundled/workspace-cleanup/scripts/darwin_process.py`
leaf. That data source also owns strict Darwin cleanup observations and travels
with installed skill siblings; they never depend on an importable runtime package.
The exact package evidence list includes the leaf; wheel/frozen bundled-tree
inventories already include it. Runtime and installed scripts share one module
identity per interpreter through fixed sibling loading.

## Naming v1 core, API, routing, CLI/prompt and UI source

`runtime/identities/schema.py` owns the org-only naming v1 layout and closed
validation; `registry.py` owns bounded canonical capture, lifecycle reconciliation,
typed classification and the internal CAS rename/audit transaction.
`admission.py` owns installer-only DB structural admission; it calls unchanged
workflow/Pause/move/naming validators without global reference construction.
`scripts/verify_naming_structural_admission.py` and its independent literal
`scripts/fixtures/naming_structural_admission/` assets provide finite synthetic
verification outside retired Python suites, with owned new task scratch only. OrgState and
existing supported caller intervals integrate it. Generic Database/runtime-audit
never install these tables. Naming fixtures and independent literals live under
`tests/helpers/identity_names/`; the finite core selector file is
`tests/integration/test_identity_names_core.py`. CLI/prompt and UI source are now present; combined execution/acceptance remain separate.

`runtime/daemon/routes/identities.py` owns the bounded typed identity read,
resolve and strict operator rename API; `app.py` registers it under the existing
org prefix. Agent list/enrollment routes add current-label metadata without
changing canonical fields. Registry read adapters do not reconcile or install.
`runtime/infrastructure/db/reply_delivery.py` and `reply_exchange.py` are the
actual routing stores. `runtime/reply_delivery.py` is the separate failure-category
helper. The Database facade admits public MESSAGE appends; OrgState wires only
its org-local address provider. The daemon/thread_mentions compatibility alias
is unchanged. `test_identity_names_integrated.py` preserves A11 and adds the four
readable routing scenario bodies. Their finite hosted execution receipts are
attributed separately from the retained unselected historical bodies.

Current routing source resolves names/IDs case-insensitively with the unchanged
@token grammar. Former inputs refuse409 with current_name before thread creation,
stale closure, callback settlement or application attachment finalization. A
lookup grants no reservation; action boundaries revalidate. Actors/proofs remain
ID-only. Current-founder-only messages suppress new broadcast/cohort wakes, retain
full-recipient obligations and enqueue prior catch-up separately. Founder remains
human inbox only. Restart uses durable IDs/ranges/tokens/exchange/deferral rows;
no historical body reclassification or schema addition occurs. Filesystem capture
precedes the RLock and multipart reads precede final no-await admission/write.
Unavailable naming keeps actual ID behavior; non-ID addresses refuse503.

THR293seq34/35 requires twelve readable E2E scenarios. Core/API/routing,
CLI/prompt and UI/type source are present in the combined candidate. The existing
routing bodies and CLI assertions remain reusable E2E material; shipping-page
MSW assertions cover frontend portions of scenarios2/3/4/5/8/10, without daemon/DB
proof. Exact execution results and remaining obligations live in the maker
handoff. Python units/collection/duration are RETIRED under THR-291 seq40 and
general integration is SKIPPED THR243seq42, never PASS. Focused naming E2E requires
a supported disposable GitHub runner or Mac Linux guest with finite commands,
resources, output, deadline and actual cleanup. Independent full review,
behavioral QA, applicable checks, normal publication and guarded merge remain.


[Current contract](../specs/2026-10-09-identity-names-core.md).

**Document revision C1 — Founder THR139seq493/490, ROOT TASK10693.**
The same current Founder owner explicitly returns a fully collected, objected
r1 to the same author with a pinned CAS command. Pending peers survive objections.
POST `/api/v1/orgs/{slug}/workflows/instances/{instance_id}/revisions` takes
`workflow-document-revision-command@1`: operation_key, instance_id, activation_id,
expected_revision=1, predecessor_submission_id/digest, predecessor_round_id and
original authority pin. It returns201 or exact replay200 without another task.
GET `/workflows/revisions/{revision_operation_id}` selects exactly owner-human
bearer or the new-author current session; its closed receipt separates retained
identity/history from current eligibility and exposes no claim/host controls.
The new genuine task owns a new context/intent with admission_kind=revision,
attempt/generation2 and unchanged activation1, owner/binding/authorization/root.
POST `/workflows/revisions/{revision_operation_id}/submissions?session_id=CURRENT`
stages `workflow-author-revision-command@1` with literal2 and artifact_kind=document.
The historical CLI matched these transports; staging required
loopback session proof, without bearer fallback. Browser exposes owner/read only.
Staged G bytes keep permanent NULL legacy result; only the new task's own full
INTEGER callback and successful Boolean-quiescent terminal append the genuine
result link and fresh configured review requests/agent tasks. Review scope,
human/stage commands, receipts, acknowledgement and service join select explicit
@3/r2; old @1/@2 remain literal r1 and byte-compatible. Each current reviewer gets
only its own bounded r1 prior_review. The author gets all closed findings and
only originally addressed inputs. Fresh all-slot approvals yield one service
join; old receipts and tasks never approve r2. Historical r1 is needs_revision
with reason noncurrent_successor after return; current assignment replacement
retains all historical tasks/results/evidence/contributors and receipts.
Layout I changes only the draft admission enum and adds ONE
workflow_document_revision_operations table. F/E/G/H independent readers remain;
H literal r1/unique intent and every old schema/data byte are preserved. A2 fresh
POST `/orgs` creates J + Coding + sequential storage + ownership-2; startup
with an absent DB stays historical. Existing startup/reopen/enable only validates.
The A4 existing-org upgrade provider and evidence publisher are retired through
P09; current readiness stays in `runtime/daemon/workflow_setup_status.py`, while
ordinary startup custody, A1 fences and direct-v2 creation retain their owners.
The explicit H→I workflow migration command is retired under THR-336 cleanup B.
Existing storage is never upgraded on startup/reopen/enable. Even empty I needs a
compatible reader; no old-reader downgrade claim. Native denies the exact new
author POST using independent raw/normalized one-pass candidates before credentials;
shared normalizer/transport/auth/host permissions remain unchanged.
C1 source is delivered; wider recovery/reassignment/owner transfer/r3/direct-submit,
B2 repository resolution and mounted end-user UI remain separate. Code activation
still refuses409 before allocation. All new behavior/assertion/red-green/mutation/
repetition/proof/executable-QA is UNEXECUTED/FOUNDER-WAIVED139429/430; integration
SKIPPED24342; Python units RETIRED. Retained source assertions have not executed.
Source checks establish no behavior or migration safety. Independent full review,
same-head scoped QA, lint/static gates, normal hooks and manager guarded merge
remain. Founder465 public two-template/revision smoke and actual Founder UI
Request changes AND Sign off remain root-owned UNOBSERVED. This current C1
section supersedes historical C1-pending/fresh-H checkpoint descriptions below.


Historical U3a(b/c) document submission/review producers, mounts, CLI verbs and
browser mirrors are removed by THR-336 cleanup B. Their dormant SQL capsules
receive generic storage integrity only. Current sequential documents and native
ownership retain their existing providers; original stored bytes grant no
retired publication, dispatch, callback or replay operation.

## Tech Stack

- Python 3.12+ with `uv`.
- FastAPI daemon in `runtime/daemon/`.
- CLI HTTP client in `cli/`.
- React 18 + TypeScript strict + Tailwind v4 + TanStack Query v5 + React Router v6 in `web/`.
- Pydantic v2 + pydantic-settings.
- SQLite with WAL mode, per org under `<runtime>/orgs/<slug>/happyranch.db`.

- Agent executors: Claude Code, Codex, opencode, and Pi.

## Source Repo

Tracked source is split by product surface:

```text
.
|-- cli/                         # `happyranch` console entrypoint + HTTP client
|   |-- main.py
|   |-- thread_forward.py
|   `-- client/client.py
|-- runtime/                     # Python runtime package shipped by pyproject
|   |-- config.py                # settings and runtime configuration
|   |-- models.py                # shared request and runtime models
|   |-- runtime.py               # runtime container paths and org discovery
|   |-- adapters/                # Claude, Codex, opencode, and Pi adapters
|   |-- daemon/                  # FastAPI app, routes, queue, sessions, runners, compatibility aliases
|   |-- infrastructure/          # SQLite, audit, KB, learnings, threads, artifacts, mention routing
|   |   `-- db/                  # Database facade mixins: task core, dreams (DreamsMixin owns update_dream_kb_candidate; _late_database_now resolves the facade-owned clock), knowledge, jobs, attachments, audit, sessions, workspace cleanup, threads (including the unchanged uncommitted pin helper; facade clock remains late-bound), reply delivery/exchange, schema bootstrap/migrations, org-only stage lookup (stage_lookup.py), authority v1 claims/fences, authority v2 attempts/candidates/finalization, authority v2 continuation/settlement/publication/generation/spend/decision dispatch/zombie consumption, authority policy release/activation/selector/session binding
|   |-- orchestrator/            # task state machine, executors, prompts, teams, workspaces, task-scratch reports
|   |   |-- fanout.py           # fanout state, structural validation and join context rendering
|   |   |-- fanout_dispatch.py  # decision handling, atomic spawn, join readiness and payloads. Re-exported by run_step.py and workflow_continuation.py
|   |   |-- task_prompt_headers.py # read-only roster, revisit/resolution, prior-step/chain and fanout headers; same-object exports through run_step.py
|   |   |-- task_terminal_readers.py # four unchanged verdict/carrier/fingerprint/terminal-report readers; same-object run_step exports; consumers, sentinel, state and patch lookup remain in the facade
|   |   `-- task_thread_posting.py # unchanged append/mint/enqueue tail and audit-payload decoder; same-object run_step exports; followup/escalation callers retain facade-global patch lookup
|   |-- platform/                # process/session backends and platform enforcement
|   |-- portability/             # org portability classification helpers
|   |-- remote_access/           # managed remote-access client and packaging support
|   |-- remote_jobs/             # pure v1 remote-job contracts; no transport/controller yet
|   |-- skills/                  # bundled contracts, managed catalog packages, and skill machinery
|   |   |-- bundled/             # release-owned instructions and supporting assets
|   |   `-- <managed-slug>/      # catalog package when skill.yaml is present
|   `-- tools/                   # runtime tooling
|-- web/                         # React SPA; build output goes to web/dist/
|   |-- src/                     # features, hooks, design-system, host, lib/api, mocks, tests
|   |-- public/                  # static brand assets
|   `-- scripts/                 # web-local build/design-system helpers
|-- app/                         # macOS app and Linux connector/sidecar sources
|-- deploy/remote-access/        # remote-access deployment assets and runbook
|-- labs/tenant_isolation/       # isolated tenant-isolation research harness
|-- packaging/                   # daemon packaging/build entrypoints
|-- scripts/                     # daemon/web helpers, local CI, and migrations
|   |-- migrate_workflow_draft_schema.py # retained org-path helper; no migration command
|   |-- migrate_workflow_submission_schema.py # retained org-path/lifecycle helpers; no migration command
|   `-- migrations/              # forward-only DB/filesystem migration scripts
|-- skills/happyranch/           # founder-facing CLI skill and shell helper
|-- docs/
|   |-- agent-guides/            # on-demand agent/developer reference
|   |-- adr/                     # architecture decision records
|   |-- manual/                  # documentation-site source
|   |-- operations/              # operator runbooks and release checklists
|   |-- product/                 # product notes and PRDs
|   |-- specs/                    # retained current and referenced designs
|   `-- operations/local-ci.md, operations/jenkins-jobs.md # supported development/CI operations
|-- examples/orgs/hk-macau-tourism/  # canonical sample org tree
`-- tests/                       # Python tests; see the forward-only placement rules below
```

`pyproject.toml` packages `runtime` and `cli`; imports in tests and app code should use those packages. Do not treat top-level `src/` as canonical source unless tracked `.py` files are added there and packaging/imports are updated.

The task-scratch report, coverage, and evidence implementations live under
`runtime/orchestrator/`, and the pure thread-mention resolver lives under
`runtime/infrastructure/`. Their former `runtime/daemon/` module paths are
identity aliases retained for import and monkeypatch compatibility.

`runtime/infrastructure/database.py` remains the stable `Database` facade.
Capability-owned methods move incrementally into mixins under
`runtime/infrastructure/db/`; callers continue importing and instantiating the
facade from its original module.


`db/knowledge.py` owns the unchanged 19-line `record_kb_view` writer
and the existing `kb_view_stats` reader in `KnowledgeMixin`. The inherited
`Database.record_kb_view` remains the shipping route and old patch path.
The existing late facade `_now`, shared `_synchronized`, whole facade `_time`,
Database-owned connection/RLock/threshold and lock logger retain their owners.
The KB HTTP caller, KBStore and CLI header/read paths remain in their modules.

`db/threads.py` owns the unchanged 13-line
`_set_thread_status_archived_uncommitted` archive helper in `ThreadsMixin`.
Its inherited `Database` attribute remains the patch/dispatch path. The existing
late `_now` and shared `_synchronized` keep facade clock/time patches visible
and use the same Database-owned RLock and lock logger. The committed setter,
archive transaction, participant reset, audit, HTTP route and transcript owners
remain in their existing modules; this leaf does not move those boundaries.

`db/threads.py` also owns the unchanged 16-line `mark_invocation_declined`
method in `ThreadsMixin`, immediately before `get_pending_invocation`.
The inherited `Database` attribute remains the shipping and old patch path;
the existing late facade clock and shared decorator retain the same connection,
RLock, whole-clock and logger ownership. HTTP validation, modern settlement,
`fail_invocation`, audit, SSE, queue and transcript consumers retain their owners.

`db/tasks.py` owns `TasksMixin`: task core CRUD, query filtering/pagination,
subtree severity, ancestor/revisit walks and recall, including `_SEVERITY_RANK`
and `LineageTooDeep`, plus verified retry lineage, atomic single/fanout child
spawning and retry feedback/admission, ordinary task claim and budget failure,
manager supersession and non-root/thread-origin refusal, transactional chain
advance, revision increments, task-ID allocation and state queries, plus the
completion-recovery ledger claim/publication/launch/expiry lifecycle, accepted
and consumed receipt selection/settlement, receipt-owned parent handoff, and
completion-result readers and projection (`get_task_results`,
`get_agent_task_results`, `get_latest_task_result`,
`get_latest_completion_report`, and `_row_to_completion_report`), plus atomic
task/attachment admission (`insert_task_with_attachments`) and causal
task-followup replacement (`dispatch_task_followup_replacement`), and
cross-domain agent termination cleanup (`terminate_agent_cleanups`). These
writers use the existing shared `_late_database_now` helper as `_now`, resolving
the whole facade clock after import; the shared decorator still resolves the
facade `_time` late and uses the same instance RLock.
`LineageTooDeep`, `VerifiedRetry`,
`InvalidLineage`, `RetryClaim`, `Committed`, `LostClaim`, `SpawnOutcome`,
`PendingRetry` and `_RetryEvidenceRefusal` remain identity-re-exported from
`database.py`. Callback admission, result writers, logger-dependent
escalation remain in the facade. Termination retains dynamic session-reset and
uncommitted-audit helper calls, the single cleanup transaction, and the separate
AuditMixin audit clock. PR #955's
`try_fail_nonroot_manager_supersede` now belongs to `TasksMixin`, unchanged.
The six remaining task keepers are `try_escalate`, `try_escalate_runtime`,
`try_escalate_over_budget`, `insert_task_result`, `_insert_task_result`,
and `admit_task_completion_callback`.
The exact S8a/S8b/S8c/S8d/S8e/S8f/S8g method inventories and remaining collision holds are
recorded in the historical decomposition plan (removed; see Git history).

## Source dependency boundary

The import-boundary rule in `python scripts/check_source_boundaries.py` inspects `*.py` under
`runtime/infrastructure` and `runtime/orchestrator`. It rejects explicit
`import runtime.daemon[.*]`, `from runtime.daemon import names/star`, and
`from runtime.daemon.* import names` at module execution time, including class
bodies and ordinary control flow. There are no allowlist edges or opt-outs.
Top-level `typing` and `TYPE_CHECKING` aliases are recognized syntactically:
true TYPE_CHECKING branches are ignored, their `else` branches are inspected.
Function, async-function and lambda nodes are skipped, matching the historical
rule. This does not resolve relative/dynamic imports or alias dataflow, inspect
callable decorators/defaults/annotations, or prove dynamic dependency isolation.

The same CLI's `AsyncioCalls` rule covers repository Python sources; see the checker for source-tree exclusions and syntactic import-resolution limits.

In the fixed Linux Home sources, HOME001 checks refresh custody arguments,
the release check before supervisor launch and the worker check before UFW.
HOME002 checks whole-rule and per-operand validation with family and chains.
HOME003 checks the private admission context around child dispatch, the
locked identity comparison and the final owner and budget checks before
the lifecycle signal. For IssueInvite it checks the dispatch callback
after reply construction. The signal handler publishes matching caller
loss before waiting for the mutation lock. The worker checks that capture
under the same short lock when committing the attempt after blocking reads.
HOME003 also checks the admission argument for issue and recovery and the
local owner check at issuer lock, pending creation and rename.
HOME004 checks that first publication passes the
creation-verified descriptor to the staging rename and compares it with
the source name after the release check. These syntactic checks recognize
the direct calls and literal worker in the current implementation. They do
not resolve dynamic aliases or prove the validator, custody or timing.

The stdlib-only CLI imports no business modules. `--source-root <root>` selects
an isolated repository-shaped root for validation. Both scan directories must
exist and contain Python source; filesystem/decode/parse failures refuse with
exit 2, forbidden imports return 1 with relative file:line/target and guidance,
and a clean scan returns 0. Directory symlinks refuse rather than silently omit
coverage. `python scripts/validate_source_boundaries.py` is bounded standalone
synthetic CLI validation outside `tests/`, with fail-on-execution source sentinels;
it is neither product testing nor E2E coverage.

`scripts/local_ci.sh boundary-lint` runs `scripts/check_source_boundaries.py`,
`scripts/check_remote_access_policy.py`, `scripts/check_private_operator_endpoints.py`,
`scripts/validate_source_boundaries.py`, and `scripts/validate_private_operator_endpoints.py`;
`all` includes that lane before Web. Unconditional `Source Boundary Lint` in
`.github/workflows/ci.yml` runs those five commands plus the THR-416 admission-cause,
lock/loop and bounded-history checks and their three synthetic companions on every
PR and push to main using Python 3.14, without project dependencies. The three
stability guards are run separately from the unchanged local wrapper; their scope,
registry, justified exceptions and analysis limits are documented in
[Local CI](../operations/local-ci.md#source-boundary-lint).

## Test placement

THR-291 seq40 retires the Python unit tree and its mirror-by-module placement
rule. Existing integration cases keep their original paths and markers, including
those outside `tests/integration/`. Seven explicit canonical platform files remain
in `tests/`; they are an existing platform lane, not a retained contract-unit tier.
`tests/contract/` holds only fixtures with actual Web/native/lab consumers.
Fresh E2E harness/scenario placement is pending the parent implementation; do not
copy or relabel retired unit cases. See [coverage gaps](../operations/python-test-reset.md)
and [Local CI](../operations/local-ci.md). Product packages and assets remain unchanged.

The tracked skill-eligibility fixture lives at
`tests/fixtures/skill_eligibility/config.yaml` and is read by
`tests/test_skill_cutover_completeness.py`. The fixture is not a CLI default:
`happyranch skills catalog validate`, `skills effective`, and
`skills policy explain` load an eligibility policy only when `--policy` is
provided. Deployed org content lives under `<runtime>/orgs/<slug>/org/`, while
the canonical bootstrap example remains `examples/orgs/hk-macau-tourism/`.

## Runtime Container

Daemon home: `~/.happyranch/` contains `auth_token`, `runtimes.yaml`, `daemon.lock`, `daemon.lock.pid`, `daemon.pid`, `daemon.port`, and `config.yaml`. The lifetime lock is persistent; never unlink/replace it. The PID sidecar survives clean stop as a death-probe target, while serving PID/port markers are removed. See [daemon lifecycle](contracts/runtime-lifecycle.md#daemon-lifetime-lock-thr-357).

Machine-wide operations such as executor removal use
[`runtime-audit.db`](../../runtime/daemon/routes/executors.py) in the daemon home.
The [host cleanup spool](../../runtime/infrastructure/host_cleanup_store.py)
also lives there, under `host-cleanup/`. Each org keeps its own audit history.

This map shows selected paths in a runtime. [`RuntimeDir.load`](../../runtime/runtime.py)
accepts only schema version 2. When constructed with a runtime,
[`DaemonState`](../../runtime/daemon/state.py) uses that runtime's root for
`direct_connect_authority.db` and `metrics.db`.

```text
<runtime-dir>/                         # created by `happyranch init <path>`
|-- happyranch.yaml                    # schema_version: 2, type: multi-org-runtime
|-- direct_connect_authority.db        # Direct Connect authority store
|-- metrics.db                         # daemon-global metrics snapshots (THR-066; append-only, ~60s cadence, 30-day retention; route-template labels, format-versioned; physical compaction ONLY via `python -m runtime.daemon --maintenance` startup-only one-shot)
`-- orgs/<slug>/                       # created by `happyranch orgs init <slug> [--from <example>]`
    |-- happyranch.db                  # per-org SQLite
    |-- org/                           # editable org content
    |   |-- teams.yaml                 # team roster
    |   `-- agents/                    # active `<name>.md`; legacy-only `_pending/<name>.md`
    |-- workspaces/<agent>/            # agent.yaml (legacy, THR-095), regular AGENTS.md + raw relative CLAUDE.md -> AGENTS.md, .claude|.agents, repos, memory/, task_history.md
    |-- kb/                            # per-org KB
    |-- threads/                       # THR-NNN.md transcripts on archive
    |-- jobs/                          # JOB-NNN.out and JOB-NNN.err (captured output)
    `-- artifacts/                     # shared file bytes; ownership/expiry/generations in org SQLite
```

Without an example, `org/` starts with just `teams.yaml` and an empty
`agents/` directory. An [example](../../examples/orgs/hk-macau-tourism/org/)
can also include `charter.md` and `escalation-rules.md`. If the optional
`org/config.yaml` is absent, [`load_org_config`](../../runtime/orchestrator/org_config.py)
returns defaults.

`SharedArtifactService` owns shared-file metadata, admission, quota and grants;
`ArtifactStore` owns bytes without policy. See the [Shared Artifacts contract](contracts/shared-artifacts.md)
for persistent-file eligibility, task-output routing and pending B/D daily expiry/notices rollout.

## Root task Pause and Resume (THR-292)

runtime/infrastructure/task_pause_controls.py owns the literal org-only table, closed journal, generation control and read projection. runtime/orchestrator/task_pause.py owns private producer arbitration and durable deferred discovery. Integration stays in existing admission, workflow dispatch, jobs, origin actions and startup/reaper owners. CLI controls live in cli/commands/tasks.py; TS transport in web/src/lib/api/{types,tasks}.ts; schema/route snapshots in tests/contract. The current design is docs/specs/2026-10-10-root-task-pause-resume.md. No generic Database initializer or platform/auth/permission backend is introduced.

## Retired knowledge source owner (S1)

`runtime/knowledge/sources.py` owns non-migrating read-only retained-source
validation, capture and coverage. `runtime/daemon/routes/knowledge.py` is the
HTTP adapter; `cli/commands/knowledge.py` and `web/src/lib/api/knowledge.ts`
mirror it. This owner installs no storage or background operation. See
[the source contract](features-and-invariants.md#retired-knowledge-sources-s1-thr-296).

THR-336 removes the cleared old Coding source-capture, mapping-admission and
settings library providers after their final callers retire. Current sequential
readers keep the native terminal and retained-absence providers.

Old Coding import/role stores and their unused OrgState mounts retire with
their last callers. The v1 resource capability is removed; the current native
census and sequential catalog/settings-chain registration remain unchanged.

Cleared old import/role/settings semantic providers are removed. The retained
Coding inventory remains a frozen five-field class; its three retired model
annotations narrow to None without changing native validation or queued storage.

F07 removes only its cleared old library providers after their caller cuts.
Current sequential storage, generic dormant integrity and native custody stay.

F08 removes only its cleared old library providers after their caller cuts.
Current sequential storage, generic dormant integrity and native custody stay.

F09 removes only its cleared old library providers after their caller cuts.
Current sequential storage, generic dormant integrity and native custody stay.

F10 removes only its cleared old library providers after their caller cuts.
Current sequential storage, generic dormant integrity and native custody stay.

F11 removes only its cleared old library providers after their caller cuts.
Current sequential storage, generic dormant integrity and native custody stay.

F12 removes only its cleared old library providers after their caller cuts.
Current sequential storage, generic dormant integrity and native custody stay.
