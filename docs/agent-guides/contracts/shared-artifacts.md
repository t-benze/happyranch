# Shared Artifacts contract and transition interfaces

Normative policy: [Founder-approved retention design](../../specs/2026-11-23-shared-artifacts-retention.md)
(THR-392 seq13/14). Slices A/B/D are source delivery only. They do not establish
live rollout, notices, legacy classification, or destructive activation.

Files must be needed after their originating task and require downloadable-file
delivery. Routine screenshots/logs and task verification stay in task output;
durable text knowledge belongs in KB. Retention is bounded, with no permanent
exemption: 90 elapsed UTC days by default; design/reference sources up to 180 days
with a named owner and nonblank reason. Explicit renew/restore requires continuing
use and a new bounded expiry from the action. Downloads never renew.

New agent/CLI puts require permanent owning agent ID, exactly one same-org task or
thread, nonblank purpose and `default`/`reference` retention. Optional UTC expiry
can shorten the grant; reference requires reason. Metadata errors precede durable
bytes/rows. Org bearer authority stays unchanged; the agent string is attribution,
not identity proof. Renew/restore use existing org-bearer access, recording actor.

The sole metadata-free browser compatibility request is founder-bearer upload
with `agent=founder` and no supplied attribution fields. It creates a provisional
`pending-attribution` generation, human owner `founder`, accountable
`engineering_manager`, with no guessed origin/purpose. At upload +24 hours the
service fixes expiry to upload +90 days and records a pending manager-routing
receipt, even after downtime. First available attachment binds the real THR ID,
`thread attachment` purpose, responsible manager and bind +90-day grant in the
message transaction. Repeated links do not grant another clock. An expired
provisional cannot silently bind/restore. When the browser attaches to an
existing thread it instead sends explicit `thread_id`, purpose `thread attachment`
and `retention=default`; only pre-ID compose stays provisional.

CLI shared compose sends files with its existing multipart compose endpoint plus
`shared_uploads=true`. The server allocates the real thread ID and derives full
human/agent metadata inside the composite transaction. No draft ID or preliminary
public empty thread is used. Private thread-scoped attachment storage remains
separate. New shared links pin generation; historical links without pins resolve
the current name. History keeps unavailable attachments and explanatory metadata.

Composite shared and private uploads persist a custody intent before the thread
transaction can publish bytes. The same Database RLock spans that intent COMMIT,
the thread transaction and compensation. A rollback restores the prior durable
intent; compensation deletes only a captured, still-matching request identity.
Post-publication stat/identity failure, replacement bytes or failed cleanup retain
an unfinished intent, even when no generation/thread row committed. Shared GET
returns `503 artifact_operation_pending` before any legacy discovery; quota scans
count the held physical bytes without adopting them. Private receipts retain the
thread/attachment IDs in this journal and never enter shared quota as private
bytes. These intents require exclusive recovery; the ordinary put reconciler
cannot finalize a rolled-back compose. A successful thread COMMIT commits the
shared generation/operation and removes private custody receipts.

API and CLI lists retain healthy files and show metadata-free public names under
nonterminal compose custody as held entries: `state=publication_pending`,
`hold_reason=artifact_operation_pending`, `operation_id`, and
`reason=compose_compensation_unproven`, with null generation and expiry. This
explains the hold without assigning legacy grace or releasing custody, before
and after activation. `available_only=true` excludes these held entries. Direct
GET still returns503 `artifact_operation_pending`; activation and subsequent
list discovery create no generation or legacy deadline for them.

## Storage and quota

`ArtifactStore` stays policy-free. `SharedArtifactService` owns org metadata,
admission, journal, identity checks and explicit grants. Additive tables are
installed by `SchemaMixin`; existing layouts are validated before use. Existing
blobs become `legacy_unclassified` with null expiry before activation; after
activation discovery assigns fixed +180-day grace, never an mtime-based expiry. Old
writers remain incompatible with enforced policy; changed/missing known bytes
hold reconciliation/admission and stay explainable. No directory relocation or
live migration is included.

