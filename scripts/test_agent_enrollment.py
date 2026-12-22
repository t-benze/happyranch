"""Synthetic active-enrollment regression; documented in local-ci.md. No launches."""
from __future__ import annotations

from argparse import Namespace
import asyncio
from contextlib import closing, redirect_stderr, redirect_stdout
from dataclasses import replace
from io import StringIO
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from unittest.mock import patch

import httpx
import yaml

from cli.commands import agents as cli_agents
from runtime.daemon.routes import agents
from runtime.orchestrator import executor_registry
from runtime.orchestrator.agent_def import parse_agent_file, render_agent_text
from runtime.orchestrator.context_builder import ContextBuilder
from runtime.orchestrator.producer_move import owner_for
from scripts.test_agent_retirement import fixture, PREFIX
from scripts.test_manage_repo import git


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


NAME = "product_manager"  # create_agent_dirs produces an observable specs/ directory
K, J = "first", "second"
INIT, ENROLL, ADD = "init_agents", "manage_agent_enroll", "manage_repo"
MARKER = ".claude/skills/start-task/SKILL.md"


def audit(org):
    with closing(sqlite3.connect(org.root / "happyranch.db")) as db:
        return db.execute("SELECT id, action, task_id, agent, payload FROM audit_log "
                          "WHERE action IN ('team_move_native_writer','agent_managed') ORDER BY id").fetchall()


async def init_cli(client, fault):
    """Bridge the sync client to ASGI, retaining the wire events before CLI formatting."""
    loop = asyncio.get_running_loop()
    events = []

    def send(request):
        response = asyncio.run_coroutine_threadsafe(client.request(
            request.method, request.url.raw_path.decode(), content=request.content,
            headers={"content-type": "application/json"}), loop).result(timeout=30)
        if request.url.path.endswith("/agents/init"):
            events.extend(json.loads(line[5:]) for line in response.iter_lines() if line.startswith("data:"))
        return httpx.Response(response.status_code, content=response.content)

    def invoke():
        out, err, code = StringIO(), StringIO(), 0
        with cli_agents.OpcClient("http://synthetic.test", "synthetic") as cli, \
                httpx.Client(base_url=cli.base_url, transport=httpx.MockTransport(send)) as bridge, \
                patch.object(cli, "_client", bridge), patch.object(cli_agents.OpcClient, "from_env", return_value=cli), \
                redirect_stdout(out), redirect_stderr(err):
            try:
                cli_agents.cmd_init_agent(Namespace(agent=NAME, org="alpha"))
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    code, stdout, stderr = await asyncio.to_thread(invoke)
    expected = [("starting", None), ("repo_cloning", K)]
    if fault != "escape":
        failed = fault in ("offline", "diverged")
        expected += [("repo_failed" if failed else "repo_ready", K), ("repo_cloning", J), ("repo_ready", J)]
    error = fault in ("escape", "marker")
    expected += [("error", None)] if error else [("done", None), ("all_done", None)]
    observed = [(e["phase"], e.get("repo")) for e in events]
    assert observed == expected, events
    assert all(e["agent"] == NAME for e in events if e["phase"] != "all_done")
    assert code == int(error) and ("no all_done" in stderr) == error, (code, stdout, stderr)
    lines = [f"  [{NAME} · {NAME}] {phase}" for phase, _ in expected[:-1]]
    if error:
        detail = events[-1]["detail"]
        assert ("clone fault" if fault == "escape" else "invalid-marker") in detail, detail
        lines.append(f"  [{NAME} · {NAME}] error: {detail}")
    else:
        lines.append("Done.")
    assert stdout.splitlines() == lines, stdout
    print("CLI", code, observed, stdout.splitlines())


def commit(path, content):
    (path / "sample").write_bytes(content)
    git(path, "add", "sample")
    git(path, "commit", "-m", "synthetic")
    return git(path, "rev-parse", "HEAD")


def prepare_repos(root, repos, canonical, publisher, fault):
    sibling = repos / "unassigned"
    repos.mkdir(parents=True)
    urls, heads = {}, {}
    contents = {K: K.encode(), J: J.encode()}
    for key in (K, J):
        seed = root / key
        git(root, "init", "-b", "main", str(seed))
        heads[key] = commit(seed, key.encode())
        urls[key] = str(root / f"{key}.git")
        git(root, "clone", "--bare", str(seed), urls[key])
    # An accidental sweep of unrelated clones would advance these checkouts.
    git(root, "clone", urls[J], str(sibling))
    if publisher != ENROLL:
        initial = {J: urls[J]} if publisher == ADD else urls
        canonical.write_text(render_agent_text(replace(parse_agent_file(canonical), repos=initial)))
    if publisher == ADD:
        git(root, "clone", urls[J], str(repos / J))
    newer = commit(root / J, b"next")
    git(root / J, "push", urls[J], "main")
    if publisher != ADD:
        heads[J], contents[J] = newer, b"next"
    upstream = heads.copy()
    if fault == "offline":
        Path(urls[K]).rename(root / "away")
    if fault in ("forward", "diverged"):
        git(root, "clone", urls[K], str(repos / K))
        if fault == "diverged":
            heads[K], contents[K] = commit(repos / K, b"local"), b"local"
        upstream[K] = commit(root / K, b"remote")
        git(root / K, "push", urls[K], "main")
        if fault == "forward":
            heads[K], contents[K] = upstream[K], b"remote"
    return urls, heads, upstream, contents


