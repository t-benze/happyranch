"""Standalone occurrence checks. Synthetic orgs only, no lifespan, worker or executor POST."""
from __future__ import annotations

import asyncio
import errno
from contextlib import ExitStack, asynccontextmanager, closing, contextmanager
from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
from typing import Any, AsyncIterator, Iterator
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
import yaml

from runtime.daemon import __main__ as boot
from runtime.daemon import schedule_runner, wake_runner, work_hours_scheduler
from runtime.daemon.__main__ import _sweep_on_startup
from runtime.daemon.app import _recover_startup_sources
from runtime.daemon.org_state import OrgState
from runtime.daemon.queue import TaskQueue
from runtime.daemon.routes import schedules, work_hours
from runtime.daemon.schedule_queue import ScheduleJob
from runtime.daemon.schedule_scheduler import schedule_due_schedules
from runtime.daemon.wake_queue import WakeJob
from runtime.infrastructure import schedule_store, work_hours_store
from runtime.models import (ScheduleRecord, ScheduleStatus, TaskRecord, TaskStatus,
                            WorkHourRecord)
from runtime.orchestrator.producer_move import owner_for
from runtime.orchestrator.team_move import DeferredTeamMove
from runtime.orchestrator.teams import TeamsRegistry
from runtime.org_secrets.matching import Snapshot
from runtime.org_secrets.names import SecretError
from runtime.org_secrets.store import store_for
from scripts.test_agent_retirement import PREFIX, fixture

SID, WID = "SCHEDULE-001", "WORKHOUR-001"
DUE = datetime(2026, 1, 5, 12, tzinfo=UTC)
NOW = DUE + timedelta(seconds=1)
DAY = timedelta(days=1)
WEEKLY = dict(day="mon", time="12:00", tz="UTC")
DAILY = dict(freq="DAILY", interval=1, time="12:00", tz="UTC", anchor_date="2026-01-04")
ROOTS = ["TASK-001", "TASK-002", "TASK-003"]
TABLES = ("tasks", "workflow_task_ownership", "task_attribute_admissions", "task_attribute_initial_values",
          "task_attribute_values", "task_attribute_value_events", "schedules", "work_hours", "audit_log")
RESULTS = ("no_callback", "executor fault", "timed out")


class Clock(datetime):
    at = NOW

    @classmethod
    def now(cls, tz: Any = None) -> datetime:
        return cls.at.astimezone(tz)


def snapshot(path: Path) -> dict[str, list[tuple]]:
    with closing(sqlite3.connect(path)) as reader:
        reader.execute("BEGIN").close()
        return {table: reader.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall() for table in TABLES}


def saved(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for d in ("schedules", "work_hours")
            for p in (root / d).rglob("*") if p.is_file()}


def setup_wake(org: OrgState) -> None:
    with (org.root / "org/agents/worker.md").open("a") as stream:
        stream.write("\n## Routine Tasks\n- A\n- B\n- C\n")
    org.db.upsert_org_setting("working_hours", json.dumps(dict(
        enabled=True, agents=dict(mode="whitelist", include=["worker"]),
        default=dict(mode="windowed", days=["mon"], interval="1h",
                     window=dict(start="12:00", end="15:00", timezone="UTC")))))


def seed(org: OrgState, wake: bool, *, rule: dict | None = None, history: bool = False,
         agent: str = "worker", **fields: Any) -> None:
    if wake:
        setup_wake(org)
        routines = work_hours_scheduler._agent_routines(org, agent)
        assert len(routines.routines) == 3
        org.db.work_hours.insert(WorkHourRecord(
            id=WID, agent_name=agent, local_date="2026-01-05", slot="12:00", mode="windowed",
            scheduled_for=DUE, started_at=DUE, status="running", routine_count=len(routines.routines),
            session_id="prior", **fields))
    else:
        if history:
            org.db.insert_task(TaskRecord(id=ROOTS[0], team="retiring", assigned_agent=agent,
                                          brief="Yesterday", status="completed", completed_at=DUE-DAY))
        org.db.schedules.insert(ScheduleRecord(
            id=SID, agent_name=agent, team="retiring", fire_at=DUE,
            kind="one_shot" if rule is None else "weekly" if rule == WEEKLY else "recurring",
            recurrence=rule, timezone="UTC", source_instruction="Send report", normalized_brief="Report",
            fire_count=int(history), spawned_task_ids=ROOTS[:int(history)], last_fired_at=DUE-DAY if history else None,
            status=fields.pop("status", "firing"), updated_at=DUE, created_at=DUE-DAY, **fields))


def payload(wake: bool, summary: str | None = None) -> dict:
    if wake:
        return dict(summary=summary or "Morning", routines=[dict(brief=b) for b in "ABC"])
    return dict(summary=summary or "Dispatch A")


async def direct(org: OrgState, state: Any, wake: bool, **fields: Any) -> dict:
    model, handler, key = (
        (work_hours.WorkHoursSpawnBody, work_hours.spawn_work_hour, WID) if wake else
        (schedules.ScheduleSpawnBody, schedules.spawn_schedule, SID))
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(daemon=state)))
    return await handler("alpha", key, model.model_validate(payload(wake) | fields), org, request)


def abort(db: Any, table: str, condition: str = "1") -> None:
    verb = "UPDATE" if table in ("schedules", "work_hours") else "INSERT"
    db.execute(f"CREATE TEMP TRIGGER fault AFTER {verb} ON {table} WHEN {condition} "
               "BEGIN SELECT RAISE(ABORT, 'synthetic write fault'); END")


def drain(queue: TaskQueue) -> list[tuple]:
    return [queue._queue.get_nowait() for _ in range(queue._queue.qsize())]


def bind(org: OrgState, state: Any) -> None:
    state.queue = TaskQueue()
    state.queue.bind_loop(asyncio.get_running_loop())
    org.orchestrator.attach_queue(state.queue)
    org.orchestrator.attach_thread_queue(org.thread_queue, asyncio.get_running_loop(), rediscover=False)


