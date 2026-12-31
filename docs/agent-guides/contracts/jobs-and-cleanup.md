# Jobs, disk sweeping and workspace cleanup contracts

## Temporary storage guidance and visibility (THR-307 seq430)

Task-owned jobs already prepare the owning task's
`<workspace>/.happyranch/task-tmp/<task_id>/` and set `TMPDIR`, `TMP`, and `TEMP`
through `apply_task_scratch_environment`. Disposable callback examples use
`"${TMPDIR:-/tmp}/payload.json"`; expand that expression before writing with a
file tool. Thread invocations without a task binding keep their default
environment, with no new directory or cleanup. See [temporary-storage guidance](../agent-executors-and-permissions.md#task-temporary-storage-thr-307-seq430)
for browser profiles and the Unix socket length fallback.

The nightly JSON report includes advisory `system_tmp` counts and top ten
observed allocated sizes. It never makes `/tmp` a cleanup candidate. The scan
runs after candidate work, admits at most 0.2 seconds inside the existing sweep
deadline, and caps root entries, size entries, per-tree entries and depth.
Partial/unavailable results do not change sweep outcome or eligibility. See
the [sweeper spec](../../specs/2026-10-15-nightly-disk-sweeper.md#temporary-storage-guidance-and-read-only-visibility-thr-307-seq430)
for exact limits and interpretation.

> Moved verbatim from the repository-root `AGENTS.md` on 2026-10-30. Sections keep
> their original relative order. Where a later section says it supersedes or
> extends an earlier one, the later section controls; sections marked
> "Historical" are retained evidence, not current instructions.

## Graceful job shutdown (THR-357 Fix 3)

After the existing runner/producer admission fence, `begin_job_shutdown()`
suppresses job-terminal task resumes and sends TERM before runner drain. A
spawn already awaiting its Process receives TERM on binding. After the
unchanged queue consumer/native drain, `terminate_all_inflight()` waits the
remainder of the 30-second grace, sends KILL and awaits finalizers before
cleanup diagnostics and DB close. Shutdown never claims a parked task; startup
recovery owns the next resume. Signal ownership and first-cause rules are
unchanged. Daemon wrappers allow 60 seconds; task-terminal and runtime-timeout
job grace remain 5 seconds. The full #1276 fix remains on hold.

## Jobs — automatic admission (THR309seq1)

Structured `jobs show --json` and `jobs output --json` receipts require the
job's exact owning task and that task's current live session for the job's
agent, even after job completion. A genuine resumed live session of the same
task is accepted; a successor task or inactive session is refused. Receipt
`409 session_mismatch` details name the reason and carry `expected_task_id`,
`expected_session_id`, `expected_session_state`, `presented_task_id` and
`presented_session_id`. Expected state is `active` or `inactive`; an unseen
active session ID is withheld (null), rather than disclosed as a credential.
The CLI distinguishes a withheld active ID from no active session explicitly.
For predecessor jobs, existing unbound read-only `jobs show` / `jobs output`
remain available with original attribution; never pass a predecessor SID.
Neither the bearer shortcut nor job completion bypasses structured binding.

Obtain required content authorization in a thread BEFORE submission. From a
genuine ordinary task/session omit review_required or set false; rationale is
optional. Parsed true refuses422 before allocation (CLI exit2), without silent
flip/retry. HTTP201/CLI exit0 is admission, never script success; inspect actual
reason/exit/output. Legacy true pending rows/history stay inert and visible as
disposition backlog. Manual /run is a nonexecuting410 tombstone; both CLI run
aliases exit2 and both Web details retain only pending Reject/running Stop.
Initial cwd/interpreter preflight allocates no job. Later authenticated false,
never-launched prerequisite loss alone may commit failed/spawn_failed with
NULL start/exit, genuine finish/diagnostic/agent audit and postcommit wake.
Preserve owner/session/Pause/possible-launch/race winners, existing running CAS,
limits and all-terminal resumption. No schema/auth/permission/credential/general
notifier change or deployment follows. Current contract: [Jobs](../../specs/2026-05-26-jobs-design.md).

### Stop authority (THR-462)

Use `happyranch jobs stop JOB-NNN --org ORG --task-id TASK --session-id SID`
with the **caller's** current ordinary task and session. Only a valid bearer
with neither query field selects founder. Either field selects agent checks
even with the CLI bearer. Both must be nonblank. Missing or nonrunning jobs
still return 404 or 409 before binding checks. A mismatched binding or
unauthorized target returns 409 `session_mismatch`. A current recovery
session gets 403 `recovery_purpose_forbidden`.

The owning agent can Stop across its own tasks. A manager can also Stop one
job their current worker started. The canonical roster and loaded teams must
agree, with one executable manager registration, explicit worker membership
and matching active roles and teams. The job agent, owning task assignee and
running `reviewed_by` must all identify that worker. Task labels, ancestry
and a worker's session confer no manager authority. The worker may be waiting
without a session. Other jobs, the child and its parent keep their normal
lifecycle. Only the full terminal set releases a job wait.

A real signal records `job_stopped` on the owning task with the caller's ID
in `agent`, the selected ID in `script_request_id` and the existing
`stopped_by` category (`agent` or `founder`). The original initiator keeps
the terminal audit. No signal means no request audit. Historical records stay
intact. This adds no access to reads, receipts or other operations.

Stop200 acknowledges an owned Stop signal request, or the proven-dead retained
job settlement described below. CLI says “Stop requested”; inspect show/wait for
the actual row/reason/nullable exit and output.
Running without a signal target returns409 `job_runner_pending`,
`job_runner_finalizing` or, unless retained-job death is proven,
`job_liveness_unknown`. Unavailable attribution/history
returns409 `job_owner_unavailable`. Stop no longer checks affected/causal team-move
holds; the `team_move_native_held` response model and exception translator remain
compatibility surfaces. Actual owned Stop remains possible under active root Pause.
Signal/audit503 states request_issued true/false/null. Do not blindly retry.
Startup retains unproven running jobs with explicit unknown liveness;
missing PID/maps, daemon death, timeout and absent native layout prove no orphanhood.
Actual DB attachment/original preparation/attempt/runner/Process fences prevent
cross-org ID collisions and stale-owner signals/removal/writes. The original job
row/CAS, one trigger audit, actual producer and strict Pause disposition commit
before local release/hint/wake; failed tails and descendant uncertainty remain.
Output is directly awaited by the two owned stream pumps, with fresh identity
fences and no per-line Task, intermediate queue or durable-history replay.
Actual buffered tails finish before terminal composition; error/cancel tails
are joined or retain uncertainty. Failed live publication is logged, preserves
file capture and the real result/first cause, and cannot certify retirement.
Wait/SSE use durable terminal reads. Both Web details preserve cached details/logs
on read failure and offer explicit fresh detail-only Refresh status when streaming
is unavailable. No automatic reconnect/polling addition; reopen/reload separately.
Stop success/error settlement refreshes actual detail/list; locale changes issue
no requests. A terminal hint alone never verifies [done]. Source publication is separate
from deployment or historical recovery.

### Independent runtime budgets and retained-job diagnostics (#1699)

A bounded job starts a small guardian as its original session/group leader.
The script child stays in that group and inherits the same org-fence descriptor
as before. The guardian closes its extra fence copy after spawning; it never
unlocks the fence. It survives daemon loss, writes and fsyncs
`jobs/JOB-NNN.err.timeout.json` with `reason=timeout` at its monotonic budget,
sends group TERM, then group KILL after five seconds if members remain. It
continues supervising background group members after the script leader exits.
The guardian pins the group identity until exit. Normal daemon supervision reads
the same marker, preserves an established first cause and commits one terminal
result; its wait timeout is a fallback after budget plus TERM grace. Storage is
reserved before script launch; marker-write failure still kills the group and
attempts a stderr diagnostic. No parent-death signal or EOF release is added.
External Stop/shutdown TERM does not start the guardian's five-second timer or
send a duplicate group TERM: the daemon owns escalation, including its existing
30-second shutdown grace. The independent budget remains active after that
request and after parent loss; if it expires first, its timeout policy applies.
The reserved `jobs/JOB-NNN.err.launch.json` channel confirms a successful inner
launch with `format=job-guardian-launch@1`, `status=started`. The runner also
requires a byte on a private helper-only admission pipe, sent only after the
record's file fsync and parent-directory open/fsync succeed. The script does
not inherit that pipe. A readable record without that acknowledgement is
`failed/spawn_failed`, including failures after JSON flush. Missing or invalid
confirmation also covers timeout-sidecar reservation, identity publication or
inner launch failure. The helper emits the error on
stderr before exiting. A helper exit code alone never proves script completion;
confirmed script nonzero exits retain `completed` and their actual exit code.
Unbounded jobs retain no deadline. On healthy Linux they also use the scope
guardian described below; on macOS and unavailable Linux backends they retain
direct launch. THR-359 OPTION A's setsid/daemonize escape blind spot now applies
only to macOS and Linux fallback.

New launches record PID/PGID, session, timestamp and Linux boot ID/start ticks in
`jobs/JOB-NNN.err.process.json`, without a schema change. On boot, retained
running jobs without positive death proof are still `job_liveness_unknown`;
proven-dead ones are settled as described in [Automatic retained-job settlement](#automatic-retained-job-settlement).
Startup logs, `jobs show` and the
job-detail route expose advisory `fence_observation`; the setup status's
`writer_blockers` names matching job IDs, holder PIDs/PGIDs and age in the
`writer_exclusion_unproven` detail. Linux observation matches fence device/inode
in `/proc/locks` and the recorded groups' actual FD lock records. The latter
remains useful after the acquiring daemon dies and the global list omits its
inherited flock. Missing legacy identity, unsupported platforms, I/O or bounded
observation exhaustion report `unavailable`. Limits are 1 second, 1024 jobs,
65536 process entries, 4096 candidate FDs and bounded individual reads. Empty or
unavailable observations never certify exclusion or process-tree quiescence.
The workflow status route gets job IDs through the existing fenced attachment
and bounded database reader. Without that attachment, observation is unavailable;
the diagnostic opens no database and acquires no new fence.
A timeout marker is visible even while the retained DB row remains running;
these readers never change rows, kill, adopt, clear holds or release descriptors.


For a retained running job with no live registration, the existing online
Stop command (unbound for founder, bound as above for agents) can settle **already-dead** processes on Linux.
When a process record is present, it requires a readable valid identity sidecar for that exact job, including
positive integer PID/PGID/SID/start ticks, the original session-leader equality,
an aware timestamp and a valid boot UUID. A different current boot proves the
recorded processes dead. On the same boot, the leader must be absent or have
different start ticks (parse stat after its final `)`), **and** a complete bounded
`/proc` scan must find no process with either the recorded PGID or SID. Zombies
also refuse until reaped. A reused PID alone never suffices. The existing advisory
fence observation must additionally be `observed` with no matching holder;
`unavailable` refuses, even with independent process-death evidence. Prior-boot
records cannot hold current-boot descriptors; a reused leader outside the original
group/session no longer hides an otherwise available advisory observation.

When the process record is genuinely absent, Stop instead requires the unique
authenticated start audit id S and a later native `task_scratch_report` audit W
with a canonical kernel `boot_id` different from the current kernel boot UUID.
The start audit precedes launch; a running row is never relaunched after reboot.
The report collects its boot UUID afresh before insertion, so a later witness
from another boot proves that execution and all descendants are dead. Its task
and report decision (including `unavailable`) do not affect the boot evidence.
No clock, age, task-terminal condition, process census or fence scan is used by
this branch. Only the first 64 reports after S, in ascending audit id order, are
eligible; the indexed candidate limit applies before JSON/UUID filtering. Each
payload is limited to 64 KiB in SQL before decoding and charged to the shared
16 MiB/two-second proof envelope. Evidence outside that window grants nothing.
SQL/read errors, oversized payloads, exhausted budgets and late results refuse;
an admitted blocking OS/SQLite read may itself return after the deadline, but
its late result cannot grant settlement.

Only leaf ENOENT beneath verified real, unchanged parents selects this proof.
Malformed, unreadable, unsafe, dangling or nonregular records never fall through.
Missing or only-current-boot witnesses preserve409, even for a known dead process;
daemon UUIDs and `origin_boot_id` are not kernel evidence. Both branches trust
local recorded history and the genuine kernel proc source; forged history or a
database moved between hosts has the existing recorded-identity exposure.

The selected proof runs once before admission and again immediately before the existing
running-only CAS in the root/DB terminal transaction. Each pass allows two seconds,
65536 proc entries and 16 MiB of stat/boot reads; the existing fence observation
keeps its own smaller bounds. The absent-record branch repeats authenticated S,
selected W, both boot UUIDs and verified parent/absence identity; any change or
source switch refuses. Read errors, exhaustion, invalid required evidence,
unsupported platforms or surviving members preserve409 `job_liveness_unknown`
and the running row. This path sends **no signals**. It records `failed` with
`reason=orphaned_process_dead` for a recorded identity or
`reason=prior_boot_process_dead` for audit boot evidence, NULL exit code/duration and a genuine finish time,
never script success. It atomically adds the existing `job_run_failed` audit
(actual owner task scope, `script_request_id` job ID). Its actor is the original
run initiator: `reviewed_by` must agree with exactly one original start audit,
including its actor, trigger and persisted run fields. Missing, malformed,
duplicate or inconsistent run evidence preserves409 `job_liveness_unknown`
without writes or signals. The Stop caller never supplies terminal attribution.
After commit it emits the terminal hint and invokes the existing
all-blocking-jobs-terminal owner wake path. A racing terminal winner owns the
audit and wake. Unknown producer/Pause journals and all holds remain intact;
terminal status grants no fence release,
setup retry or cleanup authority. Same-boot rows without the sidecar remain refused.

### Operator stop with the daemon down

There is no offline settlement CLI. Once the daemon is online, use the existing
Stop path above to settle a positively proven dead retained job; live or unproven
retained jobs remain refused without signalling. Missing-record jobs require
the positive audit boot proof above. An operator with separate stop authority can use
the following manual Linux procedure while the daemon is down:

1. Read the exact job's `.err.process.json`; compare its `boot_id` with
   `/proc/sys/kernel/random/boot_id` and its PID's `/proc/PID/stat` field 22
   (`start_ticks`), field 5 (`pgid`) and field 6 (`sid`). Parse after the final
   `)` because the command name can contain spaces. All must match the record;
   never signal based on a PID, age or job row alone. Missing/changed identity
   requires separately authorized investigation, including for legacy jobs.
2. Use `lsof -p PID` and `/proc/PID/fdinfo/*` for recorded group members to
   confirm the exact org fence's device/inode. Recheck the original group
   leader's boot/start identity immediately before signalling. Send
   `kill -TERM -- -PGID` to that verified original group and allow five seconds.
3. If processes remain, repeat the original leader identity check before
   `kill -KILL -- -PGID`. A missing/reused leader does not authorize signalling
   a numeric group; stop and reconcile that uncertainty separately. Never
   unlink the fence, use `flock -u` on inherited custody or edit job/hold rows.
4. Observe actual group exit and fence descriptors afterward. A signal return,
   missing PID or global `/proc/locks` absence is not release proof. Independent
   original-owner cleanup and workflow setup latch rules still apply; this
   procedure grants no install, retry, historical cleanup or live restart authority.

Focused standalone checks (not the retired Python suite):
`uv run --frozen python -B -m unittest scripts.test_job_guardian -v`.
They include the private-runtime parent-SIGKILL demonstration, real inherited
flock/lsof and EX probe, durable marker, whole-group timeout and retained-boot
job/setup status output, retained Stop terminal/wake, live/member/identity/fence
refusals and concurrent terminalization. Native frozen/Darwin execution remains
separate evidence.

**Independent THR307 nightly disk sweeper — Founder seq117/134, ROOT TASK12353 recovery.**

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
tree gates. There is no schema, index or classification change. The seq361
registration scope is described below. There is no two-pass ordering without
real-night step 1 data.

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
residue ALWAYS prevents a complete night. Founder THR307 seq355 approving
seq354 item 2 also permits a located, item-scoped `dirty_unknown_owner` keep
when only an unknown guard/branch owner or final guard-file ENOENT holds a
worktree and one read-only existing Git status proves dirty/untracked work.
The original registration/location proofs still precede status, within the
same deadline and with the existing guard ignore. Every report lists the
original owner reason and absolute path; the worktree is never deleted or
repaired. Clean/error/uncertain observations remain blocking unknowns; timeout
still interrupts. Clean unknown-owner worktrees and empty unknown-owner scratch
folders are unchanged. Located inspected keeps and proven listed TASK arrivals
can satisfy coverage; unknown discovery/shared holds,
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

**Per-org native writer settlement.** The worker exits 0 for a complete sweep and 3 (`WORKER_INCOMPLETE_EXIT`) after
publishing its final report with any other outcome; the summary records
`worker_returncode`. Exit 3 is not an interruption. Any other nonzero exit,
deadline or shutdown still records `interruption` and `partial_mutation: unknown`.
Each org's `disk_sweep` native writer settles independently: only when its own
sweep provably returned (a later org entry exists, or the worker was not
interrupted), ran in `on` mode, has no `error`, and no candidate is
`inspecting`, `mutation_in_flight` or `partial_or_unknown`. Partial discovery and
retained candidates are known effects and settle. One org's failed, incomplete or
interrupted sweep never leaves a finished peer's writer unknown (previously every
incomplete nightly run left an `unknown` writer in every org, which startup
holds on).

`runtime/daemon/disk_sweeper.py` runs machine-local03:00 deletion for every normally
admitted org, sequentially under one1800s monotonic batch window, with an owned
stoppable worker process group. Eligible task scratch and registered clean
retained-ref worktrees require fresh job, recursive age and containment checks.
Unknown evidence retains.

**Founder THR-407 seq68 item 2** allows the nightly sweeper to reclaim a
task-tmp directory while its structural root remains open. The terminal
owner must have a timezone-aware completion time at least six hours old and
no unfinished job. An unfinished job anywhere in the org vetoes removal if
the literal task ID appears in `script_text`, `cwd_hint` or `cwd_resolved`,
even before a pending job's hint resolves. Matching ignores ASCII case and
requires no left delimiter. Only a following ASCII digit extends the ID.
Thus `-CTASK-2`, `../task-2` and `task-tmp//TASK-2` protect `TASK-2`, while
`TASK-21` does not. A live task brief anywhere in the org also vetoes removal
if it contains the absolute path or `task-tmp/<TASK-ID>` (ignoring ASCII case).
Unrelated sibling jobs do not block. Inventory and fresh admission use the same
[Phase1 rules](../../specs/2026-10-15-nightly-disk-sweeper.md#phase1-task-temporary-roots).
Terminal roots retain the whole-root job check without this six-hour delay.
Direct socket leaves and worktrees still require ended roots.

Founder THR307 seq461 adds two late phases after the old
phases finish across every org: reserved-name output leftovers after task AND
root ended at least 14 days ago, and verified archive-then-remove of registered,
known-owned dirty worktrees with newest payload/own-admin mtime at least 60 days
old. Existing lineage-job, native-writer, filesystem and preservation gates remain.
Output never removes whole task folders or compresses leftovers; mixed evidence
is kept, while DB/SQLite/WAL/SHM and provenance names protect the entire match,
including its root, enclosing components below task output and nested pure caches.
DB suffixes also protect compressed/backup compositions under the exact
[name rule in the sweeper contract](../../specs/2026-10-15-nightly-disk-sweeper.md#output-leftovers-thr-307-seq461-item-1);
no pruning around protected evidence occurs. Dirty removal requires read-back
verified working/staged patches, untracked tar and receipt within the combined
50,000,000-byte cap, then restore only the patches' tracked paths using literal
pathspecs (skipped for an empty set), clean without `-x` and non-force worktree
removal. Unchanged tracked files are not rewritten for stale index stat metadata;
their original snapshot guard still rejects later unsaved changes. The own
index-write baseline includes the clean-content check's stat-cache refresh;
subsequent index changes still refuse cleanup.
The 03:00 schedule, 1800-second budget and completeness definition stay unchanged;
unreached late candidates still veto a complete night.
THR307seq85/88 includes superseded for BOTH owner/root
and skips recognized finished jobs before owner-lineage lookup. Founder seq117
removes general OS-process eligibility for this nightly sweeper, including namespace,
cwd/root/exe/fd/environment inspection and the former four-name/zombie policy.
Seq445 adds only a root-level socket `/proc/net/unix` pathname veto;
JSON and org audit `process_scope` distinguish it from unchecked general usage; `process_exemptions`
is an unused empty compatibility field. Filesystem containment remains:
Linux reads `/proc/self/mountinfo` unchanged; Darwin validates a bounded native
getmntinfo/statfs table against pinned public XNU xnu-11417.101.15 LP64 size/layout
and root evidence. Missing, unreadable or malformed Darwin evidence retains
`unknown_mount_evidence`; unsupported platforms retain. Other cleanup owners
retain their own process gates.

S3 frozen cleanup dispatch uses the hidden daemon entry
`happyranch-daemon --cleanup-helper disk-sweep ...`; root worktree helpers use
`--cleanup-helper worktree-safety ...` and `--cleanup-helper check-path-use ...`.
These are the cleanup names; the same closed dispatch also accepts the fixed
`repository-git` and `repository-reader` children in both frozen daemon and CLI
(see [runtime configuration](../runtime-and-configuration.md#frozen-cleanup-helpers-thr-346-s3)).
Dispatch precedes daemon-home initialization, listener
binding or lifespan startup. Source/uv installs keep Python `-m` for the sweep
worker and Python script paths for the worktree helpers. The two worktree scripts
are release data in the existing bundled-skill inventory; the dispatcher and
sweeper are explicit PyInstaller hidden imports. This fixes invocation only:
unavailable process-use evidence still retains candidates; Darwin scanner parity
and the manual mount-parser repair remain S4 work.

The sweeper revision is `code-sha256:` over loader-provided code for
`disk_sweeper`, `_disk_sweep_fs`, `_disk_sweep_output`, `_disk_sweep_archive`, daemon
`app` and `orchestrator.org_config`, with
module names framed and nested code filenames normalized. It uses source/wheel
and PyInstaller PYZ loaders without requiring loose `.py` files or Git. The code
identity is Python-bytecode-version-specific, not a source-tree/release SHA.
Missing/unsupported loaders, absent code or read errors still refuse before
worker launch; no placeholder revision authorizes a sweep. Reports/audits retain
the existing revision field. All deletion, stop, ownership and timeout gates stay
in force.

Under Founder THR307 seq194 item2, nested Git repositories and `.git` files/
directories, Unix sockets and FIFOs inside admitted task scratch are disposable
under either Phase1 ownership rule, with the Founder THR307 seq405 exception:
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
[precise payload/platform/race contract](../../specs/2026-10-15-nightly-disk-sweeper.md).

Socket/FIFO handling uses no-follow
stat/allocation and contained unlink, never endpoint/content I/O. Linux uses
metadata-only O_PATH descriptors and observes the pinned inode after unlink.
Darwin never opens any leaf: a final no-follow stat through the verified parent
uses the strict signature for metadata and the witnessed shared-payload comparison
for payload. After its own successful unlink, internal-only siblings allow only
that identity's exact expected nlink decrement/ctime change; witnessed outside
sharing permits nlink/ctime drift with original stable fields exact.
Darwin loses post-unlink observation. Its non-atomic stat-to-unlink window (and
Linux's fstat-to-unlink-by-name window) remains an accepted same-UID threat-model
limit, never an atomic identity guarantee. Devices/unknown special types retain.
Worktrees and
Git metadata keep strict special-object checks; all ownership/jobs/age/link/
mount gates and durable manifest/lock/output exclusions remain.
Any different linked registration strictly beneath a worktree candidate retains
its containing candidate, even if ignored, detached or not named as a task root.
Use the discovery census and fresh own-registration proof at admission and before Git
remove, contained repair and single retry; siblings do not veto one another.
At discovery, Founder THR307seq235 approving234 permits registration-local retention
only after exhaustive literal no-follow names, fresh common/admin/entry identities,
canonical unique reciprocal mappings and task-root/containment reconciliation before Git.
An ordinary index/HEAD/auxiliary read/change error retains its proven worktree with
its exact metadata path/native cause; independently validated same-repository peers
can progress. Founder THR307seq285–290 permits a safe admin entry with final
`gitdir` ENOENT to remain an unmapped residue after the same exhaustive census
and conventional-root reconciliation. Empty entries qualify; nonempty entries
require valid commondir and strictly safe/readable remaining metadata. Its scope
is the literal admin entry, candidate_count=0, with the exact native gitdir cause;
no worktree location, candidate, HEAD, branch, linked row or allocation is inferred.
Discovery stays partial/incomplete and residue is never repaired, cleaned or pruned.
A literal unregistered conventional TASK directory without a `.git` pointer
retains only that path as `unknown_unregistered_task_worktree:<exact path>`.
At discovery, across censuses and Git listing, additive TASK roots and new canonical
reciprocal TASK-folder/admin-entry pairs retain only the arriving task with that same reason;
existing identities/pointers must remain exact, and a new pair's admin name must
also be a TASK name. The arrival latches partial discovery; a proven, listed arrival does not block coverage.
At discovery, other missing or changed mapping/enumeration/entry, non-TASK additions, unsafe
alias/hardlink/special objects, conflicting backlinks and unknown descendant
locations still retain the shared scope.
Rule4-prime retains every worktree candidate in every repository/org when either
completed existing admission snapshot contains a non-root `.git` of any ordinary
file/directory/live-or-dangling-link form, at any depth. The reason is
`possible_nested_worktree:<first sorted literal absolute .git path>`; only the
candidate's own root `.git` is exempt. This is unconditional, latched, and checked
at initial/fresh/repair/retry admissions before snapshot mismatch can mask it;
linked_descendant keeps precedence and prior mutation stays partial_or_unknown.
It adds no scan, nested content read, ownership inference or cross-org pre-pass;
scratch under seq194 is unchanged. At discovery, real Git rows must still exactly
equal the primary plus proven linked paths, allowing only captured-list omissions of newly
arriving validated TASK pairs, which remain locally retained for the attempt.
All proven paths, including locally uncertain non-task descendants, protect
containing trees at every final remove/repair/retry boundary. Retention is latched
for the attempt, never clearance; own metadata and shared topology stay fresh.
For local unknowns observed at discovery, reports keep discovery partial, known-only
counts and unknown allocation;
repository-wide prune is removed for every scope.
Local `metadata_changed:<exact native path>` reasons append bounded
`;signature_change=` JSON for `snapshot_to_read`, `pre_git_censuses` or
`post_git_census`, using only already compared differing old/new integer pairs
(device, inode, type, mode, size, mtime_ns, ctime_ns, nlink; absent side null).
Equal observations add no reason; earlier native causes, within-read/shared
errors, prefix categories and report/audit keys stay unchanged. The audit carries
the same updated org object. No new observation, writer attribution or clearance.
Preserve manifests/locks/output, dirty worktrees and
branches. No legacy receipt/count/rotation policy is imported into this new
mechanism; legacy cleanup, flags and seven sessions are unchanged. Dry run never
chmods/removes/prunes. One JSON/existing-shaped audit reports attributable allocated
removals and unknown/partial/unreached scope, never physical freed-byte invention.
Obsolete `disk_sweep` input of any shape is ignored; unrelated config validation
stays active. Effective `mode` is on for scheduled work and dry_run only for an
explicit preview; reports no longer carry `configured_mode`. Founder seq134/136
authorizes all-org activation after reviewed delivery without another activation
decision; root TASK12353 owns normal rollout/serving verification and seven actual
on-night receipts. Source publication alone does not change loaded code. Original
TASK11742/JOB4898 recovery and root11948/PR1128 remain separate. Read the [current contract](../../specs/2026-10-15-nightly-disk-sweeper.md)
and runtime guide before changing it; independent review/scoped disposable QA and
normal hooks/static checks remain mandatory. Python units stay retired.

**Current THR-259 workspace-cleanup safety contract.** The shared cleanup procedure accepts only a closed-schema, non-truncated host-job receipt binding the current task/session to the actual job, agent, stored command, interpreter, resolved cwd, timestamps, terminal result, complete output totals, and exact scanner coverage except for the [verified timeout and no-hit unknown cases](#workspace-cleanup-owner-activity) with fresh owner proof. There is no direct fallback. PR evidence is completely paginated and repeated, and open, closed-unmerged, duplicate, changing, conflicting, or malformed rows refuse. A removable containing worktree must be registered at its owning primary checkout's exact `.claude/worktrees/<TASK>` path on `task/<TASK>`. A cache must be positively Git-ignored, untracked, and absent from status before isolation. Before action and again at the action boundary, the literal candidate is completely walked without following symlinks; nested mounts, cross-device or foreign-owned entries, protected descendants, unreadable/capped/changing evidence, and identity drift refuse. The only external-link exception is a recorded `python`/`python3`/`python3.N` link directly under an owned literal `.venv/bin`, resolving to its configured uv store or `pyvenv.cfg` home outside every protected/workspace/candidate root; deletion unlinks and never follows it. Measurement includes the root inode, and success requires literal absence plus unchanged protected-path identities. Failed restoration after isolation is measured `isolation_anomaly`; failure after deletion starts is measured `removed_with_anomaly`. Both are exit-3 batch halts, never refusals, and account for original, isolated, and isolation-directory residuals without false zeroes. Batch resume accepts only a unique closed-schema terminal row exactly bound to the current manifest and argv; timeout, signal, malformed/mismatched output, unreceipted nonzero exit, runner exception, exit 3, or any unclassifiable outcome halts after journaling and before another candidate. Preparation compares explicit aware terminal instants with exact inclusive604800/86400-second floors and both action-time rechecks; naive/missing/malformed/changed times refuse. The packaged preparation helper freezes cap40/historical overlap exclusions without refill and distinguishes useful, honest complete empty/no-repo, and incomplete evidence. The packaged outer observer validates one supported request with omitted/relative cwd and actual remaining budget, never submits or retries a job, requires readable self host-init/unstacked-proc and protected metadata including workspace .codex/.aws without content reads, and adds no root-PID1 namespace-equality veto. Baseline failure admits no default packaged batch; batch and postcheck failures/drift retain both native causes and stay nonzero/incomplete. Empty leaves preserve native receipts without fabricated host baselines. Failed/unpublished authoritative lifecycle overrides local success/results; the genuine bound callback is the final session action. Known-excluded nonempty inventory requires verified same-bound preparation, original/copied inventory and manifest/history hashes, owner/native receipts and consistent excluded rows for no-action completion; state labels alone never suffice. Admitted result/pending facts do not bypass missing/failed inventory, baseline, postcheck or write evidence. Native batch argv/cwd/exit/raw is retained before fallible postwrites; after/sequence write failure stays unknown/nonzero with source/binding and both causes, using bounded captured cleanup_sequence_fallback JSON when sequence persistence fails. JSON writers flush/fsync/close one exclusive .NAME.pending sibling before no-clobber hard-link publication; pending siblings remain evidence and are never canonical inputs, with no unlink dependency or added directory-fsync/crash guarantee. Report --sequence accepts the exact captured failure fallback, retains native causes/source/binding/pending facts and blocks; missing canonical sequence also yields blocked intent. THR259seq506 repair grants no new cleanup allocation.

The nightly THR-407 open-root rule applies independently of the THR-195
workspace-cleanup hook below. It grants no additional hook or agent authority.

- **Task-scratch reclamation contract (THR-195 B1).** `runtime/daemon/task_scratch_reclamation.py` accepts only immutable finalized ledger rows for valid canonical manifested `TASK-*` roots. Its caller-constructible `*Assertions` values are explicitly untrusted shapes, have no permissive defaults, and reject missing, malformed, stale-boot, truncated, ambiguous, unsupported-platform, recovery/job/live-reference, unavailable, or internally inconsistent values; B1 does not establish their provenance or independently validate lifecycle/liveness/current-boot authority, whose producers are deferred to B2/B3. The private `collect_revalidate_seal_consume_disposable` seam retains the typed values from each existing bounded E/C admission, compares liveness/session/process and complete coverage projections (including bucket classification/accounting and dominance) across E1..E4/C1..C3 while excluding collection timestamps, and binds final C3's canonical workspace/root/manifest/census fields to its successfully sealed stack-local row. It refuses malformed/private-identity/boot-mismatched or exhausted bounded observations before execution, and a partial executor failure claims zero while preserving the remainder for a fresh refusal. The sole production caller is the bounded pre-agent `run_step` hook. It is disabled by default through the strict boolean `workspace_cleanup.reclamation_actions_enabled` (default `false`), and disabling affects later admissions only — it cannot revoke an already admitted consumer call. It acts only on a third-or-later cleanup ordinal whose scheduler-created preclaim owner is assigned to a registered in-memory `TeamsRegistry` agent and reconciles to this invocation's initial successful `0 -> 1` claim (the first two runs stay report-only), applies one shared one-second deadline and at most 23 read/load admissions with no refill or recovery, and makes at most five best-effort calls to the unchanged consumer. Each attempt records the owner `workspace_cleanup_reclamation_attempt` audit before the prompt carries the known facts into the ordinary completion summary; the transported remainder is exactly the returned `after` accounting or `null`; scheduler triggering/order remains unchanged. It adds no writer fence or future-writer/same-UID guarantee. Sealing also re-derives the canonical root and applies the 60-second newest-mtime floor. Execution hard-skips Git/worktree/bare-repository ancestor or descendant evidence and cross-device ambiguity, uses fd-relative no-follow pathname removal with verified parent/root identity, exact allocated-byte/inode accounting, and complete protected manifest/lock/parent/directory-entry/sibling postconditions. Detected pre-action identity mismatches fail the row with zero reclaimed claims. Portable POSIX unlink/rmdir is not inode-bound: the threat contract deliberately excludes a hostile same-UID replacement in the final identity-check-to-pathname-syscall window, and does not promise that replacement survives. The separate report-only coordinator remains report-only after teardown and through the existing daily trigger; deployment, legacy-backlog eligibility, and activation beyond the explicitly enabled hook remain absent. Unmanifested `.happyranch/tmp`, `.tmp`, `.task-cache`, `.t`, shared `/tmp`, and pre-contract roots remain ineligible.

- **Report-only task-scratch evidence (THR-195 B2a).** `runtime/orchestrator/task_scratch_evidence.py` is consumed by the bounded report-only coordinator after task teardown and from the existing daily trigger. Task-scoped `task_scratch_report` audit observations record provenance, freshness, retention reasons and zero actual reclamation; no engine or deletion call follows. Its collector takes a finite, shared-deadline, fail-closed observation from full durable task/revisit/job/result records, advisory sessions, and platform boot/PID reference reads (Linux procfs or the shared Darwin native leaf); it checks admission before each bounded read, source open, and iterator advance, while a read already in progress remains nonpreemptible. Unavailable, partial, capped, stale, or identity-invalid measurements are not zeros; independently complete measurements (including zero) remain truthful when lifecycle, session, or durable authority alone rejects eligibility. Terminal rows, retained terminal results, and cleared trackers are not process-exit proof; B2b must recollect immediately before any action, and B3 remains coverage authority. It imports neither the engine nor `execute_ledger`. The separate database selection helper is read-only; its sole caller is the bounded pre-agent `run_step` hook, which supplies its initial `0 -> 1` claim context and per-read admissions. Each bounded SQL/decoding observation refuses as `None` when unavailable or malformed, and the helper still performs no config/consumer/audit work or grants action authority.

- **Darwin scratch routing (THR-346 S4c).** Default host observations use the shared strict native leaf and kernel boot-session UUID. Explicit nondefault `proc_root` fixtures keep Linux procfs behavior. Scratch scans every PID with no UID, name or privilege exemption; the worktree scanner retains its separate same-user scope. Known references retain even when other reads are denied. EPERM/EACCES, incomplete thread/region lanes, changed boot/population/identity, or exhausted original five-second/10,000 limits yield unavailable (null) counts, never invented zeros. Public negative region coverage currently remains unestablished, so Darwin scratch cannot claim global clearance; unprivileged protected processes may independently prevent it. Coverage uses the same no-follow, device, manifest, finite-budget and two-pass coherence gates on Darwin. Teardown/daily reporting remains report-only; the separate conditional pre-agent hook stays default-disabled with unchanged owner/ordinal/claim and stack-local ledger checks. Unsupported platforms refuse before the consumer collectors.

- **Report-only task-scratch coverage (THR-195 B3a).** `runtime/orchestrator/task_scratch_coverage.py` is consumed by the report-only coordinator with literal candidate identity bracketing, boot/time correlation and fresh recollection of any supplied coverage. It makes two bounded boot-bound observations of a fixed workspace partition, counts allocated bytes and entries (including hardlinks per observed entry), and describes dominant canonical or residual consumers. Every stat, open, dependent buffered read, directory read, and iterator advance is separately admitted against one deadline and finite shared bounds; manifest reads are limited by remaining actual-byte allowance and boot bytes do not consume that allowance. Literal no-follow validation rejects present symlink/non-directory optional, candidate-root, and manifest-parent paths, while absent optional parents are not invented as residual partitions. Incomplete candidate scans remain unknown and fail closed; observed repository/special entries remain disqualifying. Unavailable, changed, capped, zero, or partial observations are never ready. This is neither a permit, a free-space forecast, nor writer exclusion; B2b must recollect at action time.

- The temporary containment roots above are workspace-owned and measurable; they are not cleanup-eligible.

**Runtime guard ignore (THR-307 seq337 step 4).** Guard setup best-effort adds
`/.worktree-guard.json` to each clone's shared common-dir `info/exclude`. Git's
root-only ignore makes an untracked root guard clean for status and non-force
removal. Modified tracked/staged, negated and subdirectory guards, plus other
untracked files, remain dirty.
Aliased or unsafe excludes warn and are skipped without changing target bytes:
a symlinked/non-directory `info` parent, a symlinked or multiply linked final
file, or any non-regular final file. Setup and guard enforcement continue.
An unwritable exclude leaves guard enforcement
active and, absent another ignore rule, the worktree dirty. Existing clones gain
the line only on their next guard setup; the 91 observed guard-only dirty trees
are not a removal promise. Dirty/removal/containment and every other cleanup gate
remain unchanged. There is no bulk real-clone rollout in this source change.

**Daemon-managed workspace cleanup scheduler (THR-195).** Cleanup is a **system-default daemon capability**, independent of all user Schedules (founder ruling THR-195 seq 129; per-agent defaults TASK-6036). `runtime/daemon/workspace_cleanup_scheduler.py` — a sixth daemon-owned loop registered in `runtime/daemon/app.py` — measures EACH AGENT's own workspace on a bounded, fail-open budget (one wall-clock deadline shared across every git subprocess via `min(cap, remaining)` + post-call expiry checks; workspace/repo/worktree caps propagate truncation). A bounded timeout, error, or cap/truncation result that makes measurement unavailable bypasses only numeric threshold evaluation, so otherwise-due spawning continues with honest unavailable advisory context; only an available numeric result below 1 GiB skips. Per agent, when the latest due daily local 03:30 occurrence (org-tz; existing occurrences delimit half-open windows compared as UTC instants, nonexistent spring-forward times are skipped and ambiguous fall-back times use `fold=0`) is unserviced — no marker at/after it, including legacy weekly rows — and no prior cleanup task of that agent anywhere in the complete history is non-terminal, the daemon triggers an ordinary root task ASSIGNED TO THAT OWNING AGENT with a daemon-composed brief carrying the fresh advisory snapshot — never through the repository-refresh prompt seam, never touching `schedules`. The first TWO triggered runs per agent are STRICTLY report-only; from run #3 the brief is the approved TASK-5552 §4 cleanup contract (bounded, Git-aware, non-force, action-time-re-derived eligibility; the advisory block itself never authorizes removal). Both the daemon daily marker and manual dispatch use the ONE shared `workspace-cleanup` TASK system contract (`requires_repo=false`); the exact manual first line is `HAPPYRANCH SYSTEM WORKSPACE CLEANUP RUN (manual-dispatch)` and an unmarked manual request is inventory-only. Its bundled read-only `runtime/skills/bundled/workspace-cleanup/scripts/check_path_use.py` retains the THR-259 seq185 name and bounded cgroup exceptions for fixed login/session daemons. Positive use blocks. Under THR-407 seq107 a scan can be inconclusive only with fresh [owner-idle evidence](#workspace-cleanup-owner-activity). That is a snapshot with accepted later-opener/data-loss residual, never proof of OS-wide absence or executable identity. The shared procedure runs the scanner only through a task-bound host-visible HappyRanch job and accepts only an exact fresh matching receipt, with no direct fallback; candidate-specific task and trigger joins exhaust their keyset pages and fail closed on missing, changing, conflicting, malformed, or incomplete relevant evidence. A clean candidate may prove preservation through the accepted durable ref, an owning origin task branch whose head equals or descends from the candidate, an owning-task merged PR, or a containing any-task merged PR. The any-task route requires complete stable double-read discovery, merged/default-branch confirmation, and an independent complete stable compare; discovery alone and other-task unmerged PRs never count, while owning-branch unmerged evidence still refuses. Merged integration may not preserve original commit topology. Whole dirty worktrees remain protected; only a literal root `.venv` or `node_modules` cache may be removed after every cache gate and the 24-hour floor while tracked source bytes and Git status remain unchanged. Advisory content is aggregate-only and prominently ADVISORY / STALE ON ARRIVAL / not eligibility/candidate/safe-removal guidance; no path is enumerated; the advisory never establishes owner idleness. Routine scheduled and exact-marker manual cleanup reports remain durable on the existing agent page through normal task completion/results (THR-259 seq418). The scheduler creates no cleanup-report thread and workers have no routine thread posting or reuse obligation. Preserve all historical threads, messages, associations, results and audits; explicit founder-requested coordination, truthful anomalies, partial failures, unknown bytes, independent verification gaps and required current-session final report-completion remain. Kill switch: `workspace_cleanup.enabled` in the org `config.yaml` (default true). Docs: `docs/agent-guides/agent-executors-and-permissions.md`, `docs/agent-guides/orchestrator-contracts.md` §Daemon-managed workspace cleanup scheduler. First-two bookkeeping and the exact ordinal persist via existing durable mechanisms only (daemon-marked task rows via the complete read-only `Database.summarize_workspace_cleanup_marker_history` — bounded rowid keyset pages computing the exact all-history count, newest UTC instant and any-unfinished flag with no logical cutoff; lookup failures fail closed for triggering). After awaited measurement, task ID allocation, brief composition and ordinary task insertion run synchronously under existing `org.db_lock`, with no reporting-thread dependency; failed insertion is audited and never enqueued; workspaces are enumerated in bounded batches so no agent is starved; no schema/API/CLI/auth change. Disclosed unchanged limitations (daily cadence does not cure them): the selector's 1001-row history refusal and sixth-raw-terminal-row whole-batch refusal and the selector's bytewise-order refusal.

**Cleanup local evidence admission (THR307seq4).** The local evidence ordering is attempt envelope → fresh native gates → canonical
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

Submit repository batch jobs one at a time, only after the previous job is
terminal, to avoid census database contention. Only the preparation owner
and frozen candidate recalls, runner candidate recalls, peer tasks, trigger audit and the
observer's before/after acting-task recall get one retry after 300 ms.
Require a fully captured CLI exit 1, empty stderr and a single HTTP 503 on stdout with sole detail `census_database_busy` or
`census_database_deadline`. Only preparation candidate recalls and peer
`--cleanup-census` reads also accept `cleanup_census_unavailable`. Keep
both receipts on retry (preparation row `recall_attempts`, separate runner
captures or preparation/observer `owner_attempts`). Only the last reply enters validation.
A failed retry leaves owner preparation incomplete with an empty manifest,
drops the frozen row without refill, refuses the candidate
or leaves the observation incomplete. Capture uncertainty
on either attempt halts. The [read model](../../specs/formal/workspace-cleanup/CensusRead.tla)
covers each read independently of the outer batch.

Captured native uncertainty (output cap, timeout, spawn/capture failure, signal or
failed publication) is distinct from a fully captured ordinary nonzero gate
denial. The writer and every eligibility/coverage/resume/report reader retain
the native cause and block action or next admission, even with healthy enclosing
files or missing fallback. Native action/capture children inherit the candidate
cancellation group. The batch stops and reconciles its owned group before
terminal observations; outer capture allows that cleanup before forced kill.
Residual or unproven survival is unknown and unsafe, never clean completion or
permission to retry. Possible mutation remains partial/unknown without reuse.


**Owning-branch cleanup authority.** For daemon-managed workspace cleanup, an existing owning origin task branch is authoritative: if it does not contain the candidate commit, or its containment evidence fails, cleanup refuses without falling through to owning-task or any-task merged-PR proofs.

### Workspace cleanup owner activity

For daily and marked manual tasks, use
`happyranch cleanup owner-idle --org ORG --agent AGENT --task-id TASK --session-id SID --json`.
The CLI-only `GET /tasks/{task_id}/jobs/owner-idle/receipt` uses the same live
ordinary binding and deadline as `session-deadline`. The agent must match the
caller and task assignment. Stale or cross-agent requests return 409. The
receipt names the caller and lists blocking source IDs in `sessions` and
`jobs`, without other session IDs or invocation tokens.

The daemon checks SessionTracker, retained task preparations (including
workflow visits and recovery), thread and native producer owners, started
pending invocations, running dreams and wakes, firing schedules and every
nonterminal job in the owner’s store without pagination. Only the exact
calling session and jobs of the calling task are excluded. A live owner session
or another pending/running job returns `idle=false` with `owner_live_session`
or `owner_nonterminal_job`. Unavailable, partial or unknown state returns
`idle=false` with `owner_idle_unknown`. A successful CLI read alone grants
nothing. Require the matching receipt, Boolean true and three empty lists.

A reply, decline or native completion can commit before the executor exits.
Within the same bounded snapshot, replay thread attempts by invocation and
native dream, wake and schedule attempts across all occurrences, even after
a fire advances the schedule. Match each modern schedule dispatch to a
distinct launch open at the spawn audit, checking the claimed fire time
and prior successful count against the producer occurrence. A date end
with zero dispatches, no last fire and no spawned tasks needs no callback.
Any claims and attempts still require reconciliation. Registry loss does
not close an attempt.
Require matching ownership, producer settlement and settled, quiescent
attempts. An unclaimed thread preparation with no attempts cannot have
launched. A failed thread spawn may instead have the unique THR-407 seq88
retirement record for its final unlaunched attempt, bound to that preparation
and final lifecycle row. Earlier attempts must still be quiescent.
Keep terminal legacy records that predate lifecycle recording separate.
Missing or conflicting exit evidence, more than 32,768 thread lifecycle
rows for the owner, or exhaustion of the shared snapshot budget refuses
cleanup. These reads never settle a producer or change delivery state.

The same snapshot checks persisted tasks because startup can retain a live
executor without rebuilding its tracker entry. Every other owner task in
`in_progress` with no block counts as live, even before PID publication.
Pending tasks without a PID and terminal history alone do not block. Delegated,
job-blocked and escalated tasks can retain the last session ID and executor
PID. A saved ID alone does not prove activity. A retained PID on these parked
rows requires a unique completed or blocked result for the exact task, agent
and current session plus a fresh signal-zero probe returning process absent.
Invalid, occupied (including possible reuse) or indeterminate PIDs refuse,
as does any PID on a pending task.

Pause can retain `unknown` after an ordinary session ends. Only the following
terminal histories can establish producer closure. Match the journal org,
root, task, agent, parent and step fingerprint. Require ordinary ownership
(including ordinary job wakes), no later retry ordinal, no running capture
and no live Pause owner. Live trackers and reservations still veto. A released
reservation with no cleanup failure must match the closed invocation, task
and session exactly. No entry is changed. These checks establish no descendant
quiescence, Pause release or permission to retry.

- For the last session, require one step advanced, the same session ID, a
  unique exact result and fresh PID absence. The result binds the producer,
  while PID absence rules out a still-running executor after its callback.
  This covers histories with or without `producer_settled`.
- For a superseded session also require `producer_settled`, at least two steps
  advanced, ordered exact results for that session and the later current one,
  and the earlier session's own bound `memory_runtime_terminal` return with a
  single launch and integer return code. The current PID belongs to the later
  session and must also be absent.
- A failed last session without a result needs the same exact return,
  settlement and PID absence. A failure before first binding needs settlement,
  zero steps, no session binding, PID or result, and a sole matching native
  launch refusal for that invocation and session with `unclosed_preparation`.
- A cancellation without a result needs a sole matching native start for
  the first and current session, a zombie flag, cancellation timestamp,
  later `zombie_cancelled` audit and fresh PID absence. Ordinary cancellation
  alone cannot establish exit.

When a task needs a `memory_runtime_terminal` return, read at most 257
records for that task using the task ID index. The 257th record means
overflow. Require exactly one matching session in the complete history
of at most 256 records. Duplicate matches and overflow both refuse.

Terminal status or settlement alone never suffices. Other unresolved
preparations, unknown states and failed reads refuse cleanup.

Sequential visits must agree with the native task's owner and session.
Queued visits without a session can wait on a pending task. A running visit
requires an executing task or an engine-2 job wait meeting the parked PID rule.
Waiting or inconsistent visits refuse cleanup until resolved. Held and
terminal visits do not independently establish activity. The native task,
preparation and job checks still apply.

Keep both task-bound scanner passes. A positive hit always vetoes, including
use elsewhere in a cache’s containing worktree. A completed scan returning
exit 2 with complete `unknown` JSON and no hits is inconclusive. A verified
scanner-job timeout is also inconclusive with empty stdout or complete
matching `unknown` JSON and no hits, regardless of exit code. Each needs
the same owner proof as a clear scan. Reject missing or
mismatched receipts. Check owner activity on each pass and again immediately
before Git removal or cache isolation. Check once more with cache descriptors
held before recursive deletion. On a late denial or evidence failure, restore
and verify the cache first. Unproven restoration halts as an isolation anomaly.
A captured busy or unknown response then refuses the row. Failed capture or
publication emits `evidence_failure` and halts with exit 3 before another
admission, even without a capture file. The snapshot cannot exclude later openers. New task
sessions create their own worktrees and never reuse terminal-task ones.
External processes remain a residual risk. Root-terminal and nightly cleanup
retain their separate rules.

The current-use scanner treats a parseable leader `Z` as evidence for that task
only. It independently enumerates the bounded group frontier before requiring
leader namespaces or references. Repeated PID/TID, Tgid, starttime and complete
UID identity with repeated `Z` may omit only that task's dead references; live
workers still require their own `cwd`, `root`, `exe`, `maps`, private fd table,
mount/user namespaces and path resolution through their own proc root or
the Linux mount exclusion proof below. Missing
worker census after leader exit remains `unknown`; `Threads: 1`, a controller's
TIDs or a guessed singleton never substitute for a complete census. Canonical
positive ASCII TIDs, uniqueness, actual group membership and unique complete
Pid/Tgid/Uid/State status fields are required. Malformed identities, reuse or
credential changes refuse; ordinary live R/S transitions alone are not reuse.
Thread membership/count observations converge within the existing pass cap
and shared deadline, reserving final census and identity/view checks. Known
positive use remains `blocked` even with incomplete evidence. Public result,
coverage and row schemas, scan/Bounds compatibility and exits 0/3/2 are retained.

Run the Linux scanner in the daemon or job host mount namespace. A worker
sandbox with stacked proc mounts refuses by design. Before indexing mount
points, parse every host mountinfo row and count filesystem type `proc`
(the first field after ` - `) regardless of source. Exactly one such row
must exist in the entire table, rooted at `/` and mounted at `/proc`.
No other filesystem may cover `/proc`, a numeric PID entry, `self` or
`thread-self` under it, or any descendant of those process entries.
Unrelated submounts such as `/proc/sys/fs/binfmt_misc` do not mask process
data. Malformed rows or a failed population check yield `unknown` unless
positive use already blocks the candidate.

For every candidate, check the shared host mount table even when thread
membership is stable. On a direct ext4 `/` without intervening remapping,
canonical paths are also paths on that device. A mount at a different
path whose same-device root equals, contains or lies under the candidate
or its containing worktree yields `unknown` with `host_mount_alias`.
A directory FD through that mount can reach a child outside the observed
path prefix. Check stacked rows too. An unproven mapping or failed final
host table digest check gives `host_mount_unverified`. Positive hits
still block. Uncertainty prevents a clear scan.

If a foreign thread cannot see the candidate at its host path, the Linux
scanner can establish exclusion only for a direct ext4 root mount with
unambiguous candidate paths. It compares complete scanner and thread
mountinfo before and after observation (1 MiB and 4096 mounts per table).
Every host read must match the digest from the initial single-proc check.
Only the mount root may carry Linux's trailing `//deleted` marker.
Strip it once before validating the original path and comparing containment.
Mount points must remain normalized. Digests cover the unmodified tables.
Every same-device filesystem root must be disjoint from every candidate
and containing root in both directions. Only distinct tmpfs, devtmpfs
and devpts devices are otherwise accepted in the foreign view. Overlays,
ambiguous binds, nested candidate mounts, unknown devices, changed or
incomplete evidence retain `mnt_ns_path_unverified`.

A mount exclusion never exempts a thread from inspection. In addition to
path checks, the scanner compares cwd, root, exe and private FD magic-link
identities and maps device/inode pairs with the candidate tree, including
hard links and handles retained across namespace changes. For the root,
cwd and directory FDs, the scanner pins each directory with `O_PATH`,
rechecks its identity and requires its mount ID (from at most 4096 bytes
of fdinfo) and device to match a verified foreign mount. The root must
match the mount at `/`. A directory on the candidate device always
prevents exclusion because a retained ancestor can still reach the tree,
even through an alias or after a rename out of a bind subtree. Two matching
no-follow inode inventories share the scanner deadline, with at most
200000 entries and depth 128 per walk. A hit blocks. Uncertainty yields `unknown`.

Before final validation, a fully observed group in the scanner's mount
namespace can use two spare census passes if its thread membership changed.
The leader must remain identifiable. A previously observed worker missing
from the new census must also have an absent task stat. Both passes must
agree on membership and counts and inspect every live thread's cwd, root,
exe, maps and private FDs again. Prior identities and namespace/root views
must still match. The shared deadline and both final census checks remain
in force. A lost group, further churn, incomplete reads or changed views
still refuse clearance. Earlier hits and errors remain in the result.

For receipts from this revised source, `scanned` counts distinct admitted
non-exempt group leaders; `exited` counts distinct confirmed terminal task
identities (Tgid,TID,starttime,all four UIDs), with initially absent unbracketed
PID census slots accounted separately; `vanished` counts deduplicated actual
absence/closed-reference observations, including separately observed reopened
reference incarnations. A present confirmed Z contributes one exited and zero
vanished; leader/task-leader aliases and rediscovery do not recount it. These
counters are different units and must not be summed as population proof.
Historical receipts retain their original source-bound event meanings and
bytes. This correction grants no cleanup, package refresh, deployment or
live-process unreadability waiver.

**Darwin worktree process evidence (THR-346 S4 PR1).** The shared stdlib skill
leaf `darwin_process.py` owns the single S1 libproc binding and checked state;
`process_census` re-exports the identical classes/exceptions/state. Cleanup strict
reads do not change permissive sampling or lifecycle semantics. The shipping
scanner uses cwd/root/fd/text/thread/region observations with boot UUID and
PID/start/credential bookends, no Darwin name exemptions, and the existing
same-user worktree scope. Positive use dominates uncertainty. Denied identities,
short/capped/changing reads and missing path identity retain UNKNOWN. Public
region walks cannot establish negative backing-vnode completeness, so Darwin
negatives currently remain UNKNOWN, never idle clearance. Linux scanner and
receipt contracts stay unchanged; Darwin receipts require an explicit platform
and closed native coverage schema. The batch observer records real BSD mount
command evidence and boot identity without GNU findmnt or synthetic procfs keys.
All three BSD mount parsers refuse empty/malformed/incomplete tables.

`worktree_safety.py` keeps the caller's process group intact for external
cancellation. On command timeout or error, Linux uses subreaper adoption
to kill and reap descendants. On macOS, a pre-launch `ps` snapshot protects
existing group members. The helper snapshots the command tree before TERM,
tracks its PIDs across reparenting and includes new orphans in the owner's
dedicated session group. It rechecks group membership before signalling,
sends KILL to survivors, waits for the direct child and checks for live
descendants again. Only the adopter can reap an orphaned zombie. Cleanup
shares one half-second allowance. Preservation has 20 seconds per pass.
An absent owning branch alone requires four remote Git reads across the
owning and default branches plus repeated GitHub queries. Both passes
together can spend 40 of the 180 candidate seconds on preservation, each
inside its 45-second capture. The five-second snapshot and post-action
caps, shorter caller deadlines and exit-2 `safety_deadline` refusal still apply.
On Linux the direct command may succeed and close its pipes while an adopted
transport child is still exiting. The helper waits up to 0.5 seconds within
the remaining work deadline, without signalling. It requires zero exit status
for each adopted child and a final `waitpid` result of `ECHILD`. Abnormal
exit, remaining children or uncertain waits refuse. The owner still checks
the process group independently.

The shared recursive boundary caps serialized whole-worktree metadata at
4 MiB. A typical 34,000-entry frontend tree needs about 3.4 MiB, leaving
room for other receipts under the runner's independent 8 MiB native input
limit. Cache snapshots and command output stay at 1 MiB each. Both the new
and held snapshot must fit or the helper refuses with `snapshot_byte_cap`.
Each of the two walks still covers every entry up to the 200000-entry
limit, including dependency and build directories. Any mismatch refuses.

**Completed workspace-cleanup runner groups (THR-407).** The batch reaps its
runner before checking for residue. `killpg(..., 0)` alone also sees zombies;
the shared batch/observer probe uses a bounded `ps -A -o pgid=,stat=` table
(with `-L` on Linux to include live threads behind a zombie leader) to exclude
positively observed exited `Z`/`X` members. A vanished/reaped group is
also clear. Any live member or unavailable, timed-out, capped, malformed or
missing membership observation for a still-existing group retains the existing
stop path. After normal runner completion that path journals
`runner_group_residue:<termination-result>` and halts before the next row,
even with a valid exit-2 refusal. Candidate timeouts, signals and publication
failures keep their existing halt semantics; classifying exited members does
not turn a timeout or prior anomaly into success.

The read-only scanner, `observe --phase before` and `preserved`/`snapshot` preview
individual gates only; candidate-runner idle eligibility is not proven. Neither
the candidate runner nor observer `run` is a dry-run. Installed skill scripts
still require external PATH python3; frozen helpers use their existing dispatch.
Source-native evidence does not establish frozen-app acceptance. S4c scratch
routing uses this shared leaf with all-PID scope and EPERM retention, as described
above; cleanup authority and the separate nightly no-process policy are unchanged.
See the [current S4
spec](../../specs/2026-11-11-darwin-cleanup-process-use.md).

The child, root and nightly worktree checks retain a sequential step with
outstanding cancellation cleanup. A verified late drain removes only that
veto. Nightly cleanup must establish every other condition afresh.

**Forward-only root-terminal worktree reconciliation (THR-259 seq476 adopting474).** Each original newly committed structural root in `completed`, `failed`, `cancelled` or `superseded`, including NULL-parent workflow tasks, reconciles only its parent ancestry after existing history/teardown and outside owner locks. Recorded child `worktree-deferred:` evidence becomes advisory at this root pass without rewriting results/history. Child hooks retain their one-task/five-second deferral policy; manual/daily retain age/ordinal/peer/history/host-job/cache authority. The shared bundled safety owner proves fresh exact-HEAD preservation with live owning-branch precedence, recursive no-follow boundaries, unchanged same-user scanner and action-time registration/ownership/protected identities. Dirty/local-only/open/active/held/successor-used/unknown paths retain; terminality is not quiescence. Existing append-only audit start INTEGER id plus root id/created_at identify a pass; mutable timestamps, replay and missing finish never create a retry. One owner batch shares 10s work including 0.5s DB/50ms lock admissions,1s report,1s owned-group reap;16 events/256 nodes/depth64/page64/16 attempts/5s clipped candidates/200000 entries/1MiB capture/256KiB receipts. The 12s ordinary-I/O target cannot interrupt SQLite/fsync/kernel I/O. Incomplete membership/protection starts zero removal and names exact frontier/remainder; possible post-action or report anomaly halts. Success requires absence, unregistration, branch preservation and protected identities. No force, cache-only action, task-tmp action, new schedule/queue/retry, schema/auth/permission change, historical sweep or deployment follows. See [the full contract](../../agent-guides/orchestrator-contracts.md#forward-only-terminal-task-worktrees).

**Temporary-filesystem containment and inode advisory (THR-200/TASK-6501).** The workspace-cleanup advisory adds fail-open `statvfs` inode used/free/total/percent/threshold fields and a full-CI preflight. These observations are non-authoritative: they never grant cleanup authority, enumerate candidates, or cause the scheduler to inspect, move, quarantine, restore, unlink, or recursively delete `/tmp` content. Every runtime-launched task-agent and job subprocess now receives `TMPDIR`/`TMP`/`TEMP` rooted at the canonical mode-0700 `<workspace>/.happyranch/task-tmp/<task_id>`; runtime-owned, bounded, atomic v1 observations live separately at `.happyranch/task-scratch-manifests/<task_id>.json` and distinguish regenerable scratch roots from durable/recovery manifest evidence. New workflow tasks use ordinary `TASK-NNN` counters, already covered by scratch, reporting and numeric sweeper selection; existing ownership and lifecycle gates still decide eligibility. Scratch preparation and its manifest reader retain the existing uppercase task-ID grammar and `TASK-SEQ-` followed by 64 lowercase hex digits. Preparation, manifest validation, report-only discovery/identity and coverage also accept exactly the persisted engine-v2 form `TASK-SEQ-seq-(carrier|first-task|visit)-` followed by 64 lowercase hex digits, using one shared sequential alternative. Report discovery/identity and coverage also recognize the original engine's exact bare `TASK-SEQ-<64 lowercase hex>` advance form; each consumer retains its original uppercase grammar. No-follow, component, identity, observation-budget and cleanup safeguards remain unchanged. Cleanup deletion-selection filters are unchanged; accepting scratch/reporting does not establish cleanup eligibility for legacy sequential IDs. Containment-variable or sidecar changes between preparation and launch fail closed; unrelated inherited environment is preserved. A manifest alone never authorizes deletion. The independent nightly sweeper checks it alongside the [Phase1 ownership gates](../../specs/2026-10-15-nightly-disk-sweeper.md#phase1-task-temporary-roots), including the THR-407 open-root rule. Scratch preparation adds no post-session teardown or backlog cleanup. THR307 seq388/389 permits only attempt-local empty-root compensation before task session admission commits; see [native launch refusals](runtime-lifecycle.md#bounded-ordinary-native-launch-refusals-thr-315). This preserves sibling manifests/locks, native uncertainty and all sweeper ownership/classification rules. Executor language/package caches remain below `.happyranch/cache`, and small daemon callback payload contracts are unchanged.

Review/QA worktrees use the reviewing task's canonical
`repos/<repo>/.claude/worktrees/<own TASK-id>` slot with normal guard setup before
read-only detachment, under the existing nightly worktree gates. See the
[recipe](../../../runtime/skills/bundled/make-worktree/SKILL.md#temporary-review-qa-and-scratch-worktrees)
and [nightly contract](../../specs/2026-10-15-nightly-disk-sweeper.md#review-and-qa-worktrees-thr-389-choice-3b-mw-14).
Legacy `.happyranch/scratch/worktrees/<task>-<sha>` registrations remain outside
nightly candidates and are not moved or removed by this change.

**Cleanup activity performance (issue1019 / THR-295).** The supported schema
path adds three nonunique indexes after legacy columns exist: tasks(assigned_agent,
created_at DESC,id DESC), audit_log(task_id,agent) where
action='workspace_cleanup_triggered', and task_results(task_id,agent,id DESC).
`CREATE INDEX IF NOT EXISTS` retains existing names without validating definitions.
The reader SQL is unchanged. Breaker delivery listing and mint use sequential
`await asyncio.to_thread` calls with the original DB RLock. Synchronized close
serializes connection access; removal can cause a logged sweep error. Cancellation
can leave a worker running or a committed pending token for later recovery.
There is no added orgs_lock hold, worker drain or lifespan guarantee.

## Shared Artifacts lifecycle authority (source only)

The [Shared Artifacts scheduler](shared-artifacts.md#slice-b-daily-lifecycle-source-only)
is an org-owned daily lifecycle service, separate from this document's machine
disk sweeper and owning-agent workspace cleanup tasks. Neither existing cleanup
system gains eligibility over shared artifacts. B alone consumes A's metadata,
reference, notice and journal interfaces: preview by default; full seven-day
recovery before fenced unlink/tombstone; legacy null-expiry files excluded.
Its60-second budget,250-row keysets,04:00 org-local current window and mandatory
rollout/source-verification gates do not alter either existing scheduler.
It creates routine tagless system inbox notices without dispatching an agent
reply or creating a user Schedule. No live activation or deployment is included.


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

### Automatic retained-job settlement

After jobs-resume wiring and initial Pause discovery, startup schedules one
native recovery opportunity without delaying readiness, then repeats every 30
seconds after each completed pass. It shares the retained Stop proof selector,
root/DB writer, final proof comparison, running-only CAS and original-actor
terminal audit. Manual Stop behavior is unchanged. The sweep sends no signal.
For a same-boot process record it also refuses an occupied or unreadable recorded
leader PID, both at candidate acceptance and immediately before commit. An
earlier-boot record or eligible absent-record audit witness uses the unchanged
boot proof. Missing records without that witness, malformed records, live
processes/descendants, registration/attachment changes and unavailable history
remain untouched.

Each pass admits at most 8 running slots (4 per org), 4 persisted waiter slots,
2 orgs and 64 projected metadata rows, with rotating keyset cursors and a 3:1
waiter-priority/general job service pattern. The three priority slots inspect
at most four, three and three waiter/status pairs. A general fallback on an
empty waiter page replaces a pair. Per org this costs at most 21 rows plus
four selections, two waiter rows and four pending discovery rows. Pending
discovery takes at most two keys from a fixed upper rowid, rotating the first
lane and org. These keys only hint at work. Under the root gate and DB lock
the existing rejection writer must match the fenced step, original
submission, journal, audit and visit pins with registration excluded.
The native step must carry its cancellation stamp or a completed or
failed terminal with the original immutable proof and no cancellation
stamp. Either ordering permits rediscovery after business closure. A
refusal or lost response leaves each other pending job independently
eligible. Rejection cannot start a job or spend a Stop attempt.
One second stops admission of new
work. Discovery filters eligible task/job states in SQL before ordering and
limiting each page, so finished history consumes no returned-row slots. The
8 KiB job-list projection and in-Python state rechecks remain in place. A
candidate with a positive first proof completes full history validation
and the final proof/CAS decision even if history is slow. Unprovable rows cause
no full producer-history read. Busy root/DB admission defers; proof envelopes
retain their own limits. Native work is joined before database close. An exact-job registration
reservation fences the native writer; loop installation never waits on its
proof, history or SQLite work, and unrelated job registrations remain independent.

For a cancelled sequential step, both retained writers also check for
shutdown confirmation after the job commit, before releasing the DB lock.
Automatic recovery first releases its registration reservation. Any remaining
Pause journal entry for the step still prevents confirmation.

If a released runner's completion wake was lost, each admitted org can
also retire one such registration per pass under the same admission deadline.
When pending, this work alternates first opportunity with the existing
running and waiter lanes. The runner's own completion callback supplies
the exact registration and cancellation owner. This check never scans
or takes over live runners and issues no signals.

Persisted terminal-job waiters are reconsidered independently of notifications;
invalid/empty/non-list/non-string or oversized job lists and nonterminal jobs
are filtered quietly. Retries use the existing `enqueue_if_absent` boundary and
generation-aware ordinary resume predicate. Existing Pause/retry owners are not
adopted. Held roots wait for generation-checked Resume, terminal/cancelled owners
are never revived, and replay admits at most one session. Unknown producer and
complete Pause journal evidence remain unchanged by settlement.

Without a durable exit record the result is `failed/orphaned_process_dead` or
`failed/prior_boot_process_dead`, NULL exit/duration, never success. The actual
resumed prompt names the job/output paths and says the outcome is unknown and
to read on-disk results before rerunning. The optional guardian exit record is
follow-up work. This source change grants no live settlement, deploy or restart
authority.

### Sequential visit waiters

Current engine-2/@2 visits may submit and natively wait on their own jobs.
Independent retained-job waiter rediscovery classifies ownership before taking
its ordinary reservation: visits call sequential notify directly, which owns
exactly one TaskQueue reservation. A closed wait and all-terminal jobs are only
readiness evidence; native consume rechecks pins/eligibility and atomically
rotates both SIDs for the same visit. PR2013 job death proof/CAS and ordinary
waiters remain unchanged. Held/cancelled/terminal visit completions are quiet
no-op wakes. Running cancellation requires authentic original job/native drain.

Between continuation reservation and binding, the visit retains its
previous SID and charged wait. Both cancellation writers authenticate
the closed wait and result, reserved invocation, queue binding and control
before delivering Stop. They leave the original charge in place.
If that wait owes a host finish, the close receipt also pins the original
record, attempt, invocation, request and handle digest in `host_attempt`.
The same transaction writes the separate expectation, even when binding
publication was lost. Losing that expectation before observation cannot
turn the close into a host-free wait. Positive observation requires the
matching expectation and the original binding and clean finish. Historical
host-free closes retain their original bytes and proof requirements. Recovery at or after the deadline can clear custody
but cannot reverse a failed shutdown.
See [visit ownership](reusable-workflows.md#current-engine-2-visit-job-ownership).


### Workspace cleanup launch and census inputs (THR-407)

The bundled workspace-cleanup skill reads the current ordinary session's
launch evidence with `happyranch session-deadline TASK --org ORG --agent AGENT
--session-id SID [--json]`. The default output is the aware absolute deadline;
JSON additionally retains the task/session/attempt/PID, timeout, observation and
audit identity. The underlying `GET /tasks/{task_id}/session-deadline` is CLI-only;
the Mac remote-surface allow-list denies its prefixed and unprefixed forms.
The existing bearer boundary is unchanged. The reader requires
the current live org/task/owner/session binding, an in-progress matching task,
and the current executor PID. Missing, ended, recovery, mismatched, pre-producer,
malformed and expired evidence refuses; current settings never fill a gap.

Every ordinary task executor records `session_communicate_deadline` through the
existing audit ledger at its communicate boundary. `timeout_seconds` is exactly
the resolved timeout passed to communicate; the captured UTC instant precedes
persistence and the call, making `deadline_at` conservative. Each retry gets a
new attempt UUID and PID. Evidence-write failure is diagnostic and cannot grant
cleanup permission. Session launch/lifecycle and recovery-only Pause deadlines
are unchanged. This event is distinct from the earlier `session_start` because
admission, capacity waiting and launch work precede the enforced timeout clock.

Both initial collection and repeated peer joins use `happyranch tasks --org ORG
--agent AGENT --limit 1000 --all-pages --cleanup-census --json`. This read-only
projection selects only task_id, assigned_agent, status, completed_at and the
exact recognized cleanup_marker. The default full output remains unchanged.
The compact DB query bounds brief-prefix reads and avoids full notes/brief/tree
projections. Complete keyset paging, unique IDs, cursor advancement, owner and
shape checks are mandatory; missing/changed cursors, HTTP/DB errors, malformed
or capped output fail closed. The 1 MiB capture cap is unchanged.

Set CLEANUP_SESSION_DEADLINE from the successful matching deadline response.
The renderer reads it again, retains its native receipt and requires the same
instant before fitting the job in the remaining owner budget. These are input
repairs only: all eligibility, retention ages, process observation, preservation,
publication and deletion rules remain unchanged. Source delivery is not live
cleanup proof: merge and a separately Founder-approved restart precede the
scheduled run that demonstrates both launch/census gates are passed.

### Linux job scopes (THR-307 seq513)

Every new Linux job probes the existing systemd/cgroup backend. When whole-tree
cleanup is healthy, `systemd-run --user --scope` launches the job guardian and
script in a fresh `happyranch-job-<uuid>.scope` under `happyranch.slice`. It
preserves the original session/group leader and inherited fence description.
Only this job tree enters the scope: the daemon and its OrgFenceGuardians stay
in their existing cgroups. There are no unit files, host configuration changes,
root operations or job resource-limit changes.

The guardian authenticates its live unit generation and cgroup membership before
publishing the additive `scope` identity in `JOB-NNN.err.process.json` and
starting the script. At normal completion it durably publishes the script exit
code in `.result.json`, then kills the whole scope, including itself and escaped
setsid/daemonize descendants. The runner uses that script result, preserving
nonzero/signal exits. Bounded jobs keep their original independent deadline and
five-second group TERM grace, ending with whole-scope KILL. Unbounded/persistent
jobs gain no deadline. Stop, task end, output caps and daemon shutdown keep
their existing first-cause/group-signal/grace rules; after leader reap the runner
stops and empties the scope before joining inherited output pipes.

Closure is separate from process/script success. `confirm_job_processes_empty`
requires fresh generation-bound terminal-unit AND hierarchical cgroup-empty
proof, using the existing backend's bounded no-follow observation. A positively
absent collected unit/cgroup is empty; read errors, partial observations and
changed identities are not. Only then is `registration.org_fence_fd` closed,
before the existing terminal CAS/Pause writer. Failed output tails and historical
unknowns keep their existing conservative treatment. Scope status or script exit
alone never authorizes fence release.

If the Linux backend probe is unhealthy or cannot guarantee tree cleanup, the
job still launches with today's pgid/sid behavior (OPTION A). Saved stderr and
the daemon log explicitly report the fallback; `.containment.json` records the
selected mode. macOS and other platforms do not change. After an attempted
scope launch, missing/ambiguous launch evidence remains spawn-failed/unknown;
there is no speculative second launch.

A scope belongs to the systemd user manager, **not the daemon's child cgroup**.
It therefore survives an abrupt daemon restart while the user manager remains
available. The job guardian also survives, retains its original budget, and
cleans the scope at job end. Graceful shutdown retains its existing job grace
and terminal handling. Restart does not relaunch the job or signal its scope:
retained-job death proof additionally requires the recorded scope proven empty.
If the guardian itself is lost and descendants remain, recovery keeps the job
unknown; it does not guess cleanup or release historical Pause/fence custody.
Prior-boot scope identity requires fresh native absence on the current host.
