---
name: manage-repo
description: Add, remove, or update a repository in your AgentDef configuration (org/agents/<name>.md frontmatter). Write a JSON file and call happyranch manage-repo --from-file to keep the invocation single-line.
---

# manage-repo

`agent` is your permanent agent ID.

Manage the repositories cloned into your `repos/` directory. You can **add** a new repo, **remove** an existing one, or **update** the URL of an existing repo (which deletes the old clone and re-clones from the new URL).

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
- **remove**: deletes the entry from your `org/agents/<name>.md` frontmatter, removes the `repos/<name>/` directory, and refreshes executor workspace metadata.
- **update**: updates the URL in your `org/agents/<name>.md` frontmatter, deletes the old clone, re-clones from the new URL, and refreshes executor workspace metadata.

**Warning:** remove/update deletes the whole clone, including task worktrees
inside it and all local branches. The daemon refuses before changing the
frontmatter while any linked worktree is dirty or has commits not reachable from
any remote-tracking ref. Push/finish or clean up worktrees first. Missing/prunable
worktrees, missing/unreadable/cyclic Git metadata in an existing clone, and
failed/timed-out Git checks also refuse; no force override exists. Submodule
edits count as dirty even when local/global Git configuration hides them.

When clone/pull returns a failure on add/update, HTTP 502 follows the save
and metadata refresh. An exception during cloning can leave the saved entry
without refreshed metadata. Inspect the saved URL and clone first. Repeating
**add** for a saved key returns 409. If the URL is correct, restore access and
ask the operator to run `init-agent` and check each key. For a wrong URL after
a 502 from a failed clone, use these steps:

1. Inspect the saved entry and `repos/<name>/`. Check that the leftover folder
   has no `.git` and contains nothing you need (normally it is empty).
2. From your workspace, remove only that leftover folder with
   `rmdir repos/<name>` (substitute the stored repo key). `rmdir` refuses a
   non-empty folder; inspect and preserve its contents if it refuses.
3. Write the payload shown above with `"action": "update"`, the same `agent`
   and `repo_name`, and the correct `url`, then invoke:

   ```bash
   happyranch manage-repo --org {ORG_SLUG} --from-file /absolute/workspace/output/<task_id>/manage-repo.json
   ```

While the leftover folder exists without `.git`, **update** and **remove** return
409 `cannot verify linked worktrees`. Once it is gone, the worktree check passes;
**update** saves the corrected URL and clones the repo. To abandon the saved
entry instead, **remove** also works after deleting that leftover folder, using
the remove payload shown above and the same command form.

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
- `409`: duplicate repo on add, or remove/update refused by the linked-worktree
  safety check. The refusal lists offending paths and reasons; frontmatter and
  clone remain unchanged. A failed-clone folder without `.git` also blocks
  update/remove; follow the recovery steps above. Existing writer/admission
  conflicts can also return 409.
- `502`: the frontmatter entry WAS saved but clone/pull failed. The CLI displays
  the failure and exits non-zero; this is not a successful repository change.

Do not automatically retry this mutation on transport errors, 5xx, or other
failures. After an ambiguous or failed result, inspect canonical state in your
`org/agents/<name>.md` frontmatter and `repos/<name>/.git` before acting again.
