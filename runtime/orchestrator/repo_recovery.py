"""Absent-only manage-repo recovery. Never give Git a public destination."""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
import ctypes
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from typing import Callable

from runtime.orchestrator.agent_def import AgentDef
from runtime.orchestrator.context_builder import ContextBuilder
from runtime.orchestrator.executor_registry import get_registry
from runtime.orchestrator.workspace_adapters import (
    ClaudeWorkspaceAdapter, OpencodeWorkspaceAdapter, PersistentWorkspaceSetup,
    _workspace_skills_transaction, canonical_instruction_pair_ok,
)


class RecoveryConflict(Exception):
    """Only fixed, operator-safe diagnostics may cross this boundary."""


@contextmanager
def _filesystem(operation: str):
    try:
        yield
    except OSError as exc:
        raise RecoveryConflict(f"cannot verify {operation} ({type(exc).__name__})") from exc


def _identity(path: Path, *, directory: bool = True) -> tuple[int, int] | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if directory:
        if not stat.S_ISDIR(info.st_mode):
            raise RecoveryConflict(f"{path.name} is redirected or not a directory")
    elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise RecoveryConflict(f"{path.name} is redirected, shared or not a regular file")
    return info.st_dev, info.st_ino


def _pin(stack: ExitStack, path: Path) -> tuple[int, tuple[int, int]]:
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    stack.callback(os.close, descriptor)
    info = os.fstat(descriptor)
    return descriptor, (info.st_dev, info.st_ino)


def _publish(source_dir: int, source: str, dest_dir: int, dest: str) -> None:
    """One claim, including when dest is an empty directory. No rename fallback."""
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "linux":
        call, flag = getattr(libc, "renameat2", None), 1  # RENAME_NOREPLACE
    elif sys.platform == "darwin":
        call, flag = getattr(libc, "renameatx_np", None), 4  # RENAME_EXCL
    else:
        call = None
    if call is None:
        raise RecoveryConflict("exclusive publication unavailable")
    call.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    call.restype = ctypes.c_int
    if call(source_dir, os.fsencode(source), dest_dir, os.fsencode(dest), flag):
        raise OSError(ctypes.get_errno(), "exclusive insertion failed")


