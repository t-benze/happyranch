# Discuss a task in a thread

| Field | Value |
| --- | --- |
| Status | draft |
| Owner | Product Lead |
| Date | 2026-12-17 |
| Source Links | THR-441 · Founder #1 and #5 · proposals #2–4 · replaces the v0.1 review copy in #7 · TASK-22336 · [source reviewed](https://github.com/t-benze/happyranch/commit/f7c520469b69ea9dad746bc19f42d1c3624d75c9) |
| Commitment Boundary | analysis-only |
| Founder Decisions | Ruled in #5 — prepare the PRD. Required — decide who can link a tree, who may receive it and what result may be shared. No build approval. |

**Recommendation · v0.2** — Let the Founder start a thread or choose an existing one. Keep the question attached to the exact step and give the whole task tree one permanent discussion.

## Problem

The Founder reports that work starts outside threads even though most conversation happens there. Manually copying an ID can lose the context of a failure and leave the Founder checking back for the result. We have no frequency estimate.

## Users and workflow

The Founder opens the failed **Check addresses** step, selects **Discuss task → Link to an existing thread** and picks **Import review**. The preview names **Customer import** as the running top-level task. The Founder asks “Why did this fail?” and selects **Link and send**. The message links to **Check addresses**. A sibling leads back to **Import review**, where the import’s final status appears once if sharing remains safe.

Without a project discussion, the Founder chooses **Start a thread**, reviews the recipient, edits the subject and selects **Create thread and send**. If the import has finished, the question includes the previewed outcome.

## Current behavior

Verified in source at `f7c520469`. Deployment was not tested.

