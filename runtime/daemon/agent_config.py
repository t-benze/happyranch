"""Per-agent workspace configuration (agent.yaml).

THR-095 (founder ruling option B): org/agents/<name>.md frontmatter is now
the SINGLE authoritative store for executor / repos / model.  agent.yaml
persistence for those three fields is DEPRECATED — no new writes target
agent.yaml, and the ORG-agent read paths (orchestrator resolvers,
thread_runner, dream_runner, list_agents) all read from AgentDef (.md).

The legacy ``agent.yaml`` writer helpers were removed after supported writes
moved to AgentDef frontmatter.  The ``load_agent_config`` reader remains for
the one-shot migration (``migrate_agent_yaml_to_frontmatter``) and for the
``set_agent_executor`` route's before/after display.

Retired system_assistant workspaces keep legacy agent.yaml inert. The reserved
name is excluded before any YAML read or migration sentinel write.
"""
from __future__ import annotations

from pathlib import Path

import yaml

DEFAULT_EXECUTOR = "claude"


def load_agent_config(workspace: Path) -> dict:
    """Parse workspace/agent.yaml, returning {} if missing.

    Existing configs that omit `executor` still behave as if they selected
    Claude Code.
    """
    path = workspace / "agent.yaml"
    if not path.exists():
        return {}
    config = yaml.safe_load(path.read_text()) or {}
    config.setdefault("repos", {})
    config.setdefault("executor", DEFAULT_EXECUTOR)
    return config


def migrate_agent_yaml_to_frontmatter(
    paths,
    *,
    workflow_authority=None,
) -> dict[str, str]:
    """Run the one-shot migration as one coordinator-owned writer batch."""
    if workflow_authority is None:
        return _migrate_agent_yaml_to_frontmatter(paths, authority_change=None)
    with workflow_authority.writer_interval(
        publisher="agent_yaml_frontmatter_migration",
    ) as authority_change:
        return _migrate_agent_yaml_to_frontmatter(
            paths,
            authority_change=authority_change,
            db=workflow_authority._db,
        )


