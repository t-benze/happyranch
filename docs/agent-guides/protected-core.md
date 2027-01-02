# Protected core: restart stability

The 33 restart/startup incidents inventoried in TASK-20300
(`stability-inventory.md`, recalled with `happyranch recall --org happyranch TASK-20300 --fetch-output`)
repeatedly exposed three gaps: fail-closed admission causes with no clearer;
event-loop blocking on SQLite work or locks; and startup/recovery code never
exercised on real-size data. These protected paths require the restart-on-a-copy
QA step below so existing runtime history and unfinished work meet the PR head
before merge.

## Protected paths

Paths are relative to the repository root. Any PR touching a listed file requires
this QA step, in addition to the existing review and delivery gates.

### Admission

| Path | Why protected |
| --- | --- |
| `runtime/daemon/admission_causes.py` | Declares admission causes and their clearing owners for static admission-cause validation. |
| `runtime/daemon/dispatcher.py` | Reads current ordinary dispatch identity for narrow holds on a retained org attachment. |
| `runtime/daemon/capacity_config.py` | Serializes reviewed live writes, verification and publication outside the host grant lock. |
| `runtime/orchestrator/host_supervisor.py` | Owns candidate-scoped admission, residue causes and generation-checked cause clearing, plus session containment and lease release. |
| `runtime/orchestrator/launch_refusals.py` | Checks spent attempts before preparation and verifies current ownership at debit and failure. |
| `runtime/orchestrator/run_step.py` | Carries the consumed receipt and current roster through recovered joins and conditionally fails the current owner. |
| `runtime/workflows/sequential_initiator.py` | Distinguishes ordinary membership from mail and control in the source snapshot. |
| `runtime/orchestrator/ordinary_return.py` | Verifies current and historical membership, one-leg chains, terminal reports including legacy decisions, launch-bound failures and unapplied proposals, cancellation after refusal, producer retirement and ordered attribute feedback for a wait-set owner. Associates paid join retries only with eligible successful worker outcomes. |
| `runtime/orchestrator/workflow_continuation.py` | Rechecks source authority and delivery under the roster and DB locks during discovery, prompt preparation and saved-result consumption. |
| `runtime/orchestrator/task_pause.py` | Rechecks tagged and untagged return ownership before staging and at claim. Preserves Resume release intent across publication failures. |
| `runtime/daemon/queue.py` | Shares paired admission with host grant. Pins pending scope reads without charging a delivery. Orders both native registrations and stop with each retired-child check. Binds a pre-reservation publication to its actual queue work and retains original takes through producer retirement, joins native heartbeats on the captured attachment and fences tagged puts, paid puts and pending matches at the loop callback. |
| `runtime/infrastructure/producer_admission.py` | Reads and persists producer/native-writer lifecycle evidence whose unknown or unsettled state prevents fresh work. |
| `runtime/infrastructure/thread_admission.py` | Reads and validates thread lifecycle and producer-closure evidence used to retain or release admission blocks. |

