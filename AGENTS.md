# Project: HappyRanch - Multi-Agent Org Runtime

HappyRanch is an org-agnostic runtime for operating a multi-agent organization supervised by a single human founder. The repo provides the system kernel; each organization is loaded from `<runtime>/orgs/<slug>/org/`.

This file is loaded at the start of every agent session, so keep it short:
orientation, working rules and pointers only. Put feature contracts in
`docs/agent-guides/` (detailed Founder-approved contracts live in
[`docs/agent-guides/contracts/`](docs/agent-guides/contracts/README.md)), not here.
Add at most a one-line pointer below when a new feature needs one.

`README.md` is for end users. `AGENTS.md` is the canonical repository-wide
instruction file; `CLAUDE.md` is a raw relative compatibility symlink to it, so
edit `AGENTS.md` only. Implementation, behavior tests and the OpenAPI snapshot
own runtime rules. Bundled agent instructions live in `runtime/skills/bundled/`.
`docs/specs/README.md` indexes retained current and referenced designs;
current-source and status conventions live in `docs/agent-guides/contracts/README.md`.

## Read When Touching

| Surface | Read |
| --- | --- |
| End-user commands and configuration reference | `docs/manual/pages/04-reference/00-reference-index.md` |
| Project shape, architecture, runtime container paths | `docs/agent-guides/project-layout.md` |
| Settings, daemon startup, test modes, runtime config | `docs/agent-guides/runtime-and-configuration.md` |
| Admission, host supervision/reaping, cleanup recovery, startup/boot or DB locking | [Protected core and restart QA](docs/agent-guides/protected-core.md) |
| Executor behavior, workspace bootstrap, allow rules | `docs/agent-guides/agent-executors-and-permissions.md` |
| Orchestrator decisions, task state, agent files, teams, chains, failure-recovery, task/subtask terminology | `docs/agent-guides/orchestrator-contracts.md` |
| Web app, OpenAPI pinning, CLI behavior, agent callbacks | `docs/agent-guides/web-and-cli.md` |
| KB, learnings, artifacts, revisit, threads, jobs | `docs/agent-guides/features-and-invariants.md` |
| Task output folder: what to write, size, citing, retention | `docs/agent-guides/task-output-practice.md` |
| Operator runbooks, releases and CI procedures | `docs/operations/README.md` |
| Detailed feature contracts (coding workflow, document workflows, authority policy, team move, threads/naming, cleanup, memory census, remote access, CI) | `docs/agent-guides/contracts/README.md` |

## Architecture essentials

