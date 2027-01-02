from __future__ import annotations

import json
import locale
import logging
import os
import platform
import re
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, Literal

from runtime.config import Settings
from runtime.models import TokenUsage
from runtime.org_secrets.diagnostics import SessionEnvironment, activate_environment, mask_text, session_diagnostics, usage_projection
from runtime.platform.session_backend import PrelaunchRefused
from runtime.orchestrator._paths import OrgPaths
from runtime.orchestrator.task_failure import CODEX_REASONS
from runtime.orchestrator.task_scratch import apply_task_scratch_environment
from runtime.platform.isolation import (
    PlatformIsolationError,
    detect_platform_isolation,
)

if TYPE_CHECKING:
    from runtime.skills.usage import SkillUseCapture
    from runtime.orchestrator.throttle import OnThrottleEvent
    from runtime.platform.session_backend import LaunchSpec, RunningHandle

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _CodexOrigin:
    """Server-owned selection. Absence of this object is never Default."""
    org: str
    task_id: str
    agent: str
    session_id: str
    requested_model_provider: str | None


@dataclass
class ExecutorResult:
    """Outcome of a subprocess execution. Completion data lives in the DB.

    For non-Codex tasks, ``returncode``/``stdout_tail``/``stderr_tail`` feed the enriched
    ``agent session failed`` note in ``run_step._session_failed_note`` so
    a subprocess that exits without calling back is self-diagnosing from
    the audit trail alone (the TASK-044/045/077 class of failure).
    Timeouts leave ``returncode=None`` because the process was killed
    before an exit code could be observed; in that case the enriched
    note renders ``rc=?`` and the ``error`` string carries the timeout.
    """

    success: bool
    duration_seconds: int
    session_id: str
    returncode: int | None = None
    stdout_tail: str = ""
    stderr_tail: str = ""
    error: str | None = None
    token_usage: TokenUsage | None = None
    # The agent CLI's own session id, parsed from its structured output. Distinct
    # from `session_id` (the HappyRanch sess-<uuid> used for SessionTracker). Used
    # to resume thread sessions via `--resume` (issue #53). None for executors that
    # don't emit one and on parse failure.
    agent_session_id: str | None = None
    # Optional custom-adapter declaration of whether its provider session was
    # created, resumed, or absent. Built-ins and legacy adapter outputs omit it.
    session_status: Literal["fresh", "resumed", "not_found"] | None = None
    # True when the subprocess output matched a known provider rate-limit
    # signature (issue #85). Set centrally in ``_run_command`` so every executor
    # exposes one normalized field; the opaque-failure completion path
    # prefers it over its legacy stdout/stderr string heuristic, and the
    # per-provider throttle uses it to drive 429 backoff.
    rate_limited: bool = False
    # Classified terminal failure reason extracted from structured executor
    # output (e.g. Claude's --output-format json result envelope).  None when
    # no structured terminal result is available — callers fall back to
    # ``error`` (THR-116).  Examples: ``session_limit``,
    # ``transport_error: UNKNOWN_CERTIFICATE_VERIFICATION_ERROR``.
    terminal_error: str | None = None
    # Reporting-only metadata selected from complete producer streams before
    # diagnostic tails are truncated. It never drives classification or retry.
    human_error: str | None = None
    # ``True`` distinguishes a complete stderr inspection that found no human
    # cause from legacy/external results that provide no selection metadata.
    # Reporting consumers must not re-classify a truncated tail in the former.
    human_error_inspected: bool = False
    terminal_error_notice: str | None = None
    # Closed, structured THR-200 outcome seam. Breaker consumers use only
    # these values and ``provider_launched``; error/stdout/stderr remain
    # diagnostic evidence and are never parsed for breaker accounting.
    failure_category: Literal[
        "pre_launch",
        "provider_nonzero",
        "provider_timeout",
        "post_launch_contract",
    ] | None = None
    provider_launched: bool = False
    # Bounded observation input only; never used for outcome or token accounting.
    skill_use_capture: SkillUseCapture | None = field(default=None, repr=False, compare=False)
    # Task accounting only. Set by the owner of the launch, never by the CLI.
    task_executor: str | None = field(default=None, init=False, repr=False, compare=False)
    _codex_origin: _CodexOrigin | None = field(default=None, init=False, repr=False, compare=False)
    # Thread display only. Empty means inspected, with no safe detail to show.
    codex_thread_error: str | None = field(default=None, repr=False, compare=False)
    # Separate from provider prose and classifier inputs.
    codex_task_code: str | None = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        for name in ('stdout_tail', 'stderr_tail', 'error', 'terminal_error', 'human_error',
                     'terminal_error_notice', 'codex_thread_error'):
            value = getattr(self, name)
            if isinstance(value, str):
                setattr(self, name, mask_text(value))


_TAIL_BYTES = 2000

# ── THR-200: pre-spawn prompt-transport guard ────────────────────────────
# Large opaque prompt bodies do not belong in argv: the kernel caps a single
# argv element (Linux MAX_ARG_STRLEN = 128 KiB - 1, measured 131,071 bytes on
# this org's hosts), macOS enforces a combined argv+environment budget, and
# Windows command-line limits are materially smaller. When an argv transport
# is in use (input_text is None), the guard fails deterministically BEFORE
# Popen with a normalized, actionable category instead of letting execve raise
# E2BIG mid-launch. The prompt is NEVER truncated, and the guard is purely a
# transport check: encoded byte size is transport-only — it must never be
# interpreted as a cost or reset policy (see docs/agent-guides/agent-executors-and-permissions.md;
# future cost policy should use turn count or cumulative session tokens).
_PROMPT_TRANSPORT_TOO_LARGE = "prompt_transport_too_large"


# Linux MAX_ARG_STRLEN measured on this org's hosts (128 KiB - 1).
_LINUX_MAX_ARGV_ELEMENT_BYTES = 131_071
# macOS does not export its per-argument ceiling; 256 KiB is below the
# smallest documented per-argument limit, so the guard never rejects an
# element the kernel would accept there.
_DARWIN_MAX_ARGV_ELEMENT_BYTES = 262_144
# Windows command-line limits are char-based and much smaller; the runtime
# refuses Windows before Popen anyway, this is belt-and-braces.
_WINDOWS_MAX_ARGV_ELEMENT_BYTES = 16_000


def _max_argv_element_bytes() -> int:
    """Platform-safe conservative per-argument transport limit (encoded bytes).

    Deliberately conservative: the guard converts a platform-dependent E2BIG
    into a deterministic normalized failure BEFORE spawn, so the limit must
    sit at or below the platform's actual per-argument cap. Known-good smaller
    argv executions are preserved because the limit is never below the
    kernel's documented floor for the running platform.
    """
    system = platform.system()
    if system == "Windows":
        return _WINDOWS_MAX_ARGV_ELEMENT_BYTES
    if system == "Darwin":
        return _DARWIN_MAX_ARGV_ELEMENT_BYTES
    return _LINUX_MAX_ARGV_ELEMENT_BYTES


def _prompt_transport_too_large_error(limit: int) -> str:
    return (
        f"prompt_transport_too_large: the invocation prompt cannot be "
        f"transported as a single argv element on this platform (safe "
        f"per-argument limit {limit} encoded bytes). The prompt was NOT "
        f"truncated. Encoded byte size is transport-only — it is not a cost "
        f"or reset policy. Use a stdin-capable transport (claude/pi/codex/"
        f"custom adapters) or reduce the delivered payload."
    )


def is_prompt_transport_too_large(result) -> bool:
    """True when ``result`` is a pre-spawn prompt-transport failure.

    Normalized marker for consumers (thread_runner, wake/dream runners) so a
    deterministic oversized-argv rejection can be surfaced distinctly from
    other launch failures.
    """
    return _PROMPT_TRANSPORT_TOO_LARGE in str(getattr(result, "error", "") or "")

# Standard tool directories prepended to PATH at daemon startup so executor
# binaries resolve under Finder/launchd (which pass PATH=/usr/bin:/bin).
# Overridable in tests via monkeypatch of the module-level list.
_STANDARD_TOOL_DIRS: list[str] = [
    "/opt/homebrew/bin",
    "/usr/local/bin",
    os.path.expanduser("~/.local/bin"),
]


def _normalize_path() -> None:
    """Prepend standard tool directories to ``os.environ['PATH']`` if absent.

    Called once at daemon startup so executor binaries (claude, codex,
    opencode, pi) are findable even when the daemon was launched by
    Finder/launchd with PATH=/usr/bin:/bin (issue #254).

    When running as a PyInstaller-frozen bundle (bundled Mac app),
    prepends the bundled CLI directory (``os.path.dirname(sys.executable)``)
    at the very front so bare-name ``happyranch`` resolves to the bundled
    binary instead of a stale ``~/.local/bin/happyranch`` (THR-085).
    The ``sys.frozen`` gate is the canonical frozen-detection signal —
    the Swift-side ``PACKAGING_MODE=bundled`` env var is stripped by
    EnvironmentSanitizer before the daemon child launches.

    Source-mode bundles can instead set ``HAPPYRANCH_BUNDLED_BIN`` to their
    launcher directory. It has the same first-entry/deduplication behavior;
    frozen bundles retain their executable-derived directory. Without either
    signal, only the standard tool directory behavior applies.

    Idempotent: dirs already present are not duplicated.
    """
    current = os.environ.get("PATH", "")
    entries = current.split(":") if current else []

    # Build prepends in priority order: bundled CLI dir first (when signalled),
    # then standard tool dirs, then the original PATH entries.
    prepends: list[str] = []

    # When frozen (bundled Mac app), prepend the bundled CLI directory
    # FIRST so bare-name happyranch resolves to the bundled binary.
    # Dev/headless/CI daemons are NOT frozen, so PATH is unchanged.
    if getattr(sys, 'frozen', False):
        bundled_cli_dir = os.path.dirname(sys.executable)
        if bundled_cli_dir:
            # Remove ALL existing copies of the bundled dir from entries —
            # if it's already present later in PATH (e.g. behind ~/.local/bin),
            # a simple "if absent" guard would skip prepending and leave the
            # stale entry ahead of ours (THR-085 msg72). Strip duplicates, then
            # prepend exactly ONE copy at index 0 so bare-name happyranch
            # always resolves to the bundled binary.
            entries = [e for e in entries if e != bundled_cli_dir]
            prepends.append(bundled_cli_dir)
    elif bundled_cli_dir := os.environ.get("HAPPYRANCH_BUNDLED_BIN"):
        entries = [e for e in entries if e != bundled_cli_dir]
        prepends.append(bundled_cli_dir)

    # Standard tool dirs: prepend only those not already present.
    for d in _STANDARD_TOOL_DIRS:
        if d not in entries and d not in prepends:
            prepends.append(d)

    if prepends:
        os.environ["PATH"] = ":".join(prepends + entries)


class ExecutorBinaryBlocked(RuntimeError):
    """Raised when an executor binary cannot be resolved from the machine-local
    registry — missing entry or stale stored path.

    The message is always actionable: it names the executor kind and tells the
    operator exactly how to fix it via ``happyranch executor-binaries register``.
    """


def _resolve_binary(executor_name: str) -> str:
    """Resolve an executor name to an absolute path via the machine-local
    binary-path registry.

    Registration-only resolution (THR-107 seq155 — hard no-PATH cutover):

    1. Consult the machine-local binary-path registry. If the name is registered:
       a. Validate the stored path still exists and is executable.
       b. Valid → use the stored absolute path.
       c. Invalid (stale) → raise ``ExecutorBinaryBlocked`` naming the fix.
    2. If the name is NOT registered → raise ``ExecutorBinaryBlocked``.

    Never discover, resolve, or auto-pin a PATH executable. An absolute
    filesystem path is never accepted — only executor/profile names
    that map to explicit ``executors.json`` entries.
    """
    from runtime.orchestrator.executor_binary_registry import (
        get_binary,
        is_binary_valid,
    )

    stored = get_binary(executor_name)
    if stored is not None:
        if is_binary_valid(stored):
            return stored
        # Stored path is stale — actionable block, NO silent PATH fallback.
        raise ExecutorBinaryBlocked(
            f"Executor binary '{executor_name}' is registered at {stored!r} "
            f"but the path does not exist or is not executable. "
            f"Re-register it: happyranch executor-binaries register {executor_name} --path <absolute-path>"
        )

    # Not registered — fail closed before subprocess creation.
    # Never discover, resolve, or auto-pin a PATH executable.
    raise ExecutorBinaryBlocked(
        f"Executor '{executor_name}' is not registered. "
        f"Register it: happyranch executor-binaries register {executor_name} --path <absolute-path>"
    )


# Environment variables inherited by the daemon that can steer package
# installation into the canonical shared venv when a child subprocess
# (agent executor, custom adapter, job script) runs an editable install
# or `uv sync`. Stripped from the child environment so the shared venv
# is never accidentally mutated from a disposable worktree.
# See docs/agent-guides/agent-executors-and-permissions.md § "Spawn-Environment Invariant".
_ENV_VARS_TO_STRIP: frozenset[str] = frozenset({
    "VIRTUAL_ENV",             # standard venv activation; directs pip/uv
    "UV_PROJECT_ENVIRONMENT",   # uv project environment target override
    "UV_PYTHON",                # uv --python: interpreter into which packages install
    "UV_SYSTEM_PYTHON",         # uv --system: install into system Python environment
})


def _sanitize_child_env(env: dict[str, str]) -> dict[str, str]:
    """Remove inherited venv/uv target vars from *env* in-place.

    Returns *env* for chaining convenience.  Callers pass a fresh dict
    copy (e.g. ``dict(os.environ)``) so the daemon's own environment is
    never mutated.
    """
    for key in _ENV_VARS_TO_STRIP:
        env.pop(key, None)
    return env


class WorkspaceStorageError(RuntimeError):
    """Workspace-owned executor storage could not be prepared."""


_WORKSPACE_CACHE_ENV_DIRS: dict[str, str] = {
    "XDG_CACHE_HOME": "xdg",
    "UV_CACHE_DIR": "uv",
    "PIP_CACHE_DIR": "pip",
    "npm_config_cache": "npm",
    "NODE_COMPILE_CACHE": "node-compile",
    "GOCACHE": "go-build",
}


