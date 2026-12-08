# Python units were deleted by THR-291 seq40. Lane admission occurs before
# test-module collection; integration still requires the isolated parent.
# Keep integration parent validation ahead of runtime imports as well as the
# effective-config check below (which handles pytest's final parsed options).
import os
import sys

expression = ""
for index, argument in enumerate(sys.argv[1:], 1):
    if argument in ("-m", "--markexpr"):
        expression = sys.argv[index + 1]
    elif argument.startswith("--markexpr="):
        expression = argument.split("=", 1)[1]
    elif argument.startswith("-m"):
        expression = argument[2:].removeprefix("=")
if expression not in ("", "not integration") and "HAPPYRANCH_TEST_PARENT_MANIFEST" not in os.environ:
    raise RuntimeError("use tests/helpers/integration_parent.py before integration collection")

if "HAPPYRANCH_TEST_PARENT_MANIFEST" in os.environ:
    from tests.helpers.integration_stub_guard.guard import require_parent_environment
    require_parent_environment()

from collections.abc import Iterator
from pathlib import Path

import pytest

from runtime.config import Settings
from runtime.infrastructure.database import Database
from runtime.orchestrator._paths import OrgPaths
from runtime.runtime import RuntimeDir


# Standard test agents that many modules invoke through _run_agent or
# run_invocation. Under THR-095/TASK-5293 launch is fail-closed, so tests
# that previously relied on a silent claude fallback now need active
# AgentDef frontmatter. Modules with special agent requirements can
# override or supplement this list in their own fixtures.
_TEST_AGENT_NAMES = (
    "engineering_head", "product_manager", "dev_agent", "payment_agent",
    "qa_engineer", "senior_dev", "content_head", "content_agent",
    "alice", "bob",
)


# This explicit existing lane is the only unmarked Python selection left.
# Default/broad invocations must refuse before collecting any test modules.
_PLATFORM_FILES = frozenset((
    'tests/daemon/test_task_cleanup_recovery.py',
    'tests/test_canonical_production_bound.py',
    'tests/test_canonical_skill_store.py',
    'tests/test_prelaunch_integrity_validation.py',
    'tests/test_skill_cutover_completeness.py',
    'tests/test_system_contract_materialization.py',
    'tests/test_thr070_skill_freshness.py',
    'tests/test_workspace_adapters.py',
))


def pytest_configure(config):
    import os

    expression = config.getoption("markexpr")
    if expression == "integration":
        if "HAPPYRANCH_TEST_PARENT_MANIFEST" not in os.environ:
            raise pytest.UsageError("integration collection requires tests/helpers/integration_parent.py")
        from tests.helpers.integration_stub_guard.guard import require_parent_environment
        require_parent_environment()
        return
    root = Path(__file__).resolve().parents[1]
    selected = []
    for argument in config.args:
        path = Path(argument.split("::", 1)[0]).resolve()
        try:
            selected.append(path.relative_to(root).as_posix())
        except ValueError:
            raise pytest.UsageError("Python platform selection must stay inside this checkout") from None
    if expression not in ("", "not integration") or not selected or not set(selected) <= _PLATFORM_FILES:
        raise pytest.UsageError(
            "Python units RETIRED (THR-291 seq40); use explicit canonical platform files "
            "or the approved integration parent with -m integration. Fresh E2E coverage is PENDING."
        )


def seed_test_agents(paths: OrgPaths, names: tuple[str, ...] | None = None) -> None:
    """Write active AgentDef frontmatter for test agents under ``paths``."""
    from runtime.orchestrator.agent_def import AgentDef, render_agent_text
    paths.agents_dir.mkdir(parents=True, exist_ok=True)
    for name in (names or _TEST_AGENT_NAMES):
        ad = AgentDef(
            name=name, team="engineering", role="manager",
            executor="claude", allow_rules=(), repos={},
            enrolled_by=None, enrolled_at_task=None, enrolled_at=None,
            system_prompt=f"You are {name}.", description="", model=None,
        )
        (paths.agents_dir / f"{name}.md").write_text(render_agent_text(ad))


