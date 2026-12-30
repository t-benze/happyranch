"""Focused model selection checks in the isolated ASGI and executable-stub venue.

Run: uv run --frozen pytest scripts/test_model_shapes.py -v --tb=short
No lifespan, provider, retired test suite or live org is used.
"""
from __future__ import annotations

from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any
from unittest.mock import Mock, patch

import pytest

from runtime import config
from runtime.daemon.org_state import OrgState
from runtime.models import TaskRecord, TaskStatus
from runtime.orchestrator import prompt_loader
from runtime.orchestrator._paths import OrgPaths
from runtime.orchestrator.agent_def import render_agent_text
from runtime.orchestrator.executor_registry import ExecutorProfile, get_registry
from runtime.orchestrator.orchestrator import completion_report_from_result_row
from runtime.orchestrator.run_step import _consume_completion_report
from runtime.orchestrator.task_selection import TaskSelectionError, resolve_task_selection
from runtime.platform.isolation import PlatformIsolation
from scripts.test_agent_retirement import PREFIX, fixture


def pin(org: OrgState, executor: str, *, name: str = "worker", model: str | None = None) -> None:
    paths = OrgPaths(org.root)
    agent = prompt_loader.load_agent(paths, name)
    (paths.agents_dir / f"{name}.md").write_text(render_agent_text(
        replace(agent, executor=executor, model=model, reasoning_effort=None)))


@pytest.mark.parametrize("executor,models,wrong", [
    ("claude", ["fable", "opus", "sonnet[1m]", "opusplan", "default", "best",
                "claude-sonnet-4-20250514", "us.anthropic.claude-opus-4-6-v1:0"], "gpt-5"),
    ("codex", ["gpt-5", "gpt-6.2-sol", "gpt-5.1-codex-mini", "codex-mini-latest", "o3"], "fable"),
    ("opencode", ["anthropic/claude-sonnet-4-6", "openai/gpt-5#high", "provider/org/model"], "opus"),
    ("pi", ["sonnet", "gpt-5", "anthropic/claude-sonnet-4-6:high", "provider/model:ordinary",
            "qwen2.5-coder:7b", "*sonnet*"], "bad model\n"),
])
async def test_admission_shapes_without_effort(tmp_path: Path, executor: str, models: list[str], wrong: str) -> None:
    async with fixture(tmp_path / "scratch") as (org, client):
        pin(org, executor)
        for model in [None, *models]:
            response = await client.post(f"{PREFIX}/tasks", json={
                "owner": "worker", "brief": "Synthetic shape selection", "model": model})
            assert response.status_code == 200, (model, response.text)
            saved = org.db.get_task(response.json()["task_id"])
            assert (saved.model_override, saved.reasoning_effort_override) == (model, None)
        before = list(org.db.execute("SELECT * FROM tasks").fetchall())
        queue = org.orchestrator._queue._queue.qsize()
        response = await client.post(f"{PREFIX}/tasks", json={
            "owner": "worker", "brief": "Refuse wrong shape", "model": wrong})
        assert response.status_code == 422, response.text
        detail = response.json()["detail"]
        assert set(detail) == {"code", "reason", "executor", "valid_options"}
        assert detail["code"] == "invalid_task_selection" and detail["executor"] == executor
        assert "model" in detail["reason"] and "builtin_model_aliases" in detail["reason"]
        assert any("shape" in value for value in detail["valid_options"])
        assert list(org.db.execute("SELECT * FROM tasks").fetchall()) == before
        assert org.orchestrator._queue._queue.qsize() == queue