def _prepare_workspace_cache_dirs(workspace: Path) -> dict[str, str]:
    """Create cache directories without following workspace-child symlinks.

    Directory-fd-relative creation plus ``O_NOFOLLOW`` keeps validation and
    creation anchored to the opened canonical workspace during this call.  A
    final inode walk detects a component replaced while the tree was being
    prepared.  Same-UID mutation after this function returns remains outside
    this operational boundary; executor workspaces are not an OS isolation
    boundary.
    """
    try:
        workspace_root = workspace.resolve(strict=True)
    except OSError as exc:
        raise WorkspaceStorageError(
            "cannot prepare workspace-owned cache storage: workspace is unavailable"
        ) from exc
    if not workspace_root.is_dir():
        raise WorkspaceStorageError(
            "cannot prepare workspace-owned cache storage: workspace is not a directory"
        )

    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    if hasattr(os, "O_CLOEXEC"):
        directory_flags |= os.O_CLOEXEC
    opened_fds: list[int] = []
    expected: dict[tuple[str, ...], tuple[int, int]] = {}

    def open_component(parent_fd: int, name: str, parts: tuple[str, ...]) -> int:
        try:
            os.mkdir(name, mode=0o700, dir_fd=parent_fd)
        except FileExistsError:
            pass
        except OSError as exc:
            raise WorkspaceStorageError(
                f"unsafe workspace-owned cache path component: {'/'.join(parts)}"
            ) from exc
        try:
            child_fd = os.open(name, directory_flags, dir_fd=parent_fd)
        except OSError as exc:
            raise WorkspaceStorageError(
                f"unsafe workspace-owned cache path component: {'/'.join(parts)}"
            ) from exc
        opened_fds.append(child_fd)
        stat_result = os.fstat(child_fd)
        expected[parts] = (stat_result.st_dev, stat_result.st_ino)
        return child_fd

    from runtime.orchestrator.thread_move import thread_preparation_effects
    try:
        root_fd = os.open(workspace_root, directory_flags)
    except OSError as exc:
        raise WorkspaceStorageError(
            "cannot prepare workspace-owned cache storage: workspace is unavailable"
        ) from exc
    opened_fds.append(root_fd)
    # Only this native effect interval belongs to cleanup disposition. The
    # leading workspace/root validation above has made no filesystem changes.
    with thread_preparation_effects():
        try:
            happyranch_fd = open_component(root_fd, ".happyranch", (".happyranch",))
            cache_fd = open_component(
                happyranch_fd, "cache", (".happyranch", "cache")
            )
            for dirname in _WORKSPACE_CACHE_ENV_DIRS.values():
                open_component(
                    cache_fd, dirname, (".happyranch", "cache", dirname)
                )

            # Re-open every path from the canonical root.  If a same-UID process
            # swapped any component during preparation, its inode no longer
            # matches the fd used for creation and the launch fails closed.
            for parts, expected_identity in expected.items():
                verification_fds: list[int] = []
                parent_fd = root_fd
                try:
                    for part in parts:
                        parent_fd = os.open(part, directory_flags, dir_fd=parent_fd)
                        verification_fds.append(parent_fd)
                    observed = os.fstat(parent_fd)
                    if (observed.st_dev, observed.st_ino) != expected_identity:
                        raise OSError("component identity changed")
                except OSError as exc:
                    raise WorkspaceStorageError(
                        f"unsafe workspace-owned cache path component: {'/'.join(parts)}"
                    ) from exc
                finally:
                    for fd in reversed(verification_fds):
                        os.close(fd)
        finally:
            for fd in reversed(opened_fds):
                os.close(fd)

    cache_root = workspace_root / ".happyranch" / "cache"
    return {
        variable: str(cache_root / dirname)
        for variable, dirname in _WORKSPACE_CACHE_ENV_DIRS.items()
    }


def _callee_env(
    *,
    org_slug: str | None = None,
    workspace: Path | None = None,
    session_id: str | None = None,
    secret_values: dict[str, str] | None = None,
    claude_platform: str | None = None,
) -> dict[str, str]:
    """Return a copy of ``os.environ`` suitable for passing as ``env=``
    to ``subprocess.Popen`` so the child inherits the daemon's normalized
    PATH instead of the stripped Finder/launchd PATH.

    Strips inherited environment variables that can steer package
    installation into the canonical shared venv (VIRTUAL_ENV,
    UV_PROJECT_ENVIRONMENT, UV_PYTHON, UV_SYSTEM_PYTHON).  PATH and
    required HAPPYRANCH_* runtime variables are preserved.

    When *workspace* is provided, known high-volume language/package caches
    are rooted below ``<workspace>/.happyranch/cache``.  During a runtime-owned
    task launch, the active task-scratch contract injects its canonical
    ``TMPDIR``/``TMP``/``TEMP`` and sidecars here; daemon callback payloads are
    outside this child environment. Cache preparation fails closed rather than
    silently falling back to shared temporary storage.

    When *org_slug* is provided, ``HAPPYRANCH_ORG_SLUG`` is set so executor
    subprocesses can resolve org context without literal ``{ORG_SLUG}``
    substitution in canonical skill bodies.

    ``HAPPYRANCH_RUNTIME_SESSION_ID`` is a per-invocation hint for the
    canonical CLI's read-only memory get/search telemetry.  It is always
    replaced with the actual runtime invocation session (never a provider
    resume id), or with an explicit empty value for no-context launches.  The
    latter is intentional: platform launchers overlay this mapping onto their
    ambient environment, so omitting the key would permit a poisoned ambient
    value to reappear in the final child environment.
    """
    from runtime.org_secrets.session import session_values, check_environment_budget
    env = dict(os.environ)
    from runtime.org_secrets.names import validate_name
    values = session_values(org_slug, workspace) if secret_values is None else secret_values
    for name in values:
        validate_name(name)
    env.update(values)
    env = apply_task_scratch_environment(_sanitize_child_env(env))
    # All built-in and custom executors share this launch environment. Avoid
    # writing generated bytecode into release-owned canonical skill packages.
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["HAPPYRANCH_RUNTIME_SESSION_ID"] = ""
    if workspace is not None:
        env.update(_prepare_workspace_cache_dirs(workspace))
        # OpenCode 2.0.12 prefers PWD over process.cwd(). Match the cwd
        # used by direct and supervised launches rather than the daemon's.
        env["PWD"] = str(workspace.resolve())
    if org_slug is not None:
        env["HAPPYRANCH_ORG_SLUG"] = org_slug
    if session_id is not None:
        env["HAPPYRANCH_RUNTIME_SESSION_ID"] = session_id
    if claude_platform is not None:
        from runtime.adapters.model_provider import claude_environment
        claude_environment(env, claude_platform)
    check_environment_budget(env)
    result = SessionEnvironment(env, values.values(), org_root=workspace.parent.parent
                                if workspace is not None and org_slug is not None else None)
    activate_environment(result)
    return result


def _claude_canonical_model(obj: dict) -> str | None:
    """Resolve the session's model id from a Claude result envelope.

    Claude Code's `--output-format json` result no longer carries a top-level
    ``model`` string (confirmed against Claude Code 2.1.x live output); the
    model id(s) live under ``modelUsage``, keyed by id. When a session spans
    multiple models, pick the one with the most output_tokens — the
    "canonical model this session ran on", mirroring the opencode last-model
    doctrine. Falls back to a legacy top-level ``model`` for older envelopes.
    """
    model_usage = obj.get("modelUsage")
    if isinstance(model_usage, dict) and model_usage:
        def _out(entry: object) -> int:
            return entry.get("outputTokens") or 0 if isinstance(entry, dict) else 0

        best_key = max(model_usage, key=lambda k: _out(model_usage[k]))
        if isinstance(best_key, str) and best_key:
            return best_key
    legacy = obj.get("model")
    return legacy if isinstance(legacy, str) and legacy else None


@dataclass(frozen=True)
class ParserUsageSemantics:
    """Declared interpretation of one built-in parser's stored usage fields."""

    reasoning: Literal["in_output", "separate", "absent"]


# Usage consumers derive provider-independent output from this declaration.
# Custom/generic executors are intentionally absent: their reasoning contract
# is unknown unless and until their parser semantics are declared here.
PARSER_USAGE_SEMANTICS: Final[Mapping[str, ParserUsageSemantics]] = MappingProxyType({
    "claude": ParserUsageSemantics(reasoning="in_output"),
    "codex": ParserUsageSemantics(reasoning="in_output"),
    "opencode": ParserUsageSemantics(reasoning="separate"),
    "pi": ParserUsageSemantics(reasoning="in_output"),
})


def _parse_claude_usage(stdout: str) -> TokenUsage | None:
    """Parse Claude Code's `--output-format json` stdout into TokenUsage.

    Best-effort: returns TokenUsage(usage_raw_json=...) on parse failure
    (token fields NULL) so the row still gets written for forensics.
    Returns None only when stdout is empty (no parse attempted).
    """
    if not stdout or not stdout.strip():
        return None
    try:
        obj = json.loads(stdout.strip())
    except json.JSONDecodeError:
        logger.warning("claude usage parser: stdout is not valid JSON")
        return TokenUsage(usage_raw_json=usage_projection(stdout)[:_TAIL_BYTES])
    usage = obj.get("usage") if isinstance(obj, dict) else None
    if not isinstance(usage, dict):
        return TokenUsage(
            model=_claude_canonical_model(obj) if isinstance(obj, dict) else None,
            usage_raw_json=usage_projection(stdout)[:_TAIL_BYTES],
        )
    return TokenUsage(
        input_tokens=usage.get("input_tokens"),
        output_tokens=usage.get("output_tokens"),
        cache_read_tokens=usage.get("cache_read_input_tokens"),
        cache_creation_tokens=usage.get("cache_creation_input_tokens"),
        reasoning_tokens=None,
        model=_claude_canonical_model(obj),
        usage_raw_json=json.dumps(usage),
    )


def _parse_claude_session_id(stdout: str) -> str | None:
    """Extract `.session_id` from Claude Code's `--output-format json` stdout.

    Best-effort: returns None on empty/invalid/missing-field output. The session
    id is an optimization (resume), never a correctness dependency.
    """
    if not stdout or not stdout.strip():
        return None
    try:
        obj = json.loads(stdout.strip())
    except json.JSONDecodeError:
        return None
    if not isinstance(obj, dict):
        return None
    sid = obj.get("session_id")
    return sid if isinstance(sid, str) and sid else None


def _parse_codex_session_id(stdout: str) -> str | None:
    """Extract ``thread.started.thread_id`` from Codex's `--json` NDJSON stream.

    Verified live on codex-cli 0.148.0: a fresh ``codex exec --json -`` and a
    ``codex exec resume <id> --json -`` both emit exactly one
    ``{"type":"thread.started","thread_id":"<uuid>",...}`` event first; the
    resumed run re-emits the SAME thread_id. Best-effort: returns None on
    empty/malformed/no-match output so a parse failure degrades to a fresh
    invocation, never a wrong answer.
    """
    if not stdout:
        return None
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict) or obj.get("type") != "thread.started":
            continue
        tid = obj.get("thread_id")
        return tid if isinstance(tid, str) and tid else None
    return None


def _codex_task_code(stdout: str) -> str | None:
    """Inspect the last turn outcome, never search prose or revive an older code."""
    def unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("duplicate field")
        return obj

    def invalid(_: str) -> None:
        raise ValueError("invalid constant")

    def decode(line: str) -> object:
        return json.loads(line, object_pairs_hook=unique, parse_constant=invalid)

    try:
        for index, line in enumerate(reversed(stdout.split("\n"))):
            if index:  # Only a record followed by LF can end in CRLF.
                line = line.removesuffix("\r")
            if "\r" in line:
                return None
            if not line.strip(" \t"):
                continue
            event = decode(line)
            if not isinstance(event, dict) or event.get("type") not in ("turn.failed", "turn.completed"):
                continue
            if event["type"] != "turn.failed":
                return None
            error = event.get("error")
            if not isinstance(error, dict):
                return None
            if "code" not in error:
                message = error.get("message")
                if not isinstance(message, str):
                    return None
                nested = decode(message)
                error = nested.get("error") if isinstance(nested, dict) else None
            code = error.get("code") if isinstance(error, dict) else None
            return code if isinstance(code, str) and code in CODEX_REASONS else None
    except (ValueError, RecursionError):
        return None
    return None


def _codex_thread_error(stdout: str, stderr: str) -> str:
    """Prefer the last complete turn.failed message. Never display arbitrary stdout."""
    def unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
        fields = dict(pairs)
        if len(fields) != len(pairs):
            raise ValueError("duplicate JSON field")
        return fields

    def invalid_constant(_: str) -> None:
        raise ValueError("invalid JSON constant")

    def single_line(text: str) -> str:
        return re.sub(r"[\s\x00-\x1f\x7f-\x9f]+", " ", text).strip()

    # Only LF delimits JSONL. A final CR belongs to CRLF, never a new record.
    for line in reversed(stdout.split("\n")):
        if not line.lstrip(" \t").startswith("{") or "\r" in line.removesuffix("\r"):
            continue
        try:
            event = json.loads(line, object_pairs_hook=unique_fields, parse_constant=invalid_constant)
        except (ValueError, RecursionError):
            continue
        if not isinstance(event, dict) or event.get("type") != "turn.failed":
            continue
        error = event.get("error")
        message = error.get("message") if isinstance(error, dict) else None
        if not isinstance(message, str) or re.search(r"[\ud800-\udfff]", message):
            continue
        # Mask the decoded value before folding controls or limiting display.
        detail = single_line(mask_text(message))
        if detail:
            return detail

    def stderr_prose(text: str) -> Iterator[str]:
        literals = ("true", "false", "null", "NaN", "Infinity")
        literal = rf"(?:{'|'.join(literals)})"
        element = re.compile(literal + r'\s*(?:[,}\]]|$)')
        number = r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?"
        prose = re.compile(rf"(?:(?:{number}|{literal})\s+)?([^\W\d_]+)")
        marker = re.compile(r'["\[]|\{(?=\s*(?:["}]|$))')
        quoted = re.compile(r'"[^"\\]*(?:\\.[^"\\]*)*"(?P<colon>\s*:\s*)?')
        annotation = re.compile(r'(\[+)([^\[\]{}",]+)(\]+)')

        def explanation(line: str, start: int) -> bool:
            # A number can introduce an explanation. A scalar or a clipped
            # literal alone is not evidence of prose.
            word = prose.match(line, start)
            return word is not None and not any(value.startswith(word[1]) for value in literals)

        def has_payload(line: str) -> bool:
            # Consume each quoted span or annotation once. A safe target
            # doesn't rule out a separate field later on the same line.
            pos = 0
            while token := marker.search(line, pos):
                pos = token.start()
                if token[0] == '"':
                    target = quoted.match(line, pos)
                    if not target:
                        return True
                    pos = target.end()
                    if not target["colon"] or explanation(line, pos):
                        continue
                # Only a closed, word-bearing note can explain a bracket,
                # including immediately after a quoted target and colon.
                note = annotation.match(line, pos)
                if not note or len(note[1]) != len(note[3]) or not explanation(note[2].strip(), 0):
                    return True
                pos = note.end()
            return False

        for physical in re.finditer(r"[^\n]+", text):
            line = single_line(physical.group())
            # JSON continuation lines can start with a word only for literals.
            if not line or not line[0].isalpha() or element.match(line):
                continue
            if _meaningful_stderr(line) and '"turn.failed"' not in line and not has_payload(line):
                yield line

    fallback = warning = ""
    for line in stderr_prose(mask_text(stderr)):
        if re.match(r"(error|fatal)\s*:", line, re.IGNORECASE):
            return line
        if re.match(r"warn(ing)?\b", line, re.IGNORECASE):
            warning = warning or line
        else:
            fallback = fallback or line
    return fallback or warning


