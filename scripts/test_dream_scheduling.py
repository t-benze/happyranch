"""Offline scheduling cases for the maintained memory payload replay."""
from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack, closing
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

import httpx
import yaml

from runtime.config import Settings
from runtime.daemon.app import create_app
from runtime.daemon.dream_queue import DreamJob
from runtime.daemon.dream_scheduler import (
    dream_scheduler_loop, recover_running_dreams, schedule_due_dreams, select_dream_agents,
)
from runtime.daemon.lifetime_lock import LockProof
from runtime.daemon.state import DaemonState
from runtime.infrastructure.db.tasks import repository_preparation_event
from runtime.infrastructure.audit_logger import AuditLogger
from runtime.infrastructure.learnings_store import MemoryItem, MemoryStore
from runtime.models import DreamRecord, DreamStatus, TaskRecord, TaskStatus
from runtime.orchestrator._paths import OrgPaths
from runtime.orchestrator.org_config import (
    DreamingConfig, OrgConfigError, load_org_config, resolve_org_setting_dreaming, seed_org_settings_from_config,
    write_org_setting_to_db,
)
from runtime.orchestrator.producer_move import owner_for
from runtime.runtime import RuntimeDir
from runtime.workflows.authority import WorkflowAuthorityError
from scripts.org_fence_test_support import guardian_test_scope
from scripts.test_agent_retirement import HEADERS, PREFIX, files, fixture, retire, rows
from scripts.test_org_secrets import MemoryKeyring, OSKeyring, publication_state

UTC = timezone.utc
E = datetime(2026, 12, 16, 2, tzinfo=UTC)
DAY = timedelta(days=1)
MIN = timedelta(minutes=1)
US = timedelta(microseconds=1)
L = E - 4 * DAY + 10 * MIN
Q, IDLE = "qualified", "idle"
OFF, START = "signals_disabled", "startup_catch_up_disabled"
DEFAULTS = (3, 2)
KEYS = ("min_completed_tasks", "min_memory_writes")
WORKERS = tuple("abcdef")
Decision = tuple[str, str, int, int]


async def crash_publication(root: Path, boundary: str) -> None:
    """Exit only the disposable subprocess, with real on-disk SQLite and KB files."""
    from runtime.infrastructure.kb_store import KBStore
    backend = MemoryKeyring()
    with patch.object(OSKeyring,"read",lambda key: backend.read(key)), \
            patch.object(OSKeyring,"create",lambda key: backend.create(key)):
        async with fixture(root, workers=WORKERS) as (org, client):
            did = "DREAM-101"
            org.db.insert_dream(DreamRecord(id=did, agent_name="a", local_date=E.date().isoformat(),
                scheduled_for=E, window_end=E, status=DreamStatus.PENDING))
            if boundary == "possible":
                owner_for(org.db).reserve("dream", did).commit()
            org.db.update_dream(did, status=DreamStatus.RUNNING)
            write = KBStore._atomic_write
            def install(store: KBStore, target: Path, content: str, **kwargs) -> None:
                write(store, target, content, **kwargs)
                if target.name == ("oak.md" if boundary == "one" else "_index.md") and boundary != "committed":
                    os._exit(71)
            with patch.object(KBStore, "_atomic_write", install):
                result = await client.post(PREFIX+"/dreams/"+did+"/complete", json=dict(summary="Quiet",
                    kb_candidates=[dict(slug=name, title=name, topic="ops", rationale="why", body_markdown=name+"\n")
                                   for name in ("oak","pine")]))
                if result.status_code == 200:
                    os._exit(72)


class DreamSchedulingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        backend = MemoryKeyring()
        self.enterContext(patch.object(OSKeyring, "read", lambda key: backend.read(key)))
        self.enterContext(patch.object(OSKeyring, "create", lambda key: backend.create(key)))
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.stack = AsyncExitStack()
        self.addAsyncCleanup(self.stack.aclose)
        self.seq = 0

    async def fresh(self, names: str | tuple[str, ...] = "a", **settings: object) -> None:
        await self.stack.aclose()
        self.seq += 1
        self.root = self.tmp / str(self.seq)
        self.org, self.client = await self.stack.enter_async_context(fixture(self.root, workers=WORKERS))
        self.db = self.org.db
        self.n = 0
        self.configure(names, **settings)

    def available(self, names: str | tuple[str, ...]) -> None:
        # Vary real workspace availability without changing the enrolled roster.
        for name in (*WORKERS, "keeper", "manager", "other"):
            workspace = self.org.root / "workspaces" / name
            parked = self.org.root / f"absent-{name}"
            if name in names and parked.exists():
                parked.rename(workspace)
            elif name not in names and workspace.exists():
                workspace.rename(parked)

    def configure(self, names: str | tuple[str, ...], *, catch: bool = True, zone: str | None = "UTC",
                  slot: str = "02:00", enabled: bool = True, **policy: object) -> None:
        self.available(names)
        self.raw = dict(enabled=enabled, schedule=dict(time=slot, timezone=zone, catch_up_on_startup=catch))
        self.raw.update(policy)
        self.db.upsert_org_setting("dreaming", json.dumps(self.raw))

    async def cold_load(self, *, second: bool = False, proof: LockProof | None = None) -> None:
        await self.stack.aclose()
        runtime = RuntimeDir.load(self.root / "runtime")
        if second:
            async with fixture(self.root / "second", workers=WORKERS, slug="beta") as (beta, _):
                source = beta.root
            source.rename(runtime.orgs_dir / "beta")
        self.stack.enter_context(guardian_test_scope())
        self.stack.enter_context(patch.dict(os.environ, HAPPYRANCH_DAEMON_HOME=str(self.root / "home")))
        self.state = DaemonState.from_runtime(runtime, Settings(), startup_lock_proof=proof)
        self.stack.callback(self.state.metrics_store.close)
        self.stack.push_async_callback(self.state.close_all)

    async def reopen(self, *, second: bool = False, proof: LockProof | None = None) -> int:
        path = self.db.db_path
        await self.cold_load(second=second, proof=proof)
        self.org = self.state.orgs["alpha"]
        self.db = self.org.db
        self.assertEqual(self.db.db_path, path)
        self.client = await self.stack.enter_async_context(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_app(self.state)),
            base_url="http://synthetic.test", headers=HEADERS))
        return recover_running_dreams(self.org)

    def task(self, agent: str, when: datetime | None, status: TaskStatus = TaskStatus.COMPLETED,
             **fields: object) -> str:
        self.n += 1
        tid = f"TASK-{self.n}"
        self.db.insert_task(TaskRecord(id=tid, assigned_agent=agent, brief="privatecanary brief",
                                       note="privatecanary result", status=status, completed_at=when, **fields))
        return tid

    def event(self, agent: str, when: datetime, action: str = "memory_updated") -> None:
        key = self.db.insert_audit_log(f"AGENT-{agent}", agent, action, {"slug": "privatecanary"})
        with self.db._conn as conn:
            conn.execute("UPDATE audit_log SET timestamp=? WHERE id=?", (when.isoformat(), key))

    def work(self, agent: str, tasks: int = 0, writes: int = 0, end: datetime = E) -> None:
        for i in range(tasks):
            self.task(agent, end - (i + 1) * MIN)
        for i in range(writes):
            self.event(agent, end - (i + 1) * MIN)

    def prior(self, agent: str, day: datetime, status: str = "completed",
              end: datetime | None = None, error: str | None = None) -> str:
        did = self.db.next_dream_id()
        self.db.insert_dream(DreamRecord(id=did, agent_name=agent, local_date=day.date().isoformat(),
            scheduled_for=day, window_end=day, ended_at=end, status=DreamStatus(status), error=error))
        return did

    def snapshot(self) -> tuple:
        with closing(sqlite3.connect(self.db.db_path)) as conn:
            conn.row_factory = sqlite3.Row
            return ({r["id"]: dict(r) for r in conn.execute("SELECT * FROM dreams ORDER BY rowid")},
                    [dict(r) for r in conn.execute("SELECT * FROM audit_log WHERE action IN "
                                                "('dream_scheduled','dream_skipped') ORDER BY id")])

    async def jobs(self, expected: list[str], *, ordered: bool = True) -> None:
        queue = self.org.dream_queue
        self.assertEqual(queue.size, len(expected))
        delivered = []
        for _ in expected:
            job = await asyncio.wait_for(queue.get(), 1)
            self.assertEqual(job.org_slug, self.org.slug)
            delivered.append(job.dream_id)
        if ordered:
            self.assertEqual(delivered, expected)
        else:
            self.assertCountEqual(delivered, expected)

    def decisions(self, before: tuple, expected: list[Decision], *, now: datetime = E,
                  start: datetime | None = None, policy: tuple = DEFAULTS,
                  slot: datetime | None = None) -> dict:
        previous, events = before
        dreams, audit = self.snapshot()
        self.assertEqual({i: dreams[i] for i in previous}, previous)
        self.assertEqual(audit[:len(events)], events)
        new = [row for did, row in dreams.items() if did not in previous]
        self.assertEqual([r["agent_name"] for r in new], [d[0] for d in expected])
        self.assertEqual(len(audit), len(events) + len(expected))
        slot = slot or now.replace(hour=2, minute=0, second=0, microsecond=0)
        date = slot.date().isoformat()
        start = start or now - 7 * DAY
        t, m = policy
        for index, (row, event, (name, reason, tasks, writes)) in enumerate(
                zip(new, audit[len(events):], expected, strict=True), 1):
            did = row["id"]
            self.assertRegex(did, r"^DREAM-[0-9]{3,}$")
            self.assertEqual(sum((r["agent_name"], r["local_date"]) == (name, date)
                                 for r in dreams.values()), 1)
            scheduled = reason == Q
            self.assertEqual((row["status"], row["scheduled_for"], row["local_date"],
                              row["window_start"], row["window_end"], row["started_at"], row["ended_at"], row["error"]),
                             ("pending" if scheduled else "skipped", slot.isoformat(), date,
                              start.isoformat(), now.isoformat(), None, None, None))
            self.assertEqual((event["task_id"], event["agent"], event["action"]),
                             (did, name, "dream_scheduled" if scheduled else "dream_skipped"))
            self.assertEqual(datetime.fromisoformat(event["timestamp"]).utcoffset(), timedelta(0))
            payload = dict(local_date=date, reason=reason, window_start=start.isoformat(), window_end=now.isoformat(),
                           counts=dict(completed_tasks=tasks, memory_writes=writes),
                           thresholds=dict(completed_tasks=t, memory_writes=m),
                           rank=index if scheduled else None)
            self.assertEqual(json.dumps(json.loads(event["payload"]), sort_keys=True),
                             json.dumps(payload, sort_keys=True))
            self.assertNotIn("privatecanary", str((row, event)))
        return {r["agent_name"]: r["id"] for r in new}

    async def verify(self, before: tuple, expected: list[Decision], *, old: tuple = (),
                     ordered: bool = True, **checks: object) -> dict:
        ids = self.decisions(before, expected, **checks)
        await self.jobs([*old, *(ids[name] for name, reason, _, _ in expected if reason == Q)], ordered=ordered)
        return ids

    async def tick(self, expected: list[Decision], *, now: datetime = E,
                   startup: bool = False, **checks: object) -> dict:
        before = self.snapshot()
        tables = ("tasks", "threads", "dream_kb_candidates")
        unchanged = [rows(self.org, table) for table in tables]
        count = await schedule_due_dreams(org=self.org, now=now, startup=startup)
        self.assertEqual(count, sum(d[1] == Q for d in expected))
        self.assertEqual(unchanged, [rows(self.org, table) for table in tables])
        return await self.verify(before, expected, now=now, **checks)

    async def test_01_idle(self) -> None:
        await self.fresh()
        await self.tick([], now=E-US)
        await self.tick([("a", IDLE, 0, 0)])
        for suffix, key in (("/status", "recent"), ("", "dreams")):
            result = (await self.client.get(PREFIX + "/dreams" + suffix)).json()[key]
            self.assertEqual([(r["status"], r["error"]) for r in result], [("skipped", None)])
        await self.tick([], now=E+MIN)

    async def test_02_assignments(self) -> None:
        await self.fresh("ab")
        self.work("a", 2)
        self.work("b", 2)
        parent = self.task("b", E-MIN, TaskStatus.IN_PROGRESS)
        self.task("a", E-MIN, parent_task_id=parent, task_type="subtask")
        self.task("other", E-MIN, parent_task_id=parent, task_type="subtask")
        self.task("b", E-MIN, TaskStatus.FAILED)
        self.task("b", None)
        await self.tick([("a", Q, 3, 0), ("b", IDLE, 2, 0)])

    async def test_03_edits(self) -> None:
        await self.fresh("abc")
        for agent, edits in (("a", 1), ("b", 0), ("c", 2)):
            group = "learnings" if agent == "c" else "memory"
            url = f"{PREFIX}/agents/{agent}/{group}/entries/"
            body = dict(slug="privatecanary", title="Private", topic="routing", body="One", source_task="TASK-900")
            response = await self.client.post(url, json=body)
            self.assertEqual(response.status_code, 201, response.text)
            for i in range(edits):
                response = await self.client.put(url + response.json()["id"], json=dict(body, body=f"Two {i}"))
                self.assertEqual(response.status_code, 200, response.text)
        with self.db._conn as conn:
            for row in conn.execute("SELECT * FROM audit_log WHERE action IN ('memory_added','memory_updated')"):
                added = row["action"] == "memory_added"
                self.assertEqual(row["task_id"], "TASK-900" if added else "AGENT-" + row["agent"])
                stamp = E - (8*DAY if added and row["agent"] == "c" else (2 if added else 1)*MIN)
                conn.execute("UPDATE audit_log SET timestamp=? WHERE id=?", (stamp.isoformat(), row["id"]))
        for action in ("memory_lifecycle_changed", "memory_search", "memory_digest_impression", "learning_added"):
            self.event("b", E-MIN, action)
        self.work("other", writes=2)
        await self.tick([("a", Q, 0, 2), ("c", Q, 0, 2), ("b", IDLE, 0, 1)])

    async def publish(self, end: datetime = L, owner: str = "a") -> Path:
        store = MemoryStore(self.org.root / "workspaces" / owner / "memory")
        evidence = self.task(owner, end-20*MIN)
        did = self.prior(owner, end-10*MIN, "running")
        proposals = []
        for n in (1, 2):
            item = MemoryItem(f"MEM-{n:03}", f"privatecanary-{n}", "privatecanary", "routing", "Before",
                              updated_at=(end-DAY).isoformat())
            path = store.path_for(item.id, item.slug)
            path.write_text(store._serialize(item))
            proposals.append(dict(kind="correct", target_id=item.id, evidence=[evidence],
                                  revision=hashlib.sha256(path.read_bytes()).hexdigest(), body="privatecanary after"))
        store.regenerate_index()
        response = await self.client.post(f"{PREFIX}/dreams/{did}/complete",
                                          json=dict(summary="Quiet", memory_proposals=proposals))
        self.assertEqual(response.status_code, 200, response.text)
        self.db.update_dream(did, ended_at=end)
        path = store.root.parent / ".memory-proposals" / (did + ".json")
        self.assertEqual([p["status"] for p in json.loads(path.read_bytes())], ["pending"]*2)
        self.task(owner, None, TaskStatus.IN_PROGRESS, current_session_id=owner + "-session")
        self.org.sessions.set_active(f"TASK-{self.n}", owner, owner + "-session", org_slug="alpha")
        return path

    async def test_04_pending_is_idle(self) -> None:
        await self.fresh()
        path = await self.publish()
        original = path.read_bytes()
        await self.tick([("a", IDLE, 0, 0)], start=L)
        self.assertEqual(path.read_bytes(), original)

    async def test_05_backlog(self) -> None:
        await self.fresh("ba", daily_cap=1)
        path = await self.publish()
        original = path.read_bytes()
        latest = E-DAY+10*MIN
        self.prior("a", E-DAY, end=latest)
        self.prior("b", E-DAY, end=latest)
        self.work("a", 3)
        self.work("b", 4)
        await self.tick([("b", Q, 4, 0), ("a", Q, 3, 0)], start=latest)
        self.configure("a")
        result = await self.tick([("a", Q, 3, 0)], now=E+DAY, start=latest)
        self.db.update_dream(result["a"], status=DreamStatus.RUNNING)
        response = await self.client.post(f"{PREFIX}/dreams/{result['a']}/complete", json={"summary": "Quiet"})
        self.assertEqual(response.status_code, 200)
        self.db.update_dream(result["a"], ended_at=latest+2*DAY)
        await self.tick([("a", IDLE, 0, 0)], now=E+2*DAY, start=latest+2*DAY)
        self.assertEqual(path.read_bytes(), original)

    async def test_05_historical_deferral(self) -> None:
        await self.fresh((*WORKERS, "keeper"))
        path = await self.publish()
        original = path.read_bytes()
        old = {}
        for index, name in enumerate(("b", "c", "d", "e", "f", "a", "keeper"), 1):
            tasks = 4 if index <= 5 else 3 if name == "a" else 0
            self.work(name, tasks)
            start = L if name == "a" else E-7*DAY
            did = old[name] = self.db.next_dream_id()
            self.db.insert_dream(DreamRecord(
                id=did, agent_name=name, local_date="2026-12-16", scheduled_for=E,
                window_start=start, window_end=E, status=DreamStatus.PENDING if index <= 5 else DreamStatus.SKIPPED))
            event = self.db.insert_audit_log(did, name, "dream_scheduled" if index <= 5 else "dream_skipped",
                dict(local_date="2026-12-16", window_start=start.isoformat(), window_end=E.isoformat(),
                     counts=dict(completed_tasks=tasks, memory_writes=0),
                     thresholds=dict(completed_tasks=3, memory_writes=2),
                     daily_cap=5, used_before_batch=0, remaining_before_batch=5,
                     reason=Q if index <= 5 else "daily_cap" if name == "a" else IDLE,
                     rank=index if index <= 6 else None))
            with self.db._lock, self.db._conn as conn:
                conn.execute("UPDATE audit_log SET timestamp=? WHERE id=?", (E.isoformat(), event)).close()

        def history() -> list:
            with closing(sqlite3.connect(self.db.db_path)) as conn:
                return [row for row in conn.execute("SELECT * FROM audit_log ORDER BY id")
                        if row[1] in prior]

        prior, events = self.snapshot()
        self.assertEqual([event["task_id"] for event in events], list(old.values()))
        baseline = history()
        self.assertEqual(len(baseline), 8)

        def preserved() -> None:
            current = self.snapshot()[0]
            self.assertEqual({did: current[did] for did in prior}, prior)
            self.assertEqual(history(), baseline)
            self.assertEqual(path.read_bytes(), original)

        async def read(url: str) -> dict:
            response = await self.client.get(PREFIX + url)
            self.assertEqual(response.status_code, 200)
            return response.json()

        async def readable() -> None:
            lists = [{r["dream_id"]: r for r in (await read(url))[key]}
                     for url, key in (("/dreams", "dreams"), ("/dreams/status", "recent"))]
            for event in events:
                did = event["task_id"]
                for row in (lists[0][did], lists[1][did], await read("/dreams/" + did)):
                    self.assertEqual(row["dream_id"], did)
                    for key in ("agent_name", "local_date", "scheduled_for", "window_start", "window_end", "status"):
                        self.assertEqual(row[key], prior[did][key])
                entry, = (await read("/audit?task_id=" + did))["entries"]
                for key in ("task_id", "agent", "action"):
                    self.assertEqual(entry[key], event[key])
                self.assertEqual(entry["payload"], json.loads(event["payload"]))

        self.task("a", E+MIN)
        self.work("keeper", 4, end=E+5*MIN)
        await self.put({"dreaming": {"min_completed_tasks": 4}}, (4, 2), stored=False)
        for minute in (5, 6, 7, 8):
            if minute == 7:
                await self.reopen()
                await self.settings((4, 2), stored=False)
            pending = tuple(old[n] for n in "bcdef") if minute in (5, 7) else ()
            await self.tick([], now=E+minute*MIN, startup=minute == 7, old=pending, ordered=False)
            self.assertEqual(self.snapshot(), (prior, events))
            preserved()
        await readable()
        self.available("a")
        did = (await self.tick([("a", Q, 4, 0)], now=E+DAY, start=L, policy=(4, 2)))["a"]
        decision = self.snapshot()[1][-1]
        preserved()
        self.db.update_dream(did, status=DreamStatus.RUNNING)
        self.assertEqual(self.db.get_dream(did).status, DreamStatus.RUNNING)
        preserved()
        response = await self.client.post(f"{PREFIX}/dreams/{did}/complete", json={"summary": "Quiet"})
        self.assertEqual(response.status_code, 200)
        record = self.db.get_dream(did)
        self.assertEqual((record.status, record.summary), (DreamStatus.COMPLETED, "Quiet"))
        self.assertIsNotNone(record.ended_at)
        self.assertEqual(self.snapshot()[1][-1], decision)
        scheduled, completed = self.db.get_audit_logs(did)
        self.assertEqual(scheduled["action"], "dream_scheduled")
        self.assertEqual((completed["agent"], completed["action"], completed["payload"]),
                         ("a", "dream_completed", dict(new_learnings_count=0, kb_candidate_count=0,
                                                       founder_thread_id=None)))
        preserved()
        end = E+DAY+10*MIN
        self.db.update_dream(did, ended_at=end)
        self.assertEqual(self.db.get_dream(did).ended_at, end)
        preserved()
        await self.tick([("a", IDLE, 0, 0)], now=E+2*DAY, start=end, policy=(4, 2))
        self.assertEqual(self.db.get_audit_logs(did), [scheduled, completed])
        await readable()
        preserved()

    async def test_06_zero(self) -> None:
        for t, m, expected in (
            (0, 2, [("b", Q, 0, 2), ("a", IDLE, 3, 0)]),
            (3, 0, [("a", Q, 3, 0), ("b", IDLE, 0, 2)]),
            (3, 2, [("a", Q, 3, 0), ("b", Q, 0, 2)]),
            (0, 0, [("a", OFF, 3, 0), ("b", OFF, 0, 2)]),
        ):
            with self.subTest(t=t, m=m):
                await self.fresh("ab", min_completed_tasks=t, min_memory_writes=m)
                self.work("a", 3)
                self.work("b", writes=2)
                await self.tick(expected, policy=(t, m))

    async def test_07_carry(self) -> None:
        for offset in (0, 8):
            await self.fresh()
            self.prior("a", E-15*DAY, end=E-15*DAY)
            self.prior("a", E-4*DAY, end=L)
            for value in (L-US, L.astimezone(timezone(timedelta(hours=offset))), E-3*DAY, E):
                self.task("a", value)
            for value in (L-US, E-US, E):
                self.event("a", value)
            for day in (2, 1):
                await self.tick([("a", IDLE, 2, 0)], now=E-day*DAY, start=L)
            await self.tick([("a", IDLE, 2, 1)], start=L)
            await self.tick([("a", Q, 3, 2)], now=E+DAY, start=L)

    async def test_07_offset_edges(self) -> None:
        for stamp, eligible in (("2026-12-11T21:10:00-05:00", True), ("2026-12-12T10:09:59.999999+08:00", False)):
            with self.subTest(stamp=stamp):
                await self.fresh("ab")
                for name in "ab":
                    self.prior(name, E-4*DAY, end=L)
                self.work("a", 2)
                self.work("b", writes=1)
                self.task("a", datetime.fromisoformat(stamp))
                self.event("b", datetime.fromisoformat(stamp))
                await self.tick([("a", Q, 3, 0), ("b", Q, 0, 2)] if eligible else
                                [("a", IDLE, 2, 0), ("b", IDLE, 0, 1)], start=L)

    async def test_08_first_window(self) -> None:
        await self.fresh("ab")
        s = E-7*DAY
        for value in (s-US, s, E-60*MIN, E):
            self.task("a", value)
        for value in (s, s+60*MIN, E-60*MIN):
            self.task("b", value)
        await self.tick([("b", Q, 3, 0), ("a", IDLE, 2, 0)])
        self.task("a", E+60*MIN)
        self.configure("a")
        await self.tick([("a", Q, 3, 0)], now=E+DAY)
        self.configure("c")
        self.prior("c", E-45*DAY, end=E-45*DAY)
        self.work("c", 3, end=E-44*DAY)
        await self.tick([("c", Q, 3, 0)], now=E+DAY, start=E-45*DAY)

    async def test_09_history(self) -> None:
        start = E-6*DAY+10*MIN
        for status in ("failed", "timeout", "running", "pending", "skipped"):
            with self.subTest(status=status):
                await self.fresh()
                self.prior("a", E-6*DAY, end=start)
                self.work("a", 3, end=E-5*DAY)
                prior = self.prior("a", E-DAY, status, E-DAY if status in ("failed", "timeout") else None)
                new = await self.tick([("a", Q, 3, 0)], start=start, old=(prior,) if status == "pending" else ())
                self.db.update_dream(new["a"], status=DreamStatus.RUNNING)
                self.db.update_dream(new["a"], status=DreamStatus.COMPLETED, ended_at=E+10*MIN)
                await self.tick([("a", IDLE, 0, 0)], now=E+DAY, start=E+10*MIN)

    async def test_09_latest_instant(self) -> None:
        await self.fresh()
        self.prior("a", E-5*DAY, end=L)
        self.prior("a", E-4*DAY, end=datetime.fromisoformat("2026-12-11T23:30:00-05:00"))
        self.work("a", 3, end=L+30*MIN)
        await self.tick([("a", IDLE, 0, 0)], start=E-4*DAY+150*MIN)

    async def test_09_future(self) -> None:
        for catch in (False, True):
            for delay in (0, 1):
                with self.subTest(delay=delay, catch=catch):
                    await self.fresh(catch=catch)
                    self.prior("a", E-4*DAY, end=L)
                    end = E+timedelta(seconds=delay)
                    self.prior("a", E-DAY, end=end)
                    for n in (2, 3, 4):
                        self.task("a", E+n*timedelta(seconds=1))
                    await self.tick([], startup=True)
                    await self.tick([("a", Q if catch else START, 3, 0)], now=E+MIN, start=end)

    async def test_10_order(self) -> None:
        activity = dict(a=(4, 0), b=(1, 2), c=(3, 0), d=(2, 1), e=(0, 2), f=(3, 2),
                        keeper=(3, 1), other=(0, 0))
        expected = [("f", Q, 3, 2), ("a", Q, 4, 0), ("keeper", Q, 3, 1), ("b", Q, 1, 2),
                    ("c", Q, 3, 0), ("e", Q, 0, 2), ("d", IDLE, 2, 1), ("other", IDLE, 0, 0)]
        for order in (tuple(activity), tuple(reversed(activity))):
            await self.fresh(order, daily_cap=1)
            for name in order:
                self.prior(name, E-4*DAY, end=L)
                self.work(name, *activity[name])
            before = self.snapshot()
            publish = self.org.dream_queue.put_nowait
            observed = False

            def observe(job: DreamJob) -> None:
                nonlocal observed
                if not observed:
                    self.decisions(before, expected, start=L)
                    observed = True
                publish(job)

            with patch.object(self.org.dream_queue, "put_nowait", observe):
                await self.tick(expected, start=L)
            self.assertTrue(observed)
            self.available("c")
            await self.tick([("c", Q, 3, 0)], now=E+DAY, start=L)
        await self.fresh("ab", daily_cap=1, min_memory_writes=0)
        self.work("a", 3, 20)
        self.work("b", 4)
        await self.tick([("b", Q, 4, 0), ("a", Q, 3, 20)], policy=(3, 0))

    async def test_11_restart(self) -> None:
        await self.fresh(daily_cap=1)
        self.work("a", 3)
        first = await self.tick([("a", Q, 3, 0)])
        self.configure("ab", daily_cap=1)
        self.work("b", 4)
        second = await self.tick([("b", Q, 4, 0)], now=E+MIN)
        await self.tick([], now=E+2*MIN)
        await self.reopen()
        self.configure("abc", daily_cap=1)
        self.work("c", 5)
        await self.tick([("c", Q, 5, 0)], startup=True, now=E+3*MIN, old=(first["a"], second["b"]))
        self.assertEqual(len(self.snapshot()[1]), 3)

    async def test_11_late_arrival(self) -> None:
        for flags in ((True, False), (False, True)):
            await self.fresh("abcde")
            for name in "abcde":
                self.work(name, 3)
            first = await self.tick([(n, Q, 3, 0) for n in "abcde"])
            self.db.update_dream(first["a"], status=DreamStatus.RUNNING)
            self.db.update_dream(first["a"], status=DreamStatus.FAILED, error="synthetic")
            self.assertEqual(self.db.get_dream(first["a"]).status, DreamStatus.FAILED)
            self.work("f", 4)
            self.available(WORKERS)
            before = self.snapshot()
            self.assertEqual(len(before[1]), 5)
            counts = await asyncio.wait_for(asyncio.gather(*(
                schedule_due_dreams(org=self.org, now=E+MIN, startup=flag) for flag in flags)), 5)
            self.assertEqual(sorted(counts), [0, 1])
            late = await self.verify(before, [("f", Q, 4, 0)], now=E+MIN)
            await self.tick([], now=E+2*MIN)
            stable = self.snapshot()
            await self.reopen()
            self.assertEqual(self.snapshot(), stable)
            pending = tuple(first[n] for n in "bcde") + (late["f"],)
            await self.tick([], startup=True, now=E+3*MIN, old=pending, ordered=False)
            await self.tick([], now=E+4*MIN)

    async def test_12_history(self) -> None:
        for status in ("pending", "running", "completed", "failed", "timeout", "legacy_failed", "skipped",
                       "restart", "agent_terminated", "agent_unavailable", "legacy_start", "idle", "retire"):
            with self.subTest(status=status):
                await self.fresh(daily_cap=1)
                if status in ("retire", "idle"):
                    n = 3 if status == "retire" else 0
                    self.work("a", n)
                    did = (await self.tick([("a", Q if n else IDLE, n, 0)]))["a"]
                    if n:
                        response = await retire(self.client, "a")
                        self.assertEqual(response.status_code, 200, response.text)
                        terminal = self.db.get_dream(did)
                        self.assertEqual((terminal.status, terminal.error), (DreamStatus.SKIPPED, "agent_terminated"))
                        self.assertEqual(self.db.get_audit_logs(did)[-1]["payload"], {"reason": "agent_terminated"})
                        self.assertEqual([r["action"] for r in self.snapshot()[1]], ["dream_scheduled", "dream_skipped"])
                else:
                    error = status if status.startswith("agent_") else None
                    state = {"restart": "running", "legacy_failed": "failed", "legacy_start": "skipped"}.get(status, status)
                    did = self.prior("a", E, "skipped" if error else state, error=error)
                    if status not in ("legacy_failed", "legacy_start", "agent_terminated"):
                        self.db.insert_audit_log(did, "a", "dream_scheduled", {"local_date": E.date().isoformat()})
                    if status == "skipped":
                        # Duplicate historical audits must not affect another owner.
                        self.db.insert_audit_log(did, "a", "dream_scheduled", {"local_date": E.date().isoformat()})
                    if status == "restart":
                        self.assertEqual(await self.reopen(), 1)
                        terminal = self.db.get_dream(did)
                        self.assertEqual((terminal.status, terminal.error), (DreamStatus.FAILED, "daemon_restart"))
                self.configure("b", daily_cap=1)
                self.work("b", 3)
                await self.tick([("b", Q, 3, 0)], old=(did,) if status == "pending" else ())

    async def test_restart_published_files_before_commit(self) -> None:
        import sys
        for boundary in ("index","one","possible","committed"):
            with self.subTest(boundary=boundary):
                await self.stack.aclose()
                self.root = self.tmp / boundary
                child = await asyncio.create_subprocess_exec(sys.executable, "-B", "-c",
                    "import asyncio,sys; from pathlib import Path; from scripts.test_dream_scheduling import "
                    "crash_publication; asyncio.run(crash_publication(Path(sys.argv[1]),sys.argv[2]))",
                    str(self.root),boundary)
                self.assertEqual(await asyncio.wait_for(child.wait(), 30), 72 if boundary=="committed" else 71)
                root = self.root / "runtime/orgs/alpha"
                path = root / "happyranch.db"
                count = 2 if boundary=="committed" else 0
                with closing(sqlite3.connect(path)) as conn:
                    self.assertEqual(conn.execute("SELECT status FROM dreams").fetchone()[0],
                                     "completed" if count else "running")
                    for query in ("dream_kb_candidates","audit_log WHERE action='kb_published'"):
                        self.assertEqual(conn.execute("SELECT count(*) FROM "+query).fetchone()[0],count)
                original = files(root/"kb")
                if boundary != "one":
                    self.assertEqual(original["_index.md"],
                                     "# Knowledge Base Index\n\n## ops\n\n- `oak` — oak\n- `pine` — pine\n".encode())
                runtime = RuntimeDir.load(self.root/"runtime")
                self.stack.enter_context(guardian_test_scope())
                self.stack.enter_context(patch.dict(os.environ,HAPPYRANCH_DAEMON_HOME=str(self.root/"home")))
                state = DaemonState.from_runtime(runtime,Settings())
                self.stack.callback(state.metrics_store.close)
                self.stack.push_async_callback(state.close_all)
                self.org = state.orgs["alpha"]
                self.db = self.org.db
                self.client = await self.stack.enter_async_context(httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=create_app(state)),base_url="http://synthetic.test",headers=HEADERS))
                settle = boundary in ("index","one")
                self.assertEqual(recover_running_dreams(self.org),int(settle))
                self.assertEqual(recover_running_dreams(self.org),0)
                self.configure("a")
                self.assertEqual(await schedule_due_dreams(org=self.org,now=E,startup=True),0)
                self.assertEqual(self.org.dream_queue.size,0)
                row = self.db.get_dream("DREAM-101")
                self.assertEqual(row.status.value, "failed" if settle else ("completed" if count else "running"))
                self.assertTrue(original == files(root/"kb"))
                self.assertEqual(len(self.db.get_audit_logs_by_action("dream_completed")), int(bool(count)))
                self.assertEqual(len(self.db.get_audit_logs_by_action("kb_published")), count)
                candidates = self.db.list_dream_kb_candidates(dream_id="DREAM-101")
                self.assertEqual(len(candidates), count)
                for c in candidates:
                    self.assertEqual((c.status, c.promoted_kb_slug), ("promoted", c.slug))
                    event, = self.db.get_audit_logs("kb:" + c.slug)
                    self.assertEqual(event["payload"]["candidate_id"], c.id)
                    self.assertEqual(event["payload"]["revision_sha256"], hashlib.sha256(original[c.slug + ".md"]).hexdigest())
                for name in (["oak"] if boundary=="one" else ["oak","pine"]):
                    entry = (await self.client.get(PREFIX+"/kb/"+name)).json()
                    self.assertEqual((entry["source_task"],entry["body"]),("DREAM-101",name+"\n"))
                    self.assertTrue((await self.client.get(PREFIX+"/kb/search?q="+name)).json()["hits"])
                if settle:
                    self.assertEqual(row.error,"daemon_restart")
                    self.assertIsNotNone(row.ended_at)
                    data = dict(summary="Quiet",kb_candidates=[dict(slug="oak",title="oak",
                        topic="ops",rationale="why",body_markdown="oak\n")])
                    before = publication_state(self.org)
                    response = await self.client.post(PREFIX+"/dreams/DREAM-101/complete",json=data)
                    self.assertEqual((response.status_code, response.json()["detail"]["code"]), (400, "dream_not_running"))
                    self.assertTrue(before == publication_state(self.org))
                    self.assertTrue(original == files(root/"kb"))
                    did = self.prior("a",E+DAY,"running")
                    self.assertEqual((await self.client.post(PREFIX+"/dreams/"+did+"/complete",json=data)).status_code,200)
                    self.assertTrue((root/"kb/oak-2.md").exists())

    async def test_restart_prelaunch(self) -> None:
        await self.fresh()
        did = self.prior("a", E, "pending")
        owner_for(self.db).reserve("dream", did)
        self.db.update_dream(did, status=DreamStatus.RUNNING, started_at=E)
        initial = self.db.get_audit_logs(did)[0]["payload"]
        self.assertEqual(await self.reopen(proof=LockProof(False, True, "previous_pid_alive", 123)), 0)
        self.assertEqual(self.db.get_dream(did).status, DreamStatus.RUNNING)
        self.assertEqual(await self.reopen(proof=LockProof(True, False, "earlier_lock_holders_gone", None)), 1)
        dream = self.db.get_dream(did)
        self.assertEqual((dream.status, dream.error), (DreamStatus.FAILED, "daemon_restart"))
        self.assertIsNotNone(dream.ended_at)
        self.assertEqual(recover_running_dreams(self.org), 0)
        self.assertEqual([(r["action"], r["payload"]) for r in self.db.get_audit_logs(did)], [
            ("producer_move_lifecycle", initial),
            ("producer_move_lifecycle", dict(initial, producer_settled=True)),
        ])
        with self.db._lock:
            self.assertFalse(owner_for(self.db).preserve_uncommitted("dream", did, "a"))

    async def test_restart_preserves_uncertain_dreams(self) -> None:
        await self.fresh()
        before = {}
        for agent, case in zip(WORKERS, ("failed_cleanup", "possible", "deferred", "open_repo", "quiescent")):
            did = self.prior(agent, E, "pending")
            owner = owner_for(self.db).reserve("dream", did)
            self.db.update_dream(did, status=DreamStatus.RUNNING)
            if case == "failed_cleanup":
                owner.finish(failed=True)
            elif case == "deferred":
                owner.finish(deferred=True)
            elif case == "open_repo":
                binding, db = owner.repository_preparation_binding()
                with db._lock:
                    db.append_repository_preparation_uncommitted(repository_preparation_event(
                        binding, dict(path="/synthetic", device=1, inode=2), "a"*32, 0, "opened"))
                    db.commit()
            else:
                owner.commit()
                if case == "quiescent":
                    owner.defer_selflaunch()
                    owner.direct_terminal()  # possible launch settled cleanly, producer still open
            before[case] = (self.db.get_dream(did), self.db.get_audit_logs(did))
        changed = await self.reopen(proof=LockProof(True, False, "earlier_lock_holders_gone", None))
        for case, (dream, history) in before.items():
            with self.subTest(case=case):
                self.assertEqual(self.db.get_dream(dream.id), dream)
                self.assertEqual(self.db.get_audit_logs(dream.id), history)
        self.assertEqual(changed, 0)

    async def test_restart_rolls_back_settlement_on_dream_failure(self) -> None:
        await self.fresh()
        did = self.prior("a", E, "pending")
        owner_for(self.db).reserve("dream", did)
        self.db.update_dream(did, status=DreamStatus.RUNNING)
        before = self.db.get_audit_logs(did)
        self.db.execute("""CREATE TRIGGER refuse_restart BEFORE UPDATE ON dreams
                           BEGIN SELECT RAISE(ABORT, 'refused restart'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "refused restart"):
            await self.reopen(proof=LockProof(True, False, "earlier_lock_holders_gone", None))
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.db.get_dream(did).status, DreamStatus.RUNNING)
        self.assertEqual(self.db.get_audit_logs(did), before)

    async def test_13_startup(self) -> None:
        for catch in (True, False):
            for delay in (0, 10):
                with self.subTest(catch=catch, delay=delay):
                    await self.fresh("ab", catch=catch)
                    self.work("a", 3)
                    await self.tick([("a", Q if catch else START, 3, 0), ("b", IDLE if catch else START, 0, 0)],
                                    startup=True, now=E+delay*MIN)
                    await self.tick([], now=E+15*MIN)
                    await self.reopen()
                    await self.tick([], startup=True, now=E+20*MIN, old=("DREAM-001",) if catch else ())
        await self.fresh("ab", catch=False)
        self.work("a", 3)
        await self.tick([], startup=True, now=E-MIN)
        await self.tick([("a", Q, 3, 0), ("b", IDLE, 0, 0)])
        await self.fresh(catch=False)
        owner = owner_for(self.db)
        owner.startup_deferred.add(("dream", "a"))
        self.work("a", 3)
        await self.tick([("a", START, 3, 0)])
        self.assertNotIn(("dream", "a"), owner.startup_deferred)

    async def test_14_selection(self) -> None:
        await self.fresh("abc", enabled=False)
        for name in "abc":
            self.work(name, 3)
        await self.tick([])
        self.configure("abc", agents=dict(mode="whitelist", include=["a"], exclude=["b"]))
        (self.org.root / "workspaces/c").rename(self.root / "absent")
        await self.tick([("a", Q, 3, 0), ("b", Q, 3, 0)])

    async def test_14_legacy_yaml(self) -> None:
        await self.fresh("ab")
        paths = OrgPaths(root=self.org.root)
        for legacy in (dict(mode="whitelist", include=["a", "unknown"], exclude=["b"]),
                       dict(mode="junk", include=1), None, "junk"):
            with self.subTest(legacy=legacy):
                original = yaml.safe_dump(dict(dreaming=dict(self.raw, agents=legacy, daily_cap=legacy)))
                paths.org_config_path.write_text(original)
                cfg = load_org_config(paths).dreaming
                self.assertEqual(cfg, DreamingConfig(enabled=True, timezone="UTC"))
                self.assertEqual(select_dream_agents(["b", "a", "b"], cfg), ["b", "a"])
                self.assertEqual(paths.org_config_path.read_text(), original)

    async def test_14_available_agents(self) -> None:
        await self.fresh("abc", agents=dict(mode="whitelist", include=["a"], exclude=["b"]))
        cfg = resolve_org_setting_dreaming(self.db, code_default=DreamingConfig())
        self.assertEqual(select_dream_agents(["c", "b", "a"], cfg), ["c", "b", "a"])
        self.assertEqual(select_dream_agents(["a"], DreamingConfig(enabled=False)), [])

    async def test_14_existing(self) -> None:
        await self.fresh("abcdef")
        for name, status in zip(WORKERS, DreamStatus, strict=True):
            self.prior(name, E, status)
            self.work(name, 3)
        await self.tick([], old=("DREAM-001",))
        await self.fresh()
        await self.tick([("a", IDLE, 0, 0)])
        self.work("a", 3, end=E+4*MIN)
        self.configure("a", min_completed_tasks=1)
        await self.tick([], now=E+5*MIN)
        await self.reopen()
        await self.tick([], now=E+10*MIN, startup=True)
        await self.tick([("a", Q, 3, 0)], now=E+DAY, policy=(1, 2))

    async def test_15_private(self) -> None:
        for active in ("a", "c"):
            await self.fresh("abcd", daily_cap=1)
            path = await self.publish()
            await self.publish(owner="b")
            for name in "cd":
                did = self.prior(name, E-4*DAY, end=L)
                if name == "c":
                    directory = self.org.root / "workspaces/c/.memory-proposals"
                    directory.mkdir()
                    (directory / (did + ".json")).write_bytes(b"{privatecanary")
            self.work(active, 3)
            before = files(self.org.root / "workspaces")
            await self.tick([(active, Q, 3, 0)] + [(n, IDLE, 0, 0) for n in "abcd" if n != active],
                            start=L)
            self.assertEqual(before, files(self.org.root / "workspaces"))
            for name in "ab":
                review = await self.client.get(f"{PREFIX}/agents/{name}/memory/proposals",
                                               params={"session_id": name + "-session"})
                self.assertEqual(review.status_code, 200, review.text)
                self.assertEqual(len(review.json()["proposals"]), 2)
            self.assertIn(b"privatecanary", path.read_bytes())
            self.assertNotIn("privatecanary", (await self.client.get(PREFIX + "/dreams")).text)

    async def test_16_owner_order(self) -> None:
        end = datetime.now(UTC).replace(hour=2, minute=0, second=0, microsecond=0)+DAY
        for first in ("apply", "tick"):
            with self.subTest(first=first):
                await self.fresh(min_completed_tasks=0, min_memory_writes=1)
                path = await self.publish(end-2*DAY)
                before = self.snapshot()
                async with asyncio.timeout(8), asyncio.TaskGroup() as group:
                    async with self.org.db_lock:
                        async def launch(which: str) -> asyncio.Task:
                            if which == "apply":
                                return group.create_task(self.client.post(
                                    f"{PREFIX}/agents/a/memory/proposals/DREAM-001.1/apply",
                                    params={"session_id": "a-session"}))
                            return group.create_task(schedule_due_dreams(org=self.org, now=end))
                        one = await launch(first)
                        while not self.org.teams_lock.locked() and not one.done():
                            await asyncio.sleep(0)
                        self.assertTrue(self.org.teams_lock.locked())
                        two = await launch("tick" if first == "apply" else "apply")
                        while not self.org.teams_lock._waiters and not two.done():
                            await asyncio.sleep(0)
                        self.assertEqual(len(self.org.teams_lock._waiters or ()), 1)
                apply, tick = (one, two) if first == "apply" else (two, one)
                self.assertEqual(apply.result().status_code, 200, apply.result().text)
                self.assertEqual(json.loads(path.read_bytes())[0]["status"], "applied")
                self.assertEqual(len([r for r in self.db.get_audit_logs("AGENT-a") if r["action"] == "memory_updated"]), 1)
                writes = int(first == "apply")
                self.assertEqual(tick.result(), writes)
                await self.verify(before, [("a", Q if writes else IDLE, 0, writes)], now=end,
                                  start=end-2*DAY, policy=(0, 1))
                await self.tick([], now=end+MIN)

    async def test_16_import(self) -> None:
        await self.fresh(min_completed_tasks=0, min_memory_writes=1)
        AuditLogger(self.db).log_memory_added(agent="a", id="MEM-999", slug="imported", topic="routing",
                                              tags=[], source_task=None)
        await self.tick([("a", Q, 0, 1)], now=datetime.now(UTC).replace(hour=2, minute=0, second=0, microsecond=0)+DAY,
                        policy=(0, 1))

    def stored(self) -> dict:
        return json.loads(self.db.get_org_setting("dreaming"))

    def setting_events(self) -> list:
        return [r["payload"] for r in self.db.get_audit_logs("config:dreaming")
                if r["action"] == "org_config_write"]

    async def settings(self, expected: tuple, *, enabled: bool = True, slot: str = "02:00",
                       catch: bool = True, stored: bool = True, zone: str | None = "UTC") -> dict:
        response = await self.client.get(PREFIX + "/settings")
        self.assertEqual(response.status_code, 200, response.text)
        view = response.json()["org"]["dreaming"]
        cfg = resolve_org_setting_dreaming(self.db, code_default=DreamingConfig())
        self.assertEqual(tuple(view.get(k) for k in KEYS), expected)
        self.assertEqual(tuple(getattr(cfg, k) for k in KEYS), expected)
        self.assertEqual((cfg.enabled, cfg.schedule_time, cfg.catch_up_on_startup),
                         (enabled, slot, catch))
        self.assertEqual(view, dict(enabled=enabled, schedule=dict(time=slot, timezone=zone),
                                   catch_up_on_startup=catch, **dict(zip(KEYS, expected))))
        if stored:
            raw = self.stored()
            self.assertEqual(tuple(raw[k] for k in KEYS), expected)
            self.assertEqual(raw["schedule"], dict(view["schedule"], catch_up_on_startup=catch))
            self.assertEqual(raw["enabled"], enabled)
            self.assertNotIn("agents", raw)
            self.assertNotIn("daily_cap", raw)
        return view

    async def put(self, body: dict, policy: tuple, *, writes: int = 1, **checks: object) -> None:
        before = self.setting_events()
        old = self.db.get_org_setting("dreaming")
        response = await self.client.put(PREFIX + "/settings/org", json=body)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["org"]["dreaming"], await self.settings(policy, **checks))
        changes = self.setting_events()[len(before):]
        self.assertEqual(len(changes), writes)
        if changes:
            self.assertEqual(changes[0]["after"], self.stored())
            if old:
                self.assertEqual(changes[0]["before"], json.loads(old))

    async def test_17_defaults(self) -> None:
        await self.fresh("abcdef")
        await self.settings(DEFAULTS, stored=False)
        for name in WORKERS:
            self.work(name, 3)
        await self.tick([(name, Q, 3, 0) for name in WORKERS])

    async def test_17_seed(self) -> None:
        for cap in (1, "old", None, {"junk": True}):
            with self.subTest(cap=cap):
                await self.check_seed(cap)

    async def check_seed(self, cap: object) -> None:
        await self.fresh("ab", min_completed_tasks=1, min_memory_writes=0, daily_cap=cap)
        paths = OrgPaths(root=self.org.root)
        # Return only the disposable fixture's seed preconditions to first load.
        (paths.root / ".org_settings_seeded").unlink()
        with self.db._lock, self.db._conn as conn:
            conn.execute("DELETE FROM org_settings WHERE section='dreaming'").close()
        paths.org_config_path.write_text(yaml.safe_dump(dict(dreaming=dict(self.raw, agents="junk"))))
        self.assertIn("dreaming", seed_org_settings_from_config(paths, self.db))
        await self.settings((1, 0))
        self.assertNotIn("dreaming", yaml.safe_load(paths.org_config_path.read_text()))
        self.assertTrue((paths.root / ".org_settings_seeded").exists())
        seeded = self.db.get_org_setting("dreaming")
        legacy = dict(self.raw, daily_cap=["old"], agents=dict(mode="whitelist", include=["unknown"]), **dict.fromkeys(KEYS, 9))
        paths.org_config_path.write_text(yaml.safe_dump(dict(dreaming=legacy)))
        original = paths.org_config_path.read_bytes()
        self.assertEqual(seed_org_settings_from_config(paths, self.db), {})
        self.assertEqual(paths.org_config_path.read_bytes(), original)
        self.assertEqual(self.db.get_org_setting("dreaming"), seeded)
        await self.settings((1, 0))
        self.work("a", 1)
        self.work("b", 1)
        await self.tick([("a", Q, 1, 0), ("b", Q, 1, 0)], policy=(1, 0))

    async def test_17_missing_row(self) -> None:
        await self.fresh(slot="01:12", catch=False, **dict.fromkeys(KEYS, 9))
        config = self.org.root / "org/config.yaml"
        config.write_text(yaml.safe_dump(dict(dreaming=self.raw)))
        original = config.read_bytes()
        self.assertTrue((self.org.root / ".org_settings_seeded").exists())
        with self.db._lock, self.db._conn as conn:
            conn.execute("DELETE FROM org_settings WHERE section='dreaming'").close()
        self.work("a", 3)
        await self.settings(DEFAULTS, enabled=False, stored=False, zone=None)
        await self.tick([])
        await self.put({"dreaming": {"daily_cap": 1}}, DEFAULTS, enabled=False, stored=False, zone=None, writes=0)
        self.assertIsNone(self.db.get_org_setting("dreaming"))
        await self.put({"dreaming": {"min_memory_writes": 0}}, (3, 0), enabled=False, zone=None)
        event = self.setting_events()[-1]
        self.assertEqual(event["tiers"], ["min_memory_writes"])
        defaults = dict(enabled=False, schedule=dict(time="02:00", timezone=None, catch_up_on_startup=True),
                        min_completed_tasks=3, min_memory_writes=2)
        self.assertEqual(event["before"], defaults)
        self.assertEqual(event["after"], dict(defaults, min_memory_writes=0))
        await self.reopen()
        await self.settings((3, 0), enabled=False, zone=None)
        self.assertEqual(config.read_bytes(), original)
        await self.tick([])

    def section(self) -> tuple:
        with closing(sqlite3.connect(self.db.db_path)) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT * FROM org_settings WHERE section='dreaming'").fetchone()
            events = conn.execute("SELECT * FROM audit_log WHERE task_id='config:dreaming' "
                                  "AND action='org_config_write' ORDER BY id")
            return dict(row), [dict(event) for event in events]

    async def test_18_legacy_row(self) -> None:
        for cap in (1, 0, None, "junk", {"obsolete": True}):
            for enabled in (False, True):
                for extra in ({}, {"agents": None if cap is None else 3 if cap == 0 else
                                    dict(mode="whitelist", include=["a", "unknown"])}):
                    with self.subTest(cap=cap, enabled=enabled, extra=extra):
                        await self.fresh("ab", enabled=enabled, daily_cap=cap, **extra)
                        original = self.stored()
                        baseline = self.section()
                        for name in "ab":
                            self.work(name, 3)
                        await self.settings(DEFAULTS, enabled=enabled, stored=False)
                        await self.reopen()
                        await self.settings(DEFAULTS, enabled=enabled, stored=False)
                        await self.tick([("a", Q, 3, 0), ("b", Q, 3, 0)] if enabled else [])
                        for stale in ({"daily_cap": cap}, {"agents": None}, {"agents": 1, "daily_cap": cap}):
                            await self.put({"dreaming": stale}, DEFAULTS, enabled=enabled, stored=False, writes=0)
                        count = len(self.db.get_audit_logs("config:threads"))
                        await self.put({"threads": {"invocation_timeout_seconds": 301}}, DEFAULTS,
                                       enabled=enabled, stored=False, writes=0)
                        self.assertEqual(json.loads(self.db.get_org_setting("threads"))["invocation_timeout_seconds"], 301)
                        audits = self.db.get_audit_logs("config:threads")
                        self.assertEqual(len(audits), count+1)
                        self.assertEqual(audits[-1]["payload"]["after"]["invocation_timeout_seconds"], 301)
                        self.assertEqual(self.section(), baseline)
                        await self.put({"dreaming": {"enabled": True, "daily_cap": 1}}, DEFAULTS, stored=False)
                        self.assertEqual(self.stored(), dict(enabled=True, schedule=original["schedule"]))
                        tiers = [*extra, "daily_cap"] + ([] if enabled else ["enabled"])
                        self.assertEqual(self.setting_events()[-1]["tiers"], tiers)

    async def test_18_cleanup_rollback(self) -> None:
        await self.check_cleanup(inject=True)
        await self.check_cleanup(inject=False)

    async def check_cleanup(self, *, inject: bool) -> None:
        await self.fresh("ab")
        (self.org.root / "org/config.yaml").write_text("timezone: UTC\n")
        original = {"enabled": False, "daily_cap": None}
        self.db.upsert_org_setting("dreaming", json.dumps(original))
        await self.settings(DEFAULTS, enabled=False, zone=None, stored=False)
        baseline = self.section()
        body = {"dreaming": {"enabled": True, "daily_cap": 1}}

        path = self.db.db_path
        self.assertTrue((self.org.root / ".org_settings_seeded").exists())

        def writers() -> list:
            with closing(sqlite3.connect(path)) as conn:
                return [(i, scope, actor, json.loads(payload)) for i, scope, actor, payload in conn.execute(
                    "SELECT id,task_id,agent,payload FROM audit_log WHERE action='team_move_native_writer' "
                    "AND json_extract(payload,'$.publisher')='org_settings' ORDER BY id")]

        def writer_pair(prior: list, outcome: str) -> tuple[list, str]:
            current = writers()
            self.assertEqual(current[:-2], prior)
            active, terminal = current[-2:]
            writer_id = active[3]["writer_id"]
            self.assertTrue(writer_id)
            for event, state in ((active, "active"), (terminal, outcome)):
                self.assertEqual(event[1:3], ("config:team-move-writer:" + writer_id, "native_writer"))
                self.assertEqual(event[3]["org_slug"], "alpha")
                self.assertEqual(event[3], dict(active[3], state=state))
            return current, writer_id

        history = writers()
        if inject:
            with self.db._lock:
                self.db._conn.execute("""CREATE TEMP TRIGGER fail_cleanup BEFORE INSERT ON main.audit_log
                    WHEN NEW.task_id='config:dreaming' AND NEW.action='org_config_write'
                    AND EXISTS (SELECT 1 FROM org_settings WHERE section='dreaming'
                        AND json_extract(value_json,'$.enabled')=1 AND json_type(value_json,'$.daily_cap') IS NULL)
                    BEGIN SELECT RAISE(ABORT,'cleanup audit fault'); END""").close()
            try:
                with self.assertRaisesRegex(sqlite3.IntegrityError, "cleanup audit fault"):
                    await self.client.put(PREFIX + "/settings/org", json=body)
                self.assertFalse(self.db.in_transaction)
                self.assertEqual(self.section(), baseline)
            finally:
                with self.db._lock:
                    self.db._conn.execute("DROP TRIGGER fail_cleanup").close()
            history, failed = writer_pair(history, "unknown")
        await self.put(body, DEFAULTS, zone=None, stored=False)
        self.assertFalse(self.db.in_transaction)
        row, events = self.section()
        self.assertEqual(events[:-1], baseline[1])
        self.assertEqual(json.loads(row["value_json"]), {"enabled": True})
        event = events[-1]
        self.assertEqual((event["agent"], event["timestamp"]), (row["updated_by"], row["updated_at"]))
        self.assertEqual(json.loads(event["payload"]), dict(section="dreaming", before=original,
                         after={"enabled": True}, tiers=["daily_cap", "enabled"]))
        history, saved = writer_pair(history, "settled")
        if inject:
            self.assertNotEqual(failed, saved)
        else:
            await self.reopen()
            await self.settings(DEFAULTS, zone=None, stored=False)
            self.assertEqual(self.section(), (row, events))
        self.assertEqual(self.snapshot(), ({}, []))
        for name in "ab":
            self.work(name, 3)
        await self.tick([("a", Q, 3, 0), ("b", Q, 3, 0)])
        self.assertEqual(self.section(), (row, events))
        decisions = self.snapshot()
        if inject:
            await self.cold_load()
            self.assertNotIn("alpha", self.state.orgs_snapshot())
            held = self.state._startup_held_orgs["alpha"]
            self.assertEqual(held.db.db_path, path)
            self.assertTrue(held._startup_publication_held)
            self.assertTrue(held._runner_admission_closed)
            error = held._startup_authority_error
            self.assertIsInstance(error, WorkflowAuthorityError)
            self.assertEqual(error.code, "authority_pointer_not_ready")
            # Independent disk reads only. No client, recovery or tick on a held org.
            self.assertEqual(self.snapshot(), decisions)
            self.assertEqual(self.section(), (row, events))
        self.assertEqual(writers(), history)

    async def test_18_stale_client(self) -> None:
        await self.fresh("ab", **dict(zip(KEYS, DEFAULTS)))
        for legacy in (dict(mode="whitelist", include=["unknown"]), dict(mode="junk"), None, ["a"], 1):
            with self.subTest(legacy=legacy):
                self.configure("ab", enabled=False, **dict(zip(KEYS, DEFAULTS)))
                await self.put({"dreaming": {"enabled": True, "agents": legacy}}, DEFAULTS)
                self.assertEqual(self.setting_events()[-1]["tiers"], ["enabled"])
                await self.put({"dreaming": {"enabled": False, "agents": legacy, "daily_cap": legacy}},
                               DEFAULTS, enabled=False)
                self.assertEqual(self.setting_events()[-1]["tiers"], ["enabled"])

    async def test_18_wire(self) -> None:
        await self.fresh("ab")
        await self.put(dict(dreaming=dict(min_completed_tasks=4, min_memory_writes=0, daily_cap=1)), (4, 0))
        await self.put(dict(dreaming=dict(daily_cap=1)), (4, 0), writes=0)
        block = dict(enabled=True, schedule=dict(time="01:45", timezone="UTC"), catch_up_on_startup=False)
        dialog = dict(session_timeout_seconds=600, threads=dict(invocation_timeout_seconds=300))
        for body in (dict(dreaming=block), dict(dreaming=block, **dialog), dialog):
            await self.put(body, (4, 0), writes=int(body is not dialog), slot="01:45", catch=False)
        await self.reopen()
        await self.settings((4, 0), slot="01:45", catch=False)
        self.work("a", 3, 3)
        self.work("b", 4)
        await self.tick([("b", Q, 4, 0), ("a", IDLE, 3, 3)], policy=(4, 0), slot=E-15*MIN)

    async def test_18_schema(self) -> None:
        await self.fresh()
        response = await self.client.get("/openapi.json")
        self.assertEqual(response.status_code, 200)
        schemas = response.json()["components"]["schemas"]
        for model in ("DreamingSettingsView", "DreamingPatch"):
            for key in ("agents", "daily_cap"):
                self.assertNotIn(key, schemas[model]["properties"])
                self.assertNotIn(key, schemas[model].get("required", []))
        for key in KEYS:
            for model in ("DreamingSettingsView", "DreamingPatch"):
                schema = schemas[model]
                self.assertEqual(schema["properties"][key]["type"], "integer")
                self.assertEqual(key in schema.get("required", []), model == "DreamingSettingsView")

    async def overlapping_puts(self, first: dict, second: dict) -> None:
        # Park the other real PUT at the write pass until the first has read
        # its base. Without serialization it can then commit under that read.
        parked, read, finished = threading.Event(), threading.Event(), threading.Event()
        first_thread = None

        def wait(event: threading.Event) -> None:
            if not event.wait(5):
                raise TimeoutError("settings writers did not overlap")

        def trace(frame, event, arg):
            nonlocal first_thread
            if frame.f_code is write_org_setting_to_db.__code__ and not frame.f_locals["validate_only"]:
                if frame.f_locals["patch"]["dreaming"] == first:
                    if event == "call":
                        first_thread = threading.get_ident()
                        wait(parked)
                elif event == "call":
                    parked.set()
                    wait(read)
                elif event == "return":
                    finished.set()
                return trace
            if frame.f_code.co_name == "_effective_dict" and threading.get_ident() == first_thread:
                if event == "return":
                    read.set()
                    # Never wait for a competing commit while holding its lock.
                    if not self.db._lock._is_owned():
                        wait(finished)
                return trace
            return None

        previous = threading.gettrace()
        threading.settrace_all_threads(trace)
        try:
            async with asyncio.timeout(20), asyncio.TaskGroup() as group:
                try:
                    puts = [group.create_task(self.client.put(PREFIX + "/settings/org", json={"dreaming": patch}))
                            for patch in (first, second)]
                    await asyncio.wait(puts)
                    self.assertTrue(parked.is_set() and read.is_set() and finished.is_set())
                finally:
                    # Release both workers before TaskGroup joins on timeout or cancellation.
                    parked.set()
                    read.set()
                    finished.set()
        finally:
            threading.settrace_all_threads(previous)
        for put in puts:
            self.assertEqual(put.result().status_code, 200, put.result().text)

    async def test_18_overlapping_saves(self) -> None:
        zero = {"min_memory_writes": 0}
        for change in ({"enabled": False}, {"min_completed_tasks": 4}):
            for first, second in ((zero, change), (change, zero)):
                with self.subTest(first=first, second=second):
                    await self.fresh("ab", daily_cap=1)
                    self.work("a", 3)
                    self.work("b", writes=2)
                    original = self.stored()
                    start = len(self.setting_events())
                    await self.overlapping_puts(first, second)
                    middle = dict(enabled=True, schedule=original["schedule"]) | first
                    final = middle | second
                    self.assertEqual(self.stored(), final)
                    events = self.setting_events()[start:]
                    self.assertEqual([(e["before"], e["after"], e["tiers"]) for e in events],
                                     [(original, middle, ["daily_cap", *first]), (middle, final, list(second))])
                    await self.reopen()
                    self.assertEqual(self.stored(), final)
                    await self.tick([] if "enabled" in change else [("a", IDLE, 3, 0), ("b", IDLE, 0, 2)],
                                    policy=(change.get("min_completed_tasks", 3), 0))

    async def test_18_policy_recheck(self) -> None:
        await self.fresh()
        self.work("a", 3)
        paused, release = threading.Event(), threading.Event()

        def resolve(*args: object, **kwargs: object) -> DreamingConfig:
            cfg = resolve_org_setting_dreaming(*args, **kwargs)
            if not paused.is_set():
                self.assertFalse(self.db._lock._is_owned())
                paused.set()
                if not release.wait(5):
                    raise TimeoutError("disable did not finish")
            return cfg

        with patch("runtime.daemon.dream_scheduler.resolve_org_setting_dreaming", resolve):
            async with asyncio.timeout(20), asyncio.TaskGroup() as group:
                tick = group.create_task(schedule_due_dreams(org=self.org, now=E))
                try:
                    self.assertTrue(await asyncio.to_thread(paused.wait, 5))
                    await self.put({"dreaming": {"enabled": False}}, DEFAULTS, enabled=False, stored=False)
                    self.assertFalse(json.loads(self.section()[0]["value_json"])["enabled"])
                finally:
                    release.set()
        self.assertEqual(tick.result(), 0)
        await self.verify(({}, []), [])
        await self.put({"dreaming": {"enabled": True}}, DEFAULTS, stored=False)
        await self.tick([("a", Q, 3, 0)], now=E+MIN)

    async def test_19_invalid(self) -> None:
        await self.fresh()
        before = self.section()
        invalid = [{key: value} for key in KEYS for value in (None, True, "2", 1.5, -1, 2147483648)]
        invalid.extend([{"unknown": 1}, {"schedule": {"time": "24:00"}}, {"schedule": {"timezone": "No/Such"}}])
        for bad in invalid:
            with self.subTest(bad=bad):
                response = await self.client.put(PREFIX + "/settings/org", json={"dreaming": dict(bad, daily_cap=1)})
                self.assertEqual(response.status_code, 422)
                self.assertEqual(before, self.section())
        for value in (0, 2147483647):
            await self.put({"dreaming": dict.fromkeys(KEYS, value)}, (value, value))
        self.configure("a", min_memory_writes=0)
        self.work("a", writes=3)
        await self.tick([("a", IDLE, 0, 3)], policy=(3, 0))
        self.configure("b", min_memory_writes="2")
        snapshot = self.snapshot()
        with self.assertRaises(OrgConfigError):
            await schedule_due_dreams(org=self.org, now=E)
        await self.verify(snapshot, [])
        paths = OrgPaths(root=self.org.root)
        paths.org_config_path.write_text(yaml.safe_dump(dict(dreaming=self.raw)))
        with self.assertRaises(OrgConfigError):
            load_org_config(paths)

    async def test_19_cap(self) -> None:
        await self.fresh("ab", daily_cap=2)
        for name in "abcd":
            self.work(name, 3)
        await self.tick([("a", Q, 3, 0), ("b", Q, 3, 0)])
        for cap, names in ((1, "abc"), (3, "abcd")):
            await self.put({"dreaming": {"daily_cap": cap}}, DEFAULTS, writes=0, stored=False)
            self.available(names)
            await self.tick([(names[-1], Q, 3, 0)], now=E+cap*MIN)

    async def test_20_local_date(self) -> None:
        await self.fresh(zone=None, daily_cap=1)
        await self.reopen(second=True)
        shanghai = ZoneInfo("Asia/Shanghai")
        slot = E.replace(tzinfo=shanghai)
        now = slot.astimezone(UTC)
        for org in self.state.orgs.values():
            (org.root / "org/config.yaml").write_text("timezone: Asia/Shanghai\n")
        self.work("a", 3, end=now)
        await self.tick([("a", Q, 3, 0)], now=now, slot=slot)
        later = E-119*MIN
        self.configure("b", zone=None, daily_cap=1)
        self.work("b", 3, end=later)
        await self.tick([("b", Q, 3, 0)], now=later, slot=slot)
        for instant in (later+MIN, now+DAY-120*MIN-US, now+DAY-120*MIN, now+DAY-US):
            await self.tick([], now=instant)
        await self.tick([("b", Q, 3, 0)], now=now+DAY, slot=slot+DAY)
        alpha = self.snapshot()
        self.org = self.state.orgs["beta"]
        self.db = self.org.db
        self.configure("b", daily_cap=1)
        self.work("b", 3)
        await self.tick([("b", Q, 3, 0)])
        self.db = self.state.orgs["alpha"].db
        self.assertEqual(self.snapshot(), alpha)

    def abort(self, action: str, agent: str) -> None:
        with self.db._lock:
            self.db._conn.execute(f"""CREATE TEMP TRIGGER fail_decision BEFORE INSERT ON audit_log
                WHEN NEW.agent='{agent}' AND NEW.action='{action}'
                BEGIN SELECT RAISE(ABORT,'privatecanary'); END""").close()

    async def test_21_collision(self) -> None:
        for reverse in (True, False):
            await self.fresh("ab", daily_cap=1)
            self.work("a", 4)
            self.work("b", 3)
            before = self.snapshot()
            calls = [schedule_due_dreams(org=self.org, now=E, startup=flag) for flag in (True, False)]
            if reverse:
                calls.reverse()
            counts = await asyncio.wait_for(asyncio.gather(*calls), 5)
            self.assertEqual(sorted(counts), [0, 2])
            await self.verify(before, [("a", Q, 4, 0), ("b", Q, 3, 0)])

    async def test_21_atomic(self) -> None:
        for name, startup, idle in (("a", False, False), ("f", False, False), ("b", False, False),
                                    ("b", False, True), ("b", True, False)):
            with self.subTest(name=name, startup=startup, idle=idle):
                names = "abcdef" if name == "f" else "ab"
                await self.fresh(names, daily_cap=1, catch=not startup)
                expected = []
                for agent in names:
                    tasks = 2 if idle and agent == "b" else 3
                    self.work(agent, tasks)
                    expected.append((agent, START if startup else IDLE if tasks == 2 else Q, tasks, 0))
                before = self.snapshot()
                self.abort("dream_skipped" if startup or idle else "dream_scheduled", name)
                try:
                    with self.assertRaisesRegex(sqlite3.IntegrityError, "privatecanary"):
                        await schedule_due_dreams(org=self.org, now=E, startup=startup)
                    self.assertFalse(self.db.in_transaction)
                    await self.verify(before, [])
                finally:
                    with self.db._lock:
                        self.db._conn.execute("DROP TRIGGER fail_decision").close()
                await self.tick(expected, now=E+MIN)

    async def test_21_real_loop(self) -> None:
        for invalid in (False, True):
            with self.subTest(invalid=invalid):
                await self.fresh()
                await self.reopen(second=True)
                self.assertEqual(list(self.state.orgs_snapshot()), ["alpha", "beta"])
                alpha, beta = self.org, self.state.orgs["beta"]
                now = datetime.now(UTC)
                zone = "UTC" if 6 <= now.hour < 18 else "Pacific/Tarawa"
                slot = now.astimezone(ZoneInfo(zone)).replace(hour=0, minute=0, second=0, microsecond=0)
                self.org, self.db = beta, beta.db
                self.configure("b", slot="00:00", zone=zone)
                self.work("b", 3, end=now)
                self.org, self.db = alpha, alpha.db
                self.configure("a", slot="00:00", zone=zone, catch=False, min_completed_tasks="5" if invalid else 3)
                self.work("a", 3, end=now)
                self.work("c", 3, end=now)
                if not invalid:
                    self.abort("dream_skipped", "a")

                async def next_pass(previous: dict | None = None) -> dict:
                    async with asyncio.timeout(5):
                        while True:
                            self.assertFalse(loop.done())
                            metric = self.state.metrics_registry.snapshot()["loops"].get("dream_scheduler")
                            if metric and metric != previous:
                                return metric
                            await asyncio.sleep(0.005)

                with self.assertLogs("runtime.daemon.dream_scheduler", level="ERROR") as logs:
                    loop = asyncio.create_task(dream_scheduler_loop(self.state, interval_seconds=0.2))
                    try:
                        first = await next_pass()
                        await self.verify(({}, []), [])
                        self.org, self.db = beta, beta.db
                        stable = self.snapshot()
                        self.assertEqual(len(stable[0]), 1)
                        end = datetime.fromisoformat(stable[0]["DREAM-001"]["window_end"])
                        await self.verify(({}, []), [("b", Q, 3, 0)], now=end, slot=slot)
                        self.org, self.db = alpha, alpha.db
                        if not invalid:
                            with self.db._lock:
                                self.db._conn.execute("DROP TRIGGER fail_decision").close()
                            self.configure("ac", slot="00:00", zone=zone, catch=False)
                        second = await next_pass(first)
                        if not invalid:
                            end = datetime.fromisoformat(self.snapshot()[0]["DREAM-001"]["window_end"])
                            await self.verify(({}, []), [("c", Q, 3, 0), ("a", START, 3, 0)], now=end, slot=slot)
                        else:
                            await self.verify(({}, []), [])
                        final = self.snapshot()
                        await next_pass(second)
                        await self.verify(final, [])
                        self.org, self.db = beta, beta.db
                        await self.verify(stable, [])
                    finally:
                        loop.cancel()
                        await asyncio.gather(loop, return_exceptions=True)
                self.assertNotIn("privatecanary", str(logs.output))

    async def test_22_redelivery(self) -> None:
        await self.fresh("b", daily_cap=1)
        old = self.prior("a", E, "pending")
        self.db.insert_audit_log(old, "a", "dream_scheduled", {"local_date": E.date().isoformat()})
        for i in range(501):
            self.prior(f"old-{i}", E+MIN, "skipped")
        self.work("b", 3)
        await self.reopen()
        self.assertNotIn(old, {d.id for d in self.db.list_dreams(limit=500)})
        new = await self.tick([("b", Q, 3, 0)], now=E+2*MIN, startup=True, old=(old,))
        await self.tick([], now=E+3*MIN)
        self.configure("c", daily_cap=1, enabled=False)
        await self.reopen()
        await self.tick([], startup=True, now=E+4*MIN, old=(old, new["b"]), ordered=False)
        did = self.prior("c", E, "running")
        response = await self.client.post(f"{PREFIX}/dreams/{did}/complete", json={"summary": "Quiet"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.db.get_dream(did).status, DreamStatus.COMPLETED)
        self.assertEqual([r["action"] for r in self.db.get_audit_logs(did)], ["dream_completed"])
        await self.tick([], now=E+4*MIN)
