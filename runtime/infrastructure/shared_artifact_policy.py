"""THR-417 automatic cleanup transitions and persisted safety acceptance."""
from __future__ import annotations

import json
import time
import uuid
from contextlib import closing
from datetime import datetime, timedelta, timezone

from runtime.infrastructure.shared_artifact_service import DEFAULT_DAYS, SharedArtifactError, _date, _iso

PREDICATE_VERSION = 'THR-417-preview-v2'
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
    observed = conn.execute('SELECT automatic_cleanup FROM shared_artifact_cleanup_state WHERE id=1').fetchone()
    if not observed or not observed[0]:
        return 'automatic_cleanup_off'
    state = conn.execute('SELECT * FROM shared_artifact_org_state WHERE id=1').fetchone()
    activation = activation_record(conn)
    try:
        elapsed = bool(activation) and now >= _date(activation['activated_at']) + timedelta(days=7)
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
    activation = activation_record(conn)
    started = activation['activated_at'] if activation else None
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
    with closing(conn.execute(
        "SELECT id,timestamp,payload FROM audit_log WHERE task_id='config:shared_artifacts' "
        "AND action='artifact_sweep_finished' AND (julianday(timestamp)>=julianday(?) OR julianday(timestamp) IS NULL) ORDER BY id LIMIT 100001",
        (started,),
    )) as cursor:
        for index, row in enumerate(cursor):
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
                    window_time = _date(window)
                    if window_time <= instant <= now:
                        windows.add(window_time.date())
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


def _audit(db: object, action: str, actor: str, **payload: object) -> None:
    db.insert_audit_log_uncommitted(task_id='config:shared_artifacts', agent=actor,
                                   action=action, payload=payload)


def _first_on(db: object, conn: object, now: datetime, actor: str, source: str) -> str | None:
    service = getattr(db, '_shared_artifact_service', None)
    if service is None:
        return 'artifact_store_unavailable'
    if activation_record(conn):
        return
    # A preference write must remain usable even when first activation cannot
    # safely inventory the files. Roll back partial discoveries, retain the
    # preference, and defer activation (and its safety clock) until complete.
    conn.execute('SAVEPOINT artifact_first_on_inventory')
    try:
        service.reconcile_usage_uncommitted(conn)
    except SharedArtifactError:
        conn.execute('ROLLBACK TO artifact_first_on_inventory')
        return 'artifact_usage_unavailable'
    finally:
        conn.execute('RELEASE artifact_first_on_inventory')
    count, size = conn.execute("SELECT COUNT(*),COALESCE(SUM(size_bytes),0) "
                              "FROM shared_artifact_generations WHERE state='legacy_unclassified'").fetchone()
    activation_id = str(uuid.uuid4())
    expiry = _iso(now + timedelta(days=LEGACY_DAYS))
    conn.execute('INSERT INTO shared_artifact_policy_activations VALUES(1,?,?,?,?,?,?)',
                 (activation_id, actor, _iso(now), count, size,
                  json.dumps(dict(source=source, safety_acceptance='pending'))))
    conn.execute("UPDATE shared_artifacts SET revision=revision+1 WHERE name IN "
                 "(SELECT name FROM shared_artifact_generations WHERE state='legacy_unclassified')")
    conn.execute("UPDATE shared_artifact_generations SET state='active',retention_class='legacy_grace',"
                 "owner_kind=NULL,owner=NULL,owner_agent_id=NULL,attribution_status='unowned',expires_at=? "
                 "WHERE state='legacy_unclassified'", (expiry,))
    # Old preview receipts and flags cannot establish this new first-ON wait.
    conn.execute('UPDATE shared_artifact_org_state SET preview_acceptance=NULL,'
                 'source_protection_verified=0 WHERE id=1')
    _audit(db, 'artifact_legacy_policy_activated', actor, source=source,
           activation_id=activation_id, first_effective_on_at=_iso(now),
           legacy_row_count=count, total_bytes=size, expires_at=expiry)