Admission causes carry session, agent-within-org, org or host scope.
The pump retains covered deliveries in order. For narrow holds it can
resolve ordinary dispatch identity on a native runner while retaining the
org attachment. For an admitted retry the queued metadata must pass the
same original-owner check as dispatch, without adopting the invocation.
An unavailable identity neither blocks the whole org nor
licenses a confirmed turn. Rediscovery of a pending delivery can wake
the pump for another read even when duplicate insertion is refused.
A reservation alone supplies no wake or insertion receipt.
Already waiting workers remain busy. The supervisor checks the actual
request against all covering causes at grant
and grants the oldest eligible ticket while preserving other tickets
and their age. Cause changes wake both queues. See the [preparation
bound](../specs/2026-08-24-host-resource-concurrency.md#live-admission-thr-465-and-2314).

Host-wide and unattributable causes stay host-scoped, including unknown native
identity, unavailable backend/cgroup, unreadable cleanup discovery and ownerless
survivors. Narrowing requires fresh proof that the old process is gone, bound
to the current cause generation and exact record/identity revision; owner labels
or stored observations alone are insufficient. Without that proof, retain the
wider scope and fail closed. Generation-checked clearing remains unchanged.
Health and alerts report blocks per scope, so one scoped residue cause does not
close admission for unrelated agents or orgs. See the
[scoped admission design](../specs/2026-12-08-scoped-admission-causes.md).

Startup capture compares the current-startup org-root inventory with loaded and
explicitly held orgs. A known failed org keeps its org-admission hold; loaded
orgs retry their own boundary captures. Only unaccounted roots/owners or an
uncertain attachment swap retain the host inventory token. Clearing it requires
its exact generation and complete accounting, without narrowing by label.
Native identity and cleanup-discovery uncertainty remain separate host causes.

### Host supervision / reaping

The host supervisor listed above also owns host session supervision.

| Path | Why protected |
| --- | --- |
| `runtime/daemon/zombie_reaper.py` | Sweeps dead sessions and settles tasks; database work or lock waits here can freeze the daemon event loop. |
| `runtime/daemon/job_guardian.py` | Supervises original job process groups and deadlines independently of daemon survival, preserving identity and launch evidence. |
| `runtime/daemon/job_scope.py` | Selects Linux transient job scopes and authenticates native scope identity and positive closure before fence release. |
| `runtime/daemon/job_death.py` | Requires original process/fence death proof plus recorded Linux scope emptiness for retained-job settlement. |

### Cleanup recovery

| Path | Why protected |
| --- | --- |
| `runtime/daemon/task_cleanup_recovery.py` | Publishes prior-boot task-producer closure or checks a prepared Git child's existing startup closure before retirement. |
| `runtime/daemon/host_cleanup_recovery.py` | Reports discovery failures across orgs, retries cleanup obligations, reacquires proof for scope narrowing and clears only proven cause generations. |
| `runtime/infrastructure/host_cleanup_store.py` | Persists cleanup obligations and revalidates directory trust through discovery exhaustion. Missing or unreadable evidence must never look empty. |
| `runtime/daemon/preparation_recovery.py` | Settles interrupted repository preparations and verifies exact startup receipts for host cleanup of their Git children. |
| `runtime/daemon/thread_delivery_release_service.py` | Its startup owner captures and releases narrow prior-boot thread records under proven daemon exclusion before current-boot admission. |
| `runtime/daemon/job_recovery.py` | Recovers retained jobs and persisted waiters with bounded scans outside the event loop. |
| `runtime/daemon/job_settlement.py` | Owns retained-job death proof, terminal writes and waiter notification; uncertain ownership must remain blocked. |

### Startup / boot

| Path | Why protected |
| --- | --- |
| `runtime/daemon/app.py` | Lifespan orders startup recovery, worker admission, background reaping and shutdown. Wiring shares the per-attachment rediscovery lock with validation through callback drain. |
| `runtime/daemon/state.py` | Constructs process-wide supervision, attaches orgs and binds cleanup recovery before admission. |
| `runtime/daemon/org_state.py` | Loads each org's database and runtime owners, including startup recovery and held-org state. Protects attachment users through native retirement and preserves the close barrier. |
| `runtime/daemon/metrics_store.py` | Startup and periodic sampler collection, DB-lock waits and pruning run off-loop; shutdown must join active collection. |
| `runtime/daemon/coding_startup_validation.py` | Owns deadline-only coding degradation, bounded off-loop complete validation, the original invalid-data hold and the once-only release of drained recovered joins. |
| `runtime/daemon/lifetime_lock.py` | Holds daemon-home exclusion through process exit and supplies conservative previous-boot proof. |
| `runtime/daemon/__main__.py` | Acquires the lifetime lock, builds state, runs startup sweeps and publishes serving/startup completion. |
| `runtime/workflows/sequential_settlement.py` | Owns startup and periodic DB discovery, closed-visit settlement, publication and offloading; runs before workers and on every reaper sweep, where regressions can cause startup stalls or DB-lock freezes. |
| `runtime/daemon/source_home.py` | Checks source and packaged selections under the lifetime lock, binds the verified runtime and signals actual ASGI startup. |
| `runtime/config_input.py`, `runtime/config.py` | Supply checked user config to Settings before and throughout flagged startup. |
| `runtime/daemon/scheduled_transcripts.py` | Repairs committed wake and schedule transcripts in joined startup source recovery before schedule and wake workers start. |
| `runtime/daemon/runtimes.py`, `runtime/runtime.py` | Own registry serialization and runtime marker validation shared with source selection. |
| `runtime/remote_access/source_{launcher,files,proof,health}.py` | Source-only launch, private evidence and verified health. Installation and activation remain unavailable. |
| `scripts/daemon.sh` | Starts and stops the daemon and confirms lifetime-lock release without unlinking the lock. |

### DB locking

Hold `Database._lock` from statement creation through the last step and cursor
close on the shared org connection. `Database.execute` materializes all rows
before returning. Fetches and iteration share one read position on that result.
Bound large queries in SQL. Keep borrowed connections and cursors inside the
owning scope, including `coherent_read_view()`. For streaming reads use
`with closing(conn.execute(...)) as rows:` or a `finally` that closes the
cursor before the lock and any progress meter unwind. Cover partial reads,
validation failures, decode errors and budget refusals. A traceback can keep
an unfinished statement and its snapshot alive even after rollback. Close a
named cursor even if an eager fetch fails. An inline `execute(...).fetchall()`
can also leave the cursor in a Python row factory's traceback. Guarantee
closure on every factory error under the lock and meter. The census factory
closes the cursor and drops its reference before re-raising, so nested reads
share the same protection.

A connection-wide progress or
trace callback can run on another thread's statement. Install it under the
lock, restore any enclosing owner on exit and clear the outermost hook before
unlock, including on exceptions. Use the scoped `_sql_budget` for sequential
history reads. A failed progress or trace restore closes the native handle
before another owner can use it. Keep `observe_trace` on the SQL thread and
never wait inside it for a different thread to use that handle.

Use `db.in_transaction` for a synchronized observation outside a writer. This
is a point-in-time check. Only the owning lock together with a live transaction
permits uncommitted writes. A writer reservation or validation block alone
does not protect SQLite. Pass the Database facade to standalone skill readers
and bind a raw writer only after taking the lock.

The [source-only DB001 check](../operations/local-ci.md#source-boundary-lint)
checks direct `_conn` imports and uses a syntactic whitelist for
`with db.coherent_read_view() as c`. The view still yields the raw connection.
Keep every use of `c` inside that view, including on earlier lines in loops.
Within a function, give the view and its `closing` cursor names distinct from
any overlapping `with` targets. Exiting an inner block leaves its binding in
place. Separate sibling blocks may reuse names.
A synchronous helper may borrow `c` there. Review the helper for retention,
indirect aliases and lock ownership, which the check cannot prove.

DB001 recognizes direct consumption of `c.execute(...)`, `executemany`, `executescript` or `cursor`
with a fetch method, a `for` loop, an eager comprehension or a single-argument
`list`, `tuple`, `set`, `sorted`, `dict` or `next` call. A conditional expression
in an allowed position can choose between direct producers or an empty literal.
The checker cannot prove cleanup on early exit. For streaming reads use `with closing(c.execute(sql)) as rows:` inside the view.
Only fetch, iterate eagerly, call `list`, `tuple`, `set` or `sorted`, read
`description`, `rowcount` or `lastrowid`, or call `close()` on `rows` inside
that block. Return detached data. Cursor assignment, storage, deferred iteration
and closure capture fail even if a later line would fetch the rows.
Reviewed exceptions are separate from the shrink-only #2190 baseline.

| Path | Why protected |
| --- | --- |
| `runtime/infrastructure/org_access_fence.py` | Owns nonblocking shared/exclusive flock admission before org DB opening, database/inode identity checks and retained uncertain custody. |
| `runtime/infrastructure/database.py` | Owns shared SQLite connection construction, coordination and the database facade used by startup and runtime callers. |
| `runtime/infrastructure/db/_shared.py` | Serializes shared database calls through the RLock and defines lock ordering and timing. |
| `runtime/infrastructure/db/lock_diagnostics.py` | Wraps the native RLock and diagnoses holders/waiters without introducing another blocking lock cycle. |
| `runtime/infrastructure/db/stage_lookup.py` | Installs and validates org stage coverage. A stale key could admit an invalid manager return after restart. |
| `runtime/infrastructure/db/audit.py` | Keeps stage audits and certified keys in the same SQLite transaction. |
| `runtime/identities/admission.py` | Checks the exact installed audit variant during naming install and no-op reload. |
| `runtime/orchestrator/authority.py` | Builds separate complete schema references for legacy authority checks. |
| `runtime/infrastructure/db/schema.py` | Bootstraps and migrates existing databases at startup, where history size and old layouts affect readiness. |

## Required QA: restart on a runtime copy

For any PR touching a listed path, QA uses a **copy of the founder's live
runtime on the founder's machine, never the live runtime**. From the exact
head's task worktree, run the manual harness through an authorized durable job:

```bash
python3 scripts/qa/runtime_copy.py TASK-12345 \
  --org COPIED_ORG --agent ELIGIBLE_BUILTIN_AGENT \
  --evidence /absolute/workspace/output/TASK-12345/verification.json --delete
```

Use the repository's installed Python environment. The default QA root is
`~/.happyranch-qa/TASK-12345/`; `--target ~/.happyranch-qa/NEW-NAME` selects
another new, exclusive direct child. Any other location (including `/tmp`),
symlinked root or aliased QA parent refuses with `target_outside_qa_root`.
Existing roots are never reused or deleted by a new invocation.
Budget roughly twice the capture size
for `capture/` plus `home/`, with additional adapter bytes and a margin. Before
creating the target or writing capture bytes, the read-only capacity preflight
sizes the selected source files (including committed WAL budget), adds external
adapter sizes, and compares two copies plus a 20% margin (at least 1 GiB) with
available bytes from both `shutil.disk_usage` and `statvfs`. Insufficient space
refuses with `insufficient_target_space` and sanitized needed/available byte
counts. This exceeds the SOP's approximately 2x minimum. Quota or concurrent
growth can still exhaust space after preflight. SQLite copy failures retain an
allowlisted error message, SQLite error name and QA-root-relative destination;
other error text is redacted. Canonical live and target paths may neither overlap nor
contain one another. The authentic `capture/`, operational `home/` and
`quarantine/` stay separate. SQLite databases use read-only URI connections
and the online backup API, incorporating committed WAL; live DB/WAL/SHM files
are never raw-copied. Configuration, adapters, profiles, journals, fences and
org state retain their modes. Workspace repos/worktrees, dependency caches
(including workspace `.task-cache` trees), workspace `task-tmp/` and
`.happyranch/task-tmp/` / `.happyranch/scratch/`, `pytest-of-*` trees directly
under source-relative `tmp/` or `*/tmp/` (never org or workspace roots),
task output, daemon.log and
backups are excluded. The entire `host-cleanup/` spool is preserved even when
its entries match scratch names; org databases, `runtime-audit.db`, config,
journals, fences and non-scratch org trees remain captured. There are no copied
repository push remotes. Choose an independent eligible agent using a built-in
executor with no assigned repositories; a historical owner may remain held.
Declared adapter executables/dependencies outside the live home are copied
as individual files, hash-checked and mounted read-only at their configured
paths inside the hidden home. Runtime configuration is path-checked;
workspace source templates and registered-runtime `tmp/` archives are not
daemon configuration inputs and remain in the capture without being scanned
as configuration.
No real model/provider is run.

**Both safety layers are mandatory.** A different home/port/token alone is
unsafe: `runtime/platform/linux_systemd.py:454-474` stops the common probe
slice chain without a home key. The harness first enters bwrap with private
PID/user/cgroup/IPC/network/UTS namespaces, fresh procfs, hidden host `/home`
and `/run`, a private D-Bus and systemd user manager, and only its own delegated
cgroup subtree writable. Source, control and results mounts use destinations
under the private `/tmp` tmpfs, so creating them never writes to the read-only
host root. The fresh outer scope requests `Delegate=cpu memory pids`. After N
confirms its root identity, before copy/config path validation, the launcher verifies every root member belongs
to its own process tree and moves that bounded set into its own `init.scope`.
Inside N, setup verifies the empty delegated root, requires cpu/memory/pids,
enables all three in `cgroup.subtree_control`, and reads them back before starting the
private manager. This ordering preserves the namespace/mount root and avoids
leaving invisible launcher processes in an internal cgroup node. It never
changes host controller policy or a parent cgroup. Missing delegation or a
failed write/readback aborts. A clean environment excludes host bus/runtime
variables and GH/GitHub tokens. The root handshake has a bounded 60-second
deadline; fixed setup checkpoints distinguish entry, controller enablement and
copy-path validation when an early child cannot publish final observations.
The private manager uses
`/usr/lib/systemd/systemd --user --unit=default.target --log-target=console`
with private XDG configuration/data paths. Original runtime path spellings are mounted
over the copy inside that venue. Before any daemon starts, preflight proves
the copy/cgroup mounts, host PID invisibility (including signal-0 ESRCH),
private manager peers and sockets, native Linux backend and quarantine.
The system-manager query must report `offline` before the synthetic
`/run/systemd/system` boot marker is created for the private user manager.
Inside N, preflight also positively checks that `/run/systemd/private`,
`/run/dbus/system_bus_socket` and every `DBUS_SYSTEM_BUS_ADDRESS` target
are absent or unconnectable, both before the marker and after the private
user manager starts. Reachable endpoints, ambiguous checks and unsupported
address transports refuse startup; these checks cannot be disabled.
Failure aborts; there is no plain-host fallback. Probe health does not imply
memory/pids controller enforcement; reported capabilities remain explicit.
While present, the private QA root holds `results/launch.private.log` (combined launcher,
bwrap and early-child stdout/stderr), `results/launch.private.json` (systemd
scope argv/exit), `results/bwrap-launch.private.json`
(exact private argv and exit code), and `results/private.log` (private bus,
manager and daemon output). Logs are created exclusively at mode 0600;
exit receipts use mode 0600 and the root is mode 0700. Numeric systemd-scope,
bwrap, private-manager and private-bus exit codes are recorded when those
stages run (manager/bus codes are after teardown). Every system and user
`is-system-running` qualification query retains its complete, separately
labelled stdout, stderr and exit in `launch.private.log`;
only allowlisted excerpts and exit codes enter the sanitized JSON. Before smoke,
the daemon helper records its actual backend cgroup root and native probe scope,
`/proc/self/cgroup`, the cgroup2 mount view, `cgroup.controllers` and
`cgroup.subtree_control` at every level from the delegated root to the scope,
and existence/read errno for `memory.high`, `memory.max` and `pids.max`.
It records private `systemctl --user show` values for ControlGroup, MemoryHigh,
MemoryMax, TasksMax, Delegate and DelegateControllers. The same observation
runs immediately before each real session envelope check; the task diagnostic
retains its specific expected and observed limits. Original enforcement runs
unchanged. Raw topology and query streams stay private; only controller names,
numeric limits, existence, errno and fixed outcomes enter the sanitized JSON.
A failed run also deletes its root once teardown is proven safe; use a fresh
target for each retry. Never copy raw
diagnostics into output or a PR; evidence may contain only a reviewed,
sanitized excerpt. LIVE unit/process comparisons normalize column whitespace;
raw before/after baselines stay private for exact churn attribution.

Separately, the entire inherited `host-cleanup/` spool, including pending and
temporary entries, moves intact outside every scanned tree to `quarantine/`;
a fresh empty 0700 directory replaces it. `HostCleanupStore._directory`
(`runtime/infrastructure/host_cleanup_store.py`) accepts that empty
inventory. Copied PID/port/lock/lock-PID/transient lock-PID/token endpoints
are quarantined; the daemon creates its own lock, loopback listener and token.
No copied lock marker may assert original-owner death
(`runtime/daemon/lifetime_lock.py:63-76`); normal token creation remains
`runtime/daemon/paths.py:47`. Native recovery also rejects foreign cgroup-root
identity (`runtime/platform/linux_systemd.py:902`); rejection retains the
obligation in `HostCleanupRecovery.turn` (`runtime/daemon/host_cleanup_recovery.py`).
Rejection gives no proof that a LIVE session ended.
Task PIDs/session IDs, job sidecars, thread rows and preparation/Pause journals
are not manually rewritten. **Quarantine is
not recovery of LIVE sessions; inherited holds stay.**

`dreaming.enabled`, `working_hours.enabled` and `workspace_cleanup.enabled`
are real org settings (`runtime/orchestrator/org_config.py:185-204`), but do
not disable all producers. Lifespan independently starts workers and catch-up
(`runtime/daemon/app.py:295-389`). The private-only QA launcher parks schedule/
Todo, dream, wake, workspace cleanup, disk/integrity, job/reaper, exchange/
breaker and artifact/projection producers before construction. Task/thread
consumers execute only this invocation's scratch brief/subject; startup queue
publication stays genuine, and normal product admission still applies. Job
execution is refused, including Jenkins-through-jobs; only private synthetic built-in binaries are registered
in the operational copy. Authentic adapter bytes remain available for org
attachment. No production code or settings are changed. Automation enablement
is intentionally outside this harness's interface.

The harness starts a synthetic task without optional attributes inside the
private venue, observes its live native scope and original in-progress session, then force-kills only
its directly launched copied daemon through the existing containment check.
The synthetic provider exits naturally after that daemon disappears. The exact
candidate starts again in the same venue with the new native records and
lifetime-lock files intact. Evidence includes both boots, the crash exit code,
and recovery of that same session to failed with its real daemon-restart audit.
This exercises unfinished copied work; it does not certify recovery of inherited
LIVE owners or change production admission scope (THR-416 D2).
Each boot has a bounded 210-second observation window for admission, deferred
validation and smoke actions; the separate admission acceptance remains <=60s.

The private recorder observes the original first schema read on each boot.
`startup_reads` separates the schema-only request, pending layout, operational
selection, actual light or complete read, receipt lookup charges, and any
SQLite interruption. It records the direct cause, original SQL steps and
limit, transaction at the locked catch, the actual deadline predicate and
deferral attempt, installation and completed audit writes. SQL can interrupt
before the clock is sampled. A missing reading stays unknown. The two held-org
samples retain their own matching reader evidence. Parking the daily integrity
pass leaves the light attachment and shutdown checks in force.

For the unfinished task only, `unfinished_observation` follows the committed
submission through actual queue insertion and removal, filters, readiness,
preparation, claim, launch, enforcement and handle binding. The first refusal
or missing transition remains visible even if the route returned an ID.
The existing 40 seconds start at the response. At cutoff record task and
session presence, marker validity, process identity and liveness, current
unit generation, exact cgroup membership and each current limit independently,
even without a marker. Null means unobserved. Late or incomplete proof never
authorizes the crash. The private setup identity is used for recovery only.

For an observed readiness refusal, `unfinished_observation.trace.ready_reason`
can be `key_locked` or `store_unavailable`. It comes from the catch in the
selected dispatch or worker call. The false return must already have completed
before the response anchor or another existing clock sample strictly inside the
40-second window. A missing, ambiguous, late or failed sample leaves null even
if the refusal itself is visible. This diagnostic cannot authorize a crash,
identify an earlier run's cause or justify a probe, unlock or retry.

Keep the mode-0600 evidence file restricted. It retains required hold
attribution and code sites, controller details, LIVE lifecycle attribution,
signal and teardown receipts, and the QA-relative SQLite failure destination.
Stdout omits those identifiers, paths and values. Neither output includes the
unfinished task ID, PID, session digest, copied records, raw SQL or logs.

In the QA task's `output/<task_id>/` evidence, record the PR head SHA,
unfinished-session scenario, measurement methods and these observations:

| Observation | Required evidence / outcome |
| --- | --- |
| Boot time | Elapsed time from process start to startup complete (`Application startup complete` / `startup_total`). |
| Org loading | Record loaded/held counts and `held_orgs`: each org slug, closed reason, and matching original startup diagnostics (step, source file/line and code-only stack). Missing attribution is explicit; exception text, SQL values and other frame locals are excluded. All configured orgs must load with none held on both boots, before and after deferred validation; preserve every hold on failure. |
| Admission | Time from process start to admission open is **<= 60 s**. Export redacted `scope_blocks` at the admission wait boundary (including timeout) and after smoke: public counts by kind, registered reason codes and truncation/unavailable flags, without org/agent/session/record identities or generations. |
| Event-loop responsiveness | The maximum observed gap across both boots and smoke actions must be **<= 2 s**. Both boots must supply a valid measurement. A missing or invalid sample leaves the maximum unknown and fails the run. Diagnostic capture starts after one second of stale heartbeat so watchdog sampling can observe borderline delays; it retains the eight stalest source-relative code stacks, with no locals or copied values. Diagnostic capture does not change acceptance. |
| Thread reply | One thread reply succeeds on the copy. |
| Task launch | One task launch succeeds on the copy. |
| Unfinished session | Copy-only SIGKILL, original session identity retained, real restart-failure audit, recovery outcome and seconds recorded. |
| Integrity lifecycle | Require `integrity_lifecycle.status=PASS` with complete validation and all light obligations accounted for on both boots, independent final shutdown and a fresh successful companion on the same exact build. |

The private observer emits the load marker only after the builder returns. Match
configured roots to discovery, each attached object and database, serving
membership and both held-org samples. Full reads require the original result
through snapshot exit and load return. A deferred full read needs the original
deadline interruption, both committed audits around successful read-only
validation and finish, cleared reason and successful retirement including
notification work by the second inventory. A later completion during smoke
cannot satisfy this check. Missing observations, even with zero pending, fail.

Every object with light reads owes one initial handoff on that boot. Require
pending consumption, registration on the installed monitor and matching
scheduled slug and root before yielding. Match the protected
`workflow_logical_audit_attached` event to its own handoff and final log
interval. Only a fully accounted full-only boot with no light reads, pending
work, registrations or events may report `zero_proved`. The intentionally
interrupted first boot has no graceful close. On the last boot independently
require reference clear, awaited idle monitor close, protected
`workflow_integrity_monitor_closed cleared=True`, settled queue, native,
job and diagnostic work, closed attachments, empty membership, successful
ASGI acknowledgement and protected Uvicorn completion. A bounded return
with work still owned fails even if cleanup later succeeds. Reconcile the
flushed stream after exit and reap, before disposal. Hidden, duplicate,
misdirected or out-of-order delivery fails.

Before capture the parent always runs a separate isolated companion in task
scratch with a fresh invented eligible database. It uses the original logical
helpers, checks durable checkpoint and positive row progress, retained data,
protected output, settlement, reap and deletion. The result remains
`incomplete` even when this bounded work qualifies.

A dedicated Linux child subreaper owns only the companion process tree.
It starts before the exercise and waits for the original child and any
adopted helpers within the same 75 seconds. An adopted helper fails the
exercise even if it later exits cleanly. Delete companion scratch only after
the owner confirms no children remain and the parent reaps the owner.
If settlement cannot be proved, leave the private directory in place and
report `integrity_companion_cleanup_unresolved` without a path or reap credit.
Every preflight failure stops capture. Recheck both producers independently at the end against the
same attempt, verified commit and measured mounted bytes. Verify the clean
guarded checkout independently before use and at handoff. Neither producer
can supply missing evidence for the other. Keep identities, rosters, source
digests, log spans and private streams out of both exports. Report only
bounded counts, categories, order and outcome flags for this gate.

Record failures and unavailable measurements honestly; lint/static results do
not establish these outcomes. Keep evidence to sanitized timings and outcomes.
The harness records live daemon identity, admission and unit/session process
sets before/after, and verifies teardown of the copied daemon, private manager,
bus and delegated scope/cgroup. No idle-window or quiet-session prerequisite
applies. LIVE acceptance requires identical daemon PID/start identity and
`admission_blocked`, plus read-only audit/session-row attribution of every
unit/process difference to normal non-harness lifecycle, including the QA
task's own session exit. The sanitized per-row hashes, lifecycle row IDs and
session hashes accompany the result; unsupported or ambiguous changes fail.
Subprocess churn in an unchanged native unit also requires its current,
unended audited task session. Sequential hashed native names must additionally
match the retained invocation journal and visit key; a retained session ID on
a terminal task cannot establish this attribution.
Scope names alone never prove attribution. Signal paths are limited to direct
Popen children with a freshly checked cgroup inside the qualified owned scope;
the owned-signal audit must show no signal outside that scope. Private native
manager operations resolve only in N. Real task/thread `memory.high`,
`memory.max` and `pids.max` readbacks must be present and match enforcement;
reported systemd properties alone do not qualify. All private processes must
be reaped and the owned scope/unit/cgroup absent after teardown.
Deletion is the default, on both successful and failed runs; the existing
`--delete` option remains accepted. A failed smoke, capture or LIVE comparison
does not prevent deletion once it is safe. The harness removes only the root
it created, after proving the owned scope inactive, cgroup absent and all
private processes reaped (or that no launch was attempted). Only `launch.private.json`
can prove the scope child was reaped and only `bwrap-launch.private.json` can
prove bwrap was reaped. Inner observations cannot supply either proof. A missing
proof fails integrity and retains the root with its exact reason.
The harness makes directories
owner-writable through no-follow directory descriptors, never changes linked
targets or traverses another filesystem, refuses nested mounts (including bind
mounts), and verifies the root is absent after removal.

Sanitized evidence records `runtime_tree_path`, `runtime_tree_deleted`, logical
`runtime_tree_bytes_before_delete` and `bytes_freed` (apparent bytes, counting
hard-linked files once, as with `du -sb`), plus target-filesystem available bytes
`target_free_bytes_before` and `target_free_bytes_after`. On unsafe teardown or
deletion error it records `retained_path` and the exact fixed `retained_reason`,
including missing process/scope proofs; `end_to_end` is FAIL. Partial deletion
never claims bytes freed. A failed evidence read cannot bypass this finalizer.

`--retain-for-diagnosis` is the only intentional retention option, mutually
exclusive with `--delete`. It records the flag, path and reason and returns
FAIL/incomplete even if smoke checks passed. Use it only with a written owning
manager diagnosis hold; record that authorization and the active task responsible
for deletion in the task evidence. That task must delete its retained copy and
record size, absence and filesystem free space before it ends. The flag itself
does not authorize a hold. Missing teardown evidence blocks QA PASS and the
release/merge gate until resolved or explicitly accepted by the manager.
Private logs and snapshots are never evidence exports.

Before every run, the operator also checks for orphaned copies under
`~/.happyranch-qa/*` per KB `release-restart-on-copy-qa`: delete a direct,
unaliased child only after its creating task is terminal, no active task names
it as a diagnosis hold, and `/proc/*/{cwd,root,fd}` and mount inventories prove
no process holds it, including private mount namespaces. Keep and report active
copies. Apply the same size/absence/free-space teardown evidence to each orphan.
The harness never sweeps or mutates sibling QA roots.
Source issue #2042's known rediscovery stall may
still appear; report the observed gap honestly, without attributing a new
failure to that issue solely from its duration.
**Runtime copies stay on the founder's machine and are never uploaded to
GitHub, CI, artifacts or any external service.** Do not put copied databases,
WAL files, credentials or runtime trees in the QA evidence directory.

This is a **QA step, not a required CI check**. THR-291 required checks stay
lint/static only: `Source Boundary Lint` and `Web Lint (Node 24)`. Making the
restart exercise a required check is founder decision THR-416 D3 and is **not
approved**. Existing independent review, scoped QA and guarded merge gates
remain in force; see [CI and testing contracts](contracts/ci-and-testing.md).

## Keeping the list current

A PR that adds, moves or renames a protected-core file updates this page in the
same PR, with the concrete current path and a one-line reason. Include any new
admission cause-registry owner when it exists; do not list planned files.