def _migrate_agent_yaml_to_frontmatter(
    paths,
    *,
    authority_change,
    db=None,
) -> dict[str, str]:
    """One-shot idempotent reconcile: copy agent.yaml executor/repos/model
    into org/agents/<name>.md frontmatter for every org agent with a workspace.

    agent.yaml is the DE-FACTO OPERATIVE truth today, so this is the
    parity-preserving direction.  It also REPAIRS known live drift
    (e.g. engineering_manager.md repos:{} while agent.yaml has happyranch).

    NUANCE: when agent.yaml has no model key, CLEAR .md.model — do NOT
    preserve a stale .md.model the live spawn never used.
    Copy executor verbatim (default 'claude' if absent), repos verbatim.

    CONSUMPTION: after copying values into .md (or confirming they already
    match), the agent.yaml is DELETED and a ``.agent_yaml_consumed``
    sentinel file is written in the workspace.  The sentinel is the
    DURABLE one-shot gate — even if agent.yaml is later recreated, the
    next daemon startup skips the agent entirely.  This closes the
    reviewer-proven breach where a stale/edited agent.yaml could re-win
    on subsequent startups.

    FENCE: retired system_assistant legacy data is inert and is NOT
    an org agent — it is always skipped.

    Returns a dict of agent_name -> outcome for logging.

    Safe to run every daemon startup (sentinel makes it a no-op after
    first run).
    """
    import logging
    import os
    import tempfile
    from contextlib import nullcontext

    from runtime.orchestrator.agent_def import AgentDef, render_agent_text
    from runtime.orchestrator.prompt_loader import load_agent

    _logger = logging.getLogger(__name__)
    results: dict[str, str] = {}
    agents_dir = paths.agents_dir
    workspaces_dir = paths.workspaces_dir

    if not workspaces_dir.exists():
        return results

    for workspace_entry in sorted(workspaces_dir.iterdir()):
        if not workspace_entry.is_dir():
            continue
        agent_name = workspace_entry.name
        workspace = workspace_entry

        yaml_path = workspace / "agent.yaml"
        consumed_sentinel = workspace / ".agent_yaml_consumed"

        # Sentinel check: if this workspace was already consumed by a
        # prior migration run, skip even if agent.yaml reappears.  The
        # sentinel is the durable proof that .md is now the single
        # authoritative store.
        if consumed_sentinel.exists():
            results[agent_name] = "skipped (already migrated)"
            continue

        if not yaml_path.exists():
            # Org-agent workspace with no agent.yaml on first post-cutover startup:
            # lock .md as authoritative one-shot by writing the sentinel NOW.
            # Otherwise a later agent.yaml could re-win on a subsequent startup.
            if agent_name != "system_assistant":
                agent_def = load_agent(paths, agent_name)
                if agent_def is not None:
                    consumed_sentinel.write_text("")
                    results[agent_name] = "locked (no agent.yaml, org agent)"
            continue

        try:
            # FENCE retired system_assistant before any YAML read. Preserve
            # legacy bytes and links; never consume or repair this reserved
            # workspace name or create its migration sentinel.
            if agent_name == "system_assistant":
                results[agent_name] = "skipped (system_assistant)"
                continue

            agent_def = load_agent(paths, agent_name)
            if agent_def is None:
                _logger.warning(
                    "migrate_agent_yaml: agent %s has workspace but no .md — skipping",
                    agent_name,
                )
                results[agent_name] = "skipped (no .md)"
                continue

            cfg = load_agent_config(workspace)
            # Check the raw values before falsey YAML scalars can masquerade
            # as defaults, even when the fallback would compare unchanged.
            yaml_executor = cfg.get("executor", DEFAULT_EXECUTOR)
            yaml_model = cfg.get("model")
            if not isinstance(yaml_executor, str):
                results[agent_name] = "error: executor must be a string"
                continue
            if yaml_model is not None and not isinstance(yaml_model, str):
                results[agent_name] = "error: model must be a string or null"
                continue
            yaml_executor = yaml_executor or DEFAULT_EXECUTOR
            yaml_model = yaml_model or None  # legacy empty string clears
            executor_changed = agent_def.executor.lower() != yaml_executor.lower()

            # Preserve optional selection on unrelated import; clear on CLI change.
            effort = None if executor_changed else agent_def.reasoning_effort
            from runtime.orchestrator.executor_registry import validate_reasoning_selection
            provider = None if executor_changed else agent_def.model_provider
            try:
                if not yaml_executor.strip():
                    raise ValueError("executor cannot contain only whitespace")
                if yaml_model is not None and not yaml_model.strip():
                    raise ValueError("model cannot contain only whitespace")
                validate_reasoning_selection(yaml_executor, yaml_model, effort, provider)
            except ValueError as exc:
                # A refused tuple has not started a mutation. Leave it for correction.
                results[agent_name] = f"error: {exc}"
                continue

            yaml_repos = dict(cfg.get("repos") or {})
            repos_changed = agent_def.repos != yaml_repos
            model_changed = agent_def.model != yaml_model

            if not (executor_changed or repos_changed or model_changed):
                # Already in sync — consume agent.yaml so a later stale/
                # edited agent.yaml can NEVER re-win on a subsequent startup.
                try:
                    yaml_path.unlink()
                except FileNotFoundError:
                    pass
                # Write durable sentinel so even if agent.yaml is recreated
                # the next startup skips this agent entirely.
                consumed_sentinel.write_text("")
                results[agent_name] = "unchanged (consumed)"
                continue

            # A legacy import has no thread owner for an audited invalidation.
            # Refuse the import before replacing bytes if a pair could survive it.
            if executor_changed and db is not None:
                if db.execute(
                    "SELECT 1 FROM thread_participants WHERE agent_name = ? AND "
                    "(agent_session_id IS NOT NULL OR last_resumed_seq != 0) LIMIT 1", (agent_name,),
                ).fetchone():
                    results[agent_name] = "skipped (retained thread sessions require an audited executor switch)"
                    continue

            # Build the reconciled AgentDef
            updated = AgentDef(
                name=agent_def.name,
                team=agent_def.team,
                role=agent_def.role,
                executor=yaml_executor,  # type: ignore[arg-type]
                allow_rules=agent_def.allow_rules,
                repos=yaml_repos,
                enrolled_by=agent_def.enrolled_by,
                enrolled_at_task=agent_def.enrolled_at_task,
                enrolled_at=agent_def.enrolled_at,
                system_prompt=agent_def.system_prompt,
                description=agent_def.description,
                reasoning_effort=effort,
                model_provider=provider,
                model=yaml_model,  # None when agent.yaml had no model key
            )

            # Atomic write via tempfile + os.replace. The enclosing batch owns
            # the process gate across scanning, but the durable lease covers
            # only this synchronous canonical mutation.
            active_path = agents_dir / f"{agent_name}.md"
            fd, tmp = tempfile.mkstemp(
                prefix=f".{agent_name}.", suffix=".md", dir=str(agents_dir),
            )
            try:
                mutation = (
                    authority_change.canonical_change()
                    if authority_change is not None
                    else nullcontext()
                )
                with mutation:
                    with os.fdopen(fd, "w") as fh:
                        fh.write(render_agent_text(updated))
                    os.replace(tmp, active_path)
            except Exception:
                try:
                    os.unlink(tmp)
                except FileNotFoundError:
                    pass
                raise

            changes = []
            if executor_changed:
                changes.append(f"executor: {agent_def.executor} -> {yaml_executor}")
            if repos_changed:
                changes.append("repos updated")
            if model_changed:
                changes.append(f"model: {agent_def.model!r} -> {yaml_model!r}")

            # Consume agent.yaml: delete it AND write a durable sentinel.
            # The sentinel prevents a later stale/edited agent.yaml from
            # regaining authority on a subsequent daemon startup.
            try:
                yaml_path.unlink()
            except FileNotFoundError:
                pass
            consumed_sentinel.write_text("")

            outcome = "migrated (" + "; ".join(changes) + ")"
            results[agent_name] = outcome
            _logger.info("migrate_agent_yaml: %s — %s", agent_name, outcome)

        except Exception as exc:
            if authority_change is not None:
                authority_change.native_disposition.uncertain = True
            _logger.warning("migrate_agent_yaml: %s — error: %s", agent_name, exc)
            results[agent_name] = f"error: {exc}"

    return results
