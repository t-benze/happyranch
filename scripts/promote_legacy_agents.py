#!/usr/bin/env python3
"""Offline legacy agent promotion. Defaults to dry-run; never run from startup.

The operator stops all daemons/writers for this home and maintains custody until
exit. --apply also requires --confirm-cooperative-offline. No schema changes.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
from typing import Iterator

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from runtime.config import Settings  # noqa: E402
from runtime.infrastructure.org_access_fence import OrgAccessFence  # noqa: E402
from runtime.org_secrets.content import agent_definition  # noqa: E402
from runtime.orchestrator._paths import OrgPaths  # noqa: E402
from runtime.orchestrator.agent_def import AgentDef, parse_agent_file  # noqa: E402
from runtime.orchestrator.agent_setup import provision_active_agent  # noqa: E402
from runtime.orchestrator.executor_registry import get_registry, validate_reasoning_selection  # noqa: E402
from runtime.orchestrator.runtime_executor_store import load_runtime_profiles  # noqa: E402
from runtime.orchestrator.teams import TeamsRegistry  # noqa: E402
from runtime.runtime import RuntimeDir, daemon_home  # noqa: E402


@contextmanager
def offline_custody(home: Path, root: Path) -> Iterator[OrgAccessFence]:
    """Retain the original daemon-home lock and exclusive org fence together."""
    if home != home.resolve() or root != root.resolve() or home != daemon_home():
        raise ValueError('canonical_paths_and_matching_daemon_home_required')
    for name in ('daemon.pid', 'daemon.port'):
        if os.path.lexists(home / name):
            raise ValueError('daemon_stop_required')
    # Do not publish a boot marker/PID or unlink this stable lock inode.
    fd = os.open(home / 'daemon.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
            raise ValueError('daemon_lock_invalid')
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        named = (home / 'daemon.lock').lstat()
        if (named.st_dev, named.st_ino) != (info.st_dev, info.st_ino):
            raise ValueError('daemon_lock_changed')
        for name in ('daemon.pid', 'daemon.port'):
            if os.path.lexists(home / name):
                raise ValueError('daemon_stop_required')
        fence = OrgAccessFence.acquire(root, exclusive=True)
        try:
            yield fence
        finally:
            fence.close()
    finally:
        os.close(fd)


def validate(paths: OrgPaths, path: Path, teams: TeamsRegistry) -> AgentDef:
    if path.is_symlink() or not path.is_file():
        raise ValueError('pending_file_must_be_regular')
    agent = parse_agent_file(path)
    if re.fullmatch(r'[a-z][a-z0-9_]{0,63}', agent.name) is None:
        raise ValueError('invalid_agent_name')
    if os.path.lexists(paths.agents_dir / f'{agent.name}.md') or os.path.lexists(paths.agents_dir / '_terminated' / path.name):
        raise ValueError('active_or_terminated_name_conflict')
    if agent.team not in teams.teams():
        raise ValueError('team_not_registered')
    if agent.role == 'manager' and teams.executable_manager_for_team(agent.team) != agent.name:
        raise ValueError('manager_team_mismatch')
    member_team = teams.team_for_agent(agent.name)
    if member_team is not None and member_team != agent.team:
        raise ValueError('team_membership_conflict')
    registry = get_registry()
    if not registry.is_registered(agent.executor):
        config = load_runtime_profiles().get(agent.executor)
        if config is None:
            raise ValueError('executor_not_registered')
        registry.register_custom_profile(registry.validate_custom_profile_config(agent.executor, config))
    validate_reasoning_selection(agent.executor, agent.model, agent.reasoning_effort, agent.model_provider)
    agent_definition(paths.root, agent)
    return agent


def restore_teams(path: Path, contents: bytes) -> None:
    fd, temporary = tempfile.mkstemp(prefix='.promotion-teams-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(contents)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def promote_one(paths: OrgPaths, pending: Path, agent: AgentDef, settings: Settings,
                      teams: TeamsRegistry) -> None:
    """Keep pending as rollback source until unchanged active setup succeeds."""
    active = paths.agents_dir / pending.name
    teams_before = paths.teams_config_path.read_bytes()
    staged = False
    try:
        # Exclusive create cannot overwrite a conflicting active identity.
        fd = os.open(active, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        staged = True
        with os.fdopen(fd, 'wb') as stream:
            stream.write(pending.read_bytes())
        if agent.role == 'worker':
            teams.add_worker(agent.team, agent.name)
        if not provision_active_agent(settings, paths, paths.root.name, agent):
            raise ValueError('repository_setup_failed')
        # This is the final promotion commit, after every setup step succeeds.
        pending.unlink()
    except BaseException:
        if staged:
            active.unlink(missing_ok=True)
        if paths.teams_config_path.read_bytes() != teams_before:
            restore_teams(paths.teams_config_path, teams_before)
        raise


def promote(runtime_root: Path, org: str, home: Path, *, apply: bool = False,
                  confirm_cooperative_offline: bool = False) -> list[dict]:
    if re.fullmatch(r'[a-z0-9-]{1,40}', org) is None or not RuntimeDir(runtime_root).is_valid():
        raise ValueError('invalid_runtime_or_org')
    if apply and not confirm_cooperative_offline:
        raise ValueError('cooperative_offline_confirmation_required')
    paths = OrgPaths(root=runtime_root / 'orgs' / org)
    results = []
    with offline_custody(home, paths.root) as fence:
        settings = Settings()
        for directory in (paths.org_dir, paths.agents_dir, paths.pending_agents_dir):
            if directory.is_symlink():
                raise ValueError('agent_directory_must_not_be_symlink')
        if paths.teams_config_path.is_symlink():
            raise ValueError('teams_file_must_not_be_symlink')
        for pending in sorted(paths.pending_agents_dir.glob('*.md')):
            fence.assert_held()
            # Fresh registry each time, including after a rolled-back mutation.
            phase = 'validation'
            try:
                teams = TeamsRegistry.load(paths.root)
                agent = validate(paths, pending, teams)
                if apply:
                    phase = 'setup_or_rollback'
                    promote_one(paths, pending, agent, settings, teams)
            except Exception:
                results.append(dict(name=pending.stem, status='failed', phase=phase, recovery=
                    'Pending file retained. Inspect definition, registered team/executor, repos and partial workspace; '
                    'resolve any active-file conflict under offline custody, then rerun this script with --apply.'))
            else:
                results.append(dict(name=agent.name, status='promoted' if apply else 'would_promote'))
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime-root', type=Path, required=True)
    parser.add_argument('--daemon-home', type=Path, required=True)
    parser.add_argument('--org', required=True)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--confirm-cooperative-offline', action='store_true')
    args = parser.parse_args()
    # Explicit operator input also selects Settings/profile/bootstrap custody.
    os.environ['HAPPYRANCH_DAEMON_HOME'] = str(args.daemon_home)
    try:
        results = promote(args.runtime_root, args.org, args.daemon_home,
                          apply=args.apply, confirm_cooperative_offline=args.confirm_cooperative_offline)
    except (OSError, ValueError):
        print('promotion_refused: stop the daemon and obtain canonical daemon-home/exclusive-org custody.', file=sys.stderr)
        return 1
    for result in results:
        print(json.dumps(result, sort_keys=True))
    if not results:
        print('No legacy pending agents; no changes.')
    return int(any(result['status'] == 'failed' for result in results))


if __name__ == '__main__':
    raise SystemExit(main())