- Packaged Python source is `runtime` and `cli`; `pyproject.toml` builds those packages. Do not treat top-level `src/` as canonical source unless tracked `.py` files and packaging/imports are updated.
- The daemon is FastAPI in `runtime/daemon/`; the CLI is a thin HTTP client in `cli/`; the SPA is in `web/` and builds to `web/dist/`.
- On TERM, Uvicorn allows 5 seconds for open HTTP/SSE requests before cancelling them and entering lifespan shutdown, reserving the existing 30-second job grace within the 60-second stop window. See [graceful daemon stop](docs/agent-guides/runtime-and-configuration.md#graceful-daemon-stop-thr-357-fix-3).
- Daemon startup holds `<daemon_home>/daemon.lock` before state construction/sweeps through process exit; never unlink it. Normal startup retains `daemon.lock.pid` across clean stop for the next boot's positive dead-PID probe when `daemon.pid` is absent. Shell stop and applying legacy migration confirm lock release with a bounded 2s no-follow flock probe even if the PID is missing/stale. Held or ambiguous locks refuse success and preserve evidence; absent/free locks allow stopped homes. Only proven lock exclusion permits the narrow previous-boot thread release, THR-407 seq88 failed thread spawn retirement with three fresh spaced absence checks, task cleanup closure with fresh native proof, and prepared-only repository settlement; unproven transition boots settle nothing. See [daemon lifecycle](docs/agent-guides/contracts/runtime-lifecycle.md#daemon-lifetime-lock-thr-357).
- Runtime containers are schema v2 multi-org trees: `<runtime>/orgs/<slug>/...`. Per-org routes are under `/api/v1/orgs/<slug>/...`; container-level routes are under `/api/v1/runtime` and `/api/v1/orgs`.
- Settings come from `HAPPYRANCH_` env vars, then `~/.happyranch/config.yaml`, then code defaults. There is no `.env` support.
- Agent names are plain strings discovered from `<runtime>/orgs/<slug>/org/agents/*.md`; do not introduce static agent enums.
- Supported platforms are macOS and Linux; others fail closed. Executors run as the same OS user as the daemon, so there is no OS-level isolation. Skills are delivered from a hash-addressed canonical store through validated links under both `.claude/skills` and `.agents/skills`; integrity checks detect and refuse, they never repair automatically. See [executor contracts](docs/agent-guides/contracts/executors-and-platform.md).
- Generic `Database` and the machine-global `runtime-audit.db` stay workflow-free; workflow, coding, naming, Pause and team-move storage are org-owned and installed by `OrgState.load` or explicit operator scripts.

Fresh orgs include [workflow authoring with team-manager creation and Founder controls](docs/agent-guides/contracts/reusable-workflows.md#org-workflow-storage). Existing orgs never upgrade at boot. Migrated orgs support custom starts with explicit launch roles and Founder retirement of custom identities or Coding. Existing runs retain their pins. Only Coding v2/v3 ship. See [withdrawn preset history](docs/agent-guides/contracts/reusable-workflows.md#withdrawn-preset-history).

Founders can Allow or Disable Coding in Settings → Organization → Workflow setup. First admission requires v3, and an eligible existing exact pin retains its saved limits. Optional role-free API cap Save preserves admission. Disable affects only new starts. Each launch requires explicit eligible agents for every role. Original @1 selection stays v2. The @2 discovery and composer paths are read-only. A genuine completion callback admits batches with initiator-owned recovery. Agents own exact-head and merge duties. See [Coding role reports](docs/agent-guides/contracts/coding-workflow.md#coding-v3-role-reports--s8a-staged-registration).

### Load-bearing invariant for shared SQLite

Step and close every shared org statement under `Database._lock`. Use `closing` or `finally` for streaming reads, including on refusal. `Database.execute` returns materialized rows. Read transaction state through `db.in_transaction` or under the lock. Keep borrowed handles and callbacks inside one synchronous lock scope. Restore or clear hooks before unlock and close the connection if restoration fails. The source-only DB001 whitelist requires direct cursor consumption or a scoped `closing` binding in `coherent_read_view()`. See [DB locking](docs/agent-guides/protected-core.md#db-locking).

## Task model rules

- Task-local and manager-handoff `model`/`reasoning_effort`, retry carry and explicit clear: [THR-356 contract](docs/specs/2026-11-13-task-model-reasoning-overrides.md). Shared validation checks built-in model shapes even without effort; [exact-name exceptions](docs/agent-guides/agent-executors-and-permissions.md#per-agent-model-pinning) use optional `builtin_model_aliases` configuration, not a model catalog.

- Persisted sequential-visit ownership precedes ordinary decision/policy behavior, including manager Final; see [lifecycle boundaries](docs/agent-guides/contracts/runtime-lifecycle.md#sequential-original-owner-failure-boundaries-u1-hardening).
- Task owners (`task_type='task'`) produce `decision` blocks; delegated subtask agents (`task_type='subtask'`) produce plain completions. Prose uses "task owner" and "subtask agent" rather than "team manager"/"worker".
- Only root tasks (`parent_task_id is None`) escalate to the founder; non-root tasks fail and hand back to their parent (bounded recovery carries it up).
- Manager supersession creates a successor only for an eligible, still-current root. A still-current non-root manager task that returns `supersede` fails with a `manager supersede refused: non-root task ...` note and wakes its parent; it creates no successor or `manager_supersessions` row.
- Autonomous thread escalation continuation is retired. Genuine human blockers, including exhausted revise-round or retry budgets, stay escalated. Before a manager-owned root escalates, the THR-181 authority hook may continue the same root; see [authority policy contracts](docs/agent-guides/contracts/authority-policy.md).
- Each attachment `storage_key` can be claimed by one task only (at most five refs per list, unique across the whole decision). For a new binary handoff, upload a fresh copy with `happyranch attach-upload --org ORG --as-agent CURRENT_AGENT --file /absolute/source` and use decision attachments. Never use Shared Artifacts to work around ownership; persistent downloadable deliverables follow the [Shared Artifacts contract](docs/agent-guides/contracts/shared-artifacts.md). See [task orchestration contracts](docs/agent-guides/contracts/task-orchestration.md).

## Agent-side rules

Org secrets arrive in new sessions as named environment variables; never print, echo, log or commit their values. See [org secrets](docs/agent-guides/org-secrets.md).

- Perform side effects through the `happyranch` CLI. The baseline allow rule for every agent is `happyranch`.
- Completion and callback payloads must be single-line `happyranch ... --from-file <path>` invocations; shell separators and multiline continuations break permission matching. **The `--from-file` path MUST be absolute** (e.g. `${TMPDIR:-/tmp}/completion.json`), never relative — a relative path resolves against the agent's cwd and can litter stray files under the runtime orgs root.
- Keep task-only evidence, including routine/automatic screenshots, logs, QA evidence and review packets, in `output/<actual-task-id>/`, report that `output_dir`, and retrieve via `happyranch recall`; binary handoff uses a fresh task attachment.
- Agents must not self-authorize with ambient credentials. Source delivery never authorizes live migration, deployment, restart, role assignment, activation or cleanup; those need separate explicit authority.

## Fresh work after failure (Founder THR-291 seq557)

After failure, dispatch a fresh task by default with a complete brief and prior
findings, failures and spent allowances. A new manager task may commission
independent QA of a saved design after a reviewer returned no verdict/output;
the design is the assessment subject, not partial reviewer work. No cross-root
ancestry repair is needed just for a fresh assessment.

Use a linked retry only to continue partial work or account for an attempt that
may still be running. Inspect relevant effects/ownership proportionately to avoid
conflicting execution. Preserve partial edits/PRs/results and existing active
owners; terminal status or missing PID alone proves no cleanup. Fresh independent
work has no universal reconciliation or full-census prerequisite.

Preserve failed histories, genuine uncertainty, authorization, holds and consumed/
remaining attempt/resource budgets across task numbers. Never conceal failures,
replenish exhausted allowances, revive terminal tasks or duplicate execution.
Existing review, QA, hooks and guarded merge remain required. This rule supersedes
contrary operating guidance, not installed native retry predicates: same-parent/
same-agent checks may still refuse a route without a valid link. Report that real
constraint without inventing links, changing history or claiming a fresh-task
bypass. No deploy/restart or live ancestry reconciliation is required by this rule.

## Commands

```bash
scripts/daemon.sh start
scripts/daemon.sh status
scripts/daemon.sh stop --force

scripts/build_web.sh              # default: local UI flag profile
scripts/build_web.sh --production # production UI flag profile
cd web && npm run dev
cd web && npm run build:local     # local UI flag profile; never a release build
happyranch web [--no-open]

scripts/local_ci.sh               # default: lint/static only
scripts/local_ci.sh boundary-lint # source-only lint + synthetic validation
scripts/local_ci.sh web           # Web static CI (colour scan + ESLint + typecheck)
scripts/local_ci.sh integration   # Python integration tests (disposable venue only)
scripts/local_ci.sh help          # List targets and caveats
uv run python tests/helpers/integration_parent.py -- pytest tests/ -v -m integration  # disposable venue only

uv run python scripts/generate_openapi_snapshot.py --check  # default, never writes
uv run python scripts/generate_openapi_snapshot.py --write  # reviewed intentional change only
```

Full guide: `docs/operations/local-ci.md`.

`scripts/local_ci.sh all`, full suites, and pushes whose hooks run such
verification must run as durable jobs whenever they may exceed one minute. Follow
`runtime/skills/bundled/jobs/SKILL.md`: submit with `review_required:false`,
`persistent:true`, block on `waiting_on_job_ids`, and verify the resumed job
receipt (exact command, runtime path/version, exit 0). Short focused tests may run
in-session.

Integration tests spawn a real daemon and fake CLIs and cannot run on the live
Linux daemon host (including through jobs); use a disposable GitHub runner or an
authorized Mac Linux guest. Run them before changes touching daemon lifespan,
`SessionTracker`, callback routes, queue recovery or executor callback behavior.

## Verification status

Web unit tests (Vitest) were retired by founder decision (THR-343); web behavior is covered by Product E2E.

- Merge CI is lint/static only: the required checks at the final PR head and on
  the merged main commit are exactly `Source Boundary Lint` and `Web Lint (Node 24)`.
  Normal hooks stay enabled; never bypass hooks or the guarded worktree.
- Python unit tests are RETIRED (`scripts/local_ci.sh python` exits 2, never PASS).
  General integration is SKIPPED (THR-243 seq42). Product E2E runs daily on main
  (19:00 UTC) or by authorized main-only dispatch; there is no local or PR-branch E2E.
- Static checks and source review never prove behavior. Independent full code
  review, scoped QA and manager guarded merge remain mandatory.

Product E2E native browser JSON, navigation-abort/cleanup and captured failure-artifact contract: [e2e/README.md](e2e/README.md).

Details: [CI and testing contracts](docs/agent-guides/contracts/ci-and-testing.md).

## Engineering delivery gates

- **Coding practice rules (founder THR-386 seq28):** reviewers/QA tag finding categories;
  second repeats become lint/static rules whose errors explain the fix, with bad
  examples removed (no baselining unless justified). Risky lifecycle/restart/retry
  changes include a TLA+ model in the same PR and TLC review evidence, not a CI gate.
  The engineering manager reports monthly on THR-386; cut back if not paying off.
  Full text: [coding practice rules](docs/agent-guides/contracts/coding-practice-rules.md).
- **Code review gate (founder THR-355):** `code_reviewer` returns
  `REQUEST_CHANGES` only for defects with reachable production or invariant
  impact. Paperwork (docs wording, doc parity, test naming or wording, PR-body
  or evidence prose) is a non-blocking NOTE that the manager resolves at merge.
  Docs-only and tiny PRs get one light review pass. A tiny PR changes at most
  100 lines in at most 5 files, none of them executed by the shipped daemon,
  CLI, web app or packaging. No PR, docs-only or tiny, is light if it touches
  daemon routes, schema or migrations, auth, credentials, permissions or access
  checks, cleanup or deletion, load-bearing invariants, CI workflows, hooks or
  required checks, dependency manifests, or bundled skill or protocol text that
  changes an agent's authority or gates. Every full review explicitly checks
  (a) new rules, vetoes, constraints and startup policies against existing live
  data and historical rows, and (b) work, byte and time budgets against
  production-shaped data, with exhaustion that fails safe. HIGH and CRITICAL
  require a reachable production path. Each PR has at most 3 reviewer rounds.
  Each round beyond 3 needs its own fresh recorded manager decision (fix,
  re-scope, override or close) for that round. Merge still needs reviewer
  APPROVE at the exact head, plus QA PASS where the PR's chain class or task
  requires it. Full text: KB `engineering-team-workflow` and the
  `code_reviewer` charter.
- **CI recovery:** For a pinned PR head and failure signature, allow one
  cancel/rerun at most. Then capture SHA, job URL, and log excerpt; classify
  branch-scoped repair vs mainline/environmental block vs diagnosis. Never
  re-dispatch an edit-forbidden CI-only brief unchanged after mainline drift.
  The `jobs` skill defines the full gate and the existing external-job terminal
  verdict still controls completion.
- **Bilingual Web delivery:** Include English and Simplified Chinese for every
  new or changed app-owned string in the same PR. Provide affected-state evidence
  in both locales at 390×844 and 1440×900, including draft, focus, selection and
  original-action preservation with no locale-triggered requests or mutations.
  Untranslated owned copy or unreadable/unreachable Chinese layout requires
  `REQUEST_CHANGES`. Automation checks structure and completeness; reviewers
  assess meaning and usability. Use the PR template and Web guide checklist.
- **Frontend handoff:** Before review/QA, supply acceptance/spec mapping;
  loading, empty, error, and populated-state coverage; auth/permission
  coverage when applicable; screenshot or deterministic-test evidence; and
  changes since prior review. Return incomplete handoffs rather than discovering
  missing proof piecemeal. Reuse the canonical behavioral doc-sweep and
  adversarial evidence checklists. A third fix-forward round requires a
  manager/reviewer structural-diagnosis checkpoint, while actual authority
  boundaries remain controlling.

### Protected core restart QA (THR-416)

The protected core covers scoped admission (session, agent-within-org, org, host),
host supervision/reaping, cleanup recovery, startup/boot and DB locking; see [protected paths and QA evidence](docs/agent-guides/protected-core.md).
Candidates check matching scopes; eligible FIFO skips blocked requests. Host-wide/unattributable causes stay host-scoped; narrowing needs fresh proof the old process is gone, otherwise retain wider coverage. Generation-checked clearing remains; Health/alerts report per-scope blocks.
Startup root accounting distinguishes known held orgs from unknown inventory; known failures keep their org holds, while unaccounted roots/owners and uncertain attachment swaps keep the host capture token.
For any PR touching a listed path, QA starts the PR head on a copy of the founder's live runtime with one unfinished session, records boot time, loaded/held org counts and sanitized held causes, confirms admission opens <= 60 s, records the maximum event-loop gap as an observation, and confirms one thread reply and one task launch succeed on a non-held org.
Use a fresh direct child of `~/.happyranch-qa` on the founder's machine; `/tmp`
and other locations are refused. Delete the owned copy after every run, pass or
fail, once private teardown is proven; record size, absence and filesystem free
space. Unsafe teardown or an explicitly manager-authorized
`--retain-for-diagnosis` hold keeps the path/reason in evidence and reports
FAIL/incomplete. See the protected-core guide for orphan checks and hold disposal.
Never operate on the live runtime.
Runtime copies never leave that machine: no GitHub, CI, artifacts or external uploads.
Record sanitized results in the QA task's `output/<task_id>/` evidence.
This is a QA step, not a required CI check; THR-291 stays lint/static only.
Making it a required check is founder decision D3, not approved.
Adding, moving or renaming a protected-core file updates the page in the same PR.

## Code Conventions

- Type hints on all function signatures.
- `from __future__ import annotations` in every source file.
- Pydantic v2 for structured data.
- Use `StrEnum` for enumerations when an enum is appropriate.
- Follow existing patterns in `runtime/orchestrator/` before adding abstractions.
- Keep changes scoped; avoid unrelated refactors and generated metadata churn.

## Structural maintenance

- Put behavior in its existing domain owner; `database.py`/`Database` stays the
  shared interface, connection and coordination owner. Challenge unrelated
  additions to `run_step.py`, `models.py` and generic utilities. Use the
  [project layout](docs/agent-guides/project-layout.md) to locate responsibilities.
- Preserve standalone `python scripts/check_source_boundaries.py` and its
  local/hosted source-only lane: explicit module-time infrastructure/orchestrator
  imports of `runtime.daemon` are forbidden, with syntactic `TYPE_CHECKING` and
  callable-local exceptions and no allowlist. See the
  [boundary contract](docs/agent-guides/project-layout.md#source-dependency-boundary)
  for relative/dynamic import, alias and callable-metadata limitations. This lint
  does not prove architecture quality; respect the existing frontend
  [feature and layer boundaries](web/ARCHITECTURE.md#layers-strict).
- Every code review answers: is behavior placed with its owner, does the change
  introduce unnecessary coupling or duplicated ownership, and do the source map
  and behavior docs agree with the code? Correct concrete violations before merge.
- Repeated unrelated edits, merge conflicts, dependency cycles or scattered
  feature changes trigger bounded design consideration. Size is a signal, not a
  quota. Extract coherent responsibilities only for concrete maintenance benefit;
  retain compatibility-sensitive code where warranted, including intentionally
  retained bulk decline. E1/E2 remain deferred; do not reopen the decomposition
  program.
- Keep upkeep proportional, with necessary docs in the same PR. Record deferred
  debt with concrete impact and an owner; do not start automatic cleanup campaigns
  or impose tiny-move quotas.

The engineering manager enforces these rules at merge. Success means locating
and changing a responsibility without unrelated edits.

## Web Contract

Every browser-callable daemon route maps to one TS function in `web/src/lib/api/`.

- Python snapshot maintainer: `scripts/generate_openapi_snapshot.py`; data: `tests/contract/openapi.json`.
- TS mirrors: `web/src/lib/api/`; route classification: `tests/contract/route-classification.json`.

All new or changed app-owned headings, actions, dialogs, tooltips, accessible
labels, validation, loading, empty/error states and generated narratives must
ship English (`en`) and Simplified Chinese (`zh-CN`) together in the same PR.
Use typed catalogs, named parameters, explicit plurals and locale-aware helpers.
Pure shared UI receives localized props from its callers. Authored content,
machine identifiers and raw diagnostics remain verbatim. Preserve drafts, focus,
selection, navigation and original actions across locale changes; a locale
change must not trigger a request, mutation or transport restart. See
`docs/agent-guides/web-and-cli.md` for the affected-state review checklist.

**Build-time UI flags (THR-305).** Unfinished web UI is gated by named booleans
in `web/config/features.*.json`: a registry with purpose/owner/removal
condition, complete development and production profiles, and an optional
gitignored `features.local.json`. Read them ONLY from `web/src/config/features.ts`.

- `npm run build`, `scripts/build_web.sh --production` and Mac packaging
  always use the production file, ignoring local/ambient feature overrides.
- `scripts/build_web.sh` defaults to `npm run build:local`. Like `npm run dev`,
  it uses development defaults, then the local override, then an explicit
  `VITE_ENABLE_KB_COMPOSE`.
- The `VITE_ENABLE_KB_COMPOSE` compatibility input (local/test only) is strict
  literal `true`/`false`.
- Values are fixed per startup or build.

`work_hours_ui` (off in production) hides the whole Work Hours UI, and
`kb_compose_ui` (off everywhere) hides KB Compose. Flags are UI visibility only;
they change no daemon, API, CLI, auth or stored data behavior. The resolver lives
inline in `web/vite.config.ts` and uses `resolve.alias` only: never add
`define`, injected env, plugins or config imports for flag resolution. See
`web/ARCHITECTURE.md` § Build-time UI flags.

## Native Impact Evidence

Before editing code, inspect the relevant definitions and affected callers, imports, and configuration consumers using targeted searches. Briefly summarize the expected files and symbols, affected behavior, material risks, and supporting findings in a progress message. Scale the investigation to the change; documentation-only edits need only a scope statement. Summarize findings rather than raw search output; no separate report file is required. If the scope expands, update the summary before making those edits.

Run focused behavior tests for every changed domain. Before committing, run `git diff --check`, `git diff --stat`, and inspect the final diff. Compare it against the latest scope summary and explain any unexpected changes.

Stop and escalate before touching permission-model generation, auth or credentials, schema migrations or overloaded-column semantics, v0/v1 compatibility, or other high-risk or load-bearing work.

## Feature pointers

- **KB publication** shares dream submissions immediately. See [reversible cleanup and legacy import](docs/specs/2026-06-09-nightly-dreaming-design.md#kb-maintenance) and [history and recovery](docs/specs/2026-06-09-nightly-dreaming-design.md#shared-kb-publication).

- **Coding validation (THR-308 seq403):** generic audit scan/watermark removed with accepted detection loss; direct readers and non-audit checks remain. See [coding contract](docs/agent-guides/contracts/coding-workflow.md).

One line per area; read the linked contract before changing it.

- [Coding workflow](docs/agent-guides/contracts/coding-workflow.md) is disabled by default. Settings → Organization controls new-run admission for the selected eligible Coding pin, with original-operation recovery and no role defaults. The former org pages `/workflows/setup` and `/settings/coding` redirect there.
- **Sequential Coding cutover** (atomic v2 fresh-start selection/old-fresh fence; separate Founder admission; offline fresh admission refused): [operator install/backout](docs/operations/sequential-coding-cutover.md)
- **Workflow schema, activation and document review** (F–J; direct schema2 fresh storage; existing-org startup validates without upgrading): [document-workflows.md](docs/agent-guides/contracts/document-workflows.md), [automatic setup](docs/specs/2026-11-14-automatic-workflow-setup.md#a2-fresh-creation-and-definition-only-catalog).
- **Escalation authority policy** (THR-181/229/277/279; THR308 T-0 ordinary callbacks omit attempt/admitted audit/token, retained escalation and lineage admission): [authority-policy.md](docs/agent-guides/contracts/authority-policy.md)
- **Task orchestration** (attachments, retries, root Pause/Resume, creation-time ownership marks): [task-orchestration.md](docs/agent-guides/contracts/task-orchestration.md)
- **Shared files** (persistent downloadable deliverables, metadata, bounded retention, quota and default-ON automatic cleanup with a seven-day safety wait): [shared-artifacts.md](docs/agent-guides/contracts/shared-artifacts.md)
- **Launch, preparation and daemon lifecycle** (repository refresh, preparation recovery, startup safety, proven-lock thread release and task cleanup closure with fresh native proof and existing failure recovery, prepared-only repository settlement, ordinary Pause-unknown crash recovery, shutdown, retained historical native launch audit rows only): [runtime-lifecycle.md](docs/agent-guides/contracts/runtime-lifecycle.md)
- **Teams and org admin**: [teams-and-org-admin.md](docs/agent-guides/contracts/teams-and-org-admin.md)
- **Founder task discussions** (permanent root link, confirmation and receipts) — [thread contract](docs/agent-guides/contracts/threads-and-naming.md#manual-task-discussions-thr-441).
- **Threads, routing and naming** (mention routing is unconditional; no switch exists): [threads-and-naming.md](docs/agent-guides/contracts/threads-and-naming.md)
- **Thread prompt bound (#832 slice 1):** every launch phase preflights the complete prompt, including the executor-added session-lifetime preamble, against `THREAD_PROMPT_MAX_BYTES` (512 KiB UTF-8). The runner may compact or omit discussion cards and omit older optional history. An oversized mandatory delivery range fails `prompt_too_large` before launch, without session save, delivery advance, provider-breaker count or a new automatic retry loop. See the thread contract above.
- **Jobs, disk sweeper and workspace cleanup** (ordinary launch deadline reader and compact assigned-task census): [jobs-and-cleanup.md](docs/agent-guides/contracts/jobs-and-cleanup.md)
- **Executors, skills, capacity**: [executors-and-platform.md](docs/agent-guides/contracts/executors-and-platform.md)
- **Remote access and remote jobs** (daemon stays loopback-only): [remote-access-and-remote-jobs.md](docs/agent-guides/contracts/remote-access-and-remote-jobs.md)
- **Memory census** (THR-091): [memory-census.md](docs/agent-guides/contracts/memory-census.md)
- **Usage, metrics, failure diagnostics** (never delete `metrics.db` or its `-wal`/`-shm`): [observability.md](docs/agent-guides/contracts/observability.md)
- **Founder thread abort** (THR329 seq3/16/22): [runtime guide](docs/agent-guides/runtime-and-configuration.md) and [orchestrator guide](docs/agent-guides/orchestrator-contracts.md) cover original callable return, native settlement and retained uncertainty.

- **Agent lifecycle:** Creation is active immediately; legacy promotion is offline. Founder-only `agents retire` preserves archives and may retire an empty non-routing manager team; manager-session terminate stays worker-only. See [agent lifecycle](docs/agent-guides/orchestrator-contracts.md#agent-lifecycle-creation-and-termination).

- **Org access fencing (A1):** preconstructor org EX/SH, original native child/guardian custody and sorted profile-org order: [automatic setup contract](docs/specs/2026-11-14-automatic-workflow-setup.md#a1-cooperative-org-access-fence).
- **Startup attachment custody:** partial constructor handles, bounded SQLite admission and per-org isolation; existing-org startup performs no workflow upgrade: [lifecycle contract](docs/agent-guides/contracts/runtime-lifecycle.md#a4-startup-attachment-custody).

S6a private continuation checks: `WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --s6a=all` (also 3.14, or `--s6a=CASE`); see [local CI](docs/operations/local-ci.md#s6a-focused-continuation-cases).