# ── Test-mode platform isolation ──────────────────────────────────────
# Test environments use a same-owner launch double so subprocess mocks remain
# interceptable on both supported platforms.
# This fixture monkeypatches detect_platform_isolation to return a
# test-mode isolation that permits same-owner launches (the user running
# the tests IS both daemon and executor). Direct platform evidence lives in
# test_canonical_production_bound.py and the Linux platform operation tests.

_TEST_ISOLATION_FIXTURE_ACTIVE = True


@pytest.fixture(autouse=True)
def _test_mode_platform_isolation(monkeypatch):
    """Install a test-mode platform detector that permits same-owner launches.

    Set HAPPYRANCH_TEST_REAL_PLATFORM=1 in platform-specific CI to exercise
    the production adapter throughout the canonical-store suites.
    """
    import os

    if (
        not _TEST_ISOLATION_FIXTURE_ACTIVE
        or os.environ.get("HAPPYRANCH_TEST_REAL_PLATFORM") == "1"
    ):
        yield
        return

    from runtime.platform.isolation import (
        PlatformIsolationError,
        _PosixSameOwnerIsolation,
        detect_platform_isolation as _real_detect,
    )
    import subprocess
    import sys

    class _TestPlatformIsolation(_PosixSameOwnerIsolation):
        """Test-mode same-owner isolation for retained platform tests.

        The test process runs as both daemon and executor — the executor
        and daemon share the same OS identity.

        The link-writer surface (``create_relative_symlink``,
        ``withdraw_workspace_link``, ``admit_skills_directory``,
        ``verify_workspace_link``) is INHERITED from the production POSIX
        implementation so the retained platform lane exercises the REAL THR-190 PR-B
        containment enforcement (no-follow admission, resolved-parent
        containment, atomic pinned-dirfd writes). A test-only writer that
        bypassed containment would create a false green — deliberately not
        done here. Only the executor launcher is overridden: it delegates to
        ``executors.subprocess.Popen`` so test mocks intercept the call (the
        same module ``_run_command`` uses).
        """

        def launch_executor(
            self,
            cmd: list[str],
            *,
            cwd: Path,
            env: dict[str, str],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text: bool = True,
        ):
            """Test-mode launch: delegates to executors.subprocess.Popen
            so that test mocks on runtime.orchestrator.executors.subprocess
            intercept the call (the same module _run_command uses).
            """
            import runtime.orchestrator.executors as _exec_mod
            return _exec_mod.subprocess.Popen(
                cmd,
                cwd=str(cwd),
                stdin=stdin,
                stdout=stdout,
                stderr=stderr,
                text=text,
                env=env,
            )

    def _test_detect():
        return _TestPlatformIsolation()

    monkeypatch.setattr(
        "runtime.platform.isolation.detect_platform_isolation",
        _test_detect,
    )
    # `from X import Y` creates module-local names that are NOT updated
    # when X.Y is monkeypatched.  Sweep runtime.* modules for every
    # detect_platform_isolation reference that still points at the
    # original (_real_detect) and patch each one.
    for _mod_name, _mod in list(sys.modules.items()):
        if not _mod_name.startswith("runtime."):
            continue
        try:
            if getattr(_mod, "detect_platform_isolation", None) is _real_detect:
                monkeypatch.setattr(
                    f"{_mod_name}.detect_platform_isolation", _test_detect,
                )
        except Exception:
            pass
    # Explicit anchors for grep discoverability
    monkeypatch.setattr(
        "runtime.orchestrator.executors.detect_platform_isolation",
        _test_detect,
    )
    yield


@pytest.fixture
def tmp_dir(tmp_path: Path) -> Path:
    return tmp_path


@pytest.fixture
def test_settings(tmp_dir: Path) -> Settings:
    return Settings(project_root=tmp_dir)