Quota is exactly **5,000,000,000 bytes**, alert threshold **4,000,000,000**.
Active, recoverable, protected, provisional, legacy and uncertain physical bytes
plus unmaterialized reservations count once. Full incoming replacement size is
reserved while old bytes still exist. Exact-limit admission is allowed; +1 is
`413 artifact_quota_exceeded` with used/reserved/requested/quota and guidance.
GET/list and already-counted restore/renew continue at quota. A complete bounded
no-follow size/hash scan precedes admission (100,000 entries /60 seconds); an
incomplete or unsafe inventory returns `503 artifact_usage_unavailable`, never a
quota discount. Unknown in-flight identity remains counted and held.

Ordinary put journals/reserves, creates private same-filesystem staging, records
its identity, prepares, atomically publishes and then finalizes metadata and
`artifact_put`. A publication is unavailable until final COMMIT. Final audit or
COMMIT failure retains the prepared intent; exact inode/hash recovery finalizes
once. Request-owned staging compensation checks recorded identity; it never
unlinks an uncertain public file. Retry uses the same UUID operation ID and
original generation; divergent input is refused. Exact active replacement keeps
old generation metadata with reason `replaced`, without a prior-byte recovery
promise. Legacy and unavailable names cannot be reused. Case-alias validation is
unchanged.

**Reference seam:** B installs `db._shared_artifact_reference_checker(conn,row)`
returning `absent`, `live` or an indeterminate result, and
`db._shared_artifact_effective_mode(conn)`. A never infers a negative proof from an
absent scanner. Overwrite is held with `503 artifact_reference_check_unavailable`
until the complete checker is installed; `live` refuses with
`409 artifact_live_dependency`. This source-only seam must be integrated and
verified by B before replacement rollout. The same writer fence spans the final
proof, byte publication and metadata commit.

## Canonical custom-skill source exception

The existing canonical writer preserves **version INSERT in caller BEGIN
IMMEDIATE → admission rows → blob write → caller COMMIT**, with caller-owned
compensation armed through COMMIT. `admit_in_caller_transaction` takes that same
Database connection and never opens/commits a transaction. Quota refusal precedes
blob write and rolls back with the version. Custom-skill caller transactions
hold the same Database RLock from BEGIN through their COMMIT/rollback, so artifact
readers/writers wait instead of joining or rejecting another caller's transaction.
Lock order is existing session lease (agent only), completed native writer
admission, existing canonical publication barrier where applicable, then Database
RLock. The short native move gate is released before that RLock interval; no move
gate or await is acquired within it. Generic store operations never
locate an ambient org/DB.

Metadata is server-derived: human actor → human Founder and accountable
`engineering_manager`; agent actor → its permanent ID. Provided task ID remains
origin. **The single named origin-XOR exception** is a canonical custom-skill
source without any task/thread origin: it is explicitly `system-derived`, with
purpose naming the skill slug and version ID. It receives default bounded expiry
and a verified-live source dependency marker. B must independently verify every
non-retired version and surviving materialization/recovery reader; this marker
is not a permanent retention class or sufficient source-deletion proof.
A process crash before the caller COMMIT retains the existing two-store
uncertainty; uncommitted SQL cannot survive it. Discovered unjournaled residue is
legacy/held. THR-417 discovery grace can assign expiry after activation;
reference uncertainty still holds expiry and deletion.

## Automatic cleanup (THR-417 seq13–17 amendment)

`shared_artifacts.automatic_cleanup` is the sole org control: a strict boolean,
default **true** when absent for new and existing orgs. The retired
`shared_artifacts.cleanup_mode` key is accepted and ignored. Settings writes and
hand edits take effect on the next evaluation without restart. The old manual
activation CLI/route is removed. The existing org-bearer boundary is unchanged.

