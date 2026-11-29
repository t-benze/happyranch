# Sequential workflow storage — operator draft

## S9 reader and compatibility checkpoint

The shared acquisition naming extraction is deferred; the original
`coding_authority_history._Budget` / `_bounded_rows` / `_decoded` remain the
common primitives. Complete and selected sequential reads retain versioned
@1/@2 interpretation and the original legacy history projection. No reader,
schema, table/column meaning, immutable pin, stored row/rowid or original-save
lookup changes in S9. See the [reader map and deferral](../agent-guides/contracts/reusable-workflows.md#s9-final-reader-parity-and-naming-deferral).

Ordinary SQL32M, separate A/B/C2M, original row/byte/traversal allowances, the
five-second read deadline and ten-second all-org startup envelope remain.
Naming deferral provides no budget reset or weaker history/FK/authority check.
The historical S2b automatic schema2 upgrade is retired. Explicit offline
operations below retain their backup, preservation and unchanged-on-failure guards.
Backout disables fresh admission while preserving/draining admitted history;
it cannot authorize an old binary over schema2, automatic restore or downgrade.
This source checkpoint performs no live installation or database mutation.

## Historical backup evidence and retired diagnostics

P07 removes automatic source acquisition and backup creation after P02 disconnects
existing-org upgrades and P03 retires the helper. P09 removes the remaining phase
publisher, directory diagnostics and startup coordinator after their last A4
consumers retire. The former private namespace was
`<daemon_home>/backups/workflow-sequential/<runtime-key>/<org>/<attempt-id>/`.
Existing images, records and original uncertainty remain untouched; source
retirement grants no restore, retry, unlatch, chmod, cleanup or repair authority.
Current readiness observes storage independently of these historical records.

<a id="explicit-schema2-reference-target-s2a"></a>
## Final schema2 reference target (S2a)

P10 retires the standalone offline installer/check command. The distinct
positively fresh POST `/orgs` A2 initializer creates final schema2 storage.
Existing-org startup validates without installing or upgrading. Current setup
requires complete installed storage and never repairs it. No replacement
installation command, downgrade, live install or @2 start is authorized here.

The former CLI could upgrade a validated zero-run, zero-history schema1 layout;
any @1 run/history refused, including finished history. The following preserves
that historical storage contract and attribution, not an operating procedure.

Definitions/settings/original-save operations and evidence keep exact SQL and
typed rows/rowids; only affected empty sequential tables and the ownership
companion are rebuilt in the original owning transaction. New assignments,
held cursors/counters, controls, wait-set membership and inbox/delivery/consumption
references remain inert, with explicit engine versions, indexes and immutable
history. Full FKs and original budgets are unchanged. See the [schema2 contract](../agent-guides/contracts/reusable-workflows.md#s2a-schema2-reference-inert).
The schema1 descriptions below retain their original-target meanings.


<a id="automatic-schema2-target-s2b"></a>
## Historical automatic schema2 target (S2b)

P02 disconnected this automatic path; P09 removes its final provider residue.
The following records its former protocol, not a supported startup operation.

A4 installs schema2 directly when sequential storage is absent, and upgrades
validated schema1 only with zero runs/history. It verifies a new backup before
source writes and preserves definitions/settings/original-save rows and SQL
byte-exactly through S2a's owning transaction. Existing registered schema1
backup/event chains remain untouched; new `workflow-setup-event@2` phases pin
the original attempt ID/final-record digest as `predecessor`. Only one linked
1→2 transition is accepted. A schema1 run/history refuses visibly under its
original reader. There is no history conversion, automatic downgrade or restore.

Current-target status is `installed_unverified` for schema1-only registered
evidence or a positively unchanged `not_upgraded` refusal. A pre-intent refusal
retains its reason in `workflow-setup-hold@2`, linked to the original journal
when present. Only positively proven no-effect holds report `installed_unverified`;
uncertain original closure persists and serves `unknown` with or without that
journal, and later selection refuses fallback. Failed/unknown attempts remain
latched. Verified schema2 takes ordinary SH selection/full reads on later loads,
with zero installation,
backup, setup-audit or definition-registration writes. Backup directories must
be 0700 (including existing parents) and backup files 0600.

Default 32M SQL, separate A/B/C 2M allowances, row/byte/traversal caps, 5s reads,
120s/org and 180s upgrade windows, and <=10s ordinary all-org load/listener gate
remain unchanged. The private `--automatic-schema2=CASE` schema-shell cases and
`test-daemon-startup-timing.sh --startup_budget` observe actual default charges
and first/next org loads; they do not establish live listener acceptance.
Coding stays Disabled by default; public Start@2 multi-run admission and
continuation are supported by
[R2 unit (b)](../agent-guides/contracts/reusable-workflows.md#r2-unit-b-start2-admission-and-continuation).
Explicit Founder setup and Allow remain separate. Source merge grants no live
installation, deployment or restart authority.

<a id="automatic-daemon-start-installation-a42"></a>
## Historical automatic daemon-start installation (A4:2)

Founder THR-336 msg250/251 originally supplied the A4 startup trust amendment.
Later msg331/msg467 cleanup B retires that path: P02 disconnects automatic
existing-org upgrades and P09 removes the remaining coordinator, publisher,
directory and wire scaffolding. Existing startup/reopen validates current
storage under its ordinary owners, with no backup, install or evidence adoption.
The retained no-upgrade timing check covers four private layouts; it is not
whole-listener or live-org acceptance. Existing evidence and backups remain in
original custody and never authorize another attempt or restore.

A1 shared fences/openers/native guardians, original attachment close uncertainty,
current setup status, direct-v2 new-org creation and complete readers remain.
No deployment, restart, live installation, settings/Allow change, new run or
PR1252 release follows. Explicit offline operations below retain their own guards.

<a id="current-install-time-physical-integrity-i1a"></a>
## Install-time physical integrity (I1a)

P10 removes only the standalone CLI orchestration. Physical integrity primitives,
fresh-org target validation and generic invalid-result/IO/busy/budget/deadline
checks remain. The four-stage CLI protocol below is historical; current startup
performs no installation.

I1a adds mandatory explicit full physical checks at the coherent source,
RO/query-only verified backup, writer source after `BEGIN IMMEDIATE`, and actual
writable target before any COMMIT attempt. One cumulative integrity ledger
(at most 640M VM steps, original 900s offline ceiling) covers all four; it grants
no ownership/inventory allowance. Failures use sanitized
`install_integrity_failed stage=source|backup|writer_source|target` or
`install_integrity_unavailable stage=... cause=sql_budget|deadline|busy|io|invalid_result`.
After writer acquisition, `not_installed` requires owned rollback, writer close
and independent RO original-inventory equality; uncertain proof is `unknown`
under the retired CLI. There is no new post-COMMIT physical veto or automatic
restore.
The existing offline backup remains operator-created and untouched; automatic
A4 bootstrap/phase publication is retired. I2 removes inline physical checks;
the daily read-only report is I1b. See the
[I1a contract](../specs/2026-11-14-automatic-workflow-setup.md).

Database owns composed native trace registration through `observe_trace`; native
connection type, constructor and independent authorizer/progress slots stay exact.
The unpublished load now borrows complete sequential validation only in audited
source/three unchanged target intervals, with exact file/execution/default-policy
identity and a pinned zero-write snapshot. Writes/write rollback, schema/config
execution or failed observation invalidate it; replaced files refuse. Retained
charges import once per compatible caller and changed targets debit original
cumulative counters. Public/unknown snapshots and later loads validate fresh.
Every miss retains full FK/domain checks and original finite limits. Historically,
A0b-2 capacity acceptance required actual default writable installed danze,
family and
genuine fresh-org FIRST/NEXT returns on Python3.12/3.14. Installed happyranch's
FIRST and attempted NEXT had to refuse with zero DB changes, no partial certificate
and no leaked trace registration: **EXPECTED REFUSAL - part 1 retained until I2**,
never PASS. Retain the once-only original pre-A0b-2 observation of that private
image; continuation and head re-verification must not repeat it.
Installed happyranch FIRST/NEXT/Pause/all-org-tail capacity acceptance belongs to
I2, on its fresh base and capture; all other A0b-2 cases remain required. No cap,
check, deadline or caller changes here. The current [I2 policy](../specs/2026-11-14-automatic-workflow-setup.md#i2-load-and-revalidation-policy)
requires successful primary/tail reads under the 10s all-org envelope.
Automatic install stays size-guarded/held for over-budget orgs; no setup or
operating authority follows.
The [v3/F1 case map](local-ci.md#a0b-2-requirement-to-case-map-v3-section-4-and-f1)
records each named assertion and the separately evidenced old-Coding queued-family
applicability limit. It is not an executed capacity or readiness receipt.

A0b finite SQL prerequisite: complete readers materialize shared singleton row
shape/size once and specialize equivalent ownership type predicates. The private
exceptional-text scan still follows a complete whole-table type/size proof in
the same snapshot, with bounded acquisition and original logical charges.
This component adds no installer/startup caller or new reuse and retains
full FK/domain checks and every existing runtime/operator allowance below.

**SOURCE ONLY; isolated-copy installer evidence, no live acceptance.** TASK-14597 adds
the now-retired `scripts/install_workflow_sequential_schema.py` and the installer
primitive in
`runtime/infrastructure/workflow_schema.py`. It uses the U2a
complete readers and ownership@2 reference; importing source installs nothing.
Founder THR336 msg85 / TASK14461 revision3 authorizes source delivery, selected
by TASK14595 under ROOT14563 (msg95 continue). This runbook grants no operating
authorization. No real/live DB installation, V3, deployment or restart is
performed or authorized by this unit.

TASK-14576 adds U2a source-only complete document/Coding reader composition and
installed scalar recognition. After full new-history validation, an explicit
connection-bound scope selects independent combined references for original
recursive readers. Exact sequential table names and full typed-row equality
enroll new metadata; all non-sequential Coding refusals remain. Installed v2
routing is reconciliation-held; v1 keeps its original route. This is not U2b
installation/check/reopen/backout evidence.
The current standalone reader authenticates neither native settlement nor
capability/current-authority claims; U3 and later adapters must do that. Existing
production code intentionally refuses the new schema even when empty.

The explicit, separately admitted operator transaction must:

1. Recognize the entire original F/E/G/H/I/J layout, Coding, owner-index and v1
   mark dimensions independently. Refuse partial/corrupt/unknown objects or data.
   Check registered daemon cooperation/stoppage and original native owners/jobs;
   do not infer closure from task status. Capture verified backup/inventory and
   original settings/operation custody before any mutation.
2. Dry-check without writes. In one owning schema transaction install the
   literal sequential extension and its marker; rebuild only the ownership
   companion to the reviewed v2 reference, preserving every old column, row,
   version1 value, ID, byte, view branch and existing index dimension. Never
   adopt ordinary sources as sequential sources in this operation.
3. Compare the complete target reference and all old/new data/FKs before COMMIT.
   Preserve rollback/error/ambiguous-COMMIT evidence. Publication follows an
   observed successful COMMIT, never a delivery flag. No other table alteration
   or old document-layout upgrade belongs here.
4. In the authorized disposable V3 venue, independently observe backup → check →
   install → reopen → rollback/refusal, including empty extension, partial schema,
   corrupt markers/history and original v1 marks. V3 acceptance has NOT RUN;
   disposable structural observations are distinct.

The historical A4 discovery checkpoint and later automatic mount are retired
through P09. Their former SH/EX routing and upgrade windows supply no current
startup, retry or installation authority. See the historical
[discovery checkpoint](../specs/2026-11-14-automatic-workflow-setup.md#a4-original-discovery-and-upgrade-window-checkpoint).

<a id="explicit-checkinstall-interface-isolated-copies-executed"></a>
## Retired check/install interface (historical isolated-copy evidence)

P10 removes the standalone installer/check entry. Its prior isolated-copy
receipts and original source/backup/operation custody remain historical evidence.
A failed COMMIT or uncertain close never becomes success merely because a later
rollback returns. No compatibility command or automatic retry replaces it.
Current registration/setup remains documented in the
[cutover runbook](sequential-coding-cutover.md#install-and-setup-sequence).

### Historical A4 checkpoints

The following describes retired owners. P02 removed the automatic mount; P09
removes its remaining scaffolding. These checkpoints grant no operating authority.

The A4 draft added an optional pre-COMMIT coordinator callback to the owning
primitive and a private durable phase publisher. The offline interface above
does not select either automatically. See the [A4 checkpoint](../specs/2026-11-14-automatic-workflow-setup.md#a4-phase-publication-and-commit-boundary-checkpoint)
for their historical boundary before startup integration. These source
owners grant no live install, restart, restore or retry authority.

The draft source/backup checkpoint introduced the then-unmounted
`BootstrapSource` pre-checkpoint owner, retired by P07:
native coherent RO WAL snapshot, exact preservation inventory, exclusive native
online backup, file/directory fsync and independent RO full-integrity/inventory/
hash verification before backup_verified. Existing failed/partial backups remain
retained; original close uncertainty never becomes retry authority. The [source/backup
checkpoint](../specs/2026-11-14-automatic-workflow-setup.md#a4-coherent-source-and-verified-backup-checkpoint)
records the then-remaining volume, rehearsal and startup integration gates.
The offline commands below still require their own explicit checkpointed image and guards.

The rehearsal checkpoint introduced the then-unmounted `BootstrapRehearsal`
capacity stage: exact verified-backup hash, no-follow canonical metadata copy, real private install,
then writable default FIRST/NEXT on that same image. Metadata/backup drift,
original read exhaustion, insufficient rehearsal-volume headroom or pre-COMMIT
time refuse before any source writer. Scratch is outside backup/output storage
and is disposable only after positive original closure and directory identity
checks. That checkpoint added no source restore, live native-owner inference or
automatic caller. P05 retires this provider and its owned selection. See the [rehearsal checkpoint](../specs/2026-11-14-automatic-workflow-setup.md#a4-private-writable-rehearsal-checkpoint);
the offline commands and their explicit guards remain unchanged.

The writer checkpoint's then-unmounted `BootstrapInstall` composed original
source checkpoint, native writer, default target and post-COMMIT independent reopen/preservation.
It accepts one parent permission only after durable pre_commit and rechecks the
original twenty-second reserve. All original handles close before verified;
uncertain COMMIT/rollback/close never becomes unchanged or replay authority.
Known refusal needed independent original equality before not_installed. P05
retired the combined DB/temp/backup/rehearsal headroom policy. P07 retired the
separate native backup-headroom check together with source acquisition and the
backup implementation.
This is a source stage, not an added command or live migration authorization.
Original-owner qualification, parent supervision, registration/audit/status and
automatic startup integration were still required at that checkpoint. See the [writer boundary](../specs/2026-11-14-automatic-workflow-setup.md#a4-original-writer-and-independent-reopen-checkpoint).

The selection checkpoint's then-unmounted `BootstrapSelection` added no command
or setup action. Its bounded read-only routing honors prior attempt latches before SQL and closes its original
handles before returning. Sequential objects route directly to ordinary complete
validation without installer/backup/inventory/full-integrity work. Presence is
not a validity claim; an absent result still requires new EX discovery and full
original-owner qualification. A failed/uncertain attempt is never automatically
retried, including after not_installed. Registered evidence must name the same
present DB path/device/inode. Nothing here restores a backup or authorizes live
maintenance. The automatic startup caller was incomplete at that checkpoint;
P08 retires selection and P09 removes the remaining startup scaffolding.

<a id="explicit-offline-guards"></a>
### Historical standalone installer guards

The following records the retired CLI's preservation protocol. It supplies no
current installer/check instructions. Kept setup clients retain their own
checkpoint, identity, lifecycle, backup and fence guards.

Every invocation starts with `resolve_org_database` and an immutable read-only
SQLite connection (`mode=ro&immutable=1`, query-only, foreign keys enabled), one
snapshot and before/after file observations. It never creates sidecars. Nonempty
WAL/journal files refuse with `workflow_seq_checkpoint_required`; arrange a
separately authorized checkpointed image first. Empty recovery files and an
existing SHM are observed for drift. This check intentionally cannot inspect a
live WAL snapshot. Do not remove recovery files to make it pass.

The existing complete `read_sequential_history` recognizes F/E/G/H/I/J, optional
Coding, absent/complete owner indexes and ownership dimensions independently.
All original family refusals propagate. Installation specifically requires an
existing complete v1 ownership companion, even when empty. Missing ownership or
sequential storage paired with v1/absent ownership refuses; this script never
backfills marks, repairs a partial install or adopts ordinary sources. Installed
complete ownership@2 is a compatible no-op, including populated readable storage;
its integrity is not admission or engine availability.

Before opening a writer, the operator must positively maintain stopped state
and exclusion of all current native writer/preparation/process/owner/job work
across affected registered runtimes, shared-daemon stores and cooperative hosts.
Retain original settings, operation and unsettled-effect custody. The explicit
confirmation attests that precondition; the script reuses the bounded existing
lifecycle observation and requires registered runtime plus absent daemon PID/port
files. These observations cannot certify native closure or fence hostile
same-user activity. Unknown/uncertain owners must be reconciled by their original
owners; absence of a PID or terminal task alone supplies no clearance.

A separate absolute checkpointed SQLite backup and its operator-verified lowercase
SHA256 are mandatory for a new install. The script verifies the checksum, complete
family readers and equality of all SQL plus typed rows/rowids to the original RO
source inventory. It refuses aliases/hardlinks and known file drift; the backup
is never written. Keep the backup and inventory with operator custody outside the
source path. TASK-15719 sizes only this operator's streaming preservation inventory
for 8,388,608 total rows, 16GiB encoded cells (including schema/tags/rowids), and
32MiB raw cell bytes per row. A SQL preflight checks every row's length before
Python payload acquisition. The backup is hashed in 4MiB chunks up to 32GiB.
One original 900s cooperative deadline spans source, backup and locked pre/post
checks, ownership copying and commit preflight. Only the installer selects 640M
ownership SQL steps per complete read. Default inventory callers retain 8192
rows/64MiB/5s; default/runtime/venue reader budgets and all workflow-data limits
are unchanged. Exhaustion has named inventory/row/backup/deadline causes;
unsupported virtual/generated/WITHOUT ROWID/shadowed-rowid tables refuse rather
than omit identities. These bounds supplement, never replace or relax, the
existing complete-reader allowances.

TASK-15741 adds installer-only preflights BEFORE each complete-reader acquisition
(source, backup, locked source and target, including an installed no-op), in the
SAME native read snapshot. Each of tasks and ownership is limited to160,000 rows;
a bounded COUNT reads at most160,001 scalar rows and refuses with
`workflow_seq_install_task_ownership_count_exhausted:tasks` or
`:workflow_task_ownership`. A second SQL scalar-length preflight limits the SUM
of tasks.id and all five ownership cells to64MiB, refusing with
`workflow_seq_install_ownership_bytes_exhausted`. These are admission limits,
not alternate validators: the unchanged complete reader still checks every
completeness/duplicate/foreign/wrong-owner/cross-family binding predicate.
The 64MiB bound prevents arbitrarily long IDs/marks from defeating the count cap;
unrelated task/result/audit payloads remain with the streamed inventory.
Memory may grow with task COUNT only within the finite160,000 cap, alongside
bounded acquired bytes/rows and unchanged workflow-reader allowances. SQLite
native allocations and hard RSS are outside these Python observations.

The complete layout comparison retains its fully acquired and independently
validated column tuples inside the same schema snapshot. Sequential row reads
reuse those tuples for the unchanged type/length gates instead of acquiring
`pragma_table_xinfo` a second time. The metadata map consumes C. Decision 2
separates schema observation/native metadata (A), reference/comparison (B), data
and run-scoped ownership (C), and org-wide guard/legacy SQL (L), with one original
deadline and no allowance reset. Full native metadata and all legacy
comparisons are still required.

The native writer opens `mode=rw`, keeps `foreign_keys=1` and
`defer_foreign_keys=0`, and owns one `BEGIN IMMEDIATE` through COMMIT. After writer
acquisition it rechecks the original identity, lifecycle, backup observation,
complete source readers and original inventory. It executes the literal sequential
DDL without `executescript`, inserts marker1, and rebuilds only the ownership
table/view from the reviewed v2 literals. Explicit original rowids and every v1
column/value are copied unchanged through a file-backed TEMP SQL table (no
whole-history Python list); original view branches and owner-index dimension
remain. No source adoption or old document-layout upgrade occurs.

Before COMMIT, the complete scoped reader independently compares the entire
target and validates old/new data/ownership; all FKs, old SQL bytes except the two
explicit replacements, and every original typed row/rowid must match. Only the
new marker is nonempty. Identity/lifecycle/backup observations are checked again.
Known validation failures roll back and preserve the original error (plus any
rollback error); publication follows successful COMMIT and connection close.
Compatible reruns return from the initial RO check without a writer, backup or
offline acknowledgement. Check/install never grants startup reachability,
settings authority or execution permission.

Neither draft nor submission migration is a prerequisite: the copied F+Coding
org installs directly. Separate submission-check `coding_authority_history_invalid`
remains unrepaired. See the [happyranch operator checklist and measured durations](sequential-coding-cutover.md#happyranch-operator-checklist-separate-operating-authority-required).
Copy experiments cover all supported document layouts with/without Coding/indexes,
full preservation, finite limits and interrupted transactions. They do not establish
live/native/V3 acceptance. Before-COMMIT SIGKILL may retain a cold nonempty journal;
the unchanged checkpoint guard refuses until an explicitly assessed checkpointed
image is available. Never remove recovery files to force a rerun.

A2 does not install existing orgs, and automatic A4 upgrades are retired.
A2's distinct POST `/orgs` owner exclusively creates
the DB in its new skeleton, installs J + Coding + sequential/ownership-2 and
validates the literal independent combined reference plus install-time physical
integrity. Historical initializer defaults stay byte-unchanged, and absent DBs
on startup never establish freshness. Default stays human-managed with zero
agents and current reviewer configuration `none`. Qualified catalog registration
adds only Coding v2 definition bytes; no settings, admission, roles, runs or tasks.
Missing defaults remain Disabled; existing saved state is preserved exactly.
Generic Database and the
machine runtime-audit remain excluded. MEM498: do not add a new-column index to
an executescript block used by legacy upgrades. MEM374: unchanged old bytes do
not by themselves prove a new constraint or migration safe.

Before installation, source rollback keeps original semantics. After installation
**even empty storage/ownership@2 requires compatible code**; old-code-only
rollback must refuse. After runs, close NEW admission only through its authorized
settings owner while retaining compatible historical readers, dispatch and
settlement. Do not drop tables, down-convert, rewrite pins/events/marks or reset
source/carrier tasks. A DB restore is separate operational recovery and cannot
undo remote effects. Leave uncertain original effects with their owners.

The new-table admission contract also reserves `(org_slug, source_principal,
start_operation_key)` uniquely, retaining exact original source/result/request
binding. For future U3 run-first admission, only the new run's `last_event_id`
foreign key is `DEFERRABLE INITIALLY DEFERRED`. Within the existing owning
`BEGIN IMMEDIATE`, keep `foreign_keys=1` and `defer_foreign_keys=0`, insert the
provisional run with a null active pointer, then visit/task/mark/event and final
pointers, and validate complete target/history/FKs before COMMIT. An unresolved
event is a commit failure. This is a new-table dependency contract, not a
startup change or permission to run an admission writer.

Standalone inspection uses the [finite reader contract](../agent-guides/contracts/reusable-workflows.md#u2a-storage-and-standalone-reader-boundary):
A/B/C each retain 8192 rows, 64 MiB raw/decoded/copy reservations, 65536 steps
and two million SQL progress units. L supplies 32 million SQL progress units for
zero-row guards and retained legacy composition, with acquired rows/bytes/steps
charged to C. Ownership acquisition is run-scoped through cached run/visit
relations and primary-key task/mark lookups; no binding-view text is acquired in
C. All four accumulate without reset under one original five-second deadline.
The fixed reference prelude is deadline-bracketed only, not SQL-metered.
Exhaustion refuses; an operator cannot substitute a subset or call exhaustion empty/unavailable data.
The connection and its SQLite progress hook are exclusively owned for the call.
TASK-14552's disposable AST/SQLite observations are structural evidence only;
no populated-history, installer, native or migration behavior is established.

Legacy-only and combined validation pass an exact retained `_Budget` with its
original per-call caps through the unchanged native connection, inside the same
snapshot under L's SQL meter and the shared original deadline. TASK-14576 keeps
those narrower phase counters separate from schema/copy charges and folds them
into C on success or refusal. Success checks enforce C without replenishment;
retained refusals propagate. Acquisition uses retained per-call caps plus L and
the original deadline, not pre-reservation against C's 64 MiB cap. Unbudgeted
retained document/ownership query bytes are not included in C's byte counter.


## I1b advisory daily observation

At the existing future-local 03:00 daemon wake, an independent read-only worker
checks each known org snapshot without setup or repair authority. Sweep stop,
reservation failure and slow sweep work do not gate that launch. Down at wake
means missed; no same-date retry or startup catch-up occurs. Per-date receipt
and final report plus latest live under
`<daemon_home>/workflow-integrity/<runtime-key>/<slug>/`; do not remove them to
retry. An unfinished receipt, stale date or unavailable result is not success.
The existing Audit filter `action=workflow_integrity_check` exposes loaded-org
reports; unattached audit failure is retained in external reporting metadata.
See [report semantics](../agent-guides/contracts/observability.md#daily-workflow-physical-integrity-advisory-i1b).
These records authorize no restore, hold, cancellation, installation or admission
change. I2 removes inline physical checks; full FKs and parts 2–7 remain on
complete reads under the original budgets and deadline.

## Cooperative org fence (A1)

The supported explicit installers/migration writers now acquire stable EX before the first org connection; read-only check branches acquire SH. Sequential setup holds EX across its source reads, writer, close and publication. The source-only preflight/backup reader and maintenance readers acquire SH. Existing human-host exclusions precede any new fence-file effect. Operator confirmation, registry/lifecycle, backup, source/target checks, original deadlines and uncertain-outcome handling remain required.

Lock files live under `<daemon_home>/org-access-fences/` and are never removed/replaced by the protocol. EX is cooperative exclusion, not original native closure or migration permission. Preserve retained unknown native history and its original owner. The retired automatic A4 protocol carried historical categories unchanged under Option A; it supplies no current startup or clearance authority. Explicit offline/manual operations retain their existing operator exclusion requirements.

## History

These references remain inline to preserve sentence meaning and owner, artifact,
or case identity.

- `TASK-14597` — Sequential workflow storage — operator draft (original line 51).
- `THR336 msg85` — Sequential workflow storage — operator draft (original line 55).
- `TASK14461` — Sequential workflow storage — operator draft (original line 55).
- `TASK14595` — Sequential workflow storage — operator draft (original line 56).
- `ROOT14563` — Sequential workflow storage — operator draft (original line 56).
- `TASK-14576` — Sequential workflow storage — operator draft (original line 60).
- `TASK-15719` — Explicit check/install interface (isolated copies executed) (original line 143).
- `TASK-15741` — Explicit check/install interface (isolated copies executed) (original line 156).
- `TASK-14552` — Explicit check/install interface (isolated copies executed) (original line 252).
- `TASK-14576` — Explicit check/install interface (isolated copies executed) (original line 257).