def _parse_claude_session_limit_notice(stdout: str, stderr: str) -> str | None:
    """Return the validated session-limit notice, never arbitrary stdout."""
    if _parse_claude_terminal_error(stdout, stderr) != "session_limit":
        return None
    try:
        obj = json.loads(stdout.strip())
    except json.JSONDecodeError:
        return None
    result = obj.get("result") if isinstance(obj, dict) else None
    if not isinstance(result, str):
        return None
    normalized = result.casefold()
    return result if "session limit" in normalized and "reset" in normalized else None


def _parse_pi_session_id(stdout: str) -> str | None:
    """Extract the session header ``id`` from Pi's `--mode json` event stream.

    Verified live on pi 0.84.2: the FIRST JSON line is always
    ``{"type":"session","version":3,"id":"<uuid>",...}`` on both a fresh
    ``pi -p --mode json`` and a ``pi -p --session <id> --mode json`` continue
    (same id re-emitted). Best-effort: returns None on empty/malformed/
    no-match output.
    """
    if not stdout:
        return None
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict) or obj.get("type") != "session":
            continue
        sid = obj.get("id")
        return sid if isinstance(sid, str) and sid else None
    return None


_PI_NOTICE_MAX_CHARS = 300


def _parse_pi_terminal_error_notice(stdout: str, stderr: str) -> str | None:
    """Return Pi's final provider error, when the run ended on one.

    Pi exits 0 even when every model request failed (for example an HTTP 402
    insufficient-balance response). The error is only visible in the JSON
    event stream as the final assistant message with ``stopReason: "error"``
    and an ``errorMessage``. Without this, the failure note shows an arbitrary
    slice of stdout (often the echoed prompt) instead of the real cause.

    Only the LAST assistant message counts: a transient error followed by a
    successful retry is not a terminal failure. Reporting-only; this never
    drives classification, retries or breaker accounting.
    """
    if not stdout:
        return None
    last_assistant: dict | None = None
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        candidates: list[object] = []
        if event.get("type") in ("message_end", "turn_end"):
            candidates.append(event.get("message"))
        elif event.get("type") == "agent_end" and isinstance(event.get("messages"), list):
            candidates.extend(event["messages"])
        for message in candidates:
            if isinstance(message, dict) and message.get("role") == "assistant":
                last_assistant = message
    if last_assistant is None or last_assistant.get("stopReason") != "error":
        return None
    error_message = last_assistant.get("errorMessage")
    if not isinstance(error_message, str) or not error_message.strip():
        return None
    source = "/".join(
        part for part in (last_assistant.get("provider"), last_assistant.get("model"))
        if isinstance(part, str) and part
    )
    label = f"provider error ({source})" if source else "provider error"
    text = " ".join(error_message.split())
    return f"{label}: {text}"[:_PI_NOTICE_MAX_CHARS]


def _parse_opencode_session_id(stdout: str) -> str | None:
    """Extract the top-level ``sessionID`` from opencode 1.18.25 / 2.0.12
    `--format json` NDJSON events.

    Verified live on opencode 1.18.25: EVERY JSON event (``step_start``,
    ``text``, ``step_finish``) carries the top-level ``"sessionID"`` field
    (``ses_``-prefixed). On v2, fresh and resumed ``run --standalone
    --format json`` (``-s <id>`` for resume, cwd/PWD set to workspace) emit the
    SAME sessionID (stable across continuation, like codex/pi). Best-effort:
    returns None on empty/malformed/no-match output so a parse failure
    degrades to a fresh invocation, never a wrong answer.
    """
    if not stdout:
        return None
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        sid = obj.get("sessionID")
        if isinstance(sid, str) and sid:
            return sid
    return None


def _parse_claude_terminal_error(stdout: str, stderr: str) -> str | None:
    """Parse Claude Code ``--output-format json`` stdout for a structured
    terminal error reason on non-zero exit.

    THR-116: When Claude exits non-zero, its stdout may carry a structured
    JSON result envelope with a deterministic terminal error (e.g.
    session-limit or UNKNOWN_CERTIFICATE_VERIFICATION_ERROR), while stderr
    contains an unrelated workspace-trust warning.  This function extracts
    the structured reason so dream-runner failures carry a classified reason
    instead of incidental stderr noise.

    Two proven terminal failure shapes are validated: the documented
    ``{"type": "result", "subtype": "error_during_execution",
    "is_error": true, ...}`` envelope and the observed Claude API session
    limit envelope, whose ``subtype`` is ``success`` but which has exact
    typed API-error discriminators and the specific session-limit notice.
    Every other shape — other ``subtype: success`` envelopes, non-``result``
    event types, ``error_max_turns``,
    ``error_lookalike``, ``error_unknown``, ``error/errors`` outside a
    terminal result envelope, arbitrary ``error_*`` subtypes, missing
    ``is_error: true``, malformed/non-dict JSON, and no-structured-output —
    returns None so the compatible stderr-first error fallback wins.  No
    generic ``claude_<suffix>`` or provider-taxonomy reasons are fabricated.

    Returns a classified reason string like ``session_limit`` or
    ``transport_error: UNKNOWN_CERTIFICATE_VERIFICATION_ERROR``, or None
    when no usable structured terminal result is available.
    """
    if not stdout or not stdout.strip():
        return None
    try:
        obj = json.loads(stdout.strip())
    except json.JSONDecodeError:
        return None
    if not isinstance(obj, dict):
        return None

    # Only parse type:result events — ignore progress, system, and other
    # non-terminal event types.
    if obj.get("type") != "result":
        return None

    # Preserve the narrow original failure subtype. The only exception is the
    # observed Claude result envelope below: it reports subtype=success while
    # explicitly declaring an API error and the account session cap.
    subtype = obj.get("subtype")
    if not isinstance(subtype, str) or obj.get("is_error") is not True:
        return None

    result = obj.get("result")
    if subtype == "success":
        # This is intentionally not a generic 429/success parser. TASK-6941
        # captured this complete shape on the normal JSON-result path.
        if (
            obj.get("terminal_reason") == "api_error"
            and type(obj.get("api_error_status")) is int
            and obj["api_error_status"] == 429
            and isinstance(result, str)
            and "you've hit your session limit" in result.lower()
            and "resets" in result.lower()
        ):
            return "session_limit"
        return None
    if subtype != "error_during_execution":
        return None

    # ── Inspect result / errors for known terminal classifications ──
    if isinstance(result, str) and result:
        result_lower = result.lower()
        if "certificate" in result_lower:
            return "transport_error: UNKNOWN_CERTIFICATE_VERIFICATION_ERROR"
        if "session" in result_lower and ("limit" in result_lower or "max" in result_lower):
            return "session_limit"

    errors = obj.get("errors")
    if isinstance(errors, list):
        for err in errors:
            msg = err.get("message") if isinstance(err, dict) else str(err)
            if isinstance(msg, str):
                msg_lower = msg.lower()
                if "certificate" in msg_lower:
                    return "transport_error: UNKNOWN_CERTIFICATE_VERIFICATION_ERROR"
                if "session" in msg_lower and "limit" in msg_lower:
                    return "session_limit"

    # Unrecognized / ambiguous error content → no classified reason;
    # the existing stderr-first error fallback wins.
    return None


def _parse_codex_usage(stdout: str) -> TokenUsage | None:
    """Parse Codex `exec --json` NDJSON event stream into TokenUsage.

    Picks the last ``turn.completed``. The historical 0.153.4 two-turn
    example cannot establish turn scope for later resumes. The thread
    writer withholds counts for unsupported resumed conversational replies.
    Returns None on empty stdout, TokenUsage with NULL token fields if no
    terminal usage event is found (forensic preservation), and populated
    TokenUsage on success.

    Note: Codex `exec --json` v0.137.0 emits no model field on any event, so
    ``model`` stays NULL (read defensively in case a later version adds it).
    Verify the terminal event name/keys against the running Codex CLI version
    during integration testing — if the schema changes, only this function
    needs updating.

    **Codex ``input_tokens`` includes ``cached_input_tokens`` (issue #216
    CONFIRMED).** Live instrumentation (code_reviewer turn: input 4,412,984
    with cached 4,307,072) proves Codex follows the OpenAI convention where
    ``input_tokens`` is the inclusive total. This function normalizes on
    ingest: ``input_tokens`` = max(input - cached, 0), so the stored value is
    net-fresh input (consistent with Claude's semantics). ``cache_read_tokens``
    is preserved as-is. Normalization is forward-only; historical rows are NOT
    retro-corrected.
    """
    if not stdout or not stdout.strip():
        return None
    last_complete: dict | None = None
    for line in stdout.splitlines():
        line = line.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict) and event.get("type") == "turn.completed":
            last_complete = event
    if last_complete is None:
        return TokenUsage(usage_raw_json=usage_projection(stdout)[:_TAIL_BYTES])
    usage = last_complete.get("usage")
    if not isinstance(usage, dict):
        usage = {}
    raw_input = usage.get("input_tokens")
    cached = usage.get("cached_input_tokens")
    cache_write = usage.get("cache_write_input_tokens")
    # Fix B (issue #216): Codex input_tokens is inclusive of cached_input_tokens.
    # Normalize to net-fresh so churn = input + normalized output is comparable
    # across executors; output normalization counts reasoning once, excluding cache.
    if isinstance(raw_input, int) and isinstance(cached, int):
        net_input: int | None = max(raw_input - cached, 0)
    else:
        net_input = raw_input
    return TokenUsage(
        input_tokens=net_input,
        output_tokens=usage.get("output_tokens"),
        cache_read_tokens=usage.get("cached_input_tokens"),
        cache_creation_tokens=cache_write if type(cache_write) is int else None,
        reasoning_tokens=usage.get("reasoning_output_tokens"),
        model=last_complete.get("model"),
        usage_raw_json=json.dumps(last_complete),
    )


def _parse_opencode_usage(stdout: str) -> TokenUsage | None:
    """Parse opencode `--format json` stdout into TokenUsage.

    Supports two output shapes:
    - **Old format** (opencode < 1.14): A single JSON object with
      ``messages[].usage`` per assistant turn. Sums assistant-role message
      usage; model from the last assistant message.
    - **New JSONL format** (opencode >= 1.14.31): NDJSON stream of events.
      Walks lines, picks the last ``step_finish`` event whose ``part`` carries
      ``tokens`` (``step_finish.part.tokens``). Falls back to the last
      assistant message event with ``usage`` if no step_finish tokens found.
    """
    if not stdout or not stdout.strip():
        return None
    stripped = stdout.strip()

    # --- Path A: Old single-JSON-object format ---
    # Try parsing as a single JSON object first (old format). If the stdout
    # starts with '{' but isn't a single JSON object (e.g., JSONL), fall
    # through to Path B instead of returning a raw-only TokenUsage.
    try:
        obj = json.loads(stripped)
    except json.JSONDecodeError:
        pass  # not a single JSON object; try JSONL below
    else:
        if isinstance(obj, dict):
            messages = obj.get("messages") or []
            assistant_msgs = [
                m for m in messages
                if isinstance(m, dict) and m.get("role") == "assistant"
                and isinstance(m.get("usage"), dict)
            ]
            if assistant_msgs:
                def _sum(field: str) -> int | None:
                    vals = [m["usage"].get(field) for m in assistant_msgs]
                    nums = [v for v in vals if isinstance(v, int) and not isinstance(v, bool)]
                    return sum(nums) if nums else None
                last_model = next(
                    (m.get("model") for m in reversed(assistant_msgs) if m.get("model")),
                    None,
                )
                return TokenUsage(
                    input_tokens=_sum("input_tokens"),
                    output_tokens=_sum("output_tokens"),
                    cache_read_tokens=_sum("cache_read_tokens"),
                    cache_creation_tokens=_sum("cache_write_tokens"),
                    reasoning_tokens=_sum("reasoning_tokens"),
                    model=last_model,
                    usage_raw_json=json.dumps([m["usage"] for m in assistant_msgs]),
                )
        # Single JSON but not the expected shape; fall through to JSONL.

    # --- Path B: New JSONL format (opencode >= 1.14.31) ---
    # Walk lines, collect step_finish tokens and assistant usage events.
    step_finish_tokens: dict | None = None
    assistant_usages: list[dict] = []
    last_model: str | None = None
    for line in stdout.splitlines():
        line = line.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        # Track model from any event that carries it.
        if isinstance(event.get("model"), str):
            last_model = event["model"]
        etype = event.get("type")
        if etype == "step_finish":
            part = event.get("part")
            if isinstance(part, dict) and "tokens" in part:
                step_finish_tokens = part["tokens"]
        elif etype == "assistant" and isinstance(event.get("usage"), dict):
            assistant_usages.append(event["usage"])

    if isinstance(step_finish_tokens, dict):
        tokens = step_finish_tokens
        # 2.0.12 (also observed in 1.14.31) uses short names and nested cache.
        # Retain the older mapped names when that is the emitted shape.
        cache = tokens.get("cache")
        cache = cache if isinstance(cache, dict) else {}
        return TokenUsage(
            input_tokens=tokens.get("input", tokens.get("input_tokens")),
            output_tokens=tokens.get("output", tokens.get("output_tokens")),
            cache_read_tokens=cache.get("read", tokens.get("cache_read_tokens")),
            cache_creation_tokens=cache.get("write", tokens.get("cache_write_tokens")),
            reasoning_tokens=tokens.get("reasoning", tokens.get("reasoning_tokens")),
            model=last_model,
            usage_raw_json=json.dumps(tokens),
        )
    if assistant_usages:
        # Fallback: sum assistant usage events from JSONL format.
        def _sum_field(field: str) -> int | None:
            vals = [u.get(field) for u in assistant_usages]
            nums = [v for v in vals if isinstance(v, int) and not isinstance(v, bool)]
            return sum(nums) if nums else None
        return TokenUsage(
            input_tokens=_sum_field("input_tokens"),
            output_tokens=_sum_field("output_tokens"),
            cache_read_tokens=_sum_field("cache_read_tokens"),
            cache_creation_tokens=_sum_field("cache_write_tokens"),
            reasoning_tokens=_sum_field("reasoning_tokens"),
            model=last_model,
            usage_raw_json=usage_projection(stdout)[:_TAIL_BYTES],
        )
    return TokenUsage(usage_raw_json=usage_projection(stdout)[:_TAIL_BYTES])


