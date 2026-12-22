"""Single retained-job proof, terminal writer and notification owner."""
from __future__ import annotations

import json as _json
import logging
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from runtime.daemon.event_bus import job_topic
from runtime.infrastructure.task_pause_controls import PauseControlError
from runtime.models import JobRecord, JobStatus
from runtime.orchestrator.producer_move import owner_for
from runtime.orchestrator.team_move import DeferredTeamMove


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')


def _stop_disposition(org, job_id, *, signal_missed=False, retained_only=False):
    try:
        return _classify_job_stop(org, job_id, signal_missed=signal_missed, retained_only=retained_only)
    except HTTPException:
        raise
    except Exception as exc:
        logging.getLogger(__name__).exception('Job Stop ownership read unavailable')
        raise HTTPException(409, detail=dict(code='job_owner_unavailable', job_id=job_id,
            status=None, unavailable_code='job_registration_unavailable')) from exc


def _classify_job_stop(org, job_id, *, signal_missed=False, retained_only=False):
    from runtime.daemon.jobs_runner import _RUNNER_TASKS, _validate_registration
    record = org.db.get_job(job_id)
    if record is None:
        raise HTTPException(404, detail={'code': 'unknown_job', 'job_id': job_id})
    if record.status != JobStatus.RUNNING:
        raise HTTPException(409, detail={'code': 'not_running', 'status': record.status.value})
    try:
        admission = owner_for(org.db)
        pause = getattr(org.db, '_task_pause_store', None)
        if admission is not None and pause is None:
            raise PauseControlError('pause_control_unavailable')
        with org.db._lock:
            if pause is not None:
                root = pause.root_uncommitted(record.task_id)
                pause.row_uncommitted(root['id'])  # strict history; active Pause permits owned Stop
            if admission is not None:
                admission.history_uncommitted()
        r = _RUNNER_TASKS.get((org.db, job_id))
        if r is not None:
            if retained_only:
                # Native recovery never reads asyncio Task/Process state. Any
                # registration, including an uncertain tail, owns this row.
                raise DeferredTeamMove('job_registration_unavailable')
            if r.org_slug != org.slug:
                raise DeferredTeamMove('job_registration_unavailable')
            _validate_registration(r)
            if r.task.done():
                raise DeferredTeamMove('job_registration_unavailable')
            if r.process is not None and r.process.returncode is None and not signal_missed:
                return r
            code = ('job_liveness_unknown' if signal_missed and r.process is not None and r.process.returncode is None
                    else 'job_runner_finalizing' if r.process is not None else 'job_runner_pending')
        else:
            code = 'job_liveness_unknown'
            if admission is not None:
                with org.db._lock:
                    admission.check_job_uncommitted(record)
                    if ('job', job_id) in admission.live:
                        raise DeferredTeamMove('job_registration_unavailable')
                    retained = admission.deferred_jobs.get(job_id)
                    if retained is not None:
                        original = retained.owner
                        state = original.state
                        if (original.admission is not admission or original.admission.db is not org.db
                                or state.org_slug != org.slug or state.kind != 'job' or state.source_id != job_id
                                or (state.task_id, state.agent_id) != (record.task_id, record.agent_name)
                                or not state.deferred or not state.producer_settled or state.unknown
                                or admission.history_uncommitted().get(('job', job_id, state.occurrence_id)) != state):
                            raise DeferredTeamMove('job_registration_unavailable')
                        code = 'job_runner_pending'
    except (DeferredTeamMove, PauseControlError) as exc:
        winner = org.db.get_job(job_id)
        if winner is not None and winner.status != JobStatus.RUNNING:
            raise HTTPException(409, detail={'code': 'not_running', 'status': winner.status.value}) from exc
        detail = dict(code='job_owner_unavailable', job_id=job_id,
                      status=winner.status.value if winner else None, unavailable_code=exc.code)
        if isinstance(exc, DeferredTeamMove) and exc.code in {'team_move_native_held', 'team_move_task_held'}:
            detail = dict(code='team_move_native_held', job_id=job_id, status=detail['status'], operation_id=exc.operation_id)
        raise HTTPException(409, detail=detail) from exc
    # A final fresh row read fences the classification too.
    winner = org.db.get_job(job_id)
    if winner is not None and winner.status != JobStatus.RUNNING:
        raise HTTPException(409, detail={'code': 'not_running', 'status': winner.status.value})
    raise HTTPException(409, detail={'code': code, 'job_id': job_id, 'status': 'running'})


