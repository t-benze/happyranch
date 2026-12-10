"""Shared active-agent provisioning used by creation and offline promotion."""
from __future__ import annotations

from runtime.config import Settings
from runtime.org_secrets.content import agent_definition
from runtime.orchestrator import prompt_loader
from runtime.orchestrator._paths import OrgPaths
from runtime.orchestrator.agent_def import AgentDef
from runtime.orchestrator.context_builder import ContextBuilder


def provision_active_agent(settings: Settings, paths: OrgPaths, slug: str, agent: AgentDef) -> bool:
    """Bootstrap from the canonical active definition; return repository success.

    The caller owns the creation interval or offline exclusion. Permission and
    workspace generation remain owned by the existing ContextBuilder adapters.
    """
    workspace = paths.workspaces_dir / agent.name
    workspace.mkdir(parents=True, exist_ok=True)
    ctx = ContextBuilder(settings, paths, slug=slug)
    cloned_all = True
    for repo_name, url in (agent.repos or {}).items():
        if not ctx.clone_repo(workspace, repo_name, url):
            cloned_all = False
    fresh = prompt_loader.load_agent(paths, agent.name)
    if fresh is None:
        raise ValueError('active_agent_disappeared')
    agent_definition(paths.root, fresh)
    ctx.ensure_workspace_ready(workspace, agent.name, fresh.system_prompt, provider=fresh.executor)
    ctx.create_agent_dirs(workspace, agent.name)
    return cloned_all
