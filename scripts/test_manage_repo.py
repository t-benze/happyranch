"""Focused manage-repo HTTP/CLI and Git regressions, outside retired units."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, closing, nullcontext, redirect_stderr, redirect_stdout
from dataclasses import replace
import hashlib
import io
from itertools import product
import json
import os
from pathlib import Path
import select
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import FastAPI
import httpx

from cli.commands import agents as cli_agents
from cli.main import build_parser
from runtime.config import Settings
from runtime.daemon import paths as daemon_paths
from runtime.daemon.routes import agents
from runtime.identities import registry
from runtime.orchestrator import executor_registry, repo_recovery as recovery
from runtime.orchestrator._paths import OrgPaths
from runtime.orchestrator.agent_def import AgentDef, parse_agent_file, render_agent_text
from runtime.orchestrator.context_builder import ContextBuilder
from runtime.orchestrator.producer_move import owner_for
from runtime.org_secrets import content as secret_content
from runtime.org_secrets.matching import Snapshot
from runtime.org_secrets.names import SecretError
from scripts.test_agent_retirement import HEADERS, fixture


def git(root: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(root), *args], check=True,
                            capture_output=True, text=True, timeout=10)
    return result.stdout.strip()


def isolated(root):
    return patch.dict(os.environ, {
        "HOME": str(root), "PATH": os.environ["PATH"], "TMPDIR": str(root),
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_ALLOW_PROTOCOL": "file",
        "GIT_TERMINAL_PROMPT": "0", "GIT_AUTHOR_NAME": "Synthetic", "GIT_COMMITTER_NAME": "Synthetic",
        "GIT_AUTHOR_EMAIL": "test@example.invalid", "GIT_COMMITTER_EMAIL": "test@example.invalid",
        "HAPPYRANCH_CANONICAL_STORE_ROOT": str(root / "store"),
    }, clear=True)


class RecoveryTests(unittest.IsolatedAsyncioTestCase):
    route = "/api/v1/orgs/alpha/agents/worker/repos"

    @asynccontextmanager
    async def recovery(self, parent=True, peer=True):
        with tempfile.TemporaryDirectory() as scratch, isolated(Path(scratch)), patch.object(
            executor_registry, "_registry", executor_registry.ExecutorRegistry()
        ):
            self.root = Path(scratch)
            self.new = self.root / "new"
            self.new.mkdir()
            git(self.new, "init", "-b", "main")
            (self.new / "file").write_text("new payload")
            git(self.new, "add", "file")
            git(self.new, "commit", "-m", "new")
            self.tip = git(self.new, "rev-parse", "HEAD")
            async with fixture(self.root / "private") as (org, client):
                self.org, self.client = org, client
                self.assertIsNotNone(org._profile_coordinator)
                del client.headers["authorization"]
                self.assertNotIn("authorization", client.headers)
                self.owner = owner_for(org.db)
                self.canonical = org.root / "org/agents/worker.md"
                self.workspace = org.root / "workspaces/worker"
                self.parent = self.workspace / "repos"
                self.path = self.parent / "sample"
                self.pair = self.workspace / "AGENTS.md"
                self.settings = self.workspace / ".claude/settings.json"
                self.settings.parent.mkdir()
                self.settings.write_text("stale")
                self.pair.write_text("stale")
                self.peer = {"peer": str(self.root / "peer")} if peer else {}
                self.before = replace(parse_agent_file(self.canonical), repos={
                    "sample": str(self.root / "offline"), **self.peer
                }, system_prompt="Original prompt", allow_rules=("echo",))
                self.canonical.write_text(render_agent_text(self.before))
                self.before = parse_agent_file(self.canonical)
                if parent:
                    self.parent.mkdir()
                    if peer:
                        (self.parent / "peer").mkdir()
                        (self.parent / "peer/work").write_text("unsaved")
                self.dispositions, self.calls = [], []
                naming, run = agents.naming_writer, subprocess.run

                def observe(org, interval):
                    self.dispositions.append(interval.native_disposition)
                    self.live(interval.native_disposition.writer_id)
                    return naming(org, interval)

                def record(argv, *args, **kwargs):
                    if argv[0] == "git":
                        self.calls.append(tuple(argv))
                    return run(argv, *args, **kwargs)

                with patch.object(agents, "naming_writer", observe), patch.object(subprocess, "run", record):
                    yield
                if parent and peer and self.parent.is_dir() and not self.parent.is_symlink():
                    self.assertTrue((self.parent / "peer/work").read_text().startswith("unsaved"))

    def history(self, key):
        with closing(sqlite3.connect(self.org.root / "happyranch.db")) as db:
            rows = db.execute(
                "SELECT action, agent, payload FROM audit_log WHERE task_id=? ORDER BY id",
                (f"config:team-move-writer:{key}",),
            ).fetchall()
        states = []
        for action, actor, raw in rows:
            self.assertEqual((action, actor), ("team_move_native_writer", "native_writer"))
            data = json.loads(raw)
            states.append(data.pop("state"))
            self.assertEqual(data, dict(version=1, writer_id=key, org_slug="alpha",
                                        publisher="manage_repo", agents=["worker"], teams=["retiring"]))
        return states

    def live(self, key):
        with self.org.db._lock:
            self.assertEqual(self.owner.writers[key], dict(owner_id=key, publisher="manage_repo",
                                                           agents=("worker",), teams=("retiring",)))
        self.assertEqual(self.history(key), ["active"])

    def terminal(self, state, index=-1):
        disposition = self.dispositions[index]
        key = disposition.writer_id
        self.assertEqual(self.history(key), ["active", state])
        with self.org.db._lock:
            self.assertNotIn(key, self.owner.writers)
        return disposition

    def payload(self, action):
        body = {"action": action, "repo_name": "sample"}
        if action != "remove":
            body["url"] = str(self.new)
        return body

    async def post(self, action):
        return await self.client.post(self.route, json=self.payload(action), headers=HEADERS)

    async def cli(self, action, file, status, *, loss=False):
        body = self.payload(action)
        argv = ["manage-repo", "--org", "alpha"]
        if file:
            path = self.root / "payload.json"
            path.write_text(json.dumps({"agent": "worker", **body}))
            argv.extend(["--from-file", str(path)])
        else:
            argv.extend([action, "--agent", "worker", "--repo-name", "sample"])
            if action != "remove":
                argv.extend(["--url", str(self.new)])
        loop = asyncio.get_running_loop()
        sent, wire = [], []
        server_stdout, server_stderr = sys.stdout, sys.stderr

        def send(request):
            sent.append((request.method, request.url.path, json.loads(request.content)))
            self.assertTrue(request.headers.get("authorization") == HEADERS["Authorization"])
            # The synchronous CLI is blocked here. Keep ASGI server logging
            # and asyncio diagnostics on the original streams, as over HTTP.
            with redirect_stdout(server_stdout), redirect_stderr(server_stderr):
                response = asyncio.run_coroutine_threadsafe(self.client.request(
                    request.method, request.url.raw_path.decode(), headers=request.headers, content=request.content,
                ), loop).result(timeout=15)
            wire.append(response)
            if loss:
                raise httpx.ReadError("synthetic response loss")
            return httpx.Response(response.status_code, content=response.content)

        def invoke():
            stdout, stderr, code = io.StringIO(), io.StringIO(), 0
            with cli_agents.OpcClient("http://synthetic.test", daemon_paths.read_token()) as cli, \
                    patch.object(cli._client, "_transport", httpx.MockTransport(send)), \
                    patch.object(cli_agents.OpcClient, "from_env", return_value=cli), \
                    redirect_stdout(stdout), redirect_stderr(stderr):
                args = build_parser().parse_args(argv)
                try:
                    args.func(args)
                except SystemExit as exc:
                    code = exc.code
                except httpx.ReadError:
                    if not loss:
                        raise
                    code = None
            return code, stdout.getvalue(), stderr.getvalue()

        code, out, err = await asyncio.to_thread(invoke)
        self.assertEqual(sent, [("POST", self.route, body)])
        response, = wire
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(err, "")
        if loss:
            self.assertEqual((code, out), (None, ""))
        elif status == 200:
            self.assertEqual(response.json(), {"ok": True})
            self.assertEqual((code, out), (0, f"ok: {action} sample\n"))
        else:
            self.assertEqual(code, 1)
            self.assertIn(str(status), out)
            self.assertIn(response.text, out)
            if status == 409:
                self.assertEqual(out, f"Error (409): {response.text}\n")
            if status == 500:
                self.assertIn("uncertain", out)
                self.assertIn("read-only", out)
            self.assertNotIn("ok:", out)
        return response

    def saved(self, action):
        expected = dict(self.peer)
        if action != "remove":
            expected["sample"] = str(self.new)
        self.assertEqual(parse_agent_file(self.canonical), replace(self.before, repos=expected))

    def refreshed(self, prompt="Original prompt", provider="claude"):
        self.assertFalse(self.pair.is_symlink())
        text = self.pair.read_text()
        self.assertIn(prompt, text)
        self.assertIn("org/agents/worker.md", text)
        self.assertEqual(os.readlink(self.workspace / "CLAUDE.md"), "AGENTS.md")
        self.assertIn(".claude/skills" if provider == "claude" else ".agents/skills", text)
        if provider == "claude":
            data = json.loads(self.settings.read_text())
            self.assertIn("Bash(echo:*)", data["permissions"]["allow"])
            self.assertEqual(data["hooks"], {})
        else:
            self.assertEqual(self.settings.read_text(), "stale")

    async def test_absent_delivery(self):
        for action, parent, file in product(("remove", "update"), (True, False), (True, False)):
            with self.subTest(action=action, parent=parent, file=file):
                async with self.recovery(parent, peer=file):
                    await self.cli(action, file, 200)
                    self.saved(action)
                    self.refreshed()
                    self.assertFalse(self.terminal("settled").uncertain)
                    if action == "remove":
                        self.assertEqual(self.calls, [])
                        self.assertEqual(self.parent.exists(), parent)
                        self.assertFalse(self.path.exists())
                    else:
                        clones = [c for c in self.calls if "clone" in c]
                        self.assertEqual(len(clones), 1)
                        self.assertNotEqual(Path(clones[0][-1]), self.path)
                        self.assertNotIn("pull", [arg for c in self.calls for arg in c])
                        self.assertEqual(git(self.path, "remote", "get-url", "origin"), str(self.new))
                        self.assertEqual(git(self.path, "branch", "--show-current"), "main")
                        self.assertEqual(git(self.path, "rev-parse", "--abbrev-ref", "@{u}"), "origin/main")
                        self.assertEqual(git(self.path, "rev-parse", "HEAD"), self.tip)
                        self.assertEqual((self.path / "file").read_text(), "new payload")

    async def test_final_origin(self) -> None:
        for parent, file, cut in product((True, False), (True, False),
                                         ("rewrite", "invalid", "before", "after", "work")):
            with self.subTest(parent=parent, file=file, cut=cut):
                async with self.recovery(parent):
                    alternate = self.root / "other"
                    displaced = self.root / "displaced"
                    include = self.root / "final.inc"
                    config = self.root / "global"
                    if cut in ("rewrite", "invalid"):
                        config.write_text(f'[includeIf "gitdir:{self.path}/.git"]\n path = {include}\n')
                        include.write_text(f'[url "{alternate}"]\n insteadOf = {self.new}\n'
                                           if cut == "rewrite" else "[broken\n")
                        os.environ["GIT_CONFIG_GLOBAL"] = str(config)
                    run = subprocess.run
                    origins, inserted = [], []

                    def substitute() -> None:
                        self.path.rename(displaced)
                        shutil.copytree(displaced, self.path, symlinks=True)
                        other = self.path / ".git/config"
                        other.write_text(other.read_text().replace(str(self.new), str(alternate)))
                        (self.path / "file").write_text("competitor")

                    def probe(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess:
                        if "get-url" not in argv:
                            return run(argv, **kwargs)
                        final = self.path.exists()
                        if final:
                            self.saved("update")
                            inserted.append(self.path.stat().st_ino)
                            if cut == "before":
                                self.outsider(substitute)
                            elif cut == "work":
                                self.outsider(lambda: (self.path / "file").write_text("unsaved edit"))
                        result = run(argv, **kwargs)
                        origins.append((final, result.returncode, result.stdout.strip()))
                        if final and cut == "after":
                            self.outsider(substitute)
                        return result

                    with patch.object(subprocess, "run", probe):
                        response = await self.cli("update", file, 200 if cut == "work" else 409)
                    self.saved("update")
                    self.refreshed()
                    self.assertEqual(len([c for c in self.calls if "clone" in c]), 1)
                    self.assertFalse(any("fetch" in c or "pull" in c or str(self.path) in c for c in self.calls))
                    self.assertEqual(len(origins), 2, origins)
                    stage, final = origins
                    self.assertEqual(stage, (False, 0, os.fsencode(self.new)))
                    if cut == "invalid":
                        self.assertTrue(final[0])
                        self.assertNotEqual(final[1], 0)
                    else:
                        self.assertEqual(final, (True, 0, os.fsencode(alternate if cut == "rewrite" else self.new)))
                    original = displaced if cut in ("before", "after") else self.path
                    self.assertEqual(inserted, [original.stat().st_ino])
                    self.assertIn(f"url = {self.new}", (original / ".git/config").read_text())
                    self.assertEqual((original / "file").read_text(), "unsaved edit" if cut == "work" else "new payload")
                    if original == displaced:
                        self.assertNotEqual(self.path.stat().st_ino, inserted[0])
                        self.assertIn(f"url = {alternate}", (self.path / ".git/config").read_text())
                        self.assertEqual((self.path / "file").read_text(), "competitor")
                    if cut == "work":
                        self.assertFalse(self.terminal("settled").uncertain)
                    else:
                        for text in ("WAS saved", "inserted but unverified", "refresh completed", "read-only"):
                            self.assertIn(text, response.text)
                        self.assertTrue(self.terminal("unknown").uncertain)

    async def test_private_checkout(self) -> None:
        kinds = ("stale", "empty", "trunk", "missing", "sparse", "ignoreStat", "detached", "detached-sparse")
        cases = list(product((True, False), (True, False), kinds))
        cases.extend([(True, True, "unborn-index"), (False, False, "broken-index")])
        for parent, file, kind in cases:
            with self.subTest(parent=parent, file=file, kind=kind):
                async with self.recovery(parent):
                    peer = self.parent / "peer/work"
                    if parent:
                        original = self.parent.stat(), peer.stat(), peer.read_bytes()
                    displaced = self.root / "displaced"
                    detached = kind in ("detached", "detached-sparse")
                    unborn = kind in ("empty", "unborn-index", "broken-index")
                    if kind == "stale":
                        git(self.new, "symbolic-ref", "HEAD", "refs/heads/gone")
                    elif unborn:
                        self.new = self.root / "empty.git"
                        git(self.root, "init", "--bare", "-b", "main", str(self.new))
                    elif detached:
                        source, self.new = self.new, self.root / "detached.git"
                        git(self.root, "init", "--bare", str(self.new))
                        git(self.new, "fetch", "--no-tags", str(source), self.tip)
                        git(self.new, "update-ref", "--no-deref", "HEAD", self.tip)
                        self.assertEqual(git(self.root, "ls-remote", str(self.new)), f"{self.tip}\tHEAD")
                        self.assertEqual(git(self.new, "for-each-ref"), "")
                        self.assertEqual(git(self.new, "show", "HEAD:file"), "new payload")
                    elif kind == "trunk":
                        git(self.new, "branch", "-m", "trunk")
                    if kind in ("sparse", "detached-sparse", "ignoreStat"):
                        config = self.root / "global"
                        if kind != "ignoreStat":
                            template = self.root / "template"
                            (template / "info").mkdir(parents=True)
                            (template / "info/sparse-checkout").write_text("/unrelated\n")
                            config.write_text("[core]\n sparseCheckout = true\n sparseCheckoutCone = false\n"
                                              f'[init]\n templateDir = "{template}"\n')
                        else:
                            config.write_text("[core]\n ignoreStat = true\n")
                        os.environ["GIT_CONFIG_GLOBAL"] = str(config)
                    self.calls.clear()
                    run, stages = subprocess.run, []

                    def check_detached(path: Path) -> None:
                        self.assertEqual(git(path, "for-each-ref"), "")
                        self.assertEqual(git(path, "branch", "--show-current"), "")
                        self.assertEqual(git(path, "rev-parse", "HEAD"), self.tip)
                        self.assertEqual(git(path, "show", "HEAD:file"), "new payload")
                        with self.assertRaises(subprocess.CalledProcessError):
                            git(path, "rev-parse", "--verify", "@{upstream}")
                        sparse = kind == "detached-sparse"
                        self.assertEqual(git(path, "--no-optional-locks", "ls-files", "-v", "-z"),
                                         "S file\0" if sparse else "H file\0")
                        if sparse:
                            self.assertEqual(list(path.iterdir()), [path / ".git"])
                        else:
                            self.assertEqual((path / "file").read_text(), "new payload")

                    def clone(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess:
                        result = run(argv, **kwargs)
                        if "clone" in argv:
                            self.saved("update")
                            self.live(self.dispositions[0].writer_id)
                            self.assertEqual(result.returncode, 0)
                            private = Path(argv[-1])
                            stages.append((private, private.stat(), (private / ".git").stat()))
                            self.assertFalse(os.path.lexists(self.path))
                            self.assertEqual(os.path.lexists(self.parent), parent)
                            if detached:
                                check_detached(private)
                            if unborn:
                                self.assertEqual(git(private, "for-each-ref"), "")
                                self.assertTrue(git(private, "symbolic-ref", "HEAD").startswith("refs/heads/"))
                                self.assertEqual(git(private, "ls-files", "-z"), "")
                                if kind == "unborn-index":
                                    (private / "file").write_text("staged")
                                    git(private, "add", "file")
                                    self.assertEqual(git(private, "ls-files", "-v", "-z"), "H file\0")
                                elif kind == "broken-index":
                                    (private / ".git/index").write_bytes(b"truncated")
                                    with self.assertRaises(subprocess.CalledProcessError):
                                        git(private, "ls-files", "-z")
                            if kind in ("missing", "ignoreStat"):
                                self.assertEqual((private / "file").read_text(), "new payload")
                                self.outsider(lambda: (private / "file").rename(displaced))
                            if kind in ("sparse", "ignoreStat"):
                                self.assertFalse(os.path.lexists(private / "file"))
                                self.assertEqual(git(private, "--no-optional-locks", "ls-files", "-v", "-z"),
                                                 "S file\0" if kind == "sparse" else "h file\0")
                                self.assertEqual(git(private, "rev-parse", "HEAD"), self.tip)
                                self.assertEqual(git(private, "rev-parse", "@{upstream}"), self.tip)
                                self.assertEqual(git(private, "show", "HEAD:file"), "new payload")
                                git(private, "--no-optional-locks", "-c", "core.fsmonitor=false",
                                    "diff", "--quiet", "HEAD", "--")
                        return result

                    incomplete = kind not in ("empty", "trunk")
                    with patch.object(subprocess, "run", clone), \
                            patch.object(recovery, "_publish", wraps=recovery._publish) as publish:
                        response = await self.cli("update", file, 409 if incomplete else 200)
                    self.saved("update")
                    self.refreshed()
                    self.assertIn("# Task History: worker", (self.workspace / "task_history.md").read_text())
                    self.assertIn("# Memory Index", (self.workspace / "memory/_index.md").read_text())
                    self.assertEqual(len(self.dispositions), 1)
                    (private, identity, metadata), = stages
                    actual = private if incomplete else self.path
                    self.assertTrue(os.path.samestat(actual.stat(), identity))
                    self.assertTrue(os.path.samestat((actual / ".git").stat(), metadata))
                    self.assertEqual(git(actual, "remote", "get-url", "origin"), str(self.new))
                    if parent:
                        self.assertTrue(os.path.samestat(self.parent.stat(), original[0]))
                        self.assertTrue(os.path.samestat(peer.stat(), original[1]))
                        self.assertEqual(peer.read_bytes(), original[2])
                    if incomplete:
                        publish.assert_not_called()
                        self.assertFalse(os.path.lexists(self.path))
                        self.assertEqual(os.path.lexists(self.parent), parent)
                        if detached:
                            check_detached(private)
                        elif unborn:
                            self.assertIn("index", response.json()["detail"])
                            if kind == "unborn-index":
                                self.assertEqual(git(private, "show", ":file"), "staged")
                            else:
                                self.assertEqual((private / ".git/index").read_bytes(), b"truncated")
                        else:
                            self.assertEqual(git(private, "rev-parse", "origin/main"), self.tip)
                            self.assertFalse(os.path.lexists(private / "file"))
                            if kind == "stale":
                                self.assertEqual(git(private, "for-each-ref", "refs/heads"), "")
                            elif kind == "sparse":
                                self.assertFalse(os.path.lexists(displaced))
                            else:
                                self.assertEqual(displaced.read_text(), "new payload")
                        if kind in ("sparse", "ignoreStat"):
                            self.assertEqual(git(private, "ls-files", "-v", "-z"),
                                             "S file\0" if kind == "sparse" else "h file\0")
                            self.assertIn("index", response.json()["detail"])
                        for text in ("WAS saved", "checkout incomplete", "no publication attempted",
                                     "refresh completed", "org/agents/worker.md", str(self.path), "read-only"):
                            self.assertIn(text, response.json()["detail"])
                        self.assertTrue(self.terminal("unknown").uncertain)
                    else:
                        publish.assert_called_once()
                        self.assertFalse(self.terminal("settled").uncertain)
                        if kind == "empty":
                            self.assertEqual(git(actual, "for-each-ref"), "")
                            self.assertTrue(git(actual, "symbolic-ref", "HEAD").startswith("refs/heads/"))
                            self.assertEqual(git(actual, "rev-parse", "--revs-only", "HEAD"), "")
                            self.assertEqual(git(actual, "ls-files", "-z"), "")
                            self.assertEqual(list(actual.iterdir()), [actual / ".git"])
                        else:
                            self.assertEqual(git(actual, "branch", "--show-current"), "trunk")
                            self.assertEqual(git(actual, "rev-parse", "--abbrev-ref", "@{u}"), "origin/trunk")
                            self.assertEqual(git(actual, "rev-parse", "HEAD"), self.tip)
                            self.assertEqual((actual / "file").read_text(), "new payload")

    async def test_occupied_delivery(self):
        for action, file in product(("remove", "update"), (True, False)):
            with self.subTest(action=action, file=file):
                async with self.recovery():
                    self.path.mkdir()
                    before = self.canonical.stat().st_ino, self.canonical.read_bytes(), self.path.stat().st_ino
                    response = await self.cli(action, file, 409)
                    self.assertIn(str(self.path), response.text)
                    self.assertIn("inspect", response.text.lower())
                    self.assertIn("unchanged", response.text)
                    self.assertEqual(before, (self.canonical.stat().st_ino, self.canonical.read_bytes(), self.path.stat().st_ino))
                    self.assertEqual(self.calls, [])
                    self.assertEqual(self.settings.read_text(), "stale")
                    self.assertEqual(self.pair.read_text(), "stale")
                    self.assertFalse(self.terminal("settled").uncertain)

    @staticmethod
    def outsider(change):
        # A blocked event loop cannot schedule a peer coroutine at a sync cut.
        with ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(change).result(timeout=10)

    async def test_final_lookup(self):
        for action, fault in product(("remove", "update"), ("parent", "leaf", "empty", "clean")):
            with self.subTest(action=action, fault=fault):
                async with self.recovery():
                    original = (self.canonical.stat().st_ino, self.canonical.read_bytes())
                    authority = self.org.workflow_authority
                    fence, lstat = authority._fence_under_lease, Path.lstat
                    events = []
                    denied = self.parent if fault == "parent" else self.path

                    def fenced(**kwargs):
                        result = fence(**kwargs)
                        events.append("fenced")
                        if fault == "empty":
                            self.outsider(self.path.mkdir)
                        elif fault == "clean":
                            self.outsider(lambda: git(self.parent, "clone", str(self.new), "sample"))
                        self.calls.clear()
                        return result

                    def lookup(path, *args, **kwargs):
                        if path == denied and events == ["fenced"]:
                            events.append(fault)
                            if fault in ("parent", "leaf"):
                                raise PermissionError("synthetic lookup denial")
                        return lstat(path, *args, **kwargs)

                    with patch.object(authority, "_fence_under_lease", fenced), patch.object(Path, "lstat", lookup), \
                            patch.object(tempfile, "mkstemp", wraps=tempfile.mkstemp) as temp, \
                            patch.object(os, "replace", wraps=os.replace) as replace_file:
                        response = await self.post(action)
                    self.assertEqual(events, ["fenced", fault])
                    self.assertEqual(response.status_code, 409, response.text)
                    self.assertIn(str(self.path), response.text)
                    self.assertIn("unchanged", response.text)
                    self.assertIn("inspect", response.text.lower())
                    temp.assert_not_called()
                    # Fenced refusals still reconcile the authority pointer.
                    self.assertEqual([Path(call.args[1]) for call in replace_file.call_args_list],
                                     [self.org.root / "org/.workflow-authority.json"])
                    self.assertEqual(self.calls, [])
                    self.assertEqual((self.canonical.stat().st_ino, self.canonical.read_bytes()), original)
                    self.assertEqual(self.pair.read_text(), "stale")
                    self.assertEqual(self.settings.read_text(), "stale")
                    self.terminal("unknown")
                    if fault == "clean":
                        self.assertEqual(git(self.path, "rev-parse", "HEAD"), self.tip)

    async def test_save_boundary(self):
        for action, cut in product(("remove", "update"), ("write", "replace", "lost", "before", "after", "ack")):
            with self.subTest(action=action, cut=cut):
                async with self.recovery():
                    before = self.canonical.read_bytes()
                    original, fdopen = os.replace, os.fdopen
                    order = []
                    temps = []

                    def claim():
                        self.path.mkdir()
                        (self.path / "outside").write_text("untouched")
                        order.append("claimed")

                    def save(src, dst):
                        if Path(dst) != self.canonical:
                            return original(src, dst)
                        temps.append(Path(src))
                        self.assertTrue(Path(src).is_file())
                        if cut == "before":
                            self.outsider(claim)
                        order.append("replace")
                        if cut == "replace":
                            raise OSError("before replace")
                        original(src, dst)
                        self.saved(action)
                        self.assertFalse(Path(src).exists())
                        order.append("persisted")
                        if cut == "lost":
                            raise OSError("no acknowledgement")
                        if cut == "after":
                            self.outsider(claim)
                        order.append("ack")

                    def opened(fd, *args, **kwargs):
                        handle = fdopen(fd, *args, **kwargs)
                        if cut == "write" and not order and args == ("w",):
                            write = handle.write

                            def fail(data):
                                write(data[:10])
                                order.append("partial")
                                raise OSError("incomplete temporary")
                            handle.write = fail
                        return handle

                    load = agents.prompt_loader.load_agent_snapshot

                    def read(paths, name):
                        if cut == "ack" and order[-1:] == ["ack"]:
                            self.outsider(claim)
                        return load(paths, name)

                    with patch.object(os, "replace", save), patch.object(os, "fdopen", opened), \
                            patch.object(agents.prompt_loader, "load_agent_snapshot", read):
                        if cut in ("write", "replace", "lost"):
                            with self.assertRaisesRegex(OSError, {"write": "incomplete temporary",
                                    "replace": "before replace", "lost": "no acknowledgement"}[cut]):
                                await self.post(action)
                        else:
                            response = await self.cli(action, cut == "after", 409)
                            self.assertIn("WAS saved" if action == "update" else "dropped", response.text)
                            self.assertIn("refresh completed", response.text)
                            self.assertIn("Inspect", response.text)
                    self.assertEqual(order, {
                        "write": ["partial"], "replace": ["replace"], "lost": ["replace", "persisted"],
                        "before": ["claimed", "replace", "persisted", "ack"],
                        "after": ["replace", "persisted", "claimed", "ack"],
                        "ack": ["replace", "persisted", "ack", "claimed"],
                    }[cut])
                    self.assertEqual(self.calls, [])
                    self.assertFalse(any(p.exists() for p in temps))
                    self.assertEqual(list(self.canonical.parent.glob(".worker.*.md")), [])
                    disposition = self.terminal("unknown")
                    if cut in ("write", "replace"):
                        self.assertEqual(self.canonical.read_bytes(), before)
                    else:
                        self.saved(action)
                    if cut in ("write", "replace", "lost"):
                        self.assertFalse(self.path.exists())
                        self.assertEqual(self.pair.read_text(), "stale")
                    else:
                        self.assertTrue(disposition.uncertain)
                        self.assertEqual((self.path / "outside").read_text(), "untouched")
                        self.refreshed()

    async def test_exclusive_publication(self):
        for parent in (True, False):
            for kind, winner in product(("empty", "foreign", "similar", "behind") if parent else
                                        ("empty", "foreign", "redirect"), ("ours", "theirs")):
                with self.subTest(parent=parent, kind=kind, winner=winner):
                    async with self.recovery(parent):
                        target = self.path if parent else self.parent
                        contender = self.root / "contender"
                        if kind in ("similar", "behind"):
                            git(self.root, "clone", str(self.new), str(contender))
                            if kind == "behind":
                                (self.new / "file").write_text("advanced")
                                git(self.new, "commit", "-am", "advance")
                        elif kind == "redirect":
                            contender.symlink_to(self.new)
                        else:
                            contender.mkdir()
                            if kind == "foreign":
                                (contender / "work").write_text("foreign")
                        self.calls.clear()
                        identity = contender.lstat().st_ino
                        original, claims, staged = recovery._publish, [], []
                        existing = self.parent.stat().st_ino if parent else None

                        def claim():
                            if parent:
                                (self.parent / "peer/work").write_text("unsaved edit")
                            try:
                                contender.rename(target)
                            except OSError:
                                claims.append("outside failed")
                                raise
                            claims.append("outside won")

                        def publish(src_fd, src, dst_fd, dst):
                            self.saved("update")
                            self.assertEqual(dst, target.name)
                            self.assertFalse(os.path.lexists(target))
                            stage = self.workspace / src
                            clone = stage if parent else stage / "sample"
                            self.assertEqual(clone, Path(self.calls[0][-1]))
                            self.assertEqual((clone / "file").read_text(),
                                             "advanced" if kind == "behind" else "new payload")
                            staged.append((stage, clone.stat().st_ino))
                            if winner == "theirs":
                                self.outsider(claim)
                            try:
                                original(src_fd, src, dst_fd, dst)
                            except FileExistsError:
                                claims.append("ours failed")
                                raise
                            claims.append("ours won")
                            self.assertEqual(self.path.stat().st_ino, staged[0][1])
                            with self.assertRaises(OSError):
                                self.outsider(claim)

                        with patch.object(recovery, "_publish", publish):
                            await self.cli("update", parent, 200 if winner == "ours" else 409)
                        self.assertEqual(len(staged), 1)
                        self.assertEqual(len([c for c in self.calls if "clone" in c]), 1)
                        self.assertFalse(any(str(self.path) in c or "pull" in c for c in self.calls))
                        self.refreshed()
                        self.saved("update")
                        if parent:
                            self.assertEqual(self.parent.stat().st_ino, existing)
                            self.assertEqual((self.parent / "peer/work").read_text(), "unsaved edit")
                        if winner == "ours":
                            self.assertEqual(claims, ["ours won", "outside failed"])
                            self.assertEqual(self.path.stat().st_ino, staged[0][1])
                            self.assertEqual(contender.lstat().st_ino, identity)
                            self.assertFalse(self.terminal("settled").uncertain)
                        else:
                            self.assertEqual(claims, ["outside won", "ours failed"])
                            self.assertEqual(target.lstat().st_ino, identity)
                            self.assertTrue(staged[0][0].is_dir())
                            if kind == "empty":
                                self.assertEqual(list(target.iterdir()), [])
                            elif kind == "redirect":
                                self.assertEqual(target.readlink(), self.new)
                            elif kind == "foreign":
                                self.assertEqual((target / "work").read_text(), "foreign")
                            else:
                                self.assertEqual(git(target, "rev-parse", "HEAD"), self.tip)
                            self.assertTrue(self.terminal("unknown").uncertain)

    async def test_publication_faults(self):
        for parent, fault, file in product((True, False), ("vacant", "unverified", "substitute"), (True, False)):
            with self.subTest(parent=parent, fault=fault, file=file):
                async with self.recovery(parent):
                    original, identity = recovery._publish, recovery._identity
                    events, staged = [], []
                    displaced = self.root / "displaced"
                    target = self.path if parent else self.parent

                    def claim(src_fd, src, dst_fd, dst):
                        self.saved("update")
                        self.assertFalse(target.exists())
                        stage = self.workspace / src
                        private = stage if parent else stage / "sample"
                        self.assertEqual(Path(self.calls[0][-1]), private)
                        self.assertEqual(git(private, "rev-parse", "HEAD"), self.tip)
                        staged.append((private, private.stat().st_ino))
                        events.append("clone complete")
                        if fault == "vacant":
                            raise PermissionError("vacant insertion denied")
                        original(src_fd, src, dst_fd, dst)
                        events.append("inserted")
                        self.assertEqual(self.path.stat().st_ino, staged[0][1])
                        if fault == "substitute":
                            def substitute():
                                self.path.rename(displaced)
                                shutil.copytree(displaced, self.path, symlinks=True)
                            self.outsider(substitute)
                            events.append("substituted")

                    def lookup(path, **kwargs):
                        if path == self.path and events[-1:] == ["inserted"]:
                            events.append("denied")
                            raise PermissionError("verification denied")
                        return identity(path, **kwargs)

                    with patch.object(recovery, "_publish", claim), patch.object(recovery, "_identity", lookup):
                        response = await self.cli("update", file, 409)
                    self.saved("update")
                    self.refreshed()
                    self.assertIn("WAS saved", response.text)
                    self.assertIn("refresh completed", response.text)
                    self.assertIn("Inspect", response.text)
                    self.assertTrue(self.terminal("unknown").uncertain)
                    private, inode = staged[0]
                    if fault == "vacant":
                        self.assertEqual(events, ["clone complete"])
                        self.assertFalse(target.exists())
                        self.assertEqual(private.stat().st_ino, inode)
                        self.assertIn("publication uncertain", response.text)
                        first = self.dispositions[0].writer_id
                        await self.cli("update" if file else "remove", file, 200)
                        self.terminal("settled")
                        self.assertEqual(self.history(first), ["active", "unknown"])
                        self.assertEqual(private.stat().st_ino, inode)
                    else:
                        self.assertEqual(events, ["clone complete", "inserted",
                                                  "denied" if fault == "unverified" else "substituted"])
                        self.assertIn("inserted but unverified", response.text)
                        self.assertFalse(private.exists())
                        self.assertEqual(git(self.path, "rev-parse", "HEAD"), self.tip)
                        if fault == "substitute":
                            self.assertNotEqual(self.path.stat().st_ino, inode)
                            self.assertEqual(displaced.stat().st_ino, inode)
                            self.assertEqual(git(displaced, "rev-parse", "HEAD"), self.tip)
                        else:
                            self.assertEqual(self.path.stat().st_ino, inode)

    async def test_cancelled_writer(self):
        for action, phase in (("update", "validation"), ("remove", "validation"), ("update", "clone"),
                              ("update", "refresh"), ("remove", "refresh"), ("remove", "arrival")):
            with self.subTest(action=action, phase=phase):
                async with self.recovery():
                    entered, release = threading.Event(), threading.Event()
                    waiting, resumed = asyncio.Event(), asyncio.Event()
                    authority = self.org.workflow_authority
                    gate = authority._async_writer_lock
                    acquire, shield, publish = gate.acquire, asyncio.shield, authority.publish_after_supported_change
                    original, write, start = recovery.RepoRecovery.__init__, Path.write_text, subprocess.Popen.__init__
                    refresh = registry.refresh_names
                    order, cancellations, children = [], [], []
                    waiter = None
                    before = self.canonical.read_bytes()
                    cancellation_causes = []

                    async def request(verb):
                        # Cancel the actual route task, not an ASGI middleware parent.
                        try:
                            return await agents.manage_repo(
                                "alpha", "worker", agents.ManageRepoBody(**self.payload(verb)), self.org
                            )
                        except asyncio.CancelledError as exc:
                            cancellation_causes.append(exc.__cause__)
                            raise
                        except agents.HTTPException as exc:
                            return exc

                    def block():
                        order.append("entered")
                        entered.set()
                        if not release.wait(12):
                            raise AssertionError("actor did not release operation")
                        order.append("resumed")

                    def validate(instance, *args):
                        original(instance, *args)
                        if phase == "validation" and not entered.is_set():
                            block()

                    def spawn(process, argv, *args, **kwargs):
                        start(process, argv, *args, **kwargs)
                        if phase == "clone" and "clone" in argv and not entered.is_set():
                            children.append(process)
                            block()

                    def settings(path, *args, **kwargs):
                        if path == self.settings and phase in ("refresh", "arrival") and not entered.is_set():
                            block()
                        return write(path, *args, **kwargs)

                    async def lock():
                        if asyncio.current_task() is waiter:
                            self.assertTrue(gate.locked())
                            waiting.set()
                        result = await acquire()
                        if asyncio.current_task() is waiter:
                            order.append("acquired")
                        return result

                    def drain(work):
                        task = asyncio.current_task()
                        if task is first and task.cancelling():
                            cancellations.append(task.cancelling())
                            resumed.set()
                        return shield(work)

                    def reconcile(*args, **kwargs):
                        result = refresh(*args, **kwargs)
                        if entered.is_set() and "acquired" not in order:
                            self.assertTrue(gate.locked())
                            order.append("naming")
                        return result

                    def publication(**kwargs):
                        result = publish(**kwargs)
                        if "acquired" not in order:
                            self.assertTrue(gate.locked())
                            self.assertEqual(kwargs["publisher"], "manage_repo:compensation")
                            self.assertTrue(all(child.returncode is not None for child in children))
                            order.append("published")
                        return result

                    with patch.object(recovery.RepoRecovery, "__init__", validate), \
                            patch.object(Path, "write_text", settings), patch.object(subprocess.Popen, "__init__", spawn), \
                            patch.object(gate, "acquire", lock), patch.object(asyncio, "shield", drain), \
                            patch.object(registry, "refresh_names", reconcile), \
                            patch.object(authority, "publish_after_supported_change", publication):
                        first = asyncio.create_task(request(action))
                        try:
                            self.assertTrue(await asyncio.to_thread(entered.wait, 8))
                            other = "remove" if action == "update" else "update"
                            waiter = asyncio.create_task(request(other))
                            await asyncio.wait_for(waiting.wait(), 5)
                            original_id = self.dispositions[0].writer_id
                            with self.org.db._lock:
                                second_id, = set(self.owner.writers) - {original_id}
                            if phase == "arrival":
                                self.path.mkdir()
                            for _ in range(2):
                                resumed.clear()
                                first.cancel()
                                await asyncio.wait_for(resumed.wait(), 4)
                                self.live(original_id)
                                self.live(second_id)
                                self.assertFalse(first.done() or waiter.done())
                                self.assertEqual(order, ["entered"])
                                if phase == "validation":
                                    self.assertEqual(self.canonical.read_bytes(), before)
                                else:
                                    self.saved(action)
                        finally:
                            release.set()
                            await asyncio.wait_for(asyncio.gather(
                                *[t for t in (first, waiter) if t], return_exceptions=True
                            ), 15)
                        self.assertEqual(cancellations, [1, 2])
                        with self.assertRaises(asyncio.CancelledError):
                            first.result()
                        if phase == "arrival":
                            self.assertIsInstance(cancellation_causes[0], agents.HTTPException)
                            self.assertIn("dropped", cancellation_causes[0].detail)
                            self.assertEqual(list(self.path.iterdir()), [])
                        expected = ["entered", "resumed", "naming"]
                        if phase != "validation":
                            expected.append("published")
                        self.assertEqual(order, [*expected, "acquired"])
                        self.assertEqual(self.dispositions[1].writer_id, second_id)
                        self.terminal("unknown", 0)
                        self.terminal("settled", 1)
                        status = 200 if phase == "validation" else (409 if action == "update" else 404)
                        if status == 200:
                            self.assertEqual(waiter.result(), {"ok": True})
                        else:
                            self.assertEqual(waiter.result().status_code, status)
                        self.saved(other if phase == "validation" else action)
                        self.refreshed()
                        if phase == "clone":
                            self.assertEqual([child.poll() for child in children], [0])
                        self.canonical.write_bytes(before + b"after drain\n")
                        await asyncio.sleep(0)
                        self.assertEqual(self.canonical.read_bytes(), before + b"after drain\n")

    async def test_terminal_acknowledgement(self):
        for fault, primary in product(("before", "after"), (False, True)):
            with self.subTest(fault=fault, primary=primary):
                async with self.recovery():
                    write = self.owner.write_writer
                    store = self.owner.writer_store
                    save = store.save_uncommitted
                    events = []

                    def saving(state):
                        save(state)
                        if state.state != "active" and fault == "before":
                            self.assertTrue(self.org.db._conn.in_transaction)
                            self.live(state.writer_id)
                            events.append("uncommitted")
                            raise OSError("terminal commit denied")

                    def writing(state):
                        write(state)
                        if state.state == "active":
                            self.assertEqual(self.history(state.writer_id), ["active"])
                            events.append("reserved")
                        elif fault == "after":
                            self.assertEqual(self.history(state.writer_id), ["active", state.state])
                            events.append("committed")
                            raise OSError("terminal acknowledgement lost")

                    with patch.object(self.owner, "write_writer", writing), patch.object(store, "save_uncommitted", saving):
                        if primary:
                            with patch.object(recovery.RepoRecovery, "refresh_inputs",
                                              side_effect=RuntimeError("primary refresh failure")):
                                with self.assertRaisesRegex(RuntimeError, "primary refresh failure") as caught:
                                    await self.post("remove")
                            self.assertIn("native writer evidence failed", " ".join(caught.exception.__notes__))
                        else:
                            with self.assertRaisesRegex(OSError, "terminal"):
                                await self.post("remove")
                            self.refreshed()
                    self.saved("remove")
                    key = self.dispositions[0].writer_id
                    self.assertEqual(events, ["reserved", "committed" if fault == "after" else "uncommitted"])
                    expected = ["active"]
                    if fault == "after":
                        expected.append("unknown" if primary else "settled")
                    self.assertEqual(self.history(key), expected)
                    with self.org.db._lock:
                        self.assertEqual(self.owner.writers[key]["owner_id"], key)

    async def test_sticky_uncertainty(self):
        for fault in ("entry", "final", "publication", "compensation"):
            with self.subTest(fault=fault):
                async with self.recovery():
                    authority = self.org.workflow_authority
                    reconcile, publish = registry.reconcile_namespace, authority.publish_current
                    diagnostics, attempts = [], []
                    refresh = registry.refresh_names

                    def names(*args, **kwargs):
                        if (fault == "entry" and not diagnostics) or (fault == "final" and diagnostics):
                            raise OSError("synthetic naming failure")
                        return reconcile(*args, **kwargs)

                    def record(*args, **kwargs):
                        result = refresh(*args, **kwargs)
                        diagnostics.append((self.org.naming_readiness, self.org.naming_diagnostic))
                        return result

                    def publication(**kwargs):
                        attempts.append(kwargs)
                        if fault in ("publication", "compensation"):
                            raise OSError("synthetic publication failure")
                        return publish(**kwargs)

                    with patch.object(registry, "reconcile_namespace", names), \
                            patch.object(registry, "refresh_names", record), patch.object(authority, "publish_current", publication):
                        if fault == "compensation":
                            with patch.object(recovery.RepoRecovery, "refresh_inputs",
                                              side_effect=RuntimeError("original error")):
                                with self.assertRaisesRegex(RuntimeError, "original error"):
                                    await self.post("remove")
                        else:
                            self.assertEqual((await self.post("remove")).status_code, 200)
                            self.refreshed()
                    self.saved("remove")
                    self.assertTrue(self.terminal("unknown").uncertain)
                    ready, failed = ("ready", None), ("unavailable", "naming_canonical_unavailable")
                    self.assertEqual(diagnostics, [failed if fault == "entry" else ready,
                                                   failed if fault == "final" else ready])
                    attempt, = attempts
                    self.assertEqual(attempt["publisher"], "manage_repo:compensation" if fault == "compensation"
                                     else "manage_repo")
                    with closing(sqlite3.connect(self.org.root / "happyranch.db")) as db:
                        journal, state = db.execute(
                            "SELECT journal_id,state FROM workflow_authority_pointers WHERE namespace=?",
                            (authority.namespace,)).fetchone()
                        invocation, phase = db.execute(
                            "SELECT publisher_invocation,state FROM workflow_publication_journals WHERE id=?",
                            (attempt["fence_journal_id"],)).fetchone()
                    self.assertEqual(invocation, attempt["publisher_invocation"])
                    if state == "fenced":
                        self.assertEqual(phase, "prepared")
                        self.assertNotEqual(journal, attempt["fence_journal_id"])
                    else:
                        self.assertEqual(journal, attempt["fence_journal_id"])
                    self.assertEqual(state, "fenced" if fault in ("publication", "compensation") else "ready")

    async def test_validation_and_transport(self):
        async with self.recovery():
            original = self.canonical.read_bytes()
            body = self.payload("update")
            for headers, path, status, reason in (
                ({}, self.route, 401, "missing bearer token"),
                ({"Authorization": "Bearer wrong"}, self.route, 401, "bad token"),
                (HEADERS, self.route.replace("/alpha/", "/absent/"), 404, "unknown_org"),
            ):
                result = await self.client.post(path, headers=headers, json=body)
                self.assertEqual(result.status_code, status)
                self.assertIn(reason, result.text)
            self.assertFalse(self.dispositions)
            with cli_agents.OpcClient("http://synthetic.test", daemon_paths.read_token()) as client, \
                    patch.object(cli_agents.OpcClient, "from_env", return_value=client), \
                    patch.object(client, "post", side_effect=AssertionError("unexpected POST")):
                parser = build_parser()
                for malformed, exit_type in (("{", SystemExit), ("{}", SystemExit), ("null", AttributeError)):
                    payload = self.root / "malformed"
                    payload.write_text(malformed)
                    args = parser.parse_args(["manage-repo", "--org", "alpha", "--from-file", str(payload)])
                    with redirect_stdout(io.StringIO()) as out, self.assertRaises(exit_type) as exc:
                        args.func(args)
                    if exit_type == SystemExit:
                        self.assertEqual(exc.exception.code, 1)
                        self.assertIn("Error reading", out.getvalue())
                with redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as exc:
                    parser.parse_args(["manage-repo", "--org", "alpha", "bogus"])
                self.assertEqual(exc.exception.code, 2)
                self.assertIn("invalid choice", err.getvalue())
            await self.cli("bogus", True, 422)
            displaced = self.root / "away"
            self.workspace.rename(displaced)
            for key, status, reason in (("Foo", 422, "invalid repo key"), ("sample", 404, "workspace")):
                response = await self.client.post(self.route, headers=HEADERS, json={"action": "update", "repo_name": key})
                self.assertEqual(response.status_code, status)
                self.assertIn(reason, response.text)
            displaced.rename(self.workspace)
            response = await self.client.post(self.route, headers=HEADERS, json={"action": "update", "repo_name": "sample"})
            self.assertEqual(response.status_code, 422)
            self.assertIn("url required", response.text)
            for snapshot, code in ((Snapshot(1, "available", (str(self.new).encode(),)), 409), (None, 503)):
                with patch.object(secret_content, "snapshot_for", return_value=snapshot,
                                  side_effect=None if snapshot else SecretError("store_unavailable", 503)):
                    result = await self.post("update")
                    self.assertEqual(result.status_code, code)
                    self.assertIn("org_secret_content_refused" if snapshot else "store_unavailable", result.text)
            with patch.object(self.org._profile_coordinator, "_startup_missing_orgs", {"other"}):
                response = await self.post("remove")
                self.assertEqual(response.status_code, 409)
                self.assertIn("profile_consumer_unloaded", response.text)
            self.assertEqual(self.dispositions, [])
            with patch.object(secret_content, "snapshot_for", return_value=Snapshot(1, "available", (b"Original prompt",))):
                response = await self.post("remove")
                self.assertEqual(response.status_code, 409)
                self.assertIn("org_secret_content_refused", response.text)
                self.terminal("settled")
            self.path.mkdir()
            for action, name, status, reason in (("add", "sample", 409, "already exists"),
                                                 ("remove", "unknown", 404, "repo")):
                (self.parent / name).mkdir(exist_ok=True)
                response = await self.client.post(self.route, json={**self.payload(action), "repo_name": name},
                                                  headers=HEADERS)
                self.assertEqual(response.status_code, status)
                self.assertIn(reason, response.text)
                self.terminal("settled")
            self.assertEqual(self.canonical.read_bytes(), original)
            self.assertEqual(self.calls, [])
            self.canonical.rename(displaced)
            response = await self.post("remove")
            self.assertEqual(response.status_code, 404)
            self.assertIn("agent", response.text)
            self.assertFalse(self.canonical.exists())

    async def test_invalid_paths(self):
        for action, fault in product(("remove", "update"), ("workspace", "redirect", "dangling", "leaf", "file")):
            with self.subTest(action=action, fault=fault):
                async with self.recovery(peer=False):
                    before = self.canonical.read_bytes()
                    outside = self.root / "outside"
                    if fault == "file":
                        self.path.write_text("foreign")
                    elif fault == "leaf":
                        self.path.symlink_to(self.path)
                    else:
                        path = self.workspace if fault == "workspace" else self.parent
                        path.rename(outside)
                        path.symlink_to(self.root / "missing" if fault == "dangling" else outside)
                    response = await self.cli(action, True, 409)
                    self.assertIn("unchanged", response.text)
                    self.assertIn(str(self.path), response.text)
                    self.terminal("settled")
                    self.assertEqual(self.calls, [])
                    self.assertEqual(self.canonical.read_bytes(), before)
                    self.assertEqual(self.settings.read_text(), "stale")
                    if fault == "file":
                        self.assertEqual(self.path.read_text(), "foreign")
                    elif fault == "leaf":
                        self.assertEqual(self.path.readlink(), self.path)
                    else:
                        self.assertTrue(path.is_symlink())
                        self.assertFalse((outside / "sample").exists())

    async def test_definition_order(self):
        for action, cut in product(("update", "remove"), ("first", "stale", "profile", "late", "rebound", "gone")):
            with self.subTest(action=action, cut=cut):
                async with self.recovery():
                    revision = hashlib.sha256(self.canonical.read_bytes()).hexdigest()
                    editor = self.org._profile_coordinator
                    writer = editor.dependency_writer
                    save = os.replace
                    changes = []

                    def edit():
                        latest = parse_agent_file(self.canonical)
                        if cut == "gone":
                            self.canonical.rename(self.root / "moved")
                        else:
                            repos = {**latest.repos, "extra": str(self.new)}
                            if cut == "rebound":
                                repos["sample"] = "elsewhere"
                            self.canonical.write_text(render_agent_text(replace(
                                latest, system_prompt="Fresh prompt", repos=repos)))
                        changes.append(cut)

                    def after_save(src, dst):
                        result = save(src, dst)
                        if Path(dst) == self.canonical:
                            self.saved(action)
                            self.outsider(edit)
                        return result

                    def profile(*args, **kwargs):
                        if not changes:
                            self.outsider(edit)
                        return writer(*args, **kwargs)

                    if cut in ("first", "stale"):
                        self.org.sessions.set_active("TASK-owner", "manager", "sess-synthetic")
                        payload = dict(action="update", name="worker", task_id="TASK-owner",
                                       session_id="sess-synthetic", expected_revision=revision,
                                       system_prompt="Accepted manager prompt")
                        url = "/api/v1/orgs/alpha/agents/manage"
                        if cut == "first":
                            result = await self.client.post(url, json=payload, headers=HEADERS)
                            self.assertEqual(result.status_code, 200, result.text)
                        response = await self.post(action)
                        self.assertEqual(response.status_code, 200, response.text)
                        if cut == "stale":
                            result = await self.client.post(url, json=payload, headers=HEADERS)
                            self.assertEqual(result.status_code, 409)
                            self.assertIn("stale_agent_revision", result.text)
                        self.refreshed("Original prompt" if cut == "stale" else "Accepted manager prompt")
                        self.terminal("settled")
                        continue
                    if cut == "profile":
                        with patch.object(editor, "dependency_writer", profile):
                            response = await self.post(action)
                        self.assertEqual(response.status_code, 409)
                        self.assertIn("profile_consumer_changed", response.text)
                        self.assertEqual(parse_agent_file(self.canonical).repos["sample"], self.before.repos["sample"])
                    else:
                        with patch.object(os, "replace", after_save):
                            response = await self.post(action)
                        self.assertEqual(response.status_code, {"late": 200, "gone": 404, "rebound": 409}[cut], response.text)
                    self.assertEqual(changes, [cut])
                    self.terminal("settled" if cut == "late" else "unknown")
                    if cut == "late":
                        self.refreshed("Fresh prompt")
                        self.assertIn("extra", parse_agent_file(self.canonical).repos)
                    else:
                        self.assertEqual(self.pair.read_text(), "stale")
                        self.assertEqual(self.calls, [])
                        if cut == "gone":
                            self.assertFalse(self.canonical.exists())

    async def test_generated_targets(self):
        for action, fault in product(("remove", "update"),
                                     ("settings", "history", "memory", "instructions", "redirect", "move", "open")):
            with self.subTest(action=action, fault=fault):
                async with self.recovery(peer=False):
                    outside = self.root / "outside"
                    outside.write_text("untouched")
                    moved = self.root / "moved"
                    outputs = {"settings": self.settings, "history": self.workspace / "task_history.md",
                               "memory": self.workspace / "memory/_index.md", "instructions": self.pair}
                    if fault in outputs:
                        path = outputs[fault]
                        if path.exists():
                            path.rename(self.root / "old")
                        path.symlink_to(outside)
                    writer = ContextBuilder.write_claude_md
                    opened = Path.open
                    steps = []

                    def instructions(ctx, *args, **kwargs):
                        writer(ctx, *args, **kwargs)
                        steps.append("instructions")
                        if fault == "move":
                            self.outsider(lambda: self.workspace.rename(moved))
                        elif fault == "redirect":
                            self.outsider(lambda: self.settings.rename(moved))
                            self.settings.symlink_to(outside)

                    def handle(path, *args, **kwargs):
                        fp = opened(path, *args, **kwargs)
                        if path == self.settings and ("w" in args or kwargs.get("mode") == "w"):
                            steps.append("opened")
                            if fault == "open":
                                self.assertEqual(os.fstat(fp.fileno()).st_ino, self.settings.stat().st_ino)
                                self.outsider(lambda: self.settings.parent.rename(moved))
                                self.settings.parent.mkdir()
                                self.assertEqual(os.fstat(fp.fileno()).st_ino, (moved / "settings.json").stat().st_ino)
                                steps.append("moved")
                        return fp

                    with patch.object(Path, "open", handle), patch.object(ContextBuilder, "write_claude_md", instructions):
                        response = await self.cli(action, False, 409)
                    self.saved(action)
                    self.assertIn("Inspect", response.text)
                    self.assertIn("WAS saved" if action == "update" else "dropped", response.text)
                    self.assertTrue(self.terminal("unknown").uncertain)
                    self.assertEqual(outside.read_text(), "untouched")
                    if fault == "open":
                        self.assertEqual(steps, ["instructions", "opened", "moved"])
                        self.assertFalse(self.settings.exists())
                        self.assertIn("permissions", json.loads((moved / "settings.json").read_text()))
                        self.assertIn("redirected", response.text)
                    elif fault == "move":
                        self.assertEqual(steps, ["instructions"])
                        self.assertEqual((moved / ".claude/settings.json").read_text(), "stale")
                        self.assertFalse(self.workspace.exists())
                    elif fault == "redirect":
                        self.assertEqual(steps, ["instructions"])
                        self.assertEqual(moved.read_text(), "stale")
                    else:
                        self.assertEqual(steps, [])
                        self.assertTrue(outputs[fault].is_symlink())
                    if action == "remove":
                        self.assertEqual(self.calls, [])

    async def test_instruction_delivery(self) -> None:
        cuts = ("generated", "opening", "link", "first", "codex")
        cases = list(product(("remove", "update"), (True, False), cuts))
        cases.extend(("update", file, "combined") for file in (True, False))
        for action, file, cut in cases:
            with self.subTest(action=action, file=file, cut=cut):
                async with self.recovery(parent=action == "remove"):
                    if cut == "combined":
                        git(self.new, "symbolic-ref", "HEAD", "refs/heads/gone")
                        self.calls.clear()
                    if cut == "codex":
                        self.canonical.write_text(render_agent_text(replace(self.before, executor="codex")))
                        self.before = parse_agent_file(self.canonical)
                    link = self.workspace / "CLAUDE.md"
                    moved = self.root / "displaced"
                    self.pair.rename(self.root / "stale")
                    renderer = "write_agents_md" if cut == "codex" else "write_claude_md"
                    write, opened = getattr(ContextBuilder, renderer), Path.open
                    settings = recovery.ClaudeWorkspaceAdapter.write_settings_json
                    events = []

                    def instructions(ctx: ContextBuilder, *args: object, **kwargs: object) -> None:
                        write(ctx, *args, **kwargs)
                        self.assertIn("Original prompt", self.pair.read_text())
                        self.assertEqual(os.readlink(link), "AGENTS.md")
                        events.append("generated")
                        if cut in ("generated", "codex"):
                            self.outsider(lambda: self.pair.rename(moved))
                        elif cut == "link":
                            self.outsider(lambda: link.rename(moved))
                            link.write_text("AGENTS.md")

                    def opening(path: Path, *args: object, **kwargs: object) -> object:
                        if path == self.settings and ("w" in args or kwargs.get("mode") == "w"):
                            if cut in ("opening", "combined"):
                                self.outsider(lambda: self.pair.rename(moved))
                                self.assertFalse(self.pair.exists())
                            events.append("settings")
                        return opened(path, *args, **kwargs)

                    def deliver(adapter: recovery.ClaudeWorkspaceAdapter, *args: object, **kwargs: object) -> None:
                        settings(adapter, *args, **kwargs)
                        events.append("returned")

                    with patch.object(ContextBuilder, renderer, instructions), patch.object(Path, "open", opening), \
                            patch.object(recovery.ClaudeWorkspaceAdapter, "write_settings_json", deliver):
                        response = await self.cli(action, file, 200 if cut == "first" else 409)
                    self.saved(action)
                    if action == "remove":
                        self.assertEqual(self.calls, [])
                    elif cut == "combined":
                        self.assertFalse(os.path.lexists(self.parent))
                        self.assertIn("private branch and upstream", response.text)
                    else:
                        self.assertEqual(git(self.path, "rev-parse", "HEAD"), self.tip)
                    if cut == "first":
                        self.assertEqual(events, ["generated", "settings", "returned"])
                        self.refreshed()
                        self.assertFalse(self.terminal("settled").uncertain)
                        continue
                    self.assertTrue(self.terminal("unknown").uncertain)
                    detail = response.json()["detail"]
                    checkout = "checkout published and verified" if action == "update" else "no checkout published"
                    if cut == "combined":
                        checkout = "private checkout incomplete, no publication attempted"
                    for text in ("WAS saved" if action == "update" else "dropped", "instructions incomplete",
                                 checkout, "AGENTS.md", "CLAUDE.md", "org/agents/worker.md", str(self.path), "read-only"):
                        self.assertIn(text, detail)
                    self.assertNotIn("instructions refreshed", detail)
                    self.assertNotIn("settings verified", detail)
                    if cut in ("opening", "combined"):
                        self.assertEqual(events, ["generated", "settings", "returned"])
                        self.assertIn("Bash(echo:*)", json.loads(self.settings.read_text())["permissions"]["allow"])
                        progress = "provider settings write returned, final verification incomplete"
                    else:
                        self.assertEqual(events, ["generated"])
                        self.assertEqual(self.settings.read_text(), "stale")
                        progress = "provider settings not applicable" if cut == "codex" else "provider settings skipped"
                    if cut == "link":
                        self.assertEqual(os.readlink(moved), "AGENTS.md")
                        self.assertFalse(link.is_symlink())
                        self.assertEqual(link.read_text(), "AGENTS.md")
                    else:
                        self.assertFalse(self.pair.exists())
                        self.assertEqual(os.readlink(link), "AGENTS.md")
                        self.assertIn("Original prompt", moved.read_text())
                    self.assertIn(f"instructions incomplete, {progress}. Inspect", detail)
                    self.assertEqual(detail.count("provider settings"), 1)

    async def test_memory_layouts(self) -> None:
        for action, layout in product(("remove", "update"),
                                      ("archive", "flat", "structured", "nested", "shared", "redirect")):
            for file in ((True, False) if layout == "archive" else (True,)):
                with self.subTest(action=action, layout=layout, file=file):
                    async with self.recovery():
                        memory = self.workspace / "memory"
                        legacy = self.workspace / "learnings"
                        flat = self.workspace / "learnings.md"
                        history = self.workspace / "recent_tasks.md"
                        history.write_text("retained history")
                        index = memory / "_index.md"
                        outside = self.root / "outside"
                        outside.write_text("unknown work")
                        if layout == "archive":
                            self.peer.update({f"peer-{i}": str(self.root / str(i)) for i in range(250)})
                            self.before = replace(self.before, repos={**self.before.repos, **self.peer})
                            self.canonical.write_text(render_agent_text(self.before))
                            self.before = parse_agent_file(self.canonical)
                            index.write_text("old index")
                            (memory / "MEM-001-note.md").write_text(
                                "---\nid: MEM-001\nslug: note\ntitle: Current note\ntopic: tests\n---\nBody\n")
                        elif layout == "flat":
                            memory.rename(self.root / "retained")
                            flat.write_text("old flat notes")
                        elif layout in ("structured", "nested"):
                            memory.rename(legacy)
                        elif layout == "shared":
                            index.hardlink_to(outside)
                        else:
                            (memory / "LRN-001-old.md").symlink_to(outside)
                        if layout in ("archive", "nested"):
                            old = (memory if layout == "archive" else legacy) / "archive/old.txt"
                            old.parent.mkdir()
                            old.write_text("keep")
                            prior = old.stat()
                        safe = layout in ("archive", "flat", "structured")
                        response = await self.cli(action, file, 200 if safe else 409)
                        self.saved(action)
                        self.assertEqual(self.terminal("settled" if safe else "unknown").uncertain, not safe)
                        self.assertEqual(outside.read_text(), "unknown work")
                        if action == "remove":
                            self.assertEqual(self.calls, [])
                        else:
                            self.assertEqual(git(self.path, "rev-parse", "HEAD"), self.tip)
                        if layout in ("archive", "nested"):
                            self.assertTrue(os.path.samestat(old.stat(), prior))
                            self.assertEqual(old.stat().st_mtime_ns, prior.st_mtime_ns)
                            self.assertEqual(old.read_text(), "keep")
                        if not safe:
                            self.assertIn("WAS saved" if action == "update" else "dropped", response.text)
                            self.assertIn("read-only", response.text)
                            self.assertEqual(history.read_text(), "retained history")
                            self.assertEqual(self.pair.read_text(), "stale")
                            self.assertEqual(self.settings.read_text(), "stale")
                            if layout == "nested":
                                self.assertFalse(memory.exists())
                                self.assertTrue((legacy / "lesson.md").is_file())
                            continue
                        self.refreshed()
                        self.assertFalse(history.exists())
                        self.assertEqual((self.workspace / "task_history.md").read_text(), "retained history")
                        self.assertFalse(legacy.exists())
                        if layout == "flat":
                            self.assertEqual(flat.read_text(), "old flat notes")
                            self.assertFalse(memory.exists())
                        else:
                            self.assertEqual((memory / "lesson.md").read_text(), "Synthetic retained memory.\n")
                            self.assertIn("# Memory Index", index.read_text())
                            if layout == "archive":
                                self.assertIn("`MEM-001` — Current note", index.read_text())
                                self.assertNotIn("old.txt", index.read_text())

    async def test_provider_and_capture(self):
        for action, provider in product(("update", "remove"), ("codex", "opencode", "pi", "edit")):
            with self.subTest(action=action, provider=provider):
                async with self.recovery():
                    settings = self.workspace / "opencode.json"
                    if provider == "edit":
                        write = ContextBuilder.write_claude_md

                        def change(ctx, *args, **kwargs):
                            write(ctx, *args, **kwargs)
                            fresh = parse_agent_file(self.canonical)
                            self.outsider(lambda: self.canonical.write_text(
                                render_agent_text(replace(fresh, system_prompt="Newer prompt"))))
                        with patch.object(ContextBuilder, "write_claude_md", change):
                            response = await self.post(action)
                        self.assertEqual(response.status_code, 409)
                        self.assertIn("changed during refresh", response.text)
                        self.assertIn("Original prompt", self.pair.read_text())
                        self.assertIn("Newer prompt", self.canonical.read_text())
                        self.assertEqual(self.settings.read_text(), "stale")
                        self.terminal("unknown")
                    else:
                        self.canonical.write_text(render_agent_text(replace(self.before, executor=provider)))
                        response = await self.post(action)
                        self.assertEqual(response.status_code, 200, response.text)
                        self.refreshed(provider=provider)
                        self.assertEqual(settings.exists(), provider == "opencode")
                        if provider == "opencode":
                            self.assertEqual(json.loads(settings.read_text())["permission"]["bash"]["echo *"], "allow")
                        self.terminal("settled")

    async def test_mounted_parent_staging(self):
        async with self.recovery():
            identity, run = recovery._identity, subprocess.run
            seen = []

            def separate_device(path, **kwargs):
                # Exercise the different-device decision without mounting anything.
                found = identity(path, **kwargs)
                return (-1, found[1]) if path == self.workspace else found

            def observe(argv, *args, **kwargs):
                result = run(argv, *args, **kwargs)
                if "clone" in argv:
                    private = Path(argv[-1])
                    self.assertTrue(private.is_relative_to(self.parent))
                    self.assertFalse(self.path.exists())
                    seen.append((private, private.stat().st_ino,
                                 recovery.PersistentWorkspaceSetup.detect_repo_names(self.workspace)))
                return result

            with patch.object(recovery, "_identity", separate_device), patch.object(subprocess, "run", observe):
                response = await self.post("update")
            self.assertEqual(response.status_code, 200, response.text)
            (private, inode, visible), = seen
            self.assertEqual(visible, [])
            self.assertEqual(self.path.stat().st_ino, inode)
            self.assertFalse(private.exists())
            self.assertEqual(sorted(p.name for p in self.parent.iterdir()), ["peer", "sample"])
            self.terminal("settled")

    async def test_private_boundaries(self):
        for parent, cut in product((True, False), ("before", "after", "origin", "early", "late", "exit")):
            with self.subTest(parent=parent, cut=cut):
                async with self.recovery(parent):
                    run, publish, identity = subprocess.run, recovery._publish, recovery._identity
                    displaced = self.root / "displaced"
                    effects = []
                    stage = None

                    def compete():
                        if not parent:
                            self.parent.mkdir()
                        self.path.mkdir()
                        (self.path / "work").write_text("arrival")
                        effects.append("competitor")

                    def substitute():
                        stage.rename(displaced)
                        shutil.copytree(displaced, stage, symlinks=True)
                        effects.append("substitute")

                    def operation(argv, *args, **kwargs):
                        nonlocal stage
                        if "clone" not in argv:
                            return run(argv, *args, **kwargs)
                        private = Path(argv[-1])
                        stage = private if parent else private.parent
                        self.saved("update")
                        self.assertTrue(private.is_dir())
                        self.assertFalse(self.path.exists())
                        if cut == "early":
                            self.outsider(compete)
                        result = run(argv, *args, **kwargs)
                        self.assertEqual(result.returncode, 0)
                        self.assertEqual((private / "file").read_text(), "new payload")
                        effects.append("cloned")
                        if cut == "before":
                            self.outsider(substitute)
                        elif cut == "origin":
                            self.outsider(lambda: git(private, "remote", "set-url", "origin", str(self.root)))
                        elif cut == "late":
                            self.outsider(compete)
                        elif cut == "exit":
                            raise OSError("lost Git receipt")
                        return result

                    def lookup(path, **kwargs):
                        actual = identity(path, **kwargs)
                        if path == stage and effects[-1:] == ["substitute"]:
                            self.assertNotEqual(actual[1], displaced.stat().st_ino)
                            effects.append("observed")
                        return actual

                    def claim(src_fd, src, dst_fd, dst):
                        self.assertEqual(cut, "after")
                        self.outsider(substitute)
                        inode = stage.stat().st_ino
                        publish(src_fd, src, dst_fd, dst)
                        self.assertEqual((self.path if parent else self.parent).stat().st_ino, inode)
                        effects.append("moved")

                    with patch.object(subprocess, "run", operation), patch.object(recovery, "_publish", claim), \
                            patch.object(recovery, "_identity", lookup):
                        if cut == "exit":
                            with self.assertRaisesRegex(OSError, "lost Git receipt"):
                                await self.post("update")
                        else:
                            response = await self.cli("update", False, 409)
                            self.assertIn("WAS saved", response.text)
                            self.refreshed()
                    self.assertEqual(effects, {
                        "before": ["cloned", "substitute", "observed"],
                        "after": ["cloned", "substitute", "moved"],
                        "origin": ["cloned"], "early": ["competitor", "cloned"],
                        "late": ["cloned", "competitor"], "exit": ["cloned"],
                    }[cut])
                    self.assertEqual(stage.exists(), cut != "after")
                    if cut in ("early", "late"):
                        self.assertEqual(list(self.path.iterdir()), [self.path / "work"])
                        self.assertEqual((self.path / "work").read_text(), "arrival")
                    elif cut in ("before", "after"):
                        self.assertTrue(displaced.is_dir())
                        self.assertEqual(self.path.exists(), cut == "after")
                    else:
                        self.assertFalse(self.path.exists())
                    self.terminal("unknown")

    async def test_parent_displacement(self):
        for action, cut in product(("update", "remove"), ("redirect", "arrival", "replace")):
            with self.subTest(action=action, cut=cut):
                async with self.recovery(parent=cut != "arrival", peer=False):
                    original = self.parent.stat().st_ino if self.parent.exists() else None
                    displaced = self.root / "displaced"
                    save = os.replace

                    def move():
                        if original is not None:
                            self.parent.rename(displaced)
                        if cut == "redirect":
                            self.parent.symlink_to(self.new)
                        else:
                            self.parent.mkdir()
                            if original is not None:
                                displaced.rename(self.path)

                    def save_first(src, dst):
                        save(src, dst)
                        if Path(dst) == self.canonical:
                            self.saved(action)
                            self.outsider(move)

                    with patch.object(os, "replace", save_first):
                        await self.cli(action, False, 409)
                    self.assertEqual(self.calls, [])
                    self.refreshed()
                    if cut == "redirect":
                        self.assertEqual(self.parent.readlink(), self.new)
                        self.assertEqual(displaced.stat().st_ino, original)
                        self.assertFalse((self.new / "sample").exists())
                    elif cut == "replace":
                        self.assertEqual(self.path.stat().st_ino, original)
                        self.assertEqual(list(self.path.iterdir()), [])
                    else:
                        self.assertEqual(list(self.parent.iterdir()), [])
                    self.assertTrue(self.terminal("unknown").uncertain)

    async def test_git_failure_and_repair(self):
        for fault in ("offline", "gone", "refresh", "partial", "escape", "http"):
            with self.subTest(fault=fault):
                async with self.recovery():
                    run = subprocess.run
                    settings = recovery.ClaudeWorkspaceAdapter.write_settings_json
                    attempts = []
                    if fault in ("offline", "gone", "refresh"):
                        self.new.rename(self.root / "away")

                    def clone(argv, *args, **kwargs):
                        if "clone" not in argv:
                            return run(argv, *args, **kwargs)
                        self.saved("update")
                        attempts.append(Path(argv[-1]))
                        if fault in ("escape", "http"):
                            raise OSError("before Git")
                        try:
                            return run(argv, *args, **kwargs)
                        finally:
                            if fault == "gone":
                                self.canonical.rename(self.root / "absent")

                    def provider(*args, **kwargs):
                        if fault in ("refresh", "partial"):
                            self.assertIn("Original prompt", self.pair.read_text())
                            self.assertEqual(self.settings.read_text(), "stale")
                            self.assertEqual(self.dispositions[0].uncertain, fault == "refresh")
                            raise OSError("provider failed")
                        return settings(*args, **kwargs)

                    with patch.object(subprocess, "run", clone), \
                            patch.object(recovery.ClaudeWorkspaceAdapter, "write_settings_json", provider):
                        if fault == "http":
                            with patch.object(self.client._transport, "raise_app_exceptions", False):
                                await self.cli("update", False, 500)
                        elif fault in ("escape", "partial", "refresh"):
                            with self.assertRaisesRegex(OSError, "before Git|provider failed"):
                                await self.post("update")
                        elif fault == "gone":
                            with self.assertLogs("runtime.workflows.authority", "ERROR") as server:
                                response = await self.cli("update", True, 404)
                            self.assertIn("publication failed", server.output[0])
                            self.assertIn("not found", response.text)
                            self.assertFalse(self.canonical.exists())
                        else:
                            response = await self.cli("update", False, 502)
                            self.assertIn("WAS saved", response.text)
                            self.assertIn("clone/pull failed", response.text)
                            self.refreshed()
                    self.assertEqual(len(attempts), 1)
                    self.assertNotEqual(attempts[0], self.path)
                    self.assertEqual(self.path.exists(), fault == "partial")
                    first = self.terminal("unknown")
                    if fault in ("offline", "gone", "refresh"):
                        self.assertTrue(first.uncertain)
                    if fault != "gone":
                        self.saved("update")
                    if fault == "partial":
                        self.assertEqual(git(self.path, "rev-parse", "HEAD"), self.tip)
                    if fault == "offline":
                        self.assertEqual((await self.post("add")).status_code, 409)
                        self.terminal("settled")
                        self.new = self.root / "away"
                        await self.cli("update", True, 200)
                        self.terminal("settled")
                        self.assertEqual(self.history(first.writer_id), ["active", "unknown"])
                        self.assertEqual(git(self.path, "rev-parse", "HEAD"), self.tip)

    async def test_response_loss(self):
        for action in ("update", "remove"):
            with self.subTest(action=action):
                async with self.recovery():
                    await self.cli(action, False, 200, loss=True)
                    self.saved(action)
                    self.refreshed()
                    self.terminal("settled")

    async def test_add_retains_upstream(self):
        async with self.recovery():
            old = self.root / "other"
            git(self.root, "clone", str(self.new), str(old))
            git(self.root, "clone", str(old), str(self.path))
            (old / "file").write_text("advanced old")
            git(old, "commit", "-am", "old upstream")
            before = replace(self.before, repos=self.peer)
            self.canonical.write_text(render_agent_text(before))
            self.calls.clear()
            await self.cli("add", True, 200)
            self.saved("add")
            self.refreshed()
            self.assertEqual(len([c for c in self.calls if "pull" in c and "--ff-only" in c]), 1)
            self.assertEqual(git(self.path, "remote", "get-url", "origin"), str(old))
            self.assertEqual(git(self.path, "rev-parse", "HEAD"), git(old, "rev-parse", "HEAD"))
            self.assertEqual((self.path / "file").read_text(), "advanced old")
            self.terminal("settled")

    async def test_interrupted_clone(self):
        for parent in (False, True):
            with self.subTest(parent=parent):
                async with self.recovery(parent):
                    communicate = subprocess.Popen.communicate
                    events = []
                    children = []

                    def interrupt(child, *args, **kwargs):
                        if "clone" not in child.args:
                            return communicate(child, *args, **kwargs)
                        children.append(child)
                        private = Path(child.args[-1])
                        # Only the isolated local clone emits events, consumed
                        # here without logging. Its first transport spawn follows
                        # actual private .git creation and precedes checkout.
                        received = b""
                        deadline = time.monotonic() + 5
                        while b'"event":"child_start"' not in received:
                            if not select.select([child.stderr], [], [], max(0, deadline - time.monotonic()))[0]:
                                self.fail("Git never reached local transport")
                            block = os.read(child.stderr.fileno(), 4096)
                            self.assertTrue(block)
                            received += block
                        self.assertTrue((private / ".git").is_dir())
                        self.assertIsNone(child.poll())
                        events.append("private write")
                        # Let subprocess.run perform its own timeout kill and wait.
                        raise subprocess.TimeoutExpired(child.args, kwargs["timeout"])

                    with patch.dict(os.environ, {"GIT_TRACE2_EVENT": "1"}), \
                            patch.object(subprocess.Popen, "communicate", interrupt):
                        response = await self.cli("update", True, 502)
                    self.assertIn("clone/pull failed", response.text)
                    self.assertEqual(events, ["private write"])
                    child, = children
                    self.assertLess(child.returncode, 0)
                    self.assertFalse(self.path.exists())
                    self.assertEqual(self.parent.exists(), parent)
                    self.assertTrue((Path(child.args[-1]) / ".git").is_dir())
                    self.saved("update")
                    self.refreshed()
                    self.assertTrue(self.terminal("unknown").uncertain)

    async def test_last_link_closed(self):
        for kind, action in product(("redundant", "branch", "tag", "stash", "stale", "files"), ("remove", "update")):
            with self.subTest(kind=kind, action=action):
                async with self.recovery():
                    git(self.parent, "clone", str(self.new), "sample")
                    self.canonical.write_text(render_agent_text(replace(
                        self.before, repos={**self.peer, "sample": str(self.new)})))
                    linked = self.root / "last"
                    args = ("-b", "last") if kind == "branch" else ("--detach",)
                    git(self.path, "worktree", "add", *args, str(linked))
                    ref = "HEAD"
                    if kind in ("branch", "tag", "stale"):
                        (linked / "file").write_text("unique")
                        git(linked, "commit", "-am", "only")
                        ref = "refs/heads/last"
                        if kind == "tag":
                            git(linked, "tag", "only")
                            ref = "refs/tags/only"
                        if kind == "stale":
                            git(linked, "update-ref", "refs/remotes/origin/stale", "HEAD")
                            ref = "refs/remotes/origin/stale"
                    git(self.path, "worktree", "remove", str(linked))
                    self.assertEqual(git(self.path, "worktree", "list", "--porcelain").count("worktree "), 1)
                    self.assertEqual(git(self.path, "status", "--porcelain"), "")
                    if kind == "stash":
                        (self.path / "file").write_text("hidden")
                        git(self.path, "stash", "push")
                        ref = "refs/stash"
                    if kind == "files":
                        (self.path / "file").write_text("staged")
                        git(self.path, "add", "file")
                        (self.path / "file").write_text("working")
                        (self.path / ".git/info/exclude").write_text("ignored\n")
                        (self.path / "ignored").write_bytes(b"\0ignored")
                        (self.path / "untracked").write_text("untracked")

                    def inventory():
                        return (self.canonical.read_bytes(), git(self.new, "rev-parse", "HEAD"),
                                git(self.path, "show-ref"), git(self.path, "rev-parse", ref),
                                git(self.path, "show", f"{ref}:file"), git(self.path, "ls-files", "--stage"),
                                {p.name: (p.stat().st_ino, p.read_bytes()) for p in self.path.iterdir() if p.is_file()})

                    before = inventory()
                    self.assertEqual(before[1], self.tip)
                    if kind in ("branch", "tag", "stale"):
                        self.assertNotEqual(before[3], self.tip)
                        self.assertEqual(before[4], "unique")
                    self.calls.clear()
                    with (self.path / "file").open("rb") as held:
                        response = await self.post(action)
                        self.assertEqual(response.status_code, 409)
                        self.assertEqual(self.calls, [])
                        self.assertEqual(os.fstat(held.fileno()).st_ino, before[-1]["file"][0])
                    self.assertEqual(inventory(), before)
                    self.terminal("settled")

    async def test_direct_edits(self):
        for action, cut in product(("update", "remove"), ("before", "staged", "unseen")):
            with self.subTest(action=action, cut=cut):
                async with self.recovery():
                    save, temp = os.replace, tempfile.mkstemp
                    load = agents.prompt_loader.load_agent_with_revision
                    observed = []
                    edited = replace(self.before, system_prompt="Outside edit")
                    if cut == "before":
                        self.canonical.write_text(render_agent_text(edited))

                    def edit():
                        self.canonical.write_text(render_agent_text(edited))
                        observed.append(self.canonical.read_bytes())

                    def stage(*args, **kwargs):
                        result = temp(*args, **kwargs)
                        if cut == "staged" and kwargs.get("dir") == str(self.canonical.parent):
                            self.outsider(edit)
                        return result

                    def replace_file(src, dst):
                        if Path(dst) == self.canonical and cut == "unseen":
                            self.outsider(edit)
                        return save(src, dst)

                    before = load(agents.OrgPaths(root=self.org.root), "worker")
                    with patch.object(tempfile, "mkstemp", stage), patch.object(os, "replace", replace_file):
                        response = await self.post(action)
                    after = load(agents.OrgPaths(root=self.org.root), "worker")
                    if cut == "staged":
                        self.assertEqual(response.status_code, 409)
                        self.assertIn("definition changed", response.text)
                        self.assertEqual(self.canonical.read_bytes(), observed[0])
                        self.assertEqual(self.calls, [])
                        self.assertEqual(self.pair.read_text(), "stale")
                        self.terminal("unknown")
                    else:
                        self.assertEqual(response.status_code, 200, response.text)
                        self.assertNotEqual(before[1], after[1])
                        if cut == "unseen":
                            self.assertIn(b"Outside edit", observed[0])
                            self.assertNotEqual(observed[0], self.canonical.read_bytes())
                        self.refreshed("Outside edit" if cut == "before" else "Original prompt")
                        self.terminal("settled")

    async def test_after_last_lookup(self):
        for action, cut in product(("update", "remove"), ("reconciliation", "delivered")):
            with self.subTest(action=action, cut=cut):
                async with self.recovery():
                    authority = self.org.workflow_authority
                    publish, lookup = authority.publish_after_supported_change, recovery.RepoRecovery.check_path
                    events = []

                    def observe(instance):
                        result = lookup(instance)
                        events.append("lookup")
                        return result

                    def arrive():
                        if action == "update":
                            self.path.rename(self.root / "published")
                        self.path.mkdir()
                        (self.path / "work").write_text("later")
                        events.append("arrival")

                    def reconcile(**kwargs):
                        if cut == "reconciliation":
                            self.outsider(arrive)
                        result = publish(**kwargs)
                        events.append("reconciled")
                        return result

                    with patch.object(authority, "publish_after_supported_change", reconcile), \
                            patch.object(recovery.RepoRecovery, "check_path", observe):
                        await self.cli(action, False, 200)
                        events.append("delivered")
                        if cut == "delivered":
                            arrive()
                    self.assertEqual(events[-4:], ["lookup", "arrival", "reconciled", "delivered"]
                                     if cut == "reconciliation" else ["lookup", "reconciled", "delivered", "arrival"])
                    self.assertEqual((self.path / "work").read_text(), "later")
                    self.saved(action)
                    self.refreshed()
                    self.terminal("settled")

    async def test_failed_clone_or_pull_is_http_failure_and_cli_nonzero(self):
        for action in ("add", "update"):
            with self.subTest(action=action):
                async with self.recovery():
                    if action == "add":
                        self.canonical.write_text(render_agent_text(replace(self.before, repos=self.peer)))
                        git(self.root, "clone", str(self.new), str(self.path))
                        (self.path / "local").write_text("unpublished")
                    self.new.rename(self.root / "offline-source")
                    with (self.assertLogs("runtime.orchestrator.context_builder", "WARNING")
                          if action == "add" else nullcontext()):
                        response = await self.cli(action, True, 502)
                    self.assertIn("frontmatter entry WAS saved", response.json()["detail"])
                    self.assertIn("clone/pull failed", response.json()["detail"])
                    self.saved(action)
                    self.refreshed()
                    self.assertTrue(self.terminal("unknown").uncertain)
                    if action == "add":
                        self.assertEqual((self.path / "local").read_text(), "unpublished")
                    else:
                        self.assertFalse(self.path.exists())


class ManageRepoTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.git_environment = isolated(self.root)
        self.git_environment.start()
        self.addCleanup(self.git_environment.stop)
        self.origin = self.root / "origin.git"
        self.seed = self.root / "seed"
        self.seed.mkdir()
        git(self.root, "init", "--bare", str(self.origin))
        git(self.seed, "init", "-b", "main")
        (self.seed / "file").write_text("initial\n")
        git(self.seed, "add", "file")
        git(self.seed, "commit", "-m", "initial")
        git(self.seed, "remote", "add", "origin", str(self.origin))
        git(self.seed, "push", "-u", "origin", "main")
        git(self.origin, "symbolic-ref", "HEAD", "refs/heads/main")
        self.paths = OrgPaths(root=self.root / "org-runtime")
        self.workspace = self.paths.workspaces_dir / "worker"
        self.workspace.mkdir(parents=True)
        (self.workspace / "repos").mkdir()
        self.clone = self.workspace / "repos" / "sample"
        git(self.workspace, "clone", str(self.origin), str(self.clone))
        self.linked = self.clone / ".claude" / "worktrees" / "task with spaces"
        git(self.clone, "worktree", "add", "-b", "task", str(self.linked), "HEAD")
        self.paths.agents_dir.mkdir(parents=True)
        self.canonical = self.paths.agents_dir / "worker.md"
        self.save_config({"sample": str(self.origin)})
        self.org = SimpleNamespace(root=self.paths.root, slug="synthetic",
                                   settings=Settings(project_root=self.root), teams_lock=asyncio.Lock())
        self.builder = ContextBuilder(self.org.settings, self.paths, slug=self.org.slug)
        self.interval = SimpleNamespace(validation=nullcontext, canonical_change=nullcontext,
                                        native_disposition=SimpleNamespace(uncertain=False))
        self.active = False
        self.bootstrap_calls = 0

        @asynccontextmanager
        async def writer(*args, **kwargs):
            self.active = True
            try:
                yield self.interval
            finally:
                self.active = False

        def bootstrap(*args, **kwargs):
            if not self.active:
                raise AssertionError("writer released before bootstrap")
            self.bootstrap_calls += 1

        self.patches = [patch.object(agents, "_consumer_writer_interval", writer),
                        patch.object(agents, "ContextBuilder", return_value=self.builder),
                        patch.object(self.builder, "ensure_workspace_ready", side_effect=bootstrap)]
        for mocked in self.patches:
            mocked.start()
            self.addCleanup(mocked.stop)
        self.app = FastAPI()

        @self.app.post("/repos")
        async def endpoint(body: agents.ManageRepoBody) -> dict:
            return await agents.manage_repo("synthetic", "worker", body, self.org)

    def save_config(self, repos: dict[str, str]) -> None:
        self.canonical.write_text(render_agent_text(AgentDef(
            name="worker", team="engineering", role="worker", executor="claude",
            allow_rules=(), repos=repos, enrolled_by=None, enrolled_at_task=None,
            enrolled_at=None, system_prompt="Synthetic worker")))

    async def request(self, action: str, url: str | None = None) -> httpx.Response:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),
                                    base_url="http://synthetic") as client:
            return await client.post("/repos", json={"action": action, "repo_name": "sample",
                                                    "url": url or str(self.origin)})

    async def refused(self, action: str, reason: str) -> None:
        before = self.canonical.read_bytes()
        head = git(self.linked, "rev-parse", "HEAD") if self.linked.exists() else None
        result = await self.request(action)
        self.assertEqual(result.status_code, 409, result.text)
        self.assertIn(str(self.clone), result.json()["detail"])
        self.assertIn("inspect", result.text.lower())
        self.assertIn(reason, result.json()["detail"])
        self.assertEqual(self.canonical.read_bytes(), before)
        self.assertTrue((self.clone / ".git").is_dir())
        if head is not None:
            self.assertEqual(git(self.linked, "rev-parse", "HEAD"), head)
        self.assertEqual(self.bootstrap_calls, 0)
        self.assertFalse(self.active)

    async def test_dirty_linked_worktree_refused_before_config_write(self) -> None:
        for leaf in ("file", "untracked", "submodule-local", "submodule-global", "submodule-ignore"):
            for action in ("remove", "update"):
                with self.subTest(leaf=leaf, action=action):
                    # Independent clones keep a destructive regression in one
                    # subcase from masking the remaining preservation cases.
                    case = ManageRepoTests()
                    case.setUp()
                    try:
                        if leaf.startswith("submodule-"):
                            git(case.linked, "-c", "protocol.file.allow=always", "submodule", "add",
                                str(case.origin), "vendor")
                            git(case.linked, "commit", "-am", "add submodule")
                            git(case.linked, "push", "origin", "HEAD:refs/heads/task")
                            if leaf == "submodule-global":
                                global_config = case.root / "gitconfig"
                                global_config.write_text("[diff]\n\tignoreSubmodules = all\n")
                                case.enterContext(patch.dict("os.environ", {"GIT_CONFIG_GLOBAL": str(global_config)}))
                            else:
                                key = "submodule.vendor.ignore" if leaf == "submodule-ignore" else "diff.ignoreSubmodules"
                                git(case.linked, "config", key, "all")
                            path = case.linked / "vendor" / "file"
                            path.write_text("unsaved\n")
                            self.assertEqual(git(case.linked, "status", "--porcelain", "--untracked-files=all"), "")
                            self.assertIn("M file", git(path.parent, "status", "--porcelain"))
                            self.assertEqual(git(case.linked, "rev-list", "HEAD", "--not", "--remotes"), "")
                        else:
                            path = case.linked / leaf
                            path.write_text("unsaved\n")
                        await case.refused(action, "present")
                        self.assertEqual(path.read_text(), "unsaved\n")
                    finally:
                        case.doCleanups()

    async def test_unpushed_linked_worktree_refused(self) -> None:
        for detached in (False, True):
            with self.subTest(detached=detached):
                if detached:
                    git(self.linked, "checkout", "--detach")
                (self.linked / "file").write_text(f"local {detached}\n")
                git(self.linked, "commit", "-am", "local")
                for action in ("remove", "update"):
                    await self.refused(action, "present")

    async def test_clean_pushed_linked_worktree_preserved(self) -> None:
        for action in ("remove", "update"):
            with self.subTest(action=action):
                if not self.linked.exists():
                    git(self.workspace, "clone", str(self.origin), str(self.clone))
                    git(self.clone, "worktree", "add", "-b", "task", str(self.linked), "origin/task")
                (self.linked / "file").write_text(action + "\n")
                git(self.linked, "commit", "-am", action)
                git(self.linked, "push", "origin", "HEAD:refs/heads/task")
                self.save_config({"sample": str(self.origin)})
                head = git(self.linked, "rev-parse", "HEAD")
                await self.refused(action, "present")
                self.assertEqual(git(self.origin, "rev-parse", "refs/heads/task"), head)
                self.assertEqual((self.linked / "file").read_text(), action + "\n")
                self.assertFalse(self.interval.native_disposition.uncertain)

    async def test_git_failure_refuses_and_preserves_config(self) -> None:
        for metadata in ("missing", "cyclic", "dangling", "lookup-error"):
            for action in ("remove", "update"):
                with self.subTest(metadata=metadata, action=action):
                    case = ManageRepoTests()
                    case.setUp()
                    try:
                        edited = case.linked / "file"
                        edited.write_text("unsaved\n")
                        gitdir = case.clone / ".git"
                        if metadata != "lookup-error":
                            gitdir.rename(case.clone / "saved-git-metadata")
                            if metadata in ("cyclic", "dangling"):
                                gitdir.symlink_to(".git" if metadata == "cyclic" else "absent-git-metadata")
                        real_stat = os.stat

                        def stat(path, *args, **kwargs):
                            if metadata == "lookup-error" and Path(path) == gitdir:
                                raise PermissionError("synthetic unreadable Git metadata")
                            return real_stat(path, *args, **kwargs)

                        before = case.canonical.read_bytes()
                        with patch("os.stat", stat):
                            result = await case.request(action)
                        self.assertEqual(result.status_code, 409, result.text)
                        self.assertIn(str(case.clone), result.json()["detail"])
                        self.assertIn("present", result.json()["detail"])
                        self.assertEqual(case.canonical.read_bytes(), before)
                        self.assertEqual(edited.read_text(), "unsaved\n")
                        self.assertEqual(case.bootstrap_calls, 0)
                        self.assertFalse(case.active)

                    finally:
                        case.doCleanups()

        real_run = subprocess.run
        for command in ("worktree", "status", "rev-list"):
            for failure in ("exit", "timeout", "oserror"):
                with self.subTest(command=command, failure=failure):
                    def run(args, *positional, **kwargs):
                        if command in args:
                            self.assertGreater(kwargs["timeout"], 0)
                            self.assertLessEqual(kwargs["timeout"], 5)
                            if failure == "timeout":
                                raise subprocess.TimeoutExpired(args, kwargs["timeout"])
                            if failure == "oserror":
                                raise OSError("synthetic Git unavailable")
                            if kwargs.get("check"):
                                raise subprocess.CalledProcessError(128, args, output="", stderr="synthetic failure")
                            return subprocess.CompletedProcess(args, 128, stdout="", stderr="synthetic failure")
                        return real_run(args, *positional, **kwargs)
                    with patch("subprocess.run", side_effect=run) as probe:
                        for action in ("remove", "update"):
                            # Refusal precedes every Git probe, including failed discovery.
                            before = self.canonical.read_bytes()
                            result = await self.request(action)
                            self.assertEqual(result.status_code, 409, result.text)
                            self.assertIn(str(self.clone), result.text)
                            probe.assert_not_called()
                            self.assertEqual(self.canonical.read_bytes(), before)
                            self.assertTrue(self.linked.exists())

    async def test_multiple_dependents_preserved(self) -> None:
        other = self.root / "external worktree"
        git(self.clone, "worktree", "add", "--detach", str(other), "HEAD")
        (other / "untracked").write_text("unsaved\n")
        (self.linked / "file").write_text("local\n")
        git(self.linked, "commit", "-am", "local")
        for action in ("remove", "update"):
            before = self.canonical.read_bytes()
            response = await self.request(action)
            self.assertEqual(response.status_code, 409, response.text)
            detail = response.json()["detail"]
            self.assertIn(str(self.clone), detail)
            self.assertIn("present", detail)
            self.assertEqual((other / "untracked").read_text(), "unsaved\n")
            self.assertEqual((self.linked / "file").read_text(), "local\n")
            self.assertEqual(self.canonical.read_bytes(), before)

    async def test_missing_worktree_refuses(self) -> None:
        missing = self.linked.with_name("relocated")
        self.linked.rename(missing)
        for action in ("remove", "update"):
            await self.refused(action, "present")

    async def test_failed_pull_returns_false_and_logs_stderr(self) -> None:
        (self.clone / "local").write_text("local\n")
        git(self.clone, "add", "local")
        git(self.clone, "commit", "-m", "local")
        (self.seed / "remote").write_text("remote\n")
        git(self.seed, "add", "remote")
        git(self.seed, "commit", "-m", "remote")
        git(self.seed, "push", "origin", "main")
        with self.assertLogs("runtime.orchestrator.context_builder", level="WARNING") as logs:
            self.assertFalse(self.builder.clone_repo(self.workspace, "sample", str(self.origin)))
        self.assertIn("fatal:", "\n".join(logs.output))

    async def test_failed_clone_or_pull_drains_before_release(self) -> None:
        for action in ("add", "update"):
            with self.subTest(action=action):
                self.save_config({} if action == "add" else {"sample": str(self.origin)})
                # Existing-clone add exercises a failed pull; update a failed clone.
                url = str(self.root / "missing-origin.git")
                if action == "add":
                    git(self.clone, "remote", "set-url", "origin", url)
                else:
                    self.clone.rename(self.root / "retained")
                response = await self.request(action, url)
                self.assertEqual(response.status_code, 502, response.text)
                self.assertIn("frontmatter entry WAS saved", response.json()["detail"])
                self.assertIn("clone/pull failed", response.json()["detail"])
                self.assertIn(url, self.canonical.read_text())
                self.assertTrue(self.interval.native_disposition.uncertain)
                self.assertFalse(self.active)
                self.assertEqual(self.bootstrap_calls, 1)
                if action == "update":
                    self.assertTrue((self.workspace / "AGENTS.md").is_file())


if __name__ == "__main__":
    unittest.main()
