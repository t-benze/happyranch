"""Opt-in THR-362 disposable runner checks. Never start listeners in --check-only."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, closing, redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
import hashlib
import inspect
import io
import json
import logging
import multiprocessing
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import sqlite3
import stat
import subprocess
import sys
import tempfile
from unittest.mock import patch

import httpx
import uvicorn
import yaml

from runtime.daemon.routes import external_agents
from runtime.infrastructure.db import external_agents as store
from runtime.remote_access.normalization import normalize_request
from scripts.test_agent_retirement import fixture, HEADERS
from scripts.test_attachment_reads import connector, fetch, response, StaticDaemonCredentialProvider
from scripts.test_external_agents import check_source

PREFIX = "/api/v1/orgs/alpha"
FOUNDER = PREFIX + "/external-agents"
NOTES = ("AGENTS.md", "CLAUDE.md")
ROUTES = (
    ("GET", "/external-agents"), ("GET", "/external-agents/EA-17"),
    ("GET", "/external-agents/by-create-key/original-request-17"),
    ("POST", "/external-agents"), ("POST", "/external-agents/EA-17/replace-code"),
    ("POST", "/external-agents/EA-17/cancel"), ("GET", "/external/helper"),
    ("POST", "/external/register"), ("GET", "/external/me"), ("POST", "/external/me/confirm"),
)
REPORT = sys.stdout


def check(condition, label):
    if not condition:
        raise AssertionError(label)


def record(*values):
    print(*values, file=REPORT, flush=True)


def sources():
    check_source()
    for module in (external_agents, external_agents.helper, store, connector, normalize_request):
        path = Path(inspect.getfile(inspect.unwrap(module))).resolve()
        record("loaded", path.relative_to(Path.cwd()))
    workflow = yaml.safe_load(Path(".github/workflows/attachment-focused-qa.yml").read_text())
    selection = workflow[True]["workflow_dispatch"]["inputs"]["selection"]
    check(selection["default"] == "attachment", "default")
    options = ["attachment", "startup", "workflow-sequential", "identity-names", "external-agents"]
    check(selection["options"] == options, "fixed selections")
    jobs = workflow["jobs"]
    ordinary = jobs["attachment-focused"]
    fallback = next(step for step in ordinary["steps"] if step.get("name", "").startswith("Run fixed ordinary"))

    def selected(item, value):
        terms = item["if"].removeprefix("$" + "{{ ").removesuffix(" }}").split(" && ")
        for term in terms:
            op, name = re.fullmatch(r"inputs.selection (==|!=) '([a-z-]+)'", term).groups()
            if (value == name) != (op == "=="):
                return False
        return True

    for value in ["", *options]:
        expected = value if value in ("workflow-sequential", "external-agents") else "attachment-focused"
        check([key for key in jobs if selected(jobs[key], value)] == [expected], "exclusive dispatch")
        check((selected(ordinary, value) and selected(fallback, value)) == (value in {"", "attachment"}),
              "ordinary fallback")
    check(not selected(fallback, "external-agents"), "explicit fallback exclusion")
    record("dispatch matrix 6/6")


def gateway():
    reads = []
    connections = []
    decisions = []
    original = StaticDaemonCredentialProvider.read_bearer

    def observe_read(provider):
        reads.append(True)
        return original(provider)

    with connector(response(2)) as site, patch.object(StaticDaemonCredentialProvider, "read_bearer", observe_read):
        decide = site.gateway.decide
        accept = site.upstream.get_request

        def observe_decision(request, ctx):
            target = normalize_request(request)
            match = ctx.policy.allowlist.match(target.method, target.path)
            result = decide(request, ctx)
            decisions.append((request.path, request.query, target.method, target.path, target.query,
                              ctx.policy.default_behavior, bool(match), result.audit_category))
            return result

        def observe_connection():
            item = accept()
            connections.append(True)
            return item

        def probe(method, raw, allowed):
            before = (len(reads), len(connections), len(site.upstream.requests))
            n = len(decisions)
            status, _, body = fetch(site, raw, method=method)
            check(len(decisions) == n+1, "one gateway decision")
            path, _, query = raw.partition("?")
            check(decisions[-1][:-1] == (path, query or None, method, path, query or None,
                                         "deny_unclassified", allowed), "frame and policy")
            actual = (len(reads), len(connections), len(site.upstream.requests))
            check(actual == tuple(count+int(allowed) for count in before), "provider and upstream effects")
            if allowed:
                check(status == 200 and body == b"xx" and decisions[-1][-1] == "allowed_request", "neighbor")
            else:
                check(status == 403 and decisions[-1][-1] in {"unclassified_denied", "route_denied"}
                      and json.loads(body) == {"error": decisions[-1][-1]}, "policy refusal")

        with patch.object(site.gateway, "decide", observe_decision), patch.object(site.upstream, "get_request",
                                                                                 observe_connection):
            for method, route in (*ROUTES, ("POST", "/guests/mcp")):
                for base in (PREFIX, ""):
                    for end in ("", "/", "?page=1", "/?page=1"):
                        probe(method, base+route+end, False)
                for end in ("", "/messages"):
                    probe("GET", PREFIX+"/threads/THR-17"+end, True)
    check(len(decisions) == 110 and len(reads) == len(connections) == 22, "gateway totals")
    record("R4 managed 88 denied 0 reads/connections/requests, 22 allowed controls, connector closed")


class Clients:
    def __init__(self, root):
        self.root = root
        self.registry = {}
        self.counts = {"claude": 0, "codex": 0}
        self.tools = root / "tools"
        self.tools.mkdir()
        self.program = (f"#!{sys.executable} -I\n".encode()
                        + Path("scripts/external_registration_stub.py").read_bytes())
        compile(self.program, "stub", "exec")
        for name in ("claude", "codex", "curl", "mv", "cat"):
            path = self.tools / name
            path.write_bytes(self.program)
            path.chmod(0o700)
            if name in self.counts:
                self.registry[name] = path
        for name in "sh wc awk grep cmp cut mkdir chmod rm rmdir sed".split():
            path = Path("/bin/sh") if name == "sh" else Path(shutil.which(name, path="/usr/bin:/bin"))
            (self.tools / name).symlink_to(path)

    def resolve(self, name, action, program):
        check(name in self.counts and self.registry.get(name) == program, "registered CLI")
        check(action in {"setup", "register", "whoami", "usage"}, "explicit plan")
        for path in (program, self.tools / "curl", self.tools / "mv", self.tools / "cat"):
            check(path == self.tools / path.name and not path.is_symlink() and path.read_bytes() == self.program
                  and stat.S_IMODE(path.stat().st_mode) == 0o700, "fixed executable")
        check(program.name == name, "client identity")
        return program

    def controls(self):
        for client, action, executable in (("codex", None, "codex"), ("codex", "setup", "claude"),
                                           ("other", "setup", "codex"), ("claude", "extra", "claude")):
            try:
                self.resolve(client, action, self.tools / executable)
            except AssertionError:
                continue
            raise AssertionError("negative registry control")
        record("stub registry and plan refusals 4/4, no invocation")

    async def run(self, folder, client, action, expected, *, prompt="", url="", cut=""):
        program = self.resolve(client, action, self.registry[client])
        plan = dict(program=str(program), client=client, action=action, prompt=prompt, url=url)
        log = self.root / "receipts"
        log.write_text("")
        env = dict(PATH=str(self.tools), HOME=str(self.root), XDG_CONFIG_HOME=str(self.root/"config"),
                   TMPDIR=str(self.root), RECEIPTS=str(log), CUT=cut, LC_ALL="C")
        proc = await asyncio.create_subprocess_exec(
            program, cwd=folder, env=env, start_new_session=True, stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, limit=65536)
        try:
            out, err = await asyncio.wait_for(proc.communicate(json.dumps(plan).encode()), 60)
        except BaseException:
            if proc.returncode is None:
                os.killpg(proc.pid, signal.SIGKILL)
                await proc.wait()
            raise
        marks = log.read_text().splitlines()
        if not marks or proc.returncode != expected:
            record("unexpected client exit", client, action, proc.returncode, "expected", expected,
                   "steps", len(marks))
        check(marks[0] == client+"-"+action and marks.count("sh") == 1, "stub identity and shell count")
        if action == "setup":
            check(marks[1:4] == ["curl", "curl-helper", "exit-0"], "download command")
        check(proc.returncode == expected and marks[-1] == "exit-"+str(expected), "observed helper exit")
        check(len(out)+len(err) < 16384 and not re.search(rb"hrsetup_|hrext_|Authorization:", out+err),
              "bounded redacted output")
        if expected and cut not in {"partial", "between"}:
            check(not out and err and len([x for x in err.splitlines()
                  if not x.startswith((b"Keep ", b"Warning:"))]) == 1, "single refusal")
        if expected in {3, 4}:
            check(b"sh hr-agent register" in err, "recovery advice")
        if not expected:
            check(b"Copying or syncing" in err and "header-file" in marks, "private header and warning")
        self.counts[client] += 1
        return marks, out, err


def mode(path):
    return stat.S_IMODE(path.stat().st_mode)


class Boundary:
    """Observe actual request boundaries. Never manufacture a product reply."""

    def __init__(self, app, database):
        self.app = app
        self.database = database
        self.port = None
        self.failures = []
        self.visits = []
        self.plan = {}
        self.pending = None
        self.writes = []
        self.issued = b""
        self.temp = None
        self.fresh = False
        self.folder = None
        self.aid = None

    def state(self):
        with closing(sqlite3.connect(self.database, timeout=1)) as reader:
            row = reader.execute("SELECT state FROM external_agents WHERE agent_id=?", (self.aid,)).fetchone()
            return row[0] if row else None

    def expire(self):
        with closing(sqlite3.connect(self.database, timeout=1)) as writer:
            with writer:
                cursor = writer.execute("UPDATE external_agents SET setup_expires_at=? WHERE agent_id=? "
                                        "AND state IN ('pending','claimed')",
                                        ((datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat(), self.aid))
                check(cursor.rowcount == 1, "expiry fixture")

    def files(self):
        private = self.folder / ".happyranch"
        identity = private / "identity"
        check((private/"auth").read_bytes() == self.issued and mode(private/"auth") == 0o600,
              "retained installed login")
        check(mode(identity) == 0o600, "private identity")
        check(json.loads(identity.read_bytes()) == dict(org="alpha", agent_id=self.aid, name=self.aid_name,
              address=f"http://127.0.0.1:{self.port}"), "identity contents")
        for name in NOTES:
            path = self.folder / name
            content = path.read_bytes()
            check(mode(path) == 0o644 and content.count(b"<!-- HappyRanch begin -->") == 1
                  and content.count(b"<!-- HappyRanch end -->") == 1
                  and content.count(self.aid.encode()) == 1 and b"alpha" in content
                  and b"hrext_" not in content and b"hrsetup_" not in content, "complete marked note")
            if self.seeded:
                check(content.startswith("前\n".encode()) and content.endswith("\n後".encode()),
                      "preserved bytes around note")

    def observe(self, route, scope):
        private = self.folder / ".happyranch"
        auth = private / "auth"
        if route == "register":
            if self.fresh:
                check(not (private/"identity").exists() and all(not (self.folder/n).exists() for n in NOTES),
                      "no early identity or notes")
            check(mode(self.folder/"hr-agent") == 0o644 and mode(private) == 0o700, "project modes")
            check(mode(private/"origin") == 0o600 and (private/"origin").read_bytes() == b"alpha\n",
                  "origin before redeem")
            check(mode(private/".gitignore") == 0o644 and (private/".gitignore").read_bytes() == b"*\n"
                  and not auth.exists(), "ignore before redeem")
        if route in {"me", "me/confirm"} and self.issued:
            check(auth.read_bytes() == self.issued and mode(auth) == 0o600, "same installed login")
            check(dict(scope["headers"])[b"authorization"] == self.issued.split(b": ", 1)[1].strip(),
                  "scoped transport")
            if self.temp:
                check(os.path.samestat(self.temp, auth.stat()), "temp inode installed")
                # The first contact observes the rename. Later folder trials
                # deliberately remove and restore this file or copy it.
                self.temp = None
            if route == "me" and self.fresh:
                check(not (private/"identity").exists() and all(not (self.folder/n).exists() for n in NOTES),
                      "me precedes project files")
                self.fresh = False
            if route == "me/confirm":
                self.files()
                if not any(r == "me/confirm" for _, r, _, _ in self.writes):
                    check(self.state() == "claimed", "claimed until first confirmation")

    async def __call__(self, scope, receive, send):
        if "/external/" not in scope["path"]:
            return await self.app(scope, receive, send)
        route = scope["path"].split("/external/")[1]
        self.visits.append(route)
        ordinal = len(self.visits)
        action = self.plan.pop(ordinal, "")
        try:
            if self.folder is not None:
                self.observe(route, scope)
            if action.startswith("expire"):
                self.expire()
                action = action.removeprefix("expire")
            transport = receive.__self__.transport
            frames = []
            while not frames or frames[-1].get("more_body"):
                frames.append(await asyncio.wait_for(receive(), 5))
                check(frames[-1]["type"] == "http.request", "request arrived")
            parked = asyncio.Event()

            async def replay():
                if frames:
                    return frames.pop(0)
                await parked.wait()
                return {"type": "http.disconnect"}

            withhold = action.endswith("-silent")
            action = action.removesuffix("-silent")
            if action in {"drop", "hold", "first", "last"}:
                transport.close()
                if action == "drop":
                    return
                self.pending = (asyncio.Event(), asyncio.Event())
                release, done = self.pending
                await asyncio.wait_for(release.wait(), 30)
            elif self.pending and route == "me/confirm" and action == "second":
                await self.release()

            messages = []

            async def collect(message):
                messages.append(message)

            await self.app(scope, replay, collect)
            check(messages and messages[0]["type"] == "http.response.start"
                  and not messages[-1].get("more_body", False), "handler completed")
            start = messages[0]
            headers = dict(start["headers"])
            check(headers[b"cache-control"] == b"no-store" and headers[b"x-hr-min-version"] == b"1",
                  "version and cache")
            body = b"".join(m.get("body", b"") for m in messages[1:])
            if self.aid and route != "helper":
                self.writes.append((ordinal, route, start["status"], self.state()))
            if route == "register" and start["status"] == 200:
                self.issued = body
                check(self.state() == "claimed", "independent claim")
            if action in {"hold", "first", "last"}:
                done.set()
                return
            if action == "then-first":
                await self.release()
            if action == "lose" or withhold:
                transport.close()
                return
            if action == "version":
                start["headers"] = [(k, b"2" if k == b"x-hr-min-version" else v) for k, v in start["headers"]]
            await send(start)
            if route == "register" and start["status"] == 200 and self.folder is not None:
                await send(dict(type="http.response.body", body=body[:-1], more_body=True))
                if action == "short":
                    transport.close()
                    return
                if action != "save":
                    async with asyncio.timeout(3):
                        while not (temps := list((self.folder/".happyranch").glob(".setup-*/reply"))):
                            await asyncio.sleep(.01)
                    check(len(temps) == 1 and mode(temps[0]) == 0o600
                          and not (self.folder/".happyranch/auth").exists(), "held private transfer")
                    self.temp = temps[0].stat()
                await send(dict(type="http.response.body", body=body[-1:]))
            else:
                for message in messages[1:]:
                    await send(message)
        except Exception as error:
            self.failures.append((ordinal, type(error).__name__, inspect.trace()[-1].lineno))
            record("boundary failure", *self.failures[-1])
            raise

    async def release(self):
        release, done = self.pending
        release.set()
        await asyncio.wait_for(done.wait(), 10)
        self.pending = None


@asynccontextmanager
async def serve(root, slug="alpha"):
    with closing(socket.socket()) as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        listener.listen(16)
        with patch.dict(os.environ, {"HAPPYRANCH_DAEMON_PORT": str(port)}):
            async with fixture(root, slug=slug) as (org, client):
                app = client._transport.app
                check(app.state.daemon.settings.daemon_port == port, "effective server port")
                (root/"home"/"daemon.port").write_text(str(port))
                site = Boundary(app, org.db.db_path)
                site.port = port
                site.origin = f"http://127.0.0.1:{port}"
                site.url = site.origin + PREFIX.replace("alpha", slug) + "/external/helper"
                server = uvicorn.Server(uvicorn.Config(site, lifespan="off", http="h11", access_log=False,
                                                       log_config=None, timeout_graceful_shutdown=5))
                serving = asyncio.create_task(server.serve(sockets=[listener]))
                try:
                    async with asyncio.timeout(10):
                        while not server.started and not serving.done():
                            await asyncio.sleep(.01)
                    check(server.started, "uvicorn ready")
                    async with httpx.AsyncClient(base_url=site.origin, headers=HEADERS,
                                                 trust_env=False, timeout=15) as founder:
                        site.founder = founder
                        yield site
                finally:
                    if site.pending:
                        site.pending[0].set()
                    server.should_exit = True
                    await asyncio.wait_for(serving, 10)
                    check(not site.failures and not server.server_state.tasks, "observations and joined shutdown")
    with closing(socket.socket()) as probe:
        probe.settimeout(1)
        check(probe.connect_ex(("127.0.0.1", port)) != 0, "listener stopped")


def alternate_process(pipe, root, slug):
    # A fixture owns process-wide daemon settings until it has closed.
    async def run():
        async with serve(root, slug) as site:
            pipe.send((site.url, site.port))
            while True:
                if not pipe.poll():
                    await asyncio.sleep(.02)
                    continue
                command = pipe.recv()
                if command == "stop":
                    break
                check(command == "visits", "alternate request")
                pipe.send(site.visits.copy())

    capture = io.StringIO()
    with pipe, redirect_stdout(capture), redirect_stderr(capture):
        logging.basicConfig(level=logging.WARNING, stream=capture, force=True)
        try:
            asyncio.run(run())
            check(not re.search(r"hrsetup_|hrext_|Authorization:", capture.getvalue()), "alternate logs")
        except Exception:
            raise SystemExit(1) from None


@asynccontextmanager
async def alternate(root, slug="alpha"):
    context = multiprocessing.get_context("spawn")
    parent, child = context.Pipe()
    process = context.Process(target=alternate_process, args=(child, root, slug))

    class Observer:
        @property
        def visits(self):
            parent.send("visits")
            check(parent.poll(5), "alternate observation")
            return parent.recv()

    with parent, child, closing(process):
        process.start()
        child.close()
        try:
            check(await asyncio.to_thread(parent.poll, 30), "alternate startup")
            observer = Observer()
            observer.url, observer.port = parent.recv()
            yield observer
        finally:
            try:
                if process.is_alive():
                    parent.send("stop")
                await asyncio.to_thread(process.join, 30)
            finally:
                if process.is_alive():
                    process.kill()
                    process.join(5)
                check(process.exitcode == 0, "alternate joined")


async def issue(site, name, replace=False):
    request = dict(name=name, create_key=name)
    result = await site.founder.post(FOUNDER, json=request)
    check(result.status_code == 200, "founder issued")
    row = result.json()
    if replace:
        result = await site.founder.post(FOUNDER+"/"+row["agent_id"]+"/replace-code", json={"setup_rev": 1})
        check(result.status_code == 200 and result.json()["prompt"] != row["prompt"], "replacement")
        row = result.json()
    return row


def project(site, root, row, seeded=False):
    folder = root/row["name"]
    folder.mkdir(mode=0o700)
    site.folder = folder
    site.aid = row["agent_id"]
    site.aid_name = row["name"]
    site.issued = b""
    site.temp = None
    site.fresh = not seeded
    site.seeded = seeded
    site.visits.clear()
    site.writes.clear()
    check(not site.pending and not site.plan and not site.failures, "previous case closed")
    if seeded:
        for name in NOTES:
            (folder/name).write_text("前\n<!-- HappyRanch begin -->\nold\n<!-- HappyRanch end -->\n後")
        private = folder/".happyranch"
        private.mkdir(mode=0o700)
        (private/"sentinel").write_bytes(b"untouched")
    return folder


async def truth(site, expected):
    row = (await site.founder.get(FOUNDER+"/"+site.aid)).json()
    by_key = (await site.founder.get(FOUNDER+"/by-create-key/"+site.aid_name)).json()
    check(row == by_key and row["state"] == expected == site.state() and not row["live_grants"], "durable truth")
    with closing(sqlite3.connect(site.database, timeout=1)) as reader:
        audits = reader.execute("SELECT * FROM audit_log WHERE task_id=? ORDER BY id",
                                ("external_agents:"+site.aid,)).fetchall()
        evidence = str(audits).encode()
        check(evidence.count(b"external_agent_registration_started") == 1
              and evidence.count(b"external_agent_code_replaced") == row["setup_rev"] - 1
              and evidence.count(b"external_agent_claimed") == int(bool(site.issued))
              and evidence.count(b"external_agent_registered") == int(expected == "registered")
              and evidence.count(b"external_agent_ended") == int(expected == "ended")
              and b"hrsetup_" not in evidence and b"hrext_" not in evidence, "audit effects")
        if site.issued:
            token = site.issued.strip().split()[-1]
            check(hashlib.sha256(token).hexdigest().encode() not in evidence, "digest absent")


async def success(site, clients, name, folder, action, prompt="", *, cut=""):
    marks, out, err = await clients.run(folder, name, action, 0, prompt=prompt, url=site.url, cut=cut)
    check(json.loads(out) == dict(org="alpha", name=site.aid_name, agent_id=site.aid, state="registered"),
          "observed registered result")
    site.files()
    await truth(site, "registered")
    return marks, err


async def basic(site, clients, name):
    row = await issue(site, name, replace=name == "claude")
    folder = project(site, clients.root, row)
    marks, _ = await success(site, clients, name, folder, "setup", row["prompt"])
    check(site.visits == ["helper", "register", "me", "me/confirm"] and marks.count("atomic-auth") == 1
          and marks.count("header-file") == 2 and site.writes[-1][-1] == "registered", "H1 ordered setup")
    await success(site, clients, name, folder, "whoami")
    check(site.visits[4:] == ["me"], "whoami is read only")
    record("H1", name, "setup=0 whoami=0 atomic install, header file, 5 requests")
    return folder


async def folders(site, other, beta, clients):
    client = "claude"
    folder = site.folder
    private = folder/".happyranch"
    helper = folder/"hr-agent"
    original = helper.read_bytes()
    second = await issue(site, "unused")
    counts = lambda: (len(site.visits), len(other.visits), len(beta.visits))
    for path in (private/"origin", private/"auth"):
        keep = path.read_bytes()
        for trial in ("missing", "empty", "malformed", "unreadable"):
            if trial == "missing" and path.name == "auth":
                continue
            if trial == "missing":
                path.unlink()
            elif trial == "unreadable":
                path.chmod(0)
                check(not os.access(path, os.R_OK), "effective refusal")
            else:
                path.write_bytes(b"" if trial == "empty" else b"invalid\n")
            before = counts()
            for action in ("whoami", "register"):
                _, _, err = await clients.run(folder, client, action, 1)
                check(b"Cannot verify" in err and counts() == before, "local refusal")
            if path.name == "auth":
                await clients.run(folder, client, "setup", 1, prompt=second["prompt"], url=site.url)
                check(counts() == (before[0]+1, *before[1:]) and site.visits[-1] == "helper", "no replacement")
            if trial == "unreadable":
                check(mode(path) == 0, "unreadable mode preserved")
                path.chmod(0o600)
                check(path.read_bytes() == keep, "unreadable bytes preserved")
            elif trial == "missing":
                check(not path.exists(), "missing preserved")
            else:
                check(path.read_bytes() == (b"" if trial == "empty" else b"invalid\n"), "invalid preserved")
            path.write_bytes(keep)
            path.chmod(0o600)
    async with httpx.AsyncClient(timeout=15, trust_env=False) as http:
        helper.write_bytes((await http.get(beta.url)).content)
        before = counts()
        for action in ("register", "whoami"):
            _, _, err = await clients.run(folder, client, action, 1)
            check(counts() == before and b"organization alpha" in err and b"organization beta" in err
                  and beta.url.replace("beta", "alpha").encode() in err, "wrong organization")
        auth = private/"auth"
        keep = auth.read_bytes()
        auth.unlink()
        _, _, err = await clients.run(folder, client, "register", 1)
        check(counts() == before and b"organization beta" in err, "mismatch without login")
        auth.write_bytes(keep)
        auth.chmod(0o600)
        helper.write_bytes((await http.get(other.url)).content)
        for action in ("register", "whoami"):
            _, _, err = await clients.run(folder, client, action, 1)
            check(b"did not recognise" in err and b"Remove" in err and b"shown as ended" in err,
                  "foreign installation")
        check(other.visits[-2:] == ["me", "me"], "no alternate credentials")
    helper.write_bytes(original)
    empty = clients.root/"empty"
    empty.mkdir()
    (empty/"hr-agent").write_bytes(original)
    before = counts()
    await clients.run(empty, client, "whoami", 1)
    check(counts() == before and not (empty/".happyranch").exists(), "empty folder")
    await success(site, clients, client, folder, "whoami")
    copy = shutil.copytree(folder, clients.root/"copy")
    site.folder = copy
    await success(site, clients, client, copy, "whoami")
    site.folder = folder
    (folder/NOTES[0]).unlink()
    before = len(site.visits)
    await success(site, clients, client, folder, "setup", second["prompt"])
    (folder/NOTES[1]).unlink()
    await success(site, clients, client, folder, "register")
    check(site.visits[before:] == ["helper", "me", "me"], "repair without issue or confirm")
    moved = project(site, clients.root, second)
    await success(site, clients, "codex", moved, "setup", second["prompt"])
    record("H2 origin, auth, foreign org and installation, copy, repair and unused second code")


async def lost(site, clients):
    for index, (action, status, state) in enumerate((
        ("drop", 4, "pending"), ("hold", 4, "claimed"), ("late", 4, "ended"),
        ("lose", 4, "claimed"), ("short", 4, "claimed"), ("save", 1, "claimed"),
        ("auth", 1, "claimed"), ("refuse", 1, "pending"), ("refuse", 1, "pending"),
    )):
        row = await issue(site, f"lost-{index}")
        folder = project(site, clients.root, row, seeded=index % 2 == 0)
        private = folder/".happyranch"
        originals = [(folder/n).read_bytes() for n in NOTES] if site.seeded else []
        prompt = row["prompt"]
        if action == "refuse":
            prompt = re.sub(r"hrsetup_[A-Z2-7]{26}", "hrsetup_"+"A"*26, prompt)
        elif action != "auth":
            site.plan = {2: "hold" if action == "late" else action}
        marks, _, _ = await clients.run(folder, "codex", "setup", status, prompt=prompt, url=site.url, cut=action)
        check(site.visits == ["helper", "register"] and not (private/"auth").exists(), "no login published")
        if action in {"hold", "late"}:
            await truth(site, "pending")
            if action == "late":
                site.expire()
            await site.release()
        if action == "refuse":
            check(private.exists() == site.seeded and not (private/"origin").exists()
                  and not (private/".gitignore").exists() and (folder/"hr-agent").is_file(),
                  "only definite refusal cleans new files")
        else:
            check((private/"origin").is_file() and (private/".gitignore").is_file(), "uncertainty retained")
        if site.seeded:
            check((private/"sentinel").read_bytes() == b"untouched", "unrelated data")
            check([(folder/n).read_bytes() for n in NOTES] == originals, "preexisting notes preserved")
        if action in {"save", "auth"}:
            check(("save-refused" if action == "save" else "rename-refused") in marks, "actual disk cut")
        if action == "short":
            check("short-transfer" in marks, "client observed incomplete transfer")
        await truth(site, state)
        if state == "pending":
            await success(site, clients, "codex", folder, "setup", row["prompt"])
        elif state == "claimed":
            site.expire()
            await truth(site, "ended")
        record("H3 redeem", action, status, state)


async def writes(site, clients):
    for index, cut in enumerate((".gitignore", "origin", "identity", *NOTES, "between", "me", "partial",
                                 "directory", "identity", *NOTES, "me")):
        row = await issue(site, f"write-{index}")
        folder = project(site, clients.root, row, seeded=True)
        if cut == "partial":
            site.seeded = False
            (folder/"AGENTS.md").write_bytes("existing 手".encode())
        original_notes = [(folder/n).read_bytes() for n in NOTES]
        if cut == "directory":
            (folder/".happyranch").chmod(0o500)
            check(not os.access(folder/".happyranch", os.W_OK), "effective directory refusal")
        if cut == "me":
            site.plan = {3: "lose"}
        status = 4 if cut == "me" else 1
        marks, _, _ = await clients.run(folder, "claude", "setup", status, prompt=row["prompt"], url=site.url, cut=cut)
        if cut == "directory":
            (folder/".happyranch").chmod(0o700)
        elif cut != "me":
            check((cut if cut in {"between","partial"} else "rename-refused") in marks, "real publication failure")
        if cut == "partial":
            check((folder/"AGENTS.md").read_bytes() == "existing 手".encode(), "partial file not published")
        if cut == "between":
            check(b"\nold\n" not in (folder/NOTES[0]).read_bytes() and b"\nold\n" in (folder/NOTES[1]).read_bytes(),
                  "one note published")
        if cut in {"directory", ".gitignore", "origin", "me", "identity"}:
            check(not (folder/".happyranch/identity").exists()
                  and [(folder/n).read_bytes() for n in NOTES] == original_notes, "no early publication")
        pending = index < 2 or cut == "directory"
        check(site.visits == (["helper"] if pending else ["helper","register","me"]), "stop before confirm")
        await truth(site, "pending" if pending else "claimed")
        if not pending:
            check((folder/".happyranch/auth").read_bytes() == site.issued, "saved login")
        check((folder/".happyranch/sentinel").read_bytes() == b"untouched", "sentinel preserved")
        if index > 8:
            site.expire()
            _, _, err = await clients.run(folder, "claude", "register", 1)
            check(b"did not recognise" in err and site.visits[-1] == "me"
                  and site.visits.count("register") == 1 and "me/confirm" not in site.visits
                  and (folder/".happyranch/auth").read_bytes() == site.issued, "expired repair")
            await truth(site, "ended")
            record("H3 publication", index, status, "expired resume=1")
            continue
        await success(site, clients, "claude", folder, "setup" if pending else "register", row["prompt"] if pending else "")
        check(site.visits.count("register") == 1 and site.visits.count("me/confirm") == 1, "single repair")
        if cut in {"partial", "between"}:
            repaired = [(folder/n).read_bytes() for n in NOTES]
            if cut == "partial":
                check(repaired[0].endswith(original_notes[0]), "retained unmarked bytes")
            await success(site, clients, "claude", folder, "register")
            check([(folder/n).read_bytes() for n in NOTES] == repaired
                  and site.visits[-1] == "me" and site.visits.count("me/confirm") == 1, "stable repair")
        record("H3 publication", index, status, "resume=0")


async def confirmation(site, clients):
    schedules = [
        (["lose", ""], 0, "registered"),
        (["drop", "", ""], 0, "registered"),
        (["first", "", "second"], 0, "registered"),
        (["last", "", "then-first"], 0, "registered"),
        (["first", "", "second-silent"], 4, "registered"),
        (["last", "", "then-first-silent"], 4, "registered"),
        (["lose", "lose"], 4, "registered"),
        (["drop", "lose"], 4, "claimed"),
        (["drop", "", "drop"], 4, "claimed"),
        (["drop", "", "lose"], 4, "registered"),
        (["expire"], 1, "ended"),
        (["expirelose", ""], 1, "ended"),
        (["drop", "expire"], 1, "ended"),
        (["drop", "expirelose"], 4, "ended"),
        (["drop", "", "expire"], 1, "ended"),
        (["drop", "", "expirelose"], 4, "ended"),
    ]
    for index, (actions, status, state) in enumerate(schedules):
        row = await issue(site, f"confirm-{index}")
        folder = project(site, clients.root, row)
        site.plan = dict(enumerate(actions, 4))
        _, _, err = await clients.run(folder, "codex", "setup", status, prompt=row["prompt"], url=site.url)
        check(site.visits == ["helper", "register", "me"] + ["me/confirm", "me", "me/confirm"][:len(actions)]
              and not site.plan and not site.pending, "bounded reconciliation")
        expired = False
        for n, action in enumerate(actions, 4):
            expired |= action.startswith("expire")
            expected = [] if action == "drop" else [401 if expired else 200]
            check([code for ordinal, _, code, _ in site.writes if ordinal == n] == expected,
                  "independent reply before delivery cut")
        if actions[0] in {"first", "last"}:
            order = [n for n, route, _, _ in site.writes if route == "me/confirm"]
            check(order == ([4, 6] if actions[0] == "first" else [6, 4]), "actual writer order")
        if status == 1:
            check(b"did not recognise" in err, "definite refusal")
        await truth(site, state)
        site.files()
        if status:
            before = len(site.visits)
            if state == "ended":
                await clients.run(folder, "codex", "register", 1)
            else:
                await success(site, clients, "codex", folder, "register")
            check(site.visits[before:] == (["me", "me/confirm"] if state == "claimed" else ["me"]),
                  "explicit resume")
        record("H4", index, "exit", status, state, "requests", len(actions))


async def advice(site, clients):
    row = await issue(site, "Dropbox-project")
    folder = project(site, clients.root, row)
    subprocess.run(["git", "init", "-q", str(folder)], check=True, timeout=5)
    _, err = await success(site, clients, "codex", folder, "setup", row["prompt"])
    check(b"Git work tree" in err and b"synced folder" in err, "location warnings")
    subprocess.run(["git", "check-ignore", "-q", ".happyranch/auth"], cwd=folder, timeout=5, check=True)
    n = len(site.visits)
    await clients.run(folder, "codex", "usage", 2)
    check(len(site.visits) == n, "usage local")
    site.plan = {n+1: "version"}
    _, _, err = await clients.run(folder, "codex", "whoami", 1)
    check(("curl -fsS -o hr-agent "+site.url).encode() in err, "redownload advice")
    helper = folder/"hr-agent"
    original = helper.read_text()
    port_file = clients.root/".happyranch/daemon.port"
    with closing(socket.socket()) as reserved:
        reserved.bind(("127.0.0.1", 0))
        dead = reserved.getsockname()[1]
        helper.write_text(original.replace(f"port={site.port}\n", f"port={dead}\n"))
        for value, attempts in ((None, 1), ("bad", 1), (str(dead), 2)):
            if value is None:
                port_file.unlink()
            else:
                port_file.write_text(value)
            before = len(site.visits)
            marks, _, _ = await clients.run(folder, "codex", "whoami", 3)
            check(marks.count("curl-me") == attempts and len(site.visits) == before, "unreachable")
        port_file.write_text(str(site.port))
        marks, _ = await success(site, clients, "codex", folder, "whoami")
        check(marks.count("curl-me") == 2, "one moved-port retry")
        helper.write_text(original)
    record("H5 usage=2 version=1 unreachable=3 moved=0 Git and sync warnings")


async def hosted(root, clients):
    async with serve(root/"primary") as site:
        for client in ("codex", "claude"):
            await basic(site, clients, client)
        if sys.platform == "darwin":
            return
        async with alternate(root/"alternate") as other, alternate(root/"beta", "beta") as beta:
            ports = root/".happyranch"
            ports.mkdir()
            (ports/"daemon.port").write_text(str(other.port))
            await folders(site, other, beta, clients)
            before = len(other.visits), len(beta.visits)
            await lost(site, clients)
            await writes(site, clients)
            await confirmation(site, clients)
            check(before == (len(other.visits), len(beta.visits)), "no fallback after receipt")
            await advice(site, clients)
            # Observe the actual validation failure and sanitized error logger.
            async with httpx.AsyncClient(timeout=15, trust_env=False) as http:
                site.folder = None
                invalid = await http.post(site.origin+PREFIX+"/external/register", json={"unexpected": "malformed"})
                check(invalid.status_code == 422 and b"malformed" not in invalid.content, "validation")
            with patch.object(store.ExternalAgentsMixin, "external_agent", side_effect=ValueError("exception-marker")):
                failure = await site.founder.get(FOUNDER+"/"+site.aid)
                check(failure.status_code == 500 and b"exception-marker" not in failure.content, "error redaction")


def main():
    sources()
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp).resolve()
        clients = Clients(root)
        clients.controls()
        if sys.argv[1:] == ["--check-only"]:
            return
        check(len(sys.argv) == 1 and os.environ.get("HOSTED") == "github-hosted", "hosted only")
        check(sys.version_info[:2] == (3, 14) and os.geteuid() != 0, "non-root frozen Python")
        check((sys.platform, os.environ["RUNNER_OS"]) in {("linux", "Linux"), ("darwin", "macOS")}, "platform")
        sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, timeout=5).strip()
        check(sha == os.environ["EXPECTED_SHA"] and re.fullmatch("[a-f0-9]{40}", sha), "source pin")
        record("source", sha, sys.platform, sys.version.split()[0], uvicorn.__version__)
        capture = io.StringIO()
        with redirect_stderr(capture), redirect_stdout(capture):
            logging.basicConfig(level=logging.WARNING, stream=capture, force=True)
            if sys.platform == "linux":
                gateway()
            asyncio.run(hosted(root, clients))
        logs = capture.getvalue()
        check(not re.search(r"hrsetup_|hrext_|Authorization:|synthetic-founder-token", logs), "log boundary")
        if sys.platform == "linux":
            check("External setup code refused" in logs and "Local registration request failed" in logs
                  and "exception-marker" not in logs, "observed warning and exception")
        record("verified stub invocations", clients.counts)
    check(not root.exists(), "private scratch removed")
    record("state closed, listener ports released, scratch absent")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        record("FAILED", type(exc).__name__, [entry.lineno for entry in inspect.trace()
                                               if entry.filename == __file__])
        sys.exit(1)
