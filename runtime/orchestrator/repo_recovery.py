"""Absent-only manage-repo recovery. Never give Git a public destination."""
from __future__ import annotations

from contextlib import ExitStack, contextmanager, nullcontext
import ctypes
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from typing import Callable

from runtime.org_secrets.content import command_scope
from runtime.orchestrator.agent_def import AgentDef
from runtime.orchestrator.repo_git import GitWork, run_git
from runtime.orchestrator.repo_inventory import Inventory, inventory
from runtime.orchestrator.context_builder import ContextBuilder
from runtime.orchestrator.executor_registry import get_registry
from runtime.orchestrator.workspace_adapters import (
    ClaudeWorkspaceAdapter, OpencodeWorkspaceAdapter, PersistentWorkspaceSetup,
    _workspace_skills_transaction, canonical_instruction_pair_ok, build_settings_json, bash_allow_prefixes_for_agent,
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
        self.git_id: tuple[int, int] | None = None
        self.work = GitWork(None)
        self.binding_changed = False
        self.attempts = 0
        self.private_error: RecoveryConflict | None = None
        self.interference = ""
        self.residue: Inventory | None = None
        self.outputs: dict[Path, tuple] = {}
        self.problem = ""
        self.delivery = "no checkout published"
        self._refresh = "refresh skipped"
        self._settings_progress = ""
        self.check_path()

    @property
    def refresh(self) -> str:
        return ", ".join(filter(None, (self._refresh, self._settings_progress)))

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
        self._check_metadata(self.path, "published")

    def _check_metadata(self, clone: Path, location: str) -> None:
        config = clone / ".git/config"
        if (_identity(clone / ".git") != self.git_id
                or _identity(config, directory=False) != self.config_id
                or config.read_bytes() != self.config):
            raise RecoveryConflict(f"{location} origin could not be verified")

    def _private_refusal(self, reason: str) -> RecoveryConflict:
        self.private_error = RecoveryConflict(reason)
        return self.private_error

    def observe(self) -> None:
        try:
            self.check_path()
            if self.private_error is not None:
                if (_identity(self.stage) != self.stage_id or _identity(self.clone) != self.private_id
                        or self.residue is None or self.residue != inventory(self.stage_fd)):
                    raise RecoveryConflict("private residue changed or unverified")
                self._check_metadata(self.clone, "private")
        except (RecoveryConflict, OSError, ValueError, RecursionError) as exc:
            reason = str(exc) if isinstance(exc, RecoveryConflict) else "cannot verify repository path"
            self.interference = self.interference or reason
            self.problem = self.problem or reason

    def eligible(self) -> bool:
        return (self.private_error is not None and not self.interference
                and self.residue is not None and self.work.complete()
                and not self.binding_changed and self.attempts == 0)

    def _claim_target(self, directory: int) -> int:
        """Count entry into either exclusive claim, including a denied rename."""
        self.attempts += 1
        return directory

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
                if self.git_id is not None:
                    self._check_metadata(clone, "private")

        self.stage, self.stage_fd, self.stage_id = stage, stage_fd, stage_id
        self.clone, self.private_id = clone, clone_id
        check_source()
        self.delivery = "private clone incomplete, no publication attempted"
        try:
            run_git(["git", "clone", "--no-local", "--", url, str(clone)], work=self.work,
                    check=True, timeout=120, stage_fd=stage_fd)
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

        self.residue = self.work.residue

        def _check_index_flags(clone: Path, *, require_empty: bool = False) -> None:
            command = ["git", "--no-optional-locks", "-C", str(clone), "-c", "core.fsmonitor=false",
                       "ls-files", "--cached", "-v", "-z"]
            try:
                result = run_git(command, work=self.work, index=True, empty=require_empty,
                                 env={**os.environ, "GIT_NO_LAZY_FETCH": "1"}, timeout=5)
            except subprocess.TimeoutExpired as exc:
                raise self._private_refusal("private index inspection timed out") from exc
            except OSError as exc:
                raise RecoveryConflict("cannot verify private index") from exc
            if result.problem:
                raise self._private_refusal(result.problem)
            if result.truncated or result.returncode:
                raise self._private_refusal("cannot verify private index")

        def private_git(*args: str, reject_diagnostics: bool = False) -> bytes:
            check_source()
            try:
                result = run_git(
                    ["git", "--no-optional-locks", "-C", str(clone), *args],
                    env={**os.environ, "GIT_NO_LAZY_FETCH": "1"}, work=self.work, timeout=5,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise self._private_refusal("cannot verify private clone") from exc
            if result.returncode or (reject_diagnostics and result.stderr):
                raise self._private_refusal("cannot verify private clone")
            return result.stdout

        expected = os.fsencode(url) + b"\n"
        origin = ("remote", "get-url", "--all", "origin")
        if (private_git("config", "--local", "--get-all", "remote.origin.url") != expected
                or private_git(*origin) != expected):
            raise self._private_refusal("private clone origin mismatch")

        def verify_private_checkout() -> None:
            # HEAD alone can carry a commit, even with no named refs.
            if not private_git("for-each-ref", "--count=1", "--format=%(refname)", reject_diagnostics=True):
                ref = private_git("symbolic-ref", "--quiet", "--no-recurse", "HEAD", reject_diagnostics=True)
                branch = ref.removeprefix(b"refs/heads/").removesuffix(b"\n")
                if not branch or ref != b"refs/heads/" + branch + b"\n":
                    raise self._private_refusal("cannot verify private symbolic branch")
                check_source()
                _check_index_flags(clone, require_empty=True)
                # With an empty index and no untracked scan only headers are
                # expected. Git can configure an upstream even before commit 1.
                status = private_git("-c", "core.fsmonitor=false", "status", "--porcelain=v2", "--branch",
                                     "-z", "--untracked-files=no", reject_diagnostics=True)
                initial = b"# branch.oid (initial)\0# branch.head " + branch + b"\0"
                if status not in (initial, initial + b"# branch.upstream origin/" + branch + b"\0"):
                    raise self._private_refusal("cannot verify private unborn branch")
                return
            tips = private_git("rev-parse", "--revs-only", "HEAD^{commit}", "@{upstream}^{commit}").splitlines()
            if len(tips) != 2 or tips[0] != tips[1]:
                raise self._private_refusal("private branch and upstream could not be verified")
            private_git("-c", "core.fsmonitor=false", "diff", "--quiet", "--no-ext-diff",
                        "--no-textconv", "--ignore-submodules=all", "HEAD", "--")
            check_source()
            _check_index_flags(clone)

        self.delivery = "private checkout incomplete, no publication attempted"
        verify_private_checkout()
        check_source()
        self.delivery = "private clone finished, publication uncertain"
        try:
            if mounted:
                _publish(stage_fd, self.path.name, self._claim_target(target_fd), self.path.name)
            else:
                _publish(source_fd, stage.name, self._claim_target(target_fd), "repos" if whole else self.path.name)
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
                result = run_git(
                    ["git", "--git-dir=.", *origin], cwd=cwd, pass_fds=(git_fd,),
                    work=self.work, timeout=5,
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
                self._refresh = "history and memory refreshed, instructions incomplete"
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

    def _verify_file(self, path: Path, expected: bytes) -> None:
        identity = _identity(path, directory=False)
        if identity is None:
            raise RecoveryConflict("generated file missing")
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as source:
            info = os.fstat(source.fileno())
            if ((info.st_dev, info.st_ino) != identity or not stat.S_ISREG(info.st_mode)
                    or info.st_nlink != 1 or source.read(len(expected) + 1) != expected):
                raise RecoveryConflict("generated file contents changed")
            stamp = (identity, info.st_mode, info.st_ctime_ns, info.st_mtime_ns, expected)
            if self.outputs.setdefault(path, stamp) != stamp:
                raise RecoveryConflict("generated file changed after write")

    def verify_refresh(self) -> None:
        self._check_outputs(require_pair=True)
        for path, stamp in self.outputs.items():
            if _identity(path.parent) != self.output_dirs[path.parent]:
                raise RecoveryConflict("generated directory changed")
            self._verify_file(path, stamp[-1])
        link = (self.workspace / "CLAUDE.md").lstat()
        if (link.st_dev, link.st_ino, link.st_ctime_ns) != self.link_stamp:
            raise RecoveryConflict("instruction link replaced")

    def verify_private(self) -> str:
        if not self.eligible() or self.refresh != "workspace refresh completed" or not self.outputs:
            raise RecoveryConflict("private verification incomplete")
        self.check_path()
        self.verify_refresh()
        with ExitStack() as stack:
            fd, identity = _pin(stack, self.stage)
            if identity != self.stage_id or inventory(fd) != self.residue:
                raise RecoveryConflict("private residue changed")
        return self.residue.digest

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

            self._settings_progress = ("provider settings skipped" if settings is not None
                                       else "provider settings not applicable")
            check()
            proving = self.eligible()
            history = self.workspace / "task_history.md"
            if proving:
                prior = history if history.exists() else self.workspace / "recent_tasks.md"
                expected_history = (prior.read_bytes() if prior.exists() else
                                    f"# Task History: {agent.name}\n\n".encode())
            self._refresh = "history and memory refresh incomplete"
            # MemoryStore renders a timestamp. Share its command clock for
            # the verification read, including callers outside HTTP middleware.
            with command_scope() if proving else nullcontext():
                PersistentWorkspaceSetup(ctx._settings).ensure_files(self.workspace, agent.name)
                check()
                if proving:
                    self._verify_file(history, expected_history)
                    memory = self.workspace / "memory"
                    if memory.exists():
                        from runtime.infrastructure.learnings_store import MemoryStore

                        store = MemoryStore(memory)
                        summaries = [s for s in store.list_entries(for_write=True) if s.lifecycle != "evicted"]
                        self._verify_file(memory / "_index.md", store._index_content(summaries).encode())
                    elif not (self.workspace / "learnings.md").is_file():
                        raise RecoveryConflict("memory missing after refresh")
            self._refresh = "history and memory refreshed, instructions incomplete"
            writer = ctx.write_claude_md if isinstance(adapter, ClaudeWorkspaceAdapter) else ctx.write_agents_md
            writer(self.workspace, agent.name, agent.system_prompt)
            check(require_pair=True)
            if proving:
                render = (ctx._claude.render_claude_md if isinstance(adapter, ClaudeWorkspaceAdapter)
                          else ctx._codex.render_agents_md)
                self._verify_file(self.workspace / "AGENTS.md",
                                  render(self.workspace, agent.name, agent.system_prompt).encode())
                link = (self.workspace / "CLAUDE.md").lstat()
                self.link_stamp = (link.st_dev, link.st_ino, link.st_ctime_ns)
            self._refresh = "instructions refreshed"
            if isinstance(adapter, ClaudeWorkspaceAdapter):
                adapter.write_settings_json(self.workspace, agent_name=agent.name)
            elif isinstance(adapter, OpencodeWorkspaceAdapter):
                adapter.write_opencode_json(self.workspace, agent_name=agent.name)
            if settings is not None:
                self._settings_progress = "provider settings write returned, final verification incomplete"
            check(require_pair=True)
            if settings is not None and settings_id is None:
                raise RecoveryConflict("provider settings missing after refresh")
            if proving:
                if settings is not None:
                    if provider == "claude":
                        expected = build_settings_json(ctx._paths, [], agent_name=agent.name)
                    else:
                        prefixes = bash_allow_prefixes_for_agent(ctx._paths, agent.name)
                        rules = {"*": "deny", **{f"{prefix} *": "allow" for prefix in prefixes}}
                        expected = {"$schema": "https://opencode.ai/config.json", "permission": {"bash": rules}}
                    self._verify_file(settings, (json.dumps(expected, indent=2) + "\n").encode())
                self.output_dirs = {path.parent: _identity(path.parent) for path in self.outputs}
                self.verify_refresh()
            self._settings_progress = ""
            self._refresh = "workspace refresh completed"
            return agent
