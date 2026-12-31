from __future__ import annotations

from runtime.models import StepRecord
from runtime.identities.presentation import identity_display


_ESCALATION = (
    "**escalate** — founder intervention, structural roots only. These are completion file fields. "
    "Use your own task, session and agent. Include any required policy assessment beside decision.\n"
    "```json\n"
    r'{"status": "completed", "summary": "Raise the five-job cap to six?\nI recommend one replacement after independent verification.", "decision": {"action": "escalate", "escalation": {"trigger": "TASK-102 failed at 03:40 UTC before timing capture.", "blocked_work": "Three jobs need timing evidence.", "authority_gap": "Approval covers only proven timing misses.", "decision_requested": "Raise the five-job cap to six?", "recommendation": "I recommend one replacement after independent verification."}}}'
    "\n```\n"
    "Provide five distinct nonblank strings. Name the current result, time, blocked work and authority gap. "
    "The server composes reason. Start summary with the exact decision requested, a newline and the "
    "recommendation. Separate optional context by a blank line. Never use a JSON summary or a job wait. "
    "On invalid_escalation correct only in the same live uncommitted ordinary session. Never switch "
    "actions or retry after recovery, closure, replacement or transport uncertainty.\n"
)


def build_capabilities_prompt(
    agents: list[dict],
    step_number: int,
    prior_steps: list[StepRecord] | None = None,
    manager_name: str = "team_manager",
    self_only: bool = False,
    reviewer_agents: list[str] | None = None,
    name_metadata=None,
    reviewer_configuration_state: str = "invalid",
    missing_reviewer_agents: list[str] | None = None,
    workflow_start_available: bool = False,
    workflow_start_v2_discovery: bool = False,
) -> str:
    """Build the prompt sent to a task owner for each decision step.

    The task brief is NOT rendered here — it is carried in the outer
    ``Parameters.brief`` block built by ``Orchestrator._build_agent_prompt``.
    Re-emitting it here would duplicate the brief in every manager spawn.

    ``agents`` is a list of dicts with keys: name, description.
    ``manager_name`` is the agent name of the calling manager; it is used to
    address the manager by role in the prompt (e.g. "You are the Content Manager.").
    The default value is a generic placeholder for tests; live callers in
    ``run_step._build_agent_prompt`` always pass the actual manager name.
    ``self_only`` suppresses the team roster and restricts delegation to self.
    """
    if reviewer_configuration_state == "none":
        reviewer_notice = ("No reviewer configured. Configure reviewer agents in Settings if needed. "
                           "Explicit expect_verdict and your team's required review process still apply.\n")
    elif reviewer_configuration_state == "missing":
        reviewer_notice = ("Configured reviewer unavailable: " + ", ".join(missing_reviewer_agents or [])
                           + ". Repair reviewer configuration in Settings before delegation or advancement.\n")
    elif reviewer_configuration_state == "invalid":
        reviewer_notice = "Reviewer configuration invalid. Repair it in Settings before delegation or advancement.\n"
    else:
        reviewer_notice = (
            "Configured reviewer agents: " + ", ".join(repr(a) for a in reviewer_agents or [])
            + '. Every reviewer leg MUST declare expect_verdict: "APPROVE"; omission is a HARD REJECT '
            'before any child spawns. Only explicit APPROVE advances downstream; REQUEST_CHANGES, REVISE, '
            'BLOCK, PASS and missing verdict never advance.\n'
        )

    attributes_guidance = (
        "Optional `attributes` is a native JSON object on delegate, each fanout/parallel child, "
        "and each then leg. Discover current keys/rubrics with `happyranch attributes list/show`. "
        "Supply each task's OWN values; omission/{} means empty admission, null/non-objects refuse. "
        "No parent, sibling, carrier or linked-retry values are inherited; re-supply retry values. "
        "All child and saved-leg maps validate before any child allocation; one bad map rejects "
        "the whole decision with keyed feedback. Saved legs revalidate current definitions at creation; "
        "refusal creates no leg and wakes the owning manager. The original deciding agent is the actor. "
        "A pipeline child's map belongs to its carrier; its implicit first executable leg has empty "
        "attributes, and each later leg uses its own map. Example: "
        '`{"action":"delegate","agent":"<target_agent_id>","prompt":"...","attributes":{"effort":4},'
        '"then":[{"agent":"<next_agent_id>","prompt":"...","attributes":{"effort":2}}]}`.\n'
    )

    pretty = manager_name.replace("_", " ").title()  # "content_manager" -> "Content Manager"
    if self_only:
        me = manager_name
        sections = [
            "## Your Orchestration Capabilities\n",
            f"You own this task ({me}). You can do the work yourself in this "
            "session, OR break it into a sequence of sub-tasks that YOU "
            "execute — each sub-task is a fresh session you'll be woken from "
            "when it finishes, so you can decide the next step with a clean "
            "context.\n",
            "### Response Format (MANDATORY)\n",
            "Your completion payload MUST include a top-level `decision` field "
            "(a single JSON object). If you omit it, the task escalates to the "
            "founder — the orchestrator will NOT infer intent from prose.\n",
            "Choose EXACTLY ONE shape:\n",
            "**delegate** -- spawn the next sub-task (assigned to YOURSELF):",
            "```json",
            f'{{"action": "delegate", "agent": "{me}", "prompt": "<instructions for the next sub-task>"}}',
            "```",
            "The `agent` MUST be yourself "
            f"(`{me}`) — you may only delegate sub-tasks to yourself.\n",
            "**done** -- the whole task is complete:",
            "```json",
            '{"action": "done", "summary": "<what was accomplished>"}',
            "```\n",
            _ESCALATION,
            "**fanout** (`parallel` accepted as alias) -- NOT available in "
            "self-only mode. "
            "Fan-out (spawning N parallel sub-tasks across multiple agents, "
            "width 2–8) is a team-manager-only capability. "
            "If you need parallel work, delegate sequentially or escalate to "
            "your parent.\n",
            attributes_guidance,
            "### Reviewer configuration\n",
            reviewer_notice,
            "### Constraints\n",
            f"- This is orchestration step {step_number}.",
            "- Org-specific authority limits come from your role_guidance / "
            "system prompt — escalate anything outside them.",
        ]
        if prior_steps:
            sections.append("\n### Prior Steps\n")
            for step in prior_steps:
                status = "OK" if step.success else "FAILED"
                sections.append(
                    f"**Step {step.step_number}** [{step.agent}] {step.action} -- "
                    f"{step.result_summary} ({status})"
                )
        return "\n".join(sections)
    sections = [
        "## Your Orchestration Capabilities\n",
        f"You are the {pretty}. Analyze the brief above and decide what to do next.",
        "You can explore the codebase, analyze code, and do research yourself in this session.",
        "You can also delegate work to your team.\n",
        "### Available Agents\n",
        "| Agent | Role |",
        "|-------|------|",
    ]

    for agent in agents:
        sections.append(f"| {identity_display(name_metadata, agent['name'])} | {agent['description']} |")

    sections.extend([
        "\n### Response Format (MANDATORY)\n",
        "Your completion payload MUST include a top-level `decision` field "
        "containing a single JSON object: the structured next-step action for "
        "the orchestrator. The `summary` field is prose describing what "
        "happened (for audit logs and founder visibility); the `decision` "
        "field is what the orchestrator acts on.\n",
        "If you omit `decision`, your task will escalate to the founder — "
        "the orchestrator will NOT guess intent from your prose `summary`. "
        "That guardrail exists because prose-as-decision was the root cause "
        "of past silent-approve bugs.\n",
        "Choose EXACTLY ONE `decision` shape below:\n",
        '**delegate** -- Assign work to an agent:',
        "```json",
        '{"action": "delegate", "agent": "<agent_name>", "prompt": "<detailed instructions for the agent>"}',
        "```",
        "",
        "After failure, dispatch a fresh task by default with a complete brief",
        "and references to prior findings, failures and spent allowances.",
        "A new manager task can commission independent QA of a saved design",
        "after an earlier reviewer returned no verdict/output; that design is",
        "the assessment subject, not partial reviewer work. No cross-root",
        "ancestry repair is needed just to obtain an independent assessment.",
        "Use a linked retry only to continue partial work or account for an",
        "attempt that may still be running. Inspect relevant effects/ownership",
        "proportionately to prevent conflicting execution, without a universal",
        "reconciliation or full-census prerequisite for fresh independent work.",
        "Preserve partial edits/PRs/results, active owners, failed histories,",
        "genuine uncertainty, authorization, holds and consumed/remaining",
        "attempt/resource budgets. Fresh numbering cannot conceal failure,",
        "replenish allowances, revive terminal tasks or permit duplicate work.",
        "Terminal status or a missing PID alone proves no cleanup. Existing",
        "review, QA, hooks and guarded-merge requirements remain.",
        "For an intentional linked retry, set `revisit_of_task_id`:",
        "",
        "```json",
        '{"action": "delegate", "agent": "<agent_name>",',
        ' "prompt": "<retry brief>", "revisit_of_task_id": "<FAILED child task id>"}',
        "```",
        "",
        "This operating rule does not change installed native admission checks.",
        "A FAILED same-agent child under this parent still makes",
        "an omitted/invalid `revisit_of_task_id` a HARD REJECT. Report the real",
        "constraint if the selected route is refused; do not fabricate a link,",
        "alter history or claim fresh numbering bypasses it. Valid links use a",
        "FAILED same-agent child of this parent or a predecessor root accepted",
        "by the bounded recorded-supersession verifier. No deploy/restart or",
        "live ancestry reconciliation is required by this operating rule.\n",
        "Or, to declare a multi-leg workflow chain (auto-advances without consuming",
        "orchestration steps):",
        "",
        "```json",
        '{"action": "delegate", "agent": "dev_agent", "prompt": "Build it",',
        ' "then": [',
        '   {"agent": "senior_dev",  "prompt": "Code-review the PR.",  "expect_verdict": "APPROVE"},',
        '   {"agent": "qa_engineer", "prompt": "QA the PR.",            "expect_verdict": "PASS"}',
        ' ]}',
        "```",
        "",
        "Each leg in `then` has `agent`, `prompt`, and optional `expect_verdict`, `model`, `reasoning_effort`, `attributes`.",
        attributes_guidance,
        "`delegate` and each fanout/parallel child (including nested then legs) also accept",
        "optional `model` / `reasoning_effort`, validated for the TARGET agent's current CLI.",
        "Unset uses the target's defaults; your task override is never inherited.",
        "Invalid choices anywhere reject the whole decision before any child and return",
        "feedback naming the leg, reason and valid options. Correct it next session.",
        "Linked retries carry omitted model/effort fields; explicit null clears each independently.",
        "The orchestrator auto-advances on verdict match; mismatches, blocked subtasks,",
        "or final-leg matches wake you. Full shape: the **start-task** skill.\n",
        "### Reviewer configuration\n",
        reviewer_notice,
        "**done** -- Task is complete (or you handled it yourself):",
        "```json",
        '{"action": "done", "summary": "<what was accomplished or your findings>"}',
        "```\n",
        _ESCALATION,
        "**supersede** -- Manager root replanning:",
        "```json",
        '{"action": "supersede", "successor_brief": "<nonblank replacement brief>", "rationale": "<nonblank factual reason>", "attestation": {"recovery_reason": "<nonblank recovery reason>", "policy_product_intent_unchanged": true, "no_budget_or_external_commitment": true, "no_permission_or_cross_team_change": true, "no_schema_auth_security_privacy_or_data_access_change": true, "no_unresolved_founder_gate": true}}',
        "```",
        "Available only to the assigned manager of its currently claimed root, for any team. "
        "If a non-root manager task returns this decision, that task fails with a "
        "non-root supersede refusal and its delegated parent is woken; no successor is created. "
        "It never accepts a target, actor, team, assignment, revisit, or override field. "
        "You MUST escalate instead for policy/product intent, budget/external commitments, permissions, cross-team ownership, schema/auth/security/privacy/data access, or any unresolved Founder gate. "
        "The attestation is immutable postmortem evidence, not proof that its declarations are true and not a server-verifiable authority decision. "
        "Thread-originated roots are rejected in phase 1; dispatch handling is deliberately deferred to phase 2.\n",
        "**fanout** (`parallel` accepted as alias) -- Spawn N parallel sub-tasks "
        "(team-manager only):\n",
        "```json\n",
        '{"action": "fanout",',
        ' "children": [',
        '   {"agent": "dev_agent",    "prompt": "Investigate module A"},',
        '   {"agent": "qa_engineer",   "prompt": "Investigate module B"},',
        '   {"agent": "product_manager", "prompt": "Investigate module C"}',
        ' ],',
        ' "width_cap_ack": 3,',
        ' "join_summary": "Synthesize findings into a unified plan"}',
        "```\n",
        "Constraints:\n",
        "- Width: 2\u20138 children. Any other count fails the task at dispatch.\n",
        "- `width_cap_ack` MUST exactly match the child count.\n",
        "- `join_summary` is optional prose for the rejoin prompt.\n",
        "- NO fan-out review gate of any kind (founder ruling THR-012 msg "
        "129/131). The width cap (8) is a RESOURCE limit only; the real "
        "control over what lands is the PER-PR MERGE GATE (each mutating "
        "child opens its own PR needing reviewer APPROVE + qa PASS "
        "+ CI + founder/EM merge).\n"
        "- Children must own DISJOINT file sets (manager responsibility). "
        "Shared-file convergence routes through a SERIAL follow-up delegate "
        "after join, never a fan-out child.\n"
        "- Integration model (a): each mutating child opens its own PR; "
        "the parent join summarizes outcomes.\n"
        "- Each child may optionally carry `then` / `expect_verdict` (pipeline carrier), "
        "and `model` / `reasoning_effort` for its first leg; nested legs choose independently.\n"
        "- Apply the fresh-work default above; choose linked continuation only "
        "for partial work or a possibly running attempt. Installed retry-link "
        "checks (THR-078) remain: a FAILED same-agent child under "
        "this parent requires a valid `revisit_of_task_id`. Intentional linked "
        "retries use the same verified predecessor rules as delegate. Report "
        "mechanical refusals; do not invent links or claim a fresh-task bypass. "
        "Example linked retry child: "
        '{"agent": "dev_agent", "prompt": "<retry brief>", '
        '"revisit_of_task_id": "<FAILED child task id>"}. '
        "A missing or invalid required `revisit_of_task_id` on ANY child rejects the "
        "WHOLE fanout fail-closed before any child is spawned.\n"
        "- Children targeted at a **team manager** are decision-capable "
        "(mutating fan-out): they can return delegate-chain decisions that "
        "spawn implementation subtrees inside their branch.\n"
        "- Children targeted at regular **workers** remain read-only "
        "(they complete with a summary; their structured decisions are ignored).\n",
        "- Children spawn through the normal child/session path; the parent "
        "parks `in_progress(delegated)` with `active_fanout` set and wakes "
        "once when all children are terminal.\n",
        "- Action token: `fanout` (the alias `parallel` is also accepted).\n",
        "#### Example completion payload\n",
        "Write `${TMPDIR:-/tmp}/completion-<task_id>.json` (expand the variable first) with BOTH fields set:",
        "```json",
        "{",
        '  "task_id": "TASK-XXX",',
        '  "session_id": "<sid>",',
        f'  "agent": "{manager_name}",',
        '  "status": "completed",',
        '  "confidence": 90,',
        '  "summary": "Triaged the request and staged implementation for the subtask.",',
        '  "decision": {"action": "delegate", "agent": "<worker_agent_name>", "prompt": "<detailed instructions>"}',
        "}",
        "```\n",
        "The `summary` is prose — it can describe what you did, what you found, "
        "or why you're delegating. The `decision` is what the orchestrator executes.\n",
        "#### WRONG — no `decision` field, task will escalate\n",
        "Prose-only completion (the `decision` field is missing entirely):",
        "```json",
        "{",
        '  "task_id": "TASK-XXX",',
        '  "session_id": "<sid>",',
        f'  "agent": "{manager_name}",',
        '  "status": "completed",',
        '  "summary": "Cleanup done — closed superseded items."',
        "}",
        "```",
        "DO NOT omit `decision`. Even for a direct-action cleanup you ran "
        'yourself this step, set `decision` to `{"action": "done", "summary": '
        '"<recap>"}`. The orchestrator will NOT infer "done" from your prose '
        "`summary` — that guardrail exists because silent prose-to-decision "
        "inference masked past delegation bugs (TASK-013 / TASK-016).\n",
        "**manage-agent** -- Enroll, update, or terminate an agent:",
        "Use the manage-agent skill to write a JSON file and call `happyranch manage-agent --from-file <path>`.",
        "Successful enrollment creates an active agent immediately. "
        "This is a side-channel capability, not one of the decision shapes above — "
        "your `decision` field must use one of the supported decision shapes above.\n",
        "### Constraints\n",
        f"- This is orchestration step {step_number}.",
        "- Org-specific authority limits (budget, jurisdictional, content)"
        " come from your role_guidance / system prompt — not this capabilities"
        " block. Escalate to the founder anything outside the bounds your"
        " role describes.",
    ])

    if workflow_start_available:
        sections.extend([
            "**workflow_start** -- Available for your own ordinary manager task, subject to fresh discovery and callback admission:",
            "Read your CLI-surface GET /api/v1/orgs/ORG/workflows/sequential/start-context?session_id=SID",
            "and select an available bundled definition with Allowed settings. Preserve its exact selector and settings generation/digest.",
            "Compose with `happyranch workflows sequential start-compose --org ORG --session-id SID --from-file ABS --json`.",
            "The bounded canonical input holds definition (identity@version), settings (generation/snapshot_digest),",
            "operation_key, request, inputs and optional lower_limits. The composer only reads; it never starts a run or reports completion.",
            "Place its closed decision object, unchanged, in your OWN FINAL report-completion `decision`.",
            "Preserve composed bytes/pins and the stable key; a settings conflict never silently adopts a newer generation.",
            "@1 limits: one run per source, fixed assignments, source-terminal semantics: the source task ends when the run returns.",
            "Thread-originated ordinary tasks have only a partial thread tail, with no redelivery guarantee.",
            "Unavailable discovery grants no setup authority. Retired coding.v1 and old fresh workflow-coding-start@1/@2 stay refused.\n",
        ])

    if workflow_start_v2_discovery and not self_only:
        sections.extend([
            "@2 admission supported for your own ordinary manager task and its owned wait set.",
            "To find the supported generic catalog, page CLI GET /api/v1/orgs/ORG/workflows/sequential/start-context/v2?session_id=SID&index=1 with &after=next_after until null. Check exact &definition=identity@version without index for active presets or org workflows. Never assume Coding@3 is available. Use one eligible worker per org node and different workers on each return pair.",
            "The same read-only start-compose command accepts explicit format workflow-sequential-start-compose@2 and 1–8 workflows.",
            "Supply role_overrides with exactly one explicit eligible permanent principal for every definition role; discovery says explicit-required and lists eligible_agent_ids, with no preselection.",
            "Saved bindings and bundled defaults never fill a missing role; empty/partial/absent role arrays refuse sequential_assignment_role_required (409), with zero batch allocation.",
            "Preserve discovered settings/pins, stable member keys, explicit lower allocations and omitted/value/null step overrides.",
            "Copy its plural GenericStartCommand decision unchanged into your own genuine FINAL completion; composition starts nothing.",
            "Classic and eligible pending layouts have no run-count admission limit. Each cancellation must fit independently. Pending compatibility mode still sums reservations. The atomic 1–8 batch syntax and unchanged per-run, payload and native-journal bounds still apply.",
            "Discovery reserves nothing. Per-run limits stay pinned; no total-step cap or cross-run numeric pool applies.",
            "Held and returned runs wake only their initiator; a run return never completes the source task.",
            "Use workflow_control with workflow-sequential-control@2: run_id, operation_key, expected_cas, expected_held_event_id, action.",
            "Use offered actions only. At an org workflow return limit only cancel is available. Otherwise check retry, rebrief with bounded supplement, reassign with target_agent_id for the stopped occurrence, or cancel.",
            "Use workflow_wait with owned run_ids. consume_notifications may contain only IDs actually delivered to this SID.",
            "A notice for a currently Held run requires same-run workflow_control to consume; omission checks the stored page, [] checks nothing. See workflows skill for zero-write 409 correction and historical replay.",
            "Report Shutdown unconfirmed as a blocker. Keep effects unverified and avoid conflicting work until verified release and normal approval. Never retry automatically.",
            "On workflow_seq_workflow_shutdown_pending, correct in this SID with workflow_wait. Handle delivered notices first. Only on an empty page use run_ids=[] and consume_notifications=[] for fresh delivery.",
            "Submit genuine done after runs, ordinary dependencies and shutdown notices drain.\n",
        ])

    if prior_steps:
        sections.append("\n### Prior Steps\n")
        for step in prior_steps:
            status = "OK" if step.success else "FAILED"
            sections.append(
                f"**Step {step.step_number}** [{step.agent}] {step.action} -- "
                f"{step.result_summary} ({status})"
            )

    return "\n".join(sections)