async def test_exact_config_alias_and_composition(tmp_path: Path) -> None:
    async with fixture(tmp_path / "scratch") as (org, client):
        pin(org, "codex")
        payload = {"owner": "worker", "brief": "Configured unusual name", "model": "private-next"}
        refused = await client.post(f"{PREFIX}/tasks", json=payload)
        assert refused.status_code == 422, refused.text
        with patch.dict("os.environ", {"HAPPYRANCH_BUILTIN_MODEL_ALIASES": '{"codex":["private-next"]}'}):
            settings = config.Settings()
        with patch.object(config, "settings", settings):
            accepted = await client.post(f"{PREFIX}/tasks", json=payload)
            assert accepted.status_code == 200, accepted.text
            assert org.db.get_task(accepted.json()["task_id"]).model_override == "private-next"
            for invalid in ("private-next-typo", "PRIVATE-NEXT"):
                response = await client.post(f"{PREFIX}/tasks", json={**payload, "model": invalid})
                assert response.status_code == 422, response.text
            pin(org, "claude")
            assert (await client.post(f"{PREFIX}/tasks", json=payload)).status_code == 422
            # Alias acceptance cannot waive the existing effort composition guard.
            pin(org, "opencode")
            settings.builtin_model_aliases["opencode"] = ["private-next"]
            response = await client.post(f"{PREFIX}/tasks", json={**payload, "reasoning_effort": "high"})
            assert response.status_code == 422 and "provider/model" in response.text


@pytest.mark.parametrize("kind,location", [
    ("delegate", "delegate first leg"), ("then", "delegate first leg then leg 1"),
    ("fanout", "fanout child 2"), ("nested", "fanout child 2 then leg 1"),
])
async def test_whole_decision_refused_before_child_allocation(tmp_path: Path, kind: str, location: str) -> None:
    async with fixture(tmp_path / "scratch", workers=("worker", "sibling")) as (org, _):
        pin(org, "codex", name="worker")
        pin(org, "codex", name="sibling")
        child = {"agent": "worker", "prompt": "Synthetic first", "model": "gpt-5"}
        bad = {"agent": "sibling", "prompt": "Synthetic invalid", "model": "opus"}
        if kind == "delegate":
            decision = {"action": "delegate", **bad}
        elif kind == "then":
            decision = {"action": "delegate", **child, "then": [bad]}
        else:
            second = bad if kind == "fanout" else {**child, "then": [bad]}
            decision = {"action": "fanout", "width_cap_ack": 2, "children": [child, second]}
        db = org.db
        owner = "TASK-model-owner"
        sid = "synthetic-model-owner-session"
        db.insert_task(TaskRecord(id=owner, assigned_agent="manager", team="retiring", brief="Synthetic decision",
            task_type="task", status=TaskStatus.IN_PROGRESS, current_session_id=sid, orchestration_step_count=1))
        db._task_pause_store.ensure_uncommitted(owner)
        db._conn.commit()
        db.insert_task_result(owner, "manager", sid, "Synthetic decision", 90, decision_json=json.dumps(decision))
        row = db.get_latest_task_result(owner, "manager", sid)
        before = [tuple(r) for r in db.execute("SELECT * FROM tasks").fetchall()]
        statements = []
        db._conn.set_trace_callback(statements.append)
        try:
            _consume_completion_report(org.orchestrator, owner, completion_report_from_result_row(owner, row),
                result_row_id=row["id"], reclaim_terminal_worktree=False)
        finally:
            db._conn.set_trace_callback(None)
        assert db.get_children(owner) == [], "invalid model must refuse the entire decision"
        assert not any(s.lstrip().upper().startswith("INSERT INTO TASKS ") for s in statements)
        assert db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == len(before)
        current = db.get_task(owner)
        assert (current.status, current.active_chain, current.active_fanout) == (TaskStatus.PENDING, None, None)
        feedback = db.execute("SELECT output_summary FROM task_results WHERE task_id=? AND confidence_score=0", (owner,)).fetchall()
        assert len(feedback) == 1
        for part in (location, "codex", "shape", "builtin_model_aliases", "Valid options"):
            assert part in feedback[0]["output_summary"]
        assert org.orchestrator._queue._queue.get_nowait()[1] == owner
        assert org.orchestrator._queue._queue.empty()
        assert not [a for a in db.get_audit_logs(owner) if a["action"] in {"fanout_spawned", "chain_auto_advance"}]


