# manage-repo: Agent-driven repository management

## Current behavior

`happyranch manage-repo` adds, removes, or updates a repository in
`org/agents/<agent-id>.md` frontmatter (`AgentDef.repos`). The daemon refreshes
executor workspace metadata from a fresh canonical snapshot after filesystem
work. `agent.yaml` and a per-workspace git-pull hook are not used.

| Action | Effect | `url` required? |
| --- | --- | --- |
| `add` | Save the entry, clone into `repos/<name>/` or fast-forward-pull an existing clone | yes |
| `remove` | Drop only the configured entry when its checkout is absent. Run no Git. | no |
| `update` | Change only the configured URL when its checkout is absent. Publish one fresh clone. | yes |

## Preservation and timing

Both actions protect existing and new assignments alike. Any entry at
`repos/<name>` blocks recovery, including a clean checkout, an empty folder,
a file or a broken link. No worktree scan can authorize disposal. This protects
primary changes, unused branches and linked worktrees regardless of reachability.

Supported writers serialize validation, save, physical work, cancellation drain
and reconciliation. The teams lock and profile checks still guard the canonical
write. Check the literal workspace, parent and destination early and again inside
the canonical fence immediately before creating the temporary definition.
Presence, redirection or uncertainty at that last check means HTTP 409 with the
path, reason and inspection guidance. No temporary definition, save or refresh
takes place. The existing writer audit and fence reconciliation still apply.

An absence check reserves nothing. Even before replacement a later arrival can
coexist with the save. Never adopt, pull into, displace, overwrite or remove it.
Update clones privately on the destination filesystem and checks the binding
and origin. A populated checkout needs a branch at its upstream tip and
tracked files matching that commit. Git can exit zero with a stale remote
HEAD or a detached commit advertised only as HEAD. The latter can even
have a complete working tree and no named refs. Leave both clones private
and report the saved URL without guessing a branch.

Only an unborn branch with no named refs and an empty index qualifies for
the empty checkout exception. After a successful one-ref query returns
no names, require HEAD to point directly to a local branch. Reject any
output from the cached file listing. Then query porcelain v2 branch status
with untracked scanning off. Require the explicit `(initial)` marker and matching
branch name. Git may also report the configured origin upstream for that
branch. Reject unexpected output or failed probes.

Even a quiet diff can omit tracked files. After checking the tip and diff,
read the private index once with `git ls-files --cached -v -z`. Only ordinary
`H` entries qualify. Reject skip-worktree, assume-unchanged and unknown tags,
including when files happen to exist. Use NUL boundaries so arbitrary filename
bytes cannot pose as flags. Recheck the assignment, destination, staging,
clone and Git metadata identities before claiming either destination.

