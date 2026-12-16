# Nightly Dreaming - Design

> Status: current
> Current Source: This spec until implementation lands; executable truth will be `runtime/daemon/`, `runtime/orchestrator/org_config.py`, protocol dream skill docs, and tests.
> Superseded By: None
> Notes: Design approved for implementation. Dreams are private scheduled reflection runs, not tasks, talks, or threads.

## Goal

Add a nightly "dreaming" mechanism: a scheduled private self-reflection run for selected agents. A dream lets an agent review recent work since its last successful dream, extract durable private learnings, propose KB candidates for founder review, and notify the founder only when there is meaningful output.

Dreams are intentionally separate from:

- Tasks: execution and orchestration surfaces.
- Talks: founder-to-agent interactive conversations.
- Threads: founder-visible asynchronous coordination.

Dreams reuse executor infrastructure where practical, but they have their own lifecycle, persistence, scheduler, and callback contract.

## Non-Goals

- No automatic KB writes from dreams. Dreams may produce KB candidates only.
- No multi-turn internal dialogue in v1. Each dream is one reflective invocation.
- No dream rows in task lists or task metrics.
- No replay of every missed day after daemon downtime.
- No automatic thread to agents other than the founder.
- No web UI in v1 unless needed by later implementation planning.

## Org Configuration

Dreaming is opt-in per org in `<runtime>/orgs/<slug>/org/config.yaml`:

```yaml
dreaming:
  enabled: true
  schedule:
    time: "02:00"
    timezone: "Asia/Shanghai"
    catch_up_on_startup: true
  agents:
    mode: all          # all | whitelist
    include: []        # used when mode=whitelist
    exclude: []        # always subtracts from selected agents
```

Selection rules:

1. Candidate agents are approved agent files under `org/agents/*.md` with existing workspaces.
2. `mode: all` selects every candidate.
3. `mode: whitelist` selects only `include`.
4. `exclude` is applied last for both modes.
5. Unknown names in `include` or `exclude` should fail config validation so typos do not silently skip agents.

Scheduling rules:

- Schedule time is interpreted in the configured timezone using standard timezone data.
- The daemon schedules at most one dream per selected agent per local date.
- If `catch_up_on_startup` is true and today's configured time has already passed, startup may enqueue one catch-up dream for each selected agent lacking a successful dream for the local date.
- If the daemon was offline for multiple days, it does not replay historical days.

## Data Model

Add `DreamStatus`:

- `pending`
- `running`
- `completed`
- `failed`
- `timeout`
- `skipped`

Add a `dreams` table:

```sql
CREATE TABLE dreams (
    id TEXT PRIMARY KEY,                  -- DREAM-NNN
    agent_name TEXT NOT NULL,
    local_date TEXT NOT NULL,             -- YYYY-MM-DD in configured timezone
    scheduled_for TEXT NOT NULL,          -- ISO timestamp
    window_start TEXT,
    window_end TEXT NOT NULL,
    started_at TEXT,
    ended_at TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    summary TEXT,
    transcript_path TEXT,
    new_learnings_count INTEGER NOT NULL DEFAULT 0,
    kb_candidate_count INTEGER NOT NULL DEFAULT 0,
    founder_thread_id TEXT,
    session_id TEXT,
    error TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(agent_name, local_date)
);
```

Add a `dream_kb_candidates` table:

```sql
CREATE TABLE dream_kb_candidates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dream_id TEXT NOT NULL,
    agent_name TEXT NOT NULL,
    slug TEXT NOT NULL,
    title TEXT NOT NULL,
    topic TEXT NOT NULL,
    rationale TEXT NOT NULL,
    body_markdown TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending', -- pending | promoted | rejected | superseded
    promoted_kb_slug TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(dream_id, slug),
    FOREIGN KEY (dream_id) REFERENCES dreams(id)
);
```

Dream transcripts live at:

