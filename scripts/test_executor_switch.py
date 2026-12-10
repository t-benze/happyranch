"""Focused no-launch harness-switch checks in the existing synthetic ASGI venue.

Run: uv run --frozen pytest scripts/test_executor_switch.py -v --tb=short
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import stat
from unittest.mock import Mock, patch

from fastapi import HTTPException
import httpx
import pytest

from cli.commands import agents as cli_agents
from runtime.daemon.routes import agents
from runtime.daemon.direct_connect_binding import bind_direct_connect_adapter
from runtime.models import ThreadRecord
from runtime.orchestrator._paths import OrgPaths
from runtime.orchestrator.agent_def import render_agent_text
from runtime.orchestrator import prompt_loader
from runtime.orchestrator.executor_registry import build_executor, get_registry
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
@pytest.mark.parametrize("clean", [False, True])
async def test_success_resets_only_target_agent(tmp_path: Path, target: str, clean: bool) -> None:
    async with fixture(tmp_path / "scratch") as (org, client):
        seed_sessions(org)
        settings = org.root / "workspaces/worker/.claude/settings.json"
        settings.parent.mkdir(exist_ok=True)
        settings.write_text('{"synthetic": "retained"}\n')
        with patch.object(agents, "_executor_switch_materialize", return_value=[]):
            response = await client.put(f"{PREFIX}/agents/worker/executor", json={"executor": target, "clean": clean})
        assert response.status_code == 200, response.text
        assert settings.exists() is not clean
        assert response.json()["cleaned"] is clean
        assert sessions(org) == [(None, 0), (None, 0)]
        assert sessions(org, "other") == [("old-other", 7), ("old-other", 7)]
        assert [(r["action"], r["agent"], r["payload"]) for r in audits(org)] == [
            ("thread_session_invalidated", "founder",
             {"reason": "executor_switch", "rows": 2, "name": "worker"}),
            ("agent_managed", "founder", {"action": "update", "name": "worker", "source": "founder"}),
        ]


@pytest.mark.parametrize("failure", [
    "unchanged", "unchanged_case", "unknown", "materialize", "bootstrap", "audit", "cleanup", "final_audit",
])
async def test_no_reset_on_unchanged_or_failed_switch(tmp_path: Path, failure: str) -> None:
    async with fixture(tmp_path / "scratch") as (org, client):
        seed_sessions(org)
        canonical = org.root / "org/agents/worker.md"
        original = canonical.read_bytes()
        settings = org.root / "workspaces/worker/.claude/settings.json"
        settings.parent.mkdir(exist_ok=True)
        settings.parent.chmod(0o750)
        directory_before = settings.parent.stat()
        settings.write_text('{"synthetic": "retained"}\n')
        workspace_before = files(org.root / "workspaces/worker")
        target = {"unchanged": "claude", "unchanged_case": "CLAUDE", "unknown": "missing"}.get(failure, "codex")
        materialize = ["synthetic refusal"] if failure == "materialize" else []
        with patch.object(agents, "_executor_switch_materialize", return_value=materialize):
            if failure in {"audit", "final_audit"}:
                # A real SQLite failure AFTER the participant UPDATE must roll
                # back that UPDATE and preserve canonical executor/workspace.
                action = "agent_managed" if failure == "final_audit" else "thread_session_invalidated"
                org.db.execute("CREATE TRIGGER fail_audit BEFORE INSERT ON audit_log "
                               f"WHEN NEW.action = '{action}' "
                               "BEGIN SELECT RAISE(ABORT, 'synthetic audit failure'); END")
                org.db.commit()
            if failure == "bootstrap":
                with patch.object(agents.ContextBuilder, "ensure_workspace_ready", side_effect=RuntimeError("synthetic")):
                    response = await client.put(f"{PREFIX}/agents/worker/executor", json={"executor": target})
            elif failure in {"cleanup", "final_audit"}:
                unlink = Path.unlink

                def fail_cleanup(path, *args, **kwargs):
                    if failure == "cleanup" and path == settings:
                        raise PermissionError("synthetic stale settings cleanup failure")
                    return unlink(path, *args, **kwargs)

                # Before the fix these failures escape ASGI. Still inspect the
                # persisted state so fail-before evidence identifies the defect.
                response = None
                with patch.object(Path, "unlink", fail_cleanup):
                    try:
                        response = await client.put(f"{PREFIX}/agents/worker/executor",
                                                    json={"executor": target, "clean": True})
                    except (PermissionError, sqlite3.IntegrityError):
                        pass
            else:
                response = await client.put(f"{PREFIX}/agents/worker/executor", json={"executor": target})
        unchanged = failure in {"unchanged", "unchanged_case"}
        if failure == "unchanged_case":
            assert prompt_loader.load_agent(OrgPaths(org.root), "worker").executor == target
        else:
            assert canonical.read_bytes() == original
        assert response is not None, "failure must return a compensated route error"
        assert response.status_code == (200 if unchanged else 422 if failure == "unknown" else 400), response.text
        assert sessions(org) == [("old-worker", 7), ("old-worker", 7)]
        with sqlite3.connect(f"file:{org.db.path}?mode=ro", uri=True) as db:
            assert db.execute("SELECT agent_session_id, last_resumed_seq FROM thread_participants "
                              "WHERE agent_name='worker' ORDER BY thread_id").fetchall() == [
                                  ("old-worker", 7), ("old-worker", 7)]
            if not unchanged:
                assert db.execute("SELECT action FROM audit_log WHERE task_id='founder'").fetchall() == []
        assert not [r for r in audits(org) if r["action"] == "thread_session_invalidated"]
        if not unchanged:
            assert audits(org) == []
            assert files(org.root / "workspaces/worker") == workspace_before
            assert stat.S_IMODE(settings.parent.stat().st_mode) == stat.S_IMODE(directory_before.st_mode)
            assert settings.parent.stat().st_uid == directory_before.st_uid
        if failure == "audit":
            assert response.json()["detail"]["code"] == "executor_session_invalidation_failed"


@pytest.mark.parametrize(("target", "permission_mode", "sandbox_mode", "words", "absent"), [
    ("claude", "auto", "workspace-write", ("permission-mode auto", "allow_rules"), ()),
    ("claude", "default", "workspace-write", ("permission-mode default", "allow_rules"), ("permission-mode auto",)),
    ("codex", "auto", "workspace-write", ("OS sandbox", "workspace-write", "network on", "allow_rules ignored"), ()),
    ("CODEX", "auto", "workspace-write", ("OS sandbox", "workspace-write", "network on", "allow_rules ignored"), ()),
    ("codex", "auto", "read-only", ("OS sandbox", "read-only", "network", "CLI", "allow_rules ignored"), ("network on",)),
    ("codex", "auto", "danger-full-access", ("danger-full-access", "no CLI sandbox", "network on", "allow_rules ignored"), ("OS sandbox",)),
    ("pi", "default", "read-only", ("no HappyRanch-managed command gate", "allow_rules ignored"), ()),
    ("opencode", "default", "read-only", ("deny-by-default", "generated allow list", "1"), ()),
    ("synthetic_wrapper", "default", "read-only", ("unknown", "wrapper-owned"), ()),
])
async def test_target_posture_reaches_cli(tmp_path: Path, target: str, permission_mode: str,
                                        sandbox_mode: str, words: tuple[str, ...],
                                        absent: tuple[str, ...], capsys) -> None:
    async with fixture(tmp_path / "scratch") as (org, client):
        org.settings.permission_mode = permission_mode
        org.settings.codex_sandbox_mode = sandbox_mode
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
        for word in absent:
            assert word not in notice
        if target.lower() in {"claude", "codex"}:
            executor = build_executor(target, org.settings, paths=OrgPaths(org.root))
            if target.lower() == "claude":
                assert executor._permission_mode == permission_mode
            else:
                assert executor._sandbox_mode == sandbox_mode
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


@pytest.mark.parametrize("config_state", ["existing", "missing", "invalid", "replace_failure"])
async def test_rule_only_update_regenerates_opencode(tmp_path: Path, config_state: str) -> None:
    async with fixture(tmp_path / "scratch") as (org, client):
        with patch.object(agents, "_executor_switch_materialize", return_value=[]):
            response = await client.put(f"{PREFIX}/agents/worker/executor", json={"executor": "opencode"})
        assert response.status_code == 200, response.text
        canonical = org.root / "org/agents/worker.md"
        permission_file = org.root / "workspaces/worker/opencode.json"
        retained = {
            "$schema": "https://opencode.ai/config.json",
            "provider": {"synthetic": {"name": "retained-provider", "options": {"timeout": 1234}}},
            "mcp": {"synthetic": {"type": "local", "command": ["synthetic-mcp"], "enabled": True}},
            "model": "synthetic/retained-model",
            "permission": {"edit": "ask", "read": {"*": "allow", "private/*": "deny"}},
            "other": {"unicode": "保留", "nested": [None, False, 3.5]},
        }
        permission_file.write_text(json.dumps({**retained, "permission": {
            **retained["permission"], "bash": {"*": "deny", "obsolete *": "allow"}}}))
        if config_state == "missing":
            permission_file.unlink()
        elif config_state == "invalid":
            permission_file.write_text('{"synthetic": invalid JSON\n')
        org.sessions.set_active("TASK-synthetic", "manager", "sess-synthetic", org_slug="alpha")
        for rules in (["git status", "python3"], []):
            body = agents.ManageAgentBody(action="update", name="worker", task_id="TASK-synthetic",
                                         session_id="sess-synthetic", allow_rules=rules,
                                         expected_revision=hashlib.sha256(canonical.read_bytes()).hexdigest())
            if config_state in {"invalid", "replace_failure"}:
                import os

                before = permission_file.read_bytes()
                canonical_before = canonical.read_bytes()
                replace = os.replace

                def fail_replace(source, destination):
                    if config_state == "replace_failure" and Path(destination) == permission_file:
                        raise OSError("synthetic config replace failure")
                    return replace(source, destination)

                with patch.object(os, "replace", fail_replace):
                    try:
                        await agents.manage_agent("alpha", body, org)
                    except HTTPException as exc:
                        assert exc.status_code == 400
                        assert exc.detail["code"] == "opencode_permission_update_failed"
                    else:
                        pytest.fail("invalid or unwritable config must fail visibly")
                assert permission_file.read_bytes() == before
                assert canonical.read_bytes() == canonical_before
                assert not list(permission_file.parent.glob("opencode.json.happyranch-*.tmp"))
                return
            result = await agents.manage_agent("alpha", body, org)
            assert result["ok"] is True
            config = json.loads(permission_file.read_text())
            assert config["permission"].pop("bash") == {
                "*": "deny", "happyranch *": "allow", **{f"{rule} *": "allow" for rule in rules},
            }
            assert config == (retained if config_state == "existing" else {
                "$schema": "https://opencode.ai/config.json", "permission": {}})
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