First effective ON atomically records immutable activation actor/time/count/bytes
and converts unclassified legacy generations to active, unowned `legacy_grace`:
one fixed expiry at first ON +180 elapsed days. Old mtimes do not shorten it.
View/download/restart and toggles before expiry never reset it. Discovery after
activation gets discovery +180 days. New uploads retain90 days. First default
ON audits actor `system`, source `default_on`; explicit settings ON uses the
settings actor. A first explicit OFF defers activation entirely.

ON initially runs preview. Automatic one-time safety acceptance requires seven
elapsed days from first ON, at least seven complete preview receipts at/after
first ON on seven distinct daily windows/days, latest finished receipt complete
within48h, and no receipt in that interval with incomplete reference scope.
Other incomplete receipts are counted/reported. Invalid evidence or inspection
budget exhaustion refuses acceptance. Exact Q3 reader-exclusion holds count as
complete but remain protected. The system latches source verification and preview
acceptance once, with the cited evidence in an audit row. Later toggles never
restart this wait. All three enforce entry points retain `rollout_refusal` and
fresh per-file negative reference proof; no operator acceptance remains.

OFF means effective `off`: no automatic expiry, recovery transition or unlink.
Quota, download, explicit renewal and restore continue. Recoverable files whose
old deadline passed can still be explicitly restored while OFF if their exact
bytes survive. Notices say automatic cleanup is off instead of promising deletion
on a date. Persisted grant dates stay visible as metadata. Each destructive action
rechecks the effective toggle under the writer fence, including immediately before
unlink. Existing uncertain delete intents retain custody.

OFF→ON rebases overdue active/provisional expiries to re-enable +7 days and
recoverable purge eligibility earlier than re-enable +7 days to that time. Active
files then receive their normal full seven-day recovery from actual expiry.
Provisional browser uploads with no stored expiry use upload +90 days to detect
overdue status; the atomic rebase counts them too. Later timeout materialization
preserves the granted resume deadline instead of replacing it with upload +90 days.
The transition and rebase are one database transaction, audited with counts.
Matching-byte issued delete intents invalidated by rebase are aborted; uncertain
intents remain held. The original immutable activation time is retained; this
explicit resume rule can extend an overdue generation's stored deadline.

API/CLI changes audit `config:shared_artifacts`, actor, old/new Boolean values,
source `settings` and rebase counts. The next evaluator detects hand edits and
audits source `config_file`, actor `system`. API/CLI writes persist in the org database alongside the lifecycle transition
and audit, atomically. They do not rewrite YAML. An observed file-value marker
allows a later hand edit (including adding/removing the key) to replace the
saved preference on the next evaluation; unrelated file edits do not reset it.
An unchanged file never overwrites an API/CLI preference on restart.
New additive cleanup-state storage leaves every existing exact-checked table
layout intact; previous installers only inspect their known table dictionary.

`GET /settings` and `PUT /settings/org` expose `org.shared_artifacts`:

```json
{
  "automatic_cleanup": true,
  "effective_status": "on_waiting_for_safety_checks",
  "visibility": {"available": true, "reason": null},
  "safety_checks": {
    "complete_preview_windows": 0,
    "required_preview_windows": 7,
    "refusal_reason": "preview_seven_days_required"
  },
  "first_effective_on_at": "2026-12-11T09:00:00+00:00",
  "legacy_file_count": 7523,
  "legacy_bytes": 123456,
  "legacy_deadline": "2027-06-09T09:00:00+00:00",
  "legacy_deadline_projected": false,
  "earliest_possible_permanent_deletion_at": "2027-06-16T09:00:00+00:00"
}
```

Effective status is exactly `off`, `on_waiting_for_safety_checks` or `active`.
Dates are UTC ISO instants. Before first ON the time is null and legacy deadline
is projected as now +180 days. Legacy count/bytes cover unclassified and remaining
legacy-grace generations. Earliest permanent deletion is a lower bound across
current generations and safety/recovery waits, not a deletion promise: references,
notices, additional incomplete windows and scheduler timing can delay it. It is
null while OFF or when no current generation can be deleted. The original legacy
policy deadline remains first ON +180 days even when resume extends a generation.