```text
<runtime>/orgs/<slug>/dreams/DREAM-NNN.md
```

The transcript file includes frontmatter with dream id, agent, window, status, learning count, KB candidate count, and optional founder thread id, followed by private summary and transcript.

## Input Window

Each dream uses:

- `window_start`: the prior successful dream's `ended_at` for that agent.
- fallback `window_start`: 24 hours before `window_end` when there is no prior successful dream.
- `window_end`: the dream row creation time.

Use UTC and include the start instant but exclude the end. A delayed launch
keeps the stored window. Parse dates and IDs from the shortened history to
identify gaps. The database supplies the authoritative completion times and
the full brief and output summary (`tasks.note`) of completed same-owner
tasks, including those missing from history. Never expand output paths or
read raw transcripts. Report missing history records by count and date range,
malformed sections as unknown, and distinguish these from inactive days.

Include notes added or edited in the window and older matches on topic or
search terms from task text. Each record carries the ID, lifecycle, body and
a SHA-256 revision of exactly the bytes parsed, including metadata and line
endings. A historical note is malformed if UTF-8 decoding of its header
or body fails, if YAML construction or metadata
normalization fails, or if any retained string cannot be encoded as strict
UTF-8. This includes escaped lone surrogates, even in nested metadata.
Skip malformed historical notes individually during instruction refresh
and prompt assembly. Report their count with known UTC date range
and any unknown dates. For unparseable metadata use only readable top-level
`authored_at` and `updated_at` timestamps in the frontmatter. Audit context is the
latest 200 same-agent events in the window with time, action and scope.
Audit prose is excluded from task evidence.

Ordinary digest, bootstrap, list and search readers skip individual records
with decoding errors or unusable scoring fields, including non-text titles,
topics or tags. Preserve historical ID rendering and use comparable sort
keys for mixed IDs and YAML dates. Strict writes and reference scans do
not use this retrieval filter.

Completion and proposal apply omit malformed historical records from both
index preflight and publication. Their files and allocated IDs stay intact.
If omissions could hide protecting references, reflection writes skip inline
compaction. Before staging proposals or writing any notes, threads, messages,
candidates or audits, check the rendered indexes through the final preview
for UTF-8 encoding and content admission, even with no configured secrets.
Legacy migration must rewrite every source. Preflight each rewritten ID and
slug against the memory filename rules and check the filesystem name limit
including the temporary name used for atomic writes. Require unique final
filenames after prefix rewriting and case folding, including carried files
and the regenerated index. Malformed sources, unusable names or collisions
return 422 `invalid_memory_migration` before staging, creating `memory/` or
writing any companions. Check reflection slugs against those final names
and preceding reflections using the writer’s suffix matching rule. A
conflict returns 422 `slug_exists` at the same boundary.

Measure the assembled string passed to the executor in UTF-8 before any
provider wrapping. The 65,536-byte limit includes names, instructions,
skills, refresh text, active policy, headings, separators and all notices.
Reserve room for each section's heading and omissions. Pack notes first
(up to 24,576 bytes from the memory heading through its final newline),
then tasks and finally audit events. Within each section keep the longest
newest-first prefix of whole JSON lines. Count the omitted suffix and give
its date range or unknown. If required framing cannot fit, fail with
`dream_prompt_too_large` before launching. Other prompt preparation errors,
including reserved policy markers in records, fail the dream before launch.
Store and audit only `dream_prompt_preparation_failed` for those errors.
Instruction or skill failures use `materialization_failed`, launch specification
failures use `launch_spec_failed`, and supervised pre-launch failures retain
the terminal reason. Never include exception text from preparation.
Scheduling, valid startup output, ranking and budgets stay unchanged.

## Private owner review

The completion accepts optional `memory_proposals` with zero to five items.
Omitted and empty are equivalent. Each requires `target_id`, `revision`
(64 lowercase hex characters), and nonempty `evidence` containing IDs of
completed tasks assigned to the owner in the window. Use exactly one kind.

