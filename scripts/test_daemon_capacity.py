"""Standalone synthetic capacity checks. No daemon lifespan or host probe.

PYTHONPATH=$PWD uv run --frozen pytest scripts/test_daemon_capacity.py -q --tb=short
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, ExitStack
import os
from pathlib import Path
import secrets
import threading
import time
from types import SimpleNamespace
from typing import Any, AsyncIterator
from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest
import yaml
from scripts.test_scoped_admission import env  # noqa: F401  (synthetic residue fixture)

URL = "/api/v1/orgs/{}/settings/daemon-capacity"
SCOPE = "config:daemon_capacity"


def pair(tasks: int, sessions: int) -> dict[str, int]:
    return dict(queue_workers=tasks, host_global_session_cap=sessions)


def live(snapshot: dict, tasks: int, sessions: int, **extra: Any) -> dict:
    return dict(**pair(tasks, sessions), apply_live=True, rationale=uuid4().hex,
                expected_active=snapshot["active"], expected_saved=snapshot["next_start"], **extra)


def match(snapshot: dict) -> dict:
    return {"If-Match": '"' + snapshot["revision"] + '"'}


@asynccontextmanager
async def capacity_app(root: Path, supervisor: Any = None, dispatcher: Any = None) -> AsyncIterator:
    """Private homes, two real audit stores and the authenticated ASGI routes."""
    home = root / "daemon"
    home.mkdir(mode=0o700, exist_ok=True)
    with ExitStack() as stack:
        env = {k: v for k, v in os.environ.items() if not k.lower().startswith("happyranch_")}
        env.update(HOME=str(root), HAPPYRANCH_DAEMON_HOME=str(home))
        stack.enter_context(patch.dict(os.environ, env, clear=True))
        from runtime.config import Settings
        from runtime.daemon import paths
        from runtime.daemon.app import create_app
        from runtime.daemon.state import DaemonState
        from runtime.infrastructure.database import Database
        from runtime.infrastructure.org_access_fence import OrgAccessFence, bind_org_fence, unbind_org_fence
        from runtime.orchestrator.host_supervisor import build_default_host_supervisor
        from runtime.platform.passthrough_backend import PassthroughBackend
        from runtime.runtime import RuntimeDir

        runtime = RuntimeDir.init(root / "data")
        if supervisor is None:
            supervisor = build_default_host_supervisor(backend=PassthroughBackend())
        state = DaemonState(runtime, Settings(), host_supervisor=supervisor)
        stack.callback(state.metrics_store.close)
        stack.callback(state.direct_connect_authority_store.close)
        for slug in ("alpha", "beta"):
            org = runtime.orgs_dir / slug
            (org / "org").mkdir(parents=True)
            fence = OrgAccessFence.acquire(org)
            stack.callback(fence.close)
            bind_org_fence(fence)
            stack.callback(unbind_org_fence, fence)
            db = Database(org / "happyranch.db")
            stack.callback(db.close)
            state.orgs[slug] = SimpleNamespace(root=org, slug=slug, db=db)
        state.queue.bind_loop(asyncio.get_running_loop())
        state.queue.start_workers(dispatcher, n=state.settings.queue_workers, admission=supervisor._admission)
        headers = {"Authorization": "Bearer " + paths.ensure_token()}
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(state)),
                                         base_url="http://127.0.0.1", headers=headers) as client:
                yield client, state, home / "config.yaml"
        finally:
            state.queue.close_admission()
            supervisor.shutdown()
            await state.queue.stop()


async def read(client: httpx.AsyncClient, slug: str = "alpha") -> dict:
    response = await client.get(URL.format(slug))
    assert response.status_code == 200
    return response.json()


@pytest.mark.asyncio
async def test_review_and_staging(tmp_path: Path) -> None:
    async with capacity_app(tmp_path) as (client, state, path):
        from runtime.config import Settings
        url = URL.format("alpha")
        old = await read(client)
        assert old["persisted_yaml"] == dict.fromkeys(pair(6, 13))
        assert old["active"] == old["next_start"] == old["running_at_daemon_start"] == pair(6, 13)
        assert old["safety_cap"] == old["effective_admission_cap"] == 4
        assert old["live_apply_supported"] and old["usage"] == dict(busy_tasks=0, task_sessions=0, total_sessions=0)
        draft = live(old, 8, 13)
        assert (await client.get(url, headers={"Authorization": ""})).status_code == 401
        assert (await client.put(url, headers={"Authorization": ""}, json=draft)).status_code == 401
        for headers, code in [({}, 428), ({"If-Match": old["revision"]}, 400),
                              ({"If-Match": 'W/"x"'}, 400), (list(match(old).items()) * 2, 400)]:
            assert (await client.put(url, headers=headers, json=draft)).status_code == code
        for key in draft:
            assert (await client.put(url, headers=match(old), json={k: v for k, v in draft.items() if k != key})).status_code == 422
        for changes in [*({"queue_workers": v} for v in (0, -1, True, 2.5, "2")),
                        {"host_global_session_cap": False}, {"rationale": " "}, {"rationale": "x" * 1001},
                        {"apply_live": 1}, {"apply_live": False}, {"apply_live": None},
                        {"expected_saved": pair(True, 13)}, {"confirm_pending": None},
                        {"pending_action": "activate", "confirm_pending": True}]:
            assert (await client.put(url, headers=match(old), json=draft | changes)).status_code == 422
        assert not path.exists() and await read(client) == old
        staged = dict(**pair(8, 13), rationale=uuid4().hex)
        res = await client.put(url, headers=match(old), json=staged)
        assert res.status_code == 200
        pending = await read(client, "beta")
        assert pending["restart_pending"] and pending["active"] == pair(6, 13)
        assert pending["next_start"] == pair(8, 13)
        for extra in ({}, {"pending_action": "activate"}, {"confirm_pending": True},
                      {"pending_action": "activate", "confirm_pending": 1},
                      {"pending_action": "activate", "confirm_pending": True}):
            assert (await client.put(url, headers=match(pending), json=live(pending, 6, 15, **extra))).status_code == 422
        choice = live(pending, 8, 13, pending_action="activate", confirm_pending=True)
        res = await client.put(url, headers=match(pending), json=choice)
        assert res.status_code == 200 and res.json()["revision"] == pending["revision"]
        assert res.json()["active"] == pair(8, 13) and not res.json()["restart_pending"]
        stale = await client.put(URL.format("beta"), headers=match(pending), json=choice)
        assert stale.status_code == 409 and stale.json()["detail"]["latest"]["active"] == pair(8, 13)
        assert (await client.put(url, headers=match(pending), json=staged | pair(6, 13))).status_code == 200
        review = await read(client)
        replacement = live(review, 6, 15, pending_action="replace", confirm_pending=True)
        assert (await client.put(url, headers=match(review), json=replacement)).status_code == 200
        current = await read(client, "beta")
        assert current["active"] == current["next_start"] == pair(6, 15)
        assert Settings().host_global_session_cap == 15 and current["running_at_daemon_start"] == pair(6, 13)
        huge = 2**53 - 1
        res = await client.put(url, headers=match(current), json=live(current, huge, 15))
        assert res.status_code == 200 and res.json()["active"] == pair(huge, 15)
        assert len(state.queue._worker_tasks) == 1


@pytest.mark.asyncio
async def test_environment_and_conflict(tmp_path: Path) -> None:
    async with capacity_app(tmp_path) as (client, state, path):
        path.write_text("daemon_port: 23456\n")
        url = URL.format("alpha")
        with patch.dict(os.environ, {"happyranch_queue_workers": "6"}):
            start = await read(client)
            assert start["environment_shadowed"] == ["queue_workers"]
            assert (await client.put(url, headers=match(start), json=live(start, 8, 13))).status_code == 422
            legacy = dict(**pair(8, 13), rationale=uuid4().hex)
            assert (await client.put(url, headers=match(start), json=legacy)).status_code == 422
            legacy["confirm_environment_shadow"] = True
            saved = await client.put(url, headers=match(start), json=legacy)
            assert saved.status_code == 200 and saved.json()["active"] == saved.json()["next_start"] == pair(6, 13)
        reviewed = await read(client)
        requests = [live(reviewed, n, 15, pending_action="replace", confirm_pending=True) for n in (7, 9)]
        replies = await asyncio.gather(*(client.put(URL.format(org), headers=match(reviewed), json=body)
                                         for org, body in zip(("alpha", "beta"), requests)))
        assert sorted(r.status_code for r in replies) == [200, 409]
        i = next(i for i, r in enumerate(replies) if r.status_code == 200)
        winner = ("alpha", "beta")[i]
        final = await read(client)
        assert final["active"] == final["next_start"] == pair((7, 9)[i], 15)
        assert yaml.safe_load(path.read_bytes())["daemon_port"] == 23456
        first, last = state.orgs[winner].db.get_audit_logs(SCOPE)[-2:]
        assert first["action"].endswith("write_authorized") and last["action"].endswith("succeeded")
        for row in (first, last):
            assert row["agent"] == "daemon-bearer-holder"
            body = row["payload"]
            assert body["correlation_id"] == first["payload"]["correlation_id"]
            assert body["revision_before"] == reviewed["revision"] and body["revision_after"] == final["revision"]
            assert body["new"] == final["active"] and body["prior"] == pair(8, 13)
            assert secrets.compare_digest(body["rationale"], requests[i]["rationale"])


@pytest.mark.asyncio
async def test_publication_faults(tmp_path: Path) -> None:
    async with capacity_app(tmp_path) as (client, state, path):
        from runtime.daemon import capacity_config as config
        from runtime.config import Settings
        db = state.orgs["alpha"].db
        audit = db.insert_audit_log
        start = await read(client)
        for fault in ("authorization", "replace", "verify", "snapshot", "terminal", "lost"):
            before = await read(client)
            target = pair(8 if before["active"]["queue_workers"] == 6 else 6, 15)
            if before["restart_pending"]:
                action = "activate" if before["next_start"] == target else "replace"
                extra = dict(pending_action=action, confirm_pending=True)
            else:
                extra = {}
            draft = live(before, *target.values(), **extra)
            rows = len(db.get_audit_logs(SCOPE))
            authorized = threading.Event()

            def write(**kwargs: Any) -> None:
                if kwargs["action"].endswith("authorized"):
                    if fault == "authorization":
                        raise OSError
                    audit(**kwargs)
                    authorized.set()
                    return
                if fault == "terminal":
                    raise OSError
                audit(**kwargs)

            replace = os.replace

            def commit(*args: Any) -> None:
                assert authorized.is_set()
                if fault == "replace":
                    raise OSError
                replace(*args)

            with ExitStack() as faults:
                faults.enter_context(patch.object(db, "insert_audit_log", write))
                faults.enter_context(patch.object(os, "replace", commit))
                if fault in {"verify", "snapshot"}:
                    name = "snapshot" if fault == "snapshot" else "_verify_published_values"
                    faults.enter_context(patch.object(config, name, side_effect=OSError))
                response = await client.put(URL.format("alpha"), headers=match(before), json=draft)
            fresh = await read(client, "beta")
            assert fresh["running_at_daemon_start"] == start["active"]
            assert fresh["active"] == (before["active"] if fault in {"authorization", "replace", "verify"} else target)
            assert fresh["next_start"] == (before["next_start"] if fault in {"authorization", "replace"} else target)
            assert Settings().queue_workers == fresh["next_start"]["queue_workers"]
            actions = [row["action"].removeprefix("daemon_capacity_config_") for row in db.get_audit_logs(SCOPE)[rows:]]
            assert actions == {"authorization": [], "replace": ["write_authorized", "failed"],
                               "verify": ["write_authorized", "publication_uncertain"],
                               "snapshot": ["write_authorized", "publication_uncertain"],
                               "terminal": ["write_authorized"], "lost": ["write_authorized", "succeeded"]}[fault]
            if fault != "lost":
                assert response.status_code == 503
                detail = response.json()["detail"]
                assert detail["code"] == {"authorization": "audit_failed", "replace": "config_write_failed"}.get(
                    fault, "config_publication_uncertain")
                if fault != "authorization":
                    assert detail["artifact_state"] == "absent"


def test_same_key_overlap_and_spacing() -> None:
    from runtime.orchestrator.throttle import ProviderThrottle

    for key in ("codex", "claude", "opencode", "pi", "custom"):
        starts = []
        gate = ProviderThrottle(ceiling_default=1, ceiling_overrides={key: 1}, spacing_seconds=.03)
        running, release, entered = threading.Event(), threading.Event(), threading.Event()

        def first() -> None:
            starts.append(time.monotonic())
            running.set()
            release.wait(3)

        thread = threading.Thread(target=gate.run_contained, args=(key, first))
        thread.start()
        try:
            assert running.wait(1)
            gate.run("independent", lambda: starts.append(time.monotonic()))
            gate.run(key, lambda: (starts.append(time.monotonic()), entered.set()))
            assert entered.is_set() and thread.is_alive()
            assert starts[0] <= starts[1] < starts[2] and starts[2] - starts[0] >= .029
        finally:
            release.set()
            thread.join(4)
        assert not thread.is_alive()


@pytest.mark.asyncio
async def test_pause_between_dequeue_and_grant(tmp_path: Path) -> None:
    """At 2/1 -> 1/2 the older task must wait while an eligible reply passes."""
    from runtime.orchestrator.host_supervisor import AdmissionRequest

    running = [threading.Event() for _ in range(3)]
    finish = [threading.Event() for _ in running]
    retired = []

    class Dispatcher:
        def worker_started(self, slug: str, key: str) -> str:
            return key

        def worker_finished(self, slug: str, key: str, owner: str) -> None:
            retired.append(owner)

        def heartbeat(self, *args: Any) -> None:
            pass

        def run_step(self, slug: str, key: str, metadata: Any) -> None:
            lease = admission.acquire(AdmissionRequest(slug, "task", key, "codex"), timeout=5)
            if lease:
                try:
                    running[int(key)].set()
                    finish[int(key)].wait(5)
                finally:
                    lease.release()

    async def wait_for(condition: Any) -> None:
        async with asyncio.timeout(4):
            while not condition():
                await asyncio.sleep(.005)

    async with capacity_app(tmp_path, dispatcher=Dispatcher()) as (client, state, path):
        admission = state.host_supervisor._admission
        queue = state.queue
        admission.apply_capacity(2, 1)
        try:
            queue.enqueue("alpha", "0")
            await wait_for(running[0].is_set)
            queue.enqueue("beta", "1")
            queue.enqueue("alpha", "2")
            await wait_for(lambda: admission.queue_depth() == 1)
            admission.apply_capacity(1, 2)
            reply = await asyncio.to_thread(admission.acquire, AdmissionRequest("beta", "thread", "R", "codex"), 2)
            assert reply is not None
            assert (await read(client))["usage"] == dict(busy_tasks=2, task_sessions=1, total_sessions=2)
            assert not running[1].is_set() and queue.pending_slugs() == {"alpha", "beta"}
            reply.release()
            finish[0].set()
            await wait_for(running[1].is_set)
            assert admission.admitted_total() == 3 and not running[2].is_set()
            admission.apply_capacity(2, 1)
            await wait_for(lambda: admission.queue_depth() == 1)
            queue.close_admission()
            admission.shutdown()
            finish[1].set()
            await queue.stop()
            assert not running[2].is_set() and sorted(retired) == ["0", "1", "2"]
            assert admission.admitted_total() == admission.released_total() == 3
            assert not queue.pending_slugs() and not admission.queue_depth()
            assert not (await read(client))["live_apply_supported"]
        finally:
            for event in finish:
                event.set()


@pytest.mark.asyncio
async def test_publication_does_not_block_admission(tmp_path: Path) -> None:
    from runtime.orchestrator.host_supervisor import AdmissionRequest
    async with capacity_app(tmp_path) as (client, state, path):
        from runtime.daemon import capacity_config
        for target, owner, name in [(7, state.orgs["alpha"].db, "insert_audit_log"),
                                    (8, capacity_config, "_atomic_write")]:
            stalled, resume = threading.Event(), threading.Event()
            original = getattr(owner, name)

            def slow(*args: Any, **kwargs: Any) -> Any:
                stalled.set()
                assert resume.wait(4)
                return original(*args, **kwargs)

            old = await read(client)
            with patch.object(owner, name, slow):
                put = asyncio.create_task(client.put(URL.format("alpha"), headers=match(old),
                                                     json=live(old, target, 15)))
                try:
                    assert await asyncio.to_thread(stalled.wait, 2)
                    admission = state.host_supervisor._admission
                    async with asyncio.timeout(2):
                        lease = await asyncio.to_thread(admission.acquire, AdmissionRequest("beta", "thread", "R", "pi"), 1)
                        assert lease and admission.capacity()["active"] == old["active"]
                        await asyncio.to_thread(lease.release)
                finally:
                    resume.set()
                    result = await put
                assert result.status_code == 200 and result.json()["active"] == pair(target, 15)


@pytest.mark.asyncio
async def test_sensitive_and_remote_refusal(tmp_path: Path) -> None:
    import json
    from datetime import datetime, timezone
    from runtime.org_secrets.keyring import OSKeyring
    from runtime.org_secrets.store import store_for
    from runtime.remote_access.gateway import ConnectorGateway
    from runtime.remote_access.policy import PolicyEnvelope, RoutePolicyConsumer

    artifact = json.loads((Path(__file__).resolve().parents[1] / "runtime/remote_access/route_policy.json").read_text())
    policy = RoutePolicyConsumer.from_envelope(PolicyEnvelope(
        schema_version=1, artifact_version=artifact["version"], artifact=artifact, issued_at=datetime.now(timezone.utc)))
    url = URL.format("alpha")
    for method in ("GET", "PUT"):
        target = SimpleNamespace(method=method, path=url, collapsed=False)
        assert ConnectorGateway()._step_allowlist(None, SimpleNamespace(policy=policy),
                                                  SimpleNamespace(normalized=target)).deny_category == "route"
    async with capacity_app(tmp_path) as (client, state, path):
        with patch.object(OSKeyring, "read", return_value=secrets.token_bytes(32)):
            org = state.orgs["alpha"]
            text = uuid4().hex
            store_for(org.root).mutate("create", "SYNTH_NAME", text, str(uuid4()))
            old = await read(client)
            body = live(old, 8, 13)
            body["rationale"] = text
            response = await client.put(url, headers=match(old), json=body)
            assert response.status_code == 409
            assert not path.exists() and await read(client) == old and not org.db.get_audit_logs(SCOPE)


@pytest.mark.asyncio
async def test_native_backpressure_and_refusal(monkeypatch: pytest.MonkeyPatch) -> None:
    """Real startup refusal must leave the original FIFO and close barrier intact."""
    from runtime.daemon import queue as native
    from runtime.daemon.org_state import OrgState, _OrgBusyError
    from runtime.orchestrator.host_supervisor import AdmissionController, AdmissionRequest

    admission = AdmissionController(cap=13, safety_cap=4)
    queue = native.TaskQueue()
    # Use actual attachment accounting and close, with no DB or services.
    org = object.__new__(OrgState)
    org._native_task_users, org._runner_tasks = set(), set()
    org._cleanup_diagnostic_users, org._thread_release_users = set(), set()
    closed = []
    org.db = SimpleNamespace(close=lambda: closed.append(True))
    org.dashboard_projection = SimpleNamespace(cancel_scheduler=lambda: None)
    ids = [str(i) for i in range(40)]
    finish = {key: threading.Event() for key in ids}
    taken, prepared, beats, entered, retired, released = [], [], [], [], [], []
    refused, starts = [], []
    start = threading.Thread.start
    take = admission.take_task

    def observe(pop: Any) -> Any:
        item = take(pop)
        if item is not None:
            taken.append(item[1])
        return item

    def launch(thread: threading.Thread) -> None:
        if thread.name.startswith("task-run"):
            if pressure.is_set():
                refused.append(time.monotonic())
                raise RuntimeError("synthetic native refusal")
            starts.append(thread)
        start(thread)

    class Dispatcher:
        def task_attachment(self, slug: str) -> OrgState:
            return org

        def worker_started(self, slug: str, key: str, *, attachment: OrgState) -> str:
            assert attachment is org
            prepared.append(key)
            return key

        def worker_finished(self, slug: str, key: str, owner: str) -> None:
            assert key == owner
            retired.append(key)

        def heartbeat(self, slug: str, key: str, owner: str, *, attachment: OrgState) -> None:
            assert attachment is org and owner == key
            beats.append(key)

        def run_step(self, slug: str, key: str, metadata: Any, *, attachment: OrgState) -> None:
            assert attachment is org and metadata == {"id": key}
            lease = admission.acquire(AdmissionRequest(slug, "task", key, "codex"), timeout=8)
            assert lease
            try:
                entered.append(key)
                assert finish[key].wait(8)
            finally:
                lease.release()
                released.append(key)

    async def until(check: Any) -> None:
        async with asyncio.timeout(5):
            while not check():
                await asyncio.sleep(.005)

    pressure = threading.Event()
    monkeypatch.setattr(threading.Thread, "start", launch)
    monkeypatch.setattr(admission, "take_task", observe)
    monkeypatch.setattr(native, "HEARTBEAT_INTERVAL_SECONDS", .02)
    queue.start_workers(Dispatcher(), admission=admission)
    admission.apply_capacity(2**53 - 1, 15)
    try:
        for key in ids[:6]:
            queue.enqueue("alpha", key, metadata={"id": key})
        await until(lambda: len(entered) == 4 and admission.queue_depth() == 2)
        pressure.set()
        for key in ids[6:]:
            queue.enqueue("alpha", key, metadata={"id": key})
        await until(lambda: len(refused) >= 2)
        assert refused[1] - refused[0] >= .04
        assert taken == ids[:6] and not queue.enqueue_if_absent("alpha", "6")
        assert [item[1] for item in queue._queue._queue] == ids[6:]
        assert len(org._native_task_users) == len(queue._native_work) == 6
        with pytest.raises(_OrgBusyError, match="native_tasks_in_flight"):
            org.close()
        before = len(beats)
        reply = asyncio.create_task(asyncio.to_thread(
            admission.acquire, AdmissionRequest("beta", "thread", "R", "codex"), 4))
        await until(lambda: admission.queue_depth() == 3 and len(beats) > before)
        for key in entered[:3]:
            finish[key].set()
        lease = await reply
        assert lease
        lease.release()
        await until(lambda: len(retired) == 3)
        assert taken == ids[:6] and len(starts) == 6
        pressure.clear()
        await until(lambda: admission.queue_depth() == 6)
        assert len(starts) == 13 and sum(t.is_alive() for t in starts) == 10
        assert taken == ids[:13] and queue._queue.qsize() == 27
        for event in finish.values():
            event.set()
        await asyncio.wait_for(queue._queue.join(), 5)
        await until(lambda: not admission.capacity()["usage"]["busy_tasks"])
    finally:
        for event in finish.values():
            event.set()
        queue.close_admission()
        admission.shutdown()
        await queue.stop()
    assert taken == ids and len(starts) == len(ids)
    for sequence in (prepared, entered, retired, released):
        assert sorted(sequence) == sorted(ids)
    assert admission.admitted_total() == admission.released_total() == len(ids) + 1
    assert not any(admission.capacity()["usage"].values())
    assert not admission.queue_depth() and not queue._queue.qsize() and not queue.pending_slugs()
    assert not queue._native_work and not org._native_task_users
    org.close()
    assert closed == [True]


@pytest.mark.asyncio
async def test_uncertain_native_submit_is_never_replayed(monkeypatch: pytest.MonkeyPatch) -> None:
    """An executor can accept the callable before reporting a submission error."""
    from concurrent.futures import ThreadPoolExecutor
    from runtime.daemon.queue import TaskQueue
    from runtime.orchestrator.host_supervisor import AdmissionController

    queue = TaskQueue()
    admission = AdmissionController(cap=4)
    calls, retired, submitted = [], [], []
    submit = ThreadPoolExecutor.submit

    class Dispatcher:
        def worker_started(self, slug: str, key: str) -> str:
            return key

        def worker_finished(self, slug: str, key: str, owner: str) -> None:
            retired.append(owner)

        def heartbeat(self, *args: Any) -> None:
            pass

        def run_step(self, slug: str, key: str, metadata: Any) -> None:
            calls.append(key)

    dispatcher = Dispatcher()

    def uncertain(pool: ThreadPoolExecutor, fn: Any, *args: Any, **kwargs: Any) -> Any:
        future = submit(pool, fn, *args, **kwargs)
        if getattr(fn, "func", None) == dispatcher.run_step:
            submitted.append(future)
            raise RuntimeError("lost submission receipt")
        return future

    monkeypatch.setattr(ThreadPoolExecutor, "submit", uncertain)
    queue.start_workers(dispatcher, admission=admission)
    queue.enqueue("alpha", "once")
    async with asyncio.timeout(3):
        while not submitted or not submitted[0].done() or not all(w.task.done() for w in queue._native_work):
            await asyncio.sleep(.005)
    with pytest.raises(RuntimeError, match="native_task_drain_incomplete"):
        await queue.stop()
    assert calls == ["once"] and len(submitted) == 1 and not retired
    assert queue.pending_slugs() == {"alpha"} and admission.capacity()["usage"]["busy_tasks"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(("count", "late"), [(5, False), (6, False), (40, False), (6, True)])
async def test_scoped_preparation_progress(count: int, late: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    """A scoped hold cannot consume the whole path to an otherwise idle host."""
    from runtime.daemon import queue as native
    from runtime.orchestrator.host_supervisor import (
        AdmissionController, AdmissionRequest, AdmissionScope, ResidueAccountant, canary_policy,
    )

    residue = ResidueAccountant(policy=canary_policy())
    admission = AdmissionController(cap=13, safety_cap=4, gates=[residue])
    residue.set_waker(admission.wake)
    cause = "task_cleanup_capture:beta"

    def hold() -> int:
        return residue.note_measurement_failure(
            "task_cleanup_capture_pending", cause_id=cause, scope=AdmissionScope("org", "beta"),
            revision=("beta", "/synthetic/beta/happyranch.db"),
        )

    queue = native.TaskQueue()
    queue.bind_loop(asyncio.get_running_loop())
    ids = [str(i) for i in range(count)]
    prepared, beats, entered, retired, released, taken = [], [], [], [], [], []
    requests: dict[str, AdmissionRequest] = {}
    resume = threading.Event()
    arrivals, grants = [], []
    tickets, leases = set(), set()
    refresh, take = admission._refresh_locked, admission.take_task

    def observe(*args: Any, **kwargs: Any) -> Any:
        selected = refresh(*args, **kwargs)
        # Observe insertion and ownership while the condition is still held.
        for entry in admission._queue:
            if entry.ticket not in tickets:
                tickets.add(entry.ticket)
                arrivals.append(entry.request.logical_id)
        for number, ctx in admission._ownerships.items():
            if number not in leases:
                leases.add(number)
                grants.append(ctx._logical_id)
        return selected

    def record(pop: Any) -> Any:
        item = take(pop)
        if item is not None:
            taken.append(item[1])
        return item

    class Dispatcher:
        def worker_started(self, slug: str, key: str) -> str:
            prepared.append(key)
            return key

        def heartbeat(self, slug: str, key: str, owner: str) -> None:
            assert key == owner
            beats.append(key)

        def worker_finished(self, slug: str, key: str, owner: str) -> None:
            assert key == owner
            retired.append(key)

        def run_step(self, slug: str, key: str, metadata: Any) -> None:
            assert metadata == {"key": key}
            req = requests[key] = AdmissionRequest(slug, "task", key, "codex", agent_id="worker" + key)
            if late and slug == "beta":
                assert resume.wait(8)
            lease = admission.acquire(req)
            if lease:
                entered.append(key)
                lease.release()
                released.append(key)

    async def until(check: Any) -> None:
        async with asyncio.timeout(3):
            while not check():
                await asyncio.sleep(.003)

    monkeypatch.setattr(admission, "_refresh_locked", observe)
    monkeypatch.setattr(admission, "take_task", record)
    monkeypatch.setattr(native, "HEARTBEAT_INTERVAL_SECONDS", .02)
    queue.start_workers(Dispatcher(), n=6, admission=admission)
    try:
        if not late:
            generation = hold()
        for key in ids:
            queue.enqueue("beta", key, metadata={"key": key})
        if late:
            await until(lambda: len(requests) == count)
            generation = hold()
        assert not residue.evaluate(AdmissionRequest("beta", "task", "0", "codex", agent_id="worker0")).admit
        admission.apply_capacity(8, 13)
        queue.enqueue("alpha", "A", metadata={"key": "A"})
        resume.set()
        # No cancellation, release, clearance, extra Apply or rescue wake.
        await until(lambda: retired == ["A"])
        assert entered == released == ["A"] and "A" in beats
        await until(lambda: admission.capacity()["usage"]["busy_tasks"] == (count if late else 0))
        assert not admission.active_count()
        assert taken == (ids + ["A"] if late else ["A"])
        if late:
            await until(lambda: admission.queue_depth() == count)
            before = len(beats)
            await until(lambda: len(beats) > before)
            assert requests["0"].cancellation.cancel()
            await until(lambda: "0" in retired)
        else:
            assert [item[1] for item in queue._queue._queue] == ids
            assert not queue.enqueue_if_absent("beta", "0")
        reply = await asyncio.to_thread(admission.acquire, AdmissionRequest("alpha", "thread", "R", "codex"), 2)
        assert reply
        reply.release()
        assert not residue.handle_successful_reprobe(cause_id=cause, generation=generation + 1).accepted
        await asyncio.sleep(.04)
        assert entered == ["A"] and queue.pending_slugs() == {"beta"}
        assert residue.handle_successful_reprobe(cause_id=cause, generation=generation).accepted
        await asyncio.wait_for(queue._queue.join(), 5)
        await until(lambda: not admission.capacity()["usage"]["busy_tasks"])
    finally:
        resume.set()
        queue.close_admission()
        admission.shutdown()
        await queue.stop()

    expected = ids[1:] if late else ids
    assert taken == (ids + ["A"] if late else ["A"] + ids)
    assert sorted(prepared) == sorted(retired) == sorted(ids + ["A"])
    assert sorted(entered) == sorted(released) == sorted(expected + ["A"])
    assert sorted(arrivals) == sorted(ids + ["A", "R"])
    assert grants == ["A", "R"] + [key for key in arrivals if key in expected]
    assert admission.admitted_total() == admission.released_total() == len(expected) + 2
    assert not any(admission.capacity()["usage"].values()) and not admission.queue_depth()
    assert not queue.pending_slugs() and not queue._pending_counts and not queue._native_work


@pytest.mark.asyncio
@pytest.mark.parametrize(("limit", "total", "safety", "others", "count", "tail"), [
    (8, 13, 4, 3, 6, "A"), (8, 13, 4, 3, 7, "A"), (8, 13, 4, 3, 7, "B"),
    (8, 4, None, 3, 7, "A"), (11, 13, 4, 0, 10, "B"), (13, 13, None, 0, 12, "A"),
    (2**53 - 1, 15, 4, 3, 256, "A"), (2**53 - 1, 2**53 - 1, None, 0, 256, "B"),
])
async def test_retained_cleanup_progress(
    limit: int, total: int, safety: int | None, others: int, count: int, tail: str,
    env: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """Unknown host → retained A/x. Eligible work finishes before any relief."""
    from runtime.daemon.dispatcher import Dispatcher
    from runtime.daemon.org_state import OrgState
    from runtime.daemon.queue import TaskQueue
    from runtime.daemon.task_cleanup_recovery import TaskCleanupPublisher
    from runtime.infrastructure.team_move_store import TeamMoveStore
    from runtime.infrastructure.workflow_schema import initialize_fresh_org_database
    from runtime.models import TaskRecord
    from runtime.orchestrator.host_supervisor import AdmissionController, AdmissionRequest, AdmissionScope
    from runtime.orchestrator.team_move import TeamMoveCoordinator

    gate = env.accountant
    admission = AdmissionController(cap=13, safety_cap=safety, gates=[gate])
    gate.set_waker(admission.wake)
    queue = TaskQueue()
    ids = [f"T{i}" for i in range(count)]
    taken, entries, retired, beats, starts, publications = [], [], [], [], [], []
    publish, start, take = TaskCleanupPublisher.publish, threading.Thread.start, admission.take_task

    def observe(publisher: Any, record: Any, observation: Any) -> bool:
        result = publish(publisher, record, observation)
        publications.append((record.phase, observation.quiescent, result))
        return result

    def starting(thread: threading.Thread) -> None:
        if thread.name.startswith("task-run"):
            starts.append(thread)
        start(thread)

    def pop(fn: Any) -> Any:
        item = take(fn)
        if item:
            taken.append(item[1])
        return item

    def run(task_id: str, metadata: dict) -> None:
        slug = metadata["slug"]
        task = orgs[slug].db.get_task(task_id)
        lease = admission.acquire(AdmissionRequest(slug, "task", task.id, "codex", agent_id=task.assigned_agent))
        if lease:
            with lease:
                entries.append(task_id)

    class TracedDispatcher(Dispatcher):
        def worker_started(self, slug: str, task_id: str, *, attachment: OrgState) -> str:
            assert attachment is orgs[slug] and attachment._native_task_users
            return task_id

        def heartbeat(self, slug: str, task_id: str, queue_owner: object = None, *, attachment: OrgState) -> None:
            assert attachment is orgs[slug] and task_id == queue_owner
            beats.append(task_id)

        def worker_finished(self, slug: str, task_id: str, owner: object) -> None:
            assert task_id == owner
            retired.append(task_id)

    other_db = initialize_fresh_org_database(tmp_path / "other.db", expected_org_slug="B")
    orgs = {}
    for slug, db in (("A", env.db), ("B", other_db)):
        org = object.__new__(OrgState)
        org.slug, org.db, org._native_task_users = slug, db, set()
        org.orchestrator = SimpleNamespace(_db=db, _slug=slug, run_step=run,
                                           _org_secrets=SimpleNamespace(ready=lambda: True))
        orgs[slug] = org
        TeamMoveCoordinator.for_org(TeamMoveStore(db, slug))
    state = SimpleNamespace(get_org=orgs.__getitem__, orgs_snapshot=lambda: orgs,
                            workflow_setup_roots={"A": object(), "B": object()})
    monkeypatch.setattr(TaskCleanupPublisher, "publish", observe)
    monkeypatch.setattr(threading.Thread, "start", starting)
    monkeypatch.setattr(admission, "take_task", pop)
    env.recovery.bind_orgs(state, None)
    record = env.record()
    for key in ids:
        env.db.insert_task(TaskRecord(id=key, assigned_agent="x", brief="synthetic"))
    orgs[tail].db.insert_task(TaskRecord(id="Y", assigned_agent="y", brief="synthetic"))
    queue.start_workers(TracedDispatcher(state), admission=admission)
    extra = [admission.acquire(AdmissionRequest("B", "thread", f"R{i}", "codex", agent_id="r"), 1)
             for i in range(others)]
    try:
        env.status = "unknown"
        env.turn()
        assert gate.cause_snapshot(record.record_id).scope == AdmissionScope()
        admission.apply_capacity(limit, total)
        for key in ids:
            queue.enqueue("A", key, metadata={"slug": "A"})
        queue.enqueue(tail, "Y", metadata={"slug": tail})
        await asyncio.sleep(.02)
        assert not starts and not taken and len(queue._pending_counts) == count + 1
        env.status = "dead"
        env.turn()
        cause = gate.cause_snapshot(record.record_id)
        assert cause.scope == AdmissionScope("agent", "A", "x") and cause.reason == "cleanup_pending"
        async with asyncio.timeout(3):
            while "Y" not in retired:
                await asyncio.sleep(.003)
        assert entries == retired == beats == taken == ["Y"]
        assert admission.released_total() == 1 and admission.active_count() == others
        assert [item[1] for item in queue._queue._queue] == ids
        assert not queue.enqueue_if_absent("A", ids[0])
        for _ in range(3):
            env.turn()
            current = gate.cause_snapshot(record.record_id)
            assert current.generation > cause.generation and current.scope == cause.scope
            cause = current
        assert publications == [("publish_pending", True, False)] * 4
        assert len(starts) <= 2 and not admission.queue_depth()
        # Synthetic publication relief only after the positive progress proof.
        env.recovery.publish_evidence = lambda *_: True
        env.turn()
        await asyncio.wait_for(queue._queue.join(), 8)
        assert taken == ["Y"] + ids
        assert sorted(entries) == sorted(retired) == sorted(taken)
    finally:
        for lease in extra:
            lease.release()
        queue.close_admission()
        admission.shutdown()
        await queue.stop()
        other_db.close()
    assert not queue.pending_slugs() and not any(o._native_task_users for o in orgs.values())
    assert admission.admitted_total() == admission.released_total() == count + 1 + others


@pytest.mark.asyncio
async def test_two_late_holds_one_opening() -> None:
    """Both holds arrive after dequeue. Neither can donate another speculative window."""
    from runtime.daemon.queue import TaskQueue
    from runtime.orchestrator.host_supervisor import (
        AdmissionController, AdmissionRequest, AdmissionScope, ResidueAccountant, canary_policy,
    )

    gate = ResidueAccountant(policy=canary_policy())
    admission = AdmissionController(cap=13, safety_cap=4, gates=[gate])
    gate.set_waker(admission.wake)
    queue = TaskQueue()
    barriers = {org: threading.Event() for org in ("beta", "gamma")}
    prepared, entries, retired, beats = [], [], [], []

    class Dispatcher:
        def worker_started(self, slug: str, key: str) -> str:
            prepared.append(key)
            return key

        def heartbeat(self, slug: str, key: str, owner: str) -> None:
            assert key == owner
            beats.append(key)

        def worker_finished(self, slug: str, key: str, owner: str) -> None:
            assert key == owner
            retired.append(key)

        def run_step(self, slug: str, key: str, metadata: Any) -> None:
            if slug in barriers:
                assert barriers[slug].wait(6)
            lease = admission.acquire(AdmissionRequest(slug, "task", key, "codex", agent_id="x"))
            if lease:
                with lease:
                    entries.append(key)

    async def until(check: Any) -> None:
        async with asyncio.timeout(2):
            while not check():
                await asyncio.sleep(.003)

    queue.start_workers(Dispatcher(), admission=admission)
    extra = [admission.acquire(AdmissionRequest("alpha", "thread", f"R{i}", "codex"), 1) for i in range(3)]
    holds = {}
    try:
        for slug, keys in (("beta", range(6)), ("gamma", [6])):
            for key in keys:
                queue.enqueue(slug, str(key))
            await until(lambda: len(prepared) == keys[-1] + 1)
            cause = "task_cleanup_capture:" + slug
            holds[cause] = gate.note_measurement_failure(
                "task_cleanup_capture_pending", cause_id=cause, scope=AdmissionScope("org", slug),
                revision=(slug, f"/synthetic/{slug}/happyranch.db"))
            barriers[slug].set()
            await until(lambda: admission.queue_depth() == len(prepared))
            if slug == "beta":
                admission.apply_capacity(8, 13)
        with admission._cv:
            waiting = [(w.ticket, w.enqueued_at) for w in admission._queue]
        queue.enqueue("alpha", "A")
        await until(lambda: retired == ["A"] and admission.capacity()["usage"]["busy_tasks"] == 7)
        assert entries == ["A"] and "A" in beats and admission.released_total() == 1
        with admission._cv:
            assert waiting == [(w.ticket, w.enqueued_at) for w in admission._queue]
        for cause, generation in reversed(holds.items()):
            assert gate.handle_successful_reprobe(cause_id=cause, generation=generation).accepted
            if cause.endswith("gamma"):
                await until(lambda: retired == ["A", "6"])
        await asyncio.wait_for(queue._queue.join(), 4)
    finally:
        for event in barriers.values():
            event.set()
        for lease in extra:
            lease.release()
        queue.close_admission()
        admission.shutdown()
        await queue.stop()
    assert sorted(entries) == sorted(retired) == sorted(prepared) == list("0123456A")
    assert admission.released_total() == admission.admitted_total() == 11
    assert not queue.pending_slugs() and not admission.queue_depth()