async def test_saved_override_refused_after_harness_change(tmp_path: Path) -> None:
    async with fixture(tmp_path / "scratch") as (org, client):
        created = await client.post(f"{PREFIX}/tasks", json={
            "owner": "worker", "brief": "Saved before switch", "model": "opus"})
        assert created.status_code == 200, created.text
        task_id = created.json()["task_id"]
        pin(org, "codex")
        build = Mock(side_effect=AssertionError("stale model reached executor construction"))
        with patch.object(org.orchestrator, "_build_executor", build):
            result, report = org.orchestrator._run_agent_impl(
                task_id, "worker", "Synthetic launch recheck", runtime_session_id="synthetic-launch")
        build.assert_not_called()
        assert not result.success and result.failure_category == "pre_launch" and report is None
        assert result.error.startswith("saved model no longer valid for this agent:")
        assert "codex" in result.error and "builtin_model_aliases" in result.error
        assert (org.db.get_task(task_id).model_override, org.db.get_task(task_id).reasoning_effort_override) == ("opus", None)


async def test_pinned_model_save_uses_existing_validator(tmp_path: Path) -> None:
    async with fixture(tmp_path / "scratch") as (org, client):
        pin(org, "codex")
        definition = org.root / "org/agents/worker.md"
        before = definition.read_bytes()
        response = await client.put(f"{PREFIX}/agents/worker/model", json={"model": "opus"})
        assert response.status_code == 422, response.text
        assert response.json()["detail"]["code"] == "invalid_reasoning_effort"
        assert "builtin_model_aliases" in response.text and definition.read_bytes() == before
        response = await client.put(f"{PREFIX}/agents/worker/model", json={"model": "gpt-5"})
        assert response.status_code == 200, response.text
        assert prompt_loader.load_agent(OrgPaths(org.root), "worker").model == "gpt-5"


async def test_custom_profile_keeps_its_model_contract(tmp_path: Path) -> None:
    from runtime.orchestrator.adapter_store import AdapterEntry

    async with fixture(tmp_path / "scratch") as (org, _):
        pin(org, "codex")
        agent = prompt_loader.load_agent(OrgPaths(org.root), "worker")
        with pytest.raises(TaskSelectionError, match="model"):
            resolve_task_selection(agent, "arbitrary-private", None)
        entry = Mock(spec=AdapterEntry, input_options={"version": 2, "model_arg_template": ["--model", "{model}"]})
        custom = ExecutorProfile(name="synthetic-custom", kind="custom", workspace_adapter_id="pi", adapter_id="pi",
                                 command_adapter_id="custom-adapter:synthetic")
        with patch.dict(get_registry()._profiles, {custom.name: custom}), patch(
            "runtime.orchestrator.adapter_store.get_adapter", return_value=entry,
        ):
            assert resolve_task_selection(replace(agent, executor=custom.name), "arbitrary-private", None) == ("arbitrary-private", None)


