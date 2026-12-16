# Current THR307 nightly disk sweeper contract

## Output leftovers (THR-307 seq461, item 1)

After scratch and worktree processing in **every admitted org**, the `output`
phase discovers literal `<workspace>/output/TASK-<digits>/` descendants. The
existing ownership/root/unfinished-job evaluator is reused, with an additional
timezone-aware `completed_at` floor: both task and structural root ended at
least 14 days ago. Missing end times retain. Existing native writer/hold,
one-hour payload age, fresh ownership and no-follow filesystem gates remain.
No live deletion or operator manual-backlog invocation is authorized by delivery.

Only directories named `node_modules`, `.venv`, `venv`, `go-mod`, `__pycache__`,
`.pytest_cache`, `pytest-of-*`, `build`, `*-verification-tmp*`, and regular files
`*.qcow2` qualify. The list is founder-reserved. Whole task output folders never
qualify. Nothing is compressed. Matched symlinks are retained as `output_symlink`
and are never traversed. Every traversed component and snapshot stays on the
output root's device and outside mountpoints, including same-device bind mounts.
The workspace/output/task components must also share that device. A reserved-name
symlink inside a matched tree retains its containing match rather than deleting
that link as part of wholesale pruning.

Before mutation intent or any content removal, output admission checks the
literal parent's write and search permissions for the sweeper's effective IDs
through its open directory descriptor. A denied parent retains the whole match
as `output_parent_not_writable`, with contents and permissions untouched. This
is an inspected, located preservation keep and adds no incompleteness reason,
including for an already-empty leftover. Fresh pre-mutation admission repeats
the check; permissions can still change after observation under the existing
same-UID race limitation. Other phases' admission/removal paths are unchanged.

A mixed `build`, `pytest-of-*` or `*-verification-tmp*` container is retained as
`output_keep_class` if it contains reports, diffs/patches, receipts/manifests,
JSON/JSONL, logs, Markdown/text, database files, gzip, images or PDFs outside
nested pure caches (the six literal cache names above). Only nested pure-cache
directories can then be removed; other matched names inside that container stay.
Protection takes precedence over that mixed-container rule. DB/SQLite copies,
WAL/SHM and provenance-named entries retain the whole match as
`output_protected_evidence`, including the matched root file or directory itself,
every enclosing component below the task output folder, and descendants inside
pure caches. No nested caches are pruned around protected evidence. DB protection
is case-insensitive and name-based: `.db`, `.sqlite` or `.sqlite3`, optionally
followed by `-wal` or `-shm`, then zero or more dot-separated components from
`bak`, `gz`, `bz2`, `xz`, `zst`, `zip` or any component beginning `tar` (no dot
within a component). This includes `.sqlite.gz`, `.db.bak.gz` and `.db.tar.xz`;
no decompression or content inspection is required. A name containing
`provenance` is protected regardless of suffix. This conservative interpretation
never treats an evidence copy as disposable.

Each confirmed removal appends date, attributable allocated bytes and the quoted
relative path to owner-writable `PRUNED.txt` in that task output folder. Earlier
lines are preserved. Publication failure leaves a partial/unknown effect rather
than a successful removal claim. Dry-run creates neither receipts nor archives
and makes no candidate mutation. Phase byte totals and per-phase retained reasons
travel in the existing night JSON and org audit shape.

The 03:00 schedule, 1800-second global deadline and `thr307-review3-coverage`
definition are unchanged. Late discovery is part of inventory: unfinished
discovery is unknown; each discovered but unreached new candidate contributes
one to `known_unreached_count` and prevents a complete night. Unknown total
coverage still reports `unreached:null`. Inspected located keeps can complete
coverage under the existing classification table; no new-phase exemption exists.
The cost of these phases cannot leave an old-phase candidate in a later org
unreached, because the worker completes the old phases across orgs first.

Disposable driver C75–C77 exercise reserved names, mixed evidence, protected
root files/containers, enclosing protected names, compressed/backup DB suffixes
inside pure caches, no pruning around protection, append-only receipts, task/root
ages, active jobs, preview, links, injected device boundaries and interrupted
late discovery. Use the existing command with task-owned TMPDIR:
`.venv/bin/python -B scripts/verify_disk_sweeper.py --cases 75 76 77`.

## Old dirty worktrees (THR-307 seq461, item 2)

The late `dirty_worktree` phase considers only registered task worktrees retained
as `dirty_or_untracked` by the existing phase, after old-phase processing in all
orgs and output processing for this org. All existing task/root terminal,
unfinished-job, native-writer/hold, guard, branch/HEAD reachability, reciprocal
registration, no-follow/mount and nested/descendant protections remain. No new
lineage evaluator is introduced. Dirty unknown-owner trees never qualify.

The exact 60-day definition is `max(st_mtime)` over **every entry, including
directories and symlinks, in the payload snapshot and its own Git admin-entry
snapshot**. This excludes shared common Git metadata and atime. The existing
one-hour mtime/ctime safety floor also applies before saving/restoring. A recent
payload root is a cheap negative exclusion and keeps its original dirty reason;
it never proves eligibility. Old roots require both full snapshots. Recent
descendants/admin metadata retain as `dirty_under_60_days`. The phase reports
`recent_root_exclusions` separately.

Saving uses a private copy of the actual index: `git diff HEAD` can refresh the
real index even with optional locks disabled. It writes a working-tree binary
patch against HEAD, a separate staged binary patch against HEAD (preserving a
staged version overwritten in the working tree), a tar of exactly
`git ls-files --others --exclude-standard -z`, and a small JSON receipt with
HEAD/branch and file byte counts/digests. Patches and tar are gzip files under
`<workspace>/output/<TASK-ID>/dirty-<ns>-*`; creation is exclusive, owner-writable,
and creates literal output/task directories when absent. The **combined stored
cap is 50,000,000 bytes**, including the receipt. Empty changes still have
nonempty gzip files and an empty tar; this handles untracked-only work correctly.
Submodules, nested repos (including bare HEAD/objects/admin-marker layouts), nonordinary index flags (including assume-unchanged,
skip-worktree and conflicts), and multiply linked modified tracked files retain
conservatively. Ignored files are excluded from the save and remain disposable.

Verification reads every saved file back, checks nonzero length and SHA-256,
fully decodes gzip including CRC, compares each patch's `git apply --numstat -z`
file list with the corresponding no-renames modified set, and runs
`git apply --check --cached` against HEAD in an independent scratch index.
Tar members must equal the untracked list exactly, with regular-file digests
and symlink targets independently checked. The receipt is also read back.
No extraction or symlink target traversal occurs. Private temporary staging is
removed only within this invocation's exclusive directory; interrupted staging
is left unknown, never used as evidence of a valid save.

Before saving, a root `.worktree-guard.json` tracked in HEAD must be a
regular blob matching the on-disk proof's bytes and executable bit. A conflict
such as a committed placeholder retains the item as `dirty_archive_guard_conflict`
without modifying the index or worktree. Before the first destructive action,
all admission and original snapshot checks repeat and the published archives
are freshly rehashed. Then the worker uses the applicable commands below.

```
git restore --source=HEAD --staged --worktree -- <other-literal-verified-modified-paths>
git restore --source=HEAD --staged -- ':(literal).worktree-guard.json'
git clean -fd [-e /.worktree-guard.json]
git [-c core.excludesFile=<temporary-file>] worktree remove <exact-registered-path>
```

Restore never writes the root guard on disk. Only a guard in the verified
patch set gets the index-only restore. A staged addition then becomes
untracked, while restoring a staged deletion makes the matching proof tracked
again. The pre-clean check accounts for this transition in the exact saved
untracked list. The archive itself stays unchanged.

When both restores are needed, admission pins the index across the verified
save and the read of the guard entry. After the other paths are restored, the
worker repeats the ownership, registration, HEAD, archive, guard signature,
payload and untracked checks. All other tracked paths must match HEAD in both
the index and the worktree. The guard entry must still match the saved state
(including absence, mode, object ID, stage and flags) before accepting the
first index write and again immediately before the index-only restore. Drift
stops the operation with the source restore already applied. The worker keeps
the new entry, reports `partial_or_unknown` and skips clean and removal.

Both bracketed options apply only when the saved root guard is untracked
and visible to Git after restore. Even a guard-only worktree follows the same
dirty classification and age rules. Clean preserves the proof. Every admission
after restore rechecks ownership and the original guard signature. Both final
gates require exactly that one entry in status and the untracked list for a
visible untracked guard, or empty results for a tracked or ignored guard.
Only the removal command uses a temporary exclude containing the single
root-anchored rule
`/.worktree-guard.json`. Repository ignore files remain untouched. A higher
priority negation or other dirt visible to Git still blocks non-force removal.

Restore receives only the union of tracked paths covered by the verified working
and staged patches, each as a literal Git pathspec; it is skipped when that set
is empty. An unchanged tracked file with stale index stat-cache metadata is not
rewritten. Its original snapshot guard still rejects any later unsaved change.
The clean-content check runs before rebaselining the own index write, so its
stat-cache refresh is included; subsequent index changes still refuse cleanup.

There is no `-x`, force, branch deletion or dirty-path permission retry. Between
these commands it refreshes ownership, registration, archive hashes, clean
tracked/index state, the precise untracked population and two payload snapshots.
Only the verified own index write is rebaselined; pointers, HEAD/branch and other
metadata cannot heal or change. Surviving files outside the saved modified and
untracked sets must match the original snapshot; only affected ancestor directory
timestamps may differ. Newly changed untracked contents are retained without
cleaning. These narrowly proved own restore effects do not reset the original
60-day age proof or exempt unrelated recent writes.

Save/readback/cap failures before restore are final located dirty keeps with a
named `dirty_archive_*` reason (including `dirty_archive_over_cap`). Shared/org
uncertainty and timeouts retain their existing scope and completeness veto.
After restore starts, failure/interruption is `partial_or_unknown`, with the
verified save retained and no removal credit or successful recovery claim.
Post-removal registration absence and branch preservation are verified as in the
existing path. Removed-byte credit measures original exclusively attributable
allocated payload, never physical freed space and never net of archive storage.
Per-phase archive metadata, removed bytes and keep reasons flow through the
existing JSON/org audit shape. Source revision covers both new helper modules.

Preview creates no saves, staging, receipts or source changes. Its `eligible`
state is only preview eligibility: `archive_preview` explicitly says save/cap/
readback were not attempted and gives no removal authority. Live deletion still
requires every verification above. The 1800-second deadline, stop admission,
03:00 schedule and `thr307-review3-coverage` definition remain unchanged. Every
unreached new candidate, unfinished inventory or partial effect prevents a
complete scheduled night under that existing definition.

Disposable C78–C83 cover staged/working/binary/untracked-only saves, unignored
root guards alone and alongside tracked edits and a nested namesake, staged
guard additions, a cached guard edit between restores, matching and conflicting
guards in HEAD, old/future
mtime-only changes on an unchanged tracked file, ignored-file
disposal, readback/cap keeps, 59-day and admin-age exclusions, preview, nested
repos/submodules, fresh archive/job refusals, global phase order, persisted phase
attribution and an unsaved post-restore write. Use the existing driver:
`.venv/bin/python -B scripts/verify_disk_sweeper.py --cases 75 76 77 78 79 80 81 82 83`.

Initial catch-up timing is an operational release concern. Task-owned disposable
measurement confirmed twelve payload snapshots per archived worktree; live
read-only samples and the Dec 7 1012-second complete night indicate that up to
294 archives plus output catch-up do **not** fit the regular 30-minute window.
The task's timing evidence gives the sample sizes, estimate and limitations.
Do not activate on the assumption of a complete catch-up night. The existing
operator-only `happyranch disk-sweep manual-backlog` is the authorized separate
backlog entry after release and outside its exclusion window. Agents never run
it or change the schedule/budget/completeness definition to hide unreached work.

## Temporary storage guidance and read-only visibility (THR-307 seq430)

