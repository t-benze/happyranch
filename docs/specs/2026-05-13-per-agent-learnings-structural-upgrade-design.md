# Per-Agent Learnings Structural Upgrade — Design Spec

> **THR-438 [Private dream proposals](2026-06-09-nightly-dreaming-design.md#private-owner-review).** An owner can
> review up to five changes per dream with `memory proposals`. Pending
> records live outside indexed notes. Only explicit apply updates a body,
> links a replacement or evicts a retained file. Recheck both exact-byte
> SHA-256 revisions and directive/KB locks before writes. Refuse a proposed
> cycle or ambiguous replacement with 409 and leave it pending. Dream-applied
> mutation audits add dream attribution. Search, ranking, startup digest
> and its budgets are unchanged. A separate line in the owner's ordinary
> task prompt shows the pending count when positive and readable.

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

**Date:** 2026-05-13
**Status:** Draft, pending implementation plan.
**Relates to:** `protocol/05b-agent-runtime.md` §2 (Agent Memory Architecture); `protocol/06-knowledge-base.md`; existing flat `learnings.md` written by `src/daemon/routes/agents.py::append_learning`.

> **Extended by THR-032 harness-agnostic memory layer (Phase 1 — additive store generalization).** See `artifacts/TASK-949/2026-06-27-harness-agnostic-memory-layer-design.md`. Phase 1 generalizes this store (`LearningsStore`→`MemoryStore` / `LearningEntry`→`MemoryItem`, with back-compat aliases) and adds four additive frontmatter fields (`provenance`, `scope`, `lifecycle`, `salience`) on the same reindex/validation/atomic-write machinery — non-breaking, no SQL change. It extends this spec's "no deletion in v1" non-goal into *soft eviction* (`lifecycle: evicted` leaves the index but is retained on disk); the no-vector / no-auto-extraction / agent-authored stances are retained.
>
> **THR-032 Phase R (thorough rename).** This store's surfaces are renamed learnings→memory: dir `learnings/`→`memory/`, CLI `happyranch learning`→`happyranch memory` (one-cycle `learning` deprecation alias), routes `…/learnings/…`→`…/memory/…` (hidden legacy forwarders), ids `LRN-NNN`→`MEM-NNN` (with a permanent `LRN-` resolution shim so old ids resolve forever), audit `log_learning_*`→`log_memory_*` (forward-only; historical rows immutable). The flat legacy `learnings.md` filename and this spec's historical text are deliberately left as-is (append-only history).
>
> **THR-032 Phase 2 (PUSH memory digest — mechanism A).** The `MemoryStore.build_memory_digest()` method produces a salience-ranked, pointer-first, char-budgeted digest; `Orchestrator._build_agent_prompt` injects it as a `=== MEMORY-DIGEST (system) ===` block into every agent spawn prompt (harness-agnostic). In-scope directive entries (provenance=directive, scope matches digest scope) render as full body before pointer lines; all other entries are pointer-only. Directives that don't fit the budget fall back to pointer lines (THR-091 WS-B seq7 founder ratification). The `memory_digest_budget` field (default 1500, org-configurable) controls the budget; 0 disables the digest. Founder-ratified at THR-032 seq 48.
>
> **THR-032 P3a (explicit lifecycle transition API).** The `MemoryStore.set_lifecycle()` method supports manual lifecycle transitions (valid → superseded, valid → evicted, superseded → evicted, evicted → valid, superseded → valid) with audit-only `reason` (never written to frontmatter), promoted-lock enforcement, permanent `LRN-`→`MEM-` id resolution, and no hard delete. The `PATCH /memory/entries/{id}/lifecycle` route and `happyranch memory lifecycle` CLI command enable explicit eviction, supersession, and restoration. The forward-only audit row `memory_lifecycle_changed` records `id`, `from_lifecycle`, `to_lifecycle`, `reason`, and `source` (always `"manual"` in P3a). No compaction sweeps, search-ranking changes, or KB federation are included in P3a.
>
> **THR-032 P3b (manual memory compaction).** `MemoryStore.compact(dry_run=True/False)` performs manual soft-eviction with conservative protections. Eligible candidates: stale low-salience entries and superseded entries beyond grace period. Protected: promoted, directive, team/org-scoped, cross-referenced, and already-evicted items. Dry-run writes nothing; apply recomputes under serialized write protection. When a new entry `supersedes: MEM-NNN`, the target is auto-marked `superseded`. Route `POST /memory/entries/compact` and CLI `happyranch memory compact --dry-run|--apply`. No hard deletes. No automatic scheduling.
>
> **THR-032 P4a (improved memory search ranking).** `MemoryStore.search()` uses multi-term scoring with lifecycle/provenance/salience weighting. Evicted and superseded excluded by default with explicit include flags. Additive hit fields: `source`, `lifecycle`, `provenance`, `salience`, `updated_at`.
>
> **THR-091 and THR-438 (direct reads).** GET and CLI JSON retain `age_days` from `updated_at` and optional `last_verified_age_days`. Plain `memory get` now separates the last content edit from verification and lifecycle changes. See [direct reads](#direct-memory-reads).
>
> **THR-032 P4b (opt-in read-only KB federation).** Memory search supports `include_kb`/`--include-kb` flag (default false). KB hits are merged at read time with source labels without altering KB write governance. KB failure returns memory hits with a warning.
>
> **THR-091 Slice 2 (memory telemetry — activation vs retrieval measurement).** This slice adds measurement-only telemetry (no push/ranking tuning, no aliases, no embeddings). Three additive audit events enable an honest, role-aware same-session decision about activation versus retrieval:
>
> - **`memory_digest_impression`** — emitted once per non-empty digest injected into an agent prompt at the trusted Orchestrator spawn seam. Carries `agent`, `task_id`, `session_id`, `digest_ids` (list of `MEM-NNN`), `digest_count`, and `budget`. Does NOT store digest text, titles, directive/full bodies, prompts, or briefs. Empty/disabled digest → no impression event.
> - **`memory_read` (extended)** — retains existing `task_id=AGENT-<agent>`, `action=memory_read`, `payload={id, slug}` shape unchanged for legacy consumers. Adds optional `session_id` and `source` fields (`digest`, `search`, or `explicit_or_other`). When `session_id` is provided without an explicit `source`, the daemon auto-resolves attribution by querying the session's `memory_digest_impression` and `memory_search` rows. Same-session only: a read receives `digest` only when its ID is in that exact session's impression; `search` only from that exact session's search result IDs. All other cases → `explicit_or_other`. Never cross-credits a prior/other task/session.
> - **`memory_search`** — written after every memory search returns. Stores only returned memory IDs (`memory_ids`), `hit_count`, `kb_hit_count`, and correlation metadata (`agent`, optional `session_id`). NEVER persists raw query text, query tokens/hashes, snippets, titles, bodies, KB body content, or prompt text. KB hits are counted in `kb_hit_count` but excluded from `memory_ids`.
>
> **Session-correlation design (founder-approved seq32):** The `--session-id` flag is passed by the agent CLI as an optional query parameter on `memory get` and `memory search` requests. Before any correlation metadata is attached, the daemon **validates** the session via the server-side `SessionTracker.get_context_by_session()` (four-part provenance: org_slug, task_id, agent_name, session_id). Only a server-side-verified context whose agent matches the route agent qualifies for same-session attribution. Unvalidated, stale, cleared, unknown, or mismatched-agent sessions receive `source=explicit_or_other` with no `task_id`/`session_id` correlation. The validation prevents cross-task cross-credit: a later task submitting an earlier session ID cannot receive `source=digest` for a different task's impression. The validated `task_id` is stored in the `memory_read` and `memory_search` payloads and used by `_resolve_read_source` to filter impressions/searches by task_id. **Browser/TS mirror:** The optional `session_id` query parameter is reflected in `web/src/lib/api/agents.ts` (`getMemory` and `searchMemory` accept optional `sessionId?: string`). The OpenAPI snapshot (`tests/contract/openapi.json`) includes the parameter on both routes.
>
> **Operator CLI report (`happyranch memory report`):** Uses the existing authenticated audit read surface with **cursor pagination** (not fixed first-page caps). Agent roles are fetched from the authoritative `/agents` read surface (not a caller-supplied `--role-map` JSON file). Computes from `memory_digest_impression`, `memory_read`, and `memory_search` rows. Outputs JSON and human-readable form. **Per-session denominators**: digest pull-through uses per-session unique shown/read counts (not globally unioned across sessions). Only correlated read rows (with both `session_id` and `task_id`) are included; legacy/untrusted/unmatched rows are excluded rather than treated as misses. Pre-registers:
> - Observation starts after the first production `memory_digest_impression` row emitted by the deployed revision.
> - Requires 14 complete calendar days AND ≥500 sessions with non-empty correlated digests.
> - Reports `insufficient_sample` if thresholds aren't met.
> - **Activation loss** only if aggregate pointer-level same-session pull-through <10% AND a majority of eligible roles (≥30 correlated sessions) are <10%. Next step: provenance/push tuning only (no aliases/embeddings).
> - **Retrieval loss** (evaluated only when activation is NOT triggered) only if search-sourced reads of IDs absent from that session's digest >25% both aggregate AND in any eligible role with ≥30 such reads. Next step: alias/synonym-tag evaluation first. Embeddings remain founder-gated.
> - Otherwise **no demonstrated problem** — do not tune ranking/push.
> - Contradictory role visibility is preserved: a global remedy is never applied to a role whose evidence contradicts it.
>
> **Hard boundaries preserved:** No SQLite schema migration/column or task_id-semantic change. No authentication/bearer-token/permission-model/Feishu/notification change. No dependency addition. No memory frontmatter write at read time. No digest-budget/pointer/full-body behavior change. No raw search query/body logging. No unrelated refactoring.
>
> **Founder authorization (THR-091 seq32, TASK-4014):** The optional `session_id` query parameter on `memory get` and `memory search` routes is founder-approved. The OpenAPI snapshot and TS/browser client mirror (`web/src/lib/api/agents.ts`) include this parameter.
>
> **Tuple-verified correlation (TASK-4014 fix-forward):** Report computation builds a validated `(agent, task_id, session_id)` tuple map from trusted impressions. Each read row is verified against the impression's agent, task_id, and session_id before being included in pull-through/search-absent denominators. Rows with mismatched agent or task_id are excluded as untrusted. This prevents a malformed/legacy mismatched row from affecting pull-through or search denominators.
>
> **Authoritative role mapping (TASK-4014 fix-forward):** Agent roles are fetched from the authoritative `/agents` read surface. When the surface is unavailable, roles are reported as `unavailable` (not silently fallen back to agent name). Agents absent from the role map are excluded from role-level decisions and reported via `roles_warning`.
>
> **Test seam (TASK-4014 fix-forward):** `compute_memory_telemetry_report` accepts an optional `current_time` parameter (UTC datetime). Tests can freeze time past the 14-day threshold to exercise full decision paths (activation_loss, retrieval_loss, no_demonstrated_problem, contradictory roles) rather than early `insufficient_sample` returns.
>
> **Cross-org session isolation (TASK-4021 fix-forward):** SessionTracker context lookup returns `(org_slug, task_id, agent_name)`. Routes require `ctx_org == slug` (in addition to exact agent name match) before attaching correlation metadata. Sessions registered under a different org are uncorrelated. Verified via route-level cross-org negative tests for both memory read and search.
>
> **Zero eligible roles safety (TASK-4021 fix-forward):** When aggregate pull-through <10% but there are zero eligible roles (roles unavailable or no role with >=30 correlated sessions), the report returns `no_demonstrated_problem` rather than `activation_loss`. The pre-registered rule requires both aggregate <10% AND a true majority of eligible roles <10%; with zero eligible roles the majority condition cannot be met. Do not recommend push tuning without role evidence.

> **THR-091 render-time observation (TASK-9559 producer unit).** `MemoryStore.render_memory_digest` returns the same text plus unique/disjoint actual pointer/full-body item IDs; `build_memory_digest` preserves its string/None API. Bootstrap retains that pass and records `memory_telemetry_version=1`, `pointer_ids`, `full_body_ids` on the existing impression, with their union equal to accurate `digest_ids`/`digest_count`. Full-body fit and pointer fallback differ by actual render, not provenance; body/title/header/nudge mentions never become item IDs. Only appended items with string IDs satisfying the existing `ID_RE.fullmatch` contribute identity metadata. Null, missing, nonstring or malformed IDs remain rendered byte-for-byte under the existing permissive parser, but contribute no identity or ID fragments from their representation, title or body. A malformed-only digest still launches normally and emits no impression; valid neighbors retain exact modes/counts. Strict writer validation still rejects malformed caller-supplied metadata before insertion. Old no-metadata writer calls retain exact unversioned payloads; no text is logged or history upgraded. Existing action/task scope and digest-before-search resolution stay unchanged. Report guards remain fail-closed: independent epoch/canary authority, complete launch/expectation census, consistent acquisition, full report and installed health acceptance are still open. See the current corrective guard and maintained feature/orchestrator guides.

## 1. Goal

Replace the flat append-only `learnings.md` with a per-entry structured store under each agent's workspace. Each learning becomes its own markdown file with YAML frontmatter (stable id, tags, topic, cross-references, optional promotion stamp). A regenerated index file replaces the file body in the agent's bootstrap doc, so the bootstrap stays compact even as the corpus grows.

The agent has *already* invented a memory protocol in flat markdown — numbered cross-references (`per learning #17`), explicit "why" + "how to apply" sections, occasional promotion to KB precedents. This upgrade ratifies that protocol with first-class data structures.

## 2. Non-goals

- **Vector / semantic retrieval.** Substring + tag + topic, same scoring shape as `kb_store.search`. Reconsider only when an agent's corpus crosses ~150 entries or the inlined index breaks the bootstrap budget.
- **Cross-agent learning sharing.** Learnings remain private to the owning workspace. Cross-agent durable knowledge has its own channel (KB precedents/reference). The KB is the cross-agent surface; learnings are not.
- **Auto-extraction from chat or session logs.** Learnings are deliberate, agent-authored retrospectives at session-end. No LLM-driven extraction pass.
- **Auto-update / conflict resolution.** Existing learnings are never mutated by the system. Agents update entries themselves via an explicit CLI call; conflicting rules are handled with `supersedes:`, not by overwriting prior wording.
- **Versioned content history.** v1 update overwrites the file. The SQLite audit row captures "agent X updated LRN-NNN at T from task TASK-Y" but not prior wording. If a learning needs to evolve while preserving the old form, the agent uses `supersedes:` on a new entry (same primitive as KB).
- **Git history requirement.** No assumption that the runtime is git-initialized. Founders may `git init` for their own recovery, but the design does not depend on it.
- **Bulk migration tooling for the framework.** Existing flat `learnings.md` files are migrated by a one-shot agent task per workspace (the agent owns its content best); no top-down migration CLI.
- **Founder editing of agent learnings.** Founders intervene through the KB (promotion stamps via `--as-founder`), not by hand-editing agent workspaces.
- **Deletion in v1.** Only update + supersede. Founder-only delete can be added later if a clear need emerges.

## 3. Storage

### 3.1 Layout

Per-agent, inside the existing workspace:

```
<runtime>/orgs/<slug>/workspaces/<agent_name>/
├── agent.yaml
├── CLAUDE.md (or AGENTS.md)
├── task_history.md
├── learnings/
│   ├── _index.md                                 # regenerated
│   ├── LRN-001-gitnexus-hf-mirror.md
│   ├── LRN-017-founder-gate-override.md
│   ├── LRN-042-cross-team-dispatch-forbidden.md
│   └── ...
├── learnings.legacy.md                           # preserved after migration; not read at session start
└── repos/...
```

The old top-level `learnings.md` is renamed to `learnings.legacy.md` during migration and never re-read by the bootstrap. New writes always go to per-entry files. Legacy file stays on disk so the founder can inspect or delete it manually.

### 3.2 ID + slug rules

- **ID:** `LRN-NNN` where `NNN` is a 3-digit zero-padded counter, **per agent**. Allocation policy mirrors task IDs: `MAX(suffix) + 1` over existing files in the directory (consistent with the recent `next_task_id` fix in `86499ff`). Counter never re-uses retired IDs even after supersede.
- **Slug:** kebab-case ASCII, `^[a-z0-9][a-z0-9-]{0,63}$`, same regex as KB. Agent chooses it.
- **Filename:** `<id>-<slug>.md`. Both the `id` and `slug` frontmatter fields must match the filename components. Filename is canonical identity; ID is the durable handle used in cross-references.
- **Why ID-prefixed:** stable IDs survive slug rename or supersede; the agent's existing cross-reference idiom (`per learning #17`) maps cleanly to `LRN-017`.

### 3.3 Entry shape

Ordinary memory and KB readers project unquoted YAML dates and datetimes
as ISO strings at any depth. `2026-01-02` stays that string and
`2026-01-02T03:04:05Z` becomes `2026-01-02T03:04:05+00:00`.
Offsets and fractional seconds survive. Quotes preserve spelling. Reads leave
the source bytes alone. Time comparisons use UTC for naive times and date-only
midnight.

YAML frontmatter + markdown body, ≤32 KiB body (same cap as KB):

```markdown
---
id: LRN-042
slug: cross-team-dispatch-forbidden
title: Cross-team dispatch forbidden even under founder verbal authorization
topic: workflow-guardrail                # single kebab-case token; drives _index.md grouping
tags: [cross-team, dispatch, founder-authority]
authored_by: engineering_head            # stamped server-side
authored_at: 2026-04-30T15:22:00Z        # stamped server-side
updated_by: engineering_head             # stamped server-side
updated_at: 2026-04-30T15:22:00Z         # stamped server-side
content_updated_at: 2026-04-30T15:22:00Z # optional server stamp on add/update
lifecycle: valid                        # explicit on new writes and restoration
source_task: TASK-235                    # optional; the task that produced the learning
related_to: [LRN-020, LRN-028]           # optional; validated at write time (unknown ID = 400)
supersedes: null                         # optional LRN-NNN of an earlier learning being replaced
promoted_to: null                        # optional KB slug if this learning was promoted to a KB precedent
---

# Cross-team dispatch forbidden even under founder verbal authorization

**Why:** ...

**How to apply:** ...

**Verified at:** TALK-017
```

**Server-owned fields** (`authored_*`, `updated_*`): any value the agent sends is overwritten by the daemon. Author identity is taken from the route's owning agent (path parameter `<agent_name>`), not a separate flag.

**Agent-supplied required fields:** `slug`, `title`, `topic`.
**Agent-supplied optional:** `tags`, `source_task`, `related_to`, `supersedes`.
**Server-only field:** `promoted_to` — written by the `promote` route, never accepted from agent payload.

**`last_verified` (optional):** an ISO-8601 timestamp set by the verification workflow. Omitted from the frontmatter when unset (the key is suppressed in serialization — byte-identical round-trip when `None`). On normal `PUT` update the field is *preserved* (read-modify-write) so a content update never silently clears verification state.

Preserve fractional seconds and offsets in `last_verified` through updates,
lifecycle changes and promotion. When verified, the frontmatter carries the timestamp:
```yaml
last_verified: 2026-07-13T08:00:00Z       # ISO-8601 timestamp of last human verification
```

**Note on `id`:** the agent does NOT supply `id` on `add`. The daemon allocates `LRN-NNN` and stamps it. The agent supplies `id` only on `update` (to identify the target) and `promote`.

#### Direct memory reads

On GET by ID, LRN alias or slug, the daemon emits `body` last. The CLI
shows status, reported task/dream source, inherited attribution, replacement
and dates first. A missing lifecycle remains valid for compatibility consumers
but yields `status: unknown`. Superseded and evicted notes carry a historical
warning. A promoted pointer directs readers to the named KB entry.

Memory frontmatter starts with `---` or a commented opening fence such as
`--- # frontmatter` and ends at the next standalone `---` line. After YAML
merges and overrides, missing or null `tags` and `related_to` mean empty lists.
Edits and migration require lists before timestamp conversion. Native GET,
index and reference scans keep legacy non-date scalars as a single tag or
link, or no items for empty text or an empty map. Historical maps and sets
contribute scalar keys as read-only tags or links. Timestamp keys use ISO
text and other keys retain their scalar spelling. Search and digest still
require list-shaped tags and can surface directives with a scalar link.
Index preview and publication skip rows with non-text topics or tag elements
or incomplete inherited attribution for the index. Their
files and references remain protected. GET rejects scalar timestamps in
collection fields and PUT rejects these historical shapes with HTTP 400.
On add or update, an explicit `supersedes` rejects a null or unknown
predecessor lifecycle before writes and audits. Only a valid predecessor
(including an omitted lifecycle) can transition to superseded.
Lifecycle changes and promotion check the content of an already linked
predecessor without validating it for rewrite, modifying it or auditing it.
Inline dashes in titles, slugs and other YAML values
are data. Later separator lines stay in the body. Edits, retirement,
restoration, promotion and compaction rewrite a matching file in place
under either ID prefix unless an edit explicitly changes the slug. If a
stored slug disagrees with its filename, compaction may create one evicted copy
at the unused stored slug's path. The original retains its reference protection.
A mismatched ID, wrong source file or occupied copy destination prevents
that write and its audit. Audits use the prior lifecycle of the rechecked file.

Follow incoming `supersedes` links within the same store, unifying MEM/LRN
aliases. Each ID on the path, including the requested note's frontmatter ID,
must resolve to its file alone across both prefixes. On conflict, retain the
requested body and report `ambiguous`. Return the single explicitly valid,
unpromoted successor, including through retired intermediates. Return
`none found` for zero candidates or `ambiguous` for competing candidates,
a cycle or an incomplete scan.

Ordinary add/update stamp `content_updated_at` in UTC, even on a metadata
update. Lifecycle changes and promotion preserve the stamp. Without a usable
stamp, label `updated_at` as last change (edit or status change) for every
state. Compare `last_verified` to the edit instant before rounding ages to
days. Earlier verification is historical and missing dates leave coverage
unknown. No backfill or change to the compaction grace clock.

### 3.4 `_index.md`

Machine-generated. Regenerated inside the write lock after every successful `add`/`update`/`promote`. Groups entries by `topic` (topics alphabetized), with entries inside each topic sorted by ID descending (newest first):

```markdown
# Learnings Index: engineering_head

_Generated 2026-05-13T12:00:00Z — 62 entries_

## workflow-guardrail (12)

- `LRN-017` — Founder gate-override pattern (bug-small deploy)  [tags: founder-authority]
- `LRN-020` — Talk-time dispatch hard rule  [tags: talk, dispatch]
- `LRN-028` — `opc revisit` requires interactive TTY  [tags: cli, guardrail]
- `LRN-042` — Cross-team dispatch forbidden  [tags: cross-team, dispatch] ↗ promoted: founder-concern-boundary-eh-edition
- ...

## env-trap (8)
...
```

The index entry shows: ID, title, top tags, and a `↗ promoted: <kb-slug>` indicator when `promoted_to` is set. The body is **not** inlined into the index; the index is the bootstrap-shipped surface, full bodies fetched on demand.

Not a source of truth — deleting `_index.md` is safe; the daemon rebuilds it on next write or on explicit `opc learning reindex`.

### 3.5 Validation rules

| Check | Error code | Condition |
|---|---|---|
| `invalid_id` | 400 | `id` does not match `^LRN-\d{3,}$` |
| `invalid_slug` | 400 | slug violates KB slug regex |
| `missing_frontmatter` | 400 | required field missing or wrong type |
| `entry_too_large` | 400 | body > 32 KiB |
| `unknown_related_id` | 400 | any `related_to` entry not present in this agent's `learnings/` |
| `unknown_supersedes` | 400 | `supersedes` ID not present |
| `id_exists` | 409 | filename for that ID already exists on `add` |
| `id_not_found` | 404 | `update`/`promote` target missing |
| `promoted_locked` | 409 | `update` attempted on an entry with `promoted_to` set (use a new learning that supersedes instead) |
| `kb_slug_missing` | 400 | `promote` payload missing `kb_slug` |
| `kb_slug_not_found` | 404 | `promote` payload references a KB slug that does not exist |

Cross-reference validation is **per-agent only** — `related_to: [LRN-017]` resolves against the same agent's directory. There are no cross-agent learning references in v1.

## 4. CLI surface

All under `opc learning`. Agents use the existing baseline `opc` allow rule — no new permission surface.

```
opc learning list   --org <slug> --agent <name> [--topic T] [--tag T] [--promoted | --not-promoted] [--json]
opc learning get    --org <slug> --agent <name> <id-or-slug>
opc learning search --org <slug> --agent <name> <query> [--limit N] [--json]
opc learning add    --org <slug> --agent <name> --from-file <path>
opc learning update --org <slug> --agent <name> <id> --from-file <path>
opc learning promote --org <slug> --agent <name> <id> --kb-slug <slug>
opc learning reindex --org <slug> --agent <name>
```

`--agent <name>` is required everywhere. Agents pass their own name (matches the existing `opc learning` flag convention). The bootstrap doc instructs agents to call only with their own name; the HTTP layer does not enforce this in v1 (see §5 auth note). Cross-agent reads are not exposed in the bootstrap (use the KB for cross-agent durable knowledge); a future per-agent auth pass would harden the boundary at the route level.

### 4.1 `add` — payload (file-based, multi-line via --from-file)

Quote timestamps and values containing ` #` throughout YAML, including lists.
Use `title: "Fix #123"`. The CLI rejects `title: Fix #123` and plain timestamps
that change spelling, such as `2026-01-02T03:04:05Z`. Plain `2026-01-02` stays text. JSON is also accepted.

```yaml
slug: cross-team-dispatch-forbidden
title: Cross-team dispatch forbidden even under founder verbal authorization
topic: workflow-guardrail
tags: [cross-team, dispatch, founder-authority]
source_task: TASK-235
related_to: [LRN-020, LRN-028]
supersedes: null
body: |
  **Why:** ...
  **How to apply:** ...
  **Verified at:** TALK-017
```

Daemon allocates `LRN-NNN`, stamps `authored_*`/`updated_*`, validates, writes `learnings/LRN-NNN-<slug>.md`, regenerates `_index.md`. Response: `{id: "LRN-042", path: "learnings/LRN-042-cross-team-dispatch-forbidden.md"}`.

### 4.2 `update` — payload

Quote timestamps and values containing ` #` throughout YAML, including lists.
Use `title: "Fix #123"`. The CLI rejects `title: Fix #123` and plain timestamps
that change spelling, such as `2026-01-02T03:04:05Z`. Plain `2026-01-02` stays text. JSON is also accepted.

```yaml
slug: cross-team-dispatch-forbidden
title: Cross-team dispatch forbidden ...
topic: workflow-guardrail
tags: [cross-team, dispatch, founder-authority]
related_to: [LRN-020, LRN-028, LRN-054]
body: |
  ...updated wording...
```

`id` comes from the CLI positional argument, NOT the payload. `authored_*` preserved from existing file; `updated_*` re-stamped. If the slug changes, the file is renamed. Rejected with `promoted_locked` if `promoted_to` is set.

An update preserves omitted `source_task` and `supersedes` fields. It keeps
the stored link even if the predecessor file is missing and does not retire
a restored predecessor again. An explicitly supplied predecessor ID must
resolve. An explicit null clears the corresponding field.

### 4.3 `promote` — payload

```
opc learning promote --org <slug> --agent <name> LRN-042 --kb-slug founder-concern-boundary-eh-edition
```

Daemon: validates the KB slug exists (404 if not), sets `promoted_to: <kb-slug>` on the learning, rewrites the body to a 2-line stub (`See KB precedent: <slug>. Original learning preserved in git history if runtime is git-initialized.`), preserves frontmatter except for the stub-replaced body. Audit row: `learning_promoted`.

This is a one-way operation. There is no `unpromote`. If the founder later deletes the KB precedent, the stub becomes a dangling pointer — surfaced by a `learning_promoted_dangling` row produced by `opc learning reindex` only (not auto-detected on KB delete, to keep the KB code path simple).

### 4.4 `search` — scoring

Identical to `kb_store.search`: title match scores 10, body match scores 5, tag/topic match scores 2. Snippets ~80 chars around the match. Promoted-stub learnings are excluded by default (full KB precedent is what the agent should read instead); pass `--include-promoted` to include them.

## 5. HTTP routes

New endpoints mount under a separate `/entries` sub-namespace to avoid colliding with the legacy single-line endpoint:

Per-org, prefix: `/api/v1/orgs/{slug}/agents/{agent_name}/learnings/entries`:

| Method | Path | Body | Auth |
|---|---|---|---|
| GET | `/` | — | bearer |
| GET | `/{id_or_slug}` | — | bearer |
| POST | `/search` | `{query, limit?}` | bearer |
| POST | `/` | LearningAdd payload | bearer |
| PUT | `/{id}` | LearningUpdate payload | bearer |
| POST | `/{id}/promote` | `{kb_slug}` | bearer |
| POST | `/reindex` | — | bearer |

**Auth note for v1:** the daemon uses a single shared bearer token (`require_token`) with no per-agent identity binding — same model as every other agent route. Agents *cannot* be prevented at the HTTP layer from writing to another agent's learnings; the practical isolation is at the CLI permission layer (the agent's bootstrap doc directs them to call `opc learning ... --agent <self>`, and the `Bash(opc:*)` allow rule constrains the agent's shell surface but does not authenticate identity). This matches the current `append_learning` route's posture. Per-agent identity binding is tracked as a system-wide follow-up that would touch every agent route, not just learnings.

**Pre-migration guard:** every new-format route checks for the `learnings/` directory before doing any work. If it does not exist, the route returns **412 Precondition Failed** with `{error: "workspace_not_migrated", migrate_first: true}`. The route does NOT auto-create the directory; doing so would silently flip the workspace to "migrated" state and brick the bootstrap inlining of any existing flat `learnings.md`. The migration task (§7.1) is the only sanctioned creator of `learnings/` for an existing workspace.

The existing `POST /api/v1/orgs/{slug}/agents/{agent_name}/learnings` (single-line `{text}` append) is **deprecated** but stays mounted for backward compat:

- If the workspace has a `learnings/` directory (post-migration), the legacy endpoint returns 410 Gone with `{migrate_to: "POST /agents/{name}/learnings/entries"}`.
- If the workspace is still pre-migration (no `learnings/` dir), the legacy endpoint continues to append to the flat `learnings.md`.

This lets us land the new code path without breaking unmigrated workspaces; each workspace flips its behavior atomically at migration time. Both endpoints can be removed in a later cleanup pass once every workspace is migrated.

`agent-self` means: the request's bearer token resolves to a session whose agent identity matches the path's `{agent_name}`. The team manager exception on read routes lets managers consult their team members' learnings during decision time — useful future feature, gated behind an explicit team-membership check, NOT used in v1's bootstrap. (Bootstrap still injects only the agent's own index.)

## 6. Bootstrap integration

> **Current bootstrap contract (THR-366 change set A, 2026-11-15).**
> The historical inline-index design below is replaced by a bounded overview in
> the shared workspace prompt renderer. `MEMORY_BOOTSTRAP_MAX_BYTES = 4096`
> limits the whole Persistent Files + Your Memory block in UTF-8 bytes,
> including headings, pointers, commands, separators and the trailing newline.
> The full `memory/_index.md` stays on disk. Current non-evicted store entries
> supply topic names/counts and `provenance: directive` ID/title pointers;
> experiential titles are not inlined. Directive pointers sort by ID/slug and
> take priority over topics sorted by name. Packing preserves complete lines
> and reserves omission notices: `... N more directives; run memory search`
> and `... N more topics; run memory search`. Search/get/add/update/promote
> examples always retain `--org <slug> --agent <you>`, including
> `happyranch memory search --org <slug> --agent <you> "<terms>"`.
> Bodies remain available through `memory get` and the separate task digest.
> Legacy flat `learnings.md` also stays on disk with a pointer rather than an
> unbounded inline copy; its active-task/session `memory --text` append remains.
>
> At workspace bootstrap, `PersistentWorkspaceSetup.ensure` regenerates even a
> present index, repairing stale entry metadata through the existing atomic
> writer and declared bootstrap rollback target. Historical malformed IDs remain
> readable: prompt sorting uses string keys, and index ordering puts them after
> valid numeric IDs without rewriting entry files. THR-366 PR-A now refreshes
> the prompt at every task/thread/wake/schedule/dream spawn from the invocation's
> current agent definition, before existing integrity/readiness checks. A prior
> read-only pair check refuses missing/broken instruction paths without repair;
> unchanged content retains its mtime and failures refuse launch. Only prompt
> bytes are refreshed: index repair remains a bootstrap operation. No growing
> list of experiential titles can crowd out the commands or later instructions.
> The overview reads store metadata directly,
> so an independently stale index cannot affect a newly rendered overview.
> The bundled start-task step 6 uses `memory/` and `happyranch memory add`;
> `learning` remains a deprecated alias. The bare `memory --text` route is only
> for flat workspaces and returns 410 if `memory/` or legacy `learnings/` exists.
> Generated KB guidance uses `<runtime>/orgs/<slug>/kb/`, org-qualified commands,
> required consultation and optional contribution, matching start-task.
>
> **Memory guidance (THR-438).** Save only what you could not find again later,
> such as a lesson, a founder preference or a trap.
> Never save task status, PR numbers, merge results or progress.
> Treat a recalled note as a lead to verify against the current source
> before relying on it.

`ClaudeWorkspaceAdapter._build_sections` (and the Codex/opencode equivalents) currently says:

```
## Persistent Files
- `learnings.md` -- your accumulated operational learnings
- `task_history.md` -- read-only, updated by orchestrator
```

After migration, this becomes:

```
## Persistent Files
- `learnings/_index.md` -- index of your operational learnings (full bodies via `opc learning get`)
- `task_history.md` -- read-only, updated by orchestrator

## Your Learnings
Read the full index inline at session start. Fetch any entry's body with:
  opc learning get --org <slug> --agent <you> <LRN-NNN-or-slug>

Cross-reference rules already accumulated. Write new learnings with:
  opc learning add --org <slug> --agent <you> --from-file <path>
Update existing rules with:
  opc learning update --org <slug> --agent <you> <LRN-NNN> --from-file <path>
Promote durable, cross-agent rules to KB precedents with:
  opc learning promote --org <slug> --agent <you> <LRN-NNN> --kb-slug <slug>
```

The bootstrap adapter also **inlines the contents of `_index.md`** under "Your Learnings" so the agent sees the full index without an extra CLI call. Estimated size for engineering_head at 60 entries: ~5 KB (vs ~42 KB today inlining the full file).

The `start-task` skill is updated to point at `opc learning list --tag <topic>` as the "consult prior learnings" step, parallel to the existing "Consult KB" step.

## 7. Migration

### 7.1 Per-workspace, opt-in, agent-driven

Migration is a one-shot task the founder dispatches per agent:

```
opc run --org <slug> --team <team> \
  --brief-file - <<EOF
Migrate your existing learnings.md to the new structured layout.

For every entry in learnings.md:
1. Allocate an LRN-NNN ID (sequential).
2. Author a slug + title + topic + tags.
3. Map any "per learning #N" cross-reference to its new LRN-NNN ID.
4. Identify entries already promoted to KB precedents (e.g. doc-only-changes-verify-symbol-existence) and set promoted_to:.
5. Call `opc learning add --from-file ...` for each entry.
6. When all entries are filed and the new _index.md exists, rename learnings.md to learnings.legacy.md (the daemon will not read it).
7. Stop. Do not delete learnings.legacy.md — that's the founder's call.
EOF
```

The agent runs this in its own session and dispatches add-after-add. The orchestrator does NOT pre-process the file. Cross-reference validation triggers reorder mistakes (`unknown_related_id` 400) which the agent fixes by ordering adds correctly (topologically by `related_to`).

### 7.2 Atomic-flip semantics

Migration is "done" for a workspace the moment the `learnings/` directory exists. From that point:
- The deprecated `POST .../learnings` (single-line `text`) returns 410.
- The new structured routes are live.
- The bootstrap adapter inlines `learnings/_index.md` instead of `learnings.md`.

Workspaces without a `learnings/` directory continue to use the old code path. There is no global flip-day.

**The migration task is responsible for creating `learnings/` AND renaming `learnings.md` → `learnings.legacy.md` as the final step.** Until the rename happens, the workspace appears post-migration to the route layer (`learnings/` exists) but the agent's prior knowledge is still trapped in `learnings.md`. To prevent this window from silently bricking the agent, the migration brief (§7.1) explicitly orders: file every entry first, verify `_index.md` looks right, *then* rename the flat file. If a migration task crashes mid-flight, the founder restarts it; the agent skips already-filed IDs and finishes.

### 7.3 Default for new workspaces vs. existing ones

`PersistentWorkspaceSetup.ensure` differentiates by current state:

- **No `learnings.md` and no `learnings/`** → brand-new workspace. Create `learnings/` with empty `_index.md`. New agents start on the new layout from day one.
- **`learnings.md` exists, no `learnings/`** → pre-migration legacy workspace. Leave both untouched. Existing flat-file flow continues until the founder dispatches a migration task.
- **`learnings/` exists** → already migrated. Idempotently regenerate `_index.md` if it's missing or stale; leave `learnings.legacy.md` untouched.

The critical rule is: **`ensure()` never creates `learnings/` in a workspace that already has a non-empty `learnings.md`.** That guarantee is what makes the atomic-flip safe across daemon restarts: existing agents with real content stay legacy until their migration task runs, never flipped silently.

## 8. Schema + audit changes

### 8.1 Database

Only one new audit verb; no new tables.

| Verb | Payload |
|---|---|
| `learning_added` | `{agent, id, slug, topic, tags, source_task}` |
| `learning_updated` | `{agent, id, slug_changed, fields_changed}` |
| `learning_promoted` | `{agent, id, kb_slug}` |

Existing single-line `learning` audit row (from `append_learning`) stays as-is for the legacy code path.

### 8.2 No additions to `tasks`, `task_results`, `scorecards`, or the workspace adapter contracts beyond the bootstrap text change in §6.

## 9. Module layout

New code lives in `src/infrastructure/learnings_store.py`, paralleling `kb_store.py`:

```python
# src/infrastructure/learnings_store.py
@dataclass
class LearningEntry: ...           # id, slug, title, topic, tags, body, ... (mirrors KBEntry)

class LearningsStore:
    def __init__(self, agent_workspace: Path): ...
    def path_for(self, id: str) -> Path: ...
    def next_id(self) -> str: ...                # MAX(suffix)+1
    def write_entry(self, entry, agent) -> LearningEntry: ...
    def read_entry(self, id_or_slug) -> LearningEntry: ...
    def list_entries(self, topic=None, tag=None, promoted=None) -> list[LearningSummary]: ...
    def update_entry(self, id, entry, agent) -> LearningEntry: ...
    def promote(self, id, kb_slug, agent) -> LearningEntry: ...
    def search(self, query, limit=20, include_promoted=False) -> list[LearningSearchHit]: ...
    def regenerate_index(self) -> None: ...
```

Constructed once per agent workspace inside the route handler. Per-workspace `RLock` on the daemon side serializes writes (mirrors `state.kb_lock` per org → per-(org, agent) lock for learnings).

Routes mount in `src/daemon/routes/agents.py` next to the existing `append_learning` handler (or a new `learnings_v2.py` if the file gets long).

CLI subcommands extend `src/cli.py` `cmd_learning` from a single `add`-only function to a verb-dispatched parser (`list`, `get`, `search`, `add`, `update`, `promote`, `reindex`).

Bootstrap adapter changes in `src/orchestrator/workspace_adapters.py` (`_build_sections` + a new helper that inlines `_index.md` when present).

## 10. Testing

| Layer | Tests |
|---|---|
| `learnings_store.py` | ID allocation under concurrent writes; slug regex; round-trip frontmatter; `_index.md` regeneration grouping; cross-ref validation; `supersedes`/`promoted_to` flags; 32 KiB cap |
| Routes | agent-self auth; team-manager read access; 410 on legacy endpoint when `learnings/` exists; promote → KB-slug lookup; promote idempotency (second promote returns existing record) |
| CLI | `--from-file` parse for `add`/`update`; `LRN-NNN` positional resolution for `get` and `update`; `list --tag` filter |
| Integration | end-to-end add → list → get → update → promote on a real daemon with a fake KB precedent in place; bootstrap regeneration switches between `learnings.md` and `learnings/_index.md` based on workspace state |
| Migration | starter `_index.md` created on fresh workspace; legacy endpoint serves pre-migration workspaces and 410s post-migration ones |

Run via the existing `uv run pytest tests/ -v` and `... -m integration` for the daemon-spawning suite.

## 11. Open follow-ups (out of scope for v1)

- **Cross-agent learning read** for team managers during decision-making. Routes already support it (§5); bootstrap injection deferred until there's a concrete consumer (e.g. team manager prompts that surface "your worker's prior learnings on this topic").
- **Embedding-backed semantic search** when an agent's corpus crosses ~150 entries or inlined index exceeds budget.
- **Founder-only delete** if dead/wrong learnings accumulate faster than supersede chains can hide them.
- **Auto-detect dangling `promoted_to`** when a KB precedent is deleted (today only `reindex` surfaces it).
- **Cross-agent `related_to` references** — would require KB-style cross-workspace ID resolution; not needed in v1.

## Memory compaction and retirement (THR-366 PR-B)

This section supersedes historical salience-preservation and compaction details
above. It changes file-backed memory only; there is no SQLite schema change.

Writers can supply integer `salience` in `memory add` and `memory update` YAML
or JSON payloads. The existing store clamp normalizes it to 0–100. Add defaults
to 50; update omission/null preserves the stored value. The CLI also accepts
`--salience`, overriding the payload. Updates still require slug, title, topic
and body, preserve lifecycle/provenance/scope/verification/inherited metadata,
and stamp `updated_at`. Promoted entries remain locked.

Stale-note eligibility uses the existing **`authored_at` local creation stamp**,
preserved through all updates, rather than the displayed last-update age. Legacy
notes with a missing or unusable stamp fall back to `updated_at`; if neither is
usable, the entry is retained. Compaction accepts ISO strings and YAML-loaded
datetime/date values, normalizes them to aware UTC, and treats naive timestamps
and date-only midnight as UTC. Content and salience edits leave creation age intact.
This deliberately lets lowering an old note's salience make it eligible now.
To retain a useful old note, raise its salience above the effective floor or
replace it with current guidance. Recall's `age_days` still means last-update
age; no existing timestamp or audit field changes meaning.

Choose 0–10 for low-value notes eligible after the default 45 days. Compaction
retains the existing effective-salience calculation: stored salience minus two
per creation-age day, capped at 30. Thus stored values through 40 can qualify
at the default age/floor, while default 50 bottoms out at 20 and stays retained.
The effective value is calculated only, never written back.

`supersedes: MEM-001` on a new/revised note, or CLI `--supersedes MEM-001`,
marks that predecessor superseded. `memory lifecycle ... --set superseded`
retires it without a replacement. Both feed the same grace-period path,
independent of salience and creation age: seven days since the predecessor's
latest `updated_at`. Superseding stamps it; later content/salience edits restart
this grace. The replacement's `supersedes` link alone does not keep a superseded
predecessor alive. Explicit `related_to` and `MEM-NNN`/`LRN-NNN` body references
still protect it, including references from other superseded notes; references
from evicted notes do not. A restored valid target is again protected by its
replacement's `supersedes` link.

All compaction paths protect promoted, directive, team/org-scoped, referenced
and already-evicted notes, and apply at most `max_evictions_per_run`. They
retain read-only historical projections, non-text IDs and explicit null or
unrecognized lifecycles without eviction audits. Their outgoing references
still count. If an extended native fence such as `--- # frontmatter` encloses
an unreadable record, omit it from index scans and suppress eviction because
references may be missing. Edits and migration remain strict.
An omitted lifecycle still defaults to valid. Dry-run
writes nothing; apply rechecks eligibility and soft-evicts only, retains the
entry file and regenerates the index. `memory lifecycle ... --set evicted`
explicitly retires a note immediately; `--set valid` restores either superseded
or evicted notes. Restoration does not reset creation age or salience: an old
low-salience note can qualify again, so raise salience when retaining it.

THR-366 PR-C bounds entry parsing to one selection pass, fresh candidate reads
on apply and the existing fresh index-regeneration pass. One run-local reference
index covers related links, supersedes links and body tokens from non-evicted
sources, with permanent MEM/LRN aliases and the same word boundaries. Historical
non-ID strings retain literal body matching over parsed entries. Equal numbers
use MEM before LRN and then filename order for deterministic preview and apply.
The policy, cap and audit payload shape stay unchanged.

Callers must serialize the whole run with the existing write boundary. Apply
rereads each candidate and refreshes its own reference contributions before
rechecking protections and eligibility. Project each removal in order, keyed by
filename so retained aliases still contribute. Check the final rendered index
before persisting any eviction. The 300-entry fixture still requires exactly
300 parses for dry run and 625 for apply, including the fresh publication pass. Other entries use the run's reference snapshot, justified by that
serialization; uncoordinated filesystem writers are outside this contract.
There is no persistent cache. The manual route offloads compaction with
`asyncio.to_thread`; the add route likewise offloads `write_entry`, including
its inline automatic sweep, and index regeneration. Both keep `org.db_lock`
through writes and unchanged audits, draining admitted work on cancellation.
The store calls in both workers additionally hold the existing canonical
workspace RLock. `PersistentWorkspaceSetup.ensure` holds that same lock around
migration, summary reads and index publication, covering existing/new-memory
bootstrap for every adapter. Executor switching acquires the authority interval,
then teams lock, then `org.db_lock`, retaining them from the pre-mutation rollback
capture through asynchronous materialization and synchronous bootstrap/compensation.
This keeps the captured index current relative to compaction and prevents rollback
from restoring an index captured before a completed eviction. The teams-before-DB
order matches knowledge import; there is no nested teams acquisition. No workspace
RLock spans an await: store workers acquire/release it themselves, and bootstrap
uses it synchronously. A worker releases it before returning to the loop and never
waits for the loop, authority or teams lock while holding it. This is process-local
coordination; direct offline store callers and external filesystem edits are not
fenced. Updates and inherited Instill writes do not call the automatic sweep.
Dream reflection writes use the same worker/cancellation and workspace-lock
boundary as ordinary adds, including automatic eviction audits.

Org `org/config.yaml` supports this block (shown with all code defaults, also
used when the section is absent):

```yaml
memory_compaction:
  enabled: true
  salience_floor: 10
  stale_days: 45
  superseded_grace_days: 7
  max_evictions_per_run: 25
  auto_trigger_entry_count: 150
```

Explicit `enabled: false` disables manual apply and automatic compaction; dry-run
is always available. `salience_floor` is the inclusive effective-salience ceiling (0–100).
`stale_days` and `superseded_grace_days` are inclusive whole-day thresholds
(1–3650). `max_evictions_per_run` bounds a sweep (1–10000).
`auto_trigger_entry_count` (0–100000) disables automatic triggering at zero;
when positive and enabled, ordinary adds and dream reflections run compaction
in worker threads after reaching that many entry files, including
superseded/evicted files. It triggers on each
subsequent add, not just the threshold crossing. This sweep is best effort:
after the note is written, a sweep or audit exception logs a warning and does not
propagate to the add caller, allowing the route to complete its existing `memory_added`
audit. Already applied sweep effects are not rolled back. Updates and inherited
imports do not trigger it. Every automatic eviction is persisted first, then
logged through `log_memory_lifecycle_changed`, just like manual apply:
`task_id='AGENT-{agent}'`, action `memory_lifecycle_changed`, payload keys
`id`, `from_lifecycle` (valid or superseded), `to_lifecycle='evicted'`, `reason`
and `source='compaction'`. Automatic reason is `compaction (auto_trigger)`;
manual reason remains unchanged. The store notifies a caller-supplied observer
with a result for each persisted eviction before a later candidate or final
index can fail, and has no database handle. Manual audit ordering is unchanged:
it logs after the full sweep returns. Ordinary and dream write callers supply
the audit observer; Instill's reserved inherited write bypasses ordinary
`write_entry` entirely, including retries. Dream completion drains the entire
admitted reconciliation on cancellation before releasing `org.db_lock`: all
reflections, index, KB candidates, transcript, terminal status and audits run in
one worker. Memory writes share the workspace lock with bootstrap. There is no
scheduled sweep. The existing manual API accepts policy overrides without
changing config. This PR does not enable live config or curate live memories.

Examples (each lifecycle operation requires a nonempty reason):

```bash
happyranch memory update --org ORG --agent AGENT MEM-001 --from-file /absolute/note.json --salience 5
happyranch memory add --org ORG --agent AGENT --from-file /absolute/replacement.json --supersedes MEM-001
happyranch memory lifecycle --org ORG --agent AGENT MEM-001 --set superseded --reason "Obsolete guidance"
happyranch memory compact --org ORG --agent AGENT --dry-run
happyranch memory compact --org ORG --agent AGENT --apply
happyranch memory lifecycle --org ORG --agent AGENT MEM-001 --set valid --reason "Restore useful guidance"
```

Existing `memory_lifecycle_changed` and digest-impression audit payloads, scope
identities and historical rows remain unchanged. Required checks remain lint/
static only. Focused standalone verification is documented in `docs/operations/local-ci.md`;
retired Python units, general integration and Product E2E are not invoked.