@pytest.mark.parametrize("cli,provider,model,effort,expected", [
    ("pi", "deepseek", "deepseek-flash", "high",
     ["--provider", "deepseek", "--model", "deepseek-flash", "--thinking", "high"]),
    ("pi", "sail", "zai-org/GLM-5.3", "high",
     ["--provider", "sail", "--model", "zai-org/GLM-5.3", "--thinking", "high"]),
    ("pi", "sail", "sail/zai-org/GLM-5.3", None,
     ["--provider", "sail", "--model", "zai-org/GLM-5.3"]),
    ("pi", "lab", "other/m", None, ["--provider", "lab", "--model", "other/m"]),
    ("pi", "lab", "other/LAB/vendor/m", None, ["--provider", "lab", "--model", "other/LAB/vendor/m"]),
    ("pi", "lab", "lab/other/LAB/m", None, ["--provider", "lab", "--model", "other/LAB/m"]),
    ("pi", "sail", "é" * 256, None, ["--provider", "sail", "--model", "é" * 256]),
    ("pi", "lab", "lab/vendor/m:high", None,
     ["--provider", "lab", "--model", "vendor/m", "--thinking", "high"]),
    ("pi", "lab", "m:high", "high", ["--provider", "lab", "--model", "m", "--thinking", "high"]),
    ("pi", "lab", "m:tag", None, ["--provider", "lab", "--model", "m:tag"]),
    ("pi", None, "lab/m:high", None, ["--model", "lab/m:high"]),
    ("opencode", "lab", "m", "Next_2", ["-m", "lab/m#Next_2"]),
    ("opencode", "lab", "lab/vendor/m#high", "high", ["-m", "lab/vendor/m#high"]),
    ("codex", "lab_a", "gpt-5", "high",
     ["-m", "gpt-5", "--effort", "high", "-c", 'model_provider="lab_a"']),
    ("codex", None, None, "Next_2", ["--effort", "Next_2"]),
    ("codex", None, "gpt-5", None, ["-m", "gpt-5"]),
    ("codex", "01", None, None, ["-c", 'model_provider="01"']),
    ("claude", "vertex", "sonnet", "high", ["--model", "sonnet", "--effort", "high"]),
])
def test_model_provider_argv(tmp_path: Path, cli: str, provider: str | None, model: str | None,
                             effort: str | None, expected: list[str]) -> None:
    from runtime.adapters import get_builtin_catalog
    descriptor = next(d for d in get_builtin_catalog() if d.name == cli)
    kwargs = {"pi": {"prompt": ""}, "opencode": {"workspace": ".", "prompt": ""},
              "codex": {"sandbox_mode": "workspace-write"},
              "claude": {"prompt": "", "permission_mode": "default", "allowed_tools": "happyranch"}}[cli]
    for sid in (None, "synthetic"):
        argv = descriptor.adapter_cls().build_argv(
            "stub", **kwargs, model=model, model_arg=list(descriptor.model_arg),
            reasoning_effort=effort, model_provider=provider, resume_session_id=sid)
        offset = {"opencode": 2, "codex": 4 if sid else 2}.get(cli, 1)
        assert argv[offset:offset + len(expected)] == expected
        assert argv.count("--model") + argv.count("-m") == int(model is not None)
        if cli == "pi":
            tail = ["-p", "--mode", "json"] + (["--session", sid] if sid else [])
            assert argv == ["stub", *expected, *tail]
    if cli == "codex":
        verify_stub_launch(tmp_path / cli, cli, model, provider, effort, expected)


@pytest.mark.parametrize("cli,provider,models", [
    ("pi", "lab", [None, "", " ", ":high", "lab/:high", "lab/vendor/:high", "lab/-m:high",
                   "lab/LAB/m", "LAB/m", "lab/lab/m", "m:high:high", "m:low:high", "m:low", "a"*513, "é"*256 + "a", "/m", "m/", "other//m"]),
    ("opencode", "lab", [None, "m#", "#high", "lab/#high", "lab/m#x/y", "m#a#b",
                         "m#low", "other/m", "Lab/m", "lab/lab/m", "lab/-m", "a//b", "m\u200b"]),
    ("claude", "mantle", ["sonnet", "anthropic.claude-sonnet-4-5-v1:0", "claude-sonnet-4-5"]),
    ("codex", "lab", ["--config", "a b", "m\x00"]),
])
def test_model_provider_rejection(cli: str, provider: str, models: list[str | None]) -> None:
    from runtime.orchestrator.executor_registry import validate_reasoning_selection
    with patch.dict(config.settings.builtin_model_aliases, {cli: [m for m in models if m]}):
        for model in models:
            with pytest.raises(ValueError, match="provider"):
                validate_reasoning_selection(cli, model, "high", model_provider=provider)
    for invalid in ("", " lab", "lab ", "-m", "a/b", "é", "a"*65, "a\n", "a=b", 1, True, [], {}):
        with pytest.raises(ValueError, match="provider"):
            validate_reasoning_selection(cli, "m", None, model_provider=invalid)


