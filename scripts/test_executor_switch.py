"""Focused no-launch harness-switch checks in the existing synthetic ASGI venue.

Run: uv run --frozen pytest scripts/test_executor_switch.py -v --tb=short
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from unittest.mock import Mock, patch

import httpx
import pytest

from cli.commands import agents as cli_agents
from runtime.daemon.routes import agents
from runtime.daemon.direct_connect_binding import bind_direct_connect_adapter
from runtime.models import ThreadRecord
from runtime.orchestrator._paths import OrgPaths
from runtime.orchestrator.agent_def import render_agent_text
from runtime.orchestrator import prompt_loader
from runtime.orchestrator.executor_registry import get_registry
from runtime.orchestrator.adapter_store import AdapterEntry
from runtime.orchestrator.workspace_adapters import allow_rules_for_agent
from scripts.test_agent_retirement import PREFIX, files, fixture


def seed_sessions(org) -> None:
    paths = OrgPaths(org.root)
    (paths.agents_dir / "worker.md").write_text(render_agent_text(
        prompt_loader.load_agent(paths, "worker")))
    for thread in ("THR-1", "THR-2"):
        org.db.insert_thread(ThreadRecord(id=thread, subject="Synthetic switch"))
        for name in ("worker", "other"):
            org.db.execute(
                "INSERT INTO thread_participants "
                "(thread_id, agent_name, added_at, added_by) VALUES (?, ?, ?, ?)",
                (thread, name, "2026-12-10T00:00:00+00:00", "founder"),
            )
            org.db.update_thread_session(thread, name, agent_session_id=f"old-{name}",
                                         last_resumed_seq=7)


def sessions(org, name="worker") -> list[tuple]:
    return [org.db.get_thread_session(thread, name) for thread in ("THR-1", "THR-2")]


def audits(org) -> list[dict]:
    return org.db.get_audit_logs("founder")


@pytest.mark.parametrize("target", ["codex", "opencode", "pi"])
async def test_success_resets_only_target_agent(tmp_path: Path, target: str) -> None:
    async with fixture(tmp_path / "scratch") as (org, client):
        seed_sessions(org)
        with patch.object(agents, "_executor_switch_materialize", return_value=[]):
            response = await client.put(f"{PREFIX}/agents/worker/executor", json={"executor": target})
        assert response.status_code == 200, response.text
        assert sessions(org) == [(None, 0), (None, 0)]
        assert sessions(org, "other") == [("old-other", 7), ("old-other", 7)]
        assert [(r["action"], r["agent"], r["payload"]) for r in audits(org)] == [
            ("thread_session_invalidated", "founder",
             {"reason": "executor_switch", "rows": 2, "name": "worker"}),
            ("agent_managed", "founder", {"action": "update", "name": "worker", "source": "founder"}),
        ]


@pytest.mark.parametrize("failure", ["unchanged", "unchanged_case", "unknown", "materialize", "bootstrap", "audit"])
async def test_no_reset_on_unchanged_or_failed_switch(tmp_path: Path, failure: str) -> None:
    async with fixture(tmp_path / "scratch") as (org, client):
        seed_sessions(org)
        canonical = org.root / "org/agents/worker.md"
        original = canonical.read_bytes()
        workspace_before = files(org.root / "workspaces/worker")
        target = {"unchanged": "claude", "unchanged_case": "CLAUDE", "unknown": "missing"}.get(failure, "codex")
        materialize = ["synthetic refusal"] if failure == "materialize" else []
        with patch.object(agents, "_executor_switch_materialize", return_value=materialize):
            if failure == "audit":
                # A real SQLite failure AFTER the participant UPDATE must roll
                # back that UPDATE and preserve canonical executor/workspace.
                org.db.execute("CREATE TRIGGER fail_invalidation BEFORE INSERT ON audit_log "
                               "WHEN NEW.action = 'thread_session_invalidated' "
                               "BEGIN SELECT RAISE(ABORT, 'synthetic audit failure'); END")
                org.db.commit()
            if failure == "bootstrap":
                with patch.object(agents.ContextBuilder, "ensure_workspace_ready", side_effect=RuntimeError("synthetic")):
                    response = await client.put(f"{PREFIX}/agents/worker/executor", json={"executor": target})
            else:
                response = await client.put(f"{PREFIX}/agents/worker/executor", json={"executor": target})
        unchanged = failure in {"unchanged", "unchanged_case"}
        assert response.status_code == (200 if unchanged else 422 if failure == "unknown" else 400), response.text
        assert sessions(org) == [("old-worker", 7), ("old-worker", 7)]
        if failure == "unchanged_case":
            assert prompt_loader.load_agent(OrgPaths(org.root), "worker").executor == target
        else:
            assert canonical.read_bytes() == original
        assert not [r for r in audits(org) if r["action"] == "thread_session_invalidated"]
        if not unchanged:
            assert audits(org) == []
            assert files(org.root / "workspaces/worker") == workspace_before
        if failure == "audit":
            assert response.json()["detail"]["code"] == "executor_session_invalidation_failed"


@pytest.mark.parametrize(("target", "words"), [
    ("claude", ("permission-mode auto", "allow_rules")),
    ("codex", ("OS sandbox", "workspace-write", "network on", "allow_rules ignored")),
    ("CODEX", ("OS sandbox", "workspace-write", "network on", "allow_rules ignored")),
    ("pi", ("no HappyRanch-managed command gate", "allow_rules ignored")),
    ("opencode", ("deny-by-default", "generated allow list", "1")),
    ("synthetic_wrapper", ("unknown", "wrapper-owned")),
])
async def test_target_posture_reaches_cli(tmp_path: Path, target: str, words: tuple[str, ...], capsys) -> None:
    async with fixture(tmp_path / "scratch") as (org, client):
        with patch.dict(get_registry()._profiles), \
                patch.object(agents, "_executor_switch_materialize", return_value=[]):
            if target == "synthetic_wrapper":
                # Publish a synthetic approved wrapper through the existing
                # fixture's private daemon home; an in-memory profile alone
                # correctly fails the real profile-coherence gate.
                executable = tmp_path / "synthetic-adapter"
                executable.write_text("#!/bin/sh\nexit 0\n")
                executable.chmod(0o700)
                bind_direct_connect_adapter(AdapterEntry(
                    id="synthetic-wrapper", name=target, executable=str(executable),
                    executable_hash=hashlib.sha256(executable.read_bytes()).hexdigest(), version="1.0.0",
                    workspace_adapter="opencode", intended_profile_name=target, status="approved",
                    registered_by="synthetic", dependency_manifest_version=1,
                ), operation_id="synthetic-setup", via="direct_connect")
            response = await client.put(f"{PREFIX}/agents/worker/executor", json={"executor": target})
        assert response.status_code == 200, response.text
        notice = response.json().get("permission_posture", "")
        for word in words:
            assert word in notice
        transport = Mock()
        transport.request.return_value = response
        with patch.object(cli_agents.OpcClient, "from_env", return_value=transport), \
                patch.object(cli_agents, "resolve_org_slug", return_value="alpha"), \
                patch.object(cli_agents._shared, "_fetch_available_orgs", return_value=[]), \
                patch.object(cli_agents.identities, "agent_target", return_value="worker"), \
                patch.object(cli_agents.identities, "labels", return_value={}):
            cli_agents.cmd_set_executor(argparse.Namespace(agent="worker", org="alpha", executor=target, clean=False))
        assert notice in capsys.readouterr().out
        transport.request.assert_called_once_with("PUT", f"{PREFIX}/agents/worker/executor",
                                                  json={"executor": target, "clean": False})


async def test_rule_only_update_regenerates_opencode(tmp_path: Path) -> None:
    async with fixture(tmp_path / "scratch") as (org, client):
        with patch.object(agents, "_executor_switch_materialize", return_value=[]):
            response = await client.put(f"{PREFIX}/agents/worker/executor", json={"executor": "opencode"})
        assert response.status_code == 200, response.text
        canonical = org.root / "org/agents/worker.md"
        permission_file = org.root / "workspaces/worker/opencode.json"
        org.sessions.set_active("TASK-synthetic", "manager", "sess-synthetic", org_slug="alpha")
        for rules in (["git status", "python3"], []):
            body = agents.ManageAgentBody(action="update", name="worker", task_id="TASK-synthetic",
                                         session_id="sess-synthetic", allow_rules=rules,
                                         expected_revision=hashlib.sha256(canonical.read_bytes()).hexdigest())
            result = await agents.manage_agent("alpha", body, org)
            assert result["ok"] is True
            assert json.loads(permission_file.read_text())["permission"]["bash"] == {
                "*": "deny", "happyranch *": "allow", **{f"{rule} *": "allow" for rule in rules},
            }
            paths = OrgPaths(org.root)
            assert allow_rules_for_agent(paths, "worker", cli=False) == [
                f"Bash({rule}:*)" for rule in ["happyranch", *rules]]
            assert allow_rules_for_agent(paths, "worker", cli=True) == [
                f"Bash({rule} *)" for rule in ["happyranch", *rules]]
            mtime = permission_file.stat().st_mtime_ns
            body.expected_revision = hashlib.sha256(canonical.read_bytes()).hexdigest()
            await agents.manage_agent("alpha", body, org)
            assert permission_file.stat().st_mtime_ns == mtime
            with patch.object(agents, "_executor_switch_materialize", return_value=[]):
                response = await client.put(f"{PREFIX}/agents/worker/executor", json={"executor": "opencode"})
            assert response.status_code == 200, response.text
            assert f"{len(rules) + 1} command prefixes" in response.json()["permission_posture"]