def transition_uncommitted(db: object, conn: object, enabled: bool, now: datetime,
                           *, actor: str, source: str, config_file_value: str, previous_value: bool | None = None) -> str | None:
    """One writer fence owns observation, rebase, activation and audit."""
    if not conn.in_transaction:
        raise RuntimeError('artifact_cleanup_transition_requires_transaction')
    prior = conn.execute('SELECT automatic_cleanup,config_file_value FROM shared_artifact_cleanup_state WHERE id=1').fetchone()
    old = bool(prior[0]) if prior else None
    if old is enabled:
        if prior['config_file_value'] != config_file_value:
            conn.execute('UPDATE shared_artifact_cleanup_state SET config_file_value=? WHERE id=1', (config_file_value,))
        if enabled:
            return _first_on(db, conn, now, actor, source)
        return
    active_count = recovery_count = 0
    if enabled and old is False:
        deadline = _iso(now + timedelta(days=7))
        overdue = "(state IN ('active','pending-attribution') AND (julianday(expires_at)<=julianday(?) OR " \
            "(state='pending-attribution' AND expires_at IS NULL AND julianday(created_at)+?<=julianday(?))))"
        overdue_args = (_iso(now), DEFAULT_DAYS, _iso(now))
        # Revision changes invalidate any issued delete intent captured before OFF.
        conn.execute("UPDATE shared_artifacts SET revision=revision+1 WHERE name IN "
            f"(SELECT name FROM shared_artifact_generations WHERE {overdue} OR "
            "(state='recoverable' AND julianday(recoverable_until)<julianday(?)))", (*overdue_args,deadline))
        active_count = conn.execute("UPDATE shared_artifact_generations SET expires_at=? "
            f"WHERE {overdue}", (deadline,*overdue_args)).rowcount
        recovery_count = conn.execute("UPDATE shared_artifact_generations SET recoverable_until=? "
            "WHERE state='recoverable' AND julianday(recoverable_until)<julianday(?)",
            (deadline,deadline)).rowcount
        # Retire pre-pause issued intents only with positive matching bytes.
        # Missing/changed bytes retain custody and fail closed for recovery.
        service = getattr(db, '_shared_artifact_service', None)
        if service is not None:
            deadline_budget = time.monotonic()+30
            intents = conn.execute("SELECT o.* FROM shared_artifact_operations o "
                "JOIN shared_artifact_generations g ON g.name=o.name AND g.generation=o.generation "
                "WHERE o.operation='delete' AND o.phase='issued' AND g.state='recoverable' "
                "AND g.recoverable_until=? LIMIT 100001", (deadline,)).fetchall()
            if len(intents) > 100000:
                raise SharedArtifactError(503, 'artifact_cleanup_resume_incomplete')
            for intent in intents:
                try:
                    observed = service.identity(service.store.path_for(intent['name']),deadline=deadline_budget)
                    if observed == json.loads(intent['filesystem_identity']):
                        conn.execute("UPDATE shared_artifact_operations SET phase='aborted',failure='cleanup_resume_rebased',updated_at=? WHERE operation_id=?",
                                     (_iso(now),intent['operation_id']))
                except (OSError, ValueError, TypeError):
                    pass
        # A rebased recovery must get a new notice, even if its expiry is unchanged.
        conn.execute("DELETE FROM shared_artifact_notice_receipts WHERE notice_kind='expiry' "
            "AND EXISTS (SELECT 1 FROM shared_artifact_generations g WHERE "
            "g.name=shared_artifact_notice_receipts.name AND g.generation=shared_artifact_notice_receipts.generation "
            "AND g.state='recoverable' AND g.recoverable_until=?)", (deadline,))
    conn.execute('INSERT INTO shared_artifact_cleanup_state VALUES(1,?,?,?) '
                 'ON CONFLICT(id) DO UPDATE SET automatic_cleanup=excluded.automatic_cleanup,changed_at=excluded.changed_at,config_file_value=excluded.config_file_value',
                 (int(enabled),_iso(now),config_file_value))
    _audit(db, 'artifact_automatic_cleanup_changed', actor, source=source,
           old_value=old if old is not None else previous_value, new_value=enabled, changed_at=_iso(now),
           active_rebased=active_count, recoverable_rebased=recovery_count)
    if enabled:
        return _first_on(db, conn, now, actor, source)


