"""Exercise the real offline script on a synthetic runtime; no daemon launches."""
from __future__ import annotations

from contextlib import redirect_stdout, redirect_stderr
import fcntl
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

from scripts import promote_legacy_agents as promotion
from runtime.infrastructure.org_access_fence import OrgAccessFence
from runtime.orchestrator import prompt_loader
from runtime.orchestrator._paths import OrgPaths
from runtime.orchestrator.context_builder import ContextBuilder
from runtime.orchestrator.teams import TeamsRegistry
from runtime.runtime import RuntimeDir


def invoke(runtime: Path, home: Path, *args: str) -> tuple[int, str]:
    output = StringIO()
    argv = ['promote_legacy_agents', '--runtime-root', str(runtime), '--daemon-home', str(home), '--org', 'alpha', *args]
    with patch('sys.argv', argv), redirect_stdout(output), redirect_stderr(output):
        code = promotion.main()
    return code, output.getvalue()


def run() -> None:
    with tempfile.TemporaryDirectory(prefix='legacy-promotion-') as scratch:
        home = Path(scratch) / 'home'
        home.mkdir()
        runtime = RuntimeDir.init(Path(scratch) / 'runtime').root
        root = runtime / 'orgs/alpha'
        pending = root / 'org/agents/_pending'
        pending.mkdir(parents=True)
        paths = OrgPaths(root=root)
        paths.teams_config_path.write_text('teams:\n  engineering:\n    manager: manager\n    workers: []\n')
        agent = pending / 'legacy.md'
        agent.write_text('---\nname: legacy\nteam: engineering\nrole: worker\nexecutor: claude\nallow_rules: [synthetic-tool]\nrepos: {}\n---\nSynthetic prompt.\n')
        original = agent.read_bytes()
        teams = paths.teams_config_path.read_bytes()
        active = paths.agents_dir / agent.name
        with patch.dict(os.environ, {'HAPPYRANCH_DAEMON_HOME': str(home)}):
            code, out = invoke(runtime, home)
            assert code == 0 and 'would_promote' in out, out
            assert agent.read_bytes() == original and not active.exists()
            assert paths.teams_config_path.read_bytes() == teams and not paths.workspaces_dir.exists()
            print('PASS promotion-default-dry-run')
            code, out = invoke(runtime, home, '--apply')
            assert code == 1 and agent.exists() and not active.exists(), out
            print('PASS promotion-apply-needs-custody-confirmation')
            for mode in ('exception', 'clone', 'dirs'):
                agent.write_text(agent.read_text().replace('repos: {}', 'repos: {synthetic: synthetic://repo}'))
                source = agent.read_bytes()
                target = 'clone_repo' if mode == 'clone' else 'create_agent_dirs' if mode == 'dirs' else 'ensure_workspace_ready'
                fault = patch.object(ContextBuilder, target, return_value=False) if mode == 'clone' else patch.object(ContextBuilder, target, side_effect=OSError('synthetic setup failure'))
                with patch.object(ContextBuilder, 'clone_repo', return_value=True), fault:
                    code, out = invoke(runtime, home, '--apply', '--confirm-cooperative-offline')
                assert code == 1 and 'failed' in out and 'recovery' in out, out
                assert agent.is_file() and agent.read_bytes() == source and not active.exists(), 'pending source must survive failed setup'
                assert paths.teams_config_path.read_bytes() == teams
                print(f'PASS promotion-{mode}-rollback')
            # Real Claude bootstrap reads canonical active allow_rules unchanged.
            # Repo is local synthetic; the clone seam does not claim git/network proof.
            with patch.object(ContextBuilder, 'clone_repo', return_value=True):
                code, out = invoke(runtime, home, '--apply', '--confirm-cooperative-offline')
            assert code == 0 and 'promoted' in out, out
            assert not agent.exists() and active.read_bytes() == source
            settings = json.loads((paths.workspaces_dir / 'legacy/.claude/settings.json').read_text())
            assert 'Bash(synthetic-tool:*)' in settings['permissions']['allow'], settings
            assert TeamsRegistry.load(root).manager_for_team('engineering').workers == ('legacy',)
            assert prompt_loader.load_agent(paths, 'legacy') is not None
            print('PASS promotion-real-bootstrap-active-settings')
            state = (active.read_bytes(), paths.teams_config_path.read_bytes())
            code, out = invoke(runtime, home, '--apply', '--confirm-cooperative-offline')
            assert code == 0 and 'No legacy pending agents' in out, out
            assert state == (active.read_bytes(), paths.teams_config_path.read_bytes())
            print('PASS promotion-rerun-no-op')
            # Both custody refusals are real native locks, not mocked outcomes.
            with (home / 'daemon.lock').open('r') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                code, out = invoke(runtime, home)
                assert code == 1 and 'promotion_refused' in out, out
            fence = OrgAccessFence.acquire(root)
            try:
                code, out = invoke(runtime, home)
                assert code == 1 and 'promotion_refused' in out, out
            finally:
                fence.close()
            (home / 'daemon.pid').write_text(str(os.getpid()))
            code, out = invoke(runtime, home)
            assert code == 1 and 'promotion_refused' in out, out
            print('PASS promotion-daemon-and-org-custody-refused')


if __name__ == '__main__':
    run()
