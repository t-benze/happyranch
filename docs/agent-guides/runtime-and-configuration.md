# Runtime And Configuration

Daemon startup attaches existing orgs through the ordinary A1 SH fence and
complete current-layout validation before serving. Founder THR-336 msg331/msg467
cleanup B disconnected A4 automatic existing-org installation and S2b upgrades
in P02; P03 retires its private control/helper/supervisor providers. Missing or
unsupported workflow storage stays contained in the ordinary per-org held state.
Startup performs no workflow backup, helper launch, registration attempt or
prior-attempt fallback. Existing backups, setup evidence, dormant old tables and
bundled Coding v1 seeds remain untouched; failed records never replay or restore.
General migrations, current history/load/integrity checks and A1 custody remain.
Concurrent pre-A1/old-code daemons remain a documented cooperative limitation.

Stale dream, work-hour and schedule recovery runs in that order in one joined
native worker before their workers/schedulers start and before startup is ready.
Cancellation waits for the same worker to retire. Each nonempty source pass
validates the complete producer lifecycle history once under its existing DB
lock and reuses that snapshot only until the pass releases the lock. Malformed
producer history refuses before any source update. Empty passes skip history.
Every occurrence participates in preservation. Unsettled, deferred or unknown
history keeps its source intact with one exception for pre-launch dreams.

Before dream workers start, a proven daemon lifetime lock excludes the old
daemon. A running dream with no live owner and one matching unsettled producer
can then fail with `daemon_restart` if no attempt ever recorded possible launch,
no deferral or unknown state (including failed cleanup) remains, and each
repository preparation has a validated matching `closed` event or none exist.
Missing lock proof, ambiguous ownership or unreadable preparation evidence
preserves that owner. The strict writer rechecks the dream's scoped history
and appends only the `producer_settled=true` change in the same transaction as
the failure. Other source updates append no producer evidence. Real-history
loop responsiveness is measured by protected-core copy QA.

The mounted load and cutover readers no longer reconstruct the retired
initial-draft, submission, author-handoff, revision or review dispatch graphs.
Positive rows in those operational families refuse as
`workflow_document_data_unsupported`; they are never treated as empty or drained.
Canonical dormant DDL, schema markers, cutover history, generic source byte/digest
and foreign-key checks, current ownership and the sequential readers remain.