| Kind | Additional fields | Effect after explicit apply |
| --- | --- | --- |
| `correct` | Nonblank full `body` | Update the same note and preserve unrelated fields |
| `supersede` | Existing `replacement_id` and `replacement_revision` | Link the successor to the target and mark the target superseded |
| `retire` | None | Mark the target evicted and retain its file |

The same secret check and compound preflight cover all items and companion
writes. Under the writer lock, reject repeated KB candidate slugs within
the request or already stored for this dream with 422 `duplicate_candidate_slug`
before staging or composing. Reject six proposals with 422 `proposal_limit`.
Reject a directive or promoted pointer at either end with `protected_memory`.
Preserve submitted revisions
even if already stale. A single atomic file replacement stages the batch
under the owner's org workspace at `.memory-proposals/<dream_id>.json`.
Expose only the batch from the successful request. A resubmission replaces
an earlier stage or discards it for omitted or empty proposals before any
companion writes. See the [retry model](formal/dream-completion/DreamCompletion.tla).
The one-based position gives a stable ID such as `DREAM-001.1`.
Keep proposals out of shared responses,
transcripts, audit bodies, KB candidates, threads, indexes and startup.

Only the owner's active task session can list pending rows, inspect a row,
apply or dismiss. Dismissal changes only proposal state. Under `org.db_lock`
resolve both current snapshots, check protection first, then compare every
revision before writing. A mismatch or an unparseable target or replacement
returns 409 `stale_revision` without
writes. A byte-identical restoration has the same revision. Preview the link
through the target and successor chains. Refuse a cycle, an unreadable
candidate edge or an ambiguous live replacement with 409
`replacement_conflict`, leaving the proposal pending
and both notes, index and audits unchanged. Use ordinary
memory update and lifecycle writers, regenerate the index and emit existing
AGENT-scoped audits with `source=dream` and `dream_id` only on applied
changes. Persist `applied` or `dismissed` under the same lock. Repeat decisions
return 409. The lock provides serialization, without transactional rollback
across files and SQLite. After an I/O failure inspect durable effects before
retrying. These are application privacy boundaries on a shared OS account.

## Invocation Contract

Each dream is one executor invocation. It should complete by calling a new callback command with a file payload, for example:

```bash
happyranch dreams complete --org <slug> --dream-id DREAM-001 --from-file /tmp/dream-result-DREAM-001.json
```

Payload shape:

```json
{
  "summary": "private markdown summary",
  "learnings": [
    {
      "slug": "short-id",
      "title": "Durable private lesson",
      "topic": "workflow",
      "body": "..."
    }
  ],
  "kb_candidates": [
    {
      "slug": "candidate-slug",
      "title": "Possible org-wide rule",
      "topic": "operations",
      "rationale": "Why this may belong in KB",
      "body_path": "/tmp/dream-kb-candidate-slug.md"
    }
  ],
  "founder_thread": {
    "needed": true,
    "subject": "Nightly reflection: agent_name",
    "body_markdown": "Short founder-visible summary with candidates/actions"
  }
}
```

The CLI reads `--from-file`, expands each `kb_candidates[].body_path` into `body_markdown`, and sends the expanded request to the daemon. The daemon should not read arbitrary body paths itself.

Validation:

- `summary` is required.
- Learning fields are required and bounded to reasonable sizes.
- KB candidate metadata fields are required.
- `body_path` must be read by the CLI and converted to `body_markdown` before the HTTP request.
- `founder_thread.needed=false` permits empty subject/body.
- `founder_thread.needed=true` requires non-empty subject and body.

## Completion Effects

Under the writer lock, validate the whole request before any writes, even
when proposals are absent. The unmasked UTF-8 transcript includes YAML
metadata, the prospective founder thread ID if needed, and two copies of
the summary. Exceeding 1,048,576 bytes returns 422 `transcript_too_large`.

