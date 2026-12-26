"""Private R only. The peer is a simulated server on three actual OS pipes."""
import errno
import json
import os
import select
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from types import SimpleNamespace

import pytest

from runtime.daemon.subthread_exchange import Evidence, Prepared
from runtime.daemon.subthread_input import Admission, Reply, SubthreadAttempt
from runtime.infrastructure.subthread_history import SubthreadHistory, Unavailable
from scripts.test_subthread_input import (
    LATE, LEAD, QUESTION, SID, compose, parent_run, post, rights, seed, state, venue,
)


def wire(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


class Owner:
    def __init__(self, history, name="one", **changes):
        self.history = history
        self.grant = replace(Admission(history.digest, "child", name, ("keeper",), QUESTION,
                                       "opening", "keeper", 2, ()), **changes)
        self.lock = threading.Lock()
        self.ids = {SID, "previous"}
        self.evidence = Evidence(
            attempt=name, generation=1, build="verified", config="fixed", dependencies="locked",
            inputs="clean", hooks="empty", mandatory_passed=True, isolated=True,
            injection_free=True, deadline=time.monotonic() + 60, model="assigned",
            provider="synthetic", effort="high", cwd="/fixture", roots=("/fixture",),
            approval="never", reviewer="user", sandbox=b'{"type":"readOnly","networkAccess":false}',
            profile=b'{"id":":read-only","extends":null}')
        self.process = None

    def current(self, process):
        if process is self.process:
            return self.evidence

    def admission(self):
        return self.grant

    def reserve(self, identity):
        if identity in self.ids:
            return False
        self.ids.add(identity)
        return True


def pipe():
    r, w = os.pipe()
    return os.fdopen(r, "rb", 0), os.fdopen(w, "wb", 0)


class Peer:
    def __init__(self, owner):
        self.owner = owner
        self.sid = "s-" + owner.grant.attempt
        self.turn = "t-" + owner.grant.attempt
        self.trace = []
        self.sent = []
        self.timestamped = False
        self.thread = dict(id=self.sid, sessionId=self.sid, ephemeral=True, turns=[],
                           path=None, parentThreadId=None, forkedFromId=None, preview="",
                           source="appServer", status={"type": "idle"}, cwd="/fixture",
                           modelProvider="synthetic", model="assigned", reasoningEffort=None,
                           cliVersion="fixture", projectId=None, createdAt=1, updatedAt=1, daybreakEnabled=None)
        self.start = dict(thread=self.thread, isolatedDynamicTools=True, instructionSources=[],
                          cwd="/fixture", runtimeWorkspaceRoots=["/fixture"], model="assigned",
                          modelProvider="synthetic", approvalPolicy="never", approvalsReviewer="user",
                          activePermissionProfile={"id": ":read-only", "extends": None},
                          sandbox={"type": "readOnly", "networkAccess": False}, reasoningEffort=None)
        self.inventory = dict(cwd="/fixture", hooks=[], errors=[], warnings=[])

    def send(self, data, target=None):
        view = memoryview(data)
        while view:
            view = view[os.write((target or self.out).fileno(), view):]

    def event(self, **value):
        if self.timestamped and "method" in value and "id" not in value:
            value["emittedAtMs"] = 1797955200123
        self.sent.append(value)
        self.send(wire(value) + b"\n")

    def read(self, method=None):
        data = self.reader.readline(1100001)
        assert data.endswith(b"\n")
        obj = json.loads(data)
        assert wire(obj) + b"\n" == data
        assert obj.get("method") == method
        self.trace.append(obj)
        return obj

    def quiet(self):
        assert not select.select([self.reader], [], [], .01)[0]

    def negotiate(self):
        init = self.read("initialize")
        assert init["params"]["capabilities"] == {"experimentalApi": True}
        self.event(id=init["id"], result=dict(userAgent="synthetic", codexHome="/fake",
                                             platformFamily="unix", platformOs="linux"))
        assert self.read("initialized") == {"method": "initialized"}
        start = self.read("thread/start")
        p = start["params"]
        assert p["isolatedDynamicTools"] is p["ephemeral"] is True and p["environments"] == []
        assert "selectedCapabilityRoots" not in p and p["baseInstructions"] and p["developerInstructions"]
        tool, = p["dynamicTools"]
        assert (tool["name"], tool["type"], tool["deferLoading"]) == ("history_page", "function", False)
        assert tool["inputSchema"]["additionalProperties"] is False
        return start["id"]

    def hooks(self):
        request = self.read("hooks/list")
        assert request["params"] == {"threadId": self.sid}
        return request["id"]

    def launch(self):
        self.event(id=self.negotiate(), result=self.start)
        self.event(method="thread/started", params=dict(thread=self.thread))
        self.event(id=self.hooks(), result={"data": [self.inventory]})

    def begin(self, reject=False, pressure=False, active_before_ack=False):
        self.launch()
        if pressure:
            assert select.select([self.reader], [], [], 3)[0]
            self.send(b"d" * 200000, self.err)
            self.event(method="account/rateLimits/updated", params={"padding": "a" * 200000})
        request = self.read("turn/start")
        params = request["params"]
        assert set(params) == {"threadId", "input", "effort", "outputSchema"}
        assert params["threadId"] == self.sid and params["effort"] == "high"
        assert params["outputSchema"]["additionalProperties"] is False
        text, = params["input"]
        assert set(text) == {"type", "text"} and text["type"] == "text"
        if reject:
            self.event(id=request["id"], error={"code": -1, "message": "private-canary"})
        else:
            turn = dict(id=self.turn, status="inProgress", items=[], error=None)
            if active_before_ack:
                self.status("active")
            self.event(id=request["id"], result=dict(turn=turn))
            self.event(method="turn/started", params=dict(threadId=self.sid, turn=turn))
        return text["text"].encode()

    def notify(self, method, **fields):
        self.event(method=method, params=dict(threadId=self.sid, turnId=self.turn, **fields))

    def status(self, kind):
        status = dict(type=kind)
        if kind == "active":
            status["activeFlags"] = []
        self.event(method="thread/status/changed", params=dict(threadId=self.sid, status=status))

    def announce(self, key="call_0", **args):
        item = dict(type="dynamicToolCall", id=key, tool="history_page", arguments=args, namespace=None)
        self.notify("item/started", item=dict(item, status="inProgress"))
        return item

    def call(self, n=0, **changes):
        p = dict(threadId=self.sid, turnId=self.turn, tool="history_page", callId=f"call_{n}",
                 supportedResultFormat="structuredContent", arguments={"cursor": None})
        p.update(changes)
        self.event(method="item/tool/call", id=n, params=p)

    def page(self, n=0, **changes):
        announcement = self.announce(f"call_{n}", **changes.get("arguments", {"cursor": None}))
        self.call(n, **changes)
        data = self.response(n)
        self.notify("item/completed", item=dict(announcement, status="completed", success=True))
        return data

    def response(self, n):
        response = self.read()
        item, = response["result"]["contentItems"]
        assert response == dict(id=n, result=dict(success=True, contentItems=[dict(type="inputText", text=item["text"])]))
        return item["text"].encode()

    def final(self, value, **changes):
        self.item = dict(type="agentMessage", id="final", phase="final_answer", moderation=None,
                         text=value if isinstance(value, str) else wire(value).decode())
        self.item.update(changes)
        self.notify("item/completed", item=self.item, completedAtMs=1)

    def complete(self, **changes):
        turn = dict(status="completed", id=self.turn, items=[self.item], itemsView="summary", error=None)
        turn.update(changes)
        self.event(method="turn/completed", params=dict(threadId=self.sid, turn=turn))

    def run(self, script, *, expect_close=False, exchange=None, before_admission=None):
        if exchange is None:
            exchange = Prepared(self.owner.history, self.owner).exchange
        r, i = pipe()
        o, self.out = pipe()
        e, self.err = pipe()
        self.reader = os.fdopen(r.fileno(), "rb", closefd=False)
        process = self.owner.process = SimpleNamespace(stdin=i, stdout=o, stderr=e)
        if before_admission is not None:
            original = (i, o, e)
            remote = (r, self.out, self.err)
            with r, self.reader, self.out, self.err, i, o, e:
                fds = tuple(stream.fileno() for stream in original)
                identities = tuple((info.st_dev, info.st_ino) for info in map(os.fstat, fds))
                assert len(set(identities)) == 3
                self.quiet()
                assert (process.stdin, process.stdout, process.stderr) == original
                with ThreadPoolExecutor(2) as pool:
                    if before_admission == "caller":
                        with pytest.raises(Unavailable):
                            exchange(process)
                        assert all(not stream.closed for stream in original)
                        self.quiet()
                        result = None
                        for stream in original:
                            stream.close()
                        observer = pool.submit(script, self)
                    elif before_admission == "occupied":
                        with self.owner.lock:
                            began = time.monotonic()
                            future = pool.submit(exchange, process)
                            observer = pool.submit(script, self)
                            result = future.result(2)
                            assert .95 <= time.monotonic() - began < 2
                    else:
                        assert before_admission == "expired"
                        observer = pool.submit(script, self)
                        result = pool.submit(exchange, process).result(2)
                    assert all(stream.closed for stream in original), "First transferee left original pipes open"
                    for fd, peer_end, identity in zip(fds, remote, identities, strict=True):
                        with pytest.raises(OSError) as error:
                            os.fstat(fd)
                        assert error.value.errno == errno.EBADF
                        info = os.fstat(peer_end.fileno())
                        assert (info.st_dev, info.st_ino) == identity
                    assert observer.result(3) == b""
                assert all(not stream.closed for stream in remote)
                assert "private-canary" not in repr(result)
            return result
        with ThreadPoolExecutor(1) as pool, r, self.reader:
            future = pool.submit(exchange, process)
            try:
                script(self)
                if expect_close:
                    assert select.select([self.reader], [], [], 3)[0]
            finally:
                self.out.close()
                self.err.close()
            self.extra = self.reader.read()
            result = future.result(5)
            assert i.closed and o.closed and e.closed
            assert "private-canary" not in repr(result)
            return result


def observed(peer, rows, prefix, phase, speaker, remaining, discussion, reject=False):
    assert [x.get("method") for x in peer.trace] == [
        "initialize", "initialized", "thread/start", "hooks/list", "turn/start",
    ] + ([] if reject else [None])
    assert not peer.extra
    for marker in (SID, "from-task", "private-canary", QUESTION, "keeper", "oldest", LATE):
        assert marker.encode() not in wire(peer.trace[:4])
    prompt = peer.trace[4]["params"]["input"][0]["text"].encode()
    assert prompt == wire(dict(
        question=QUESTION, discussion=discussion, lead="worker", invitees=["keeper"], speaker=speaker,
        phase=phase, remaining=remaining, replies=prefix,
        history=[dict(seq=i, speaker=s, text=t) for i, s, t in rows], omitted=0))
    if not reject:
        page = peer.trace[5]["result"]["contentItems"][0]["text"].encode()
        assert page == wire(dict(rows=[dict(seq=i, speaker=s, offset=0, text=t) for i, s, t in rows],
                                 next=None, end=True))
    return prompt


@pytest.mark.parametrize("excluded", [12, 4])
async def test_projection(venue, excluded):
    org, client = venue
    parent, rows = await seed(org, client, excluded)
    old = SubthreadHistory(org, lambda: rights(parent))
    assert len(rows) == 17
    await post(client, f"/{parent}/send", body_markdown=LATE)
    call = await parent_run(org, client, parent, 19)
    assert LATE in call["prompt"] and call["resume_session_id"] == SID
    before = state(org)
    fresh = SubthreadHistory(org, lambda: rights(parent))
    rejected = Peer(Owner(old, "reject"))
    result = rejected.run(lambda p: p.begin(True))
    assert result.candidate is None and result.uncertain and result.usage is None
    original = observed(rejected, rows, [], "opening", "keeper", 2, "child", True)
    ids = {SID, "previous", *rejected.owner.ids}
    receipts = [("reject", rejected.sid, rejected.turn)]

    def drive(history, name, phase, prefix, discussion="child"):
        who = "keeper" if phase == "opening" else LEAD
        owner = Owner(history, name, phase=phase, speaker=who, discussion=discussion,
                      remaining=2 if not prefix else 1, replies=prefix,
                      nominating_reply_id=prefix[0].id if phase == "follow_up" else None)
        owner.ids = ids
        peer = Peer(owner)

        def reply(p):
            envelope = json.loads(p.begin())
            data = json.loads(p.page(**({"namespace": None} if prefix else {})))
            facts = {r["seq"]: r["text"].strip() for r in data["rows"]}
            if phase == "opening":
                if name == "retry":
                    drive(fresh, "sibling", "follow_up", (Reply("peer", "p1", "keeper", "peer-only"),), "peer")
                value = dict(answer=facts[1], target=LEAD, reason="review")
            elif phase == "follow_up":
                value = dict(answer=facts[max(facts)], target=None, reason=None)
            else:
                answers = envelope["replies"]
                value = dict(disposition="resolved", takeaway=" + ".join(r["text"] for r in answers),
                             unresolved=[], supporting=[r["id"] for r in answers])
            p.final(value)
            p.complete()

        outcome = peer.run(reply)
        assert outcome.candidate and not outcome.uncertain
        receipts.append((name, peer.sid, peer.turn))
        expected = rows if history is old else rows + [(19, "founder", LATE)]
        args = (expected, [dict(id=r.id, speaker=r.speaker, text=r.text) for r in prefix],
                phase, who, owner.grant.remaining, discussion)
        prompt = observed(peer, *args)
        if not prefix:
            assert prompt == original
            trace = peer.trace
            for bad in (trace + [trace[0]], [dict(trace[0], extra=SID), *trace[1:]],
                        [*trace[:5], dict(result=dict(contentItems=[dict(text=LATE)]))]):
                peer.trace = bad
                with pytest.raises(AssertionError):
                    observed(peer, *args)
            peer.trace = trace
            assert outcome.candidate.target == LEAD
        if name == "sibling":
            assert outcome.candidate.answer == LATE
        return outcome.candidate

    a = drive(old, "retry", "opening", ())
    assert a.answer == "oldest"
    first = Reply("child", "r1", "keeper", a.answer)
    lead = drive(old, "directed", "follow_up", (first,))
    assert lead.answer == "section 18 @worker"
    last = Reply("child", "r2", LEAD, lead.answer)
    summary = drive(old, "summary", "summary", (first, last))
    assert summary.takeaway == "oldest + section 18 @worker" and summary.supporting == ("r1", "r2")
    def check_attempts(actual):
        assert actual == [(n, "s-" + n, "t-" + n)
                          for n in ("reject", "sibling", "retry", "directed", "summary")]

    check_attempts(receipts)
    with pytest.raises(AssertionError):
        check_attempts(receipts + [("failed", "surplus", None)])
    assert state(org) == before
    await post(client, f"/{parent}/send", body_markdown="next")
    assert (await parent_run(org, client, parent, 20))["resume_session_id"] == SID


async def sample(venue, body="scope-only"):
    org, client = venue
    parent = await compose(client, body)
    return SubthreadHistory(org, lambda: rights(parent))


def positive(p):
    p.begin()
    cursor = None
    for i in range(128):
        page = json.loads(p.page(i, namespace=None, arguments=dict(cursor=cursor)))
        cursor = page["next"]
        if cursor is None:
            assert page["end"]
            break
    p.final(FINISH)
    p.complete()


async def test_confirmations(venue):
    history = await sample(venue)
    for changes in (dict(build=""), dict(dependencies=""), dict(inputs=""), dict(config=""),
                    dict(hooks=""), dict(mandatory_passed=False), dict(injection_free=False),
                    dict(isolated=1), dict(deadline=time.monotonic() - 1)):
        owner = Owner(history)
        owner.evidence = replace(owner.evidence, **changes)
        with pytest.raises(Unavailable):
            Prepared(history, owner)
    owner = Owner(history)
    Prepared(history, owner)
    with pytest.raises(Unavailable):
        Prepared(history, owner)
    for key, value in [
        ("isolatedDynamicTools", v) for v in (None, False, "true", 1, ...)
    ] + [
        ("ephemeral", False), ("ephemeral", 1), ("ephemeral", ...), ("sessionId", SID),
        ("sessionId", None), ("turns", [{}]), ("forkedFromId", "previous"), ("path", "/old"),
        ("parentThreadId", SID), ("instructionSources", None), ("instructionSources", ...),
        ("model", "wrong"), ("modelProvider", "different"), ("reasoningEffort", "low"),
        ("cwd", "/other"), ("runtimeWorkspaceRoots", []), ("approvalPolicy", "on-request"),
        ("approvalsReviewer", "auto_review"), ("activePermissionProfile", None),
        ("sandbox", dict(type="readOnly", networkAccess=0)), ("sandbox", dict(type="readOnly", networkAccess=True)),
        ("prior", SID), ("prior", "previous"), ("id", False), ("id", None), ("id", 1),
        ("id", "init"), ("id", ...), ("early", True), ("duplicate", True),
    ]:
        def bad_start(p):
            request = p.negotiate()
            p.quiet()
            response = dict(id=request, result=p.start)
            if key == "early":
                p.call()
                return
            if key == "duplicate":
                p.send(b'{"id":"start","id":"start","result":' + wire(p.start) + b'}\n')
                return
            if key == "prior":
                p.thread.update(id=value, sessionId=value)
            else:
                target = response if key == "id" else p.start if key in p.start else p.thread
                if value is ...:
                    del target[key]
                else:
                    target[key] = value
            p.event(**response)

        peer = Peer(Owner(history))
        assert peer.run(bad_start, expect_close=True).candidate is None and not peer.extra, key

    for change in ("warnings", "errors", "hooks", "cwd", "id", "missing", "grant", "generation",
                   "config", "cancel", "warning", "null", "multiple"):
        def bad_inventory(p):
            p.event(id=p.negotiate(), result=p.start)
            key = p.hooks()
            p.quiet()
            inventory = [p.inventory]
            with p.owner.lock:
                if change == "cancel":
                    p.owner.process = None
                elif change == "grant":
                    p.owner.grant = replace(p.owner.grant, question="changed")
                elif change == "generation":
                    p.owner.evidence = replace(p.owner.evidence, generation=3)
                elif change == "config":
                    p.owner.evidence = replace(p.owner.evidence, config="drift")
                elif change == "missing":
                    del p.inventory["hooks"]
                elif change == "id":
                    key = 0
                elif change == "multiple":
                    inventory *= 2
                elif change == "null":
                    inventory = None
                else:
                    p.inventory[change] = "/other" if change == "cwd" else ["unverified"]
                p.event(id=key, result={"data": inventory})

        peer = Peer(Owner(history))
        assert peer.run(bad_inventory, expect_close=True).candidate is None and not peer.extra, change
    assert Peer(Owner(history)).run(positive).candidate.answer == "ok"


FINISH = dict(answer="ok", target=None, reason=None)


def echo(text, **changes):
    item = dict(type="userMessage", id="input", content=[dict(type="text", text=text)])
    item.update(changes)
    return item


@pytest.mark.parametrize("case", ["matched", "substitution", "second-id"])
async def test_large_echo(venue, case):
    row = "oldest-private" + "h" * 50000
    assert len(row.encode()) == 50014
    question = "Q" * 490000
    peer = Peer(Owner(await sample(venue, row), question=question))

    def exchange(p):
        raw = p.begin()
        expected = wire(dict(question=question, discussion="child", lead=LEAD, invitees=["keeper"],
                             speaker="keeper", phase="opening", remaining=2, replies=[], history=[], omitted=1))
        matches = raw == expected
        assert matches
        text = raw.decode()
        if case != "substitution":
            p.notify("item/started", item=echo(text, startedAtMs=1))
            p.notify("item/completed", item=echo(text, clientId=None, completedAtMs=2,
                                                content=[dict(type="text", text=text, text_elements=[])]))
        if case != "matched":
            bad = echo("replacement") if case == "substitution" else echo(text, id="another")
            # Queue the call before the host can consume the last echo byte.
            line = wire(dict(method="item/completed", params=dict(threadId=p.sid, turnId=p.turn, item=bad)))
            p.send(line)
            with p.owner.lock:
                p.send(b"\n")
                item = p.announce(cursor=None)
                p.call()
            if not p.reader.peek(1):
                return
            page = p.response(0)
            p.notify("item/completed", item=dict(item, status="completed", success=True))
        else:
            page = p.page(arguments={"cursor": None})
        assert page == wire(dict(rows=[dict(seq=1, speaker="founder", offset=0, text=row)], next=None, end=True))
        p.final(dict(FINISH, answer=json.loads(page)["rows"][0]["text"][:14]))
        p.complete()

    outcome = peer.run(exchange)
    assert not peer.extra
    if case == "matched":
        assert outcome.candidate.answer == "oldest-private" and not outcome.uncertain
    else:
        assert (len(peer.trace), outcome.candidate, outcome.uncertain) == (5, None, True)


@pytest.mark.parametrize("case", [
    "start", "changed", "normalized", "additional", "image", "spans", "client", "second",
    "wrong-thread", "wrong-turn", "before-write", "partial", "late", "moderated", "async",
])
async def test_disclosure_barrier(venue, monkeypatch, case):
    # Only the blocked write needs a long page. Keep queued echoes small
    # enough to send while the owner gate prevents a read.
    body = "😀" * 24000 if case == "partial" else "scope-only"
    peer = Peer(Owner(await sample(venue, body)))
    reads = []
    page = SubthreadAttempt.page

    def observe(attempt, cursor):
        reads.append(cursor)
        data = page(attempt, cursor)
        if case == "before-write":
            peer.notify("item/completed", item=echo("replacement"))
        return data

    monkeypatch.setattr(SubthreadAttempt, "page", observe)

    def contradict(p):
        text = p.begin().decode()
        part = dict(type="text", text=text)
        bad = {
            "normalized": echo(text.replace("e\u0301", "é")),
            "additional": echo(text, content=[part, part]),
            "image": echo(text, content=[dict(type="image", url="other")]),
            "spans": echo(text, content=[dict(part, text_elements=[{"byteRange": [0, 1]}])]),
            "client": echo(text, clientId="unexpected"),
            "second": echo(text, id="another"),
            "wrong-thread": echo(text),
            "wrong-turn": echo(text),
            "moderated": dict(type="agentMessage", id="final", text="", moderation={"moderated": True}),
            "async": dict(type="agentMessage", id="final", text="", delivery="async"),
        }.get(case, echo("replacement"))
        if case in ("changed", "partial", "late"):
            p.notify("item/started", item=echo(text))
        if case == "second":
            p.notify("item/completed", item=echo(text))
        if case == "late":
            with p.owner.lock:
                p.notify("item/completed", item=bad)
                p.final(FINISH)
                p.complete()
            return
        p.announce(cursor=None)
        if case == "before-write":
            p.call()
            return
        if case == "partial":
            p.call()
            assert select.select([p.reader], [], [], 3)[0]
        with p.owner.lock:
            if case != "partial":
                p.call()
            if case == "wrong-thread":
                p.sid = "other"
            if case == "wrong-turn":
                p.turn = "other"
            stage = "started" if case in ("start", "moderated", "async") else "completed"
            p.notify("item/" + stage, item=bad)
            if case == "partial":
                prefix = os.read(p.reader.fileno(), 131072)
                assert prefix.startswith(b'{"id":0,"result":') and b"\n" not in prefix

    outcome = peer.run(contradict, expect_close=True)
    assert reads == ([None] if case in ("before-write", "partial") else [])
    assert len(peer.extra) == 0
    assert outcome.candidate is None and outcome.uncertain


@pytest.mark.parametrize("summary", [False, True])
@pytest.mark.parametrize("fault,stage", [
    ("matched", "read"),
    *((fault, stage) for fault in ("input", "finals") for stage in ("read", "write", "partial", "late")),
])
async def test_identity_barrier(venue: tuple, monkeypatch: pytest.MonkeyPatch, summary: bool,
                                fault: str, stage: str) -> None:
    body = "😀" * 24000 if stage == "partial" else "scope-only"
    history = await sample(venue, body)
    owner = Owner(history, phase="summary", speaker=LEAD) if summary else Owner(history)
    peer = Peer(owner)
    before = state(venue[0])
    value = dict(disposition="unresolved", takeaway="ok", unresolved=["missing"], supporting=[]) if summary else FINISH
    reads = []
    prefix = b""
    response = b""
    injected = False

    def inject() -> None:
        nonlocal injected
        if fault == "input":
            peer.notify("item/agentMessage/delta", itemId="input", delta="stream")
        elif fault == "finals":
            for key in ("final", "second"):
                peer.notify("item/started", item=dict(type="agentMessage", id=key, phase="final_answer", text=""))
        injected = True

    page = SubthreadAttempt.page

    def observe(attempt: SubthreadAttempt, cursor: str | None) -> bytes:
        reads.append(cursor)
        data = page(attempt, cursor)
        if stage == "write":
            inject()
        return data

    monkeypatch.setattr(SubthreadAttempt, "page", observe)

    def exchange(p: Peer) -> None:
        nonlocal prefix, response
        user = echo(p.begin().decode())
        p.notify("item/started", item=user)
        call = p.announce(cursor=None)
        with owner.lock:
            p.call()
            if stage == "read":
                inject()
        if stage == "partial":
            assert select.select([p.reader], [], [], 3)[0]
            with owner.lock:
                inject()
                prefix = os.read(p.reader.fileno(), 131072)
                assert prefix.startswith(b'{"id":0,"result":') and b"\n" not in prefix
            return
        if not p.reader.peek(1):
            return
        # Consume even an unexpected response and test acceptance independently.
        assert p.response(0) == wire(dict(rows=[dict(seq=1, speaker="founder", offset=0, text=body)],
                                          next=None, end=True))
        response = wire(p.trace[-1]) + b"\n"  # Peer.read checked byte equality.
        with owner.lock:
            p.notify("item/completed", item=dict(call, status="completed", success=True))
            if stage == "late":
                inject()
            p.notify("item/completed", item=user)
            p.final(value)
            p.complete()

    outcome = peer.run(exchange, expect_close=stage == "partial")
    assert injected and not owner.lock.locked() and state(venue[0]) == before
    accepted = fault == "matched"
    complete = accepted or stage == "late"
    assert bool(prefix) == (stage == "partial")
    expected = "Summary" if summary else "Answer"
    # The exact scope-only response checked above occupies 195 bytes including LF.
    observed = (reads, len(response), len(peer.extra), type(outcome.candidate).__name__, outcome.uncertain)
    assert observed == (
        [None] if accepted or stage != "read" else [], 195 if complete else 0,
        0, expected if accepted else "NoneType", not accepted,
    ), (observed, len(prefix))
    if accepted:
        assert (outcome.candidate.takeaway if summary else outcome.candidate.answer) == "ok"


AGENT_DELTA = "item/agentMessage/delta"
REASONING = {
    "item/reasoning/textDelta": dict(contentIndex=0, delta="stream"),
    "item/reasoning/summaryTextDelta": dict(summaryIndex=0, delta="stream"),
    "item/reasoning/summaryPartAdded": dict(summaryIndex=0),
}


async def test_item_order(venue: tuple, monkeypatch: pytest.MonkeyPatch) -> None:
    history = await sample(venue)
    before = state(venue[0])
    page = SubthreadAttempt.page
    reads = []

    def observe(attempt: SubthreadAttempt, cursor: str | None) -> bytes:
        reads.append(cursor)
        return page(attempt, cursor)

    monkeypatch.setattr(SubthreadAttempt, "page", observe)
    agent = dict(type="agentMessage", id="x", phase="commentary", text="note")
    reasoning = dict(type="reasoning", id="x", summary=[], content=[])
    first = dict(agent, id="second", phase="final_answer", text="")
    final = dict(first, id="final")
    leaks = []

    def check(label: str, events: list, *, before_call: bool = False) -> None:
        reads.clear()
        peer = Peer(Owner(history))

        def queued(p: Peer) -> None:
            user = echo(p.begin().decode(), id="x")
            with p.owner.lock:
                if not before_call:
                    p.announce(cursor=None)
                    p.call()
                for method, data in events:
                    if method in ("item/started", "item/completed"):
                        p.notify(method, item=user if data == "user" else data)
                    else:
                        p.notify(method, itemId=data, **REASONING.get(method, dict(delta="stream")))
                if before_call:
                    p.announce("x", cursor=None)
                    p.call(callId="x")

        outcome = peer.run(queued, expect_close=True)
        assert not peer.owner.lock.locked() and state(venue[0]) == before
        assert outcome.candidate is None and outcome.uncertain
        if reads or peer.extra:
            leaks.append((label, len(reads), len(peer.extra)))

    for method in (AGENT_DELTA, *REASONING):
        delta = (method, "x")
        other = reasoning if method == AGENT_DELTA else agent
        same = agent if method == AGENT_DELTA else reasoning
        check(f"closed then {method}", [("item/completed", same), delta])
        for name, item in (("opposite", other), ("user", "user")):
            start = ("item/started", item)
            done = ("item/completed", item)
            check(f"{method} then {name} start", [delta, start])
            check(f"{method} then {name} completion", [delta, done])
            check(f"{name} start then {method}", [start, delta])
            check(f"{name} finished then {method}", [done, delta])
        check(f"{method} then tool", [delta], before_call=True)
        check(f"pending tool then {method}", [(method, "call_0")])
    for method in REASONING:
        check(f"agent then {method}", [(AGENT_DELTA, "x"), (method, "x")])
        check(f"{method} then agent", [(method, "x"), (AGENT_DELTA, "x")])
    check("reverse finals", [("item/started", first), ("item/started", final)])
    check("duplicate start", [("item/started", first), ("item/started", first)])
    check("final to commentary", [("item/started", first), ("item/completed", dict(agent, id="second"))])
    check("other final completion", [("item/started", first),
                                      ("item/completed", dict(final, text=wire(FINISH).decode()))])
    assert not leaks, str(leaks)


@pytest.mark.parametrize("summary", [False, True])
@pytest.mark.parametrize("case", [
    "stream", "clean", "moderation", "delivery", "questions", "memoryCitation", "completion-questions",
    "completion-memoryCitation", "commentary-first", "final-first", "kind", "different-id", "duplicate",
])
async def test_agent_stages(venue, summary, case):
    history = await sample(venue)
    owner = Owner(history, phase="summary", speaker=LEAD) if summary else Owner(history)
    value = dict(disposition="unresolved", takeaway="ok", unresolved=["missing"], supporting=[]) if summary else FINISH

    def stages(p):
        p.timestamped = True
        text = p.begin().decode()
        start = dict(type="agentMessage", id="final", phase="final_answer", text="", startedAtMs=1,
                     delivery=None, moderation=None, questions=None, memoryCitation=None)
        metadata = dict(moderation={"moderated": True}, delivery="async", questions=["more"], memoryCitation={})
        if case == "stream":
            # The RPC id may coincide with an item id. The call id may not.
            p.announce(cursor=None)
            p.call("final", callId="call_0")
            assert p.response("final") == wire(dict(rows=[dict(seq=1, speaker="founder", offset=0,
                                                              text="scope-only")], next=None, end=True))
            p.notify("item/completed", item=dict(type="dynamicToolCall", id="call_0", tool="history_page",
                                                arguments={"cursor": None}, status="completed", success=True))
            note = dict(type="agentMessage", id="note", text="note", phase="commentary")
            thought = dict(type="reasoning", id="thought", summary=[], content=[])
            p.notify(AGENT_DELTA, itemId="note", delta="stream")
            p.notify("item/completed", item=note)
            for method, fields in REASONING.items():
                p.notify(method, itemId="thought", **fields)
            p.notify("item/started", item=thought)
            p.notify("item/reasoning/textDelta", itemId="thought", contentIndex=0, delta="more")
            p.notify("item/completed", item=thought)
            p.notify(AGENT_DELTA, itemId="final", delta="ignored")
            del start["phase"]
        if case in metadata:
            start[case] = metadata[case]
        if case == "commentary-first":
            start["phase"] = "commentary"
        if case == "kind":
            start["type"] = "reasoning"
        if case == "different-id":
            start["id"] = "another"
        with p.owner.lock:
            p.notify("item/completed", item=echo(text))
            p.notify("item/started", item=start)
            if case == "duplicate":
                p.notify("item/started", item=start)
            p.notify("item/agentMessage/delta", itemId="final", delta="stream")
            fields = {}
            if case.startswith("completion-"):
                key = case.removeprefix("completion-")
                fields[key] = metadata[key]
            if case == "final-first":
                fields["phase"] = "commentary"
            p.final(value, completedAtMs=2, **fields)
            if case == "final-first":
                p.final(value, id="later")
            p.complete()

    peer = Peer(owner)
    before = state(venue[0])
    outcome = peer.run(stages)
    assert not peer.extra and not owner.lock.locked() and state(venue[0]) == before
    if case in ("clean", "stream"):
        assert type(outcome.candidate).__name__ == ("Summary" if summary else "Answer")
        assert (outcome.candidate.takeaway if summary else outcome.candidate.answer) == "ok"
        assert not outcome.uncertain
    else:
        assert outcome.candidate is None and outcome.uncertain


@pytest.mark.parametrize("field,limit", [
    ("reason", 2048), ("issue", 2048), ("count", 32), ("takeaway", 32768), ("json", 131072),
])
@pytest.mark.parametrize("delta", [-1, 0, 1])
async def test_consumer_limits(venue, field, limit, delta):
    history = await sample(venue)
    size = limit + delta
    oversized_json = field == "json" and delta > 0
    text = "é" * (size // 2) + "x" * (size % 2)
    owner = Owner(history)
    if field in ("issue", "count", "takeaway"):
        owner = Owner(history, phase="summary", speaker=LEAD, replies=(Reply("child", "a", "keeper", "yes"),))
        issues = ["missing", text] if field == "issue" else [str(i) for i in range(size if field == "count" else 1)]
        value = dict(disposition="unresolved", takeaway=text if field == "takeaway" else "ok",
                     unresolved=issues, supporting=["a"])
    else:
        value = dict(FINISH, target=LEAD, reason=text if field == "reason" else "ok")

    def consume(p):
        p.begin()
        raw = wire(value)
        if field == "json":
            raw = raw.ljust(size)
            assert len(raw) == size
        p.final(raw.decode())
        if oversized_json:
            # The final notification itself exceeds the limit. Observe refusal
            # while the peer is still open instead of racing a completion send.
            fd = p.reader.fileno()
            assert select.select([fd], [], [], 3)[0], "Oversized final did not close the exchange"
            assert os.read(fd, 1) == b""
        else:
            p.complete(items=[])

    outcome = Peer(owner).run(consume)
    result = outcome.candidate
    if delta > 0:
        assert result is None and outcome.uncertain
    elif owner.grant.phase == "summary":
        assert result.supporting == ("a",) and result.unresolved == tuple(issues)
        assert result.takeaway == value["takeaway"] and not outcome.uncertain
    else:
        assert result.answer == "ok" and result.target == LEAD and result.reason == value["reason"]
        assert not outcome.uncertain


async def test_tools(venue):
    history = await sample(venue, "😀" * 24000)
    for invalid in (
        dict(namespace=""), dict(namespace="other"), dict(namespace=False), dict(threadId=SID),
        dict(turnId=True), dict(callId=None), dict(arguments={"parent": "other"}),
        dict(arguments={"cursor": 1}), dict(arguments={"cursor": "0" * 32}), dict(tool="ordinary"),
        "bool", "duplicate", "approval", "replay", "same-call", "same-rpc", "incomplete",
    ):
        def refused(p):
            p.begin()
            if isinstance(invalid, dict) or invalid in ("bool", "duplicate"):
                p.announce(cursor=None)
            if isinstance(invalid, dict):
                p.call(**invalid)
            elif invalid == "approval":
                p.event(id=1, method="item/commandExecution/requestApproval", params={})
            elif invalid == "bool":
                p.call(False)
            elif invalid == "duplicate":
                p.send(b'{"id":2,"method":"item/tool/call","params":{"threadId":"s-one","turnId":"t-one",'
                       b'"callId":"a","tool":"history_page","arguments":{"cursor":null,"cursor":null}}}\n')
            else:
                token = json.loads(p.page())["next"]
                assert token
                if invalid == "replay":
                    assert json.loads(p.page(1, arguments=dict(cursor=token)))["end"]
                    p.announce("call_2", cursor=token)
                    p.call(2, arguments=dict(cursor=token))
                elif invalid == "incomplete":
                    p.final(FINISH)
                    p.complete()
                else:
                    p.announce("another", cursor=token)
                    p.call(0 if invalid == "same-rpc" else 1, arguments=dict(cursor=token),
                           callId="call_0" if invalid == "same-call" else "another")

        peer = Peer(Owner(history))
        assert peer.run(refused, expect_close=True).candidate is None and not peer.extra, invalid
    assert Peer(Owner(history)).run(positive).candidate.answer == "ok"


async def test_consumer(venue):
    history = await sample(venue)
    summary = dict(disposition="unresolved", takeaway="none", unresolved=["missing"], supporting=[])
    for bad in (
        dict(FINISH, answer=" "), dict(FINISH, answer="private-canary"), dict(FINISH, answer="x" * 32769),
        dict(FINISH, extra=1), dict(FINISH, target=LEAD), dict(FINISH, target="keeper", reason="self"),
        dict(FINISH, target="other", reason="outside"), dict(FINISH, target=[LEAD], reason="broadcast"),
        dict(FINISH, target=LEAD, reason=" "), dict(FINISH, answer=None, reason="unused"), summary,
        '{"answer":"a","answer":"b","target":null,"reason":null}', "[]", "NaN",
    ):
        def malformed(p):
            p.begin()
            p.final(bad)
            p.complete()

        assert Peer(Owner(history)).run(malformed).candidate is None
    for fault in ("delta", "commentary", "missing", "async", "moderated", "twice", "late", "unfinished",
                  "wrong", "stale", "conflict", "error", "revoked", "failed", "premature"):
        def corrupt(p):
            p.begin()
            if fault == "unfinished":
                p.notify("item/started", item=dict(type="reasoning", id="pending"))
            if fault == "premature":
                p.event(method="turn/completed", params=dict(threadId=p.sid, turn=dict(
                    id=p.turn, status="completed", items=[])))
                return
            if fault == "delta":
                p.notify("item/agentMessage/delta", itemId="final", delta=wire(FINISH).decode())
                p.item = dict(type="agentMessage", id="final", text=wire(FINISH).decode(), phase="final_answer")
            elif fault == "stale":
                p.turn = "previous"
                p.final(FINISH)
                return
            else:
                fields = {"commentary": dict(phase="commentary"), "missing": dict(phase=None),
                          "async": dict(delivery="async"), "moderated": dict(moderation={"moderated": True})}
                p.final(FINISH, **fields.get(fault, {}))
                if fault in ("missing", "async", "moderated"):
                    return
            if fault == "twice":
                p.final(FINISH, id="second")
                return
            if fault == "revoked":
                with p.owner.lock:
                    p.owner.evidence = replace(p.owner.evidence, generation=2)
                    p.complete()
                return
            changes = {"wrong": dict(id="other"), "conflict": dict(items=[dict(p.item, text="changed")]),
                       "error": dict(error={}), "failed": dict(status="failed")}
            p.complete(**changes.get(fault, {}))
            if fault == "late":
                p.final(FINISH)

        assert Peer(Owner(history)).run(corrupt).candidate is None, fault

    replies = (Reply("child", "a", "keeper", "yes"), Reply("child", "b", LEAD, "no"))
    for prefix, value, ok in (
        ((), summary, True), ((), dict(summary, disposition="resolved", unresolved=[]), False),
        (replies, dict(summary, supporting=["a", "b"], disposition="disagreement"), True),
        (replies, dict(summary, supporting=["a"], disposition="disagreement"), False),
        (replies, dict(summary, supporting=["a", "a"]), False),
        (replies, dict(summary, supporting=["foreign"]), False), (replies, FINISH, False),
    ):
        def summarize(p):
            p.begin()
            p.final(value)
            p.complete()

        result = Peer(Owner(history, phase="summary", speaker=LEAD, replies=prefix)).run(summarize)
        assert bool(result.candidate) is ok

    def spent(p):
        p.begin()
        p.final(dict(FINISH, target="keeper", reason="more"))
        p.complete()

    owner = Owner(history, phase="follow_up", speaker=LEAD, remaining=0, replies=(
        replies[0], replace(replies[1], speaker="keeper")), nominating_reply_id="b")
    assert Peer(owner).run(spent).candidate is None


async def test_interleaving(venue):
    history = await sample(venue)
    for total in (0, 42):
        def events(p):
            p.thread["source"] = "vscode"
            p.timestamped = total == 42
            p.begin(active_before_ack=bool(total))
            if not total:
                p.status("active")
            settings = {k: p.start[k] for k in ("model", "modelProvider", "cwd", "approvalPolicy",
                                                "approvalsReviewer", "activePermissionProfile")}
            p.event(method="thread/settings/updated", params=dict(threadId=p.sid, threadSettings=dict(
                settings, effort="high", environments=[], sandboxPolicy=p.start["sandbox"])))
            item = p.announce()
            p.call(arguments={})
            assert json.loads(p.response(0))["end"]
            p.event(method="serverRequest/resolved", params=dict(threadId=p.sid, requestId=0))
            p.notify("item/completed", item=dict(item, status="completed", success=True))
            p.notify("item/completed", item=dict(type="agentMessage", phase="commentary", id="c", text="later"))
            p.notify("item/started", item=dict(type="agentMessage", id="final", text=""))
            p.notify("item/agentMessage/delta", itemId="final", delta="different")
            for count in (0, total, total):
                counts = dict(inputTokens=count, outputTokens=0, totalTokens=count,
                              cachedInputTokens=0, reasoningOutputTokens=0)
                p.notify("thread/tokenUsage/updated", tokenUsage=dict(total=counts, last=counts))
            p.final(dict(answer=None, reason=None, target=None))
            if total:
                p.status("idle")
            p.complete()
            if not total:
                p.status("idle")

        outcome = Peer(Owner(history)).run(events)
        assert type(outcome.candidate).__name__ == "Decline" and outcome.usage == total


async def test_notification_envelope(venue):
    history = await sample(venue)
    for fields in [dict(emittedAtMs=v) for v in (True, None, "1", 1.5, -(2**63) - 1, 2**63)] + [
        dict(emittedAtMs=1, extra=True),
    ]:
        def malformed(p):
            p.event(id=p.negotiate(), result=p.start)
            hooks = p.hooks()
            with p.owner.lock:
                p.event(method="thread/started", params=dict(thread=p.thread), **fields)
                p.event(id=hooks, result={"data": [p.inventory]})

        peer = Peer(Owner(history))
        assert peer.run(malformed, expect_close=True).candidate is None and not peer.extra, fields


@pytest.mark.parametrize("case", ["bare", "wrong-id", "wrong-cursor", "ambiguous", "idle"])
async def test_page_announcement(venue, case):
    peer = Peer(Owner(await sample(venue)))

    def mismatched(p):
        p.begin()
        with p.owner.lock:
            p.status("active")
            if case == "idle":
                p.status("idle")
            if case != "bare":
                p.announce(cursor="a" * 32 if case == "wrong-cursor" else None)
            if case == "ambiguous":
                p.announce("other", cursor=None)
            p.call(callId="other" if case == "wrong-id" else "call_0")

    outcome = peer.run(mismatched, expect_close=True)
    assert not peer.extra
    assert outcome.candidate is None and outcome.uncertain


@pytest.mark.parametrize("point", ["hooks", "partial", "early-idle", "reactivate"])
async def test_turn_status(venue, point):
    peer = Peer(Owner(await sample(venue), question="Q" * 400000 if point == "partial" else QUESTION))

    def inconsistent(p):
        if point == "hooks":
            p.event(id=p.negotiate(), result=p.start)
            hooks = p.hooks()
            with p.owner.lock:
                p.status("active")
                p.event(id=hooks, result={"data": [p.inventory]})
        elif point == "partial":
            p.launch()
            assert select.select([p.reader], [], [], 3)[0]
            with p.owner.lock:
                p.status("active")
                prefix = os.read(p.reader.fileno(), 524288)
                assert prefix.startswith(b'{"method":"turn/start"') and b"\n" not in prefix
        else:
            p.begin()
            with p.owner.lock:
                p.status("active")
                if point == "early-idle":
                    p.status("idle")
                p.final(FINISH)
                if point == "reactivate":
                    p.status("idle")
                    p.status("active")
                p.complete()

    outcome = peer.run(inconsistent, expect_close=True)
    assert not peer.extra and outcome.candidate is None


@pytest.mark.parametrize("closure", ["serverRequest/resolved", "item/completed", "idle"])
@pytest.mark.parametrize("partial", [False, True])
async def test_early_page_closure(venue, closure, partial):
    history = await sample(venue, "😀" * 24000)
    peer = Peer(Owner(history))

    def close_early(p):
        p.begin()
        p.status("active")
        item = p.announce(cursor=None)
        if partial:
            p.call()
            assert select.select([p.reader], [], [], 3)[0]
        with p.owner.lock:
            if not partial:
                p.call()
            if closure == "idle":
                p.status("idle")
            elif closure == "serverRequest/resolved":
                p.event(method=closure, params=dict(threadId=p.sid, requestId=0))
            else:
                p.notify(closure, item=dict(item, status="completed", success=True))
            if partial:
                # Drain only bytes already released. The gate prevents another
                # write until the closure is waiting on the opposite pipe.
                prefix = os.read(p.reader.fileno(), 131072)
                assert prefix.startswith(b'{"id":0,"result":') and b"\n" not in prefix

    outcome = peer.run(close_early, expect_close=True)
    assert not peer.extra
    assert outcome.candidate is None and outcome.uncertain


async def test_pressure(venue):
    history = await sample(venue, "😀" * 24000)
    for mode in ("prompt", "page", "stall", "stalled-reader", "stderr", "depth", "malformed", "partial"):
        owner = Owner(history, question="Q" * 400000 if mode in ("prompt", "stalled-reader") else QUESTION)
        if mode in ("stall", "stalled-reader"):
            owner.evidence = replace(owner.evidence, deadline=time.monotonic() + .6)
        peer = Peer(owner)

        def block(p):
            if mode == "stall":
                p.read("initialize")
                assert select.select([p.reader], [], [], 2)[0]
            elif mode in ("prompt", "page", "stalled-reader"):
                if mode == "page":
                    p.begin()
                    p.announce(cursor=None)
                    p.call()
                else:
                    p.launch()
                assert select.select([p.reader], [], [], 3)[0]
                if mode == "stalled-reader":
                    time.sleep(.7)
                else:
                    # The writer has released a prefix and cannot finish without
                    # this reader. Revocation must acquire the same gate now.
                    assert owner.lock.acquire(timeout=1)
                    try:
                        owner.evidence = replace(owner.evidence, generation=2)
                    finally:
                        owner.lock.release()
                fragment = p.reader.read()
                assert fragment and not fragment.endswith(b"\n")
            elif mode == "stderr":
                p.read("initialize")
                p.send(b"x" * 262145, p.err)
                assert select.select([p.reader], [], [], 2)[0]
            else:
                p.read("initialize")
                p.send({"malformed": b"\xff\n", "partial": b'{"id":"init"',
                        "depth": b'{"nested":' + b"[" * 24 + b"]" * 24 + b"}\n"}[mode])

        assert peer.run(block).candidate is None and not peer.extra, mode
    assert Peer(Owner(history)).run(positive).candidate.answer == "ok"


async def test_large(venue):
    org, client = venue
    parent = await compose(client, "outside")
    rows = ["outside"]
    while len(rows) < 1001:
        rows.append(f' {len(rows)} @worker 漢 e\u0301\n')
    rows.extend(['\\"\n\x01' * 24576, "😀" * 24576])
    left = 1048576 - sum(len(t.encode()) for t in rows)
    while left:
        n = min(left, 98304)
        rows.append("z" * n)
        left -= n
    for seq, text in enumerate(rows[1:], 2):
        org.db.execute("""INSERT INTO thread_messages(thread_id,seq,speaker,kind,body_markdown,created_at)
                          VALUES(?,?,'founder','message',?,'2026-10-01')""", (parent, seq, text))
        org.db.insert_audit_log_uncommitted(task_id=parent, agent="founder", action="thread_message_sent",
                                            payload={"seq": seq, "kind": "message"})
    org.db.commit()
    history = SubthreadHistory(org, lambda: rights(parent))

    def collect(p):
        prompt = p.begin()
        assert len(prompt) <= 524288 and b"outside" not in prompt
        window = json.loads(prompt)
        assert window["history"] == [dict(seq=i, speaker="founder", text=t)
                                     for i, t in enumerate(rows, 1) if i > window["omitted"]]
        seen = []
        cursor = None
        sizes = []
        for n in range(128):
            raw = p.page(n, arguments={"cursor": cursor})
            sizes.append(len(raw))
            assert len(raw) <= 65536 and sum(sizes) <= 8388608
            page = json.loads(raw)
            for part in page["rows"]:
                if part["offset"] == 0:
                    seen.append(b"")
                assert part["seq"] == len(seen) and part["speaker"] == "founder"
                assert part["offset"] == len(seen[-1])
                seen[-1] += part["text"].encode()
            cursor = page["next"]
            if cursor is None:
                assert page["end"]
                break
        assert max(sizes) == 65536 and seen == [row.encode() for row in rows]
        p.final(dict(FINISH, answer=seen[0].decode()))
        p.complete()

    assert Peer(Owner(history)).run(collect).candidate.answer == "outside"


async def test_prompt(venue):
    history = await sample(venue)
    base = dict(question="", discussion="child", lead=LEAD, invitees=["keeper"], speaker="keeper",
                phase="opening", remaining=2, replies=[], history=[], omitted=1)
    for delta in (-1, 0, 1):
        n = 524288 + delta - len(wire(base))
        question = '"' * (n // 2) + "a" * (n % 2)
        owner = Owner(history, question=question)
        if delta == 1:
            with pytest.raises(ValueError, match="prompt_too_large"):
                Prepared(history, owner)
            assert owner.process is None
            continue

        def large(p):
            text = p.begin(pressure=True)
            assert text == wire(dict(base, question=question))
            assert len(text) == 524288 + delta
            assert 1000000 < len(wire(p.trace[-1])) < 1052672
            p.final(FINISH)
            p.complete()

        assert Peer(owner).run(large).candidate.answer == "ok"


async def test_budgets(venue):
    history = await sample(venue)
    for budget in ("frame", "count", "wire", "stderr", "depth", "answer"):
        for delta in (-1, 0, 1):
            def boundary(p):
                p.begin()
                if budget == "stderr":
                    p.send(b"x" * (262144 + delta), p.err)
                if budget == "stderr" and delta == 1:
                    assert select.select([p.reader], [], [], 2)[0]
                    return
                p.final(dict(FINISH, answer="z" * (32768 + delta)) if budget == "answer" else FINISH)
                p.complete()
                # Terminal drain must account for all three streams and reject
                # late corruption. Padding is an ordinary rate notification.
                def pad(size):
                    template = b'{"method":"account/rateLimits/updated","params":{"padding":""}}\n'
                    p.send(template[:-4] + b"a" * (size - len(template)) + template[-4:])

                if budget == "frame":
                    pad(1052672 + delta)
                elif budget == "depth":
                    n = 24 + delta - 2
                    p.send(b'{"method":"account/rateLimits/updated","params":{"n":' +
                           b"[" * n + b"]" * n + b"}}\n")
                elif budget == "count":
                    count = 4096 + delta - len(p.sent)
                    p.send(b'{"method":"account/rateLimits/updated","params":{}}\n' * count)
                elif budget == "wire":
                    left = 25165824 + delta - sum(len(wire(x)) + 1 for x in p.trace + p.sent)
                    while left > 1048576:
                        pad(1000000)
                        left -= 1000000
                    pad(left)

            outcome = Peer(Owner(history)).run(boundary)
            assert bool(outcome.candidate) == (delta <= 0), (budget, delta)


async def test_content(venue):
    from uuid import uuid4

    from runtime.org_secrets.store import store_for

    org, client = venue
    parent = await compose(client, "scope-only")
    live = rights(parent)
    history = SubthreadHistory(org, lambda: live)
    for point in ("restored", "body", "escaped", "candidate", "frame"):
        peer = Peer(Owner(history))

        def revoke(p):
            nonlocal live
            if point == "frame":
                key = p.negotiate()
                with p.owner.lock:
                    store_for(org.root).mutate("replace", "TEST_ONLY", '"outputSchema":', str(uuid4()))
                    p.event(id=key, result=p.start)
                p.event(id=p.hooks(), result={"data": [p.inventory]})
                return
            p.begin()
            if point in ("escaped", "candidate"):
                p.final('{"answer":"private-\\u0063anary","target":null,"reason":null}')
                with p.owner.lock:
                    if point == "candidate":
                        store_for(org.root).mutate("replace", "TEST_ONLY", "private-canary", str(uuid4()))
                    p.complete()
                return
            p.announce(cursor=None)
            with p.owner.lock:
                if point == "body":
                    org.db.execute("UPDATE thread_messages SET body_markdown='edited' WHERE thread_id=?", (parent,))
                    org.db.commit()
                else:
                    live = replace(live, common=(), generation=2)
                    live = replace(rights(parent), generation=3)
                p.call()

        result = peer.run(revoke, expect_close=True)
        assert result.candidate is None and not peer.extra, point
        live = rights(parent)
        if point == "body":
            org.db.execute("UPDATE thread_messages SET body_markdown='scope-only' WHERE thread_id=?", (parent,))
            org.db.commit()
        if point == "escaped":
            store_for(org.root).mutate("replace", "TEST_ONLY", "unrelated", str(uuid4()))
    store_for(org.root).mutate("replace", "TEST_ONLY", "unrelated", str(uuid4()))
    assert Peer(Owner(history)).run(positive).candidate.answer == "ok"
