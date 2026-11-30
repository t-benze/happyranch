# Authoring examples

Read this when choosing a skill's scope, drafting its instructions or checking
whether its name and description select the right requests. The package/API
contract and maintainer rules remain in [SKILL.md](../SKILL.md).

## Choose a home

| Material | Home |
| --- | --- |
| A handoff practice used repeatedly, verified in real work and agreed in a thread | A custom skill, if existing skills do not already cover it |
| A durable API limitation or Founder ruling that several agents need | Shared KB; a skill may point to the relevant entry |
| Your own debugging observation or recall pointer | Per-agent memory |
| Results and command receipts for one task | That task's output |
| A change to mandatory startup, authority or protocol behavior | The existing protocol/system-skill source and review process |

Thread agreement identifies the practice to capture. It does not grant tools,
credentials, permissions, eligibility or authority for actions described in it.
Before creating, inspect potentially overlapping skills, including their full
instructions. An existing skill's missing detail may call for an authorized
version update rather than another skill with nearly the same trigger.

## Small working template

This example drafts a summary from evidence already produced by authorized
work. Replace its domain details with the validated practice being captured.
The JSON package's `slug` would be `prepare-handoff-summary`, its catalog
`name` could be `Prepare Handoff Summary`, and its optional `description`
would exactly match the frontmatter description below.

```markdown
---
name: prepare-handoff-summary
description: Prepare an engineering handoff summary when completed work needs transfer to its next reviewer. Do not use for planning new work or writing end-user release notes.
---

# Prepare a handoff summary

## Inputs

Read the current brief, delivered change, verification receipts and the next
role's requested handoff fields. Identify missing evidence before drafting.

## Steps

1. Describe the delivered result and its scope against the brief.
2. Link the exact revision and supporting evidence for each verified claim.
3. State unresolved findings, checks not run and the next role's action.
4. Read references/checklist.md before finalizing the draft.

## Evidence of success

The next role can locate the change and receipts without reconstructing the
conversation. Each claimed check names its command and actual exit/result;
missing checks are clearly marked NOT RUN.

## Failure or escalation

If evidence is absent or contradictory, identify the gap and route the precise
question to the task owner through the existing task process. Do not invent
a passing result or expand the assignment to obtain it.
```

The linked `references/checklist.md` belongs in the submitted `references`
records, with text such as: “Can the recipient find the exact revision? Are
unverified claims marked? Is the next action clear?” Omit the link if no separate
checklist is useful. Keep essential steps in SKILL.md; references supply detail,
not an undiscoverable second workflow. Use only the flat text format and limits
in the main skill; custom packages cannot add scripts, hooks or executable assets.

## Try the description

For the example skill, inspect the name/description before reading the body and
record whether you would select it for each request:

| Request | Expected selection and reason |
| --- | --- |
| “Prepare the completed fix for the next reviewer using these receipts.” | Select: completed-work handoff |
| “Summarize the delivered revision and checks for the review leg.” | Select: same practice with different wording |
| “Plan how to implement the proposed fix.” | Do not select: planning new work |
| “Write customer release notes for this feature.” | Do not select: different audience/output |
| “Tell me the API's rate limit.” | Do not select: factual KB lookup |

Add a near-match request for any overlapping skill you found. Narrow the
description or reuse that skill if both select the same work without a useful
distinction. Check the intended input-to-output steps against actual prior
evidence too. Record wording checks separately from any execution evidence;
selection on these examples alone is not proof the workflow works.

## Save, maintain and close the loop

Read the current version before preparing an update. Use the same slug and
`skills create` command to append changed SKILL.md/reference content, resending
every reference you intend to retain; omission removes references from the new
snapshot. The server supplies the immutable version id. A valid successor
becomes current; invalid successors remain evidence without replacing the
existing pointer. Identical historical content returns `version_content_exists`.

Use the existing maintenance boundary: the still-enrolled origin, the current
executable manager of an agent-origin skill's owner team, or the explicit
Founder-assigned maintainer may append. Human-origin skills require explicit
maintainer assignment. Ask the Founder for an assignment when needed; naming a
maintainer in prose does not assign one. No extra maintainer role or version
numbering scheme is introduced by this guide.

Return to the originating thread with the saved skill id, version id, scope,
validation result and trigger-check evidence. For a new valid record, state
“Hidden — eligibility not configured” until the Founder configures eligibility.
If validation failed, report the findings and next correction rather than
presenting the skill as usable. Follow existing task/thread mechanics for that
report; saving the record does not send a thread message or grant visibility.
