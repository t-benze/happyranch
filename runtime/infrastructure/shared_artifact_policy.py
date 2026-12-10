"""THR-417 founder activation and persisted preview evidence, never configuration."""
from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timedelta

from runtime.infrastructure.shared_artifact_service import SharedArtifactError, _date, _iso

PREDICATE_VERSION = 'THR-417-preview-v1'
LEGACY_DAYS = 180


def activation_record(conn: object) -> dict | None:
    row = conn.execute('SELECT * FROM shared_artifact_policy_activations WHERE id=1').fetchone()
    if row is None:
        return None
    result = dict(row)
    result['evidence'] = json.loads(result.pop('evidence_json'))
    return result


def rollout_refusal(conn: object, now: datetime) -> str | None:
    """One shared predicate for the three enforce entry points."""
    state = conn.execute('SELECT * FROM shared_artifact_org_state WHERE id=1').fetchone()
    try:
        elapsed = bool(state['rollout_started_at']) and now >= _date(state['rollout_started_at']) + timedelta(days=7)
    except SharedArtifactError:
        elapsed = False
    for ok, reason in ((elapsed, 'preview_seven_days_required'),
                       (activation_record(conn), 'legacy_policy_activation_required'),
                       (state['preview_acceptance'], 'preview_acceptance_required'),
                       (state['source_protection_verified'], 'source_protection_unverified')):
        if not ok:
            return reason
    return None


def preview_evidence(conn: object, now: datetime) -> dict:
    """Read receipts under the activation writer fence; uncertainty refuses all."""
    state = conn.execute('SELECT * FROM shared_artifact_org_state WHERE id=1').fetchone()
    started = state['rollout_started_at']
    failures: list[str] = []
    try:
        start = _date(started)
    except SharedArtifactError:
        start = None
    if start is None:
        failures.append('first_complete_preview_required')
    elif now < start + timedelta(days=7):
        failures.append('preview_seven_days_required')
    ids, windows = [], set()
    incomplete_count = 0
    reference_incomplete = False
    latest = None
    latest_id = None
    # Bound work and payload bytes. Exhaustion is an explicit refusal, never a
    # partial negative. The ordered id is the receipt publication order.
    deadline, byte_count = time.monotonic() + 30, 0
    for index, row in enumerate(conn.execute(
        "SELECT id,timestamp,payload FROM audit_log WHERE task_id='config:shared_artifacts' "
        "AND action='artifact_sweep_finished' ORDER BY id LIMIT 100001",
    )):
        byte_count += len((row['payload'] or '').encode('utf-8'))
        if index >= 100000 or byte_count > 32 * 1024 * 1024 or time.monotonic() >= deadline:
            failures.append('preview_evidence_budget_exhausted')
            break
        try:
            instant = _date(row['timestamp'])
            if start is not None and instant < start:
                continue
            payload = json.loads(row['payload'])
            if not isinstance(payload, dict):
                raise ValueError
            latest = (instant, payload)
            latest_id = row['id']
            reference_incomplete |= bool(payload.get('reference_incomplete'))
            incomplete_count += int(payload.get('outcome') != 'complete')
            if (payload.get('effective_mode') == 'preview' and payload.get('outcome') == 'complete'
                and not payload.get('reference_incomplete')):
                # Scheduler window_id is the UTC instant of local daily 04:00.
                window = payload.get('window_id')
                ids.append(row['id'])
                windows.add(_iso(_date(window)))
        except (ValueError, TypeError, SharedArtifactError):
            failures.append('preview_evidence_invalid')
            break
    if len(ids) < 7 or len(windows) < 7:
        failures.append('seven_complete_preview_windows_required')
    if reference_incomplete:
        failures.append('preview_reference_incomplete')
    if (latest is None or latest[1].get('outcome') != 'complete'
        or not now - timedelta(hours=48) <= latest[0] <= now):
        failures.append('latest_complete_preview_within_48h_required')
    return dict(predicate_version=PREDICATE_VERSION, rollout_started_at=started,
                receipt_count=len(ids), distinct_daily_windows=len(windows),
                first_receipt_audit_id=ids[0] if ids else None,
                last_receipt_audit_id=ids[-1] if ids else None,
                incomplete_receipt_count=incomplete_count,
                latest_receipt_audit_id=latest_id,
                latest_receipt_at=_iso(latest[0]) if latest else None,
                latest_q3_deferred=latest[1].get('q3_deferred', 0) if latest else 0,
                failures=list(dict.fromkeys(failures)), accepted=not failures)


def activate_legacy_policy(service: object, *, dry_run: bool = False) -> dict:
    """Caller has founder authority; one fenced, audited and immutable act."""
    db = service.db
    with db.shared_artifact_transaction() as conn:
        existing = activation_record(conn)
        if existing:
            return dict(dry_run=dry_run, already_activated=True, activation=existing,
                        **({'evidence':preview_evidence(conn, service.clock())} if dry_run else {}))
        now = service.clock()
        evidence = preview_evidence(conn, now)
        count, size = conn.execute(
            "SELECT COUNT(*),COALESCE(SUM(size_bytes),0) FROM shared_artifact_generations "
            "WHERE state='legacy_unclassified'",
        ).fetchone()
        result = dict(dry_run=dry_run, already_activated=False, activated_at=_iso(now),
                      expires_at=_iso(now + timedelta(days=LEGACY_DAYS)),
                      legacy_row_count=count, total_bytes=size, evidence=evidence)
        if dry_run:
            return result
        if not evidence['accepted']:
            raise SharedArtifactError(409, 'legacy_policy_activation_refused', **result)
        activation_id = str(uuid.uuid4())
        service._insert(conn, 'shared_artifact_policy_activations', dict(
            id=1, activation_id=activation_id, actor='founder', activated_at=_iso(now),
            legacy_row_count=count, total_bytes=size, evidence_json=json.dumps(evidence)))
        conn.execute("UPDATE shared_artifacts SET revision=revision+1 WHERE name IN "
                     "(SELECT name FROM shared_artifact_generations WHERE state='legacy_unclassified')")
        conn.execute("UPDATE shared_artifact_generations SET state='active',retention_class='legacy_grace',"
                     "owner_kind=NULL,owner=NULL,owner_agent_id=NULL,attribution_status='unowned',expires_at=? "
                     "WHERE state='legacy_unclassified'", (result['expires_at'],))
        conn.execute('UPDATE shared_artifact_org_state SET source_protection_verified=1,preview_acceptance=? WHERE id=1',
                     (activation_id,))
        db.insert_audit_log_uncommitted(task_id='config:shared_artifacts', agent='founder',
            action='artifact_legacy_policy_activated', payload={**result, 'activation_id':activation_id,
                'source':'manual', 'operation_id':activation_id, 'before_state':'legacy_unclassified',
                'after_state':'active', 'outcome':'committed'})
        return dict(result, activation=activation_record(conn))