1. Stage this request's proposals or discard an earlier stage for an empty batch.
2. If requested, compose the founder-only thread, opening message and thread audits.
3. Migrate legacy learnings if needed, write reflections with the dream ID as `source_task` and refresh the memory index.
4. Store KB candidates in `dream_kb_candidates`.
5. Write the private dream transcript.
6. Mark the dream `completed`, making the staged proposals visible to the owner.
7. Audit founder thread creation if applicable, then completion with counts and optional thread ID.

An I/O failure can leave earlier writes in place. Inspect those effects before retrying.

The founder thread body should mention candidate ids/slugs and summarize why attention is needed. It must not add other agent recipients automatically. If another agent should be looped in, the thread can recommend that action to the founder.

## Scheduler

Add a daemon `dream_scheduler_loop` started during FastAPI lifespan startup and cancelled during shutdown. It runs alongside task queue workers, thread workers, Feishu listeners, and jobs recovery hooks.

Loop behavior:

1. Every minute, load current org config for each loaded org.
2. Skip orgs where dreaming is disabled.
3. Resolve selected agents.
4. For each selected agent, compute the configured local date and scheduled timestamp.
5. If scheduled time has passed and no dream row exists for `(agent, local_date)`, insert a pending dream and enqueue it.

Startup behavior:

- During lifespan startup, run the same scheduling check once after orgs are loaded and DB recovery has run.
- This catches today's missed run only when `catch_up_on_startup=true`.

Queue behavior:

- Add a `DreamQueue` and a small worker pool, or a single worker for v1.
- Dream workers run `DreamRunner`.
- A per-agent lock prevents two dream invocations for the same agent in the same org from running concurrently.

## Failure Handling