- [New task](https://github.com/t-benze/happyranch/blob/f7c520469b69ea9dad746bc19f42d1c3624d75c9/web/src/features/tasks/NewTaskDialog.tsx#L55-L67) and [`happyranch run`](https://github.com/t-benze/happyranch/blob/f7c520469b69ea9dad746bc19f42d1c3624d75c9/cli/commands/tasks.py#L177-L231) submit tasks without a thread. Todo firings, Work Hours routines, workspace cleanup and Knowledge Distill can also create independent roots. [Jobs](https://github.com/t-benze/happyranch/blob/f7c520469b69ea9dad746bc19f42d1c3624d75c9/runtime/daemon/routes/jobs.py#L219-L249) belong to existing tasks.
- The roots-only [Tasks list](https://github.com/t-benze/happyranch/blob/f7c520469b69ea9dad746bc19f42d1c3624d75c9/web/src/features/tasks/TasksPage.tsx#L9-L21) has a [Thread column](https://github.com/t-benze/happyranch/blob/f7c520469b69ea9dad746bc19f42d1c3624d75c9/web/src/features/tasks/TaskListRow.tsx#L180-L256) with an ID link or dash and no row menu. [Task details](https://github.com/t-benze/happyranch/blob/f7c520469b69ea9dad746bc19f42d1c3624d75c9/web/src/features/tasks/TaskDetailPage.tsx#L895-L912) show the thread in a side panel when available. [Linked tasks](https://github.com/t-benze/happyranch/blob/f7c520469b69ea9dad746bc19f42d1c3624d75c9/web/src/features/threads/ThreadsPage.tsx#L1829-L1872) shows direct dispatches and valid root revisits.
- [Origin lookup](https://github.com/t-benze/happyranch/blob/f7c520469b69ea9dad746bc19f42d1c3624d75c9/runtime/infrastructure/db/tasks.py#L100-L156) follows complete root revisit chains of up to 200 records. A retry can have an `originating_thread_id` even when `dispatched_from_thread_id` is empty. This lookup skips ordinary children. Composing a thread from a task, posting there or citing an ID establishes no dispatch origin.
- [Native terminal updates](https://github.com/t-benze/happyranch/blob/f7c520469b69ea9dad746bc19f42d1c3624d75c9/runtime/orchestrator/run_step.py#L6257-L6433) depend on the original dispatch audit and an open thread. They can invoke the dispatcher. Children report to their parent. Escalation is separate. A later link has no such delivery mechanism.
- [Mentions](https://github.com/t-benze/happyranch/blob/f7c520469b69ea9dad746bc19f42d1c3624d75c9/runtime/daemon/routes/threads.py#L2509-L2579) route replies without limiting readership. The Founder and [guest seats](https://github.com/t-benze/happyranch/blob/f7c520469b69ea9dad746bc19f42d1c3624d75c9/docs/agent-guides/contracts/threads-and-naming.md#guest-seats-thr-362-slice-1) sit outside the agent roster. When a guest joins, their invitation can give them the entire message history or only messages since invitation. Guest reads omit structured system payloads.

## Goals and success signal

Ask without copying an ID, reopen the exact step and see the result without polling. In **4 of 4** eligible cases (new or existing thread × running or finished root), verify both directions after reload and count exactly one destination, one Founder message and one root outcome per case. Any duplicate, unconfirmed disclosure or unintended work start fails acceptance.

## Proposed phase scope

**V1** covers existing and future tasks in the web app, including failed and completed work. Enforce Founder-only linking on the server. Many trees can share a thread.

**Non-goals and no-list.** No automatic threads for unattended runs, bulk backfill, relinking, thread-side picker or changes to execution or native follow-ups. Automatic creation could bury wanted conversations. Revisit defaults by source once demand is known.

## Proposed functional requirements

1. **Find the discussion.** Offer **Discuss task** in the detail header and empty Thread cell. Preserve row navigation. Show **Open thread** on the root and its visible descendants for an existing destination. Keep the ID in the column and detail panel and group the root by thread. Open archived history read-only. If access or origin is uncertain, show **Discussion unavailable** with a reason and retry.
2. **Choose an audience.** Default to a new thread with an editable subject based on a shareable task label and the selected task’s eligible assignee preselected. If unavailable, require another eligible agent. Search same-organization open threads by subject or ID. Show participants and guest seats, flag an absent owner and leave existing membership unchanged. Exclude archived threads, threads with invited or joined guests, unknown audiences and dormant threads with no eligible agent. A quiet thread with eligible agents still qualifies.
3. **Preview.** Require a nonblank question or comment. Show readers, draft, destination, what will be shared and the selected task’s ID, safe label, status and direct link. Show the root ID separately alongside “This links Customer import and all its subtasks to Import review. You can’t change the thread later.” Warn about later history grants. If sharing cannot be authorized, explain why, disable sending and retain the draft.
4. **Send.** Recheck authority, organization, ancestry, destination, audience and content. Reconfirm a refreshed preview after material changes. A newly ineligible destination cannot receive the post. Commit any new thread, link and question together, then open the discussion. Cancel or confirmed rejection leaves no effects. After a lost response, recover the committed message or verify nothing was sent before retrying. If another tab wins, show its destination where authorized and retain the losing draft unsent.
5. **Report once.** For a finished root, include its exact status, link and safe previewed summary with the question. Label a missing or withheld summary. For a live root, preview the rule and post only its final status and link once it finishes. If the root finishes during confirmation, refresh for approval unless the link already committed. In that case send only the delayed update. No replay, extra alert or dispatcher invocation.
6. **Recheck delivery.** Before posting a delayed result, verify the same readers, permissions, content safety and open thread. Withhold it after an audience change, archive or loss of access. Show **Result not shared** and why on the task. Keep the result accessible there. Never reroute or replay on resume. Show uncertain delivery separately and reconcile before any retry.

## Proposed data and provenance requirements

- Follow stored parents through any hidden workflow tasks. Keep dispatch history and derived origin intact. Record the linking Founder, time, root, selected task, destination, message, confirmed audience and delivery state separately. List the root once in **Linked tasks**.
- Honor direct and derived associations first. Child retries follow actual parents. A separate revisit, replacement or superseding root keeps any native association but never inherits a manual link. Never infer a destination from text. Incomplete, cyclic or conflicting history blocks linking. If two destinations disagree, never pick one automatically.
- Use recorded root status and the stored outcome, never a child rollup. `pending`, `in_progress` (including waits and holds) and `escalated` are unfinished. Preserve `completed`, `failed`, `cancelled` and `superseded` distinctly. Child failures and workflow returns cannot substitute for a root result.
- Check access on every click. Exclude raw briefs, logs, attachments, hidden instructions and output paths. Screen brief-derived labels and notes before sharing. Use an authorized ID alone if a label is unsafe. The Founder’s comment follows normal reply routing. Card and result text never route mentions. The link itself grants no rights or membership and never dispatches, retries, resumes or resolves work.

## Acceptance criteria

| Given | Observable result after reload |
| --- | --- |
| Running root → new thread | One thread opens. The root links back and its later result appears once. |
| Running root → existing thread | No new thread or members. One later result identifies the right root among several. |
| Finished root → new thread | The question includes exactly the previewed outcome. No follow-up event. |
| Finished root → existing thread | Same inline outcome, no duplicate alert. A missing summary leaves an accurate status and link. |
| Failed child, sibling and child retry | Card opens the failed step. All lead to the same thread. Only the root reports. |
| Retry with blank dispatch, separate successor or conflicting history | Reuse verified origins, evaluate independent roots separately and block ambiguity or second links. |
| Cancel, lost authority, cross-org target, no eligible agent, guest invite or stale audience | Zero unconfirmed posts, links, membership changes or empty threads. Failure retains text. |
| Competing tabs, lost response or finish during send | One winning link, one question, one outcome. No silent resend or switch. |
| Later history invite or forward would expose protected content | No disclosure. If protection cannot be guaranteed, the initial send is unavailable. |
| Readers change or thread archives before completion | No delayed post. Task shows withheld delivery. Reopening sends nothing. |

## Open decisions and risks

1. **Who links what?** Recommend Founder-only, one permanent destination per tree. Choosing the wrong discussion also sends the parent’s result there. Step-only links reduce that exposure but split the discussion.
2. **What may be shared?** Recommend internal audiences only, reviewed summaries for finished work and status plus a link for future outcomes. Readers need a click for detail. Before planning, confirm that later history grants and forwarding can respect the approved audience, including for the question itself. If that cannot be ensured, block both paths. A preview alone cannot protect past messages.

Product owns this draft. The Founder decides scope and commitments. The Engineering Manager plans only after scope is locked. QA and Product would verify these cases. No implementation, rollout or timeline is authorized.
