---
name: manage-agent
description: Enroll, update, or terminate an agent. Write a JSON file and call happyranch manage-agent --from-file to keep the invocation single-line. Successful enrollment creates an active agent immediately.
---

# manage-agent

## Purpose

Manage the agent roster: **enroll** a new worker (active immediately),
**update** an active agent, or **terminate** a quiescent non-manager worker
(archives its definition and workspace). manage-agent cannot transfer teams or
demote managers; update keeps the agent's team and role.
Do not substitute termination/re-enrollment, direct roster writes or ambient
agent credentials. This prose grants no execution/permission change.

## Usage

Write a JSON file to `${TMPDIR:-/tmp}/manage-agent-<unique>.json` using the Write tool
(expand the variable to an absolute path first).
Use the `(task_id, session_id)` pair from your current task session.

**Task-path enroll:**
```json
{
  "action": "enroll",
  "name": "content_writer",
  "task_id": "<task_id>",
  "session_id": "<session_id>",
  "description": "Writes destination guides and travel articles",
  "system_prompt": "You are the Content Writer. Your responsibilities are...",
  "executor": "claude",
  "model": null,
  "reasoning_effort": "high",
  "repos": {"web-content": "https://github.com/t-benze/web-content.git"},
  "allow_rules": ["gh api /repos/{owner}/{repo}/contents"]
}
```

Successful enrollment writes the active definition, adds own-team worker membership,
and provisions the workspace and declared repos through the same owner as founder
creation. The agent is immediately available for delegation and thread membership.
`agent_setup_incomplete` means `agent_created: true`: the active record and team
membership remain. Repair setup with `happyranch init-agent --org {ORG_SLUG} <name>`;
do not enroll it again. `agent_creation_failed` reports `agent_created: false` after
successful publication rollback; read the roster before deliberately retrying.
Existing active, legacy pending and terminated names remain reserved. Legacy
pending records require the offline operator procedure in the lifecycle guide;
there are no approve/reject commands.

Read the active roster before composing an update:
```bash
happyranch agents list --org ORG --json
```
Example output (one response row; other fields omitted here):
```json
[
  {
    "name": "content_writer",
    "team": "content",
    "role": "worker",
    "revision": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "repos": {"web-content": "https://github.com/t-benze/web-content.git"}
  }
]
```

**Update an existing agent:**
```json
{
  "action": "update",
  "name": "content_writer",
  "task_id": "<task_id>",
  "session_id": "<session_id>",
  "expected_revision": "<revision from happyranch agents list --org ORG --json>",
  "description": "Updated description",
  "system_prompt": "Updated system prompt...",
  "executor": "claude",
  "model": null,
  "reasoning_effort": "high",
  "allow_rules": ["gh api /repos/{owner}/{repo}/contents", "curl https://api.example.com"]
}
```

For update, copy that target's exact current 64-character lowercase hex
`revision` into `expected_revision`. Missing, null or malformed values return
`422 expected_revision_required`; stale values return `409 stale_agent_revision`.
Read the roster again and deliberately reapply only the intended field change.
Never fetch a newer revision merely to bless an already-composed stale
whole-definition payload. The example's `allow_rules` must be the complete
intended list: the roster read does **not** show `allow_rules`. Confirm the
current list from authorized canonical content; if you cannot confirm it, do
not send `allow_rules` and escalate instead. For `repos`, copy and edit the
current roster row's dictionary.

**Terminate an agent:**
```json
{
  "action": "terminate",
  "name": "content_writer",
  "task_id": "<task_id>",
  "session_id": "<session_id>"
}
```

Invoke as a single-line command:
```bash
happyranch manage-agent --org {ORG_SLUG} --from-file "${TMPDIR:-/tmp}/manage-agent-<unique>.json"
```
The `--from-file` form is mandatory for agent sessions. In Claude sessions,
multi-line bash commands are rejected by the `Bash(happyranch:*)` permission rule
because newlines count as command separators. The read-only `agents list` verb
also runs under this baseline rule; it does not grant manage-agent authority.

## Field semantics

