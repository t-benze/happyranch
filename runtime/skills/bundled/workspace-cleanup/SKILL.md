---
name: workspace-cleanup
description: Shared daily/manual own-workspace cleanup contract — bounded, Git-aware, non-force reclamation of registered non-primary task worktrees and their dependency caches, with an exact same-user process observation and authoritative terminal/history/peer joins.
---


# workspace-cleanup

## Scope

You may only ever consider paths inside **your own workspace**:
`<workspace>/repos/<repo>/.claude/worktrees/*` (registered linked worktrees) and
the literal `node_modules`/`.venv` caches inside them. Never touch another
agent's workspace, the primary checkout, workspace roots, `output/`, `memory/`,
artifact stores, configuration, databases, logs, canonical skills, or any
unknown path. Never use elevation.

## Invocation

The one shared workspace-cleanup skill for every agent, including no-repo
agents. It is invoked two ways, and both use exactly this contract:

- **Manual dispatch.** The task brief's first line is exactly:

  ```
  HAPPYRANCH SYSTEM WORKSPACE CLEANUP RUN (manual-dispatch)
  ```

  A manual request that does not carry that exact first line is
  **inventory-only**: report candidates and skips, and take no action. Manual
  runs never advance the scheduled occurrence count.

- **Daemon daily trigger.** The daemon's daily marker is exactly:

  ```
  HAPPYRANCH SYSTEM WORKSPACE CLEANUP RUN (daemon-triggered)
  ```

  The daemon composes the brief that begins with that marker, so the same skill
  and the same gates apply automatically.

Both markers identify the same skill. No other skill, task, or prompt grants
cleanup authority.

## Prerequisites and ordered steps

Use the current task/session binding and an exact marker above. Keep complete
native inventory, owner/peer/trigger receipts and maintained history exclusions;
unknown history, ownership, process use, protection or remaining budget refuses
action. Installed scripts require external PATH `python3`, Git and the supported
HappyRanch readers. Source delivery, a witness or a merge grants no live cleanup,
deployment, restart or activation authority.

