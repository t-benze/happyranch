# Agent Executors And Permissions

## Org secrets

New task/subtask, thread (including a fresh process resuming a provider session),
wake, schedule and dream processes receive their org's secrets through the shared
launch environment. The framing lists variable names only. Never print, echo,
log or commit their values. Running processes and their descendants keep copies
through replace/delete; provider-side revocation is separate. Standalone local
jobs get no additional org-store injection; inherited environment is no isolation
promise. remote_jobs has no shipping execution path. The shared OS account is
the trust boundary. See the [backend contract](org-secrets.md).

## Task temporary storage (THR-307 seq430)

Task launches already prepare `<workspace>/.happyranch/task-tmp/<task_id>/` and
set `TMPDIR`, `TMP`, and `TEMP` through `apply_task_scratch_environment`.
Claude, Codex, opencode and pi use `_callee_env` for both ordinary and supervised
launches; custom adapters use it for both paths too. Task-owned jobs prepare
the same root and apply the same environment before launch. No launcher rebuild
is needed. Thread invocations without a task binding keep the default environment;
there is no new per-invocation directory or cleanup.

Use `"${TMPDIR:-/tmp}/payload.json"` for disposable shell payloads, and expand
the variable to an absolute path before using a file tool. The fallback also
works in thread turns with `TMPDIR` unset. Put browser profiles and Postgres or
other database data under `$TMPDIR`. Unix socket paths have an approximately
107-byte limit, including the socket filename: if the full path would exceed
about 100 bytes, keep data in task scratch and use a short, private socket-only
directory such as `/tmp/hr-<task>-s`, only when the task permits that path.
Create it exclusively with mode 0700; refuse an existing entry or symlink.
This fallback grants no shared-temp cleanup authority. Tools that hard-code
`/tmp` can still escape the environment convention; the nightly report's
`system_tmp` section provides bounded, read-only visibility.

## Thread invite credentials (THR-362 slice 1)

Founder-approved thread guest seats introduce the `hrinv_` invite-code class:
128 random bits encoded as base32, SHA-256 only at rest, valid ten minutes and
single-use for one join. Founder loopback routes create/replace unused
codes and revoke seats, using the existing master bearer and human-only gate.
Codes return once in the invite prompt, never in detail reads or audit.
Seat lifetime is fixed at invite (1h/24h(default)/7d); revoke, lapse, expiry and
archive clear hashes. No existing route accepts an invite or guest credential.
Slice 2 exchanges `(thread_id, guest_id, invite_code)` for a `hrguest_`
credential (32 random bytes, SHA-256 only at rest), one seat/thread, fixed
invite-time lifetime. Only the loopback JSON MCP route accepts it as a tool
argument; master/other credentials and Authorization headers are refused there.
Read/post/wait/upload/fetch recheck expiry/revoke; restart preserves the digest.
Setup writes no secret and never edits founder ~/.codex. Slice 3's out/in paths
are on the daemon machine inside the app project, never a remote transfer path.
Post attachment authorization shares the arrival transaction; fetch grants only
other-message files within this seat's read scope, including linked available
shared artifacts, never lookup by artifact name. Guests cannot publish artifacts.
The founder product conversation run passed via SSH tunnel; same-machine seat
file access remains unproven. No executor or allow rule changes.
Only the founder invites: this remains an instruction/audited action under
decision 16, since possession of the shared local bearer does not prove a human.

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
retain their no-effect disposition.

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
stopped at 20 seconds to reserve proof/recording time. The ten-second tail covers
up to 2.25 seconds of kill/exit capture, ONE database stall of up to five seconds
at any command or closing step (the in-process lock or SQLite writer lock),
up to .5 seconds of SQLite admission margin, and 2.25 seconds for remaining records. This
permits launch with complete original proof and incomplete repositories false.
A ten-second-or-longer command-end stall or an unproven end still refuses;
intermediate or repeated stalls close only with complete original proof.
Current path/config/transport are revalidated between phases.
Manual Git, hooks, other hosts and arbitrary same-UID writers do not cooperate;
last-window/ABA, OS cleanup and persistence timing limits remain.

Every Git child, including admission/control probes, uses the existing configured
healthy HostSessionSupervisor and opaque backend lifecycle. Refresh admits
`KILLS_TREE_GUARANTEED=GUARANTEED` (Linux unchanged), or exclusively the
`macos-process-group` backend with `KILLS_TREE_BEST_EFFORT=BEST_EFFORT`.
Unhealthy, passthrough, unknown best-effort backends and missing capability
remain pre-child stale refusals. Darwin accepts the residual risk that a Git
descendant leaving both the process group and identity-safe descendant census
(for example setsid plus reparenting) may go undetected. Detected survivors or
uncertain/unavailable census still refuse positive refresh and latch uncertainty.
See the canonical [runtime lifecycle contract](contracts/runtime-lifecycle.md)
for the bounded Git operations and shared Linux/Darwin concurrency contract.
There is no uncontained fallback,
synthetic executor session or TaskInvocation.started observation for Git. The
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

The four async runner entrypoints retain a private org lifetime through native
finish (including failure), beyond the refresh Future. Org unload refuses active
runners and fences detached instances against late starts. Runtime registration
(including the same root) and /runtime/use preflight ALL old orgs for tasks,
runners before any close or registration/activation effect.
Shutdown refuses runtime replacement before construction; idle replacement closes
and fences every retired instance before publishing new OrgStates. A busy later
org leaves earlier orgs open, with busy refusals mapped to409. Shutdown stops runner
and attachment admission, then joins cancelled workers and native finish before
DB close; repeated cancellation during that join cannot skip it. No timeout
establishes quiescence, and failed persistence retains native uncertainty.
Existing retry/recovery IDs, frozen budgets,
INTEGER callbacks and authority-v2 are preserved. Existing lifecycle schemas/journals,
historical bytes and retry policy stay unchanged; the bounded repository audit
append above supplies no generic clearance writer. Behavior UNEXECUTED.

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
check. The nightly disk sweeper retains its separate native hold gate.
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


## Founder-managed Default (THR296)


The generated task-completion section refers to the canonical start-task skill
for task-owner decision scope. Ordinary worker roots may use only their
server-authorized `done`, self-only `delegate` or `escalate` decisions;
delegated leaves return plain completions. An attempted non-root founder
escalation fails the child and wakes its parent.
Manager-only operations remain restricted. This wording does not grant powers
or change callback identity, ordering, schemas or materialization algorithms.

Historical retired offline utility behavior: maintenance rejected unexpected
generated permission/skill grants before mutation; it did not change the native
permission/materializer algorithms.
Generated/global fault cuts name only checked finite paths. The paired observer
refuses unsupported descriptor transfers or lost receipts; it is not an executor
enforcement mechanism or a positive M inhibition certificate.

Historical retired offline transfer: moving consultant_head and consultant_codex
changed their roster membership and demoted the former manager. Canonical names,
providers, workspaces, runtime/provider memory, Git registrations and history
remained in place.

An attached legacy pending bootstrap manager has no executable active definition
or current manager-policy eligibility; use the
[offline promotion procedure](../operations/legacy-agent-promotion.md).
The historical hosted Codex smoke staged that pending definition before attachment,
then used authenticated approval and the genuine callback/launch witness. That
retired approval path is not a current creation procedure.
Founder is not an executor. Ordinary workers keep self-only delegation
and acquire no manager/admin/policy/template powers. Existing supported
materializers refresh declared generated instructions/skill links; their
permission and authentication algorithms are unchanged.

Historical retired offline utility behavior: the bounded operator used the
task/thread/wake/dream/schedule/bootstrap union materializer
for both workers and its normal package/both-root integrity validator, then
flushed the verified output before readiness. Operator migration cleared both
agents' provider resume IDs/watermarks using the native atomic reset/audit
helper, while preserving thread delivery and breaker continuity.

> Test-policy update (THR-291 seq40): former Python unit tests and unit-only
> fixtures referenced in historical implementation evidence below are retired.
> THR-291 seq69: merge CI/default/all/pre-push are lint/static only; normal hooks
> remain enabled. Daily E2E at19:00UTC is separate; THR291seq247 additionally
> allocates ONE reviewed main-only dispatch under TASK-11897. This entry grants
> no standing execution authority; actual health remains separately observed.
> Retained platform/callback sources are not automatic merge gates. See
> [coverage gaps](../operations/python-test-reset.md) and [current lanes](../operations/local-ci.md).

## Naming v1 core, API and routing source

Names confer no executor permission, task ownership, role or session authority.
The A internal service changes only registry claims/revision and an atomic audit.
Canonical IDs continue to bind launch/callback principals, provider configuration
and workspace paths. The owner-bound `_worker` default/address is separate from
strict editable grammar. The bounded API uses the existing operator trust surface.

The bounded API reuses existing bearer/operator trust. The human helper checks
the shared bearer only; it does not cryptographically prove a person. Naming's
local raw guard rejects task/session/agent/composer/speaker/thread/invocation
binding-key presence in body/query, even null/partial/malformed, before strict
rename decoding. A descriptive founder or label header cannot override denial.
No auth.py, credentials, permission generation or shared helper consumer changes.
Read resolution cannot authorize an actor; founder kind remains human only and
never becomes a task agent, team participant or executor. Public API source is
present, including CLI/prompt and provider-aware UI/type consumers. Behavioral
acceptance remains separate from label presentation and frontend mock evidence.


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


## Bundled skill sources and canonical delivery

Release-owned instructions and supporting assets live in
`runtime/skills/bundled/`. `runtime/skills/system_contracts.py` owns the context
predicates; the managed catalog and eligibility resolver retain their independent
policy checks. Ordinary prompts advertise eligible skills, not developer docs.
Skills teach the existing workflows; required runtime checks belong at the
implemented admission, callback, or transition boundary.

`workspace_adapters.py` resolves sources and constructs the full system-contract
union before canonical publication. `canonical_store.py` hashes relative member
paths and bytes, so a source-directory relocation alone does not change package
identity. The pre-launch/retry validators check the declared member bytes and
relative links in both `.claude/skills` and `.agents/skills`. Context union never
withdraws another context's system-contract link; managed/custom policies remain
withdrawable. A tombstone committed during selection excludes the skill at the
publication barrier; it does not recall already-running work. Canonical-store,
production-boundary, and materialization tests own these guarantees.

Package identity, source copying and tree verification share one bytecode
exclusion: any relative path component exactly `__pycache__`, or a filename
ending in `.pyc` or `.pyo`. Other names, including `foo.pyc.txt` and `pycache/`,
remain content. Manifest verification ignores undeclared bytecode extras;
explicitly declared B2 members still require their declared SHA-256 bytes.
The manifest-derived tree hash excludes bytecode after verifying those bytes.
Every executor launch environment sets `PYTHONDONTWRITEBYTECODE=1`, including
when the daemon inherited a different value. Files retain cosmetic `0444`
hardening and directories retain `0755`; neither is a same-UID security boundary.

Bytecode-free trees keep the previous sorted relative-name/NUL/bytes/NUL SHA-256
identity exactly. Bytecode added to an existing package is ignored by tree
verification and does not cause content corruption. If source bytecode was
previously included in the identity, the next materialization selects a new
bytecode-free hash path and reconciles both workspace links. The old path is
left untouched and becomes unused once no links or active sessions refer to it;
there is no upgrade-time deletion or mass corruption scan. In-flight callers
holding an old bytecode-inclusive expected hash must rematerialize with current
source selection; that obsolete expected hash is not accepted as a clean hash.

Custom-skill selection captures all selected rows and eligibility rules in one
Database-owned coherent read view, releasing it before artifact reads, hashing
and package construction. The builder refuses a pre-existing caller transaction
before those effects and again before each outcome writer; it never commits or
rolls back that caller's work. Each final version/purge check and successful
materialization INSERT share one explicit owned transaction under the Database
RLock. A spec is returned only after that transaction commits. Artifact/build
failures still omit the affected skill and record its bound failure when possible;
storage failures propagate even if a failed outcome can be recorded. Existing
native failed-cleanup retention remains in force after possible package effects.
The INSERT-only custom service gains no commit authority. Final publication takes
the org barrier before its synchronized read, releases DB ownership before both
root repairs, and keeps the barrier through those repairs. No DB lock spans
package/filesystem work, barrier acquisition or native cleanup arbitration.

