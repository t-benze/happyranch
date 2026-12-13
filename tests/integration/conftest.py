from __future__ import annotations

import os
import json
import subprocess
import time
from pathlib import Path
from typing import TYPE_CHECKING

import httpx
import pytest
import yaml

from runtime.daemon import paths as paths_mod
from runtime.daemon import runtimes as runtimes_mod
from runtime.runtime import RuntimeDir
from tests.helpers import chain_hang
from tests.helpers.deterministic_plan import DeterministicPlan

if TYPE_CHECKING:
    from runtime.orchestrator.agent_def import AgentDef


def _roster_phase_receipt(nodeid: str, **fields: object) -> None:
    """Flush feature outcomes/tracebacks before fixture or process loss."""
    if not nodeid.startswith(('tests/integration/test_human_team_roster_e2e.py::',
                              'tests/integration/test_human_team_roster_browser.py::')):
        return
    from tests.helpers.integration_stub_guard.guard import manifest
    binding = manifest()
    if 'roster' not in binding:
        return
    output = Path(binding['roster']['output'])
    row = {'nodeid': nodeid, 'source_sha': binding['revision'],
           'time_ns': time.time_ns(), 'pid': os.getpid(), **fields}
    with (output / 'pytest-phases.jsonl').open('a') as log:
        log.write(json.dumps(row, sort_keys=True) + '\n')
        log.flush()
        os.fsync(log.fileno())


