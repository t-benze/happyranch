"""Private pre-launch selection for a supervised sub-thread attempt."""
from __future__ import annotations

from dataclasses import dataclass, field
import re
import subprocess

from runtime.adapters import get_builtin_catalog
from runtime.adapters.codex import CodexAdapter
from runtime.config import settings
from runtime.orchestrator._paths import OrgPaths
from runtime.orchestrator.executor_registry import (
    build_executor, get_registry, validate_reasoning_selection,
)
from runtime.orchestrator.executors import CodexExecutor, _callee_env, _resolve_binary
from runtime.orchestrator.prompt_loader import load_agent
from runtime.orchestrator.team_move import PermanentAgentIdentity
from runtime.org_secrets.diagnostics import SessionEnvironment
from runtime.org_secrets.session import check_environment_budget
from runtime.platform.session_backend import LaunchSpec


@dataclass(frozen=True)
class _ChildLaunchSpec(LaunchSpec):
    """Final grant refresh uses dataclasses.replace, so enforce this on both builds."""

    env: SessionEnvironment | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if not isinstance(self.env, SessionEnvironment):
            raise ValueError("missing child session environment")
        # --stdio alone still resolves the user's persisted remote-control state.
        self.env["CODEX_INTERNAL_APP_SERVER_REMOTE_CONTROL_DISABLED"] = "1"
        check_environment_budget(self.env)


@dataclass(frozen=True, repr=False)
class ChildLaunch:
    """Keep assignment alongside the spec, outside process inputs and diagnostics."""

    identity: PermanentAgentIdentity
    profile: str
    model: str | None
    reasoning_effort: str | None
    spec: LaunchSpec


def build_child_launch(
    *, paths: OrgPaths, identity: PermanentAgentIdentity, session_id: str,
) -> ChildLaunch:
    """Caller owns the live org, fresh invocation, preparation and final rechecks."""
    if not isinstance(session_id, str) or not re.fullmatch(r"sess-[0-9a-f]{32}", session_id):
        raise ValueError("invalid child runtime session")
    slug, name = identity.org_slug, identity.agent_id
    if (not re.fullmatch(r"[a-z0-9-]{1,40}", slug) or paths.root.name != slug
            or not re.fullmatch(r"[a-z0-9_]{1,64}", name)):
        raise ValueError("invalid child workspace identity")
    workspace = paths.workspaces_dir / name
    definition = paths.agents_dir / f"{name}.md"
    if not workspace.is_dir() or workspace.resolve() != workspace:
        raise ValueError("unavailable or aliased child workspace")
    if not definition.is_file() or definition.resolve() != definition:
        raise ValueError("unavailable or aliased child assignment")
    try:
        agent = load_agent(paths, name)
    except ValueError:
        raise ValueError("invalid child assignment") from None
    if agent is None:
        raise ValueError("missing child assignment")

    profile = agent.executor.lower()
    registered = get_registry().get_profile(profile)
    descriptor = next((d for d in get_builtin_catalog() if d.name == profile), None)
    if (registered is None or descriptor is None or descriptor.adapter_cls is not CodexAdapter
            or registered.kind != descriptor.kind or registered.name != profile
            or registered.command_adapter_id != descriptor.command_adapter_id
            or registered.workspace_adapter_id != descriptor.workspace_adapter_id):
        raise ValueError("unsupported child profile")
    executor = build_executor(profile, settings, paths)
    if (type(executor) is not CodexExecutor or executor._profile_name != profile
            or type(executor._adapter) is not CodexAdapter):
        raise ValueError("unsupported child adapter")

    model, effort = agent.model, agent.reasoning_effort
    try:
        validate_reasoning_selection(profile, model, effort)
    except ValueError:
        raise ValueError("invalid child model or effort selection") from None
    if model is not None and (not model.isprintable() or model.strip() != model):
        raise ValueError("unsafe child model selection")

    argv = executor._adapter.child_stdio_argv(
        cli_path=_resolve_binary(profile), sandbox_mode=executor._sandbox_mode,
    )
    spec = _ChildLaunchSpec(
        argv=argv, cwd=str(workspace),
        env=_callee_env(org_slug=slug, workspace=workspace, session_id=session_id),
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=False,
    )
    return ChildLaunch(identity, profile, model, effort, spec)
