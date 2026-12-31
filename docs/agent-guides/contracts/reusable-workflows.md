# Reusable workflow contracts

## Readable run IDs (THR-336)

Run projections, source-run headers, plural Start@2 receipts, task briefs and initiator
notices display `RUN-<rowid>`. The number is the SQLite implicit rowid of
`workflow_seq_runs`, read explicitly as `rowid AS run_number`; the original run
INSERT allocates it atomically with admission. Exact start replay inserts no
second run and allocates no second number. Existing rows derive the same display
without a schema change, migration or backfill. Numbers may have gaps.

Singular Start@1 (legacy Coding v2) keeps its initial completion receipt as
callback acceptance only: its run row is created later by the committed-result
consumer. Admission and receipt timing are unchanged. Once created, these runs
show the same readable ID in run views, CLI run/source-runs reads, Web, wake
notices and step task text. Plural Start@2 receipts and completion CLI output
include `workflow_runs` entries with `run_id`, `run_number` and `display_id` at start.

This label is display-only. The deterministic `seq-run-<sha256>` remains the
identity for lookups, operation keys, callbacks, controls, waits and journals;
the Web UI keeps that identity selectable beside the readable label. Never use
a RUN number to address a workflow operation.

**Load-bearing invariant:** never VACUUM the org database or rebuild
`workflow_seq_runs`; implicit rowids without an INTEGER PRIMARY KEY can change.
Runs are never deleted. Metrics-store VACUUM uses a separate database and does
not affect these numbers.

THR-336 cleanup B disconnects the old Coding start decision, callback,
progression, cancellation and rediscovery mounts. Singular starts accept only
`workflow-sequential-start@1`; unsupported formats refuse before persisting a
result. Generic Start@2 admission/continuation and current sequential callback,
notification and cancellation custody remain with their original owners.
Dormant old rows grant no operation; sequential original pins and uncertainty
remain intact. Ordinary cancellation authenticates the retained complete workflow reader
in the same locked interval as the ordinary ancestor guard and task mutation. Structurally unreadable
storage refuses with HTTP409 `sequential_cancellation_reconciliation_required`,
unchanged database, no wake and one categorical log without private bytes or a
traceback. Malformed definition validation belongs to current sequential owners;
the retired Coding guard and its error code are removed.

Founder cancellation keeps that HTTP409 code and adds `cause` and the integer
`journal_bytes` charge at all four reconciliation catches (descendant discovery,
mixed cancellation, selected sequential cancellation and the ordinary ancestor
guard). Causes use `sequential_refusals`' closed list: `root_journal_exhausted`,
`call_budget_exhausted`, `call_deadline_exceeded`, `native_obligation_unsettled`,
`history_allowance_exhausted`, `history_invalid`, `authority_unavailable`; anything
unlisted is `unclassified`. The same safe fields appear in the categorical log
and the existing CLI error display. No exception text, exception class name or
authority code is emitted. This diagnostic changes no catch, rollback, control
publication or containment permission. Code-only clients remain compatible.

Keep a cancel reason to 512 characters or fewer; a longer one can be refused,
then send a shorter one in a new source session or use Founder cancellation.
The parser still accepts up to 16,384 characters. Longer reasons work when the
existing native read ledger has room; exhaustion refuses the whole cancel with
`call_budget_exhausted`, changes nothing and preserves every proof. The native
32,768-step / 16 MiB ledger is cumulative over the original start batch and
this run's earlier result-owned controls, reasons and supplements. This is an
existing limit, not a new parser restriction. The eligible per-run allowance
leaves covered-cancel room against run-owned growth. The shared journal, clock,
invalid history and authority can still refuse a cancel whole.

On positively recognized owner-indexed F+Coding schema2/ownership2 storage,
pure engine-2 cancellation and its original-owner tail use the same targeted
selection as J. Other layouts and retained owners keep the complete reader.
Periodic terminal-source settlement can close a Held run without clearing the
source's unknown native owner or rebuilding a lost proof. Exhausted retained
completion-audit recognition preserves its typed `call_budget_exhausted` cause;
it cannot become an ordinary non-match, even if a failed reservation left credit.

Result-owned control HTTP409 responses also add the same safe fields while
preserving their existing code and status. The terminal-source fence,
cancellation tail, original proof settlement and sweep report the same closed
cause/count without changing which exceptions propagate or are contained.
Each engine-2 cancellation-tail run rechecks and finishes in its own admission
transaction, with fresh counters and a deadline started after its writer locks
are held. A later run's refusal preserves earlier committed finishes and their
inbox entries. Run-owned history replay remains complete.
unclassified never enables containment. The existing task cancel error and
run-state detail display these diagnostics in English and Simplified Chinese.

Generic run detail adds nullable latest_refusal: {cause, journal_bytes}.
It is process memory only, bounded to256 run entries per org/DB object, lost
on restart, and superseded when CAS/state/progress/active visit changes.
It creates no workflow row or event and is never consulted by a decision.
A diagnostic evicted from memory is absent; it is never reconstructed as proof.

The bundled [workflows skill](../../../runtime/skills/bundled/workflows/SKILL.md)
owns agent operating procedure: choosing workflows versus chains, discovery,
explicit launch assignments, composition/submission, node reports and initiator
Held recovery/completion. This contract owns ABI, invariants and original-binding
history; those historical sections do not select a current agent's lane.