System Assistant is retired (THR-294). Its HTTP/WebSocket routes, CLI commands,
settings, dock and Cmd/Ctrl-K binding are removed. Existing assistant config,
conversations, workspace files and skill links remain inert and are not cleaned
or migrated. Provider conversation roles and ordinary org-agent capabilities
remain supported. The reserved `system_assistant` workspace name stays excluded
from the org-agent YAML migration, preventing legacy YAML reads or sentinel
writes. Historical database, audit and token records remain readable.

The daemon and executor share one OS identity. Integrity checks detect mismatches
and refuse launches; they do not provide OS isolation or close same-UID TOCTOU
windows. Existing corrupt packages are never rebuilt automatically. Manual
recovery requires authoritative artifact re-sync first; valid byte integrity is
required before repairing links. macOS/Linux are supported; other platforms fail
closed. Relocation preserves historical packages, ledgers, and links.

**Supported host contract:** macOS (darwin) and native Linux use the same
same-owner POSIX adapter: relative symlinks, same-directory ``os.replace``,
cosmetic chmod hardening, and direct ``subprocess.Popen`` launch. Linux hosts
must provide those filesystem/process semantics; missing primitives fail
through the existing named refusal paths. Containers and network filesystems
are supported only when they preserve those semantics. Windows and unknown
platforms have no fallback. See the current Linux design in
``docs/specs/2026-08-22-linux-canonical-store-design.md``.

**THR-095 (founder ruling option B):** The executor is declared in the
**org/agents/<name>.md frontmatter** (``AgentDef.executor``) — the single
authoritative store. The workspace ``agent.yaml`` is no longer read or
written for executor resolution. The executor is resolved against the
**executor registry** — capability-registered, not name-listed (THR-052).
Four **built-in** profiles ship with the runtime; approved custom-adapter
profiles are bound in the machine-global runtime store (THR-107 — see below).

Machine-global profile mutations use the U2B same-host cooperative coordinator.
Each supported adapter/profile writer takes a stable owner-only per-profile
file lease, pre-fences only orgs with consumers of that profile, commits through
the existing durable-first writer, and republishes each org only after its full
profile dependency closure is coherent, including the existing central
approved/current custom-adapter eligibility check. The lock order is profile
lease before org publication lease before existing writer locks; the shared
`executor_profiles.yaml` mutation lock is the innermost leaf and covers only
read/merge/atomic-replace. Multiple agents using one profile remain distinct
consumer rows; removing one cannot erase another. Retained legacy pending records
have no active requirement. Each lifecycle canonical segment acquires source
and target profile leases before the org publisher gate, maintains the exact
consumer relation, and restores the prior profile mirrors on pre-commit failure.
These leases release before publication discovery and awaited workspace work.
Publication compares the dependency projection with the canonical active roster;
an absent row cannot silently authorize a ready empty closure. Profile contenders
refuse an unfinished ordinary canonical batch before their global operation claim;
a later healthy publication/recovery permits the next action. A removed profile leaves its
remaining consumers unbound and their org fenced. An explicit valid same-profile
register/reconnect (including direct-connect projection), or an explicit consumer
move to another executor, may adopt a complete same-profile remove operation in
`forward_recovery_required`. Adoption preserves its operation ID, kind, captured
members, target generation and coordinator invocation and resumes that invocation's
existing prepared publication bindings. Invalid requests retain the old operation
and fence; other operation states/kinds, unrelated consumers and invocations spanning
other profiles remain refused. A valid individual move may succeed while remaining
consumers are unbound: the whole captured closure stays fenced until coherent,
then `_finalize` publishes the current canonical roster and terminalizes the old
operation. Same-profile reconnect finalizes immediately when it restores coherence.
An incoherent closure logs a warning with org, profile, operation and dependency
identities/states/generations. Independent startup/native ownership holds still apply.
At cold startup, an unknown native writer from `profile:remove_runtime_executor_profile`
or `profile:remove_adapter_entry`, with empty agents/teams and absent from the
mounted owner's live reservations, does not itself latch a hold when the local
active journal is that same forward remove invocation's prepared profile-coordinator
journal. Coordinator reconciliation additionally requires the complete same-profile
group, every captured mirror in `forward_recovery_required`, and valid original
publication bindings. Recovery may retain its fence for unbound consumers; startup
defers synchronization of that component to the explicit rebind. After finalization,
both startup callers also accept no active journal and exactly one installed
(`cache_installed`) journal in the namespace whose invocation equals exactly
`profile-coordinator:<coordinator_invocation>` for the single `published` remove.
Later ordinary installed journals preserve this evidence; a missing or duplicate
matching journal keeps holding. The org must have exactly one remove operation
in total. The specific writer's validated ACTIVE and UNKNOWN records, in audit
ID order, must be the entire history of both remove publishers, with timezone-aware
timestamps strictly bracketing operation creation. Another attempt, including
settled or operation-less native history, duplicate/missing evidence, tied/invalid
timestamps or a non-bracketing interval keeps holding. Finalized history needs no
rebind adoption or deferred synchronization because no prepared fence remains. The
native record stays unknown:
no settlement is inferred. Other unsettled writers, unavailable
native ownership, active ordinary or mismatched journals, mixed-profile invocations and
partially forward groups retain their startup holds.
Live contention returns `profile_coordinator_busy`; process death
releases the kernel lease and startup resumes the durable operation exactly
once. Existing admitted work is not killed, and U2B adds no workflow admission
or activation surface.

Approval passes its selected intended profile, or its empty target selection,
into the existing serialized adapter writer. Before approval, idempotent
return or binding, the durable target must still match. A supported submission
that changes it causes the existing 409 `profile_consumer_changed` conflict
without adapter/profile mutation; a fresh request reselects only after stale
ownership releases. Stable known-target contention remains 409
`profile_coordinator_busy`, and ordinary no-target approval creates no profile.
The adapter writer never acquires a new profile lease.

Prompt-only founder saves reuse the registered profile's text renderer: Claude's instruction renderer for the Claude adapter, the shared Codex renderer for Codex/Pi, and the OpenCode renderer for its adapter. They update regular `AGENTS.md` plus raw `CLAUDE.md -> AGENTS.md` without invoking permission/settings/skills bootstrap. Existing safe pair conversion preserves original files and never writes through external instruction links; unsafe/unreadable inputs refuse. A cancelled prompt request finishes its started renderer and terminal reconciliation under the writer gate before cancellation propagates. Disconnected init streams drain their started worker before releasing that gate. Saving without a workspace persists canonical content only; explicit init later delivers it. Launch pair validation remains read-only and refuses incomplete pairs; a preceding prompt-only refresh updates an already canonical pair on every session spawn. Disk preparation and a resume ID do not prove provider adoption. Founder THR-280 seq21 waives only C16 empirical genuine-provider adoption, including retained sessions and finite genuine Codex recovery episodes: FOUNDER-WAIVED / NOT EXECUTED, never PASS. All four adapters' launch/resume, full/delta/hole/fallback and finite callback-recovery input transport/orchestration remains required; deterministic stubs do not establish model adoption, and THR-211 seq371 forbids real test-generated provider sessions in every venue.

Both adapter registration entry points (`register_adapter` and
`submit_adapter`), approval/bind/removal, executor-profile removal,
direct-connect projection/retry, active Founder creation and manager enrollment, manager
revision-CAS executor update, dedicated executor update, explicit termination,
whole-definition repo/model writes, paired profile reads, and daemon startup participate at their existing mutation/read
boundaries. Conformance probes finish before profile leases. A direct-connect
projection left durably `planned` by pre-mutation contention is retried by a
later commit call or the production sweep; it is not treated as a terminal
successful response. Route and sweep contenders serialize on the profile lease
and re-read that durable row before creating the U1A operation/fence, so a
terminal loser performs no adapter/profile mutation or second publication.
Dynamic org attachment takes all canonically ordered referenced profile leases
through dependency synchronization and shared-map insertion. Readiness reopens
only when each org-local profile digest equals the current global digest.

A genuinely fresh org with no agents and a classified empty reviewer setting
publishes an ordinary coherent authority snapshot and attaches through normal
profile synchronization. No implicit reviewer identity or reviewer-error-based
empty-skeleton exemption is required. Default-team normalization and existing
operation, dependency, native-writer, lease and revision checks still apply;
empty files cannot discharge retained publication ownership. See the maintained
[empty-org contract](contracts/document-workflows.md).

**Built-in profiles:**

| Executor | Bootstrap doc | Skills dir | Permission surface |
| --- | --- | --- | --- |
| `claude` | `AGENTS.md` + `CLAUDE.md` → `AGENTS.md` | `.claude/skills/` | `permissions.allow` in `.claude/settings.json` and `--allowedTools` |
| `codex` | `AGENTS.md` + `CLAUDE.md` → `AGENTS.md` | `.agents/skills/` | sandbox flags on CLI |
| `opencode` | `AGENTS.md` + `CLAUDE.md` → `AGENTS.md` | `.agents/skills/` | `opencode.json` `permission.bash` map |
| `pi` | `AGENTS.md` + `CLAUDE.md` → `AGENTS.md` | `.agents/skills/` | no HappyRanch-managed sandbox |

**Canonical instruction pair (THR-262 Slice B).** Every built-in generated
workspace holds one regular `AGENTS.md` plus the raw relative symlink
`CLAUDE.md -> AGENTS.md` (same directory). Conversion is non-destructive:
both paths are classified without following links, every required
collision-safe preservation copy is written and verified before either path
is mutated, and an external target is never written through. Session launch
first refuses every incomplete/non-canonical pair without repairing it, with an
actionable
`happyranch init-agent <agent>` and no executor launch; the operator
`init-agent` retry completes the pair or stops on a named preserved conflict
and is idempotent. There is no persistent journal, scheduler, durable receipt
or automatic reopen recovery; a caught in-process conversion failure restores
the exact prior state, while abrupt process death leaves the actual on-disk
state and preservation copies for the explicit retry.

**Session instruction freshness (THR-366 PR-A).** Task (including recovery),
thread (fresh/resumed/fallback/nudge), wake, schedule and dream preparation
refreshes the canonical prompt from the invocation's current AgentDef snapshot
and registered workspace adapter before skill materialization, integrity/readiness
checks and launch. Bootstrap and executor switch are management operations,
not extra session paths. The pair must already be canonical: a read-only check
runs before rendering, so missing files, foreign links and broken workspaces
still require explicit init. The existing task pair/refusal and profile marker
checks remain in place after refresh. Render or publication failure refuses launch
through the producer's existing failure path. Dreams keep the detailed diagnostic
only at refresh time. For both instruction and skill failures, the dream row and
audit record only `materialization_failed`.
Matching bytes preserve both file and link mtimes. Changed bytes use the
existing preservation-copy and same-directory atomic replace writer.

The process-local workspace RLock serializes the instruction writer's complete
publication/compensation step with other local instruction writers (including
manage-agent). Same-snapshot writers render the same bytes; different accepted
snapshots can leave the last complete render on disk, and the next spawn renders
its selected current snapshot again. This is not a canonical-agent revision CAS,
a cross-process fence or proof that an already running provider adopted new text.
No new rollback-owned path is introduced in agents.py: AGENTS.md/CLAUDE.md are
already declared; preservation/temp siblings keep their existing ownership rules.
Settings, permission files, persistent memory/index/history initialization and
skill materialization keep their existing owners; prompt refresh does not run
`ensure_workspace_ready` or regenerate settings.json/opencode.json.

### Per-agent model pinning

**Per-agent model selection (THR-067):** Each built-in profile carries a verified `model_arg` — the CLI flag the executor uses when the agent has a model set:

| Executor | CLI flag | Verified syntax |
| --- | --- | --- |
| `claude` | `--model` | `--model <id>` (claude --help, 2026-07-04) |
| `codex` | `-m` | `-m <MODEL>` (codex --help, 2026-07-04) |
| `opencode` | `-m` | `-m <provider/model>` (opencode --help, 2026-07-04) |
| `pi` | `--model` | `--model <pattern>` (pi --help, 2026-07-04) |