@pytest.fixture(autouse=True)
def _isolate_canonical_store(tmp_path: Path):
    """Point HAPPYRANCH_DAEMON_HOME at a temp dir for test isolation.

    The canonical skill store resolves its root from daemon_home. In tests,
    this must point at a temp directory so no real user state leaks.
    """
    import os
    old = os.environ.get("HAPPYRANCH_DAEMON_HOME")
    os.environ["HAPPYRANCH_DAEMON_HOME"] = str(tmp_path / ".happyranch")
    yield
    if old is not None:
        os.environ["HAPPYRANCH_DAEMON_HOME"] = old
    else:
        os.environ.pop("HAPPYRANCH_DAEMON_HOME", None)


@pytest.fixture
def test_runtime(tmp_dir: Path) -> OrgPaths:
    """OrgPaths rooted at <tmp>/runtime/orgs/test/.

    Historical name kept for backward compatibility — tests treat this as the
    single per-org root, not the multi-org container. The multi-org RuntimeDir
    is materialized at <tmp>/runtime/ so ``RuntimeDir.load`` could re-read it.
    """
    rt = RuntimeDir.init(tmp_dir / "runtime")
    return OrgPaths(root=rt.orgs_dir / "test")


@pytest.fixture
def db(tmp_dir: Path) -> Iterator[Database]:
    """A fresh Database instance backed by a temporary file."""
    database = Database(tmp_dir / "test.db")
    try:
        yield database
    finally:
        database.close()


@pytest.fixture(autouse=True)
def _deterministic_throttle():
    """Install a no-spacing, no-backoff, roomy-ceiling executor throttle for the
    retained lanes (issue #85).

    The real defaults (spacing 1.5s, backoff [5,15,45]) would make any test that
    launches a provider subprocess sleep on real wall-clock time. The global
    throttle is still neutralized for the preserved fixtures. This is not
    evidence of production throttle behavior.
    """
    from runtime.orchestrator import throttle

    throttle.set_throttle(
        throttle.ProviderThrottle(
            ceiling_default=64, spacing_seconds=0.0, backoff_seconds=()
        )
    )
    yield
    throttle.reset_throttle()


@pytest.fixture(autouse=True)
def _isolate_org_slug():
    """Clear HAPPYRANCH_ORG_SLUG so tests aren't contaminated by ambient env.

    The CLI's ``resolve_org_slug`` checks HAPPYRANCH_ORG_SLUG before falling
    back to the mock-controlled available-orgs list.  An ambient value (e.g.
    ``happyranch`` from a developer shell) overrides test mocks and causes
    org-slug mismatches in retained fixtures.

    Cases that need an org slug set it explicitly via monkeypatch.
    """
    import os
    old = os.environ.get("HAPPYRANCH_ORG_SLUG")
    os.environ.pop("HAPPYRANCH_ORG_SLUG", None)
    yield
    if old is not None:
        os.environ["HAPPYRANCH_ORG_SLUG"] = old


@pytest.fixture(autouse=True)
def _integration_stub_registry(request, tmp_path, monkeypatch, _isolate_canonical_store):
    if request.node.get_closest_marker("integration") is None:
        return
    from tests.helpers.integration_stub_guard.guard import manifest, validate_registry
    binding = manifest()
    witness = tmp_path / "stub-witness"
    witness.mkdir(mode=0o700)
    monkeypatch.setenv("HAPPYRANCH_TEST_WITNESS_DIR", str(witness))
    from runtime.orchestrator.executor_binary_registry import save_registry, load_registry
    save_registry({p: row["path"] for p, row in binding["stubs"].items()})
    validate_registry(load_registry(), binding)


def _stub_path(provider):
    from tests.helpers.integration_stub_guard.guard import manifest, validate_stub
    binding = manifest()
    return Path(validate_stub(provider, binding["stubs"][provider]["path"], binding))


@pytest.fixture
def fake_claude():
    return _stub_path("claude")


@pytest.fixture
def fake_codex():
    return _stub_path("codex")


@pytest.fixture
def fake_opencode():
    return _stub_path("opencode")