def _retained_job_run_actor(db, record: JobRecord) -> tuple[int, str] | None:
    """Authenticate the fixed run initiator and its unique original start id."""
    actor = record.reviewed_by
    if actor not in (record.agent_name, 'founder'):
        return None
    try:
        stamps = [datetime.fromisoformat(value) for value in
                  (record.created_at, record.reviewed_at, record.started_at)]
        if any(stamp.utcoffset() is None for stamp in stamps) or not stamps[0] <= stamps[1] <= stamps[2]:
            return None
        # Task-scoped indexed history; a malformed start or multiple matching
        # starts is uncertainty, never authority to choose an actor.
        starts = db.fetch_all_readonly("""SELECT id,agent,action,payload FROM audit_log WHERE task_id=?
            AND action IN ('job_auto_started','job_run_started')
            AND CASE WHEN json_valid(payload) AND json_type(payload)='object'
                AND json_type(payload,'$.script_request_id')='text'
                THEN json_extract(payload,'$.script_request_id')=? ELSE 1 END
            LIMIT 2""", (record.task_id, record.id))
        if len(starts) != 1:
            return None
        start = starts[0]
        expected = dict(script_request_id=record.id, cwd_resolved=record.cwd_resolved,
                        timeout_seconds=record.max_runtime_seconds, interpreter=record.interpreter.value)
        if start['action'] == 'job_auto_started':
            if actor != record.agent_name:
                return None
            expected.update(agent=actor, persistent=record.persistent)
        else:
            if actor != 'founder':
                return None
            expected.update(reviewer=actor)
        payload = _json.loads(start['payload'])
        if (start['agent'] == actor and payload == expected
                and isinstance(payload['cwd_resolved'], str) and payload['cwd_resolved']
                and (payload['timeout_seconds'] is None or type(payload['timeout_seconds']) is int)
                and (start['action'] != 'job_auto_started' or type(payload['persistent']) is bool)):
            return start['id'], actor
    except (ValueError, TypeError, sqlite3.Error, RecursionError):
        pass
    return None


def _retained_job_death_proof(db: Any, home: Path, root: Path, record: JobRecord) -> dict | None:
    from runtime.daemon.job_death import prove_job_dead, prove_prior_boot_job_dead

    deadline = time.monotonic() + 2
    try:
        (root / 'jobs' / f'{record.id}.err.process.json').lstat()
    except FileNotFoundError:
        start = _retained_job_run_actor(db, record)
        if time.monotonic() >= deadline:
            return None  # Include the start lookup's lock wait and full fetch.
        return (prove_prior_boot_job_dead(db, root, record.id, start, deadline=deadline)
                if start is not None else None)
    except OSError:
        return None
    # Present, dangling, unreadable or malformed records never fall through.
    identity = prove_job_dead(home, root, record.id)
    return dict(source='process_record', identity=identity) if identity is not None else None


def _commit_retained_job(org: Any, record: JobRecord, identity: dict, *,
                         refusal: HTTPException, automatic: bool, attachment: tuple) -> str:
    from runtime.daemon.jobs_runner import _RUNNER_TASKS, _require_job_attachment
    db, slug, root, home = attachment
    store = db._task_pause_store
    reason = 'prior_boot_process_dead' if identity['source'] == 'audit_prior_boot' else 'orphaned_process_dead'

    def committed():
        from runtime.workflows.sequential_jobs import committed_job_drain
        committed_job_drain(org, record.task_id)

    # The existing root/DB terminal writer serializes against finalizers and
    # Pause. Unknown producer/journal/hold evidence is deliberately untouched.
    with store.writer(record.task_id, committed=None if automatic else committed):
        _require_job_attachment(db, slug)
        if org.db is not db or org.slug != slug or org.root != root:
            raise refusal
        try:
            _stop_disposition(org, record.id, retained_only=automatic)
        except HTTPException as current:
            if not isinstance(current.detail, dict) or current.detail.get('code') != 'job_liveness_unknown':
                raise
        else:
            raise refusal  # A newly registered owner keeps its existing path.
        if (db, record.id) in _RUNNER_TASKS or db.get_job(record.id) != record:
            raise refusal
        if automatic:
            admission = owner_for(db)
            task = db.get_task(record.task_id)
            if admission is not None:
                admission.check_uncommitted(agents=(record.agent_name,), teams=(task.team,))
        start = _retained_job_run_actor(db, record)
        if start is None:
            raise refusal
        # Final bounded synchronous proof is immediately adjacent to the CAS;
        # no await or saved success can cross the write boundary.
        if _retained_job_death_proof(db, home, root, record) != identity:
            raise refusal
        if automatic and not _automatic_leader_absent(identity):
            raise refusal
        if (db, record.id) in _RUNNER_TASKS:
            raise refusal
        if not db._transition_job_to_terminal_uncommitted(record.id, status=JobStatus.FAILED,
                exit_code=None, finished_at=_now_iso(), duration_ms=None,
                stdout_head=record.stdout_head, stderr_head=record.stderr_head,
                reason=reason):
            raise refusal  # A racing winner owns all terminal side effects.
        db.insert_audit_log_uncommitted(record.task_id, start[1], 'job_run_failed',
            dict(script_request_id=record.id, exit_code=None, duration_ms=None,
                 reason=reason))
    return reason


