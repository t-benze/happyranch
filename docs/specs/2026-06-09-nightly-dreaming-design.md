# Nightly Dreaming - Design

> Status: current
> Current Source: `runtime/daemon/dream_scheduler.py`, `runtime/orchestrator/org_config.py`, the bundled dream skill and the focused memory replay.
> Superseded By: None
> Notes: Design approved for implementation. Dreams are private scheduled reflection runs, not tasks, talks, or threads.

## Goal

Add a nightly "dreaming" mechanism: a scheduled private self-reflection run for qualifying agents. A dream lets an agent review recent work since its last successful dream, extract durable private learnings, publish shared KB entries, and notify the founder only when there is meaningful output.

Dreams are intentionally separate from:

- Tasks: execution and orchestration surfaces.
- Talks: founder-to-agent interactive conversations.
- Threads: founder-visible asynchronous coordination.

Dreams reuse executor infrastructure where practical, but they have their own lifecycle, persistence, scheduler, and callback contract.

## Non-Goals

- Only explicit KB submissions are shared. Private memory suggestions remain owner-reviewed.
- No multi-turn internal dialogue in v1. Each dream is one reflective invocation.
- No dream rows in task lists or task metrics.
- No replay of every missed day after daemon downtime.
- No automatic thread to agents other than the founder.
- No web UI in v1 unless needed by later implementation planning.

## Org Configuration

Dreaming defaults to disabled. The org settings API owns the DB section
after the first seed from `org/config.yaml`. This example uses the policy defaults.

```yaml
dreaming:
  enabled: true
  min_completed_tasks: 3
  min_memory_writes: 2
  daily_cap: 5
  schedule:
    time: "02:00"
    timezone: "Asia/Shanghai"
    catch_up_on_startup: true
```

**Superseded selection rules (THR-438 message 62, 2026-12-18).**
The former `dreaming.agents` filter is ignored. When enabled, every enrolled
agent with a workspace is a candidate. The scheduler decides which agents
run using activity, ranking and the daily cap. The first settings seed
(THR-095) copies the supported values to the database without the filter
and removes the dreaming section from YAML. Once seeded, the runtime
ignores any legacy filter in YAML and leaves the file untouched.
The settings API omits the filter on read, accepts and ignores it from old
clients, and drops it from storage on the next write to this section.