When `model` is **unset** (the default for all existing agents), the executor launches with no model flag — each CLI uses its own default model. When `model` is **set** (via `happyranch set-model` or the agents route), the profile's `model_arg` template is substituted and injected as additive cmd elements after the binary, before permission flags. The model args never modify or reorder existing permission-bearing argv lines.

**Model shapes (THR-422).** The shared `validate_reasoning_selection` checks a
coarse shape even without effort. It covers task submission, thread dispatch,
delegate/fanout/then selections, workflows, saved task overrides at launch, and
set-model/manage-agent pinned-model saves through their existing calls. It does
not maintain a model catalog or check native model/account availability.

| Built-in | Accepted model shape |
| --- | --- |
| `claude` | Aliases `default`, `best`, `opusplan`, `sonnet`, `opus`, `haiku`, `fable`; `claude-...` IDs (including Vertex `@` versions); optional region + `anthropic.claude-...` Bedrock IDs or inference-profile ARNs; optional `[1m]` suffix |
| `codex` | `gpt-...`, `chatgpt-...`, `codex-...`, or `o` + digits with an optional `-...` suffix; alphanumeric/dot/underscore/hyphen ID characters |
| `opencode` | Nonempty `provider/model` components, optional further model path components and one nonempty `#variant`; no whitespace, control or format characters |
| `pi` | One nonempty token without whitespace, control or format characters; bare IDs, provider/IDs, fuzzy/glob patterns and `:thinking` syntax remain possible |

Exact fullmatch expressions live in the built-in adapter catalog. An unset
model is not shape-checked. Custom executors retain their own declared model
contract. A model-shape refusal uses the existing `invalid_task_selection`
reason/executor/valid_options envelope; handoff feedback names the offending
leg before any child allocation. Launch re-check refuses a stale saved override
with `saved model no longer valid for this agent` before executor construction.
Effort validation, retry predicates and audit payload shapes are unchanged.

**Escape hatch:** add unusual/new names to optional daemon configuration
`builtin_model_aliases`, mapping a built-in executor to exact, case-sensitive
model strings. For example, in the existing `<daemon-home>/config.yaml`:

```yaml
builtin_model_aliases:
  codex: [private-next]
  claude: [my-foundry-deployment]
```

The existing environment settings surface also accepts
`HAPPYRANCH_BUILTIN_MODEL_ALIASES='{"codex":["private-next"]}'` and takes precedence
over YAML. These ordinary settings load with the daemon; no new required config
or schema is introduced. Exact names extend only that built-in's shape check;
the literal model argument is preserved and existing effort/composition rules
still apply. This uses the established operator configuration surface so new
gateway/local deployment names need no code release. Adding an alias does not
establish that the selected native CLI/provider supports it.

#### Model provider

A per-agent provider selects a model backend within the registered executor.
Default leaves the native selection alone. Clearing the provider leaves any
qualified model in effect. Configure access outside HappyRanch first. Successful
validation checks syntax and the process request only. The CLI, account,
deployment and managed policy determine availability and actual routing.

