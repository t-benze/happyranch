"""Synthetic current sequential graph shared by standalone no-launch checks."""
from __future__ import annotations

from runtime.models import TaskRecord
from runtime.workflows import sequential_history as seq_history
from runtime.workflows.sequential_history import read_sequential_history


def populate_sequential(db, *, settled=False, org_slug="scratch"):
    import hashlib
    from runtime.workflows.sequential_definition import compile_definition, parse_start, parse_result
    encode = seq_history._bytes
    digest = lambda raw: hashlib.sha256(raw).hexdigest()
    limits = dict(content_returns=0, max_content_epochs=1, max_visits=1, max_events=4)
    raw = encode(dict(format='workflow-sequential-definition@1', identity='release/synthetic/load',
        version=1, description='Synthetic nonempty load-reader fixture',
        required_inputs=[dict(name='request', contract='bounded-text@1', required=True)],
        roles=dict(author=dict(kind='agent', executable=True, eligibility='worker', independent_of=[])),
        entry_node='author', nodes=[dict(id='author', role='author', responsibilities=['Write a fixture'],
            inputs=[dict(name='request', source='run.request', required=True)],
            output_contract=dict(slot='document', type='immutable-document@1'),
            completion_checks=['immutable-document@1'],
            outcomes=dict(produced=dict(action='terminal', condition='done'),
                          BLOCK=dict(action='fail', code='blocked')))],
        limits=limits, terminal_conditions=dict(done=dict(output='document',
            requires=['immutable-document@1', 'native-success-and-positive-outer-settlement@1']))))
    compiled = compile_definition(raw, source_digest=digest(raw))
    pin = compiled.pin
    bindings = [dict(role='author', principal='synthetic-author')]
    snapshot = encode(dict(format='workflow-sequential-settings-storage@1',
        definition=pin.model_dump(), bindings=bindings, limits=limits, admission='Allowed'))
    request = encode(dict(format='workflow-sequential-settings-operation-storage@1',
        operation_key='synthetic-settings', principal='synthetic-manager', settings_id='settings',
        expected_generation=0, snapshot_digest=digest(snapshot)))
    receipt = encode(dict(format='workflow-sequential-settings-receipt-storage@1',
        operation_id='settings-op', settings_id='settings', generation=1, snapshot_digest=digest(snapshot)))
    start = encode(dict(format='workflow-sequential-start@1', operation_key='synthetic-start',
        definition=pin.model_dump(), settings=dict(generation=1, snapshot_digest=digest(snapshot)),
        request='Synthetic stored request', inputs=[], bindings=bindings, lower_limits=limits))
    parse_start(start)
    for task, parent, agent in (('source', None, 'synthetic-manager'),
                                ('carrier', 'source', 'synthetic-manager'),
                                ('visit-task', 'carrier', 'synthetic-author')):
        db.insert_task(TaskRecord(id=task, parent_task_id=parent, assigned_agent=agent,
                                  brief='synthetic storage fixture'))
    conn = db._conn
    source_result, visit_result = [conn.execute(
        'INSERT INTO task_results(task_id,agent,session_id,created_at) VALUES (?,?,?,?)',
        (task, agent, session, '2026-11-14T00:00:00+00:00')).lastrowid
        for task, agent, session in (('source', 'synthetic-manager', 'source-session'),
                                     ('visit-task', 'synthetic-author', 'visit-session'))]
    selection = encode(dict(outputs=[]))
    content = b'Synthetic immutable document'
    output = dict(slot='document', contract='immutable-document@1', epoch=1,
        producer_visit='visit', task_id='visit-task', session_id='visit-session',
        result_id=visit_result, digest=digest(content))
    envelope = encode(dict(format='workflow-sequential-result@1', run_id='run', visit_id='visit',
        definition_digest=pin.definition_digest, input_selection_digest=digest(selection),
        outcome='produced', outputs=[output], findings=[], capability_receipts=(
            [dict(check='immutable-document@1', evidence_digest=digest(content))] if settled else [])))
    parse_result(envelope)
    event = encode(dict(format='workflow-sequential-storage-event@1', kind='admitted',
        run_id='run', sequence=1, operation_key='synthetic-start', prior_digest='0' * 64))
    notification = encode(dict(format='workflow-sequential-notification-storage@1',
        notification_id='outbox', event_id='event', run_id='run', visit_id='visit',
        task_id='visit-task', kind='visit_queued'))
    conn.execute('PRAGMA defer_foreign_keys=ON')
    conn.execute('INSERT INTO workflow_seq_definitions VALUES (?,?,?,?,?,?,?,?,?,?)',
        ('definition', pin.identity, pin.version, raw, pin.definition_digest, pin.source_digest,
         pin.compiler, pin.validator, pin.interpreter, pin.capabilities))
    conn.execute('INSERT INTO workflow_seq_settings VALUES (?,?,?,?,?,?,?)',
        ('settings', org_slug, 'definition', pin.identity, 1, snapshot, digest(snapshot)))
    conn.execute('INSERT INTO workflow_seq_settings_operations VALUES (?,?,?,?,?,?,?,?,?)',
        ('settings-op', org_slug, 'synthetic-manager', 'synthetic-settings', request,
         digest(request), 'settings', receipt, digest(receipt)))
    conn.execute('INSERT INTO workflow_seq_runs (id,org_slug,definition_id,settings_id,source_task_id,source_principal,source_session_id,source_result_id,carrier_task_id,start_operation_key,start_bytes,start_digest,original_limits_bytes,active_visit_id,state,epoch,content_returns,visit_count,event_count,cas,last_event_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
        ('run', org_slug, 'definition', 'settings', 'source', 'synthetic-manager', 'source-session',
         source_result, 'carrier', 'synthetic-start', start, digest(start), encode(limits),
         'visit', 'active', 1, 0, 1, 1, 0, 'event'))
    conn.execute('INSERT INTO workflow_seq_visits (id,run_id,node_id,ordinal,epoch,predecessor_event_id,task_id,principal,session_id,result_id,result_bytes,result_digest,verified_checks_bytes,input_selection_bytes,input_selection_digest,state,selected) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
        ('visit', 'run', 'author', 1, 1, None, 'visit-task', 'synthetic-author', 'visit-session',
         visit_result, envelope, digest(envelope), encode(dict(checks=['immutable-document@1'] + (['native-success-and-positive-outer-settlement@1'] if settled else []))),
         selection, digest(selection), 'waiting', 1))
    conn.execute('INSERT INTO workflow_seq_events (id,run_id,sequence,operation_key,kind,prior_digest,event_bytes,event_digest,source_visit_id,source_result_id) VALUES (?,?,?,?,?,?,?,?,?,?)',
        ('event', 'run', 1, 'synthetic-start', 'admitted', '0' * 64, event, digest(event), None, None))
    conn.execute('INSERT INTO workflow_seq_outputs (id,run_id,visit_id,slot,epoch,contract,task_id,session_id,result_id,content_bytes,content_digest,recipients_bytes) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
        ('output', 'run', 'visit', 'document', 1, 'immutable-document@1', 'visit-task',
         'visit-session', visit_result, content, digest(content), encode(dict(roles=['author']))))
    conn.execute('INSERT INTO workflow_seq_evidence VALUES (?,?,?,?,?,?,?,?,?,?)',
        ('evidence', 'run', 'visit', 'review', b'{}', digest(b'{}'),
         'visit-task', 'synthetic-author', 'visit-session', visit_result))
    conn.execute('INSERT INTO workflow_seq_outbox VALUES (?,?,?,?,?,?,?,?)',
        ('outbox', 'run', 'event', 'visit_queued', 'visit', 'visit-task', notification, digest(notification)))
    for task, kind, owner in (('source', 'seq_source_waiting', 'run'),
                              ('carrier', 'seq_carrier', 'run'), ('visit-task', 'seq_visit', 'visit')):
        conn.execute('UPDATE workflow_task_ownership SET version=2,kind=?,owner_id=? WHERE task_id=?',
                     (kind, owner, task))
    conn.commit()
    history = read_sequential_history(conn, expected_org_slug=org_slug)
    assert history.status == 'storage readable' and history.run_ids == ('run',)
    for table in seq_history.SEQUENTIAL_TABLES:
        assert conn.execute('SELECT count(*) FROM ' + table).fetchone()[0] > 0, table + ' fixture is empty'