Artifact store initialization or inventory/visibility failure does not fail general Settings GET or any
Settings PUT response, including OFF and unrelated settings. `visibility.available`
is false with a machine-readable `reason` (for example `known_bytes_changed`,
`known_bytes_missing`, `symlink`, `scan_incomplete`, `artifact_store_unavailable`, or
`artifact_cleanup_visibility_incomplete`). `legacy_file_count`, `legacy_bytes`,
`safety_checks.complete_preview_windows` and the earliest deletion time are null;
null means unavailable, never zero. The saved preference remains visible. OFF
stays `off`; ON is reported `on_waiting_for_safety_checks`, with
`safety_checks.refusal_reason=artifact_visibility_unavailable`. Partial inventory
observations roll back. A first-ON preference can be saved while inventory is
unavailable, but activation and its safety clock wait for a complete scan.
Existing activation and acceptance records remain unchanged. Cleanup retains its
complete inventory, fresh reference and identity guards; visibility failure grants
no destructive authority.

Malformed YAML is normalized to `OrgConfigError`; mode evaluation holds preview
with `configuration_unavailable`. Artifact GET/list/downloads remain available;
projections do not treat invalid configuration as an OFF grant for restoration.
The artifact Settings block reports visibility unavailable with the same reason.
Settings GET still returns 200 and shows a saved SQLite preference: saved OFF
reports `automatic_cleanup=false` and `effective_status=off`. Without a saved
preference it retains default ON with conservative holds. OFF PUT returns 200,
saves the preference and actor/source/old/new audit atomically, and is idempotent
when repeated. It does not activate cleanup or accept safety checks. A
`session_timeout_seconds`-only update also returns 200 and persists in the
DB without rewriting the malformed YAML. Other sections retain their validation.
ON PUT refuses with 422 while configuration is unavailable; preflight precedes
all settings writes, so a combined ON/timeout patch has no partial commit.
Saved OFF is a Settings projection, not restoration authority under invalid
configuration; artifact operations keep their existing conservative holds.

Write `{"shared_artifacts":{"automatic_cleanup":false}}` to `PUT /settings/org`.
The org CLI has no prior generic settings wrapper; `happyranch orgs config ORG`
reads this API and `--automatic-cleanup on|off` writes the same Boolean. It adds no
second operator control. Web Settings → Organization → Storage has one
"Shared Artifacts automatic cleanup" toggle that saves through the normal
Settings save. A save sends only the sections the user changed, so a
toggle-only save is exactly `{"shared_artifacts":{"automatic_cleanup":false}}`
and turning OFF still works under `configuration_unavailable`; a 422 refusal
shows the server message. Any cleanup write (success, failure or a resolved
unknown outcome) refreshes the org's thread attachment lifecycle reads.
It shows the saved effective status, the refusal
reason for visibility/configuration holds, legacy file count and size, legacy
deadline (marked projected), earliest possible permanent deletion and first-ON
time in the viewer's locale/timezone; unavailable values render as dashes,
never 0. While OFF, thread attachment notices state that automatic cleanup is
off instead of a deletion date.
Source delivery never authorizes live config changes, activation, deploy or restart.

Files first discovered after activation receive discovery +180 elapsed days,
persisted once by inventory, list, GET or attachment-binding discovery, never
earlier than activation +180 days. View, download and restart do not renew.
New uploads retain their ordinary 90-day default. API lifecycle projections,
CLI list/get and notices expose expiry, the seven-day recovery explanation and
explicit renew/download commands. The local Web UI (THR-417) consumes the same
contract in the thread attachment viewer: list/GET reads show expiry and the
recovery window, and Renew/Restore POSTs are sent only from an explicit user
submit (never on view, download or list). The remote surface still denies
renew and restore unchanged; a remote viewer shows host-only copy instead.
Existing renew authorization and grant bounds apply: renewing legacy grace
converts to default/reference and refuses an expiry earlier than its current
deadline (`artifact_legacy_deadline_shortening_refused`). Early renewal may
therefore need the existing reference grant and reason.

