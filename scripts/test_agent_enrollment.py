"""Synthetic active-enrollment regression; documented in local-ci.md. No launches."""
from __future__ import annotations

import asyncio
from pathlib import Path
import tempfile
from unittest.mock import patch

from scripts.test_agent_retirement import fixture, PREFIX
from runtime.orchestrator.context_builder import ContextBuilder


async def run() -> None:
    with tempfile.TemporaryDirectory(prefix='active-enrollment-') as scratch, \
            patch.object(ContextBuilder, 'ensure_workspace_ready'), \
            patch.object(ContextBuilder, 'create_agent_dirs'):
        async with fixture(Path(scratch) / 'org') as (org, client):
            org.sessions.set_active('TASK-owner', 'manager', 'sess-synthetic')
            payload = dict(action='enroll', name='enrolled', description='Synthetic',
                           system_prompt='Synthetic prompt', task_id='TASK-owner', session_id='sess-synthetic')
            before = (org.root / 'org/teams.yaml').read_bytes()
            response = await client.post(f'{PREFIX}/agents/manage', json={**payload, 'target_team': 'engineering'})
            assert response.status_code == 403 and response.json()['detail']['code'] == 'cross_team_forbidden', response.text
            assert not (org.root / 'org/agents/enrolled.md').exists()
            assert (org.root / 'org/teams.yaml').read_bytes() == before
            print('PASS manager-cross-team-refused', flush=True)
            response = await client.post(f'{PREFIX}/agents/manage', json=payload)
            assert response.status_code == 200 and response.json().get('status') == 'active', response.text
            assert response.json()['agent_created'] is True
            roster = (await client.get(f'{PREFIX}/agents')).json()['agents']
            assert len([a for a in roster if a['name'] == 'enrolled' and a['role'] == 'worker']) == 1
            assert not (org.root / 'org/agents/_pending/enrolled.md').exists()
            assert org.teams.team_for_agent('enrolled') == 'retiring'
            identities = (await client.get(f'{PREFIX}/identities')).json()['identities']
            assert any(a['canonical_id'] == 'enrolled' and a['lifecycle'] == 'active' for a in identities)
            # Native assignment resolver and real thread boundary accept the new identity.
            from runtime.daemon.routes.tasks import resolve_task_owner, SubmitTask
            team, owner = resolve_task_owner(SubmitTask(brief='Synthetic assigned work', owner='enrolled'), org)
            assert (team, owner) == ('retiring', 'enrolled')
            response = await client.post(f'{PREFIX}/threads', json={
                'subject': 'Synthetic new member', 'recipients': ['enrolled'], 'body_markdown': 'Synthetic message'})
            assert response.status_code == 200, response.text
            print('PASS manager-enroll-active-roster-identity-assignment-thread', flush=True)
            for action in ('approve', 'reject'):
                response = await client.post(f'{PREFIX}/agents/enrolled/{action}')
                assert response.status_code == 404, response.text
            print('PASS retired-routes-404', flush=True)
            payload['name'] = 'prepublication'
            with patch.object(org.teams, 'add_worker', side_effect=OSError('synthetic team failure')):
                response = await client.post(f'{PREFIX}/agents/manage', json=payload)
            assert response.status_code == 500 and response.json()['detail']['agent_created'] is False, response.text
            assert not (org.root / 'org/agents/prepublication.md').exists()
            print('PASS publication-failure-no-record', flush=True)
            payload['name'] = 'incomplete'
            with patch.object(ContextBuilder, 'ensure_workspace_ready', side_effect=OSError('synthetic setup failure')):
                response = await client.post(f'{PREFIX}/agents/manage', json=payload)
            assert response.status_code == 500, response.text
            detail = response.json()['detail']
            assert detail['code'] == 'agent_setup_incomplete' and detail['agent_created'] is True, detail
            assert (org.root / 'org/agents/incomplete.md').is_file()
            retained = (org.root / 'org/agents/incomplete.md').read_bytes()
            response = await client.post(f'{PREFIX}/agents/manage', json=payload)
            assert response.status_code == 409, response.text
            assert (org.root / 'org/agents/incomplete.md').read_bytes() == retained
            assert org.teams.manager_for_team('retiring').workers.count('incomplete') == 1
            print('PASS setup-failure-retains-no-duplicate', flush=True)


if __name__ == '__main__':
    asyncio.run(run())
