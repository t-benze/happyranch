# Automatic workflow setup — incremental delivery

> **THR-436 update.** Current [preset availability and retained history](../agent-guides/contracts/reusable-workflows.md#withdrawn-preset-history) supersede any Draft → Review launch or registration guidance here. Original evidence is preserved.

> THR-404 group 6: sequential settings writes/original replay and builtin catalog
> registration originally authenticate selected definition/settings chains with zero run
> roots. PR3 D36/D38 narrows eligible paths to original pins/receipts plus indexed
> current settings; compatibility keeps the complete readers. Settings validate
> their own appended generation/receipt before publication. Exclusively
> fresh org creation uses exact structure, bounded positive empty owned data and
> original native/version/cutover seed, identity, FK and physical checks, retaining
> O_EXCL/inode proof. Existing DBs never use this fresh path. Global installation,
> compatibility load, bootstrap and public Founder cutover retain COMPLETE
> validation under STOP-1. D38 eligible startup uses the distinct
> [schema certificate](../agent-guides/contracts/reusable-workflows.md#pr3-d38-light-attachment).
> Original CAS/pins, native reservation/safety, authority, locks and budgets stay.
> [Current reader contract](2026-11-09-sequential-history-reader-d2.md#settings-builtin-registration-and-fresh-creation--thr-404-group-6).

Current R2 units (a) and (b) addendum: additive Coding v3/@2 setup reads/Save and separate
Founder Allow/Disable are supported in source. Save preserves admission; Disable
affects new starts only; immutable admitted pins and @1 contracts are retained.
Public Start@2 admission/continuation is supported by
[R2 unit (b)](../agent-guides/contracts/reusable-workflows.md#r2-unit-b-start2-admission-and-continuation);
R2 unit(c) now adds `release/happyranch/draft-review@1` on generic ABI@2 via the same catalog, definition-only registrar and Start@2 path. The Setup API catalog includes installed Coding v2/v3 and Draft v1. Workflows → Setup
has a Coding | Draft → Review selector (PR 4; superseded by THR-436 PR 3, which removed the selector — see the [web guide](../agent-guides/web-and-cli.md#workflows-tab-editor-thr-424-v4)); the offline script stays unchanged. See the [current contract](../agent-guides/contracts/reusable-workflows.md#r2-unit-c-supported-draft--review-bundle). Registration
still creates no defaults or admission; offline fresh admission remains refused.
Live setup/Allow/deploy/restart/pilot are not performed by source delivery.
Exact routes, custody and supported fixture commands:
[R2 setup/admission contract](../agent-guides/contracts/reusable-workflows.md#r2-unit-a-saved-defaults-and-new-run-admission).

Founder THR-336 message 194 assigns full physical integrity to installation
and a separate daily report, while retaining complete logical validation on
loads. The approved design is TASK-16078 design v6 (SHA256
`5f2205bbdde16f016f27b9becf7f0ac2d9205831f904dc08f19e1f7820382497`),
reviewed in TASK-16087. Root TASK-16061's `i1-split-ruling.md` separates the
install gates (I1a) from the daily read-only advisory report (I1b).

## P02 existing-org startup upgrade disconnected

Founder THR-336 msg331/msg467 cleanup B removes the A4 existing-org upgrade mount
and its private daemon helper entry. Startup attaches existing orgs through the
ordinary SH fence and complete reader, without installing/adopting missing old
workflow storage, performing S2b upgrades or consulting prior setup attempts.
Required-layout failures stay contained in the ordinary per-org held state.
There is no automatic backup, helper, registration attempt, fallback install or
migration warning. Existing backups, evidence, dormant old tables and bundled
Coding v1 seeds remain untouched. Positively fresh org creation remains direct
schema2, with current definition-only bundled-preset registration.

Fresh orgs also install the complete [authoring companion](../agent-guides/contracts/reusable-workflows.md#org-workflow-storage)
on the pending layout. Existing absent, classic and pending orgs never gain
these objects at startup. Only the [offline authoring procedure](../operations/workflow-authoring.md)
can extend exact schema2/ownership2 storage on classic orgs with Coding
or on pending orgs. It preserves the installed layout. Marker 2 and exactly
three registered package pins remain the setup contract. Author versions
are never presets.

PR2 stage 2A extends fresh schema2 with the exact pending-notification/index
suffix described in the [current storage contract](../agent-guides/contracts/reusable-workflows.md#retained-storage-and-preservation-after-cleanup-b).
The marker remains 2; a separate recognized-layout field distinguishes classic from pending
storage independently of the authoring companion. Existing orgs retain their exact old shape, complete readers,
cap and engine-1 behavior. Startup installs no suffix or native tasks index.
Partial/extra/altered suffix objects refuse. Only the pending layout uses
the new triggers. Existing classic orgs stay on the classic layout.
There is currently no supported upgrade path to pending.
Per-run reading is now selected for explicit run-owned writers only when indexed
operational checks exclude engine-1 and retained/unsupported work. Complete
load/readers keep their previous reads. PR3 narrows eligible Setup/settings Save
and registration to original pins/current settings; compatibility retains the
previous complete readers.
Eligible source-session delivery validates at most 32 notifications; consumption
and receipt replay validate the whole page and exact consumed set without
cancellation reservation. Source-outer publication validates its current-result
batch. Eligible per-meter journal data is shared by exact stored text inside
one connection/transaction, with native control-row writer invalidation and
fresh per-reference closure/identity checks. Unelected/compatibility readers
remain independent; large-journal refusal and sticky unknown custody remain.
Source questions and the history allowance ship in PR 2; cap removal remains
PR 3. This text grants no live operator action.

Startup diagnostics measure the full ordinary interval without upgrade-time
subtraction; `workflow_upgrade` is no longer emitted. PR1925's pre-worker
nonpublishing sequential settlement, publication after wiring with
`diagnostics=False`, timing spans, first normal-interval reaper delay and
`StartupPublication.tla` remain unchanged. The lifecycle contract owns current
[attachment custody](../agent-guides/contracts/runtime-lifecycle.md#a4-startup-attachment-custody).
The focused no-upgrade proof is
`bash scripts/test-daemon-startup-timing.sh --no-upgrade`; it observes private
bare/legacy/current org storage and startup attachment without listeners/workers.
P11 retires the schema1 fixture with its creation/reference support.
The former `--bootstrap-startup`, `--automatic-schema2` and timing
`--startup_budget` selections are retired with their startup behavior.

The A4/S2b sections below describe historical delivery only. They do not mount
an upgrade or grant live operations; deploy/restart and live mutation remain
Founder-reserved, and PR1252 remains held.

## S9 final reader checkpoint

S9 defers `sequential_acquisition.py`: current generic consumers beyond the
closed extraction set still share the original `coding_authority_history`
primitives. Coding authority/history and complete/selected sequential readers
remain in their existing owners, with exact native projections and original
logical/SQL/deadline charges. The unpublished load's default-policy identities
and once-per-caller reuse accounting are unchanged. See the
[final reader map](../agent-guides/contracts/reusable-workflows.md#s9-final-reader-parity-and-naming-deferral).

This is a source/doc parity checkpoint, not a new bootstrap phase or installer.
The historical S2b schema2 upgrade and backup/preservation contract below
was disconnected from startup by P02; P11 removes its underlying installer and
schema1 reference. Current reader/fresh-creation budgets
and integrity contracts retain their separate owners. Registration adds generic Coding v3 data only; public @2 admission/continuation
is supported by R2 unit (b) above. Coding defaults stay Disabled/unset until explicit
Founder setup/Allow. Live qualification, setup/roles/Allow,
deployment/restart and pilot remain separately authorized operations.

<a id="s2b-automatic-schema2-qualification"></a>

## Historical S2b automatic schema2 qualification

Before P02, the A4 startup owner targeted schema2 through the S2a installer,
including a verified-backup, zero-history-only schema1 upgrade. P02 disconnected
that startup path; P10 retired the offline CLI; P11 removes the underlying
installer, install allowance/inventory/uncertainty types, schema1 reference and
upgrade construction. Residual schema1 storage now fails closed under complete
and selected final-v2 reference comparison; it is never treated as absent or
installable. No upgrade, restore or downgrade path remains here.

P01 positively fresh POST `/orgs` still creates final schema2 directly. Its
initializer, complete history/org/ownership/FK checks, physical fresh-target
check, original budgets and definition-only preset registration are unchanged.
Engine@1 history inside schema2 retains its original epoch, content-return and
verified-check meaning, with native ownership versions2/3 and dormant family
relations intact. Dormant builtin Coding v1 seeds remain unchanged.

Existing setup/backup/hold evidence remains historical provenance. Its advisory
parser and current storage-status projection retain their independent owners;
no prior attempt is replayed or used to authorize installation. The historical
A4/S2b and installer callback shell cases are retired with their owners. Current
status/direct-v2, startup isolation, publication, physical integrity and timing
checks remain in their existing venues. The no-upgrade startup fixture now
covers bare, complete legacy J and final-v2 orgs; the schemaone fixture created
schema1 and retires with that support.

No live install, deploy, restart, settings/Allow change or pilot run is authorized.

<a id="a4-startup-and-r2-amendment--thr-336-msg250251-a42"></a>

## Historical A4 startup and R2 amendment — THR-336 msg250/251 (A4:2)

The former A4 owner automatically qualified and upgraded existing orgs under
original EX custody, verified backup and bounded private workers. P02 disconnected
that startup path under Founder THR-336 msg331/msg467 cleanup B; P03–P08 retired
its worker, writer, rehearsal, prerequisite, source and selection owners. P09
removes the remaining startup coordinator, phase publisher, directory diagnostics
and wire helpers, including `BootstrapStartup` and `BootstrapAttempt` in
`workflow_sequential_bootstrap.py`. Its upgrade windows and evidence latches are
historical protocol, with no current startup caller or retry authority.

Stored attempt records, backups, dormant tables and bundled seeds remain
unchanged. Ordinary startup isolation, A1 custody, current readiness, complete
readers, A2 direct-v2 creation and I1a/I1b integrity retain their own contracts.
Source removal authorizes no live install, restore, cleanup, deployment or restart.

## I1a: mandatory full integrity during offline installation

`runtime/infrastructure/workflow_integrity.py` owns the explicit native full
`PRAGMA integrity_check`. Success requires exactly one single-cell text `ok`
row followed by normal cursor completion. Non-ok results and corruption errors
fail; malformed results, interruptions, SQL exhaustion, expired deadlines,
busy locks and I/O failures are unavailable. Neither disposition can pass.
Returned corruption text, SQL, native errors and cells are never published.
The helper has no daemon dependency, does no writes and supports read-only,
query-only snapshots for I1b's later caller. Its caller owns the progress slot.

One operation owns one cumulative integrity ledger of at most 640,000,000 VM
steps. Reservations precede execution and each progress interval (at most 1000
steps); unused final reservations stay charged across checks. The absolute
deadline is clipped to the original operation deadline; the offline operation
retains its 900-second ceiling. This ledger is separate from L32M, A/B/C2M,
logical limits and complete-reader acquisition. P11 removes the separate
`SequentialInstallAllowance` and installer inventory; the integrity ledger does
not extend complete-reader or load policies.

The historical offline CLI/primitive (retired by P10/P11) required these checks:

1. The coherent read-only source, before accepting the operator's backup.
2. The independently hashed backup reopened read-only/query-only, before
   accepting it as verified or opening a source writer.
3. The source in the actual writer snapshot after `BEGIN IMMEDIATE`, before
   copying or rebuilding storage.
4. The actual writable target transaction after complete target and original
   preservation validation, before the final offline/identity checks and any
   COMMIT attempt.

The offline CLI still consumes an operator-created checkpointed SQLite backup;
it creates no backup, durable `backup_verified` phase, fsync/permit coordinator,
size rehearsal or automatic bootstrap caller. Those existing operator contracts
remain in force; the later automatic bootstrap caller belongs to A4.

Failures expose only `install_integrity_failed stage=source|backup|writer_source|target`
or `install_integrity_unavailable stage=... cause=sql_budget|deadline|busy|io|invalid_result`.
Before writes, refusal has zero install effects. The primitive owns rollback;
after writer acquisition the CLI closes that connection and independently
reopens read-only to prove original SQL/typed-cell/rowid inventory equality.
Only proved pre-COMMIT preservation is `not_installed` (exit 1); failed rollback,
close or equality proof is `unknown` (exit 4). Attempted COMMIT retains its
existing uncertainty contract. No post-COMMIT physical veto, restore, retry or
compensating DDL is introduced. Backup bytes remain untouched.

## Delivery boundaries

I1a initially retained inline load-time full integrity checks; I2 now removes
that redundancy under the [current policy](#i2-load-and-revalidation-policy).
Full FK validation, parts 2–7, L32M, separate A/B/C2M allowances, logical caps, five-second complete-reader deadline
and existing load callers remain unchanged. I1a recorded installed primary
capacity as **EXPECTED REFUSAL — part 1 retained until I2**, never a success
claim for that earlier stage. I2 owns the subsequent successful-read gate.

The daily advisory report is I1b; this slice adds no monitor, scheduler or daemon
entrypoint. I2 depends on both I1a and I1b and the separately assigned status
visibility work. No live installation, restart, migration, role/admission change,
workflow run or Product E2E authority follows source delivery.

## Verification venue

Extend `scripts/test-workflow-schema-load.sh`, including its focused
`--install-integrity` selection. Four gate cases use a genuine native corrupt
index result while preceding gates remain real; observe refusal, original
inventory/hash equality, zero pre-write install DML or owned rollback, and zero
COMMIT attempts. Also cover rollback/equality uncertainty, malformed/interrupted
delivery, busy/I/O, cumulative SQL/deadline exhaustion, sanitized output/audit
and clean end-to-end install/reopen. Test-side fault injection adds no production
success stub or test-only parameter. Gate-removal proof runs in scratch with
byte-exact restoration on Python 3.12 and 3.14.

The full existing shell venue on both runtimes and `scripts/local_ci.sh all`
run as one durable own-task job at the final clean head. Actual terminal
show/output receipts are required before claiming those checks pass. Required
hosted checks remain exactly Source Boundary Lint and Web Lint (Node 24).


## I1b: daily read-only advisory report

This additive slice implements the daily owner described in TASK-16078 design
v6, under TASK-16061 `i1b-dispatch-ruling.md`. R-I1b-1 uses at most 0.5 seconds
cumulative SQLite admission/busy wait because A1's SH interval does not yet
exist; it adds no lock protocol. R-I1b-2 excludes old PR1249 and its physical
health implementation.

The existing future-local 03:00 disk-sweeper wake independently launches the
lifespan-owned monitor before sweep stop/marker/reservation work. A pass captures
known org roots, including broken/unattached roots, and serves them serially.
Reserved/uninitialized non-org folders are excluded. Each org/date is reserved
before reading; restart/repeat/rollback cannot duplicate a reserved attempt.
Daemon downtime misses the date; there is no startup catch-up or new Schedule.

The dedicated source/frozen helper enters before normal daemon startup and
opens one literal live `mode=ro`, `query_only=ON` snapshot, with no immutable flag
or Database constructor. It reuses I1a's native full checker unchanged: exactly
one literal `ok` plus normal EOF is the only success. A separate original daily
60s/640M budget uses 1000-step callbacks and a one MiB value limit. At timeout
or cancellation the parent terminates/kills and supervises for at most a further
two seconds. Unobserved original workers stay in custody; no replacement reader
starts and later orgs record unavailable/in_flight_reader. No indefinite
shutdown join or sweep deletion/native-writer authority is introduced.

Closed pipe records are at most 16 KiB; reports at most 4 KiB. The existing
empty-task/daemon audit envelope uses `workflow_integrity_check` and format
`workflow-integrity-report@1`. Org/runtime/date/timezone, UTC start/finish,
outcome/reason/stage, elapsed/steps, snapshot identity digest, report id and
reporting contain no raw DB diagnostics or cells. Private no-follow/single-link
0700/0600 external org/date receipts/finals and a dir-fd latest pointer are
fsynced. Date observations never overwrite; latest carries the separately
observed audit reporting status after the closed read connection is released.
Both sinks failing logs `workflow_integrity_report_unavailable` without a
persistence claim. Reporting subprocess deadlines retain uncertain writes.
See [observability](../agent-guides/contracts/observability.md#daily-workflow-physical-integrity-advisory-i1b).

The existing shell venue adds `--daily-integrity` private cases on 3.12/3.14;
no new CI lane or test-only production seam. Actual full-suite persistent-job
receipts and both exact-head hosted lints remain required before readiness.
Independent review/QA and manager guarded merge remain. No daily result gates
loads/tasks/workflows/admission. I2 removes inline physical checks; complete
FK/parts 2–7, L32M/A-B-C/logical caps/five-second readers remain. A3 status
visibility and A4 bootstrap are separate deliveries; no live install, restart or deploy.

Attempt identity includes runtime key as well as slug/date, so an in-process
runtime switch cannot consume another runtime's same-day attempt.


## Independent workflow setup status (A3)

Founder-bearer GET `/api/v1/runtime/workflow-setup/orgs/{slug}` independently
observes current storage and reads the bounded I1b latest report. P01 preserves
`workflow-setup-status@1`, its states and nullable fields. `installed_verified`
means the complete final schema2/ownership2 layout, marker 2 and exact reviewed
Coding@2, Coding@3 and Draft→Review@1 catalog rows were observed in one read-only
snapshot. Both F+coding live storage and fresh J+coding are accepted. Settings
are optional: empty/Disabled defaults do not prevent readiness. Missing catalog
rows remain unverified. P11 removes schema1 support: residual schema1 storage,
bad current markers/pins,
unsafe paths, unavailable fences, busy storage, identity drift and exhausted
budgets fail closed. No history scan or status-driven install/registration runs.

The route passes its original one-second absolute monotonic deadline through
reference construction, preset selection, SQL acquisition and identity/close
bookends. `read_sequential_layout` intersects a supplied deadline with its normal
five-second default. Nested SQL scopes restore their enclosing hooks/deadlines;
existing 32768/65536 traversal and SQL/byte limits stay unchanged. The original
org fence, no-follow file identity and one `mode=ro`, `query_only` snapshot remain
held through close. Historical attempt directories are untouched and do not
determine current readiness. No upgrade proof is projected: `attempt_time` and
`backup_path` are null. The historical A4 parser remains separately owned; P09 removes its obsolete publisher and startup coordinator.
Daily integrity reporting remains independent and grants no admission authority.
Unknown slugs return a closed 404, unexpected query/body is 422, idle is 409,
and success uses no-store. Existing authentication and DTO fields are unchanged.

The existing Workflows surface shows status independently of failed
definition/settings reads. The task banner returns empty only after a real
task, current authority and complete history prove sequential absence.
Corrupt, partial, denied or exhausted reads retain their original errors,
including when current structural readiness reports success. A3 changes no integrity
reader, FK check, logical/SQL cap or five-second policy; I2 separately removes
load-time physical checks.

The card exposes only `integrity_report` outcome, closed reason, original
checked_at/scheduled_date and external/audit reporting. Stale results retain
their original date; missing or unavailable evidence never means today's
success. No raw integrity diagnostics cross the route. Setup/report evidence
grants no workflow permission. English and Simplified Chinese share this
behavior. No page, Audit UI, notification or required check is added.

### Historical A4 attempt evidence

P09 retires the publisher and `--bootstrap-journal` cases. Existing records and
their original uncertainty remain untouched; current readiness is independent.

The separately retained historical A4 evidence parser recognizes `workflow-setup-event@1`
records named `00.json` onward
under the private runtime-key/org/attempt backup namespace. The closed record
contains runtime_key, org_slug, attempt_id, sequence, previous_digest (SHA-256
of the previous exact record bytes, null initially), phase, state, reason,
attempt_time (one UTC attempt identity), backup_path, db_identity
(path/device/inode), source_inventory_digest, backup_sha256 and target_version=1.
The ordered phases are intent → backup_verified → pre_commit → committed →
verified → registered. A positively recorded not_installed may terminate strictly
before any COMMIT attempt; a last pre_commit alone remains unknown. A4 must publish the
corresponding original-owned evidence; A3 never manufactures it. Multiple
attempts or unrecognized phase/reason evidence remain unknown pending explicit
owner reconciliation, and safe path metadata is not independent backup-content
verification. The retained parser opens neither the backup nor the org database.
The advisory
status reader instead opens the current database read-only as described above.

## I2 load and revalidation policy

Founder THR-336 msg194 removes only physical `PRAGMA integrity_check` from
the shared complete checker, every cutover blocker branch and the load-reachable
native attempt constructor helper. No load/revalidation executes `quick_check`
or a replacement physical scan. This includes recovery and its error fallback,
projection, request/replay, public get, downgrade preflight, old-native source,
rebuilt target, post-COMMIT observation and fresh native construction.

Full `foreign_key_check` stays at every original site. Task/mark type, size,
exception and binding guards; Pause rows and ancestry; schema/reference/workflow/
native checks; ownership inventory/equality; both result decision scans; all
cutover state/history/work-closure predicates and blocker identities remain.
L stays 32M SQL steps, A/B/C retain separate 2M allowances, logical charges remain,
and every complete read retains its original 5s deadline. Callers, transaction
ownership and load-certificate invalidation remain unchanged. No skip flag,
caller context, daily-cache substitution or test-only production seam is added.

I1a install gates and I1b daily advisory full checks remain unchanged. Physical
corruption detectable only by the native full check can survive a logical load
until independent detection; install still refuses it before COMMIT. Daily
results grant no certificate or admission. Native old/T2 literals, parent/child
values and rowids, schema/journaling/cleanup/commit uncertainty remain exact.

The historical A0b-2 primary EXPECTED REFUSAL is retained as evidence. I2 owns
fresh private captures and actual DEFAULT writable FIRST/genuine NEXT on Python
3.12/3.14 for happyranch, danze, family and genuine fresh creation. Acceptance is
L≤32M, every complete read <5s and all three orgs plus profile reconciliation
and all current eligible selectors ≤10s (Founder THR-336 msg208; seven-selector
disposition: `dev_agent/output/TASK-16507/selector-disposition.md`). A primary
refusal/limit breach stops implementation
without enlarging any budget or weakening a check. No live installation or
operating qualification follows private-copy evidence.

## A1: cooperative org access fence

`OrgAccessFence@1` in `runtime/infrastructure/org_access_fence.py` owns a stable local flock inode named `<daemon_home>/org-access-fences/<sha256(canonical-runtime-root + NUL + slug)>.lock`. Literal no-follow directory traversal, own 0700 namespace, own single-link regular 0600 lock, supported local filesystem and independent existing DB device/inode observations precede admission. Unknown/remote filesystems, unsafe paths, lost original ownership or contention refuse before SQLite. Files are never unlinked or replaced. Inherited holders share the original open-file description; close never calls LOCK_UN.

OrgState takes SH before naming preflight and Database construction and keeps it until its original local connection closes. Fresh creation/reclaim, source preflight/backup, direct producer fallback and disk-sweep/daily reader/audit intervals are enclosed by their actual owners. Workflow migration/install entrypoints are retired; retained general migrations keep their own gates; sequential Coding/venue setup takes EX after its original human/disposable-host exclusions. EX never replaces existing offline confirmation, registry/lifecycle, backup, integrity, full logical or custody requirements. No workflow-aware generic Database hook or constructor during fence discovery is introduced. Machine-global audit/metrics/direct-connect stores, immutable references, read-only diagnostics and private probes retain their census exclusions.

Profile writers acquire captured org SH gates sorted by stable fence key, rediscover exact dependency attachment membership, then acquire their existing profile flocks/publication/DB locks. Startup cache population first uses `state.py`'s metadata-only runtime org-root provider; it acquires those same gates before profile/cache effects. Normal profile writes refuse discovered but unloaded dependencies. During original dynamic attachment, only that loaded, unpublished candidate joins the exact discovered membership and sorted org-fence set; unrelated unloaded orgs still refuse publication. They cannot pass an org held EX. Initial failed loads absent from usable custody
are retained as exact slug/root pairs for the coordinator's lifetime. Only
startup local mirror/publication synchronization may include precisely those
unloaded roots, with exact discovery checked before and after sorted org fences,
then profile flocks and publisher/DB gates. Coherent healthy orgs may serve/admit;
unknown evidence and returned-held attachments keep their conservative holds.
Global profile changes, consumer writers, dynamic attachment and all operation
group recovery stay refused. Runtime register/use cannot replace this coordinator,
including the same root after repair/removal: the final state-owned swap preflight
refuses before registry/directory/close effects. Shutdown remains enabled; only a
separate process startup reconstructs the map. No setup path borrows a later
profile lease.

The original native JOB owner is **`runtime/daemon/jobs_runner.py`**: `create_subprocess_exec` inherits the original fence description via pass_fds and its parent duplicate is retained through the existing positive `confirm_job_processes_empty` path. Registration, producer commitment, Process/output attribution, and terminal persistence are unchanged. Healthy Linux jobs now require whole-scope cgroup emptiness; macOS and unavailable Linux scope backends retain original group/session proof (THR-359 OPTION A). Process return alone does not release this holder. `routes/jobs.py` does not need an edit.

Bounded-job guardians leave external Stop/shutdown escalation to the daemon,
without duplicate TERM or a shorter shutdown grace. Their independent runtime
deadline still applies after an external TERM or parent loss. A reserved launch
confirmation sidecar and a private helper-only pipe acknowledgement distinguish
successful inner launch from helper admission failure. The helper sends the
acknowledgement only after file fsync and parent-directory open/fsync succeed;
the script does not inherit the pipe. A readable sidecar after a failed
publication, or missing/invalid confirmation, persists `failed/spawn_failed` with the
helper error in stderr; confirmed script nonzero exits remain `completed`.
See [the jobs contract](../agent-guides/contracts/jobs-and-cleanup.md#independent-runtime-budgets-and-retained-job-diagnostics-1699).

Agent sessions use the in-set host supervisor and `runtime/daemon/sessions.py` guardian. A separate shell inherits the original descriptor before native prepare and retains it on EOF/parent loss. The supervisor sends a close instruction only for positive original receipt/quiescence with complete cleanup, or positively unlaunched/abandoned preparation. Provider-wrapper refusal, final-validator veto/deferral and task-commit exceptions record positive never-launched abandonment before the guardian finalizer. Unknown prepare/spawn/cleanup, failed abandonment or lost original guardian remains HOLD. The four platform/executor transport files remain unchanged. This source delivery does not qualify service-wide kill, cold/macOS operating behavior or historical original owners from a dead PID.

The existing schema shell adds focused `--org-access-fence`, `--org-access-openers`, `--org-access-native`, `--org-access-guardian` and `--org-access-profile` selections. They use real EX-holder processes and exact source file/SQLite-open observations, physical org/profile lock acquisition, original guardian close/EOF barriers and a genuinely launched registered native JOB which observes its inherited lock inode after parent copies close. The real empty-org create/reattachment boundary, unrelated unloaded consumer, supervisor refusal branches and repeated pre-open input refusals are covered in these same selections. Input/skeleton and existing-directory refusals positively close the route fence when no DB/native operation began or the original probe positively closed; a probe error without closure proof or later unknown ownership still retains HOLD. Positive original fence closure retires its uncertainty record. No test-only production seam, new test venue, required check or trigger is added. Full ordinary budgets (32M SQL, separate A/B/C 2M, logical charges, 5s reads), <=10s startup envelope, parts 2–7 and I1a/I1b full checks remain unchanged. Automatic selector/requalification, backup/phase/installation and cold whole-startup acceptance belong to A4; obtaining EX supplies no such authority.


## A2: fresh creation and definition-only catalog

2026-11-17 source supersedes the earlier fresh-I/offline-only registration
checkpoint. POST `/orgs` retains A1's pre-open fence and exclusively creates its
skeleton. The distinct `initialize_fresh_org_database` uses native O_EXCL file
creation, the historical J initializer with the constructor metadata exception
below, direct schema2 literals/marker and an empty-only ownership-2 owner
with the schema2 binding view (including source wait sets). Exact structure
validation recognizes the independent J + Coding + sequential schema2/ownership-2 reference.
Bounded positive emptiness of each owned data table, exact version/cutover seeds
and their original validator, native identity and full FK checks precede the
unchanged target full physical integrity check before publication. The route
retains the current Default human-managed team, zero agents and current intentional `none` reviewer
configuration. Historical initializer defaults and generic Database stay
unchanged. The J emptiness check permits only empty native tables, the two exact
completed remote-schema markers, and the constructor-created
`shared_artifact_org_state` singleton: `id=1`, `quota_above=0`,
`crossing_sequence=0`, `reconciliation_status='incomplete'`, NULL
`rollout_started_at`, `last_completed_window`, `preview_acceptance` and
`inventory_review_id`, and `source_protection_verified=0`. Extra rows, any
non-default state or any other native work still refuse before workflow
installation. The constructor seed is unchanged. Startup DB absence is never
fresh-creation authority.

`sequential_builtin.PRESET_CATALOG` literally names only the reviewed Coding v2
source and definition digests. The additive generic catalog holds Coding@3 and Draft→Review@1 on ABI@2; the same registrar selects all three exact definition rows. Resource discovery precedes SQL ownership. Real
OrgState load calls the registrar after its recovery/authority tail. Absent
storage remains historical; held startup publication defers missing registration.
An exact existing definition causes zero writes, including audit/settings rows.
An immutable mismatch refuses without repair or replacing its stored ID.

Before insertion, the owner requires real file/cache authority readiness, the
original mounted native owner, its existing bounded strict census and safety
predicates, and full catalog definition/settings-chain qualification with zero
run roots under publisher/Database locks and an owning writer transaction.
Settings roots include those referencing a missing catalog definition, so
registration cannot silently repair orphaned saved history. The original live
nondurable native reservation is identified by its unique registry addition
while those locks remain held. Only compiled catalog definition bytes are
inserted. Target verification checks exact immutable row bytes, the precise
write count, definition FK state and original authority/native ownership before
COMMIT. This append-only operation does not rescan the entire unchanged retained
history on a replenished ledger. Full selected-chain replay and every existing
COMPLETE global install/bootstrap/public-cutover and compatibility-load checks
remain; D38 eligible light attachment is the explicit exception. L32M, separate
A/B/C2M, logical charges, the original five-second reader deadline, I1a/I1b physical checks and the <=10s all-org startup limit do
not change. Whole production startup qualification remains A4's acceptance.

Registration never creates settings, admission, roles, runs, tasks or Allowed
state. Missing defaults remain Disabled and roles unset; saved settings,
admission and history retain their exact bytes/rowids. The offline operator
shares exact immutable definition selection and retains its own unchanged
cooperative/offline/backup rules. Source delivery grants no live setup,
restart/deployment, role assignment, Allow or genuine Coding scratch authority.
Existing-org automatic installation and visible size holds remain A4.

The existing schema shell's focused `--fresh-catalog` selection covers A2-H
(historical defaults, literal references, exact initializer bytes, native marker
and singleton refusals, and cursor release). A late nonempty-target refusal
retains the historical J commit and rolls back sequential creation. A2-R (the real
POST and native creation, current team/reviewer defaults, exclusive-create
refusal and absent-DB historical startup) and A2-C (literal catalog, absent
insert/exact-zero-write/mismatch refusal, complete preservation including saved
Allowed settings, ordinary FIRST/NEXT registration and actual authority/native
uncertainty) cover the consumers. `--fresh-catalog=historical|route|registration` selects the same
cases for mutation receipts. Private fixture corruption restores the ORIGINAL
immutable triggers and complete layout before any owner under test executes.
No test-only production seam or flag exists. This build runs only focused
Python3.12/3.14 cases and source-boundary lint; the manager owns the one full
schema/local-CI pass at the final approved head (MEM-681). Required hosted checks
stay exactly Source Boundary Lint and Web Lint (Node24), followed by independent
review/QA and manager guarded merge at the exact head. No E2E, V3 or CI trigger
is added.

## A4 construction and isolation checkpoint

The first A4 checkpoint implements the original connection-custody and startup
isolation portion only. See the [current lifecycle contract](../../agent-guides/contracts/runtime-lifecycle.md#a4-startup-attachment-custody).
The existing schema shell adds focused `--startup-isolation` and individual
`--startup-isolation=constructor|database|post_load|selector|profile` selections.
Original constructor handles and secondary close failures remain owned;
per-org post-load/selector failures and unexpected profile classification no
longer abort healthy later construction or the independent app surface.
Startup SQLite uses no busy retries and restores the original serving timeout
after the profile tails. Parts 2–7, original reader budgets, A1 fencing and A2
registration remain unchanged. This checkpoint contains no automatic backup or
installer caller and supplies no first/next rehearsal or whole-startup timing
acceptance. P09 retires the remaining A4 setup scaffolding; these ordinary
startup isolation and custody obligations remain current.

<a id="a4-phase-publication-and-commit-boundary-checkpoint"></a>
### Historical A4 phase publication retired (P09)

P09 removes `workflow_sequential_bootstrap.BootstrapAttempt`, its private
phase-chain publisher, filesystem helpers and `--bootstrap-journal` cases after
the final A4 consumers retire. The shell-only `retained_attempt_status` helper
also retires. No source, backup, stored event or uncertain original handle is
rewritten, restored or cleared by source removal.

P11 retires the independent installer primitive, its optional `before_commit`
callback, the installer-only I1a fixture and `--bootstrap-precommit` cases. The
generic physical checks, current status, ordinary startup identity/failed-close/
no-write checks and A1 custody remain; they do not claim continued installer or
A4 phase-publication behavior.

<a id="a4-coherent-source-and-verified-backup-checkpoint"></a>

### Historical: A4 coherent source and verified backup retired (P07)

The original checkpoint introduced `BootstrapSource`: a coherent query-only WAL
snapshot, exact typed inventory and independent native backup, with file/directory
fsync, SHA-256 and full physical/inventory verification before `backup_verified`.
Original handles and partial images stayed in custody on failure; the stage
never granted restore, checkpoint, replay or original-host qualification.

After P02 disconnects existing-org upgrades and P03 retires the private helper,
P07 removes this unmounted source/backup owner and its 14 owned
`--bootstrap-backup[=CASE]` cases. P05 already removed the combined-volume policy
and its nine cases. The remaining backup-space policy retires with the source owner. No replacement automatic backup is introduced.
Existing images, attempt evidence, dormant Coding v1 seeds and stored history
remain untouched; their presence grants no cleanup, restore or retry authority.

The shared I1a fixture and actual install-integrity source/target assertions,
complete load/reader exhaustion checks and I1b daily read-only checker remain
with their current owners. P08 retires the historical selector/discovery owners;
P09 removes the remaining `BootstrapStartup`/`BootstrapAttempt` evidence residue.
Their file/companion, directory/close helpers and module imports retire with
those owners in P09. The offline interface retains its own explicit
backup and guards; no live setup operation follows from this source retirement.

<a id="a4-private-writable-rehearsal-checkpoint"></a>

### A4 private writable rehearsal retired (P05)

P05 removes the unmounted `BootstrapRehearsal` after P02 disconnects existing-org
upgrades and P03 retires the helper. Its private writable FIRST/NEXT, scratch
copy/custody and combined-volume policy are historical behavior; the owned
`--bootstrap-rehearsal[=CASE]` selection retires with them. Ordinary load/freshness,
actual default SQL exhaustion, current native integrity and definition-only
registration remain with their existing providers. No replacement rehearsal or
live setup operation is introduced.

<a id="a4-read-only-startup-selection-checkpoint"></a>

### Historical: A4 read-only startup selection retired (P08)

P08 removes the unmounted `BootstrapSelection` and its 22 owned
`--bootstrap-selection[=CASE]` cases after P02 disconnected existing-org
upgrades. Its raw presence/phase/identity routing and prior-attempt selection
are historical behavior. Before P09 removed the journal publisher, it refused every nonempty
attempt namespace without reading or adopting a predecessor; old evidence never
authorizes another attempt. Existing records, backups and dormant Coding v1
seeds remain untouched.

Current readiness uses the ordinary layout/status reader. Complete compatibility
load validation, D38 eligible schema-only attachment, A1 original shared-fence custody and A2/direct-v2 creation retain
their existing owners and budgets. Historical routing and closed-reason tests
do not claim coverage of current startup or grant repair/retry authority.

### A4 original writer retired (P04)

P04 removes the unmounted `BootstrapInstall` original writer and
`BootstrapRegistration` stage after P02 disconnects existing-org upgrades and
P03 retires their helper caller. The owned `--bootstrap-install[=CASE]` tests
retire with them. Current definition-only registration, ordinary load/integrity
checks and original default budgets remain with their existing providers.

P05 removes `require_bootstrap_space` and its call before native backup.
The former summed DB/temp/backup/rehearsal headroom policy has no current
caller or supported selection. P07 retired the separate native backup-headroom
check together with source acquisition and the backup implementation.

<a id="a4-original-discovery-and-upgrade-window-checkpoint"></a>

### Historical: A4 discovery and upgrade window retired (P08)

P08 removes the unmounted `BootstrapDiscovery` and its 15 owned
`--bootstrap-discovery[=CASE]` cases. The old SH/EX reselection, upgrade windows,
contention fallback and selector-to-loader transfer are retired A4 behavior.
P09 removes the unreachable `BootstrapStartup` scaffolding;
the retired references supply no supported discovery or installation path.

Ordinary startup isolation, the no-upgrade entry path, A1 shared-fence
acquisition/attachment and A2/direct-v2 creation remain current. Their retained
checks own those separate contracts; they do not preserve retired A4 routing.
No live setup, restart, new run, evidence adoption or retry authority follows.

### Historical: A4 retained native history prerequisite checkpoint

The original checkpoint qualified a coherent query-only source before install
intent or backup. Its strict idle/replay requirements were superseded by the
THR-380 carry-forward contract above. P06 retires the remaining upgrade-only
census and its A4-N owners cases after P02 disconnected automatic upgrades.
Those retired installation checks are no longer provided by the schema shell.

The existing strict `ProducerAdmissionStore`, `NativeWriterStore` and complete
`ThreadAdmissionStore` readers retain native format, append, original identity
and sticky uncertainty in their current domains. Pause reconciliation and
positive original process/preparation custody remain with their original owners;
this retirement supplies no settlement, backfill, replay or release authority.
The former installation-only acquisition/deadline/SQL allowances do not become
ordinary runtime gates. Complete schema/Pause validation and typed preservation
inventory remain under their existing owners.

### Historical: A4 current-domain prerequisite checkpoint

The original checkpoint composed SELECT-only current-domain ownership checks on
the same source before intent or backup. THR-380 superseded its startup idle/replay
requirements; P06 removes the remaining upgrade-only composition and A4-N cases.
Current task/result/recovery, publication/profile lease, authority and remote
operation predicates and readers retain their existing owners and refusals.
Terminal labels, PID/port absence and fresh participation markers supply no
release; no stored history is rewritten. The historical installation budgets
and source latch are no longer a separate current-domain startup prerequisite.

### Historical: A4 repository-preparation prerequisite checkpoint

The original checkpoint required repository-preparation closure on the same
query-only installation source. THR-380 superseded that startup idle/replay
requirement; P06 retires the remaining census and repository A4-N cases.
`TasksMixin.repository_preparation_history_uncommitted` and
`repository_preparation_closed` remain current native owners. Their immutable
owner/repository/sequence, original command receipts or no-admission proof,
worker return, outer closure and validated closure rules are unchanged. A valid
unfinished prefix, dead process, terminal task or successful command cannot
supply missing preparation/outer evidence. Retirement grants no live host,
registry or cooperating-host clearance and no settlement or retry authority.

### A4 final entry startup isolation checkpoint

The custody boundary also spans the actual daemon entry tail after
`DaemonState.from_runtime`: original owner binding, later selector initialization,
recovery and publication retain their order and original owners. A per-org
SQLite/filesystem/data or unexpected exception holds that exact attachment and
primary cause, then permits later independent tails. Conservative profile
dependency classification runs after that iteration; no failed org is retried.
Process cancellation propagates through the original construction cleanup.
The entire final tail uses zero SQLite busy waiting, including profile work;
only its still-runnable attachments restore the existing five-second timeout.

Existing `--startup-isolation=main_owner|main_selector|main_sweep|main_unexpected|main_cancel|main_success|main_restore`
rows observe this production boundary with real private OrgStates/connections,
a native SQL authorizer refusal, actual later-org tails and independent ASGI
health. They do not claim whole-listener startup timing or setup qualification.
P09 retires the automatic bootstrap scaffolding. These ordinary startup
isolation checks remain current; no budget or native/authentication semantic
predicate is relaxed.


### P03 private worker providers retired

After P02 disconnected A4 startup and its source/frozen helper dispatch, P03
removes the private worker control, helper main and supervisor definitions.
There is no mounted worker launch or parent COMMIT-permit transport. Remaining
A4 support classes and wire helpers are removed through P09;
they confer no current startup installation authority. Ordinary A1 fences,
fresh-org direct-schema2 creation and current engine/load/integrity checks stay.

The historical A4 private-worker proof covered helper success, qualification
refusal, cancellation, pre_commit kill, original COMMIT reserve, delayed spawn,
source/attempt EOF and invalid permits, including persisted source inventory and
original parent EX custody. PR1942 retired its `--bootstrap-worker[=CASE]` table
as the P02 prerequisite, before this provider cut; no test is removed by P03.
That selector is no longer runnable. P02's no-upgrade
startup cases now observe attachment/hold, unchanged workflow storage and absence
of upgrade artifacts. Historical private-worker proof supplies no current
whole-startup/listener acceptance.

## Backup directory permissions and diagnostics

This section records the historical A4 backup path and its diagnostics. P02
disconnected automatic backup creation; P03 removes the private helper. Existing
backup files and evidence remain untouched.

The automatic backup directory defaults to
`~/.happyranch/backups/workflow-sequential/<runtime-key>/<org>/<attempt-id>/`.
Every component created below the daemon home (`backups`, `workflow-sequential`,
the runtime key, org and attempt directory) must be a real directory, owned by
the daemon user, with mode **0700**. Existing wrong-mode directories are refused,
not chmodded or repaired; symlinks and wrong owners/types also remain refused.

The installer logs the exact failed path, check and underlying exception.
Creation failures identify `mkdir` or parent `fsync`, the literal target and parent,
and available metadata for both. Failed no-follow opens retain observed mode, UID
and type; unavailable observations are explicit. Private namespace expectations
are `0700`, daemon UID and directory; ordinary ancestors have no private-mode or
owner expectation. Diagnostic metadata never grants retry or repair authority.
The retired private helper sent filesystem diagnostics to daemon stderr and
logged escaping failures by exception type only. That helper log path is no
longer reachable. Remaining filesystem checks retain their metadata-only
diagnostics, without settings, credentials or database contents.


## Post-install legacy readers (#1744)

Plain `_read_workflow_schema` callers select the same installed-layout reader
as org load (`workflow_schema_load.read_org_layout`). Installed sequential
storage requires the complete sequential history read before the retained
Coding/document composition; structural recognition alone is insufficient.
Coding's native-row exclusions consume `_sequential_validated_rows`, and
`validate_ownership_data` needs that authenticated scope for version 2/3 marks.
The original connection, caller transaction and retained Coding allowance are
preserved. Only the complete sequential reader installs the contextvar; its
recursive retained calls bypass selection exactly as before.

The canonical combined comparison still recognizes ownership 0/1/2 and sequential
schema versions 1/2. It compares every reserved object and layout detail; partial,
foreign or altered `workflow_seq_*` families refuse. Sequential row, FK, ownership
and history checks remain required, with their existing budgets and deadline.
No installation, migration or missing-run cancellation shortcut is introduced.
The task-cancel route logs the reconciliation code, task ID, exception/cause
class names and declared categorical authority code before each opaque
cancellation 409. Exception text, tracebacks and stored input values are excluded.

Current cancellation, corruption and privacy regressions live in
`scripts/test_task_cancel.py`, using direct final-v2 storage. The A4-only
bootstrap remainder is retired by P50.retire after P02 disconnects its startup
path; the historical delivery sections above remain provenance. See
[Local CI](../operations/local-ci.md#workflow-coverage-after-a4-retirement) for the
retained SQL-exhaustion and shared startup/thread release coverage.
