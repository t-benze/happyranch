# Escalations

**Purpose:** Understand what to do when an agent stops and asks for a founder
decision.

## What an Escalation Means

An escalation is not a failure. It means the agent reached a point where it
should not guess: unclear scope, missing authority, a policy question, a risky
action, or a decision only you can make.

The task pauses until you resolve it. Read the **Escalation reason** to see
what happened, what work is blocked and why the agent needs your authority.
**Decision requested** states the question. **Recommendation** gives the
agent’s proposed next step. Check the cause against the latest task result
before deciding.

**Automatic escalation** explains a runtime decision separately. If the
agent’s request was incomplete or the runtime cannot verify which result
caused the escalation, you may see only this explanation. Earlier requests
and recommendations do not authorize the next action.

![placeholder: escalated task detail with Continue and Cancel actions](TODO)

## Web Resolution

On the task detail page, the stable web actions are:

- **Continue:** provide the answer or rationale the agent needs, then resume.
- **Cancel:** stop the task. The task ends as cancelled, not failed.

Use Continue when the work should proceed with new input. Use Cancel when the
work should stop.

If a prior turn is unresolved, Continue may be unavailable. The task stays
escalated and your draft stays in the task dialog or **Waiting on you**.
Review the task record before choosing Cancel or using Supersede in the CLI.
If the current result is too large to verify, the automatic explanation
identifies the task to inspect. A previous request cannot answer it.

After Continue or Cancel, the current request clears even when the full
history is too large to show. The original records remain stored. If the
task escalates again, review the new request.

## CLI-Only: Supersede

There is a third resolution path today: **Supersede**. It replaces the paused
task with a successor task carrying a new brief.

Supersede is **CLI-only** in this v1 content:

```bash
happyranch resolve-escalation --task-id <task_id> --decision supersede --brief "<new brief>"
```

Do not present Supersede as a web action unless the web task action bar exposes
it later.

## CLI Resolution

```bash
happyranch resolve-escalation --task-id <task_id> --decision continue
happyranch cancel <task_id>
```

Note: `resolve-escalation` takes the task via the required `--task-id` flag
(not a positional argument). `cancel` takes the task ID positionally.

`cancel` is a separate CLI verb. It is not a `resolve-escalation` decision.

## Related Approval Path

If the agent asks permission to run a background subprocess, that may appear as
a review-required job instead of a normal escalation. Use the Jobs surface for
that approval.

## Grounded Technical Facts

- The web task action bar exposes Continue and Cancel.
- CLI `resolve-escalation --decision` accepts `continue` and `supersede`.
- Supersede requires a new brief through `--brief` or `--brief-file`.
- Task cancellation uses `happyranch cancel <task_id>`.