def verify_stub_launch(root: Path, cli: str, model: str | None, provider: str | None,
                       effort: str | None, model_args: list[str]) -> None:
    from runtime.orchestrator.executor_binary_registry import set_binary
    from runtime.orchestrator.executor_registry import build_executor
    from runtime.orchestrator.executors import CodexExecutor, PiExecutor
    from runtime.platform.isolation import detect_platform_isolation

    root.mkdir()
    workspace = root / "workspace"
    workspace.mkdir()
    home = root / "home"
    home.mkdir()
    stub = root / cli
    source = (
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "print(json.dumps({'argv': sys.argv, 'stdin': sys.stdin.read()}))\n"
    ).encode()
    stub.write_bytes(source)
    stub.chmod(0o700)
    isolation = type(detect_platform_isolation())
    launch = isolation.launch_executor

    def launch_stub(platform: PlatformIsolation, argv: list[str], **kwargs: Any) -> subprocess.Popen[str]:
        assert argv[0] == str(stub) and not stub.is_symlink() and stub.read_bytes() == source
        return launch(platform, argv, **kwargs)

    with patch.dict(os.environ, {"HOME": str(home), "HAPPYRANCH_DAEMON_HOME": str(home),
                                 "PATH": str(home), "LANG": "C.UTF-8"}, clear=True), patch.object(
        isolation, "launch_executor", autospec=True, side_effect=launch_stub,
    ) as spawned:
        set_binary(cli, str(stub))
        standard = build_executor(cli, config.Settings())
        assert standard._adapter is not None
        if cli == "codex":
            assert isinstance(standard, CodexExecutor)
            fallback = CodexExecutor(str(stub), "workspace-write", ["-m", "{model}"])
        else:
            assert cli == "pi" and isinstance(standard, PiExecutor)
            fallback = PiExecutor(str(stub), ["--model", "{model}"])
        for executor in (standard, fallback):
            for sid in (None, "synthetic-existing"):
                prompt = "Synthetic prompt\nwith an authored second line."
                args = dict(model=model, model_provider=provider, reasoning_effort=effort, resume_session_id=sid)
                if cli == "codex":
                    prefix = ["exec", "resume", sid] if sid else ["exec"]
                    sandbox = ["-c", 'sandbox_mode="workspace-write"'] if sid else ["--sandbox", "workspace-write"]
                    expected = [str(stub), *prefix, *model_args, *sandbox, "-c",
                                "sandbox_workspace_write.network_access=true", "--skip-git-repo-check", "--json", "-"]
                    with pytest.raises(ValueError, match="reasoning_effort"):
                        executor.run(workspace, prompt, reasoning_effort="bad value", resume_session_id=sid)
                else:
                    expected = [str(stub), *model_args, "-p", "--mode", "json"]
                    if sid:
                        expected.extend(["--session", sid])
                spec = executor.build_launch_spec(workspace=workspace, prompt=prompt, **args)
                assert list(spec.argv) == expected
                result = executor.run(workspace, prompt, timeout_seconds=10, **args)
                assert result.success, result.error
                capture = json.loads(result.stdout_tail)
                assert capture["argv"] == expected
                assert capture["stdin"].endswith(prompt) and capture["stdin"].count(prompt) == 1
                assert all(prompt not in arg for arg in capture["argv"])
        assert spawned.call_count == 4