Use `SharedArtifactService` and `SharedArtifactsMixin`, not direct counter owners.
All `*_uncommitted` calls require the same org Database connection inside its
`shared_artifact_transaction()` (BEGIN IMMEDIATE, shared RLock, rollback through
COMMIT). Do not call committing thread append methods within it.

| Interface | Caller contract |
| --- | --- |
| `reconcile_usage_uncommitted(conn)` | Complete bounded inventory, legacy registration and `(physical,reserved)` accounting; post-activation legacy discovery persists a fixed grace deadline. |
| `quota_crossing_uncommitted(conn)` | Durable latch/sequence. B must commit its alert message/receipt/audit in this same transaction, so retries cannot lose or duplicate crossings. |
| `lifecycle_transition_uncommitted(...)` | B supplies exact revision, operation ID, reason, effective mode and same-fence full reference outcome. Timeout, preview, protection, recovery and final deleted metadata only; no byte unlink. |
| `shared_artifact_notice_uncommitted(...)` | One tagless full-JSON system message, receipt and audit; replay returns original sequence. Quota notices delegate to the atomic chunk helper below; the singleton wrapper still returns the first sequence. B supplies verified destination and complete visible payload; no delivery activated here. |
| `shared_artifact_quota_alert_uncommitted(...)` | Caller owns the crossing transaction. All ordered tagless chunks carry crossing_sequence, zero-based chunk_index and chunk_count; one existing receipt key `(empty name, crossing sequence, empty expiry, quota_alert)` stores chunk_count/message_seqs/payloads. Replay returns the stored sequences (old singleton receipts return their original sequence). One config-scoped artifact_quota_alert retains message_seq=first and adds chunk_count/message_seqs. Escaped JSON is at most32KiB per message and at most half the SQLite length limit; no schema change. |
| `prepare_delete_uncommitted(...)` | B persists exact identity/revision/hash intent before its separately fenced unlink; A never unlinks public bytes. |
| `reconcile_operation(operation_id)` | Reconcile only positive exact staging/publication identity. Uncertain or peer bytes stay held; no generic retry/unlink. |

The org-state singleton retains its original layout. Activation is a new table;
previous installers inspect only their named tables and tolerate its presence.
All three enforce entry points use the same `rollout_refusal` predicate:
activation record, source verification, preview acceptance and seven elapsed
preview days; `inventory_review_id` is historical and no longer required.
The automatic toggle is the sole control; acceptance is system-latched. Before
activation legacy null-expiry files remain outside automatic expiry. Expiry starts a
full seven-day recovery at the actual unavailable transition. Preview/off never
start an unavailable interval merely because a date passed. DELETE uses the same effective-mode/reference gates: preview/off returns a
nonmutating preview; gated enforce enters recoverable retirement. Only the
scheduler later unlinks through the durable intent and final writer fence.

GET resolves generation metadata before bytes. Unavailable rows return
`410 artifact_unavailable` with date, owner, reason, recovery/deletion dates and
`can_restore`. Known missing/mismatched bytes use explanatory storage/reconciliation
states, never a bare unknown-file 404. A never auto-renews. The existing browser can continue following unversioned name links; the API also supplies a generation URL for clients that use the pin. CLI get exits nonzero
and preserves its output on refusal. Tombstones remain listed; API supports
`available_only=true`. `artifact:<name>` and `config:shared_artifacts` audit scopes
retain their existing meanings; task/thread provenance lives only in payload.

## Verification