| CLI | Model provider | Model | Reasoning effort | What the child requests |
| --- | --- | --- | --- | --- |
| [Pi 1.10.0](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/cli.md) | `deepseek` | `deepseek-flash` | `high` | `--provider deepseek --model deepseek-flash --thinking high` |
| Pi (namespaced model ID) | `sail` | `zai-org/GLM-5.3` | `high` | `--provider sail --model zai-org/GLM-5.3 --thinking high` |
| [OpenCode 2.0.12](https://opencode.ai/docs/models/) | `openrouter` | `openrouter/anthropic/claude-sonnet-5` | `high` | `-m openrouter/anthropic/claude-sonnet-5#high` in the same standalone workspace |
| [Codex 0.179.0](https://developers.openai.com/codex/config-reference/) | `lab_a` | optional `gpt-5` | optional | `-c 'model_provider="lab_a"'` on exec and resume. Use a configured ID. Managed requirements can override it. Work Cloud managed local access does not support this option. |
| [Claude Code 2.1.353](https://code.claude.com/docs/en/third-party-integrations) | `vertex` | optional `sonnet` | optional | Only the child gets `CLAUDE_CODE_USE_VERTEX=1` with the five other switches empty. |

For the first three, use a 1–64 character ASCII ID beginning with a letter or
digit and continuing with letters, digits, dots, hyphens or underscores.
An explicit provider limits the authored model to 512 UTF-8 bytes. Pi and
OpenCode require a model. Pi sends the provider separately and keeps model
namespaces such as `zai-org/GLM-5.3` intact. A leading `sail/` is optional
when the provider is `sail`; HappyRanch removes it once at launch. Repeated
leading provider prefixes or case-only matches are invalid. Pi also accepts
`deepseek/deepseek-flash:high` and sends one thinking flag. Pi can match models
fuzzily. For OpenCode, give a bare ID or qualify it once with the identical
provider. Use `provider/vendor/model` for nested IDs. A recognized Pi suffix
or OpenCode variant must agree with explicit effort.

Claude accepts one of `bedrock`, `mantle`, `vertex`, `foundry`, `anthropicAws`
or `anthropicGoogleCloud`. Use an unversioned `anthropic.` model with Mantle
or leave Model blank. Foundry may require an exact configured deployment alias.
Default inherits existing routing including dual mode. Host management blocks
explicit selection. Native settings can also affect routing and
[allowedProviders](https://code.claude.com/docs/en/settings-reference#allowedproviders)
continues to apply. No selection changes global settings, permissions or
the executor used for throttling.

Changing or clearing Model provider can prevent an outstanding Codex
completion recovery. The original clean return records the exact requested
provider, including Default. The runtime checks that selection again at
launch. If it cannot prove a match, it refuses the continuation. A later
settings change cannot authorize replay of a spent recovery.

**THR-095:** Model is declared in the **org/agents/<name>.md frontmatter**
(``AgentDef.model``) — the single authoritative store. The workspace
``agent.yaml`` is no longer read or written for model resolution. The
``happyranch set-model`` command writes exclusively to the ``.md`` frontmatter.

Custom profiles preserve legacy input-v1 `model:null` by default. An ordinary adapter update can explicitly declare input-v2 model/effort forwarding; this declaration participates in existing exact-artifact approval. See the optional-input contract below.

Missing values default to `claude`. All executors share `runtime/skills/bundled/`.

For a runtime-owned task invocation, all built-in and approved custom-adapter
child launch seams receive `HAPPYRANCH_RUNTIME_SESSION_ID` from the actual
HappyRanch invocation session. It is an environment-only, read-only telemetry
hint for canonical `happyranch memory get|search`, not a permission rule,
provider resume id, or task identity. Environment assembly replaces an inherited
hint with the invocation SID, or an explicit empty value when no SID is supplied,
so the final platform overlay cannot restore a poisoned ambient value. Ordinary
and custom-adapter execution forward their resolved SID, including generated
IDs; an unregistered ID does not earn task credit. The unchanged route validator
remains authoritative. Shipping tests exercise Claude/Codex root and child
bootstrap and same-agent overlap; codebuddy, additional contained/custom variants,
thread/dream population and genuinely nonshown follow-on reads remain separate
canary obligations.

The ordinary uncontained task launch keeps its registered runtime SID through
internal 429 process retries, then retires only its own SessionTracker binding
after the executor's final return or exception. Retired hints remain usable for
memory get/search with no task/session credit. Generation-safe retirement leaves
newer same-task generations and other same-agent tasks intact; provider identity
and retry policy are unchanged. This ordinary source behavior does not establish
installed, custom or contained acceptance.

The observation-only G3 census is owned by actual `OrgState`/`_run_agent`, not
executor environment hints or provider resume IDs. Each runtime entry owns one
boot ordinal and immutable render expectation; actual started callbacks are
occurrences under that entry, so provider retries do not add invocations.
Terminal observation never clears another SessionTracker generation. Direct
executor/manual/thread/dream launches create no task-bootstrap census binding.
Observation failures do not change executor results, retries or application
exceptions. Callback sealing performs no history acquisition; diagnostic seals
remain `census_not_reconciled`. Bounded seq480 activity/reference read validation rejects
moving captures and unresolved authoritative task/parent/type facts without
changing ordinary launch/refusal behavior. These source facts confer no
installed/epoch/collection authority.

The seq480 census uses boot/epoch activity and its required lifecycle, ancestry,
retry, QA/job and control dependencies, including current activity with preboot
retired SIDs. It removes unrelated global same-SID searches under PR1084's known
supplied-liveSID limit; related contradictions still refuse. Closing/atomic reads
recompute membership, never only prepared IDs. Historical memory_read closure
selects payload.task_id for required full-history owners, preserving outer AGENT
scope. One bounded complete existing action read per capture includes late
preboot rows; exhaustion refuses without an absence claim.
The corrective memory spec states
finite work/transport/SQL/lock refusal, including guarded existing public reads,
and scan-measurement/RSS limitations. No
reader acquires execution, writer-repair, health or collection authority.

The seq428 closed failed-before-exposure census class requires complete bounded
actual task/result/audit evidence, one ordered authenticated tuple and a strict
raised/false/false/INTEGER0/null/null terminal with supported failed lifecycle
and exhaustive no-exposure/no-callback/no-credit evidence. It retains the failed
ordinal in all counts/digests/seals while excluding it from shown/natural-session
denominators. Missing/pending/contradictory evidence and all-failure populations
remain insufficient; no execution or measurement authority follows.

The existing task invocation-exception catch logs only task/agent/reserved runtime
SID (or explicit unavailable), exception class and at most eight bounded frame
locations, with truncation stated. External filenames are hidden; exception
messages, source lines, prompts, credentials and frame locals are not added to
this diagnostic. Existing failure notes, failure/terminal/parent-wake/thread
behavior and control-exception propagation remain unchanged. Diagnostic/logging
failure cannot replace those effects. This supplies future metadata, not a cause
or repair for the original unknown launch exception and not measurement acceptance.
The seal-action `/audit` source view fingerprints declared actually loaded
Python functions at their import origins and compares them to bounded compiled
source without execution. It records the actual interpreter, registered
TeamsRegistry cohort, current agent executor/model definitions, registered
profiles, pinned provider or approved adapter/dependency file identities and
already cached launch-backend capabilities. GET never constructs an executor,
launches a provider, refreshes a capability probe or changes profiles. Missing,
moving or mismatched components are bounded unavailable metadata; matching
files in another checkout cannot impersonate loaded serving code. Same-UID
integrity is detective only. See the corrective memory spec for exact nested
keys and limits; this projection is not installed QA or attestation.
G1 additionally fingerprints the actually loaded parser, acceptance/transition
validators, report consumers and their acquisition functions. Independent
installed QA still requires real owned job execution, measured interpreter/import
origins/source, complete output/audits and actual finite ROOT/CHILD operations.
Matching source files or a source provider stand-in never constitute installed
acceptance. Current drift/loss closes an accepted epoch; elapsed probe age alone
does not, because freshness is checked against original final admission.



**Worktree-root guard.** The ``make-worktree`` skill (injected as a system
contract by `runtime/skills/system_contracts.py`) delivers a stdlib-only guard
script (``worktree_guard.py``) alongside its ``SKILL.md``. The guard runs at
worktree setup and verify points, validates repository/worktree identity
(same git common directory + registered worktree), records canonical absolute
primary and task-worktree roots, snapshots the primary checkout baseline
with content hashes (including untracked files — not just names), and at
verify detects accidental primary-checkout edits — including mutations of
already-dirty tracked paths, already-staged files, and already-untracked
files. The guard fails with preservation-first recovery: tracked and staged
changes are saved with ``git diff --binary HEAD`` to a worktree-local
``primary-recovery.patch`` and restored with ``git apply --3way``; untracked
content is archived in a worktree-local ``primary-recovery.tar.gz``. Recovery
files stay inside the task worktree (never ``/tmp``) and are removed after
successful inspection and restore; all path-bearing commands are shell-quoted via
``shlex.quote()``. It never suggests destructive commands. The delivered
skill starts in the assigned workspace and locates the guard under
``.claude/skills/`` then ``.agents/skills/``, failing loudly if neither
exists. It is a narrow, non-permission tool with no DB, API, schema, audit,
auth, notification, or sandbox footprint.

All four adapters include **Available Repositories** even without repo
skills. Ordinary work needs no source action. Launch refresh is best effort.
Neither readiness nor a successful pull verifies a revision. A physical
`.git` directory or gitfile can enable repo skills even in an unrelated
clone. Only `AgentDef.repos` supplies the authorized key and URL.

For requested source follow [make-worktree](../../runtime/skills/bundled/make-worktree/SKILL.md#setup)
when available. Verify the literal and effective origin and the requested
full ref or exact pin. Use verified full commit IDs for file-only reads
(no checkout), checkout and diff endpoints. Edits require a guarded worktree.
Stop dependent work and report missing prerequisites. Each owner checks actual bytes, HEAD
and current claims again at handoff. Review and QA set up attached before
detaching at the selected PR head. The guard alone cannot prove freshness.

Setup requires a nonempty owning `--task-id`, equal to the canonical worktree
folder basename, with branch exactly `task/<task_id>`. Missing IDs, mismatches,
detached HEAD and unavailable branch identity refuse before any snapshot,
exclude or stale-hook config write. Continuations retain the original folder's
owner and baseline, check those identities and use verify; a retry/PR branch
does not transfer ownership. New task folders need matching task branches.
Never omit the ID, substitute a predecessor branch ID, or use `-final` paths to
bypass this contract. Existing mismatched guards require a manager handoff,
not automatic repair or re-snapshotting.

At setup the same writer best-effort ensures the exact root-only rule
`/.worktree-guard.json` in the clone's shared common-dir `info/exclude`, preserving
existing content and a final newline without duplicate rules on re-setup.
The ignore update creates missing `info/` and leaves `.gitignore`, config and
tracked files untouched.
Aliased or unsafe excludes warn and are skipped without changing target bytes:
a symlinked/non-directory `info` parent, a symlinked or multiply linked final
file, or any non-regular final file. Setup and guard enforcement continue.
An unwritable exclude warns without disabling snapshot creation or verification;
without another ignore rule the guard stays dirty. Git still reports modified
tracked/staged, negated or subdirectory guards and other untracked files. Existing
clones gain the line only on their next guard setup. The 91 guard-only dirty
observations do not promise removal; every cleanup owner's other gates still apply.

The same skill makes completion ordering explicit: once publication work is
done, attempt safe worktree cleanup or record
`worktree-deferred: <specific reason>` in the existing completion risks, then
make `report-completion` the final action. Cleanup uses literal
`git worktree remove .claude/worktrees/<task_id>` only after the worktree is
clean, its commit is durable through the accepted ref, an equal/descendant own
origin branch, an own merged PR, or a fully confirmed containing any-task
merged PR, it has no owning-branch open or closed-unmerged PR, and no live
session/process reference remains. An existing owning branch is authoritative:
non-containment or failed containment evidence refuses without merged-PR
fallback. Any-task discovery is complete and
double-read, then independently confirms merged/default-branch state and
candidate-to-PR-head containment; another task's unmerged PR never counts. It
never uses `--force` and never deletes a branch.

Independently, newly committed structural roots in all four terminal states
(`completed`, `failed`, `cancelled`, `superseded`) receive one bounded
post-teardown parent-tree reconciliation, including NULL-parent workflow tasks.
An old child deferral is advisory only in that root pass. The child hook retains
its one-task/five-second deferral policy. Shared exact-HEAD Git preservation,
recursive snapshots/protected identities and the unchanged packaged same-user
scanner retain dirty, active, successor-used, protected and unknown paths.
Only the original winning owner admits a committed audit start; repeated or
interrupted notices never retry. No agent permission or execution enforcement
changes. Root batches share10s work/1s report/1s owned-group reap and explicit
node/event/candidate/output caps with truthful frontier/remainder. Async owners
await off-loop outside locks; no historical scan or schedule follows.
See [the complete owner contract](orchestrator-contracts.md#forward-only-terminal-task-worktrees).

**Custom-adapter profiles** (D7B, ``command_adapter_id: custom-adapter:<id>``)
route through ``CustomAdapterExecutor`` instead — see
[Custom adapter profiles](#custom-adapter-profiles-thr-107-d7b) below.

**Custom-adapter result contract (THR-107).** Every registered custom adapter
receives one ``AdapterInput`` JSON object (v1 by default, v2 only with explicit `input_options`) on stdin and MUST return one valid
v1 ``AdapterOutput`` JSON object on stdout. This contract is mandatory; there
is no optional sentinel envelope or legacy profile fallback. Before launch the
daemon requires founder approval and an exact profile bind, verifies the
approved executable SHA-256, and resolves eligibility server-authoritatively.
Direct-connect uses the same approved bind/hash/eligibility contract.
Recovery is explicit: use Reconnect for direct-connect artifact changes (see
Upgrade/reconnect below), repair or re-register a valid approved legacy adapter,
or reassign the agent to a built-in executor. Built-in executor transport is
unchanged and does not use ``AdapterOutput``.

THR-200 PR 1/3 keeps this contract at version 1 while adding dormant optional
session plumbing. A non-empty ``AdapterInput.session.resume_session_id`` is
valid only for truthful thread invocations. Optional
``AdapterOutput.session_status`` means ``fresh`` (new provider session),
``resumed`` (supplied session continued), or ``not_found`` (supplied session
absent). A sent session requires a status; incoherent combinations fail as
post-launch contract errors before an ``agent_session_id`` can reach mutation
callers, with stdout/stderr tails preserved. Legacy outputs remain compatible
when no session was sent, including existing kimi/codebuddy-shaped output.
Tasks remain fresh. PR 1 neither proves nor consumes a custom-adapter resume
capability; ``thread_runner`` remains unchanged and excludes custom profiles,
while SQLite thread transcript/delivery semantics remain canonical.

THR-200 PR 2/3 adds an explicit registration-time
``verify_thread_resume`` opt-in. ``thread_resume`` is reserved: a submitted
capability claim is rejected, and only the server may append it after three
stateful provider calls in one daemon-owned temporary workspace prove a fresh
opaque canary and session id, a genuine resume that recalls that canary without
receiving it again, and a fabricated-id ``not_found`` failure with no model
text. The entry stores the capability, verification timestamp, and probed v1
contract version in one atomic YAML replacement only after all stages pass;
failure leaves the previous entry byte-identical and removes the workspace.
Re-registration always requires a new opt-in proof and resets approval. This
earned receipt remains dormant: no runner reads it in PR 2, built-ins and
registered kimi/codebuddy ordinary behavior are unchanged, and custom profiles
still receive fresh/full SQLite-canonical thread prompts.

**Optional reasoning effort (THR298).** The static catalog supplies literal mappings and historical metadata; shared token/composition validation covers the factory, adapters, compatibility fallback argv and saves. Claude and Codex use `--effort <level>`, Pi `--thinking`, and OpenCode `-m provider/model#variant`. Unset adds no override, including when the saved model already contains a suffix. Equal explicit/embedded variants work; conflicts refuse; OpenCode explicit effort without `provider/model` refuses. OpenCode 2.0.12 uses `--standalone` and workspace cwd/PWD; see the native transport contract below. Exact stub argv proves transport, not native provider behavior.

Built-ins accept case-preserving fullmatch `[A-Za-z][A-Za-z0-9_-]{0,31}` through shared `model_effort_args` validation; historical catalog values are metadata, not a membership gate. UI uses plain text: blank on explicit Save maps to null/default, without trimming or truncation. Explicit wire/direct empty strings refuse; CLI clear retains its existing meaning. Custom adapters still require approved declared-value membership (at most16 lowercase identifiers); legacy/model-only effort controls remain disabled with saved values visible. Token acceptance proves syntax/transport only, not native model/account support.

With explicit effort, OpenCode requires nonempty provider/model slash components (additional model path segments allowed), no whitespace/control/NUL, at most one # and a nonempty embedded variant byte-equal to effort; it composes one literal `-m provider/model#effort`. Unset preserves the original model transport. Pi recognizes only its existing finite thinking suffix set; arbitrary safe colon suffixes do not become native thinking syntax. Codex passes `--effort` once followed by the literal value on both `exec` and `exec resume`.

Bounded evidence does not verify dynamic manage_agent update/enrollment at runtime (source only), native models/accounts, full task/thread/dream/wake/schedule lifecycles, host/callback or custom contained-wrapper prelaunch. General integration including callback is SKIPPED THR243seq42; former Python units are RETIRED. No ad hoc Product E2E or protected mutation/repetition proof is authorized.

Custom `input_options` declares strict `version:2`, optional literal `model_arg_template`, and paired `effort_arg_template` / finite `reasoning_effort_values`. Normal registration/conformance/store/profile resolution/runtime all use that exact declaration. Templates are argv elements with one matching `{model}` or `{effort}` placeholder, never shell expressions. Input-v2 sends the actual selected model (or null) and effort object (or null); v1 still sends `model:null` and no effort member, even with a configured model. Input-v2 must acknowledge integer `adapter_metadata.input_contract_version:2`; output stays v1 with the existing identity/version/session/hash/retry checks. The generated direct-connect prompt inspects installed model/effort controls,
records supported/unsupported/unknown with sources, and retains input1 defaults.
The strict direct request and manifest cannot carry `input_options`; metadata
cannot hide a declaration. Preparing dual-v1/v2 handling is not activation.
Both controls, model-only and effort-only are valid ordinary declarations;
effort-only still receives non-null models with a null model template, including
`probe-model` during conformance. A documented wrapper mapping or truthful
refusal is required, never silent ignoring or invented flags. Null adds no
argv override; literal template substitution never invokes a shell.
Every input2 response, including failure, retains output1 and its integer input2
acknowledgement. See the [generated prompt and same-profile ordinary update
handoff](../specs/2026-10-11-agent-reasoning-effort.md#generated-custom-cli-connection-prompt-thr298-seq34):
a fresh ordinary adapter-purpose token omits `workspace_adapter_id`, uses the
contract-reference's `required_executable_path` (distinct from direct status),
refreshes hashes, completes check-ins/versioned conformance and submits the same
profile for PENDING/exact-snapshot Founder approval and readback. No duplicate,
delete/recreate, direct-token reuse or automatic update/approval is supported.
The normal Connect UI has no v2 update mode. Legacy adapters need no reapproval. Opt-in is a normal reviewed adapter update, not a capability inspector. The [current spec](../specs/2026-10-11-agent-reasoning-effort.md) gives the exact declaration and wire shape.

**Adapter contract reference (THR-107 seq184).** The authoritative v1
``AdapterInput``/``AdapterOutput`` contract is served by the running daemon via
``GET /api/v1/runtime/adapters/contract-reference`` — accessible during
registration through the existing scoped registration-token posture on loopback
(adapter-purpose ``hrreg_`` token, read-only, token is not consumed). The
endpoint returns legacy input/output schemas plus `input_v2_schema` and `input_options_schema` generated from the shipping Pydantic models
(``runtime/orchestrator/adapter_contract.py``) — the **server-derived schema is
canonical**. Candidates implementing adapter wrappers must fetch this reference
first and follow the returned schemas exactly.

**Canonical daemon-managed adapter path (THR-107 seq339/340).** The
contract-reference response includes ``canonical_directory`` (absolute path to
``<daemon-home>/adapters/``, created with restrictive 0o700 owner-only mode) and
``required_executable_path`` (the exact absolute canonical path where the adapter
wrapper MUST live — ``<daemon-home>/adapters/<canonical-adapter-id>``). The
filename is the canonical adapter ID itself (lowercase alnum/hyphen only).

**The scoped adapter submission route** (``POST /runtime/adapters/submit``)
validates ``body.executable`` against this server-owned canonical target:

- Rejects any non-canonical path (foreign directories, traversal spellings,
  alternate filenames, symlink escape) with a 422 error that names
  ``required_executable_path`` and keeps the token retryable.
- The registration seam (``register_custom_adapter`` with
  ``intended_profile_name``) independently rechecks the canonical path so a
  route-only check cannot be bypassed.
- Applies to **new scoped submissions and scoped re-registrations** — both
  must use the exact canonical location.
- Does **NOT** apply to dependency records (their existing absolute-path/
  hash-pinned rules remain) or the master-bearer ``/register`` route
  (no-intended-profile operational/recovery path unchanged).
- Existing APPROVED adapters at arbitrary locations remain hash-valid and
  launchable — no automatic migration, invalidation, or rewriting occurs.

**THR-107 slices 1–3 superseded this scoped-submission lifecycle as the
normal-flow UI path.** Steps 0–4 below (contract-reference fetch → submit
→ conformance → PENDING → founder approve/advanced-bind) describe the
seq141 scoped-token adapter-submission mechanism
(``POST /runtime/adapters/submit``) — it still exists at the API level and
its tests remain, but the ordinary Settings/onboarding "Connect a custom
CLI" UI no longer drives it. The normal UI now uses the THR-107 slice 1
direct-connect mechanism instead: mint (name only — the founder never picks
a workspace convention) → read the daemon-issued wrapper path from
``GET /runtime/custom-cli/status`` → the candidate CLI's single
``POST /runtime/custom-cli/connect`` declares its OWN
``workspace_adapter_id`` in the manifest and both proves wrapper integrity
and creates the receipt-only connection record (it starts zero subprocesses)
→ trusted daemon commit/projection runs the bounded probe →
Connected, no PENDING wait, no founder click. The browser polls status and does
not call commit automatically. Founders can check the same
terminal outcome from the CLI with
``happyranch custom-cli status <profile-name> [--wait]``.
The custom CLI routes and conformance tests define the projection and launch
fences, including the wrapper-declared `workspace_adapter_id`. The PENDING/approve/reject/bind-profile routes below remain operator-only
tooling for existing records and ordinary same-profile input2 updates. A new
custom CLI uses the normal direct Connect flow, which does not opt into input2.

**Runtime selection.** Status and intake use the selected runtime's
`direct_connect_authority.db` and `adapters/<adapter-id>` destination.
Only that runtime's pending projections and failed receipts can resume.
Switching back exposes its history again. The approved adapter and profile
remain machine-wide. Registration challenges stay in process across a switch.
The generic submit fence remembers direct mints for denial only, including
idle mints, without consulting inactive ledgers or consuming the challenge.
Legacy challenges retain their ordinary validation and expiry.

**Upgrade/reconnect:** a fresh founder-minted connect token plus reconnect for
an existing profile approves the upgraded artifacts. Projection and retry share
replacement on the full material identity: wrapper `executable_hash`, dependency
set of `{executable, sha256}` pairs, or `dependency_manifest_version`. Reordering
dependencies alone keeps the prior entry. Each successful replacement adds one
`executor_adapter_updated` runtime-audit row with before/after wrapper hashes,
dependency lists, adapter/operation IDs and `via=direct_connect` or
`direct_connect_retry`; tokens and probe output are excluded. It shares the
existing binding audit transaction and profile compensation. Probe or binding
failure preserves the prior adapter and profile binding. Launch hash checks
continue to refuse changed artifacts until reconnect succeeds; retry only
validates the failed receipt's stored snapshot. For direct-connect adapters
(`registered_by` `direct-connect`/`direct-connect-retry`) that refusal says
`Reconnect <profile> in Settings -> Executors (mint a fresh connect token and
re-run connect).`; legacy adapters keep the re-submit/approval wording.
This includes a changed wrapper refused during executor construction or profile
binding validation, its resolver warning, and the checks just before launch.
Settings -> Executors -> Custom CLIs has a matching **Reconnect** action. See the
[upgrade lifecycle](../specs/2026-07-19-custom-cli-adapter-envelope-design.md#direct-connect-upgrade-and-reconnect-lifecycle-701)
for audit fields and ordering.

Before submitting the receipt, wrapper authors must locally send a fresh,
opaque canary through the ordinary one-shot provider path in the entire
``AdapterInput.prompt`` through one real provider invocation. It must obtain a
genuine terminal provider response containing the complete canary, then the
wrapper—not the provider—must construct ``AdapterOutput`` with that canary in
``result.text``. It must not fabricate a static success. The short probe guides
no optional tool use or workspace exploration, without enforcing or collecting
telemetry about provider-internal actions; normal task behavior is unchanged.
Trusted daemon commit/projection repeats this bounded behavioral proof before it
writes an adapter or profile; success also requires the matching invocation ID,
canonical adapter ID, and consistent terminal return code. Provider
``agent_session_id`` is optional and resume-only: a wrapper must faithfully
propagate it when the provider supplies one, but it must never fabricate one or
use it as a substitute for the HappyRanch invocation-identity proof. A wrapper
must faithfully propagate terminal provider errors and must never invent success
without a terminal provider response. Direct conformance does not require optional token usage:
only candidates that declare ``token_metering`` must supply trustworthy
canonical ``token_usage``. Failure diagnostics are category-only and never
persist provider stdout, stderr, errors, or the canary.

**Adapter lifecycle (legacy scoped-submission mechanism — operator-only, not the normal UI path):**

0. **Fetch contract-reference** — candidate CLI fetches
   ``GET /api/v1/runtime/adapters/contract-reference`` with the scoped
   adapter-purpose ``hrreg_`` token to learn the exact
   ``AdapterInput``/``AdapterOutput`` JSON Schemas (loopback-only, read-only).
1. **Register** — operator submits executable path, version, capabilities via
   ``POST /api/v1/runtime/adapters/register`` → PENDING adapter entry with
   SHA-256 hash computed at registration. The optional
   ``verify_thread_resume: true`` request runs the separately earned THR-200
   probe; clients may not put ``thread_resume`` in ``capabilities``.
2. **Conform** — bounded stdin/stdout conformance probe (``POST
   /api/v1/runtime/adapters/{id}/conformance``) validates the adapter speaks v1
   ``AdapterInput``/``AdapterOutput``.
3. **Approve & connect (THR-107 seq237)** — founder explicitly approves the exact
   artifact snapshot (``POST /api/v1/runtime/adapters/{id}/approve``) binding
   path, hash, version, capabilities, and contract_version. **When the adapter
   has an ``intended_profile_name``**, the server atomically approves the snapshot
   AND creates/binds that named custom profile (``command_adapter_id: custom-adapter:<id>``)
   in one transaction — no client-side bind follow-up is needed. Adapters without
   an intended profile (master-bearer registration) are approved without auto-binding
   and require the operator-only advanced Bind recovery route below (step 4) —
   not surfaced in Settings since THR-107 slice 3.
4. **Advanced Bind recovery** — for approved adapters without an intended profile
   (``recovery_ready`` eligibility) or where atomic binding did not succeed
   (``ready_to_bind`` eligibility), an operator provides an explicit profile name
   through ``POST /api/v1/runtime/adapters/{id}/bind-profile``. **THR-107 slice 3
   removed this recovery affordance from the ordinary Settings UI entirely** — it
   is API-only operator tooling now, not surfaced anywhere in Settings → Executors.
   Only APPROVED adapters with hash-verified artifacts can bind. The registration
   route rejects binding to PENDING, unknown, removed, tampered, non-regular, or
   non-executable adapters before any durable mutation, registry mutation, audit
   write, or token consumption.
5. **Remove (THR-107)** — the authenticated ``DELETE /api/v1/runtime/adapters/{adapter_id}``
   route still exists, but the ordinary Settings UI no longer exposes a standalone
   Custom Adapters list. Adapter-backed custom CLIs are managed inside
   **Settings → Executors → Custom CLIs**; removing a profile that references
   ``command_adapter_id: custom-adapter:<id>`` removes the binding from the
   runtime store. The underlying adapter registration cleanup is not surfaced as
   a separate founder-facing UI in ordinary Settings. When removal is performed
   via the API, the caller MUST supply an exact durable snapshot (all material
   identity and binding facts) — the server rejects stale, re-registered, and
   wrong-target snapshots. Under the reentrant adapter-store lock the adapter is
   durably removed and an audit entry (scope ``adapter:<id>``, action
   ``adapter_removed``) is written. The adapter's on-disk executable is never
   touched.

For all profile-changing steps above, a failure after the durable writer but
before dependent-org publication preserves the route's established success or
error contract and leaves the affected org pointer fenced with durable recovery
state. Daemon startup reconciles that operation forward; it never restores a
stale ready snapshot. Orgs with no dependency on the profile are untouched.

**Per-launch hash verification:** the ``CustomAdapterExecutor`` re-verifies
path type (exists, regular file, executable) and SHA-256 immediately before
EACH ``Popen``. The check is inside the per-attempt launch closure, so a
throttle retry after a rate-limited response re-verifies the artifact.
Contained task, wake, schedule and dream attempts check the adapter and its
declared dependencies after provider admission and before launch commitment.
Tasks also check before backend preparation. A failed final check abandons
the prepared handle and releases capacity without spawning the adapter.
The task orchestrator reports a generic `session failure before launch`.
Wake, schedule and dream runners retain the executor's failure handling.
If the wrapper is missing, is not a regular file or lacks execute permission,
the verifier recommends re-registering the adapter regardless of origin.
For a wrapper hash mismatch or a failed check on a declared dependency, it
recommends reconnecting direct-connect adapters (see Upgrade/reconnect above).
For legacy adapters, it recommends re-registration and re-approval if the
wrapper hash differs. If a dependency check fails, it recommends resubmitting
the legacy adapter with a valid or updated dependency for founder approval.

**Mandatory v1 AdapterOutput:** custom-adapter profiles require a valid v1
``AdapterOutput`` JSON object. Rejected: missing, malformed, non-object,
unknown-version, oversized (>1MB) output; adapter identity/version/contract
mismatch; session-id echo mismatch; success/returncode inconsistency.

**Canonical adapter ID provenance invariant (THR-107 seq268):** the
``adapter_metadata.adapter`` field MUST exactly equal the stable
server-derived canonical adapter ID (e.g. ``kimi-adapter``), obtained
from the ``canonical_adapter_id`` field of the contract-reference
endpoint response. The value is a machine-stable slug derived from the
submission profile — never a display name, provider string, or arbitrary
implementation identity. A mismatch fails the conformance probe at
registration AND blocks every launch at runtime (D7B). The
contract-reference's self-test/probe fixture uses the same real
token-derived ID so adapter authors can verify exact-ID compatibility
before submission.

**D5 baseline-only:** the custom adapter contract introduces no allow-rule,
sandbox, network-access, filesystem-access, or permission changes.

**Wrapper-owned headless launch posture:** every custom-adapter wrapper MUST
select and apply the non-interactive, sufficiently permissive launch posture
required by its own agentic CLI. It MUST NOT rely on
``executor_context.permission_mode`` for that CLI-specific headless posture or
on daemon translation of policy or provider-specific allow-rule syntax. That
existing v1 field remains a legacy nullable, provider-specific compatibility
field; ``CustomAdapterExecutor`` supplies ``null`` for custom-adapter
invocations. Wrappers must also preserve the daemon-provided callback
environment, including ``PATH``, so the agent can make required ``happyranch``
callbacks after ordinary workspace actions. This is verified through wrapper
review and founder approval; it adds no new daemon-supplied or
daemon-translated permission policy or field to ``AdapterInput``, and no
daemon-managed permission enforcement. Founder approval must include evidence
of a successful end-to-end unattended session that invokes the required
callback.

**THR-107 seq244 dependency manifest:** new adapter registrations
require ``dependency_manifest_version: 1`` with a non-empty ``dependencies``
list (each: ``{executable: absolute-path, sha256: hex}``). Every declared
child executable must exist, be a regular executable file, and match its
declared SHA-256 at registration and again before each launch.
Manifest-adapters are explicitly absolute and hash-pinned/revalidated with
no executor fallback to ambient PATH; the adapter process inherits
normalized PATH for normal callback/utility availability. ``token_metering`` capability requires truthful non-null
``token_usage`` at conformance. Legacy entries without the manifest are
never auto-mutated. A dependency or wrapper change requires re-submission
and founder re-approval.

The code-level definition is ``runtime/orchestrator/adapter_contract.py``
(Pydantic models). The canonical contract surface for external consumers is the
``GET /api/v1/runtime/adapters/contract-reference`` endpoint (THR-107 seq184),
which returns schemas generated from those models at runtime. The
**server-derived schema is canonical** — candidates implementing adapter
wrappers must fetch the contract-reference endpoint and follow the returned
schemas, never a hand-constructed copy. Normative prose is the signed
architecture §2
(``docs/specs/2026-07-24-unified-adapter-runtime-architecture.md``).

## Deterministic integration executables

Product E2E (THR-291 seq659 slice3) keeps real provider/callback CLI execution,
source/argv/PID-generation joins and owned process/port/data cleanup. Product
checks consume local in-memory observations; controller SQL/state/completed-case
publication and optional ownership diagnostics are retired. Only JUnit outcomes
and private process pins return to the launcher. Original-body/segment/hash and
publication-capacity collectors are removed. Actual Playwright Response JSON
owns E05 browser equality; native forwarding and GET shutdown/physical closure
remain. Known synthetic literals are scrubbed in standard logs/trace ZIPs with
no provider export-context protocol. No product/runtime/dependency change follows.
See [the E2E contract](../../e2e/README.md). This changes no executor permissions.

All retained pytest integration selections, including marked daemon/platform/remote-access siblings
and the hosted Codex callback smoke, enter `tests/helpers/integration_parent.py`
before importing pytest/runtime. The test-only fence retains production registry
resolution and checks exact temporary stub paths/hashes, complete registry keys,
explicit approved plan bytes, and the tested-source callback CLI. Pi/custom providers
are unavailable until a separately authored deterministic fixture exists. No real
agent executable, model request, agentic download, production registry/configuration
or credential inheritance is allowed. This test fence does not modify production
permissions, resolver policy or `_nested_daemon_env`. See `docs/operations/local-ci.md`.

The separately authorized THR-291 standalone `e2e/run.py` lane is outside pytest.
It uses public runtime/org/agent initialization and executor-binary registration,
unchanged external stubs/guard checks, absolute interpreter and source/hash-bound
callback wrappers, and an immutable finite external plan. It never loads
`integration_parent`, sitecustomize or `guard.install`, and never replaces a
product method. Only disposable GitHub Ubuntu runners are admitted; no real
provider credentials or host executables are available. Read-only reopened
SQLite and built-browser observations are independent oracles. Exact PID/start,
native backend, cgroup/unit and port/socket/data cleanup evidence is mandatory.
This exception does not weaken any retained pytest/callback fence. See
`e2e/README.md` for cases, budgets and unfulfilled behavioral evidence.

## Spawn-Environment Invariant and Worktree Isolation

Before Python starts, the Mac app's `EnvironmentSanitizer.buildChildEnvironment`
filters the parent environment for both bundled and development daemon launches.
It passes through `PATH`, `HOME`, `USER`, and `LOGNAME` only when present, sets
`HAPPYRANCH_DAEMON_HOME` explicitly, and passes through `HAPPYRANCH_WEB_DIST` only
when present. `USER`/`LOGNAME` are preserved because macOS Keychain credential
lookup by agent CLIs such as Claude depends on them; neither is synthesized.
Other inherited `HAPPYRANCH_*` overrides and arbitrary secrets, including
`CLAUDE_CODE_OAUTH_TOKEN`, remain stripped. The bundled launcher then sets its
own web distribution path and ephemeral daemon port explicitly.

Every runtime-created child subprocess — agent executor sessions, custom-adapter
launches, and job-script subprocesses — inherits a sanitized copy of the daemon's
environment that **strips** ``VIRTUAL_ENV``, ``UV_PROJECT_ENVIRONMENT``,
``UV_PYTHON``, and ``UV_SYSTEM_PYTHON``.
These variables are stripped because the daemon itself runs inside the shared
canonical HappyRanch venv. If a child process inherits any of these, a bare
``uv sync`` or ``uv pip install -e .`` executed from a disposable worktree would
rewrite the shared venv's editable-install ``.pth`` file to point at the worktree
instead of the canonical source checkout. When the worktree is removed, every
agent using that venv loses the ability to import the ``cli`` and ``runtime``
packages.

At startup, `_normalize_path` prepends missing standard tool directories. A
source-mode payload can set `HAPPYRANCH_BUNDLED_BIN` to its launcher directory:
all existing copies of that directory are removed from PATH, then exactly one
copy is placed first, ahead of the standard directories. Without that signal,
source-mode behavior is unchanged. Frozen bundles continue to derive their
first CLI directory from `sys.executable`, with precedence over the env signal.
See the [Linux build handbook](../operations/linux-release-handbook.md).

**Preserved:** ``PATH`` (including daemon-normalized bundled and standard tool directories),
``HAPPYRANCH_ORG_SLUG``, and all other ``HAPPYRANCH_*`` runtime variables.

### Worktree Rule (hard)

**Never run** ``pip install -e .``, ``uv pip install -e .``, or
``uv sync --active`` from inside a per-task worktree when the inherited
environment carries the shared canonical venv. These commands rewrite the
shared ``.pth`` entry and break every agent using that venv.

Instead, create an **isolated worktree-local venv** before installing:

```bash
python3 -m venv .venv-local
source .venv-local/bin/activate
uv pip install -e .
```

**Never run editable install or ``uv sync --active`` against an inherited
shared venv.** Isolation is prevention; PYTHONPATH recovery (below) is
secondary and never a substitute for proper isolation.

### Recovery (secondary)

If a stale ``.pth`` has already broken the CLI, prefix every invocation with
the canonical source checkout on ``PYTHONPATH``:

```bash
PYTHONPATH=/path/to/canonical/happyranch happyranch <args>
```

This is a non-destructive workaround — it does not modify the ``.pth`` file
or run ``pip``/``uv``. Use it for one-off recovery; the permanent fix is to
restore the editable install from the canonical checkout.

The ``happyranch doctor`` command (local, read-only, no daemon required)
checks whether the editable-install pointer resolves to the canonical source
and emits the exact non-destructive repair command on failure. It uses an
independent git-based canonical source detection — it never trusts the
``.pth``-selected ``runtime`` import or an untrusted environment override
for the expected canonical path.

## Registered custom executors

Custom executor profiles use an explicit
`command_adapter_id: custom-adapter:<id>` binding. The referenced adapter must
already be registered, pass the shared conformance and health contract, and be
founder-approved. Profile validation binds the adapter's executable identity and
SHA-256 hashes; launch eligibility is re-derived from server-authoritative
registry state rather than trusted from profile text. The same registered
adapter identity is used by the direct-connect flow and its commit projection.

Legacy `generic-cli`, command/argv templates, omitted adapter identifiers, and
candidate-driven Mint/Conform/Register profile creation are retired. They are
rejected with guidance to register and approve an adapter and bind its
`custom-adapter:<id>`; there is no silent conversion or automatic/versioned
fallback. Supported recovery is to reassign the agent to `claude`, `codex`,
`opencode`, or `pi`, or ordinarily re-register a valid approved custom-adapter
profile after correcting its registration, conformance, health, or hash state.

### Direct custom-CLI receipt boundary (Slice A)

`POST /api/v1/runtime/custom-cli/connect` is a loopback registration-token-only
CLI ingress, not a browser API. It consumes a direct-purpose token only after
validating the daemon-owned canonical wrapper and a strict v2 child manifest,
then returns a nonsecret `received_nonlaunchable` receipt. It never launches a
process, writes a profile or registry entry, or exposes the registration token.
Slice A deferred projection, COMMITTED eligibility and Connected UI to the later slices described above.

### Settings → Executors generator

The generated prompt drives the candidate through:

#### Built-in binary registration (THR-107 seq352)

For **built-in** profiles (Claude Code, Codex, OpenCode, Pi), the SPA
mints a ``purpose='binary'`` token and renders a **strictly sequential,
copy-pasteable shell script** with no background or parallel commands.
The script opens with ``set -e`` so any ``curl`` HTTP error (signaled by
``--fail-with-body -sS``) stops execution immediately while still
printing the server error detail for debugging. The fourth check-in
(``emit_envelope``) uses an explicit ``|| exit 1`` guard because
command-substitution failures are not caught by ``set -e`` alone.

The built-in prompt drives the candidate through:

1. **Self-discovery** — the CLI uses ``command -v`` or ``which`` to
   resolve its own absolute binary path and exits with a clear error if
   the binary is not found or not executable.
2. **Conformance check-ins** — four independent ``curl``
   commands POST ``workspace_access``, ``loopback_reachable``,
   ``cli_callback``, and ``emit_envelope`` in order. Each response is
   printed; a failed request stops the sequence. POST each step once; the
   daemon accepts any order. On a rerun, ``arrived:false`` only means that
   the step was already recorded.
3. **Completion gate** — the fourth (``emit_envelope``) response is
   captured and checked: the script reads the returned JSON and exits
   unless ``"all_complete":true`` is present. This is a **mechanical
   enforcement**, not an advisory comment — ``register-binary`` is
   reachable only after this gate passes.
4. **Registration** — the binary path is POSTed to
   ``/api/v1/executors/runtime/register-binary``. The kind is carried
   by the token (no ``kind`` field in the body).

Error responses from ``register-binary`` are designed to be
**actionable for an external CLI operator** without reading server
source code:

- **401 (invalid/expired/consumed/wrong-runtime token)** — tells the
  candidate to regenerate the connect prompt from Settings > Executors or
  onboarding and run the full sequence again. This applies to both
  pre-handler rejection (``_check_registration_token`` — invalid,
  expired, consumed, or non-registration-form token) and post-handler
  validation (``validate_runtime`` — consumed mid-flight).
- **400 (incomplete conformance)** — names the pending steps and requests
  ``all_complete:true``. Its sequential wording is advisory; the daemon
  does not require check-ins to arrive in order.
- **422 (bad path)** — reports whether the path is non-absolute,
  non-existent, or non-executable so the candidate can correct it.
- **500 (write failure)** — releases the token for retry and advises
  checking daemon data-directory write access.

Failed attempts do **not** consume the token and do **not** write the
registry; the token remains retryable within its TTL.

### Registration ≠ enrollment

A registered profile whose binary is currently launchable (`present: true`)
becomes a **selectable executor option** (machine-global, visible to every
org). Registered profiles whose binary is absent or unavailable
(`present: false`) remain **visible but disabled/non-assignable** — they
appear in the UI to show what has been registered, but the founder cannot
assign them to an agent until the runtime reports them as launchable. All
registered profiles are **not** agent enrollments. Assigning an agent
to a registered executor
is a separate founder gate — see [Switching an Existing Agent's
Executor](#switching-an-existing-agents-executor) and
`runtime/skills/bundled/manage-agent/SKILL.md`. Registration only adds the profile
to the executor registry; the founder must still explicitly assign it to
individual agents.

### Managing registered custom profiles (THR-107 S4a)

Two founder-facing management routes expose the machine-global runtime
store for LIST + REMOVE (standard daemon bearer auth — same posture as
`GET /api/v1/executor-binaries`; **no** registration token, these are
management reads/writes, not registration):

## Executor Notes

Contained builtin and custom-envelope communication shares the host supervisor
lifecycle. Under THR307seq117, its process-group backend uses the factory-wired
1s sampler, retained authenticated identities and a fresh checked terminal
observation. Each group signal needs a matching original or previously
observed live same-group witness; unrelated current group members confer no
ownership. Unreadable, partial or capped evidence remains unknown and closes
admission. In-flight sampling settles before finish/publication/release; finish
waits the direct Popen even when a pre-bind terminal winner skips communication.
Known escaped survivors remain visible. Unobserved between-sample escapes,
arbitrary escaped-group cleanup, grandchild reaping, uncontained fallback and
daemon-crash cleanup remain outside that guarantee. Linux retains kernel
provenance; Linux fixture results establish neither genuine macOS behavior nor
historical process ownership. No permission, sandbox or credential rule changes.

Built-in executors use `executors._run_command` to acquire or reuse the **per-provider throttle** (`runtime/orchestrator/throttle.py`, issue #85). It provides a `threading.BoundedSemaphore` ceiling per provider string, an inter-launch spacing gate, and slot-releasing 429 backoff. Each executor passes its own `provider` string (the profile name — `"claude"`, `"codex"`, `"opencode"`, `"pi"`, or a custom profile name) and an optional `on_throttle_event` audit callback. The throttle never touches the permission surface — it is purely a launch-timing wrapper. See [runtime-and-configuration.md → Executor Throttle](./runtime-and-configuration.md#executor-throttle) and `docs/adr/0001-per-provider-executor-throttle.md`.

For contained task, thread, wake, schedule and dream sessions, the supervisor's
per-attempt prelaunch wrapper runs the throttle before final validation,
commitment and spawn. Built-in executors and custom adapters reuse that slot
without waiting again before stdin.
Task admission uses the built-in executor's canonical key or the custom adapter's
supplied profile name. Wake, schedule and dream use the same lowercased name
they pass to the executor factory, including the existing Claude fallback for
an unregistered provider. Thread `before_fifo()` checks also precede spawn.
The slot releases on abandonment, veto, exception or completed cleanup,
before supervisor-owned 429 backoff. Passthrough and direct self-launch keep
the existing executor-owned throttle.
The ownership/integrity/prepare/register/final-validation/commit/launch/bind order,
unsigned/native callback boundaries and lifecycle audit payloads remain intact.

Codex: `CodexExecutor.run` passes `-c sandbox_workspace_write.network_access=true` on every invocation. The workspace-write sandbox blocks localhost by default, which would prevent `happyranch report-completion` callbacks to `127.0.0.1`.

opencode: `OpencodeWorkspaceAdapter.write_opencode_json` writes a strict default denying `*` and allowing `happyranch *` plus per-agent allow rules. Do not pass `--dangerously-skip-permissions`; it bypasses `opencode.json`.

OpenCode worker launches target **2.0.12**: `opencode run [-m provider/model#variant]
[-s sessionID] --standalone --format json`, with the prompt on stdin and both
subprocess cwd and `PWD` set to the workspace. v2 rejects `--dir` and prefers
`PWD` over the process cwd, so cwd alone is insufficient. The shared child-env
builder aligns `PWD` for direct and supervised launches. `--standalone` creates
a private server inheriting this invocation's environment; this avoids relying
on the lifetime/environment of a shared service. `--server`, `--auto` and
permission bypass flags are not added. The generated permission map is unchanged.
1.x launch compatibility is not retained (`--standalone` is v2-only); cheap legacy
usage/error parsing remains.

TASK-19821's real 2.0.12 scratch session ran an already-allowed command whose
boolean output confirmed workspace cwd and synthetic launch-env delivery, with
no permission override. The existing DeepSeek API key was supplied only in the
child environment; the scratch provider declaration used the installed public
catalog's endpoint/model because standalone catalog discovery returned no models.
No login or ambient configuration change was made. `-s` retained the same
`sessionID` and recalled prior context; both turns read stdin. JSON events retain
top-level `sessionID`; observed `step_finish.part.tokens` uses `input`, `output`,
`reasoning`, and nested `cache.read`/`cache.write`. The parser retains the last
reported step's counters, without inventing absent terminal usage. A missing
session emits rc=1, empty stderr and a sole stdout error event with empty
`sessionID`, integer `timestamp`, and exactly
`error: {type: "unknown", message: "Session not found"}`. Only that complete
envelope (or the retained exact v1 stderr signature) permits eviction fallback.
Provider/no-route/auth errors and mixed output do not. At the executor-result
boundary, the last v2 stdout error event recognizes `provider.rate-limit` or
HTTP status 429, with legacy `rate limit` message matching as a fallback.
`provider.quota`, `provider.auth` and `provider.no-route` take precedence over
status/message and never classify as throttles. Successful results still never
replay; existing backoff schedules and supervisor guards are unchanged.
A real upstream 429 was not induced. Native evidence is in
`output/TASK-19821/opencode-explicit-provider-probe.json` and
`opencode-resume-probe.json`; the tool returned `True` although the model's final
text incorrectly said `False`, so the tool result is the env/cwd evidence.


Pi: `PiExecutor.run` invokes `pi -p ... --mode json` from the agent workspace. Use external containment when command/tool restriction matters.

### Built-in usage parsing and Usage v1 normalization

Pi scans all stdout JSONL for terminal usage events; the last terminal usage
wins even beyond the first 2000 characters. If no terminal usage is parseable,
its raw-only forensic fallback retains the final `_TAIL_BYTES` (2000) stdout
characters, so late callback diagnostics survive (#219).

The four built-in parsers store one nullable `TokenUsage` shape, but their
provider reasoning fields do not share one meaning. `executors.py` declares
that meaning once as `PARSER_USAGE_SEMANTICS`; consumers must not branch on
CLI names. The Usage v1 pure normalizer is the only reader of that table.

- Claude, Codex, and Pi declare reasoning `in_output`.
- OpenCode declares reasoning `separate`.
- Custom and generic executors remain undeclared. If such a row reports a
  reasoning value, normalized Output is `not_reported` rather than guessed.

Codex `input_tokens` remains normalized to net uncached input under issue
#216. A terminal integer `cache_write_input_tokens` is now stored as
`cache_creation_tokens` exactly (`0` is reported zero); absent/non-integer is
`NULL`. The normalizer makes Fresh input complete only when both uncached input
and cache write are reported. For built-in Codex conversational REPLY
launches using `exec resume`, the thread writer preserves the model and
masked raw evidence but records all five counts as unknown, including on
explicit decline. The historical 0.153.4 parser example cannot establish
turn-local counts for these launches. See
`docs/specs/2026-09-30-usage-v1-design.md` for the complete state,
coverage, source-evidence, and resumed-conversation regression contract.

Usage v1 lifecycle cohort attribution is captured from the effective launch
tuple, not a later agent-config read. Thread invocation rows receive nullable
`executor`/`model` with `started_at`; task `session_start` records the runtime
session ID, actual spawn purpose, executor, and nullable model; and
`dream_started` records executor/model. A missing configured model remains
NULL, never `"default"`, and legacy rows are not backfilled.

Enrolling a worker with a non-default executor: set `"executor": "<profile-name>"` in the `happyranch manage-agent --from-file` payload where the profile name is a registered executor profile (built-in: `codex`, `opencode`, `pi`, or a custom profile registered in the machine-global runtime store). Active enrollment bootstraps the selected executor's workspace surface. See `runtime/skills/bundled/manage-agent/SKILL.md`.

**THR-095:** Repos are configured in the **org/agents/<name>.md frontmatter**
(``AgentDef.repos``) — the single authoritative store. The workspace
``agent.yaml`` is no longer read or written for repos.

```yaml
repos:
  web-app: https://github.com/t-benze/web-app.git
  docs: https://github.com/t-benze/docs.git
```

**THR-095:** `happyranch init-agent` no longer creates or touches `agent.yaml`.

**GH-709 Slice C (readiness marker):** `happyranch init-agent` reports `done`
only after the **selected executor profile's exact readiness marker** exists
as a valid regular file produced by the bootstrap. The bootstrap now also
materializes the workspace skills tree, so the claude marker
`.claude/skills/start-task/SKILL.md` exists immediately after init (not only
at first session spawn); `codex`/`opencode`/`pi` use `AGENTS.md`; custom
profiles use their registered `readiness_marker_fragment`. An unregistered
profile, a missing/wrong-profile marker, or a non-regular marker (directory,
dangling link) emits a per-agent `error` — never `done` — the stream stops at
the first error (no `all_done`), and the CLI exits nonzero.

## Switching an Existing Agent's Executor

**THR-095:** The executor lives in the **org/agents/<name>.md frontmatter**
(``AgentDef.executor``) — the single authoritative store. The workspace
``agent.yaml`` is no longer read or written for executor resolution.

Switch an existing agent with the founder command:

```bash
happyranch set-executor --org <org> <agent> --executor <profile-name>
```

It reconciles the `.md` frontmatter (atomic rewrite) and the executor
bootstrap (``ensure_workspace_ready`` with the new provider). An unregistered
executor is rejected with the list of registered profiles.

The route compares the complete canonical revision after materialization
and again after bootstrap. Any byte change, including a model provider change
or an unrelated field edit, returns `409 executor_switch_conflict`. The newer
definition is preserved. A missing definition at either reread returns 404.

A successful harness change clears the agent's stored thread provider session
IDs and resume watermarks exactly once. The reset, invalidation audit and final
founder `agent_managed` audit share one transaction, in that order. An unchanged
harness or a refused switch keeps sessions. Errors during canonical persistence,
stale-settings cleanup, invalidation or the final audit restore the previous
definition and declared bootstrap files and roll back pending database changes.
This compensates route errors; it does not provide crash recovery.

The additive `permission_posture` response field describes the target harness,
and `happyranch set-executor` prints it. Claude reports the effective
`Settings.permission_mode` (default `auto`) and generated `allow_rules` list;
the selected CLI mode determines permission handling. Codex reports
`Settings.codex_sandbox_mode`: `workspace-write` permits workspace writes with
network on; `read-only` restricts writes and follows the CLI's read-only network
policy (off by default; HappyRanch's workspace-write network override does not
apply); `danger-full-access` has no CLI sandbox and permits filesystem/network
access. Unknown modes report CLI-owned policy. Codex ignores `allow_rules`.
Pi has no HappyRanch-managed command gate
and ignores `allow_rules`; OpenCode denies commands by default and permits only
the generated allow list (the notice includes its distinct prefix count,
including baseline `happyranch`). Custom profiles report unknown/wrapper-owned
posture even when they reuse a built-in workspace adapter.

**Manage-agent update compensation.** The separate `manage_agent(action=update)`
executor-change path conditionally restores exact original bytes after its
session-invalidation failure only while its written revision is still current;
a newer or missing definition remains authoritative and its stale workspace is
not restored. This is process-local/no-`await` protection where documented,
not global workspace-generation fencing or external same-UID/multiprocess
serialization.

Switching **away from Claude** leaves no stale instruction surface: the shared canonical pair
(`AGENTS.md` + `CLAUDE.md -> AGENTS.md`) and `.claude/skills` are **preserved**
for every executor. The only executor-only artifact is `.claude/settings.json`.
By default the command **warns** that `.claude/settings.json` is stale and
names it; it never auto-deletes. Pass `--clean` to delete exactly that file
(and the emptied `.claude/` directory):

```bash
happyranch set-executor --org <org> <agent> --executor pi --clean
```

(The symmetric case — switching *to* Claude — keeps the same shared pair and
settings file, so there is no separate stale surface.)

**THR-095:** ``happyranch init-agent`` no longer emits ``executor_drift``
warnings — the .md frontmatter is the single source of truth so there is
no dual-surface drift to detect.

## Permission Model

Agents call the orchestrator CLI as their sanctioned side-effect channel: `happyranch report-completion`, `happyranch memory`, `happyranch manage-repo`, `happyranch manage-agent`, `happyranch dispatch`, and related callbacks. Baseline allow rule for every agent: `happyranch`.

Per-agent extras are declared in agent frontmatter under `allow_rules:`. Keep extras narrow; each prefix can mutate shared external state on future tasks.

For Claude, allow rules must be generated in two places:

1. `.claude/settings.json` `permissions.allow`, written by `ClaudeWorkspaceAdapter.write_settings_json`.
2. `--allowedTools`, passed by `ClaudeExecutor.run`.

Both surfaces are generated from `allow_rules_for_agent(agent_name, cli=...)` in `runtime/orchestrator/workspace_adapters.py`. Do not hand-edit either; `happyranch init-agent` rewrites them.

**Lasting grants and the per-executor effect.** `allow_rules` is the only
supported lasting-grant channel, and it changes through the team-manager-gated
`manage-agent` update path (see `runtime/skills/bundled/manage-agent/SKILL.md`):
a worker cannot re-grant itself, the target must belong to the manager's team,
`expected_revision` must be a fresh 64-hex revision, and a manager changing its
own rules (or another manager's) needs a founder escalation. For a one-off blocked operation, obtain exact authorization in an existing
thread BEFORE submitting an automatic **job** from a genuine ordinary task
session (`runtime/skills/bundled/jobs/SKILL.md`). Omit/set false for review_required;
true refuses422 before allocation. Admission never grants authorization over
contents or expands ongoing permissions. Missing credentials and product policy
refusals retain their existing resolution; no enforcement change follows.

An `allow_rules` update does **not** produce the same live effect on every
executor:

| Executor | Effect of an `allow_rules` update |
| --- | --- |
| `claude` | `--allowedTools` is rebuilt on every launch by `ClaudeExecutor.run` from `allow_rules_for_agent(..., cli=True)`, so the rule is live on the next session. The `.claude/settings.json` `permissions.allow` list is generated too but is not honoured in headless `-p` mode. |
| `codex` | The effective surface is the CLI sandbox flag (`CodexExecutor.run`); `allow_rules` is not wired into it. A lasting Codex grant needs a concrete founder escalation to the actual permission-model surface. |
| `pi` | `PiExecutor` exposes no HappyRanch-managed permission surface; a lasting Pi grant needs a concrete founder escalation, separate from Codex. |
| `opencode` | The effective surface is `opencode.json` (`OpencodeWorkspaceAdapter.write_opencode_json`). A successful rule-only `manage-agent` update replaces only the generated `permission.bash` map in an existing OpenCode-adapter workspace, including removals and `[]`, preserving provider, MCP, model and other permission values with an atomic file replacement. A missing file receives bootstrap defaults; invalid JSON or incompatible object shapes are preserved and return `400 opencode_permission_update_failed`. A failed regeneration restores the update's canonical revision if it is still current, so the same rules can be retried. Full bootstrap behavior is unchanged. Missing workspaces receive current rules at normal bootstrap; session instruction refresh still does not regenerate permissions. |

When adding orchestrator capabilities, keep them under the `happyranch` binary so they stay inside the baseline allow rule. Only add a raw-tool prefix when the operation cannot be wrapped in `happyranch`.

Agent-side completion payloads must be single-line `happyranch` invocations. The Claude permission matcher treats newlines and shell separators as separate commands. New callbacks with multiple arguments should use `--from-file <path>`.

## Canonical Adapter Path Migration Story (THR-107 seq339/340)

Existing APPROVED custom adapters at arbitrary (non-canonical) locations are
**not affected** — they remain hash-valid, launchable, and are never auto-migrated,
invalidated, rewritten, or moved. No automatic migration occurs.

An operator who wants to bring an existing adapter under the canonical
managed-location model should:

1. Create a **new scoped registration** with the same intended profile name
   via the normal Settings → onboarding flow. This places the wrapper at its
   canonical path (``<daemon-home>/adapters/<canonical-id>``).
2. Complete the existing founder approval and lifecycle gates for the new
   registration.
3. When ready, retire the old adapter record via the management UI.

Both old and new registrations coexist during the transition — there is no
conflict, no forced cutover, and no downtime. The old adapter remains launchable
until explicitly retired.

**Master-bearer /register path:** Enforcing canonical placement on the
master-bearer ``/register`` route (no intended profile, operational/recovery
path) is a separate founder authorization/contract decision and is **not**
implemented in this phase.
> **Current custom executor contract (TASK-6514):** Template-based generic
> profiles are retired. Register and approve a custom adapter, then bind a
> profile with `command_adapter_id: custom-adapter:<id>`. Recovery uses an
> existing built-in executor or ordinary re-registration of a valid approved
> custom-adapter profile; there is no automatic or versioned fallback.

## Shared workspace-cleanup skill (THR-259 / TASK-8667)

The daemon-managed workspace-cleanup scheduler and manual cleanup both deliver
the ONE shared `workspace-cleanup` TASK system contract
(`runtime/skills/bundled/workspace-cleanup/SKILL.md`, `requires_repo=false`), so
no-repo agents receive it too; it materializes into both `.claude/skills` and
`.agents/skills` like every other release-owned contract. Manual dispatch
requires the exact first line `HAPPYRANCH SYSTEM WORKSPACE CLEANUP RUN
(manual-dispatch)`; an unmarked manual request is inventory-only, and manual
runs contribute zero to the first-two report-only ordinal.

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

Its bundled read-only helper `runtime/skills/bundled/workspace-cleanup/scripts/check_path_use.py`
implements the founder-approved THR-259 seq185 scanner rules. Daily and manual cleanup require fresh
[owner-idle proof](contracts/jobs-and-cleanup.md#workspace-cleanup-owner-activity)
even for clear scans. THR-407 seq107 allows inconclusive scans only with that
proof. Positive use vetoes. A fixed
login/session daemon qualifies only by an exact readable process name AND its
exact bounded cgroup role (`sshd-session`, `systemd --user`, `(sd-pam)`,
`ssh-agent`, `gpg-agent`, `gcr-ssh-agent`/`ssh-agent` alias in
`gcr-ssh-agent.service`). A qualifying exception is deliberately uninspected —
unreadable `exe`/namespace is not a veto and is not executable-identity
authentication; every other unreadable same-user process is `unknown`,
root is outside the scan, and positive non-exempt use blocks. For a
`node_modules`/`.venv` cache candidate the helper additionally resolves and
identity-binds its containing registered worktree, so use anywhere in that
worktree blocks; an unresolvable containing worktree is `unknown`, never a
literal-path fallback. A conflicting applicable systemd/unified cgroup path
never grants an exception. This is a snapshot
with accepted later-opener/write-interruption residual, never an OS-wide-absence
or future-non-use guarantee.

The current-use scanner treats a parseable leader `Z` as evidence for that task
only. It independently enumerates the bounded group frontier before requiring
leader namespaces or references. Repeated PID/TID, Tgid, starttime and complete
UID identity with repeated `Z` may omit only that task's dead references; live
workers still require their own `cwd`, `root`, `exe`, `maps`, private fd table,
mount/user namespaces and path resolution through their own proc root. Missing
worker census after leader exit remains `unknown`; `Threads: 1`, a controller's
TIDs or a guessed singleton never substitute for a complete census. Canonical
positive ASCII TIDs, uniqueness, actual group membership and unique complete
Pid/Tgid/Uid/State status fields are required. Malformed identities, reuse or
credential changes refuse; ordinary live R/S transitions alone are not reuse.
Thread membership/count observations converge within the existing pass cap
and shared deadline, reserving final census and identity/view checks. Known
positive use remains `blocked` even with incomplete evidence. Public result,
coverage and row schemas, scan/Bounds compatibility and exits 0/3/2 are retained.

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

Both manual and daily procedures invoke that helper only through the supported
task-bound host-visible HappyRanch jobs path and consume a closed-schema,
non-truncated receipt that binds the authenticated task/session to the actual
job, agent, stored command, interpreter, resolved cwd, timestamps, terminal
status/exit/reason, complete output byte totals, and scanner result; there is no
direct in-session fallback. Candidate-specific assigned-task and filtered-trigger
history is completely keyset-paged, so unrelated audit volume cannot veto a
candidate, while missing, changing, conflicting, malformed, or incomplete
relevant evidence still refuses. PR evidence is completely paginated and read
twice; any open, closed-unmerged, duplicate, changing, conflicting, or malformed
row refuses. A clean whole worktree may prove preservation through the accepted
durable ref, an owning origin task branch whose head equals or descends from
the candidate, an owning-task merged PR, or an any-task merged PR whose
confirmed head contains the candidate. An existing owning branch is
authoritative: non-containment or failed containment evidence refuses without
merged-PR fallback. The any-task route requires complete
stable double-read discovery, merged/default-branch confirmation, and an
independent complete stable compare; discovery alone and other-task unmerged
PRs never count, while owning-branch unmerged evidence still refuses. A merged
PR preserves integrated content but may not preserve original commit topology.
A dirty worktree remains ineligible for
whole removal, but its literal root `.venv` or `node_modules` may be removed
after the same gates and 24-hour floor, with tracked source bytes and Git status
proved unchanged. The cache itself must be positively Git-ignored, contain no
tracked entries, and be absent from status before isolation. The containing
worktree must have the owning primary's exact
registered `.claude/worktrees/<TASK>` path and `task/<TASK>` branch. A complete
no-follow `lstat` walk of the candidate runs before and again at action time;
nested mounts, cross-device or foreign-owned entries, protected descendants,
unreadable/capped/changing evidence, or identity drift refuse. Measurement
includes the root inode, and success requires literal absence plus unchanged
protected-path identities.
The only external-link exception is a `python`, `python3`, or `python3.N`
interpreter directly under an owned literal `.venv/bin`, resolving to the
configured uv Python store or that venv's `pyvenv.cfg` home outside the
workspace and protected roots. Its link and target identities are snapshotted;
descriptor-rooted deletion unlinks the link and never follows it.
Failed restoration after a cache was moved into isolation is reported with
original/isolated/isolation-residue accounting as exit-3 `isolation_anomaly`;
only successful restoration may remain an exit-2 refusal. Any failure after
cache deletion begins or `git worktree remove` is invoked is similarly measured
as `removed_with_anomaly`. Unavailable residual measurements are explicit,
never false zeroes. Both anomaly decisions halt later mutations. The batch also
halts after journaling any timeout (after whole-process-group termination),
signal death, exit 3, malformed or mismatched receipt, unreceipted nonzero exit,
runner exception, or unclassifiable outcome. Resume accepts only a unique,
closed-schema terminal row exactly bound to the current manifest identity and
argv; stale, malformed, duplicate, or conflicting rows fail before any runner
starts.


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
child admission and prune re-read the actual parent's active global writer ID
through strict append-only history and validate the optional move layout/hold.
An installed layout with missing/unknown ownership refuses before mutation; absent
layout preserves native behavior. Missing/incomplete effect closure, interruption
and partial mutation retain unknown writer evidence; a clean later provider result
cannot erase it. The common1800-second window includes reservation admission.
Off/default dry_run, metadata/process/age/containment safeguards and manual dry-run
remain; no cleanup/activation authority follows. These source changes have no
behavioral/migration/recovery proof; integration INCLUDING callback SKIPPED24342,
Python units RETIRED. Retained C3 admission/native-writer hooks grant no
live move or cleanup authority.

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


Founder thread abort (THR329 seq3/16) changes private thread control plumbing,
not executor or backend capabilities. Both built-in `_run_command` and independent
`CustomAdapterExecutor.run` recheck the existing original preparation owner at
throttle/selflaunch boundaries. Early exact native INTEGER/SID/preparation
controls survive wrapper interruption and late opaque registration. Contained
cancellation uses its original backend; direct/passthrough cannot stop an already
selflaunched process and must wait for original exit/timeout, serialize the pair
and emit attributable `thread_abort_could_not_stop`. A no-op receipt, process=None
or PID0 supplies no cleanup proof. Unknown native ownership remains a successor
veto. No permission/auth/host contract changes. C1–C10 behavior/proof NOT RUN;
integration INCLUDING callback SKIPPED24342, Python units RETIRED.

The joined offload registers original callable/context/return custody before
submission. Missing, done or cancelled Futures never substitute for that original
return and native settlement. Queue-before-throw retains the exact native DB pin,
pair serialization and controls without a duplicate invocation or false cleanup;
later errors cannot replace its first cause. Both executor bodies stay unchanged.

Unsupported-stop audit failure is retained without interrupting the original
executor wait; the once-only dispatch and final native settlement report it.
The stop limitation is captured for the original running generation before
dispatch, and an ended attempt is not relabeled running during retry backoff.

## Task-local model and effort (THR-356)

Tasks may override each agent default independently. Only explicit task effort
must belong to the executor's existing values; default grammar remains unchanged.
Creation and task spawn use existing combination/custom declaration validators.
Saved-invalid settings fail before executor construction without entering native
three-attempt refusal accounting. Custom override nonzero-before-callback fails
with a plain rejection reason and no throttle/supervisor retry. Non-task runners
keep their default selection. See [the task contract](../specs/2026-11-13-task-model-reasoning-overrides.md).

### Founder retirement

Founder-only retirement (`POST /api/v1/orgs/{slug}/agents/{agent_name}/retire`,
`happyranch agents retire <name> --org ORG`) uses the existing founder bearer
and `_require_human`; missing/invalid bearer returns403 `human_only`, with no
agent-session alternative. Unknown/archived agents return404. The response
contains `ok`, `status: terminated`, `name`, `role`, `team`, and `team_retired`.
It shares the archive, quiescence, future-work cleanup and rollback path in the
[agent lifecycle contract](orchestrator-contracts.md).
Historic tasks/results, memory, thread history and team-keyed authority/policy
rows remain. The `agent_managed` audit uses scope/actor/source `founder` and
payload action `terminate`; no task identity is fabricated.
Manager-session termination remains worker-only. Founder may also retire a
quiescent manager and its empty non-routing agent-managed team; see the
[agent lifecycle contract](orchestrator-contracts.md). No agent permission or
sandbox rule changes accompany this route.