class RepoRecovery:
    """Track the first conflict separately from subsequent safe refresh work.

    Operators must keep the workspace, generated paths and (on update) existing
    parent and private staging stable through drain. Checks detect violations,
    they cannot fence moves by outside processes. Public vacancy is never assumed.
    """

    def __init__(self, workspace: Path, key: str):
        self.workspace = workspace
        self.parent = workspace / "repos"
        self.path = self.parent / key
        self.workspace_id = _identity(workspace)
        if self.workspace_id is None:
            raise RecoveryConflict("workspace missing")
        self.check_workspace()
        self.parent_id = _identity(self.parent)
        self.clone_id: tuple[int, int] | None = None
        self.problem = ""
        self.delivery = "no checkout published"
        self.refresh = "refresh skipped"
        self.check_path()

    def check_workspace(self) -> None:
        if (_identity(self.workspace.parent) is None
                or _identity(self.workspace) != self.workspace_id):
            raise RecoveryConflict("workspace changed, writes may have been redirected")

    def check_path(self) -> None:
        self.check_workspace()
        if _identity(self.parent) != self.parent_id:
            raise RecoveryConflict("repos directory appeared, disappeared or changed")
        if self.parent_id is None:
            return
        if self.clone_id is None:
            try:
                self.path.lstat()
            except FileNotFoundError:
                return
            raise RecoveryConflict("checkout path present, even an empty directory blocks recovery")
        if _identity(self.path) != self.clone_id:
            raise RecoveryConflict("published checkout missing or replaced")
        if (_identity(self.path / ".git") != self.git_id
                or _identity(self.path / ".git/config", directory=False) != self.config_id
                or (self.path / ".git/config").read_bytes() != self.config):
            raise RecoveryConflict("published origin could not be verified")

    def observe(self) -> None:
        if self.problem:
            return
        try:
            self.check_path()
        except RecoveryConflict as exc:
            self.problem = str(exc)
        except OSError:
            self.problem = "cannot verify repository path"

    def provision(self, stack: ExitStack, url: str, current: Callable[[], AgentDef]) -> bool:
        """False is reserved for Git's ordinary clone failure or timeout."""
        current()
        whole = self.parent_id is None
        target = self.workspace if whole else self.parent
        with _filesystem("private staging"):
            self.check_path()
            target_fd, target_id = _pin(stack, target)
            if target_id != (self.workspace_id if whole else self.parent_id):
                raise RecoveryConflict("publication directory changed")
            # A separately mounted repos/ requires a private container on
            # that mount. Its immediate children must never look like Git
            # checkouts to repository discovery while cloning or on failure.
            mounted = target_id[0] != self.workspace_id[0]
            if not mounted:
                root = self.workspace
                source_fd, source_id = _pin(stack, root)
                if source_id != self.workspace_id:
                    raise RecoveryConflict("workspace changed")
            else:
                root, source_fd = target, target_fd
            self.check_path()
            stage = Path(tempfile.mkdtemp(prefix=".manage-repo-", dir=root))
            stage_fd, stage_id = _pin(stack, stage)
            clone = stage / self.path.name if whole or mounted else stage
            if whole or mounted:
                self.check_workspace()
                if _identity(stage) != stage_id:
                    raise RecoveryConflict("private staging changed")
                os.mkdir(self.path.name, dir_fd=stage_fd)
            _, clone_id = _pin(stack, clone)

        def check_source() -> None:
            current()
            with _filesystem("private clone location"):
                self.check_path()
                if _identity(stage) != stage_id or _identity(clone) != clone_id:
                    raise RecoveryConflict("private staging changed, writes may have been redirected")

        check_source()
        self.delivery = "private clone incomplete, no publication attempted"
        try:
            subprocess.run(["git", "clone", "--no-local", "--", url, str(clone)], capture_output=True,
                           check=True, timeout=120)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            return False

        self.delivery = "private clone finished, no publication attempted"
        check_source()
        with _filesystem("private clone metadata"):
            git_fd, self.git_id = _pin(stack, clone / ".git")
            config = clone / ".git/config"
            self.config_id = _identity(config, directory=False)
            if self.config_id is None:
                raise RecoveryConflict("private Git metadata missing")
            self.config = config.read_bytes()

        def private_git(*args: str) -> bytes:
            check_source()
            try:
                result = subprocess.run(
                    ["git", "--no-optional-locks", "-C", str(clone), *args],
                    env={**os.environ, "GIT_NO_LAZY_FETCH": "1"}, capture_output=True, timeout=5,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise RecoveryConflict("cannot verify private clone") from exc
            if result.returncode:
                raise RecoveryConflict("cannot verify private clone")
            return result.stdout

        expected = os.fsencode(url) + b"\n"
        origin = ("remote", "get-url", "--all", "origin")
        if (private_git("config", "--local", "--get-all", "remote.origin.url") != expected
                or private_git(*origin) != expected):
            raise RecoveryConflict("private clone origin mismatch")

        # A stale remote HEAD can leave remote refs but no checkout even
        # though clone succeeded. Never guess which branch to materialize.
        self.delivery = "private checkout incomplete, no publication attempted"
        if private_git("for-each-ref", "--count=1", "--format=%(refname)"):
            tips = private_git("rev-parse", "--revs-only", "HEAD^{commit}", "@{upstream}^{commit}").splitlines()
            if len(tips) != 2 or tips[0] != tips[1]:
                raise RecoveryConflict("private branch and upstream could not be verified")
            private_git("-c", "core.fsmonitor=false", "diff", "--quiet", "--no-ext-diff",
                        "--no-textconv", "--ignore-submodules=all", "HEAD", "--")
        check_source()
        self.delivery = "private clone finished, publication uncertain"
        try:
            if mounted:
                _publish(stage_fd, self.path.name, target_fd, self.path.name)
            else:
                _publish(source_fd, stage.name, target_fd, "repos" if whole else self.path.name)
        except FileExistsError as exc:
            self.delivery = "private clone finished, exclusive claim lost"
            raise RecoveryConflict("another entry won the destination") from exc
        except OSError as exc:
            raise RecoveryConflict("exclusive insertion failed") from exc
        self.delivery = "checkout inserted but unverified"
        if whole:
            self.parent_id = stage_id
        self.clone_id = clone_id
        with _filesystem("published checkout"):
            self.check_path()
            # includeIf.gitdir can change the effective URL after the move.
            # Enter the pinned metadata directory, never rediscover a repo
            # through the contested name. Git sees its physical location.
            cwd = (f"/.vol/{self.git_id[0]}/{self.git_id[1]}" if sys.platform == "darwin"
                   else f"/proc/self/fd/{git_fd}")
            if not os.path.samestat(os.stat(cwd), os.fstat(git_fd)):
                raise RecoveryConflict("published Git directory could not be verified")
            try:
                result = subprocess.run(
                    ["git", "--git-dir=.", *origin], cwd=cwd, pass_fds=(git_fd,),
                    capture_output=True, timeout=5,
                )
            except subprocess.TimeoutExpired as exc:
                raise RecoveryConflict("published origin verification timed out") from exc
            self.check_path()
            if result.returncode or result.stdout != expected:
                raise RecoveryConflict("published effective origin could not be verified")
        current()
        self.delivery = "checkout published and verified"
        if mounted:
            # Only this operation's now-empty container. Never recurse,
            # attempt cleanup on a losing claim or touch uncertain residue.
            with _filesystem("empty private staging directory"):
                self.check_path()
                if _identity(stage) != stage_id:
                    raise RecoveryConflict("private staging changed after publication")
                os.rmdir(stage.name, dir_fd=target_fd)
        return True

    def _check_outputs(self, *, require_pair: bool) -> None:
        self.check_workspace()
        try:
            instructions = _identity(self.workspace / "AGENTS.md", directory=False)
            if require_pair:
                if instructions is None or not canonical_instruction_pair_ok(self.workspace):
                    raise RecoveryConflict("required AGENTS.md and CLAUDE.md pair missing or invalid")
            else:
                link = self.workspace / "CLAUDE.md"
                if link.is_symlink():
                    if os.readlink(link) != "AGENTS.md":
                        raise RecoveryConflict("CLAUDE.md redirected")
                else:
                    _identity(link, directory=False)
        except (OSError, RecoveryConflict):
            if require_pair:
                self.refresh = "history and memory refreshed, instructions incomplete"
            raise

        for name in ("task_history.md", "recent_tasks.md"):
            _identity(self.workspace / name, directory=False)
        memory = self.workspace / "memory"
        legacy = self.workspace / "learnings"
        if _identity(memory) is not None:
            # An established store indexes only these entries. Other work,
            # including archive directories, is outside the refresh.
            from runtime.infrastructure.learnings_store import MemoryStore

            _identity(memory / "_index.md", directory=False)
            for entry in MemoryStore(memory)._entry_paths():
                _identity(entry, directory=False)
        elif _identity(legacy) is not None:
            # Migration copies regular files, then removes the entire source.
            for entry in legacy.iterdir():
                _identity(entry, directory=False)
        else:
            _identity(self.workspace / "learnings.md", directory=False)

    def refresh_inputs(self, ctx: ContextBuilder, current: Callable[[], AgentDef]) -> AgentDef:
        """Use existing generators without following repos/ or probing an arrival."""
        with _filesystem("workspace"):
            self.check_workspace()
        with _workspace_skills_transaction(self.workspace):
            agent = current()
            if get_registry().get_profile(agent.executor) is None:
                raise RecoveryConflict("current executor profile unavailable")
            adapter = ctx._adapter(agent.executor)
            provider = adapter.provider_name
            settings = None
            if provider == "claude":
                settings = self.workspace / ".claude/settings.json"
            elif provider == "opencode":
                settings = self.workspace / "opencode.json"
            directories = {}
            settings_id = None

            def check(*, require_pair: bool = False) -> None:
                nonlocal settings_id
                self.observe()
                if current() != agent:
                    raise RecoveryConflict("definition changed during refresh")
                with _filesystem("workspace outputs"):
                    self._check_outputs(require_pair=require_pair)
                    # Detect even a move to another real directory after open.
                    for directory in (self.workspace / "memory", settings.parent if settings else self.workspace):
                        identity = _identity(directory)
                        if directory in directories and identity != directories[directory]:
                            raise RecoveryConflict("generated directory changed, writes may have been redirected")
                        if identity is not None:
                            directories[directory] = identity
                    if settings is not None:
                        actual = _identity(settings, directory=False)
                        if settings_id is not None and actual != settings_id:
                            raise RecoveryConflict("settings changed, writes may have been redirected")
                        settings_id = actual

            check()
            self.refresh = "history and memory refresh incomplete"
            PersistentWorkspaceSetup(ctx._settings).ensure_files(self.workspace, agent.name)
            check()
            self.refresh = "history and memory refreshed, instructions incomplete"
            writer = ctx.write_claude_md if isinstance(adapter, ClaudeWorkspaceAdapter) else ctx.write_agents_md
            writer(self.workspace, agent.name, agent.system_prompt)
            check(require_pair=True)
            self.refresh = "instructions refreshed, provider settings incomplete"
            if isinstance(adapter, ClaudeWorkspaceAdapter):
                adapter.write_settings_json(self.workspace, agent_name=agent.name)
            elif isinstance(adapter, OpencodeWorkspaceAdapter):
                adapter.write_opencode_json(self.workspace, agent_name=agent.name)
            check(require_pair=True)
            if settings is not None and settings_id is None:
                raise RecoveryConflict("provider settings missing after refresh")
            self.refresh = "workspace refresh completed"
            return agent