The permanent fix corrects literal payload guidance, not task launchers:
`prepare_task_scratch` and `apply_task_scratch_environment` already give every
built-in/custom task executor and task-owned job the workspace task-tmp root.
Shell payload paths use `"${TMPDIR:-/tmp}/payload.json"`, with expansion before
file-tool writes. Thread invocations without task binding explicitly retain the
default environment: no per-invocation directory or cleanup is introduced.
Browser profiles and database data belong under `$TMPDIR`. Check the full Unix
socket path including its filename against the approximately 107-byte limit;
above about 100 bytes use a short private socket-only directory, for example
`/tmp/hr-<task>-s`, only if the task permits it, with exclusive mode-0700 creation
and refusal of existing entries/symlinks. Data stays in task scratch. No shared
system-temp cleanup is authorized.

After candidate work, `sweep` adds advisory `system_tmp` to the nightly JSON.
The root defaults to `/tmp` and is injectable for disposable acceptance fixtures.
The scan uses fd-relative read-only operations, never follows symlinks (including
root ancestors), never opens file/socket/FIFO contents and never changes entries,
permissions or mtimes. A symlink root is unavailable, including a platform's
`/tmp` alias; there is no automatic alias traversal. Directory reads can update
access times through the OS; this is not an atime-preservation guarantee.
Names containing a delimited numeric `TASK-<digits>` (case-insensitive) or an
exact persisted sequential task ID (the shared `SEQUENTIAL_TASK_ID_PATTERN`)
are counted; ids are attribution hints, not authoritative ownership joins. Multiple
ids are listed with `task_id=null`. Nonmatching caches remain outside this report.

Work admits at most 0.2 seconds within the unchanged sweep deadline, 16384 root
entries, 8192 size entries globally, 2048 entries per tree and depth 32. The top
10 are sorted by observed allocated bytes (inode blocks, including directories
and symlinks themselves); hard links may be counted per entry. Counts are
lower bounds unless `count_complete`; sizes are lower bounds unless
`size_complete`. Top results are only among successfully sized observed entries,
not a claim of global largest entries when truncated. Errors, cross-device
directories and limits are report-only, with explicit reasons/status and
`sized_count`. Exhausted sweep time skips observation; this never marks an
otherwise complete sweep incomplete. A single admitted kernel call can still
block until the unchanged outer worker deadline/termination, as with existing
filesystem reads. Interrupted/early reports may say `not_observed`.

No eligibility, active-task/root/job retention, one-hour floor, budget, schedule,
legacy cleanup setting or deletion boundary changes. Tools that hard-code
`/tmp` still slip through; this section supplies visibility only.

Authority: Founder THR307 seq51 approves seq48, engineering seq49 and consultant
seq50; original delivery root TASK-11518. Founder seq85/88 authorizes the
three bounded corrections under continuation root TASK-11742; TASK-11518 remains
cancelled. Founder seq117 removes OS-process eligibility under the SAME
continuation root TASK-11742, superseding seq85/88 four-name and PR1110 zombie
handling for this independent sweeper only. Founder seq134/136 directs scheduled
deletion for every admitted org without per-org configuration or another
activation decision after delivery. Failed TASK12280 remains historical;
ROOT TASK12353 owns this same-PR recovery and normal rollout. Engineering
seq141/151 committed the daemon-wide stop described below within Founder134; original TASK11742/JOB4898 recovery12279 and orphan-process root11948/
PR1128 keep their separate scope and evidence. This mechanism replaces the unimplemented
capacity/rotation proposal, not any legacy cleanup implementation or its rules.
The operator disk/output reports are inputs, not independent feature evidence.
Retry counts in those reports are not distinct removed-root counts. No operator
reclamation is attributed to this feature.

## Review and QA worktrees (THR-389 choice 3b; MW-14)

Review, QA and diagnostic checkouts use the existing worktree candidate location
`<workspace>/repos/<repo>/.claude/worktrees/<own TASK-id>` and the reviewing
task's own identity, not the task that authored the reviewed commit. Git's admin
entry must also be exactly `<repo>/.git/worktrees/<own TASK-id>`. There is one
canonical slot per task and clone; an existing maker worktree, branch or admin
entry is preserved and reported as a conflict, never renamed or replaced to
make room for another checkout.

The bundled make-worktree recipe first creates `task/<own TASK-id>` at the
immutable review SHA and runs normal guard setup while that branch is attached.
Only then may the read-only review checkout detach at the same SHA, retaining
the original guard and using guard verification without another setup. Direct
detached creation followed by setup fails the guard's branch check. This
exception does not authorize edits or commits from a detached review checkout.

No sweeper eligibility or authority changes. Discovery already enumerates
canonical TASK worktrees; `_worktree_guard` joins the guard to the path/task and
primary clone, and `Evidence._ownership` requires the task's assigned workspace
and recorded session workspace. The task and its structural root must have
ended with no active job in that root. Detached rows are accepted, but clean
status, HEAD reachability from a kept branch/remote, recursive one-hour age,
fresh registration, containment, native-writer/hold and all other existing
gates still apply. Naming or a detached HEAD alone grants no removal authority.
Maker cleanup retains its separate preservation gates and non-force exact-path
removal; neither cleanup path grants prune authority.

Legacy worktrees under `<workspace>/.happyranch/scratch/worktrees/<task>-<sha>`
are outside candidate discovery and remain untouched by this change. A valid,
stable legacy registration present throughout discovery does not by itself hold
the clone. A new non-TASK admin name appearing between discovery censuses fails
the additions proof; appearing after discovery it raises
`unknown_registration_arrival` in the shallow shared observation and holds the
clone. Unsafe or uncertain legacy metadata can also hold discovery. The sweeper
never migrates, repairs, prunes or removes these legacy registrations. Any later
exact-path removal needs the owner's existing cleanup authority and fresh
preservation checks; this change commissions no legacy cleanup.

## Schedule, configuration and lifecycle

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

`runtime/daemon/disk_sweeper.py` registers through `app._lifespan`. Once at the
next future **03:00 daemon-machine local time**, orgs run sequentially in lexical
root order. The OS resolves the occurrence's local UTC offset; org `timezone`
does not change this schedule. Effective zone name/offset and scheduled date are
recorded. Startup never catches up a missed occurrence. `last-scheduled.json` is
reserved before launch; restart or interruption does not retry that date. Corrupt
metadata refuses execution. This file contains no candidate cursor or rotation.

One scheduled **1800-second monotonic deadline for the entire batch** includes source
identification, org/candidate discovery, all scans, Git and both deletion phases.
It is never reset per org, candidate or retry. Existing candidates are phase1 then phase2,
oldest root mtime first within each phase, with literal absolute path as stable
tie-break. This ordering is not an age admission test. There is no count cap or
saved position. Discovery itself can exhaust the budget; unfinished discovery,
unreached scope and interrupted mutation remain unknown/incomplete. Refusal cost
is not promised. Many refusals before an eligible root are a finite disposable
acceptance case, not a general fairness guarantee.

Discovery retains the known candidate set when an independent workspace,
task-temp subtree, repository or registered path cannot be read. Each failed
scope is preserved and named literally in `discovery_scopes` (also under
`unknown_scope`), with its actual reason and `candidate_count: null`. It does
not become an empty inventory. Only an immediate repository with a no-follow
primary `.git` directory is queried; arbitrary children such as `repos/output`
and `repos/.happyranch` may be listed as ordinary non-clone exclusions only after
positive classification (below), without walking their contents.
Workspace/repository/metadata aliases are not followed. At discovery, before
trusting Git's list, a complete no-follow linked-admin census reconciles each registration
and its reciprocal worktree pointer; Git exit0 can silently omit unreadable or
missing records. Founder THR307seq235 approving234 isolates ordinary local file
errors only after complete literal entry/name observation, fresh common/admin/entry
identities, canonical unique reciprocal pointers and literal task-root reconciliation
prove attribution and containment. An unreadable ordinary index, missing HEAD or
changed/disappeared auxiliary file retains that proven registration with the exact
metadata path and native cause; independently validated same-repository peers can
progress. Under Founder THR307seq285–290, a safe literal admin entry with final
`gitdir` ENOENT may instead remain an unmapped residue after exhaustive census,
stable identities and conventional-root reconciliation. An empty entry qualifies;
a nonempty entry requires valid commondir and strict checks of every remaining
object. A literal unregistered conventional TASK directory without a `.git`
pointer instead retains only that path with
`unknown_unregistered_task_worktree:<exact path>`, latched for the attempt.
Additive TASK roots and new canonical reciprocal TASK-folder/admin-entry pairs
across either census comparison or Git listing retain only the arriving task with
that same reason; a new pair's admin name must also be a TASK name. Existing
identities and pointers remain exact during discovery. Missing/changed existing entries or mappings,
non-TASK additions, ancestor loss, non-ENOENT, unsafe aliases/hardlinks/special
objects, conflicting backlinks and unknown descendant locations still refuse
the shared scope. These local paths protect containing trees at every final
remove/repair/retry boundary and make discovery partial. Coverage below distinguishes
located keeps and proven arrivals from unknown discovery. No prune runs.
The unmapped admin residue
scope is its literal admin path with candidate_count=0 and the exact native
`unknown_git_metadata:<gitdir>: <ENOENT>` cause. No W, candidate, HEAD, branch,
linked row or allocation is inferred; zero counts known candidates only, leaving
location/allocation unknown. Discovery remains partial and outcome incomplete.
Residue and local errors latch for the attempt; healing never grants clearance.
No residue repair, metadata cleanup or repository-wide prune is allowed. At discovery,
Git rows must still equal the primary plus independently proven linked paths, except
captured-list omissions of newly arriving validated TASK pairs, which remain
locally retained. Only actual unmapped admin residue omissions are otherwise
explained. Other discrepancies refuse shared scope.
Missing optional
`task-tmp`/`repos` directories
are absent; inaccessible or invalid ones are unknown.

Independent known scopes continue within the SAME deadline. Completed traversal
with any uncertain scope is `discovery: partial`; unknown discovery keeps org
and batch outcomes incomplete. Located keeps and proven listed arrivals can satisfy coverage. Known candidates retain phase/oldest/path ordering and pass all
current action-time gates. Partial discovery never permits Git prune. On
expiry/shutdown, discovery stops globally: captured candidates remain explicitly
unreached, discovery is unknown, and `unfinished_discovery_root` names the extent
whose remaining inventory is unknown. `known_candidate_count` and
`known_unreached_count` describe only captured candidates; `unreached` remains
null unless discovery is complete. Other candidate/retention/allocation counts
likewise describe the known set, never an uncertain total. Discovery checkpoints
retain captured candidates and failed scopes without a cursor or budget reset.
The supervisor retains `partial_mutation: unknown` for an interrupted worker
(deadline, shutdown, or a nonzero exit other than the orderly incomplete exit 3);
this field is not evidence of deletion.
The worker exits 0 for a complete sweep and 3 (`WORKER_INCOMPLETE_EXIT`) after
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

Scheduled deletion is enabled for **every normally admitted org**. Missing config
files, absent blocks, old off/dry_run/on and newly discovered/admitted orgs all
use the same policy. The obsolete `disk_sweep` key is ignored in every YAML
shape/value; it cannot strand startup or veto fresh admission, contained repair,
the single Git retry. No replacement opt-in, config rewrite or migration
is required. Unrelated configuration validation still refuses invalid settings.
Org discovery/admission, native writer/team-move gates and complete fresh
task/job/Git/age/containment checks remain controlling; refused/broken/unloaded/
deferred orgs never become successful admitted orgs through mode selection.

Explicit manual `--dry-run` inventories even an org with obsolete off config and
performs no chmod, unlink/rmdir, Git remove or prune. Summaries/audits are permitted
reporting writes. `mode` reports actual on/dry_run execution; retired
`configured_mode` is absent. The config digest remains observational.