class ScheduledSpawnTests(unittest.IsolatedAsyncioTestCase):
    @asynccontextmanager
    async def case(self, wake: bool, *, empty: bool = False, **fields: Any) -> AsyncIterator[None]:
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            self.scratch = Path(tmp) / "private"
            Clock.at = NOW
            for module in (schedules, work_hours, schedule_runner, wake_runner):
                stack.enter_context(patch.object(module, "datetime", Clock))
            for module in (schedule_store, work_hours_store):
                stack.enter_context(patch.object(module, "_now", lambda: Clock.at))
            async with fixture(self.scratch) as (org, client):
                self.client = client
                self.state = client._transport.app.state.daemon
                self.org, self.db, self.wake = org, org.db, wake
                self.created_after = datetime.now(UTC)
                self.key = WID if wake else SID
                folder = "work_hours" if wake else "schedules"
                self.url = f"{PREFIX}/{folder.replace('_', '-')}/{self.key}/spawn"
                self.target = org.root / folder / f"{self.key}.md"
                bind(org, self.state)
                if not empty:
                    seed(org, wake, **fields)
                self.attempts: list[str] = []
                self.puts: list[tuple] = []
                route = work_hours if wake else schedules
                enqueue = route.enqueue_task
                put = self.state.queue._queue.put_nowait

                def released(tid: str) -> None:
                    org = self.org  # the cold fixture replaces both the org and its queue
                    self.assertFalse(org.db_lock.locked())
                    self.assertFalse(org.db._lock._is_owned())
                    self.assertFalse(org.db._team_move_coordinator.gate._is_owned())
                    self.assertFalse(org.db.in_transaction)
                    with org.db._lock, closing(sqlite3.connect(org.db.path, timeout=0)) as other:
                        other.execute("BEGIN IMMEDIATE").close()
                        ids, = other.execute(f"SELECT spawned_task_ids FROM {folder} WHERE id=?", (self.key,)).fetchone()
                        self.assertIn(tid, json.loads(ids))
                        self.assertTrue(self.audits(), "enqueue before acceptance receipts")
                        self.assertIn(self.audits()[-1][1], ("work_hour_completed", "work_hour_failed", "schedule_completed"))
                        self.assertEqual(other.execute("SELECT count(*) FROM audit_log WHERE task_id=?", (self.key,)).fetchone()[0],
                                         len(self.audits()))

                def attempt(state: Any, slug: str, tid: str) -> None:
                    self.attempts.append(tid)
                    released(tid)
                    enqueue(state, slug, tid)

                def actual(item: tuple) -> None:
                    released(item[1])
                    put(item)
                    self.puts.append(item)

                self.check_release = released
                with patch.object(route, "enqueue_task", attempt), patch.object(self.state.queue._queue, "put_nowait", actual):
                    yield

    def record(self) -> ScheduleRecord | WorkHourRecord | None:
        return (self.db.work_hours if self.wake else self.db.schedules).get(self.key)

    def audits(self) -> list[tuple]:
        return [(a, b, json.loads(c) if c else None) for a, b, c in self.db.execute(
            "SELECT agent,action,payload FROM audit_log WHERE task_id=? ORDER BY id", (self.key,))]

    def observed(self) -> tuple:
        return snapshot(self.db.path), saved(self.org.root), self.attempts.copy(), self.puts.copy()

    def delivered(self, ids: list[str]) -> None:
        self.assertEqual(self.attempts, ids)
        self.assertEqual(self.puts, [("alpha", tid, None) for tid in ids])
        self.assertEqual(drain(self.state.queue), self.puts)

    def roots(self, ids: list[str], briefs: list[str], agent: str = "worker") -> None:
        rows = snapshot(self.db.path)
        self.assertEqual([r[0] for r in rows["tasks"] if r[1] == "pending"], ids)
        self.assertEqual(rows["workflow_task_ownership"], [(r[0], "alpha", 1, "legacy", None) for r in rows["tasks"]])
        self.assertEqual([r[:3] for r in rows["task_attribute_admissions"]], [(i, "daemon", "system") for i in ids])
        for table in TABLES[3:6]:
            self.assertEqual(rows[table], [])
        for tid, brief in zip(ids, briefs, strict=True):
            root = self.db.get_task(tid)
            self.assertEqual(root, TaskRecord(id=tid, team="retiring", assigned_agent=agent, brief=brief,
                                              created_at=root.created_at, updated_at=root.updated_at))
            self.assertLessEqual(self.created_after, root.created_at)
            self.assertLessEqual(root.created_at, root.updated_at)
            self.assertLessEqual(root.updated_at, datetime.now(UTC))
            self.assertEqual(root.created_at.utcoffset(), timedelta(0))
            self.assertFalse(self.db.execute("SELECT * FROM audit_log WHERE task_id=?", (tid,)).fetchall())

    def transcript(self, ids: list[str], summary: str, status: str, agent: str = "worker") -> None:
        header = dict(agent_name=agent, status=status, spawned_task_count=len(ids), spawned_task_ids=ids)
        if self.wake:
            header.update(work_hour_id=WID, local_date="2026-01-05", slot="12:00", mode="windowed", routine_count=3)
        else:
            header.update(schedule_id=SID)
        self.assertEqual(self.record().transcript_path, str(self.target))
        raw = self.target.read_bytes()
        self.assertIn(b"---\n\n", raw, "published transcript is stale or incomplete")
        front, prose = raw.split(b"---\n\n", 1)
        self.assertEqual(yaml.safe_load(front), header)
        self.assertEqual(prose, (summary + "\n").encode())

    async def post(self, **fields: Any) -> dict:
        response = await self.client.post(self.url, json=payload(self.wake) | fields)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    async def replay(self) -> None:
        before = self.observed()
        for summary in (None, "Conflicting retry"):
            response = await self.client.post(self.url, json=payload(self.wake, summary))
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.json()["detail"], {
                "code": "work_hour_not_running" if self.wake else "schedule_not_firing",
                "status": self.record().status.value})
        self.assertEqual(self.observed(), before)

    def reopen(self) -> None:
        before = self.observed()
        old = self.org
        old.close()
        self.org = OrgState.load(slug="alpha", root=old.root, settings=old.orchestrator._settings)
        self.state.orgs["alpha"] = self.org
        self.org.bind_authority_v2_owner()
        self.assertNotEqual(old.authority_v2_origin_boot_id, self.org.authority_v2_origin_boot_id)
        self.assertIsNone(self.org.sessions.get_active(self.key, "worker"))
        self.db = self.org.db
        bind(self.org, self.state)
        self.assertEqual(before, self.observed())

    async def cold(self, ids: list[str], *, consumed: bool = True) -> None:
        before = self.observed()
        self.reopen()
        if consumed and self.wake:
            self.assertEqual(work_hours_scheduler.schedule_due_wakes(org=self.org, now=NOW), 0)
            self.assertEqual(self.org.wake_queue.size, 0)
        if consumed:
            await self.replay()
        with patch.object(boot, "_sweep_enqueue", wraps=boot._sweep_enqueue) as enqueue:
            await asyncio.to_thread(_sweep_on_startup, self.db, self.state.queue, "alpha", self.org.orchestrator)
        self.assertCountEqual([call.args[1:3] for call in enqueue.call_args_list], [("alpha", i) for i in ids])
        self.assertCountEqual(drain(self.state.queue), [("alpha", i, None) for i in ids])
        self.assertEqual(before, self.observed())
        await _recover_startup_sources(self.state)
        after = self.observed()
        if consumed:
            self.assertEqual(before[0], after[0])
        await _recover_startup_sources(self.state)
        self.assertEqual(after, self.observed())
        self.assertEqual(drain(self.state.queue), [])
        if consumed:
            await self.replay()
        # Claims run on a separate private copy, never mutating the observed winner.
        with closing(sqlite3.connect(self.db.path)) as reader:
            if ids:
                copy = self.scratch / "claims" / "orgs" / "alpha"
                shutil.copytree(self.org.root / "org", copy / "org")
                shutil.copytree(self.org.root / "workspaces", copy / "workspaces")
                with closing(sqlite3.connect(copy / "happyranch.db")) as dest:
                    reader.backup(dest)
                claims = OrgState.load(slug="alpha", root=copy, settings=self.org.settings)
                try:
                    claims.bind_authority_v2_owner()
                    for tid in ids:
                        self.assertTrue(claims.db.try_claim_for_step(tid, TaskStatus.PENDING, None, 1))
                        self.assertFalse(claims.db.try_claim_for_step(tid, TaskStatus.PENDING, None, 1))
                finally:
                    claims.close()

    async def test_S01_W01_tick(self) -> None:
        for wake in (False, True):
            with self.subTest(wake=wake):
                async with self.case(wake, empty=True):
                    if wake:
                        setup_wake(self.org)
                        tick, queue = work_hours_scheduler.schedule_due_wakes, self.org.wake_queue
                        job = WakeJob("alpha", WID)
                        expected = ("work_hour_scheduled", dict(local_date="2026-01-05", slot="12:00",
                                                                 mode="windowed", dropped=0))
                    else:
                        seed(self.org, False, status="armed")
                        tick, queue = schedule_due_schedules, self.org.schedule_queue
                        job = ScheduleJob("alpha", SID)
                        expected = ("schedule_claimed", dict(kind="one_shot", fire_at=DUE.isoformat()))
                    self.assertEqual(tick(org=self.org, now=DUE), 1)
                    self.assertEqual(await asyncio.wait_for(queue.get(), 5), job)
                    self.assertEqual(tick(org=self.org, now=DUE), 0)
                    self.assertEqual(queue.size, 0)
                    queue.release(job)
                    self.assertEqual(self.audits(), [("worker", *expected)])
                    self.assertEqual(self.record().status, "pending" if wake else "firing")
                    if wake:
                        self.assertEqual(self.record().routine_count, 3)
                    self.roots([], [])
                    self.delivered([])

    async def test_S01_W01_winner(self) -> None:
        for wake, agent in ((True, "worker"), (False, "worker"), (False, "manager")):
            with self.subTest(wake=wake, agent=agent):
                async with self.case(wake, agent=agent):
                    requests = [self.client.post(self.url, json=payload(wake, summary) |
                                dict(agent="other", team="engineering", brief="Ignore"))
                                for summary in ("Winner", "Rival")]
                    responses = await asyncio.gather(*requests)
                    self.assertCountEqual([r.status_code for r in responses], [200, 409])
                    result = next(r for r in responses if r.status_code == 200)
                    summary = json.loads(result.request.content)["summary"]
                    ids = ROOTS if wake else ROOTS[:1]
                    self.assertEqual(result.json(), {("work_hour_id" if wake else "schedule_id"): self.key,
                                                   "spawned_task_ids": ids, "status": "completed"})
                    self.roots(ids, list("ABC") if wake else ["Report"], agent)
                    self.delivered(ids)
                    row = self.record()
                    self.assertEqual(row.spawned_task_ids, ids)
                    self.transcript(ids, summary, "completed" if wake else "fired", agent)
                    if wake:
                        self.assertEqual((row.status, row.ended_at, row.summary, row.error, row.session_id,
                                          row.routine_count, row.spawned_task_count),
                                         ("completed", NOW, summary, None, "prior", 3, 3))
                        self.assertEqual(self.audits(), [
                            (agent, "work_hour_spawned", dict(task_ids=ids, spawned_task_count=3)),
                            (agent, "work_hour_completed", dict(spawned_task_count=3, routine_count=3))])
                    else:
                        self.assertEqual((row.status, row.active, row.last_fired_at, row.updated_at, row.fire_count,
                                          row.end_reason, row.session_id, row.error),
                                         ("fired", 0, NOW, NOW, 1, "one_shot_completed", None, None))
                        self.assertEqual(self.audits(), [
                            (agent, "schedule_fired", dict(end_reason="one_shot_completed")),
                            (agent, "schedule_spawned", dict(spawned_task_ids=ids)),
                            (agent, "schedule_completed", dict(spawned_task_ids=ids, summary=summary))])
                    await self.replay()
                    await self.cold(ids)
                    if wake:
                        self.assertEqual(work_hours_scheduler.schedule_due_wakes(org=self.org, now=NOW), 0)

    @contextmanager
    def watch(self, *, fault: str = "", when: str = "1", partial: int | None = None) -> Iterator[list[str]]:
        """Independent reader at each real SQLite write, including before rollback."""
        db = self.db
        before = snapshot(db.path)
        visible = self.target.read_bytes() if self.target.exists() else None
        writes, cuts = [], []

        def observe(table: str) -> int:
            writes.append(table)
            cuts.append((snapshot(db.path), self.target.read_bytes() if self.target.exists() else None))
            return 0

        def authorize(op: int, action: str, *_: Any) -> int:
            if op == sqlite3.SQLITE_TRANSACTION and action == "COMMIT" and fault == "commit" and "audit_log" in writes:
                observe("commit denied")
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        tables = ("tasks", "workflow_task_ownership", "task_attribute_admissions",
                  "work_hours" if self.wake else "schedules", "audit_log")
        with db._lock:
            db._conn.create_function("observe", 1, observe)
            for t in tables:
                verb = "UPDATE" if t in ("work_hours", "schedules") else "INSERT"
                # SQLite does not promise an order between sibling triggers.
                # Observe the attempted write in the very trigger that aborts it.
                where = when if t == fault else "0"
                if t == "tasks" and partial is not None:
                    where = f"NEW.id='{ROOTS[partial]}'"
                db.execute(f"CREATE TEMP TRIGGER observe_{t} AFTER {verb} ON {t} "
                           f"BEGIN SELECT observe('{t}'); "
                           f"SELECT RAISE(ABORT, 'synthetic write fault') WHERE {where}; END")
            db._conn.set_authorizer(authorize)
        try:
            yield writes
        finally:
            with db._lock:
                try:
                    db._conn.set_authorizer(None)
                    for t in tables:
                        db.execute(f"DROP TRIGGER observe_{t}")
                    db._conn.create_function("observe", 1, None)
                except BaseException:
                    db._conn.close()
                    raise
        self.assertTrue(writes)
        for table, (rows, file) in zip(writes, cuts, strict=True):
            self.assertEqual(rows, before, f"intermediate commit visible at {table}")
            self.assertEqual(file, visible, f"precommit transcript visible at {table}")

    @asynccontextmanager
    async def branch_fault(self, when: str) -> AsyncIterator[None]:
        with ExitStack() as stack:
            if "schedule_failed" in when:
                stack.enter_context(patch.object(schedules, "next_recurring_occurrence", return_value=None))
            yield

    async def test_S04_W03_atomic_abort(self) -> None:
        for wake in (False, True):
            source = "work_hours" if wake else "schedules"
            prefix = "work_hour" if wake else "schedule"
            actions = ["spawned", "completed"] if wake else ["expired", "spawned", "completed"]
            faults = [(source, "1")] + [("audit_log", f"NEW.action='{prefix}_{a}'") for a in actions]
            if not wake:
                faults += [(t, "1") for t in TABLES[:3]]
                faults += [("audit_log", f"NEW.action='schedule_{a}'") for a in ("fired", "failed")]
            faults += [("commit", "1")]
            for table, when in faults:
                with self.subTest(wake=wake, table=table, when=when):
                    rule = DAILY | {"count": 2} if "schedule_fired" in when else DAILY
                    fields = {} if wake else dict(rule=rule, history=True, expires_at=NOW)
                    async with self.case(wake, **fields), self.branch_fault(when):
                        if not wake:
                            self.target.parent.mkdir(exist_ok=True)
                            self.target.write_bytes(b"previous\n")
                        before, files, _, _ = self.observed()
                        with self.watch(fault=table, when=when) as writes:
                            if table in TABLES[:3]:
                                with self.assertRaises(HTTPException) as error:
                                    await direct(self.org, self.state, wake)
                                self.assertEqual(error.exception.status_code, 500)
                                self.assertEqual(error.exception.detail, dict(code="task_creation_failed",
                                                                             error="synthetic write fault"))
                            else:
                                with self.assertRaisesRegex(sqlite3.DatabaseError,
                                                            "not authorized" if table == "commit" else "synthetic write fault"):
                                    await direct(self.org, self.state, wake)
                        if table == "commit":
                            self.assertEqual(writes[-2:], ["audit_log", "commit denied"])
                            self.assertEqual(writes.count("audit_log"), len(actions))
                        else:
                            self.assertIn(table, writes)
                        self.assertFalse(self.db.in_transaction)
                        self.assertEqual(snapshot(self.db.path), before)
                        self.assertEqual(saved(self.org.root), files)
                        self.delivered([])
                        if table == "commit":
                            winner = await self.post()
                            self.assertEqual(winner["spawned_task_ids"], ROOTS if wake else ROOTS[1:2])
                            await self.cold(winner["spawned_task_ids"])
                        else:
                            await self.abandoned()

    async def abandoned(self) -> None:
        await self.cold([], consumed=False)
        row = self.record()
        self.assertEqual((row.status, row.error), ("failed", "daemon_restart"))
        if self.wake:
            self.assertEqual(row.ended_at, Clock.at)
            self.assertEqual(self.audits(), [])
        else:
            self.assertEqual(row.active, 0)
            self.assertEqual(self.audits(), [("worker", "schedule_failed", dict(reason="daemon_restart"))])
        await self.replay()

    def partial(self, count: int, response: dict) -> None:
        ids = ROOTS[:count]
        self.assertEqual(response, dict(status="failed", work_hour_id=WID, spawned_task_ids=ids,
                                        error="partial_spawn: synthetic write fault"))
        row = self.record()
        self.assertEqual((row.status, row.ended_at, row.session_id, row.error, row.summary, row.routine_count,
                          row.spawned_task_count, row.spawned_task_ids, row.transcript_path),
                         ("failed", NOW, "prior", response["error"], "Morning", 3, count, ids, None))
        expected = [("worker", "work_hour_spawned", dict(task_ids=ids, spawned_task_count=count))] if ids else []
        self.assertEqual(self.audits(), expected + [("worker", "work_hour_failed", dict(reason="partial_spawn"))])
        self.assertFalse(saved(self.org.root))
        self.roots(ids, list("ABC"[:count]))

    async def test_W02_partial(self) -> None:
        for table in TABLES[:3]:
            for count in (1, 0):
                with self.subTest(count=count, table=table):
                    async with self.case(True):
                        field = "id" if table == "tasks" else "task_id"
                        with self.watch(fault=table, when=f"NEW.{field}='{ROOTS[count]}'") as writes:
                            reply = await self.post()
                        self.assertEqual(writes.count(table), count+1)
                        self.assertEqual(writes.count("tasks"), count+1)
                        self.partial(count, reply)
                        self.delivered(ROOTS[:count])
                        await self.replay()
                        await self.cold(ROOTS[:count])
                        self.partial(count, reply)

    @contextmanager
    def masks(self, *values: bytes) -> Iterator[None]:
        from runtime.org_secrets.output import publish_snapshot

        root = self.org.root.resolve()
        current = Snapshot(7, "available", values)

        def refresh() -> Snapshot:
            publish_snapshot(root, current)
            return current

        with patch.object(store_for(root), "content_snapshot", refresh):
            yield

    async def test_W02_masked_error(self) -> None:
        for count in (0, 1):
            with self.subTest(count=count):
                async with self.case(True):
                    with self.masks(b"_"), self.watch(fault="tasks", when=f"NEW.id='{ROOTS[count]}'") as writes:
                        reply = await self.post()
                    ids = ROOTS[:count]
                    self.assertEqual(writes.count("tasks"), count + 1)
                    reason = "partial[REDACTED_ORG_SECRET]spawn"
                    self.assertEqual(reply, dict(work_hour_id=WID, status="failed", spawned_task_ids=ids,
                                                 error=f"{reason}: synthetic write fault"))
                    self.delivered(ids)
                    self.roots(ids, list("ABC"[:count]))
                    expected = [("worker", "work_hour_spawned", dict(task_ids=ids, spawned_task_count=count))] if ids else []
                    self.assertEqual(self.audits(), expected + [("worker", "work_hour_failed", dict(reason=reason))])
                    self.assertFalse(saved(self.org.root))
                    await self.cold(ids)
                    row = self.record()
                    self.assertEqual((row.status, row.spawned_task_ids, row.transcript_path), ("failed", ids, None))
                    self.assertEqual(row.error, reply["error"])

    async def test_S05_W04_replace(self) -> None:
        for wake in (False, True):
            for older, status in ([(False, "completed"), (True, "completed")] +
                                  ([] if wake else [(True, "expired"), (True, "failed")])):
                with self.subTest(wake=wake, older=older, status=status):
                    fields = dict(rule=DAILY, history=True) if older and not wake else {}
                    if status == "expired":
                        fields["expires_at"] = NOW
                    async with self.case(wake, **fields), self.branch_fault("schedule_" + status):
                        ids = ROOTS if wake else ROOTS[1:2] if older else ROOTS[:1]
                        if older:
                            self.target.parent.mkdir(exist_ok=True)
                            self.target.write_bytes(b"old\n")
                        replace = os.replace
                        failed, errors = [], []

                        def refuse(src: Any, dst: Any, *args: Any, **kwargs: Any) -> None:
                            if Path(dst) == self.target and not failed:
                                failed.append(Path(src).read_bytes())
                                self.assertFalse(self.db.in_transaction)
                                self.assertFalse(self.db._lock._is_owned())
                                self.assertFalse(self.db._team_move_coordinator.gate._is_owned())
                                self.assertNotIn(self.record().status, ("running", "firing"))
                                self.assertEqual(self.puts, [])
                                self.assertEqual([r[0] for r in snapshot(self.db.path)["tasks"] if r[1] == "pending"], ids)
                                # Lose the temporary name before the real destination syscall.
                                moved = self.scratch / "sensitive fault detail"
                                replace(src, moved)
                                try:
                                    replace(src, dst, *args, **kwargs)
                                except FileNotFoundError as exc:
                                    errors.append(exc.errno)
                                    exc.add_note("sensitive fault detail")
                                    raise
                                finally:
                                    replace(moved, src)
                                self.fail("replace unexpectedly succeeded")
                            replace(src, dst, *args, **kwargs)

                        with patch("os.replace", refuse), self.assertLogs(level="WARNING") as logs:
                            reply = await self.post()
                        self.assertEqual(len(failed), 1)
                        self.assertEqual(errors, [errno.ENOENT])
                        self.assertIn(self.key, "".join(logs.output))
                        self.assertNotIn("sensitive fault detail", "".join(logs.output))
                        self.assertNotIn(str(self.target.parent), "".join(logs.output))
                        self.assertEqual(reply, {("work_hour_id" if wake else "schedule_id"): self.key,
                                                 "spawned_task_ids": ids, "status": status})
                        self.assertEqual(self.audits()[-1][1], "work_hour_completed" if wake else "schedule_completed")
                        self.assertEqual(self.target.read_bytes() if self.target.exists() else None,
                                         b"old\n" if older else None)
                        self.delivered(ids)
                        await self.replay()
                        await self.cold(ids)
                        self.assertEqual(self.target.read_bytes(), failed[0])
                        self.transcript(self.record().spawned_task_ids, "Morning" if wake else "Dispatch A",
                                        "completed" if wake else "fired" if status == "completed" else status)

    async def test_S02_W01_stale(self) -> None:
        for wake in (False, True):
            fields = {"agent_name": "other", "session_id": "changed", "registry": None, "team": None}
            if wake:
                fields.update(local_date="2026-01-06", slot="13:00", scheduled_for=(DUE+DAY).isoformat(),
                              routine_count=4, id="WORKHOUR-002", status="failed")
            else:
                fields.update(fire_at=(DUE+DAY).isoformat(), fire_count=1, normalized_brief="Later", status="armed")
            async with self.case(wake, **({} if wake else dict(rule=DAILY))):
                route = work_hours if wake else schedules
                table = "work_hours" if wake else "schedules"
                registry = self.org.teams
                teams = registry._teams.copy()
                original = dict(self.db.execute(f"SELECT * FROM {table}").fetchone())
                get = (self.db.work_hours if wake else self.db.schedules).get
                admit = route.admit_async
                for field, value in fields.items():
                    with self.subTest(wake=wake, field=field):
                        committed, reads = [], []

                        def rival() -> None:
                            with self.db._team_move_coordinator.gate, self.db._lock:
                                self.db.execute("BEGIN IMMEDIATE")
                                self.assertEqual(get(self.key).status, "running" if wake else "firing")
                                if field == "registry":
                                    self.org.teams = TeamsRegistry(teams)
                                elif field == "team":
                                    registry._teams = TeamsRegistry._from_layout({
                                        "engineering": dict(manager="keeper", workers=["worker"])})._teams
                                else:
                                    self.db.execute(f"UPDATE {table} SET {field}=?", (value,))
                                self.db.commit()
                            committed.append(self.observed())

                        async def change(*args: Any) -> Snapshot:
                            approved = await admit(*args)
                            await asyncio.wait_for(asyncio.to_thread(rival), 5)
                            return approved

                        def inspect(key: str) -> Any:
                            row = get(key)
                            if committed:
                                reads.append((self.db._team_move_coordinator.gate._is_owned(),
                                              self.db._lock._is_owned(), self.db.in_transaction))
                            return row

                        with patch.object(route, "admit_async", change), patch.object(get.__self__, "get", inspect):
                            with self.assertRaises((HTTPException, DeferredTeamMove)):
                                await direct(self.org, self.state, wake)
                        self.assertEqual([self.observed()], committed)
                        self.assertIn((True, True, True), reads)
                        self.org.teams = registry
                        registry._teams = teams
                        if field in original:
                            self.db.execute(f"UPDATE {table} SET {field}=?", (original[field],))
                            self.db.commit()

    async def test_S03_W01_refusals(self) -> None:
        for wake in (False, True):
            async with self.case(wake):
                store = self.db.work_hours if wake else self.db.schedules

                async def refusal(code: str, status: int, **fields: Any) -> None:
                    before = self.observed()
                    response = await self.client.post(self.url, json=payload(wake) | fields)
                    self.assertEqual(response.status_code, status)
                    self.assertEqual(response.json()["detail"]["code"], code)
                    if code in ("invalid_request", "org_secret_content_refused"):
                        self.assertEqual(response.headers["cache-control"], "no-store")
                    self.assertNotIn("synthetic-match", response.text)
                    self.assertEqual(self.observed(), before)

                if wake:
                    await refusal("invalid_request", 422, routines=[dict(brief="A"), dict(brief="")])
                    await refusal("too_many_routines", 422, routines=[dict(brief="A")] * 21)
                for match in ("synthetic-match", "C" if wake else "Report"):
                    snapshot_ = Snapshot(1, "available", (match.encode(),))
                    fields = {"summary": "synthetic-match"} if match.startswith("synthetic") else {}
                    with patch.object(store_for(self.org.root), "content_snapshot", return_value=snapshot_):
                        with self.assertRaises(SecretError):
                            await direct(self.org, self.state, wake, **fields)
                        await refusal("org_secret_content_refused", 409, **fields)
                with patch.object(self.db, "_insert_task_uncommitted",
                                  side_effect=DeferredTeamMove("team_move_producer_owner_changed")):
                    with self.assertRaises(DeferredTeamMove):
                        await direct(self.org, self.state, wake)
                    await refusal("team_move_producer_owner_changed", 409)
                # A genuine live producer changes during admission. A second
                # independent request observes retained deferred evidence.
                if wake:
                    store.update(WID, status="pending")
                owner = owner_for(self.db).reserve("wake" if wake else "schedule", self.key)
                if wake:
                    store.update(WID, status="running")
                route = work_hours if wake else schedules
                admit = route.admit_async

                async def defer(*args: Any) -> Snapshot:
                    admitted = await admit(*args)
                    await asyncio.to_thread(owner.finish, deferred=True)
                    return admitted

                with patch.object(route, "admit_async", defer):
                    with self.assertRaises(DeferredTeamMove):
                        await direct(self.org, self.state, wake)
                await refusal("team_move_producer_owner_unsettled", 409)
                self.delivered([])
                with patch.object(self.org, "teams", TeamsRegistry({})):
                    await refusal("agent_team_unresolved", 409)
                for status in (("pending", "skipped", "timeout", "failed", "completed") if wake else ("armed", "fired")):
                    store.update(self.key, status=status)
                    await refusal("work_hour_not_running" if wake else "schedule_not_firing", 409)
                self.url = self.url.replace(self.key, "missing")
                await refusal("not_found", 404)

    async def test_S06_S08_ends(self) -> None:
        for rule in (WEEKLY, DAILY):
            weekly = rule == WEEKLY
            next_at = DUE + (7 if weekly else 1)*DAY
            cases = {
                "equal": (rule, next_at, 0, "armed", None, None),
                "indefinite": (rule, NOW, 1, "armed", None, None),
                "beyond": (rule, NOW, 0, "expired", "schedule_expired", dict(reason="past_expires_at")),
                "missing": (rule, None, 0, "expired" if weekly else "failed",
                            "schedule_expired" if weekly else "schedule_failed",
                            dict(reason="no_next_occurrence" if weekly else "recurrence_no_candidate"))}
            if not weekly:
                cases.update(count=(rule | dict(count=2), NOW, 0, "fired", "schedule_fired",
                                    dict(end_reason="count_exhausted")),
                             until=(rule | dict(until="2026-01-05"), NOW, 0, "fired", "schedule_fired",
                                    dict(end_reason="date_ended")))
            for label, (saved_rule, expiry, indefinite, status, action, detail) in cases.items():
                with self.subTest(rule=rule, boundary=label):
                    async with self.case(False, rule=saved_rule, history=True, expires_at=expiry,
                                         indefinite=indefinite, error="old", session_id="previous"):
                        before = self.record()
                        with ExitStack() as stack:
                            if label == "missing":
                                method = "next_weekly_occurrence" if weekly else "next_recurring_occurrence"
                                stack.enter_context(patch.object(schedules, method, return_value=None))
                            with self.watch():
                                reply = await self.post()
                        wire = status if status in ("expired", "failed") else "completed"
                        self.assertEqual(reply, dict(schedule_id=SID, spawned_task_ids=ROOTS[1:2], status=wire))
                        self.assertEqual(self.record(), before.model_copy(update=dict(
                            fire_at=next_at if status == "armed" else DUE, fire_count=2, active=int(status == "armed"),
                            status=ScheduleStatus(status), last_fired_at=NOW, updated_at=NOW,
                            transcript_path=str(self.target), spawned_task_ids=ROOTS[:2],
                            end_reason=(detail or {}).get("end_reason"), session_id=None,
                            error="recurrence_no_candidate" if status == "failed" else None)))
                        self.roots(ROOTS[1:2], ["Report"])
                        self.delivered(ROOTS[1:2])
                        expected = [("worker", action, detail)] if action else []
                        self.assertEqual(self.audits(), expected + [
                            ("worker", "schedule_spawned", dict(spawned_task_ids=ROOTS[1:2])),
                            ("worker", "schedule_completed", dict(spawned_task_ids=ROOTS[1:2], summary="Dispatch A"))])
                        self.transcript(ROOTS[:2], "Dispatch A", "fired" if wire == "completed" else wire)
                        await self.replay()
                        await self.cold(ROOTS[1:2])
                        if status == "armed":
                            Clock.at = next_at
                            self.assertTrue(self.db.schedules.claim_firing(SID, now=next_at))
                            put = self.state.queue._queue.put_nowait
                            def next_put(item: tuple) -> None:
                                self.check_release(item[1])
                                put(item)
                            with patch.object(self.state.queue._queue, "put_nowait", next_put):
                                self.assertEqual((await self.post())["spawned_task_ids"], ROOTS[2:])
                            self.assertEqual(self.attempts, ROOTS[1:])
                            self.assertEqual(self.record().spawned_task_ids, ROOTS)
                            self.assertEqual(self.record().fire_count, 3)
                            self.assertEqual(drain(self.state.queue), [("alpha", ROOTS[2], None)])

    async def test_S07_W03_owners(self) -> None:
        for wake in (False, True):
            for disposition in ("unsettled", "deferred", "unknown"):
                with self.subTest(wake=wake, disposition=disposition):
                    async with self.case(wake):
                        if wake:
                            self.db.work_hours.update(WID, status="pending")
                        owner = owner_for(self.db).reserve("wake" if wake else "schedule", self.key)
                        if wake:
                            self.db.work_hours.update(WID, status="running")
                        if disposition != "unsettled":
                            owner.finish(deferred=disposition == "deferred", failed=disposition == "unknown")
                        before = self.observed()
                        await self.cold([], consumed=False)
                        with self.assertRaises(DeferredTeamMove):
                            await direct(self.org, self.state, wake)
                        self.assertEqual(self.observed(), before)
                        self.delivered([])

    async def test_S07_W05_shipping_caller(self) -> None:
        for wake in (False, True):
            with self.subTest(wake=wake):
                async with self.case(wake):
                    module = wake_runner if wake else schedule_runner
                    result = SimpleNamespace(success=False, error="timed out", token_usage=None,
                                             agent_session_id="agent-result", session_id="result")
                    with ExitStack() as stack:
                        for name in ("refresh_session_instructions", "materialize_workspace_skills",
                                     "validate_workspace_skills_integrity"):
                            stack.enter_context(patch.object(module, name, return_value=[]))
                        stack.enter_context(patch.object(module, "refresh_workspace_repos_async", AsyncMock(return_value={})))
                        executor = SimpleNamespace(run=lambda **kw: result)
                        args = dict(org_state=self.org, settings=self.org.orchestrator._settings,
                                    executor_factory=lambda *args: executor)
                        if wake:
                            self.db.work_hours.update(WID, status="pending")
                            await module._run_wake(work_hour_id=WID, **args)
                        else:
                            host = SimpleNamespace(probe=lambda: SimpleNamespace(backend="passthrough"),
                                                   run=lambda *a, **k: SimpleNamespace(payload=SimpleNamespace(payload=result)))
                            await module._run_schedule(schedule_id=SID, host_supervisor=host, **args)
                    self.assertEqual((self.record().status, self.record().error), ("timeout", "timed out"))
                    start = ("work_hour_started", None) if wake else ("schedule_fired", dict(kind="one_shot"))
                    self.assertEqual(self.audits(), [("worker", *start), ("worker",
                                      "work_hour_timeout" if wake else "schedule_timeout", dict(reason="timed out"))])

    def settle(self, record: Any, reason: str, *, fallback: bool = False, owner: Any = None) -> None:
        result = SimpleNamespace(success=reason == "no_callback", error=reason, token_usage=None,
                                 session_id="fallback", agent_session_id=None if fallback else "agent-result")
        if self.wake:
            wake_runner._settle_wake(self.org, record, result)
        else:
            schedule_runner._settle_schedule(self.org, record, result, owner=owner)

    async def test_S02_W05_callback_first(self) -> None:
        for wake, count in ((False, 1), (True, 3), (True, 1), (True, 0)):
            with self.subTest(wake=wake, count=count):
                async with self.case(wake):
                    if wake and count < 3:
                        abort(self.db, "tasks", f"NEW.id='{ROOTS[count]}'")
                    if wake:
                        self.db.work_hours.update(WID, status="pending")
                    producer = owner_for(self.db).reserve("wake" if wake else "schedule", self.key)
                    if wake:
                        self.db.work_hours.update(WID, status="running")
                    self.assertTrue(producer.owner_live)
                    initial = self.record()
                    # A persisted post-callback shape with an actual reply. The tail
                    # receives the original row that the runner retained at entry.
                    response = await direct(self.org, self.state, wake)
                    self.assertEqual(response["spawned_task_ids"], ROOTS[:count])
                    self.delivered(ROOTS[:count])
                    before = self.observed()
                    Clock.at += DAY
                    for reason in RESULTS:
                        await asyncio.to_thread(self.settle, initial, reason, owner=producer)
                        self.assertEqual(before, self.observed(), reason)
                    producer.finish()
                    await self.cold(ROOTS[:count])

    async def test_S02_S07_W05_tail_first(self) -> None:
        for wake in (False, True):
            for reason in (*RESULTS, "fallback") if wake else RESULTS:
                with self.subTest(wake=wake, result=reason):
                    async with self.case(wake):
                        initial = self.record()
                        fallback = reason == "fallback"
                        error = "no_callback" if fallback else reason
                        timeout = reason == "timed out"
                        route = work_hours if wake else schedules
                        admit = route.admit_async
                        committed = []

                        async def race(*args: Any) -> Snapshot:
                            approved = await admit(*args)
                            await asyncio.wait_for(asyncio.to_thread(self.settle, initial, error, fallback=fallback), 5)
                            committed.append(self.observed())
                            return approved

                        with patch.object(route, "admit_async", race):
                            response = await self.client.post(self.url, json=payload(wake))
                            self.assertEqual(response.status_code, 409)
                        self.assertEqual([self.observed()], committed)
                        status = "timeout" if timeout else "failed"
                        self.assertEqual(self.audits(), [("worker", ("work_hour_" if wake else "schedule_")+status,
                                                           dict(reason=error))])
                        changes = dict(error=error, status=status)
                        if wake:
                            changes["ended_at"] = NOW
                            if error == "no_callback":
                                changes["session_id"] = "fallback" if fallback else "agent-result"
                        else:
                            changes.update(active=0, updated_at=NOW)
                        self.assertEqual(self.record(), initial.model_copy(update=changes))
                        self.roots([], [])
                        self.delivered([])
                        self.assertFalse(saved(self.org.root))
                        self.settle(initial, "executor fault")
                        self.assertEqual([self.observed()], committed)
                        await self.cold([])

    async def test_S02_S07_renewal(self) -> None:
        from runtime.orchestrator import schedule_service

        for reason in (*RESULTS, "callback"):
            indefinite = reason == "executor fault"
            rule = WEEKLY if indefinite else DAILY
            due = DUE + (7 if indefinite else 1) * DAY
            with self.subTest(reason=reason):
                async with self.case(False, status="armed", rule=rule, history=True, expires_at=NOW):
                    service = schedule_service.ScheduleService(self.db)
                    queue = self.org.schedule_queue
                    update = self.db.schedules.update
                    ready, resume, renewed = threading.Event(), threading.Event(), threading.Event()
                    Clock.at = DUE

                    def pause(key: str, **fields: Any) -> None:
                        # Real renew passed its ARMED read. No writer is held here.
                        ready.set()
                        self.assertTrue(resume.wait(5))
                        update(key, **fields)

                    def renew() -> ScheduleRecord:
                        try:
                            return service.renew(SID, "worker", indefinite=indefinite)
                        finally:
                            renewed.set()

                    def run(*args: Any, **kwargs: Any) -> SimpleNamespace:
                        # The shipping runner has already captured the claimed row.
                        self.assertEqual(self.record(), first)
                        resume.set()
                        self.assertTrue(renewed.wait(5))
                        result = SimpleNamespace(success=reason == "no_callback", error=reason,
                                                 token_usage=None, session_id="executor-result")
                        return SimpleNamespace(payload=SimpleNamespace(payload=result))

                    with ExitStack() as stack:
                        stack.enter_context(patch.object(schedule_service, "_now", return_value=NOW))
                        stack.enter_context(patch.object(self.db.schedules, "update", pause))
                        writer = asyncio.create_task(asyncio.to_thread(renew))
                        try:
                            self.assertTrue(await asyncio.to_thread(ready.wait, 5))
                            self.assertEqual(schedule_due_schedules(org=self.org, now=DUE), 1)
                            job = await asyncio.wait_for(queue.get(), 5)
                            self.assertEqual(job, ScheduleJob("alpha", SID))
                            first = self.record()
                            self.assertEqual((first.status, first.expires_at), ("firing", NOW))
                            Clock.at = NOW
                            if reason == "callback":
                                resume.set()
                            else:
                                for name in ("refresh_session_instructions", "materialize_workspace_skills",
                                             "validate_workspace_skills_integrity"):
                                    stack.enter_context(patch.object(schedule_runner, name, return_value=[]))
                                stack.enter_context(patch.object(schedule_runner, "refresh_workspace_repos_async",
                                                                 AsyncMock(return_value={})))
                                host = SimpleNamespace(probe=lambda: SimpleNamespace(backend="passthrough"), run=run)
                                await schedule_runner.run_schedule(
                                    org_state=self.org, schedule_id=SID, settings=self.org.orchestrator._settings,
                                    executor_factory=lambda *a: SimpleNamespace(), host_supervisor=host)
                        finally:
                            resume.set()
                            current = await writer
                    queue.release(job)
                    expiry = NOW if indefinite else NOW + 90 * DAY
                    self.assertEqual(current, first.model_copy(update=dict(
                        updated_at=NOW, expires_at=expiry, indefinite=int(indefinite))))
                    if reason == "callback":
                        self.assertEqual((await self.post())["spawned_task_ids"], ROOTS[1:2])
                        before = self.observed()
                        self.settle(first, "timed out")
                        self.assertEqual(self.observed(), before)
                        self.delivered(ROOTS[1:2])
                        continue
                    self.assertEqual(self.record(), current.model_copy(update=dict(
                        status="armed", fire_at=due, error=reason)), "renewal stranded or expired this firing")
                    action = "schedule_timeout" if reason == "timed out" else "schedule_failed"
                    audits = self.audits()
                    self.assertEqual([a[1] for a in audits], [
                        "schedule_claimed", "producer_move_lifecycle", "schedule_fired", "schedule_preparation",
                        "schedule_renewed", action, "producer_move_lifecycle"])
                    self.assertEqual(audits[-2], ("worker", action, dict(reason=reason)))
                    self.assertFalse(audits[1][2]["producer_settled"])
                    self.assertTrue(audits[-1][2]["producer_settled"])
                    self.assertEqual(audits[1][2]["occurrence_id"], audits[-1][2]["occurrence_id"])
                    self.assertFalse(saved(self.org.root))
                    self.delivered([])
                    await self.replay()
                    Clock.at = due
                    self.assertEqual(schedule_due_schedules(org=self.org, now=due), 1)
                    self.assertEqual(await asyncio.wait_for(queue.get(), 5), job)
                    queue.release(job)
                    self.assertEqual((self.record().status, self.record().fire_count), ("firing", first.fire_count))
                    before = self.observed()
                    self.settle(first, reason)
                    self.assertEqual(self.observed(), before)
                    self.assertEqual((await self.post())["spawned_task_ids"], ROOTS[1:2])
                    self.delivered(ROOTS[1:2])

    async def test_S02_S07_owner_change(self) -> None:
        async with self.case(False):
            first = self.record()
            owner = owner_for(self.db).reserve("schedule", SID)
            try:
                before = self.observed()
                self.settle(first, "no_callback")
                self.assertEqual(self.observed(), before, "old tail settled a new producer's firing")
            finally:
                owner.finish()

    async def test_S02_S07_failed_repeat(self) -> None:
        for rule in (WEEKLY, DAILY):
            for label in ("later", "expired", "missing", "until"):
                if rule == WEEKLY and label == "until":
                    continue
                with self.subTest(rule=rule, label=label):
                    actual = rule | dict(until="2026-01-05") if label == "until" else rule
                    async with self.case(False, rule=actual, history=True,
                                         expires_at=NOW if label in ("expired", "until") else None):
                        first = self.record()
                        due = DUE + (7 if rule == WEEKLY else 1)*DAY
                        with ExitStack() as stack:
                            if label == "missing":
                                stack.enter_context(patch.object(schedule_runner, "next_schedule_occurrence", return_value=None))
                            if label == "later":
                                admit = schedules.admit_async
                                settled = []

                                def advance() -> None:
                                    self.settle(first, "executor fault")
                                    settled.append(self.record())
                                    Clock.at = due
                                    self.assertTrue(self.db.schedules.claim_firing(SID, now=due))

                                async def supersede(*args: Any) -> Snapshot:
                                    approved = await admit(*args)
                                    await asyncio.wait_for(asyncio.to_thread(advance), 5)
                                    return approved

                                with patch.object(schedules, "admit_async", supersede):
                                    with self.assertRaises(HTTPException) as stale:
                                        await direct(self.org, self.state, False)
                                self.assertEqual(stale.exception.status_code, 409)
                                self.assertEqual(self.record().fire_count, first.fire_count)
                                self.assertEqual(self.record().fire_at, due)
                                self.assertEqual(self.record().status, "firing")
                                failed, = settled
                            else:
                                self.settle(first, "executor fault")
                                failed = self.record()
                        status = dict(later="armed", expired="expired", missing="failed", until="fired")[label]
                        self.assertEqual(failed, first.model_copy(update=dict(
                            status=status, active=int(label == "later"), fire_at=due if label == "later" else DUE,
                            error="recurrence_no_candidate" if label == "missing" else "executor fault",
                            updated_at=NOW, end_reason="date_ended" if label == "until" else None)))
                        self.assertEqual(self.audits(), [("worker", "schedule_failed", dict(reason="executor fault"))])
                        self.assertFalse(saved(self.org.root))
                        if label == "later":
                            before = self.observed()
                            self.settle(first, "timed out")
                            self.assertEqual(self.observed(), before, "stale tail took later firing")
                            self.assertEqual((await self.post())["spawned_task_ids"], ROOTS[1:2])
                            self.assertEqual(self.record().fire_count, 2)
                            self.delivered(ROOTS[1:2])
                        else:
                            self.delivered([])
                        await self.cold(ROOTS[1:2] if label == "later" else [])

    async def test_S02_W01_native_contention(self) -> None:
        for wake, tail_first in ((False, False), (True, False), (False, True), (True, True)):
            with self.subTest(wake=wake, tail_first=tail_first):
                async with self.case(wake):
                    initial = self.record()
                    gate, lock = self.db._team_move_coordinator.gate, self.db._lock
                    go, ready, probed = threading.Event(), threading.Event(), threading.Event()
                    evidence, failures = [], []
                    get = (self.db.work_hours if wake else self.db.schedules).get
                    route = work_hours if wake else schedules
                    admit = route.admit_async
                    admitted = threading.Event()

                    async def after_admission(*args: Any) -> Snapshot:
                        snapshot_ = await admit(*args)
                        admitted.set()
                        if tail_first:
                            await asyncio.wait_for(asyncio.to_thread(self.settle, initial, "timed out"), 5)
                        return snapshot_

                    def rival() -> None:
                        try:
                            with closing(sqlite3.connect(self.db.path, timeout=0)) as other:
                                ready.set()
                                if not go.wait(5):
                                    return
                                for mutex in (gate, lock):
                                    acquired = mutex.acquire(False)
                                    if acquired:
                                        mutex.release()
                                    evidence.append(acquired)
                                try:
                                    other.execute("BEGIN IMMEDIATE").close()
                                except sqlite3.OperationalError as busy:
                                    evidence.append(busy.sqlite_errorcode)
                                else:
                                    other.rollback()
                                    evidence.append("uncontended")
                                probed.set()
                                self.assertTrue(gate.acquire(timeout=5))
                                try:
                                    evidence.append(get(self.key).status.value)
                                    if not tail_first:
                                        self.settle(initial, "timed out")
                                finally:
                                    gate.release()
                        except BaseException as e:
                            failures.append(e)
                            probed.set()

                    def inspect(key: str) -> Any:
                        row = get(key)
                        if admitted.is_set() and self.db.in_transaction and not go.is_set():
                            evidence.append((gate._is_owned(), lock._is_owned(), row.status.value))
                            go.set()
                            self.assertTrue(probed.wait(5))  # only nonblocking probes, never a rival commit
                        return row

                    thread = threading.Thread(target=rival)
                    thread.start()
                    try:
                        self.assertTrue(await asyncio.to_thread(ready.wait, 5))
                        with patch.object(get.__self__, "get", inspect), patch.object(route, "admit_async", after_admission):
                            if tail_first:
                                with self.assertRaises(HTTPException) as loser:
                                    await direct(self.org, self.state, wake)
                                self.assertEqual(loser.exception.status_code, 409)
                                self.assertEqual(loser.exception.detail["status"], "timeout")
                            else:
                                await direct(self.org, self.state, wake)
                    finally:
                        go.set()
                        await asyncio.to_thread(thread.join, 5)
                    self.assertFalse(thread.is_alive())
                    self.assertFalse(failures, failures)
                    final = "timeout" if tail_first else "completed" if wake else "fired"
                    self.assertEqual(evidence, [(True, True, "running" if wake else "firing"),
                                                False, False, sqlite3.SQLITE_BUSY, final])
                    self.assertEqual(self.record().status, final)
                    self.delivered([] if tail_first else ROOTS if wake else ROOTS[:1])
                    self.assertEqual(len(self.audits()), 1 if tail_first else 2 if wake else 3)

    async def test_W03_failed_outcome_abort(self) -> None:
        # The A/B savepoints are inside the source transaction, not acceptance.
        for count in (0, 1):
            for table in ("work_hours", "audit_log", "commit"):
                with self.subTest(count=count, fault=table):
                    async with self.case(True):
                        before = self.observed()
                        when = "NEW.action='work_hour_failed'" if table == "audit_log" else "1"
                        with self.watch(fault=table, when=when, partial=count) as writes:
                            with self.assertRaisesRegex(sqlite3.DatabaseError,
                                                        "not authorized" if table == "commit" else "synthetic write fault"):
                                await direct(self.org, self.state, True)
                        self.assertEqual(writes.count("tasks"), count + 1)
                        self.assertEqual(writes[-1], "commit denied" if table == "commit" else table)
                        self.assertEqual(writes.count("audit_log"), 0 if table == "work_hours" else count + 1)
                        self.assertFalse(self.db.in_transaction)
                        self.assertEqual(self.observed(), before)
                        self.delivered([])
                        if table == "commit":
                            self.assertEqual((await self.post())["spawned_task_ids"], ROOTS)
                            self.delivered(ROOTS)
                            await self.cold(ROOTS)
                        else:
                            await self.abandoned()

    @contextmanager
    def lost_destination(self, stages: list[bytes]) -> Iterator[list[bytes]]:
        attempts, errors = [], []
        replace = os.replace

        def lose(src: Any, dst: Any) -> None:
            if Path(dst).parent.name == ".pending":
                stages.append(Path(src).read_bytes())
            if Path(dst) == self.target:
                attempts.append(Path(src).read_bytes())
                replace(src, self.scratch / "lost")
                try:
                    replace(src, dst)
                except FileNotFoundError as exc:
                    errors.append(exc.errno)
                    raise
            replace(src, dst)

        with patch("os.replace", lose), self.assertLogs("runtime.daemon.scheduled_transcripts", "WARNING") as logs:
            yield attempts
        self.assertEqual(errors, [errno.ENOENT])
        self.assertEqual([r.getMessage() for r in logs.records],
                         [f"Scheduled transcript publication deferred for {self.key}"])
        self.assertFalse(self.target.exists())

    async def test_S03_S05_W04_framing(self) -> None:
        marker = "[REDACTED_ORG_SECRET]"
        for wake in (False, True):
            for phase in ("stage", "repair"):
                for value, expected in ((b"---", "Morning"), (b"ing\n", "Morn" + marker),
                                        (b"---\n\nMor", marker + "ning")):
                    with self.subTest(wake=wake, phase=phase, value=value):
                        async with self.case(wake, **({} if wake else dict(rule=DAILY, history=True))):
                            ids = ROOTS if wake else ROOTS[1:2]
                            stages = []
                            with self.masks(value if phase == "stage" else b"absent"), self.lost_destination(stages) as writes:
                                reply = await self.post(summary="Morning")
                            self.assertEqual(reply, {("work_hour_id" if wake else "schedule_id"): self.key,
                                                     "spawned_task_ids": ids, "status": "completed"})
                            self.delivered(ids)
                            pending, = (self.target.parent / ".pending").iterdir()
                            self.assertEqual(stages, [pending.read_bytes()])
                            self.assertEqual(pending.read_bytes().split(b"\n", 1)[1], writes[0])
                            with self.masks(value):
                                await self.cold(ids)
                            self.transcript(ROOTS if wake else ROOTS[:2], expected, "completed" if wake else "fired")
                            self.assertFalse(pending.exists())
                            if phase == "stage":
                                self.assertEqual(writes[0], self.target.read_bytes())

    async def test_S03_S05_W04_stable(self) -> None:
        marker = "[REDACTED_ORG_SECRET]"
        for wake, authored in ((False, False), (True, False), (False, True), (True, True)):
            with self.subTest(wake=wake, authored=authored):
                async with self.case(wake, **({} if wake else dict(rule=DAILY, history=True))):
                    ids = ROOTS if wake else ROOTS[1:2]
                    route = work_hours if wake else schedules
                    admit = route.admit_async

                    async def rotate(*args: Any) -> Snapshot:
                        admitted = await admit(*args)
                        stack.enter_context(self.masks(b"hide-old", b"_"))
                        return admitted

                    stages = []
                    summary = "hide-old • keep" + (" • " + marker if authored else "")
                    expected = marker + " • keep" + (f" • [REDACTED{marker}ORG{marker}SECRET]" if authored else "")
                    with ExitStack() as stack:
                        with patch.object(route, "admit_async", rotate), self.lost_destination(stages) as writes:
                            reply = await self.post(summary=summary)
                        self.assertEqual(reply["spawned_task_ids"], ids)
                        self.assertEqual(reply["status"], "completed")
                        self.delivered(ids)
                        pending, = (self.target.parent / ".pending").iterdir()
                        original = stages[0]
                        retained = [pending.read_bytes()]
                        committed = snapshot(self.db.path)
                        for _ in range(3):
                            with self.lost_destination(stages) as retry:
                                await _recover_startup_sources(self.state)
                            writes.extend(retry)
                            self.assertEqual(snapshot(self.db.path), committed)
                            self.assertEqual(drain(self.state.queue), [])
                            retained.append(pending.read_bytes())
                        await _recover_startup_sources(self.state)
                        self.assertFalse(pending.exists())
                        self.assertEqual(retained, [original] * 4)
                        self.assertEqual(stages, [original])
                        self.transcript(ROOTS if wake else ROOTS[:2], expected, "completed" if wake else "fired")
                        safe = self.target.read_bytes()
                        self.assertEqual(writes, [safe] * 4)
                        self.assertEqual(original.split(b"\n", 1)[1], safe)
                        self.assertEqual(snapshot(self.db.path), committed)
                        self.assertEqual(drain(self.state.queue), [])
                    await self.cold(ids)
                    self.reopen()
                    await _recover_startup_sources(self.state)
                    self.assertEqual(self.target.read_bytes(), safe)
                    self.assertEqual(snapshot(self.db.path), committed)
                    self.assertEqual(drain(self.state.queue), [])
                    await self.replay()

    async def test_S03_S05_W04_unavailable(self) -> None:
        from runtime.org_secrets.output import publish_snapshot

        for wake in (False, True):
            for fault in ("stage", "publish", "repair"):
                with self.subTest(wake=wake, fault=fault):
                    async with self.case(wake, **({} if wake else dict(rule=DAILY, history=True))):
                        ids = ROOTS if wake else ROOTS[1:2]
                        summary = "hide-old • keep • hide-new"
                        root = self.org.root.resolve()
                        store = store_for(root)
                        route = work_hours if wake else schedules
                        admit, replace = route.admit_async, os.replace
                        self.target.parent.mkdir(exist_ok=True)
                        self.target.write_bytes(b"older\n")
                        before = self.observed()
                        staged, errors = [], []

                        def snapshot_now() -> Snapshot:
                            if fault == "stage":
                                raise SecretError("store_unavailable", 503)
                            current = Snapshot(3, "available", (match,))
                            publish_snapshot(root, current)
                            return current

                        async def rotate(*args: Any) -> Snapshot:
                            admitted = await admit(*args)
                            stack.enter_context(patch.object(store, "content_snapshot", snapshot_now))
                            return admitted

                        def install(src: Any, dst: Any) -> None:
                            if Path(dst) == self.target and fault == "repair":
                                # Remove the temporary name before the real destination syscall.
                                replace(src, self.scratch / "lost")
                                try:
                                    replace(src, dst)
                                except FileNotFoundError as exc:
                                    errors.append(exc.errno)
                                    raise
                            replace(src, dst)
                            if Path(dst).parent.name == ".pending":
                                staged.append(Path(dst).read_bytes())
                                if fault == "publish":
                                    publish_snapshot(root, Snapshot(4, "store_unavailable", ()))

                        match = b"hide-old"
                        with ExitStack() as stack:
                            stack.enter_context(patch.object(route, "admit_async", rotate))
                            stack.enter_context(patch("os.replace", install))
                            if fault == "stage":
                                response = await self.client.post(self.url, json=payload(wake, summary))
                                self.assertEqual(response.status_code, 503)
                                self.assertEqual(response.headers["cache-control"], "no-store")
                                self.assertEqual(response.json()["detail"]["code"], "store_unavailable")
                                self.assertNotIn("hide-old", response.text)
                                self.assertEqual(self.observed(), before)
                                self.assertEqual(staged, [])
                                self.delivered([])
                                continue
                            with self.assertLogs("runtime.daemon.scheduled_transcripts", "WARNING") as logs:
                                reply = await self.post(summary=summary)
                        self.assertEqual(reply, {("work_hour_id" if wake else "schedule_id"): self.key,
                                                 "spawned_task_ids": ids, "status": "completed"})
                        self.assertEqual(errors, [errno.ENOENT] if fault == "repair" else [])
                        self.assertEqual([r.getMessage() for r in logs.records],
                                         [f"Scheduled transcript publication deferred for {self.key}"])
                        self.delivered(ids)
                        original, = staged
                        self.assertNotIn(match, original)
                        self.assertIn(b"[REDACTED_ORG_SECRET]", original)
                        self.assertIn(b"keep", original)
                        pending, = (self.target.parent / ".pending").iterdir()
                        self.assertEqual(pending.read_bytes(), original)
                        self.assertEqual(self.target.read_bytes(), b"older\n")
                        committed = self.observed()
                        with patch.object(store, "content_snapshot", side_effect=SecretError("store_unavailable", 503)):
                            with self.assertLogs("runtime.daemon.scheduled_transcripts", "WARNING") as deferred:
                                await _recover_startup_sources(self.state)
                        self.assertEqual([r.getMessage() for r in deferred.records],
                                         [f"Scheduled transcript publication deferred for {self.key}"])
                        self.assertEqual(self.observed(), committed, "unavailable refresh consumed the masked winner")
                        match = b"hide-new"
                        with patch.object(store, "content_snapshot", snapshot_now):
                            await self.cold(ids)
                        self.transcript(ROOTS if wake else ROOTS[:2],
                                        "[REDACTED_ORG_SECRET] • keep • [REDACTED_ORG_SECRET]",
                                        "completed" if wake else "fired")
                        self.assertFalse(pending.exists())

    async def test_S03_S05_W04_protection(self) -> None:
        from runtime.org_secrets.output import publish_snapshot

        for wake in (False, True):
            for change in ("rotate", "length", "bytes", "later"):
                if wake and change == "later":
                    continue
                with self.subTest(wake=wake, change=change):
                    async with self.case(wake, **({} if wake else dict(rule=DAILY))):
                        ids = ROOTS if wake else ROOTS[:1]
                        summary = "hide-old • keep • hide-new"
                        match = b"hide-old"
                        route = work_hours if wake else schedules
                        admit, replace = route.admit_async, os.replace
                        writes = []
                        store = store_for(self.org.root)

                        def current() -> Snapshot:
                            snapshot_ = Snapshot(2, "available", (match, b"worker"))
                            publish_snapshot(self.org.root.resolve(), snapshot_)
                            return snapshot_

                        async def rotate(*args: Any) -> Snapshot:
                            admitted = await admit(*args)
                            stack.enter_context(patch.object(store, "content_snapshot", current))
                            return admitted

                        def unavailable(src: Any, dst: Any) -> None:
                            writes.append(Path(src).read_bytes())
                            if Path(dst) == self.target:
                                raise OSError("destination unavailable")
                            replace(src, dst)

                        with ExitStack() as stack:
                            stack.enter_context(patch.object(route, "admit_async", rotate))
                            stack.enter_context(patch("os.replace", unavailable))
                            reply = await direct(self.org, self.state, wake, summary=summary)
                        self.assertEqual(reply["spawned_task_ids"], ids)
                        self.assertEqual(reply["status"], "completed")
                        self.delivered(ids)
                        self.assertFalse(self.target.exists())
                        pending, = (self.target.parent / ".pending").iterdir()
                        staged = pending.read_bytes()
                        self.assertGreaterEqual(len(writes), 2)
                        for raw in (*writes, staged):
                            self.assertNotIn(match, raw)
                            self.assertIn(b"[REDACTED_ORG_SECRET]", raw)
                            self.assertIn(b"keep", raw)
                        metadata, data = staged.split(b"\n", 1)
                        if change == "later":
                            Clock.at += DAY
                            self.assertTrue(self.db.schedules.claim_firing(SID, now=Clock.at))
                            self.assertEqual((await self.post(summary="Later"))["spawned_task_ids"], ROOTS[1:2])
                            self.assertEqual(drain(self.state.queue), [("alpha", ROOTS[1], None)])
                            self.assertEqual(self.attempts, ROOTS[:2])
                            self.transcript(ROOTS[:2], "Later", "fired")
                            newer = self.target.read_bytes()
                            await self.cold(ROOTS[:2])
                            self.assertEqual(self.target.read_bytes(), newer)
                            continue
                        if change == "length":
                            pending.write_bytes(metadata.split()[0] + b" " + str(len(data)).encode() + b"\n" + data)
                        if change == "bytes":
                            pending.write_bytes(staged.replace(b"keep", b"fake"))
                        match = b"hide-new"
                        with patch.object(store, "content_snapshot", current):
                            await self.cold(ids)
                        if change == "rotate":
                            self.transcript(ids, "[REDACTED_ORG_SECRET] • keep • [REDACTED_ORG_SECRET]",
                                            "completed" if wake else "fired")
                        else:
                            self.assertFalse(self.target.exists(), "mismatched repair input was published")

    async def interrupt(self, wake: bool, count: int, cut: str) -> None:
        async with self.case(wake):
            initial = snapshot(self.db.path)
            if not wake:
                self.target.parent.mkdir(exist_ok=True)
                self.target.write_bytes(b"previous\n")
            original = self.target.read_bytes() if self.target.exists() else None
            output = self.scratch / "cut"
            output.mkdir()
            result = await asyncio.to_thread(
                subprocess.run, [sys.executable, "-B", "-c",
                    "from scripts.scheduled_spawn_cases import crash; crash()",
                    str(self.org.root), str(output), str(int(wake)), str(count), cut],
                capture_output=True, timeout=20)
            self.assertEqual(result.returncode, 73, result.stderr[-1200:])
            before_commit = cut in ("insert", "before")
            ids = [] if before_commit else ROOTS[:count]
            delivered = ids[:1] if cut == "first" else ids if cut == "last" else []
            frozen = json.loads((output / "effects").read_text())
            self.assertEqual(frozen, dict(cut=cut, attempts=delivered,
                                          puts=[["alpha", i, None] for i in delivered]))
            self.assertEqual(snapshot(output / "reader.db"), snapshot(self.db.path))
            self.assertEqual(saved(output), saved(self.org.root))
            staged = list((self.target.parent / ".pending").glob(f"{self.key}.*"))
            if cut in ("before", "committed") and (not wake or count == 3):
                self.assertEqual(len(staged), 1)
            if cut in ("insert", "before", "committed"):
                self.assertEqual(self.target.read_bytes() if self.target.exists() else None, original)
            if before_commit:
                self.assertEqual(snapshot(self.db.path), initial)
                # Retry on the independently captured DB. Leave original paths
                # and abandoned staging untouched for recovery-first comparison.
                retry = output / "orgs" / "alpha"
                for folder in ("org", "workspaces"):
                    shutil.copytree(self.org.root / folder, retry / folder)
                shutil.copyfile(output / "reader.db", retry / "happyranch.db")
                other = OrgState.load(slug="alpha", root=retry, settings=self.org.settings)
                other.bind_authority_v2_owner()
                state = SimpleNamespace(is_idle=False, get_org=lambda slug: other)
                bind(other, state)
                try:
                    route = work_hours if wake else schedules
                    # Use the shipping enqueue rather than the parent fixture's
                    # observer, which is bound to a different org and queue.
                    from runtime.daemon.runner import enqueue_task
                    with patch.object(route, "enqueue_task", enqueue_task):
                        reply = await direct(other, state, wake)
                        with self.assertRaises(HTTPException) as clash:
                            await direct(other, state, wake)
                    self.assertEqual(clash.exception.status_code, 409)
                    self.assertEqual(reply["spawned_task_ids"], ROOTS if wake else ROOTS[:1])
                    self.assertEqual(drain(state.queue), [("alpha", i, None) for i in reply["spawned_task_ids"]])
                finally:
                    other.close()
                await self.abandoned()
                self.assertEqual(self.target.read_bytes() if self.target.exists() else None, original)
                self.assertFalse(saved(self.org.root).keys() - {str(self.target.relative_to(self.org.root))})
                return
            self.roots(ids, list("ABC"[:count]) if wake else ["Report"])
            self.assertEqual(self.record().spawned_task_ids, ids)
            if wake and count < 3:
                row = self.record()
                self.assertEqual((row.status, row.spawned_task_count, row.ended_at, row.summary, row.session_id,
                                  row.error, row.transcript_path),
                                 ("failed", count, NOW, "Morning", "prior", "partial_spawn: synthetic write fault", None))
                self.assertFalse(saved(self.org.root))
                actions = (["work_hour_spawned"] if ids else []) + ["work_hour_failed"]
            else:
                self.assertEqual(self.record().status, "completed" if wake else "fired")
                actions = (["work_hour_spawned", "work_hour_completed"] if wake else
                           ["schedule_fired", "schedule_spawned", "schedule_completed"])
                if cut != "committed":
                    self.transcript(ids, "Morning" if wake else "Dispatch A", "completed" if wake else "fired")
            self.assertEqual([action for _, action, _ in self.audits()], actions)
            await self.cold(ids)
            if not wake or count == 3:
                self.assertTrue(self.target.is_file(), "committed wake lost its transcript")
                self.transcript(ids, "Morning" if wake else "Dispatch A", "completed" if wake else "fired")
            else:
                self.assertFalse(saved(self.org.root))

    async def test_S04_W03_loss(self) -> None:
        for wake in (False, True):
            for cut in ("insert", "before"):
                with self.subTest(wake=wake, cut=cut):
                    await self.interrupt(wake, 3 if wake else 1, cut)

    async def test_S05_W04_loss(self) -> None:
        for wake, count in ((False, 1), (True, 3), (True, 1), (True, 0)):
            cuts = ["committed"]
            if not wake or count == 3:
                cuts.extend(("published", "last"))
            if count == 3:
                cuts.append("first")
            for cut in cuts:
                with self.subTest(wake=wake, count=count, cut=cut):
                    await self.interrupt(wake, count, cut)