def _file_configuration(root: object) -> tuple[bool, str, bool]:
    from runtime.orchestrator._paths import OrgPaths
    from runtime.orchestrator.org_config import _build_org_config, OrgConfigError
    import yaml
    path = OrgPaths(root).org_config_path
    try:
        raw = (yaml.safe_load(path.read_text()) if path.exists() else {}) or {}
    except yaml.YAMLError as exc:
        raise OrgConfigError(f'malformed YAML in {path}: {exc}') from exc
    if not isinstance(raw, dict):
        raise OrgConfigError(f'{path}: top-level must be a mapping')
    configured = _build_org_config(raw, str(path)).shared_artifacts_automatic_cleanup
    present = 'automatic_cleanup' in raw.get('shared_artifacts', {})
    return configured, json.dumps([present, configured]), not present


def configured_cleanup(db: object, root: object) -> bool:
    """DB setting unless a newly edited file value is awaiting evaluation."""
    file_enabled, marker, _default = _file_configuration(root)
    with db._lock:
        state = db._conn.execute('SELECT automatic_cleanup,config_file_value FROM shared_artifact_cleanup_state WHERE id=1').fetchone()
        return bool(state['automatic_cleanup']) if state and state['config_file_value'] == marker else file_enabled


def evaluate(org: object, conn: object, now: datetime) -> tuple[str, str | None]:
    try:
        file_enabled, marker, default_applies = _file_configuration(org.root)
    except (OSError, ValueError):
        return 'preview', 'configuration_unavailable'
    observed = conn.execute('SELECT automatic_cleanup,config_file_value FROM shared_artifact_cleanup_state WHERE id=1').fetchone()
    enabled = bool(observed['automatic_cleanup']) if observed and observed['config_file_value'] == marker else file_enabled
    source = 'default_on' if not observed and enabled and default_applies else 'config_file'
    refusal = transition_uncommitted(org.db, conn, enabled, now, actor='system', source=source, config_file_value=marker)
    if not enabled:
        return 'off', None
    if refusal:
        return 'preview', refusal
    state = conn.execute('SELECT preview_acceptance,source_protection_verified FROM shared_artifact_org_state WHERE id=1').fetchone()
    if not state[0] or not state[1]:
        evidence = preview_evidence(conn, now)
        if evidence['accepted']:
            activation = activation_record(conn)
            conn.execute('UPDATE shared_artifact_org_state SET preview_acceptance=?,source_protection_verified=1 WHERE id=1',
                         (activation['activation_id'],))
            _audit(org.db, 'artifact_safety_checks_accepted', 'system', source='system',
                   activation_id=activation['activation_id'], evidence=evidence)
        else:
            return 'preview', evidence['failures'][0]
    refusal = rollout_refusal(conn, now)
    return ('preview', refusal) if refusal else ('enforce', None)


def settings_view(org: object, *, now: datetime | None = None) -> dict:
    """Artifact uncertainty must not take general Settings or its OFF control down."""
    service = getattr(org.db, '_shared_artifact_service', None)
    now = now or (service.clock() if service is not None else datetime.now(timezone.utc))
    try:
        if service is None:
            raise SharedArtifactError(503, 'artifact_store_unavailable')
        return _settings_inventory_view(org, now=now)
    except (SharedArtifactError, OSError, ValueError) as exc:
        # The failed transaction has rolled back partial discoveries/transitions.
        # Read only persisted facts here; never retry reconciliation/evaluation.
        reason = exc.detail.get('reason', exc.detail['code']) if isinstance(exc, SharedArtifactError) else 'configuration_unavailable'
        try:
            enabled = configured_cleanup(org.db, org.root)
        except (OSError, ValueError):
            with org.db._lock:
                saved = org.db._conn.execute('SELECT automatic_cleanup FROM shared_artifact_cleanup_state WHERE id=1').fetchone()
                enabled = bool(saved['automatic_cleanup']) if saved else True
        with org.db.shared_artifact_transaction() as conn:
            activation = activation_record(conn)
        deadline = _date(activation['activated_at'])+timedelta(days=LEGACY_DAYS) if activation else now+timedelta(days=LEGACY_DAYS)
        return dict(automatic_cleanup=enabled,
            effective_status='on_waiting_for_safety_checks' if enabled else 'off',
            visibility=dict(available=False,reason=reason),
            safety_checks=dict(complete_preview_windows=None,required_preview_windows=7,
                               refusal_reason='configuration_unavailable' if reason == 'configuration_unavailable' else 'artifact_visibility_unavailable'),
            first_effective_on_at=activation['activated_at'] if activation else None,
            legacy_file_count=None,legacy_bytes=None,legacy_deadline=_iso(deadline),
            legacy_deadline_projected=activation is None,
            earliest_possible_permanent_deletion_at=None)


