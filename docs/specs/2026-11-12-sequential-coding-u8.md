# Sequential Coding U8: common Workflows journey and task integration

> **THR-436 update.** Current [preset availability and retained history](../agent-guides/contracts/reusable-workflows.md#withdrawn-preset-history) supersede any Draft → Review launch or registration guidance here. Original evidence is preserved.

> THR-336 msg472 current precedence: Setup has only Allow/Disable and no Save
> prerequisite or role editor. Settings@2 contain definition, limits and admission
> plus format; API-only Save@2 sets caps. Save@1 PUT refuses409
> `sequential_settings_format_retired`; historical @1 reads remain. Every fresh
> launch supplies all roles; run detail shows pinned assignments. The original
> binding/editor descriptions below are historical. See the
> [current contract](../agent-guides/contracts/reusable-workflows.md#r2-unit-a-saved-defaults-and-new-run-admission).

Current R2 unit (b) addendum: @2 discovery/compose remain read-only; public
admission, source continuation and initiator-owned recovery are supported through
an eligible manager task's genuine completion callback. @1 bytes and historical
source-terminal semantics remain frozen. Draft→Review registration remains
undelivered. [Current Start@2 contract](../agent-guides/contracts/reusable-workflows.md#r2-unit-b-start2-admission-and-continuation).

> R2 unit (a) supersedes U8b's read-only admission and no-admission-control scope
> below: Setup now has separate Founder-authenticated Allow new runs / Disable
> new runs controls. Save never starts work and preserves current admission
> (first Save initializes Disabled); Disable affects only fresh admission and
> preserves already-admitted runs' immutable pins. Public Start@2 admission/continuation
> is supported by R2 unit (b) above; Draft→Review remains unavailable. See the
> [current R2 setup/admission contract](../agent-guides/contracts/reusable-workflows.md#r2-unit-a-saved-defaults-and-new-run-admission).

> S7a annotation: for new generic @2 runs, U8's singular @1 task/run views are
> superseded by additive plural/versioned reads. See the [current S7a contract](../agent-guides/contracts/reusable-workflows.md#s7a-additive-founder-read-projections-2).
> @1 remains explicitly historical and readable with its original bytes and
> Final redaction. This document's delivered U8/UI and original-save recovery
> history is preserved below; S7b owns generic UI adoption and bilingual copy.
> @2 read hooks share the @1/original-save per-QueryClient/org admission
> generation and abort set: a 403/404 blanks all sequential cached projections
> and rejects pre-refusal responses/receipts. Finite 409 unavailable bodies are
> evidence failures, not access refusals; positive-absence exceptions stay intact.
>
> S7b annotation (plural views): the Workflows Runs list, run detail and Task
> banner now read only the S7a @2 projections. Every source/initiator/carrier/
> visit run link is listed in the projection's stable run-ID order, never
> collapsed to one. @2 runs show Running/Held/Finished, separate progress and the
> terminal outcome only when Finished; Held always shows its localized finite
> cause (`declared_edge` = agent-declared hold) with the original event/node/
> visit. Outputs, outcomes and findings are labelled agent-reported; the
> engine-authenticated label covers only native identity and terminal/outer
> digests. @1 runs carry an explicit Historical label and the unchanged U8 @1
> view (including R-M3-6 redaction) inside a history wrapper; Setup and @1
> original-save custody are unchanged. See `docs/agent-guides/web-and-cli.md`
> "S7b generic Workflows UI".

> Status: current design; U8a (read/journey half) delivered in source by TASK-15582 and corrected by TASK-15587 (TASK-15583 findings: access fencing, single-snapshot banner, R-M3-7 exhaustion, PRD F6 freshness) and by TASK-15595 (TASK-15588 finding: nested admitted-definition read states). U8b (Setup editing/Save custody UI and the Settings → Coding redirect with original-save recovery) delivered in source by TASK-15605, unsplit. U9 delivers the host Setup pointer repair and atomic reviewed-v2 public fresh-start cutover/old fresh @1/@2 refusal in source (TASK-15624; see the [U9 spec](2026-11-12-sequential-coding-u9.md)). Deployment and execution acceptance remain separate.
> Current Source: docs/agent-guides/web-and-cli.md § U8a and § U8b; web/ARCHITECTURE.md § Sequential Workflows (U8a/U8b)

THR-336 / ROOT TASK-15165. Plan rev3 TASK-14461 §U8 as re-scoped by R-M2-1
("U8 unchanged … three mandatory design corrections as locked requirements; no
readiness/duty-access panel"). Product authority: PRD v1.0.4 Shared Artifact
`product_lead-2026-11-11-workflow-mechanism-prd-v1.0.4.md`, SHA256
`96925395de4e44cc5c1570deb512ec843fcfd72c0b3eaeff0423c00b58a07bb5`, and Founder
THR-336 msg131 ACCESS-1. Source delivery is not deployment or acceptance.

## U8a split, declared before edits

U8a is the whole read/journey half in one PR; no smaller split was needed.
Frontend only: no backend, daemon route, schema or OpenAPI change. The UI uses
only the six merged U7a GETs through the existing provider hooks.

## Routes and views

All routes are under `/orgs/:slug`; all are read-only except Setup (U8b). The Sidebar adds
**Workflows**; the AppBar title follows it.

| Route | View |
| --- | --- |
| `workflows` | Definitions: every stored definition version with its description, role/node counts and an Inspect link |
| `workflows/setup` | Setup (U8b): current repo-free default agents of the latest stored version; save custody below |
| `workflows/runs` | Runs: state, counters and real source/active task links (the U7 run list has no node field, so no node name is shown) |
| `workflows/definitions/:definitionId` | Exact stored version: pins/digests, definition-ordered nodes with role, responsibilities, inputs, output, checks and outcome edges; roles, limits, run inputs, terminal conditions |
| `workflows/runs/:runId` | Run detail: admitted-version link, settings generation, counters, source/carrier task links, run state, request/inputs, fixed assignments, process, recorded assessments and finalization |

A run's definition link always opens `definitions/{run.definition_id}`, its
admitted version. All fixed-history readers are unchanged.

## Recorded facts only

Node layout, roles, responsibilities and outcomes come from the admitted
definition text. Visits are grouped under their node in ordinal order with their
real task links; a node without a visit says **Task not created yet**. A
completed run says there is no active node. Requests, inputs, findings and
outputs are agent-authored text shown verbatim. Principals are permanent IDs.
Unknown state/outcome/cause tokens are shown verbatim, never reinterpreted.

The three locked design corrections:

1. **Exhaustion.** Derived from the R-M3-7 RunDetail facts `effective_limits`
   (L: the reducer's definition ∩ original settings ∩ admitted StartCommand
   lower-limits intersection) and `reducer_counters` (R: the last transition's
   `after`), never from the settings-snapshot `limits` or the database event
   count. A held run's held, selected visit V with a recorded outcome that the
   admitted definition maps to a `next` edge, no later visit and no observation
   hold is exhausted when the reducer's limit check holds on its pre-transition
   counters (R with one event fewer): `visits ≥ L.max_visits`, `events+1 ≥
   L.max_events`, or for a counter-consuming return `returns ≥ L.content_returns`
   or `epoch ≥ L.max_content_epochs`; or R was already outside L. A return whose
   epoch advanced (R.epoch > V.epoch) was a required-input hold instead. A return
   ceiling shows "revision allowance exhausted"; a visit/event ceiling names that
   limit. The target node says **No further {role} task was created** and the
   state section shows the effective allowance with the token `limit_exhausted`
   labelled as derived, because `Decision.reason` is not stored. The reducer
   evaluates settlement/output-evidence holds before limits with the same counter
   shape, so such a hold coinciding with a satisfied limit check cannot be told
   apart (stated limitation). A successor is described as created only when its
   visit/task exists. Any other held run without an observation hold says the
   cause is not included in this view.
2. **Assessments.** Every visit keeps its recorded outcome and findings: an
   approval stays Approved for its content revision, QA Revise stays Revise with
   its findings and is never relabelled PASS. "Recorded assessments and
   finalization" lists the latest recorded outcome per assessment node with its
   visit/revision; a queued/running/waiting finalization visit is a separate
   "final rechecks pending" fact that changes no assessment.
3. **Reviewer.** The reviewer binding is labelled as this run's own selected
   independent reviewer. The organization's legacy `reviewer_agents` list appears
   only as a separate authority-dependency note. No U7 GET returns that list and
   the setting has no browser control, so no value or link is shown and it is
   never the source of the assignment.
   *Addendum 2026-11-14 (Workstream B3, TASK-16030), scoped to this item:* the
   generic `reviewer_agents` setting is now editable in Settings ▸ Organization.
   That does not change this view: the workflow reviewer is still independently
   selected per run, the generic list is still never its source, and this run
   view still shows no value or link for it.

The task-detail banner (`shared/workflows/SequentialTaskBanner`) uses the task
link only to select the run id; its state badge, relationship, version link and
headline all render from ONE accepted run-detail snapshot through the shared
presentation, separately from the task's own status. Before that snapshot is
accepted it shows a single loading line.

## Access, view-only and late responses

U7 GETs expose no configure permission and U8a renders no configuration or run
control (no Start, Retry, Reassign, Merge again, Cancel, repository selector).
Every permitted view is therefore view-only and says so. A 403/404 refusal on
ANY sequential read (AC11) bumps a per-QueryClient, per-org admission generation,
aborts every in-flight sequential read of that org, and blanks every cached
`workflow-sequential` entry of the org — including the task-link read that holds
the run, definition pin and source/carrier/visit links. Sibling entries carry a
fixed access-fence refusal; a read started under an older generation throws
instead of caching its late success. Nothing is shown again until a read started
after the refusal succeeds (Refresh, remount or focus refetch). The page or banner
shows the fixed denied message and discloses no run id, task link, request,
output or finding. Query keys include org and selection; reads abort and are
evicted on unmount, so a late response for another org/selection cannot render.

PRD v1.0.4 F6: a network refresh failure (a transport failure with no HTTP
status) keeps the last state loaded in this mount visible with a freshness
warning and a Refresh button; background refetches no longer hide loaded data.
Other HTTP failures keep the error view. The warning is visibly distinct from the
denied message, and a refusal still evicts and gates strictly as above.

This applies to every read a view depends on, including the nested admitted-definition
read that run detail and the task banner use for the process, the next-step/exhaustion
explanation and the assessments (TASK-15595). When only the definition refresh fails
on transport while the run and task-link reads succeed, the retained definition and
everything derived from it stay visible with a freshness warning; its Refresh
refetches the failing definition read. When the definition was never loaded in this
mount, fails with a non-refusal HTTP error, or cannot be shown structurally, run
detail states that the original admitted definition is unavailable (with the raw
diagnostic and Refresh) instead of silently dropping the process and assessments,
and the banner states that the next step and any limit explanation cannot be shown.
A 403/404 on the definition read fences the org exactly as any other sequential read.

## U8b Setup and Settings → Coding (TASK-15605)

The original U8b delivery scope below is historical; R2 supersedes its admission
control exclusions as described above.

Declared before edits (output/TASK-15605/assumptions.md): one PR, no split, frontend
only, no backend/route/schema/OpenAPI change. Setup uses only the U7a definitions and
settings GETs and the U7b settings PUT, original-operation GET and provider custody.

- **Scope.** Setup edits the CURRENT configuration of the catalog's definition identity,
  pinned to its latest stored version (no historical version selector). One row per
  definition role, value = permanent agent ID; the existing agents list is advisory and
  the server decides eligibility. Client checks block only incomplete or non-independent
  bindings (definition `independent_of`). Limits and admission are shown read-only; the
  command carries the saved limits (definition limits on first save). There is no
  admission/enable, repository, Start, Retry, Reassign or Merge-again control.
- **Not configured.** The settings GET returns 404 `sequential_settings_not_found` when no
  generation exists. On that read only, that exact code is a positive "nothing saved yet"
  fact: it discloses nothing and does NOT trigger the AC11 org fence. Every other 403/404
  on any sequential read keeps the U8a fence; F6 applies to the settings read.
- **Save custody (PRD F7, AC10).** Pending: the provider fence freezes one key/body; edits,
  Save and Discard are locked in render and handler; repeated clicks send nothing.
  Definite refusals release the fence: generation-stale/operation-conflict shows
  "Configuration changed elsewhere", re-reads current separately, keeps the draft and blocks
  Save until explicit "Continue from current configuration" (rebases expected_generation,
  keeps draft values). The conflict records the refused expected_generation; Continue is
  enabled (control AND handler) only for an independently read generation newer than that
  basis (operation-conflict: not below it) and never below the known committed generation.
  Until then the draft and the conflict lock stay (Discard keeps the lock), the copy says a
  newer configuration has not been read yet instead of offering the older read, and a
  Refresh re-reads current settings (TASK-15610). Continuing an unedited draft takes the
  newer read itself; other definite codes show "Not saved" with the code and keep the
  draft. Uncertain: "Last confirmed" (current read) beside "Your original save" (frozen
  command) and only the read-only "Check original save"; absent (404 operation_not_found)
  or error stays uncertain and locked; a matching receipt releases the fence and is shown
  as the confirmed generation, distinct from a newer current read, which is never
  overwritten. A direct success shows its receipt the same way. The lookup runs under the
  same org admission policy as the shared sequential reads (TASK-15608): it joins the org
  generation and abort set; any 403/404 other than its exact 404 operation_not_found
  refuses the whole org (fixed denied state, every sequential cache entry evicted) while the
  original uncertain key/body stays held; a receipt arriving after a sibling refusal or a
  generation change is dropped and never releases the fence. Nothing ever authorizes a
  resend. The committed generation (own receipt or confirmed lookup) is a hydration floor:
  a current read older than it never replaces the editor or its expected_generation, the
  submitted values stay until a read at >= that generation arrives, and the receipt panel
  compares ordinally (older current read = "not yet refreshed", only a higher generation is
  "changed since"). The receipt is never written into the current-read cache. Drafts and lookup outcomes
  live per QueryClient per org (never persisted), so navigation, org A→B→A and locale
  changes keep draft, lock and original key/body without a request.
- **View/configure.** U7 exposes no configure-permission projection; the existing Founder
  bearer is offered editing and a PUT refusal (e.g. 403 `sequential_authority_denied`) is a
  definite "Not saved". A denied read shows only the fixed denied note (no bindings, no
  editor, no custody panel).
- **Settings → Coding.** The historical repo-bearing editor is replaced by a pointer to
  Workflows → Setup. Its send fence was provider memory only and nothing in the new bundle
  can create one. Cleanup B retires the old settings HTTP transport and its
  original-key lookup. Historical rows stay dormant; no command is converted,
  re-keyed or resent, and old admission does not
  transfer. U9a repoints both the retired legacy Coding tool operator prompts directly to
  `/orgs/ORG/workflows/setup`, describes repo-free defaults and separates historical
  host preparation from sequential install/registration/admission. The historical
  guided setup does not install sequential storage or make its catalog available.
  U9b still owns the atomic public cutover; see the
  [operator runbook](../operations/sequential-coding-cutover.md).

## Copy

All new app copy ships in the typed en and zh-CN catalogs (`seqwf.*` including
`seqwf.setup.*`, `settings.coding.moved.*`, `shell.nav.workflows`, `shell.title.workflows`). Chinese uses **执行轮次** for a
node visit, distinct from 版本 (definition version) and 内容修订 (content revision).

## Evidence limits

Fixture-backed screenshots (existing screenshot-harness createServer + mock GETs)
establish rendered UI behavior only, not V3 persistence/progression. Python units
and web Vitest are retired; no test was added. Required automated checks remain
Source Boundary Lint and Web Lint (Node 24).
