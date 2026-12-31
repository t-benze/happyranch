# Runtime lifecycle, launch and preparation contracts

### Refused root escalations (THR-460)

[Completion admission and settlement](../orchestrator-contracts.md#founder-escalation-admission-and-settlement-thr-460)
distinguishes rejected escalation input from genuine omission. Provider exit,
dead-session startup, native closure proof and zombie expiry use the exact
task, agent, session and step. A handoff alone never releases host custody. A live producer, first zombie flag or unresolved Pause hold supplies
no close evidence. An interrupted unaccepted recovery retains its original
claim and deadline history. Only a winning handoff retires its claim and
preserves existing restart job cleanup.

The refusal audit ID links the committed runtime handoff to the exact
task, session and step. Restoring the Pause journal can mark that producer
settled even after a cut before its separate close. Unknown native execution
remains recorded. A current unanswered refusal on the first host launch
can close after proven death, including an ordinary worker or v2-bound
manager with host retry ordinal zero. The exact session start, journal
entry, binding and refusal must agree. Later attempts, results, recovery
claims and existing v2 attempts retain their own dispositions.

Startup and reaping distinguish a missing callback from an accepted
result with unreadable lists. The latter still owns the invocation.
Recheck its identity and contents before a linked diagnosis. Never
treat it as an omission or as valid terminal cleanup evidence.

If startup observes a live producer or a Pause hold, the periodic sweep on
that boot can revisit the refusal after release. Warm-up, stale heartbeat,
positive death, first flag and full TTL still apply. Recheck the task,
generation, unheld entry, absence of a winner and renewed death evidence
under the original writer. Exact native closure remains a separate source
of proof. Replacement or cancellation prevents the handoff. This grants
no native release, policy spend, retries or ordinary v2 death handling.

The startup reaper applies its stale follow-up rule to the pre-sweep
population. Fresh runnable follow-ups use the existing post-binding queue
publication and token deduplication. The durable invocation remains the
launch authority.

### D37 daily logical workflow audit

The existing integrity-monitor tick also invokes one bounded, supervised
report-only logical cycle for eligible @2 orgs. Its separate owner-only JSON
checkpoint resumes domain/run pages and retains unresolved ranges; a finding
commits through the existing audit writer before a bad range is skipped. Logical
failure never vetoes the physical monitor, workflow actions or org attachment.
There is no new configuration key. Each successful eligible light attachment
asynchronously schedules one bounded report-only `workflow_logical_audit.run_cycle`
attempt, independently of the daily date. See the
[staged audit contract](reusable-workflows.md#d37-logical-audit-pr3-staged-delivery)
for scheduling allowance, incomplete domains and checkpoint semantics.

### Outstanding host cleanup (#1944, slice 2)

`DaemonState.from_runtime` constructs one daemon-wide cleanup recovery owner and
latches inventory uncertainty before org startup sweeps or workers. Shipping
lifespan starts its due-now loop before worker admission; `close_all` joins its
original native/file operation before closing org databases. Cancellation or a
cancelled future is never the join proof. Recovery consumes no provider/host lease.

The supervisor commits native attempt ownership. Before Linux resolves its
parent, a durable `preparing` record binds the genuine owner and reserved unit.
An attribution refusal precedes all recovery-native I/O and creates no ownerless
measurement cause; the ordinary supervisor no-launch abandon still runs.
Linux first materializes only
its configured aggregate slice and positively reads back its parent identity and
actual ControlGroup; this prelaunch step never manipulates a session scope.
Unproven parent identity refuses launch with a recorded WHY. It proves the reserved exact
unit/path absent and durably arms, then launches and persists the verified live
binding before entering the body. Failed arming cannot launch. Finish/account/
receipt publication and original terminal bookkeeping still precede lease release.
Repository Git children carry the original `_RepoPreparationEvidence` separately
from their local validation callable. Arming revalidates its persisted native
binding and pending child request; it never invents a provider attempt.
Each independent cleanup/sampling cause retains its own generation. Fresh native
proof clears only covered generations through the scoped re-probe path.

The original finish owner publishes a backend exception once, even if Stop
and the running body both wait for the same result. A Linux task with a bound
target and matching hashed request may carry a version 1
`task_teardown_exception` or `task_teardown_survivors` cause beside its
existing admission cause. The former requires the original finish to raise
without a receipt. The latter requires a matching live identity in the final
incomplete observation and the receipt. A later probe cannot create either
cause. Measurement failure, missing data and the older `cleanup_exception`
category alone remain inconclusive. The native cause binds the request and
handle digest to that generation. It grants no signal, release or terminal
authority. Use a compatible reader while these records exist, since older
closed readers reject unknown causes and hold admission.

For a bound sequential task the failure cause can also carry its real
`task_id`. This routes recovery to the step's original binding. The
publisher compares the runtime, org database, principal, session, attempt,
request, record, original generation and target before acknowledging a
failure. Recovery reads the original cause before probing again. A later
quiescent sample cannot supersede that cause. Business publication runs
after releasing the cleanup I/O lock. The cancellation tail can recover
an acknowledged failure if the terminal transaction rolls back.

For a matching sequential clean finish, the native record retains the
original observation and a version 1 `task_clean` identity until retirement.
It binds the task, generation, request and handle. Verify the original
process checks, boot, unit and cgroup identity or verified absence. Only
the original bound finish can write this evidence. If org publication fails,
the supervisor transfers the record to recovery on return. Recovery retries
the original finish before advancing the generation. For a cancelling visit,
the publisher checks the committed clean finish and all remaining proof in
a second transaction before releasing the org database lock. A timely
observation survives delayed business settlement. If observation rolls back,
the next reader checks the actual time again. A fresh probe remains
necessary for recovery to release custody. The optional `binding_pending`
flag records an interrupted original org bind. Both extensions stay within
the 32 KiB record cap and require compatible readers.

If `HostCleanupRecovery.bind` fails, it retains the generation returned by
`note_measurement_failure("cleanup_binding_unavailable", cause_id=record_id)`.
After `finished` proves quiescence with complete remembered-identity coverage,
the original `returned` tail first successfully retires the record, then calls
`handle_successful_reprobe` for that record's cause and the saved bind generation.
This compare-clear reopens admission when no other obligation or cause remains;
a later generation of the same cause remains blocked. If post-commit native or
store proof fails after `finished` installs `retiring`, the supervisor raises a
newer publication cause. `returned` preserves the record and schedules recovery
instead of unlinking it with only the stale bind token. The cause stays
host-wide until recovery obtains fresh exact-target/store proof, then follows
the normal evidence-publication, retirement and generation-checked clear path.
A retirement exception clears nothing. An unclean finish also retains the cause
under recovery ownership.

Parent-resolution failure keeps the durable preparation scheduled. Only the
original supervisor terminal tail can persist `prelaunch_closed`, after positively
excluding launch and confirming its original abandon. Recovery retries parent
resolution within the existing bound and retires that no-launch obligation only
after fresh exact-unit/path absence. A missing/failed original abandon closure stays
blocked across reconstruction; daemon death or an empty live map is insufficient.
Before each fallible arming publication, recovery retains the exact candidate and
its predecessor. Readback reconciles a pending inode or an already replaced
generation; neither outcome discards the genuine original no-launch acknowledgement.
An acknowledged unbound armed generation can persist that closure while moving
to retiring. Fresh native absence is still required before retirement; failed
abandon or a missing acknowledgement stays blocked.

Outstanding records are all due immediately on construction/startup, and retry
forever with 1,2,5,10,30,60,60… second backoff. Only a fresh, complete quiescent
native observation with DB evidence still pending (cutoff capture or a task-history
page) caps that record's next retry at one second, including retirement revalidation.
Definitive refusals and live/unknown/incomplete native observations retain ordinary
backoff. Discovery advances beyond 64 entries,
retaining global uncertainty until a complete stable inventory; corrupt entries
do not hide later valid records. Live/unreadable/changed-generation targets retain
the daemon-wide block. Exact observation grants no authority to signal a replacement.

Discovery checks the owned daemon home (no group or other write) and private
0700 spool at open and normal exit. A changed name, identity, trust, spool
signature or publication epoch prevents proof. Register record obligations
before comparing the discovery generation. A failed comparison cannot authorize
task publication. Subsequent stable passes with continuous token absence can
progress. The [host recovery protocol](../../specs/2026-08-24-host-resource-concurrency.md)
defines pending age and diagnostic precedence. Warnings and Health cannot
clear a cause. Correcting the selected directory permits automatic revalidation
without restarting the daemon.

The record monotonically remembers every authenticated original/survivor
`(pid,start_identity)` within the existing process-check budget, including members
first seen on a later retry. Each retry checks those identities even outside the
now-empty scope. Earlier authenticated identities travel in finish's survivor
checks even if its final unit query fails or sees a replacement; recovery retains
those identities and incomplete coverage monotonically. Membership from that
unmatched final sample supplies no new identities. A live or unreadable remembered
process blocks both companion publication and cause retirement; only fresh absence,
matching-identity zombie state, or a positively different start identity excludes
that process. Original launch checks remain bound to the immutable descriptor; separate survivor checks
travel in the fresh observation. The 1024-check and 32-KiB record limits remain;
exhausted identity coverage is durable UNKNOWN and cannot authorize admission.
The bounded launch-identity capture and original finish-state transfer serialize
under the backend's launch-state lock; finish checks those identities before its
own receipt can report CLEAN and trigger the ordinary retirement tail.
Waiting for that state transfer consumes the existing TERM/KILL deadline.
If the larger snapshot exceeds the byte budget, the previous immutable descriptor
and published original WHY remain, optional latest data is discarded, and coverage
is durably marked UNKNOWN within that same cap. Reconstruction cannot turn the
smaller previous identity set into complete proof; later observations alone cannot
restore identities that could not be retained.

Focused shipping-lifespan evidence holds original recovery I/O and observes the
org database remaining readable until that I/O returns. Child-crash evidence
owns a private real daemon lock and producer, then obtains a new lock after the
child exits before reconstructing state; a supplied proof Boolean is not used.
These checks cover host arming/binding/pending-write windows. The companion
selection also covers org transaction windows and remembered survivors after
reconstruction.

For Founder abort, `HostCleanupRecovery.publish_evidence(record, observation)`
requires strict original-return/preparation closure and exact-final-lifecycle-row
companion commit/readback. Task owners use the exact launch-boundary closure below.
An absent publisher keeps uncertain launched records pending.

[THR-407 seq88](../../specs/2026-08-24-host-resource-concurrency.md#thread-spawn-failure-before-launch-founder-thr-407-seq88-option-a)
permits separate retirement of an exact consumed, failed pre-launch spawn
with only `launch_uncertain` and an unbound, previously absent target. Require
an unlaunched settled final attempt, no active owner, control or pending/running
invocation, and original worker return or proven exclusion with a pre-admission
final row. Every earlier attempt must be settled and quiescent. On host retry
commit after a clean contained launch, the shared control starts tracking the
new attempt's launch while the lifecycle retains the earlier launch.
Three consecutive complete, identity-matched unit and cgroup absence
checks at least one second apart in this boot must survive audit readback.
Uncertainty resets the count. The `thread_spawn_failure_quiescent` fact never
settles a Founder-abort veto.

The cleanup reader validates the entire thread lifecycle family in bounded
pages, retaining only a cursor and the selected owner's last validated state.
Incomplete pages cannot bind a final row; later turns continue the append-only
prefix and validate new rows before using a closure or companion. The existing
1024-row/2-MiB bounds apply per page, with a 100-ms yield and at most 64 cached
owners. Active scans are pinned; a full active cache refuses new scans until one
completes. Only completed checkpoints can be evicted and restarted.

An interrupted initial link/unlink publication is reconcilable only when the two
expected owned names share one authentic generation-1 inode with exactly two
links. Foreign aliases remain unavailable. Finishing that unlink requires a new
native absence check and supplies no missing original-producer closure.
The [host protocol](../../specs/2026-08-24-host-resource-concurrency.md#exact-linux-cleanup-observations-1944-slice-1)
owns descriptor, storage, cause, retry and publication details.

Start@2 B2+B3 uses genuine atomic first/later completion admission, original source
settlement, initiator-owned hold recovery and source-never-auto-completes semantics;
[the current contract](reusable-workflows.md#r2-unit-b-start2-admission-and-continuation) owns details.
Discovery/composition remain read-only; no UI or thread/wake/dream authority is added.

### Prior-boot task host-cleanup closure (#1993)

Initial orgs retain genuine `LockProof.proven is True` custody and freeze one
`audit_log` high-water ID before that org's current-boot admission. A dedicated
host-wide inventory cause clears once every initial org has its own capture
token and the org inventory is complete. Each org token clears only after that
org captures its boundary; an unavailable scalar read keeps its publisher and
org-scoped block installed and retries at most one pending org per turn. Other
orgs can admit once their own boundaries are captured. Incomplete inventory
retains the host-wide cause; dynamic attachments gain no prior-boot custody.
Legacy v1 cleanup owners lack a task ID. For started executors only the exact
agent/session/preparation/attempt tuple in a strict `task_native_launch_boundary`
started row supplies the task audit scope. Unit names and retained historical Health launch observations (with separate
UUIDs; recorder removed under THR-408 seq58 on 2026-12-03) supply none.

Started-executor lookup first rechecks current agent/session custody with `tasks LIMIT 2` through
the existing `idx_cleanup_tasks_agent_created_id`; exactly one candidate is
required. It then pages only that task's audit rows at or before the frozen ID,
descending through the existing `idx_audit_log_task_id`. Each call consumes at
most 128 rows and 2 MiB of launch payloads, with a 16-KiB per-payload guard and a
100-ms yield between rows. Paging all task audit rows bounds traversal even when
launch rows are sparse. One active cursor retains progress across turns; at most
64 completed task/owner results are cached against the immutable pre-cutoff rows.
There is no lifetime launch-history ceiling: a match grants no authority until
all frozen candidate-task rows exclude duplicate exact owners. Failed queries
retain the cursor and global block for retry; absent/ambiguous/corrupt evidence
refuses. Cache eviction never evicts the active cursor. The exact latest boundary
ID and digest are freshly rechecked before publication and retirement, so later
attempts and post-cutoff launches still refuse. No index or schema is added.

The normal launch writer binds fresh session/preparation/attempt identities to
the current task. The lookup excludes multiple current task claimants and
duplicates within the candidate task; an arbitrarily injected historical same-key
row under another task that no longer claims the session is outside this proof.

`task_original_producer_closed` is a strict, duplicate-key rejecting fact, bounded
to the actual 16-KiB ASCII-escaped audit bytes. It binds org/database/runtime,
task/agent/session/preparation/attempt, original launch audit ID/digest, current
task fingerprint and spent step count, exact record/descriptor, remembered
identities and fresh typed native observations, and prior-daemon exclusion.
Complete discovery and fresh complete checks for every outstanding same-session
target precede publication. Native absence alone cannot close a later live attempt.
The exact current SID and latest launch boundary must still match; conflicting
live controls, held/workflow/v2/recovery ownership and unsupported states refuse.
Every remembered identity must have an identity-safe terminal/absent check;
missing coverage remains UNKNOWN. Fact history is capped at 128 rows/2 MiB.

The cleanup path also accepts the normal host-initialized first-launch retry
metadata on exactly one matching ordinary unknown journal preparation: host
boundary, ordinal 0, and enqueue/not-before times no later than the exact launch
audit. Its configured schedule and budget remain unchanged. Consumed ordinal >0,
provider retries, scheduled future retries, different preparations and ambiguous
journals retain the block. A read-only projection checks every existing ordinary
identity, fingerprint, purpose and authority exclusion; ordinary Pause-unknown
recovery itself still rejects nonempty retry metadata. The cleanup writer
revalidates the original journal snapshot under root/DB ownership, and only adds
the existing execution-unknown/producer-settled flags after terminal commit.

The publisher reuses startup's existing dead-session FAILED/audit/parent-wake
path, with the closure as exact native death proof and an owner recheck at the
writer. It preserves history and spent budgets and never revives a task. Running
jobs are neither signalled nor settled by this path; their independent contract
remains controlling. Existing terminal exact owners can retire, while current
results retain their existing consumption path. Same-key retries after uncertain
COMMIT or failed unlink reuse the original fact and require fresh observations,
current-row revalidation and terminal handoff before exact unlink. Original
thread closure/companion behavior and the daemon-wide admission block are unchanged.

### P01 current readiness and fresh storage

Positively fresh org creation retains O_EXCL/no-follow file ownership, pristine
native-state proof (including the exact shared-artifact singleton), transaction
rollback/original close and full target integrity. It now selects schema2 and
its ownership2 binding view directly. Registration remains definition-only for
Coding@2/@3. It creates no settings, Allow or runs.

Advisory setup status observes current complete final layout, marker and exact
reviewed preset pins under an org fence and one read-only snapshot. Settings
are optional. The original one-second route deadline covers reference/preset
and identity/close work; normal readers keep five seconds and all existing
caps. Nested SQL hooks restore their enclosing scope. No history, backup or
upgrade evidence scan determines readiness; attempt/backup fields are null.
Unavailable/busy/drifting storage fails closed. Daily integrity remains separate.
P02 disconnects the existing-org A4 startup upgrade as described below.

### A4 startup attachment custody

P02 (Founder THR-336 msg331/msg467 cleanup B) disconnects the A4 startup
upgrade. `__main__._build_state` uses ordinary SH org attachment directly;
`OrgState.load` validates existing workflow storage without installing/adopting
missing old storage or accepting a bootstrap-only EX registration fence. An
invalid or absent required layout stays held under the ordinary per-org boundary.
Startup creates no upgrade backup, attempt, helper or registration phase, and
never replays prior A4 evidence. Retained files/rows are unchanged. New-org
creation, current bundled-preset registration and complete compatibility load
validation keep their existing owners. D38's eligible pending-layout load uses
a distinct schema certificate after exact recognition and the same-snapshot
indexed operational question; supported row damage defers to its act and the
report-only audit. Team-move, ownership, naming and cutover explicitly consume
that schema fact, while public/non-load safety readers remain complete. See
[light attachment](reusable-workflows.md#pr3-d38-light-attachment).
Dormant builtin Coding v1 seed rows remain intact.

D37's existing report-only integrity monitor starts one bounded logical cycle
after an eligible light attachment, asynchronously and without consuming its
daily date. The app lifespan hands off initial successful attachments; dynamic
attachment hands off after native/queue publication has finished. Findings and
worker availability never gate attachment or acting, and normal monitor close
retains the existing task/subprocess cleanup custody.

`startup_total`, `normal_startup` and launcher-to-serving diagnostics include the
whole ordinary startup interval; there is no upgrade-time subtraction or
`workflow_upgrade` partition. The ordinary <=10s load/listener target and bounded
32M SQL, separate A/B/C and five-second startup complete readers remain unchanged.

Only the first workflow read during initial daemon attachment can defer after
rollback, and only for a `SQLITE_INTERRUPT` from the sequential reader's own
deadline progress handler. The ownership predicates and bounded candidate
scans preserve the original error when the active legacy SQL meter on that
connection reports a deadline interrupt. Neither the data meter nor record
settlement establishes that attribution. SQL/work/byte exhaustion, unattributed
interrupts and invalid data keep their existing refusal.
The loader separately compares the entire existing sequential structure before
attaching ordinary task/thread services. Only a successful comparison and
attachment lookup allow `coding_startup_validation_pending`. This check supplies
no full-reader result or validation reuse certificate.
Full-source startup installation, cutover advancement and preset registration
are deferred; no schema is installed from incomplete evidence. Existing selected
ordinary ownership, Pause, native-owner, authority and naming checks still run;
naming refresh uses only its already-installed namespace.

The lifespan owns one joined background read per degraded org, on a private
read-only SQLite connection with a single **60-second** deadline. It executes
the complete same-snapshot sequential/retained reader with unchanged SQL, data,
byte and traversal limits. It does not hold the shared database lock or run on
the event loop. Coding/sequential starts, queue admission, startup recovery,
returned publication and periodic settlement wait with the named cause. Successful
full validation and completion of the original deferred cutover/preset writers
enable that surface; those writers keep their ordinary finite budgets and run
off the event loop. Success also replays the original startup notification discovery
through the existing task/thread queues under the same joined runner lifetime,
including retained returned-run obligations skipped while pending. Existing cutover/admission prerequisites
still apply. Invalid/corrupt data enters the original per-org hold with the
original closed reason. Any exhausted allowance stays degraded with
`coding_startup_validation_exhausted`, without automatic retry or a pass.

The diagnostic action `workflow_startup_validation` uses the established daemon
operation shape (`task_id=''`, `agent='daemon'`) and records the org, outcome,
named reason, 60-second budget and elapsed validation time. Logs also expose the
named cause, including audit unavailability. Shutdown/detach retains the original
runner until its worker and private connection have closed. The runtime-copy
harness records which orgs started degraded and their validation durations on
both boots; its synthetic tasks omit attributes the smoke org does not define.
`bash scripts/test-daemon-startup-timing.sh --no-upgrade` drives the actual build
on private bare, legacy and current orgs, observing unchanged workflow schema/rows
and no upgrade artifacts without starting listeners, workers or providers. P11
retires the schema1 scenario with its creation/reference support.

`DaemonState.from_runtime` contains each org's construction and post-load binding
before adding it to the runnable map. Expected SQLite/filesystem/data refusals
and unexpected per-org exceptions produce closed sanitized reasons and allow
later org loads. A returned OrgState whose later binding fails transfers to the
held attachment map with runner admission closed. Failed construction or close
retains its original unfinished owner instead; it is never reopened as fallback
or silently removed from custody. Per-org selector failures also hold admission.
Profile discovery keeps its existing conservative dependency closure; an
unexpected classification failure marks the whole unknown scope held and
returns without aborting the listener. Process cancellation, KeyboardInterrupt
and SystemExit still propagate through the original cleanup boundary.


Initial failed loads with no usable returned attachment are recorded separately
as exact slug/root pairs in the active coordinator's monotonic
`_startup_missing_orgs` map before the first reconciliation. Those known absences
alone do not hold coherent healthy orgs: both startup passes may synchronize
only their local dependency mirrors/publication, acquiring the exact discovered
org fences in sorted order, then profile flocks, then publisher/DB gates. Root
membership and effective inputs are revalidated before effects. Returned-held
attachments, malformed/unrecognized group membership and incomplete inventory
still retain the conservative unknown hold. Every unfinished operation group
stays held while any initial org is missing; no missing member supplies consent.

A nonempty map refuses every global register/rebind/remove (including future
names, empty spans and Direct Connect), consumer writer and dynamic attachment
before writer reservation. Healthy serving and admission remain available.
Repair, removal and repeated reads cannot clear this process-lifetime veto.
Both runtime POST endpoints, including same-root registration/use, refuse with
409 `profile_consumer_unloaded` at `_begin_attachment_swap`, before the pending
barrier, registry/activation/directory or attachment-close effects. The active
coordinator and original healthy attachments remain in custody. Only a separate
process startup after repair can reconstruct an empty map. Ordinary shutdown and
`close_all` remain enabled; shared load-idle and admission guards carry no veto.

All initial org release populations are captured first under the proven lifetime
lock, before any contained per-org startup tail runs.

The final `__main__._initialize_runnable_startup` tail applies the same per-org
boundary to original authority-owner binding, the later selector initialization,
startup recovery and publication. A refusal preserves that exact OrgState,
connection, fence and exception in held custody; no later operation on that org
or attachment retry follows. Independent later tails complete, then profile
dependency classification renews its conservative unknown scope. Genuine process
cancellation still propagates to `_build_state`'s original cleanup owner.
The entry tail resets SQLite busy waiting to zero before any of this work and
restores the normal five-second timeout only for still-runnable attachments after
its final profile pass. Held connections retain zero waiting. These operations
retain ordinary complete validation and supply no whole-listener timing proof.

The optional `Database` construction owner receives the instance immediately
after connect and before PRAGMA/DDL. Constructor failure attempts one close,
preserves the first exception and records secondary close uncertainty. Only a
successful original close sets `load_db_closed`. The constructor remains
workflow-free and its generic defaults are unchanged.

Startup callers select zero SQLite busy waiting, which is within the cumulative
0.5-second ceiling without query-by-query retries. The separate advisory naming
read is mode=ro/query_only with the same zero wait and retained original handle.
The normal five-second SQLite timeout is restored only after load, profile and
selector startup work, before serving. Failure to restore it quarantines the org.
This does not widen SQL, logical, five-second reader or startup budgets.

The existing shell's `--startup-isolation` selection covers A4-C1 original partial
constructor close/unknown custody, A4-C2 actual SQLite exclusive contention, and
A4-C3 database/post-load/selector/profile failure containment with a later real
OrgState and independent ASGI health response, including SQLite/filesystem
profile errors and failure to acquire the profile inventory itself. A4-C4's
`main_owner`, `main_selector`, `main_sweep`, `main_unexpected`, `main_cancel` and
`main_success` and `main_restore` rows extend the same table through the actual
entry tail. They observe native SQLite denial, original handle/error retention, later real tails,
zero startup busy waiting, serving-time restoration and process cancellation.
Goal B adds real corrupt-DB and retained-history refusal with healthy authenticated
org serving/custom-profile admission; same/different-root runtime register/use
refusal before effects (including an absent target), retained registry/attachment
identity and veto, and original-connection shutdown exactly once.
Unknown classification never retries that failed reader. Cold/listener timing
remains unverified by these cases. The following A4 checkpoint descriptions are
historical; P02 removes their startup caller and private daemon helper entry.
They grant no upgrade or fallback behavior to current startup.
At the source/backup checkpoint, `BootstrapSource` retained coherent RO source
and independent verified-backup connections before PRAGMA and attempted each
original close once. Its focused
`--bootstrap-backup` cases cover WAL/preservation/fsync/failure custody before any
source checkpoint; they supply no native-owner qualification or installed result.
Automatic startup integration and installation were incomplete then; see the
[source/backup checkpoint](../../specs/2026-11-14-automatic-workflow-setup.md#a4-coherent-source-and-verified-backup-checkpoint).

P05 retired the combined DB/temp/backup/rehearsal volume policy. P07 retired the
separate native backup-headroom check together with source acquisition and the
backup implementation. Existing images, attempt evidence and original
uncertainty remain in their original custody; retirement grants no cleanup or
retry authority.

At the rehearsal checkpoint, the then-unmounted `BootstrapRehearsal` retained
each private raw connection and OrgState construction owner before fallible setup,
then performed actual writable
default FIRST/NEXT on one installed private image. Each original close is
attempted once. Unknown private closure retains the attachment, fence and scratch;
only positively closed, identity-matching scratch can be removed. No producer or
listener is started and no copied uncertainty is cleared. All rehearsal/copy/
close work charges the original pre-COMMIT window. Private success never proves
original live host/native closure. Coordinator mounting was incomplete at that
checkpoint; whole-startup acceptance remained a separate observation. P05 retires
this private provider and its `--bootstrap-rehearsal[=CASE]` selection.

At the writer checkpoint, the then-unmounted `BootstrapInstall` required the same
original source/attempt and positively closed FIRST/NEXT rehearsal. It retains the native writer before
PRAGMA, uses zero busy wait, checkpoints only excluded committed WAL, and calls
the preservation primitive with the original install/integrity ledgers. Actual
default target validation and durable pre_commit precede one parent permission;
the same twenty-second reserve is checked again after that reply. committed is
durable before fallible writer close, checkpoint and independent default reopen/
inventory proof. All owned handles must close before verified. Known pre-COMMIT
failures need independent original equality plus positive closure before the
terminal not_installed event. Unknown COMMIT/rollback/close remains latched;
repeat run/close does not erase its original cause or reattempt native effects.
The existing shell's `--bootstrap-install[=CASE]` observes these boundaries in a
private fixture. That checkpoint alone did not mount startup, qualify live owners
or register definitions; these cases do not prove launcher/listener timing.

The selection checkpoint introduced `BootstrapSelection` as a then-unmounted
preconstructor routing owner.
It retains each read-only connection before its first PRAGMA, debits one original
deadline (at most five seconds), reads prior evidence within one second and uses
zero SQLite busy wait. Existing sequential prefixes, including partial storage,
route to normal complete validation without source/integrity/inventory/backup/
installer work. Absence grants no native or capacity qualification; a new EX
owner must rediscover independently. Every original handle closes before a
result escapes; failed close latches with its original handle/error and never
retries. Failed/unfinished/malformed attempts forbid another attempt; registered
evidence also requires present storage and the exact original DB identity.
The shell's `--bootstrap-selection[=CASE]` observes native SQLite and original
closure, source bytes/typed inventory, absence/presence, prior-phase latches,
SH-to-EX rediscovery, zero busy wait/deadline and backend/TS hold-reason parity.
Ordinary complete validation, original-owner qualification, actual writable
rehearsal, supervised installation and startup/listener acceptance remain required.

At the historical discovery checkpoint, `BootstrapStartup`/`BootstrapDiscovery`
composed the original SH/EX routing and cumulative admission ledger. P02 removes
the later automatic runtime caller; the attachment contract above is current.
Discovery owns every selector and returned fence before fallible observations.
SH closes positively before EX; EX always selects again, and an arriving install
returns through a new SH selection. The common at-most-0.5-second wait debits
all acquisition wall time and never resets; exhausted waiting allows only a
nonblocking native acquisition. Original 120s/org and 180s-total deadlines, 60s
new-org admission and 20s tail reserve are unchanged. Installed selection does
not require an unexpired upgrade window. No budget/contention hold creates an
install intent. One-shot original SH transfer into `OrgState.load` retains that
same descriptor through connection/native custody and positive loader close;
foreign or EX attachment fences refuse. Unknown selector/fence closure keeps
its original handles and error, without native retry or transfer. The existing
shell's `--bootstrap-discovery[=CASE]` observes real fence contention, fresh SQL,
window exhaustion, original cause/closure and real native load/failure paths.
Original-owner qualification and helper supervision were incomplete at that
checkpoint. All-org/listener timing acceptance remains separate; the checkpoint
alone authorized no setup effects.

Historical prerequisite checkpoint: THR-380 superseded the original strict
native producer/thread/Pause/repository idle requirements. After P02 disconnected
automatic upgrades, P06 retires the remaining upgrade-only source census and
A4-N owners table; the writer's repeated pre-COMMIT gate was retired in P04.
These installation checks are no longer a startup prerequisite. Complete
compatibility schema/Pause validation and typed inventory remain under their
existing owners; D38 eligible startup uses the distinct schema certificate while
retaining local native/Pause checks. Shared native replay readers retain their current semantics, original custody
and uncertainty. Retirement grants no native settlement, retry or transfer.

> Moved verbatim from the repository-root `AGENTS.md` on 2026-10-30. Sections keep
> their original relative order. Where a later section says it supersedes or
> extends an earlier one, the later section controls; sections marked
> "Historical" are retained evidence, not current instructions.

### Daemon lifetime lock (THR-357)

New daemon-home leaves request `0700` on the initial mkdir. Shell startup
does this before log redirection, and Python startup and offline maintenance
before lock acquisition. No path repairs existing permissions. Directory
existence alone supplies neither lock proof nor cleanup discovery proof.

Normal source and frozen daemon startup acquire nonblocking exclusive `flock`
on `<daemon_home>/daemon.lock` before token creation, settings, `_build_state`,
startup sweeps, listener binding or PID publication. The owned regular file is
opened no-follow with owner-only permissions; symlinks and hardlinks refuse.
The descriptor remains open through main's error/shutdown tails until process
exit, including kernel release after SIGKILL. A competing daemon exits nonzero
with the lock path and a strictly readable PID, if available. Never unlink or
replace the lock file: that would create a different lock inode. Hidden cleanup,
workflow-integrity and connector helper dispatches remain separate processes
before daemon startup. Offline `--maintenance` also acquires the lock before
registry/SQLite access, within its existing redacted failure boundary, and
retains its additional PID guard; it never writes serving PID/port markers.

`lifetime_lock.LockProof` records `proven`, `transition_boot`, `reason` and
`previous_pid`; startup logs the result and the narrow thread pass below consumes it. A held lock
excludes all earlier lock-holding daemons, so records already present at
acquisition belong to a previous boot. It says nothing about later records or
surviving children/external processes, and is not sufficient release authority.
Fix 2 preparation recovery remains separate; no task state or schema changes
are introduced by the thread pass.

A valid `happyranch-daemon-lock@1` marker in that same locked inode identifies
lock-era operation. **Assumption:** pre-lock binaries are not subsequently run
against this home; a downgrade/replacement or manual marker edit invalidates
that inference and needs operator reconciliation. Without the exact marker,
this is a transition boot: proof additionally requires a strictly positive,
distinct old PID and `os.kill(pid, 0)` raising `ProcessLookupError`.
Use `daemon.pid` when present; only its genuine absence permits reading the
retained `daemon.lock.pid` sidecar with the same strict PID reader. An invalid,
unreadable or dangling-symlink `daemon.pid` never falls back to the sidecar.
Missing, malformed, unreadable, aliased, own, alive or ambiguous/permission-error
PID evidence means NOT PROVEN. Normal serving may continue, but later cleanup
must release nothing using that proof. An unproven transition never publishes
the marker, so its uncertainty cannot disappear next boot. Consequently a fresh
empty home's first boot remains unproven. Only a proven transition publishes
the marker under the held lock.

Normal lock-owning main atomically records its own PID in owner-only
`daemon.lock.pid` before listener/PID publication; offline maintenance does not
write it. Clean signal shutdown and shell stop still remove `daemon.pid` and
`daemon.port`, leaving the sidecar for the next boot's positive death probe.
The sidecar is evidence only, never a lock-era marker or a stopped claim. A
reused PID that is alive, the new process's own PID, or an ambiguous probe remains
NOT PROVEN and cannot publish the marker. No timestamp or process-name guess
overrides those refusals. The signed THR-357 design note
`engineering_manager-2026-11-16-startup-cleanup-design-note.md` keeps its original
positive-death/lock-exclusion rule; this retention fixes evidence loss only.

The shell preserves stale `daemon.pid` until lock-owning Python startup observes
it; only that owner discards the stale port. Shell and legacy migration stop
retain the 60-second TERM grace, then wait up to 2 seconds for observed exit
after KILL. Before every stop-success/applying-migration continuation, including
missing/stale PID and observed live-PID exit, they additionally wait up to 2s
for lifetime-lock release (the same bound as post-KILL observation). A no-follow,
nonblocking real flock probe acquires and immediately releases; it never creates,
holds while waiting, or unlinks the lock. Only a genuinely absent lock or an
acquirable regular single-link file allows success. Held-after-bound, open/flock
errors, symlinks, unexpected file types or changed inode evidence refuse with
the lock path and readable PID, preserving lifecycle markers. Shell stop uses
the checkout's uv/Python environment for this portable probe. Migration dry-run
remains a signal-free/mutation-free preview and makes no stopped claim.
The migration entrypoint gates the selected existing home before discovery or
mutation: `~/.opc` when present, otherwise `~/.happyranch`, including reruns
after the home rename and partially migrated runtimes.
Failure refuses success/restart or applying migration. Existing `--force` only
guards the default-home stop; no semantics
are added. In-repo Mac managed restart waits for its actual exit callback;
Linux desktop waits/reaps its child (60+2 seconds), and service restart delegates
to synchronous systemd stop/start with `TimeoutStopSec=60`. Connector/sidecar
units and disposable test cleanup are separate lifetimes.


### Prepared-only startup settlement (THR-357 Fix 2 / #1247)

Initial construction forwards main's acquired PROVEN daemon LockProof through
DaemonState to OrgState.load, capturing non-job `prepared` entries before its
first restore can change prepared to unknown. The later sweep reuses that
captured population once, immediately after `restore_pause_preparations` and
before queues/runners/HTTP. Dynamic attachment and periodic discovery never run it.
Unproven transition boots close nothing. TASK-12738/TASK-12724 stay excluded.

The committed prepared-only phase is positive never-created-executor evidence:
SID binding, session_start and possible_launch commit together before any agent
spawn. No prior task SID/PID is reused and no session start is fabricated.
Possible-launch or later entries remain unknown even with missing/dead PIDs.
Every recorded unfinished repository child requires a valid PID/start pin and
kill(pid,0) -> ProcessLookupError; alive, EPERM, missing/malformed identity or
an attempted creation without a recorded start retains the entry. No reboot
inference is used for repository children. Complete matching original consumed
and quiescent finished receipts can discharge that child instead.

Under the existing cooperative common-git-dir lease, startup checks literal
repository identity, current checkout Git/admin lock files, refs locks and the task worktree's
reciprocal registration/admin metadata and locked marker. Worktrees must be
absent or valid registered; unsupported layouts, locks and broken metadata stay
retained, with the exact path in `preparation_startup` log records. Each candidate
uses complete scoped histories (preparation: 4096 rows/2MiB; native boundaries:
128 rows with 8KiB payloads); exhausted/invalid history is never absence and
cannot make an unrelated candidate or the entire startup depend on that history.
Repository inspection is bounded to 4096 observations and 0.5 seconds per candidate.

A single ordinary root-writer transaction appends the
`repository_preparation_startup_closed` receipt/audit (real task ID, agent daemon),
including the original prepared entry, restored unknown facts, child proofs and
repository checks, then removes only that journal entry as normal closure does.
It never fabricates a native repository closed event or edits earlier receipts,
failed_cleanup/execution_unknown facts or audits. Any failure rolls back and
leaves existing cleanup_diagnostics/preparation-recovery visibility. One attempt
per record per boot; no timer/retry. Continuation uses ordinary launch admission
and the unchanged three-attempt launch-refusal budget. Human reconcile retains
its original-owner/native-receipt rule and unchanged human authority; startup
settlement is a separate narrow predicate beside that decision, never an owner
reconstruction. No new status, transition or schema is introduced.

An ordinary preparation can leave a Linux Git child cleanup record before
the task session exists. Only zero current agent/session claimants permit
`TaskCleanupPublisher` to check this case. The same proven initial attachment,
complete inventory, fresh native observation, remembered processes and related
session checks still apply. Publication and retirement both require a unique
`repository_preparation_startup_closed` receipt from before the audit cutoff
or a matching ID and payload digest recorded after this startup sweep committed.
The action-index scan stops at 4,096 receipts, 64 KiB each and 2 MiB total.
Incomplete or ambiguous evidence retains the hold.

`startup_child_closed` rechecks the task fingerprint, root and Pause state,
removed journal entry, original history IDs and exact preparation, session and
attempt. The command request must match the reserved scope, and its PID and
start pin must match an original process. Conflicting launch evidence or a
changed child proof prevents retirement. Independent later preparations cannot
supply proof. The task may have failed while continuing a job wait. In that
case the failure must have a completion time, the job block must have cleared,
and all other fingerprint fields must still match, including job IDs, session,
brief and step. Success permits only generation-checked retirement of this host
record. It writes no task or audit data and triggers no failure or retry.

### Narrow previous-boot thread release (THR-357 Fix 1 / #1136)

Before startup recovery can mint current-boot thread invocations, the initial org
population captures pending started REPLY rows and an audit-ID boundary under
main's already-held daemon lifetime lock. Dynamic org loads do not run this pass.
Capture all initial org populations before any A4 contained per-org tail; an
internal capture-unavailable result releases nothing without holding the org,
while an unexpected constructor exception holds only that org and skips its tail.
Only `LockProof.proven is True` permits capture; unproven transition boots release
nothing and log the lock reason. This relies on the lock's cooperating-daemon and
no-downgrade assumptions above, plus no current-boot admission before the sweep;
PID absence, timestamps, terminal task status and ended sessions are never proof.
Changed native rows or later lifecycle appends are excluded.

Next to `recover_reply_delivery_state`, after complete human release-family validation
and before cutover/queues/runners/HTTP admission, consume that population once.
Reuse the diagnostics' exact `_late_failure` predicate: a final `failed_cleanup`,
a settled producer, nonempty attempts all settled AND quiescent, and an earlier
non-failed row with identical stable preparation/session/phase/retry/attempt facts.
Shared strict release selection also rejects missing/malformed/conflicting history,
unsafe ranges, unrelated owners, held deferrals and unsafe breaker/exchange state.
Active move/Pause controls and current producers also refuse.

One `BEGIN IMMEDIATE` transaction appends `thread_delivery_startup_release`
(agent `daemon`, task_id = the existing real thread ID), applies the existing
running-slot CAS and mints one covering queued replacement, with its wake audit.
The companion uses a separate daemon command/record, never founder confirmation.
An independent reader validates the prospective complete graph before COMMIT.
Original lifecycle rows, sticky `failed_cleanup`, history and earlier audits stay
byte-for-byte intact. Existing invocation `failed`/normal replacement admission
are reused; acknowledgement, breaker and held state are not reset. No TaskStatus
or transition is added. Later ORIGINAL lifecycle writes revoke delivery permission;
raw safety/diagnostic census remains unchanged.

Capture and the whole release pass each use the existing cooperative bounded
reader allowance (3s/1024 rows/4MiB/256 statements/5M steps), without per-record
budget renewal. Every captured record gets at most one attempt this boot; no
retry loop, timer or dynamic rescan exists. Exhaustion/error before COMMIT rolls
back the entire record transaction and retains diagnostic visibility. Unknown
COMMIT or unsafe rollback/settings restoration aborts that org's A4 startup tail; it never authorizes
a retry in that boot. These are cooperative bounds, not hard OS I/O guarantees.
The broader dormant founder risk override and active #1273 attestation keep their
existing authority and behavior. Source delivery does not repair a live daemon.

Automatic companion interpretation is thread-local: startup's global preflight
validates the unchanged human family, and cutover/recovery validate the complete
automatic family for each visited thread. The automatic writer likewise reads
that thread's automatic family plus the complete human family, including its
independent prospective closing validation. No automatic permission depends on
unrelated threads. Later history still receives full strict validation within
the existing allowance. If an automatic delivery read exhausts it, discard all
partial permission and return an explicit unavailable-thread view after snapshot
and settings restoration. That thread stays stuck and visible in raw diagnostics;
startup and unrelated delivery continue. Exhaustion never means absence. Human
inventory errors and unsafe rollback/settings restoration still propagate.

### Ordinary Pause-unknown crash recovery (THR-350)

Only a current, uncancelled ordinary in_progress session with no block_kind,
an unheld root, and exclusively matching ordinary unknown journal owners may
pass the sweeps' Pause-deferral skip. Actual task/agent/SID and server-admitted
ordinary purpose must agree. The closed ordinary job-wake provenance from
_maybe_resume_blocked_task (job_terminal with a job ID, or block_submit with
a null triggering_job_id) remains ordinary; it is not a job-owned entry.
Job-owned entries, workflow owners, v2/authority bindings,
current-session recovery-ledger episodes, stale owners and other deferral
classes retain their existing paths. The general pause_deferred_owner contract
is unchanged.

Death requires ProcessLookupError for the persisted PID, or Linux /proc/stat
btime strictly later than the sole exact-current-SID UTC session_start audit
timestamp. Creation, heartbeat and reset journal started_at are not substitutes.
Missing, malformed, conflicting, non-UTC or equal-second boot evidence proves
nothing; without a consumable current result, absent/indeterminate PID alone
leaves this class deferred. PID reuse without positive boot proof remains
conservative. No schema or new clock is added.

Startup preserves current-session result consumption with a missing or
inconclusive PID, before requiring positive death proof for failure; otherwise
it uses the existing FAILED, daemon_restart_failure and bounded parent tail.
Except for the [unanswered refusal](#refused-root-escalations-thr-460)
handoff, periodic recovery retains stale-heartbeat/warm-up, first flag, fingerprint
consumption and TTL CANCELLED/zombie_cancelled behavior, including unchanged
v2 handling outside this ordinary exception. Before flag/clear/terminal writes,
the existing root/DB writer rechecks the exact task, entries, hold and ownership;
failure/cancellation also rechecks death and absence of a current result.
Host boot/PID observations are read before entering that writer. Under writer
ownership, only persisted exact-session start and task/hold/result winners are
validated against that observation; no /proc/stat I/O holds root/DB ownership.
The existing terminal and audit commits precede a separate Pause writer marking
only the selected session entries execution_unknown/producer_settled. Unknown
history remains; producer settlement is not host/tree/preparation cleanup proof
or fresh-launch permission. Opaque parent/worktree tails remain outside the writer.
Existing queue pending-item arbitration prevents Branch 1/2 duplicate parent
wakes across iteration orders and repeat sweeps; no new successor is created.

Genuine operator holds remain held, even with a dead process. No historical
unknown-row cleanup, live DB repair, deployment or restart follows. Retained
integration regression source is NOT RUN / PROOF NOT RUN under THR-243 seq42;
lint/static analysis cannot establish behavioral acceptance.

### Bounded ordinary native launch refusals (THR-315)

THR-395: original repository completion records every worker/outer/closed receipt
before releasing the batch's original leases. A lease-release exception records
unknown before further fallible cleanup, preserves the first error and attempts
every remaining release; it cannot abandon a later repository's completion.
Under root hold, only the original inactive, returned worker may append its own
worker/outer/closed suffix. Original binding, live-owner, task, attempt,
obligation, sequence and coherent-receipt validation still apply. No new
preparation, command admission or executor launch is allowed under hold.
The existing version1 `repository_preparation` events/APIs and native refusal
audit shape are unchanged. A successful last fetch is not the refusal's cause.

The original task tail may retire its own unknown Pause entry only after a real
terminal task and producer settlement, with no committed executor admission or
observed launch, no active preparation worker/completion, no running job, and no
cleanup-reported live process. Every original obligation must have coherent
durable native receipts plus worker/outer/closed records matching the same
owner, attempt and current closed effect intervals. Missing, unreadable or
conflicting evidence retains unknown. Native `failed_cleanup` history remains
sticky; this closes only proven-idle Pause attribution and grants no admission,
hold release, retry or foreign-owner cleanup.

If root hold vetoes refusal accounting for the original lease-release OSError,
the pending, never-admitted child may instead settle as hold-deferred. The
original owner must prove every lease release was attempted and satisfy the
same complete durable closure, inactive worker/outer interval, no launch/SID/job
and independent cleanup checks above. Final close marks the producer settled
and removes only its proven-idle Pause attribution using existing journal
shapes. There is no FAILED transition, refused audit row or consumed attempt.
Missing proof retains unknown. Resume creates a fresh preparation under ordinary
refusal accounting; sticky cleanup history is not erased or reused as proof.

The generic `transition_capture_or_teardown_unavailable` tail disposition may
be discharged only by this independent original no-launch/closure proof. Other
unknown cleanup dispositions remain blocking even with an empty process list.

This proof needs the actual original owner; discovery and startup never
reconstruct it. Historical unknown records missing worker/outer/closed evidence
(including TASK-18934's services preparation) remain unresolved after deployment
or restart. Finished commands alone cannot supply missing outer-effect closure.
The read-only `happyranch tasks preparation-recovery TASK-18934 --org happyranch --json`
shows the missing predicates. Human `reconcile-preparation` also requires the
original owner and complete proof; with that owner lost it will refuse, so there
is no supported repair command to recommend. Historical recovery needs a separate
authorized design/action; do not resume, repair the DB or restart to force it.

The human-only [sequential never-launched business close](../../operations/sequential-never-launched-close.md)
can finish business cancellation only after independent durable no-launch proof.
It is not preparation repair: all unknown journal bytes, native owners and
original-cleanup proof requirements above remain unchanged, including historical
records. Automatic runtime settlement is unchanged.

THR-307 seq388/389: before the existing session admission commits, scratch
preparation/launch exits compensate only an empty root exclusively created by
that attempt. Creation pins the directory inode; cleanup rechecks its identity
through literal no-follow ancestors and uses only descriptor-relative `rmdir`.
Pre-existing, replaced, symlinked or nonempty roots remain, and cleanup failure
is logged without replacing the original refusal/failure. Committed sessions
retain their scratch even if launch then fails. Manifests/locks and retained
preparation/reservation uncertainty remain untouched. This local finally tail
precedes existing outer refusal accounting; no opaque-failure call, audit shape,
reserved SID or refusal-budget behavior changes. It creates no sweeper ownership
evidence and changes no sweeper classification.

Actual non-hold refusals before durable preparation allow at most THREE consecutive
attempts for the same logical task continuation. Existing audit rows
`task_native_launch_boundary` retain the original fingerprint/owner/agent/generation
key, actual reserved SID, invocation and attempt identities, cumulative count and
first safe cause; the latest three bounded payloads suffice without new schema or
journal fields. Reconstruction/redelivery does not reset this count. A genuine
positive-PID native launch callback records a zero-count boundary before fallible
phase persistence. A reserved SID and memory telemetry never prove launch.

Human-team failed-recovery history treats this exact launch/refusal audit action
as informational. It neither selects a result nor grants recovery authority;
selected result/session/worker/team and replay fences still apply, and unrelated
or unknown causal actions still refuse before terminal or parent effects.

An actual refusal after durable preparation fails earlier: the existing outer
settlement makes an unclosed preparation unknown, and unknown owners cannot safely
be adopted for another launch. FAILED with `launch_refused` uses normal failure,
parent enqueue and thread followup; it never clears `failed_cleanup`, unresolved
journal/process evidence, retry lineage or worktree guards. Existing smaller host,
provider and recovery ceilings remain. Intentional Pause/shared-preparation deferral,
child/job/capacity/backoff waits, shutdown and stale/current-owner loss consume no
allowance. Current-owner and authentic callback fences precede evidence and are
rechecked inside failure transition; later continuations have separate keys.
Terminal deferred owners are not republished, even when unknown evidence remains.

Each new retry or recovery launch boundary resets only local launch attribution
before fallible initialization; a previous positive PID cannot mask a new refusal.
Original launch/unknown evidence remains intact. Deferred owners are authenticated
read-only before adoption writes, then revalidated under the native writer. Refusals
retain the durable original SID/agent/generation/continuation; no fallback SID counts
for that owner. An unclaimed recovery uses its exact original-SID journal proof and
existing claim exclusions, never ordinary pending/carrier eligibility. Callback,
current-owner, cancellation and intentional hold winners still exclude accounting.

The first preparation cause is kept separately from the final Pause/cleanup error:
bounded stage, exception class/stable Pause code and source locations. A
failed task refresh can additionally retain a safe repo identifier, optional
explicit operation=refresh_ff_only and closed refresh_phase=precheck|fetch|
between_stages|merge|submodule_update. Absent selector retains legacy pull_ff_only
shape/meaning; old dictionaries are unchanged. repository_pull is aggregate.
Only the actual failing child's returned exit is recorded; nonchild precheck/
between-stage failures invent no exit or successful-child diagnostic reuse.
Phase identifies operation, not root/network cause. The cause may also retain a
safe exception class and the existing optional closed advisory
`diagnostic_category`/`diagnostic_rule` with exact Boolean `capture_complete`,
`capture_truncated` and `timed_out` facts. Categories are lock/network/auth/other/
unknown; non-fast-forward remains other. Only complete, untruncated, strictly
decoded whole-stream grammar can select a specific wording label; ambiguity,
unsafe structure, timeout or unavailable/failed capture is unknown. Labels never
prove provenance or historical cause; missing/old exit128 stays unknown. Existing
first causes and historical dictionaries are reused unchanged, and no non-task
cause fields are added. Skipped unsupported/unavailable admission stays a stale-source
warning and creates no refresh-failure cause. No exception messages, output, argv, URLs,
environment or locals enter this evidence. Refresh failures latch sticky cleanup
before attribution, attempt the first cause even after an evidence-save failure,
and propagate only fixed safe errors without captured exception chains. An
audit/storage save failure remains an explicit
persistence limitation, not a durable count or terminal-success claim. No new timer,
service, automatic successor or permission follows. Source/scoped verification is
separate from deployment, running-code identity and operational acceptance.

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
retain their no-effect disposition. Automatic repository refresh admits only ONE
raw byte-exact `+refs/heads/*:refs/remotes/origin/*` origin fetch rule,
ONE checked-branch remote=origin and merge=refs/heads/<same branch>, with exact
usable refs/remotes/origin/<same branch> upstream (slash names included).
Applicable scopes/includes count; duplicate/extra/negative/custom mappings skip.
Configuration identity uses ONE `git --no-lazy-fetch config --includes --null
--show-scope --show-origin --get-regexp SELECTOR` per identity, filtered by Git
before the unchanged complete4096B capture. SELECTOR retains only the exact
checked branch's remote/merge/rebase/mergeoptions (subsection escaped as POSIX
ERE data, case preserved), and whole canonical families: remote, remotes, url, http,
ssh, credential, protocol, promisor, core, extensions, safe, feature, index,
checkout, filter, diff, fsck, attr, splitindex, reftable, fetch, transfer, pack,
repack, gc, maintenance, commitgraph, bundle, clone, pull, merge, rebase,
submodule, rerere, apply, stash, hook, user, author, committer, commit, gpg, i18n.
Every `remotes.*` record participates because `fetch -- origin` can resolve
`origin` as a remote group before remote fallback; Git interprets group values.
The entire ordered selected scope/origin/key/raw-value NUL-triple stream joins
B/L/object-format/exact-upstream-name/transport equality; shadowed duplicates
and provenance are retained. Known scopes, nonempty opaque origins, canonical
selected keys, complete triples and final NUL are required; first LF separates
key/value, distinguishing absent, valueless and explicit-empty. Exact raw
single support values remain mandatory across scopes/includes; scalar last-value
and Git-typed prechecks retain admitted semantic-failure timing. Unrelated
branch/custom size or drift does not consume the selected bound or equality;
relevant-family overflow/incomplete/malformed controls refuse, including after
fetch with retained effects/uncertainty and no merge. This finite inventory is
not universal config safety or a hard bound on Git's own parsing memory. Root
config equality does not snapshot nested repos, hook/filter/include file content,
external state, environment or backend files; cooperative ABA/final-window limits
remain. Credential mechanisms remain unchanged; cooperative refresh exclusion is specified below.
Each identity uses three supervised Git calls: one bounded `rev-parse` stream
for storage object format, HEAD/commit availability and exact branch/upstream,
the unchanged selected config capture, and authoritative
`remote get-url --all origin`. Legacy `.git/remotes/origin` transport remains
supported and compared independently of config. All changed-target identity
checkpoints remain: admission, after fetch, before merge, after merge and after
optional submodule update; the final exact branch/HEAD probes remain too.
An incomplete batched ref result or HEAD that peels to a different commit repeats
the original observations and their error types, without using a valid prefix
as authority. This exceptional path preserves the original type-only HEAD check
and can cost more calls; an unavailable supervised observation still refuses.
Unsupported config, missing/detached/unborn/unreadable/no-upstream or absent exact
source stays false/stale before mutation, with a fixed safe reason and no newly
latched failed_cleanup solely for that refusal. Existing uncertainty stays sticky.
Admitted pull-state prechecks retain unmerged/MERGE_HEAD and branch-before-pull
rebase clean-tracked checks, ignoring submodule-only dirtiness and allowing
untracked files subject to Git's later collision checks. Without complete original-owner closure, semantic precheck failure
is false/unknown before attribution, without an invented mutating-child exit.
Configured `fetch -- origin` must succeed and settle before one exact post-fetch
origin/refs/heads/<branch> advertisement selects locally available commit U.
Admission U0 is existence only; newly fetched U1 may replace it. Unavailable U2,
deleted/malformed/ambiguous source, probe failure or observed B/L/config/upstream/
transport drift refuses without merge, retry or fallback. FETCH_HEAD and late
tracking contents supply no U provenance. Merge uses literal full U with explicit
`--ff-only`, retaining inherited merge settings and pull.autostash true/false
precedence; absent pull override uses rebase.autostash when resolved rebase is
on, otherwise inherits merge behavior. Git owns stash/apply/conflicts.
If U equals the admitted HEAD L, the refresh instead confirms the complete
identity once more, then the exact branch/HEAD and original deadline/cancellation,
and returns the settled fetch success through the ordinary preparation closure.
There is no ancestry, merge, submodule update or post-merge work on this path.
The final identity covers changes during advertisement/target validation; the
branch/HEAD probes cover those fields changing during that identity's later
config/transport reads. The usual last-window/ABA limitations remain.
After successful merge, effective submodule.recurse requires one supervised
`submodule update --recursive --checkout`, also for local-ahead merge no-ops.
No init/force/remote/rebase workaround or completion after failed merge.
True requires all required children and final exact original-branch/HEAD oracle
AFTER completion: behind ends U; equal stays L=U; local-ahead preserves EXACT L;
divergence refuses FF. Exit0/any descendant of U alone cannot establish freshness.
Any unclosed possible mutating attempt retains uncertainty, including failed
completion after HEAD advances and later no-start/cancel/probe failure. A proven
partial refresh remains false even when its original preparation closes. Equal
HEAD/branch/porcelain or a settled child never proves no effects. Checkout/config/
transport stability remains cooperative despite the participating-runtime lease; last-window/ABA and transactional
correspondence of remote observations remain limitations, with no rollback.
All probes/prechecks/children/final checks and siblings share ONE original 30-second
batch deadline including scan and executor-queue delay. Discovery, lease waiting
and new Git commands stop at 18 seconds, before intent/attempted records. A child
already admitted is stopped at 20 seconds, retaining ten seconds for the existing
TERM/KILL, consuming wait and original records. Those ten seconds pay for up to
2.25 seconds of kill/exit capture, ONE database stall of up to five seconds at any
command or closing-record step (the in-process lock or SQLite writer lock),
up to .5 seconds of SQLite admission margin, and 2.25 seconds for remaining records. With
that single stall and worst legal kill time, original end and closure records
complete, launch proceeds, and incomplete repositories remain false/stale.
A stall of ten seconds or more at command end, or any genuinely unproven end,
still refuses launch. One stall between five and ten seconds, or several stalls,
may close only with complete original proof; otherwise launch is refused.
This bound assumes the other record steps fit their stated allowance; it is not
an OS scheduling guarantee. Final prelaunch validation,
retained lease validation and evidence lock waits keep the original 30-second
deadline, so crossing the new-work cutoff after attempted does not veto that
original launch. Pause, cancel and shutdown checks are unchanged. A proven stop
closes preparation and permits launch with incomplete repositories false/stale;
this includes stopping after fetch/merge or before required submodule work.
Missing end proof or storage stalls exhausting the original deadline still refuse;
no absent-unit inference, proof reconstruction or automatic relaunch is added.
Read-only control output is privately bounded4096B and must
be complete/validated, with lazy object fetching disabled. Child stdout is
discarded; each mutating child's private stderr retains
at most4096 bytes plus bounded read scratch, draining/discarding excess while the
direct child runs. Nonblocking capture permits at most two4096-byte exit-tail
reads, never waiting for descendant EOF or a reader thread. Overflow/incomplete/
failed capture cannot select a specific label. Actual child rc0 remains eligible despite
truncated advisory capture; a post-start read exception remains failure even
if the child later exits0. Direct-child status and actual contained-tree settlement are both required, without a hard
real-time guarantee over OS creation/reap or native persistence. Thread/dream/
wake/Todo await off-loop refresh under the SAME native preparation owner,
joining its worker before cancellation propagates and settlement runs. Timeout
never certifies process-tree quiescence; existing unknown owners remain sticky.
Repository preparation now has a cooperative common-Git-directory descriptor
lease. Literal path/device/inode and stable no-follow lock metadata are pinned;
release closes the descriptor without unlinking or deleting stale locks. Aliases
must converge on the pinned physical directory or refuse. Each batch discovers
physical identities before acquiring leases, refuses duplicate physical entries
with a separate false result for that name, and acquires distinct resources in
(device,inode) order, also used by operator admission. Expected identities are
revalidated inside each lease; aliases never receive a new timeout. The lease lasts through
admission, final validation, actual worker return and evidence completion. All
siblings, queue/lease/host admission, probes and Git commands share the original
30-second batch, with new-work admission ending at 18 seconds and running Git
stopped at 20 seconds to reserve proof/recording time. Current path/config/transport
are revalidated between phases.
Manual Git, hooks, other hosts and arbitrary same-UID writers do not cooperate;
last-window/ABA, OS cleanup and persistence timing limits remain.

Every Git child, including admission/control probes, uses the existing configured
healthy HostSessionSupervisor and opaque backend lifecycle. Refresh admits
`KILLS_TREE_GUARANTEED=GUARANTEED` (Linux unchanged), or exclusively the
`macos-process-group` backend with `KILLS_TREE_BEST_EFFORT=BEST_EFFORT`.
Unhealthy, passthrough, unknown best-effort backends and missing capability
remain pre-child stale refusals. Darwin accepts the residual risk that a Git
descendant leaving both the process group and identity-safe descendant census
(for example setsid plus reparenting) may go undetected. The refresh mutations
are fetch and merge --ff-only, plus recursive submodule checkout when configured;
every detected survivor or uncertain/unavailable census still refuses positive
refresh and latches uncertainty. This is best-effort containment, not a tree
guarantee. Pre-spawn does not prove workspace idleness. Concurrent sessions use
Git's own index/ref locks and the cooperative common-Git-directory lease under
the same concurrency contract on Linux and Darwin; no workspace admission
reservation is implied. There is no uncontained fallback,
synthetic executor session or TaskInvocation.started observation for Git. Each
child launches behind a stdin gate (`/bin/sh` reads one byte, then execs Git with
the same PID and /dev/null stdin) so a sub-second Git exit cannot precede the
backend's scope/limit verification; the body releases it only after `started`
and capture setup, and EOF without the byte exits125 without running Git. The
original Popen consumes its status; actual status and a genuine Boolean-quiescent
host receipt with no survivors/cleanup error are separate facts. Capture stays
private/bounded4096B with draining and at most two exit-tail reads. An admitted
unsettled probe cannot become a harmless unsupported-configuration skip. Async
cancellation stops admission and joins the real worker under its original OrgState
lifetime before evidence completion and lease release. Completion runs in the
same joined off-loop executor mechanism after the actual batch worker returns.
Repository custody precedes binding, root/Pause, move and short DB arbitration.
Worker and completion acquisition, including native owner rechecks, binding/root
gate-map lookups and failure attribution, uses the original remaining deadline;
expired finishing tails acquire only immediately available gates. Closure digest
construction and revalidation share the admitted writer's coherent transaction
and finite SQL/work allowance, without a fresh lock-wait budget. After successful
COMMIT, the original gates still protect receipt/sequence and selected-obligation
publication; clock expiry cannot turn committed closure into a no-write claim.
Failure latches local uncertainty before bounded persistence admission; unavailable
attribution retains UNKNOWN without claiming a persisted update. Human reconcile refuses
known active workers/completion before resource admission and uses immediate
resource/application-lease refusal on the serving loop, including tracker/root
registry mutexes before lookup in their SAME persistent maps. Registry mutexes
release before the returned gates; the already-owned short transaction never
reenters ordinary registry/writer admission. It revalidates the live owner,
binding, root/Pause row, evidence set and physical pins under the acquired gates.
Only already-closed original obligations use the settlement predicate branch.
Successful reconciliation COMMIT retains its actual committed value even if
later context/publication fails; uncertainty requires original-key readback.

Version1 repository_preparation events append to existing audit rows with the
original org/task/agent/reserved SID/invocation/refusal attempt/boot/repository
binding; threads retain their actual INTEGER invocation and other producers their
native occurrence/preparation identity. Contiguous bounded phases distinguish
intent, attempted creation, actual start, consumed status, host finish, worker
return and outer closure. Only finite command kinds/probe codes, PID/start-pin and
opaque receipt references, safe cause and retained-effect dispositions persist.
Closure concerns owned native preparation only: it proves neither absence of
remote/external Git effects nor replay safety. No argv, remote URLs, stderr,
exception text/chains, config/environment or backend
token is public or persisted. Oversized, duplicate, missing or mismatched evidence
refuses rather than truncating into positive proof. Each phase enforces its own
required/forbidden facts; command/probe/request identity remains bound to original
intent and any later supplied handle/PID/start pin must equal the original start.
Historical omitted consumed/finished pins remain supported. Status, capture and
receipt facts cannot contradict the original consumed result. Valid opened/intent/
attempted/started/consumed prefixes and truthful no-start or uncertain finishes
remain appendable and incomplete, without a fabricated closed suffix. Saved
successful reconciliation requires the original explicit closed event as well as
the complete coherent proof. Earlier materialized/scratch
paths remain retained effects; closed original write intervals, native receipts,
worker/outer closure and current ownership must all agree. A retained directory
alone proves neither a live writer nor successful cleanup.

A complete already-persisted proof can close only its selected NEW obligation
before the ordinary Git failure handler. Current original owner, loaded/source/boot
agreement, root/Pause/task/session eligibility, cooperative resource exclusion
and the exact state digest are rechecked under the existing writer. Missing proof,
escaping preparation interval, lost owner or persistence failure keeps sticky
failed_cleanup/UNKNOWN before fallible attribution. No Boolean reset, retry-policy
relaxation, historical overlay, journal rewrite or foreign reservation release is
provided. Existing historical optional cause forms remain supported. In particular,
TASK12738/QA12724 remain unresolved without their unavailable original proof.

The permitted read is `happyranch tasks preparation-recovery TASK --org ORG --json`
(GET /api/v1/orgs/{slug}/tasks/{task_id}/preparation-recovery). Human-only
`happyranch tasks reconcile-preparation TASK --org ORG --from-file ABS --json`
uses POST at the corresponding /reconcile-preparation path and the unchanged
_require_human/bearer/native trust boundary. The closed <=16KiB version1 body has
only operation_key, expected_state_digest, invocation_id and attempt_id. Duplicate
or unknown keys refuse; callers provide no PID, proof, force, retry, successor or
exception. The server derives the original tuple. Missing proof returns a retained
first cause, missing predicates and committed=false; absent original owners are
never reconstructed. Refusal audit persistence is distinct from settlement.

Expected refusals are existing401/403, unknown-task404, invalid-request422,
409 stale_state/active_owner/held/conflicting_history/original_owner_unavailable/
unresolved_preparation and503 storage/control/capability/evidence unavailable.
One key binds one exact body. After transport/COMMIT ambiguity, inspect with
`--operation-key ORIGINAL_KEY` for strict saved readback; do not automatically
reapply or choose a new key. Native process/receipt evidence remains private.
Source delivery grants no live inspect/apply against historical ownership,
deployment/restart, historical clearance, retry allocation or E2E acceptance.
Behavioral/native/proof results are NOT RUN unless separately attributed; Python
units remain RETIRED and general integration INCLUDING callback SKIPPED24342.

Dynamic attachment registers its strong child and native submission ticket before
cancellable work, captures the actual loaded/unpublished DB and native close
outcome, and joins each native interval through repeated cancellation. Loop queue,
session, host and thread references are wired before native profile validation
publishes into the original map within the original profile lease interval.
Returned notification rediscovery keeps its existing owner and waits for actual
loop task/thread queue puts before retirement. Their actual outcomes are retained
before submission. An uncertain task put keeps the original attachment owner and
bounded reservation even after native return or caught publication error; a known
callback failure retires that put with its original error. Cancelled bridges and
map absence prove no retirement, and no automatic uncertainty clearance is added.
Published attachments survive later errors;
unknown submission/return/constructor close retains its original handle and blocks
shutdown/removal/swap, without a second speculative close.
All shared-map iterations use finite captures. The state mutex covers only map
membership and in-memory reader bookkeeping, never I/O/DB/profile acquisition,
worker join or await. Native profile/metrics readers and ordinary request
attachments retain DB lifetime independently of runner admission. The selected
thread/task/job event responses end their endpoint reader before transport and
capture their original attachment for each lazy DB replay or job poll. EventBus
registration/replay/cleanup stay on the original bus, without a DB reader during
idle waits or sends. A detached/replaced attachment refuses later DB reads rather
than resolving its slug again. Fully materialized task attachments and audit
bodies need no transport reader; audit retains its original budget/identity fence
without later SQL. Detach/close
atomically refuse active readers and fence new captures; runtime swap closes
capture admission at its final preflight before registry effects, then renews the
original map/profile identity on replacement. Shutdown fences native insertion and
joins attachment children before host/DB close. Source/static evidence establishes
no behavioral readiness, hard completion bound or new launch permission.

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
A held org can be released only by explicit Founder-authorized settlement with
`scripts/settle_native_writer.py --runtime-root R --org ORG --writer-id ID
--justification TEXT [--apply]` after verifying the failed writer left no
partial effect. It refuses while any process has the org database open, refuses
`disk_sweep` and non-UNKNOWN records, rewrites only the named terminal record to
`settled` and, in the same transaction, appends a
`native_writer_founder_settlement` audit row retaining the original payload,
actor and justification. Restart the daemon afterwards.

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

Both runtime POST routes retire the old Direct Connect ledger, including the
idle memory ledger, and publish the selected root's ledger, wrapper destination,
coordinator and attachments together. Even on empty and same-root switches,
a Direct Connect reader causes 409 `attachment_readers_in_flight` before
registry or directory effects. This covers the awaited connect body, status,
commit, retry, forget, companion mint and the generic submit exclusion. The
sweep retains that reader through the actual projection thread return, including
its per-item lookup of attached content. Cancelling its waiter cannot release
the ledger. The reader admits the first receipt. Before each subsequent
receipt the sweep checks the shutdown fence, even after a failed attempt.
Unstarted receipts stay pending for the next sweep on that root. Final close
stops admission and drains readers before closing orgs or the adopted
ledger. Failed retirement keeps admission closed
for requests and sweeps. Construction unwind accounts for local ledger and
metrics handles even if ledger initialization itself failed.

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

**Startup refusal safety (THR308seq133/127, ROOT12801).** Private Database-owned
startup reads reuse scalar candidate catalogues in discovery and exact getters
only within one exact Database/connection/invocation and stable coherent epochs.
Fresh projections retain optional authenticated immutable scalar anchors for
exclusion. An anchored exact/read/refusal failure quarantines its root before
bounded logging; pending also excludes later same-root attempts. Missing attribution fails task recovery
globally. Readable inert admissions still use the shipping completion/parser,
including legacy fallback, with zero classification writes/fence; standing B below may close independently authenticated terminal-root candidates after the loop. Absent admission proof alone
is no new eligibility rule. The existing refusal writer independently authenticates
current ownership, and only fresh committed `refused` owns its existing tails.
No early diagnostic append/replacement writer is added; local exclusion/logs are
not durable fencing. Actual writer phases and owned read cleanup determine clean
recovery. Failed cleanup, unresolved raised COMMIT, replaced/unusable connection
or unexpected transaction abort startup before later effects and suppress the
entire daemon finally worktree batch. Caller read transactions remain untouched;
the full sweep rejects them before Pause/workflow work. Earlier genuine commits
remain intact. General readers/writers and generic coherent_read_view retain
their contracts. Outside autocommit connection/data_version/total_changes/
main.schema_version bookends enclose a pinned main-table snapshot under the RLock;
only main alone or main plus positively empty connection-local TEMP is eligible.
Workflow integrity validation can initialize that empty TEMP. Its actual integer
temp.schema_version joins both bookends and retained epochs; absent TEMP stays
absent without probing it. Every attachment/unknown database shape and every
nonempty TEMP, including nonshadowing objects, disables sharing. TEMP create/drop
ending empty changes the epoch, and a moved/nonempty closure discards speculative
output before the existing clean uncached fallback. Default isolation, legacy
autocommit and read_uncommitted=0 guards remain required;
no hit/target/absence/anchor escapes before clean matching closure. Movement or
unavailable tokens discard the whole memo; only clean ownership/cleanup permits
one fresh uncached coherent fallback. Caller transactions bypass sharing.
Canonical/result/binding/owner checks and shipping parsing remain fresh.
THR308seq280 / ROOT14157 replaces the historical ROOT12914 graph retention
and 8-root/4096-row/8MiB/16-position machinery. First chronological use fully
fetches and ordinarily decodes ALL truthy root audit payloads, including heavy
histories and unrelated LAST siblings. Reduce through raw selected keys to
zero/one/many cardinalities and unique INTEGER IDs; release the full root graph
and reduction frame before the next root. Each chronological projection reads
at most two selected rows fresh by id AND root and reapplies predicates/closed
checks. Point failures escape benign absence adapters. Unsupported descriptors
use the original full path at their own ordinal. Fresh auth/results/parser and
independent writer checks remain; no arbitrary I/O-fault trace equivalence is
claimed. Only scalar plans/catalogues and existing scalar outputs survive across
roots. Invalidation releases all catalogue evidence; last exact use (including
skips) and exit release remaining ownership. Raw plans authorize no result.
Memory includes actual maps/wrappers, initial attempt TEXT, scalar outputs,
one root's raw/decoded/reducer peak, current selected buffers, full results and
SQLite/native allocations; no hard RSS/time or old retained-byte bound follows.
Six cases/counts/lifetimes/timings/speed are NOT RUN, sensitivity PROOF NOT RUN;
ROOT14157 explicitly accepts the source-delivery gap. Historical ROOT12914 and
ROOT12801 receipts retain their own attribution. Independent review and scoped
QA remain mandatory; units RETIRED, integration SKIPPED24342.

### Synchronous startup observations

THR308seq280 records monotonic fixed-phase success/incomplete timings at actual
owners, with no new readiness/cleanup action. Normal startup begins after
maintenance exclusion, before daemon-home initialization; it excludes process
bootstrap before that origin. Under THR308seq353/354, two additive
`startup_timing` phases measure that earlier work: `launcher` runs from the
first timestamp in `scripts/daemon.sh start` to entry into the daemon package,
and `imports` runs from that package entry to the unchanged backend origin
(including module imports, logging setup and argument parsing). The package
captures wall and monotonic clocks before heavy imports, including under
`python -m runtime.daemon` and its canonical-module reimport. The launcher
passes `HAPPYRANCH_LAUNCHER_START_EPOCH` only to its child: Bash's
`EPOCHREALTIME` when available, otherwise portable `date +%s` with second
precision (up to one second of overstatement). No uv preflight is removed.
`launcher` is a cross-process wall-clock difference; `imports` and the
existing backend observations use monotonic time. Wall-clock adjustments
between launcher and package entry can distort the launcher measurement.
Missing, malformed, nonfinite, nonpositive or future launcher timestamps log
`phase=launcher outcome=unavailable seconds=None` without refusing startup;
missing process clocks similarly make their spans unavailable.

Additional fixed `startup_timing` spans cover `startup_workflow_handoffs`,
`org_startup_sequential_settlement`, `startup_wiring_and_workers` and its nested
`org_rediscover_continuation`. Between job-liveness observation and projection
loading, `startup_stale_pending_jobs`, `startup_blocked_job_resume`,
`startup_pause_discovery`, `startup_thread_catchup` and `startup_scheduler_setup`
identify recovery/scheduler work. `reaper_first_sweep` measures the first reached
periodic pass after its initial sleep. Scheduler setup and the first reaper pass
emit their completion marker only on completion; the other spans also report
incomplete unwinds. These nested observations do not change the disjoint
startup partition or supply readiness evidence.

`org_load` covers preflight through return or
failed unpublished close. `org_database`, `org_workflow_schema` (first locked
validation), and `org_workflow_revalidation` are nested load
children. Additional fixed phases append `org=<slug>` to the same daemon INFO
format, once per reached phase per org:

| Phase | Source call or interval |
| --- | --- |
| `org_team_move_schema` | `install_team_move_schema` |
| `org_cutover_recovery` | `WorkflowCutoverStore.recover_authorized`, including its public `get` |
| `org_pause_schema` | `install_pause_schema` and `TaskPauseStore` construction |
| `org_task_ownership` | `install_task_ownership`, including its complete target read |
| `org_teams_load` | `TeamsRegistry.load` |
| `org_settings` | settings seed/backfill and their existing exception handling |
| `org_teams_validation` | `validate_team_membership` |
| `org_orchestrator` | `Orchestrator` construction |
| `org_pause_restore` | `restore_pause_preparations` |
| `org_state` | `OrgState` construction |
| `org_startup_owner` | native writer history, active journal and native owner inspection, with existing hold handling |
| `org_naming` | `load_names`: unchanged transactional proof without a reservation, otherwise the original reserved `refresh_names(install=True)`; failures retain UNKNOWN |
| `org_workflow_authority` | `recover_or_publish` and its existing exception handling |
| `org_coding_builtin` | `ensure_registered` |
| `org_rediscover_coding` | `_rediscover_returned` calling Coding `rediscover_returned` |
| `org_rediscover_sequential` | `_rediscover_returned` calling sequential `rediscover_returned` |

The gap from workflow schema validation to revalidation includes team-move
validation, cutover recovery and Pause setup. The gap from revalidation to
`startup_workflow_validation` includes ownership, roster/settings, construction,
Pause restore, startup owner inspection, naming, authority publication and
built-in registration. Cutover/ownership/naming zero-write targets may reuse
under Decision 1's complete bookends; changed targets retain their full reader.
The naming loader now omits its reservation/audit pair only for a successfully
committed unchanged proof (Decision 4). Failed or would-write loads still reserve
and invalidate reuse. Public reads remain complete. These source boundaries do
not establish how many seconds each call took on a prior boot. Imports between
spans, migration guidance and small assignments remain load residual. A phase
is complete if its bracket returns normally, including existing caught failures;
propagated exceptions record incomplete. Unreached phases emit no line. Dynamic
attachment uses the same rediscovery observations. No per-row logs are added.

`authority_discovery` includes coherent views/bookends/materialization/fallback;
`authority_exact` includes chronological current reads/results/parser/refusal,
tails and skips. `thread_recovery` covers Branch6 delivery validation, all
cutover/reply/exchange recovery, orphan reaping COMMIT and move runnable tokens.
`sweep` ends after its actual finally disposition, including unsafe suppression.
`build_state` is inclusive of loads/recovery/publication. `lifespan_pre_yield`
ends just before yield; scheduled work is not thereby complete. Pre-yield failure
adds no teardown that the original path did not own.

Only `_DiagnosticServer.startup` returning from real same-app ASGI/listener
startup with started true and no server/lifespan exit request records
`normal_startup outcome=serving`. Port/PID files and the earlier listening log
are pre-server markers. `server_startup` stops at that check before best-effort
signals; `diagnostic_signals` is separate. Failures retain reached spans and
`normal_startup outcome=incomplete`, without a completed partition. A serving
partition's existing backend fields sum disjoint `org_load`,
`authority_discovery`, `authority_exact`, `thread_recovery` and
`remaining_startup` (backend total less those four). Their meanings and values,
and `normal_startup outcome=serving seconds`, remain backend-only. The
`startup_partition outcome=serving seconds` dictionary additionally contains
`launcher`, `imports` and `launcher_to_serving`; the last is the aggregate
launcher + imports + backend seconds, or `None` if an earlier span is
unavailable. Do not sum that aggregate back into the partition. Missing
pre-backend spans do not suppress the existing backend partition. Inclusive
build/sweep/schema/lifespan/server times are NEVER added to that partition.
Caught org-load failures still contribute their elapsed work, not an assertion
that every org attached successfully. Missing timing suppresses a completed
partition. These are cooperative monotonic observations, not hard deadlines.

One aggregate authority counter record separates discovery/exact full-history
fetch attempts/completions/rows and truthy decodes from selected-row work,
materializations/reuse/rebuilds/fallbacks and fixed invalidation reasons,
current/peak scalar entries and exact classifications/result-list calls/rows.
Existing final startup_authority_counts also records fixed metadata reasons:
unsupported databases, nonempty TEMP, isolation, autocommit, read_uncommitted,
invalid integers and metadata failure, plus TEMP-schema epoch movement.
Anchor-result reads are counted separately; no generic result-JSON count is
claimed. Fixed labels/outcomes/counts only: no identities, payloads, SQL or
exception dumps, no per-attempt log stream or extra evidence scans. Clock/log
failure cannot replace startup/cleanup outcomes. Later normal operator startup
may observe success metrics; it cannot prove all six failure/equivalence cases
or establish historical/under10s improvement. Source delivery authorizes no
restart/deployment, a checkpoint or history deletion. Standing B (THR308seq366/367) separately authorizes source for terminal-root inert closure as described below.

**Ordinary callback omission (THR308seq384 T-0).** New clearly ordinary
callbacks on `no_v2` ordinary tasks omit attempts, admitted audits and owner
tokens, retaining an immutable result marker for authenticated exact replay.
Generic audit streams have no `admitted` event for those decisions. Startup and
crash recovery retain their existing rules and simply do not sweep absent rows;
existing attempts, the broader inert classifier and B capture stay unchanged,
including done-R2 on live continuation roots. See the
[admission/replay and narrowed downgrade contract](authority-policy.md#ordinary-callback-omission-thr-308-seq384-d-t0-r2).

**Standing B startup closure (THR308seq366/367).** On every boot, after the
exact loop and within its open Database-owned reader, eligible authenticated
inert terminal-root attempts close to admitted/`inert_closed`/NULL. The exact
CHECK/guard initializer rebuild preserves retained bytes/FKs; compatible code is
required at the schema boundary and after B runs. Live/escalated, fenced/failed,
obligation-bearing, owner-present/unavailable or changed-result candidates skip.
At most 256 rows/transaction, SAVEPOINT per row, a separate strict inert-close
audit and read-back before COMMIT add no task/Q/thread/deletion effect. Only
confirmed clean pre-COMMIT rollback plus post-writer checks continue; uncertain
BEGIN/COMMIT, cleanup/SAVEPOINT or connection outcomes abort as sticky unsafe
(`inert_close_transaction` for writer custody failure), suppressing the entire
finally worktree batch. Earlier commits survive; an uncertain batch is unknown.
The existing aggregate adds `inert_closed`, `inert_close_skipped:<category>` and
`inert_close_batches`, without per-row logs. Activation uses the merge commit;
a separately authorized operator reads first/second-boot authority_discovery/
authority_exact spans, these counters and startup_partition. Second boot should
find no newly closable rows absent new eligibility. No latency/savings or under10s
claim is proven. See [the strict contract](authority-policy.md#standing-startup-inert-closure-thr-308-seq366367-task-14648).

**Task-scoped audit lookup (THR-278).** Generic `Database` initialization installs
the nonunique, nonpartial `idx_audit_log_task_id` on `audit_log(task_id)` for fresh
and existing databases. Literal task/config/thread/artifact scope values, audit
IDs, payload decoding and ascending-ID results remain unchanged. The index is
included in independent complete legacy v1 schema references and actual
observed-only v2 schema diagnostics. Failed-claim residue and malformed-attempt
startup fences retain their existing behavior. Source delivery, installed
schema, live startup timing and reviewer settings are separate evidence;
installation and compatible-code rollback guidance is in the runtime guide.
The initializer also installs and authenticates explicit nonunique/nonpartial
`idx_audit_log_action ON audit_log(action)`, one ascending BINARY key with an
implicit rowid tail. Wrong same-name definitions refuse without repair. Current
independent complete references include it; historical preimages stay unchanged.
Strict older readers may refuse; compatible-reader rollback preserves index/history.

- **Atomic pending parent-wake admission.** Receipt-owned cleanup tails and startup recovery can produce the same bounded parent wake concurrently. Every shipping parent-wake producer and the startup delegated/blocked-job dedupe paths use `TaskQueue.enqueue_if_absent`, which claims an ephemeral per-task reservation under the queue lock, runs generation-aware/DB-aware publication with that lock released, then clears the reservation on success, refusal, or failure. A concurrent bounded producer loses to either the reservation or an actual pending item. Dequeue atomically ends pending suppression so a later legitimate transition can wake the task again; unrelated FIFO ordering and ordinary non-coalescing enqueue are unchanged. Tests join every cleanup worker they create before another sweep, queue assertions, or shared `jobs_runner` restoration because durable settlement is not cleanup completion.
- **Graceful daemon shutdown preserves blocked-on-job recovery.** Uvicorn first bounds its open-HTTP/request-task drain to 5 seconds, then cancels remaining requests (including SSE) and enters lifespan teardown. The unchanged 60-second wrapper budget therefore reserves 30 seconds for job grace, up to 5 seconds for finalizers, and 20 seconds for other drains/overhead; this is not an overall hard cleanup deadline and does not waive native quiescence or DB-close barriers. Lifespan teardown first closes runner/attachment and task-queue producer admission, then fences job-terminal resume hooks and sends TERM before the first await and producer-runner drain. A Process already awaiting spawn is signalled on binding. The existing `TaskQueue.stop()` consumer/native drain stays after the runner/reaper drains. The final job phase waits out the remainder of 30 seconds from actual TERM, sends KILL and awaits finalizers before diagnostics drain and DB close. Daemon stop wrappers allow 60 seconds before KILL. This is THR-357 Fix 3 mitigation for graceful stops only. Jobs left running by a crash follow [automatic retained-job settlement](jobs-and-cleanup.md#automatic-retained-job-settlement); the rest of #1276 remains on hold. Startup job wiring resets the process-local resume fence. A genuinely owned signal request preserves the first actual timeout/cap/task/shutdown/Stop cause; a natural pre-signal exit keeps its result. The original job owner commits its row, terminal audit, producer observation and strict Pause disposition together; persistence failure remains unknown, never a fabricated terminal result. The stopped queue refuses `enqueue`, `put_nowait`, and `enqueue_if_absent` (`False`), so a terminal-job hook cannot claim the waiter during teardown. The task stays `in_progress(blocked_on_job)` with its session unchanged; startup Branch 3, the lifespan scan and the 30-second sweep rediscover only genuine all-terminal waits, subject to cancellation and Pause admission. Branch 3 and the sweep add a wake only when none is pending; the lifespan scan uses the ordinary enqueue, and the task claim admits only one. Unproven running jobs remain running/unknown. Resume headers and non-JSON `happyranch jobs show` expose the stored reason and exit code; the existing `task_resumed_from_jobs.job_outcomes` status values remain unchanged.


## Sequential ownership startup/recovery hold (THR336 U3a)

OrgState attaches the holding-only `SequentialDispatcher` beside the historical
Coding dispatcher and mirrors it to its orchestrator and DB. This constructs
no storage, writer or engine and installs/upgrades nothing. A selected
`seq_source_waiting`, `seq_carrier` or `seq_visit` is exposed only with that
same-org attachment; without it, classification is `reconciliation_required`.
Both selections remain held. Startup/recovery routing returns owned without
legacy recovery, enqueue or sequential dispatch. Queue admission refuses and
heartbeat/PID publication cannot write through ordinary task paths. Enqueue
emits the ownership hold warning; Pause discovery keeps sequential work held
and marks downstream execution evidence incomplete. Existing non-legacy zombie,
host, session, result-action and parent gates remain in force.

U3a supplies no producer, admission, launch, callback/transition engine or caller
return. No startup schema upgrade, real-org install, live migration, deploy,
restart or activation is authorized. See [the U3a source boundary](reusable-workflows.md#u3a-ownership-union-and-holding-attachment).


## Sequential original-owner settlement consumer (U3d-1)

A genuine selected visit callback retains its exact canonical summary wrapper in
its original INTEGER native result; callback acceptance sets no sequential result
quartet/output. Original host terminal then positive original outer settlement
COMMIT precede fresh authority capture and explicit original run/visit/result
advance. Terminal's request identity, attempt0, observed original handle/backend,
Boolean quiescence, cleanup clean/term/kill, empty survivors and absent cleanup
error follow Coding's line-parallel safe predicate. U3d-2 still owns all sequential
producers of those inputs; queue admission remains False. The settle-finally
sequential call follows Coding with the same exception/add_note preservation.
Other owners are a no-op.

Evidence carries bounded JSON proof with NULL SQL native identity columns and PK
reads only; imported check_evidence_size bounds each body to16384 bytes. Retained no-wait
callback discovery uses the existing indexed task/agent LIMIT2, then exact PK;
no latest/foreign adoption. Safe receipt alone is distinct from completed native
callback and positive original outer cleanup/close/release. Absent or unsafe proof
never advances; F-1 option(i) leaves sequential active/running after session ended
meaning stalled, with cancellation as exit, without fabricating held/result/event.
Restart has no reconstruction authority for an unclosed native invocation. Current
engine-2 authenticated closed job waits may admit a new same-visit segment; a
retained carrier alone remains evidence only.

Sequential Usage is independent of these proofs. Once the final executor
payload reaches the orchestrator, it observes supplied Usage after the normal
session end or during unwind, before attachment cleanup and report lookup.
An accounting failure grants no new launch, retry, closure or settlement.

Fresh sequential accept, transition and terminal return share one atomic writer;
notification is after COMMIT. Original-source stable transition/return keys are
purpose-separated. CAS=c before accept, c for transition, c+1 for terminal return;
event sequences c+2/c+3, final CAS c+2. Original replay recovers transition.prior_cas,
never later current CAS, and performs no replacement allocation or partial-pair
repair. Cancellation precedes both paths. Native/terminal/outer commits survive a
later sequential refusal. Engine scopes remain separate; no redundant validator.
U3f supplies the current document-only capability/recipient witnesses described
below; repository/mixed graphs remain unavailable U4/U5 dependencies. Unsigned
carrier claims confer none. Existing native-summary visibility applies.
No actual callback/terminal/outer/advance or V3 behavioral acceptance is claimed.


## Sequential original-owner failure boundaries (U1 hardening)

Persisted `seq_visit` ownership precedes ordinary manager policy, binding and
callback behavior; see [authority policy](authority-policy.md#authenticated-sequential-visits-u1-hardening).
Native closure and business settlement remain separate. After authentic original
host terminal **and** positive outer closure, blocked/failed callbacks after a
clean exit, absent callbacks, invalid/oversized output and unknown outcomes Hold
by default. Timeout/non-success host causes retain precedence. Native status,
original INTEGER result/findings and spent allowances remain unchanged. A missing
callback keeps result IDs NULL and creates no result, output or successor.

The existing deferred-FK writer commits Held and exactly one causal addressed
initiator inbox item together. Repeated settlement authenticates the held history
and allocates nothing. A saved `terminal_outcome_unhandled` fallback authenticates
its original closure digests/result and non-advancing disposition even when a
later classifier knows a more specific cause. Authentication/history failures do
not become fallback success.
Saved pre-U1 `result_bad_shape`, `result_too_large`, `unknown_outcome` and
`revision_limit_exhausted` labels are rechecked under their original output
predicates, including blocked/failed callbacks after clean host exit. Their
original closure bytes and ownership checks still apply. New events prioritize
negative callback status; replay neither relabels nor rewrites saved events.

Before any native removal, the **original invocation** may record a bounded
`workflow_seq_native_launch_failure` intent (`workflow-sequential-native-launch-failure@1`,
existing task audit scope). P0 requires that reservation/journal/effects/launch
were never entered, with explicit not-created facts. P1 requires committed clean
preparation, no effects/COMMIT/possible launch, positive safe outer cleanup and
original close/removal plus `release_task(failed=False)` removal. One closed
receipt references the committed intent and the original tuple/fingerprint. It is
no-launch proof, never terminal-process evidence. Receipt-backed business Hold
leaves the native pending/unbound task truthful. A single-use local disposition
prevents a later failed tail from re-closing that owner.
For an observed original P1 exception, sequential dispatch hands execution
failure to the original tail without first marking outer teardown incomplete.
The real outer cleanup batch must still return safe before close/release can
qualify. Cleanup failure, sticky unknown and possible launch remain fenced;
Pause, team-move and authority deferrals keep their existing paths.

P2 requires complete original preparation/scratch/outer proof. The current scratch
unwind provides no complete certificate for this path: it remains U, never a
positive receipt inferred from compensation. U0 uncertain prepare/journal/binding,
U1 workspace/skills/repository effects, U2 scratch failure, U3 entered launch COMMIT,
U4 durable possible-launch and U5 uncertain spawn retain sticky native obligations.
Failed close/release/receipt storage also stays unsettled. Exceptions and false
executor returns share this original-owner observation. Pause/team/authority
admission deferrals remain distinct. No missing PID, exception text, false return
or read-back absence proves no launch.

During generic native history replay, the active queued visit may have one
`unsettled` disposition at `preparation_effects`. The reader authenticates
the pending task, original fingerprint and exact sequential invocation in the
root Pause journal with `phase=unknown` and `execution_unknown=true`. Missing,
duplicate or conflicting evidence still refuses. This permits loading the org
with the affected visit fenced. Dispatch remains blocked and consumers that
require closure still receive `launch_failure_unsettled`. No proof, event,
result or new invocation is created by validation.

Founder cancellation can cancel the source, carrier and step while the
workflow remains running with progress `cancelling`. Both mixed cancellation
paths validate the new fences before stamping the tasks. Only that validation
may see a pending, unstamped step for a cancelling run. It matches the exact
org, source, run, active visit, task, new Founder event and resulting CAS.
A full-source read can revisit earlier moves from the same loop. Ordinary
reads stay strict even on the writer connection. The writer discards these
identities before stamping. A refusal rolls back the entire write.

For a cancelling run, committed and checkpoint replay require a cancelled
step with the writer's UTC `cancelled_at` (seconds or six fractional digits,
`+00:00`) and no completion timestamp. Both stages require the verified
`founder_cancel` event for that source and active visit, the original pending
fingerprint, the recorded failure and the matching unknown journal entry.
Until the original deadline the visit stays queued and unbound. At expiry
the run finishes Failed with one addressed **Shutdown unconfirmed** notice.
Replay follows the shutdown receipt back to the same Founder fence and
requires the deselected Cancelled visit and the original step stamp. The
unknown journal remains intact. Redispatch, positive native closure and
workspace reuse stay blocked. A queued-only reader rejects committed
cancellation history. Keep a compatible reader on rollback.

An intent/unsettled/closed disposition awaiting settlement, or an unresolved native
owner, fences fresh queue delivery **before** another SID/reservation/preparation.
There is at most one intent and one final disposition per original visit/invocation;
five redeliveries add nothing. Interrupted intent cannot reconstruct a positive
receipt. Original unknowns, cancellation, safety predicates and history budgets
are preserved. Storage failure retains the in-memory barrier; restart safety is
unverified without durable original facts. Native execution reconstruction/retry
remains unavailable. The U2 business sweep below consumes authentic closed
evidence without reconstructing native execution.

The older U3d-2 checkpoint below describes that original delivery. Its former
blanket recovery limitation does not override this current original-owner closure
and business-settlement distinction.

## Startup metrics sampling

After actual listener startup, the first metrics snapshot runs on a joined
native worker. Work-hours and schedule-loop snapshots use the same native
writer. A nonblocking per-state claim serializes collection, durable append,
retention pruning and telemetry, preserving the existing successful-write
throttle and failure clocks. Competing sampler calls leave the active writer
in charge. DB-lock waits and pruning never run on the event loop. Shutdown
stops new sampling, cancels and joins the startup sampler alongside scheduler
runners before org DB closure; cancellation does not abandon a native read.
This changes scheduling only, not metric payloads, retention or admission.

## Sequential closed-visit rediscovery (U2 hardening)

Before task workers start, `discover_completed_workflow_handoffs` calls
`sequential_settlement.sweep_sequential(publish=False)`: closed-visit settlement
and stall observation stay before workers. Thread/main-loop attachment then awaits
`_rediscover_returned` on a joined native worker, publishing continuation work
once with fresh wake checks. Its existing notification adapter marshals only
raw task/thread insertion to the main loop and retains each insertion outcome.
The original org runner lifetime encloses the native join and publication;
cancellation joins that worker before propagating and never starts task workers.
Normal task workers start only after all startup publication returns.
No result or history certificate is cached across these functions; settlement
writes and authority changes are followed by the original fresh validation.
The reaper's blocking DB work runs on joined native workers: sequential page
reads, candidate admission transactions, publication discovery, stall observation,
Pause rediscovery and ordinary zombie scanning. Coroutine writer/teams/DB gates
remain on the main loop; a candidate's entire synchronous transaction finishes
on one worker before those gates release. Cancellation joins that same worker
before unwinding ownership. DB-aware publication runs natively; TaskQueue binds
the main loop and marshals only raw insertion back to it, returning the actual
insertion outcome before acknowledgement. Pause job-launch coroutines are
submitted back to the main loop outside every DB context. Their synchronous
producer lookup/reservation/settlement, job admission and session/root writer
run on joined workers; the coroutine DB gate stays on the loop. Job task and
callback installation stay on the loop behind a launch gate, opened only after
the original native registration validation retires. The same registered job
owner retains the subsequent execution and terminal-persistence lifecycle.
Periodic sweeps, standalone sequential sweeps and Pause discovery register with
the original OrgState's existing runner lifetime before native submission.
Unload/replacement/close refuse that attachment while registered; shutdown
cancels and joins the reaper in its existing runner drain before DB close.
Cancellation still propagates after either successful or failed native
retirement, preserving a native failure as the cancellation cause.

The reaper sleeps one normal interval (30 seconds) before its first full sweep,
then retains its existing sweep-plus-interval cadence. A completion after startup
publication remains in durable native/event/inbox/outbox history for the next
normal pass; no startup queue hint is its sole recovery owner. Discovery adds at
most that normal interval, plus sweep/queue processing under the existing fair
scan, storage, authority and finite-capacity conditions, not an execution SLA.
It traverses engine-v2 running runs in keyset pages of 32, including selected
terminal native tasks omitted from ordinary recovery and unbound queued visits
with original no-launch receipts. Progress text does not select candidates.
Each candidate uses current authority, the original ownership tuple and the U1
closure/history/atomic Held-inbox writer. Conflicting live invocation or persisted
native journal obligations refuse; unknown is never cleared. Cancelling runs
use the existing cancellation finish writer. One refusal rolls back that
candidate and does not prevent later candidates, publication or observation.
Cursors only aid traversal; restart rechecks the same durable history. Original
pins, results, limits, spent counters and finite reader allowances remain intact.

The continuation owner periodically retries committed visit outbox and initiator
inbox publication in independent pages of 32. Its existing readiness, Pause,
live/job/ordinary dependency barriers and `enqueue_if_absent` remain controlling.
One causal event has exactly one durable inbox item for its recorded initiator;
queue hints may be redelivered/coalesced across boots. Terminal/unavailable
initiators are never replaced by another recipient. Wiring calls
`rediscover(diagnostics=False)` to defer its separate diagnostic dependency
observations until the normal periodic sweep. Periodic/default rediscovery warns
about a pending unavailable or terminal initiator only while its wait set has
a running or held run. Unconsumed events and final decision receipts can remain
pending after all runs finish. A pending `initiator_terminal` warning appears
once per org source per daemon, and again after observing a different
disposition. Every diagnostic pass still observes the source. Before loading orgs the
daemon builds immutable schema references from literal DDL. Each read charges
reference work and compares the complete current candidate.
`wake` always performs its own fresh source fence,
cancellation drain and readiness check. No diagnostic result feeds wake. Full
startup/load/bootstrap sequential-history certification (STOP-1), all protecting
checks and all reader/size/deadline limits stay unchanged.

An independent SELECT-only observer uses logger
`happyranch.workflows.sequential_settlement`. For a non-Held unfinished run with
no verified live session and an unchanged fingerprint for five minutes it emits
one bounded `sequential_stall` warning per fingerprint. CAS/event, active visit,
native status/result, SID and original evidence identities count as progress;
heartbeats and queue redelivery do not. Time is monotonic; a valid terminal
completion timestamp may seed prior age, otherwise observation begins now.
Finished/Held observations retire; at most 4096 fingerprints are retained.
Partial pages/capacity/read errors emit `observation_incomplete`; settlement and
publication errors have separate diagnostics. No partial scan proves absence of
stalls. Alarm execution needs neither authority nor wake success and changes no
business data, notifications, settings or native custody. Missing liveness is
not death proof. Eventual progress remains conditional on fair scans, storage,
current authority and existing finite history capacity.

## Sequential launch ownership and backout (U3d-2)

Source ports follow queue admission → native prepare → native claim → U3c
session_bound → launch commitment → observed original handle → current PID.
Source-outer evidence is a deterministic PK point read and must be positive;
U3e alone will produce it. No U3s venue-start call or settings publication is
attached here, and defaults remain Disabled. Source delivery authorizes no live
DB/install/migration, activation, restart, deployment or V3 execution.

The actual queue invocation has owner `sequential`, its original SID and host
request key. Current-authority ownership surrounds the same native synchronous
commit; no await or filesystem/network operation occurs inside its writer.
U3c owns running/SID changes. Selected-run validation closes the final native
journal save at possible_launch; the Coding schema validator stays in place for
Coding. Original request and handle feed the unchanged U3d-1 terminal/outer
consumer. Positive host paths remain UNVERIFIED (V3).

**Historical U3d-2 checkpoint (native execution recovery, not U1 business settlement):** Sequential retries are refused. Deferred continuation raises
`sequential_native_recovery_unavailable`; startup recovery holds source, carrier
and visits. No missing handle/PID or ended SID proves cleanup. Heartbeat emits
neither native task stamps nor audit rows.

SB-8 adds only `sequential` to the persisted Pause owner vocabulary. Older code
cannot validate a root retaining that owner: **roll back only with no nonterminal sequential Pause entries**. This consequence becomes relevant only after U3e
and separately authorized live admission; it is not permission to clear journals
or infer settlement. Existing U3d-1 settlement hunks remain byte-preserved.

### U3e-2 returned-only caller rediscovery

This retained older-family return owner is separate from the U2 generic @2
Held/inbox publication above. Startup/dynamic attachment rediscovery has an
explicit sequential-owner branch.
It independently validates complete history, discovers only actual committed
`returned`/`run_return` obligations, and calls the same postcommit consumer as the
terminal dispatcher tail. Terminal sources need this branch because ordinary
nonterminal recovery does not scan them. Completed-without-return has no caller
effect. A failed/exhausted reader cannot fall back to ordinary launch or wake.

The consumer rebuilds existing source/carrier histories and asks the original
source's existing parent helper to publish on the supplied attachment queue (or
the ordinary orchestrator queue when omitted). Parked/lineage/generation and
`enqueue_if_absent` checks remain. Re-entry can repair a missed parent enqueue,
but queue insertion is not durable delivery/execution acknowledgement. Outbox
bytes remain immutable and are never marked consumed. Thread follow-up/SYSTEM/
invocation minting are not invoked, including for retained partial thread rows.
No native visit recovery or original host settlement is inferred. Existing
unknown-owner rules, repository/mixed U5 hold and the rule to
roll back only with no nonterminal sequential Pause entries remain unchanged.
The settings-generation limitation at this U3e-2 checkpoint is historical:
[U9 Option A](../../specs/2026-11-12-sequential-coding-u9.md#mounted-atomic-boundary-and-pin-compatibility-repair-task-15624)
supersedes the newer-generation continuation veto. Admitted runs validate their
original Allowed pins; fresh selection and engine prepare-admission require
latest Allowed settings. Native recovery and settlement uncertainty remain.


## U3e-1a selected-run cancellation

Selected-run cancellation is a business stop. The authority → teams → DB writer
commits the unchanged U3c fence with native cancellation stamps/audits before
the existing route tail invokes opaque prepared/live controls outside locks.
Root worktree transition capture spans that COMMIT; cleanup still follows the
original tail. A successful control, missing PID or absent control is no proof
of original native close/release. In-progress or retained preparation ownership
keeps teardown incomplete; cancellation clears no Pause journal or tracker.
Existing callback/evidence/advance/queue/launch guards refuse fresh effects after
the fence; only an already committed exact native callback can drain unchanged.

The daemon lifespan starts a separate cancellation deadline loop. It uses
two dedicated worker threads, at most one page per attached org in flight
and the existing org runner admission and startup validation gates. Closing
runner admission prevents new work. Cancellation joins the submitted work
before dropping its runner registration or closing databases. The loop
does not use the default executor, queue workers or host seats. It does
not invoke Stop or authorize native release.

A second pool of two workers retries queue publication for pending shutdown
failures. It follows the same attachment lifetime and startup gates. A delayed
queue receipt cannot occupy an expiry worker. Publication uses the original
manager readiness and queue checks. Only the manager's admitted decision
can consume the notice.

A third two-worker pool scans for late closure after shutdown failure.
It pages at most 32 physical run keys at a time up to a fixed high key,
including on layouts whose pending index omits finished runs. It follows
the same runner admission and join rules. Each new pass can rediscover
finished members without an in-memory handoff. An existing step drain
receipt suppresses repeat work. This observer never takes over a Stop,
signals a process or releases native custody.

The observer offers due visit controls to a separate two-worker pool.
Excess work stays on disk for rediscovery. Each worker keeps runner
admission through the return write and releases the database lock before
invoking the original attempt. The supervisor still owns exactly-once
teardown. A blocked call retains its slot through watchdog expiry and
shutdown joins it. No retry can follow a token to a replacement attempt
or reconstruct a control from process metadata.

**Historical U3e-1a settings veto — superseded by U9 Option A.** The following
paragraph preserves the original venue limitation and evidence, not a current
newest-generation continuation requirement:

Cancellation does not call check_venue_start or inspect the marker. **Venue
backout removes the marker; it must not publish Disabled while a run remains
admitted.** The unchanged selected validator rejects any newer settings
generation, including Disabled; such cancellation/return attempts truthfully
refuse and roll back. Marker removal creates no settings generation. This
documented venue limitation grants no settings operation or validator exception.
The existing rule to roll back only with no nonterminal sequential Pause entries
still applies. Real host stop, restart and cancellation race acceptance remain
UNVERIFIED(V3); U3e-1b and native recovery are separate work.

**Current U9 Option A:** authenticated admitted runs keep their original Allowed
generation/digest/admission snapshot through admission replay, lifecycle and the
cancel fence after a newer Allowed or Disabled generation. Fresh
`sequential_start._selection` and engine `_prepare_admission` independently
require latest Allowed settings; invalid/missing/originally Disabled pins refuse.
See [U9's mounted boundary and pin compatibility repair](../../specs/2026-11-12-sequential-coding-u9.md#mounted-atomic-boundary-and-pin-compatibility-repair-task-15624).
Only the historical settings veto is superseded: cancellation still does not
consult the marker, marker removal creates no settings generation, and the
no-nonterminal-sequential-Pause rollback rule remains. Original native/receipt
uncertainty and UNVERIFIED(V3) host-stop/restart/cancellation-race limits remain;
this source contract grants no settings, backout, native recovery or live action.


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
absence of chain/fanout/job wait and independent bindings. R1a treats thread
origin as metadata: eligible ordinary sources/ancestors may originate in a
thread; sequential-owned sources/ancestors still refuse. Only an actually
terminal root source gets the guarded original-thread tail; a parked source
has no tail, and a non-root source only wakes its parent. D1 original limits
are computed inside the writer from the exact pinned settings snapshot; native
allowances are never replenished or converted. Native v2 spend/claim/ack uses only existing uncommitted
APIs and rolls back with the unchanged U3b admission/activation graph.

The source must still be the same live, admitted and attempt-committed ordinary
or v2 invocation after positive `host_terminal`: `unsettled` is False, its journal
phase is `result_processing`, and its bounded native terminal observation records
`success` with no cleanup error. Pause generation, pre-step count and brief digest
must still match, with no execution uncertainty or recovery deadline. Running
before host terminal, unknown, passthrough, non-quiescent, survivor, cleanup-failed,
missing-observation, foreign/stale-owner, paused/cancelled and continuation-envelope
states refuse before graph, native-action or journal writes. This admission check
does not supply the separate original source-outer settlement proof.

The terminal observation is a bounded JSON projection, not the stored receipt.
Linux cleanup observations retain scalar safety facts, member counts, counts for
all five process-check result classes, an explicit `summarized=true`, and SHA-256
of the complete canonical observation (sorted keys, compact separators, ASCII JSON,
no non-finite numbers). Individual identities and paths remain in the full model.
Nonempty sample-gap, enforcement-event and survivor collections carry explicit
count/digest summaries; `survivors == []` remains true only for an actually empty
collection. The existing 16,384-byte native metadata ceiling is unchanged.
Encoding errors clear any previous attempt's observation to `None` and are logged.
They cannot interrupt failed-cleanup handling, reservation terminal settlement or
the journal phase write: those use the actual full receipt. Original engine-2
visit terminal evidence commits before capture, diagnostic encoding or journal
phase writes. It authenticates the live original request/attempt/handle and
selected visit by key, and encodes only the five stored receipt fields. Its
transaction reads no source status, ancestors, definition, history or journal;
it retains the native task/progress projections and original evidence bytes.
For a bound Linux visit the same transaction appends one step audit,
`sequential_host_expected`, with the first terminal proof. This records the
dependency on the original host attempt even if both org publications were
interrupted. It supplies no shutdown or release proof.
The source-outer predicate reads a separate small capture taken before encoding:
the current request/attempt, terminal reason, cleanup-error presence and five
receipt fields (backend, terminal reason, cleanup status, quiescence and survivor
emptiness). A diagnostic failure alone therefore cannot prevent positive
proof for a clean actual receipt. Unsafe or missing receipts still provide no
positive proof, and both captures clear any previous attempt first. Retained
engine-1 and cancellation evidence keep their diagnostic requirements. Cleanup
recovery's full-model inspection and earlier lost proofs remain unchanged.

A terminal-proof write failure still runs the current receipt capture, native
failed-cleanup handling, move-reservation terminal step, journal phase, tracker
clear and root worktree batch exactly once. The original proof exception reaches
the host even if a later tail step raises; the host retains its failed-cleanup
handling, including for `BaseException`. This error is not a contained business
refusal, and cannot authorize a positive outer proof. An unobserved (`None`)
outcome clears both captures. Outer settlement returns quietly without writing
when the run is Held, Finished or cancelled, or the visit is no longer the active
selected running visit, including prelaunch Held refusals. Active visits retain
strict native task/principal/session and original terminal-proof identity checks;
an exact repeated settlement keeps the first proof bytes.

After the original proofs commit, engine-2 settlement contains only typed
refusals certified by the business transaction owner after rollback, before any
Stop publication. This applies to source fencing, finish/accept, source release
validation and the original continuation tail. The cause vocabulary is owned by
`runtime/workflows/sequential_refusals.py`: `root_journal_exhausted`,
`call_budget_exhausted`, `call_deadline_exceeded`, `native_obligation_unsettled`,
`history_allowance_exhausted`, `history_invalid`, `authority_unavailable`.
Meter causes use typed causal attribution, including the journal's existing
charged bytes; history damage is distinct from exhaustion. The proof-seam and
sweep diagnostics emit a closed cause and integer journal charge, never exception
text. Unlisted exceptions report `unclassified` and gain no containment authority.
A contained refusal keeps both proofs and this original session's clean close;
it cannot accept, finish, launch or clear somebody else's native obligation.
Database failures without typed meter attribution, unexpected errors and failures
at/after COMMIT, control delivery or owner sealing retain their prior handling.
The proof writer itself is always outside containment. Founder cancellation,
member control, terminal-source fencing and cancellation-tail refusals expose
the same closed causes. Pure engine-2 cancellation uses targeted selection,
including the cancelled original's settlement: its own native row and ownership,
run, visit or source binding, and real ancestry to the root. Cycle, missing-parent
and cross-root checks remain, with no 512-task family or ancestry limit on this
path. The shared selection helpers run on the caller's original meter and
deadline under the pinned savepoint, query-only, total-change and schema-cookie
protections. Expanded wait-set sources reuse the indexed 32-key unfinished page
(with a 33rd lookahead) on that same meter and keep their membership identity
check and carrier discovery. Unfinished displaced carriers still refuse; finished
families come only from the native descendant walk, and finished displaced
carriers remain logical-audit findings. Source-root cascade and terminal-source
fence cost grows with their selected native subtree, including finished families;
on the recognized pending layout the source expansion itself does not read
finished history. Layouts without that suffix retain the original all-source
expansion and its refusals, including a finished displaced carrier; exact
whole-layout recognition selects the path without installing or repairing storage. The original-batch
callback validator, fence-before-stamp order and owner custody are unchanged.
Every original identity, terminal status, cancellation stamp,
journal, fingerprint, receipt, close and release predicate still applies.
The captured request retains its compatibility choice through owner observation:
an engine-1 or retained member that selected the complete reader keeps that
reader even if the original's narrower ancestry contains only engine-2 rows.
Old layouts also keep the complete reader; a refused targeted read never falls
back. Positive observation still covers only that original, and aggregation,
unknown ownership and root-worktree protections remain independent.
The [terminal worktree checks](../orchestrator-contracts.md#forward-only-terminal-task-worktrees)
also require evidence of the original step's cleanup after shutdown failure.

Engine-2 Start, replacement and queue admission check the destination
agent's workspace in the same database snapshot as their other checks.
Queue admission runs again under the launch writer. An indexed native
task lookup checks for an active fence or a failed cancellation missing
drain. Indexed audit actions identify original tasks for selected replay,
including human closes and returned or outstanding Stop attempts.
A drain row alone cannot authorize reuse. Within one grant check, visit,
run and event reads share charged column metadata on the same connection
and ledger. Each original still requires its own linked events, receipts,
native proofs and any late drain. At grant time the reader extracts the
three clock values from each bounded elapsed receipt and regenerates
the entire ordered record, including the previous digest. It charges the
candidate, copies, sample fields and reconstruction against the same
ledger. A missing or altered link fails the next comparison or the final
witness. Settlement and history keep the full decoded replay.
The launch writer repeats the check
even when the queue reader just cleared that workspace. The probe and
selected replays share the caller's read budget and deadline. An unavailable index,
unreadable proof or exhausted budget cannot establish release.

A state/selection/observation change is not damaged history: only explicitly
classified SequentialRefusal codes gain containment. A cancelled run's committed
finish invokes the continuation in original-settlement mode, including other
already-fenced runs. Outside original settlement, a refused source fence escapes
after that drain; Pause retains its pending release marker instead of treating
the refusal as absent publication work.

For an authenticated closed visit whose source is terminal and whose run has no
cancel fence yet, the sweep reports `waiting for source fence` and enters no
acceptance path. A certified refusal of a terminal-source fence still allows the
same wake to drain that source's already-fenced runs from their original proofs.
Unfenced members stay unfinished; no source wake or new acceptance follows that
refusal. Unexpected and post-commit fence failures retain their handling.

Non-success original executions (failed, timed out or killed executor results)
use the same original terminal/outer proof path. Failure observation reads the
engine-2 selection by key.
The job-wait terminal interceptor checks the native outcome and exact
task/principal/SID callback for an actual wait before loading the definition;
ordinary ends and native failures retain the original proof-first path.
Successful waits keep their existing authenticated wait/closure checks.
For a committed attempt with safe outer cleanup, `settle_failure`
authenticates its stored terminal proof before any definition
read and lets the original native close/release and outer writer run. A missing
or foreign terminal proof grants no fast path; prelaunch uncertainty keeps its
original unknown disposition and creates no successful session or visit proof.
Retained engine-1 failure handling and no-launch dispositions remain unchanged.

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

Ordinary native pause journals are validated one bounded row at a time rather
than charged to Coding's shared retained-history allowance. Coding owner and
original Coding source journals still consume that cumulative allowance, with
all original identity/closure/uncertainty checks. Complete-read SQL and deadline
guards still cover the scan. See [ordinary journal growth](coding-workflow.md#ordinary-native-journal-growth).
No lifecycle transition, callback authentication, native settlement or live
control authority changes with this resource-accounting correction.

The complete same-snapshot reader recognizes the entire closed sequential
callback in `task_results.decision_json`. In `workflow_coding_schema.py`,
`_read_retained_coding` passes its already validated sequential inventory and
original retained budget into `_refuse_coding_metadata`; its specialized type
masks follow canonical column names in the selected projection. The same generic reader excludes recognized sequential sources
from old Coding callbacks/runs/owners and retains a separate local proof inventory.
Its native completion-audit acquisition recognizes a strict,
duplicate-free full report matching exactly one such original result and its
actual task/agent, including any existing INTEGER-result/SID attribution.
Each source costs a traversal step. A different task or agent, or a different
result or session ID on a pinned report, rules out reconstruction before byte
reservation. Unpinned reports still compare all sources for that task and agent. Native
self-evaluation and every non-decision member retain their residual marker checks.
Matched audits still pass full typed row equality; failed matches remain for the
original discriminator and its first refusal. During default complete and startup observations,
transient parse/comparison bytes, acquired rows and traversal settle after each record or run;
complete table rows, retained native sources/audit objects, compiled definitions/settings
and queued audit keys remain charged. Each run shares its charged callback bytes
and digests across references and releases them on exit. Each reference still
checks native ownership and proofs. Writers keep the snapshot cache and its
cumulative charges. Every record still fits the original
remaining allowance; exhaustion is sticky and keeps its typed cause through
settlement. The retained ledger folds only its settled totals into C. Retained
rows, SQL and the original five-second deadline remain cumulative; per-value
bounds are unchanged.
Writer reads explicitly retain cumulative accounting and the existing cancellation
reserve; cancellation reservations never enable record settlement, and explicit
startup accounting cannot be requested with a cancellation reservation. There is
no general audit-location exemption or synthesized audit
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

The existing settle_live finally path reaches a new early original-source-only branch in SequentialDispatcher.outer_settled. It reads the same TaskInvocation (the small original terminal capture for engine-2, the bounded diagnostic for retained engine-1) and committed close/release dispositions: same org/task/agent/SID/owner, successful supported containment, Boolean True quiescence, no survivors/cleanup error, safe cleanup, result_processing, no execution_unknown, tracker clear, and positive original-owner removal/release with no live/failed cleanup ownership. Ordinary final retry ordinal is retained rather than forced to zero.

Retained engine-1 sources recheck cancellation/result/command pins and insert and validate null-visit outer evidence inside the existing writer. Engine-2 wait-set sources instead authenticate only the original INTEGER result, source ownership/wait set and that result's indexed batch memberships by key in the narrow proof writer. That transaction records today's positive or permanent negative rows before any fence, definition/history replay or journal read; a failed/cancelled/superseded source records no row. Fence and validated queue publication follow separately. Publication refusal retains committed source proofs. The first-visit queue notification occurs after validation COMMIT only. An exact re-observation is a no-op; divergent evidence refuses without replacing the first row. Neither ended SID nor process/tracker absence reconstructs proof. Missing evidence after a crash stays a native recovery hold. Returned-only rediscovery, unknown-owner handling and the no-nonterminal-sequential-Pause rollback rule remain unchanged. Real host restart/races remain UNVERIFIED(V3); U5 remainder remains open.


## U3f post-outer document composition and input lifetime

The original native callback, successful/quiescent terminal and positive outer
COMMIT precede document witness composition. A fresh authority capture precedes
ownership; existing authority writer → teams → DB locks and admission_writer
validate current fixed principals without await, file or network work inside the
writer. The compiled definition is reused. Document start/current binding context
is parsed once through the charged parser, with its actual definition-walk/authority-decoder
reservations charged; no compiled-tree clone or extra authority snapshot is introduced.
Non-document advancement prepares no start context before composition. Its original
start parse remains conditional on a fresh NextEdge successor after composition;
unsupported success, terminal and replay paths gain no start parse.

The document adapter uses immutable original input/native/content/recipient and
terminal/outer identities for only the registered document checks. Parser/native
summary temporaries die before accept; content/envelope die before transition.
Fresh authority is a veto, excluded from stable witness digests. Addressed input
rendering reuses acquired selected rows, verifies exact bytes/recipients before
disclosure and charges decoded/Unicode/final-string copies to its original
budget. The existing 16 KiB input-value bound can refuse a 1 MiB output.

No callback/native settlement/recovery/queue/Pause/cancel/team-move semantics,
keys, CAS, storage or engine reader changes follow. Post-outer refusal rolls
back this sequential transaction only; original evidence remains. Stronger
private custody, repository/Coding capability and native recovery remain held.
Source observations do not prove genuine host progression, M1 or V3 acceptance.

R-U3f-SB5-1 judges each scope's own charged counters, never cross-scope or lexical
projection sums. The required paired 32-node/16-role/late16 evidence case must
preserve `_entry` invocations and unchanged evidence/entry counters. Pre-existing
uncharged `_entry` compilation stays open as F-U3f-ENTRY, not a PASS of compiler
accounting. No cap, unit, product byte limit or protected radius changes.
R-U3f-SB5-2 keeps the design-mandated fresh capture. The node_instruction reader
budget begins before it, charges four snapshot decodes/token walks plus captured
profile-mirror/digest-map work, and retains that same allowance/deadline through
admission_writer, `_entry` and document/non-document rendering. Protected capture
configuration discovery/parsing stays uncharged as **F-U3f-AUTH, OPEN, owner ROOT
engineering_manager**, the existing shared-dispatcher follow-up. This is separate
from F-U3f-ENTRY and is not accounting PASS. No duplicate canonical/effective-
profile acquisition occurs. PR-3a removes non-thread team-move admission calls.
R-U3f-SB5-3/F-U3f-MOVE records the earlier uncharged-parser checkpoint.
PR-3b removes the scoped thread/coordinator readers while Founder settlement,
delivery-release permission, R1 retry and nightly-sweeper readers remain reserved.
C1 defers terminal/outer digests to the document branch after context validation,
prepaying `48 * 16384 + 512` bytes and one step before each serialization on the
original budget. The repository-success hold and foreign-result refusal have
zero new proof serializations, matching B. No reset/refund or protected fragment
change follows; NEW uncharged work beyond F-U3f-AUTH/ENTRY/MOVE requires STOP.
See [the current contract](reusable-workflows.md#u3f--u5a-document-witnesses-and-addressed-delivery)
and [U3f source record](../../specs/2026-11-09-sequential-document-witness-u3f.md).


## U6a history inventory and native ownership

The inert mixed-history reader may observe native task rows and original INTEGER
callback identities through terminal dependency paths; it never clears Pause,
prepared/running/unknown execution, effect receipts or original budgets. No
root-tail or Stop producer consumes it yet. Existing direct selected cancellation
keeps audit/CAS COMMIT before opaque controls outside locks; mixed ancestor
cancellation still refuses. U6b must compose native root-tail consumers before
attachment. Ended SID, missing PID, launcher TERM/INT and successful Stop request
remain insufficient settlement/cancellation proof. See the
[U6 split](../../specs/2026-11-11-sequential-coding-u6.md).


## U6b1 native handoff remains unmounted

The U6b1 mixed producer captures original root transitions through COMMIT and
returns opaque controls for later outside-lock consumption. It invokes no
control, signals no PID, clears no tracker/journal and infers no native/effect
settlement. Prepared/unknown/running owners and original Final receipt uncertainty
stay retained. Cancelled sequential dependencies conservatively retain the
incomplete disposition until U6b2 composes positive original-owner evidence and
the native-tail consumer. Existing native-tail/Founder cancellation behavior and
Pause generations remain unchanged. See the [U6 split](../../specs/2026-11-11-sequential-coding-u6.md).


## U6b2a original-owner qualification, without attachment

The new unmounted cancellation-tail interface requires the SAME original
TaskInvocation/task/principal/SID/root/fingerprint and genuine safe native host,
close/removal and reservation release observations. Prepared/unknown phases,
sticky uncertainty, missing original host/outer proof, surviving journals or
tracker/control/PID ownership cannot qualify. Current Pause generation may be
later than the original entry generation. The reader never releases ownership
or changes a native reason/result; PID absence, ended SID and Stop return remain
insufficient. A positive result qualifies only that original owner, never the
whole root; no aggregate teardown-incomplete flag may be cleared from it.
Native consumers and Founder cancellation stay unchanged until U6b2b composes
every captured owner, live retained-family overlays and the complete attachment.
See the [U6 split](../../specs/2026-11-11-sequential-coding-u6.md).


## U6b2b original-owner aggregate (TASK-15349)

This supersedes the earlier unmounted U6 lifecycle statuses. The mounted mixed
stop retains actual TaskInvocation objects and journal-only uncertainty, plus
original root transition captures. Native Stop runs after COMMIT/outside locks.
`settle_live` supplies only its actual original close/release and existing family
outer observations. Sequential source/visit owners use unchanged U6b2a; old
Coding uses its original committed native reader. Captured ordinary/document
invocations have no existing positive family cancellation-outer qualification
and therefore remain UNSETTLED under the manager's explicit fallback. No new
family proof is invented and no journal/tracker/reservation is cleared.

A bounded ephemeral aggregate retains the original delivery until every possible
original responds; one positive of many remains incomplete. All-positive permits
only the existing root-tail disposition and native protections. Missing original
TaskInvocation (journal-only included), prepared/unknown/missing-control/host,
unsettled outer, failed control or route failure supplies one incomplete batch.
No attempted transition is reset/retried. Lost memory grants no recovery action.
This does not alter Pause admission generation or Final action/receipt uncertainty,
or treat launcher TERM/INT, ended SID or missing PID as product cancellation.
See the [U6 composition table](../../specs/2026-11-11-sequential-coding-u6.md#u6b2b-mounted-composition-task-15349).

The original document terminal writer (also inherited by review) preserves a
native row already stamped cancelled by the mixed stop. It emits its unchanged
original terminal event without replacing the frozen cancellation timestamps.
Standalone document cancellation/terminal bytes and ordering remain unchanged;
this prevents a late native drain from invalidating Coding's original overlay.


Mixed cancellation keeps legacy document intent and original document/Coding
terminal/outer consumers inside an authenticated same-transaction composition. The
original schema/semantic readers remain intact. THR-404 group 7b uses the separate
ABSENCE-OR-COMPLETE mixed certificate before/after cancellation, at original member
capture and cancellation-tail selection. A retained reference or uncertain encoding
still selects the original complete reader/refusal on cumulative ledgers. Target
validation occurs after the temporary composition ends and before COMMIT. Every
enrolled core sequential row, including disconnected rows, stays in the whole
ten-table equality inventory; lookup query_only/savepoint/change/cookie guards
remain unchanged. Sequential rows cannot change within
that legacy scope. A read or terminal/control return supplies no additional settlement
proof; Option B ordinary/document owners remain UNSETTLED.

## Original org access intervals (A1)

OrgState acquires SH before naming preflight and Database construction, binds that original descriptor to the actual attachment, and releases after local connection closure. Native JOB launch in `runtime/daemon/jobs_runner.py` passes the original locked description through `pass_fds`; its parent holder survives until the existing positive `confirm_job_processes_empty` result. Original registration, producer COMMIT, output attribution and terminal composition remain distinct.

The host supervisor uses `OrgFenceGuardian` in `runtime/daemon/sessions.py` before native preparation. The guardian inherits the same description and retains it on EOF/parent loss. Only positive original native receipt/cleanup, or positively unlaunched/abandoned preparation, permits its close instruction. Missing receipts, uncertain prepare/spawn/cleanup and old/unknown original owners retain HOLD; PID disappearance supplies no clearance. This adds no platform transport field, native settlement, restart adoption or live operating authority.

Disposable tests explicitly install `scripts/org_fence_test_support.py` through
the root pytest session fixture, the shared standalone org fixture, or the
schema-load entry point. A test-only session leader runs the unchanged guardian
shell with its original locked descriptors and channels. EOF still holds while
the test parent lives; parent exit (including SIGKILL) or scoped teardown stops
that invocation's recorded group, including sleep descendants. Linux adopts and
reaps those descendants. This destroys synthetic test custody only, after its
assertions; it is never native closure proof. Production daemon and Product E2E
do not install the launcher and retain the rule above. The test wrapper itself
must survive to observe parent loss; simultaneous whole-group SIGKILL and host
loss are outside its reaping guarantee.

## S6b native cancellation of @2 wait sets

The mixed cancellation writer authenticates complete wait-set membership before
any native overlay, commits every first fence atomically, then returns original
opaque Stop controls for delivery outside locks. Launched/prepared members keep
their outstanding visit and Running/cancelling state; pristine/Held members need
one event slot. A native overlay does not invent a visit completion timestamp.
Original terminal/outer observation and the unchanged S4a finish writer close a
launched member. Cancellation-only closure does not parse business output.
A completed or failed step whose terminal proof committed first keeps its
status and completion timestamp. Its own outer writer may still retire
custody after expiry by joining that proof to the same invocation,
assignment, visit and SID. It cannot replace the outcome or notice.

A registered queue shell alone has no reservation or journal entry. For @2
the preparation writer checks the native step cancellation stamp before
creating either one. If cancellation won, the same unbound shell stays with
its worker through the terminal return from `run_step` and the normal
`worker_finished` join. The same check applies if queue admission already
refused after shell registration. Clean retirement requires the sole original
shell, matching principal and prior SID, and both Cancelled status and stamp.
This path supplies no shutdown evidence for an already prepared invocation.

For a deferred @2 visit without a bound SID, the cancellation event and
step intent record the same custody snapshot, independently of Stop.
A journal commit can precede live registration. The snapshot counts and
hashes the original non-job entries. For one matching queue invocation
and reservation it also records the preparation generation, registration
stage, invocation and reserved SID digest, and a count and digest of
repository obligations. Missing or ambiguous ownership cannot identify a
producer. Replay checks the historical link against the original intent
even if the journal has changed. A registered original can report an
unsettled return through this link without binding the reserved SID.
The snapshot alone grants neither shutdown confirmation nor release.

When cancellation wins after preparation but before any preparation
effects, only the original queue worker may pass its live invocation
to the normal `run_step` cleanup path. The handoff checks the queue
attachment, invocation and reservation by identity, the cancellation
stamp, the historical journal commitment and the current binding.
This also applies if dispatch observes the stamp after routing began.
A failed worker or skipped run retains the existing uncertain fallback.

If Stop reaches the original host during preparation, the reserved SID
still cannot identify a launched visit. The original supervisor must
abandon its exact pending handle, confirm guardian closure, run the
terminal hook and release that attempt's lease. The same worker must
confirm empty scratch removal and descriptor close, complete its effect
inventory and verify any original repository obligations. A returning
worker can prove an exact closed inventory. The human close operation
still excludes every repository preparation audit. For worker retirement,
the reader checks the step, principal, invocation and reserved SID, original
obligation set and order of each command stream through worker return,
outer close and closure before the fence. The worker and reservation
must share the original repository evidence. Its attempt precedes the
host's first launch attempt on the same invocation. The retirement proof binds the
ordered audit identities and contents. Missing closure or a different owner
leaves custody unresolved. The registration audit binds these observations
to the captured queue entry, reservation and Stop. A missing observation
retains custody. Only a matching returned
Stop and the full retirement chain qualify for release.

After a safe outer cleanup, the journal writer rechecks ownership and
records registration and close in the same transaction that removes
the entry. The two step audits link to the intent and to each other
by row ID and payload digest. After the reservation owner actually
removes the reservation, the same worker checks its release disposition,
the committed close, the original queue binding and the journal under
the dispatcher writer. It links one release audit to that close. Exact
duplicate observations write nothing. A missing reservation alone proves
nothing. The release still precedes queue retirement. Only the successful
return through the original queue owner can arm a retirement receipt.
After joining the run, heartbeat and owner removal, the queue releases
the native attachment and removes that worker. It tracks the receipt
write separately through queue drain and the org runner lifetime. The
writer checks the exact release ID and bytes before linking retirement.
Loss before publication leaves retirement unconfirmed. A direct automatic
finish without a committed witness must remain unsettled before expiry,
both before release and while the released worker is still returning.

For both preparation paths, the confirmation writer checks the committed registration, close, release and retirement
chain against the original cancellation intent. It rechecks the cancelled
step, absence of admission and jobs, and the root journal. Only then does
it sample the clock. An observation strictly before the deadline can finish
as Cancelled even if publication comes later. At or after the deadline,
the same retirement cannot establish timely shutdown. Replay requires the
original retirement to precede the witness. This path records neither a
human close nor an executor session or completion time.

If expiry or an eligible human close wins first, the cleanup scan still
visits the original unbound step. After the worker retires, a separate
writer can record one drain against the terminal receipt, the exact
retirement and the original fence. It checks the same original evidence
as timely confirmation. The outcome, event, human receipt and manager
notice stay unchanged. This observation cannot issue Stop or start a retry.

Workspace and worktree checks replay the original evidence before lifting
the cancellation veto. The grant writer checks both the agent’s native
steps and cancellation audits in one snapshot. It validates the original
assignment, fence, terminal event and closure on the caller’s budget,
including never-bound and pre-clock releases. It shares table descriptors
only for that pass. A pre-clock Founder cancellation keeps its original
timestamp. The reader measures the note, actor and escaped audit in bytes
before acquiring them and requires the copies to agree.
Timely automatic confirmation suffices. After expiry
or human close, even physical retirement needs the committed drain. Neither
path supplies workspace evidence for a never-admitted tree. Independent
admission and tree protections still apply.

Source loss is observed through existing source settlement, member tails and
continuation rediscovery. Source failure/cancellation/supersession remains
terminal, with addressed unconsumed events reported as `initiator_terminal`.
Missing PID/control, ended SID, Stop return, failed cleanup or unknown preparation
never clears original journals, trackers or reservations. Original owner
aggregation retains root protection and Option B's ordinary/document UNSETTLED
fallback. Pause delays new sessions while committed fences/native closure
remain; Resume creates no new allowance or terminal-source session. @1 and
legacy cancellation event/audit bytes and standalone owner paths are retained.


### Sequential instruction refusal before preparation (TASK-19011)

The sequential queue renders/fixes its prospective instruction bytes before
TaskInvocation creation/prepare and before workspace, skills, repository or
attachment preparation effects. Deterministic refusal at that boundary appends
no admission-journal entry. No absence-of-PID or telemetry inference supplies
this property: the preparation owner has not been created by this control flow.

Engine-v2 visits, including retained bindings, enter the existing business Held state on
three original pre-preparation refusal receipts. The held event and recorded
initiator notification commit together. This bounds publication, not native
cleanup: these audit receipts never authorize journal settlement. Existing
unknowns (including the cancelled pilot's 256 entries), strict journal limits,
producer checks, preparation_recovery and original-owner proof rules above are
unchanged. Later preparation/launch uncertainty retains those same rules.

### Queued thread drain (#1944 slice 4)

For an unclaimed REPLY, the first cancellation while acquiring the local
pair lock must observe runner admission already fenced and the original
control unsignalled. The runner signals that control, acquires the lock and
joins stop dispatch. With zero submitted workers, no attempts or uncertainty,
and the same pending unstarted receipt alone in the queued slot, it can
certify `refused_before_submit`. The move and DB locks protect the existing
owner, preparation, predecessor, release, open-thread and membership checks.
Only for this zero-submission reply, an unsettled Founder-abort predecessor
can block execution without blocking the waiter's own no-launch proof.
The predecessor stays terminal and its uncertainty persists. Deferred reserve,
pre-FIFO validation and final commitment still enforce the veto.
The runner appends and reads back the exact `thread_no_launch_closed` row in
one transaction before the DB-only deferred and producer-settled finish.
Failed proof retains custody. Cancellation still propagates and the old
control stays signalled. A new boot reconstructs ownership.

Founder abort stays terminal. Generic cancellation and submitted work gain
no such proof. A settled nondeferred historical receipt cannot be adopted
on restart. Retiring a sibling's failed spawn only clears its host cause.

Original no-launch drain now preserves the same pending TASK_FOLLOWUP as a real
deferral, including through shutdown's closed native admission. The original
owner joins submitted workers/dispatch, writes a bounded exact-row
`thread_no_launch_closed` companion, then settles its lifecycle using the retained
runner's DB-only finish. Startup captures before recovery, requires proven prior
daemon exclusion and revalidates positive closure, permission and holds before
one deferral append. Open repository preparations, failed prepare/abandon,
missing/stale certificates, current owners and terminal followups retain their
blocks. No token/range/source/retry or founder-aborted terminality is reset.
See the [host closure contract](../../specs/2026-08-24-host-resource-concurrency.md) for the complete ordering and limits.

## Removed Health launch recorder (THR-408 seq58)

On 2026-12-03 the Founder withdrew launch Health metrics and their exclusive
recorder. Supervisor attempts no longer mint Health observation identities,
install a launch context variable or enqueue audit writes. Producer requests no
longer carry the observation sink. Executor `on_started` callbacks, guardian
close ordering and exception handling, cancellation/shutdown, retries, launch,
cleanup, publication and lease release retain their existing behavior.
Historical native launch observations remain visible in Audit and informational
for human failed-leaf recovery. Native `task_native_launch_boundary` and
`TaskInvocation._begin_launch_attempt` remain unchanged Pause/refusal protection.
See [retained audit history](observability.md#retained-native-launch-audit-history).

### Closed engine-2 job waits at startup

Ownership classification precedes ordinary Branch 3. A current engine-2 closed
job wait routes to sequential notification; live jobs remain parked and all
terminal jobs may publish one native continuation hint. Indexed bounded
multi-segment lineage replaces single-result LIMIT2 only for authenticated @2
waits. Native and visit SIDs rotate atomically at consume; positive original
closure is required, never inferred from a missing PID/tracker/live object.
Retained @1 and no-wait history keep their original rules. Healthy parked waits
are not closure stalls. Cancellation includes parked closed-wait candidates,
but completion after Held/terminal visits supplies no new execution or settlement.
The [visit ownership contract](reusable-workflows.md#current-engine-2-visit-job-ownership)
also defines preparation failure, immutable replay and queue publication.
An accepted wait followed by an authentically contained failed native end uses
the original terminal/outer failure proofs. The wait remains native evidence,
with no node callback or resumable close receipt. Authenticated wait lineage is
allowed when those proofs record no node callback; arbitrary native results are
still refused. Positive outer closure produces the causal failure Hold, or
finishes running cancellation only after original jobs and native owners drain.
Missing or uncertain closure remains UNKNOWN, including on a rotated SID.

## Linux background job scopes (THR-307 seq513)

Healthy Linux jobs run in transient user scopes, including setsid/daemonize
descendants; daemon-owned OrgFenceGuardians remain outside them. Scope stop and
fresh cgroup emptiness precede duplicate fence-fd closure. Unit/cgroup read
errors remain unknown. macOS and Linux without a healthy backend retain
THR-359 OPTION A; Linux fallback is visible in saved stderr. A scope is owned
by the user manager and survives daemon loss; its guardian retains its budget
and cleanup. Restart observes retained scope identity and never settles a
populated/unreadable scope. See the [job scope contract](jobs-and-cleanup.md#linux-job-scopes-thr-307-seq513).