For disposable agent callback payloads use `"${TMPDIR:-/tmp}/payload.json"`,
expanding it before a file-tool write. Task-bound launches and jobs already
receive workspace task scratch. Unbound thread turns keep the default
environment with no new directory or cleanup. This convention changes no
private executable venue or explicit isolation recipe below. See
[temporary storage](../agent-executors-and-permissions.md#task-temporary-storage-thr-307-seq430)
for database data, browser profiles and the short Unix-socket fallback.

THR-336 cleanup removes the old v1 built-in registration call/writer. Current
sequential registration selects catalog definitions and indexed current settings
on eligible orgs; compatibility keeps `read_write_history` and its full selected
settings chains, including orphan-sensitive settings, with empty run/source roots.
Its native census, reservation and target/delta checks remain.

The mounted load and cutover readers no longer reconstruct the retired
initial-draft, submission, author-handoff, revision or review dispatch graphs.
Positive rows in those operational families refuse as
`workflow_document_data_unsupported`; they are never treated as empty or drained.
Canonical dormant DDL, schema markers, cutover history, generic source byte/digest
and foreign-key checks, current ownership and the sequential readers remain.
For admitted sequential runs see [withdrawn preset history](#withdrawn-preset-history).

Mixed cancellation no longer mounts the retired Coding or document inner
writers. The selected closure must contain only ordinary or current sequential
owners before any native mutation. Source/target certificates, same-snapshot
absence-or-complete fallback, original ledgers and deadlines, reverse-dependency
checks and opaque native-owner capture/handoff retain their existing custody.


THR-336 cleanup B detaches the old Coding setup/import/mapping/queued semantic
loader. Complete current reads instead retain generic dormant source byte/hash,
storage-class, marker and FK/link integrity, and refuse positive old operational
data. Dormant seed rows are neither rewritten nor deleted. Current sequential
source recognition and native completion-audit equality keep their existing
providers, same-snapshot proofs and original retained allowance. The complete
fallback, A-schema/C-selected charges, cumulative counters, deadlines and SQL
hook restoration remain unchanged; uncertain or positive references never become
an EMPTY certificate or receive fresh credit. This source change grants no live
migration, settings, admission or execution authority.

## Retained storage and preservation after cleanup B

The retired offline storage runbook and Coding v1 packaged resource are removed.
Dormant stored seed bytes, SQL tables, original rows/rowids and admitted-run pins
remain untouched. The packaged definitions are Coding v2 and v3.
C22 (now selected as `--sequential=hashes`) owns their fixed resource hashes plus both retained example hashes.

Only the positively fresh POST `/orgs` owner creates final-v2 storage and performs
physical target validation. Existing-org startup validates without installing
or upgrading. Complete readers retain all FK/domain checks and the original
A/B/C row, byte, traversal and SQL allowances, cumulative retained L allowance,
five-second deadline and ten-second all-org startup envelope. Selected catalog
and fresh-creation readers keep their separately documented original contracts.
No old operational grammar is reconstructed or accepted as empty.

The pending storage layout is a second exact layout under the unchanged marker `2`.
Fresh creation includes the key-only `workflow_seq_pending` table, two inbox /
consumption triggers, unfinished-run indexes, run-leading evidence/output/outbox/
inbox indexes and a retained-kind ownership index. `SequentialLayout.pending`
reports successful recognition of the complete new shape; any partial, extra or
altered workflow object refuses. Existing tables and row meanings are unchanged.
All installed readers recognize the old and new shapes without installing either.
The pending primary key is `(initiator_task_id, notification_id)`, WITHOUT ROWID,
with a composite inbox FK. Plain inbox INSERT adds a key; plain consumption INSERT
deletes exactly one key and aborts if it is missing. Rollback includes both tables.
Complete validation requires pending = inbox minus consumption in both directions;
retained readers without a complete enrolled inventory check the key differences
directly. The immutable inbox, delivery, consumption and receipt rows retain custody.
Cutover and downgrade blockers count that immutable history; derived pending keys
add no second obligation or blocker.
No workflow index is added to native `tasks` by generic startup. Existing UNIQUE/
primary keys supply engine-1 lookup and list keysets; live-child lookup can be driven
from the bounded join ids.

PR2's per-run core selects the new reading only on the exact pending layout
after two indexed operational questions exclude engine-1 runs and retained or
unsupported work. Admission and dispatch share that choice only within the
original transaction; the next transaction asks again. A refusal never selects
another reader. Explicit run-owned
writes replay the addressed run in full, validate its original 1–8-command batch
separately, and read every original batch command's pinned definition, settings and receipt. Native metadata
discrimination keeps its original checks and limits over that run and batch.
Controls replay the addressed run once at the end of their transaction; any
refusal rolls back the whole control. Before overwriting running progress,
active unbound visit state/selection or a replacement visit counter, narrow
checks preserve the damaged-column refusal that final replay would otherwise
lose. Immutable history remains visible to that final replay.
Each own inbox row has point consumption/pending equivalence checks; source
delivery, consumption and receipt history is outside run replay. Other runs'
events and old settings generations no longer veto that run's write. Complete
org/task/mixed readers retain their existing validators.
PR3 narrows eligible Setup/settings/registration as described below; compatibility
keeps the original complete readers. Eligible source delivery validates its
complete page of at most 32
notifications; consumption and receipt replay validate the complete delivered
page and consumed set by exact keys, across runs. They have no cancellation
reservation. Pending keys are checked against inbox and consumption before
delivery; disagreement emits a source-specific workflow_pending_integrity log
event and refuses that delivery. Source-outer publication validates only the
current original result batch. Eligible source questions now use unfinished
members, addressed members and the bounded pending/delivered notification page. Eligible SQL-meter scopes share native journal data by root and exact
stored text on one connection and open transaction. Closure, ancestry, current
native identity, receipts and owner checks still execute at each reference.
The native control-row SQL writer invalidates all positive and negative copies
before journal Save, control creation/update or release-marker update; the next
reference acquires, decodes and charges again. Native editable rows receive a
private copy. Scopes without an elected eligible meter retain independent reads;
complete/retained readers keep their original accounting. Shared acquisition
preserves type/length gates for every native control cell. A large journal can
still refuse a cancel whole, with proofs and all rows preserved; only original
clean closure can make that retry fit, and unknown entries may prevent it forever.
Flat source questions and the per-run history allowance are delivered on the
eligible pending layout. Eligible run-owned writers now use independent OWN
reads and unchanged reserves. Classic writers check cancellations independently
after their existing reads. Neither path sets a run-count admission limit.
Pending compatibility mode still sums reserves. All budget constants stay fixed.
Fresh initialization creates the pending layout. Existing classic orgs stay
on the classic layout. There is currently no supported upgrade path to pending.

### PR3 D38 light attachment

Inside the unpublished `OrgState.load` owner, each named schema consumer first
recognizes the exact whole layout, then asks D1's indexed operational question
in that same snapshot. Old layout, any engine-1 run (including completed runs),
any retained-family ownership mark, or positive unsupported operational work
retains the complete path and cap. Dormant catalog seeds are not operational work.
The original complete reader, result/refusal categories and allowances remain
the compatibility owner; schema recognition authenticates no data inventory.

Eligible load seams explicitly request `SchemaCertificate`, a distinct frozen
type containing only recognized layout dimensions. It has no `retained` or
Coding/queued inventory, and is never reconstructed from complete certificate
reuse. Schema reads are fresh; complete compatibility reuse retains its original
snapshot/bookend fences. Team-move installation and naming admission consume
schema success while retaining their own native/schema checks. Ownership
installation requires already installed ownership2 and performs no initialization
or backfill from this certificate. Cutover still validates its local marker/events
and actual pre-enable work; its load-only readiness/drain interpretation uses
D1's positive exclusion of retained work, without a whole-org FK/orphan scan.
Public cutover, downgrade and all non-load safety readers remain complete.

Supported @2 row damage does not stop eligible attachment. Every action still
checks the owners it touches locally and refuses its affected operation. The
report-only logical audit records untouched defects; its findings are never an
attachment, admission or action gate. Existing orgs are never upgraded here.

After successful attachment, the existing integrity monitor schedules exactly
one asynchronous bounded logical cycle for a load that used a schema certificate.
Initial attached orgs are handed to it when the app lifespan starts; dynamic
attachment hands off only after its native intervals and queue publication finish.
The unscheduled request does not consume the daily date. Repeated handoff of the
same attachment is inert; worker failure stays a report, never an attach gate.
Original helper/process custody, checkpoint lock and page budget remain unchanged.
There is no new scheduler/config key or workflow write.

Generic install-time physical integrity primitives and daily I1b advisory checks
remain with their current owners; inline physical checks stay removed under
[I2](../../specs/2026-11-14-automatic-workflow-setup.md#i2-load-and-revalidation-policy).
The cooperative org fence remains advisory exclusion, with stable lock files;
unknown native ownership is never clearance. Existing backups, private receipts,
original custody and uncertain effects stay preserved. Even empty installed
schema2 requires compatible code: no old-code-only downgrade, automatic restore,
DROP, live rewrite or destructive migration is authorized. Admission controls and
[backout/drain](../../operations/sequential-coding-cutover.md) keep their existing
owners and operating-authority requirements.

## Withdrawn preset history

THR-436 withdraws Draft → Review (`release/happyranch/draft-review@1`,
engine 2, ABI @2). No package ships or registers it. Fresh Setup, authoring,
Start@2 and prompts omit it. Authoring detail returns 404 `workflow_not_found`.
Explicit start selection and fresh completion return 409
`sequential_release_unavailable`, including a stale composition or one member
of a mixed batch. The entire request refuses before any allocation or
notification consumption. A prior result without admission grants no right
to start. New Save@2, Allow and Disable return 409
`sequential_definition_conflict` even for a retained Allowed generation.

The registrar leaves installed records alone. No synthetic Disable, migration
or retirement row occurs. Authorized Setup by ID, original settings, operation
and run reads, exact committed replays and already admitted work retain their
original facts. Keep unresolved operations bound to the original key and body.
Coordinate all writers before relying on withdrawal. An older writer with
the package can admit work again from retained Allowed settings.

History authenticates Draft v1 from the stored canonical definition and the
fixed pin in `sequential_release.py`. The identity and version, ABI pins,
2,470 canonical bytes and 2,471 source bytes including one LF must match the
pinned digests. The canonical definition ID stays reserved even if an older
installation stored the exact pin under another ID. A conflict fails closed
without rewriting the installed rows.

Run views use that verified pin for the Draft and Review titles and choices.
The legacy Coding transport, journal and local Final continue to reject its
digest independently of discovery. These reads and checks need no package
lookup. The following behavior applies only to admitted historical runs.

The graph has two mutually independent worker roles, `author` and `reviewer`.
`draft` emits an addressed immutable UTF-8 `document` (at most 1,048,576 bytes),
then `review` emits a canonical JSON object `document_review` (at most 49,152
bytes). `APPROVE` finishes `document_approved`; `REQUEST_CHANGES` consumes the
**target draft** revision allowance and invalidates dependent selections.
Correction findings are attributed only through callback@2 `findings` strings;
a JSON report alone supplies no downstream attributed findings. `REVISE` is
undeclared and holds as an unknown outcome. `BLOCK` holds for the initiator without automatic retry.
Document quality and the review's claims/evidence are agent responsibilities.
The engine verifies bytes, selections, declared outcomes and native settlement.

Authored root limits are 16 visits, 4096 events and 2 recoveries; each node has 2
revisions, 3 attempts and 1 recovery. Original settings and run limits may
be lower. Two returns are possible under authored bounds. A third meets
both revision and attempt exhaustion. A lower draft revision limit 1 holds on
the second return before attempts 3. Retry/rebrief/reassign/cancel never reset
original limits or spent history. A run return, including the last run, never
completes its source or releases an ordinary chain/fanout parent. The source's
later genuine done after all dependencies drain owns completion. Only the
recorded initiator wakes; no Founder thread notification is added.

### Shared admission and reader limits

For eligible releases, discovery can report `sequential_definition_not_registered`,
`sequential_settings_absent`, `sequential_settings_disabled` or
`sequential_assignments_unavailable`. Composition is advisory. Fresh admission
rechecks latest settings and assignments atomically. Committed replay preserves
original receipts and pins before later eligibility checks. Neither recovery
nor new runs renew wider-goal allowances.

Native decision parsing uses the supplied reader ledger's original traversal
allowance: 65536 for the sequential reader and 32768 for Coding authority.
Prechecks reserve on that same ledger before the next operation. No parser
creates a replacement allowance or raises these ceilings; byte, SQL
and deadline bounds remain unchanged.

The retained Coding reader's internal traversal ceiling is 32768. The former
16384 ceiling could reject an ordinary mixed Draft/Coding Start@2 callback
during complete post-write validation: the R2 pilot's 6682-byte native decision
needed 19293 steps including retained schema/history. The same finite ceiling
applies to admission, reopen and cancellation readers; parsers never replenish
it. The 8192 candidate, 16 MiB retained-byte and 1 MiB value bounds, sequential
65536-step ceiling, and all pinned run limits are unchanged.

The earlier document-review service stays retired, including human signing,
staging and claim transports. Source checks alone cannot prove installed
wheel contents, provider behavior, review quality or live operation.


## R2 unit (b): Start@2 admission and continuation

B2+B3 now supply **@2 admission supported** through the genuine ordinary-task
completion route. Discovery/composition remain read-only. An eligible executable
same-team manager uses its own current task/SID, including a thread-originated
source or existing wait set. GET `/api/v1/orgs/{slug}/workflows/sequential/start-context/v2?session_id=SID`
returns active generic packages and verified org heads, including Disabled
entries with their availability cause. Page with `&index=1`, then pass
`&after=next_after` until null. The first page includes active release pins.
Each page examines one custom identity, so a retired head can yield an empty
page with a continuation. Use `&definition=identity@version` or repeated
`&definitions=identity@version` for one to eight distinct selectors instead
of index mode. The composer deduplicates the read and keeps every launch.
Stale, retired, oversized or changed selections refuse the whole request.
A custom role also carries its node_id, title and revision ceiling. Only
the current Allowed pin is startable. It exposes `availability: admission-supported`, `unavailable_cause: null`,
`remaining: null`, `remaining_cause: native-per-run-bounds`; discovery reserves
nothing. It lists only the SID's stored delivered IDs, without resnapshotting.
The closed context preserves full package/registration pins, roles/responsibilities,
required inputs and finite definition-unavailability causes. `assignments` is
`explicit-required`; each role has `role`, `required: true`, `requirement`,
`responsibilities` and `eligible_agent_ids` from the same captured authority/team
predicates as admission. There is no default or preferred principal. `settings`
contains only `id`, `generation`, `snapshot_digest`; no definition-level defaults
or settings snapshot is disclosed. Empty candidate sets report
`sequential_assignments_unavailable`; byte exhaustion refuses without truncation.
Browser/bearer, foreign,
ended, recovery, worker, carrier, visit and direct thread sessions are refused;
responses/refusals remain `Cache-Control: no-store` and bounded to 262,144 bytes.

Fresh plural callbacks require the tracker's exact `(org.slug, task_id, agent)`
context, matching discovery. They refuse with the existing
`sequential_task_session_required` code (callback 409; discovery 403) before
publication ownership or native/workflow writes. The same equality is rechecked
under the existing binding lease, held through synchronous commit and acquired
before any transient publication lease. Workflow steps/carriers cannot become
ordinary sources. Exact committed callback replay remains read-only after SID
cleanup. No bearer flow or existing @1 route changes accompany this @2 refusal.

The existing CLI start-compose accepts explicit workflow-sequential-start-compose@2
and 1–8 workflows with selector/settings, stable key, request/inputs, complete
`role_overrides`, step overrides and explicit lower_limits. Each definition role
requires exactly one explicit eligible permanent principal. Coding needs four
distinct principals. Composer checks candidate
membership and independence; fresh capture and the final writer recheck current
eligibility. Saved bindings and bundled agents never fill roles. Absent, empty or
partial role arrays return HTTP409 `sequential_assignment_role_required` through
the genuine callback, before any result/attempt, wait set, membership, receipt,
run, task or queue allocation. Duplicate/unknown keys retain their existing codes
and take precedence over completeness. Composer omission is invalid input.
Omission/value/null and omitted/empty
consumption remain distinct. The
[workflows skill](../../../runtime/skills/bundled/workflows/SKILL.md#discover-and-compose-a-start)
owns the compose-file and final-completion procedure. Classic and eligible pending layouts have no
run-count admission limit. Pending compatibility mode sums reservations. Atomic 1–8 batches retain unchanged per-run, payload
and native-journal bounds; genuine exhaustion refuses all-or-none. No client actor/root/remaining
field grants authority. The input rejects singular/plural mixtures, duplicate
keys, fallback files and automatic re-pins. Browser, foreign, recovery, worker, carrier, visit and
direct thread/wake/dream sessions receive no ordinary-task start authority.

First start creates the genuine INTEGER result, applicable attempt-or-omission,
wait set, all members and result-owned receipt in ONE transaction. Its actual
empty delivery is retained; a late event cannot be resnapshotted into that SID.
Later starts reuse the wait set and stored page. Reservation preflight rejects
impossible batches before native result/attempt/claim or workflow allocation.
Any refusal rolls back the
result, claims, members and receipt. Exact replay uses original identities before
fresh settings/Disable checks. Result consumers only publish recorded effects;
all first visits wait for positive original source settlement.

Hold/return wakes only the recorded initiator; a run return NEVER completes the
source or releases its parent. workflow_control uses the existing control@2 CAS
and held-event identity for retry, bounded rebrief, step-local reassign to a
permanent principal, or cancel. A deferred cancellation can fail with
**Shutdown unconfirmed** while native cleanup remains outstanding. Finishing
a member does not complete the source. workflow_wait consumes only actually delivered notification
IDs. A notice for a currently Held run requires same-run workflow_control to
consume it; omission checks the stored page, while `[]` checks nothing.
Ordinary done refuses while any run, ordinary dependency or unconsumed shutdown
failure remains. Only the source's own genuine final done closes it and releases
its parent once.

R1 double-prime / THR-229: each run retains immutable effective limits
(definition ∩ original settings ∩ requested lower limits ∩ engine ceilings).
Recovery never renews visits/events/recoveries/revisions. There is no pooled
numeric allowance and no total-step cap; max_orchestration_steps remains inert.
Task-local orchestration_step_count is incremented once by existing native
accounting, including an applicable continuation-envelope spend, with no second
workflow-specific increment. Batch1–8, native revise/retry and finite combined
history/cancellation reservations remain enforcing. Missing native facts refuse
finitely before allocation; no DDL or overloaded fields are introduced.

@1 raw discovery/composer/decision bytes and source-terminal semantics stay frozen.
Save never starts work; Disable is fresh-only; old fresh Coding transports remain
refused. UI actions, offline script changes, live operations,
pilot and then/fanout retirement remain outside this delivery. See the
[existing venue and cases](../../operations/local-ci.md#start2-public-admission-and-continuation-cases).

## R2 unit (a): saved defaults and new-run admission

THR-336 msg472: settings contain no role bindings. The Setup catalog now includes
installed Coding v2/v3. The browser Setup offers Coding only with
Allow/Disable and read-only limits (THR-436 PR 3 removed the Draft → Review choice;
an older browser's unresolved Draft claim keeps a read-only original-operation
lookup, see the [web guide](../web-and-cli.md#workflows-tab-editor-thr-424-v4)); every Start@2 initiator
supplies all eligible role agents.
Optional Founder API Save@2 sets scalar/node ceilings within definition maxima;
first Save is Disabled and later Save preserves admission. Generations are
identity-wide across versions. A saved different definition pin requires an
explicit role-free Save before admission can change it.

All routes use exactly the existing setup Founder bearer dependency. Task/agent
or CLI-surface session credentials provide no fallback. No auth/permission or
native connector implementation changes accompany these routes. The paths below
are relative to `/api/v1/orgs/{slug}`:

| Operation | Additive path | Closed format |
| --- | --- | --- |
| Mixed @1/@2 definition list/detail | GET `/workflows/sequential/views/v2/definitions[/{definition_id}]` | definitions-view@2 / original definition JSON and exact pin |
| Latest identity-wide caps/admission | GET `/workflows/sequential/views/v2/settings?definition_identity=…` | settings-view@1 or @2, preserving the stored ABI |
| Generic Save | PUT `/workflows/sequential/settings/v2` | `workflow-sequential-settings-put@2` |
| Original generic Save | GET `/workflows/sequential/settings/v2/operations?operation_key=…` | `workflow-sequential-settings-receipt@2` |
| Allow/Disable | PUT `/workflows/sequential/settings/admission` | `workflow-sequential-admission@1` |
| Original admission | GET `/workflows/sequential/settings/admission/operations?operation_key=…` | `workflow-sequential-admission-receipt@1` |

Save@2 has exactly format, operation_key, expected_generation, definition,
and limits, with no role field or empty binding placeholder. Admission has exactly format, operation_key,
expected_generation, definition (exact @1 or @2 pin), and admission
(`Allowed` or `Disabled`). Canonical UTF8 JSON is bounded to 16384 bytes;
queries/extra fields/duplicate keys/noncanonical bodies refuse with
`sequential_settings_request_invalid` (422), including any `bindings`, `roles`
or `role_overrides` key. Invalid ceilings return `sequential_settings_limits_invalid`
(422). Old Save@1 PUT returns `sequential_settings_format_retired` (409) without
writing. Historical @1 reads and immutable engine@1 bytes remain readable.

First Allow or Disable creates generation 1 directly using definition ceilings.
Later admission preserves exact saved caps, including node-bound omission; a
mismatched saved definition returns `sequential_settings_definition_required`
(409). The operation advances one generation under the same Save CAS, and allocates no
run/task/event. A fresh key advances even for the same admission value. Stale
CAS is `sequential_settings_generation_stale` (409). A changed body or action
under a committed key is `sequential_settings_operation_conflict` (409).
Exact replay and original lookup return the immutable original result through
SELECT-only paths with no durable writer lease. Missing originals return
`sequential_settings_operation_not_found` (404). An original receipt is separate
from current settings and cannot authorize resending an uncertain operation.
New admission storage-operation encoding discriminates the action in the
existing tables; old Save/offline operation and receipt encodings stay intact.

THR-404 group 6 scopes these Save/admission operations and original lookups to
zero-run definition/settings roots. Fresh requests select the registered pin;
replay selects the original operation's setting even when the new body conflicts.
Every generation from 1 for the definition identity, its immutable operation and
receipt, and all referenced definition versions authenticate. The appended chain
is read again after INSERT before publication. Disconnected run payload corruption
does not veto setup. Latest-generation CAS, admission behavior, current-authority
bookends and original locks/transactions/budgets stay. Eligibility and independence
are enforced at fresh Start, never Setup.
No future cancellation headroom policy is added to settings.

The UI has no role pickers, Save/Discard or agent-list fetch. One synchronous
per-org fence locks admission before token/transport awaits, including navigation
and org changes. Conflict requires deliberate adoption of an independently read
current generation; uncertainty permits only original-key lookup. Absent/error,
malformed or foreign receipts retain custody. Locale changes preserve action,
focus and key without requests. Late older reads cannot lower a known commit.
Run detail renders pinned actual assignments, including historical org origins.

Storage@2/current snapshots contain exactly `format`, `definition`, `limits`,
`admission`. Readers authenticate original raw bytes/digests, then ignore only the
obsolete top-level `bindings` key without interpreting it; no migration, fallback
or stored-byte rewrite occurs. Original generic Save lookup projects a role-free
command/snapshot with its original ID/generation/digest. That digest covers the
original bytes, not the current projection. Role-bearing replay requests refuse422.

Disable affects only NEW starts: latest Disabled and stale former Allowed pins
refuse at fresh admission. Already-admitted runs retain their immutable settings,
assignments and original replay/readability. Unit (b) covers Start@2. `scripts/setup_sequential_coding.py` is unchanged.
fresh offline admission still refuses `sequential_coding_registration_only`;
original operator records stay in their separate namespace. Deployment/restart,
live setup/Allow and the actual four-role pilot remain founder-reserved.

Scoped verification extends the existing private schema-load venue (Python 3.12
or 3.14): `bash scripts/test-workflow-schema-load.sh --setup-admission=all`;
individual selections are `first_admission`, `first_save`, `validation`, `replay`, `race`, `pins`,
`rollback`, `history`. `legacy_golden` is separate: set a task-owned absolute
`WORKFLOW_SETUP_GOLDEN_OUTPUT` to export retained engine@1 reads. The case checks
the file against a pinned SHA-256 and asserts the retired Save fence.
Retain `--s8b=legacy_replay` and `--s8b=old_fresh_refused`. This is scoped direct
source verification, not a restored Python/Vitest suite or Product E2E trigger.
The required checks remain Source Boundary Lint and Web Lint (Node 24).

## S9 final reader parity and naming deferral

The shared acquisition primitives remain in
`runtime/workflows/coding_authority_history.py`: `_Budget`, `_bounded_rows` and
`_decoded`. **The proposed `sequential_acquisition.py` extraction is deferred.**
Current generic consumers outside S9's closed set include
`sequential_initiator.py`, `sequential_builtin.py`, `sequential_views.py`,
`sequential_return.py` and `sequential_business_hold.py`; cancellation, recovery
and legacy Coding consumers also retain direct imports. A partial rename would
leave mixed ownership, while a complete consumer migration exceeds this unit.
No new wrapper, re-export or replacement budget is introduced. The full
consumer inventory is source evidence, not behavioral proof.

| Source path (under `runtime/`) | Current and historical responsibility |
| --- | --- |
| `workflows/sequential_contracts.py`, `sequential_definition.py`, `sequential_reducer.py`, `sequential_briefs.py` | Version-selected @1 and generic @2 ABI, compilation, reduction and briefs. |
| `workflows/sequential_history.py`, `sequential_run_validation.py`, `sequential_start_metadata.py` | Complete and selected history, exact original metadata, generic @2 relationships and original @1 projections. |
| `workflows/sequential_start.py`, `sequential_engine.py`, `sequential_dispatch.py`, `sequential_task_transport.py`, `sequential_document_access.py` | Admission, progression and native task/result/outer transport, with historical @1 dispatch retained. |
| `workflows/sequential_assignments.py`, `sequential_control.py`, `sequential_business_hold.py`, `sequential_initiator.py`, `sequential_return.py` | Internal @2 assignment/control history, Held causes, plural wait sets, inbox and initiator return. |
| `orchestrator/workflow_continuation.py`, `workflows/sequential_cancel.py`, `sequential_cancel_owners.py`, `sequential_cancellation_tail.py`, `sequential_legacy_cancel.py`, `sequential_mixed_cancel.py`, `sequential_mixed_history.py`, `recovery.py` | Ordinary continuation and version-selected cancellation/recovery; original settlement and uncertainty remain causal. |
| `workflows/sequential_builtin.py`, `sequential_release.py`, `sequential_settings.py`, `sequential_views.py`, `sequential_venue.py`; `infrastructure/workflow_sequential_*.py`, `workflow_schema_load.py` | Registration, public @1 selection, versioned settings/read views, venue, schema/ownership/bootstrap and load reuse. |
| `workflows/sequential_repository_subject.py`, `sequential_repository_records.py`, `sequential_repository_preflight.py`, `sequential_repository_command.py`, `sequential_coding_*.py`; `workflows/coding_*.py` and private Coding readers | Historical repository/Coding authority and domain proofs only; no generic @2 repository/merge capability. |

The acquisition caps, native classes, refusal categories, original cumulative
charges and complete legacy projection stay unchanged. Generic `_ReadBudget`
still extends the retained ledger with its documented complete-read allowances;
retained history uses its own original narrower ledger and charges actual deltas
on success and refusal. Load reuse still pins the original default class,
methods and policy constants and imports proved work once per caller.

The [existing schema-shell keepers](../../operations/local-ci.md#s9-reader-parity-keepers)
cover bounded acquisitions/refusals/charges and complete history/replay. They do
not prove a naming extraction, semantic Coding role adherence or live acceptance.
Public @2 discovery/compose and admission/continuation through genuine task
completion are supported by R2 unit (b) above; Coding defaults remain Disabled/unset until explicit Founder
setup and Allow. Source
completion does not retire then/fanout or authorize the founder-reserved pilot,
setup/Allow, deployment/restart, live DB changes or thread notifications.

## PR3 Setup/settings/registration scope (THR-336 D36/D38)

On the recognized pending layout, the existing indexed operational question
selects the eligible path only when no engine-1 run (finished included), retained
owner or unsupported operational rows exist. A failed question refuses; it never
selects another reader. Old layouts and positive compatibility orgs retain the
original complete Setup reader and selected full-chain settings/registration
readers. Current authority, native ABI/layout checks, publication locks and
native writer safety remain unchanged.

Eligible Setup GETs read only the requested definition, or the installed release
catalog definitions, or the indexed current setting and its own receipt/definition.
The separate unpaged Setup list contains Coding v2/v3, excluding
arbitrary synthetic registrations; historical `/definitions` stays Coding on ABI@1.
`SettingsView`, `GenericSettingsView`, receipt `original`, pins, limits and 404
`sequential_settings_not_found` keep their existing closed shapes.

Eligible Save, Allow/Disable and operation recovery authenticate the original
operation's pinned setting/receipt (if present) plus the current generation by
index. Fresh writes use generation CAS and append current + 1 with exactly their
own immutable receipt; replay returns the original bytes rather than current
settings. A damaged selected/current pin or receipt refuses. Untouched historical
generations are left to the later logical audit; no chain completeness is claimed.
Pending built-in registration authenticates catalog pins and current settings,
without collecting all generations. The independent native-writer audit census
remains bounded by its original allowance and proportional to native audit history;
this session does not narrow or waive it. No reservation, run-count cap, parser
limit or budget constant changes here.

## S8b registration and transport boundary (THR-336)

Coding v3 is the generic Coding definition in `GENERIC_CATALOG` (the compatible
`STAGED_GENERIC` registrar export retains the same identity/pins). Registration
adds immutable definitions only. `PRESET_CATALOG`, public `MANIFEST`, the
`workflow-sequential-start-context@1` wire shape and Start@1 composer stay
unchanged, offering v2 only. A fresh public v3 pin still refuses with
`sequential_release_pin_mismatch`. Public @2 discovery/compose/admission is available above. V2 fresh-start behavior is unchanged.
Missing settings remain Disabled/unset; registration creates no settings, roles,
admission, tasks, runs or Allow. Explicit Founder setup and separate admission now use the R2 unit (a) surface above.

Fresh @2 selected runs refuse repository-resolve/bind/preflight and sequential
Final transport with `sequential_domain_transport_unavailable`. Local Final
selection/journal guards also refuse the registered generic pin before effects.
Original @1 selections, admitted replay, selected-history reads and uncertain
Final journal bytes retain their original contracts; saved records never grant
reissue authority. Offline `setup_sequential_coding.py register` selects v3 only.
Fresh offline admission refuses `sequential_coding_registration_only`; original
@1 admission-show and exact command/receipt replay remain read-only.

V3 repository/base/worktree preflight, independent exact-head review, same-head
QA and guarded non-admin expected-head merge/remote observation are agent duties,
not engine capabilities. The canonical responsibilities and generic JSON report
convention are in `docs/agent-guides/contracts/coding-workflow.md`, “Coding v3 role
reports”. Generic completion accepts a settled attributed report and does not
independently verify repository heads or merge truth. The historical special
repository/finalize adapters, typed Coding outputs and old guarantees in this
document apply only to their actual v1/v2 or legacy binding; v3 does not inherit
them. Original bytes, pins, replay and uncertain effects remain unchanged.
Semantic role adherence/pilot is founder-reserved and NOT RUN; no live operation
is authorized by this source delivery.

## S7a: additive Founder read projections @2

The existing @1 definition/settings APIs keep their original wire records and
settings operations. Run/detail/singular-task-link projections add the
display-only `run_number` and `display_id` fields; their original fields,
identity semantics and R-M3-6 accepted Final redaction remain unchanged.
They select @1 records in mixed storage; no generic record is cast into @1.
The own-task start context remains Start@1. S7a adds only these Founder-bearer
GETs under `/api/v1/orgs/{slug}`:

| Route | Success format |
| --- | --- |
| `/workflows/sequential/views/v2/runs` | `workflow-sequential-runs-view@2` |
| `/workflows/sequential/views/v2/runs/{run_id}` | `workflow-sequential-run-view@2` or historical wrapper |
| `/tasks/{task_id}/sequential-workflows` | `workflow-sequential-task-runs@2` |

D34: both @2 list envelopes add nullable `next_cursor`. Each request returns at
most 32 runs in ascending run-ID order, using a 33rd key as lookahead, without
OFFSET or a total count. Follow `?cursor=NEXT_CURSOR` until null for every run.
Old @2 clients get page 1 only: **parse-compatible, not complete-list compatible**.
The opaque, canonical unpadded base64url JSON cursor contains `{v,kind,org,task?,after}`;
version 1, exact fields, kind/org/task scope and Token-shaped after are strictly
checked. Malformed, duplicate/noncanonical or foreign cursors refuse 422, never
widening a read. A cursor is never authority: org access, authority capture and
revalidation execute on every page. Each page is a fresh snapshot; inserts before
a cursor appear when refreshing from page 1, with no historical-snapshot promise.

Eligible pages select run keys from the run PK, source links from the
`(wait_set_id,run_id)` membership PK, and carrier/visit links from exact ownership.
Only displayed runs replay their own history, native evidence and original batch
pins. The lookahead is a key only. Detail reads its own run and existing displayed
pins/evidence, without source/family/org replay. A fresh unchanged finite replay
ledger per displayed run shares the original request deadline; schema is checked
once per page snapshot and the response keeps its original allowance (D31).
No cap, reservation or existing constant changes here. Selected damage refuses at
the act; foreign reverse ownership claims outside selected task keys remain for
complete readers and audit (D38/Rule2).

Compatibility is positively selected by recognized layout and the existing indexed
operational question: old layout, any engine-1, retained/unsupported operational
inputs keep the original complete org/detail or source-closure task reader.
Ordinary/pre-wait-set sources identified as legacy by the existing indexed task
ownership reader also keep that source reader. Pages slice the same authenticated
complete result/order there; compatibility is never chosen after a caught error.
@1 projected run records, including those nested in historical wrappers, add
the display-only `run_number` and `display_id` fields. Other fields and stored
@1 content remain unchanged. Lists preserve every
source/initiator, carrier or visit run link across pages. An initiator owning
several runs receives several entries. Generic entries
carry `abi=@2`, `history_label=current_v2`, the immutable definition/settings pins,
initiator IDs and recorded `running | held | finished` state. `terminal_outcome`
is `completed | failed | cancelled` only for Finished; `progress` separately
retains `queued | executing | result_pending_settlement | cancelling`. Held
exposes its original event/node/visit and finite cause: native failed/timed-out
before/after result, bad-shape/oversize/unknown outcome, unavailable assignee,
revision limit, or the persisted generic reducer reason. `declared_edge` denotes
a declared agent hold; the view does not infer a cause from content or counters.
`result_events` counts result transitions; `stored_events` is the distinct storage sequence count.

Generic detail includes the original admitted definition text, request/inputs,
all immutable assignment generations and visit-to-assignment IDs, effective
model/effort, requested values, field origins (`agent_default | run | clear`),
native override source, executor and predecessor/digest. Agent selection source
is `bundled | org | run` at admission or `control` for a replacement. Ordered
retry/rebrief/reassign/cancel records retain original actor task/principal/SID/
INTEGER result, operation/event IDs, held-event/CAS, new visit and request/receipt
digests. Native source/founder cancellation events retain their distinct origin
and source state without inventing a callback actor/result.

In `workflow-sequential-run-view@2`, each visit's `destination` describes the
outcome edge in the run's pinned `definition_json`. A node edge returns
`{kind:"node", node_id, is_return}`, with `is_return` true when the edge consumes
`node_revisions`. Other edges return `{kind:"terminal"}`, `{kind:"hold"}` or
`{kind:"fail"}`. Without an accepted outcome the destination is null, except
that a `revision_limit_exhausted` hold retains the refused callback's declared
destination. The hold leaves `accepted_result_id` and `outcome` null.

Visit `revision` starts at zero and counts accepted returns into that node up
to and including the visit. Detail-level `return_counters` lists one
`{node_id, used, limit}` per declared return target in definition order, even
when unused. The limit combines the pinned definition, original settings and
launch `lower_limits`. Only a return that creates a successor increases usage.
Forward visits, recovery attempts and refusals leave it unchanged. A declared
destination can therefore coexist with a hold and no successor.

Every generic output/outcome/finding is `agent_reported`. `engine_authenticated`
labels only native task/principal/SID/result identity and original terminal/outer
evidence digests authenticated by the applicable history scope. A rejected native callback
keeps its native result ID separately from nullable `accepted_result_id`. It never verifies a reported
repository head, review, QA or merge. Finished/completed means accepted generic
terminal output and settlement. @1 entries are wrapped with `abi=@1` and
`history_label=historical_v1`; detail uses `workflow-sequential-history-view@2`
containing the unchanged `workflow-sequential-run-view@1`, including redaction.

Run list/detail reads authenticate complete S4a..S6b/retained history. The
plural task GET alone uses task-scoped data validation (Founder THR-404 msg15,
Option B; #1905): complete combined layout/native ABI recognition, then full
existing per-run replay on all runs linked by source/carrier/visit, their pinned
definitions/settings/operation receipts, visits/events/outputs/evidence/outbox,
assignments/controls/counters and native task/result ownership links. Source
relations close over every run sharing a source or generic wait set, including
all batches, memberships, inbox deliveries/consumption receipts and notifications.
@1 sequential and Coding evidence uses its existing validators. Retained
document/old-Coding instance namespaces remain distinct; selected ownership
rejects conflicting cross-family bindings. There is no sequential run FK into
those retained families. The original Coding discriminator still checks selected
native task/result metadata. This task-scoped history reader gives the cumulative
C ledger 275,819 work steps and 128,100,586 charged bytes. The private saved
task/result recognizer gives 56,174 steps and 30,272,936 charged bytes, transferred
once into C, including acquired charges on failure. The earlier absolute deadline,
row/value and SQL ceilings still apply. Unpinned settings generations and
disconnected retained or sequential data are excluded: their
corruption no longer vetoes this task
GET. This is the accepted trade-off, not an integrity certificate for the org.
A task with no workflow uses indexed link/existence lookups and returns empty
without traversing org-wide data. Selected graph damage still refuses
history_unverified; budget exhaustion never becomes an empty success.

Both paths retain fresh authority capture and closing validation, the exact
lock set/order and rollback-only snapshot, existing bounded readers/ledgers and
one original five-second deadline. The task history allowances above do not
apply to writers or resume. THR-404 group 2 separately
scopes start/admission and continuation preflight; group 3 scopes initiator
dependencies/delivery/consumption and non-cancel generic dispatch/hold below.
Group 4 scopes direct control/cancel/never-launched close below.
Group 5 scopes selected return authorization/notification; all-run returned
rediscovery retains complete validation below.
Group A below scopes original @2 source outer settlement. Bootstrap/schema load,
historical @1 GET and v2 run list/detail keep complete
`read_sequential_history` validation.
Group 1 of the THR-404 write work adds the explicit-root primitive
in `sequential_task_history`. Its full selected @1/@2
replay shares the task reader's graph and original validators but additionally
checks all settings generations/receipts for selected definition identities,
including settings/definition-only scopes with no runs. During full writer
expansion, an identical ordered probe may fold its fully read rows again in
the same snapshot. Changed predicates require fresh reads. Batch and receipt
loops each pay for their own result column metadata and fetch every result.
Both decisions undergo strict parsing. Within a receipt, an exactly matching
typed assessment, including the sign of zero, needs only one shape check.
The task GET continues
to validate only pinned settings. Selected certificates are snapshot-local,
carry the charged C ledger, and supply no retained-family/global certificate or
current authority. See the [D2 staged write contract](../../specs/2026-11-09-sequential-history-reader-d2.md#shared-write-scope-primitives--thr-404-group-1-staged).
Positive absent storage returns `storage=absent` and
an empty collection; valid installed storage returns `storage=readable`.
Incoherent/budget/authority evidence returns non-success HTTP with closed
`detail.format=workflow-sequential-unavailable@2`, `state=unavailable`, and
`code=history_unverified | read_budget_exhausted | authority_unverified |
authority_denied`. Native task404 precedes ownership classification. No read
installs storage, acknowledges an inbox, enqueues work or mounts a public @2
start/control/wait operation.

TS mirrors and the OpenAPI/classification snapshots accompany the routes.
Additive @2 hooks use org/selection query keys, abort/eviction on cleanup,
request sequence and active-owner checks plus response org equality; stale
successes/errors are rejected with `late_org_response`. The existing @1
provider/settings original-save custody is unchanged. Helpers emit enums/keys
only; UI adoption, strings and both locales belong to S7b.

Focused private route checks use
`WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --s7a=all`
(and 3.14 or `--s7a=CASE`) for `plural_links`, `held_cause`, `history_label`,
`unavailable`. These observe served responses and zero-write SQL/inventories,
not live providers or UI. `late_org_response` runtime/proof is NOT RUN: Web
Vitest is retired (THR-343), Product E2E is scheduled-only, and this unit adds no
hook execution venue. Typecheck/source review is static evidence only.

## S6b: source cancellation and terminal initiators @2

The existing Founder task-cancel route recognises `seq_source_wait_set` and uses
its mixed cancellation owner. The mixed certificate and every affected membership
are re-read in the same authority writer, including runs admitted by earlier source
results/SIDs and already finished members. Cancelling a source or ordinary
ancestor fences every unfinished owned run. Finished history stays unchanged.
A result-owned S4a cancel of one run leaves the source and sibling runs alive.
Its original member-scoped opaque Stop controls and native-owner aggregation
are captured with the control transaction and delivered after COMMIT. Exact
control replay never issues another Stop; lost originals remain unsettled.
Callback exit also drains the committed handoff, so a result consumer that
runs before callback-context exit cannot strand it. Both publishers take the
same one-shot handoff under the Database lock and call Stop outside locks and
transactions; rollback discards the original capture.
Missing/malformed membership, hidden live work and native drift refuse the whole
mutation with `sequential_cancellation_reconciliation_required` (409).

The internal native first fence records `founder_cancel` or `source_terminal`
and the original source task/status using existing event kinds. It has no
control row, actor result or RetryClaim. Result-owned control authentication,
request/receipt bytes and S4a's finish writer are unchanged. Held/pristine
members finish in one slot; launched or prepared members retain
Running/cancelling and their outstanding visit. A prepared journal/control is
not pristine merely because no SID/PID is bound. The explicit human-only
`sequential-cancel-close-never-launched` command is a narrow business-close
exception: durable queued/null-SID visit, cancelled task and every independent
no-admission/no-launch predicate must hold. It uses the existing finish owner,
retains all journal/native uncertainty, and grants no native cleanup authority.
[Operator contract](../../operations/sequential-never-launched-close.md).
An initiating manager's cancel captures the original member owners before
changing the step. The result transaction stamps the live step Cancelled
and clears its block. A prepared step without a bound session stays selected
in Running/cancelling. The carrier stays pending until the member finishes.
Only the selected live step receives Stop after commit. Earlier terminal
tasks keep their status and timestamps. For both native and manager fences,
a newly cancelled step has no completion time until the original terminal
observation supplies it.

New deferred engine-2 fences carry a versioned `cancel_clock` link. A
`sequential_cancel_intent` audit row on the step binds the event and
original visit identity to one `sequential_cancel_clock` row for the batch.
The link and intent pin the count and digest of that step's job IDs and
creation times in task index order. Each job must still belong to the
original principal. Replay checks membership even before closure, so losing a
row cannot make the remaining jobs appear fully drained. Status, runner
registration and journal clearance are checked separately at confirmation.

When a deferred visit has an original Stop control, the fence also spends
the initial delivery in the same transaction. The event links one
`sequential_cancel_stop_taken` audit on the step to the original intent.
A tracker control must match the bound session. An original invocation
can own a prepared control before binding. Its invocation and session
digest then pins that owner without assigning a session to the step.
Rollback discards the take. A committed take survives a lost handoff and
cannot be replayed as a second initial Stop.

After the call ends, the worker records a separate
`sequential_cancel_stop_returned` audit against that take. It distinguishes
a normal return from a delivery exception. Neither proves termination or
a definitive backend failure. A missing return leaves retirement unknown.
The worker retains the attachment through the audit attempt. Replay
checks both links and refuses duplicate or mismatched records.

After shutdown failure a still-bound original visit can receive up to six
cleanup calls through the same opaque attempt. For a bound visit with a
Stop take, the failure writer samples time immediately after successful
commit under the database lock. It appends one bounded
`sequential_cancel_failure_observed` audit on the original step linking
the exact failure receipt and payload digest. The first retry is due one
second after this observation. The deadline checkpoint can precede the
failure commit and cannot start this delay. Loss of the observation
withholds active retries. Reopening cannot recreate the observation.
Passive drain still requires its original evidence.

Later delays are 2, 5, 10, 30 and 60 seconds
from the previous call's retirement. The initial Stop must have returned.
The live invocation, tracker session, token and original control must still
match. A changed control or lost registration cannot authorize a call.

Each call first commits a `sequential_cancel_cleanup` claim on the step.
These bounded records link the failure, target, initial take and return,
previous record, slot and unique claim. A returned call records its result
separately. At ten seconds a watchdog may record overdue status once.
A missing return holds custody even after restart. No elapsed interval
authorizes takeover. Replay checks the chain and a later drain receipt
binds its retired tail. A sixth return ends active attempts. Passive
observation can still establish late drain.

After a shutdown failure, a separate observer can append a single
`sequential_cancel_drained` receipt to the original step. It checks the
failed event and fence in the same writer transaction as the observation.
It requires the original bound session, positive closure, matching host
evidence where applicable, all original jobs terminal, no remaining
registrations or journal entries and a return for any initial Stop take.
The receipt links the run, visit, final event, intent, Stop return and
digest of the original proofs. Replay checks the durable evidence again.
Missing or uncertain originals keep custody unresolved. This observation
cannot grant a resource, authorize disposal, reverse failure, wake the
manager again or consume a run event.

The original step keeps its worktree during cancellation. After a shutdown
failure, worktree checks replay the selected run and require the linked drain
receipt. A human business close leaves unresolved native custody in place.
All independent worktree protections still apply after a verified drain.

Engine-2 visits for the same permanent agent share one org workspace.
During cancellation and unresolved shutdown failure, a fresh Start that
assigns its entry there or a control that allocates a replacement there
refuses with `cancellation_cleanup_pending`. The writer rolls back the
request, including other members of a fresh batch. Before allocating any
member, the writer checks each distinct entry workspace once against the
shared read budget. Each new request checks again. Exact committed
replay keeps its existing checks. A queued visit must also pass the
workspace check at launch. A different agent's workspace remains eligible
under its own checks. After verified drain, a fresh explicit request must
still meet the normal authority, session, history and capacity requirements.
Cleanup never resubmits a refused request.

The writer samples UTC and elapsed microseconds immediately before its last
clock write and again on successful COMMIT, before unlocking or dispatch.
On Linux the elapsed sample uses the boot clock with its boot identity when
available. Without that identity, elapsed time cannot establish continuity
across a restart. Under the same database lock the writer compares the
committed lower record and appends one `sequential_cancel_observed` row on
the anchor step, binding the batch ID and lower digest. It never rewrites
the committed lower. Replay checks the step's indexed intent even when an
event lacks the link. A suspended audit pins the bracket digest and verifies
the original fence and receipts again on resume. A missing upper
observation leaves only the conservative lower bound. Replay cannot start a
fresh interval. Neither sample proves shutdown or authorizes resource release.
Immediate finishes and older events retain their original formats.

For a deferred engine-2 cancellation from before clock links, the recovery
writer first replays the selected history. It attaches a version 2
`sequential_cancel_intent` on the original step without rewriting the event.
A manager control uses the exact actor result's creation time. If the step
is still live, the writer captures the owner and jobs before stamping it
Cancelled at recovery time, leaving completion unset. A native cancellation
uses the step's original cancellation stamp and task audit, or the carrier's
when the step was already terminal. The actor and rationale in that audit
must agree with the cancellation note on the same task. The actor remains
advisory. A later carrier cancellation cannot
restart the step clock. These precommit timestamps are conservative proxies.
A valid intent with an unparseable time is due on observation. A conflicting
owner or missing required evidence refuses reconciliation. The recovered
intent supplies no native proof or authority to repeat Stop.

No fresh callback acceptance, output selection, graph successor, recovery
replacement or launch crosses the fence. A precommitted exact step callback may
replay unchanged; changed bytes refuse. Original positive native terminal and
outer closure support a confirmed finish, with cancellation-only digest
validation even for empty/malformed business output.

A deferred fence can already have complete proof. In that case the fence
and its step intent both pin a digest of the original closure and ordered
terminal job IDs and statuses. For later proof the outer, job, settlement
and cancellation paths can record a separate `sequential_cancel_confirmed`
step audit before business publication. This observation requires original
terminal and outer evidence or an authenticated closed wait, drained jobs,
no remaining job registration and no matching journal entry. A null session
alone cannot qualify. The observation must precede the deadline strictly.
The terminal event references the confirmation, and replay validates it
against the original closure and job rows. A delayed or interrupted notice
cannot erase a committed timely observation.

When the original outer proof or a closed job wait lands during cancellation,
the dispatcher retains the org database lock across proof COMMIT and a
separate confirmation transaction for that member. It reads the committed
proof and checks the remaining obligations before sampling time. A proof
commit at the deadline misses the cutoff. A timely observation can survive
a later confirmation commit. Losing the observation before it commits
requires a fresh check at the actual observation time.

For a pending visit job, the rejection writer checks for confirmation after
the job and journal changes commit, before unlocking. For a running job
captured by cancellation, the original runner must release its output and
process ownership and finish. Its completion callback keeps the registration
even if the terminal row committed before cancellation. Such a runner is
observed only and receives no signal. The registration stays in place
until a worker can remove that exact registration and check confirmation
under the same org database lock. A failed observation leaves the original
job outcome intact. The completion callback keeps one reference per
released registration on the original database. If its wake is lost,
[automatic job recovery](jobs-and-cleanup.md#automatic-retained-job-settlement)
can finish that same handoff. Rollback detaches it. The registry mutex
covers only the identity checks and registry changes. Stop, waiting for
runners, root disposal and source publication remain outside the
confirmation lock scope.

For Linux engine-2 tasks, `sequential_host_bound` records the visit and
session identity, attempt, request and digests of the original handle and
target on the real step. A fence that observes this binding pins its audit
ID and digest. The matching `sequential_host_finish` records the original
generation's result. Each receipt is limited to 1024 bytes. For a bound
attempt, confirmation also requires a clean original finish and matching
terminal or closed-wait handle. A confirmed teardown exception or surviving
process from the original native record can fail the run before the deadline.
The same terminal transaction and notice apply. The shutdown payload in that
case also pins the failure audit ID, category and digest. The expiry audit
action covers both causes. A later native result cannot rewrite the event.

The first positive terminal proof for a bound Linux invocation also appends
a version 1 `sequential_host_expected` step audit (1024 bytes maximum).
It pins the owner and a digest of the record, attempt, invocation, request
and handle identity. Until the matching binding and clean finish arrive,
terminal and outer evidence alone cannot confirm cancellation. The positive
confirmation includes the expectation ID in its proof digest. Replay
revalidates this link. If the recovered finish is the last missing proof,
the publisher checks the deadline after its commit under the same org lock.

If the original host binding write was interrupted, recovery can append the
missing binding and finish together from that native attempt. This leaves
the earlier cancellation fence unchanged. A binding missing without that
interruption, or a finish missing after recovery advanced the generation,
blocks publication. Replayed clean evidence alone cannot confirm shutdown.
The remaining closure and job requirements and the deadline still apply.

Deadline discovery runs separately from the closed-visit sweep, including
when the original owner is still live. A pass freezes an upper rowid and
examines at most 32 keys per page. Pending layouts walk the engine-2
unfinished index `workflow_seq_headroom_runs`. Classic layouts walk bounded
rowid ranges including finished rows. The reader closes before any writer.
A page supplies candidate IDs only. Each cancellation rechecks the committed
fence and original evidence under the same writers as source rediscovery.
A refused candidate leaves later keys eligible. After the last page the
next pass begins from the start, including arrivals behind the cursor.
A busy or unavailable store can delay a decision without changing its
original deadline.

After a failed shutdown, a separate pass rediscovers unconsumed manager
notices even after the run leaves the unfinished index. Each sweep freezes
the last pending key or, on classic storage, the last inbox rowid. Pages
of up to 32 keys identify candidates by the failed run and its final
cancellation event. The reader closes before the normal manager readiness
check and queue submission. A lost hint, refusal or duplicate leaves the
notice available for later delivery. This pass cannot run Stop, change the
recipient or acknowledge a notice.

For a linked fence the cancellation tail also checks for expiry while proofs
are missing. At 60,000,000 microseconds or later, the finish writer can record
**Shutdown unconfirmed**. It compares elapsed time on the same identified boot
and UTC otherwise. A regressed comparison clock gives no extra time.

For an unresolved step, the observation writer appends
`sequential_cancel_elapsed` to the step audit when the elapsed whole second
changes, on a boot change and at expiry. It retains the exact microsecond
reading, caps accumulated time at 60 seconds and links each observation to
the intent and previous clock digest. The chain has a 120-record limit
including boot changes. Replay checks the order, actor, time arithmetic
and digest before using the last observation. A committed expiry observation
survives rollback of the terminal event and notice. It grants no cleanup
authority.

After a boot change, use the greater of time since the original UTC anchor
and the saved elapsed time plus UTC time since the saved reading. A new
identified boot's uptime also sets a lower bound on that last interval.
A wall reading earlier than the anchor or the saved reading without boot
continuity makes the step due immediately. Once the new boot is recorded,
use its elapsed clock for subsequent readings on that boot.

The versioned `shutdown` payload of `cancellation_finished` references the fence
and a bounded `sequential_cancel_expired` audit on the step. It contains no
positive closure. The run fails, the visit stays cancelled, and the step
receives no synthetic completion timestamp. A previously cancelled carrier
stays cancelled. A pending member carrier fails. The addressed inbox entry
is derived from the stored terminal event and warns the manager to report the
blocker, continue unrelated work and await verified release and normal approval
for conflicting use. This business outcome grants no native clearance.

The authorized v2 run list, task-linked lists and detail return the same
nullable `run.cancellation` facts on each engine-2 summary. The origin is
`founder_cancel`, `source_terminal` or `manager_cancel`. The original
`step_task_id` stays visible after deselection. A missing batch observation
sets `timing_uncertain` on deferred cancellation. Only shutdown failure sets
`reason` to **Shutdown unconfirmed**. An ordinary failure has no cancellation.

Read `cleanup` separately from the outcome. It stays `pending` during a
deferred decision, an outstanding Stop or an unresolved human close.
After failure it becomes `exhausted` when the sixth active attempt returns
without verified release. Only authenticated retirement changes it to
`verified`. Refreshing the same run can show that change while the failed
outcome and reason remain fixed. No value authorizes a retry or proves
external effects. The projection contains no journal, process or clock bytes.

The native task GET and `happyranch details` show the task's own status.
The step stays cancelled even when the run fails. The audit timeline
retains the row IDs, actors, actions and timestamps. The task response
and `details --json` use an empty object for the new cancellation and
host proof payloads. This leaves the stored audits and the separate audit
reader unchanged. Use the authorized run views for outcome and cleanup.

For each shutdown failure delivered to the current manager session,
the prompt includes the current `cleanup` value on the corresponding
`runs` item. The paged reader replays just those failure runs on the
shared prompt deadline before reading cleanup in the same snapshot.
Compatibility readers already replay the source. A later delivery may
show verified cleanup. The original notice, previous delivery and failure
outcome stay unchanged. An invalid receipt prevents rendering.

An original cancellation owner returning after failure must authenticate the
shutdown event, its predecessor and the linked step receipts. The original
visit may record a late positive terminal receipt and then its native outer
proof after deselection. Both writers recheck the fenced task, principal,
session and invocation. Only the genuine terminal receipt can fill the
cancelled step’s missing completion time. Neither writer changes the failed
run, accepts a result or sends another notice. Its finalizer keeps root
teardown incomplete even when the original outer proof has since arrived.
Member finish and its
addressed inbox obligation commit together; full affected run/source validation
uses the original reader budgets and operation deadline. THR-404 group 4 scopes
the direct fence/finish and human close checks. Group 7b wires the enclosing mixed
cancellation, member capture and legacy/tail readers to the group-7R
ABSENCE-OR-COMPLETE certificate described below.
Human close validates the affected source at immutable receipt replay, before
finish and after finish/wake/canonical audit insertion. Original never-launched
proofs and `native_cleanup=unresolved_unchanged` remain unchanged.
For a clocked, deferred human close, the finish event links the command,
v1 audit payload, original clock and ownership evidence. Readback checks that
link even for an unknown key. An immediate engine finish cannot carry a
founder close receipt. See the [replay rules](../../specs/2026-11-25-seq-never-launched-cancel-close.md#replay-and-racing-engine-activity).

Existing source settlement, continuation rediscovery and native member tails
observe failed/cancelled/superseded sources and use that same mixed writer.
They never revive the source or infer another manager. Already-cancelling
members with committed original terminal and outer proofs
are revisited under the authority writer and finished by the existing finish
owner. This drains an outer-before-fence race without accepting output or
allocating a visit. Missing proofs retain the outstanding original owner.
This drain uses the complete layout reader before reading @2 columns. Absent
sequential storage keeps ordinary settlement unchanged and is never installed or
migrated. P11 retires schema1 layout support; residual schema1 and invalid
supported @2 storage refuse through the complete reader.
Unconsumed inbox and stored delivery rows remain immutable. Dependency observations derive
`initiator_terminal` for a terminal source, or `unavailable` with
`initiator_agent_unavailable` when the recorded agent is no longer an active,
eligible manager. Addressed events stay pending; ordinary admission cannot
turn an unavailable workflow observation into an empty child barrier.
Eligibility restoration republishes only the original addressed source.

Opaque native Stop runs after COMMIT outside locks. Original controls, trackers,
journals, reservations and uncertainty are retained. Actual original owners
supply closure; a Stop return, missing PID, ended SID or launcher exit cannot
settle an aggregate. U6 Option B's ordinary/document UNSETTLED fallback remains.
Pause delays new visit/initiator sessions while allowing committed cancellation
and native closure; Resume preserves original limits and never revives a
terminal source. No new founder/thread message, schema, public @2 admission or
Coding activation is added by S6b; R2 Founder setup/admission is separate above, and PR1252 stays held.

Focused private verification is selected with
`WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --s6b=all`
(and `3.14`, or `--s6b=CASE`). The six cases are `cancel_vs_retry`,
`cancel_source_all_runs`, `source_failed`, `initiator_unavailable`,
`pause_resume` and `unknown_effect_kept`. They use real private SQL/cancel
writers, the Founder route, persisted/reopened histories and test-side commit
faults; provider launch is forbidden. Native host/provider acceptance remains a
separate venue, never inferred from these synthetic native observations.

## S5: internal initiator inbox and plural admission @2

The internal `prepare_generic_batch` / `admit_batch_uncommitted` boundary accepts
one to eight Start@2 commands, without a public parser, route or run_step mount.
Discovery resolves all executor/assignment pairs outside SQL ownership. The
single authority writer validates every member and the genuine source
principal/SID/INTEGER result, aggregate wider-goal remaining limits and existing
cancellation reservations before allocation under the layout rules below. Any refusal or allocation
failure rolls back the whole batch. The caller supplies the original remaining
allowance; a new batch/key/session grants no allowance. The unchanged finite per-call, per-run, payload and native-journal bounds can
still refuse a syntactically valid batch; no eligible run-count limit applies.

A stable normalized `workflow_seq_source_wait_sets` identity owns the source's
version3 `seq_source_wait_set` mark. Membership retains source task, run, source
result and start operation key. Run IDs are never placed in tasks.note,
active_chain, active_fanout or blocked_on_job_ids. The source stays delegated;
each run has its own structural carrier and sequential visit stream. The retained
unmounted singleton S3/S4 primitive still supports ordinary sources.
Admission accepts and preserves an existing valid ordinary chain or fanout,
including when earlier workflow batches remain outstanding. It validates native
dependency metadata without advancing or clearing the ordinary join; malformed
metadata, simultaneous chain/fanout state, job-wait conflicts and a changed native
claim still refuse before allocation. Current authority checks remain required.

Batch start replay authenticates the entire original admission membership and
bytes. It returns the original ordered IDs without writes only when **every**
member passes `validate_selected_run_uncommitted(scope='admission')`. Any later
member lifecycle transition refuses the whole batch with
`workflow_seq_admission_replay_incomplete`; different original bytes conflict.
This uses S4a's unchanged predicate and is distinct from decision-receipt replay.

The original source outer-settlement boundary records source/null-visit outer
proofs for every run admitted by that source SID. Only positive original native
success, safe cleanup, tracker clearance and original close/release evidence
release the first visits. Negative or uncertain settlement retains the bounded
`source_outer_unsettled` cause and releases none. Every proof commits before
queue publication; outbox recovery may publish later. Exact settlement replay
writes and publishes nothing. No singleton first-match selection releases a batch.
Settlement authenticates the original result and selects only its 1–8 runs through
the source/result index, checking the source wait set and each membership by key.
A SID with no admitted batch returns without writes or queue
publication, including a later ordinary `done` whose native source is already
completed. Positive release of an actual batch still requires its current,
in-progress, uncancelled source with no completion timestamp.

The independent engine-2 source proof transaction precedes the source fence and
uses only bounded scalar projections, the original small receipt capture and
today's evidence bytes/keys. It reads no definition, history or journal and uses
no shared call meter. A terminal failed/cancelled/superseded source records no
row. Existing negative rows remain permanent; conflicting repeats cannot replace
them. No proof is reconstructed after loss of the original observation.

THR-404 Group A supplies that actual source ID to the existing scoped write
validator in a separate transaction after the matching-result proofs commit.
Classic and pending fallback validation replay every same-source run and the
entire wait set, including earlier SIDs/batches and original consumption
receipts. The resulting reader charges the scalar scan and H (classic maximum
or pending fallback sum) against its original ledger and absolute deadline.
Eligible pending source publication requires no future reserve.
Affected sibling/receipt damage or capacity exhaustion refuses publication and
rolls back that transaction, retaining the committed proofs. Disconnected run
payload damage does not veto this settlement. Positive/negative proof semantics,
no-member SID return and exact replay remain unchanged.
Historical @1 source settlement and STOP-1 global certificates keep their
existing validation paths.

S5's member hold wrapper and generic terminal/result writer persist one immutable
`workflow-sequential-initiator-wake@2` inbox obligation in the same transaction as
the causal event. A terminal result closes only its member carrier (failed for a declared fail
edge, completed for a terminal edge); a fail edge carries a failed wake and its
declared cause. It never
completes the source or the ordinary parent. The inbox addresses the original
source task/principal; queue insertion is never consumption. The @1 event,
return, parent-wake and terminal thread-tail behavior is retained unchanged.
S6a supplies live initiator queue/session continuation; S6b above supplies
owned-run cancellation. R2 Founder setup/admission is separate above; PR1252 remains held.

`snapshot_delivery` handles first adoption in the current session.
For later admissions, `admission_delivery` stages one snapshot before the
native claim can change the SID. A Pending manager's prior SID identifies
its historical recipient only. The generation claim must still succeed.
Before commit the writer checks the new in-progress SID and the same
recipient against the staged page. A refused claim or changed binding
rolls back the whole admission. Each snapshot selects at most 32 unconsumed notifications in ascending
notification-ID order. Existing nonempty deliveries replay without writes.
The stable cursor is the last delivered ID; further pending events are not
acknowledged or discarded. `delivered_page` reads **only stored deliveries** for
that task/SID and never selects pending inbox arrivals or inserts deliveries.
Late arrivals remain pending for a later session. Delivery does not consume, so
an unacknowledged notification may be delivered to another genuinely admitted SID.

Before any claim can replace the current SID, the admission writer captures
the task that matched its preparation fingerprint. If that session completed
a `workflow_wait` and left the source delegated, the writer checks the
original principal, result, decision, receipt, wait effect, deliveries and
consumption edges. Each retained key must still be pending. A full page of
32 with at least one retained key advances past the **last delivered ID**,
even if that last ID was consumed. If no higher key remains, selection wraps
to the beginning in the same transaction. A short tail stands alone. Other
decisions, short pages, fully consumed pages and first adoption use the first
page. The source cannot supply a position. An explicit empty consumption
list alone says nothing about page length.

Eligible pending storage checks the preceding wait and the new page on the
same delivery budget. Each page uses the matched schema, checks references
by table and compiles each distinct definition once. Classic and compatibility
readers select from the inbox minus consumed keys and retain complete source
validation. A failed check rolls back the binding and snapshot together.

**Empty snapshot limitation:** zero delivery rows cannot distinguish an empty
snapshot from no snapshot call. Write-once for an EMPTY snapshot is a caller
contract, enforced by S6a's single admission call site. Every later read/consume
uses stored rows only, including after reopening the connection. Do not call
`snapshot_delivery` again to read an empty page. No schema, sentinel, result,
visit evidence or invented run association represents this empty snapshot.

`consume_decision_uncommitted` authenticates at most 32 consume IDs against the
actual SID's stored deliveries and the genuine native INTEGER result/decision.
After delivered/unconsumed authentication, before any effect, it checks the whole
effective list (explicit, or the stored delivered page when omitted; `[]` checks
nothing). A Held-kind wake whose run is currently Held requires `workflow_control`
on that same run, for any action; otherwise it raises typed
`initiator_consume_unhandled_hold` (wire `workflow_seq_initiator_consume_unhandled_hold`,
HTTP 409). The current run state is read in the same writer, rather than inferred
from the wake's historical state. Non-held wakes and Held-kind wakes for runs now
Running or Finished (completed, failed or cancelled) remain consumable. Multiple
old/current Held notices for one run can be consumed by its valid control;
another still-Held run's notice refuses the whole decision.
On first processing it invokes the internal result consumer's effect writer on
the SAME transaction, then records its effects and consumption receipt. Any
exception rolls back result/effects/consumption together. Exact receipt replay
returns original recorded effects without invoking the writer, even after later
run/source-session transitions. This S5 primitive also supports ordinary decision
bytes without extra historical keys; the mounted S6a seam restricts consumption
to completed workflow decisions and leaves ordinary native callbacks unacknowledged.
The new rule is admission-only: history validators and old committed receipts are
unchanged, with exact replay returning before the current-state guard.
S6a owns the run_step call site and genuine result/transaction ownership; S5
does not mount it.

Complete readers authenticate normalized membership, source outer proofs,
causal inbox bytes, actual delivery membership and receipt/native-result equality
on the original row/byte/work/SQL/deadline ledgers. Inbox/delivery/receipt work
uses the existing reservations (16MiB plus 128 identity copies, 32 rows, 4096
traversal and 65536 SQL steps per unfinished run), within the unchanged 64MiB
combined history. No new allowance is added. S4a storage ceilings and max_events
meaning remain unchanged. The documented R4-F1 cross-family @1 headroom
limitation remains the manager override; S5 does not repair it.

Focused private verification uses
`WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --s5=all`
(and 3.14 or `--s5=CASE`). The nine named cases cover all-or-none admission,
whole-batch replay, every-member source release, independent hold/return,
duplicate wake, empty page/reopen/late arrival before ack, and receipt replay
after ack, through real SQL transactions and TaskQueue insertion.
`source_with_ordinary_deps` also covers byte-preserved chain/fanout state across
fresh/additional batches and malformed/conflicting dependency refusal;
`later_sid_no_batch_settle` covers later ordinary terminal settlement after runs
drain and retains the active-source refusal for a real batch. These are
private source observations, not live host/provider or S6a acceptance evidence.

## S4b: generic dispatch and native closure @2

The internal version-selected dispatcher supports generic queue admission,
prelaunch, session/PID binding, callbacks, terminal/outer closure and addressed
node briefs. Public @2 admission/continuation is now supplied by R2 unit (b) above.
Founder saved-default admission
is separately supported by R2 unit (a) above.
Before native launch reservation, `recheck_launch_assignment` checks the saved
selection against current executor/options. Executor/options drift and current
active-target team/role eligibility refusals call the existing S4a writer to persist
Held/`assignee_unavailable`, without a session, successor or disclosure. Only
recognised target eligibility refusals map to Held; unrelated integrity and
authority failures propagate.
Prelaunch, briefs and acceptance validate the active visit's exact assignment
principal/generation against current role authority. Other nodes sharing that
role cannot override this occurrence. Recovery assignments and selections apply
only to explicitly selected replacement visits; a fresh graph occurrence uses
the original pinned generation-1 node assignment. Complete history validation
rejects a graph successor carrying a recovery generation. The S4b control-owner
amendment includes occurrence-local selection in `sequential_control.prepare_control`
and predecessor/generation allocation in `apply_control_uncommitted` only. A
recovery carries the held visit's principal and selection unless explicitly edited,
preserves selected inputs and remaining allowances, and uses that visit's assignment
as predecessor. Its generation is exactly the node's prior maximum plus one;
complete and selected readers authenticate both predecessor and generation.

A callback commits only its native result. Generic acceptance waits for original
positive terminal and outer closure, current assignment authority and exact
task/principal/SID/result identities. It composes generic output references,
validates content and declared outcomes, and persists one result transition
atomically with output, counters and any successor. It invokes no Coding or
document capability witness. Full affected source/wait-set resulting-history
validation can refuse and roll back tentative rows under the existing read
ledger and deadline; unrelated payloads are excluded by THR-404 group 3.
Result replay allocates and notifies nothing. Start replay remains admission-only.

Native terminal failure takes precedence over callback payload parsing. Real
`TerminalReason.TIMEOUT` maps to `task_timed_out_without_result` or
`task_timed_out_after_result`; every other non-success enum value maps to
`task_failed_without_result` or `task_failed_after_result`. The cause owner also
accepts legacy `failed`/`error` spellings; unknown reasons fail closed. Receipts
keep their original enum values without dispatcher aliases. An after-result hold
keeps the callback only in `closure.result_id`: visit result stays NULL, no
accepted output, successor or counters are spent. SUCCESS keeps payload validation.

`max_events` counts result transitions only. Acceptance passes the original
persisted count as `storage_event_count`; a result that would leave Running
above 4094 instead persists one Held/exhausted transition at most 4095, without
a successor. Storage remains capped at 4096. Readers authenticate generic native
proof prefixes, progress, outputs and transitions; @1 interpretation and domain
witness paths retain their original bytes. Node data includes only declared,
addressed selected inputs under current authority; an unaddressed node receives
no private output. Domain task transport refuses @2.

Within one history read, native reconstruction authenticates each terminal/outer
proof before auxiliary validation. Auxiliary passes reuse that authentication,
and native validation reuses the already authenticated assignment snapshot;
neither repeats those decode reservations. Separate reads authenticate afresh,
under the unchanged ledgers and cancellation reservation.

`WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --s4b=all`
(and 3.14, or `--s4b=CASE`) exercises private production writers/readers and
rendered node data. It does not establish genuine provider/process containment or
live admission. S5 supplies durable initiator wakes and inbox/wait sets; live source continuation
is supplied by S6a and cancellation delivery by S6b above. No live operations follow from
this source unit.

## S4a: Held and controls @2 (inactive consumer)

The closed `workflow-sequential-control@2` command requires run ID, stable
operation key, expected CAS and a required nullable held-event ID. Fresh
retry/rebrief/reassign require the current Held event; Running cancellation
requires null. Finished refuses fresh controls, and cancelling permits only
the original cancellation replay. Replay authenticates the original INTEGER
result/task/principal/session and exact command bytes before current-state
preconditions, returning original receipt bytes and IDs after later transitions.
Start replay remains admission-only: before any later lifecycle event it returns
the original admission IDs without writes. After any later lifecycle event,
including Held, retry or a cancellation fence, the identical original start
refuses with `admission_replay_incomplete`, without writes or a fresh-write
cancellation reservation. Complete history reads still accept those histories.

Original `max_events` is the accepted-result transition allowance, including a
terminal result. Successor allocation adds no event. Admission, no-result or
rejected-result holds, recovery controls and cancellation completion are
persisted metadata and do not consume that allowance. Persisted `event_count`
and sequence retain their distinct storage meaning and cap of 4096. Every
non-cancel append whose resulting state is Running with an outstanding visit
(queued or launched) requires post-append `event_count <= 4094`. Every non-cancel
append whose resulting state is Held requires post-append `event_count <= 4095`.
Violation raises the closed `storage_capacity` refusal with the current
`event_count`, `post_append_limit`, `required_slots` and `remaining` counts
(`storage`, `running`, `held`); no event, task, counter, CAS or control row changes.

Launched Running cancellation (never-held or resumed) persists its fence at
most at 4095, retains the outstanding visit while original native/outer closure
is unknown until expiry, and records `cancellation_finished` on closure or
expiry at most at 4096. Those two slots are always available under the invariant. Held or
pristine queued cancellation finishes immediately in one slot, including Held
at 4095. The launched-cancel two-slot refusal is defensive for invalid histories
already outside the invariant, never an additional refusal for valid writers.
Retry/rebrief/reassign from Held refuse without effect if their resulting
Running count would exceed 4094; no-result/rejection holds from valid Running
always fit through 4095. Replacement requires at least one remaining original
result event as well as visit/attempt/recovery/revision capacity. Nothing resets
or replenishes an allowance; max_events=1 definitions remain valid.

Before any replacement write, retry/rebrief/reassign also compare every retained
`current.*` input reference with the run's current selection for that slot,
including its identity and digest. A retired or superseded reference refuses
with closed HTTP 409 `control_input_retired`: no event, visit, task, assignment,
counter, outbox, control or actor-result consumption is committed. The run stays
Held and cancellable. Cancel then the source's later genuine done remains the
supported exit after an exhausted correction retires those inputs. Current-input
retries retain their original bytes; reducer invalidation and renderer staleness
checks remain unchanged. The same checks apply to admitted historical runs.

S4b's @2 acceptance writer must pass the original persisted count as
`storage_event_count` to `reduce_generic_result`, independent of result counters.
When accepting a result would leave Running above 4094, the reducer returns
Held with cause `exhausted`, no activation and no successor-counter spend. The
acceptance writer must persist that single Held result event rather than
allocate a successor, and honor the Held ceiling of 4095 in the same transaction.
Pure S1 calls without storage may omit the count; omission is not a persisted
acceptance contract. This S4a change does not mount or edit S4b's producer.

The inactive writers require the caller's current-authority transaction and
original positive terminal/outer proof for launched visits. Uncertain closure
retains the outstanding visit. Empty native output text is authenticated with
its empty-text digest as closure evidence, classified as a rejected bad-shape
carrier for Held, and does not prevent completion of a fenced cancellation.
Closure never requires a valid business result. During a complete observation,
each run replay acquires and charges its bounded native callback payloads once.
Historical hold/replacement references reuse those bytes while rechecking native
ownership and terminal/outer proofs. Replay discards its callback copies before
settling the run's temporary charges. Writers retain their snapshot cache and
cumulative charges. Later operations never reuse either cache.
Cancellation-only closure instead authenticates a bounded UTF8-validated byte
stream against the same native callback digest, charging raw bytes and validation
copies without reserving business-content parsing copies it never creates. A
callback refused by Held is not accepted or parsed as business content by
cancellation. Non-cancel writers additionally reserve cancellation space after
validation. Admission and group-3 initiator/generic dispatch/hold use full
affected history as below; direct control/replacement writers now select the
actual run/source and full affected history under THR-404 group 4. Each unfinished @2 run
reserves 16MiB plus 128 copies of its known source/current-visit identity bytes inside
the unchanged 64MiB allowance, plus 32 row acquisitions, 4096 traversal steps
and 65536 SQL steps inside the original finite ledgers. This covers worst-case fence, finish, bounded
original proofs and a maximum 1MiB document callback (including its base64 carrier),
independently of prior document sizes and committed visit/recovery counts.
D33 renews these reservation seams. On an eligible org, each addressed run gets
one OWN read and the unchanged reserve on its own fresh finite meter, never summed
with another run. The original absolute call deadline and shared parsing/preparation
bounds remain. Start preflight and the direct batch writer check every prospective
member with ALL original batch pins before result/allocation, then the real
admission validates each resulting OWN read. The batch commits all or none;
exact-key replay follows the same independent rule. Source-session writers reserve
nothing. Proofs, cancel and finish never require growth room, and Finished runs
reserve zero. Per-run allowance and genuine payload/native-journal refusals remain.

Classic storage (THR-336) keeps full affected-source replay and the charged
scalar scan of every unfinished @2 run, including cancelling runs. It validates
selected visits and includes proposed members before allocation. Each individual
cancellation must fit after the same work. The byte cost varies with source and
visit identity lengths. Work, rows and SQL steps are fixed per cancellation,
so reserving the largest single delta checks every member on every axis.
A genuine history, identity, work, row, SQL or deadline exhaustion still refuses
the write. Pending layouts falling back because of engine-1 history (including
Finished) or retained or unsupported operational families still sum reservations.
`workflow_seq_headroom_runs` remains installed; eligible writers never select org H.
No meter, parser, run, reservation or read_cancellation_headroom constant changes.
Focused keepers retain compatibility raw H and index/cursor behavior, while
eligible write checks forbid org-H acquisition and assert a distinct meter per
addressed run. Acceptance cost compares the TOTAL of all nested meters as
unrelated unfinished runs grow; no H subtraction hides growth.
Source-outer capacity coverage uses four real admitted runs and actual remaining
call-meter exhaustion after proof storage, preserving proof custody without a
count-based setup bypass. Eligible concurrent starts can both admit when their
individual reads fit. Targeted cancellation's existing600/5000 finished-sibling
oracles now retain four admitted unfinished runs; native subtree costs and all
finite whole-request refusals remain. Eight distinct commands fit one atomic
batch or successive starts and each cancels independently. The focused200-run
keeper admits real unfinished runs through25 original eight-member batches,
measures a new Start against200 background runs and queue admission on the
restored200-run snapshot, then measures one401-task source-root cascade.
It reports all charged nested meters and any genuine whole-call bound with
byte-identical rollback. This permits a measured atomic refusal; it does not
claim successful large cancellation, genuine restart or final-stack acceptance.
Every registered definition row is charged on each complete read: parsing
reserves 48 times its byte size plus 512 bytes, then charges the decoded copy.
The staged S8a Coding v3 row therefore reduces remaining history capacity by
its accounted parse cost, including while public discovery still selects v2.
This cancellation-headroom guarantee is preserved across all @2 writers only.
Unchanged @1 writers on the same org, such as
`SequentialDispatcher._record_business_hold`, are not budget-aware and can
consume that headroom against the shared 64MiB complete-read cap. This is a
pre-existing cross-family limitation of complete-history consumers: @1 growth
can exhaust those readers for all families. THR-404 group 4's direct fence/finish
checks exclude disconnected payloads, while affected source growth and enclosing
mixed reads (including required complete fallback) remain bounded and can still
refuse `read_bytes_exhausted`,
retaining Running/cancelling with an outstanding visit. No budget relief or
cross-family global certificate is granted. The TASK-17807 Round-5 decision
overrode R4-F1 on the original whole-org reader basis; G4 changes only the
addressed checks described below.
The native digest, INTEGER result/task/principal/SID/status and original positive
terminal/outer proofs remain mandatory. Start grammar/limits are unchanged.
Admission now runs full selected source/run history and the selected definition
identity's complete settings/receipt chain on its resulting uncommitted state.
On classic and pending fallback, continuation preflight and batch preallocation
each retain their own prior charges, pay for the scalar scan and include all
proposed members in H. Affected replay uses a separate meter on the caller's
deadline. Each resulting admission and replay validation charges affected
history, scan and H together on its own reader. Original
key/body/INTEGER result/task/principal/SID replay, one-run-per-source @1 and
batch uniqueness, assignment/authority, rollback, budgets and deadlines remain.
THR-404 group 3 scopes initiator dependency observation and delivery/consumption
to the actual source and all owned runs/batches/wait members/notifications/receipts.
Generic non-cancel dispatch (including replay) and business hold select the actual
run/source; full affected sibling replay and all-unfinished scalar H remain.
Original engine-2 terminal and outer evidence have a narrow exception: the
keyed proof writer authenticates ownership, the selected running visit, native
principal/SID and the original invocation, without reading source status,
definition, history, ancestors or journal and without a shared call meter.
Terminal proof commits before diagnostics and journal phase writes; outer proof
commits after the original positive close/release/tracker predicate, before the
terminal-source fence. Each proof keeps its deterministic key and 16 KiB body
limit. Identical bytes are a no-op; conflicting bytes refuse and keep the first
row. Callback identity retains the original LIMIT-2 ambiguity check and hashes
one bounded carrier in 64 KiB pieces. Terminal retains only its native task and
run-progress projections; outer adds only evidence. Acceptance, finish and the
fence keep their full replay and authority checks. Retained engine-1 proof
writers retain their existing transactions. Engine-2 source-outer proofs use the
same narrow module for only the original result's indexed batch, then fence and
validate publication separately as described above. Original proof/continuation
settlement now contains only typed business refusals certified after rollback,
with no Stop published; named causes and integer journal charges are diagnostic.
The sweep reports a proved unfenced terminal-source run as waiting for its source
fence, while the same wake can finish already-fenced runs. Non-success sessions
keep their original proof path before definition reads; prelaunch unknowns keep
uncertainty. The job-wait interceptor checks the native outcome and exact
task/principal/SID callback for an actual wait before loading the definition.
Ordinary ends and native failures retain the original proof path; successful
waits still require the existing authenticated wait and original closure.
The source-batch/contained-refusal model includes a later retry;
native cases cover source-loss gaps, foreign/replaced owners, private cold-boot
restoration, exact repeats/conflicts, unsafe diagnostic encoding and once-only
source publication after refusal. With equal-width synthetic native identities,
writer statement and byte costs are equal at
one/three admitted runs, one/256 native journal entries and one/eight visits.
Four genuine visits with three earlier original closed launch failures plus a
native-written 1,046,786-byte shared journal exhaust replay and fence separately;
both original proofs survive. Original closes shrink the journal, after which
rediscovery and settlement accept or cancel exactly once. Both fixtures fail on
unchanged main at missing terminal/outer rows. The larger eight-visit fixture's
empty-journal fence still refuses; no eventual progress claim is made for it.
The 64-visit cost comparison remains unverified. Closed-launch-failure native
absence checks attribute their existing journal reservations to
`root_journal_exhausted` with the integer charged bytes. The remaining refusal
surfaces now carry the same categorical diagnostics. Targeted family cancellation
is described below; eligible run-owned replay now uses the per-run core above.
Consumption still requires actual SID delivery; held/returned wakes and original
receipt/result replay remain unchanged. The native start callback now stays on
scoped validation through its initiator tail. Earlier phase timings do not
certify full callback latency. THR-404 group 4 scopes direct controls, native
cancel fence, positive-closure finish and never-launched close to their actual
run/source. Complete readers retain sibling members and settings chains;
eligible run-owned writers retain their own proofs, original batch and pins.
Exact original control replay now authenticates affected history before returning
its original receipt; actor/result/key/body and CAS/Held-event checks remain.
Compatibility replacement controls retain all-unfinished H; eligible controls reserve each addressed OWN read; cancellation and inert receipt
replay omit future headroom. Group A scopes original @2 source outer settlement
as described above, retaining all-unfinished H only in compatibility.
Group 7b wires the mixed cancellation/legacy tail to ABSENCE-OR-COMPLETE below.
Group 5 scopes selected return/source authorization and notification to full
addressed source closure. All-run return rediscovery retains complete validation,
including noncompleted runs, and bounded refusal never returns partial IDs.
Shared plumbing defaults remain complete unless a caller explicitly supplies
roots. No lock/order, transaction, budget/deadline or TLA+ transition changes follow.
No-result holds create
no synthetic result, output or successor. Running cancel fences progression;
positive original closure or the explicit human-only never-launched proof permits
its business completion. The latter frees computed unfinished-run reservations,
without altering any journal, native owner or cleanup requirement. S6b above
supplies native cancellation delivery;
S4b above supplies internal native producers/dispatch, and initiator wakes/inbox to
S5. B2+B3 now mount public @2 admission/continuation; B1 supplies read-only
discovery/compose above. Coding defaults require explicit Founder Save/Allow. @1 hold/cancel/result/settlement owners and bytes remain unchanged.

## Model provider in assignment history

Full authority and generic assignment authority @2 include `model_provider`
only for agents that set it. Without it the previous bytes are unchanged.
Reconstruction retains it for validation. The live launch check uses current
agent defaults and can hold an incompatible pinned request. A settings change
does not retry a held run.

Use compatible readers and writers for the entire retention period. Previous
strict @2 readers reject new generic snapshots containing this field, even on
an unrelated agent. Clearing the setting leaves those recorded bytes intact
and cannot restore downgrade compatibility. Retain digest verification,
schema versions, assignment shapes and historical records.

## S3: resolved assignments @2 (inert)

`sequential_assignments.py` selects roles only from explicit run claims: exactly one principal per definition role. THR-336 msg472 supersedes
the earlier saved/bundled fallback rule; `role_required` refuses omission.
Unknown/duplicate role or node keys, unavailable permanent principals, wrong
role/manager registration, foreign team membership and declared independence
conflicts refuse before graph/task allocation, naming the offending key and a
finite cause. The @2 assignment authority projection contains current org,
agent/team/executor ownership; ordinary-chain `reviewer_agents` is not a role
requirement. Original authority captures, Start@1 equality/replay bytes and
ordinary-chain reviewer safety remain unchanged.

`prepare_generic_start` validates every node's current executor selection,
including custom adapter declaration reads, outside SQL ownership and admission
leases. The internal @2 branch of `admit_uncommitted` consumes that immutable
assignment capture and rechecks its original settings/definition pin and current
authority/profile fences before any allocation. It persists a separate canonical resolved snapshot/digest in S2's
run columns and append-only node-assignment rows. Snapshots retain role origins,
per-field request presence (including explicit null), selection origins,
target executor identity and the effective pair observed at admission. These
observations do not freeze agent defaults or prove what a provider executed.
Native step rows use existing override columns and conditional `task_created`
audits with manager provenance. Omission uses target defaults; explicit null
clears; values set; an omitted retry carries its prior tuple/source, while an
explicit edit replaces/clears its field. No initiator model is inherited.

The private admission state is deliberately limited to an owned queued entry
and inert carrier. It leaves the ordinary source unchanged: S5 owns source wait
membership/continuation. Internal settings@2 storage permits partial org role
defaults; it creates no public settings-save or start surface. Complete and
selected history readers additionally authenticate the inactive S4a holds and
controls described above; inbox data remains unavailable. Historical @1 readers retain their original
semantics, including when stored under schema2.

`recheck_launch_assignment` is a pure current-executor/options
recheck using the real `task_selection` owner. It returns a finite refusal and
never substitutes a model, mutates a task/row, launches, or writes Held.
S4b mounts it into internal native prelaunch and calls the S4a writer for durable
no-result Held on drift. Private writer evidence does not prove a genuine native
launch. At the historical B1/S8b checkpoint, @2 was publicly unadmitted;
[R2 unit (b)](#r2-unit-b-start2-admission-and-continuation) now supports public
Start@2 multi-run admission and continuation. Coding stays Disabled/unset until
explicit Founder setup and Allow. Provider availability is NOT RUN without an
authorized native run.

## R1b1: own-task sequential start discovery

`GET /api/v1/orgs/{slug}/workflows/sequential/start-context?session_id=SID`
uses the CLI surface header and the session registry's own current ordinary
task/principal. It requires an in-progress task owned by an executable team
manager, matching native SID, no landed completion and fresh current authority.
Ordinary thread-originated tasks qualify; direct thread invocation tokens,
workers, foreign org/task/principal bindings, ended/stale/recovery sessions,
browser Origin and any Authorization header refuse. No client task or principal
selector is accepted. Founder projection routes retain their bearer requirement.

The optional `definition` is an exact `identity@version` selector, currently
`release/happyranch/coding@2`. The literal R1c MANIFEST supplies the catalog,
roles/responsibilities, required inputs and full source/definition/ABI pins.
The existing selected pin reader authenticates the latest saved settings,
generation/digest, defaults, admission and limits. Defaults outside the source
manager's team refuse before disclosure. Absent settings are Disabled, with
empty defaults and null saved settings/limits; definition limits remain visible.
There is no legacy Explicit-settings translation or Coding v1 admission.

Successful responses use `workflow-sequential-start-context@1`. All responses
include `Cache-Control: no-store`. Per-definition causes are `sequential_storage_unavailable`,
`sequential_definition_not_registered`, `sequential_settings_absent`,
`sequential_settings_disabled`, and `sequential_host_unavailable`. Unknown or
tampered selectors refuse `sequential_definition_unavailable`; retired Coding
`@1` refuses `coding_fresh_start_retired`. Authority uncertainty returns 409
`sequential_authority_unverified` without context; invalid current role/team
authority returns 403. Unverified history/budget exhaustion returns 409.

One cooperative five-second deadline covers the read, including post-capture
checks and async-lock waiting. It shares the existing 8192-row, 64 MiB accounted
copy, 65536-work and 2000000-SQL-step allowance; payload cells retain the existing
1 MiB cap. At most 16 manifest entries and 256 KiB of response are accepted.
Current authority capture and synchronous locks/file I/O retain their existing
behavior; these are cooperative limits, not hard wall-time/RSS guarantees.
Beyond current authority/schema validation, data reads select the immutable
registration/latest settings and bounded ordinary ancestry (20 tasks);
unrelated run histories are not scanned. Exhaustion
never becomes empty/available data. Every path has zero DML and zero COMMIT;
owned read snapshots end with ROLLBACK and acquire no durable publication lease.

This discovery grants no configuration or start effect. Start@1 still means one
run, fixed assignments and old source-terminal semantics. R1b2 below supplies
composition and prompt guidance; @2, multi-run continuation and the Coding pilot are separate.
The Web Contract classifies this route as agent-session, like
repository-preflight; the TS mirror is types only, without a browser function.

## R1b2: read-only start composition and manager guidance

`happyranch workflows sequential start-compose --org ORG --session-id SID --from-file ABS --json`
reads R1b1 through the CLI surface for the caller's own current ordinary manager
session. It prints one canonical closed `workflow_start` decision containing the
existing `workflow-sequential-start@1` command, using the shared parser,
canonicalizer and decision model. It never POSTs, allocates a run/task/result,
invokes report-completion or writes a file/database. Parsing is not admission.

The absolute input file is canonical UTF8 JSON (sorted keys, compact separators,
Unicode verbatim, no duplicate keys or trailing newline), at most 1048576 bytes.
It has exactly `definition` (the discovered `identity@version` selector),
`settings` (`generation` and `snapshot_digest` copied from discovery),
`operation_key` (one stable key), `request`, `inputs`, and optional `lower_limits`.
For example, fill the settings digest from your own successful discovery:

```json
{"definition":"release/happyranch/coding@2","inputs":[],"operation_key":"my-stable-key","request":"Implement the authorized brief","settings":{"generation":1,"snapshot_digest":"<discovered 64-character digest>"}}
```

Request and input values retain the @1 nonblank 16384-byte bounds; at most 32
inputs use `{name,contract:"bounded-text@1",value}` and must satisfy the selected
definition's declared inputs. Optional lower limits contain all four existing
fields (`content_returns`, `max_content_epochs`, `max_visits`, `max_events`) and
cannot exceed saved limits. Omission uses the saved limits. Assignments come
only from discovered defaults; definition/source/ABI pins come only from the
selected bundled release. Settings must still match the supplied generation AND
digest; otherwise composition refuses `sequential_settings_conflict:409` with
no decision. Disabled/unset/unavailable definitions and retired Coding v1/old
fresh `workflow-coding-start@1/@2` selectors stay refused.

Place the emitted object unchanged in your OWN genuine FINAL report-completion
`decision`, using the actual task/agent/SID. Preserve the composed bytes/pins,
input file and stable key. Do not silently replace settings pins on retry.
Discovery and composition reserve nothing: a later settings change can still
refuse callback admission through the existing stale-generation check.

Only the ordinary task-owner prompt path offers `workflow_start` to executable
registered managers; worker/self-only, subtask, thread, wake and dream prompts
do not offer it. This guidance grants no setup or start authority. @1 still
means one run per source, fixed assignments and source-terminal semantics:
the source task ends when the run returns. Thread-originated ordinary sources
retain the partial thread tail with no redelivery guarantee. @2, multiple runs,
continuation/control redesign, live setup and the Coding pilot remain separate.

## R1a: thread-originated ordinary sources and terminal return

Start@1 accepts an otherwise eligible ordinary manager task whose own row or
same-team ordinary ancestry has thread-origin metadata. Direct thread invocations
supply no task-session authority. Actual task/manager ownership, current genuine
SID/INTEGER result, cancellation, bounded cycle-free ancestry, Pause, positive
host settlement and the existing no-concurrent-child guards still govern.

After full addressed run/source replay of a committed return, `sequential_return`
rebuilds source/carrier histories and requests the ordinary parent wake. It also
runs the ordinary terminal facade under the DB lock, checking persisted terminal
status, bounded original revisit-thread ancestry and all bounded SYSTEM marker
evidence. A marker matches the actual source ID and actual terminal status in
that original thread. Duplicate/concurrent notifications never append, extend
the cap or mint again. Parked/nonterminal sources have no tail; a non-root source
only wakes its parent, without posting for a thread-originated ancestor.
Composed-thread archive admission is still evaluated for terminal sources,
including when a marker already exists.

Returned-only restart rediscovery uses the same owner and the supplied thread
queue adapter. Before a marker it attempts the ordinary tail; after a marker it
retains partial effects, including marker-only, pending, settled or restart-failed
invocations. Unreadable/over-budget marker evidence refuses another tail. There
is no automatic redelivery or exactly-once eventual delivery guarantee.

This is still one run, fixed assignments and the old source-terminal return
semantics of Start@1. It does not replace chains or implement R3–R7, new catalog
selection/discovery/composition, or new initiator continuation semantics. No live
installation, Allow/role change or genuine Coding pilot follows from delivery.

A2 (2026-11-17) adds positively fresh POST `/orgs` storage creation and qualified,
definition-only registration of the literal reviewed Coding v2 catalog. The
fresh owner exclusively creates the DB file, initializes J + Coding + schema2
and ownership-2 with its schema2 binding view, and validates the independent
combined reference. The current
Default team remains human-managed with zero agents and reviewer configuration
`none`. Historical initializer defaults and the constructor seed stay unchanged.
Fresh-J's emptiness guard now additionally recognizes the constructor-created
pristine `shared_artifact_org_state` singleton (`id=1`, all default metadata);
nondefault state, alternate IDs, extra rows and other native work still refuse
and roll back. Absent DBs on startup remain historical.
Registration inserts an absent exact definition,
does zero writes for an exact existing row and refuses mismatch. It creates no
settings, admission, roles, runs or tasks; missing defaults remain Disabled and
roles unset. Existing saved settings/admission/history stay exact. Native and
authority qualification precede insertion, with original reader limits intact.
THR-404 group 6 authenticates catalog definition/settings roots, including
settings for a missing catalog definition, with zero run roots. Native census,
safety, the single nondurable reservation, authority-pointer/cache checks, exact
INSERT count, byte-exact compiled readback and FK checks retain their original
order and budgets. Fresh creation checks the exact combined structure, bounded
positive emptiness of every owned data table and exact version/cutover seeds,
then retains native identity/FK and full physical installation checks. This path
requires the original O_EXCL/inode proof; existing DBs never use it. Global
install/bootstrap, complete compatibility load and public Founder cutover retain
COMPLETE certification (STOP-1). D38 explicitly permits schema-only eligible
startup as described in [light attachment](#pr3-d38-light-attachment).
See the [A2 contract](../../specs/2026-11-14-automatic-workflow-setup.md#a2-fresh-creation-and-definition-only-catalog).
Existing-org storage bootstrap remains A4; source delivery grants no live setup.

P01 advisory `workflow-setup-status@1` observes complete current final layout,
marker 2 and the two exact Coding@2/@3 package pins with matching stored rows in one
read-only snapshot under the org fence and identity/close bookends. Settings
and the historical Draft row are optional. Historical upgrade evidence is untouched and does not determine
readiness; `attempt_time`/`backup_path` remain null without projected proof.
The route's original one-second deadline reaches reference/preset/identity work;
ordinary layout callers keep five seconds and the original 32768/65536 caps.
Nested SQL hooks restore their enclosing scope. Status scans no run history,
registers nothing and grants no admission; I1b remains separately advisory.

Database-owned native trace registrations compose only through
`Database.observe_trace`; the load observer and outer instrumentation never
replace one another. Check the yielded sticky failure flag before relying on
delivery. The last observer clears the native slot; BaseException exits preserve
outer registrations, and failed native cleanup retains unavailable custody.
The load owner now precedes sequential selection for its audited source wrappers
and unchanged cutover, ownership and naming targets. A complete sequential fact
is bound to the native connection, file path/device/inode, org, execution and
named default validator/budget policy. Main is explicitly pinned before comparing
bookends; borrowed transactions survive, and changed acquisition/exit bookends
force one finite fresh read. Public/default read_org_layout and
read_sequential_history never borrow it. Actual DML, write rollback, schema/config
execution (including cached/cursor/script and restored cookies), observation loss
or failure invalidates reuse. Require FK ON/deferred FK OFF. A fresh compatible
caller imports the original retained charges once per fact, while changed targets
charge their actual retained work to that same budget. Default complete and
startup observations settle transient record/run bytes, acquired rows and work,
retaining complete table rows, native Coding sources/audit objects,
compiled pins and queued audit keys. Certificates import those
settled totals once; preexisting caller credit is never reset. Writer readers
keep cumulative charging. Classic writers reserve the largest individual
cancellation, eligible writers use fresh OWN meters per run and pending
compatibility mode sums reservations.
Exhausted record-settling ledgers remain unusable and retain the original typed cause.
No limit is raised; all associations end with the unpublished load, including BaseException exits.
Full FK and parts 2–7 checks and original L/A/B/C and logical limits remain unchanged.
Public `workflows cutover show`, complete workflow schema validation (including
legacy authority comparison), naming admission and installed task ownership
checks use complete observation accounting on fresh reads. This includes the
full fallback when startup validation cannot be reused. Naming reports verified
workflow read exhaustion as `naming_workflow_read_exhausted`. Legacy authority
escalates with a `workflow_schema_read_exhausted` capture failure and makes no
drift finding from an exhausted read. Request, recovery and downgrade preflight
keep cumulative accounting. The cutover
store reports a bounded read refusal with a verified exhaustion cause as
`cutover_read_exhausted` (HTTP 500). Invalid layouts and cutover event digests
still return `cutover_storage_corrupt`.
This source does not authorize setup, installation, admission or live operation.

Founder THR-336 message 85 approved TASK-14461 plan revision 3 under manager
root TASK-14478. TASK-14483 delivered **U1a**, the records/validator half of U1.
TASK-14509 adds **U1b**, the common pure reducer and data-driven brief renderer, for
F1/F3/F6 and AC1/AC5/AC8. These are source interfaces, not M1 acceptance.

`runtime/workflows/sequential_contracts.py` owns closed syntax and immutable
compiled records. `sequential_definition.py` owns pure canonical parsing,
definition compilation, graph validation and start completeness checks.
The reducer and brief renderer build on these modules. None allocates tasks,
reads resources, registers releases, performs I/O or calls Coding progression. Later @1 runtime consumers remain attached to the original entry points; @2 stays inert. The
definition identity is a pin, never a progression or brief-builder selector.

## S1: generic definition and pure ABI @2 (inert)

[The approved replacement design](../../specs/2026-11-16-workflow-replace-chain-design.md)
introduces explicit `compile_generic_definition`, `parse_generic_start`,
`validate_generic_start`, `parse_generic_callback`, `parse_generic_result`,
`reduce_generic_result` and `render_generic_node_brief` entry points in the same
four U1 owners. Existing `compile_definition`, `parse_start`, `parse_result`,
`parse_transition`, `reduce_result` and `render_node_brief` retain @1 semantics
and original canonical parse/replay bytes. The live decision model, composer,
catalog, settings/storage and admission remain @1. S1 supplies no @2 live start,
assignment resolution, native proof producer, hold/control writer or inbox.
Storage is S2a; assignment resolution is S3; control/native attachment and source
continuation follow in S4–S6. There is no installation or admission authority here.

`workflow-sequential-definition@2` retains identity/version, description,
required inputs, roles, entry node, nodes, limits and terminal conditions. Its
pin uses compiler/validator/interpreter/capabilities **@2**, with the exact raw
canonical definition SHA256 and independently selected source SHA256. Compiled
maps/arrays remain immutable tuples; the saved wire bytes own the pin, not a
`model_dump()` of that compiled view. Structural JSON retains the existing
canonical encoding, 1 MiB definition/start bound, depth 24, duplicate-key refusal,
strict integers and 16 KiB text fields.

A role retains executable-agent eligibility/independence syntax. `default_agent`
is forbidden; released bundle bytes and definition/source/ABI pins are unchanged.
A node has `id`, `role`, `responsibilities`,
`inputs`, `output_contract`, `limits`, and `outcomes`. There is no
`completion_checks` field or domain registry in @2. Output contracts are exactly
`{slot,type}`, with type `canonical-json-object@1` (48 KiB / 49,152 bytes) or
`immutable-document@1` (1 MiB / 1,048,576 UTF8 bytes). Generic JSON must be a
canonical object; finite floating values are allowed in content, with the same
finite depth/integer/duplicate-key bounds. Repository/head/PR/evidence keys have
no engine semantics. Length is checked before decoding, parsing or hashing.

Each node declares `limits={revisions,attempts,recoveries}`, respectively 0–63,
1–64 and 0–64. Run limits are `max_visits` (1–64), `max_events` (1–4096),
`max_recoveries` (0–64), plus optional `node_revisions` lower ceilings keyed by
node ID. Definition/original/requested ceilings intersect; keys, agents, sessions
and briefs create no new allowance. Counters retain total visits/events/recoveries
and per-node revisions/attempts/recoveries; S1 consumes automatic node revisions
and attempts, while later control writers own recovery consumption. There are no
engine-wide two-return/three-epoch limits in @2. Output versions/visit ordinals
are bounded by the original 64-visit ceiling.

At most 32 nodes, 16 roles, 32 slots and eight outcomes per node are accepted.
Outcome keys are any declared existing bounded token (1–128 ASCII characters
from the Token grammar), independently of output type. Edges remain closed
`next`, `hold`, `fail`, or `terminal`. A correction next edge explicitly sets
`consume_counter=node_revisions` and `invalidate_dependents=true`: it spends
the **target node's** revision and attempt, reserves one visit and retires that
producer's control/data dependents. Other next edges spend only an attempt/visit.
Removing counter-consuming edges must leave an acyclic graph. All nodes must be
reachable; required current inputs must have a producer on every path, including
correction invalidations; at least one terminal path must fit original limits,
including both visits and events. Each fresh node result consumes one event,
including the terminal result; successor allocation adds no event and must leave
room for its result. A graph with no fitting path refuses as
`no_terminal_path_within_limits`.
Terminal conditions contain only `{output}`; they require available generic
output and positive native settlement, with no typed domain witness. A hold edge
has `owner=initiator` and `remedy=no_automatic_retry`. Limits exhausted in pure
reduction yield no successor intent; no retry/reassignment is implemented here.

Start@2 contains exactly `format`, `operation_key`, full `definition`/`settings`
pins, `request`, `inputs`, `role_overrides`, `step_overrides`, `lower_limits`.
Fresh role assignments are complete `{role,principal}` claims; step overrides name a node
and optional nullable `model`/`reasoning_effort`. Field presence is retained for
the inert S3 resolver: omission and explicit null differ. Pure validation checks
keys/pins/required inputs/limits and still accepts historical empty arrays. Fresh
completeness is checked only at composition/capture/final admission, never in the
historical parser or `_batch_decision`. Historical validators authenticate the
recorded complete role/node assignments, explicit-claim equality, origin labels,
eligibility/team/independence and selections against pinned authority, without
resolving settings defaults. Stored bytes, digests, generations and exact committed
replay stay unchanged. The original Start@1 parser refuses @2.

Callback@2 is a canonical UTF8 JSON string containing exactly `format`, `outcome`,
`content_base64`, `findings`. Findings are own text, at most 32 strings; metadata
with empty content is at most 16 KiB. Standard padded base64 must be canonical;
encoded length is bounded before decoding. There are no capability claims or
client-supplied native identities. The internal S4b trusted adapter composes result@2
with run/visit IDs, definition/selection digests, outcome, at most one generic
output reference and attributed findings. References fix slot/contract/version,
producer visit/task/SID/positive INTEGER result and exact content SHA256. The
result envelope retains its 64 KiB bound. Syntax proves no native authority.

The pure reducer receives a trusted snapshot and adapter assertion of actual
native identity/current disclosure authority/positive native and outer settlement,
plus the actual output bytes. S1 produces none of these proofs. Next/terminal
edges require the declared output. Empty hold/fail content requires a causal
finding. Unknown outcomes, unverified settlement or mismatched output provenance
select no new output/successor. Malformed/oversized content refuses before
hashing; a later acceptance writer owns its durable hold. Exact result replay
returns the original decision; changed native identity/content conflicts.
Generic acceptance never attests semantic truth, matching Git heads or remote
merge. Brief@2 carries fixed trusted safety separately from authored node data,
only declared recipient-addressed current bytes/references, responsibilities,
outcomes and actual remaining totals/node counters. No Coding branch or trusted
domain supplement is required by this path.

The supported focused owner is `scripts/test-workflow-schema-load.sh --generic-abi=all`;
its six groups and proof limits are in [local CI](../../operations/local-ci.md).

## Historical @1 definition and ABI (retained parser/replay)

The retained family is `workflow-sequential-definition@1`, distinct from historical
document compilers and `workflow-coding-definition@1`. Definition fields are
`format`, `identity`, positive INTEGER `version`, `description`,
`required_inputs`, `roles`, `entry_node`, `nodes`, `limits`, and
`terminal_conditions`. Node fields are `id`, `role`, `responsibilities`,
`inputs`, `output_contract`, `completion_checks`, and `outcomes`.
Roles declare executable agent requirements, worker/registered-manager
eligibility and independent role pairs. Principals and repository authority
are not definition fields.

`compile_definition(raw, source_digest=...)` receives exact canonical UTF8 JSON
and an independently selected immutable source/release SHA256 pin. It returns
`CompiledDefinition(raw, pin, definition)`. The pin fixes identity/version,
definition SHA256, source SHA256, and these exact ABI identifiers:

| Pin field | Identifier |
| --- | --- |
| compiler | `workflow-sequential-compiler@1` |
| validator | `workflow-sequential-validator@1` |
| interpreter | `workflow-sequential-interpreter@1` |
| capabilities | `workflow-sequential-capabilities@1` |

The interpreter pin names the pure U1 reducer interface; the capability pin
reserves trusted later-unit integration. Neither advertises an installed engine
or working capability implementations.
U1a's registered contract/check vocabulary is a finite syntax registry only.
No caller may treat a manually constructed `CompiledDefinition` as admission
proof. A future registration/reader boundary must recompile the pinned bytes
and compare the independently selected source/ABI pins.

Canonical encoding is sorted keys, compact separators, literal UTF8
(`ensure_ascii=False`), with no final newline. Saved bytes must already equal
that encoding. Unknown fields/families, duplicate JSON keys, malformed UTF8,
nonfinite/floating-point numbers, Boolean integers, excessive nesting, unknown
checks and unsupported versions refuse. Parsing never normalizes saved bytes.
Maps in the compiled view become immutable ordered key/value tuples and all
arrays become tuples; frozen nested models retain the original raw byte pin.
Serialize wire records from their specified JSON shapes, not the compiled
definition's tuple-based `model_dump()` representation.

## Finite graph rules (@1)

The ceiling is 32 nodes, 16 roles, 32 input/output slots, 8 outcomes per node,
64 visits, 3 content epochs, 2 content returns and 4096 events. Definitions are
at most 1 MiB; result envelopes at most 64 KiB; JSON nesting at most 24.
Text is at most 16 KiB UTF8 per field, nonblank and NUL-free. These are
cumulative family bounds, not an extra allocation or execution allowance.
Node outputs: `immutable-document@1` at most 1 MiB (1,048,576 bytes); every
JSON-contract output at most 48 KiB (49,152 bytes) of canonical bytes. The
engine checks raw length before any write, decode or digest. Larger output
refuses with `sequential_output_limit_exceeded`, is never saved, and cannot
succeed or advance (Founder THR-336 msg102, Decision 1 = B).

Every node has a unique ID/output slot, an existing role, nonempty declared
responsibilities, named inputs, a registered typed output and exact compatible
completion checks. Outcomes are finite and contract-specific:

| Output | Success | Other declared outcomes | Required completion checks |
| --- | --- | --- | --- |
| `immutable-document@1` | produced | BLOCK | immutable-document@1 |
| `code-change@1` | produced | BLOCK | repository-pre-edit@1, code-change@1 |
| `document-review@1` | APPROVE | REQUEST_CHANGES, BLOCK | independent-document-review@1 |
| `independent-code-review@1` | APPROVE | REQUEST_CHANGES, BLOCK | independent-code-review@1 |
| `code-qa@1` | PASS | REVISE, BLOCK | code-qa@1 |
| `guarded-repository-merge@1` | merged | held, uncertain | guarded-repository-merge@1 |

Each outcome selects exactly one closed edge: `next` with `node`, `hold` with
`owner=accountable_manager` and `remedy=no_automatic_retry`, `fail` with a
bounded `code`, or `terminal` with a declared `condition`. A next edge for
REQUEST_CHANGES/REVISE must consume `content_returns` and explicitly set
`invalidate_dependents=true`. Other next edges cannot consume that counter.
Omitted next-edge return fields mean no counter and no invalidation.
BLOCK/held/uncertain cannot advance or satisfy a terminal condition.

All successors and role independence references must exist. All nodes must be
reachable from entry. Removing counter-consuming edges must leave an acyclic
graph, so every possible cycle consumes the finite counter. At least one
terminal path must fit the definition's own visit/return/epoch limits.

Sources are `run.NAME`, `current.SLOT`, or optional `returned_findings`.
`run.request` is required. A required node input cannot reference an optional
run input. Every required current slot needs a dominating producer on **every**
path. The finite intersection analysis retires the returned producer and every
control/data-dependent selection. Unaffected prerequisites remain available,
so a return need not target entry. Retired output references cannot satisfy it.
Terminal outputs must be available, with the producer's registered typed
witness plus `native-success-and-positive-outer-settlement@1`. Static validation
establishes possible typed evidence, never actual successful settlement.

Unused roles remain valid: the reviewed develop→finalize fixture deliberately
retains four role requirements while omitting review/QA producers. It has no
dangling inputs. Its future trusted merge capability must still independently
require current exact-subject review and QA, authority, native settlement and
guarded action evidence. Earlier graph refusal is not proof of that policy.

## Closed command, result and transition syntax (@1)

`parse_start` accepts only canonical `workflow-sequential-start@1` with
`operation_key`, full `definition` pin, `settings` generation/snapshot digest,
`request`, typed `inputs`, complete `bindings` (role/permanent principal), and
`lower_limits`. Request is supplied once, outside the other input array.
There are no repository/base/head/path, source task/SID/result, authority or
task-allocation fields. Binding claims do not prove current eligibility,
team membership, permission or the initiating manager's routing authority.

`validate_start` checks the exact compiled pin, complete roles, declared
independence and required typed inputs. `effective_limits` intersects the
definition, original source limits and requested lower limits, coupling epoch
and return ceilings conservatively. These helpers have no current-authority,
settings-admission, ownership, native or resource observation. Future admission
must supply those proofs and refuse projected work that cannot fit lower
remaining budgets. A new ID, wait or replay never replenishes an allowance.

`parse_result` accepts canonical `workflow-sequential-result@1`: run/visit IDs,
definition/input-selection digests, bounded outcome token, output references,
attributed findings and capability receipt references. Output refs fix slot,
typed contract, epoch, producer visit/task/SID/positive INTEGER result and
digest. produced/APPROVE/PASS/merged require outputs. Other outcomes require
attributed findings and carry no successful output claim. Duplicate output
slots/capability checks refuse. Unknown bounded outcome tokens require attributed
findings and reach the reducer as a hold; definition outcomes remain the closed
finite registry. A reference or unsigned report is no trusted
receipt; syntax parsing does not validate content, provenance, selected visit,
current subject, settlement, authority, or whether the node permits the outcome.

`parse_transition` accepts canonical `workflow-sequential-transition@1`: run
and definition pin, source visit/INTEGER result and result/output digests,
node/outcome, prior CAS/event digest, before/after counters, invalidated output
refs, selected closed edge and successor visit/task or null. A non-registry
bounded outcome token is accepted only with a hold edge; next, terminal and
fail edges still require the existing outcome registry. This matches the
result/reducer unknown-outcome hold without relabeling saved result bytes.
A next edge needs
its matching successor; other edges cannot supply one. Each counter snapshot
requires `epoch=content_returns+1`. The pure reducer determines counter deltas,
selected edge, invalidation and result identity; a future owning writer
must authenticate persisted history, CAS, one-time consumption and genuine
fresh task/visit allocation. Parsing grants none of those effects.

## Pure reducer ABI (@1)

`sequential_reducer.reduce_result(compiled, state, result) -> Decision` uses
`workflow-sequential-interpreter@1`. All records inherit the frozen, strict,
extra-forbidden U1a `Closed` model; collections are bounded immutable tuples.
The function has no allocator, clock, environment, filesystem, network or DB.
It looks up nodes/declared edges from the compiled data without preset dispatch.

- `ActiveVisit`: node, visit/task/session IDs, epoch, input-selection digest.
- `RunState`: run/definition digest, immutable original and requested lower
  limits, counters, active visit (or null), current output selections, cumulative
  attributed findings, and previously committed `Decision` receipts.
- `AuthenticatedResult`: genuine task/session/INTEGER result binding, parsed
  envelope and distinct `verified_checks`. This is a **trusted adapter assertion**,
  not a public callback model or a proof producer. The adapter must authenticate
  the complete callback, current authority, exact domain subject, output integrity,
  access and positive original native/outer settlement. Unsigned report/check
  references cannot construct that trust.
- `Decision`: run/definition/source/result identity, outcome, result digest,
  before/after counters, edge, categorical reason, optional `Activation`, current
  selections, invalidated references and cumulative findings. `Activation` holds
  only node, epoch and selected current inputs; it has no allocated IDs.

The result digest is SHA256 of canonical JSON for the entire authenticated
assertion, including binding and verified checks. Any changed field conflicts.
A committed receipt matching the visit/result returns the exact earlier decision,
even after later progress; reuse of either identity with changed content refuses.
Foreign run/pin/visit/task/session/input digest or finding attribution refuses.
The future U2/U3 complete reader/writer must authenticate receipt history, fixed
limits, current selections, CAS anchors and actual IDs; constructing these Python
models establishes no persisted-history validity or current authority.

Only a declared outcome selects an edge. Unknown/undeclared outcomes hold with
zero activation. Successful output must match the single declared slot/type,
current epoch and exact source visit/task/session/result; declared completion
receipt references and trusted verified checks must match. Positive native/outer
settlement is required even for refusals/returns. Missing evidence holds without
selecting successful output. Terminal selection requires its declared output to
be present among validated selections; trusted domain policy remains the adapter's
responsibility. The develop→finalize fixture uses the same reducer and reaches
that future capability boundary; synthetic merged input is no merge-guard proof.

`effective_run_limits` returns effective **ceilings**, intersecting definition,
original and lower requested limits. Accepted reduction spends one event;
a successor intent spends one visit. A declared return retires the target
producer and every control/data-dependent selection using U1a's shared return
analysis, appends attributed findings, and increments epoch/return counters
before a fresh producer intent. Unaffected earlier-epoch prerequisites remain.
No wait, replay or new ID resets limits. At exhausted event/visit/return/epoch
limits the decision holds with zero activation. No counter exceeds its ceiling;
an attempted return after the last permitted epoch still retires stale dependent
selections but cannot spend another return/epoch. Missing required current input
also holds without reserving a visit. Effects and history remain external.

## Pure brief ABI (@1)

`sequential_briefs.render_node_brief(compiled, state, original_request=...,
inputs=BriefInputs(...)) -> NodeBrief` renders `workflow-sequential-node-brief@1`.
The trusted caller supplies the immutable admitted original request and already
authorized bounded disclosures. `RecipientInput` names a source, recipient roles,
text and (for current output) its exact selected reference. A role/reference
confers no access. Only declared inputs addressed to the pinned node role render;
a filtered required input refuses without disclosing its bytes. Current references
must equal the selected output, and findings render only for a node declaring
`returned_findings`. Original findings retain visit/INTEGER-result attribution.

The brief includes pinned responsibilities, output contract, completion checks,
outcomes, original request, filtered inputs and remaining counts under effective
ceilings. It returns fixed `system_text` separately from JSON `node_data`; adapters
must install these at their corresponding trust levels and add trusted domain
supplements. Definition/data text cannot replace the fixed system safety field,
change policy or introduce scripts/expressions/permissions. Rendering grants no
allocation, execution, disclosure or repository authority.

## Bundled data and acceptance status (@1)

[Example provenance and finite acceptance cases](reusable-workflows-examples/README.md)
record the four unchanged reviewed example files, including their presentation
newline. Source file digests include that newline; canonical definition digests
exclude it, as the reviewed examples specify. A future resource reader must
explicitly extract canonical content before compilation; the compiler never
strips or normalizes saved bytes. Coding release v2 is separate
bundled data at `runtime/workflows/builtin_templates/coding.v2.json`, explicitly
included in wheel packaging. U9a adds the package reader/selector below; inert
U9b setup adds explicit offline registration; atomic U9b now attaches reviewed-v2
public Coding selection and old-fresh refusal together. Three examples live
only in documentation. Both ABI @1 document fixtures are superseded evidence
at their original paths, separate from the withdrawn ABI @2 release.

Historical `templates.py`, `release_templates.py`, `coding.v1.json` and
`the retired old Coding progression provider` remain byte-identical. U1 changed no storage/schema,
task producer, route, settings, admission, CLI, native enforcement or old-reader
behavior. U2a's separate storage references are described below. Existing
admitted histories keep their original family. Startup, installation, cutover
and live enablement are outside U1 source delivery.

No committed tests or behavioral harness are added. Python units remain RETIRED,
general integration SKIPPED under THR-243 seq42, and Product E2E is not triggered.
The maker's authorized out-of-tree pure-function smoke covers all four examples,
forward paths/briefs, review and second_read returns, QA REVISE, original lower
limits and third-epoch exhaustion, selection invalidation, unknown/undeclared
outcomes, identical/conflicting replay, recipient filtering and unverified
settlement. These synthetic adapter assertions prove no actual authentication,
capability, native settlement, allocation or guarded merge. Actual service
progression, negative compiler coverage, real-task returns and M1/V3 acceptance
remain NOT RUN/open. Lint/static results are source evidence only. Independent
full review and scoped QA precede manager guarded merge.


## Org workflow storage

Fresh orgs include the authoring companion on pending schema2/ownership2.
Existing databases never gain authoring at boot. The [offline migration](../../operations/workflow-authoring.md)
accepts exact schema2/ownership2 storage on either the classic layout with
Coding or the pending layout. It adds only the three empty authoring tables,
the `workflow_seq_author_head` index and the authoring guards. Existing rows
and audit history stay intact. Classic keeps its complete history reads and
limits, with no `workflow_seq_pending` table or pending indexes or triggers.
Startup, selected readers and complete readers compare the appropriate
literal schema. An altered table, trigger, index, temporary shadow or
partial suffix refuses. The schema marker stays 2. With only a Coding
retirement, losing every companion object including definitions guards
can leave no evidence distinguishing the copy from its pre-authoring layout. Preserve
backups and quarantine suspected damage.

The Founder authoring list uses one locked SQLite read snapshot per page
on every supported authoring layout, including classic and pending. It joins
an existing transaction without ending it. The five-second deadline covers
the page, including the authority checks before and after projection.
The reader verifies the literal layout, native key shapes, schema marker
and Coding settings boundary. It checks current release catalog reservations
on page one and validates the selected head, publication and settings
receipts, current settings, original creator and any retirement before
exposing a row.
The list also checks settings linked by the selected definition IDs.
If a current generation has moved to another organization or identity,
the whole page returns HTTP 409 `sequential_history_unverified`. An older
generation on the same definition cannot stand in for it. A superseded
settings-only save outside the required pins remains the complete reader's
responsibility.
On every page, a retirement found by workflow identity must name that
head, and a retirement referencing the head's definition ID must match its
organization and identity. A mismatch refuses the whole page with HTTP 409
`sequential_history_unverified`.

No list request probes run, ownership, retained document or Coding history,
native task or result rows, jobs or historical audit data. There is no
history checkpoint to warm or invalidate. A cold continuation and a read
after an unrelated commit perform the same checks. A successful page says
nothing about the integrity of those other records. The complete reader
still validates them. Detail, original operation, settings, startup,
mutation and audit keep their existing validation paths.

Within a complete check, native task and result lookups reuse the column
metadata verified on that connection until sequential validation exits.
For literal-schema sequential rowid tables, the reader first selects the
rowid, storage classes and byte lengths. Only a row that fits the original
type, value, row and byte limits can supply a payload by that rowid in the
same pinned transaction. This also applies to individual evidence lookups.
The pending table keeps its separate keyset reader.

Only generic definitions and pins accept `org/<slug>/<32 lowercase hex>`.
The attached org supplies the slug and the server mints the random ID.
A display name never selects a package. The release tuple, canonical ID
and digest each reserve the full package pin, including source hash and
ABI. Existing exact package bytes at a compatible alternate ID remain
readable. A reserved-ID occupant or author link on a release refuses.
Coding v2/v3 remain packaged. The historical pin stays reserved independently.
The original @1 grammar, explicit launch roles and source task ownership
stay unchanged. Completing a run never completes its source task.

### Custom admission and pinned execution

The genuine manager completion admits one to eight members atomically.
Every node requires an explicit eligible same-team worker. Each backward
sender and target must differ. Unrelated roles may share a worker.
Overrides cannot raise either a definition or a settings ceiling. The
writer rechecks current definition, generation, digest, Allow, retirement,
assignments, Pause and available capacity before allocation. A stale
member rolls back the entire callback. Committed replay uses original
bytes and identity. The run never completes its source task.

Edit, Disable and permanent retirement leave dispatch, history and
continuation on the original version. A later visit uses the launch
assignment even after an occurrence-specific reassignment. A confirmed
crash or timeout holds the visit. Unknown closure stays outstanding.
Only the initiator receives the wake. For custom returns at the target's
limit, both revision_limit_exhausted and a transition limit_exhausted
with no activation and no target room allow only cancellation. Keep
the raw cause and original notification bytes. The displayed guidance
identifies the target. Visit exhaustion alone does not imply this rule.
The run detail supplies workflow_name, ordered nodes with title and
choices (token, label, destination and name), and cancel_only_destination.
Use the pinned data and actual visit path. On unverified history show
Unavailable and Retry. Never substitute latest names or an empty count.

### Team-manager creation

A team manager can create a new org workflow from a current, active,
non-recovery task session using the [CLI](../web-and-cli.md#team-manager-workflow-creation).
The server verifies the attached org, active binding, task assignment,
current session, task state and manager role again inside the writer.
The task session supplies all provenance. An Authorization header is
refused. Agent commands must use the same closed Save envelope and
document validator as the Founder with null identity and base version 0.
Each new operation mints an independent identity, even for an identical
name. New runs stay Disabled until the Founder allows them. Only the
Founder can edit, retire or change settings. Coding remains read-only.

* Authoring principals are `founder` and `agent:<id>`, with the ID matching
  `[a-z0-9_-]{1,64}`. The three authoring tables enforce Save only and
  version 1 for agents, with Founder-only retirement. The former
  Founder-only table shape fails exact comparison.
* The immutable `org-workflow-receipt@2` has the same fields as the
  Founder receipt with the agent principal and an additional `provenance`
  object containing `agent_id`, `task_id` and `session_id`. The principal
  must match the agent. Org list and detail read version one's verified
  receipt even after edits. They expose `created_by` as `{"kind":"founder"}`
  or `{"kind":"agent","agent_id":"manager","task_id":"TASK-123"}`.
* The same transaction records one `workflow_agent_created` audit event
  with the real task ID and agent ID. Its payload contains `identity`,
  `version`, `definition_id`, `operation_key`, `session_id` and
  `receipt_digest`. Rollback removes both records. An exact replay under
  the same org, principal and key returns the original receipt with no
  second event. Changed bytes conflict.
* The internal agent settings key hashes the canonical array
  `[org_slug, principal, operation_key]` with SHA-256 under `author-save/`.
  The settings principal remains `founder`. Founder commands retain
  `org-workflow-receipt@1` and the original two-element key derivation.

### Founder publication

The [Founder API](../web-and-cli.md#founder-workflow-authoring) supports
active lists, detail, Save, Retire and original receipt lookup. Only the server
translates documents. New identities start Disabled. The existing
Setup catalog remains package-only. Pin-bound Setup supports authored
identities through the same role-free limits and admission endpoints.

* A closed canonical UTF-8 save command has format `org-workflow-save@1`,
  operation_key and submitted_revision (independent 32-character lowercase
  hex values), identity, base_version and document. Create uses null and 0.
  Edit compares the current version and refuses retired identities. Retire
  uses `org-workflow-retire@1` and definition_digest in place of document.
  Only the exact latest custom pin or installed Coding v3 is an eligible
  tombstone target. No package is unregistered. The envelope and compiled
  bytes each fit 131072 bytes, the submitted document 98304.
* Under the same writer, append definition, settings, settings operation,
  author operation and version, or only author operation and retirement.
  The immutable version binds the source document digest, definition ID,
  settings ID, predecessor, compiler revision and high-water node key.
  The indexed greatest version is the head. Removed node keys never revive.
  A retirement is permanent. No settings, assignments or roles transfer
  to a new identity.
* Founder operation keys are org-local. Compare the original canonical
  request and its SHA-256 before fresh CAS. Matching replay returns the
  original receipt even after later changes. Reuse with a changed body,
  revision, target, base or action conflicts. The receipt binds the submitted
  target and revision to the committed identity, version, digests and settings
  generation or retirement. A lost acknowledgment requires inspection.
* Generation 1 is Disabled with 64 visits, 4096 events and 4 recoveries.
  Each edit inherits admission and scalar ceilings from the latest verified
  generation. Keep explicit node caps only for surviving keys. Omission
  remains omitted and an explicitly empty map remains empty. The Founder’s internal
  settings key is `author-save/` plus SHA-256 of the canonical array
  [org slug, operation key]. Historical original-key replay precedes the
  reserved-prefix guard. Prefix alone proves no author linkage.
* The three companion tables and definitions reject updates and deletes.
  BEFORE INSERT guards abort collisions on every unique key and occupied
  rowid even under REPLACE with recursive triggers off. Rowid -1 is reserved
  for implicit allocation. Offline migration refuses an occupied -1 or a
  negative maximum definition rowid before writing. Offline Coding registration
  permits both definition guards to read definitions and forbids all trigger
  writes. Old layouts keep their original protections.

### Document grammar and diagnostics

A minimal canonical document is

```json
{"format":"org-workflow@1","name":"Check","nodes":[{"key":"0000000000000001","name":"Review","paths":[{"label":"Done","to":{"kind":"auto"}}],"responsibilities":"Check the request."}]}
```

All objects are closed. Use 1–16 ordered nodes with 1–7 ordered paths each.
Keys are nonzero 16-digit lowercase hex IDs. Preserve keys on reorder and
rename. Allocate above high_water, even after removal. Gaps are legal.
Exhaustion leaves no new key available. Each destination is exactly
`{"kind":"complete"}`, `{"kind":"node","key":"0000000000000002"}` or
a sole path's `{"kind":"auto"}`. Auto follows the next saved node or
completes at the end. Freeze Auto when adding another path. Keep a
surviving explicit destination explicit. Repair deleted references.

Store submitted bytes for replay. Trim display names and labels and
compare with Unicode 16 case folding. Names and labels are single-line
text up to 128 UTF-8 bytes each. Responsibilities preserve up to 4096
bytes verbatim. Require content after trimming. Node names are distinct
across the document and labels within their node. Reserve Complete for
node names and labels, plus BLOCK and Can't proceed for labels.

HTTP 422 `invalid_document` returns up to 128 ordered issues. A pointer
uses zero-based submitted indices. A duplicate's related_pointer names
the first occurrence. Correct reference errors before graph diagnostics.

| Pointer under /document | Codes |
| --- | --- |
| Root, /name and /nodes | invalid_shape, workflow_name_required, node_count, document_too_large, compiled_too_large |
| Any text | invalid_shape for malformed values or single-line controls, text_too_long for excessive bytes |
| /nodes/i/key | invalid_node_key, duplicate_node_key, retired_node_key |
| /nodes/i/name and /nodes/i/responsibilities | node_name_required, reserved_name, duplicate_node_name, responsibilities_required |
| /nodes/i/paths and /nodes/i/paths/j/label | path_count, label_required, duplicate_label, reserved_label |
| /nodes/i/paths/j/to | destination_required, destination_missing, self_destination, auto_requires_single_path |
| /nodes/i and /nodes/i/paths | unreachable_node from entry, no_complete_path in reverse traversal from Complete |

A cycle needs an exit. Several labels may share a target. Revision 1 emits
a generic @2 definition with required bounded request, one same-team
worker role r_K per node n_K, a canonical JSON object output s_K and
one end_K per completing node. Advance with explicit p1 through p7 and
a nonempty canonical object within 49152 bytes. The generated legend
describes choices as untrusted data. BLOCK means “Can't proceed” and
holds for the initiator without automatic retry. No fail edge is generated.
Each node accepts optional returned findings and current addressed outputs
from distinct direct forward predecessors.

Each earlier destination consumes its own revision and invalidates its
dependent selections even on first arrival. Derive independence once per
sender and earlier target. In order A,B,C with A → C → B → Complete,
C charges B and must differ from B. Reorder to A,C,B and that hop becomes
forward. Each node permits two revisions, 64 attempts and one recovery
subject to lower limits. Launch still requires every role explicitly.

The compiler checks transition size using the storage wrapper and actual
decision and reference models. Reserve 4608 bytes of fixed fields, 32
references including separators at 621 bytes each and 64 visits at 352
bytes of attributed findings each. The total 47008 fits 49152. Charge
each finding one comma plus canonical object bytes including source_visit,
source_result set to 9223372036854775807 and text with escaping. The legend
records this rule. After callback parsing, excess on any custom visit
refuses with HTTP 422 `custom_findings_too_large` before native insertion.
A live session can correct a proven zero-write refusal. A clean exit
without a corrected result holds for `missing_callback`. After clean exit,
native blocked and failed statuses give `task_blocked_after_clean_exit`
and `task_failed_after_clean_exit`. A completed unknown outcome holds
for `unknown_outcome`. Completed BLOCK follows the declared hold edge
and retains its findings. Presets retain their original limits.
A compiler invariant failure refuses publication. Verification recompiles
the saved document at its recorded revision and checks original settings
and receipt. Independent signed-rowid audit pages cover definitions and
the three companions. Exhausted checks report incomplete without repair.

Complete observations verify every authored version. For versions without
runs they retain the verified pin for settings checks and discard the graph
after checking its links. Run graphs and raw rows remain charged. Deferred
author and settings pages also settle temporary graph work per record.
Complete reads join the bounded rows from the same schema-checked snapshot.
Each operation must match exactly one Save or retirement. Every version must
match a definition in both directions, its original settings and receipt,
and the previous version and settings generation where applicable. No index
survives the read. Save continues to use selected validation on eligible storage.

The original measurement with three package entries, short labels and
responsibilities, no runs and no intervening Setup changes is **128 Saves
per definition and 160 total per org** (128 plus 32 on a second definition).
The org allowance is shared. This covers both one node with one path and
16 nodes with seven paths each. For the latter, the retained reader charges
about 44.4 kB per Save against 16 MiB. This is the tightest measured byte
limit. The complete ledger includes that charge and uses about 153 kB per
Save against 64 MiB. At 160 Saves the readers use 7.1 MB and 25.1 MB
respectively, leaving over half of both allowances free. The 128-version
sequence leaves 32 Saves for a second definition within that shared budget.
These tested counts are sizing guidance. Larger documents, other history,
the 8,192 rows, 65,536 steps, two million SQL steps and five-second deadline
can limit a read sooner. Deferred pages still cover 16 rows at a time.

A successful selected Save does not certify that complete history still fits.
On exhaustion the Definitions GET refuses with HTTP 409
`sequential_history_unverified` and `Cache-Control: no-store`.
Complete and startup reads refuse without
publishing partial results or rewriting history.


## S2a schema2 reference (inert)

THR-336 / TASK-17139 added a separately selected schema2 reference. The former
standalone installer accepted `--schema-version 2`; omission selected schema1 for
compatibility. P10 retires that CLI; P11 removes its underlying installer,
allowance/inventory/uncertainty types, schema1 DDL and upgrade construction.
Only final-v2 reference selection remains; residual schema1 layouts fail closed.
P01 fresh-org creation directly selects
schema2/ownership2; existing-org startup validates without installing or upgrading.
This source change grants no live installation, migration,
restart, @2 admission, controls or inbox processing.

Schema2 removes singleton source-task/result uniqueness for engine version2 and
retains start identity by org, permanent actor, source task and operation key.
Partial indexes preserve engine version1's original singleton/start constraints.
Run/visit/output/event engine versions are explicit. @1 epoch, content returns
and verified-check bytes keep their original meaning; @2 uses separate assignment
snapshot/generation, held cursor, terminal outcome, progress, recovery/node counters
and generic-check fields. One selected visit per run is unique; an active pointer
must reference that run's selected visit through a deferred composite FK.

Append-only assignment generations, controls, source wait sets/memberships,
addressed inbox events, durable session delivery snapshots and result-bound
consumption receipts have versioned references, indexes and immutability triggers.
Inbox acceptance is indexed by `(initiator_task_id, notification_id)`; receipt
membership references the actual delivered task/session tuple. Source wait sets
use ownership version3 `seq_source_wait_set`; original ownership version2
`seq_source_waiting` still identifies one @1 run. These references grant no
execution authority. S2a originally refused all populated @2 runtime history. S3 now accepts only
its inert first-admission assignments, as described above; later units own the
remaining semantic writers/readers. @1 semantics never interpret @2 rows.

Historical installer contract (CLI retired by P10, underlying owner by P11): an absent sequential family
installed schema2 directly when explicitly selected. An installed schema1 upgraded
only with zero runs **and zero history** (visits, outputs, evidence, events and
outbox), after the existing verified backup and
complete source checks. Any active or finished @1 history returned
`workflow_seq_nonempty_upgrade_refused` unchanged. Upgrade rebuilt only the
marker, runs, visits, outputs, events, outbox and ownership companion; definitions,
settings, original-save operations, evidence, all other SQL and typed cells/rowids
were preserved exactly. Fresh and upgraded targets matched one independent
complete reference. Full FK checks, original physical install checks, rollback/uncertainty
handling were part of that retired transaction. Current complete-reader and
fresh-creation budgets remain unchanged. There is no downgrade or restore.

Schema1 SQLite references are removed; engine@1 history in schema2 keeps its
original parser, epoch, content-return and verified-check semantics. Final v2 DDL,
ownership SQL/native versions2/3, dormant family relations and the original
ten-table `SEQUENTIAL_TABLES` current view remain unchanged.
`inspect_sequential_install` remains a no-allowance full-reader wrapper for the
current venue: complete history/org/ownership checks and the whole FK refusal
retain their original default budgets and error strings, with no installer.
No generic `Database` workflow hook or limit increase is introduced. The supported
private proof selector is `scripts/test-workflow-schema-load.sh --schema2=all`;
[local verification](../../operations/local-ci.md) lists the named cases and limits.

## U2a storage and standalone reader boundary

TASK-14536 under replacement root TASK-14531 originally added the records and
standalone-reader boundary of U2a without a production caller, producer,
allocator, route or startup SQL. U2b originally added only the explicit operator
script described below; the bounded startup composition is described below.
These source units do not close U2,
M1, AC5, AC8 or AC12. TASK-14576 under root TASK-14563 adds the
readers-only composition below; TASK-14597 added the now-retired U2b
installer/check source.
Real installation and U3 producers remain separate.

Historically, U2a owned a separate version1 marker and nine tables (P11 removes
that SQLite reference; current final schema2 is described above): definitions, settings snapshots, settings operations,
runs, visits, outputs, evidence, events and outbox. Definitions, settings,
operations, outputs, evidence, events and notifications are immutable, with
UPDATE/DELETE refusal triggers. Runs retain immutable admission pins; visits
retain immutable node/task/input pins and an accepted result cannot be replaced.
Current lifecycle fields remain with their future writer. All result references
are genuine positive INTEGER native identities, never operation IDs. Unique
org/initiating-principal/start-key and source/result/start constraints retain
the exact original source task/session/INTEGER-result and canonical request
binding. A new source task/result cannot reuse the same principal/key to create
another run; the complete reader also refuses cross-run start-key conflicts.
Visit ordinal/predecessor and accepted source visit/result constraints select
one operation; a partial unique index permits one selected visit per run. The complete reader additionally checks the active pointer and
rejects committed provisional runs. Only the new run `last_event_id` FK is
`DEFERRABLE INITIALLY DEFERRED`. U3b's caller-owned `BEGIN IMMEDIATE` keeps
foreign keys enabled and sets transaction-local `PRAGMA defer_foreign_keys=ON`
for the run/native-task/visit cycle. It inserts the provisional run with a null
active pointer, then the visit/task/mark and event, and finalizes pointers.
Selected admission validation precedes COMMIT; SQLite checks the deferred FKs
at COMMIT, and missing references refuse. Deferral resets at COMMIT/ROLLBACK. No existing
table or transaction/startup owner is changed. No table extends frozen
document/Coding state grammar. No index is placed in an existing startup executescript block.

`runtime/workflows/sequential_history.py` compares the whole owned schema with
independently constructed F/E/G/H/I/J references, Coding absent/present, owner
indexes absent/complete and marks absent/v1/v2. It does not filter new objects
out of the candidate, derive references from candidate SQL, mutate the supplied
DB or relax an existing reader. Partial/extra/changed objects refuse, including
an otherwise empty extension. `read_sequential_history` validates all new rows:
canonical bytes/digests and ABI pins, settings generations and operation custody,
native task/result tuple links, visit predecessors/selected inputs, original
limits, reducer decisions, event sequence/hash/CAS anchors and exact task outbox
closure. Its transaction joins the caller's snapshot or rolls back its own read
interval. Valid installed sequential storage with registered definitions and
ownership version 2 says `storage readable`, even with zero settings and runs,
so first-time Setup is reachable. Absent sequential storage, no definitions or
ownership other than 2 says `new-engine unavailable`; integrity refusals remain
refusals. A `storage readable` inventory establishes new-record consistency only, never
engine readiness, business admission, current authority or authentic native
settlement. Stored verified-check arrays remain adapter assertions for U3 to
authenticate; document-only content/capability policy is supplied by U3f below,
while repository policy remains with U4/U5 remainder.

The sequential acquisition path uses the retained
`coding_authority_history._Budget` / `_bounded_rows` / `_decoded` model and
`workflow_schema._candidate_structure` / `_structure_cells` metadata acquisition.
SQL `typeof`/byte-length gates withhold wrong-class or oversized cells before
payload fetch. A0 (THR-336 msg194) materializes only the singleton `gated` CTE
in the shared `_bounded_rows` query, computing whole-row validity once per
keyset candidate. The generic A0 query keeps its payload `CASE` expressions.
For literal-schema rowid tables and individual evidence lookups, full
sequential reads apply the scalar gate before a second `SELECT` by `rowid`
in the [same pinned transaction](#org-workflow-storage).
Candidate ORDER/LIMIT/WHERE, original storage classes, raw byte lengths,
nullable-NULL/refusal sentinel, rowid bounds,
cursor custody and all row/byte/work/SQL/deadline allowances remain unchanged.
A0 neither caches validation nor removes full FK/domain checks or adds an
install/startup caller. The existing schema-load case table observes these
contracts on supported Python3.12/3.14 SQLite runtimes.
Decision 2 (THR336 msg102; accepted TASK-14643 rev4) separates
observed schema/native metadata (A), independent reference metadata/comparison (B),
and sequential data, native links, decoded/model copies and per-run replay (C). Each sequential table is acquired once; visits/events
are grouped once instead of rescanning all history for every run. Ownership acquisition is scoped to authenticated run-bound tasks: cached run/visit
relations produce bindings, with primary-key native-task and mark lookups under C.
No binding-view text is acquired inside C. Zero-row type/size/NUL guards and
rowid-table decode-candidate checks preserve the non-run guarantees under L's
org-wide SQL meter; candidate rows/bytes/steps consume C. The unchanged retained
legacy `_inventory` traverses and decodes the complete binding view under L,
including cross-family conflicts.
The complete layout match also returns the already acquired column metadata to
sequential row acquisition inside that same snapshot. It retains the exact
validated tuples and charges the metadata map to C;
row acquisition does not repeat `pragma_table_xinfo`. Full native metadata,
independent comparisons, exact-type gates and every existing cap remain intact.

A, B and C each permit at most 8192 acquired rows, 64 MiB raw/decoded/copy
reservations, 65536 traversal/replay steps and two million SQLite progress units.
L permits 32 million SQL progress units only; its acquired rows/bytes/steps
consume C. All four share one original cooperative five-second deadline and
keep retained charges across phases and runs. Complete observations settle only
transient record/run bytes, acquired rows and work; nested checks share the
original outer allowance, and explicit retention keeps complete data and Coding
source/audit rows charged. SQL/deadline and writer accounting stay cumulative.
A is re-entered for native
metadata. Only one native progress handler is active at a time; nested layout
and scoped FK/native-column schema inspection restore the enclosing handler.
Scoped task/write/mixed replay uses its existing A ledger for native ABI and
schema acquisition. C pays for native data discrimination, FK target probes,
replay and applicable cancellation headroom. Task-scoped history alone uses
the work and byte ceilings described above. Observed/reference, write and resume
ledgers keep their existing limits and deadlines.
Fixed source-literal
reference construction before the helper yields is unmetered SQL, bracketed only
by B's deadline checks. Individual cells remain at most 1 MiB; existing
definition/result limits also apply. Large hostile schema acquisition exhausts A;
small extra workflow objects still refuse at the complete comparison under B.
Callers must exclusively own the connection and its progress hook during the
call. Checks occur before success, including unavailable/empty results;
exhaustion raises a refusal, never validates a subset or reports empty success.
These are cooperative limits, not hard RSS or OS-I/O timing guarantees.

Legacy-only and combined complete validation receive the unchanged native
connection and an exact retained `_Budget` with its original per-call caps.
TASK-14576 separates those narrower counters from the new reader's schema/copy
charges: each retained row/byte/work counter is added back to C on success or
refusal, and C's byte/work/deadline checks run before success. L meters retained
SQL under the same original deadline. No allowance replenishes. Seeding the wider new-reader metadata
charges
into the original 16 MiB/32768-step counters would reject even empty Coding.
Retained readers may refuse at their own original caps. Their acquisition is
bounded by those caps plus L's SQL meter and the shared deadline, **not
pre-reservation against C's 64 MiB cap**. Retained document/ownership queries
without a budget argument remain under L's progress handler; their bytes are
not added to C. Original refusals propagate unchanged.

The separate `workflow_sequential_ownership.py` companion reference keeps all
original columns and v1 kinds, and adds explicit v2 `seq_source_waiting`,
`seq_carrier`, `seq_visit` marks. The literal view appends three relations to
the original branches unchanged. Run-scoped validation rejects missing/conflicting
sequential marks under C. Retained legacy completeness under L rejects non-run
wrong/missing/stray marks and bindings to missing tasks in the same call, with
`workflow_task_ownership_invalid:<t>`, `workflow_task_ownership_incomplete`,
`workflow_seq_ownership_relation_conflict` or
`workflow_task_ownership_task_missing:<t>` respectively.
Cross-family conflicts still refuse, though an earlier retained family validator
may supply the first code. A selected v1 mark still uses the existing scalar
reader. There is no
source adoption or native task encoding change. The retired U2b installer
rebuilt this companion while preserving every v1 mark; adoption belongs to U3.

**Complete reader composition (TASK-14576):** the standalone reader first
validates the entire sequential structure and data/ownership closure. It then
enters a connection-bound read scope for the original complete document/Coding
validators, whose recursive structure checks compare independently built complete
combined references. Plain `_read_workflow_schema` callers also select this
complete read for installed sequential storage. Structural helpers recognize
only the exact canonical combined layout; retained Coding/ownership data still
requires the complete reader's authenticated rows. Genuine native connections
and exact retained budgets keep their guards. Nested SQL-budget scopes restore
the enclosing connection's progress handler, preserving its original meter and
deadline during the historical no-sequential fallback.

The Coding discriminator imports the closed `SEQUENTIAL_TABLES` names from their
DDL owner. Only within the validated scope, it acquires and compares each enrolled
row in full, with exact storage types, against the sequential reader's authenticated
same-snapshot rows. Thus the separate Coding definition's scalar identity and
identity inside `definition_bytes` belong to the complete sequential reader.
The scan is retained; no prefix exemption, table hiding, metadata sanitizer,
connection/budget adapter or non-sequential refusal change is introduced.
Ordinary native ownership and metadata retain their uncharged discrimination;
only reserved candidates and independently expected rows enter the original
bounded acquisition with the original selected columns and cumulative allowance.
Partial/lookalike/unknown structures refuse, and non-sequential reserved metadata
still requires its original Coding family. Definitions, settings and empty storage
do not imply engine availability or legacy fallback.

Installed selected ownership recognition preserves v1 results. U3a exposes a
consistent v2 source/carrier/visit kind only with an attached same-org holding
`SequentialDispatcher`; otherwise classification returns `reconciliation_required`.
Both selected scalar readers return the exact sequential kind.
Selected lookup uses the mark/binding index and scalar run/visit/native relations,
not a full-history scan. Complete inventory remains at the compatibility boundary.
No install/reopen/backout result or compatibility safety claim follows
from this reader boundary. The [current preservation boundary](#retained-storage-and-preservation-after-cleanup-b)
grants no installation or restore authority. V3 and actual runs remain NOT RUN; old bytes and historical
receipts remain unchanged. U4–U9 remain held on the separate U4.0 NO-GO.


<a id="u2b-explicit-installercheck-source"></a>
## U2b retired standalone installer/check source

P10 removes `scripts/install_workflow_sequential_schema.py`, its launcher and
source/backup/check orchestration. There is no replacement compatibility command.
The existing venue owner now holds the exact file/checkpoint observation helpers;
Coding setup imports both there. Identity, hardlink/symlink, sidecar and drift
refusals, lifecycle/database resolution, cooperative org fencing, current
Coding@2/@3 selectors and setup publication remain unchanged.

Fresh POST `/orgs` creation retains direct schema2 storage and physical target
validation. Existing-org startup only validates; setup requires already-installed
complete storage. P11 removes the underlying historical installer/schema1
providers. The current venue keeps `inspect_sequential_install` solely as a
no-allowance full-reader wrapper. Default complete-reader budgets and all
history/org/ownership/FK checks remain unchanged.

Historical U2b source delivery and TASK-15719/TASK-15741 isolated-copy sizing
receipts remain historical attribution; the retired offline storage runbook is removed.
They grant no live installation, restore, retry, deployment or admission authority.
Even empty installed ownership@2/storage requires compatible code; old-code-only
downgrade is unsupported. Preserve original backups, settings, pins, events,
marks and uncertain effects with their original owners. Current setup and
backout/drain rules remain in the [cutover runbook](../../operations/sequential-coding-cutover.md).


## Bounded U2/U3 startup composition (F-M1-REOPEN)

ROOT TASK-14640's three F-M1-REOPEN rulings and accepted TASK-15007 design rev3
select only the org-load schema wrappers, cutover reads, final task-ownership
installation read, naming installation target admission and builtin registration
source/changed-target reads. `OrgState.load` retains its original order and
failure-close owner. The A4 installed-layout correction also routes plain
`_read_workflow_schema` calls, including later Coding/document operational
consumers, through this complete selector. Exact canonical structural recognition
and full sequential row validation precede the retained readers; their original
transactions, cumulative budgets and predicates remain in force.

`workflow_schema_load.read_org_layout` examines every main/TEMP object's name
and owner, independent of kind, under a bounded selector. A casefolded
`workflow_seq_` name or owner selects the existing complete sequential reader
in that SAME snapshot. Partial, wrong-case/kind, TEMP-shadow, foreign and corrupt
storage refuse; no fallback follows a selected sequential failure. The complete
reader returns its genuine retained `(document_layout, coding_inventory)` tuple
additively with all previous `SequentialHistory` fields. Its authenticated-row
context is confined to one complete read and reset on every exit. Historical
direct absent-storage callers retain their unavailable early return.

Complete real-installer J with an I-origin active Draft/Review workload and J
with Coding schema only use this path. Literal I plus the extension without
Coding refuses with `ValueError('workflow_schema_object_set_mismatch')` through
the reopened source read, before automatic Coding DDL, conversion or binding
refresh. The original transaction rolls back and unpublished load closes its DB.
I is never relabeled J. The historical installer-era remediation was to restore
the verified pre-install backup, boot normally once, stop, then use the reviewed installer
under its original prerequisites. P10 retires that procedure; no current
installation or recovery command is authorized here.
The original installer-side literal-I refusal was recorded as F-M1-I-INSTALL.

With no reserved sequential object, the selector ends only its own read
snapshot before invoking the exact original expression with its original
arguments. Legacy values, bytes, errors, transaction exits and source-reuse
eligibility remain with that owner; the extra read-only selector SQL is
observable. Sequential results bypass reuse. Writer targets always read fresh after
mutation, on the actual original cumulative retained budget. THR308seq426
Decision 1 permits zero-write target reuse only at cutover recovery's final
read, task-ownership installation's final read and naming installation's final
admission. The same active OrgState.load guard, Database._conn and org must
match every opening/pinned/closing bookend field (data_version, total_changes,
main/TEMP schema versions, database_list, configuration, limits, factories and
isolation/autocommit). Cutover owns a fresh BEGIN snapshot; ownership/naming
borrow their existing BEGIN IMMEDIATE. Reuse never begins or rolls back those
transactions. Any write, including the site's own install/recovery, or unavailable
or changed observation runs its original full target callable and budget. A hit
returns the identical cached complete result and charges as a source reuse hit;
a target miss cannot seed complete-source reuse. Other targets and ordinary
public reads retain their complete checks.

A0b finite SQL prerequisite (THR-336 msg194): by default the shared bounded row reader
materializes the unchanged whole-row shape and byte-size expressions once per
singleton candidate, then uses those scalars for payload withholding and the
separate diagnostic size. Storage classes, nullable sentinel, rowid order,
per-value/shared limits, decoding and original logical charges stay exact.
Sequential ownership specializes text, integer and nullable-text predicates;
only after its complete whole-table type/size gate passes in the same snapshot
may the private exceptional-text scan omit redundant `typeof` tests. That scan
still uses bounded acquisition and the original decoder. This finite component
does not extend load reuse; the complete owner/observer/ledger prerequisite is
still required before automatic setup can ship. Full FK/domain checks and
the 32M ordinary SQL, separate A/B/C 2M and original 5s deadline remain intact.

THR308seq426 Decision 4 leaves these guard semantics unchanged: only the cold
naming loader's proven unchanged transaction omits native reservation/audit rows.
Byte-identical Pause journals also avoid UPDATE. On a normal no-op restart those
earlier writes no longer dirty the connection before naming's source read. Failed
or would-write naming loads still reserve; all changed-bookend fallback remains.
Retained counter deltas are charged once to C, including refusals. Advances
remain provisional until the complete read and snapshot exit succeed; an outer
writer still owns publication after its own successful exit.

Selector and A/B/C/L share the original absolute five-second deadline within
each read; the selector has its own unchanged finite allowance. Narrow retained
caps, scope separation and source/target budget identity remain unchanged.
ROOT's observation thresholds are A rows <=4608 with SAME-schema/history
invariance and no exhaustion; A bytes/steps/SQL/deadline, B/C/L, selector and
narrow retained dimensions each retain their own 50% half-cap. Historical
TASK-15007 structural observations include A=4158 on literal I (4034 rows of
8192 headroom), J=4452/4460/4492/4502 at distinct startup schema stages
(3740/3732/3700/3690 headroom), and absent-J=3736/3786 (4456/4406 headroom).
Same-schema active-document history and builtin source/target each observed
4502 ->4502. Schema growth consumes A. These are attributed design-source
observations, not candidate-head capacity, behavior or V3 proof.

This source composition performs no startup sequential installation or upgrade,
live migration, venue/M1 execution, deploy, restart or activation. Empty installed
storage still requires compatible code; no old-reader downgrade is supported.
Independent full review and same-head scoped structural QA remain required.
Only Source Boundary Lint and Web Lint (Node 24) are automated merge checks;
Python units remain RETIRED, integration SKIPPED THR-243 seq42, and candidate
behavior, native closure, backup/reopen/backout and V3 acceptance remain unproven.


## U3s venue-only sequential start enablement (SB-1 a)

Founder THR-336 msg102 accepts SB-1 (a): an operator-only disposable-venue
publisher and a SQL-free marker fence, both inert until U3e attaches them.
This source adds no runtime caller, route, CLI verb, UI, credential, environment
flag or settings/config field. Coding settings/start and the U9 fence are unchanged.

`scripts/setup_sequential_venue.py` requires `--runtime-root`, `--org`,
`--definition`, `--definition-sha256`, `--bindings-file`, `--admission`
(`Allowed` or `Disabled`), `--operation-key`, `--principal` (operator label),
and `--confirm-disposable-venue`. `--limits-file` optionally lowers the definition
limits; otherwise those exact limits are used. Bindings are a closed JSON array
of `{role,principal}` objects containing exactly the declared roles and satisfying
all declared independence pairs. Limits are the closed `Limits` object.
These labels/bindings grant no authority; actual admission remains with the
unchanged authority coordinator and engine.

**V1 (engineering_manager TASK-14640 step9):** U3s structural observations use
an own-UID, mode-0700 disposable `mktemp -d /var/tmp/hr-u3s-<task-id>-XXXXXX`
directory whose realpath equals its literal path and lies outside the passwd
home entirely. It contains only fixture runtime/daemon-home trees, initialized
org DBs and backups. No daemon, executor or job starts there; no live-home
content is copied. The live-home guard stays unchanged, with no symlink, mount,
UID, HOME or environment override of that guard. Save concise evidence, then
remove only that exact directory if safe and record its path/removal exit.
This grants no V3, V3-0b or genuine Coding scratch run. A future V3 venue must
also lie outside the real account's `.happyranch` tree.

**A1' (engineering_manager TASK-14640 step8):** this script is the bounded,
explicit resource reader. It reads a regular no-follow file of at most 1 MiB,
requires `--definition-sha256` to equal SHA256 of the complete source file,
and requires exactly one final LF (no missing/double LF or CRLF ending).
Canonical bytes are exactly `raw[:-1]`; no other stripping, normalization or
reserialization occurs. The unchanged compiler refuses noncanonical bytes.
Optional `--canonical-sha256` must equal SHA256 of those canonical bytes.
The script prints `canonical_sha256` with the original storage receipt.
Every mismatch refuses with exit 1 and zero new rows. A2: `StorageSettings`
and `_bytes` are imported read-only from the unchanged history owner.

The publisher requires already-installed complete sequential storage; it does
not install or upgrade it. The publisher refuses agent task environment markers,
live-account daemon/org paths, unlisted/aliased runtime roots, unstopped daemon
controls, invalid definitions/bindings/independence, and incompatible storage.
The persistent live homes retain the realpaths of `<passwd-home>/.happyranch`
and `<passwd-home>/.happyranch-release`, and add
`<passwd-home>/.local/share/happyranch`, independently of private `HOME` and
`HAPPYRANCH_DAEMON_HOME`. An absolute `XDG_DATA_HOME` in the venue process also
adds `$XDG_DATA_HOME/happyranch`; absent, empty or relative XDG values remove no
exclusions. The candidate daemon home and org root must be outside all these
homes, including aliases, before any open. The selected disposable home is not
itself added to that list. Workflows query neither installation records nor the
user manager: a custom XDG value present only in the user manager is not detected.
The operator maintains cooperative stopped-state exclusion; neither missing PID
nor the confirmation flag proves historical cleanup or excludes same-UID writers.

One `BEGIN IMMEDIATE` publishes an immutable definition, the next contiguous
settings generation and its exact request/receipt operation row. Deterministic
IDs bind org, operator and key; exact replay returns the original receipt with
zero rows; a different request under the same identity refuses. A directory
advisory lock serializes operator invocations through oracle/marker publication,
without creating a lock file. Before changing a generation the publisher
withdraws any previous marker. Allowed ordering is COMMIT, then the unchanged
`read_sequential_history` oracle (`storage readable` required), then marker.
Disabled ordering is marker unlink before the Disabled generation. A post-commit
refusal preserves committed rows and reports them; it never repairs history.
An old operation replay never changes the current marker decision. Exits are
0 success, 1 refusal (including post-commit refusal), 2 argument usage.

`runtime/workflows/sequential_venue.py` reads `HAPPYRANCH_DAEMON_HOME` fresh.
Metadata-only environment/live-home checks precede every file open. Live aliases
receive `sequential_venue_live_home`; other missing/relative/aliased homes receive
`sequential_venue_env_absent`. Its closed no-follow marker is
`sequential-venue-start.json`, format `happyranch-sequential-venue-start@1`:
exact keys `format`, `daemon_home`, `runtime_root`, `org_slug`, `database_dev`,
`database_ino`. It must be a regular, single-link, current-UID file of at most
4096 bytes, strict UTF8 JSON without duplicate keys/constants. Paths, org and
DB inode must match. Refusals are `sequential_venue_marker_absent`,
`sequential_venue_marker_invalid` or `sequential_venue_mismatch`. The helpers
publish via an exclusive pending inode and descriptor-relative rename/unlink.
This is a fresh filesystem observation, not a racing-rename or same-UID fence.

U3e attached this fence outside writers at completion pre-check and before
capture/admission. Since U9 it applies only to noncatalog V3 fixture fresh
starts; public Coding uses reviewed-v2 selection instead. No callback or
continuation consults the marker. Marker removal refuses the next fixture fresh
start and grants no authority over public Coding.
Under U9 Option A, authenticated admitted runs retain their original Allowed
generation/digest/admission snapshot after a newer Allowed or Disabled generation;
replay and lifecycle validate those original pins and all existing authority/native
proofs. The old U3c newest-generation continuation veto is superseded. Fresh
selection and engine prepare-admission retain latest-Allowed checks; older fresh
pins still fail `settings_generation_stale`. V3/V3-0b execution remains UNVERIFIED.
See the [historical U3s record](../../specs/2026-11-08-sequential-venue-start.md)
for its original finite matrix, teardown contracts and I1–I4.

## U3a ownership union and holding attachment

TASK-14616 under ROOT TASK-14563 implements the U3a row of TASK-14596's plan
(Founder THR336 msg85 approved TASK-14461 revision3 SOURCE; msg95 continue).
The routing union includes exactly `seq_source_waiting`, `seq_carrier`,
`seq_visit`. Unchanged selected scalar checks precede recognition. OrgState
constructs an inert `SequentialDispatcher` and mirrors it to DB/orchestrator;
classification requires that class and the same org slug. An absent or wrong-org
attachment remains `reconciliation_required`.

Every execution-facing consumer holds sequential ownership: admission refuses,
heartbeat does not write, routing/recovery do not enqueue or dispatch, ordinary
PID/native mutation paths refuse, and completion/cancel return the existing
reconciliation code. Non-legacy guards continue to fence unsupported job owners, portability,
result-action consumption and parent propagation. Pause discovery holds these
kinds and reports downstream execution evidence incomplete. All dispatcher ports
are refusing/no-op; it imports no Coding module and owns no writer or allocator.

This unit adds no sequential mark/task/run producer, source adoption, engine,
callback transition, host launch or return publication. U3b–U3e and U4–U9 remain
separate. Disposable SQLite structural observations and lint/static checks do
not prove V3 behavior, current authority, native settlement or ordinary-use
acceptance. No real-org install/migration, deploy, restart or activation follows.
See [source pointer](../../specs/2026-11-08-sequential-engine-u3a.md).


## U3b inert admission and first activation (THR336 msg85/95)

TASK-14635 under TASK-14633 / ROOT TASK-14563 implements only U3b from
TASK-14615, as amended by TASK-14630 revision2 sections 2/3/5. This supersedes
that design's full-reader composition for admission. `sequential_engine.py`
exports `admit_uncommitted` and `activate_uncommitted`; no dispatcher, route,
startup, callback or other production caller attaches them. U3a's execution
holds remain. This U3b checkpoint did not provide U3c scopes. The inert U3c
source extension is described below; runtime capability/return/launch callers
remain unavailable.

The prospective native carrier and entry TaskRecords are validated before any
INSERT: canonical start bytes, immutable stored definition and selected settings
pins, latest generation, Allowed admission, complete independent role bindings,
current captured authority, the actual source task/principal/SID/INTEGER-result,
legacy v1 source ownership and pristine native tasks. The caller exclusively
owns a genuine `WorkflowAuthorityCoordinator.admission_writer(capture)`;
discovery happens before that context. All engine work inside is synchronous
SQL/pure validation, with no file/network/await/launch/notification/commit.

The writer defers FKs for its transaction, inserts the provisional run, native
carrier and v2 mark, adopts only the source's legacy v1 mark, writes the first
visit/native task/v2 mark, admitted event and `visit_queued` outbox, finalizes
pointers/counters, and validates before the caller commits. Outbox bytes are
stored only. The source/native IDs keep their existing meanings; run/visit/event
identities never become native task IDs or audit scope prefixes. No audit rows,
`active_chain` or `active_fanout` are produced. Failure must escape the writer
context and roll back the whole graph. First activation is not a separately
supported commit boundary. Exact start-key/bytes/source replay returns the
persisted IDs even when prospective native task IDs differ; changed bytes refuse.
Admission-only replay refuses a run that has already entered a later lifecycle.

`sequential_run_validation.validate_selected_run_uncommitted(conn, *, org_slug,
run_id, scope, evidence_ids=())` requires the caller's transaction and accepts
only `scope='admission'`. One fresh unchanged `_ReadBudget`, `_sql_budget` and
`_schema_snapshot` cover its entire acquisition. It returns the original budget's
diagnostic counters. It copies the temp-shadow refusal, compares selected
sequential/ownership structure to independent literal DDL/view references using
the parallel S1 `_candidate_structure` copy, and calls the unchanged selected
`_native_contract`. A named-table probe selects the document letter/coding flag;
column metadata comes from that matched structure.

**Historical U3b selected-pin probe:** the newer-generation probe described
below is superseded for admitted-run validation by [U9 Option A](../../specs/2026-11-12-sequential-coding-u9.md#mounted-atomic-boundary-and-pin-compatibility-repair-task-15624).
Admission replay and lifecycle (including the cancel fence) validate original
Allowed pins after newer Allowed or Disabled settings. Only fresh
`sequential_start._selection` and engine `_prepare_admission` retain the
latest-generation veto. The original U3b acquisition evidence follows unchanged.

Indexed selected row reads use a parallel `_rows` copy with explicit columns and
WHERE/args into unchanged `_bounded_rows`, plus the same per-row type loop.
Only this admission's run, first visit/event/outbox, native task/result links and
three ownership marks are validated. The selected definition is compiled once
per validation; selected settings/operation checks copy the reader's per-row
checks and use an indexed newer-generation probe. No settings generation-chain,
legacy history, full layout or full ownership inventory reader is called.
`read_sequential_owner` and copied v2 native checks validate each selected mark.
Requested evidence IDs use PK `IN (...)` reads into unchanged `_auxiliary`;
previous output `content_bytes` and visit `result_bytes` are never acquired.
Pointers, CAS/event/counter limits, the admission hash anchor and outbox closure
must all agree before success. Other scopes refuse before acquisition.

The full `read_sequential_history` remains the independent **offline oracle**,
including immutable generation history and older-row tampering outside this
selected write set. Decision 2 now supplies A/B/C/L under one original deadline
as described in the storage boundary above, with run-scoped ownership acquisition.
C still bounds cumulative run history and payload/copy/replay work; L bounds
org-wide guard and retained legacy SQL. These finite ceilings remain refusals,
not a universal capacity guarantee. U3b's selected validator remains admission-only.
The protected module's sentence “No normal startup, allocator, route or producer
imports this module” is now stale: this new validator imports its private helpers.
That docstring correction remains deferred; its original bytes remain intact.

Maximum-request disposable admissions, independent small-DB oracle reads,
negative rollbacks and lint/static checks are STRUCTURAL OBSERVATIONS only.
They establish no V3 behavioral PASS, actual callback/native settlement,
repository capability, live installation, activation or ordinary-use readiness.
Independent full review and scoped QA remain required. U4.0 remains NO-GO;
Decision 2 is delivered by TASK-14734. U3c, F4, SB-1 and held PR1252 remain separate.
See [U3b source contract](../../specs/2026-11-08-sequential-engine-u3b.md).


## U3c inert lifecycle and selected validation (THR336 msg85/102)

TASK-14681 under ROOT TASK-14640 continues the preserved TASK-14677 candidate.
The engine adds synchronous session binding, result acceptance, transition,
return and cancellation functions. They use the caller's genuine
`WorkflowAuthorityCoordinator.admission_writer(capture)`; they do not commit,
launch, notify, await or perform file/network I/O. U3b admission/first activation
are unchanged. No daemon, route, startup or callback caller is attached.

The future trusted adapter supplies exact `content: bytes`, its declared
`contract`, envelope, genuine INTEGER task/result/session identity and verified
checks explicitly to `accept_result_uncommitted`. Content is not recovered from
a completion summary. The adapter must separately authenticate complete callback,
current authority, output access and positive native/outer settlement; fixture
result seeding proves none of these. Negative/return envelopes carry empty
content/recipients and create no output row.

`JSON_OUTPUT_LIMIT=49152` and `DOCUMENT_OUTPUT_LIMIT=1048576` implement Decision
1 = B. `check_output_size` is raw-length-only, before writes/decode/digest;
accept validation repeats the gate by an indexed raw byte-length read before
payload acquisition, then validates the one accepted output. Over-limit
refusal rolls back with `sequential_output_limit_exceeded`, no successful result
or advance. No result means a durable sequential hold cannot be represented by
the unchanged reader/reducer/schema: **F-1 remains open** for the owner before
U3d-1. A native terminal without accepted result may leave sequential
active/running meaning stalled; cancellation is the existing exit, not an
invented accepted result or durable hold reason.

Each writer ends in its own selected scope: session, accept, transition, return
or cancel; admission stays unchanged. Accept and transition have separate fresh
original budgets. Transition reconstructs prior counters/selections from
immutable transition records and output metadata, never prior output payloads.
It calls the unchanged reducer. Unknown bounded outcomes persist as literal
hold transitions; exhausted return/visit limits reserve zero successors.
Exact accept replay selects the original accepted visit. Transition replay
resolves the stored event for that operation and returns its original IDs even
after later progress/cancellation. Conflicting result/operation identity refuses
with no sequential changes. Return closes source/carrier and writes one
`run_return` outbox record; it sends no notification. Cancellation fences an
active or held run; native interruption and settlement remain later work.

**Evidence writer contract (EM ROOT14640 evidence-sizing ruling):**
`EVIDENCE_CONTENT_LIMIT=16384` bounds raw stored evidence bytes.
`check_evidence_size(raw)` raises the same typed `SequentialRefusal` with code
`sequential_evidence_limit_exceeded`, using length only before write, decode or
digest. U3c has no evidence writer. Every future U3d-1 evidence writer must call
this gate before insertion. Runtime-built evidence is distinct from agent/user
node output, so this engineering bound does not change Decision 1 = B.

The `evidence` selected scope accepts at most **two evidence IDs per call**.
The existing 8192-ID request guard is unchanged. Each selected row's raw content
length is checked by primary-key point read before content acquisition and the
unchanged `_auxiliary` digest/decode validation. A stored 16,385-byte row or a
three-ID call refuses with `sequential_evidence_limit_exceeded`. This local
writer/validator contract does not change the 1 MiB cell bound or full-reader
caps. The former 65,536-byte dense evidence probe cost 36,936 steps and exceeded
SB-5; it motivated this bound and is no longer a declared-limit case.

Sizing uses the two pinned fixtures, maximum escaped request, their declared
16-visit ceiling, 64 KiB result envelopes, JSON outputs of 49,152 bytes,
documents of 1,048,576 bytes, and evidence of 2 × 16,384 bytes. The binding
observation is late JSON accept with a maximum envelope: 30,820 aggregate
engine+validator steps; transition is 24,918,810 aggregate reserved bytes.
Evidence measured 12,362 / 20,569 validator steps for one/two dense rows at
admission and 21,909 for two rows after later progress. These remain below
SB-5's unchanged half-caps: 32 MiB / 4096 rows / 32768 steps / 2.5 seconds.
See the linked source spec for computed bounds and per-scope measurements.
These are charged-work/structural observations, **not behavioral PASS** or hard
RSS/time guarantees. The unchanged full oracle hits its existing inventory cap
on the 8193-unrelated-task and long Coding history probes; those refusals remain
explicit, with no reader acceptance or Decision2 resolution claimed.

No live org DB, installation, migration, execution, assignment, deployment,
restart, V3 or U3d/U3e/U4–U9 acceptance follows. General integration is SKIPPED
THR243seq42; Python units stay RETIRED and Product E2E is not triggered. Required
PR checks remain only Source Boundary Lint and Web Lint (Node 24), followed by
independent full review/scoped QA and manager guarded merge. Product PRD parity
belongs to product_lead / THR341 and is not edited or certified here.

[U3c source spec](../../specs/2026-11-08-sequential-engine-u3c.md).


## U3d-1 native carrier and settlement consumer (historical source checkpoint; THR336 msg85/102)

TASK-14721 implements accepted TASK-14718 rev2 under ROOT TASK-14640. This
section supplies the caller missing from the historical U3c record above: U3c
still receives explicit content and never extracts a summary. Queue admission
remains unconditionally False. Launch/instructions/Pause ownership are U3d-2;
caller notification is U3e; U3f below now supplies document-only witnesses,
with repository domain/access witnesses held for U4/U5 remainder. No live
installation, restart, admission or V3 execution follows from source delivery.

For a genuinely bound visit, the existing completion file's summary is a STRING
containing canonical `workflow-sequential-callback@1`, exactly `format`, `outcome`,
`content_base64`, `findings` and `capability_claims`. Sorted compact UTF8 JSON,
strict padded standard base64, no duplicate/extra keys, floats or trailing newline.
Findings are at most 32 own nonblank UTF8 strings; at most8 distinct declared-order
check/digest claims are unsigned references. No agent identity/recipient/OutputRef
or operation key is admitted inside the carrier. Metadata with empty base64 is
at most16384 bytes; summary at most1414488 bytes; other native metadata in
aggregate at most16384 bytes. Existing SQLite limits are read, never increased;
summary+metadata+4096 bytes must fit. Native summary readers retain their existing
visibility. Role recipients do not make this wrapper private. A later narrower
byte-custody requirement must STOP this use and return to the owner for a reviewed
custody design, without an auth/permission workaround.

Immediately after transport decoding, imported `check_output_size` checks ACTUAL
bytes before domain decoding, content hashing or native insertion: JSON49152,
document1048576 inclusive. Positive produced/APPROVE/PASS/merged requires nonempty
content; all other outcomes require empty content, own findings, no claims.
Failed/blocked native callbacks retain their cause and cannot report success.
The unchanged native wrapper is the durable callback-to-settlement carrier; its
positive INTEGER is obtained with same-connection last_insert_rowid and PK readback.
Callback writes no accepted sequential result/output. Exact full-projection replay
is read-only even after tracker removal, never advances and never chooses a new
result. Changed projection refuses; no automatic transport retry.

Safe terminal uses the original request/attempt/observed handle and Boolean
quiescence/clean-or-term-or-kill/no-survivors/no-cleanup-error predicate. Terminal
and outer evidence IDs are SHA256(canonical `{format:workflow-sequential-evidence-id@1,
run_id,visit_id,kind}`), selected only by PK. JSON binds the original native
quartet and carrier digest; SQL task/principal/session/result columns stay NULL.
Evidence is at most16384 bytes, gated before insertion/digest, and validated in
scope=evidence with at most two IDs. Retained no-wait native-result discovery is indexed
task/agent LIMIT2; ambiguity/foreign SID refuses, never latest adoption. Later
selection uses the original result PK. Unsafe/unknown/no-result does not invent a
sequential hold/result. F-1 option(i): native terminal plus sequential active/running
after session end means stalled; cancellation is the exit. Restart stays held without an authenticated current engine-2 closed job wait.

Positive original outer COMMIT precedes a fresh authority capture/writer and
`_advance(run_id,visit_id,result_id)`. The daemon composes U1 findings/refs with
real identity and exact content digest, retaining distinct carrier/envelope/content
digests and separate content/envelope arguments to U3c. Current-subject capability
and recipient access require genuine authorized witnesses. At this historical
checkpoint every positive output refused `sequential_output_access_unavailable`;
the current U3f document-only exception is specified below. Repository/mixed
graphs retain that refusal;
unsigned claims never populate verified checks/receipts. Negative reports may carry
only the independently proven native-and-outer settlement check. Missing proof
means dependency/no advance, never behavioral success.

R1 identity H is SHA256(canonical `{format:workflow-sequential-advance-id@1,run_id,
visit_id,result_id}`) from the ORIGINAL source. Distinct event keys are
`seq-advance-transition-`+H (87 ASCII) and `seq-advance-return-`+H (83 ASCII).
Fresh pre-accept CAS=c; transition uses c; terminal return uses c+1 in the SAME
atomic writer (event sequences c+2/c+3; final CAS c+2). Replay selects authenticated
original transition.prior_cas=c and original source/arguments/keys, checks returned
sequence=(c+1)+2, and returns existing IDs without DML. Later CAS/active visit never
substitutes for the original; no successor allocation occurs on replay. Incomplete
or conflicting terminal pairs refuse and never fill a missing return. Cancellation
is checked before engine writers. A refusal rolls back only the new sequential
transaction; prior native/terminal/outer commits remain. Notification follows COMMIT;
queue remains False and caller notification remains absent.

The protected sequential_history.py:3 docstring predates selected validation's
private-helper imports and remains unchanged. Source/structural observations are
not behavioral PASS. Positive callback/host terminal/outer/advance, capability,
access and V3 remain UNVERIFIED. Python units are RETIRED; general integration is
SKIPPED THR243seq42; no Product E2E trigger. Independent full review, same-head
scoped QA and guarded manager merge remain mandatory. See
[U3d-1 source record](../../specs/2026-11-08-sequential-engine-u3d1.md).


## Sequential queue and launch ports (U3d-2)

U3d-2 supplies source-only queue, native Pause preparation/claim/session binding,
host request/handle/PID and node-instruction ports. This supersedes U3a/U3d-1's
queue-always-False description for selected visits only. Admission still refuses
without a positive deterministic source `outer` evidence row read by primary key
using the U3d-1 evidence helpers (visit_id NULL). Nothing writes that row until
U3e. Settings remain Disabled by default; U3s's venue fence is not attached here.
Merged source is not production reachability or activation.

The run must be active, its selected visit queued with no SID/result, and its
native task pending with step count zero, no block or cancellation and no SID.
The dispatcher rechecks this before preparation and native claim. Current
authority serializes launch; the generic Database claim CAS is reused and U3c
`bind_session_uncommitted` alone writes running/SID. Queue notification follows
committed engine work; source/carrier remain held. Heartbeat remains a no-op,
without task stamps or audit rows. No sequential retry or native recovery exists.

`node_instruction` uses unchanged `render_node_brief` with the immutable request,
selected input refs, addressed stored inputs and attributed returned findings.
The fixed safety text remains separate from labelled untrusted node JSON; saved
refs/recipients do not grant new access or capabilities. Unavailable/oversized
brief inputs refuse under the existing renderer bounds. U3f below supplies
document-only addressed delivery and trusted witnesses; repository capability
stays held for U4/U5 remainder. The original bundled sequential callback
paragraph is unchanged, with one additive document paragraph. Actual launch, handle, PID, callback, terminal
and outer settlement through the host remain UNVERIFIED (V3).

### U3e-2 caller return consumer (source checkpoint)

U3e-2 attaches caller effects only to an independently validated committed
`returned` event and its immutable `run_return` outbox obligation. A completed
run without that return is ineligible. U3c closes source/carrier status and
completion times; the same writer projects the final native task's retained
summary/output directory, clears their block kind and records the run note.
The original source result/SID remain unchanged; the carrier gains neither.
After COMMIT the consumer rebuilds their existing task histories and requests
only the original source's ordinary parent wake. The shared helper independently
validates that source's return, then preserves parked/delegated, lineage,
all-children-terminal and generation checks. An explicitly supplied attachment
queue owns both `enqueue_if_absent` reservation and generation-aware publication;
an omitted queue retains the existing orchestrator queue behavior.

Returned-only rediscovery replays the same consumer for terminal sources. It
never resumes a sequential visit or mutates/acknowledges the outbox. The guarantee
is one immutable workflow return; queue insertion is not a durable caller
execution acknowledgement. At the historical U3e-2 checkpoint no terminal
thread tail ran; R1a now supplies the guarded ordinary tail described above.
THR-404 group 5 scopes `returned_source` and `notify_returned` to full replay of
the actual run and its complete source/wait-set closure, including siblings,
original native/ownership proofs and settings chains. The unchanged `_returned`
then requires a completed run, its exact last `returned` event and one matching
`run_return` outbox for the original source with no visit. Source-task equality
still independently gates parent wake. Verified absent/non-return selectors
return false; affected corruption raises before any consumer effects. History
rebuild, parent wake, terminal-thread tail and supplied queue adaptation remain
after the read snapshot closes. No return consumer completes the @2 source;
WorkflowContinuation `ReturnCompletesSource` remains false.

`returned_run_ids` deliberately retains complete validation in group 5. It
authenticates ALL sequential run graphs before selecting obligations, including
noncompleted runs and terminal sources; it never trusts a completed-state
filter or returns a partial tuple on budget exhaustion. It still validates
unrelated retained/native history and has no <=100ms guarantee. No locks/order,
transaction, audit shape, replay acknowledgement, read cap or deadline changes.
No fresh-start producer, public command or bundled skill change ships in U3e-2. U3f supplies the document-only successful-output exception below;
repository U5 remainder, native recovery, venue/settings and Pause
backout holds remain. Source/static delivery supplies no V3 or restart proof.


## U3e-1a selected-run cancellation

The existing Founder task-cancel route stops one directly selected sequential
source, carrier or current visit. Under authority → teams → DB ownership it
rediscovers the complete selected run, rechecks its CAS and current authority,
then uses the unchanged U3c cancellation fence and stamps only live selected
native source/carrier/current-visit rows in that same transaction. Historical
visits/results and native SID/PID/journal ownership remain intact. Each changed
task receives the existing task_cancelled audit shape once. No result or source
session is synthesized. This attachment precedes the separately scoped U3e-1b
start/source producer; it grants no fresh-start or recovery capability.

The request key is `seq-cancel-` plus SHA256 of canonical `_bytes([run_id,
target_task_id, cascade, stripped_actor, stripped_rationale])`; an empty actor
defaults to `founder`. Fresh requests use the locked run CAS. Exact replay uses
that key's original cancelled event sequence minus two and makes no native,
audit or control effects. Changed target, actor, rationale or cascade after the
stop refuses. A source/carrier point stop (`cascade=false`) refuses when other
live owned work would remain; a current-visit point stop fences the whole run.

The retained selected-run ancestor guard follows indexed task/parent reads, including
terminal dependency paths, with one unchanged read allowance and at most 512
distinct task rows. Any sequential descendant, malformed/cyclic/incomplete or
exhausted acquisition refuses before Coding or ordinary mutation. A direct run
stop also refuses live nonmembers and mixed owners. This is a bounded refusal,
not U6 traversal. See the [U3e-1a spec](../../specs/2026-11-09-sequential-engine-u3e1a.md).


## U3e-1b-i sequential start adapter

This source checkpoint attaches the closed `SequentialStartDecision` to the
existing completion seam: exactly `action=workflow_start` and the unchanged
`workflow-sequential-start@1` StartCommand. Only that exact format selects the
sequential adapter; Coding @1/@2 keep their existing validator and interpretation.
`CompletionBody.decision` advertises an `anyOf` with the unchanged Coding schema
first and the closed, fully inlined sequential schema second. The existing `if`
selector and `dict | None` transport stay unchanged; JSON Schema extras do not
perform runtime validation. The historical OpenAPI snapshot predates the Coding
schema extra and is retained without unrelated regeneration.

Fresh callbacks retain 404 → ownership classification → unsupported-owner 409 →
task-active ordering, then the existing manager/session/native-policy gates.
The exact sequential decision needs an actual executable team manager's `task`.
Before committing its callback, the route freshly checks the outside-live-home
venue marker and coherent current Allowed settings, definition/pins, bindings,
lower limits and source ancestry. Refusal is 409 `sequential_start_unavailable`
with zero callback/business writes. Malformed sequential decisions use 422
`sequential_start_invalid_decision`; wrong manager/source uses 409
`sequential_start_manager_result_required`. An adopted source accepts only its
original quartet and complete saved completion projection as read-only replay;
changed/fresh source callbacks refuse.

The consumer authenticates the actual INTEGER callback before another fresh
venue/read-only precheck and authority capture. Authority → teams → database
locks precede the sole admission writer. It revalidates the RetryClaim, actual
native invocation, current executable manager, noncancelled ordinary ancestry,
absence of chain/fanout/job wait and independent bindings. Sequential-owned
sources/ancestors refuse; R1a permits ordinary thread-origin metadata. D1 original
limits are computed inside the writer from the exact pinned settings snapshot; native allowances are never
replenished or converted. Native v2 spend/claim/ack uses only existing uncommitted
APIs and rolls back with the unchanged U3b admission/activation graph.

Run and visit identities retain their deterministic hashes. Newly created
carriers, first visits and later visits use ordinary `TASK-NNN` counter IDs from
`Database.next_task_id`, allocated under the same lock and `BEGIN IMMEDIATE`
transaction that inserts task/visit/run/outbox rows. Batch starts assign distinct
consecutive numbers before their atomic insert; ordinary task insert factories
also allocate after acquiring the SQLite writer, including across connections.
Existing visit-ID primary keys, run/ordinal and predecessor-event uniqueness,
start-operation keys and replay checks prevent duplicate allocation. Persisted
`TASK-SEQ-<64 lowercase hex>` and `TASK-SEQ-seq-(carrier|first-task|visit)-<64 lowercase hex>`
identities remain valid without migration. Readers and links use stored task IDs.
The single business COMMIT
parks the original source by changing only `block_kind=delegated`,
`note=sequential-owned:<run_id>` and aware `updated_at`; its status, principal,
SID, result, step and revision remain. Carrier/visit have no invented SID/result.
Initial exact admission replay returns original IDs; conflict or later lifecycle
admission replay holds.

This unit publishes no queue item and has no source-outer producer. The admitted
first visit remains ineligible: `queue_admission_allowed` stays false without the
positive original null-visit source-outer evidence. U3e-1b-ii owns that separate
producer and manager skill instructions. Existing U3e-1a cancellation, U3e-2
caller return, default Disabled admission, repository/mixed U5 successful-output hold,
Pause backout remains controlling. The stale-settings continuation limit is
historical and superseded by [U9 Option A](../../specs/2026-11-12-sequential-coding-u9.md#mounted-atomic-boundary-and-pin-compatibility-repair-task-15624):
admission replay, lifecycle and the cancel fence retain admitted original Allowed
pins after newer Allowed or Disabled settings; fresh selection and engine
prepare-admission still require latest Allowed settings. Marker removal refuses
the next noncatalog fixture fresh start; it grants no continuation/activation
authority over public Coding.
Structural fixtures and static lint are not genuine callback/host/launch,
restart, cancellation, return or two-template acceptance. V3/V3-0b/U5 remainder remain
UNVERIFIED; no live install/settings/admission/deploy/restart is authorized.

### Complete-reader recognition and native carrier preflight

The complete same-snapshot reader recognizes the entire closed sequential
callback in `task_results.decision_json`. In `workflow_coding_schema.py`,
`_read_retained_coding` passes its already validated sequential inventory and
original retained budget into `_refuse_coding_metadata`; its specialized type
masks follow canonical column names in the selected projection. The same generic reader excludes recognized sequential sources
from old Coding callbacks/runs/owners and retains a separate local proof inventory.
Its native completion-audit acquisition recognizes a strict,
duplicate-free full report matching exactly one such original result and its
actual task/agent, including any existing INTEGER-result/SID attribution.
Pinned reports skip model reconstruction for sources with a different result
or session ID. Unpinned reports still compare every matching task/agent source. Native
self-evaluation and every non-decision member retain their residual marker checks.
Matched audits still pass full typed row equality; failed matches remain for the
original discriminator and its first refusal, with all charges retained on the
same budget. There is no general audit-location exemption or synthesized audit
field. Coding returned-only discovery composes `read_org_layout` on its original
connection/budget with the original legacy fallback, before selecting any returns;
notification ownership, routing and queues are unchanged. Successful recognition
continues through unchanged validators: independent corruption reports its own
first owning validator. There is no suppressed-refusal receipt or enclosing-reader
exception, and this additional readability supplies no admission or authority.

The command must match exactly one complete definition pin and historical
settings generation/digest/bindings in that snapshot; a referenced run must
match its actual INTEGER result and original command bytes. Recognition exempts
only outer `action=workflow_start` and the matched
`workflow.definition.identity=release/happyranch/coding`. Every other member,
including the native self-evaluation carrier, keeps the original reserved-value
scan. Other locations, forged context, malformed/duplicate envelopes and mixed
markers remain refused. Pending callback readability supplies no admission or
current authority. Genuine Coding @1/@2 keep their original parsers.

Before native carrier validation, the pure helper walks the unchanged native
models' declared closed field annotations. Each visited schema/value node
prepays 512 bytes, each model object another 4096 bytes, on the original budget.
Wrong-shaped list members refuse before native model construction; valid lists
are charged element by element without a new cardinality limit. The strict
parse reserves `20N + 4096K + 768(T+1) + 1024` per actual parse (raw length N,
opening containers K, lexical tokens T); original canonical comparisons reserve
`12N + 4096` and each examined definition 4096 bytes. Failed work remains spent;
there is no replacement allowance, refund or cross-call cache. These accounting
terms do not certify hard RSS or wall time.

Finite structural acceptance covers the pinned 16/3/2 run limits and 15000
ordinary tasks. Scope A uses the ROOT exception: at most 4608 rows, invariant
within each layout (I4198/J4492); its schema-row headroom is 3994/I and 3700/J,
and schema growth consumes that allowance. A non-row dimensions and every other
individual scope retain their 50% thresholds; native caps and units are
unchanged. Instrumented elapsed is report-only. Uninstrumented timing uses
warm-up plus five samples; relative comparisons apply only to outcome-matched
pairs, with matched ordinary controls for newly readable sequential subjects.
Authentic native-v2 spend/claim/ack plus graph rollback and genuine host/outer
settlement remain UNVERIFIED; labelled fixtures do not close those gaps.


## U3e-1b-ii source outer producer (ROOT TASK-14640)

The original ordinary/v2 source TaskInvocation now supplies the null-visit `outer@1` evidence through `sequential_start.source_outer_settled`. The unchanged StartCommand, admission pins and parked source quartet remain authoritative. Only native success with supported containment, Boolean quiescence, no survivors/cleanup error, safe outer cleanup, a clear tracker and positive original-owner close/release can qualify. Missing or uncertain observations never imply removal.

The existing evidence ID/body and PK conflict rules apply: exact re-observation adds nothing; divergent bytes refuse with rollback. The existing selected evidence validator runs in the writer, and the positive evidence commits before notification of the admitted first visit. Queue admission independently checks that row. Cancellation supplies no row or publication; source/carrier receive no synthetic result or session. Genuine host settlement, first launch, restart/races and U5 remainder remain UNVERIFIED(V3).

## U3f / U5a document witnesses and addressed delivery

U3f supplies source support for document-only recipient and capability witnesses
before M1. This supersedes earlier blanket U5 witness-dependency statements for
this subset only. Every node in the immutable definition must select
`immutable-document@1` or `document-review@1` with its registered completion check.
At U3f delivery repository contracts and mixed graphs stayed held; U4b3 below
attaches only Coding declaration composition/disclosure. Every nonempty
`capability_claims` still stays held; JSON, references and URLs confer no repository capability or effect.

Recipients are the sorted, distinct producer role plus declared current-consumer
roles, derived from immutable definition data. Original admitted fixed bindings
map those roles to actual principals. A fresh current authority capture is
validated under existing ownership, with active/executable/eligible principals
and declared independence. Role names and stored recipient arrays alone are
insufficient. Before rendering, selected refs must match the original stored
native provenance, exact content hash and recipient set and be addressed to the
actual invocation principal. No latest-output adoption occurs. The unchanged
renderer still refuses individual input values over 16 KiB, even though authored
document outputs may be accepted up to 1 MiB; acceptance does not guarantee a
later brief can disclose the entire value.

After original successful native terminal and positive outer COMMIT, composition
uses the already compiled definition, original start/input selection and actual
task/principal/SID/INTEGER. Produced documents require completed status and null
verdict. Document review APPROVE requires matching verdict, canonical JSON object
bytes and at least one selected immutable-document subject. The reviewer must
differ from every selected document producer and satisfy declared independence;
a contextual prior review may share its reviewer, including v2 second_read.
Only `immutable-document@1` and `independent-document-review@1` checks are issued.
They establish provenance and independent addressed judgment, not semantic truth.

The deterministic witness binds original run/definition/start, visit/node/epoch,
native quartet/carrier, input selection, content, sorted recipient-to-principal
map and terminal/outer digests. It uses the existing 16 KiB evidence-size gate
and existing envelope receipts/checks, without a new evidence row or signature.
Current authority is a fresh veto; time/generation never changes receipt content.
Original-source keys, c/c+1 atomic transition/return and read-only exact callback
replay remain unchanged. A post-outer refusal rolls back only new sequential
work; prior native/evidence commits remain. U4b1 records its finite expected
business refusals as the authenticated Held overlay described below; other
errors propagate. No partial-pair repair is allowed.

SB-5 uses each scope's own charged bytes/rows/steps/time under
33,554,432 / 4096 / 32768 / 2.5 seconds, without resets or cross-scope sums.
R-U3f-SB5-1 retains the required 32-node/16-role/late16 case. Protected `_entry`
has pre-existing uncharged definition compilation: **F-U3f-ENTRY remains open**
to charge or bound it on the reader budget. Paired B/candidate observations
must show identical `_entry` invocations and unchanged evidence/entry counters;
U3f adds no definition compile or compiled-tree clone. New history, evidence,
output and definition parsing/copies must be charged. That condition permits
publication, not a PASS of compile accounting.
Document binding context uses the charged start parser and reuses the resulting
bindings. U4b3 extends this charged context to code-change composition and
Coding input rendering. Other unsupported contracts retain empty advancement
context and B's lazy successor start parse.

R-U3f-SB5-2 requires fresh authority capture before ownership. In
`node_instruction`, the original reader budget starts before capture and charges
four snapshot JSON decodes at `48 * snapshot_bytes + 512` each, with token
traversal steps, plus both profile-mirror walks and digest-map work. The same
allowance/deadline continues through admission_writer, `_entry` and rendering on
document and non-document paths; document binding's additional decoder remains
separately charged. No duplicate canonical/effective-profile discovery is added.
**F-U3f-AUTH remains open, owner ROOT engineering_manager:** protected authority
configuration parsing (teams, agent definitions and effective profiles) is not
charged to any reader budget, a pre-existing class shared by dispatchers. This
classified follow-up does not block U3f publication and is not charged-accounting
PASS. F-U3f-ENTRY remains separate.

R-U3f-SB5-3 corrected C1 with document-only digest deferral; U4b3 extends
that charged branch only to code-change composition after binding validation. Before each serialization it reserves
`48 * 16384 + 512` bytes and one step on the ORIGINAL prefix budget; 16 KiB
is the unchanged `_evidence` input preflight. Unsupported non-code holds and
foreign-result refusals retain zero proof serializations; supported code-change
scopes now prepay the same proof copies. There is
no budget reset/refund, new parser or change to protected proof/key/CAS/effect
fragments. `_compose` keeps its original internal digest interface.
**F-U3f-MOVE historical checkpoint, owner ROOT engineering_manager:** PR-3a
removes non-thread MoveRequest/task-closure admission calls, including
sequential_engine and node_instruction. PR-3b removes the scoped thread/coordinator
readers; Founder settlement,
delivery-release permission, R1 retry and nightly-sweeper readers remain reserved.
The prior uncharged-parser disclosure is historical, never accounting PASS. The three disclosed
classes are F-U3f-AUTH, F-U3f-ENTRY and F-U3f-MOVE; any other NEW uncharged
history/evidence/definition/output work requires STOP to ROOT. Source
measurements do not certify hard RSS or OS timing.

Inline bytes retain the native task-result audience; recipients promise no
role-private custody. Stronger custody needs a separately approved design.
Source/SEED observations do not close M1 or prove native callbacks, settlement,
return/races or V3. Coding/U4/U5 remainder/native recovery remain held.
No live installation, settings, roles, admission, deploy or restart follows.
See the [U3f source record](../../specs/2026-11-09-sequential-document-witness-u3f.md).

## U4a inert repository preflight (THR336 msg85/102/113)

R-M2-1 / ROOT TASK-15144 applies PRD v1.0.3 to U4. The Developer starts
resolve-only in its existing task, resolves actual repository/origin, base and
authorized scope, and verifies SHA1 before editing. The removed four-role
effective-duty-access checkpoint and readiness labels are not implemented.
Ordinary eligibility remains; configuration is not access proof. A prior check
is never a lasting disclosure/publication/action grant.

`sequential_repository_records.py` supplies closed immutable request/subject/
Held-cause/receipt records and a bounded canonical saved reader.
`SequentialRepositoryPreflight.resolve` was an **unmounted internal service**
at U4a; [U4c](../../specs/2026-11-12-sequential-coding-u4c.md) now
mounts the selected Developer transport. It checks the actual selected live code-change task/principal/SID and fresh
authority before observing that principal's configured clone, then rechecks
before returning metadata. It observes exact origin, SHA1 and full base commit,
validates supported relative scope syntax, and returns resolved/Held receipt
bytes. Raw origins, local paths and Git diagnostics stay private. Scope is the
actual task's declaration, not a permission grant; receipts are observations,
not effective-access or containment proof.

The observer refuses Git common-directory/gitdir indirection, gitfiles,
object alternates/http-alternates, grafts and loose/packed replacement refs
before Git and again at close. It reuses bounded no-follow metadata helpers
to reject linked or unsupported object topology. Closed config parsing refuses
include/includeIf; Git receives a fixed environment without inherited Git
overrides and retains `--no-replace-objects`. Unsupported topology produces
Held / `repository_unavailable`, with no subject. Shallow history is allowed
because it does not redirect identity/storage. These repeated observations
are not a racing-rename fence.

There is no production caller, public transport, evidence DML, persistent run
subject or lifecycle state change in U4a. A Held receipt does not mean the
database run has become Held. U4b2 now attaches the internal immutable subject
binding and resolve-only release described below. U4b3 now attaches repository/base/head/PR declaration composition and
downstream current-authority revalidation, as described below. U4b1 supplies the post-positive-outer
business-Held overlay below.
Another repository/origin/base or expanded scope needs a new authorized run;
correction heads retain the original subject. Existing preflight/observation
evidence slots are the planned storage seam; no schema change or live installer
is part of U4a. At U4a delivery Coding successful outputs stayed held. U4b3 below attaches
declaration composition; document behavior, Disabled admission and existing
start/settlement order remain unchanged.

U4a behavior/AC4 two-repository proof is NOT RUN. Python units are RETIRED;
general integration SKIPPED THR243seq42; required automated checks are lint/static
only. Full U4 split, caller inventory and pending evidence are in the
[U4 source specification](../../specs/2026-11-11-sequential-coding-u4.md).


## U4b1 post-settlement business Held (THR336 / ROOT TASK-15144)

After the original positive outer COMMIT, only the finite typed advance causes
`sequential_output_access_unavailable` (including repository/mixed outputs),
`sequential_capability_unavailable`, `sequential_carrier_invalid`,
`sequential_carrier_limit_exceeded` and `sequential_output_limit_exceeded` become
business Held. The refused sequential transaction rolls back first. A separate
short native-owned writer reselects the original run/visit/task/principal/SID/
INTEGER, successful terminal, positive outer and exact callback, and validates
unchanged CAS/last-event/selection. This writer records refusal without granting
access, so it does not require a successful fresh admission capture. Current
cancellation or an authenticated competing transition wins. All other failures,
including corruption, ownership, SQLite and hold persistence, remain errors.

One transaction appends a deterministic closed `observation` in the existing
evidence table and sets visit/run Held with exact row-count/CAS checks. Cause,
node/role/principal, original source/proof digests, accountable-manager next
owner and no-automatic-retry/resume-unavailable limitation remain inspectable.
Accepted result stays NULL; no output, successor, new outbox, caller return or
retry follows. Event bytes/count/CAS/last-event remain unchanged. Complete and
selected readers authenticate the overlay against its active selecting prefix
and original proofs, including a later cancellation; unknown, conflicting or
mismatched observations refuse. Exact original outer redelivery reuses saved
IDs/cause without another hold or fresh access. A failed COMMIT claims no Held.

Document composition, 48 KiB JSON/1 MiB document limits and witnesses remain
identical. Coding tail still precedes sequential tail; native/Pause settlement
order and error aggregation are unchanged. No callback/agent-facing command or
instruction changes. Disposable retained-M1 snapshot diagnostics are scratch
evidence only; genuine native execution, concurrent races and V3 are NOT RUN.
Python units RETIRED; integration SKIPPED THR243seq42. No schema, admission,
settings, install, deployment or restart change follows.


## U4b2 immutable Coding subject (THR336 / ROOT TASK-15144)

The internal `SequentialRepositoryPreflight.bind` writer binds one successful
U4a receipt in the existing append-only run-level preflight slot. The original
issuer and authority/definition/start/request pins stay in canonical receipt
bytes. Both complete and selected readers authenticate digest, original first
code-change visit, native parent/agent/SID and run pins. All four native
provenance columns and the run-level visit_id stay NULL; no result is fabricated
or later backfilled. Schema and historical evidence remain unchanged.

The selected Developer receives resolve-only instructions until positive subject
COMMIT. Only a successfully returned bind releases editing under that original
subject. The writer repeats exact current SHA1 repository observation outside
transaction ownership and revalidates fresh authority/session/configuration and
pins before committing. No Git/filesystem/await occurs inside its transaction.
These metadata bookends supply no racing-rename fence or permission grant.

Exact replay preserves original bytes/IDs; narrower requested prefixes only reuse
the original scope. Corrections inherit the same repository/origin/base/scope.
Another target/origin/base or scope expansion commits durable Held with a finite
cause, accountable manager and new-authorized-run/no-automatic-retry action.
Unsupported preflight can hold before a subject exists. Its distinct closed
repository-hold observation shares the existing Held reader seam, with NULL
native provenance, unchanged event/CAS prefix and no output/successor. Both
readers authenticate it; cancellation is the only later lifecycle event. Same-session
exact Held replay acknowledges original bytes without probing or releasing edits.

The authenticated original live task/principal/SID may still commit its canonical
negative `BLOCK` callback under current authority, with empty content/claims and causal
findings. Success-shaped callbacks and foreign sessions refuse; exact full-payload
replay retains the one original INTEGER result. Original safe terminal/positive outer
settlement drains without sequential acceptance: run/visit stay Held, accepted result
stays NULL, and no output, successor, editing release, resume or retry follows. Native
completed/failed status is retained; a blocked callback keeps its blocked
result/classification and closes the native task as failed after safe terminal proof.
Cancellation wins over fresh callbacks/settlement; an already committed callback may
only replay unchanged. The immutable subject, hold bytes/cause and event prefix are
preserved.

This is an internal source attachment, without a public route/CLI/TS adapter or
new admission/settings/permission/credential/grant. U7 owns transport; report an
unavailable adapter. No four-role effective-duty checkpoint is restored. U4b3
now attaches code-change declaration output and downstream current-authority
revalidation below; U5 owns review/QA/merge. Disposable scratch observations use explicit synthetic
pre-result native/authority/live scaffolding, not genuine native/V3 acceptance.
Full correction progression, racing filesystem changes and native first-edit
ordering are NOT RUN. Units RETIRED; general integration SKIPPED24342; all CI is
lint/static only. See the current [U4 spec](../../specs/2026-11-11-sequential-coding-u4.md).


## U4b3 Coding composition and ACCESS-1 (THR-336 msg131)

TASK-15167 / ROOT TASK-15165 implements R-M3-1. Founder ACCESS-1 msg131 is
controlling over the earlier PRD v1.0.3/U4 access-observer language; PRD v1.0.4
publication is tracked in THR-351. Agents share one OS user and one gh credential,
so the runtime cannot independently observe per-agent effective repository access.
The daemon rechecks current eligible/active fixed principals and unchanged saved
subject at publication/disclosure; it performs no GitHub/network I/O or fetch.
The merged local clone metadata preflight is unchanged. Downstream reviewers/QA
prove access through their own exact-head fetch; final-manager expected-head
non-admin guarded merge remains U5. Failed own operation -> BLOCK -> Held,
with denied versus unverified findings. No four-role access checkpoint returns.

At the U4b3 checkpoint only code-change@1 produced/completed/null-verdict callbacks could compose an
ordinary result envelope under genuine task/principal/SID/INTEGER, original
successful terminal/outer proof and current authority. Canonical JSON (49152-byte
maximum) has exactly `format=workflow-sequential-code-change@1`, complete original
`subject`, current visit `epoch`, full lowercase 40-hex SHA1 `head`, and
`pr={repository,number,url}` with owner/repo, positive INTEGER and matching
https://github.com/owner/repo/pull/number. Full original subject equality includes
repository ID/key, origin digest, SHA1 base and scope. These are declarations,
not daemon proof of PR/head existence, remote association or diff scope.
Capability claims stay empty. Deterministic checks bind the original native and
subject/content/recipient/proof context; U5b1 below extends assessment provenance.

Every Coding selected-input rendering rechecks current authority before returning
bytes, plus exact selected ref/provenance/hash/original recipient set and saved
subject for code-change inputs. Authority positively lost is
`sequential_authority_denied`; unavailable/stale authority is
`sequential_authority_unverified`. Disclosure blocks preserve bindings, recipient
set and selection with zero returned bytes. Successful composition failures use
U4b1's independent rollback-then-Held writer, adding finite code-change-invalid,
subject-changed/unverified and authority-denied/unverified causes. Failed COMMIT
never claims durable Held or publishes output/successor. Native settlement and
document witness behavior remain unchanged. No DDL, transport or new grant.

Source-only delivery includes disposable synthetic diagnostics, not real native/
provider/full correction/V3 acceptance. U5 and U7 remain separate. See the
[current U4 specification](../../specs/2026-11-11-sequential-coding-u4.md#access-1--u4b3-attached-source-task-15167-root-task-15165)
for the declaration, cause and evidence boundaries.


## U5a Coding evidence reader and policy (THR-336 / TASK-15200)

PRD v1.0.4 SHA256 `96925395de4e44cc5c1570deb512ec843fcfd72c0b3eaeff0423c00b58a07bb5`
and Founder msg131 ACCESS-1 control current-authority versus agent-owned access.
The new unmounted `sequential_coding_evidence.read_current_coding_evidence_uncommitted`
performs SELECT-only full selected-run reducer replay, immutable admitted pins,
original INTEGER callback/carrier, successful host and positive original outer
proof joins under the caller's owned current-authority transaction. Original
subject and current repository/base/head/PR/epoch must agree. Current active
fixed worker/registered-manager bindings are rechecked before and after deriving
policy; unavailable authority is unverified, proven lost eligibility is denied.
No Git/network/access observation occurs.

`sequential_coding_policy` unconditionally requires independent-code-review@1
APPROVE and code-qa@1 PASS, regardless of Final inputs or omitted/rerouted graph
nodes. Assessment content is exactly canonical
`{format:workflow-sequential-code-assessment@1,change:<whole code-change declaration>}`
with the existing 49152-byte JSON cap. That subject assertion is not approval;
only the original settled native verdict/carrier can qualify. All retained
code-change visit principals remain contributors across invalidated epochs;
reviewer/QA/Final are distinct and absent from that complete set. Existing
intent/action evidence refuses without another effect. Missing review/QA,
staleness, non-independence, denied/unverified authority and uncertainty raise
finite causes with no returned admissibility/executable selection/intent/action
or SQL mutation. U5a does not persist Held.

The successful in-process derivation carries original evidence/prefix pins and
requires exactly Source Boundary Lint and Web Lint (Node 24); it is not a lint
observation, live invocation proof, executable selection or lasting grant.
U5a delivered no runtime caller/route/CLI/producer. U5b1 below attaches assessment
producers; Final successes remain held. U5b2 must prove the genuine live Final,
re-read at each boundary and supply the common LOCAL Final-manager core/checks/
one owned guarded action/independent remote observation. Historical Coding
adapters, U4 owners, default admission and document behavior remain unchanged.
Synthetic out-of-repo scaffolding is not native/V3/remote acceptance. Full split,
caller inventory, effect/settlement separation and NOT-RUN obligations are in
[the U5 specification](../../specs/2026-11-11-sequential-coding-u5.md).


## U5b1 Coding assessment producers (THR-336 / TASK-15222)

The dispatcher now composes independent-code-review@1 APPROVE and code-qa@1 PASS
with completed status, matching original native verdict and empty capability
claims. Content uses U5a's closed assessment syntax and unchanged complete selected
code-change declaration. One selected change is required; all selected Coding
upstream content/verdict/ref and original successful native host/positive outer
proofs are re-read. Current active fixed bindings and immutable subject/epoch
must match. Reviewer/QA cannot assess their own selected upstream result or any
retained code-change contributor, including invalidated epochs. Their own live
exact-head fetch establishes effective access; the daemon observes no remote data.

Addressed assessment disclosure rechecks current authority, original recipients,
exact selected ref/hash, current subject/epoch and settled provenance. Denied and
unverified authority refuse with zero returned bytes and unchanged selection.
REQUEST_CHANGES/REVISE/BLOCK retain empty output/claims and own findings with
matching verdict; they issue no domain checks. Existing return/hold/counter
semantics remain. Refused successful publication rolls back before the sole U4b1
finite durable Held writer, with no accepted output/check/successor for that visit;
a failed COMMIT never claims Held. The same original finite budget pays decoded
traversal and native reads; exhaustion stays a reader refusal. No new cause or
schema is needed. U5b2 Final capability/local execution remains unavailable,
including guarded-repository-merge@1 success. No activation, access observer,
credential, daemon network I/O or historical Final adapter change follows.


## U5b2a internal Final interface (THR-336 / TASK-15240)

The unmounted `sequential_coding_final` service joins the actual original running
TaskInvocation/Pause/host handle/session with U5a full current-evidence derivation
in one current-authority boundary, then rechecks native pins and authority before
returning selection metadata. Omitted review/QA still reaches mandatory policy.
Original configured origin, subject, native workspace and all selection/result
pins are fixed. No executable command or lasting grant follows saved metadata.

Closed internal local records/readers and `workflow_sequential_final_journal`
supply a reader-first U5b2a split. A fresh genuine selection adapter is required
before exclusive original-Final-task reservation and intent publication; cwd,
operation key or path variants cannot replace that fence. Partial/error facts
remain reserved. Intent syntax requires the two exact successful selected-H lints;
syntax alone proves no provider observation. Original command result and later
remote MERGED observation remain separate; failed/lost commands stay uncertain.

U5b2b still owes common local CLI action/check observation, expected-head non-admin
guarded merge, genuine callback validation and mount. U6 mixed-history closure
and U7 task-session transport also remain. Final success keeps its existing
unavailable-output Held; the daemon performs no GitHub/network I/O. No schema,
historical Coding ABI, authority/permission owner or native settlement changes.
ACCESS-1/shared OS-user and gh credential limits remain. See the
[U5 split and caller inventory](../../specs/2026-11-11-sequential-coding-u5.md).


### U5b2b1 unmounted local action adapter (TASK-15264)

The historical Final CLI now consumes `workflow_final_local` for its unchanged
raw lint readers and one guarded command/receipt/separate-read sequence. Its
historical commands, selections and output families retain their interpretation.
The unregistered `workflow_sequential_finalize` adapter consumes the concrete
U5b2a live selection service and one original-task journal fence, raw selected-H
check/run/status snapshots and compatible local record readers. It persists
intent before action and reselects current authority/native ownership plus local
immutable repository identity immediately before the expected-head non-admin
guarded merge. Failed/lost commands remain uncertain after a separate MERGED
read; exact remote SHA1/aware time is separate from native settlement. No caller
Boolean CI pass, new credential, access observer or daemon PR I/O is supplied.

This is U5b2b1 source only. U5b2b2 still owes genuine callback-observation
validation through both history readers and existing business-Held/cancellation
owners before mounting any producer/command. U6 mixed history and U7 task-session
transport remain. Final success stays unavailable-output Held; local diagnostic
`merged` grants no output/witness/advance. Existing Pause/Resume original admission
generation, cancellation, schema and ACCESS-1/shared-user/gh limits are unchanged.


## U6a inert mixed-history interface (THR-336 / TASK-15287)

An explicit `read_sequential_history(..., task_id=...)` returns an immutable
mixed native task/result-identity/owner closure after the unchanged complete
sequential/document/old-Coding oracle validates. Default callers keep the
original result/path. The unmounted selected wrapper uses that same complete
oracle and caller snapshot. Parent/child and workflow-member fixed-point reads
include terminal paths, retain exact native values and positive INTEGER callback
quartets, reject missing/cyclic/foreign/dual ownership and charge original D2 C
work/deadline after retained L. At most512 distinct tasks; exhaustion refuses
without partial output or new allowance. Result identity lookup does not parse
callback text or prove successful host/outer settlement or effective access.

The plural task projection's separate task-scoped reader (S7a, THR-404 Option B)
does not call or change this mixed oracle. It authenticates displayed native
links and source/wait-set relations, without expanding the entire ordinary
parent/child task tree. U6a cancellation/admission callers still require the
complete oracle.

U6a adds no producer. U6b still owes mixed Founder cancellation/cascade and native
root-tail composition; existing mixed refusal/direct selected cancellation stay.
U5b2b2 callback validation/mount and U7 transport remain required; Final success
stays Held. No graph/task/result/effect/budget/Pause history is rewritten. See
[U6 specification and remainder](../../specs/2026-11-11-sequential-coding-u6.md).


### Separate mixed writer certificate — THR-404 group 7R

`read_mixed_write_history_uncommitted` is a separate writer entry. Group 7b wires
it into mixed cancellation source/target checks, legacy scope source/target,
member cancellation capture and original-owner cancellation-tail selection.
The original shared selected wrapper remains complete. The entry keeps closure I
unchanged: terminal
parents/children and complete workflow families, max512 tasks, original namespace,
owner, cycle, orphan and INTEGER-result checks. Selected v2 runs use the group-1
scoped replay and complete selected settings chains in the same snapshot.

Founder cancellation of an ordinary task first walks only its descendant subtree,
including terminal dependency paths, authenticating each walked ownership mark.
That discovery and its post-lock ordinary recheck use the existing read meter
without a 512-task ceiling. A reached sequential mark selects the atomic mixed
workflow cancellation; no reached sequential mark retains ordinary stamping and
post-commit delivery. The ordinary recheck validates the complete schema shape
and sequential version marker without replaying unrelated workflow history.
Damaged ownership outside that subtree does not refuse it; damaged walked
ownership still refuses before any stamp or Stop. Retained selected cancellation
and compatibility users of the mixed writer certificate retain their existing
512-task ceilings.

Pure engine-2 family cancellation now selects downward paths, expands each
reached run to its carrier and every visit, and continues below those members.
A selected wait-set source includes native descendant families across original
batches. On a recognized layout with the pending suffix, its extra source
expansion pages only running/held runs through
`workflow_seq_unfinished_source`, on the same planning meter, and retains the
membership identity and carrier discovery checks. An unfinished run whose carrier
is displaced outside the source subtree still refuses with native ownership
conflict. Finished families are reached only through native descendants: a
finished displaced carrier is outside this cancel and remains a report-only
logical-audit finding. Source-root cascade and terminal-source fencing cost the
selected subtree, including its finished families; only the extra source
expansion stays flat as finished history grows. Layouts without that suffix
retain the original all-source expansion, membership checks and refusals,
including a finished displaced carrier. The choice uses the same exact whole-layout
recognition as startup; cancellation never installs or repairs the suffix.
A source read only for a selected
visit's identity does not join the stamp set or select its sibling runs.
Point-stop and terminal-path refusals are unchanged. Selected full native
rows are compared, and each stamp checks the status read and affected row count.
An immediate fence's existing carrier stamp is authenticated before the request
stamp. Planning pins a savepoint, query_only, total_changes and both schema
cookies without a whole-table copy. Owner capture uses selected-task original
invocation lookups, genuine roots and indexed current-result/SID reads; unknown
owners and journals retain their uncertainty.
Native callback metadata on selected tasks includes older selected-source
results and retains exact saved-Start recognition. The budgeted discriminator
checks every object pair and walks its value before insertion. Only
successfully decoded objects in selected task_results.decision_json can
omit the final walk. This applies to full source graphs and to nonempty
run-owned selections where replay proves every addressed engine-2 run
finished or running with cancelling progress. The decision precedes batch
header substitution. Recognition still sees the whole batch. Empty,
active and mixed run-owned selections keep the original traversal.
For the same selected decisions, parent walks retain all recursive
entries and member steps. The inner hook already checked every pair,
including overwritten values. A parent skips a second scalar and text
scan for keys and direct string values of at most 512 characters each.
Long cancellation text, nonobject roots and malformed fallback keep
their full scans on the same cumulative allowance.

A later cumulative full-source writer can omit the second character walk
of a long rebrief supplement in the immediate workflow object. This requires
a finished replacement, a distinct Start result on that source, positive
original outer releases for every member, a unique completed actor result,
exact command and effect bytes against its control and the identical native
decision string reacquired in this replay. Every inner occurrence, key,
scalar check and recursive entry remains charged. Eligibility, comparison
and disposal use the original ledgers. A miss keeps the original walk.
Admission (including its dependencies and receipt), direct release, new
replacement writes, run-owned reads and independent readers get no credit.

Only full-source replay without substituted batch headers on a cumulative
native ledger can reuse plural start work. Each parsed member keeps its
original immutable encoding through the operation-key match (128 bytes
reserved per reference). Unequal originals still take the strict parse
and structural comparison. Within one native scan, only the last compiled
definition can be reused. Each request reserves 1024 bytes for the key
and its handling. Comparison checks the types and values of the row ID,
identity, version, both digests, four ABI pins and complete definition
bytes, charging each field visited. A miss pays for compilation in full.
Every command still verifies the pin, original settings, limits, assignments,
membership and residual metadata. The next scan starts cold, including
after a refusal. Complete, startup and retained inventory checks stay
independent.

The task walk begins after request locks. Every run's fence has separate counters
and a fresh deadline outside the task walk scope. All fences, native stamps,
audits and owner attachments still share one admission transaction; Stop follows
COMMIT. A later fence or attachment refusal rolls the whole request back.
Engine-1, retained and old-layout families select the existing path from observed
layout/ownership before mutation; a refusal never switches paths. The task count
ceiling is absent only on the pure engine-2 path; all finite meters remain.

This gives up the whole-family integrity check on unrelated rows and the single
five-second deadline for a family request. Unrelated damage is no longer found
by that cancel, and a multi-run request can hold the writer longer than five
seconds. Eligible run fences now replay the addressed run and its own batch;
source-session page/receipt writers and current-result publication are bounded.
Eligible source questions use indexed membership/page custody; journal data is acquired once per stored version per call. Native journal bounds and compatibility
readers remain unchanged. Member-only capture uses the same selected-task owner
lookup for exactly its carrier and visits, excluding the source, siblings and
ordinary descendants from its captured native set.

Before returning a retained inventory it proves absence over every column of the
matched retained Coding/document tables, including shared catalog/authority,
mapping, instance/task, submission/result, admission, event and publication links.
Native metadata, `coding_ordinary_cancellation` audits, ownership and Coding/draft
Pause journal entries are included. Incoming/outgoing native revisits use complete
fallback; native chain/fanout JSON is probed without changing closure I. Bounded
SQL negative probes do not acquire
ordinary native result bodies. Structured references include escaped JSON,
nested JSON, named base64/hex blobs and NativeSourceRecord typed cells. Duplicate,
malformed, opaque or unsupported encodings cannot establish absence. Any retained
reference or uncertain case selects the original complete reader and its existing
refusals; a retained family in the closure or any selected @1 run also selects it.
Only exhaustive absence returns a real EMPTY `_CodingInventory`/`QueuedStorage`,
including empty reverse point-dependency facts. It never returns retained=None
or a partial positive reconstruction.

The B1 retained-table subset uses SQL negative discrimination over every matched
column before the original bounded acquisition/decoder. Only plain ASCII values
with no reference or uncertain JSON shape can be ruled out in SQL. Duplicates,
encoded/native cells, nested JSON text, non-ASCII/opaque text and depth/number
uncertainty remain candidates. Result references inside arrays retain their
enclosing field name. Original L and retained/C ledgers remain cumulative.
Native task-results metadata and eligible audit payloads use the same conservative
candidate walk before bounded acquisition. Original Coding scalar/prefix markers
remain candidates, including compiler/validator/source pins.
Registrar matching includes case-folded `builtin:coding-v*` historical results
on selected native sources; candidate prefix lengths derive from their literals.
Action `coding_` matching folds case; namespace segments and other typed
prefixes/values retain the original case-sensitive rules. Every format key is
selected. These candidates retain COMPLETE/refusal and exact cancellation rollback.
The original audit action set is located through distinct native action values; task bindings for
Coding/workflow actions are inspected independently of payload negatives. Unknown
or encoded candidates still enter the original decoder, and every probe and
fallback shares the original ledgers and deadline. No native control action is
exempted. Raw ASCII native JSON may rule out decoded Unicode string values after
the same complete reference/marker walk. Non-ASCII raw text and keys, surrogate
escapes (including valid pairs), decoded NUL, duplicates, encoded fields, nested
JSON after Python whitespace and number/depth uncertainty retain the original
decoder. JSON1 is only a guarded negative proof, not a replacement parser.
The F layout stays COMPLETE: the copied proof avoids decode-byte exhaustion but
reaches the unchanged 32M SQL allowance in native result selection at about
1.44 seconds. The required affordable absence proof remains incomplete. This
subset makes no F write success or handler-latency claim.

A/B/C/L and the retained ledger, original caps and absolute deadline remain
cumulative through probes, selected replay and fallback. The private complete
reader composition inputs reuse the just-matched layout in the same unchanged
snapshot, avoiding a second A/B acquisition; they change no default caller or
complete data-validation algorithm. Exhaustion refuses the entire result.
C1's unused selected-root retained readers were removed by normal revert.
The complete retained Coding reconstruction and ordinary-overlay serialization
remain unchanged. Global STOP-1 certification, ten-core-table equality, all-run
returned rediscovery and run list/detail remain complete. Historical @1 Final
consumers (7c) remain complete and excluded. No lock/order, transaction, schema,
authority, permission, audit or replay change is made. Copy-only validation timings
do not establish full-handler latency.

The whole ten-core-table inventory/equality remains mandatory across retained
consumers, including disconnected sequential rows. That inventory preserves rows;
it does not semantically authenticate omitted payloads. Retained references or
uncertain native encodings (including an in-flight control result) still select
the original complete oracle/refusal. Each source/target phase keeps its original
separate allowance and one original deadline; fallback is cumulative within that
phase. Read-only lookup retains query_only, the original savepoint, monotonic
changes and both schema cookies. Original invocation identity, positive closure,
queued reverse dependencies and all-original-owner aggregation remain mandatory.
Missing handles and negative cleanup supply no root clearance.


## U6b1 unmounted mixed stop producer (TASK-15301)

`sequential_mixed_cancel.cancel_mixed` consumes the U6a full mixed oracle before
and after one admission writer transaction. It separates the normal live
ordinary cascade from terminal dependency discovery and whole sequential-family
fences. Live document/old-Coding mutation refuses pending their original writer
composition. Retained-family or unrelated native row drift rolls back the whole
transaction. Native rows outside the precise live write set, original result
identities, returned/cancelled graphs and all limits stay unchanged. Existing
engine fences own CAS/event ordering; original task_cancelled audits retain their
shape. Only an already committed callback can drain unchanged through the
existing dispatcher, without new result/visit/output/Final work.

This interface is **unmounted**. It returns opaque controls and captures original
root transitions through COMMIT, but performs no Stop, native-tail consumption,
cleanup or publication. Controls may run only after COMMIT/outside locks. Any
prepared/running/unknown journal/control ownership retains teardown-incomplete;
retained cancelled sequential graphs conservatively retain it too, pending the
U6b2 positive-original-owner composition. No PID or successful control return
supplies settlement. U6b2 must compose live retained-family writers, authenticate
cross-family ordinary overlays, refine native-tail disposition and attach the
Founder cancellation/cascade route and native-tail consumer. Existing mounted
paths, U6a/U4/U5, Pause and Final receipt uncertainty remain unchanged. No schema,
endpoint, retry or execution entitlement is added. U5b2b2/U7 remain required;
Final success stays Held. See the [U6 remainder](../../specs/2026-11-11-sequential-coding-u6.md).


## U6b2a unmounted original-owner disposition (TASK-15325)

`sequential_cancellation_tail.cancelled_owner_disposition_uncommitted` reads
complete mixed history in its caller's original lock/snapshot/allowances, then
qualifies one original cancelled source/visit against actual native host, close
and release observations. Missing/prepared/unknown/uncertain or still-owned
observations remain unsettled; conflicting history/identity refuses. It writes
nothing and clears no owner. A positive one-owner observation is neither a
reusable receipt nor whole-root clearance; every other captured owner and native
root protection remains controlling. No caller is mounted. U6b2b still owns live
retained-family/cross-family overlay composition, owner aggregation/history and
Founder/native-tail attachment. U6b1, old Coding/document and U4/U5/Pause/Final
owners stay unchanged. See the [current U6 remainder](../../specs/2026-11-11-sequential-coding-u6.md).


## U6b2b mounted mixed cancellation (TASK-15349)

This supersedes the earlier U6a/U6b1/U6b2a unmounted/remainder statuses. The
existing Founder cancel/cascade selects one mixed admission transaction for
fresh sequential stops and sequential-dependent ancestry. Under the profile
and publisher locks, this writer acquires and releases its publication lease
inside the same `BEGIN IMMEDIATE` transaction. A refusal rolls back the lease
and cancellation together. Terminal-source settlement keeps its separate lease
transactions. The mixed writer reuses Coding's
original inner command/event/native-overlay writer and document draft/review
inner cancellation events. Detached native rows use the mixed overlay owner;
each live task has one overlay/audit. Original complete readers, immutable
returned/cancelled graphs, terminal dependency traversal, point/hidden-live
refusals, post-oracle rollback and COMMIT-before-Stop remain controlling.
Standalone ordinary/document-only paths keep their behavior. Historical live
document roots without an existing dispatch owner still refuse.

Manager Option B composes proof owners. U6b2a retains its original predicates and selects
only original sequential source/visit invocations. Other captured owners use
only their existing original family qualification. Old Coding reads its own
committed outer/native settlement; ordinary/document invocations have no
existing positive cancellation-outer qualification, so the specified fallback
keeps them UNSETTLED. Journal-only originals, prepared/unknown/missing controls,
unsettled outers and lost originals remain incomplete. No invocation is
fabricated and no native ownership is cleared to force settlement.

For engine-2 cancellation the callback and result consumer share one locked
take. The winner, Founder route or terminal-source publisher passes the
original controls to the org's four Stop workers after COMMIT. Wired tokens
latch before queueing. A blocked control leaves the other workers, deadline
and notice services independent. Job drain starts without waiting for Stop.
Manager publication and terminal-source discovery return after dispatch.
The Founder response still waits for the ordered list of successful control
calls in `killed`. Disconnect cannot cancel an accepted control. A return,
dispatch error or lost publisher alone proves neither teardown nor release.
An in-flight control prevents org detach and root batch retirement. Shutdown
joins submitted controls before closing the org database.

The ephemeral `CancelOwners` handoff retains the original root captures through
COMMIT and original native close/release/family callbacks. One positive of many
cannot deliver safe disposition. Only all captured owners positive permits the
existing safe root-tail consumer, still subject to native protections. Negative
or impossible qualification delivers one incomplete batch; no cleanup retry or
durable receipt is introduced. U5b2b2/U7–U9 and native/V3 acceptance remain
separate. See the [current U6 owner table](../../specs/2026-11-11-sequential-coding-u6.md#u6b2b-mounted-composition-task-15349).


The U6 mixed stop authenticates combined history before composing legacy document lookup
and the original cancelled document/Coding terminal/outer consumers on that same
connection. Legacy consumers preserve every enrolled core sequential row; the changed
mixed target is authenticated after scope reset using ABSENCE-OR-COMPLETE above.
Default standalone validation remains unchanged. This
composition repairs mounted cancellation without changing captured ordinary/document
UNSETTLED qualification or granting native/V3 acceptance.

### U5b2b2 Final observation declaration / unmounted reader (R-M3-3)

`workflow-sequential-coding-final-observation@1` is closed canonical JSON, total
<=49152 bytes, exactly format/change/selection_digest/intent/command/remote.
It retains the full selected change and saved intent including both complete
lint-observation records, a succeeded=true/exit0 command, and separate remote
MERGED/full actual commit/aware-time observation, with all original digest links.
Only `merged` uses these bytes in the unchanged generic callback carrier.
Failed/uncertain/missing command or recording failure (`command=None`, TASK-15275)
uses causal BLOCK, empty content/claims, unchanged local records and no reissue.
Provider page dumps remain local; syntax is neither an access observer nor proof
of per-agent credential isolation.

The unmounted `read_final_callback_uncommitted` composes complete/selected U6
mixed history, re-reads original INTEGER callback/host/positive outer proofs,
current ACCESS-1 authority/unchanged subject, selected pins and three mandatory
settled independent upstream results. It refuses malformed/stale/foreign/
replayed/changed, denied versus unverified, cancellation/Pause/Held and exhausted
reads with zero candidate writes. R-M3-2 retains per-complete-read D2 allowances
on one original deadline. No production caller, hold/acceptance writer or local
action mount is added. Existing successful Final rollback-then-Held and callback
drain/cancellation/Pause/receipt uncertainty remain unchanged.

R-M3-3 assigns **U7** selected task-session-only Final transport, local adapter
mount in the genuine live Final-manager session, validation acceptance wiring,
and the decision to admit guarded-repository-merge@1 success. U5b2b2 does not
mount execute_selected_final or wire _advance. Final success stays Held; there
is no daemon GitHub/network I/O, second CLI OrgState, historical family reuse,
new endpoint/public command, credential/permission/access observer or deployment.
See [U5](../../specs/2026-11-11-sequential-coding-u5.md).


## U7a common read projections (TASK-15465, R-M3-4)

Six existing-Founder-bearer GETs expose stored sequential definition versions,
repo-free settings, runs/detail and source/carrier/visit task links, under
`/workflows/sequential` and `/tasks/{task_id}/sequential-workflow`. Exact paths,
closed records, audience/privacy and remaining U7b–U7d work are in the current
[U7 specification](../../specs/2026-11-11-sequential-coding-u7.md).
These original @1 SELECT-only snapshots authenticate complete history and fresh
current authority; the additive plural @2 task GET uses the S7a task-scoped data
contract (THR-404 Option B), while @2 run list/detail keeps complete history;
GET allocates/writes nothing. Absent-task404 precedes ownership409. Denied/foreign
reads return no workflow content or link. Existing Founder task-result visibility
supplies authored-content access; agent sessions retain their addressed readers.
No managed-connector allowlist or credential/permission changes. TS mirrors,
classification and OpenAPI ship together; retired Vitest is not restored.
U7b settings CAS and original lookup are implemented in source below. The
U7c/U7d sections below supersede this earlier transport/Final-Held checkpoint.
U9 mounts public Coding selection and old-fresh refusal atomically; no human/
browser start. ACCESS-1/shared-OS-user/gh limitations, original Pause/receipt
uncertainty/cancellation and historical families remain.


## U7b repo-free settings and original save (TASK-15482)

The existing Founder bearer now supports PUT `/workflows/sequential/settings`
with closed canonical settings-put@1 (definition pin, bindings, limits, expected
generation and stable key), and separate GET `/workflows/sequential/settings/operations`
with operation_key query. Save appends only compatible immutable settings/operation
rows, preserving current admission (initial Disabled) and allocating zero work.
Same-key/body replay and lookup return the original receipt/snapshot, separately
from U7a's latest settings GET; a changed body refuses. No schema or historical
Coding settings/key-reader change. Exact routes, closed shapes, limits, native
writer rechecks, client custody and evidence limits are in the current U7 spec.
The browser provider retains a frozen org-local pending/uncertain operation with
one PUT, matching-original-only reconciliation and no locale-triggered work.
No new rendered UI, bearer fallback, agent/native audience entitlement, remote
allowlist, repository setup selector, admission action, fresh start or Final mount.
Final success stays Held; U7c/U7d, U8/U9 and native/V3 acceptance remain separate.


## U7c1 selected task-session reads and LOCAL Final mount (TASK-15494)

Two task-session-only GETs expose the committed subject at
`/workflows/sequential/repository-preflight` and the live selected Final manager
selection at `/workflows/sequential/final-manager`. Subject read is zero-write;
unbound subject refuses and does not bind/release editing. Both derive native
task/principal/current SID from the original binding, reject browser/bearer,
foreign/recovery/ended sessions, and bookend current ACCESS-1 authority, full
mixed history, native owner and cancellation under a SELECT-only snapshot.
Native SurfaceAllowList excludes the two new GETs. Existing audience rules,
managed allowlist and auth grants are unchanged; no TS/browser mirror.

`workflows sequential finalize` mounts U5b2b1 locally through fresh HTTP
selections, without a second CLI OrgState or daemon effect/network I/O. Original
intent/fence/expected-head non-admin action/separate-read/receipt uncertainty
remain. The command saves/prints the compatible unchanged callback carrier;
only the genuine manager's own FINAL callback supplies native provenance.
U5b2b2 validates after positive outer settlement; **Final success remains Held**.
U7c2 still owes compatible Final witness/output acceptance, U7d agent initiation,
and U9 atomic fresh-start cutover. Full command/route grammar, audience exclusions,
per-read allowances and SYNTHETIC evidence limits: [current U7 spec](../../specs/2026-11-11-sequential-coding-u7.md).
No schema/permission/credential/access observer or live operation is introduced.

## U7c2a unmounted Final witness (TASK-15549)

The compatible Final consumer now rereads the actual selected callback through
the original complete reader and derives deterministic receipts/verified checks
and addressed recipients in the caller's original locked transaction. It binds
the complete canonical observation digest, original INTEGER result and
carrier/host/outer proof digests, immutable selection pins and fixed recipients.
All new copies/walks prepay the SAME original allowance/deadline; refusal escapes
unchanged and the original SQL hook is restored. There is no production caller,
write, effect or admission. **Final success stays Held.** U7c2b still must supply
complete output-history acceptance and same-transaction publication/return
validation before mounting (subsequently supplied by U7c2b); U9 now mounts
public fresh Coding selection together with the old-fresh fence.
The [current U7 spec](../../specs/2026-11-11-sequential-coding-u7.md)
records the pre-edit split, witness preimage, allowance accounting and evidence
limits. ACCESS-1/current authority, agent-owned effective access, original Pause,
receipt uncertainty/no reissue, U6 and historical owners remain unchanged.

## U7c2b current Final admission (TASK-15564)

This supersedes earlier dated U7c1/U7c2a Final-Held checkpoints. The post-outer
dispatcher now admits validated Final success in its ORIGINAL locked authority
transaction. Complete replay independently authenticates the persisted entire
observation, INTEGER callback, original terminal/outer, selecting event/CAS,
immutable subject, retained current-slot upstream development/APPROVE/PASS and
exact recipient/check receipts. Same-transaction complete mixed target validation
checks acceptance, transition/successor, terminal return and original caller
fields before COMMIT/notification. Duplicate callback validates persisted
publication without DML or duplicate notification. Late failure rolls back all
staged publication. No LOCAL action is repeated.

Original caps/deadline and R-M3-2 per-read allowances remain; new parse/copy/walk
work prepays the original allowance and SQL hooks return to their owner. Genuine
pre-write exhaustion escapes without DML/COMMIT; late target refusal rolls back
staged DML. Malformed history stays unverified; current authority denied versus
unverified remains distinct. ACCESS-1 rechecks current fixed eligible principals
and unchanged subject/origin only. No daemon GitHub/network observer, credential
or effective-access claim. Original Pause, receipt uncertainty command=None/no
reissue, cancellation, U6b2a and Option B UNSETTLED retain their owners.

U9 now mounts public fresh Coding selection and old-fresh refusal atomically.
Native/V3/V5/M4 and genuine
access/merge/activation acceptance remain separate. Source diagnostics are
out-of-repo SYNTHETIC; units/Vitest RETIRED, integration SKIPPED24342 and no E2E.
See the [current U7 spec](../../specs/2026-11-11-sequential-coding-u7.md#u7c2b-complete-final-admission-task-15564).

R-M3-6 / TASK-15570 authorizes the single additional protected-owner exception
`sequential_views.py` for browser-only Final redaction. After unchanged complete
replay, an accepted `guarded-repository-merge@1` output's existing `content_utf8`
contains only canonical `{"format":"workflow-sequential-coding-final-summary@1","outcome":"merged"}`.
Successful Final visits also project `findings` as an empty array: arbitrary
finding text can carry native material, and the existing outcome conveys success.
No observation or finding text, diagnostic, native pin/path/SID/handle, intent,
command, remote record or other native proof is copied. `content_digest` still identifies
the ORIGINAL stored output, not this browser summary. OutputView/RunDetail and
all route/OpenAPI/classification/TS shapes stay unchanged; every other output
contract retains its original verbatim content. Stored observation/carrier bytes,
complete/selected history, witness preimage and all readers/validators keep their
original behavior. This is solely a browser disclosure boundary, with no new
agent capability, access grant or LOCAL action. Synthetic B/H projection parity
and prior-H RED / exact-head GREEN evidence are in
`dev_agent/output/TASK-15570/handoff.md`. TASK-15571 found a sibling findings leak;
TASK-15572 extends the existing keeper with nonempty native-bearing findings and
records its correction in `dev_agent/output/TASK-15572/handoff.md`. Prior failure
history remains; no native/V3/real-merge claim follows.


## U7d ordinary sequential-start completion (TASK-15578)

The unchanged sequential StartCommand is consumed only through its executable
team manager's own ordinary `workflow_start` completion. Sequential intake now
requires the CLI label with no browser Origin, and under the original binding
lease compares supplied identities to the actual tracker org/task/principal/SID,
rejects recovery and requires completed status without a job wait. The label is
not a credential. The existing venue/settings/pin/ancestry precheck precedes
result insertion. The existing result consumer derives the positive INTEGER
from the committed native PK/full report and authenticates the original native
invocation before atomic native-action/graph/source parking. Pending replay after
tracker clear also selects the saved sequential decision and compares the full native payload, including when the incoming action changes.
Exact full replay keeps original bytes/IDs; changed body/key reuse refuses and
transport loss never authorizes reissue. Cancellation, original limits and positive original host/outer
settlement before first-visit release remain with their unchanged owners.

At the historical U7d checkpoint, public live fresh start was OFF behind the
disposable-venue guard. U9 now mounts reviewed-v2 public Coding selection and
old fresh @1/@2 refusal atomically. Fresh Coding requires latest Allowed NEW
settings, compatible storage, mounted native runtime and current authority;
`check_venue_start` remains only for noncatalog V3 fixtures. A missing marker
supplies no authority and a marker cannot bypass Coding selection. There is no
flag shortcut or historical engine fallback. Admitted old @1/@2, original return and
source/thread association, U7a/U7b/U7c, Pause/U6 and LOCAL Final/receipt uncertainty
are unchanged. R1a now admits eligible thread-originated ordinary task ancestry
and runs the guarded terminal return tail above; workflow hold/return notifications
and initiator continuation remain excluded.
No new route/schema/credential/permission/access observer or daemon network I/O.
See the [current U7 source and evidence limits](../../specs/2026-11-11-sequential-coding-u7.md#u7d-ordinary-source-completion-consumer-task-15578).

## U9 release boundary and atomic cutover (TASK-15624)

R1c generalizes `sequential_release` to one literal `MANIFEST` indexed by
identity and version. Each entry pins the `runtime` package resource, exact
size, source/canonical digests and compiler/validator/interpreter/capability
ABIs. `select_bundled_release` re-reads and validates those bytes, then uses the
common engine; no Coding identity gate selects the live lane. The sole shipped
entry remains `release/happyranch/coding` v2, `coding.v2.json` (3795 bytes), with
unchanged source/definition/ABI pins. `coding.v1.json` is retired legacy grammar:
fresh selection refuses `coding_fresh_start_retired`, with no filesystem fallback.
A2's existing registrar and A4/offline consumers share that manifest via
`preset_catalog`/`inspect_definition`; `PRESET_CATALOG` is only a compatibility
projection. S8b keeps Coding v3 in the separate generic registration catalog
alongside v2; the public manifest and Start@1 composer remain v2 only, with
public @2 discovery/compose and admission available above.
Exact existing registration writes zero; mismatches refuse. There
is no competing registrar, Allow/default/role write or live setup change.
U9b mounts this fresh-only selector together with `coding_fresh_start_retired`
at old callback intake and consumption/inner writers, after authenticated exact
admitted replay. Literal old @1/@2 syntax/history, callback/settlement/cancellation
and LOCAL Final remain with their original family owners.

Every bundled fresh start independently requires mounted native runtime and
installed exact registration, current authority/eligible roles, and latest
Allowed NEW settings. A known bundled identity with an unsupported version
refuses; a V3 marker cannot divert it into the fixture lane. Noncatalog V3
fixtures keep the original disposable fence and common engine. A missing marker grants no authority.
Start@1 still permits one run with fixed assignments and old source-terminal
return semantics; R1c adds no @2, discovery route/composer or chain replacement.
No endpoint, flag, startup installation, old-settings conversion or legacy
progression fallback is added. Only the genuine original ordinary manager source
callback initiates work; positive original host/outer settlement still releases
the first visit.

Original-pin validation authenticates the immutable definition/settings/operation
snapshot and all native/history checks without a latest-generation veto. Fresh
`sequential_start._selection` AND engine `_prepare_admission` retain that veto
and their original codes. A valid admitted run previously stranded solely by
newer Allowed/Disabled defaults can continue at its original pins; no saved row
changes, re-pinning or budget replenishment occurs. Invalid/missing/originally
Disabled pins still refuse. Existing limits and R-M3-2 per-read allowances remain.

Offline setup/admission below remains separate authority. Source delivery and
out-of-repo SYNTHETIC diagnostics do not prove live installation, loaded identity,
native/V3/V5/M4 or operator acceptance. TASK-15719 historically repaired the
retired installer's ceiling through its own finite operator allowance and complete
preservation; copy execution is separate from live acceptance. See the
[compatibility table/full caller inventory](../../specs/2026-11-12-sequential-coding-u9.md)
and [operator install/backout](../../operations/sequential-coding-cutover.md).

## U9b inert operator registration and admission (TASK-15616)

Superseded by S8b: registration-only Coding v3; fresh offline admission refuses
`sequential_coding_registration_only`. The v2 registration/admission description
below is historical; original operation replay and readback retain their rules.

`scripts/setup_sequential_coding.py` is an explicit cooperative offline operator
entry point. `register` uses only the reviewed bundled Coding v2/full ABI pin and
appends a missing definition without defaults or admission; an exact existing
definition is a read-only no-op. Existing Workflows Setup Save creates new repo-free
defaults initially Disabled and preserves admission on later saves, unchanged.

A separate `admission` operation takes canonical <=16384-byte
`workflow-sequential-coding-admission@1` with exactly format, operation_key,
definition, expected_generation and admission (Allowed/Disabled). It requires
already saved NEW defaults, copies their bindings/limits and advances generation
under CAS. `operator/sequential-coding` is an offline settings operation namespace,
separate from Founder Save/lookup, not a new agent, permission or auth rule.
Exact original replay authenticates command/receipt before current CAS and writes
nothing; changed bodies conflict. Read-only `admission-show` separates original
receipt from latest generation/admission. Preserve original command/key on loss.

The existing offline owner requires registered stopped-state and operator-held
complete native writer/preparation/process/job exclusion. Agent environments
refuse. Fresh writes need a verified independent checkpointed backup. Complete
readers, exact scoped preservation of all three writable tables plus complete
SQL/identity, verified backup and lifecycle rereads enclose one writer/COMMIT.
TASK-15618 sizes this operator for retained ordinary history with one original
900-second cooperative deadline, a streamed <=32GiB backup hash in 4MiB chunks,
and a 640M-step ownership SQL guard; default readers keep 32M. The separate
retired installer independently selected its own operator allowance. The existing
8192-row/64MiB workflow acquisition limits remain. An INSERT-only SQLite authorizer
and exact expected append comparison protect all original rows and SQL. Replay/
readback need no backup hash. See the [sizing and caller inventory](../../specs/2026-11-12-sequential-coding-u9.md#retained-history-repair-task-15618).
TASK-15719 sizes the installer separately without changing shared default budgets
or omitting any retained table. Exit4 retains
COMMIT/rollback/close/delivery/post-publication uncertainty, with no automatic retry.
It installs no schema, creates no marker/run/task or native/remote action, converts
no old Explicit setting and runs nothing at startup. Installation used the
now-retired explicit offline schema path. See the
[operator procedure](../../operations/sequential-coding-cutover.md).

The original TASK-15616 setup unit was inert. TASK-15624 now supplies the paired
public Coding selector/old-fresh fence described above and updates host setup
copy accordingly. Historical replay, settlement, cancellation, LOCAL Final,
U7/U8, Pause and original budgets retain their owners. Noncatalog V3 fixtures
still require `check_venue_start`.
No live setup/admission/deploy/restart, genuine scratch, V3 extension or effect
recovery is authorized. Source/static and synthetic diagnostics do not establish
operator/native/V3 acceptance; independent review/QA and manager merge remain.


## U4c current selected-Developer repository transport (TASK-15660)

The earlier U4 checkpoint's unavailable public subject-binding adapter is
superseded by [U4c](../../specs/2026-11-12-sequential-coding-u4c.md).
`happyranch workflows sequential repository-resolve` and `repository-bind`
require `--org ORG --session-id CURRENT --from-file /absolute/command.json --json`.
The canonical closed command contains exactly `format` with value
`workflow-sequential-repository-command@1`, `repo_key`, `base`, and `scope`.
There is no operation key or response cache. The existing 48KiB command bound
and repository service limits apply without a new allowance.

Both POSTs reuse U7c1's own-current ordinary task-session route boundary. The
server derives task/principal, then a SELECT-only adapter gate checks ownership
and the current selected Developer code-change visit before either service call.
Non-selected ordinary/non-sequential, browser/bearer, foreign, ended, recovery
and thread callers refuse with zero INSERT/UPDATE/DELETE and zero COMMITs.
Existing refusal codes remain: 403 audience/session, 404 absent task, and 409
sequential_carrier_identity_conflict for ordinary non-visit ownership or
sequential_repository_session_unavailable for unavailable Developer selection.
Native browser audience is explicitly excluded; no TS mirror applies. Current
session checks bookend off-loop service execution. The service's unchanged
selected/native checks remain authoritative: selection lost after the gate can
still refuse with the pre-existing transient lease. This residual window is
accepted; no atomic racing-session or filesystem fence is added.

Resolve returns a fresh current-authority receipt on each call and persists no
repository/subject/hold/evidence/business rows. The coordinator's transient
publication lease is acquired and released; successful resolve is not zero total
writes. It never binds or releases editing. Bind forwards existing behavior:
exact/narrower requests reuse the original immutable subject; drift returns a
durable Held, preserving original subject/hold bytes. An identical request
after origin drift yields `repository_changed`, which takes precedence over
original success. Broader supported scope yields the existing
`sequential_repository_subject_changed` Held; subsequent changed requests may
refuse `sequential_repository_hold_conflict`. No body-conflict policy is added.
The CLI prints the original service JSON, exits 2 on Held/refusal/uncertainty,
and never retries automatically. After transport loss the Developer may
explicitly reissue the same canonical body; current bind semantics still win.
Only positive subject COMMIT releases editing; failed COMMIT releases nothing.
U7c1 GET `repository-preflight` remains a read of the already-bound subject.
No selected-context, observer, schema, credential, permission generation,
network/effect, historical evidence or live deployment change follows.

## I1a offline installation integrity

P10 retires the standalone CLI protocol described here; physical integrity
primitives and fresh-org target validation remain. P11 owns retained providers.

The former explicit sequential installer checked full native integrity on source,
RO/query-only backup, writer source and actual writable target before any
COMMIT. One cumulative integrity ledger is capped at 640M VM steps over the
original offline 900s operation, separate from all logical/ownership/inventory
budgets. Non-ok and unavailable results refuse with sanitized stage/cause;
owned rollback, close and independent original-inventory equality are required
for `not_installed`, otherwise disposition is `unknown`. There is no new
post-COMMIT physical veto or restore. I2 removes inline physical checks; the
daily advisory report is I1b, and automatic A4 bootstrap is retired. See the
[I1a contract](../../specs/2026-11-14-automatic-workflow-setup.md).


## D37 logical audit (PR3 staged delivery)

Each existing daily integrity tick also invokes a separate report-only logical
worker for the exact eligible @2 layout/mode. The physical check keeps its own
outcome, storage and subprocess custody. No new configuration or schedule exists.
Each successful eligible light attachment asynchronously schedules one bounded
report-only `workflow_logical_audit.run_cycle` attempt, independently of the
daily date. Audit availability and findings
never gate acting, admission or load, and cause no holds or repairs.

The logical worker spends at most eight page attempts per cycle, including its
eligibility snapshot and retries. A page has at most16 rows and its own unchanged
finite read meter, fresh RO/query-only snapshot and exact schema recognition.
Events use sequence ranges to a captured run CAS/event high-water, retaining
sequence/digest/key marks and text-free reducer continuation. The addressed
run's finite non-event closure is reacquired on each page's unchanged meter;
the page length bounds event rows, not those dependency rows. Causal read-meter
exhaustion in row validation or event replay, including SQLite progress refusal,
reports `incomplete_page_exhausted` with outcome `incomplete`, not an integrity
finding. It emits no integrity audit row, retains the captured range in the
existing unrecorded retry path with its cursor unchanged, and credits zero coverage. Genuine integrity predicate failures remain `logical_page_invalid`.
The durable audit report still precedes cursor movement; retry and checkpoint
ordering are unchanged. Four run slots rotate within the event domain;
domains rotate after each range. Changed CAS is `incomplete_run_changed`, never
a clean observation. A bad range gets one fresh-snapshot retry; a durable
`workflow_logical_integrity_finding` through the existing audit writer (empty
native task_id) must commit before persisting an advanced range cursor. It remains in the retry ring;
only one old retry gets a turn per cycle, leaving turns for healthy ranges.
An unavailable finding sink leaves that range cursor unchanged, retains an
explicitly unrecorded retry, and still gives other domains their turns.
If failure occurs before a trustworthy range key is available, the worker retains
its unchanged cursor and rotates to healthy domains. For pending WITHOUT ROWID
keys it captures the remaining `(after,end]` interval, with an open upper endpoint
when no maximum can be read. After a durable finding it replaces that interval
with two disjoint children whose union is exactly the parent. Lexical separators
are range bounds, never claimed stored keys. Each child uses bounded primary-key
acquisition; successful pages retain their unvisited suffix, and failed children
rotate and subdivide. Adjacent/unrepresentable bounds retain the parent. A failed
finding sink keeps the whole unrecorded interval; no subdivision or skip occurs.
The failed ordinary cursor stays intact until intervals own the remaining work.
Later ordinary turns resweep the complement of queued intervals, skipping an
interval only on its recorded durable finding. Unrecorded intervals retain that
cursor. This revisits completed healthy ranges for late arrivals while a bad
range remains in retry; the interval ring independently rotates/subdivides. This
allows healthy keys behind a damaged range to be visited when SQLite can seek
around it; damage preventing even bounded seeks remains explicitly incomplete.

The owner-only `logical-checkpoint.json` under the existing
`workflow-integrity/<runtime-key>/<org>/` directory uses unique exclusive pending
files, fsync and atomic replace, with a nonblocking single-worker lock. Crash
before replace preserves the previous cursor; crash after finding commit may
repeat that finding with the same range digest. Checkpoints hold domain cursors,
run high-water/continuation marks, retry keys/digests/counters and coverage, never
copied output text and never workflow-table state. Unreadable/malformed storage
reports incomplete and preserves the old checkpoint. A one MiB checkpoint
storage ceiling can itself make the audit incomplete; it is not admission policy.
Every candidate cursor/retry update is serialized against that ceiling before
replacement. If it cannot fit, the worker restores the prior cursor and complete
retry population and reports `incomplete_retry_metadata_exhausted`; the old
checkpoint bytes survive. The unsaved obligation remains represented by its old
cursor or parent interval. No retry is truncated, evicted or dropped for capacity.
A growing population can therefore exhaust representation and prevent further
progress; this is incomplete coverage, never clean and never admission policy.
The checkpoint's database identity digest must match every resumed snapshot;
replacement is reported incomplete and never inherits another DB's coverage.
Unscheduled hook calls preserve the daily date marker, so they cannot erase a
recorded daily attempt.

The semantic loop is shared with `_generic_control_history`, including original
admission pins, the existing result/control reducers, holds, cancellation,
original native closure and final mutable projections. Each event is reduced
once per captured pass. Final predicates run only when the cursor reaches the
captured high-water. Dependency/native projection digests supplement CAS: a
changed captured closure is incomplete, never spliced into a clean result.
The cursor and reducer continuation share the same atomic replacement. Stored
state contains projection reference keys/counters and closed enum tags, seen
visit/event/control keys and digests, revision counters, closed-visit keys and
a reducer-state digest. Findings/selections are rehydrated from one digest-pinned
previous transition, hold cause from a digest-pinned hold; neither text is copied
into the checkpoint. A 4a chain-only mark restarts at sequence1 because it has
no semantic coverage to inherit. Complete readers do not construct checkpoints.

This staged worker checks run/visit shape and pinned digests, event sequence/hash
chains and semantic projections, auxiliary row digests/FKs, event/wake and
visit/notification completeness in both directions, output/native/recipient
identity, controls/receipts and assignments/counters against replay, plus
pending=inbox-minus-consumption in both directions. Receipt and consumed-row
sweeps authenticate the exact native decision, original receipt identity and
immutable SID page with the shared session validator, then compare the complete
receipt-owned consumed tuple set in both directions (including extra keys outside
the delivered page). Additive checkpoint domains begin with zero coverage while
retaining original cursor/retry custody. Settings and operation sweeps authenticate
every historical snapshot and exact original request/receipt in both directions.
Each generation above1 must have its immediate predecessor under the same
(org, definition identity) unique key; this proves finite-chain continuity without
loading the whole chain. Global ownership and native task sweeps probe both
directions, including explicit ordinary marks, missing marks and dangling owners.
They preflight bounded native/binding scalars before sharing the original selected
owner validator; supported parent/principal/team/SID closure remains authenticated
by semantic replay. The independent inventory also sweeps every retained document
and coding operational table by rowid. Any positive foreign row, including an
orphan without a run or native owner, is a report-only finding. Inventory cursors
start below the signed SQLite rowid range, so nonpositive native/ownership keys
are included. These domains run even when runtime readers choose compatibility.

D40 keeps `_eligible`, `check_page`, and complete reader contracts unchanged.
Compatibility orgs do not receive clean semantic coverage: normal audit ranges
are listed under `not_audited_compatibility`, with a count, closed causes and run
keys where applicable. Durable integrity events retain each excluded range; the
checkpoint/report retains the latest excluded range per domain, not a unique
lifetime total. Causes distinguish old layout, engine1, retained owners, coding
settings and positive retained operational tables. Excluded ranges remain in
durable incomplete/retry coverage. Global findings never become startup, load,
act or admission gates.

Source wait-set and membership sweeps plus forward run checks authenticate both
directions and a complete original native batch, using the shared
`validate_batch_history` predicates. Each run's original source/result selects
all batch headers and both membership lookup directions; exact run/member key
sets and the original native command bytes must agree. Original result identity
and immutable definition/settings receipts are checked on that same page meter.
A wait-set page uses one member as its nonempty witness, with the independent
membership sweep checking every member, rather than acquiring source lifetime
history. Explicit legacy unmounted singleton histories retain the complete
reader's original boundary. As with the complete reader, a wholly erased batch
with no retained run/member witness leaves no independent inventory anchor.
Lifetime delivery sweeps authenticate each retained SID's entire delivered page
with the shared session validator, even without a consumption receipt. Orphan
delivery rows and damaged wake/source/member identities are findings. These
three domains append after the existing inventory domains, with fresh zero
coverage and no inherited positions. Large dependency closures may still
exhaust their finite meter and remain incomplete.

Pending interval partitioning and candidate-size preflight now represent these
last named audit obligations. Coverage counters identify visited domains/rows;
a finite cycle still reports incomplete, including unresolved retry intervals,
compatibility exclusions, meter exhaustion and unrepresentable metadata.
The checkpoint persists the incomplete outcome;
the monitor logs the cycle's coverage without copying any workflow output.
Event-chain validation alone is not semantic transition replay or a complete
integrity certificate. Existing complete readers and all writer checks remain.

## I1b daily advisory physical report

The existing future-local 03:00 sweep wake independently starts a serial
known-org read-only pass. It reserves each org/date before checking, including
broken/unattached roots; missed wakes have no catch-up. The I1a native full
checker is reused unchanged on one live RO/query-only snapshot with a separate
640M/60s daily allowance, 0.5s cumulative busy admission, one MiB values and
bounded terminate/kill custody. The read helper has no installer, cleanup or
native writer authority. Unreaped originals prevent replacement readers.

Outcomes are advisory only: native physical ok is not logical/native-closure or
authority proof. Failure/unavailable/reporting loss never gates workflow loads,
tasks or admission. The existing Audit action `workflow_integrity_check` and
private external date/latest reports carry sanitized closed results; A3 owns
later setup-status visibility. See [observability](observability.md#daily-workflow-physical-integrity-advisory-i1b).
I2 removes full `PRAGMA integrity_check` from loads; I1a install/upgrade-time
full checks and this I1b daily advisory check remain. All current parts 2–7,
FK, L32M, A/B/C2M, logical caps and five-second readers remain unchanged;
the startup envelope is ≤10s.


## Independent workflow setup status (A3)

Founder-bearer GET `/api/v1/runtime/workflow-setup/orgs/{slug}` reads private
setup evidence and the bounded I1b latest report independently of OrgDep,
OrgState attachment and org database availability. Unknown slugs return a
closed 404 without an org inventory. Unexpected query/body is 422; idle is 409;
success uses no-store. Missing, malformed, unsafe or ambiguous attempt evidence
is `unknown/evidence_unavailable`, never inferred installation success.
The read-only setup event namespace is bounded to 64 attempts, 16 records each,
64 KiB per record, 4 MiB and one second per acquisition. A4 owns publication
and automatic setup; this slice performs neither.

The existing Workflows surface shows status independently of failed
definition/settings reads. The task banner returns empty only after a real
task, current authority and complete history prove sequential absence.
Corrupt, partial, denied or exhausted reads retain their original errors,
including when installation evidence reports success. A3 changes no integrity
reader, FK check, logical/SQL cap or five-second policy; I2 separately removes
load-time physical checks.

The card exposes only `integrity_report` outcome, closed reason, original
checked_at/scheduled_date and external/audit reporting. Stale results retain
their original date; missing or unavailable evidence never means today's
success. No raw integrity diagnostics cross the route. Setup/report evidence
grants no workflow permission. English and Simplified Chinese share this
behavior. No page, Audit UI, notification or required check is added.

## S6a: internal decision continuations

A version3 `seq_source_wait_set` initiator remains an ordinary native session
owner. Pending addressed inbox events may admit that task while other runs and
ordinary children continue. Native admission snapshots delivery once for each
new SID; prompt reads use only its stored page, including an empty page. Late
events remain pending. Queue coalescing does not consume an event or complete
the initiating task. Native close/release retries its pending wake; startup
reconstructs pending visit outboxes and initiator receipts. A drained control/wait
receipt admits one further ordinary final-decision session without completing it. Unfinished ordinary chain/fanout state survives event entry.
Resume and the existing Pause discovery sweep publish ready wait-set initiators
through that same continuation owner and coalescing queue. A wake consumed during
Pause remains pending for Resume; native generation/current-ownership and
TaskInvocation fences still decide session admission.
Resume acknowledges release only after actual delivery or an already-pending
coalesced item. Queue admission refusal, including shutdown, retains the release
generation; an initiator that is no longer ready needs no publication.

Dependency observations fetch a bounded active set: unfinished ordinary children
and retained native join members, excluding workflow carriers. Settled children
outside the current join remain in history and cannot veto readiness, startup
rediscovery or final done. Active-set overflow is unavailable/nonterminal; it
ceases to block once that work settles.

The internal closed decisions are `workflow_control` with `workflow` containing
the existing `workflow-sequential-control@2` command, and `workflow_wait` with
`run_ids` listing known owned runs. Both accept optional `consume_notifications`
(maximum 32 distinct delivered IDs), retaining S5's stored-page consumption default
and existing receipt validation. A wait requires a consumed event or an
outstanding run/ordinary dependency, with one exception below.
Public composition supports unchanged Start@1 and additive read-only @2;
B2+B3 mount genuine @2 admission and initiator-owned control/wait capabilities.

Database retains ordinary callback authentication, cancellation/recovery, exact
replay and v2 attempt/omission behavior. Its single attached continuation seam
receives the actual INTEGER result after result/attempt insertion, before native
COMMIT. Result, S4a effects and S5 consumption roll back together on refusal or
error; absence of the seam refuses wait-set callbacks. Exact replay invokes no
effects. Only completed start/control/wait decisions require workflow consumption.
An unhandled currently Held notice in the effective consume list refuses the
whole callback with `workflow_seq_initiator_consume_unhandled_hold` (HTTP 409),
including rolling back a tentatively admitted start batch. The original active
SID and pending notice survive; that same still-live SID can correct its decision
to control the notice's run or explicitly retain the notice. No automatic
resubmission or wake-emission change follows. Exact historical receipt replay
continues unchanged.
Blocked results (including waits on the initiator's own jobs), failed results and
ordinary decisions pass through to unchanged native handling without acknowledging
pending events. Their original native causes remain intact. Ordinary final done
still rechecks dependencies inside that same writer.

An initiator can wait on a persistent job it submitted before adoption.
New job submissions still fail with `workflow_document_only`. A blocked
callback neither consumes a notice nor advances the delivery cursor.
A pending notice cannot release a job wait. The terminal hook, immediate
check after parking and durable waiter scan all require terminal jobs
owned by the same task and agent. They coalesce wake requests through the
generation-aware queue. The ordinary writer repeats the ownership check.

Installed Pause records the ordinary writer's resume audit ID in the same
transaction as the new session and its addressed page. If admission fails,
the old wait and page survive. Only the winning session gets that resume
header. A plural Start records its own receipt and can leave the previous
resume as the latest ordinary audit. A later notice-only session receives
the notice without the earlier job outcomes.

After other dependencies drain, a pending **Shutdown unconfirmed** notice
blocks done even beyond the current page. HTTP 409
`workflow_seq_workflow_shutdown_pending` rolls back the result and leaves the
SID and page intact. Handle delivered notices with `workflow_wait`. Only with
an empty page and a genuine pending shutdown failure can the same SID park
without another dependency by explicitly supplying both `run_ids=[]` and
`consume_notifications=[]`. The empty receipt consumes nothing. Original
release and fresh admission still precede delivery. Final-turn readiness
from an earlier receipt alone never qualifies. The pending reader checks a
matching inbox key against its event, visit, definition and source membership
on the dependency budget. Compatibility keeps complete source validation.

An ordinary delegate,
fanout/parallel or then-chain dispatch while a retained native join is unfinished
refuses with `workflow_seq_workflow_dispatch_join_outstanding` before COMMIT:
the result and all effects roll back, the join bytes remain unchanged and no
event is acknowledged. Ordinary dispatch without an unfinished join is unchanged.
Workflow callbacks never mark the task completed. Shared terminal readers exclude
start/control/wait even after drain, using the ordinary consumer's parser for
structured decisions and legacy JSON in `output_summary` when `decision_json`
is absent; owned live work or unavailable evidence
prevents early parent release. Ordinary final-done status lag remains THR-211.


PR2 pending shape includes `workflow_seq_live_children`, the partial native
`tasks(parent_task_id,created_at)` index excluding all four terminal states.
Only fresh initialization creates this index. Startup never adds it to an
existing org. Exact complete, selected and retained
layout readers include its DDL; missing/changed/extra shapes refuse. Native
canonical reference projections include its required columns without changing
org task columns. `--pr2-layout=live-index` checks actual query plans/costs and
classic generic reopen. There is no supported intermediate
pending shape that omits this index.


PR2 flat source questions (D14–D17) apply only after exact pending-layout
recognition and the unchanged engine-1/retained discriminator. Source identity
uses fixed native columns. Unfinished runs use fixed-column headers and
membership by key, without replaying events or acquiring Start/snapshot payloads; any explicitly named control/wait run is matched by key,
including finished members, with the existing answer. D35 keeps `has_unfinished`
as a separate EXISTS on the unfinished-source partial index. Done, wait and native
parent barriers use that fact even when the displayed headers are empty; page
emptiness cannot authorize completion. Pending keys and the
current immutable delivered page retain their order, 32-row page size and
cursor. Each page notification is checked against its inbox and consumption
rows and memberships; damage refuses, never means no outstanding work. The
current-result receipt retains its exact page/consumed-set proof.
A saved report must match the stored result and the current manager and session.
The pending-layout reader verifies the full delivered page and the exact receipt
even while other work is outstanding. Within that same dependency read it
matches the ordered delivery scope for the receipt check and reconciles consumed
keys in both directions without reconstructing the same message again.
Before publishing the saved result, a fresh read binds its decision and receipt
to the current manager session and checks the recorded effects against that
action. The existing locked take rechecks the offered handoff and manager
session before releasing any original cancellation controls.

Clause(c), explicitly changed text: consumed finished source runs are no longer
replayed or listed by readiness, prompt, done/control/wait. They belong to the
audit. The prompt still names every run whose notification it delivers, even
if that run has finished. D35 adds at most one page of 32 unfinished-run headers
in immutable insertion order (source partial-index rowid order), with a 33rd-key
lookahead. Background members carry headers; delivered members retain counters,
limits and advisory controls on independent finite read ledgers sharing the
original prompt deadline. Delivery/consumption order, cursor and redelivery are
unchanged. A truthful `more unfinished runs exist` marker supplies an own-source
continuation when a 33rd header exists. Every explicitly addressed run is
authenticated by key even outside the displayed page. Historical source
session receipts outside the addressed page/result are no longer a source
question's veto (clause(b)); current-page/current-result custody remains strict.
On the eligible pending layout, standalone ordinary readiness reads validate
the current source and pending complement without reconstructing a handled
notification. This includes passive-owner evaluation, ordinary eligibility,
ordinary child discovery and prompt preview. The preview keeps the stored
cursor and omits handled messages before rendering or loading run details.
Reads nested in an existing database lock scope retain
full page validation. At the first selected key, the ordinary reader binds the
completed result and command to the receipt's exact ordered selection and checks
delivered membership. Earlier unselected messages still undergo full validation
first. The reader independently reconciles spends in both directions. A missing
spend on a bound key fails that proof or the pending check without triggering
body reconstruction. Receipt result IDs must be positive JSON integers.
With an unfinished run or ordinary dependency, that binding check grants no final
continuation. Strict saved-report observations still validate the entire
delivered page. Classic, engine-1 and retained paths keep complete source
validation.

On classic storage, the fresh post-insert Start writer validates the complete
graph before using stock native recognition when a different Start result on the
same source still has a live run. This consumes the original writer allowance
before the resulting cancellation reserve. Exact replay and earlier
prospective validation keep their original paths. Finished runs can still owe
unspent notices.

#### Offline diagnosis for a named source

Use the audit on a complete, quiescent private copy, including any required WAL.
From the source checkout with its locked Python environment, run
`python -m scripts.audit_sequential_task --database COPY --org ORG --task TASK --capture CAPTURE --witness MANIFEST`.
Supply `--session SID` for a strict diagnosis of one session on the eligible
pending layout. The read uses one connection and a read transaction with
foreign keys and query-only mode. The five-second deadline covers witness
loading, the read, rollback and close.

The manifest is a JSON object of at most 1 MiB containing `org`, `task`,
`capture`, `coverage` and `sessions`. Verify the capture provenance
independently before running the audit. Use `coverage: "complete"` for the
task's full admission and delivery history, or `"selected"` with just the
requested session. List at most 256 sessions in increasing admission count.
Each entry records `actor`, `sid`, `count`, `result`, `status`, `action`,
`receipt_required` and the ordered `page` of up to 32 delivered IDs. Capture
the result identity and command from independent completion evidence, and
the page from independent delivery evidence. Include empty pages and sessions
with a proven absent result, using null result, status and action. A witness
can also pin `command_digest` to the SHA-256 of stored decision text as UTF-8.
Surviving receipts alone cannot establish complete coverage.

A clean task audit requires full task history replay and an independent
comparison of results, deliveries, receipt obligations and effects on the same
snapshot. Each delivery binds the witnessed actor to the addressed wait set's
source principal, even when that session produced no result. This check applies
only to actual deliveries and leaves earlier pre-adoption sessions distinct.
Comparison begins after successful replay and uses the audit ledger
after witness loading and cleanup reservation, including the original receipt
membership probes. A multi-run selection may retain the column metadata
it pays for within that selection. It still reads each run and membership.
C keeps its progress handler and aggregate row ceiling
throughout comparison. The row gate and available audit bytes apply before
each gated fetch. A selected diagnosis keeps its separate membership allowance
and checks only its stated session. Foreign reverse relations
outside the named task are outside the claim. Historical damage to handled
messages can remain undetected until a strict read reaches it. The command
reports clean (0), reached integrity failure (1), incomplete (2), or
unavailable (3). It reports no stored payloads and makes no repairs.

`workflow_seq_source_session_results` on native
`task_results(task_id,agent,session_id)` preserves the exact current-session
result predicate at flat cost. Fresh initialization creates this index
alongside the live-child index. Startup never adds it to existing orgs.
No columns or keys change, and there is no intermediate layout.
Cancellation-tail discovery uses unfinished-run keys, the
terminal-source outer fence uses unfinished runs and live native carriers,
and the native cancellation source-status proof projects only its used cell.
The pending-only `workflow_seq_runs_last_event(last_event_id)` index also bounds
SQLite's deferred run-to-event lookup when an event is inserted. The
`workflow_seq_visits_predecessor(predecessor_event_id)` index bounds its visit-to-event
lookup under the admission writer's deferred-foreign-key mode. Both change no
foreign-key, row, or history check and follow the same fresh initialization rule.
The pending-only `workflow_seq_headroom_runs(engine_version)` partial index
for Running and Held rows supports the headroom reader's actual rowid keyset
order, including the empty terminal page after the last unfinished run. Finished
history is excluded by the index. The index and selected-row checks remain;
eligible writers never acquire org H. Pending compatibility mode sums reservations. It follows the same installation rule.
Task-leading indexes on controls, outbox, evidence, outputs and consumption
receipts also bound SQLite's implicit reverse foreign-key checks when admission
inserts a native task with deferred foreign keys. They preserve every foreign
key and row check and are installed only at fresh initialization.
Native decision claims still compare all existing claim fields; legacy @1
fingerprint/ownership checks retain the brief/note values they actually use.

D17 clause(c): damaged unfinished-run events no longer veto readiness, prompt,
done, control/wait observation or original source-outer publication. The run's
own next write still replays it and refuses; the control writer replays once
before commit and rolls the entire transaction back on refusal. Source identity,
wait set, membership and page custody still refuse damage. D35 bounds the
background prompt list to one page, plus every delivered member, including
Finished members. A page is never a completion certificate. Lifetime integrity belongs to the
PR3 audit. Delivery/consumption/receipt already validate exact page keys;
source-outer publication now validates only its original proof and membership.


### PR2 per-run history allowance

`history_allowance_exhausted` means the next step would leave too little room
to hold and cancel this run safely. The run keeps its original result. The
initiator can leave it Held, cancel with a reason of 512 characters or fewer,
or try shorter retry/rebrief text. A longer cancel reason may be refused whole;
all proofs survive, and a shorter reason can be sent in a new session.

Only new-layout engine-2 run-owned growth checks its authenticated cancellation
read set against a fresh finite meter. Start checks each run separately and
refuses a failing batch whole. Acceptance tries the exact proposed transition
under a savepoint; only `history_allowance_exhausted` rolls it back and writes
one Held event and source wake instead. Abandoned outputs, counters, tasks,
outbox rows and journal copies do not survive. Other refusals keep their
existing rollback and cause. Held retry/rebrief/reassign refuse whole with
that cause and may succeed with shorter text; the run is not finished.

Running growth checks the already-staged own read charge plus still-pending
native callback/original-proof growth, one hold and one covered cancel, against
a fresh capacity. A hold with settled originals has no pending proof charge and
leaves cancel room. Bytes already read are not reserved again. The per-run check
decides before the unchanged raw org reservation where both would refuse.
Proof ingress and cancel never check the allowance. Source delivery,
consumption and receipts are outside it. Shared root-journal charges are excluded
from all four own-history counters, with their existing refusal behavior kept.
The cancellation constants are unchanged. D33 uses each eligible run’s fresh
OWN meter. Classic uses the largest individual reserve. Pending compatibility
mode retains the org-wide sum.

The unchanged cancel room is 16 MiB + 128 identity copies, 4097 work (including
the reservation step), 32 rows and 65536 SQL steps. Separate hold room is
52 × 48 KiB event + 64 × 16 KiB inbox + 48 × 16 KiB closure + 64 KiB containers
+ 128 identity copies; 4096 work, 32 rows, 65536 SQL steps. It is never added
to the org-wide sum. The event term covers three acquisition/materialization
copies, two 24-copy decode passes (replay and wake derivation), and one canonical
reconstruction copy. The narrower native 16 MiB/32768-work ledger estimates
room for a 128-character key and 512-character cancel reason using
a bare command with the full traversal and adding still-future native
rows. Each new row adds acquisition, metadata and page traversal steps.
An already-arrived callback is not reserved again. The calculation allows
six JSON bytes per reason character. It omits the assessment, delivered IDs
and extra surrogate-pair escapes in a native decision. All existing constants,
parser and run limits stay unchanged.

Pending proof room is derived before a growth write leaves a queued or running
visit outstanding. The pinned 1 MiB document maximum bounds every generic output
contract: base64 plus 16 KiB metadata is at most 1,414,488 carrier bytes, charged
eight times by the callback reader. Terminal proof uses 77 copies of its 16 KiB
maximum (three selected-row copies, two acquisition/24-copy decode passes, and
one 24-copy native-metadata decode); outer uses 52 (3 + 1 + 24 + 24). Fixed
receipt/scalar overhead adds 16 KiB, row/containers 64 KiB, and native identity
checks 128 copies, including a future unbound SID at its original 16 KiB maximum.
Once terminal is present, only its newly enabled 25-copy closed-visit pass and
the missing outer proof remain. With both originals present, or a pristine Held
visit that will not launch, pending proof room is zero. Fixed-shape ingress adds
4096 work, 16 row acquisitions and 65536 SQL steps per outstanding visit; the
document is not parsed and a generic callback has no decision metadata. None of
these arithmetic terms changes a meter, the hold/cancel room or org H. The check
uses this run's authenticated read set and never pre-reads a future callback.

On the new layout, selected-layout validation builds its code-owned in-memory
reference under a separate ordinary finite meter with the caller's deadline.
Actual org schema, exact comparison and native contract remain caller-charged;
comparison runs every call, with no cache. This provides about 5 MB more usable
caller room. Old-layout selected validation keeps its original charging exactly.


PR2 checks a queued visit's own allowance before rendering, choosing a SID or
creating TaskInvocation. Arithmetic exhaustion writes one Held event with
`history_allowance_exhausted`, closure `{kind: pristine, result_id: null}` and
its initiator notification in the same transaction. It authenticates unbound
native task state, no callback/failure disposition and no journal entry for the
visit along its native ancestry; no preparation or refusal receipt is invented.
A prepared or commit-entered original remains outstanding under its existing
owner. The three-genuine-receipt rendering hold is unchanged. Saved pristine
holds replay through the same native-absence check and can cancel immediately.
API/OpenAPI GenericHoldView, CLI's machine cause, Web type and bilingual banner
all carry the same cause.

### Own-current-source header continuation (D35)

The Founder-only D34 task-linked route cannot be read with an agent SID. The
separate `GET /workflows/sequential/source-runs?session_id=SID[&cursor=CURSOR]`
therefore uses exactly start-context/v2's own current ordinary executable
team-manager SID/CLI audience, binding lease, native ancestry/Pause checks and
current authority revalidation, including a final recheck. Bearer, browser,
foreign, ended and recovery sessions have no audience. It performs no writes.
The Mac remote-surface allow-list denies this GET in both prefixed and
unprefixed forms, following the shared excluded-route classification.
`StartContextV2` and its strict composer parser are unchanged.

`happyranch workflows sequential source-runs --org ORG --session-id SID --json`
reads page 1; pass the returned `--cursor CURSOR` for the next page. The closed
`workflow-sequential-source-runs@2` response contains org/source identity,
`has_unfinished`, at most 32 headers and nullable `next_cursor`. The opaque
canonical base64url cursor is version 1, kind `source`, bound to org and source,
with a positive insertion-rowid continuation. It is only a selector, never
authority. Each page is a fresh snapshot; refresh starts from page 1. An empty
last page can still have `has_unfinished=true`, so done remains blocked.
Compatibility selects its original complete source validation before slicing
headers; it retains its old history cost and prompt behavior.

### Candidate-first publication (D35)

Eligible @2 rediscovery selects at most32 unfinished run candidates through the
existing unfinished engine/rowid partial index, with a33rd-key lookahead, before reading each candidate's org, bounded identity,
active visit and native task. Held/executing candidates still advance the run
cursor when no visit can be published. End-of-page wraps to the first key;
restart starts there too. One candidate refusal is logged and does not stop
other candidates or source wakes. The original `notify_queued` exact admission
recheck remains the only enqueue gate: a changed task, run fence or source proof
cannot gain authority from stale discovery. Compatibility keeps the original
outbox discovery. Cursors are in-memory progress, never durable authority;
fairness assumes periodic cycles eventually run between restarts. Each selected
candidate has its own finite inspection ledger; the discovery page is finite.
The publication cursor uses native insertion rowids on the existing
`workflow_seq_headroom_runs(engine_version)` unfinished partial index. It does
not read a candidate's potentially damaged ID just to advance progress. Each
candidate then authenticates its own org and bounded ID independently. Keep this
index when session6 removes the org-wide headroom reader; no schema/index or
reservation constant changes here.

### Paged cancellation tail and isolated retained returns (D39)

Eligible cancellation-tail discovery reads one32-member unfinished-source
candidate page (33rd lookahead) before testing cancelling state. Its in-memory
insertion-rowid cursor advances past non-candidates and wraps; restart starts
again. Only sources with a partial page retain a cursor. Each finish still owns
its original writer transaction and independent finite ledgers/deadline after
its locks are held. A later refusal rolls back only that finish; earlier committed
finishes and the refused run's original fence/proofs remain. There is no new
stamp, owner capture, proof writer or custody release. A single requested subtree
still selects all tasks required by Rule1 and may refuse whole; finished members
that belong to that selection are not discarded to reduce discovery work.

Pure eligible @2 has no retained returned-run obligations (its returns wake via
the inbox), so a positive exact-layout/operational qualification returns the same
empty retained selection without an all-org history replay. Compatibility keeps
its original complete retained discovery and every selected-return validation.
The recovery coordinator isolates each notify_returned failure, logs its finite
identity/type and proceeds to later returns. The leaf still raises its refusal;
no acknowledgement or workflow DML is added. The retained thread tail still
walks up to200 retry links and all system messages in its original thread: that
cost is unbounded in thread lifetime and can refuse on its existing finite
allowance. It is compatibility debt, not a new flat-cost claim.
## Current engine-2 visit job ownership

`sequential_jobs.py` owns current @2 job admission pins, native wait receipts,
segment lineage, same-visit continuation and original job/native drain joins.
Ordinary legacy jobs retain their existing path; retained engine-1/@1,
structural owners, recovery sessions, ended/replaced SIDs, reported or
prepared-only invocations, terminal/deselected/Held/cancelling visits and corrupt
bindings do not gain allocation authority. Existing task/session/purpose,
payload/content, cwd/interpreter/runtime and ownership/limit ordering remains.
Allocation rechecks the actual admitted live owner under the binding/root writer.
An already admitted pending job uses its original digest/audit/journal and visit
pins for delivery, independently of whether its original SID is still active.
Missing original proof defers with job_owner_unavailable; Pause remains enforced.

A blocked native wait stores one real task_results row for its current SID plus
an immutable accepted payload digest. It is never a callback@2, workflow output,
accepted result, node event, decision or business transition. Lists are bounded
to 64 IDs, 128 characters per ID and 8192 UTF-8 serialized bytes. HTTP refuses
forbidden decision/verdict/local_ci/manager_self_evaluation presence, including
null; the existing CLI drops the first three null keys, equivalent to omission,
and retains manager_self_evaluation null for route refusal. Exact old-SID wait
replay is read-only; changed bytes and old-SID final results refuse.

Each worker invocation with a delivered Usage object is measured separately
under its own runtime session ID. Two waits and a final return can therefore
produce three task Usage rows for one visit. Wait replay, closure, rediscovery
and settlement do not add measurements. A Usage row cannot authorize a resume.

Only original successful containment, tracker clear, native journal close and
reservation release produce workflow-sequential-job-wait-closed@1. The native
row parks in_progress(blocked_on_job); visit/run remain running/executing.
Bounded indexed lineage authenticates every real segment and permits at most
one final non-wait result. No arbitrary wait-list-shaped row is ignored, no
lifetime wait cap is added, and existing read/deadline budgets remain effective.
Inside a full history snapshot, wait-only discovery pages native results in
ascending ID order, up to 32 at a time. On the first wait it scans the exact
task's audits once for this visit. It charges the lookup to the same ledger
and keeps only candidate IDs or duplicate markers for actual waits. Invalid
JSON participates in every lookup for its action on that task. The lookup
ends with this discovery call.

Each result must pass native identity and prior-session checks before acceptance.
The reader checks acceptance and count, then closure, then resume, then their
linkage. It reports ambiguity only when it reaches that result and action.
Each unique candidate is read by its original audit ID with the same task,
action, result match, payload bounds, principal and canonical byte checks.
Authentic closed waits can resume after restart without reconstructing the old
invocation. Unclosed or unknown prefixes cannot resume.

Sequential notify owns the sole TaskQueue reservation for terminal, immediate,
startup, periodic and PR2013 independent waiter hints. Queue admission and native
claim recheck original wait closure, job terminal status, pins and current
eligibility. One transaction consumes the wait, increments the native invocation
counter and rotates both native/visit SIDs. Business visit/event/recovery limits
and selected inputs remain unchanged. Renderer refusal is preparation-free and
capped at three per wait; original safe P0/P1 failures close that attempt and
business-Hold without consume. Post-consume or uncertain preparation retains its
actual owner and sticky UNKNOWN. A job outcome never supplies node success.

Running cancellation joins original native closure and actual owned job drain;
no saved PID or row-only backstop supplies proof. Held-run cancellation retains
its existing immediate finish. Job completion after Held, cancellation or any
terminal visit is a quiet no-op wake: no new SID, ordinary decision, node result,
visit/run settlement or workflow error escalation. The job itself settles
normally. PR2013 retains its death proof, running-only CAS and independent waiter
rediscovery; other producer/root uncertainty is preserved.
Linux jobs with a healthy user-scope backend include setsid/daemonize descendants
in fresh cgroup closure proof; unit/cgroup errors never close a fence fd or
Pause entry. macOS and unavailable Linux backends retain THR-359 OPTION A,
with visible Linux fallback. The scope survives daemon loss independently;
retained death proof also requires scope emptiness. See [job scopes](jobs-and-cleanup.md#linux-job-scopes-thr-307-seq513).