async def notify_settled_job(org: Any, job_id: str, reason: str, *, wake_waiters: bool = True) -> None:
    from runtime.daemon.jobs_runner import _require_job_attachment, fire_resume_check_for_job
    db, slug = org.db, org.slug
    logging.getLogger(__name__).warning(
        'Job %s failed: %s; exit_code unknown; no signal issued', job_id, reason)
    try:
        await org.event_bus.publish(job_topic(job_id), dict(kind='terminal', status='failed',
            exit_code=None, duration_ms=None, reason=reason))
    except Exception:
        logging.getLogger(__name__).exception('Committed job terminal hint unavailable')
    try:
        _require_job_attachment(db, slug)
        if wake_waiters and org.db is db:
            fire_resume_check_for_job(org, job_id)
    except Exception:
        logging.getLogger(__name__).exception('Committed job waiter notification unavailable')


def _automatic_leader_absent(proof: dict) -> bool:
    """Refuse-only sweep policy; neither replaces nor weakens death proof."""
    if proof['source'] != 'process_record':
        return True
    identity = proof['identity']
    try:
        with Path('/proc/sys/kernel/random/boot_id').open('rb') as stream:
            boot = stream.read(129).decode('ascii').strip()
        if len(boot) > 128 or str(uuid.UUID(boot)) != boot:
            return False
        if boot != identity['boot_id']:
            return True  # Earlier-boot identity, decided by the common proof.
        try:
            with (Path('/proc') / str(identity['pid']) / 'stat').open('rb') as stream:
                stream.read(1)
        except (FileNotFoundError, ProcessLookupError):
            return True
    except (OSError, ValueError):
        pass
    return False  # Occupied, unreadable and ambiguous are all vetoes.


def recover_dead_retained_job(org: Any, record: JobRecord, *, admission_deadline: float) -> str | None:
    """Native sweep caller: cheap checks, first proof, then common writer."""
    from runtime.daemon import jobs_runner
    from runtime.runtime import daemon_home

    db, slug, root, home = org.db, org.slug, org.root, daemon_home()
    attachment = db, slug, root, home
    store = getattr(db, '_task_pause_store', None)
    if store is None or jobs_runner._JOBS_SHUTTING_DOWN or not db._lock.acquire(blocking=False):
        return None
    try:
        jobs_runner._require_job_attachment(db, org.slug)
        if (db, record.id) in jobs_runner._RUNNER_TASKS or db.get_job(record.id) != record:
            return None
        root_id = store.root_uncommitted(record.task_id)['id']
    finally:
        db._lock.release()
    if time.monotonic() >= admission_deadline:
        return None
    proof = _retained_job_death_proof(db, home, root, record)
    if proof is None or not _automatic_leader_absent(proof):
        return None
    gate = store.gate(root_id)
    if not gate.acquire(blocking=False):
        return None
    try:
        if not db._lock.acquire(blocking=False):
            return None
        try:
            if jobs_runner._JOBS_SHUTTING_DOWN:
                return None
            refusal = HTTPException(409, detail={'code': 'job_liveness_unknown'})
            with jobs_runner._retained_job_registration_slot(db, record.id) as admitted:
                if not admitted:
                    return None
                reason = _commit_retained_job(org, record, proof, refusal=refusal, automatic=True, attachment=attachment)
            # The reservation itself blocks confirmation. Observe only after
            # removing it, still under the same root and DB locks.
            from runtime.workflows.sequential_jobs import committed_job_drain
            committed_job_drain(org, record.task_id)
            return reason
        finally:
            db._lock.release()
    except (HTTPException, DeferredTeamMove, PauseControlError):
        return None
    finally:
        gate.release()


async def stop_dead_retained_job(org: Any, record: JobRecord, *, refusal: HTTPException) -> dict:
    from runtime.daemon.jobs_runner import _RUNNER_TASKS
    from runtime.infrastructure.async_work import joined_thread
    from runtime.runtime import daemon_home

    db, slug, root, home = org.db, org.slug, org.root, daemon_home()
    attachment = db, slug, root, home
    if getattr(db, '_task_pause_store', None) is None or (db, record.id) in _RUNNER_TASKS:
        raise refusal
    identity = await joined_thread(_retained_job_death_proof, db, home, root, record)
    if identity is None:
        raise refusal
    reason = _commit_retained_job(org, record, identity, refusal=refusal, automatic=False, attachment=attachment)
    await notify_settled_job(org, record.id, reason)
    return {'ok': True, 'id': record.id}