One clone has a 120-second timeout. Each of up to six private local Git
queries and one final origin query has five seconds. The two origin checks
and one named-ref query precede either three populated checks (tips, diff,
index) or three empty checks (symbolic HEAD, index, status). The diff can
visit the tracked tree. Index output scales with tracked name lengths. Read it in
64 KiB chunks with a 16 MiB total limit and at most 64 KiB of unfinished
record between reads. An oversized, malformed, timed-out or failed index
inspection leaves the saved URL and private clone in place. Report 409 after
safe refresh. The saved URL is a real effect. A [verified refusal](#failed-writers)
can finish without blocking startup. Never repair the index or fetch again. These are probe budgets. The writer can outlast the CLI timeout,
including during process drain, refresh and reconciliation.

Update makes one atomic exclusive claim. With an identified real parent
the claim is for the key alone. With no parent the claim publishes the complete
`repos/` tree containing that clone. Even an empty racing parent wins against
a later claim. There is no nested or replacing fallback. Path-dependent Git
configuration can change the effective origin after insertion. Run a local
read-only origin query from the pinned Git directory in its final location,
checking the parent, clone and metadata identities before and after. A mismatch
or failed check leaves the checkout inserted but unverified. Preserve all
ambiguous work. These observations do not reserve the path.

Until actual finish, including drain after a disconnect, operators must pause
direct definition edits for either command. Operators and outside tools must
also avoid moving, replacing or redirecting the workspace and generated files
for both commands, plus existing `repos/` and private staging for update only.
Neither condition is enforced. Edits may be lost and writes redirected.
Normal repository work may continue. Neither a missing parent nor the checkout
has to remain absent.

## Daemon route

`POST /api/v1/orgs/{slug}/agents/{agent_name}/repos`

```json
{"action": "add", "repo_name": "web-app", "url": "https://github.com/t-benze/web-app.git"}
```

Repository keys fully match `[a-z0-9-]{1,32}` and are validated before workspace
lookup or any write. URL is required for add/update and ignored on remove.

Success is `200 {"ok": true}`. Errors use a JSON `detail` field:

| Condition | Status |
| --- | --- |
| Invalid repo key/request or missing URL on add/update | 422 |
| Workspace or agent missing | 404 |
| Remove/update of an unconfigured repo | 404 |
| Duplicate add | 409 |
| Occupied or uncertain path, detected delivery conflict or existing writer/admission conflict | 409 |
| Clone or pull returns `False` after save and metadata refresh completes without conflict | 502 |

A detected late conflict prevents success even after a safe refresh. Reload and
validate the current assignment for provisioning and generation. Stop obsolete
or unsafe work on detection. Refresh history, memory, the instruction pair and
applicable provider settings when safe and reachable, without scanning an
arrival. Check the index and the entries used to regenerate it in an existing
memory store. Leave unrelated archives alone. Before legacy migration check
every source child because migration removes that directory. Permit first
generation of instructions, then require regular `AGENTS.md` and the exact
relative `CLAUDE.md -> AGENTS.md` link before provider settings and again
afterwards. If the pair fails, report incomplete instructions separately from
provider progress. Settings may have been skipped, or the write may have
returned with final verification incomplete. Neither establishes current
contents. For providers without a settings writer the step is inapplicable.
Retain any earlier checkout failure in the same detail.

A missing agent still gives 404 on reload. A clone may be unpublished
or already inserted but unverified. Check the detail for the saved URL or
dropped key, completed work and partial or uncertain effects.

Add retains `git pull --ff-only` on the existing checkout's configured upstream,
which may differ from the submitted URL. A returned clone or pull failure marks
the writer uncertain. HTTP 502 reports that the entry was saved and refresh
completed. An earlier error or escaping exception can leave partial effects
without this response. Delivered HTTP errors exit 1 without a CLI success line.

Init marks a returned `False` uncertain, emits `repo_failed` with the key
and continues. Successful workspace bootstrap and marker validation can
still yield `done` and `all_done`. An escaping setup exception or invalid
marker ends the stream with `error`. See the [operator checks](../manual/pages/04-reference/01-commands.md#checking-repository-setup).

Manager enrollment publishes the active definition and membership first.
After a returned `False`, setup continues, then records the enrollment audit
under the original manager and task before returning 500
`agent_setup_incomplete`. An escaping setup exception skips that audit.
Both failures retain the agent. Repair with `init-agent` after inspection.

## Failed writers

[Unresolved writer history](../agent-guides/contracts/runtime-lifecycle.md)
can keep the whole org offline at startup, including launches and replies,
even after a later successful repair. Each request has its own writer ID.
Repair cannot release an earlier hold. HTTP status alone cannot establish
the writer outcome.

Only the original request can finish these two fenced failures.

* The last physical lookup vetoed update or remove before even a temporary
  definition was created. No product files changed.
* Update saved the requested URL, private checkout verification refused before
  either publication attempt, and fresh workspace generation completed safely.
  Preserve the private tree for inspection.

Both still return 409 and CLI exit 1. Require the exact escaping failure,
unchanged binding, finished work, verified effects, successful naming and
the same invocation's completed authority compensation. The locked transaction
records a bounded `manage_repo_failed` action on the original writer alongside
its ordinary v1 `settled` row. The action distinguishes unchanged from saved,
records the reason and binds the definition and URL by digest. Startup readers
still use the native lifecycle alone. No earlier row is rewritten.

For update, a dedicated helper runs each Git command. Linux subreaping,
drained pipes, direct and adopted statuses, final child exhaustion and helper
exit establish closure. A private refusal also needs stable no-follow inventory
of staging, Git metadata and content through refresh and drain. A scan allows
32,768 entries and 256 MiB of names, link targets and file bytes. Missing
platform proof or incomplete inventory leaves the failure unresolved.

An attempted claim, even if denied, excludes the private-refusal outcome.
Cancellation, failed reconciliation, uncertain writes and other unproved
effects keep the hold. Failed terminal persistence leaves the active row.
A lost acknowledgement can leave the complete pair committed and the live
reservation retained. Neither is permission to retry.

After failure or missing delivery, inspect the current definition and the
literal workspace path read-only, including links, actual checkout origin and
any private residue. Never infer rollback or retry automatically. Duplicate
add returns 409 only while the key remains configured. With independently
verified absence a separately authorized update may correct a saved URL or
remove may abandon that entry. Private residue alone does not block recovery.
An empty remnant is distinct from a clone but still blocks either command.
Neither result authorizes disposal.

## CLI and skill

`agent` is the permanent agent ID. Agent sessions write
`output/<task_id>/manage-repo.json` in their workspace and invoke a single line:

```bash
happyranch manage-repo --org {ORG_SLUG} --from-file /absolute/workspace/output/<task_id>/manage-repo.json
```

Any absolute payload path works. The bundled source is
`runtime/skills/bundled/manage-repo/SKILL.md`. The `--from-file` rule preserves
single-line invocation across executor permission matchers.

Session spawn stops new refresh commands at 18 seconds and running Git at
20 seconds, reserving cleanup/recording time inside the unchanged 30-second batch
budget. One database stall of up to five seconds (the in-process lock or SQLite
writer lock), together with the worst legal kill time, leaves time for original end/closure records and launch with incomplete
repositories false/stale. A ten-second-or-longer command-end stall or an unproven
end still refuses; intermediate or repeated stalls close only with complete proof.
For requested source, follow [make-worktree](../../runtime/skills/bundled/make-worktree/SKILL.md#setup)
and use the verified full commit ID regardless of refresh status. Never rely
on a tracking ref or switch or reset the primary. Stop and report missing
prerequisites. Refresh observations, runner/unload/runtime
replacement fencing and shutdown lifetime details already live in
[the lifecycle contract](../agent-guides/contracts/runtime-lifecycle.md).
They are implementation context, not additional repo-mutation steps.

## Verification

`python -B -m unittest scripts.test_manage_repo -v` exercises disposable Git
repositories and the handler. The recovery cases also drive the real CLI and
authenticated in-process API with the profile coordinator, generated files
and SQLite audit. Controlled races cover the save boundary, both exclusive
claims, competing arrivals, cancellation and terminal acknowledgement. Point
observations cannot prove continuous exclusion or actual network delivery.
`RecoveryTests.test_private_checkout` covers HEAD-only sources with ordinary
and sparse checkouts, failed or nonempty index inspection on an unborn
branch, and successful empty and populated clones.

The [active enrollment check](../operations/local-ci.md#active-agent-enrollment-thr-423)
covers init, enrollment, repair and add.

## Out of scope

Batch operations, checkout disposal, automatic retry, launch behavior and
changes to active enrollment success responses.