async def check_roster(org, client):
    roster = (await client.get(f"{PREFIX}/agents")).json()["agents"]
    assert [a["role"] for a in roster if a["name"] == NAME] == ["worker"]
    identities = (await client.get(f"{PREFIX}/identities")).json()["identities"]
    assert [a["lifecycle"] for a in identities if a["canonical_id"] == NAME] == ["active"]
    teams = yaml.safe_load((org.root / "org/teams.yaml").read_text())["teams"]
    assert teams["retiring"]["workers"].count(NAME) == 1


async def provisioning(root, org, client, publisher, fault):
    ws = org.root / "workspaces" / NAME
    canonical = org.root / "org/agents" / f"{NAME}.md"
    repos = ws / "repos"
    urls, heads, upstream, contents = prepare_repos(root, repos, canonical, publisher, fault)
    org.sessions.set_active("TASK-owner", "manager", "sess-synthetic")
    owner = owner_for(org.db)
    assert owner is not None and not owner.writers
    before = audit(org)
    original = ContextBuilder.clone_repo
    failure = OSError("clone fault")
    order = [J, K] if publisher == ADD else [K, J]
    attempts = []
    dispositions = []
    before_second = []
    naming = agents.naming_writer

    def observe(org, interval):
        # Keep the original interval. An escaping HTTP error alone can also
        # produce unknown, so check the explicit partial flag independently.
        dispositions.append(interval.native_disposition)
        return naming(org, interval)

    def clone(ctx, workspace, key, url):
        # The definition and the real reservation must already be published at first I/O.
        definition = parse_agent_file(canonical)
        assert list(definition.repos) == order and definition.repos == urls
        assert (definition.team, definition.role, definition.executor) == ("retiring", "worker", "claude")
        assert org.teams.team_for_agent(NAME) == "retiring"
        assert (workspace, url) == (ws, urls[key])
        with org.db._lock:
            (writer_id,) = owner.writers
        assert writer_id == dispositions[-1].writer_id
        if key == K:
            active = audit(org)[-1]
            assert active[2] == f"config:team-move-writer:{writer_id}" and json.loads(active[4])["state"] == "active"
        if key == J:
            before_second.append(dispositions[-1].uncertain)
        attempts.append((key, writer_id))
        if fault == "escape":
            raise failure
        result = original(ctx, workspace, key, url)
        if key == K:
            # A concurrent prompt edit distinguishes a fresh reload from a stale rebuild.
            canonical.write_text(render_agent_text(replace(definition, system_prompt="Fresh synthetic input")))
        return result

    def check_writer(prior, operation, scenario):
        history = audit(org)
        assert history[:len(prior)] == prior and not owner.writers
        delta = history[len(prior):]
        writer_id = attempts[0][1]
        keys = [K] if operation == ADD or scenario == "escape" else [K, J]
        assert attempts == [(key, writer_id) for key in keys], attempts
        if operation == ENROLL and scenario != "escape":
            _, action, scope, actor, raw = delta.pop(1)
            assert (action, scope, actor) == ("agent_managed", "TASK-owner", "manager")
            assert json.loads(raw) == {"action": "enroll", "name": NAME, "source": "task"}
        terminal = "settled" if scenario in ("good", "forward") else "unknown"
        for row, state in zip(delta, ("active", terminal), strict=True):
            _, action, scope, actor, raw = row
            assert (action, scope, actor) == ("team_move_native_writer", f"config:team-move-writer:{writer_id}", "native_writer")
            assert json.loads(raw) == dict(version=1, writer_id=writer_id, org_slug="alpha", publisher=operation,
                                           agents=[NAME], teams=["retiring"], state=state), row
        if operation == INIT and J in keys:
            assert before_second[-1] == (scenario in ("offline", "diverged"))
        if scenario in ("offline", "diverged") or (operation == ENROLL and scenario == "escape"):
            assert dispositions[-1].uncertain
        print(operation, scenario, history[len(prior):])
        return history

    def check_files(operation, scenario):
        definition = parse_agent_file(canonical)
        assert list(definition.repos) == order and definition.repos == urls
        sibling = repos / "unassigned"
        assert (sibling / "sample").read_bytes() == J.encode()
        assert git(sibling, "rev-parse", "HEAD") == git(root / J, "rev-parse", "HEAD^")
        assert git(sibling, "rev-parse", "@{u}") == git(sibling, "rev-parse", "HEAD")
        for key in (K, J):
            path = repos / key
            if scenario == "escape" and (operation != ADD or key == K):
                assert not path.exists()
            elif scenario == "offline" and key == K:
                assert path.is_dir() and not list(path.iterdir())
            else:
                assert git(path, "config", "--get-all", "remote.origin.url") == urls[key]
                assert git(path, "branch", "--show-current") == "main"
                assert git(path, "rev-parse", "--abbrev-ref", "@{u}") == "origin/main"
                assert git(path, "rev-parse", "HEAD") == heads[key]
                assert git(path, "rev-parse", "@{u}") == upstream[key]
                assert (path / "sample").read_bytes() == contents[key]
        if scenario == "escape":
            assert not any(os.path.lexists(ws / p) for p in ("AGENTS.md", "CLAUDE.md", ".claude/settings.json", "specs", MARKER))
            return
        assert "Fresh synthetic input" in (ws / "AGENTS.md").read_text()
        assert not (ws / "AGENTS.md").is_symlink() and os.readlink(ws / "CLAUDE.md") == "AGENTS.md"
        assert (ws / ".claude/settings.json").is_file()
        if operation != ADD:
            assert (ws / "specs").is_dir()
        if operation == INIT:
            assert (ws / MARKER).is_file() and not (ws / MARKER).is_symlink()

    with patch.object(agents, "naming_writer", observe), patch.object(ContextBuilder, "clone_repo", clone):
        if publisher == INIT:
            await init_cli(client, fault)
        elif publisher == ENROLL:
            response = await client.post(f"{PREFIX}/agents/manage", json=dict(
                action="enroll", name=NAME, description="Synthetic", system_prompt="Initial",
                repos=urls, task_id="TASK-owner", session_id="sess-synthetic"))
            print("enroll", response.status_code, response.json())
            if fault == "good":
                assert response.status_code == 200 and response.json()["status"] == "active", response.text
                assert response.json()["agent_created"] is True
            else:
                assert response.status_code == 500, response.text
                detail = response.json()["detail"]
                assert detail["agent_created"] is True and detail["code"] == "agent_setup_incomplete", detail
                assert (detail["canonical_id"], detail["team"], detail["role"]) == (NAME, "retiring", "worker")
            await check_roster(org, client)
        else:
            try:
                response = await client.post(f"{PREFIX}/agents/{NAME}/repos",
                                             json=dict(action="add", repo_name=K, url=urls[K]))
            except OSError as exc:
                assert fault == "escape" and exc is failure
                print("add", repr(exc))
            else:
                print("add", response.status_code, response.json())
                assert fault != "escape" and response.status_code == (502 if fault == "offline" else 200), response.text
                if fault == "offline":
                    assert "WAS saved" in response.json()["detail"]
        history = check_writer(before, publisher, fault)
        check_files(publisher, fault)
        if publisher == ENROLL and fault == "offline":
            (root / "away").rename(urls[K])
            previous = attempts[0][1]
            attempts.clear()
            await init_cli(client, "good")
            await check_roster(org, client)
            check_writer(history, INIT, "good")
            assert attempts[0][1] != previous
            check_files(INIT, "good")