async def test_pi_namespaced_selection_save_reload_and_launch(tmp_path: Path) -> None:
    async with fixture(tmp_path / "scratch") as (org, client):
        pin(org, "pi")
        path = f"{PREFIX}/agents/worker/model"
        fields = {"model_provider": "sail", "model": "zai-org/GLM-5.3", "reasoning_effort": "high"}
        for label, body in (("selected", fields), ("cleared", {"reasoning_effort": None})):
            response = await client.put(path, json={**body, "expected_executor": "pi"})
            assert response.status_code == 200, response.text
            fields.update(body)
            agent = prompt_loader.load_agent(OrgPaths(org.root), "worker")
            assert {key: getattr(agent, key) for key in fields} == fields
            roster = await client.get(f"{PREFIX}/agents")
            row = next(row for row in roster.json()["agents"] if row["name"] == "worker")
            assert {key: row[key] for key in fields} == fields
            model_args = ["--provider", "sail", "--model", "zai-org/GLM-5.3"]
            if fields["reasoning_effort"]:
                model_args.extend(["--thinking", "high"])
            verify_stub_launch(tmp_path / label, "pi", agent.model, agent.model_provider,
                               agent.reasoning_effort, model_args)
        assert [row["payload"] for row in org.db.get_audit_logs("founder") if row["action"] == "agent_managed"] == [
            {"action": "update", "name": "worker", "source": "founder"},
            {"action": "update", "name": "worker", "source": "founder"},
        ]


async def test_pi_provider_selection_boundaries(tmp_path: Path) -> None:
    from runtime.adapters.model_provider import ModelProviderError
    from runtime.orchestrator.executors import PiExecutor

    async with fixture(tmp_path / "scratch") as (org, client):
        pin(org, "pi")
        paths = OrgPaths(org.root)
        path = f"{PREFIX}/agents/worker/model"
        executor = PiExecutor("must-not-launch", ["--model", "{model}"])
        good = [
            ("sail", "m", None), ("sail", "sail/m", None),
            ("Sail", "Sail/zai-org/GLM-5.3", "High"),
            ("lab", "other/lab/vendor/m", None), ("lab", "other/m", None),
            ("sail", "zai-org/GLM-5.3:high", None), ("sail", "zai-org/GLM-5.3:high", "high"),
            ("sail", "zai-org/GLM-5.3:tag", None), ("sail", "é" * 256, None),
            (None, "lab/m:high", None), (None, None, None),
        ]
        for provider, model, effort in good:
            response = await client.put(path, json={"model_provider": provider, "model": model, "reasoning_effort": effort})
            assert response.status_code == 200, response.text
            agent = prompt_loader.load_agent(paths, "worker")
            assert (agent.model_provider, agent.model, agent.reasoning_effort) == (provider, model, effort)
        assert (await client.put(path, json={"model_provider": "sail", "model": "sail/m"})).status_code == 200
        assert (await client.put(path, json={"model_provider": None})).status_code == 200
        agent = prompt_loader.load_agent(paths, "worker")
        assert (agent.model_provider, agent.model, agent.reasoning_effort) == (None, "sail/m", None)
        definition = paths.agents_dir / "worker.md"
        before = definition.read_bytes()
        audit = org.db.get_audit_logs("founder")
        bad = [None, "", "/m", "m/", "other//m", "--m", "sail/-m", "a b", "m\x00", "m\u200b",
               "SAIL/m", "sail/sail/m", "sail/SAIL/m", "m:low", "m:high:high", "a" * 513, "é" * 256 + "a"]
        with patch("runtime.orchestrator.executors._resolve_binary", side_effect=AssertionError(
            "Invalid Pi selection reached executable resolution",
        )) as resolve:
            for provider, model in [*(("sail", model) for model in bad), ("bad/provider", "m")]:
                response = await client.put(path, json={
                    "model_provider": provider, "model": model, "reasoning_effort": "high",
                })
                assert response.status_code == 422, response.text
                detail = response.json()["detail"]
                assert set(detail) == {"code", "reason", "error"}
                assert detail["code"] == "invalid_model_provider"
                with pytest.raises(ModelProviderError) as refused:
                    executor.run(tmp_path, "Must not launch", model=model, model_provider=provider, reasoning_effort="high")
                assert detail == {"code": "invalid_model_provider", "reason": refused.value.reason,
                                  "error": str(refused.value)}
                assert definition.read_bytes() == before and org.db.get_audit_logs("founder") == audit
            resolve.assert_not_called()