Blocking work belongs to a separate, owned process group. Git inherits the group
and has a maximum15s lifetime clipped to remaining budget. The parent kills the
whole group at deadline/shutdown and waits for its worker, including when the
leader exited before a child. App shutdown awaits this stop before closing org
DBs. It does not cancel a `to_thread` deletion and leave its worker running.
Summary/source identification and audit work may use threads; they never delete
candidates. A process stuck in uninterruptible kernel I/O may delay termination
or reaping: this is not a real-time kernel guarantee. Interruption records unknown
partial mutation rather than success; the prior checkpoint identifies in-flight
scope. No admission after deadline or extra deletion grace is granted.

## Common eligibility and observation scope

Every admission, including permission repair and the one Git retry, requires:

* Existing authoritative task record assigned to the actual workspace owner;
  a complete acyclic `parent_task_id` walk to a real NULL-parent structural root;
  the owner and normally the root exactly completed/failed/cancelled/superseded.
  Only [Phase1 task directories](#phase1-task-temporary-roots) may have a known
  open root under Founder THR-407 seq68 item 2. Missing, conflicting or unknown
  ownership still retains. An active or escalated owner always retains. Revisit names are not
  parentage. Recorded `session_start.workspace` must consistently match the
  literal workspace. A task-like directory name alone proves no ownership.
* Complete native jobs-table inspection. Except for the open-root rule below,
  no pending/queued/running job may belong to the structural root's task scope.
  Recognized finished jobs exactly
  completed/failed/rejected are skipped BEFORE owner-lineage lookup, including
  orphaned historical owners. Unknown status retains; every active job must have
  complete structural lineage. For an open root, check owner jobs and path
  references across the org instead of vetoing every same-root job. Missing evidence is not an
  empty job set. Applies to both phases and refreshed Git repair/retry gates;
  stored rows are never repaired or archived.
* General OS-process usage is **not checked** under Founder seq117. Seq445 adds
  only the root-socket pathname veto described below. There is no process
  census, namespace/cwd/root/exe/fd/environment eligibility scan, exemption,
  authentication or absence claim, including on fresh repair/retry admission.
  Top-level JSON and org/audit `process_scope` state the general policy and
  narrow root-socket exception. The existing
  org `process_exemptions` field remains empty and unused for compatibility;
  no synthetic exemptions are emitted. This supersedes the former four-name
  and zombie rules, not another cleanup owner's process gates. Filesystem
  platform-specific mount containment below remains required.
* A complete no-follow descendant scan: directories and currently unshared
  files must be at least3600s old by BOTH mtime and ctime; outside-shared payload
  files use mtime only, as defined below. Atime is excluded because observations
  may update it. Root mtime alone never admits. Unreadable directories,
  devices/unknown special types, identity drift and filesystem/mount boundaries
  retain. Sockets/FIFOs are disposable only in Phase1 scratch (seq194);
  worktrees and Git metadata keep strict special-object retention. Exact own
  chmod mode/ctime changes may be recognized on Git retry, with all other gates
  refreshed; unknown changes never receive that exception.

### Delivered cost changes (THR307 seq337 step 3, PR #1473)

Every existing `Evidence.ownership` call opens its own `mode=ro` connection and
read transaction, checks the actual native writer/optional hold, and then reads
current ownership. Candidate and unfinished-job ancestry use `tasks.id` primary-key
lookups. The row cache exists only within that transaction. SQLite's duplicate
NULL primary-key case keeps the old org-wide conflicting-lineage refusal.
The existing `jobs_status_idx` supports exhaustive distinct-status enumeration
and indexed reads of every unfinished or unknown/NULL-status row. Rows retain
original rowid encounter order, including active-before-unknown refusal priority.
Finished completed/failed/rejected rows never need their historical owner resolved.
The existing audit task-id index supports the unchanged complete workspace check.
Discovery's once-per-clone topology census is also retained privately for KEEP
answers. In existing candidate order after ownership refusals, worktree guard,
known mapping/lock/branch and dirty-status failures are final for the night,
including after healing. Own directory identities and reciprocal pointer
signatures are revalidated no-follow before status; changed/unsafe locations
hold the clone. Positive
mapping/clean-status observations are discarded; every deletion still performs
all existing fresh admissions. Inventory cannot supply successful delete authority.
Step 3 originally retained destructive census frequency; seq361 narrows it below.

### One-time manual backlog entry (THR307 seq361 item 1)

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

The existing disposable verifier cases C55–C61 cover window intersection, stop
controls and publication refusal, mutual exclusion, deletion/keep parity and native
deferral, actual worker budget propagation, prior-night/marker non-counting, and
founder route/CLI transport. Run them with task-owned `TMPDIR` using
`.venv/bin/python scripts/verify_disk_sweeper.py --cases 55 56 57 58 59 60 61`.
Full adjacent verification and lint/static checks use durable jobs.

### Candidate-scoped delete-time checks (THR307 seq361 item 2)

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

After discovery, one consistent org inventory reads tasks and unfinished/unknown
job states once, with the same workspace/lineage evaluator and refusal priority.
Only its failed answers survive: they are final KEEP decisions even if the
underlying condition later heals. Successful answers are discarded. Every
existing admission still opens its own fresh connection and transaction; neither
task/job inventory nor its earlier native-writer observation authorizes removal,
repair or retry. Inventory failure retains uncertainty rather than implying an
empty census. Every destructive boundary keeps a fresh own-registration proof
under seq361; full discovery remains unchanged. Final dirty/guard/mapping keeps do not repeat those admissions.
No schema, new index or migration is introduced. Unknown status/active-job lineage
still holds the org; candidate-own ancestry uncertainty still holds the item.

Task/job refusal inventory removes repeated ownership work for final keeps.
After ownership and already-known local/shared refusals, a cheap no-follow
root-directory stat rejects a recent mtime or ctime before guard, dirty status
or full admission. Its failed age observation is final even if the timestamp
heals. An old root never admits deletion: every current recursive age/tree check
still runs. Earlier recent retention can change the first reason where dirt or a
bad guard has not yet been inspected. A located recent keep satisfies the same
coverage definition; already observed uncertainty remains latched.
Fresh delete admissions, own-registration/tree checks, retry, classification,
completion, policy and keys remain. Seq361 changes only the registration proof
scope described above; Step 3 originally retained full destructive censuses. Two-pass ordering is absent: real-night step 1
data is not yet available. Native mount and Darwin behavior remain unverified.
Delivery does not establish real-night speed or an under-ten-minute result.

Worker publication batches up to 32 nonmutating checkpoint requests. The initial
report, first initialized org state, outer run boundaries, every org exit/error/expiry
and every mutation-in-flight
intent flush immediately through the unchanged atomic writer (exclusive pending
inode, literal no-follow parents, descriptor-relative replacement). A removal
intent is persisted before its final fresh admission, so a failed publication
prevents deletion. Suppressed progress writes confer no admission authority;
all ownership, topology, tree, remove/repair/retry and post-effect checks remain.
An interrupted batch may leave older keep/removal progress in an incomplete
report; an unconfirmed intent remains unknown, never a confirmed effect. Only
the existing parent's actual stop/reap proof and safe final publication can make
night.complete true. Reports, org audits and their keys remain compatible.

Admission takes two complete no-follow snapshots with intervening ownership/Git
refresh and final root/Git validation. On-mode mutation repeats the entire
admission, then compares the two admitted trees again. Both comparisons use
exact cardinality and path lookup, independent of insertion order. Strict callers
retain the eight-field signature (device, inode, type, mode, size, mtime_ns,
ctime_ns, nlink). Candidate payload comparisons additionally require exact uid/gid
and apply the witnessed shared-leaf relation below.
They check the SAME original deadline at entry, before every comparison entry
and at exit, accumulating mismatch without skipping later required work. Missing
partners mark mismatch; full left membership plus equal cardinality excludes
right-only entries. Expiry propagates as incomplete, including after an earlier
mismatch. Unexpired drift retains with `tree_changed_during_admission` or
`tree_changed_before_mutation` at the respective caller.

Payload comparison builds occurrence counters for both snapshots in O(entries)
work and O(distinct inodes) extra storage, under the original deadline. There is
no outside-path search, content read or additional filesystem/Git pass. Complete
snapshots and run-wide measurement/credit sets retain their existing costs. An
in-progress signature pair, syscall and other observation work is not
independently preemptible. Cooperative checks supplement the existing
parent supervision; they certify neither a hard OS-I/O deadline nor speedup,
backlog clearance or physical freed bytes. `mutation_in_flight` is checkpointed
before the final admission and may precede every unlink. A partial removal may
change a surviving root's mtime and subsequent discovery position; ordering
continues to use current root mtime.

Paths open from `/` one component at a time with O_NOFOLLOW. Tree syscalls use
verified directory fds and recorded inode/device identities. Linux retains its
`/proc/self/mountinfo` reader unchanged. Darwin uses native getmntinfo/statfs
against the public XNU xnu-11417.101.15 LP64 statfs ABI (2168 bytes, all field
offsets checked, arm64 or x86_64 INODE64 symbols). A bounded complete native table
and independent root statfs agreement are required; malformed/unavailable evidence
retains with `unknown_mount_evidence`. Other platforms retain. Mount evidence
rejects same-device mounted paths as well as device changes. Internal symlinks
are unlinked
only, never traversed or chmodded; root/ancestor symlinks refuse. Permission repair
adds owner-write on admitted directories through verified fds, never `chmod -R`.
Tree mutations recheck identities and deadline before each syscall. POSIX unlink
is still pathname-based; a hostile same-UID replacement in the final check/syscall
window is not fenced. Outside hardlinks on payload files alone no longer retain
an otherwise eligible scratch/worktree candidate (THR307 seq448; TASK-20445
step3). For each complete fresh snapshot, count the candidate names of each
(device,inode,type). A non-directory payload is outside-shared when nlink exceeds
that count; impossible counts or inconsistent stable fields refuse. Recompute
sharing and age for each snapshot, including the final admission: shared leaves
use mtime only, while directories and unshared leaves always use mtime+ctime.
There is no run-local memory or age exception for formerly shared files. If A's
unlink leaves B holding a last name, B waits until its ctime ages, usually until a
later night.

Between payload observations, type, device/inode, mode, uid/gid, size and mtime
must stay exact. Only nlink/ctime drift is tolerated when either endpoint shows
outside sharing, using each endpoint's own population. During mutation the
population decreases only after confirmed own unlinks. Linux's pinned post-unlink
record must match the original stable fields; it cannot adopt an outside writer's
new bytes/size/mtime/mode/owner. Internal-only siblings retain the existing exact
own-unlink witness on Linux and expected-decrement handling on Darwin. An outside
link disappearing before final admission makes a newly unshared file young;
disappearance during mutation may pass the witnessed comparison. A wholly
unobserved link roundtrip with unshared endpoints retains, or reports partial if
effects already started. Tree drift and partial deletion remain blocking unknowns,
never the separate proven-worktree-in-use classification.

Accepted age limits: a metadata-only change (chmod/chown/xattr/ACL), or a write
followed by restoring the old mtime, on a shared file is not seen by the age rule.
Same-size backdated writes or restored mode can also evade stat comparison. This
is no content-version or atomic writer fence. Permission repair touches directories
only; payload files are never opened for write, chmodded, chowned or truncated.
Owning Git metadata, regular .git pointers, guard files, stop/marker/report/pending
records and the single stray socket retain their strict signature/link rules.
The separate agent workspace-cleanup policy is unchanged. Historical
unknown_external_hardlinks reports remain readable/classified.

Measurement deduplicates all observed inodes. Removal credit uses a separate
run-wide set across orgs, inserting only a positive exclusive credit after a
confirmed complete removal. A zero-credit shared encounter does not consume a
later credit: A earns zero for A/B sharing; an aged eligible B may earn the leaf
once if no outside C remains. Observed uncertain link churn earns no leaf credit.
Dry run, failed, partial and uncertain removals earn none. Attributable bytes are
an observed exclusive-allocation ceiling; open descriptors, unobserved outside
names, reflinks and compression preclude a physical-release claim.
physical_freed_bytes stays null.

S3 frozen cleanup dispatch uses the hidden daemon entry
`happyranch-daemon --cleanup-helper disk-sweep ...`; root worktree helpers use
`--cleanup-helper worktree-safety ...` and `--cleanup-helper check-path-use ...`.
These are the cleanup names; the same closed dispatch also accepts the fixed
`repository-git` and `repository-reader` children in both frozen daemon and CLI
(see [runtime configuration](../agent-guides/runtime-and-configuration.md#frozen-cleanup-helpers-thr-346-s3)).
Dispatch precedes daemon-home initialization, listener
binding or lifespan startup. Source/uv installs keep Python `-m` for the sweep
worker and Python script paths for the worktree helpers. The two worktree scripts
are release data in the existing bundled-skill inventory; the dispatcher and
sweeper are explicit PyInstaller hidden imports. This fixes invocation only:
unavailable process-use evidence still retains candidates; Darwin scanner parity
and the manual mount-parser repair remain S4 work.

The sweeper revision is `code-sha256:` over loader-provided code for
`disk_sweeper`, `_disk_sweep_fs`, daemon `app` and `orchestrator.org_config`, with
module names framed and nested code filenames normalized. It uses source/wheel
and PyInstaller PYZ loaders without requiring loose `.py` files or Git. The code
identity is Python-bytecode-version-specific, not a source-tree/release SHA.
Missing/unsupported loaders, absent code or read errors still refuse before
worker launch; no placeholder revision authorizes a sweep. Reports/audits retain
the existing revision field. All deletion, stop, ownership and timeout gates stay
in force.

## Phase1: task temporary roots

**Founder THR-407 seq68 item 2.** At inventory and every fresh admission,
including the final check before removal, only a directory at
`<workspace>/.happyranch/task-tmp/TASK-<digits>` with a terminal owner may
qualify while its structural root is pending, in progress or escalated.

* The owner's timezone-aware `completed_at` must be at least six hours old.
  A missing, invalid or naive timestamp retains with `unknown_task_end_time`.
  A younger task retains with `task_ended_under_6_hours`.
* An unfinished owner job retains with `active_job:<status>`. Any unfinished
  job in the org retains with `job_names_scratch:<job>` if `script_text`,
  `cwd_hint` or `cwd_resolved` contains the literal candidate ID, ignoring
  ASCII case. No left delimiter is required. Only a following ASCII digit
  extends the ID. For example, `-CTASK-2`, `-C TASK-2` and `../task-2/payload`
  match `TASK-2`, while `TASK-20` and `TASK-21` do not. This covers pending
  hints before resolution, absolute paths and paths relative to any job
  working directory. The check can retain unrelated text matches. It never
  executes scripts or expands shell expressions.
  An unrelated job under the same root does not block removal.
* Any nonterminal task in the org whose brief contains the literal absolute
  path or `task-tmp/<TASK-ID>` retains with `named_by_live_task:<task>`.
  The `task-tmp/<TASK-ID>` substring check ignores ASCII case.

Terminal roots keep the existing lineage-wide job veto without the six-hour
floor or new reference checks. Direct socket leaves, worktrees and output
keep their own rules. Workspace evidence, manifests, registered-worktree
protection, recursive one-hour age, containment and deadlines still apply.

Founder THR307 seq388/389 adds producer-side compensation before session start.
An ordinary native task attempt tracks its exclusive scratch-root mkdir and pins
that directory's identity. If preparation or launch exits before the existing
session admission commits, it may remove only that same root with a no-follow,
descriptor-relative `rmdir`. Pre-existing roots, replaced roots, symlinks at any
literal ancestor/leaf, and nonempty roots stay retained. Cleanup errors are logged
and cannot change the original launch outcome. After admission (including a
subsequent launch failure), the root stays retained. Sibling manifests/locks and
all native reservation/Pause uncertainty remain. No workspace evidence is added
and neither the sweeper's ownership validation nor `_CLASSIFICATION` changes;
surviving unknown roots still keep `unknown_missing_or_conflicting_workspace_evidence`.

Only `<workspace>/.happyranch/task-tmp/TASK-*` is discoverable. The current
`task_scratch.prepare_task_scratch` producer creates disposable roots and sibling
`.happyranch/task-scratch-manifests/<task>.json` plus `.lock` as **durable recovery
artifacts**. The existing strict bounded manifest validator supplies additional
classification/root evidence; it is never sole deletion authority. Missing or
invalid manifest retains. Sibling manifests/locks are not candidates or repaired.
Under Founder THR307 seq194 item2 approving seq193, nested Git repositories
and `.git` files/directories are disposable scratch content once the applicable
Phase1 ownership and all other gates pass. Unix sockets and FIFOs
retain their disposable behavior. Founder THR307 seq405 adds one exception:
on both recursive admission snapshots, including the repeated pre-mutation
admission, a non-root regular file literally named `.git` is read no-follow,
bounded to 65536 bytes and checked against its snapshot identity/signature.
An absolute `gitdir:` target beneath an existing `.git/worktrees/<name>` admin
entry (checked no-follow, never modified) retains the scratch root with
`registered_worktree_in_scratch:<absolute .git path>`. Unreadable, oversized or
changed regular `.git` files (during reads or between snapshots) fail closed
with that same located reason. This check precedes tree-mismatch comparison
on the fresh snapshot. Nested `.git`
directories, readable submodule-style/non-worktree or dangling gitfiles, sockets
and FIFOs remain disposable. Tasks creating worktrees in task-tmp must remove
their exact registered worktrees with `git worktree remove` before completion;
the sweeper never prunes, repairs or removes their registrations. Sockets/FIFOs
are measured with no-follow stat/allocated inode blocks and unlinked through
verified parent descriptors. They are never opened for endpoint/content I/O,
read, connected, drained or signaled. Linux O_PATH descriptors observe only
inode metadata, including the pinned inode after unlink. Darwin never opens any
leaf (regular files, symlinks, sockets or FIFOs): immediately before contained
unlink it takes a no-follow stat through the verified parent fd and requires the
strict current/expected signature for metadata, and the shared-payload relation
above for payload leaves. After its own successful unlink of an inode with
nlink>1 it records that identity's expected nlink-1. Internal-only siblings may
differ only in ctime and that exact decrement; witnessed outside-sharing permits
nlink/ctime drift while all original stable fields stay exact. Unknown identities,
stat errors and other drift retain.
Darwin loses post-unlink observation and has a non-atomic stat-to-unlink window;
Linux also has a window between fstat and unlink-by-name. This accepted limit
within the existing same-UID threat model is not an atomic identity fence.
Devices and unknown special types still retain. Both admission
scans and mutation explicitly select the scratch policy; shared defaults, Git
metadata census and every worktree scan/revalidation/repair/remove stay strict
about special-object types.
Internal symlinks remain link-only, with outside targets untouched. Output
leftovers have only the separate late-phase scope above; `.happyranch/scratch`
and other unlisted targets remain outside candidate discovery.

An admitted scratch operation repairs its contained directory permissions and
uses fd-relative unlink/rmdir for that exact root. It never invokes generic rm.
Failure is recorded partial/unknown and is never retried with more force.

## Phase2: registered task worktrees

Only actual Git registrations exactly under an owner's
`repos/*/.claude/worktrees/TASK-*` qualify. Require matching guard task/worktree/
primary-root ownership, ordinary no-follow primary `.git`, and, at discovery, a complete
`.git/worktrees` inventory reconciled with Git output and literal task-worktree
roots. The common/admin/entry directories and exhaustive file/name census must
be ordinary and unaliased, with canonical unique matching `gitdir`, `commondir`
and worktree `.git` backlinks, apart from the safe unmapped gitdir-ENOENT
residues and locally retained additive TASK arrivals described above. Other
unknown mapping or unsafe metadata refuses the
shared scope before Git; unexplained Git output differences also refuse shared
scope. With this proof, ordinary
local read/change errors protect only their proven registration. A missing HEAD's
actual zero-HEAD/detached Git diagnostic stays protected; it never grants eligibility.
Per-attempt local retention is latched even if the file later heals; this caches no
clearance. Lost attribution widens refusal to the shared repository.
A genuinely absent linked-admin directory with primary-only Git inventory and
no surviving task-worktree roots is a valid empty control. Conservative pointer
validation accepts canonical absolute backlinks and ordinary `../..` or exact
absolute common-dir pointers; other spellings retain unknown. Also require an
unlocked/nonprunable registration, correct owning task branch or detached HEAD,
exact common-dir and toplevel, clean porcelain status including every nonignored untracked file, and
empty `git rev-list -n1 HEAD --not --branches --remotes`. These Git facts are
re-read after slow common inspections. Dirty paths are reported. Unique detached
commits remain. The separately authorized old-dirty save/restore phase above
does not change this ordinary clean-tree path. Local branches/remotes preserve committed work without GitHub
publication. Any different linked registration strictly beneath a candidate
retains that containing worktree, including ignored paths, detached HEADs and
nonmatching task-root names. Every proven canonical path in discovery's complete
reciprocal census, including locally uncertain registrations, is consumed with
the existing deadline; discovery's selected
task-root subset is insufficient. Literal path components define ancestry, self
is excluded and siblings such as TASK-1/TASK-10 do not contain one another.
Rule4-prime is unconditional across repositories and orgs, even with no residue
anywhere: either completed existing admission snapshot containing a non-root
entry named exactly `.git` retains the worktree. Files, directories, live and
dangling symlinks at any depth match, including ignored paths. Only the candidate's
own relative root `.git` is exempt. The latched reason is
`possible_nested_worktree:<first sorted literal absolute .git path>` without
resolving links or reading nested content. Existing linked_descendant retains
precedence. Check both snapshots at every initial, fresh pre-removal, pre-repair
and pre-retry admission, before generic snapshot mismatch can mask the reason.
No subsequent removal/repair/retry starts; a prior begun effect remains
partial_or_unknown with its authentic error and earlier allocation if measured.
This consumes existing snapshots only: no scan, provenance input or cross-org
pre-pass. Earlier orgs are therefore protected before any later residue census.
Scratch seq194 is unchanged. Other Git-ignored contents inside an admitted tree
are disposable. “Re-creatable” refers to committed contents only.

Use `git worktree remove` without `--force`; keep branches. After ordinary failure
there is at most one contained permission repair and retry, each with full fresh
eligibility. Registration and containment identities are refreshed immediately
before removal, repair and retry, including after the first Git failure.
The descendant guard consumes discovery's complete linked/residue inventory and
fresh Git-list path overlap before first remove (before mutation starts),
contained repair and single retry, even when a complete admission just succeeded. There is no alias resolution or new
deletion authority. Valid and locally uncertain mapped descendants retain the
candidate at every final boundary. Candidate-local metadata errors also block its
own remove/repair/retry. Fresh admission binds own literal ancestors, mapping/pointers and metadata;
unrelated sibling churn does not enter that equality. An incomplete discovery
census or uncertain own mapping still refuses the shared scope.
Local unknowns observed at discovery are reported against their proven worktree
and exact metadata cause, including non-task descendants; discovery stays partial, uncertain totals
and physical freed space stay null, and only known reached/unreached counts are
reported. Any partial/unknown/shared scope or remaining registration prohibits
repository-wide prune. Post-remove credit requires independently confirmed
absence of the own worktree root, admin entry and actual Git registration row;
the admitted named branch must still resolve to its admitted commit. An unmapped
safe admin residue observed at discovery keeps its unknown worktree location/
allocation, E scope with candidate_count=0 and exact native gitdir ENOENT reason,
partial/incomplete outcome and zero repository-wide prune. It does not erase
independently confirmed removal credit for another candidate. A recreated residue
at the removed candidate's former admin pathname fails own-entry absence and leaves
that attempted removal partial/unknown with zero removal credit. A post-effect
shared-container identity change or new non-TASK admin name has the same result,
even if the residue contents are otherwise safe. A sibling's new local error cannot erase
verified credit, while shared confirmation uncertainty preserves the physical
partial effect without unverified credit. Earlier verified effects retain their
actual accounting.
This Git version
can unregister a worktree on permission failure;
that partial/unregistered root fails fresh admission and is retained, with no
re-registration, generic rm or stronger retry. Timeout aborts the entire worker,
so potentially surviving descendants are stopped by its supervisor.

Review decision 2 removes empty-scope clone-wide Git prune entirely. Normal
successful removal still removes its own registration. Missing-folder and
unknown-location residues are retained, never repaired or pruned; neither
contributes removed bytes. No replacement housekeeping runs.

## Reports and operational acceptance

One JSON under `<daemon_home>/disk-sweep/<scheduled-date>.json`, and one existing-
shaped `disk_sweep_summary` audit per loaded org (also when globally suspended) (no table/column change). Manual
runs use a unique manual filename and one permitted audit per applicable org.
Audits keep existing empty task scope/daemon attribution. No per-candidate receipts
or new ledger. Summary includes actual executing source hash, config digest/effective mode,
zone/window/date, discovery status, outcome, retained reasons/paths, dirty paths,
known eligible leftovers, unreached counts/orgs and errors. In-flight checkpoint
survives ordinary worker interruption; report failure is never fabricated success.

### Runtime guard ignore (THR-307 seq337 package step 4)

Guard ownership prevention (THR-307 seq355 item 3): both writer copies require
an explicit nonempty task ID equal to the canonical worktree folder basename
and branch exactly `task/<task_id>`. Missing IDs, folder/branch mismatches and
detached/unavailable branches refuse before any writer effect. Retained
same-task resumptions keep their original resource owner/baseline and verify; retry
lineage and PR branch reuse do not transfer that owner. New worktrees need
matching task folders/branches; renamed/`-final` mismatches must be reported.
When a new task continues an existing PR, create
`.claude/worktrees/<own_task_id>` on `task/<own_task_id>` from the fetched
`origin/task/<predecessor_task_id>` PR head, then set up the guard with the own
task ID. Publish with the normal fast-forward refspec
`git push origin task/<own_task_id>:task/<predecessor_task_id>` and read back the
existing PR's full head SHA against the new commit. Never name the new folder
or branch after the predecessor or check out its branch there. The
[bundled continuation recipe](../../runtime/skills/bundled/make-worktree/SKILL.md#ownership-on-retries-and-continuations)
preserves current branch ownership eligibility and every normal terminal,
root/job, age, cleanliness, reachability and in-use gate.
The sweeper continues to compare the folder ID and canonical roots with the
guard. No existing guard repair, deletion or classification change follows.

The guard writer, `runtime/tools/worktree_guard.py` and its byte-identical bundled
make-worktree copy, ensures `/.worktree-guard.json` in the clone's common-dir
`info/exclude` on setup. It creates missing `info/`, preserves existing bytes and
terminates the file with a newline, without duplicating the exact rule on repeated
setup. The ignore update does not edit `.gitignore`, Git config or tracked files. This is Git's
own root-only ignore policy: an untracked root guard disappears from status and
non-force removal accepts it. Modified tracked/staged guards, `.gitignore`
negation, subdirectory guards and other untracked files remain dirty. The sweeper's
dirty check, non-force removal, containment and all other gates are unchanged.

Aliased or unsafe excludes warn and are skipped without changing target bytes:
a symlinked/non-directory `info` parent, a symlinked or multiply linked final
file, or any non-regular final file. Setup and guard enforcement continue.

Exclude writes are best-effort: failure warns but setup still writes the snapshot
and verification still detects primary-checkout edits. Without another ignore
rule, that guard remains dirty and the ordinary phase keeps the worktree.
The [old-dirty phase](#old-dirty-worktrees-thr-307-seq461-item-2) can later
save and remove it under the same eligibility checks. Existing clones
gain the line only when runtime next sets up a guard; this change performs no
one-time rollout. The 91 observed guard-only dirty worktrees are an observation,
not a removal promise. Disposable Git 2.53.0 fixtures confirmed status (including
`--porcelain=v1 -z --untracked-files=all`) and non-force removal semantics; native
mount/Darwin and real-night behavior remain unverified.

### Coverage and classification (THR-307 seq337 package step 2)

This is the approved behavior change after the measurement-only baseline:
outcome labels use coverage and empty-scope prune no longer runs. The three
censuses per discovery topology call, candidate admission, final ownership, nested `.git`,
containment, non-force removal, retry, timeout and stop policy are unchanged.
Removing prune also removes its one final topology call; no admission proof is
removed. Step 3 cost changes were delivered (PR #1473); seq361 subsequently
narrows destructive registration proofs as described above. Step 4 guard ignore is described above.

`_CLASSIFICATION` is the authoritative scope/coverage table:

| Finding | Hold | Coverage |
| --- | --- | --- |
| Proven mapped ordinary index/HEAD/auxiliary read/change error (including sibling churn) | Owner only | Located inspected keep |
| Fully proven arriving TASK mapping | Arrival only | Listed deferred arrival |
| Safe admin entry with missing `gitdir` | Entry only, never repaired | Unknown location ALWAYS blocks complete |
| Unique recorded mapping with genuinely absent final folder | Entry/location only, never repaired | Located keep after full proof |
| Unregistered TASK folder | That path | Conservatively unknown coverage |
| Positively classified ordinary non-clone folder | Excluded | Listed exclusion |
| Unknown/conflicting mapping, enumeration or ancestry | Whole clone | Not complete |
| Candidate-own missing/cyclic/malformed task ancestry | Candidate only | Not complete |
| Unknown job status or active-job lineage | Whole org | Not complete |
| DB/native-writer failure, Git timeout | Org/run | Not complete |
| Known dirty/active/recent/metadata-hardlink/mount/nested/descendant keep | Item | Located inspected keep |
| Dirty worktree held only by unknown guard/branch owner (`dirty_unknown_owner`) | Item, never deleted or repaired | Located inspected keep, listed by path |
| Registered or uncertain regular scratch gitfile (`registered_worktree_in_scratch`) | Scratch root only, never deleted or repaired | Located inspected keep; reason names the exact absolute `.git` path |
| Other unclassified observation | Existing conservative retention | Not complete |

The scratch gitfile entry mirrors `dirty_unknown_owner`: `('item', True)` in
`_CLASSIFICATION`, with the scratch root as the candidate location. It does not
by itself prevent coverage or night completeness, including fail-closed reads;
it never clears another unknown/shared hold or supplies deletion authority.

Founder THR-307 seq355 approving seq354 item 2 applies only to dirty
unknown-owner worktrees. After `unknown_worktree_owner`, final guard-file
ENOENT, or `unknown_worktree_branch_owner`, a read-only observation first
requires the existing registration and unchanged no-follow location proof
(allowing only the unknown branch-owner refusal), then uses the existing
`git status --porcelain=v1 -z --untracked-files=all` semantics, including the
existing guard ignore. At most one such status runs per kept item, within the
original deadline. Positive dirty/untracked evidence produces the item-scoped
`dirty_unknown_owner` finding; its reason includes the original owner refusal
and absolute path in each report and matching audit. This is a final keep,
never admission, deletion or repair authority. Clean status, observation errors
or other uncertainty preserve the blocking unknown; timeout still interrupts
within the existing deadline and prevents completeness. Clean unknown-owner
worktrees, empty unknown-owner scratch folders and every other classification
and shared/org hold are unchanged.

A missing folder qualifies only for final-name ENOENT through a readable literal
parent, with canonical unique recorded `gitdir`, valid `commondir`, safe remaining
metadata, all existing censuses, Git-list reconciliation and stable ancestry.
Its location stays in the linked-path descendant guard even outside conventional
TASK roots. Aliases, conflicts, unreadable parents, reappearance or re-pointing
refuse shared scope and cannot clear its latch that night. Its absent backlink
is not fabricated. No repair/prune/re-registration is attempted.

Ordinary non-clone exclusion requires a plain no-follow directory, final `.git`
absence, a readable valid owner agent definition showing it is not configured,
and no `.claude` residue suggesting a former clone. Missing/malformed agent
metadata conservatively leaves it unknown. Unreadable/aliased/special `.git` and
a configured clone whose `.git` disappeared never become exclusions. These are
sampled observations under the existing same-user model, not a rename fence.

Each org records `inventory_window` and `coverage` (`complete`, reasons,
`unknown_discovery`, candidate count and unreached count, null when unknown),
`scope_classifications`, exclusions and deferred arrivals. Legacy `discovery`
remains partial for local errors observed at discovery; legacy counts remain
known-only/null. Coverage states when the scope is fully located despite such a
legacy partial label.
The date JSON and matching org audit carry `night` with definition
`thr307-review3-coverage`, Boolean complete and explicit reasons, policy, source
revision and elapsed seconds. A complete scheduled night requires every selected
and admitted org reached, mode on, completed inventory/window, every candidate
removed or a final located inspected keep, and no unknown discovery/shared hold,
unreached/in-flight/partial effect, operational error, deferred/unloaded org or
unconfirmed removal. Stop/reap are within the original 1,800 seconds; a late or
unproven closure is not complete. Worker-only final JSON has
`night.complete:false` with `supervisor_closure_unproven`; its `outcome` describes
worker coverage only. The parent records `worker_group_stop` and integer
`worker_returncode:0` after owned stop/reap, then recalculates the night. Both
fields also appear in summary audits. The prior-night check requires matching
summary audit payloads for every loaded org before suppressing an incomplete-night
record; missing, mismatched or unavailable audits remain incomplete.
A failed publication is never claimed complete;
only a safely published value can establish the record. Preview is not a complete
scheduled night. Legacy summaries without these facts remain unproven.

Existing checkpoints persist `interrupted_removals` for in-flight/partial intents:
path, phase, state, reason, unknown effect and `automatic_recovery:false`. An
intent may precede actual mutation; it proves no removal. The existing bounded
history pass carries at most 256 direct interrupted candidate records from the
reports already read into `previous_interrupted_removals`, with source report,
night date and source revision. Exceeding that limit makes history unavailable;
it does not grant clearance. History/report publication uses existing no-follow
safety and byte/count limits. These fields only report provenance; they never
feed admission, repair, finishing or retry. Kills between checkpoints retain
unknown effects, not a complete operation log or data-loss audit.

At daemon startup the last expected machine-local 03:00 is today's date at/after
03:00, yesterday before it. Before each existing scheduled night, the check uses
the preceding date. Only that previous expected date is checked; there is no
historical missing-night scan or extra timer. Missing/incomplete summaries produce
one durable `disk_sweep_night_notice` per affected night per loaded org through
the existing audit interface (`task_id:''`, actor `daemon`), plus a daemon warning.
Existing committed notice rows deduplicate restarts/repeated checks under the
single daemon scheduler. Failed audit publication logs failure, never success;
an unavailable org cannot persist a row until loaded. The payload gives date,
missing/incomplete, reasons, and source report path when present. This is a
**record, not delivery to the founder**. Delivery is pending a founder choice at
THR-307 seq342; no thread, UI, identity, route, schedule or monitor is added.
A daemon that stays down cannot record. Assumption: stop-file suspension is not
complete because no coverage occurred; `scheduled_suspension` is its own reason.
No catch-up, retry, marker reset, stop-control or run-admission change follows.

Disposable driver C27–C30 cover coverage/table boundaries, missing-folder peer
progress and containing-tree protection, startup/restart/pre-night persistence
and deduplication, and interrupted-removal reporting without recovery. C27
separates candidate-own ancestry from genuine unknown job lineage; C29 drives
the real scheduled child/supervisor path with loss between worker and parent
publications, and between parent publication and summary audits, plus a fully
closed run. These closure checks do not consume or alter the 256-record
interrupted-removal history cap. C26 sizes
valid reports from their actual serialized bytes (still >32 MiB aggregate),
retaining bounded-window/kept-since and malformed/oversized boundary assertions.
C23 expectations distinguish proven arrivals from unregistered paths. C21/C25
expect no prune or its final census; earlier removal attribution remains required.
Real-night speed, under-ten-minute target, job liveness, absence of data loss,
Darwin and seven scheduled complete nights remain unproven by these fixtures.

### Measurement-only additions (THR-307 seq337, package step 1)

At step 1, eligibility, ordering, reasons, outcome labels, holds, latches, prune, 15-second
Git timeout, shared 1800-second budget, schedule, stop control, native writers,
publication safety and existing report/audit keys keep their meanings. No
candidate filesystem/Git/DB observation is added. The existing `revision`
remains the executing loader-code binding, including frozen helpers. Additive
`source_revision` carries that same binding in reports/audits; it is not a release
Git SHA. No Git revision lookup or loose-source fallback is introduced.

Each candidate has an additive `measurement`: `stage_reached`, monotonic
`duration_seconds`, `final_reason` (at most 1024 characters, with
`final_reason_truncated`; the full existing `reason` remains),
`attempted_effect` and `confirmed_effect`. Removal attempts count actual scratch
mutation/Git remove entries; confirmed removal requires the existing absence
and unregistration checks. A repair attempt counts entry to contained repair;
confirmed repair counts returned repaired directories. These counts do not grant
clearance. Eligible preview has no attempted mutation. Unreached detail stays
at `discovered`/zero time with no effect claim. A started item carries
`started_monotonic` so supervision can finish elapsed timing on interruption.
The saved stage/effect counts are checkpoint observations: a killed worker may
have progressed since then. Supervision marks `effects_after_checkpoint:
unknown`, never invents an attempt, removal or successful repair, and retains
the existing candidate state and partial-mutation uncertainty.

Each org has `measurements` with elapsed time, bounded error count/eight error
type samples, history status, `counters` and a path-keyed `clones` aggregate.
Counters cover `topology_reads` (registrations calls), `censuses` (literal metadata
census calls), `ownership_reads`, `entries_walked`, and `report_writes` plus
`report_writes_confirmed`. Entry counts are snapshot root/child visits and
mutation visits, including visits before a refusal. Seq361 additionally counts
shared no-follow common/container/entry lstats; metadata-file reads and
ancestor traversals are not claimed as tree entries. `git` groups actual process
calls by subcommand (`worktree list/remove/prune`, `rev-parse`, `rev-list`,
`status`), with count, monotonic duration and timeout count; no argv or call log
is added. `durations_seconds` groups the existing call boundaries, including
failed calls. Nested timings overlap and must not be summed as exclusive time.
Clone counters attribute candidate operations and topology calls to that clone,
including primary-only prune. Scratch and shared checkpoints without an active
clone contribute only to org counters. Org timing/counters cover `sweep_org`,
not supervisor reservation/reap or outer run-level publications. Call counts
include failed entries; Git counts begin immediately before the existing process
invocation, after its original deadline check.

`gitdir_gone_count` is the latest successfully completed census's count of
unknown-location admin residues, excluding located unregistered TASK folders.
It is never multiplied by repeated censuses. Without a completed census the
count is the literal `unknown`; org totals are unknown if any observed clone
count is unknown. This is sampled evidence, not a claim about unenumerated
clones or current state after that census.

`stop_cause` is additive at run/org level: `finished`, `budget`, `git_timeout`,
`error`, or supervisor `shutdown_signal`; `in_progress` describes an unfinished
checkpoint and `stop_control` describes scheduled suspension. Existing
`outcome`, `error`, `interruption` and audit envelope/keys remain authoritative
and unchanged. A finished traversal may still have an incomplete discovery or
retained candidates. A caught operational/configuration error records `error`
even when traversal returns normally; ordinary partial discovery alone does not.
Instrumentation errors are reported and cannot authorize,
refuse or fail an operation. Timings use a separate monotonic performance clock
and do not modify the original deadline checks.

`kept_since` is the earliest recorded retained date for the exact path within
report history actually read, including safe carried earlier dates, not an inode
identity, proof of continuous retention or claim beyond that window. History is
reduced once per worker run, before discovery, through literal no-follow report
parents/files: at most 512 directory entries, 32 preceding date reports, 8 MiB per
report, 32 MiB total and 8192 paths. Reaching the report-count or aggregate-byte
boundary is a successful truncated window: validated dates survive, and
`measurement_history.status=bounded_window` visibly reports truncation alongside
`reports` (fully validated reports) and `bytes_read` (content bytes read, including
any later invalid read). The next report is not read if it exceeds the remaining
aggregate allowance; its type/link and independent 8 MiB limit still apply.
The current run date is the first observation when no prior date is available.
Manual filenames are excluded. Genuinely invalid/unsafe/individually oversized
reports or other history failures expose `unavailable:<exception type>`, discard
the partial lookup and never change a sweep decision.
`kept_allocated_bytes` comes only from an already completed candidate snapshot,
inode-deduplicated from its existing stat objects; otherwise it is the literal
`unknown`. Partial walks cannot establish a size. This does not change the
legacy eligible-only allocation counters or claim physical freed bytes.

No measurement-only checkpoint is added. Counters are published as value
snapshots: write attempts include the publishing call, while confirmation and
write duration end at the previous completed checkpoint. A write cannot record
its own completion without another write. Worker death can lose observations
since the last checkpoint, which remain unknown. Candidate detail lives in the
date/manual report and in the unchanged audit `org` projection. The direct
`AuditMixin.insert_audit_log` writer has no payload cap, so no existing key is
removed or reinterpreted. Output adds constant detail per item and aggregate
subcommand counters rather than a per-call/event stream. C24 measures a real
fixture shape expanded to 1600 dirty-kept items/12 clone aggregates (about
1.95 MB date JSON and 1.52 MB audit JSON; exact bytes recorded in PR evidence).
This is a synthetic size measurement, not a production run or runtime forecast.

The existing disposable driver owns cases 24 (byte-equivalent legacy report/
audit projection against pinned pre-instrumentation source, including eligible
preview and caught configuration errors) and 25 (known call counts, effects,
kept size/date, report alias refusal and forced recorder failure). Case 26 drives
32 production-sized reports through the real reader, checks aggregate truncation
without lost dates and verifies malformed/oversized report visibility. Case 12 adds
budget/shutdown cause and interrupted
measurement assertions to its existing actual worker/process tests. Focused:
`.venv/bin/python scripts/verify_disk_sweeper.py --cases 12 24 25` with task-owned
`TMPDIR`; full driver and lint/static verification use durable jobs. No retired
Python units or ad-hoc Product E2E are introduced. Darwin native/frozen-binary
execution still requires its own venue; source dispatch and helper argv are
unchanged.

The three local `metadata_changed:<exact native path>` comparisons append compact
`;signature_change={"comparison":...,"changes":...}` JSON. Fixed comparison labels
are `snapshot_to_read`, `pre_git_censuses` and `post_git_census`; `changes` contains
only differing old/new integer pairs, in signature order: device, inode, type,
mode, size, mtime_ns, ctime_ns, nlink. A missing observation is null, so at most
eight pairs occur. These are the already compared observations, with no new I/O,
contents, atime, capture timestamp or history. Equal observations add no reason.
Earlier native causes stay latched; within-read and shared errors keep their
existing text. The prefix/category and every report/audit key remain unchanged;
the audit carries the same updated org object. Deltas identify neither a writer
nor data loss and grant no eligibility or clearance.

`measured_allocated_bytes` counts eligible observed `st_blocks*512` once per inode
across the whole batch. Retained/unreached allocation is explicitly unknown.
`removed_attributable_bytes` counts only verified successful candidate removal,
with inode deduplication; retries are not separate reclamation. Partial mutation
sets attribution_unknown, preserves the known lower bound, and claims no invented
bytes for that attempt. Physical freed bytes remain null (links, open files,
shared extents and unrelated changes prevent that inference). Whole-disk free
percentage is context only. Below20% is flagged in the existing audit/JSON;
there is no suitable standalone founder disk-alert interface to call, so no new
notification routing/subsystem is introduced.

Supported standalone manual **dry run only** (no automatic fallback/activation):

```bash
python -m runtime.daemon.disk_sweeper --dry-run --runtime-root /absolute/runtime
```

`task_scratch_reclamation.py`, `workspace_cleanup.reclamation_actions_enabled`,
legacy cleanup procedures and seven nightly agent cleanup sessions are unchanged.
The maker performs no live cleanup, config write, deployment or restart. Root
TASK12353 owns reviewed guarded merge, exact-main static checks, normal rollout
and serving-source verification that every admitted org uses scheduled deletion
independently of config. Founder seq134/136 already authorizes activation after
delivery, without another decision; source publication alone does not prove
loaded-source activation or actual reclamation. No manual cleanup proof follows.
Seven actual on-night records of attributable results, retained/unknown/eligible backlog and errors precede separately approved cutover.
~50GiB is provisional; output growth or operator deletions cannot determine PASS.

## Finite disposable verification

For THR-407, run `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/verify_disk_sweeper.py --cases 85`
under the actual task TMPDIR. This exercises the six-hour cutoff, cwd-relative
scripts, attached and spaced options, unresolved hints, mixed-case job and
brief references, distinct task IDs, a late brief before removal and
terminal-root controls.

ROOT13983's registration-isolation correction extends the existing real-Git driver
with C19-R/L/E/U/P, C20-U and C21-N/T/P. R runs first within c19: the actual census
observes Git's pending index.lock, the original reader reaches that exact inode,
then the exact writer exits0/is reaped and its lock disappears before the real read.
Only the subsequent B physical-removal/administrative-unregistration assertion is
the intended baseline failure. No synthetic exception, manual lock deletion or
setup failure is a witness. Writer cleanup stays inside fixture lifecycle on every
exit; genuine index rewrite is a separate Git fixture effect. Local index EACCES,
missing HEAD and actual changed auxiliary note protect A while eligible B progresses;
owner/root/jobs/dirty C remains protected. Unsafe mapping/hardlink/duplicate controls
refuse before Git. Canonical uncertain descendants cover final_to_remove,
retry_to_repair and repaired_to_retry, preserving all five valid transitions and
actual earlier failure/repair effects. Ordered post-remove cases independently
confirm B effects before testing local versus shared A damage. Preview covers only
reachable static/discovery states, and the local JSON/existing audit projection
retains scoped causes and honest unknown counts. C17/C22 keep locked/primary-only
and original-deadline controls. Focused selection (frozen Python3.14/Node24/Git,
ordinary UID, actual task-tmp; outside retired units/general integration):

```bash
TMPDIR=/absolute/actual-child-task-tmp PYTHONDONTWRITEBYTECODE=1 /absolute/locked-env/bin/python scripts/verify_disk_sweeper.py --cases 7 8 10 17 19 20 21 22
```

ROOT13755's comparison correction extends existing c12 with tiny real Fixture
rows at BOTH admission and cross-admission comparisons: reordered equal captures
must permit real removal with independent lstat/inode allocation; same-count late
write, key rename, replacement and chmod must retain with the exact caller reason
and preserved changed contents/controls. These rows do not isolate all eight
signature fields from accompanying ancestor changes; exact parity is also reviewed.
CPU-expiry rows arm only after genuine selected snapshots/admissions, at entry,
first pair, last pair/exit and an early non-root mismatch followed by later expiry,
each exactly at the ORIGINAL deadline and beyond it. Delegating observers bind
the entry clock advance to the actual comparator call, after fresh scratch
gitfile checks, so those earlier guards cannot mask comparator coverage. They bind
old `ds.signature`, new `fs.signature`/`fs.check` and imported `ds.trees_equal`;
they record entries begun or normal comparator returns after expiry, before outer
guards can mask a missing exit check. They add no guard or fabricated Expired.
Resource assertions accompany actual incomplete reports, preserved filesystem/
sidecars/outputs/outside controls, no later admission/mutation/Git action and
truthful pre/post-measurement allocation with zero removal credit. Empty maps
are defensive source-reviewed semantics only: successful snapshots include `''`.
Existing c12 partial/actual-unlink supervision assertions remain. Both blocked-Git
supervision rows require a real runnable sleep child in the owned worker group
within one second of fixture launch, before the ORIGINAL two-second total budget
expires. Startup/import/checkpoint work consumes that same budget; readiness does
not renew it. The rows assert actual deadline versus shutdown, responsive heartbeat,
leader reaping/child stop, second org unreached and truthful persisted incomplete/
partial accounting when publication is safe. Unsafe pending publication remains
separately owned by `correction_stop_invalid`/`publication_refusal`: visible refusal
and preserved pending evidence, with no promise of a final summary under every kill
timing. Focused supported selection:

```bash
TMPDIR=/absolute/actual-child-task-tmp PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/verify_disk_sweeper.py --cases 1 12 19 21
TMPDIR=/absolute/actual-child-task-tmp PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/verify_disk_sweeper.py --correction-cases 6
```

Use frozen Python3.14 and ordinary UID. c1 owns allocation, c19/c21 shared
worktree admission/recovery and C6 (`correction_fresh_policy`, not historical
`--cases 6`) fresh policy keepers. c9/c10/c11 retain missing/unknown, active-job/
retry and recent nested-age coverage; c14 owns discovery exhaustion, not CPU
comparison expiry. No historical namespace/host execution, scaled fixture or new
diagnostic/performance campaign follows. Record actual execution/proof limits;
source readiness and a small fixture do not close nightly operational acceptance.

TASK13199 / ROOT13198 uses the existing driver with `--cases 1 2 7 8 11 12
16 19 20 21 22` and `--correction-cases 1 2 6` in separate invocations, under
actual task-owned TMPDIR with Python3.14 after `uv sync --frozen --python 3.14`.
Cases1/2 cover each scratch allowance separately and combined, independent
lstat allocation, durable controls, outside links and active owner/root refusal.
Cases7/8 cover strict ignored worktree endpoints and metadata, safe synthetic
device/unknown-type observations (no mknod), and unchanged dry-run contents,
permissions, Git refs/registrations and outside sentinel. Case16 includes literal
root/ancestor link refusal; retained age, fresh jobs, registration, partial-error
and deadline cases exercise shared-helper preservation. No historical namespace
or mounted-boundary case is selected; those remain SKIPPED/UNEXECUTED. No new
harness, retired Python-unit import/collection, integration or Product E2E run.

Seq405 regression selection: `.venv/bin/python scripts/verify_disk_sweeper.py
--cases 62 63 64` with task-owned `TMPDIR`. Case62 uses real detached linked
worktrees at each of the four admission snapshots: the initial/fresh inventory
pair and the repeated pre-mutation pair. It checks exact-path retention before
tree mismatch, unchanged scratch/admin content and admin signatures, zero
removal credit and complete located coverage. Case63 checks real unreadable,
oversized, snapshot-to-read changed and between-snapshot changed regular gitfiles
with the same reason and coverage. Case64 preserves seq194 removal for nested `.git` directories,
non-worktree/submodule/dangling gitfiles (including an internal hardlink), sockets
and FIFOs, with outside content untouched and no endpoint I/O; case1 remains
the existing independent seq194 removal/allocation keeper.

Historical broader driver (not authorized for the current policy delivery):
`.venv/bin/python scripts/verify_disk_sweeper.py` after `uv sync --frozen`.
This standalone script imports no retired unit selection and uses real files,
Git and processes with synthetic task/job/audit projections. An advanced wall
clock makes fresh fixture ctimes old; monotonic budgets remain real. Historical
process-only cases3/4 are SUPERSEDED and excluded from active selection. The
former source described cases1–14: eligible root with durable controls/hardlink accounting;
invalid lineage/status; actual cwd/exe/fd and root inspection; all three process
temp variables; readonly scratch and bounded Git recovery; symlink/ancestor
containment; dirty/untracked/ignored worktrees; fully nonmutating dry run and
public CLI; missing/denied evidence; all active job states and retry change;
nested recent writes; partial failure/deadline/shutdown/event-loop responsiveness;
unique detached versus retained refs; fifty refusals before an eligible candidate
and separate discovery exhaustion. Focused correction cases15–18 additionally
cover the real first-night non-Git sibling failure, valid scratch and registered
worktrees before/after failed scopes, real unreadable/broken registrations,
workspace/repo/metadata aliases and non-directory children, nonmutating dry-run,
independent org continuation and JSON/audit projection, a real Git timeout during
discovery with captured/unreached/unknown inventory, and finite progress after
35 uncertain subtrees plus30 refused candidates. Cases19–22 cover real mode000
linked-admin/entry/gitdir and missing admin/entry/pointers, Git success with omitted
records, valid absolute-commondir aliases, entry/pointer aliases and conflicting
backlinks. They assert no Git consumption/mutation of uncertain metadata, exact
restored bytes/modes/registrations and branch preservation, dry-run nonmutation,
and independent on-mode scratch/repository progress. Task-local orchestration
changes real metadata after discovery, first actual Git failure, owned repair
and completed removal before prune. Actual permission-failure unregistration
remains partial/unknown; no repair/retry or invented bytes follow. Primary-only,
locked and metadata-enumeration-deadline controls complete the focused cases:

```bash
TMPDIR=/absolute/actual-child-task-tmp PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/verify_disk_sweeper.py --cases 15 16 17 18 19 20 21 22
```

TASK-13300 extends c19/c21 for the accepted registered-descendant contract:
C1/C5 use a real same-primary detached `outer/.claude/worktrees/TASK-1-baseline`,
distinct retained base/outer HEADs, fixture-primary `.git/info/exclude` prepared
before snapshots, and otherwise ordinary clean/old/eligible gates. C1 retains
both trees and all metadata with zero remove/repair/prune; C5 uses mutation
sentinels and real dry-run JSON/audit projection. C2 removes eligible TASK-1 with
positive allocation attribution while locked sibling TASK-10 and refs survive.
C3 introduces real registrations at exactly five boundaries: initial-to-final
admission, final admission-to-pre-remove census, failed remove-to-retry admission,
retry admission-to-pre-repair census, repaired admission-to-pre-retry census.
Expected remove/repair attempts are respectively 0/0, 0/0, 1/0, 1/0, 1/1 with
no retry; b/d/e reach the last census rather than an unrelated age/dirty veto.
Actual earlier failures/owned mode changes remain partial/unknown, never removed
attribution. C4 moves the C1 nested path without updating its backlink: repository
unknown/null counts, no unsafe Git consumption, independent safe progress, then
exact fixture move restoration and bytes/types/modes/backlinks/HEAD/full refs/
porcelain comparison. ctime restoration is not claimed. Shared ignores, original
keepers and the runner/selector remain unchanged. Scoped execution is:

```bash
TMPDIR=/absolute/actual-child-task-tmp PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/verify_disk_sweeper.py --cases 19 21
```

All disposable mutation roots must be inside that actual child's task-tmp.
Actual mount/chroot isolation availability
and any missing cases must be reported, not laundered into PASS. No protected
mutation proof or historical/real cleanup runs here. General integration remains
SKIPPED24342, Python units RETIRED, Product E2E daily-only. Independent full code
review and independently executed scoped QA remain required after publication.


### Focused recovery fixtures and isolated boundaries

ROOT12353 correction cases8–12 use isolated daemon_home and multiple disposable
admitted orgs: S1 absent/false default deletion across legacy off/missing/new;
S2 true gives zero reservation/worker/mutation plus actual scheduled-loop marker
and persisted audit; S3 strict JSON/type/key/UTF8/size, OS denial, aliases/special
files and controlled changed/short/read-error observations suspend with a cause;
S4 true/invalid repair affects a separate next admission, with the first result
retained; S5 actual manual subprocess previews with true/invalid/absent controls
stay nonmutating. C5 continues to own eligible preview mutation sentinels. S1/S4
use actual disposable sweep/Git effects with SIMULATED worker supervision, not
native startup or installed-layout acceptance. S2 uses the actual audit writer.
Controlled OS errors are test-side only and distinguished from real unreadable
file denial. No live file/activation/cleanup, new schedule, in-flight-stop claim,
retired units, historical full driver or mount/process-root execution is involved.
The finite cases/four answers and causal RED/GREEN/repetitions are maker evidence;
independent FULL review/scoped behavioral QA and root rollout remain separate.

Historical QA TASK11530 terminal-job lineage refusals are superseded by
Founder seq85. The maintained case9/10 lineage refusal helpers now cover active
jobs only; their other unknown-status, active scope and retry checks remain.
These broad historical cases are NOT authorized for this correction delivery.

The current corrections lane retains C1–C3 (seq117) and adds the finite C4–C7
policy cases (seq134), plus S1–S5 (selector8–12) for scheduled control admission.
S3 also exercises the real scheduler with its actual date-summary/marker paths.
Its existing publication table covers final summary symlink/dangling/hardlink
and existing summary-pending symlink/dangling/hardlink/regular/FIFO entries,
each with false and genuinely absent stop control, through both the shipping
loop and direct scheduled entry. Delegating observers count actual native writer
entries; every unsafe case requires zero reservations/worker effects, unchanged
candidate bytes/modes/refs/registrations and sidecar identities, visible refusal,
and no fictitious summary/audit. The loop retains its date marker. Separate
worker-entry rows retain their independent pre-spawn checkpoint risk.
It also covers parent and ancestor aliases into disposable ended-task scratch, ambiguous marker/
pending entries, and separate scheduled/worker-entry publication refusal. Candidate
bytes/modes, sidecars, refs/registrations and absence of native work remain observed;
unavailable summaries/audits are not claimed. S6 reuses C1–C7 safety assertions. Run from the guarded worktree after
`uv sync --frozen --python 3.14`, with task-owned disposable scratch:

```bash
TMPDIR=/absolute/actual-child-task-tmp PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/verify_disk_sweeper.py --corrections-only
```

C1 exercises both shipping dry-run phases with finished orphan jobs unchanged,
active orphan/unknown status refusal and a valid active job in the structural
root. C2 exercises superseded owner AND root eligibility with actual allocation
and unchanged disposable files/Git registrations, paired active/escalated/unknown
owner/root refusals. C3 exercises ended owner/root eligibility in BOTH shipping
dry-run phases through the actual top-level wrapper, config loading, full
serialized JSON and `_audit_payload`. Python syscall sentinels record and assert
zero attempted process enumeration/reference reads, including swallowed failures,
while allowing and observing real Linux `/proc/self/mountinfo` containment. The SAME
case pairs terminal positives with dirty-worktree and recent-write refusals;
positive measured allocation and zero removed bytes are asserted. Candidate
files/modes, registrations/branches and excluded output/manifest/lock siblings
stay unchanged by each sweep. The actual JSON and org/audit projection report
general process usage unchecked with no applied exemptions, with the separate
seq445 root-socket endpoint-veto wording. C1/C2 keep their task/job
semantics without the obsolete synthetic proc-reader dependency. Task/job SQLite
inputs and the advanced wall clock are synthetic; filesystem/Git/config gates,
JSON serialization and audit projection are real. C1–C3 establish no actual host
namespace, OS-denial, on-mode behavior or operational acceptance. Their historical
missing baseline/defect/repetition proof stays UNEXECUTED, not test-authoring PASS.
The corrections selector excludes all historical/isolation cases. C4 exercises
retired-config compatibility checks; C1–C3 retain their original behavioral
contracts, with C3 metadata updated to the actual effective-mode contract. General
integration SKIPPED24342; seq62 mount/process-root fixtures SKIPPED/UNEXECUTED.

C4 uses the production parser and sweep wrapper across missing/absent/legacy
off/dry_run/on and obsolete null/boolean/unknown/extra/scalar input. Both aged
scratch and registered clean local-ref-backed worktrees are actually removed;
branches, output and manifest/lock siblings survive. The missing-file org is
discovered by the actual runtime-root wrapper. Unrelated config errors refuse.
C5 checks every variant as explicit preview with zero chmod/remove/prune, actual
serialized JSON and persisted existing-shaped audit, plus byte/mode/registration/
branch/output/sidecar snapshots and public legacy-off CLI dry-run/refusal.
C6 changes task/root/job facts at the real persisted pre-mutation checkpoint,
proving fresh refusal. Obsolete config changes cannot veto valid admission or
contained repair/the one retry after an actual controlled Git exit129; a new
active job still refuses repair/retry and preserves partial attribution.
C7 uses actual scheduled reservation and missing-native-owner deferral plus
actual partial discovery/serialized JSON/audit projection. A partial run keeps
its native disposition uncertain; successful per-org closure can settle while
a separate deferred org leaves the batch incomplete. Worker process supervision
is explicitly simulated for this in-process fixture, not verified.

For a finding-specific selection use `--correction-cases 4 5 6 7` in the same
corrections lane. These standalone commands are not automatic PR/merge tests.
Synthetic task/job rows and old-ctime wall clock are labeled; Git/filesystem/
parser/summary/audit work is real. Finite RED against unchanged pre-policy
production and candidate GREEN are required in the PR case record; no protected
gate-mutation campaign, historical process/mount fixtures or broad suite follows.

The following existing isolation source describes separate historical coverage;
it is not execution authority for this policy delivery.

Historical isolation source below describes actual executable fixtures, not
`unshare true`. The process-root expectation is SUPERSEDED by seq117; supported
root selection refuses execution and preserves its source/evidence. Mount source
is unchanged. Neither fixture is authorized for this delivery:

```bash
# Run as the ordinary unprivileged user, from this exact source worktree.
# Each command has a 40s child lifetime and returns 77 if isolation is unavailable.
PYTHONDONTWRITEBYTECODE=1 python scripts/verify_disk_sweeper.py --isolation-case mount
PYTHONDONTWRITEBYTECODE=1 python scripts/verify_disk_sweeper.py --isolation-case root
# Also part of --cases 3 6 and the full driver; unavailable => PARTIAL, exit77.
```

Only `scripts/_verify_disk_sweeper_isolation.py` runs as namespace-mapped UID0,
inside a newly created unprivileged user/mount/PID namespace with private
propagation and private procfs. The whole driver refuses UID0. The venue needs
Linux util-linux `unshare`, unprivileged single-user uid/gid mapping, permission
to create mount/PID namespaces and mount private procfs/tmpfs/binds (CAP_SYS_ADMIN
in that new user namespace), and chroot there (CAP_SYS_CHROOT in that namespace).
It requires neither host root nor host capability changes. Never use sudo,
provision privileges, alter host mount propagation, mount existing data, or switch
executors/jobs after a sandbox refusal. Manager owns separately reviewed venue
resolution. Capability refusal is UNAVAILABLE; assertion errors/timeouts are FAIL.

Mount fixtures create only fresh disposable source/target paths. A nested tmpfs
bind proves a different st_dev; an ordinary bind proves identical st_dev plus a
real mountinfo boundary. Shipping on-sweeps must retain both phases specifically
with filesystem_boundary, zero mutation/attribution, identical external sentinel
bytes/modes and Git registrations. Late same-inode nested self-binds enter the
actual shipping contained mutator after final scratch admission and after a real
Git failure plus refreshed repair admission, proving the mutation-time mountinfo
refusal too. That interrupted attempt remains partial/unknown with no invented
bytes. Mount IDs are recorded at creation and checked before exact reverse-order
nonforce unmount. Cleanup never walks a still-mounted bind.

The historical root fixture source launched a live same-effective-UID child,
chrooted it into each candidate and left cwd/exe/fds/temp environment outside.
Its process_use retention assertion is SUPERSEDED by seq117 and cannot be
selected for execution; it is preserved solely as historical source/evidence.
The child is killed/reaped before fixture cleanup. Namespace PID1 and the outer
bounded process-group wrapper constrain child lifetime, including timeout. No
host-wide process absence or race-proof ownership is claimed.

These fixtures are authored executable sources; their availability and actual
results must accompany each handoff. QA11530's EPERM mount/chroot attempts and
lineage defect, and TASK11525's alias defect, remain historical evidence. No
source approval/static success replaces fresh independent behavioral QA, and
the two positive mount/root fixtures remain SKIPPED/UNEXECUTED under Founder
THR307 seq62, never PASS. They are excluded from correction verification; do not
execute them through cases3/6, the full driver or isolation flags on this waiver.


## Retained C3 native-writer composition (TASK11345 / Founder296seq135)

The scheduled daemon disk worker reserves a global native writer per admitted
org before spawn, through supervision/reap/report. Held/unowned orgs defer with
bounded codes in the existing summary/audit; other admitted orgs continue. On-mode
child admission and prune re-read the actual parent's active global writer ID
through strict append-only history and validate the optional move layout/hold.
An installed layout with missing/unknown ownership refuses before mutation; absent
layout preserves native behavior. Missing/incomplete effect closure, interruption
and partial mutation retain unknown writer evidence; a clean later provider result
cannot erase it. The common1800-second window includes reservation admission.
THR307seq134 scheduled deletion covers every admitted org; metadata/jobs/age/
containment safeguards and explicit manual dry-run remain. This C3 source
checkpoint grants no live cleanup authority. These source changes have no
behavioral/migration/recovery proof; integration INCLUDING callback SKIPPED24342,
Python units RETIRED. Founder THR296 seq316 retired team moves; PR-2 removes
the online operator surface and D operation/recovery/startup guards. The earlier
APPLY_AVAILABLE and D/E/F readiness statements are historical. The C3 native-writer
admission, optional-layout/hold and uncertainty gates above remain live pending
the separate PR-3 removal. The org-owned compatibility table and frozen release
schema digest remain; this cleanup grants no live operation or residue repair.


## Agent lifecycle awareness under seq117

Nightly sweeping may remove eligible task scratch six hours after the owner
ends even while the structural root is open (THR-407). Once both end, ordinary
scratch and worktree rules apply. Agents stop and reap task-owned processes before successful
completion, settle owned jobs and do not depend on those folders afterward. A
genuine authorized native job wait uses existing blocked/wait callbacks, never
fake completion. Durable output stays protected; only the reserved late-phase
leftover names above qualify. This adds no agent deletion
authority or end-of-task deletion hook and changes no legacy/root-terminal process
gates, flags or seven nightly agent sessions. Missing mount/process-root execution
remains SKIPPED/UNEXECUTED under seq62; the old process-retention assertion is
superseded, not newly validated. Protected proof remains unauthorized.


I1b cross-reference: the existing future-local 03:00 wake also launches the
independent [daily read-only workflow integrity advisory](2026-11-14-automatic-workflow-setup.md#i1b-daily-read-only-advisory-report)
before sweep stop/marker/reservation work, with separate custody and budgets.


## Root sockets and candidate Git movement (THR307 seq445)

A Unix socket directly under a workspace's literal `.happyranch/task-tmp/`
with a `TASK-[0-9]+` name is a separate `stray_socket` scratch candidate. Regular
files, directories, symlinks, FIFOs and devices retain their existing behavior;
recursive scratch and worktree `_ownership` results do not change. This socket
leaf needs no directory manifest. It must still be the discovered socket inode,
have exactly one hardlink, share the workspace and task-tmp filesystem, be off
mountpoints, and have both mtime and ctime at least one hour old. Discovery,
both independent admissions, final current ownership/endpoint checks, parent
identity and refreshed mount evidence precede removal. Immediately before the
single fd-relative unlink, stat the name without following links and compare
its full signature. Only that name is unlinked, without candidate open, chmod,
repair or retry. Confirm ENOENT through the verified parent; uncertain effects
remain `partial_or_unknown`, without invented removal credit.

The name can have been cut short, so it never identifies one owner. Read every
task whose ID is the name plus zero or more digits, across **all agents**, with
the task primary-key range `[name, name + ':')` and the numeric TASK grammar.
Every owner and its structural root must have ended, no unfinished job may
belong to any of those root trees, and at least one matching task must be
assigned to this workspace's agent. The socket owner decision reads no
`session_start` or other workspace/session history from `audit_log`. Every `Evidence._connection` still runs the unchanged
native-writer guard, including its exact `team_move_native_writer` audit SELECT
on installed layouts. Missing writer evidence or an active move keeps the
socket and blocks the night. Evaluate the whole set and all unfinished jobs
before deciding:
unknown status, ancestry, job evidence or database errors win over known live
owners. No assigned match is `unknown_owner_workspace`. Diagnostic IDs/root IDs
are bounded to 32 each, with counts and `diagnostic_truncated`; evaluation is
never truncated. Caches live only within the read transaction and the original
deadline/progress handler always applies. Folder/worktree audit membership and
refusal ordering remain unchanged.

Read the worker's `/proc/net/unix` as an **extra veto**, in every socket type
and state. Parse seven fixed columns and preserve the remaining path bytes,
including spaces. An exact absolute-path match is a located keep. An equal
last path component at another/relative/alias path is ambiguous and blocks the
night. Validate the whole table before deciding: missing/unreadable files,
bad headers or any malformed row retain `socket_liveness_unavailable` and block.
A valid header-only table is readable evidence. Abstract and unnamed rows are
ignored. There is no netlink, namespace census, connect/open/bind probe against
the candidate or socket-owner session-history read. Native macOS lacks this
table and keeps the socket with unavailable evidence.

Plain-words limits: this check does not see a process in another network
namespace, or a bound socket renamed afterwards. Such a socket is still kept
while any possible owner, root or job is live. If all have ended, its name can
be removed. Removing the name does not stop a process that already has the
socket open. Between the last stat and unlink there is the existing non-atomic
POSIX gap. Replacement inside that gap has no immunity. This is one narrow
endpoint check for root-level sockets, **no general process check**; the
compatibility `process_exemptions` remains empty.

Known socket owner/root/job activity, an exact endpoint hit and recentness are
located keeps that can satisfy coverage. Missing/ambiguous ownership or endpoint
evidence, changed identity/type and socket hardlinks remain blocking unknowns.
Proven filesystem boundaries remain located; unavailable boundary evidence blocks.
No deletion gate, deadline, budget, schedule, stop control or existing report key
changes. Socket diagnostics accompany the existing candidate/phase/state/reason
in summary JSON and the existing `disk_sweep_summary` audit projection.

For worktrees, a typed `worktree_in_use` finding carries observed before/after
HEAD/branch values after complete unchanged literal ancestry, unique registration,
reciprocal pointers and own Git-row/HEAD reconciliation against discovery. It
only classifies a pre-mutation refusal for night coverage. The worktree remains
kept and listed with the original identity-change reason, including a valid
branch switch or detach; it never becomes new deletion clearance. A raw reason
string has no such effect. Existing mapped ordinary metadata stays located.
Shared/mapping/row/partly observed metadata uncertainty, generic tree/root changes,
org/discovery holds and anything after a first attempted effect still block.
A separate socket unknown also blocks a night with an otherwise located Git keep.

Finite disposable verifier selections are documented in
[local CI](../operations/local-ci.md#focused-root-sockets-and-worktree-coverage-thr307-seq445).
The baseline loader pins **both** shipping modules to the supplied commit.
No namespace fixture or isolation-helper change is involved. Short-path 107-byte
and native macOS venues are NOT RUN when unavailable, never counted as passed.
The daemon parent also imports `PROCESS_SCOPE` for parent-produced reports;
release needs its normal restart to refresh that wording and module state, in
addition to freshly started workers. This change grants no deploy/restart authority.