These tables describe the JSON payload, not the optional CLI flag shorthand.
`allow_rules` and `repos` updates replace the **whole value**, without merging:
omit or supply null to keep the current value, supply a value to replace it,
use `[]` to clear `allow_rules` and `{}` to clear `repos`.
Each `allow_rules` entry must be non-empty, have no leading/trailing whitespace,
and contain none of newline, CR, `;`, `|`, `&`, backtick, or the `$(` sequence.

### Enroll

| Field | Required? | Omitted / null | Supplied value |
| --- | --- | --- | --- |
| `action` | Yes | Invalid | `"enroll"` |
| `name` | Yes | Invalid | New permanent ID; see Naming |
| `task_id`, `session_id` | Both | CLI refuses before request | Current manager task/session pair |
| `description`, `system_prompt` | Both, non-empty | 422 | Initial description and prompt |
| `executor` | No | `claude` | Registered profile; empty string also defaults to `claude` |
| `model` | No | Executor CLI default | Valid model override; empty string stores null |
| `model_provider` | No | CLI default | Built-in provider ID or Claude platform |
| `reasoning_effort` | No | No override | Valid effort string; empty string refused |
| `allow_rules` | No | Empty list | Complete extra Bash-prefix list; `[]` empty |
| `repos` | No | Empty dictionary | Repository name-to-URL dictionary; `{}` empty |
| `target_team` | No | Caller's team | Must equal caller's team; empty string uses caller's team |
| `expected_revision` | No | Unused | Unused on enroll |

### Update

| Field | Required? | Omitted / null | Supplied value |
| --- | --- | --- | --- |
| `action` | Yes | Invalid | `"update"` |
| `name` | Yes | Invalid | Approved target's permanent ID |
| `task_id`, `session_id` | Both | CLI refuses before request | Current manager task/session pair |
| `expected_revision` | Yes | 422 | Current canonical definition revision; see update example |
| `description`, `system_prompt` | No | Keep current | Replace string, including an empty string |
| `executor` | No | Keep current | Registered profile; see bootstrap and model rules below |
| `model` | No | Omitted: keep unless executor changes; null: clear | Valid override; empty string clears |
| `model_provider` | No | Keep unless executor changes. Null clears. | Validate with model and effort |
| `reasoning_effort` | No | Omitted: keep unless executor changes; null: clear | Valid effort string; empty string refused |
| `allow_rules` | No | Keep current | Whole-list replacement; `[]` clears; confirm complete list first |
| `repos` | No | Keep current | Whole-dictionary replacement; `{}` clears; copy/edit roster value |
| `target_team` | No | Unused | Ignored; update retains existing team and role |

