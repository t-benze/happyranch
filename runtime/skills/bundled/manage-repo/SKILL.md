---
name: manage-repo
description: Add, remove, or update a repository in your AgentDef configuration (org/agents/<name>.md frontmatter). Write a JSON file and call happyranch manage-repo --from-file to keep the invocation single-line.
---

# manage-repo

`agent` is your permanent agent ID.

Manage the repository entries in your agent definition. Update and remove recover a configured key whose checkout is missing.

Repository keys must fully match `[a-z0-9-]{1,32}` (ASCII lowercase letters, digits and hyphens). Invalid keys, including `Foo`, return HTTP 422 before any workspace lookup, configuration write, clone or pull. Use the stored lowercase key; names are never silently normalized.

## Usage

1. **Write a JSON file** to `output/<task_id>/manage-repo.json` in your workspace (any absolute path works) using the Write tool:

   **Add a repo:**
   ```json
   {
     "action": "add",
     "agent": "<your_agent_id>",
     "repo_name": "web-app",
     "url": "https://github.com/t-benze/web-app.git"
   }
   ```

   **Remove a repo:**
   ```json
   {
     "action": "remove",
     "agent": "<your_agent_id>",
     "repo_name": "web-app"
   }
   ```

   **Update a repo URL:**
   ```json
   {
     "action": "update",
     "agent": "<your_agent_id>",
     "repo_name": "web-app",
     "url": "https://github.com/t-benze/new-web-app.git"
   }
   ```

2. **Invoke as a single-line command:**

   ```bash
   happyranch manage-repo --org {ORG_SLUG} --from-file /absolute/workspace/output/<task_id>/manage-repo.json
   ```

   The `--from-file` form is mandatory for agent sessions. In Claude sessions,
   multi-line bash commands are rejected by the `Bash(happyranch:*)` permission rule
   because newlines count as command separators.

## What happens

- **add**: writes the entry to your `org/agents/<name>.md` frontmatter (`AgentDef.repos`), clones the repo into `repos/<name>/` (or `git pull --ff-only` if a clone already exists), and refreshes executor workspace metadata.
- **remove** drops only the saved key. Omit the URL. It runs no Git.
- **update** changes only the saved URL and publishes one fresh private clone
  exclusively. If `repos/` was missing, the complete parent is published at once.
  A populated source needs a checkout at the upstream tip before publication.
  Skip-worktree or assume-unchanged entries can hide missing files. These
  entries or an inconclusive private index check prevent publication.
  Only an unborn branch with no named refs and an empty index qualifies
  as empty. A detached HEAD stays private even if the files are present.
  Update checks the effective origin again in place.

Both require a missing checkout, even for older assignments. Never move aside,
delete, pull over or reuse an arrival. An empty non-repository folder blocks
recovery just as a clean clone does.

Pause direct edits to the agent definition through actual finish including
drain after disconnect. Operators and outside tools must avoid moving,
replacing or redirecting the workspace and generated files for both commands.
Update also requires existing `repos/` and private staging to stay in place.
These conditions are unenforced. Edits can be lost and writes redirected.
Normal repository work may continue. Missing paths may appear.

Session spawn stops new refresh commands at 18 seconds and running Git at
20 seconds, reserving cleanup/recording time inside the unchanged 30-second batch
budget. One database stall of up to five seconds (the in-process lock or SQLite
writer lock), together with the worst legal kill time, leaves time for original end/closure records and launch with incomplete
repositories false/stale. A ten-second-or-longer command-end stall or an unproven
end still refuses; intermediate or repeated stalls close only with complete proof.
Refresh results and workspace readiness do not verify source. For requested
source, follow **make-worktree** when available and use the verified full
commit ID even after a successful pull. Never read from a shared tracking
ref or switch or reset the primary. Stop and report missing prerequisites.

## Error handling

- `422`: invalid repo key, invalid request fields, or missing URL on add/update.
- `404`: workspace not found, agent not found, or repo not found on remove/update.
- `409` can mean duplicate add while configured or a writer conflict.
  For update/remove, presence or uncertain absence at the final pre-save check
  leaves settings unchanged and skips refresh. A later arrival can coexist
  with the save even before replacement. Detected conflicts fail even after
  safe refresh. Read the detail for a saved URL, dropped key or uncertainty.
  An incomplete checkout may remain private. An inserted clone can fail final
  origin verification. Check for regular `AGENTS.md` and the relative
  `CLAUDE.md -> AGENTS.md` link even when provider settings look current.
  If the pair is incomplete, check whether the settings step was skipped,
  returned without final verification or did not apply.
- `502` reports a saved entry after clone/pull returned failure and refresh
  completed. Other errors can leave an incomplete refresh or an inserted
  checkout whose identity could not be verified. Delivered HTTP errors exit 1.

A final veto with no writes or a private refusal before any publication
attempt with verified refresh can finish as a recorded failure. A saved URL
still stands. [Unresolved history](../../../../docs/agent-guides/contracts/runtime-lifecycle.md)
can keep the whole org offline at startup, including launches and replies,
even after a later repair succeeds.

After failure or lost delivery, inspect `org/agents/<agent-id>.md` and the
literal `repos/<name>` path read-only. Check links and origin before acting.
Never assume rollback or retry automatically. With verified absence, seek
separate authorization to correct a saved URL with update or abandon the key
with remove. Private residue alone does not block recovery. Preserve it.
For a correct URL after access is restored, the operator can inspect and
use `init-agent` to repair setup, checking each key.