- Executor failure: mark `failed`, preserve error summary, do not advance the successful-dream window. When the executor produces a structured terminal result (e.g. Claude's ``--output-format json`` result envelope indicating session-limit or transport error), the classified terminal reason is used as the error summary instead of raw stderr; otherwise the pre-existing stderr-based error summary is preserved (THR-116).
- Timeout: mark `timeout`, preserve timeout error, do not advance the successful-dream window.
- Missing callback: mark `failed` or `timeout` using the same timeout boundary as invocation timeout.
- Callback validation refusal leaves the dream running and writes no companion effects. Correct the request within the same invocation.
- Daemon restart while running: startup recovery marks stale `running` dreams as `failed` with reason `daemon_restart`.
- Duplicate scheduling: DB uniqueness on `(agent_name, local_date)` is authoritative.

If a dream fails for today's date, the unique row prevents repeated automatic attempts in the same day unless the implementation adds an explicit retry command. This avoids runaway nightly retry loops.

## Founder Surfaces

V1 founder-facing CLI/API:

```bash
happyranch dreams status --org <slug> [--agent <name>]
happyranch dreams list   --org <slug> [--agent <name>] [--limit N]
happyranch dreams show   --org <slug> DREAM-001 [--json]
```

Potential later CLI/API:

```bash
happyranch dreams candidates list --org <slug> [--agent <name>]
happyranch dreams candidates promote --org <slug> <candidate-id> --kb-slug <slug>
happyranch dreams candidates reject --org <slug> <candidate-id> --reason <why>
```

Promotion can be a follow-up feature. V1 only needs to persist and show candidates clearly.

### Candidate accept / dismiss daemon route (design-overhaul Phase 2)

As of design-overhaul, candidate status mutation is exposed as daemon HTTP routes:

```
POST /api/v1/orgs/{slug}/dreams/candidates/{candidate_id}/accept
POST /api/v1/orgs/{slug}/dreams/candidates/{candidate_id}/dismiss
```

- **Accept** creates a live KB entry via the existing KB write path (slug
  validation, slug-exists guard) and sets the candidate `status` to
  `promoted` with `promoted_kb_slug` set. Only `pending` candidates can be
  accepted; `rejected`, `superseded`, and other non-`pending`/non-`promoted`
  states return 400. Already-`promoted` candidates are idempotent (200).
- **Dismiss** sets the candidate `status` to `rejected`. Dismiss of an
  already-`rejected` candidate is idempotent (200).
- Edit-before-accept remains deferred; accept-then-edit reuses the existing
  KB edit route.

Dashboard integration is not required in v1, but audit rows should make future dashboard cards straightforward.

## Audit And Token Usage

Audit actions should include:

- `dream_scheduled`
- `dream_started` (`payload={"executor": <effective executor>, "model":
  <configured model or null>}` as of THR-272 Usage v1; no inferred
  `"default"` model)
- `dream_completed`
- `dream_failed`
- `dream_timeout`
- `dream_founder_thread_created`

Token usage should record dream attribution explicitly. Extend token usage scope values to include `dream` and populate `scope_id` with `DREAM-NNN`. Do not overload `task_id`.

## Security And Permissions

The dream callback must follow the existing single-line `happyranch ... --from-file <path>` convention.

Dream invocations should allow only the baseline `happyranch` CLI side-effect channel plus ordinary read/write access inside the agent workspace. Dreams should not get special permissions to edit org config, write KB directly, or dispatch other agents.

KB candidate body files are read by the local CLI process from paths supplied in the payload. The daemon receives only expanded markdown. This avoids a daemon endpoint that reads arbitrary filesystem paths.

## OpenAPI And Web Contract

Every browser-callable route added for founder-facing dream list/show/candidate APIs must have a TypeScript mirror under `web/src/lib/api/` or be explicitly excluded with justification. OpenAPI snapshot changes must be intentional and regenerated with `scripts/generate_openapi_snapshot.py --write` and verified with `--check`.

Agent callback routes, if not browser-callable, should be treated like existing callback routes and documented accordingly.

## Test Plan

Unit tests:

- `OrgConfig` parses valid `dreaming:` config.
- Invalid schedule time, timezone, mode, and unknown agent names fail clearly.
- Agent selection handles all, whitelist, include, and exclude.
- Scheduler inserts at most one dream per `(agent, local_date)`.
- Startup catch-up runs only today's missed dream and never replays old dates.
- Last-successful-dream window calculation falls back to 24 hours.
- Dream callback validation rejects malformed payloads.
- KB candidate `body_path` expansion happens in CLI, not daemon.

Daemon/route tests:

- Dream completion writes transcript, learnings, candidate rows, audit rows, and status.
- `founder_thread.needed=true` creates a founder-only thread.
- `founder_thread.needed=false` does not create a thread.
- Failed and timed-out dreams do not advance the successful window.
- Startup recovery marks stale running dreams failed.

Integration tests:

- Fake executor completes a dream through `happyranch dreams complete`.
- Nightly scheduler enqueues a dream under controlled time.
- Token usage rows use dream scope.

## Implementation Notes

Likely new modules:

- `runtime/daemon/dream_queue.py`
- `runtime/daemon/dream_runner.py`
- `runtime/daemon/dream_scheduler.py`
- `runtime/daemon/routes/dreams.py`
- `runtime/infrastructure/dream_store.py`
- `protocol/skills/dream/SKILL.md`
- `cli/commands/dreams.py`

Likely modified modules:

- `runtime/orchestrator/org_config.py`
- `runtime/infrastructure/database.py`
- `runtime/infrastructure/audit_logger.py`
- `runtime/daemon/app.py`
- `runtime/daemon/state.py`
- `runtime/models.py`
- `cli/main.py`
- OpenAPI and web API mirrors for founder-facing routes

The implementation should avoid coupling dreams to `TaskRecord`, thread invocation purposes, or talk lifecycle state. Dreams may reuse shared lower-level executor helpers, token parsing, workspace bootstrap assembly, and learnings store code.