For a [model provider](../../../../docs/agent-guides/agent-executors-and-permissions.md#model-provider)
use an approved built-in selection, for example `"executor":"pi", "model_provider":"deepseek", "model":"deepseek-flash", "reasoning_effort":"high"`.
Pi and OpenCode require a model with an explicit provider. A provider change
starts fresh thread sessions. Never supply credentials or a URL in this field.

Supplying a nonempty `system_prompt` or a non-null `executor` (even unchanged)
regenerates the bootstrap when the workspace exists. A real executor change
clears the old executor-specific model and effort when omitted; explicit
`model` / `reasoning_effort` values (or null) select (or clear) overrides.
An unchanged executor preserves omitted model/effort, as do unrelated writes.

Supported enrollment/update/release bootstrap paths regenerate the Shared Artifacts
instructions from `workspace_adapters.py::_shared_artifacts_section`; the
[Shared Artifacts contract](../../../../docs/agent-guides/contracts/shared-artifacts.md)
owns the persistent-file/task-output policy. Do not hand-edit generated workspace
instructions or materialized skills, or regenerate live workspaces merely for doc parity.

`executor` is a registered profile: built-ins `claude`, `codex`, `opencode`, `pi`,
or custom profiles whose explicit `command_adapter_id: custom-adapter:<id>`
resolves to a registered, conformance-passed, founder-approved adapter.
Built-in effort accepts case-preserving `[A-Za-z][A-Za-z0-9_-]{0,31}`, not static
list membership; custom values must belong to their approved finite declaration.
The proposed executor/model/effort pair uses shared model-shape and effort
token/composition validation, including when effort is unset. Claude accepts
its aliases/Claude IDs, Codex accepts gpt-/chatgpt-/codex-/o-number IDs,
OpenCode requires provider/model with optional #variant, and Pi accepts a
nonempty model-pattern token. Optional daemon `builtin_model_aliases` config
maps each built-in to additional exact names for gateways or unusual models;
it does not waive effort composition. See the model-pinning guide below for
the full shapes and YAML/environment escape hatch. This does not check
provider/account acceptance. OpenCode explicit effort requires nonempty
provider/model slash components, no whitespace/control/NUL, at most one `#` and
a nonempty byte-equal embedded variant. Pi retains its finite recognized suffix
set. Custom adapters require ordinary input-v2 opt-in; legacy input-v1 model:null
behavior remains. See `docs/specs/2026-10-11-agent-reasoning-effort.md` and
`docs/agent-guides/agent-executors-and-permissions.md`.

### Terminate

| Field | Required? | Omitted / null | Supplied value |
| --- | --- | --- | --- |
| `action` | Yes | Invalid | `"terminate"` |
| `name` | Yes | Invalid | Approved non-manager worker's permanent ID |
| `task_id`, `session_id` | Both | CLI refuses before request | Current manager task/session pair |
| `description`, `system_prompt`, `executor`, `model`, `reasoning_effort`, `allow_rules`, `repos`, `target_team`, `expected_revision` | No; omit | Unused | Schema validation still applies (including allow-rule constraints); not used by terminate |

Termination moves the active definition to `org/agents/_terminated/<name>.md`,
the workspace to `workspaces/_terminated/<name>/`, and removes the worker from
its team. Historic tasks, audit rows, token records, thread messages/participants,
schedules, wakes, dreams and archived files are preserved. The name cannot be
re-enrolled while its terminated record exists. Live work prevents termination:
non-terminal assigned tasks, started thread invocations, firing schedules,
running wakes/dreams, or pending/running jobs.

## Access

Only a **team manager's active task session** may enroll, update or terminate
agents within that manager's team. The daemon validates `(task_id, session_id)`;
other agents receive 403. Enrollment defaults to the caller's team; a different
`target_team` returns `403 cross_team_forbidden`. Update/terminate targets must
already belong to that team. Managers cannot terminate managers
(`409 manager_terminate_forbidden`). Recovery sessions are refused, as is a
missing teams registry; see Errors.

## Errors

| Exit / HTTP status | Cause and response |
| --- | --- |
| CLI exit 1, no request | Mandatory `--from-file` payload has missing or partial `task_id` / `session_id`; fix the pair. |
| 403 | No active team-manager session; `recovery_purpose_forbidden` for a manager recovery session; no teams registry (no active runtime); `cross_team_forbidden` for a different team. |
| 404 | Agent not found, including legacy pending agents on terminate, or on update after a syntactically valid revision. Missing/malformed update revision is 422 first. |
| 409 | `agent_name_unavailable` (active/pending/terminated name on enroll), `stale_agent_revision`, `manager_terminate_forbidden`, `agent_not_quiescent`, `archive_collision`, or profile-coordinator/naming conflicts (for example `profile_consumer_changed`, `profile_coordinator_unavailable`, `naming_unavailable`). Do not retry conflicts blindly. |
| 409 (org dependency) | `no_active_runtime` when the daemon has no active runtime; org dependency resolution precedes manager authentication. |
| 422 | Invalid permanent ID; enroll missing nonempty description/system_prompt; `invalid_executor`; allow-rule validation; `invalid_reasoning_effort` (invalid/unsupported/conflicting executor/model/effort); reserved headers in `system_prompt`; `expected_revision_required` for missing/null/malformed update revision; schema/type errors. Fix the payload. |

404/409 responses are not retryable; resolve the cause first. For other nonzero
returns, the existing retry limit is once after 1 second.

## Lasting permission grants (`allow_rules`)

`allow_rules` is the only supported lasting-grant channel for extra Bash prefixes
beyond the baseline `happyranch` grant. It uses the whole-value update semantics
above and is team-manager gated. A worker cannot re-grant itself: the request
routes through its team manager. A manager changing its own rules (or another
manager's) needs a **founder escalation**.

| Executor | Effect of an `allow_rules` update |
| --- | --- |
| **Claude** | `--allowedTools` is rebuilt from `allow_rules` on every launch, so the new rule is live on the agent's next session. Generated `.claude/settings.json` `permissions.allow` is not honoured in headless `-p` mode. |
| **Codex** | The effective surface is the CLI sandbox flag; `allow_rules` is not wired into it. A lasting Codex grant needs a concrete founder escalation to the actual permission-model surface. |
| **Pi** | `PiExecutor` has no HappyRanch-managed permission surface. A lasting Pi grant needs a concrete founder escalation, separate from Codex. |
| **opencode** | A rule-only `allow_rules` update atomically replaces only generated `opencode.json` `permission.bash`, including removals and `[]`, preserving provider/MCP/model and other permission values. A missing file receives bootstrap defaults. Invalid JSON or incompatible object shapes are preserved and return `400 opencode_permission_update_failed`; a failed regeneration restores the written canonical revision if still current, allowing a retry. Full bootstrap behavior is unchanged. Missing workspaces receive current rules at bootstrap; session instruction refresh does not regenerate permissions. |

A successful executor change through either manage-agent or the founder's
`set-executor` route clears stored thread provider sessions and resume watermarks.
An unchanged or refused switch keeps them. The founder switch response includes
`permission_posture`, which its CLI prints for the target harness: Claude's
effective `Settings.permission_mode` (default `auto`) and generated list, with
permission handling determined by that CLI mode; Codex's effective
`Settings.codex_sandbox_mode` (`workspace-write`: workspace writes/network on;
`read-only`: writes restricted, network follows CLI read-only policy, off by
default; `danger-full-access`: no CLI sandbox, filesystem/network unrestricted;
unknown modes: CLI-owned policy; `allow_rules` ignored), Pi's absence of a HappyRanch-managed command
gate (`allow_rules` ignored), or OpenCode's deny-by-default generated allow list
with its prefix count. Custom profiles report unknown/wrapper-owned posture.
The founder route commits reset/invalidation audit/final managed audit together,
in their existing order. Persistence, cleanup or audit errors restore the previous
executor and declared bootstrap state and roll back pending sessions/audits;
this is route-error compensation, not crash recovery.

Request the narrowest prefix plus the skill step that needs it and why a
thread-authorized one-off job is insufficient. Authorization of one command
never expands ongoing permissions; no self-edit or new grant endpoint exists.
For a one-off blocked operation, obtain required authorization in a thread
BEFORE submitting an automatic **job** from an ordinary task session (see the
**jobs** skill). Omit/set false for review_required; true is refused, never queued.

## Founder-only retirement

Manager-session `manage-agent terminate` is unchanged: only quiescent workers
in the caller's team; managers still return `manager_terminate_forbidden`.
Founder can instead use `happyranch agents retire <name> --org ORG`, backed by
`POST /api/v1/orgs/{slug}/agents/{agent_name}/retire` and the existing Founder
bearer. This grants no agent-session retirement authority or permission to use
ambient credentials. Both paths preserve the AgentDef/workspace in `_terminated`
and retain memory/history, with the same future-work cleanup and rollback.

Founder may also retire a quiescent manager together with its empty team.
All workers, including retained legacy pending records, must be resolved first
(`team_not_empty`). A display/task routing team cannot retire
(`default_team_retire_forbidden`, `task_default_team_retire_forbidden`), nor a
team with pending/in-progress/escalated tasks (`team_has_open_tasks`).
Human-managed teams have no agent manager and are outside this operation.
Other teams, routing pointers and historical team-keyed policy rows stay intact.

## Naming

`name` is the permanent ID used by frontmatter, teams, workspaces and callbacks.
It must match `^[a-z][a-z0-9_]*$` (for example `content_writer`, `seo_agent2`)
and pass the org's shared naming namespace. Existing agent labels may use
Unicode letters, numbers, attached marks, underscores, hyphens and internal
spaces. They preserve the exact spelling. Initial agent and Founder labels
use the existing ASCII grammar. Never use a label as manage-agent's `name`
or as its canonical definition revision.
Operator `identities rename` is separate, requires positive
`expected_name_revision` CAS with uncertain-failure readback, and grants no
agent-session rename authority. The additive `addressable_name`, `name_revision`
and `naming_status` roster fields do not change `name` or `revision` semantics.
For the generic current Name / permanent ID and callback identity rules, see
[start-task](../start-task/SKILL.md#current-names-and-permanent-automation-ids).