async def provision_case(publisher, fault):
    print("Checking", publisher, fault, flush=True)
    with tempfile.TemporaryDirectory() as scratch, patch.dict(os.environ, {
        "HOME": scratch, "PATH": os.environ["PATH"], "TMPDIR": scratch,
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_ALLOW_PROTOCOL": "file",
        "GIT_TERMINAL_PROMPT": "0", "GIT_AUTHOR_NAME": "Synthetic", "GIT_COMMITTER_NAME": "Synthetic",
        "GIT_AUTHOR_EMAIL": "test@example.invalid", "GIT_COMMITTER_EMAIL": "test@example.invalid",
        "HAPPYRANCH_CANONICAL_STORE_ROOT": str(Path(scratch) / "store"),
    }, clear=True), patch.object(executor_registry, "_registry", executor_registry.ExecutorRegistry()):
        root = Path(scratch)
        workers = () if publisher == ENROLL else (NAME,)
        async with fixture(root / "private", workers=workers) as (org, client):
            if fault == "marker":
                registry = executor_registry.get_registry()
                profile = registry.get_profile("claude")
                registry._profiles["claude"] = replace(profile, readiness_marker_fragment="invalid-marker")
            await provisioning(root, org, client, publisher, fault)


async def provision_cases():
    for publisher in (INIT, ENROLL, ADD):
        faults = ["good", "offline", "escape"]
        if publisher == INIT:
            faults.extend(["marker", "forward", "diverged"])
        for fault in faults:
            await provision_case(publisher, fault)


if __name__ == '__main__':
    asyncio.run(run())
    asyncio.run(provision_cases())