def pytest_runtest_logstart(nodeid: str, location: tuple) -> None:
    _roster_phase_receipt(nodeid, phase='start', outcome='in_progress')


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    _roster_phase_receipt(report.nodeid, phase=report.when, outcome=report.outcome,
                          duration=report.duration, traceback=report.longreprtext,
                          sections=report.sections)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo):
    if call.when == "call" and call.excinfo and call.excinfo.errisinstance(httpx.ReadTimeout):
        directory = chain_hang.destination(item)
        if directory and "tmp_home" in item.funcargs:
            chain_hang.capture(item.funcargs["tmp_home"], directory, "read-timeout")
    outcome = yield
    if item.path.name != "test_workflow_sequential_e2e.py":
        return
    report = outcome.get_result()
    xml = item.config.getoption("xmlpath")
    if not xml or not Path(xml).is_absolute():
        return  # The lifecycle fixture reports the missing evidence binding.
    path = Path(xml).with_suffix(".phases.jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    # Retain the original failed phase before later fixture/process loss.
    # Across setup/call/teardown, at most 1KiB of traceback is exported.
    previous = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    used = sum(len(row.get("traceback", "").encode()) for row in previous)
    row = dict(phase=report.when, outcome=report.outcome, duration=report.duration)
    if not previous:
        row["nodeid"] = item.nodeid
    if report.failed:
        from tests.helpers.workflow_lifecycle_capture.sitecustomize import _sanitize
        row["traceback"] = _sanitize(report.longreprtext.encode()).encode()[:max(0, 1024 - used)].decode(errors="ignore")
    with path.open("a") as stream:
        stream.write(json.dumps(row, sort_keys=True) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def pytest_configure(config):
    """Warn if a production daemon is running — it will inflate RSS during tests.

    Integration tests run an isolated daemon (via HAPPYRANCH_DAEMON_HOME in a
    tmp dir) so data is never shared with the production daemon, but both
    processes run on the same machine.  A production daemon with active
    Claude sessions can add 200-400+ MB of shared-machine RAM, making
    "memory spike" reports misleading.
    """
    from runtime.daemon import paths as _paths
    pid_file = _paths.pid_file()
    if not pid_file.exists():
        return
    try:
        pid = int(pid_file.read_text().strip())
    except (ValueError, OSError):
        return
    try:
        os.kill(pid, 0)  # 0 = just check existence, no signal sent
    except (ProcessLookupError, PermissionError):
        return
    import warnings
    warnings.warn(
        f"\n[happyranch] Production daemon (pid={pid}) is running alongside "
        f"integration tests. Each test spawns its own isolated daemon, but "
        f"both share machine RAM. Active Claude sessions in the production "
        f"daemon can cause 300-400 MB memory spikes.",
        UserWarning,
        stacklevel=1,
    )


@pytest.fixture
def tmp_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HAPPYRANCH_DAEMON_HOME", str(tmp_path / ".happyranch"))
    # Bind an ephemeral port so a developer's production daemon (which holds
    # 8765 by default) doesn't kill the integration suite with EADDRINUSE.
    # Tests read the actual port from paths.port_file() so this is transparent.
    monkeypatch.setenv("HAPPYRANCH_DAEMON_PORT", "0")
    return tmp_path / ".happyranch"


DEFAULT_TEST_SLUG = "test"


@pytest.fixture
def runtime_container(tmp_path: Path) -> Path:
    """Create a fresh multi-org runtime container."""
    return RuntimeDir.init(tmp_path / "runtime").root


@pytest.fixture
def runtime(runtime_container: Path, request: pytest.FixtureRequest) -> Path:
    """Materialize a default org under <container>/orgs/test/.

    Returns the ORG ROOT so existing tests that reference
    ``runtime/org/agents`` and ``runtime/workspaces/<agent>`` keep working
    against the multi-org layout. The daemon ``register`` call uses the
    container path (see ``live_daemon``), not this org root.
    """
    org_root = runtime_container / "orgs" / DEFAULT_TEST_SLUG
    (org_root / "org" / "agents").mkdir(parents=True, exist_ok=True)
    (org_root / "workspaces").mkdir(parents=True, exist_ok=True)
    (org_root / "kb").mkdir(parents=True, exist_ok=True)
    # Seed engineering + content teams so /tasks (which defaults to team=engineering)
    # and the content-team end-to-end flows have valid managers to dispatch to.
    (org_root / "org" / "teams.yaml").write_text(
        "teams:\n"
        "  engineering:\n"
        "    manager: engineering_head\n"
        "    workers: [product_manager, dev_agent, payment_agent, qa_engineer, code_reviewer]\n"
        "  content:\n"
        "    manager: content_manager\n"
        "    workers: [content_writer, content_qa, seo_agent]\n"
    )
    # Startup initializes manager selectors from the live roster. Supply the
    # roster before registration, rather than first writing it after startup.
    # The Codex smoke deliberately exercises supported pending approval instead.
    teams = yaml.safe_load((org_root / "org" / "teams.yaml").read_text())["teams"]
    for config in teams.values():
        for agent in (config["manager"], *config["workers"]):
            bootstrap = (agent == "engineering_head"
                and request.node.name == "test_register_and_run_completes_via_codex_callback")
            seed_agent_definition(org_root, agent, executor="codex" if bootstrap else "claude",
                                  pending=bootstrap)
    # NOTE: artifacts/ is intentionally NOT created here.
    # tests/integration/test_artifacts_e2e.py::test_lifespan_creates_artifacts_dir_for_existing_org
    # depends on this absence to exercise the daemon's startup mkdir. Do not add it.
    if request.node.path.name in ("test_chain_e2e.py", "test_workflow_sequential_e2e.py"):
        # These scoped hosted modules own this freshly created skeleton.
        # Match explicit org creation: observing an absent DB at startup is
        # not fresh-creation authority. Never synthesize lifecycle state.
        from runtime.infrastructure.workflow_schema import initialize_fresh_org_database
        from runtime.infrastructure.task_pause_controls import install_pause_schema
        from runtime.orchestrator.org_config import initialize_fresh_reviewer_agents
        from runtime.orchestrator._paths import OrgPaths

        database = initialize_fresh_org_database(org_root / "happyranch.db", expected_org_slug=DEFAULT_TEST_SLUG)
        try:
            install_pause_schema(database, org_slug=DEFAULT_TEST_SLUG)
            initialize_fresh_reviewer_agents(OrgPaths(org_root), database)
        finally:
            database.close()
    return org_root


def seed_agent_definition(org_root: Path, agent: str, *, executor: str = "claude",
                          pending: bool = False) -> AgentDef:
    """Render a roster member for supported startup or example-based attachment."""
    from runtime.orchestrator.agent_def import AgentDef, render_agent_text

    teams = yaml.safe_load((org_root / "org" / "teams.yaml").read_text())["teams"]
    membership = [
        (team, "manager" if config["manager"] == agent else "worker")
        for team, config in teams.items()
        if agent == config["manager"] or agent in config["workers"]
    ]
    assert len(membership) == 1, f"test agent {agent!r} must have exactly one team membership"
    team, role = membership[0]
    agent_def = AgentDef(
        name=agent, team=team, role=role, executor=executor,
        allow_rules=(), repos={}, enrolled_by=None, enrolled_at_task=None,
        enrolled_at=None, system_prompt=f"You are {agent}.",
        description="Integration test agent.", model=None,
    )
    agents_dir = org_root / "org" / "agents"
    if pending:
        agents_dir /= "_pending"
    agents_dir.mkdir(parents=True, exist_ok=True)
    (agents_dir / f"{agent}.md").write_text(render_agent_text(agent_def))
    return agent_def


def seed_workspace(org_root: Path, agent: str, *, executor: str = "claude") -> Path:
    """Provision the active-agent layout needed for `_run_agent`.

    THR-095 made ``org/agents/<name>.md`` the single authoritative launch
    configuration.  A workspace directory alone is deliberately not an
    active agent, so the integration fixture must materialize both surfaces.

    The workspace is converged through the same ``ContextBuilder`` helper used
    by real enrollment/init-agent paths. In particular, the fixture never
    hand-writes either member of the canonical ``AGENTS.md`` plus
    ``CLAUDE.md -> AGENTS.md`` instruction pair.

    Every entry under
    ``.claude/skills/`` is owned by the daemon's canonical-skill
    materializer: it builds the canonical ``start-task`` package and creates
    a managed symlink at ``.claude/skills/start-task`` BEFORE the
    orchestrator's WorkspaceNotInitialized guard checks the start-task
    SKILL.md marker (``_run_agent`` / thread_runner materialize first).

    The fixture must NOT create an ordinary directory at that managed-symlink
    path: the materializer is fail-closed and refuses ordinary directories
    at expected link paths with
    ``SymlinkMaterializationError(ordinary_dir_at_link_path)``, which would
    abort every task/thread executor spawn (DREAM-405 finding 2, PR #691).

    The fake executors parse task/session identity from the prompt, but the
    workspace still has to satisfy the same launch preconditions as a real
    enrolled agent."""
    from runtime.config import Settings
    from runtime.orchestrator._paths import OrgPaths
    from runtime.orchestrator.context_builder import ContextBuilder

    agent_def = seed_agent_definition(org_root, agent, executor=executor)

    ws = org_root / "workspaces" / agent
    ContextBuilder(
        Settings(), OrgPaths(root=org_root), slug=org_root.name,
    ).ensure_workspace_ready(
        ws,
        agent,
        agent_def.system_prompt,
        provider=executor,
    )
    return ws


@pytest.fixture
def fake_claude_plan_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Pre-declare FAKE_CLAUDE_PLAN so the daemon inherits it at launch time.

    The test body writes the plan script at this path AFTER the daemon is up,
    but BEFORE the daemon spawns fake_claude (i.e. before submitting a task).
    Setting the env var in the daemon's parent process is a no-op once the
    daemon is running, so this must happen during fixture setup.
    """
    plan_path = DeterministicPlan(tmp_path / "plan.sh")
    monkeypatch.setenv("FAKE_CLAUDE_PLAN", str(plan_path))
    return plan_path


@pytest.fixture
def fake_codex_plan_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Pre-declare FAKE_CODEX_PLAN so the daemon inherits it at launch time."""
    plan_path = DeterministicPlan(tmp_path / "plan_codex.sh")
    monkeypatch.setenv("FAKE_CODEX_PLAN", str(plan_path))
    return plan_path


@pytest.fixture
def fake_opencode_thread_plan_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Pre-declare FAKE_OPENCODE_THREAD_PLAN so the daemon inherits it.

    Same shape as fake_claude_thread_plan_env but routes to a separate
    script for thread invocations (detected by `Your invocation_token:`).
    """
    plan_path = DeterministicPlan(tmp_path / "thread_plan_opencode.sh")
    monkeypatch.setenv("FAKE_OPENCODE_THREAD_PLAN", str(plan_path))
    return plan_path


@pytest.fixture
def fake_claude_thread_plan_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Pre-declare FAKE_CLAUDE_THREAD_PLAN so the daemon inherits it.

    Same shape as fake_claude_plan_env but routes to a separate script when
    the prompt is a thread invocation (detected by `Your invocation_token:`).
    """
    plan_path = DeterministicPlan(tmp_path / "thread_plan.sh")
    monkeypatch.setenv("FAKE_CLAUDE_THREAD_PLAN", str(plan_path))
    return plan_path


@pytest.fixture
def fake_plan_env(fake_claude_plan_env: Path) -> Path:
    """Backward-compatible alias for the Claude plan env fixture."""
    return fake_claude_plan_env


def _nested_daemon_env() -> dict[str, str]:
    """Isolate only the nested daemon; never change the outer job environment."""
    child_env = os.environ.copy()
    child_env.pop("HAPPYRANCH_TASK_TMP_ROOT", None)
    child_env.pop("HAPPYRANCH_TASK_SCRATCH_MANIFEST", None)
    return child_env


@pytest.fixture
def workflow_lifecycle_capture(request, tmp_path, tmp_home, runtime, monkeypatch):
    """Opt-in U3 observer and durable, whitelisted evidence after daemon teardown."""
    if request.node.path.name != "test_workflow_sequential_e2e.py":
        yield None
        return
    import hashlib
    import re
    from tests.helpers.integration_stub_guard.guard import manifest
    from tests.helpers.workflow_lifecycle_capture.sitecustomize import SOURCE_FILES, export_case

    parent = manifest()
    source = Path(parent["source"])
    private = tmp_path / "workflow-capture"
    private.mkdir(mode=0o700)
    xml = request.config.getoption("xmlpath")
    if not xml or not Path(xml).is_absolute():
        raise RuntimeError("U3 requires an absolute --junitxml outside disposable roots")
    destination = Path(xml).parent / "workflow-receipts"
    for disposable in (Path(parent["root"]), tmp_path, tmp_home):
        if destination.resolve().is_relative_to(disposable.resolve()):
            raise RuntimeError("U3 evidence would be erased with disposable roots")
    destination.mkdir(parents=True, exist_ok=True)
    binding = dict(source=str(source), revision=parent["revision"], private=str(private),
        home=str(tmp_home), org_root=str(runtime), nodeid=request.node.nodeid,
        hashes={name: hashlib.sha256((source / name).read_bytes()).hexdigest() for name in SOURCE_FILES})
    (private / "binding.json").write_text(json.dumps(binding, sort_keys=True))
    monkeypatch.setenv("HAPPYRANCH_WORKFLOW_CAPTURE", str(private / "binding.json"))
    observer = source / "tests/helpers/workflow_lifecycle_capture"
    monkeypatch.setenv("PYTHONPATH", str(observer) + os.pathsep + os.environ["PYTHONPATH"])
    try:
        yield private
    finally:
        name = re.sub(r"[^A-Za-z0-9_.-]", "_", request.node.name)
        export_case(binding, destination / (name + ".json"))


@pytest.fixture
def live_daemon(
    tmp_home,
    runtime_container,
    runtime,
    fake_claude,
    fake_codex,
    fake_opencode,
    fake_claude_plan_env,
    fake_codex_plan_env,
    fake_claude_thread_plan_env,
    fake_opencode_thread_plan_env,
    workflow_lifecycle_capture,
    monkeypatch,
    request,
):
    """Start the daemon via scripts/daemon.sh and stop it after the test."""
    monkeypatch.setenv("HAPPYRANCH_CLAUDE_CLI_PATH", str(fake_claude))
    monkeypatch.setenv("HAPPYRANCH_CODEX_CLI_PATH", str(fake_codex))
    monkeypatch.setenv("HAPPYRANCH_OPENCODE_CLI_PATH", str(fake_opencode))
    # The daemon is a nested process: it must receive a copied environment
    # without only the outer task-containment contract, then establish its own
    # containment for executor children.  Preserve TMPDIR/TMP/TEMP and every
    # other test/outer-job setting.
    # Disable executor launch spacing (issue #85) so integration runs stay fast
    # and deterministic — the 1.5s default would serialize same-provider launches.
    monkeypatch.setenv("HAPPYRANCH_EXECUTOR_LAUNCH_SPACING_SECONDS", "0")
    # Executor launch is registration-only. Pin the test binaries in the
    # isolated machine-local registry before the daemon starts.
    from runtime.orchestrator.executor_binary_registry import save_registry
    save_registry({
        "claude": str(fake_claude),
        "codex": str(fake_codex),
        "opencode": str(fake_opencode),
    })
    from runtime.daemon import runtimes as runtimes_mod

    runtimes_mod.register(runtime_container)
    script = Path(__file__).resolve().parent.parent.parent / "scripts" / "daemon.sh"
    capture_binding = None
    capture_directory = None
    if request.node.name == "test_two_orgs_run_tasks_concurrently_under_one_daemon":
        from tests.helpers.two_org_prelaunch_capture.sitecustomize import source_binding
        from tests.helpers.integration_stub_guard.guard import manifest
        parent = manifest()
        capture_directory = tmp_home / "two-org-prelaunch"
        capture_directory.mkdir(parents=True, mode=0o700)
        capture_binding = source_binding(Path(parent["source"]), parent["revision"],
                                         deadline=time.monotonic() + 1)
        binding_path = capture_directory / "binding.json"
        import json
        binding_path.write_text(json.dumps(capture_binding, sort_keys=True))
        binding_path.chmod(0o600)
        monkeypatch.setenv("HAPPYRANCH_TWO_ORG_CAPTURE", str(binding_path))
        observer = Path(parent["source"]) / "tests/helpers/two_org_prelaunch_capture"
        monkeypatch.setenv("PYTHONPATH", str(observer) + os.pathsep + os.environ["PYTHONPATH"])
    directory = chain_hang.destination(request.node)
    start_env = _nested_daemon_env()
    if directory:
        start_env["CHAIN_HANG_CAPTURE"] = "1"
    try:
        subprocess.run([str(script), "start"], check=True, env=start_env)
        # Wait for /health to respond
        deadline = time.time() + 5
        while time.time() < deadline:
            if paths_mod.port_file().exists():
                port = paths_mod.port_file().read_text().strip()
                try:
                    r = httpx.get(f"http://127.0.0.1:{port}/api/v1/health", timeout=1.0)
                    if r.status_code == 200:
                        yield port
                        break
                except httpx.HTTPError:
                    pass
            time.sleep(0.2)
        else:
            raise RuntimeError("daemon failed to start")

    finally:
        if directory:
            # Keep daemon.sh in charge of TERM, its full 60 s grace and KILL.
            with subprocess.Popen([str(script), "stop"], env=_nested_daemon_env()) as stop:
                try:
                    stop.wait(timeout=58)
                except subprocess.TimeoutExpired:
                    chain_hang.capture(tmp_home, directory, "before-kill")
        else:
            subprocess.run([str(script), "stop"], check=False, env=_nested_daemon_env())
        # Only the selected roster feature retains its fixture-owned daemon
        # stderr. Default/canonical callback fixtures keep their original tail.
        if request.node.path.name in ("test_human_team_roster_e2e.py", "test_human_team_roster_browser.py"):
            log_path = paths_mod.log_file()
            if (log_path.is_file() and not log_path.is_symlink()
                    and log_path.resolve().is_relative_to(tmp_home.resolve())
                    and log_path.stat().st_uid == os.getuid()):
                (tmp_home.parent / "C-fixture-daemon.log").write_bytes(log_path.read_bytes())
        if capture_binding is not None:
            from scripts.jenkins_mac_guest import _read_two_org_prelaunch_exception
            import json
            for org in ("alpha", "beta"):
                row = _read_two_org_prelaunch_exception(
                    capture_directory, org, deadline=time.monotonic() + 1,
                    revision=capture_binding["revision"], source_digest=capture_binding["digest"])
                print("two-org prelaunch observation: " + json.dumps(row, sort_keys=True))


@pytest.fixture
def live_daemon_idle(
    tmp_home,
    fake_claude,
    fake_codex,
    fake_opencode,
    fake_claude_plan_env,
    fake_codex_plan_env,
    monkeypatch,
):
    """Start the daemon with no active runtime registered yet."""
    monkeypatch.setenv("HAPPYRANCH_CLAUDE_CLI_PATH", str(fake_claude))
    monkeypatch.setenv("HAPPYRANCH_CODEX_CLI_PATH", str(fake_codex))
    monkeypatch.setenv("HAPPYRANCH_OPENCODE_CLI_PATH", str(fake_opencode))
    # Match live_daemon: copy the environment at the subprocess boundary;
    # remove only the two markers from the child, retaining the parent intact.
    # Disable executor launch spacing (issue #85) — see live_daemon.
    monkeypatch.setenv("HAPPYRANCH_EXECUTOR_LAUNCH_SPACING_SECONDS", "0")
    # Executor launch is registration-only. The idle daemon still needs the
    # isolated machine registry before a runtime is registered later.
    from runtime.orchestrator.executor_binary_registry import save_registry

    save_registry({
        "claude": str(fake_claude),
        "codex": str(fake_codex),
        "opencode": str(fake_opencode),
    })
    script = Path(__file__).resolve().parent.parent.parent / "scripts" / "daemon.sh"
    try:
        subprocess.run([str(script), "start"], check=True, env=_nested_daemon_env())
        deadline = time.time() + 5
        while time.time() < deadline:
            if paths_mod.port_file().exists():
                port = paths_mod.port_file().read_text().strip()
                try:
                    r = httpx.get(f"http://127.0.0.1:{port}/api/v1/health", timeout=1.0)
                    if r.status_code == 200:
                        yield port
                        break
                except httpx.HTTPError:
                    pass
            time.sleep(0.2)
        else:
            raise RuntimeError("daemon failed to start")

    finally:
        subprocess.run([str(script), "stop"], check=False, env=_nested_daemon_env())
