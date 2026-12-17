# Agent Memory — Design

> **THR-438 [Private dream proposals](2026-06-09-nightly-dreaming-design.md#private-owner-review).** An owner can
> review up to five changes per dream with `memory proposals`. Pending
> records live outside indexed notes. Only explicit apply updates a body,
> links a replacement or evicts a retained file. Recheck both exact-byte
> SHA-256 revisions and directive/KB locks before writes. Refuse a proposed
> cycle or ambiguous replacement with 409 and leave it pending. Dream-applied
> mutation audits add dream attribution. Search, ranking, startup digest
> and its budgets are unchanged. A separate line in the owner's ordinary
> task prompt shows the pending count when positive and readable.

> **Current digest ranking (THR-366 change set A, item 2).** This supersedes
> the historical salience ranking below. The digest shares memory search's
> whitespace tokenizer (terms of at least three characters, whole-query fallback
> for short queries) and title/tag/topic/body term scoring: +12 per title term,
> +8 per tag/topic term, +4 per body term capped at +16. After tokenization,
> `_DIGEST_STOP_WORDS` removes a small fixed English function-word set from digest
> queries only. Each rendering group sorts by term score descending, then
> `updated_at` newest first (UTC instants; missing/invalid dates last), then title
> and ID. Zero-match entries fill remaining space by recency. Salience, age decay,
> provenance boosts and lineage boosts do not rank candidates. The existing
> in-scope directive-first full-body lane and pointer fallback remain. Pointer
> and directive headings show provenance without a salience label; stored salience
> and `_index.md` rendering stay unchanged. The character budget (default 1,500),
> org-configured zero-disable behavior and impression payload keys/types stay
> unchanged. `digest_ids` still records actual full-body IDs then pointer IDs in
> rendered order, with unique/disjoint mode lists; no query or text is audited.

> **Task-start activation guidance (THR-091 seq633).** Current canonical guidance
> is `runtime/skills/bundled/start-task/SKILL.md` step 2: before the first
> substantive decision, select/read up to two task-relevant memories and apply
> their relevant constraints. Select zero when none is relevant; apply bodies
> already in context (including full-body directives) without rereading. No
> ritual fetch/search or quota of two; use canonical `happyranch memory get`
> for selected missing bodies and search for relevant missing recall. Required
> task history, referenced-task recall and KB consultation remain. Digest
> intro/nudge wording changes only; ranking, packing, budgets and exact
> render-time exposure accounting remain. Different copy lengths can change
> shown sets. Historical plans/proofs and formal telemetry guards below remain
> unchanged; this cue is not runtime-compliance or collection acceptance evidence.

**Date:** 2026-04-18
**Status:** Approved, ready for implementation plan

> **Extended by THR-032 harness-agnostic memory layer (Phase 1 — additive store generalization).** See `artifacts/TASK-949/2026-06-27-harness-agnostic-memory-layer-design.md`. Phase 1 generalizes `LearningsStore`→`MemoryStore` / `LearningEntry`→`MemoryItem` (with back-compat aliases) and adds four additive frontmatter fields (`provenance`, `scope`, `lifecycle`, `salience`) — non-breaking, no SQL change.
>
> **THR-032 Phase R (thorough rename).** The "learnings" concept is renamed to "memory" across the runtime: dir `learnings/`→`memory/`, CLI `happyranch learning`→`happyranch memory` (one-cycle `learning` deprecation alias), routes `/agents/{name}/learnings/…`→`/memory/…` (hidden legacy forwarders), ids `LRN-NNN`→`MEM-NNN` (permanent `LRN-` resolution shim), audit `log_learning_*`→`log_memory_*` (forward-only; historical rows untouched).
>
> **THR-032 Phase 2 (PUSH memory digest — mechanism A).** The `=== MEMORY-DIGEST (system) ===` block is now injected into every agent spawn prompt by `Orchestrator._build_agent_prompt`. It is salience-ranked, pointer-first, and char-budgeted (org-configurable, default ~1,500). In-scope directive entries (provenance=directive, scope matches digest scope) render as full body before pointer lines; all other entries are pointer-only. Directives that don't fit the budget fall back to pointer lines. This **reverses the "no automatic prompt injection" non-goal below** — ratified by the founder at THR-032 seq 48. The digest is harness-agnostic (one literal string shared by claude/codex/opencode/pi).
>
> **THR-091 WS-B (seq7 founder ratification).** In-scope directive-provenance entries render full-body in the digest (before pointer lines); budget-preserving pointer fallback when full body doesn't fit. Experiential/reflective entries remain pointer-only.
>
> **THR-032 P3a (explicit lifecycle transition API).** The `MemoryStore.set_lifecycle()` method supports manual lifecycle transitions (valid ↔ superseded ↔ evicted) with audit-only reason, promoted-lock enforcement, permanent `LRN-` id resolution, and no hard delete. The `PATCH /memory/entries/{id}/lifecycle` route and `happyranch memory lifecycle` CLI command enable explicit eviction, supersession, and restoration. The audit `log_memory_lifecycle_changed()` row records `from`/`to`/`reason`/`source` per transition. No compaction sweeps, search-ranking changes, or KB federation are included in P3a.
>
> **THR-032 P3b (manual memory compaction).** `MemoryStore.compact(dry_run=True/False)` provides manual soft-eviction sweep with conservative protections: promoted items, directive memories, team/org scoped entries, cross-referenced items (via `related_to`, `supersedes`, or `MEM-NNN`/`LRN-NNN` body tokens), and already-evicted items are all protected. Eligible candidates are stale low-salience entries and superseded entries beyond the grace period. Dry-run writes nothing; apply recomputes under serialized write protection, transitions eligible entries to `lifecycle: evicted`, regenerates the index, and emits one audit row per transition. When a new entry declares `supersedes: MEM-NNN`, the target is automatically marked `superseded` under the same write lock and audited. No hard deletes, no renumbering, no automatic scheduling. Route `POST /memory/entries/compact` and CLI `happyranch memory compact --dry-run|--apply`.

> **THR-366 PR-B (writer salience and reachable retirement).** Add/update accept
> clamped salience; stale-note age uses preserved `authored_at`, so lowering an
> old note's salience does not restart the stale window. A replacement's
> `supersedes` link alone no longer protects a superseded predecessor past grace;
> explicit related/body references still protect it. See [Memory compaction and
> retirement](2026-05-13-per-agent-learnings-structural-upgrade-design.md#memory-compaction-and-retirement-thr-366-pr-b)
> for all six `memory_compaction` defaults, trigger semantics and reversible
> retirement examples. No live configuration or memory is changed by this PR.
>
> **THR-032 P4a (improved memory search ranking).** `MemoryStore.search()` now uses additive multi-term scoring over title, tags/topic, body (capped), provenance, lifecycle penalty (superseded -20), and effective salience contribution. Evicted and superseded entries are excluded by default with explicit `include_evicted`/`include_superseded` flags. Additive hit fields include `source`, `lifecycle`, `provenance`, `salience`, and `updated_at`. Malformed files are skipped without fatal error. Empty query returns no hits (exit 0).
>
> **THR-091 and THR-438 (age at recall).** GET and CLI JSON retain `age_days` from `updated_at` and optional `last_verified_age_days`. [Direct reads](2026-05-13-per-agent-learnings-structural-upgrade-design.md#direct-memory-reads) show status, source and replacement before prose. Edit age uses optional `content_updated_at` stamped on add/update. Otherwise show last change (edit or status change). Earlier `last_verified` is historical.
>
> **[Memory guidance at startup](2026-05-13-per-agent-learnings-structural-upgrade-design.md#6-bootstrap-integration).**
> Save only what you could not find again later. Never save task status or progress.
> Treat a recalled note as a lead to verify against the current source.
>
> **THR-032 P4b (opt-in read-only KB federation).** Memory search supports an explicit `include_kb` / `--include-kb` flag (default false). When enabled, KB search results are merged at read time with source labels (`memory` vs `kb`) and source-specific identifiers. No storage merge, no KB write governance change, no alteration of promotion semantics. KB search failure during federated read returns memory hits with a warning rather than failing the whole query.

> **THR-091 render-time observation (TASK-9559 producer unit).** `MemoryStore.render_memory_digest` returns the same text plus unique/disjoint actual pointer/full-body item IDs; `build_memory_digest` preserves its string/None API. Bootstrap retains that pass and records `memory_telemetry_version=1`, `pointer_ids`, `full_body_ids` on the existing impression, with their union equal to accurate `digest_ids`/`digest_count`. Full-body fit and pointer fallback differ by actual render, not provenance; body/title/header/nudge mentions never become item IDs. Only appended items with string IDs satisfying the existing `ID_RE.fullmatch` contribute identity metadata. Null, missing, nonstring or malformed IDs remain rendered byte-for-byte under the existing permissive parser, but contribute no identity or ID fragments from their representation, title or body. A malformed-only digest still launches normally and emits no impression; valid neighbors retain exact modes/counts. Strict writer validation still rejects malformed caller-supplied metadata before insertion. Old no-metadata writer calls retain exact unversioned payloads; no text is logged or history upgraded. Existing action/task scope and digest-before-search resolution stay unchanged. Report guards remain fail-closed: independent epoch/canary authority, complete launch/expectation census, consistent acquisition, full report and installed health acceptance are still open. See the current corrective guard and maintained feature/orchestrator guides.

## Problem

Agents today have fragmented persistence:

- `learnings.md` — agent-authored insights (unbounded, unstructured).
- `recent_tasks.md` — global log written to *every* workspace (misleading; not per-agent memory).
- `scorecard.md` — rolling performance stats.
- `audit_logs` in SQLite — full history of sessions, completion reports, verdicts.

Raw history exists in the database, but nothing surfaces it back into the next task's prompt. An agent cannot recall what it produced in a prior task, and there is no addressable per-agent work unit — multiple agents share a single `task_id` for the whole orchestration, so the dev_agent cannot point at "the specific thing I did yesterday."

Concrete failure case: the founder asks the Engineering Head to review project status and deliver a report. Next day, they ask the EH "what actions should I take to follow up?" Today the EH has no mechanism to retrieve yesterday's report.

## Goals

1. Every agent-level unit of work is addressable by its own `task_id`.
2. The orchestrator persists the brief *and* the output of every task.
3. Each agent keeps a lightweight per-agent history of the tasks *it* performed.
4. Agents can retrieve the full details of any task on demand via a CLI.
5. The new task flow nudges the agent to consult its history when the brief references prior work.

## Non-goals

- Semantic / vector-based retrieval (defer until enough history accumulates to need it).
- Automatic prompt injection of unrelated past tasks (keeps prompts clean). **[REVERSED by THR-032 Phase 2 — the pointer-first, salience-ranked, budget-capped MEMORY-DIGEST block is now injected into every agent spawn prompt. In-scope directives render full-body (THR-091 WS-B seq7); all other entries are pointer-only. Founder-ratified at THR-032 seq 48.]**
- Cross-agent shared memory (each agent sees only its own history; cross-agent access goes through `opc recall`).
- Rewriting the learnings / scorecard mechanisms — they stay as-is.

## Design

### 1. Artifact storage

Agents producing standalone content (reports, plans, analyses) write files under:

```
<agent_workspace>/artifacts/<task_id>/
```

This directory sits at the top of the workspace. It is **not** inside `repos/` and is not affected by `make-worktree` (worktrees live under `repos/<name>/.claude/worktrees/`).

`CompletionReport` gains one optional field:

```python
artifact_dir: str | None = None  # relative to agent workspace, e.g. "artifacts/TASK-042"
```

Routine tasks (edited 3 files, nothing standalone to archive) leave it `None`.

**Schema change — `task_results`:** add `artifact_dir TEXT NULL`.

### 2. Sub-tasks with parent links

Today, one `task_id` flows through the whole orchestration. When EH delegates to dev_agent, both run under the same id. This conflates the founder's request with agent-level work units.

**New model:** delegation spawns a child task.

- Root task `TASK-042`: `assigned_agent = engineering_head`, `parent_task_id = None`, `brief` = the founder's brief.
- EH's decision loop produces a `delegate` step → orchestrator calls `create_task` with `parent_task_id = TASK-042`, `assigned_agent = dev_agent`, `brief` = EH's prompt to dev_agent. Result: `TASK-043`.
- Dev_agent runs its session under `TASK-043` and writes `artifacts/TASK-043/` if applicable.
- Recursion is natural: if dev_agent's orchestration itself spawns a sub-delegate, that's `TASK-044` with `parent_task_id = TASK-043`.

**Schema change — `tasks`:** add `parent_task_id TEXT NULL`, indexed for parent→children lookup.

**Orchestration state:** the EH decision loop still needs to see sub-task results on its next prompt. `prior_steps` keeps functioning, but each `StepRecord` now references a real persisted sub-task by id; the orchestrator loads the sub-task's `output_summary` and `artifact_dir` from the DB when building the next EH prompt.

**Review verdicts / performance scoring:** unchanged in spirit. When a sub-task completes, the EH's next decision effectively judges it, and `_log_review_verdicts` fires with `reviewed_agent` = the sub-task's `assigned_agent`. The verdict now references the sub-task's id.

### 3. Per-agent task history

Replace the global `recent_tasks.md` with a per-agent `task_history.md`.

- Written only to the workspace of the task's `assigned_agent`.
- Newest entries at the top.
- Capped at ~50 entries; older entries roll off. Nothing is lost — DB keeps everything.

**Entry format:**

```markdown
- **TASK-042** (2026-04-17, approved) — Review Q1 project status and deliver report
  - Outcome: Analyzed 4 team dashboards; delivered Q1 report with 3 risks and 5 actions.
  - Artifact: `artifacts/TASK-042/`
```

Fields:
- **Header line:** `task_id`, completion date, final status, brief (one line, truncated to ~120 chars).
- **Outcome:** one line, truncated to ~160 chars. Source depends on status:
  - `approved` — `CompletionReport.output_summary` (see "Storing EH output" below for the root-task caveat).
  - `escalated` — the `reason` from the escalation audit log entry.
  - `rejected` — the session's failure message if available, else `"Agent session failed"`.
- **Artifact:** present only if `artifact_dir` is set.

**Storing EH output.** The Engineering Head's completion reports carry a JSON payload (`{"action": "done" | "delegate" | "escalate", "summary": "...", ...}`), parsed by `_parse_next_step`. When the root task finishes because EH returned `done`, the orchestrator stores the **parsed `summary` field** as the task's `output_summary` (not the raw JSON), so `task_history.md` and `opc recall` return readable text. Sub-tasks (run by worker agents) write plain summaries already, so no parsing is needed for them.

CLAUDE.md already points at `task_history.md` under "Persistent Files" (rename from `recent_tasks.md`).

### 4. Recall CLI

**Daemon route:** `GET /tasks/{task_id}/recall`

Response shape:

```json
{
  "task_id": "TASK-042",
  "parent_task_id": null,
  "assigned_agent": "engineering_head",
  "brief": "...",
  "status": "approved",
  "created_at": "...",
  "completed_at": "...",
  "output_summary": "...",
  "artifact_dir": "artifacts/TASK-042",
  "children": ["TASK-043"]
}
```

Query parameters:
- `include_artifact=true` — daemon resolves `artifact_dir` against the task's assigned-agent workspace and returns `[{ path, content }]` for each file. Total payload capped at ~200 KB; if exceeded, returns file listing only with a truncation flag.
- `tree=true` — recurse into `children` and return the same structure for each. Combinable with `include_artifact`.

**CLI commands:**

| Command | Behavior |
|---|---|
| `opc recall <task_id>` | One task: brief, outcome, artifact path. |
| `opc recall <task_id> --fetch-artifact` | Inlines artifact file contents. |
| `opc recall <task_id> --tree` | Root + descendants. |
| `opc recall <task_id> --tree --fetch-artifact` | Everything. |

**Permissions:** already covered by the existing `Bash(opc:*)` allow rule (both workspace `settings.json` and `--allowedTools` flag). No changes.

### 5. Start-task skill update

Insert a new step between "Parse parameters" and "Plan and execute":

> **Step 1.5 — Consult memory.**
> 1. Read `task_history.md` in your workspace root. It lists your recent tasks with briefs, outcomes, and artifact paths.
> 2. If the current brief references prior work — phrases like "follow up on", "continue", "the report from last week", a specific date, or an explicit `TASK-xxx` — identify the matching entry and fetch details:
>    ```bash
>    opc recall <task_id> --fetch-artifact
>    ```
> 3. If the brief does not reference prior work, skip this step. Do not pull history speculatively.

Amend "Plan and execute" with the artifact convention:

> If the task produces a standalone document (report, plan, analysis), write its files under `artifacts/<task_id>/` in your workspace root (not in any repo or worktree). Include the relative path in your completion payload as `artifact_dir`.

Update the completion-payload example to show the optional `artifact_dir` field.

## Affected components

| Area | Change |
|---|---|
| `src/models.py` | `CompletionReport.artifact_dir: str \| None`. `TaskRecord.parent_task_id: str \| None`. |
| `src/infrastructure/database.py` | Migrations: `tasks.parent_task_id`, `task_results.artifact_dir`. New queries: `get_children`, `get_recall_payload`. |
| `src/infrastructure/audit_logger.py` | Persist `artifact_dir` in `log_completion_report`. |
| `src/orchestrator/orchestrator.py` | Spawn sub-tasks on delegate. Rewrite `_update_recent_tasks` → per-agent `task_history.md`, called per-task (not globally). Rename file to `task_history.md`. |
| `src/orchestrator/context_builder.py` | Rename persistent file `recent_tasks.md` → `task_history.md`; update CLAUDE.md template. |
| `src/daemon/routes/tasks.py` | Add `GET /tasks/{id}/recall` with `include_artifact` and `tree` params. |
| `src/cli.py` | Add `opc recall <task_id>` with flags. |
| `src/client/client.py` | Add corresponding HTTP method. |
| `protocol/skills/start-task/SKILL.md` | Add Step 1.5; document artifact convention; update payload example. |
| `tests/` | New tests: sub-task creation, recall endpoint, artifact read with cap, per-agent history write, renamed file. |

## Migration notes

- Existing workspaces have `recent_tasks.md`; on next `opc init-agent` (or implicit regeneration in `ensure_workspace_ready`), rename to `task_history.md` if the old file exists and the new file does not. Otherwise leave in place.
- `artifact_dir` defaults to `NULL` in the DB, so existing rows are unaffected.
- `parent_task_id` is `NULL` for all existing tasks — they are treated as root tasks.

## Open questions / deferred

- **Retention:** `task_history.md` rolls off at 50 entries; the DB grows without bound. Acceptable for now; revisit once DB size becomes noticeable.
- **Semantic retrieval:** deferred. When history is large enough that linear scan of `task_history.md` misses relevant tasks, add a vector index keyed by brief+outcome.
- **Cross-agent recall authorization:** `opc recall` today returns any task to any caller. The orchestrator CLI is currently trusted inside the workspace; when tighter isolation is required, add an `--agent` argument and check the caller.