The slot defaults to 02:00 and inherits the org timezone, then machine-local
time, then UTC. A schedule timezone takes precedence. See [Scheduler](#scheduler)
for the activity and cap rules. The three new settings are strict integers
through 2147483647. Thresholds start at zero, the cap at one. Omitted settings
resolve independently. These defaults have not been calibrated against live usage.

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
- fallback `window_start`: 168 elapsed hours before the tick until the first
  dated success. Older work can age out during this period. Only legacy
  invocations lacking a stored start retain the 24-hour prompt fallback.
- `window_end`: the UTC instant sampled for the scheduler pass.

Compare normalized instants with microsecond precision, treating naive times
as UTC. Use the latest usable completed end, breaking equal instants by ID.
A success ending at or after this tick defers that owner until a later tick.
No later failure, skip or unfinished run advances the start. An established
window has no age limit. Work between a run's input cutoff and its successful
end falls outside both inputs.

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
endings. Ordinary memory and KB reads convert unquoted timestamps to ISO text
at any depth. Strict dream reads still reject native timestamps in text fields
(including tag and related ID members) as `invalid_metadata`. Quoted text and
valid time fields remain eligible. After text validation, convert native time
fields to ISO strings for preview, index publication and owner edits. This
includes `imported_at` and each source's `authored_at` and `observed_at` under
`inherited_from.source_dates`. Never hash a reserialized projection.
A historical note is malformed if UTF-8 decoding of its header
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
and every filename created by preceding reflections, including evicted
copies from inline compaction, using the writer’s suffix matching rule. A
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
The scheduling gate leaves startup output, note ranking and prompt budgets unchanged.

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
Keep proposal contents out of shared responses, transcripts, audit bodies,
KB candidates, threads, indexes and startup prompts.

At ordinary task or subtask launch, count only pending entries from the
invoking agent's completed dreams. Show the owner one private line such as
`2 memory suggestions pending - memory proposals list` outside the memory
digest and workspace instructions. Omit it on zero or read failure. Never
include the count in shared or thread output, wake an agent for review or
make an automatic decision. The list command gives the current queue.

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
4. Write the private transcript.
5. Install the admitted KB files and replace the index once.
6. In one SQLite transaction insert directly promoted provenance and `kb_published` per entry, mark the running dream completed with submitted totals, append any `dream_founder_thread_created` and then `dream_completed`. A failed insert rolls back that transaction. Only completion exposes staged private proposals.

The founder thread body should mention candidate ids/slugs and summarize why attention is needed. It must not add other agent recipients automatically. If another agent should be looped in, the thread can recommend that action to the founder.

## Scheduler

### Activity and daily cap (THR-438, 2026-12-16)

The daemon checks attached orgs after startup recovery and sleeps 60 seconds
after each pass. For enabled orgs it deduplicates available agents’ permanent IDs.
At or after the slot, decide only today's local date and only owners with
no row of any status for that date. Absent, disabled, early or
already-decided owners generate no decision audit. A prior date's pending
or running occurrence does not veto today's decision.

Count two signals over the [input window](#input-window) using scalar metadata.
Ignore unusable event dates. Keep both counts even if a threshold is zero.

- `completed_tasks` counts completed tasks and subtasks assigned to the
  owner by `completed_at`. The creator and parent do not matter.
- `memory_writes` counts the owner's `memory_added` and `memory_updated`
  audit events, regardless of scope. Repeated edits, applied corrections
  and audited recipient imports count. Lifecycle, search and impression
  events and unaudited writes do not. Private pending proposals could be
  a future extension. Scheduling never opens their files or measures backlog.

Apply these rules in order.

1. Startup with catch-up off records `startup_catch_up_disabled` for due
   owners. Preserve this disposition through a transient rollback or time
   deferral for the same date. With catch-up on, use ordinary rules.
2. Zero disables a signal for qualification and ranking. Both zero gives
   `signals_disabled`. Otherwise either enabled count reaching its threshold
   qualifies. Below both enabled thresholds gives `idle`.
3. Rank qualifying owners by descending sum of enabled raw counts, including
   subthreshold contributions, then ascending permanent ID. This can favor
   high-volume agents repeatedly. Fill available slots with `qualified`
   pending rows in rank order. Overflow gets `daily_cap`. Record other skips
   in ID order. Skips are visible in recent Dreams and keep null execution
   times and error. Later work or settings changes cannot reopen a decision.
4. Count all org admissions for this local date, including agents no longer
   available. Every non-skip costs one. A skip costs one if paired with an
   earlier same-owner scheduled event or bearing a legacy `agent_terminated`
   or `agent_unavailable` error. No refunds for failure, timeout, cancellation,
   termination or restart. A lower cap never revokes admissions. A higher one
   can benefit only undecided owners. The cap limits admissions by date,
   independently of when workers run.

Under org roster and DB gates, reserve native writers and recheck policy
and existing dates inside one SQLite `BEGIN IMMEDIATE`. Pair every new
row with its decision audit. Failure rolls back the cohort. Other orgs
continue. Notify the queue only after commit. A crash in that gap leaves
the pending ID eligible for ordinary safe producer redelivery without a
second admission. Already admitted work and completion remain independent
of today's settings. See the [bounded restart model](formal/dream-scheduling/DreamScheduling.tla).

## Failure Handling

Callback admission and executor settlement share the org DB writer gate. The runner waits for an admitted callback to finish and transitions only a still-running dream. A committed completion retains its successful window, private proposal visibility and publication audits even if the executor subsequently times out, fails or exits without another callback. Only a winning runner transition emits a failure or timeout audit. A later callback receives 400 `dream_not_running`.

- Executor failure: mark `failed`, preserve error summary, do not advance the successful-dream window. When the executor produces a structured terminal result (e.g. Claude's ``--output-format json`` result envelope indicating session-limit or transport error), the classified terminal reason is used as the error summary instead of raw stderr; otherwise the pre-existing stderr-based error summary is preserved (THR-116).
- Timeout: mark `timeout`, preserve timeout error, do not advance the successful-dream window.
- Missing callback: mark `failed` or `timeout` using the same timeout boundary as invocation timeout.
- Callback validation refusal leaves the dream running and writes no companion effects. Correct the request within the same invocation.
- Daemon restart while running: startup marks stale `running` dreams `failed` with
  `daemon_restart` and an end time if unowned or cleanly settled. A live owner,
  deferral, failed cleanup or unknown attempt keeps the dream running.
  For an unsettled producer, startup requires proven exclusion of the old
  daemon, one matching dream occurrence and agent, no attempt with
  `possible_launch` (even if now quiescent), and absent or strictly validated,
  matching, explicitly closed repository preparations. Otherwise it preserves
  the row. On recovery it appends the original lifecycle with only
  `producer_settled` set to true in the same transaction as the dream failure.
- Duplicate scheduling: DB uniqueness on `(agent_name, local_date)` is authoritative.

If a dream fails for today's date, the unique row prevents repeated automatic attempts in the same day unless the implementation adds an explicit retry command. This avoids runaway nightly retry loops.

## Founder Surfaces

V1 founder-facing CLI/API:

```bash
happyranch dreams status --org <slug> [--agent <name>]
happyranch dreams list   --org <slug> [--agent <name>] [--limit N]
happyranch dreams show   --org <slug> DREAM-001 [--json]
```

## Shared KB publication

Every `kb_candidates` item immediately becomes an active, searchable org entry. The CLI expands `body_path` locally. Submit only shareable Markdown. The outer header records the actual slug, requested slug, title, topic, UTC stamps, owner, type `precedent` and `source_task` equal to the dream ID. Embedded YAML remains body text. Rationale stays in history. Private memory proposals remain owner-only.

Hold the org DB writer gate before the KB writer gate. Prepare and validate **before step 1**, including all submitted fields, allocated names, exact stamped files and every intermediate and final index under one secret snapshot. A match returns 409 `org_secret_content_refused` with zero effects. Use ordinary KB structure and 32 KiB validation. A repeated requested slug for this dream returns 422 `duplicate_candidate_slug`. In request order reserve active, archived, already allocated and search/stats/reindex names. Choose the first free suffix from `-2` upward, trimming the stem to fit 64 characters. Similar titles are allowed. Agent adds still return 409 `slug_exists` or `near_duplicate`. Only the latter permits `--force-new-sibling`. Update explicitly.

Drain admitted writes on cancellation. Hold the synchronous SQLite lock only for SQL work, with no awaits. See [audit shapes](../agent-guides/features-and-invariants.md) for the body-free `kb:<slug>` events. An audit failure fails the call. A direct add/update attempts to undo its own unchanged bytes on failure.

| Interruption | Durable result and action |
| --- | --- |
| Crash after file installation or transaction failure before commit | Files remain active and may lack publication audits. No partial completion transaction survives. The dream stays running. Startup marks eligible rows failed with `daemon_restart`. Live, deferred, ambiguous and possibly launched owners retain existing preservation and stuck-dream handling. No automatic replay. |
| Mid-batch installation failure | 5xx, no completion transaction. Remove only this attempt’s unchanged new files. Changed files and unsuccessful removals can leave active, unaudited entries. Earlier thread, memory and transcript effects can remain. Inspect before any retry. |
| Index replacement failure | Log and continue to the transaction. Entries remain active. Repair the derived index with `happyranch kb reindex --org <slug>`. This failure alone does not suppress audits. |

Only interrupted or failed installs or commits can leave new files without audits. A retry on a still-running dream reuses the same active file when `source_task`, `requested_slug` and stored body bytes match. A different dream allocates independently. This does not deduplicate private effects or threads.

History retains `kb_candidate_count` as the submitted total. List compatibility accepts `include_candidates=pending` with zero count and an empty list. Detail labels old pending rows `historical_unpublished` and links promoted rows by exact slug. Legacy targets `search` and `stats` appear as published history without a link because those GET routes serve search and view counts. Both authenticated legacy decision POSTs return 410 `kb_review_retired`. No automatic backfill or audit rewrite. Before rollout finish older invocations that expected review, refresh bundled prompts and web clients together, and restart the daemon through normal operator procedures. Old clients submitting candidates to the new daemon publish immediately.

## KB maintenance

The manager previews cleanup weekly and immediately after legacy import. Create a weekly self-Todo only with Founder approval. There is no daemon schedule, boot import or automatic retry. Run import and the first cleanup separately, back-to-back. Until cleanup, all imported text is active. Keep old writers quiescent. Back up the SQLite database including WAL and the whole KB tree consistently, including hidden `.retired` generations. Copying only flat Markdown loses reversibility. Verify the backup before cutover. These commands do not provide a cross-store backup or rollback.

The five authenticated POSTs under `/kb/~maintenance/` are `cleanup-plan`, `cleanup-apply`, `restore`, `import-plan` and `import-apply`. The tilde cannot start a KB slug. As for task attributes, an agent must supply its own current org-bound manager task session in the `session_id` query. A worker, stale, foreign, recovery or partial proof gets 403. Thread proof is insufficient. No agent context uses the shared Founder bearer, which cannot identify a human. The operator is the permanent manager ID or `founder`. No agent may omit proof to select Founder.

A plan request accepts `{}` or `{"plan": ...}` to preview edited actions. The response has `plan` and `digest`. SHA-256 covers the plan as UTF-8 JSON with sorted keys, compact separators and literal Unicode. The CLI exports the plan alone. Version 1 binds kind, org, exact active revisions, archive generations, promoted targets, flags, protected slugs, proposals, selected actions, counts and ordered allocations with source hashes. Keep the current preview and edit only `actions`. Each action has `slug`, `survivor_slug` and `reason`. A manager supplies nonblank `evidence` (up to 2048 characters) for `superseded` or `contradicted`. For example, `{"slug":"old","survivor_slug":"current","reason":"contradicted","evidence":"Policy revision 8 replaced the old limit"}`. The revisions map covers both endpoints. Never include private material.

Preview again after edits. An apply request requires `plan` and `expect_digest`. Optional `confirmation_ref` (up to 1024 characters) is recorded in the summary. A matching digest proves no approval. Before a live legacy import, the manager must obtain Founder confirmation of the refreshed plan in THR-438 and quote the message ID with its digest. Drift requires a fresh review and confirmation. No historical preview authorizes execution.

- Group nonempty equal bodies within a topic after converting CRLF and bare CR to LF, trimming outer whitespace and removing one initial delimiter-bounded YAML mapping with a nonempty string title and only KB metadata keys. Use the same comparison for pending imports, active files and posted bodies. Preserve the original bytes for revision hashes, archive moves and interrupted Accept detection. Keep ambiguous prose between horizontal rules. Preserve case, punctuation and internal whitespace. Propose explicit supersedes targets. A newer entry, age over 90 UTC calendar days, title similarity ≥0.70 or a dead reference never independently retires anything. Check proposals by hand.
- Protect case-insensitive ruling/ADR types, Founder authors, promoted pointers across current and legacy agent stores and incoming KB references. Recognize KB paths and URIs, relative Markdown entry links and reference definitions, wiki links, historical `related_entries`, promoted stubs and explicit KB CLI reads (including both forms of the org option). Preview and locked apply use the same CommonMark parser. It resolves full, collapsed and shortcut references, folds case and collapses whitespace across lines, including labels in lists and block quotes. Decode character references and escapes in destinations before separating query and fragment and percent-decoding Knowledge paths. Resolve relative paths from `/orgs/<org>/kb/<reader>`. Protect all plausible local targets, even for unused or duplicate definitions, literal versus entity-spelled labels and ambiguous markup where React Markdown with GFM may differ. In addition, preview and locked apply scan each other active body for whole slug tokens. Normalize line endings, then repeatedly decode HTML character references and percent escapes until the text stops changing. A token is a maximal run of ASCII lowercase letters, digits and hyphens. A match protects the target even in ordinary prose. The plan maps each protected slug to a reason in `protection_reasons`, including `slug_token` for this fallback. Refresh older previews before applying. The supersedes field alone does not protect. Unreadable stores refuse. Check the promotion target under the same writer gates before opening or migrating memory. Protected selections are counted as skipped. Keep a single terminal LF on historical promoted pointers as part of the exact slug. New KB writes still reject it. Report legacy slugs ending in a newline and the literal GET collection names `search` and `stats` as protected. Exclude them from both ends of proposals and reject explicit actions involving them so a retirement always has an entry route. Reject repeated sources, self-links, cycles, chains, absent or retired survivors and unequal duplicate claims. Select at most 30 eligible retirements per cleanup. Above that limit apply refuses the whole batch. Select a subset, preview again, then rescan after applying.
- Under the DB then KB writer gates, revalidate the whole snapshot and preflight admission before effects. Keep awaits outside the synchronous SQLite lock. Each cleanup moves exact bytes to `kb/.retired/<archive-id>/<slug>.md` with a checksummed manifest. The slug remains reserved. Active projections exclude the entry. The old GET returns 410 `kb_entry_retired`, `survivor_slug` and `archive_id` without a body or new view. Follow the survivor. Edits may retain an existing supersedes field pointing to a verified retired entry. New links require an active target. Historical candidate mappings and view counts stay unchanged.
- Before the first manifest or move, apply checks each same-operator reversal payload and its canonical JSON. For each selected retirement, it also renders and checks the final active index with just that entry added back. This catches multiline matches across rows that become adjacent only on restore. It holds the shared database lock from audit ID prediction through the retirement commits. A resumed prefix keeps its original IDs. New moves use successive audit IDs and also check the null-ID form for recovery after an interrupted move. One match refuses the batch without any file, index or audit changes. Preview does not allocate or predict audit IDs.
- Restore uses `{"archive_id": "..."}`. Plan, apply and restore parse the same LF-normalized view of the whole file, including YAML fences. They require the exact slug in the header. Cleanup checks the selected files, parsed fields and original index for restore admission before accepting a plan. Verify the manifest, bytes, vacancy and current admission again at restore. A different operator, later secret changes or an audit ID allocated during recovery can change admission. Hash, admit, archive and link the original bytes. Match the retirement audit or recover an interrupted move as described below. Link the exact file without overwriting, commit the reversal and remove the retired file link. Keep the manifest for generation history. A repeated successful restore returns the original audit receipt. Ignore restored archive IDs when resolving a 410, even if an old file link remains. A verified move without a retirement audit still supplies its own 410. A subsequent retirement has a new archive ID.
- Import uses all pending candidates in integer ID order from completed dreams with matching authors. Missing or inconsistent origins refuse. Reconcile prior same-dream, same-body installations without a requested-slug stamp or with changed metadata before import. Compare bytes after the old writer’s header and separator, preserving leading blank lines and adding a final LF to the candidate only if absent. A different body at the requested name is an ordinary suffix collision. Apply the publication allocator and preflight above. Retain the original author, requested fields, creation time and key. Commit only status, actual slug and update time with each import publication audit. There is no new dream completion, memory credit, transcript or thread. The import digest includes existing archive hashes and the allocator reserves archived names. The projected cleanup actions are informational. Import considers active entries first and then candidates in ID order. A separate cleanup scans all active slugs in lexical order, which can reverse the projected survivor. Review the source and survivor of each pair in the fresh cleanup preview before applying it.

Malformed selections return 422 `kb_plan_invalid`, excess retirements 422 `kb_plan_over_cap`, drift or completed replay 409 `kb_plan_stale`, occupied restore 409 `kb_restore_slug_occupied`. A secret match returns 409 `org_secret_content_refused`. An unavailable secret store closes with 503. Dry runs make no KB, candidate or audit writes.

### Maintenance interruptions

There is no journal. Inspect the files, index, candidate rows and audit IDs before resubmitting the identical plan as the same operator. A 500 `kb_maintenance_interrupted` identifies the stage and committed prefix. A process crash can leave no response. Do not infer rollback or blindly generate a new plan.

| Last durable effect | Recovery |
| --- | --- |
| Empty generation directory before manifest creation | Retry may reuse the same empty directory. Symlinks or unknown contents block reuse. |
| Manifest created, source still active | Verify the generation against the same plan and continue its move. |
| Archive moved without audit | The source is absent from active files. The verified manifest still supplies the 410 survivor link. An unchanged plan can resume. If another write or a change in age flags makes the plan stale, use `kb restore ARCHIVE_ID` from the 410 for this move alone. After checking the manifest, exact bytes, vacant slug and current admission, restore commits the original operator’s retirement and the restoring operator’s linked reversal together. It neither runs remaining actions nor writes a cleanup summary. Preview again before further cleanup. |
| Imported file without row commit | The file is active, its candidate pending. Reuse the matching dream, requested slug and exact body through the shared writer. Commit the original row and audit together. |
| Earlier actions committed, later action or summary failed | Preserve earlier audits. Recheck the prefix and complete missing work only. An existing completion summary prevents replay. |
| Restore audit failed | Remove the newly linked copy if still identical to the archive inode. A crash can leave both links. Preserve both and reconcile with the audit before operator repair. |
| Restore committed but unlink or index replacement failed | Retry the same archive ID. Verify the reversal and any remaining archive link against the recorded hash and active inode before unlinking. Preserve conflicting files for reconciliation. Repair a missing or stale index from current active entries without reinstalling archived bytes or repeating either audit. |
| Index replacement failed | Inspect active bytes and run `kb reindex`. An index is a derived projection. |

The [bounded model](formal/kb-maintenance/KBMaintenance.tla) checks at most one unaudited action, no duplicate installs and no premature or duplicate summary for a three-action run with arbitrary interruptions. A known reversal match at initial validation leaves all counters at zero. The model covers a restore after completion and an isolated reversal that settles only the outstanding move. Unlink and reindex can retry after that commit without another reversal or a cleanup summary. It assumes a serialized, revalidated plan and atomic row commits. It does not model disk corruption, authority, concurrent external writers or liveness. Run TLC v1.7.4 from the model directory with `-config current.cfg KBMaintenance` using the [formal tools instructions](formal/task-lifecycle/README.md).

## Audit And Token Usage

Each decision uses the actual `DREAM-NNN` as audit scope and permanent ID
as agent. The allow-list is `reason`, `local_date`, UTC `window_start` and
`window_end`, `counts` and `thresholds` (each with `completed_tasks` and
`memory_writes`), `daily_cap`, `used_before_batch`, `remaining_before_batch`
(floored at zero), and `rank` (one-based for qualifiers including overflow,
null otherwise). The timestamp records the write. No bodies, slugs, evidence,
task references, paths, exceptions or proposal data. A later termination
skip is a separate lifecycle event.

- `dream_scheduled` or `dream_skipped`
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

Focused offline checks in `scripts/test_memory_payload.py` and `scripts/test_dream_scheduling.py`:

- `OrgConfig` parses valid `dreaming:` config.
- Invalid schedule times and timezones fail clearly.
- Legacy filters in YAML, stored settings and API updates cannot restrict candidates.
- Scheduler inserts at most one dream per `(agent, local_date)`.
- Startup catch-up runs only today's missed dream and never replays old dates.
- Normalized success boundaries, rolling 168-hour first window, enabled counts,
  durable cap, startup rollback, two-org loop isolation and audit privacy.
- Settings seed, defaults on missing row, strict validation and partial saves.
- Dream callback validation rejects malformed payloads.
- KB candidate `body_path` expansion happens in CLI, not daemon.

Daemon/route tests:

- Dream completion writes transcript, learnings, candidate rows, audit rows, and status.
- `founder_thread.needed=true` creates a founder-only thread.
- `founder_thread.needed=false` does not create a thread.
- Failed and timed-out dreams do not advance the successful window.
- Startup recovery marks stale running dreams failed.

Historical integration scenarios (suite remains skipped under THR-243):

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