def _parse_pi_usage(stdout: str) -> TokenUsage | None:
    """Parse Pi `--mode json` stdout into TokenUsage.

    Pi 0.80.2+ emits JSONL events. The terminal events ``message_end`` and
    ``turn_end`` carry final usage at ``message.usage`` with keys:
    ``input``, ``output``, ``cacheRead``, ``cacheWrite``, ``totalTokens``.

    The LAST terminal event's usage wins when both are present.

    Falls back to raw-only preservation when the stdout cannot be parsed
    (original behavior), so successful Pi sessions still leave an auditable
    usage row for forensics.
    """
    if not stdout or not stdout.strip():
        return None
    # Walk JSONL lines for terminal events with usage in message.usage.
    last_usage: dict | None = None
    last_model: str | None = None
    for line in stdout.splitlines():
        line = line.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("type") in ("message_end", "turn_end"):
            message = event.get("message")
            if isinstance(message, dict) and isinstance(message.get("usage"), dict):
                last_usage = event["message"]["usage"]
                last_model = event.get("model")
    if last_usage is not None:
        return TokenUsage(
            input_tokens=last_usage.get("input"),
            output_tokens=last_usage.get("output"),
            cache_read_tokens=last_usage.get("cacheRead"),
            cache_creation_tokens=last_usage.get("cacheWrite"),
            reasoning_tokens=last_usage.get("reasoning"),
            model=last_model,
            usage_raw_json=json.dumps(last_usage),
        )
    # Preserve final diagnostics when no terminal usage event is parseable.
    return TokenUsage(usage_raw_json=usage_projection(stdout)[-_TAIL_BYTES:])

def is_rate_limit_signature(text: str) -> bool:
    """True when ``text`` matches a known provider rate-limit signature.

    The legacy string fallback for rate-limit detection (issue #85). Used by
    ``_run_command`` to set ``ExecutorResult.rate_limited`` across all executors
    and by the opaque-failure completion path as the back-compat string
    fallback — keeping both layers in lock-step. Intentionally matches the
    exact patterns the classifier has always used (Claude's
    "hit your limit · resets at HH:MM" and the generic "rate limit") so the
    normalized field and the legacy heuristic agree for unstructured output.
    OpenCode v2 structured errors take precedence at the result boundary.
    """
    haystack = (text or "").lower()
    return ("hit your limit" in haystack and "reset" in haystack) or "rate limit" in haystack


def _is_opencode_rate_limit(stdout: str, stderr: str) -> bool:
    """Prefer the last v2 error event to legacy message matching.

    Quota/auth/no-route are not transient throttles, even with a misleading
    message or HTTP status. Other v2 errors carry the type and optional status
    independently of the provider's wording (which may be Too Many Requests).
    """
    for line in reversed(stdout.splitlines()):
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict) or event.get("type") != "error":
            continue
        error = event.get("error")
        if not isinstance(error, dict):
            continue
        kind = error.get("type")
        if kind in ("provider.quota", "provider.auth", "provider.no-route"):
            return False
        message = error.get("message")
        return (
            kind == "provider.rate-limit"
            or error.get("status") == 429
            or (isinstance(message, str) and is_rate_limit_signature(message))
        )
    return is_rate_limit_signature(stdout + "\n" + stderr)


_BENIGN_LAUNCHER_STDERR_LINES = (
    re.compile(
        r"^Running as unit: happyranch-session-[A-Za-z0-9_.-]+\.scope; "
        r"invocation ID: [0-9a-f]+$"
    ),
    re.compile(
        r"^Ignoring [1-9][0-9]* permissions\.allow entr(?:y|ies) from "
        r"\.claude/settings\.json: this workspace has not been trusted(?:[.;].*)?$"
    ),
    re.compile(r"^To trust this workspace, (?:accept|complete) the trust dialog\.?$"),
    re.compile(r"^Set hasTrustDialogAccepted to true to trust this workspace\.?$"),
)

def _meaningful_stderr(text: str) -> str:
    """Remove only complete, known-benign launcher/Claude warning lines."""
    return "\n".join(
        line for line in (text or "").splitlines()
        if line.strip()
        and not any(pattern.fullmatch(line.strip()) for pattern in _BENIGN_LAUNCHER_STDERR_LINES)
    ).strip()


def _selected_human_error(text: str) -> str:
    """Select the first meaningful complete stderr line before tailing."""
    meaningful = _meaningful_stderr(text)
    return next((line.strip() for line in meaningful.splitlines() if line.strip()), "")


def _record_communicate_deadline(
    callback: Callable[[dict], None] | None, session_id: str, pid: int, timeout_seconds: float,
) -> None:
    """Observe the actual attempt before communicate starts its timeout clock.

    The timestamp precedes persistence and communicate, so persistence latency
    only shortens the advertised budget. This is evidence, never launch policy.
    """
    if callback is None:
        return
    started_at = datetime.now(timezone.utc)
    payload = {
        "session_id": session_id, "attempt_id": uuid.uuid4().hex,
        "executor_pid": pid, "timeout_seconds": timeout_seconds,
        "observed_at": started_at.isoformat(),
        "deadline_at": (started_at + timedelta(seconds=timeout_seconds)).isoformat(),
    }
    try:
        callback(payload)
    except Exception:
        # Reader refuses absent/current-attempt-mismatched evidence. Do not
        # change provider execution or recovery policy for an observation error.
        logger.exception("session deadline evidence could not be persisted")