`uv run --frozen python scripts/test_shared_artifacts.py` runs finite private
ASGI/SQLite/filesystem cases without a daemon lifespan, listener, provider or live
org. `--case metadata|provisional|journal|custom|quota|shape` selects a group.
B uses `uv run --frozen python scripts/test_shared_artifacts_b.py --case` with
`all|manual-delete|quota-chunks|references|handoff-paths|history|live-cap|notices|sweep|sweep-q3|sweep-incomplete|sweep-shape` (default all). This is a
standalone slice-owned script (including a7500-file /1.7GB sparse legacy hash/SQL
shape case with ~66k projected rows /19.4MB selected text and conservative
four-times clock pacing) outside the retired Python suite. It adds no CI
gate or E2E trigger. Exact results, limitations and sensitivity evidence belong
to the task/PR. The [TLA+ model](../../specs/formal/shared-artifacts/README.md) is
bounded review evidence, not proof of Python execution or activation.

`--case activation` in Slice A covers default ON, first OFF, automatic acceptance,
fixed deadlines, audit rollback/actors, restart/read behavior, OFF protection,
resume rebase, API shape, CLI toggle and removal of manual activation. Slice B retains the real
expiry, recovery, reference and final-delete cases. These replace the removed
importer script; no retired Python unit suite or Product E2E is run.

## Slice B reference projection (source only)

`shared_artifact_references.reference_outcomes` reads the complete bounded live
projection under the caller's retained writer transaction. It first reads only
task IDs, statuses and parent IDs to select `pending`, `in_progress` and
`escalated` tasks plus their direct children. It then loads only those tasks'
briefs, final summaries and results, following explicit TASK handoffs to existing
same-org tasks up to two hops (`_MAX_HANDOFF_DEPTH = 2`) with a visited set.
Live tasks/direct children are depth 0; breadth-first traversal assigns the
shortest depth. All selected text/payloads through depth 2 are parsed; a further
handoff does not load task/result text unless independently within that set.
Two hops measured approximately 17.6 MB /2.6 s against live read-only data,
near half the unchanged 32 MiB cap; three hops used 21.7 MB /3.4 s. Unbounded
traversal reaches almost the entire history, exhausting budgets and exposing
every proof to unrelated historical malformed text. Valid text mentions of task IDs
absent from that snapshot carry no dependency and are ignored. Unrelated closed
task/result text outside the bounded set never consumes the32MiB
text bound; required live-closure text exceeding that bound still makes the
proof indeterminate. The100,000-row and shared deadline bounds also cover the
task metadata scan; unknown statuses and missing/malformed required handoffs
within the bound, malformed selected text/references/payloads and snapshot changes
remain indeterminate. Open-thread and skill-source projection is unchanged.
Relative and absolute org-qualified task paths compare org identity after the
single percent-decode used by the ASGI path: only a valid decoded slug different
from this org is foreign and excluded. Malformed escapes, invalid UTF-8,
invalid slugs (including decoded slashes or a still-encoded percent after one
decode) retain the handoff, so missing required tasks within depth remain indeterminate.
An existing handoff whose selected row cannot be read also remains indeterminate.
Outcomes are collected
before own audit writes; no snapshot survives COMMIT or lock release. The final
lifecycle/unlink caller must retain that fence through its decision. Structured
shared attachments preserve generation pins. Non-retired B2 versions and every
materialization record hold their source. Retired sources lacking authoritative
in-flight reader exclusion remain indeterminate; retirement does not authorize
deletion. Recovery selects an eligible current version before reading its source,
so the same conservative hold covers a previously selected recovery reader.
An exact `['Q3:reader_exclusion_unavailable']` outcome from a completed
projection is a decided deferral: protected, counted toward quota, audited and
rechecked every sweep. It increments `q3_deferred` in `artifact_sweep_finished`
without marking reference scope incomplete. Other indeterminate reason lists,
including Q3 mixed with another failure, make the sweep incomplete and prevent
automatic safety acceptance. First ON starts the safety clock; the evaluator
latches source verification and preview acceptance from qualifying receipts.