1. [Collect and prepare](#bootstrap-and-read-only-collection) one repository at a
   time, preserving native receipts and exact original history sources.
2. [Prepare the frozen manifest](#preparation-and-observed-handoff-thr-259-seq506).
   Complete empty/no-repository evidence produces no action request; incomplete
   evidence stops without refilling candidates or repairing history.
3. Render the supported observed job request only with authentic launch-deadline
   evidence, then submit exactly once under the current ACTIVE owner binding.
4. Observe the original job and retain its terminal receipt, enclosing sequence,
   postchecks and acknowledged journal. Unknown transport or any anomaly stops
   further mutation; successful submission or wrapper exit alone proves no removal.
5. [Report](#reporting) actual outcomes and missing evidence, then make the genuine
   current-session completion callback the final action.

Gate refusals retain the candidate and their exact reason. Evidence/publication
failures, interruption and partial effects remain unknown and stop the batch;
never rebind, retry or replace an uncertain attempt.

The separate daemon nightly disk sweeper, its operator manual backlog entry and
measurement internals are owned by the maintained
[nightly disk sweeper contract](../../../../docs/specs/2026-10-15-nightly-disk-sweeper.md).
Its native writer/hold, ownership, age, mount/link and durable-output protections
remain its own. It does not replace this skill's marker, ordinal, host-job,
peer/history or preservation gates and grants no manual fallback or live authority.

Founder THR-307 seq461 adds a separate late nightly `output` phase for only
reserved leftover names after task AND root ended at least 14 days ago and no
lineage job is active. It preserves mixed evidence and retains whole matches as
`output_protected_evidence` for DB/SQLite/WAL/SHM or provenance names on the
matched root itself, on enclosing components below the task output folder, or
inside the match (including pure caches). Protected trees expose no nested cache
pruning. The case-insensitive name rule is `.db`/`.sqlite`/`.sqlite3`, optional
`-wal`/`-shm`, then zero or more dot-separated `bak`, `gz`, `bz2`, `xz`, `zst`,
`zip` or components beginning `tar`; `provenance` anywhere in a name also protects
it. It never follows symlinks or crosses filesystem boundaries, never removes whole
output folders or compresses them, and appends removals to `PRUNED.txt`.
See the linked sweeper contract for the founder-reserved name list and gates.
This skill's own-workspace scope still excludes `output/`; it grants no manual
fallback to that daemon phase.

The same ruling adds a late nightly `dirty_worktree` exception for registered,
known-owned dirty trees whose task/root ended, no lineage job is active, and
newest payload/own-admin mtime is at least 60 days old. The daemon first saves
and verifies working/staged binary patches, exact non-ignored untracked tar and
receipt under task output (combined cap 50,000,000 bytes), then restores only
tracked paths covered by those patches (literal pathspecs; no restore for an
empty set). Unchanged tracked files retain their original snapshot guard even
with stale index stat metadata. The clean-content check refreshes the index
stat cache before recording the own index-write baseline. It cleans without
`-x`, confirms clean status
and uses plain non-force worktree removal. Save/verification/cap failures keep
the tree with a named reason; submodules/nested repos remain protected. All existing native/ownership/
registration/containment gates remain; no branch deletion or agent fallback is
granted. This skill still never cleans/removes a dirty whole worktree. The
sweeper contract owns the exception, deadline and unchanged completeness rule.

## Retained preparation and admission

Shared Pause, native identity, retry budgets and cleanup ownership remain
operative under the [native ownership contract](../../../../docs/agent-guides/contracts/jobs-and-cleanup.md).
New execution requires a current executable owner; historical task attribution
is not current launch eligibility. Strict saved history and callback/uncertainty
settlement remain. Never rewrite live state, audit history, stored compatibility
rows, teams, callbacks or bindings as cleanup.

Thread retry initialization freezes even EMPTY budgets. Initial/fallback/nudge
initialization differs from a frozen zero budget; deferral/reentry cannot
replenish it. Missing legacy facts preserve their original interpretation but
refuse ambiguous retry/reentry with `team_move_thread_retry_initialization_unknown`;
never backfill that history.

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
or generic producer identity is introduced.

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
retain their no-effect disposition. Existing retry/recovery IDs, frozen budgets,
INTEGER callbacks and authority-v2 are preserved. No new field/journal, history
backfill, compensation or clearance writer is introduced.

Native C3 preparation failure or ordinary process return never proves file,
package or process cleanup. Unknown ownership remains in retained audit census.
New retry budgets explicitly freeze even an empty schedule; missing legacy facts
cannot authorize replenishment/reentry. Schedule runtime SID is pinned through
real preparation/spec/execution and is distinct from provider resume identity.
Custom-skill authority validates before reservations; only explicit native
validation/rollback/temporary-cleanup evidence can settle a refused writer.
No history deletion, automatic recovery, apply or execution authority follows.

The native workspace-cleanup trigger no longer checks a team-move hold. Its existing cleanup authority, writer ownership and all preservation gates remain. Never delete another owner’s workspace, clear uncertainty or fabricate settlement. The separate nightly disk sweeper retains its move-hold and native uncertainty gates.

Guard setup best-effort adds the root-only `/.worktree-guard.json` rule to
that clone's shared common-dir `info/exclude` (THR-307 seq337 step 4). Existing
clones gain it only on their next guard setup; this skill does not bulk-edit Git
metadata.
Aliased or unsafe excludes warn and are skipped without changing target bytes:
a symlinked/non-directory `info` parent, a symlinked or multiply linked final
file, or any non-regular final file. Setup and guard enforcement continue.
Unwritable excludes leave guard enforcement active and, without another
ignore rule, the file dirty. Modified tracked/staged guards, `.gitignore` negation,
subdirectory guards and other untracked files stay dirty. This changes no cleanup
gate or non-force removal rule; guard-only dirt is not removal authority.

## Report-only ordinal

The first **two** triggered cleanups for an agent are strictly report-only: no
deletion, no move, no modification. Only from the third triggered run, and only
when every gate below is re-derived at action time, may you act. Manual dispatch
contributes **zero** to that count; a manual run still requires the two prior
joined terminal daemon occurrences before it may act.

## Authoritative joins (R5 / R6.5 / R7)

Authoritative recorded terminal status plus a fresh, complete, current scan of
folder use replaces separate live-session/task-to-process identity for terminal
candidates, terminal cleanup peers, and the two prior joined terminal scheduled
occurrences. Nonterminal peers block. Missing, conflicting, or incomplete
non-exempt evidence is a skip. Positive use blocks.

- **R5 (target task).** The owning task must be terminal and older than the
  retention floor (24 hours for a cache, 7 days for a whole worktree). The
  owning task and its terminal time come from the authoritative read-only
  `happyranch recall` record; the shared OS UID and any directory mtime are
  never used to establish the owner or the terminal age.
- **R6.5 (cleanup peers).** Union all same-owner cleanup peers across **all**
  statuses from a complete keyset-paged assigned-task lookup — the manual
  marker, the daemon marker, and trigger-history rows — and omit only your own
  acting task. Any nonterminal peer is a skip. Recheck after claim and again
  immediately before every action. Unrelated audit history, however large,
  never makes this candidate-specific join incomplete.
- **R7 (prior occurrences).** Require at least two distinct prior joined terminal
  scheduled occurrences, retaining the complete history rather than selecting a
  subset. Duplicates collapse. The filtered trigger audit is
  read through complete keyset pages; missing, malformed, changing, or failed
  pages are a skip.
- **Cooperative overlap.** Perform the peer and listing recheck after claim and
  immediately before each action. This is cooperative, not a lock. A new peer
  appearing in the window makes the action a skip.

## Ownership and protected paths

Only a **registered, non-primary, clean** whole worktree whose `HEAD` is durably
preserved, with no open or closed-unmerged PR for its branch, and no protection,
may be considered. Durable preservation is exactly one of: the existing
accepted durable ref (normally `origin/main`); a freshly verified owning-task
remote branch on `origin` whose head contains (is equal to or descends from)
the candidate `HEAD`; a confirmed merged PR for that same task branch whose
head contains the candidate `HEAD`; or a merged PR from any task whose head is
independently confirmed to contain the candidate `HEAD`. When the owning live
remote branch exists, it is authoritative: if its head does not contain the
candidate `HEAD`, or its containment evidence fails, refuse without consulting
owning-task or any-task merged-PR alternatives. The any-task proof
requires complete, non-truncated, double-read discovery; a stable closed PR
projection with `MERGED`, non-empty `mergedAt`, and base equal to the
double-read repository default branch; and a stable complete compare proving
the candidate is equal to or an ancestor of the PR head. Discovery alone never
counts. Another task's open or closed-unmerged PR never preserves; an owning
branch's open or closed-unmerged PR remains a refusal even if a different
merged PR contains the candidate. Missing, stale, unfetchable, truncated,
diverged, conflicting, changing, or malformed remote/PR evidence refuses. A
confirmed merged PR preserves the integrated content but may not preserve the
original commit topology. Refuse
cross-owner, protected, symlink/shared/unknown, dirty whole worktrees,
local-only or unreachable commits, and insufficient age. Never rewrite, move,
archive, bundle, tag, quarantine, or repair preserved work.

The sole dirty-tree exception is a literal immediate-child `node_modules` or
`.venv` cache. Its containing worktree may be dirty, but every other gate still
applies and the action may remove only that cache. The dirty whole-worktree is
never removed or cleaned. Source bytes and Git status must be identical before
and after the cache action.

## Current-use observation

Before acting, run the bundled read-only helper **only through a task-bound,
host-visible HappyRanch job**. Never run it directly in the cleanup session and
never fall back to an in-session scan. A whole-worktree candidate is passed as
its own target. A literal `node_modules`/`.venv` cache candidate MUST
also resolve to its containing **registered** worktree so that use anywhere in that
worktree (for example a process whose `cwd` is a sibling `src/`) blocks even
though the cache directory itself is untouched:

The job carries the literal, shell-quoted command for the existing packaged
`scripts/check_path_use.py`, the active cleanup task/session binding, and a
unique receipt nonce. Submit it with the single-line `happyranch jobs submit
--from-file` contract, wait with the same task/session binding, then consume
`jobs show` and `jobs output`. Authenticate the exact job id, task, agent,
session-bearing rationale, nonce/title, interpreter, workspace cwd, script,
fresh submission time, terminal status, exit code, complete stdout/stderr, and
scanner JSON. Only exact `completed` + exit `0` + empty stderr + matching target
+ `clear_observation` continues. Rejected, failed, timeout, output-cap, nonzero,
stale, mismatched, malformed, or missing output refuses without mutation.

For a whole-worktree candidate the containing worktree is the candidate itself,
so `--containing-worktree` may be omitted. For a cache candidate the helper
derives the deepest registered non-primary (linked) worktree containing the
target, excluding the primary checkout identified by Git's first porcelain
record (and never selecting an unregistered nested directory such as `web/`).
When supplied explicitly, it must match that canonical root. Missing,
tied-deepest, unregistered, or changed registration is `unknown`, never a
`dirname` fallback.

It returns exactly one of `clear_observation`, `blocked`, or `unknown`
(never `safe`), and exit `0` only for `clear_observation`.

- **Complete same-user population (Linux).** Every process running as your user must be
  read, except confirmed-exited processes and the fixed login/session daemons
  matched by an **exact readable process name AND its exact bounded cgroup
  role**:
  - `sshd-session` in `session-<N>.scope` under your user slice;
  - `systemd` (the per-user manager) and `(sd-pam)` in
    `user@<UID>.service/init.scope`;
  - `ssh-agent` in `user@<UID>.service/app.slice/ssh-agent.service`;
  - `gpg-agent` in `user@<UID>.service/app.slice/gpg-agent.service`;
  - `gcr-ssh-agent` or its `ssh-agent` child alias in
    `user@<UID>.service/app.slice/gcr-ssh-agent.service`.
- Name alone, role alone, a unit/session lookalike, a generic
  `*.service`/`*agent` wildcard, an arbitrary cgroup, or a different UID never
  qualifies. A qualifying exception is deliberately **not inspected**:
  unreadable `exe`/namespace does not veto it, and it is not proof the service
  cannot use the path.
- Root-owned processes are outside the scan — never permission to run as root.
- Any **other** unreadable same-user process makes coverage `unknown` ->
  skip. A readable occupied non-exempt member is `blocked`. Positive use
  blocks even when coverage is otherwise incomplete.
- An independently absent PID/TID `stat` confirms that sampled process or
  thread exited. If the corresponding `stat` remains readable, a missing,
  unreadable, or incomplete `status` is an incomplete identity -> `unknown`,
  not confirmed exit. An unparseable starttime, PID/TID reuse, or changed
  real/effective/saved/fs credentials is also `unknown`.
- Per thread, the helper checks `cwd`, `root`, `exe`, `maps`, and the private
  FD table, and verifies cross-mount-namespace path identity. Every newly
  admitted read/iteration — including each maps line and each FD entry — is
  admitted against one shared deadline; an already admitted syscall is not
  hard-preempted, and a scan that exhausts the deadline never claims success.

The current-use scanner treats a parseable leader `Z` as evidence for that task
only. It independently enumerates the bounded group frontier before requiring
leader namespaces or references. Repeated PID/TID, Tgid, starttime and complete
UID identity with repeated `Z` may omit only that task's dead references; live
workers still require their own `cwd`, `root`, `exe`, `maps`, private fd table,
mount/user namespaces and path resolution through their own proc root or
the Linux mount exclusion proof below.
A missing worker census alone remains `unknown`. To confirm whole-group exit
on Linux, require a previously identified leader, absent leader stat and task
directory, then independent uncached `ENOENT` for both the leader stat and
the TGID directory on the validated host proc mount without `hidepid`.
Neither a zombie leader nor a guessed singleton proves worker absence.
Canonical positive ASCII TIDs, uniqueness, actual group membership and unique complete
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
still block and any uncertainty prevents removal.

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
200000 entries and depth 128 per walk. A hit blocks. Uncertainty refuses.

Before final validation, a fully observed group in the
scanner's mount namespace can use two spare census passes if membership changed.
The leader must remain identifiable. A previously observed worker missing
from the new census must also have an absent task stat. Both passes must
agree on membership and counts and inspect every live thread's cwd, root,
exe, maps and private FDs again. Prior identities and namespace/root views
must still match. The shared deadline and both final census checks remain
in force. On both passes the scanner compares held file descriptors and
file-backed mappings by device and inode against the same bounded candidate
inventory used for foreign mount checks.

Clearance requires FD and mapping identities for every live thread in
every surviving non-exempt same-user group. A peer can disappear as late
as the last census. The scanner therefore checks even apparently stable
groups within the final identity and namespace/root checks, reusing both
full passes for groups that renewed collection. This covers new processes,
thread growth, worker exit and whole-group loss at any stage, in either
group order. A matching object blocks even if its reported name lies
outside the tree or ends in ` (deleted)`. After these checks the scanner
revalidates the target, the same inode inventory, the host mount digest
and any foreign mount tables within the existing limits and deadline.
Incomplete coverage prevents clearance and records the failed field and
available errno. Further churn, unproven exits, incomplete reads or
changed views also prevent clearance. Earlier hits
and errors remain in the result. For a non-exempt member, an executable
seen under the candidate during classification still blocks after group
exit. A denied or failed executable read still prevents clearance and
records `exe` and the available errno. Genuine absence and qualifying
name-and-cgroup exceptions retain their existing handling.

The scanner rechecks the host mount digest after relying on fresh group
absence during final checks, even for a previously counted zombie. A later
exit cannot erase a denied, failed or truncated namespace read. Denial,
I/O error or truncation during identity lookup through a thread's root
prevents clearance, including for absolute FD paths outside the literal
target. Absent paths retain their existing handling. Links such as pipes
need no pathname lookup. In both local and foreign mount namespaces,
malformed or unterminated `maps` records prevent clearance. File-backed
rows need an absolute pathname unless the foreign inode comparison covers
them. Anonymous `00:00 0` rows may omit the pathname. The scanner continues
looking for hits within the existing limits.

Linux refusals include up to 64 `process_gap` entries in `cycles` and a
`process_gaps_truncated` marker on overflow. Each records PID, TID (leader
for group failures), last observed `comm` and `starttime` (stat field 22),
the reason and the field and errno of the failing observation. Separate
failures in one check get separate entries within the same limit, even
when they count as one unverified mount view for a thread. Pinned directory
`fdinfo` failures identify the affected reference (such as `cwd` or `root`).
A failed initial host mount read or recheck identifies the scanner's
`mountinfo` and retains the available errno even if a later read succeeds. A capped
read names its field. Logical drift has a null errno, as do read caps
without a system error. Unobserved values are null.
These diagnostics never authorize clearance. Clear receipts keep
only enumeration passes in `cycles`.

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

On Darwin, the same shipping scanner selects the stdlib-only shared
`darwin_process.py` leaf. It observes native cwd/root, vnode fds, executable
path, thread-local cwd and public region paths, with kernel boot UUID and
PID/start-time/complete real-effective-saved UID/GID bookends. Stable known
root/other-user UID tuples are outside the worktree scope; unreadable identities,
mixed credentials, EPERM, short reads, caps, churn and reuse retain UNKNOWN.
Darwin has no name/launchd/session exemptions. Known in-scope use is BLOCKED,
including inode matches through hardlinks or renamed paths, even with gaps.

Public region-path evidence does not establish complete negative mapping
coverage: a null vnode cannot distinguish anonymous memory from lost backing
path acquisition. This implementation therefore returns UNKNOWN for negative
Darwin scans, with `public_region_negative_coverage_unestablished`; it never
manufactures idle clearance. Its JSON has `coverage.platform=darwin`, native
boot/ABI/population and explicit lane evidence. The authenticated shell consumer
validates a separate closed Darwin schema; Linux receipt bytes/contracts remain.
The observation retains the caller's existing deadline and finite aggregate caps.
Task-scratch reports use the same native leaf with their unchanged all-PID
scope. EPERM/EACCES and incomplete region/thread evidence retain with null
counts. Darwin global scratch clearance remains unestablished; reports reclaim
nothing and the separate pre-agent engine remains default-disabled. Nightly
disk sweeping keeps its separate policy.

The existing read-only scanner, observer `observe --phase before`, and safety
`preserved`/`snapshot` commands can preview their individual gates. They do not
prove idle `eligible` at the candidate-runner boundary. Never run the candidate
runner or observer `run` as a dry-run. Frozen-app acceptance is separate and
NOT RUN by the source-native suite. Installed skill Bash scripts retain their
existing external PATH `python3` prerequisite even alongside the frozen app;
this change supplies neither a bundled interpreter nor host installation.

This is a **snapshot** with a disclosed later-opener/write-interruption and
data-loss residual risk. It is not a claim of OS-wide absence or future
non-use, and it is not executable-identity authentication.
Deliberate same-user entry swapping inside an already validated cache or
worktree during removal is an accepted residual outside this accident-prevention
threat model because `unlink`/`rmdir` do not follow links outside the target; all
nested-mount, cross-device, non-owned, protected-descendant, symlink, identity,
pathname, action-time, and other accidental or ambiguous drift refusals remain
mandatory.

The sole external-symlink exception is an interpreter link directly inside
`<V>/bin/`, where `<V>` is literally named `.venv` and has a regular owned
`pyvenv.cfg`. Its basename must match exactly `python`, `python3`, or
`python3.<digits>`. The fully resolved target must be an existing regular file
under either `${UV_PYTHON_INSTALL_DIR}` (when set), otherwise
`${XDG_DATA_HOME:-$HOME/.local/share}/uv/python`, or the one absolute `home`
directory recorded by that `pyvenv.cfg`; it must remain outside the workspace,
candidate, containing worktree, primary checkout, and every protected path.
The snapshot records the link text, resolved target, and target identity so
drift refuses. This applies to a `.venv` cache and to a nested `.venv` anywhere
inside a whole-worktree candidate. Every other external/dangling/directory or
protected symlink refuses as `external_or_protected_symlink`. Descriptor-rooted
deletion unlinks the symlink itself and never follows it. An internal link must
resolve to an existing regular file at every admission snapshot, including both
descriptor snapshots before deletion. After deletion starts, unlinking an
already admitted internal link may follow removal of its target by this same
operation; this does not authorize a dangling link at admission.

## Eligibility gates (literal commands)

Every gate below is re-derived at action time, before the current-use scan and
again immediately before each action. Each command is the literal check; a
non-zero exit refuses. `$CANDIDATE` is the literal cache or worktree path;
`$CONTAINING` is the containing registered worktree (equal to `$CANDIDATE` for a
whole-worktree candidate), and for a cache candidate it must be the actual
registered root and is supplied explicitly. Worktree-level gates
(`non-primary`, `registration`, `clean`, `durable-preservation-and-pr`) inspect
`$CONTAINING`; per-path gates (`workspace-scope`, `ownership`,
`filesystem-ownership`, `protected-task`, `not-symlink`,
`same-filesystem`, `retention-age`, `cache-immediate-parent-manifest`,
`current-use-scan`) inspect `$CANDIDATE`. `$PRIMARY` is the owning primary
checkout, `$WORKSPACE` is your own agent workspace, `$AGE_SECONDS` is `86400` for
a cache or `604800` for a whole worktree, `$AGENT` is your own agent name, and
`$TASK_JSON` is the authoritative `happyranch recall` record for the owning
task. The commands are POSIX/Linux/macOS portable and use `python3` for
containment, identity, device, age and JSON so they never depend on a
platform-specific `stat`.

The executable forms of these gates live only in
`scripts/run_cleanup_candidate.sh`; this document does not carry a second
copy. The shipped script executes them directly in the documented order.

That order, in both the initial and immediately-pre-action passes, is:

1. `workspace-scope`
2. `canonical-shape`
3. `non-primary`
4. `ownership`
5. `filesystem-ownership`
6. `protected-task`
7. `retention-age`
8. `not-symlink`
9. `same-filesystem`
10. `cache-immediate-parent-manifest` (cache only)
11. `registration`
12. `clean` (whole worktree only)
13. `cache-gitignored-and-untracked` (cache only)
14. `durable-preservation-and-pr`
15. `current-use-scan`
16. `recursive-boundary`

The shared helper allows up to 4 MiB of serialized metadata for a whole
worktree and 1 MiB for a cache. Both the fresh and held snapshots must fit.
Include every entry, including dependencies and build output. Two walks must
agree and any held snapshot must match. Exceeding the byte limit refuses with
`snapshot_byte_cap`. The 200000-entry and five-second bounds, 1 MiB command
capture and 8 MiB aggregate native input limit still apply.

For each candidate recall, peer tasks or trigger audit read, the runner may
retry once after 300 ms. Only a checked CLI exit 1 with empty stderr and a
single HTTP 503 error on stdout whose sole detail is `census_database_busy` or
`census_database_deadline` qualifies. Peer task reads with `--cleanup-census`
also accept the exact detail `cleanup_census_unavailable`. Keep the original
`.native.json` and a separate `.retry.native.json` in that pass. Only the final stdout goes to the
gate. Other failures and a failed retry retain the ordinary refusal. Uncertain
capture or publication on either attempt still stops with exit 3. This does
not retry collection, jobs, actions, candidates or batches.

For the initial pass, the first authoritative peer/history join runs after
`cache-immediate-parent-manifest` and before `registration`, so cheap
candidate-local refusals do not pay for the join or later Git, PR, scan, and
tree work. The second peer/history join remains immediately before the complete
pre-action pass. At that boundary the runner retains a separate fresh target
`happyranch recall` and its native receipt, validates task/owner/status/aware
completed_at and protection fields (summary, note and any risks), and compares
them with admission evidence. Unavailable, malformed or changed target evidence
refuses as `pre_action_task_unavailable`, `pre_action_task_invalid` or
`pre_action_task_changed`; original `task.json` and its receipt remain intact.
The pre-action gates read the fresh recall. No gate is omitted from either pass.
Gate refusals name the exact gate as `gate:<gate-id>` on the initial pass and
`pre_action_gate:<gate-id>` on the pre-action pass; the established
`cache_not_gitignored` reason remains unchanged.

`cache-immediate-parent-manifest` applies only to a `node_modules`/`.venv`
cache; skip it for a whole worktree. `clean` applies only to a whole worktree;
every other gate applies to both. A cache must also be positively Git-ignored
at its containing worktree, have no tracked entry beneath it, and produce no
tracked or untracked status row; any Git error or negative result refuses as
`cache_not_gitignored` before isolation. A
non-exempt unreadable same-user process, a missing/ambiguous containing
worktree, or any incomplete listing makes the scan `unknown` -> skip; a positive
non-exempt use makes it `blocked` -> skip; only `clear_observation` with every
gate exit 0 permits the non-force action.

## Bootstrap and read-only collection

For one configured repository, bind the actual current values and an installed
skill path. The task ID, runtime SID and marker come from this invocation, not
from a prior attempt. Set the seven exports explicitly; `SKILL` and the paths
below locate retained files and are not authority:

```bash
export WORKSPACE="/absolute/own/workspace"
export PRIMARY="$WORKSPACE/repos/assigned-repository"
export AGENT="actual-agent-id" ORG="actual-org"
export ACTING_TASK="actual-task-id" SESSION_ID="actual-runtime-session-id"
export CLEANUP_MARKER="HAPPYRANCH SYSTEM WORKSPACE CLEANUP RUN (manual-dispatch)"
SKILL="$WORKSPACE/.agents/skills/workspace-cleanup"
COLLECTED="$WORKSPACE/output/$ACTING_TASK/collection"
INVENTORY="$COLLECTED/inventory.json"
HISTORY_EXCLUSIONS="$COLLECTED/history-exclusions.json"
PREPARED="$WORKSPACE/output/$ACTING_TASK/prepared"
mkdir -p "$COLLECTED"
python3 "$SKILL/scripts/prepare_cleanup.py" evidence-capture \
  --output "$COLLECTED/tasks.native.json" -- \
  happyranch tasks --org "$ORG" --agent "$AGENT" --limit 1000 --all-pages --cleanup-census --json
python3 "$SKILL/scripts/prepare_cleanup.py" evidence-capture \
  --output "$COLLECTED/triggers.native.json" -- \
  happyranch audit --org "$ORG" --agent "$AGENT" \
  --action workspace_cleanup_triggered --limit 1000 --all-pages --json
python3 "$SKILL/scripts/prepare_cleanup.py" evidence-capture \
  --output "$COLLECTED/owner.native.json" -- \
  happyranch recall --org "$ORG" "$ACTING_TASK"
python3 "$SKILL/scripts/prepare_cleanup.py" evidence-capture \
  --output "$COLLECTED/worktrees.native.json" -- \
  git -C "$PRIMARY" worktree list --porcelain
```

Inspect each native exit, error, stream and completeness before using it. These
readers collect inputs; they do not create `inventory.json` or history exclusions.
Assemble only the closed inventory/history schemas below from complete native
receipts, exact task listings and retained native allocation measurements. Keep
original argv/cwd/times/exits/streams and source files; do not substitute reference
hashes for reader coverage or invent a collector command. Obtain original
history sources through the maintained owner history pointer below. Unavailable
measurement, repository enumeration or history stops actionable preparation.

For no-repository agents, PRIMARY is empty only for no-action preparation.
Retain native configuration and inspected repository-parent evidence proving
absence, plus the same complete task/trigger/history receipts. Prepare and report
complete empty/known-excluded inventory without rendering a job or fabricating
host baseline/sequence evidence; incomplete collection reports blocked intent.

Read the current ordinary attempt's retained deadline with the supported
read-only reader. Capture its native receipt before preparation, and refuse on
any nonzero exit, capture error, malformed response or binding mismatch:

```bash
python3 "$SKILL/scripts/prepare_cleanup.py" evidence-capture \
  --output "$COLLECTED/session-deadline.native.json" -- \
  happyranch session-deadline "$ACTING_TASK" --org "$ORG" --agent "$AGENT" \
  --session-id "$SESSION_ID" --json
```

Set and export `CLEANUP_SESSION_DEADLINE` to that successful response's
`deadline_at`, after checking its task_id, session_id and agent against this
invocation. The renderer independently repeats this reader, retains
`session-deadline.native.json` in its evidence directory and requires the same
instant before checking remaining budget. A read error, missing/ended session,
wrong task/owner/session/current attempt, absent pre-producer evidence, malformed
or expired deadline stops before job rendering/submission. Never derive the
value from settings, a prior attempt, current time or a guessed duration.

`session_communicate_deadline` is per-attempt evidence in the existing audit
ledger: task/session, unique attempt_id, executor PID, resolved enforced
`timeout_seconds`, `observed_at` and `deadline_at`. It is stamped before the
executor's communicate call and its persistence, so the advertised deadline is
never later than that call's timeout expiry. It does not change recovery
`deadline_at` semantics. Sessions launched before this producer refuse.

Use `tasks --agent "$AGENT" --all-pages --cleanup-census --json` for both the
assigned-task inventory and the candidate runner's repeated peer census. The
opt-in projection returns only task_id, assigned_agent, status, completed_at and
cleanup_marker (the exact recognized first-line marker, otherwise empty).
It preserves complete keyset paging and rejects missing/changed cursors,
duplicate IDs, malformed pages and read errors with nonzero exit. Capture limits
remain 1 MiB; capped receipts are incomplete and cannot grant eligibility.
Default task output is unchanged. The marker keeps the existing peer/prior-run
joins intact; projection alone establishes no eligibility.

## Preparation and observed handoff (THR-259 seq506)

Begin with the packaged `scripts/prepare_cleanup.py`; preparation never grants
Git, scanner or deletion clearance. Use absolute paths and a new empty evidence
directory, retaining the native inventory, complete assigned-task and filtered
trigger-history receipts, measurements, and exact historical exclusions:

```bash
python3 "$SKILL/scripts/prepare_cleanup.py" prepare --inventory "$INVENTORY" \
  --history-exclusions "$HISTORY_EXCLUSIONS" --output-dir "$PREPARED" \
  --max-candidates 40
```

The captured inventory object has `complete: true`, `binding` (the literal
WORKSPACE, PRIMARY, AGENT, ORG, ACTING_TASK, SESSION_ID, CLEANUP_MARKER values),
`repositories_state` (`present` or positively `absent`), `repository_receipts`,
`assigned_task_receipts`, `trigger_history_receipts`, and `candidates`.
Each native receipt retains argv, absolute cwd, integer exit_code, stdout,
stderr and error (null for a successful complete receipt). Collect every page
before claiming completeness; a failed enumeration is never an empty census.
Each candidate retains candidate, containing, kind, allocated_bytes, its native
`listing` task record and `measurement_receipts`. The listing has task_id,
assigned_agent, status and completed_at. This is captured source evidence, not
an authenticated clearance or permission to omit an action-time join.

The history object contains only `complete`, `sources` (absolute path and
sha256 for each exact original history/exclusion artifact) and `excluded_paths`.
Retain the actual prior attempts/outcomes and exclusions in those artifacts;
never replace them with counts. Unknown scope/history prevents an actionable
manifest. Historical containing-tree/cache overlap stays excluded. Obtain the
maintained owner-scoped history through that owner's `task_history.md` and the original
cleanup output referenced there, using supported `happyranch recall --org ORG
TASK --fetch-output` and artifact readers to retrieve retained evidence. Record
each original artifact's literal absolute path and sha256 in `sources`; keep the
original path/outcome/exclusion records, including parked and incomplete attempts.
See [local attempt and publication evidence](#local-attempt-and-publication-evidence).
Never rebind or retry an old attempt, clear exclusions or infer an empty history
from missing records; unavailable maintained history stops preparation.

Before selecting candidates, preparation may retry the acting task's owner
recall once after 300 ms under the runner's exact busy/deadline 503 rule.
Keep both receipts in `preparation.json` under `owner_attempts` on retry.
Only the final reply enters owner and marker validation. Failure leaves
preparation incomplete with no manifest rows.

Only explicit aware timestamp strings are accepted. Z, +00:00 and nonzero
offsets compare as UTC instants; original strings remain in the receipts.
Missing/malformed/naive/changed times and changed task/owner/status refuse.
Inclusive age floors are exactly 604800 seconds for a worktree and 86400 for a
cache, without directory mtime, guessed UTC or rounding. Both existing
candidate passes call the packaged retention helper and retain their gate
reason order. Preparation freezes at most40 by worktree/cache, terminal instant
and literal path before fresh recalls and measurements. Each selected
candidate's fresh recall may retry once after 300 ms under the same exact
three-detail rule as peer tasks. Retain both receipts in that row's
`recall_attempts` on retry. Validate only the final reply. A failed retry
drops the row without refill.

`prepared_nonempty` supplies a useful exact four-key manifest; known unrelated
eligible rows may survive isolated candidate uncertainty with its reasons.
`no_candidates_complete` is exit0 with retained native evidence and no request.
An exhausted uncertain selection or incomplete inventory/history is nonzero
`incomplete`, with no actionable request. No-repo agents retain native
repository-directory/configuration, assigned-task and filtered-history receipts;
PRIMARY may be empty only for this no-action preparation. They need no invented
host baseline or empty action job.

For a separately allocated marked cleanup, render one supported request with
`scripts/observe_cleanup_batch.py job-request --preparation ABS --output ABS
--evidence-dir ABS --deadline-seconds 1200 --candidate-timeout-seconds 180
--max-runtime-seconds 2100`. The evidence directory is new and beneath
workspace `output/ACTING_TASK`. Set CLEANUP_SESSION_DEADLINE to the explicit aware
owner deadline returned by `happyranch session-deadline`; an unavailable
remaining budget refuses. This helper does not discover or extend a session
budget, and a caller-supplied label alone is not authoritative launch evidence.
The wall budget exceeds deadline plus a whole candidate timeout and finite
observation/reaping margin while fitting the fresh remaining owner budget.
Retain the effective TMPDIR. There is no public clock or runner override.

The renderer emits only supported jobs fields, Bash, the current task/session,
one shell-quoted packaged observer command, and optionally an existing relative
cwd_hint. Workspace-root cwd omits the hint. Absolute/traversal/unknown fields,
unsupported values, stale artifacts/bindings and insufficient budgets refuse.
Validate against current supported SubmitBody/_validate_cwd_hint when verifying
source parity. Submit exactly once using `happyranch jobs submit --org ORG
--from-file ABS`, preserving the original request hash and native command,
stdout/stderr/exit. Rejection or unknown transport ends that attempt; do not
change cwd, retry, submit an alternative or refill. The renderer never submits.
Submit repository batch jobs **one at a time**. Submit the next only after the
previous job is terminal. Concurrent batches contend on the census database.

The outer job runs `observe_cleanup_batch.py run` with the frozen manifest and
history. It writes before.json, then admits only the default packaged batch
and candidate runner, then attempts after.json even after a batch failure.
In each phase only the acting task's owner recall gets one retry after 300 ms
under the runner's exact busy/deadline 503 rule above. On retry, retain both
native receipts in order in `owner_attempts` in that phase's JSON. Validate
only the final reply against all owner and marker checks. Any remaining failure
keeps the baseline or postcheck incomplete. The preparation owner check and job
rendering remain single-attempt.

On Linux, readable self UID/GID/PID/namespaces/mountinfo, host-init and one
unstacked proc mount are mandatory; root PID1 namespace read errors remain
diagnostic. On Darwin, real UID/GID/PID, kernel boot UUID and a nonempty strictly
parseable BSD `/sbin/mount` table replace those Linux-specific fields. Mount/Git
commands preserve raw stdout/stderr/exits; Darwin neither requires GNU findmnt
nor emits fabricated procfs/findmnt evidence. Empty, malformed, ambiguous or
unavailable mount tables retain. Both embedded runner mount parsers and recursive
snapshots reject incomplete BSD tables; Linux mountinfo behavior is unchanged.
Runner sibling resolution uses strict stdlib resolution of BASH_SOURCE without
external realpath. These observations do not replace the nested host scanner.
Protected metadata includes workspace .codex/.aws, home .codex/.aws, primary
Git metadata, outputs/memory/artifacts/logs/configuration and skill roots,
symlink/resolved-target identity and longest covering mount. Credential contents
are never read. Positive absence requires a readable inspected ancestor;
unreadable, dangling, capped or ambiguous evidence is an error.

Baseline or before.json write failure invokes no batch. The observer retains
batch.json with native argv, cwd, exit and captured raw streams immediately after
the default batch returns, before fallible post-observation or after.json writes.
sequence.json preserves batch_started, source hashes, binding, write errors,
native batch exit and both batch/postcheck causes. An after.json or final sequence
write failure remains nonzero with unknown postcondition. If sequence.json cannot
be persisted, the single cleanup_sequence_fallback JSON on captured stdout retains
the sequence and both causes; persisted:false means no sequence file is claimed.
Each native stream is capped at1MiB. Preserve that captured fallback alongside the
native job receipt.

JSON writers flush, fsync and close a one-attempt .NAME.pending sibling before
publishing the canonical name with an exclusive hard link; existing canonical or
pending evidence is never replaced. Pending siblings remain evidence, are never
consumed as canonical receipts, and need no unlink for failure safety. This does
not add a directory-fsync/crash-durability guarantee. On observer write failure, report
--sequence must select the exact captured cleanup_sequence_fallback JSON file;
report retains its native batch/source/binding/write causes, blocks even against
success-valued pending bytes, and separately retains admitted-result/pending facts.
A missing canonical sequence also produces blocked intent with an evidence error.
Never substitute the candidate journal for a batch receipt. Batch failure, incomplete
batch, missing/malformed post evidence or protected/context drift stays nonzero
and incomplete even after another phase succeeds. Stop on evidence/report
failure. Concurrent output metadata changes are disclosed; unique reclaimed
physical bytes remain unknown. Retain the exact native journal and authenticate
actual jobs show/output identity, binding, stored command/cwd, timestamps,
terminal status and exit, complete output totals/truncation independently.

## Local attempt and publication evidence

The local evidence ordering is attempt envelope → fresh native gates → canonical
eligibility → first mutation → native terminal outcome → verified fsynced journal
append → canonical reference-only acknowledgement → whole-coverage admission.
After successful attempt binding validation, the runner creates exactly one
`gates.*` directory before any pre-action refusal. An early refusal may leave
that directory empty: its exit-2 receipt is journaled and acknowledged before
the next row is admitted. Missing or duplicate namespaces, including failed
scratch creation, remain publication failures that halt the batch.
The batch journal is the sole ordered outcome ledger. Direct Bash use needs the
same bound manifest/history/journal/evidence sink; stdout alone grants no action.
Cache isolation-directory creation is mutation. Failed rename/rmdir causes and
separate original/cache/directory identity and measurements survive; only positive
restoration/absence/source/status/raw-index proof admits safe refusal. Residue or
uncertainty halts. Git read observations suppress optional index refresh.
Raw index/shared-index preservation compares device/inode/mode/owner/size and
exact bytes; mtime brackets each read but Git's shared-index timestamp touch
is not a byte or inode change.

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

An existing empty attempt namespace or journal also requires enclosing native
recovery proof: failed envelope-directory creation cannot become a fresh run.

Direct Bash requires absolute `WC_MANIFEST`, `WC_HISTORY`, `WC_JOURNAL` and
`WC_EVIDENCE_DIR` under the current `WORKSPACE/output/ACTING_TASK` sink,
beside the existing environment binding. It dispatches the packaged batch for
that exact candidate; `WC_ATTEMPT` is reserved for the batch-to-runner handoff.
The frozen manifest supplies the exact containing path/kind/allocated bytes.
`attempts/<manifest-ordinal>/attempt.json` binds literal argv, current binding,
manifest/history/native source hashes and package identity; `eligible.json`
retains complete bounded native gate inputs and held snapshot/measurements.
`terminal-native.json` retains the original outcome and complete gate/action
inputs; `ack.json` references only the sole journal bytes and evidence identities.
Any orphan, unexpected entry, pending-only publication or failed native input
capture halts. Complete inputs exceeding the existing bounds refuse, never trim.
Eligibility is revalidated against the held source and recursive boundary before
mutation. Source/status/index and positive postconditions remain action gates.

### Compact input collection within existing readers

Use a new task-output collector command, never rewrite original native stdout.
Retain every complete native assigned-task and filtered trigger page/command
separately, with original argv/cwd/times/exits/streams/totals/cursors. Validate
terminal cursors, exact totals, unique owner IDs, repeated stable page evidence
and required peer/history coverage before producing a compact collection receipt.
The compact command's own stdout may project each listing to task_id,
assigned_agent, status and completed_at and required peer/trigger facts, with
original native files and hashes retained as provenance. Its stdout is its own
native receipt; never relabel another CLI's stdout as compact. Include repository
and measurement receipts, binding and complete original history in the WHOLE
inventory byte count (≤16MiB), not only the candidate array. Missing pages,
truncation, changed hashes or unknown history refuse. Hashes alone are not native
coverage. The reader still requires actual argv/cwd/exit/stdout/stderr/error receipt
fields; reference-only receipts are unsupported. If collection cannot meet that
contract, return the exact reader/projection boundary before action. Historical
oversized/incomplete inputs are not repaired or rebound. Frozen launch deadline,
authentic ACTIVE host/job/callback evidence and runtime-loaded provenance remain
separate operational prerequisites; these source changes grant no allocation.

## Delivered procedure (executable control flow)

Execute the bundled Bash program directly; do not copy, source, extract, or
evaluate commands from this Markdown file:

```bash
bash "$SKILL/scripts/run_cleanup_candidate.sh" "$CANDIDATE" "$CONTAINING"
```

Here `$SKILL` is only the caller's path to the installed skill directory used
to locate the runner. Once launched, the runner resolves its own installed
directory from the real path of its script location and uses that directory for
its sibling `scripts/check_path_use.py`; an inherited `$SKILL` never selects a
sibling helper.

`CANDIDATE` is the literal cache or worktree path and `CONTAINING` is its
registered containing worktree (the same path for a whole-worktree candidate).
Direct use dispatches the bound one-journal driver; native runner output remains
in its terminal evidence. These are separate exit contracts:

| Direct wrapper / batch exit | Meaning and output |
| --- | --- |
| `0` | Batch-summary stdout; processed rows may all be refusals, report-only or inventory-only. It does not prove removal. |
| `2` | Invalid input or preflight refusal on stderr; no candidate-removal claim. |
| `3` (or other nonzero) | Evidence/action anomaly, unsafe halt or execution failure; inspect native journal and enclosing observations. |

Derive removal only from verified acknowledged removal rows plus complete
successful enclosing observer evidence, never wrapper exit `0` alone.

| Internal candidate exit | Meaning and output |
| --- | --- |
| `0` | Verified-removal JSON receipt. |
| `2` | Refusal/report-only/inventory-only JSON with no outstanding mutation. |
| `3` | Anomaly or evidence-failure JSON; stop further mutations. |

The candidate operation returns `0` only for a verified removal and `2` only
for a refusal whose final state has no outstanding mutation, established by
positive original-cache,
isolation-absence, source/status/raw-index and measurement proof after any
isolation-directory creation, rename or restoration. Exit `3` is the anomaly
family. A restoration failure before recursive deletion is the distinct
`isolation_anomaly` / `isolation_restore_failed`; once descriptor-rooted
deletion begins, or `git worktree remove` is invoked, every later failure is
`removed_with_anomaly`. Both exit-3 decisions carry the anomaly reason and
measured original, isolated-candidate, isolation-directory-residue, total, and
filesystem accounting. An unavailable residual measurement is explicit (`null`
plus `measurement_error`), never a false zero. An anomaly is never reported as
`refused`, and further batch mutations must halt.

The observed wrapper invokes this existing resumable driver with its default
packaged runner; the following is its command shape, not an alternate unobserved
submission procedure:

```bash
python3 "$SKILL/scripts/run_cleanup_batch.py" \
  --manifest "$MANIFEST" --journal "$JOURNAL" \
  --history-exclusions "$HISTORY" --evidence-dir "$EVIDENCE_DIR" \
  --max-candidates 40 --deadline-seconds 1200 --candidate-timeout-seconds 180
```

Here too `$SKILL` is only the caller's path used to locate the installed batch
driver. The driver and each runner resolve their packaged sibling scripts from
their own locations rather than from that shell variable.

The manifest is a JSON array or JSONL with exactly `candidate`, `containing`,
`kind` (`worktree` or `cache`), and inventory `allocated_bytes`. The driver
orders worktrees first and caches second, largest first within each class with
literal-path tie-breaking. It invokes this runner once per candidate with
literal argv, publishes the attempt envelope, then verifies/fsyncs a terminal
journal row and publishes its acknowledgement after every attempt. Only a
closed-schema exit-2 pre-action receipt (`refused`, `report_only`, or
`inventory_only`) and a closed-schema exit-0 verified-removal receipt permit the
next candidate. Any exit `3`, timeout, signal death, unreceipted nonzero exit,
malformed/missing output, exit/receipt mismatch, runner exception, or other
unclassifiable result is journaled and halts the batch with a nonzero exit. Each
runner owns a new process session; timeout sends SIGTERM then SIGKILL to the
whole process group, reaps the runner, and records whether group survival could
be ruled out before halting. After a completed runner receipt, a successful
`killpg(..., 0)` is checked against a bounded `ps` PGID/state table: positively
observed zombie/dead members (`Z`/`X`) have exited and do not count as surviving
processes. On Linux the table includes threads, so a zombie leader with a
live thread still counts as residue. Reaped or vanished groups also do not count. Any live member,
failed/timed-out/oversized/malformed table, or still-existing group missing
from that table retains the residue halt. Live or unknown residue is stopped
and recorded as `runner_group_residue:<termination-result>`; a valid exit-2
receipt never waives that halt. This classification also applies to the
observer's owned capture groups and to post-termination survival checks.
On command timeout or error the safety helper has 0.5 s for cleanup. Linux
uses child subreaper adoption to kill and reap descendants. On macOS the
helper records existing group members before launch, then snapshots the
command tree before TERM, sends KILL to survivors and checks for live
descendants even after adoption by launchd. Children stay in the caller's
group throughout. After a successful command on Linux, allow up to 0.5 s
within the remaining work deadline for adopted children to exit. Send no
signals on success. Every adopted child must exit cleanly and `waitpid`
must confirm no children remain. Abnormal exit, timeout or uncertainty
refuses the command. The `preserved` work cap is 20 s per pass within the 45 s
native capture. Snapshot and post-action retain 5 s. Shorter caller deadlines
win and exhaustion still refuses with exit 2 (`safety_deadline`). Any live or
unknown residue still halts the batch, including live processes left by
successful commands.

A later reader requires complete enclosing native
observation/sequence and whole-namespace acknowledgement coverage before it
skips a unique, valid terminal row
whose candidate, containing worktree, kind, allocated bytes, and exact argv
match the current manifest. A stale, malformed, unsafe, duplicate, or conflicting
journal row fails closed before any runner starts. Bounds stop only between
candidates: the batch deadline prevents starting a new candidate but never
preempts one already in flight. The separate per-candidate timeout still
terminates that candidate's whole process group, journals the unsafe halt, and
stops the batch with a nonzero exit; such a row remains deliberately
unresumable.

Run each observed wrapper as a durable `happyranch` job bound to the cleanup task's
current ACTIVE task/session, choose a batch/deadline comfortably inside one
session (target at most about 40 minutes), ensure the job wall budget exceeds
the batch deadline plus one full per-candidate timeout, and wait in-session with
`happyranch jobs wait`. The per-candidate runner still submits and authenticates
its own nested host-visible scan job at action time; never replace that scan
with an in-process shortcut. If the session ends mid-batch, later nested job
submissions fail closed without mutation. Preserve the original evidence and
uncertainty for its owner. Recovery can only skip uniquely acknowledged terminal
rows under the unchanged task/session/output binding, with complete successful
enclosing batch, sequence and post-observations. An ended-session or incomplete
attempt is not an actionable continuation manifest. Cross-task recovery needs a
separate design; never weaken or rebind the saved context. An `unknown` scanner
result remains an ordinary fail-closed refusal rather than a batch-wide stop.

## Authorized actions (non-force only)

- **Cache.** Atomically isolate one literal real `node_modules` or `.venv`
  directory inside a same-filesystem private sibling boundary, revalidate its
  inode/tree/owner/device and the protected-set identity against the complete
  action snapshot, then open and recursively remove only that isolated object
  through authenticated no-follow directory descriptors. A replacement before
  descriptor admission refuses without deletion. Descriptor-relative primitive
  support is checked only after the candidate has been moved into private
  isolation: an unsupported platform refuses before recursive deletion only
  when the caller successfully restores the cache. A failed restoration emits
  exit-3 `isolation_anomaly` / `isolation_restore_failed`, measures both the
  original and isolated locations plus isolation-directory residue, and halts
  the batch; it is never a refusal and never emits `removed_cache`. The cache must be
  inside a registered, non-primary linked worktree of your own workspace, and
  removal is allowed only when its
  immediate parent has the accepted lock/manifest, the owning task has been
  terminal past the 24-hour floor, durable preservation/no-open-or-unmerged-PR
  evidence clears, and the exact host-job current-use receipt clears. The
  containing worktree may otherwise be dirty; preserve its source bytes and
  exact Git status and never remove or clean that worktree.
- **Whole worktree.** After seven terminal days, remove one clean registered
  non-primary worktree with exactly:

  ```
  git -C <primary> worktree remove <literal-path>
  ```

  **Never** `--force`. Never use `rm -rf`, a glob, a parent root, or
  `git clean` to remove a worktree. This procedure grants no worktree-prune
  authority or standalone metadata mutation. Cache recursion uses only the
  descriptor-rooted primitive above,
  never `rm -rf` or a later standalone pathname dispatch. A changed or
  reappearing original candidate path, isolation residue, or identity mismatch
  fails stopped and never emits `removed_cache`.

The procedure's JSON action receipt records the literal path, apparent and
allocated bytes before/after, filesystem free space before/after, and the
concurrent/unattributed filesystem delta. Record literal argv and exit status
beside that receipt and perform protected-path postchecks. Stop further
mutations on any action, evidence, or report failure.

Source delivery and witness execution grant no production cleanup, deployment,
restart or activation authority. Separately authorized exact-marker daily/manual
runs retain only the narrow actions and action-time gates above. Historical
rollout and witness outcomes remain in their original task/release evidence,
including failures and uncertainty; this operating procedure does not certify
deployed activation or behavioral verification.

## Reporting

Complete through the normal task contract, creating `output/<task_id>/` with
`inventory.json`, `final-ledger.jsonl`, and `report.md`. Routine scheduled and
exact-marker manual cleanup results remain durable on the existing agent page
through normal task completion/results. Do not create cleanup-report threads or
post routine cleanup results to threads. There is no routine thread reuse obligation. Preserve all historical threads,
messages, associations, results and audits. Explicit founder-requested coordination
and required callbacks remain.

Three supporting indexes accelerate the existing read-only cleanup projection.
They do not backfill history, increment daemon count or grant cleanup authority.

Report actual removed/skipped counts and reasons, measured sizes, allocated and
apparent bytes separately, unknown unique reclaimed bytes, failures, partial
outcomes and independent verification gaps honestly in summary and risks. Never
turn unavailable measurement or an unverified outcome into zero or success.
The durable batch journal is the ordered source for `final-ledger.jsonl`;
preserve each literal argv, timestamps, exit status, native parsed receipt or
malformed raw output, and stop reason/stop facts.

Use `observe_cleanup_batch.py report` with absolute inventory, sequence,
task-projection, result-projection, audit-projection and output-dir paths, plus
--preparation ABS for a prepared no-action manifest with known excluded rows, to
retain publication.json and a current completion-intent.json. These are local
artifacts. Reporting verifies current inventory binding and native receipts.
For nonempty inventory with only known exclusions, it checks the same-bound
preparation against original and copied inventory hashes, manifest/history hashes,
original history sources, owner receipt and independently reconstructed excluded
rows at the retained observation time. A state string alone supplies no proof.
A verified empty manifest retains the nonempty inventory and all exclusion/peer/
history receipts, emits no request and needs no invented batch baseline. Changed,
mismatched, uncertain or missing preparation evidence stays incomplete.
Result admission/terminal-pending is a separate retained fact: missing/incomplete
inventory, failed baseline, missing/failed postcheck or sequence/write failure
still produces blocked intent and nonzero exit despite an admitted result.
Complete-evidence pending remains useful local evidence, never a sent callback.
A failed executor/lifecycle or absent canonical output publication
overrides a local success payload or persisted result ID. While the genuine
session is still alive, an admitted result can honestly be terminal-pending;
that is not proof of callback failure. Original callback command/HTTP/CLI exit
or full executor error remains missing until native evidence exists. Never
replay a callback or rewrite historical results. The report helper never sends
one. Final callback stdout/exit belongs to the native session receipt and
later supported parent reads; no action follows the final callback to inspect it.

Use the normal task-owner or subtask summary protocol and submit
`happyranch report-completion --org <slug> --from-file <ABSOLUTE_PAYLOAD_PATH>`
with the current session binding as the final action. Artifact writing alone is
not completion. Truthful anomalies and required escalations remain.


## Root task Pause outcomes

A held/deferred task is unfinished, not terminal/orphan evidence. Preserve its worktree and original owner. Terminal lifecycle alone cannot discharge possible-launch, host/tree or cleanup ACTION uncertainty; use the existing authoritative evidence and non-force contract. Pause does not change scheduler/selector eligibility or authorize reclamation. Real admitted cleanup runs under its existing owner after commitment; interrupted ACTION stays unknown and must not be replayed.

Frozen Mac daemon cleanup helpers enter the fixed hidden `--cleanup-helper`
dispatch (`disk-sweep`, `worktree-safety`, `check-path-use`) before daemon startup.
The same closed entry also supports `repository-git`/`repository-reader` in both
frozen daemon and CLI; source repository children retain Python `-I` script argv.
Source helper argv stays Python `-m`/script-based. The sweep revision hashes
loader code (`code-sha256:`), with no loose-source requirement or fabricated
fallback; unavailable code prevents worker launch. This grants agents no new
cleanup authority. The root owner still retains unavailable scanner evidence;
Darwin process-use observations and strict BSD mount parsing are described above;
Scratch report routing is described above; frozen-app acceptance remains separate.

## Separate runtime root-terminal owner

See the maintained [forward-only terminal-task worktree contract](../../../../docs/agent-guides/orchestrator-contracts.md#forward-only-terminal-task-worktrees).
Source wiring alone does not establish deployed activation.

This manual/daily procedure keeps its marker, age, ordinal, peer/history,
authenticated host-job scanner and cache gates. Its Git preservation,
recursive snapshot and protected post-action identities call the same bundled
`worktree_safety.py` as the runtime root owner. Owning live-branch contradiction
refuses before fresh default or squash/merged-PR fallback. Recursive enumeration
and capture are bounded; unknown evidence retains.

Only a newly committed structural root in completed/failed/cancelled/superseded
can reconsider its parent tree after teardown, including NULL-parent workflow
tasks. Revisit/supersession links protect, never enroll other families. Child
recorded deferral is advisory only at that root pass, without result/history
rewrites. Dirty/local-only/open/active/held/successor-used/protected/unknown paths
retain. This skill does not authorize agents to invoke a root pass manually or
rescan already-terminal roots.

Root admission uses bounded raw task audit under the existing lock and a stable
committed start INTEGER id; replay/missing finish never retries. One owner batch
shares 10s work (0.5s DB,50ms lock admissions),1s report and1s owned-group reap;
16 events/256 nodes/depth64/page64/16 attempts,5s clipped candidate ceiling,
200000 recursive/pending entries,1MiB capture and256KiB receipts. The 12s target
is conditional on ordinary synchronous SQLite/storage/kernel I/O. Incomplete
membership/protection means zero removal with exact frontier/unknown total;
action caps name all remainder. Non-force success requires absence,
unregistration, preserved branch and protected identities. Possibly partial
post-action/report anomaly halts later mutation. Terminal/results/history/report
survive refusal/failure. No queue, retry, detached action, extra schedule,
cache-only root action, deployment or historical authority is added.

C3 writer disposition follows the actual authority/profile interval through
native naming reconciliation and explicit leading validation. Stale rename or
prompt CAS may settle only after successful native rollback/reconciliation;
unfenced status alone proves nothing. Caught reconciliation/publication/clone
failure, cancellation and partial effects retain unknown ownership. Skill scratch
cleanup requires no-follow lstat ENOENT; surviving entries, inspection errors and
prior uncertainty stay unknown. Cleanup causes are retained; existing unknown
history is never cleared. These are source accounting rules, not behavioral
verification or new execution/activation authority.


Native job admission preserves automatic execution: omitted/false
review_required executes through native owner checks; true refuses before allocation,
legacy true pending is inert, and /run remains a tombstone. Authenticated later
prerequisite loss rechecks native causal task ownership in the Pause transaction
before its failed-before-launch CAS, audit/journal COMMIT and genuine wake. Only
that exact completed no-launch refusal may settle; partial scratch/environment,
output or process effects and earlier uncertainty remain in producer history.
Naming keeps INSTALL-only N-SAC-1 structural admission and actual install-diagnostic
provenance alongside SAME native disposition, rollback and reconciliation rules;
no removed whole-release naming fingerprint is restored.

The separate nightly worker's native-writer/hold and uncertainty contract is
maintained in the nightly disk sweeper spec linked above. Source accounting
never grants live cleanup, migration, recovery or deployment authority. Retain
original failures and unverified outcomes in their owner-scoped evidence.
