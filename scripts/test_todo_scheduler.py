"""Standalone Todo selection/write checks against a private org, without a worker."""
from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from contextlib import contextmanager
from copy import deepcopy
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import tempfile
from threading import Event, Thread
import unittest
from unittest.mock import patch

from scripts.test_agent_retirement import fixture
from scripts.scheduled_spawn_cases import ScheduledSpawnTests
from runtime.daemon.schedule_queue import ScheduleJob, ScheduleQueue
from runtime.daemon.schedule_scheduler import schedule_due_schedules
from runtime.infrastructure import schedule_store
from runtime.models import ScheduleKind, ScheduleRecord, ScheduleStatus
from runtime.orchestrator import schedule_service
from runtime.orchestrator.producer_move import owner_for


SID = "SCHEDULE-001"
OPERATOR = "operator@alpha"
SECOND = timedelta(seconds=1)
CREATED = datetime(2026, 1, 4, 13, tzinfo=UTC)
F = datetime(2026, 1, 5, 12, tzinfo=UTC)
Q = F + SECOND
T = F + timedelta(seconds=121)
P = F.replace(hour=14)
G = F.replace(day=12)
X = datetime(2026, 4, 4, 12, 2, 1, tzinfo=UTC)
E = datetime(2026, 4, 4, 13, tzinfo=UTC)
WEEKLY = {"day": "mon", "time": "12:00", "tz": "UTC"}
DAILY = {"freq": "DAILY", "interval": 1, "time": "12:00", "tz": "UTC",
         "count": 2, "anchor_date": "2026-01-05"}
UNTIL = {k: v for k, v in DAILY.items() if k != "count"} | {"until": "2026-01-05"}


class TodoSchedulerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.org, _ = await self.enterAsyncContext(fixture(Path(tmp) / "todo"))
        self.db = self.org.db
        self.store = self.db.schedules
        self.service = schedule_service.ScheduleService(self.db)
        self.queue = self.org.schedule_queue
        self.assertIsInstance(self.queue, ScheduleQueue)
        self.assertEqual(self.queue.size, 0)
        self.assertIsNotNone(owner_for(self.db))
        self.clock = CREATED
        for module in (schedule_service, schedule_store):
            self.enterContext(patch.object(module, "_now", lambda: self.clock))
        self.watermark = self.last_audit()
        self.audits: list[tuple] = []
        self.jobs: list[ScheduleJob] = []

    def advance(self, at: datetime) -> None:
        self.assertGreaterEqual(at, self.clock)
        self.clock = at

    def last_audit(self) -> int:
        return self.db.execute("SELECT coalesce(max(id), 0) FROM audit_log").fetchone()[0]

    def create(self, rule: dict | None = None) -> None:
        kind = "one_shot" if rule is None else "weekly" if rule == WEEKLY else "recurring"
        native = kind == "recurring"
        self.service.create(
            agent_name="worker", team="retiring", kind=ScheduleKind(kind),
            fire_at=None if native else F, timezone="UTC",
            recurrence={k: v for k, v in rule.items() if k != "anchor_date"} if rule else None,
            start_date="2026-01-05" if native else None,
            normalized_brief="Report", source_instruction="Send report",
        )
        self.row = dict(
            id=SID, agent_name="worker", team="retiring", kind=kind, timezone="UTC",
            normalized_brief="Report", source_instruction="Send report",
            status="armed", active=1, fire_at=F.isoformat(), recurrence=rule,
            expires_at=E.isoformat() if rule else None, indefinite=0,
            spawned_task_ids=[], last_fired_at=None, fire_count=0, end_reason=None,
            session_id=None, error=None, transcript_path=None,
            created_at=CREATED.isoformat(), updated_at=CREATED.isoformat(),
        )
        payload = {"kind": kind, "normalized_brief": "Report"}
        if rule:
            payload["recurrence"] = rule
        self.written("schedule_created", payload)
        self.watermark = self.last_audit()
        self.audits.clear()

    def check_state(self, *, unchanged: bool = False) -> None:
        self.assertFalse(self.db.in_transaction)
        raw, = self.db.execute("SELECT * FROM schedules").fetchall()
        changes = self.db.execute("SELECT total_changes()").fetchone()[0]
        if unchanged:
            self.assertEqual(dict(raw), self.snapshot)
            self.assertEqual(changes, self.changes)
        actual = dict(raw)
        for field in ("recurrence", "spawned_task_ids"):
            if actual[field] is not None:
                actual[field] = json.loads(actual[field])
        self.assertEqual(json.dumps(actual, sort_keys=True), json.dumps(self.row, sort_keys=True))
        self.assertEqual(self.db.execute("SELECT id FROM tasks").fetchall(), [])
        audits = []
        for a in self.db.execute(
            "SELECT * FROM audit_log WHERE id > ? ORDER BY id", (self.watermark,)
        ).fetchall():
            self.assertEqual(datetime.fromisoformat(a["timestamp"]).utcoffset(), timedelta(0))
            payload = None if a["payload"] is None else json.loads(a["payload"])
            if payload is None:
                self.assertIsNone(a["payload"])
            audits.append((a["task_id"], a["agent"], a["action"], payload))
        self.assertEqual(json.dumps(audits, sort_keys=True), json.dumps(self.audits, sort_keys=True))
        self.snapshot, self.changes = dict(raw), changes

    def written(self, action: str, payload: dict | None, *, actor: str = "worker",
                **fields: object) -> None:
        self.row.update(updated_at=self.clock.isoformat(), **fields)
        self.audits.append((SID, actor, action, payload))
        self.check_state()

    async def tick(self, cutoff: datetime, *, startup: bool = False, claim: bool = False,
                   skip_to: datetime | None = None, terminal: str | None = None,
                   write_at: datetime | None = None) -> None:
        self.advance(write_at or cutoff)
        before = asyncio.all_tasks()
        try:
            count = schedule_due_schedules(org=self.org, now=cutoff, startup=startup)
            puts = asyncio.all_tasks() - before
            if puts:
                await asyncio.wait_for(asyncio.gather(*puts), 5)
            self.assertIs(type(count), int)
            self.assertEqual(count, int(claim))
            self.assertEqual(len(puts), int(claim))
            self.assertEqual(self.queue.size, int(claim))
            if claim:
                self.jobs.append(await asyncio.wait_for(self.queue.get(), 5))
                self.assertEqual(self.jobs, [ScheduleJob(org_slug="alpha", schedule_id=SID)])
                # Retain queue ownership so redelivery on the next tick deduplicates.
            self.assertEqual(self.queue.size, 0)
            kind = {"kind": self.row["kind"]}
            if claim:
                self.written("schedule_claimed", dict(kind, fire_at=self.row["fire_at"]),
                             status="firing")
            elif skip_to:
                self.written("occurrence_missed", kind, fire_at=skip_to.isoformat())
            elif terminal == "expired":
                self.written("schedule_expired", kind, status="expired", active=0)
            elif terminal == "date_ended":
                self.written("schedule_fired", {"end_reason": "date_ended"},
                             status="fired", active=0, end_reason="date_ended")
            else:
                self.check_state(unchanged=True)
        finally:
            pending = asyncio.all_tasks() - before
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.wait_for(asyncio.gather(*pending, return_exceptions=True), 5)

    def unlocked(self) -> None:
        self.assertFalse(owner_for(self.db).move.gate._is_owned())
        self.assertFalse(self.db._lock._is_owned())
        self.assertFalse(self.db.in_transaction)

    @contextmanager
    def selected(self, cutoff: datetime, intervene: Callable[[], None]) -> Iterator[None]:
        """Hold the real detached selection until the other writer has committed."""
        original = self.store.list_due
        calls = 0

        def pause(now: datetime) -> list[ScheduleRecord]:
            nonlocal calls
            calls += 1
            self.assertEqual((calls, now), (1, cutoff))
            due = original(now)
            record, = due
            selected = {k: v.isoformat() if isinstance(v, datetime) else v
                        for k, v in record.model_dump().items()}
            self.assertEqual(selected, self.row)
            detached = deepcopy(due)
            self.unlocked()
            before = asyncio.all_tasks()
            with patch.object(self.store, "list_due", original):
                intervene()
            self.assertEqual(asyncio.all_tasks(), before)
            self.assertEqual(self.queue.size, 0)
            self.assertEqual(due, detached)
            return due

        with patch.object(self.store, "list_due", pause):
            yield
        self.assertEqual(calls, 1)

    async def race(self, cutoff: datetime, operation: Callable[[], ScheduleRecord],
                   audit: dict, *, staged: dict | None = None,
                   validate_at: datetime | None = None, skip_to: datetime | None = None) -> None:
        """Stage an edit before selection or start the service call just after it."""
        ready, release, abort = Event(), Event(), Event()
        result: Future[ScheduleRecord] = Future()
        update = self.store.update_if

        def validated(schedule_id: str, **kwargs: object) -> bool:
            assert staged is not None
            self.assertFalse(ready.is_set())
            self.assertEqual(schedule_id, SID)
            self.assertEqual(kwargs, dict(expected_status=ScheduleStatus.ARMED,
                                          expected_fields={"fire_at": F, "fire_count": 0},
                                          **staged))
            self.unlocked()
            ready.set()
            if not release.wait(5) or abort.is_set():
                raise AssertionError("staged edit was not released")
            return update(schedule_id, **kwargs)

        def manage() -> None:
            try:
                result.set_result(operation())
            except BaseException as exc:
                result.set_exception(exc)
                ready.set()

        helper = Thread(target=manage, daemon=True)

        def commit() -> None:
            if staged:
                release.set()
            else:
                helper.start()
            self.assertEqual(result.result(timeout=5).id, SID)
            self.written(actor=OPERATOR, **audit)
            if skip_to:
                self.advance(cutoff + SECOND)

        with patch.object(self.store, "update_if", validated if staged else update):
            try:
                if staged:
                    assert validate_at is not None
                    self.advance(validate_at)
                    helper.start()
                    self.assertTrue(ready.wait(5))
                    if result.done():
                        result.result()
                        self.fail("edit returned before selection")
                    self.check_state(unchanged=True)
                with self.selected(cutoff, commit):
                    await self.tick(cutoff, skip_to=skip_to)
            finally:
                abort.set()
                release.set()
                if helper.ident is not None:
                    helper.join(5)
                    self.assertFalse(helper.is_alive())
                    result.result(timeout=5)

    async def cancellation(self, rule: dict, cutoff: datetime, *reticks: datetime) -> None:
        self.create(rule)
        await self.race(cutoff, lambda: self.service.cancel(SID, OPERATOR),
                        dict(action="schedule_cancelled", payload=None, status="cancelled", active=0))
        for at in (cutoff, *reticks):
            await self.tick(at)

    async def test_1a_cancel_before_skip(self) -> None:
        await self.cancellation(WEEKLY, T, G, G + SECOND)

    async def test_1b_cancel_before_expiry(self) -> None:
        await self.cancellation(DAILY, X, datetime(2026, 4, 5, 12, 0, 1, tzinfo=UTC))

    async def postpone(self, at: datetime, replacement: datetime) -> None:
        self.create()
        await self.race(
            at, lambda: self.service.edit(SID, OPERATOR, fire_at=replacement),
            dict(action="schedule_edited", payload={"fields": ["fire_at"]},
                 fire_at=replacement.isoformat()),
            staged={"fire_at": Q} if replacement == Q else None, validate_at=F,
        )

    async def test_2_postpone(self) -> None:
        await self.postpone(F, P)
        await self.tick(P - SECOND)
        await self.tick(P, claim=True)
        await self.tick(P + SECOND)

    async def test_2_q_replacement_already_due(self) -> None:
        await self.postpone(Q, Q)
        await self.tick(Q, claim=True, write_at=Q + SECOND)
        await self.tick(Q + SECOND)

    async def test_3_startup_one_shot(self) -> None:
        self.create()
        await self.tick(T, startup=True, claim=True)
        await self.tick(T)
        await self.tick(T + SECOND)

    async def boundary(self, rule: dict) -> None:
        self.create(rule)
        at = F + timedelta(seconds=120)
        await self.tick(at, claim=True)
        await self.tick(at)

    async def test_4a_w_weekly_boundary(self) -> None:
        await self.boundary(WEEKLY)

    async def test_4a_n_native_boundary(self) -> None:
        await self.boundary(DAILY)

    async def skip_then_claim(self, at: datetime, following: datetime) -> None:
        await self.tick(at, skip_to=following)
        await self.tick(at)
        await self.tick(following, claim=True)
        await self.tick(following)

    async def test_4b_w_weekly_missed(self) -> None:
        self.create(WEEKLY)
        await self.skip_then_claim(T, G)

    async def test_4b_n_native_missed(self) -> None:
        self.create(DAILY)
        await self.skip_then_claim(T, F.replace(day=6))

    async def test_4c_skip_preserves_success_history(self) -> None:
        self.create(DAILY)
        self.advance(F + SECOND)
        self.store.update(SID, fire_at=F.replace(day=6), fire_count=1,
                          last_fired_at=F, spawned_task_ids=["TASK-901"])
        self.row.update(fire_at=F.replace(day=6).isoformat(), fire_count=1, last_fired_at=F.isoformat(),
                        spawned_task_ids=["TASK-901"], updated_at=Q.isoformat())
        self.check_state()
        await self.skip_then_claim(T.replace(day=20), F.replace(day=21))

    async def expiry(self, rule: dict) -> None:
        self.create(rule)
        await self.tick(X, terminal="expired")
        await self.tick(X)

    async def test_4d_w_weekly_expiry(self) -> None:
        await self.expiry(WEEKLY)

    async def test_4d_n_native_expiry(self) -> None:
        await self.expiry(DAILY)

    async def test_4e_natural_end(self) -> None:
        self.create(UNTIL)
        await self.tick(T, terminal="date_ended")
        await self.tick(T)

    async def renew(self, indefinite: bool) -> None:
        self.create(WEEKLY)
        expiry = E if indefinite else datetime(2026, 7, 3, 12, 2, 1, tzinfo=UTC)
        payload = dict(before={"expires_at": E.isoformat()}, after={"expires_at": expiry.isoformat()},
                       indefinite=indefinite, acting_agent=OPERATOR)
        await self.race(
            X, lambda: self.service.renew(SID, OPERATOR, indefinite=indefinite),
            dict(action="schedule_renewed", payload=payload,
                 expires_at=expiry.isoformat(), indefinite=int(indefinite)),
            skip_to=datetime(2026, 4, 6, 12, tzinfo=UTC),
        )
        await self.tick(X + SECOND)

    async def test_4f_renew(self) -> None:
        await self.renew(False)

    async def test_4f_i_indefinite(self) -> None:
        await self.renew(True)

    async def edit_rule(self, edit: dict, derived: datetime, skip_to: datetime | None) -> None:
        self.create(DAILY)
        rule = DAILY | edit
        payload = dict(fields=["fire_at", "recurrence"], before={"recurrence": DAILY},
                       after={"recurrence": rule})
        await self.race(
            T, lambda: self.service.edit(SID, OPERATOR, recurrence=edit),
            dict(action="schedule_edited", payload=payload, recurrence=rule, fire_at=derived.isoformat()),
            staged=dict(recurrence=rule, fire_at=F) if skip_to else None,
            validate_at=F - SECOND, skip_to=skip_to,
        )

    async def test_4g_rephased_time(self) -> None:
        await self.edit_rule({"time": "14:00"}, P, None)
        await self.tick(P, claim=True)
        await self.tick(P)

    async def test_4g_2_interval_same_occurrence(self) -> None:
        await self.edit_rule({"interval": 2}, F, F.replace(day=7))
        await self.tick(T + SECOND)

    async def test_4h_second_tick_replaces_miss(self) -> None:
        self.create(WEEKLY)
        earlier_cutoff = T

        def second_tick() -> None:
            count = schedule_due_schedules(org=self.org, now=earlier_cutoff)
            self.assertIs(type(count), int)
            self.assertEqual(count, 0)
            self.written("occurrence_missed", {"kind": "weekly"}, fire_at=G.isoformat())

        with self.selected(G, second_tick):
            await self.tick(G)
        await self.tick(G, claim=True, write_at=G + SECOND)
        await self.tick(G + SECOND)