@session_diagnostics()
def _run_command(
    cmd: list[str],
    workspace: Path,
    session_id: str | None,
    timeout_seconds: int,
    input_text: str | None = None,
    on_started: Callable[[int], None] | None = None,
    usage_parser: Callable[[str], "TokenUsage | None"] | None = None,
    session_id_parser: Callable[[str], "str | None"] | None = None,
    provider: str = "claude",
    on_throttle_event: "OnThrottleEvent | None" = None,
    error_parser: Callable[[str, str], "str | None"] | None = None,
    terminal_error_notice_parser: Callable[[str, str], "str | None"] | None = None,
    exit_zero_error_notice_parser: Callable[[str, str], "str | None"] | None = None,
    strict_envelope_validator: Callable[[str], "str | None"] | None = None,
    pre_launch_validator: Callable[[], None] | None = None,
    org_slug: str | None = None,
    running: "RunningHandle | None" = None,
    throttle_backoff_seconds: Sequence[float] | None = None,
    recovery_deadline_monotonic: float | None = None,
    session_prompt: str | None = None,
    on_deadline: Callable[[dict], None] | None = None,
    claude_platform: str | None = None,
    task_dispatch=None,
) -> ExecutorResult:
    """Run one agent subprocess under the per-provider throttle (issue #85).

    The Popen+communicate body is wrapped in ``_launch`` and handed to the
    process-wide ``ProviderThrottle``. It honors inter-launch spacing and,
    on a failed rate limit with a remaining retry, sleeps the backoff and
    re-launches — ``_launch`` is idempotent because a
    rate-limited attempt did no useful work (never called ``report-completion``)
    and ``on_started`` simply re-stamps the new pid into SessionTracker.

    THR-207 contained wiring: when ``running`` is a backend-created
    ``RunningHandle`` the subprocess was already launched INTO containment by
    the ``HostSessionSupervisor`` (``backend.launch``); this body only
    communicates and parses. It does NOT self-launch, does NOT call
    ``on_started`` (the supervisor's ``AdmissionRequest.on_started`` exposes
    the diagnostic PID after bind), does NOT re-run the pre-launch validators
    (the supervisor ran them before ``backend.launch``), and enters the
    throttle with NO internal 429 retry so the rate-limited result flows to
    the supervisor, which fully finishes/releases the attempt, sleeps without
    capacity, and reacquires with the original enqueue age and a fresh
    backend handle. ``throttle_backoff_seconds`` overrides the configured 429
    schedule for the uncontained path (empty tuple = no internal retry).
    """
    sid = session_id or f"sess-{uuid.uuid4().hex}"
    from runtime.orchestrator.thread_move import thread_preparation_effects
    with thread_preparation_effects():
        workspace.mkdir(parents=True, exist_ok=True)

    def _launch() -> ExecutorResult:
        nonlocal cmd, input_text, recovery_deadline_monotonic
        start_time = time.monotonic()
        if running is not None:
            # ── THR-207 contained launch ──
            # The backend already launched the subprocess into containment
            # (backend.launch); this body owns communicate + parse only. The
            # pre-launch validators ran in the supervisor before launch, and
            # on_started(pid) is the supervisor's AdmissionRequest hook bound
            # after the RunningHandle was bound — never re-stamped here.
            if running.process is None:
                # Honest passthrough fallback has no process: the caller must
                # use the uncontained path (running=None) so the executor
                # self-launches. Never synthesize a fake PID.
                return ExecutorResult(
                    success=False,
                    duration_seconds=0,
                    session_id=sid,
                    error=(
                        "contained launch requires a backend-created process; "
                        "the selected backend provides no containment "
                        "(passthrough) — retry on the uncontained path"
                    ),
                )
            proc = running.process
        else:
            # ── THR-200 pre-spawn prompt-transport guard ───────────────────
            # When the prompt travels via argv (input_text is None), any element
            # over the platform-safe per-argument byte limit would raise E2BIG at
            # execve. Fail deterministically BEFORE Popen with a normalized
            # category. stdin-capable transports (input_text set) are unbounded.
            if input_text is None:
                limit = _max_argv_element_bytes()
                for elem in cmd:
                    if len(elem.encode("utf-8")) > limit:
                        logger.warning(
                            "%s: argv element of %d encoded bytes exceeds "
                            "platform-safe per-argument limit %d",
                            _PROMPT_TRANSPORT_TOO_LARGE,
                            len(elem.encode("utf-8")), limit,
                        )
                        return ExecutorResult(
                            success=False,
                            duration_seconds=0,
                            session_id=sid,
                            error=_prompt_transport_too_large_error(limit),
                        )
            # ── Pre-launch integrity validation ──────────────────────────
            # Caller-provided validator runs BEFORE every Popen attempt,
            # including throttle retries after rate-limited responses.
            # Any exception here prevents the executor subprocess from
            # launching — fail-closed.
            if pre_launch_validator is not None:
                pre_launch_validator()
            # Popen (not subprocess.run) because the daemon needs the pid handed to
            # SessionTracker BEFORE we block in communicate(), so /cancel can SIGTERM
            # the process mid-session. stdin=PIPE unconditionally — Codex reads its
            # prompt from stdin; Claude ignores it when nothing is written.
            # Launch directly — the executor and daemon share the same OS
            # identity. Raises PlatformIsolationError on unsupported platform
            # — fail-closed before any subprocess.
            isolation = detect_platform_isolation()
            from runtime.org_secrets.session import admit_session_values
            secret_values = admit_session_values(org_slug, workspace, selflaunch=True)
            launch_env = _callee_env(
                org_slug=org_slug, workspace=workspace, session_id=sid, secret_values=secret_values,
                claude_platform=claude_platform,
            )
            # A completion-recovery deadline is absolute and server-owned.
            # Check it at the actual self-launch boundary, after throttle,
            # validation, isolation lookup, and environment preparation.
            if (
                recovery_deadline_monotonic is not None
                and time.monotonic() >= recovery_deadline_monotonic
            ):
                return ExecutorResult(
                    success=False,
                    duration_seconds=int(time.monotonic() - start_time),
                    session_id=sid,
                    error="completion recovery live budget expired before provider launch",
                    failure_category="pre_launch",
                )
            from runtime.orchestrator.task_pause import current_invocation
            invocation = current_invocation()
            if invocation is not None:
                if not invocation.attempt_committed:
                    if not invocation.commit():
                        raise RuntimeError("task launch cancelled before commitment")
                    invocation.finalize()
                final_spec = invocation.last_spec
                cmd = list(final_spec.argv)
                input_text = _session_preamble(org_slug, workspace) + invocation.prompt_reader() if input_text is not None else None
                if invocation.owner == "recovery":
                    # The task producer pins this only at real admission;
                    # preclaim throttle/host waiting spends no opportunity.
                    recovery_deadline_monotonic = invocation.recovery_deadline
                    if recovery_deadline_monotonic is None or time.monotonic() >= recovery_deadline_monotonic:
                        return ExecutorResult(
                            success=False, duration_seconds=int(time.monotonic() - start_time), session_id=sid,
                            error="completion recovery live budget expired before provider launch",
                            failure_category="pre_launch",
                        )
            from runtime.orchestrator.thread_move import current_thread_preparation
            from runtime.orchestrator.producer_move import current_producer_preparation
            thread_owner = current_thread_preparation() or current_producer_preparation()
            if thread_owner is not None:
                thread_owner.before_selflaunch()
            if session_prompt is not None and invocation is None:
                reader = getattr(thread_owner, 'prompt_reader', None)
                body = reader() if reader is not None else session_prompt
                input_text = _session_preamble(org_slug, workspace, secret_values=secret_values) + body
            from runtime.platform.isolation import _TaskCommand, _expected_command
            from runtime.orchestrator.task_pause import RecoveryRefused
            marker = None
            if task_dispatch is not None:
                command = _TaskCommand(cmd)
                command.spawn = lambda argv, opts: task_dispatch.spawn(argv, opts, sid)
                marker = _expected_command.set(command)
            else:
                command = cmd
            try:
                try:
                    proc = isolation.launch_executor(
                        command,
                        cwd=workspace,
                        env=launch_env,
                        stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        # Task dispatch requires text pipes. Thread and
                        # standalone Codex reads need physical JSONL framing.
                        text=provider != "codex" or task_dispatch is not None,
                    )
                finally:
                    if marker is not None:
                        _expected_command.reset(marker)
            except RecoveryRefused as exc:
                return ExecutorResult(success=False, duration_seconds=0, session_id=sid,
                                      error=str(exc), failure_category="pre_launch")
            except PlatformIsolationError as exc:
                return ExecutorResult(
                    success=False,
                    duration_seconds=0,
                    session_id=sid,
                    error=f"Platform isolation failure: {exc}",
                    failure_category="pre_launch",
                )
            if on_started is not None:
                on_started(proc.pid)
        communicate_timeout: float = timeout_seconds
        if recovery_deadline_monotonic is not None:
            # Launch/on_started can consume the remaining budget. Never round
            # a fractional remainder upward. If it is gone, retain launch
            # evidence and execute existing process cleanup before returning.
            communicate_timeout = recovery_deadline_monotonic - time.monotonic()
            if communicate_timeout <= 0:
                try:
                    proc.kill()
                finally:
                    try:
                        proc.communicate(timeout=5)
                    except subprocess.TimeoutExpired:
                        pass
                return ExecutorResult(
                    success=False,
                    duration_seconds=int(time.monotonic() - start_time),
                    session_id=sid,
                    error="completion recovery live budget expired after provider launch",
                    failure_category="provider_timeout",
                    provider_launched=True,
                )
        _record_communicate_deadline(on_deadline, sid, proc.pid, communicate_timeout)
        try:
            binary = provider == "codex" and not getattr(proc, "text_mode", True)
            if provider == "codex" and getattr(proc, "text_mode", False):
                # Both task launch paths require text pipes. On POSIX communicate
                # reads the descriptors directly and translates newlines afterwards.
                # Defer that translation without replacing the supervisor's pipes.
                stdin = input_text.encode(proc.stdin.encoding, proc.stdin.errors) if input_text is not None else None
                proc.universal_newlines = False
                try:
                    stdout, stderr = proc.communicate(input=stdin, timeout=communicate_timeout)
                finally:
                    proc.universal_newlines = True
                stdout = stdout.decode(proc.stdout.encoding, proc.stdout.errors)
                stderr = stderr.decode(proc.stderr.encoding, proc.stderr.errors)
            elif binary:
                encoding = locale.getpreferredencoding(False)
                stdin = input_text.encode(encoding) if input_text is not None else None
                stdout, stderr = proc.communicate(input=stdin, timeout=communicate_timeout)
                stdout = stdout.decode(encoding)
                stderr = stderr.decode(encoding)
            else:
                stdout, stderr = proc.communicate(input=input_text, timeout=communicate_timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            # Drain pipes so we don't leak FDs on the retry-free path.
            try:
                proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                pass
            return ExecutorResult(
                success=False,
                duration_seconds=int(time.monotonic() - start_time),
                session_id=sid,
                error=f"Session timed out after {communicate_timeout} seconds",
                failure_category="provider_timeout",
                provider_launched=True,
            )
        except Exception as exc:
            # Popen succeeded and on_started has already published launch
            # provenance.  Preserve that fact as a closed structured outcome;
            # callers must not collapse a post-launch pipe/decoder failure into
            # a non-qualifying runner crash.
            return ExecutorResult(
                success=False,
                duration_seconds=int(time.monotonic() - start_time),
                session_id=sid,
                error=f"Provider communication failed after launch: {exc}",
                failure_category="post_launch_contract",
                provider_launched=True,
            )
        if running is None:
            from runtime.orchestrator.task_pause import current_invocation
            invocation = current_invocation()
            if invocation is not None:
                invocation.direct_terminal()
            from runtime.orchestrator.thread_move import current_thread_preparation
            from runtime.orchestrator.producer_move import current_producer_preparation
            thread_owner = current_thread_preparation() or current_producer_preparation()
            if thread_owner is not None:
                thread_owner.direct_terminal()
        full_stdout = stdout or ""
        full_stderr = stderr or ""
        if provider == "codex":
            # Match Popen's universal newlines for every existing stream consumer.
            full_stdout = full_stdout.replace("\r\n", "\n").replace("\r", "\n")
            full_stderr = full_stderr.replace("\r\n", "\n").replace("\r", "\n")
        codex_thread_error = (
            _codex_thread_error(stdout if binary else full_stdout, full_stderr)
            if provider == "codex" and proc.returncode != 0 else None
        )
        codex_task_code = _codex_task_code(stdout or "") if provider == "codex" and proc.returncode != 0 else None
        stdout_tail = mask_text(full_stdout)[-_TAIL_BYTES:]
        stderr_tail = mask_text(full_stderr)[-_TAIL_BYTES:]
        # Normalize the rate-limit signal centrally so every provider sets the
        # same field (issue #85). Sniff both streams — providers vary on whether
        # the limit message lands on stdout (Claude, rc=0) or stderr.
        rate_limited = (
            _is_opencode_rate_limit(full_stdout, full_stderr)
            if provider == "opencode"
            else is_rate_limit_signature(full_stdout + "\n" + full_stderr)
        )
        if proc.returncode != 0:
            # Subprocess failed → no token_usage row, per spec §4.3.
            error_summary = (_meaningful_stderr(full_stderr) or full_stdout or "").strip()
            if error_summary:
                error_summary = f": {error_summary}"
            # THR-116: extract a classified terminal failure reason from
            # structured executor output (e.g. Claude's JSON result envelope)
            # so callers like dream_runner can persist a deterministic reason
            # instead of incidental stderr noise.
            terminal_error = None
            terminal_error_notice = None
            if error_parser is not None:
                try:
                    terminal_error = error_parser(full_stdout, full_stderr)
                except Exception as exc:
                    logger.warning("error parser raised: %s", mask_text(str(exc)))
                    terminal_error = None
            if terminal_error_notice_parser is not None:
                try:
                    terminal_error_notice = terminal_error_notice_parser(full_stdout, full_stderr)
                except Exception as exc:
                    logger.warning("terminal notice parser raised: %s", mask_text(str(exc)))
                    terminal_error_notice = None
            return ExecutorResult(
                success=False,
                duration_seconds=int(time.monotonic() - start_time),
                session_id=sid,
                returncode=proc.returncode,
                stdout_tail=stdout_tail,
                stderr_tail=stderr_tail,
                error=f"Command exited with code {proc.returncode}{error_summary}",
                rate_limited=rate_limited,
                terminal_error=terminal_error,
                human_error=_selected_human_error(full_stderr) or None,
                human_error_inspected=True,
                terminal_error_notice=terminal_error_notice,
                codex_thread_error=codex_thread_error,
                codex_task_code=codex_task_code,
                failure_category="provider_nonzero",
                provider_launched=True,
            )
        token_usage: TokenUsage | None = None
        if usage_parser is not None:
            try:
                token_usage = usage_parser(full_stdout)
            except Exception as exc:  # parser must never break the task
                logger.warning("usage parser raised: %s", mask_text(str(exc)))
                token_usage = None
        # Fix A: Codex `exec --json` and some Pi runs emit no model field on
        # usage events. Record the executor/provider name (e.g. 'codex', 'pi')
        # so by-model rollups show a meaningful label instead of NULL/unknown.
        # The existing MODEL_FIX_CUTOVER_TS/null_codex_sessions scaffolding in
        # database.py handles HISTORICAL NULL rows; this is forward-only.
        if token_usage is not None and token_usage.model is None and provider:
            token_usage.model = provider
        agent_session_id: str | None = None
        if session_id_parser is not None:
            try:
                agent_session_id = session_id_parser(full_stdout)
            except Exception as exc:  # parser must never break the task
                logger.warning("session-id parser raised: %s", mask_text(str(exc)))
                agent_session_id = None

        # ── D7A strict envelope enforcement (post-parse gate) ─────────
        # Runs AFTER the usage parser so forensic token data is already
        # captured. A non-None return value is the failure reason string;
        # None means the envelope is valid (or this validator isn't active).
        if strict_envelope_validator is not None:
            try:
                violation = strict_envelope_validator(full_stdout)
            except Exception as exc:
                logger.warning("strict-envelope validator raised: %s", mask_text(str(exc)))
                violation = f"Strict envelope validation error: {exc}"
            if violation is not None:
                # Envelope violation — fail closed with preserved tails
                # and actionable remediation in the error message.
                return ExecutorResult(
                    success=False,
                    duration_seconds=int(time.monotonic() - start_time),
                    session_id=sid,
                    returncode=proc.returncode,
                    stdout_tail=stdout_tail,
                    stderr_tail=stderr_tail,
                    error=violation,
                    rate_limited=rate_limited,
                    failure_category="post_launch_contract",
                    provider_launched=True,
                )
        # ── end D7A strict enforcement ───────────────────────────────

        # Reporting-only: some providers exit 0 after a terminal model error.
        # The notice explains a later missing callback; it never changes
        # success, classification, retry or breaker accounting.
        exit_zero_notice: str | None = None
        if exit_zero_error_notice_parser is not None:
            try:
                exit_zero_notice = exit_zero_error_notice_parser(full_stdout, full_stderr)
            except Exception as exc:
                logger.warning("exit-zero notice parser raised: %s", mask_text(str(exc)))
                exit_zero_notice = None

        from runtime.skills.usage import capture_skill_use

        return ExecutorResult(
            success=True,
            duration_seconds=int(time.monotonic() - start_time),
            session_id=sid,
            returncode=proc.returncode,
            stdout_tail=stdout_tail,
            stderr_tail=stderr_tail,
            token_usage=token_usage,
            agent_session_id=agent_session_id,
            skill_use_capture=capture_skill_use(provider, workspace, input_text, mask_text(full_stdout)),
            rate_limited=rate_limited,
            terminal_error_notice=exit_zero_notice,
            provider_launched=True,
        )

    from runtime.orchestrator.throttle import get_throttle

    # Contained sessions defer the 429 retry to the supervisor (the throttle
    # must not re-communicate a backend-owned process); the uncontained path
    # honors ``throttle_backoff_seconds`` when the caller supplies it.
    backoff = () if running is not None else throttle_backoff_seconds
    return get_throttle().run(provider, _launch, on_throttle_event, backoff_seconds=backoff)


def build_command_launch_spec(
    *,
    cmd: Sequence[str],
    workspace: Path,
    input_text: str | None,
    org_slug: str | None = None,
    session_id: str | None = None,
    claude_platform: str | None = None,
    text: bool = True,
) -> "LaunchSpec":
    """Assemble the supervisor ``LaunchSpec`` for a ``_run_command``-style
    executor (THR-207 task-producer wiring).

    Mirrors exactly what the uncontained ``_launch`` passes to
    ``isolation.launch_executor``: argv/cwd/normalized env/stdio/text. The
    argv-too-large gate is applied when the prompt travels via argv (the
    transport that can raise E2BIG at execve); a violation raises
    :class:`PromptTransportTooLargeError` with the actionable message the
    uncontained path returns as its normalized category.
    """
    if input_text is None:
        limit = _max_argv_element_bytes()
        for elem in cmd:
            if len(elem.encode("utf-8")) > limit:
                raise PromptTransportTooLargeError(_prompt_transport_too_large_error(limit))
    from runtime.platform.session_backend import LaunchSpec

    return LaunchSpec(
        argv=tuple(cmd),
        cwd=str(workspace),
        claude_platform=claude_platform,
        env=_callee_env(
            org_slug=org_slug, workspace=workspace, session_id=session_id,
            claude_platform=claude_platform,
        ),
        stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=text,
    )


class PromptTransportTooLargeError(PrelaunchRefused):
    """The executor's argv cannot be delivered safely (E2BIG at execve).

    Raised by :func:`build_command_launch_spec` when the prompt travels via
    argv (``input_text`` is None); the contained caller maps it to the same
    normalized failure category as the uncontained path.
    """

    code = 'prompt_too_large'


# Prepended to every executor prompt, regardless of session type. A
# daemon-spawned session is a single non-interactive `... -p`/headless process:
# when the model yields its turn, the subprocess exits. Agents otherwise treat
# the session like an interactive loop and defer their callback to a "next
# turn" via ScheduleWakeup or a backgrounded command — neither of which
# survives process exit — so the session ends with no completion callback and
# the task auto-rejects (TASK-295 class of failure). The invariant is
# session-type agnostic (task `report-completion`, thread reply, etc.) because
# every session kind funnels through this shared executor layer.
_SESSION_LIFETIME_PREAMBLE = (
    "<session-lifetime>\n"
    "This is a single non-interactive turn. When you end your turn this "
    "process exits immediately — there is NO later turn, no scheduled "
    "wake-up, and any backgrounded command is killed on exit. Complete every "
    "callback this session requires (e.g. `happyranch report-completion`, a "
    "thread reply) as the FINAL action of THIS turn, before you yield. Never "
    "use ScheduleWakeup or a `run_in_background` command to defer it. If you "
    "are waiting on something external (CI, a deploy, a long build), do NOT "
    "wait for it to finish: report your terminal-or-in-flight status now, and "
    "use a `job` or `thread` for genuine async work.\n"
    "</session-lifetime>\n\n"
)


def _session_preamble(org_slug: str | None, workspace: Path, *, secret_values: dict[str, str] | None = None) -> str:
    from runtime.org_secrets.session import names_note
    return _SESSION_LIFETIME_PREAMBLE + names_note(org_slug, workspace, values=secret_values)


class ClaudeExecutor:
    def __init__(
        self,
        claude_cli_path: str,
        permission_mode: str,
        settings: Settings,
        paths: OrgPaths | None = None,
        model_arg: list[str] | None = None,
        *,
        profile_name: str = "claude",
        adapter: object | None = None,
    ) -> None:
        self._profile_name = profile_name
        self._permission_mode = permission_mode
        self._settings = settings
        self._paths = paths
        self._model_arg = model_arg
        self._adapter = adapter  # THR-107 D2: first-party adapter delegate

    def _build_argv(
        self,
        prompt: str,
        allowed_tools: str,
        model: str | None = None,
        reasoning_effort: str | None = None,
        resume_session_id: str | None = None,
        model_provider: str | None = None,
    ) -> list[str]:
        """Build the argv list for a Claude Code subprocess launch.

        Delegates to the first-party adapter when available (D2); otherwise
        falls back to the D2-inline compatibility construction (producing
        bit-identical argv).
        """
        if model_provider is not None:
            from runtime.orchestrator.executor_registry import validate_reasoning_selection
            validate_reasoning_selection(self._profile_name, model, reasoning_effort, model_provider)
        if self._adapter is not None:
            return self._adapter.build_argv(
                cli_path=_resolve_binary(self._profile_name),
                prompt=prompt,
                permission_mode=self._permission_mode,
                allowed_tools=allowed_tools,
                model=model, reasoning_effort=reasoning_effort, model_provider=model_provider,
                model_arg=self._model_arg,
                resume_session_id=resume_session_id,
            )
        # Compatibility fallback — bit-identical to the adapter path.
        # THR-200: the prompt is delivered via stdin (input_text), never argv.
        cmd = [
            _resolve_binary(self._profile_name),
        ]
        from runtime.adapters import model_effort_args
        cmd += model_effort_args("claude", model, self._model_arg, reasoning_effort, model_provider)
        cmd += [
            "-p",
            "--permission-mode",
            self._permission_mode,
            "--allowedTools",
            allowed_tools,
            "--output-format",
            "json",
        ]
        if resume_session_id:
            cmd += ["--resume", resume_session_id]
        return cmd

    def run(
        self,
        workspace: Path,
        prompt: str,
        session_id: str | None = None,
        timeout_seconds: int = 1800,
        on_started: Callable[[int], None] | None = None,
        resume_session_id: str | None = None,
        on_throttle_event: "OnThrottleEvent | None" = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
        pre_launch_validator: Callable[[], None] | None = None,
        org_slug: str | None = None,
        running: "RunningHandle | None" = None,
        throttle_backoff_seconds: Sequence[float] | None = None,
        on_deadline: Callable[[dict], None] | None = None,
        model_provider: str | None = None,
    ) -> ExecutorResult:
        session_prompt = prompt
        prompt = _session_preamble(org_slug, workspace) + prompt
        # The workspace's .claude/settings.json `permissions.allow` list is not
        # honoured in headless `-p` mode (observed empirically: Claude Code
        # 2.1.105 records `command_permissions.allowedTools: []` regardless of
        # what's in settings.json). Pass --allowedTools on the CLI instead so
        # agents can reliably call `happyranch ...` callbacks. Per-agent extras come
        # from the optional ``allow_rules:`` list in the agent's frontmatter
        # at ``<runtime>/org/agents/<name>.md``.
        from runtime.orchestrator.workspace_adapters import allow_rules_for_agent

        # Workspace layout is `<runtime>/workspaces/<agent_name>`, so the
        # directory name is the canonical agent identifier.
        allowed = " ".join(allow_rules_for_agent(self._paths, workspace.name, cli=True))
        cmd = self._build_argv(
            prompt=prompt,
            allowed_tools=allowed,
            model=model, reasoning_effort=reasoning_effort, model_provider=model_provider,
            resume_session_id=resume_session_id,
        )
        return _run_command(
            cmd,
            workspace,
            session_id,
            timeout_seconds,
            input_text=prompt, session_prompt=session_prompt,
            on_started=on_started,
            usage_parser=_parse_claude_usage,
            session_id_parser=_parse_claude_session_id,
            provider="claude",
            claude_platform=model_provider,
            on_throttle_event=on_throttle_event,
            on_deadline=on_deadline,
            error_parser=_parse_claude_terminal_error,
            terminal_error_notice_parser=_parse_claude_session_limit_notice,
            pre_launch_validator=pre_launch_validator,
            org_slug=org_slug,
            running=running,
            throttle_backoff_seconds=throttle_backoff_seconds,
        )

    def build_launch_spec(
        self,
        *,
        workspace: Path,
        prompt: str,
        session_id: str | None = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
        resume_session_id: str | None = None,
        org_slug: str | None = None,
        timeout_seconds: int = 1800,
        model_provider: str | None = None,
    ) -> "LaunchSpec":
        """The supervisor ``LaunchSpec`` for a contained Claude launch
        (THR-207 task-producer wiring): argv via the same ``_build_argv`` the
        uncontained path uses, stdin carries the prompt, stdio PIPE/text.
        ``timeout_seconds`` is accepted for seam uniformity; the session
        timeout is applied at communicate-time in contained mode.
        """
        prompt = _session_preamble(org_slug, workspace) + prompt
        from runtime.orchestrator.workspace_adapters import allow_rules_for_agent

        allowed = " ".join(allow_rules_for_agent(self._paths, workspace.name, cli=True))
        cmd = self._build_argv(
            prompt=prompt,
            allowed_tools=allowed,
            model=model, reasoning_effort=reasoning_effort, model_provider=model_provider,
            resume_session_id=resume_session_id,
        )
        return build_command_launch_spec(
            cmd=cmd, workspace=workspace, input_text=prompt, org_slug=org_slug,
            session_id=session_id, claude_platform=model_provider,
        )



class CodexExecutor:
    def __init__(
        self,
        codex_cli_path: str,
        sandbox_mode: str,
        model_arg: list[str] | None = None,
        *,
        profile_name: str = "codex",
        adapter: object | None = None,
    ) -> None:
        self._profile_name = profile_name
        self._sandbox_mode = sandbox_mode
        self._model_arg = model_arg
        self._adapter = adapter  # THR-107 D2: first-party adapter delegate

    def _build_argv(
        self,
        model: str | None = None,
        reasoning_effort: str | None = None,
        resume_session_id: str | None = None,
        model_provider: str | None = None,
    ) -> list[str]:
        """Build the argv list for a Codex subprocess launch.

        Delegates to the first-party adapter when available (D2); otherwise
        falls back to the D2-inline compatibility construction (producing
        bit-identical argv).
        """
        if model_provider is not None:
            from runtime.orchestrator.executor_registry import validate_reasoning_selection
            validate_reasoning_selection(self._profile_name, model, reasoning_effort, model_provider)
        if self._adapter is not None:
            return self._adapter.build_argv(
                cli_path=_resolve_binary(self._profile_name),
                sandbox_mode=self._sandbox_mode,
                model=model, reasoning_effort=reasoning_effort, model_provider=model_provider,
                model_arg=self._model_arg,
                resume_session_id=resume_session_id,
            )
        # Compatibility fallback — bit-identical to the adapter path.
        if resume_session_id:
            # TASK-5977: resume routes through `codex exec resume <id>`. The
            # resume subcommand has NO --sandbox flag (verified in its help on
            # codex-cli 0.148.0), so the same workspace-write sandbox + network
            # posture is carried as `-c` config overrides; stdin `-` keeps the
            # prompt off argv.
            cmd = [
                _resolve_binary(self._profile_name),
                "exec",
                "resume",
                resume_session_id,
            ]
            from runtime.adapters import model_effort_args
            cmd += model_effort_args("codex", model, self._model_arg, reasoning_effort, model_provider)
            cmd += [
                "-c",
                f'sandbox_mode="{self._sandbox_mode}"',
                "-c",
                "sandbox_workspace_write.network_access=true",
                "--skip-git-repo-check",
                "--json",
                "-",
            ]
            return cmd
        cmd = [
            _resolve_binary(self._profile_name),
            "exec",
        ]
        from runtime.adapters import model_effort_args
        cmd += model_effort_args("codex", model, self._model_arg, reasoning_effort, model_provider)
        cmd += [
            "--sandbox",
            self._sandbox_mode,
            # Codex's `workspace-write` sandbox blocks all outbound sockets by
            # default, including localhost. The `happyranch` CLI talks to the daemon
            # over 127.0.0.1 via httpx, so without this override the agent's
            # `happyranch report-completion` call dies with
            # `httpx.ConnectError: [Errno 1] Operation not permitted` and the
            # task auto-rejects with "no completion callback" (TASK-080 class
            # of failure). Enable network at the sandbox layer; agent-side
            # discipline still flows through the sanctioned `happyranch` channel.
            "-c",
            "sandbox_workspace_write.network_access=true",
            "--skip-git-repo-check",
            "--json",
            "-",
        ]
        return cmd

    def run(
        self,
        workspace: Path,
        prompt: str,
        session_id: str | None = None,
        timeout_seconds: int = 1800,
        on_started: Callable[[int], None] | None = None,
        on_throttle_event: "OnThrottleEvent | None" = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
        resume_session_id: str | None = None,
        pre_launch_validator: Callable[[], None] | None = None,
        org_slug: str | None = None,
        running: "RunningHandle | None" = None,
        throttle_backoff_seconds: Sequence[float] | None = None,
        recovery_deadline_monotonic: float | None = None,
        on_deadline: Callable[[dict], None] | None = None,
        model_provider: str | None = None,
    ) -> ExecutorResult:
        session_prompt = prompt
        prompt = _session_preamble(org_slug, workspace) + prompt
        cmd = self._build_argv(model=model, reasoning_effort=reasoning_effort, model_provider=model_provider, resume_session_id=resume_session_id)
        return _run_command(
            cmd,
            workspace,
            session_id,
            timeout_seconds,
            input_text=prompt, session_prompt=session_prompt,
            on_started=on_started,
            usage_parser=_parse_codex_usage,
            session_id_parser=_parse_codex_session_id,
            provider="codex",
            on_throttle_event=on_throttle_event,
            on_deadline=on_deadline,
            pre_launch_validator=pre_launch_validator,
            org_slug=org_slug,
            running=running,
            throttle_backoff_seconds=throttle_backoff_seconds,
            recovery_deadline_monotonic=recovery_deadline_monotonic,
            task_dispatch=getattr(self, "_task_dispatch", None),
        )

    def build_launch_spec(
        self,
        *,
        workspace: Path,
        prompt: str,
        session_id: str | None = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
        resume_session_id: str | None = None,
        org_slug: str | None = None,
        timeout_seconds: int = 1800,
        model_provider: str | None = None,
    ) -> "LaunchSpec":
        """The supervisor ``LaunchSpec`` for a contained Codex launch
        (THR-207 task-producer wiring); stdin carries the prompt.
        ``timeout_seconds`` is accepted for seam uniformity (the session
        timeout is applied at communicate-time in contained mode).
        """
        from runtime.orchestrator.thread_move import current_thread_preparation

        prompt = _session_preamble(org_slug, workspace) + prompt
        cmd = self._build_argv(model=model, reasoning_effort=reasoning_effort, model_provider=model_provider, resume_session_id=resume_session_id)
        return build_command_launch_spec(
            cmd=cmd, workspace=workspace, input_text=prompt, org_slug=org_slug,
            session_id=session_id, text=current_thread_preparation() is None,
        )



class OpencodeExecutor:
    """Headless opencode invocation.

    opencode has no `--allowedTools`-style flag; permissions are configured
    via the workspace's ``opencode.json`` (written by
    ``OpencodeWorkspaceAdapter``). Headless runs honor that file directly,
    so the sanctioned-channel discipline (allow ``happyranch`` + agent-specific
    extras, deny everything else) lives in a single surface — cleaner than
    Claude's two-surface settings.json + ``--allowedTools`` workaround.

    We deliberately do NOT pass ``--dangerously-skip-permissions``: the
    permission file is the enforcement surface, and bypassing it would
    erase the per-prefix discipline that CLAUDE.md mandates.

    THR-200/TASK-6080: the prompt travels via stdin (``input_text``), never
    argv — verified live on opencode 1.18.25 (a 606,099-byte prompt through
    a pipe; the argv form fails at the kernel single-argument limit). Thread
    provider-session resume uses ``-s <id>`` (same project directory), the
    session id is parsed from the ``sessionID`` NDJSON field, and the id is
    STABLE across continuation (same id re-emitted).
    """

    def __init__(
        self,
        opencode_cli_path: str,
        model_arg: list[str] | None = None,
        *,
        profile_name: str = "opencode",
        adapter: object | None = None,
    ) -> None:
        self._profile_name = profile_name
        self._model_arg = model_arg
        self._adapter = adapter  # THR-107 D2: first-party adapter delegate

    def _build_argv(
        self,
        workspace: str,
        model: str | None = None,
        reasoning_effort: str | None = None,
        resume_session_id: str | None = None,
        model_provider: str | None = None,
    ) -> list[str]:
        """Build the argv list for an opencode subprocess launch.

        Delegates to the first-party adapter when available (D2); otherwise
        falls back to the D2-inline compatibility construction (producing
        bit-identical argv). The prompt is NOT an argv element — the caller
        delivers it via stdin (THR-200); ``opencode run`` with no positional
        message reads the sole user prompt from stdin (verified 1.18.25/2.0.12).
        """
        if model_provider is not None:
            from runtime.orchestrator.executor_registry import validate_reasoning_selection
            validate_reasoning_selection(self._profile_name, model, reasoning_effort, model_provider)
        if self._adapter is not None:
            return self._adapter.build_argv(
                cli_path=_resolve_binary(self._profile_name),
                workspace=workspace,
                prompt="",
                model=model, reasoning_effort=reasoning_effort, model_provider=model_provider,
                model_arg=self._model_arg,
                resume_session_id=resume_session_id,
            )
        # Compatibility fallback — bit-identical to the adapter path.
        cmd = [
            _resolve_binary(self._profile_name),
            "run",
        ]
        from runtime.adapters import model_effort_args
        cmd += model_effort_args("opencode", model, self._model_arg, reasoning_effort, model_provider)
        if resume_session_id:
            # TASK-6080: `-s <id>` FAILS with rc=1 ``Error: Session not
            # found`` (empty stdout, one stderr line) when the id is missing
            # — the eviction signature the runner detects. An empty id would
            # silently start fresh, so resume is only wired for a stored
            # non-empty id.
            cmd += ["-s", resume_session_id]
        cmd += [
            "--standalone",
            "--format",
            "json",
        ]
        return cmd

    def run(
        self,
        workspace: Path,
        prompt: str,
        session_id: str | None = None,
        timeout_seconds: int = 1800,
        on_started: Callable[[int], None] | None = None,
        on_throttle_event: "OnThrottleEvent | None" = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
        resume_session_id: str | None = None,
        pre_launch_validator: Callable[[], None] | None = None,
        org_slug: str | None = None,
        running: "RunningHandle | None" = None,
        throttle_backoff_seconds: Sequence[float] | None = None,
        on_deadline: Callable[[dict], None] | None = None,
        model_provider: str | None = None,
    ) -> ExecutorResult:
        session_prompt = prompt
        prompt = _session_preamble(org_slug, workspace) + prompt
        # opencode >= 1.14.0 rejects --prompt; the prompt travels via stdin
        # (input_text), never argv (THR-200).
        cmd = self._build_argv(
            workspace=str(workspace),
            model=model, reasoning_effort=reasoning_effort, model_provider=model_provider,
            resume_session_id=resume_session_id,
        )
        return _run_command(
            cmd,
            workspace,
            session_id,
            timeout_seconds,
            input_text=prompt, session_prompt=session_prompt,
            on_started=on_started,
            usage_parser=_parse_opencode_usage,
            session_id_parser=_parse_opencode_session_id,
            provider="opencode",
            on_throttle_event=on_throttle_event,
            on_deadline=on_deadline,
            pre_launch_validator=pre_launch_validator,
            org_slug=org_slug,
            running=running,
            throttle_backoff_seconds=throttle_backoff_seconds,
        )

    def build_launch_spec(
        self,
        *,
        workspace: Path,
        prompt: str,
        session_id: str | None = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
        resume_session_id: str | None = None,
        org_slug: str | None = None,
        timeout_seconds: int = 1800,
        model_provider: str | None = None,
    ) -> "LaunchSpec":
        """The supervisor ``LaunchSpec`` for a contained opencode launch
        (THR-207 task-producer wiring); stdin carries the prompt (THR-200),
        so the argv-too-large gate does not apply.
        ``timeout_seconds`` is accepted for seam uniformity (applied at
        communicate-time in contained mode).
        """
        prompt = _session_preamble(org_slug, workspace) + prompt
        cmd = self._build_argv(
            workspace=str(workspace),
            model=model, reasoning_effort=reasoning_effort, model_provider=model_provider,
            resume_session_id=resume_session_id,
        )
        return build_command_launch_spec(
            cmd=cmd, workspace=workspace, input_text=prompt, org_slug=org_slug,
            session_id=session_id,
        )



class PiExecutor:
    """Headless Pi invocation.

    Pi reads ``AGENTS.md`` from the workspace and supports print mode via
    ``-p``. It does not currently provide a HappyRanch-managed permission
    surface like Codex sandbox flags or opencode.json, so process containment
    must be supplied outside this executor if required.
    """

    def __init__(
        self,
        pi_cli_path: str,
        model_arg: list[str] | None = None,
        *,
        profile_name: str = "pi",
        adapter: object | None = None,
    ) -> None:
        self._profile_name = profile_name
        self._model_arg = model_arg
        self._adapter = adapter  # THR-107 D2: first-party adapter delegate

    def _build_argv(
        self,
        prompt: str,
        model: str | None = None,
        reasoning_effort: str | None = None,
        resume_session_id: str | None = None,
        model_provider: str | None = None,
    ) -> list[str]:
        """Build the argv list for a Pi subprocess launch.

        Delegates to the first-party adapter when available (D2); otherwise
        falls back to the D2-inline compatibility construction (producing
        bit-identical argv).
        """
        if model_provider is not None:
            from runtime.orchestrator.executor_registry import validate_reasoning_selection
            validate_reasoning_selection(self._profile_name, model, reasoning_effort, model_provider)
        if self._adapter is not None:
            return self._adapter.build_argv(
                cli_path=_resolve_binary(self._profile_name),
                prompt=prompt,
                model=model, reasoning_effort=reasoning_effort, model_provider=model_provider,
                model_arg=self._model_arg,
                resume_session_id=resume_session_id,
            )
        # Compatibility fallback — bit-identical to the adapter path.
        # THR-200: the prompt is delivered via stdin (input_text), never argv.
        cmd = [
            _resolve_binary(self._profile_name),
        ]
        from runtime.adapters import model_effort_args
        cmd += model_effort_args("pi", model, self._model_arg, reasoning_effort, model_provider)
        cmd += [
            "-p",
            "--mode",
            "json",
        ]
        if resume_session_id:
            # TASK-5977: `--session <id>` FAILS when the id is missing (the
            # eviction signature the runner detects). Never `--session-id`,
            # which would silently create a fresh session.
            cmd += ["--session", resume_session_id]
        return cmd

    def run(
        self,
        workspace: Path,
        prompt: str,
        session_id: str | None = None,
        timeout_seconds: int = 1800,
        on_started: Callable[[int], None] | None = None,
        on_throttle_event: "OnThrottleEvent | None" = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
        resume_session_id: str | None = None,
        pre_launch_validator: Callable[[], None] | None = None,
        org_slug: str | None = None,
        running: "RunningHandle | None" = None,
        throttle_backoff_seconds: Sequence[float] | None = None,
        on_deadline: Callable[[dict], None] | None = None,
        model_provider: str | None = None,
    ) -> ExecutorResult:
        session_prompt = prompt
        prompt = _session_preamble(org_slug, workspace) + prompt
        cmd = self._build_argv(prompt=prompt, model=model, reasoning_effort=reasoning_effort, model_provider=model_provider,
                               resume_session_id=resume_session_id)
        return _run_command(
            cmd,
            workspace,
            session_id,
            timeout_seconds,
            input_text=prompt, session_prompt=session_prompt,
            on_started=on_started,
            usage_parser=_parse_pi_usage,
            session_id_parser=_parse_pi_session_id,
            provider="pi",
            on_throttle_event=on_throttle_event,
            on_deadline=on_deadline,
            exit_zero_error_notice_parser=_parse_pi_terminal_error_notice,
            pre_launch_validator=pre_launch_validator,
            org_slug=org_slug,
            running=running,
            throttle_backoff_seconds=throttle_backoff_seconds,
        )

    def build_launch_spec(
        self,
        *,
        workspace: Path,
        prompt: str,
        session_id: str | None = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
        resume_session_id: str | None = None,
        org_slug: str | None = None,
        timeout_seconds: int = 1800,
        model_provider: str | None = None,
    ) -> "LaunchSpec":
        """The supervisor ``LaunchSpec`` for a contained Pi launch
        (THR-207 task-producer wiring); stdin carries the prompt.
        ``timeout_seconds`` is accepted for seam uniformity (the session
        timeout is applied at communicate-time in contained mode).
        """
        prompt = _session_preamble(org_slug, workspace) + prompt
        cmd = self._build_argv(prompt=prompt, model=model, reasoning_effort=reasoning_effort, model_provider=model_provider,
                               resume_session_id=resume_session_id)
        return build_command_launch_spec(
            cmd=cmd, workspace=workspace, input_text=prompt, org_slug=org_slug,
            session_id=session_id,
        )



class CustomAdapterExecutor:
    """Executor for custom adapter profiles (THR-107 D7B).

    Launches only the resolved, approved, hash-verified absolute adapter
    executable as a subprocess. Passes the exact version-1 ``AdapterInput``
    JSON on stdin and accepts exactly one valid version-1 ``AdapterOutput``
    JSON on stdout, mapping it conservatively into the existing
    ``ExecutorResult`` lifecycle.

    The adapter must be durably APPROVED and its on-disk executable must
    pass the full path/regular-file/executable/SHA-256 verification at
    construction time and at every launch. A tampered, removed, or
    unexecutable artifact fails closed with a deterministic error.

    Never imports or discovers third-party Python. Never alters stored
    hashes, profile definitions, or adapter approval state.
    """

    def __init__(
        self,
        *,
        profile_name: str,
        adapter_entry_id: str,
        adapter_executable: str,
        adapter_hash: str,
        adapter_version: str,
        adapter_contract_version: int,
        provider: str,
        invocation_context: dict | None = None,
        input_options: dict | None = None,
        adapter_registered_by: str = "",
    ) -> None:
        self._profile_name = profile_name
        self._adapter_entry_id = adapter_entry_id
        # Issue #701: only the refusal TEXT depends on origin. A direct-connect
        # adapter's remediation is a fresh founder-minted connect token +
        # reconnect; the legacy re-submit route refuses direct-connect tokens.
        self._adapter_registered_by = adapter_registered_by
        self._adapter_executable = adapter_executable
        self._adapter_hash = adapter_hash
        self._adapter_version = adapter_version
        self._adapter_contract_version = adapter_contract_version
        self._input_options = input_options
        self._provider = provider
        # invocation_context is a dict with truthful invocation fields
        # set by the caller (orchestrator, thread_runner, etc.).
        # Must contain at minimum: agent, org, invocation_kind.
        self._invocation_context = invocation_context or {}
        # THR-107 seq244: declared dependency manifest (None for legacy)
        self._dependency_manifest_version: int | None = None
        self._dependencies: list[dict] = []

    def set_dependency_manifest(
        self,
        dependency_manifest_version: int | None,
        dependencies: list[dict],
    ) -> None:
        """Set the dependency manifest BEFORE run().

        Called by build_executor after resolving the adapter entry.
        Must be called before run() for new-manifest adapters; legacy
        adapters omit this call and get the legacy behavior.
        """
        self._dependency_manifest_version = dependency_manifest_version
        self._dependencies = dependencies or []

    def set_invocation_context(
        self,
        *,
        agent: str,
        org: str,
        invocation_kind: str,
        task_id: str | None = None,
    ) -> None:
        """Set truthful invocation context BEFORE run().

        Called by the runner (orchestrator, thread_runner, wake_runner,
        dream_runner, schedule_runner) after build_executor returns.
        Must supply all required fields; the CustomAdapterExecutor fails
        closed if any field is missing at run() time.
        """
        self._invocation_context = {
            "agent": agent,
            "org": org,
            "invocation_kind": invocation_kind,
            "task_id": task_id,
        }

    def _upgrade_remediation(self, legacy: str) -> str:
        from runtime.orchestrator.custom_adapter_registry import adapter_upgrade_remediation

        return adapter_upgrade_remediation(
            self._adapter_registered_by, self._profile_name, legacy,
        )

    def verify_launch_ready(self) -> str | None:
        """Verify the approved adapter artifact + every declared dependency
        immediately before an actual launch attempt.

        Returns an actionable error string when the artifact is missing,
        not a regular file, not executable, hash-mismatched, or a declared
        dependency fails any of those checks; ``None`` when everything
        verifies. Runs on BOTH launch paths: inside the uncontained
        ``_launch`` (before Popen, per THR-107) and via the supervisor's
        per-attempt pre-launch validator for contained sessions (before the
        backend creates the scope), and defensively again inside the
        contained ``_launch``.
        """
        from runtime.orchestrator.adapter_store import compute_sha256

        adapter_launch_path = Path(self._adapter_executable)
        if not adapter_launch_path.exists():
            return (
                f"Custom adapter {self._adapter_entry_id!r} executable "
                f"{self._adapter_executable!r} no longer exists. "
                f"Re-register the adapter."
            )
        if not adapter_launch_path.is_file():
            return (
                f"Custom adapter {self._adapter_entry_id!r} path "
                f"{self._adapter_executable!r} is not a regular file. "
                f"Re-register the adapter."
            )
        if not os.access(adapter_launch_path, os.X_OK):
            return (
                f"Custom adapter {self._adapter_entry_id!r} executable "
                f"{self._adapter_executable!r} is not executable. "
                f"Re-register the adapter."
            )
        current_launch_hash = compute_sha256(self._adapter_executable)
        if current_launch_hash != self._adapter_hash:
            return (
                f"Custom adapter {self._adapter_entry_id!r} hash mismatch: "
                f"expected {self._adapter_hash[:12]}..., "
                f"got {current_launch_hash[:12]}... "
                + self._upgrade_remediation(
                    "Re-register and re-approve the adapter."
                )
            )
        # THR-107 seq244: revalidate every declared dependency (path type /
        # executability / hash) before EVERY launch attempt.
        if self._dependency_manifest_version is not None and self._dependencies:
            for dep in self._dependencies:
                dep_exe = dep.get("executable", "")
                dep_hash = dep.get("sha256", "")
                dep_path = Path(dep_exe)
                if not dep_path.exists():
                    return (
                        f"Declared dependency {dep_exe!r} no longer exists. "
                        + self._upgrade_remediation(
                            "Re-submit the adapter with a valid dependency and "
                            "obtain founder approval."
                        )
                    )
                if not dep_path.is_file():
                    return (
                        f"Declared dependency {dep_exe!r} is not a regular file. "
                        + self._upgrade_remediation(
                            "Re-submit the adapter with a valid dependency and "
                            "obtain founder approval."
                        )
                    )
                if not os.access(dep_path, os.X_OK):
                    return (
                        f"Declared dependency {dep_exe!r} is not executable. "
                        + self._upgrade_remediation(
                            "Re-submit the adapter with a valid dependency and "
                            "obtain founder approval."
                        )
                    )
                current_dep_hash = compute_sha256(dep_exe)
                if current_dep_hash != dep_hash:
                    return (
                        f"Declared dependency {dep_exe!r} hash mismatch: "
                        f"expected {dep_hash[:12]}..., got {current_dep_hash[:12]}... "
                        f"The dependency has been modified since approval. "
                        + self._upgrade_remediation(
                            "Re-submit the adapter with the updated dependency "
                            "and obtain founder approval."
                        )
                    )
        return None

    def build_launch_spec(
        self,
        *,
        workspace: Path,
        prompt: str,
        session_id: str | None = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
        resume_session_id: str | None = None,
        org_slug: str | None = None,
        timeout_seconds: int = 1800,
    ) -> "LaunchSpec":
        """The supervisor ``LaunchSpec`` for a contained custom-adapter launch
        (THR-207 task-producer wiring): the absolute, hash-pinned adapter
        executable with the inherited normalized env; AdapterInput travels on
        stdin via communicate. ``timeout_seconds`` is accepted for seam
        uniformity (applied at communicate-time in contained mode).
        """
        from runtime.platform.session_backend import LaunchSpec

        return LaunchSpec(
            argv=(self._adapter_executable,),
            cwd=str(workspace),
            env=_callee_env(
                org_slug=org_slug, workspace=workspace, session_id=session_id,
            ),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

    @session_diagnostics()
    def run(
        self,
        workspace: Path,
        prompt: str,
        session_id: str | None = None,
        timeout_seconds: int = 1800,
        on_started: Callable[[int], None] | None = None,
        on_throttle_event: "OnThrottleEvent | None" = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
        resume_session_id: str | None = None,
        pre_launch_validator: Callable[[], None] | None = None,
        org_slug: str | None = None,
        running: "RunningHandle | None" = None,
        throttle_backoff_seconds: Sequence[float] | None = None,
        on_deadline: Callable[[dict], None] | None = None,
    ) -> ExecutorResult:
        """Launch the custom adapter subprocess with AdapterInput on stdin.

        Builds default input v1 or explicitly declared input v2 with truthful invocation
        context, passes it as JSON on stdin, and parses the AdapterOutput
        v1 contract from stdout. Maps the output conservatively into
        ExecutorResult.

        Rejects: missing/malformed/unknown-version/non-object output,
        identity/version/contract mismatch, success/returncode
        inconsistency, and oversized output.

        THR-207 contained wiring: when ``running`` is a backend-created
        ``RunningHandle`` the adapter was already launched into containment
        by the ``HostSessionSupervisor``; this body communicates and parses
        only (no raw ``Popen``, no ``on_started`` — the supervisor exposes
        the diagnostic PID — and no internal 429 retry so the rate-limited
        result flows to the supervisor's finish/release/sleep/reacquire).
        """
        from runtime.orchestrator.adapter_contract import (
            AdapterInput,
            AdapterOutput,
            ExecutorContext,
            InvocationInfo,
            SessionInfo,
            TimeoutInfo,
        )
        from runtime.orchestrator.adapter_store import compute_sha256

        session_prompt = prompt
        prompt = _session_preamble(org_slug, workspace) + prompt

        # ── D7B: Fail closed if invocation context is missing/incomplete ──
        ctx = self._invocation_context
        missing = []
        if not ctx.get("agent"):
            missing.append("agent")
        if not ctx.get("org"):
            missing.append("org")
        if not ctx.get("invocation_kind"):
            missing.append("invocation_kind")
        if missing:
            return ExecutorResult(
                success=False,
                duration_seconds=0,
                session_id=session_id or "",
                error=(
                    f"Custom adapter {self._adapter_entry_id!r} requires "
                    f"truthful invocation context but the caller did not "
                    f"supply: {', '.join(missing)}. "
                    f"The caller must call set_invocation_context() before run()."
                ),
                failure_category="pre_launch",
            )

        if resume_session_id and ctx.get("invocation_kind") != "thread":
            return ExecutorResult(
                success=False,
                duration_seconds=0,
                session_id=session_id or "",
                error=(
                    "Custom adapter resume_session_id is valid only for a "
                    "thread invocation; task and other invocation kinds must "
                    "start fresh."
                ),
                failure_category="pre_launch",
            )

        # ── Build AdapterInput with truthful invocation context ────
        sid = session_id or f"sess-{uuid.uuid4().hex}"
        ctx = self._invocation_context
        invocation_info = InvocationInfo(
            invocation_id=sid,
            task_id=ctx.get("task_id"),
            agent=ctx.get("agent", "unknown"),
            org=ctx.get("org", "unknown"),
            invocation_kind=ctx.get("invocation_kind", "task"),
        )
        adapter_input = AdapterInput(
            contract_version=1,
            invocation=invocation_info,
            prompt=prompt,
            workspace=str(workspace),
            timeout=TimeoutInfo(
                deadline_seconds=timeout_seconds,
                max_runtime_seconds=timeout_seconds,
            ),
            session=(
                SessionInfo(resume_session_id=resume_session_id)
                if resume_session_id else None
            ),
            executor_context=ExecutorContext(
                provider=self._provider,
                adapter_id=self._adapter_entry_id,
                adapter_version=self._adapter_version,
                permission_mode=None,
            ),
        )
        from runtime.orchestrator.adapter_contract import opt_in_adapter_input
        adapter_input = opt_in_adapter_input(adapter_input, self._input_options, model, reasoning_effort)
        input_json = adapter_input.model_dump_json()

        # ── D7B: route through per-provider throttle (Fix 3) ──────
        # The Popen+communicate+parse+validate body is wrapped in _launch
        # and handed to ProviderThrottle — same pattern as _run_command.
        # Same per-provider spacing and single retry owner as built-ins.
        from runtime.orchestrator.thread_move import thread_preparation_effects
        with thread_preparation_effects():
            workspace.mkdir(parents=True, exist_ok=True)

        def _launch() -> ExecutorResult:
            nonlocal input_json
            start_time = time.monotonic()

            # ── Pre-launch integrity validation ────────────────────────
            # Caller-provided validator runs BEFORE every launch attempt,
            # including supervisor-level retries after rate-limited responses.
            if pre_launch_validator is not None:
                pre_launch_validator()

            # ── D7B: Verify executable integrity at EVERY actual launch attempt ──
            # This MUST be inside _launch, not pre-throttle: ProviderThrottle
            # (and the supervisor retry loop) can re-launch, and each attempt
            # MUST re-verify the exact approved artifact (path type,
            # executable bit, SHA-256) immediately before its Popen.
            verify_error = self.verify_launch_ready()
            if verify_error is not None:
                return ExecutorResult(
                    success=False,
                    duration_seconds=int(time.monotonic() - start_time),
                    session_id=sid,
                    error=verify_error,
                    failure_category="pre_launch",
                )

            if running is not None:
                # ── THR-207 contained launch ──
                # The backend already launched the adapter into containment;
                # this body communicates + parses only. on_started(pid) is the
                # supervisor's AdmissionRequest hook bound after the
                # RunningHandle was bound — never re-stamped here.
                if running.process is None:
                    return ExecutorResult(
                        success=False,
                        duration_seconds=int(time.monotonic() - start_time),
                        session_id=sid,
                        error=(
                            "contained launch requires a backend-created "
                            "process; the selected backend provides no "
                            "containment (passthrough) — retry on the "
                            "uncontained path"
                        ),
                        failure_category="pre_launch",
                    )
                proc = running.process
            else:
                # ── THR-107 seq268 (seq315 correction): inherited normalized PATH ──
                # The adapter-launched process receives the same inherited
                # normalized environment as normal launches (_callee_env()).
                # The adapter wrapper and every declared child dependency remain
                # explicitly absolute and hash-pinned/revalidated — the runtime
                # never selects an agentic CLI from ambient PATH.  Pre-Popen
                # wrapper/dependency validation is retained exactly.
                from runtime.org_secrets.session import admit_session_values
                secret_values = admit_session_values(org_slug, workspace, selflaunch=True)
                launch_env = _callee_env(
                    org_slug=org_slug, workspace=workspace, session_id=sid, secret_values=secret_values,
                )

                from runtime.orchestrator.task_pause import current_invocation
                invocation = current_invocation()
                if invocation is not None:
                    if not invocation.attempt_committed:
                        if not invocation.commit():
                            raise RuntimeError("task launch cancelled before commitment")
                        invocation.finalize()
                    # Reuse the same validated adapter contract and executable;
                    # only the prompt assembled after admission changes.
                    adapter_input.prompt = _session_preamble(org_slug, workspace) + invocation.prompt_reader()
                    input_json = adapter_input.model_dump_json()

                from runtime.orchestrator.thread_move import current_thread_preparation
                from runtime.orchestrator.producer_move import current_producer_preparation
                thread_owner = current_thread_preparation() or current_producer_preparation()
                if thread_owner is not None:
                    thread_owner.before_selflaunch()
                reader = getattr(thread_owner, 'prompt_reader', None)
                if invocation is None:
                    adapter_input.prompt = _session_preamble(org_slug, workspace, secret_values=secret_values) + (
                        reader() if reader is not None else session_prompt)
                    input_json = adapter_input.model_dump_json()
                try:
                    proc = subprocess.Popen(
                        [self._adapter_executable],
                        cwd=str(workspace),
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                        env=launch_env,
                    )
                except (FileNotFoundError, OSError, PermissionError) as exc:
                    return ExecutorResult(
                        success=False,
                        duration_seconds=int(time.monotonic() - start_time),
                        session_id=sid,
                        error=(
                            f"Failed to launch custom adapter "
                            f"{self._adapter_executable!r}: {exc}"
                        ),
                        failure_category="pre_launch",
                    )

                if on_started is not None:
                    on_started(proc.pid)

            _record_communicate_deadline(on_deadline, sid, proc.pid, timeout_seconds)
            try:
                stdout, stderr = proc.communicate(
                    input=input_json, timeout=timeout_seconds
                )
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
                return ExecutorResult(
                    success=False,
                    duration_seconds=int(time.monotonic() - start_time),
                    session_id=sid,
                    error=f"Custom adapter session timed out after {timeout_seconds}s",
                    failure_category="provider_timeout",
                    provider_launched=True,
                )
            except Exception as exc:
                return ExecutorResult(
                    success=False,
                    duration_seconds=int(time.monotonic() - start_time),
                    session_id=sid,
                    error=f"Custom adapter communication failed after launch: {exc}",
                    failure_category="post_launch_contract",
                    provider_launched=True,
                )

            if running is None:
                from runtime.orchestrator.task_pause import current_invocation
                invocation = current_invocation()
                if invocation is not None:
                    invocation.direct_terminal()
                from runtime.orchestrator.thread_move import current_thread_preparation
                from runtime.orchestrator.producer_move import current_producer_preparation
                thread_owner = current_thread_preparation() or current_producer_preparation()
                if thread_owner is not None:
                    thread_owner.direct_terminal()
            full_stdout = stdout or ""
            full_stderr = stderr or ""
            stdout_tail = mask_text(full_stdout)[-_TAIL_BYTES:]
            stderr_tail = mask_text(full_stderr)[-_TAIL_BYTES:]

            if proc.returncode != 0:
                return ExecutorResult(
                    success=False,
                    duration_seconds=int(time.monotonic() - start_time),
                    session_id=sid,
                    returncode=proc.returncode,
                    stdout_tail=stdout_tail,
                    stderr_tail=stderr_tail,
                    error=(
                        f"Custom adapter exited with code {proc.returncode}"
                        + (": " + stderr_tail[:500] if stderr_tail else "")
                    ),
                    failure_category="provider_nonzero",
                    provider_launched=True,
                )

            # ── Parse AdapterOutput ────────────────────────────────
            # Reject oversized output (same 1MB limit as conformance probe)
            MAX_OUTPUT_BYTES = 1_048_576
            stdout_bytes = full_stdout.encode("utf-8")
            if len(stdout_bytes) > MAX_OUTPUT_BYTES:
                return ExecutorResult(
                    success=False,
                    duration_seconds=int(time.monotonic() - start_time),
                    session_id=sid,
                    stdout_tail=stdout_tail,
                    stderr_tail=stderr_tail,
                    error=(
                        f"Custom adapter stdout exceeds {MAX_OUTPUT_BYTES} byte limit "
                        f"({len(stdout_bytes)} bytes)"
                    ),
                    failure_category="post_launch_contract",
                    provider_launched=True,
                )

            # Parse JSON
            try:
                output_dict = json.loads(full_stdout)
            except json.JSONDecodeError:
                return ExecutorResult(
                    success=False,
                    duration_seconds=int(time.monotonic() - start_time),
                    session_id=sid,
                    stdout_tail=stdout_tail,
                    stderr_tail=stderr_tail,
                    error="Custom adapter stdout is not valid JSON",
                    failure_category="post_launch_contract",
                    provider_launched=True,
                )

            if not isinstance(output_dict, dict):
                return ExecutorResult(
                    success=False,
                    duration_seconds=int(time.monotonic() - start_time),
                    session_id=sid,
                    stdout_tail=stdout_tail,
                    stderr_tail=stderr_tail,
                    error=(
                        f"Custom adapter stdout is not a JSON object; "
                        f"got {type(output_dict).__name__}"
                    ),
                    failure_category="post_launch_contract",
                    provider_launched=True,
                )

            # Input-v2 acknowledgement prevents an old wrapper silently ignoring opt-in input.
            if adapter_input.contract_version == 2:
                meta = output_dict.get("adapter_metadata")
                if not isinstance(meta, dict) or type(meta.get("input_contract_version")) is not int or meta.get("input_contract_version") != 2:
                    return ExecutorResult(success=False, duration_seconds=int(time.monotonic() - start_time), session_id=sid, error="Input-v2 adapter did not acknowledge input_contract_version=2", failure_category="post_launch_contract", provider_launched=True)

            # Validate AdapterOutput schema
            try:
                output = AdapterOutput.model_validate(output_dict)
            except Exception as exc:
                return ExecutorResult(
                    success=False,
                    duration_seconds=int(time.monotonic() - start_time),
                    session_id=sid,
                    stdout_tail=stdout_tail,
                    stderr_tail=stderr_tail,
                    error=f"Custom adapter output does not match AdapterOutput contract: {exc}",
                    failure_category="post_launch_contract",
                    provider_launched=True,
                )

            # ── D7B: Verify adapter provenance (Fix 1) ─────────────
            # Reject before mapping/accounting when the adapter's output
            # metadata disagrees with the approved bound adapter.

            # Verify contract version
            if output.adapter_metadata.contract_version != 1:
                return ExecutorResult(
                    success=False,
                    duration_seconds=int(time.monotonic() - start_time),
                    session_id=sid,
                    stdout_tail=stdout_tail,
                    stderr_tail=stderr_tail,
                    error=(
                        f"Custom adapter contract version "
                        f"{output.adapter_metadata.contract_version} "
                        f"not supported; expected 1"
                    ),
                    failure_category="post_launch_contract",
                    provider_launched=True,
                )

            # Verify adapter identity
            if output.adapter_metadata.adapter != self._adapter_entry_id:
                return ExecutorResult(
                    success=False,
                    duration_seconds=int(time.monotonic() - start_time),
                    session_id=sid,
                    stdout_tail=stdout_tail,
                    stderr_tail=stderr_tail,
                    error=(
                        f"Custom adapter identity mismatch: expected "
                        f"{self._adapter_entry_id!r}, got "
                        f"{output.adapter_metadata.adapter!r}"
                    ),
                    failure_category="post_launch_contract",
                    provider_launched=True,
                )

            # Verify adapter version matches approved binding
            if output.adapter_metadata.adapter_version != self._adapter_version:
                return ExecutorResult(
                    success=False,
                    duration_seconds=int(time.monotonic() - start_time),
                    session_id=sid,
                    stdout_tail=stdout_tail,
                    stderr_tail=stderr_tail,
                    error=(
                        f"Custom adapter version mismatch: approved "
                        f"{self._adapter_version!r}, adapter returned "
                        f"{output.adapter_metadata.adapter_version!r}"
                    ),
                    failure_category="post_launch_contract",
                    provider_launched=True,
                )

            # Verify session_id echo (invocation integrity)
            if output.session_id != sid:
                return ExecutorResult(
                    success=False,
                    duration_seconds=int(time.monotonic() - start_time),
                    session_id=sid,
                    stdout_tail=stdout_tail,
                    stderr_tail=stderr_tail,
                    error=(
                        f"Custom adapter session_id mismatch: expected "
                        f"{sid!r}, adapter returned "
                        f"{output.session_id!r}"
                    ),
                    failure_category="post_launch_contract",
                    provider_launched=True,
                )

            # Verify success/returncode consistency
            if output.success and output.returncode is not None and output.returncode != 0:
                return ExecutorResult(
                    success=False,
                    duration_seconds=int(time.monotonic() - start_time),
                    session_id=sid,
                    returncode=output.returncode,
                    stdout_tail=stdout_tail,
                    stderr_tail=stderr_tail,
                    error=(
                        f"Adapter reported success=true but agent subprocess "
                        f"exit code was {output.returncode}"
                    ),
                    failure_category="post_launch_contract",
                    provider_launched=True,
                )
            if not output.success and (output.returncode is None or output.returncode == 0):
                return ExecutorResult(
                    success=False,
                    duration_seconds=int(time.monotonic() - start_time),
                    session_id=sid,
                    returncode=proc.returncode,
                    stdout_tail=stdout_tail,
                    stderr_tail=stderr_tail,
                    error=(
                        f"Adapter reported success=false but subprocess "
                        f"exit code was 0"
                    ),
                    failure_category="post_launch_contract",
                    provider_launched=True,
                )

            # THR-200 PR-1: validate the dormant session outcome before any
            # provider id can reach a caller that might persist it. This is a
            # post-launch contract failure, not a provider stderr classifier.
            session_contract_error: str | None = None
            result_text = output.result.text if output.result is not None else None
            if not resume_session_id and output.session_status in {"resumed", "not_found"}:
                session_contract_error = (
                    f"Adapter reported session_status={output.session_status!r} "
                    "but AdapterInput.session was omitted"
                )
            elif resume_session_id and output.session_status is None:
                session_contract_error = (
                    "AdapterInput.session was supplied but AdapterOutput.session_status "
                    "was omitted"
                )
            elif output.session_status == "not_found" and output.success:
                session_contract_error = (
                    "Adapter reported session_status='not_found' with success=true"
                )
            elif output.session_status == "not_found" and result_text:
                session_contract_error = (
                    "Adapter reported session_status='not_found' with non-empty result.text"
                )
            if session_contract_error is not None:
                return ExecutorResult(
                    success=False,
                    duration_seconds=int(time.monotonic() - start_time),
                    session_id=sid,
                    returncode=output.returncode,
                    stdout_tail=output.stdout_tail or stdout_tail,
                    stderr_tail=output.stderr_tail or stderr_tail,
                    error=session_contract_error,
                    failure_category="post_launch_contract",
                    provider_launched=True,
                )

            # ── Map to ExecutorResult ──────────────────────────────
            token_usage: "TokenUsage | None" = None
            if output.token_usage is not None:
                from runtime.models import TokenUsage
                token_usage = TokenUsage(
                    input_tokens=output.token_usage.input_tokens,
                    output_tokens=output.token_usage.output_tokens,
                    cache_read_tokens=output.token_usage.cache_read_tokens,
                    cache_creation_tokens=output.token_usage.cache_creation_tokens,
                    reasoning_tokens=output.token_usage.reasoning_tokens,
                    model=output.token_usage.model or self._provider,
                    usage_raw_json=output.token_usage.usage_raw_json,
                )

            return ExecutorResult(
                success=output.success,
                duration_seconds=output.duration_seconds,
                session_id=sid,
                returncode=output.returncode,
                stdout_tail=output.stdout_tail or stdout_tail,
                stderr_tail=output.stderr_tail or stderr_tail,
                error=output.error,
                token_usage=token_usage,
                agent_session_id=output.agent_session_id,
                session_status=output.session_status,
                rate_limited=output.rate_limited,
                failure_category=(
                    None if output.success else "provider_nonzero"
                ),
                provider_launched=True,
            )

        # Contained sessions defer the 429 retry to the supervisor (the throttle
        # must not re-communicate a backend-owned process); the uncontained path
        # honors ``throttle_backoff_seconds`` when the caller supplies it.
        backoff = () if running is not None else throttle_backoff_seconds
        from runtime.orchestrator.throttle import get_throttle
        return get_throttle().run(
            self._provider, _launch, on_throttle_event, backoff_seconds=backoff
        )


AgentExecutor = ClaudeExecutor