Positively fresh POST `/orgs` creation initializes final schema2 directly through
its distinct A2 owner; an existing DB never qualifies through that path. Startup
and runtime switching cannot infer freshness from absent workflow storage.
Coding defaults remain Disabled. Public @2 discovery and
composition are read-only; B2+B3 now support atomic first/later multi-run admission
through an eligible manager's genuine own-task callback. Held/return events wake
the initiator for retry/rebrief/step-local reassign/cancel; a run return never
completes the source. Only its genuine final done after dependencies drain does.
See the [withdrawal boundary](contracts/reusable-workflows.md#withdrawn-preset-history) and the
[Start@2 contract](contracts/reusable-workflows.md#r2-unit-b-start2-admission-and-continuation).
The ordinary all-org load/listener gate remains <=10s, with unchanged 32M SQL,
separate A/B/C limits and 5s complete readers. Startup diagnostics measure the
full ordinary interval; there is no upgrade-time subtraction or `workflow_upgrade`
diagnostic. The schema shell's `--sequential-load` and
`--sequential-sql-exhaustion` selections cover ordinary first/next loads and
original A/B/C/L SQL exhaustion. The timing shell's `--no-upgrade` cases observe
contained attachment/hold and unchanged workflow storage. Neither proves live
serving acceptance.
See the [current startup policy](../specs/2026-11-14-automatic-workflow-setup.md#p02-existing-org-startup-upgrade-disconnected)
and [attachment custody](contracts/runtime-lifecycle.md#a4-startup-attachment-custody).

POST `/orgs` now creates J + Coding + sequential storage and ownership-2 through
a distinct owner after exclusive skeleton creation and exclusive DB-file
creation. It retains A1's pre-open org-access fence, Default human-managed team
(zero agents), and the current `none` reviewer policy. Startup cannot infer
freshness from an absent DB. After actual storage/native/authority qualification,
the literal Coding v2 catalog adds definition bytes only: exact existing rows
write zero, mismatches refuse, missing defaults stay Disabled and roles unset.
Historical constructors and saved settings/admission/history are unchanged.
Existing-org startup does not install workflow storage; see the
[A2 contract](../specs/2026-11-14-automatic-workflow-setup.md#a2-fresh-creation-and-definition-only-catalog).

Close streaming cursors inside the shared Database lock on every exit,
including malformed history and exhausted budgets. Python row factories
receive the cursor even on eager reads. The census meter closes it on any
factory failure before releasing the lock. A retained exception can
otherwise pin the old snapshot and prevent the next borrower from registering
a SQLite function. See [DB locking](protected-core.md#db-locking).

`Database.observe_trace(callback)` explicitly owns and composes the native trace
slot on Database-owned connections. Production callers register through this
owner; raw `set_trace_callback` is unsupported. One dispatcher delivers in
registration order, preserves outer observers when inner scopes leave, and clears
the native slot only on the last exit. The observer holds the database RLock
through that exit. Register on the thread executing the SQL. A parent waiting
for an observed worker while holding this lock would block the worker.
If trace removal or progress restoration fails, the owner closes the native
connection before unlocking to prevent later SQL from invoking a stale callback.
Callers must check the yielded sticky
`failed` flag before trusting observations: SQLite suppresses callback exceptions.
Delivery failures poison current registrations; failed native cleanup makes
custody unavailable. Primary BaseExceptions survive cleanup failure. Constructor
order, exact native connection type, authorizer and progress owners are unchanged.
The unpublished load owns one registration and enters before sequential selection.
Its complete certificate is private to the exact native connection, attachment
path/device/inode, org, thread/async execution and default validator/budget policy.
An unavailable initial attachment identity disables certification and reuse for
that entire load owner, including after path restoration or replacement; every
read remains complete without adopting a later pathname's identity.
Transient DDL/config execution, observer loss/failure, writes and write rollback
invalidate it. FK ON/deferred FK OFF is required before metadata reads.
The TEMP schema-cookie PRAGMA is prepared afresh for each bookend, preserving
the native check after a temp-store reset invalidates cached native metadata.
Hits pin main inside the original snapshot, compare outside/inside/exit bookends, preserve
borrowed transactions, and refuse a replaced file. Public/nondefault/arbitrary
snapshots and later loads remain fresh. Each compatible caller imports retained
charges once; changed targets debit its original cumulative ledger. Full FK and
parts 2–7, caps and deadlines remain. Whole current-data sizing and the
complete acceptance matrix remain gates before automatic setup.
For A0b-2 specifically, installed danze/family/genuine fresh FIRST/NEXT must
return on both runtimes; installed happyranch FIRST/attempted NEXT must refuse
without DB changes, partial certificates or observer leaks, with the same-image
original-base comparison. Record **EXPECTED REFUSAL - part 1 retained until I2**.
Installed happyranch successful FIRST/NEXT/Pause/all-org-tail capacity acceptance
is I2's fresh-base/fresh-capture gate. All other A0b-2 cases remain required; see
the [capacity contract](contracts/reusable-workflows.md#retained-storage-and-preservation-after-cleanup-b).

A0b finite SQL prerequisite for automatic workflow setup: shared bounded readers
evaluate each singleton's whole-row shape/size once; sequential ownership uses
equivalent specialized type gates before its exceptional-text scan in the same
snapshot. Original payload withholding, logical charges, full FK/domain validation,
32M ordinary SQL, separate A/B/C 2M and 5s deadline remain. These SQL reductions
add no setup caller. Complete acceptance and sizing remain required for the
compatibility load owner; D38 eligible startup uses the
[distinct schema certificate](contracts/reusable-workflows.md#pr3-d38-light-attachment). See [the shared contract](contracts/reusable-workflows.md).

Ordinary Pause-unknown crash recovery (THR-350) is automatic only through the
existing startup sweep or periodic reaper: positive dead-PID or exact
current-session-start/host-boot proof, current ordinary ownership and an unheld
root are required. Startup retains FAILED; periodic retains flag/TTL CANCELLED;
startup current results take their existing consumption path even with a
missing/inconclusive PID. Ordinary job-wake provenance stays ordinary; boot/PID
observations precede the writer, which revalidates persisted session evidence.
The post-terminal journal writer records ended producers without clearing unknown cleanup history.
See [the lifecycle contract](contracts/runtime-lifecycle.md#ordinary-pause-unknown-crash-recovery-thr-350).
This source change grants no restart, deploy or historical-row repair.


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

## Memory compaction defaults

Org `org/config.yaml` uses `memory_compaction.enabled: true` and
`auto_trigger_entry_count: 150` when those keys or the section are absent.
Unchanged defaults are `salience_floor: 10`, `stale_days: 45`,
`superseded_grace_days: 7` and `max_evictions_per_run: 25`. Explicit
`enabled: false` disables manual apply and automatic sweeps; explicit threshold
zero disables automatic sweeps alone. Dry-run remains available. Ordinary adds
and dream reflections trigger at/above the file threshold, including evicted
files, in worker threads. Updates and inherited Instill imports bypass it.
Each persisted eviction uses the existing `memory_lifecycle_changed` audit with
`source: compaction` and the manual payload shape. Optional sweep/audit failures
warn without aborting the add or suppressing `memory_added`. This does not enable
dreaming or change live org configuration. See the [memory retirement spec](../specs/2026-05-13-per-agent-learnings-structural-upgrade-design.md#memory-compaction-and-retirement-thr-366-pr-b).

## Graceful daemon stop (THR-357 Fix 3)

On TERM, Uvicorn bounds its pre-lifespan connection/task drain to 5 seconds.
It then cancels requests still open (including SSE/streaming) and enters
lifespan teardown. This leaves 55 seconds of the existing 60-second wrapper
window: 30 seconds for job grace, up to 5 seconds for job finalizers, and
20 seconds for other existing drains and overhead. This allocation is not a
hard deadline for all cleanup; an incomplete native drain still retains its
barriers and cannot claim successful shutdown.

Teardown closes runner/attachment and queue producer admission synchronously,
then fences job-terminal resumes and sends job TERM before its first await and
runner drain. The existing queue consumer/native drain remains in place. The
final job phase waits the remainder of 30 seconds from TERM, sends KILL and
waits for finalizers before diagnostics drain and DB close. Waiters remain
`in_progress(blocked_on_job)` for startup recovery; no task transition is added.
Daemon shell, packaged Linux service/desktop, in-repo Mac managed-child and
legacy migration stops allow 60 seconds before KILL. The separate
`happyranch-app` repo needs its own inventory/change; connector, sidecar and
verifier units are separate processes. See [the shutdown contract](contracts/runtime-lifecycle.md).
This mitigates graceful shutdown only; #1276 stays open.

## Frozen cleanup helpers (THR-346 S3)

The hidden `--cleanup-helper` entry dispatches only `disk-sweep`,
`worktree-safety`, `check-path-use`, `repository-git` and `repository-reader`,
before daemon-home initialization or serving.
`happyranch-daemon --cleanup-helper disk-sweep --help` reaches the sweep
parser; manual preview is `--cleanup-helper disk-sweep --dry-run --runtime-root
ABSOLUTE_RUNTIME`. This does not start a daemon. Source/uv helper subprocess argv
is unchanged. Loader code supplies the `code-sha256:` revision; unavailable code
still prevents launch. See [cleanup contracts](contracts/jobs-and-cleanup.md)
for the identity, packaging and unchanged fail-closed scanner limits.

Both frozen executables (`happyranch-daemon` and `happyranch`) enter this same
closed dispatcher before heavyweight product imports. `repository-git` takes
exactly DIRECTORY OBJECT_FORMAT MODE (`sha1`/`sha256`, `check`/`body`);
`repository-reader` takes exactly PRIVATE_DIRECTORY DEADLINE. They run the fixed
shipped repository object helper's existing `--git-child`/`--reader-child` entries,
including their platform-specific resource limits, restricted Git environment and
reader deadline. Linux keeps the 128 MiB Git / 256 MiB reader AS caps; Darwin
retains inherited AS limits with no new hard process-memory cap. CPU, CORE,
Git FSIZE, NOFILE and application byte/output/deadline bounds remain unchanged
and selected-limit failures are fatal; see the
[repository child bounds](../../packaging/README.md).
No caller-selected module or script can run. Source launches retain
exactly `python -I <repository_artifact_objects.py> --git-child/--reader-child ...`.
The spec retains that module as `pyz+py` in both Analysis lanes so fixed-path
execution can apply limits before product imports. The frozen PyInstaller
[isolated interpreter](https://pyinstaller.org/en/stable/advanced-topics.html#environment-variables-used-by-frozen-applications)
ignores Python environment and user-site imports, preserving source
`-I` isolation without passing Python flags to an application parser.
Source/simulated-frozen regressions are separate from manager-owned packaged-app
proof; no existing native probe suite exercises these repository child paths.

## Authority terminal recovery and connection custody (THR-328)

Startup's existing refusal owner may classify a fully consumed authenticated
no-grant as `policy_no_continue` using current mechanical/parser context. It
retains first failure obligations and uses the actual writer-returned code;
old-boot continue remains refusal-only. Fresh committed writer alone surfaces
the original reason/summary. Exact replay/zombie proof authenticates consumed
J/R/K/P/V/a0–a3 without recreating tokens; old machinery refusals keep their
original missing-failed-evidence reading. Policy pending retains J/task/exact-Q
and never ordinary-escalates or reconciles Pending as success.

The common consumer and accepted-recovery entry check the original connection
before classifiers/audits/effects. Ambient ownership returns a private lost_owner
held marker (housekeeping_pending/null disposition), propagated through callers
without success/requeue/fallback/worktree tails. Public/direct-v2 hooks and the
terminal writer guard their separate lower entries. No connection repair,
replacement, BEGIN/COMMIT/ROLLBACK or diagnostic writer is allowed at these held
entries. Opaque errors retain their cause. This is an entry precondition, not
whole-runner/sweep isolation; original native finally/outer owners remain.
Their cleanup attempts retain an escaping consumer's primary error; secondary
failure does not certify settlement. Startup keeps its existing unsafe wrapper
and retains original plus secondary causes. See the current orchestrator
contract for the named stage/transaction/diagnostic boundaries and intentionally
unchanged ordinary handling.

Retained job IDs require complete original producer ALL-attempt/Pause/native
custody and submission/SID joins; terminal preflight/Pause removal before native
finish is insufficient. Missing evidence or layout never proves clearance.
New readers preserve old histories; old typed binaries reject policy_no_continue.
Rollback requires compatible code/drained old consumers. No schema, activation,
live historical cleanup, loading, deployment or restart follows from publication.
Behavior C1–C9 NOT RUN; causal/native/sentinel/rollback PROOF NOT RUN. Python units
RETIRED, integration SKIPPED THR211seq270/271 + THR243seq42; static evidence only.
## Built-in coding availability — ROOT13509 / THR320seq304

The fixed coding v1 definition is registered automatically by the normal org
recovery owner after Pause/cutover/naming/authority safety, outside early
serving. Exactly four existing template rows carry closed system provenance
`workflow-coding-builtin-registration@1`; there is no human import operation,
admission or receipt. Package capture precedes locks. Native reservation,
publisher/DB ownership, full source/target closure and positive COMMIT
remain mandatory. Complete native history/suffixes/state/live/fixed safety work
share ONE 8192-row/16MiB/2097152-visit census, with 16384-byte native cells; separate
release/source/target allowance remains 8192/16MiB/32768 without phase resets.
Only registrar-owned pure refusals can defer optional registration. Registration
no longer checks a team-move hold. Native identity, complete history, scan bounds,
SQL failures and cleanup uncertainty retain their existing handling. Deferral requires successful cursor
close, original rollback, both outer exits and identical usable connection/no notes.
After reservation, exact validation marking follows cleanup inside the native interval;
warning follows actual settlement/exit. SQL/full-history, entry, cleanup, COMMIT
and later publication uncertainty propagate without no-effect/retry claims.
Active/unknown owners defer;
partial/mixed/foreign state refuses without repair. Constructors/references and
reads never initialize. Existing human imports remain unchanged no-ops.
Saved history/replays/admitted work use saved bytes despite package loss; fresh
options/configuration/start need the captured matching resource. Even empty
registration requires compatible readers, with no old-reader downgrade claim.
Guided setup observes saved availability instead of invoking the human importer.
The existing twelve loaded-object observations do not attest the new registrar.
Founder settings Save, real loaded acceptance and scratch remain separate.


## Current coding storage and setup — ROOT13150 / THR320seq261/267

Normal `OrgState.load` installs the unchanged four coding tables beside each
normally admitted org's supported document foundation. Fresh F plus coding is
one `Database.workflow_schema_transaction`; existing complete storage is
validation-only except for the retained org-owned installation of the complete
canonical `workflow_owner_*` index set after full source validation. Complete
unindexed and indexed layouts are both recognized; partial or noncanonical index
sets refuse. The owning writer validates the complete target before COMMIT.
On already-coding reopen, the installer reuses its first complete layout result
before any own write, callback or transaction boundary. Coding/view/index writes
and the fresh-only callback retain complete target validation. Founder
THR308seq348/353/354 permits explicit source reads later in the SAME unpublished
`OrgState.load` to reuse a complete result only with unchanged coherent SQLite
bookends: local `total_changes`, main AND TEMP schema cookies, `data_version`,
connection/database and configuration identity. Every complete compatibility
load's first validation is complete for parts 2–7, including the full `foreign_key_check`.
Known settings seed/backfill, actual Pause journal UPDATEs and naming reservation
audit writes invalidate reuse. Pause restore, including the sweep's repeated
restore, keeps its existing transaction/recovery decisions but skips UPDATE when
canonical serialized journal bytes already equal the stored value; any difference
still writes. The cold naming loader omits its reservation/active/settled pair
only after a successful unchanged read/compare under `BEGIN IMMEDIATE` and COMMIT
(THR308seq426 Decision 4). Would-write reserves before reconciliation; failed,
unreadable, interrupted and uncertain proofs still reserve/retain UNKNOWN exactly
as before, including next-boot refusal. Compatibility/selector/other writer rows
stay unchanged. Unknown, failed or changed metadata forces a full read.
Autocommit reuse brackets a pinned read snapshot with outside observations;
fresh BEGIN IMMEDIATE source reads compare under their existing writer fence.
Only cutover recovery's final read, task-ownership installation's target and
naming installation's target may also reuse that complete result with zero-write
bookends (THR308seq426 Decision 1). Cutover owns a fresh read snapshot; the other
two borrow their writer's BEGIN IMMEDIATE without ending it. Any write, changed
or unavailable bookend uses the exact original target reader and budget.
Arbitrary caller-owned read snapshots and public reads remain uncached.
No cross-load or persisted reuse exists.
Before any workflow DDL, the entire reserved coding family is observed. Partial,
extra, case-changed, wrong-kind or malformed objects and real shared dependency
failures refuse without repair or adoption. Body/interruption
and COMMIT failures preserve the primary cause and secondary cleanup errors;
uncertain COMMIT is not success or proof of absence. Failed unpublished org
construction closes/refuses before attachment; changed writer targets stay complete.
The additive `startup_workflow_validation` log reports guarded source/target full-run
count/time and reuse count; existing startup timing/partition meanings stay unchanged.
Those counters exclude other direct writer-target and public-reader checks.

THR-308 seq403 removes the generic `audit_log` coding scan, its process-local
watermark and collector/publication plumbing, including its scan diagnostic.
Startup and runtime coding validation therefore no longer detect otherwise
unrecognised coding-shaped audit rows from rollback, partial migration, restore
or manual edits, nor refuse ordinary audit payloads for UTF8/decoding, depth,
size or integer-digit limits. This accepted loss does not alter direct audit-backed
authority/history readers or audit column/type metadata checks. The scan's
nonnegative shared-budget charges are removed; the limit constants and
release/imported/mappings/queued values stay unchanged. Supported histories may
move from exhaustion refusal to acceptance, never the reverse from these charges.
Tasks, task_results, workflow tables and structural/full FK checks retain
their validation. No marker, replacement scan or budget reconstruction is added.
`startup_timing` and `startup_workflow_validation` remain; after a Founder restart,
read `startup_partition outcome=serving` and require `launcher_to_serving < 10s`.
This source change alone provides no restart timing measurement.

Coding validates its canonical inventory and actual shared columns, keys, FKs,
owner histories, template/authority/native dependencies and Pause/move/naming
controls. Unrelated native ALTER chronology is not a coding-only whole-org SQL
prerequisite. Nullable submission/request FKs and nonNULL owner checks remain.
F/E/G/H plus coding keep their document identity; I plus coding retains literal
J. Complete old F/E/G/H/I/J histories, original import/mapping/settings/run pins,
INTEGER results, SIDs and UNKNOWN effects stay unchanged. Every cold/metadata/
recovery/post-write/return/cancellation path retains its complete readers and
original cumulative writer allowances, with no recursive admission. Default
complete observations and unpublished org-load reads settle transient record/run
byte, acquired-row and work reservations;
complete table rows and escaping objects remain charged, and exhaustion stays sticky.
Runtime cancellation headroom and all shipped limits remain unchanged.
Only a successful same-snapshot canonical reserved-family observation makes
absent E draft/H handoff/I revision exclusions empty; present families retain
full validation and actual conflict queries. SQL/read/lock errors never mean
absence. Mandatory F request bridges and other owners remain required.

Historical F/E whole-reference constructors use literal foundation primitives,
not operational startup. Independent coding companions and separate coding and
owner-index cache dimensions reach both generic whole-reference consumers. Raw
whole nonNULL SQL comparison stays unfiltered; legacy authority keeps its four
histories even after workflow's fifth-history cache fill, and authority-v2 stays
observed-only. No reference preimage or saved pin is rewritten. Generic Database
and runtime-audit remain workflow-free. Even empty F+coding requires compatible
code at downgrade; document blockers and returned/live/held drain rules remain.

The existing human setup coordinator retains present maintenance, backup,
source/UI/loaded-object and original operation/receipt custody. Its normal run
no longer invokes F/E→G→H→I→J migrations. The original supported deployment/start
owns inert coding initialization; post-start revalidation requires complete
coding storage on each normally admitted selected-runtime org, with document
identity unchanged except I+coding=J. The explicit document migration commands are retired. No old-folder or historical uncertainty settlement is a new
initialization prerequisite. Missing settings projects Disabled; installation
writes no settings, import, roles, grants or run and preserves Explicit settings.
The twelve selected loaded-object producer/consumer bindings remain matched;
health or disk HEAD alone is not loaded acceptance.

This source contract supersedes earlier coding-only J/whole-org-equality and
mandatory offline-chain instructions below, preserving attributed old evidence.
Human deployment/restart, Founder settings, independently loaded
readiness and one genuine four-role scratch run remain separate root-owned
acceptance. Source/static checks prove no workflow behavior. Python units are
RETIRED; integration including callback/lifespan/SessionTracker is SKIPPED24342;
no ad-hoc Product E2E or new test/build merge gate follows.

## Historical Explicit coding execution and admitted return — ROOT13015

Founder THR320 seq194/196/225 and manager TASK-13015 authorized the original
settings-pinned coding integration. Its fresh-start composition is superseded
by U9; this section now describes admitted-run replay/continuation only. Original
observations, failures, approvals and immutable encodings remain history.

Fresh old `workflow-coding-start@1`/`@2` starts now refuse with
`coding_fresh_start_retired`, including with healthy old Explicit settings.
Fresh Coding uses the reviewed sequential v2 definition/common engine, latest
Allowed NEW settings, compatible storage, mounted native runtime and current
authority/eligible roles. Fresh selection and engine prepare-admission both
check the latest Allowed generation; old Explicit settings cannot substitute.
Disabled remains the default; ordinary routing remains legacy. See
`docs/specs/2026-11-12-sequential-coding-u9.md` for the current cutover.

Authenticated admitted old @1/@2 replay/continuation retains its original pins
across later disable/default changes and still requires current selected-role/
repository authority, Pause and native proof. No admitted history is converted.

Source capability projects readiness `{enabled:true,reason:coding_engine_available}`;
this is neither per-org admission nor installed/loaded/operational acceptance.
The strict historical false/downstream-unavailable pair remains readable. Settings
copy in both locales distinguishes capability, admission and saving from a run.

The existing four distinct actual roles and their genuine task/SID/INTEGER results
progress through development, independent review, QA and final live manager.
The selected final manager alone performs the existing local guarded expected-head,
non-admin action and independent actual MERGED/commit/aware-time observation before
its own callback. No daemon PR I/O, job executor or callback substitution is added.
Fresh revisions and the bounded no-action manager successor use the same return.

After manager_completed records merged work AND every original stage has successful
host/quiescence and positive outer settlement, additive event@9/return@1 completes
the original source and structural carrier in that SAME transaction. Their final
summary/directory and note derive from the genuine manager result; source SID and
all original results remain, and the carrier gets no SID/result. The independent
reader derives every changed task field; rollback/full target validation uses the
original aggregate allowance. Literal old complete/held histories are not adopted
or rewritten. Returned metadata uses run@8, retaining old run@1–7 readers.

Only a committed authenticated return may notify the ordinary parent and publish
the existing terminal task history/thread tail. Runtime wiring rediscovers returned
sources omitted from nonterminal scans, using complete readers and the native
stored thread marker to avoid a second notification. A partial thread tail stays
with its original owner. Coding leaves/carriers never enter legacy allocation.
The existing root terminal-worktree tail remains separately attributable.
After return, ordinary callers own their later state and later allocations;
original complete captures and stable ancestry identity remain validated, while
all coding-owned current task rows still compare exactly. Returned graphs no
longer block drain; J and all retained new bytes still require a compatible reader.

A later ordinary ancestor cascade retains a genuinely returned coding graph as
immutable history, including through terminal ordinary dependency paths and
alongside fresh or already cancelled graphs. Full return replay, every original
successful/quiescent native and positive outer closure, terminal owned rows and
original capture ordering are required; a complete label alone never qualifies.
Only reachable live ordinary tasks receive their sole cancellation overlay;
only fresh coding graphs receive a fence. Returned source/carrier/stage/result/
event/PR/merge/owner bytes receive no write or control. Batches containing a
returned graph use closed cancellation command/event@2, or ordinary-cancellation@2
when no fresh graph exists; retained anchors select the original authenticated
return or cancellation event. Literal @1 retained anchors still require prior cancellation.
Independent readers reconstruct membership, every anchor and audit/causal order,
then compare full current SQL within the original transaction and ONE aggregate
budget before COMMIT. Missing return, held/unknown/unsettled/native-uncertain work,
hidden live descendants, drift or malformed membership/order refuse and roll back.
Point stops of coding-dependent ordinary ancestors still refuse before writes.

Native deferred recovery remains unavailable. Source/static delivery is not native
or remote workflow acceptance. No deployment, host maintenance/restart, migration,
import, role assignment, activation or historical settlement follows. Benze or the
designated host operator owns existing guided deployment/setup; the human Founder
owns original import/settings. First genuine scratch through four actual roles
and actual merge remains required before ordinary routing. Revision/control,
cross-team persistence, two-org/default/override/backup/rollback remain open until
demonstrated. Python units RETIRED; integration INCLUDING callback/lifespan/
SessionTracker SKIPPED24342; Swift UNEXECUTED/FOUNDER-EXEMPTED/NONBLOCKING32093.


<!-- K3a result-owned queued bootstrap: TASK12003 / ROOT10693 step87 -->
## Result-owned coding start and queued ownership (K3a)

The new closed manager decision is exactly `{action:workflow_start,workflow:COMMAND}`.
`COMMAND` is canonical `workflow-coding-start@1` with exactly
`format,operation_key,release,mapping,work,implementer_override`; release and mapping
are the existing exact pins. Work is exactly `brief,repository_id,object_format,base,paths`:
nonempty brief at most16384 UTF8 bytes, full lowercase SHA1/SHA256 base, and1..64
validated relative selectors. There is no developer head before genuine output.
the retired legacy Coding command validates
and prints only this decision for the initiating manager's own final callback.
It contacts no daemon and allocates nothing. No fresh HTTP allocation route exists.

The actual callback and result-action entries select this family before v2
spend/claim or ordinary decision effects. Fresh callback admission refuses before
persisting an unsupported start result, including on legacy I. Its production owner refuses
`coding_downstream_unavailable` before claim consumption or allocation. Readiness
is always false in K3a; there is no caller/config readiness Boolean. Behind that
boundary, the real single admission transaction validates the manager's own full
INTEGER callback, actual ordinary-purpose TaskInvocation/SID and complete RetryClaim,
current policy/Pause/ancestry, imported release, pinned role generation,
implementer-only override, four current independent eligible principals, existing
repository scopes, capacity and lower source limits. Existing v2 uncommitted
spend/claim/ack methods keep their native evidence and CAS semantics inside that
same graph transaction. A still-active historical v1 continuation envelope
refuses as unavailable; its self-committing spender is never bypassed or composed
inside bootstrap. No self-committing delegate or task helper is composed.

Bootstrap inserts pinned authorization/binding/context/activation/instance, a
structural nonexecutable carrier parented to the authentic source, one pending
development leaf parented to the carrier, a queued attempt and `run_started`.
Instance root is the carrier; Pause root remains the actual top source ancestor.
CAS starts at1/current_revision0/target_revision1. Source waits delegated;
its original parent/counters/SID remain. Immediate cyclic FKs use uncommitted null
run pointers only until the real attempt/event are inserted and both pointers set.
Full typed native/J/history/FK/schema closure precedes COMMIT. Failure rolls back
all rows, pointers and claim writes; the prior genuine callback remains intact.
Exact same-result/key/body replay returns original IDs without allocation/debit/
append; changed source/result/command conflicts. No carrier result/session,
assignment, submission, approval or receipt is manufactured.

Agent-read authorization/binding/context and initial scope have explicit new @2
encodings; old custody @1 bytes retain their own readers. Context pins original
source/result/claim, authority/profile capture and all complete native checkpoint
observations across waits. Pre-bootstrap native updated_at/last_heartbeat values
are retained independently; every other25 task fields must agree. Saved queued
rows compare all27 current native task fields exactly. K3a supplies no post-start
heartbeat/PID/result/terminal bridge, so unsupported mutation/drift refuses.
The existing native task row primitive is used only after complete prospective
native admission checks; PR-3a removes the move hold from ordinary task insertion.

The saved reader independently checks these original native start predicates:
The captured invocation has no uncertainty, including producer-settled uncertainty,
and its brief fingerprint equals SHA256 of the exact frozen source brief UTF8.
The frozen source has neither a completed_at nor a zombie_flagged_at marker.
Native journal shape and internally consistent pin digests alone do not prove
original validity. Running/count/identity checks use original frozen evidence;
later native journal phase or current authority is not substituted for that
admission. This correction adds no native lifecycle writer or execution proof.

Complete mixed historical and queued readers share the enclosing row/raw-byte/
step budget, including schema(data=False), cold/reopen, templates, activation and
context pins, recovery and cutover drain. No schema DDL/reference changes, startup
upgrade, old-byte rewrite, custody Q/U/P issuance, R2 or daemon Git/object probe.
Future event families and partial/orphan/foreign/dual-owner graphs refuse. Valid
`coding_source_waiting`, `coding_carrier`, `coding_attempt` ownership cannot launch
through queue, draft/F5, ordinary chain/fanout/recovery or parent wake. Pause
rediscovery preserves this wait. Native cancellation of a selected queued graph
is refused before mutation, including ancestor cascade and after the DB-lock wait;
control/terminal writers remain later root-owned work. The initial selected move
projection is historical; PR-3b removes the unused move-only closure reader.
Current coding ownership and strict saved history remain unchanged.

GET the retired legacy Coding HTTP transport
and the retired legacy Coding command
reuse current executable-manager loopback/session admission. Only the original
source-manager principal may select metadata, before private run decoding;
current mapping/effective-role authority is checked again. Closed
`workflow-coding-run@1` exposes exactly
`format,instance_id,release,mapping,effective_roles,cas_version,current_revision,target_revision,state,current_attempt,history,closeout,readiness`.
Queued history has its sole `run_started` metadata; no private native proof,
source callback, peer findings, repository content or execution grant is exposed.
Bearer fallback and browser/remote reachability remain absent. Raw and normalized
native GET candidates are denied independently using the existing one-decode
algorithm before credential lookup/forwarding. Served schema and classification
carry the same selected family; unrelated decisions keep legacy wire behavior.

This is disabled SOURCE delivery only. Independent full review, same-final-head
scoped SOURCE QA, normal commits/nonforce publication, local static all, literal
hosted Source Boundary Lint + Web Lint(Node24), and manager guarded merge remain.
Python units RETIRED; integration INCLUDING callback SKIPPED24342. SQL/parser/
behavior/security/race/mutation/red-green/repetition/native-build/E2E/protected/
executable-QA/test-authoring proof UNEXECUTED/FOUNDER-WAIVED139429/430, never PASS.
Remaining K3 dispatch/native/control/supplements and K4–K6, genuine-agent revision/
fresh review/QA/CI/merge, two actual org defaults/override and backup-copy acceptance
remain on sole ROOT10693. No live migration/assignment/deploy/restart/enable/cutover.
<!-- /K3a result-owned queued bootstrap: TASK12003 / ROOT10693 step87 -->


<!-- Active coding contract: Founder THR139 seq640 / ROOT10693 step79 -->
## Active coding contract — agent-read subjects (seq640)

Founder THR139 seq640 supersedes the earlier seq559/562 coding content-serving
prerequisites and the historical K2b setup/mapping/source checkpoints below.
Those checkpoints and accepted artifacts/hashes remain historical evidence;
they do not require rebuilding their producers. Document contracts, native
permissions, F–J definitions/references and retained history remain in force.

Coding records repository identity, object format, immutable comparison base/head
and optional PR navigation. An eligible assigned agent reads code through its
existing authorized repository tools. Progression requires that agent's genuine
task/session/result, outcome and findings bound to the exact subject, with current
authority and independence. A descriptor/digest grants no access, inspection,
execution or merge authority. Unavailable access, a different subject or an
unassigned/inauthentic result refuses progression. Changed head requires fresh
independent review and QA; prior results and contributor/assignment/retry history
remain historical. Branch/PR navigation never identifies approval.

Reduced K2b on SAME draft PR1083 retains the fixed634-byte release import,
Founder predicate, original publication/admission/replay/current-authority and
complete template/history/cold/recovery/drain consumers. Import support now lives in
`_coding_import_support.CodingImportSupport`, extracted without a setup/adoption/
source prerequisite or expanded agent import authority. Draft setup issue/withdraw,
store adoption/mapping, source mint/refinement and their exclusive route/CLI/model/
contract/native entries are removed. Merged K1 stays dormant with its exact main bytes;
no daemon object read or content-resolution preflight is a coding prerequisite.
Rejected R2 private records, org fence and privacy projections are not implemented.
Keep bounded historical positive readers and malformed/orphan/foreign-data refusal;
reader retention neither restores a producer nor grants current access.

K2c separately supplies org role defaults, eligible repository scopes, per-work
implementer override, independence and pinned generation, not local-store custody.
K3 is the first atomic coding instance/carrier/development-task writer and ships
its own complete readers/recovery. K4 adds review/QA/revision with fresh exact-head
acceptance; K5 adds successful exact-head lint/static CI and guarded expected-head
merge/closeout; K6 adds operator entry/cutover. ROOT10693 retains genuine-agent
revision/re-review/QA/CI/merge, two-org defaults/override and backup-copy operational
acceptance. Coding remains disabled and runtime/security acceptance is missing.

No live migration, grant, provider allocation, deployment, restart, assignment,
cutover, cleanup or human trial follows. Python units are RETIRED; integration
INCLUDING callback is SKIPPED24342. SQL/parser/product/security/mutation/red-green/
repetition/native-build/E2E/executable proof is UNEXECUTED/FOUNDER-WAIVED139429/430,
never PASS. Independent FULL code review, same-final-head scoped SOURCE QA,
normal hooks/nonforce publication, lint/static checks and manager guarded merge
remain required. No new reader-only publication or replacement authority framework.
<!-- /Active coding contract: Founder THR139 seq640 / ROOT10693 step79 -->

<!-- K2c agent-read role defaults: TASK11987 / ROOT10693 step83 -->
## Agent-read role defaults and pinned selection (seq640)

K2c adds current executable-manager CLI POST/GET
the retired legacy Coding HTTP transport and
nonallocating POST the retired legacy Coding HTTP transport.
These reuse existing native task-session/Pause/publication admission, with
no bearer fallback, browser or remote connector reachability. CLI forms are
the retired legacy Coding command,
`mapping-show --org ORG --session-id CURRENT --json`, and
`role-select --org ORG --session-id CURRENT --from-file ABS --json`.
Keep the original file/key on transport loss; no automatic retry.
The route streams the bounded body outside authority/team locks. The service
alone acquires authority, then teams, then DB/binding ownership for GET, publish
and selection. Native checkpoints use DB-before-binding order; DB is released
before waiting for teams. This agrees with authority-first configuration writers
and agent-update bootstrap/compensation. After each awaited acquisition the
serving org/session/team is rechecked; native invocation, executable manager and
current policy are rechecked at the coherent DB boundary before private decoding,
current use and writes. No non-reentrant authority reacquisition is needed.

Canonical bounded64KiB `workflow-coding-mapping-command@2` has exactly
`format,operation_key,expected_generation,mapping`. Mapping has exactly
`release,roles,eligible_replacements,repository_references,authority`.
Release remains the imported fixed coding v1/digest; four roles are implementer,
code_reviewer, qa_engineer and agent_manager, each `{principal,team}` with
permanent active agent IDs, four distinct principals, at most16 eligible
replacements per role and no replacement collision with another default role.
Agent manager is an actual executable registered agent manager, never Founder.
Every default and eligible replacement must belong to that initiating manager's
own authorized team, including the actual selected implementer override. A worker
in another team of the same org refuses even with an identical repository origin;
shared membership/repository access grants no cross-team action. Original saved
role records validate this radius against their authentic issuer, native manager
team and captured snapshot; current use validates it again under current policy.
Previously admitted out-of-radius role records now fail closed as invalid history,
without rewriting bytes or using today's roster to invent historical authority.
Valid same-team history and separate historical custody formats remain readable.
Each of1..8 repository references is exactly
`{repository_id,repo_key,origin_digest,object_format:sha1|sha256}`. Existing org/key/
configured-origin identity and repository permission must agree for every role
and eligible replacement. No local-store adoption, Git/object/content/provenance
probe, dedicated setup/source capability, R2 record or inspection Boolean exists.

Append-only `workflow-coding-agent-read-role-record@1` uses the unchanged TEN J
mapping columns, with explicit org, full original command/digest, genuine issuer,
native complete admission snapshot, mapping and original timestamp. It has no
custody/adoption fields and never reinterprets historical mapping-record@1.
One existing admission transaction writes mapping, five-column admission and
original native `coding_source_admission` capture; complete cold closure precedes
COMMIT. Full command replay in the same org/principal/key namespace precedes
fresh generation CAS and returns original IDs with current disposition, without
recapture or grant restoration. Changed bytes conflict. New POST201/replay200,
GET200; malformed422, missing404, revoked403, stale/conflict/unavailable409,
corrupt-history500. Closed `workflow-coding-mapping-receipt@2` has exactly
`format,id,generation,mapping_digest,mapping,replayed,current`; current is
`{state:active|revoked,reason:null|Token}`. GET refuses currently revoked use.
After every await and in the writer, native current session/owner/ancestry,
Pause, full published policy and role/repository eligibility are rechecked.

Canonical `workflow-coding-role-selection-command@1` is exactly
`{format,mapping:{id,generation,digest},implementer_override:null|{principal,team},subject}`.
Only implementer may override, from that immutable generation's eligible set;
all four actual selected principals stay independent and current. Defaults and
all pinned history remain unchanged by selection. Later default updates affect
future default GETs; an older exact pin is selectable while current authority
remains eligible. Unknown pin404, mismatched generation/digest409. Subject is
existing `workflow-code-change@1`: exact repository reference/object format/full
base+head are required; branch/PR navigation carries no approval identity.
The closed response `workflow-coding-role-selection@1` contains exactly
`format,mapping,roles,subject,overridden,coding_enabled:false`. It allocates no
task/result/instance/carrier/run/stage/effect or entitlement, and proves neither
object existence nor actual inspection. Current complete storage still refuses
ALL coding runs/attempts/events; K3 must compose genuine per-work contributor
history before its first allocation, never trust caller-provided history.

Saved/native/current/public/CLI/template/schema(data=False)/cold/reopen/recovery/
drain consumers validate complete mixed old/new mapping prefixes and all TEN
original typed columns, own full admission/publication/native capture and original
command/generation identity. Unknown/malformed/orphan/foreign/gapped/conflicting
families refuse without repair. Shared bounded prefetch/native row/raw-byte/step
budgets remain; no per-family reset, schema-object filter, startup upgrade, old-byte
rewrite or empty reset. Old binaries may refuse this new saved record family even
though J DDL is identical: use compatible code, with no downgrade-readability claim.
Historical setup/mapping/source/import readers remain; new role records cannot
serve as historical custody/source grants. F–J definitions/references, document/
human receipts, native security/lifecycle mechanisms and dormant K1 are preserved.

This is SOURCE delivery only. Independent FULL review, same-final-head scoped
SOURCE QA, normal hooks/nonforce publication, local static all, literal hosted
Source Boundary Lint + Web Lint(Node24) and manager guarded merge remain required.
Python units RETIRED; integration INCLUDING callback SKIPPED24342. All behavioral/
SQL/parser/security/mutation/red-green/repetition/native-build/E2E/protected/
executable/test-authoring proof UNEXECUTED/FOUNDER-WAIVED139429/430. Coding remains
disabled. ROOT10693 owns K3–K6, genuine-agent rejection/revision/fresh review/QA/
CI/merge, two actual org defaults/override and backup-copy operational acceptance.
No live migration/grant/assignment/deployment/restart/cutover/trial renewal follows.
<!-- /K2c agent-read role defaults: TASK11987 / ROOT10693 step83 -->




<!-- K2b source producer checkpoint: TASK11918 -->
**Historical nonallocating coding source producer — ROOT10693, Founder139562/559/329/595/606.**
Agent-only loopback POST `/workflows/coding/sources?session_id=CURRENT` and
GET `/workflows/coding/sources/{authorization_id}?session_id=CURRENT` use the
existing current manager transport, without bearer fallback or browser/remote
reachability. CLI the retired legacy Coding command and `source-show AUTHORIZATION --org ORG --session-id
CURRENT --json` preserve one original file/key, with no automatic retry.
Canonical bounded64KiB `workflow-coding-source-command@1` is exactly
`{format,operation_key,parent_id,mapping:{id,generation,digest},action,work}`;
work exactly `{repository_id,store_owner,object_format,base,paths,commands}`.
Only import-release-coding, publish-coding-mapping and adopt-local-store source
actions mint here, within the current reusable U and all narrower parent edges.
Server derives genuine current task/principal/team/SID/manager_decision,
ordinary invocation/Pause/complete ancestry, callback absence and original
limits. Native owners and executor enforcement are composed unchanged.
The exact selected mapping/adopted store, source_rule/base_rule, executable
manager repository policy and action/path/argv intersections precede private
object work. Existing supervised adopted-store object machinery verifies the
fixed full base outside writers under one deadline; it returns no repository
content. Fresh native ALL27/ancestry/current policy checks repeat after awaits
and in the atomic writer. No timestamp exemption or counter refill applies.
A genuine immutable source P and its complete OWN five-column admission mint
atomically. Exactly one ORIGINAL source-phase capture retains all original27
source/ancestor/native session-start/invocation/counter/limit bytes; NULL result
and claim mean zero callback/carrier/task/run/stage allocation. Same-owner source
refinements obtain distinct own admissions while retaining the original
source_admission_id and capture. P/U/capture encodings and F–J DDL stay unchanged.
Private audit action coding_source_operation stores closed
`workflow-coding-source-operation@1 {format,org_slug,principal,authorization_id,
admission_id,session_id,command_bytes_base64,command_digest,created_at}` per mint.
This D1 operation metadata preserves each complete command/key/principal for
byte replay; it grants nothing and cannot replace an original capture.
Replay finds original bytes before fresh CAS/object work, returns original
identities/current disposition and never recaptures, reissues or restores grants.
Closed unsigned `workflow-coding-source-receipt@1` is exactly
`{format,authorization_id,admission_id,source_admission_id,operation_key,
request_digest,replayed,current:{state,reason}}`; current is active/inactive/revoked,
with a reason only for revoked. Changed same-key bytes conflict.
Mixed setup/import/mapping/P cold consumers share bounded native source/mapping
capture/operation inventory and the enclosing row/byte/step budget. Full positive
native-row equalities and unknown/orphan/duplicate refusal cover schema(data=False),
OrgState reopen, recovery and drain. The generic audit scan was removed per
THR-308 seq403.
Source expected_head remains NULL/own-development-output@1: it grants no arbitrary
head disclosure, review, QA, CI or merge. K1.resolve remains unavailable because
no genuine exact-subject read entitlement is produced here. Allocating source
callback/C0, run C1/C2, native heartbeat and attempt/control/effect producers remain
K3 and later units, not fabricated subjects/results/grants. Agent release import
and source-to-action use remain separate from these mint metadata operations.
This is an incomplete SAME DRAFT PR1083 source checkpoint, never a delivered
coding engine, operational grant, deployment or merge. Independent FULL review,
same-final-head scoped SOURCE QA and literal lint/static gates remain required.
Runtime/security/rollback guarantees remain UNVERIFIED, engineering_manager-owned
before operational acceptance. Python units RETIRED; integration INCLUDING callback
SKIPPED24342; SQL/parser/product/timing/security/negative/mutation/red-green/repetition/
native/build/E2E/protected/executable-QA/test-authoring proof
UNEXECUTED/FOUNDER-WAIVED139429/430. No live setup/adoption/grant/assignment follows.
<!-- /K2b source producer checkpoint: TASK11918 -->


## Historical K2b mapping publication/adoption checkpoint — ROOT10693 step70

SAME incomplete OPEN DRAFT PR1083 now includes the explicit nonallocating
mapping writer and every own saved/native/current/cold/public/CLI consumer.
POST the retired legacy Coding HTTP transport
accepts canonical `workflow-coding-mapping-command@1` with only
`format,operation_key,expected_generation,mapping`; mapping has exactly
`release,roles,eligible_replacements,repository_selectors,authority`. Each of
at most eight selectors is exactly `repository_id,store_owner,repo_key,policy`,
with policy `adopted-local-store@1`. No paths, URLs, proof flags or server
capsules are accepted. GET on the same path requires the same genuine current
acting manager binding, selects the latest complete generation and rechecks
current setup/role/store eligibility. Both return the closed six-field
`workflow-coding-mapping-receipt@1 {format,id,generation,mapping_digest,mapping,replayed}`.
POST is201/new or200/exact replay, GET200; missing selection404, malformed422,
revoked manager/scope403 and unavailable/stale/conflicting admission409.
CLI the retired legacy Coding command and `mapping-show --org ORG --session-id CURRENT --json`
use actual loopback session transport, without bearer fallback or automatic
retry. Preserve the original key/file after transport loss. Both routes remain
browser-excluded and native remote-denied on raw and normalized candidates
independently before credential lookup/forwarding.

Server selection derives the actual assigned executable team manager, task/SID,
unique native manager_decision session_start, real ordinary/v2 TaskInvocation,
Pause journal/generation, current tree admission and no own-SID callback.
PR-3a removes the former non-thread move-hold check from this selection.
Reusable M.setup roots authorize publication and each adoption separately for
its repository/action/store/format; neither roster membership nor a parsed
capsule grants permission. Fixed coding import and complete published role and
replacement eligibility are required; four contributors stay distinct. Empty
repository selectors require one unambiguous eligible setup; no arbitrary root
selection or empty grant becomes authority.

Configured primary stores are resolved server-side. A shared bounded no-follow
preflight checks custody, ordinary .git/config/object format/origin and object
inventory, refuses linked/indirect/symlink/alternate/promisor/shallow/replace/
graft/helper/unsupported stores, and executes no Git, hook, filter, credential,
fetch or clone. It derives server adoption-proof@1 and config/store identity.
After the await, repeat observation and compare before the SQLite writer, then
revalidate actual native authority/setup/current owner and generation in the
writer without filesystem/object work or awaits. Local adoption attests local
storage, not remote provenance or hostile same-UID/OS isolation.

One native admission transaction appends the exact ten J mapping columns,
complete canonical command/issuer/capture/M roots/adoptions/mapping bytes, and
its fixed original source-phase native capture. Full original task/ancestry,
unique session-start ID, actual invocation ID and admitted counters are retained;
result/claim/callback fields remain genuinely null. Final complete cold closure
precedes COMMIT; rollback preserves prior rows/ownership. Exact replay compares
org/real principal/key plus ALL original command bytes before fresh generation
CAS/adoption I/O, keeps original IDs and issues no work or renewed authority.
Historical validity does not establish today's permission. Complete positive
whole-row family matching covers mappings, original capture audit and all five
admission columns; orphan/foreign/malformed/unsupported families still refuse.
Central schema validation, also data=False, reopen/recovery and drain/downgrade
compose that same reader without recursive schema validation or ID exemptions.
Central non-audit shared-table scans first discriminate ordinary history
independently of coding-family accounting, including after mapping or queued
enrollment. Expected
coding keys only locate freshly acquired rows; they never authorize acceptance.
Coding candidates use singleton rowid keyset pages with explicit overflow refusal.
Before their bounded Python fetch, every selected scalar/variable cell gates its
original SQLite storage class and each TEXT/BLOB UTF8 byte length (including multibyte/NUL suffixes),
and the whole row must fit the remaining shared raw-byte and candidate budget.
Original typeof and a separate refusal sentinel preserve genuine nullable NULL;
invalid/oversized rows never become coerced, truncated or partial success.
One call shares8192 fetched candidates,32768 traversal steps and16MiB accepted
raw bytes across setup, mapping, original-capture and central selected scans;
per-value1MiB and mapping/setup inventories1024 remain upper bounds. Bounds may
refuse earlier; they do not bound total SQLite/process/decoded-object memory.
Complete expected mapping/own-admission/source-audit rows are derived once from
validated records, indexed only for lookup, then compared in full with exact
native types. Original capture inventory and required setup histories are cached
only within this coherent call. Direct history readers authenticate supported
audit rows; non-audit mapping rows still compare completely, without ID exemptions.
Unknown/orphan/malformed/duplicate evidence in these retained readers still refuses.
The SAME enclosing traversal allowance also covers selected coding metadata discrimination:
every structured node/member, duplicate pair and classified member string,
and malformed lexical prefix/member/whitespace/string/escape visits consume it.
Nested lists/objects and fallback after partial pairs-hook work never reset or
replace that allowance. Exhaustion refuses before a normal return, positive
admission. Ordinary non-audit shared rows do not spend this coding
allowance: decision prose mentioning workflow_start and noncoding org_config_write
sections remain ordinary. Coding settings scope is selected by config:coding OR
the decoded top-level section, preserving escaped/duplicate/malformed candidates
and the original1024 coding-publication limit. JSON-decoder/encoding internals,
total SQL/decoded-object/process memory and wall-clock work are not bounded by
this traversal or raw-byte accounting. Non-audit scans retain their discrimination
before and after mapping/start. The generic audit scan and watermark are removed
per THR-308 seq403, including their refusal and shared-budget charges. This source
correction is not behavioral/security verification.
Mapping/setup/import have no run/host tail; compatible J reader is always needed.
F–J SQL/reference bytes and all historical document meanings are unchanged.

Current K1 exact-subject disclosure still requires a genuine immutable subject
and selected entitled admission; the placeholder remains unavailable. SAME-K2b
remainder is source capability attenuation/current K1 subject selection and its
original source captures/current readers. K2c–K6 remain per delivery-map; K3 is
the FIRST run writer. No task/run/stage allocation, live setup/mapping/adoption,
migration/deploy/restart/cutover or retired trial execution is authorized.
Python units RETIRED; integration INCLUDING callback SKIPPED24342; SQL/parser/
product/timing/security/negative/mutation/repetition/executable QA proof remains
UNEXECUTED/FOUNDER-WAIVED139429/430. Source assertions/lint are no behavioral,
security or test-authoring PASS. Fresh independent FULL review then same-head
scoped SOURCE QA and manager disposition remain required. Keep PR1083 draft,
unmerged and incomplete until the genuine SAME-K2b remainder is delivered.


## Historical K2b fixed coding release import checkpoint — ROOT10693 / Founder139562/559/329/606

Manager step68 extends SAME incomplete draft PR1083. This source checkpoint adds
explicit fixed release import and its own historical/current/public/cold readers;
setup-only descriptions below retain their original checkpoint meaning. K2b
remains DRAFT/unmerged until mapping/adoption/current K1 and source attenuation
with actual nonallocating task/SID/invocation/Pause/ancestor capture producers and
all their own readers are complete. First coding-run writer is K3, not this unit.

POST the retired legacy Coding HTTP transport uses the
existing Founder human predicate and current native authority admission. It takes
only canonical UTF8 `workflow-coding-release-import-command@1` with exactly
`format,operation_key,expected_current_version`; the selector is INTEGER 0..1 (only0 can create the fixed version1) and
the stable key is 1..128 token characters. The full command is at most1024 bytes.
No query/body actor, task, SID, namespace, definition, gate or pin selector is
accepted. The server selects the exact634-byte packaged coding.v1 resource,
SHA256 `6ee02be98738d3c95fe584b165abe07d0dbef66e510133c117ee0d62c953cad8`,
namespace `release/happyranch`, template `coding`, version1 and pins
`workflow-coding-compiler@1`, `workflow-coding-validator@1`, `release-input@1`.
Human import creates no task/SID/result and does not require an invented machine
grant. Manager import remains unavailable until genuine source attenuation and
nonallocating admission producers ship on SAME K2b; identity/setup alone is not
machine authority. Existing org/team publication grammar remains unchanged.

CLI the retired legacy Coding command
sends the complete original file once with existing human transport; keep its
original key/file after transport loss. `release-import-show --org ORG --json`
uses GET on the SAME path. Both return a closed
`workflow-coding-release-import-receipt@1` with exact identity/version/admission
IDs, operation_key/request_digest/replayed, current `{state,reason}`, and the
unchanged disabled release projection. POST is201 for initial import,200 for
exact replay; GET is200 and never writes. Current state is admitted/unavailable,
not coding readiness. Entitlement precedes private decode; absent import is404,
invalid command/query422, stale admission/duplicate import/conflict409, corrupt
history/resource500, missing resource503. Both import methods are CLI-only,
browser-excluded and native remote-denied for raw and normalized paths
independently, including prefixes, one decode, literal query split and one final
slash. The original catalog GET remains write-free and enabled:false.

Resource I/O/reference construction/discovery occur outside writer locks; after
waits the real Founder and current native capture are revalidated. One native
admission transaction inserts existing draft/version/identity/version-link/
publish-operation/admission rows and validates complete cold closure before
COMMIT. `author_principal`/`published_by` retain equal typed canonical import
provenance `{format:workflow-coding-release-import-provenance@1,org_slug,publisher,
command_bytes_base64,command_digest,admission:{record,capture},created_at}`;
publisher is the actual Founder provenance, never a synthetic task principal.
The original command and native capture bind every row, exact resource hash/pins,
all five native admission columns and complete original publication/profile
journal. Ordinary document provenance is unchanged. Exact replay precedes fresh
CAS, returns original IDs, changes no authority pointer, and separately reports
current policy loss. A different key cannot create version2 or another import;
changed bytes under the same key conflict. Missing package I/O can hold a fresh
import while exact saved replay remains readable. Any partial/foreign/malformed/
extra/orphan/incorrectly typed relation refuses; failures roll back all new rows.

The existing-layout installer retains its Database lock and transaction ownership.
Complete J/inventory/mapping/queued/source/data=False/full FK/domain checks remain.
The generic audit scan and watermark publication were removed per THR-308 seq403.

Central J validation, including validate_data=False, source-data validation,
startup/reopen, recovery pre-legacy discrimination and drain/downgrade all consume
complete immutable import closure; no ID exemption or compiler-pin-only admission
exists. Saved history is independent of today's permission. Ordinary template
listing includes the shared org-local imported release and exposes only actual
publisher provenance, never private capture bytes. Exact release store get and
low-level version readers validate the complete import and J before returning;
the public selected receipt is the dedicated GET/CLI above. Import cannot bind
an activation or document binding: unsupported code execution continues to refuse.
F–J SQL/independent references, create-org I, generic Database/runtime-audit,
K0 disabled readiness and unavailable K1 current resolution remain unchanged.
No startup/catalog import, mapping/P/run/attempt/event/receipt writer or live
operation is added. No schema, authentication, credential, shared transport,
permission, callback, hook or dependency mechanism changes follow.

Python units RETIRED; integration INCLUDING callback SKIPPED24342. SQL/parser/
behavior/security/negative/mutation/repetition/executable-QA proof is UNEXECUTED /
FOUNDER-WAIVED139429/430. Native assertions are retained source, not executed
coverage. Lint/static checks and inert OpenAPI inspection do not prove behavior.
Fresh FULL independent final-head review then same-head scoped SOURCE QA return
to SAME sole ROOT10693. No maker approval/QA/merge or complete K2b acceptance.

## Historical K2b first setup producer checkpoint — ROOT10693 / Founder139562

Manager step65 and THR139seq595/596 select **one K2b draft PR**, continuing
merged1082. Each writer ships its own complete saved/current/native/cold readers;
future run/stage readers are required with their corresponding writers. Earlier
K2a1/K2a2 sections below are historical checkpoint evidence, including their
then-current empty-only/no-producer and all-future-readers-first descriptions.
They do not impose another reader-only publication or change accepted encoding.

This checkpoint supplies Founder setup ISSUE/WITHDRAW, selected GET and exact
replay. POST `/api/v1/orgs/{slug}/workflows/coding/capabilities` accepts only
canonical UTF8 `workflow-coding-capability-setup-command@1` with exactly
`format,operation_key,setup_key,expected_authorization_revision,mode,scope`.
Issue scope fixes repository, actual published manager/team and configured store
owners, finite actions/path/argv maxima, source_rule and base_rule. Empty path
or command scope grants none. Withdrawal requires null scope and genuine prior
issue; its new immutable issuance is an inactive tombstone. No body identity,
agent session, bearer forwarding, query parameters or automatic retry is allowed.
Existing `_require_human` derives the Founder principal on the server.

CLI the retired legacy Coding command
uses existing human transport and preserves the full original canonical command.
GET `/api/v1/orgs/{slug}/workflows/coding/capabilities/{setup_key}` returns only
the selected closed `workflow-coding-capability-setup-receipt@1`: original
IDs/revision/key/digest/replayed plus current active/inactive/revoked disposition.
Both endpoints are CLI-only/browser-excluded and native remote-denied; denial
checks raw and normalized candidates independently before forwarding. No shared
normalizer, credential or permission semantics change.

Setup records require compatible complete J. Every native admission's five
columns, original Q/issuance bytes, full snapshot/profile mirror/publication
journal, contiguous revision prefix, unique setup/operation/admission identities
and exact latest pointer are checked. One native admission transaction inserts
admission/revision and CAS-updates the pointer; failed validation rolls all back.
Discovery and independent whole-native schema reference construction precede
transactions; final admission uses captured data with current authority checks.
No file/object I/O or await occurs in the writer. Replay compares full original
bytes before fresh CAS, changes no pointer/revision, and reports original IDs
with current inactive/revoked state after withdrawal/replacement/policy loss.
Cold-valid history never establishes current authority or action permission.

Central J validation (also validate_data=False), reopen, recovery's pre-legacy
boundary, drain and downgrade recognize exactly complete setup closure. All
mapping/source/P/run/attempt/event/receipt coding families remain categorically
unsupported; malformed/duplicate/orphan/foreign values refuse. F–I/J DDL and
independent references stay unchanged; create-org remains I, startup never
upgrades, even empty J requires compatible code. Generic Database/runtime-audit
remain workflow-free. K0 stays disabled and K1 current resolution unavailable.

**K2b remains incomplete and DRAFT/unmerged.** SAME-PR mandatory remainder:
explicit fixed release import; mapping publication/local-store adoption/current
K1 resolution; source attenuation and genuine nonallocating task/SID/invocation/
Pause/ancestor capture producers, each with complete own current/native/cold
consumers. K2c owns role defaults/overrides/fresh J; first run writer is K3;
K4/K5 own revision/QA/CI/merge closure, K6 operator entry/cutover. No live setup,
grant/adoption, SQL fixture, deployment/restart/migration/assignment, provider/
browser/native build/ad hoc E2E or retired trial execution follows source work.
Python units RETIRED; integration INCLUDING callback SKIPPED24342; SQL/parser/
security/negative/mutation/repetition/behavior/executable QA UNEXECUTED/
FOUNDER-WAIVED139429/430. Lint/static evidence supplies no behavioral PASS.
Fresh FULL independent review and same-final-head scoped SOURCE QA return to
SAME sole ROOT10693. No setup-only merge or complete K2b acceptance is claimed.


## Retained preparation and launch admission

`OrgState.load` retains the org-owned `team_move_operations` compatibility table.
`install_team_move_schema` validates the existing layout/history and org identity,
creates only the frozen literal table when absent, and validates before COMMIT.
The active-row startup refusal is removed with the online operation/recovery
surface. The release schema digest is unchanged. The accepted
`--reader-guarded-start` launcher flag is now inert. PR-3a removes non-thread
task/job/dream/wake/schedule/workflow and profile-writer move-hold checks. Shared
Pause, identity, retry and native cleanup ownership remain. PR-3b also removes
ordinary participant/session-write, reply-delivery claim/probe and scheduler
redelivery move checks, plus dead move-only projection/publication APIs.
Reserved readers remain in Founder abort/attestation and callback/uncertainty
settlement, delivery-release permission/recovery, the archived-thread retry chain
and nightly disk-sweeper native writer/layout/hold gates. No live state, audit
history or stored move row is rewritten.

C2 freezes thread retry initialization explicitly, including EMPTY
budgets. New initial/fallback/nudge phase initialization is distinct from a
frozen zero budget; deferral/reentry cannot replenish it. Old missing facts keep
their original history interpretation but refuse ambiguous new retry/reentry
with `team_move_thread_retry_initialization_unknown`; no history is backfilled.
Manage-agent retains team/role and cannot transfer agents.

Historical task attribution remains separate from current launch eligibility.
PR-3b removes the unused move-only task/workflow closure census. New execution
still requires a current executable owner. Strict saved history, native identity,
Pause and cleanup ownership remain; no historical record, team, callback or
binding is rewritten.

The SAME INTEGER thread invocation/agent/SID preparation owner spans native
materialization, integrity, repository refresh and launch-spec/cache preparation,
including helper-internal omissions and caught failures. Such uncertainty appends
the existing sticky `failed_cleanup` fact BEFORE ordinary failure settlement;
backend preparation/cleanup and native workspace/cache failures retain ownership.
Later success/callback/terminal state cannot erase it. Serializer, audit COMMIT,
strict history reader, restart/reentry and census preserve that fact, independently
of frozen EMPTY/nonempty retries. Ordinary stale-claim/agent/breaker or missing
launch-seam refusals before effects retain their native no-effect disposition;
returned failure alone never proves compensation. No new schema/journal/backfill
or generic producer identity is introduced. All behavior remains UNEXECUTED.

Ordinary tasks carry their SAME native TaskInvocation/task/agent/runtime SID
through materialization, integrity (including retries), package omissions,
repository refresh, attachment writes/cleanup, task scratch and builtin/custom
cache/workspace setup. Safe deferred ownership becomes durably `prepared` before
preparation resumes; this never clears existing uncertainty.
Preparation failure sets the existing local reservation cleanup flag BEFORE the
fallible strict Pause save/COMMIT, then retains `execution_unknown`/`unknown` in
the admitted journal. Terminal/callback/quiescent later attempts and safe unrelated
worktree cleanup cannot clear it. Settlement persists that fact before release;
failed saves retain local ownership and original plus persistence errors.
Restart treats unclosed task `prepared` entries as unknown, including terminal
rows and prepared recovery/retry owners; absence of first launch is no proof of
preparation cleanup. Unknown deferred entries cannot authorize a fresh launch.
Native pre-effect source/artifact validation, repo-scan and missing launch-seam refusals
retain their no-effect disposition. Repository refresh also refuses before pull
on detached HEAD or missing/unusable/unreadable upstream; skipped repos stay false
and warn of stale source. An executed refresh failure/timeout/exception whose
original preparation cannot close retains uncertainty, including recursive partial effects;
equal HEAD/branch/porcelain summaries never prove no effects. Read-only upstream
lookup is admission only, not a remote-state lock. All observations/pulls share
one 30-second batch deadline. New-work admission (including discovery/lease waits)
ends at 18 seconds; running Git is stopped at 20 seconds. The remaining ten
seconds cover up to 2.25 seconds of kill/exit capture, ONE database stall of up to
five seconds at any command or closing step (the in-process lock or SQLite writer
lock), up to .5 seconds of SQLite admission margin, and 2.25 seconds for other records.
Within that allowance, original end/closure records complete and launch proceeds
with incomplete repositories false/stale. A stall of ten seconds or more at a
command end, or any unproven end, still refuses. One stall between five and ten
seconds, or several stalls, may close only with complete original proof;
otherwise launch refuses. Final validation and consuming waits use the original
hard deadline after stop; no running command gains that extra time. Thread/dream/
wake/Todo await off-loop refresh under the SAME native preparation-effects scope,
joining its worker before cancellation propagates and settlement runs. Timeout
never certifies process-tree quiescence; existing unknown owners remain sticky.

Synchronous startup retains every positively loaded handle before selectors or
reconciliation can fail. With both coordinator bindings retained, complete
startup classification/recovery and dependency synchronization precede eligible
selector initialization. Classification is renewed after selectors and before
returning the unpublished state, including a selector publication that leaves
an ordinary prepared journal or native uncertainty without raising. Dynamic add
prepares its unpublished dependencies before selectors, then recaptures and
validates them again under the final attachment leases before runnable insertion.
A narrow startup-held inventory preserves original objects and diagnostics while
ordinary lookup and producer snapshots expose only
runnable attachments. Profile readers, identity/drain preflights and shutdown
include both inventories. Dynamic add refuses a retained held slug and never
constructs a replacement to clear it. An idle local DB close does not settle an
external ordinary writer or its durable UNKNOWN evidence.
Initial failed loads absent from usable custody are kept in a separate monotonic
slug/root map. Coherent healthy orgs can serve and admit while startup alone
synchronizes their local mirrors under exact org fences/profile flocks. Unknown
loaded evidence and returned-held attachments retain conservative holds; no
profile operation group recovers while an initial load is missing. The map
refuses global profile changes, consumer writers and dynamic attachment, including
future names and empty spans. Both runtime POST endpoints refuse same/different
roots with `profile_consumer_unloaded` before registry, directory or close effects.
Repair/removal/retry cannot discard the active coordinator's map; clearance needs
a separate process startup. Ordinary shutdown remains available.

Startup holds an org when its native writer history has any non-`settled` record
or an ordinary publication journal is active, subject to two bounded exceptions.
The THR320seq477 historical sweep record (`historical_disk_sweep`) is exempt when
`unknown`, publisher `disk_sweep`, empty agents AND teams, and absent from the
mounted native owner's live writers. The nightly sweep only changes workspace
scratch and worktrees, never startup's publication inputs. The org load check and
the profile coordinator's `reconcile_startup` classification apply the same
historical-sweep predicate.
The profile-remove exception accepts only an `unknown` record from the exact
production publisher `profile:remove_runtime_executor_profile` or
`profile:remove_adapter_entry`, with empty agents AND teams and absent from the
mounted native owner's live writers. While removal is in flight, the local active
journal must be the same `forward_recovery_required` remove invocation's prepared
profile-coordinator journal with a valid original publication binding. Coordinator
reconciliation additionally validates the complete original same-profile group,
every captured mirror in `forward_recovery_required`, and every original
publication binding. Startup defers synchronization of that component to explicit
rebind; its fence remains until the existing finalizer publishes the coherent
closure.
After finalization, both startup callers also exempt the record when no journal
is active and exactly one installed (`cache_installed`) journal in the namespace
has publisher invocation exactly `profile-coordinator:<coordinator_invocation>`
for the single `published` remove. Later ordinary installed journals do not
invalidate that evidence; a missing or duplicate matching journal retains the hold.
Since the native record has no operation ID, the org must have exactly one remove
operation in total. Its creation timestamp must fall strictly between
the specific writer's timezone-aware ACTIVE and UNKNOWN audit timestamps, in audit
ID order. Those two validated records must be the entire history of both remove
publishers. Another attempt (including a settled or operation-less writer),
duplicate/missing evidence, tied/invalid timestamps or a non-bracketing interval
fails closed. No nearest-time match or historical rewrite is used. The finalized
case needs no rebind adoption or deferred synchronization:
there is no prepared fence left to resume. Other unsettled writers, active ordinary or
mismatched journals, mixed-profile invocations and partially forward groups retain
their holds. An unavailable native owner keeps every record blocking. Both
exceptions preserve UNKNOWN history; neither settles or clears the native record.

Whole-runtime construction records its actual candidate on the original caller's
owner before later fallible work. Both normal startup and runtime replacement
preserve the first error through unwind, execute independently owed safe closes
once, and retain exact failed/unknown handles and actual secondary errors. A
partial old close or failed loaded candidate leaves replacement incomplete:
`attachment_retiring` continues through route finally, `get_org`/producer snapshots
expose no retired originals or failed candidate, and stale native objects refuse
admission. No rollback, second constructor or retry of a failed close is implied.
Successful adoption transfers the full held inventory and binds profile capture
and hold callbacks to the adopted actual state. Startup recovery/enqueue stays
synchronous, before serving, and visits runnable orgs only.

The four async runner entrypoints retain a private org lifetime through native
finish (including failure), beyond the refresh Future. Org unload refuses active
runners and fences detached instances against late starts. Runtime registration
(including the same root) and /runtime/use preflight ALL old orgs for tasks,
runners before any close or registration/activation effect.
Shutdown refuses runtime replacement before construction; idle replacement closes
and fences every retired instance before publishing new OrgStates. A busy later
org leaves earlier orgs open, with busy refusals mapped to409. Native task queue
work also holds the original OrgState/DB through preparation, run_step outer
settlement, heartbeat teardown and the SAME returned worker owner's retirement.
Every submitted future is tracked before a cancellable await; consumer cancellation
cannot retire an active run or redirect late work to a replacement with the same
slug. The retained drain_sync entrypoint uses this same ownership path.
Shutdown fences queue, runner and attachment admission before draining, preserves
host SHUTDOWN before producer cancellation and retains the existing async-runner
join. Queue stop owns its join across repeated waiter cancellation; its bounded
native drain timeout reports incomplete and leaves obligations and DB-close
barriers intact. Future failures/cancellation or failed retirement retain those
barriers, never certify idle or clean shutdown. Org close/unload and all-org
close/runtime reconstruction refuse native users before closing; unpublished
construction failure has no admitted native queue work. The signal handler never
closes DBs and reports nonzero unless the shared close path positively completed,
including when Uvicorn re-emits a signal. No timeout establishes quiescence;
failed persistence retains native uncertainty. External KILL/OOM or termination
past launcher grace remains crash uncertainty; this prevents new post-close
writes when retirement succeeds, not historical recovery or kill survival.
Existing retry/recovery IDs, frozen budgets,
INTEGER callbacks and authority-v2 are preserved. No new persisted field/journal, history
backfill, compensation or clearance writer is introduced. Behavior UNEXECUTED.

The serving lifespan owns one dormant private cleanup-diagnostic coordinator.
Only the real Uvicorn Server adapter signals it after successful ASGI/listener
startup returns with started true and no requested exit. Early port/PID files,
health probes, pre-yield scheduling, maintenance and ad hoc lifespans never start
acquisition. Signalling schedules work only; diagnostics never gate readiness.
Initial org count is checked before enumeration: empty/over-eight/missing context
is unavailable/incomplete. Tokens bind the actual serving state/runtime, canonical
org/DB paths, OrgState/Database/supervisor/tracker references and distinct local
attachment generations. Dynamic attachments and reconstructed runtimes remain
unsupported; no substitute registry or historical process proof is inferred.

One off-loop serial pass uses `Database` and strict `ThreadAdmissionStore` replay,
sharing a budget fixed at readiness: 3s,8 initial contexts,64 owners,1024 fetched
rows,4MiB,256 statements,5M VM steps, including closing comparisons. Native
lock/busy waits are at most25ms, batches target50ms, progress samples1000 VM
steps and record length is capped before allocation. Refusal/missing/malformed/
conflicting/moving evidence stays incomplete. These cooperative limits prove no
hard wall/RSS bound, global snapshot, process/effect closure or absence certificate.

A separate org diagnostic guard registers before executor submission and captures
THAT returned future before any cancellable await, including queued work. Only
positive native return with safe cursor/settings restoration and coordinator
settlement releases it. Cancellation, uncertain submission/return, failed
restoration and drain timeout retain the guard/DB. Detach/same-root reconstruction/
switch capture and revoke under orgs_lock, drain outside locks, then renew exact
map/runtime/org identity and all existing busy/hold preflights before any close or
registry/activation effect; races refuse409. Org removal joins only its own
diagnostic obligation; unrelated org diagnostics do not block it. Refused
operations never restart a revoked pass. OrgState.close revokes/refuses diagnostics independently of runners;
close_all independently revokes/joins/checks before DB closure. Lifespan revokes
before its first shutdown await and retains A's admission fence, host SHUTDOWN,
runner/queue joins and no-clean-success on incomplete drain. Direct/re-emitted
signals still close no DB; KILL/OOM remains crash uncertainty.

Publication rechecks the same serving objects and attachment generation; stale
results are discarded. Only selected-history agreement is reported. Labels are
process_attempt_unknown, effects_unknown, completion_unrecorded_or_unknown,
evidence_incomplete, context_unsupported, and (only for matching prior/final facts
with every recorded attempt settled/quiescent) late_producer_failure_after_recorded_attempt_quiescence.
producer_settled alone is insufficient. No affirmative whole-cleanup fact exists,
so final_bookkeeping_write_failure remains unreachable. Jobs remain uninterpreted
blockers; no release/recovery/mutation follows. Existing daemon logging emits one
summary and at most16 whole owner records, each at most2KiB UTF8 and32KiB total
message bytes including summary. Oversized whole records are suppressed and output
marked incomplete; identities are never shortened. Only bounded exact native IDs,
audit prefixes/journal generations/digests, status/reason/coverage and counters
are projected, without credentials/raw payloads/errors/model text/cleanup suffixes/
argv/environment/private paths/object IDs. Logging failure neither fails serving
nor retries diagnostics. Runtime/SQL/timing/cancellation/crash proof UNEXECUTED;
integration INCLUDING lifespan/SessionTracker/callback SKIPPED24342, units RETIRED.

C1a/C1b private thread-delivery release source (THR317 seq25/34, ROOT12084)
has a dormant service bound to the actual initial app/state/runtime/org-map,
org/DB/path, supervisor/tracker and attachment generation. Only actual successful
ASGI/listener startup admits it; construction/readiness performs no operation or
selection. Native preview/show and the sole `release_exact_thread_delivery`
human transaction have no ACTIVE HTTP/CLI, startup, reaper or automatic caller.
THR-357 adds a separate narrow proven-lock startup release; its exact predicate,
append-only daemon record and refusal rules are in the maintained
[lifecycle contract](contracts/runtime-lifecycle.md#narrow-previous-boot-thread-release-thr-357-fix-1--1136).
The human command/confirmation/serving authority is unchanged.
Temporary, dynamic, custom, replaced and missing contexts refuse. Neither
ambient credentials nor caller proof flags enable mutation. Proof-backed release
is unavailable. The approved human risk override requires exact preview, stable
org-wide key, canonical command and explicit confirmation of late producer/session
writes, overlapping work, repeated external effects and missing owner/process/
effect closure. This source supplies no live-use, deployment or restart authority.

Startup and archived-thread resume cutover share a lazy, fully materialized
release view and common lifecycle-family decoding only within one transaction's
mutation-free segment. Unbuilt differs from proven-empty; every write invalidates
both views and selected conclusions. Initialized pairs still pass evidence and
permission checks before the no-op shortcut. Common sibling shape/size/duplicate/
org/thread/audit-owner checks remain complete; selected initial/append/native
agent/session histories replay on demand in caller order. Ordinary absent history
remains None, distinct from bounded release missing/orphan/1024-row refusals.
Permissions, live owners, holds, recovery, Pause, effects and raw census stay fresh.
Terminal status alone is unsafe: callback consumption can precede cleanup, and
settled=true/quiescent=false or sticky failed_cleanup retains unknown. Pending
preservation still uses the stricter retry/deferral/live-owner predicate; nonpending
history must be producer-settled and known before it stops preserving. Other
callers reread normally. This is full common decoding with lazy selected replay,
not unsettled-only pruning or lifecycle clearance. A legacy triggering_seq0 write
followed by another participant's native_delivery_range refusal rolls back the
whole cutover, without reusing the prewrite view or changing resume's prior commit.

The append-only version1 `thread_delivery_release` companion retains real thread
scope/permanent agent meanings and literal lifecycle-v1/unknown/retry history.
Complete bounded five-column and native readers bind source prefix, original and
optional genuine INTEGER replacement; invalid/foreign/orphan/duplicate/future or
incomplete evidence refuses. Only that obstruction's delivery interpretation can
change. Saved-prefix drift or late ORIGINAL lifecycle revokes current permission;
legitimate replacement history and the operation's own suffix preserve committed
history. Native recovery/runnable/reserve/claim, arrival/settlement, exchange
catch-up and separate probe republication share this interpretation. Raw host,
move/Pause/drain and diagnostic census remain blocking. A pending started REPLY
uses one interruption/slot-CAS/covering replacement commit without advancing ack,
resetting breaker/lease/held state or adopting old retries. Terminal history gets
no replacement;15402 gets no second catch-up. Unknown COMMIT requires strict
same-key readback, never remint/rekey. Old-reader/mixed-version operation and
downgrade after use are unsupported. Cooperative 3s/1024-row/4MiB/256-statement/
5M-step budgets include closing reads; exhaustion is unavailable, not absence or
a hard wall/RSS guarantee. C1-13 activation and C2 task-tail remain deferred;
12044/10693 remain unrecovered. All behavior/SQL/locks/races/cancellation/crash/
security proof is UNEXECUTED; integration INCLUDING callback is SKIPPED24342,
Python units RETIRED. Only lint/static evidence and independent full review plus
same-final-head scoped SOURCE QA can be attributed to this slice.

C1-13 dormant adapter source adds an UNMOUNTED four-handler router and an
UNCALLED `threads.register_release` with capability/preview/apply/show handlers,
private request custody and four client methods. Existing `threads.register`,
app mounts and serving owner stay unchanged: no supported installed release
tool, external_adapters_available=false and proof_backed_available=false.
Future request metadata derives from native strict DTOs. Original streamed UTF8
JSON is limited to16KiB before normalization; query/execution bindings refuse.
Bounded32KiB closed results/errors preserve committed=false/null/true and
no-store even on dependency errors; no synthesized202 or absence on failed read.
Preview/full-command digests are distinct. Explicit four-risk confirmation and
positive no-follow same-UID0600 file/0700 private-directory fsync/readback/close
custody precede exact-byte POST. Failures preserve bytes/key. Transport loss
allows at most one same-key GET and never another POST/rekey/poll; show never
publishes. Shared bearer/same UID cannot establish exclusive human presence.
Disconnect leaves native lifetime/outer retirement with the existing owner.
Fixture/native-denial/mount/registration activation remains HELD: the six shared
Web/Swift reader cases lack attributable RED/restoration/GREEN, with no waiver
or execution allocated. C1-13 public delivery and C2 remain pending; all adapter
runtime/security/custody/HTTP/CLI proof is UNEXECUTED, never test-authoring PASS.

C1b registers each operation and org native lifetime before submission, captures
every returned future before a cancellable await and owns outer retirement after
disconnect. Positive native return, rollback/settings restoration and outer
settlement alone discharge that guard. Revoke closes loop intake first and takes
only its C leaf for at most25ms; timeout is incomplete and bars host shutdown,
detach and DB-close fallthrough. Remove/all-close/runtime switch/direct org close
independently require positive C idle and renewed attachment/busy/hold checks.
Final order is move -> DB -> controller -> residue -> tracker -> C leaf -> the
existing COMMIT. All SQL inventory/decoding finishes before owner guards; only
COMMIT occurs inside, with reverse release before rollback/readback/notification.
The original3s budget starts before submission, includes both observation passes
and native+SQL work within5M steps. Under actual owner locks, built-in maps over64
refuse before iteration; each pass reserves n+1 rows,2048*(n+1) raw bytes and4096
native units per record/completion. Any residue/unhealthy measurement, relevant
retained ownership/binding/preparation or outstanding native writer blocks.
Org-level unresolved move/Pause controls conservatively refuse; no task root is
inferred from thread text or tracker absence. Fresh guarded CURRENT facts and
existing admission/release counters detect observed changes, without certifying
invisible historical tracker/residue ABA or old process/effect retirement. After
commit, independent current eligibility permits only SAME-token put_once through
the existing queue; notification loss never rolls back, remints or reapplies.

Adapter removal translates only `ProfileCoordinatorError` from its coordinator
span to HTTP409 with `detail.code`. Unrelated exceptions keep their existing
handling; removal, audit and compensation stay with the native adapter-store owner.

## Shared C1–C3 preparation ownership

Task allocation/claim and final launch no longer check the move hold. Shared C1
preparation and final Pause/host commitment retain executor permission enforcement. Permanent agent
identity comes from trusted task ownership and survives host retries. Causal
task/workflow closure and actual retry/callback/cleanup ownership participate;
unknown quiescence stays reserved. Manage-agent retains team/role and cannot
transfer or demote agents. Preserve histories/IDs/paths/permissions and Engineering
routing. The online operator and D operation/recovery are removed.
Shared preparation refusals propagate through the inner launch handler to the existing
pending-work owner without task failure, parent wake, followup or callback consumption.
Frozen schema validation remains separate from task admission. Direct 429 and
supervised passthrough retries preserve each returned uncertain attempt as a separate
Pause journal/reservation blocker; the next actual attempt keeps the original retry
budget, session and enqueue age and rechecks durable admission before FIFO/commit.
Provider return never proves containment. Durable Pause attribution remains through
workflow reconciliation and the actual outer cleanup batch. Its explicit disposition
distinguishes safe no-action/preservation from halted, unreaped, action/report failure
or unknown teardown; uncertainty retains the exact task/session owner and cleanup
facts, without changing the normal terminal result or expanding cleanup authority.
Retry attribution uses the existing entry id, task/agent/SID, owner identity,
fingerprint, generation and retry fields; the retained reservation adopts that
entry id only after journal COMMIT. The closed Pause journal format is unchanged.
Failed-tail diagnostics append to existing `cleanup.suffix_lines` within its
65536-byte UTF8 allowance, preserving earlier lines; excess new diagnostics are
explicitly truncated and logged. `execution_unknown` retains ownership independently
of diagnostic capacity. These lines are diagnostics, never quiescence proof or
permission to replay an unknown entry. A refused save retains failed ownership
and propagates unless an original exception is already unwinding; then that
original exception carries the settlement failure note and log. Every collected
outer-tail owner is visited even if another settlement fails.

C2 now reserves trusted thread/participant/INTEGER invocation/SID ownership before
preparation, then composes final claims and launch with the short gate, DB and
host terminal ordering. All purposes and actual host/direct429, eviction and
bounded-nudge paths participate. The existing thread audit owner stores strict
bounded append-only attempt/deferral evidence; no schema or task-Pause format
changes. Unknown prior retries stay blockers after later clean outcomes.
Reserved callback/settlement readers still require the captured actual running
owner under WAITING; they grant no new launch entitlement. The unused move-only
capture/drain entrypoints are removed. Queue dedup spans queued/in-flight work;
typed deferrals release
notification ownership, and complete durable runnable discovery/redelivery keeps
pending tokens/ranges/probe/catchup obligations intact. Native thread recovery
and raw reapers preserve held/C2-owned history. A pending receipt whose
producer settled without deferral or unknown cleanup and has no live owner
takes ordinary daemon_restart recovery; a shutdown cancellation after every
attempt settled quiescent records no failed_cleanup. Ordinary participant/session writes
no longer consult the move hold; native transaction and identity checks remain.
The unused move-only census/drain/post-release entrypoints are removed. Reserved
recovery, callback/settlement and delivery-release permission readers remain.
Behavior remains UNEXECUTED,
integration SKIPPED24342; no new product tests/fixtures or activation authority.
Native archive admission no longer checks the move-only participant-write hold.
Delivery discard, BOOTSTRAP reaping, status, participant resets, audits and the
archive system message retain their single DB-owned transaction. Native refusal
leaves obligations/history unchanged; transcript files/events follow COMMIT.
Authentic provider eviction audit and compare-and-clear of the attempted stale
SID commit before fallback phase selection/admission. Only the actual live
producer's durable launched/settled initial attempt can record that observation
under a winning hold. Its actual owner validation and reserved callback/settlement
checks remain; ordinary participant/session-write move guards are removed.
Watermarks, delivery ranges/tokens and runtime SID are retained;
unknown cleanup remains a blocker. Deferred re-entry cannot reuse the evicted SID.
These archive/eviction/re-entry behavioral observations remain UNEXECUTED.

Dream/wake/schedule/job creation, claims and launch no longer check the move hold.
Shared C3 admission registers native source, permanent org/agent and owning session,
rechecks identity/claims and retains original retry budgets/SID/enqueue age on safe deferral.
Pending work stays native; recurring schedule occurrences retain distinct
history. Existing queue/timer release seams deduplicate redelivery; reapers
preserve lifecycle-owned uncertainty. The unused move-only C3 causal census is removed. Native lifecycle and writer
history readers remain; terminal rows or missing trackers never prove cleanup. Native profile/workflow,
roster/name/settings/skill/policy/cleanup writers reserve affected IDs and
membership, keeping their original synchronization and journals without a move-hold
check. Only a proven no-op cold naming load omits its interval under Decision 4
above. The nightly disk sweeper retains its separate native hold gate.
Strict bounded version1 producer/writer audits append in existing audit_log;
earlier uncertainty survives later clean outcomes. No extra table, permission
or auth change. The online move/reset/publication service is removed;
Shared C3 admission and native writer ownership remain.
All behavior/migration/recovery remains UNEXECUTED; integration SKIPPED24342,
Python units RETIRED, no new cases/fixtures or activation/live-operation authority.

C3 schedule preparation/spec/execution uses the SAME pinned runtime SID;
provider resume identity remains separate. Native caught materialization,
integrity/package/repository failures retain sticky failed_cleanup after source
terminalization; normal return is not cleanup proof. Agent custom-skill identity
admission precedes reservations. Authority/profile sync/async intervals expose
the same native disposition to explicit pre-effect validators, including stale
rename/prompt revisions and roster/profile fallback paths. Naming refresh must
complete its finite native transaction; caught reconciliation/publication/clone
failures retain uncertainty even on a normal return. An unfenced interval or an
HTTP status never certifies absence of effects. Exact validation exceptions may
settle only after native rollback and terminal reconciliation finish. Scratch
cleanup uses no-follow lstat: only ENOENT establishes literal absence; surviving
entries (including dangling symlinks), inspection errors and prior uncertainty
remain blockers, with actual cleanup causes retained in logs/exception notes.
Cancellation, partial files/packages, failed rollback or uncertain compensation
stay unknown. Existing unknown history is immutable; there is no clear writer.
Retry initialization explicitly freezes EMPTY as well as nonempty schedules;
missing legacy facts preserve history but cannot grant new retries or automatic
ambiguous reentry. These are source corrections only; behavior UNEXECUTED,
integration INCLUDING callback SKIPPED24342.

Behavior/recovery remains UNEXECUTED; source/static acceptance is separate.


## Current naming metadata prompt wiring

TASK10385 adds a read-only OrgState→Orchestrator naming reader, using the existing
validated org metadata adapter. Every relevant prompt construction captures
current names once for its labels; filesystem namespace capture precedes the
short DB coherent-read section. It does not hold DB locks across file scans or
load files/DB per rendered name. Task role and outer wrapper are separate reads.

Full/delta thread prompts, eviction and non-resumable full fallback, fresh
full-context no-callback nudge, and dream/wake/schedule production builders refresh naming
context. No provider resume ID, launch/admission/executor/scheduler algorithm,
callback identity/order, schema or config identity changes. Unavailable metadata
renders ID-only context, with no reconciliation/write/launch gate or snapshots.
CLI read filters retain historical IDs and naming-unavailable ID access; server
owners keep original checks. Installed skills are unchanged; only release-owned
bundled wording is updated for the current-name versus automation-ID boundary.

The combined candidate includes UI/type consumers. Its maker handoff records
source-pinned frontend, disposable E2E, browser and schema receipts. Published
source still requires final independent review/QA/checks and guarded merge.
No live runtime/provider/config/restart or deployment is authorized by the
frontend verification leg. See the [current naming contract](../specs/2026-10-09-identity-names-core.md).

## Naming v1 core, API and routing source

`GET /api/v1/orgs/{slug}/identities` and `happyranch identities list --json`
expose additive `naming_diagnostic`: null for ready rows, otherwise a finite
captured naming category. A workflow read budget exhausted during naming
admission yields `naming_workflow_read_exhausted`. Unknown, malformed or
missing captured codes fall back
to `naming_database_unavailable` when any row is unavailable, including a fresh
metadata-read failure with a stale null diagnostic. The response never exposes
raw exception text, paths or SQL. Older servers may omit the field: absence is
UNKNOWN, never readiness. Canonical roster, definition revisions and existing
read/auth errors retain their behavior; GET never reconciles or installs names.
This category is an observation, not proof of a serving source SHA or root cause.
Source publication does not establish restored naming or authorize live recovery.

A failed actual install attempt retains one bounded category in memory. Later
non-install refreshes that only observe absent naming report that last attempt's
cause; without that provenance they report `naming_not_installed`, never a guessed
stale cause. A different current failure takes precedence while observed. A new
install attempt supersedes the retained cause; any successful refresh clears it.
This diagnostic retention changes no readiness, admission or installation decision
and adds no retry, persistent history or read-time writer.

Schema2 multi-org attachment installs naming only after baseline admission; no
flat-schema1 conversion or history-only ID mining is added. Naming failure is
volatile readiness with an actionable category. Original strict team/attachment
and complete workflow validators remain; global workflow/legacy reference
guards are unchanged. Installer-only admission is naming structural compatibility,
never a global authority grant. Every naming-installed F/E/G needs
a compatible naming reader; existing explicit workflow commands preserve exact
naming row identities/revisions and reject malformed naming without repair.
Each attached org has one controlling daemon, which can
[serve multiple orgs](project-layout.md#architecture-summary).
Naming adds no cross-process lease.

Bounded API reads need no new readiness gate for canonical IDs. Failed naming
metadata returns explicit null addressable_name/name_revision and unavailable
status while original ID roster/lifecycle reads remain. Operator rename refreshes
and validates through the accepted A service and refuses naming-only failure
safely. All four routes use existing OrgDep and org-local owners; no foreign-org
label lookup or alias-based config/session/workspace binding is introduced.
No live migration, enablement, config change or restart is authorized by source.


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


**Document review — THR139465/480/493/506, ROOT TASK10693.**
Template pins supply output/role/outcome labels; there are no template-name
branches. Current r1/r2 and read-only History remain separate; an individual
recorded response does not establish joined approval.
Only current collection validity with approved_use establishes approved input.
Explicit Request changes or Sign off requires exact nonempty operator findings
and a matching @1/@2/@3 command.
Return to author is a separate confirmation following full server readiness;
POST independently rechecks the original r1 CAS and authority. Genuine successor
and new author task IDs/status come from the server, with no optimistic r2 bytes
or receipt. Fresh r2 responses are required; further revision is unsupported.
Frozen original owner-return replay uses current access, identity and authority
admission separately from new-effect readiness. A pending genuine successor's
held/noncurrent collection permits only explicit identical acknowledgement
recovery; it never permits a new command. Current graph/status comes from the
selected successor independently of retained r1. Pending author completion does
not mean r2 reviews closed; unsupported further revision appears only for a
current objected r2 graph.
Independent final-head review/scoped QA and the assigned public synthetic
two-template journey remain separate gates.
Real Founder Request changes AND Sign off and genuine agent judgment remain
UNOBSERVED/root-owned. Python units RETIRED; integration/callback SKIPPED24342;
broad/protected proof UNEXECUTED/FOUNDER-WAIVED139429/430. Required automated
CI/hooks remain Source Boundary Lint + Web Lint(Node24), static only.


**H handoff storage — historical U3a(a), THR139 seq445/465.**
The G→H workflow migration command and primitive are retired under THR-336
cleanup B. Existing F/E/G/H storage is never upgraded on startup/reopen/enable.
Fresh creation uses the current final schema. Compatible H readers, independent
references, retained IDs/history, NULL legacy result identity and genuine INTEGER
result links keep their meaning; generic Database/runtime-audit remain workflow-free.

Complete H validation authenticates historical profile readiness from the saved
full dependency/store/registry mirror. Every closed variant preserves raw
nonempty source profile names; namespace and consumer identities are nonblank
UTF8 strings of 1..256 bytes without NUL, generations are exact integers in
0..9223372036854775807, and digests are full lowercase SHA256 strings. Native
row grouping/order and unrelated or removed rows remain intact. The historical
org's active requirements must have matching active store and registry
generations, and their full names, digests and ordered consumer membership must
reconstruct the pinned canonical profile projection. Empty mirror with required
profiles, missing/mismatched required rows or unbound requirements refuse
`workflow_author_handoff_storage_corrupt` before graph creation; an empty
required projection remains valid. Readiness, the offline script and producers
share this reader. Admitted GET exposes only category500; invisible scope404 and
selected-grant403 retain earlier precedence. Today's mutable mirror is never
historical evidence; a genuine later authority change remains a current hold.

New H structured witnesses compare canonical JSON bytes against authentic
retained or derived projections, including the row, immutable source intent,
activation/template and byte pins, context, snapshot, saved pointer and profile
closure. Boolean true/false cannot substitute for integer 1/0 in any such
witness. Exact integers and legitimate embedded snapshot booleans retain their
types; historical event numeric semantics remain unchanged. A mismatch refuses
`workflow_author_handoff_storage_corrupt` before graph effects, with the same
selected scope/grant precedence.

New F5 review-dispatch events also preserve types across every before/after
projection, immutable transition, adjacent event and final retained row. Each
intermediate projection anchors immutable fields to native rows and validates
mutable field types; the initial projection derives the producer's queued
values. Complete callback records and reused results retain native task_results
types, acceptance is exact integer 1, and host quiescence is genuine Boolean
true. Boolean/integer substitutions refuse before owned effects, using
`workflow_review_storage_corrupt` internally and the existing admitted H
category500 mapping. Authentic flags and historical S2 numeric semantics remain.

U3a(b) adds matched immutable `@3` template/activation/context readers,
`submissions.validate_handoff_graph` and the internal handoff/review producers.
Historical `@1`/`@2` families and pins retain their interpretation. An original
CURRENT author with stage+submit authority reserves immutable bytes only. SAME
operation fulfillment requires its genuine INTEGER/full callback and committed
successful/quiescent terminal proof, plus current authority and independence.
The atomic graph retains NULL legacy result, appends the authentic result link,
and creates one unsigned request per configured slot. Actual agent tasks alone
populate the ordered 0..3 reviewer-task IDs; roles, kinds, outcomes and timing
come from immutable template data. Inputs remain filtered to each recipient.

The review owner reuses the existing scheduler/native host lifecycle and
Pause/Resume final admission, publication, prompt reader and cancellation fences.
Completed-source discovery precedes workers and periodic enqueue hints; possible
launch without affirmative proof remains uncertain. No callback is a signature.
U3a(c) mounts the closed handoff POST/GET and unsigned selected-request GET,
with CLI/TypeScript/OpenAPI/native parity and existing F5 callback, replay,
cancellation and portability owner selection. This complete U3a composition remains
unaccepted pending renewed independent same-head assessment and current static gates.
Direct-submit and reviewer-stage public/deny deferral remains in force. Genuine
receipts/joins, revisions/reassignment/recovery, mounted operator UI and operator
acceptance remain later units. Full independent review, honest same-head QA,
unconditional exact-head Source Boundary Lint and Web Lint (Node 24), and
manager guarded merge remain required under THR291 seq69. Actual CLI callback
sources and isolation fences remain retained; execution is not a merge check.
Manager-owned bounded two-template public smoke must precede Founder invitation.
No live migration/enable/assignment/deploy/restart follows.

**G submission storage (historical THR139 seq395).**
The F/E→G workflow migration command and primitive are retired under THR-336
cleanup B. Existing storage keeps its installed layout and requires a compatible
reader. Fresh creation uses the current final schema; it never upgrades a retained
file. Independent complete references and generic byte/hash/FK integrity remain.

No existing-org workflow upgrade command remains in this release. Retained
submission/result identity and independent compatible-reader checks remain.
U3a(b) internal submission/review/link producers are staged in the stacked draft.
Genuine receipts/joins/finalization, later U3-U6 units and
independent operator acceptance, including real Founder UI actions, remain pending. This implementation work does not authorize live migration,
enablement, deployment or a Phase1-completion claim.


## Founder-managed Default (THR296)


C10's browser-owned pre-attach fixture adds Product/product_head alongside the
unchanged Engineering/engineering_head and Content/content_manager controls.
HTTP availability is modeled at its owned proxy; normal actions settle through
the real isolated daemon. Empty Default is a coherent transport projection,
not a migration receipt. Existing startup and operator-maintenance gates stay
unchanged; no browser invocation on the development host is authorized.

The offline roster utility was retired; moving agents between teams is no longer supported.

`teams.yaml` preserves default_team and task_default_team. Existing missing
task pointers retain Engineering routing. Proven fresh org creation writes an
empty Founder-managed Default and explicitly sets both pointers to Default.
Attachment validates duplicate memberships and both registry→definition and
definition→registry team/role agreement, including retained legacy pending records.
Exactly matching legacy pending bootstrap managers may attach, while missing,
wrong-team/role and duplicate active/pending identities refuse. Legacy pending managers
remain non-executable and cannot make workflow authority ready; use
[offline promotion](../operations/legacy-agent-promotion.md) before ordinary startup
publishes the coherent active roster. Startup performs no roster move. Tagged managers have exactly kind
and principal; human principal is founder and has no executable-agent name.
New workflow authority snapshots use schema2 typed principals and pointers.
Historical schema1 snapshots/bindings retain their original bytes and digests;
version-aware readers exclude human principals from executable membership.

## Settings

[Memory connection and consent](../specs/2026-12-27-memory-connection.md)
uses local owner routes under `/api/v1/orgs/{slug}/settings/memory`. Read
`/status` before Test and edits. Pass its `revision` in the Test JSON for
a one-use proof. Only Test sends a fixed sample. Read status again after
an interrupted save or `check_status` before taking further action. Confirm,
change, remove and disable operate locally. The encrypted per-org snapshot
starts absent, has its own OS account and never enters the general Settings
snapshot, agent environment or `org_settings`. After confirmation, eligible
new notes and their edits may incur charges. Each agent needs a separate
preview and confirmation for earlier notes. Use the
[private index controls](../specs/2026-12-27-memory-connection.md#per-agent-index)
to inspect progress, stop unfinished work, retry failures or rebuild damaged
vectors. During a rebuild, a valid vector still counts as usable while its
replacement is pending, failed or unfinished. Review interrupted replacements
in reindex mode. An eligible edit can replace work still queued or already
sent. If that work retires after the edit is audited, the latest linked
edit remains eligible with or without a progress poll while the ledger
remains valid. Losing the ledger also loses that eligibility. Old credit
is lost in either case. Interrupted work cannot establish eligibility.
A known timeout ends eligibility immediately, even before the transfer
settles or the next note starts.
The saved note remains available by keyword. Review history to enroll it again.
A stalled OS service can delay a key read or content screening during
progress and transfer. Disable can still revoke the grant. Restart cleans
revoked files without resuming sends. Task briefs stay local on this path.

A stale Test leaves the current review usable. A cancelled save can veto
queued work until the worker starts the rename. After an uncertain outcome,
check status. New grants require a clear creation boundary. On
`history_unavailable`, check access and refresh the roster. For legacy-only
notes, open the notes to finish normal migration. If both `memory/` and
`learnings/` remain, preserve both for repair before retrying.

Bundled skill sources resolve under the selected package root at
`runtime/skills/bundled/`, including installed wheels. `Settings.get_bundled_skills_dir`
uses the single resolver in `runtime/skills/sources.py`; missing sources never
fall back to another checkout. The retired `protocol_dir` setting remains only
as an inert default-valued compatibility field on the existing settings response.
Non-default YAML/environment overrides are rejected with migration guidance:
publish approved assets in the new release location, then remove the override.
There is no automatic source migration or canonical byte repair. Remove this
compatibility field only in a separately versioned settings-contract change
after deployed override inventory and client migration are complete.

The release catalog keeps `manage-agent`, `manage-repo`, and `reflection`
metadata in `runtime/skills/<slug>/skill.yaml`; their declared bundled sources
resolve under that same skills root. Registry validation, both workspace build
paths, and release recovery read `bundled/<slug>/`, without falling back to
content beside the manifest. Publication hashes the bundled package using the
unchanged tree-hash rules. Recovery still requires the current release's exact
content hash; an old content hash is refused, with no migration or compatibility
rebuild. Generic fixture and user-authored package resolution is unchanged.

Operational settings are represented by `Settings` in `runtime/config.py`.

Resolution order:

1. `HAPPYRANCH_`-prefixed environment variables.
2. `<daemon-home>/config.yaml`, defaulting to `~/.happyranch/config.yaml`; keys are field names without the prefix.
3. Code defaults.

There is no `.env` support. `settings_customise_sources` drops dotenv and adds `YamlConfigSettingsSource`. The daemon home resolver is inlined in `config.py` as `_daemon_home` to keep `config` free of a daemon dependency. Do not confuse daemon-level `config.yaml` with each org's `<runtime>/orgs/<slug>/org/config.yaml`.

The authenticated `GET|PUT /api/v1/orgs/{slug}/settings/daemon-capacity`
resource is daemon-wide despite its Settings navigation context. It exposes and
atomically stages exactly the paired `queue_workers` and
`host_global_session_cap` values using an opaque revision under a process lock.
PUT requires exactly one quoted strong `If-Match` revision header, both exact
integers, a rationale, and environment-shadow
confirmation when applicable. It preserves unrelated YAML, writes through a
same-directory fsynced temporary file and atomic replace, and records the fixed
honest actor `daemon-bearer-holder` in the existing `config:daemon_capacity`
audit scope. One correlation identity links the durable pre-replace
`daemon_capacity_config_write_authorized` row to exactly one honest terminal
row: `daemon_capacity_config_succeeded`, `daemon_capacity_config_rejected`,
`daemon_capacity_config_failed`, or
`daemon_capacity_config_publication_uncertain`. Each row contains only the
server-observed allow-listed prior/requested pair, known revisions, rationale,
and safe provenance. Audit failure before replace leaves the original YAML
untouched, and replace failure cannot produce an unaudited authoritative file.
Once atomic replace succeeds, any directory-durability, read-back validation,
response-snapshot, or temporary-cleanup failure returns the distinct
`config_publication_uncertain` outcome: the new bytes are authoritative, so
operators must reload and inspect them before retrying. The response reports
temporary-artifact state as `absent`, `present`, or `unknown`; cleanup failure
never fabricates absence or overrides publication. The writer never performs a
second unaudited replacement as compensation.

**Observed divergence from the "exactly one honest terminal row" description
above — described, not resolved here.** When the terminal audit insert itself
fails after a successful atomic replace, the shipped behaviour records the
durable `daemon_capacity_config_write_authorized` row and *no* terminal row at
all, returning `config_publication_uncertain`
(`tests/daemon/test_routes_settings.py::test_daemon_capacity_terminal_success_audit_failure_is_publication_uncertain`
asserts the audit rows are exactly `["daemon_capacity_config_write_authorized"]`).
Terminal audit completion is therefore **not guaranteed**, and nothing may
assert that a rationale "is recorded in the audit entry". This note records the
divergence between the description and the tested behaviour; it does not change
backend auditing and does not assert that the two agree. The browser capacity
panel's copy is qualified accordingly: it states that the reason is *included
in the save request* and that auditing is addressed org-locally and
bearer-attributed with terminal completion not guaranteed.
The shared daemon bearer is required; it proves possession only and cannot be
attributed to a verified person. Save is next-restart-only and cannot resize
the startup worker or HostSessionSupervisor snapshots.
The read model reports the startup supervisor's runtime-derived producer
envelope/components and capability-derived effective admission cap/reason.
A host cap below the envelope remains valid and warns about intentional
backpressure; a cap above it warns that unused admission capacity creates no
additional producers.

**Frontend numeric limitation (NOT a contract change).** The browser editor
refuses operator input outside `Number.MAX_SAFE_INTEGER` and withholds any
consumed server numeric that did not survive `JSON.parse` as a safe integer.
The API contract remains an unbounded positive integer; the browser bound is an
editor representation limit only. A residual blind spot is retained and
explicitly not closed: the shared HTTP client parses the response body and
discards the raw text, so a raw *fractional* token that `JSON.parse` rounds
into a safe integer (for example `9007199254740990.5` -> `9007199254740990`, or
`1.0000000000000001` -> `1`) passes the guard undetected. Closing that read
site needs a raw-text/BigInt-aware parse in the shared transport or a new API
representation, and is a separate decision.

| Variable | Default | Description |
| --- | --- | --- |
| `HAPPYRANCH_CLAUDE_CLI_PATH` | `claude` | Default command metadata for claude (config/docs only — executor launch requires ``executors.json`` pin) |
| `HAPPYRANCH_CODEX_CLI_PATH` | `codex` | Default command metadata for codex (config/docs only — executor launch requires ``executors.json`` pin) |
| `HAPPYRANCH_OPENCODE_CLI_PATH` | `opencode` | Default command metadata for opencode (config/docs only — executor launch requires ``executors.json`` pin) |
| `HAPPYRANCH_PI_CLI_PATH` | `pi` | Default command metadata for pi (config/docs only — executor launch requires ``executors.json`` pin) |
| `HAPPYRANCH_PERMISSION_MODE` | `auto` | Claude Code permission mode |
| `HAPPYRANCH_PROTOCOL_DIR` | `protocol` | Retired compatibility value; non-default overrides refuse startup |
| `HAPPYRANCH_MAX_ORCHESTRATION_STEPS` | `50` | Legacy accepted setting; inert (not an execution limit) |
| `HAPPYRANCH_QUEUE_WORKERS` | `6` | Daemon-wide `run_step` worker slots; must be greater than 0; restart required |
| `HAPPYRANCH_HOST_GLOBAL_SESSION_CAP` | `13` | Healthy enforcement-capable daemon-wide host-session admission cap; capability fallbacks remain conservative; restart required |
| `HAPPYRANCH_SESSION_TIMEOUT_SECONDS` | `1800` | Global agent-session timeout default |
| `HAPPYRANCH_EXECUTOR_CEILING_DEFAULT` | `8` | Per-provider concurrent-launch ceiling (issue #85); must be greater than 0 |
| `HAPPYRANCH_EXECUTOR_LAUNCH_SPACING_SECONDS` | `1.5` | Minimum interval between same-provider launches; `0` disables spacing |
| `HAPPYRANCH_ORG_SLUG` | unset | Default org slug for per-org CLI commands |

`executor_ceiling_overrides` (a `dict[str,int]`, e.g. `{"codex": 12}`) and `executor_rate_limit_backoff_seconds` (a `list[int]`, default `[5, 15, 45]`) are list/dict-shaped, so they are set via `config.yaml` rather than a scalar env var. See [Executor Throttle](#executor-throttle).

Slug resolution for per-org commands: explicit `--org <slug>` > `HAPPYRANCH_ORG_SLUG` > auto-infer only when exactly one org exists > error. Container-level commands such as `happyranch init`, `happyranch use`, and `happyranch orgs ...` take no `--org`.

## Executor Throttle

A process-wide, **per-provider** throttle (`runtime/orchestrator/throttle.py`, issue #85) limits concurrency and spaces launches across task, thread, wake, schedule and dream workers. The supervisor and executors share the throttle. Claude delegates to `executors._run_command`. Custom adapters own separate self-launch, communication, parsing and throttle code in `CustomAdapterExecutor.run`, so common-helper evidence does not cover the custom body. See [ADR 0001](../adr/0001-per-provider-executor-throttle.md).

Each contained attempt acquires its provider slot and honors spacing after
backend preparation and cancel-control registration, before final validation,
commitment and `backend.launch`. Threads also revalidate with `before_fifo()`.
The supervisor owns retry bookkeeping. The executor reuses the
admission without another throttle wait between spawn and stdin. The slot stays held
through backend cleanup and releases on every return, failure or typed deferral,
before supervisor-owned 429 backoff/re-admission with a fresh handle. The
supervisor checks for cancellation or shutdown again before final validation
and launch. `on_started` remains after bind. This does not make filesystem/audit I/O or OS
scheduling a hard stdin timing guarantee. Honest passthrough and direct self-launch
retain their executor-owned throttle and existing retry semantics.

Keyed by provider string (`claude | codex | opencode | pi | ...`), so saturating one provider never blocks another:

| Setting | Default | Meaning |
| --- | --- | --- |
| `executor_ceiling_default` | `8` | Per-provider `BoundedSemaphore` size; max concurrent subprocesses for one provider across both pools. Must be > 0. |
| `executor_ceiling_overrides` | `{}` | Per-provider ceiling override (config.yaml), e.g. `{"codex": 12}`. |
| `executor_launch_spacing_seconds` | `1.5` | Minimum interval between same-provider launches. `0` disables. Cross-provider launches are never spaced against each other. |
| `executor_rate_limit_backoff_seconds` | `[5, 15, 45]` | On a rate limit in a **failed** launch (the retry is gated on `rate_limited and not success`, so a successful session is never relaunched) the launch releases its slot, sleeps `backoff[attempt]`, re-acquires, and retries. After the schedule is exhausted the task is marked terminal FAILED under normal failure handling; no daemon successor is spawned. `[]` disables retries. |

Rate-limit detection is normalized: `_run_command` sets `ExecutorResult.rate_limited` from `is_rate_limit_signature(...)` and the classifier prefers that field over its legacy string heuristic. Two additive audit actions surface the activity through the existing `insert_audit_log` (no schema change): `executor_slot_wait` (`{provider, wait_seconds, ceiling}`) when a launch waited for a slot, and `executor_rate_limit_backoff` (`{provider, attempt, backoff_seconds}`) for each 429 backoff handled by the throttle. The supervisor does not emit this event when it retries a contained launch.

The configured schedule remains the default for ordinary invocations. The
bounded THR-247 Codex completion-recovery path alone opts out per invocation
at the host-supervisor seam: its first rate-limited provider result is
finalized and receipted honestly without backoff or re-admission. This does
not alter global throttle settings, ordinary invocation retries, admission, or
rate-limit diagnostics; the honest-passthrough fallback likewise uses its
existing empty executor-throttle backoff for that one provider execution.

The list/dict-shaped keys (`executor_ceiling_overrides`, `executor_rate_limit_backoff_seconds`) are set via `config.yaml`; the scalar keys also accept `HAPPYRANCH_`-prefixed env vars.

## Metrics Persistence (THR-066)

The daemon persists runtime metrics as a time-series of aggregate snapshots in a
**daemon-global** SQLite store at `<runtime_root>/metrics.db` — a sibling of
`orgs/`. This is NOT a per-org store; the metrics aggregate spans all orgs
(uptime, loop ticks, HTTP latency histograms, task/job/session/queue counts).

| Property | Value |
| --- | --- |
| Store file | `<runtime_root>/metrics.db` |
| Table | `metrics_snapshots (id INTEGER PK, captured_at TEXT NOT NULL, snapshot_json TEXT NOT NULL)` |
| Index | `idx_metrics_snapshots_captured ON metrics_snapshots(captured_at)` |
| History projection | Additive `metrics_history_samples` scalar/UTC epoch table and epoch index; lazy legacy conversion, no startup backfill |
| Cadence | ~60s (piggybacks work-hours/schedule scheduler loops; throttled to one write per ~55s) |
| Retention | 30 days (pruned on each write; module constant `_RETENTION_DAYS`) |
| Pattern | Append-only — same durable pattern as `audit_log`, but a separate store (no `audit_log` overload) |

The first snapshot is queued on the event loop after successful ASGI/listener
startup returns and the serving observation has been emitted. Earlier scheduler
ticks keep all recovery/scheduling work but skip telemetry persistence. The
initial write and later ticks share the same composer, ~55s throttle, content
and pruning rules. Neither readiness nor the live metrics route depends on a
persisted row; the history route already supports an empty store. This is no
serving-latency claim and moves no recovery after serving.

The live snapshot returned by `GET /api/v1/metrics` starts with:
`MetricsRegistry.snapshot()` plus live pull-gauges (`tasks`, `jobs_in_flight`,
`executor_sessions_active`, `run_step_queue_depth`). Both the route and the
periodic writer call the shared `compose_metrics_snapshot(state)` helper in
`runtime/daemon/metrics_store.py`. Persistence then uses format 3 aggregate JSON:
at most 16 KiB, no repeated receipt/evidence lists, no survivor identities or
backend evidence text, and only the aggregate HTTP sample statistics.
Separate compositions have their own timestamps and observations; a stored row
describes the state before that row's successful append.

`GET /api/v1/metrics/history` defaults to UTC, half-open, server-bucketed series
with at most 400 buckets per series, maxima and means, null gaps, explicit
restart/unknown epochs and sample-slot/legacy conversion coverage. Startup adds
only an empty scalar projection; requests lazily convert at most 256 matching
old rows each without rewriting their JSON. Incomplete conversion is partial,
never measured full history. Existing consumers can request `mode=raw` for the
inclusive/newest-first envelope (retired launch fields omitted); Health uses
bucketed history.

Founder THR-408 seq58 (2026-12-03) removed launch Health metrics, the launch
evidence endpoint and their exclusive recorder. Historical audit rows remain
visible and keep their recovery exemptions; native Pause/refusal boundaries are
unchanged. History inserts explicitly name active columns, leaving old scalar
columns unused. Raw responses omit old launch fields without rewriting stored
JSON; bucketed history exposes only retained series. `/metrics/receipts` still
returns at most 50 retained items per page, with `more_results_available`,
`next_cursor` and the original publication clock. Evicted cursors return 409.
See [Health history](contracts/observability.md#bounded-health-history-and-evidence-thr-408-p5).

`jobs_in_flight` is the exact count of jobs with `status=running` across all
loaded orgs, without the job list's pagination limit.

### Current metrics freshness and restart epochs (THR-408 P1)

Health P3 adds exclusive `tasks.states` and `jobs_liveness` without changing
the legacy numeric/nullable population gauges. `tasks.reconciliation_delta`
and `jobs_liveness.reconciliation_delta` are zero on complete reads; null means
the source population could not be read. Terminal tasks are excluded.

Task mapping uses current lifecycle, ownership and SessionTracker bindings:
authoritative sequential/coding carriers → `internal_carrier`; exact current
session + positive current-generation PID recorded by `on_started` +
in_progress/NULL block + known noncarrier ownership → `executing`;
delegated block → `parked_delegated`; escalated → `human_waiting`; job block →
`waiting_on_jobs`; held pending → `waiting_control`; other known-owned pending →
`queued_eligible`; missing/conflicting evidence → `unknown`. Carrier evidence
comes from workflow ownership or `workflow_seq_runs.carrier_task_id`, never an
ID prefix. A tracked carrier/wait or mismatched session is unknown, with
`tasks.conflicting` disclosing that subset. Root-held controls propagate through
the parent chain (maximum depth 64); missing/cyclic/deeper ancestry is unknown.
A held root can still have a genuinely executing session while Pause drains it;
held alone is not contradictory execution evidence. Pending eligibility means
record eligibility only, not a supervisor queue slot. Provider/admission reasons
are not inferred. Active registration precedes launch: without the positive
generation-matched start PID it remains unknown. The PID supplies existing
start evidence, never an OS liveness or cleanup probe. None of these states
proves useful progress.

`jobs_liveness.counts.live + counts.unknown` equals `jobs_in_flight`, the exact
persisted running population, including beyond the list route's default 50.
Unknown reasons partition unknown (stale is a reason, not a third state).
The existing Linux `observe_job_fences` is the sole native observer; only a
successful fresh sample's positive recorded holders without timeout conflict
count live. No holder is unresolved, never dead. Unavailable/failed observation,
unsupported platform and >1024 running jobs in one org all remain unknown.

Observation runs off the request/collector path in one per-registry background
worker, sharing a 1s deadline across loaded orgs. Refresh is demand-driven, at
least 30s apart; maximum trustworthy age is 45s (equality fresh, strictly greater
stale/unknown). This advisory horizon allows 15s scheduling jitter after a
30s refresh opportunity, without claiming continuous liveness. Cold/expired
reads do not block. The actual probe's start time and monotonic age survive API
refresh; a slow refresh cannot make old evidence live. `observed_at` is the
oldest attempted sample across included orgs and `age_seconds` its elapsed age.
`coverage.observed` counts jobs in complete observations, including no-holder
results; `unobserved` and `supported` disclose gaps. Stale coverage remains
historical; each stale sample contributes no live jobs. Partial sources can
coexist with fresh live observations elsewhere. Method, refresh/age/job/time
limits and fixed reason counts are explicit. No per-job/process IDs or lists
are added to the dashboard. These clocks are independent of `as_of` and
`sources.jobs` (the persisted status read time).

Root/DB attachment and running-row identity/population changes, failed source
reads, registry replacement and daemon restart invalidate cached liveness.
An invalidated in-flight worker cannot republish old evidence, even if the
previous population returns. Cache state is advisory only, changes no source
record or job-fence semantics, and authorizes no cleanup/recovery. See the
[observability contract](contracts/observability.md) and focused standalone
metrics check in [local CI](../operations/local-ci.md#current-metrics-freshness-and-cost-observation).

The current payload adds `as_of` (UTC server composition completion time),
`daemon_started_at` (UTC pre-import process anchor), and `boot_id` (random UUID
per daemon process). Registry/runtime replacement in the same process does not
create a new epoch. Old history rows without these fields have no explicit
epoch; any uptime-based inference remains an inference. No history is rewritten.

`sources` describes `tasks`, `jobs`, `executor_sessions`, `run_step_queue`,
`http`, `loops`, `host_receipts`, `host_admission`, `host_residue`, and
`backend_probe`. Each has `observed_at` and `status`: `fresh`, `stale`,
`missing` (no observation yet), or `unavailable` (read failed/unwired). Stale
means age **>45s**, so equality remains fresh. Gauge clocks advance only after
successful reads of all loaded orgs for that gauge. A failed global gauge is
`null`, not a partial sum or zero; unrelated gauges remain usable. Unavailable
sources retain their last successful observation time, if any.

The legacy fields `tasks.pending_and_in_flight`, `jobs_in_flight`,
`executor_sessions_active`, and `run_step_queue_depth` are therefore nullable
when their source is unavailable at that observation; consult the corresponding
`sources` freshness block. The Health page renders these nulls as “Unknown”;
numeric values, including measured zero, retain their existing formatting.

HTTP uses its last latency recording; loops use their latest recorded tick,
with individual loop clocks in `loops`/`loop_health`. Reading the API does not
renew them. Host receipt/admission/residue clocks describe successful current
in-memory reads, not event occurrence or continuous workload coverage. The
cached backend probe's original monotonic `probed_at` is translated using fixed
boot wall/monotonic anchors; refresh never renews it. Missing probe time stays
unavailable. Cleanup recovery retains its own `last_checked_at` in the host block.
Legacy host fallback shapes remain compatible; their zero/false fields must not
be interpreted as measured observations when the corresponding source is
unavailable. These clocks measure observation, not useful task progress.

`persistence` has `last_success_at` (UTC append completion, initially null),
`failures_total` (cumulative append/compose/prune failures since daemon boot),
and `status`. It is `missing` before this boot's first successful append,
`unavailable` when the store is absent or the last write cycle failed, `stale`
at age **>180s**, otherwise `fresh`. A successful append updates its timestamp
even if subsequent pruning fails. Failures never escape into the scheduler or
live route; telemetry-log failures do not change a successful write outcome.
Stopping only collection leaves live reads available, with an aging persist
clock. A later success clears the failure state without resetting the counter.
This is daemon-process collection evidence, not historical coverage or a
claim that older stored rows were collected by the present boot.

`loop_health.expected` is a static inventory reconciled with daemon startup:

| Loop | Default interval (seconds) | Tick evidence |
| --- | --- | --- |
| dream/work-hours/schedule schedulers | 60 | Recorded completion |
| zombie/exchange reapers | 30 | Recorded completion |
| direct-connect projection sweep | 3 | Recorded completion |
| workspace cleanup scheduler | 60 | Recorded completion, including warm-up ticks |
| thread breaker scheduler | 5 | Unknown: no registry timestamp |
| shared artifacts scheduler | 60, after 30s warm-up | Unknown: no registry timestamp |
| dashboard projection | 10, per loaded org | Unknown: no registry timestamp |
| disk sweeper | Local 03:00 civil-time schedule | Unknown: no registry timestamp/fixed interval |
| run-step worker | 0, demand-driven | `not_periodic`; duration only |

Recorded intervals take precedence over defaults. For a periodic loop with a
completion timestamp and duration, lateness is strictly
`age > max(3*interval, 2*last_duration + interval, 45)` seconds. Equality is not
late. Entries include actual age, threshold, last duration and tick timestamp;
`late`, `healthy`, and `unknown` list names separately. Missing timestamps never
become healthy. Demand-driven producer workers and per-active-task heartbeats
are not periodic scheduler health. A late tick does not identify a root cause.

Current payload and collection targets are ≤128 KiB before compression and
p95 ≤100ms. The disposable measurement command/method is documented in
[local CI](../operations/local-ci.md#current-metrics-freshness-and-cost-observation).
These are measured targets, not a source-scan timeout or an SLA.

The store is constructed at daemon startup on `DaemonState` (from
`DaemonState.from_runtime` or `DaemonState.idle`). Schema creation is
idempotent (`CREATE TABLE IF NOT EXISTS`); re-initializing the store after a
restart is a no-op.

**Compatibility:** v0 (DB-backed enrollments) and v1 (flat single-org) runtimes
both get the store on startup — the store is created on demand regardless of
runtime shape and touches no existing org DB. P5 adds only the empty scalar
projection/index to the separate metrics store at startup, without a backfill.

### HTTP route labels (route-template bucketing)

HTTP latency is labelled by the matched FastAPI **route template** — resolved
after routing and prefixed with the request method — not the literal
`request.url.path`. For example a request to
`/api/v1/orgs/tourism-org/tasks/TASK-1505/completion` is recorded under
`POST /api/v1/orgs/{slug}/tasks/{task_id}/completion`, so dynamic org slugs,
task IDs, thread IDs, and job IDs coalesce into one bounded histogram per
route instead of one unbounded key per concrete value. Method separation and
the `__all__` aggregate bucket are preserved.

Two bounded, stable fallbacks exist and can never contain a raw ID/path:

| Condition | Label |
| --- | --- |
| No matched template (e.g. 404) | `METHOD __unmatched__` |
| `call_next` raises (unhandled exception) | `METHOD __error__` (elapsed time recorded; original exception re-raised) |

### Snapshot format marker and legacy-read compatibility

The shared composer (`compose_metrics_snapshot`) adds an explicit
`format_version` marker: `2` means the live route-template label schema;
`3` marks aggregate-only persisted JSON. The aggregate projection preserves
route-label cardinality in `http_route_label_count` without repeating labels.
Persistence is not byte-identical to live diagnostic detail. A stored row
**without** the marker is legacy raw-URL-path format; it remains readable
through `/metrics/history?mode=raw` and is never rewritten in place.

### Storage telemetry (non-sensitive)

Each successful snapshot persist cycle emits one structured log line with
bounded, non-sensitive operational telemetry sufficient to compare storage
growth across a full 30-day rollover: `route_label_count` (distinct labels,
excluding `__all__`), `serialized_bytes`, `row_count`, `prune_count`,
`oldest_captured_at`, `newest_captured_at`, `db_bytes`, `wal_bytes`,
`page_count`, and `freelist_count`. It never emits route IDs, task IDs, thread
IDs, org slugs, or snapshot contents. A telemetry failure is isolated and can
never crash the scheduler loop or mask a successful persist. To measure the
steady-state reduction, compare these values at the same point in two
consecutive 30-day windows — do not expect an immediate file-size drop, since
row deletion does not shrink SQLite on its own.

**Never** delete `metrics.db`, `metrics.db-wal`, or `metrics.db-shm` by hand. Physical compaction (WAL checkpoint / `VACUUM`) is performed **only** by the sanctioned offline maintenance one-shot below — never manually and never against a live daemon.

### Offline metrics maintenance (startup-only one-shot)

Physical reduction of `metrics.db` (row deletion frees SQLite pages but does
not shrink the file) is a deliberate **offline/startup-only** operation.  There
is **no** live maintenance route, no resident maintenance gate, no
scheduler/automatic maintenance, and no traffic-quiescence system — the
daemon never runs maintenance while serving.

**Invocation (explicit one-shot, reuses the daemon bootstrap):**

```bash
python -m runtime.daemon --maintenance        # or: scripts/daemon.sh maintenance
```

The maintenance process runs **before** the daemon binds an HTTP listener,
before the FastAPI lifespan, and before any scheduler/worker starts, then
exits when maintenance completes (success **or** failure).  It never writes
pid/port files and never starts a normal daemon.  Run it only while the
daemon is stopped; it refuses when a daemon pid is alive, and SQLite
fail-closes (checkpoint busy / `VACUUM` locked) if a live holder exists.

**Ordered sequence (all through `MetricsStore`):**

1. Record bounded **before** telemetry.
2. **Prune** rows strictly before the unchanged **30-day cutoff**
   (`_RETENTION_DAYS = 30`).
3. **Checkpoint** the WAL (`PRAGMA wal_checkpoint(TRUNCATE)`); a busy result
   fails closed.
4. `PRAGMA integrity_check` must return exactly `ok` **before** compaction.
5. Controlled `VACUUM`.
6. **Post-VACUUM WAL checkpoint** (`PRAGMA wal_checkpoint(TRUNCATE)`); a
   busy/error result fails closed — no success report is ever produced after
   a failed post-vacuum checkpoint.
7. Final `PRAGMA integrity_check` must return exactly `ok` (post-vacuum
   integrity evidence).
8. Record bounded **after** telemetry.

The report/log captures before/after DB & WAL bytes, row count, cutoff,
page/free-list counts, duration, pre- and post-vacuum checkpoint/integrity
outcomes, prune count, snapshot-size and route-label cardinality — never
labels, IDs, slugs, or snapshot content.

**Failure/recovery:** an invalid integrity/checkpoint/VACUUM result, stale or
malformed runtime state, or any operational exception returns a **nonzero**
exit with a stable bounded/redacted classification plus fixed recovery
guidance only — never raw exception text, tracebacks, filesystem paths, or
injected content — and no success claim, no automatic retry.  Valid
pre-existing historical rows remain queryable where SQLite guarantees it.
Retry requires a fresh explicit invocation.  Never hand-edit or delete
`metrics.db`, `-wal`, or `-shm`; never run a live compaction against a
production database while the daemon serves.

### GET /api/v1/metrics/history — persisted snapshot history

Returns bounded bucketed series by default. Requires bearer auth (inherited
from the `metrics` router). Full series/coverage/restart, launch and receipt
definitions are in the [Health API contract](contracts/observability.md#bounded-health-history-and-evidence-thr-408-p5).

**Request:**

```
GET /api/v1/metrics/history?since=<ISO>&until=<ISO>&buckets=400
```

| Param | Type | Default | Description |
| --- | --- | --- | --- |
| `mode` | bucketed/raw | bucketed | Explicit raw compatibility retains the old response |
| `since` | aware ISO-8601 | until−24 elapsed hours | Lower bound inclusive; raw default has no bound |
| `until` | aware ISO-8601 | UTC server now | Upper bound exclusive; raw is inclusive with no default bound |
| `buckets` | int | 400 | Bucketed series cap, 1..400 |
| `limit` | int | 500 | Raw mode only: max rows, 1..5000 |

**Raw compatibility response**, `mode=raw`, `200 OK`:

```json
{
  "snapshots": [
    {
      "id": 42,
      "captured_at": "2026-07-04T12:10:00+00:00",
      "snapshot_json": "{...}"
    }
  ]
}
```

In raw mode, omitting bounds returns the `limit` most recent rows, and an
unavailable store returns `{"snapshots": []}` for compatibility. Bucketed mode
returns 503 for an unavailable store; a measured empty store returns null-gap
buckets and empty coverage. Naive/reversed bucketed bounds return 422.

## Retired System Assistant

System Assistant is retired (THR-294). Its HTTP/WebSocket routes, CLI commands,
settings, dock and Cmd/Ctrl-K binding are removed. Existing assistant config,
conversations, workspace files and skill links remain inert and are not cleaned
or migrated. Provider conversation roles and ordinary org-agent capabilities
remain supported. The reserved `system_assistant` workspace name stays excluded
from the org-agent YAML migration, preventing legacy YAML reads or sentinel
writes. Historical database, audit and token records remain readable.

entry keyed by the profile name before launch (THR-107 seq155). Custom-adapter
profiles (``command_adapter_id: custom-adapter:<id>``) are an exception — they
use the exact founder-APPROVED, hash-verified absolute adapter executable as
their launch artifact and do **not** require a separate ``executors.json``
record keyed by the profile name. No ``shutil.which`` or PATH discovery is
used for any profile. See
[agent-executors-and-permissions.md](./agent-executors-and-permissions.md).

Supported active roster creation by Founder or manager, revision-CAS executor updates,
dedicated executor updates and termination maintain exact per-agent profile
requirements inside their canonical fence; retained legacy pending records do not bind.
Prompt/model/repo updates preserve the current profile while composing only their intended delta inside the process writer gate. Init and active creation retain that gate through final current capture and bootstrap; executor switching retains a single gate through materialization, synchronous bootstrap, final mutation and compensation. Request cancellation and SSE disconnect drain started workers while retaining the gate; admitted request writes finish terminal reconciliation before propagating cancellation, including repeated cancellation. The short teams/canonical sections end before awaited host work.
Their profile leases release before ordinary publication capture and awaited
bootstrap, including compensation exits. At daemon state construction, U2B rebuilds exact per-agent custom-profile
dependencies for every loaded org and reconciles any interrupted coordinated
profile operation before the state is exposed to routes. It uses the U1A
org-local profile relations plus an owner-only same-host `flock`; there is no
new machine-global database or schema. A coherent dependency change publishes
a new org authority generation, while an absent, removed, or otherwise
unpublished required profile or a profile whose custom adapter is not currently
approved and resolvable keeps the org fenced. The shared profile YAML's
read/merge/replace writers additionally take one store-scoped leaf `flock`, so
different profile leases cannot lose each other's entries. Direct-connect
`planned` projections are production-sweep eligible after transient profile
contention. Independent route/sweep contenders re-read the durable terminal row
under the profile lease before any mutation or fence. Dynamic org attachment
captures canonical authority/roster inputs outside profile/publication leases
and SQLite transactions, brackets discovery with the existing durable authority
revision, and validates that revision under profile-then-org mutation ownership.
Changed captures retry boundedly or refuse; synchronization consumes the captured
roster without another directory scan. It holds every canonically ordered
referenced profile lease through coherent synchronization/publication and
shared-map insertion; its mirror
digest must equal the current global digest before readiness is exposed.
Startup preserves existing workflow ownership. Before workers start, U3a(b)
may fulfill an already committed completed H operation under current authority;
it creates no new author activation or host execution.

THR139 S1 separates existing and new databases. Existing `OrgState.load` retains
foundation installation where required, validates full F/E/G/H before workflow
recovery, and never adds the draft or handoff extension. F remains usable for legacy work;
its cutover projection directs the operator to a compatible reader and recovery waits for validated E/G/H.
POST /orgs creates a fresh skeleton, initializes complete H before attachment,
and retains its existing cleanup/error ownership. Empty files/missing tables or
startup discovery are not proof of new creation. Generic Database/runtime-audit
construction remains workflow-free.

Compatible cold reopen preserves the complete durable schema, every table's
data and row identities, and the file set, modes and non-database bytes.
Ordinary authority recovery can commit and release an ephemeral lease, changing
SQLite physical pages; closed owners leave no lease or database sidecar residue.
Validator-only and unsupported-reader refusal checks separately retain exact
entire file-byte and mode preservation on a closed database.

The explicit F→E workflow migration command is retired under THR-336 cleanup B.
Existing storage retains its layout and needs a compatible reader. Current
org-path and lifecycle observations remain helper-only utilities for their
surviving settlement/setup consumers; they expose no migration entry point.


Adapter approval propagates the profile target selected before lease
acquisition into its existing serialized registry writer, including an empty
selection. It revalidates that target before approval, idempotent return or
binding. A concurrent supported submission changing the target returns the
existing 409 `profile_consumer_changed` conflict without adapter/profile
mutation; retry selects afresh after ownership releases. Known-target live
contention remains 409 `profile_coordinator_busy`. No-target approval still
succeeds without a profile, and no new lease is taken under the writer lock.

A genuinely fresh org with no agents and a classified empty reviewer setting
publishes an ordinary coherent authority snapshot and attaches through normal
profile synchronization. No implicit reviewer identity or reviewer-error-based
empty-skeleton exemption is required. Default-team normalization and existing
operation, dependency, native-writer, lease and revision checks still apply;
empty files cannot discharge retained publication ownership. See the maintained
[empty-org contract](contracts/document-workflows.md).

## Org Config: Timezone and `current_time` Prompt Injection

Top-level `timezone:` in `<runtime>/orgs/<slug>/org/config.yaml` is the org-wide
local zone. It is optional; an explicit value must be a valid IANA name
(validated at load). `None` (the default) means **inherit machine-local**.

`org_config.resolve_org_timezone[_display]` resolves the effective zone:

1. explicit IANA name → `ZoneInfo(value)` (a bad value falls through, never crashes);
2. `None` → machine-local: the IANA name derived from `/etc/localtime` when
   possible, else a fixed offset from `datetime.now().astimezone()`
   displayed as `UTC±HH:MM`;
3. ultimate fallback → UTC.

A `current_time:` line is injected into **every** executor-backed agent session
prompt — across all providers (claude, codex, opencode, pi), fresh on every
spawn, wake, and turn. The single shared renderer `org_config.render_current_time_line(tz, label, now)`
produces the line; each prompt builder resolves its own effective zone and
calls it, so the line is identical everywhere. The four session types and their
builders are:

- **task / subtask** — `Orchestrator._build_agent_prompt` (the shared
  `Parameters:` block), zone via `resolve_org_timezone_display`. `run_step._build_agent_prompt`
  is **not** a separate path: it builds only the inner `role_guidance` body,
  which is wrapped by `Orchestrator._build_agent_prompt`.
- **working-hours wake** — `wake_runner.build_wake_prompt`, zone via `resolve_org_timezone_display`.
- **thread reply/bootstrap** — `thread_runner.build_thread_prompt` (full) and
  `build_thread_delta_prompt` (resumed-turn delta), zone via `resolve_org_timezone_display`.
- **private dream** — `dream_runner.build_dream_prompt`, zone via the dreaming
  precedence `resolve_dreaming_timezone_display` (`dreaming.timezone → org.timezone → machine-local → UTC`).

Format: ISO-8601 with offset plus the zone label, e.g.
`2026-06-27T12:47+08:00 (Asia/Shanghai)`, or `2026-06-27T12:47+08:00 (UTC+08:00)`
when only an offset is derivable. The wall clock is an injectable `now` callable
(default `datetime.now(timezone.utc)`) so prompt snapshot tests are deterministic.

## Org Config: Shared Artifacts cleanup (source only)

`shared_artifacts.automatic_cleanup` is the sole org control: a strict Boolean,
default ON when absent for both existing and new orgs. The retired
`shared_artifacts.cleanup_mode` key is accepted and ignored. Settings API/CLI
writes persist the preference and actor audit atomically in the org database;
hand edits take effect on the next evaluation without restart. Unknown/unreadable
config holds mutation. Artifact inventory or store-initialization failure leaves
general Settings and OFF usable, with artifact visibility unavailable and counts
null; it grants no activation or deletion authority.
Malformed YAML likewise leaves Settings GET, OFF PUT and timeout-only PUT
available (200). SQLite OFF wins in the Settings projection; repeated OFF is
idempotent. OFF saves its actor audit without activation or safety acceptance.
The DB-backed `session_timeout_seconds` scalar can be saved without repairing or
rewriting YAML; other sections keep their existing validation. ON refuses 422
while configuration is unavailable, before any writes in a combined patch.
Artifact operations retain conservative holds even when Settings displays OFF.
The daily
artifact scheduler is separate from workspace cleanup and the disk sweeper:
04:00 in the effective org timezone, 30-second warm-up, latest-current-window
catch-up only, fold0 for ambiguous occurrences and skip nonexistent ones.
Audit rows persist the window/run identity and an honest incomplete cursor.
Keyset batches contain250 current generations; one60-second monotonic budget
covers inventory, reference projection, notices, identity hashing and deletion.
A capped/unavailable proof holds affected work; unseen rows wait for another
window. Only previously issued delete intents are restart-reconciled.
Preview collects all inventory outcomes once before its own notice/audit writes
and retains that same writer transaction and Database RLock through all250-row
batches. It does not COMMIT or release the fence between projection and preview work.
Enforce/off retain per-batch proofs; enforce unlink still requires another fresh
negative under the final writer fence after the delete intent COMMIT. The60s
pass budget and reference caps are unchanged.

First effective ON records immutable activation actor/time/count/bytes and
converts unclassified legacy files to one fixed first-ON +180-day deadline.
First explicit OFF defers activation; incomplete inventory also defers activation
and its safety clock. Later discovery gets discovery +180 days. New uploads keep
90 days by default, or up to180 days for eligible reference grants. Viewing,
downloads, restarts and toggles before expiry never renew the legacy deadline.

ON initially runs preview, consuming no recovery interval. Inventory registration,
notices, quota latch and audits still persist. Exact
`['Q3:reader_exclusion_unavailable']` holds count as complete, protected and
quota-counted; all other indeterminate reference scope withholds completeness.
Automatic one-time safety acceptance requires seven elapsed days from first ON,
seven complete preview receipts on seven distinct daily windows since first ON,
no reference-incomplete receipt in that interval, and the latest finished receipt
complete within48h. Other incomplete passes are counted and allowed. The system
latches verification and preview acceptance with audited evidence under the
writer fence. All enforce entry points share the same predicate and retain fresh
per-file negative reference proof. No manual activation or separate operator
switch remains. Historical activation/review storage stays intact; deployment
remains unverified by source delivery.

OFF stops automatic expiry, recovery transitions and deletion while downloads,
quota, explicit renewal and restore continue; notices say cleanup is off.
OFF→ON gives overdue active/provisional files re-enable +7 days before expiry,
followed by full seven-day recovery, and extends earlier recovery purge deadlines
to re-enable +7 days. The atomic transition audits the rebase counts and retains
the original activation time and completed safety acceptance. Already issued unlink
custody remains in the durable journal until exact safe reconciliation; OFF
cannot resurrect bytes. The loop drains native work on cancellation
before the org database closes. See the [Shared Artifacts contract](contracts/shared-artifacts.md)
for notice routing, final-fence behavior and verification commands.

## Org Config: Dreaming

The DB-backed `dreaming` section defaults to disabled, 02:00, catch-up on.
When enabled, every enrolled agent with a workspace is a candidate. The [scheduling policy](../specs/2026-06-09-nightly-dreaming-design.md#scheduler)
uses `min_completed_tasks` (3) OR `min_memory_writes` (2), ranked by enabled
count sum then ID. Schedule every qualifier, including later arrivals.
Thresholds are strict integers from 0 to 2147483647. Zero disables that
signal. The initial window is 168 hours, then starts at the last successful
end. A committed decision stands until the local date changes.

`dreaming.schedule.timezone` is **inherit-by-default**: an omitted value resolves
`dreaming.schedule.timezone → org.timezone → machine-local → UTC` via
`_resolve_timezone`, threaded into `dream_scheduler._scheduled_datetime`
before any `ZoneInfo()` call. (Pre-TASK-976 an omitted value defaulted to the
literal `UTC`; orgs relying on that implicit default now schedule on
machine-local time — host-local night, as intended.)


## Independent nightly disk sweep (THR307)

THR307 seq337 step 3 ownership reads use a new read-only transaction at every
existing admission boundary. Task and active-job ancestry use the existing task
primary-key index; all job statuses (including unknown/NULL) are enumerated through
the existing status index before unfinished rows are fetched in original rowid
order. Finished orphan jobs still skip lineage. Workspace evidence, terminal
owner/root and native writer/hold checks keep their meanings. After discovery,
one read transaction inventories org tasks and job states for final KEEP answers
only; a failed observation stays kept even if it later heals. The same evaluator
preserves refusal priority. Successful inventory answers are discarded: every
existing delete, repair and retry admission opens an independent current read,
including after slow work. Transaction-local task/job rows are never reused as
delete authority. Discovery retains its once-per-clone topology inventory for
KEEP decisions only. In existing candidate order after ownership refusals, a
no-follow root-directory stat first keeps a root whose mtime or ctime is within
the existing hour. This observation is final even if the timestamp heals; an
old root supplies no clearance and still requires every recursive age/tree and
fresh delete check. Previously observed local/shared uncertainty keeps precedence.
The earlier recent keep can take precedence over guard/dirt not yet inspected;
it is a located keep under the unchanged coverage definition. Subsequent guard,
known mapping/lock/branch and dirty-status refusals are final for the night, even
after healing. Own directory identities and reciprocal pointer signatures are
revalidated no-follow before status; unsafe changed locations hold the clone. A clean
status or successful mapping check is discarded. Kept items perform no later
admission; deletion still repeats fresh candidate registration, ownership and
tree gates. There is no schema, index or classification change. Seq361 narrows
registration scope as below. There is no two-pass ordering without real-night data.

Founder THR307 seq361 approving seq359 item 1 adds the one-time operator
backlog entry `happyranch disk-sweep manual-backlog`. It sends one founder-bearer
POST to `/api/v1/runtime/disk-sweep/manual-backlog` and waits for the run inside
the daemon. There is no new credential or agent authority. The daemon uses the
same `native_writer(org.db, publisher='disk_sweep')` reservations,
`DeferredTeamMove` handling, `sweep()` and `run_worker`, per-candidate gates,
15-second Git limits, publication-before-effect and deadline SIGKILL/reap.
`MANUAL_BACKLOG_BUDGET_SECONDS=7200` covers admission, all orgs and effects;
`BUDGET_SECONDS=1800` and the existing machine-local 03:00 schedule are unchanged.

Before any reservation or worker effect, the manual run refuses if its local
interval `[now, now + 7200s + 120s margin]` intersects 03:00–03:30, including a
start before 03:00 whose budget would cross it. It uses the same machine-local
clock as `next_night` (Asia/Shanghai on the operator host). An in-process slot
also refuses concurrent scheduled/manual deletion; at most one manual run can
be in flight. These checks add no retry, catch-up, repair or eligibility rule.
The same `_scheduled_admission` validator reads the daemon-global `stop.json`:
only genuinely absent or exact Boolean false permits deletion; true, invalid,
unreadable or unsafe control refuses. The initial report must publish before
native reservations; missing/unsafe report parents refuse without deletion.
Only the existing dry-run preview can create missing report parents.

Reports use `<daemon_home>/disk-sweep/manual-backlog-<ns>.json`, carry
`trigger=manual_backlog`, `scheduled_date=null` and `budget_seconds=7200` at
initial publication, worker checkpoints and closure, and record refusal causes.
Existing empty-task/daemon `disk_sweep_summary` audits carry the same manual
trigger. These reports/audits never advance `last-scheduled.json`, satisfy a
prior-night check, suppress a night notice or make `night.complete` true. A
successful manual deletion can have `outcome=complete` while its scheduled-night
record remains incomplete. Scheduled night completeness semantics are unchanged.
The CLI submits once with a 7320-second transport timeout; lost transport is
unknown, never automatic retry authority. The daemon keeps supervision in its
request, including cancellation stop/reap. Inspect its report/audits after loss.
The standalone `--dry-run --runtime-root` preview remains unchanged, including
with true/invalid stop control. This entry grants no agent permission to run
live deletion, deploy or restart; the approved one-time live run belongs to the
operator after release.

Founder THR307 seq361 approving seq359 item 2 narrows the fresh worktree
registration proof. Discovery still performs its complete once-per-clone proof:
three literal no-follow admin censuses, full Git-list reconciliation, residue and
arrival classification, and every recorded path/ancestor identity. The own
admin entry identity already recorded there pins later checks. No discovery
census, metadata shape, classification or discovery-time unsafe-peer hold changes.

Each candidate admission gate, pre-remove check, permission-repair/retry check and
post-removal confirmation re-observes only that candidate's admin entry, metadata,
reciprocal `.git` pointer and folder. Literal own pointer ancestors, primary common
directory, admin container and own entry/folder identities stay bound to discovery.
Own metadata is checked no-follow for unsafe types, hardlinks, changed signatures,
valid gitdir/commondir/HEAD and exact reciprocal mapping. A single fresh
`git worktree list --porcelain -z` per check must contain exactly one own row with
unchanged HEAD/branch and no lock/prunable flag. A missing/duplicated own row or
lost/redirected own mapping still holds the clone. Ordinary attributed own metadata
changes retain the candidate; discovery's local/shared refusal latches remain.
Successful discovery answers never authorize a delete. Discovery defines the
fixed coverage window: damage to a candidate's own metadata after discovery
retains that candidate with a blocking reason naming its exact metadata path
and native cause, and keeps coverage incomplete naming that candidate. Paths
that add no retained discovery scope, including the C21 `git_failed` rows,
leave discovery complete. A late ordinary own-leaf read error latched in
`retained` can still add a discovery scope at the checkpoint and make discovery
partial, as in C21 `self_final_to_remove`. Post-removal confirmation does not
re-scan peers; a peer's later own check follows the same distinction.
Independently proven healthy peers can still progress; a refusal before any
effect adds no partial/unknown effect.

At each of these boundaries exactly one additional shallow shared observation
lstats the primary `.git` and `.git/worktrees` no-follow, pins their discovery
identities, real-directory types and device, and enumerates only the container's
entry names with no-follow lstat. Symlink/special/non-directory entries, changed
shared identities/types/devices, or a new non-TASK entry name hold the clone.
New TASK-named entries are retained as deferred arrivals at their observed admin
locations; their names grant no worktree location or deletion authority. There
are no peer content reads or recursion in this observation. Its duration is
charged to existing `durations_seconds.shared_registration` and its lstat work
to `entries_walked`, at org and clone scope. Existing census/topology counters
continue to count full discovery only.

The manager's TASK-16422 ruling on seq361 removes the post-discovery unrelated
peer-internal veto: a symlink or unreadable auxiliary object inside a peer's
previously registered admin directory no longer holds this candidate. That peer
remains subject to its own ownership, registration and recursive safety gates.
An unsafe peer already present at discovery still holds the clone. Unrelated
peer pointer-ancestor changes and omitted peer Git rows likewise do not replace
the candidate's own proof; fresh literal overlap and nested-worktree vetoes stay.

Git's listed literal paths are also compared for overlap with the candidate. This
cheap peer-level check is necessary to catch a new registration at a literal
ancestor or descendant; only the shallow shared observation enumerates peer names. A newly
listed ancestor holds the clone; descendants retain their containing tree,
including a listed path whose pointer is now absent. Discovery's complete linked
and residue paths still protect containing trees. Both recursive admission
snapshots keep the unconditional PR1231 rule4-prime `possible_nested_worktree`
check. Unrelated agent worktree additions no longer veto this candidate or become
new deletion authority. Arrivals observed during discovery retain its existing
classification; later TASK-named arrivals are deferred outside the fixed candidate
inventory. A new unrelated non-TASK admin name holds the clone. The shallow
observation does not enumerate unrelated conventional worktree folders: a newly
created unregistered peer folder is outside this observation and stays untouched.

After each local registration proof, the fresh recursive tree snapshot must still
equal the admitted tree before the existing current ownership/native-writer/hold
transaction and effect. Task and structural root must be ended, no active job may
remain, Git status must be clean, and HEAD commits must be reachable from a kept
branch/remote. Recursive age, no-follow/link/special-object and same-filesystem/
mount checks remain. There is still only non-force Git removal and the single
existing permission repair/retry; branches are never deleted. Expired/killed
removal is not retried and its published in-flight intent remains an unknown
partial effect, with no removal credit.

Post-removal proof requires the own folder and admin entry absent and the own Git
row gone. A named branch must resolve to its admitted commit; detached worktrees
have no named branch to resolve. Git may remove the empty admin container only
when discovery's remaining entry set was this candidate alone. The inventory is
reduced by only this candidate after all confirmations succeed; peers' saved
identities remain pinned for their own later checks. Failed confirmation remains
partial/unknown. These are sampled observations, not a racing-rename fence.
There is no repair/prune/housekeeping authority, new classification, timer/budget,
stop-file, report or audit-key change. Existing `censuses`/`topology_reads` count
full discovery proofs only; own/shared checks appear in existing Git/entry/duration counters.

Worker report publication batches up to 32 nonmutating checkpoint requests.
The initial report, first initialized org state, outer run boundaries, every org
exit/error/expiry and each removal intent still flush through the unchanged
exclusive-pending, no-follow,
descriptor-relative atomic writer. Intent is published before fresh destructive
admission; publication refusal prevents that deletion. A crash may leave older
keep progress, never a completed-night claim or a confirmed unpublished effect.
The parent still must prove stop/reap and publish closure before night.complete.

THR307 seq337 package step 2 uses the review revision 3 coverage definition.
The authoritative classification table is `_CLASSIFICATION` in `disk_sweeper.py`.
Candidate-own missing, cyclic or malformed task ancestry retains that candidate
only; unknown job status or active-job ancestry still holds the whole org.
A uniquely recorded missing worktree folder is retained locally only after the
full existing no-follow census/pointer/ancestor proof; its recorded location
protects containing candidates and it is never repaired. Unknown-location admin
residue ALWAYS prevents a complete night. Located inspected keeps and proven
listed TASK arrivals can satisfy coverage; unknown discovery/shared holds,
unreached/in-flight/partial effects, operational errors or an unpublished report
cannot. Positively classified ordinary non-clone folders are listed exclusions;
a configured clone with missing `.git` or unsafe/unavailable evidence stays unknown.
The empty-scope Git prune is removed; seq361 narrows registration proof as above.
JSON and matching org audits carry `coverage`, `night`, policy, inventory windows,
exclusions and deferred arrivals. Worker-only JSON is unproven until the parent
records stop/reap and a successful worker return code within the original budget;
the prior-night check also requires matching summary audits for loaded orgs.
Interrupted-removal intents and bounded prior
report provenance are reporting only, never authority to finish, repair or retry.
At startup and before each existing night, the daemon records the previous
expected missing/incomplete night once per loaded org in existing audit rows
(empty task id, `daemon`, action `disk_sweep_night_notice`) and the daemon log.
This is a record, not delivery to the founder; delivery awaits the founder's
choice. A daemon that stays down cannot record. A suspended stop-file night is
not complete, with explicit reason `scheduled_suspension`. There is no new timer,
catch-up, retry or marker reset. See the maintained nightly sweeper spec's
“Coverage and classification” section for fields, limits and assumptions.

THR307 seq337 package step 1 adds observation-only candidate `measurement`,
org/clone `measurements`, run/org `stop_cause` and bounded once-per-run retained
report history. A report-count or aggregate-byte boundary preserves validated
dates and exposes `measurement_history.status=bounded_window`, `reports` and
`bytes_read`; `kept_since` is the earliest recorded retained date in the window
actually read, including safe carried dates, not an exhaustive-history claim.
Invalid/unsafe or individually oversized reports still expose unavailable
history and discard partial dates. The existing loader-code `revision`,
report/audit keys and empty-task/daemon envelope keep their meanings; the audit
retains the same org projection. No extra candidate observation or
measurement-only publication is added. Kept size is `unknown` without an existing
complete snapshot; interrupted effects after the last checkpoint remain unknown.
See the maintained nightly
sweeper spec, “Measurement-only additions”, for exact counter/history bounds,
write-confirmation lag and measurement-failure behavior. This grants no cleanup
or configuration authority.

One daemon-wide operator control is `<daemon_home>/disk-sweep/stop.json`.
Its only supported content is a JSON object containing exactly `stop` with a
real Boolean: `{"stop":true}` suspends scheduled deletion for all orgs;
`{"stop":false}` or a genuinely absent literal file permits the default policy.
The control is read afresh once per regular scheduled attempt, after the normal
same-night reservation and before native writer reservation or worker launch,
inside the shared1800s budget. Invalid/unreadable/oversized/truncated/changed
content, wrong/extra/duplicate keys or types, invalid UTF8, symlinks (including
dangling links or aliased parents), hardlinks, directories and special files
visibly suspend. Only final-file ENOENT means absent; other I/O failures suspend.
Malformed control does not prevent daemon/org startup. Operators alone write or
remove this local file; there is no per-org override, setting/API or new schedule.
Suspension logs its cause and, when publication is safe, writes `outcome:
suspended` with daemon-scoped `scheduled_admission` (`path,state,reason` and an
error when invalid) in the existing summary/audit payload. All orgs remain
unreached, with no worker/PID, reaping, removal-byte or successful-sweep claim.
The existing audit empty-task/daemon envelope and org ordering remain. Marker
and report reads/writes traverse literal no-follow parents; publication uses a
new exclusive pending inode and descriptor-relative replacement. A missing or
aliased parent, aliased/hardlinked/special final metadata or existing pending
entry refuses without writing through that path. Scheduled work never creates
a missing control parent. Refusal is visible through the existing daemon log;
a summary or org audit may be unavailable and must not be claimed as persisted.
Only manual preview can create missing report parents, with no-follow traversal.
After the single stop observation, the actual initial date summary is published
before any native writer reservation. Allowed admission initially records
`incomplete`, empty org results and all orgs unreached, without a finished/PID or
mutation claim. Unsafe date-summary or pending metadata therefore refuses with
zero reservations or worker effects. Later checkpoint/publication failures after
genuine reservation retain native uncertainty; this initial observation is not
a fence against subsequent filesystem changes.
These are filesystem observations, not a racing-rename fence or hard real-time
certification. Publication failure never permits deletion. Manual `--dry-run` remains usable and nonmutating with
true, invalid or absent control; it may write its existing reports/audits.
Removing/fixing the file affects the NEXT existing scheduled attempt only:
no same-night catchup/retry or marker reset. This is a run-admission boundary;
writing stop does not cancel an already launched worker or promise a hard
real-time stop. Existing deletion/ownership/age/containment gates still apply.

Founder THR307seq134/136 makes scheduled deletion effective for EVERY normally
admitted org, including missing config, legacy off/dry_run/on and newly admitted
orgs. The obsolete `disk_sweep` key is ignored regardless of shape/value; there is
no per-org opt-out or replacement setting. Unrelated config validation remains.
Reports carry actual `mode` (scheduled on, explicit preview dry_run), config digest
and no `configured_mode`. Explicit manual preview inventories even legacy off.
This is independent of `workspace_cleanup` and its unchanged legacy settings.
Machine-local03:00 (not org timezone), next future occurrence only, sequential org order and one1800s monotonic
batch budget. No cursor/rotation or candidate count cap. Unknown eligibility and
unreached scope retain; the owned worker process group is stopped on deadline or
shutdown. `output/` and durable scratch manifest/lock siblings stay excluded.

The owner must be completed, failed, cancelled or superseded. Normally its
structural root must also have ended and have no unfinished lineage job.
Only [Phase1 task directories](../specs/2026-10-15-nightly-disk-sweeper.md#phase1-task-temporary-roots)
may qualify under an open root (THR-407 seq68 item 2). The owner's recorded
completion must be timezone-aware and at least six hours old. Unfinished
owner jobs still veto removal. So does any unfinished job in the org whose
script or working directory contains the literal task ID, ignoring ASCII case.
No left delimiter is required and only a following ASCII digit extends the ID.
Live briefs naming the scratch path also veto removal across the org, ignoring
ASCII case in `task-tmp/<TASK-ID>`.
Completed, failed and rejected jobs skip lineage lookup. Unknown job status
or unresolved active lineage retains.
Under Founder THR307 seq194 item2, nested Git repositories and `.git` files/
directories, Unix sockets and FIFOs inside admitted task scratch are disposable
under either Phase1 ownership rule. Under Founder THR307 seq405,
a registered linked-worktree checkout (or an unreadable, oversized or changed
regular `.git` file) retains its scratch root with
`registered_worktree_in_scratch:<absolute .git path>`, naming the exact gitfile
path. This is a located, item-scoped keep at the scratch root and does not by
itself make the night incomplete. Nested `.git` directories, readable
submodule-style/non-worktree or dangling gitfiles, sockets and FIFOs remain
disposable. Tasks creating linked worktrees in task-tmp must remove their own
exact registered worktrees with non-force `git worktree remove` before
completion; the sweeper never prunes, repairs or removes their registrations.
Outside hardlinks on payload files alone no longer keep either phase (THR307
seq448; TASK-20445 step3). Each fresh complete snapshot counts its own inode
names; only non-directory payload with nlink greater than that count is shared.
Directories and currently unshared files always use one-hour mtime+ctime age;
shared payload uses mtime only. No formerly-shared age exemption exists: a folder
left holding a last name waits for its ctime to age, usually until a later run.
A metadata-only change, or a write with the old mtime restored, on a shared file
is not seen by the age rule. Comparisons keep exact identity/type/mode/uid/gid/
size/mtime, relaxing only witnessed shared nlink/ctime movement. Permission
repair changes directories only, never payload mode/owner/content. A writer's
changed stable fields cannot enter the own-unlink record. Zero-credit encounters
do not consume later credit; only confirmed complete, observed-exclusive removal
earns positive credit once across all orgs. Dry, failed, partial or uncertain
removals earn none; physical_freed_bytes remains null. Strict Git/control/report/
pending/stray-socket hardlink rules, historical unknown_external_hardlinks parsing
and the separate agent workspace-cleanup procedure remain unchanged. See the
[precise payload/platform/race contract](../specs/2026-10-15-nightly-disk-sweeper.md).

Socket/FIFO handling uses no-follow
stat/allocation and contained unlink, never endpoint/content I/O. Linux uses
metadata-only O_PATH descriptors, including post-unlink inode observation.
Darwin never opens any leaf: immediately before unlink it checks no-follow
metadata through the verified parent fd, using the strict metadata signature or
the witnessed shared-payload relation and documented own-unlink adjustment.
Darwin requires validated native getmntinfo/statfs mount evidence; unavailable or malformed evidence retains. It loses post-unlink
observation and accepts the non-atomic stat-to-unlink window within the existing
same-UID threat model, without an atomic identity guarantee. See the
[maintained disk-sweeper contract](../specs/2026-10-15-nightly-disk-sweeper.md)
for the exact platform and hardlink contract. Devices/unknown special types retain. Worktrees and
Git metadata keep strict special-object checks; all ownership/jobs/age/link/
mount gates and durable manifest/lock/output exclusions remain.
Recursive one-hour age and no-follow/same-filesystem containment apply to both
phases. Directories and files unshared in the current fresh snapshot use
mtime+ctime; outside-shared payload files use mtime only. Git additionally requires
owned registration,
clean/nonignored-untracked status and HEAD reachability through retained local
branches/remotes; branches remain. Any different linked registration strictly
beneath the candidate retains that containing worktree, including ignored,
detached and nonmatching task-root names. This uses every row of discovery's complete
reciprocal census, at admission and the final checks before remove, repair and
retry; siblings such as TASK-10 do not retain TASK-1. Other ignored contents
inside an admitted worktree remain disposable. Git removal
is nonforce, with at most one fully refreshed contained repair/retry. Dry run
never chmods/removes/prunes. At discovery, before trusting Git exit0, a complete
no-follow linked-admin census reconciles entries, metadata pointers and worktree backlinks
with Git output and literal task roots. Founder THR307seq235 approving234 permits
ordinary local index/HEAD/auxiliary read/change errors to retain exactly their
proven registration, with its metadata path/native cause, while independently
validated same-repository peers progress. At discovery, complete literal names,
fresh identities, canonical unique reciprocal mappings and containment must first
be proven BEFORE Git. Missing mapping/enumeration/entry, alias/hardlink/special
metadata, conflict, unknown descendant location or unexplained output discrepancies retain the shared
repository scope. All proven paths, including locally uncertain ignored/detached/
non-task descendants, protect containing trees. Local retention is latched for the
attempt, never clearance; lost attribution widens refusal. Fresh topology/pointers,
containment and own metadata govern every admission and final remove/repair/retry/
confirmation; ordinary sibling auxiliary churn does not poison own admission.
Local unknowns observed at discovery keep discovery partial with exact scoped causes,
known-only counts and null uncertain allocation/physical freed space. Earlier effects remain honest:
confirmed root/admin/registration absence permits credit despite a sibling-local
error; shared confirmation uncertainty preserves effects without unverified credit.
A genuinely absent admin
with primary-only inventory and no task roots remains valid. Partial discovery
and uncertain Git-prune scope prohibit prune.

Manual dry run: `python -m runtime.daemon.disk_sweeper --dry-run --runtime-root
/absolute/runtime` (one command). JSON is in `<daemon_home>/disk-sweep/`; existing
org audit action is `disk_sweep_summary`. Allocation is inode-deduped and successful
removal-attributed; retained/partial/unreached bytes and physical freed space stay
unknown, whole-disk percent is context only. Below20% is flagged in audit/JSON;
no new notification interface. Founder THR307 seq117 removes general OS-process
eligibility inspection from this nightly sweeper, including process namespace,
cwd/root/exe/fd/environment and the former four-name/zombie policy. Top-level
JSON and org/audit `process_scope` distinguish the seq445 root-socket pathname
veto from unchecked general process usage;
`process_exemptions` remains an unused empty compatibility field. This claims
neither process absence nor executable authentication. Filesystem mount boundaries
still retain via `/proc/self/mountinfo` on Linux and validated native
getmntinfo/statfs evidence on Darwin; unavailable or malformed mount evidence
retains. See the [maintained disk-sweeper contract](../specs/2026-10-15-nightly-disk-sweeper.md)
for Darwin's no-leaf-open signature checks and accepted observation/race limits.
Other owners' legacy/root-terminal process gates are unchanged. Ended tasks/root
status does not prove OS-process quiescence.


See the [full current contract](../specs/2026-10-15-nightly-disk-sweeper.md)
for evidence semantics, limitations, finite disposable verification and staged
operational acceptance. The bounded `--corrections-only` lane now runs C1–C7 plus S1–S5 (cases8–12),
with finding-specific selection through `--correction-cases`; C4–C7 cover all-org
deletion, every legacy preview, fresh admission/retry and partial/native reporting.
C3 retains its no-process-inspection assertions at Python
syscall boundaries while allowing real Linux self mountinfo reads. Task/job/clock inputs
are synthetic; filesystem/Git/config/JSON/audit projection are real. Historical case9/10
terminal-lineage expectations are superseded; active/unknown refusals remain.
The mount/process-root isolation fixtures remain SKIPPED/UNEXECUTED under seq62.
The separate historical isolation source supports disposable namespace boundaries. Run as the ordinary user; only its
private helper is mapped root. Missing capabilities return77/UNAVAILABLE, never
PASS; no privileged fallback or new automated check is authorized. Source
publication alone does not change loaded code. Root TASK12353 owns reviewed
delivery, normal rollout/serving verification and seven actual scheduled on-night
receipts. Founder seq134/136 already authorizes all-org activation after delivery,
without another activation decision. Original TASK11742/JOB4898 recovery and
root11948/PR1128 keep their separate ownership/evidence. Seven legacy agent
sessions remain until seven actual approved on-night observations and separately
approved cutover; no manual cleanup fallback.

## Org Config: Workspace Cleanup

`workspace_cleanup.enabled` is a boolean scheduler switch that defaults to
`true`; setting it to `false` disables the daemon-managed cleanup scheduler. When
enabled, the scheduler evaluates the daily local 03:30 occurrence in the org
timezone, comparing existing occurrences as UTC instants (skipping nonexistent
spring-forward times and taking the first `fold=0` instance of ambiguous fall-back
times), with exactly one post-warmup current-window catch-up, no historical backfill
and no rolling 24-hour or seven-day trigger cooldown.
`workspace_cleanup.reclamation_actions_enabled` is separately strictly boolean
and defaults to `false`. When true, the bounded pre-agent reclamation hook may
select and revalidate finite canonical targets before invoking the existing
consumer; it acts only on a third-or-later cleanup ordinal whose preclaim owner
is assigned to a registered in-memory `TeamsRegistry` agent and reconciles to
the invocation's initial successful claim (the first two runs stay
report-only), under one shared one-second deadline and at most 23 read/load
admissions with at most five best-effort consumer calls and no refill or
recovery. `false` prevents those action admissions and affects later admissions
only; it cannot revoke an already admitted call. Malformed values retain the
shared loader's existing error behavior.

Routine scheduled and exact-marker manual cleanup reports remain durable on the
existing agent page via ordinary completion/results (THR-259 seq418). The scheduler
admits a clean-root task without report-thread configuration, lookup, ID allocation
or composite creation. Task ID allocation, composition and ordinary insertion stay
synchronous under `org.db_lock` after awaited measurement; enqueue follows successful
insertion. Complete marker history, ordinals, cadence and deduplication are unchanged.
There is no routine thread posting/reuse obligation. Preserve all historical threads,
messages, associations, results and audits, explicit founder-requested coordination,
truthful anomalies/partial failures/unknown bytes/independent verification gaps and
the current-session final `happyranch report-completion` callback. Exact manual
first-line display eligibility (alone/LF/CRLF) neither creates trigger audits nor
changes daemon count or action authority. Runtime and canonical bundled-skill
rollout require separately authorized deployment after merge.

Cleanup activity uses three nonunique indexes installed with `IF NOT EXISTS`
after legacy columns exist: tasks(assigned_agent,created_at DESC,id DESC),
audit_log(task_id,agent) where action='workspace_cleanup_triggered', and
task_results(task_id,agent,id DESC). Existing definitions are not validated;
reader SQL, history and cleanup authority are unchanged. Breaker listing/mint
use sequential `await asyncio.to_thread` calls and the original DB RLock, also
used by close. Removal can log a sweep error; cancellation can leave a worker
running and a committed pending token for later attached-tick recovery. No
org lifetime lock, worker drain or new shutdown guarantee is added.

The daemon-composed daily brief and manual dispatch both follow the ONE shared
`workspace-cleanup` TASK system contract (`requires_repo=false`; source
`runtime/skills/bundled/workspace-cleanup/SKILL.md`), whose exact manual first
line is `HAPPYRANCH SYSTEM WORKSPACE CLEANUP RUN (manual-dispatch)` (an unmarked
manual request is inventory-only). Its bundled read-only
`scripts/check_path_use.py` applies the approved THR-259 seq185 scanner rules. Daily and manual cleanup require fresh
[owner-idle proof](contracts/jobs-and-cleanup.md#workspace-cleanup-owner-activity)
even for clear scans. THR-407 seq107 allows inconclusive scans only with that
proof. Positive use vetoes. A fixed login/session daemon (sshd-session, systemd --user, (sd-pam),
ssh-agent, gpg-agent, gcr-ssh-agent) qualifies only by exact readable process
name AND exact bounded cgroup role and is deliberately uninspected; any other
unreadable same-user process is `unknown`.

Preparation and outer-batch evidence use the packaged `prepare_cleanup.py` and
`observe_cleanup_batch.py` (THR-259 seq506). Compare explicit aware terminal
instants, preserving original strings, exact inclusive604800/86400-second floors
and both action-time rechecks; naive/missing/malformed/changed times refuse.
Freeze cap40 with historical overlap exclusions and no refill. Useful preparation,
honest complete empty/no-repo evidence and incomplete enumeration are distinct;
empty leaves retain native inventory/peer/history receipts and emit no request.
Render one supported task/session-bound request with omitted or relative cwd,
actual remaining budget and preserved TMPDIR; submission rejection/uncertainty
ends that attempt without an alternate or retry. The outer host observer requires
readable self context, host-init/unstacked proc and protected/mount metadata,
including workspace .codex/.aws without credential-content reads. Root PID1
namespace denial is diagnostic, without a new equality veto. An incomplete
baseline admits no batch; native batch failure and postcheck failure/drift both
remain nonzero/incomplete with their original causes. Only the default packaged
batch/candidate runner executes; scanner/action gates are unchanged. Local report
or persisted result is distinct from canonical lifecycle/output publication;
failed/unpublished evidence overrides local success. Known-excluded nonempty inventories finish no-action only with verified
same-bound preparation, original/copied inventory and manifest/history hashes,
owner/native receipts and independently consistent excluded rows; a state label
alone is insufficient. Result admission/pending remains separate from evidence
completeness: missing inventory/baseline/postcheck stays blocked/nonzero. Native
batch argv/cwd/exit/raw is persisted before postwrites; after/sequence write
failure retains source/binding and both causes as unknown/nonzero, using bounded
captured cleanup_sequence_fallback JSON if the sequence cannot be persisted.
JSON writers flush, fsync and close a one-attempt .NAME.pending sibling before
publishing the canonical name with an exclusive hard link; existing canonical or
pending evidence is never replaced. Pending siblings remain evidence, are never
consumed as canonical receipts, and need no unlink for failure safety. This does
not add a directory-fsync/crash-durability guarantee. On observer write failure, report
--sequence must select the exact captured cleanup_sequence_fallback JSON file;
report retains its native batch/source/binding/write causes, blocks even against
success-valued pending bytes, and separately retains admitted-result/pending facts.
A missing canonical sequence also produces blocked intent with an evidence error.
The local evidence ordering is attempt envelope → fresh native gates → canonical
eligibility → first mutation → native terminal outcome → verified fsynced journal
append → canonical reference-only acknowledgement → whole-coverage admission.
The batch journal is the sole ordered outcome ledger. Direct Bash use needs the
same bound manifest/history/journal/evidence sink; stdout alone grants no action.
Cache isolation-directory creation is mutation. Failed rename/rmdir causes and
separate original/cache/directory identity and measurements survive; only positive
restoration/absence/source/status/raw-index proof admits safe refusal. Residue or
uncertainty halts. Git read observations suppress optional index refresh.

Each attempt and acknowledgement uses the existing exclusive pending write,
flush/fsync/close and exclusive hard-link publisher. A canonical file with its
identical expected staging sibling is valid; pending alone, conflict or collision
is not. Acknowledgements reference binding, envelope/eligibility identities and
exact journal prefix/row range/hash/ordinal, without a second success ledger.
Batch resume and report preflight the entire bounded namespace and journal before
any skip/admission; orphan or unacknowledged terminal evidence blocks, including
when fallback is missing/truncated. Explicit native failure/interruption wins over
readable files. Same-batch acknowledged prefix progress and later enclosing native
batch/sequence/postcheck completeness are separate prerequisites. No automatic
recovery or directory-fsync/crash-atomic guarantee follows. Historical bytes remain
historical, with missing new-contract proof explicit; never rebind or retry them.

Captured native uncertainty (output cap, timeout, spawn/capture failure, signal or
failed publication) is distinct from a fully captured ordinary nonzero gate
denial. The writer and every eligibility/coverage/resume/report reader retain
the native cause and block action or next admission, even with healthy enclosing
files or missing fallback. Native action/capture children inherit the candidate
cancellation group. The batch stops and reconciles its owned group before
terminal observations; outer capture allows that cleanup before forced kill.
Residual or unproven survival is unknown and unsafe, never clean completion or
permission to retry. Possible mutation remains partial/unknown without reuse.


A genuine bound completion callback is the final session action. This repair grants no cleanup allocation.

The shared procedure executes that scanner only through a task-bound,
host-visible HappyRanch job and validates a closed-schema, non-truncated receipt
binding task/session, actual job, stored execution identity, terminal result,
complete output totals, and scanner coverage; direct in-session fallback is
forbidden. Candidate-related task and trigger evidence uses complete paging
rather than an org-wide history cap. PR evidence is completely paginated and
repeated, with every open, closed-unmerged, duplicate, changing, conflicting,
or malformed result refusing. Preservation accepts the existing durable ref,
an owning origin task branch whose head equals or descends from the candidate,
an owning-task merged PR, or an any-task merged PR whose confirmed head
contains the candidate. An existing owning branch is authoritative:
non-containment or failed containment evidence refuses without merged-PR
fallback. The last route requires complete stable double-read
discovery, merged/default-branch confirmation, and a separate complete stable
compare; discovery alone and other-task unmerged PRs never count, while an
owning-branch unmerged PR still refuses. Merged integration may not preserve
original commit topology. Dirty whole worktrees remain protected, with the sole narrow exception
of a literal root `.venv`/`node_modules` cache whose removal leaves tracked
source bytes and Git status unchanged.
The containing worktree must be at the owning primary's exact registered
`.claude/worktrees/<TASK>` location on `task/<TASK>`. A complete no-follow
`lstat` walk before and at action time refuses nested mounts, cross-device or
foreign-owned entries, protected descendants, incomplete evidence, and drift.
Root-plus-descendant byte accounting precedes action; a success receipt requires
literal absence and unchanged protected-path identities.

## Terminal task-worktree reclamation

There is no configuration switch or cadence for future root-terminal release.
All four terminal states (`completed`, `failed`, `cancelled`, `superseded`)
trigger the original post-commit owner once for the actual parent tree,
including NULL-parent workflow tasks. Child deferrals become advisory only in
this root pass; all current independent preservation gates remain. Child hooks
retain their one-task/five-second policy and recorded deferral gate.

Root batches share10s work/0.5s DB/50ms lock admissions,1s report,1s owned-group
reap,16 events/256 nodes/depth64/page64/16 attempts,5s clipped candidates,
1MiB capture/256KiB receipts. This is a conditional 12s ordinary-I/O target,
not preemption of SQLite/fsync/kernel I/O. Interrupted start never retries;
incomplete closure gives zero removal and explicit frontier/remainder.
Verified success requires absence, unregistration, preserved branch and
protected identities; possible partial action or report anomaly halts.

The shared safety helper and unchanged packaged same-user scanner serve root
release; async owners await the finite pass off-loop outside locks. Manual/daily
retain their authenticated host-job scanner, age/ordinal/peer/history/cache
gates. No boot history scan, recurring continuation or rollout authority is
added. `workspace_cleanup.enabled` and
`workspace_cleanup.reclamation_actions_enabled` retain their separate meanings.
See [the full owner/evidence contract](orchestrator-contracts.md#forward-only-terminal-task-worktrees).

## Agent Configuration: Single Source of Truth (THR-095)

**Founder-ratified invariant (THR-095 option B):** Every piece of agent
configuration has **exactly one authoritative store**. Two surfaces for the
same value is a breach. There is no precedence ladder — the founder explicitly
rejected resolution-order ladders as a design pattern.

For org agents, the single authoritative store is the **org frontmatter**
(`orgs/<slug>/org/agents/<name>.md`, parsed as ``AgentDef``). The three fields
that were previously dual-surfaced — ``executor``, ``repos``, and ``model`` —
are now read and written **exclusively** through ``AgentDef``:

| Field | Authority | Consumer |
| --- | --- | --- |
| ``executor`` | ``AgentDef.executor`` | ``_resolve_executor_name``, ``thread_runner``, ``dream_runner``, ``wake_runner`` |
| ``repos`` | ``AgentDef.repos`` | ``list_agents``, ``init_agents`` clone loop |
| ``model`` | ``AgentDef.model`` | ``_resolve_model_name``, ``_resolve_agent_model`` |
| ``model_provider`` | ``AgentDef.model_provider`` | optional built-in CLI routing, see [Model provider](agent-executors-and-permissions.md#model-provider) |
| ``reasoning_effort`` | ``AgentDef.reasoning_effort`` | task/thread/dream/wake/schedule launch selection |
| ``allow_rules`` | ``AgentDef.allow_rules`` | (already .md-only before THR-095) |

The workspace ``agent.yaml`` file is **no longer read or written** by any
org-agent path. A one-shot startup migration (``migrate_agent_yaml_to_frontmatter``,
idempotent, runs on every daemon start) copies any residual ``agent.yaml``
values into their owning ``.md`` exactly once, then deletes ``agent.yaml`` and
writes the ``.agent_yaml_consumed`` sentinel. The reserved legacy name
``system_assistant`` is excluded before any YAML read or sentinel write.
Retired assistant workspaces remain inert; startup never repairs or consumes them.

See also: `docs/agent-guides/orchestrator-contracts.md` (resolver contract),
`docs/agent-guides/agent-executors-and-permissions.md` (executor surface).

### Optional model provider

Store `model_provider` only on the agent. Preserve omitted values on the same
executor, drop them on a switch and validate the resulting selection before
publication. If a residual YAML import would switch executors with a retained
session ID or nonzero watermark, the importer skips the agent. It leaves the
YAML unconsumed for correction without marking the batch uncertain. Use the
audited switch first. The importer validates the selection even when the
definition appears unchanged. Omitted executor defaults to Claude. A supplied
executor must be a string. Model accepts a string or null. Quote numeric IDs.
An incompatible selection stays unconsumed and can be corrected and retried.

### Optional reasoning effort

Built-ins accept case-preserving fullmatch `[A-Za-z][A-Za-z0-9_-]{0,31}` through shared `model_effort_args` validation; historical catalog values are metadata, not a membership gate. UI uses plain text: blank on explicit Save maps to null/default, without trimming or truncation. Explicit wire/direct empty strings refuse; CLI clear retains its existing meaning. Custom adapters still require approved declared-value membership (at most16 lowercase identifiers); legacy/model-only effort controls remain disabled with saved values visible. Token acceptance proves syntax/transport only, not native model/account support.

With explicit effort, OpenCode requires nonempty provider/model slash components (additional model path segments allowed), no whitespace/control/NUL, at most one # and a nonempty embedded variant byte-equal to effort; it composes one literal `-m provider/model#effort`. Unset preserves the original model transport. Pi recognizes only its existing finite thinking suffix set; arbitrary safe colon suffixes do not become native thinking syntax. Codex passes `--effort` once followed by the literal value on both `exec` and `exec resume`.

Bounded evidence does not verify dynamic manage_agent update/enrollment at runtime (source only), native models/accounts, full task/thread/dream/wake/schedule lifecycles, host/callback or custom contained-wrapper prelaunch. General integration including callback is SKIPPED THR243seq42; former Python units are RETIRED. No ad hoc Product E2E or protected mutation/repetition proof is authorized.

`reasoning_effort` is optional frontmatter beside `model`, never a second YAML store. Omitted updates preserve it; explicit `null` clears it. A real CLI change clears omitted model/effort; an explicit new pair is validated together. Unrelated whole-definition writes preserve the field. The residual YAML importer preserves it for the same CLI, clears it on a CLI change, and refuses incompatible model/effort before replacing canonical content.

Built-in tokens follow the shared grammar above; approved custom input-v2 declarations retain finite membership, surfaced through existing executor prerequisite metadata. Unset preserves existing model transport and emits no effort override. Static support says nothing about the chosen model/account accepting a level. OpenCode requires `provider/model`; embedded OpenCode `#variant` and recognized Pi `:thinking` must agree with explicit effort. See the [current contract](../specs/2026-10-11-agent-reasoning-effort.md) for mappings/defaults and compatibility limits.

## Session Timeout Resolution

`Orchestrator._resolve_session_timeout(agent_name, task_id=...)` walks three layers:

1. Task override: `tasks.session_timeout_seconds`, set via `happyranch revisit ... --session-timeout-seconds N` and inherited by children.
2. **Org override**: `org_settings` DB table, section `session_timeout_seconds` (THR-095 single-store).
3. Code default: `Settings.session_timeout_seconds`.

Positive integers only. `<= 0` or non-int raises at parse time. The `agent_name` argument is unused but kept for call-site symmetry. Legacy `session_timeout_seconds` in agent frontmatter is silently ignored.

## Thread upload file settings (P4 B1, P10)

Founder **THR-413 seq71 (2026-12-10)** makes private large uploads always on
for every org. The built-in policy is exactly 50,000,000,000 bytes total,
40,000,000,000 bytes warning, `refuse_files_over_10_mib`, and a
10,000,000,000-byte free-disk floor. These values are founder-reserved: no
configuration, environment, settings or API override and no on/off switch.
`orgs init` no longer writes upload keys.

The legacy top-level keys `private_thread_storage`,
`private_thread_free_disk_floor_bytes` and `large_thread_uploads_enabled` are
ignored, including partial/invalid blocks and a false switch. They are harmless
and may be deleted by the operator. Loading never rewrites or strips them and
emits no per-load warning. Settings saves retain them as unknown keys through
the existing round-trip path. Every org inventories usage automatically.

The 50 GB total applies to incoming files **over 10 MiB (10,485,760 bytes)**:
`used + reserved + incoming <= 50,000,000,000` admits, including equality.
Larger totals refuse new large files; files at/below 10 MiB may cross the total
but still need disk and inode headroom. Reads continue. At/above 40 GB,
`used + reserved >= 40,000,000,000` warns on selection/status. A warning never
refuses an otherwise admissible file. Quotas are per org; filesystem headroom
also accounts for other orgs' outstanding allocations without exposing their
usage in the current org's response.

### Private thread storage operations

There is no separate private-storage operations contract outside the
P6-owned upload contract, so this section owns P10 operations guidance.
The **10,000,000,000-byte free-disk floor** is the fixed founder-reserved
policy, **not a provisioned storage guarantee**. Reserve it
once per filesystem (the maximum applicable floor), not once per org.
`available - outstanding_unmaterialized - new_disk_reservation >= floor`
admits at equality; one byte below refuses every configured writer, including
legacy/guest files at or below 10 MiB. The small-file exception applies only
to the org total, never to the free-disk floor or inode headroom. The disk
reservation includes the rounded copy and bounded journal/block/inode
overhead. External writers can still exhaust the filesystem.

After a complete inventory refresh the existing daemon operations log emits
`Private thread storage warning` at/above the warning threshold, with only
the current org slug, used bytes, reserved bytes and warning threshold.
The values come from `capacity.usage()` over the persisted
`thread_file_usage_v1` epoch, not a new directory scan or a zero fallback.
Refresh runs off-loop in bounded slices and then on the existing minute timer.
No filenames, authored metadata or another org's usage appear in the warning.
Incomplete/unsafe inventory remains `usage_unavailable`, never healthy zero.

Each upload service starts with large admission **closed** on every process
start and later org attach/re-attach. Files over 10 MiB (and unknown lengths)
refuse with `usage_unavailable` until proven send/upload recovery finishes and
a successful `restart=True` inventory, started afterward, completes. An old
persisted complete epoch cannot open admission. Failed/unproven recovery and
unavailable inventory keep it closed; the normal lifecycle tick retries.
Small files retain their existing recovery-time behavior and all disk/inode and
content checks. Capabilities still report enabled/configured throughout.

An unrecorded legacy custody handle (`recorded=False`) closes admission in RAM.
All already-admitted native writers/body lifetimes and publication workers,
including that handle, must drain before a new restarted inventory can reopen
it. An inventory started before drain cannot qualify, even if it completes later.
Untracked/external writers cannot supply in-process drain proof: keep admission
closed through that uncertainty until the next proven daemon-start recovery and
fresh epoch. No timeout or cached epoch proves a drain. Later org attachments
retain the existing no-borrowed-startup-proof rule; unproven attachment recovery
keeps large admission closed until a proven daemon start.

No retention, expiry or automatic deletion of sent private files is introduced;
existing files are never evicted to fit the total. Temporary staging is unchanged.

P5 reserves/materializes/releases through the same publication seam for
standalone, multipart/private-compose and guest writers. See the
[upload lifecycle contract](contracts/thread-file-uploads.md#b1-daemon-lifecycle-and-built-in-policy)
for storage shape, actual lock-proof recovery, two P5 hooks, the later-loaded-org
limit, off-loop minute refresh/expiry and joined close order.

## Org Settings Storage (THR-095)

The 5 settings-API-writable operational knobs — `dreaming`, `threads`, `session_timeout_seconds`,
`working_hours`, `reviewer_agents` (no web control since THR-336; API only) — are stored in the **`org_settings`** SQLite table (same per-org DB
as `tasks` / `audit_log`). `org/config.yaml` is a **git-tracked seed file only**;
later parsing for validation and org timezone inheritance cannot override
the effective dreaming settings.  The seed also
**strips the 5 writable keys from config.yaml** (one-time mutation, atomic
write) so the file remains clean thereafter.  Subsequent settings writes target only the DB (#408).

### Schema

```sql
CREATE TABLE IF NOT EXISTS org_settings (
    section     TEXT NOT NULL PRIMARY KEY,  -- operational sections; internal reviewer_agents_policy
    value_json  TEXT NOT NULL,             -- JSON blob for that section's subtree
    updated_at  TEXT NOT NULL,             -- ISO-8601 Z
    updated_by  TEXT DEFAULT 'founder'
);
```

### Resolution ladder

Every consumer site resolves through a **single documented precedence ladder**:

| Knob | Resolution order |
| --- | --- |
| `session_timeout_seconds` | `tasks.session_timeout_seconds` (per-task override) → `org_settings` DB row → `Settings.session_timeout_seconds` |
| `dreaming` / `threads` / `working_hours` | `org_settings` DB row → **dataclass code default** (OrgConfig field defaults, NOT config.yaml) |
| `reviewer_agents` | One snapshot of the value and internal `reviewer_agents_policy={"version":2}`. Structured state is `none`, `configured`, `missing` or `invalid`; only valid v2 plus `[]` means none. Missing/stale/invalid configuration refuses allocation and authority publication. |

**Code-default tier**: the fallback is always the Python dataclass default
(e.g. `DreamingConfig(enabled=False)`, `OrgConfig().threads_enabled=True`),
never a value parsed from `config.yaml`.  This is critical: after the one-shot
seed, `config.yaml` is **not** the read source for these 4 knobs — stale
seed-file values must never become observable.  The `resolve_org_setting_*`
helpers for those four knobs accept a `code_default` parameter that every call
site MUST pass as the true dataclass default. The reviewer resolver has no
`code_default` escape hatch: it requires a classified durable pair.

No site special-cases storage; every reader uses the appropriate
`resolve_org_setting_*` helper from `runtime/orchestrator/org_config.py`.

### Write path

For `dreaming` only, a partial write with no DB row starts from
`DreamingConfig()`, matching GET and the scheduler even when stale YAML
contains an opt-in. Existing rows merge recursively, preserving omitted
values and explicit zeros. The first seed (THR-095) copies supported
dreaming settings from YAML and strips the section from the file.
Ignore retired `agents` and `daily_cap` values of any shape in YAML, stored
JSON and PUT. After seeding, leave stale YAML untouched. A retired-only
patch leaves the dreaming row and its audits untouched. An explicit save
of a supported field, even unchanged, removes both retired keys from the
merged row. Keep the original before-image and include removed keys in
the audit tiers even when their values were null.
Other section writers retain their existing fallback behavior.

`PUT /api/v1/orgs/{slug}/settings/org` writes each patched section to the `org_settings`
table, with its `config:<section>` audit row **in a single SQLite transaction**
(atomic upsert + audit insert — a crash before commit rolls BOTH back).
After one-shot seed the DB is the sole settings write target.

### Audit

Each `config:<section>` audit row carries a `tiers` list of **exactly the keys
that changed** (not the full before-snapshot).  A partial threads update that
only changes `default_turn_cap` emits `tiers: ["default_turn_cap"]`, not
`["enabled", "default_turn_cap", "invocation_timeout_seconds"]`.  This preserves
`AuditLogger.log_org_config_write` touched-tiers semantics.

Audit rows are atomic with their settings row — a crash before commit rolls
both back (no split-brain).

### Seed migration

A **one-shot, idempotent** seed runs on the first daemon startup after upgrade
(`org/.org_settings_seeded` sentinel). It copies the current `config.yaml`
values for the four non-reviewer writable keys into `org_settings`, then writes
the sentinel. Reviewer establishment runs independently before this seed.
On subsequent startups the sentinel makes the seed a no-op. After seeding,
`config.yaml` values are ignored — the DB is the single authoritative store.

`reviewer_agents` has a separate, sentinel-independent transition before the
nonfatal general seed catch and before authority/profile publication. Under
`BEGIN IMMEDIATE`, the owner rereads both rows and commits necessary value,
marker and audit writes together; any error rolls back and refuses startup.
Unmarked legacy `[]` becomes `["code_reviewer"]`. An unmarked nonempty valid
array retains every reviewer-row column byte-for-byte, even when IDs are stale;
only the marker row and its audit are added. A missing row pins the old effective
YAML/active-roster value or isolated legacy `["code_reviewer"]` fallback. Corrupt
values or unsupported markers refuse; no history, timestamp or sentinel guesses
intent. Valid classified pairs reopen with zero reviewer writes or audits.
Seed/backfill cannot overwrite classified reviewer rows.

The internal marker is a strict closed object with a real integer version 2;
it is absent from OrgConfig, YAML, writable keys and PATCH models. It uses the
existing `config:reviewer_agents_policy` scope and `org_config_write` action with
exactly `{section, tiers, before, after}`. Its initial audit is `{}` to
`{"version":2}`, tiers `["version"]`. Legacy-empty conversion uses actor
`orchestrator` and a reviewer audit `{value:[]}` to
`{value:["code_reviewer"]}`, tiers `["value"]`, before the marker audit.
Deliberate repair of a malformed reviewer value records
`before={"value":{"invalid":true}}`, without copying stored bytes; an absent
reviewer row still records `before={}`. Both use `tiers=["value"]` and the
existing `config:reviewer_agents` scope, actor and four-key payload.
No schema, audit prefix meaning or historical snapshot changes.

The proven fresh org constructor initializes omitted reviewer config or explicit
`[]` as v2 plus `[]` before `add_org`; valid explicit active IDs win and config
read/parse failures refuse. An explicit Founder PUT may select active IDs or
clear with `[]` through the same atomic pair owner. Omitted fields preserve
policy; null/duplicates/blanks/unknown IDs are rejected; validate-only does not
stamp intent. A valid explicit replacement can repair an unmarked or valid-v2
reviewer value in a loaded org; it cannot downgrade a corrupt/unknown marker.
Cold-held-org repair remains separately scoped.

The dataclass and omitted YAML parser default is `()` (no reviewers). The fresh
constructor establishes v2 plus `[]` for omitted reviewer config, with or without
agents; a valid explicit reviewer selection wins. Restored roots without that
construction proof retain legacy treatment: missing rows and unmarked `[]` pin
the old effective reviewer using the isolated `["code_reviewer"]` compatibility
constant, independent of the empty new-org default. Readers never use defaults
to mask stale or invalid rows.
Settings returns configured syntactically valid IDs (including missing IDs) and
`reviewer_configuration={state, missing_agents}`; the list alone does not prove
validity. None invents no reviewer leg; explicit saved verdict expectations and
team/task review obligations still apply. Configured reviewer omission remains
a HARD REJECT and only explicit APPROVE advances downstream.

## Bounded Failure-Recovery (TASK-573)

Each attachment storage_key can be claimed by one task only, including within
the same tree. Each direct, child or then-leg list allows at most five refs;
keys must be unique across the entire initial decision, including siblings and
nested legs. Carrier top-level refs belong to the carrier; its first leg reads
through ancestry without a second claim. Initial fanout preserves both child
and nested attachment fields; later chain advancement keeps its existing rules.

Recognized initial pre-child errors include too_many_attachments,
duplicate_attachment, task_attachment_not_found, attachment_already_claimed,
invalid_attachment_display_name and unsupported_attachment_type. Feedback gives
the code, escaped key when supplied, and remediation. Correct in a genuinely
new authorized session/result; never replay the consumed result. Each
decision-owning task has at most TWO committed attachment-error feedback
opportunities shared across sessions and initial delegate/fanout/parallel.
Committed A consumes a chance even if B/enqueue is lost. The third recognized
error uses the existing root ESCALATED or nonroot FAILED disposition. A valid
correction after two remains eligible under current authority and revision
limits. Other authoring, revise, slice and total-step rules stay unchanged.
The exact-task append-only orchestration_step feedback audit adds
attachment_correction version1 with opportunity, accepted_result_id,
accepted_session_id, feedback_result_id and error_code. Strict history reads
validate genuine result/step associations; ambiguous history refuses without
repair. One synchronized BEGIN IMMEDIATE checks the ORIGINAL RetryClaim and
history/count, then commits A (feedback/PENDING) or the exhausted stop atomically.
B separately reserves the exact pending fingerprint through synchronous enqueue;
queue insertion is not a durable claim or crash-atomic exactly-once guarantee.
SQLite/OSError/transaction/postcommit failures retain their existing boundaries;
only six exact built-in ValueError shapes at initial validation/preparation
recover. Callback admission, receipt identity/history and once-only consumption
are preserved. Old schema readers do not enforce this new budget policy.
Stop tails use the captured winning owner and recheck before initiation. Existing
external cross-process/cross-await job, cleanup and notification limits remain;
source inspection supplies no behavioral or automatic-startup coverage.

Attachment authoring correction is distinct from failed-child lineage/revisit. It
creates no historical revival, successor or execution grant.
Keep task-only evidence in output/<actual-task-id>, report output_dir and use
supported recall. Do not reattach an already-claimed maker key to a reviewer.
For a distinct attachment handoff upload a fresh authorized copy with
`happyranch attach-upload --org ORG --as-agent CURRENT_AGENT --file /absolute/source`
within the actual authorized environment (upload has no --session-id flag).
Inherited access grants reading, not another claim. Never upload task-only
logs/screenshots/review packets to Shared Artifacts as an ownership workaround.


When a subtask fails, the parent task is re-enqueued for a bounded manager-wake
decision step — NOT cascade-failed. This replaces the pre-TASK-573 behavior where
any subtask FAILED unconditionally cascade-failed the parent without giving the
task owner a chance to re-ground.

Contract (founder-approved in THR-028, refined in THR-078):

1. **Bounded wake.** On child failure, re-enqueue the parent for a fresh
   decision step. The failed subtask's reason (`note` + completion report /
   error context) is available so the task owner can author an updated brief.

2. **Mechanical retry provenance (THR-078 / THR-091).** A manager may
   re-dispatch unchanged work or direct revised work with a valid
   `revisit_of_task_id` link to a same-agent FAILED child under the current
   parent. A current successor root may also link the same-agent FAILED child
   of a predecessor root when the bounded verifier authenticates every
   intervening recorded supersession (at most 20 root records / 19 edges).
   The final spawn transaction repeats claim and lineage validation after
   `BEGIN IMMEDIATE`; an unresolved local failure cannot be bypassed by a
   remote historical link. Original parent links and failed history remain
   unchanged. The link is historical provenance, not semantic brief
   comparison or automatic root escalation.
   A later COMPLETED or SUPERSEDED descendant retires earlier FAILED ancestors
   from causal selection (THR-183).

3. **Manager ownership on exhaustion.** A retried slice's second failure keeps
   its durable causal lineage and wakes the owning manager. It is not a runtime
   escalation or upward cascade. Any later manager-proposed escalation follows
   the configured THR-181 hook; inactive/static policy is not evaluator
   CONTINUE, and committed escalations remain human-resolved.

   Authority-v2 refusal follows the same structural split (THR-277): a
   non-root writes `authority_v2_refusal_task_failed`, terminalizes as FAILED,
   and wakes its parent through the fenced ordinary/recovery cleanup tail;
   roots retain the existing founder escalation. Startup classification of an
   `admitted` non-escalate causal result is read-only and does not fence the
   task from ordinary recovery in that boot.

   THR308seq133/127 uses one private Database/connection-bound startup reader
   invocation with optional authenticated exclusion-only anchors. Both discovery
   and exact getters reuse scalar candidate catalogues only after
   stable outside autocommit connection/data_version/total_changes/schema_version
   bookends enclose a pinned main-table coherent read under the RLock. Metadata
   eligibility allows main alone or main plus positively empty local
   TEMP with an empty filename, including TEMP initialized by workflow integrity
   validation. Its actual integer temp.schema_version joins both bookends and
   retained epochs; absent TEMP stays absent without probing it. Every attachment,
   unknown database shape or nonempty TEMP bypasses sharing. Create/drop ending
   empty moves the epoch. Default isolation, legacy autocommit and
   read_uncommitted=0 remain required. The existing final startup_authority_counts
   also records fixed scalar metadata-denial and TEMP-epoch movement reasons.
   Exact getters each open a current closure; no speculative target/hit/absence
   escapes before clean matching exit. Local writes (including rollback), other-connection
   commits (including results-only), schema/attachment/isolation/ownership drift
   or unavailable tokens clear all entries; only clean cleanup permits one
   fresh uncached fallback. Current identity/authority checks and shipping parsing
   remain fresh. THR308seq280 / ROOT14157 replaces historical ROOT12914
   complete-graph retention, 8-root/4096-row/8MiB caps and 16-position affinity.
   First chronological use fully fetches ALL root audit rows and ordinarily
   decodes EVERY truthy payload, including heavy histories and LAST siblings.
   A raw-key index reduces to scalar zero/one/many cardinalities and unique
   INTEGER IDs. Only those facts survive across roots; each original projection
   freshly fetches/decodes up to two selected rows by id AND root and reapplies
   predicates/closed checks. Missing/malformed/changed point evidence escapes
   benign absence adapters. Unsupported raw keys keep their own-ordinal original
   full path; no future canonical validation or reordered effects. Public
   readers/writers and shipping results parsing remain unchanged.
   Full raw/decoded/reducer frames end before another root/results parsing.
   Whole-epoch invalidation drops catalogues; last exact use (including skips)
   releases root descriptors/catalogues; exit releases all. Scalar input/output,
   actual maps/wrappers, one full root, selected buffers, results/parser and
   SQLite memory are data dependent, with no hard RSS/time or old byte cap.
   Separate full/selected fetch/decode and result-list counters plus monotonic
   owner spans are defined in [runtime lifecycle](contracts/runtime-lifecycle.md#synchronous-startup-observations).
   Disjoint load/discovery/exact/thread/residual is separate from inclusive
   build/sweep/schema/lifespan/server totals. Only successful same-app actual
   ASGI/listener startup records serving; the early listening log does not.
   Six runtime/count/memory/timing/speed cases remain NOT RUN, sensitivity PROOF
   NOT RUN under ROOT14157's accepted source gap; prior-root evidence remains
   historical. That ROOT14157 checkpoint grants no restart, new proof framework or inert skipping. Later THR308seq366/367 standing B closes independently authenticated terminal-root inert attempts after the loop on every boot; it requires the widened CHECK/readers and compatible-code rollback, with activation pinned to the merge commit. See [the current B contract](contracts/authority-policy.md#standing-startup-inert-closure-thr-308-seq366367-task-14648) for first/second-boot spans, counters and startup_partition.
   Attributable later exact/refusal failures quarantine the root before bounded
   logging, skipping all later same-root work; pending also excludes siblings.
   Ambiguous attribution fails task recovery globally. No early diagnostic append is added and local
   quarantine is not durable fencing. Unrelated roots continue only with known
   clean owned cleanup and a usable connection. Failed cleanup or unresolved
   COMMIT/connection state instead aborts the sweep, skips its entire finally
   worktree batch and propagates before state publication/serving. Caller-owned
   helpers preserve their transaction; full sweep entry refuses it before Pause
   or workflow effects. Earlier committed effects remain, with cleanup explicitly
   incomplete and no automatic retry/repair. See the
   [refusal safety contract](../specs/2026-09-29-authority-v2-schema-refusal-recovery.md).

4. **Chain-leg failure.** A failed chain leg clears the chain and returns a
   decision owner to bounded wake. Passive pipeline carriers instead fail
   closed and settle through their outer fan-out barrier with causal-leaf
   context intact.

5. **Happy path unchanged.** All subtasks COMPLETED → parent enqueued for
   next decision step. REVISE-verdict auto-advance in chains is unchanged.

6. **Reviewer/QA verdict discipline.** A review/QA leg completes with an
   APPROVE/REVISE/PASS/FAIL verdict and never self-blocks. A `status=blocked`
   with empty `waiting_on_job_ids` is a malformed report; the leg is treated
   as FAILED and wakes the parent for a decision step.

Implementation: `runtime/orchestrator/run_step.py` —
`_enqueue_parent_if_waiting`, `_advance_chain_for_completed_child`,
and the retry-link validation seam. See also
`docs/agent-guides/features-and-invariants.md#bounded-failure-recovery` and
`docs/agent-guides/orchestrator-contracts.md`.

## Running The Daemon

The CLI is an HTTP client. Start the daemon once, then run CLI commands.

```bash
scripts/daemon.sh start
scripts/daemon.sh status
scripts/daemon.sh stop --force     # graceful shutdown (default daemon needs --force)
scripts/build_web.sh              # default: local UI flag profile
scripts/build_web.sh --production # production UI flag profile
happyranch web [--no-open]
```

`happyranch web` also reports known host cleanup discovery blocks on stderr
with or without `--no-open`. Health shows the last known reason and appropriate
checks. PID status alone does not indicate admission readiness.

`scripts/build_web.sh` defaults to `npm run build:local`: development UI flag
defaults, then optional gitignored `web/config/features.local.json`, then the
existing explicit `VITE_ENABLE_KB_COMPOSE` compatibility input. It writes
`web/dist/` and runs `npm ci` first if `node_modules` or its `.package-lock.json`
is absent. `scripts/build_web.sh --production`, `npm run build` and Mac
packaging use only `web/config/features.production.json`, ignoring local/ambient
feature overrides and hiding unfinished UI such as Work Hours. `npm run dev`
uses the local profile. The legacy test-profile environment selector still uses
development defaults plus the KB input, ignoring the local file. The flags change
UI visibility only: daemon settings, scheduler, API and CLI behavior do not depend
on them. See
`web/ARCHITECTURE.md` § Build-time UI flags.

**Linux source Home is unavailable in this build.** Only exact
`scripts/daemon.sh start --home` selects the separate installed launcher.
It requires an ordinary user, a private canonical passwd-home
`~/.happyranch`, default packaged layout, safe active/first/default
registration and literal `127.0.0.1`. A separate private registered runtime
is supported. Linked, writable-by-others, redirected or overlapping names
refuse, including overlap with an external runtime selected by the packaged
registry. An absent historical path may remain registered if its name is
safe. The selected registration must exist. The flagged child uses umask
`0077` for new state. Each flagged interpreter supplies the checked
`config.yaml` bytes to the initial and subsequent Settings calls. Constructor
arguments still override environment, then YAML, then defaults.
The launcher uses the configured startup timeout within the helper
lease, with no curl, log tail or PID/port fallback. A failed or late attempt
can leave a working local daemon. Verify local state before another start.
The separate [Linux source Home inspection](../operations/remote-access-runbook.md#linux-source-home-inspection)
is advisory. Private ownership exclusion adds no command for claiming,
configuration key, startup behavior or source activation.
A changed activation directory invalidates the writer even if its old
descriptor remains locked. Leave interrupted state for the owning operator.
See the [source proof contract](contracts/remote-access-and-remote-jobs.md#linux-source-launch-proof-thr-421-5356).
The following startup behavior describes ordinary start.

After uv preflight, the launcher requests mode `0700` for a new daemon home
before opening `daemon.log`. Direct Python startup, offline maintenance,
registry writes, token creation and default runtime provisioning use the same
leaf creation mode. The selected path still comes from a nonempty
`HAPPYRANCH_DAEMON_HOME` or defaults to `~/.happyranch`. Missing ancestors
and runtime directories retain their ordinary creation defaults. Existing
directories, including a concurrent creator's directory, keep their mode and
owner. A group- or world-writable home blocks cleanup discovery across all orgs.

`scripts/daemon.sh start` preserves the previous PID for transition proof and
launches the daemon. Lock-owning Python startup removes the stale port; the launcher
waits up to `HAPPYRANCH_DAEMON_START_TIMEOUT` seconds (default `120`, positive
integers only) for `GET /api/v1/health` to answer on the configured bind host.
Readiness must name this launch (the uv wrapper or its Python child), so a
competing daemon cannot hide this launch's lock refusal.
Wildcard bind addresses are probed through their loopback equivalent. If the
background process exits or readiness times out, startup exits 1 and prints
the last 20 lines of `daemon.log`; if `curl` is unavailable, it announces a
fallback to the fresh `daemon.port` file. Timeout can leave a possible launch
running; the nonblocking daemon lifetime lock refuses a second startup before
state/sweeps. Lock refusal is included in the startup log tail. Stop retains
60 seconds of TERM grace plus up to 2 seconds to observe exit after KILL;
every success path also waits up to 2s for lifetime-lock release using the
checkout's uv/Python and a no-follow nonblocking flock probe. Missing/stale PID
alone is insufficient: held or ambiguous locks return nonzero with the lock path
and readable PID and retain markers. An absent/free regular lock permits stopped
homes. Applying legacy migration has the same requirement; dry-run is a preview
only. Clean stop removes the serving PID/port markers, while normal lock-owning
startup's atomically written `daemon.lock.pid` survives. When `daemon.pid` is
genuinely absent, the next transition boot must positively observe that retained
PID dead before it can publish the lock-era marker. Missing, self, reused-alive
or ambiguous PID evidence remains unproven. Never remove `daemon.lock`. See
[the lock and transition-proof contract](contracts/runtime-lifecycle.md#daemon-lifetime-lock-thr-357).

Startup timing is additive: `HAPPYRANCH_LAUNCHER_START_EPOCH` is captured at
the start of the launch command and passed to the child. The daemon logs
`startup_timing phase=launcher` (launcher through daemon package entry) and
`phase=imports` (package entry through the backend clock's unchanged origin).
The serving `startup_partition` adds `launcher`, `imports` and the aggregate
`launcher_to_serving`; existing partition fields and `normal_startup` seconds
still describe backend time only. Missing/invalid launcher input gives
`outcome=unavailable seconds=None`, and an unavailable end-to-end total,
without affecting startup. Wall-clock adjustment can distort launcher time;
older Bash falls back to second-resolution `date +%s`. See
[startup observations](contracts/runtime-lifecycle.md#synchronous-startup-observations)
for the clock boundaries and partition arithmetic. All GH-709 uv/Python
preflight diagnostics and exits remain unchanged.

Per-org load callees and Coding/sequential return rediscovery also emit fixed
`startup_timing` phases with `org=<slug>`; the complete phase-to-call list is in
the startup observations contract linked above. These nested observations are
not added to the serving partition.

After genuine successful Server startup, the serving lifespan's private diagnostic
coordinator schedules one bounded off-loop pass; startup/readiness never waits
for its acquisition or result. Port/PID files and health probes do not signal it.
Only initial supported attachments are eligible; later attachments/reconstruction
stay unavailable. One shared readiness budget and bounded privacy-safe daemon logs
report selected-history agreement/uncertainty only, never cleanup or release.
Shutdown/detach revoke and positively join native work before DB close; incomplete
drain retains the DB barrier and cannot advertise clean shutdown. See the native
lifetime paragraphs above for exact bounds, ownership, labels and log limits.
Source delivery is not deployment or runtime verification.

The full founder-facing CLI is documented in `skills/happyranch/SKILL.md`.

### Task-scoped audit index installation (THR-278)

`Database` uses its existing connection and initialization path to install one
nonunique, nonpartial `idx_audit_log_task_id ON audit_log(task_id)` after the
audit table exists. It applies to fresh and existing databases and is idempotent
on reopen. It preserves historical rows, raw scopes, payload bytes, IDs and
writer transaction boundaries; it adds no `task_results` index.

The same post-executescript initializer also installs
`CREATE INDEX IF NOT EXISTS idx_audit_log_action ON audit_log(action)` beside
the task index. Fresh/supported existing initialization and reopen authenticate
this exact explicit, nonunique, nonpartial, single ascending BINARY action key
(the implicit rowid tail is allowed). A conflicting selected-name definition
refuses without drop/repair. Existing rows/IDs/actions/payloads, queries and
ascending-ID results remain unchanged. Current independent fresh/v0/v2/v2-organic
whole-schema references include it through current Database; historical preimages,
raw schema equality and preflight/layout ordering remain unchanged. A raw offline
old DB needs the supported initializer before current-reference-dependent use.
Strict older readers may refuse; rollback requires a reviewed compatible reader
preserving both indexes/history, with no new workflow migration/version or live
index installation. Initializer-wide atomicity and measured speedup are not claimed.

For a separately authorized operator, install the reviewed source using the
deployment procedure for that runtime, with its locked dependencies and
compatible binaries. Before the ordinary restart, drain active consumers and
take the normal consistent database backup. Use `scripts/daemon.sh start` and
`scripts/daemon.sh status` under that operational authorization; the existing
startup initializer installs the index. No standalone live SQL repair is needed.
Verify the installed source revision, normal health/readiness and each org's
ready/fenced receipt separately. With a read-only SQLite inspection, verify the
exact index SQL, `PRAGMA index_list('audit_log')` nonunique/nonpartial flags and
`PRAGMA index_info('idx_audit_log_task_id')` single `task_id` key; the unchanged
task-scoped query should report `SEARCH audit_log USING INDEX
idx_audit_log_task_id` without a temporary ORDER BY tree. Read back retained
audit IDs/raw scopes and actual decoded results. Measure live startup after
installation before claiming readiness within the default 120 seconds.

Rollback uses a reviewed compatible release that understands the complete
indexed schema and preserves the index/history. A preceding reader whose v1
reference lacks the index can refuse full-schema comparison; do not claim it
is downgrade compatible, drop the index live, or rewrite failed attempt residue.
Merged source alone proves neither installed schema nor live settings repair.

## Model provider compatibility

Downgrading is unsupported. Keep older software, including offline tools,
away from extended records even after clearing the provider. Clearing the
setting affects future requests and leaves historical evidence intact.

Before upgrading, let verified pre-feature Default work settle naturally
on its unchanged original installation. A paused opportunity can delay
the upgrade indefinitely. A legacy recovery record alone cannot establish
Default. Never backfill the selection from current settings, strip proof
fields or force a drain.

On the same version, reopening preserves the original executor and
requested provider, including an explicit null for Default. Resume must
verify that selection before continuing the conversation. Failed settings
writes still require compensation.

## Running Tests

For current retained-lane boundaries, see
[test placement](project-layout.md#test-placement).

Python unit tests and their gate are **RETIRED** by founder THR-291 seq40.
The former default `not integration` selection was deleted, including its
unmarked component, contract and system acceptance cases. Git history preserves
that source; do not restore it as a hidden unit or renamed E2E suite.
`scripts/local_ci.sh python` refuses with exit 2. `all` runs source boundary and
Web lint/static checks on Node 24 and reports units RETIRED. Its literal daily
PENDING message means corrected behavior is unproved; historical schedules failed.
There is no default Python selection: pytest requires explicit existing canonical
platform file selectors, or the isolated parent with `-m integration`.

Founder THR-291 seq69 makes automated PR/main merge CI **lint/static only**.
Required checks at the final PR head and exact merge on main are exactly
`Source Boundary Lint` and `Web Lint (Node 24)`, both unconditional with no
path applicability. The manager supplies these two names to `pr_ci_waiter`;
`pr_ci_merge` retains its independent review/QA, pinned-head and guarded-merge
contract. Freshly observed GitHub protection has empty required contexts/checks
and `strict=false`; source configuration is not external enforcement.

Default/`all` and `web` run only source boundary lint (all), Node24 colour scan,
ESLint and TypeScript `--noEmit` analysis, with locked `npm ci` setup.
Behavioral tests and builds are outside all/pre-push/required merge checks.
Normal hooks stay enabled; never bypass hooks or the guarded worktree.
Independent full code review and scoped QA remain mandatory. Static checks
cannot establish lifecycle, callback, browser or platform correctness;
behavioral regressions can be detected only later when their coverage executes.

J1 adds seven KB/artifact variants after the preserved56 prefix: 63 cases per lane before J2. It covers real agent CLI writes, exact API and KB browser content, a thread artifact attachment and its byte-identical browser Download, bearer denials and beta-org isolation. See [the J1 contract](../../e2e/README.md#j1-agent-kb-and-shared-artifacts-thr-343). Historical56-case run/source records below remain attributed to their original heads.

J2 appends six custom-skill cases: **69 product cases on Python3.14**. It covers genuine session CLI creation, default-hidden visibility, refused nonfounder eligibility writes, founder If-Match eligibility, exact next-session materialized marker reads and the founder Skills card. See the J2 section in the same E2E contract.

Fresh Product E2E keeps the daily `0 19 * * *` schedule (19:00 UTC /
03:00 Asia/Shanghai) on immutable default-branch `github.sha`. Founder
THR291seq247 additionally authorizes **ONE** immediate full main execution under
sole root TASK-11897 through the reviewed `workflow_dispatch` entry. Manual
admission requires actual `refs/heads/main`, default branch `main`, and matching
repository/workflow/run/source identity. This entry is not standing execution
authority. Baseline69 variants on Python3.14 plus TERM3.14/INT3.14 retain
exactly three execution artifacts (`e2e-3.14`, `e2e-cancel-TERM`,
`e2e-cancel-INT`) and the original bounds. `Daily Product E2E
Health` remains outside merge checks and reports the actual event, run/attempt,
SHA and checkout tree; manual receipts are never labeled scheduled.
There is no local E2E alias, PR/push/release/workflow_call/repository_dispatch
entry, automatic retry, extra schedule or SLA. Admission, lint and scoped QA
success do not establish product execution success. The root owns the one
actual dispatch after independent review/scoped QA, both final-head lints,
guarded merge and an exact-main receipt.
Scheduled historical runs38482572306 and38644465643 were observed and failed
at their own immutable sources. Corrected behavior remains **PENDING** until
an authorized main run executes the repair; historical3.13
failures and all-six-cell evidence remain unchanged. Prior first-slice receipts remain
historical evidence at their own source, not daily/final-head verification.
Engineering_manager owns daily failure/missing-evidence triage through existing
tasks/threads; no new notifications or guaranteed response SLA is implied.

Python units stay RETIRED; `python` exits2. General integration is **SKIPPED**
under THR-243 seq42, never PASS. Native/platform, integration, the named actual
CLI callback and their isolation fences retain their sources. See the
[repository verification status](../../AGENTS.md#verification-status) for retired suites.
Docs Manual build and the real tenant-isolation harness retain manual-only
workflows, outside PR/main. Manual/tag macOS packaging is a separate release
activity and invokes no fresh E2E.
The Nightly integration workflow (schedule and manual lanes) was retired under THR-291; daily Product E2E (`e2e.yml`, 19:00 UTC) is the behavioral lane.

See [the reset coverage gap record](../operations/python-test-reset.md) and
[Local CI](../operations/local-ci.md) for retained selectors and evidence limits.

Direct pytest uses `tmp_path_retention_policy = "failed"`: passing `tmp_path`
and `tmpdir` fixture directories are removed best effort; ordinary failed-call
diagnostics are retained. This does not cover arbitrary tempfile writes or
guarantee retention after setup/teardown errors or interrupts. Use the frozen
uv environment (currently pytest 9.0.3); the option requires pytest 7.3+, while
the declared `pytest>=7.0` range also admits unsupported 7.0–7.2. See
[pytest scratch scope and limits](../operations/local-ci.md#per-run-pytest-scratch-lifecycle)
for factory directories, explicit basetemp, version compatibility and cleanup
limits. Unit selections are retired; retained integration belongs only
in the documented disposable CI venue.

Integration tests run real production orchestration with deterministic external
CLI stubs in disposable GitHub runners or a separately authorized Mac Linux guest.
The test parent is sanitized before pytest/runtime imports, with temporary homes,
configuration, registries and runtime data plus exact source/callback/stub identity.
Direct integration collection without that parent refuses. Never run integration
on the live Linux daemon host, including through jobs. See `docs/operations/local-ci.md`.
The disposable default roster exists before startup/registration so the real
lifecycle initializes eligible manager selectors. Example-based two-org creation
likewise supplies its declared roster, including `code_reviewer`, before POST.
Reviewer-behavior fixtures explicitly configure their active reviewer; roster
membership alone does not select one. The historical Codex bootstrap case uses
the retired pending-manager approval path; it is not a current creation procedure.
Explicit task plans write bound JSON
payloads and invoke the tested-source CLI on one line with an absolute `--from-file`.
Registered shell stubs restore their own temporary bin directory before identity
admission, so uv or daemon PATH normalization cannot shadow that callback.
`_nested_daemon_env` still copies the sanitized test parent and removes exactly
its two outer containment markers; it does not sanitize a production environment.

`tests/integration/fake_claude.sh` routes task invocations through `$FAKE_CLAUDE_PLAN` and thread invocations through `$FAKE_CLAUDE_THREAD_PLAN`. Tests that exercise both flows must set both fixtures and write explicit
`DeterministicPlan` bytes. Missing, changed or unavailable plans refuse before
execution; an intentional no-op is an explicit plan. The original two-org fixture
opts into a bounded, source-authenticated pre-session exception observer without
changing launch, return or exception behavior. Historical two-org cause remains
UNKNOWN; the offline missing-agent control is not a historical diagnosis.

### S2 activation attachment and recovery

Compatible readers dispatch schema1/@1 and document-review schema2/@2 by exact
immutable definition plus compiler/validator/source pins across every draft and
version, including noncurrent rows. Publication version numbers do not denote
format. Earlier readers refuse any @2 template data; retained @1 history is never
rewritten to upgrade it. No old-reader downgrade compatibility is promised for
mixed/new data. These formats use existing immutable JSON/BLOB storage meanings
and leave F/E DDL/layout/reference, foundation markers, fresh-org initialization
and explicit-only existing-org migration unchanged. Startup/reopen/enable installs
no extension or format conversion. Recovery continues through its shipping owner
with pinned template-driven role checks; possible launch remains uncertain.


Actual OrgState attachment installs the consumed activation/draft services before
workers; the generic Database constructor and runtime-audit remain workflow-free.
The S1 explicit migration/new-org contract remains unchanged: existing F startup,
reopen and enable never install E. Empty orgs stay fenced until real coherent
roster/team/profile publication makes them ready. Initial activation requires
ready E/G and the actual Founder cutover chain. A queued committed intent survives
lost enqueue notification; startup and periodic sweeps rediscover its existing
eligible task. Live author-capacity refusal, including a claim requeued before
launch, waits for a later sweep; deduplicated queue notification runs after every
profile/org/publication/SQLite lease releases. Missing/malformed
workflow evidence fences legacy effects. Possible host launch cannot be recovered
from PID absence, TTL expiration or session registration: it remains uncertain
under workflow_recovery and blocks drain until genuine containment evidence exists.
Disable fences new admission/prelaunch and preserves ownership of already admitted
work. No startup deployment, live migration, enable, assignment or restart follows
from publishing S2 source.


## Root task Pause and Resume (THR-292)

For each org, [`OrgState.load`](../../runtime/daemon/org_state.py) installs
and fully validates `task_pause_controls` before task recovery and admission.
[Authorized workflow cutover recovery](../../runtime/workflows/cutover.py)
can run before this installation. Fresh org creation initializes the same literal extension. Generic Database and runtime-audit remain pause-free. No new config, dependency or permission switch is introduced. Durable holds/release intent and deferred original owners survive lost notifications. Startup preserves possible-launch/ACTION uncertainty and uses actual existing callback consumers, never consumed-result replay. Complete independent schema references include the pause dimension without weakening F/E/G/H comparisons; v2 raw schema is still observed-only. Rollback requires compatible code, including for an empty extension. Deployment/restart/live migration require their separate operator authority. [Current contract](../specs/2026-10-10-root-task-pause-resume.md).

Unclaimed completion recovery retains the actual original return and SIDs while held, with no running deadline. Its 120-second deadline is pinned atomically with the accepted real admission/claim, binding and launch journal. Preclaim/admission waiting spends nothing; claimed recovery retains its expiry across Resume, duplicates, retry and restart, including committed no-launch failure. Unresolved original host/tree evidence is separately retained under the original session/owner/generation before recovery conversion. It remains an unknown drain blocker after callbacks, terminal lifecycle, restart or quiescent recovery, without owning a new producer. Known-quiescent originals add no unknown blocker, and deferred unclaimed recovery alone is not execution.


## THR299 compatible reconciliation installation

The [exact receipt producer/reader](orchestrator-contracts.md#exact-failed-continuation-reconciliation-thr299)
has no schema migration or startup reconciliation. Existing org load/reopen
never creates its audit receipt. Only SAME TASK10725 owns the later guarded
merge, supported compatible installation and exact operation; source delivery
by a child authorizes no production install/restart/write. Preserve naming
TASK10565 and its active work while coordinating supported drain/installation.

Supported source install remains `uv sync` from the selected clean reviewed
source, then `uv run happyranch --help`. Daemon lifecycle uses
`scripts/daemon.sh start`, `status`, `stop --force`; there is no `happyranch start`.
No live command is implied here. Record exact reviewed SHA/file digests,
Python interpreter/CLI import origin and actual launch cwd/PID/start identity;
health/status/doctor alone do not identify serving bytes. Then only the actual
ordinary TASK10725 session may obtain fresh preflight, submit one exact receipt,
verify canonical replay and BOTH original advisory retry paths before naming
use. A changed binding/provenance/state refuses; do not extend the pair or
allocate a replacement operator. Keep original command/key on uncertain COMMIT
and inspect historical receipt before replay.

Once the new audit producer exists, old code that ignores it is an unsafe
operational rollback for retry consumers even though schema is unchanged.
Rollback requires a compatible receipt validator/verifier; never delete an
audit, reparent children, revive failure, or rewrite history to downgrade. Real
post-install positive and running-source evidence remain separate obligations;
naturally allocated synthetic positive/replay/crash proof is UNPROVEN under
Founder299seq11, never full behavioral PASS.


The additional closed v2 THR291 producer has no startup installation or schema
effect either. ROOT13286 source approval518/recovery525 does not grant deployment,
restart or live application. Compatible loaded producer AND receipt/retry readers
must be independently identified before a separate human application decision.
Founder537 corrects original invocation triggers495/505/511/519 separately from
Founder approvals495/510/518/525. Closed v2 saved bindings add founder_approval;
system dispatch digests cover full original rows and origin references copy
approvals518/525. Load the corrected producer and ALL receipt/retry readers;
earlier conflated-v2 readers are incompatible even with unchanged schema/key.
Literal v1 remains unchanged. Do not rewrite/adopt old incompatible bytes;
actual valid conflicting history must return to Engineering before loading.
Rollback after corrected-v2 persistence requires these compatible readers.
Only genuinely fresh ordinary SAME13286 SID/no selected-SID result with live,
unblocked/unheld ownership can operate; ended/spent SIDs and terminal13286 refuse.
The existing escalation/continue prerequisite applies while13286 is nonterminal;
a later exact operator change needs separately assessed human approval. Preserve
FAILED13112/QA13184, authentic13203→13217 and FAILED13217/no successor. This
source root is not another ancestry edge or old QA retry grant. Stored-version
v1/v2 readers coexist; rollback must retain both, with no receipt/history deletion.
Retain body/key and use nonmutating SAME-key GET on uncertain commit. Positive
and dependent fault proof remains NOT RUN/PROOF NOT RUN; integration including
callback/lifespan/SessionTracker SKIPPED24342/211270–271; Python units RETIRED.


### Owner review return and selected readers (THR139 seq506)

The collection has the existing closed RevisionCollection fields, including current
validity and approved-use status.
IDs navigate independently authenticated readers and grant no access or approval.

Return readiness reuses the full read-only predicate consumed inside POST's atomic
writer: supported @3/@4 document contract/actions and I, full current authority,
a genuine successful Boolean-quiescent r1 source, all peers closed with an objection
and no join, no successor, same author and available capacity. A needs_revision
label alone is insufficient. POST retains replay/CAS/current
revalidation and allocation ordering.

Python units remain retired, integration SKIPPED24342, broad behavior/proof
UNEXECUTED and FOUNDER-WAIVED139429/430; lint/static evidence is not behavioral
acceptance.


## Retired Coding v1 release catalog

Cleanup B removes the old Coding v1 resource and its exact wheel/Linux payload
entries after all operational consumers retire. Dormant stored seed bytes remain
unchanged. Coding v2/v3 resources, manifest hashes,
registration and admitted-run pins remain with their current owners. See the
[current bundled contract](contracts/reusable-workflows.md#retained-storage-and-preservation-after-cleanup-b).


## Bounded repository artifact source — K1

`repository_artifacts.py` supplies closed canonical saved binding/adoption/presentation
readers; the private `repository_artifact_objects.py` supplies bounded no-follow
adopted-primary-store copies, sanitized typed Git reads, recomputed object hashes
and complete raw base/head tree manifests. Allocation failures are category-only
storage_unavailable with no launch or acquired directory. Every refusal retains
the parent's acquired private-directory identity for owner remediation; process
quiescence and omitted child metadata do not prove cleanup. Worker cleanup stays
alarm-bounded; the parent performs no recursive cleanup and accepts success only
after witnessing directory absence. Unknown launch/nested process/reap ownership
remains internal. Retained directory identity is not a claim of present storage.
Saved validation proves historical integrity only. OrgState mounts `WorkflowRepositoryArtifactService`; its current
resolve operation categorically refuses before decode or object I/O because K2b's
authenticated adoption/current authority producer is absent. No constructor flag,
caller Boolean, record/digest or injected callback authorizes content access.
K0 readiness remains false and code activation still refuses before allocation.
Current document formats/producers, routes/CLI/DTOs/schema/receipt/recovery and
native permissions are unchanged. Later coding writers must ship complete selected
read/stage/prelaunch/receipt/closeout consumers with before-I/O admission and
post-await authority revalidation. No live adoption/setup, execution or coding
readiness is delivered. Python units RETIRED; integration/callback SKIPPED24342;
behavior/security/protected proof UNEXECUTED/FOUNDER-WAIVED139429/430. Source-only
review/static checks cannot establish reader-security or behavioral acceptance.
See [the current K0/K1 contract](../specs/2026-10-14-ordered-coding-workflow.md).

## Empty-only coding schema — K2a1

Founder THR139seq562 approving559/329 and sole ROOT TASK10693 authorize this
bounded source slice. Layout J is exact I plus `workflow_coding_mappings`,
`workflow_coding_runs`, `workflow_coding_attempts`, `workflow_coding_events`:
3987 UTF8 SQL bytes/SHA256
`2c4b556671ef76582cdcbaed1e68d8575d9648ce29773f52c3d947ceaeeb0d70`,32 event
kinds,17 expected automatic constraint indexes (4/2/7/4), no explicit index or
marker. F–I DDL/history and document @1–@4/r1/r2/one-human formats remain literal.
The complete owned-layout reader and every metadata/cutover path admit J ONLY
with all four coding tables empty and valid retained I/document/native data.
Partial/extra/changed layout, any populated coding table, reserved coding
format/pin/import/source ownership or native coding audit without its readers
refuses; it never returns legacy. Arbitrary document content is not a family
discriminator; formats/kinds are checked in owned metadata. K2a2 must supply complete populated saved-data
readers before any coding producer, including setup/import/mappings.

Workflow whole-reference selection retains F–J and adds workflow-only fifth
history `v2-chronological-20260530` (THR320seq150, accepted ROOT12848 composite
TASK12862/addendum, independent DESIGN-ONLY PASS12866). Its fixed whole seed is
56585 UTF8 bytes/SHA256
`9ac9a2034d63ecc502d4038b6d50f811692b8062c921c3d04115567f61ecaad7`:
195 objects independently constructed through complete historical Database
constructors bda5d062→1be72fe7 and the authentic thread sweep. Original S2 marker
and `sqlite_sequence(session_token_usage,0)` remain intact; observed/live schema
is comparison only, never constructor input. Both old preimages remain literal.

Legacy authority still admits ONLY fresh/v0/v2/v2-organic, rejecting the fifth
name before shared cache lookup even after workflow cache fill. Generic workflow reference consumers retain their whole-reference helper;
coding import uses scoped storage validation. Cache identity includes
`(layout,history,naming,Pause,team_move,coding_extension,owner_indexed)`; ANY unavailable reference refuses
even if another digest matches. All nonNULL raw sqlite_master SQL ordered by
name participates, without normalization or object filtering. Authority-v2 stays
observed-only; generic Database/runtime-audit remain workflow-free.

Every reference first constructs the complete unindexed final layout, including
coding where requested, then optionally adds ALL canonical owner indexes on that
disposable reference and validates the final composition. Index counts without/with
coding are F31/32, E34/35, G36/37, H37/38; I document-only has 39, I+coding is J
with 40, and direct J has 40. Both wrappers default `owner_indexed=False` and reject
non-Booleans before cache lookup. Live variant selection follows complete validation
inside the same coherent read view; it never installs indexes on the live DB.

Only fifth-history J uses whole seed → current Database → unchanged complete-I
initializer with `owner_indexed=False` → shipped canonical coding DDL in
workflow_schema_transaction → require full validator J → optional complete J
owner indexes and full J validation → unchanged Pause/team-move/naming order → raw digest.
Exceptions/unexpected layout remain unavailable. Other fifth-history layouts
retain their F/E/G/H/I paths; old families keep their construction and digests.
The strict fresh-J initializer still requires empty native operational storage
and valid remote markers; it correctly refuses this retained sequence row.
That fresh-creation guard remains unchanged; independent references do not
invoke retired workflow migration primitives. A2's distinct
positively fresh create-org owner now initializes combined J/sequential/ownership-2;
the historical complete initializer keeps its G default. Historical OrgState.load adds coding
beside the actual document foundation; I plus coding is J. Enable performs no
document upgrade. Empty J uses the existing I draft/submission/handoff/
revision and document drain readers. Any J, even empty, blocks pre-J downgrade;
retain compatible J code or a separately approved verified pre-J backup. No
stripping, automatic migration or old-reader downgrade claim follows.

The former document/coding offline migration chain is retired. Current
sequential setup retains its own path, lifecycle and original-owner checks.
Exact import absence is HTTP404 coding_release_import_not_found/CLI1, never
empty success or clearance of uncertain original file/key/body/effects/new-key
retry. Founder save remains Admission Disabled; operational acceptance stays
NOT RUN/open. See the ordered-coding-workflow spec's historical compatibility
operator guidance for the host/offline/backup/owner prerequisites.

The cooperative offline I→J workflow migration command and primitive are retired
under THR-336 cleanup B. No existing-org document/coding upgrade path remains.
Fresh org creation uses final schema2 directly. Current path/identity observations,
complete readers, generic byte/hash/FK checks, dormant builtin seed bytes and
original-owner uncertainty remain unchanged. Retiring source grants no live
operation, owner clearance, data rewrite, downgrade or schema DROP.

The finite shared discriminator inventory covers typed scalar fields and
structured metadata using the same rules. Malformed lexical member scanning
recognizes complete, escaped, duplicate and incomplete reserved envelopes
without searching quoted document prose. Authority `source_pin` and coding
setup namespaces are checked independently of canonical/hash-valid bytes,
including orphan rows and current authority pointers. Typed scalar/native
`business_purpose=coding-replacement-selection@1` participates in the same
valid/malformed/duplicate/escaped/incomplete metadata rules. Ordinary
worker_execution/session purpose and free document prose remain noncoding.
Recovery.classify_task runs the empty/reserved boundary under its existing lock/error fence before
no-workflow and no-root/draft/F5 legacy returns; any coding-family schema
object, including unknown/case-changed names or wrong types, also requires the
complete central reader. Names and owning-table names are each checked for
tables/views/indexes/triggers; no old ownership alias is needed. Missing org identity
reconciles categorically before either legacy return. Unknown/malformed coding
returns reconciliation_required, with no coding ownership, task writer or dispatch.
Ordinary noncoding legacy and the existing document draft/F5 paths remain.

K0 stays disabled; K1 current resolution still refuses before private decode or
object I/O. No capability/setup/import/mapping/adoption/start/stage/native task/
event/audit producer, new route/DTO/native permission/dependency/hook, live SQL,
rollout/deploy/restart/assignment or trial renewal is delivered. Source inspection
and lint/static receipts cannot prove migration, readers, security, behavior or
upgrade safety: all remain UNEXECUTED. Python units RETIRED; general integration
INCLUDING callback SKIPPED24342; broad/negative/mutation/repetition/protected proof
UNEXECUTED/FOUNDER-WAIVED139429/430. Full independent review, same-final-head scoped
QA and Source Boundary Lint + Web Lint(Node24)/local all remain required, followed
by manager guarded merge. Root owns K2a2–K6 and operational/real-agent acceptance.


## Saved coding grammar source — K2a2a

Sole ROOT TASK10693, manager step48 and Founder THR139seq562/559/329
bound `runtime/workflows/coding_saved_records.py` to pure, unmounted saved-record
inspection. All eight entry points check complete canonical bytes, strict types,
bounds and contained equalities. Original command bytes/IDs/CAS/selectors remain
intact; contextual coding repository roles preserve K1 identity/owner invariants
without widening document/K1 readers. Parsing creates no adoption or authority.

Accepted TASK11459 B2/D1 appendix SHA256
`5a1baa4967ffefb07967d1aa5e5771b6048801bfcd71b37d690ab74aa3722c9b`
closes ready/pointer/profiles/full mirror, exact Founder provenance and complete
five-column native admission plus capture on issue AND withdrawal. Native v1/v2
snapshots retain their complete original projection and ordering; reconstruction
includes all consumers, generations and digests. Genuine empty profiles differ
from missing evidence; other-namespace/removed/unbound/unused mirror rows remain
validated. Historical pointer/journal/fence are retained, never read from today.

Grant selection is position-specific: setup/issuance terminates in full original
issue/withdraw Q; mapping uses closed M with 1–8 ordered distinct complete U
setups; capability selects its permitted U/P parent. Complete preimages/hash,
ID/parent/time/source ownership, source versus mint admission, level/action,
queued-null versus actual bound SID and component/argv radius attenuation are
checked without format fallback or truncation. Each ancestry ends at U→issue Q,
with at most64 capability nodes/16MiB decoded ancestry and original1MiB limits.
Mapping cannot union one repository's setup onto another. U subtree digest is
not the containing native issuance-wrapper digest. Fixed repository/base/head
and provider subject are separate from navigation. Saved ready/Founder strings,
a hash or a parsed grant never prove authentic native rows or current access.

Full relational/native↔J/event/history readers remain required BEFORE every
producer: identical genuine admissions and historical cache_installed journals,
setup issuance-subtree/native-wrapper/pointer/withdrawal, source result/start
claim and native task/session/parent chronology, mapped role eligibility and
independence, mapping generation/adoption authenticity, run/context/binding/
activation/request/receipt/contributor closure, journal replay/CAS and host/
cleanup/provider/effect ownership. Current-use owners revalidate every setup/
ancestor/grant, cancellation/Pause and actual executor permissions after
waits. Valid revoked history permits no new launch/disclosure/effect. No store,
roster, object, provider, DB or network I/O, resolver or trusted flag is supplied.

K2a1 still refuses ALL populated/reserved coding data including validate_data=False;
F–I/J schema/reference/cache/recovery/migration owners, create-org I and document
history are unchanged. K0 stays disabled and K1 current resolution unavailable.
No mount, native admission insertion, producer, transport/auth/permission change,
live setup/migration/assignment/deployment/restart or retired trial follows.
Python units RETIRED; integration INCLUDING callback SKIPPED24342; behavior/
security/negative/mutation/repetition/protected/executable proof UNEXECUTED/
FOUNDER-WAIVED139429/430. AST/raw-byte inspection and lint/static checks establish
no behavioral or test-authoring PASS. Fresh FULL independent review then
same-final-head scoped SOURCE QA and manager guarded merge remain required.


## Retained native setup issuance history — K2a2b1

Sole ROOT TASK10693 step50 / Founder THR139seq562/559/329 adds unmounted
`coding_authority_history.read_setup_issuance_history`. The caller must admit
the complete native schema and own a coherent read transaction/connection/lock
with raw native storage values. Fixed-table parameterized SELECTs only; no
BEGIN, commit, writer, repair, resolver or injected truth flag is supplied.
The org-wide setup namespace inventory checks complete canonical issuance
wrappers, exact native types, source pin `coding-capability-issuer@1`, namespace,
ID/revision/time, full original command, expected-revision CAS and unique
Founder operation keys/setup subtrees. The selected native authorization ID
resolves one contiguous same-namespace prefix with a genuine prior issue for
withdrawal. Setup IDs and authorization row IDs are distinct identities.

For every issue AND withdrawal in that prefix, the complete five-column native
admission matches the saved command digest/Founder principal/org publication
namespace/generation/ID. The named complete twelve-column historical journal
must match namespace/generation/expected generation, exact full snapshot
bytes/digest/profile fence and cache_installed state, without native NULL/type
coercion. The shipped pure readers reconstruct saved v1/v2 snapshot/profile/full
mirror evidence, including genuine empty profiles. Neither today's pointer,
cache, roster nor mirror is historical proof. Exact setup_bytes are the issue's
canonical subtree; its digest differs from the native issuance-wrapper digest.
Valid old issuance remains history after withdrawal and never restores activity.

All three SELECTs gate every projected value by exact native storage class
before Python fetch: TEXT plus byte length via CAST AS BLOB (including multibyte
characters and embedded-NUL suffixes), BLOB plus byte length, INTEGER scalar
only. Invalid/oversize values return a bounded NULL refusal sentinel while
original typeof evidence stays intact. Genuine nullable file_phase_owner NULL
is preserved; accepted values retain exact historical bytes/types without
coercion or truncation. Each projected text/BLOB value is at most1MiB.
Inventory admits at most1024 org setup rows; one additional bounded row can be
fetched only to refuse overflow. After each bounded fetch, the shared budget
enforces16MiB cumulative accepted raw native text/BLOB bytes across inventory
and required admission/journal reads. This is retained-byte accounting, not a
total process-memory ceiling: SQLite engine work, rejected fetched rows and
decoded/copied structures are outside that accounting. Overflow/missing/
mismatched/ambiguous/malformed/unsupported evidence refuses categorically.
Only the selected prefix's admissions/journals are established, not unrelated/
later histories. No live human, current grant, source task/SID/result or populated-J
admission follows. Full capability/task/result/session ancestry, mapping/J/run/
event/receipt/heartbeat and current-use closure remain NEXT serial units before
any producer; K2a2 is incomplete. No mount/OrgState/DDL/reference/cache/recovery/
migration/selector or public/CLI/TS/auth/permission/dependency/hook change.
K2a1 populated/reserved refusal INCLUDING validate_data=False, create-org I,
document history, disabled K0 and unavailable K1 current resolution stay intact.
Python units RETIRED; integration INCLUDING callback SKIPPED24342; behavior/
security/migration/negative/mutation/repetition/protected proof UNEXECUTED/
FOUNDER-WAIVED139429/430. Source/static evidence is not behavioral acceptance.
Fresh FULL independent review then same-final-head scoped SOURCE QA return to
sole ROOT10693; no operational action or trial renewal is authorized.


## Retained mapping history and setup links — K2a2b2

Sole ROOT TASK10693 step53 / Founder THR139seq562/559/329 adds unmounted
`coding_mapping_history.read_mapping_history`. Caller admission of the complete
native/J structural schema and one coherent raw-value read snapshot/connection/
lock precede this SELECT-only call. It neither starts nor ends a transaction.
The selected native mapping ID resolves its complete same-org/release generation
prefix, never the current default. All ten native columns and original typeof
labels are retained, with full saved mapping bytes/digest, original complete
command/digest/key, strict INTEGER generation and expected_generation CAS,
original time and operation principal independently compared. Attribution follows
`WorkflowTemplatePrincipal.operation_principal`: agent:<issuer.principal>,
separate from raw role IDs and human:founder issuance provenance. Missing/gapped/
forked/conflicting operations refuse; no newest-row or same-digest fallback.

For each required mapping, its actual complete five-column admission matches the
original command digest/agent operation principal/capture namespace/generation/
ID. Its historical twelve-column publication journal matches full snapshot bytes/
digest/profile fence/expected generation/cache_installed and original nullable
owner. Shipped `read_saved_mapping_record` checks complete canonical mapping/
command/adoption/M grammar, setup prior-source and adoption times, repository
radius and all binding/adoption/capture pin equalities. Each M.setup resolves by
setup ID AND full canonical bytes to one genuine issuance.setup subtree, then
its complete earlier issuance/admission/publication prefix. The private native
setup composition shares the existing history owner; wrapper hash is distinct
from setup hash. Founder issue/withdraw semantics and authentic later withdrawal
remain historical facts; this read never restores a grant. No current pointer,
roster, cache, filesystem/store scan, adoption or remote-origin attestation.

Every projected value in all four fixed-table parameterized SELECTs gates exact
SQLite storage class BEFORE fetch: TEXT byte length via CAST AS BLOB, BLOB byte
length, native INTEGER scalar; genuine owner NULL remains NULL. Invalid/oversize
values become bounded NULL refusal sentinels with original typeof evidence, not
coercion/truncation. Per text/BLOB value at most1MiB; each mapping/setup inventory
at most1024 rows plus one bounded overflow fetch solely for refusal. Across the
whole composed call one shared budget limits8192 accepted native rows,32768
traversal steps and16MiB cumulative accepted raw text/BLOB bytes after bounded
fetch. Call-local indexed inventory/verified history can avoid repeated reads;
no per-root/recursion budget reset. SQL engine work, rejected-row and decoded/
copied structures are outside this accounting; no total memory ceiling claim.
Existing `read_setup_issuance_history` signature/result and retained semantics
remain unchanged; its established smaller inventories fit these added call caps.

Return values establish complete inventory grammar/attribution/operation
uniqueness and selected mapping-prefix admissions/publications plus the required
setup issuance prefixes only. They do not authenticate actual issuer task/SID/
policy/source_rule/current grant/capability/J graph or live store observations.
Full capability/native task/result/session/ancestry/J/run/event/request/receipt/
contributor/heartbeat/current-use/recovery/cutover readers still precede EVERY
producer; K2a2 remains incomplete. No mount/__init__/OrgState/schema/reference/
cache/recovery/migration/selector/producer/public/CLI/TS/native/auth/permission/
dependency/hook change. Populated/reserved coding refusal INCLUDING
validate_data=False, create-org I, document history, disabled K0 and unavailable
K1 current resolution remain intact. Root retains K2a2–K6 and genuine-agent/
two-org/override/backup-copy operational delivery. Accepted C01/C03/C09/C14/C15/
C16 and appendix variants remain source-scoped; no new case study/execution.
Python units RETIRED; integration INCLUDING callback SKIPPED24342; parser/SQL/
product/security/negative/mutation/repetition/protected proof UNEXECUTED/
FOUNDER-WAIVED139429/430. Static lint/source assessment is not behavioral proof.
Fresh FULL independent review then same-final-head scoped SOURCE QA return to
sole ROOT10693; no maker verdict/merge/operational action or trial renewal.


## Retained native capability ancestry — K2a2b3

Sole ROOT TASK10693 step56 / Founder THR139seq562/559/329 accepts capability
encoding contract SHA25638d80c7a4cc7a3283fdea37dd6f21fb366df9c2eba5fc47415ebe2061051fc7f
following independent DESIGN PASS11478.
The former standalone capability entry (retired by THR-336 cleanup B) added the retained capability
closure after the earlier K2a2b1/b2 checkpoints. Their historical descriptions
of then-missing capability readers remain history; full K2a2 is still incomplete.

A selected actual authorization ID resolves all seven native columns: ID=P.id,
namespace=org/{org}/coding-capability/{P.id}, INTEGER revision1, complete canonical
P BLOB, full-P SHA256 TEXT, literal workflow-coding-capability@1 source pin and
exact P.created_at TEXT. ID/namespace/digest aliases conflict rather than act as
fallbacks. Each P's OWN complete five-column native admission matches its capture
ID/org publication namespace/INTEGER generation, H(complete P) request_digest
and historical agent:<P.issuer.principal> operation attribution. Neither parent
capture nor original source_admission_id substitutes for a child's admission.
H(P) is finite; capture.grant_digest still hashes the complete upstream P or U.
Historical attribution does not authenticate a currently acting source/service.

The existing pure saved reader validates the selected complete canonical P/U/Q
ancestry once, including immutable source ownership/admission, level/action,
component/argv radius attenuation, refinements, queued-null versus bound SID
and effect subject equalities. Every embedded P must then resolve to its OWN
native row with byte-identical complete P, exact envelope, own admission and
historical publication capture. Terminal U resolves by setup ID AND complete
canonical subtree bytes to the actual containing issue plus complete preceding
issuance/admission/publication history. U ID is not an authorization row alias;
H(U) is not H(issuance wrapper). Terminal original ISSUE Q stays intact. Missing,
duplicate/conflicting/cyclic/cross-org/wrong-type/mismatched evidence refuses
with one category, no private bytes or SQL diagnostics and no partial history.

Caller must admit the complete native/J structural schema and own one coherent
raw-value read transaction/connection/lock. Fixed parameterized SELECTs only,
no transaction control. All new/reused projected values gate exact SQLite storage
class and byte length BEFORE fetch; TEXT uses BLOB byte length including NUL
suffixes/multibyte characters. Original typeof/refusal sentinels and genuine
nullable journal-owner NULL survive; no coercion or truncation. Each variable
value is at most1MiB. One shared whole-call budget permits8192 accepted native
rows,32768 traversal steps,16MiB accepted raw TEXT/BLOB bytes, setup inventory1024
and selected capability ancestry64. One bounded overflow fetch only refuses.
Call-local setup caching retains complete histories; no recursive budget reset.
Enclosing/decoded saved bounds remain and can refuse before64 nodes. These raw
byte limits do not bound total SQLite/process/decoded-copy memory.

`CodingCapabilityHistory` retains source-to-selected native capability facts,
all seven columns/original typeof/matched own admissions, and actual setup issue
history. Later withdrawal preserves history without restoring any grant. No
current pointer/cache/roster/store/object/network is read. Necessary timestamp
equalities/order do not prove actual mint order, source execution, native
allocation/task/SID/result/assignment/ancestry/policy, acting-service ownership
or full J graph. Complete native source/action-claim/task/session/result/policy,
run/context/binding/activation/event/replay/request/receipt/contributor/heartbeat,
current-use/recovery/cutover readers still precede EVERY producer. No source-rule
verifier, current permission, genuine launch or provider effect follows.

Existing setup/mapping APIs and source owners are unchanged; their bounded
private composition suffices without a new helper or owner edit. No mount/
__init__/OrgState/producer/schema/reference/cache/recovery/migration/public/CLI/
TS/native/auth/permission/dependency/hook change. Populated/reserved refusal
INCLUDING validate_data=False, create-org I, document history, disabled K0 and
unavailable K1 current resolution remain intact. Original contract9f0cab1c,
appendix5a1baa49/cases17d50aa2 stay byte-preserved; only the four accepted native
envelope/own-mint/full-ancestry/history-and-bounds variants are appended to task
case evidence. Python units RETIRED; integration INCLUDING callback SKIPPED24342;
all SQL/parser/product/security/negative/mutation/repetition/protected executable
proof UNEXECUTED/FOUNDER-WAIVED139429/430. Static/source assessment establishes
no behavioral or test-authoring PASS. Fresh FULL independent reviewer then
same-final-head scoped SOURCE QA return to SAME root, with actual lint/static
checks, normal publication/hooks and manager guarded merge. Root retains full
K2a2–K6 and real-agent/two-org/override/backup-copy operational acceptance; human
trial remains retired and no live operation is authorized.


### Retained native source identities — K2a2b4

ROOT10693 step60 / Founder139562/559/329 accepts TASK11484 appendix
4ee1d1819d3b58ff1350b192d6438fa8ed8bf99ba7cc06abfb0fe315fb4312e1/cases
f55f71a1db09cf708dbad083cd8c955cd5241cf5f244586eaa3b19d7909c24ae after DESIGN11485.
Unmounted `coding_source_history.read_source_native_records` composes genuine
source-level P and complete native P/U/own-admission/publication history, sharing
one call budget/setup cache with the existing unchanged public readers. It returns
exactly immutable capability_history, source_task_record, ancestor_task_records,
session_start_audit_record and same_session_result_records.

Complete27 task/18 result/6 audit columns retain native storage classes/NULLs,
empty free text, all UTF8/JSON bytes, original timestamp spelling and finite REAL
cost. Source/parent-to-NULL rows are TODAY'S coherent records; ancestry includes
source within20 and follows no revisit alias. Missing/cyclic/foreign-team ancestry
refuses. The original source task/principal/SID selects exactly one native
manager_decision session_start under its closed owner grammar and the entire
bounded same-SID result inventory. Selected allocating INTEGER/full result must
match the source tuple and full closed workflow_start command/INITIAL work radius, never
latest result/action label alone. Nonallocating NULL selection proves neither
original callback absence nor absence of a later callback. Current assignment/SID,
tracker reconstruction, source admission/claim/current policy are separate facts.

Caller independently admits complete native/J structure and holds one raw-value
connection/transaction/lock; fixed parameterized SELECTs only, no await/transaction
control/DTO/default/converter. Original typeof/native byte gates precede fetch,
including multibyte/NUL suffixes; each new native row's combined variable bytes
must fit remaining budget. Singleton keyset pages renew that gate; bounded task
uniqueness probe prevents LIMIT1 conflict masking. Every fetched/rejected/overflow
candidate shares8192 rows/32768 steps/16MiB raw bytes,1MiB per value,P64/setup1024/
source20. Nullable/empty/finite-REAL accounting does not weaken existing mandatory
setup/admission validation. This is not a total process/SQLite/copy memory bound.
Category-only coding_source_history_invalid returns no partial records/private SQL.

Fixed callback C0/source C1 captures and independent historical consumer remain
unimplemented here: independently admitted C0/C1 compare exactly25 named fields
and preserve both timestamp observations only at the first boundary; ALL27 C1=C2
must agree after preflight, so intervening heartbeat refuses with zero partial
coding allocation/debit/publication. Full27 replay and version-aware heartbeat
handoff remain mandatory after bootstrap. Complete captures/J/native/authority/
invocation/Pause/move/host/recovery/cutover consumers must precede EVERY producer.
No capture/native writer/public mount or live authority follows. F–J/refusal,
create-org I/document history, disabled K0 and unavailable K1 remain unchanged.
FIRST FULL independent reviewer, same-final-head scoped SOURCE QA, static local
all/hosted lint, normal hooks/nonforce push and manager guarded merge remain.
Python units RETIRED; integration INCLUDING callback SKIPPED24342; all SQL/parser/
product/native/security/negative/mutation/repetition/executable proof UNEXECUTED/
FOUNDER-WAIVED139429/430. Root retains K2a2–K6 and operational acceptance.

Native result `learnings` is nullable free TEXT, inserted unchanged by its owner:
NULL, empty, prose and UTF8 bytes remain exact in EVERY same-SID result. Only
owner-serialized JSON columns undergo JSON validation; all native storage/UTF8/
prefetch per-value and shared-byte gates remain. The selected allocating callback's
full original work repository/object-format/base/paths matches the INITIAL source
P exactly, taken from the first node of the already validated complete native
source-to-selected lineage. Same-issuer source refinements may narrow paths and
retain that original callback; the selected P and all parent attenuation checks
remain intact. A callback matching only a narrower child, conflicting identity,
missing native ancestor or widening refuses; no caller-picked ancestor, broad
subset substitute, extra query, historical rewrite or current grant follows.

### Original source-capture history — K2a2b5

ROOT10693 step63 / Founder139562/559/329 selects accepted TASK11484 appendix
4ee1d1819d3b58ff1350b192d6438fa8ed8bf99ba7cc06abfb0fe315fb4312e1 and cases
f55f71a1db09cf708dbad083cd8c955cd5241cf5f244586eaa3b19d7909c24ae after DESIGN11485.
Unmounted `coding_source_admission_history.read_source_admission_history` consumes
the fixed `coding_source_admission` / `workflow-coding-source-admission@1` audits.
It returns immutable original source/callback captures, explicit INITIAL native P
and native identity links, and allocating full-decision fingerprint. Selection by
authorization_id keeps the complete selected attenuation but never substitutes a
refinement's own mint admission or a mapping capture for the original source P.
The existing five-field native identity API and its free-text learnings/INITIAL
work-radius behavior remain intact through private shared-budget composition.

Closed phase/owner/claim/budget and lossless typed27-task/18-result rows retain
NULL/empty UTF8 bytes, strict signed INTEGER and finite binary64 bits, complete
ordered original parent-to-NULL ancestry, original command and raw native audit
JSON bytes (which need not be canonical). Native immutable task identity/parent,
full result/decision and genuine unique manager_decision session-start links are
checked separately from today's mutable assignment/SID/counters. Allocating C0
and C1 compare exactly25 named load-bearing fields in every source/ancestor row;
both original updated_at/last_heartbeat observations remain independently valid
and retained. Nonallocating captured NULL means absence at that admitted boundary,
never absence of later callbacks or allocating permission. Source claim/invocation
ID/frozen limits are retained facts; actual invocation/Pause and policy proof is
still separate. Zero max_revise_rounds keeps its native meaning.

One coherent caller-owned raw SQLite transaction/lock; SELECT only. Complete
bounded fixed-action audit inventory exposes duplicate/conflicting/foreign owners
without JSON-selection predicates or latest-row fallback. Native typeof and each
row's remaining row/byte ceilings gate payloads BEFORE fetch. Shared8192 fetched
candidates/32768 traversal steps/16MiB byte budget includes conservative decoded
byte copies, with1MiB per value/whole raw audit, source20/P64/setup1024. These are
not total SQLite/process/JSON-object memory limits. Missing required captures
raise coding_source_capture_unavailable; invalid evidence raises category-only
coding_source_history_invalid, without private details or partial return.

This delivers the historical capture consumer only. Callback/source capture
WRITERS, direct mapping-history capture selection, C1=C2 ALL27 writer equality,
full J run_started/source-baseline/replay/native meaningful-writer and heartbeat
bridges, actual invocation/Pause/move/host/terminal/outer cleanup, historical and
current policy/source_rule/base/permission and recovery/cutover readers remain
mandatory BEFORE EVERY producer. No J validator, complete source authorization,
valid-run Boolean, native/public/CLI/TS mount or producer permission is supplied.
F–J/populated/reserved refusal including validate_data=False, create-org I,
document histories, disabled K0/unavailable K1 and protected owners stay unchanged.
FIRST independent FULL review, then same-final-head scoped SOURCE QA, then SAME
ROOT10693; static local all/Source Boundary Lint/Web Lint(Node24), normal hooks,
nonforce push and manager guarded merge remain. Python units RETIRED; integration
INCLUDING callback SKIPPED24342; SQL/parser/product/security/protected/executable
proof UNEXECUTED/FOUNDER-WAIVED139429/430. Root retains K2a2–K6, real-agent/two-org/
override/backup-copy operational acceptance. No live action or trial renewal.


Current-main C3 composition preserves automatic job admission: omitted/false
review_required executes through native owner checks; true refuses before allocation,
legacy true pending is inert, and /run remains a tombstone. Authenticated later
prerequisite loss rechecks native causal task ownership in the Pause transaction
before its failed-before-launch CAS, audit/journal COMMIT and genuine wake. Only
that exact completed no-launch refusal may settle; partial scratch/environment,
output or process effects and earlier uncertainty remain in producer history.
Naming keeps INSTALL-only N-SAC-1 structural admission and actual install-diagnostic
provenance alongside SAME native disposition, rollback and reconciliation rules;
no removed whole-release naming fingerprint is restored.

The scheduled daemon disk worker reserves a global native writer per admitted
org before spawn, through supervision/reap/report. Held/unowned orgs defer with
bounded codes in the existing summary/audit; other admitted orgs continue. On-mode
child admission re-reads the actual parent's active global writer ID
through strict append-only history and validate the optional move layout/hold.
An installed layout with missing/unknown ownership refuses before mutation; absent
layout preserves native behavior. Missing/incomplete effect closure, interruption
and partial mutation retain unknown writer evidence; a clean later provider result
cannot erase it. The common1800-second window includes reservation admission.
THR307seq134 scheduled deletion covers every admitted org; metadata/jobs/age/
containment safeguards and explicit manual dry-run remain. This C3 source
checkpoint grants no live cleanup authority. These source changes have no
behavioral/migration/recovery proof; integration INCLUDING callback SKIPPED24342,
Python units RETIRED. Retained C3 admission/native-writer hooks grant no
live move or cleanup authority.

<!-- TASK11932 current-ancestor correction and owner support boundary -->
**Historical TASK11932 checkpoint.** Seq640 removes this producer/worker path;
its unresolved finding and rejected R2 proposal stay history, not a prerequisite
or a runtime cleanup/security PASS. The active contract above controls.

Every selected source ancestor now revalidates its OWN saved operation and
original mapping against current admission before object work and again in the
writer. One bounded iterative traversal shares the native owner and mapping
selection; historical containment never substitutes for current admission.
P1 minted under M1 cannot authorize P2 under newer M2 while P1 is revoked; deeper
stale ancestors also refuse. Original GET/replay keeps original identities and
returns revoked metadata without recapture; an eligible initial source under U
is independent of that revoked lineage.
TASK11927's preflight ownership finding remains OPEN: the current request does
not durably retain worker/process/private-storage obligations through refusal,
cancellation or org close. A concrete private ownership support delta is returned
to ROOT10693 before dependent persistence/lifecycle edits. No cleanup, restart,
security or cancellation guarantee follows from this source correction or lint.
SAME PR1083 remains incomplete OPEN DRAFT and unmerged; independent FULL review
and same-final-head scoped SOURCE QA are still required. Python units RETIRED;
integration INCLUDING callback SKIPPED24342; behavioral/security/cleanup proof
UNEXECUTED/FOUNDER-WAIVED139429/430, never PASS. No live operation follows.
<!-- /TASK11932 current-ancestor correction and owner support boundary -->

<!-- K3b native development: TASK12023 / ROOT10693 step91 -->
## Disabled first-development native ownership (K3b)

Historical K3b (retired by cleanup B): the CodingDispatcher was mounted beside
the old coding start owner. The following records that retired delivery. Actual
owned routing, queue admission and TaskInvocation use the explicit `coding`
owner; source-wait and carrier remain structural. Both global start/callback
readiness and actual coding queue/dispatch admission remain unconditionally
unavailable before SID/host effects. No caller/config readiness Boolean exists.
This source slice does not enable the coding engine or allocate a next stage.

The first-development journal pairs full native rows with session_bound,
launch_reserved, actual handle/PID launch_observed/host_reconciled, own INTEGER
callback_recorded, terminal_recorded and late cleanup_settled observations.
Callback alone cannot complete or advance. Real terminal success still waits
for tracker/reconciliation/task-tail/root-worktree-batch/settle_live closure.
Original captures remain unchanged; unknown teardown retains the same owner.
The fixed native coding_task_heartbeat audit overlays exactly last_heartbeat and
updated_at under the actual queue worker lifetime. Unattributed full-row drift
and unsupported stage/control/cancel/retry/successor mutations refuse.
Complete mixed saved/native/J/schema(data=False)/cold/reopen/recovery/drain
consumers use the same closed first-development reader and full27 task equality.
New native `coding` journal values require compatible code, including on empty J.
F–J DDL/reference bytes and ordinary native owner/permission/host meanings stay.

The consumed development supplement pins original brief/repository/object format/
fixed base/paths and actual run/attempt/task/role/generation. The agent uses its
existing authorized tools; references grant no access or inspection assertion.
Head remains absent until genuine output. The final callback belongs to that
actual task/SID; no unavailable staging/advancement command is advertised.

Independent FULL code review then same-final-head scoped SOURCE QA remain
required. Local all and hosted Source Boundary Lint/Web Lint(Node24) are static
only. Python units RETIRED; integration INCLUDING callback SKIPPED24342. All
behavior/SQL/parser/security/race/rollback/negative/mutation/red-green/repetition/
native-build/E2E/protected/executable/test-authoring proof is UNEXECUTED /
FOUNDER-WAIVED139429/430. K3 control/recovery and K4–K6 plus actual agent/two-org/
override/backup-copy acceptance stay ROOT10693-owned. No live operation follows.
<!-- /K3b native development: TASK12023 / ROOT10693 step91 -->

<!-- K3b four-finding correction: TASK12029 / ROOT10693 step92 -->
The K3b correction separates fresh launch from the original admitted owner's
callback. Once enabled by the still-missing whole-engine prerequisites, a genuine
running owner may submit its first full INTEGER callback after root Pause;
cancellation, foreign identity, stale ownership or revoked current authority
still refuse. Launch hold/capacity/session-list checks are not callback admission.
Exact historical callback replay is read-only, including while readiness is false.
Fresh callbacks and all coding launch entrypoints remain unconditionally disabled.

Bootstrap run_started stays literal event@1 and retains its original authority A.
Native lifecycle event@2/internal-command@2 adds a closed native-admission@1
observation at session_bound and callback_recorded: the actual full authority B
capture/publication, original native invocation/Pause, bounded causal task/move
closure, effective bindings, original limits and launch-only capacity facts.
Independent saved/native/current/cold/schema(data=False)/recovery/drain readers
reconstruct source-time predicates; today's roster or the unchanged bootstrap
capture cannot substitute for original dispatch or callback admission. Unsupported
old native events/heartbeats lacking these proofs refuse without rewriting bytes.

Before the first coding heartbeat, the actual queue worker prepares its real
TaskInvocation. Heartbeat@2 carries that native entry's invocation/claim and native
Pause admission generation; current task SID may still be null. The same identity
survives real SID binding and worker retirement. No synthetic claim is replaced;
ordinary duplicate delivery retains native ownership and teardown semantics.

Native cleanup consumes the actual committed close disposition and final move
release observation. Every development cleanup independently joins original
invocation/claim/task/agent/SID/owner/fingerprint and sticky uncertainty. Null,
foreign, unknown, missing close, failed save/release or retained unknown journals
cannot certify safe settlement. Positive removal requires owned close evidence;
missing-owner gaps retain the original owner and uncertainty. Ordinary close,
deferred ownership and exception ordering remain native; no host protocol or
persistence mechanism is added. F–J/Pause DDL and references remain unchanged.

These are disabled source corrections. Runtime case results remain MISSING;
Python units RETIRED, integration INCLUDING callback SKIPPED24342. Behavioral,
security/race/rollback/negative/mutation/red-green/repetition/native-build/E2E/
protected/executable-QA/test-authoring proof UNEXECUTED/FOUNDER-WAIVED139429/430.
Fresh FULL independent review then same-final-head scoped SOURCE QA return to
ROOT10693; K3 controls/recovery/K4–K6 and operational acceptance remain root-owned.
<!-- /K3b four-finding correction: TASK12029 / ROOT10693 step92 -->


<!-- K3b native service attribution: TASK12034 / ROOT10693 step93 -->
Native lifecycle event@2 service attribution is independently fixed to
`service:coding-dispatcher:` plus the authenticated org. The saved reader requires
both the event column and operation principal to equal that value and derives
the deterministic event identity from it. Recomputed keys/digests/pointers cannot
admit a foreign service, agent principal or another org's dispatcher. Genuine
worker/source evidence.origin and original native claim/admission/callback/cleanup
proofs remain separate and independently checked. Valid dispatcher history keeps
its original meaning; unsupported attribution refuses without rewriting history.
The common saved/native/J/schema(data=False)/cold/reopen/recovery/drain readers
apply this same check. All coding readiness remains false before SID/host effects.
Runtime observations MISSING; Python units RETIRED; integration INCLUDING callback
SKIPPED24342. Behavioral/security/negative/mutation/red-green/repetition/native-build/
E2E/protected/executable-QA/test-authoring proof UNEXECUTED/FOUNDER-WAIVED139429/430.
Fresh FULL independent review then same-final-head scoped SOURCE QA return to
ROOT10693; K3 controls/recovery/K4–K6 and operational acceptance remain root-owned.
<!-- /K3b native service attribution: TASK12034 / ROOT10693 step93 -->


## Historical coding settings pins at execution boundaries

This old-family checkpoint is retained for admitted-run replay only; U9 governs
fresh Coding (reviewed v2/latest Allowed NEW settings) and refuses fresh old
@1/@2 with coding_fresh_start_retired. Original pin semantics below remain intact.

The disabled engine consumes canonical DB settings through the common current/
pinned resolver. Start@2 binds a strict positive settings generation/digest to its
existing mapping Pin and genuine human publication. E0 and disabled current state
permit no fresh selection. An admitted run keeps its original pin after defaults
change or coding is disabled; current selected-role/native authority still applies.
Corrupt current settings is a refusal, never a fallback to a healthy old pointer.
The new family requires compatible code even though no DDL changes. Source,
installed code, loaded daemon and enabled product acceptance are distinct.


## Disabled settled no-action manager successor — ROOT12568

A NEW genuine manager attempt may follow only a newly recorded complete bound
held callback whose validated effect evidence affirmatively records a pre-action
guard refusal, no command/remote effect and no action revalidation, AND original
successful host, positive source/outer settlement and no unknown native owner.
Partial intent, callback-only, unknown/preparation/close/no-handle evidence,
uncertain action, merged/complete/cancelled work and literal historical held
families cannot enter. Unsupported held subtypes retain their original owner.

The same bound currently eligible manager receives one new task/queued attempt,
same content revision/subject/reference/three original current upstream results,
predecessor identity and all retained contributors. Stage sequence becomes2;
role generation/CAS/events increase independently. Same-principal retry remains1
and original lower cumulative limits remain; no principal reselection, revision,
host retry, source revival, settings remap or budget reset occurs. Current
settings/authority/ancestry/Pause/independence/capacity are revalidated in
one caller-owned writer. Exact accepted original-result replay returns the SAME
successor before fresh capacity checks. Full independent target reconstruction
precedes COMMIT; notification follows, and cold recovery rediscovers that queue.
Superseded callbacks cannot settle the current attempt.

Additive event@8/edge@6/edge-command@6/admission@5 and final-scope@4 encode the
new hold/transition and predecessor. Successor-native event/command@1,
uncertainty-only@2 and admission@1 preserve native ownership; final-manager@4
is the actual consumed supplement. Public run@6 retains field inventory and
allows content revision1..3 for a successor; CLI/served schema share its reader.
Selection/output remain literal @2/r1 and @3/r2..3; LOCAL finalize-command
remains @1/r1 and @2/r2..3.
Complete saved/native/current/schema(data=False)/cold/reopen/recovery/drain
readers reject mixed/orphan/fork/incomplete history on ONE cumulative allowance,
including target rereads. Old held/native/r1..r3 bytes and meanings remain.

The new actor independently rechecks its repository/base/head/results/checks and
current entitlements in its OWN live SID. Only that actor may perform its fresh
expected-head non-admin action and independently observe remote MERGED/full
actual commit/aware time BEFORE its own callback. Never reuse a predecessor
intent, reservation, action or receipt. The daemon performs no PR I/O or effect
recovery. The former readiness gates stayed false; no allocation is executed here.
Source/static delivery is separate from installed/loaded/enabled acceptance.
Native/SQL/workflow/CAS/replay/rollback proof is NOT RUN / PROOF NOT RUN without
an entitled genuine venue. Python units RETIRED; integration INCLUDING callback/
lifespan/SessionTracker SKIPPED24342; missing Swift proof UNEXECUTED /
FOUNDER-EXEMPTED / NONBLOCKING320seq93. Fresh FULL independent reviewer is next;
root separately routes QA. Deferred-native reconciliation,
reassignment and operational/scratch/Founder/two-org/rollback/live acceptance
remain separately bounded root work. No DDL/release/auth/permission/live effect.


## Coding-owned cancellation — ROOT12568 C11/F5/F8

The existing authorized task-cancel route now composes a coding cancellation
writer even while coding admission is disabled. Under the real DB lock it
rediscovers the target/cascade and complete affected coding graphs, retains
terminal tasks, and atomically writes native cancellation rows, original
`task_cancelled` audits, run/attempt fences and closed cancellation events.
A direct coding leaf stops its complete graph; an ordinary ancestor may stop
multiple graphs. A later ordinary ancestor stop also commits when every coding
graph was already cancelled, with or without ordinary siblings. Previously
cancelled graphs stay in the complete closure: their terminal tasks, results,
events, causes and native owners remain intact, with no second fence or control.
For G1 cancelled, then ordinary P cancelled, then higher live Q, retained
coding discovery crosses terminal ordinary dependency intermediates independently
of the live mutation walk. Only authenticated coding dependency paths are
followed below a terminal ordinary row; newly captured rows there must be
terminal and newly discovered graphs must have an earlier genuine cancellation.
Hidden live work refuses rather than expanding legacy mutation semantics;
unrelated ordinary subtrees remain untouched. P and G1 retain their exact rows,
while Q and its normally reachable live ordinary siblings receive their sole
overlay. Multiple retained graphs and a normally reachable fresh G2 compose in
the same operation; only G2 receives a fresh fence.
When no fresh coding graph exists, the distinct task-scoped audit action
`coding_ordinary_cancellation` carries `workflow-coding-ordinary-cancellation@1`:
the original command, exact ordinary task audits, operation digest and earlier
genuine cancellation-event anchors. It changes no existing event family or
`task_cancelled` audit shape/scope. Independent readers close original rows,
causal membership, retained graphs and strict audit ordering, then derive only
the ordinary-row overlay and freshly compare every target before COMMIT.
Retained coding task originals compare at that later operation's independently
reconstructed boundary, including admissible native observations already present
there. The authenticated event chain and heartbeat audit ordering must agree
with the cancellation capture interval; ambiguous or inconsistent order refuses.
Every later native suffix still replays in full to exact current task/SQL equality,
including executor_pid. Reader-derived boundary copies and traversal consume the
same original allowance; no captured-row trust, field exemption, duplicate stop,
native/effect clearance or history rewrite follows.
Reverse coding/causal dependencies are discovered separately from requested
mutation cascade through the complete authenticated start and edge captures.
A point stop of a coding-dependent ordinary ancestor refuses before any task,
audit, ownership, control or tail mutation, including cancelled graphs and deep
ancestry. Ordinary-only point cancellation retains its existing behavior.
Partial/foreign/orphan/mixed or oversized closure refuses;
complete independent target validation shares the original cumulative allowance
and precedes COMMIT. Existing opaque native/prepared controls and worktree/tail
ordering follow outside the writer. Coding controls never fall back to a PID.
Duplicate cancellation allocates no result, task or new control invocation.

`workflow-coding-cancellation-command@1` records the original target/cascade,
actor/rationale/time, complete affected task originals, coding owner IDs and
actual native owner snapshots. `workflow-coding-cancellation-event@1` stores
that closure once with the original audits and previous-event/CAS anchor;
readers derive every resulting task/run/attempt row independently. Closed
`workflow-coding-cancelled-native-event@1` / command@1 admit only original
handle/PID/terminal/outer observations. A cancellation is a business stop,
never native quiescence, remote-effect absence, preparation cleanup or success.
Affirmative owned queued prelaunch history is distinct from an absent handle.
Missing/failed controls, unclosed preparation, reserved-no-handle, stale journals,
unknown effect or missing terminal/outer proof retain the original owner.
They also set the existing conservative root-tail teardown-incomplete disposition,
including genuine prepared/unknown entries with no control/PID. Successful
control return or absent PID is not settlement; coding batches retain ordinary
outer tracker ownership too. Positively settled original owners keep their
existing disposition. Ordinary-only and document draft/F5 cancellation retain
their existing behavior.
Fresh callback/launch/stage/successor/merge admission is fenced. A precommitted
original INTEGER/task/SID callback may drain or replay exactly, read-only,
without advancing. Tasks/runs remain cancelled when later native facts settle;
no finalizer reservation, historical result/subject/contributor/effect evidence,
generation, lower limit, age or uncertainty is reset. No daemon PR I/O occurs.

Saved/current/native/schema(data=False)/cold/reopen/recovery/drain consumers
share the independent closed reader, including complete cross-graph audit/task
closure. Start ancestry and every development/review/QA/final/revision/successor
edge retain original admission predicates and captured bytes. A changed external
row creates an unresolved equality obligation, resolved only after ALL independent
batches close: freshly read current SQL must equal the sole authenticated
cancellation overlay of that exact original row. No partial census, trusted
after-image, mutable-field exemption or reusable validation cache is accepted;
all copying/traversal/reads and post-write reconstruction share the ONE original
aggregate allowance before COMMIT. Public `workflow-coding-run@7` keeps the existing field inventory,
explicit cancelled state and cancelled-or-uncertain current attempt; the CLI
and served route consume the same union. Literal old held/r1-r3/native/document/
then histories retain their own meanings. Deferred native recovery still refuses
`coding_native_recovery_unavailable`; reassignment remains separately bounded.
The current supplements require stopping fresh work on cancellation and retaining
the original callback/effect/native owner, without granting a new control tool.

SOURCE delivery only: readiness remains false, installed source is untouched,
loaded identity UNVERIFIED and enabled acceptance absent. Native/SQL/workflow/
race/causal proof NOT RUN / PROOF NOT RUN without a genuine authorized venue
(THR320seq99). Python units RETIRED; general integration INCLUDING callback/
lifespan/SessionTracker SKIPPED24342; all missing Swift proof UNEXECUTED /
FOUNDER-EXEMPTED / NONBLOCKING320seq93. Static checks prove no workflow behavior.
Founder THR320seq136 authorizes source recovery under sole ROOT12727 without
reviving failed ROOT12568 or predecessors. Genuine four-stage execution,
schema-import/operator/scratch availability are no longer source-merge
prerequisites. Real workflow/Founder persistence/across-team/two-org/backup/
reopen/rollback acceptance remains NOT RUN/open and required before ordinary
work or activation. Historical checkpoint evidence and failures stay attributed
to their original owners/heads. Fresh FULL independent final-head review and
separately root-routed scoped QA remain required; the actual entitled final
manager alone owns expected-head/non-admin guarded merge and independent remote
confirmation in its own live session before callback. No schema/auth/permission/
grant/restart/deploy/live experiment, self-merge or cleanup is authorized here.

## Historical Coding host setup — retired

THR-336 cleanup B removes the old host coordinator and maintenance-preflight
command. It no longer supplies stop/build/backup/restart or saved-import
operations. Current Workflows → Setup and the separately retained sequential
offline helpers keep their documented boundaries. Source delivery grants no
live action; preserve original private receipts and unresolved ownership.

## Sequential settings Save (U7b)

Founder-bearer PUT `/workflows/sequential/settings/v2` optionally saves role-free
limits with latest-generation CAS. Setup offers Allow/Disable directly; initiators
supply every role at launch. Old Save@1 PUT refuses409 `sequential_settings_format_retired`;
historical reads remain available. First save is Disabled;
later saves preserve current admission. Saving never enables admission or
allocates work. Stable original-operation lookup returns the original receipt,
separately from current settings. No schema installation/migration or live
config is performed by source delivery. See the current
[U7 specification](../specs/2026-11-11-sequential-coding-u7.md).

## I1a explicit install-time physical integrity

P10 retires the standalone CLI protocol described here; physical integrity
primitives and fresh-org target validation remain. P11 owns retained providers.

The former offline sequential installer required full native integrity at source,
RO/query-only backup, writer source and writable target before COMMIT. Its
single cumulative integrity ledger (at most 640M VM steps, original 900s ceiling)
is independent of ownership, inventory and complete-reader limits. Sanitized
stage/cause refusals publish `not_installed` only with proved preservation;
rollback/close/independent original-inventory uncertainty stays `unknown`.
No post-COMMIT physical veto or automatic restore is added. I2 removes inline
physical checks while retaining full FK/domain validation; daily read-only
reporting is I1b; automatic A4 bootstrap is retired.
No daemon scheduling, startup or activation changes land here. See the
[I1a contract](../specs/2026-11-14-automatic-workflow-setup.md).


## I1b daily read-only workflow integrity

The daemon lifespan owns an `OrgIntegrityMonitor`. The existing future-local
03:00 sweep wake launches it independently before sweep-specific work. Known
org roots are snapshotted once; broken/unattached orgs remain visible and
reserved/uninitialized folders are skipped. Exclusive per-org/date receipts
prevent repeated attempts after clock rollback or restart. There is no startup
catch-up, new Schedule, agent task or configuration switch.

The fixed pre-start `--workflow-integrity-helper read` branch in source and
frozen daemon argv opens only the literal live DB with `mode=ro` and
`query_only=ON`; no immutable flag or Database constructor. The separate daily
ledger permits at most 640M VM steps and 60 seconds per original org, progress
every 1000 steps, one MiB values and at most 0.5 seconds cumulative busy wait.
A1's cooperating SH interval is not implemented here (R-I1b-1). No lock protocol
is invented. Deadline/cancellation sends terminate, then kill with at most two
additional seconds of supervision. An unobserved original worker stays in
custody; no replacement reader starts and later orgs report in_flight_reader.
Shutdown does not indefinitely join it. Discovery/publication have separate
bounded subprocess custody, without event-loop fsync or SQLite waits.

See [observability](contracts/observability.md#daily-workflow-physical-integrity-advisory-i1b)
for the durable audit/external report and reporting failure semantics. The result
is advisory and never modifies business admission. I2 removes full
`PRAGMA integrity_check` from loads; I1a install/upgrade-time full checks and
this I1b daily advisory check remain. Complete logical/FK validation, L32M,
A/B/C2M and five-second readers remain unchanged; the startup envelope is ≤10s.
No live install, daemon restart or repair is authorized by source delivery.

Attempt identity includes runtime key as well as slug/date, so an in-process
runtime switch cannot consume another runtime's same-day attempt.

## Cooperative org access (A1)

Supported org loads, fresh/reclaim routes and raw maintenance/offline openers acquire an org access fence before opening SQLite or constructing Database. Normal org connections retain SH through local close; explicit offline schema operations take EX without replacing their existing confirmation/lifecycle gates. Profile writers acquire affected org SH descriptors in stable key order before profile/publication/DB locks. Startup cache reads gate the metadata-only runtime org inventory before loading orgs; writers refuse unloaded dependencies. Original dynamic attachment includes exactly its own loaded, unpublished candidate in the sorted fence/membership capture; unrelated unloaded dependencies still refuse. Input/skeleton and existing-directory refusals close their route fence when no DB/native operation began or the original probe positively closed; probe errors without closure proof and unknown ownership stay held. Generic Database and machine-global stores remain workflow-free. See the [A1 contract](../specs/2026-11-14-automatic-workflow-setup.md#a1-cooperative-org-access-fence).


### Retired A4 private worker

P02 disconnected the daemon's source/frozen helper dispatch; P03 removes the
private worker control, helper main and supervisor providers. No startup worker
or parent COMMIT-permit transport remains mounted. PR1942 already retired the
private worker shell table. Remaining A4 support definitions retire separately;
ordinary A1 fences, native process custody and current startup/thread recovery
retain their own contracts. See the [startup policy](../specs/2026-11-14-automatic-workflow-setup.md#p02-existing-org-startup-upgrade-disconnected).

## Proven-lock thread startup release (THR-357 Fix 1)

The initial startup sweep may release only previous-boot pending replies with
recorded settled/quiescent attempts, a settled producer and the diagnostics' exact
late `failed_cleanup` predicate. A NOT PROVEN lock releases nothing. All initial
org populations are captured before any A4 contained per-org startup tail runs.
The pass appends a separate daemon release audit
and uses normal reply replacement/admission without rewriting lifecycle history.
See [the full contract](contracts/runtime-lifecycle.md#narrow-previous-boot-thread-release-thr-357-fix-1--1136)
and [logging](contracts/observability.md#narrow-thread-startup-release-thr-357).

## Prepared-only repository startup settlement (THR-357 Fix 2)

Initial startup captures prepared non-job entries under the acquired PROVEN
LockProof, then consumes them once immediately after Pause restore and before
queue/runners/HTTP. A prepared phase proves the executor was never created;
unfinished repository children still require positive kill0 death proof.
Repository leases, Git lock files and task worktree registration must be clean.
The new daemon closing receipt preserves original facts; only the journal entry
is removed, admitting continuation through normal launch/refusal budgets.
All ambiguous/exhausted candidates remain visible; exact filesystem blockers are
logged. Dynamic loads, periodic passes, jobs and TASK-12738/TASK-12724 are excluded.
See [the full predicate and bounds](contracts/runtime-lifecycle.md#prepared-only-startup-settlement-thr-357-fix-2--1247).

## Thread spawn failure before launch (THR-407 seq88)

A consumed failed spawn with only `launch_uncertain` can retire its unbound
host record after exact inactive owner and lifecycle checks, three consecutive
fresh absence checks at least one second apart in this boot, and durable
`thread_spawn_failure_quiescent` readback. Prior owners also require proven
daemon exclusion and the pre-admission audit cutoff. This rule cannot settle
a Founder-abort veto.

## Automatic exact-unit recovery after Founder abort

The daemon automatically retries an INCOMPLETE teardown with zero survivors.
Fresh exact-unit/cgroup terminal-empty or positive-absence proof and the original
callable/finalizer, dispatch and preparation closure are required. Genuine
survivors, unreadable/replacement state and unproved legacy ownership keep the
daemon-wide block. A prior-daemon lock alone never supplies native proof.

`thread_original_producer_closed` binds the exact final lifecycle row and original
worker/effect/attempt/record inventory. One append-only
`thread_abort_predecessor_quiescent` companion per uncertain settled attempt then
settles the aborted-predecessor veto at that exact row. Lifecycle-v1/settled bytes,
sticky failures, tokens/ranges/retry budgets and delivery permission remain intact.
After durable readback, exact control/record retirement and scoped cause re-probe,
the existing 5s publisher can republish the successor without user action or a
restart. Later lifecycle rows invalidate prior clearance. Manual Founder
attestation keeps its already-quiescent fallback predicate. See the
[host recovery protocol](../specs/2026-08-24-host-resource-concurrency.md) for bounds and crash semantics.

### Cleanup status in Health (#1944 C12)

If discovery cannot verify the inventory, new tasks and replies across all
orgs stay queued even when the daemon can serve Health. Check the local WARNING
for the selected directory and verified mode when available. Warnings use the
daemon's secret masking and appear once on entry or a material change, including
a changed mode. The optional `discovery_reason` is the last substantiated
problem during rechecks, including busy or stopped observations.

For `home_mode`, first confirm the selected daemon home and service ownership,
then remove group and other write on that directory alone. Existing 0755 homes
are supported. For `spool_mode`, verify the owned cleanup directory requires
0700. Ask an administrator to resolve a different owner or unsafe path. Check
storage and access if verification fails. Preserve unknown, invalid, foreign
and pending records for investigation. Avoid recursive permission changes.
Running recovery rechecks automatically. No restart is required for a mode
correction and unrelated holds may remain.

The existing metrics/public-health `host_sessions.residue.cleanup_recovery`
projection reports the real recovery task, full outstanding/cause counts, fixed
reason, and known last/next check times. The Health notice refreshes on its normal
15s poll in English and Simplified Chinese. Missing old-daemon data claims nothing;
stopped or unavailable recovery promises no automatic checking. Survivors and
unpublished evidence keep new sessions paused. A remaining unrelated host block
stays visible after cleanup resolves. The projection is observation only.

A bounded, read-only positive observation may additionally report
`inotify_watch_pressure`: one same-user inotify instance holds at least 95% of
the configured watch allowance. Low file-watch capacity can delay stop detection.
The detector deliberately misses distributed usage, larger limits and partial or
unreadable scans; no code means unknown, not healthy. See the
[host cleanup notice contract](../specs/2026-08-24-host-resource-concurrency.md#cleanup-recovery-notice-1944-c12)
for bounds. Retry and fresh live proof remain mandatory; raising limits is a
separate Founder-reserved operation and is never performed by recovery.

### Queued thread drain (#1944 slice 4)

Original no-launch drain now preserves the same pending TASK_FOLLOWUP as a real
deferral, including through shutdown's closed native admission. The original
owner joins submitted workers/dispatch, writes a bounded exact-row
`thread_no_launch_closed` companion, then settles its lifecycle using the retained
runner's DB-only finish. Startup captures before recovery, requires proven prior
daemon exclusion and revalidates positive closure, permission and holds before
one deferral append. Open repository preparations, failed prepare/abandon,
missing/stale certificates, current owners and terminal followups retain their
blocks. No token/range/source/retry or founder-aborted terminality is reset.
See the [host closure contract](../specs/2026-08-24-host-resource-concurrency.md) for the complete ordering and limits.


## Scoped host admission (D2, THR-416)

Admission uses stable insertion tickets and grants the first eligible retained
request. An agent-scoped blocked head keeps its ticket and enqueue age while
unrelated agents or orgs use available capacity. Retry insertion stays at the
tail with its original age. Grant and ownership insertion share controller →
accountant locks, so a cause cannot race between selection and ownership.

Coverage is host, org, agent (org + permanent agent ID), or logical invocation
(org + agent + AdmissionRequest.logical_id). Missing candidate identity matches
conservatively; invalid cause identity falls back to host. CleanupOwner.session_id
is not a logical invocation ID. Discovery, native identity/backend uncertainty,
ownerless or cross-org shared survivors and the unchanged global survivor-count
threshold remain host-wide. Attribution alone never narrows a prior host cause:
fresh exact original/remembered-identity proof, current record revision and exact
cause token must compare-update atomically. A later raise invalidates that proof.
Record and sample causes clear independently after existing publication/retirement.
Restart begins at host scope and obtains new proof; no narrow scope is persisted.

Startup task-boundary capture uses the current-startup root inventory: every
root must be accounted for by a loaded or explicitly held org. Known failed
orgs keep their existing org-admission fences while loaded orgs own their
capture retries. Complete accounting compare-clears only the host inventory
token's generation. Unaccounted roots/owners or attachment-swap uncertainty keep
it host-wide; native discovery and identity uncertainty clear independently.

Legacy `residue.admission_blocked` and `block_reason` retain their conservative
aggregate meanings. They do not imply that every candidate is blocked. The oldest
queue entry's `head_stall_reason` similarly says nothing about eligible followers.
Existing release/attestation guards remain aggregate and conservative.

The additive `host_sessions.residue.scope_blocks` has exact `by_kind` cause counts,
up to 64 identified details (scope/cause/generation/affected queue count and age),
per-kind overflow and explicit unavailable/truncated markers. Omitted details
never prove clearance. Public Health exposes only counts and unavailable status;
authenticated metrics and the existing Health panel show org/agent/logical details.
Identified scope blocks remain live diagnostics and are omitted from aggregate
metrics history, preserving its existing 16 KiB budget. The observer reads
mutation-time caches without gates, census walks or native, filesystem or DB I/O. A busy/inconsistent snapshot preserves previous episodes.

## Stability notices (THR-416)

Normal daemon startup starts a process-local `runtime-health-watchdog` before
runtime attachment. It observes cached admission facts every 0.5 seconds without
database access, filesystem/native probes, history scans or waiting on admission
or org-map locks. Busy observations are unknown and preserve existing notices;
60 seconds of unavailable observation raises its own diagnostic notice.
It does not change admission, reconcile owners or release holds.

Each host/org/agent/logical-invocation scope or org hold persisting for 60 seconds
produces one WARNING per continuously observed blocked scope episode. The alert
names its scope; authenticated details include the org and agent. A new generation
updates detail without resetting age. Unrelated grants do not clear an episode;
widening/narrowing resolves the old scope and observes the new one independently.
Overflow cannot clear omitted episodes. The observer retains at most 64 identified
admission episodes and four per-kind overflow summaries, so identity churn under
truncation stays bounded. Boot's host-wide decision uses host-kind
blocks; narrower blocks remain visible without declaring the entire host closed.
The log includes the cause and an available cleanup record or queued logical ID.
Org startup/profile holds, broken attachments and closed runner admission are
included. When the observer sees admission open, it logs INFO `cleared` and
removes the notice. Changing reasons within one continuous block updates the
notice without repeating the warning. Blocks shorter than the sampling interval
may be missed.

The loop only updates a monotonic heartbeat every 0.25 seconds. The independent
thread warns once when that heartbeat is over 2 seconds old, with up to 32 loop
thread code locations (filename, line, function; no source text, locals or SQL).
Recovery logs INFO and resolves the freeze notice. A separate thread avoids
coupling detection to database-lock stack reporting. This is observational:
GIL starvation or process suspension can delay the observer itself.

Boot timing starts at daemon package entry and ends at the actual ASGI/listener
startup endpoint. Before that endpoint, a 60-second boot raises a notice even
if runtime construction has not returned. A known held org raises a boot notice
immediately; host admission still closed at 60 seconds also raises one. Slow
completed boots over 60 seconds raise a notice, then resolve on the next healthy
sample (serving, admission open, no held orgs, loop responsive). The boot check
retires after that healthy sample; later blocks use ordinary admission notices.
The TASK-20300 inventory reports 24–26-second boots, a 67.6-second boot with a
47-second host probe and degraded 65–105-second boots, motivating this budget.

Notices use the existing `host_sessions.stability_notices` block on public
`GET /api/v1/health` and authenticated metrics. Public output exposes only active
counts by kind and observer stop status. Authenticated metrics expose at most 64
active notice details, plus the complete count and truncation flag. One resolved
summary per fixed notice kind remains readable after recovery (public summaries
contain only duration and monotonic resolution time). Notices are in memory
and reset on restart. Metrics persistence strips the entire `stability_notices`
block before serialization and the existing 16 KiB size check, so neither active
notices nor resolved summaries enter metrics history. Live health and authenticated
metrics retain the block; no schema or durable inbox write is needed.
During a loop freeze HTTP cannot respond: the independent WARNING arrives
during the freeze, while its resolved health summary can be read once the loop runs.
Shutdown stops observation before intentional admission closure.

Focused scratch-only verification uses the existing standalone venue:
`uv run --frozen python -B -m unittest scripts.test_database_lock_liveness.RuntimeHealthTests -v`.
The cases synthesize a real residue gate and closed org runner, advance a fake
monotonic clock past 60 seconds, check the public notice and single warning,
then reconcile the exact synthetic cause and reopen the runner to check clearing.
A separate case blocks its actual asyncio loop on a bounded threading event
with shortened watchdog intervals; the independent thread captures the warning
and releases the event, then the resumed heartbeat clears the notice. It uses
no live runtime, listener, provider, retired suite, integration or E2E.

## Database lock diagnostics (#1992 / THR-129)

A Python watchdog cannot report a freeze while another thread monopolizes
the GIL (#2190). Normal daemon startup registers a native `faulthandler`
handler after acquiring the daemon lifetime lock. Confirm registration for
the running version and PID before using `kill -USR1 <pid>`. An unhandled
SIGUSR1 can terminate the process. Each signal appends all Python thread stacks
to `<daemon_home>/logs/daemon-stacks.log` through a dedicated descriptor held
until process exit. The file is created with mode 0600 and stays outside log
rotation. Keep dumps private. A setup failure logs a warning and startup
continues. TERM and INT retain their normal shutdown behavior.

Database still serializes its shared SQLite connection with a native reentrant
lock. The observational wrapper records the outer holder and current waiters,
including raw `coherent_read_view`, `workflow_schema_transaction` and caller-owned
acquires. One process-wide daemon watchdog scans live lock metadata once per
second without taking Database._lock or executing SQL. After 30 seconds it logs
the holder's thread name, identity, nesting depth and current stack plus waiter
names, durations and stacks, including while an indefinite hold continues.
Reports are limited to once per 60 seconds per continuous hold; nested acquires
do not reset its age. Frames show code locations, never local variable values or
SQL parameters. Completed synchronized-call wait/hold timing retains THR-129's
one-second threshold and is separate from this in-hold alarm. Warning emission
and census connection setup are inside release guards, including on exceptions.

The alarm diagnoses ownership; it never breaks a lock, aborts a transaction or
repairs native lifecycle state. No historical holder identity can be inferred
from the #1992 stack alone. Periodic reaper DB operations run off the event loop;
this is not a claim that every route or scheduler is free of synchronous DB work.

Issue #2033 bounds TaskQueue's cross-thread raw publication wait to five seconds.
Insertion and timeout refusal use the existing queue admission mutex: either
insertion completes with its real outcome, or timeout records a definite refusal
and the queued callback cannot insert later. Native generation publishers still
observe the original insertion result or exception. A submission exception keeps
its uncertain receipt/reservation; it is not reclassified as a definite refusal.
`admit_retry_feedback` retains Database._lock and BEGIN IMMEDIATE through the
synchronous insertion/refusal. A timeout leaves its previously committed PENDING
feedback intact for startup rediscovery; it grants no new claim or late enqueue.
Existing native failure/close ownership remains in force on publication errors.
The breaker held-uncommitted check locks inside an awaited worker; its guest
expiry write uses joined native work so cancellation does not abandon a DB writer.
Explicit lock intervals in attribute access, Instill submit/retry/eligibility,
preparation/failed-continuation reconciliation, root persistence, guest activity,
and continuation cancellation publication run as joined native operations. Their
existing coroutine gates stay held until the worker retires. Human-recovery
preflight retains its publisher RLock and nonblocking DB acquire on its owning
loop: a busy DB immediately retries, and a worker publication cannot hold the DB
indefinitely waiting for this loop. The ordinary kill/backstop ownership check
runs off-loop. Implicit synchronized Database calls remain a separate follow-up;
the publication fail-safe bounds this holder/waiter cycle.
See [the finite model](../specs/formal/queue-publication/README.md).


### Nightly root sockets and worktree activity (THR307 seq445)

Only a direct task-tmp `TASK-<digits>` Unix socket uses the new leaf path:
single hardlink, same filesystem, no mount/link, unchanged discovery identity,
one-hour mtime/ctime floor and a final no-follow inode/signature stat before
unlinking only that name. All numeric prefix matches across every agent must
have ended owners and roots, no unfinished root-tree jobs, and at least one
assignment to this workspace. The socket owner decision reads no session
history. Every Evidence connection still runs the unchanged native-writer guard, including its
`team_move_native_writer` audit SELECT on installed layouts; refusal keeps the
socket and blocks the night.
Unknown evidence wins over live-owner evidence. Other object types and ordinary
folder/worktree ownership, age, admission and cleanup gates retain their behavior.

The worker reads only its own `/proc/net/unix` as an extra veto. An exact path
keeps locally; an equal last component elsewhere is ambiguous and blocks.
Missing/malformed/unreadable tables block (including native macOS). This does
not see renamed binds or another network namespace. Live possible owners/roots/
jobs still keep those sockets; after all end, removing a name does not stop an
already open process. The existing last-stat/unlink POSIX race gap remains.
There is no general process check or new manual cleanup authority.

A fully proven movement of a candidate's own Git HEAD/branch is kept and listed
with a typed coverage finding; it no longer alone makes a night incomplete.
Raw reason strings, shared/ambiguous mapping, generic tree/root uncertainty,
org/discovery holds and post-effect partial/unknown outcomes still block. This
finding never feeds deletion admission. Details and reporting limits are in the
maintained nightly disk sweeper spec; supervisor closure remains mandatory.
