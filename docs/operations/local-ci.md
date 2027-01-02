# Local CI

## Goal-end workflow schema pass

At the authorized merged-main head, the manager runs the
[checked-in list](../../scripts/workflow-schema-runlist.txt) once through the
[parallel runner](../../scripts/run-workflow-schema-suite.sh) in a persistent
job (THR-336 and THR-427). Keep the goal's round and time limits. This manual
pass uses Python 3.14 only and adds no PR check, hook or schedule.

```bash
scripts/run-workflow-schema-suite.sh --check
scripts/run-workflow-schema-suite.sh --list
scripts/run-workflow-schema-suite.sh -j 6 --output "$TMPDIR/schema-pass"
```

**Only when the goal touches notification, delivery or schema-validation code**,
add `--notifications` to the list and execution commands for that same pass.
It starts `--pr2-run=acceptance-notifications` alongside the other entries.
Budget about 20 minutes normally or 70 minutes with that 10,000-run tier.
These are estimates. The [bulk notification checks](#pr-2-workflow-baseline-measurements)
stay on demand.

The runner checks the list against the harness parser before launch. Each
`full` row is one invocation in scheduling order. `conditional` requires the
flag above. Use the original harness directly for `on-demand` work. Each
`subset` row names its covering full entry first. The `alias` and subset rows
enumerate accepted spellings, with comma-separated values for a common flag.
Update classifications alongside selector changes and rerun `--check`.

The 799 spellings include 129 full selectors, 1 conditional selector,
15 on-demand selectors, 546 subsets and 108 aliases. Five additional classic
pairs bring the default plan to 134 processes, or 135 with `--notifications`.

The no-argument harness is a serial subset of this pass. Its cases run via
their component selectors, including each visit job. `--startup-tail` includes
bounded acquisition and returned storage. `--sequential-reuse` includes dormant
and physical corruption. `--s6b=all` exports and consumes one private 100-run
history in order. The two pinned legacy byte checks run separately because
their aggregates exclude them. The classic pairs use the original input
layout, with the views check selected directly through S7a. Both cap inputs
check fourth-run admission. The allowance-layout
and chain-ids cases need Git object `bc2a9ef3b60a972b9053115796a61fc2cdddda33`
(the pre-#2005 reader) locally for their private archives.

Use a new output directory. `plan.txt` assigns one-based IDs. `summary.tsv`
records selector, exit, start offset and wall seconds, byte counts and SHA-256
for each complete raw `ID.stdout` and `ID.stderr`. Any failure or missing result
fails the run. There are no retries. Inspect the actual job receipt and streams.
For focused verification only, pass `--only-file PATH` with exact lines from
`--list` and a fresh output directory. A focused run proves only those entries.

## Focused roots and settlement diagnostics

Run `uv run --frozen pytest scripts/test_roots_settlement.py -q --tb=short` for standalone synthetic SQLite and ASGI checks without lifespan.

## Focused cleanup batch refusals (THR-407)

Run `python3 scripts/witness_cleanup_boundary.py --case B1 --source-root "$PWD" --evidence-dir "$TMPDIR/cleanup-b1"`
from the task worktree, with a fresh evidence directory; select `B2` with a
different evidence directory for the missing-namespace negative. B1 drives the
shipping batch over two disposable Git worktrees: TASK-10284 on a mismatched
branch must journal exit 2 / `task_mapping_branch`, then the next row reaches
its retention gate. B2 injects a non-refusal runner return without a namespace
and requires publication failure, no journal row and no next attempt. These
manual witnesses do not run retired units, integration or Product E2E and add
no CI trigger. They prove refusal sequencing, not live deletion eligibility.

The same command supports `B3` (held zombie and already-reaped group members)
and `B4` (zombie leader with a live thread, live member, mixed zombie/live
membership, denied, malformed and empty `ps`
evidence), each with a fresh evidence directory. These Linux-only process
witnesses synchronize on real `/proc` states, then drive the shipping batch,
runner, journal and acknowledgement. B3 must acknowledge two ordinary refusals
and finish; B4 must journal a residue halt and never admit row two. Test-side
process birth keeps each runner group in the private witness session so the
witness can own/reap the synthetic member; shipping group classification and
termination are unchanged. Every synthetic child must be dead before witness
teardown and is reaped. No existing workspace worktree or live cleanup is used.

Use the same command with `B5` to check exact census retries and separate
captures in the terminal journal evidence. Two busy replies must refuse,
a deadline followed by success must reach the retention gate, and a 502
or a similar detail must refuse immediately. Linux `B6` stalls a nested
transport under `preserved` and checks its owner group, timeout refusal and
absence of adopted descendants in the witness. B6 also forces the inner
helper's Darwin path with a TERM-ignoring transport. The Linux witness
stands in for launchd and must find no live adoptees before teardown.
Native macOS is outside this simulation. Neither case removes a candidate.
Use the same command with `O4` on Linux for observer owner recalls. Synthetic
proc inputs and CLI replies drive an empty disposable batch. Check recovery
in both phases, repeated busy failures before and after launch, a lookalike
detail, exact call counts, the delay and both native receipts.

Use `T4` for preparation owner and frozen candidate recalls and `B8` for peer history. Both
check recovery, repeated refusal, exact error matching and separate receipts.
`B7` exercises a consistent pair of remote reads lasting over five seconds.
On Linux it also checks that a successful transport's short-lived child
is reaped and a lingering child refuses preservation. `B9` checks a
34,000-file dependency tree, repeated snapshots, drift and byte limits.
`B10` runs the candidate and journal against disposable registered worktrees
with synthetic remote, scan-job and owner receipts. It checks unknown scans,
timeouts, positive use, incomplete owner evidence, a late job and cache restoration.
`N1` uses a synthetic Linux proc tree and a fresh evidence directory on a
block-backed filesystem to exercise mount exclusion, changes after the host
population check, root mismatches, retained ancestor directories and file
or mapping hits. It reads directory metadata for /dev/shm and /dev/pts and
mount IDs from /proc/self/fdinfo. No live scan or action runs.

For the read policy model, use the [pinned TLC command](../specs/formal/task-lifecycle/README.md#run-tlc)
in `docs/specs/formal/workspace-cleanup` with `CensusRead.cfg`, module
`CensusRead` and a fresh scratch metadir.

D33 cap removal renews `--start2=capacity` (real atomic HTTP batches4/8),
`--s7a=start_preflight` (eight independent prospective meters and exact replay),
`--pr2-run=batch-width`, four `--pr2-run=admission-{shared,distinct}-{batch,successive}`
selectors (widths 1–8, every member cancelled independently), and
`--start2=prompt`. Run with the supported prefix
`WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh`.
Add `--pr2-classic` to exercise classic storage. All original per-run, payload
and native journal bounds remain. `--s7a=write_headroom` checks four separate
OWN meters on eligible storage and the largest individual cancellation against
precharged classic byte, work, row, SQL and deadline limits. `--pr2-baseline=cap`
checks fourth-run admission. On pending storage, `--s7a=start_preflight`
also admits three or four members before adding a terminal engine-1 run.
The original batch replays and publishes at three. At four, replay refuses
and publication keeps the committed source proofs without queueing visits.
`--pr2-run=acceptance-unfinished` checks 1, 2, 3
and 8 unfinished runs. Eligible total cost stays flat. Classic storage still
charges the scalar scan of unfinished identities.
`--pr2-layout=plans` retains headroom index/cursor proof and forbids eligible H
acquisition. `--s6b=history_limits` retains every raw compatibility/sticky-ledger
check and adds real eligible OWN application. With no supplied history fixture,
that focused selector backs up its private admission fixture; caller-supplied
`WORKFLOW_HISTORY_DAMAGE` files are still used unchanged.
D33 uses `--start2=no-count` for eight distinct pins in one batch and in
successive admissions, with each member cancelled independently.
`--start2=no-count-200` admits 200 real unfinished runs in 25 eight-member
batches, measures a new Start (201 total), restores the 200-run snapshot,
admits a real queue candidate and measures source-root cascade cancellation
of 401 native tasks. `--start2=all` runs each case once. The corresponding
`--pr3=` aliases select the same cases. `NO_COUNT_200_SUBTREE` reports all
nested charged meters and the completed selection, if any. A genuine finite
whole-call refusal must carry its typed bound and leave database bytes unchanged.
A second connection also checks that `PRAGMA data_version` stays unchanged across
the call. This catches committed lease writes even when SQLite clears all deleted
bytes. `NO_COUNT_200_BOUND` reports its dimension/request/remaining credit. Such a result
proves atomic refusal, not successful200-run cancellation or live restart.
No product cap or allowance is patched to seed the population.
`--s6b=targeted_size5000` retains the point and cascade cost checks
with four genuinely admitted runs on eligible layouts (classic fixtures retained).
`--s7a=source_outer_capacity` admits four runs on either layout without a reserve
patch, then exhausts the actual remaining validation meter AFTER original proofs;
its typed refusal preserves those proofs and every business/native/queue row.
`--sequential=never_launched` retains complete-reader before/Finished-zero observations
and additionally forbids eligible close mutation from selecting org H.

## Focused model shapes (THR-422 PR B)

`uv run --frozen pytest scripts/test_model_shapes.py -v --tb=short` uses the
existing synthetic ASGI fixture and decision consumer without lifespan or
provider launches. It checks admission without effort, every built-in model
shape, exact configured aliases, unset/custom compatibility, whole-decision
refusal before child allocation, pinned-model saves and stale saved overrides
before executor construction. For explicit Pi providers it checks authored
save/refetch, invalid selections and compatibility with OpenCode model prefixes.
Deterministic Pi and Codex executables capture argv and stdin from new and resumed
launches on the adapter and inline compatibility paths. Codex checks cover
literal effort, omitted effort and refusal before launch. This is outside required
lint/static checks, retired units, general integration and Product E2E.

## Focused harness switch routes (THR-422 PR A)

`uv run --frozen pytest scripts/test_executor_switch.py -v --tb=short` uses the
existing synthetic ASGI fixture without server lifespan or provider launches.
It checks persisted thread resume state and rollback after cleanup, invalidation
audit or final managed-audit failures, effective-settings notices through route
and CLI, and rule-only OpenCode config regeneration (preserving unrelated JSON,
missing/invalid files, safe-write failure, removal and both Claude projections).
Canonical skill materialization is isolated; permission writers and database
reset/transactions run normally. This focused command is outside required
lint/static checks, retired units, general integration and Product E2E.

## PR3 logical audit (TASK-20800, D37 staged)

TASK-20809 adds `--pr3=audit_partition`, `--pr3=audit_partition_notification`, `--pr3=audit_partition_rescan`, `--pr3=audit_partition_sink`, and
`--pr3=audit_retry_bound` to the same aggregate. They exercise real oversized
WITHOUT ROWID keys followed by healthy keys, disjoint interval custody across
actual checkpoint restart, late arrivals behind completed cursors while bad ranges
remain, finding-sink interruption, and a 1001-entry retry
population near the existing 1MiB ceiling. A non-fitting split preserves the
exact old checkpoint and reports incomplete metadata exhaustion. No allowance
is raised. The audit remains report-only and never issues a clean certificate.

TASK-20808 adds `audit_ownership`, `audit_ownership_resume`, `audit_foreign`,
and `audit_compatibility`. Individual `audit_ownership_` cases are `mark_missing`,
`native_missing`, `org`, `owner`, `parent`, `principal`, `sid`, `hidden_binding`.
They cover global native/owner references both ways (including a missing owner
at the minimum signed rowid), hidden foreign bindings/orphans, healthy paged
restart equality, and durable not-audited compatibility counts/keys/causes for
engine1, retained owners, positive retained operations and old layout. These
report-only inventories leave all complete readers and runtime eligibility alone.
The `audit_compatibility_` prefix also selects `engine1`, `retained_owner`,
`workflow_coding_mappings`, or `old_layout` separately.

The same task adds `audit_sources`, `audit_deliveries`, `audit_sources_resume`,
and `audit_sources_singleton` (the original explicit legacy/unmounted boundary).
Individual `audit_sources_` cases: `member_missing`, `member_orphan`, `wait_empty`,
`wait_missing`, `wait_principal`, `batch_missing`, `batch_extra`, `native_decision`.
Individual `audit_deliveries_` cases: `wake`, `orphan`, `membership`, `principal`.
Real two-command native batches exercise exact membership/run closure both ways;
two sources and six delivered SID pages without receipts exercise multi-page
checkpoint/scratch equality and unchanged workflow rows. The existing changed-CAS
and retry/cadence cases remain in the focused audit aggregate.

Use `WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --pr3=audit`.
Short selectors: `audit_pending`, `audit_rows`, `audit_cas`, `audit_checkpoint`,
`audit_retry`, `audit_read_only`, `audit_unavailable`, `audit_cadence` in the same `--pr3=` namespace.
TASK-20803 adds `audit_semantic`, `audit_semantic_resume`, `audit_auxiliary`.
The semantic table can select `audit_semantic_` plus `projection`, `transition`,
`hold`, `control`, `assignment`, `counter`, or `output`. The auxiliary table can
select `audit_auxiliary_` plus `wake_missing`, `wake_extra`,
`visit_notification_missing`, `visit_notification_extra`, `output_native`, or
`control_receipt`. These are focused cases of the same aggregate, not new venues.
These use the existing private real SQLite fixture, genuine admitted/finished
runs, receipt delivery/consumption, report files and the existing audit writer.
They cover missing/extra pending, event/visit digest damage, oversized events,
changed CAS incomplete, atomic write interruption, persisted sequence resume,
one retry before durable finding/skip, later healthy range progress, no healthy
cycle workflow-row/DB-byte writes, bounded daily cadence and actual supervised
helper dispatch. `--daily-integrity` owns the physical monitor's direct caller
regression. No live org/provider/service, full schema suite or Product E2E runs.
The unavailable case uses a genuine oversized WITHOUT ROWID key: its ordinary
cursor stays intact while recorded retry intervals subdivide and healthy domains continue. Restart
loads actual persisted sequence marks; retry failures rotate across domains.
Semantic replay recomputes transitions/controls with the existing reducers,
authenticates holds and native closure, then checks the complete captured
projection only on the final page. Healthy histories with revisions, findings
and replacement controls replay identically at page widths16/1/2 across actual
checkpoint saves/loads. Dependency changes without a new CAS are also incomplete.
The same restart case covers queued, Held, pristine cancellation, launched
cancellation, cancellation finish and native-origin cancellation, and restarts
a 4a chain-only checkpoint without inheriting semantic coverage.
Wake/event equality and visit/outbox completeness are checked in both directions,
with output/native/recipient, assignment, counter and control-receipt damage.
TASK-20804 adds `audit_receipts` and `audit_receipts_resume`; individual
`audit_receipts_` cases are `missing`, `extra`, `outside_page`, `substitution`,
`identity`, `native`, `page`,
and `orphan`. These check exact native decisions, original receipt/page identity,
complete consumed sets both ways, healthy multi-page restart equivalence and
additive checkpoint initialization with zero inherited coverage.
The `audit_settings`/`audit_settings_resume` groups add four healthy historical
generations, exact operations both ways and restart equivalence; individual
`audit_settings_` cases: `gap`, `operation_missing`, `operation_orphan`, `request`,
`receipt`, `definition`, `org`. Rehashed historical receipts/requests still fail.
The named audit predicates now have observations; finite page/dependency/storage
exhaustion still reports incomplete, never a complete audit certificate.

D61 extends `--pr3=audit_retry` with two genuine eight-run Start@2 batches.
The healthy 16-run page reaches the unchanged work meter while authenticating
original native callbacks. Causal read exhaustion, including a SQLite progress
interrupt, reports `incomplete_page_exhausted`, never `logical_page_invalid`.
The same case executes real SQL through both row and event-page progress hooks
until the existing SQL allowance refuses, without changing either meter.
The existing unrecorded retry retains the exact captured range and unchanged
cursor with zero run coverage and no integrity audit row; workflow rows stay unchanged.
Genuine digest/projection/relation failures still report `logical_page_invalid`.
The once-in-cycle retry, durable report before cursor movement, and retry ring
ordering are unchanged; no read allowance or worker page budget is raised.

## PR3 focused Setup/settings/registration (TASK-20788)

Use `WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh`
with one focused selector at a time:

- `--s7a=setup_cost`: measured total GET bytes/work/rows/SQL as generations,
  unrelated finished/unfinished runs and ordinary history grow.
- `--s7a=setup_history_cost` and `--s7a=settings_history_cost` cover finished
  runs (0/1/3), unrelated unfinished runs (0/1/3) and ordinary history (0/50/500).
- `--s7a=settings_cost`: the same total counters for Save, admission, exact replay
  and original-operation recovery, with 10/30/60 generations and fixed-width
  owned generation inputs. `setup_cost` uses the same generation sizes.
- `--s7a=settings_old_generation`: untouched bad old generation remains outside
  current/replay/Save; an act touching its own bad pin refuses.
- `--s7a=settings_compatibility`: old layout, engine-1 and retained operational
  rows select original complete readers and preserve refusals.
- `--s7a=pending_startup`: genuine private `OrgState.load` registers a pending
  release definition and preserves saved settings/receipts, with no workflow runs.
- `--s7a=pending_registration`: real pending catalog registration with growing
  settings generations; native-writer census separately measured and retained.

Direct keepers: `--s7a=settings_scope`, `settings_corruption`, `builtin_scope`,
`write_settings_chain`; `--setup-admission=replay`, `race`, `pins`;
`--sequential=setup_list`. `--pr2-classic --s7a=settings_corruption` retains old-layout
full-chain damage refusal. Cost counters include actual meter SQL progress in
1,000-step ticks. The existing acceptance venue isolation disables prepared-
statement caching so every measured counter, including SQL, must be exactly
flat for fixed-width owned input. Native census costs are
reported separately and are not claimed flat. These selectors are manual-only,
not new CI triggers. Per Founder msg598/msg605, building this stack runs changed
area/direct-caller selectors plus both hosted lints, without accumulated suites,
full schema/100k evidence jobs or per-PR QA. The cap stays until session 6.


THR-336 cleanup B removes the legacy Coding setup/preflight and manual v1
reader campaign. Current schema-load selections, source-boundary checks and
standalone sequential helpers remain supported. The campaign's old manifest,
embedded driver and instructions are retired; no current keeper test is removed
with them. The [goal-end pass](#goal-end-workflow-schema-pass) requires separate authorization.

The focused `WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --i2-cutover`
selection retains C1–C5 real cutover transaction/replay/cold-reopen checks and C6:
a retired operational document row refuses the complete and cutover readers,
with its original durable row, cutover history and transaction ownership unchanged.
It uses disposable SQLite storage and starts no daemon or provider.

The complete retained reader also rejects a Pause admission journal with a
retired Coding owner. Generic metadata discrimination and the original retained
budget preserve that refusal without restoring old operational reconstruction;
`--s7a=mixed_fallback` keeps the native-journal and unchanged-storage checks.

Private dormant F+Coding fixtures use the retained canonical SQL primitives;
the old fresh-install/reopen API is removed. Their SQL shape and stored workflow
input bytes are unchanged. Fresh-org tests use the current creator, and reopened
knowledge fixtures use the complete read-only validator.

## PR 2 workflow baseline measurements

The existing private schema venue accepts
`WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --pr2-baseline=meters`
for the nested/reset meter observer check, `--pr2-baseline=smoke` for one healthy
input across fourteen operations/readers, `--pr2-baseline=matrix` for the
three-size dimensional measurements, and `--pr2-baseline=cap` for fourth-run
admission. Use `--pr2-classic --pr2-baseline=cap` for the classic layout. The matrix finishes historical runs through the
real writers before starting more; native callbacks and closure observations
remain synthetic. It does not start a provider or daemon.

`--pr2-baseline=notifications` measures real delivery/default consumption and
done checks while finishing runs one at a time until the original writer
refuses (or 100 finish). It also checks a two-run page, default whole-page
consumption and unacknowledged redelivery to later synthetic current sessions.

The on-demand bulk probes are **query only**. The rows satisfy SQL checks,
primary and unique keys and foreign keys. Their histories and receipts lack
replay certification. No business operation, startup or full-history validator
runs on these rows.

- On the current layout, option D captures the predicates and bindings used by
  `snapshot_delivery` and `pending_runs` on a real writer fixture. It runs each
  through the bounded reader on fresh bulk data. Inbox and consumption triggers
  maintain `workflow_seq_pending`. At 1,000 and 10,000 pending keys it checks the
  first 32 keys in order. At the same history sizes it also checks three sparse
  keys and an empty page. Each query and state must match exactly on bytes,
  work and rows, with a maximum spread of 10,000 charged SQL steps. Only these
  probes report `flat_assertion_committed=true`.
- The compatibility inbox anti-joins still report costs and refusals at
  100, 1,000, 10,000 and 100,000 notifications with zero or three pending.
  They have no flatness assertion. `--pr2-classic` has no pending projection.
  `--pr2-baseline=notifications-smoke` keeps the 100-row compatibility probes
  and up to three real completed runs.

`settlement_candidate_page` is the original settlement discovery page;
`publication_rediscovery` measures the actual continuation rediscovery call,
including wake validation. They are separate readers. The fourth-run case also
measures both readers with one, two and three Held runs and no publishable visit.

These selectors report the operation's own bytes, work, rows and charged SQL
steps across every observed ledger, including nested or reset meters. SQL totals
include cancellation reservations and the original progress handler's 1,000-step
ticks; they are not an independent exact count of executed VM instructions.
Aggregated totals can exceed one ledger's ceiling. Inputs use fresh private
orgs per dimension/size and fixture-warm connections, with database restoration
between operations. Wall time is descriptive. The pending queries must return
successfully. Other measurements label refusals and input-preparation failures.
An optional absolute `WORKFLOW_BASELINE_OUTPUT` ending in `.gz` saves the full
meter records compressed while writing. Use a durable job for the full matrix.
The baseline notification selector covers query measurements. The separate
`acceptance-notifications` selector below exercises full operations using real
writer histories; query-only measurements never substitute for that result.

The per-run core adds `--pr2-run=damage`: a real native cancel fence accepts a
healthy run beside a damaged earlier source run; own-run damage and the classic
layout still refuse with the original cause and no committed effects. Complete
history remains the damage oracle. `--pr2-run=flat` measures start, advance,
hold/retry, single-run cancel, done-check and source settlement across all
seven baseline dimensions, including 0, 1 and 3 earlier source batches.
It uses the original nested/reset meter observer and requires exact bytes,
work and rows outside the deliberately linear ancestor dimension, with at most
10,000 charged SQL steps' spread for nested 1,000-step tick rounding and index
depth. `source-forty` below separately covers40 finished/consumed source runs;
the full dimensional selection uses a job.
`--pr2-run=damage-core` adds 86 own/other/classic cases across admission pins,
hash/sequence/projection, native closure, outputs, recovery, batch, ownership and
pending custody. Each refused native cancel preserves the complete storage
snapshot; each eligible other-run case commits cancellation. Flat fixtures hold
the owned Save receipt shape and callback INTEGER width constant while the
original historical dimensions grow; raw earlier failed measurements remain
separate evidence.

`--pr2-run=choice` traces the two compatibility questions across real run
validators and cancel, checks a new transaction acquires them again, compares
classic/engine-1/retained fallback data and costs, and propagates a denied
question. It also compares native bytes for the same two active siblings
under run-owned and full-source replay and repeats the full read on the
same ledger to check that compilation starts cold.
Its paired cost connections disable prepared-statement caching so
cumulative VM tick phases match; product meters and nested accounting remain
unchanged. `--pr2-run=mixed-pins` requires a healthy two-definition original
batch to admit atomically, retaining native metadata and all original batch pin checks.
`--pr2-run=mixed-lifecycle` extends it with each run's advance/hold/retry/cancel
and same-batch versus other-batch definition/settings/receipt damage.
Classic cancellation refuses damage in an earlier batch of the same source
without committing effects. Eligible pending cancellation isolates that batch.
Both layouts isolate another source and accept the restored healthy input.
`--pr2-run=batch-width` records fixed-width costs at one and eight distinct pins.
Both layouts check admission of all eight runs and cancellation of one run.

`--pr2-run=source-forty` finishes and consumes40 real runs through the existing
private writers, then compares start, advance, native cancellation, source
settlement, delivery and consumption at 1/40. Bytes/work/rows must match exactly;
the same 10k SQL tolerance remains. The classic layout still refuses at its
original finite ceiling; that is a separate negative compatibility result.
`--pr2-run=source-pages` covers a full 32-run delivered page, partial/default
consumption, exact receipt replay, complete consumed-set damage, owned
notification/event/definition damage, and a source-specific pending-integrity
log event while another source continues. These reuse the private schema venue,
not a new execution venue; no production test seam or cap change.

PR2 shared native journal selectors in the same private schema venue are
`--pr2-run=journal-once` (unchanged journal text charged once),
`journal-fresh`, `journal-fitting`, `journal-exhausted` and `journal-unknown`
with the same `--pr2-run=` prefix. They observe unchanged product meters,
native control-row creation/Save/update invalidation, fresh session and entry
checks, a served fitting cancel through the 1 MiB journal maximum, genuine
run-history exhaustion demonstrated by the acquisition counters before the
route, original clean-close retry, and three unchanged unknown retry/sweep
cycles. Native preparations and real workflow writers use synthetic private
orgs and closure inputs; no provider/systemd launch occurs. Rollback probes
abort only after a fitting real fence; they never inject exhaustion. Finished
carrier repeat preserves the unclassified 409 with zero charge and exact storage.
Source questions and the history allowance use their separate selectors below. Run the
[goal-end pass](#goal-end-workflow-schema-pass) and local CI as durable jobs.

Active preparations reserve space for later cleanup. Five 60,000-byte prompt
owners occupy 303,840 bytes but reserve a peak of 960,235. The sixth must defer
before registration. Releasing one original owner lets the deferred invocation prepare.
Fifteen precommit unknowns fit and the sixteenth defers. A separate ordinary
leaf proves that even a promise with all flags false retains liability after a
failed cleanup. With that promise four more preparations fit, versus five without.

For retained storage the cases use failed cleanups and measure actual diagnostic
growth on original producer tails. Each of sizes 16–18 has a separate private
store and queue. The probes compare reservations, promises, live owners and
queue state independently of database restoration. Classic history must reach
a real journal byte refusal on both the acquisition and served paths. The
first failed request must exceed the remaining bytes on its own ledger.
Only the newest clean original may enable the successful same-target retry.
Unknown owners must survive three more refusal, settlement and drain cycles.

The two history selectors split their inputs by storage layout. The pending
half accepts a real 1,048,576-byte document, then attempts the original
800,000-byte second document through the same candidate writer beneath the
dispatcher. It requires `history_allowance_exhausted` and an identical complete
schema/typed-row snapshot (including row counts) after transaction rollback.
SQLite backup restores the pre-callback fixture before the accepted 245,760-byte
second document; all 18 journal sizes through 1 MiB must fit and the final served
cancel must commit. The classic half uses the existing `_classic_fixture` with
the original 1,048,576/800,000 inputs and every original exhaustion, refusal,
clean-close/exactly-once or unknown retry/sweep assertion. `--pr2-classic`
continues to select only that classic half.

This is a bounded argument for this unchanged three-node ready-prefix family,
which admits at most two document outputs before the final node. At the second
advance, the unchanged 67,108,864-byte allowance reserves 15,637,824 pending
proof bytes, 4,485,760 hold bytes and 16,806,528 cancel bytes, leaving 30,178,752
own bytes. With the first document fixed at 1 MiB, second size `s` costs
`24,852,604 + 11*s + 32*ceil(s/3)` own bytes. The largest integer is 245,821;
the largest whole-KiB input is 245,760, leaving 1,348 bytes. For this control
shape, a full shared journal costs at most 28,314,550 bytes; adding the real
603,059-byte closed-failure delta and a conservative 6.7 MB fixed selected-read
envelope gives 65,796,361 bytes, below the unchanged allowance. Individual
observed ledgers also fit work/row/SQL limits; aggregate observer totals sum
separate ledgers and cannot be compared with one allowance. This establishes
neither universal non-exhaustion nor a limit for other definitions, recovery
graphs, identities, SQL plans, row/work-heavy histories or timing. The classic
input separately demonstrates genuine `root_journal_exhausted`.

The existing `--pr2-layout=plans` keeper also captures the actual bounded
cancellation-headroom cursor and checks its `workflow_seq_headroom_runs` index.
It measures identical query answers and VM/byte counts across 100, 1,000 and
10,000 query-only finished rows. This is query evidence; the real-writer
`--pr2-run=acceptance-notifications` case covers up to 10,000 finished runs.

`--pr2-layout=plans` also inspects SQLite's actual event INSERT program: the
run-to-last-event and visit-to-predecessor-event foreign keys must use their
new-layout indexes without scanning earlier runs or visits. The case compiles
both ordinary and deferred-foreign-key modes, matching the real admission writer.
It compiles both the seven-column task probe and the traced native task INSERT
in separate ordinary and deferred programs. Deferred lookups must use keys for
controls, outbox, evidence, outputs and consumption receipts. Root lookup uses
the task discussion link primary key. The selected child uses the full nonunique
`idx_task_thread_links_selected` index. Neither program may scan persistent
history. The same case compares populated storage before and after installation,
checks statement and commit failures, deferred repair and rollback, and verifies
reopen, schema conflict refusal, ordered audits, posting and withholding.
The complete real-writer notification selector below checks the operations at scale; the plan alone is not that acceptance result.

The same venue supports `--pr2-run=allowance-interrupt`: it interrupts the real
candidate event INSERT through the existing SQL and deadline guards and checks
that the original exception, whole rollback and later fitting acceptance survive.
`--pr2-run=allowance-history3` checks a short history before the full durable-job
`--pr2-run=allowance-history` measurement. The latter uses legal authored limits
up to64 visits, includes retry/rebrief recovery, and measures hold and covered
Held/Running cancellation deltas at3,6,16 and the largest reachable prefix. An
unchanged meter may end the history earlier; that is recorded explicitly.
`--pr2-run=allowance-visits-2k`, `allowance-visits-20k`, `allowance-visits-200k`
and `allowance-visits-max` record the D27 visit boundary with one unfinished run;
`allowance-visits-2k-three` and `allowance-visits-20k-three` retain three unfinished
runs. These are measurements with the product constants, not threshold tuning
or a claim of flat cost. They reuse the private schema fixture and synthetic
native closure inputs; no provider or host launch is involved.

The same venue supports `--pr2-run=acceptance-unfinished`: all six operations
at1/2/3/8 eligible unfinished org runs (classic1/2/3), with independent sources. It forwards every original
cancellation-headroom acquisition and reservation, reporting those costs and
the remaining counters separately. Fresh SQLite connections disable prepared
statement caching, as in the paired compatibility measurement, so seed cache
warmth cannot masquerade as SQL growth. Eligible TOTAL counters remain flat
with zero org-H acquisitions; compatibility retains its H-growth oracle. `--pr2-run=acceptance-ordinary` varies unrelated ordinary
tasks, results and audits independently at0/50/500 using the same six-operation
flat-cost keeper.

Use `--notifications` in the [goal-end pass](#goal-end-workflow-schema-pass) only for goals
touching notification, delivery or schema-validation code. The runner captures
both streams of `--pr2-run=acceptance-notifications` in full. It uses real
writers at 100, 1,000 and 10,000 finished runs. The 100-run checkpoint replaces the separate smoke case. The founder
approved the reduction in THR-427 msg11 because 100,000 real runs would take
an estimated 11.5 hours against a two-hour cap.
The [option D bulk probes](#pr-2-workflow-baseline-measurements) run separately on demand.

An unrelated completed task keeps generated task IDs five digits wide so their
serialized length stays constant. For each operation, `consumed`, `traversed`
and `accepted_rows` must match exactly across sizes. The range of `sql_steps`
must be at most 10,000.

The fixture retains three old unconsumed notifications while consuming later
ones, then measures actual
delivery, default mixed-run page consumption and done checks at every size,
including the all-consumed state. No cloned history or query-only corpus enters
these operations. The fixture's current-session observations stay synthetic;
`NativeTerminalSettlementTests.test_finished_notification_reaches_three_original_source_sessions`
separately drives genuine private TaskInvocation admission, callback and original
close for three later source sessions through the established fake backend.
Neither venue launches a provider, daemon or real systemd operation.
## Focused startup publication and sampling responsiveness (#2079)

```bash
PYTHONPATH=$PWD python3 -B -m unittest scripts.test_database_lock_liveness.StartupSamplingLivenessTests -v
PYTHONPATH=$PWD python3 -B -m unittest scripts.test_job_shutdown.ShutdownTests.test_lifespan_terms_before_runner_drain_and_joins_before_close -v
```

These supported standalone cases use synthetic orgs and held SQLite locks,
without starting a daemon or provider. The loop heartbeat remains live while
startup notification discovery and first metrics collection wait on native
reads. Startup queue insertion precedes task-worker start; cancellation joins
the original native publisher/sampler. Competing metrics writers produce one
throttled durable append with its existing success/failure clocks. The shutdown
keeper retains job TERM, runner-drain, finalizer and DB-close ordering; its
existing patch automatically selects an awaitable mock for the async helper.
The launcher-timing script awaits the actual startup sampler before
its unchanged durable-write assertions. Real-history acceptance remains the
separate private runtime-copy job.

The same standalone class covers stale dream/wake/schedule recovery (#2087):
six running sources over 2,059 synthetic producer rows retain the original
per-source decisions while requiring one exhaustive scan per nonempty pass.
An unrelated malformed tail refuses without changing retained source rows.
Held-lock heartbeat and cancellation cases exercise the shipping joined startup
recovery owner, including its persisted failures and schedule audit. These
cases start no daemon, listener or provider. The companion
`docs/specs/formal/task-lifecycle/ProducerRecovery.tla` uses the existing pinned
TLC recipe with `producer-recovery.cfg`; neither check adds a CI gate.

## Focused startup audit action selection (#2079)

```bash
PYTHONPATH=$PWD python3 -m pytest scripts/test_startup_audit_actions.py -q --tb=short -p no:cacheprovider
PYTHONPATH=$PWD python3 -m pytest scripts/test_coding_startup_validation.py -q --tb=short -p no:cacheprovider
```

This standalone script selection runs no daemon or provider. Indexed synthetic
history with 500,000 repeated ordinary actions must validate within the shipping
progress handler's default SQL allowance. Mixed-case Coding actions and reserved
completion/config metadata still refuse with caller transaction and rows intact.
Nested, duplicate, escaped and malformed reserved members retain refusal, while
prose mentions remain ordinary.
Real-history startup, responsiveness and crash recovery are measured separately
through the private runtime-copy harness.

The startup-validation cases use synthetic SQLite databases and the real org
loader without listeners/providers. They distinguish deadline progress interrupts
from SQL exhaustion and unattributed interrupts, retain refusal for new workflow
starts and queue admission while pending, and observe full validation, invalid-data
holds and exhausted-budget audit rows. D1 and D2 isolate the loader's first
locked decision. Each lets the five-second deadline expire during a real tasks
scan (type and size predicate or candidate cursor) and checks interrupt identity,
rollback, fresh structural comparison and pending status without a certificate.
The separate 60-second background read uses its own read-only connection.
Ordinary reader budgets remain unchanged.

## Focused attachment readers (THR-413 P1)

```bash
uv run --frozen python scripts/verify_attachment_downloads.py
uv run --frozen python scripts/verify_attachment_downloads.py --p1-live
```

The existing standalone attachment venue covers filename formatting and private
GET/HEAD/Range/If-Range and bearer denials. `--p1-live` additionally creates a
fresh synthetic org/home and ephemeral loopback port under task `TMPDIR`, seeds
ordinary private metadata through `insert_thread_scoped_attachment` while no
listener is running, and exclusively writes 0600 regular single-link fixtures
in 0700 attachment directories. Sizes are 1 byte, 10 MiB, 100 MB and exactly
1,000,000,000 actually written bytes; a separate bounded full read records each
SHA-256. No sparse-file or successful-large-upload claim follows.

It serves the real app/auth/routes/database through Uvicorn with lifespan off,
using only the synthetic bearer/participants/invocations. No provider, queue,
live registry or live daemon is started. Actual HTTP bytes are hashed without a
file-sized client buffer; late seeks, shared pins, authority refusals, source
replacement, stalled/disconnected/revoked readers, fifth-request admission,
64 KiB reads/ASGI frames, transport queues and 100 ms Linux RSS/PSS samples are
observed. Checksum preparation is separate from cached range-delivery reads.
The range fixture observes real checksum update/finalization thread affinity
and cancellation ownership across preparation reads, pending opens, verification
(including the watch timer), cache lookup/publication, seek and delivery reads.
AnyIO cancellation, direct asyncio task cancellation and a second cancellation
while handling the first preserve worker-before-close ordering, exactly one
close and exactly four returned slots. A thread-safe lease claims inside each
worker and retires the descriptor/slot only after the request and all workers
end; request-task completion also covers an abandoned response handoff. Queued
work cancelled before it starts cannot retain a claim. No draining await is
needed during cancellation cleanup.
The HTTP fixture records uncached GET and cached HEAD first-response times,
and requires a small thread-detail request to finish while the uncached 1 GB
checksum is still in progress.
The finite driver stops its own listener and removes its materialized fixtures
in `finally`/temporary-directory cleanup. It is outside retired Python/Web
suites, skipped general integration and Product E2E. It does not certify upload,
send, browser/native playback, remote transport or the later mixed-load budget.
Use the durable jobs boundary if the selected verification may exceed a minute.

## Focused OpenCode v2 transport

```bash
uv run --frozen pytest scripts/test_opencode_v2.py -v --tb=short
```

Uses the existing standalone script venue: deterministic executable transport
observations and the existing synthetic-org thread fixture, without daemon
lifespan/listeners or real providers. Covers adapter/fallback fresh/resume argv,
large Unicode stdin, actual cwd/PWD/env, v2 usage/session extraction and persisted
eviction invalidation before one full-context retry, including near-match errors.
The deterministic child also checks v2 typed/status-429 results through
`OpencodeExecutor.run`, bounded backoff, quota/auth/no-route exclusions and
successful-result non-replay with the shipping throttle guard.
This adds no required check, E2E trigger or integration run. The independently
pinned OpenCode oracle in `scripts/verify_reasoning_effort.py` uses the same v2 flags.
Real-provider evidence remains separate in TASK-19821 output.


## Focused read-only system-temp visibility (THR-307 seq430)

With the existing locked Python environment and task-owned `TMPDIR`, run:

```bash
python3 scripts/verify_disk_sweeper.py --cases 65 66
```

This extends the existing disposable sweeper driver, outside retired Python
units and skipped general integration. The root is injected below freshly
created task scratch; no system `/tmp` fixture is created or modified. C65
observes real public sweep JSON, task-name attribution, bounded top sizes,
symlink/FIFO handling and unchanged entries/content/modes/mtimes/ctimes. C66
observes capped size walking, exhausted time, unavailable roots/reads and an
unchanged successful sweep outcome. No daemon, provider, scheduled sweep or
new CI trigger is run. Existing active-task/root/job keepers remain unchanged.

## Focused custom task attributes (THR-390 PR1/PR2/PR3/PR4)

```bash
uv run --frozen python -B -m unittest scripts.test_task_attributes -v
uv run --frozen pytest scripts/test_task_attributes.py::ThreadAttributeTests -q --tb=short
```

Runs accepted C01–C18 pure-validation and real disposable SQLite cases, including
upgrade/rerun, retained audit scopes, native scalar roundtrips, transaction-boundary
races, caller-owned admission, fault rollback and immutable history. Uses no
lifespan, listener, provider or live org. Outside retired Python units and the
skipped general integration suite; adds no CI trigger or required check.

PR2 also exercises P01–P28 at the shipping FastAPI/ASGI boundary with the
existing synthetic-org fixture: current owner/manager/Founder authority, tenant
isolation, strict transport, revision/archive/freeze conflicts, atomic audit
fault rollback, provenance, coherent two-connection reads and full history.
PR3 extends that same venue with shared-adapter caller ownership, real plain
creation, second-connection/reopen no-residue assertions, pre-INSERT semantic
refusals, attachment joint commits, SQL fault rollback, writer races and shipping
CLI parser/HTTP-bridge cases. H01–H03/R01–R12/C01–C08 map to the accepted PR3
design; A01/A03 observe the served create schema and existing route inventory.
C09 separately uses a task-owned disposable runtime job and real CLI processes,
with isolated daemon home and ephemeral loopback port; retain its transcript,
exact source identity, port/process custody and teardown receipt.
PR4 extends the same command with real manager decision consumption, delegate/
attachment and whole-fanout admission, carrier empty-first maps, saved-leg current
revalidation, original actor, raw material preservation, durable refusal context,
transaction faults and outer sibling barrier cases. The accepted design's case
25 is a separate independent disposable CLI/API transcript; in-process or static
checks do not substitute for it. No new lane or trigger is added.
No daemon lifespan, provider or live state in the focused in-process cases.
T01–T07 extend that same standalone attribute venue for thread dispatch native
scalar admission, empty-org/container/semantic refusals before allocation,
agent provenance, ordinary/follow-up transaction rollback and replay; task
attribute thread-proof identity, unchanged roster authority, Founder attribution,
wrong/consumed proof denials, and real CLI parser/ASGI transport forwarding.
The targeted pytest selection above imports no retired tests and starts no
listener or provider. Existing plain/delegate/fanout/then cases stay in this venue.
OpenAPI generation remains
`uv run --frozen python scripts/generate_openapi_snapshot.py --write`, followed
by the same command with `--check`; full body/response models are checked in
the focused cases because the snapshot pins only params/statuses. Native Swift
surface checks require the documented Mac venue; no access policy is changed.


### PR10 generated keys and definition editor

The same standalone attributes command also runs K01–K19: keyless HTTP/store
creation, Unicode folding, capped historical collision search/exhaustion,
explicit-key compatibility, native SQLite writer races/rollback, unchanged
rename/freeze contracts, served full schemas and CLI discovery/history/help.
Existing C03/C09/P13/P14 remain the historical-key/freeze keepers.

Focused owner/native checks (Node 24, no new CI gate):

```bash
node --experimental-transform-types --test web/scripts/owner-registry.test.mjs web/scripts/native-owners.test.mjs
```

The existing W4a built-SPA/synthetic-API harness has a Settings editor slice:

```bash
cd web
npm run build:local -- --outDir "$TMPDIR/dist-local"
node scripts/w4a-browser-evidence.mjs --slice task-attr-definitions --dist "$TMPDIR/dist-local" --out /absolute/task-output/browser --head SOURCE_SHA --tad-case W01
```

Select W01, W02, W03, W04, W05, W06 or W07 (comma-separated); omit `--tad-case`
for all. A focused observation can add `--tad-context en-1440-web` (or another
locale-width-web/desktop combination) and `--tad-outcome unknownCommit` (or
another named unknown scenario). Each selected group renders en/zh-CN, 390×844/1440×900 and both the
web route and shared desktop Settings presentation. W01/W02 record keyless
POST/read-only-key PATCH request ledgers; W03 records field/refusal drafts;
W04/W07 use unreadable own replies, committed POSTs followed by ordinary JSON
502 `incomplete_body` (`unknown502` in the editor, `unknown502Gate` in the shared
hold panel), other-tab-only rows with our POST having no effect, delayed commits and failed
list checks, then dialog/shared-gate acknowledgement without attribution or
resend. W05 preserves nodes/focus/selection/draft across locale switches. W06
captures create geometry; other groups capture their affected states too.
The desktop HTTP fixture uses the existing presentation-only bridge facade;
actual native receipt/admission and close/Quit summaries are exercised by the
focused Node venue, not an installed app. W08 mock-provider browser behavior
has no Settings prototype route in the ordinary bundle; record it NOT RUN
unless an existing supported rendering venue is available. Do not add a
production test seam to obtain it. Long checks use durable jobs. No Product
E2E, retired units, integration, required-check or dependency change follows.


## Focused thread guest seats (THR-362 slices 1–3)

Participant-removal route regressions use the same synthetic ASGI/SQLite
fixture: `uv run --frozen pytest scripts/test_thread_participant_removal.py -v --tb=short`.
They cover active, terminated, missing-definition and missing-workspace members,
including delivery/invocation cleanup, system/audit/event payloads and pair
isolation, plus unknown (404) and known (409) nonparticipants without effects.
The same selection drives the real CLI parser and command through the existing
ASGI transport bridge: terminated permanent ID/current-name removal, clear
unknown-address refusal before mutation, and nonzero daemon-error handling.
This standalone selection starts no lifespan, listener, provider or live org;
it does not collect the retired Python suite or skipped integration suite.

```bash
uv run --frozen python -B -m unittest scripts.test_thread_guests -v
```

Uses the existing synthetic-org ASGI/SQLite venue without lifespan, listeners,
providers or live orgs. Covers actual database-open upgrade/rerun with retained
tables/data, the per-org counter, non-roster guest wake routing, seat routes and
credential projections, expiry/lapse/archive endings, CLI/transcript labels,
and bearer/human/loopback and remote default-deny boundaries. This is outside
the retired Python suite and skipped integration suite; it adds no CI check.
Slice-2 tests bind C01–C17 to actual MCP admission/redemption/read/post/wait,
private-state reconstruction, owned setup/CLI and full/resumed/delta prompt
boundaries. Waits exercise actual 1s timeout and bounded arrival/revoke, with
observed pending ownership before the trigger; all state/config is synthetic.
Slice-3 F01–F05 exercise the actual MCP/SQLite/filesystem boundary: private local
folders, direct regular no-follow upload, atomic own/unattached post checks and
audit, message-scoped fetch, shared-artifact availability, both byte/count
allowances, oldest incoming eviction, and revoke/expiry/archive cleanup preserving
posted bytes and other seats. This is maker verification, not a real desktop app
file-use result or independent QA.

## Focused job receipt diagnostics

```bash
uv run --frozen python -B -m unittest scripts.test_job_receipts -v
```

These checks reuse the existing synthetic-org ASGI/SQLite fixture without
lifespan, listeners, providers or job launches. They exercise completed-job
receipt authentication, rejected bindings, both JSON CLI commands and retained
human reads. They stay outside the retired Python unit suite and skipped
general integration suite, and add no CI trigger or required check.

## Focused supersede dispatcher provenance (GH-1852)

`uv run --frozen pytest scripts/test_thread_supersede_dispatcher.py -v --tb=short`
uses the existing synthetic-org ASGI/SQLite fixture without lifespan, listener,
provider or live org. It checks resolve-escalation successor dispatcher rows,
escalation/terminal SYSTEM messages and queued dispatcher invocations, chained
supersession/replay, Founder inheritance/unresolved behavior, transaction
rollback and historical-task silence during queue attachment/new events. It is
outside retired Python units and skipped general integration, and adds no CI
trigger or required check.

The same dispatcher file covers ordinary Founder Continue (THR-461 C01–C08),
including competing writers, equal-row episodes, hold and turn fences,
rollback, publication and startup rediscovery. For a short selection use
explicit nodes, for example
`uv run --frozen pytest scripts/test_thread_supersede_dispatcher.py::test_continue_c08_rollback -v --tb=short`.
Use a durable job for the full file when it may exceed a minute.

## Installed Draft history (THR-436)

Run the focused selections serially in the private schema venue. Both Python
versions use the same project environment.

```bash
for py in 3.12 3.14; do
  for case in fresh upgrade sweep views replay pins links legacy cutover settings writers mixed; do
    WORKFLOW_SCHEMA_PYTHON=$py bash scripts/test-workflow-schema-load.sh --pin-history=$case || exit 1
  done
done
```

`fresh` exercises the two Coding releases and mixed admission with an org
workflow. Historical cases assert the withdrawn package is absent and trap
template opens and live selection during reads. `sweep` exercises private
startup, rediscovery and settlement with synthetic host receipts, without
a live daemon restart or provider.

`scripts/fixtures/workflow-cutover.json.xz` adds synthetic SQLite snapshots
from `4765757aff0c389fb4bb13313bcedc0af538e62a`, the last three-pin writer,
with its original Start@2 context and CLI decision. `cutover` repeats load
and recovery for unsaved, Disabled, Allowed and mixed orgs, checks the
one-second status reader, lists, direct reads, empty discovery and both CLI
directions. `settings` checks 409 `sequential_definition_conflict` before
and inside the writer. `writers` checks 409 `sequential_release_unavailable`,
including positions 1, 4 and 8, a prior unadmitted result and preselected
pins. `mixed` checks that retry before outer closure refuses without writes
and succeeds after settlement. It also exercises whole-batch rejection with
a delivered notification and both original completion orders. The withdrawn
`--draft-review` flag exits before dispatch, including with a case name.

`scripts/fixtures/workflow-pin-history.json.xz` contains compressed JSON with
SQLite backups, original commands, responses and receipts from synthetic orgs.
The writer revision is `6ebe3d088c29066ecd23844009480717c66e036c`. Reproduction
requires that writer and the historical capture harness from PR #2163.
Only there, set `WORKFLOW_PIN_CAPTURE` to a new absolute scratch path and run
`WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --pin-history=capture`.
Current code refuses capture because it cannot admit that graph.
The nine checkpoints include both sides of source release and both sides of
the first visit callback. IDs and timestamps vary across captures. Reader
runs verify the checked-in digest and restore disposable copies. For backups
with the original empty authoring tables, the fixture verifies their schema
digest, old-layout refusal and zero rows before recreating only the authoring
objects from current DDL. Frozen backups and original row comparisons stay intact.

## Sequential workflow cases

Use the existing private schema-shell venue:

```bash
WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --sequential=all
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --sequential=all
# One finite case, same venue:
WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --sequential=returned_findings
# Run each Usage case separately on both interpreters.
(
  usage_failed=0
  for py in 3.12 3.14; do
    for name in successor ordinary_return ordinary_usage ordinary_volume ordinary_validation ordinary_pages ordinary_collisions ordinary_failures ordinary_contention ordinary_mail ordinary_scale; do
      usage_rc=0
      WORKFLOW_SCHEMA_PYTHON="$py" bash scripts/test-workflow-schema-load.sh --sequential="$name" || usage_rc=$?
      printf 'WORKFLOW_SCHEMA_PYTHON=%s bash scripts/test-workflow-schema-load.sh --sequential=%s # exit %d\n' \
        "$py" "$name" "$usage_rc"
      if (( usage_rc != 0 )); then
        usage_failed=1
      fi
    done
  done
  (( usage_failed == 0 ))
)
```

Use `--sequential=<name>` for any of the 51 selections below. The `all`
selection runs them in declaration order and emits one result per name.
The old suite name and case IDs are retired without aliases.

Fresh shared cases use Coding v3 and a separate Founder-saved org workflow
on layouts with authoring. Classic layouts use Coding for the width checks.
The private engine cases restore the queued Draft run from pin history and
a second SQLite backup with a one-revision limit. They continue admitted
work without composing a new document graph. Positive shipped-preset checks
still use the real `generic_start_catalog()`, qualified registrar and Founder
Save/Allow APIs. No
SQL-seeded new definitions/Allowed defaults substitute for those owners.
Test-side native closure receipts are synthetic; actual task invocation,
ASGI completion intake, INTEGER results, consumption and stored transitions are
observed. No provider is launched. Unknown/malformed outcomes are distinct:
undeclared `REVISE` lands then holds; malformed generic callbacks refuse
categorical HTTP422 `workflow_sequential_callback_invalid` with no committed
result or output. `callback_bounds` observes that transport boundary (U1 hardening).
The completion API allocates its own INTEGER result ID and ignores a supplied
extra `result_id`. `callback_bounds` checks the allocated identity, then uses the actual
accepted envelope and pre-acceptance state to check wrong output-result and
stale-selection rejection at the reducer boundary, with zero persisted changes.

| Cases | Observable boundary / retained keeper |
| --- | --- |
| package, registration, conflicts | Coding resources and immutable historical pin, LF/size/SHA256/ABI/data contract, real qualified registration and zero-write repetition, corruption/conflict refusal. Source imports alone do not verify installed distributions. |
| discovery, eligibility | Full and exact-selected v2 catalog, registration/unsaved/Disabled/Allowed/required-candidate matrix, composer and fresh callback refusal, advisory compose-then-Disable. |
| audience | Coding source audience refusals and `--start2=audience` (thread/wake/dream/recovery/foreign/native ownership). |
| setup, invalid_settings | Founder Coding setup, first Save Disabled, explicit admission, operation recovery and role/pin/bounds/CAS negatives. |
| compose, assignments, admission, batch | Actual CLI compose@2, role/step overrides, authentic thread-origin native admission, mixed identities, second-member rollback and D33 atomic admission at widths four and eight on both layouts. |
| addressed_output, returned_findings, exhaustion | Addressed immutable document and private recipient, canonical review approval, attributed REQUEST_CHANGES/history/invalidation, authored two-return exhaustion and lower revision1 exhaustion before attempt3. Source later done owns parent release. |
| callback_bounds | Actual callback parser/actor/SID negatives, native INTEGER result identity and reducer output-result/stale-selection negatives, exact1MiB document/48KiB JSON acceptance through settlement/progression, +1-byte refusal and undeclared REVISE hold. |
| controls, mixed_return, replay | BLOCK/timeout holds, genuine initiator controls and final return, Coding QA REVISE coexistence, both completion orders and ordinary chain/fanout barriers, later wait-set reuse, original replay after Save/Disable and private reopen. |
| ledgers | Actual mixed resource/selection ledgers under unchanged caps and SQL/row/work/byte/deadline refusal, no DDL/version changes. Retain `--fresh-catalog=registration`, `--bootstrap-startup`, and `--start2=native_bounds` for startup/populated qualification. |
| retired_routes | Fourteen retired document routes return 404, six removed CLI verbs fail parsing and retained history reads without writes. |
| hashes | C22 pins Coding v2/v3 resources and both ABI @1 example hashes. `package` checks historical bytes. Raw base/head comparisons below are separate and mandatory. |
| prompts, settings_isolation, setup_list, setup_procedure | Actual manager/worker and node briefs; two real identities' generations/CAS/global operation keys and admitted pins; unchanged Coding Setup list/export; exact documented Founder API sequence. |
| launch | Real TaskQueue → Dispatcher → run_step → SequentialDispatcher → _run_agent → node_instruction → launch COMMIT → subprocess boundary. Only the provider `_run_command` is stubbed; the real scratch preparation and launch COMMIT must succeed. Set absolute `WORKFLOW_QUEUED_DB` to export the actual refused DB on first invocation, then restore it into a fresh private runtime on a later invocation; no live DB is used. |
| render | Exact queued/null rendering, nine invalid state/identity tuples, and the existing bound-rendering keeper. No stored binding is fabricated for pre-bind rendering. |
| scratch | Generated counter carrier, first-task and second-visit IDs plus all four retained sequential ID forms pass real scratch preparation/manifest validation, canonical coverage and report discovery; malformed kind/digest/path components remain refused. No cleanup is performed. |
| rediscovery | Coding v3 first-node real queue → prompt → scratch → launch COMMIT, plus an already-admitted queued/null DB restored into a fresh private runtime and rediscovered by `discover_pause_work` without Save/Allow. Both subprocess boundaries assert running/executing run, running visit/exact SID, in_progress native task/exact SID and rendered brief. Absolute `WORKFLOW_CODING_QUEUED_DB` exports/replays the actual pre-fix refused Coding DB, like the historical Draft export. |
| ordinary_return | Trace intact delivery and both loss cuts (drop after dequeue and failed dependency read) through periodic and single-boot recovery. Verify the committed claim and executor input before the callback, then distinguish done with retained cleanup uncertainty from escalation with positive release. Keep ordinary worker Usage and reopen controls. |
| ordinary_volume | Check transactional backfill, native projection, raw invalidation, replacement and stale promotion. Compare indexed seeks and the physical oracle. Retain 7,417 and 8,593 stages with 65,536 bytes of child output through original delivery, dropped periodic and single-boot repair and idle reopen. Retain another 400 distinct 918-byte stages, a 64 KiB child summary and both together through the real claim. Check adjacent row exhaustion separately. Compare strict ordinary omission with the native reader at the last of 6,869 stage audits, including conflicting identities, malformed input, dispatch drift and budget exhaustion. Keep the volume through real admission for original delivery and periodic recovery. Run separately on both Python versions with and without `--pr2-classic`. |
| ordinary_validation | Interrupt the startup SQL deadline, then finish background validation before wiring or after Pause discovery. Check that invalid or exhausted validation cannot publish the return. |
| ordinary_pages | Isolate the periodic source and Pause publishers after each loss. Check tail recovery beyond 32 source keys and 32 Pause controls, including single boot. |
| ordinary_collisions | Reverse the winners of competing manager deliveries before and after dequeue. Check stale work across Resume and a second delegation to the same worker. Commit a projected hit, dirty replacement or malformed payload after preparation. Verify writer refusal, rollback, near misses and reversed commit order. |
| ordinary_scale | At 0, 4, 12 and 61 unrelated settled sources, keep the target first. Compare the ordinary control, intact escalation, and both losses through periodic and single-boot recovery. Keep each layout and runtime separate. The scale groups record statements, plans, materialized rows and text/blob bytes, native ledger charges and outer lock wait/hold for the dependency reads. For envelope and coding scan labels, match the statement fingerprint to the SQL and check the work behind the plan. The time groups omit those observers. Measure through the writer’s post-commit callback and identify the fixture gate before dequeue. A missed claim has no latency sample. |
| ordinary_mail | Trace the membership query in the snapshot that distinguishes ordinary work from notifications and the drained control wake. Delay both kinds of old return across a new two-member Start. Check stale refusal, rollback of a nonempty delivery before commit, mail arriving after snapshot, explicit spending and the drained wake. |
| ordinary_contention | Complete eight admission captures before dequeue or overlap the last snapshot with the first eligibility read, prepared child read or final writer. Check roster order and nesting, a real timeout, concurrent writer and other-org progress, bounded diagnostic volume, changed manager bytes at admission and healthy rediscovery. |
| ordinary_failures | Exercise a nested fanout manager, consumed recovery and three pre-admission child refusals through the original, lost periodic and lost single-boot paths. Check refusal accounting before and after manager preparation, including loser predicates, lock order and retained uncertainty. Compare the next manager prompt with every direct child after a blocked callback or an executor failure without a result. Check intact delivery, a periodic sweep and one fresh boot. Exercise missing, invalid and over-depth retry links, the pending preview and fresh stored delivery, linked success, the 20-root boundary, changed ancestry at admission and the revision cap. Check a legacy summary-only delegate, a tagged spending delegate and an identical later delegation. Fail the initial attribute audit, verify rollback and refuse ambiguous children or damaged receipts at selection and admission. Check supersession, competing jobs, completion recovery, missing control, delayed first activity and tied or reversed worker clocks. Distinguish 256 active siblings, overflow at 257 and 262 settled siblings at eligibility and admission. Check tied ordering, retained joins, the child query plan, malformed and oversized rows, interruption and subsequent read health. At the spending delegate’s return, withhold or alter the writer’s preparation and move reservation. Verify the exact refusal without writes, then restore the initial attempt for one claim, applied decision and reopen. Cancel a sweep during a reserved put and check attachment ownership through native retirement. Delay each producer before journal close and before move release. |
| ordinary_usage | Separate ordinary phases for thread dispatch, missing-callback recovery, Pause, consumer-only adoption and a false launch indication. |
| successor | Historical Draft and fresh Coding successors through the real queue path after an actual ASGI completion callback and the first invocation's original terminal/outer settlement. Uses the existing real POSIX process-group backend and OS-selected process census around a harmless private sleep subprocess; only provider `_run_command` is stubbed. Checks both completed visits and the retained engine-1 author, plus per-invocation task Usage on waits, replay, holds, cancellation, teardown and storage faults. This private Linux lifecycle fixture is not Mac platform acceptance. |
| stale_queue | Genuine initiator cancellation persists finished/cancelled before consuming the stale item for the formerly queued visit. Queue admission/publication and real stale-item consumption refuse it, with no subprocess, SID binding or persisted work/visit/task changes. This tests terminal cancellation rather than only cancelling progress. |
| launch_refusals | Historical Draft and fresh Coding through the real queue with five delivery/discovery cycles, zero preparation calls/journal entries, exactly three instruction refusals, Held and only the recorded initiator inbox/wake. The `launch`, `rediscovery` and `successor` cases check successful launch and outer settlement. |
| never_launched | Human-only never-launched cancellation for historical Draft and fresh Coding with exact durable refusal codes, rollback, replay/readback and 256 retained unknown entries; unchanged automatic tail and stale-launch refusal. |
| close_scope | Human close and replay check selected and sibling damage, unrelated history and native executor evidence under each scope. |
| parser_budget | Parse the actual ASGI-admitted native SQLite decision after 16384 sequential traversal units on the original ledger; still refuse before a new operation at its existing 65536 ceiling. Coding also admits after 16384 units, then refuses at its finite 32768 ceiling with the same causal code and original ledger. Pure reads leave the full persisted/accounting/queue inventory unchanged. `mixed_return` remains the end-to-end coexistence keeper, unchanged in order and assertions. |
| final_policy | Real Coding Final binding and prompt, explicit assessment refusal, omission accepted and ordinary source policy retained. |
| allocation | Ordinary task counter allocation across two workflow members, successor and replay. |
| allocation_race | A concurrent ordinary SQLite writer allocates only after the workflow transaction. |
| retained_ids | Old hash, carrier, first-task and visit IDs stay linked through full and scoped history. |
| numbering | Atomic run numbers, replay, rollback, legacy rows, views, briefs, CLI and wake labels. |

In `ordinary_failures`, check allocation audit order and attachment links
on fanout and chain advances. Compare inherited, cleared and edited retry
settings against the failed predecessor. Match both retry projections
and their size checks to the population before allocation. Keep prior
failures and their retiring edges, challenge inherited settings at
both refusal writers and deny rediscovery after an original failure.
Observe original manager input
for native failures, manager children and passive carriers. Require the
same early take through the last producer's retirement, including both
sibling orders and the last available executor slot. Check the legacy
binding range through terminal misses and exhaustion on both views.

Use the same keeper for manager escalation, refused supersede and
first- or second-turn failure without POST in both closing orders.
Compare the prompt against the actual history, including default 80
and the earlier delegation's 63. Cancel a pending first or advanced
leg directly and inside a carrier. Separate attachment validation
failure from a denied insert and rollback. Archive a future attribute
before the first or later advance in both shapes. Check the older
identical delegate at step four and reject an unresolved twin.
Include prior unstarted cancellation, joined pipeline and exhausted
worker retry. Check a repeated plain delivery and the separate one-leg
chain with an empty or supplied expectation. Compare valid legacy JSON
with parser fallback in both closing orders. Retire pending capacity
refusals before cancellation and challenge both live registrations.
Keep the parent's count and first cause independent.

Carry cancelled and exhausted fanout members through the actual join
at step four and a sole stop or matching plain child at step five.
Damage or retain only the exhausted sibling in a mixed batch. Compare
the saved and displayed join in both closing orders, including zero,
the previous delegation's 63 and the absent result's 80. Reverse release
and subscription when the manager closes last. Check the subsequent
stop and direct feedback without another join.

In `ordinary_failures`, check a child manager's bound 63 followed by a
system zero, then either a new failed turn without a POST or cancellation
before the retry. Compare the saved and rendered [80, 0] join and the
direct children at both manager inputs. Require one join and clear,
the original step-five claim and an idle reopen. Interleave a plain
rejection between two marked corrections and challenge each marker,
cost and timestamp separately. Include late direct feedback after a
rolled-back advance. Move only the feedback audit before its delegate
and verify that terminal proof still succeeds while pairing fails at
selection, before preparation and inside the claim writer. Exercise
both the tagged put and the untagged take. Change old producer custody
separately at the refusal writers and preserve any committed debit.

In the same table, exercise a self-link, a changing external target,
the already-failed control and the first of two invalid fanout links.
Check both aliases of one renamed definition against a single version
cut and prove two independent rollbacks and clears. Run single waits
with immediate and terminal notification and two disjoint waits. Change
only the first outcome on both return paths at selection, preparation
and claim. Observe the uncommitted park, rollback, duplicate hint and
matching resume ID in the committed launch journal. A stale parent
producer prevents entry to the DB claim. In the separate `job-loss`
phase, one listed job changes inside the writer and the claim rolls back.
Check the full parked task at selection and on both sides of the losing
claim, accounting for the two timestamps from each observed queue heartbeat.

In both the tagged return and the sole stop, let the next delegation
allocate a missing retry target. Compare a still missing target and an
already allocated passive carrier. Save an external result before exit 7.
Keep the original terminal notice from A in flight until B parks, let
it claim B alone and dispatch B's own notice before the next POST.
Complete a plain delegation between two rollback clears. At selection,
before preparation and inside the claim, independently substitute the
wrong reason, a foreign result session, an unlisted terminal job or
a different middle brief. Check the exact refusal and retained charges.
Withhold the middle worker and the first trigger separately.

Extend those same `ordinary_failures` histories on both return paths.
In `retry-repeat`, the fourth turn's worker always returns on its original
tag. The fifth turn delegates again and only its child varies. Check the
sixth turn against `retry-repeat-missing` and `retry-repeat-carrier`.
In `retry-proposal`, match the external delegation POST to its saved row
and verify zero application after exit 7. In `middle-wait`, check the
worker's park, job, atomic resume, input, completion and single parent
wake between the two clears. Require the fifth turn in both cases.
Check the saved and rendered confidence pair `[80, 0]` and one join.
At each of the three cuts above, change only the earlier worker report,
external result session or worker resume outcome. Verify refusal before
any new launch, retained charges and exact restoration.

Use the same two final paths for these optional callback fields.

* `retry-chain` and `retry-chain-missing` cover the future worker ID
  and continued absence. Require a matched one-leg clear and original
  untagged 4→5 before a distinct worker returns for 5→6.
* `retry-proposal-pass` saves PASS on the same self-delegation. Verify
  exit 7 before consumption and no child, recovery or application.
* `middle-wait-block`, `middle-expect` and `middle-expect-block` isolate
  BLOCK on the wait, the one-leg expectation and both together. The
  pointer survives park and resume. Only the fresh completion can clear
  it. Require exactly the two surrounding rollback feedback pairs.

Require one live claim before each manager POST, applied decisions
through done and an idle reopen. At each cut change just the earlier
worker's completion audit verdict, the saved proposal's session or the
BLOCK wait's audit verdict. Check the specific veto and all prior
effects. Keep the original tagged and verdict-free controls.

Extend both paths through the original next turn in these histories.

* `retry-tail` and `retry-tail-missing` clear on a mismatch despite the
  plan. Compare `retry-cancel` before launch and `retry-advance` through
  the linked successor. Require 4→5 and 5→6. In `retry-reject` and
  `retry-advance-reject`, step five writes feedback with no child.
  Check the pending 5→6 input and original 6→7 return. The combined
  case allocates two, zero and one children and has 18 or 19 results.
* Between two retry rejections compare `middle-tail` without a wait,
  `middle-opposite` and `middle-no-tail` with opposite wait verdicts,
  `middle-advance` and `middle-cancel`. In `middle-rollback` retain
  the two distinct attribute rollbacks around the wait and mismatch.
* `retry-legacy` and `retry-legacy-key` store PASS with a NULL decision
  column. `retry-precedence` stores a structured delegate over a
  conflicting summary. Require exit 7 without application and 4→5.
* At selection, before preparation and inside claim, isolate a changed
  terminal verdict, advance origin, cancellation rationale, system
  confidence, foreign session or duplicate JSON key. Keep earlier
  charges and the saved join intact. Require no new claim or launch.

Keep both original paths for the following retained outcomes in
`ordinary_failures`. Check the first join and rendered [80, 0], each
subsequent claim before POST, applied done, release and idle reopen.

* `w-refused`, `w-consumed` and `w-preclaim` require a tagged 4→5
  followed by a different worker and 5→6. Check three retired refusals,
  one recovery result with two reports, or an original session ending
  before a recovery claim. Displace only the last refusal, retain its
  producer or promise separately, change settlement or change the
  started count.
* `w-attachment` commits missing-reference feedback on turn five,
  publishes pending 5→6 and returns through 6→7. `w-prefix` shifts
  the join to 4→5, with marked corrections on turns three and six and
  plain feedback on five. Require 7→8. After dispatch, independently
  cross the first accepted session or repeat opportunity one. Check
  each fault at selection, before staging and inside the fresh claim.

* Compare `w-distinct` with `w-fail` and `w-block` on the same plan.
  Separate a mismatch, a silent exit and a blocked report without jobs.
  Check 4→5 then 5→6. In `y-fail` and `y-wait-fail`, the failed leg
  belongs to the inner manager. Only the latter has a preceding wait.
* In `w-archive` keep the trigger and the failed advance together.
  In `w-initial` and `w-fanreject`, check the unallocated field or
  first invalid child and the real pending 5→6.
* `y-joined` has one join on each manager, a passive inner slot and
  a final 4→5. `w-joined` and `w-parallel` have two joins on the
  source and end at 6→7. Check the actual ordering even when totals
  agree. Verify admission for the earlier rejected and parallel
  proposals separately from their normalized reports.
* In `w-wait` observe the actual park and publisher on a pre-existing
  owned job. The publisher stops before enqueue. Once that worker
  retires, supply its trigger and null cause once at the attached
  consumer. Require a real resume receipt, journal, binding, jobs
  input, stale session refusal and release. Count six source puts
  and takes and seven claims and inputs. Only the intermediate 5→6
  is controlled. Require the original unassisted 6→7. This case
  cannot establish production delivery of the job wake.

Check these additional histories on the same two original paths.

* Compare `peer-wait` with `peer-silent` and `peer-post`. In
  `w-joined-wait` check the later join and the earlier wait verdict.
  Keep the silent exit and its release separate from the display.
* In `w-nested`, `w-direct`, `w-present`, `w-absent` and `y-nested`,
  compare the original lookup with the committed fanout. Check
  both parents' retry reads and the actual carrier membership.
* In `w-park-refused` check the resumed worker fingerprint before
  the first tagged return and again in history. In `w-park-recovered`
  bind the accepted wait and single report to the recovery that
  parked. `w-park-late` exercises only database arbitration with the
  actual worker identity. It establishes no late HTTP delivery.
* In `w-late` and `w-rollback`, observe attachment loss and failed
  insertion at the writer. Check the same closed prefix at the next
  return. Contrast a displaced link in `retry-advance` and the
  attribute feedback in `w-archive`.
* In the silent-worker and retry cases, capture the dispatched synthetic
  provider, handle, session and outcome. Compare historical and current
  writers, mapped reasons, signed, missing and zero status, another
  provider and a later roster change. Keep the first loss distinct
  from a fixture assertion. Check stored copies and the next input.
  Contrast zero POST, one unapplied proposal and a dated rejection.
* For a cancelled plain child, distinguish a pending tag, a held take
  and a refused take followed by settled discovery. For a stopped
  chain or passive leg, follow the same original take across producer
  retirement. For an exhausted recovered park, check the publishing
  work itself. Check the live bound claim before POST, application,
  release and idle reopen. Retained audit uncertainty stays visible.
* In the scope cases, hold the pending read across a coverage change,
  then check actual removal and both registrations. Compare disjoint
  and same-key pins at pending match and release. In the capacity
  cases, lose the receipt after accepted dispatch. Check the completed
  future, retained capacity and a separate healthy retirement.

* Compare `leg-wait`, `leg-empty` and `leg-silent` for the leg and
  carrier reviews. In `peer-stop-wait` and `peer-stop`, check the
  founder's cancellation and actual release before the sibling ends.
* Compare `slot-retry` and `slot-retry-wait` with `slot-complete` and
  `slot-missing`. Require the mismatch without allocation, pending
  correction and later return. Preserve both retry query populations.
* Compare `peer-two` and `direct-two` with `peer-three` and
  `direct-three`. Require the real resume or the winning failure and
  reread. Observe the request and subsequent retirement independently.
* Compare `self-static` and `self-v2` with `self-static-plan`,
  `self-v1-plan` and `self-v2-plan`. Check the binding, worker input,
  admission and report. Observe the legacy insertion rollback and
  the v2 wake before insertion at the live consumer.

At selection, before preparation and in the claim writer, isolate
the terminal disposition, paired cause, slot order, applied child or
resume outcome. Separately contradict just the inner manager's third
marker and add a physical conflict for the parallel result alone.
Exercise the append-only attempt in savepoints and the losing claim
transaction. At selection and before staging, commit a result-keyed
stage from a WAL peer, then restore that row and its projection.
Keep the current decision intact. Require the targeted veto, retained
prior effects and a fresh read after restoration or rollback.

For cross-version checks use the same private child procedure below,
with `--sequential=ordinary_failures` and the phase suffix
`:none:done:direct-terminal:sole-stop+wait-again`. Use the current
keeper and selector in both roots. In each pair, run the first phase
on production from `d8b8b29fbb7dbd9196a7ac240a266a3127e4f957` and
the remaining phases on the candidate. Use a fresh private home for
each group, close each process before starting the next and verify
the source hashes, database identity and committed rows.

* Run `old-join` then `read-join`. Check ordinary eligibility against
  the saved join with the last IDs retained. Substitute the first list,
  then a different serialization of the last list. Require refusal in
  each case and restore the exact bytes between checks. Publish no wake.
* Run `park-b`, `resume-b` and `reopen`. Close the old owner with
  B parked and one job running. On the new attachment, without a
  startup sweep, finish that job and notify once. Require B alone on
  the next input, both wait fields cleared, the original parent return
  and no replay on reopen.

Hold an unrelated queue reservation across selection, revalidation,
preparation, claim and the two refusal writers separately. Exercise the
actual tagged callback and a change to old custody alone before staging.
Check a bound thread worker, another attachment with the same local ID,
live retries, one-sided registration, lost readback and stop after a
clean observation. Record the initial price and reservation separately
from ordinal zero, claim and launch upgrades and shrinking saves.

Exercise whole-map attribute drift on direct and passive advances.
Bracket actual validation and rollback with definition edits. Compare
the ordered exception to the winning clear and require one possible
history for every field. Check configuration and version seeks through
their terminal misses. Preserve post-clear and post-selection edits.
Challenge the stored evidence at selection, preparation, claim and both
refusal writers. Require the original claim before POST, applied result
and idle reopen, or the precise refusal without paid rediscovery.
On a charged escalation, verify that the manager POST precedes the
debit and that startup records the matching refusal stage and receipt
before the recovered child's handoff is denied.

For zero and sparse carrier advances, compare the actual task-index
seek, task boundary and terminal miss against the same-task stream.
Check interrupted final probes, cursor closure and restored outer
metering on both layouts and frozen runtimes. Preserve the separate
cross-task result-stage conflict cases.

In `ordinary_contention`, observe the actual paid put and pending match
separately from release acknowledgement. Race the supported writers
and tracked removal. Check both task and attachment custody on missing
callback return. In `ordinary_validation`, require both charged sources
past page one to reach the manager on one boot in either discovery
order and with late readiness. Allow no later sweep before the claims.

In `ordinary_failures`, distinguish admission from a later first set and
clear, including a same-actor edit. Check live and startup recovery through
the next chain leg, rollback and conditional clear, both fanout orders,
stale owners and pre-claim refusal on the original SID. On a plain
recovered-child boot, let cleanup publish the original after the repair
leaves the queue. Require one manager claim and native retirement of
the late original without another effect. Observe native retirement
independently from queue acknowledgement. Check both unread
mail and drained controls at refusal debit and failure, including held
takes, real Resume, competing pricing and no fourth preparation. An
unread second page takes priority even with a consumption receipt. The
retained-error case checks refused drain and close inside the disposable
child and verifies external resource release after exit.

Exercise both cleanup and validation orders, their race and wiring before
or after validation for recovered then and fanout joins. Check the exact
owned job set, lost settlement, failed drain, displaced owners and the
two unavailable validation outcomes. Interleave dispatcher heartbeats
before advance and before the actual put, including after the final
recovered leg clears. Check stale policy at each writer and displaced
post-commit owners on the bound loop. The `ordinary_usage` resume case
also checks a heartbeat on the legacy path and an idle reopen.

For each completed join without mail, lose the first wake before
submission and check that discovery cannot invent it. Exercise pure
capacity refusal, failed readback and unclosed preparation. Compare the
same charge before and after worker retirement. Restore capacity for
the sweep alone and separately for direct Resume. Observe the actual
untagged pending item, matching generation acknowledgement, fresh
manager claim and applied result. Include the lost failure after debit
three, where no further preparation or price is permitted. Challenge
the current payment with an earlier wait debit and with a report after
the charge. Distinguish the original consumed-child publisher from
discovery during one wired boot, before and after tracked removal.
The recovered final leg and last fanout member can publish or coalesce.
An earlier leg after clear must leave the paid delivery as the only put.
Complete that delivery before the independent idle reopen.
Race two spent workers and, separately, a rival priced before the
third debit. Require a single conditional failure. For an unclosed
preparation that loses to Pause, check the retained journal on reopen.
The retained-error checks include the actual failed worker and an
external lock check after that private child exits.

**Refusal query plans.** In the intact `refused-child` and
`manager-capacity` cases, inspect the actual allowance, debit, readback
and failure queries. Add launch records for other tasks on both sides
of the target key and interleave other actions on the target task.
Compare returned records with the committed history on a second
connection. Use the captured SQL and bindings with `EXPLAIN QUERY PLAN`
and `EXPLAIN` to check the reverse task seek and stop, the action
comparison and the limit on matches. Start with an absent task key for
the worker. Derive the number of task rows visited from the row order
and the program, separately from the index boundary probe. The payload count alone
does not measure the rows examined.

**Cross-version refusal history.** Use the private child procedure below
with `--sequential=ordinary_failures` and the current keeper, child and
selector input for both processes. In a separate private source root
use production from `364e3ae494929de0c9e1ba4eddd913721dab9404` for
`lose:periodic:escalate:saturated-child`. Its actual third failure loses
to Pause and its fourth refusal after Resume produces counts 1, 2, 3, 3.
After close, run `periodic:periodic:escalate:saturated-child`, then
`reopen:periodic:escalate:saturated-child` on current source in that same
home. Independently repeat with `boot` replacing each `periodic` field.
Keep the two production trees off each other's import paths and verify the
printed file digests against each tree. Check both layouts and interpreters.
Require the unchanged file identity and receipt bytes, prefix vetoes with
an identical suffix at both gates, one manager claim before POST, applied
escalation and idle reopen. Periodic delivery must have no earlier startup
publication. The boot arm gets one wired sweep without periodic rescue.

**Cross-version ordinary volume.** The normal `ordinary_volume` selector
starts all three `physical` phases on current source. For an upgrade check,
use the same child from `scripts/workflow_ordinary_return_cases.py::run_cases`
and its private environment. Run these phases as separate processes, in
order, with the same fresh 0700 home and layout for each group.

| Phase argument | Working directory |
| --- | --- |
| `lose:drop:done:physical-old-X` | Verified pre-lookup source with the ordinary return keeper |
| `boot:drop:done:physical-old-X` | Current source |
| `reopen:drop:done:physical-old-X` | Current source |

Use the absolute frozen interpreter for each process. Pass `-c`, the keeper’s
`child` string, the phase argument, the absolute home, optional
`--pr2-classic` and `--sequential=ordinary_volume`. Feed the Python here-document
from `scripts/test-workflow-schema-load.sh` on stdin. Check the child and
here-document match between versions and verify each printed source path.
Keep the old package out of the current interpreter’s search path. The
losing child drains without claiming. Before the first install, boot adds
the conflicting raw row and unrelated rows to that very file. Check the
unchanged backfill and a discovery veto with no put or claim, then a single
step 3 → 4 after removing only the hit. Reopen must stay idle. Record every
exit and remove the private home even on failure.

Repeat with `X` replaced in all three arguments by each other key in
`_physical_seed`’s `bad` table, including the `raw_only` additions. Run each
group with both layouts on 3.12 and 3.14.

Retain the ordinary focused keepers on **both** Python versions:
`--start2=all`, `--setup-admission=all`, `--generic-abi=all`, `--s8a=all`,
`--s8b=legacy_replay`, `--s8b=old_fresh_refused`,
`--s8b=new_transport_refused`, `--s8b=uncertain_final_preserved`.
These do not substitute for the new released graph. No tests are deleted or
weakened; the S8a registration inventory now requires exactly three immutable
rows, preserving the two exact Coding rows.

On the pinned base and implementation head, export `--start2=legacy_bytes`
using absolute `WORKFLOW_START2_GOLDEN_OUTPUT` and `cmp` the raw files. After
Save@1 retirement, use the same test-side offline-writer seed on both source
versions; this seeds retained history, not a public write.
`--setup-admission=legacy_golden` uses the existing immutable engine@1 fixture
and absolute `WORKFLOW_SETUP_GOLDEN_OUTPUT` for historical GET bytes. It also
asserts the retired Save@1 fence. Both cases check the exported file against
its SHA-256 pinned from `8dfe791a` before reporting success. Run each separately
because their aggregates exclude them.
Use absolute `WORKFLOW_DRAFT_SETUP_LIST_OUTPUT` with `--sequential=setup_list`
and `WORKFLOW_SETUP_LIST_OUTPUT` with `--setup-admission=first_save` to compare
the actual v2 list responses byte for byte.
For an older base lacking this observation-only export, apply only the identical
response capture/export statements to its private source snapshot, with no
production changes, before running the same deterministic fixture. Retain both
source SHAs and export hashes. Never infer raw equivalence by reserialization.
`WORKFLOW_SETUP_BROWSER_FIXTURE` continues exporting the real first_save response,
with Coding v2/v3. Compare those members against the base after omitting
only the withdrawn entry. An export alone does not verify the browser.
(Historical: PR 4 of THR-424 added a Draft → Review selector with
`DR-…` reruns and D01–D06. THR-436 PR 3 removed that selector; see the
workflow-setup browser runner notes below for the successor cases.)

Required ordinary delivery remains clean committed-head `bash scripts/local_ci.sh all`,
OpenAPI snapshot `--check`, normal hooks and hosted Source Boundary Lint + Web
Lint (Node24). Long verification/publication uses durable jobs and actual
terminal receipts before proceeding. Retired Python units/Web Vitest and
Product E2E: NOT RUN. General integration: SKIPPED THR-243. Private source
checks prove no installed artifacts, real provider behavior, live configuration,
review quality or pilot acceptance; no live pilot allocation is consumed.


## Focused thread upload foundations (THR-413 P4)

`python3 -B scripts/test_thread_file_uploads.py -v` (or the repository's locked
`uv run --frozen python scripts/test_thread_file_uploads.py -v`) exercises only
synthetic SQLite/keyring fixtures and the real whole-file checker. Eight component
cases cover fixed policy and ignored legacy keys, immutable typed identities/destinations,
closed error envelopes, atomic additive installation/read-only validation, actual
OrgState initialization/fail-closed reopening, split-secret snapshots,
sequential replay/manifest identity, and counted pass-1 limits/allocation bounds.
The 1 GB case scans actual generated bytes but does not create retained staging
or reach Ready. A1 capacity/inventory is checked separately below. The A2 service venue below owns live lifecycle custody and actually written
1 GB acceptance; A3 owns restart/subprocess custody windows. No live daemon or retired suite is involved;
there is no CI trigger or new required check. The empty-roster OrgState fixture
retains its ordinary workflow-authority startup fence; it proves schema hookup,
not a runnable daemon. See the [domain
contract](../agent-guides/contracts/thread-file-uploads.md).

## Focused thread upload service (THR-413 A2)

`uv run --frozen python scripts/test_thread_file_service.py -v` uses disposable
synthetic orgs, standard SQLite attachment tables, encrypted synthetic key stores
and real files. It covers lifecycle/inventory/admission after each step, a
90-case call/state table, snapshot changes, non-leaking owner receipts, live and
body limits, threaded cancel/drain, expiry, replacement/link/reference holds,
caller-side floor contention and short-write/ENOSPC/fsync/COMMIT failures.
`uv run --frozen python scripts/test_thread_file_service.py --qualify` writes an
actual 1,000,000,000-byte Begin-to-Ready file in a subprocess, independently hashes
it and compares peak RSS/PSS with a 1-byte process at 100 ms on Linux. It also
checks actual counted cap+1 refusal and bounded traced allocations. Run that
selection in a durable job. These domain checks do not qualify HTTP/native
buffering, live activation, restart recovery or P5. No new trigger or dependency.

## Focused thread capacity (THR-413 A1)

`uv run --frozen python scripts/test_thread_file_capacity.py -v` uses disposable
org SQLite databases and private file trees. It covers both quota policies,
warning/exact/+1 boundaries, deterministic statvfs/inode limits, eight real threads
across two orgs contending for one remaining reservation, replay/rollback/held
accounting, SIGKILL after a committed reservation, and no-follow persisted-cursor
inventory (historical and staging files, hardlinks, symlinks, replacement,
concurrent writer, 100,001 actual entries and time exhaustion). It also covers
small/large preflight and persisted reservation
with reserved non-org directories, plus missing real-org DB refusal and its
content-free, once-per-minute warning. The statvfs and
clock substitutions are test-side deterministic fault venues; real ledger,
filesystem identity, locks and subprocess death remain production code.
No daemon/listener, retired suite, Product E2E, new trigger or required CI check.
Use a durable job for the whole selection or the 100,001-entry case if it may
exceed a minute. No begin-to-Ready or written 1 GB claim follows.

## Focused Default manager persistence (GH-1828)

`uv run --frozen pytest scripts/test_empty_default.py -v --tb=short`
checks that online Default creation leaves its retained manager equal to a disk
reload and usable by the real naming namespace capture without a restart. It
also drives ensure-default followed by display-name enrollment through the
existing synthetic-org ASGI fixture and SQLite, with workspace bootstrap mocked.
No daemon lifespan, listener, provider or live org runs. This focused script is
outside the retired unit suite and skipped general integration, and adds no CI
trigger or required check.

## Focused founder revisit admission (THR-386)

`uv run --frozen pytest scripts/test_task_revisit.py -v --tb=short`
drives the real HTTP route and SQLite writer through the existing synthetic-org
ASGI fixture. It covers sequential/concurrent duplicate refusal, terminal
successor reopening, transitive pending/running/blocked/escalated successors,
revisiting an escalated successor itself, and flagged-child root selection.
Refusals preserve persisted state and queue publication. No lifespan, listener,
provider or live org runs. This focused script is outside retired Python units
and skipped general integration; it adds no CI trigger or required gate.

## Focused S4a hold/control source

D49 renews `document_history_refusal`, `document_variable_refusal` and every
`document_history_sweep` branch in place. Growth uses staged own history +
still-pending callback/original proofs + hold + cancel. The independent test
arithmetic uses the pinned 1 MiB maximum for the next callback, eight carrier
copies, 77 terminal/52 outer proof copies, fixed scalar/container and native
identity bounds (including an unbound SID); full pending room for the small
fixture identities is 15,637,824 bytes. Exactly two retries fit both the 960 KiB
and 1 MiB prefixes; the next retry refuses `history_allowance_exhausted` with the
full original snapshot unchanged. All final sizes exercise a genuine Held event
whose added charge fits the earlier hold room, then unchanged cancellation and
callback-tamper checks. Mixed prefixes derive their own N from each measured
candidate charge, independently of the guard's answer; the small-document
six-recovery branch retains its original recovery cap. No production constant
changes. `--s4b=read_budget_rollback` retains the raw byte refusal and rollback.
The native callback/proof writers and cancel never invoke the room check.
D50 also renews `document_retry_history` from three 1 MiB retries to N=2:
own(n)=11,936,849+(n-1)*11,564,378, plus the same pending/hold/cancel
terms gives 60,431,339 at N and 71,995,717 at N+1 against 67,108,864.
All original committed-history/counter/no-result assertions remain; retry N+1
refuses exactly `history_allowance_exhausted` with the full snapshot unchanged.



`start_replay_cancel_boundary` uses per-run accounting. The old 265,647
and 265,650 byte sibling tails are historical measurements. After two full
1 MiB documents on the same run, a 584,187-byte tail permits a third retry
at 67,108,861 charged bytes. At 584,188 bytes that retry refuses at 67,108,893.
Cancellation remains available on both sides. The 285,232-byte
upper tail now admits in both Held/cancelled phases under per-run accounting:
443,681 bytes, 32 rows and 1,243 work exactly match the same fixed original
batch with zero sibling payload history. A true zero-sibling start costs
367,907 bytes, 22 rows and 1,093 work; the 75,774-byte difference (historical
SQL-meter difference 5,000) comes from immutable original-batch headers, bounded
by 8 × (19,133 bytes, 65,536 SQL steps) for these fixture inputs. D52 traces the
measured admission read on its normal connection: executed statement count and
normalized statement sequence must match exactly with zero sibling payload and
after one then three outside batches with the same source and distinct results,
real 1 MiB callbacks/original proofs, hold and cancellation. Bytes/rows/work
must stay exactly flat. D53 samples 12 admissions on unchanged data for a
[min,max] SQL-meter band, then five each at one and three outside batches in
the same process and fixture; every admission must succeed, median(three)
must be <= max(band), and median(three) - median(one) <= max(band) - min(band).
The case prints every reading, the band and both medians; cache-disabled
evidence is supplementary diagnostic evidence only. This sampled meter guard
is coarse; exact bytes/rows/work and executed statement count/sequence prove
flat cost. The quantized SQL meter can vary by
state on identical data, so a start near the SQL allowance edge may be admitted
or refused depending on cache state; this predates this goal and is not changed
here. The pending-proof term leaves own + pending + hold + cancel at 37,379,553
bytes, below 67,108,864. Both new and tail runs remain cancellable and complete
history readable; a private own-admission-too-small start still refuses whole
with full schema/row/rowid rollback. Replay assertions remain. No allowance,
meter or reservation constant changes.

`WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --s4a=all`
(also Python 3.14; `--s4a=CASE` selects one named case) exercises the inactive
@2 writers against private org/native rows. It observes Held cursors, no-result
and rejected callbacks, nullable controls, immutable replay, counters and CAS
effects. Named storage-boundary cases exercise Running 4094 to Held 4095,
launched cancel fence 4095 plus positive-closure finish 4096, Held 4095 recovery
refusals and immediate cancel, and refusal of a replacement yielding Running
4095. These use private persisted-cursor boundary fixtures and actual SQL
writers; they do not claim a complete 4094-event native history. A separately
constructed invalid Running history proves the defensive two-slot refusal.
The accepted-result reducer case observes Held/exhausted without successor
allocation at the storage boundary; S4b still owns its persistence/mount.
It starts no provider and performs no live cancellation. Native
containment and mounting remain separate acceptance; source checks do not prove
them. Required keepers and boundary-lint follow the task brief. Full schema/all,
retired units, skipped integration and Product E2E are outside this focused run.

The existing `WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --fresh-catalog=historical`
selection (also Python3.12) covers default G and explicit G/H/I/J initialization,
the exact reviewed initializer bytes, preservation of the constructor's pristine
shared-artifact singleton, and transactional refusal of every non-default field,
alternate/extra IDs and unrelated native task data. It checks both complete
remote markers, UTC timestamps, cutover seeds, re-entry refusal and cursor
release while a borrower retains the original error. It also checks exclusive
creation and the current combined layout against independent references.

## Focused pre-session task scratch cleanup (THR-307 seq388/389)

`uv run --frozen pytest scripts/test_task_scratch_launch.py -v --tb=short`
uses the existing synthetic-org venue and real task admission/refusal writers.
It refuses prelaunch integrity before session start and checks empty-only
compensation, retained pre-existing/nonempty/replaced/symlink roots and ancestors,
cleanup errors and unchanged refusal audits. It also covers returned validation
failure, manifest failure after mkdir, and retained roots/audits after admission.
No provider or serving daemon runs; retired units, general integration and Product
E2E remain excluded.

## Workflow coverage after A4 retirement

P02 disconnects existing-org automatic workflow upgrades. The A4-only bootstrap
regressions and old Coding audit-removal campaign are retired by P50.retire.
Current cancellation, corruption and privacy assertions remain in
[`scripts/test_task_cancel.py`](#focused-founder-cancellation-coverage-596-minimal-wake),
using direct final-v2 storage without A4. The schema shell's
`--sequential-sql-exhaustion` selection retains real VM exhaustion under the
original A/B/C/L meters, unchanged refusal and caller-transaction ownership.
Shared startup/thread release checks remain in `scripts/test_thread_startup_release.py`.
The no-upgrade startup proof remains
`bash scripts/test-daemon-startup-timing.sh --no-upgrade`.

P06 retires the upgrade-only A4-N owners selection together with its idle-history
census. Current native ownership and settlement checks remain with their domain
owners; the retired upgrade behavior is not claimed as coverage elsewhere.
Retained focused scripts stay outside retired Python units, skipped general
integration and scheduled Product E2E.

## Focused repository refresh (THR-381)

THR-395 adds `RepoRefreshTests.test_refused_lease_tail_closes_every_repository_and_pauses`
and `test_refused_tail_retains_unknown_without_positive_closure` in the same
standalone venue. The real Git/preparation/refusal/terminal/Pause paths observe
durable closure and a paused held root, with a test-side lease-release fault.
Possible launch, observed launch, open/missing/unreadable evidence, cleanup with
live processes and running jobs retain unknown. No retired suite or CI lane is added.
The held-before-closure tests (`test_hold_before_closure_defers_lease_error_and_pauses`,
`test_hold_before_closure_missing_proof_stays_unknown` and
`test_hold_before_closure_unknown_cleanup_stays_unknown`) additionally observe
original closure under hold, pending/no-refusal/unchanged-attempt settlement,
fresh-preparation veto, Resume with ordinary refusal accounting, and fail-closed
open-interval/independently-unknown-cleanup tails. Each runs in the venue's
existing fresh-process isolation; product closure and OSError handling are real.

`uv run --frozen pytest --import-mode=importlib scripts/test_repo_refresh.py scripts/test_preparation_startup.py -v --tb=short`
uses standalone synthetic orgs, scratch local Git origins and the owned native
process-group supervisor. It checks the three-call identity, SHA-1/SHA-256 and
slash branches, unusable controls, real refresh call/row budgets, equal-target
early return, final config/branch/HEAD windows and legacy transport changes.
Each native case runs in a fresh process, preserving loaded/source agreement.
It starts no serving daemon or executor and is outside retired units, skipped
general integration and scheduled Product E2E. These Linux observations do not
establish macOS or systemd backend acceptance.

## Focused repository preparation startup settlement (THR-357 Fix 2)

`uv run --frozen python -B -m unittest scripts.test_preparation_startup -v`
uses the existing synthetic-org standalone venue, real task prepare/refresh-worker
receipts and an owned native process-group backend (no service installation).
It exercises prepared-only closure/normal continuation, registered task worktrees,
linked-repository admin locks, proof/repository refusals,
atomic rollback/no same-boot retry, and candidate-local grown-history exhaustion.
The focused `PreparationStartupTests.test_prepared_child_cleanup` case replays
an interrupted Git child through the cleanup store with synthetic native
observations. It checks same-sweep and prior receipts, refusal on conflicting
evidence before retirement, and unchanged database contents after release.
It starts no task executor, serving daemon or retired unit/integration suite.

## Focused native terminal observation regression

```sh
uv run --frozen python -B -m unittest scripts.test_thread_startup_release.NativeTerminalSettlementTests -v
```

The proof-cost keeper compares statements, expanded SQL bytes and stored proof
bytes at 1 and 8 visits, 1 and 3 admitted runs, and 1 and 256 genuine journal
entries. Separate cases isolate sibling count and journal occupancy. Its
reachable-history comparison uses 1 and 22 visits with ordinary result IDs of
equal decimal width; real closed failures and later source callbacks create
every retry. D43 extends that same keeper to 200 genuinely admitted same-source
runs through original native source sessions and the existing real batch writer,
with synthetic result payloads and batches of at most eight.
It isolates 1/200 siblings, empty/full (1/256-entry) journal and 1/22 visits with
fixed-width result IDs, asserting identical terminal/outer statement counts,
expanded SQL bytes and stored proof bytes. Before pending-proof reservation,
the recorded genuine next-visit refusal was at 25 (`history_allowance_exhausted`);
the current boundary is below. Unrelated ordinary result writers establish that fixed width,
without creating workflow history or proofs or changing any product limit.
For this fixture, 22 is the largest history admitted by the real retry writer.
Retry 22 proposes visit 23 and refuses with `history_allowance_exhausted`:
own work 53,713 plus pending proof 4,096, hold 4,096 and cancel 4,097 totals
66,002 against 65,536. Its byte total 61,499,096 still fits 67,108,864.
At 22 visits the corresponding work total is 63,696. This boundary was
introduced by pending-proof reservation commit `199765fe1`; its parent admits
24 visits, while both sides of main merge `8f2077039e` refuse visit 23.
The padded input follows that genuine boundary; every proof-cost equality and
the three-digit result-ID assertion remain unchanged, as do the unpadded cases.

The focused `scripts/test_task_cancel.py` keepers drive all four Founder
reconciliation catches with journal, other-read and unlisted failures, retaining
the real malformed-definition and storage-corruption cases. They assert the
exact closed cause/count, unchanged409/code and database dump, no Stop or queue
publication, and no private exception bytes, class name, authority code or
traceback. One separate check owns CLI error display and OpenAPI declaration.

test_control_refusal_diagnostics drives actual callback HTTP409 transport;
test_cancellation_seam_diagnostics drives the terminal fence and cancellation
tail with exact unchanged database/no-Stop/propagating-exception assertions.
NativeTerminalSettlementTests.test_refusal_diagnostics_preserve_handling_and_detail
covers proof-settlement containment versus unlisted propagation, sweep logs,
ASGI detail and clearing after a real cancellation. Its work-meter case names
the real-writer `read_work_exhausted` refusal as `call_budget_exhausted` without
changing containment. Every surface plants private
exception bytes and requires closed cause/count only.
For focused web diagnostics: node --experimental-transform-types --test
web/scripts/workflow-refusal.test.mjs. No Vitest suite is restored.
Set WORKFLOW_REFUSAL_BROWSER_FIXTURE to an absolute scratch JSON path during
that native test, then use the existing browser runner:
node web/scripts/w4a-browser-evidence.mjs --slice workflow-setup
--workflow-fixture PATH --workflow-case W07 --dist DIST --out OUTPUT --head SHA.
W07 covers existing run state and cancel errors at1440×900/390×844 in en/zh-CN;
the API fixture is stimulus, not backend verification. It adds no E2E trigger.

Reuses the Linux cleanup native-I/O fixture and synthetic-org ASGI fixture,
without lifespan, a real provider, serving daemon or live storage. The production
Linux `finish` receipt passes through the supervisor hook and `settle_live`/close:
ordinary journal removal, generic @2 positive source/first queue publication,
real first-visit terminal/outer evidence, active/survivor/unreadable negative
evidence, source/visit encoding-fault settlement and retry. Encoding failure alone
preserves positive engine-2 visit and source-outer evidence for an actual clean
receipt; encoding failure with active, surviving, unreadable or missing receipt
facts produces no positive proof. These cases use the genuine invocation,
supervisor terminal hook and original outer settlement, with native I/O faked.
The real `_run_agent_launch_contained` producer is also exercised: proof identity,
busy-database and BaseException errors, `None` outcomes, cleanup errors and later
phase/root failures retain the original host error, refresh/clear captures, run
native terminal handling/tracker clearing/root cleanup once and never produce a
positive outer proof. A genuine conflicting repeat keeps its first terminal row.
Exact outer repeats after real Held/Finished transitions quietly preserve every
snapshot row and the journal. These tests use genuine invocations and write no
proofs by hand.

The exhausted shared-journal keeper uses the existing `_classic_fixture` only
for its `document_history=True` opt-in. After PR 2, new-layout writes read only
their own run; genuine shared-root journal exhaustion remains reachable on
retained pre-pending (classic) storage, which live orgs keep until the
Founder-reserved migration runs. It accepts two real document outputs
(1,048,576 and 800,000 bytes) before three original closed launch failures,
retaining six visits, then prepares ordinary sibling sessions through their
native writer. The independent replay and terminal-source fence probes record
real `journal_charge` reservation arguments, including legacy closed-failure
reads, on the refusing meter. They preserve the original terminal/outer proofs
on refusal and finish exactly once after the original siblings close. Product
meters and journal limits stay unchanged.

For this keeper's one-run helper/history shape, the new-layout reservation
leaves at most 30,188,352 own-history bytes. One shared root acquisition costs at
most 28,314,550 bytes at the unchanged 1 MiB raw journal cap; allowing 6.7 MB for
the measured fixed selected-schema/replay delta gives a byte envelope of
65,202,902, below 67,108,864. This bounded argument applies to that source and
identity shape. It does not prove every new-layout refusal unreachable across
arbitrary document graphs, source batches, SQL/row/work dimensions or timing.

The selection also checks terminal-before-diagnostic and independently committed
terminal/outer evidence when the later fence or definition read is faulted, plus
same-byte repeat and conflicting-byte rollback through the genuine invocation.
Those injected refusals establish ingress isolation; they do not establish the
separate real history/journal exhaustion acceptance cases.
The same private selection covers typed post-proof rollback with each of the
seven named causes, no escaping settlement error, unchanged business rows and
both proofs retained. The real terminal-source fence discovers a genuine
prepared sibling control, reaches post-DML validation, then rolls back without
publishing that control. Unexpected RuntimeError, naked ValueError, database
errors and typed post-commit failures still escape. These finite injected
transaction faults and direct meter charges are not acceptance evidence for
genuine large shared journals/history. The earlier one-visit/three-run case
reaches 256 native entries (260,514 bytes) and fits; entry 257 refuses and an
original close permits preparation again. The shared-history regression adds
three original prepared-but-unlaunched failures, each closed by its own native
tail and retried through a genuine later source callback, then launches visit 4.
Ordinary preparations with byte-wide identities fill the native journal to 163
entries/1,046,786 bytes; the next original preparation refuses. Replay alone
charges 86,407,785 bytes and the fence alone 87,292,747 bytes against 64 MiB.
Each refusal is demonstrated before original terminal/outer settlement. Both
proofs survive with business events/inbox/controls unchanged. Original closes
shrink the journal to 26 bytes; publication rediscovery plus settlement then
accept or cancel exactly once, preserving the exact proof rows. Both setups
fail on unchanged main at the missing terminal and outer rows. No history/proof
rows, exhaustion exception, meter or constant are manufactured.
The initial eight-visit/seven-closed-failure measurement also exhausts but its
empty-journal fence retry remains refused; that is retained measurement, not a
successful-retry claim. The four-visit regression keeps the successful-retry
assertions. Closed-launch-failure native-absence reads now attribute the same
existing charge to the journal: the genuine exhaustion reports
`root_journal_exhausted`, with 75,370,128 journal bytes across three acquisitions.
A cause-only regression on the preceding head reports the old
`call_budget_exhausted`/zero value; snapshots, read set and limits are unchanged.
The cost keeper compares identical callback bytes at one/three admitted runs,
one/256 native entries and one/eight visits: terminal 32 statements/10,100
expanded SQL bytes, outer 16/5,866; original visit evidence 1,729 bytes. A
history-dependent proof lookup mutation fails the visit comparison. The closed
measurement is 1 versus 23 visits, the same statements (32 terminal, 16 outer),
5 and 2 bytes more; the 64-visit comparison was not reachable because the
read-work meter ran out; largest admitted count not established. Cause not
checked. Eight runs/200 workflow siblings await PR3.
The member-stop keeper also composes 600 valid finished siblings with both
callback orders through the real original settlement, requiring both proofs,
one cancellation finish, positive owner observation and a safe batch. Its full
original-disposition byte/row/work/SQL counters equal the zero-sibling cases.
The synthetic producer's clock fixes `request.enqueued_at` at `0.0`, preserving
the original request object. Native receipt timings already use the fixture clock.
This keeps serialized metadata widths deterministic across the compared cases;
the exact counter equality and production metering remain unchanged.
Adjacent native cases cover point stop, cascade and a terminal-source fence
with a running visit, plus wrong/replaced originals, missing/unsafe receipts,
damaged own ancestry, ignored unrelated damage and query-only planning.
The focused `--s6b=targeted_member` selector additionally keeps a mixed engine-1
request on its complete-reader tail even when the original's narrow read sees
only engine-2 ownership, and checks 600 real ancestors without a 512 depth cap.
Source failure is exercised immediately before terminal write, between the two
proof writes and after outer COMMIT before acceptance. The first two native
setups fail on unchanged main at missing proof rows; main has no independent
outer COMMIT on which to place the third boundary. Separate cases cover genuine
foreign/replaced invocation identity and private cold-boot native restoration,
no later reconstruction, visit outer repeat/conflict, actual unencodable receipt
fields with unsafe ends, and once-only rediscovery of kept 1/3-run source batches.
The cancellation-tail regression also uses two genuinely fenced runs: this
original finish commits, the other run's drain refuses and this session remains
clean. `test_cancellation_tail_commits_each_run_before_later_refusal` additionally
drives both runs through one real tail call: the first finish/event/inbox stays
committed after a later-run history refusal, proofs and the later run stay
unchanged, the queue receives no new work, and each post-lock finish owns a
different meter/deadline without a shared enclosing SQL scope. Pause rediscovery
separately retains its release marker on a refused source fence. Retryable SequentialRefusal codes stay unclassified and escape.
The e keeper authenticates both proofs and observes a waiting diagnostic without
calling acceptance under a terminal source. Its adjacent case creates a genuine
prior native cancel fence, refuses the full source fence and requires the same
continuation wake (without a later sweep) to finish only that fenced run.
The f cases drive the real `_run_agent` failure-finally wrapper around the native
producer for synthetic nonzero, timeout and rc=-9 executor results. A definition
read refusal installed after terminal COMMIT is first reached only after outer
COMMIT; both proofs and the clean original close survive. A separate original
prelaunch-unknown/build-failure case keeps an unknown journal entry with no visit
terminal/outer proof, bound SID, callback result or completed native task.
The same selection checks maximum legal cleanup-observation cardinalities and
paths plus large receipt collections against the unchanged native metadata cap.
The retired Python unit suite, general integration suite, full workflow schema
suite and Product E2E are not invoked by this focused selection.

## Focused thread startup release

`uv run --frozen python -B -m unittest scripts.test_thread_startup_release -v`
drives the real `_sweep_on_startup` with synthetic persistent lifecycle rows:
previous-boot release and normal next-reply admission, unproven lock, unsettled
attempt/producer, extra uncertainty, current-boot and contradictory history, and
atomic rollback/no same-boot retry. The growth regression commits three real
automatic releases, appends 4000 legitimate pin/unpin audit rows per thread,
then observes unrelated arrival, a subsequent real sweep, and byte-exact
retention of exhausted threads. No provider, live daemon or retired unit tree
is used. Actual isolated-home spawn-to-serving timing is a separate task-scoped
observation, not an integration-suite run or new CI trigger.

The focused Linux probe-slice cleanup regression is:

```sh
uv run --frozen python -B -m unittest scripts.test_thread_startup_release.ProbeSliceCleanupTests -v
```

It records exact systemctl argv and ordering for default, custom and unrelated
backend slices, non-probe names, probe parents/root and configured-slice stops.
The walk ends before the configured slice or any candidate containing it;
neither the configured slice nor its containing ancestors are ever stopped.
Nested configured slices and a whole-dash-part lookalike cover this boundary.
`subprocess.run` is fully faked and `Popen` is forbidden before construction and
helper execution. It calls neither `probe()` nor `launch()` and cannot issue
real systemd commands. On the shared live host, never run a real backend probe,
systemctl/systemd-run, or the native platform/integration modules
`test_linux_systemd_backend.py`, `test_host_supervisor_backend_integration.py`
or `test_task_producer_linux_integration.py` for this regression.

The #1944 slice-1 selection is:

```sh
uv run --frozen python -B -m unittest scripts.test_thread_startup_release.HostCleanupObservationTests -v
```

It drives real Linux finish/target inspection and HostSessionStore publication
with private cgroup files, injected native command/process observations and time:
timed active/deactivating transitions, query diagnostics/errors/timeouts,
recursive/unreadable/malformed/exhausted census, changed target identities and
original-process checks. It also executes the real 32 KiB closed cleanup-store
format and atomic writer/readback, including stale/conflicting updates, duplicate
JSON keys, unsafe files and interrupted file/parent fsync. It starts no daemon,
provider or real systemd command. Lifecycle recovery and browser acceptance
remain later-slice coverage. No retired suite,
general integration (SKIPPED THR-243) or ad hoc Product E2E is authorized.

The slice-2 host/service selection is:

```sh
uv run --frozen python -B -m unittest scripts.test_thread_startup_release.HostCleanupServiceTests -v
```

Run it with the slice-1 observation selection as regression coverage. Private
fixture homes/runtime/org databases and patched backend selection precede state
construction; native command/process/clock/filesystem I/O is synthetic. It drives
real native thread reservation/commit, host supervisor arming/binding/finish,
atomic spool writes/discovery/pending reconciliation, independent cause-generation
accounting, capped indefinite retries, changed generations, >64 entries and
shutdown join. Arm-fsync failure observes the closed gate before the write fails
and no launch. Fresh-host parent materialization arms before launch; start/query/
path/changed-parent negatives refuse with a fixed WHY, using fake systemd commands.
They retain a durable `preparing` owner. The transient-query keeper reconstructs
that record and observes automatic settlement only after original confirmed
no-launch abandon/return and fresh absence; failed abandon remains blocked.
Armed-generation file-fsync and post-replace directory-fsync keepers exercise both
uncertain durable outcomes. Ordinary retries settle only with genuine no-launch
acknowledgement and new native absence; unreadable queries and failed abandon
keep the global block, including after reconstruction.

For #1981 the service selection also exercises repeated unsafe-home turns,
ordered inventory faults, pending age, page bounds and final descriptor trust.
It checks masked warnings at the service boundary. The projection selection
covers public, authenticated and stored observations via the standalone fixtures.
Task recovery injects discovery generation races before prior-boot publication.
An event-controlled real cancel/finalizer race holds receipt publication (including
publisher failure) and observes no early producer/control/lease retirement.
Shipping app lifespan holds native recovery I/O while the real org DB remains
readable, then observes its return before DB close; unrelated periodic loops are
isolated. Real child processes own private daemon locks and committed producers,
crash after arm/bind, before a clean update or during binding fsync, and recover
only after a newly acquired daemon-lock proof. Original lifecycle rows remain
unchanged. Org companion commit/crash windows belong to slice 3.
Fresh terminal-empty observations retain publish-pending until
the exact-final-row publisher also proves original producer/preparation closure.
This selection proves neither live systemd teardown nor the later SQLite
companion/browser transition.

## Focused automatic host-cleanup companion recovery

Task-owner recovery uses the same standalone synthetic-org/native-I/O venue:

```bash
uv run --frozen python -B -m unittest scripts.test_thread_startup_release.TaskCleanupRecoveryTests -v
```

It covers prior-boot closure, exact launch/current-row binding, incomplete native
coverage, later owners, same-key uncertain COMMIT/unlink recovery, preserved budgets
and independent job rows. Production-shaped history adds 16,384 unrelated starts
(over 4 MiB), observes the closed gate while bounded lookup is incomplete, then
eventual exact retirement. Transient page and initial watermark failures retry
without rebinding; an empty spool cannot clear the watermark-capture fence.
Post-boundary starts and duplicate exact owners beyond a page remain blocked.
The host first-launch regression drives `HostSessionSupervisor.run`, production
retry initialization, commitment, native arm/bind and positive-PID recording
before interruption/reconstruction. Complete native absence then retires exactly
one record, writes one closure, fails the task and wakes its parent, preserving
retry/history/budgets and independent job rows. A production-writer consumed
ordinal-1 retry remains blocked despite complete native absence. A journal table
additionally checks preparation, retry time/boundary, fingerprint, provenance and
phase refusals. These cases leave ordinary Pause-unknown selection unchanged.
It starts no live daemon, provider or general integration.

```bash
uv run --frozen python -B -m unittest scripts.test_thread_startup_release.HostCleanupRecoveryTests -v
```

For #1981, select the three queue cases from the same standalone class.

```bash
uv run --frozen python -B -m unittest scripts.test_thread_startup_release.HostCleanupRecoveryTests.test_discovery_queue scripts.test_thread_startup_release.HostCleanupRecoveryTests.test_discovery_arm scripts.test_thread_startup_release.HostCleanupRecoveryTests.test_discovery_breadth -v
```

Each case runs in a fresh private child with a restricted environment. The
first two use real task and thread producers and callback routes through
in-process ASGI. They observe the same two tickets across denial and recovery
twice. The thread provider checks the committed claim and range on a separate
read-only SQLite connection before submitting its only reply. The first case
uses finite POSIX processes. The second uses controlled Linux scope and census
observations, including refusal before launch. The last checks six admission
leases across two orgs. These checks start no listener or external provider.
Real systemd launch and restart evidence remain with independent copy QA.

For #2210, run the synthetic startup and shutdown cases together:

```bash
uv run --frozen python -B -m unittest scripts.test_thread_startup_release.HostCleanupRecoveryTests.test_queued_reply_after_spawn_cleanup_clears scripts.test_thread_startup_release.ThreadQueuedDrainTests.test_pair_waiter_shutdown_proof -v
```

These cover the fenced pair waiter, scoped FIFO hold, startup and scheduler
deduplication, lost notification, coalesced claim, Founder abort, unfenced
cancellation, submitted work, stop dispatch and certificate readback failure.
The abort interleaving cancels both runners during the predecessor's
DB-only finish. It checks refusal before quiescence and one claim through
the newest coalesced message after clearance.
The restart-copy launcher parks the scheduler and exchange producers.

C05/C08/C07 use the existing standalone synthetic-org fixture and private SQLite,
real original runner/abort route, production preparation/materialization,
supervisor, spool, publisher and predecessor admission. Only native/provider I/O
and fault windows are injected; no lifecycle clearance or original return is
manufactured. The same-instance regression proves INCOMPLETE/zero-survivors →
fresh absence → durable companion → original control retirement → host waiter
admission and normal 5s successor publication. Survivor, unreadable, replacement,
held original return, final-row changes and failed/uncertain SQLite/unlink windows
retain their respective gates. C08's
`test_escaped_remembered_survivor_blocks_until_identity_safe_death` additionally
observes an authenticated descendant inside the old scope, then the same live
identity outside the empty terminal scope. Companion count stays zero and host
admission stays closed across reconstruction and unreadable process state; fresh
absence, matching zombie or PID reuse then permits one companion without signals.
The byte-exhaustion keeper retains durable UNKNOWN across reconstruction when the
expanded identity snapshot cannot fit; it never reuses a smaller old set as proof.
C08's
`test_two_uncertain_attempts_require_both_fresh_proofs` adds an uncertain armed
prelaunch-interruption input through the real commit/arm/settle paths before the
contained attempt; original runner return and closure publication remain real.
One fresh absent target plus one empty-but-active target publishes no companion,
retains both records/controls, and defers the real successor runner. Fresh proof
for both commits two exact-final-row companions, retires the records/controls and
reopens host and successor admission without changing old lifecycle bytes or the
successor token/range/retry state. Run alongside the observation/service selections.
The former Python suite and ad hoc Product E2E remain excluded; this adds no CI
trigger or required check. Static lint does not establish behavioral acceptance.

## Linux source launch proof

From a guarded checkout with the frozen system-Python environment, Gio,
dbus-daemon, procfs and pidfds, use this standalone Linux selection with
task-private TMPDIR. It runs a private bus, an ordinary uv daemon and synthetic
managed Unix ingress. The fixture maps passwd, outer ancestry, helper and
service UID and supplies the future method wiring. It does not contact a
live service or authorize Home. Cases include fresh config imports, external
packaged registration, stale history, private creation and retry with caller
umasks 0002 and 0022, and expiry during the last process check after health
and during connected confirmation. Run the separate release verifier selection
for packaged exclusions.

```sh
uv run --frozen --python /usr/bin/python3 python -B -m unittest scripts.test_source_home -v
uv run --frozen pytest scripts/test_release_verifier.py -v
```

## Focused daemon lifetime lock

```sh
uv run --frozen python -B -m unittest scripts.test_daemon_lock scripts.test_job_shutdown -v
```

For first creation alone, run
`uv run --frozen python -B -m unittest scripts.test_daemon_lock.DaemonHomeTests -v`.
Disposable children observe mkdir before its caller resumes under masks
002, 000, 022 and 077. The shell fixture samples the selected directory
before append and exits at settings or the controlled daemon child. A
separate creator wins the leaf race before the helper retries. These checks
do not start a serving daemon or exercise the native Mac app.

These standalone checks use real flock descriptors and owned subprocesses,
including SIGKILL release, duplicate main refusal without startup writes, the
transition PID matrix and the real main/build ordering/error-tail boundary.
The same matrix covers the retained PID sidecar, including self/reused-alive
refusal, active-PID precedence and unsafe/ambiguous sidecar evidence. The two
real-main stream shutdown checks also observe serving-marker removal, retained
owner PID, positive death proof and exact marker bytes on the next acquisition.
Only PID read/probe errors are injected; flock is never mocked. Hidden cleanup
dispatch runs under a competing holder. Existing stop-policy checks accelerate
clock waits while verifying the 60s TERM and bounded post-KILL refusal. Real
subprocesses hold flock while actual shell/migration stop handles missing/stale
PID and an exited live PID; held locks refuse after the real 2s observation
bound, preserving evidence. Free/absent locks succeed, while symlink, dangling,
directory, FIFO and unreadable lock paths refuse without blocking or mutation.
The actual migration CLI also covers both selected homes (`~/.opc` and
`~/.happyranch`): held/unsafe locks refuse before runtime discovery or writes,
absent/free locks allow migration, and dry-run leaves a live holder and all
fixture files unchanged.
Offline
maintenance refuses a competing holder before registry/DB preflight, without
leaking the configured path. These checks run without a
provider, live runtime, retired units, integration or Product E2E.

## Focused jobs shutdown mitigation (#1276)

```sh
uv run --frozen python -B -m unittest scripts.test_job_shutdown -v
```

These standalone checks reuse the synthetic-org/real-job venue, with real
SQLite and owned Linux subprocesses. A controlled lifespan uses stand-in
background producers without a server, listeners or providers to observe TERM
before runner drain and KILL/finalizer completion before DB close. The job
terminal check drives the real production writer and resume hook, including a
normal-resume positive control with an open queue. Clock waiting is accelerated
for the 30-second policy check; shell signals/sleeps and migration signals are
intercepted for the 60-second wrapper checks. The generated daemon service bytes
and desktop child/control waits are checked as well. Mac managed-child stop
execution remains a separate macOS native venue. These checks add no required
CI check or E2E trigger; retired Python units and skipped general integration
are not run.

The same standalone command includes two isolated real-daemon/curl checks:
`StopPolicyTests.test_term_with_open_event_stream_reaches_lifespan` holds the
actual `/threads/events` SSE endpoint across TERM, while
`StopPolicyTests.test_term_bounds_uncooperative_stream_before_lifespan` adds a
test-side ASGI stream that never polls disconnect. Both use synthetic orgs,
an ephemeral loopback port and a temp `HAPPYRANCH_DAEMON_HOME` (also exported as
`HAPPYRANCH_HOME`), signal only the exact child PID, and require application
shutdown plus clean exit within 12 seconds. The latter must observe Uvicorn's
graceful timeout, exercising the 5-second bound even when the frozen Uvicorn
already closes ordinary SSE on TERM. No production test hook or CI trigger is
added; these checks do not exercise live runtime data or the full jobs fix.

## Focused memory compaction and writer salience

```sh
python -B -m unittest scripts.test_memory_compaction scripts.test_memory_payload scripts.test_memory_digest -v
```

These standalone checks drive real memory write/lifecycle/compaction route
functions, file-backed storage and SQLite audit rows in temporary synthetic orgs.
The payload cases also exercise anchored and folded timestamps, inline KB
dashes, migration filename ties, historical ID renames, retained KB paths,
dashboard refresh and federated search limits with mixed UTC offsets.
In case 14, `test_yaml_date_kb_admission` and `test_yaml_date_kb_path_admission`
check both direct KB writes and publication at dream completion. A retained
ISO heading or a different filename with the same date slug must trigger
admission before effects. After a clean retry, verify the index, promoted row,
source task, requested slug and publication audit. The retired accept route
returns HTTP 410 without changing state.
The path case checks that dream retries reuse only a matching installed file.
`DreamReviewTests.test_historical_header_matrix` runs bootstrap, memory writes,
both compaction modes, memory and KB searches, KB reindex, add and update,
and dream publication with historical headers. It checks file bytes and
eviction audits across null and numeric IDs, map keys, YAML sets, ordered maps,
pairs, a boolean KB topic and a mismatched KB slug and path. A commented KB
opening with an escaped surrogate must leave every installed index usable.
`test_commented_memory_fence_is_skipped` checks that manual and automatic
compaction skip commented openings even with unusable metadata, null salience
or an impossible date, while evicting only the eligible peer.
The retained collection cases check bootstrap, unrelated writes, reference
protection and strict target and migration refusals for scalar collections,
empty and text-keyed maps, incomplete attribution and unusable index rows.
The link map alone must protect its peer during compaction. Strict dream
reads reject malformed collections and attribution. Direct GET and PUT check HTTP responses
with server exceptions disabled in the test client. Search and digest must
keep directives with historical links visible. The lifecycle tables check
standalone fences with a date, null, unknown or absent lifecycle against
dry-run candidates, manual and automatic writes, explicit supersession on
add and update, and SQLite audits. Restoration and promotion with a stored
`supersedes` link must leave predecessor bytes unchanged and audit only the
restored or promoted note.
They cover writer salience/clamping, creation-age eviction after a metadata edit,
both supersession paths and grace, protections, caps, dry-run and restoration.
The timestamp table includes YAML datetime/date/integer values, UTC boundaries
and conservative fallback/retention. Auto-trigger cases assert persisted notes,
index entries and exact add audits, including when the sweep or its audit raises
an error. They also assert the manual eviction audit shape for automatic valid
and superseded retirements, persisted-before-audit ordering, off-loop dream
reflection sweeps, explicit disable/zero behavior, and missing/partial-section
defaults with the real 150-file threshold. Partial-sweep cases fail a later
candidate write or the final sweep index after actual evictions and require all
persisted eviction audits plus the surviving add and its audit. The dream
cancellation case interrupts the first of two reflections, cancels again at the
second, and checks the final notes/index, candidate, transcript, status and
completion audit under the lock, plus the terminal retry response.
The 300-entry cost check requires exactly 300 parses for selection and 625 for apply.
Manual admission checks the projected post-eviction index before any writes.
The payload script compares full file and SQLite snapshots and observes atomic
writes during refused requests and retries. It covers duplicate IDs, migration,
dream revisions, imported timestamps, KB views, dashboard order and federation.
The duplicate-ID cases cover physical destination ownership in both directory
orders, audit provenance, and the migration index before the first reflection.
Dream cases check slug conflicts with projected compaction copies and owner
corrections with unquoted import and source dates. Workspace checks cover
null lists and overridden YAML defaults during bootstrap and lazy migration.
The native Node check renders KB ages in English and Chinese from a non-UTC zone.
The digest and workspace scripts replay unquoted timestamps with mixed topics,
historical IDs and unchanged exposure and 4096-byte bootstrap limits.

```sh
node --test web/scripts/kb-age.test.mjs
uv run --frozen python -B -m unittest scripts.test_memory_payload.DreamReviewTests -k test_duplicate_id_ -v
uv run --frozen python -B -m unittest scripts.test_memory_payload -k yaml_date -v
uv run python scripts/verify_knowledge_distill.py happy
uv run --frozen python scripts/verify_knowledge_instill.py preservation_provenance
```

Pre-write admission reuses selection parses for unchanged files. Apply rereads
25 candidates, then index regeneration parses the persisted files afresh.
Publication rereads the UTF-8 text and reuses the index admission parse only
when the path and text still match.
Reference cases cover aliases, body boundaries, self references, retired sources
and fresh apply changes. Manual dry-run/apply and auto-add cases require another
coroutine to progress while compaction runs with the lock held; cancellation
must retain serialization through writes and audits. The competing bootstrap
case drives real `PersistentWorkspaceSetup.ensure` against the compact route,
using events and the existing lock only to choose a deterministic writer order;
it asserts evicted/audited entries stay out of the final index. The executor-switch
case drives real journal capture/bootstrap/compensation across its materialization
await and verifies rollback cannot re-advertise a concurrently evicted entry.
Authority/materialization/provider setup is isolated on the test side, with no
production test hook.
The CLI checks intercept HTTP transport; no server, provider or live org is used.
This existing standalone venue is outside retired Python units, skipped general
integration and Product E2E, and adds no required check or trigger.

## Focused worktree guard ownership

```sh
python -B -m unittest scripts.test_worktree_guard -v
```

These standalone stdlib checks execute both guard copies against synthetic Git
repositories beneath the task's effective `TMPDIR` (use workspace-owned task
scratch, not `/tmp`). They observe missing/empty IDs, folder/branch disagreement,
detached HEAD and renamed/final paths refusing without snapshot/config/exclude
writes; matching ownership records canonical roots and retains primary-edit
detection through continuation verification. The same venue runs the bundled
Bash selection, read and checkout commands with a local bare origin and
interleaved shared Git ref changes, checking actual content and registration.
No existing worktrees, daemon,
retired Python units, general integration or Product E2E are exercised.

## Focused workspace memory bootstrap coverage

```sh
uv run --frozen pytest scripts/test_workspace_memory.py -v --tb=short
```

The same command also drives the shipping task, thread, wake, schedule and dream
producer prefixes against temporary synthetic orgs, stopping at the existing
skill-materialization seam. It checks stale instructions refresh without any
manage-agent call, unchanged file/link mtimes, refusal on render failure or
missing/broken pairs, and retained permission/settings bytes. Provider process
creation is forbidden; this proves prelaunch preparation, not provider adoption.

These standalone no-launch checks exercise the real store and prompt renderer
on temporary workspaces: UTF-8 byte limits, deterministic whole-line topic and
directive truncation, retained commands and later Codex instructions, stale or
missing index independence, bootstrap index repair and legacy flat-file bounds.
Historical null, nonstring, malformed and missing IDs beside a valid neighbor
exercise public adapter rendering/bootstrap with existing and missing indexes;
entry files remain unchanged and only valid IDs receive digest attribution.
No daemon, provider or live workspace is written. This venue is outside retired
Python units and adds no required check or E2E trigger.

## Focused Memory Settings connection test

From a guarded checkout after `uv sync --frozen`, run
`.venv/bin/python -B -m unittest scripts.test_memory_connection -v`.
This standalone ASGI check uses disposable org state and a fake keyring.
It maps synthetic DNS and socket destinations to ephemeral loopback TLS
listeners and rejects other connections. It covers owner and org denials,
the exact preset and Custom requests, response validation, screening,
cancellation and a concurrent Settings read. It also exercises paired gateway
denial, one-use review, local changes, note creation order, late responses,
a fresh interpreter reading the two encrypted stores with synthetic OS state,
and reattachment of a closed fixture. The desktop case passes JSON through
the Linux local request filter. The ordering cases hold DNS, provider replies
and both file syncs, interleave the first legacy read with grant capture,
and compare published IDs against temporary and backup files. They also
abort a queued save, hold final validation beyond timeout while a reply
and a note write progress, and replace a definition during preparation.
For rotation and addition, they hold a single definition read past timeout
and verify task allocation, resolving replies, consumed invocations and audit
from a separate SQLite connection before release. They also check cold
consent after drain, refuse ambiguous migration states and check
that stale Tests preserve a fresh proof on both transports. Native macOS
transport execution needs a Mac. Run in a disposable, loopback-only
environment. No daemon lifespan, external provider, paid request or additional
CI check is involved.

## Focused memory digest ranking and audit shape

```sh
python -B -m unittest scripts.test_memory_digest -v
```

These standalone checks drive the file-backed memory renderer/search and real
SQLite audit writer with synthetic temporary data. They cover relevance before
recency/salience/lineage, stop words, timestamp ties, directive ordering/fallback,
unchanged search scoring, budgets/filters, read-only rendering and exact impression
JSON keys/types/bytes/ID order. They stay outside the retired Python suite and
required CI; no daemon, provider, integration or E2E run is involved.

## Focused missing thread callback coverage (#395 / #219)

```sh
uv run --frozen pytest scripts/test_thread_no_callback.py -v --tb=short
```

These standalone checks reuse the prompt-size script's synthetic-org fixture
and real SQLite, with provider execution stubbed. Process launches are
restricted to the fixture guardian and a fixed offline Python pipe writer. They
observe unchanged session and watermark state after a pending rc=0 first pass,
a fresh full-context nudge through the existing prompt bound, oversize nudge
settlement, session clearing after `no_callback_after_reprompt`, unchanged
breaker counting, and session/watermark advancement after genuine reply/decline
callbacks on either pass. Pi cases check terminal usage beyond the first 2000
stdout characters and tail preservation when terminal usage cannot be parsed.
Codex cases check the invocation and timeline audit for failed follow-ups,
including warning precedence, stderr records, masking, truncation, malformed
events and the separate audit tails. The pipe writer exercises physical
LF/CRLF boundaries and embedded lookalikes through direct, passthrough and
contained launch seams. Signed exits exercise both responder status and
the current retry-required category against stored reply failures.
This adds no required CI check, E2E trigger or provider-compliance claim.

## Focused manager prompt parse failure coverage (#602)

```sh
uv run --frozen pytest scripts/test_agent_parse_failure.py -v --tb=short
```

These no-launch checks reuse the synthetic-org fixture from
`scripts/test_agent_retirement.py`, with real SQLite and queue publication.
A malformed candidate worker file must fail the manager task and enqueue its
parked parent. The serving Pause-store path retains native `launch_refused`
settlement; the fallback uses the existing inner invocation failure note.
No daemon lifespan, listeners, workers or executors run. This standalone script
stays outside retired Python units and adds no required check or E2E trigger.
General integration remains SKIPPED under THR-243 seq42.

## Focused thread prompt-size coverage (#832 slice 1)

```sh
uv run --frozen pytest scripts/test_thread_prompt_size.py -v --tb=short
```

These standalone checks reuse the cancellation script's synthetic-org fixture
and real SQLite. Provider execution is stubbed at the executor seam, and Popen
is forbidden: no daemon lifespan, provider, listener or worker runs. They cover
unchanged under-bound prompts, optional-history trimming that preserves every
claimed message, and `prompt_too_large` settlement before phase launch across
fresh/delta, eviction fallback and nudge rebuilds. Session saves, delivery
acknowledgement, breaker counts and immediate retry creation are observed. This
also drives every built-in executor's real direct and supervised prompt
composition, intercepting transport before launch, to check the final UTF-8
payload including the session-lifetime preamble at the size boundary. This
adds no required CI check or E2E trigger; retired units and general integration
remain excluded.

## Focused founder cancellation coverage (#596 minimal wake)

```sh
uv run --frozen pytest scripts/test_task_cancel.py -v --tb=short
```

These checks reuse the existing synthetic-org ASGI fixture from
`scripts/test_agent_retirement.py`, with real SQLite and queue publication and
without daemon lifespan, listeners, workers or executors. They cover post-commit
parent wake outside DB locks, cascade/point stops, root stops, live siblings,
terminal races and mixed-owner delivery/refusal. Mixed-owner delivery is isolated
at its existing return boundary; these checks do not prove workflow history or
native containment. The reused fixture creates final-v2 storage with the real
fresh-org initializer before attachment and checks the complete layout, foreign
keys, marker and both current Coding definitions. The subtree
checks retain native status/audit outcomes for point/cascade cancellation and
cover a 513-task ordinary subtree for both modes. An unrelated damaged owner
outside the walked subtree no longer refuses ordinary cancellation; the matching
inside-subtree case still refuses with an exact dump and empty queue.
The complete schema shape and marker remain required without a whole-history
read. Retained selected and mixed workflow paths keep their existing ceilings. The
categorical log table includes a real malformed definition on a seeded current
sequential owner: exact sequential 409/body,
unchanged DB/task, one warning with a closed cause and integer journal charge,
no exception class, authority code or private value,
`input_value`, traceback or stack. Partial/foreign/altered storage and bad-marker
cases retain complete-reader refusal and sequential route refusal with the
entire database unchanged and no parent wake. The old Coding writer sub-assertion
and Coding guard log parameter retire with their removed services; current
discovery/mixed/selected/ancestor privacy cases remain. The shell's current SQL-exhaustion, cancellation-close, launch-refusal,
U1/U2 settlement, recovery-lineage, scoped-task history, control-conflict and
initiator-join cases remain in place. This standalone script venue stays outside retired Python
units and adds no required CI check or E2E trigger. General integration remains
SKIPPED under THR-243 seq42.

## Focused root Pause/Resume coverage

Task-list census regression checks use the same no-launch synthetic ASGI venue:

```sh
python -B -m unittest scripts.test_task_list_census -v
```

They cover a large sibling page under the unchanged census budget, full public
brief/note retention and pre-fix response bytes, request-scoped Pause observation
reuse (including unknown facts), refresh on a later request, and cyclic ancestry.
The response fixture freezes rendering clocks only. The THR-407 extensions below
exercise executor communication with owned synthetic children; these checks never
run the daemon lifespan, real providers or the retired Python unit suite.

```sh
python -B -m unittest scripts.test_task_pause_resume scripts.test_task_pause_jobs -v
```

The Resume checks reuse the existing synthetic-org ASGI route fixture
from `scripts/test_agent_retirement.py`, without lifespan, listeners, workers or
executors. They exercise the real Resume route, queue and SQLite controls with
40 ended roots preceding held work, duplicate Resume, failed direct publication
and backstop recovery, and ended-root filtering with pending-release retention.
They are outside the retired Python suite and add no required CI check or E2E
trigger. The sibling job checks run the real job runner and terminal writer
with synthetic orgs and real Linux subprocesses: empty, live original-group, setpgid-only,
unconfirmable probe, retained historical unknown, and a named setsid accepted
blind spot. Test-only subreaper adoption kills/reaps every descendant in finally;
it adds no production containment. The job checks run without daemon lifespan
or providers; macOS native enumeration needs a separate macOS venue.
General integration remains SKIPPED under THR-243 seq42.

## Foreground connection CLI boundaries (5b/5c)

```sh
GSETTINGS_BACKEND=memory /usr/bin/python3 -B packaging/linux/desktop/test_connection_cli.py -v
GSETTINGS_BACKEND=memory /usr/bin/python3 -B packaging/linux/desktop/test_client_cli.py -v
```

These existing standalone native-script venues exercise shared CLI grammar,
fixed Linux/Mac dispatch, missing bundled owner and deferred Mac host, closed
outputs and Linux foreground terminal/session behavior with synthetic services.
The Mac dispatch case uses a temporary bundle layout and intercepts exec; it
proves the Python boundary, not Darwin execution, Keychain ACL or native signals.
On authorized macOS, from `app/mac`, `swift test --filter ConnectionCLITests`
checks foreground ownership/no-custody control verbs, saved projection secrecy,
selection capacity and cancellation-before-intake. The unsigned Mac build
workflow compiles only release app sources, not tests. No new required check,
install or test venue is added; native/live and cross-device qualification
remain separate. General integration stays SKIPPED under THR-243 seq42.

## Connector platform lifecycle focused coverage

```sh
python -B -m unittest scripts.mac_native.test_connector_launchd -v
python -B -m unittest scripts.mac_native.test_connector_installer -v
```

The installer selection also includes `ManagedLinuxDebInstaller`: unit bytes
for source/deb layouts, temp-root Linux provisioning/install/drift with fake
service-manager commands, package-prefix and provisioning refusals, and token
source/staged-copy rotation. It never invokes systemd or the live installer.
The base fixture substitutes the current UID/GID for root/service ownership.
Payload-access cases use distinct synthetic service IDs, account/group lookups
and descriptor-ownership metadata to check Unix DAC precedence, 0744 executable
and 0700 ancestor refusals, post-account-creation admission, and 0755/0750
positives. File modes, directory contents, unit publication and start delegation
are observed through the real installer. No real chown, useradd or service
command runs in these cases. These focused checks are outside required PR
checks and prove no native privilege separation or package/service start.

This retained native-script venue uses fake runners and temporary paths, outside
of the retired Python-unit selection. It checks CLI errors, platform selection,
Linux argv/state/credential parity and macOS plist/lifecycle/status/recovery,
literal private state paths and same-user credential/enrollment file contracts.
All original 33 cases are retained; C4 adds seven cases. The C4 permission
cases use real files/modes/links/FIFOs; alternate-euid cases substitute process
identity against real ownership metadata. They do not prove native Darwin file
execution or sidecar consumption. The sibling C5 installer selection drives the
shipping platform-dispatch CLI with real private files/links/FIFOs, installed
config/plist/digest observations, drift, stop/bootout delegation, partial/idempotent
uninstall/purge and secret-free refusals. Existing lifecycle tests are unchanged.
It uses scripted launchctl responses, not native launchd or a real sidecar;
ZERO Mac-mini runs are authorized for C5. QA owns
real Darwin execution with `SUITE=connector-launchd`; see the
[Mac-native job guide](../../ci/jenkins/mac-native-probe/README.md#connector-launchagent-lifecycle-suiteconnector-launchd-thr-360-c1c2).
It adds no required check or automation trigger. Existing real-systemd
integration remains SKIPPED under THR-243 seq42, not PASS.

C7 adds frozen argv/default-or-explicit helper, missing/moved executable drift,
and real hidden-dispatch parser coverage to the installer selection. The bundle
selection reuses `packaging/verify_manifest_notices.py` with the existing
verifier's exact committed-source resource blobs. It checks the actual notice collector/validator,
the portable basic bundle reader with synthetic Mach-O headers, and both
signing scripts' actual inventory function. No codesign, app build, packaged
execution or native launchd acceptance is implied. Packaged resource expectations
now derive from committed Git identity; the fixed path/mode checks remain.

## Frozen repository child launch regressions

Run the focused standalone unit selection outside the retired Python suite:

```sh
python -B -m unittest scripts.test_repository_helpers -v
python -c "import runpy; runpy.run_path('packaging/verify_manifest_notices.py')['python_spec_sources']()"
```

The first observes both real Popen argv boundaries in source/simulated-frozen
mode, executes both fixed child entries through daemon and CLI source launches,
rejects unknown names/paths and malformed child arguments, and checks source
Python import isolation plus stdlib-only Git dispatch and its exact resource
limits. It also simulates Darwin rejecting AS caps through both real child
entries, checks inherited AS with all remaining limits applied, and injects
selected-limit failures to require fatal refusal before child work. Linux's
real AS assertions remain. The second runs the existing packaging assertion over
both shipping Analysis inputs. Neither freezes an app or proves packaged Mac
execution. No existing native probe suite exercises repository object children;
that proof remains with the manager's packaged-app check. Required CI remains
lint/static only; no test/build trigger is added.

Founder THR-291 seq659 slice 3 uses standard per-case JUnit and explicit
failure-only trace/screenshot/log artifacts with GitHub default retention.
The Python3.14 baseline lane must report the exact70 once. Both launcher
diagnostics and all setup/cleanup checks must pass. Health checks reports and identity only; former
aggregate product predicates run privately in-lane before data deletion.
Controller SQL/state JSON and completed-case publication are removed. Product
readers use in-memory observations; ordinary controller JUnit and process pins
are the launcher handoff. Safe denial cases continue after no-effects checks;
unsafe dependents report prerequisite ERROR, with no reset/retry. The strict
same-runtime E05→E07 checkpoint/closure/full50s admission and first cause remain;
E05 failure stays red even if E07 passes. E04 content failures affect its six
cases, with explicit prerequisite ERRORs for the dependent E07 reader; unrelated
E02/E03/E06/Pause results remain independent. E04 observer ordering and full
barrier coverage replace its hard 1s thread-gap cap. E07 uses a 250ms full-frame/
start-interval cap (formerly 50ms), at least five samples, first at entry and
last at/after the full 1s window end. Every per-sample product assertion and
original deadline remains. Both PASS and FAIL now carry timing JSON in the first
E04/E07 product testcase's `system-out` in the uploaded `e2e-3.14`
`junit.xml`, including after the launcher merges the controller report. E04
records sample count, min/max/p95 gaps and observer/barrier coverage endpoints;
E07 records frame count, min/max/p95 start intervals, maximum frame duration
and first/last offsets against window entry/end. Values use seconds and
nearest-rank p95 (`ceil(0.95 * n)`); unreached measurements are null and partial
failed windows retain available timings. Health permits this diagnostic output
and continues to reject every failure/error/skip. No numeric bound changes;
future green artifacts supply data for evaluating the existing limits.
Historical run42501816137 timing attribution is unresolved from its artifacts.
Failure capture precedes E05 teardown.
The bounded Owned registration-error and E07 closure-failure diagnostics now
travel in existing JUnit `system-out` in the Python3.14 lane. They retain safe
PID/generation/state/parent and cgroup metadata, observer error/stop clocks and
recent reap receipts. Observer snapshots also retain the first exception/stack
(last8192 characters, explicit truncation); its JUnit diagnostic is emitted even
without a registration error, so cleanup failure cannot discard that cause.
See [the current reporting contract](../../e2e/README.md#current-reporting-contract--slice-3-of-3-thr-291-seq659)
for caps, race/truncation limits and the artifact location. Environment/argv
contents are excluded. Diagnostic stat and closure recording re-raise TimeoutError
and RuntimeError unchanged, including controller alarms/interruptions; closure
recording also re-raises when the controller is marked interrupted. Other optional
metadata/formatting failures stay best-effort; failure-only recording preserves
its existing outgoing cause. Environment EACCES is accepted only for a freshly
rechecked same-generation zombie with unchanged parent, independently proven by
that parent's already-owned generation (or original launcher), bracketed around
a second child generation/state/parent check. It registers an exited descendant
for the existing reaper, without inventing a marker. Unknown parents, non-zombies,
generation/parent changes and other denied reads still fail closed. Reap custody,
live E07 tree assertions, actual generation-absence closure and deadlines remain.
Historical observer180.896 failure in run42609202490 is unrecoverable from its
artifacts; neither its cause nor a subsequent hosted pass is claimed. Former
optional ownership/export protocols remain removed; real cleanup is mandatory.
Browser/transport original-body archives, framing/segment hashes and publication
member/byte/fact budgets are removed. Actual Playwright Response JSON supplies
E05 browser/public/DOM equality. The native HTTP/SSE forwarding and GET-owner
shutdown/physical closure checks remain. Thread providers scrub their known token
literals without an export-context protocol. No SQL/state upload, receipt/hash/
ownership publisher or publication budgets remain. Operational480/240/720/60/900 bounds and product output caps stay.
Cached native Requests need no new relay record. Only incidental GETs with an
exact native navigation-abort terminal and a later committed document may lack
a body; selected views and every other required Response still fail if missing.
Early aborts are retained until their actual worker owns shutdown. Admission
reads accepted state and product checkpoints rather than comparing copied
dictionaries. Failure diagnostics require a nonempty trace ZIP and screenshot
PNG, accepting `threads.zip` and existing E05 view screenshots without requiring
an extra `main.zip` or closed-page recapture.
An ordinary returned Playwright body-read error names the query-free path,
status, method and selected-view/sweep role. It leaves failure screenshots and
standard trace teardown available only for a completed bridge task, no latched
owned listener fault, healthy dispatcher/connection, unexpired original end and uninterrupted controller.
Native deadlines, closed-target subclasses, listener faults and ownership
uncertainty retain poisoned-state teardown refusal. Owned page/context and raw
navigation callbacks latch faults before a later API call can clear Playwright's
transient connection error; that provenance is never reset. All sweep Responses
remain required by the independent content reader; no browser JSON is substituted or
excluded. Every deliberate thread document navigation first drains required
Response bodies and known in-flight required Requests within the original end,
so navigation cannot overtake their body RPCs. The final sweep remains strict.
E05 drains the final C view and parks the same page on the existing same-origin
health JSON document, waiting for departing reads to close before N/D CLI work.
C's SSE owners therefore settle within their original deadline. The same
page/context returns for the D view; all three content/DOM views remain required.
The final body sweep and context/proxy closure run before final SQL, witness and
metrics snapshots, all inside the unchanged final4 allowance. Every transport
error remains red, with zero live workers/listener/connections required. No
numeric bound changes or GET-owner deadline extensions are made.
E07 selects two consecutive complete equal cancellation frames and exact host
projections before freezing, inside the original phase deadline, retaining all
candidates and every later immutability check. E05 identity/cardinality errors
include the actual and expected finite projection fields with unchanged predicates.
Missing E07 admission reports an ordinary prerequisite failure.
E05 selects delivered message articles by their direct header and `.gl-prose`,
without waiting away held typing indicators. Exact count/content assertions
remain. E07 checks exact first48/first53 membership/count while preserving the
frozen completion order plus its suffix; manifest/JUnit order stays unchanged.
Ordinary relay failure messages retain safe request/path/operation/original-time
attribution. Only one unambiguous native `net::ERR_ABORTED` GET can excuse a
downstream write/flush BrokenPipe/ConnectionReset after complete finite upstream
I/O and clean owner teardown. Repeated targets, upstream/unjoined/ambiguous
failures and other exceptions remain red; physical closure and budgets still apply.
JUnit always uploads; missing reports fail. Known synthetic tokens receive literal
scrubbing in JUnit/logs/ZIP members. See [the current reporting contract](../../e2e/README.md#current-reporting-contract--slice-3-of-3-thr-291-seq659).
Historical records below preserve actual failures and holds; their removed
controller/launcher/export/collector/optional-diagnostic instructions are superseded, never current acceptance.


Founder makes automated PR/main merge CI **lint/static only**.
Required checks at the final PR head and exact merge on main are exactly
`Source Boundary Lint` and `Web Lint (Node 24)`, both unconditional with no
path applicability. The manager supplies these two names to `pr_ci_waiter`;
`pr_ci_merge` retains its independent review/QA, pinned-head and guarded-merge
contract. Freshly observed GitHub protection has empty required contexts/checks
and `strict=false`; source configuration is not external enforcement.

Default/`all` and `web` run only source boundary lint (all), Node24 colour scan,
ESLint and TypeScript `--noEmit` analysis, with locked `npm ci` setup.
The `all` target also prints an advisory for `${TMPDIR:-/tmp}` inode use.
Linux uses GNU `df -Pi` inode columns 2–5. macOS uses BSD columns 6–8
(`iused`, `ifree`, `%iused`), deriving total from used + free. At 90% it warns;
an unavailable/malformed measurement remains advisory and never fails CI or
authorizes cleanup. The parsing uses Apple Bash 3.2-compatible syntax.

Run the bounded, stdlib-only fixtures with
`python3 -B scripts/mac_native/suite_inode_telemetry.py`. They extract and run
only the shipping advisory function under `/bin/bash -euo pipefail`, with
test-side `df`/`uname` functions for GNU/BSD layouts, opposing block/inode
pressure, large totals, malformed output and unavailable commands. They do not
run the wrapper, Python units, integration or Product E2E. The native
`inode-telemetry` suite runs all 12 rows: these nine fixtures followed by
three real Mac `df` checks. See
`ci/jenkins/mac-native-probe/README.md`; Linux dispatcher output is SKIPPED.

The manual [S5 repo-refresh probe](../../ci/jenkins/mac-native-probe/README.md#s5-repository-refresh-probe)
drives real Darwin Git refresh and native preparation in private scratch using
the existing locked 18 bootstrap wheels. Linux emits skipped JSON. Native Jenkins
and frozen-app acceptance remain separate; local lint is not native evidence.

The manual [packaging toolchain preflight](../../ci/jenkins/mac-native-probe/README.md#packaging-toolchain-preflight-thr-346-msg86-option-b--task-15955)
uses `SUITE=toolchain` to provision exact SHA256-pinned uv 0.12.21/Node 24.19.0
LTS + bundled npm and Go 1.23.12 only in job scratch, with process-local PATH and caches.
The source pins and bounded provisioner run at SOURCE_SHA. Preflight requires
exact scratch uv/Node/Go paths and versions. GOROOT/GOPATH/Go caches are private,
GOTOOLCHAIN=local, GOFLAGS unchanged. The freezer hash-installs its full build-only
backend closure before building the editable root without backend isolation;
runtime manifests/uv.lock remain unchanged. Newer Go compatibility remains unestablished.
The reviewed template has 90min/256MiB per file; live application belongs to the
manager. Build 23 at PR1485 head `5b66b30` proved source-toolchain readiness
(uv0.12.21, Node24.19.0/npm, Go1.23.12, Swift6.3.2, Xcode26.5, Python3).
Build19's curl28 remains historical failure evidence. Packaged execution, signing
and host login remain unverified.
Per-origin curl diagnostics include byte deltas/elapsed time after deadline kills.
Official Go attempts use remaining time with small fallback reserves and resume
the same pinned partial within unchanged 90s/artifact and 240s total bounds;
a bad final hash deletes the file and refuses extraction. These and non-gating
executor CLI version/exit-only auth status (isolated HOME, host login unverified)
are source probe observations, not packaged proof. Portable parsing/checksum/PATH,
transfer-diagnostic and tool-evidence checks run with
`python3 -B -m unittest scripts.mac_native.test_toolchain scripts.mac_native.test_provisioning -v`.
This focused manual venue remains outside retired Python units and required
lint/static CI. The separate `SUITE=packaged` checks a scratch-installed app;
see the [suite contract](../../ci/jenkins/mac-native-probe/README.md#packaged-app-observation).
The removed portable harness covered the relocated PYZ census data
path, lazy libproc loading without `ctypes.util`, a real Linux process-group
probe with empty PATH, session PID/start identity and private-group predicates,
bounded/redacted backend refusal retention, and refusal before session launch
with mandatory finalization. The synthetic bundle fixture never executed a Mac
binary. Native libproc/sysctl, frozen Darwin selection and packaged teardown are
NOT RUN on Linux. Survivor snapshots retain state and second-resolution
`ps lstart`; missing evidence fails rather than implying no leftovers.
The real `suite.run` fixture also covered marker timeout, malformed/invalid marker,
and descendants surviving daemon shutdown in private groups or after group escape.
It checked that unavailable or changed daemon ancestry remains UNKNOWN, even after
a later empty census; no Mac binary or provider was executed.

The removed harness also drove the real census parser, child command runner,
`run`, verified ZIP retention and EXIT collector with SYNTHETIC source-derived
macOS rows (including Apple's documented `?` state) and malformed rows. It checked
sampling/final census failure, actual child exit/output retention, timeout group
kill/reap, initial refusal and same/later-step failure. No captured raw ps rows
were found in builds 34–37 or THR104/MEM531 evidence. Rejections retain up to 16
rows of 512 escaped bytes plus total counts/line indices/reasons and full
escaped-row byte lengths/SHA256, without argv or environment. Finalization
empties later row copies with `report_truncated: true` as needed to fit the
serialized report in 58,000 bytes, protecting the first bounded exact row per
distinct payload digest independently of report dict order and preserving
every snapshot's UNKNOWN status/metadata under the unchanged report/collector
caps. The maximum-row regression drove both repeated and distinct SYNTHETIC
16×512-byte payloads through initial-daemon, post-cancel and late step-6 helper
failures and teardown snapshots into the real collector CLI. It checked all
distinct first-row prefixes, including the earliest helper payload stored after
a later failing step result, plus the build/command results and verified ZIP
after scratch removal. No six-field redaction is applied. See the
[packaged evidence contract](../../ci/jenkins/mac-native-probe/README.md#packaged-app-observation)
for `census_error`, `command_result`, `command_result_key`, `build_output` and
`retained_product`. A census failure keeps the child result and fails the step;
a partial census never proves process absence. Empty comm remains unsupported.

The removed portable packaged tests also exercised HTTP error metadata, malformed JSON,
readiness diagnostics and workspace-only ZIP retention through the unchanged
Jenkins EXIT trap. They used synthetic HTTP/filesystem fixtures. An explicitly
authorized Linux source-daemon rehearsal can additionally import the suite's
`Api`, `health_and_web` and `connect_deterministic` request code with private
HOME/daemon-home/runtime/cache/temp and freshly built web assets. Check the
suite's exact agent/task/cancel/audit payloads and subsequent field accesses,
and retain per-call HTTP statuses/shapes as task evidence. This is a separate
manual rehearsal, outside `all`, the retired Python units, general integration
and Product E2E. It does not execute frozen cleanup entries, AppKit, ditto or a
frozen binary, and cannot establish packaged/native acceptance.

Behavioral tests and builds are outside all/pre-push/required merge checks.
Normal hooks stay enabled; never bypass hooks or the guarded worktree.
Independent full code review and scoped QA remain mandatory. Static checks
cannot establish lifecycle, callback, browser or platform correctness;
behavioral regressions can be detected only later when their coverage executes.

Focused launcher-timing observation: run
`bash scripts/test-daemon-startup-timing.sh` locally with the frozen Python3.14
environment. This standalone shell check observes the actual timing log helpers
and serving partition with only the ASGI/listener return isolated, the real
`python -m runtime.daemon` entry refusing a temporary file as daemon home before
any initialization, and the real launcher with an immediately exiting uv stub.
The serving fixture uses the daemon's default `_workflow_bootstrap=None`, so
ordinary startup timing includes no workflow upgrade interval. This fixture
does not measure whole-daemon startup or establish safe copied-runtime launch:
normal startup starts task workers and schedulers even with an isolated daemon
home. Use read-only function timings when existing configuration cannot meet
a measurement's no-session, no-job and no-external-call constraints.
It covers present/absent/malformed and out-of-range timestamp inputs, unchanged
backend fields, pre-import clock placement and Bash's portable clock fallback.
It starts no serving daemon or worker, adds no CI trigger/check, and does not
restore the retired Python unit selection or execute general integration/E2E.

### Scoped admission evidence (D2, THR-416)

The focused standalone script drives real AdmissionController, ResidueAccountant
and HostCleanupRecovery objects with private SQLite/spool state. Only native
observation and explicit persistence failures are synthetic; eligibility is real.
It covers #2047 bind retirement/generation, #2034 pending original publication,
#1944 independent sample and durable predecessor veto, host unknowns, the scope
matrix/shared survivors/global threshold, eligible FIFO/cancel/shutdown/races,
and scoped Health episodes/public redaction/overflow/busy observers.
The known-held-org regression includes a persisted mismatched native observation,
fresh proof before per-record narrowing, actual unrelated leases, unknown-host
and unaccounted-inventory controls. The copy-observer case verifies public count
and registered-reason export without identities, including unavailable reads.

```bash
PYTHONPATH=$PWD uv run --frozen pytest scripts/test_scoped_admission.py -v --tb=short
PYTHONPATH=$PWD uv run --frozen pytest scripts/test_host_supervisor_outcomes.py -v --tb=short
```

These commands add no required CI lane and do not restore retired Python or Web
unit suites. Native containment and restart-on-copy QA remain separate evidence;
this synthetic venue does not establish either. Apply the test-authoring gate to
changes, including intended failure, exact restoration and passing evidence.

### Bounded Health history observation

The same disposable SQLite/ASGI venue has focused persistence/history and
read-only evidence coverage (no daemon lifespan, listeners, providers, native
census or live DB):

```bash
PYTHONPATH=$PWD uv run --frozen pytest scripts/test_metrics_history.py scripts/test_host_supervisor_outcomes.py -q --tb=short
HEALTH_LEGACY_ROWS=43200 PYTHONPATH=$PWD uv run --frozen pytest scripts/test_metrics_history.py -q --tb=short -s -k history_legacy_cost
```

The first command checks DST fall-back and half-open boundaries, sampled maxima,
null gaps and minute-slot coverage, mixed/adjacent restart epochs, atomic <=16KiB
aggregate persistence, idempotent/no-boot-backfill migration, bounded conversion,
invalid legacy JSON without rewriting it, authenticated history compatibility,
50-item pinned receipt pages and eviction, history raw/bucketed compatibility,
no retired launch response fields, and upgrade inserts with old scalar columns.
The supervisor keeper drives `HostSessionSupervisor.run` for success, spawn
failure, 429 retry and cancellation before/after start, preserving start callbacks
and outcomes while recording no Health launch rows. These standalone scripts
use disposable data; no retired `tests/` units are imported.

The existing browser harness also supports withdrawal/compatibility evidence:
`TMPDIR=/tmp node web/scripts/w4a-browser-evidence.mjs --slice health-trends --ht-case HT-REMOVAL --dist web/dist --out <task-output>/browser --head <head>`.
It uses the ordinary production bundle, a synthetic older-daemon payload with
extra launch fields, obsolete bookmarked/restored drawer states, Cleanup's
host_residue source, and eight locale/theme/viewport combinations. The short
exclusive browser profile directory avoids Unix singleton socket path limits;
no live daemon is accessed. This adds no CI trigger or Product E2E invocation.

The standalone history cases extend the same fixtures for C1-C4 FIFO/capacity,
R1-R16 uptime comparison/negative/pending/ordering/older-writer/concurrency and
rollback contracts. They create old schemas and projections using pinned base
owners in a separate sequential process, never a daemon. The browser slice
also accepts `--ht-case HT-PR2` for the eight locale/theme/viewport combinations
of capacity, inferred inspector and all method badges, plus old, pending,
unknown, loading, empty, unavailable and denied payloads. `HT-CONTRAST` isolates
base/candidate measurements. Create an exclusive short profile root with
`mktemp -d /tmp/hr-TASK-XXXXXX`, mode 0700, set that invocation's TMPDIR to it,
and remove only it after the runner reaps Chrome. All DB data stays in task-tmp.

The second command creates **43,200** oversized approximately **49 KiB** legacy
JSON rows without boot IDs but with valid uptime, using the old schema and
half-population scalar projection. It checks free disk first, hashes retained
JSON, and records actual min/max row and total payload bytes, base SHA/runtime,
startup time, host load and conversion populations. Run as a durable job with
no own build/lint/browser workload concurrently. Every filling read (including
first and final), then **100 settled reads**, includes JSONResponse
serialization at 400 buckets/20 series. Separate distributions retain every
duration, response byte count, examined-row count and pending status, with p95
by linear interpolation at `(n-1)*0.95`, maximum times/bytes and PASS/MISS
against <=500ms and <=1MiB. `HEALTH_COST_REPORT=/absolute/task-output/cost.json`
optionally retains the small measurement record. Seeding warms OS page cache:
this is cold evidence/projection, not cold disk. The fixture and its sidecars
are deleted in `finally`. No live DB copy, VACUUM, ad hoc Product E2E or CI
test/build trigger is added.
Any D3 miss remains a miss. Run this full cost measurement through a durable
job and inspect the actual result receipt. Required CI remains lint/static only.

The existing startup driver below also measures format 3 persisted bytes. Its
reference excludes the maintainer and two Health evidence routes. The exact
reference/current counts are now 302/305: P14/P15/P17/P18 removed 23 labels and
PR1990 added two secret-read labels. The pre-cleanup counts were 323/326.

### Current metrics freshness and cost observation

The same `bash scripts/test-daemon-startup-timing.sh` disposable venue extends
the real metrics route/store cases with named `source_clocks`, `loop_boundaries`,
`boot_epochs`, `host_sources`, and `persistence_outcomes` observations. It drives
refresh without renewing HTTP/loop/cached-probe evidence; failed global reads;
duration-aware equality/strict lateness; missing loop timestamps; same-process
and separate-process epochs; public-health shape; stopped persistence with a
working live route; append/prune failure containment and recovery. Fixed clocks
are test-side only. Native probes and serving listeners are not executed.

Its `METRICS COST` JSON records uncompressed Starlette JSONResponse bytes and
wall collection milliseconds around the actual route/composer (serialization
excluded from collection time). The fixture uses six private SQLite org DBs,
8,000 nonterminal tasks, 4,134 running jobs plus non-running jobs, all registered
route-template/method labels plus standard-method error/unmatched labels, full
1,024-sample HTTP rings, 64 retained receipts and the real supervisor with an
inert cached passthrough capability report. Five warm-ups precede 100
measurements; p95 uses linear interpolation at index `0.95*(100-1)` of sorted
durations. Each target reports PASS or MISS independently (≤131072 bytes and
≤100ms); measurements are workload-specific, never an SLA or native-platform
acceptance. This remains outside required CI and adds no E2E trigger.

Health P3 extends this same driver with `exclusive_workload_states` and
`cached_job_states`: independently counted SQLite populations, all eight task
states, authoritative carriers versus name-only guesses, held/missing/cyclic
ancestry, conflicting sessions, 73-job live/unknown reconciliation, cold cache,
45s equality and stale refresh, failed/unsupported/over-limit probes and
in-flight invalidation. Only the existing native fence-observer seam is
synthetic; no live machine census or new production test hook is used.
The 302-route-label reference is measured first; a second measurement includes
the custom-skill maintainer and two Health evidence routes (305 labels).
Both retain the same six-org/task/job/ring/receipt fixture and target definitions.

The same schema-load venue accepts `--trace-custody` on Python3.12/3.14 for
A0b-2's composed native trace ownership, registration order, repeated cached and
cursor/script delivery, equal callbacks, BaseException/failed-native-cleanup
restoration, sticky observer failures, real rolled-back main/TEMP DDL and
assigning/restored configuration. Outer instrumentation registers through
`Database.observe_trace` on the SQL thread so it composes with the actual load
observer. The copied-context thread probe checks exclusion while the load
holds the lock and full foreign-key validation after release. These
focused cases use real SQLite and the legacy complete reader; they do not certify
the entire sequential owner/ledger matrix or production-size timing. The [goal-end pass](#goal-end-workflow-schema-pass) includes trace custody.

The same venue accepts `--sequential-reuse` on both runtimes for actual installed
sequential fixtures (`--sequential-load` selects only its real first/next load
table). It observes ten same-load reads, all three production target owners, real first/next OrgState loads with a prepared Pause journal, cumulative
retained charges/exhaustion, native acquisition/exit races, repeated restored
main/TEMP DDL, configuration changes, public/policy/execution/lifetime exclusions,
observer failure, deadline/BaseException cleanup and replaced-file refusal.
Assertions compare real native whole-FK statements, original counters and
public-reader refusal categories. No success-stub validator or fabricated epoch.
The initial native-limit cases reopen the private fresh-v2 database before
lowering limits, so setup's cached statements cannot affect SQL preparation.
Exact refusal comparisons, zero hits, no certificate and snapshot cleanup remain required.
These focused cases do not replace the entire v3 corruption/fault matrix or
current-data writable sizing. Use the [goal-end pass](#goal-end-workflow-schema-pass) and run local_ci all
as a separate exact-clean-head durable job. Required hosted checks remain lint/static only.

I2 extends the same keeper: `--sequential-load` observes native SQL from before
Database construction through real recovery, projection, profile reconciliation
and all currently eligible selectors, including auxiliary/reference connections.
Each complete candidate executes one whole FK check and one native
metadata-result scan. The retired Coding queued-result scan is removed with
its operational reader. The separate `workflow_task_results` metadata scan is
also observed by its exact table and connection. `--sequential-freshness` selects
the retained freshness, cumulative-counter, refusal and transaction-custody table
plus these load cases, without the separate fault/corruption matrices.
After external ownership/schema repair, its complete-outcome comparison uses
the explicit startup reader, including the retained ledger, while still requiring
changed data_version, unchanged total_changes and fresh validation without a hit.
For short focused runs, `--retained-corruption-phase=first`, `=local`, `=external`
and `=uncommitted` partition the same retained corruption table into its four
original phases; running all four covers the unchanged full table.

`--i2-cutover` selects C1 enable_requested, C2 compatibility_verified,
C3 disable_requested, C4 draining and C5 drained. Real requests/advances create
the history; test-side interruption happens after real commits. Public reads,
cold recovery, repeated request replay, stale generation/conflict refusal and
downgrade keep their original event identities. `--i2-native` selects N1 absent
native creation, N2 exact-old retrofit source/target/postcommit and N3 T2 reopen,
including typed parent/nonempty-child/gapped-rowid preservation and actual
COMMIT/ROLLBACK refusal/uncertainty. The full selection includes both tables.
These are private schema-venue cases, with no physical SQL on load, production
seam, new CI lane or operating qualification. Use the existing
`WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh` command
with the named selector, and repeat with 3.14.

`--sequential-faults` selects the same venue's added sequential metadata-denial,
native configuration/limit/factory, restored main/TEMP CREATE/DROP and wrong
connection/org/transaction ownership tables, borrowed-source/target acquisition
and pinned-snapshot races, native writer fencing and borrowed/changed-target
deadline expiry. It compares actual complete-reader
outcomes, forbids uncertified hits and preserves caller transactions. Named
assertion failures accumulate and fail the selection; no failed case is skipped.
Complete-outcome equality includes the retained inventory ledger: metadata
denial, restored/changed native configuration, autocommit True and additional
attachment reads compare the explicit startup mode introduced by #2028. Valid
borrowed writer-fence/pinned-snapshot hits compare their primed startup inventory;
autocommit False keeps the ordinary caller-transaction fallback. Expected-value
reference calls pass `settle_records` explicitly: True with startup accounting,
False for public/caller-transaction fallbacks and refusal comparisons. The
corruption matrix uses True only for eligible physical-corruption startup reads.
No ledger field is excluded from equality.
The full selection and `--sequential-reuse` include these tables. They do not
replace nonempty family-corruption coverage. `--sequential-sql-exhaustion` selects
twelve cases from the same fault keeper, covering the original A/B/C 2M and L 32M
SQL meters on first reads, changed sources and changed caller-owned targets.
A, C and L run extra recursive SQLite work inside their native progress contexts.
For B the test measures that query on a private SQLite connection and adds its
step count to a copy of the literal reference. The real reference charge replays
the work against the original B allowance, leaving the cached value intact.
No budget counter is preset and no limit or deadline changes. Each interruption
must retain the original allowance and limit-plus-1000-step attribution, exactly
match the public complete-reader refusal, clear the certificate and preserve
native transaction ownership. Full, reuse and fault selections include them.
The deadline table additionally advances a deterministic test clock at native
entry, full FK work and snapshot release, on first reads, primed sources
and changed targets. It requires the public reader's exact refusal chain and
original causal deadline allowance, with no expired certificate or owned
transaction left behind. Release races commit real WAL corruption immediately
before and after the owned rollback, and after caller-owned source/target
COMMIT and ROLLBACK. The next observation must revalidate; caller transactions
remain caller-owned. These cases do not change a deadline or SQL allowance.
The native configuration table also changes and restores journal/locking mode,
synchronous and temp-store settings. Both Python autocommit modes compare the
complete reader's outcome and transaction ownership before restoring legacy
control. Attachment cases exercise an additional native database, restored
ATTACH/DETACH and a privately moved or dangling main path; they require fresh
validation or the explicit attachment-change refusal without a cached hit.
The same keeper checks PRAGMA settings restored before any intervening read,
transactions opened
before the load observer (reader, pinned reader, writer and savepoint; source
and target) and an initially unavailable main-file identity. Unknown intervals
remain uncertified, preserve the caller's transaction and use the public complete
reader's exact outcome. Restoration starts a new complete fact.
Metadata denials cover both the initial read and an already primed owner. Two
denied attempts must match the public complete reader; removing the denial
requires a new complete integrity read. Initial native SQL-length/column limits
likewise preserve the exact refusal and recover through fresh validation after
restoration, without a certificate, hit or owned-transaction leak.
`--retained-corruption` selects the corruption table's nonempty Pause journal,
naming owner/claim and terminal team-move row/audit cases. The real storage
owners prepare synthetic private history; first-read, between-use local/external
commits and uncommitted writes must produce the exact public complete-reader
semantic refusal,
without exhaustion, a certificate hit or transaction leakage. No human admission,
domain move or native settlement is claimed. The full venue,
`--sequential-reuse` and `--sequential-corruption` include these rows. Retained
uncommitted cases preserve the caller transaction and require a fresh complete
read after rollback.

`--dormant-source-corruption` selects nine retained immutable source cases
(document and dormant Coding seed) in all four original phases. The fixture
contains no old operational graph or registration writer. Complete and load
readers must agree on canonical bytes/digests, storage classes, draft/version
pins and equality, identity/version links and current pointers. The generic
refusal category is `workflow_source_data_corrupt`; no old release grammar is
replayed. Transaction custody, certificate invalidation and fresh validation
after rollback keep their original assertions.

Old document graph and Coding setup/import/mapping/source/start reconstruction
matrices and their private fixtures retire with the detached P20/P21 readers.
Only those retired operational protocols lose their tests. Current schema,
metadata, source/index/FK/native/physical, budget and non-workflow cases stay.
I2-C6 keeps the public complete/cutover refusal on positive retired operational
data and unchanged durable bytes/history. Current selected/complete readers,
Start recognition, completion-audit comparison, mixed cancellation and original
A/C/retained ledgers remain independently covered by their existing groups.

`--sequential-uncommitted` selects the preceding sequential definition/settings/
pin/native/mark/output/schema/index/FK rows inside explicit caller transactions,
including restored triggers and rollback followed by a fresh complete read.
Full, `--sequential-reuse` and `--sequential-corruption` include both additions.
`--physical-corruption` selects two native index-content inconsistencies from
that same table: a missing entry after an unindexed update, and a surplus entry
after an unindexed delete. Private fixture preparation restores the exact index
schema entry before reading. In all four phases the explicit I1 full checker
refuses both with failed/full_integrity_not_ok, while logical wrapper and public
complete readers agree on the retained result and preserve native transaction
custody. This records I2's loss of load-time physical-only defect detection.
The retained inventory includes its accounting ledger. Following PR #2028's
startup settlement contract, the direct-reader oracle uses startup accounting
for the first, between-local and between-external phases; the caller-owned
uncommitted transaction keeps cumulative accounting through the ordinary fallback.
The complete inventory equality, both physical refusals and transaction checks
remain required in every phase.
Uncommitted rollback restores the index/table relationship and requires a fresh
complete check. Full, `--sequential-reuse` and `--sequential-corruption` include
these cases. No live database, raw page write or production hook is involved.
For A0b-2's capacity disposition, see the [storage contract](../agent-guides/contracts/reusable-workflows.md#retained-storage-and-preservation-after-cleanup-b):
installed happyranch's default FIRST/attempted NEXT is recorded as expected
refusal with zero changes/certificate/observer leaks and an original-base
comparison; its successful capacity gate moves to I2. All caps/checks remain.

### S9 reader parity keepers

Pending-layout checks use the existing private schema venue on Python3.14:

```bash
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --pr2-layout=compatibility
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --pr2-layout=triggers
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --pr2-layout=rollback
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --pr2-layout=corruption
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --pr2-layout=readers
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --pr2-layout=plans
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --pr2-layout=metadata-limit
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --pr2-classic --pr2-layout=metadata-limit
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --pr2-classic --fresh-catalog=registration
```

`--pr2-classic` selects the frozen pre-pending creation input for the same
existing selector; it changes no production reader. Canonical fresh assertions
compare the corresponding complete independent reference, and snapshots retain
all typed cells with the pending composite key in place of its nonexistent
rowid. Compatibility compares genuine old/new business answers and retained
operational refusals, with no automatic upgrade. Corruption checks missing/extra/
altered objects and both key differences, including one missing plus one extra
key at equal counts. Plans record exact VM steps and projected bytes at several
sizes, positive and empty compatibility answers and sparse/empty pending answers
through 100,000 notifications. Bulk rows are SQL-valid query inputs only, never
passed to replay, operations or load. They do not prove flat operation cost.
`metadata-limit` asserts 32 real batches finish and are consumed without hidden
metadata exhaustion on the eligible run reader. On the classic fixture before #2256,
Start 14 exhausted 32,768 units during native metadata recognition and returned
`workflow_coding_data_unsupported: task_results.decision_json; complete family reader required`.
Reusing verified finished history lets Starts 14 and 15 complete. Start 16 now
reaches the post-insert cancellation reserve. Only 3,778 of 4,096 work units
fit after 61,758. The check requires `workflow_seq_read_work_exhausted` with its
original `ReadExhaustion`, rollback to writer entry without dispatch, and all
15 completed runs and consumed notices readable after reopen. These counts
describe the fixture. Product limits and admission guarantees are unchanged.
Fresh initialization creates the pending layout. Existing classic orgs stay
on the classic layout and currently have no supported upgrade path to pending.
The [goal-end pass](#goal-end-workflow-schema-pass) and local CI use durable jobs.
This focused check authorizes no full schema run, retired Python unit suite or ad hoc Product E2E.

Use the existing commands, with frozen Python3.14:

```bash
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --bounded-acquisition
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --sequential-freshness
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --s8b=legacy_replay
```

S9 `generic_acquisition` / `legacy_budget_equality` extend A0's existing native
acquisition keeper with retained `_Budget` and generic `_ReadBudget` variants.
Two real acquisitions preserve fixed native values and nonzero original counters;
a refused third acquisition withholds the whole payload, charges the rejected
candidate and preserves the caller transaction. Expected final bytes/rows/work
are independently fixed at `(29, 5, 20)`. The existing freshness keeper owns
complete retained projection/reuse, original cumulative exhaustion and exact
public-reader refusals; S8b `legacy_replay` owns original @1 history selection.

Four authoring answers for both added ledger variants: (1) observable native
projection, cumulative charges, withheld refused payload and cursor/transaction
custody; (2) a realistic double candidate charge fails the fixed-counter
assertions; (3) existing A0 rows use only the retained budget, while complete
freshness tests do not isolate this generic/retained acquisition comparison;
(4) no production export, flag, wrapper or other test-only seam is added.
The PR records attributable RED, byte-exact production restoration and GREEN.

`full_consumer_scan` is a source audit of current/versioned history consumers,
not behavioral proof. S9 explicitly defers naming extraction because its full
generic consumer migration exceeds the closed set. No extraction identity test
or new verifier/venue is introduced; the retired v1 campaign formerly kept its
original bounded legacy-read responsibility unchanged. The manager owns
the [goal-end pass](#goal-end-workflow-schema-pass) at the final reviewed head. Local
Source Boundary Lint and Node24 Web static equivalents remain required; no
retired Python units, general integration or ad hoc Product E2E is implied.

### A0b-2 requirement-to-case map (v3 section 4 and F1)

This map identifies assertions in `scripts/test-workflow-schema-load.sh`; it is
an implementation inventory. Exact-head command receipts, intended failures,
byte-exact restoration, runtime identities and capacity results belong in the PR.
A named assertion is not an execution claim. The existing four corruption phases
are `first`, `between local`, `between external`, and `between uncommitted`.
Every row compares the entire original public-reader refusal chain, excludes
exhaustion, forbids hits/partial certificates, checks external local-counter
identity, preserves caller transaction ownership and requires a fresh read after
uncommitted rollback.

| v3 row / every required variant | Named assertion or applicability |
| --- | --- |
| 1: all ten real load calls; uncached control; unchanged candidate | `actual sequential OrgState.load: uncached control ten whole-FK/domain reads`; actual `first`/`next` assert ten discriminator calls, respectively 2/1 complete reads and 8/9 hits. `sequential ledger: ten reads, import once, unchanged target, changed target and rollback` independently asserts 1 complete + 9 hits. |
| 1: genuine intervening writes; three original targets | Actual first load retains the prepared-to-unknown Pause journal, never a preseeded restoration. `sequential targets: cutover/ownership/naming` and the ledger assert unchanged source/target reuse, changed target debit and rollback invalidation. |
| 1: retained installed/pre-install images, whole walls/profile/selector | Same-private-image writable FIRST/genuine NEXT sizing remains a separate exact-head receipt. Installed primary successful FIRST/NEXT/Pause/all-org-tail is NOT APPLICABLE to A0b-2 acceptance under the capacity ruling: **EXPECTED REFUSAL - part 1 retained until I2**, zero changes/certificate/observer leaks; original-base observation is retained once, never repeated. Successful primary/tail acceptance belongs to I2. Other orgs must return on both runtimes. |
| 2: committed local UPDATE; uncommitted UPDATE; next source/target | Every corruption-table row's local/uncommitted phases; `sequential corruption: local exact fresh refusal`; ledger's changed source/target counters. These use real native writes and semantic refusals, not timeouts. |
| 2: rollback cannot resurrect a certificate | Per-row `rollback resurrected a certificate` assertion plus ledger `rollback resurrected old sequential certificate`; caller transaction survives the refused read. |
| 3: two native connections; invalid mark; invalid schema; fixed local counter and changed data_version | Every external corruption phase plus `sequential external restore: mark/schema` explicitly observes both independent counters before/after the external commit and compares exact semantic refusal with the original complete path. |
| 3: restore followed by a new complete read | `sequential external restore: mark/schema` observes another data_version change, unchanged total_changes, zero hits and one wrapped plus one independent complete FK/domain check after restoration. |
| 4: CREATE+ROLLBACK twice; cached/repeated SQL; comment prefix; main/TEMP; connection/cursor/executescript | `legacy observer: repeated rolled-back DDL` and `sequential observer: ... cached rolled-back DDL`, each main/TEMP x connection/cursor/script x two repeats, assert restored bookends and another full read. Trace custody `ordered cached cursor and executescript delivery` establishes delivery order. |
| 4: CREATE/DROP with restored cookies | `sequential restored CREATE/DROP: main/temp connection/cursor/script` asserts bookend equality and full read; execution-time observation prevents a cookie-only hit. |
| 5: before pin; after rollback; owned snapshot entry/exit | `sequential snapshot race: BEGIN/ROLLBACK`; `sequential release race: owned before ROLLBACK/owned after ROLLBACK` compare fresh actual-snapshot outcomes, clear the certificate and preserve ownership. |
| 5: borrowed BEGIN target and BEGIN IMMEDIATE source | `sequential borrowed race: source acquisition/source writer fence/target acquisition/target pinned snapshot`; the real second connection either commits before the pin, remains outside the pinned snapshot, or receives the native writer-lock refusal. Explicit main-pin/order, fresh oracle, hit and transaction assertions prevent speculative reuse or theft. |
| 5: caller COMMIT/ROLLBACK; no retry/reset | `sequential release race: source COMMIT/source ROLLBACK/target COMMIT/target ROLLBACK`; `sequential borrowed deadline: source/target` and whole-deadline cases retain the original deadline/allowance and cleanup. |
| 6: different connection/org | `sequential ownership exclusion: wrong connection/wrong org` compares original complete outcomes and clears reuse. |
| 6: different thread/async execution; copied context after exit; new load; public path | `sequential exclusion: foreign thread/async task`; `sequential exclusion: inherited inactive context, fresh load and outside scope`; `sequential exclusion: public`. |
| 6: arbitrary active read/write/savepoint, known and predating observation | `sequential ownership exclusion: arbitrary source/arbitrary target/savepoint source`; `sequential unknown transaction ownership: preexisting ownership reader/pinned reader/writer/savepoint source/target`, twice each, preserves the caller's transaction and proves fresh validation after its release. |
| 6: default validator identity; nondefault/tightened/unaccounted/cumulative retained budgets | `sequential exclusion: validator policy/nondefault budget/unaccounted budget`; `sequential ledger` imports real retained work once, preserves unchanged target charges and doubles changed-target charges; `sequential exhaustion: original cumulative consumed/accepted_rows/traversed` compares the exact fresh-path counters and refusal category. |
| 6: replaced/unavailable attachment | `sequential attachment: replaced file refuses old descriptor`; `sequential attachment identity` main filename/inode/attached database variants; `sequential initial attachment unavailable` requires full FK/domain reads, public-reader agreement, zero certificates/hits and unchanged unknown identity before restoration and after restoration/replacement. |
| 7: every metadata observation denied initially/after certification | `sequential metadata denial: initial/primed` x data_version/schema_version/database_list/foreign_keys/defer_foreign_keys/read_uncommitted/writable_schema/ignore_check_constraints/recursive_triggers/trusted_schema/query_only/journal_mode/locking_mode/synchronous/temp_store. Each tests two attempts and restoration. |
| 7: changed schema/config/limits; FK OFF/deferred FK ON including restored settings | Corruption schema/index/FK rows, `sequential config identity` native config/SQL limit/row factory/text factory/isolation level and the listed pragmas; `sequential restored configuration` ten assignable settings; `sequential observer: restored query_only/defer_foreign_keys`; initial/native limit denial tables; autocommit and attachment identity tables. |
| 7: lost observer/classification/callback; sticky failure; cancellation/BaseException; primary and cleanup custody | Trace custody composition, independent exit order, equal callbacks, sticky ValueError/TraceAbort, failed cleanup preserving primary; `sequential observer failure: installation/delivery/classification/lost native slot`; `sequential BaseException: owned snapshot cleanup failure preserves primary and disables reuse`. `trace custody: CancelledError preserves primary, clears owner and restores outer observer` raises the actual asyncio cancellation class after a certified read; no production session or OS signal is launched. |
| 7: original deadline at acquisition/integrity/release and borrowed intervals | `sequential whole deadline: first/primed source/changed target` x entry/integrity/release; `sequential deadline: hit acquisition expiry preserves original deadline and cleanup`; `sequential borrowed deadline: source/target`, with exact causal allowance/deadline attribution. |
| 8: sequential definitions/settings/pins/marks/native references/output/schema/index/FK | `corruptions` table, all four phases, including integer-FK and mark/native/reference corruption; `physical missing index entry`/`physical surplus index entry` restore exact schema before the explicit I1 full checker refuses; logical readers retain the expected result under I2. |
| 8: retained Pause/move/name, dormant source and Coding import/setup | `retained_corruptions`, `dormant_source_corruptions`, `coding_import_corruptions`, `coding_setup_corruptions`; paired whole native/public outcomes, all four phases. |
| 8: retired document dispatch/submission/handoff/review/revision grammar | Removed with the P20 semantic validators. I2-C6 preserves public refusal and exact durable-row/cutover-history equality for unsupported positive operational data. Generic source/schema/index/FK/native and physical integrity cases remain. |
| 8: Coding mapping/settings; nonallocating source operation/capability/native ancestry/results | `coding_history_checks` names each predicate and original file:line; 106 role/settings plus 120 custody/source rows. The source fixture has a completed native source, nonempty ancestry and later result, original setup/custody mapping, root capability and refinement, original capture and ordered operations, with zero Coding runs. The complete baseline passes before mutation. |
| 8: Coding start/native attempt/event/return/cancellation queued-family predicates | NOT APPLICABLE where every positive complete baseline enrolls old queued-family tasks. coding_source_history.py:35-51 and coding_start_history.py:40-49/300-302 reconstruct 27 columns; :473-515 (task enrollment at :512-515) unconditionally enrolls the replayed task rows, including terminal states. workflow_coding_schema.py:603-630/690/701-703/750-751 compares all 30 actual columns. Fresh old starts are retired at sequential_release.py:77. Step20's original conflict records and the nonqueued cancelled-graph attempt show the former queued reader (retired by THR-336 cleanup B) returning the cancelled graph before the same exact full-row refusal. Nonallocating source rows above remain applicable. Native journal Coding owners require that graph at coding_native_history.py:889-917; ordinary retained cancellations require nonempty run anchors at _coding_cancellation_history.py:251-259. No standalone positive bypass exists. |
| 8: allocating C0/C1 and downstream P capability variants without a queued run | NOT APPLICABLE to the nonallocating complete source family: _coding_source_admission.py:73-75 explicitly requires source level and NULL issuer.result_id. Queued allocating/history predicates remain under the preceding step20 disposition. Direct-reader-only validity cannot replace a passing complete baseline. |
| 8: SQL/deadline/row/byte/traversal exhaustion at original caps | `sequential SQL exhaustion: A/B/C/L first/changed source/changed target` uses real VM work inside original 2M/32M meters; cumulative consumed/accepted_rows/traversed cases and the deadline cases above preserve exact original categories, counters and caller ownership. |
| 9: all native classes; nullable NULL; booleans/integer limits; finite/nonfinite REAL; UTF8/NUL/suffix | `gate_cases`: native-classes-NUL-multibyte, nullable-NULL/nullable-text, empty-text/empty-blob, SQL-TRUE-integer/SQL-FALSE-integer, minimum-integer-cell/maximum-integer-cell, real-is-integer/integer-is-real, nonfinite-real, invalid-UTF8 and NUL-suffix-byte-limit. Successful rows assert exact native Python types as well as values. JSON bool rejection additionally has the named Coding settings generation cases. |
| 9: exact/oversize cell, whole row, shared bytes/rows/work, minimum/maximum/gapped rowids, WHERE/overflow, wide rows | `gate_cases` exact/over-value-limit, oversized-blob, exact/over-default-value-limit, exact-shared-bytes/shared-byte-overflow/shared-row-overflow/shared-work-overflow/local-row-overflow assert whole-row withholding, original typeof, exact counters and cursor closure. `rowid extremes/gaps/WHERE/overflow: 8192/2`; `width: 1/4/11/32 rows=400` preserves full rows and original finite SQL/logical charges. |
| 9: type prerequisite before exceptional-text scan, including malformed text mixed with invalid types | `ownership guard: tasks/workflow_task_ownership` x every column x integer/real/blob/NULL/empty/ASCII/multibyte/NUL/exact cap/over cap/NUL over cap/invalid UTF8; `whole-table prerequisite: ... bad-first False/True` asserts no payload acquisition and exact logical counters in both orders. |

F1 maps to rows 1–9 above, all named H/I/G/Coding table rows and their four
unchanged phases, the exact-head fail/restore/pass pairs on Python3.12/3.14,
the [goal-end pass](#goal-end-workflow-schema-pass), `scripts/local_ci.sh all`, final clean/head/guard
and both literal hosted lints. Capacity has only the stated I2 sequencing
exception; it does not waive any reachable predicate or original allowance.
Readiness requires actual settled receipts. Independent review and scoped QA remain separate merge gates.

Known limitation / follow-up: the current 30-column native task schema adds
model_override, reasoning_effort_override and override_source to the unchanged
27-column old-Coding reconstruction. Even NULL values prevent complete-row
matching. A private archival queued graph, or the same graph after full cancelled
replay, reproduces `workflow_coding_expected_row_mismatch`. No columns are
stripped, no equality/validator is weakened and no reader is repaired here.
This is separately routed by the manager; importing this source grants no live
operation, setup, Coding role, migration, restart or installation authority.


For a focused schema-load observation run
`bash scripts/test-workflow-schema-load.sh --bounded-acquisition` locally with frozen Python3.14.
A0 extends its acquisition case table with native storage
classes, exact/oversized byte lengths (including NUL/multibyte text), whole-row
withholding, nullable NULL versus refusal sentinel, invalid UTF8/nonfinite REAL,
rowid extremes/gaps, WHERE parameters and original row/byte/work charges.
Widths 1/4/11/32 each acquire 400 complete rows under the original 2M SQL/5s
allowance; the singleton materialized gate avoids repeated per-column gates.
Run the same venue on Python3.12 with
`WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --bounded-acquisition`.
This selects only the A0 cases. The [goal-end pass](#goal-end-workflow-schema-pass)
covers them through `--startup-tail`. The test-side cursor observes actual
before-fetch payload withholding and closure; it supplies no production result.
This prerequisite retains full FK/domain checking and adds no install/startup
caller, required check or test/build trigger.
A0b's finite SQL component extends that same `--bounded-acquisition` selection
on both runtimes with sequential ownership cell classes, nullable text, exact
and oversized UTF8/NUL byte lengths, malformed UTF8, exact logical charges and
mixed-corruption rows in both orders. The real companion guard must prove the
whole table's types/sizes before exceptional text can reach its bounded decoder.
This component materializes shared row shape/size once and specializes equivalent
ownership predicates. The unpublished-load observer/ledger work remains separate;
these focused cases do not prove sequential load reuse or whole-startup timing.
THR308 PR4 extends that same script with actual OrgState naming reservation/audit
observations (no-op, would-write, unreadable, failed read/COMMIT, COMMIT plus
ROLLBACK failure with main-equivalent durable active history, interruption and
next-boot holds), canonical Pause restore/sweep no-writes and real constructor
status normalization. The timing script also drives the real metrics store and
composer before/after the serving endpoint, with ASGI/listener creation isolated,
including unchanged throttle/content and incomplete-startup refusal.
It drives the production validation/reuse seam and real settings/Pause/naming
writers on disposable SQLite files, including independent-connection movement,
failed metadata, schema cookies and the first complete FK/domain checks. The isolated
ten-read timing is not a serving-daemon restart or production-size estimate.
THR308seq426 Decision 1 adds actual cutover/ownership/naming target cases for
zero writes, owner writes, unrelated same-connection writes and unavailable
bookends. It also measures a disposable empty-roster OrgState.load reopen,
with validation/reuse counts; authority publication remains fenced in that
fixture, so it proves neither serving time nor production-size savings.
It starts no daemon/worker and adds no CI selection, trigger or dependency;
retired Python units, general integration and Product E2E are not executed.

After P11, S2a schema2 observes real final storage on private databases. Its
schema2 constraint fixture uses the production fresh-org initializer directly:

```bash
WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --schema2=all
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --schema2=all
```

Named selectors: `two_runs_one_result`, `engine1_in_schema2`, `one_outstanding`.
`two_runs_one_result` checks two runs sharing one source task/result, scoped
operation uniqueness, wait-set ownership, indexed inbox lookup, receipt uniqueness
and immutable histories. `engine1_in_schema2` retains engine@1 epoch/content-return
semantics and complete/selected readers inside schema2. Schema1/upgrade and the
installer precommit cases are retired with their owners; generic physical
integrity cases remain under `--install-integrity`. The shared sequential fixture
uses the real fresh initializer; snapshot consumers retain exact SQL and typed
row/rowid comparisons. `one_outstanding` checks selected-visit
uniqueness, the active-pointer FK, counters that cannot reset and immutable
assignments. The constraint cases also check FKs and refusal to interpret @2
reference rows as @1 history.
No test-side DDL implementation or production test-only seam is added. Record the
four answers per named case, attributable absent-selector/prechange RED, credible
mutation REDs, byte-exact production restoration hashes and restored GREEN.
Retain the S1/R1 selectors below and existing focused installation/storage selectors
on both runtimes; run boundary-lint, guard and base-to-head diff check/stat.
The [goal-end pass](#goal-end-workflow-schema-pass) and local_ci all remain the manager's final-head work. This adds no
CI trigger, live install, @2 admission, Product E2E, V3 or automatic setup behavior.

S3 assignment proof uses the same private schema-shell venue:
`default_precedence` is a THR-336 msg472 ruling-driven replacement: saved bindings
never fill missing fresh roles and definition `default_agent` is rejected.
`--setup-admission=pinned_assignment_history` reopens baseline-produced immutable
Coding/Draft gen1/gen2 settings and four finished runs (two cancelled), checking
complete/selected/detail/native readers, exact committed replay and unchanged
bytes/digests/origins. Current settings projections omit obsolete bindings while authenticating original bytes.
`--setup-admission=first_admission` covers first Allow/Disable without Save;
`validation` covers role-bearing Save422 and retired Save@1 409 with zero writes.
Existing replay/race/pins/rollback/history keepers now use role-free cap saves.
The existing browser runner uses `--slice workflow-setup --workflow-fixture PATH`
with W01–W05 admission custody and W06 retained assignments. Merge the JSON from
`WORKFLOW_SETUP_HISTORY_FIXTURE` (`pinned_assignment_history`) into the `history`
member of `WORKFLOW_SETUP_BROWSER_FIXTURE` (`first_save`), and add the
`WORKFLOW_SETUP_ADMISSION_FIXTURE` (`first_admission`) response as `first_admission`
before passing PATH. THR-436 PR 3 removed the Draft → Review Setup choice and
retired the `DR-A00.2`/`DR-W01`–`DR-W05` case IDs without alias. Their successors run
against the current two-pin export. Older three-pin and stale responses use
the withdrawn definition from retained run history. A retired browser case
fails before any case runs. D01 covers `?workflow=draft-review` landing on
Settings → Organization, legacy `/workflows/setup`, `/settings/coding`, reload/back
and the shared desktop Settings page (en/zh-CN × 390/1440) with zero writes and no Draft
request, then a deliberate Coding-only action; D02 an orphaned Draft claim locks the
org and Coding conflict adoption keeps its floor; D03 simulated three-pin, current two-pin,
stale cached, missing Coding, custom-only, empty, malformed, loading, denied and error
lists show no Draft; D04 authoring list/detail/`/edit` and the fresh-read Create grant;
D05 original-only lookup of both old Draft command kinds (Allow and Save@2), every
miss/mismatch/refusal kept, reload/remount/other org, journal settlement and later
Coding use, with the stored claim's owner/key/digest inspected after every failed
lookup and before reload (seeded once per tab); D06 a late receipt after another tab
settled, an evicted proof with a newer pending Coding claim (on remount and as a late
receipt; the claim is imported before any control unlocks) and a replacement owner
under the same key and digest (never adopted or released), all read-only with exact
lookup GETs; D07 localized recovery,
refusal and not-installed screenshots; D08 two-tab settlement and remount; D09/D10
unchanged. `W13` renders the `pinned_assignment_history` Draft runs on task rows,
a held copy, a step breadcrumb and run detail with authoring refused (en/zh-CN ×
390/1440). Old Draft claims are seeded in the unchanged journal format (the
`workflow-drafts.test.mjs` keeper compares the shared `setup-journal-seed.mjs` helper
with the shipping writer).
W01-legacy is Coding-only. Under a long `$TMPDIR`, run the runner with a short private
`TMPDIR` (Chrome's singleton socket path limit).
W05/W06 capture en/zh-CN at 390×844 and 1440×900; exports are controlled stimuli,
not browser PASS evidence. No live settings write or new live run is needed.
Reserve the [goal-end pass](#goal-end-workflow-schema-pass) for merged main (THR-336 msg484).
For each PR use focused selections, OpenAPI --check and both required lints.

```bash
WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --assignments=all
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --assignments=all
```

Individual selectors are `role_override`, `default_precedence`, `required_roles`, `independence`,
`model_omit`, `model_null`, `invalid_pair`, `executor_drift`. Real authority,
selection and native task owners observe persisted assignment snapshots/digests,
field presence, native overrides/audits, replay and zero allocation on invalid
choices. A test-side observer calls the real selection owner outside SQL
ownership; it never implements the selection answer. Drift checks both creation-time refusal and the pure **unmounted**
launch recheck without row/task mutation; it does not prove native Held.
S4a/S4b own that transition. Synthetic Codex models use distinct `gpt-5-target`,
`gpt-5-initiator`, `gpt-5-prior`, `gpt-5-chosen` and `gpt-5-changed` IDs that
satisfy the built-in shape check and preserve the original fixture model byte
lengths, keeping exact history-budget calibrations unchanged. They do not claim
provider availability.
The compatible-executor drift fixture uses Pi, which accepts the selected Codex
model token and effort, so executor drift remains the refusal under test.
Record four answers per named case and one intended
pre-fix equality/field-drop mutation failure, byte-exact restoration and restored
passing result in the PR. Retain affected start/authority/settings/history
keepers and boundary-lint. The [goal-end pass](#goal-end-workflow-schema-pass) and local_ci all remain the
manager's final-head checks. Provider availability is NOT RUN. @2 public
admission, Coding Disabled, hooks and independent review/QA are unchanged.

S1 generic ABI uses the existing private shell owner's explicit selector:

```bash
WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --generic-abi=all
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --generic-abi=all
```

Individual groups are `generic_outcome`, `json_limit`, `document_limit`,
`node_limit`, `bounded_cycle`, `legacy_bytes`. They invoke the real inert @2
compiler/parser/reducer/brief renderer with literal data, observe exact byte
limits and generic routing, finite node counters/cycle exhaustion, and retained
@1 definition pins, command/result/transition bytes and reducer replay.
`node_limit` also covers original event-limit compile refusal, exact terminal event
accounting and a shorter fitting branch. No native proof, task allocation, live
install, admission or assignment resolution is claimed. Record the four authoring
answers per group in the PR body, absent
selector RED, intended domain-check/cycle/oversize mutation failures and exact
restoration hashes, then restored GREEN. Retain `--start-compose=all`,
`--start-context=all`, `--bundled-catalog=all`, `--returned-storage=all` on both
runtimes, plus `bash scripts/local_ci.sh boundary-lint`, guard and base-to-head
diff check/stat. The [goal-end pass](#goal-end-workflow-schema-pass) and local_ci all belong to the manager's final
approved head; no ad hoc Product E2E or V3. No required lane or trigger is added.

R1b2 extends the same private R1b1 org/session/ASGI route fixture with a
read-only composer and real task-owner prompt cases:

```bash
WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --start-compose=all
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --start-compose=all
```

The individual cases are `compose_no_write`, `compose_stale_settings_conflict`,
`compose_refusals`, `compose_parses_at_dispatch`, `prompt_manager_offers`, and
`prompt_worker_refuses`. CLI transport forwards only to the real private ASGI
route; no successful-authority mock or production test seam is used. Composer
calls compare total_changes, traced SQL and all-table inventories, check exact
discovered pins/canonical bytes and reuse the actual Decision/@1 parser without
running an executor. Prompts use the actual task-owner builder and separate
thread builders. Record intended command-absent/prompt-absent RED, restored GREEN
and a credible mutation's byte-exact restoration hashes in the PR body. Run
`--start-context=all`, `--bundled-catalog=all`, `--returned-storage=all` on both
runtimes, `boundary-lint`, OpenAPI snapshot `--check`, diff check/stat and guard.
The [goal-end pass](#goal-end-workflow-schema-pass) and local_ci all are reserved for the manager's final approved
head. Product E2E, V3, retired Python/Web units and live setup are NOT RUN.

R1b1 own-task discovery uses the existing private schema-load case table:

```bash
WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --start-context=all
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --start-context=all
```

Individual selectors are `manager_context`, `thread_origin_manager`,
`foreign_context`, `direct_thread_refused`, `worker_refused`,
`ended_or_recovery_sid_refused`, `bearer_audience_refused`, `definition_selector`,
`unavailable_causes`, `zero_writes`, and `bounds`. The real ASGI route, task
registry, current profile/authority coordinator and selected settings/pin readers
operate on private data. Every request compares all-table inventories and
`total_changes` and rejects traced DML/DDL/COMMIT. The matrix includes absent
storage, unregistered definitions, Disabled/unset defaults, old model-valid
Explicit snapshot byte preservation (not legacy execution/admission closure), exact/retired/unknown
selectors, authority/native loss and fail-safe budget exhaustion. `bounds` adds
2048 unrelated 4 KiB historical settings rows without imposing a full-history
scan. No successful-authority mock or production test seam is used. Record
route-absent RED and audience mutation RED with byte-exact restoration hashes in
the PR body. Retain `--bundled-catalog=all` and `--returned-storage=all` on both
runtimes, snapshot `--check`, `boundary-lint` and the worktree guard. The manager owns
the [goal-end pass](#goal-end-workflow-schema-pass). No Product E2E/V3,
live setup or thread notification follows. Start@1 remains one run, fixed
assignments and old source-terminal semantics.

R1c bundled catalog selection uses this focused private venue on both runtimes:

```bash
WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --bundled-catalog=all
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --bundled-catalog=all
# Focused groups: second_bundle, pins, refusals, admission, registration.
WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --fresh-catalog=registration
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --fresh-catalog=registration
```

The real POST fixture holds `Database._lock` around its synchronous raw-SQL
assertions and mutations, then releases it before asynchronous teardown. Dynamic
org attachment also starts the dashboard projection reader; both users of the
same SQLite connection must use that lock. The route/registration checks keep
all catalog, zero-write, saved-history and native-UNKNOWN assertions, with the
real background reader enabled. For an intermittent hang regression, repeat the
registration selection serially with a fresh Python 3.14 environment and cold
source caches; capture every hung thread before terminating the private case.

The production package reader, compiler, A2 registrar, settings writer, current
profile/authority coordinator and public start precheck operate on private data.
`second_bundle` overrides manifest/package data only inside the harness; it
adds no shipped catalog file or production injection flag. The finite matrix
observes unchanged Coding v2 pins; pin/size/provenance/resource refusal; unknown
identity/version, Coding v1 and old-start refusal; fixture live-home isolation;
missing registration, stale/Disabled settings, lost authority/native attachment;
and exact-existing two-entry registration writing zero. A2 retains the shipped
Coding-only keeper. No task execution is launched.
Start@1 retains one run/fixed assignments/old source-terminal semantics. Run
`boundary-lint` and normal hooks; observe the two hosted lints without waiting or
rerunning. This focused procedure adds no Product E2E, V3 or full-suite run.

The same schema-load script covers `returned_run_ids` and sequential
`recovery.rediscover_returned`. Run only this focused selection for R1a:

```bash
WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --returned-storage=all
# One case, using the same private fixture and production boundaries:
WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --returned-storage=duplicate_return
```

The selection retains absent native-only/legacy and malformed table/view/TEMP
storage checks. Its finite cases are `thread_source`, `thread_ancestor`,
`thread_root_return`, `thread_ancestor_nonroot_return`, `parked_no_tail`,
`duplicate_return`, `concurrent_return`, `restart_before_tail`,
`restart_marker_only`, `restart_pending_or_settled_tail`,
`composed_archive_recheck` and `marker_read_unavailable`. It drives actual
selected-run-authorized sequential return, complete-history rediscovery and ordinary SYSTEM,
cap/mint and archive admission writers on private valid history/thread rows.
It inspects source/status/original attribution, invocation IDs, cap and supplied
queue publication. No executor starts and no successful tail is mocked.

THR-404 group 5 extends the same selector table with `selected_scope`,
`selected_unrelated` (native/retained), `selected_corruption` (event/outbox digest,
wrong outbox source/event/visit, missing outbox, wrong run source, duplicate return,
wrong/reverse ownership), `selected_nonreturn`, `discovery_corruption` and
`discovery_budget`. Run each on Python 3.14 and 3.12, or include them through
`--returned-storage=all`. They observe exact terminal-source obligation IDs,
independent source equality, history rebuild/parent wake after snapshot closure,
unchanged source/parent and inert outbox replay. Selected corruption refuses
before tail effects. Disconnected ordinary native/retained damage no longer
blocks selected returns; complete rediscovery still refuses that damage and
noncompleted sequential corruption. Real data acquisition exhausts the original
byte ledger with a causal `ReadExhaustion` and returns no partial IDs; no budget
or successful validator is mocked. Rediscovery retains complete validation and
has no <=100ms guarantee. Existing duplicate/concurrent/restart/marker cases
remain keepers; this adds no required CI check, build or Product E2E trigger.

These cases establish the scoped in-process R1a contracts, not serving restart
latency or eventual thread delivery after a partial tail. Start@1 remains one
run, fixed assignments and old source-terminal return semantics, with no chain
replacement or R3–R7. No full schema-load, local-CI all, Product E2E or V3 runs
are authorized by this focused R1a procedure. The manager runs the
[goal-end pass](#goal-end-workflow-schema-pass) at the final reviewed head. Local `scripts/local_ci.sh boundary-lint`, normal hooks,
independent review/QA and hosted Source Boundary Lint / Web Lint (Node 24)
remain required. The timing script's separate rediscovery observations retain
their original queue/order/error and latency limitations.

Focused ordinary-authority omission observation: run
`bash scripts/test-authority-v2-ordinary-omission.sh` locally with frozen
Python3.14. Disposable SQLite/org fixtures drive real Database callback admission
and replay, in-process completion-route evidence/replay, continuation stage
writers, startup inert classification and `_log_step_result` attribution. The
cases observe attempt/audit/token absence, server markers, full-payload refusal,
later-lineage retries and fail-closed hook escalation. It starts no daemon,
worker or session, adds no CI selection/trigger, and runs no retired Python
units, general integration or Product E2E. Live-daemon/Product-E2E proof is NOT
RUN; owned workflow callbacks requiring genuine host launch/terminal evidence
remain outside this no-launch observation.

J1 adds seven KB/artifact variants after the preserved56 prefix: 63 cases per lane before J2. It covers real agent CLI writes, exact API and KB browser content, a thread artifact attachment and its byte-identical browser Download, bearer denials and beta-org isolation. See [the J1 contract](../../e2e/README.md#j1-agent-kb-and-shared-artifacts-thr-343). Historical56-case run/source records below remain attributed to their original heads.

J2 appends six custom-skill cases after the original63. It covers genuine session CLI creation, default-hidden visibility, refused nonfounder eligibility writes, founder If-Match eligibility, exact next-session materialized marker reads and the founder Skills card. See the J2 section in the same E2E contract. Upgrade-restart appends `Upgrade.restart` for **70 product cases on Python3.14**: old-code unfinished session, same-runtime new-code all-org admission within60s, one completed task and one persisted thread reply. See the upgrade-restart section there for ref selection, locked-build reuse and local-evidence limits.

Fresh Product E2E keeps the daily `0 19 * * *` schedule (19:00 UTC /
03:00 Asia/Shanghai) on immutable default-branch `github.sha`. Founder
THR291seq277 authorizes engineering_manager under sole linked ROOT TASK-12445
(resolving superseded TASK-12281/TASK-12262) to use the existing main-only `workflow_dispatch`
on demand after concrete reviewed corrections, without per-run approval or a
nightly wait. Reconcile active owners/runs first; no blind same-source retry loop.
Manual admission requires actual `refs/heads/main`, default branch `main`, and
matching repository/workflow/run/source identity. Historical seq247's ONE-run
allocation to TASK-11897 and its receipts remain history. Baseline70 variants
on Python3.14 plus TERM3.14/INT3.14 retain
exactly three execution artifacts (`e2e-3.14`, `e2e-cancel-TERM`,
`e2e-cancel-INT`) and the original bounds. `Daily Product E2E
Health` remains outside merge checks and reports the actual event, run/attempt,
SHA and checkout tree; manual receipts are never labeled scheduled.
There is no local E2E alias, PR/push/release/workflow_call/repository_dispatch
entry, automatic retry, extra schedule or SLA. Admission, lint and scoped QA
success do not establish product execution success. The root owns each actual
dispatch after full independent review/scoped QA, both final-head lints, normal
hooks/nonforce publication, guarded merge and an exact-main two-lint receipt.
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


The M4 macOS observer-probe workflow and pre-enrollment tcpdump/lsof gate are
removed. The manual/main-only/non-required managed-m4.yml lane now
uses authenticated home-VM UDP enforcement and a fresh exact native-daemon200;
see docs/operations/ci-m4-tailnet.md. VM-only premerge controls do not close native
acceptance. Required lints, Product E2E and all spent run budgets are unchanged.
Source delivery authorizes no dispatch.

See [coverage gaps](python-test-reset.md) and [the case record](../../e2e/README.md).

## Focused disposable session lifecycle verification

Only a current manager allocation under ROOT11948 authorizes this standalone
venue; it is outside automatic CI, general integration and Product E2E. Use an
ordinary Linux owned job, effective Python3.14 with active runtime dependencies,
a fresh absolute directory in the actual task’s runtime task-tmp, and a concise
output receipt. `--source-root` selects the immutable reviewed source; the same
candidate verifier observes the registered baseline worktree.

```bash
python scripts/verify_session_lifecycle.py --mode candidate \
  --source-root /absolute/guarded-worktree \
  --scratch-root /absolute/runtime/task-tmp/TASK-ID \
  --output /absolute/workspace/output/TASK-ID/candidate.json
# baseline: same script, --mode baseline, --source-root registered design29d743a worktree
# --case C1-group-builtin selects one existing variant in a fresh invocation
# --selection K selects only its five accepted group/cancel/timeout/root-gone variants
# --selection S or U explicitly requests a negative verifier diagnostic (default off)
```

Default baseline selects C1-escaped-known/C3-reused-identity only (90s total);
default candidate selects the thirteen accepted variants (424s total). A mutually
exclusive `--case` selects one of those existing variants. `--selection` accepts
only B/H/K/W/T/C/R/E/L/F1/S/U: B is the baseline pair; H escaped-known; K group-builtin,
group-custom, cancel, timeout-pipe and root-gone; W shutdown-bind; T timeout-pipe;
C owner-isolation; R unreadable; E teardown-error; L late-in-group; F1 exactly
C2-cancel/C2-cancel-publish-error in that order; S unreadable
with the explicit heartbeat diagnostic; U group-builtin with the explicit W
deadline diagnostic. B requires baseline mode and its exact accepted design HEAD;
all other selections require candidate mode. Invalid/conflicting selectors refuse
before any subprocess, source import, scratch creation or backend probe. There
are no arbitrary executable inputs or general mutation runner. Normal C5 selection
always retains BOTH permission/cap inputs within the shared20s action; S declares
both but must fatally stop during permission and report cap as unexecuted.

Every source still requires a clean tracked immutable HEAD, tree and three runtime
hashes; source/observer/Python provenance remains in the raw report. A changed
verifier cannot inherit an old verifier's GREEN or sensitivity evidence. Selected
bounds are15s readiness +30s per selected variant +4s ONCE if the selection
contains C4-owner-isolation +15s final: C-only64s/rescue49s, other single60s,
B90s, K180s, F1 pair90s, full424s/rescue409s. Global rescue remains15s before
each final deadline, measured from the original invocation start. Readiness
proves process-local subreaper SET/GET plus exact P/Q adoption and specific wait
before orphan cases. F remains driver/reaper; controlled W provides independent
bounded rescue. Limits: eight fixture processes including F,32 threads,1024
observer events,1MiB combined stdout+stderr+report,64MiB scratch;24s action for C4
only and20s for every other variant, plus10s cleanup
per variant. The entire report uses compact ordinary JSON, retaining every key,
value, array order, repeated frozen snapshot, code descriptor and trace event.
No compression, deduplication or truncation is applied. The report-only1MiB
writer check does not prove combined output fit. Actual complete collection
requires whole report+merged output strictly below1044480B, emitted receipt
at most4096B INSIDE the shared1048576B cap, zero drops/errors/caps and both EOFs.
Oversize/transport refusal is a charged failed attempt: stop FIRST, no retry or
behavioral credit. Retained isolate sizes do not certify full-default capacity.

The existing full-row collector template has prospective opportunities of10s
setup, F424s/rescue409s,55s drain and11s receipt construction/exact writes/close/
stdout emission, all clipped to ONE original monotonic500s deadline, nested
inside supported native600s. It checks elapsed again after emission before a
successful exit and rejects short writes. A provisional pre-emission COMPLETE
receipt is retained unchanged after any later failure; parent acceptance also
requires genuine native exit0, complete emitted bytes and a conservative native
duration covering emission within500s, plus report/frozen/disposal checks.
Current native duration_ms is a floored UTC timestamp difference, without a
clock-adjustment bound; a conservative monotonic upper bound remains UNAVAILABLE
from those fields alone. These checks are cooperative: blocking I/O, admission,
Jobs locks/COMMIT, output delivery and callbacks have no hard timing guarantee.
Deadline exhaustion latches failure; direct F polling/draining retains ownership
until it exits, with no successful unbounded wait or added signaling/reaper.
Unresolved work uses existing genuine supported Jobs wait/block/terminal handling
and never establishes disposal. No full-row execution allocation follows.

Dispatch establishes each action BEFORE probe/setup and clamps it
to rescue; readiness15s and final15s reserve remain unchanged. C5’s two fault inputs share
one action budget. Record backend evidence before separately labeled fixture
rescue; an outer timeout never proves cleanup. Any unsafe residual stops later
cases. Each W command/reply carries case/input/generation/sequence and monotonic
rescue decision/action records with exact identities and signal outcomes. F
requires a matching settlement acknowledgement before the next case/input; a
missing or foreign acknowledgement stops acceptance. The protected observation
interval closes after the last acceptance fact, including root/descendant and
sentinel observations; the ordered W check rejects matching rescue decisions
through that cutoff. An earlier receipt freeze alone cannot establish acceptance.
The operational process-group probe launches its short-lived sleep directly in a
new session, preserving group/identity checks. TERM and fallback KILL both require
a bounded direct-child wait; failed or unknown disposal refuses healthy status,
preserving any original probe failure. This covers the nonforking probe helper,
not arbitrary descendant reaping or hard containment. Census enumeration alone
is not disposal evidence; fallback error branches require their own observations.
Before providers launch, `probe_report` events retain the actual original backend
report at `backend_report` (before observer postconditions) and the actual cached
or returned supervisor report at `supervisor_return`. Each contains the real
backend/version, healthy, reason, evidence, probed_at and declared capability map,
under the existing case/input/generation and event/output bounds. A
`probe_exception` retains the failed observer/backend stage, actual exception
type/message, whether an original report returned, and already observed helper
returncode/identity and child-accounting facts. Absent observations stay absent;
no extra probe, process read, helper, wait or signal recovers them. Supervisor
exception degradation is separate from the original report, including an
original unhealthy report followed by an accounting failure. Its unchanged
unhealthy gate records `probe_refusal`, leaves providers unlaunched and the final
interval UNREACHED, then retains fatal FAIL. It never supplies teardown RED or
PASS. JOB4929's generation13 probe failed before C5-teardown-error launched;
its discarded historical reason remains UNKNOWN and cannot be reconstructed
from later fixture rescue. Its eleven passed variants/twelve input boundaries
remain evidence only at head92153f71, with the invocation FAILED/exit3.
Signal refusals, sentinel identity/liveness loss, missing/malformed heartbeat,
failed heartbeat progress and unavailable oracle observations latch fatal fixture
safety independently of product cleanup errors and stop subsequent cases/inputs.
Sentinel creation/readiness uses the same fatal path and existing readiness
budget. Interception stays installed through rescue and actual worker joins
(including the real sampler). Unknown settlement keeps interception until exit.
The pipe-timeout case allows at most3s to observe factory-sampled A1/A2 and an
exact exited/zombie root via a non-reaping OS observation, with those exact
descendants holding stdout, then starts the real2s
communicator timeout; existing5s drain,5s TERM/2s KILL and up to2s sampler stop
fit the original20s action allowance. Exit observation supplies no reap proof:
production communication/backend owns the direct wait. F independently requires
root disappearance and wait/terminal/release ordering before acceptance. C2 also
requires terminal TIMEOUT, a typed LaunchResult with timed_out true and success
false, and its typed ExecutorResult payload with failure_category provider_timeout
and success false, retained in timeout_result. Rescue joins actual production
workers before any fixture waits, within the original cleanup bound.
The two F1 cancellation cases share the existing provider mode and real factory,
communicator, cancellation, finish and account paths. Hold the real body return
and the cancellation-owned publisher after actual account return; release only
the body until the competing finalizer actually returns prematurely or calls
Condition.wait directly on that same attempt/condition. A filtered thread-local
trace in the existing run/control workers records loaded code/frame/receipt
identities, calls, normal returns, exceptions and unwind; it refuses prior trace
ownership, restores in worker finally and latches observer/cap errors without
injecting them into subject code. A None return alone is not unwind evidence.
The held snapshot records actual terminal/released/outcome/active values against
0/0/absent/1 while publication is unfinished. Callback completion is distinct from
entry; release_committed follows delegated real admission mutation. Real account,
publisher completion/error handling, competitor completion, terminal-hook argument,
committed release and run return establish the final ordering and same receipt.
Normal cancellation has one successful publication; the error sibling has zero
successes and one actual contained sentinel, and must also settle its waiter
within the original action deadline. Both retain all former C2 safety, history,
direct-wait, winner, quiescence/residue and exactly-once assertions.
A saved premature external mismatch is emitted only AFTER normal dependency
release, real run/control/sampler settlement and full frozen D1/LAST plus ordered
W acceptance. Fixture rescue cannot establish F1 production settlement or
failure_interval_complete. Observer/setup/health/deadline/settlement failure is
never intended RED; stop the affected selection on its first failed case. No
owner-function-return-before-waiter-return guarantee is asserted. Unproposed
no-receipt/reentry/other exceptional branches remain source-reviewed UNVERIFIED.
Setup/assertion failure retains its primary exception type/message/trace and
assertion identity separately from finalization/safety/cleanup failures. Named
target mismatches retain actual observed values and independently specified
expected values. A failing assertion alone is never intended sensitivity RED.
Before rescue, the failure finalizer completes independent S/J identity/liveness/
progress, ledger identities, signal/budget and worker observations. It materializes
ALL snapshot facts, including outcomes/errors, worker/sampler and guard state,
BEFORE reading/storing the LAST monotonic cutoff, then obtains the unchanged attributed ordered
W check. It must fit the original action deadline; cleanup time cannot fund
acceptance. `before_fixture_rescue` reuses that frozen snapshot without a new
acceptance observation. Missing/unknown W, ordinary matching rescue or unsafe/
incomplete finalization invalidates intended RED and stops expansion, retaining
the primary FAIL. Fatal stopped state never forces observations past refusal.
Later actual settlement/outcomes remain separate and cannot upgrade acceptance.
Production retains direct-child wait ownership; interceptors remain until actual
backend/control/sampler settlement. L evaluates the independent live-child/
receipt/gate contradiction before the retained structural fresh-observation check.

Explicit C sensitivity timestamps the genuine captured A read BEFORE its event
and12s barrier. B admission/readiness/control time is charged to both that barrier
and the original24s C4 action established at dispatch BEFORE probe/setup. New
verifier records explicitly emit `action_limit_seconds=24` and remaining
`R_action`; historical `R20` records and their fixed readers retain their old
interpretation. Attribute new-format records only to the new pinned verifier hash.
At admission `h_max=max(0,min(8,R12-1,R_action-14))`, with
at least5.5s opportunity required. The14s post-release reserve plans A9s (unchanged
5s TERM +2s KILL/direct wait +2s sampler/control), B2s normal completion, final
observations/W2s and1s slack. During holding, both remaining times are recomputed;
actual completion, admitted window,14s action reserve or1s barrier margin releases
the read promptly. Save any premature publication/release mismatch, release the
genuine read and complete A/control then B through production before propagating
the saved mismatch through the failure finalizer. Before recording normal C
settlement or admitting its D1 interval, require BOTH actual returned A/B outcomes,
no worker errors, settled actual workers/samplers and independently released leases.
For each owner retain exactly one actual successful finish, its contained production
direct wait, the same finish receipt's publication, terminal hook and lease release
in that order. Process-local receipt identities link existing finish/publication
events; actual Popen wait owner/operation/PID evidence excludes fixture waits.
Concrete completion proof or a concrete normal-settlement failure remains in the
raw record. Thread death or a timestamp alone cannot establish completion.
Saved target mismatches remain separate: target receipt values/immutability,
clean/quiescent results and successful target assertions are not completion gates.
Missing/failed production completion preserves those mismatches and its own error,
invalidates `failure_interval_complete` and fatally stops later cases/inputs;
subsequent fixture rescue cannot backfill it. Normal C4 runs release promptly
without requesting sensitivity. Infeasible admission or no attributable wrong
value in the finite C window is missing sensitivity, never timeout-as-RED.
Neither clock resets at hold admission. B retains its real12s communicator
timeout, which can still expire; wrong terminal reasons/timeouts or missing normal
settlement are actual failures. These conditional caps guarantee no timing;
phase overruns/missing completion retain
actual failure and only bounded safety rescue, never extended deadlines.

S delegates the actual first-input heartbeat read beside a genuine permission
cleanup_error, then supplies one malformed S observation. Its fatal latch remains
set; no cap input or next backend probe is allowed. Unavailable finalizer evidence
is explicit, never a complete production RED interval. U first independently
proves EVERY nonsentinel rescue-ledger identity absent/nonlive, then supplies one
earlier scoped W deadline within the original action. It records the real W
decision with every action absent/nonlive and no signal, then final S/J facts and
the unchanged ordered cutoff check MUST refuse that decision. Unsafe/unknown
prerequisites, missing/unattributed decision or any signal invalidate U and stop.
S/U retain FAIL/exit3 as negative diagnostics; neither is production RED or GREEN,
and neither clears stopped, suppresses a latch or fabricates a W acknowledgement.

Supported jobs accept explicit runtime caps up to86400s. Any future containing
allocation must separately bound setup/hooks/static/final reporting overhead;
unknown overhead is not zero and cannot borrow fixture time. A future authorized
launcher must enforce ONE shared1MiB stdout+stderr+report counter; the verifier's
report-size check alone does not establish that combined cap. No launcher is
implemented by these prerequisites.
Do not detach helpers or wait/poll a long job in the submitting session.

Wrappers observe the real factory-selected `backend.sample`, its existing
`LinuxProcReader.read_all` dependency after session capture, and low-level stat
open/scandir inputs through `read_all_checked`; the private `_CHECKED_ROW_LIMIT`
is reduced to8 only for row9 injection. No retired units/helpers or production
test seam is used. Synthetic PID reuse proves signal selection only; synthetic
S/J/B sentinels do not prove real SessionTracker/Jobs APIs, native journal
settlement, kernel PID reuse, genuine macOS/systemd or real-provider behavior.
Historical JOB4890/JOB4891 remain failed/incomplete with ownership UNPROVEN.
Baseline setup failure is environment failure, never RED; missing assertions,
failed cleanup and unexecuted cases stay explicit, never behavioral or
test-authoring PASS. JOB4904/JOB4906 exhausted the two maker evidence attempts;
the accepted Vnext prerequisite correction authorizes static checks/publication only, no maker
fixture, baseline, mutation or repetition. Their original failures and baseline
verifier/source hashes remain historical evidence, not corrected-verifier proof.
JOB4920's scoped twelve-case GREEN remains only at its original source/verifier;
JOB4918 remains a failure. All Vnext behavior, diagnostics, sensitivity/restoration
and repetitions are UNEXECUTED. The accepted76-invocation/136-variant/147-boundary/
6360s ceiling is a proposal, not an execution grant. Source requires renewed FULL
independent cumulative review, returning to SAME manager BEFORE any behavioral
allocation; do not auto-chain proofs/QA. Original gates/allocations remain.

## Commands and retained lanes

```bash
scripts/local_ci.sh all           # default: boundary lint + Web static checks
scripts/local_ci.sh web           # colour scan + ESLint + typecheck, Node24
scripts/local_ci.sh boundary-lint # source-only lint + bounded synthetic validation
scripts/local_ci.sh python        # RETIRED exit2
scripts/local_ci.sh e2e           # REFUSED exit2: hosted admission only
scripts/local_ci.sh help
# Optional Web builds, separately selected outside merge CI:
(cd web && npm run build)        # production UI flag profile
(cd web && npm run build:local)  # local UI flag profile (development + local override)
(cd web && npm run build-storybook)
# Integration requires separate authorization/disposable venue; general suite SKIPPED.
```

The daily workflow retains locked browser dependencies, disposable Ubuntu24.04,
real CLI/browser boundaries, synthetic orgs and deterministic executable provider
stubs. Target600s/hard900s includes setup/actions/cleanup; actions stop720s with
cleanup/evidence reserves. Missing/failed/skipped cells, wrong source/version,
incomplete diagnostics/artifacts or unknown cleanup give nonzero daily health.
The Actions summary identifies the actual source, expected `e2e-3.14`,
`e2e-cancel-TERM`, `e2e-cancel-INT` artifacts,
GitHub default retention, job states and missing/failure evidence. Launcher cleanup is
not product cancellation/restart coverage. The case record keeps four authoring
answers and twelve UNEXECUTED/unauthorized protected defect proposals;
RED/restoration/GREEN/repetitions and full assertion validation remain absent.
Cadence review/scoped QA may accept this policy change without daily execution
or protected proof under seq69; that disposition is not behavioral acceptance.

The seven retained canonical platform source files are:

These files retain 222 static definitions (no parameter expansion implied):

```text
tests/test_canonical_skill_store.py
tests/test_canonical_production_bound.py
tests/test_skill_cutover_completeness.py
tests/test_thr070_skill_freshness.py
tests/test_system_contract_materialization.py
tests/test_workspace_adapters.py
tests/test_prelaunch_integrity_validation.py
```

They historically overlapped default units but now survive solely as retained
platform source. Explicit one-or-more file/node selectors are required; the root
conftest refuses bare pytest, directory/default selection and unrecognized marker
expressions before test-module collection. Existing integration-marked cases,
including outside `tests/integration`, retain `-m integration` selection.
No new contract-unit tier exists. Do not run integration on the live daemon host,
even through a job. The Linux canonical callback remains the explicit
`tests/integration/test_end_to_end.py::test_register_and_run_completes_via_codex_callback`
selection through `tests/helpers/integration_parent.py`.

## Retired PR1047 disposable THR299 scoped QA

The Nightly integration workflow (schedule and manual lanes) was retired under THR-291; daily Product E2E (`e2e.yml`, 19:00 UTC) is the behavioral lane.

Historical QA10851 run38184484716 at621044c4 passed27 selected cases but its evidence
step failed with UNKNOWN cleanup and unreadable PIDs980/1069. Their errno, stage
and identity were not retained; no specific cause or cleanup success is inferred.
The earlier maker27-case exit0 is not independent hosted proof. Exact synthetic
producer-positive and dependent race/replay/crash/causal/repetition proof remain
**UNPROVEN THR299seq11**; native Swift execution remains **UNEXECUTED**.

## Source Boundary Lint

```bash
python scripts/check_source_boundaries.py
python scripts/check_source_boundaries.py --source-root <isolated-root>
python scripts/check_remote_access_policy.py
python scripts/check_private_operator_endpoints.py
python scripts/check_shared_connection.py
python scripts/validate_source_boundaries.py
python scripts/validate_private_operator_endpoints.py
scripts/local_ci.sh boundary-lint [--source-root <isolated-root>]
```

`PUMP001` checks the fixed page and fragment sites in
`runtime/daemon/subthread_exchange.py`. Enter the page and write each
fragment directly under `release`. Under the gate, follow a clear poll
with `_check_deadlines()` immediately before yielding. After construction,
replace idle only in `_renew()` from that same live check. The checker
expects the direct wall comparison followed by one monotonic sample
checked against idle, exchange and grant ends and returned unchanged.
It matches these fixed expressions and statement order. Synthetic CLI
cases exercise both accepted and rejected shapes. The AST rule does not
track aliases, verify clock arithmetic or establish runtime timing.

The local target runs the actual baseline CLI, shipped remote-access policy
consistency check, private operator endpoint lint, and bounded standalone synthetic
validation; `all` runs the same lane before Web and propagates its nonzero exit. Local lint requires Python
3.12+ on PATH and only stdlib; it needs
no dependency installation. The unconditional `Source Boundary Lint` hosted job
in `ci.yml` runs its source-only scripts via `uv run --no-project --python 3.14 python ...`
on every PR and push to main, without project dependency sync. `Web Lint (Node 24)` is the other unconditional required check. Retained
canonical/callback sources are not automated merge requirements.

The local and hosted `check_shared_connection.py` scans `runtime/` and `cli/`
without importing product code. DB001 flags raw handle access, literal
`getattr` unwrapping, direct `_conn` import aliases, module-qualified calls and
saved-handle uses. The [DB locking whitelist](../agent-guides/protected-core.md#db-locking)
is source-only and independent of statement order. Use view and `closing`
bindings only in their own blocks. A later item in a compound `with` runs
inside earlier items. DB001 rejects reuse of a view or cursor name by overlapping
`with` targets in the same function, including compound items. Sibling blocks
may reuse names. Passing the connection to a synchronous helper is allowed.
The checker recognizes direct consumption with `fetchone()`, `fetchall()`, `fetchmany()`,
a `for` iterable, a list/set/dict comprehension, a sole argument to `list`,
`tuple`, `set`, `sorted`, `dict` or `next`, or `with closing(...) as rows`.
A conditional in one of these positions needs a direct cursor or empty
literal on each branch. Syntax alone cannot prove cleanup on refusal. Use
`closing` for streaming reads inside the view, even for a direct loop.
Assigning the cursor, capturing it in a generator
or nested scope, or returning it inside a container fails DB001. A named
`rows` permits the same fetches, eager iteration, `list`, `tuple`, `set`,
`sorted`, metadata reads (`description`, `rowcount`, `lastrowid`) and `close()`.

Connection owners are explicit in the script. For other reviewed sites, each signature in
`scripts/shared_connection_allowlist.txt` pins one reference by module, qualified
owner and the first 16 SHA-256 hex digits of the enclosing `with` lines and
access line (stripped and newline-joined). Extra and stale references fail.

DB003 compares the Class B/D debt in `scripts/shared_connection_baseline.txt`
against the reviewed counts in `scripts/shared_connection_baseline.pin` per
owner and signature. Both inventories are now empty. Keep this zero ceiling.
Additions, substitutions and extra copies fail against the reviewed pin.
Review the pin for deletions only. This works in shallow checkouts.
Dynamic reflection, indirect aliases and lock ownership across calls still
require review. DB002 requires the synchronized, closing, eager-fetch shape of
`Database.execute`. Changes to that contract require reviewing the rule too.

Run `PYTHONPATH=$PWD uv run --frozen pytest scripts/test_shared_connection.py -q -s --tb=short`
separately for #2190. The subprocess uses a temporary database, a 20-second
native traceback deadline and a 35-second parent timeout. Other private cases
check route and startup SQL, transaction probes, heartbeat ownership, trace
exclusion, interrupted budget setup and failed hook removal. Retained-exception
cases include a nested audit fetch refused by the census row factory.
While the error stays live, the next thread must register a function and
observe an independent commit. This focused check stays outside required CI.

The hosted job also runs these stdlib-only stability guards and their isolated
synthetic CLI companions (THR-416). Run them locally in addition to `boundary-lint`;
the local wrapper retains its existing command set:

```bash
uv run --no-project --python 3.14 python scripts/check_admission_causes.py
uv run --no-project --python 3.14 python scripts/validate_admission_causes.py
uv run --no-project --python 3.14 python scripts/check_lock_loop.py
uv run --no-project --python 3.14 python scripts/validate_lock_loop.py
uv run --no-project --python 3.14 python scripts/check_bounded_history.py
uv run --no-project --python 3.14 python scripts/validate_bounded_history.py
```

All three accept `--root` for repository-shaped synthetic/historical sources;
lock/loop and history also accept `--allowlist` for a separate JSON exception
file. They return 0 for clean sources, 1 for violations and 2 for incomplete
scans. No product source is imported or executed. The admission registry in
`runtime/daemon/admission_causes.py` declares each cause's clearer, clear-call
contract, conditional duration and scope policy. The accountant reads the policy
at construction. The checker also requires allowed scopes, attribution and fresh
narrowing-proof owners, host fallback and explicit literal or exactly declared
dynamic scopes at producers. Legacy/sample identities declare independent clearers;
all existing reason, clearer and captured bind-generation checks remain. Unknown native
identity has no safe wall-clock expiry. Clearer existence/call shape does not
prove reachability or eventual recovery.

The lock/loop rule scopes top-level daemon/orchestrator modules and DB lock
owners, expands one level of local/self helpers, and explicitly recognizes the
DB-held TaskQueue publication boundary from #2033. It catches synchronous SQLite
execute/connect and bounded-page helpers directly in async owners, synchronous
DB locks on the loop, and future result waits under DB ownership. Arbitrary
implicit DB methods, routes/subpackages and dynamic callbacks remain outside
this bounded rule (#2042). Existing bounded publication waits remain explicitly
allowlisted; their timeout safety is not inferred from a `.result()` call.

The history script enumerates startup/recovery/cleanup/admission modules and
history tables, reconstructs literal SQL, requires LIMIT plus a filter on a
schema CREATE INDEX leading column or declared primary key, and flags unbounded
paging across loops/turns even with per-page LIMIT. It does not run EXPLAIN,
resolve dynamic table names or certify runtime budgets. A full-page predicate
such as `while len(rows) == 1024` (or `>= 1024`) is not a total page bound.
Finite loop shapes are an unshadowed `range` call with 1–3 integer literal
arguments and nonzero step, or a local `while counter < N` / `<= N` with an
immediately preceding nonnegative integer literal initializer and an unconditional
final `counter += K` (`N` and `K` positive integer literals). Other counter writes,
shared counters and `continue` prevent that exemption; other iteration shapes
are conservatively reported. A nested unbounded loop still fails. Function-key JSON
allowlists document existing debt, including #2034's history cursor and #2027's
retained Coding discriminators; removing an entry exposes that debt. Their
companions exercise the actual CLI with good/bad sources and schema changes;
they are static lint validation, not Product E2E or runtime liveness evidence.

The policy check reads `runtime/remote_access/route_policy.json` without product
imports. It checks forbidden-class IDs against the runtime's independent lock,
the five THR-327 R1 exclusions across HTTP/SSE/WebSocket, the single tracked
policy location, and the tenant-isolation manifest digest. It is static lint,
not connector behavior verification. `--source-root` applies only to the source
boundary scan; the policy check still reads this checkout's shipped policy.

The endpoint check hashes lowercased hostname-like and dotted/dashed IPv4 tokens
against a digest-only PRIMARY test-server denylist. It reads tracked working-tree
text (`git ls-files`), skips NUL-containing binary files, symlinks and submodules,
and ignores untracked files and Git history. Diagnostics contain only
`file:line: private operator endpoint`, never matched content. Exit 0 is clean,
1 is a forbidden token, and 2 is an incomplete scan. Limits are 20,000 files,
2 MiB of listed paths, 16 MiB per file, 256 MiB total and a cooperative 30-second
scan deadline, plus a 10-second Git listing timeout; exceeding a limit refuses
coverage. This is an exact-token regression guard, not a general secret scanner.
The M4 CI VM endpoint family is excluded by manager ruling and needs separate
founder/operator follow-up. Synthetic validation uses documentation addresses
and test-side copied digest configuration; no private values or product imports.

Only recursive `*.py` in `runtime/infrastructure` and `runtime/orchestrator`
are parsed. Explicit daemon import/from forms are forbidden at module execution
time; class bodies and ordinary control flow are included. Syntactic top-level
TYPE_CHECKING/typing aliases exempt their true branches, with else inspected;
function/async-function/lambda nodes are skipped. No allowlist or opt-out exists.
No relative/dynamic import resolution, alias dataflow, callable decorator/default/
annotation inspection or runtime isolation proof is claimed. No business imports,
daemon/database construction or provider contact occurs. Exit 0 means a clean
source scan, 1 means forbidden imports (relative file:line/target and boundary
guidance), and 2 means invalid/missing/empty roots or filesystem/decode/parse
failure. Directory symlinks refuse incomplete coverage. Synthetic sources contain
fail-on-execution sentinels and exercise the real CLI/local gate; this is lint-tool
validation outside `tests/`, not a retired suite or product E2E evidence.

Docs Manual and tenant-isolation workflows are explicit manual-only; neither
is a required path check. macOS packaging remains manual/tag release activity.

## Historical E2E recovery diagnostics

The controller latches the first actually recorded exception/traceback before
diagnostic work; record_error performs no I/O. After the action catch's existing
`record_error("controller-action", exc)` completes, main tries the SAME earlier
`_stage_failure_categories()` call before poison. Its local finally retains the
SAME `if controller.browser` conditional `controller.browser.poison(exc)`
ATTEMPT even if the ENTIRE writer invocation escapes. Earlier safe publication
may precede poison's secondary throw or consumption of remaining time; neither
publication nor poison completion is promised. The outer close/evidence finally,
phase bookkeeping and original selected raw-primary final raise expression
retain their order. When reached, main raises the SAME selected object with its
saved traceback before a narrowly matched production module-entry adapter
translates it. This deliberately changes interpreter-level uncaught output and
selected special BaseException termination; main without handoff preserves
propagation.
Exactly THREE existing owner-only nonrecursive main publisher calls remain:
action catch, close-finalization and post-evidence. Off-owner/reentry skips
without locks/waits. Protected-body caught metadata/I/O/alarm failure is sticky
IF handler/reset assignments complete. Whole-call entry/handler/reset escape
leaves unreached publication/active/latch assignments UNKNOWN; no active/sticky
reset, pending repair or retry is promised.

Optional work uses the SAME effective end=min(global, case, local, observation,
inherited), including after an absorbed alarm. Earlier I/O can consume original
time; no extra slack/reserve is added. Constructor failure, legacy-record_error-
tail interruption, arbitrary later/repeated interruption, crash and hard OS-I/O
remain limits on publication, poison, reaching the final raise and terminal
translation. A frozen earlier projection can be stale; unavailable/null/stale output cannot prove local poison
executed and earns no context/readiness/case/cleanup/health credit. Separate
capture metadata follows the original[] invalidation attempt and preserves
capture/invalidation exception precedence. Writer guards/publication behavior,
signal/clock, context/readiness/sanitation and browser/transport/lifecycle remain.
The only new writer state is finite private claim/completed-check memory.

The private category snapshot and result projection have exact finite keys,
enums, numeric/source/null/stale semantics and no raw text. The reader uses
strict UTF8/JSON, one at-most4097-byte read/4096-byte admission, no-follow owned
parent/file identity and pending-collision refusal. A validated snapshot is
frozen before root loss; export never rereads it. Available/null/stale metadata
supplies no latest/complete cause, capture success, readiness, marks or health.
See [the existing case record](../../e2e/README.md#task-12643-accepted-recovery-case-map-root12610--thr291)
for all thirty R1/R2/R3/X expectations, A/B/D/E four answers, keeper gaps and
full56 EACH3.12/3.14 L1–L7 plus TERM/INT/validator references.

### Historical E05/E07 publication and retained failure isolation

Slice3 replaces the historical collector/publication steps below with actual
browser JSON, local observations and JUnit. The same-runtime checkpoint,
positive resource closure, full50s and first-cause constraints remain. The
current contract is [ordinary lane reporting](../../e2e/README.md#current-reporting-contract--slice-3-of-3-thr-291-seq659).
Healthy53/36/38/23tasks31results and B24→26 remain the strict specification.
Safe failed-E05 pre/C/N/D checkpoints retain29/32/33/36 starts and17/20/21/24
host releases, then exactly two P/W starts/four commands/one P result. No fake
prefix, new boot or renewed end is allowed. Positive state/action/owner/resource/
source/boot/cgroup/time admission precedes allocation; unknown/poisoned/expired
state or insufficient full50s refuses. Independent local E04/E05/E07 checks feed
JUnit; an E05 failure remains red even if E07 passes. Exact native browser
Response bodies now supply the detail/message-page JSON and DOM/public equality
checks before context close. Missing or failed browser JSON fails its case;
source delivery is not a healthy E05/full56 claim. Standard traces/logs receive
known-token literal scrubbing; no original-byte or export-context certification
is part of Health. The following TASK13130 publication protocols are historical.

TASK13130 preserves safely redacted detached scenario/group/first-cause/admission/
finalization claims in the existing FAIL fallback before later collection/export/
cleanup failure. Complete original redaction context precedes projection; string
redaction precedes JSON escaping, and8MiB input/output/string-work,200000 facts and
depth64 bound this publication work. A refused update retains only previously safe
state; unavailable inputs remain missing. No artifact/prefix is manufactured and
strict content/completion/global Health acceptance is unchanged. Sealed safe relay
originals publish independently of a browser join, with parse-once/refusal and
same-snapshot sticky capacity state. The historical Request identity and positive
GET/I/O cancellation observations remain unavailable; native refusal stays strict.
See the current README case/four-answer/keeper additions for actual control scope.

Only the existing aggregate --controls reader boundary is worker-authorized here.
Native H NOT RUN, unsupported proof PROOF NOT RUN; integration INCLUDING actual
CLI callback/lifespan/SessionTracker SKIPPED24342/211270-271; units RETIRED. Actual
control/restoration receipts belong to TASK13118. All56 EACH3.12/3.14,31s/cache,
full1s/BOTH50ms/all content/closure/GC,480/240/720/60/120/900,TERM/INT/four archives
and daily19UTC remain; PR AND main require Source Boundary Lint + Web Lint(Node24),
static only. Normal hooks/nonforce/independent review/scoped QA and manager guarded
merge/main lints/genuine main-only Product assessment remain separate gates.
No worker launch/merge or source-only operational completion follows.

### E07 terminal scope and precedence

Manager step25 accepts exact TASK12776 design37103B/SHA256
`2fd2a058e4297c3e8268069df95a70d23909c3d1c42d2c37263e0b75d376b22a`
after independent TASK12777 PASS — DESIGN ONLY under Founder THR291seq362.
This replaces the older E07 body-catch-only failure-tail wording. ONLY existing
R2-01/X-01 extend in [the recovery case record](../../e2e/README.md#e07-caller-precedence-task12746--accepted12722-12741-root12738),
with EACH accepted finite input→action→FINAL observable→C/H/J subinput, separate
four answers, keepers and distinct risks. Original30/SAME13/ordered56 EACH3.12/
3.14/L1–L7,16sites/full validator/control/admission maps and dynamic20E05/24E07
actual-source joins remain. The case record adds no separate runnable test,
fixture, seam, framework, venue or execution campaign.

`e07.exercise` keeps workload/body catch/final save under the original case,
offsets16/28/36/42/50/C50/G and all saves/marks. The terminal BaseException guard
reserves the actual combined outgoing/object/saved TB BEFORE recorder/release,
including finalizer-only B/C. Save B/failed[] C retains local precedence over
body A/body-recorder D; save success after D leaves D outgoing. Completed raw
W=A/earlier P, savedTB/primary/creator remain separate and immutable; no masked
input is reconstructed or refused/unfinished creator repaired. Saved suffix plus
real rethrow frames remains, with interruptible tuple stores/reservation/claims/
seals and further signals; no guaranteed delivery or frozen exception object.

Release requires authentic SAME live last E07 phase-end identity AND exact
built-in-list absence of ALL timer_phases immediately before deletion. Positive,
native and expired residuals ALL refuse. Missing/malformed/unknown/interrupted
proof retains the case, never enters wrapper publication, independently syncs
current owners only. Absent case invents no owner/deletion/publication; unmatched/
unregistered retains, earlier authentic SAME object qualifies only with empty
phases. No numeric guess, phase clearing/copy/renewal or generic timer cure.

This preserves residual custody against deletion-caused widening under ordinary
sequential objects: sole main-thread phase appender, sole E07 caller after returned
threads, no appender/callback/await/yield between successful proof and deletion;
raising signals abandon that branch. Recheck this premise on source changes.
F1 before-effect phase deletion with T<Cend<G, now>Cend retains expired authentic
Cend and refuses main capture. Positive/absent-case residual timer admission
weaknesses remain pre-existing completed possibilities, not UNKNOWN or cured.
After-effect empty-list release may conditionally allow capture; no atomicity,
rollback, restored duration, hard timing or unregistered-release guarantee.

When eligible, deletion and publication/current-owner sync are independently
attempted when reached despite save/recorder/deletion error. Completed incoming
outgoing/TB wins locally; without one, first completed tail assignment wins.
Later recorders cannot replace it/W or retry publication. Normal success has
ONE existing publish/internal sync, no extra success sync/workload/save. Actual
before/after-effect deletion/publication/sync and queued-signal/rethrow limits
remain; attempt alone proves no effect or completion.

After E07 EXIT, authentic expired case/empty phases/ALL other original effective
bounds positive can permit unchanged main fresh full BOTH-store capture/token
union and sanitized partial failure/scenario/browser staging BEFORE fallible
joins. Positive G alone is insufficient: local/observation/inherited bounds,
poison and saved transport caps remain. THREE main publishers/conditional poison
ATTEMPT/full W-TB-H0-token-frame-head-claim joins remain; capture B→[]→B versus
failed[]→C, preparation-expiry-without[], full-context readiness/withholding,
frozen category read, sticky collection failure through root loss, C60/E120/E-1,
safe initial FAIL and terminal committed replacement stay. No last-good/bearer-
only/raw rescue, E07 retry/capture/save, closure/delivery or Product credit follows.
Safe partial bytes may coexist with FAIL/variants={}/false cleanup flags.

Candidate **NOT RUN**; intended-failure/restored-pass **PROOF NOT RUN**;
sensitivity **UNPROVED** for EACH R2-01/X-01 subinput. Actual failed venues are
not unavailable-support exemptions. Source/AST/diff inspection, required durable
`scripts/local_ci.sh all`, Source Boundary Lint and Web Lint (Node 24) are
static-only, never behavioral/test-authoring/Product PASS. Python units RETIRED;
general integration INCLUDING callback/lifespan/SessionTracker SKIPPED24342/
211270–271. No local/PR Product or protected12/mutation/restoration/repetition.

Latest assessed40025778820 remains FAILED/HealthFAIL47/EACH56UNKNOWN-null/zero
recordedPASS/final_missing/direct83/cleanup-export ValueError. BOTH selected
HRD2:S:AC:AL:02:02:A:E establish alarm leaf/action/exhausted case minimum/tie only;
CONTEXT_VALIDATE:F decoded predicate rejection only; no operation/[]/writer/
bearer/PR1180 cause. Actual TERM15/3.12-INT2/3.14 witnesses/closure diagnostic-only.
Earlier failures and source/static history stay attributed, seq388 hypothesis
unproved/seq390 E07 LAST corrected. ROOT12738 owns complete byte-exact17554B/
fe621dbd ledger WITH ALL22 prior advances/current step25, failed12753/12755/
BLOCK22272 and old12724 OPEN/UNKNOWN native custody/effects/retirement. No reset,
identity swap, journal clear, consumed362 reuse or manufactured closure follows.

Daily19UTC/standing MANAGER277 reviewed-main-only admission, ALL56 EACH3.12/3.14/
FOURarchives-allmembers/source-event-run-attempt-tree/realTERM-INT/timing/cleanup/
nativeHealth,480/240/720/60/120/900,31s populated-cache isolation, locked dependency
integrity/registry/install/public API-browser-CLI-result-audit remain. Protected12/
mutation/restoration/repetition unauthorized; abruptR/E04cap/persistentStop HELD;
100MiBfitUNPROVED;Mac11743unimplemented11640budget3of3 exhausted. No product/schema/
auth/permission/privacy/access/budget/schedule/monitor/SLA/Jenkins/Mac/provision/
host/deploy/restart changes. Fresh independent FULL review then same-final-head
scoped SOURCE QA, hooks/nonforce publication and SAME manager guarded merge/
independent remote confirmation/exact-main TWOstatic remain separate gates before
its later reviewed-main Product decision; every push renews them.

### First-recorder/native-log source

Current step17 manager acceptance of TASK12768 (33947B/SHA256
7446d38710ee11ff65c955b60ab5b2a33f175b3dc24f47ac9378f083d82ed981) after
independent12769 DESIGN ONLY PASS selects TASK12770's diagnostic-only original-G
eligibility replacement and the [SAME13 keeper four answers and limits](../../e2e/README.md#first-recorder-and-native-log-observations-task12758--root12738):
R2-01/02/03/04/05/08, R3-01/06/07/08/09, X-01/02. Each finite input/action has
an independent observable/final transition and distinct C identity/propagation,
H actual hosted OS/native-log, J serialized noncredit risks. No runnable case,
injector/verifier/venue/test-only seam is added. Original30 rows and R2-06/07
precedence, ALL56 L1–L7 membership/order EACH3.12/3.14, sixteen browser sites
and complete validator/admission/control references remain unchanged.

Raw W/object/savedTB/primary assignment precedes optional work. Only inserting
owner identity can complete its own once-only snapshot; reentry, off-owner,
prior P/later SAME object, pending/refused/interrupted/partial claims cannot
complete later. Pin constructor G once; require exact finite non-Boolean type/
value, unchanged deadline and still-positive ORIGINAL G at diagnostic admission
and completion/send. Invalid/missing/drifted/expired G refuses. Inner expiry
alone permits failure reporting, never workload renewal, a fresh end/reserve,
timer relaxation or C/E borrowing. Workload effective_end/remaining/phase/bounded/
_timer_sync/publish_end, action/SQL admission, THREE publishers, capture/prepare/
close/evidence and C/E rules remain unchanged. New raising interruptions stop
optional work through the existing handlers; no status recomputation masks them.

Map at most 32 saved TB nodes and16 actual phases through reviewed code objects
and immediate require caller only. Missing/unrecognized/overflow origin is UN,
not a guessed ancestor. The exact23-byte `HRD2:S:SS:OO:BB:TT:R:F\n` closed grammar
exports only stage/origin/actual owner/timer-tie/restoration/first-minimum labels.
One creator observation classifies F=P/E; a complete malformed bounded read
may yield U with BB=TT=00. F=P/E requires BB01..1F and TT01..7F. Exceptions or
unfinished assignments refuse rather than complete UNKNOWN. UN is independent
of F; no raw clocks/errors/paths/frames/locals/context/token leave memory.
R=P requires the genuine phase/bounded creator before ORIGINAL restoration;
R=A is first-recorder state. Missing fallback attributes own no tie, inactive
inherited infinity alone is a sentinel. Actual G+L05/05 is calculated, never
hardcoded. No terminal resample/repair/known subminimum inference. Same-source
receiver refuses old21-byte HRD1:S; historical logs keep old meanings; HRD1:C
is unchanged. First P/later H0true and first E/later H0false after restoration
are possible; historical H0 never rewrites first facts or original G.

ONE atomic nonblocking/CLOEXEC anonymous directional pair is scenarios-only;
private pass_fds/argument, parent S release immediately around ONE Popen before
owner.add/wait and child adoption/OS-state validation/CLOEXEC before constructor/
observer/exec descendants preserve conditional custody. Ordinary setup decline
uses original single launch; actual Popen failure/interruption never retries.
Unknown registration/release/custody stays UNKNOWN; no fork-only/same-UID fence.
Original adapter decision precedes one charged nonblocking send requiring full
module/token/frame/W/TB/head/historical-check/nonce AND own complete snapshot
claim/owner and complete H0 claim/nonce/category/Boolean. H0true/false retain
meanings; missing H0 gives original selected status1 without a packet. Encoding
and ONE MSG_DONTWAIT send recheck ORIGINAL G; no success/constructor/unselected/
replaced-head/tail/exhausted-G send or status83/argv/direct-exit selection guess.

After original-loop real direct exit, saved code/phase/finalization and log
closure, SAME command end/alarm governs ONE charged513-byte consuming recvmsg.
Only exact complete grammar/no ancillary/flags permits ONE charged1-byte PEEK.
ANY second tuple including b'' refuses ALL; only exact second EAGAIN/EWOULDBLOCK
permits custody/end postcheck, complete R release and prewrite end check. No
third call/retry/drain/new poll/reap/wait/EOF inference/cleanup-export receiver.

Each eligible controller observation or first collection failure/unavailable
site consumes ONE <=512B fixed-ASCII direct unbuffered os.write to unchanged
inherited fd2, including the regular cancellation launcher.log destination
or a blocking native pipe. No dup/reopen/flags/buffering/flush/readiness wait/
helper/retry/reserve/shield/timer extension/deferred/postcommit work. TimeoutError
precedes OSError; ordinary short/error consumes UNKNOWN chance. Real alarm/
RuntimeError/KeyboardInterrupt/SystemExit ends optional work and propagates
through original handlers, preserving actual child phase exit/interruption.
Finite bytes/Python-call limits promise no kernel-call count, I/O latency,
retention/durability, cleanup opportunity or repeated-interruption immunity.
Blocking output may prevent cleanup or even E entry; no fabricated child error.

Collection windows distinguish context read/decode/validation and scenario
read/decode/merge, plus ROOT/token/presence/raw-next/text/redact/image/required/
UNKNOWN. Original raw/TB/sticky incomplete precedes a first F/U claim across
C/E; no recollection repair, logging in signal handlers or raw rescue. Context
`[` versus `[]` and malformed scenario are source counterexamples, never
historical cause proof. Original absent-context policy, frozen reader,
independently eligible C ports/root removal, E-1/safe FAIL/variants={} and final
replacement remain. No new work in publish/after commit, marker decoder or
result/health/readiness/cleanup credit; THREE category publishers and capture
A then [] invalidation B precedence remain. E05's20/E07's24 dynamic source joins
consume genuine later hashes, never pinned old receipts.

Candidate **NOT RUN**, intended-failure/restored-pass **PROOF NOT RUN**,
sensitivity **UNPROVED**. Required guarded `scripts/local_ci.sh all` through a
durable job and exactly Source Boundary Lint / Web Lint (Node 24) are static
only. Normal hooks/nonforce publication, independent FULL review, same-final-head
scoped SOURCE QA and manager guarded merge/exact-main two-lint receipts remain;
every push renews gates. No branch Product E2E/test/build or protected proof is
allocated. Units RETIRED; integration INCLUDING callback SKIPPED24342/211270–271.
Latest40011623903 FAILED/HealthFAIL47 and EACH56 UNKNOWN/null/zero recordedPASS,
final_missing/direct83/BOTH CONTEXT_VALIDATE:F decoded-predicate rejection then
root-loss sticky incomplete export persist; no[]/writer/bearer/first-cause proof.
The E07/AL exhausted-inner/positive-G route is conditional source feasibility,
not historical causality. Actual failure is no unavailable-capability exemption;
TERM3.12/INT3.14 diagnostic-only, PR1180 cause unproved. Complete step17 ledger/
ALL22 retained integrity entries/prior attributed addenda remain byte-exact references, including
old12724 UNKNOWN custody/effects/retirement and consumed ONE362/12741 history.
Source delivery is distinct from Product/reset/test-authoring acceptance.
Daily19UTC and later manager-owned reviewed-main-only Founder277 verification,
original480/240/720/60/120/900,31s isolation and exclusions remain unchanged.

The accepted12707–12708 / TASK12709 terminal observation extends the
[existing recovery record](../../e2e/README.md#advisory-terminal-interpretation-task12709--accepted12707-12708).
Actual W is `_failure_raw["first"]`, its original object/saved traceback, never
a category slot/latest cleanup error. Before the first initial owner check
prepared with W, one setdefault claim binds W and an invocation nonce. Only the
winning nonce can store ONE complete immutable observation for SAME current W.
No-W checks remain unassociated; no retroactive join or later repair of pending
claims. Off-owner/reentry/sticky skips observe nothing. Its SAME original
monotonic/effective_end comparison runs ONCE; unchanged _failure_error category
and actual Boolean complete before the true TimeoutError/false continuation.
Other checks/handlers/order stay; no extra clock/check/timer/publisher/reserve.
Interrupted/partial assignments remain UNKNOWN without handler/finally repair;
completed history never establishes eventual publication.

A narrow catch encloses only the original final main raise expression, verifies
actual raw/primary/caught-object/saved-traceback identity and new main head/next,
stores immutable real references with module token/frame, then BARE RAISES.
The actual module boundary verifies fresh token/frame, caught object, module
traceback head and EXACT following stored main head, plus claim/nonce/W/enum/
Boolean. No earlier arm, matching text/class or same object at another site
qualifies. No wrapper frame is added to unselected tracebacks; the private main
parameter serves real production entry, and imported Controller is unchanged
apart from finite private per-instance memory.

Complete selected handoff+observation emits exact built-in int `80+2*k+b`, b=0
positive/b=1 exhausted: unicode0=80/81, timeout1=82/83, interruption2=84/85,
assertion3=86/87, value4=88/89, io5=90/91, runtime6=92/93, other7=94/95.
Precedence is unchanged; `other` needs complete evidence. Positive is not
publication; exhausted identifies no winning inner bound/cause/final state.
Complete selected handoff without matching observation gives noncategorical1.
Selected ordinary/special BaseExceptions (including SystemExit0/KeyboardInterrupt/
GeneratorExit) become `raise SystemExit(status) from None`, replacing automatic
uncaught traceback/special handling. Interruption enum is not OS-signal proof.

Only otherwise-unselected EXACT built-in SystemExit with an underlying int within
signed64 whose low byte is80–95 normalizes to1 (direct80/aliases336/-176).
Built-in int operations bypass subclass overrides; no arbitrary conversion or
code mutation. None/noninteger/Boolean0–1/noncolliding/outside-signed64 keep
handling, as do normal0, argument2, constructor and other unselected failures.
Dynamic/stateful SystemExit subclasses, pre-entry/native/interpreter collisions
remain unisolated. This is the existing direct Linux64 CPython3.12/3.14 boundary.
Interruption anywhere can prevent handoff/exit; interpreter finalization may
change intended status (including120) or receipt. No shield/repair/synthetic
traceback/stderr/hook/atexit/os._exit/supervisor/new I/O is supplied.

Documentation is the ONLY new interpreter. Runtime retains literal actual scenario
phase.exit, requiring genuine completed source/admission/event/ref/run/attempt/
SHA/tree/interpreter/controller-command provenance and exact built-in int80–95;
no bool/string/float/coercion/modulo on recorded exits. Reserved byte NEVER proves
encoder entry/cause, even with all joins: only consistency with a candidate
category/first-check pair under this source; encoder entry is not independently
proved. Other/null/partial/negative/old-source/wrong-type is UNKNOWN;1 is
noncategorical;0 gives no case/health acceptance;120 is outside the table.
Launcher_exit1, interrupted scenario exit=null and later reaped controller exit
remain distinct processes/times. TERM3.12/INT3.14 witness/signals15/2/closure/raw-copy
acceptance is unchanged. Requirements1–3/Product-reset remain INCOMPLETE; no
local encoder/poison/I/O/sanitation/cleanup/health/native-cause credit follows.

The same existing record extends R2-01/R2-05/X-01 rawA/laterB and reached/bypassed
final raise/positive-exhausted; R1-11/R2-08/R3-06 no-W/partial/nonce/reentry/sticky/
interruption/collision/success/unselected/selected BaseException subinputs;
R3-07/R3-09/X-02 completed carrier/null-negative-source-type/frozen FAIL and12649
precommit-versus-terminal joins; existing TERM/INT two-process signals/reaping.
Four answers/keeper gaps and distinct C/H/J risks cover EVERY named row/subinput,
with no test-only seam. H owns real process/emission/assignment; C actual object/
traceback/check/attempt; J consistency/noncredit cannot prove encoder/poison/I/O/
cleanup. Other30-row/A-B-D-E/accepted12693/delivered12649-12675-12697/56 EACH/
16-site/full validator maps remain by reference. Behavior NOT RUN; intended-
failure/restored-pass PROOF NOT RUN; sensitivity UNPROVED. No control/mutation/
RED-restoration-GREEN/repetition campaign or new venue/tool/driver is authorized;
a genuine native failure is not an unavailable-venue exemption or test-authoring
PASS.100MiB suffix-fit remains unproved; protected holds remain.

The accepted12693/TASK12697 extension implements only requirement4: optional
useful actual reader disposition. Requirements1–3 (first-writer reachability,
effective internal bound, owner/reentry/sticky/publication disposition) stay OPEN.
`diagnostic_read_observation` is a result sibling with exactly schema/source_sha/
state/outcome, strict int1 (not Boolean), admitted lowercase40-hex source, state
at most9/outcome at most18, compact validated UTF8 at most256B. Invalid source
omits BOTH optional projections; internal source_unavailable is never exported.
The local immutable tuple starts unknown/null; optional positive-SAME-C pre-call
admission says only checkpoint reached. Mandatory snapshot/error assignment
precedes separately contained optional completed freeze; failure cannot skip
operations/read-error/incomplete/cleanup_time or replace first/primary errors.
Only a genuinely skipped owner boundary, positive C, unattempted sole reader,
initial U/null and no read latch can freeze unreached. Expiry/interruption leaves
previous history; no rescue observation or time renewal. Completed outcomes are
root_unset/root_missing/coord_missing/final_missing/refused/available only on
actual completed returns. Literal missing/missing_ok rules, ONE original private
read and every descriptor/directory exit/check remain; Timeout escapes and
provisional available cannot survive exit failure. Export copies frozen memory.

The exact joined matrix and four-answer case extensions live in the
[existing recovery record](../../e2e/README.md#optional-reader-disposition-and-raw-copy-checks-task12697--accepted12693):
unknown/admitted permit U or validated A and null/error D; unreached permits
ONLY U/null-D; completed available requires A, every other completed outcome U,
and all completed rows permit real later D errors. Necessary category/controller/
snapshot/source and finite slot types/enums/numeric range are checked; other
launcher slots keep existing consumers. Null/stale snapshots give no latest,
error-free/readiness/cleanup/PASS inference. Both absent members are unobserved.

Aggregate keeps baseline's read and adds exactly ONE read/decode EACH of the
already exported TERM/INT launcher/result.json, authoritative against each
cancellation.json embedded copy. No cancellation/private-file edit or fifth
artifact. Strict per-file pairs hooks retain unrelated last-key semantics,
16 strong-reference selected duplicate records/fixed masks plus overflow, and
fixed root duplicate/ANY hidden metadata-bearing launcher_result summaries.
Present/shadowed metadata rejects relevant selected duplicates/overflow and
raw-only/embedded-only/presence/value/source/selected-relation mismatch; both
copies must validate and compare with exact types at fixed depth. No whole-result
equality or unrelated duplicate ban. Valid source-coherent BOTH-absent copies
remain legacy/unobserved. Explicit compatibility delta: malformed/invalid-encoding,
nonobject/unreadable raw legacy files and raw/embedded source disagreement now
FAIL; missing/empty already FAIL. Historical evidence is not reread/relabelled.
The cap bounds bookkeeping ONLY, not complete-file/JSON allocation, bytes/depth,
RSS, OS-I/O or time. No new cap/retry/reserve/streaming framework/fit claim.

Separate local baseline decode/metadata catches retain readable rows for ORIGINAL
content/aggregate/admission groups. Cancellation independently attempts raw and
row reads and separately validates selected metadata, adding at most ONE fixed
`TERM: invalid diagnostic metadata` / `INT: invalid diagnostic metadata` error
per label; baseline fixed labels are e2e-3.12/e2e-3.14. No exception/rejected-byte
echo. Every readable row still enters original status → row admission → embedded
admission → cancellation/timing group, with its OWN original short-circuit/errors.
Metadata never replaces ordinary validators or jumps to their catch. Missing/
empty/failed-job/errors/health/summary/exit/signal/witness/closure meanings remain.
All30 rows/unaffected12686 additions/four-answer keeper gaps/H-C-J risks,56 EACH
order/16-site/full validator maps and delivered12649/12675 assertions remain.
H observes real process/file/exit, C propagation/bounds, J serialized relation;
J cannot establish actual I/O, poison, sanitation or cleanup. No test-only seam,
new runnable test/verifier/venue or case/control/proof campaign is allocated.

Current parent-attributed39803512986 remains FAILED/HealthFAIL47/BOTH56UNKNOWN-null,
zero recordedPASS/no provedUNREACHED, scenario1/fallback-only/cleanup-exportValueError,
both cleanup flags false despite absence observations; initiating action/cause/
internal clock UNKNOWN, npm success. TERM/INT actual signals15/2/witness/closure
PASS is diagnostic-only; JOB5283 completed0/four archives32members357878B is
COLLECTION ONLY under parent step20 authentication. This failure is not an
unavailable-venue exemption. Corrected behavior NOT RUN, intended-failure/
restored-pass PROOF NOT RUN, sensitivity UNPROVED. Product/reset INCOMPLETE and
ownership_evidence_complete=false UNKNOWN persist; earlier evidence below is
historical at its own source, never current-head behavioral verification.

Unchanged Owned cleanup runs FIRST. Category read, valid-only collection,
individual existing port probes and one identity-checked owned-root removal/
literal absence observation proceed independently while the SAME original60s
reserve remains positive. Owned timeout/expiry stops new cleanup; per-port1s is
clipped to remaining time. Missing port observations are unknown. Staging,
closure and cleanup failure are sticky through later read-only recollection/
export; actual root absence never certifies process/unit/group closure.
Original120s export performs no rescue teardown. Serialization, sanitation,
required-detail checks and pending-file writes precede the final commit. SIGALRM
is retired process-wide (including queued delivery) and disarmed before checking
the SAME original export end minus one second and atomically replacing result.json.
Successful replacement is terminal: no later deadline/alarm handling reclassifies
it or depends on another write. Precommit failure preserves genuine initial FAIL
when replacement never commits; incomplete detail has variants={} and BOTH
cleanup.ok/timing.cleanup.ok=false in every fallback. The existing bounded FAIL
fallback restores the alarm and checks the original export end before replacement;
initial publication failure is never represented as a persisted FAIL. Admission
is cooperative: OS I/O can overrun or a crash can interrupt it, with no hard timing,
fsync/crash durability or actual product acceptance claim. Required-member/native
health rejection and complete-context raw sanitation remain unchanged. The
existing R3-07/X-02 and D/E authoring answers cover these final transitions;
other accepted cases and memberships are retained.

Corrected behavior NOT RUN; intended-failure/restored-pass PROOF NOT RUN. Native
39765942783 remains HealthFAIL47/all56 EACH UNKNOWN/zero recordedPASS/no proved
UNREACHED; scenario exit1 and cleanup/export ValueError have no recovered
initiating cause. npm success, diagnostic-only TERM/INT PASS and JOB5234 COLLECTION
ONLY retain their attribution. Prior historical failures/unknown ownership and
product/reset INCOMPLETE remain; no new behavioral/test-authoring PASS follows.
Source/AST/diff/lint evidence is separate. Units RETIRED; integration INCLUDING
callback SKIPPED24342/211270–271. Protected proof/repetitions remain unauthorized;
no local/PR E2E, new verifier/venue or workflow/manifest change. Daily19UTC,
all56/two cells/signals/four artifacts/480-240-720-60-120-900 and two unconditional
lint-only merge checks remain. Independent FULL review and same-final-head scoped
QA, normal hooks/nonforce publication and manager guarded merge remain required.

## Integration environment and retained observations

## Historical PR1022 finite roster L/W observations

Engineering_manager TASK10553's continuation, citing Founder THR296seq24/37,
retains the accepted finite selections and their authentic historical receipts.
The former `pr1022-roster-selected` PR entry is superseded by merged
PR1025/THR291seq69; it is absent from current CI. Normal publication now starts
lint/static checks only. The retained feature/platform/original callback sources
are not automatic merge gates; missing behavioral proof remains missing.
Product E2E retains its daily default-branch 19:00 UTC schedule plus main-only
`workflow_dispatch`, with ONE manual run allocated to root TASK-11897 under
Founder THR291seq247 and no local E2E target. Python units and
their gate remain RETIRED; broad integration remains SKIPPED THR243seq42.
The live daemon host cannot execute integration, even through jobs.

The seven historical disposable Ubuntu shards used actual PR-head checkout, frozen Python
3.14 dependencies and Node24. L1 includes all accepted C1/C2/C3 parameters;
L4 includes all accepted C4 parameters; L5 includes exactly six non-restore
parameters; L7 includes all ten contexts; L8/L9 include only their three/four
early CLI argument refusals; W10 includes all four locale/viewport parameters.
Only W10 selects the standard GitHub-hosted Ubuntu 22.04 image; the L shards
retain `ubuntu-latest`. The actual runner image appears in the hosted setup
log, alongside the existing Python/Node and selected browser/tool receipts.
Verbose pytest output and JUnit record expanded IDs and actual outcomes. These
early refusals are not successful maintenance or physical no-write proof.

The existing parent accepts optional `--roster-output`, `--roster-old-reader`
and `--roster-browser-tools` before `-- pytest -m integration <explicit nodes>`.
That mode refuses whole-file/directory, unit, M and unknown selections before
pytest imports. The output must be an empty private `evidence` directory under
an explicitly selected, private `happyranch-roster-*` invocation directory.
The old reader must be its independent clean `old-reader` checkout at exact
b3179b123fddbb0f0f604ed9e0d148f1b23455f3. Parent and real C5 child record and
compare git, imported module and interpreter origins. Ambient old-reader env
alone is never propagated. Default parent invocations are unchanged.

W10 installs @playwright/cli **0.1.18**, playwright and playwright-core
**1.63.0-alpha-2026-08-05** (Apache-2.0) only into invocation-owned `tools`;
the actual supported Playwright install command places Chromium in its owned
`browsers`. Registry integrities, the actual transient dependency lock, package
versions, browser revision, executable paths/hashes/versions and explicit
browser config are retained. `tool-file-origins.json` records a byte-identical
private Node copy and before/after modes for the invocation-owned unpacked
CLI and Chromium executable, prepared with mode0700 without changing bytes.
The parent retains its non-group/world-writable file checks. Its closed
`browser-binding.json` is validated
before launch; malformed/mismatched descriptors must refuse before pytest.
Private `node`/`playwright-cli` shims preserve the parent's original closed PATH,
provider stubs and callback. The selected browser uses the isolated built SPA
and fixture API with explicit `chromiumSandbox: true`; the real owned CLI
launch must succeed before scenarios. Its command, exit and stdout/stderr are
retained even on refusal, without a sandbox-disable fallback. Update
notification is disabled. No project dependencies,
global tooling or execution policy changes follow.

W10 exposes invocation-owned `NotoSansCJK-Regular.ttc` and its OFL-1.1 copyright
through a closed, hash-checked data-only font descriptor. It prefers the existing
runner's `fonts-noto-cjk`; otherwise normal authenticated configured Ubuntu APT
download verifies exact version/archive SHA256/size before `dpkg-deb -x` extracts
data without package scripts or a global install. The runner's configured
`mirror+file:/etc/apt/apt-mirrors.txt` transport
requires that exact root-owned regular file without group/other write access;
its complete bytes/hash and validated Ubuntu archive URIs are retained. APT
authentication and Ubuntu release-origin checks still apply. No source is replaced.
Package origin, integrity,
license and font hashes are retained in `tool-file-origins.json`. The feature-only
parent creates a private fontconfig mapping and cache (Chinese selects the SC
family) while retaining isolated HOME/XDG/PATH, original guards, browser pins and
sandbox. Malformed, mismatched or unowned font bindings refuse before pytest.
Actual child fontconfig selection, painted-text platform fonts and PNGs remain
separate evidence; glyph counts alone are not visual readability proof.

The real C10 recipient boundary records both options' DOM, hidden ancestry,
accessibility roles/names, exact accessible locator count and hit-test geometry
before the original unforced click. Diagnostic JSON, CLI output and screenshots
survive failure. Locator/component correction awaits that actual admitted
observation; no hidden-role, force-click or synthetic submission fallback exists.

The integration-only `tests/helpers/human_team_history_fixture.py` retains
feature-authored schema1 literal DATA and inert explicit-profile setup. Cleanup
B removes its current old-document graph seeder and C3's template-publish denial
with the removed compiler/route. Ordinary worker management/policy denials remain.
The current C5 cases retain real human/default/legacy-agent roster publication,
unknown-version authority refusal, profile registration, exact eight workspace
link classifications, unchanged row/file readbacks and closed same-runtime
reopen. Their result is `current-authority-reopen`; they create no workflow graph.
Compatible cross-root restore retains its separate HELD positive prerequisite.
Current-source capture probes do not request old graph admission. Only the
independently selected exact b317 schema1 positive control runs its historical
migration/activation path, after the unchanged measured capture. The b317 schema2
negative remains read-only and refuses. Candidate source is never used to fill
missing historical runtime services. General integration remains SKIPPED; these
source changes supply no execution, maintenance or portability qualification.


The selected mode retains passing and failing temporary scenario evidence
before parent teardown, including real screenshots, C5/C7/refusal receipts,
native C4 witnesses, feature-owned daemon logs and independent final
task/result/audit/recovery/job readbacks for selected C2/C4/C7. The feature
provisions the actual Engineering manager workspace for its legacy C2 controls;
C7 verifies the shipping workspace-owned XDG cache while retaining exact
parent HOME/config/PATH and original stub/identity gates.
The C7 complete prompt expectation includes the canonical AgentDef final newline.
Localized browser CSS selectors preserve literal label text before JavaScript
quoting so Chinese labels reach the existing exact focus/model/geometry oracles.
It exports an artifact inventory with original paths, hashes and byte sizes, actual child
exit, source and tool bindings. Fixture credentials/config/DB files themselves
are excluded. Each shard uploads adverse and successful logs/receipts with
run/attempt identity. Missing/incompatible tooling is an environment failure;
submission, metadata, a prior-head receipt or binding refusal is not scenario
PASS or a causal RED.

The feature parent checkpoints owned scenario files every ten seconds and
retains `.happyranch/daemon.log` before fixture teardown. Each selected feature
case appends and fsyncs start/setup/call/teardown outcomes, durations and actual
tracebacks to `pytest-phases.jsonl`. A start without a terminal phase is
incomplete evidence. `parent-checkpoint.json` binds in-progress file snapshots,
including partial logs, and has no exit/outcome claim. The final parent receipt
remains separate; retention errors fail visibly and are recorded in the receipt.
SIGKILL can leave only the last checkpoint and phase prefix, never a final PASS.

Feature-only deadlines are 70 minutes for pytest inside the parent and 75
minutes for the workflow command; the existing hosted cap remains 90 minutes.
The parent first interrupts pytest for fixture cleanup, then closes its exact
owned group. Deadline exit124 and catchable signal exits remain failures even
if subsequent cleanup exits0. Native reentry completions/release waits are
bounded at 60 seconds, writer/cancellation release waits at 180 seconds; missing
barriers fail without advancing the original scenario oracle. All 224 C4
parameters remain selected. These diagnostics address missing failure evidence;
they do not establish the cause or repair of run38039978998's C4 failures.

W10's exact accessible option name is `consultant_headdefault` (and equivalently
`consultant_codexdefault`): adjacent text spans have no separating text-space.
Actual fe94 DOM/AX/hit-test receipts establish this locator correction. Visible
unforced role-option selection and every original request/readback/focus oracle
remain required for all four locale/viewport cases. New-head screenshots and
behavioral success remain pending; the locator premise failure is not product RED.

Run 38099858029 at `6472d886` reaches the actual worker click/send/navigation in all four
W10 cases, then fails finite HTTP settlement. The owned proxy buffered the
shipping persistent thread SSE bodies. It now forwards real upstream SSE headers
and frames, distinguishing header-ready streams from finite requests. An idle
stream stays open until actual browser disconnect, fixture cleanup or its owned
30-minute deadline; deadline/forwarding errors fail visibly. Every original
request/readback/locale/focus oracle remains. `C10-http-prefix.json` retains
requests, stream lifecycle and completed screenshot/action prefixes even on
failure; it does not substitute for `C10-browser-receipt.json` and all 29 rows.
Source proxy controls are diagnostic evidence only; new hosted C10 proof is owed.

This entry first collects genuine finite baseline/failure. Accepted causal
controls, byte-restoration/GREEN, five isolated and five affected-sibling
repetitions, screenshot inspection and independent exact-head review/QA remain
separate required evidence, never inferred from a baseline. No M selection,
compatible restore, systemd service/mask operation, reboot, live migration,
new-package-positive closure or after-M browser proof is released here.

Retained integration selections use the launcher
`uv run python tests/helpers/integration_parent.py -- pytest ...`, which establishes a
fresh temporary HOME/config/cache/daemon registry before pytest or runtime imports.
Nested `uv` commands use the parent interpreter through `UV_PYTHON`. If that
interpreter belongs to a venv, its own `pyvenv.cfg` path supplies the exact
`VIRTUAL_ENV` and `UV_PROJECT_ENVIRONMENT`; ambient environment selectors are
not copied. The parent uses a closed uv cache, ignores uv configuration and
refuses downloads or synchronization. Before pytest, a bounded ordinary-user
`uv run python -I` stdlib observation must match the parent executable path,
SHA256, prefix and Python version. Its source/revision receipt is retained in
the command log. A mismatch refuses before product imports or test bodies.
It uses only source-hashed deterministic Claude/Codex/OpenCode stubs and an exact
candidate-Python/tested-source completion CLI. Every plan is explicitly written
through the test plan fixture and hash-approved; missing/stale/unexpected or
nonexecutable identities fail visibly before execution. Intentional no-ops require
explicit plans. Stub argv witnesses retain only fixed flags/counts and digests;
callback witnesses bind the actual CLI source. No provider PATH fallback or model
network request is permitted. Web keeps its existing selection.
The Mac definition-owned launcher names this parent explicitly inside its
`run_bounded_output.py` child command, preserving the pytest arguments, exit and
1 MiB log tail under the guest's shared deadline. The guest's direct pytest
prefix handling does not rewrite nested wrapper argv. The committed parent
requires Git for real HEAD and source-cleanliness validation. The Mac guest
installs `bash curl iproute2 git` with no recommends, validates Git through
the existing bounded command, and records its version and resolved package
identities. External installer stand-ins prove command composition only;
actual apt/Git installation in the pinned arm64 image requires the authorized
guest run. Registered stubs restore the temporary callback/Python bin directory before the
unchanged identity gate, including after uv prepends the project environment.

Only the original concurrent alpha/beta two-org case opts into the observational
`tests/helpers/two_org_prelaunch_capture/sitecustomize.py` helper. It calls the
original `_run_agent` unchanged, records only escaping pre-session exceptions for
alpha/beta TASK-001 and rethrows unchanged. Records contain closed class/symbol/code
identities and authenticated source SHA/digest, never exception text, notes, prompts,
tokens, paths, locals, argv or environment. Each task has at most one private atomic
record <=1KiB; unknown identities stay `unknown`, and failed capture stays unavailable.
The guest collector accepts only owned, complete, unchanged, private records and
an independently supplied `--source-sha` alongside its existing `--source`; no source
identity means unavailable. Existing 64KiB diagnostic/8192-byte input limits,
deadlines and cleanup remain. This adds no Jenkins submission, source overlay or
pin change. Historical two-org cause is UNKNOWN, and the 28 unavailable systemd
nodes remain UNTESTED. SSE acceptance retains bounded first-frame admission,
heartbeat/no-action controls, causal revoke/remove/reopen assertions and owned
failure-path cleanup; a timeout is never credited as stream closure.
The two-org observer's static identities include the inspected pre-session active
policy resolver and authenticated selector readers. Loaded callable code must match
independently compiled, hash-verified source; copied filename/name or `__wrapped__`
labels alone cannot admit changed code. Only exact built-in exception type identities
are classified as known. All custom Python exception types stay unknown, including
genuine workspace-integrity and docstring-only policy/agent errors: copied constructor
code and a self-consistent `__class__` closure cannot authenticate the defining type.
This deliberately reduces test-only observation specificity; it does not verify
custom-class identity or change the original return/raise behavior. Unlisted inner
frames remain unknown. Full DIY acceptance records failure-only readiness facts through the
shipping `remote_access.cli readiness` command (5-second deadline, 8192-byte cap),
closed gate categories/booleans and owned connector/fake-daemon state. Observation
failure stays unavailable and preserves the original exception and finalizers;
raw command output and configuration are never exported by this observation.
Historical unit controls are retired; actual resource absence still requires
disposable execution.


## Focused runtime-copy diagnostics

The runtime-copy harness's sanitized diagnostic fields have a focused check:
`PYTHONPATH=$PWD python3 -m pytest scripts/test_runtime_copy_diagnostics.py -q --tb=short`.
Use the installed project Python environment. These cases serialize synthetic
SQLite failures and admission observations; they start no daemon and read no
live runtime. They cover held-org identity, original startup source sites and
redaction of copied values, including bounded code-only loop-freeze stacks
captured after one second of stale heartbeat, with the eight stalest retained.
This earlier diagnostic threshold does not relax acceptance and covers the
watchdog's sampling window near the two-second limit, without selecting the
retired Python suite. The full private harness refuses
success for a missing or invalid gap on either boot, a maximum over two seconds,
admission over sixty seconds on either boot, or any unloaded/held org before or
after deferred validation. Gap failures alone still allow safe teardown. The same
focused command covers real synthetic-file capture and teardown through the
harness CLI: deletion on failed runs and by default, read-only directories,
symlink safety, `/tmp` target refusal, explicit diagnosis retention, missing
process-reap proofs even with positive inner observations, malformed private
receipts and nested-mount refusal. The
socket-free paired fixtures use real startup, protected logging, registration,
shutdown and ASGI acknowledgement with controlled native effects. They include
full-only, mixed and deferred validation, missing or misdirected work,
suppressed delivery, unsettled bounded returns and loss of either producer.
A fresh private companion runs real bounded logical helpers against separate
invented storage. Check the incomplete outcome, checkpoint and row advance,
retained data, reap and deletion. The preflight cases hold a real logical
helper on a private input pipe during child death, outer timeout and a failed
inner wait. They check that the directory survives while the helper is pending
and that a terminal wait precedes removal. On lost wait evidence both writers
must report unresolved cleanup without a path, and the fixture independently
reaps the helper before removing retained scratch. No preflight failure may
reach capture. Both writers must fail a missing gate even when log order is
correct. Refusal cases check the original selected catch,
both response orders and the strict cutoff. Use a durable job for the full
file, with private task scratch and a clean environment before imports.
These diagnostics grant no live-copy or release credit.
Safe teardown deletes the owned QA root on every run, pass or fail. Intentional
retention requires `--retain-for-diagnosis` with a written manager hold and an
active disposal task; it reports FAIL/incomplete. See
[restart-on-copy teardown](../agent-guides/protected-core.md#required-qa-restart-on-a-runtime-copy).

## Per-run pytest scratch lifecycle

Direct pytest loads `tmp_path_retention_policy = "failed"` from `pyproject.toml`.
With the frozen pytest 9.0.3, completed passing `tmp_path` and `tmpdir` fixture
directories are removed best effort, and ordinary failed-call directories keep
their diagnostic content. Without explicit `--basetemp`, an all-pass exit 0
also removes the allocated session base, including factory-created directories.
The enclosing `pytest-of-<user>` parent may remain.

Direct `tmp_path_factory.mktemp` and `tmpdir_factory.mktemp` directories have
no per-test outcome ownership: they remain in a failed session even when their
creating test passed. Arbitrary `tempfile` writes outside the allocated pytest
base survive an all-pass run. This setting provides no all-scratch cleanup.
The ordinary default retention count remains 3 sessions; diagnostics are not
retained indefinitely. Permission failures or leaked resources can prevent
best-effort cleanup. A hard kill bypasses finalizers and session cleanup.

Pytest 9.0.3 bases fixture cleanup on the call report, defaulting to passed
when the call report is absent. A teardown error, setup error or KeyboardInterrupt
can therefore remove a fixture directory despite a nonzero session exit; the
session base and factory directories can remain. Do not assume every error's
scratch survives or every interruption is cleaned. Explicit `--basetemp` is
cleared at startup, so dedicate a disposable directory to it. Passing fixtures
still receive cleanup, but successful session completion does not automatically
remove that explicit base or its factory content; ordinary failed-call
diagnostics remain there in direct pytest.

The option was [introduced in pytest 7.3.0](https://docs.pytest.org/en/stable/changelog.html#pytest-7-3-0-2023-04-08).
Use `uv sync --frozen` / `uv run --frozen pytest` with the supported locked
pytest (currently 9.0.3). The declared `pytest>=7.0` range still admits 7.0–7.2,
which lack this option: unknown-key validation warns with `PytestConfigWarning`,
or fails with `UsageError` under `--strict-config`, without providing retention.
Those versions are not verified or supported for this feature.

Pytest normally allocates its session base under
`pytest-of-<user>/pytest-<n>` in `TMPDIR`. The `integration` wrapper target manages its own scratch by passing an
explicit `--basetemp` to its single pytest invocation (integration enters the
preimport parent first):

- The directory is freshly and uniquely created for that invocation with
  `mktemp -d` beneath the effective `TMPDIR` (normally the runtime-bound
  canonical `<workspace>/.happyranch/task-tmp/TASK-N`). Two sequential runs
  never share a directory.
- The wrapper removes exactly that created directory — never `TMPDIR` itself
  and never any sibling or pre-existing content — on normal success, on a
  nonzero `uv sync`/pytest failure, and on a catchable `HUP`/`INT`/`TERM`.
  Removal is idempotent.
- The meaningful original status is preserved: a failing run keeps its nonzero
  exit status, and an interrupted run keeps the conventional `128+signal`
  status.
- Basetemp creation or cleanup failure is explicit and nonzero; it can never be
  reported as a clean local-CI pass.
- `all`, `web`, `python`, `help`, and invalid targets create no pytest basetemp.

**Honesty boundary.** Cleanup is driven by a shell `EXIT` trap plus
`HUP`/`INT`/`TERM` traps. It therefore cannot observe or clean up after
uncatchable termination — `SIGKILL`, power loss, kernel crash, or any other
termination that bypasses the traps. Scratch left behind in those cases is
expected and is not handled automatically; the wrapper makes no guarantee
about it. Nothing here inspects, moves, quarantines, restores, or deletes any
other scratch, pre-existing `pytest-of-*` tree, or historical backlog.

## Git hooks and evidence

U3a recovery prompt selectors use the private schema venue:
`WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --s4b=lineage_retry`
(also 3.14). `lineage_rebrief`, `lineage_reassign`, `lineage_conflict` and
`lineage_compatibility` observe real rendered trusted IDs, truthful supplement
presence/absence, principal changes, chained conflict refusal, frozen invocation
bytes and retained full-history/task-brief compatibility. The existing
`recovery_read_only` case owns restriction/supplement inheritance across controls.
`lineage_transition_retry`, `lineage_transition_rebrief`,
`lineage_transition_reassign` and `lineage_transition_historical` cover completed
callbacks reduced to Held transitions, recovery rendering and retained bytes;
the historical case reloads a persisted replacement through `OrgState.load`.
These are private writer/renderer checks; live pilot replay and executor lifecycle
coverage remain separate.

## U3 sequential workflow lifecycle (THR-336 hardening)

The manual-only `attachment-focused-qa.yml` selection `workflow-sequential`
uses disposable GitHub-hosted `ubuntu-24.04` runners on Python **3.12 and 3.14**.
It runs the unchanged chain module first as venue qualification, then the new
workflow lifecycle module through the unchanged integration parent. This adds
no trigger, schedule, required check or Product E2E change. General integration
remains SKIPPED under THR-243; never run this selection on the live Linux host,
including through daemon jobs.

Dispatch the exact pushed source (substitute its full immutable head):

```bash
gh workflow run attachment-focused-qa.yml --ref task/TASK-19433 -f selection=workflow-sequential -f expected_sha=FULL_HEAD_SHA
```

If GitHub refuses the branch-only choice, stop and record the refusal. Do not
use another workflow or modify the default branch to evade it. U3's initial
allocation was six dispatches. Founder THR-336 msg436 grants exactly
two final dispatches: 7 for attributable RED on an unmerged throwaway branch,
8 for GREEN at the fixed PR head. Record every ID/ref/SHA in task evidence;
never exceed eight. A dispatch or static pass is not qualification or lifecycle PASS.

The two selected modules explicitly initialize their newly created synthetic
org database through the production fresh-org initializer before registration,
including its ordinary pause and reviewer-policy defaults. Other integration
fixtures retain their existing setup. Hosted run `45871925099` qualified all
four unchanged chain cases on each Python, then exposed noncanonical settings
JSON in the lifecycle fixture. Run `45874595036` at
`b925b30be4f8dbc4dfcc64990cc18f2bdc0f6ed0` again passed chain 4/4 on each
Python, then timed out at the obsolete shared policy probe (28/27 completed
case exports). Its omitted callback exited 0 as designed; the probe's assertion
crashed the fake source and caused cancellation. Those cancellations prove no
policy refusal and are not attributable lifecycle RED.

Manager ruling r2 (`TASK-19466`, root `TASK-19318`) resolves that oracle:
self-evaluation is advisory for non-escalate decisions. Omitted/mismatched
ordinary starts are admitted with `missing_assessment` / `binding_mismatch`;
workflow_start retains its admitted attempt and audit. They proceed like a
valid start, whose carrier has no diagnostic. Three independent cases each
use their own fresh source task/SID, check exact evidence and read-only replay,
and finish the same Coding v3 traversal. Sequential visits still refuse
assessment field presence (including null) with HTTP400
`manager_self_evaluation_not_available` and zero allocations. No assessment
gate or other production change is introduced.

The current fixture sends canonical settings bytes and has no shared negative
policy prelude. The workflow first qualifies chain, then collects the **36**
finite lifecycle nodes and runs each through a fresh unchanged integration
parent with an independent **120-second** timeout (SIGINT, 20-second kill grace).
A failure is retained and later cases still run. Per-case XML, exit/command,
phase traceback and actor-error receipts attribute the failure before teardown;
a combined `workflow.xml` and `workflow-results.json` retain actual outcomes.
Missing XML, errors, skips and failed exits all fail the job.

The workflow executes these commands on each provisioned, frozen interpreter
(`NODEID` is each collected lifecycle node; `CASE` is its unique case number):

```bash
uv run --frozen --no-sync python tests/helpers/integration_parent.py -- pytest tests/integration/test_chain_e2e.py -v -m integration --tb=short "--junitxml=$QA_EVIDENCE/chain.xml" "--basetemp=$QA_ROOT/private/chain-pytest"
uv run --frozen --no-sync python tests/helpers/integration_parent.py -- pytest tests/integration/test_workflow_sequential_e2e.py --collect-only -q -m integration --tb=short "--junitxml=$QA_EVIDENCE/workflow-collect.xml" "--basetemp=$QA_ROOT/private/workflow-collect-pytest"
uv run --frozen --no-sync python tests/helpers/integration_parent.py -- pytest "$NODEID" -v -m integration --tb=short "--junitxml=$QA_EVIDENCE/workflow-case-$CASE.xml" "--basetemp=$QA_ROOT/private/workflow-case-$CASE-pytest"
```

`QA_ROOT` is a fresh private runner-temp directory; `QA_EVIDENCE` is its
`evidence` child, outside the integration parent's temporary tree and the
explicit pytest basetemps. Both XML files and whitelisted `workflow-receipts/`
survive parent teardown. Each case exports synthetic identity/cardinality
records, original custody/prompt/stream digests, bounded sanitized prompt/log
excerpts and actual callback exits in its fixture's finally path. No environment,
bearer token, config, DB/WAL or authority mirror is uploaded. Full raw streams
stay private; uploaded stream head/tail totals are bounded at 256KiB per job.
Artifacts are uploaded on failure too and retained seven days.

| Cases | Actual boundary and explicit limits |
| --- | --- |
| E1 / E1-revision | Real source start, node callbacks, terminal return and ordinary-v2 source consumption; REQUEST_CHANGES returns attributed findings to a second develop visit and retires dependent selections before QA/Final. |
| E2 retry/rebrief/reassign | Native blocked result preserved, one causal Held, genuine same-run initiating control linked to its native result/SID and active-v2 attempt, replacement and final return. Reassignment of `develop` uses a distinct eligible worker. |
| E3 clean/refused | Actual process exits without an accepted callback, including a real malformed-CLI refusal; zero callback rows/output, one missing-callback Held/inbox. |
| B3 policy / U1 visit assessment | Independent omitted, mismatched and valid ordinary starts retain exact carrier/attempt/audit and allocation-free replay, then finish identical traversal; supplied sequential assessment refuses HTTP400 without allocation. |
| E4-O / E4-R | Manager Final under active policy, actual full launched prompt, authentic predecessor/Held/control lineage and authoritative read-only precedence over the unchanged authored merge duty. Rebrief supplement is checked on original prompt bytes; retry truthfully has no invented supplement. Each recovery/exhaustion subvariant has an independent run with unchanged Final recoveries:1. Ineligible alternate-manager reassignment must genuinely refuse without allocation; positive Final reassignment is then NOT RUN. No actual merge is attempted. |
| E5 / E6 | Same-home real stop/start after original terminal+outer COMMIT but before business advance, versus missing original outer proof. E5 waits for the source's committed wait and original native closure before its second stop, exporting source status, terminal observation and cancellation cause; unexplained cancellation stops as a possible production defect. E6 stays unheld and logs a stall under the observer's isolated fixed clock. No test-authored closure facts. |
| E7 / E7-render | Original-owner preparation/execution throws and failed returns, integrity and partial scratch, launch-COMMIT/possible-launch windows, close/release/receipt failure and five finite discovery/delivery cycles compared with the original pre-cycle snapshot. Preparation/invocation/prospective-SID, process/callback/custody and native obligation counts cannot grow. Three distinct render-refusal SIDs produce one Held without preparation. P2 lacks an original scratch-unwind certificate and is tested as U; positive P2 is NOT RUN. U5 may settle only from authentic original terminal/outer custody, otherwise remains unknown/alarmed. |
| E8 | A sibling Held supplies an authentic initiating continuation while the pristine target stays behind a pre-preparation barrier. Each actor cancel explicitly consumes only delivered notifications for the controlled run: target cancel consumes none, preserving the sibling Held wake for the next source turn; sibling cancel consumes that wake, then a later source turn submits done. Per manager ruling r3, the stored control receipt is the notification of the initiator's own cancel: target inbox zero, sibling Held inbox exactly one. Receipt/event and actor identities, zero target preparation/journal/session start/custody, both runs drained and genuine source done are asserted. Stale delivery cannot bind a SID or spawn. |
| Populated history | `--start2=populated_long_batch`, native bounds and catalog/startup schema-shell keepers remain **P-only**. Populated real-daemon lifecycle is **NOT RUN**; this module does not establish capacity or pilot acceptance. |

Chain qualification passed on both Pythons at the historical heads above.
Dispatch 5 (`45883681401`, head `969363e12`) passed chain 4/4 and failed
23 of 36 lifecycle cases on each Python. Manager ruling r3 (`TASK-19478`,
root `TASK-19318`) corrects the notification/custody/history oracles and
requires case-scoped allocation counts after prior native closure, with table
deltas on failure. Only finite polling retries exact HTTP 503
`{"detail":"census_database_busy"}` within its existing deadline; other
responses and non-poll assertions stay strict. Each case exports poll/busy
counts and busy-response seconds; a majority of busy polls or over 30 seconds
is flagged as a possible production lock issue.

Dispatch 6 (`45938962311`, head `c3ff9034`) passed chain 4/4 and lifecycle
35/36 on both Pythons; E8 failed while draining `[finished, held]`.
Dispatches 1–6 remain non-GREEN, and the earlier launch refusal and
REQUEST_CHANGES history remain preserved. Hosted RED was previously
**PROOF NOT RUN (venue budget)**. The final two-dispatch extension above
requires the fixed actor plus a deliberate production regression on a
throwaway branch for dispatch 7, then the production-restored PR head for
dispatch 8. E8 must detect the regression; final GREEN requires chain 4/4
and lifecycle 36/36 on each Python. Record run/head, per-case counts, busy
counts and artifact digests in the PR/task evidence. If dispatch 8 is not
fully GREEN, stop without another run. The PR fix changes no production,
retired Python unit suite, general integration, E2E or CI trigger.

The project does not install/manage hooks for linked worktrees. Worktree-guard
setup may remove only its known stale pre-PR607 injected hook configuration.
Follow normal repository hooks; `--no-verify` and force push remain prohibited.
Local CI gives pre-push feedback; hosted checks are authoritative. Every push
renews independent reviewer/QA evidence at its exact head.

A pushed-PR completion's success-only `local_ci` receipt remains
`{"command":"scripts/local_ci.sh all","exit_code":0}`. It establishes source
boundary lint and Web static analysis, not behavioral coverage. Failed,
skipped or other-target outcomes belong in ordinary verification evidence. Record actual runtime path/version, source SHA, timing,
command, exit and complete logs. Durable jobs are required for long checks and
pushes with long hooks; authenticate the terminal receipt before publication.
The Nightly integration workflow (schedule and manual lanes) was retired under THR-291; daily Product E2E (`e2e.yml`, 19:00 UTC) is the behavioral lane.

## System Assistant retirement artifact verification

Run the accepted focused source shipping selection only in an authorized
**disposable hosted** venue, never on the live Linux daemon host:

```bash
uv run python tests/helpers/integration_parent.py -- pytest -m integration tests/integration/test_assistant_retirement.py -v --tb=short
```

R4.1 and the same-root R4.5 row are baseline/candidate characterization in
separate fixtures. A reproduced callback failure remains a failure. The other
refusal rows and terminal result/quiescence tails still require authentic success.
Do not change shared session/auth code or fabricate callbacks to make them pass.

The successful refusal source cases retain bounded original CLI callback
observations and independently read durable parent/child results, audit and
terminal metrics as R4.6 receipts. R4.5 refusal probes additionally record every
attached org and its complete cursor-paginated task inventory, including parent,
child and sibling ownership, full native rows, owned process closure and global
executor/admission/residue metrics before and after each transition. Pagination,
byte caps or unavailable native identities fail without trimming. Zero executors
and quiescent native cleanup remain required; an HTTP409 alone is insufficient.
During authentic child retry backoff, the isolated two-task fixture requires
`executor_sessions_active == 1`: the supervisor retains logical child ownership
after its rate-limited attempt exits. Attribute that aggregate observation with
the actual launched child session, served current-session/task/detail inventory,
matching session-start audit and absent final result, alongside a quiescent
rate-limited attempt receipt.
The metric is a logical registry count and does not itself expose its entries;
complete native observations independently require zero executor processes,
zero host admission/queue and zero residue before and after every refusal.
Terminal R4.6 still requires genuine CLI exit0, matching durable completed
parent/child results and audit, logical session0 and native executor0. No shared
supervisor/session/metrics behavior is changed to produce these observations.
These receipts come from the real disposable daemon and ordinary executable
stubs; they create no task/session/result or production observer seam. Separate
same-root baseline/candidate characterization retains its actual failures.
The general integration suite remains SKIPPED THR-243 seq42; Python unit/proof source and execution are RETIRED by THR-291 seq40.
Broad unfiltered collection is no longer an entry point; the retained integration
selection requires the isolated parent and explicit `-m integration`. No old unit
collection or hidden legacy copy is a prerequisite.

For wheel and frozen verification, use the existing Hatchling/PyInstaller/uv
closure, with independently provisioned official CPython **3.14.4** and
uv **0.12.5** distribution checksums, executable identities and RECORD receipts
before dependent runs. A version selector or metadata listing is insufficient.
Keep separate closed wheel-build, wheel-verify, freeze and frozen-verify roots,
including HOME/XDG/cache/temp/daemon paths. Pass those variables through child
environment mappings; never repurpose the operator's HOME. Exclude PYTHONPATH,
PYTHONHOME, user-site, source callback shims, editable installs and ambient
credentials. Record immutable source/lock equality and digests before/after each
operation. Set VIRTUAL_ENV only in the appropriate build/freeze child mapping.

`BUILD_CONSTRAINTS` is a task-owned hash-only requirements file for the accepted
Hatchling 1.32.4 closure: packaging 26.0, pathspec 1.1.1, pluggy 1.6.0,
tomlkit 0.15.1 and trove-classifiers 2026.9.21.13. Verify each official wheel
hash and metadata attribution. Hash-mode refusal of an additional requirement
is a blocker; do not resolve it unconstrained. The source dependency/build
backend declarations and lock stay unchanged. The locked freeze group remains
PyInstaller 6.21.0/hooks 2026.6/altgraph 0.17.5/setuptools 82.0.1/packaging 26.0
and macOS macholib 1.16.4. No new tooling dependency is admitted.

The paths below are absolute, task-owned, recorded values. Tool executable
and distribution origins must already be verified. Each command runs in its
stage's closed child environment; the source cwd is the immutable candidate.

```bash
"$UV_BIN" export --frozen --no-dev --no-emit-project --format requirements.txt --output-file "$RUNTIME_REQS" --no-python-downloads --no-config
"$UV_BIN" venv --python "$CANDIDATE_PY" --no-python-downloads --no-config "$WHEEL_BUILD_ENV"
# VIRTUAL_ENV=WHEEL_BUILD_ENV in the controlled child environment:
"$UV_BIN" sync --active --frozen --no-dev --no-install-project --no-install-local --no-build --python "$CANDIDATE_PY" --no-python-downloads --no-config
"$UV_BIN" build "$CANDIDATE_SOURCE" --wheel --out-dir "$WHEEL_OUT" --python "$CANDIDATE_PY" --no-python-downloads --build-constraints "$BUILD_CONSTRAINTS" --require-hashes --no-config
"$UV_BIN" venv --python "$CANDIDATE_PY" --no-python-downloads --no-config "$VERIFY_ENV"
"$UV_BIN" pip install --python "$VERIFY_ENV/bin/python" --require-hashes --no-build --no-python-downloads --no-config -r "$RUNTIME_REQS"
# Unique wheel digest/member/RECORD inspection precedes this installation:
"$UV_BIN" pip install --python "$VERIFY_ENV/bin/python" --no-deps --no-build --no-python-downloads --no-config "$WHEEL_FILE"
"$UV_BIN" venv --python "$CANDIDATE_PY" --no-python-downloads --no-config "$FREEZE_ENV"
# VIRTUAL_ENV=FREEZE_ENV in the separate controlled child environment:
"$UV_BIN" sync --active --group build --frozen --no-dev --no-install-project --no-install-local --no-build --python "$CANDIDATE_PY" --no-python-downloads --no-config
"$UV_BIN" run --active --no-sync --frozen --python "$FREEZE_ENV/bin/python" --no-python-downloads --no-config "$FREEZE_ENV/bin/pyinstaller" packaging/daemon.spec --clean --noconfirm
"$FREEZE_ENV/bin/pyi-archive_viewer" --list --recursive --brief "$FROZEN_DIR/happyranch-daemon"
"$FREEZE_ENV/bin/pyi-archive_viewer" --list --recursive --brief "$FROZEN_DIR/happyranch"
```

No shared editable reinstall. Do not use the unqualified build_daemon.sh
recipe as constrained proof. Both executable origins need independent parser,
lifecycle, ordinary stub callback, legacy preservation and process cleanup
receipts outside checkout. Two Analysis objects or one daemon PYZ listing do
not prove CLI delivery: inspect both recursive executable archives, build TOCs,
final bundle bytes/modes/links, Python/native dependencies and ordinary skill
member hashes. Native macOS15 origin and libproc observations are separate from
Linux evidence. Installed-wheel RECORD/console/shebang and narrow `-I` module
origin checks must point into that wheel-owned venv; source PYTHONPATH never
establishes installed/frozen callbacks.

The macOS `proc_bsdinfo` declaration includes the SDK's `pbi_xstatus` field
before PID/PPID. Initialization requires the 136-byte layout and a real self
PID/PPID decode; total size alone does not establish correct UID, parent or
process-group offsets. Hosted native
receipts must match the actual selected SDK definition. Inaccessible living
processes still refuse the census; do not omit an opaque same-owner process or
claim quiescence from an incomplete native table. Checked libproc identity
failures include bounded PID, returned/expected byte counts and errno/name;
EPERM is not proof that a row is outside a session. The existing Jenkins
`teardown` suite records up to eight such failures, later numeric OS ownership
context for at most four PIDs, full self/worker PID/PPID/PGID decode, P07
missing-versus-zero counter cases, and product finish even after sample failure.
Probe rescue runs before optional bounded diagnostic enrichment. Each signal
requires a fresh match to the worker's recorded native start identity, or an
unreaped direct-child handle for a partially ready root. ESRCH/reaping permanently
retires workers; unreadable/mismatched identities are never signalled and remain
unknown residue. Cleanup reports original-worker disappearance separately from
product receipt checks; no atomic identity-and-signal guarantee is claimed.
These diagnostics neither bypass checked reads nor prove frozen-app behavior.
`truth` retains its original observations; no extra job or CI trigger is added.

THR-346 EPERM repair uses identity-only `CTL_KERN/KERN_PROC/KERN_PROC_PID`
sysctl after libproc EPERM only. Apple XNU xnu-11417.101.15 public LP64 headers
pin `kinfo_proc`648 bytes (PID40, PPID560, PGID564); product checks layout,
returned size, requested PID, valid start time and its own identity against
libproc/OS before using fallback. ESRCH or successful zero bytes means gone.
Malformed or doubly unreadable rows remain unknown, with existing sticky
fail-closed behavior. No UID/parent heuristic excludes a row. Fallback member
RSS/CPU is unavailable, and either sampler reports a missing aggregate as None,
not a partial sum or zero. Fully observed zeros remain sampled zero. The native
teardown suite cross-checks sysctl/libproc identities for all four readable probe
PIDs and records bounded numeric fallback PID/read/errno counts. Native proof at
the repaired head remains NOT RUN until separately authorized observation.
Finish behavior is unchanged: uncertainty can prevent TERM/KILL and time out the
direct-child wait. The spec explicitly requires a raised macOS cleanup failure,
while also requiring terminal teardown/INCOMPLETE evidence. A platform-only
receipt return could bypass the supervisor gate on finish-only uncertainty;
termination plus a non-quiescent receipt is an open manager contract question.
The only privilege exception
is the explicitly admitted TASK-10245/THR-294 ephemeral read-only native observer
on disposable GitHub-hosted Ubuntu and native macOS15 runners. Their existing
[passwordless sudo](https://docs.github.com/en/actions/reference/runners/github-hosted-runners#administrative-privileges)
may execute only the fixed `assistant_retirement_native_observer.c` executable,
compiled as the ordinary runner UID from hash-bound immutable evidence source
using the authenticated native compiler/SDK. Its sole input is the original
workload UID; bounded native JSON is returned on stdout. It reads no application
code, environment, credentials, process arguments or memory, offers no command,
ref or path service, writes no files and sends no signals. Source/binary/compiler,
SDK/ABI/native dependencies, absolute sudo command, original UID, observer
UID/EUID and exits are bound in a closed receipt before test-side admission.
Real/effective/saved ownership, PID/PPID/PGID/start and required cwd/executable
identities remain mandatory; exited/reused identities require native
revalidation. A cheap preflight on both fresh runners precedes costly
provisioning. Any still-inaccessible living row returns its PID/native operation
and errno; no sudoers/sysctl/SIP/entitlement changes or weaker census follow.
All daemon/CLI/stub/browser/build/install/import/collection/test execution stays
under the ordinary runner UID in closed owned fixtures/user prefixes. Outside
this explicit hosted admission, unavailable observations still refuse with no
privilege change. There is no live-host integration, root product execution,
privileged service or permanent gate.

Copy the stdlib-only driver into the verification root and hash it. Its origin
manifest binds schema_version 1, source_role (`candidate` or `baseline`),
origin, venue platform/arch, candidate_sha,
source/lock/constraints digests, official Python/uv distribution and tool RECORD
receipts, artifact/bundle inventory, observer executable/digest, absolute
cli_argv/daemon_argv, closed PATH and skills_root. Wheel also needs site_packages
and RECORD, an exact console receipt and interpreter mapping; frozen also
needs both archive listings, TOCs, executable hashes, bundle_root and native
OS/process receipts. `source_manifest` and `constraints` are path/SHA256
receipts: the source record has candidate_sha, uv_lock_sha256 and a files map
of tracked relative path to SHA256. Every path/SHA256 receipt is a regular,
non-symlink, non-group/world-writable file. Unknown manifest keys refuse.
An optional `native_observer` path/SHA256 receipt adds only the hosted test-side
admission above. Copy the hash-matched C source beside the stdlib driver outside
checkout. The closed admission binds venue, source, binary, compiler, sudo,
compile argv, native SDK/headers/dependencies/ABI and successful preflight. The
macOS execute-only `/usr/bin/sudo` transport has a closed fixed-system-stat
identity instead of a byte hash: regular root-owned setuid executable, no
group/world write, root-owned nonwritable `/`, `/usr`, `/usr/bin`, no symlinks,
and recorded device/inode/mode/UID/GID/size/mtime/ctime for all four paths.
Revalidate this identity before each invocation (and after the initial probe).
Linux sudo retains its byte hash. This exception applies only to the system
transport; observer source/binary/compiler and other readable receipts still
require hashes. No executable permissions change. The
native tool receipt records actual compiler/header owner UIDs and unchanged
non-group/world-writable modes. Linux system tools/headers are root-owned;
the selected preinstalled macOS Xcode compiler/SDK may be root- or original
runner-owned, must share the same absolute Xcode bundle, and still require
actual image/version/path/hash receipts. Root ownership alone is not tool
provenance. No compiler/SDK privilege or host setting is changed. The
cheap preflight records ordinary bootstrap launcher and native executable
origins separately. Linux requires exact path equality; macOS permits only
the exact versioned Python.framework launcher and its fixed same-framework
Python.app executable, with both hashes and linkage to the same hashed
framework library. Native parent PID/start/cwd and ordinary UID remain
required. Runner bootstrap Python is distinct from provisioned CPython3.14.4;
this origin mapping does not admit another executable or privileged Python.
See [CPython's macOS launcher source](https://github.com/python/cpython/blob/v3.14.4/Mac/Tools/pythonw.c).
The
source test parent passes its descriptor only to pytest; the two executable
stub census snippets bind it explicitly. Artifact stubs use their existing
test binding file. The elevated observer never imports this Python driver.
The tool record binds official distribution hashes and exact Python/uv versions;
frozen also binds PyInstaller6.21.0. Bundle records bind candidate_sha and
no-follow entries; frozen TOC records include daemon_analysis, cli_analysis,
shared_pyz, native_dependencies, python_stdlib and source_sha256. These records
must come from actual commands and inspected artifacts, never invented values.
Missing facts fail closed before launch.

```bash
"$OBSERVER_PY" -I "$ARTIFACT_DRIVER" run --origin wheel --origin-manifest "$MANIFEST" --run-root "$CLOSED_ROOT" --cases lifecycle,parser,ordinary-callback,nonrunning-swap --deadline-seconds 240 --receipt-json "$RECEIPT"
# Repeat with --origin frozen and its independent native origin manifest/root.
```

The driver calls the actual artifact CLI for completion with authentic launched
IDs, and owns bounded identity-scoped teardown. Static driver syntax, metadata,
archive listings or a submitted job are never behavioral readiness/PASS. Keep
exact commands/exits and residual failures; independent review and QA bind the
final pushed PR head and renew after every push. Parent TASK-10245 owns guarded
merge/post-main and deployment disposition.

Artifact startup and reopen wait within the existing 15-second deadline for
all three lifecycle files and a PID matching the newly launched child. A
surviving port/token pair or the previous child's PID is not readiness: the
daemon publishes its new port before its PID. Regular-file ownership, token
mode, native executable identity, child liveness and actual HTTP health remain
required. The driver does not delete old lifecycle files or alter the daemon's
publication/shutdown behavior. Run37862443466 retained successful CLI callbacks,
durable histories and terminal native census before this test-side reopen race;
new execution must establish the repaired full tail. Separate baseline/candidate
same-root callback failures stay failures, with no shared auth/session repair.

The artifact callback skeleton defines `engineering_head`, `dev_agent` and
`code_reviewer` with coherent engineering membership before supported CLI
`orgs init`. New orgs now default to no reviewer (`[]`); this callback fixture
retains its real `code_reviewer` roster member. Fixtures that test reviewer
behavior must explicitly configure an active reviewer; roster membership alone
no longer selects one. Keep those reviewer fixtures rather than replacing them
with no-reviewer fixtures. These callback plans
launch only the manager and delegated `dev_agent`. Historical run37857635882
retained org-init HTTP500 on both wheel/frozen origins and both source roles:
its two-agent skeleton omitted the then-required default reviewer, producing
`authority_reviewer_incoherent` followed by `profile_dependency_incoherent`.
The new default does not establish artifact execution evidence: new
native-admitted execution is still required before any callback, nonrunning
ownership or durable-tail PASS.
The frozen logs also retain a caught memory-observer source-inspection warning;
fixture repair does not establish that observation subsystem's health.

The baseline role permits only `ordinary-callback` and `nonrunning-swap`,
restricted internally to separate same-root characterization fixtures. It
never invokes a baseline Assistant operation or treats old route/module
presence as a retirement failure. Compare actual callback exits, durable
results/task/audit states and cleanup against the candidate receipts; an
unchanged failure remains a failure. Source baseline characterization uses
an isolated immutable baseline checkout plus the same hash-recorded test-side
files, with any test-only commit/head distinguished from the product source
pin. No shipping code overlay, session forgery or shared auth repair is allowed.

The hosted evidence coordinator authenticates the native descriptor against
the current run, image, original UID, candidate/baseline pins and exact C
source before costly provisioning. It carries only this descriptor through
the closed source test parent; the driver revalidates it before each census.
Preflight command logs and results remain separate from shipping logs/results.
The baseline source characterization overlays exactly four test files:
`integration_parent.py`, the stdlib artifact driver, its fixed C observer and
`test_assistant_retirement.py`. Record the original baseline helper hash,
replacement hashes and test-only commit separately from the baseline product
pin. Assert every other tracked byte/link unchanged, and authenticate the
unchanged conftests, executable stubs, guard, daemon script and lock before
execution. Keep each role's original project metadata: dependencies, backend
and build groups agree, while the candidate has the accepted eight Assistant
knowledge force-include removals. This overlay cannot change baseline runtime
or CLI code. Native
admission is a prerequisite, not source, wheel, frozen or browser readiness;
source characterization failures remain failures. Any retained-lane collection remains subject to its isolated-parent admission.

The concurrent org-read case captures both complete served A/B inventories
before interleaving reads and swaps, including the existing `broken` field.
Hosted run37849177163 completed all31 candidate and two baseline cases per
venue: all23 legacy variants and the ordinary refusal/retry tails passed;
the concurrent case exposed its incomplete empty-response expectation, while
both independent same-root characterizations failed on candidate and baseline.
Keep those genuine callback failures and their durable/native receipts. A
test expectation repair, native admission or artifact provisioning does not
establish complete retirement or behavioral QA acceptance.


## Retired finite naming verification lane

The Nightly integration workflow (schedule and manual lanes) was retired under THR-291; daily Product E2E (`e2e.yml`, 19:00 UTC) is the behavioral lane.

A10 uses numeric `TASK-10010` and provider-distinct hexadecimal runtime sessions
(`sess-a10c`, `sess-a10d`, `sess-a10e` for Claude, Codex, OpenCode) throughout the
real executor/CLI/HTTP callback fixture, matching the unchanged registered stub
binding grammar. The retired naming lane's upload included hidden files from only the existing
bounded `naming-evidence/` directory, including synthetic `.playwright/cli.config.json`
browser configuration already covered by the export manifest. Runner-side export
authentication and cleanup do not prove delivered-archive completeness: run
38341006191/attempt1 remains 21 passed/two failed, with 347/350 manifest files
present. Fixture closure and complete packaging at the corrected head remain
UNEXECUTED/pending independent evidence; no new run is authorized by these fixes.

Scenario12 C17b preserves the exact BEFORE-team-save cut and shipping cold-load
call. Its proposed accepted outcome is exact canonical-membership attachment
refusal, never an attached naming writer. Successful returns and every exception
attempt independent observations in `evidence/cold-load-refusal.json` (maximum65536 UTF8
bytes): actual ownership/process facts, full exception module/class/message with
truncation status and retained innermost frame, separate logical schema/rows/files/
naming digests, bounded difference locations/counts or observation errors, complete
archive mapping and durable team/schedule/cancellation observations. Exact source
class/message/terminal raise and strict full durable equality are required; no
filtering, initialization exemption or physical database/WAL-byte claim applies.
All required evidence must be available, well formed and untruncated. Finally
closes any exact unexpected attachment and the observer; original failure/traceback
survives closure/diagnostic errors. Only after assertions, all closes and validated
diagnostic readback does the terminal C17b receipt bind its exact diagnostic path
and SHA256. Any failed observation, truncation, drift, unexpected cause or closure
prevents success. Fixed selected failure summaries retain available component digests, owner/process/cut identities, comparison counts/bounded locations, archive/team/schedule/cancellation facts and first/secondary causes. Missing/unavailable fields, omitted excerpts and truncated required evidence are distinct. Validated sibling record path/SHA256 survives any canonical replacement/readback failure; reduced records never replace it. All files stay in C17b evidence/ for existing export discovery. An unwritable destination may prevent new evidence; prior evidence and first traceback remain, with no success. Unique `cold-load-refusal-record-N.json` and `cold-load-refusal-failure-N.json` files are retained under that same evidence directory; failure JSON binds source path, prior validated path/SHA256 and prior failure records. The existing exporter selects every evidence subtree file and hashes the complete inventory; no exporter change is proposed. Initial failure has no invented prior binding. Final cap failure leaves the last validated record intact. Staged and published readback are capped65537, equality checked before canonical replacement, and no diagnostic failure returns a success digest. Original C17b proved
exception TYPE only; revised positives remain UNEXECUTED and C17c/tails UNREACHED.
All17 extra deliberate-defect/restoration/repetition proofs including O6 remain
UNPROVEN/outside naming merge conditions293143, never test-authoring PASS.

### Historical PR1022 recovery and browser evidence


The original PR1022 L4 run at `6472d886` retained an internal timeout exit 124,
not complete recovery proof. Its incremental traces identify a missing bound
completion audit for successful human-team leaf recovery, two failed-recovery
reads of a nonexistent supervisor method, and fixture startup fingerprint
refusals. Human-team completed recovery now atomically records the actual
INTEGER result and recovery session in its completion audit; historical
agent-team payloads retain their prior shape. Failed recovery reads shutdown
from the existing admission controller without changing host enforcement.
Test-side compiled-code fingerprints use marshal format 2, retaining full
code comparison while excluding object-sharing reference flags. All 224 C4
parameters and their original behavioral assertions remain. These corrections
are source readiness; final-head hosted execution and the existing held proof
inventory remain required, and no partial result is a feature-readiness claim.


At `18e01cfa`, all four W10 cases reach enrollment and fail because the
non-LF input is compared directly with its canonical AgentDef readback.
The existing writer adds one final LF. C10 now requires that exact canonical
value while preserving the original draft, locale/focus/selection and exact
POST body assertions; no trimming or product writer change is introduced.
All 89 assertions, four parameters and 29 required scenario rows remain.
The four viewed draft screenshots are readable in English and Simplified Chinese
at both viewports, but are partial evidence. Full C10 completion remains missing.

Merged PR1025 (`d88ba446`) supersedes the historical PR1022 feature-shard and
behavioral merge-check configuration under THR-291 seq69. PR/main checks are now
lint/static only; retained C1–C10/platform/callback sources are not automatic
merge requirements. Product E2E runs daily from default-branch source at 19:00 UTC;
scheduled historical runs38482572306/38644465643 failed; corrected behavior remains pending.
The current single manual allocation is described above; no PR/ad hoc execution,
causal/repetition allocation or held M proof follows. Historical
feature failures, in-flight run38104839795 and all held proof remain authentic;
source inspection, scoped QA and independent review cannot claim behavioral PASS.


The original PR1022 L4 archive at `18e01cfa` retains parent/command exit124,
45 failed calls, 24 passed calls, two setup errors and one interrupted setup-only
case; it is not complete 224-case proof. Its task teardown emitted the existing
informational `task_scratch_report`, which the human failed-recovery reader had
incorrectly treated as foreign causal history. That exact report action is now
informational; unknown causal history still refuses and selected result/session,
review ordering and replay fences remain unchanged. Fixture jobs are submitted
by the original ordinary child before clean omission, never by the purpose-bound
completion-recovery session. The restart-only no-job observer excludes the initial
marker-interruption launch. Native diagnostic events link fully flushed JSON
without replacing existing events, and actual job-submit refusals are retained
before assertions. All 224 C4 cases and their behavioral assertions remain.
These are source corrections only: no new behavioral execution, GREEN,
causal/restoration/repetition or held migration/restore/reboot proof is claimed.

### E04 daily source prefix

The daily harness appends six E04 variants after23 baseline and19 Pause
variants (48 authored). Founder replaces only original slot44
with E04.review-required-refused under sole ROOT12445, accepted R1–R3 after
independent TASK12447 design review. No legacy fixture or parity keeper: that
variant's individual rejection and natural waiter wake are expressly retired.
Five automatic-job journeys retain genuine submit/block/read/final callbacks,
completed0/7, timeout/-9 and pair terminal orders. The refusal uses one live
ordinary task/SID, exact local CLI exit2/empty stdout/shipping stderr/no HTTP,
then a separate identical-entity authenticated public422 with exact detail.
Selected Controller.api capture preserves raw bytes, source/boot/loopback peer
and intervals; coherent both-org read-only frames, full product output bytes,
owned descendants, persistent sentinel/socket absence and the preceding actual
automatic0 positive control establish no allocation/effects. Only exact current
task's joint strictly forward aware heartbeat+updated_at movement is allowed.
No refusal audit allowance. Original SID completes once with genuine INTEGER
result, ordered step1 lifecycle and truthful task/list/Recall screenshot.
BootA12 stays archived; E04 closes bootB17/cumulative29, alpha19tasks28results/
beta1/1, seven jobs/seven scripts/zero rejected,27 anchors and54 provider CLI
commands (eight submit attempts including refusal, five blocks, six finals,
35 reads). Per-case20/15/20/25/25/25 bounds stay. Admitted-job reads still bind
shipping method/URL/query/HTTP200 and durable content, including live S2's
historical blocked S1 result. CLI child deadline remains caller minus one second.
Partial failure evidence uses existing sanitation; no production seam follows.

The [E04 case/control records](../../e2e/README.md#e04-jobs-prefix-task-10686--thr-291)
carry all four authoring answers and consumer mapping. Source/static checks do
not establish execution, assertion sensitivity, fit, sanitation or cleanup.
All new behavior/proof remains MISSING/UNEXECUTED; corrected daily behavior pending after observed historical failures.
E05/C are authored source with execution limits; abrupt R remains HELD. No entire-program PASS.
The480 baseline/240 other commands/720 cutoff/60 cleanup/120 export/900 hard
bounds and19UTC daily cadence remain; no extra trigger/build/test merge
lane, protected proof, collector action, Jenkins or deployment is authorized.

### E05 source coverage milestone

The daily harness appends the accepted E05 C/N/D threads/replay source to the
unchanged23 baseline,19 Pause and6 E04 variants:53 authored variants/36 expected
providers, with bootA12 archived separately from bootB24. It uses genuine
provider-owned thread/task CLI authority, a separate real-response browser
proxy and content-reading aggregate validation. See `e2e/README.md` for the four
case/five variant authoring map, literal counts and consumer contracts.

This source milestone is not execution or behavioral acceptance. E05 proxy,
guard sensitivity, denial immutability, delivery, sanitation, closure and measured
fit remain MISSING/UNEXECUTED; protected12/RED-restoration-GREEN/repetitions remain
unauthorized/unexecuted. General integration SKIPPED; Python units RETIRED.
Lint-only PR/main checks, daily-only19UTC cadence,480 common scenarios clipped by
original720, cleanup60/export120, target600/hard900 and four execution artifacts
are unchanged. TASK10555 retains first-daily collection/Pause acceptance; collected
results must be joined to their actual source SHA. Later cancellation/late-callback/
restart and full daily acceptance remain unfinished root-owned work.

E05 PR1040 R1–R3 source correction binds every named CLI receipt to its
canonical command/instruction and actual public outcome, derives hold/navigation
from the complete browser ledger with literal per-message rendering joins, and
redacts full captured streams with retained credentials before byte clipping.
The48/53 variant counts remain; Founder303 amends provider counts to A12+B24=36. Dedicated
contradictory-artifact and sanitation controls are UNAUTHORED; all behavior,
sensitivity, proxy/guard, sanitation, delivery/persistence, closure, fit and
protected proof remain MISSING/UNEXECUTED. This is static source correction only;
the existing daily-only policy and all execution holds remain in effect.

### E07 C authored cancellation increment

The C-only source appends three variants to the preserved53:56 authored
variants,38 starts=A12+B26,23 tasks/31 results (alpha22/30,beta1/1),21 completed
and two cancelled. Real browser cascade and terminal CLI refusals precede
forwarding W's original captured provider CLI request; independent serialized
content, process/socket provenance and a full1s unchanged window are required.
The [accepted process-state extension](../../e2e/README.md#e07-process-state-observations-task12784--root12738)
(TASK12784/manager step31, exact TASK12782 design50050B/3de9f37a after independent
TASK12783 DESIGN ONLY PASS29157B/9e12849b) adds only local optional diagnostics in
`e07.closure` and independent COMPLETE-case `aggregate.validate_e07` inspection.
Original identity reads/order/exceptions, groups/sampled/pending are assembled
FIRST and remain the sole closure oracle; same-generation Z still blocks it.
All closure/public/late409/dead-downstream/terminal/freeze/content and full1s/
<=50ms gates and original effective ends remain unchanged.

Per existing process row `diagnostic`, plus snapshot `controller_diagnostic`,
retain scalar PID/start/state/PPID/entered/finished/reason only: one unbuffered
4097B acquisition/4096B admission, final delimiter/LF record/requested PID,
same-buffer tail0/1/19, ASCII state and20-digit numeric bounds. Reasons observed/
absent/unreadable/interrupted/empty/partial/oversized/malformed have strict null/
type rules. Valid original-generation A alone admits ONE parent then B;
stable start/PPID bracketing allows state changes but proves no atomic custody,
adoption, wait ownership or fix. Original tree/CLI/daemon/context pins alone
support parent reuse comparisons. Self/ONEparent/self measures controller and
its immediate parent; launcher ROLE remains UNKNOWN, with no new launcher pin.
At most17 targets/54 reads/221238 acquiredB PER closure; no old sample is dropped.
This is no syscall-latency/serialization/RSS/100MiB-fit guarantee; actual cost and
fit remain UNPROVED, never grounds for widened bounds.

Existing c.remaining checks before I/O and after work/before return charge the
original global/case/local/observation/inherited minimum. TimeoutError precedes
OSError; real raising alarms/KeyboardInterrupt/SystemExit/GeneratorExit/controller
RuntimeError propagate. No broad outer catch/retry/timer/phase/case mutation/new
allowance/backfill; the unreturned latest sample remains lost/UNKNOWN.

Selected failure consumption is MANUAL inspection of existing safely staged
e07/observations with original source/run/attempt/archive/pin/time attribution.
Completed prefix→later timeout→original wrapper/main full fresh capture/evidence
export→safe staging BEFORE REQUIRED:U may survive root loss/export failure, with
FAIL/variants{}/false cleanup intact. stage_small alone does NOT stage e07.
Missing sample/exhausted other ends/residual owner/capture failed[]/missing full
context/unsafe or interrupted publication may withhold everything. Raw W/P/
savedTB/creator/selected/H0/adapter/THREEpublishers, capture B→[]→B versus failed[]→C,
frozen withholding/sticky failure/terminal COMMIT stay intact; no raw rescue,
last-good/bearer-only context, extra save/capture or fabricated final receipts.
Actual aggregate.main's E04-first failed try SKIPS validate_e07. Its optional
checks apply only AFTER all original COMPLETE equality/source/manifest/final
gates, independently of producer parsing. Absent/valid UNKNOWN supplies no OS
or closure fact; no syscall proof follows. No main/_diagnostic_projection/Health/
run.py/channel/protocol/observer/driver/venue edit is selected.

The linked nearest case record retains finite requirement→input/action→FINAL
observable→C/H/J/environment cases and EACH five keeper's four answers: cascade,
late window, COMPLETE reader, R2-01, X-01. Original30/SAME13/ordered56 EACH3.12/
3.14/16sites/full maps/dynamic20E05-24E07 and EACH25 prior proof gaps remain.
Candidate NOT RUN / intended-failure-restored-pass PROOF NOT RUN / sensitivity
UNPROVED; genuine failed venue is no unavailable-support exemption. Latest
ASSESSED40038807544 remains FAILED/HealthFAIL11/EACH56UNKNOWN-null-zeroPASS/skipped0,
BOTH poll-sleep absolute TimeoutErrors/provider+CLI generations present, state/
PPID/adoption/waitowner/cause unproved; TERM15/INT2 diagnostic-only. No new
archive/member/behavioral/test-authoring/Product/reset/native-closure acceptance.
Units RETIRED; integration INCLUDING callback/lifespan/SessionTracker
SKIPPED24342/211270–271. Only source/AST/byte/doc inspection and supported static
commands are permitted in this leg. Required all via durable jobs/TWOstatic
head/main, independent FULL review/same-H scoped SOURCE QA, normal hooks/nonforce
and manager guarded merge remain; no Product/protected proof allocation here.

The E05 witness prefix is bound to its actual byte/record offset, with every
E07 suffix record accounted. [Case and four-answer records](../../e2e/README.md#e07-c-source-increment--task-10773)
retain all missing proof. R/full remains HELD, with no new restart/rotation code.
C50 uses fixed16/12/8/6/8 partitions within unchanged480/original720;425 is
unmeasured arithmetic. Daily-only19UTC and the four execution artifacts are unchanged.
Source-only authoring is not independent review, merge, execution or acceptance.
All behavior/sensitivity/provenance/fit/closure/sanitation proof is UNEXECUTED;
dedicated controls UNAUTHORED; protected12 and repetitions unauthorized.
General/actual callback integration SKIPPED THR243seq42; retired units untouched.
The live cancel-CLI print mismatch and E04 output-cap/persistent-stop remain
unresolved. Sole ROOT TASK12445 resolves superseded TASK12281 and owns main delivery/execution
and collection, preserving all historical failures and unknown native ownership. No entire-reset or test-authoring PASS.

### E07 R hold restoration

THR291 seq119 held R implementation and merge pending assessed source-bound
first-daily timing. PR1043 merged as `e4ba47ce3ab528447d7cded481f721dec07d175f`
despite that hold; its review/static QA/lint did not release it. This bounded
correction restores the56-case active daily baseline and38 expected starts
(A12+B26;23 tasks/31 results), preserving the original graceful Pause restart,
E04/E05, C and TASK10801's valid C observation/evidence corrections.

R's active abrupt crash/recovery path, provider command, subreaper handshake,
publication-gap exception and required R artifacts/aggregate expectations are
removed. Accepted original E07/addendum and PR1043 source remain held history;
R is unimplemented in the active daily path, unproven, and not skipped-as-PASS.
See the [restoration and retained C assertion mapping](../../e2e/README.md#e07-restart-hold-restoration--task-10804).

D remains min(scenarios entry+480,original run+720), C50 with original
partitions; no D−150 prefix admission, R75 or final25 allocation survives.
Normal close uses the original order and caps inside D. Existing shared
nested deadline clipping retains E04 inner_text10, E05 release5 and inherited
browser response4/10; cleanup60/export120/hard900/target600/hosted15min and
other command/interruption240 bounds remain unchanged. No new budget or
measured-fit claim. Complete raw C evidence survives; only validated Pause
observation stamps differ in nonmutating cross-observation copies. Aggregate
independently reopens serialized content and exact same-observation joins.

Daily19UTC/default immutable source/Ubuntu/Python3.12,3.14 plus TERM3.12/
INT3.14/four7day execution artifacts and TASK10555/JOB4257/Pause ownership are unchanged.
Root10680 alone assesses owner timing and the hold; no new collector or run.
Required checks remain lint/static-only, normal hooks, independent full review,
scoped static QA and manager guarded merge. All behavior/sensitivity/provenance/
transport/persistence/delivery/sanitation/closure/fit proof MISSING/UNEXECUTED;
controls UNAUTHORED; protected12/RED-restoration-GREEN/repetitions unauthorized.
General AND actual CLI callback integration SKIPPED243seq42; units RETIRED.
Root remains INCOMPLETE for held R, wider E04, cancel-CLI mismatch and daily
acceptance. No deployment/serving restart/Jenkins/schema/auth/permission work.

### Ordinary attachment focused QA

`attachment-focused-qa.yml` is manual-only plumbing for the fixed
`tests/integration/test_attachment_feedback_shipping.py` F1–F8 component cases.
Register it through its separate plumbing PR before manager-dispatched QA of a
reviewed immutable production branch. It checks out `github.sha` without saved
credentials, uses frozen Python 3.14 dependencies and the unchanged integration
parent guards, and retains source/interpreter/command/stdout/stderr/exit/JUnit
under owned runner temp state. Setup or missing JUnit fails; the job is capped
at ten minutes and the command at 240 seconds plus fifteen seconds kill grace.
Never import, collect or execute this file on the live daemon host. Registration
and static checks are not behavioral PASS. All five historical custom-harness
runs remain FAILED; broader restart, simultaneous-race, process-tree and
scheduler proof remains UNPROVEN. No general integration/E2E/protected proof,
Jenkins, deployment, automatic trigger, retry or notification is added.

The same workflow's explicit `startup` opt-in (Founder THR308 seq301,
ROOT TASK-14301) selects exactly eight startup-isolation nodes / 39 finite
variants in `tests/integration/test_two_orgs_concurrent.py`; the default attachment
selection is unchanged. The root charges its separate ledger before dispatch:
two cycles, one maker qualification and one separate final-head QA slot per
cycle, four hosted jobs total, at most 20 minutes per whole job / 80 minutes.
Setup/refusal/failure consumes the original slot, without rerun, transfer or an
extra maker pass. It uses GitHub-hosted Ubuntu24.04, frozen Python3.14, unchanged
integration parent/lockfile and expected full event/checkout SHA, retaining actual
source, case, cut, outcome and cleanup evidence. Qualification and independent
source/fixture assessment precede production edits; only attributed execution
supplies behavior or sensitivity evidence. This exception grants no general
integration, Product E2E, live-host, deployment or restart authority. Required
PR/main checks remain Source Boundary Lint and Web Lint(Node24) only.

### Identity names core (THR-436)

Use the manual `identity-names` selection on a disposable GitHub-hosted
`ubuntu-24.04` runner. The 45-minute job checks the event SHA against the
clean checkout, installs frozen Python 3.14 dependencies and runs only
`tests/integration/test_identity_names_core.py` through the integration parent.
Never run it on the live daemon host, including through jobs.

```bash
gh workflow run attachment-focused-qa.yml --repo t-benze/happyranch --ref BRANCH -f selection=identity-names
```

Replace `BRANCH` with the pushed branch. Check the run head, `event-sha.txt`
and `source-sha.txt` against the intended commit. The workflow uploads
`identity-names-RUN_ID-ATTEMPT` on success or failure for seven days.
Read `identity-names-exit-code.txt` and `identity-names.xml` for the command
exit and per-case results. Missing results or skipped cases cannot establish
a pass. General integration remains skipped under THR-243.

## Explicitly selected guarded-merge CLI acceptance

Sole ROOT TASK-12299 releases this manual support for PR1159's adapter repair:

```bash
python -I -S scripts/verify_guarded_merge_cli.py \
  --source-root /absolute/pinned-worktree \
  --expected-head FULL_SOURCE_COMMIT \
  --output-dir /absolute/owned-task-scratch/new-run
```

Use a new output directory with an existing canonical parent outside the source
worktree. The stdlib-only parent checks the actual commit/tree and exact committed
bytes before and after execution; fixture head `aaaaaaaa…` is a separate synthetic
subject. Exit0 means all51 finite assertions cases passed, exit1 is contract RED,
and exit2 is incomplete/setup/isolation failure, never regression evidence.
`receipt.json` records source hashes, exact commands, assertions, observed/expected
values and exits; each case retains original CLI stdout/stderr/exit, transport
argv/order/responses, environment observation and any separately attributed read.

This requires Linux `/usr/bin/bwrap` and a supported executor admission for each
actual command. A successful prior probe confers no transferable permission. A
namespace refusal stops before product execution; jobs do not bypass refusal.
Every case uses fresh user/mount/network/PID/IPC/UTS/cgroup namespaces and disposable
cwd/home/tmp. Read-only `/usr`, `/lib`, `/lib64` provide the system interpreter,
stdlib and dynamic loader only; no host home, `/etc`, `/run`, repository `.git`,
runtime data/config/store/credentials or daemon socket is mounted. Private proc/dev
support Python and isolation observation. Before product execution the driver
records changed namespace identities, loopback-only interfaces, absent host paths,
closed environment and empty cwd. These are scoped venue observations, not a
security certification against hostile same-user source changes.

Only `runtime/__init__.py`, `runtime/daemon/__init__.py`, `pr_ci_merge.py` and
`pr_ci_waiter.py` are mounted at their package paths. Parent AST/import inspection
refuses an expanded import closure. The actual shipping CLI runs under absolute
`/usr/bin/python3 -S -m runtime.daemon.pr_ci_merge`, with only `/src` added to
PYTHONPATH, no site/user startup and a closed environment. Disposable fake-only
PATH resolves gh/happyranch to owned deterministic executable transports; no live
runtime/provider/GitHub interaction or callback occurs. Fakes return observations;
the real CLI, guard, verdict extractor and adapter make decisions.

The table covers A1 action-time H→H2 rejection, A2 protection refusal, A3 exact
remote success values, A4 native nonzero/signal/exec failures, A5 independently
varied invalid metadata/query failures, A6 lost action response followed by a
separate read-only `_gh_fetch_merge_result` observation, and one earlier extractor
conflict. A6 compares independent CLI failure/exit/absent merged metadata and
native cause against the observer's successful actual remote values and the
combined one-action ledger. Raw process receipts stay separate; rereading a
harness-owned receipt file supplies no product immutability evidence. Each case
is bounded at5s, the invocation at60s, with fixed51 cases,
128KiB per-file output limits, CPU/memory bounds and owned process teardown.
No real timeout sleep, retry, second action or production injection seam exists.

ROOT TASK-12299 step5 additionally allocates eight finite scratch-only production
regressions: M1 permissive review conflict, M2 QA before review, M3 duplicate
successful action, M4 replay failed action, M5 failed action promoted by remote
confirmation, M6 lost native action exit/cause, M7 lost action transport details,
and M8 lost confirmation cause/uncertainty. Each gets one full existing table RED
and byte-exact forward restoration/GREEN in a registered guarded scratch worktree,
using clean local-only commits as expected heads. Only `pr_ci_merge.py` is mutated;
the source identity fence and other three modules remain exact. Never publish
proof commits. Reuse attributable pre-fix570b1c30 evidence for the original fix.
The final candidate also gets one full-table GREEN and five process/order
repetitions. This is a bounded allocation, not standing mutation authority.

This selected CLI acceptance stays outside automated all/hooks/PR/main checks.
It restores no retired units and invokes no general integration (INCLUDING
callback, SKIPPED24342), E2E or build. The PR body carries four authoring answers,
case attribution and actual evidence. The consolidated A6 harness self-comparison
is owned by retained keepers `CLI exit`, `CLI verdict`, `actual remote commit or
absent failed receipt`, `actual remote time or absent failed receipt`, `original
native failure cause preserved`, `complete transport order/no replay`, and the
later observation checks. M5 must make the failed-CLI keepers RED while the
separate observer still reports its actual remote values; restoration must be
byte-exact and GREEN. Fresh full independent review and same-final-head QA,
exact-head two lints and the live manager's genuine merge/remote observation remain
required. Fixture success establishes neither real GitHub enforcement nor live
manager interruption/cold/runtime/merge acceptance.

## Explicit manual coding-reader and safeguard observations

ROOT TASK-12299 steps12/13/17 allocate F5-R1c/F8-R1c SYNTHETIC reader mechanics,
separately from the four-module adapter lane above. The maintained parent is:

```bash
# Legacy Coding reader campaign removed (THR-336 cleanup B).
```

**Acceptance is incomplete until actual complete observations and proof exist.**
The driver now names every required F5-R1c/F8-R1c case and refuses missing or
duplicate or unknown executed case IDs and setup/teardown failure. Assigned
completion and outstanding broader targets are separate explicit fields.
It includes populated literal @1 template/native task/result history and natural
shared-budget aggregate attempts. Traversal and intermediate-copy byte cases
compose actual queued/release readers with their original allowances; every
component has an immediate independently admitted positive sibling. Historical candidate
attempts combined two400-row ordinary native-history components, each first
admitted independently, through the actual queued owner. They retained the actual
earlier stopping bound if traversal/bytes prevent8193 candidates. The native
18-column reader spends at least19 visits per candidate, so its current32768
visit bound is stricter than8193 candidates in this named fixture family. The
historical component input arithmetic at the former16384-visit bound was
C413/T9601; the combination observed C771/T16385.
The native-only18-column candidate8193 overflow lower bound is155649 visits
(8192*19+1), with no global infeasibility claim. Assigned cumulative accounting
and traversal dominance may complete; `outstanding_broader_targets.candidate8193`
stays UNPROVED, never candidate-guard/full F5/F8/program/runtime PASS.
No counter is preset to exhaustion and no default limit is lowered. Each
successful aggregate component also compares its exact candidate/byte/visit delta
with independently fixed input arithmetic: full row/string sizes, canonical JSON
member/delimiter counts and the original reservation contract. The schema has
its own positive/refusal byte and traversal siblings through the actual private
`_read_workflow_schema` boundary. Input-only arithmetic includes all complete
native scans and both retained source-row comparison passes. Traversal sizes
come from fixed JSON grammar/member arithmetic. Byte siblings use sixteen bounded
ordinary native result output values: release and the complete queued/native
component each fit independently, while their complete-schema composition crosses
16MiB. No production result or observed counter selects a fixture size.

ROOT12299 step25 extends the same case table with23 complete-reader rows (65
reader observations). Step26 / TASK12457 adds the pristine complete-J constructor
sibling, for66 assigned reader observations plus the unchanged14 safeguards. Full populated
release/old-document/native fixtures inspect original identity/version/command,
six typed rows, absent mapping prefix and complete queued outcomes; separate public
`validate_workflow_schema` and the former standalone Coding validation entries (retired by THR-336 cleanup B)
returns remain J/J/None. Source-aware external profiling and SQL observe one
complete acquisition and shared actual allowance identity, including supplied
prior consumption and empty-J native typed/JSON discrimination. Wrong allowance
types and malformed/reserved native metadata refuse categorically. Disposable
controller SQL changes one retained row after acquisition to distinguish full
storage/provenance/canonical equality from an ID exemption; these changes are
explicit fixture inputs, never a product mutation or authentic human history.
Every read retains original schema/rows/FKs/integrity and caller transaction;
standalone complete reads open/end only their own snapshot. On the SAME connection,
committed valid fixture changes require a new complete inventory in the next
snapshot; later corruption refuses. Actual post-scope SELECT/fresh siblings retain
cleanup and live2s/2048-event protection. No native runtime owner, actor, claim,
readiness flag, import inventory or resource radius is added. Genuine
`CodingImportSupport._storage`/`start_in_writer`/native positive paths remain a
separate root-owned venue dependency. This increment requires its own actual
intended sensitivity, byte-exact restoration, complete GREEN and five fresh
process repetitions before any proof claim; historical42+14 receipts retain
original-head attribution. Candidate8193/full F5/F8/native/all-org remain UNPROVED.

TASK12380's native namespace refusal and unexecuted evidence remain historical.
ROOT's later successful product-free probe grants no campaign permission. Each
concrete verifier invocation needs its own standard narrowly reviewed command
admission where required, exact clean source commit and hash-pinned inputs/env.
An unavailable/rejected operation stops; no job/executor/host fallback. Source
inspection and frozen dependency hashes are not executable qualification.

The host requires Linux x86-64, effective Python3.14 with `-I -S`, `/usr/bin/bwrap`,
and an independently admitted namespace venue for each actual invocation.
Namespace refusal stops execution; do not retry through a job, a host import,
a reduced schema, module mocks or a different isolation mechanism. Source must
be a registered non-primary worktree at the supplied clean actual commit;
proof variants likewise require their own real clean local commits. The explicit
inventory names the existing conservative212-module closure, package ancestors,
two literal dynamic import targets at that historical checkpoint. Cleanup B
removes the old Coding v1 resource with its operational readers; the historical
verifier inventory is not current import or package qualification. Hashes
are derived from actual committed source before/after each invocation, allowing
an allocated proof commit without replacing its expected head or byte fence.
Unknown static/dynamic imports, resource access, escaped paths or drift refuse.
The inventory is conservative source analysis, not executable reachability proof.

Prepare a NEW production-only frozen environment outside isolation, beneath
actual task scratch, with the existing supported tool:

```bash
env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/absolute/owned/task-scratch/env \
  UV_CACHE_DIR=/absolute/owned/task-scratch/uv-cache \
  uv sync --project /absolute/registered/clean/task-worktree \
  --frozen --no-dev --no-install-project --no-build --no-python-downloads \
  --python /usr/bin/python3.14
```

This installs existing locked binary dependencies only, without installing the
project. Do not reuse the shared development environment or change the lock.
An unavailable wheel/interpreter/build requirement stops execution. Retain the
actual command, tool/interpreter versions and native exit. Hashing and static
native-dependency inspection may occur on host; no product import, constructor,
SQL fixture preparation or reader call may occur there.

Input JSON is closed and accepts only this allocation's synthetic origin:

```json
{"format":"coding-reader-history-input@1","origin":"SYNTHETIC","org_slug":"synthetic-reader","fixture":"full-j-release-v1","source_head":"FULL_40_HEX_COMMIT"}
```

The separately retained environment manifest is closed too. Its keys are
`format` (`coding-reader-frozen-environment@1`), `lock_sha256`, `environment_root`,
`interpreter` (canonical `/usr/bin/python3.14`), `stdlib`
(`/usr/lib/python3.14`), `site_packages` (canonical private env path), `files`
(absolute-path→SHA256 for the entire site tree and explicitly selected stdlib,
interpreter, pyvenv.cfg and native-library files), `native_libraries` (explicit canonical
system library paths), `distributions` (installed name→version), `wheels`
(distribution→hash of its installed WHEEL metadata), and `metadata` (interpreter
`version` integer array, runtime/lock/install provenance, explicit native SONAME
aliases, and `wheel_archives`). `wheel_archives` maps EVERY installed normalized
name to the closed `{path, sha256, filename}` of an actual owned `.whl` beneath
the environment's task-scratch parent. Acquire only existing locked wheel
artifacts outside isolation. The parent verifies their actual SHA256 against
uv.lock and compares archive payload files with installed bytes (installation
RECORD is separately inventoried); unsupported wheel data paths refuse. Installed
WHEEL metadata alone is insufficient and refuses before product execution. Every mounted
file must have a retained digest. The exact stdlib/native closure is explicit,
with no broad `/usr`, `/lib` or host-home mount. The loader's `/lib64` operand is
derived only from the canonical loader admitted in BOTH `files` and
`native_libraries`, with its actual digest checked before command construction
and again in the closing environment bookend. Missing native dependencies
or environment metadata are setup failure, never a reader observation.

The parent has closed options, a fresh output directory and closed child env/fds.
The child gets new user/mount/network/PID/IPC/UTS/cgroup namespaces; source,
interpreter, dependencies and resources are read-only. Only its owned `/work`,
`/tmp` and result paths are writable. It records namespace deltas, loopback-only
interfaces, environment, interpreter, absent host home/runtime/config/socket
paths and an empty cwd **before** adding product paths or importing product code.
Product subprocess/network operations are refused. Import/resource tracing must
agree with the inventory. These are bounded synthetic observations, not hostile
same-user security certification or hard OS-I/O timing guarantees.

The embedded driver uses the ordinary full native Database and complete J fresh
initializer on separate ordinary in-memory SQLite connections, checks the independently
constructed pristine whole native/J reference, and retains
all schema definitions/columns/FKs/index metadata and saved native rows. In-memory
storage avoids native WAL scratch expansion under the unchanged 2MiB file bound;
it neither reduces the schema nor uses the candidate as the reference. Its
synthetic fixed publication uses separately retained fixture inputs and compares
returned identity/version/original command and six full typed rows. It does not
call the publication constructor to derive its oracle. Human-looking strings
in these disposable rows prove no actual Founder action, task/SID, native launch,
current grant or authentic publication. Authentic history is not an input in this
allocation. Complete fixture recognition must succeed before negative siblings.

Implemented observations cover absent/valid omitted and explicit None; actual
supplied budget's prior work and wrong-type categories; foreign-org, malformed,
full-row/storage/command/admission/journal, extra and orphan siblings; queued and
complete J `validate_data=False` success/refusal; caller transaction and prior
uncommitted native noncoding work; and standalone queued transaction closure.
Each records bounded actual SQL statement prefixes plus whole-statement hashes/byte
lengths, native rows/integrity/FKs, in_transaction and
available actual budget counters. Prior-consumption/lower-bound assertions are
optional-path coverage only, never aggregate-composition acceptance. Populated old-history uses the actual version-aware @1 template reader,
ordinary native task/result constructors and complete-J/queued readers; exact
bytes, pins, typed rows and caller ownership remain observable. Natural aggregate
attempts record per-component before/after counters and bounded actual SQL trace,
with input-derived intermediate-copy sizes. Real release entry/return observations
also assert cumulative candidate deltas and forwarding through the supplied budget.
Candidate8193 remains an explicit outstanding broader target even on scoped GREEN.

Exit0 requires the complete assigned observation table and teardown; exit1 is
contract assertion RED with observed/expected values; exit2 is incomplete,
setup/isolation/input/fixture/dependency failure and never RED. Missing assigned
observations or unexpected unproved gaps force exit2; the explicitly outstanding
broader candidate8193 target remains visible independently of assigned completion. The foreground invocation is bounded at60s, native
wait at most55s, each observed case at2s, CPU40s, address space768MiB, per-child
file2MiB and128 descriptors. No sleep/hang/retry is used. Timeout kills and reaps
the owned process group; namespace teardown owns private fixture storage. Output
retains `receipt.json`, native stdout/stderr and complete original driver observations
in deterministic `observations.json.gz` (2MiB compressed/16MiB expanded bounds).
The concise receipt indexes cases and failed assertions; full schema/rows/query
traces remain in that compressed artifact. Compression preserves the file bound.
Source/input/environment identities are checked again on refusal as well as
success. Existing output is never reused or removed. No historical cleanup runs.

Step12 separately allocates M1 release budget reset, M2 queued forwarding loss,
M3 complete-J forwarding loss, M4 nested byte/traversal reservation loss,
M5 full typed publication equality weakening and M6 caller rollback regression.
Each requires an initial complete GREEN, one intended full-table RED on an owned
registered guarded local proof commit, byte-exact forward restoration and GREEN.
Proof mutation remains forbidden until an actual initial complete GREEN exists.
The historical step12 scoped completion required42+14 observations; step25 requires65+14 and
allocated sensitivity/restoration/teardown proof. The authentic original
candidate8193 native0/verifier2/42-INCOMPLETE receipt remains history, and the
broader candidate8193 target remains explicitly UNPROVED. Assigned accounting
and traversal dominance are only a partial prerequisite, never candidate-guard,
full F5/F8/program/runtime or all-org PASS. Unexpected assigned `unproved` gaps
still prevent exit0. The final candidate owes complete GREEN plus five fresh-process full-table
repetitions. Missing proof is review-blocking under test-authoring-evidence-gate;
no conditional test-authoring PASS follows from source or subset counts.

The PR case record retains each assertion's four authoring answers and actual
attribution. Full independent review and genuine FAILED12291-linked same-final-head
QA remain root-owned, followed by two exact-head lints and genuine live-manager
guarded merge/remote observation. Python units stay RETIRED; general integration
INCLUDING callback is SKIPPED THR243seq42; E2E/build/native lifecycle tests are not
selected. The former move-only `team_move` reader prerequisite is historical
after PR-3b. Full consume/support/settings/@3 and actual actors/scopes,
release import, installed/serving runtime, scratch merge/rollback/two-org/backup
remain separate unfinished prerequisites. No coding readiness or live operation
follows from this support.


Step17 adds exactly14 safeguards in the same command: L0–L3, R0–R7,
A-traversal and A-bytes. `--case-set reader-support` selects their proof disposition
while retaining the real reader siblings and aggregate fixtures; no automatic
CI/hook/merge lane is added. The closed `loader-L0` through `loader-L3` selections
are fresh stdlib controllers for those four records, not arbitrary script selectors.
A standard immutable synchronous Popen audit veto precedes actual verifier main.
L0 expects one intercepted bwrap attempt and raw verifier2; L1 omitted membership,
L2 wrong digest and L3 noncanonical alias expect exact setup2 and zero attempts.
Git source probes are separate. No loader record spawns bwrap or imports product;
the full qualified reader sibling supplies actual positive namespace execution.
Each loader record independently projects actual inner `receipt.environment_before`:
L0 requires its exact canonical loader, both memberships and original digest;
L1–L3 require the key ABSENT, distinct from present/null/empty/malformed. Revised
S1 optional fixed-loader admission and S3 alias admission change only
`admit_loader`; their intended RED observes invalid persisted admission before
the unchanged later native-alias guard, never an invented bwrap attempt.

Destructive queued observations use pre-read serialized SQLite fixture INPUT,
with a committed independent baseline and genuine caller BEGIN/uncommitted
sentinel on the actual disposable connection. Transaction/native-row/integrity
effects are observed before disposal. Supplied budgets remain the identical
objects, including across aggregate queued/release phases; isolation does not
replenish work. Original fixture/savepoints remain independent input for later
rows, not a product transaction repair or candidate-returned-row oracle.

One shared support scope protects installation, pre-snapshot, actual work,
post-snapshot/assertions and unconditional detach/disarm/handler restoration.
R0 normal/R1 refusal/R2 delivered alarm/R3 exactly2048 real trace events/R4 sticky
2049 plus one extra event/R5 pre-snapshot/R6 post-reader/R7 partial-install fault
record actual timer/handler/callback state and cause. SQLite callback exceptions
may be swallowed; sticky overflow is checked outside the callback. R2 proves
arming/delivery only, never elapsed expiry or a hard wall. Every resource record
observes a real post-scope SELECT and a fresh sibling. Both A records observe
actual aggregate caller snapshots/reader entries under live2s/2048-event bounds,
with original product/counter/transaction assertions. Independent outer containment
runs AFTER failed-cleanup observations, never converting cleanup failure to PASS.
The existing standalone queued row enters the same shared scope before trace
installation/snapshots/work/observations. An outside standard observer checks
actual queued/release/snapshot/observation live timers, bounded callback ledger,
real BEGIN1/ROLLBACK1 and final transaction false; cleanup and actual post-scope
SELECT/fresh sibling are observed before immutable outer containment.
Expected negative raw setup2 outcomes remain distinct from support assertion0/1.

Only the allocated M1–M6 product and S1/S2/S3/S4/S5/S6a/S6b/S7/S8 support variants
may establish sensitivity, one at a time in guarded registered clean proof
worktrees. Each needs full assigned intended assertion RED1, normal forward
byte-exact restoration and GREEN; setup/import/oracle failures are not RED.
The loader audit veto, outer containment and source/dependency fences remain
immutable. Final restored reader/support GREEN and five fresh-process repetitions
remain required. Preserve every failed/incomplete receipt; historical native0/
verifier2/42-INCOMPLETE is unchanged. Source review and independent same-head
executable QA are separate gates. Python units are RETIRED; general integration
INCLUDING callback SKIPPED24342. Old ROOT10693 waivers are historical, and do not
waive this current finite campaign or establish authentic/live readiness.


R/A `scope_outcome_code` records the caught SUPPORT-scope outcome (2 refusal,
0 normal return); it is not a separate OS process exit. L `raw_verifier_exit`
is the actual recursively invoked verifier-main result under the immutable veto.
The physical namespace/controller exits and top-level verifier assertion result
remain separately recorded. The closed loader selections pass the same interpreter,
source-script and owned-output admission as the full command before dispatch.


### Start-reader source composition and blocked support

PR1165 is merged at `fee7aa7222dbc80e16492258c15f8fa3214fabad`;
TASK12436/TASK12438 review/synthetic QA at `aa9e64ad3a568b080571f86c6453d191aa6c706b`
belong to that prerequisite only. The next source change composes complete
schema validation and `CodingImportSupport._storage` with start's pre-write
mapping/import/queued inventory and native/child allowance. Retained source-data
checks reuse the same local import history with full original-row comparison;
empty J's native discrimination also consumes the allowance. Public return
meanings, caller transaction ownership and fresh post-write validation remain.

TASK12440 allocated source/static/publication only. TASK12448 / step25 added the
complete-reader assertions above; its qualified0b021bf5 invocation returned
native0/verifier2 before any reader case. That unchanged production initializer's
two-column audit projection/six-column type mismatch remains setup INCOMPLETE,
never sensitivity RED. ROOT12299 step26 / TASK12457 corrects only bounded-J audit
selection to all SIX original columns with the same strict native storage types
and cumulative allowance. Legacy/unscoped/unbounded audit behavior is unchanged.

The nearest existing pristine complete-J construction now has a stable observable
constructor sibling before dependent use: exception versus independent success,
literal J, original native schema/rows, transaction ownership, installed coding
tables, FKs and integrity. A failed constructor assertion records contract_error
and missing dependent IDs; ordinary import/setup crashes remain setup_error.
Neither becomes a successful row. Existing65 reader IDs/14 safeguards remain.
Native audit fixture task_id uses a nonnull synthetic scope; its bytes are charged.
Aggregate original-row oracles use the fixed variant provenance, independently of
returned inventory/counters. No limit/type/schema/reference/manifest is weakened.

TASK12457's same-command maker record retains actual constructor RED/GREEN,
intended audit-storage/duplicate-acquisition/allowance-reset/comparison-charge/
retained-equality/stale-snapshot/caller-rollback RED and byte-exact restored full
GREEN, with local proof commits never published. Final-head full GREEN and five
fresh-process full/sibling repetitions retain exact source/input/environment
bookends, assertions, native/verifier exits and reap evidence in its task/PR case
record. These are manual SYNTHETIC observations, separate from independent QA and
lint-only automated checks. Native start and readiness overrides remain excluded.
Existing `release-accounting`
cases observe standalone queued/import/schema readers, not the whole
`support._storage`/start pre-write read boundary. Its affected extension stays
in this maintained command and conservative import manifest, using the
same qualified namespace/frozen environment, independently fixed synthetic
inputs, complete schema/rows, bounded trace/timers and exact clean source.
It uses an independent query/counter oracle for single history acquisition,
shared schema/native/child consumption, original-row/provenance refusal and
fresh reconstruction after writes/snapshots, plus original transaction/replay
observations. Actual start/native actors cannot be fabricated by synthetic
fixtures; genuine native-boundary proof needs its separately authorized venue.
Minimum support/allocation details are returned in TASK12440's source handoff.
Affected private-reader maker proof is recorded separately from the still-missing
genuine support/start/native venue and independent same-head executable QA; broader
candidate8193/full F5/F8/runtime/all-org acceptance remains UNPROVED. No old-root
waiver or historical42+14 campaign covers this source head. Full independent
review returns directly to ROOT12299; root allocates actual same-head executable
QA before a later live-manager guarded merge. Local `scripts/local_ci.sh all`
and the two hosted required checks remain lint/static only.


## First coding edge source — ROOT12299 / TASK12488

The development -> code_review writer, complete two-attempt readers and selected
reviewer lifetime remain behind disabled coding readiness. This assignment runs
only clean exact-head scripts/local_ci.sh all, normal hooks and one hosted
Source Boundary Lint / Web Lint (Node24) observation. The existing OpenAPI
snapshot generator may check served metadata parity; it is not behavioral proof.
No new tests, verifier assertions, runner or native experiment is allocated.
F1/F2/F3/F4/F5/F8 native progression, negatives, red-green, mutation/restoration,
repetition and executable QA remain UNEXECUTED. Python units RETIRED; general
integration INCLUDING callback/lifespan/SessionTracker SKIPPED24342. No old-root
waiver applies. Existing synthetic complete-reader evidence proves its original
reader scope only. The root must allocate the existing real OrgState/start/
TaskInvocation/RetryClaim/callback/host/outer venue and readiness prerequisites;
no fake native fixture, patched readiness, ad hoc E2E or build substitutes for it.


## ROOT12299 step29 approved review to independent QA source

TASK12502 continues SAME PR1170 with a disabled exact-subject approved-review to
one independent qa edge and conservative held QA outcome. It extends step28;
readiness stays false and final-manager/merge/operational prerequisites remain.
Required clean committed exact-head `scripts/local_ci.sh all` is lint/static only,
with Python3.14 and Node24, normal hooks and nonforce publication. Observe the
actual exact-head Source Boundary Lint and Web Lint (Node24) once without waiting,
dispatch or rerun. Every push renews independent FULL review and actual head gates.
The allowed existing `uv run --python 3.14 python scripts/generate_openapi_snapshot.py
--check` operator compares route/method/parameter/status summaries, not full
response-component validation, runtime or behavioral acceptance.

No tests/assertions/verifier support, product/native/SQL experiment, E2E or build
is allocated. F1/F2/F3/F4/F5/F8 native/behavior/negative/red-green/mutation/
restoration/repetition/executable QA remain UNEXECUTED; no old-root waiver or
test-authoring PASS. Python units RETIRED; integration INCLUDING callback/lifespan/
SessionTracker SKIPPED24342. Existing-owner native dependencies add the actual QA
constructor, pinned upstream developer+reviewer results and explicit QA supplement,
three-attempt cold/current/schema/drain/replay/settlement observations; no new
runner or readiness override. ROOT retains genuinely failed-child-linked final-head
execution and entitled live-manager guarded expected-head/no-admin merge plus
remote commit/aware-time observation before its own callback.


The ROOT12299 step31 disabled final-manager source is documented in
[the coding contract](../specs/2026-10-14-ordered-coding-workflow.md#disabled-live-final-manager-source).
The fourth coding-owned manager uses a LOCAL single-attempt finalize command;
only original settled QA PASS admits the repaired event@6 edge. Historical held QA
records stay held. Own-session selected upstream metadata, strict actual exact-H
Source Boundary Lint and Web Lint (Node 24) successes, saved intent and immediate
live revalidation precede reviewed expected-head/no-admin guarded action. The selected
mapped repo_key/raw-origin-digest/opaque-ID binds the actual checkout and GitHub
target; navigation is consistency only. Original OrgPaths/assigned-principal
workspace capture selects ONE task/attempt reservation across cwd/key/path
variants, with full reference/root/output/native/history reconstruction. Existing
or partial reservation refuses a second action, including failed recording. Actual
remote commit/aware time precedes its own final-output@2 callback; daemon settlement
only records performed work after host/positive outer closure. Partial intent or
transport loss never retries; pending checks hold without coding jobs. Readiness
remains unconditionally disabled. Source/static only; native/behavioral proof
UNEXECUTED, units RETIRED/integration INCLUDING callback SKIPPED24342, no old-root
waiver or execution/merge/activation grant.

ROOT12299 step32 source correction adds uncertainty-only native-manager command/event@3:
prebinding holds retain the actual original preparation/queue identity with absent
workspace/claim/host; missing-close holds retain the original bound workspace/claim
and absent current native close. Independent readers keep both held and preserve
literal @1/@2. Successful selected output still needs complete original capture.
The own-current-original-final-manager GET is exactly browser-excluded and denied
by the existing native raw/normalized gate before unchanged credential handling.
Route fixture four-answer evidence is recorded; attributable RED/GREEN and native
gate proof remain UNEXECUTED/unallocated, never test-authoring PASS. Only source,
lint/static, normal hooks/publication; units RETIRED, integration INCLUDING callback
SKIPPED24342. Genuine final-head executable QA/live-manager action stays root-owned.

### R2 canonical coding settings source

The retired focused web tests covered shared-client canonical request bytes,
one-send behavior (401/503), explicit original-key GET and W1 route shape.
Their historical receipts do not establish current coverage or prove backend
persistence, human authority, CAS, interruption, concurrency or native execution.
Existing `uv run --python 3.14 python
scripts/generate_openapi_snapshot.py --check` compares the served summary only.
Required clean committed-head `scripts/local_ci.sh all` remains a durable-job,
lint/static-only check. Missing stateful/native venue proof is honestly NOT RUN;
Founder320seq99/v25 permits review with that limitation. Swift proof is
UNEXECUTED / FOUNDER-EXEMPTED / NONBLOCKING93; integration INCLUDING callback,
lifespan and SessionTracker SKIPPED24342; Python units RETIRED. No E2E/build/native
campaign, proof framework or new merge check is introduced.


### Founder coding settings page

The retired coding-settings page tests rendered the real route/provider/client
over MSW: E0/refusal/populated states, complete canonical save, disabled-retain, distinctness, 409 retention, uncertain
lock plus original-key GET (committed; 404/error/repeat stay locked with one PUT),
fields locked during a pending save, same-org late-read ordering (resolve and
reject), send ownership across A→B→A during/after the PUT, org A→B isolation and
en↔zh-CN with no requests. Historical results are UI/transport evidence
only; they are not current verification and prove no backend persistence,
authority or native behavior. Screenshots/browser runs are separate evidence.

TASK12651 historically extended the same F6/F8-R2 record/runners for dedicated
options and explicit first save: E0 complete/missing/foreign/unsafe options, required format,
advanced-authority adoption with409 draft retention, options revocation with exact
disabled-retain/original fence, and late org options isolation. Client cases
check same-bearer/no-query GET and refuse malformed/unsafe/foreign/duplicate
choices. Attributable pre-fix page and temporary validator-regression failures,
byte-exact restoration and passing focused results belong in the maker/PR case
record; these MSW assertions prove only UI/client behavior. OpenAPI summary and
route classification remain supported static contracts. Genuine backend SQL/
authority/persistence and screenshots/layout are NOT RUN without an authorized
compatible venue; no new proof harness or build/native/E2E campaign follows.
Swift proof stays UNEXECUTED / FOUNDER-EXEMPTED / NONBLOCKING320seq93, separate
from99/v25. Units RETIRED; integration INCLUDING callback/lifespan/SessionTracker
SKIPPED24342. Root-owned workflow/operator/live-manager acceptance remains.


## Settings-pinned engine composition evidence

This increment changes closed start syntax and coding reader composition, not
routes/classification or settings-client transport. The supported idle-schema
operator checks served-summary parity; CLI help checks command registration.
They do not prove full callback schema semantics, persisted settings pins,
cross-team progression or interrupted settlement. The former native move
projection checkpoint is historical after PR-3b.
Accepted F5-R1a/b/c and F6/F8-R2a/b/e executable contracts remain NOT RUN / PROOF
NOT RUN without the genuine compatible venue. Under Founder320seq99/v25, no new
proof tooling or routine unchanged W1/client repetition is required. Missing Swift
proof remains UNEXECUTED / FOUNDER-EXEMPTED / NONBLOCKING93; Python units RETIRED,
integration INCLUDING callback/lifespan/SessionTracker SKIPPED24342. Required
clean committed-head local all and both hosted exact-head lints remain static
only, through normal hooks/nonforce publication and independent full review.


ROOT12568 cancellation source uses the existing task-owned clean committed-head
`scripts/local_ci.sh all` lane, normal hooks
and literal exact-head Source Boundary Lint / Web Lint (Node 24). Existing
operator CLI help, imports and idle served-schema summary may check the new
run@7 registration; they do not exercise cancellation/native/SQL races.
No tests/fixtures/assertions or proof venue are added by this increment.
C11/F5/F8 cases include separately cancelled G1 then ordinary ancestor cascade
with no G2 (P alone, P/S, multiple retained graphs), then higher live Q through
terminal ordinary P. Retained discovery follows authenticated dependency paths
separately from the live mutation walk; newly captured rows below stopped paths
must be terminal and graphs already cancelled. Hidden live work refuses, unrelated
ordinary subtrees stay untouched, and P/G1 retain original rows. Cases also cover
normally reachable retained G1 plus fresh G2,
and pre-write point-stop refusal for coding-dependent ordinary ancestors
(live/cancelled graphs, deeper ancestry) while ordinary-only point stops remain.
The all-retained stop appends only a distinct closed ordinary-operation audit;
no second G1 cancellation fence/control/result. Genuine original PID observations
before/between/after later ancestor stops require exact reconstructed historical
boundary equality and complete independently replayed native suffix/current SQL
closure. Event/audit/heartbeat order conflicts, arbitrary cutoffs and full-row drift
must refuse on the same original aggregate allowance. This source correction has
no executed native/race/rollback proof. Missing/foreign/orphan/duplicate
or tampered overlays, audit IDs/order/actor/operation/original rows/membership,
and exhausted original aggregate allowances refuse and roll back before controls.
No ordinary live-to-cancelled overlay may appear in two independent batches.
Cases also retain progressed development/review/QA/final/revision/successor ancestor overlays,
prepared/unknown owners with no control/PID, missing/throwing controls, and
positive-settlement/duplicate/exact-callback/rollback keepers. Complete readers
must preserve original bytes/membership and independently close every batch;
root-tail incomplete must retain unresolved ownership after business COMMIT.
These are source requirements, not results of lint. C11/F5/F8 execution/causal
proof is NOT RUN / PROOF NOT RUN without an authentic entitled venue under
THR320seq99. No old-root execution waiver is inherited.
Integration INCLUDING callback/lifespan/SessionTracker remains SKIPPED24342;
Python units RETIRED; missing Swift proof remains UNEXECUTED /
FOUNDER-EXEMPTED / NONBLOCKING320seq93. No E2E/build/native campaign follows.

Founder THR320seq136's sole recovery ROOT12727 retains clean committed-head
static all, both literal final-head hosted lint receipts, normal hooks/nonforce
publication, FULL independent review and separately routed scoped QA. Genuine
four-stage/schema-import/operator/scratch availability is no longer a source-merge
prerequisite. Real workflow/Founder persistence/across-team/two-org/backup/reopen/
rollback acceptance remains NOT RUN/open, required before ordinary work/activation.
Historical checkpoints and failed roots are not rewritten or revived. Readiness
and require_ready remain unconditionally disabled; no E2E/build/live run follows.


## Historical launcher ownership diagnostics — TASK12803 / ROOT12738

Manager step39 accepts exact TASK12796 consolidated54165B/SHA256
`7959be74101b32b2b54c616e1d280f8e94746cd37e4a4cc457fcaa902ce9969b`
after independent12799 DESIGN ONLY PASS15083B/SHA256
`d7fada62c8f09ead0795ac27af00ada7bacd2288e92fb5d8fdcbeaacf7b43724`.
Founder THR291seq362/current DEV-G03 brief authorizes exactly run.main/command/
cleanup/failure/export preparations, Owned initializer/sample/cleanup diagnostic
additions and nearest README/local-ci parity. The original observe watcher is
unchanged; no helper, observer/channel/traversal/poll/consumer/venue is added.
See [the existing keeper/four-answer record](../../e2e/README.md#launcher-ownership-evidence-task12803--root12738).

Baseline-only ownership_evidence separates historical immutable successful
allocation plus ORIGINAL complete terminal outcome from current liveness. Main's
ORIGINAL pre-TERM entry sample may join bound_terminal_absent; interrupted/partial
absence remains unknown, current joins require independent generation brackets.
The watcher owns at most one active slot; whole original immediate-child harvest
refuses partial/18th/unknown rather than clipping or sampling again. Original
Popen numeric PID is permanently excluded from all optional wait probes, even
unbound/reused/absent; unknown numeric identity refuses. Registered nonphase
observations use ONE pidfd_open, ONE P_PIDFD/WEXITED|WNOHANG|WNOWAIT waitid and ONE
close opportunity; uncertain acquisition/close disarms later opens. None/ECHILD/
eligible exit stay distinct and establish no adoption/exclusive custody/reaping.
Only original actual positive returns and ORIGINAL decode supply raw W/decoded E;
conservative generation joins never transfer status to the phase.

TASK12814 corrects independent FULL reviewer12810's HIGH active-slot race in
Owned.sample only, within manager step40's existing qualified radius. In the exact
schedule, watcher passes the old checks, main closes the phase during formatting
(and may replace its reference), then watcher installs a candidate within time.
The candidate is now the failure-cleanup target BEFORE store, and a post-store
gate checks the original claim, binding/phase references and monotone active
window. Invalidated attempts permanently refuse with null targets/stat fields;
an interruption scrubs the installed candidate, not just the displaced claim.
There is no later positive store/check-store gap, new lock/wait/clock or window
reopen. Stopped-watcher-only freeze prevents provisional content escaping.

The SAME R2-08/R3-05/R3-06 case/four-answer record covers closure before/during/
after formatting through installation and post-check, phase/reference replacement,
claim reentry, and interruption before handoff/between handoff-store/after store
before admission. Independent FINAL bytes after stopped/ended freeze require
refused/unbound for closure alone, refused/reentry for changed reference/claim,
or incomplete/interrupted with null targets/stat fields (an unfinished displaced
claim projects incomplete/incomplete). The unaffected completion before closure
remains complete/none/bound_live with a subsequently terminal phase. Closure after
the successful post-check follows that earlier valid store; global unavailable
freeze remains data=null/omission. C exceptions, H actual ordering and J reopened
FINAL bytes have separate risks; existing hosted Ubuntu EACH3.12/3.14/private-root/
public boundaries and four answers remain. No executable test, fixture, verifier,
seam or proof is added; this schedule is source-supported, not historically proved.

Only a usable original cleanup return positively reporting watcher_stopped=true,
ended main writes and SAME positive cleanup deadline permit ONE detached closed
freeze. Active/unknown watcher/missing return means no live-slot inspection/copy.
Claims precede work, complete is last, interrupted/refused/unavailable is permanent.
SAME admitted member/absence reaches initial FAIL, eligible detailed and fallback;
attach after ORIGINAL detailed redaction/reparse/full-context gates. No private
salvage, late fill or export upgrade. Preparation is not persistence; actual
replace alone supplies the effect and final COMMIT remains terminal.

Ceilings: TWO<=17-total-target slots<=8192formattedB EACH, rest<=16384B and whole
actual addition<=32768B including wrappers/indent/separators;80 stat acquisitions/
327760B;34 pidfd/waitid/single-close opportunities;one target fd;512 aggregate
clock checks;34 actual positive annotations/1156 comparisons;24000 cycles/432000
token steps. All optional work charges ORIGINAL action/scenarios/cleanup ends,
without refill/borrow/reserve/new timer/lock wait/extra join. Refusal is valid;
cooperative accounting is not hard timing/RSS/syscall/serialization/100MiB-fit proof.

All original controller/E07/closure/oracles/Health/wrappers/Popen status, raw W/P/
object/savedTB/creator/selected/H0/saved adapter/raising interrupts/THREE controller
publishers/capture B->[]->B vs failed[]->C/full frozen context/withholding/sticky
failure and terminal assertions remain. Original30/SAME13/ordered56 EACH3.12/3.14/
L1–L7/16sites/fullmaps/genuine20E05–24E07 joins/prior EACH25 gaps are retained.
Candidate NOT RUN; PROOF NOT RUN; sensitivity/cost/serialization/100MiBfit UNPROVED.
Actual failed venue is no capability exemption. Units RETIRED (never import/run/
collect/restore/add); integration INCLUDING callback/lifespan/SessionTracker
SKIPPED24342/211270–271. No behavioral/test-authoring/Product/native closure PASS.
Required clean committed-head local scripts/local_ci.sh all runs through a durable
job, with actual command/script/cwd/runtime versions/full streams/exit/bookends;
normal hooks/nonforce publication and OPEN non-draft PR precede exact-head TWO
lint/static Source Boundary Lint + Web Lint(Node24). Every push renews independent
FULL review/same-H scoped SOURCE QA/CI. Manager alone owns later guarded merge,
exact-main TWOstatic and separate reviewed-main Product admission. No E2E/build/
test/protected proof/dispatch or deployment is allocated to this source chain.
Failed12753/12755/BLOCK22272/12793 REVISE and latest40047851140 FAILED/HealthFAIL11/
EACH56UNKNOWN-null-zeroPASS/skipped0 persist; old12724 custody/effects/retirement
stay separate OPEN/UNKNOWN. Consumed ONE362/12741 is never reused.

### THR-346 S2 native disk sweep

The existing manager-operated `happyranch-mac-native-probe` job accepts
`SUITE=disk-sweep` through the pinned Python allowlist, with no job configuration
change. See [the probe contract](../../ci/jenkins/mac-native-probe/README.md#s2-disk-sweep-suite).
`python3 scripts/mac_native/probe.py --suite disk-sweep --output /absolute/probe.json`
emits skipped JSON on Linux; that is not native proof. Darwin runs real nonmutating
product preview over a bounded private synthetic org, then separate disposable
mutation fixtures for file/symlink/internal-hardlink/socket/FIFO removal without
leaf opens, plus final-stat and hardlink drift retention. Scratch is removed;
fixture writes, SQLite size and report output are capped. No retired Python unit,
integration or E2E execution is added to local/merge CI.

Linux mountinfo/O_PATH behavior stays unchanged. Darwin uses a checked public
XNU xnu-11417.101.15 getmntinfo/statfs ABI and full pre-unlink no-follow signatures,
with only exact own-unlink nlink/ctime allowances. It never opens a leaf and loses
Linux's post-unlink pinned-inode observation. The accepted non-atomic
stat-to-unlink window remains within the existing same-UID threat model; static
CI and a Linux logic demonstration cannot establish native/frozen parity.

## THR-346 S3 frozen cleanup dispatch

The existing native probe now accepts `--suite cleanup-helpers`. It is manual
only, adds no trigger and makes no Jenkins request itself. Default checks are
source/simulated-frozen logic, with a real bounded dry-run worker and an argv-only
root-tail retention check; they are NOT frozen proof. Optional `--frozen-daemon`
executes an already built binary's helpers, but source-parent revision checks do
not prove frozen-parent revision derivation. See the [probe README](../../ci/jenkins/mac-native-probe/README.md#s3-cleanup-helper-probe)
for exact invocation, output bounds and the existing job's bundle-build blocker.
The documented `packaging/build_daemon.sh` requires fresh Darwin arm64/Python3.12.10;
the Linux maker had no PyInstaller installed and used the permitted simulated
substitute. Native Mac/frozen Mac build/run are NOT RUN, not a lint-derived pass.
The job's <=4MiB regular-file limit cannot accommodate a fresh freeze; no limit,
job configuration, toolchain or CI-trigger change follows from this slice.


## S7 filesystem case safety

Focused native/platform regressions, outside the retired Python unit selection:

```sh
python -B -m unittest scripts.mac_native.test_case_safety -v
python -B scripts/mac_native/probe.py --suite case-safety --output /absolute/owned/probe.json
```

The first command runs three focused tests against real store/route/parser code.
Its test-side OS lookup adapter aliases only private fixture paths and preserves
directory-entry spelling; the baseline really overwrites the original bytes.
The native dispatcher skips on Linux. The manager separately runs `case-safety`
on the existing Mac job; the new suite requires case-insensitive APFS scratch,
records expected/actual rows, and starts no HTTP server or git/network operation.
Git and native-writer bookkeeping are isolated only in probe fixtures.
See [the native rows and bounds](../../ci/jenkins/mac-native-probe/README.md#s7-case-safety-suite).
No new CI check, trigger, Jenkins configuration or dependency is introduced.
Frozen Mac-app acceptance and native execution remain separate evidence.
The API declarations are unchanged; check the existing OpenAPI snapshot. The old
web OpenAPI-coverage Vitest file was removed with THR-343 and is not restored.


Focused agent-retirement observation: run
`uv run --frozen --python 3.14 python scripts/test_agent_retirement.py`.
The standalone checks drive the shipping FastAPI app through ASGI on temporary
synthetic orgs and real SQLite/registry/authority stores, without lifespan,
listeners, workers, executors or live roster writes. They cover Founder auth,
archive preservation, busy/member/routing/team-task refusal, worker→manager
removal and published authority/cache coherence, compensation on failure, and
unchanged manager-session termination. Test-side faults isolate native cleanup
and archive failures; they add no production seam. History-boundary cases put
live tasks behind 10,001 completed tasks and running dreams/wakes behind 501
completed rows. Task cases cover both HTTP entry points, including parked
`in_progress`/`blocked_on_job` work. Native lease observers cover success and
compensation, legacy omitted routing pointers/string managers, and an arriving
team change at the lease boundary. This is not pytest, retired
units, general integration or Product E2E. Real daemon/CLI/UI acceptance remains
a separate independent QA gate. Web `openapi-coverage.test.ts` was retired under
THR-343; preserve the OpenAPI snapshot and TS client mirror, with Web static CI.

## I1b daily integrity cases

`WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --daily-integrity`
and the same selection with `3.14` extend the existing disposable shell venue.
The full selection includes these cases. Private synthetic SQLite fixtures
exercise actual RO/query-only zero changes, native corrupt index/NOTADB, missing
and busy roots, deadlines/SQL budgets, independent future 03:00 launch with sweep
stop, two dates/two orgs and repeat receipts, audit route payloads, publication
faults, source/frozen pre-start dispatch, cancellation and unreaped-reader
custody. Clocks, transport faults and observers stay test-side.

The full shell runs on both versions and `scripts/local_ci.sh all` require a
persistent own-task job and authenticated terminal show/output receipts. Intended
sweep-stop coupling, non-ok acceptance and RW-open mutations must each fail,
restore byte-exactly by SHA256, and pass on both runtimes. These are authoring
proof, not a new CI lane or required check. Python/Web units remain retired;
general integration is SKIPPED THR-243 seq42 and Product E2E stays daily only.

## I1a install integrity cases

`WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --install-integrity`
and the same command with 3.14 select the existing venue's four pre-COMMIT
install gates. Genuine corrupt-index results refuse at source, backup,
writer-source and target with original inventory/hash equality, no pre-write
install DML or proved rollback, and no COMMIT. Cases also observe uncertain
rollback/equality, malformed/interrupted results, busy/I/O, cumulative budget and
deadline exhaustion, sanitized output/audit, and clean install/reopen. The
read-only helper makes zero changes. No success validator stub or production
test seam is added. Gate-removal proof requires exit1, byte-exact restoration
and exit0 on both runtimes in scratch.

Use the [goal-end pass](#goal-end-workflow-schema-pass) and run `scripts/local_ci.sh all`
separately as a persistent job at the final clean head. Authenticate terminal `jobs show`/`jobs output`
before claiming a pass. This adds no CI lane, required check or Product E2E run.
I2 removes inline physical checks; full FKs and parts 2–7 remain on complete
reads. The daily report is I1b. See the
[I1a contract](../specs/2026-11-14-automatic-workflow-setup.md).


Focused update-readiness checks: run
`python -B scripts/check_update_busy.py`. This uses the existing standalone
ASGI/synthetic-org pattern and real SQLite, host admission/retry and logical
lifetime trackers without lifespan, listeners, providers or native processes.
`python -B scripts/check_update_busy.py --legacy-signal` is the intentional
RED comparison with the reviewed active/queue-only signal: retained/registered
jobs and 429 backoff report idle and fail their busy assertions. Normal
verification uses the new field. Run the OpenAPI operator with `--write` then
`--check`; maintain the TS mirror and use Web lint/typecheck via local CI.
Swift gate/decoder checks remain manager-owned on macOS:
`swift test --package-path app/mac --filter 'UpdateGateTests|UpdateConfigurationTests'`.
Retired Python/Web unit lanes are not restored by these focused checks.


## Focused founder initial-name coverage

`uv run --frozen --python 3.14 python scripts/test_founder_agent_name.py` reuses
the existing standalone ASGI/synthetic-org retirement fixture, with real SQLite,
naming and authority stores, without daemon lifespan, listeners or providers.
It observes initial chosen-name enrollment, case-insensitive current/former
conflicts, reserved/invalid names, generated-ID suffixes and terminated-ID
retention, legacy calls, and file/claim failure compensation for workers and
managers. Independent SQLite reads during insertion prove that neither the
owner nor claim is committed separately. The OpenAPI snapshot and TS mirror
remain maintained; the retired Web OpenAPI-coverage Vitest is not restored.
General integration stays SKIPPED24342; retired Python/Web unit lanes and
Product E2E are not invoked. Dialog screenshots remain independent scoped QA.

## Focused memory CLI payload checks

Run `uv run --frozen python -B -m unittest scripts.test_memory_payload -v`.
This script exercises the production memory/learning add/update parsers and
handlers with captured requests and authenticated TestClient writes. It also
checks KB add/update Markdown headers, BOMs, indented dates, nested comments,
lossy timestamps, exact JSON values, unchanged refusal snapshots and quoted
round trips in temporary orgs. Run `MemoryPayloadTests`, `MemoryGetTests.test_yaml_date_cli_roundtrip`
and `KBPayloadTests.test_yaml_date_cli` individually with the same runner.
The script uses synthetic data and it makes no live memory writes. It covers
rejection of comment-truncated unquoted YAML strings (including intentional
trailing comments), intact quoted/multiline YAML, comment-free plain strings
ending in U+00A0/U+3000, and JSON payload files.
The same command includes `scripts.test_dream_scheduling.DreamSchedulingTests`.
For scheduling alone use `uv run --frozen python -B -m unittest scripts.test_memory_payload.DreamSchedulingTests -v`.
These cases use private file-backed SQLite orgs, production ASGI settings,
owner writes, a real two-org scheduler loop and queues without workers or
daemon lifespan. Run long replays through jobs.
For restart settlement, preservation and rollback alone run
`uv run --frozen python -B -m unittest scripts.test_memory_payload.DreamSchedulingTests -v -k test_restart_`.
This focused script adds no required CI check or retired-suite execution.

## Linux bundled Python stack checks

Linux payload/.deb build hosts need binutils (`readelf`), in addition to the
[Linux release handbook](linux-release-handbook.md) prerequisites.
The packaging helper uses Python stdlib only; it adds no runtime dependency.

```sh
/usr/bin/python3 -B packaging/linux/test_build_deb.py -v
/usr/bin/python3 -B -I packaging/linux/python-elf-stack.py /absolute/payload/python --mdwe
```

These focused native packaging checks are outside the retired Python unit
selection. The .deb cases inspect safe ELF64 fixtures for both architectures
and reject missing/executable stack headers in executables, shared libraries
and ELF files with other names. Repair cases verify existing LOAD permissions
and payload bytes, executable-stack flag clearing and byte-idempotence.
`build-payload.sh` repairs every bundled ELF and runs the real pinned interpreter
under MDWE before publishing its tarball. `build-deb.sh` checks all headers
without executing foreign payloads; `smoke-installed-deb.sh` repeats header and
MDWE checks on the installed interpreter in its disposable venue.
A usable systemd user manager selects `MemoryDenyWriteExecute=yes`; otherwise
a separate helper sets and confirms kernel `PR_SET_MDWE` before exec.
Only unavailable user-manager and unsupported kernel MDWE together produce an
explicit skip reason. Thread/loader failures remain failures. None of these
checks change systemd hardening, required CI selection or workflow triggers.

## Fixed remote-access helper

F3 extends the same standalone temporary-root/native-fake venue:
`PYTHONPATH=$PWD uv run --frozen --python /usr/bin/python3 pytest scripts/test_home_firewall.py -q --tb=short`.
It uses the installed UFW CLI parser (including persisted hex comments) and
matcher with fake OS/CLI effects; no host rule,
system bus or service is changed. Cases cover tagged add/adoption, untagged,
deny/log collisions, exact cleanup, add-before-commit interruption, failed-Enable
rollback, absent/inactive UFW, rejected subnets, kernel prefix retention, old
journals, Status projection, unchanged repeated Enable, retained cleanup after
UFW becomes inactive, admission-refusal preservation, the real CLI startup
identity, exact-file sandbox shape, missing/read-only lock skips before either
rule, and uncertain cleanup with retained ownership. Keep the F2 checks below. Neither suite is added to CI; required checks stay lint/static only.

The existing `test_worker_cli_identity` also fresh-loads the real distro
message formatter and checks the worker's JSON output, lifecycle READY and both
recorded rules. This covers UFW's import-time stdout binding and binary writes;
the CLI effect remains synthetic and no host rule is touched.
`test_unowned_rules_survive_turn_off` retains simultaneous identical untagged
TCP and foreign-comment UDP rules through public Turn off.
`test_surviving_delete` covers successful CLI exits with a surviving exact rule,
including foreign/action/log collisions: no removed/succeeded journal or audit,
and Status retains cleanup intent.
The `native_add` row of `test_failed_enable_rolls_back` likewise refuses READY
when add exits zero without a persisted rule; the existing `journal_commit`
row retains the later lost-commit rollback check.

TASK-19599 adds `test_interrupted_no_effect_cleanup` for pending and all three
no-effect skip states: crash immediately after the first cleanup journal write,
fresh-owner cleanup twice, then Enable with UFW still absent. Pre-fix this
boundary published `remove_intent`; fixed no-effect cleanup commits `removed`
directly. `test_worker_posix_readback_lock` uses real distro lockf acquisition
and release on a private file and an independent subprocess probe during fresh
rule matching. `test_worker_lifetime` drives real helper/backend/supervisor/
worker/descendant processes with a private blocking lock and harmless effect
file: after helper/native timeout or a successful reply and custody release,
unlocking cannot produce a late effect. `test_worker_deadline_after_lock`
advances the native fixture clock across lock acquisition and requires refusal
before any rule command. All spawned processes are reaped. These tests grant
no live UFW effects.

TASK-19580 extends this venue with a legacy READY refresh (the receipt has no
firewall member), identical untagged TCP/UDP/both plus the retained foreign-rule
case, crashes after either add and before READY followed by Enable/Turn off,
and fresh-backend live Status after rule deletion/replacement, inactivity or
unavailable UFW. The fixture compares all preserved rule fields and unchanged
journal/audit bytes; real host rules-file and packet acceptance remain the
founder's manual check (THR-327 seq749), not a VM or local-fixture pass. The F2
table covers exact destination-IP formatting including unrelated management
rules, a different address and an unresolved home-port interface. Missing
public ports in JOB-9838 remain unresolved until raw transport evidence exists;
the local READY refresh rejects the proposed txn-to-READY field-loss cause.
Authoring fail/pass and byte-exact mutation restoration use this same venue.

The existing F2 subprocess table and F3 native fixture assert the fixed
`PATH=/usr/sbin:/usr/bin:/sbin:/bin` used by UFW and its sysctl child.
`/usr/bin/python3 -B packaging/linux/test_build_deb.py -v` also checks the
data-only `/usr/lib/tmpfiles.d/happyranch-ufw-lock.conf`, its root:root 0644
archive metadata and md5sums entry. The existing installed-contract check
retains main's exact `control`, `md5sums` and configure-only `postinst`
contract in DEBIAN. `test_status_journal_without_ufw` additionally verifies
backend per-port facts in both firewall and setup-status replies without a live
UFW worker or journal/audit mutation. The mounted Status table additionally
requires those facts when slow policy observation leaves no advice budget;
the installed lane must still prove the full unchanged Status watchdog.

F2 firewall fixtures and the real helper admission/status mount extend the
existing standalone script selection:
`PYTHONPATH=$PWD uv run --frozen --no-sync pytest scripts/test_home_activation_backend.py scripts/test_helper_mount.py -k thr327_firewall -q --tb=short`.
They cover UFW active-deny/reject, both/single/LAN/range/v6 rules, inactivity,
ambiguous profiles/rate limits and malformed output; stock UFW IPv4 before/after
rules, LAN/multiport/broad/custom-chain allows and unreadable/oversized files;
Enable admission and READY completion regardless of firewall evidence,
post-settlement advice/error/absence, and READY plus separate Status advice.
The existing Status table uses the real 1.9-second watchdog and fixed child
transport with synthetic slow/error results: advice timeout retains V2
READY/available/current-policy observations without `expired`, and insufficient
advice time skips the child within the original two-second response budget.
The stock-files/live-INPUT-allow counterexample shares the reviewer’s UFW
formatter output; it cannot prove live packet acceptance. Stock templates in
`scripts/fixtures/ufw/` come from the UFW
package's `usr/share/ufw/iptables` defaults; supplemental files are redirected to
temporary copies while the production inspector and public Enable run. Command
output is synthetic; no host firewall, system bus or services are touched.
The existing Linux `test_connection.py`, `test_connection_cli.py`,
`test_app_events.py` and Node `connection-dialog.test.mjs` selections cover the
closed native projection/relay, CLI LAN-only action and bilingual host copy.
These are local owner checks, with no new required CI or daily E2E trigger.


I3a supervisor B10 wiring uses the retained standalone venue:
`PYTHONPATH=$PWD uv run --frozen pytest scripts/test_invite_control.py -v --tb=short`.
Its supervisor cases use a real private control listener, the serving pinned
pairing manager, anchored files and stream registry. Only root-peer credentials
and the protected release record are simulated, as in the bound helper venue.
They cover digest reservation, all three ceremony phases, absent-owner refusal,
transaction deadline forwarding, removed-owner stream closure (including failure),
and denied admission after runtime rotation and connector restart. No host
systemd, system bus or installed polkit acceptance is exercised.

I3a lifecycle mounting uses the retained standalone venue:
`PYTHONPATH=$PWD uv run --frozen --no-sync pytest scripts/test_helper_mount.py -v --tb=short`.
I3b's retained focused selection is
`PYTHONPATH=$PWD uv run --frozen --no-sync pytest scripts/test_helper_mount.py scripts/test_invite_recovery.py scripts/test_invite_control.py scripts/test_home_audit.py -q --tb=short`.
Run the full selection through a durable job. Its mounted cases use real
temporary issuer/trust/audit files, the existing B11 backend, InviteControl and
HeadscaleRecoveryMinter, with only native transport/admin seams simulated. They
cover both invite actions, absent state, capture/admission and live-caller
drift, busy/contended locks, exact cleanup-proof result axes, IPC loss and late
replies, public helper admission, existing StatusV2 fields/staleness and the
fixed child ready/commit callback. This is separate from installed polkit/live
acceptance and does not restore the retired Python or skipped integration suites.
Test-side Gio/child transport seams run the shipping public mount, native-auth
callback, B9 capture/slot/deadlines and real B16 file writer when no compatible
Gio+pytest interpreter exists. Protected-store/backend cases use temporary roots;
fixed service calls are simulated. They cover R1–R4+R7 order, failed revoke still
stopping, no B6 without stop proof, retained un-revoked trust state, closed results,
G/O/UID/owner changes before effects, fresh per-action auth and B17 store expectations.
This does not prove installed system bus/polkit, dialogs or real service effects.
`/usr/bin/python3 -I` can separately import the fixed helper with real Gio without
bus registration. The original Gio helper/lifecycle venue remains applicable where
its existing interpreter is available; no dependencies need be installed.
B6 operation-CAS coverage lives next to existing custody tests in
`scripts/test_headscale_custody.py`. Payload additions also require
`/usr/bin/python3 -B packaging/linux/test_build_deb.py -v`.
I5a exposes all seven existing lifecycle/invite methods through public helper
dispatch and introspection, preserving the fixed admission/auth/slot/audit gates.
The managed-admission reconcile fixture now supplies temporary custodied home
configs and its private control listener so the real foreground admission executes
before the unchanged incomplete-cleanup assertions. At the I5a milestone,
Linux CLI/bridge wiring was still I5b/I5c work and RefreshHomeAddress had no helper
method. B13 now supplies that method; PR3 supplies its Linux Main and
controlling-terminal CLI consumers. Installed prompts, real network and Mac
qualification remain NOT RUN; source verification does not establish them.

The slice 3b-1 token-reader sub-part uses the existing standalone venue:
`uv run --frozen pytest scripts/test_installer_token_custody.py -v --tb=short`.
THR-327 closure/returned-worker regressions use the same retained venue:
`PYTHONPATH=$PWD uv run --frozen --no-sync pytest scripts/test_installer_token_custody.py scripts/test_helper_mount.py -k thr327 -q --tb=short`.
The focused post-closure read selection is
`PYTHONPATH=$PWD uv run --frozen --no-sync pytest scripts/test_helper_mount.py -k thr327_closed_host_status -q --tb=short`.
It uses the real temporary-root Enable capture and retained staging/release record,
with absent connector IPC and only child/Gio transport isolated. Clean/staged
states report Off in Status/StatusV2; partial, pending, unsafe, unknown, failed,
changed-source and transaction-bearing inventories refuse without effects.
Private-bus owner/unknown-proof checks use
`uv run --frozen --python /usr/bin/python3 pytest scripts/test_remote_access_helper.py -k 'retained_manual_record or status_v2_stopped_connector' -v --tb=short`.
The native CLI, Main bridge/relay and Connection model selections documented
above cover the closed-code projection and plain EN/zh-CN message selection.
These fixtures do not establish installed status latency, systemd/polkit behavior,
viewport layout or cross-device acceptance.
The full owner selection also includes `scripts/test_home_activation_backend.py`;
the private-Gio selection below includes `scripts/test_helper_lifecycle.py`.
Run full modules through durable jobs. These temporary-root/private-bus tests
do not exercise installed system units or establish the host's actual busy cause.
It drives real temp-root provisioning, install admission and drift with a fake
service manager, real FDs, source swaps and metadata changes. Foreign ownership
is simulated at the OS stat boundary without chown or sudo. Refusal must leave
the managed file inventory unchanged and make zero service calls. It also checks
the exact 64 KiB read bound, same-FD copying and rotation refusal. Enable/repair/
ReplaceFailed helper integration, installed root startup, native polkit dialogs
and packaged runtime acceptance remain NOT RUN; this adds no required CI check.

`uv run --frozen --python /usr/bin/python3 pytest scripts/test_remote_access_helper.py -v --tb=short`
uses the existing standalone script venue with a disposable private dbus-daemon,
a fake polkit Authority, and temporary Unix sockets. System Python needs the
already-required python3-gi/Gio; tests load its fixed distribution library path.
No host bus, installed polkit definition, service, or live Headscale is touched.
`test_status_v2_optional_reader_preserves_legacy_fallback` covers slow invite
and policy children that consume their remaining observation budget. F3 keeps
main's invite/policy budgets: shortening them can deliver a detailed V2
`runtime_unavailable` frame where main's unchanged watchdog expires and the
native caller retains v1 `failed`. The test uses bounded disposable children
and the real private-bus watchdog; it does not assert that the runtime is ready
or repair the known post-upgrade refusal.
The existing `test_no_secret_in_logs_or_replies` also preserves the refusal
category when the internal setup snapshot carries optional firewall ports.
Native authentication dialogs are NOT RUN. Slice 2b-2 below covers the real
operation binding using the retained temporary-socket venue.
The source policy/bus definitions are not installed or wired into the package.


THR-327 slice 2b-2 helper binding standalone verification (no system-bus/polkit
install, live Headscale or Product E2E):

```bash
PYTHONPATH=$PWD uv run --frozen pytest scripts/test_pinned_pairing.py scripts/test_identity_ingress.py scripts/test_managed_admission.py scripts/test_remote_access_helper.py -v --tb=short
```

Use the existing system-Python Gio venue (`uv run --frozen --python
/usr/bin/python3 pytest ...`) to prepare a compatible task-local environment
when the default interpreter cannot load system `gi`. Bound tests use real
private Unix sockets/store/manager/registry and the retained private Gio bus;
only root-peer and protected-release-record observations are simulated. They
cover immutable approval/rejection, anchored CAS at actual mutation admission,
read-only status/cursor, targeted revoke/incomplete cleanup, legacy projection,
Unicode/frame bounds, private socket custody, and kernel wrong-UID refusal.
The expired-grant regression opens A/B HTTP, SSE and attributed WS streams before
A's valid persisted credential deadline, crosses it with the real clock, then
revokes A through private Gio or directly through the control listener. It checks
fresh helper authorization, continued selection of expired grants, durable deny
before A's closures and continued B delivery. No production clock seam is added.
Installed package activation and native password dialogs remain NOT RUN.
Required hosted checks remain Source Boundary Lint and Web Lint (Node 24).


THR-327 I4b-1 retained policy-renewal checks (temporary roots, no host services):
`PYTHONPATH=$PWD uv run --frozen pytest scripts/test_policy_renew_units.py scripts/test_installer_token_custody.py scripts/test_policy_pickup.py -v --tb=short`.
These cover protected journal publication/recovery, per-reader refusal, fixed
entry/renderer bytes, and connector pickup/refusal plus unchanged expiry teardown.
The neighboring custody, home activation and audit script selections remain
part of the assigned focused job. Packaging uses
`/usr/bin/python3 -B packaging/linux/test_build_deb.py -v` for both architectures.
No retired Python suite, Product E2E, general integration or live service is run.


## Focused skill-use observation checks

```sh
uv run --frozen python -B -m unittest scripts.test_skill_usage -v
```

These standalone checks use synthetic Claude JSONL and Codex JSON events,
private temporary files and real SQLite. They exercise invocation attribution,
honest file-open signals, unsafe/malformed/missing/oversized input refusal,
reparse idempotency, fail-safe observation and additive legacy upgrades without
providers, daemon lifespan or live data. This venue is outside retired Python
units, general integration and Product E2E and adds no required CI check.
Codex cases include relative workspace reads, explicit cwd/workdir refusal,
named multi-file reads with per-command slug deduplication, numeric sed ranges,
head/tail/nl variants, and search/listing/shell-mention exclusions. Relative
reads without cwd metadata use the documented workspace/existing-file inference.

## Focused execution-track recall checks

```sh
uv run --frozen python -B -m unittest scripts.test_recall_tracks -v
```

These standalone backend unit checks use temporary SQLite databases and the
production recall payload boundary. They cover fan-out carriers with their own
session/result, existing no-result carriers, proven delegate-then chains,
ordinary subtasks, mismatched legs, launch provenance and the 64-row bound.
This uses the existing standalone unittest venue outside the retired Python
suite, general integration and Product E2E, and adds no required CI check.

## Explicit profile-remove rebind recovery

`uv run --frozen pytest scripts/test_profile_rebind.py -q --tb=short` uses the
retained standalone synthetic-org venue and real SQLite, adapter/profile binding,
canonical consumer writer and publication. No daemon lifespan, provider, listener
or live state runs. It covers ordinary and claimed reconnect, consumer moves and
partial closure, owner/refusal boundaries, invalid rebinds, terminal projection
losers, warning diagnostics and retained independent native startup holds. Fresh
org/coordinator startup cases cover the forward remove's unknown native writer,
explicit rebind through publication, unchanged native uncertainty, and unrelated,
scoped, mismatched-journal, mixed-profile and partially-forward refusal evidence.
A second startup after finalization covers both remove publishers: the org loads,
the coordinator synchronizes without adoption, the published operation and journal
remain unchanged, and native history stays UNKNOWN, including after a later ordinary
publication. Finalized refusal cases cover invocation/state/kind mismatch, an active
ordinary journal, a missing or duplicate matching installed coordinator journal,
multiple removes (same or different invocation), live/scoped and unrelated writers,
a second UNKNOWN after failed operation insertion, another settled remove attempt,
and tied, non-bracketing or timezone-naive writer timestamps. The insertion fault
is test-side; the real coordinator reserves the second writer before the fault,
and restart retains both UNKNOWN records and the startup hold.
This is outside retired Python units, skipped general integration, Product E2E
and required CI. The [bounded TLA+ companion](../specs/formal/profile-rebind/README.md)
is review evidence only.

Goal B focused additions use `WORKFLOW_SCHEMA_PYTHON=3.14 bash
scripts/test-workflow-schema-load.sh --startup-isolation` (or
`--startup-isolation=database`, `=history`, `=runtime_swap`). They exercise real
failed loads, healthy routes/custom-profile admission, both runtime endpoints
against same/different roots and an absent registration target, registry/original
attachment preservation, and shutdown with a retained missing-org map.
`uv run --frozen pytest scripts/test_profile_rebind.py -q --tb=short -k unloaded`
selects wildcard register/rebind/remove (ordinary/Direct Connect, known/future/empty
names), consumer/dynamic refusal after private directory removal, held pending
groups versus malformed-members global holds, both real flock contention orders,
discovery/effective-input movement, and repair/retry versus fresh construction.
Use focused `-k` selections for these contracts; this does not run a workflow,
listener, provider, retired unit or general integration suite. The manager owns the
[goal-end pass](#goal-end-workflow-schema-pass) on merged main.

## History

Citations removed from the body, with the section they supported:

- `THR-357 Fix 1` — Focused thread startup release (original line 3).
- `THR-357` — Focused daemon lifetime lock (original line 16).
- `THR-366 PR-B/C` — Focused memory compaction and writer salience (original line 60).
- `THR-366 PR-A` — Focused workspace memory bootstrap coverage (original line 104).
- `THR-366 item 2` — Focused memory digest ranking and audit shape (original line 127).
- `THR-359` — Focused root Pause/Resume coverage (original line 206).
- `THR-360 C1+C2` — Connector platform lifecycle focused coverage (original line 226).
- `THR-346 P2` — Frozen repository child launch regressions (original line 274).
- `THR-291 seq69` — Frozen repository child launch regressions (original line 400).
- `THR308seq353/354` — Frozen repository child launch regressions (original line 513).
- `THR308seq348/353/354` — A0b-2 requirement-to-case map (v3 section 4 and F1) (original line 805).
- `THR-336 msg194` — A0b-2 requirement-to-case map (v3 section 4 and F1) (original line 807).
- `THR-308 seq403` — A0b-2 requirement-to-case map (v3 section 4 and F1) (original line 856).
- `THR308seq384 T-0` — A0b-2 requirement-to-case map (v3 section 4 and F1) (original line 867).
- `TASK-15886` — A0b-2 requirement-to-case map (v3 section 4 and F1) (original line 920).
- `THR307seq117` — Focused disposable session lifecycle verification (original line 928).
- `ROOT12610 / TASK12643` — Historical E2E recovery diagnostics (original line 1294).
- `ROOT13112 / THR291seq495` — Historical E05/E07 publication and retained failure isolation (original line 1339).
- `TASK12778 / ROOT12738` — E07 terminal scope and precedence (original line 1380).
- `TASK12758 / ROOT12738` — First-recorder/native-log source (original line 1472).
- `THR-294` — System Assistant retirement artifact verification (original line 2068).
- `THR291seq301(b)/303` — E04 daily source prefix (original line 2443).
- `TASK-10804` — E07 R hold restoration (original line 2585).
- `THR304 seq36` — Ordinary attachment focused QA (original line 2621).
- `ROOT12299` — Start-reader source composition and blocked support (original line 3014).
- `TASK12632` — Founder coding settings page (original line 3161).
- `TASK12642` — Founder coding settings page (original line 3168).
- `TASK12615` — Settings-pinned engine composition evidence (original line 3188).
- `THR-346` — S7 filesystem case safety (original line 3376).
- `TASK-15793 / THR-296` — S7 filesystem case safety (original line 3399).
- `TASK-16297 / THR-346` — I1a install integrity cases (original line 3457).
- `THR-368` — Focused founder initial-name coverage (original line 3471).
- `THR-327 slice 3a` — Fixed remote-access helper (original line 3521).
- `THR-203 step 1A` — Focused skill-use observation checks (original line 3566).

### S6a focused continuation cases

Use `WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --s6a=all`
and the same command with `3.14`, or `--s6a=CASE`. Cases are
`control_result_binding`, `workflow_wait`, `done_outstanding_refused`,
`fanout_not_joined`, `chain_preserved`, `manager_event_race`,
`control_live_chain_child`, `wait_live_fanout_child`,
`sibling_finishes_run_B_live`, `pause_live_initiator`, `read_waiting_children`,
`initiator_event_run_B_live`, `ordinary_done_lag`, `modern_missing_no_fallback`,
`final_done_after_drain`, `blocked_job_wait_passthrough`,
`settled_history_not_veto`, `event_session_dispatch_refused`,
`legacy_summary_workflow_not_terminal`, `resume_publishes_ready_initiator`,
`resume_queue_refused_retains_release`, `manager_work_not_terminal`, and
`fanout_metadata_refused` (23 cases total). The fanout cases use the real native
serializer, retain the unfinished-sibling barrier, publish one parent wake,
and refuse malformed/oversize metadata without an empty join fallback.
The control binding case also verifies the saved report and delegated
preview before publication. It checks roster order, contention, changed
manager and team, mismatched session and result, handled notices, cursor
retention and reconsideration after restoration.
The manager case covers structured and legacy-summary
delegate/fanout/parallel callbacks behind two-manager fanout and manager then-leg
barriers, followed by genuine final done and once-only continuation publication.
The correction cases observe native blocked/job and ordinary passthrough without
event acknowledgement, readiness/final done with 262 retained settled
children/carriers, pre-COMMIT dispatch refusal preserving an unfinished join,
legacy-summary workflow callbacks retaining their parent barrier, and Resume
republishing one ready wait-set initiator after a consumed paused wake.
The queue-refusal case drains every member, retains a pending initiator event,
and observes real closed queue admission retaining release intent, reopened
admission publishing exactly once and acknowledging release, and coalesced
pending delivery acknowledging a later Resume without a duplicate.
These private direct boundaries forbid provider
launch and observe actual native results, persisted dependencies, receipts and
queue IDs. They do not establish live provider or deployment acceptance. Run
required long selections through durable jobs and inspect their actual receipts.

## Start2 public admission and continuation cases

THR-336 explicit-launch-role regressions extend the existing owners:
`--assignments=required_roles` requires complete run-origin assignments, refuses
empty/partial fresh lists even with saved bindings, keeps duplicate/unknown-key
priority, and preserves historical empty-array syntax parsing. `--start2=discovery`
asserts `explicit-required`, required roles with independently expected eligible
principal sets, and settings pins without embedded defaults. `--start2=compose`
requires a full role list and preserves it byte-for-byte through composition.
`--start2=admission` sends omitted, empty and partial role arrays at members 1, 2
and 8 through the real callback; every refusal must be HTTP409
`sequential_assignment_role_required` with unchanged database, live-owner and
queue inventories. Member 8 tests validation order, not eight-run capacity.
Setup Save still accepts bindings until PR B; these cases concern fresh launch
inputs. They use the same private venue and add no CI trigger or execution lane.

`--start2=populated_long_batch` adds 18817 ordinary tasks and 33940 results,
composes an org workflow and Coding with a 4096-byte request and requires the
real callback's two runs, memberships and receipt. Its actual saved native
decision must also parse after 16384 traversal units on the original Coding
ledger without changing native rows. Malformed stored decisions still refuse.
The fresh public fixture's admission alone also succeeds with the former cap;
the copied pilot DB owns the historical whole-callback fail/pass proof. The
shared-ledger assertions own the new supported traversal range and isolate
retained reader work from native-history row count.
The retained Coding traversal cap is 32768; `--bounded-acquisition` covers exact
work exhaustion and withholding at cap+1, with row/byte/value bounds unchanged.

The existing private ASGI/SQLite schema-load venue supports
`WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --start2=all`
and the same command with `3.14`. Individual selectors are `staged_unavailable`
(B01/B04/B30/C1), `discovery` (B01), `audience` (B02), `pins_settings` (B03),
`compose` (B04), `batch` (B05/B26), `member8` (B06), `overrides` (B07),
`advisory` (B25), `bounds` (B26), `read_only` (B27), `catalog` (B28),
`legacy_bytes` (B29), `prompt` (B30), `no_ui` (B31), `admission`,
`rollback`, `replay`, `capacity`, `native_bounds`, `crash_reopen`, `pause_cancel`,
`related_sources`, `settings_race`, `accounting`, `recovery_retry`, `recovery_rebrief`, `recovery_reassign`,
`recovery_cancel_pristine`, `recovery_cancel_held`, `recovery_cancel_launched`,
`recovery_retry_chain`, `recovery_reassign_fanout`, `recovery_input_retired`
(B08–B28/C2–C5). Recovery selectors execute both member return orders; the
chain/fanout variants retain ordinary join bytes until genuine ordinary closure.
`recovery_input_retired` uses real Coding v3 with developer revisions lowered to
1: the second REQUEST_CHANGES holds, reviewer retry refuses `control_input_retired`
with zero committed writes, cancel succeeds, and genuine source done releases
the parent. The historical `exhaustion` case checks retry/rebrief/reassign separately at this boundary.
`accounting` builds a real native v2 continuation envelope and observes one
spend/claim/applied receipt; route/consumer replay must preserve it.
`all` excludes only `legacy_bytes`, which needs an explicit task-owned absolute
`WORKFLOW_START2_GOLDEN_OUTPUT`; run it on pinned base and branch and `cmp`
the raw context/composer/decision streams. No reserialization supplies the oracle.

Every source is isolated, synthetic and provider-free; real registry, authority,
settings readers, ASGI routes, CLI and native callback admission/refusal are exercised.
`audience` keeps the native SID equal to the active foreign-org SID and also
changes that org context after preparation. It checks the latter equality under
the binding lease, explicit callback codes for every denied audience, unchanged
all-table/live-attempt/queue inventories and no traced write or publication lease.
Native membership cardinality is asserted before indexing, so an omitted callback
bridge produces the attributable B08 assertion rather than a fixture IndexError.
Read/composer/callback refusal compare exact all-table inventories and queue
counts; read requests also reject traced DML/DDL/COMMIT. Eight-member composition
uses explicit partitions, including 131072 request bytes; exact262144/+1 CLI
response bytes,32/33 notification IDs and deadline/row/work/byte/SQL exhaustion uses test-side bounded controls on existing ledgers. Catalog reuse is
private reviewed-resource isolation. This does not prove AC1.
The 1–8 bound applies to batch size. On both classic and eligible layouts,
`capacity` admits atomic batches of four and eight. `admission` checks genuine
pre-result call-budget exhaustion with zero writes. `related_sources` admits
both independent callbacks. Public recovery cases drive genuine result/receipt/native writers and
synthetic positive native closure through source done; they prove no provider
containment, live deployment or genuine pilot.
Retired Python units and Web Vitest NOT RUN; general integration SKIPPED under
THR-243 seq42; Product E2E NOT RUN. Required local CI remains
`bash scripts/local_ci.sh all`, OpenAPI `--check` and normal hooks, through durable
jobs for long commands. No new CI/E2E trigger or gate is added.

## Ordinary pause-history regression

Run `WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --start2=ordinary_pause_history`
and the same selector with `3.14`. The existing isolated ASGI venue retains 512
valid ordinary native journals totaling more than 16 MiB, then observes a genuine
initiator retry callback committing its result, control, replacement visit and
consumption receipt exactly once while preserving its sibling and wider source.
The complete reader still refuses malformed/duplicate journals, wrong native
storage, per-value overflow and an orphan Coding owner. Ordinary history streams
within unchanged per-value gates; Coding/source candidates retain the original
cumulative allowance, SQL/deadline guards and semantic checks. The selector is
included in the Start@2 aggregate; it adds no CI/E2E trigger or live run.

## MAC-1 app-scheme focused checks

`python3 -B -m unittest scripts.mac_native.test_app_scheme -v` exercises the
native-suite evidence verdict, missing/buffered/duplicate receipts, bounded
abort and post-stop writes, partial JSONL retention, root/body/download evidence
requirements, private fixture authentication/JSON bytes, and failed-command
compiler-error/context retention outside head/tail with a 64 KiB JSON bound
and explicit truncation. It also checks command-report retention of all 12
individual XCTest outcomes outside head/tail, closed loader fact projection
(including all 15 page facts and exclusion of context/arbitrary values), and
explicit truncation at the 64 KiB loader diagnostic bound. This standalone
venue also executes the shipped page facade with the existing shared owner
registry/save-receipt gate under Node 24: pending summary delivery, waiting for
native receipt and refusal of an invalid receipt. The same probe exercises
bootstrap diagnostics for missing injection, origin/top-frame refusal, throwing
handler lookup, missing randomness and context-definition failure without
recording the context token. It cannot exercise Swift overload selection or
native result bridging. The focused native route suite separately checks closed
result classes/redaction (including Boolean versus numeric NSNumber and Void),
and the loader table requires string context and Boolean bind results from the
value-returning `contentWorld:` async API. Failure traces retain the result
class for context, bind and diagnostics alongside the 15 closed page facts.
Successful loader rows and ready checkpoints now emit those same closed facts
and callback/health counts, collected separately from compiler output.
The same portable page probe executes the commissioned qualifier with simulated
missing EOF, malformed frame, failed completion emission, stalled abort and
download fetch/save failures. It requires all later steps and closed failure
facts; this checks qualifier control flow, not WebKit stream closure. The
assessor additionally refuses missing/duplicate/failed step results or absent
normal EOF. Native diagnostic tests check framing/lifecycle fields and value
exclusion; their execution remains Mac-only.
Portable execution does not establish native owner retention or admission.
No retired Python units run. No shared web source changed in MAC-1;
Web static analysis remains part of `scripts/local_ci.sh all`.

`python3 -B scripts/mac_native/probe.py --suite app-scheme --output /absolute/probe.json`
is dispatcher-registered for the existing Jenkins `SUITE` string. It is skipped
on Linux. On Mac it compiles the product and runs the full unfiltered app/mac
package: all XCTest classes and Swift Testing functions in both test targets,
including the MAC-1 parser/route/load and MAC-2a ownership/HomeInviteModel cases.
Release testable imports and both libraries are explicitly enabled. Every
XCTest start/outcome and Swift Testing version-0 JSON invocation is retained,
without the former 16 KiB named-result truncation. Ordinary functions use ordered
function start/end events; parameterized functions additionally retain case
ordinals. `native_tests.event_archive` in the collected JSON carries exact raw
ABI bytes as gzip+base64 with raw/gzip sizes and hashes (16 MiB input, 4 MiB gzip).
Missing/overflow archives refuse PASS and partial streams are preserved on
failure/timeout before scratch cleanup. The source census must match;
missing, skipped, failed or incomplete evidence fails closed. Hard output/event
caps are 16 MiB each, and the compile/test step has 1,200s within the 2,100s suite
deadline with elapsed times recorded. These bounds are not measured full-suite
timing evidence on Linux. The portable command above also checks full-workload
invocation, multiline source census, per-case negative evidence and retention
beyond 16 KiB, plus scratch-Keychain cleanup/preference bookends. The full run
reuses the supervisor fixture for existing enrollment tests; its 30s cleanup
grace and preference checks are unchanged. Portable execution does not invoke
Security.framework or establish native PASS. The suite
then qualifies the production loader, body adapter and SPA against a private
synthetic daemon with fsynced per-event receipts. See the [Mac contract](../../app/mac/README.md#mac-1--mac-2a-main-app-scheme-transport-and-ownership).
The deep reload targets stable `/onboarding` for the empty-org fixture:
desktop `/settings` intentionally opens a dialog then returns Main to `/`.
Native qualification additionally requires the reload navigation and scheme
handler to use the deep path, preventing a reload of `/` plus redirect from
passing. Failure-only closed diagnostics retain requested/served paths,
navigation decision/path and final pathname, including navigation/admission
failure and reload timeout.
Normal stream, abort and download have independent 9s/4s/5s page deadlines and
emit individual PASS/FAIL results. Each now owns a fresh product process and
JSONL file, so a stream process watchdog or command/evidence failure cannot
prevent later native invocations. All three zero exits and separate `done`
receipts are required. The portable venue checks this collector boundary too. The download step
awaits native saving. Overall PASS still requires every prior timing, abort,
saved-byte and navigation assertion, all three step results and actual normal
reader EOF. Failure-only diagnostics compare page/native byte and frame counts,
last page stage, closed framing-header names/presence/expected length and
didFinish main-thread/MainActor/cancellation/stopped facts. Build 62 established
incremental receipts but failed EOF; the cause remains unproven. See the Mac
contract above for diagnostic bounds and the watchdog limit. Native background
liveness requests/pending records survive a stalled MainActor; the main-side
evaluation returns only closed qualifier state/counts independently of page
messages. Dedicated native termination/navigation and per-callback API lifecycle
records provide attribution before failure. Builds 62/63 do not prove the EOF
cause; no speculative framing fix or streaming fallback is introduced.
Only the QA leg may execute it after exact-head independent review APPROVE,
within the PR's founder-approved combined unsigned build allowance (current
ledger in the PR body). Native execution,
Swift tests, real SSE timing and save-panel/remote acceptance are NOT RUN by
the Linux maker. This adds no required check, job definition edit or E2E run.

## U1 sequential hardening cases

Use the existing schema-shell venue with `WORKFLOW_SCHEMA_PYTHON=3.12` and `3.14`:
`bash scripts/test-workflow-schema-load.sh --s4b=native_status_clean_exit`,
`--s4b=clean_exit_no_callback`, `--s4b=terminal_fallback`,
`--s4b=nonrender_launch_failure`, `--s4b=recovery_read_only`, and
`--s5=u1_hold_atomicity`. `--s4b=legacy_cause_history` extends the cause/history
matrix through the actual org-load schema reader with unchanged saved labels
and negative callbacks; false original predicates remain refused. These cases
belong to existing aggregates/full execution.
`--sequential=final_policy` reuses the configured released Coding fixture for actual
Final prompt/launch COMMIT/route ownership; the authority-omission script invokes
that same keeper after its ordinary v2 preservation table. That script now honors
`WORKFLOW_SCHEMA_PYTHON` too (default 3.14). Required checks remain Source Boundary
Lint and Web Lint (Node 24); no CI trigger/check or Product E2E change follows.

| Case | Observable assertion / proof limit |
| --- | --- |
| Native clean negatives / missing callback | Blocked/failed valid and malformed summaries and clean no-result Hold without changing native results/counters or making output/successor; repeat settlement stutters |
| F1 / atomicity | Fault only the optional specific-cause label on an authentic-shaped closed tuple; persist fallback Held/inbox and replay after restoring classification. SQL refusal between deferred inbox and Held rolls back both; retry commits exactly one pair |
| P0 | Original synchronous pre-reservation frame; no reservation/journal/effects/launch entered; explicit not-created intent/closed facts |
| P1 | Original clean prepared invocation; unsuccessful return and actual queue_started → _run_agent → run_step_impl throws at AgentDef resolution/executor construction, real safe outer cleanup, observed close/release removal, one causal initiator inbox; actual cleanup failure and sticky unknown remain fenced |
| P2 | After release, Founder cancellation preserves the unknown journal byte for byte. Check three cancelled tasks on J and five on F and F-unindexed. Only the writer can validate earlier fresh moves before stamping. Exhaust the second read after both moves and verify full rollback. Ordinary, startup and restored checkpoint reads reject a reverted pending step or invalid stamp. Check UTC forms, evidence conflicts and continued dispatch and closure denial. Keep a compatible reader on rollback. |
| U0 | Actual original reservation call interrupted before preparation certainty; same unresolved journal/invocation retained |
| U1/U2 | Controlled original-frame false returns/throws after preparation effects remain unknown; actual integrity/scratch failed-return wiring is NOT RUN in this fixture |
| U3/U4 | Entered launch writer and committed possible-launch retain unknown; no positive receipt from a failed commit or absent PID |
| Failed P finishing | Inject close, release and final receipt-storage failures; only intent/unsettled, no Held |
| Redelivery | Every finite row observes five cycles with no new SID/reservation/preparation/launch/result/Held/inbox or receipt growth after first disposition |
| U5 | Existing authentic host/outer closure keepers own positive T. Real spawn/PID loss or survivor lifecycle proof remains NOT RUN in U1's provider-free venue; U3 owns process wiring |
| Policy | Genuine manager Final renders assessment-free node instruction, launch creates no ordinary v2 binding, supplied null/object assessment refuses 400, omitted assessment lands one native result with NULL decision and no v2 attempt; genuine ordinary source v2 remains |
| Reconciliation | Immutable control lineage carries trusted read-only duty and bounded supplement into the actual renderer across rebrief/retry/reassignment and later callback Hold; never repeats an existing merge |

Native receipt tests use original `TaskInvocation`/Pause/move writers. Synthetic
host/outer fixtures are explicitly simulated closure evidence, never a claim of
real containment. Classification fallback catches no authentication/history failure.
The production receipt reader authenticates task/run/visit/principal, original
prospective SID/invocation/fingerprint, committed intent/digest and exact positive
close/release facts; any unresolved same-task native journal refuses positive proof.
Original audit scope, sticky uncertainty and history work/byte/deadline limits stay
unchanged. This unit adds no sweep, alarm, provider effect or integration module.
General integration stays skipped; live-host integration and ad hoc Product E2E
remain forbidden by this brief. TLC uses the documented pinned task-scratch recipe.

## Sequential closed-visit sweep and stall observation (U2)

Use the existing private schema-shell venue on both Python 3.12 and 3.14:

```bash
WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --s5=settlement_startup
WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --s5=settlement_delivery
WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --s5=settlement_alarm
WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --s5=settlement_safety
WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --s5=settlement_receipt
WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --s5=settlement_unknown
WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --s5=settlement_success_cancel
```

These cases extend S5 and run in the full aggregate. Startup and periodic mounts
are actual production hooks, with a bounded one-tick periodic fixture. The
fixture now advances the initial normal interval before the first pass and
asserts no business/queue work preceded that sleep. The delivery case commits
an authentic-shaped native completion during the delay, reopens its durable row,
and observes exactly one Held/inbox obligation and source queue hint afterwards.
Startup publication uses the native thread-queue attachment after the pre-worker
settlement hook. These remain synthetic private closure facts, not live timing.
They check
terminal T and original-owner receipt-backed Q discovery, atomic Held/inbox and
SQL rollback/replay, exactly one causal item per run, five redeliveries without
growth, missed notification publication through existing readiness, sticky
journal unknown, and success/cancellation ownership. Native terminal/outer T
receipts are synthetic private fixture facts; Q uses actual TaskInvocation P0
receipt production. Synthetic control setup does not prove a genuine initiator
callback. The fixed-clock logger case observes no DB mutation and still warns
when authority/publication fail. It checks rate limiting and exact live-session
suppression without sleeping. Partial pages/errors are never absence-of-stall
proof. Retain U1 cause/ownership/read-only-lineage keepers unchanged.

A copied-pilot done-test requires a fresh SQLite `.backup` from a read-only live
source into task TMPDIR and byte-authenticated private authority/profile/roster
mirrors matching the copied ready pointer. No fake capture, Save/Allow, pointer
rewrite, fabricated callback/result/proof or source-session insertion is allowed.
Only the private copy may be written. The opt-in case is excluded from all
synthetic aggregates and requires explicit absolute private paths:

```bash
WORKFLOW_SCHEMA_PYTHON=3.12 WORKFLOW_PILOT_PRIVATE_ROOT=/absolute/task-tmp/private-home WORKFLOW_PILOT_COPY_DB=/absolute/task-tmp/private-home/runtime/orgs/happyranch/happyranch.db bash scripts/test-workflow-schema-load.sh --s5=pilot_copy
```

It rehydrates only an already-ready original authority cache, refuses an active
publication journal and compares the captured bytes/digest to the copied pointer.
It uses the shipping sweep, real history/writer/controls and a dry queue observer;
no original initiator session/result is inserted. Exit 2 with NOT RUN identifies
unavailable authentic authority closure; other executed failures remain failures.
Actual A/B Held/inbox/control admissibility must be reported separately from synthetic S5; an unavailable authentic authority
closure is NOT RUN, never a simulated done-test PASS. No DB/mirrors go in output.

Use the [goal-end pass](#goal-end-workflow-schema-pass). Run ordinary-authority omission on both Pythons and
`scripts/local_ci.sh all`, as durable jobs at the exact committed head. Retain
[TLC](../specs/formal/task-lifecycle/README.md#run-tlc) current/restart and negative
controls. This adds no CI trigger/check, U3 module, ad hoc Product E2E or live
recovery. General integration stays SKIPPED under THR-243.

## Task-scoped sequential projection (#1905)

The existing private schema venue supports
`WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --s7a=all`
(and Python3.12). Focused selectors task_scoped_data, task_empty, task_corruption,
task_unrelated and task_absent cover real route data, no org-wide reader on
empty tasks, selected hash/orphan/pin/ownership refusal, unrelated corruption
isolation with scoped start/cancel success and unchanged complete-default/full-view refusal,
and 404 precedence.
These are private SQLite/authority fixtures, not E2E or a new required CI gate.


THR-404 group 1 extends those same task cases with the explicit-root write
primitive (no writer wiring). Focused `--s7a=write_settings_chain` covers full
selected definition-identity generations/receipts and definition/settings-only
roots; `--s7a=write_headroom` covers all-unfinished scalar H, three/four nominal
reservations, earlier ledger consumption, long identities, a cancelling member
and active-visit ownership. `task_scoped_data`, `task_corruption` and
`task_unrelated` also exercise the write primitive on the existing real @1/@2
fixtures, selected/reverse ownership and missing sibling corruption, and
unrelated corrupt history. Use the same documented shell command with the
focused selector substituted; no new CI lane, required check or Product E2E.


THR-404 group 2 extends the same table with `--s7a=start_admission`,
`--s7a=start_legacy` and `--s7a=start_preflight` on Python3.12/3.14. They observe
real direct @1/@2 admission/replay and the real continuation preflight method:
persisted graph, different-source corruption isolation, affected earlier
hash/pin refusal with allocation rollback, original key/body/INTEGER
result/principal/SID and one-run-per-source refusals. Both layouts check eight prospective members. Classic reads
all unfinished identities. The two-existing, two-proposed case prices the
scan and largest classic delta as task numbers grow from three digits to four,
including exact fit and one byte short at preflight, allocation, resulting
validation and replay. Pending fallback keeps the sum with active or terminal
engine-1 history. Default `--start2=capacity` checks the same fallback at the
HTTP boundary with four refused and three accepted. Eligible layouts exclude
other sources. `--start2=related_sources` checks two concurrent two-member
batches in each writer order and reads the committed groups independently.
The existing `task_unrelated` case now expects scoped admission success while
the complete default/full views still refuse the same damage (group 4 adds cancel
success). Original S5
`batch_all_or_none`, assignment `independence`, Start2 `admission`/`capacity`,
and setup `pins` remain adjacent keepers for invalid assignments, authority,
partial allocation/replay, capacity and retained settings pins. Group 2 alone
does not certify the full native callback; group 3 below covers its initiator
tail. Use persistent jobs for these suites and local_ci
all; no required check, trigger, Product E2E or retired test venue is added.


THR-404 group 3 adds `--s7a=initiator_scope`, `--s7a=dispatch_scope`,
`--s7a=hold_scope` and `--s7a=start_callback_scope` on Python3.12/3.14.
They observe real dependency state, committed delivery/consumption and exact
receipt replay, non-cancel generic transition/hold and durable held/returned
wakes, affected sibling-event/receipt refusal with rollback, unrelated corrupt
run isolation, and genuine native start callback allocation/result/consumption
without complete validation. Existing S5 crash-before/after-ack, hold/return
sibling and S6a workflow_wait/control_result_binding/join cases retain ownership,
SID delivery, replay, authority and ordinary-join guards. Prior G1/G2 selectors
remain regression keepers. All suites/local_ci all run as persistent jobs on
the clean committed head; attributable temporary RED variants restore exact
production bytes before GREEN. No new required CI check or Product E2E.

THR-404 Group A adds `--s7a=source_outer_positive`, `source_outer_negative`,
`source_outer_stale`, `source_outer_sibling`, `source_outer_earlier`,
`source_outer_receipt`, `source_outer_unrelated_positive`,
`source_outer_unrelated_negative`, `source_outer_capacity`,
`source_outer_replay` and `source_outer_rollback` (each name uses the
`--s7a=` prefix), on Python3.12/3.14. They drive the original @2 source outer
writer, persisted proof polarity/identity and first-visit queue eligibility;
same-source earlier-SID/batch/receipt refusal, unrelated-run isolation,
actual exhaustion of the remaining validation budget on both layouts,
byte-exact replay and post-proof validation rollback
before publication. Refusal keeps exactly the original result's source-outer rows
(original bytes, digest, key, identity and polarity); every prior row, every other
snapshot table and the queue remain unchanged. The injected later-validation
RuntimeError still propagates; a legitimate retry publishes each first visit
once from the kept proofs. The source fixture derives the small terminal capture
from its own receipt. Positive, negative, replay and rollback also cover four
current members. Replay separately releases one later member alongside three
earlier ones, including a Held run. It also releases three current runs alongside
one earlier Held run with its original proof and notice. A synthetic positive
visit closure then drives startup settlement, periodic sweeps and result replay.
One transition must create one queued review visit and one pending queue item
without advancing a sibling. The capacity fixture admits four unfinished
runs with normal reservations, consumes remaining credit during validation and
retries publication from the committed proof. A reopened dump checks all other
tables, including allocators, alongside exact queue membership.
Native containment/close/release observations are simulated by the existing S5
fixture; these are not live provider or contended-lock acceptance. S5
`source_outer_all_runs` and `later_sid_no_batch_settle`, G1–G7b keepers, local CI
and OpenAPI remain; no required check or E2E trigger is added. Long verification
runs as a persistent job at the exact clean committed head.

THR-404 group 4 adds `--s7a=control_scope`, `--s7a=cancel_fence_scope` and
`--s7a=cancel_finish_scope`, plus `--sequential=close_scope`, on Python3.12/3.14.
They drive original control/cancel/finish and human-close writers: queued
immediate close, launched fence then positive terminal/outer finish, replacement
controls, immutable replay and canonical audit bytes. Selected old event or
sibling damage refuses with rollback; disconnected corruption permits the
addressed write and replay. Damaged affected history also refuses replay;
changed command and missing positive closure retain their original refusal.
`task_unrelated` now observes scoped direct cancel success while run views and
the complete default still refuse. `never_launched` retains its full no-launch/journal,
human authority, CAS, concurrency, audit and transaction-fault table. Its
post-write fault observer now targets the scoped validator at the same boundary.
S4a capacity cursor fixtures retain their explicit missing-prefix isolation
against that validator; they still prove storage capacity only, never a full
4094-event history. Keepers include cancel_never_held, cancel_resumed_running,
cancel_replay_finished, stale_hold_event, control_state_action_matrix and the
capacity_running_cancel/held_cancel/running_refusal boundaries. Prior G1-G3
selectors and real result/authority keepers remain. The [goal-end pass](#goal-end-workflow-schema-pass) stays
deferred to the final serial head. No required CI check or E2E trigger is added.


THR-404 group 6 extends the existing private schema fixture with
`--s7a=settings_scope`, `--s7a=settings_corruption` and `--s7a=builtin_scope`
on Python 3.12/3.14. They observe served Save/Disable/original replay and exact
settings/operation appends, immutable admitted pins, selected definition/current/
earlier generation/receipt corruption, missing operation/definition, disconnected
run isolation, exact catalog INSERT/zero-write replay and pointer-drift refusal.
`--setup-admission=validation`, `replay`, `race`, `pins`, `rollback` and `history`
retain kind/body conflicts, latest CAS, role/independence, uncertain publication
and post-INSERT rollback coverage. The rollback fault now intercepts the real
scoped target-validation seam; its persisted rollback assertions are unchanged.
`--fresh-catalog=historical` extends the native-pristine table with a valid but
nonempty owned workflow target. Raw reopen after refusal must retain committed
historical J and its seeds while the entire sequential transaction rolls back.
Existing `--fresh-catalog=route` / `registration` retain real POST creation,
exact catalog delta, native safety and lost-authority checks. No new CI lane or
required check. The [goal-end pass](#goal-end-workflow-schema-pass) remains for the final serial head.

The existing `--s7a=unavailable` genuine legacy-storage fixture also asserts
settings PUT returns `sequential_storage_unavailable` without writes. Its absent
path retains the original complete legacy validator; installed sequential setup
uses the scoped chain.


THR-404 group 7R uses the existing private schema shell and `--s7a=mixed_empty`,
`mixed_corruption`, `mixed_unrelated`, `mixed_fallback`, `mixed_budget`,
`mixed_default` and `mixed_native` on Python3.14 and3.12 (substitute these in the
documented
`WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --s7a=...`).
They cover exact closure/empty-inventory equality and original ledger identity;
selected event/ancestry/namespace refusal; disconnected Coding/document and
sequential corruption plus8300 ordinary audits/results; complete-fallback outcome
parity for scalar task/run/instance/result, mapping/document-result, escaped/nested
JSON, base64/hex/typed native cells, implicit native callbacks, ordinary cancellation
audits, journal/ownership/revisit and native settings-pointer references; uncertain/duplicate
encodings; and deadline/C/retained exhaustion with no partial result. The default
keeper compares the original wrapper/complete rows and ledger; `mixed_native`
reuses the genuine HTTP Start2 callback fixture to authenticate native source
results/audits and consumption receipts with an empty retained inventory. Optional
`MIXED_DEFAULT_OUTPUT` exports canonical bytes; `MIXED_DEFAULT_DATABASE` and
`MIXED_DEFAULT_READ_DATABASE` use the same synthetic fixture copy under task-tmp
for an exact base/head comparison, never a live database.

F1 extends the existing `--s7a=mixed_fallback` table beside `native_callback` with
`native_callback_registrar_v2` and `native_callback_registrar_upper_v1`. Both add
an older historical result to a selected source, require the original COMPLETE
Coding-metadata refusal, then drive real Founder cancellation without a mocked
validator: HTTP409 and an exact whole-database persisted-row rollback are required.
Run this same command on Python 3.14 and 3.12 for unfixed RED and fixed GREEN.

The B1 retained-table subset adds `--s7a=mixed_candidates` and
`--s7a=mixed_candidate_fallback` to the same Python3.14/3.12 command. The first
drives real source/target cancellation with 100 unrelated publication snapshots
and disconnected retained corruption, requiring an EMPTY retained inventory and
unchanged journals. The second compares original COMPLETE outcomes for duplicate
and escaped keys, opaque UTF8, unknown encoded/typed cells, depth, nonfinite and
scalar JSON, nested JSON, array/string result references and reference keys.
`mixed_corruption` and `mixed_budget` remain affected-closure/exhaustion keepers.
F remains COMPLETE; these J-layout tests do not claim F fast-path acceptance.
The B1 native continuation adds `--s7a=mixed_native_candidates` (100 plain native
results and 100 audits across original eligible actions, real mixed cancellation,
unchanged native rows) and `--s7a=mixed_native_fallback` (both native tables,
reference/escaped/array/key and duplicate/opaque/encoded/typed/nested/deep/number
unknown shapes, plus valid Unicode and reserved compiler-pin candidates).
The latter compares original complete outcomes for references/unknowns and
observes the original decoder for valid candidates it can prove unrelated.
Both run with the same Python3.14/3.12 commands; existing mixed corruption and
cumulative-budget keepers remain. `--s7a=mixed_escaped_candidates` extends the
same real cancellation fixture with 100 native result and 100 eligible audit
TEXT/BLOB bodies containing escaped Unicode values. `--s7a=mixed_escaped_fallback`
checks both native tables for surrogate high/low/pair, NUL, Unicode key/nested
whitespace/duplicate/encoded-field/result, integer-limit and invalid-JSON cases.
Candidates retain the original decoder or exact complete outcome. The copied F
probe avoids decode-byte exhaustion but exhausts the original 32M SQL allowance;
F acceptance remains NOT RUN rather than substituted with J.

C1's unused selected-reader APIs/tests/docs are removed by normal revert; the
original complete retained corruption keepers remain. Group 7b wires the mixed
cancellation/legacy/member-capture/tail sites to this adapter. Complete
retained-reader behavior remains unchanged; historical @1 Final/7c and STOP-1
stay complete. Four authoring answers
and attributable fail/restored-pass evidence stay in the existing PR body. No new
required check, venue or trigger; integration SKIPPED THR243, retired units and
Product E2E NOT RUN. Long verification and clean-head `scripts/local_ci.sh all`
plus OpenAPI `--check` use the durable jobs boundary and authenticated receipt
before publication.


THR-404 group 7b extends the existing `--s6b=cancel_source_all_runs`,
`--s6b=source_failed` and `--s6b=unknown_effect_kept` private cases on Python 3.14
and 3.12. Run, for example,
`WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --s6b=cancel_source_all_runs`.
Assertions cover exact live task/audit deltas with disconnected corruption,
selected source/target proof corruption with exact rollback, terminal-source
cause preservation, required complete fallback for uncertain native control
results, genuine captured invocation identity and point-dependency refusal.
Every one of the ten enrolled core tables has an explicit forbidden-consumer-DML
case. Lookup DML/reverted DML, query_only, savepoint and main/temp cookie drift
refuse with exact rollback and context reset. These extend real SQLite/writer
fixtures; no mock inventory or production test seam is added. Prior group-1–7R
keepers and exact clean-head local CI/OpenAPI remain required maker evidence.
The final serial-head [goal-end pass](#goal-end-workflow-schema-pass) remains a separate root-owned gate.

PR1 targeted-cancel baseline extends that same S6b venue with
`--s6b=selection_visit`, `selection_carrier`, `selection_source`,
`selection_parent`, `selection_retry`, `selection_batches`,
`selection_descendant`, `selection_terminal_path`, `selection_retained`,
`selection_cycle`, `selection_missing` and `selection_cross_root` (each with
the `--s6b=` prefix). Each runs point stop and cascade with literal expected
refusal codes, stamped tasks, fenced runs, published controls and queue IDs.
They pin unchanged-main behavior below 512 tasks before the selection change.
The fixtures reuse real admission, hold, retry and callback writers; no provider
is launched. Cycle, missing parent, cross-root and retained terminal-carrier
damage are explicitly adversarial native rows. The terminal-ancestor case
uses the mixed writer because the public route rejects an already terminal
addressed task before selection. Refusals require the exact original dump and
an empty queue; successful selection preserves every unstamped native row.

The same S6b venue adds `targeted_planning` (DML, reverted DML, query_only,
savepoint and both schema cookies), `targeted_deadlines` (six seconds waiting
for locks, then four seconds per independent fence), `targeted_status` (a
competing status change between read and stamp), `targeted_atomic` (last fence
exhaustion and owner attachment failure), `targeted_size5000` and
`targeted_damage`. Use the `--s6b=` prefix and Python 3.14.
`targeted_discovery_parity`, `targeted_discovery_mislinked` and
`targeted_discovery_cost` reuse this same S6b venue for unfinished-only source
expansion (D41). Literal point/cascade/source-fence/member selections and
exclusions remain unchanged. A displaced unfinished carrier retains its native
conflict and byte-identical refusal; a displaced finished carrier is excluded and
public cancellation succeeds (the sole D41 refusal change). Real writers seed
0/4/12 finished and 1/2 unfinished same-source runs. Point/member/single-run
SQL/rows/bytes/work are compared exactly across all six matrix cells, and source
expansion run/membership rows must remain constant as finished history grows.
`targeted_discovery_cost_one` and `targeted_discovery_cost_two` run the same
cases separately at each fixed unfinished count for bounded diagnosis; the
combined selector also requires equality between those counts. Each original
source invocation is released through its real fixture owner, and finished inbox
notifications are consumed, so source-proof presence and pending work stay fixed. Total source-root cascade/fence cost grows
with the selected native subtree. Original-batch callback validation and the
source-page caller's existing authentication remain intact.
The size case seeds 5,000 finished ordinary siblings through the native writer,
exercises point stop, cascade and genuine Start@2, and compares task-walk bytes,
rows, traversal and SQL steps with the same selected subtree and no siblings.
The damage pair keeps an outside broken mark untouched and refuses the same
broken mark inside the closure. Temporary mutations remove the stamp's status
condition, share fence deadlines and remove query_only; each must fail its
named keeper, then be restored byte-exactly. The walk uses targeted ownership
and selected native rows; it no longer certifies unrelated family history.
Eligible PR2 per-run fences use the run and its original batch; old-layout,
engine-1 and retained paths keep source-history replay. Several independent
fence deadlines may hold one atomic request's writer beyond five seconds.
`--s6b=targeted_source` pins failed/cancelled/superseded source fencing in
ordinary and original-settlement modes: exact member stamps, source cause and
proof bytes retained, and idempotent replay. NativeTerminalSettlementTests owns
proof-before-fence order, typed-only containment, raw propagation and Pause
acknowledgment; those keepers remain required on the final head.
`--s6b=targeted_acquisition` drives one public cancel over two and three real
runs sharing one immutable definition. A passive profiler observes exactly one
pin acquisition and compile across selection and targeted preflight, and one
native journal acquisition per root in preflight. Original prepared owners,
journal text and proofs remain exact; fences and native stamps still commit.
The cache belongs only to this call's read-only planning transaction and walk
meter, keyed by definition ID, identity, version, digests and ABI pins. Every
saved reference retains its existing pin comparison and recognition checks.
Independent fence/stamp/tail meters and native journal writer invalidation stay
unchanged. `--s6b=targeted_pin_damage` changes the later saved callback's digest
after an earlier reference acquired the pin; the original unsupported cause,
byte-identical whole refusal and absence of controls/publication must remain.
Both selectors reuse the existing private no-provider cancel fixtures.
`--s6b=targeted_member` refuses global original-invocation enumeration, captures
only the addressed run's genuine object/control, preserves source/sibling rows,
and checks rollback and index removal.
`--s6b=targeted_recognition_budget` drives selected cancellation on a genuine
two-run Start@2 callback, first with a fresh ledger and then with 60000 prior
work units on the unchanged 65536-work ledger. Recognition exhaustion must
escape as `HistoryRefusal(read_work_exhausted)` with its original meter's
`ReadExhaustion(work, requested=1, remaining=0)`, yielding
`call_budget_exhausted` rather than unsupported Coding data. Both reads leave
the database byte-identical. Tampered definition pins and unknown Coding
callbacks still refuse as unsupported on a fresh ledger. No recognizer predicate,
limit or complete-reader behavior changes; the targeted cancel owner alone
translates its own causal exhaustion. The real 24-run private acceptance shape
provides the naturally consumed-work regression; PR2's older summed admission
reservation cannot admit that population, so this focused keeper supplies the
prior work explicitly without replacing a meter or a successful reader.
`NativeTerminalSettlementTests.test_member_stop_keeps_original_proofs_and_other_members`
drives the real private provider body through the Founder member-stop route
before native exit, with callback-before and callback-after cases. Original
terminal/outer hooks and the sweep finish only that run; callback bytes, source
and sibling remain unchanged. The stopped-original fixture fixes the enqueue
timestamp's serialized width so the exact native byte/work comparison isolates
sibling history; all native request equality and cost assertions remain active.
`--s6b=targeted_restart` uses three admitted runs (Held, originally proved,
prepared-unbound), commits one family stop, then attaches a fresh dispatcher and
Pause store and drives the real sweep twice. The proved member finishes, the
prepared member remains cancelling with its exact journal and no invented proof,
and duplicate sweep changes nothing. This is a private restart-shaped attachment,
not a live daemon restart. It records uncontended writer-entry-through-COMMIT
time on a fresh SQLite fixture with warm process/authority. `targeted_source`
also checks EXPLAIN on the actual current-result/SID statement: existing run
source/result and native task/agent/result indexes must both be used.
`--s7a=mixed_fallback` retains its selected-source native registrar refusals,
including older results. `--s6b=cancel_source_all_runs` reaches the owner-capture
rollback fault despite disconnected retained damage, while its affected
source/target damage cases still refuse. The native sweep refusal keeper faults
the per-run fence, preserving the same waiting and already-fenced drain checks.

## Org secrets focused checks

Run the standalone unittest script with a task-private frozen runtime environment
(no pytest or retired-suite import):

```sh
uv lock  # only when intentionally changing the dependency manifest
# UV_PROJECT_ENVIRONMENT must name a fresh absolute task-scratch directory.
uv sync --frozen --no-dev --python /opt/happyranch-desktop/python/bin/python3
/path/to/private/environment/bin/python scripts/test_org_secrets.py -v
/path/to/private/environment/bin/python -m pytest scripts/test_thread_prompt_size.py -q --tb=short -p no:cacheprovider
/path/to/private/environment/bin/python scripts/generate_openapi_snapshot.py --write
```

The focused script replaces only the OS-keyring adapter test-side before org
construction; it drives real filesystem/AEAD/ASGI/launch-env/hold boundaries.
Its shell child is a native delivery observation, not real agent acceptance.
D02 requires separately qualified providers in an isolated scratch daemon, never
founder credential-store copies. OS adapter acceptance uses a fresh private
session D-Bus plus an isolated Secret Service data root, never the ambient bus.
Mac login-Keychain acceptance requires a disposable Mac account. Packaged Python
imports must be checked independently of the ambient development interpreter.
F01 uses the existing pinned TLC venue with the org-secrets configs, outside CI.
General integration stays SKIPPED under THR-243 seq42; no ad hoc Product E2E.

The same keeper includes D2 saved stream/transcript/usage/projection/formatter
and initial CLI diagnostic cases. Its existing C20 benchmark is extended with
separate matcher/masker time, peak allocations, output bytes, pending carry and
offloaded event-loop ticks for clean 16MiB, dense, overlap, 65536-byte and mixed
org inputs; the pump case also measures a yielding slow sink. These are observed
numbers, not a latency promise. Full keeper/local CI/OpenAPI checks run through
an owned persistent job at the committed head. B owns initial logging wiring,
C41 cold-start and native/service qualification; direct helper tests do not
qualify startup.

### #2210 archived thread replay

`uv run --frozen python -B -m unittest scripts.test_thread_startup_release.ArchivedReplayTests -v`
drives five scheduler ticks against private synthetic data with a real queue,
runner and SQLite lifecycle. It checks an open followup, archive before and
after selection, removed membership, resume and independent probe lease and
supersession replay. The provider is synthetic. No live daemon is needed.

### #1944 slice 4 queued-drain checks

`uv run --frozen python -B -m unittest scripts.test_thread_startup_release.ThreadQueuedDrainTests -v`
uses the existing standalone private-org venue: real ThreadQueue/worker, runner,
materialization/effect intervals, host FIFO and lifespan order, SQLite append
writers, startup capture/sweep and normal reservation. Native/provider I/O and
injected failures are synthetic; the private daemon lock is actually held.
It covers submission refusal, FIFO drain, certificate-before-deferral interruption,
closed preparation, pre-arm failures and missing/stale/open/unproven/live/held/
revoked/terminal negatives. It adds no daemon action or CI lane. Model F's
`current.cfg` and `drain-no-deferral.cfg` use the pinned TLC recipe in its README.
Full focused module, `scripts/local_ci.sh all`, OpenAPI `--check` and publication
use persistent jobs and actual receipts as required by the explicit task brief.
Retired units and ad hoc Product E2E remain excluded; integration stays SKIPPED.

### #1944 slice 5 Health projection and browser checks

```sh
uv run --frozen python -B -m unittest scripts.test_thread_startup_release.HostCleanupProjectionTests -v
```

This supported standalone selection drives real coordinator/spool discovery and
ASGI metrics/public-health composers with synthetic native observations. It covers
retry/survivor/publication failure/stopped states, privacy, missing old fields,
clear/unrelated blocks, in-flight reads and complete counts beyond 64 records.
Read-only inotify fixtures cover a positive single-instance lower bound, duplicate
fds, different UID, deadline, unreadability and the watch scan cap. No live daemon,
systemd control, limit change or new test seam is involved.

Existing built-SPA/CDP evidence, from `web/`:

```sh
npm run build:local -- --outDir <absolute-task-scratch>/dist-local
node scripts/w4a-browser-evidence.mjs --slice host-cleanup --dist <absolute-task-scratch>/dist-local --out <absolute-task-output>/browser --head <exact-head>
```

The host-cleanup slice also covers both Health views for each known discovery
code, malformed and unknown codes, simultaneous pressure or publication, busy
and stopped checks, stale or failed reads, scoped holds and recurrence after
clearance. On long Linux scratch paths, keep the profile under task TMPDIR
and pass `--chrome-temp` with an exclusive short private socket directory.
`HostCleanupProjectionTests.test_discovery_cli` uses the real web parser and
isolated HTTP transport to verify stderr, the one health GET, URL, browser
and exit handling.

All checking/retrying, survivor, publication failure, stopped/unavailable, missing,
clear, cleanup-resolved/unrelated and inotify-cause states run in en/zh-CN at
390x844 and 1440x900. The runner retains screenshots/digests, counts/time/copy and
overflow checks, original Health window action and selected-control/focus
preservation, zero locale traffic between polls and a separate 15s poll ledger.
This adds no Vitest, E2E or CI gate. Missing browser capability is NOT RUN and leaves
UI acceptance open. Final convergence remains the full standalone module,
`scripts/local_ci.sh all`, OpenAPI `--check`, normal hooks and exact-head hosted
lint; durable jobs and real receipts follow the assigned session contract.


## Focused custom-skill reference packages (THR-203)

```bash
uv run --frozen python -B -m unittest scripts.test_custom_skill_references -v
node --experimental-transform-types --test web/scripts/skill-package-hash.test.mjs
```

Uses the existing no-launch synthetic ASGI/SQLite fixture and native Node script
venue. Covers human/agent/maintainer append, package path/text/budget refusals,
org-secret admission, immutable replay/hash/detail, both provider roots after a
disposable DB/artifact relocation, recovery integrity, and CLI transport. No
retired Python units, general integration, live org, provider or lifespan runs.
Full portability export/import is NOT RUN: those operations are unimplemented.

The existing ordinary-SPA browser evidence runner supports the focused reference
view, both locales and both sizes:

```bash
cd web
npm run build:local -- --outDir "$TMPDIR/skill-reference-dist"
node scripts/w4a-browser-evidence.mjs --slice skill-references --dist "$TMPDIR/skill-reference-dist" --out /absolute/task-output/browser --head SOURCE_SHA
```

Build/full local CI and any verification expected to exceed one minute use the
durable jobs contract. This adds no CI trigger or ad hoc Product E2E execution.


## Database contention and reaper liveness (#1992)

```bash
uv run --frozen python -B -m unittest scripts.test_database_lock_liveness -v
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --s5=settlement_startup
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --s5=settlement_delivery
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --s5=settlement_safety
```

The standalone script uses private SQLite, real reaper/discovery entry points,
barrier-controlled holders and awaited heartbeat bounds. It checks each
sequential stage, Pause page/root discovery, zombie scanning, loop-owned raw
queue delivery, cancellation ownership and watchdog output during all four
lock acquisition forms. The release reader must wait for another connection
owner. No daemon, live org, provider, retired suite or integration run is used.
The pending-job journal branch and admitted registration each exercise a real
other-thread lock hold and heartbeat. Registration executes a private exit-zero
job, with no provider. Real OrgState sequential/Pause/zombie entrypoints must
refuse close and retain the existing shutdown join until native retirement.
Cancellation followed by native failure must stop subsequent sweep stages.
Existing schema-load settlement cases retain real atomic writer/publication
coverage. Full lint/static and publication use the durable jobs contract;
behavioral exercises add no required check or trigger.


## Focused root sockets and worktree coverage (THR307 seq445)

Use the existing locked Python environment and task-owned `TMPDIR`; all roots,
SQLite rows, Git repositories and endpoints below are newly created fixtures.
Do not run the driver against live workspaces or the live database, or run the
full historical driver. The existing isolation helper is unchanged.

```bash
python3 scripts/verify_disk_sweeper.py --cases 67 68 69 70 71 72 73 74
python3 scripts/verify_disk_sweeper.py --candidate-baseline cd835cad5cf1e1ac5473800b7104f9142df4b21d --cases 67
python3 scripts/verify_disk_sweeper.py --candidate-baseline cd835cad5cf1e1ac5473800b7104f9142df4b21d --cases 71
python3 scripts/verify_disk_sweeper.py --cases 12 27 31 32 33 34 35 38 40 41 45 47 49 51 62 63 64
```

67 owns A01–A07/A07b (prefix ownership and unknown precedence); 68 owns A08–A11/
A16 (age, links, types, replacements); 69 owns A12–A14/A12b/A13b (complete raw
endpoint-table parsing and bound child endpoints); 70 owns A17–A18 (public
preview and current invalidation/expiry); 71 owns B01–B06 (proof-bearing Git
movement and raw/aggregate negative controls); 72 owns B07–B12 (metadata,
shared/tree/post-effect uncertainty, latches and mixed verdicts); 73 owns A19
(20k tasks, indexed ranges, installed team-move layout with an active sweep
writer and 2400 native-writer audit rows, total/per-socket times and original-
deadline exhaustion); 74 owns A20–A23 (device/mount evidence through test-side observation
injection, **not native mount proof**). A15 is dropped, no namespace case is added.
C67/C73 trace and authorize the whole admission before connection entry: only
the guard's exact `team_move_native_writer` audit SELECT is allowed; socket
ownership reads no session history. C67 also checks missing writer evidence
keeps the socket, has no effect and blocks the night.
Every executed row checks persisted summary JSON, the audit projection and the
night verdict, including missing supervisor closure and over-budget controls.

A01 needs a real 107-byte absolute pathname in an authorized short task-owned
venue; a relative or fd-alias bind cannot substitute. When unavailable, it is
UNAVAILABLE/PARTIAL (exit77), never PASS. Native exact absolute endpoint cases
also need a short path; long-path runs cover their deterministic table branch
and actual relative child endpoints separately. Native macOS is NOT RUN without
an available Mac; injected missing-table coverage is labelled as injection.
Positive deletion cases read the host's real table. Table faults/rows and late
mount/stat observations are test-side injections; no production test export is
added. Baseline loading pins both `disk_sweeper.py` and `_disk_sweep_fs.py` to the
exact supplied commit, so failures cannot result from mixed helper versions.
C38's moved HEAD/detach/unique-commit rows keep their state/reason/effect veto and
now require the typed located finding; mapping replacements still block.

Run expected-over-one-minute checks and `scripts/local_ci.sh all` as durable
jobs under the existing jobs contract. General integration stays SKIPPED
(THR243), retired Python units and Product E2E are not run here; required CI
checks and independent reviewer/QA/manager gates do not change.

## Shared payload hardlinks (THR307 seq448)

Use only the existing standalone disposable driver, from its guarded worktree.
Select the documented Python 3.14 environment with `uv run --frozen --python 3.14`
when the worktree environment uses another interpreter, then run:

```bash
uv run --frozen python -B scripts/verify_disk_sweeper.py --cases 1 2 5 6 7 8 10 11 12 13 24 40
uv run --frozen python -B scripts/verify_disk_sweeper.py --cases 19 20 21 27 34 41 42 44 48 53 54 56 58 63 64 67 68 69 70 71 72 74
uv run --frozen python -B scripts/verify_disk_sweeper.py --correction-cases 9 10 12
uv run --frozen python -B scripts/verify_disk_sweeper.py --candidate-baseline c680208fa91c67f691d8ff2683bbdc7a23afb234 --cases 1
uv run --frozen python -B scripts/verify_disk_sweeper.py --candidate-baseline c680208fa91c67f691d8ff2683bbdc7a23afb234 --cases 40
uv run --frozen python -B scripts/verify_disk_sweeper.py --candidate-benchmark --benchmark-baseline c680208fa91c67f691d8ff2683bbdc7a23afb234 --worktrees 4 --deletes 2 --payload-entries 2000
python3 scripts/mac_native/probe.py --suite disk-sweep --output "$TMPDIR/hardlink-native.json"
```

The two pre-change policy probes intentionally fail their new removal assertions.
`candidate_baseline` loads **both** source modules at the same immutable revision
and reports their SHA-256 hashes; it never mixes baseline sweeper/current fs code.
The existing benchmark's `--payload-entries` variant accepts 2..24 worktrees,
1..(worktrees-1) deletes and 1000..10000 files per removed tree. Per tree it adds
25% internal duplicate names and, in the shared run, outside names for 50% of the
files, with real ignored uv/node_modules-shaped directories. It runs baseline
unshared, current unshared, current shared, and a 0.01-second current deadline.
Record whole-sweep time (including discovery), seconds and peak traced Python
allocation per payload entry, counters and remaining scope. Tracemalloc is a
Python allocation measure, not RSS; these sequential small runs establish no
600-folder runtime or physical-release guarantee. Setup and outside-oracle reads
are excluded from sweep timing. The shortened run must stop incomplete before
any removal, with explicit unknown/unreached scope. There is no production
budget, scheduling or trigger change.

c1 owns uv/node_modules/local-clone survivor bytes/mode/owner/size/mtime and
current-sharing A/B credit across orgs, including last-name aging, surviving C
and post-A unshared chmod. c5 checks outside invariants around actual scratch/Git
removal, genuine partial permission failure, directory repair and one retry.
c11 keeps recent writes/unshared chmod/directory activity and observes the
accepted shared metadata/backdated-mtime age limits. c40 keeps its historical
refusal controls and tests witnessed link appearance/disappearance at snapshots,
sibling visits, post-unlink capture and final O_PATH stat, including N1's ordinary
writer race and the unshared invisible roundtrip. c12 observes the actual
returned admission snapshots under the original deadline. c24 separately asserts
the shipped socket process scope and private temp advisory before comparing
legacy report/audit bytes. Existing controls remain keepers; shared sentinels
are added without bypassing ownership/job/stop/dirty/kept-commit/symlink gates.

The native table retains Darwin's distinct no-leaf-open/final-stat and internal
own-unlink risks; outside-link churn now permits removal with a survivor oracle,
while mode/size/mtime and unshared ctime changes still refuse. Linux native-probe
skip and namespace exit77 are NOT RUN/PARTIAL, never Darwin/mount PASS. No retired
Python units, general integration or Product E2E are added to this venue. Long
runs, local_ci all and long-hook pushes retain the durable-job boundary.


Focused PR2 chain persistence uses the existing standalone and private schema
venues, with Python3.14: `uv run --frozen --python 3.14 python -B -m unittest
scripts.test_task_attributes.DecisionCreationTests.test_current_chain_child_native_writers -v`
and `WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --pr2-run=chain-ids`.
The latter checks real chain/batch equality, pointer damage, query-only carrier
scaling and unchanged-main rollback when PR2_OLD_READER_ROOT names its exact archive.


PR2 pending shape includes `workflow_seq_live_children`, the partial native
`tasks(parent_task_id,created_at)` index excluding all four terminal states.
Only fresh initialization creates this index. Startup never adds it to an
existing org. Exact complete, selected and retained
layout readers include its DDL; missing/changed/extra shapes refuse. Native
canonical reference projections include its required columns without changing
org task columns. `--pr2-layout=live-index` checks actual query plans/costs and
classic generic reopen. The index belongs to the complete
pending layout; no intermediate pending shape is supported.


PR2 flat source questions (D14–D17) apply only after exact pending-layout
recognition and the unchanged engine-1/retained discriminator. Source identity
uses fixed native columns. Unfinished runs use fixed-column headers and
membership by key, without replaying events or acquiring Start/snapshot payloads; any explicitly named control/wait run is matched by key,
including finished members, with the existing answer. Pending keys and the
current immutable delivered page retain their order, 32-row page size and
cursor. Each page notification is checked against its inbox and consumption
rows and memberships; damage refuses, never means no outstanding work. The
current-result receipt retains its exact page/consumed-set proof.

Clause(c), explicitly changed text: consumed finished source runs are no longer
replayed or listed by readiness, prompt, done/control/wait. They belong to the
audit. The prompt still names every run whose notification it delivers, even
if that run has finished; it lists unfinished runs too. Historical source
session receipts outside the addressed page/result are no longer a source
question's veto (clause(b)); current-page/current-result custody remains strict.
Classic, engine-1 and retained paths keep complete source validation.

`workflow_seq_source_session_results` on native
`task_results(task_id,agent,session_id)` preserves the exact current-session
result predicate at flat cost. Fresh initialization creates this index
alongside the live-child index. Startup never adds it to existing orgs.
No columns or keys change, and there is no intermediate layout.
Cancellation-tail discovery uses unfinished-run keys, the
terminal-source outer fence uses unfinished runs and live native carriers,
and the native cancellation source-status proof projects only its used cell.
Native decision claims still compare all existing claim fields; legacy @1
fingerprint/ownership checks retain the brief/note values they actually use.

The same private schema venue adds `--pr2-run=source-questions`,
`--pr2-run=source-damage`, `--pr2-run=source-payload-cancel` and
`--pr2-run=unit-costs` on Python3.14. The source-damage case also checks the
actor of a delivery without a result, a rehashed Boolean receipt ID against
native result 1, and missing-spend refusal without rebuilding the selected
notice. Source-question vectors retain all nested
meters. Real writers build1/2/40 finished-consumed sessions; private native
inputs vary terminal siblings and prior sessions1/40/10000, and three source
text columns0/100000/1000000 bytes each. The existing read-only reopen fixture
makes each operation's prepared-VM tick phase independent of its setup. No
meter, counter or limit changes. Bytes/work/rows are exact across sizes and
SQL tolerance stays2000 charged steps. Bulk native rows are valid native query
inputs; they do not claim full org replay. `unit-costs` measures one hold and
one held-run native cancel separately on an empty shared journal; each ledger
is reported separately. The allowance selectors measure the required hold and
cancel room. These unit-cost samples do not substitute for the dimensional
acceptance and compatibility measurements. No CI trigger or live host execution
is added.

D11 admission-bound evidence uses the same venue with
`--pr2-run=admission-shared-batch`, `--pr2-run=admission-distinct-batch`,
`--pr2-run=admission-shared-successive` and
`--pr2-run=admission-distinct-successive`. Each starts from an empty source,
enumerates widths 1 through 8 using real Start@2 admission and requires all
eight widths to fit on classic and eligible pending. Successive cases retain
Held runs across source sessions. Widths four and eight also cover released
batches before and after Hold and queued starts on independent sources.
Each member is cancelled from the identical pre-cancel database snapshot
with fresh owners. Siblings stay unchanged, each cancel adds one inbox row
and replay is inert. Batch widths two, four and eight also check ordered
admission replay, reordered commands and damaged membership. Distinct cases
reuse the mixed-pin fixture's exact synthetic definition/settings rows; product
budgets and the reservation are unchanged. Meter records include every nested
ledger, so their sum is an operation cost, not a run-owned allowance. These
cases cover the D11 maxima; the dimensional, refusal-shape and compatibility
selectors and the D12 table measure their respective contracts separately.

The `flat` case also measures and asserts hold→retry,
initiator done-check and source settlement, alongside start, advance and
single-run cancel. All nested/reset meter increments remain included. The
seven existing baseline dimensions retain their exact byte/work/row checks
and10000-step aggregate SQL tolerance; the declared ancestor-walk exception
remains linear. Unfinished-org scaling at the admitted sizes is a separate
acceptance1 requirement; the D11 boundary cases alone do not establish it for
all six operations.

D17 clause(c): damaged unfinished-run events no longer veto readiness, prompt,
done, control/wait observation or original source-outer publication. The run's
own next write still replays it and refuses; the control writer follows the
D25 ordering below. Source identity, wait set, membership and page custody still refuse
damage. The prompt names each unfinished run as one small row; cost is linear
in those rows and PR3 owns paging that list. Lifetime integrity belongs to the
PR3 audit. Delivery/consumption/receipt already validate exact page keys;
source-outer publication now validates only its original proof and membership.

D25 adds `--pr2-run=control-damage` in the same private schema venue: retry,
rebrief, reassign and cancel each refuse damage to events, visits, evidence,
controls, counters, inbox and the run row, with the full database unchanged.
Controls perform narrow pre-overwrite checks, including Running cancellation's
progress and unbound visit state, then fully replay the affected run before
COMMIT. Any refusal rolls back the whole transaction.
D26 updates only the source sibling-event assertions under clause(c); each
now checks that the sibling's own next cancel still refuses unchanged. Classic
layout keeps the former source refusal. No capacity selector changes.

TASK-20503 terminal-source layout regression uses the existing private schema-shell
venue (focused only, no providers, network or real systemd):

```sh
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --s6b=terminal_layout
```

It covers F+Coding and J periodic terminal-source closure with Held A and live B,
a consumed terminal notification from a third finished run, a completed ordinary
child, a failed first visit and an unclosed source preparation. An unrelated
admitted start with a large native summary exhausts the unchanged complete-reader allowance. Membership damage and native
row drift roll back; a point stop refuses a live foreign child. Replay preserves
the original unknown journal and proofs. Completion-audit exhaustion retains its
causal meter for both complete and absence-reader callers.


The history allowance uses focused `--pr2-run=allowance-layout`, `allowance-start`,
`allowance-start-boundary`, `allowance-start-stop`, `allowance-accept`,
`allowance-controls`, `allowance-native`, `allowance-native-limit` and
`allowance-room` selectors in the existing private synthetic schema venue,
with WORKFLOW_SCHEMA_PYTHON=3.14. The layout case takes PR2_OLD_READER_ROOT
pointing at an unchanged main archive to compare classic charging. It proves
missing/wrong/extra layout refusal and genuine finite reference exhaustion.
The small-meter cases change only test-side fresh allowance capacity, leaving
caller meters and native constants unchanged; D33 changes eligible application
to per-addressed reservation. Classic checks the largest individual reserve
and pending compatibility mode still sums reservations.
Boundary, native exhaustion and maximum callback/identity room cases use real
product constants. Full schema, retired units and Product E2E are excluded.

`--pr2-run=allowance-pristine` drives queue_started before SID/render/prepare,
then replay, projection, source receive/consume and cancel with an unaffected
sibling. `allowance-prepared` keeps a real private native preparation outstanding
and refuses both a second queue owner and a false pristine hold. No backend
probe or launch occurs. These extend the same private schema venue.

The `--pr2-run=choice` compatibility table also drives the actual queue boundary:
classic layout and engine-1/retained-disqualified pending layouts still render
and reach preparation when only a sibling event digest is damaged. The queue
qualifies layout and operational mode in its owned transaction before the new
allowance preflight; compatibility paths do not acquire fallback history there.
The keeper stops at preparation without a native probe or launch.

PR2 outcome evidence adds `--pr2-run=allowance-race` (two synchronized workers,
twice), `allowance-states` (Held immediate cancellation, Running fence and finish,
exact prior dependency retention plus bounded delta, later source redelivery and
consumption, unaffected sibling), and the existing standalone native fixture:
`uv run --frozen --python 3.14 python -B -m unittest scripts.test_thread_startup_release.NativeTerminalSettlementTests.test_history_allowance_cannot_gate_original_proofs -v`.
The native test fakes backend observations using the established fixture; it
never runs a real probe or launch. Acceptance rollback observes the actual
mounted dispatcher's queue/owners, outbox and rows, and primes a real shared
journal copy which must be invalidated and recharged after rollback.

## Startup history accounting (#2027 part 1)

`WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --s6b=history_reads`
uses the same generator for 25 finished runs, checks default and startup complete
reads, and checks that compatibility writer/cancellation accounting stays cumulative.
It also checks read-only cutover status, schema validation, installed ownership,
naming refresh, typed exhaustion through identity diagnostics and legacy
authority escalation, cumulative request/recovery/downgrade limits and refusal
of a damaged install event on the disposable fixture.
`--s6b=history_rows` reads four genuinely admitted/cancelled runs on an existing
8000-row caller ledger in default/startup modes, repeats bounded metadata beyond
8192 cumulative transient rows, preserves incoming credit, and verifies the
retained native-row cap plus nested/sticky exhaustion on both existing ledgers.
The fresh fixture accounts for 50 sequential identities, four decision
candidates, four source rereads and four completion audits. The caller
finishes at 8112 rows. `--s6b=history_ledger` compares default and selected
decision traversal, including nested keys and values at 512 and 513
characters, and checks cumulative exhaustion alongside retained
row and byte charges.

Use the existing private schema-shell selector:

```bash
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --s6b=history_accounting
```

The default generates four finished single-visit generic runs through the real
admission and cancellation writers, with original result and completion audit.
`WORKFLOW_HISTORY_STARTS=25` or `100` emits the 4/25/100 curve of the reader's
actual byte/work/row/SQL ledgers and wall time. These pristine cancellations are
smaller than a real 74-row/5499-step multi-visit run; report that limitation.
`WORKFLOW_HISTORY_ORG` selects a synthetic org slug. `WORKFLOW_HISTORY_EXPORT`
exports the synthetic database only to a new file under task TMPDIR using the
SQLite backup API. No listener, provider or live home is used. Long selections
use the jobs boundary; no full schema matrix or live workflow start is implied.

The serial default (`bash scripts/test-workflow-schema-load.sh` with no
arguments) self-provisions the fixture when `WORKFLOW_HISTORY_DAMAGE` is unset:
`history_accounting` generates 100 finished runs and exports a fresh synthetic
database inside the runner's private temporary directory under TMPDIR. It then
sets `WORKFLOW_HISTORY_DAMAGE` for the later `history_damage` and `history_limits`
cases. The temporary directory is cleaned up when the runner exits. The automatic
provisioning temporarily overrides `WORKFLOW_HISTORY_STARTS` and
`WORKFLOW_HISTORY_EXPORT` for that accounting case; its `CASE_SECONDS` output
includes generation and export time. Explicit selectors (including `--s6b=all`)
keep their existing fixture requirements, and a caller-supplied
`WORKFLOW_HISTORY_DAMAGE` is used unchanged by the direct harness. The
[goal-end pass](#goal-end-workflow-schema-pass) sets both export and damage paths to the
same fresh private file for its single S6b process.

To append the generated history to an existing read-only-backup copy, supply
`WORKFLOW_HISTORY_ORG=happyranch` and `WORKFLOW_HISTORY_OVERLAY=/absolute/task/tmp/copy.db`.
The overlay accepts only a resolved existing file below the current task TMPDIR,
uses new synthetic native INTEGER IDs above 1e9, and refuses differing primary-key
collisions. It appends only the selected new tasks/results/audits, ownership/Pause
rows and referenced sequential rows; it never replaces existing rows. Curves are
measured at 4, 25 and 100 additions on that same copy. Obtain the original copy
with SQLite backup from a `mode=ro` source, and delete private copies after use.
No live path, listener, daemon restart or process signal is authorized.

`--s6b=history_damage` with `WORKFLOW_HISTORY_DAMAGE` pointing to an exported
100-run synthetic database exercises corrupt, mismatched, duplicate-key and
oversized decisions/audits/sequential JSON at positions 0/50/99. Each mutation
is inside a rolled-back savepoint; sequential guards are restored before reads.
`--s6b=history_limits` on that file checks both retained callers' typed byte, row
and deadline refusals, plus unchanged nominal 0–4-run cancellation reservations.
`--s6b=history_ledger` is the short sticky-exhaustion/settlement selector.
These are supplemental reader observations; they do not establish baseline
cause parity for every damaged case or full runtime admission/cancel acceptance.

## PR3 D38 light startup

Use `WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh`
with `--pr3=startup_light`, `startup_corruption`, `startup_registration`,
`startup_cost`, or `startup_compatibility_old_layout`,
`startup_compatibility_engine1`, `startup_compatibility_retained_owner`,
`startup_compatibility_unsupported`. These exercise real private cold loads,
distinct schema/complete results, supported untouched owner damage (attach,
act-local refusal and durable audit), pending registration, all four compatibility
triggers and actual bytes/rows/work/SQL as finished/unfinished history grows.
The unchanged complete-reader/freshness/corruption selectors remain supported;
the actual eligible-load count assertions now require eight schema reads and
zero full/FK reads (D38). Classic compatibility retains the nine complete seams.
The public complete-reader comparison explicitly uses `settle_records=False`,
matching the cumulative non-load path even when `schema_only=True`.
No cap/reservation change or new execution venue is introduced.
`--pr3=audit_attach` checks one asynchronous bounded report-only handoff per
real light load, duplicate suppression, daily-date independence and failure
containment. It also observes exactly one INFO `workflow_logical_audit_attached`
after the task is registered. This means successful report-only scheduling,
not completed audit coverage. The lifespan shutdown keeper above observes
`workflow_integrity_monitor_closed cleared=True` after the monitor's close
returns, before database close. The copy harness separately binds
these events to per-object validation, actual scheduling and settled final
shutdown. Every attempt also requires independent positive logical work on
the same build, including when both authentic boots prove zero owed. See
[protected-core evidence](../agent-guides/protected-core.md).
Its direct callers retain `--pr3=audit_cadence`, `--daily-integrity`
and startup-isolation post_load/main_restore. Audit predicates/checkpoint format
are unchanged by this scheduling hook.

## PR3 D34 focused list/detail views

Use Python3.14 in the existing private schema/ASGI venue:
`WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --pr3=views`.
For short focused runs select `--pr3=views_cursor`, `views_boundary`,
`views_cost`, or `views_compatibility` individually. The boundary uses 33 real
finished admissions, checks 32/33, cursor replay, fresh inserts and act-local damage.
Cost observes all existing meters on nonempty org/task pages and detail as
same-source finished/unfinished history grows; no EXPLAIN-only cost claim.
Compatibility also runs with `--pr2-classic --pr3=views_compatibility`.
Direct callers retain `--s7a=plural_links`, `task_scoped_data`, `task_empty`,
`task_absent`, `task_corruption`, `task_unrelated`, `history_label`, `unavailable`.
D38 renews only the reverse-ownership route assertion: an unrelated task's claim
is audit/complete-reader work; the selected corrupt task and complete scoped
reader still refuse. No test is retired or skipped by this change.

Browser paging uses the existing ordinary-build runner, not retired Vitest:
export the optional absolute `WORKFLOW_VIEW_BROWSER_FIXTURE` on `views_boundary`,
and `WORKFLOW_SETUP_BROWSER_FIXTURE` on `--setup-admission=first_save`; combine
the former under the latter's `paging` member. After `npm ci`,
`npm run build:local -- --outDir ABS_DIST` in web, run
`node scripts/w4a-browser-evidence.mjs --slice workflow-setup --workflow-fixture ABS_JSON --workflow-case W08-en-390 --dist ABS_DIST --out ABS_OUTPUT --head SHA`.
Substitute `W08-en-1440`, `W08-zh-CN-390`, `W08-zh-CN-1440`; each covers both
Runs and task-banner first/last/denied states, restart, reachable controls and
late prior-org response rejection. API fixtures are synthetic; schema cases own
authentication/persistence. No live daemon/org, new test venue, dependency or CI
trigger. Founder msg598/msg605: changed-area selectors/direct callers and both
hosted lints only; no accumulated/full-schema/100k/per-PR QA campaign.

PR3 D35 continuation uses the existing private schema/ASGI venue:
`WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --pr3=source_continuation`.
It covers current SID/CLI audience, unchanged Founder-only task list, no-write
traces, empty-page unfinished truth, addressed membership damage and the actual
packaged CLI transport's bounded strict response parsing. Existing
`--pr2-run=source-pages` keeps its notification/delivery/consumption assertions
and adds all delivered members plus the 32/33 background-header boundary. The
33-header input changes only displayed projections of real finished rows in a
private backed-up fixture; it does not claim 33 starts passed the retained cap.
`--pr2-run=source-unfinished` measures actual ledgers for the independent indexed
fact at 1/2/3 admitted live and 1/2/40 finished runs.

`WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --pr3=publication`
checks32 Held/executing non-candidates before two real pending candidates,
restart/wrap, one candidate refusal and a native task change before the original
exact enqueue gate. The32 non-candidates are projection-only private fixtures,
not34 admitted live runs. Actual publication-page ledger totals are measured
with a nonempty fixed page as real same-source finished0/4/12 and additional
unfinished0/1/2 runs grow before its cursor. Source prompts/facts retain their
focused selectors; full-stack/100k evidence remains final QA. The formal model
and pinned TLC recipe are in `docs/specs/formal/task-lifecycle/README.md`.

D39's `WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --pr3=cancellation_tail`
uses32 projection-only non-candidates and two real admitted/fenced runs with
original private closure proofs. It checks the32/33 page, positive @2 absence of
retained returns, independent first finish, later digest-refusal rollback/proof
custody and eventual retry. The existing retained selectors
`--returned-storage=marker_read_unavailable`, `selected_scope`, `discovery_budget`
keep their assertions. New `--returned-storage=two_return_isolation` builds two
real validated retained returns with namespaced inputs in the existing fixture,
keeps the first leaf refusal, observes both selected validations plus the native
parent seam, and requires the later parent wake without workflow DML. No retired
suite, new test venue, admission-cap patch or per-PR QA is introduced.

D41's `--s6b=targeted_discovery_cost` retains finished-history sizes 0/4/12
and unfinished counts 1/2. Point/member/single-run rows, work and SQL remain
exactly equal. Consumed bytes allow only the RUN-label digit-width difference
at the existing task-brief reads: 225 bytes per extra digit for point/single-run,
50 for member capture. Pre-label production is flat; the 20-byte RUN-1 header
accounts for exactly 4,500/1,000/4,500 additional bytes. Source expansion remains
exactly equal at each unfinished count; total source cost includes native history.

D42 old-layout cancellation uses the existing private S6b venue:
`WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --s6b=targeted_old_layout`.
It admits real source-wait-set runs on F storage without the pending suffix,
checks point, member, source point and source-root cascade cancellation, and
retains the finished-displaced-carrier refusal. Optional `WORKFLOW_CANCEL_BASE`
points to an archived PR-base `sequential_cancel_selection.py` under task TMPDIR;
the same fixture then compares canonical selection/refusal bytes with that
production selector and the public refusal body. Export the archived file with
`git show 992d5623:runtime/workflows/sequential_cancel_selection.py > "$TMPDIR/cancel_selection_base.py"`
and set `WORKFLOW_CANCEL_BASE="$TMPDIR/cancel_selection_base.py"` for the selector.
No migration or installed-org DDL is used.

Member-capture byte and row-change assertions in the old-layout, parity and cost
cases bracket capture inside the admission writer. The writer's separate
publication-lease INSERT/DELETE can retain deleted token bytes when SQLite's
`secure_delete` default is OFF; those writes are not capture. No bytes are masked,
and `total_changes` also rejects writes that leave the same row values. The
displaced-carrier refusal cases compare exact bytes around the real business
transaction, including rollback of its publication lease. Both the current
and optional archived selector retain the same HTTP refusal assertions.
The `--org-access-profile` attachment boundary case awaits the original thread-file
lifecycle task before successful removal; active readers still refuse removal.

The focused `--start-context=unavailable_causes` keeper retains the real HTTP200
`sequential_storage_unavailable` oracle. Its absent-storage fixture removes named
sequential indexes on native tables as well as sequential tables/views/triggers;
the intermediate partial layout still returns409 `sequential_history_unverified`.
This is test input construction only, with exact inventory restoration unchanged.
## Focused visit job cases

Run each finite private schema selection independently:

```bash
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --visit-jobs=V01
```

Substitute one literal V01–V25 selector, including the separate V13a/b/c,
V16a/b/c/d, V22dup/stop and V24a/b/c cases. The separate V21failure,
V21failure-rotated, V21failure-cancel and V21failure-rotated-cancel selectors
exercise authentic native FAILURE after an accepted wait, on initial and rotated
SIDs, through causal Hold or running cancellation. They require original
terminal/outer proofs, job drain and no node result or visit resumption.
Dispatch occurs before aggregate
fixtures. There is no visit-jobs=all. Keep each focused check under about one
minute. The ordinary initiator runs the [goal-end pass](#goal-end-workflow-schema-pass)
once on merged main. Retired Python/Web units are NOT RUN, general integration
is SKIPPED under THR-243 seq42, and Product E2E is NOT RUN for this branch.

Run each [VisitJobWait TLC configuration](../specs/formal/job-settlement/README.md#visit-job-waits)
separately with the pinned preavailable jar and distinct metadir. Formal results
are review evidence, never a new CI gate. The protected sequential_settlement.py
edit also requires V28: exact reviewed head on an isolated founder-machine
runtime copy, unfinished session, all orgs loaded, admission <=60 s, no event-loop
gap >2 s, one thread reply and one task launch. Workflow QA returns the planned
V28 BLOCK after short checks are green; ordinary independent QA supplies that
head-bound evidence before the same-head workflow verdict. No live restart is
authorized. Required hosted checks remain Source Boundary Lint and Web Lint
(Node 24), plus independent review/QA and guarded manager merge.

## Workflow counter task IDs (THR-336)

Use the existing private schema-load venue with Python 3.12 or 3.14:

```bash
WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --sequential=allocation
WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --sequential=allocation_race
WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --sequential=retained_ids
WORKFLOW_SCHEMA_PYTHON=3.12 bash scripts/test-workflow-schema-load.sh --sequential=scratch
```

These observe atomic batch and successor counter allocation, start/advance
replay, an interleaved ordinary task on a second SQLite connection, retained
legacy-ID history/validation, and scratch/report coverage of numeric IDs plus
all four old `TASK-SEQ-*` forms. Existing start2 rollback/replay and `successor` native
launch cases retain their distinct boundaries. Only focused cases run per PR;
no full suite, live DB, deployment, retired unit lane or Product E2E is implied.


### THR-407 isolated cleanup input checks

Use the existing focused, no-daemon venue:
`python -B -m unittest scripts.test_task_list_census -v`.
It creates a temporary runtime/SQLite fixture, drives the real task/deadline
routes through ASGI and the real CLI through that transport, and uses owned
synthetic child processes to check all executor communicate boundaries. It
checks persisted timing before communicate, conservative expiry with observation
latency, distinct attempts, reader refusals, full/default output parity, large
brief byte savings and complete paging with fail-closed damaged pages. This is
a manual focused check; no required CI check, build, Product E2E trigger or
retired Python unit suite is added. It starts no daemon/provider or cleanup.

### Active agent enrollment (THR-423)

`uv run --frozen python -B -m scripts.test_agent_enrollment` uses the existing
standalone synthetic-org ASGI/SQLite fixture, without daemon lifespan or provider
launches. It observes manager own-team refusal, active roster/identity publication,
removed approve/reject routes and retained setup failure with duplicate refusal.
Separate private Git cases exercise ordered init events and CLI output,
fast-forward and divergence, offline repair, invalid readiness, manager
enrollment and add after save. They compare returned failures with escaping
errors, check actual workspace inputs and reopen SQLite to match each live
writer to its active and terminal audit rows.
It is separate from the retired Python unit suite and the skipped integration suite.

`uv run --frozen python -B -m scripts.test_legacy_agent_promotion` drives the
offline operator entry point on a temp runtime. It observes default dry-run,
explicit apply, rollback for bootstrap/repository/directory setup failure,
real Claude settings from staged active allow-rules, idempotent rerun, and native
daemon-home/org-lock refusal. All credentials and definitions are synthetic.

## Task-detail workflow grouping (THR-336 PR A)

The existing `--s7a=task_scoped_data` private ASGI/SQLite case also checks the
additive task GET classification, source/step/carrier mapping, unchanged native
parent/status/recall, null classification refusal, bearer refusal and no writes.
Run it with Python 3.14 through `scripts/test-workflow-schema-load.sh`.
The OpenAPI summary additionally pins `workflow_presentation`'s six fields.

The existing ordinary-bundle CDP runner supports `--slice workflow-setup`
`--workflow-case W09-en-390-light` (grouping, all attempts, held/breadcrumb,
legacy ABI/long ID, retained @1 business/repository hold translations and recorded
recovery restrictions, loading/denied/unavailable plain fallback, focus and no writes)
and `W10-en-390-light` (queued/executing/finishing, cancelling/cancelled,
completed/failed, loop-back, initiator finished and Task Pause). Substitute
`zh-CN`, `1440` and `dark` independently. Use the existing first_save exported
`--workflow-fixture`, `--dist`, `--out`, and exact `--head` arguments. Chrome
profiles remain under task TMPDIR; on long Linux TMPDIR paths, `--chrome-temp`
may name a fresh private short socket-only directory under `/tmp`.
The browser fixture's run states are controlled response stimuli, not native
admissions or a private-daemon QA verdict. W08 retains run-list paging and now
checks task detail collecting all 33 runs, later-page refusal, Retry restart and
late prior-org response rejection. Its paging export still needs combining with
the first_save export as documented above. No CI trigger/check or retired suite
is added. Full private-daemon state/theme/locale/device acceptance remains QA.

### Disposable org-fence helper cleanup

Run the focused process fixture with
`PYTHONPATH=$PWD uv run --frozen pytest scripts/test_org_fence_cleanup.py -q -s`.
It uses private roots below pytest's TMPDIR, records only its own guardian PGIDs,
and checks normal, failed, SIGTERM and SIGKILL runner exits. Linux /proc supplies
PPID/PGID/cwd evidence; macOS process cleanup needs separate verification.
This adds no required check and runs no general integration or Product E2E.

The root pytest session fixture, shared `scripts.test_agent_retirement.fixture`
(for standalone callers), and schema-load shell install the same test-only
launcher. Normal teardown stops only recorded invocation-owned groups; the
launcher observes parent loss independently of stdin to cover runner timeouts
and SIGKILL. It runs the real guardian script/handshake and preserves EOF HOLD
while the parent lives. Production and daily E2E do not use it. The existing
`WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --org-access-guardian`
selection retains positive-close and EOF-HOLD assertions and lets the test
watcher reap its sleep descendant during teardown. No production release rule,
CI trigger or required check changes.

## Linux job scope focused checks

`uv run --frozen python -B -m unittest scripts.test_job_guardian.JobScopeTests -v`
runs disposable user scopes, setsid descendants, real duplicate fence-fd ordering,
unreadable-cgroup refusal, explicit backend-unavailable fallback and launcher-loss/
retained-recovery checks. It uses temporary synthetic orgs and test-owned
subreaper cleanup; run outside a PID sandbox that cannot observe its own native
scope. It changes no host config and signals only its own fixtures.

For standalone Stop checks, use a fresh offline Linux container with private
PID and network namespaces, its own `/proc`, subreaper support, private temporary
homes and a read-only checkout prepared with `uv sync --frozen`. Run in order
with offline uv. The synthetic ASGI clients use no listener or daemon lifespan.

```bash
uv run --frozen python -B -m unittest scripts.test_task_pause_jobs -v
uv run --frozen python -B -m unittest scripts.test_job_receipts -v
uv run --frozen python -B -m unittest \
  scripts.test_job_guardian.RetainedJobStopTests.test_manager_retained_stop \
  scripts.test_job_guardian.RetainedJobStopTests.test_dead_group_stop_terminalizes_and_wakes_owner \
  scripts.test_job_guardian.RetainedJobStopTests.test_alive_group_stop_refuses_without_signalling \
  scripts.test_job_guardian.RetainedJobStopTests.test_dead_leader_surviving_member_refuses \
  scripts.test_job_guardian.RetainedJobStopTests.test_missing_invalid_identity_and_unavailable_fence_refuse \
  scripts.test_job_guardian.RetainedJobStopTests.test_reused_pid_needs_empty_group_and_observed_fence \
  scripts.test_job_guardian.RetainedJobStopTests.test_final_proof_recheck_and_audit_rollback \
  scripts.test_job_guardian.RetainedJobStopTests.test_prior_boot_and_concurrent_stop_single_terminal \
  scripts.test_job_guardian.RetainedJobStopTests.test_audit_selector_and_auth -v
```

These selections exercise manager, owner and founder Stop, child delivery,
receipts and retained process proofs. The Pause fixture uses OPTION A pgid/sid
and Darwin observations with the Linux scope backend unavailable. Only
`JobScopeTests` above exercises healthy Linux scope closure. Selecting the
entire guardian module would also run scope and lifespan recovery checks.
These focused checks do not start a daemon or run the retired unit suite,
general integration or Product E2E. Protected-core restart-on-copy QA is still
a separate independent gate. The job-scope TLA+ model uses the existing pinned
TLC venue in `docs/specs/formal/job-settlement/README.md`.

### Workflow authoring storage

Use the private Python 3.14 workflow venue. Each selector runs independently
with synthetic orgs and no live daemon. The layout and migration cases also
open historical copies. The writer uses separate SQLite connections.

```sh
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --s7a=author_layout
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --s7a=author_migration
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --s7a=author_rowids
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --s7a=author_register
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --s7a=author_guards
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --s7a=author_pins
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --s7a=author_writer
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --s7a=author_routes
```

The [transaction model](../specs/formal/workflow-authoring/README.md) is
review evidence. These cases add no required CI checks.

### Workflow authoring documents and original receipts

Use `WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --start2=author_agent`
for team-manager creation, refusal and rollback, CLI delivery, receipt bytes,
document parity, name isolation, admission and a run with one return.

These focused isolated cases cover the compiler, HTTP, integrity and
custom admission boundary respectively. Integrity covers 128 successive Saves
and another 32 on a second definition for both 1×1 and 16×7 graphs. It checks
the package GET after each Save, complete and startup reads, paged audits
and retained-byte exhaustion with longer responsibilities.
Node cases use deferred responses and controlled storage. Use the existing
workflow-setup browser runner with the `--setup-admission=first_save`
export, ordinary local build and `--workflow-case D08,D09,D10` for the two-tab
refusal, localized no-send alerts and delayed receipt after a newer conflict.
Editor evidence remains separate.

```sh
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --start2=author_abi
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --start2=author_api
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --start2=author_integrity
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --start2=author_phase
node --experimental-transform-types --test web/scripts/workflow-drafts.test.mjs
```

### Saved workflow list

The focused `--s7a=author_routes` case above uses released, no-start
fixtures. It pairs SQLite READ observations with the locked statement
trace, checks paginated results across storage layouts and verifies that
the complete reader still rejects unrelated history damage. It also moves
one retirement at a time to a different identity while keeping the definition
ID intact. The original and wrongly named pages must both refuse the read.
The same case moves a current settings generation off its identity on the
first and later pages, keeping the definition ID and receipt. It separately
checks a superseded caps save. Rollback restores the exact visible rows
and cursors. Run the full case as a durable job. The separate settings GET
is a positive control.

Use the existing workflow-setup browser runner with the ordinary local
build and private `first_save` settings export. The list cases supply their
own authoring responses. No run-history export is needed.

```sh
WORKFLOW_SCHEMA_PYTHON=3.14 WORKFLOW_SETUP_BROWSER_FIXTURE="$TMPDIR/setup.json" bash scripts/test-workflow-schema-load.sh --setup-admission=first_save
node web/scripts/w4a-browser-evidence.mjs --slice workflow-setup --workflow-fixture "$TMPDIR/setup.json" --workflow-case List-held --dist ABS_LOCAL_DIST --out ABS_CASE_OUTPUT --head SOURCE_SHA
```

Run each selector separately with a new output directory. On long Linux
paths use `--chrome-temp` with a short, exclusive private socket directory.
Use `List-time` for the fixed two-second comparison, `List-held` for the
independently held continuation, `List-refresh` for failures and restarts,
`List-layout` for bilingual states and `List-actions` for row controls.
Controlled write cases are `List-create`, `List-save`, `List-delete`,
`List-recovery`, `List-conflict`, `List-original` and `List-floor`.
`List-delete` checks a stale refusal on the sender and on Check status
opened from the journal or a row after Retry. It exercises both orders
of a second page failure and the refusal, then clicks Back to Workflows.
It also closes a failed detail check or a `retired` refusal on both a
preview and a complete list. It checks the new page-one request, current
actions and creation grant after delivering the obsolete continuation.
`List-recovery` covers same-tab Refresh, replacement during a Delete,
reopening after a lost reply and duplicate receipts. It also holds the
first receipt's refresh during another Delete, checks the same dialog
and both Web Locks, then exercises Cancel or a stale refusal and Back.
It delivers the other detail during the gap and after the row returns,
checks failed reads through Close, and follows Cancel and Escape through
focus restoration and the next Tab. Changed targets, lost actions, denial,
departure and local draft or alias changes must allow no stale send.
`List-refresh`, `List-delete` and `List-recovery` also take the test tab
offline in Chrome before Refresh, before Close or while the first receipt
waits for the journal lock. Check the paused list before reconnecting.
Neither the previous success nor a held continuation may expose rows
or actions. A second confirmation keeps its draft and both locks but
stays disabled until the same eligible target returns.
`List-conflict` checks the request log
on tab return, including with a held continuation, and on reconnect.
The existing D04 read-only checks remain separate.

### Custom start and retirement

Use each focused selector independently with a disposable org. The closure
case uses synthetic native observations and the actual workflow writers.
The size case isolates serializer and storage limits from reachable paths.

```sh
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --start2=p4_retire
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --start2=p4_legacy
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --start2=p4_index
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --start2=p4_damage
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --start2=p4_batch
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --start2=p4_sizes
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --start2=p4_edges
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --start2=p4_history
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --start2=p4_limit
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --start2=p4_explicit
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --start2=p4_counters
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --start2=p4_source
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --start2=p4_budget
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --start2=p4_max
WORKFLOW_SCHEMA_PYTHON=3.14 bash scripts/test-workflow-schema-load.sh --start2=p4_closure
```

## Manual identity-rename v1 support

Only an authorized, serialized qualification after independent approval may use
this branch selection. Confirm the reviewed head and available allocation first.
Do not dispatch from a workflow visit or retry an uncertain start.

```bash
gh workflow run attachment-focused-qa.yml --repo t-benze/happyranch --ref REVIEWED_BRANCH -f selection=identity-rename -f expected_sha=FULL_HEAD_SHA
```

The sole running job must be **Identity rename v1** on a disposable GitHub
Ubuntu 24.04 X64 runner, attempt 1. Check the API run, jobs (other jobs must
be skipped), branch, event SHA, workflow revision, runner and job IDs against
`admission.json`. Stop on selector refusal or drift. Keep the original run ID.
The manual job does not change required checks or authorize a product rollout.

From a clean support checkout with uv available, the finite command below
runs the parent's interpreter probe offline in a temporary directory. It checks
sorted and reordered JSON amid other output and rejects missing, duplicate,
malformed or mismatched observations. It also exercises synthetic stop, digest,
combined error, listing and authenticated partial disposal cuts with file
stand-ins. It starts no daemon and cannot prove hosted cleanup.

```bash
python3 -B tests/helpers/identity_rename/controls.py
```

The driver streams the depth-one Git objects and pinned uv into two bounded
tmpfs volumes. Setup alone downloads frozen dependencies and builds the SPA.
It uses the image's existing tools without an extra /usr copy. No desktop
or browser coverage is claimed. Offline work runs only
`tests/integration/test_identity_rename_delivery.py::test_v1_source` then
`::test_v1_reader`, each through a fresh integration parent with real platform
selection. Each bounded log must contain exactly one interpreter observation
matching the source, revision, resolved executable, SHA-256, environment prefix
and full Python version. The private runtime and canonical store travel together.
The source consumes range 1, queues 2–3, and closes. The reader verifies the
sealed tree and working copy before opening, checks v1, consumes 2–3 and
restarts at idle.
Only deterministic registered stubs may reach the pinned CLI.

All stages share 1,620 seconds from job start, including 120 reserved for
cleanup. Acquisition, init, preparation and both parents together have ceilings
of 120, 60, 600 and 780 seconds respectively. Require the full work window
before launch. Check cgroup, exit, memory and space receipts. Scratch is
4 GiB/200,000 inodes and evidence 192 MiB/10,000. Work files are limited to
8 MiB each and the final export to 256 MiB/14,000 entries.

Authenticate the downloaded archive digest against Actions metadata before
extracting into a fresh private directory outside the clean reviewed checkout.
Reject duplicate, unsafe, hidden or additional entries. For a successful run use

```bash
python3 -B tests/helpers/identity_rename/hosted.py verify ABSOLUTE_EXTRACTED_DIRECTORY FULL_HEAD_SHA RUN_ID
```

Check both JUnit projections, parent order, hashed callbacks, acknowledged
ranges, exhausted queue and closure independently. Only projections and hashes
leave scratch. A nonzero work result remains failed after verified partial
export and disposal. For any uncertain stop, export or absence, inspect
`operation.json` for the first error, later errors, stage, exact IDs, names,
last verified removals and original expiry. Report unresolved resources to
engineering management. Never infer absence from an inspect error, remove
dependent storage on uncertainty, extend expiry or assume tmpfs survival.
No temporary host scripts are generated. Missing receipts or a partial upload
leave qualification incomplete.

## Private Sub-threads history and input

From a guarded checkout after `uv sync --frozen`, use a fresh task-private
temporary directory and the frozen interpreter. No daemon lifespan, listener,
provider, browser or integration suite runs here.

```sh
env -i HOME="$TMPDIR" TMPDIR="$TMPDIR" PATH="$PWD/.venv/bin:/usr/bin:/bin" .venv/bin/python -B -m pytest scripts/test_subthread_input.py -q --tb=short -p no:cacheprovider
```

This exercises the [private read contract](../specs/2026-12-22-subthreads.md)
including a real ordinary parent queue and decline with synthetic provider I/O.

For the disconnected Start writer, use the same isolated fixture. This
covers disposable installation, contention, retry, closure and recovery
of receipts. It checks both indexed neighbors, deletion gaps, concurrent
writers, independent prefix bounds and required audit exhaustion. Allow
time for separate database fixtures and two reopens. The [finite model](../specs/formal/subthread-intent/README.md)
checks schedules separately. Neither establishes installed compatibility
or live access.

In `test_damaged_interval`, keep the synthetic source separate from the
trial file. Check the damaged gap before probing the missing key. Exercise
both insertion orders, independent durable reads and fresh commits in
intact gaps. With orphaned dependents, close the original owner and expect
two failed acquisitions at foreign-key validation. Use separate files with
clean foreign keys to check two successful reopens and initialization
without repair. Never disable enforcement on a service connection.

```sh
env -i HOME="$TMPDIR" TMPDIR="$TMPDIR" PATH="$PWD/.venv/bin:/usr/bin:/bin" .venv/bin/python -B -m pytest scripts/test_subthread_intent.py -q --tb=short -p no:cacheprovider
```

The adjacent logical-turn checks use real reviewed Starts, supplied
synthetic authority and closure, the private renderer and final parser,
independent SQLite writers and committed readback. No process is launched
by a reservation. Use the same isolated environment. Allow time for
contention, selective loss and repeated physical reopens. Run the module
in two groups because the handoff cases hold a daemon lock until process
exit. Start with the logical-turn cases.

```sh
env -i HOME="$TMPDIR" TMPDIR="$TMPDIR" PATH="$PWD/.venv/bin:/usr/bin:/bin" .venv/bin/python -B -m pytest scripts/test_subthread_turns.py -k 'not test_received_final and not test_selected_stop and not test_inspection' -q --tb=short -p no:cacheprovider
```

The second group includes each parameter of `test_received_final`,
the separate `test_selected_stop` control and the `test_inspection` cases.
Use Linux anonymous pipes,
frozen offline dependencies, fresh task-private temporary and HOME paths,
and no provider, route, shared connection tracing or global fault patch.

Select one authorized full pytest node ID per invocation. Run the whole
block in a fresh shell for every case. Set the mask before creating
anything. Environment clearing preserves the inherited mask.

```sh
umask 0077
[ "$(umask)" = 0077 ] || exit 1
node='scripts/test_subthread_turns.py::test_inspection[siblings]'
run=$(mktemp -d "$TMPDIR/turn.XXXXXXXX") || exit 1
mkdir -m 700 "$run/home" "$run/daemon" "$run/cache" "$run/tmp" || exit 1
for dir in "$run" "$run/home" "$run/daemon" "$run/cache" "$run/tmp"; do
    [ "$(realpath -e "$dir")" = "$dir" ] && [ "$(stat -c '%u:%a' "$dir")" = "$(id -u):700" ] || exit 1
done
env -i HOME="$run/home" HAPPYRANCH_DAEMON_HOME="$run/daemon" XDG_CACHE_HOME="$run/cache" TMPDIR="$run/tmp" PATH="$PWD/.venv/bin:/usr/bin:/bin" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python -B -m pytest -p pytest_asyncio.plugin -p no:cacheprovider --assert=plain -s -q --tb=short "$node"
```

For inspection use `uv sync --frozen --offline` and the node above with
one of `siblings`, `outcomes`, `controls`, `damage` or `expiry`. These cases
check the two caller orders, frozen sibling contents and citations, counts
and failures, opaque refusals, regrant and distinct work and control ends.
Each creates and checks private parents explicitly and compares complete
typed images under exclusion. Stopped inspection is covered only by source
and the [finite schedules](../specs/formal/subthread-intent/README.md#private-inspection).

For example, the received-final node
`scripts/test_subthread_turns.py::test_received_final[12-coalesced-late]`
uses the same isolation. The received-final fixture checks both exclusion positions and the ordered incoming
pages, byte-exact stored finals, cited writer ID, independent logical
retirement, two keyed reads and typed store complements. A held sibling
receipt and a held result delivered after selected Stop have independent
controls. Both Stop writers face a full pipe with live work, exact pre-cut
bytes plus the queued prefix through raw EOF, a progressing sibling and
a matched live full frame. Repeat the saved, full-pipe, drained direct
consumption and separate whole-delivery orders with both failure and a
distinctive supplied result. Check the outstanding packet on both sides
of rejection. A saved reading after a winner keeps unused ends with its
caller. Check alternate writers, control-only captures, copied cell
refusal and independent control after work expiry.

Run each selected node in its own process with fresh private paths.
Compare matched publication with loss after writer disposal and at the
last owner check. Both losses retain the same dormant claim through
reacquisition and original Stop. Distinguish actual success withheld at
the caller and overflow. Occupied and expired first admission retire original
ends before outer teardown. A duplicate leaves the admitted owner able to
complete and deliver the bound receipt. The seed checks wake ordering,
invocation linkage and the exact consumption stamp.

In the overflow case distinguish retained v2 custody after resolution
from a pending sender. Reject that stale cell, then Stop the nonpending
v3 through independent control. On a full response pipe, buffer-idle
keeps work and exchange live past ten seconds. Buffer-input queues an
unsolicited response before drain. Both require only the prior lines
and exact queued prefix to EOF, retired pipes, no receipt and unchanged
pending v2. Compare the matched timely full frame. Buffer-expiry crosses
the work end alone. Buffer-grant crosses the original monotonic grant
with a longer exchange and live wall time. Both retain the v2 image.
Coalesced-late and coalesced-live send the first RPC and a permissible
notification in one pipe write. Check zero unread bytes at the accepted
call, measure owner latency, then require no page entry or response
after idle expiry versus a complete timely delivery. These cuts do not
locate expiry across the last poll or between a sample and a syscall. See the
[finite release and disposal checks](../specs/formal/subthread-intent/README.md)
for those abstract schedules.

An unchanged committed image establishes the observed durable boundary.
Review both original SQL deadlines after disposal and the second through
acceptance. The first protected statement on either handle, tentative SQL
rollback, native commit/disposal uncertainty, forced competition in the
consume-to-writer gap and separately localized native overruns including
the final callback remain **PROOF NOT RUN**.

For the private duplex exchange and ordinary prompt controls, use the same
isolated environment. These commands are focused developer checks only.

```sh
env -i HOME="$TMPDIR" TMPDIR="$TMPDIR" PATH="$PWD/.venv/bin:/usr/bin:/bin" .venv/bin/python -B -m pytest scripts/test_subthread_exchange.py -q --tb=short -p no:cacheprovider -k 'projection or large or prompt'
env -i HOME="$TMPDIR" TMPDIR="$TMPDIR" PATH="$PWD/.venv/bin:/usr/bin:/bin" .venv/bin/python -B -m pytest scripts/test_subthread_exchange.py -q --tb=short -p no:cacheprovider -k 'not projection and not large and not prompt'
env -i HOME="$TMPDIR" TMPDIR="$TMPDIR" PATH="$PWD/.venv/bin:/usr/bin:/bin" .venv/bin/python -B -m pytest scripts/test_thread_prompt_size.py -q --tb=short -p no:cacheprovider
```

The deterministic in-process peer exchanges production frames on anonymous
pipes. The owner and provider are simulated. See the
[handoff and limits](../specs/2026-12-22-subthreads.md#private-stdio-handoff).
