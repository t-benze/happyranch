"""#2034: scratch DB/spool proof publication, with only native I/O injected."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from scripts import test_thread_startup_release as support
from runtime.daemon.lifetime_lock import LockProof
from runtime.daemon.task_cleanup_recovery import TaskCleanupPublisher
from runtime.models import TaskRecord, TaskStatus


PROOF = LockProof(True, False, "earlier_lock_holders_gone", None)
BOUNDARY = "task_native_launch_boundary"


def start(c: Any, *, attempt: str = "d" * 32) -> None:
    c.db.insert_audit_log("TASK-stranded", "worker", BOUNDARY,
        {"kind": "started", "logical_owner": "e" * 64, "attempt_id": attempt,
         "invocation_id": "c" * 32, "session_id": "synthetic-session", "count": 0})


@pytest.mark.asyncio
async def test_large_history_clears_in_one_turn(tmp_path: Path) -> None:
    helper = support.TaskCleanupRecoveryTests()
    async with helper.scenario(tmp_path) as c:
        for ordinal in range(20000):
            c.db.insert_audit_log_uncommitted("TASK-historical", "worker", BOUNDARY,
                {"kind": "started", "logical_owner": "e" * 64, "attempt_id": f"{ordinal:032x}",
                 "invocation_id": f"{ordinal:032x}", "session_id": f"history-{ordinal}", "count": 0})
        c.db._conn.commit()
        assert c.db._conn.execute("SELECT COUNT(*) FROM audit_log WHERE action=?", (BOUNDARY,)).fetchone()[0] == 20001
        assert c.db._conn.execute("SELECT SUM(length(payload)) FROM audit_log WHERE action=?", (BOUNDARY,)).fetchone()[0] > 4 * 1024 * 1024
        c.recovery.bind_orgs(c.state, PROOF)
        # EXPLAIN the actual production queries with production indexes, no migration.
        for query, args, index in (
            ("SELECT id FROM tasks WHERE assigned_agent=? AND current_session_id=? LIMIT 2",
             ("worker", "synthetic-session"), "idx_cleanup_tasks_agent_created_id"),
            ("SELECT id,agent,task_id,CASE WHEN typeof(payload)='text' "
             "AND length(CAST(payload AS BLOB))<=16384 THEN payload END AS payload "
             "FROM audit_log INDEXED BY idx_audit_log_task_id WHERE task_id=? AND action=? AND id<=? ORDER BY id DESC LIMIT 129",
             ("TASK-stranded", BOUNDARY, 999999999), "idx_audit_log_task_id"),
        ):
            plan = [row[3] for row in c.db._conn.execute("EXPLAIN QUERY PLAN " + query, args)]
            print("QUERY PLAN", json.dumps(plan))
            assert any(index in detail for detail in plan)
        begin = time.monotonic()
        c.recovery.turn()
        first_turn = time.monotonic() - begin
        cleared = not c.path.exists()
        # Measure baseline completion with virtual clock advances, never sleep
        # through minutes of the original host backoff on this live host.
        turns, virtual_wait = 1, 0.0
        while c.path.exists() and turns < 32:
            due = c.recovery._due[c.record.record_id]
            virtual_wait += max(0.0, due - c.native.clock[0])
            c.native.clock[0] = max(c.native.clock[0], due)
            c.recovery.turn()
            turns += 1
        elapsed = time.monotonic() - begin
        print(f"TIMING boundaries=20001 first_turn_s={first_turn:.6f} "
              f"total_cpu_wall_s={elapsed:.6f} turns={turns} backoff_wait_s={virtual_wait:.1f}")
        assert cleared, "proven-dead owner must retire in the first recovery turn"
        assert first_turn < 5.0
        assert c.supervisor._residue.evaluate().admit
        assert len(helper.facts(c)) == 1
        assert c.db.get_task("TASK-stranded").status == TaskStatus.FAILED


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["later_attempt", "duplicate", "two_tasks", "after_cutoff",
                                    "row_bound", "bad_type", "bad_size", "bad_shape", "duplicate_key"])
async def test_refusal_preserves_admission_block(tmp_path: Path, case: str) -> None:
    helper = support.TaskCleanupRecoveryTests()
    async with helper.scenario(tmp_path, boundary=case not in ("after_cutoff", "row_bound")) as c:
        if case == "later_attempt":
            start(c, attempt="f" * 32)
        elif case == "duplicate" or case == "after_cutoff":
            start(c)
        elif case == "two_tasks":
            c.db.insert_task(TaskRecord(id="TASK-other", assigned_agent="worker", team="retiring",
                brief="Ambiguous synthetic session", status=TaskStatus.IN_PROGRESS,
                current_session_id="synthetic-session"))
        elif case == "row_bound":
            for _ in range(128):
                c.db.insert_audit_log_uncommitted("TASK-stranded", "worker", BOUNDARY, {"kind": "refused"})
            c.db._conn.commit()
            start(c)
        else:
            raw = {"bad_type": b"{}", "bad_size": " " * 16385, "bad_shape": "[]",
                   "duplicate_key": json.dumps({"kind": "started", "logical_owner": "e" * 64,
                       "attempt_id": "d" * 32, "invocation_id": "c" * 32,
                       "session_id": "synthetic-session", "count": 0}).replace(
                           '{"kind":', '{"kind":"started","kind":', 1)}[case]
            c.db._conn.execute("UPDATE audit_log SET payload=? WHERE action=?", (raw, BOUNDARY))
            c.db._conn.commit()
        if case != "after_cutoff":
            c.recovery.bind_orgs(c.state, PROOF)
        helper.drive(c)
        assert c.path.exists(), case
        assert not c.supervisor._residue.evaluate().admit, case
        assert not helper.facts(c), case
        assert c.db.get_task("TASK-stranded").status == TaskStatus.IN_PROGRESS


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["evidence_pending", "definitive_refusal", "host_wait", "host_unknown"])
async def test_retry_cadence(tmp_path: Path, state: str) -> None:
    helper = support.TaskCleanupRecoveryTests()
    async with helper.scenario(tmp_path) as c:
        initial = c.record.model_copy(update={"generation": c.record.generation + 1, "retry_index": 0})
        c.recovery.store.publish(initial, expected=c.record)
        c.record = initial
        if state == "definitive_refusal":
            start(c, attempt="f" * 32)
        elif state == "host_wait":
            c.native.error = ""
            c.native.terminal_at = float("inf")
        elif state == "host_unknown":
            c.native.error = "error"
        c.recovery.bind_orgs(c.state, PROOF)
        # Model failed startup cutoff capture through its actual publisher seam.
        with patch.object(TaskCleanupPublisher, "capture_boundary", side_effect=OSError("synthetic cutoff unavailable")):
            if state == "evidence_pending":
                c.recovery.bind_orgs(c.state, PROOF)
            delays = []
            for _ in range(8):
                before = c.native.clock[0]
                c.recovery.turn()
                due = c.recovery._due[c.record.record_id]
                delays.append(due - (c.native.clock[0] if state == "evidence_pending" else before))
                c.native.clock[0] = due
                assert c.path.exists()
                assert not c.supervisor._residue.evaluate().admit
                assert not helper.facts(c)
            print("RETRY", state, delays)
            if state == "evidence_pending":
                assert max(delays) <= 1.0 + 1e-9, delays
            else:
                assert delays[-1] == pytest.approx(60.0), delays
        if state == "evidence_pending":
            c.recovery.turn()
            assert not c.path.exists()
            assert c.supervisor._residue.evaluate().admit