def crash() -> None:
    """Child of interrupt(). Exit immediately at the real write or side effect."""
    from runtime.config import Settings

    root, output = map(Path, sys.argv[1:3])
    wake, count, cut = bool(int(sys.argv[3])), int(sys.argv[4]), sys.argv[5]
    assert root == output.parent / "runtime" / "orgs" / "alpha"
    org = OrgState.load(slug="alpha", root=root, settings=Settings())
    org.bind_authority_v2_owner()
    db = org.db
    state = SimpleNamespace(is_idle=False, get_org=lambda slug: org)
    attempts, puts = [], []

    def stop() -> None:
        with closing(sqlite3.connect(db.path)) as reader, closing(sqlite3.connect(output / "reader.db")) as dest:
            reader.backup(dest)
        for name, data in saved(root).items():
            (output / name).parent.mkdir(parents=True, exist_ok=True)
            (output / name).write_bytes(data)
        (output / "effects").write_text(json.dumps(dict(cut=cut, attempts=attempts, puts=puts)))
        os._exit(73)

    async def invoke() -> None:
        bind(org, state)
        route = work_hours if wake else schedules
        commit = db.commit
        insert = db._insert_task_uncommitted
        enqueue = route.enqueue_task
        put = state.queue._queue.put_nowait

        def inserted(*args: Any, **kwargs: Any) -> None:
            insert(*args, **kwargs)
            if cut == "insert":
                stop()

        def commit_cut() -> None:
            assert db.in_transaction
            if cut == "before":
                stop()
            commit()
            if cut == "committed":
                stop()

        def attempt(state: Any, slug: str, tid: str) -> None:
            if cut == "published":
                stop()
            attempts.append(tid)
            enqueue(state, slug, tid)

        def actual(item: tuple) -> None:
            put(item)
            puts.append(item)
            if cut == "first" or (cut == "last" and len(puts) == count):
                stop()

        if wake and count < 3:
            abort(db, "tasks", f"NEW.id='{ROOTS[count]}'")
        with (patch.object(route, "datetime", Clock), patch.object(db, "_insert_task_uncommitted", inserted),
              patch.object(db, "commit", commit_cut), patch.object(route, "enqueue_task", attempt),
              patch.object(state.queue._queue, "put_nowait", actual)):
            await direct(org, state, wake)
        raise AssertionError("Requested interruption point was not reached")

    asyncio.run(invoke())