def _settings_inventory_view(org: object, *, now: datetime) -> dict:
    service = org.db._shared_artifact_service
    _file_configuration(org.root)
    with org.db.shared_artifact_transaction() as conn:
        service.reconcile_usage_uncommitted(conn)
        mode, reason = evaluate(org, conn, now)
        activation = activation_record(conn)
        evidence = preview_evidence(conn, now)
        count, size = conn.execute("SELECT COUNT(*),COALESCE(SUM(size_bytes),0) FROM shared_artifact_generations "
            "WHERE state='legacy_unclassified' OR (retention_class='legacy_grace' AND state!='deleted')").fetchone()
        deadline = _date(activation['activated_at']) + timedelta(days=LEGACY_DAYS) if activation else now+timedelta(days=LEGACY_DAYS)
        # A lower bound over current generations, including overdue ones. OFF
        # has no scheduled deletion; re-enable rebases at its actual instant.
        candidates = []
        if mode != 'off':
            earliest_enforce = max(now, _date(activation['activated_at'])+timedelta(days=7)) if mode == 'preview' and activation else now
            rows = conn.execute("SELECT state,expires_at,recoverable_until FROM shared_artifact_generations "
                "WHERE state IN ('active','pending-attribution','recoverable') LIMIT 100001").fetchall()
            if len(rows) > 100000:
                raise SharedArtifactError(503, 'artifact_cleanup_visibility_incomplete')
            for row in rows:
                if row['state'] == 'recoverable' and row['recoverable_until']:
                    candidates.append(max(earliest_enforce,_date(row['recoverable_until'])))
                elif row['expires_at']:
                    candidates.append(max(earliest_enforce,_date(row['expires_at']))+timedelta(days=7))
            if not activation:
                candidates.append(deadline+timedelta(days=7))
        return dict(automatic_cleanup=mode != 'off',
            effective_status={'off':'off','preview':'on_waiting_for_safety_checks','enforce':'active'}[mode],
            visibility=dict(available=True,reason=None),
            safety_checks=dict(complete_preview_windows=min(7,evidence['distinct_daily_windows']),
                               required_preview_windows=7,refusal_reason=reason),
            first_effective_on_at=activation['activated_at'] if activation else None,
            legacy_file_count=count,legacy_bytes=size,legacy_deadline=_iso(deadline),
            legacy_deadline_projected=activation is None,
            earliest_possible_permanent_deletion_at=_iso(min(candidates)) if candidates else None)


def write_setting(org: object, enabled: bool, *, actor: str = 'founder') -> None:
    """Atomically persist the preference, lifecycle rebase and actor audit."""
    service = getattr(org.db, '_shared_artifact_service', None)
    with org.db.shared_artifact_transaction() as conn:
        now = service.clock() if service is not None else datetime.now(timezone.utc)
        observed = conn.execute('SELECT automatic_cleanup,config_file_value FROM shared_artifact_cleanup_state WHERE id=1').fetchone()
        try:
            file_enabled, marker, _default = _file_configuration(org.root)
        except (OSError, ValueError):
            if enabled:
                raise
            # OFF needs no configuration authority. Preserve the last observed
            # YAML marker so repairing an unchanged file cannot undo saved OFF.
            file_enabled = bool(observed['automatic_cleanup']) if observed else True
            marker = observed['config_file_value'] if observed else json.dumps([False, True])
        if (observed and observed['config_file_value'] != marker) or (not observed and not file_enabled and enabled):
            transition_uncommitted(org.db, conn, file_enabled, now, actor='system',
                                   source='config_file', config_file_value=marker)
        # First write to OFF must not first activate the absent/default ON value.
        transition_uncommitted(org.db, conn, enabled, now, actor=actor,
                               source='settings', config_file_value=marker, previous_value=file_enabled)
