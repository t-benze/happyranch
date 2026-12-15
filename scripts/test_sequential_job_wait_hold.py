"""Closed-visit proof reads in the standalone, disposable SQLite venue."""
from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from runtime.infrastructure.workflow_schema import initialize_fresh_org_database
from runtime.workflows.sequential_business_hold import generic_hold_cause
from runtime.workflows.sequential_dispatch import _discover_result, _evidence
from runtime.workflows.sequential_history import _ReadBudget
from runtime.workflows.sequential_jobs import closed_wait
from runtime.workflows.sequential_run_validation import _generic_native_history
from scripts.workflow_storage_fixture import populate_sequential


@pytest.fixture
def closed_visit(tmp_path: Path) -> Iterator[tuple[sqlite3.Connection, dict, dict, int]]:
    db = initialize_fresh_org_database(tmp_path / "org.db", expected_org_slug="scratch")
    try:
        populate_sequential(db)
        conn = db._conn
        run = dict(conn.execute("SELECT * FROM workflow_seq_runs WHERE id='run'").fetchone())
        visit = dict(conn.execute("SELECT * FROM workflow_seq_visits WHERE id='visit'").fetchone())
        result_id = visit["result_id"]
        conn.execute("UPDATE tasks SET status='completed',current_session_id=?,completed_at=? WHERE id=?",
                     (visit["session_id"], "2026-12-08T00:00:00+00:00", visit["task_id"]))
        # As in S4A empty_summary_hold, the nullable confidence column is NULL.
        conn.execute("UPDATE task_results SET status='completed',output_summary='' WHERE id=?", (result_id,))
        common = dict(task_id=visit["task_id"], principal=visit["principal"], session_id=visit["session_id"])
        callback = dict(**common, result_id=result_id, status="completed",
                        carrier_digest=hashlib.sha256(b"").hexdigest())
        _evidence(conn, run["id"], visit["id"], "terminal", dict(
            format="workflow-sequential-terminal@1", invocation_id="synthetic-invocation", **common,
            classification="success", request=dict(org="scratch", logical_id=visit["task_id"],
                agent_id=visit["principal"], retry_attempt=0), handle_digest="1" * 64,
            receipt=dict(backend="linux-systemd-cgroup-v2", terminal_reason="success",
                         cleanup_status="clean", quiescent=True, survivors=[]), callback=callback))
        _evidence(conn, run["id"], visit["id"], "outer", dict(
            format="workflow-sequential-outer@1", invocation_id="synthetic-invocation", **common,
            callback=callback, positive=True, tracker_clear=True, native_phase="result_processing",
            close_removed=True, release_removed=True, release_owner="synthetic-invocation", execution_unknown=False))
        conn.commit()
        yield conn, run, visit, result_id
    finally:
        db.close()


def test_non_wait_null_confidence_retains_hold_proof(closed_visit: tuple) -> None:
    conn, run, visit, result_id = closed_visit
    assert tuple(conn.execute("SELECT confidence_score,waiting_on_job_ids FROM task_results WHERE id=?",
                              (result_id,)).fetchone()) == (None, None)
    before = tuple(conn.iterdump())
    assert closed_wait(conn, run, visit) is None
    cause, proof = generic_hold_cause(conn, run=run, visit=visit, compiled=None, budget=_ReadBudget())
    assert cause == "result_bad_shape"
    assert proof["kind"] == "settled" and proof["result_id"] == result_id
    stored = dict(conn.execute("SELECT kind,evidence_digest FROM workflow_seq_evidence "
                               "WHERE run_id=? AND kind IN ('terminal','outer')", (run["id"],)).fetchall())
    assert proof["terminal_digest"] == stored["terminal"]
    assert proof["outer_digest"] == stored["outer"]
    assert tuple(conn.iterdump()) == before


def test_real_wait_null_confidence_still_refused(closed_visit: tuple) -> None:
    conn, run, visit, result_id = closed_visit
    conn.execute("UPDATE task_results SET status='blocked',waiting_on_job_ids='[\"JOB-synthetic\"]' WHERE id=?",
                 (result_id,))
    conn.commit()
    before = tuple(conn.iterdump())
    with pytest.raises(ValueError, match="^sequential_carrier_identity_conflict$"):
        closed_wait(conn, run, visit)
    assert tuple(conn.iterdump()) == before


def test_non_wait_duplicate_results_still_refused(closed_visit: tuple) -> None:
    conn, run, visit, _ = closed_visit
    conn.execute("INSERT INTO task_results(task_id,agent,session_id,created_at) VALUES (?,?,?,?)",
                 (visit["task_id"], visit["principal"], visit["session_id"], "2026-12-08T00:00:00+00:00"))
    conn.commit()
    before = tuple(conn.iterdump())
    with pytest.raises(ValueError, match="^workflow_seq_job_wait_result_conflict$"):
        closed_wait(conn, run, visit)
    assert tuple(conn.iterdump()) == before


@pytest.fixture
def native_history(closed_visit: tuple, monkeypatch: pytest.MonkeyPatch) -> tuple:
    conn, run, visit, result_id = closed_visit
    # This storage fixture predates generic source wait sets. Isolate that
    # unrelated source gate; S4A exercises the complete genuine Held writer.
    monkeypatch.setattr("runtime.workflows.sequential_initiator.source_owner", lambda *_, **__: True)
    conn.execute("UPDATE tasks SET team='synthetic-team' WHERE id=?", (run["source_task_id"],))
    conn.execute("UPDATE tasks SET team='synthetic-team',task_type='subtask' WHERE id=?",
                 (run["carrier_task_id"],))
    conn.commit()
    evidence = [dict(row) for row in conn.execute(
        "SELECT * FROM workflow_seq_evidence WHERE run_id=? AND kind IN ('terminal','outer')", (run["id"],))]
    return conn, run, dict(visit, engine_version=2), result_id, evidence


def test_history_non_wait_null_confidence_retains_proofs(native_history: tuple) -> None:
    conn, run, visit, result_id, evidence = native_history
    assert tuple(conn.execute("SELECT confidence_score,waiting_on_job_ids FROM task_results WHERE id=?",
                              (result_id,)).fetchone()) == (None, None)
    before = tuple(conn.iterdump())
    conn.execute("BEGIN")
    _generic_native_history(conn, run, [visit], evidence, _ReadBudget(), set(), dict(team="synthetic-team"))
    assert tuple(conn.iterdump()) == before


def test_history_real_wait_null_confidence_still_refused(native_history: tuple) -> None:
    conn, run, visit, result_id, evidence = native_history
    conn.execute("UPDATE task_results SET status='blocked',waiting_on_job_ids='[\"JOB-synthetic\"]' WHERE id=?",
                 (result_id,))
    conn.commit()
    before = tuple(conn.iterdump())
    conn.execute("BEGIN")
    with pytest.raises(ValueError, match="^sequential_carrier_identity_conflict$"):
        _generic_native_history(conn, run, [visit], evidence, _ReadBudget(), set(), dict(team="synthetic-team"))
    assert tuple(conn.iterdump()) == before


def test_final_discovery_non_wait_null_confidence_still_refused(native_history: tuple) -> None:
    conn, _, visit, _, _ = native_history
    before = tuple(conn.iterdump())
    with pytest.raises(ValueError, match="^sequential_carrier_identity_conflict$"):
        _discover_result(conn, visit)
    assert tuple(conn.iterdump()) == before
