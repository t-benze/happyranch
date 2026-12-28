# 05 - Run Your First Task

**Purpose:** Submit the first unit of work and know where to watch it.

## The 60-Second Model

A **task** is work for agents to execute. A **thread** is a conversation with
agents. You submit work as a task, then monitor the task and any related thread
activity.

For v1, task submission is **CLI-only**. The web UI is for monitoring,
responding, and retrieving outputs after work starts. Web task creation is
deferred (not yet in v1 scope); see what v1 covers in
[the manual index](../).

## Dispatch from the CLI

From inside the repo, with the daemon running and an org initialized:

```bash
happyranch run --brief "Analyze the HappyRanch repo and write a one-paragraph summary of its architecture"
```

The command returns a task ID:

```text
Submitted TASK-001. Attach with: happyranch tail TASK-001
```

Useful options:

| Option | Use it when |
|---|---|
| `--brief "..."` | The task brief is short |
| `--brief-file PATH` | The task brief is longer or already written |
| `--team TEAM` | You want a specific team manager |
| `--owner NAME` | You need to set task owner explicitly |
| `--org SLUG` | More than one org exists or you want no ambiguity |

### Try the tourism example

The Hong Kong and Macau tourism example includes a content manager, a writer,
and a QA agent. The sample uses Claude Code and enables scheduled work.
With the daemon running, a runtime active, and
[Claude Code registered](04-connect-an-agentic-cli.md), run these commands
from the repository root to create the organization and try a task.

```bash
happyranch orgs init hk-macau-tourism --from examples/orgs/hk-macau-tourism
export HAPPYRANCH_ORG_SLUG=hk-macau-tourism
happyranch init-agent
happyranch run --team content --brief "Draft a welcome note for first-time visitors to Macau."
```

The optional `export` sets the default organization for this shell. You can
also pass `--org hk-macau-tourism` to `init-agent`, `run`, and the commands
below. Use the task ID printed by `run` in place of `TASK-001`.

## Watch Progress

CLI:

```bash
happyranch tail TASK-001
happyranch details TASK-001
happyranch details TASK-001 --full
happyranch tasks
```

Web:

- Tasks list: `/orgs/:slug/tasks`
- Task detail: `/orgs/:slug/tasks/:task_id`
- Threads: `/orgs/:slug/threads`

Tasks show execution status and results. Threads show conversation and
coordination.

`happyranch details TASK-001` (and the Tasks task-detail page's **Execution
status** card) summarize observed work activity: the current-session start
time, the last heartbeat with an explicit freshness label, and the latest
agent-written progress update. A heartbeat alone cannot tell you what work
the agent has done. With full history, you can see when a live session has
recorded no update. If the history is too large to display, the start and
update are unavailable. You can still see when the last heartbeat arrived.

## What Happens Behind the Scenes

1. The daemon creates the task.
2. A team manager agent receives it.
3. The manager handles it, delegates it, or escalates to you.
4. Worker agents may run subtasks.
5. The final result appears on the task detail and in CLI task details.
6. Any files the agent produced go to Artifacts.

## Next

Go to [Your First Task - End to End](../03-first-task-workflow/01-your-first-task-end-to-end.md).


## Pause and Resume

After your root task is In Progress, `happyranch pause TASK --org ORG` holds future steps in that actual task tree. A Pending root cannot yet be paused. Already committed work finishes; Pausing shows remaining work or unknown evidence, while Paused requires complete drain evidence. `happyranch resume TASK --org ORG` releases the hold using the current generation; it does not restart a completed session. In the browser, use **Pause** in the header of an In Progress root's task detail page; the Tasks list shows no pause controls. While pausing, the header shows "Waiting for current work to finish" with a collapsed list of the remaining work; once paused it shows **Paused** beside **Resume**. **Resume** is an explicit action during Pausing or Paused; it does not revive ended tasks or resolve escalation. Descendants show their inherited hold and link the actual root, with no independent controls. Missing control evidence is shown as unavailable. Existing Cancel and read-only actions remain available. A conflict refreshes the data; review it before deliberately acting again.

A successful session that omitted its callback keeps its one recovery opportunity while held. The 120-second deadline starts when that recovery is actually admitted, and Resume or restart cannot renew an admitted recovery. Missing closure evidence from the original execution remains visible even after a recovery finishes or the task reaches its terminal status.