Preview collects every current-inventory outcome once before its own audit and
notice writes, retaining the original `BEGIN IMMEDIATE` and Database RLock
through all 250-row keyset batches. No COMMIT, await or lock release occurs
between projection and preview processing. These observational values authorize
no expiry or deletion. This avoids repeated parsing of the full live projection
(about 2.85–3.29s per proof on 7,523 files; 31 proofs exceed the pass budget).
The single 60s pass budget and 32MiB/100,000-row reference bounds remain.
Enforce/off still obtain a fresh per-batch proof; `finish_delete` always obtains
a fresh final negative after the intent COMMIT under its retained unlink fence.

## Slice B notices (source only)

`SharedArtifactNotices` uses A's atomic notice/quota writers. Receipt-linked
thread IDs are reusable only with open system provenance, matching notice
channel and exact active participants. Founder is visible through the existing
inbox and is never an agent participant. Expiry identity is generation plus
expiry; due time, actual delivery time and lateness are explicit. Human, unknown
and retired owners use recorded accountable agent, origin-team manager, then
engineering_manager; an unavailable route remains pending without false delivery.
Timeout notices use upload +24h and upload +90d expiry even during preview,
without changing lifecycle metadata. A queued timeout receipt survives later binding;
its historical upload-based expiry and the current expiry are both visible. Quota crossings include every file entry
in bounded full-JSON chunks; legacy activation is automatic on first ON.
Post-activation legacy-grace entries provide expiry, recovery and renew/download
guidance; renew/restore commands follow the existing grant contract. All
managers participate in one storage
thread; chunk messages/receipt/audit and latch commit together. Required fields
are in tagless system_payload, which the existing inbox and CLI show in full.
`uv run --frozen python scripts/test_shared_artifacts_b.py --case notices`
checks the real private API inbox and CLI rendering. QA browser rendering remains
independent acceptance; source delivery does not activate live notices.

## Slice B daily lifecycle (source only)

`shared_artifacts_scheduler` runs at04:00 org-local time after30s warm-up, takes
the latest real occurrence (fold0; nonexistent occurrences skipped), and claims
one persisted audit window. It uses250-row keysets and one60s monotonic deadline
passed through inventory, reference, notice and byte-identity work. An incomplete
pass records its cursor; unseen work waits for a later daily window. Only issued
delete intents are reconciled within a serviced window; incomplete destructive
passes are not replayed. Native work retains org lifetime and cancellation
custody through its terminal result before database close.

A's day-one accounting may register previously unseen legacy blobs; preview
never expires or unlinks files. First-ON activation and explicit resume rebases
are separate audited metadata transitions. It
can persist notices, audits, quota latch, inventory observations and a completed
preview start. Before activation, legacy null-expiry files remain unclassified and are never
automatically expired/deleted. After activation, fixed legacy-grace deadlines
enter the same lifecycle as ordinary grants. A live reference holds expiry; removal starts a
full7d recovery at the actual transition. After recovery, A commits intent and
audit before B reacquires a fresh complete reference proof and exact no-follow
identity under one writer fence through unlink, tombstone and audit. Missing
bytes can reconcile only a previously issued intent; changed inode/hash/symlink
bytes remain held. Final failure leaves the durable issued intent explainable.
`reconcile_usage_uncommitted`, `quota_crossing_uncommitted` and
`prepare_delete_uncommitted` accept an optional shared deadline; omitted keeps
their prior behavior. `lifecycle_transition_uncommitted` accepts optional
reclaimed_bytes for B's final deletion audit; omitted keeps its prior payload.

The Boolean defaults ON, initially effective preview until automatic safety
acceptance. Invalid/unreadable configuration holds mutation. OFF stops new
destructive actions while issued effects retain journal custody. No live config
write, deploy or restart is authorized by source delivery.
